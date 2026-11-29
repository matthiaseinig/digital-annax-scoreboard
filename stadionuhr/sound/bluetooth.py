"""Bluetooth audio: the Pi as a Bluetooth speaker (A2DP sink) for one phone at a time (docs/SOUND.md, "Bluetooth").

BlueZ plays the phone's stream into PipeWire (wireplumber's bluez5 monitor, role ``a2dp_sink``, the stream is a playback
stream to the default output, deploy/bluetooth.sh). This module only steers it:

* **Controller** (``Bluetooth``): status, pairing mode (discoverable and pairable for PAIR_WINDOW_S, started from the
  panel), the pairing confirmation (the phone's name and the six digits of numeric comparison on the panel, Accept or
  Reject; nothing to type on the phone), the known (paired) devices with "last connected", connect (from the Pi),
  disconnect, remove (unpair and forget), and AVRCP (play, pause, next, previous, title and artist).
* **Backend**: BlueZ over D-Bus (``bluetooth_dbus.DbusBackend``, dbus-next, its own asyncio thread). Every call is
  bounded by a timeout. Tests use a strict fake (tests/bt_fakes.py).
* **Level** (``StreamLevel``): the phone's stream is the music layer: its sink-input volume follows the
  target the sound worker computes (master and music volume, silent while the clock runs or local music plays, ducked
  under effects with bed ``duck``, at once 0 under MUSIK STOPP), with ``pactl`` (PipeWire's pulse server).

Threads (never the sound worker, never the engine): ``sound-bluetooth`` runs every BlueZ call (actions, polling, the
pairing window); ``sound-bt-level`` runs only ``pactl`` (so MUSIK STOPP never waits behind a slow BlueZ call). API calls
wait at most API_WAIT_S for the Bluetooth thread, then answer ``pending`` (the action goes on; the snapshot shows it).

The public snapshot (in the engine state, also seen by viewers) carries no names or addresses: only flags and a
revision number. Names, addresses and the pairing request come from the operator API (``status()``).
"""

from __future__ import annotations

import collections
import concurrent.futures
import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from ..config import atomic_write_json
from ..updater import Result, default_run
from .errors import SoundError

log = logging.getLogger(__name__)

NAME = "Stadion"
ADDR_RE = re.compile(r"^[0-9A-F]{2}(?::[0-9A-F]{2}){5}$")
PAIR_WINDOW_S = 120            # pairing mode: discoverable and pairable this long (BlueZ's own timeouts are the same)
CONFIRM_TIMEOUT_S = 30.0       # a pairing request nobody answers is rejected (phones give up after about 30 s too)
CALL_TIMEOUT_S = 5.0           # one BlueZ call (a property, disconnect, remove, AVRCP)
CONNECT_TIMEOUT_S = 20.0       # Device1.Connect: the phone must answer (out of range: BlueZ fails after some seconds)
API_WAIT_S = 1.5               # an API action waits this long for the Bluetooth thread, then answers "pending"
POLL_ACTIVE_S = 1.0            # pairing mode, a request waiting, or a phone connected (track and play state)
POLL_IDLE_S = 10.0             # nothing connected: a fallback only, BlueZ's signals wake the thread at once
REOPEN_S = 60.0                # BlueZ not reachable (not installed, not started yet): try again this often
LEVEL_EVERY_S = 0.2            # the level ramp while it moves
FADE_S = 1.5                   # the ramp from silent to full
RECHECK_S = 2.0                # a new stream (reconnect) is found within this; while MUSIK STOPP holds, LOCKED_RECHECK_S
LOCKED_RECHECK_S = 0.5
STORE = "bluetooth.json"       # {"devices": {address: {"name", "last_connected"}}}, written only when a phone connects
MAX_KNOWN = 50
ACTIONS = ("prev", "playpause", "next")


class BackendError(Exception):
    """A BlueZ call failed: ``name`` is the D-Bus error (org.bluez.Error.Failed, ...) or "timeout"."""

    def __init__(self, name: str, message: str = ""):
        super().__init__(f"{name}: {message}" if message else name)
        self.name, self.message = name, message


class BackendUnavailable(Exception):
    """BlueZ cannot be used here: ``reason`` is no_dbus (dbus-next missing), no_bus or no_bluez."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def norm_addr(address: Any) -> str:
    a = str(address or "").strip().upper()
    if not ADDR_RE.match(a):
        raise SoundError("bad_address", "Ungültige Bluetooth-Adresse.", 400)
    return a


# ---- the phone's stream in PipeWire -----------------------------------------------------------------------------------
def _is_bluez(props: dict) -> bool:
    """A sink input that BlueZ plays (the phone's A2DP stream as a playback stream, bluez5.media-source-role playback)."""
    if any(str(k).startswith("api.bluez5.") for k in props) or str(props.get("device.api", "")) == "bluez5":
        return True
    return any("bluez" in str(props.get(k, "")).lower() for k in ("node.name", "media.name", "application.name"))


def bluez_inputs(run: Callable[[list[str], float], Result]) -> list[int]:
    r = run(["pactl", "--format=json", "list", "sink-inputs"], 5)
    ids: list[int] = []
    if r.returncode != 0:
        return ids
    try:
        for si in json.loads(r.stdout or "[]"):
            props = si.get("properties", {}) if isinstance(si, dict) else {}
            if isinstance(props, dict) and _is_bluez(props):
                ids.append(int(si["index"]))
    except (ValueError, KeyError, TypeError):
        return []
    return ids


def silence_bluetooth_streams(run: Callable[[list[str], float], Result] = default_run) -> int:
    """The server's fallback when MUSIK STOPP was not confirmed (the sound process hung and its group was killed): the
    phone's stream is outside that group, so it is muted here. A new sound process starts locked and keeps it muted."""
    n = 0
    try:
        for idx in bluez_inputs(run):
            run(["pactl", "set-sink-input-mute", str(idx), "1"], 5)
            n += 1
    except Exception as e:      # never raises: it runs on a thread of the server
        log.warning("sound: bluetooth stream not muted after the failed MUSIK STOPP: %s", e)
        return n
    if n:
        log.warning("sound: %d bluetooth stream(s) muted after the failed MUSIK STOPP", n)
    return n


class StreamLevel:
    """Moves the phone's stream toward a target (0..1) in 5 % steps over FADE_S; at once for MUSIK STOPP. The lock is read
    under this object's lock right before every pactl call: a target computed before MUSIK STOPP can never raise the
    stream after it. A stream seen for the first time is set at once to the current target (no fade from a stale level).
    One ``pactl list`` per RECHECK_S while connected; at that moment the level is also set again on every stream (the
    phone's volume buttons, AVRCP absolute volume, must not change the hall's level)."""

    def __init__(self, run: Callable[[list[str], float], Result], clock: Callable[[], float],
                 locked: Callable[[], bool]):
        self.run, self.clock, self._locked = run, clock, locked
        self._lock = threading.Lock()
        self.level = 1.0
        self.goal = 1.0
        self._at: float | None = None
        self._inputs: list[int] = []
        self._inputs_at = -1e9
        self._pct: dict[int, int] = {}

    def apply(self, target: float, immediate: bool = False) -> None:
        with self._lock:
            now = self.clock()
            locked = self._locked()
            if locked:
                target, immediate = 0.0, True
            goal = max(0.0, min(1.0, target))
            self.goal = goal
            # a level thread that slept (RECHECK_S) must not jump the whole fade in its first step
            dt = 0.0 if self._at is None else min(max(0.0, now - self._at), LEVEL_EVERY_S)
            self._at = now
            every = LOCKED_RECHECK_S if locked else RECHECK_S
            fresh = False
            if now - self._inputs_at >= every or immediate:
                self._inputs_at = now
                self._inputs = bluez_inputs(self.run)
                fresh = any(i not in self._pct for i in self._inputs)
                self._pct = {}                      # set again below: what the phone changed outside is corrected
            if fresh or immediate:
                self.level = goal
            elif goal < self.level:
                self.level = max(goal, self.level - dt / FADE_S)
            else:
                self.level = min(goal, self.level + dt / FADE_S)

            def pct() -> int:
                if self._locked():                  # MUSIK STOPP between the list and this call
                    self.level = self.goal = 0.0
                return round(self.level * 100 / 5) * 5 if 0 < self.level < 1 else round(self.level * 100)
            for idx in self._inputs:
                if self._pct.get(idx) != pct():
                    p = pct()
                    self.run(["pactl", "set-sink-input-volume", str(idx), f"{p}%"], 5)
                    p = pct()
                    self.run(["pactl", "set-sink-input-mute", str(idx), "1" if p == 0 else "0"], 5)
                    self._pct[idx] = p

    def moving(self) -> bool:
        return abs(self.level - self.goal) > 1e-9

    def forget(self) -> None:
        """No phone connected: no stream to watch; the next one is set at once to the then current target."""
        with self._lock:
            self._inputs, self._pct, self._inputs_at, self._at = [], {}, -1e9, None
            self.level = self.goal


# ---- the controller -------------------------------------------------------------------------------------------------------
class Bluetooth:
    """See the module docstring. ``backend`` None: the feature is off on this system (reason ``not_installed``)."""

    def __init__(self, data_dir: str | Path | None, backend: Any = None,
                 run: Callable[[list[str], float], Result] = default_run, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time, locked: Callable[[], bool] | None = None,
                 start_thread: bool = True, name: str = NAME):
        self.dir = Path(data_dir) if data_dir else None
        self.backend, self.run, self.clock, self.wall, self.name = backend, run, clock, wall, name
        self._is_locked = locked or (lambda: False)
        self._threads = start_thread
        self.on_change: Callable[[], None] | None = None
        self.level = StreamLevel(run, clock, lambda: self._is_locked())
        self._last_detail: tuple | None = None
        self._mu = threading.Lock()                 # state and queues; never held across a backend or pactl call
        self._cv = threading.Condition(self._mu)
        self._cmds: collections.deque = collections.deque()
        self._prio: collections.deque = collections.deque()
        self._thread: threading.Thread | None = None
        self._lv_cv = threading.Condition(threading.Lock())
        self._lv_thread: threading.Thread | None = None
        self._lv_target = 1.0
        self._lv_mute = False
        self._lv_kick = False
        self._closing = False
        self._opened = False
        self._reopen = False                        # BlueZ restarted: register the agent and prepare the adapter again
        self._pub_mu = threading.Lock()
        self._open_at = -1e9
        self.reason: str | None = None if backend is not None else "not_installed"
        self._adapter: dict | None = None
        self._devices: list[dict] = []
        self._player: dict | None = None
        self._poll_at = -1e9
        self._dirty = False
        self._pair_until: float | None = None
        self._request: dict | None = None
        self._accepted: set[str] = set()            # confirmed on the panel in this pairing mode: trusted once paired
        self._was_connected: set[str] = set()
        self._resume = False                        # MUSIK STOPP paused the phone (AVRCP): MUSIK START plays again
        self._held = False                          # MUSIK STOPP is on (lock() .. unlock()), under self._mu
        self._want_resume = True                    # what the last unlock() asked for
        self.busy: dict | None = None
        self.error: str | None = None
        self._rev = 0
        self._known: dict[str, dict] = self._load()
        self._saved = json.dumps(self._known, sort_keys=True)     # what the file holds (nothing is written unchanged)
        self._public: dict = {}
        self._publish(notify=False)

    def bind(self, locked: Callable[[], bool] | None = None, on_change: Callable[[], None] | None = None) -> None:
        """The sound service hands over MUSIK STOPP's flag and its snapshot pusher."""
        if locked is not None:
            self._is_locked = locked
        if on_change is not None:
            self.on_change = on_change

    # ---- persistence ----------------------------------------------------------
    def _load(self) -> dict[str, dict]:
        if self.dir is None:
            return {}
        try:
            raw = json.loads((self.dir / STORE).read_text("utf-8"))
            devs = raw.get("devices", {}) if isinstance(raw, dict) else {}
            out = {}
            for a, m in devs.items():
                if isinstance(a, str) and ADDR_RE.match(a) and isinstance(m, dict):
                    lc = m.get("last_connected")
                    out[a] = {"name": str(m.get("name") or "")[:80],
                              "last_connected": lc if isinstance(lc, (int, float)) else None}
            return out
        except FileNotFoundError:
            return {}
        except Exception as e:      # a broken file (RecursionError included) never stops the start
            log.warning("bluetooth: known devices not read (%s): %s", type(e).__name__, e)
            return {}

    def _save(self) -> None:
        """Only when something changed. A currently paired device is always kept; only unpaired history is trimmed."""
        if self.dir is None:
            return
        with self._mu:
            paired = {d["address"] for d in self._devices if d.get("paired")}
            order = sorted(self._known.items(), key=lambda kv: -(kv[1].get("last_connected") or 0))
            room = max(0, MAX_KNOWN - sum(1 for a, _ in order if a in paired))
            keep = []
            for a, m in order:
                if a in paired:
                    keep.append((a, m))
                elif room > 0:
                    keep.append((a, m))
                    room -= 1
            known = dict(keep)
            self._known = known
            blob = json.dumps(known, sort_keys=True)
            if blob == self._saved:
                return
        try:
            atomic_write_json(self.dir / STORE, {"devices": known})
            self._saved = blob
        except OSError as e:
            log.warning("bluetooth: known devices not saved: %s", e)

    # ---- threads ----------------------------------------------------------------
    def start(self) -> None:
        """Once after the sound process started: opens BlueZ on the Bluetooth thread (never on the caller)."""
        if self.backend is None:
            return
        if not self._threads:
            self._ensure_open()
            self.tick()
            return
        with self._cv:
            self._ensure_thread()

    def _ensure_thread(self) -> None:
        """Under self._cv."""
        if self._closing or (self._thread is not None and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._run_loop, name="sound-bluetooth", daemon=True)
        self._thread.start()

    def close(self) -> None:
        with self._cv:
            self._closing = True
            self._cv.notify_all()
            t = self._thread
        with self._lv_cv:
            self._lv_cv.notify_all()
            lt = self._lv_thread
        for th in (t, lt):
            if th is not None and th is not threading.current_thread():
                th.join(2)
        req = self._request
        if req is not None:
            _answer(req["future"], False)
        if self.backend is not None and self._opened:
            try:
                self.backend.close()
            except Exception:
                log.exception("bluetooth: close failed")

    def _submit(self, fn: Callable[[], Any], prio: bool = False, wait: float | None = API_WAIT_S) -> Any:
        """Run ``fn`` on the Bluetooth thread (inline without threads). Waits ``wait`` seconds, then {"pending": True}."""
        if not self._threads or threading.current_thread() is self._thread:
            try:
                return fn()
            finally:
                self._publish()
        fut: concurrent.futures.Future = concurrent.futures.Future()
        with self._cv:
            if self._closing:
                raise SoundError("closed", "Der Sound-Dienst ist beendet.", 503)
            (self._prio if prio else self._cmds).append((fn, fut))
            self._ensure_thread()
            self._cv.notify()
        if wait is None:
            return None
        try:
            return fut.result(wait)
        except concurrent.futures.TimeoutError:
            return {"ok": True, "pending": True}

    def _run_loop(self) -> None:
        while True:
            with self._cv:
                if self._closing:
                    return
                prio, cmds = list(self._prio), list(self._cmds)
                self._prio.clear()
                self._cmds.clear()
            if self._ensure_open():
                for fn, fut in prio + cmds:
                    if fut.set_running_or_notify_cancel():
                        try:
                            fut.set_result(fn())
                        except BaseException as e:
                            fut.set_exception(e)
                try:
                    self.tick()
                except Exception:
                    log.exception("bluetooth: step failed")
            else:
                err = SoundError("unavailable", "Bluetooth ist nicht verfügbar.", 409)
                for _fn, fut in prio + cmds:
                    if fut.set_running_or_notify_cancel():
                        fut.set_exception(err)
                self._publish()
            with self._cv:
                if self._closing:
                    return
                if self._prio or self._cmds or self._dirty:
                    continue
                self._cv.wait(self._sleep_s())

    def _sleep_s(self) -> float:
        if not self._opened:
            return REOPEN_S
        due = POLL_ACTIVE_S if self._active() else POLL_IDLE_S
        if self._pair_until is not None:
            due = min(due, max(0.05, self._pair_until - self.clock()))
        return max(0.05, due - (self.clock() - self._poll_at))

    def _active(self) -> bool:
        return self._pair_until is not None or self._request is not None or self.connected() is not None

    def changed(self) -> None:
        """Backend callback (BlueZ signal: a property changed, a device appeared): poll at once. Never blocks."""
        with self._cv:
            self._dirty = True
            if self._threads:
                self._cv.notify()

    def backend_restarted(self) -> None:
        """Backend callback: bluetoothd restarted or went away (it forgets our agent and the adapter settings). Open
        again at once: register the agent, name, pairing mode off. Never blocks."""
        with self._cv:
            self._reopen = True
            self._dirty = True
            if self._threads:
                self._cv.notify()

    # ---- opening BlueZ ------------------------------------------------------------
    def _ensure_open(self) -> bool:
        with self._mu:
            reopen, self._reopen = self._reopen, False
        if reopen:
            log.info("bluetooth: BlueZ restarted, opening again")
            self._opened, self._open_at, self._pair_until = False, -1e9, None
            self._accepted.clear()
            req = self._request
            if req is not None:
                self._clear_request(req, False)
        if self._opened:
            return True
        if self.backend is None or self.clock() - self._open_at < REOPEN_S and self._open_at > -1e9:
            return False
        self._open_at = self.clock()
        try:
            self.backend.open(self)
        except BackendUnavailable as e:
            if self.reason != e.reason:
                log.info("bluetooth unavailable: %s", e.reason)
            self.reason = e.reason
            return False
        except Exception as e:
            log.warning("bluetooth: BlueZ not opened: %s", e)
            self.reason = "no_bluez"
            return False
        self._opened = True
        self.reason = None
        try:
            ad = self.backend.adapter()
            if ad is not None:
                # a restart never leaves pairing mode open; the name is ours, whatever the host name says
                self.backend.set_adapter(alias=self.name, powered=True, discoverable=False, pairable=False,
                                         discoverable_timeout=PAIR_WINDOW_S, pairable_timeout=PAIR_WINDOW_S)
        except BackendError as e:
            log.warning("bluetooth: adapter not prepared: %s", e)
        log.info("bluetooth ready")
        return True

    # ---- polling ------------------------------------------------------------------------
    def tick(self) -> None:
        """One step on the Bluetooth thread: pairing window and request timeouts; BlueZ's state when due."""
        if self._reopen and not self._ensure_open():
            self._publish()
            return
        if not self._opened:
            return
        now = self.clock()
        req = self._request
        if req is not None and now - req["at"] >= CONFIRM_TIMEOUT_S:
            log.info("bluetooth: pairing request of %s not answered, rejected", req["address"])
            self._clear_request(req, False)
        if self._pair_until is not None and now >= self._pair_until:
            self._end_pairing("timeout")
        with self._mu:
            dirty, self._dirty = self._dirty, False
        due = POLL_ACTIVE_S if self._active() else POLL_IDLE_S
        if dirty or now - self._poll_at >= due:
            self._poll()
        self._publish()

    def _poll(self) -> None:
        self._poll_at = self.clock()
        try:
            ad = self.backend.adapter()
            devs = self.backend.devices() if ad is not None else []
        except BackendError as e:
            self._set_error("bluez_failed", e)
            return
        with self._mu:
            self._adapter, self._devices = ad, devs
        con = self.connected()
        changed = False
        for d in devs:
            a = d["address"]
            if d.get("paired") and not d.get("trusted") and a in self._accepted:
                try:
                    self.backend.set_trusted(a, True)       # it may reconnect by itself from now on
                    d["trusted"] = True
                    log.info("bluetooth: %s paired and trusted", a)
                except BackendError as e:
                    self._set_error("bluez_failed", e)
                self._accepted.discard(a)
                if self._pair_until is not None:
                    self._end_pairing("paired")
        with self._mu:                                      # status() reads the list under the same lock
            for d in devs:
                a = d["address"]
                if d.get("paired") and a not in self._known:
                    self._known[a] = {"name": d.get("name") or "", "last_connected": None}
                    changed = True
                if d.get("connected") and a not in self._was_connected:
                    self._known.setdefault(a, {"name": "", "last_connected": None})
                    self._known[a].update(name=d.get("name") or self._known[a]["name"], last_connected=round(self.wall()))
                    changed = True
                    log.info("bluetooth: %s connected", a)
            now_conn = {d["address"] for d in devs if d.get("connected")}
            for a in self._was_connected - now_conn:
                log.info("bluetooth: %s disconnected", a)
            if self._was_connected and not now_conn:
                self.level.forget()
            self._was_connected = now_conn
            if ad is not None:                    # BlueZ is the truth: a device it no longer knows is forgotten here too
                paired = {d["address"] for d in devs if d.get("paired")}
                for a in [a for a in self._known if a not in paired]:
                    del self._known[a]
                    changed = True
        if changed:
            self._save()
        player = None
        if con is not None:
            try:
                player = self.backend.player(con["address"])
            except BackendError:
                player = None
        with self._mu:
            self._player = player
        if now_conn:
            self._kick_level()

    def _set_error(self, code: str, e: Exception) -> None:
        if self.error != code:
            log.warning("bluetooth: %s (%s)", code, e)
        self.error = code

    # ---- state ---------------------------------------------------------------------------------
    def connected(self) -> dict | None:
        for d in self._devices:
            if d.get("connected") and d.get("paired"):
                return d
        return None

    def available(self) -> bool:
        return self._opened and self._adapter is not None

    def _playing(self) -> bool:
        return bool(self._player) and self._player.get("status") == "playing"

    def _publish(self, notify: bool = True) -> None:
        """Any thread (Bluetooth, agent, API): the public snapshot and its revision, under a small lock (no I/O)."""
        with self._pub_mu:
            changed = self._publish_locked()
        if changed and notify and self.on_change is not None:
            try:
                self.on_change()
            except Exception:
                log.exception("bluetooth: snapshot push failed")

    def _publish_locked(self) -> bool:
        req = self._request
        left = None if self._pair_until is None else max(0, round(self._pair_until - self.clock()))
        con = self.connected()
        pub = {"available": self.available(), "pairing": self._pair_until is not None, "pair_remaining_s": left,
               "connected": con is not None, "playing": con is not None and self._playing(),
               "request": req["id"] if req else None, "busy": bool(self.busy), "error": self.error}
        detail = (pub, [(d["address"], d.get("name"), d.get("connected"), d.get("paired"), d.get("trusted"))
                        for d in self._devices], json.dumps(self._player, sort_keys=True, default=str),
                  json.dumps(self._known, sort_keys=True), self.reason, json.dumps(self.busy, default=str))
        if detail != self._last_detail:
            self._last_detail = detail
            self._rev += 1
        pub["rev"] = self._rev
        if pub == self._public:
            return False
        self._public = pub
        return True

    def public(self) -> dict:
        """For the engine state (every viewer sees it): flags and a revision number, no names or addresses."""
        return self._public

    def status(self) -> dict:
        """For operators (GET /api/sound/bluetooth): names, addresses, the pairing request and the known devices."""
        with self._mu:                      # one consistent snapshot; the Bluetooth thread changes these under the same lock
            req, adapter, player = self._request, self._adapter, self._player
            devices, known_now = list(self._devices), {a: dict(m) for a, m in self._known.items()}
            pair_until, rev = self._pair_until, self._rev
        con = next((d for d in devices if d.get("connected") and d.get("paired")), None)
        devs = {d["address"]: d for d in devices}
        known = []
        for a, m in known_now.items():
            d = devs.get(a, {})
            if adapter is not None and not d.get("paired"):
                continue
            known.append({"address": a, "name": d.get("name") or m.get("name") or a, "connected": bool(d.get("connected")),
                          "trusted": bool(d.get("trusted")), "last_connected": m.get("last_connected"),
                          "icon": d.get("icon") or "phone"})
        known.sort(key=lambda k: (not k["connected"], -(k["last_connected"] or 0), k["name"].lower()))
        left = None if pair_until is None else max(0, round(pair_until - self.clock()))
        pl = player or {}
        return {"available": self._opened and adapter is not None,
                "reason": self.reason or (None if adapter is not None or not self._opened else "no_adapter"),
                "name": (adapter or {}).get("alias") or self.name, "powered": bool((adapter or {}).get("powered")),
                "pairing": pair_until is not None, "pair_remaining_s": left,
                "connected": {"address": con["address"], "name": con.get("name") or con["address"]} if con else None,
                "player": {"status": pl.get("status"), "title": pl.get("title"), "artist": pl.get("artist")} if con and pl else None,
                "request": {k: req[k] for k in ("id", "kind", "address", "name", "passkey")} if req else None,
                "devices": known, "busy": self.busy, "error": self.error, "rev": rev}

    # ---- the external-source view (docs/SOUND.md "Externe Geräte") ----------------------------------
    def now_playing(self) -> dict | None:
        pl = self._player
        if not pl or not (pl.get("title") or pl.get("artist")):
            return None
        return {"title": pl.get("title") or None, "artist": pl.get("artist") or None}

    def controls(self) -> bool:
        return self.connected() is not None and self._player is not None

    def playing(self) -> bool:
        return self.connected() is not None and self._playing()

    # ---- pairing mode ------------------------------------------------------------------------------------------
    def _need_adapter(self) -> None:
        if self.backend is None:
            raise SoundError("not_installed", "Bluetooth ist nicht eingerichtet (deploy/bluetooth.sh).", 409)
        if not self._opened:
            raise SoundError("unavailable", "Bluetooth ist nicht verfügbar.", 409)
        if self._adapter is None:
            self._poll()
            if self._adapter is None:
                raise SoundError("no_adapter", "Kein Bluetooth-Adapter gefunden.", 409)

    def _call(self, what: str, fn: Callable[[], Any]) -> Any:
        try:
            out = fn()
        except BackendError as e:
            self._set_error("bluez_failed", e)
            raise SoundError("bluez_failed", f"Bluetooth: {what} hat nicht geklappt.", 502) from e
        if self.error == "bluez_failed":
            self.error = None
        return out

    def start_pairing(self) -> dict:
        if self.backend is None:
            raise SoundError("not_installed", "Bluetooth ist nicht eingerichtet (deploy/bluetooth.sh).", 409)

        def run() -> dict:
            self._need_adapter()
            self._call("Koppeln", lambda: self.backend.set_adapter(
                alias=self.name, powered=True, pairable=True, discoverable=True,
                pairable_timeout=PAIR_WINDOW_S, discoverable_timeout=PAIR_WINDOW_S))
            self._pair_until = self.clock() + PAIR_WINDOW_S
            self._accepted.clear()
            log.info("bluetooth pairing mode on for %d s", PAIR_WINDOW_S)
            self._poll()
            return {"ok": True, "pairing": True, "pair_remaining_s": PAIR_WINDOW_S}
        return self._submit(run)

    def stop_pairing(self) -> dict:
        if self.backend is None:
            raise SoundError("not_installed", "Bluetooth ist nicht eingerichtet (deploy/bluetooth.sh).", 409)

        def run() -> dict:
            self._end_pairing("stopped")
            return {"ok": True, "pairing": False}
        return self._submit(run, prio=True)

    def _end_pairing(self, why: str) -> None:
        was = self._pair_until is not None
        self._pair_until = None
        self._accepted.clear()                      # accepted on the panel but never paired: no standing authorization
        req = self._request
        if req is not None:
            self._clear_request(req, False)
        try:
            self.backend.set_adapter(discoverable=False, pairable=False)
        except BackendError as e:
            self._set_error("bluez_failed", e)
        if was:
            log.info("bluetooth pairing mode off (%s)", why)

    # ---- the agent (called by the backend on its own thread; never blocks) -------------------------------------------
    def agent_request(self, kind: str, address: str, name: str = "", passkey: int | None = None) -> concurrent.futures.Future:
        """A phone wants to pair: ``kind`` confirm (numeric comparison, ``passkey`` the six digits both show) or
        authorize (just works). Outside pairing mode, or while another request waits, it is rejected at once.
        The future gets True (accepted on the panel) or False (rejected, timed out, cancelled)."""
        fut: concurrent.futures.Future = concurrent.futures.Future()
        try:
            address = norm_addr(address)
        except SoundError:
            fut.set_result(False)
            return fut
        with self._mu:
            until = self._pair_until
            if until is None or self.clock() >= until or self._request is not None or kind not in ("confirm", "authorize"):
                fut.set_result(False)
                refused = True
            else:
                self._request = {"id": uuid.uuid4().hex[:12], "kind": kind, "address": address, "name": (name or "")[:80],
                                 "passkey": None if passkey is None else f"{int(passkey) % 1_000_000:06d}",
                                 "future": fut, "at": self.clock()}
                refused = False
        if refused:
            log.info("bluetooth: pairing request of %s refused (pairing mode off or busy)", address)
        else:
            log.info("bluetooth: pairing request of %s waits for the panel", address)
            self.changed()
            self._publish()
        return fut

    def agent_cancel(self) -> None:
        req = self._request
        if req is not None:
            self._clear_request(req, False)
            self._publish()

    def authorize_service(self, address: str, uuid_: str = "") -> bool:
        """A device wants to use a profile (audio): a known, trusted phone or the one just accepted on the panel."""
        try:
            address = norm_addr(address)
        except SoundError:
            return False
        if address in self._accepted:
            return True
        return any(d["address"] == address and d.get("paired") and d.get("trusted") for d in self._devices)

    def _clear_request(self, req: dict, accept: bool) -> None:
        with self._mu:
            if self._request is req:
                self._request = None
        _answer(req["future"], accept)

    def confirm(self, request_id: str, accept: bool) -> dict:
        """The panel's answer to the pairing request (Accept / Reject)."""
        with self._mu:
            req = self._request
            if req is None or req["id"] != request_id:
                raise SoundError("stale", "Die Kopplungsanfrage ist nicht mehr offen.", 409)
            until = self._pair_until
            expired = until is None or self.clock() >= until      # the tick has not ended the window yet
            accept = bool(accept) and not expired
            if accept:
                self._accepted.add(req["address"])
            self._request = None                                    # still the current request: decided under the lock
        _answer(req["future"], accept)
        if expired:
            self.changed()
            self._publish()
            raise SoundError("stale", "Die Kopplungsanfrage ist nicht mehr offen.", 409)
        log.info("bluetooth: pairing of %s %s on the panel", req["address"], "accepted" if accept else "rejected")
        self.changed()
        self._publish()
        return {"ok": True, "accepted": accept}

    # ---- known devices -------------------------------------------------------------------------------------------
    def _known_device(self, address: str) -> dict:
        address = norm_addr(address)
        for d in self._devices:
            if d["address"] == address and d.get("paired"):
                return d
        raise SoundError("unknown_device", "Dieses Gerät ist nicht gekoppelt.", 404)

    def connect(self, address: str) -> dict:
        """Connect a known phone from the Pi (one at a time: another connected one is disconnected first). Answers at
        once; the connection itself may take seconds (the snapshot shows ``busy`` and then ``connected``)."""
        address = norm_addr(address)

        def run() -> dict:
            self._need_adapter()
            self._known_device(address)
            for d in self._devices:
                if d.get("connected") and d["address"] != address:
                    self._call("Trennen", lambda a=d["address"]: self.backend.disconnect(a))
            self.busy = {"action": "connect", "address": address}
            self._publish()
            try:
                self._call("Verbinden", lambda: self.backend.connect(address, CONNECT_TIMEOUT_S))
            finally:
                self.busy = None
                self._poll()
            return {"ok": True, "connected": address}
        self._check_known(address)
        return self._submit(run, wait=0.2)

    def disconnect(self, address: str) -> dict:
        address = norm_addr(address)

        def run() -> dict:
            self._need_adapter()
            self._known_device(address)
            self._call("Trennen", lambda: self.backend.disconnect(address))
            self._poll()
            return {"ok": True, "connected": None}
        self._check_known(address)
        return self._submit(run)

    def remove(self, address: str) -> dict:
        """Unpair and forget: BlueZ removes the pairing (the phone must pair again), the list forgets it."""
        address = norm_addr(address)

        def run() -> dict:
            self._need_adapter()
            if not any(d["address"] == address for d in self._devices) and address not in self._known:
                raise SoundError("unknown_device", "Dieses Gerät ist nicht gekoppelt.", 404)
            if any(d["address"] == address for d in self._devices):
                self._call("Entfernen", lambda: self.backend.remove(address))
            with self._mu:
                self._known.pop(address, None)
            self._accepted.discard(address)
            self._save()
            log.info("bluetooth: %s removed", address)
            self._poll()
            return {"ok": True, "removed": address}
        self._check_known(address)
        return self._submit(run)

    def _check_known(self, address: str) -> None:
        """Before queueing: refuse an address that is neither paired nor in the list (cached state, no BlueZ call)."""
        if self.backend is None:
            raise SoundError("not_installed", "Bluetooth ist nicht eingerichtet (deploy/bluetooth.sh).", 409)
        if self._opened and self._adapter is not None and address not in self._known and \
                not any(d["address"] == address and d.get("paired") for d in self._devices):
            raise SoundError("unknown_device", "Dieses Gerät ist nicht gekoppelt.", 404)

    # ---- AVRCP ------------------------------------------------------------------------------------------------
    def control(self, action: str, locked: bool = False) -> dict:
        """Prev, play/pause, next on the connected phone. Under MUSIK STOPP only a pause is allowed."""
        if action not in ACTIONS:
            raise SoundError("bad_request", "Unbekannte Aktion.", 400)
        con = self.connected()
        if con is None or self._player is None:
            raise SoundError("not_supported", "Kein Bluetooth-Gerät mit Steuerung verbunden.", 501)
        cmd = {"prev": "previous", "next": "next"}.get(action) or ("pause" if self._playing() else "play")
        if locked and cmd != "pause":
            raise SoundError("locked", "MUSIK STOPP ist aktiv.", 423)
        address = con["address"]

        def run() -> dict:
            self._call("Steuern", lambda: self.backend.player_cmd(address, cmd))
            if cmd in ("play", "pause") and self._player is not None:
                self._player = {**self._player, "status": "playing" if cmd == "play" else "paused"}
            self._resume = False if cmd == "pause" else self._resume
            self.changed()
            return {"ok": True, "command": cmd}
        return self._submit(run)

    def _pause_phone(self, why: str) -> bool:
        """On the Bluetooth thread: AVRCP pause when the phone plays. True when it was paused."""
        con = self.connected()
        if con is None or not self._playing():
            return False
        try:
            self.backend.player_cmd(con["address"], "pause")
        except BackendError as e:
            self._set_error("bluez_failed", e)
            return False
        self._player = {**(self._player or {}), "status": "paused"}
        log.info("bluetooth: phone paused (%s)", why)
        return True

    def pause_for_local(self) -> None:
        """Local music starts from the player (playlist, USB): only one music source plays, the phone pauses (it is
        muted by the level anyway). Never waits."""
        if self.backend is None or not self.playing():
            return
        try:
            self._submit(lambda: self._pause_phone("local music"), wait=None)
        except SoundError:
            pass

    # ---- MUSIK STOPP / MUSIK START ---------------------------------------------------------------------
    def lock(self) -> None:
        """MUSIK STOPP: the stream at 0 at once (the level thread, never behind a BlueZ call), then AVRCP pause."""
        with self._mu:
            self._held = True
        self.mute_now()
        if self.backend is None or self.connected() is None:
            return

        def run() -> None:
            with self._mu:
                if not self._held:              # MUSIK START came before this (queued) pause ran: nothing to pause
                    return
            if self._pause_phone("MUSIK STOPP"):
                with self._mu:
                    held, resume = self._held, self._want_resume
                    if held:
                        self._resume = True
                if not held and resume:         # MUSIK START came while the pause call was in flight: play again
                    self._play_phone()
        try:
            self._submit(run, prio=True, wait=None)
        except SoundError:
            pass

    def _play_phone(self) -> None:
        """On the Bluetooth thread: AVRCP play of the connected phone."""
        con = self.connected()
        if con is None:
            return
        try:
            self.backend.player_cmd(con["address"], "play")
            self._player = {**(self._player or {}), "status": "playing"}
        except BackendError as e:
            self._set_error("bluez_failed", e)

    def unlock(self, resume: bool = True) -> None:
        """MUSIK START: a phone that MUSIK STOPP paused plays again (with ``resume``); the level ramps up by itself."""
        self._kick_level()
        with self._mu:
            self._held = False
            self._want_resume = bool(resume)
            was, self._resume = self._resume, False
        if not was or not resume or self.connected() is None:
            return
        try:
            self._submit(self._play_phone, wait=None)
        except SoundError:
            pass

    # ---- the level --------------------------------------------------------------------------------------------
    def set_target(self, level: float) -> None:
        """The sound worker's target for the phone's stream (0..1). Cheap: never a pactl or BlueZ call here."""
        level = max(0.0, min(1.0, float(level)))
        with self._lv_cv:
            changed = abs(level - self._lv_target) > 1e-6
            self._lv_target = level
        if changed:
            self._kick_level()

    def mute_now(self) -> None:
        if self.backend is None:            # no Bluetooth on this system: no stream, no pactl
            return
        if not self._threads:
            if self.connected() is not None:
                try:
                    self.level.apply(0.0, immediate=True)
                except Exception:
                    log.exception("bluetooth: stream not muted")
            return
        with self._lv_cv:
            self._lv_mute = True
        self._kick_level()

    def _kick_level(self) -> None:
        """Wake the level thread; without a connected phone (and no MUSIK STOPP pending) there is nothing to set."""
        if self.backend is None or (self.connected() is None and not self._lv_mute):
            return
        if not self._threads:
            if self.connected() is not None:
                with self._lv_cv:
                    target = self._lv_target
                self.level.apply(target)
            return
        with self._lv_cv:
            self._lv_kick = True
            if self._closing:
                return
            if self._lv_thread is None or not self._lv_thread.is_alive():
                self._lv_thread = threading.Thread(target=self._level_loop, name="sound-bt-level", daemon=True)
                self._lv_thread.start()
            self._lv_cv.notify()

    def level_tick(self) -> None:
        """One level step (the level thread; tests without threads call it)."""
        with self._lv_cv:
            mute, target = self._lv_mute, self._lv_target
            self._lv_mute = False
        if self.connected() is None and not mute:
            return
        self.level.apply(0.0 if mute else target, immediate=mute)

    def _level_loop(self) -> None:
        logged = False
        while True:
            with self._lv_cv:
                if self._closing:
                    return
                self._lv_kick = False
            try:
                self.level_tick()
            except Exception:
                if not logged:
                    log.exception("bluetooth: level step failed")
                logged = True
            with self._lv_cv:
                if self._closing:
                    return
                if self._lv_mute or self._lv_kick:
                    continue
                if self.connected() is None:
                    self._lv_thread = None
                    return
                wait = LEVEL_EVERY_S if self.level.moving() else (LOCKED_RECHECK_S if self._is_locked() else RECHECK_S)
                self._lv_cv.wait(wait)


def _answer(fut: concurrent.futures.Future, value: bool) -> None:
    if not fut.done():
        try:
            fut.set_result(value)
        except concurrent.futures.InvalidStateError:
            pass
