"""Glue between scoreboard state, the serial lines and listeners (web UI).

Transmit policy (only with ``auto_send`` and TX enabled; nothing is sent while TX is off)
-------------------------------------------------------------------------------------
Every step builds the wanted telegrams from one state snapshot and queues those whose bytes changed:

* Time ("a", XP line): running clock once at the start, then twice (40 ms apart) per new second. The last minute of
  every period (per-game switch, on by default, #259): the time left as seconds, tenths and hundredths on the four
  clock digits, also when the clock counts up (19:00 of 20:00 -> 59:99 ... 0:00, and 0:00 in the period end
  sequence), sent by a paced chain
  on the XP queue (not by the step): one telegram at a time, at most every ``last_minute_interval_s`` (config
  ``last_minute_interval_ms``, hard floor LAST_MINUTE_MIN_S), its value taken on the TX thread at the instant it goes
  out and rounded down to the hundredth; an identical telegram is skipped. Other jobs on the line (score, horns) go
  out in between, so they are never starved, and a horn blast never piles up stale clock values. Stop telegram when
  stopped; stopped inside the last minute of a live period (#329) the stop telegram blinks, BLINK_S with the time and
  BLINK_S with blank clock digits (one telegram per phase change, so two per second), until the clock starts again;
  above the last minute, at 0.00 (a period end) and after the game it stays static. Timeout and intermission
  countdowns run on the main clock. While no game is running (idle clock, docs/SPEC.md 4.8) the main clock shows
  the time of day HH:MM: two telegrams (40 ms apart) at each minute change, nothing in between (2 per minute). A period end sends the captured sequence ("e" if the end horn is wanted, stop,
  dark repeat). Pregame (docs/SPEC.md 4.11): mode "clock" is the idle clock above; mode "countdown" shows the warm-up
  countdown on the main clock like a game clock (running telegrams twice per new second, a stop telegram while it
  stands) and then the game's starting time; before a game from the Eisplan it runs by itself (#420, warmup.py), the
  time of day follows from its horn on and the starting time from 1 minute before the planned start. Postgame: once the final time has been visible for
  ``postgame_delay_s`` (or the operator asks), the main clock shows the time of day, the score stays, the penalty
  rows go blank.
* Score and period digit ("b", XP line): on change.
* Penalties ("g" home, "h" guest, XD line): on change, and again at least once per second while any penalty runs or
  waits (#318), as the original controller does (captures/2026-11-21_xd280.md): a row in whole minutes does not change
  for up to a minute, so a lost telegram (a third penalty that moved up) would leave the board behind until then. With
  no penalty left the clearing telegram goes once, as before. Penalty times are locked to the game clock (state.py),
  and one step reads the clock once: the XD rows change in the same step as the clock second.
* Horns: "e" (automatic, timed by the board) for the other automatic horns (one blast: a break end, a period end but the
  last), an "f" stream for the manual horn and for the automatic horns whose length matters: the intermission warning
  (3 s), the end of the warm-up (2 s, #420) and the three blasts where the game ends (#424).
  The HUPE button holds the horn (HornLeases): while any operator's lease is alive the engine keeps the XP line fed
  with back-to-back "f" ETX in chunks of HOLD_CHUNK_S, each chunk handed to the TX thread when the previous one has
  left the line, so a release stops the stream within one chunk. Time and score telegrams queued meanwhile go out
  between two chunks.

Each line has one TX queue and thread, so telegrams leave in the order they were produced. A failed send refreshes
the board (time, score, penalties sent again) after ``retry_s``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import secrets
import threading
import time
from collections import OrderedDict, deque
from pathlib import Path
from typing import Any, Callable, NamedTuple

from . import godmode, protocol, warmup
from .capture import JsonlWriter
from .config import atomic_write_json
from .durable import fsync_dir
from .effects import EffectPlayer
from .journal_events import game_time
from .linetest import LineTest
from .sound.events import EventDetector, game_over, outcome
from .testmode import TestModeActive
from .state import Scoreboard, fmt_clock, penalty_display
from .transport import Transport, TxBlocked, TxQueue
from .wallclock import WallClock

log = logging.getLogger(__name__)


PRESTART_SWITCH_MS = 60_000   # the game view shows the time/game-time switch this long before the Eisplan faceoff


class BoardTimeRefused(PermissionError):
    """The time of day cannot go onto the board (#258). ``code``: game_on (a game is in progress), idle_clock_off (the setting
    is off) or clock_not_synced (the system clock is not synchronised)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


SAVED_MAX_AGE_S = 4 * 3600   # a saved game with no activity for this long is discarded (game.discarded.json)
AGE_KEYS = ("aged_from", "aged_boot", "aged_mono")     # how old a save is (Engine._stale): never its content
AGE_STEP_S = 600.0           # the age counted on the monotonic clock goes to the card this often (a power cut keeps it)
UNFINISHED, RESUMABLE, FINISHED, DAMAGED = "unfinished", "resumable", "finished", "damaged"      # Engine.standing
AUTOSAVE_EXTRA_KEYS = ("home_name", "home_short", "guest_name", "guest_short", "test", "teams", "cup_slot", "time_only")   # what autosave_extra may add
MAX_CLOCK_S = 99 * 60 + 59   # four clock digits
PEN_REPEAT_S = 1.0           # the XD penalty telegrams go again after this long while a penalty runs or waits (#318)
WIN_BOARD_S = 15.0           # a home win: the board's Torjubel plays once in full (about 7 s, loops=1); this cap only guards it (owner 2026-12-12, #354)
WIN_BOARD_EFFECT = "celebrate"   # the lab page's Torjubel (effects.py)


_PROCESS = "process-" + secrets.token_hex(8)


def boot_id() -> str:
    """Names this boot of the device: the monotonic clock counts from it. Linux says it; elsewhere every start of the process
    counts as a boot of its own (an age counted there is kept, the time in between counts as nothing)."""
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text("ascii").strip() or _PROCESS
    except (OSError, ValueError):
        return _PROCESS


def _finite(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class Offer(NamedTuple):
    """The game "Spiel fortsetzen" offers (Engine.offered)."""
    game: dict          # the save
    id: str             # its name (Engine.save_id)
    at_stake: bool      # unfinished: nothing takes its place without a question
    replaced: bool      # from game.replaced.json, the game another one took the place of


def tie_to_play(b: Scoreboard) -> bool:
    """A tie after the last period in a mode that states an overtime: overtime, shootout or "Spiel beenden" still decides it. In a
    mode without one (youth, training) both can still be started by hand, but the game is over."""
    return b.decision_pending and (b.preset.overtime_minutes or 0) > 0


class HornLeases:
    """The manual horn held by operators: sounds while any lease is alive (docs/SPEC.md 4.5).

    A press starts a lease with a hold id chosen by the client; the client renews it (about every 250 ms) and
    releases it. A lease ends on release, when no renewal arrived within LEASE_S, when its owner (a WebSocket
    connection) goes away, or when the blast reaches CAP_S. A blast is the sound from a press until the horn has been
    silent for QUIET_S (as wanted() sees it): a release with a new press right after it, or a second operator taking
    over within QUIET_S, continues the same blast. After the cap no lease can sound for COOLDOWN_S. An ended id is
    spent: a late renewal never restarts it, a new press (new id) does. Spent ids never age out; at most SPENT_MAX are
    kept, the least recently touched go first, and a refused renewal touches its id. A release of an unknown id and
    a refused press ("cooldown", "busy") spend the id too. A press always sounds at least MIN_S, so a quick tap is
    not lost. No I/O here: request threads and the event loop only change leases, the engine step and its TX thread
    do the sending. Every method is thread safe."""

    LEASE_S = 0.7          # the panel renews every 250 ms: two renewals may get lost
    CAP_S = 10.0           # hard cap of one blast
    COOLDOWN_S = 2.0       # after the cap no lease sounds for this long (owner default, lane horn-hold)
    QUIET_S = 0.5          # silence that ends a blast; a press after a shorter silence continues it
    MIN_S = 0.3            # minimum blast of a press
    SPENT_MAX = 4096       # at most this many spent ids, the least recently touched go first
    MAX_LEASES = 32        # more simultaneous holders than any rink has operators

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._lock = threading.Lock()
        self._leases: dict[str, tuple[object | None, float]] = {}   # id -> (owner, last renewal)
        self._spent: OrderedDict[str, None] = OrderedDict()        # spent ids, least recently touched first
        self._since: float | None = None   # the current blast started then (None: no blast)
        self._quiet_from: float | None = None   # wanted() has seen the horn silent since then (None: it sounds)
        self._last_on: float | None = None      # last time the horn was seen sounding
        self._min_until = -math.inf        # a press sounds at least until then
        self._cool_until = -math.inf       # after the cap: no lease sounds before then

    def hold(self, hid: str, owner: object | None = None) -> bool:
        """Start or renew. False when the id is spent (released, expired, capped), in the cool-down after the cap,
        or too many leases are held."""
        return self.press(hid, owner) is None

    def press(self, hid: str, owner: object | None = None) -> str | None:
        """Start or renew. None when the lease is alive, else why not: "ended" (the id is spent), "cooldown" (after
        the cap) or "busy" (MAX_LEASES held); a refused id is spent."""
        with self._lock:
            now = self.clock()
            self._update(now)
            if hid in self._spent:
                self._spend(hid)               # still renewed: touched, so the bound keeps it
                return "ended"
            if hid not in self._leases:
                if now < self._cool_until:
                    self._spend(hid)
                    return "cooldown"
                if len(self._leases) >= self.MAX_LEASES:
                    self._spend(hid)
                    return "busy"
                if self._since is None:
                    self._since = now          # a new blast; after a short silence the current one goes on
                self._min_until = max(self._min_until, now + self.MIN_S)
            else:
                owner = self._leases[hid][0] if owner is None else owner
            self._leases[hid] = (owner, now)
            return None

    def release(self, hid: str) -> None:
        """End one lease. Idempotent; an unknown id is spent as well, so a press that arrives after its release
        (HTTP requests can overtake each other) never opens a lease."""
        with self._lock:
            self._leases.pop(hid, None)
            self._spend(hid)

    def release_owner(self, owner: object) -> int:
        """End every lease of ``owner`` (its WebSocket closed). Returns how many ended."""
        with self._lock:
            mine = [hid for hid, (o, _) in self._leases.items() if o is owner]
            for hid in mine:
                del self._leases[hid]
                self._spend(hid)
            return len(mine)

    def release_all(self) -> int:
        """End every lease at once, the minimum blast of a press included (the test mode, issue #223). Their ids are
        spent. Returns how many ended."""
        with self._lock:
            ids = list(self._leases)
            for hid in ids:
                self._spend(hid)
            self._leases.clear()
            self._min_until = -math.inf
            return len(ids)

    def wanted(self) -> bool:
        """Should the horn sound now? Ends expired and capped leases on the way."""
        with self._lock:
            return self._update(self.clock())

    def _spend(self, hid: str) -> None:   # under the lock
        self._spent[hid] = None
        self._spent.move_to_end(hid)
        if len(self._spent) > self.SPENT_MAX:
            self._spent.popitem(last=False)

    def _update(self, now: float) -> bool:   # under the lock
        for hid, (_, renewed) in list(self._leases.items()):
            if now - renewed > self.LEASE_S:
                del self._leases[hid]
                self._spend(hid)
        if not (self._leases or now < self._min_until):
            if self._quiet_from is None:
                # the silence began right after the horn was last seen sounding, even if no step observed it since
                self._quiet_from = self._last_on if self._last_on is not None else now
            if now - self._quiet_from >= self.QUIET_S:
                self._since = None             # silent long enough: the blast is over
            return False
        self._quiet_from = None
        if self._since is not None and now - self._since >= self.CAP_S:
            for hid in self._leases:
                self._spend(hid)
            self._leases.clear()
            self._min_until = -math.inf
            self._since = None
            self._quiet_from = now
            self._cool_until = now + self.COOLDOWN_S    # the silence starts now
            self._last_on = None
            return False
        self._last_on = now
        return True


class Engine:
    # Horn on the board: "f" ETX back to back while it sounds. Blast lengths as in the web UI horn.
    HORN_PATTERNS = {"short": [(0.9, 0.0)], "long": [(1.5, 0.0)], "end": [(0.9, 0.35)] * 3,
                     "warn": [(3.0, 0.0)],      # intermission warning (#253): one 3 s blast
                     "warmup": [(2.0, 0.0)]}    # the end of the warm-up before a game from the Eisplan (#420): one 2 s blast
    HORN_PAUSE_S = 0.35          # least pause between two blasts, also between two separate horns
    HOLD_CHUNK_S = 0.05          # held horn: "f" telegrams per TX job (24 telegrams); a release stops within one
    HOLD_LEAD_S = 0.01           # a paced chunk is handed out this much before the previous one would end
    send_timeout_s = 10.0        # send(wait=True): longest wait for the frame to leave
    retry_s = 1.0                # pause before a failed send is followed by a full refresh
    AUTOSAVE_RUNNING_S = 10.0    # while the clock runs (time moves without a state change), save at most this often
    LAST_MINUTE_MIN_S = 0.05     # hard floor between two last-minute telegrams (#259), whatever the config says
    LAST_MINUTE_MAX_S = 0.1      # ... and the slowest allowed interval
    LAST_MINUTE_LOCK_S = 0.02    # the paced sender waits at most this long for the board lock, else it skips a turn
    LAST_MINUTE_RETRY_S = 0.01   # a paced turn that sent nothing (same telegram, lock busy, phase over) tries again then
    BLINK_S = 0.5                # #329: a stopped last-minute clock, this long the time, this long blank (godmode "blink")

    def __init__(self, transport: Transport, board: Scoreboard, capture_path: str | Path | None = None,
                 auto_send: bool = False, extra_lines: dict[str, Transport] | None = None,
                 autosave_path: str | Path | None = None, autosave_interval_s: float = 2.0,
                 wallclock: WallClock | None = None):
        # Each controller has its own cable to the board: "xp" (black XP 280, clock and score)
        # and optionally "xd" (red XD 280, penalties). ``transport`` is the XP line.
        self.transport = transport
        self.lines: dict[str, Transport] = {"xp": transport, **(extra_lines or {})}
        self.board = board
        self.auto_send = auto_send
        # "Tafel nicht ansteuern" (game-scoped, server.py): no automatic telegram and no horn frame reaches the board,
        # TX and auto_send stay as they are; the devices still get every event (their own horn sound plays)
        self.board_mute = False
        # Line test (linetest.py, issue #185): while on, the normal sending is paused; the test sends its fixed telegrams itself
        self.line_test_on = False
        self.line_test = LineTest(self)
        # Test mode (testmode.py, issue #223): while on, nothing automatic reaches the board; the only serial writes are
        # the explicit test sends (testmode.TestMode, wired as ``test_mode`` by create_app). Persisted in config.json.
        self.test_mode_on = False
        self.test_mode: Any = None
        # Idle clock: time of day while no game runs. No wallclock = off (engine tests); create_app wires the real one.
        self.wallclock = wallclock
        board.wall = self._wall_time        # the time before a game from the Eisplan follows it (#420, warmup.py)
        self.idle_clock = True              # operator setting (config "idle_clock")
        self.disco = False                  # Eisdisco mode: time of day on the board, whatever the game state, until left
        # multi-field mode (#217): only the time on the board. Follows the game-event gate by default, so the key gate, the
        # darkness and state().multi_field.on cannot diverge; a test or the wiring may set its own predicate.
        self.score_dark: Callable[[], bool] = lambda: self.board.game_events_locked()
        self.multi_field_count: Callable[[], int] = lambda: 1  # fields set up (state(): multi_field.count)
        self.disco_kind = "disco"           # which one: "disco" (Eisdisco), "free", "figure" or "training" (same mechanism); only while disco
        # Gott-Modus (docs/SPEC.md 4.10): free digits, templates, animations. Not kept over a restart.
        self.god = godmode.GodPlayer()
        self._god_last: dict[str, Any] = {}  # last queued god telegrams per kind: "time", "score", "pen"
        self._god_sent_at = -math.inf        # monotonic instant the last new god frame went out, any source (floor)
        self._god_sent_frame: tuple | None = None   # its telegrams (a, b, (g, h)): a resend of it is not a new frame
        self.rhythm = godmode.RhythmPlayer()  # horn rhythm of god mode: on-steps are "f" streams on the XP line
        self._rhythm_job: dict | None = None  # the on-step handed to the XP queue (at most one; cancelled by a stop)
        self._rhythm_job_end = -math.inf      # where that on-step ends on the rhythm's grid
        # Horn arbitration of the XP line: a rhythm, the held horn (leases) and the manual horn chain. Held across
        # every check and hand-out that decides who sounds (god rhythm start, step and stop, a hold press, a manual
        # horn of the step). Lock order: board.lock, then this, then _horn_lock / the lease lock / a TX queue.
        self._rhythm_lock = threading.RLock()
        # A one-off notice for the panel ("Update auf vX installiert, Zustand wiederhergestellt", stadionuhr/resume.py):
        # in every state as "resume" until it expires or is dismissed.
        self.notice: dict | None = None
        self.shutdown: str | None = None   # "saving" | "powering_off" while the Pi shuts down or restarts (api_system.py): every panel shows it
        self.shutdown_action: str | None = None   # which of the two: "poweroff" | "restart" (#163)
        self._notice_until = 0.0
        self.postgame_delay_s = 60.0        # postgame: the final time stays this long, then the time of day (config)
        self.writer = JsonlWriter(capture_path) if capture_path else None
        self.recent: deque[dict] = deque(maxlen=500)
        self._listeners: list[Callable[[dict], Any]] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        # "Tafel nicht ansteuern" is the last gate of every queue: a frame queued before the mute never goes out after it
        self._tx = {name: TxQueue(line, lambda data, name=name: self._sent(data, name), self._send_failed, f"tx-{name}",
                                  blocked=lambda: self.board_mute or self.line_test_on or self.test_mode_on)
                    for name, line in self.lines.items()}
        self._last: dict[str, Any] = {}    # last queued frame(s) per kind: "time", "score", "pen"
        self._pen_sent_at = -math.inf       # step instant the penalty telegrams were last queued (repeat, #318)
        self._time_kind: str | None = None  # kind of the last queued time telegram
        self._clock_running = False         # clock state at the previous step (period end detection)
        self._end_horn = False              # the state sounded a period end of a running clock: "e" goes first
        self._end_blasts = False            # ... as three blasts (#424): the "f" stream follows the period-end sequence
        self._held_frame: bytes | None = None  # wanted time frame deliberately not sent (period end sequence went out)
        # Last minute of a countdown (#259): a paced chain of one TX job at a time whose frame is built when it is sent.
        # Lock order: board.lock (step), then _lastmin_lock, then the XP queue; the TX thread takes the board lock only
        # with a timeout (LAST_MINUTE_LOCK_S) and never under _lastmin_lock.
        self.last_minute_interval_s = 0.055     # config "last_minute_interval_ms" (50..100)
        self._mono: Callable[[], float] = time.monotonic   # clock of the paced sender (tests replace it)
        self._lastmin_lock = threading.Lock()
        self._lastmin_on = False                # the step wants the last-minute clock on the board
        self._lastmin_job: dict | None = None   # the chain's job in the XP queue (at most one)
        self._lastmin_at = -math.inf            # instant the last last-minute telegram was built (right before its write)
        self._time_sent_end = -math.inf         # instant any other time telegram had left the line (TX thread)
        self._lastmin_writing = False           # the paced telegram is on the wire (its on_sent is not "another")
        # Blink of a stopped last-minute clock (#329): the stop telegram it shows and the step instant it first did
        self._blink_frame: bytes | None = None
        self._blink_from = -math.inf
        # Horn blasts on the XP line, one at a time: the next is submitted when the previous one has left the line
        # (TxQueue completion), with the pause as delay, so the pause holds whatever was queued ahead of a blast.
        self._horn_lock = threading.Lock()
        self._horn_queue: deque[tuple[float, float, Callable[[BaseException], None]]] = deque()  # (on, pause, on_fail)
        self._horn_busy = False             # a blast is queued or on the wire
        self._horn_end = -math.inf          # monotonic time the last blast left the line
        self._manual_end = -math.inf        # ... the last blast of the manual chain only (a rhythm keeps the pause)
        self._horn_job: dict | None = None  # the manual blast handed to the XP queue (cancelled when a rhythm starts)
        self._warmup_job: dict | None = None     # the horn at the end of the automatic warm-up (#420): a clock start ends it
        # Held horn (HUPE button): leases from the routes, the "f" stream chained chunk by chunk on the TX thread
        self.horn_leases = HornLeases()
        self._hold_lock = threading.Lock()
        self._hold_busy = False             # a chunk is queued or on the wire
        self._hold_on = False               # last published state ("horn_hold" event, state()["horn_hold"])
        self._hold_until = -math.inf        # monotonic time the chunks handed out so far cover on the wire
        self._hold_end = -math.inf          # monotonic time the last chunk left the line (a rhythm keeps the pause)
        self._refresh = False
        self._dark_version: int | None = None   # board version at "Tafel leeren": idle stays dark until it changes
        self._retry_at = 0.0
        self._last_version = -1
        self._step_now: float | None = None  # monotonic instant of the last step's tick
        self._publish_now: float | None = None  # set while run() builds the published state (state() stays wrappable)
        self._error_logged_at = -math.inf
        self._effect_dirty = False         # an effect ended: a dark board gets its dark telegrams again
        self.effects = EffectPlayer(self._effect_send, self._effect_ended)
        # Issue #354: the game end of #349 (sound/events.py), fed the snapshots run() publishes, as sound and light are
        self._game_end = EventDetector()
        self._win_stop: threading.Event | None = None   # the stop flag of the win Torjubel while it may still run
        # Autosave: data/game.json on every change (at most every autosave_interval_s), every 10 s while running.
        self.autosave_path = Path(autosave_path) if autosave_path else None
        self.autosave_interval_s = autosave_interval_s
        self._last_autosave = 0.0
        self._saved_version = -1
        self._last_saved: dict | None = None
        self._last_extra: dict = {}
        # (board version, save id) of the save this engine wrote or loaded last: the stored game is the one on the board
        # while both still hold (saved_is_on_board, #233)
        self._save_mark: tuple[int, str] | None = None
        # An untouched game before its planned start (#420) has a file of its own, so it never replaces a stored real game.
        # ``_sequence_waits``: after a restart without a synchronised clock it waits there (await_sequence)
        self._last_sequence: dict | None = None
        self._sequence_waits: tuple[Callable[[], object], object] | None = None
        self._save_lock = threading.Lock()
        # the game number the stored file belongs to, as far as this engine wrote or loaded it (#442, _make_room_locked)
        self._stored_no: object = None
        # the age of a save without a synchronised clock (_stale): the monotonic clock of this boot (tests replace both)
        self.monotonic: Callable[[], float] = time.monotonic
        self.boot_id = boot_id()
        # the offered games the operator answered "new game" for (give_up): never asked about again; game.given.json
        self._given: frozenset[str] | None = None
        self._given_dirty = False
        self._ages: dict[str, dict] | None = None      # save id -> its age on the monotonic clock (game.ages.json, _mono_age)
        self.guard: Any = None      # the question before a game is replaced (gameguard.GameGuard, set by server.py)
        self.autosave_extra: Callable[[], dict] | None = None   # extra keys for the save (server.py: the teams)
        self.on_save: Callable[[dict, Callable], None] = lambda save, others: None      # before a save is written (gameteams.py)
        self.on_resumed: Callable[[dict], None] = lambda save: None         # after "Spiel fortsetzen", with the save
        # the board holds a practice (#229): it is never saved, the stored game of a real game stays (server.py: the journal)
        self.practice_on_board: Callable[[], bool] = lambda: False
        self._saving: asyncio.Future | None = None
        for name, line in self.lines.items():
            line.on_frame(lambda data, t, name=name: self._record(data, "rx", t, name))

    def close(self) -> None:
        """Stop the TX threads (call before the lines are closed, so nothing is sent into a closed port)."""
        self.line_test.stop("shutdown")
        if self.test_mode is not None:
            self.test_mode.stop()            # a repeating test pattern ends before the lines close
        for q in self._tx.values():
            q.stop()

    # ---- events -------------------------------------------------------
    def add_listener(self, fn: Callable[[dict], Any]) -> None:
        self._listeners.append(fn)

    def remove_listener(self, fn: Callable[[dict], Any]) -> None:
        if fn in self._listeners:
            self._listeners.remove(fn)

    def _publish(self, event: dict) -> None:
        for fn in list(self._listeners):
            if self._loop and self._loop.is_running():
                self._loop.call_soon_threadsafe(fn, event)
            else:
                fn(event)

    def _record(self, data: bytes, direction: str, t: float, line: str = "xp") -> dict:
        tel = protocol.decode(data)
        entry = {"t": t, "dir": direction, "line": line, **tel.to_dict()}
        self.recent.append(entry)
        if self.writer:
            self.writer.frame(data, direction, t, line)
        self._publish({"type": "frame", "frame": entry})
        return entry

    def mark(self, label: str) -> dict:
        t = time.time()
        if self.writer:
            self.writer.mark(label, t)
        entry = {"t": t, "mark": label}
        self.recent.append(entry)
        self._publish({"type": "mark", "mark": entry})
        return entry

    # ---- transmit -----------------------------------------------------
    def _submit(self, line: str, frames: list[bytes], spacing_s: float = 0.0, delay_s: float = 0.0,
                on_fail: Callable[[BaseException], None] | None = None) -> dict:
        if line not in self.lines:
            raise KeyError(f"no line {line!r} configured")
        if not self.lines[line].tx_enabled:
            raise PermissionError("TX disabled. Start with --enable-tx after unplugging the original controller.")
        return self._tx[line].submit(frames, spacing_s, delay_s, on_fail)

    def refuse_if_muted(self) -> None:
        """An explicit board telegram ("Tafel leeren", lab sends, effects, commands) while "Tafel nicht ansteuern" is on
        is refused with an error; the automatic ones are held back silently by the queues' gate. In test mode
        (issue #223) TestModeActive: only the test page sends."""
        if self.test_mode_on:
            raise TestModeActive()
        if self.board_mute:
            raise TxBlocked("Tafel nicht ansteuern ist an: die Tafel bekommt nichts (erst ausschalten).")
        if self.line_test_on:
            raise TxBlocked("Der Leitungstest läuft: die Tafel bekommt nur die Testtelegramme (erst beenden).")

    def _effect_send(self, data: bytes, line: str = "xp") -> None:
        """One effect telegram; the penalty telegrams are skipped without an XD line (or with its TX off)."""
        if line != "xp" and (line not in self.lines or not self.lines[line].tx_enabled):
            return
        self.send(data, line=line)

    def _effect_ended(self) -> None:
        """An effect ended or was stopped: the next step sends the score and the penalties again."""
        self._last.pop("score", None)
        self._last.pop("pen", None)
        self._god_last.clear()
        self._effect_dirty = True

    def send(self, data: bytes, repeat: int = 1, spacing_s: float = 0.05, line: str = "xp", wait: bool = True) -> None:
        """Queue a telegram behind everything queued before on that line. ``wait`` (lab, effects): block until it is
        on the wire and raise its send error (TimeoutError when it did not leave in time). TxBlocked (a PermissionError)
        while "Tafel nicht ansteuern" is on."""
        self.refuse_if_muted()
        job = self._submit(line, [data] * repeat, spacing_s)
        if wait:
            if not job["done"].wait(self.send_timeout_s):
                if self._tx[line].cancel(job):   # never sent late: a caller that got the error may send again
                    raise TimeoutError(f"telegram did not leave the line within {self.send_timeout_s:g} s, "
                                       "it was not sent")
                raise TimeoutError(f"telegram still on the line after {self.send_timeout_s:g} s")
            if job["error"] is not None:
                raise job["error"]

    def _sent(self, data: bytes, line: str) -> None:
        if line == "xp" and data[:1] == b"a":       # TX thread, in line order
            if self._lastmin_writing:
                self._lastmin_writing = False
            else:                                   # any other time telegram: the paced floor also counts from its end
                self._time_sent_end = self._mono()
        if not self.lines[line].loops_back:   # the mock reports its frames as rx itself
            self._record(data, "tx", time.time(), line)

    def _send_failed(self, _exc: BaseException) -> None:
        self._retry_at = time.monotonic() + self.retry_s
        self._refresh = True

    def send_score(self, wait: bool = False) -> bytes:
        with self.board.lock:
            frame = (protocol.encode_score_blank() if self.score_dark() or self.no_game() else
                     protocol.encode_score(self.board.home.score, self.board.guest.score, self.board.period))
        self.send(frame, wait=wait)
        self._last["score"] = frame
        return frame

    def _horn(self, pattern: str) -> None:
        """Each blast is its own job, so time telegrams still go out in the pauses of a three-blast horn. Blast N+1
        is submitted only when blast N has left the line, delayed by the pause: the pause is measured from the real
        end on the wire (also across two horns), so frames queued ahead can delay a blast but never shorten a pause,
        and a second horn never merges into the first."""
        if not self.lines["xp"].tx_enabled:
            raise PermissionError("TX disabled. Start with --enable-tx after unplugging the original controller.")
        failed: list[bool] = []

        def on_fail(_exc: BaseException) -> None:   # never resend: a late horn is worse than none
            if not failed:
                failed.append(True)
                log.error("horn %r: a blast did not go out and is not repeated (a late horn is worse)", pattern)

        with self._horn_lock:
            pause = self.HORN_PAUSE_S                 # to the previous horn
            for on_s, off_s in self.HORN_PATTERNS.get(pattern, self.HORN_PATTERNS["short"]):
                self._horn_queue.append((on_s, pause, on_fail))
                pause = max(off_s, self.HORN_PAUSE_S)
            if self._horn_busy:
                return                                # the running chain picks it up
            self._horn_busy = True
        self._horn_next()

    def _horn_next(self) -> None:
        with self._horn_lock:
            if not self._horn_queue:
                self._horn_busy = False
                return
            on_s, pause, on_fail = self._horn_queue.popleft()
            delay = max(0.0, self._horn_end + pause - time.monotonic())
            # handed out under the lock: a rhythm start clears the queue and cancels this job in one view (the TX
            # thread calls on_done outside its own lock, so this never waits on a completion)
            job = self._tx["xp"].submit([protocol.encode_horn(on_s)], delay_s=delay, on_fail=on_fail,
                                        on_done=self._horn_done)
            self._horn_job = job
        if job["cancelled"]:                          # refused (queue stopping): on_done never comes
            self._horn_reset()

    def _horn_done(self, job: dict) -> None:
        """TxQueue completion of a blast (sender thread). A dropped blast (shutdown) ends the whole chain."""
        if job["cancelled"]:
            self._horn_reset()
            return
        with self._horn_lock:
            self._horn_end = self._manual_end = time.monotonic()
        self._horn_next()

    def _horn_reset(self) -> None:
        with self._horn_lock:
            self._horn_queue.clear()
            self._horn_busy = False
            self._horn_job = None

    # ---- held horn ------------------------------------------------------
    def horn_hold(self, hid: str, owner: object | None = None) -> bool:
        """Press or renew the held horn (no I/O: the engine step starts the stream). False: refused (spent id)."""
        return self.horn_press(hid, owner) is None

    def horn_press(self, hid: str, owner: object | None = None) -> str | None:
        """As horn_hold, with the reason of a refusal ("ended", "cooldown", "busy", "rhythm"); None when the lease
        is alive. A held horn and a god mode rhythm exclude each other: whichever sounds first wins, so a press
        while a rhythm plays is refused ("rhythm", the id is spent) and the rhythm plays on. In test mode every press
        is refused ("test_mode", the id is spent)."""
        if self.test_mode_on:
            self.horn_leases.release(hid)
            return "test_mode"
        with self._rhythm_lock:
            if self.rhythm.playing(time.monotonic()):
                self.horn_leases.release(hid)
                return "rhythm"
            return self.horn_leases.press(hid, owner)

    def horn_release(self, hid: str) -> None:
        self.horn_leases.release(hid)

    def horn_release_owner(self, owner: object) -> int:
        return self.horn_leases.release_owner(owner)

    def _sending(self) -> bool:
        return (self.auto_send and self.transport.tx_enabled and not self.board_mute and not self.line_test_on
                and not self.test_mode_on)

    def _hold_sending(self) -> bool:
        return self._sending()

    def quiet_lines(self, timeout_s: float) -> bool:
        """The test mode is entered (issue #223; ``test_mode_on`` is already set, so every queue's gate is closed): end
        every horn (the leases, the manual horn chain, a rhythm) and wait, at most ``timeout_s``, until no line is in
        the middle of a write. On a real port a long horn stream is cut between two of its pieces (Transport.pieces,
        protocol.horn_chunks). True when
        every line is idle: from then on nothing reaches a line (a line that writes a frame whole is waited for)."""
        self.horn_leases.release_all()
        with self._horn_lock:
            self._horn_queue.clear()
            job = self._horn_job
        if job is not None:
            self._tx["xp"].cancel(job)   # outside _horn_lock: its on_done (_horn_done) takes that lock
        self.god_rhythm_stop()
        end = time.monotonic() + timeout_s
        return all([q.wait_idle(end - time.monotonic()) for q in self._tx.values()])

    def _hold_pump(self) -> None:
        """Hand the next chunk of "f" telegrams to the XP TX thread if the horn is wanted and none is in flight.
        Called by the step (start) and by the completion of the previous chunk (continuation, TX thread), so the
        stream runs back to back without waiting for a step, and stops one chunk after the lease ended."""
        with self._hold_lock:
            if self._hold_busy or not self._hold_sending() or not self.horn_leases.wanted():
                return
            self._hold_busy = True
            # paced by the wire time: a real line returns when the chunk is out (no delay); a line that returns at
            # once (mock) gets the next chunk when this one would have ended, instead of spinning
            now = time.monotonic()
            start = max(now, self._hold_until)
            self._hold_until = start + self.HOLD_CHUNK_S
            delay = max(0.0, start - now - self.HOLD_LEAD_S)
        job = self._tx["xp"].submit([protocol.encode_horn(self.HOLD_CHUNK_S)], delay_s=delay, on_done=self._hold_done)
        if job["cancelled"]:                          # refused (queue stopping): on_done never comes
            with self._hold_lock:
                self._hold_busy = False

    def _hold_done(self, job: dict) -> None:
        with self._hold_lock:
            self._hold_busy = False
            if not job["cancelled"]:
                self._hold_end = time.monotonic()
        if job["cancelled"] or job["error"] is not None:
            return                                    # shutdown or a failed send: the next step decides again
        self._hold_pump()

    def _hold_step(self) -> None:
        on = self.horn_leases.wanted()
        if on != self._hold_on:
            self._hold_on = on
            self._publish({"type": "horn_hold", "on": on})   # the devices play it while it is on
        if on:
            self._hold_pump()

    def refresh_board(self) -> None:
        """Send time, score and penalties again on the next step, even if nothing changed. The XP 280 does this when
        a sport mode is selected or the game is reset (a?000=???0?002, then b??0?0?1?? ), so a blank board comes back."""
        self._retry_at = 0.0
        self._refresh = True
        self._dark_version = None            # an explicit refresh (reset, mode select, TX on) un-clears the board

    def clear_board(self) -> None:
        """Blank the board like T1 (time, lamp, score, period). Local state is not changed. While the idle clock
        would show the time of day the board then stays dark (no minute update) until the game state changes or
        the board is refreshed. TxBlocked while "Tafel nicht ansteuern" is on (nothing changes)."""
        self.refuse_if_muted()
        with self.board.lock:
            self._dark_version = self.board.version
            self._god_last.pop("time", None)      # in god mode the board shows the god frame again on the next step
            self._god_last.pop("score", None)
        self._submit("xp", protocol.encode_clear(), 0.012)

    # ---- idle clock -----------------------------------------------------
    def idle_hhmm(self) -> tuple[int, int] | None:
        """The time of day to show (score, period and penalties dark: owner decision 2026-12-08), or None. Idle = a pregame in mode "clock" (docs/SPEC.md 4.11)
        on a pristine game (phase "game", period 1, clock never started or reset, no score, penalty or timeout, no
        intermission): at power-on, on the start page, after a new game, a preset or a reset following a final.
        "Spiel beginnen" or the first clock start ends it, a final result is never idle. None as well when the
        setting is off or the system clock is not synchronised (the board then shows 0:00 as before)."""
        if self.wallclock is None:
            return None
        if self.disco:      # Eisdisco: the operator chose it, so the idle setting and the game state do not matter
            return self.wallclock.hhmm()
        b = self.board
        if not self.idle_clock or not (b.pregame_active and b.pregame_mode == "clock" and b.is_pristine()):
            return None
        return self.wallclock.hhmm()

    def _wall_time(self) -> float | None:
        """The time of day as epoch seconds, None while it cannot be trusted."""
        return self.wallclock.now().timestamp() if self.wallclock is not None and self.wallclock.synced() else None

    def prestart_hhmm(self) -> tuple[int, int] | None:
        """The time of day on the clock digits after "Spiel beginnen" until the first start of the game clock, unless the
        operator switched to the game time (``board.prestart_time``). Score and period stay. None when the idle clock
        setting is off or the system clock is not synchronised (the board then shows the game time as before)."""
        b = self.board
        if self.wallclock is None or self.disco or not self.idle_clock or not (b.prestart_active and b.prestart_time):
            return None
        return self.wallclock.hhmm()

    def no_game(self) -> bool:
        """No game runs: Eisdisco, or a pristine fresh game in the pregame mode "clock" (power-on, "Neues Spiel", after
        "Spiel abbrechen"). Owner decision 2026-12-08: then score, period and penalties are dark on the board, also when the
        idle clock is off or the system clock is not synchronised (the clock digits then show 0:00 as before)."""
        if self.disco:
            return True
        b = self.board
        return b.pregame_active and b.pregame_mode == "clock" and b.is_pristine()

    def postgame_board(self, now: float | None = None) -> bool:
        """Postgame display: the game is over and its final time has been visible for ``postgame_delay_s`` (or the
        operator asked for the time of day). The penalty rows are blank then, the score stays."""
        b = self.board
        if b.phase != "final" or self.disco or b.decision_pending:   # a tie: overtime or a shootout may follow
            return False
        now = time.monotonic() if now is None else now
        return b.postgame_clock_forced or now - b.final_at >= self.postgame_delay_s

    def postgame_hhmm(self, now: float | None = None) -> tuple[int, int] | None:
        """The time of day on the clock digits after the game, or None (setting off or clock not synchronised: the
        final time stays, as the idle clock shows 0:00 then)."""
        if self.wallclock is None or not self.idle_clock or not self.postgame_board(now):
            return None
        return self.wallclock.hhmm()

    def idle_dark(self) -> bool:
        """Cleared by the operator while the time of day shows (idle, postgame): the board stays blank (call under the
        board lock)."""
        if self._dark_version is not None and self.board.version != self._dark_version:
            self._dark_version = None        # the game state changed: normal frames again
        return self._dark_version is not None and (self.idle_hhmm() is not None or self.postgame_hhmm() is not None)

    def idle_active(self) -> bool:
        return self.idle_hhmm() is not None

    def show_time(self) -> None:
        """The time of day on the cleared board again (#258): the explicit counterpart of ``clear_board``, only while no game
        is in progress (the idle clock or the postgame time of day would show it). BoardTimeRefused otherwise; TxBlocked and
        TestModeActive like ``clear_board``. The board gets the refresh a reset or a TX switch-on does: time of day; idle:
        score, period and penalties stay dark, after a final the final score comes back and the penalty rows stay blank."""
        self.refuse_if_muted()
        with self.board.lock:
            if self.idle_hhmm() is None and self.postgame_hhmm() is None:
                b = self.board
                game = (not self.postgame_board() if b.phase == "final"
                        else not (b.pregame_active and b.pregame_mode == "clock" and b.is_pristine()))
                if game:
                    raise BoardTimeRefused("game_on", "Es läuft ein Spiel: die Uhrzeit kommt nur ohne laufendes Spiel auf die Tafel.")
                if self.wallclock is None or not self.idle_clock:
                    raise BoardTimeRefused("idle_clock_off", "Die Uhrzeit auf der Tafel ist in den Einstellungen ausgeschaltet.")
                raise BoardTimeRefused("clock_not_synced", "Die Uhrzeit ist nicht synchronisiert: sie kann nicht auf die Tafel.")
            self.refresh_board()

    # ---- wanted telegrams (call under the board lock) ----------------
    def _to_start_frame(self, left: float, countdown: tuple[bytes, str, int]) -> tuple[bytes, str, int] | None:
        """What the clock digits show in the countdown to the planned start (#420, owner 2026-12-20): "the clock", and from
        START_SHOWN_S before the start on the game's starting time (None). "The clock" is read as the time of day (to be confirmed); were it the
        countdown itself, the last line would be ``return countdown`` and nothing else would change."""
        if left <= warmup.START_SHOWN_S:
            return None
        hhmm = self.wallclock.hhmm() if self.wallclock is not None and self.idle_clock else None
        return (protocol.encode_time_of_day(*hhmm), "prestart", 0) if hhmm else None

    def _time_frame(self, now: float | None = None) -> tuple[bytes, str, int]:
        """(telegram, kind, clock seconds shown) at ``now`` (the step's tick instant). Kinds: idle, post (postgame time
        of day), break, timeout, pregame (warm-up countdown running), lastmin, running, stopped, lastmin_stop (stopped
        in the last minute of a live period with time left: the step makes it blink, #329)."""
        b, c = self.board, self.board.clock
        idle = self.idle_hhmm()
        if idle is not None:
            return protocol.encode_time_of_day(*idle), "idle", 0
        if self.disco:      # Eisdisco without a synchronised clock: 0:00, never the game clock
            return protocol.encode_time_stopped(0, 0), "stopped", 0
        post = self.postgame_hhmm(now)
        if post is not None:
            return protocol.encode_time_of_day(*post), "post", 0
        pre = self.prestart_hhmm()
        if pre is not None:
            return protocol.encode_time_of_day(*pre), "prestart", 0
        lit = not self.score_dark()      # multi-field mode: only the time, no timeout-used lamps either
        marks = (b.home.timeouts_used > 0 and lit, b.guest.timeouts_used > 0 and lit)
        secs = c.display_seconds(now)
        shown = min(c.shown(secs), MAX_CLOCK_S)
        rem = c.period_length - c.elapsed(now)
        tenths = b.tenths_active(rem)
        if tenths and rem <= 0:
            shown = 0       # the period is over in the last-minute display: the end sequence shows 0:00, also counting up
        cd = b.pregame_cd
        if b.sequence_on:
            # before a game from the Eisplan (#420): the warm-up on the board, then _to_start_frame, then the game's starting
            # time (below)
            phase, rem = b.sequence_now()
            countdown = (protocol.encode_time(math.ceil(rem - 1e-9), home_timeout=marks[0], guest_timeout=marks[1]), "pregame", shown)
            if phase == "warmup":
                return countdown
            if phase == "start" and (frame := self._to_start_frame(rem, countdown)) is not None:
                return frame
        elif b.pregame_active and b.pregame_mode == "countdown" and not cd.done:
            # warm-up countdown on the main clock, with the lamp semantics of the game clock; done: the game's start
            rem = cd.remaining(now)
            left = min(math.ceil(rem - 1e-9), MAX_CLOCK_S)
            if cd.running:
                return protocol.encode_time(left, home_timeout=marks[0], guest_timeout=marks[1]), "pregame", shown
            return protocol.encode_time_stopped(left, int(rem * 10) % 10, False, *marks), "stopped", shown
        if b.intermission.active:
            # the board is a plain display: the intermission countdown as ordinary running time telegrams
            left = math.ceil(b.intermission.remaining(now))
            return protocol.encode_time(left, home_timeout=marks[0], guest_timeout=marks[1]), "break", shown
        if b.timeout.active:
            # XP 280: the main clock shows the timeout countdown, twice per second, lamp stays on
            return protocol.encode_timeout(math.ceil(b.timeout.remaining(now)), *marks), "timeout", shown
        if c.running and tenths:
            # last minute (#259), the remaining time in either direction; 0.00 while the clock still runs is only seen by
            # the paced sender, between the expiry and the step that ends the period
            return protocol.encode_time_last_minute(rem, *marks), "lastmin", shown
        if c.running:
            return protocol.encode_time(shown, home_timeout=marks[0], guest_timeout=marks[1]), "running", shown
        # stop telegram: tenths of the stop moment in [9]; in the last minute seconds, tenth and hundredth of it
        if tenths:
            frame = protocol.encode_time_stopped(rem, None, False, *marks, last_minute=True)
            # #329: it blinks while the period can go on (phase "game", more than 0.00 left); 0.00 at a period end, a
            # break without countdown and the final time stay static
            blink = b.phase == "game" and protocol.last_minute_hundredths(rem) > 0
            return frame, "lastmin_stop" if blink else "stopped", shown
        return protocol.encode_time_stopped(shown, int(secs * 10) % 10, False, *marks), "stopped", shown

    def _blink_phase(self, time_frame: tuple[bytes, str, int], now: float) -> tuple[bytes, str, int]:
        """The step's time frame with the blink of a stopped last-minute clock applied (#329, call under the board lock):
        from the step that first shows a stop telegram, BLINK_S that telegram, BLINK_S the same with blank clock digits,
        and so on. A new stop telegram (another time set, a timeout marker) starts again with the time."""
        frame, kind, shown = time_frame
        if kind != "lastmin_stop":
            self._blink_frame = None
            return time_frame
        if frame != self._blink_frame:
            self._blink_frame, self._blink_from = frame, now
        if int((now - self._blink_from) / self.BLINK_S + 1e-9) % 2:
            frame = protocol.blank_clock_digits(frame)
        return frame, kind, shown

    @staticmethod
    def _board_rows(t) -> tuple[str, str]:
        """The two row texts of the XD board: the minors and majors only. A 10-min misconduct is never on a penalty row
        (#249, the owner's rule and the original plan; #203 showed a running 10 on a free row, taken back): the board
        shows it by its "10 Min" lamp alone (``_lamps``), so the rows stay free for the time penalties. A held
        (coincidental) penalty is never on a row either (#387): its row stays blank while it runs on the panel, in the
        journal and towards hockey-online; it lights no lamp (only a misconduct does)."""
        rows = [penalty_display(p.remaining) if not p.hold else "" for p in t.penalties]
        return rows[0], rows[1]

    @staticmethod
    def _lamps(t, running: bool) -> tuple[bool, bool]:
        """The two "10 Min" lamps of one team as the board shows them now (#249): lit while its misconduct runs, blinking
        in its last 10 s (Team.lamp_lit: lit in the first half of each second, so two XD sends per second then, 48 bytes/s,
        5 % of the line); dark while a 2+10 waits for its minor and for 10 s after an expiry (Team.lamp_gap). The
        operator's indicator lights lamp 1 while no misconduct runs."""
        manual = t.ten_min_manual and not t.lamp(0) and not t.lamp(1)
        return t.lamp_lit(0, running) or manual, t.lamp_lit(1, running)

    def _pens_live(self, blank: bool = False) -> bool:
        """A penalty runs or waits (a row, the queue, a 10-min misconduct) and the board shows the penalty rows: the
        XD telegrams then go at least once per second (#318). ``blank`` as in ``_pen_frames``."""
        if self.disco or blank or self.score_dark():
            return False
        return any(any(p.active and not p.hold for p in t.penalties) or any(not p.hold for p in t.queue)
                   or any(m > 0 for m in t.misconducts)
                   for t in (self.board.home, self.board.guest))

    def _pen_frames(self, blank: bool = False) -> tuple[bytes, ...]:
        """XD 280 g/h: the minor and major rows and the two 10-min lamps (``_lamps``). ``blank``: the postgame board (no
        penalties after the game) and the idle clock (no game)."""
        out = []
        if self.disco or blank or self.score_dark():   # no penalties on the board in Eisdisco mode, after the game or in multi-field mode, whatever it holds
            return tuple(protocol.encode_penalties(n, "", "") for n in ("home", "guest"))
        running = self.board.clock.running
        for name, t in (("home", self.board.home), ("guest", self.board.guest)):
            out.append(protocol.encode_penalties(name, *self._board_rows(t), *self._lamps(t, running)))
        return tuple(out)

    def _time_step(self, frame: bytes, kind: str, shown: int, period_end: bool, arm_in: float | None = None) -> None:
        if kind != "lastmin" and arm_in is None:
            self._lastmin_stop()    # first: no paced telegram is built once the step has moved on
        end_horn, self._end_horn = self._end_horn, False
        end_blasts, self._end_blasts = self._end_blasts, False
        if end_horn or end_blasts or period_end:
            # captured at a period end: "e", stop telegram, stop telegram with dark digits; an intermission follows
            seq = protocol.encode_period_end(shown, horn=end_horn)
            self._submit("xp", seq, 0.02)
            if end_blasts:
                self._horn("end")   # three blasts (#424): the board's "e" is one, so the sequence goes without it, the stream after it
            # record what went out; a stopped frame (final period, no intermission) is not sent on top of the
            # sequence (timeout lamps are not in it), so it is held back instead of being claimed as sent
            self._last["time"], self._time_kind = seq[-1], "stopped"
            self._held_frame = frame if kind == "stopped" else None
        if kind == "lastmin":
            self._held_frame = None
            self._lastmin_ensure()  # the paced chain sends; the step's own frame is only the decision
            return
        if arm_in is not None:
            self._lastmin_ensure(arm_in)   # the first paced telegram right at the start of the last minute (59:99)
            if self._time_kind == "running":
                return                     # no 19:00 / 1:00 for a moment: the clock goes straight to 59:99
        if frame == self._last.get("time") or frame == self._held_frame:
            return
        self._held_frame = None
        repeat = 2 if kind in ("timeout", "idle", "post", "prestart") or (kind == self._time_kind and kind in ("running", "break", "pregame")) else 1
        self._submit("xp", [frame] * repeat, 0.04)
        self._last["time"], self._time_kind = frame, kind

    # ---- last minute of a countdown (#259) -------------------------------
    def _lastmin_interval(self) -> float:
        return min(self.LAST_MINUTE_MAX_S, max(self.LAST_MINUTE_MIN_S, self.last_minute_interval_s))

    def _lastmin_next(self) -> float:
        """Earliest instant of the next paced telegram: one interval after the start of the previous paced one and
        after the end of any other time telegram (the hard floor of the time telegrams on the XP line)."""
        return max(self._lastmin_at, self._time_sent_end) + self._lastmin_interval()

    def _lastmin_arm_in(self, now: float) -> float | None:
        """Seconds until a running clock enters its last-minute display, when that is before the next step (call under
        the board lock), else None."""
        b = self.board
        rem = b.remaining(now)
        if b.clock.running and b.tenths_last_minute and protocol.LAST_MINUTE_S <= rem < protocol.LAST_MINUTE_S + 0.1:
            return rem - protocol.LAST_MINUTE_S + 0.001     # just past the boundary: the board reads 59:99
        return None

    def _lastmin_ensure(self, min_delay: float = 0.0) -> None:
        """The step wants the last-minute clock (``min_delay``: from that far ahead): keep one paced job in the XP
        queue."""
        with self._lastmin_lock:
            self._lastmin_on = True
            if self._lastmin_job is None:
                self._lastmin_submit_locked(min_delay)

    def _lastmin_stop(self) -> None:
        """The step left the last minute (stop, period end, another display): no paced telegram is built any more. A
        job already on the wire finishes before anything the step queues after this."""
        with self._lastmin_lock:
            self._lastmin_on = False
            job, self._lastmin_job = self._lastmin_job, None
        if job is not None:
            self._tx["xp"].cancel(job)      # its on_done sees a job that is no longer current

    def _lastmin_submit_locked(self, min_delay: float = 0.0) -> None:   # under _lastmin_lock
        box: dict = {}
        delay = max(min_delay, self._lastmin_next() - self._mono())
        job = self._tx["xp"].submit([lambda: self._lastmin_frame(box)], delay_s=delay,
                                    on_done=lambda j: self._lastmin_done(j, box))
        self._lastmin_job = None if job["done"].is_set() else job   # a stopping queue refuses it

    def _lastmin_frame(self, box: dict) -> bytes | None:
        """The paced telegram, built on the TX thread right before it goes out: the remaining time of this instant,
        rounded down. None (nothing is written) when the step has left the last minute, when the hard floor since the
        previous one has not passed, when the board lock is busy, or when the board already shows this telegram."""
        if not self._lastmin_on or self._mono() < self._lastmin_next() - 1e-6:   # 1e-6: float noise only
            return None
        if not self.board.lock.acquire(timeout=self.LAST_MINUTE_LOCK_S):
            return None
        try:
            now = self._mono()
            if not self._lastmin_on or self.effects.current or self.god.source is not None or not self._sending():
                return None
            frame, kind, _ = self._time_frame(now)
        finally:
            self.board.lock.release()
        if kind != "lastmin" or frame == self._last.get("time"):
            return None
        box["frame"] = frame
        self._lastmin_at, self._lastmin_writing = now, True
        return frame

    def _lastmin_done(self, job: dict, box: dict) -> None:
        """A paced job ended (TX thread, or the step's cancel): record what went out, chain the next one."""
        with self._lastmin_lock:
            self._lastmin_writing = False       # also when the gate held it back (no on_sent came)
            if job is not self._lastmin_job:
                return
            self._lastmin_job = None
            if "frame" in box and job["error"] is None:
                self._last["time"], self._time_kind = box["frame"], "lastmin"
            if self._lastmin_on:      # a turn that built nothing never spins the TX thread
                self._lastmin_submit_locked(0.0 if "frame" in box else self.LAST_MINUTE_RETRY_S)

    # ---- Gott-Modus (docs/SPEC.md 4.10) -------------------------------
    def god_refusal(self) -> godmode.GodRefused | None:
        """Why god mode cannot start now (call under the board lock): a running game clock or countdown, Eisdisco."""
        b = self.board
        if b.clock.running:
            return godmode.GodRefused("clock", "The game clock is running: stop it before Gott-Modus.")
        if b.timeout.active:
            return godmode.GodRefused("timeout", "A timeout is running: wait for its end or cancel it first.")
        if b.intermission.active:
            return godmode.GodRefused("intermission", "The intermission countdown is running: end it first.")
        if self.disco:
            return godmode.GodRefused("disco", "Eisdisco / Freier Lauf is on: leave it first.")
        return None

    def god_play(self, source: godmode.Source, meta: dict) -> None:
        """Show ``source`` (a template or an animation) on the board. Enters god mode (raises GodRefused while the
        game clock or a countdown runs); the game itself is not touched."""
        with self.board.lock:
            refused = self.god_refusal()
        if refused is not None:
            raise refused
        self.effects.stop()                  # joins the effect thread: never under the board lock
        with self.board.lock:
            refused = self.god_refusal()     # checked again: the clock may have started meanwhile
            if refused is not None:
                raise refused
            self.god.play(source, meta)
            self._god_last.clear()
            self.board.touch()               # publish the new state at once

    def god_play_template(self, frame: godmode.Frame, meta: dict) -> None:
        self.god_play(godmode.Still(frame), meta)

    def god_play_animation(self, anim: godmode.Animation, meta: dict) -> None:
        self.god_play(anim, meta)

    # Horn rhythm (docs/SPEC.md 4.10). Cost: no timer, no thread; the step (every 50 ms) hands out at most one on-step
    # per call and only when the previous one has left the line, so a play of n on-steps is at most n jobs on the XP
    # line, never a backlog, and nothing during off-steps.
    def god_rhythm_play(self, rhythm: godmode.Rhythm, bpm: Any = godmode.BPM_BASE, meta: dict | None = None) -> None:
        """Play ``rhythm`` on the board horn. Only while god mode is on (GodRefused ``not_god``) and nothing counts
        (``clock``...); GodError when it breaks a limit at this tempo; GodRefused ``busy`` / ``cooldown``, or
        ``horn`` while the horn is held. A manual horn chain still waiting is dropped (a blast already on the wire
        ends by itself, the first on-step waits for it plus HORN_PAUSE_S). Check and start in one hold of the board
        lock: god_stop and a clock start cannot slip in between."""
        with self.board.lock, self._rhythm_lock:
            refused = self.god_refusal()
            if self.test_mode_on:
                refused = godmode.GodRefused("test_mode", TestModeActive().args[0])
            if refused is None and not self.god.active:
                refused = godmode.GodRefused("not_god", "Gott-Modus is not on: show a template or an animation first.")
            if refused is None and (self.horn_leases.wanted() or self._hold_busy):
                refused = godmode.GodRefused("horn", "The horn is held: release it first.")
            if refused is not None:
                raise refused
            self.rhythm.start(rhythm, bpm, meta or {"kind": "rhythm", "id": None, "name": rhythm.name},
                              time.monotonic())
            with self._horn_lock:
                self._horn_queue.clear()
                job = self._horn_job
            if job is not None:
                self._tx["xp"].cancel(job)   # outside _horn_lock: its on_done (_horn_done) takes that lock
            self.board.touch()

    def god_rhythm_stop(self) -> bool:
        """Stop at once: the queued on-step is taken off the line; one already on the wire ends within its own step."""
        with self.board.lock, self._rhythm_lock:
            was = self._rhythm_stop_locked()
            if was:
                self.board.touch()
        return was

    def _rhythm_stop_locked(self) -> bool:   # under board.lock and _rhythm_lock
        was = self.rhythm.stop(time.monotonic())
        job, self._rhythm_job = self._rhythm_job, None
        if job is not None:
            self._tx["xp"].cancel(job)
        return was

    def _rhythm_done(self, job: dict) -> None:
        """Sender thread: the on-step left the line. A manual horn after it keeps the horn pause."""
        if not job["cancelled"]:
            with self._horn_lock:
                self._horn_end = time.monotonic()

    def _rhythm_step(self, now: float) -> None:
        """One hold of the board lock from the god mode check to the stored job, as god_stop and a clock start take
        it too: an on-step is either handed out before them (and cancelled by the stop if still queued) or never."""
        if not self.rhythm.active:
            if self._rhythm_job is not None and not self._rhythm_job["done"].is_set():
                self._rhythm_take_back(now)
            return
        with self.board.lock, self._rhythm_lock:
            if not self.rhythm.active:
                self._rhythm_take_back_locked(now)
                return
            if not self.god.active or self.god_refusal() is not None:
                self._rhythm_stop_locked()   # god mode left or the clock started: never a horn outside god mode
                self.board.touch()
                return
            prev = self._rhythm_job
            # the line is busy: no second on-step behind the previous one; one whose window is over never sounds late
            if prev is not None and not prev["done"].is_set() and (
                    now < self._rhythm_job_end - godmode.MIN_SEND_S or not self._tx["xp"].cancel(prev)):
                return
            if self._horn_busy or self._hold_busy:   # a manual blast or hold chunk still on the wire
                return
            if now < max(self._manual_end, self._hold_end) + self.HORN_PAUSE_S - 1e-9:
                return                       # the pause after the last blast; the step comes shortened, on grid
            due = self.rhythm.due(now)
            if due is None or not self._sending():
                return                       # TX off: the timeline moves for the panel, nothing is sent
            _, _, end = due
            self._rhythm_job_end = end
            self._rhythm_job = self._tx["xp"].submit(
                [protocol.encode_horn(min(end - now, godmode.ON_MAX_MS / 1000))],
                on_fail=lambda _e: log.error("horn rhythm: an on-step did not go out and is not repeated"),
                on_done=self._rhythm_done)

    def _rhythm_take_back(self, now: float) -> None:
        with self.board.lock, self._rhythm_lock:
            self._rhythm_take_back_locked(now)

    def _rhythm_take_back_locked(self, now: float) -> None:
        """The rhythm ended by itself while its last on-step still waits behind a busy line: once that step's window
        is over it never sounds late (the same rule as between two on-steps)."""
        job = self._rhythm_job
        if job is not None and not job["done"].is_set() and now >= self._rhythm_job_end - godmode.MIN_SEND_S:
            self._tx["xp"].cancel(job)

    def god_stop(self) -> bool:
        """Leave god mode: the normal telegrams of the game go out again on the next step. True if it was on."""
        with self.board.lock:      # atomic against _god_step and _rhythm_step (both check under this lock)
            with self._rhythm_lock:
                rhythm_was = self._rhythm_stop_locked()
            if not self.god.stop():
                if rhythm_was:
                    self.board.touch()
                return False
            self._god_last.clear()
            self._time_kind = self._held_frame = None   # the normal time frame goes out, whatever was held before
            self.refresh_board()
            self.board.touch()
        return True

    def _god_step(self, frame: godmode.Frame, xd_ok: bool, src: godmode.Source | None) -> None:
        """Send the telegrams of the current god frame that changed (TX gate checked by the caller). ``src`` is the
        source ``frame`` came from: if god mode ended or another source was played since, nothing is sent (the next
        step does the right thing). God frames go out at most every MIN_FRAME_S, measured from the last god frame
        sent by any source: faster plays are coalesced, the latest wins and is sent at the next allowed slot."""
        with self.board.lock:
            if src is None or self.god.source is not src:
                return
            now = time.monotonic()
            if self._refresh and now >= self._retry_at:   # failed send or TX switched on: resend all
                self._refresh = False
                self._god_last.clear()
                self._last.clear()
            tel = godmode.encode_frame(frame)
            out = [(kind, data) for kind, data in (("time", tel["xp"][0]), ("score", tel["xp"][1]))
                   if data != self._god_last.get(kind)]
            pens = tuple(tel["xd"])
            pens_due = xd_ok and pens != self._god_last.get("pen")
            if not (out or pens_due):
                return
            whole = (tel["xp"][0], tel["xp"][1], pens)
            if whole != self._god_sent_frame and now - self._god_sent_at < godmode.MIN_FRAME_S - 1e-9:
                return                       # floor across every source: the latest frame goes at the next slot
            if whole != self._god_sent_frame:   # a resend of the same frame (T1, effect end, retry) is no new frame
                self._god_sent_frame, self._god_sent_at = whole, now
            for kind, data in out:
                self._god_last[kind] = data
                self._submit("xp", [data])
            if pens_due:
                self._god_last["pen"] = pens
                self._submit("xd", list(pens), 0.014)   # h 14 ms after g, as captured

    # ---- autosave -----------------------------------------------------
    def autosave(self, force: bool = False) -> bool:
        """Write the game to disk if one is active and it changed. Returns True when a file was written. A practice is
        never written, also not with ``force`` (#229): the file may hold a real game that waits for "Spiel fortsetzen"."""
        if not self.autosave_path:
            return False
        with self._save_lock:
            self._keep_given_locked()
            now = time.monotonic()
            if not force and not self._autosave_due(now):
                return False
            self._last_autosave = now
            with self.board.lock:      # one hold: the practice check and the export see the same game
                self._saved_version = self.board.version
                practice = self.practice_on_board()
                game = not practice and self.game_kept()
                sequence = not practice and not game and self.board.sequence_on
                left = not sequence and self._sequence_left()
                data = self.board.export_state() if game or sequence else None
                # told in this hold: a restored backup may give the game another number right after it (renumbered)
                moves = game and data.get("game_no") != self._stored_no
            if left:
                self._drop_sequence()
            if data is None or (sequence and data == self._last_sequence):
                return False
            extra = self._extra()
            if game and data == self._last_saved and extra == self._last_extra:     # (a team changed by hand is a change too)
                if self._save_mark is not None:   # nothing new to write: the stored game is still the board's
                    self._save_mark = (self._saved_version, self._save_mark[1])
                return False
            try:
                payload = self._payload(data, extra)
                if moves:
                    self._make_room_locked(data.get("game_no"))
                if game:
                    self._keep_teams(payload)
                atomic_write_json(self.sequence_path if sequence else self.autosave_path, payload)
                if game and self._last_saved is None:
                    self._drop_copy_locked(payload)
            except Exception:  # also runs in an executor, where nobody would see it
                log.exception("autosave failed")
                return False
            if sequence:
                self._last_sequence, self._sequence_waits = data, None
                return True
            self._last_saved, self._last_extra = data, extra
            self._save_mark = (self._saved_version, self.save_id(payload))
            return True

    def _extra(self) -> dict:
        """What the server adds to a save: the teams (gameteams.py) and whether it is a test."""
        if self.autosave_extra is None:
            return {}
        try:
            got = dict(self.autosave_extra())
            # only the known keys, plain strings or None: never a game key, never unwritable JSON
            extra = {k: got[k] for k in AUTOSAVE_EXTRA_KEYS if k in got and (got[k] is None or isinstance(got[k], str))}
            if isinstance(got.get("teams"), dict):
                extra["teams"] = json.loads(json.dumps(got["teams"]))
            return extra
        except Exception:   # a missing extra must never cost the save
            log.exception("autosave extras failed")
            return {}

    def _keep_teams(self, payload: dict) -> None:
        try:
            self.on_save(payload, lambda: map(self._read_saved, (self.autosave_path, self.replaced_path, self.discarded_path)))
        except Exception:       # a crest must never cost the save
            log.exception("the crests of the game could not be kept")

    def _payload(self, data: dict, extra: dict | None = None) -> dict:
        """``data`` (export_state) as it goes into a file: with the teams and the time of the save."""
        extra = self._extra() if extra is None else extra
        # saved_synced: was the clock trustworthy when saved_at was written (the Pi starts at a stale time)
        synced = bool(self.wallclock is not None and self.wallclock.synced())
        # aged_boot, aged_mono: the last activity on the monotonic clock of this boot, for an age without a synchronised clock
        return {**data, **extra, "saved_at": int(time.time()), "saved_synced": synced, "aged_boot": self.boot_id,
                "aged_mono": round(self.monotonic(), 3)}

    @property
    def sequence_path(self) -> Path:
        """The untouched game from the Eisplan whose time before the game runs by itself (#420), in the autosave format."""
        return self.autosave_path.with_name("warmup.json")

    def _sequence_left(self) -> bool:
        """The stored warm-up is over: the board does not hold it, and it does not wait for the clock (await_sequence) any
        more, or the operator chose something since. Under the board lock."""
        return self._sequence_waits is None or self._sequence_waits[0]() != self._sequence_waits[1]

    def _drop_sequence(self) -> None:
        """Nothing to go on with, and a restart must not bring it back. Under the save lock; game.json is never touched."""
        self._last_sequence = self._sequence_waits = None
        try:
            if self.sequence_path.exists():
                self.sequence_path.unlink(missing_ok=True)
                fsync_dir(self.sequence_path.parent)
        except OSError:
            log.exception("the stored warm-up could not be removed")

    @staticmethod
    def save_id(d: dict) -> str:
        """Names a save by its content (as written to and read from game.json): any other save has another id. How old it is
        (``AGE_KEYS``, discard_saved_if_stale) is no content."""
        plain = json.loads(json.dumps({k: v for k, v in d.items() if k not in AGE_KEYS}, default=str))
        return hashlib.sha256(json.dumps(plain, sort_keys=True).encode("utf-8")).hexdigest()[:16]

    def _read_saved(self, path: Path | None = None) -> dict | None:
        path = path or self.autosave_path
        if not path or not path.exists():
            return None
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or d.get("version") != 1 or not all(k in d for k in ("settings", "home", "guest", "period", "phase")):
                return None
            at = d.get("saved_at")
            if isinstance(at, float) and not math.isfinite(at):
                d.pop("saved_at")          # a hand-edited NaN or Infinity: treated as unknown, never discarded, never sent
            return d
        except (OSError, ValueError):
            log.warning("unreadable autosave %s", path)
            return None

    def saved_numbers(self) -> list[object]:
        """The game numbers in the stored game, the stored warm-up and the replaced game (journal.py, #433, #442), None where
        there is none."""
        files = (self.autosave_path, self.sequence_path, self.replaced_path) if self.autosave_path else ()
        return [(self._read_saved(p) or {}).get("game_no") for p in files]

    # ---- the game that is offered (#442) ----------------------------------------------------------------------------
    @property
    def replaced_path(self) -> Path:
        """The last real game that another one took the place of, in the autosave format (_make_room_locked): the way back
        from a mistake."""
        return self.autosave_path.with_name("game.replaced.json")

    @property
    def discarded_path(self) -> Path:
        return self.autosave_path.with_name("game.discarded.json")

    def _probe(self, d: dict) -> Scoreboard | None:
        probe = Scoreboard()
        probe.preset_lookup = self.board.preset_lookup
        try:
            probe.import_state(d)
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
        return probe

    @staticmethod
    def standing(b: Scoreboard) -> str:
        """What the game on ``b`` is when another one comes. UNFINISHED: something happened in it and it is not over, so it is
        at stake; a tie in a mode with an overtime is not over. FINISHED: ended, aborted or decided, nothing to resume.
        RESUMABLE: "Spiel fortsetzen" can bring it back, but nothing is lost with it: an untouched 0:0 (also with a warm-up
        countdown), or a game that only the horn of the last period ended (it can be reopened)."""
        if b.is_pristine():
            return RESUMABLE
        if b.phase != "final" or tie_to_play(b):
            return UNFINISHED
        return RESUMABLE if b.final_reason in (None, "period_end") else FINISHED    # None: a save of an old version

    def _standing_of(self, d: dict) -> str:
        """``standing`` of a save. A HockeyOnline test game is never at stake. DAMAGED: it does not load, so it is not offered."""
        b = self._probe(d)
        if b is None:
            return DAMAGED
        kind = self.standing(b)
        return RESUMABLE if d.get("test") and kind == UNFINISHED else kind

    def _empty(self, d: dict) -> bool:
        """Nothing anybody would want back: an untouched 0:0 game (also with a warm-up countdown), or a HockeyOnline test."""
        b = None if d.get("test") else self._probe(d)
        return bool(d.get("test")) or (b is not None and b.is_pristine())

    def _aged_from(self, d: dict) -> float | None:
        """The moment the age of a save counts from: its last activity when a synchronised clock wrote that, else the first
        look at it with a synchronised clock (discard_saved_if_stale); None: not known yet."""
        def at(v: object) -> float | None:
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
        saved = at(d.get("saved_at")) if d.get("saved_synced") is True else None
        return at(d.get("aged_from")) if saved is None else saved

    @property
    def ages_path(self) -> Path:
        return self.autosave_path.with_name("game.ages.json")

    def _age_records(self) -> dict[str, dict]:
        """save id -> {"boot", "mono", "s"}: since ``mono`` on the monotonic clock of ``boot`` the save is ``s`` seconds older.
        A file of its own, so a look never changes a save."""
        if self._ages is None:
            got: object = None
            try:
                got = json.loads(self.ages_path.read_text("utf-8")) if self.autosave_path else None
            except (OSError, ValueError):
                pass
            self._ages = {k: v for k, v in got.items() if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("boot"), str)
                          and _finite(v.get("mono")) and _finite(v.get("s")) and v["s"] >= 0} if isinstance(got, dict) else {}
        return self._ages

    def _age_base(self, d: dict) -> tuple[float, float] | None:
        """(mono, seconds counted before it) of the save in this boot, None when this boot knows nothing of it yet."""
        rec = self._age_records().get(self.save_id(d))
        if rec is not None and rec["boot"] == self.boot_id:
            return float(rec["mono"]), float(rec["s"])
        if d.get("aged_boot") == self.boot_id and _finite(d.get("aged_mono")):
            return float(d["aged_mono"]), 0.0           # written in this boot: its last activity
        return None

    def _mono_age(self, d: dict) -> float | None:
        """The age of a save on the monotonic clock, also while the clock is not synchronised: since its save in this boot, or
        since the first look in this boot (discard_saved_if_stale) with what the boots before counted. The time the device
        was off is not known: it counts as nothing. None: not looked at in this boot yet."""
        base = self._age_base(d)
        return None if base is None else base[1] + max(0.0, self.monotonic() - base[0])

    def _stale(self, d: dict) -> bool:
        """More than SAVED_MAX_AGE_S old: by a synchronised clock (``_aged_from``), or by the monotonic clock (``_mono_age``),
        which runs also while the clock is not synchronised."""
        at, age = self._aged_from(d), self._mono_age(d)
        return ((at is not None and self.wallclock is not None and self.wallclock.synced()
                 and self.wallclock.now().timestamp() - at > SAVED_MAX_AGE_S)
                or (age is not None and age > SAVED_MAX_AGE_S))

    # ---- the answer "new game" (#442): a stored game is asked about once
    @property
    def given_path(self) -> Path:
        return self.autosave_path.with_name("game.given.json")

    def _given_ids(self) -> frozenset[str]:
        if self._given is None:
            ids: object = None
            try:
                d = json.loads(self.given_path.read_text("utf-8")) if self.autosave_path else None
                ids = d.get("ids") if isinstance(d, dict) else None
            except (OSError, ValueError):
                pass
            self._given = frozenset(i for i in ids if isinstance(i, str) and len(i) == 16) if isinstance(ids, list) else frozenset()
        return self._given

    def give_up(self, oid: str) -> None:
        """The operator answered "new game" for the offered game ``oid``: it is never asked about again. It stays offered
        without a question (``offered``) until it is resumed, discarded or too old. A plain attribute change, so it may run
        under the board lock; it goes to the card with the next save (``_keep_given_locked``)."""
        given = self._given_ids()
        if oid not in given:
            self._given, self._given_dirty = given | {oid}, True

    def keep_given(self) -> None:
        """``_keep_given_locked`` for a caller that holds the save lock (``saving``) already."""
        self._keep_given_locked()

    def _keep_given_locked(self) -> None:
        """The answers to the card, only for the games that are still offered from a file. Under the save lock."""
        if not self._given_dirty or not self.autosave_path:
            return
        self._given_dirty = False
        given = self._given_ids()
        ids = sorted(given & {self.save_id(d) for d in map(self._read_saved, (self.autosave_path, self.replaced_path)) if d})
        try:
            if ids:
                atomic_write_json(self.given_path, {"ids": ids})
            elif self.given_path.exists():
                self._remove_locked(self.given_path)
        except OSError:
            self._given_dirty = True            # tried again with the next save
            log.exception("the answer for the stored game could not be kept")

    def offered(self, without: object = None) -> Offer | None:
        """THE game that "Spiel fortsetzen" offers, the only place that says so: the guard's question and its confirmation, the
        anchor hold, the card of the Start page, "Verwerfen" and the age limit all ask here.

        game.json when it holds an unfinished game, else the replaced game (game.replaced.json) when that is one; both are at
        stake unless the operator answered "new game" for them already (``give_up``). With neither, what game.json holds and
        can still be resumed, at no stake (``standing``). Nothing older than 4 h.
        ``without``: as if the save of the game with this number were gone. Reads files only, so it may run under the board
        lock; under the save lock the files stay as they are."""
        if not self.autosave_path:
            return None
        stored, replaced = self._read_saved(), self._read_saved(self.replaced_path)
        number = None if stored is None else stored.get("game_no")
        if stored is not None and ((without is not None and number == without)
                                   or (self._stale(stored) and not (self.board_is_stored(number) and self.game_kept()))):
            stored = None               # (a game that stands still on the board is in use, however long)
        if replaced is not None and (self._stale(replaced) or (number is not None and replaced.get("game_no") == number)
                                     or (without is not None and replaced.get("game_no") == without)):
            replaced = None             # (the same game in both files: a power cut or a card error while it moved)
        kind = None if stored is None else self._standing_of(stored)
        sid = None if stored is None else self.save_id(stored)
        rid = None if replaced is None or self._standing_of(replaced) != UNFINISHED else self.save_id(replaced)
        given = self._given_ids()
        if kind == UNFINISHED:
            return Offer(stored, sid, at_stake=sid not in given, replaced=False)
        if rid is not None:
            return Offer(replaced, rid, at_stake=rid not in given, replaced=True)
        if kind == RESUMABLE:
            return Offer(stored, sid, at_stake=False, replaced=False)
        return None

    def offered_summary(self, o: Offer) -> dict:
        """The offered game as the Start page shows it; ``replaced``: it is the one another game had replaced."""
        return {**self.summary_of(o.game), **({"replaced": True} if o.replaced else {})}

    def board_is_stored(self, number: object) -> bool:
        """The game ``number`` on the board has had its place on the card already, whatever it looks like now (a goal that was
        taken back): no other game is at stake in it any more."""
        return number is not None and number == self._stored_no

    # ---- the files: game.json, the replaced game, the discarded copy
    def _move_locked(self, src: Path, dst: Path) -> bool:
        try:
            src.replace(dst)
            fsync_dir(src.parent)      # #275: a power cut must not bring the game back to its old place
        except FileNotFoundError:
            return False
        except OSError:
            log.exception("%s could not be moved to %s", src.name, dst.name)
            return False
        return True

    def _remove_locked(self, path: Path) -> bool:
        try:
            path.unlink(missing_ok=True)
            fsync_dir(path.parent)
        except OSError:
            log.exception("%s could not be removed", path.name)
            return False
        return True

    def _put_aside_locked(self, d: dict) -> bool:
        """``d``, the content of game.json, leaves it for another game. An unfinished one becomes the replaced game, and the one
        that was that before (a question named it) the discarded copy. A stale one, or one that only the horn ended, goes to
        that copy. A finished, an empty or a test game stays where it is: the next save takes its place."""
        kind = self._standing_of(d)
        if kind == UNFINISHED and not self._stale(d):
            before = self._read_saved(self.replaced_path)
            if (before is not None and self._standing_of(before) == UNFINISHED
                    and (d.get("game_no") is None or before.get("game_no") != d.get("game_no"))):
                self._move_locked(self.replaced_path, self.discarded_path)
            return self._move_locked(self.autosave_path, self.replaced_path)
        if kind == FINISHED or self._empty(d) or (kind != UNFINISHED and self._copy_is_unfinished()):
            return True
        return self._move_locked(self.autosave_path, self.discarded_path)

    def _played(self, d: dict) -> tuple:
        """How much was played in save ``d``, to compare two: something at all (not empty), not over (a game that is over never
        pushes an unfinished one out, ``_copy_is_unfinished``), the game seconds, the goals."""
        b = None if d.get("test") else self._probe(d)
        if b is None or b.is_pristine():
            return (0, 0, 0.0, 0)
        return (1, int(self._standing_of(d) == UNFINISHED), round(game_time(b), 1), b.home.score + b.guest.score)

    def _copy_has_more(self, d: dict) -> bool:
        """A stale save ``d`` leaves the card for the discarded copy (one file). The copy holds a game with more played in it:
        that one stays and ``d`` goes. Either way a played game that goes is named in the log, never lost silently. Under the
        save lock."""
        kept = self._read_saved(self.discarded_path)
        if kept is None:
            return False
        mine, theirs = self._played(d), self._played(kept)
        lost, more = (d, True) if theirs > mine else (kept, False)
        if self._played(lost)[0]:
            log.warning("one discarded copy for two games: %d:%d (game %s) is dropped, the one with more played in it stays",
                        lost["home"]["score"], lost["guest"]["score"], lost.get("game_no"))
        return more

    def _copy_is_unfinished(self) -> bool:
        """The discarded copy holds an unfinished game: no game that is over pushes it out by itself."""
        d = self._read_saved(self.discarded_path)
        return d is not None and self._standing_of(d) == UNFINISHED

    def _make_room_locked(self, number: object) -> None:
        """Before the game ``number`` is written: what another game has in the file is put aside first. The net under the guard:
        no way to a new game loses the stored one, also one that nobody thought of."""
        if number is None or number == self._stored_no:
            return
        d = self._read_saved()
        if d is None or d.get("game_no") == number or self._put_aside_locked(d):
            self._stored_no = number

    def _drop_copy_locked(self, payload: dict) -> None:
        """The game just written is not the replaced one any more (a card that refused the move of ``take_place_locked``)."""
        d, number = self._read_saved(self.replaced_path), payload.get("game_no")
        if d is not None and number is not None and d.get("game_no") == number:
            self._remove_locked(self.replaced_path)

    def replaced_free_locked(self) -> bool:
        """game.replaced.json can take a game: there is none, or the one there is stale (never offered any more). A stale one goes
        as ``discard_saved_if_stale`` lets it go: to the discarded copy, or off the card when that copy has more played in it.
        Used only by the release of a cup game set aside for the way back (resume.py, #475). Under the save lock."""
        d = self._read_saved(self.replaced_path)
        if d is not None and self._stale(d):
            if self._copy_has_more(d):
                self._remove_locked(self.replaced_path)
            else:
                self._move_locked(self.replaced_path, self.discarded_path)
        return not (self.replaced_path.exists() or self.replaced_path.is_symlink())

    def saving(self) -> threading.Lock:
        """The save lock, for a step that moves the stored game together with a change of the board. Taken before the team
        library and the board, never inside them; no autosave runs meanwhile."""
        return self._save_lock

    def game_payload(self) -> dict:
        """The game on the board as its save would be. Under the board lock."""
        return self._payload(self.board.export_state())

    def keep_stored(self, payload: dict) -> None:
        """Something else took the board: its game ``payload`` (``game_payload``, taken in the hold of the change) is stored as it
        was in that moment, not as the last autosave saw it, so a game ended since then is not offered. One with nothing in it
        leaves no save behind. Under the save lock, not under the board lock."""
        if not self.autosave_path:
            return
        number = payload.get("game_no")
        if self._empty(payload):
            stored = self._read_saved()
            if stored is not None and stored.get("game_no") == number and not payload.get("test"):
                self._remove_locked(self.autosave_path)
            return
        self._make_room_locked(number)
        self._keep_teams(payload)
        try:
            atomic_write_json(self.autosave_path, payload)
        except OSError:             # the last autosave of it is there
            log.exception("the game could not be saved")
        self._keep_given_locked()

    def renumbered(self, old: object, new: object) -> None:
        """The game on the board goes on under another number (a restored link, backup.py): its save is still its own.
        Under the board lock."""
        if old is not None and self._stored_no == old:
            self._stored_no = new

    def saved_summary(self) -> dict | None:
        """What game.json holds, offered or not: the save of the game on the board. ``ended``: over, nothing to resume (#331)."""
        d = self._read_saved()
        return None if d is None else self.summary_of(d)

    def summary_of(self, d: dict) -> dict:
        preset = self.board.find_preset(d["preset"])
        s = d["settings"]
        shown = s["period_length"] - d["clock_elapsed"] if s["count_down"] else d["clock_elapsed"]
        # ``id``: names this save (its content), so "Verwerfen" can say which save the question showed (#233): any newer
        # autosave or another game's save has another id
        out = {"id": self.save_id(d), "saved_at": d.get("saved_at"), "preset": d["preset"],
               "preset_label": preset.label if preset else d["preset"],
               "period": d["period"], "periods": s["periods"], "phase": d["phase"], "clock": fmt_clock(shown),
               "home": d["home"]["score"], "guest": d["guest"]["score"], "ended": self._standing_of(d) == FINISHED}
        out.update({k: d[k] for k in ("home_name", "home_short", "guest_name", "guest_short") if k in d})   # newer saves
        if d.get("test"):
            out["test"] = d["test"]
        return out

    def _discard_locked(self) -> bool:
        """The stored game becomes the discarded copy. One with nothing in it never pushes a played game out of it (#442)."""
        d, kept = self._read_saved(), self._read_saved(self.discarded_path)
        if d is not None and kept is not None and self._empty(d) and not self._empty(kept):
            return self._remove_locked(self.autosave_path)
        return self._move_locked(self.autosave_path, self.discarded_path)

    def discard_saved(self, number: object = None) -> bool:
        """Move the autosave to game.discarded.json (a single file, an older one is overwritten): the way back is manual.
        Returns False when there was no autosave. A game on the board stays there and is saved again on its next change.
        ``number``: only the save of that game, never the one it has not pushed out yet (#442). A save of v1.9.7 has no number:
        it is that game's only when this engine loaded or wrote it as that."""
        if not self.autosave_path:
            return False
        with self._save_lock:
            stored = (self._read_saved() or {}).get("game_no")
            return (number is None or number in (stored, self._stored_no)) and self._discard_locked()

    def discard_offered_locked(self, o: Offer) -> bool:
        """"Verwerfen" of the offered game, under the save lock since ``offered()`` gave it."""
        return self._move_locked(self.replaced_path, self.discarded_path) if o.replaced else self._discard_locked()

    def discard_stored_of(self, belongs: Callable[[dict], bool], *, keep: object = None) -> bool:
        """The stored and the replaced game whose save ``belongs`` (a cup game reset on the panel, #549 AC7: a test run thrown
        away) go as "Verwerfen" sends them, to the discarded copy: "Spiel fortsetzen" offers neither any more. Never the save of the
        game numbered ``keep`` (the one on the board). Returns whether one went. Takes the save lock: never under the board lock."""
        if not self.autosave_path:
            return False
        gone = False
        with self._save_lock:
            for path in (self.replaced_path, self.autosave_path):
                d = self._read_saved(path)
                if d is None or not belongs(d) or (keep is not None and d.get("game_no") == keep):
                    continue
                gone = (self._discard_locked() if path == self.autosave_path else self._move_locked(path, self.discarded_path)) or gone
            self._keep_given_locked()
        return gone

    def saved_is_on_board(self) -> bool:
        """The game on the board is the stored one, unchanged since this engine wrote or loaded that save (#233:
        "Verwerfen" with ``live: true`` removes only the game the stored file holds, never a newer or unsaved one). Any
        change of the game since (a goal, "Neues Spiel", another game) bumps the board version; another save has
        another id. Call under the board lock (a file read, no save lock)."""
        if not self.game_kept() or self._save_mark is None:
            return False
        d = self._read_saved()
        return d is not None and self._save_mark == (self.board.version, self.save_id(d))

    def saved_is_another(self, game: dict) -> bool:
        """A game is stored and it is not ``game`` (export_state format). The break and the warm-up countdown count on by
        themselves, so their remaining time does not matter."""
        def same(d: dict) -> dict:
            pregame = d.get("pregame")
            return {**{k: d.get(k) for k in game if k != "intermission_remaining"},
                    "pregame": {**pregame, "remaining": None} if isinstance(pregame, dict) else None}
        d = self._read_saved()
        return d is not None and same(d) != same(game)

    def saved_after(self, game: dict, at: float) -> bool:
        """game.json holds another game than ``game``, or a later state of it, saved after the time ``at`` (#432: the marker
        of an update, written before it, never takes its place). The time of a save is whole seconds: one in the same second
        as ``at`` does not count."""
        d = self._read_saved()
        saved = d.get("saved_at") if d is not None else None
        return _finite(saved) and saved > at and self.saved_is_another(game)

    def game_on_board(self) -> bool:
        """A game is running or paused on the board, also a warm-up countdown that was started, by hand or by itself (#420)."""
        return not (self.board.is_pristine() and not self.board.pregame_touched())

    def game_kept(self) -> bool:
        """The game on the board belongs into game.json, in the place of the one stored there: the game began, or a countdown
        was started by hand. The time before a game from the Eisplan that runs by itself (#420) is no action of the operator:
        it blocks like a game (``game_on_board()``) but has a file of its own."""
        b = self.board
        with b.lock:
            return not (b.is_pristine() and not (b.pregame_active and b.pregame_cd.state() != "ready"))

    def game_blocks_update(self) -> bool:
        """A game is on the board that an update must not interrupt: ``game_on_board()`` but not a finished game (board
        phase "final", whatever the reason, unless a tie still awaits overtime or a shootout in a mode that states an overtime). After the final horn nothing is left to lose, and the resume after the
        update restores the finished game. Used only by the update gate; the autosave, the shutdown, the line test and
        the music sync keep using ``game_on_board()``."""
        if not self.game_on_board():
            return False
        b = self.board
        # a tie after the last period blocks only where the mode states an overtime; in a mode without one (youth,
        # training) an overtime or a shootout can still be started by hand, and the resume after the update keeps that
        return b.phase != "final" or tie_to_play(b)

    def discard_saved_if_stale(self) -> bool:
        """Discard what is stored and older than SAVED_MAX_AGE_S (the stored and the replaced game). Never while a game is on
        the board (a paused game with no change looks stale, but it is in use).
        The age counts from the last activity when a synchronised clock wrote it. The Pi has no battery clock and starts at a
        stale time, so the time in a save without ``saved_synced`` says nothing: that one's age counts from the first look at it
        with a synchronised clock (written into it here, so a restart does not start it again). Without a synchronised clock
        the monotonic clock counts (``_mono_age``): from the save in this boot, from the first look here after a power cut,
        with what the boots before counted (game.ages.json, written every AGE_STEP_S: a look never changes a save for it).
        Reading, comparing and moving happen under the save lock, so a fresher autosave cannot be discarded."""
        if not self.autosave_path or self.game_kept():
            return False
        synced = self.wallclock is not None and self.wallclock.synced()
        with self._save_lock:
            self._keep_given_locked()
            gone, ages, now = False, {}, round(self.monotonic(), 3)
            for path in (self.replaced_path, self.autosave_path):       # the older one first: the copy is the newer one
                d = self._read_saved(path)
                if d is None:
                    continue
                if self._stale(d):
                    if self._copy_has_more(d):       # the copy keeps the game with more played in it (#442)
                        gone = self._remove_locked(path) or gone
                    elif path == self.replaced_path:
                        gone = self._move_locked(path, self.discarded_path)
                    elif self._standing_of(d) != UNFINISHED and self._copy_is_unfinished():
                        gone = self._remove_locked(path) or gone
                    else:
                        gone = self._discard_locked() or gone
                    continue
                sid, base = self.save_id(d), self._age_base(d)
                rec = self._age_records().get(sid)
                if base is None:                # written or last looked at in another boot: counts on from here
                    ages[sid] = {"boot": self.boot_id, "mono": now, "s": rec["s"] if rec is not None else 0.0}
                elif now - base[0] >= AGE_STEP_S:   # what this boot counted survives a power cut
                    ages[sid] = {"boot": self.boot_id, "mono": now, "s": round(base[1] + now - base[0], 1)}
                else:
                    ages[sid] = rec if rec is not None else None
                if self._aged_from(d) is None and synced:
                    try:
                        atomic_write_json(path, {**d, "aged_from": int(self.wallclock.now().timestamp())})
                    except OSError:             # tried again on the next look
                        log.exception("%s could not be given an age", path.name)
            self._keep_ages_locked({k: v for k, v in ages.items() if v is not None})
            return gone

    def _keep_ages_locked(self, ages: dict[str, dict]) -> None:
        """The ages of the saves there are now (``_age_records``), to the card when they changed. Under the save lock."""
        if ages == self._age_records():
            return
        self._ages = ages
        try:
            if ages:
                atomic_write_json(self.ages_path, ages)
            elif self.ages_path.exists():
                self._remove_locked(self.ages_path)
        except OSError:
            log.exception("the age of the stored game could not be kept")

    def restore_saved(self) -> bool:
        """"Spiel fortsetzen": load the offered game. A game that is over is not resumed (#331): False."""
        with self._save_lock:
            with self.board.lock:
                o = self.offered()
                if o is None or not self.load_offered(o):
                    return False
            self.take_place_locked(o)
            return True

    def load_offered(self, o: Offer) -> bool:
        """The offered game goes on the board, under its own number. Under the save and the board lock: the files are as
        ``offered()`` read them, and no other game can begin meanwhile. ``take_place_locked`` comes next."""
        if not self.restore_state(o.game, persist=False):
            return False
        game = self.board.export_state()
        # a save without its game number (#433, 1.9.7): written again with the one it has now
        self._last_saved = game if game.get("game_no") == o.game.get("game_no") else None
        self._last_extra = {k: o.game[k] for k in AUTOSAVE_EXTRA_KEYS if k in o.game}
        self._stored_no = game.get("game_no")
        self._save_mark = (self.board.version, o.id)
        given = self._given_ids()
        if o.id in given:                       # on the board again: once it leaves it, it is asked about like any other
            self._given, self._given_dirty = given - {o.id}, True
        return True

    def take_place_locked(self, o: Offer) -> None:
        """The resumed game is the stored one again: its teams are back and its file is in place. Under the save lock, not under
        the board lock: no step of the engine waits for the card, and no autosave runs before it is done."""
        self._keep_given_locked()
        self.on_resumed(o.game)
        with self.board.lock:
            same = self._save_mark == (self.board.version, o.id)
            self.board.touch()                  # the teams go out to the panels
            if same:
                self._save_mark = (self.board.version, o.id)
        if not o.replaced:
            return
        d = self._read_saved()
        if d is not None:
            self._put_aside_locked(d)
        if not self._move_locked(self.replaced_path, self.autosave_path):
            self._last_saved = None             # the next autosave writes it there

    def _saved_sequence(self) -> tuple[dict, warmup.Plan] | None:
        """The stored game whose time before the game ran by itself (#420), and its plan."""
        d = self._read_saved(self.sequence_path) if self.autosave_path else None
        pg = (d or {}).get("pregame")
        p = warmup.from_dict(pg.get("auto")) if isinstance(pg, dict) and pg.get("active") is True else None
        return (d, p) if p is not None else None

    def await_sequence(self, choices: Callable[[], object]) -> bool:
        """After a restart without a synchronised clock: the stored warm-up, if there is one, waits for ``resume_sequence``.
        ``choices``: everything the operator can choose, as a value; called under the board lock. Once it is another value
        than now the wait is over and the file goes with the next save."""
        if self._saved_sequence() is None:
            return False
        with self.board.lock:
            self._sequence_waits = (choices, choices())
        return True

    def sequence_waits(self) -> bool:
        with self.board.lock:
            return not self._sequence_left()

    def resume_sequence(self) -> bool:
        """After a restart (server.py): the stored game from the Eisplan goes on where the time of day puts it, as if the
        service had never stopped. Only once the clock is synchronised, onto an untouched board, when the operator chose
        nothing since the start, and not when the game never began (warmup.expired). game.json stays as it is."""
        if self.wallclock is None or not self.wallclock.synced():
            return False
        with self.board.lock:
            b, waits = self.board, self._sequence_waits
            left = waits is not None and self._sequence_left()
            self._sequence_waits = None            # one try: what cannot go on now goes with the next save
            if (left or self.game_kept() or b.sequence_on or self.disco
                    or not (b.pregame_active and b.pregame_mode == "clock")):
                return False
            got = self._saved_sequence()
            if got is None or warmup.expired(got[1], self.wallclock.now().timestamp()):
                return False
            return self.restore_state(got[0], persist=False)

    def restore_state(self, d: dict, persist: bool = True) -> bool:
        """Load a game in the autosave format (export_state; the clock comes back stopped). ``persist``: write it to
        game.json at once, so the manual "Fortsetzen" offers the same game."""
        try:
            self.board.import_state(d)
        except (KeyError, TypeError, ValueError, AttributeError):
            log.exception("saved game could not be restored")
            return False
        if persist:
            self._last_saved = None
            if d.get("game_no") is None:         # an update from 1.9.7: the stored save without a number is this game
                self._stored_no = self.board.export_state().get("game_no")
            self.autosave(force=True)
        return True

    def set_notice(self, notice: dict | None, seconds: float = 0.0) -> None:
        self.notice = notice
        self._notice_until = time.monotonic() + seconds if notice is not None else 0.0
        self.board.touch()

    def set_shutdown(self, phase: str | None, action: str | None = None) -> None:
        self.shutdown_action = action      # first: a state read in between never shows a restart as a power-off
        self.shutdown = phase
        self.board.touch()

    # ---- main loop ----------------------------------------------------
    def step(self) -> None:
        b = self.board
        sending = self._sending()
        xd = self.lines.get("xd")
        warmup_horn = False
        with b.lock:   # one consistent snapshot: tick, events and every wanted telegram, all at one clock read
            now = self._step_now = time.monotonic()
            b.tick(now)
            events = b.drain_events()
            running, expired = b.clock.running, b.clock.expired(now)
            disco = self.disco
            god_src = self.god.source
            god_frame = self.god.frame_at(now)      # None outside god mode; pure, never waits
            if sending and god_frame is None:
                time_frame = self._blink_phase(self._time_frame(now), now)
                # the last minute begins before the next step: the paced chain is armed for that instant (#259)
                arm_in = self._lastmin_arm_in(now) if time_frame[1] == "running" else None
                no_game = self.no_game()
                dark = time_frame[1] in ("idle", "post") and self.idle_dark()
                # Eisdisco, multi-field and no game (owner decision 2026-12-08: score, period and penalties dark, with or
                # without the time of day) blank the score digits and the period
                score = (protocol.encode_score_blank() if self.disco or self.score_dark() or no_game
                         else protocol.encode_score(b.home.score, b.guest.score, b.period))
                pen_blank = self.postgame_board(now) or no_game
                pens = self._pen_frames(pen_blank) if xd is not None and xd.tx_enabled else None
                pen_live = pens is not None and self._pens_live(pen_blank)
        was_running, self._clock_running = self._clock_running, running
        if self._loop is None:
            self.autosave()   # direct callers; run() saves in an executor
        for ev in events:
            if ev.get("reason") == "intermission_warning" and (
                    self.board_mute or self.test_mode_on or self.line_test_on or disco or god_frame is not None):
                continue       # "Tafel nicht ansteuern", test mode, line test, Eisdisco, Gott-Modus: no warning, not even on the devices
            self._publish(ev)  # the web UI plays it too (operator setting)
            if ev.get("type") == "horn" and sending:
                reason = ev.get("reason")
                if (disco or god_frame is not None) and reason != "manual":
                    continue                                   # Eisdisco, Gott-Modus: no automatic horn reaches the board
                if reason == "manual":
                    with self._rhythm_lock:                    # a rhythm cannot start between the check and the chain
                        if self.rhythm.active:
                            continue                           # a rhythm sounds: its cap covers all the sound
                        self._horn(ev.get("pattern", "short"))  # "f" stream, as the T7 key
                elif reason == "period_end":
                    if ev.get("pattern") == "end":
                        self._end_blasts = True                # three blasts: an "f" stream behind the period-end sequence (#424)
                    else:
                        self._end_horn = True                  # one blast: "e" goes first in the period-end sequence
                elif ev.get("pattern") == "end" and reason in ("period_end_manual", "overtime_goal", "shootout_end"):
                    self._horn("end")                          # three blasts (#424): the board's "e" is one
                elif reason == "intermission_warning":
                    with self._rhythm_lock:                    # like the pregame horn: one horn at a time, never over a rhythm or a held horn
                        if self.rhythm.active or self.horn_leases.wanted() or self._hold_busy or self._horn_busy:
                            continue
                        self._horn("warn")                     # "f" stream, 3 s (HORN_PATTERNS)
                elif reason == "warmup_end":
                    warmup_horn = True                         # after the time of day: 2 s on the line would hold it back
                elif reason == "pregame_end":
                    with self._rhythm_lock:                    # one horn at a time: a rhythm or a held horn already sounds
                        if (self.rhythm.active or self.horn_leases.wanted() or self._hold_busy
                                or self._horn_busy):   # a manual blast sounds or is queued
                            continue
                        self._submit("xp", [protocol.AUTO_HORN],
                                     on_fail=lambda _e: log.error("pregame horn did not go out and is not repeated"))
                else:
                    self._submit("xp", [protocol.AUTO_HORN],       # "e": automatic horn, timed by the board
                                 on_fail=lambda _e: log.error("automatic horn did not go out and is not repeated"))
        self._rhythm_step(now)                         # checks god mode and the TX gate itself, under the board lock
        self._hold_step()                              # also in Eisdisco and during effects, as the manual horn
        if self._warmup_job is not None and (running or not b.pregame_active):
            # the running clock, or the starting time of "Spiel beginnen", would wait up to 2 s behind it on the line
            self._tx["xp"].cut(self._warmup_job)
            self._warmup_job = None
        if warmup_horn and self.effects.current:
            self._warmup_horn()                        # (an effect has the board: no time of day to wait for)
        if not sending or self.effects.current or god_frame is not None or dark:
            self._lastmin_stop()                       # only _time_step drives the last-minute chain
        if not sending:
            return
        if self.effects.current:
            self._last.pop("score", None)  # force a score and penalty refresh once the effect ends
            self._last.pop("pen", None)
            self._god_last.clear()         # ... and the whole god frame
            return
        if god_frame is not None:
            self._god_step(god_frame, xd is not None and xd.tx_enabled, god_src)
            return
        if self._refresh and time.monotonic() >= self._retry_at:
            self._refresh, self._time_kind = False, None
            self._held_frame = None
            self._last.clear()
        if dark:                                    # "Tafel leeren" while idle: no minute update, resend all when it ends
            self._last.pop("time", None)
            self._last.pop("score", None)
            self._time_kind = self._held_frame = None
            if self._effect_dirty:                  # the effect's last picture is still on the board: dark again
                self._effect_dirty = False
                self._submit("xp", protocol.encode_clear(), 0.012)
                if xd is not None and xd.tx_enabled:
                    self._submit("xd", list(self._pen_frames(blank=True)), 0.014)
            return
        self._effect_dirty = False
        if disco:                                   # Eisdisco: no period-end sequence (the time of day stays)
            self._end_horn = self._end_blasts = False
        self._time_step(*time_frame, period_end=was_running and expired and not running and not disco, arm_in=arm_in)
        if warmup_horn:
            self._warmup_horn()
        if pens is not None and (pens != self._last.get("pen")
                                 or (pen_live and now - self._pen_sent_at >= PEN_REPEAT_S - 1e-6)):
            self._last["pen"], self._pen_sent_at = pens, now
            self._submit("xd", list(pens), 0.014)   # h 14 ms after g, as captured
        if score != self._last.get("score"):        # the XP 280 sends the score only on change
            self._last["score"] = score
            self._submit("xp", [score])

    def _warmup_horn(self) -> None:
        """The horn at the end of the automatic warm-up (#420): an "f" stream of 2 s (HORN_PATTERNS). One horn at a time, never
        over a rhythm or a held horn, as the other automatic horns before a game and in a break."""
        with self._rhythm_lock:
            if not (self.rhythm.active or self.horn_leases.wanted() or self._hold_busy or self._horn_busy):
                self._horn("warmup")
                self._warmup_job = self._horn_job

    def _autosave_due(self, now: float) -> bool:
        if not self.autosave_path or now - self._last_autosave < self.autosave_interval_s:
            return False
        b = self.board
        moving = b.clock.running or b.intermission.active or b.pregame_cd.running
        return b.version != self._saved_version or (moving and now - self._last_autosave >= self.AUTOSAVE_RUNNING_S)

    async def run(self) -> None:
        self._loop = loop = asyncio.get_running_loop()
        last_pub = 0.0
        while True:
            try:
                self.step()
                now = time.monotonic()
                if self._autosave_due(now) and (self._saving is None or self._saving.done()):
                    self._saving = loop.run_in_executor(None, self.autosave)   # fsync off the event loop
                if self.board.version != self._last_version or now - last_pub >= 0.2:
                    self._last_version = self.board.version
                    last_pub = now
                    self._publish_state()
            except Exception:  # the board must keep running; log at most every 5 s
                if time.monotonic() - self._error_logged_at >= 5:
                    self._error_logged_at = time.monotonic()
                    log.exception("engine step failed")
            await asyncio.sleep(0.05)

    def _publish_state(self) -> None:
        """Publish the state at the step's instant (the panel shows the clock with the penalty times of that tick); the
        board's win Torjubel looks at the same snapshot right after (issue #354)."""
        self._publish_now = self._step_now
        try:
            st = self.state()
        finally:
            self._publish_now = None
        self._publish({"type": "state", "state": st})
        self._win_board(st)

    def _win_board(self, st: dict) -> None:
        """Issue #354: a home win shows the board's Torjubel (effects ``celebrate``) for WIN_BOARD_S, beside the light's
        (#349); when it ends, the next step sends score and penalties again (``_effect_ended``) and the clock goes on
        as before. The trigger is #349's own: ``game_end`` of the EventDetector (sound/events.py) on the snapshots the
        engine publishes, the ones sound and light get, so it comes once per game and never after an undo, a restore,
        an import or a restart. Only on a board the engine drives anyway: not while it is muted, in a test, the line
        test, Eisdisco, multi-field mode or Gott-Modus, and never over an effect from the lab. A win Torjubel still
        running when the game is no longer over (an undo, a new game) or the clock runs ends at once (its own flag:
        no wait on the event loop, a lab effect is never cut)."""
        events = self._game_end.feed(st)
        stop = self._win_stop
        if stop is not None and (stop.is_set() or self.effects.current != WIN_BOARD_EFFECT):
            stop = self._win_stop = None        # ended by itself, or stopped or replaced from elsewhere
        if stop is not None and (not game_over(st) or (st.get("clock") or {}).get("running")):
            stop.set()
            self._win_stop = None
        if "game_end" not in events or outcome(st) != "win":
            return
        if (not self._sending() or self.disco or self.god.active or self.score_dark()
                or self.effects.current is not None):
            log.info("board: no Torjubel for the home win (the board is not the engine's to take now)")
            return
        self._win_stop = self.effects.play(WIN_BOARD_EFFECT, loops=1, max_duration_s=WIN_BOARD_S)

    def state(self) -> dict:
        b = self.board
        with b.lock:
            if self._publish_now is None:
                # HTTP, WebSocket connect, action responses: the last tick's instant, where clock and penalties agree
                # (at most one step old). A request thread never ticks the board.
                running, at = b.clock.running, b.tick_at
                now = at if (running and at is not None) else time.monotonic()
            else:   # the state run() publishes: the step's instant
                now = self._publish_now
            s = b.snapshot(now)
        s["effect"] = self.effects.current
        hhmm = self.idle_hhmm()
        s["idle_clock"] = {"active": hhmm is not None, "time": f"{hhmm[0]:02d}:{hhmm[1]:02d}" if hhmm else None,
                           "synced": self.wallclock.synced() if self.wallclock else False,
                           "dark": self.idle_dark()}
        with b.lock:
            pre = self.prestart_hhmm()
            if s["pregame"]["auto"] is not None:       # #420: the clock digits of the board, for the panel's line
                digits = self._time_frame(now)[0][1:5].decode("ascii").replace("?", "0")
                s["pregame"]["auto"]["board"] = f"{digits[:2]}:{digits[2:]}"
        ps = s.get("prestart") or {}
        fo = ps.get("faceoff_at")
        # the panel offers the switch on the game view from a minute before the Eisplan faceoff (always in Uhr stellen)
        s["prestart"] = {**ps, "shown": f"{pre[0]:02d}:{pre[1]:02d}" if pre else None,
                         "switch": bool(ps.get("active")) and fo is not None and time.time() * 1000 >= fo - PRESTART_SWITCH_MS}
        s["multi_field"] = {"on": bool(self.board.game_events_locked()), "count": int(self.multi_field_count())}
        s["disco"] = {"active": self.disco, "kind": self.disco_kind if self.disco else None}
        # a game is running or paused on the board: the update refuses then (issue #76; read by "stadionuhr update"
        # and the root-owned deploy/update.sh from GET /api/state)
        s["game_on_board"] = self.game_on_board()
        # the update gate: like game_on_board, but a finished game (phase "final") does not block (read by the same
        # readers; a reader that finds this field missing fails closed)
        s["update_blocked"] = self.game_blocks_update()
        s["god"] = {**self.god.state(), "rhythm": self.rhythm.state(self._publish_now if self._publish_now is not None
                                                                     else time.monotonic())}
        s["horn_hold"] = {"on": self._hold_on}
        s["test_mode"] = {"active": bool(self.test_mode_on)}   # every screen shows the test mode banner (issue #223)
        s["shutdown"] = self.shutdown
        s["shutdown_action"] = self.shutdown_action
        s["resume"] = self.notice if self.notice is not None and time.monotonic() < self._notice_until else None
        with b.lock:
            mono = time.monotonic()
            board_on = self.postgame_board(mono)
            post_hhmm = self.postgame_hhmm(mono)
            left = (max(0.0, self.postgame_delay_s - (mono - b.final_at))
                    if b.phase == "final" and not board_on and not self.disco and not b.decision_pending else 0.0)
        s["postgame"] = {**s["postgame"], "board": board_on, "delay_s": self.postgame_delay_s,
                         "clock_in": math.ceil(left),
                         "time": f"{post_hhmm[0]:02d}:{post_hhmm[1]:02d}" if post_hhmm else None}
        s["link"] = {"tx_enabled": self.transport.tx_enabled, "auto_send": self.auto_send, "board_mute": self.board_mute, "line_test": self.line_test_on,
                     "test_mode": bool(self.test_mode_on),
                     "transport": type(self.transport).__name__, "lines": sorted(self.lines)}
        return s
