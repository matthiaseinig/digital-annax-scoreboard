"""The light service: one worker thread between the scoreboard and Daslight (docs/LIGHTS.md, "Isolation").

* The engine listener only appends the snapshot to a bounded deque and wakes the worker: no lock, no I/O, so the
  board never waits for the lights. The sound process detects the same snapshots, so the goal song and the goal light
  start from the same snapshot.
* The worker runs its own ``EventDetector`` (stadionuhr/sound/events.py), applies the rules (rules.py) and talks to
  Daslight through a driver whose every call has a socket timeout. Nothing here can block the engine or the sound.
* Never late: every automatic press (the goal's first one and the light after the Torjubel) is judged on the clock
  right before it is sent; later than ``MAX_LATE_S`` after its snapshot (or its due time), or a snapshot that arrived
  while Daslight was not online (``_epoch``), and it is dropped and counted (a goal light 20 s late is worse than
  none). Offline: reconnect every 3 s for a minute, then every 15 s.
* Ownership: the Pi switches off only the buttons it switched on itself (persisted, so also after a restart or a
  reconnect), and gives a button up when Daslight shows it went off (the operator switched it off). Right before
  every automatic on-press the worker re-reads show.json (one round trip, the driver's timeouts; failing = offline,
  no press): a button that is on and not the Pi's (the operator's) is never adopted, and no automatic press lights a
  goal light while the operator's other goal light (same bank) is on.
* Blocks (master switch, Eisdisco, shootout, preset) are checked again before every automatic press.
* Opt-in per game (owner 2026-11-22): the server calls ``new_game()`` from the endpoints that start a new game
  ("Neues Spiel", a preset pick). It switches the master switch off and ends a running goal sequence. Nothing is
  inferred from the board: a corrected clock or goal, a restart and a restored game leave the switch as it is.
* A reconnect ("Neu verbinden", a new Daslight address) ends a running sequence like going offline does.
"""

from __future__ import annotations

import base64
import concurrent.futures
import contextlib
import hashlib
import logging
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from ..sound.events import EventDetector
from . import rules, touch
from .driver import (
    CONFIRMED,
    DriverError,
    LightDriver,
    TouchDriver,
    discover,
    local_broadcasts,
)
from .hallhook import HallHook
from .settings import LightSettings
from .shelly import ShellyController

log = logging.getLogger(__name__)

STATE_QUEUE_MAX = 64          # snapshots waiting for the worker; more = the worker fell behind (resync)
MAX_LATE_S = 2.0              # an automatic light later than this after its snapshot is dropped
CONFIRM_S = 0.8               # re-read show.json this long after a press
POLL_S = 3.0                  # Daslight pushes nothing reliably: poll show.json
KEEPALIVE_S = 20.0            # the probe again, like the phone app
BACKOFF_FAST_S, BACKOFF_SLOW_S, BACKOFF_FAST_FOR_S = 3.0, 15.0, 60.0
TEST_HOLD_S = 3.0             # the test button switches the role's button on for this long
MAX_OWNED = 3                 # automatic presses stop at three Pi-owned scenes (Express mode warns at four)
MAX_PRESSES_PER_S = 10
CALL_TIMEOUT_S = 6.0


class LightError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class LightService:
    def __init__(self, settings: LightSettings, driver_factory: Callable[[str], LightDriver] | None = None,
                 clock: Callable[[], float] = time.monotonic, discover_fn: Callable[[], list[dict]] | None = None,
                 fixed_host: str | None = None, simulator: Any = None, shelly: ShellyController | None = None,
                 hook_clock: Callable[[], float] = time.monotonic):
        self.settings = settings
        self.shelly = shelly or ShellyController(settings)    # the hall light: never touched by the worker
        self.hall_hook = HallHook(self.shelly, clock=hook_clock)                 # the Shelly's webhook (hallhook.py)
        self.driver_factory = driver_factory or (lambda host: TouchDriver(host))
        self.clock = clock
        self.discover_fn = discover_fn
        self.fixed_host = fixed_host          # the simulator's address in ``serve --mock``
        self.simulator = simulator
        self.driver: LightDriver | None = None
        self.detector = EventDetector()
        self.rules = rules.GoalRules()
        self._states: deque[tuple[float, dict, int | None]] = deque()   # (when, snapshot, online epoch or None)
        self._epoch = 0                                 # +1 per Daslight session; a snapshot of another one is stale
        self._resync = False
        self._cmds: queue.SimpleQueue = queue.SimpleQueue()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_state: dict = {}
        self.owned: set[str] = set(settings.owned())
        self._seen_on: set[str] = set()
        self.manual: set[str] = set()                 # lit by a manual press of a manual-only role (bench_home): not owned
        self._cleanup_owned = bool(self.owned)        # left over from before a restart: switch off on connect
        self._waiters: dict[str, list[concurrent.futures.Future]] = {}
        self._test_off: dict[str, float] = {}          # uuid -> when the test press goes off again
        self._presses: deque[float] = deque()
        self.connection = "unconfigured"
        self._host: str | None = None
        self._offline_since: float | None = None
        self._next_connect = 0.0
        self._next_poll = 0.0
        self._next_keepalive = 0.0
        self._confirm_due: float | None = None
        self.error: str | None = None
        self.dropped = 0
        self.dropped_last: str | None = None
        self.unconfirmed = 0
        self._warn: str | None = None
        self._err_logged: dict[str, float] = {}
        self._snap: dict = {}
        self._small: dict = {"configured": False}
        # the last raw answers of Daslight for the capture download (issue #236); written by the worker (the probe
        # reply, show.json) and by ``discover`` (the API thread), each a whole new tuple, read by ``capture``
        self._cap_discovery: tuple[float, list[dict]] | None = None
        self._cap_reply: tuple[bytes, float | None] | None = None
        self._cap_show: tuple[bytes, float | None, int] | None = None
        self._diag_cache: tuple[tuple, dict] | None = None
        self._publish()

    # ---- wiring -------------------------------------------------------------------------------------------------
    @classmethod
    def with_simulator(cls, settings: LightSettings, sim: Any = None, **kw) -> LightService:
        """``serve --mock``: a loopback simulator with the rink's Touch page stands in for the Daslight PC (tests may
        hand in their own, e.g. one serving the Eisdisco show)."""
        from .sim import DaslightSimulator
        sim = sim or DaslightSimulator()
        return cls(settings, driver_factory=lambda host: TouchDriver(host, sim.discovery_port, sim.tcp_port),
                   discover_fn=lambda raw=None: discover(["127.0.0.1"], port=sim.discovery_port, wait_s=0.5, raw=raw),
                   fixed_host="127.0.0.1", simulator=sim, **kw)

    def attach(self, engine: Any) -> None:
        orig = engine.state

        def with_lights() -> dict:
            s = orig()
            s["lights"] = self._small
            s["hall_light"] = self.shelly.peek()   # the hall light's last known state: no I/O (shelly.peek)
            return s

        engine.state = with_lights
        engine.add_listener(self.on_engine_event)

    def on_engine_event(self, event: dict) -> None:
        """The engine listener (runs on the asyncio loop): append and wake. No lock, no I/O."""
        if event.get("type") != "state":
            return
        self._states.append((self.clock(), event["state"], self._epoch if self.connection == "online" else None))
        if len(self._states) > STATE_QUEUE_MAX:
            with contextlib.suppress(IndexError):
                self._states.popleft()
            self._resync = True
        self._wake.set()

    def start(self) -> None:
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="lights", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(5)
            self._thread = None
        if self.driver is not None:
            self.driver.close()
        if self.simulator is not None:
            self.simulator.close()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            try:
                self.step()
            except Exception:  # noqa: BLE001 - the worker must keep running; logged at most every 30 s
                self._log_once("step", "lights: worker step failed", exc=True)
            self._wake.wait(self._sleep_for())

    def _sleep_for(self) -> float:
        now = self.clock()
        due = [t for t in (self.rules.next_due(), self._confirm_due, *self._test_off.values()) if t is not None]
        if self.connection in ("online",):
            due += [self._next_poll, self._next_keepalive]
        elif self._host:
            due.append(self._next_connect)
        return max(0.02, min([1.0, *(t - now for t in due)]))

    def _log_once(self, kind: str, msg: str, *args, exc: bool = False) -> None:
        now = self.clock()
        if now - self._err_logged.get(kind, -1e9) >= 30:
            self._err_logged[kind] = now
            (log.exception if exc else log.warning)(msg, *args)

    # ---- calls from the API (any thread) ------------------------------------------------------------------------
    def call(self, op: str, timeout: float = CALL_TIMEOUT_S, **args) -> Any:
        """Run ``op`` on the worker and wait for its result. Raises LightError."""
        self.start()
        fut: concurrent.futures.Future = concurrent.futures.Future()
        self._cmds.put((op, args, fut))
        self._wake.set()
        try:
            return fut.result(timeout)
        except concurrent.futures.TimeoutError:
            raise LightError("timeout", "Daslight hat nicht rechtzeitig geantwortet", 504) from None

    def status(self) -> dict:
        return self._snap

    def discover(self) -> list[dict]:
        """Daslight PCs that answer the probe (runs in the caller's thread, its own socket). The raw replies are kept
        for the capture download."""
        raw: list[dict] = []
        if self.discover_fn is not None:
            found = self.discover_fn(raw=raw)
        else:
            host = self.settings.get()["pc"]["host"]
            targets = [*local_broadcasts(), "255.255.255.255", *([host] if host else [])]
            found = discover(list(dict.fromkeys(targets)), raw=raw)
        self._cap_discovery = (time.time(), raw)
        return found

    def capture(self) -> dict:
        """The capture download (admin, issue #236): the last raw discovery replies, the probe reply of the session and
        the last show.json exactly as Daslight sent it, with the diagnosis read from it. No secrets: Daslight has no
        login, and nothing of the Shelly or the settings is in it."""
        snap = self._snap
        out: dict[str, Any] = {
            "kind": "stadionuhr-daslight-capture", "format": 1, "created": _iso(time.time()),
            "stadionuhr": _version(), "simulator": self.simulator is not None, "host": snap.get("host"),
            "name": snap.get("name"), "connection": snap.get("connection"), "error": snap.get("error"),
            "discovery": None, "probe_reply": None, "show_json": None, "diagnosis": None}
        if self._cap_discovery is not None:
            at, replies = self._cap_discovery
            out["discovery"] = {"at": _iso(at), "replies": [
                {"ip": r["ip"], "hex": r["data"].hex(), "parsed": touch.parse_discovery(r["data"])} for r in replies]}
        if self._cap_reply is not None:
            data, at = self._cap_reply
            out["probe_reply"] = {"at": _iso(at), "hex": data.hex(), "parsed": touch.parse_discovery(data)}
        if self._cap_show is not None:
            data, at, chunks = self._cap_show
            try:
                text: str | None = data.decode("utf-8")
            except UnicodeDecodeError:
                text = None
            # once: as text when it is UTF-8 (the normal case), as base64 only when it is not
            out["show_json"] = {"at": _iso(at), "bytes": len(data), "chunks": chunks,
                                "sha256": hashlib.sha256(data).hexdigest(), "text": text,
                                "base64": base64.b64encode(data).decode("ascii") if text is None else None}
            try:
                out["diagnosis"] = touch.summarize(touch.parse_json(data))
            except ValueError as e:
                out["diagnosis"] = {"problem": "unreadable", "message": str(e)[:200]}
        return out

    def _keep_capture(self, driver: Any) -> None:
        """Remember the driver's last raw answers (also of a failed session: the driver is dropped then)."""
        reply = getattr(driver, "last_reply", None)
        if isinstance(reply, bytes):
            self._cap_reply = (reply, getattr(driver, "last_reply_at", None))
        show = getattr(driver, "last_show", None)
        if isinstance(show, bytes) and len(show) <= touch.MAX_FILE:   # the assembler's cap, kept once
            self._cap_show = (show, getattr(driver, "last_show_at", None), getattr(driver, "last_show_chunks", 1))

    def new_game(self) -> None:
        """A new game starts ("Neues Spiel", a preset pick; the server calls this from any thread). Owner 2026-11-22:
        light automation is opt-in per game. The master switch goes off at once (settings lock and one small file
        write, never Daslight); the worker then ends a running goal sequence, whose light goes off (only the Pi's own
        buttons are switched). The operator switches it on again for this game."""
        if self.settings.get().get("auto"):
            try:
                self.settings.update({"auto": False})
            except OSError as e:                     # kept in memory; the next write retries
                log.warning("lights: new game, settings not written (%s)", e)
            log.info("lights: new game, Licht automatisch is off until the operator switches it on")
        self._cmds.put(("new_game", {}, None))
        self._wake.set()

    def settings_changed(self, before: dict, after: dict) -> None:
        self._cmds.put(("settings", {"before": before, "after": after}, None))
        self._wake.set()

    # ---- the worker ---------------------------------------------------------------------------------------------
    def step(self) -> None:
        now = self.clock()
        settings = self.settings.get()
        self._commands(now, settings)
        self._feed(self.settings.get())
        seq, tnow = self.rules.seq, self.clock()     # a command (a reconnect) can take seconds: judge on the clock
        if seq is not None:
            self._execute(self.rules.tick(tnow), tnow, automatic=True, since=seq["until"], event="goal_" + seq["team"])
        for uuid, at in list(self._test_off.items()):
            if now >= at:
                del self._test_off[uuid]
                self._switch_off(uuid, now)
        self._maintain(now, settings)
        self._publish()                      # re-read: a new game may have switched the master off

    def _target_host(self, settings: dict) -> str | None:
        return self.fixed_host or settings["pc"]["host"]

    def _commands(self, now: float, settings: dict) -> None:
        while True:
            try:
                op, args, fut = self._cmds.get_nowait()
            except queue.Empty:
                return
            try:
                result = getattr(self, "_op_" + op)(now, settings, **args)
            except LightError as e:
                if fut is not None:
                    fut.set_exception(e)
                continue
            except Exception as e:  # noqa: BLE001 - one bad command never kills the worker
                self._log_once("cmd", "lights: command %s failed", op, exc=True)
                if fut is not None:
                    fut.set_exception(LightError("failed", str(e), 500))
                continue
            if fut is None:
                continue
            if isinstance(result, concurrent.futures.Future):
                result.add_done_callback(lambda f, fut=fut: _chain(f, fut))
            else:
                fut.set_result(result)

    def _feed(self, settings: dict) -> None:
        while self._states:
            try:
                t, state, epoch = self._states.popleft()
            except IndexError:
                break
            resync, self._resync = self._resync, False
            events = self.detector.feed(state, resync=resync)
            prev, self._last_state = self._last_state, state
            seq = self.rules.seq
            if seq and prev and _score(state, seq["team"]) < _score(prev, seq["team"]):
                self._cancel_sequence()              # the goal was taken back: its light goes off at once
            for ev in events:
                self._event(ev, t, epoch, state, settings)

    def _cancel_sequence(self) -> None:
        offs = self.rules.cancel()
        if self.connection == "online":
            self._execute(offs, self.clock(), automatic=True)   # switching off is never "late"

    def _event(self, ev: str, t: float, epoch: int | None, state: dict, settings: dict) -> None:
        if ev == "clock_start":
            self._cancel_sequence()
            return
        if ev not in ("goal_home", "goal_guest", "game_end") or rules.auto_block(settings, state):
            return
        now = self.clock()
        if self.connection != "online" or epoch != self._epoch:
            self._drop(ev, "offline")                # arrived while Daslight was offline: never pressed later
        elif now - t > MAX_LATE_S:
            self._drop(ev, "late")
        else:
            self._execute(self.rules.on_event(ev, state, settings, now), now, automatic=True, since=t, event=ev)

    def _drop(self, ev: str, why: str) -> None:
        self.dropped += 1
        self.dropped_last = ev
        self._log_once("drop-" + why, "lights: %s dropped (%s); later ones of this kind are counted only", ev, why)

    # ---- presses ------------------------------------------------------------------------------------------------
    def resolve_role(self, role: str, settings: dict | None = None, btns: list[dict] | None = None) -> str | None:
        """The Touch button of a role: the picked uuid while the show has it, else the one button with the role's
        label (a show saved again keeps its labels, not always its uuids)."""
        settings = settings or self.settings.get()
        if btns is None:
            btns = self.driver.buttons() if self.driver is not None and self.connection == "online" else []
        m = settings["mapping"].get(role) or {}
        if m.get("uuid") and any(b["uuid"] == m["uuid"] for b in btns):
            return m["uuid"]
        label = m.get("label") or rules.DEFAULT_LABELS.get(role)
        hits = [b["uuid"] for b in btns if b["label"] == label]
        return hits[0] if len(hits) == 1 else None

    def scene_uuid(self, label: str, settings: dict, btns: list[dict]) -> str | None:
        """The Touch button of an Einlauf scene by its Licht page label (same lookup as light.js sceneButton): the picked
        uuid while the show has it, else the one button with the scene's show name; a label that is no scene is taken as a
        show button name."""
        label = (label or "").strip()
        sc = next((x for x in settings.get("scenes") or [] if x["label"] == label), None) or {"uuid": None, "label": label, "match": label}
        if sc.get("uuid") and any(b["uuid"] == sc["uuid"] for b in btns):
            return sc["uuid"]
        name = (sc.get("match") or (sc["label"] if not sc.get("uuid") else "") or "").strip()
        hits = [b["uuid"] for b in btns if b["label"].strip() == name] if name else []
        return hits[0] if len(hits) == 1 else None

    def _rate_ok(self, now: float, exempt: bool = False) -> bool:
        while self._presses and now - self._presses[0] >= 1.0:
            self._presses.popleft()
        if len(self._presses) >= MAX_PRESSES_PER_S and not exempt:
            return False
        self._presses.append(now)
        return True

    def _known_on(self, uuid: str) -> bool:
        """The button's state as far as the Pi knows: its own press not yet confirmed, else the last read show."""
        want = [p.want for p in getattr(self.driver, "pending", []) if p.uuid == uuid]
        if want:
            return want[-1]
        return bool(next((b["on"] for b in self.driver.buttons() if b["uuid"] == uuid), False))

    def _press(self, uuid: str, on: bool, now: float) -> None:
        if self.driver is None or self.connection != "online":
            raise LightError("offline", "Daslight ist nicht verbunden", 503)
        # switching off one of the Pi's own scenes is bounded by the owned set and must never be refused (a refused
        # off-press is not retried: the scene would stay on)
        if not self._rate_ok(now, exempt=not on and (uuid in self.owned or uuid in self.manual)):
            raise LightError("rate", "Zu viele Lichtbefehle in einer Sekunde", 429)
        was_on = self._known_on(uuid)
        try:
            self.driver.press(uuid, on)
        except DriverError as e:
            if e.code == "offline":
                self._offline(now, e.message)
                raise LightError("offline", e.message, 503) from e
            raise LightError(e.code, e.message, 409) from e
        if on:
            if not was_on:
                # already on: the operator's (or already the Pi's), not adopted. The bench light is manual: it is
                # tracked apart, so the reconnect cleanup and MAX_OWNED never see it, only "Licht aus" does
                (self.manual if self._is_manual(uuid) else self.owned).add(uuid)
        else:
            self.owned.discard(uuid)
            self.manual.discard(uuid)
            self._seen_on.discard(uuid)
            self._test_off.pop(uuid, None)
        self.settings.set_owned(sorted(self.owned))
        due = now + CONFIRM_S
        self._confirm_due = due if self._confirm_due is None else min(self._confirm_due, due)

    def _is_manual(self, uuid: str) -> bool:
        return uuid == self.resolve_role("bench_home", self.settings.get())

    def _switch_off(self, uuid: str, now: float) -> bool:
        if (uuid not in self.owned and uuid not in self.manual) or self.connection != "online":
            return False
        try:
            self._press(uuid, False, now)
        except LightError as e:
            self._log_once("off", "lights: switching off failed: %s", e.message)
            return False
        return True

    def _execute(self, actions: list[rules.Action], now: float, automatic: bool, since: float | None = None,
                 event: str | None = None) -> None:
        """``since``: when the automatic presses became due (the snapshot, or the end of the Torjubel); an on-press
        later than ``MAX_LATE_S`` after it is dropped, and so is the rest of the sequence."""
        settings = self.settings.get()
        for op, role in actions:
            uuid = self.resolve_role(role, settings)
            if uuid is None:
                self._warn = f"Rolle {role} ist keiner Daslight-Schaltfläche zugeordnet"
                continue
            if op == "off":
                self._switch_off(uuid, now)
                continue
            if automatic:
                why = self._auto_refusal(role, uuid, settings, since)
                if why == "offline":                  # the re-read failed: the sequence ended with the session
                    self._drop(event or role, "offline")
                    return
                if why in ("block", "late"):
                    if why == "late":
                        self._drop(event or role, "late")
                    self._cancel_sequence()           # nothing of this goal is pressed later
                    return
                if why is not None:
                    self._log_once("skip-" + why, "lights: %s not pressed: %s", role, why)
                    continue
                if len(self.owned) >= MAX_OWNED and uuid not in self.owned:
                    self._log_once("max", "lights: %d Pi scenes already on, %s not pressed", MAX_OWNED, role)
                    continue
            try:
                self._press(uuid, True, self.clock())
            except LightError as e:
                self._log_once("press", "lights: %s not pressed: %s", role, e.message)
                if e.code == "offline":
                    return

    def _auto_refusal(self, role: str, uuid: str, settings: dict, since: float | None) -> str | None:
        """Why an automatic on-press must not be sent now: "block" (master off, Eisdisco, shootout, preset: checked
        again before every press, the Torjubel hold included), "late", "offline" (the show could not be re-read),
        "operator" (the button is already on and not the Pi's: pressing would adopt the operator's scene), "bank" (the
        operator's other goal light is on; the goal lights share a bank, so lighting this one would switch the
        operator's off). None: press.

        "operator" and "bank" are judged on show.json read again right here (one round trip with the driver's
        timeouts), not on the last 3 s poll: the operator may have lit the button a moment ago."""
        if rules.auto_block(settings, self._last_state):
            return "block"
        if since is not None and self.clock() - since > MAX_LATE_S:
            return "late"
        if self.driver is None or self.connection != "online":
            return "offline"
        self._poll(self.clock())
        if self.connection != "online":
            return "offline"
        if rules.auto_block(self.settings.get(), self._last_state):
            return "block"                            # master off ("Neues Spiel", Licht page) during the re-read
        if since is not None and self.clock() - since > MAX_LATE_S:
            return "late"                             # the re-read took too long
        if uuid not in self.owned and self._known_on(uuid):
            return "operator"
        partner = rules.GOAL_PARTNER.get(role)
        if partner:
            puuid = self.resolve_role(partner, settings)
            if puuid is not None and puuid not in self.owned and self._known_on(puuid):
                return "bank"
        return None

    def _wait_confirm(self, uuid: str) -> concurrent.futures.Future:
        fut: concurrent.futures.Future = concurrent.futures.Future()
        self._waiters.setdefault(uuid, []).append(fut)
        return fut

    # ---- operations (worker thread, called through ``call``) ----------------------------------------------------
    def _op_press(self, now: float, settings: dict, uuid: str, on: bool | None = None) -> Any:
        if self.driver is None or self.connection != "online":
            raise LightError("offline", "Daslight ist nicht verbunden", 503)
        if on is None:
            state = next((b["on"] for b in self.driver.buttons() if b["uuid"] == uuid), None)
            if state is None:
                raise LightError("unknown_button", "Diese Schaltfläche gibt es in der Daslight-Show nicht", 404)
            on = not state
        self._press(uuid, on, now)
        return self._wait_confirm(uuid)

    def _op_role(self, now: float, settings: dict, role: str, on: bool | None = None, test: bool = False) -> Any:
        uuid = self.resolve_role(role, settings)
        if uuid is None:
            raise LightError("unmapped", "Diese Rolle ist keiner Daslight-Schaltfläche zugeordnet", 409)
        fut = self._op_press(now, settings, uuid, True if test else on)
        if test:
            self._test_off[uuid] = now + TEST_HOLD_S
        return fut

    def _op_entrance(self, now: float, settings: dict, scene: str, stop: bool = False) -> dict:
        """The Daslight part of the pregame Einlauf: the Einlauf scene on; ``stop``: the scene off again (the Pi's own
        press only). The hall light is the Shelly's (shelly.py), the server switches it. Offline: refused 503, the caller
        stays silent (a missing Daslight PC is a normal state)."""
        if self.driver is None or self.connection != "online":
            raise LightError("offline", "Daslight ist nicht verbunden", 503)
        btns = self.driver.buttons()
        out = {"scene": "none"}
        sc = self.scene_uuid(scene, settings, btns) if scene else None
        if stop:
            if sc is not None:
                out["scene"] = "off" if self._switch_off(sc, now) else "none"
            return out
        if scene:
            if sc is None:
                out["scene"] = "missing"
            else:
                self._press(sc, True, now)
                out["scene"] = "on"
        return out

    def _op_all_off(self, now: float, settings: dict) -> dict:
        self.rules.cancel()
        self._test_off.clear()
        if self.connection != "online":
            raise LightError("offline", "Daslight ist nicht verbunden: ausgeschaltet wird nach dem Wiederverbinden", 503)
        n = sum(1 for uuid in sorted(self.owned | self.manual) if self._switch_off(uuid, now))
        return {"switched_off": n}

    def _op_new_game(self, now: float, settings: dict) -> None:
        """See ``new_game``: the master switch is already off; end a running sequence (offline: it simply ends, the
        Pi's buttons go off in the cleanup after the reconnect)."""
        self._cancel_sequence()

    def _op_reconnect(self, now: float, settings: dict) -> dict:
        self._disconnect()                   # ends a running sequence
        self._next_connect = now
        self._offline_since = None
        self._maintain(now, settings)
        return {"connection": self.connection}

    def _op_settings(self, now: float, settings: dict, before: dict, after: dict) -> None:
        if before["pc"]["host"] != after["pc"]["host"]:
            self._disconnect()
            self._next_connect = now
            self._offline_since = None
        if before.get("auto") and not after.get("auto"):
            self._execute(self.rules.cancel(), now, automatic=True)

    # ---- connection ---------------------------------------------------------------------------------------------
    def _disconnect(self) -> None:
        """Close the session ("Neu verbinden", a new address). Like going offline: a running sequence ends (no goal
        light after the hold from the next session), the Pi's buttons go off in the cleanup after the connect."""
        if self.driver is not None:
            self.driver.close()
        self.driver = None
        self._end_session("Verbindung zu Daslight wurde neu aufgebaut")
        self.connection = "offline" if self._host else "unconfigured"

    def _end_session(self, message: str) -> None:
        self.rules.cancel()                  # nothing can be switched now; owned buttons go off after the reconnect
        self._cleanup_owned = self._cleanup_owned or bool(self.owned)
        self._confirm_due = None
        for futs in self._waiters.values():
            for f in futs:
                if not f.done():
                    f.set_exception(LightError("offline", message, 503))
        self._waiters.clear()

    def _offline(self, now: float, message: str) -> None:
        if self.driver is not None:
            self.driver.close()
        was = self.connection
        self.connection = "offline"
        self.error = message
        self._end_session(message)
        if self._offline_since is None:
            self._offline_since = now
        fast = now - self._offline_since < BACKOFF_FAST_FOR_S
        self._next_connect = now + (BACKOFF_FAST_S if fast else BACKOFF_SLOW_S)
        if was == "online":
            log.warning("lights: Daslight offline (%s)", message)

    def _maintain(self, now: float, settings: dict) -> None:
        host = self._target_host(settings)
        if host != self._host:
            self._disconnect()
            self._host = host
            self._next_connect = now
            self._offline_since = None
        if not host:
            self.connection = "unconfigured"
            return
        if self.connection != "online":
            if now >= self._next_connect:
                self._connect(now)
            return
        if now >= self._next_keepalive:
            self._next_keepalive = now + KEEPALIVE_S
            self.driver.keepalive()
        if now >= self._next_poll or (self._confirm_due is not None and now >= self._confirm_due - 1e-6):
            self._poll(now)

    def _connect(self, now: float) -> None:
        self.connection = "connecting"
        self.driver = self.driver_factory(self._host)
        try:
            self.driver.connect()
        except DriverError as e:
            self._keep_capture(self.driver)
            self.driver = None
            self._offline(now, e.message)
            return
        self._keep_capture(self.driver)
        now = self.clock()
        log.info("lights: connected to Daslight %s (%s), show %r", self._host, self.driver.remote_name,
                 self.driver.project)
        self._epoch += 1                     # before "online": a snapshot tagged online carries this session
        self.connection = "online"
        self.error = None
        self._offline_since = None
        self._next_poll = now + POLL_S
        self._next_keepalive = now + KEEPALIVE_S
        if self._cleanup_owned:
            self._cleanup_after_reconnect(now)

    def _cleanup_after_reconnect(self, now: float) -> None:
        """Switch off only what the Pi turned on and Daslight still shows on; forget the rest."""
        self._cleanup_owned = False
        for uuid in sorted(self.owned):
            on = next((b["on"] for b in self.driver.buttons() if b["uuid"] == uuid), None)
            if on:
                self._switch_off(uuid, now)
                if self.connection != "online":
                    return
        self.owned.clear()
        self._seen_on.clear()
        self.settings.set_owned([])

    def _poll(self, now: float) -> None:
        try:
            self.driver.refresh()
        except DriverError as e:
            self._keep_capture(self.driver)
            self._offline(now, e.message)
            return
        self._keep_capture(self.driver)
        self._next_poll = now + POLL_S
        state = {b["uuid"]: b["on"] for b in self.driver.buttons()}
        pending = {p.uuid for p in getattr(self.driver, "pending", [])}
        for uuid, want, result in self.driver.resolve(CONFIRM_S):
            if result != CONFIRMED:
                self.unconfirmed += 1
                self._log_once("unconfirmed", "lights: Daslight did not confirm a press (%s)", uuid)
            for f in self._waiters.pop(uuid, []):
                if not f.done():
                    f.set_result({"uuid": uuid, "on": want, "result": result})
        remaining = getattr(self.driver, "pending", [])
        self._confirm_due = min((p.at for p in remaining), default=None)
        if self._confirm_due is not None:
            self._confirm_due += CONFIRM_S
        changed = False
        for uuid in list(self.manual):
            if state.get(uuid):
                self._seen_on.add(uuid)
            elif (uuid in self._seen_on and uuid not in pending) or uuid not in state:
                self.manual.discard(uuid)             # switched off by the operator, or gone from the show
                self._seen_on.discard(uuid)
        for uuid in list(self.owned):
            if state.get(uuid):
                self._seen_on.add(uuid)
            elif uuid in self._seen_on and uuid not in pending:
                self.owned.discard(uuid)              # the operator switched it off: not ours any more
                self._seen_on.discard(uuid)
                self._test_off.pop(uuid, None)
                changed = True
            elif uuid not in state:
                self.owned.discard(uuid)              # gone from the show
                changed = True
        if changed:
            self.settings.set_owned(sorted(self.owned))

    # ---- status -------------------------------------------------------------------------------------------------
    def _publish(self, settings: dict | None = None) -> None:
        settings = settings or self.settings.get()
        st = self._last_state
        online = self.driver is not None and self.connection == "online"
        btns = self.driver.buttons() if online else []
        roles = {}
        for role in rules.ROLES:
            uuid = self.resolve_role(role, settings, btns) if online else None
            m = settings["mapping"].get(role) or {}
            b = next((x for x in btns if x["uuid"] == uuid), None)
            roles[role] = {"uuid": uuid, "label": b["label"] if b else (m.get("label") or rules.DEFAULT_LABELS[role]),
                           "picked": bool(m.get("uuid")), "found": b is not None, "on": bool(b and b["on"])}
        loaded = self.driver.project if online else None
        show_check = {"expected": settings["expected_show"], "loaded": loaded,
                      "match": {m: rules.show_matches(loaded, e) for m, e in settings["expected_show"].items()}}
        block = rules.auto_block(settings, st) if st else ("off" if not settings.get("auto") else None)
        seq = self.rules.active()
        if seq:
            seq = {"team": seq["team"], "side": seq["side"], "stage": seq["stage"],
                   "remaining_s": round(max(0.0, seq["until"] - self.clock()), 1)}
        configured = bool(self._target_host(settings))
        warning = None
        if configured and self.connection == "offline":
            warning = "offline"
        elif self.dropped:
            warning = "dropped"
        self._snap = {
            "configured": configured, "simulator": self.simulator is not None, "connection": self.connection,
            "host": self._target_host(settings), "name": self.driver.remote_name if online else settings["pc"]["name"],
            "project": self.driver.project if online else None, "error": self.error, "warning": warning,
            "dropped": self.dropped, "dropped_last": self.dropped_last, "unconfirmed": self.unconfirmed,
            "auto": bool(settings.get("auto")), "block": block, "home_starts_left": bool(settings["home_starts_left"]),
            "side": rules.side_view(st, settings) if st else rules.side_view({}, settings),
            "buttons": [{**b, "owned": b["uuid"] in self.owned} for b in btns],
            "roles": roles, "sequence": seq, "owned": len(self.owned), "hint": self._warn,
            "diag": self._diagnosis() if online else None, "show_check": show_check,
        }
        self._small = {"configured": configured, "connection": self.connection, "auto": bool(settings.get("auto")),
                       "game_light": rules.preset_enabled(settings, st.get("preset")),
                       "block": block, "owned": len(self.owned), "warning": warning}


    def _diagnosis(self) -> dict | None:
        """The admin's diagnosis of the live show (touch.summarize), plus when it was read. Daslight reports no
        version of its own: neither the discovery reply nor show.json carries one (docs/LIGHTS.md)."""
        fn = getattr(self.driver, "diagnosis", None)
        d = fn() if callable(fn) else None
        if d is None:
            return None
        at = getattr(self.driver, "last_show_at", None)
        key = (self.driver, self.connection, d, at)
        if self._diag_cache is None or self._diag_cache[0] != key:   # kept until the show or the connection changes
            self._diag_cache = (key, {**d, "read_at": _iso(at) if at else None})
        return self._diag_cache[1]


def _iso(t: float | None) -> str | None:
    if t is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _version() -> str | None:
    from .. import __version__
    return str(__version__)


def _score(state: dict, team: str) -> int:
    t = state.get(team)
    return t.get("score", 0) if isinstance(t, dict) else 0


def _chain(src: concurrent.futures.Future, dst: concurrent.futures.Future) -> None:
    if dst.done():
        return
    exc = src.exception()
    if exc is not None:
        dst.set_exception(exc)
    else:
        dst.set_result(src.result())
