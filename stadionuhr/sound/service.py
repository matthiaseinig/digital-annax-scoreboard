"""SoundService: library, board, mixer, rules and Bluetooth. Used by api_sound.py and attached to the engine.

Rules (docs/SOUND.md): an auto event plays the next tile of its bound playlist; the game clock starting in a period fades
out every music, and music started by hand is refused while it runs (issue #324; elsewhere the clock starting fades out
tiles with ``stop_at_faceoff`` and the stoppage and intermission music); the clock stopping starts the stoppage music (if bound and on),
and so does the end of a timeout with the clock still stopped (owner 2026-12-12, issue #339);
MUSIK STOPP (internal since issue #372: no key and no route sets it, a start never takes a saved one over) stops everything
within 0.5 s and locks all music and effects until it is unlocked; MUSIK START in a stoppage with nothing to resume starts the
stoppage music at once (issue #339).
An event song is never cut by background music or by a later event song (they wait for it), except by a goal of the
other team. An event may have a lead-in effect (``lead_id``): it plays first and the song follows, after it ended
(``combo`` "after") or with it (``together``, the lead-in ducks the song), ``gap_ms`` later. The song of a combo obeys
every rule of an event song: MUSIK STOPP, the faceoff and, for background music, the situation still lasting.

Isolation (docs/SOUND.md, "Isolation"): in production this class runs in its own OS process (``sound/daemon.py``);
the server talks to it through ``sound/client.py`` and never runs any of this code. Inside the sound process:

* One worker thread (``sound-worker``) owns the mixer and does the routine mpv IPC (fades, positions).
* ``on_state`` runs the EventDetector on every engine snapshot as it arrives, in order, and queues only the events
  (with the snapshot they came from) for the worker: detection does not depend on how late the worker is.
* ``snapshot()`` merges dicts that the worker and the Bluetooth thread published: no lock, no IPC. ``on_publish`` (the
  daemon's pusher) is called whenever they change.
* API actions are handed to the worker and waited for with a timeout (a hung player answers 503 instead of freezing
  anything else).
* MUSIK STOPP does not wait for the worker: it sets the lock flag, silences every voice in parallel straight at the
  player (volume 0 and pause, 150 ms budget, one thread per voice), kills (SIGKILL) every voice that did not confirm,
  queues the mixer bookkeeping and the Bluetooth mute, and only then persists the lock. In the sound
  process the server owns the lock (``adopt_lock``): it is applied here but never saved.
* A request's deadline (``handle(..., deadline=)``, the server's 503 time) also bounds the wait for the worker, and the
  worker does not start an action whose deadline passed: an action answered 503 never runs later.
* Bluetooth (``sound/bluetooth.py``): BlueZ calls on ``sound-bluetooth``, the phone's stream level (pactl) on
  ``sound-bt-level``. The worker only hands over the level target (``_bt_target``); MUSIK STOPP mutes it without waiting.
* Board, rotation and library have their own small locks (file writes only, never IPC).

With ``start_thread=False`` (tests) the same steps run inline in the caller, in the same order.
"""

from __future__ import annotations

import collections
import contextlib
import dataclasses
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from ..config import Config, atomic_write_json
from ..updater import Result, default_run
from .bluetooth import Bluetooth
from .board import (
    DISCO_ID,
    DISCO_NAME,
    EVENTS,
    FIGURE_ID,
    FREE_ID,
    MAX_BOARD_BYTES,
    MAX_DISCO_TRACKS,
    MAX_PLAYLIST_TILES,
    MAX_PLAYLISTS,
    MAX_TILES,
    MAX_SYNC_RECORD_BYTES,
    OWN_LISTS,
    SHUFFLE_DEFAULT,
    TRAINING_ID,
    Rotation,
    check_offsets,
    default_board,
    empty_sync_record,
    from_before_349,
    import_hockey,
    normalize_board,
    normalize_sync_record,
    order_defaults,
    origin_of,
    parse_json,
    sound_usages,
)
from .errors import SoundError
from .events import EventDetector, outcome, youth_game
from .library import Library
from .mixer import Mixer, Track, Voice
from .player import TONE, MpvPlayer, Player, PlayerError

log = logging.getLogger(__name__)

FACEOFF_FADE_MS = 1500        # the clock starts outside a period of the game (Eisdisco and its modes)
FACEOFF_CUT_MS = 0            # the game clock starts in a period: every music ends at once (#392)
RESUME_FADE_MS = 1000
STOPPAGE_DELAY_DEFAULT_S = 3.0
STOPPAGE_DELAY_MAX_S = 30.0
MANUAL_STOP_FADE_MS = 600
TICK_S = 0.05
STATE_QUEUE_MAX = 64          # snapshots with events waiting for the worker (events are rare: a few per minute)
API_WAIT_S = 1.8              # an API action waits this long for the worker, then answers 503 "busy" (the server
                              # gives up after 2 s, so the sound process answers first)
SILENCE_BUDGET_S = 0.15       # MUSIK STOPP: a voice must confirm volume 0 and pause within this, else it is killed
KILL_BUDGET_S = 0.1           # MUSIK STOPP: waiting for the killed voices to be reaped takes at most this
WORKER_IDLE_S = 5.0           # an idle worker (nothing plays, nothing due) ends; the next change starts a new one
MAX_PENDING_SONGS = 2         # event songs waiting behind a running event song
PREVIEW_LEVEL = 0.5           # "Vorhören über den Pi": the tile at half its level
PREVIEW_STOP_MS = 300
ONCE_PREFIX = "once-"          # the tile id of a library song the player plays outside every playlist (the Musik search, issue #257)
BACKGROUND = ("stoppage", "intermission", "postgame", "pregame")   # postgame, pregame: issue #349
CONTINUOUS = tuple(f"event:{n}" for n in BACKGROUND)   # background music: the next tile follows when one ends
TIMEOUT_EVENTS = ("timeout_home", "timeout_guest")      # the announcement jingle; the only music that plays in a timeout
TIMEOUT_ORIGINS = tuple(f"event:{n}" for n in TIMEOUT_EVENTS)
TIMEOUT_FADE_MS = 400         # a timeout fades the music out this fast (capped by the mixer's stop fade)
TIMEOUT_BEGIN = "timeout_begin"    # internal pseudo events (never board events): the hold engaged / ended on this snapshot
TIMEOUT_END = "timeout_end"
TIMEOUT_REFUSAL = ("timeout", "Auszeit: Die Musik bleibt aus.", 423)
CLOCK_REFUSAL = ("clock_running", "Die Spieluhr läuft: Die Musik bleibt aus.", 409)
MANUAL_ORIGINS = ("manual", "player")   # music the operator starts (tile tap, Musik page, search, next and prev)
SINK_RE_LINE = ("pactl", "list", "short", "sinks")
MAX_BACKUPS = 20              # board versions kept in <data>/backups (rotated by sequence, lowest dropped)
BACKUP_RE = re.compile(r"soundboard-(\d{8})-\d{8}T\d{12}Z\.json")   # sequence, then the UTC time of one clock read
NOTICE_CODES = ("disco_binding_cleared", "lead_binding_cleared")
LEASE_MAX_S = 600             # the longest lease a sync may ask for (a longer one in the file is stale)
SYNC_RECORD_FILE = "music-sync.json"    # which tiles, playlists and sounds the music sync made (docs/API.md "Music sync")
NOTICES_FILE = "sound-notices.json"     # one-time notices for the admin Sound page (an old board's binding cleared)
MAX_NOTICES = 20
MAX_USB_QUEUE = 500           # files the player takes from a USB stick in one queue
PERSIST_WARNING = "Die Einstellung gilt, konnte aber nicht gespeichert werden (Speicher voll oder schreibgeschützt)."


EVENT_LABELS = {"goal_home": "Tor Heim", "goal_guest": "Tor Gast", "penalty_home": "Strafe Heim",
                "penalty_guest": "Strafe Gast", "timeout_home": "Auszeit Heim", "timeout_guest": "Auszeit Gast",
                "period_start": "Drittelbeginn", "period_end": "Drittelende", "game_end": "Spielende",
                "intermission": "Pause", "stoppage": "Spielunterbrechung", "game_win": "Sieg", "postgame": "Postgame",
                "pregame": "Pregame"}


def _team(event: str) -> str | None:
    for team in ("home", "guest"):
        if event.endswith("_" + team):
            return team
    return None


def _cuts(new: str, running: str) -> bool:
    """A new event song cuts a running one only when it is a goal and the running one belongs to the other team, or when
    it is the win song and the running one the period end's (the last period ended decided: the win song comes first,
    issue #349)."""
    if new == "game_win" and running == "period_end":
        return True
    return new.startswith("goal_") and _team(running) is not None and _team(running) != _team(new)


class _Cmd:
    __slots__ = ("deadline", "done", "error", "fn", "result", "started")

    def __init__(self, fn: Callable[[], Any], deadline: float | None = None):
        self.fn, self.done, self.result, self.error, self.started = fn, threading.Event(), None, None, False
        self.deadline = deadline


_UNSET: Any = object()      # set_event: "lead_id not given" (None clears it)
_BUSY = ("busy", "Der Audio-Player antwortet nicht.", 503)


class SoundService:
    def __init__(self, data_dir: str | Path, config: Config, player: Player | None = None,
                 run: Callable[[list[str], float], Result] = default_run, clock: Callable[[], float] = time.monotonic,
                 start_thread: bool = True, library: Library | None = None, rng: Any = None,
                 wall: Callable[[], float] = time.time, bluetooth: Bluetooth | None = None):
        self._locked = False
        self._lock_seq = 0                  # +1 at every MUSIK STOPP: a start that began before it never happens
        self.wall = wall                    # the backups' time stamps (the order is their sequence, never this clock)
        self.dir = Path(data_dir)
        self.config, self.run, self.clock, self._start_thread = config, run, clock, start_thread
        self.player = player or MpvPlayer()
        self.library = library or Library(self.dir / "sounds")
        self.mixer = Mixer(self.player, clock, on_end=self._voice_ended)
        self.locked = False
        self.persist_lock = True            # False in the sound process: the server owns and saves MUSIK STOPP
        self._ctx = threading.local()       # the deadline of the request this thread runs (handle)
        # Bluetooth: off (no backend) unless the sound process's factory hands over the real one (daemon.py)
        self.bt = bluetooth if bluetooth is not None else Bluetooth(None, None, run, clock, start_thread=start_thread)
        self.bt.bind(locked=lambda: self.locked, on_change=self._notify)
        self.detector = EventDetector()
        self.error: str | None = None
        self._state: dict | None = None
        self._stoppage_due: float | None = None      # when the stoppage music starts (clock stopped inside a period)
        self._pending: collections.deque = collections.deque()   # (event, Track, lead): event songs behind the running one
        self._combo: dict | None = None             # the song of a lead-in combo that has not started: name, track, gap, due, seq
        self._pending_bg: str | None = None         # background music waiting for the running event song to end
        self._tmo = False                           # a timeout runs: no music starts (the jingle excepted), set on arrival
        self._auto_err: str | None = None
        self._src: dict = {}                        # the player's source: {"kind": "playlist", "id"} or {"kind": "usb", ...}
        self._history: list[str] = []               # tiles the player played from its playlist (Prev)
        self._cur_tile: str | None = None
        self._once_follow = True                    # a one-off search song (ONCE_PREFIX) is followed by the playlist when it ends
        self._pass: dict | None = None              # repeat off: {"id", "left"}: the tracks this pass has not played yet
        self._rot_err = False
        self._avail: tuple[float, bool] = (-1e9, False)
        self._touch: Callable[[], None] | None = None
        # worker side: the queue lock guards only the queues (never held across IPC, I/O or a wait for the worker)
        self._mu = threading.Lock()
        self._cv = threading.Condition(self._mu)
        self._states: collections.deque = collections.deque()
        self._cmds: collections.deque = collections.deque()
        self._prio: collections.deque = collections.deque()
        self._latest: dict | None = None
        self._dropped = 0
        self.on_publish: Callable[[], None] | None = None     # the daemon's snapshot pusher (never blocks)
        self._worker: threading.Thread | None = None
        self._closing = False
        self._worker_err = False
        self._step_at: float | None = None     # the worker is inside one step since (the watchdog's "stuck" check)
        self._work = threading.RLock()     # the worker thread holds it while it works (inline: the caller); nobody waits on it
        self._data = threading.RLock()     # board and rotation (file writes, never IPC)
        s = self.config.get("sound", {}) or {}
        self.locked = False                 # issue #372: a lock saved by an older version is never taken over
        vol = s.get("volume", {}) if isinstance(s.get("volume"), dict) else {}
        self.mixer.master = _unit(vol.get("master"), 0.8)
        self.mixer.music_volume = _unit(vol.get("music"), 1.0)
        self.mixer.duck_level = _unit(s.get("duck_level"), 0.25)
        self.mixer.device = s.get("output_device") or None
        self.stoppage_delay_s = _delay(s.get("stoppage_delay_s"), STOPPAGE_DELAY_DEFAULT_S)
        self._notices: list[dict] = self._read_notices()
        self.board = self._load_board()
        rot = self._read_json(self.dir / "soundboard-rotation.json")
        self.rotation = Rotation(rot, self._save_rotation, rng)
        self._snap: dict = {}
        self._publish(kick=False)

    @property
    def locked(self) -> bool:
        return self._locked

    @locked.setter
    def locked(self, value: bool) -> None:
        """MUSIK STOPP's flag. Every lock (also the daemon's early flag) counts in ``_lock_seq``, so a player start that
        passed its gate before the lock is refused even if an unlock followed at once."""
        if value and not self._locked:
            self._lock_seq += 1
        self._locked = bool(value)

    # ---- persistence -----------------------------------------------------------
    @staticmethod
    def _read_json(path: Path) -> Any:
        try:
            return json.loads(path.read_text("utf-8"))
        except (OSError, ValueError, RecursionError):
            return None

    def _load_board(self) -> dict:
        path = self.dir / "soundboard.json"
        raw = self._read_json(path)
        try:
            if raw is not None:
                cleared: list[str] = []
                board = normalize_board(raw, raw.get("updated_at", 0) if isinstance(raw, dict) else 0, cleared)
                board, ordered = self._defaults_349(raw, board)
                if cleared or ordered:   # an old board: the cleaned board is saved once, so the notice is recorded once
                    if cleared:
                        self._cleared(cleared)
                    try:
                        self._backup()
                        atomic_write_json(path, board)
                    except OSError as e:
                        log.warning("sound: cleaned board not saved: %s", e)
                return board
            if path.exists():
                raise SoundError("bad_board")
        except SoundError:
            log.warning("soundboard.json is not valid, kept as soundboard.json.bad")
            shutil.copy(path, path.with_name("soundboard.json.bad"))
        return default_board()

    @staticmethod
    def _defaults_349(raw: Any, board: dict) -> tuple[dict, bool]:
        """A board saved before issue #349 (a file on this device, or one of its backups): the lists of the background
        events shuffle and repeat (AC6: an existing installation had no way to choose their order apart from the
        old default, so every one counts as not chosen). The next save writes the new events, so this runs once."""
        if not from_before_349(raw):
            return board, False
        board, changed = order_defaults(board)
        if changed:
            log.info("sound: shuffle and repeat by default for the background lists %s (issue #349)", ", ".join(changed))
        return board, bool(changed)

    def _save_rotation(self, state: dict) -> None:
        """The rotation is a convenience: a full or read-only disk must never stop a sound (one log line)."""
        try:
            atomic_write_json(self.dir / "soundboard-rotation.json", state)
            self._rot_err = False
        except OSError as e:
            if not self._rot_err:
                log.warning("sound: rotation not saved: %s", e)
            self._rot_err = True

    def _save_sound_cfg(self, **kw: Any) -> None:
        self.config.update("sound", lambda s: {**(s or {}), **kw}, {})

    def _persist(self, **kw: Any) -> bool:
        try:
            self._save_sound_cfg(**kw)
            return True
        except Exception as e:      # ENOSPC, read-only file system: the setting holds in memory, the caller reports it
            log.error("sound: could not save %s: %s", ", ".join(kw), e)
            return False

    # ---- one-time notices for the admin Sound page ---------------------------------------------------------------
    def _read_notices(self) -> list[dict]:
        raw = self._read_json(self.dir / NOTICES_FILE)
        if not isinstance(raw, list):
            return []
        return [n for n in raw if isinstance(n, dict) and n.get("code") in NOTICE_CODES
                and n.get("event") in EVENTS][:MAX_NOTICES]

    def _cleared(self, events: list[str], code: str = "disco_binding_cleared") -> None:
        """Old boards bound a game event to the Eisdisco list; the binding is dropped (normalize_board) and the admin
        is told once: "Ereignis X war an Eisdisco gebunden und wurde gelöst". The same for a lead-in tile that stopped
        being an effect or left with a playlist operation (``lead_binding_cleared``)."""
        have = {(n["code"], n["event"]) for n in self._notices}
        for ev in events:
            if (code, ev) not in have:
                self._notices.append({"code": code, "event": ev, "at": int(self.wall())})
        self._notices = self._notices[-MAX_NOTICES:]
        log.warning("sound: %s: %s", "event binding to the Eisdisco list cleared" if code == "disco_binding_cleared"
                    else "event lead-in cleared", ", ".join(events))
        self._save_notices()

    def _save_notices(self) -> None:
        try:
            atomic_write_json(self.dir / NOTICES_FILE, self._notices)
        except OSError as e:
            log.warning("sound: notices not saved: %s", e)

    def notices(self) -> list[dict]:
        tail = {"disco_binding_cleared": "war an Eisdisco gebunden und wurde gelöst.",
                "lead_binding_cleared": "hat keinen Vorspann mehr: die Kachel ist kein Effekt mehr oder wurde entfernt."}
        return [{**n, "message": f"Ereignis {EVENT_LABELS.get(n['event'], n['event'])} {tail[n['code']]}"}
                for n in self._notices]

    def dismiss_notices(self) -> dict:
        self._notices = []
        self._save_notices()
        return {"ok": True}

    # ---- the worker ------------------------------------------------------------
    def _inline(self) -> bool:
        return not self._start_thread or threading.current_thread() is self._worker

    def _ensure_worker(self) -> None:
        """Under self._cv."""
        if self._closing or (self._worker is not None and self._worker.is_alive()):
            return
        self._worker = threading.Thread(target=self._run, name="sound-worker", daemon=True)
        self._worker.start()

    def _call(self, fn: Callable[[], Any], prio: bool = False, wait: bool = True) -> Any:
        """Run ``fn`` on the worker (inline in tests) and return its result. Waits at most API_WAIT_S."""
        if self._inline():
            with self._work:
                try:
                    return fn()
                finally:
                    self._publish()
        deadline = getattr(self._ctx, "deadline", None)
        cmd = _Cmd(fn, deadline)
        with self._cv:
            if self._closing:
                raise SoundError("closed", "Der Sound-Dienst ist beendet.", 503)
            (self._prio if prio else self._cmds).append(cmd)
            self._ensure_worker()
            self._cv.notify()
        if not wait:
            return None
        first = API_WAIT_S if deadline is None else max(0.0, min(API_WAIT_S, deadline - time.monotonic()))
        if not cmd.done.wait(first):
            with self._cv:
                if not cmd.started:
                    (self._prio if prio else self._cmds).remove(cmd)
                    raise SoundError(*_BUSY)
            if not cmd.done.wait(API_WAIT_S * 10):   # already taken: IPC calls have their own timeouts
                raise SoundError(*_BUSY)
        if cmd.error is not None:
            raise cmd.error
        return cmd.result

    @staticmethod
    def _exec(cmd: _Cmd) -> None:
        if cmd.deadline is not None and time.monotonic() > cmd.deadline:
            cmd.error = SoundError(*_BUSY)      # the server answered 503 already: never start it now
            cmd.done.set()
            return
        try:
            cmd.result = cmd.fn()
        except BaseException as e:            # handed to the waiting caller
            cmd.error = e
        finally:
            cmd.done.set()

    def _notify(self) -> None:
        cb = self.on_publish
        if cb is not None:
            try:
                cb()
            except Exception:
                log.exception("sound: snapshot push failed")

    def _take(self) -> tuple[list, list, list, dict | None, int]:
        """Under self._cv: everything that is waiting."""
        prio, cmds, states = list(self._prio), list(self._cmds), list(self._states)
        self._prio.clear()
        self._cmds.clear()
        self._states.clear()
        for c in prio + cmds:
            c.started = True
        dropped, self._dropped = self._dropped, 0
        return prio, cmds, states, self._latest, dropped

    def _run(self) -> None:
        idle_since: float | None = None
        while True:
            with self._cv:
                if self._closing:
                    return
                prio, cmds, states, latest, dropped = self._take()
            if dropped:
                log.warning("sound: %d snapshots with events dropped while the worker was busy", dropped)
            self._step_at = time.monotonic()
            with self._work:
                for c in prio:
                    self._exec(c)
                for st, evs in states:
                    self._safe(self._feed, st, evs)
                if latest is not None:
                    self._state = latest
                for c in cmds:
                    self._exec(c)
                self._safe(self._tick)
                self._safe(self._publish)
                busy = self._safe(self._wants_ticks) is not False
            self._step_at = None
            with self._cv:
                if self._closing:
                    return
                if self._prio or self._cmds or self._states:
                    continue
                if busy:
                    idle_since = None
                    self._cv.wait(TICK_S)
                    continue
                now = time.monotonic()
                idle_since = idle_since if idle_since is not None else now
                if now - idle_since >= WORKER_IDLE_S:
                    self._worker = None
                    return
                self._cv.wait(WORKER_IDLE_S - (now - idle_since))

    def worker_busy_s(self) -> float:
        at = self._step_at
        return 0.0 if at is None else max(0.0, time.monotonic() - at)

    def _safe(self, fn: Callable[..., Any], *a: Any) -> Any:
        """The worker must survive anything (a dead worker would leave callers waiting): log once, go on."""
        try:
            return fn(*a)
        except Exception:
            if not self._worker_err:
                log.exception("sound worker step failed")
            self._worker_err = True
            return None

    def _wants_ticks(self) -> bool:
        return (self.mixer.busy() or self._stoppage_due is not None or bool(self._pending)
                or self._pending_bg is not None or self._combo is not None)

    def _publish(self, kick: bool = True) -> None:
        """Worker side: the snapshot that snapshot() hands out (a new dict every time, never mutated afterwards), and
        the level the Bluetooth stream should follow."""
        m = self.mixer.snapshot()
        self._snap = {"available": self.available(), "locked": self.locked, "timeout_hold": self._tmo, **m, "error": self.error,
                      "player": self._player_snap()}
        self.bt.set_target(self._bt_target())
        self._notify()

    # ---- availability, ticks -----------------------------------------------------
    def available(self) -> bool:
        now = self.clock()
        if now - self._avail[0] > 10:
            self._avail = (now, bool(self.player.available()))
        return self._avail[1]

    def tick(self) -> bool:
        """One step of fades, voice ends, the stoppage timer. Normally the worker
        does this every TICK_S; tests call it with a manual clock. Returns whether anything is left to watch."""
        if not self._inline():
            return bool(self._call(lambda: self._tick() or self._wants_ticks()))
        with self._work:
            self._tick()
            self._publish()
            return self._wants_ticks()

    def _tick(self) -> None:
        try:
            self.mixer.tick()
        except Exception:    # a player that misbehaves must not stop the worker
            log.exception("sound tick failed")
        self._stoppage_tick()
        self._combo_tick()
        if self._pending or self._pending_bg is not None:
            self._advance()

    def _stoppage_tick(self) -> None:
        """The stoppage music starts once the stop has lasted ``stoppage_delay_s`` (a whistle and a quick restart stay silent)."""
        if self._stoppage_due is None or self.clock() < self._stoppage_due:
            return
        self._stoppage_due = None
        if self._state is not None and EventDetector.in_play(self._state) and self.available():
            try:
                self._play_event("stoppage", auto=True)
            except SoundError as e:
                self._auto_error("stoppage", e.code)

    def close(self) -> None:
        with self._cv:
            self._closing = True
            self._cv.notify_all()
            w = self._worker
        if w is not None and w is not threading.current_thread():
            w.join(2)
        self.bt.close()
        self.library.stop_hashing()
        if self._work.acquire(timeout=2):
            try:
                self.mixer.close()
            finally:
                self._work.release()

    # ---- state for the snapshot ----------------------------------------------------
    def snapshot(self) -> dict:
        """Lock-free: the last published dicts (never mutated after publication) plus the lock flag."""
        return {**self._snap, "locked": self.locked, "bluetooth": self.bt.public()}

    def attach(self, engine: Any) -> None:
        """Observe the engine's state events and add ``sound`` to engine.state() (no change to engine.py)."""
        orig = engine.state

        def with_sound() -> dict:
            s = orig()
            s["sound"] = self.snapshot()
            return s

        engine.state = with_sound
        engine.add_listener(self.on_engine_event)
        self._touch = getattr(engine.board, "touch", None)
        self.startup()

    def startup(self) -> None:
        """Once after start (attach, or the sound process): the Bluetooth backend starts and the library hashes the
        files that have no content hash yet, in the background (the music sync asks for it)."""
        self.bt.start()
        self.library.start_hashing()

    def _changed(self) -> None:
        """Make the engine publish at once (lock and unlock must show on the panels without waiting 0.2 s)."""
        if self._touch:
            self._touch()
        self._notify()

    # ---- events ---------------------------------------------------------------------
    def on_engine_event(self, event: dict) -> None:
        """The engine listener (runs on the asyncio loop): queue the snapshot and return. Never blocks."""
        if event.get("type") == "state":
            self.on_state(event["state"])

    def on_state(self, state: dict, resync: bool = False) -> None:
        """Every engine snapshot, in order. The detector runs here, on arrival (pure and quick); only snapshots that
        produced events are queued for the worker, so a busy worker never changes what is detected. ``resync``: the
        server dropped snapshots before this one, the detector re-baselines instead of guessing (events.py)."""
        events = self.detector.feed(state, resync=resync)
        events = self._timeout_hold(state, events)
        with self._cv:
            self._latest = state
            if events:
                if len(self._states) >= STATE_QUEUE_MAX:
                    self._states.popleft()
                    self._dropped += 1
                self._states.append((state, events))
            if not self._inline():
                if events:
                    self._ensure_worker()
                    self._cv.notify()
                return
        with self._work:                       # inline (tests): handle it now
            with self._cv:
                _, _, states, latest, _ = self._take()
            for st, evs in states:
                self._feed(st, evs)
            if latest is not None:
                self._state = latest
            self._publish()

    def _timeout_hold(self, state: dict, events: list[str]) -> list[str]:
        """The timeout hold follows the snapshot (so it also holds after a restart of this process, a resync or a
        restore). It is set here, on arrival, before the worker sees anything: a Play that began earlier is refused by
        its lock sequence number (the same counter MUSIK STOPP uses), a later one by the flag. The fade of the music
        runs on the worker (``timeout_begin``, ahead of the jingle's event). The hold ends with the timeout (a cancel
        included) and never resumes anything."""
        active = bool((state.get("timeout") or {}).get("active"))
        if active and not self._tmo:
            self._tmo = True
            self._lock_seq += 1
            log.info("sound: timeout, music stopped")
            events = [TIMEOUT_BEGIN] + events
        elif not active and self._tmo:
            self._tmo = False
            log.info("sound: timeout over")
            events = events + [TIMEOUT_END]
        return events

    def _feed(self, state: dict, events: list[str]) -> None:
        self._state = state
        if not events:
            return
        avail = self.available()
        for ev in events:                      # one failing event never costs the others
            try:
                self._handle(ev, state, avail)
            except SoundError as e:
                self._auto_error(ev, e.code)
            except Exception:
                if self._auto_err != "internal":
                    log.exception("sound: auto event %s failed", ev)
                self._auto_err = "internal"

    def _auto_error(self, ev: str, code: str) -> None:
        if self._auto_err != code:
            log.warning("sound: auto event %s not played: %s", ev, code)
        self._auto_err = code

    def _handle(self, ev: str, state: dict, avail: bool) -> None:
        if ev == TIMEOUT_BEGIN:
            self._stoppage_due = None
            self._pending.clear()
            self._pending_bg = None
            if self._combo is not None and self._combo["name"] not in TIMEOUT_EVENTS:
                self._combo = None                     # a pending goal/penalty combo song never starts in a timeout
            # held music (MUSIK STOPP before the timeout) goes too: MUSIK START in the timeout must not bring it back
            self.mixer.stop_where(lambda v: v.layer == "music" and v.origin not in TIMEOUT_ORIGINS, TIMEOUT_FADE_MS)
            self._normal_mode()                        # issue #339: after the timeout the game music is in its normal mode
        elif ev == TIMEOUT_END:
            # a timeout jingle that still plays ends with the timeout; nothing that played before resumes
            self._pending = collections.deque(p for p in self._pending if p[0] not in TIMEOUT_EVENTS)
            self.mixer.stop_where(lambda v: v.origin in TIMEOUT_ORIGINS, TIMEOUT_FADE_MS)
            # owner 2026-12-12 (issue #339): the timeout ran out or was cancelled with the clock still stopped: the game
            # goes on in its normal mode, the stoppage music starts as in any stoppage (a clock start ends it: no music)
            self._stoppage_begins(state, avail)
        elif ev == "clock_start" and self._game_clock_runs(state):
            # issue #324: the game clock has priority. Every music stops, however it was started (auto, Musik page,
            # playlist, tile, search), and nothing waiting behind it follows; effects (horn, lead-in) are no music
            self._stoppage_due = None
            self._pending_bg = None
            self._pending.clear()
            self._combo = None
            self.mixer.stop_where(lambda v: v.origin == "preview", PREVIEW_STOP_MS)
            # owner 2026-12-19 (#392): the music ends abruptly at the faceoff, no fade (neither 1.5 s nor the tile's own)
            self.mixer.stop_where(lambda v: v.layer == "music", FACEOFF_CUT_MS)
            self.bt.mute_now()                  # #392: the phone's stream goes to 0 in one step too (no lock, the next stoppage ramps it back)
            self._normal_mode()                 # issue #339: no manual music state survives the faceoff
        elif ev == "clock_start":
            self._stoppage_due = None
            self._pending_bg = None
            self._pending = collections.deque(p for p in self._pending if not p[1].stop_at_faceoff)
            if self._combo and (self._combo["track"].stop_at_faceoff or self._combo["name"] in BACKGROUND):
                self._combo = None
            self.mixer.stop_where(lambda v: v.origin == "preview", PREVIEW_STOP_MS)
            self.mixer.fade_where(lambda v: v.track.stop_at_faceoff or v.origin in CONTINUOUS, FACEOFF_FADE_MS)
        elif ev == "clock_stop":
            self._stoppage_begins(state, avail)
        elif ev == "intermission_end":
            if self._pending_bg == "intermission":
                self._pending_bg = None
            self.mixer.fade_where(lambda v: v.origin == "event:intermission", FACEOFF_FADE_MS)
        elif not avail:
            return
        elif ev == "intermission_start":
            self._play_event("intermission", auto=True)
        elif ev == "game_end":
            self._game_end(state)
        else:
            self._play_event(ev, auto=True)

    def _game_end(self, state: dict) -> None:
        """Issue #349, once per game (events.py): a home win plays the win song (``game_win``; a board without one plays
        ``game_end`` as before), a loss or a tie the ``game_end`` song if one is bound (none by default). Then the
        postgame list: background music, it waits behind that song and goes on while the game is final. The Torjubel
        light of a win is the light service's (lights/rules.py). MUSIK STOPP, a timeout: nothing (``_play_event``)."""
        song = None
        if outcome(state) == "win":
            song = self._auto_play("game_win")
        if song is None:
            self._auto_play("game_end")
        self._auto_play("postgame")

    def _auto_play(self, name: str) -> dict | None:
        """``_play_event`` for one step of a sequence: a failure is logged and the next step still runs."""
        try:
            return self._play_event(name, auto=True)
        except SoundError as e:
            self._auto_error(name, e.code)
            return None

    def _stoppage_begins(self, state: dict, avail: bool) -> None:
        """The clock stands inside the period (a whistle, or the end of a timeout): the stoppage music starts after
        ``stoppage_delay_s`` (a quick faceoff stays silent)."""
        if not self.detector.in_play(state):
            return
        if self.stoppage_delay_s > 0:
            self._stoppage_due = self.clock() + self.stoppage_delay_s
        elif avail:
            self._play_event("stoppage", auto=True)

    def _normal_mode(self) -> None:
        """Issue #339: the game clock's start in a period and a timeout end every manual music state (the music itself
        stopped already), so the next clock stop plays the stoppage music and the Musik tab acts as if the operator had
        never touched it: the player's source (playlist or USB queue), its place in it (history, current track, the
        repeat-off pass), a search song's follow-up and the operator's pause. The playlists' rotation is the game's own
        and stays; MUSIK STOPP is no music state of the player and stays too (it needs MUSIK START)."""
        self._src = {}
        self._history, self._cur_tile, self._pass = [], None, None
        self._once_follow = True
        self.mixer.user_paused = False

    def _track(self, tile: dict) -> Track | None:
        path = self.library.path(tile["sound_id"]) if tile["sound_id"] else None
        if path is None:
            return None
        snd = self.library.get(tile["sound_id"])
        if snd is None:              # the sound was deleted between the path lookup and here
            return None
        # a playlist tile's label is the song's title or file name; a label the operator chose shows alone, without the artist
        own_label = bool(tile["label"]) and tile["label"] not in (snd.get("title"), snd["name"])
        artist = "" if own_label else snd.get("artist") or ""
        return Track(tile["id"], tile["label"] or snd.get("title") or snd["name"], str(path), tile["start_ms"],
                     tile["end_ms"], tile["fade_in_ms"], tile["fade_out_ms"], tile["gain"], tile["loop"], tile["kind"],
                     tile["music_bed"], tile["stop_at_faceoff"], artist, tile["sound_id"], snd.get("cover_v") or "")

    def _tiles(self) -> dict[str, dict]:
        return {t["id"]: t for t in self.board["tiles"]}

    def _next(self, name: str, auto: bool) -> tuple[dict | None, Track | None]:
        """The next playable tile of the event's playlist (tiles without a sound file are skipped)."""
        with self._data:
            board = self.board
            b = board["events"].get(name)
            if not b or not self._bound(b) or (auto and not b["auto"]):
                return None, None
            tiles = {t["id"]: t for t in board["tiles"]}
            # issue #425: a youth game plays the event's youth list; one without a playable song plays the normal list
            for pid in (b.get("youth_playlist_id") if youth_game(self._state) else None, b["playlist_id"]):
                playlist = next((p for p in board["playlists"] if p["id"] == pid), None) if pid else None
                for _ in range(len(playlist["tile_ids"]) if playlist else 0):
                    tid = self.rotation.next_tile(playlist)
                    track = self._track(tiles[tid]) if tid else None
                    if track:
                        return tiles[tid], track
        return None, None

    def _bound(self, b: dict) -> str | None:
        """The list an event binding plays in the game that runs now (youth game: its youth list, else the normal one)."""
        return (b.get("youth_playlist_id") if youth_game(self._state) else None) or b["playlist_id"]

    def _event_song(self) -> Voice | None:
        """The event song that is playing now (music layer, from an event, not background, not fading, not held)."""
        for v in reversed(self.mixer.voices):
            if (v.layer == "music" and v.fade is None and not v.held and v.origin.startswith("event:")
                    and v.origin not in CONTINUOUS):
                return v
        return None

    def _running_event(self) -> str | None:
        """The event whose song counts as running: the one that plays, or a pending combo of an event (its lead-in
        plays, or the gap after it; background music never counts). Later events queue behind it."""
        c = self._combo                    # a newer combo wins over an older song still fading under its lead-in
        if c is not None and c["name"] not in BACKGROUND:
            return c["name"]
        v = self._event_song()
        return v.origin.split(":", 1)[1] if v is not None else None

    def _lead(self, name: str) -> tuple[Track, str, int] | None:
        """The event's lead-in (its effect tile as a Track that plays once), the combo and the gap, or None."""
        b = self.board["events"].get(name) or {}
        tile = self._tiles().get(b.get("lead_id") or "")
        track = self._track(tile) if tile else None
        if track is None:
            return None
        track = dataclasses.replace(track, loop=False, kind="effect")
        if b.get("combo") == "together":
            track = dataclasses.replace(track, music_bed="duck")      # the song starts with it: ducked while it plays
        return track, b.get("combo", "after"), int(b.get("gap_ms", 0))

    def _start_event(self, name: str, track: Track, lead: tuple[Track, str, int] | None) -> None:
        """Start an event song, behind its lead-in when the event has one. A lead-in that cannot start (not for MUSIK
        STOPP: that refuses everything) is skipped, the song plays alone. A song replaces a pending combo (callers
        reach here with a running combo only for a goal that cuts it, a manual event, or after background music); an
        effect leaves it alone."""
        if track.kind == "song":
            self._combo = None
            if name not in BACKGROUND:       # background music this song replaces (a stoppage that is already playing, delay 0) follows it
                bg = next((v.origin.split(":", 1)[1] for v in self.mixer.voices
                           if v.layer == "music" and v.fade is None and v.origin in CONTINUOUS), None)
                if bg is not None:
                    self._pending_bg = bg
        if lead is None:
            self._start(track, f"event:{name}")
            return
        lead_track, combo, gap = lead
        seq = self._lock_seq
        try:
            lead_voice = self._start(lead_track, f"lead:{name}")
        except SoundError as e:
            if e.code == "locked":
                raise
            self._start(track, f"event:{name}")
            return
        self._combo = {"name": name, "track": track, "gap": gap / 1000, "seq": seq,
                       "lead": lead_voice.id if lead_voice is not None else None,
                       "due": self.clock() + gap / 1000 if combo == "together" else None}
        if combo == "together" and gap <= 0:
            self._combo_tick()

    def _combo_song(self) -> None:
        c, self._combo = self._combo, None
        if c is None or self.locked or c["seq"] != self._lock_seq:
            return
        if c["name"] in BACKGROUND and not self._bg_lasts(c["name"]):
            return                                  # the stoppage or the intermission is over (a timeout, the clock)
        try:
            self._start(c["track"], f"event:{c['name']}", seq=c["seq"])
        except SoundError as e:
            self._auto_error(c["name"], e.code)

    def _combo_tick(self) -> None:
        """The song of a combo: after its lead-in (due is set when it ended) or when the gap of a "together" is over.
        MUSIK STOPP, a stopped lead-in or an ended situation drops it."""
        c = self._combo
        if c is None:
            return
        if self.locked or c["seq"] != self._lock_seq:
            self._combo = None
        elif c["due"] is None:
            if not any(v.id == c["lead"] for v in self.mixer.voices):
                self._combo = None                  # the lead-in was stopped, not ended
        elif self.clock() >= c["due"]:
            self._combo_song()

    def _play_event(self, name: str, auto: bool, lead_in: bool = True) -> dict | None:
        """Auto events respect a running event song: background music waits for it, a second event song queues behind
        it (unless it is a goal of the other team). Manual play_event always plays at once. ``lead_in`` False: the
        next song of background music (the lead-in plays once, before the first one)."""
        if self.locked or (self._tmo and name not in TIMEOUT_EVENTS):
            return None
        if auto and name in BACKGROUND and self._running_event() is not None:
            b = self.board["events"].get(name)
            if b and self._bound(b) and b["auto"]:
                self._pending_bg = name
            return None
        tile, track = self._next(name, auto)
        if track is None:
            return None
        if not auto and track.kind == "song" and self._game_clock_runs(self._state):
            raise SoundError(*CLOCK_REFUSAL)          # issue #324: a manual event song waits for the clock to stop
        lead = self._lead(name) if lead_in and track.kind == "song" else None
        if auto and track.kind == "song":
            cur = self._running_event()
            if cur is not None and not _cuts(name, cur):
                if len(self._pending) < MAX_PENDING_SONGS:
                    self._pending.append((name, track, lead))
                return tile
        self._start_event(name, track, lead)
        return tile

    def _advance(self) -> None:
        """No event song plays any more: the next queued event song, else the waiting background music if its
        situation still lasts (stoppage: clock still stopped inside the period; intermission: still on)."""
        if self.locked or self._tmo:
            self._pending.clear()
            self._pending_bg = None
            self._combo = None
            return
        if self._running_event() is not None:
            return
        if self._pending:
            name, track, lead = self._pending.popleft()
            try:
                self._start_event(name, track, lead)
            except SoundError as e:
                self._auto_error(name, e.code)
            return
        bg, self._pending_bg = self._pending_bg, None
        if bg is not None and self._bg_lasts(bg):
            try:
                self._play_event(bg, auto=True)
            except SoundError as e:
                self._auto_error(bg, e.code)

    def _bg_lasts(self, name: str) -> bool:
        s = self._state
        if s is None:
            return False
        if name == "stoppage":
            return EventDetector.in_play(s)
        if name == "postgame":          # the game is over (also once the board shows the time of day), no Eisdisco
            return s.get("phase") == "final" and not (s.get("disco") or {}).get("active")
        if name == "pregame":
            return bool((s.get("pregame") or {}).get("active")) and not (s.get("disco") or {}).get("active")
        return s.get("phase") == "intermission" and bool(s.get("intermission", {}).get("active"))

    def _lock_since(self, seq: int | None) -> bool:
        return self.locked or (seq is not None and seq != self._lock_seq)

    @staticmethod
    def _game_clock_runs(state: dict | None) -> bool:
        """The game clock runs in a period (issue #324): phase game, clock running, no Eisdisco or Freier Lauf. The
        intermission and the warm-up countdown are other clocks."""
        s = state or {}
        return (s.get("phase") == "game" and bool((s.get("clock") or {}).get("running"))
                and not (s.get("disco") or {}).get("active"))

    def _refusal(self, track: Track, origin: str, seq: int | None) -> SoundError | None:
        """Why a voice may not start now: MUSIK STOPP (its flag, or with ``seq`` any lock since the gate), or a timeout
        (music only: effects and the timeout jingle play; ``seq`` also catches a timeout that began since the gate), or
        music the operator starts while the game clock runs (issue #324)."""
        if self.locked:
            return SoundError("locked", "MUSIK STOPP ist aktiv.", 423)
        if track.kind == "song" and origin in MANUAL_ORIGINS and self._game_clock_runs(self._state):
            return SoundError(*CLOCK_REFUSAL)
        if self._tmo and track.kind == "song" and origin not in TIMEOUT_ORIGINS:
            return SoundError(*TIMEOUT_REFUSAL)
        if seq is not None and seq != self._lock_seq:
            return SoundError(*TIMEOUT_REFUSAL) if self._tmo else SoundError("locked", "MUSIK STOPP ist aktiv.", 423)
        return None

    def _start(self, track: Track, origin: str, seq: int | None = None, crossfade: bool = False) -> Voice | None:
        """Start a voice. Never under MUSIK STOPP: the lock flag (and, with ``seq``, any lock since the caller's gate)
        is checked right before the start and again right after it (a lock that landed during the start stops the
        new voice at once: MUSIK STOPP's silencing may have listed the voices before this one existed)."""
        refusal = self._refusal(track, origin, seq)
        if refusal:
            raise refusal
        if origin == "player":
            self._pending_bg = None                     # the player's own music (also next and prev): nothing waits behind it
        try:
            v = self.mixer.play(track, origin, crossfade)
        except PlayerError as e:
            if self.error != "player_failed":
                log.warning("sound player failed: %s", e)
            self.error = "player_failed"
            raise SoundError("player_failed", "Der Audio-Player lässt sich nicht starten.", 503) from e
        refusal = self._refusal(track, origin, seq)
        if refusal:
            self.mixer.stop_where(lambda x: x is v, 0)
            raise refusal
        self.error = None
        self._auto_err = None
        return v

    def _voice_ended(self, voice: Voice) -> None:
        """Background music goes on with the next tile of its playlist while its situation lasts; an Eisdisco track
        is followed by the next one (a replaced or stopped track does not end here: only a natural end does)."""
        if voice.origin == "player":
            if voice.track.tile_id.startswith(ONCE_PREFIX) and not self._once_follow:
                return                                   # a search song played on a stopped player ends the music
            self._disco_continue()
            return
        if voice.origin.startswith("lead:"):         # a lead-in ended: its song follows after the gap
            c = self._combo
            if c and c["due"] is None and voice.id == c["lead"] and not self.locked and not self._tmo:
                c["due"] = self.clock() + c["gap"]      # the song starts in _tick, after the mixer's own loop
            return
        if voice.origin not in CONTINUOUS or self.locked or self._tmo or self._state is None:
            return
        name = voice.origin.split(":", 1)[1]
        if not self._bg_lasts(name):
            return
        try:
            self._play_event(name, auto=True, lead_in=False)
        except SoundError as e:
            self._auto_error(name, e.code)

    # ---- actions (API) ------------------------------------------------------------------
    def _need_ready(self) -> None:
        if self.locked:
            raise SoundError("locked", "MUSIK STOPP ist aktiv.", 423)
        if not self.available():
            raise SoundError("unavailable", "Kein Audio-Player (mpv) installiert.", 503)

    def _need_music(self, event: str | None = None) -> None:
        """``_need_ready`` for the calls that start music (player, event): also refused while a timeout runs."""
        self._need_ready()
        if self._tmo and event not in TIMEOUT_EVENTS:
            raise SoundError(*TIMEOUT_REFUSAL)

    def _tile_track(self, tile_id: str) -> Track:
        tile = self._tiles().get(tile_id)
        if not tile:
            raise SoundError("not_found", "Kachel nicht gefunden.", 404)
        track = self._track(tile)
        if track is None:
            raise SoundError("no_sound", "Die Kachel hat keine Sounddatei.", 409)
        return track

    def play_tile(self, tile_id: str) -> dict:
        def run() -> dict:
            self._need_ready()
            track = self._tile_track(tile_id)
            if track.kind == "song":
                self._combo = None                      # the operator's music replaces a pending lead-in combo
                self._pending_bg = None                 # and the background music that waited behind an event song
            self._start(track, "manual")
            return {"ok": True, "tile_id": tile_id}
        return self._call(run)

    def play_event(self, name: str) -> dict:
        if name not in EVENTS:
            raise SoundError("bad_event", "Unbekanntes Ereignis.", 422)

        def run() -> dict:
            self._need_music(name)
            tile = self._play_event(name, auto=False)
            if tile is None:
                raise SoundError("nothing_to_play", "Dem Ereignis ist keine abspielbare Playlist zugeordnet.", 409)
            return {"ok": True, "event": name, "tile_id": tile["id"]}
        return self._call(run)

    def stop(self, layer: str = "all") -> dict:
        def run() -> dict:
            if layer in ("all", "music"):
                self._pending.clear()
                self._pending_bg = None
                self._combo = None
            n = self.mixer.fade_where(lambda v: layer in ("all", v.layer), MANUAL_STOP_FADE_MS)
            return {"ok": True, "stopped": n}
        return self._call(run)

    # ---- playlists (docs/SOUND.md "Playlists"): every operator may create, edit and delete any playlist ----------------
    @staticmethod
    def _new_tile_id(pid: str, sid: str, used: set[str]) -> str:
        """A fresh id for a tile the editor creates (at most 58 characters, within ID_RE for any playlist id). The id
        only names the tile; who owns it is its ``origin`` (board.py), never the id."""
        base = "disco-" + sid[:12] if pid == DISCO_ID else f"{pid[:40]}-{sid[:12]}"
        tid, n = base, 2
        while tid in used:
            tid, n = f"{base}-{n}", n + 1
        used.add(tid)
        return tid

    def _playlist(self, pid: str) -> dict | None:
        return next((p for p in self.board["playlists"] if p["id"] == pid), None)

    def _disco_list(self) -> dict | None:
        return self._playlist(DISCO_ID)

    def _default_pid(self) -> str:
        """The list the player starts when no source was chosen: the own list of Freier Lauf, Eiskunstlauf or Training while
        that mode runs, else Eisdisco's."""
        d = (self._state or {}).get("disco") or {}
        own = {"free": FREE_ID, "figure": FIGURE_ID, "training": TRAINING_ID}
        return own.get(d.get("kind"), DISCO_ID) if d.get("active") else DISCO_ID

    def _view(self, pl: dict | None, pid: str = DISCO_ID, name: str = DISCO_NAME) -> dict:
        tiles = {t["id"]: t for t in self.board["tiles"]}
        tracks = []
        for tid in pl["tile_ids"] if pl else []:
            t = tiles[tid]
            snd = self.library.get(t["sound_id"]) if t["sound_id"] else None
            tracks.append({"tile_id": tid, "sound_id": t["sound_id"],
                           "name": t["label"] or (snd or {}).get("title") or (snd or {}).get("name") or "-",
                           "title": (snd or {}).get("title", ""), "artist": (snd or {}).get("artist", ""),
                           "album": (snd or {}).get("album", ""), "track": (snd or {}).get("track"),
                           "duration_ms": (snd or {}).get("duration_ms"), "cover": (snd or {}).get("cover_v") or "",
                           "missing": snd is None})
        bound = sorted(e for e, b in self.board["events"].items()
                       if pl and pl["id"] in (b["playlist_id"], b.get("youth_playlist_id")))
        return {"id": pl["id"] if pl else pid, "name": (pl["name"] or pl["id"]) if pl else name, "tracks": tracks,
                "shuffle": bool(pl) and pl["mode"] == "shuffle", "repeat": pl.get("repeat", True) if pl else True,
                "bound": bound, "rank": pl.get("rank") if pl else None, "group": pl.get("group") if pl else None}

    def get_disco(self) -> dict:
        with self._data:
            return self._view(self._disco_list())

    def playlists(self) -> list[dict]:
        """Every playlist with its tracks; the Eisdisco and Freier Lauf lists are always offered, in that order, at the
        front (empty until first edited)."""
        with self._data:
            out = [self._view(p) for p in self.board["playlists"]]
            for i, (pid, name) in enumerate(OWN_LISTS.items()):
                if not any(p["id"] == pid for p in out):
                    out.insert(i, self._view(None, pid, name))
            return out

    def create_playlist(self, name: str) -> dict:
        name = (name or "").strip()[:60]
        if not name:
            raise SoundError("bad_name", "Die Playlist braucht einen Namen.", 422)
        with self._data:
            board = self.board
            if len(board["playlists"]) >= MAX_PLAYLISTS:
                raise SoundError("too_many", "Zu viele Playlists.", 422)
            used = {p["id"] for p in board["playlists"]}
            pid = "pl" + uuid.uuid4().hex[:8]
            while pid in used:
                pid = "pl" + uuid.uuid4().hex[:8]
            pl = {"id": pid, "name": name, "tile_ids": [], "mode": "cycle", "repeat": True}
            self._write_board(normalize_board({**board, "playlists": board["playlists"] + [pl]}))
            return self._view(self._playlist(pid))

    def clone_playlist(self, pid: str) -> dict:
        """A new ordinary list with the same entries in the same order (issue #447), written to the board in one step.
        Every entry gets a tile of its own (a copy: same sound, start point, end, fade, label), owned by the new list, so
        changing or removing in one list never touches the other; no audio file is copied. The copy keeps shuffle and
        repeat, takes no event or youth binding, no ``rank`` or ``group`` (so no music sync reorders it) and is a plain
        list even when the source is a mode list. Named "<name> (Kopie)", "<name> (Kopie 2)" ... when that is taken."""
        with self._data:
            board = self.board
            old = self._playlist(pid)
            if old is None and pid not in OWN_LISTS:
                raise SoundError("not_found", "Playlist nicht gefunden.", 404)
            if len(board["playlists"]) >= MAX_PLAYLISTS:
                raise SoundError("too_many", f"Es gibt schon {MAX_PLAYLISTS} Playlists: zum Duplizieren zuerst eine löschen.", 422)
            src_ids = list(old["tile_ids"]) if old else []
            if len(board["tiles"]) + len(src_ids) > MAX_TILES:
                raise SoundError("too_many", "Zu viele Kacheln auf dem Board: zum Duplizieren zuerst Titel löschen.", 422)
            used = {p["id"] for p in board["playlists"]}
            new_pid = "pl" + uuid.uuid4().hex[:8]
            while new_pid in used:
                new_pid = "pl" + uuid.uuid4().hex[:8]
            taken = {(p["name"] or p["id"]).casefold() for p in board["playlists"]} | {n.casefold() for n in OWN_LISTS.values()}
            base = (old["name"] or old["id"]) if old else OWN_LISTS[pid]
            n, name = 1, ""
            while True:
                suffix = " (Kopie)" if n == 1 else f" (Kopie {n})"
                name = base[:60 - len(suffix)].rstrip() + suffix
                if name.casefold() not in taken:
                    break
                n += 1
            by_id = {t["id"]: t for t in board["tiles"]}
            ids, fresh = set(by_id), []
            for tid in src_ids:
                src = by_id[tid]
                new_tid = self._new_tile_id(new_pid, src["sound_id"] or "tile", ids)
                fresh.append({**src, "id": new_tid, "origin": origin_of(new_pid)})
            pl = {"id": new_pid, "name": name, "tile_ids": [t["id"] for t in fresh],
                  "mode": old["mode"] if old else "cycle", "repeat": old.get("repeat", True) if old else True,
                  **({"order_set": True} if old and old.get("order_set") else {})}
            self._write_board(normalize_board({**board, "tiles": board["tiles"] + fresh, "playlists": board["playlists"] + [pl]}))
            return self._view(self._playlist(new_pid))

    def update_playlist(self, pid: str, name: str | None = None, tile_ids: list[str] | None = None,
                        add_sound_ids: list[str] | None = None, shuffle: bool | None = None,
                        repeat: bool | None = None) -> dict:
        """Rename, reorder or remove tracks (``tile_ids``: a selection of the playlist's own entries, in the new
        order), append library sounds (``add_sound_ids``: one new tile each, unless the list already plays that sound),
        shuffle and repeat. Touches only this playlist and the tiles it created (``origin``), never an event binding."""
        add = list(dict.fromkeys(add_sound_ids or []))
        for sid in add:
            if self.library.get(sid) is None:
                raise SoundError("unknown_sound", "Ein Titel ist nicht in der Bibliothek.", 422)
        with self._data:
            board = self.board
            old = self._playlist(pid)
            if old is None and pid not in OWN_LISTS:
                raise SoundError("not_found", "Playlist nicht gefunden.", 404)
            cur = list(old["tile_ids"]) if old else []
            if tile_ids is not None:
                if len(set(tile_ids)) != len(tile_ids) or any(t not in cur for t in tile_ids):
                    raise SoundError("bad_tiles", "Die Titel passen nicht zur Playlist.", 409)
                cur = list(tile_ids)
            tiles = {t["id"]: t for t in board["tiles"]}
            playing = {tiles[t]["sound_id"] for t in cur}
            used, fresh = set(tiles), []
            for sid in add:
                if sid in playing:
                    continue
                tid = self._new_tile_id(pid, sid, used)
                fresh.append(self._song_tile(tid, sid, pid))
                cur.append(tid)
            if len(cur) > MAX_PLAYLIST_TILES:
                raise SoundError("too_many", "Zu viele Titel in der Playlist.", 422)
            pl = {"id": pid, "name": (name.strip()[:60] if name is not None and name.strip() else
                                      (old["name"] if old else OWN_LISTS.get(pid, DISCO_NAME))),
                  "tile_ids": cur, "mode": ("shuffle" if shuffle else "cycle") if shuffle is not None else
                  (old["mode"] if old else "cycle"),
                  "repeat": repeat if repeat is not None else (old.get("repeat", True) if old else True),
                  **self._order_of(old), **self._order_set(old, shuffle, repeat)}
            self._replace_playlist(board, old, pl, fresh)
            if repeat is False and self._src.get("id") == pid:
                self._begin_pass(self._playlist(pid), current=True)
            return self._view(self._playlist(pid))

    @staticmethod
    def _order_set(old: dict | None, shuffle: bool | None, repeat: bool | None) -> dict:
        """``order_set`` (issue #349): the operator chose shuffle or repeat for this list (now or before); a background
        event's default never overrides that."""
        return {"order_set": True} if shuffle is not None or repeat is not None or (old or {}).get("order_set") else {}

    @staticmethod
    def _order_of(pl: dict | None) -> dict:
        """The picker order of a playlist (board.py ``rank``, ``group``): an edit keeps it."""
        return {k: pl[k] for k in ("rank", "group") if pl and k in pl}

    def _song_tile(self, tid: str, sid: str, pid: str) -> dict:
        snd = self.library.get(sid) or {}
        return {"id": tid, "label": snd.get("title") or snd.get("name", ""), "color": "pink", "icon": "music",
                "sound_id": sid, "kind": "song", "music_bed": "pause", "stop_at_faceoff": False, "fade_out_ms": 1500,
                "origin": origin_of(pid)}

    def _replace_playlist(self, board: dict, old: dict | None, pl: dict | None, fresh: list[dict]) -> None:
        """Write the board with ``pl`` in place of ``old`` (None: removed). Own tiles (``origin`` this playlist) that
        no playlist holds any more are dropped; foreign tiles are never removed or changed, whatever their id. Tracks
        added to the list the player is passing through (repeat off) join that pass."""
        pid = (old or pl)["id"]
        if pl is None:
            lists = [p for p in board["playlists"] if p["id"] != pid]
        elif old:
            lists = [pl if p["id"] == pid else p for p in board["playlists"]]
        else:
            lists = board["playlists"] + [pl]
        keep = {i for p in lists for i in p["tile_ids"]}
        mine = origin_of(pid)
        origin = {t["id"]: t.get("origin") for t in board["tiles"]}
        drop = {i for i in (old["tile_ids"] if old else []) if origin.get(i) == mine and i not in keep}
        merged = [t for t in board["tiles"] if t["id"] not in drop] + fresh
        events = board["events"]
        if pl is None:          # a deleted playlist leaves its events without music, never a dangling id
            events = {e: ({**b, "playlist_id": None if b["playlist_id"] == pid else b["playlist_id"],
                           "youth_playlist_id": None if b.get("youth_playlist_id") == pid else b.get("youth_playlist_id")}
                        if pid in (b["playlist_id"], b.get("youth_playlist_id")) else b) for e, b in events.items()}
        gone = [e for e, b in events.items() if b.get("lead_id") in drop]     # a dropped tile was a lead-in: cleared
        if gone:
            events = {e: ({**b, "lead_id": None} if e in gone else b) for e, b in events.items()}
        self._write_board(normalize_board({**board, "tiles": merged, "playlists": lists, "events": events}))
        if gone:
            self._cleared(gone, "lead_binding_cleared")
        if pl is not None and self._pass is not None and self._pass["id"] == pid:
            self._pass["left"] |= set(pl["tile_ids"]) - set(old["tile_ids"] if old else [])

    def delete_playlist(self, pid: str) -> dict:
        with self._data:
            old = self._playlist(pid)
            if old is None:
                raise SoundError("not_found", "Playlist nicht gefunden.", 404)
            self._replace_playlist(self.board, old, None, [])
        if self._src.get("id") == pid:
            self._src = {}
        return {"ok": True, "deleted": pid}

    def set_disco(self, sound_ids: list[str], shuffle: bool | None = None, repeat: bool | None = None) -> dict:
        """The Eisdisco list as these library sounds (order kept, duplicates dropped; a tile that already plays a
        sound keeps its id and settings). Only the list and its own tiles change, never an event or another list."""
        ids = list(dict.fromkeys(sound_ids))
        if len(ids) > MAX_DISCO_TRACKS:
            raise SoundError("too_many", "Zu viele Titel in der Playlist.", 422)
        for sid in ids:
            if self.library.get(sid) is None:
                raise SoundError("unknown_sound", "Ein Titel ist nicht in der Bibliothek.", 422)
        with self._data:
            board = self.board
            old = self._disco_list()
            tiles = {t["id"]: t for t in board["tiles"]}
            by_sound = {tiles[i]["sound_id"]: i for i in (old["tile_ids"] if old else [])}
            used, fresh, order = set(tiles), [], []
            for sid in ids:
                if sid in by_sound:
                    order.append(by_sound[sid])
                    continue
                tid = self._new_tile_id(DISCO_ID, sid, used)
                fresh.append(self._song_tile(tid, sid, DISCO_ID))
                order.append(tid)
            pl = {"id": DISCO_ID, "name": old["name"] if old else DISCO_NAME, "tile_ids": order,
                  "mode": ("shuffle" if shuffle else "cycle") if shuffle is not None else (old["mode"] if old else "cycle"),
                  "repeat": repeat if repeat is not None else (old.get("repeat", True) if old else True),
                  **self._order_of(old), **self._order_set(old, shuffle, repeat)}
            self._replace_playlist(board, old, pl, fresh)
        return self.get_disco()

    def set_event(self, name: str, playlist_id: str | None, auto: bool | None = None, lead_id: Any = _UNSET,
                  combo: str | None = None, gap_ms: int | None = None, youth_playlist_id: Any = _UNSET) -> dict:
        """Bind a game event to a playlist (the game settings page; operators). Never to the Eisdisco or Freier Lauf list.
        ``youth_playlist_id`` (issue #425): the list a youth game plays instead; None clears it, unset leaves it."""
        if name not in EVENTS:
            raise SoundError("bad_event", "Unbekanntes Ereignis.", 422)
        for pid in (playlist_id, None if youth_playlist_id is _UNSET else youth_playlist_id):
            if pid in OWN_LISTS:
                raise SoundError("bad_binding", f"Die Playlist {OWN_LISTS[pid]} gehört keinem Spielereignis.", 409)
        with self._data:
            board = self.board
            for pid in (playlist_id, None if youth_playlist_id is _UNSET else youth_playlist_id):
                if pid is not None and self._playlist(pid) is None:
                    raise SoundError("not_found", "Playlist nicht gefunden.", 404)
            cur = board["events"][name]
            b = {**cur, "playlist_id": playlist_id, "auto": cur["auto"] if auto is None else bool(auto)}
            if lead_id is not _UNSET:
                b["lead_id"] = lead_id
            if youth_playlist_id is not _UNSET:
                b["youth_playlist_id"] = youth_playlist_id
            if combo is not None:
                b["combo"] = combo
            if gap_ms is not None:
                b["gap_ms"] = gap_ms
            new = normalize_board({**board, "events": {**board["events"], name: b}})
            if name in SHUFFLE_DEFAULT and (playlist_id is not None and playlist_id != cur["playlist_id"]
                                            or b.get("youth_playlist_id") != cur.get("youth_playlist_id")):
                new = order_defaults(new, (name,))[0]   # issue #349: a list bound to background music shuffles and repeats
            self._write_board(new)
            return self.board["events"][name]

    # ---- backups of the board (every write keeps the previous file) --------------------------------------------------
    def _backup_dir(self) -> Path:
        return self.dir / "backups"

    def _backup(self) -> None:
        src = self.dir / "soundboard.json"
        if not src.exists():
            return
        d = self._backup_dir()
        try:
            d.mkdir(parents=True, exist_ok=True)
            have = self._backup_files()
            seq = (have[-1][0] + 1) if have else 1
            now = self.wall()                   # one clock read: the second and its microseconds belong together
            stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime(now)) + f"{int(now * 1e6) % 1_000_000:06d}Z"
            shutil.copy2(src, d / f"soundboard-{seq:08d}-{stamp}.json")
            for _, old in (have + [(seq, None)])[:-MAX_BACKUPS]:
                old.unlink(missing_ok=True)
        except (OSError, ValueError, OverflowError):     # a full disk or an absurd clock: the write goes on
            log.exception("sound: board backup failed (the write goes on)")

    def _backup_files(self) -> list[tuple[int, Path]]:
        """The backups, oldest first, ordered by their sequence (a clock that jumps back never reorders them)."""
        out = []
        with contextlib.suppress(OSError):
            for f in self._backup_dir().iterdir():
                m = BACKUP_RE.fullmatch(f.name)
                if m:
                    out.append((int(m.group(1)), f))
        return sorted(out, key=lambda x: x[0])

    def backups(self) -> list[dict]:
        out = []
        for _, f in reversed(self._backup_files()):
            with contextlib.suppress(OSError):
                st = f.stat()
                out.append({"name": f.name, "size": st.st_size, "saved_at": int(st.st_mtime)})
        return out

    def restore_backup(self, name: str) -> dict:
        if not isinstance(name, str) or not BACKUP_RE.fullmatch(name):
            raise SoundError("bad_name", "Unbekannte Sicherung.", 404)
        f = self._backup_dir() / name
        try:
            raw = parse_json(f.read_bytes())
        except OSError as e:
            raise SoundError("not_found", "Unbekannte Sicherung.", 404) from e
        cleared: list[str] = []
        with self._data:
            self._write_board(self._defaults_349(raw, normalize_board(raw, cleared=cleared))[0])
            board = self.board
        if cleared:
            self._cleared(cleared)
        return board

    # ---- the music player (Musik tab and Eisdisco page): a playlist or a USB stick, played by the operator --------------
    def _begin_pass(self, pl: dict | None, current: bool = False) -> None:
        """Repeat off: a pass plays each track of the list exactly once. It is the set of tracks it has not played yet
        (a tile without a file is consumed too, so it neither repeats nor ends the pass early); tracks removed from
        the list leave it, tracks added join it, so an edit mid-pass never ends it early or plays a track twice."""
        if not pl:
            self._pass = None
            return
        left = set(pl["tile_ids"])
        if current and self._cur_tile:
            left.discard(self._cur_tile)
        self._pass = {"id": pl["id"], "left": left}

    def _pick(self) -> tuple[dict, Track] | None:
        """The next playable tile of the player's playlist, honouring repeat off (None at the end of the pass)."""
        with self._data:
            pl = self._playlist(self._src.get("id", ""))
            if not pl:
                return None
            if self._pass is None or self._pass["id"] != pl["id"]:
                self._begin_pass(pl)
            # this pick's pass: a timeout handled inside the pick (inline) resets the player (_normal_mode, issue #339)
            # and its start is refused anyway
            left = self._pass["left"]
            tiles = {t["id"]: t for t in self.board["tiles"]}
            repeat = pl.get("repeat", True)
            for _ in range(len(pl["tile_ids"])):
                only = None if repeat else left & set(pl["tile_ids"])
                if only is not None and not only:
                    return None
                tid = self.rotation.next_tile(pl, only)
                if tid is None:
                    return None
                left.discard(tid)
                track = self._track(tiles[tid])
                if track:
                    return tiles[tid], track
        return None

    def _usb_prepare(self, usb: dict) -> dict:
        """A USB queue as the panel sent it, checked on the CALLER's thread (never the sound worker): the stick's root
        (a scan of the media folders) and each path (no NUL, bounded, inside the stick: no ``..``, absolute path or
        symlink out). Missing files stay in the queue (skipped when their turn comes). SoundError 400/404/409."""
        paths = [p for p in usb.get("paths", []) if isinstance(p, str)][:MAX_USB_QUEUE]
        if not paths:
            raise SoundError("nothing_to_play", "Keine Titel vom USB-Stick gewählt.", 409)
        for p in paths:
            self.library.usb_check_path(p)
        volume = usb.get("volume", "")
        if not isinstance(volume, str) or "\x00" in volume:
            raise SoundError("unknown_volume", "Datenträger nicht gefunden.", 404)
        root = self.library.usb_root(volume)
        paths = [p for p in paths if self.library.usb_contained(root, p)]
        if not paths:
            raise SoundError("unsafe_path", "Ungültiger Pfad.", 400)
        shuffle = bool(usb.get("shuffle"))
        return {"volume": volume, "root": root, "paths": paths, "shuffle": shuffle,
                "repeat": usb.get("repeat", True) is not False, "qid": (volume, tuple(paths), shuffle)}

    def _usb_track(self, step: int) -> Track | None:
        """The next file of the USB queue that is still there; None at the end (repeat off) or when the stick is gone.
        On the worker: one mount check and one resolve per file (containment checked again: the stick may have
        changed since the queue was chosen), no volume scan, no tag read (the panel shows the tags it listed)."""
        src = self._src
        paths = src.get("paths") or []
        root = src.get("root")
        if root is None or not self.library.usb_present(root):
            self._usb_gone()
            return None
        for _ in range(len(paths)):
            i = src["i"] + step
            if not 0 <= i < len(paths):
                if not src.get("repeat", True):
                    return None
                i %= len(paths)
            src["i"] = i
            p = self.library.usb_resolve(root, paths[i])
            if p is not None:
                return Track("usb:" + paths[i][:200], Path(paths[i]).stem[:200] or p.name, str(p), fade_out_ms=1500)
            step = 1 if step >= 0 else -1
        self._usb_gone()
        return None

    def _usb_gone(self) -> None:
        log.warning("sound: USB stick removed or empty, the USB queue stops")
        self.error = "usb_gone"
        self._src = {}

    def _player_start(self, step: int = 1, seq: int | None = None, crossfade: bool = False) -> dict | None:
        """Start the next (step 1) or previous (step -1) track of the player's source; None when there is none.
        ``seq``: the lock sequence the caller's gate saw; a MUSIK STOPP since then refuses the start (423)."""
        if self._src.get("kind") == "usb":
            track = self._usb_track(step)
            if track is None:
                return None
            self._start(track, "player", seq, crossfade)
            self._cur_tile = track.tile_id
            return {"id": track.tile_id, "label": track.name}
        if step < 0 and len(self._history) >= 2:
            self._history.pop()
            tid = self._history[-1]
            tile = self._tiles().get(tid)
            track = self._track(tile) if tile else None
            if track is not None:
                self.rotation.continue_after(self._playlist(self._src.get("id", "")) or {"tile_ids": []}, tid)
                self._start(track, "player", seq, crossfade)
                self._cur_tile = tid
                return tile
        elif step < 0 and self._cur_tile:
            tile = self._tiles().get(self._cur_tile)
            track = self._track(tile) if tile else None
            if track is not None:
                self._start(track, "player", seq, crossfade)       # no earlier track: the current one from the start
                return tile
        found = self._pick()
        if found is None:
            return None
        tile, track = found
        self._start(track, "player", seq, crossfade)
        self._cur_tile = tile["id"]
        self._history = (self._history + [tile["id"]])[-50:]
        return tile

    def _player_voice(self) -> Voice | None:
        for v in reversed(self.mixer.voices):
            if v.layer == "music" and v.origin == "player" and v.fade is None and not v.held:
                return v
        return None

    def _disco_continue(self) -> None:
        """A player track ended by itself: the next one (never under MUSIK STOPP, never past the end of a pass)."""
        seq = self._lock_seq
        if self.locked or self._tmo or not self._src:
            return
        try:
            if self._player_start(seq=seq) is None and self._src.get("kind") == "playlist":
                self._pass = None
        except SoundError as e:
            self._auto_error("player", e.code)

    def _select(self, playlist_id: str | None = None, usb: dict | None = None) -> None:
        """The player's source. ``usb``: a queue from _usb_prepare (checked off the worker); shuffled here."""
        if usb is not None:
            paths = list(usb["paths"])
            if usb["shuffle"]:
                self.rotation.rng.shuffle(paths)
            self._src = {"kind": "usb", "volume": usb["volume"], "root": usb["root"], "paths": paths, "i": -1,
                         "repeat": usb["repeat"], "qid": usb["qid"]}
            self._history, self._cur_tile, self._pass = [], None, None
            return
        pid = playlist_id or self._src.get("id") or self._default_pid()
        if self._src.get("id") != pid:
            self._history, self._cur_tile, self._pass = [], None, None
        self._src = {"kind": "playlist", "id": pid}

    def _need_playable(self, pid: str) -> None:
        """The player's next source must exist and hold a playable track; checked BEFORE ``_select`` so a refused play never
        replaces the source (and with it the history and the pass) of the music that is running."""
        with self._data:
            pl = self._playlist(pid)
            if pl is None and pid not in (DISCO_ID, FREE_ID, FIGURE_ID, TRAINING_ID):
                raise SoundError("not_found", "Playlist nicht gefunden.", 404)
            tiles = self._tiles()
            if pl is None or not any(tiles.get(tid) and self._track(tiles[tid]) for tid in pl["tile_ids"]):
                raise SoundError("nothing_to_play", "Die Playlist hat keinen abspielbaren Titel.", 409)

    def player_play(self, playlist_id: str | None = None, usb: dict | None = None, tile_id: str | None = None,
                    sound_id: str | None = None) -> dict:
        """Play: resume a paused player track of the same source (for a USB queue: the same queue, whatever the panel
        resends), do nothing while one plays, else start the next. Play without a source after a USB queue (finished
        or stopped) goes on with that queue, from the start once it has ended; it never switches to a playlist.
        ``tile_id`` (with ``playlist_id``): that song of the list starts now, whatever plays or is paused, and the list goes on
        after it (a tap on a row of the Musik page, issue #179).
        ``sound_id`` (alone): that library song plays once, outside every playlist (the Musik search, issue #257); no list changes.
        The USB checks (volume scan, paths) run here on the caller's thread, before the worker's MUSIK STOPP gate."""
        prep = self._usb_prepare(usb) if usb is not None else None

        def run() -> dict:
            seq = self._lock_seq
            self._need_music()
            self._pending_bg = None                     # the operator's player takes over: no stoppage music behind it
            if sound_id is not None:
                return self._player_once(sound_id, seq)
            if tile_id is not None and prep is None:
                return self._player_from(playlist_id, tile_id, seq)
            if prep is not None:
                same = self._src.get("kind") == "usb" and self._src.get("qid") == prep["qid"]
            else:
                same = playlist_id is None or playlist_id == self._src.get("id")
            if prep is not None and same:
                self._src["repeat"] = prep["repeat"]
            v = self._player_voice()
            if v is not None and same:
                self.mixer.set_user_pause(False)
                return {"ok": True, "tile_id": v.track.tile_id}
            # the current USB queue goes on (Play without a source, or the same queue again): next file, from the start
            # once it has ended; never a switch to a playlist
            keep = self._src.get("kind") == "usb" and (same if prep is not None else playlist_id is None)
            if not keep:
                if prep is None:
                    self._need_playable(playlist_id or self._src.get("id") or self._default_pid())
                self._select(playlist_id, prep)
            if self._src.get("kind") == "playlist":
                self._pass = None
            self.error = None if self.error == "usb_gone" else self.error
            self._combo = None                          # the operator's music replaces a pending lead-in combo
            tile = self._player_start(seq=seq)
            if tile is None and keep and self._src.get("kind") == "usb":
                self._src["i"] = -1                     # the queue had ended: from its first track again
                tile = self._player_start(seq=seq)
            if tile is None:
                raise SoundError("nothing_to_play", "Die Playlist hat keinen abspielbaren Titel.", 409)
            self.bt.pause_for_local()       # one music source: the phone pauses (and is muted by the level anyway)
            return {"ok": True, "tile_id": tile["id"]}
        return self._call(run)

    def _player_once(self, sound_id: str, seq: int) -> dict:
        """Start a library song as the player's current song without a tile in any playlist (worker thread, after the MUSIK
        STOPP gate). The source, the history, the pass and the rotation stay as they were, so the playlist goes on after it with
        the tile that followed the one before; when the player had no music (stopped), nothing follows (``_once_follow``)."""
        snd = self.library.get(sound_id)
        if snd is None:
            raise SoundError("not_found", "Sound nicht gefunden.", 404)
        tile = {"id": ONCE_PREFIX + sound_id[:12], "label": "", "sound_id": sound_id, "start_ms": 0, "end_ms": None, "fade_in_ms": 0,
                "fade_out_ms": 1500, "gain": 1.0, "loop": False, "kind": "song", "music_bed": "pause", "stop_at_faceoff": False}
        track = self._track(tile)
        if track is None:
            raise SoundError("nothing_to_play", "Der Titel hat keine Sounddatei.", 409)
        running = self._player_voice()
        # music was running: the playlist goes on after the song; a search song that runs now hands its own answer on (a second
        # search song on a stopped player must not wake the playlist)
        follow = running is not None and (self._once_follow if running.track.tile_id.startswith(ONCE_PREFIX) else True)
        self.error = None if self.error == "usb_gone" else self.error
        self._combo = None                              # the operator's music replaces a pending lead-in combo
        self._start(track, "player", seq)
        self._once_follow = follow
        self.bt.pause_for_local()
        return {"ok": True, "tile_id": track.tile_id}

    def _player_from(self, playlist_id: str | None, tile_id: str, seq: int) -> dict:
        """Start ``tile_id`` of the playlist as the player's current song (worker thread, after the MUSIK STOPP gate)."""
        with self._data:
            pl = self._playlist(playlist_id) if playlist_id else None
            if pl is None or tile_id not in pl["tile_ids"]:
                raise SoundError("bad_tile", "Der Titel gehört nicht zur Playlist.", 409)
            tile = self._tiles().get(tile_id)
            track = self._track(tile) if tile else None
        if track is None:
            raise SoundError("nothing_to_play", "Der Titel hat keine Sounddatei.", 409)
        self._select(playlist_id)
        self.error = None if self.error == "usb_gone" else self.error
        self._combo = None                              # the operator's music replaces a pending lead-in combo
        with self._data:
            if self._pass is None or self._pass["id"] != pl["id"]:
                self._begin_pass(pl)
            self._pass["left"].discard(tile_id)         # repeat off: the tapped song is played for this pass
        self.rotation.mark_played(pl, tile_id)          # shuffle history, or where a cycle goes on
        self._start(track, "player", seq)
        self._cur_tile = tile_id
        self._history = (self._history + [tile_id])[-50:]
        self.bt.pause_for_local()
        return {"ok": True, "tile_id": tile_id}

    def player_pause(self) -> dict:
        def run() -> dict:
            if not self.mixer.set_user_pause(True):
                raise SoundError("not_playing", "Es läuft keine Musik.", 409)
            return {"ok": True}
        return self._call(run)

    def player_skip(self, step: int, playlist_id: str | None = None) -> dict:
        """Next/previous track of the player's source. Without a source yet, ``playlist_id`` (the list the phone shows) is
        started, else the default list; a running source is never switched here."""
        def run() -> dict:
            self._combo = None                 # the operator chose music: a pending goal combo no longer starts
            seq = self._lock_seq
            self._need_music()
            v = self._player_voice()
            if step < 0 and v is not None and v.track.tile_id.startswith(ONCE_PREFIX):
                self._start(v.track, "player", seq, crossfade=True)      # Prev on a search song: it starts again
                self.bt.pause_for_local()
                return {"ok": True, "tile_id": v.track.tile_id}
            if not self._src:
                pid = playlist_id or self._default_pid()
                self._need_playable(pid)
                self._select(pid)
            tile = self._player_start(step, seq, crossfade=True)
            if tile is None:
                raise SoundError("nothing_to_play", "Die Playlist hat keinen abspielbaren Titel.", 409)
            self.bt.pause_for_local()
            return {"ok": True, "tile_id": tile["id"]}
        return self._call(run)

    def disco_play(self) -> dict:
        """The old Eisdisco endpoint: the player's playlist (default Eisdisco, Freier Lauf's own list in that mode); after
        a USB queue, that queue again."""
        return self.player_play(None if self._src.get("kind") == "usb" else (self._src.get("id") or self._default_pid()))

    def disco_pause(self) -> dict:
        return self.player_pause()

    def disco_next(self) -> dict:
        return self.player_skip(1)

    def _player_snap(self) -> dict:
        v = self._player_voice()
        src = self._src
        return {"source": src.get("kind"), "playlist_id": src.get("id"), "volume": src.get("volume"),
                "tile_id": v.track.tile_id if v else None, "title": v.track.name if v else None,
                "playing": v is not None and not self.mixer.user_paused, "paused": v is not None and self.mixer.user_paused}

    # ---- external source (Bluetooth): the contract the panel builds on (docs/SOUND.md) ---------------
    def external(self) -> dict:
        """A connected Bluetooth phone is the external source (it has title and controls). Names and addresses only in
        ``bluetooth`` (this answers operators only)."""
        bt = self.bt
        avail = {"bluetooth": bt.available()}
        if bt.connected() is not None:
            st = bt.status()
            return {"source": "bluetooth", "available": avail, "now_playing": bt.now_playing(), "controls": bt.controls(),
                    "playing": bt.playing(), "bluetooth": st}
        return {"source": None, "available": avail, "now_playing": None,
                "controls": False, "playing": False, "bluetooth": bt.status()}

    def external_control(self, action: str) -> dict:
        """Prev, play/pause and next of the external source: AVRCP on a connected Bluetooth phone. Under MUSIK STOPP
        only a pause (423 otherwise)."""
        if action not in ("prev", "playpause", "next"):
            raise SoundError("bad_request", "Unbekannte Aktion.", 400)
        if self.bt.controls():
            if not self.locked:                          # the phone's music takes over: no stoppage music waits behind a song
                self._call(lambda: setattr(self, "_pending_bg", None))
            return self.bt.control(action, locked=self.locked)
        raise SoundError("not_supported", "Das externe Gerät wird über sein eigenes Telefon gesteuert.", 501)

    def preview_tile(self, tile_id: str) -> dict:
        """Vorhören über den Pi (tile editor): the tile's segment at PREVIEW_LEVEL on the effects layer (the music goes
        on), refused while the game clock runs; a new preview replaces the last, the faceoff ends it."""
        def run() -> dict:
            self._need_ready()
            if (self._state or {}).get("clock", {}).get("running"):
                raise SoundError("clock_running", "Vorhören geht nur, solange die Spieluhr steht.", 409)
            t = self._tile_track(tile_id)
            pv = dataclasses.replace(t, gain=t.gain * PREVIEW_LEVEL, kind="effect", music_bed="none", loop=False,
                                     stop_at_faceoff=True)
            self.mixer.stop_where(lambda v: v.origin == "preview", 100)
            self._start(pv, "preview")
            return {"ok": True, "tile_id": tile_id}
        return self._call(run)

    def stop_preview(self) -> dict:
        return self._call(lambda: {"ok": True, "stopped": self.mixer.stop_where(lambda v: v.origin == "preview",
                                                                                   PREVIEW_STOP_MS)})

    def _apply_lock(self) -> int:
        """The mixer's side of MUSIK STOPP (on the worker, after the player already went silent): effects end, the
        music is held at once (track and position kept), a song that was fading out ends."""
        self._stoppage_due = None
        self._pending.clear()
        self._pending_bg = None
        n = self.mixer.stop_layer("effects", 0) + self.mixer.hold_music(0)
        self.mixer.stop_where(lambda v: v.layer == "music" and not v.held, 0)
        return n

    def _silence_now(self) -> tuple[int, int]:
        """MUSIK STOPP at the player, not through the worker (which may be stuck in a hung voice's IPC): every voice
        gets volume 0 and pause on its own thread; a voice that has not confirmed within SILENCE_BUDGET_S is killed
        (SIGKILL), so silence never depends on a voice answering. Returns (confirmed, killed). Wall clock."""
        try:
            ids = list(self.player.voice_ids())
        except Exception:
            log.exception("sound: voices not listed for MUSIK STOPP")
            return 0, 0
        if not ids:
            return 0, 0
        confirmed: set[str] = set()

        def one(vid: str) -> None:
            try:
                if self.player.silence(vid, SILENCE_BUDGET_S):
                    confirmed.add(vid)
            except Exception:
                pass

        deadline = time.monotonic() + SILENCE_BUDGET_S
        threads = [threading.Thread(target=one, args=(v,), name=f"musikstopp-silence-{v}", daemon=True) for v in ids]
        for t in threads:
            t.start()
        for t in threads:
            t.join(max(0.0, deadline - time.monotonic()))
        late = [v for v in ids if v not in confirmed]
        if late:
            def kill(vid: str) -> None:
                try:
                    self.player.kill(vid)
                except Exception:
                    log.exception("sound: voice %s not killed", vid)
            killers = [threading.Thread(target=kill, args=(v,), name=f"musikstopp-kill-{v}", daemon=True) for v in late]
            for t in killers:
                t.start()
            end = time.monotonic() + KILL_BUDGET_S
            for t in killers:
                t.join(max(0.0, end - time.monotonic()))
            log.warning("sound: MUSIK STOPP killed %d voice(s) that did not answer within %d ms", len(late),
                        SILENCE_BUDGET_S * 1000)
        return len(ids) - len(late), len(late)

    def lock_music(self, on_silent: Callable[[], None] | None = None) -> dict:
        """MUSIK STOPP: silence first, then persist. The flag at once; every voice silenced at the player in parallel
        (unconfirmed ones killed); the mixer bookkeeping and the Bluetooth mute queued with priority (not waited for);
        ``on_silent`` (the daemon's early acknowledgement to the server); only then the lock is saved. A failed save is
        logged and reported, the lock holds in memory anyway."""
        self.locked = True
        confirmed, killed = self._silence_now()
        self.bt.lock()          # the phone's stream to 0 on its own thread, then AVRCP pause (never waited for)
        try:
            self._call(self._apply_lock, prio=True, wait=False)
        except SoundError:      # the service is shutting down: the flag still holds
            pass
        log.info("sound locked (MUSIK STOPP): %d voice(s) silenced, %d killed", confirmed, killed)
        if on_silent is not None:
            on_silent()
        self._changed()
        ok = self._persist(locked=True) if self.persist_lock else True
        out: dict = {"ok": True, "locked": True}
        if not ok:
            out.update(persisted=False, warning=PERSIST_WARNING)
        return out

    def adopt_lock(self, locked: bool) -> None:
        """The sound process at start: the server owns MUSIK STOPP and hands its state over (nothing plays yet). From
        now on the lock is applied here (lock_music/unlock_music) but never saved; a lock that an older version saved
        in sound-settings.json is ignored."""
        self.persist_lock = False
        self.locked = bool(locked)
        self._publish(kick=False)

    def unlock_music(self, resume: bool = True) -> dict:
        """MUSIK START: unlock; the music that MUSIK STOPP paused goes on from where it stopped (fade in
        RESUME_FADE_MS), or is dropped with ``resume=False``. In a stoppage the stoppage music follows (#339, #345)."""
        was = self.locked
        if was:
            log.info("sound unlocked")
        self.locked = False
        self.bt.unlock(resume)

        def run() -> int:
            if self._tmo:            # a timeout runs: the music that MUSIK STOPP held is dropped, never resumed
                self.mixer.stop_where(lambda v: v.held and v.layer == "music" and v.origin not in TIMEOUT_ORIGINS, 0)
            # issue #345: an event song (a goal song) that MUSIK STOPP held and MUSIK START resumes ends like any goal song:
            # the stoppage music follows it (MUSIK STOPP had cleared what waited behind it)
            song = resume and not self._tmo and any(
                v.held and v.layer == "music" and v.origin.startswith("event:") and v.origin not in CONTINUOUS
                and v.origin not in TIMEOUT_ORIGINS for v in self.mixer.voices)
            n = self.mixer.resume_held(RESUME_FADE_MS) if resume else (self.mixer.drop_held() and 0)
            if song and n and self._state is not None and EventDetector.in_play(self._state):
                self._pending_bg = "stoppage"
            if not n and was:
                self._stoppage_now()
            return n
        try:
            resumed = self._call(run, prio=True)
        except SoundError:
            resumed = 0
        ok = self._persist(locked=False) if self.persist_lock else True
        self._changed()
        out: dict = {"ok": True, "locked": False, "resumed": bool(resumed)}
        if not ok:
            out.update(persisted=False, warning=PERSIST_WARNING)
        return out

    def _stoppage_now(self) -> None:
        """MUSIK START with nothing to resume, in a stoppage (owner 2026-12-12, issue #339): the stoppage music starts at
        once, without the stoppage delay. Outside a stoppage (clock running, timeout, intermission, Eisdisco) nothing starts."""
        s = self._state
        if self.locked or self._tmo or s is None or not EventDetector.in_play(s) or not self.available():
            return
        if any(v.layer == "music" and v.fade is None for v in self.mixer.voices):
            return
        self._stoppage_due = None                       # it starts now, not again when the delay of the stop runs out
        try:
            self._play_event("stoppage", auto=True)
        except SoundError as e:
            self._auto_error("stoppage", e.code)

    def set_volume(self, master: float | None = None, music: float | None = None) -> dict:
        """Applies at the next tick; the snapshot shows the new levels at once (no wait for the worker)."""
        if master is not None:
            self.mixer.master = _unit(master, self.mixer.master)
        if music is not None:
            self.mixer.music_volume = _unit(music, self.mixer.music_volume)
        vol = {"master": round(self.mixer.master, 3), "music": round(self.mixer.music_volume, 3)}
        self._snap = {**self._snap, "volume": vol}
        self.bt.set_target(self._bt_target())
        self._notify()
        if self._start_thread:
            try:
                self._call(lambda: None, wait=False)     # wake the worker: the voices get the new gain
            except SoundError:
                pass
        self._persist(volume={"master": self.mixer.master, "music": self.mixer.music_volume})
        return {"master": self.mixer.master, "music": self.mixer.music_volume}

    def test_tone(self) -> dict:
        def run() -> dict:
            self._need_ready()
            self._start(Track("test_tone", "Testton", TONE, kind="effect", music_bed="none"), "tone")
            return {"ok": True}
        return self._call(run)

    # ---- settings ---------------------------------------------------------------------------
    def settings(self) -> dict:
        return {"output_device": self.mixer.device or "", "duck_level": self.mixer.duck_level,
                "stoppage_delay_s": self.stoppage_delay_s, "volume": {"master": self.mixer.master, "music": self.mixer.music_volume}}

    def set_settings(self, output_device: str | None = None, duck_level: float | None = None,
                     stoppage_delay_s: float | None = None) -> dict:
        if output_device is not None:
            self.mixer.device = output_device or None
            self._save_sound_cfg(output_device=output_device)
        if duck_level is not None:
            self.mixer.duck_level = _unit(duck_level, self.mixer.duck_level)
            self._save_sound_cfg(duck_level=self.mixer.duck_level)
        if stoppage_delay_s is not None:
            self.stoppage_delay_s = _delay(stoppage_delay_s, self.stoppage_delay_s)
            self._save_sound_cfg(stoppage_delay_s=self.stoppage_delay_s)
        return self.settings()

    def devices(self) -> list[dict]:
        r = self.run(list(SINK_RE_LINE), 5)
        out = []
        if r.returncode == 0:
            for line in r.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) >= 2:
                    out.append({"name": parts[1], "device": f"pipewire/{parts[1]}"})
        return out

    # ---- board, library ---------------------------------------------------------------------
    def get_board(self) -> dict:
        return self.board

    def put_board(self, raw: Any) -> dict:
        with self._data:
            cleared: list[str] = []
            leads: list[str] = []
            board = normalize_board(raw, cleared=cleared, leads_cleared=leads)
            check_offsets(board, self.board, lambda sid: (self.library.get(sid) or {}).get("duration_ms"))
            self._write_board(board)
        if cleared:
            self._cleared(cleared)
        if leads:
            self._cleared(leads, "lead_binding_cleared")
        return board

    def _write_board(self, board: dict) -> None:
        self._backup()
        atomic_write_json(self.dir / "soundboard.json", board)
        self.board = board
        self.rotation.forget({p["id"] for p in board["playlists"]})
        self._save_rotation(self.rotation.state)

    def import_board(self, raw: Any, dry_run: bool = False) -> dict:
        with self._data:
            board, report = import_hockey(raw, self.library.find_by_name)
            if not dry_run:
                self._write_board(board)
            return {"applied": not dry_run, "board": board, "report": report}

    def usages(self, sound_id: str) -> list[dict]:
        return sound_usages(self.board, sound_id)

    def delete_sound(self, sound_id: str) -> None:
        with self._data:
            self.library.delete(sound_id, sound_usages(self.board, sound_id))

    def library_view(self) -> dict:
        board = self.board
        used: dict[str, list[str]] = {}
        for t in board["tiles"]:
            if t["sound_id"]:
                used.setdefault(t["sound_id"], []).append(t["id"])
        # an entry that has no content hash and whose file is gone is flagged: nothing will ever hash it (the music sync skips it)
        sounds = [{k: v for k, v in s.items() if k != "file"} | {"used_by": used.get(s["id"], [])}
                  | ({"file_missing": True} if not s.get("sha256") and self.library.path(s["id"]) is None else {})
                  for s in self.library.list()]
        return {"sounds": sounds, "free_bytes": self.library.free_bytes()}

    # ---- external music (the phone's Bluetooth stream) -----------------------------------------------
    def _external_target(self) -> tuple[float, bool]:
        """How loud the external stream may be: silent while locked, while the clock runs, and while local music or an
        effect with bed ``pause`` plays; ducked under effects with bed ``duck``."""
        if self.locked:
            return 0.0, True
        if self._tmo:     # a timeout fades it out; once it is over the normal rules apply again (issue #345)
            return 0.0, False
        s = self._state or {}
        if s.get("clock", {}).get("running"):
            return 0.0, False
        active = [v for v in self.mixer.voices if v.fade is None]
        if any(v.layer == "music" for v in active) or any(v.layer == "effects" and v.track.music_bed == "pause" for v in active):
            return 0.0, False
        if any(v.layer == "effects" and v.track.music_bed == "duck" for v in active):
            return self.mixer.duck_level, False
        return 1.0, False

    def _bt_target(self) -> float:
        """The phone's stream (Bluetooth) is the external music layer, and it follows the master and music volume:
        silent under MUSIK STOPP, while the clock runs and while local music or an effect with bed ``pause`` plays;
        ducked under effects with bed ``duck``."""
        level, locked = self._external_target()
        return 0.0 if locked else level * self.mixer.master * self.mixer.music_volume

    # ---- the request table (the sound process's API; also the direct mode of the HTTP layer) --------------------
    def handle(self, op: str, args: dict | None = None, blob: bytes = b"", fds: list[int] | tuple = (),
               deadline: float | None = None) -> Any:
        """One API request: ``args`` are what the HTTP layer validated, ``blob`` raw bytes (board JSON, parsed only
        here), ``fds`` open files (uploads; always closed here). Returns a JSON-able result or raises SoundError.
        ``deadline`` (time.monotonic, the server's 503 time): no worker action of this request starts after it."""
        fds = list(fds)
        self._ctx.deadline = deadline
        try:
            fn = getattr(self, "_op_" + op, None) if op.isidentifier() else None
            if fn is None:
                raise SoundError("bad_op", "Unbekannter Aufruf.", 400)
            return fn(args or {}, blob, fds)
        finally:
            self._ctx.deadline = None
            for fd in fds:          # an op that took a file closed it already (EBADF is fine)
                try:
                    os.close(fd)
                except OSError:
                    pass

    def _op_status(self, a, blob, fds):
        return self.snapshot()

    def _op_play(self, a, blob, fds):
        return self.play_tile(_s(a, "tile_id"))

    def _op_play_event(self, a, blob, fds):
        return self.play_event(_s(a, "event"))

    def _op_stop(self, a, blob, fds):
        return self.stop(a.get("layer") or "all")

    def _op_lock(self, a, blob, fds):
        return self.lock_music()

    def _op_unlock(self, a, blob, fds):
        return self.unlock_music(bool(a.get("resume", True)))

    def _op_volume(self, a, blob, fds):
        if a.get("unless_playing") is True:
            # a mode start restoring its volume (modememory.py): decided against the live mixer on the worker, never the
            # published snapshot (it lags by up to PUSH_MIN_S after a stop), so "stop, then switch" restores
            m = self._call(lambda: self.mixer.snapshot()["music"])
            if m["playing"] and not m["paused"]:
                return {"master": self.mixer.master, "music": self.mixer.music_volume, "skipped": True}
        return self.set_volume(a.get("master"), a.get("music"))

    def _op_board(self, a, blob, fds):
        return self.get_board()

    def _op_library(self, a, blob, fds):
        return self.library_view()

    def _op_library_file(self, a, blob, fds):
        sid = _s(a, "id")
        s, p = self.library.get(sid), self.library.path(sid)
        if not s or not p:
            raise SoundError("not_found", "Sound nicht gefunden.", 404)
        return {"path": str(p), "ext": s["ext"]}

    def _op_library_cover(self, a, blob, fds):
        p = self.library.cover_path(_s(a, "id"))
        if p is None:
            raise SoundError("not_found", "Kein Titelbild.", 404)
        return {"path": str(p), "ext": p.suffix.lstrip("."), "v": (self.library.get(_s(a, "id")) or {}).get("cover_v") or ""}

    def _op_upload(self, a, blob, fds):
        names = a.get("names")
        if not isinstance(names, list) or len(names) != len(fds):
            raise SoundError("bad_request", "Dateien und Namen passen nicht zusammen.", 400)
        files = []
        try:
            while fds:
                files.append(os.fdopen(fds.pop(0), "rb"))
                files[-1].seek(0)
            return self.library.add_files(zip([n if isinstance(n, str) else "sound" for n in names], files))
        finally:
            for f in files:
                f.close()

    def _op_upload_zip(self, a, blob, fds):
        if len(fds) != 1:
            raise SoundError("no_files", "Keine Datei.", 422)
        f = os.fdopen(fds.pop(), "rb")
        with f:
            f.seek(0)
            return self.library.add_zip(_s(a, "name") or "sounds.zip", f)

    def _op_rename(self, a, blob, fds):
        return self.library.rename(_s(a, "id"), _s(a, "name"))

    def _op_delete(self, a, blob, fds):
        self.delete_sound(_s(a, "id"))
        return {"ok": True}

    def _op_usb(self, a, blob, fds):
        return {"volumes": self.library.volumes()}

    def _op_usb_files(self, a, blob, fds):
        return {"files": self.library.usb_files(_s(a, "volume"))}

    def _op_usb_import(self, a, blob, fds):
        paths = a.get("paths")
        return self.library.usb_import(_s(a, "volume"), [p for p in paths if isinstance(p, str)]
                                       if isinstance(paths, list) else [])

    def _op_put_board(self, a, blob, fds):
        if len(blob) > MAX_BOARD_BYTES:
            raise SoundError("too_large", "Datei zu groß.", 413)
        return self.put_board(parse_json(blob))

    def _op_import_board(self, a, blob, fds):
        if len(blob) > MAX_BOARD_BYTES + 4096:
            raise SoundError("too_large", "Datei zu groß.", 413)
        body = parse_json(blob)
        if (not isinstance(body, dict) or "export" not in body or set(body) - {"export", "dry_run"}
                or not isinstance(body.get("dry_run", False), bool)):
            raise SoundError("bad_board", "Erwartet {export, dry_run?}.", 422)
        return self.import_board(body["export"], body.get("dry_run", False))

    def _sync_record(self) -> dict:
        raw = self._read_json(self.dir / SYNC_RECORD_FILE)
        try:
            return normalize_sync_record(raw) if raw is not None else empty_sync_record()
        except SoundError:
            return empty_sync_record()          # a damaged file owns nothing

    def _active_lease(self, rec: dict) -> dict | None:
        """The lease of a running sync, or None. One that ends later than LEASE_MAX_S from now is stale: the clock went back (the
        Pi has no battery clock) after the lease was written."""
        lease = rec.get("lease")
        now = self.wall()
        return lease if lease and now < lease["expires"] <= now + LEASE_MAX_S else None

    def _op_sync_record(self, a, blob, fds):
        rec = self._sync_record()
        if not self._active_lease(rec):
            rec.pop("lease", None)
        return {**rec, "now": self.wall()}

    def _op_put_sync_record(self, a, blob, fds):
        """Replace the record. ``lease`` in the body (``{id, ttl_s}``) takes or refreshes the lease of the sync that runs
        (ttl 0 releases it); while another sync holds a lease that has not expired the write is refused (409 ``locked``).
        ``force`` (a backup restore) writes without a lease and drops it."""
        if len(blob) > MAX_SYNC_RECORD_BYTES:
            raise SoundError("too_large", "Datei zu groß.", 413)
        raw = parse_json(blob)
        want = raw.pop("lease", None) if isinstance(raw, dict) else None
        if want is not None and not (isinstance(want, dict) and isinstance(want.get("id"), str)
                                     and re.fullmatch(r"[0-9a-f]{32}", want["id"]) and isinstance(want.get("ttl_s"), (int, float))
                                     and not isinstance(want["ttl_s"], bool) and 0 <= want["ttl_s"] <= LEASE_MAX_S
                                     and isinstance(want.get("hold", False), bool)):
            raise SoundError("bad_record", "Ungültiger Abgleich-Eintrag: lease", 422)
        rec = normalize_sync_record(raw)
        with self._data:
            now = self.wall()
            active = None if a.get("force") is True else self._active_lease(self._sync_record())
            if want and want.get("hold") and not (active and active["id"] == want["id"]):
                raise SoundError("lease_lost", "Die Sperre dieses Musik-Abgleichs ist weg (Wiederherstellung oder abgelaufen).", 409)
            if active and (want is None or want["id"] != active["id"]):
                raise SoundError("locked", f"Ein Musik-Abgleich läuft gerade (noch {int(active['expires'] - now) + 1} s).", 409)
            if want and want["ttl_s"] > 0:
                rec["lease"] = {"id": want["id"], "expires": now + float(want["ttl_s"])}
            try:
                atomic_write_json(self.dir / SYNC_RECORD_FILE, rec)
            except OSError as e:
                raise SoundError("not_saved", "Der Abgleich-Eintrag konnte nicht gespeichert werden.", 507) from e
        return rec

    def _op_settings(self, a, blob, fds):
        return self.settings()

    def _op_put_settings(self, a, blob, fds):
        return self.set_settings(a.get("output_device"), a.get("duck_level"), a.get("stoppage_delay_s"))

    def _op_devices(self, a, blob, fds):
        return {"devices": self.devices()}

    def _op_test_tone(self, a, blob, fds):
        return self.test_tone()

    def _op_disco(self, a, blob, fds):
        return self.get_disco()

    def _op_put_disco(self, a, blob, fds):
        ids = a.get("sound_ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise SoundError("bad_request", "sound_ids fehlt.", 400)
        return self.set_disco(ids, a.get("shuffle"), a.get("repeat"))

    def _op_playlists(self, a, blob, fds):
        return self.playlists()

    def _op_playlist_create(self, a, blob, fds):
        return self.create_playlist(a.get("name", ""))

    def _op_playlist_clone(self, a, blob, fds):
        return self.clone_playlist(a.get("id", ""))

    def _op_playlist_update(self, a, blob, fds):
        return self.update_playlist(a.get("id", ""), a.get("name"), a.get("tile_ids"), a.get("add_sound_ids"),
                                    a.get("shuffle"), a.get("repeat"))

    def _op_playlist_delete(self, a, blob, fds):
        return self.delete_playlist(a.get("id", ""))

    def _op_event_set(self, a, blob, fds):
        return self.set_event(a.get("event", ""), a.get("playlist_id"), a.get("auto"),
                              a.get("lead_id", _UNSET), a.get("combo"), a.get("gap_ms"),
                              a.get("youth_playlist_id", _UNSET))

    def _op_notices(self, a, blob, fds):
        return self.notices()

    def _op_notices_dismiss(self, a, blob, fds):
        return self.dismiss_notices()

    def _op_backups(self, a, blob, fds):
        return self.backups()

    def _op_backup_restore(self, a, blob, fds):
        return self.restore_backup(a.get("name", ""))

    def _op_player_play(self, a, blob, fds):
        return self.player_play(a.get("playlist_id"), a.get("usb"), a.get("tile_id"), a.get("sound_id"))

    def _op_player_pause(self, a, blob, fds):
        return self.player_pause()

    def _op_player_next(self, a, blob, fds):
        return self.player_skip(1, a.get("playlist_id"))

    def _op_player_prev(self, a, blob, fds):
        return self.player_skip(-1, a.get("playlist_id"))

    def _op_external(self, a, blob, fds):
        return self.external()

    def _op_external_control(self, a, blob, fds):
        return self.external_control(a.get("action", ""))

    def _op_disco_play(self, a, blob, fds):
        return self.disco_play()

    def _op_disco_pause(self, a, blob, fds):
        return self.disco_pause()

    def _op_disco_next(self, a, blob, fds):
        return self.disco_next()

    def _op_preview(self, a, blob, fds):
        return self.preview_tile(_s(a, "tile_id"))

    def _op_preview_stop(self, a, blob, fds):
        return self.stop_preview()

    # Bluetooth (operator; the panel confirms removal): every BlueZ call runs on the Bluetooth thread, an op waits for
    # it at most bluetooth.API_WAIT_S and then answers {"pending": true}
    def _op_bluetooth(self, a, blob, fds):
        return self.bt.status()

    def _op_bluetooth_pairing(self, a, blob, fds):
        return self.bt.start_pairing() if a.get("on", True) else self.bt.stop_pairing()

    def _op_bluetooth_confirm(self, a, blob, fds):
        return self.bt.confirm(_s(a, "id"), bool(a.get("accept")))

    def _op_bluetooth_connect(self, a, blob, fds):
        return self.bt.connect(_s(a, "address"))

    def _op_bluetooth_disconnect(self, a, blob, fds):
        return self.bt.disconnect(_s(a, "address"))

    def _op_bluetooth_remove(self, a, blob, fds):
        return self.bt.remove(_s(a, "address"))


def _s(a: dict, key: str) -> str:
    v = a.get(key)
    if not isinstance(v, str):
        raise SoundError("bad_request", f"{key} fehlt.", 400)
    return v

def _unit(v: Any, default: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return default
    return round(max(0.0, min(1.0, float(v))), 3)


def _delay(v: Any, default: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return default
    return round(max(0.0, min(STOPPAGE_DELAY_MAX_S, float(v))), 1)
