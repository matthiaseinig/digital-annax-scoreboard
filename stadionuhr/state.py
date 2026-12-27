"""Scoreboard state: game clock, periods, intermission, scores, penalties, timeouts, horns.

Mirrors the physical board: center game clock, HEIM/GAST scores with the small period digit between them,
and per team a "10 Min" indicator plus two penalty rows.

Rules follow hockey-online:

* Penalties run on game time only. At most two count per team at once, further ones wait in a queue.
* A power-play goal ends the shortest running minor of the team that conceded.
* A misconduct (10 min) runs on game time and lights the "10 Min" indicator; it never shows in the penalty rows of the
  board (#249). Its lamp blinks in its last 10 s; a lamp whose 10 expired stays dark 10 s before a third 10 takes it.
* Every penalty time is locked to the game clock (a penalty expires at a game-clock instant): its sub-second phase is
  the clock's, so it shows the next second in the same tick as the clock. Whole seconds as entered, the fraction
  follows the clock (Scoreboard._align).
* Shift horn: one blast on every full minute of the period, three blasts at every period end. It follows the game
  clock; a manual clock set never sounds it, and neither does a catch-up after a loop stall of more than 5 s.
* Auto horns at period end, intermission end and timeout end.
* Pregame (docs/SPEC.md 4.11): a fresh game (new game, preset, reset) is in pregame until the first start of the game
  clock or "Spiel beginnen". The board then shows the time of day or a warm-up countdown that never touches game time
  and sounds the automatic horn once at 0:00. A game from the Eisplan with a planned start runs this time by itself
  (#420, warmup.py): what shows follows from the planned start and the time of day. Postgame = phase "final" (the engine shows the time of day after a delay).
"""

from __future__ import annotations

import dataclasses
import logging
import math
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, NamedTuple

from . import warmup
from .presets import DEFAULT_PRESET, PRESETS, Preset
from .protocol import LAST_MINUTE_S, last_minute_hundredths

log = logging.getLogger(__name__)


class Refused(ValueError):
    """A refusal with a ``code`` the panel translates (the routes answer 409 with {"code", "message"})."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

MULTI_FIELD_TEXT = "Bei mehreren Feldern am Spielbericht erfassen"
EPS = 1e-9            # tolerance of every "whole second shown" (clock and penalties alike, so they change together)
MANUAL_JUMP_S = 5.0   # a longer step between two ticks is a loop stall: penalties catch up, no shift horn
WARNING_DEFAULT_S = 180    # intermission warning horn: seconds before the end when the mode names none (#253)
WARNING_LATE_S = 10.0      # a warning more than this late (a loop stall) is dropped
MINOR_S = 120
LAMP_GAP_S = 10.0     # a "10 Min" lamp whose misconduct expired stays dark this long (game time) before another 10 takes it
BLINK_S = 10.0        # a misconduct's lamp blinks in its last seconds: lit in the first half of each shown second (#249)
DEFAULT_OVERTIME_MINUTES = 5
MAX_SHOOTOUT_ATTEMPTS = 20
DEFAULT_PREGAME_MINUTES = 20   # warm-up countdown (pregame), 0:01 to 60:00
MAX_PREGAME_S = 3600
HORNED_KEPT = 8                # so many horns of the automatic warm-up are remembered (#420)
PREGAME_MODES = ("clock", "countdown")
# Why the game is in phase "final". Only "period_end" (clock expiry, or a manual end of the last period or of an
# overtime) can be undone with undo_period_end(); "sudden_death" reopens only when exactly that goal is taken back.
FINAL_REASONS = ("period_end", "sudden_death", "end_game", "shootout", "aborted")


@dataclass
class Penalty:
    number: int | None = None   # player number
    remaining: float = 0.0      # seconds of penalty time left
    length: float = 0.0         # initial length in seconds
    hold: bool = False          # never released by a goal (coincidental penalties, shared bench time)
    follow: float = 0.0         # second penalty in the same row (2+2), starts when this one ends
    name: str = ""              # optional player name, state and UI only, never sent to the board
    chain: int | None = None    # the call (#203): every 10 with this chain waits for every time penalty with it
    ten: bool = False           # a 10-min misconduct without a board lamp, in the reserve list (#203); never in a slot
    started: bool = False       # (ten only) it has counted down: a minor of its call that comes back no longer pauses it
    t0: float | None = None     # (ten only) the game time it began to count: the lamps show the 10s that began first
    t0_period: int | None = None  # (ten only) the period of ``t0``: 10s rank by (start period, start time)
    at: int | None = None       # the game second it was entered at: the penalties of one player entered in the same
                                # second of the same period are one call (hockey-online ``sameCall``), linked by one chain
    period: int | None = None   # the period it was entered in (the call key with ``at``: a penalty carried from period 1
                                # at 19:59 and one entered at 19:59 of period 2 are two calls)
    # Public, stable id (#71): the same penalty keeps it through a clock set (checkpoint restore and replay copy the
    # object, the pid stays), a queue move and a 2+2 second minor; None only on a free row. The 10-min rows have the same
    # in mis_meta[i]["mid"]. Consumers that follow a penalty (the relay journal) use it instead of object identity.
    # Never exported: an autosave restore gives new ids.
    pid: tuple | None = field(default=None, compare=False)
    stop: int | None = None     # the stoppage it was entered in (GameClock.starts then, #387); with ``period`` the key of a pair
    auto: bool = False          # marked ``hold`` by itself as half of an equal pair (#387): un-holding one clears both

    @property
    def active(self) -> bool:
        return self.remaining > 0

    @property
    def counting(self) -> bool:
        """It reduces the team on ice: running and not held. A coincidental pair never does (#387, #422)."""
        return self.remaining > 0 and not self.hold

    def clear(self) -> None:
        self.number, self.remaining, self.length, self.hold, self.follow = None, 0.0, 0.0, False, 0.0
        self.name, self.chain, self.pid, self.ten, self.started = "", None, None, False, False
        self.t0 = self.t0_period = self.at = self.period = self.stop = None
        self.auto = False

    def end(self) -> None:
        """End the running penalty. A follow-up penalty in the same row (2+2) takes over, as on the ANNAX XD."""
        if self.follow > 0:
            self.remaining = self.length = self.follow
            self.follow = 0.0
        else:
            self.clear()


# Team colour: "#rrggbb", drives the team header on the panel and the board view. Default per side = the old look.
DEFAULT_TEAM_COLORS = {"home": "#1d5bd6", "guest": "#eef4f9"}
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def valid_color(value: object) -> str:
    """The lower-case "#rrggbb" of ``value``; ValueError for anything else."""
    if not isinstance(value, str) or not _HEX_COLOR.match(value):
        raise ValueError("colour must be #rrggbb")
    return value.lower()


@dataclass
class Team:
    score: int = 0
    misconducts: list[float] = field(default_factory=lambda: [0.0, 0.0])  # two 10-min rows (XD T16/T17, T12/T13)
    ten_min_manual: bool = False          # indicator forced on by the operator
    timeouts_used: int = 0
    penalties: list[Penalty] = field(default_factory=lambda: [Penalty(), Penalty()])
    queue: list[Penalty] = field(default_factory=list)
    # per 10-min row (a board lamp): who it is for, its length and "started" = it has counted down. A 10 counts at once
    # (hockey-online, #203) unless its call (the same "chain": one player, one game second, or one 2+10 action) has time
    # penalties still to serve, or a 10 that serves before it (``_ten_waits``), derived each time. Minors of the same
    # player from other calls do not pause it. More than two 10s count too: the ones without a lamp are in ``queue``
    # (``Penalty.ten``) and take a lamp when one frees (``arrange``).
    mis_meta: list[dict] = field(default_factory=lambda: [Team.blank_meta(), Team.blank_meta()])
    color: str = DEFAULT_TEAM_COLORS["home"]
    # per lamp: game seconds it stays dark after its 10 expired (#249). No 10 takes a lamp in its gap (``arrange``), so a
    # third 10 moves up to it only after the gap; an operator's clear or the lamp switch off ends it.
    lamp_gap: list[float] = field(default_factory=lambda: [0.0, 0.0])

    @staticmethod
    def blank_meta() -> dict:
        return {"number": None, "name": "", "length": 0.0, "started": False, "chain": None, "mid": None, "t0": None, "t0_period": None,
                "at": None, "period": None}

    @property
    def misconduct_remaining(self) -> float:
        return max(self.misconducts)

    @misconduct_remaining.setter
    def misconduct_remaining(self, seconds: float) -> None:
        """0 clears both 10-min rows, a positive value goes into the first free row (or the shorter one)."""
        if seconds <= 0:
            self.clear_lamps()
            self.arrange()          # a 10 of the reserve list takes a lamp that is free
            return
        self.put_misconduct(seconds)

    def clear_lamps(self) -> None:
        """Both 10-min rows and their gaps cleared, the 10s of the reserve list not yet placed: the caller gives a 10
        that begins now its start time before it places them (``Scoreboard._seat_tens``). Placed first, such a 10 would
        rank before every running one and, as a holder (#249), keep that lamp."""
        self.misconducts = [0.0, 0.0]
        self.mis_meta = [Team.blank_meta(), Team.blank_meta()]
        self.lamp_gap = [0.0, 0.0]

    def put_misconduct(self, seconds: float, number: int | None = None, name: str = "", chain: int | None = None) -> int:
        """Start a 10-min row (first free, else the shorter one). With the ``chain`` of a call it waits while that call
        has time to serve (``_ten_waits``); a number alone links nothing (the call is made in ``_join_call``)."""
        i = min(range(2), key=lambda k: round(self.misconducts[k] * 1000))   # (ms: no tie decided by float noise)
        self.misconducts[i] = float(seconds)
        self.mis_meta[i] = {**Team.blank_meta(), "number": number, "name": name, "length": float(seconds), "chain": chain}
        return i

    def clear_misconduct(self, i: int) -> None:
        self.misconducts[i] = 0.0
        self.mis_meta[i] = Team.blank_meta()

    def mis_blocked(self, i: int) -> bool:
        m = self.mis_meta[i]
        return self._ten_waits(bool(m["started"]), m.get("chain"), float(m["length"] or 0.0), m.get("mid"))

    def chain_open(self, chain: int | None) -> bool:
        """A time penalty of the call ``chain`` is still running or waiting."""
        return chain is not None and any(p.active and not p.ten and p.chain == chain for p in [*self.penalties, *self.queue])

    def ten_blocked(self, p: Penalty) -> bool:
        """A 10 in the reserve list that waits for its call (its time penalties, or a 10 of it that serves first)."""
        return self._ten_waits(p.started, p.chain, p.length, p.pid)

    @staticmethod
    def _serve_key(started: bool, length: float, pid: tuple | None) -> tuple:
        """The serving order of the 10s of one call (hockey-online ``servesBefore``): the one that has begun, then the
        shorter, then the order of entry (the id). Two without an id are not ordered (neither waits for the other)."""
        return (not started, round(length * 1000), pid if pid is not None else (math.inf,))

    def _ten_waits(self, started: bool, chain: int | None, length: float, pid: tuple | None) -> bool:
        """A 10 of the call ``chain`` that has not begun waits while a time penalty of the call runs or waits, and while
        a 10 of the call that serves before it has time left (#203, hockey-online ``disciplinaryStart``)."""
        if started or chain is None:
            return False
        if self.chain_open(chain):
            return True
        mine = self._serve_key(False, length, pid)
        others = [(bool(m["started"]), float(m["length"] or 0.0), m.get("mid")) for i, m in enumerate(self.mis_meta)
                  if self.misconducts[i] > 0 and m.get("chain") == chain]
        others += [(q.started, q.length, q.pid) for q in self.queue if q.ten and q.active and q.chain == chain]
        return any(self._serve_key(*o) < mine for o in others if o[2] is None or o[2] != pid)

    @staticmethod
    def _same(number: int | None, chain: int | None, other_number: int | None, other_chain: int | None) -> bool:
        return (number is not None and number == other_number) or (chain is not None and chain == other_chain)

    def own_row(self, number: int | None, chain: int | None) -> int | None:
        """The slot of the running minor of this player (number or 2+10 chain), else None."""
        return next((i for i, p in enumerate(self.penalties) if p.active and self._same(number, chain, p.number, p.chain)), None)

    def _lamp_ten(self, i: int) -> Penalty:
        """The 10 on lamp ``i`` as a reserve-list record (a copy)."""
        m = self.mis_meta[i]
        return Penalty(m["number"], self.misconducts[i], m["length"], name=m["name"], chain=m.get("chain"), pid=m.get("mid"),
                       ten=True, started=bool(m["started"]), t0=m.get("t0"), t0_period=m.get("t0_period"), at=m.get("at"),
                       period=m.get("period"))

    def arrange(self) -> None:
        """Place every 10 of the team, on a lamp or in the reserve list (#203, #249). Running 10s are ranked by the game
        time they began (the period and ``t0`` in it, then the period and game second of entry, then the order of entry:
        a 10 that began in period 1 ranks ahead of one that began in period 2), waiting ones by entry. A running 10 on a
        lamp is its holder. The holders are sticky (#249): only rule a moves one. So the result depends on the lamps as
        they stand, and a replay of the actions from the checkpoint (which keeps the lamps) gives the same lamps.
        a) Rule a: a running 10 of a player with a minor on row r takes lamp r (one per row, the first of that player's).
        b) Every other holder keeps its lamp: a lamp never moves to another 10, or to the other lamp, while its 10 runs
           (so a third 10 takes exactly the lamp that freed). A holder displaced by rule a takes the other lamp only
           if that one is free (not in its gap and held by no running 10), else it counts in the reserve list.
        c) A running 10 without a lamp takes a free lamp by rank: one whose row has no minor first (#203), then one whose
           row a waiting 10 of that row's player does not need, then the lowest.
        d) Rule a for a 2+10 (a waiting 10 of the player whose minor is on row r): it takes lamp r when that lamp is
           free; when a running 10 that is not beside row r holds it, that holder moves to the other lamp, but only if
           the other lamp is still free after c) (#203 owner scenario). A waiting 10 never pushes a running one into the
           reserve list and never takes a lamp a running 10 of the reserve list needs.
        e) A lamp still free goes to the other waiting 10s by rank (a row without a minor first, then the lowest); it
           stays dark until its 10 begins.
        A lamp in its dark gap after an expiry (``lamp_gap``, #249) is given to no 10; the first running 10 of the
        reserve list takes it when the gap ends. When both lamps expire together, both are dark for the gap, so a single
        new 10 entered then waits up to ``LAMP_GAP_S`` for a lamp (decided on PR #265: the gap rule stays as is). A 10
        typed onto a lamp by hand ends that lamp's gap (``Scoreboard.edit_misconduct``) and holds the lamp from then on.
        What has no lamp counts in the reserve list: running ones in the order they began, the waiting ones behind
        them. The times are not touched."""
        recs: list[tuple[Penalty, int | None]] = [(self._lamp_ten(i), i) for i in range(2) if self.misconducts[i] > 0]
        recs += [(q, None) for q in self.queue if q.ten and q.active]

        def rank(rc: tuple[Penalty, int | None]) -> tuple:
            p = rc[0]
            blocked = self.ten_blocked(p)
            began = (0, 0.0) if blocked or p.t0 is None else (-1 if p.t0_period is None else p.t0_period, p.t0)
            entered = (-1 if p.period is None else p.period, -1 if p.at is None else p.at)
            return (blocked, began, entered, p.pid or (0, 0))

        recs.sort(key=rank)
        running = [k for k, rc in enumerate(recs) if not self.ten_blocked(rc[0])]
        waiting = [k for k, rc in enumerate(recs) if self.ten_blocked(rc[0])]
        held = {k: recs[k][1] for k in running if recs[k][1] is not None}    # the holders: running 10 -> its lamp
        lamps: list[int | None] = [None, None]          # per lamp: the index into ``recs``
        dark = [self.lamp_gap[i] > 0 for i in range(2)]  # in its gap after an expiry: no 10 takes it (#249)

        def beside(k: int, r: int) -> bool:
            s, p = self.penalties[r], recs[k][0]
            return s.active and self._same(p.number, p.chain, s.number, s.chain)

        def free(i: int) -> bool:
            return lamps[i] is None and not dark[i]

        def seat(ks: list[int], pick) -> None:
            for k in ks:
                open_ = [i for i in range(2) if free(i)]
                if k not in lamps and open_:
                    lamps[min(open_, key=pick)] = k

        for r in range(2):                                                    # a)
            if not dark[r]:
                lamps[r] = next((k for k in running if k not in lamps and beside(k, r)), None)
        for k in running:                                                     # b) every other holder keeps its lamp
            if k in held and k not in lamps and free(held[k]):
                lamps[held[k]] = k
        for k in running:                                                     # b) a holder displaced by rule a
            if k in held and k not in lamps and free(1 - held[k]):
                lamps[1 - held[k]] = k
        first = {k: next((r for r in range(2) if beside(k, r)), None) for k in waiting}
        claimed = [any(first[k] == r for k in waiting) for r in range(2)]     # (the first row of a waiting 10's player)
        seat(running, lambda i: (self.penalties[i].active, claimed[i], i))    # c)
        for r in range(2):                                                    # d) a 2+10 beside its own row
            w = next((k for k in waiting if k not in lamps and beside(k, r)), None)
            if w is None or dark[r]:
                continue
            if lamps[r] is None:
                lamps[r] = w
            elif not beside(lamps[r], r) and free(1 - r):                     # (its holder moves to the free lamp)
                lamps[1 - r], lamps[r] = lamps[r], w
        seat(waiting, lambda i: (self.penalties[i].active, i))               # e)
        for i in range(2):
            k = lamps[i]
            if k is None:
                if self.misconducts[i] > 0:
                    self.clear_misconduct(i)
            elif recs[k][1] != i:
                p = recs[k][0]
                self.misconducts[i] = float(p.remaining)
                self.mis_meta[i] = {**Team.blank_meta(), "number": p.number, "name": p.name, "length": float(p.length),
                                    "chain": p.chain, "mid": p.pid, "started": p.started, "t0": p.t0,
                                    "t0_period": p.t0_period, "at": p.at,
                                    "period": p.period}
        # the reserve list: the 10s first (running ones in the order they began), then the minors in their order
        self.queue = [rc[0] for k, rc in enumerate(recs) if k not in lamps] + [q for q in self.queue if not q.ten]

    def mis_waiting(self, i: int) -> bool:
        return self.misconducts[i] > 0 and self.mis_blocked(i)

    def lamp(self, i: int) -> bool:
        """The "10 Min" lamp of row i: a running (not waiting) misconduct."""
        return self.misconducts[i] > 0 and not self.mis_waiting(i)

    def lamp_blinks(self, i: int) -> bool:
        """Lamp ``i`` is in its blink time: the last ``BLINK_S`` seconds of its running misconduct (#249)."""
        return self.lamp(i) and self.misconducts[i] <= BLINK_S + EPS

    def lamp_lit(self, i: int, running: bool) -> bool:
        """Lamp ``i`` as the board shows it now (#249). In the blink time and while the game clock ``running``: lit in the
        first half of every second the misconduct shows, dark in the second half. Its time has the clock's sub-second
        phase, so the lamp lights in the same step as the clock's next second (one XD telegram with the row changes)
        and goes dark half a second later (one more): two XD sends per second in the blink time. A stopped clock stops
        the misconduct, so the lamp then stays lit (a dark lamp would read as an expired one)."""
        if not self.lamp(i):
            return False
        r = self.misconducts[i]
        if not running or not self.lamp_blinks(i):
            return True
        return math.ceil(r - EPS) - r < 0.5

    @property
    def ten_min(self) -> bool:
        return self.ten_min_manual or self.lamp(0) or self.lamp(1)

    def active_penalties(self) -> int:
        return sum(p.active for p in self.penalties)

    def strength_penalties(self) -> int:
        """Penalties that reduce the team on ice. Held penalties (a coincidental pair included) do not count."""
        return sum(p.counting for p in self.penalties)


class GameClock:
    """Game clock with tenth-of-a-second resolution. Elapsed time counts up, display may count down."""

    def __init__(self, period_length: float = 20 * 60, count_down: bool = False):
        self.period_length = period_length
        self.count_down = count_down
        self._elapsed = 0.0
        self._started_at: float | None = None
        self.starts = 0         # how often the clock started running: the stoppage a penalty is entered in (#387)

    @property
    def running(self) -> bool:
        return self._started_at is not None

    def elapsed(self, now: float | None = None) -> float:
        now = time.monotonic() if now is None else now
        # never below the stopped value: a ``now`` read just before a start must not run the clock backwards
        e = self._elapsed + (max(0.0, now - self._started_at) if self._started_at is not None else 0.0)
        return min(e, self.period_length)

    def display_seconds(self, now: float | None = None) -> float:
        e = self.elapsed(now)
        return self.period_length - e if self.count_down else e

    def shown(self, secs: float | None = None) -> int:
        """Whole seconds on the board: counting up rounds down, counting down rounds up (60:00 at the start,
        0:01 in the last second), like the intermission and timeout countdowns. Same tolerance as the penalty times."""
        secs = self.display_seconds() if secs is None else secs
        return math.ceil(secs - EPS) if self.count_down else int(secs + EPS)

    def start(self, now: float | None = None) -> None:
        if not self.running and self.elapsed(now) < self.period_length:
            self._started_at = time.monotonic() if now is None else now
            self.starts += 1        # every faceoff ends a stoppage (#387)

    def stop(self, now: float | None = None) -> None:
        if self.running:
            self._elapsed = self.elapsed(now)
            self._started_at = None

    def set_elapsed(self, seconds: float, now: float | None = None) -> None:
        self._elapsed = max(0.0, min(float(seconds), self.period_length))
        if self.running:
            self._started_at = time.monotonic() if now is None else now

    def set_display(self, seconds: float, now: float | None = None) -> None:
        """Set the value shown on the board. The time left is never below the one asked for by float noise (1200 - 1165.73
        is 34.26999999999998): the last minute rounds down to the hundredth and would show 34.26 for 34.27 (#342)."""
        seconds = max(0.0, min(float(seconds), self.period_length))
        left = seconds if self.count_down else round(self.period_length - seconds, 9)
        elapsed = self.period_length - seconds if self.count_down else seconds
        if self.period_length - elapsed < left:
            elapsed -= math.ulp(self.period_length)     # the smallest step that outweighs the noise
        self.set_elapsed(elapsed, now)

    def expired(self, now: float | None = None) -> bool:
        return self.elapsed(now) >= self.period_length


class Countdown:
    """Wall-clock countdown (intermission, timeout)."""

    def __init__(self) -> None:
        self.ends_at: float | None = None
        self.length = 0.0
        self.warned = False            # the intermission's warning horn sounded (or was skipped) in this countdown

    def start(self, seconds: float, now: float | None = None) -> None:
        self.length = seconds
        self.warned = False
        self.ends_at = (time.monotonic() if now is None else now) + seconds

    def cancel(self) -> None:
        self.ends_at = None

    @property
    def active(self) -> bool:
        return self.ends_at is not None

    def remaining(self, now: float | None = None) -> float:
        if self.ends_at is None:
            return 0.0
        # never above its length: a ``now`` read just before the start must not show one second more
        return min(self.length, max(0.0, self.ends_at - (time.monotonic() if now is None else now)))


class PregameCountdown:
    """The warm-up countdown of the pregame: wall-clock time like the intermission, but with pause. It never touches the
    game clock. States: ready (full length, not started), running, paused, done (reached 0:00; only reset leaves it)."""

    def __init__(self, length: float = DEFAULT_PREGAME_MINUTES * 60) -> None:
        self.length = float(length)
        self._left = self.length          # remaining while not running
        self._ends_at: float | None = None   # monotonic end while running
        self._started = False             # started since the last reset (paused, not ready, when it stands)
        self.done = False

    @property
    def running(self) -> bool:
        return self._ends_at is not None

    def remaining(self, now: float | None = None) -> float:
        if self._ends_at is None:
            return self._left
        now = time.monotonic() if now is None else now
        return min(self._left, max(0.0, self._ends_at - now))

    def state(self, now: float | None = None) -> str:
        if self.done:
            return "done"
        if self.running:
            return "running"
        return "paused" if self._started else "ready"

    def start(self, now: float | None = None) -> None:
        if self.done or self.running or self._left <= 0:
            return
        self._ends_at = (time.monotonic() if now is None else now) + self._left
        self._started = True

    def pause(self, now: float | None = None) -> None:
        if self.running:
            left = self.remaining(now)
            if left <= 0:             # a pause on 0:00 itself: the countdown is over, never "paused with nothing left"
                self.expire()
                return
            self._left = left
            self._ends_at = None

    def reset(self, length: float | None = None) -> None:
        if length is not None:
            self.length = float(length)
        self._left, self._ends_at, self.done, self._started = self.length, None, False, False

    def set_time(self, seconds: float, now: float | None = None) -> None:
        """A time typed by the operator (#420): a running countdown goes on from it, any other one stands at it, ready."""
        running = self.running
        self.reset(seconds)
        if running:
            self.start(now)

    def stand(self, left: float) -> None:
        """Paused at ``left``, taken over from the countdown that ran by itself (#420); it may be longer than the operator's own
        length, which a reset goes back to."""
        self.reset()
        self._left, self.done, self._started = left, left <= 0, True

    def expire(self) -> None:
        self._left, self._ends_at, self.done = 0.0, None, True

    def restore(self, length: float, left: float, done: bool) -> None:
        """From a save: paused at ``left`` (a running countdown comes back paused, like the game clock)."""
        self.reset(length)
        self._left = max(0.0, min(float(left), MAX_PREGAME_S))
        self.done = bool(done) or self._left <= 0
        self._started = self._left != self.length


@dataclass
class HornConfig:
    shift_enabled: bool = False
    shift_interval_s: int = 60
    period_end: bool = True
    intermission_end: bool = True
    timeout_end: bool = True
    intermission_warning: bool = False       # one 3 s horn intermission_warning_s before the intermission ends (#253)
    intermission_warning_s: int = 180


def penalty_display(remaining: float) -> str:
    """Two-digit penalty row as the ANNAX XD 280 shows it (captured 2026-11-21): seconds while 60 s or less are
    left ("60", "59" ... "1"), above that whole minutes rounded up ("2" for 1:01 to 2:00, "5" for a major)."""
    if remaining <= 0:
        return ""
    s = math.ceil(remaining - EPS)
    if s <= 60:
        return str(s)
    return str(math.ceil(s / 60))


def tenth_up(seconds: float) -> float:
    """A penalty time to one decimal for the panel, rounded up: m:ss of it (rounding up) shows the same second as the
    board, and changes when the clock does (round() would show the next second up to 50 ms early)."""
    return math.ceil(seconds * 10 - 10 * EPS) / 10 if seconds > 0 else 0.0


def fmt_clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 60:02d}:{s % 60:02d}"


def fmt_last_minute(seconds: float) -> str:
    """The last minute as the board shows it (#259): seconds and hundredths, rounded down ("9.47", "59.99", "0.00")."""
    secs, frac = divmod(last_minute_hundredths(seconds), 100)
    return f"{secs}.{frac:02d}"


class _Act(NamedTuple):
    """One recorded penalty action of the operator (#71). ``guard``: ("slot", pid), ("row", mid), ("free", slot) (it was
    typed into a free slot) or ("goal", id) of what it targeted."""
    at: float
    aid: int
    op: str
    kw: dict
    guard: tuple | None


class Scoreboard:
    """Thread-safe game state."""

    def __init__(self, period_length: float | None = None, count_down: bool | None = None,
                 preset: str = DEFAULT_PRESET, preset_lookup: Callable[[str], Preset | None] | None = None):
        self.lock = threading.RLock()
        # Multi-field mode (#217): while this returns True the game events (goal, penalty, timeout, ten-minute lamp, history
        # edits) are entered on the Spielbericht, not here. HoFields wires the real predicate; the default is off.
        self.game_events_locked: Callable[[], bool] = lambda: False
        # One horn when the clock starts a period at 0:00 (#550): a U11 slot of the Celtics Cup, three fields that begin together.
        # server.py wires it (a U11 slot of the cup on the board); the default is off. The shift horn and the end horn are as before.
        self.start_horn: Callable[[], bool] = lambda: False
        # Custom presets live in the config store; the server wires this lookup in.
        self.preset_lookup = preset_lookup
        self.preset: Preset = self.find_preset(preset) or PRESETS[DEFAULT_PRESET]
        self.clock = GameClock(self.preset.period_minutes * 60, self.preset.count_down)
        self.periods = self.preset.periods
        self.intermission_s = self.preset.intermission_minutes * 60
        self.timeouts_per_team = self.preset.timeouts_per_team
        self.timeout_s = self.preset.timeout_seconds
        self.horns = HornConfig(shift_enabled=self.preset.shift_horn, shift_interval_s=self.preset.shift_interval_s)
        self._load_horn_switches(self.preset)
        # last minute of every period: the remaining time as seconds, tenths and hundredths on the four clock digits
        # ("59:99", " 9:47", #259), also when the clock counts up. Per game, on by default (owner decision); every new game
        # or mode starts with it on. The name is kept for saved games and the API.
        self.tenths_last_minute = True
        if period_length is not None:
            self.clock.period_length = period_length
        if count_down is not None:
            self.clock.count_down = count_down
        self.period = 1
        # Why the game is final (FINAL_REASONS), whether the period that ended was an overtime, and the goal that
        # ended a sudden-death overtime ({"team", "score", "elapsed"}). Persisted; cleared whenever the phase leaves
        # "final" (phase setter).
        self.final_reason: str | None = None
        self._final_overtime = False
        self._sd_goal: dict | None = None
        # Explicit reopenings of an ended period (undo_period_end, a sudden-death goal taken back) since this process
        # started (#378). Never persisted, never reset: the snapshot's "reopens" rises only by such an action, so the
        # game end effects (sound/events.py) arm again for the next end, and a restore or an import never looks like one.
        self.reopens = 0
        # Pregame: set by every fresh game (reset, preset), cleared by the first game clock start, "Spiel beginnen",
        # or anything that leaves period 1 of phase "game". Mode "clock" (time of day) or "countdown" (warm-up).
        self._pregame = True
        self._pregame_mode = "clock"
        # Prestart: "Spiel beginnen" was pressed, the game clock never started. The board shows the time of day by
        # default (``prestart_time``) until the first start; the operator may switch to the game time. ``faceoff_at``:
        # the Eisplan faceoff of the adopted entry (epoch seconds), when the panel offers that switch on its own.
        self.prestart_time = True
        self.faceoff_at: float | None = None
        self.pregame_cd = PregameCountdown()
        # The time before a game from the Eisplan (#420, warmup.py): the plan of the adopted planned start, or None. Countdown,
        # board and panel follow from it and the time of day (``wall``: epoch seconds, None while it cannot be trusted; the
        # engine sets it). ``_seq_seen``: the phase of the last tick, ``_horned``: the instants whose horn has sounded
        # (saved: the last HORNED_KEPT), so none sounds twice.
        self.sequence: warmup.Plan | None = None
        self.wall: Callable[[], float | None] = lambda: None
        self._seq_seen: str | None = None
        self._horned: tuple[float, ...] = ()
        self.pregame_choices = 0        # counts the pregame keys, modes and entries the operator chose, also without a change (#420)
        # Postgame: the instant the game became final (monotonic; -inf after a restore: the final time was long
        # visible) and whether the operator asked for the time of day at once ("Uhrzeit auf der Tafel").
        self.final_at = -math.inf
        self.postgame_clock_forced = False
        self.phase = "game"            # game | intermission | shootout | final
        self.home = Team()
        self.guest = Team(color=DEFAULT_TEAM_COLORS["guest"])
        self.intermission = Countdown()
        self.intermission_resumes = False   # True: a manual intermission inside a period, Start resumes that period
        self.timeout = Countdown()
        self.timeout_team: str | None = None
        self.events: list[dict] = []   # horn and other one-shot events, drained by the engine
        self.auto_release = True       # a power-play goal ends the shortest running minor
        self.last_release: dict | None = None  # for undo: {"team", "slot", "penalty"}
        self.overtime_active = False
        self.overtime_sudden_death = False
        self.overtime_minutes = 0.0
        self._regular_length: float | None = None   # period length to restore after an overtime
        self.shootout_active = False
        self.shootout_order: list[str] = []          # team of each attempt, in order
        self.shootout_attempts: dict[str, list[bool]] = {"home": [], "guest": []}
        self.shootout_winner: str | None = None
        self._end_horned = False       # the end of this period already sounded
        self._last_elapsed = 0.0       # game time the penalties are brought up to (last tick or manual clock set)
        # Penalties as a function of game time (#71): a checkpoint of the penalty state at a reference game time (period
        # start, restore, ...) and the operator's penalty actions with the game time they were made at. A clock set back
        # to T restores the checkpoint and plays it forward to T with the same code (_replay_to); the actions after T
        # wait (not shown) and happen when game time reaches them again, as hockey-online's penalties start at their time.
        self._pen_base: dict | None = None
        self._pen_actions: list[_Act] = []
        self._applied = 0              # _pen_actions[:_applied] have happened (their game time is reached)
        self._replaying = False        # an action is being applied again: it records and announces nothing
        self._aid_seq = 0              # last action id; the ids of what an action creates are (action id, n)
        self._aid, self._k = 0, 0
        self._base_seq = 0
        self.tick_at: float | None = None  # monotonic instant of the last tick
        self._chain_seq = 0            # last chain id given to a 2+10 entered in one action
        self.version = 0
        self._rebase()

    # ---- helpers --------------------------------------------------------
    @property
    def phase(self) -> str:
        return self._phase

    @phase.setter
    def phase(self, value: str) -> None:
        """Leaving "final" forgets why the game was final, so a stale reason can never reopen anything later.
        Leaving "game" ends the pregame (an intermission or a final is never before the first faceoff)."""
        self._phase = value
        if value != "final":
            self.final_reason, self._final_overtime, self._sd_goal = None, False, None
            self.final_at, self.postgame_clock_forced = -math.inf, False
        if value != "game":
            self._end_pregame()

    def _finish(self, reason: str, overtime: bool = False, goal: dict | None = None, now: float | None = None) -> None:
        self.phase = "final"
        self.final_reason, self._final_overtime, self._sd_goal = reason, bool(overtime), goal
        self.final_at = time.monotonic() if now is None else now

    # ---- pregame and postgame -------------------------------------------
    @property
    def pregame_active(self) -> bool:
        """Before the first faceoff of a fresh game: the explicit flag, and still period 1 of phase "game"."""
        return self._pregame and self.phase == "game" and self.period == 1 and not self.overtime_active

    @property
    def prestart_active(self) -> bool:
        """"Spiel beginnen" was pressed and the game clock never ran: period 1 of phase "game", the clock at its start."""
        return (not self._pregame and self.phase == "game" and self.period == 1 and not self.overtime_active
                and not self.clock.running and self.clock.elapsed() == 0)

    def set_prestart_time(self, on: bool) -> None:
        """Before the first start of the game clock: the time of day (``on``) or the game time on the board. ValueError
        once the game clock has run."""
        with self.lock:
            if not (self.prestart_active or self.pregame_active):
                raise ValueError("The game clock has started: the board shows the game time.")
            self.prestart_time = bool(on)
            self.touch()

    def set_faceoff(self, at: float | None) -> None:
        """The planned start of the game on the board (epoch seconds, the Eisplan entry's), or None. The time before the game
        then runs by itself (#420, warmup.py) unless the start has passed or the time of day cannot be trusted."""
        with self.lock:
            self.pregame_choices += 1
            self.faceoff_at = float(at) if at is not None else None
            self.sequence, self._seq_seen = None, None
            if self.sequence_possible(self.faceoff_at):
                self.sequence, self._pregame_mode = warmup.plan(self.faceoff_at), "clock"
            self.touch()

    # ---- the time before a game from the Eisplan (#420) -------------------
    def sequence_possible(self, at: float | None) -> bool:
        """The time before a game planned for ``at`` can run by itself now."""
        wall = self.wall()
        return (at is not None and wall is not None and wall < at and self.pregame_active
                and self.pregame_cd.state() == "ready")

    @property
    def sequence_on(self) -> bool:
        return self.sequence is not None and self.pregame_active

    def sequence_now(self) -> tuple[str | None, float]:
        """(phase, seconds left) by the wall clock (warmup.py); (None, 0) while nothing runs by itself."""
        if not self.sequence_on:
            return None, 0.0
        wall = self.wall()
        return warmup.phase(self.sequence, wall), warmup.left(self.sequence, wall)

    @property
    def pregame_mode(self) -> str:
        """"clock" (the board shows the time of day) or "countdown". By itself (#420): "clock" until the warm-up opens."""
        if self.sequence_on:
            return "clock" if self.sequence_now()[0] in (None, "before") else "countdown"
        return self._pregame_mode

    @pregame_mode.setter
    def pregame_mode(self, mode: str) -> None:
        self._pregame_mode = mode

    def _stop_sequence(self) -> tuple[str | None, float]:
        """The operator takes over: from now on only the countdown by hand. Returns what ran: (phase, left)."""
        ph, left = self.sequence_now()
        self.sequence, self._seq_seen = None, None
        if ph not in (None, "before"):
            self._pregame_mode = "countdown"      # the board showed the countdown, or the start after it
        return ph, left

    def _set_countdown(self, seconds: float, now: float | None) -> None:
        wall = self.wall()
        if self.sequence_on and warmup.phase(self.sequence, wall) not in (None, "before"):
            self.sequence = warmup.retimed(self.sequence, wall, seconds)
            self.faceoff_at, self._seq_seen = self.sequence.start, self.sequence_now()[0]
        else:
            self.pregame_cd.set_time(seconds, now)

    def _sequence_tick(self) -> None:
        wall = self.wall() if self.sequence_on else None
        if self.sequence_on and warmup.expired(self.sequence, wall):
            self.sequence, self._pregame_mode = None, "clock"
        ph = warmup.phase(self.sequence, wall) if self.sequence_on else None
        seen, self._seq_seen = self._seq_seen, ph
        if ph == seen:
            return
        if self.sequence_on and warmup.horn_due(seen, self.sequence, wall, self._horned):
            self._horned = (*self._horned, *warmup.sounded(self.sequence))[-HORNED_KEPT:]
            self.horn("warmup", "warmup_end")
        self.touch()

    @property
    def decision_pending(self) -> bool:
        """Tied after a period end: overtime or a shootout is still to be decided (or "Spiel beenden"). No postgame
        display yet, the game stays on the board."""
        return (self.phase == "final" and self.final_reason == "period_end" and self.shootout_winner is None
                and self.home.score == self.guest.score)

    def _end_pregame(self) -> None:
        """The game has begun: the countdown stops where it is (no horn) and the board shows the game."""
        self._pregame = False
        self.pregame_cd.pause()

    def _need_pregame(self, what: str) -> None:
        if not self.pregame_active:
            raise ValueError(f"No pregame: {what} is only possible before the first faceoff of a new game.")

    def refuse_in_pregame(self, what: str) -> None:
        """Before the first faceoff there is no goal, penalty, ten-minute lamp or timeout (docs/SPEC.md 4.11): the
        pregame screen has no such keys, and a stray call must not leave hidden state behind. One check for the HTTP
        routes and the remote commands."""
        if self.pregame_active:
            raise ValueError(f"Pregame: no {what} before the game begins. Press Spiel beginnen first.")

    def refuse_game_events(self, what: str) -> None:
        """Multi-field mode (#217): with more than one field paired, goals, penalties, timeouts and the history belong to the
        Spielbericht; the clock, horn and music stay here. One check for the HTTP routes and the remote commands."""
        if self.game_events_locked():
            raise Refused("multi_field", MULTI_FIELD_TEXT)

    def pregame_touched(self) -> bool:
        """The warm-up countdown was started, by hand or by itself: it blocks like a game. One that ran by itself does so until
        ``warmup.NEVER_BEGAN_S`` after the planned start, then it is gone (_sequence_tick)."""
        with self.lock:
            return self.pregame_active and (self.pregame_cd.state() != "ready"
                                            or self.sequence_now()[0] not in (None, "before"))

    def set_pregame(self, mode: str | None = None, minutes: int | None = None, seconds: int | None = None,
                    now: float | None = None) -> None:
        """Pregame display ("clock": time of day, "countdown": warm-up countdown) and the countdown's time: ``seconds`` (1 to
        3600, #420; a running countdown goes on from it, one that runs by itself moves the planned start) or, from old
        clients, ``minutes`` (1 to 60, resets it, not while it runs). Switching to "clock" pauses a running countdown: it
        must never run, and sound, unseen. Choosing another display than the one that shows ends the automatic sequence."""
        with self.lock:
            self._need_pregame("the pregame setting")
            self.pregame_choices += 1
            if mode is not None and mode not in PREGAME_MODES:
                raise ValueError(f"unknown pregame mode {mode!r}")
            if minutes is not None:
                if not 1 <= minutes <= 60:
                    raise ValueError("the countdown takes 1 to 60 minutes")
                if self.pregame_cd.running or self.sequence_now()[0] in warmup.RUNNING:
                    raise ValueError("Pause the countdown before changing its minutes.")
                self.pregame_cd.reset(minutes * 60)
            if seconds is not None:
                if not 1 <= seconds <= MAX_PREGAME_S:
                    raise ValueError("the countdown takes 0:01 to 60:00")
                self._set_countdown(seconds, now)
            if mode is not None:
                if mode != "countdown":
                    self._stop_sequence()
                    self.pregame_cd.pause()
                elif self.pregame_mode != "countdown":
                    self._stop_sequence()         # a countdown by hand, before the automatic one began
                if not self.sequence_on:
                    self._pregame_mode = mode
            self.touch()

    def pregame_start(self, now: float | None = None) -> None:
        with self.lock:
            self._need_pregame("the warm-up countdown")
            self.pregame_choices += 1
            ph = self.sequence_now()[0]
            if self.pregame_cd.done or ph == "over":
                raise ValueError("The countdown is over. Reset it first.")
            if ph in warmup.RUNNING:
                return                        # it runs by itself
            self._stop_sequence()
            self._pregame_mode = "countdown"
            self.pregame_cd.start(now)
            self.touch()

    def pregame_pause(self, now: float | None = None) -> None:
        with self.lock:
            self._need_pregame("the warm-up countdown")
            self.pregame_choices += 1
            cd = self.pregame_cd
            if self.sequence_on:              # the automatic sequence ends; its countdown stands, "start" goes on by hand
                ph, left = self._stop_sequence()
                if ph not in (None, "before"):
                    cd.stand(left)
                self.touch()
                return
            if cd.running and cd.remaining(now) <= 0:
                return                # on 0:00 already: the next tick ends it with its horn (a pause would swallow it)
            cd.pause(now)
            self.touch()

    def pregame_reset(self) -> None:
        with self.lock:
            self._need_pregame("the warm-up countdown")
            self.pregame_choices += 1
            self._stop_sequence()
            self.pregame_cd.reset()
            self.touch()

    def begin_game(self) -> None:
        """"Spiel beginnen": leave the pregame; the board shows the time of day until the first start (``prestart_time``), in the
        countdown to the planned start and after it (#420) the game's starting time at once, ready for the faceoff.
        The clock is not started. A repeat (or a game already under way) changes nothing."""
        with self.lock:
            if self.pregame_active:
                if self.sequence_now()[0] in ("start", "over"):
                    self.prestart_time = False
                self._end_pregame()
                self.touch()

    def show_postgame_clock(self) -> None:
        """Postgame: the time of day on the board now instead of after the delay ("Uhrzeit auf der Tafel")."""
        with self.lock:
            if self.phase != "final":
                raise ValueError("The game is not over: the time of day replaces the final time only after the game.")
            if self.decision_pending:
                raise ValueError("The game is tied: overtime or a shootout is still to be decided, the game display stays.")
            self.postgame_clock_forced = True
            self.touch()

    def _key(self, t: Team) -> str:
        return "home" if t is self.home else "guest"

    def team(self, name: str) -> Team:
        if name in ("home", "heim"):
            return self.home
        if name in ("guest", "gast"):
            return self.guest
        raise ValueError(f"unknown team: {name}")

    def other(self, name: str) -> Team:
        return self.guest if self.team(name) is self.home else self.home

    def touch(self) -> None:
        self.version += 1

    def horn(self, pattern: str, reason: str) -> None:
        """pattern: 'short' (1 blast), 'end' (3 blasts), 'long' (manual), 'warn' (3 s), 'warmup' (2 s, #420)."""
        self.events.append({"type": "horn", "pattern": pattern, "reason": reason})

    def drain_events(self) -> list[dict]:
        with self.lock:
            ev, self.events = self.events, []
            return ev

    # ---- setup ----------------------------------------------------------
    def find_preset(self, key: str) -> Preset | None:
        if key in PRESETS:
            return PRESETS[key]
        return self.preset_lookup(key) if self.preset_lookup else None

    def _load_horn_switches(self, p: Preset) -> None:
        """Every preset load sets all three automatic horn switches: the mode's own (custom modes, #172), else all on, so a custom
        mode's switches never carry over into the next mode."""
        for k in ("period_end", "intermission_end", "timeout_end"):
            setattr(self.horns, k, (p.horns or {}).get(k, True))
        self.horns.intermission_warning = p.intermission_warning_s > 0
        self.horns.intermission_warning_s = p.intermission_warning_s or WARNING_DEFAULT_S

    def _load_preset(self, p: Preset) -> None:
        self.preset = p
        starts = self.clock.starts if hasattr(self, "clock") else 0
        self.clock = GameClock(p.period_minutes * 60, p.count_down)
        self.clock.starts = starts
        self.tenths_last_minute = True      # every new game or mode starts with the last-minute display on (#259)
        self.periods = p.periods
        self.intermission_s = p.intermission_minutes * 60
        self.timeouts_per_team = p.timeouts_per_team
        self.timeout_s = p.timeout_seconds
        self.horns.shift_enabled = p.shift_horn
        self.horns.shift_interval_s = p.shift_interval_s
        self._load_horn_switches(p)
        self._regular_length = None

    def apply_preset(self, key: str) -> None:
        with self.lock:
            p = self.find_preset(key)
            if p is None:
                raise KeyError(key)
            self._load_preset(p)
            self.reset()

    def change_preset(self, key: str) -> None:
        """"Spielmodus wählen" in the pregame setup sheet: the rules of another mode (period length, number of periods,
        overtime and shootout rules, youth modes) without the reset of ``apply_preset``. Only in the pregame of a pristine
        game (ValueError otherwise, the route answers 409); the teams and their colours, the warm-up countdown and the
        pregame display stay as they are."""
        with self.lock:
            p = self.find_preset(key)
            if p is None:
                raise KeyError(key)
            self._need_pregame("the game mode change")
            if not self.is_pristine():
                raise ValueError("The game has been touched: a new game mode needs a new game (Neues Spiel).")
            self.pregame_choices += 1
            self._load_preset(p)
            self._last_elapsed = 0.0
            self._rebase()
            self.touch()

    def change_preset_midgame(self, key: str) -> None:
        """Another game mode after "Spiel beginnen": score, penalties, timeouts and the clock
        stay exactly as they are; the rules of the new mode apply from now on: the number of periods, the period length
        (the shown time is kept, cut to the new length), intermission, timeouts, shift horn, the three horn switches (the mode's own or all on), and the overtime and
        shootout rules (they read the preset). A period that has not started yet also takes the counting direction.
        Refused while the clock runs (ValueError, the route answers 409, "Uhr anhalten"), in overtime, shootout or when
        the game is over. In the pregame it is ``change_preset``."""
        with self.lock:
            p = self.find_preset(key)
            if p is None:
                raise KeyError(key)
            if self.pregame_active:
                return self.change_preset(key)
            if self.clock.running:
                raise Refused("clock_running", "Stop the clock first (Uhr anhalten): the game mode cannot change while the "
                              "clock runs.")
            if self.phase in ("final", "shootout") or self.overtime_active:
                raise Refused("game_over", "The game mode cannot change in overtime, shootout or after the game: start a "
                              "new game.")
            # the current period is over only when its time is played (an end by the clock or "Drittel beenden"); a manual
            # intermission in the middle of a period leaves its time as it is, like a stopped clock
            done = self.phase == "intermission" and self.clock.elapsed() >= self.clock.period_length
            # the next start after an intermission goes to the next period (start_clock), except after a manual break in a
            # period that is not completed (intermission_resumes): that start continues the current period. So the new
            # mode needs a period after the current one only when the start will advance (never "period 3 of 2")
            advances = self.phase == "intermission" and not self.intermission_resumes
            needed = self.period + 1 if advances else self.period
            if p.periods < needed:
                raise Refused("periods", f"The new mode has {p.periods} period(s) and period {self.period} is "
                              f"{'followed by an intermission' if self.phase == 'intermission' else 'running'}: "
                              "start a new game.")
            fresh = self.clock.elapsed() == 0
            self.preset = p
            self.periods = p.periods
            self.intermission_s = p.intermission_minutes * 60
            self.timeouts_per_team = p.timeouts_per_team
            self.timeout_s = p.timeout_seconds
            self.horns.shift_enabled = p.shift_horn
            self.horns.shift_interval_s = p.shift_interval_s
            self._load_horn_switches(p)
            if done:        # the period is over: it stays over at the new length, the next one counts the new way
                length = float(p.period_minutes * 60)
                self.clock.period_length, self.clock.count_down = length, p.count_down
                self.clock.set_elapsed(length)
                self._last_elapsed = length
            elif fresh:     # nothing played in this period: the full new length, in the new direction
                self.clock.period_length, self.clock.count_down = p.period_minutes * 60, p.count_down
                self.clock.set_elapsed(0)
                self._last_elapsed = 0.0
            else:
                self.set_period_length(p.period_minutes * 60)
            self._rebase(self._pen_actions[self._applied:])     # the new length or direction is a new reference
            self.touch()

    def back_to_pregame(self) -> None:
        """"Zurück ins Pregame": undoes an accidental "Spiel beginnen". Only while the game is pristine (the clock never
        started or back at 0, no goal, penalty or timeout): ValueError otherwise, the route answers 409. The pregame comes
        back in clock mode, the warm-up countdown where it was (paused). A repeat in the pregame changes nothing."""
        with self.lock:
            if self.pregame_active:
                return
            if not self.is_pristine() or self.overtime_active:
                raise Refused("not_pristine", "The game has begun: only an untouched game can go back to the pregame.")
            self._pregame, self._pregame_mode = True, "clock"
            self.prestart_time = True
            self.touch()

    def reset(self) -> None:
        with self.lock:
            self.clock.stop()
            self._clear_overtime()
            self.clock.set_elapsed(0)
            self._last_elapsed = 0.0
            self.period = 1
            self.phase = "game"
            self.intermission.cancel()
            self.timeout.cancel()
            self.timeout_team = None
            self.home, self.guest = Team(color=self.home.color), Team(color=self.guest.color)   # a new game keeps the teams (and their colours)
            self.last_release = None
            self._rebase()
            # a fresh game is in pregame: time of day first, the warm-up countdown keeps its minutes
            self._pregame, self._pregame_mode = True, "clock"
            self.prestart_time, self.faceoff_at = True, None
            self.sequence, self._seq_seen = None, None
            self.pregame_cd.reset()
            self.touch()

    def set_team_color(self, team: str, color: str) -> None:
        with self.lock:
            self.team(team).color = valid_color(color)
            self.touch()

    def _clear_overtime(self) -> None:
        """Forget overtime and shootout and restore the regular period length."""
        if self._regular_length is not None:
            self.clock.period_length = self._regular_length
            self._regular_length = None
        self.overtime_active = self.overtime_sudden_death = False
        self.overtime_minutes = 0.0
        self.shootout_active = False
        self.shootout_order = []
        self.shootout_attempts = {"home": [], "guest": []}
        self.shootout_winner = None
        self._end_horned = False

    def _catch_up(self, now: float | None = None) -> None:
        """Bring the penalties up to the clock's game time at ``now`` before a manual change of the game time while the
        clock runs: they are from the last tick, so without it the change would keep a second they no longer show.
        No horns (the shift horn belongs to tick)."""
        elapsed = self.clock.elapsed(now)
        prev = self._last_elapsed
        if elapsed > prev:
            self._play(prev, elapsed)
        self._last_elapsed = elapsed

    def _show_clock(self, seconds: float, correction: bool = False) -> None:
        """Set the shown time. Never a horn. ``correction`` (the operator's clock set, #71): the penalties follow the
        game clock as in hockey-online, where a penalty is an interval of game time: a set forward runs them on (they
        expire, the next one starts at the expiry), a set back plays them again from the checkpoint to the new game time
        (_replay_to). Not in an intermission after a period end (the clock is being made ready for the next period)
        and not for a settings change (``correction`` False): there the penalties keep their times."""
        if self.clock.running:
            self._catch_up()
        before, base = self.clock.elapsed(), self._pen_time()
        self.clock.set_display(seconds)
        after = self.clock.elapsed()
        rebase, keep = False, ()
        if abs(after - before) <= EPS:           # the same game time (a count direction switch): nothing moves
            pass
        elif correction and self._penalties_follow_clock():
            if after > base + EPS:
                self._play(base, after)
            elif after < base - EPS:
                keep = self._set_back(base, after)
                rebase = keep is not None
            self.touch()
        else:
            rebase, keep = True, self._pen_actions[self._applied:]     # the game time goes on: what waits still waits
        self._last_elapsed = after
        self._rephase()
        if rebase:
            self._rebase(keep)
        elif correction and log.isEnabledFor(logging.DEBUG) and not self._replay_matches():
            log.debug("penalty replay differs from the live state after a clock set to %.2f", after)

    # ---- penalties as a function of game time (#71) --------------------------------------------------------------------
    def _pen_time(self) -> float:
        """The game time the penalties stand at (an early period end runs them on to the period's end, #206)."""
        return self._last_elapsed

    @staticmethod
    def _copy_team(t: Team) -> tuple:
        return ([dataclasses.replace(p) for p in t.penalties], [dataclasses.replace(p) for p in t.queue],
                list(t.misconducts), [dict(m) for m in t.mis_meta], list(t.lamp_gap))

    @staticmethod
    def _load_team(t: Team, c: tuple) -> None:
        t.penalties, t.queue = [dataclasses.replace(p) for p in c[0]], [dataclasses.replace(p) for p in c[1]]
        t.misconducts, t.mis_meta, t.lamp_gap = list(c[2]), [dict(m) for m in c[3]], list(c[4])

    def _rebase(self, keep: tuple | list = ()) -> None:
        """A new checkpoint at the game time the penalties stand at now (new period, overtime, reset, restore, game mode
        or length change): a clock set back never reaches behind it. ``keep``: actions still to happen after it."""
        self._give_ids()
        r = self.last_release        # a release from before the checkpoint stays undoable after a replay (by ids)
        release = None if r is None else {
            "team": r["team"], "slot": r["slot"], "penalty": dataclasses.replace(r["penalty"]),
            "mis": [dict(m) for m in r["mis"]], "obj": r["penalty"].pid, "goal": r.get("goal"),
            "pulled": [p.pid for p in r.get("pulled", [])]}
        self._pen_base = {"t": self._last_elapsed, "chain": self._chain_seq, "release": release,
                          "teams": [self._copy_team(t) for t in (self.home, self.guest)]}
        self._pen_actions, self._applied = list(keep), 0

    def _give_ids(self) -> None:
        """An id for every penalty and 10 without one (loaded from a save): in the order of the slots, the reserve list
        and the lamps, so the serving order of two 10s of one call that wait follows the save."""
        for t in (self.home, self.guest):
            for p in [*t.penalties, *t.queue]:
                if p.active and p.pid is None:
                    self._base_seq += 1
                    p.pid = (0, self._base_seq)
            for i in range(2):
                if t.misconducts[i] > 0 and t.mis_meta[i].get("mid") is None:
                    self._base_seq += 1
                    t.mis_meta[i]["mid"] = (0, self._base_seq)

    def _new_id(self) -> tuple:
        """The id of a penalty or 10-min row the current action creates: the same in every replay of that action."""
        self._k += 1
        return (self._aid, self._k)

    def _begin(self) -> None:
        if not self._replaying:
            self._aid_seq += 1
            self._aid, self._k = self._aid_seq, 0

    def _record(self, op: str, kw: dict, guard: tuple | None = None) -> None:
        """A penalty action of the operator happened now (at the game time the penalties stand at). It goes after every
        action that has happened and before those that wait for a later game time."""
        if self._replaying:
            return
        self._pen_actions.insert(self._applied, _Act(self._pen_time(), self._aid, op, kw, guard))
        self._applied += 1

    @staticmethod
    def _slot_guard(t: Team, slot: int | None) -> tuple | None:
        p = t.penalties[slot] if slot is not None else None
        if p is not None and not p.active:
            return ("free", slot)           # a hand fill (or a no-op) of a free slot: never onto a penalty that took it
        return ("slot", p.pid) if p is not None and p.pid is not None else None

    @staticmethod
    def _row_guard(t: Team, row: int) -> tuple | None:
        mid = t.mis_meta[row].get("mid")
        return ("row", mid) if t.misconducts[row] > 0 and mid is not None else None

    def _apply(self, act: _Act) -> None:
        """Do a recorded action again, at the game time the penalties stand at. It goes to the slot or row of what it
        targeted (found by id); if that is not there (it starts later, or was ended), it does nothing."""
        kw = dict(act.kw)
        if act.op == "clear_release":
            # the take-back of the newest goal: only the release of an older goal goes, never one of a later goal
            # (not the one a recorded undo still waits for: the operator's undo wins)
            r = self.last_release
            if r is not None and (r.get("goal") is None or r["goal"] < kw["goal"]) and not any(
                    a.op == "undo_release" and a.guard == ("goal", r.get("goal"))
                    for a in self._pen_actions[self._applied:]):
                self.last_release = None
            return
        if act.guard is not None and act.guard[0] == "goal":
            r = self.last_release          # an undo applies only to the release of its own goal
            if r is None or r.get("goal") != act.guard[1]:
                log.debug("penalty action %s skipped: the release of its goal is not there", act.op)
                return
        elif act.guard is not None and act.guard[0] == "free":
            t = self.team(kw["team"])
            if t.penalties[act.guard[1]].active and act.op == "add_penalty":
                kw["slot"] = None                     # a penalty aimed at a row that is taken now: the default seating
            elif t.penalties[act.guard[1]].active:
                if not self._fill_elsewhere(act, t, kw):
                    log.debug("penalty action %s skipped: slot %s is taken at game time %.2f", act.op, act.guard[1],
                              self._last_elapsed)
                return
        elif act.guard is not None:
            kind, ident = act.guard
            t = self.team(kw["team"])
            key = "slot" if kind == "slot" else "row"
            ids = ([p.pid if p.active else None for p in t.penalties] if kind == "slot"
                   else [m.get("mid") if t.misconducts[i] > 0 else None for i, m in enumerate(t.mis_meta)])
            if ids[kw[key]] != ident:
                if ident not in ids:
                    log.debug("penalty action %s skipped: its target %s is not there at game time %.2f", act.op, ident,
                              self._last_elapsed)
                    return
                kw[key] = ids.index(ident)
        self._replaying, self._aid, self._k = True, act.aid, 0
        try:
            if act.op == "goal":
                self._replay_goal(**kw)
            else:
                # the board's own implementation, never an instance wrapper (the journal's): replaying writes no line
                getattr(type(self), act.op)(self, **kw)
        except Exception as e:          # the board differs from when it was made (an action entered before it)
            log.debug("penalty action %s not applied again: %s", act.op, e)
        finally:
            self._replaying = False

    def _fill_elsewhere(self, act: _Act, t: Team, kw: dict) -> bool:
        """A hand fill whose slot has been taken since (a clock set back, a penalty entered at an earlier time): it is
        never lost and never written over the penalty in the slot. It goes to a free slot, else to the head of the queue
        (like an undo release). True: it was a fill and is placed; False: it is no fill (nothing to place)."""
        if act.op == "edit_penalty" and kw["remaining"] is not None and kw["remaining"] > 0:
            seconds, number = float(kw["remaining"]), kw["number"] if kw["set_number"] else None
            hold, name = bool(kw["hold"]), kw["name"] or ""
        elif act.op == "set_penalty" and kw["minutes"] > 0:
            seconds, number, hold, name = kw["minutes"] * 60, kw["number"], False, ""
        else:
            return False
        self._aid, self._k = act.aid, 0
        p = Penalty(number, seconds, seconds, hold=hold, name=name, pid=self._new_id())
        free = next((i for i, s in enumerate(t.penalties) if not s.active), None)
        if free is None:
            t.queue.insert(0, p)
        else:
            p.remaining = self._align(seconds)
            t.penalties[free] = p
        self._seat_tens(t)
        return True

    def _play(self, start: float, end: float) -> None:
        """Run the penalties from game time ``start`` to ``end``: the recorded actions whose game time is reached happen
        at their time, in order, and the penalties run on between them (_run_penalties_to)."""
        cur = start
        while self._applied < len(self._pen_actions):
            act = self._pen_actions[self._applied]
            if act.at > end + EPS:
                break
            self._applied += 1
            at = max(cur, min(act.at, end))
            self._run_penalties_to(cur, at)
            cur = self._last_elapsed = at
            self._apply(act)
        self._run_penalties_to(cur, end)
        self._last_elapsed = end

    def _run_penalties_to(self, start: float, end: float) -> None:
        """Run the penalties from game time ``start`` to ``end`` one expiry at a time, so every expiry happens at its own
        game time and what starts there (the queue, a 2+2 second minor, a 10) runs from it, however many expiries in a
        row the step passes. A tick and a clock set both run this way (#71)."""
        cur = start
        while end - cur > EPS:
            nxt = min(end, self._next_expiry(cur))
            if nxt <= cur:
                nxt = min(end, cur + EPS)
            self._last_elapsed = nxt
            self._advance_penalties(nxt - cur, cur, nxt)
            cur = nxt

    def _next_expiry(self, at: float) -> float:
        """The game time the first counting penalty time runs out, seen from game time ``at`` (inf: none counts)."""
        ends = [at + self._align(p.remaining, at) for t in (self.home, self.guest) for p in t.penalties if p.active]
        ends += [at + self._align(t.misconducts[i], at) for t in (self.home, self.guest) for i in range(2)
                 if t.misconducts[i] > 0 and not t.mis_waiting(i)]
        ends += [at + self._align(q.remaining, at) for t in (self.home, self.guest) for q in t.queue
                 if q.ten and q.active and not t.ten_blocked(q)]
        ends += [at + self._align(g, at) for t in (self.home, self.guest) for g in t.lamp_gap if g > 0]   # (#249)
        return min(ends, default=math.inf)

    def _penalties_follow_clock(self) -> bool:
        """A clock set is a correction of the game time the penalties run on: in a period that is open (also in a
        timeout or a break in the middle of the period) and after the end of the game (undo_period_end reopens it)."""
        return self.phase in ("game", "final") or (self.phase == "intermission" and self.intermission_resumes)

    def _stash(self) -> tuple:
        return (self._applied, self._chain_seq, self.last_release, self._last_elapsed, self.version,
                [(t.penalties, t.queue, t.misconducts, t.mis_meta, t.lamp_gap) for t in (self.home, self.guest)])

    def _unstash(self, s: tuple) -> None:
        self._applied, self._chain_seq, self.last_release, self._last_elapsed, self.version = s[:5]
        for t, (a, b, c, d, g) in zip((self.home, self.guest), s[5]):
            t.penalties, t.queue, t.misconducts, t.mis_meta, t.lamp_gap = a, b, c, d, g

    def _replay_to(self, to: float) -> None:
        """The penalties at game time ``to``: restore the checkpoint and play it forward to ``to`` with the recorded
        actions up to then. What the operator did after ``to`` waits (a penalty entered later is not shown and starts
        with its full time when the game time reaches its start, as in hockey-online)."""
        base = self._pen_base
        self._chain_seq = base["chain"]
        for t, c in zip((self.home, self.guest), base["teams"]):
            self._load_team(t, c)
        self.last_release, self._applied = self._base_release(base), 0
        self._last_elapsed = base["t"]
        self._play(base["t"], to)

    def _base_release(self, base: dict) -> dict | None:
        """The release of the checkpoint again, on the restored penalties (found by id)."""
        r = base["release"]
        if r is None:
            return None
        t = self.team(r["team"])
        slots = [p for p in t.penalties if p.active]
        return {"team": r["team"], "slot": r["slot"], "penalty": dataclasses.replace(r["penalty"]),
                "mis": [dict(m) for m in r["mis"]], "goal": r.get("goal"),
                "obj": next((p for p in slots if p.pid is not None and p.pid == r["obj"]), None),
                "pulled": [p for p in slots if p.pid is not None and p.pid in r["pulled"]]}

    def _set_back(self, now: float, to: float) -> list | None:
        """The clock goes back from game time ``now`` to ``to``. None: done by replay. A list: the penalties could not be
        played again (``to`` is before the checkpoint: after a restore, a length change or a period start; or a failure),
        they got the capped fallback (every counting time ``now - to`` more, never above its length, no structural undo)
        and the list is the actions still to happen; the caller makes a new checkpoint."""
        if to >= self._pen_base["t"] - EPS:
            stash = self._stash()
            try:
                self._replay_to(to)
                return None
            except Exception:
                log.exception("clock set back: replaying the penalties failed, capped fallback")
                self._unstash(stash)
        d = now - to
        for t in (self.home, self.guest):
            for p in t.penalties:
                if p.active:
                    p.remaining = self._capped(p.remaining + d, p.length, p.remaining)
            for i in range(2):
                m = t.misconducts[i]
                if m > 0 and not t.mis_waiting(i):
                    t.misconducts[i] = self._capped(m + d, t.mis_meta[i]["length"], m)
            for q in t.queue:
                if q.ten and q.active and not t.ten_blocked(q):
                    q.remaining = self._capped(q.remaining + d, q.length, q.remaining)
            t.lamp_gap = [min(LAMP_GAP_S, g + d) if g > 0 else 0.0 for g in t.lamp_gap]
        return self._pen_actions[self._applied:]

    @staticmethod
    def _capped(value: float, length: float, now: float = 0.0) -> float:
        """``value`` never above the full time ``length`` (or above ``now``, a time the operator typed above it)."""
        return min(value, max(float(length or 0.0), now)) if length else value

    def _signature(self) -> tuple:
        """The penalties as the panel shows them (whole seconds), to compare two boards."""
        def sec(x: float) -> int:
            return math.ceil(x - EPS) if x > 0 else 0

        def pen(p: Penalty) -> tuple:
            return (p.number, sec(p.remaining), sec(p.follow), sec(p.length), p.hold, p.name, p.chain, p.ten)

        return tuple((tuple(pen(p) if p.active else None for p in t.penalties), tuple(pen(p) for p in t.queue),
                      tuple((m["number"], m["name"], sec(t.misconducts[i]), t.mis_waiting(i), m["started"], m["chain"])
                            if t.misconducts[i] > 0 else None for i, m in enumerate(t.mis_meta)),
                      tuple(sec(g) for g in t.lamp_gap))
                     for t in (self.home, self.guest))

    def _replay_matches(self) -> bool:
        """Self-check: playing the checkpoint and the actions to the game time the penalties stand at gives the live
        state. Nothing changes on the board; nothing is corrected when it differs (tests and debug logging only)."""
        with self.lock:
            live, stash, replaying = self._signature(), self._stash(), self._replaying
            try:
                self._replay_to(self._pen_time())
                return self._signature() == live
            finally:
                self._replaying = replaying
                self._unstash(stash)

    # ---- penalty times locked to the clock -----------------------------------
    def _to_next_second(self, elapsed: float | None = None) -> float:
        """Game time until the clock shows its next second, in (EPS, 1 + EPS], at ``elapsed`` (default: the game time
        the penalties are brought up to). Uses the same EPS as GameClock.shown and penalty_display."""
        e = self._last_elapsed if elapsed is None else elapsed
        if self.clock.count_down:
            d = self.clock.period_length - e
            return d - math.ceil(d - EPS) + 1
        return math.floor(e + EPS) + 1 - e

    def _align(self, seconds: float, elapsed: float | None = None) -> float:
        """``seconds`` with the clock's sub-second phase, keeping the whole second it shows: a penalty of 2:00 entered
        at 0:33.37 holds 1:59.63 and shows 1:59 when the clock shows 0:34. 0 stays 0."""
        n = math.ceil(seconds - EPS)
        return n - 1 + self._to_next_second(elapsed) if n > 0 else 0.0

    def _snap(self, seconds: float, elapsed: float) -> float:
        """The value with the clock's phase nearest to ``seconds`` (removes float drift; exact for a time that ran on
        game time from an aligned value, also for a negative overshoot past expiry)."""
        f = self._to_next_second(elapsed)
        return round(seconds - f) + f

    def _end(self, p: Penalty) -> None:
        """End a penalty outside a tick; a 2+2 follow-up starts now, aligned."""
        p.end()
        if p.active:
            p.remaining = self._align(p.remaining)

    def _rephase(self) -> None:
        """After a manual change of the game time (clock set, period end or start, overtime, restore): every counting
        penalty keeps the second it shows and takes the clock's new phase. Waiting 10s keep their whole time."""
        for t in (self.home, self.guest):
            for p in t.penalties:
                if p.active:
                    p.remaining = self._align(p.remaining)
            for i in range(2):
                if t.misconducts[i] > 0 and not t.mis_waiting(i):
                    t.misconducts[i] = self._align(t.misconducts[i])
            for q in t.queue:
                if q.ten and q.active and not t.ten_blocked(q):
                    q.remaining = self._align(q.remaining)
            t.lamp_gap = [self._align(g) for g in t.lamp_gap]

    def _refuse_if_final(self, what: str) -> None:
        """Phase "final" is terminal. Its only exits are the explicit ones (undo_period_end, start_overtime and
        start_shootout after a period end, a sudden-death goal taken back by its score, reset, preset change);
        every other action that could leave it or move game time is refused with this error (server: 409)."""
        if self.phase == "final":
            raise ValueError(f"The game is over, {what} is not possible. Start a new game, or after a period end "
                             "use the explicit \"Undo period end\", overtime or shootout.")

    def set_period(self, value: int) -> None:
        with self.lock:
            self._refuse_if_final("changing the period")
            self.period = value
            if value != 1:
                self._end_pregame()
            self.touch()

    def set_clock_display(self, seconds: float) -> None:
        """A clock correction. It never changes the phase: reopening a period that ended is undo_period_end(). The
        penalties follow the new game time (#71, _show_clock)."""
        with self.lock:
            self._show_clock(seconds, correction=True)
            self.touch()

    def set_period_length(self, seconds: float, keep_played: bool = False) -> None:
        """Regular period length (game settings). After an overtime started, only the saved regular length changes
        (restored on reset); the panel resends the shown overtime length, which changes nothing.
        ``keep_played`` (the training's duration dialog, #110): the time already played stays, so the remaining time
        grows or shrinks by the difference; a length at or below the played time ends the period."""
        with self.lock:
            if keep_played and self._regular_length is None and self.clock.count_down:
                if self.clock.running:
                    self._catch_up()
                played = self.clock.elapsed()
                if played >= float(seconds) - EPS and self._penalties_follow_clock():
                    # Shrinking to or below the played time cuts the game time back to the new end: a clock correction
                    # (recorded, replayed, #71), so the penalties stand at the new end and replay after an undo.
                    self._show_clock(self.clock.period_length - float(seconds), correction=True)
                    self.clock.period_length = float(seconds)
                else:
                    self.clock.period_length = float(seconds)
                    self._show_clock(max(0.0, self.clock.period_length - played))
                # A manual mid-period break ends the period like "Drittel beenden" in a break (once: end_period
                # leaves the break, writes one period.end and one end horn).
                if played >= self.clock.period_length - EPS and (
                        self.phase == "game" or (self.phase == "intermission" and self.intermission_resumes)):
                    self.end_period()
                self.touch()
                return
            if self._regular_length is not None:
                if seconds != self.clock.period_length:
                    self._regular_length = float(seconds)
            else:
                fresh = self.clock.count_down and self.clock.elapsed() == 0     # nothing played: the full new length (#110)
                shown = self.clock.display_seconds()
                self.clock.period_length = float(seconds)
                if fresh:
                    shown = self.clock.period_length
                self._show_clock(min(shown, self.clock.period_length))   # a settings change is no clock correction
            self.touch()

    # ---- game flow ------------------------------------------------------
    def start_clock(self) -> None:
        """No-op once the game is over (final, shootout): the clock must not run again after a sudden-death goal."""
        with self.lock:
            if self.phase in ("final", "shootout"):
                return
            if self.phase == "intermission":
                if self.intermission_resumes:
                    # A manual intermission in the middle of a period: start resumes the same period.
                    self.intermission.cancel()
                    self.intermission_resumes = False
                    self.phase = "game"
                    self._end_horned = False
                else:
                    self.next_period()
            if self.timeout.active:
                self.timeout.cancel()
                self.timeout_team = None
            fresh = self.phase == "game" and not self.clock.running and self.clock.elapsed() <= EPS
            self._end_pregame()      # the first start of the game clock is the faceoff: the pregame is over
            self.clock.start()
            if fresh and self.start_horn():
                self.horn("short", "start")      # the board's "e" (engine.py), as the other automatic horns
            self.touch()

    def stop_clock(self) -> None:
        with self.lock:
            self.clock.stop()
            self.touch()

    def next_period(self) -> None:
        with self.lock:
            self._refuse_if_final("starting the next period")
            if self.period >= self.periods:
                if self.phase == "intermission":      # never a period beyond the last: that intermission is the end
                    self.end_period()
                return
            if self._penalties_follow_clock():      # leaving a live period (or a break in it) early (#206)
                if self.clock.running:
                    self._catch_up()
                self._run_out_period()
            self.intermission.cancel()
            self.intermission_resumes = False
            self.period = min(9, self.period + 1)
            self._end_pregame()
            self.phase = "game"
            self._end_horned = False
            self.clock.stop()
            self.clock.set_elapsed(0)
            self._last_elapsed = 0.0
            self._rephase()
            self._rebase()
            self.touch()

    def end_period(self, now: float | None = None) -> None:
        """End the current period (clock expiry and the operator's "Drittel beenden"). Sounds the end horn once."""
        with self.lock:
            if self.phase in ("shootout", "final"):   # final is terminal: a repeated end keeps the reason as it is
                return
            was_running, live = self.clock.running, self._penalties_follow_clock()
            if was_running:
                self._catch_up(now)     # a manual end: the penalties are from the last tick (a no-op in tick's own call)
            self.clock.stop(now)
            self.clock.set_elapsed(self.clock.period_length, now)
            if live:
                self._run_out_period()
            elif abs(self._last_elapsed - self.clock.period_length) > EPS:
                # not a live period (a tap in the break after its end, the clock made ready there): the penalties are
                # not on this game time, nothing runs; a new checkpoint at the end, what waits still waits
                self._last_elapsed = self.clock.period_length
                self._rebase(self._pen_actions[self._applied:])
            self.intermission_resumes = False
            self._rephase()          # (the penalties are in the phase of the period end already)
            if self.period >= self.periods:
                self.intermission.cancel()      # the game is over: no countdown, no intermission_end horn after it
                self._finish("period_end", overtime=self.overtime_active, now=now)
                self.overtime_active = False
            else:
                self.phase = "intermission"
                if self.intermission_s > 0:
                    self.intermission.start(self.intermission_s, now)
            # A running clock makes the engine send its own period-end sequence (with the board horn "e"), a
            # stopped one does not: that manual end needs its own automatic horn, so the board sounds once.
            self._end_horn("period_end" if was_running else "period_end_manual", three=self.phase == "final")
            self.touch()

    def _run_out_period(self) -> None:
        """An early end of a live period (#206, as hockey-online): the penalties run on from the game time they stand at to
        the period's nominal end with the code a tick and a clock set use (_play). What expires in the skipped time ends,
        what starts there (the queue, a 2+2 second minor, a 10 whose call is served, a reserve 10 that gets a lamp) starts
        and runs there, recorded actions that wait for a game time in it (after a clock set back) happen at their time, and
        only the true remainder carries into the next period. Undo of the period end plus a clock set back plays the
        checkpoint again to the time set (_replay_to). No horn: the end horn is the period's own."""
        end = self.clock.period_length
        if self._last_elapsed < end - EPS:
            self._play(self._last_elapsed, end)
        self._last_elapsed = end

    def undo_period_end(self, seconds: float | None = None) -> None:
        """Reopen a period that ended by the clock or by "end period" (video review, a missed whistle: the end came too
        early). In the final (final_reason "period_end" only: a sudden-death goal is taken back by its score, end game
        and shootout are final) and, since #378, in the intermission after a middle period's end (never in a break
        inside a period, which Start resumes anyway). The clock stays stopped; ``seconds`` (the time as the clock shows
        it, like set_clock_display) corrects it in the same step (#378: "Uhr korrigieren"), the penalties following the
        corrected game time. Without it the clock stays at the period end for the operator to correct."""
        with self.lock:
            if self.phase == "intermission" and not self.intermission_resumes:
                self._reopen_intermission(seconds)
                return
            if self.phase != "final":
                raise ValueError("No period end to undo: the game is not over and no period has just ended.")
            reason = self.final_reason
            if reason != "period_end":
                raise ValueError({
                    "sudden_death": "The game ended with a sudden-death goal. Take that goal back (score minus one) "
                                    "to resume the overtime.",
                    "end_game": "The game was ended with \"End game\" and cannot be reopened.",
                    "shootout": "The shootout decided the game; it cannot be reopened.",
                    "aborted": "The game was aborted and cannot be reopened.",
                }.get(reason, "It is not known how this game ended (older save), so the period end cannot be undone."))
            overtime = self._final_overtime
            self.clock.stop()
            self.phase = "game"
            self.overtime_active = overtime
            self._end_horned = False
            self.reopens += 1
            if seconds is not None:
                self._show_clock(seconds, correction=True)
            self.touch()

    def _reopen_intermission(self, seconds: float | None) -> None:
        """undo_period_end in the break after a middle period's end (#378): the break ends without its horn and the
        period is on again, the clock stopped at its end. A clock moved in the break (not a correction there: the
        penalties stood still) goes back to the end first, so the correction counts from the period's end."""
        self.intermission.cancel()
        self.intermission_resumes = False
        self.clock.stop()
        end = self.clock.period_length
        if abs(self.clock.elapsed() - end) > EPS:
            self.clock.set_elapsed(end)
            self._last_elapsed = end
            self._rebase(self._pen_actions[self._applied:])
        self.phase = "game"
        self._end_horned = False
        self.reopens += 1
        if seconds is not None:
            self._show_clock(seconds, correction=True)
        self.touch()

    def _end_horn(self, reason: str, three: bool = False) -> None:
        """The horn at the end of a period, overtime, shootout. Once per period end (#424): one blast after a regular period
        but the last, three where the game ends (``three``: the last period, overtime, the sudden death goal, the shootout)
        and at every period end in a mode with the shift horn."""
        if self._end_horned:
            return
        self._end_horned = True
        if self.horns.period_end or self.horns.shift_enabled:
            self.horn("end" if three or self.horns.shift_enabled else "short", reason)

    # ---- overtime and shootout -----------------------------------------
    def start_overtime(self, minutes: float | None = None, sudden_death: bool = True) -> None:
        """After the last period: one more period of ``minutes`` (preset default, else 5), clock stopped."""
        with self.lock:
            if self.phase != "final":
                raise ValueError("overtime is only possible after the game ended")
            if self.final_reason != "period_end":
                raise ValueError("overtime is only possible after a period end, not after sudden death, "
                                 "\"End game\" or a shootout")
            if self.shootout_winner is not None:
                raise ValueError("the shootout is decided")
            if self.period < self.periods:
                raise ValueError("overtime is only possible after the last period")
            if self.period >= 9:
                raise ValueError("no more periods possible")
            if minutes is None:
                minutes = self.preset.overtime_minutes or DEFAULT_OVERTIME_MINUTES
            if minutes <= 0:
                raise ValueError("overtime needs minutes")
            if self._regular_length is None:
                self._regular_length = self.clock.period_length
            self.clock.stop()
            self.clock.period_length = float(minutes) * 60
            self.clock.set_elapsed(0)
            self._last_elapsed = 0.0
            self._rephase()
            self._rebase()
            self.intermission.cancel()
            self.timeout.cancel()
            self.timeout_team = None
            self.period += 1
            self.phase = "game"
            self.overtime_active, self.overtime_sudden_death = True, bool(sudden_death)
            self.overtime_minutes = float(minutes)
            self.shootout_active = False
            self._end_horned = False
            self.touch()

    def start_shootout(self) -> None:
        with self.lock:
            if self.phase != "final":
                raise ValueError("a shootout is only possible after the game ended")
            if self.final_reason != "period_end":
                raise ValueError("a shootout is only possible after a period end, not after sudden death, "
                                 "\"End game\" or a shootout")
            if self.shootout_winner is not None:
                raise ValueError("the shootout is decided")
            self.clock.stop()
            self.overtime_active = False
            self.phase = "shootout"
            self.shootout_active = True
            self.shootout_order = []
            self.shootout_attempts = {"home": [], "guest": []}
            self.touch()

    def attempt(self, team: str, scored: bool) -> None:
        with self.lock:
            key = "home" if self.team(team) is self.home else "guest"
            if self.phase != "shootout":
                raise ValueError("no shootout running")
            if len(self.shootout_attempts[key]) >= MAX_SHOOTOUT_ATTEMPTS:
                raise ValueError("too many shootout attempts")
            self.shootout_attempts[key].append(bool(scored))
            self.shootout_order.append(key)
            self.touch()

    def undo_attempt(self) -> None:
        with self.lock:
            if self.phase != "shootout":
                raise ValueError("no shootout running")
            if not self.shootout_order:
                raise ValueError("no attempt to remove")
            self.shootout_attempts[self.shootout_order.pop()].pop()
            self.touch()

    def finish_shootout(self, winner: str) -> None:
        """DEB rule: the shootout winner gets one goal."""
        with self.lock:
            t = self.team(winner)
            if self.phase != "shootout":
                raise ValueError("no shootout running")
            t.score = min(99, t.score + 1)
            self.shootout_winner = "home" if t is self.home else "guest"
            self.shootout_active = False
            self._finish("shootout")
            self._end_horned = False
            self._end_horn("shootout_end", three=True)
            self.touch()

    def end_game(self) -> None:
        """Final without further changes (ends a running overtime or shootout). On a final after a period end (the only
        one that still has exits: overtime, shootout, "Drittelende rückgängig") it is the explicit end (#331): the reason
        becomes "end_game", tied or decided, so the game is over (the Start page shows it no more, a restart does not
        offer it). A tie is decided by it and its postgame display times from now; a decided final keeps the postgame
        time it has run since the period end. No horn. Any other final is over already: its reason stays."""
        with self.lock:
            if self.phase == "final":
                if self.final_reason == "period_end":
                    if self.decision_pending:
                        self.final_at = time.monotonic()
                    self.final_reason = "end_game"
                    self.touch()
                return
            self.clock.stop()
            self.intermission.cancel()
            self.overtime_active = False
            self.shootout_active = False
            self._finish("end_game")
            self.touch()

    def game_running(self) -> bool:
        """A game is on: past the faceoff (a period, a break or the shootout), not final. Pregame has nothing to abort."""
        return self.phase in ("game", "intermission", "shootout") and not self.pregame_active

    def abort_game(self) -> None:
        """Final at once as aborted (#207): clock stopped, score and history kept, no horn. Refused when no game is
        running or it is already over. Like end_game it cannot be reopened."""
        with self.lock:
            if self.phase == "final":
                raise ValueError("The game is already over.")
            if not self.game_running():
                raise ValueError("No game is running.")
            self.clock.stop()
            self.intermission.cancel()
            self.timeout.cancel()
            self.timeout_team = None
            self.overtime_active = False
            self.shootout_active = False
            self._finish("aborted")
            self.touch()

    def set_score(self, team: str, value: int) -> None:
        with self.lock:
            t = self.team(team)
            delta = value - t.score
            t.score = value
            self._score_changed(t, delta)
            self.touch()

    def _score_changed(self, t: Team, delta: int) -> None:
        """A goal in sudden death ends the game. Taking back exactly that goal (the scoring team goes from the
        recorded score to one less) resumes the overtime with the clock stopped where it stopped at the goal.
        The record is persisted (autosave) and only leaving "final" forgets it."""
        g = self._sd_goal
        if delta > 0 and self.overtime_active and self.overtime_sudden_death and self.phase == "game":
            self.clock.stop()
            self.overtime_active = False
            self._end_horned = False
            self._end_horn("overtime_goal", three=True)
            self._finish("sudden_death", overtime=True,
                         goal={"team": self._key(t), "score": t.score, "elapsed": self.clock.elapsed()})
        elif (delta < 0 and self.phase == "final" and self.final_reason == "sudden_death" and g is not None
              and g["team"] == self._key(t) and t.score - delta == g["score"] and t.score == g["score"] - 1):
            self.phase = "game"
            self.overtime_active = True
            self._end_horned = False
            self.reopens += 1
            self.clock.stop()
            self.clock.set_elapsed(g["elapsed"])
            prev, e = self._last_elapsed, self.clock.elapsed()
            if e > prev:
                self._play(prev, e)     # the penalties ran until the goal
            self._last_elapsed = e
            self._rephase()

    def start_intermission(self, seconds: float | None = None) -> None:
        with self.lock:
            self._refuse_if_final("an intermission")
            if self.phase != "intermission":
                if self.clock.expired():     # the period is over (even if no tick saw it yet): that is its end
                    self.end_period()
                    if seconds is not None and self.phase == "intermission":
                        self.intermission.start(seconds)      # the requested length, not the configured one
                    return
                self.intermission_resumes = True
            self.clock.stop()
            self.phase = "intermission"
            self.intermission.start(self.intermission_s if seconds is None else seconds)
            self.touch()

    def call_timeout(self, team: str) -> None:
        with self.lock:
            t = self.team(team)
            if t.timeouts_used >= self.timeouts_per_team:
                raise ValueError("no timeout left" if self.timeouts_per_team else "no timeouts in this game mode")
            self._stop_for_event(pause=True)        # #355: the one stop of game events; a timeout is a pause
            t.timeouts_used += 1
            self.timeout_team = "home" if t is self.home else "guest"
            self.timeout.start(self.timeout_s)
            self.touch()

    def undo_timeout(self, team: str) -> None:
        """Issue #370: takes the team's last timeout back (a key pressed by mistake; the panel's long press on the
        Auszeit key). The team's count stands as before; while that timeout runs it ends as by a cancel. The clock stop
        the timeout caused (#355) stays, the clock is not touched. ValueError when the team has none to take back."""
        with self.lock:
            t = self.team(team)
            if t.timeouts_used <= 0:
                raise ValueError("no timeout to take back")
            t.timeouts_used -= 1
            if self.timeout.active and self.timeout_team == self._key(t):
                self.timeout.cancel()
                self.timeout_team = None
            self.touch()

    def goal(self, team: str, delta: int = 1) -> None:
        with self.lock:
            if delta > 0:
                self._stop_for_event()
            t, o = self.team(team), self.other(team)
            before = t.score
            t.score = max(0, min(99, t.score + delta))  # two digits on the board
            self._begin()
            if delta > 0:
                self._goal_release(t, o, self.auto_release)
                self._record("goal", {"team": self._key(t), "auto": self.auto_release})
            elif t.score < before:
                self._revoke(t, before - t.score)
            self._score_changed(t, t.score - before)
            self.touch()

    def _stop_for_event(self, pause: bool = False) -> bool:
        """Issue #355: a game event the operator enters (a goal, a penalty, a goalie change, a timeout) stops the running
        game clock at the moment it is entered, the stop of the Start/Stop key (stop_clock: the clock stands, nothing
        else; engine, sound and relay see a normal stop, the journal writes its ``clock.run``). True when it stopped it.
        Only the game clock: the intermission, timeout and warm-up countdowns are other clocks. Never while recorded
        actions are played again (a clock set), never a correction or an undo (their actions do not call it).
        Not in a running-time mode (Bruttospielzeit, presets.py: the clock never stops for play) and not a clock that
        has run out (the next tick ends the period as always), unless ``pause``: a timeout is an explicit pause and
        stops the clock as it always did."""
        if not self.clock.running or self._replaying:
            return False
        now = time.monotonic()
        if not pause and (self.preset.running_time or self.clock.expired(now)):
            return False
        self.clock.stop(now)
        return True

    def stop_for_game_event(self) -> None:
        """The stop of a game event that is recorded outside the board's actions (the goalie change, api_history.py);
        the journal wraps it (``clock.run`` when it stopped the clock)."""
        with self.lock:
            if self._stop_for_event():
                self.touch()

    def _goal_release(self, t: Team, o: Team, auto: bool) -> None:
        """A goal of ``t``: undo only ever applies to the release of the latest goal; a power-play goal ends the shortest
        running minor of the team that conceded (the rule is looked at again whenever the goal is played again)."""
        self.last_release = None
        if auto and t.strength_penalties() < o.strength_penalties():
            minors = [(i, p) for i, p in enumerate(o.penalties)
                      if p.active and not p.hold and p.length <= MINOR_S]
            if minors:
                i, _ = min(minors, key=lambda x: round(x[1].remaining * 1000))
                self._release_slot(o, i)
                self.last_release["goal"] = self._aid      # the goal (action id) whose release this is

    def _revoke(self, t: Team, n: int) -> None:
        """"Minus one" for ``t``: the goal the operator entered last is gone from the game, as in hockey-online, so it
        releases nothing, now or when the game time reaches it again, and an "undo release" of it goes with it. It removes
        the last entered goal of ``t`` (entry order, the order of the recorded actions' ids) from the recorded actions;
        when that goal has happened, the board is played again to now, so the penalty it released runs again. When it was
        the newest goal of all and had happened, it stays as a clear_release marker (with its id): no older goal's
        release is on offer after it, but a later goal's release is. A score with no goal of this period behind it (an
        earlier period) removes nothing; a typed score (set_score) never removes a goal."""
        key, acts, resync, marked = self._key(t), self._pen_actions, False, None
        for _ in range(n):
            goals = [i for i, a in enumerate(acts) if a.op == "goal" and a.kw["team"] == key]
            if not goals:
                break
            idx = max(goals, key=lambda i: acts[i].aid)
            gid = acts[idx].aid
            drop = {idx} | {i for i, a in enumerate(acts) if a.op == "undo_release" and a.guard == ("goal", gid)}
            if idx < self._applied and gid == max(a.aid for a in acts if a.op == "goal"):
                # a goal that waits was never on the board: its take-back clears nothing. The one that happened stays
                # as a marker at its own place and game time, so the offer follows the play at every game time
                drop.discard(idx)
                acts[idx] = _Act(acts[idx].at, gid, "clear_release", {"goal": gid}, None)
                resync, marked = True, max(marked or 0, gid)
            for i in sorted(drop, reverse=True):
                if i < self._applied:
                    self._applied -= 1
                    resync = True
                del acts[i]
        if resync:
            stash, last = self._stash(), self._last_elapsed
            try:
                self._replay_to(self._pen_time())
            except Exception:
                log.exception("a goal taken back: replaying the penalties failed, they stay as they are")
                self._unstash(stash)
                r = self.last_release       # the marker did not run: an older goal's release is not on offer
                if marked is not None and r is not None and (r.get("goal") is None or r["goal"] < marked):
                    self.last_release = None
            self._last_elapsed = last

    def _release_slot(self, o: Team, i: int) -> None:
        """A power-play goal ends the minor in slot ``i`` of the team that conceded; what that moves up is kept for undo."""
        p = o.penalties[i]
        saved = dataclasses.replace(p)
        mis = [{"chain": o.mis_meta[k].get("chain"), "waiting": o.mis_waiting(k), "remaining": o.misconducts[k],
                "mid": o.mis_meta[k].get("mid")}
               for k in range(2) if saved.chain is not None and o.mis_meta[k].get("chain") == saved.chain]
        mis += [{"chain": q.chain, "waiting": o.ten_blocked(q), "remaining": q.remaining, "mid": q.pid} for q in o.queue
                if q.ten and saved.chain is not None and q.chain == saved.chain]       # only the 10s of its own call
        self._end(p)
        self.last_release = {"team": self._key(o), "slot": i, "penalty": saved, "mis": mis, "obj": p,
                             "pulled": [o.penalties[k] for k in self._pull_queue(o)]}
        if not self._replaying:
            self.events.append({"type": "penalty_released", **self._release_info()})

    def _replay_goal(self, team: str, auto: bool) -> None:
        """A recorded goal again (the score stays): the power-play rule at this game time."""
        self._goal_release(self.team(team), self.other(team), auto)

    def _release_info(self) -> dict:
        r = self.last_release
        return {"team": r["team"], "slot": r["slot"], "number": r["penalty"].number,
                "remaining": tenth_up(r["penalty"].remaining)}

    def undo_release(self) -> None:
        """Restore the penalty that the last goal released, with its remaining time."""
        with self.lock:
            r = self.last_release
            if r is None:
                raise ValueError("nothing to restore")
            self._begin()
            t = self.team(r["team"])
            # only what the release moved up from the queue goes back there (a 2+2 continuing in its row does not)
            for p in reversed(r.get("pulled", [])):
                for i, s in enumerate(t.penalties):
                    if s is p:
                        t.penalties[i] = Penalty()
                        if p.active:
                            t.queue.insert(0, p)
            # its row, unless a clock set has put another running penalty there since (#71): then a free row, or that
            # penalty waits at the head of the queue. The released penalty's own 2+2 second minor is replaced.
            slot = r["slot"]
            cur = t.penalties[slot]
            if cur.active and cur is not r.get("obj"):
                free = next((k for k, s in enumerate(t.penalties) if not s.active), None)
                if free is not None:
                    slot = free
                else:
                    t.queue.insert(0, cur)
            t.penalties[slot] = r["penalty"]
            r["penalty"].remaining = self._align(r["penalty"].remaining)   # its time, in the clock's current phase
            # a 10 that began counting because of the release goes back to what it was: waiting, with its time
            # (only rows that were waiting at the release and have counted since; never a row added or running before)
            # (each 10 by its id: a call can have two 10s with their own times; by the call only without an id)
            for m in r.get("mis", []):
                if not m["waiting"] or m["chain"] is None:
                    continue

                def same(chain: int | None, mid: tuple | None) -> bool:
                    return mid == m["mid"] if m.get("mid") is not None else chain == m["chain"]

                for i in range(2):
                    if t.misconducts[i] > 0 and same(t.mis_meta[i].get("chain"), t.mis_meta[i].get("mid")) and t.mis_meta[i]["started"]:
                        t.mis_meta[i]["started"], t.misconducts[i], t.mis_meta[i]["t0"] = False, m["remaining"], None
                        t.mis_meta[i]["t0_period"] = None
                for q in t.queue:
                    if q.ten and same(q.chain, q.pid) and q.started:
                        q.started, q.remaining, q.t0, q.t0_period = False, m["remaining"], None, None
            # the minors are back: a minor that went back to the queue moves up into a row that freed since the release
            # (none waits while a row is free), then a 10 follows its player, a waiting one gives up its lamp
            self._pull_queue(t)
            self.last_release = None
            self._record("undo_release", {}, ("goal", r.get("goal")) if r.get("goal") is not None else None)
            self.touch()

    @staticmethod
    def _locate(t: Team, slot: int | None, pid: object) -> tuple[int | None, int | None]:
        """(slot, None) or (None, queue index) of the penalty an edit or a clear names: its slot (0, 1) or its stable
        ``pid`` (#121: a waiting penalty is named by its pid; one in a slot is found there too). ValueError when both or
        neither are given, or when no running or waiting penalty has that pid (it was ended, or it is not there at the
        game time of a replay)."""
        if pid is None:
            if slot is None:
                raise ValueError("give slot or pid")
            return slot, None
        if slot is not None:
            raise ValueError("give slot or pid, not both")
        pid = tuple(pid)
        for i, p in enumerate(t.penalties):
            if p.active and p.pid == pid:
                return i, None
        for i, p in enumerate(t.queue):
            if p.active and p.pid == pid:
                return None, i
        raise ValueError("that penalty is not there (it has ended)")

    @staticmethod
    def _edit_waiting(t: Team, i: int, remaining: float | None, adjust: float | None) -> None:
        """A time edit of a waiting penalty (#121). It does not count, so its time is whole seconds (the clock's phase
        comes when it moves up). Like a slot edit it changes only the remaining time, never ``length`` (which decides
        power-play releasability). 0 (or adjusted to 0) removes it from the queue with a 2+2 second minor: it never
        starts (hockey-online: a stop before the start)."""
        p = t.queue[i]
        if remaining is not None:
            p.remaining = max(0.0, float(remaining))
        if adjust is not None and p.active:
            p.remaining = max(0.0, p.remaining + adjust)
        if p.remaining <= EPS:
            del t.queue[i]

    def edit_penalty(self, team: str, slot: int | None = None, remaining: float | None = None, number: int | None = None,
                     hold: bool | None = None, adjust: float | None = None, set_number: bool = False,
                     name: str | None = None, pid: tuple | None = None) -> None:
        """Manual correction of one penalty, named by its ``slot`` or its ``pid`` (a waiting penalty, #121).
        ``remaining`` 0 clears the slot (a waiting penalty: removes it). Recorded like every penalty action (#71); one
        named by pid is found by its pid again in a replay, wherever it is then (slot or queue)."""
        with self.lock:
            t = self.team(team)
            slot, qi = self._locate(t, slot, pid)
            self._begin()
            guard = None if pid is not None else self._slot_guard(t, slot)
            kw = {"team": team, "slot": slot if pid is None else None, "remaining": remaining, "number": number,
                  "hold": hold, "adjust": adjust, "set_number": set_number, "name": name}
            if pid is not None:
                kw["pid"] = tuple(pid)
            if qi is not None:
                p = t.queue[qi]
                if set_number:
                    p.number = number
                if hold is not None:
                    self._set_hold(t, p, hold)
                if name is not None:
                    p.name = name
                self._edit_waiting(t, qi, remaining, adjust)
                if p.ten and p.active and not t.ten_blocked(p):
                    p.remaining = self._align(p.remaining)      # a 10 in the reserve counts: the clock's phase
                self._seat_tens(t)
                self._record("edit_penalty", kw, guard)
                self.touch()
                return
            p = t.penalties[slot]
            if remaining is not None:
                if remaining <= 0:
                    self._unpair(t, p)
                    self._end(p)
                else:
                    if not p.active:
                        p.length = remaining
                        p.pid = self._new_id()     # typed into a free slot: a new penalty starts now
                    p.remaining = self._align(remaining)       # typed whole seconds, the fraction of the clock
            if adjust is not None and p.active:
                p.remaining = self._align(max(0.0, p.remaining + adjust))
                if not p.active:
                    self._end(p)
            if set_number:
                p.number = number
            if hold is not None and p.active:
                self._set_hold(t, p, hold)
            if name is not None and p.active:
                p.name = name
            if not p.active:
                self._pull_queue(t)
            self._seat_tens(t)               # a new number or a typed minor changes whose 10 sits beside it
            self._record("edit_penalty", kw, guard)
            self.touch()

    def edit_misconduct(self, team: str, row: int, remaining: float | None = None, number: int | None = None,
                        adjust: float | None = None, set_number: bool = False, name: str | None = None) -> None:
        """Manual correction of one 10-min row (lamp ``row`` + 1). ``remaining`` 0 clears the row."""
        with self.lock:
            t = self.team(team)
            self._begin()
            guard = self._row_guard(t, row)
            kw = {"team": team, "row": row, "remaining": remaining, "number": number, "adjust": adjust,
                  "set_number": set_number, "name": name}
            if remaining is not None:
                if remaining <= 0:
                    t.clear_misconduct(row)
                else:
                    if t.misconducts[row] <= 0:
                        t.mis_meta[row] = {**Team.blank_meta(), "length": float(remaining), "mid": self._new_id()}
                        # typed onto this lamp by hand: it ends the lamp's gap and holds the lamp now (#249; a
                        # holder keeps its lamp in Team.arrange, so no 10 of the reserve list takes it instead)
                        t.lamp_gap[row] = 0.0
                    t.misconducts[row] = float(remaining)
            if adjust is not None and t.misconducts[row] > 0:
                t.misconducts[row] = max(0.0, t.misconducts[row] + adjust)
                if t.misconducts[row] <= EPS:
                    t.clear_misconduct(row)
            if t.misconducts[row] > 0 and not t.mis_waiting(row):    # counting: the clock's phase; waiting: whole
                t.misconducts[row] = self._align(t.misconducts[row])
            if t.misconducts[row] > 0:
                if set_number:
                    t.mis_meta[row]["number"] = number
                if name is not None:
                    t.mis_meta[row]["name"] = name
            self._seat_tens(t)           # a lamp that was freed by hand goes to the first waiting 10
            self._record("edit_misconduct", kw, guard)
            self.touch()

    def set_ten_min_lamp(self, team: str, on: bool) -> None:
        """The operator's "10 Min" lamp switch (POST /api/tenmin). On forces the indicator on. Off also clears both 10-min
        rows; the 10s of the reserve list take the freed lamps, and a 10 that begins to count now (its call's first 10
        was on a cleared lamp) gets its start time here (_seat_tens), so it ranks after the 10s that ran before it."""
        with self.lock:
            self.team(team).ten_min_manual = bool(on)
            if not on:
                self.clear_ten_lamps(team)
            self.touch()

    def clear_ten_lamps(self, team: str) -> None:
        """Both 10-min rows of ``team`` cleared (the lamp switch off). A recorded penalty action (#71): a clock set back
        to after it keeps them cleared, one to before it shows them until the game time reaches it again. The manual
        indicator is not part of it (a replay never switches it)."""
        with self.lock:
            t = self.team(team)
            self._begin()
            t.clear_lamps()
            self._seat_tens(t)               # (the 10s it frees begin now: start time first, then the lamps)
            self._record("clear_ten_lamps", {"team": team})
            self.touch()

    def clear_misconduct(self, team: str, row: int) -> None:
        with self.lock:
            t = self.team(team)
            self._begin()
            guard = self._row_guard(t, row)
            t.clear_misconduct(row)
            self._seat_tens(t)
            self._record("clear_misconduct", {"team": team, "row": row}, guard)
            self.touch()

    def _join_call(self, t: Team, new: Penalty, now_s: int) -> None:
        """hockey-online ``sameCall`` (#203): the penalties of one player entered in the same game second (in any order,
        as separate actions or as one 2+10) are one call. A call with a 10 gets one chain id on every member (chains of
        earlier joins of it merge into the oldest), so each 10 of it waits until every time penalty of it has ended and
        a second 10 until the first has ended (``Team._ten_waits``). A 10 that has to wait now (it ran so far in this
        second) waits with its whole time, an operator's edit of that time kept. ``new`` may already be on the board."""
        if new.number is None:
            return
        per = self.period                           # the call key: team, player, period and game second

        def same(at: int | None, period: int | None) -> bool:
            return at == now_s and period == per

        minors = [p for p in [*t.penalties, *t.queue] if p is not new and p.active and not p.ten
                  and p.number == new.number and same(p.at, p.period)]
        rows = [i for i in range(2) if t.misconducts[i] > 0 and t.mis_meta[i]["number"] == new.number
                and same(t.mis_meta[i].get("at"), t.mis_meta[i].get("period"))]
        queued = [q for q in t.queue if q is not new and q.ten and q.active and q.number == new.number
                  and same(q.at, q.period)]
        r = self.last_release                       # a minor of the call a goal released: an undo brings it back
        gone = r["penalty"] if (r is not None and r["team"] == self._key(t) and r["penalty"].number == new.number
                                and same(r["penalty"].at, r["penalty"].period)) else None
        if not (minors or rows or queued or gone) or not (new.ten or rows or queued):
            return                                  # alone, or a call without a 10: nothing waits
        chains = sorted({c for c in [new.chain, *(p.chain for p in minors), *(q.chain for q in queued),
                                     *(t.mis_meta[i].get("chain") for i in rows), gone.chain if gone else None] if c is not None})
        if not chains:
            self._chain_seq += 1
            chains = [self._chain_seq]
        target, merged = chains[0], set(chains[1:])
        before = {i: t.mis_waiting(i) for i in rows}
        before_q = {id(q): t.ten_blocked(q) for q in queued}
        for p in [*t.penalties, *t.queue, *minors, new]:
            if p.active and (p.chain in merged or p is new or any(p is x for x in minors)):
                p.chain = target
        for q in queued:
            q.chain = target
        for i in range(2):
            if t.misconducts[i] > 0 and (i in rows or t.mis_meta[i].get("chain") in merged):
                t.mis_meta[i]["chain"] = target
        if gone is not None:                        # an undo brings the released minor back into the call
            gone.chain = target
        if r is not None and r["team"] == self._key(t) and merged:
            if r["penalty"].chain in merged:
                r["penalty"].chain = target
            for m in r.get("mis", []):
                if m["chain"] in merged:
                    m["chain"] = target

        def whole(seconds: float) -> float:
            return float(math.ceil(seconds - EPS))

        for i in rows:
            m = t.mis_meta[i]
            if not before[i] and t._ten_waits(False, target, float(m["length"] or 0.0), m.get("mid")):
                m["started"], m["t0"], m["t0_period"] = False, None, None
                t.misconducts[i] = whole(t.misconducts[i])
        for q in [*queued, *([new] if new.ten else [])]:
            if not before_q.get(id(q), False) and t._ten_waits(False, target, q.length, q.pid):
                q.started, q.t0, q.t0_period, q.remaining = False, None, None, whole(q.remaining)

    def add_penalty(self, team: str, minutes: float, number: int | None = None, double: bool = False,
                    name: str = "", misconduct: bool = False, slot: int | None = None,
                    stoppage: int | None = None, coincidental: bool | None = None, counted: bool | None = None) -> None:
        """``double``: 2+2, both minors in one row, the second starts when the first ends. ``misconduct``: 2+10 in one
        action, a 10-min row for the same player that waits until this penalty is served, chained even without a
        number. A running penalty gets the clock's sub-second phase (whole seconds, the fraction follows the clock).
        ``slot`` (#262): the operator tapped that free penalty clock: the minor goes exactly there (ValueError when it is
        taken or for a 10, which has no clock row); None: the first free row, else the queue. ``stoppage`` (#387): set only by
        a replay, the stoppage the action was first entered in (None: the clock's now). ``coincidental`` (#387): set only by a
        replay, whether the action marked an equal pair when it was entered (``_mark_coincidental``); None: an action recorded
        before it was kept, worked out again. ``counted`` (#387): ignored; an action recorded by v1.9.7 still carries it (#422:
        a coincidental pair never changes the strength)."""
        with self.lock:
            t = self.team(team)
            if misconduct and minutes >= 10:
                raise ValueError("2+10: the misconduct goes with a penalty under 10 minutes")
            if slot is not None:
                if slot not in (0, 1):
                    raise ValueError("slot must be 0 or 1")
                if minutes >= 10:
                    raise ValueError("slot: a 10-min misconduct has no penalty clock")
                if t.penalties[slot].active:
                    raise ValueError(f"slot {slot + 1} is taken")
            self._stop_for_event()                          # #355: a penalty stops the running clock (not in a replay)
            self._begin()
            now = self._last_elapsed if self._replaying else self._pen_time()    # (a replay is at the action's own time)
            now_s = math.floor(now + EPS)                    # the game second of the call (hockey-online: whole seconds)
            stop = self.clock.starts if stoppage is None else stoppage
            marked = False
            self._unmark_coincidental(stop)                  # a third penalty at this stoppage: no longer a plain pair
            if minutes >= 10:
                # a 10 counts at once; it never overwrites one: a free lamp, else it counts in the reserve list (#203)
                ten = Penalty(number, self._align(minutes * 60), minutes * 60, name=name, pid=self._new_id(), ten=True,
                              t0=now, t0_period=self.period, at=now_s, period=self.period, stop=stop)
                self._join_call(t, ten, now_s)
                t.queue.append(ten)
                self._seat_tens(t)
            else:
                chain = None
                if misconduct:
                    self._chain_seq += 1
                    chain = self._chain_seq
                p = Penalty(number, minutes * 60, minutes * 60, follow=minutes * 60 if double else 0.0, name=name,
                            chain=chain, pid=self._new_id(), at=now_s, period=self.period, stop=stop)
                free = slot if slot is not None else next((i for i, s in enumerate(t.penalties) if not s.active), None)
                if free is None:
                    t.queue.append(p)
                else:
                    p.remaining = self._align(p.remaining)
                    t.penalties[free] = p
                if misconduct:
                    ten = Penalty(number, 10 * 60, 10 * 60, name=name, chain=chain, pid=self._new_id(), ten=True, at=now_s,
                                  period=self.period)
                    self._join_call(t, ten, now_s)          # its 2 is in the call; other members of the call join it
                    t.queue.append(ten)
                else:
                    self._join_call(t, p, now_s)
                    if not double:
                        marked = self._mark_coincidental(t, p, coincidental)
                self._seat_tens(t)           # (a 10 of a call waits whole until the time penalties of its call end)
            # a targeted fill is guarded like a hand fill: replayed after a clock set onto a taken slot, it goes elsewhere
            self._record("add_penalty", {"team": team, "minutes": minutes, "number": number, "double": double,
                                         "name": name, "misconduct": misconduct, "slot": slot, "stoppage": stop,
                                         "coincidental": marked},
                         ("free", slot) if slot is not None else None)
            self.touch()

    def _mark_coincidental(self, t: Team, p: Penalty, decided: bool | None = None) -> bool:
        """#387: an equal pair is coincidental and marked ``hold`` by itself (``auto``; the panel says "Aufgehoben
        (gleichzeitig)", one edit with hold false takes both back, see ``_set_hold``). The conservative case only: ``p``
        and the other team's penalty are both plain 2-min minors (no 2+2, 2+10, major or 10), each the only penalty of its
        team in this stoppage (the clock has not started since, ``Penalty.stop``) and period, not held, both on a penalty
        clock (so the strength does not change), and the clock is stopped (never in a running-time mode). True: it marked.
        A replay follows the decision recorded when the action was entered (``decided``): False never marks, True marks
        when the pair is still there (the clock is not asked again: it may run while it is set). An older action without
        it (None) is worked out again, without the clock.
        Owner decision #422 (replaces the #387 follow-up): the pair never changes the strength, at full strength (5 against
        5) and when a team is short alike; a goal releases neither half."""
        if self._replaying and decided is False:
            return False
        if (p.chain is not None or p.hold or p.follow > 0 or p.length != MINOR_S or p.stop is None
                or self.preset.running_time or (not self._replaying and self.clock.running)):
            return False
        o = self.guest if t is self.home else self.home

        def calls(team: Team) -> list[Penalty]:
            return [q for q in (*team.penalties, *team.queue)
                    if q.active and not q.ten and q.stop == p.stop and q.period == p.period]
        mine, theirs = calls(t), calls(o)
        if len(mine) != 1 or mine[0] is not p or len(theirs) != 1:
            return False
        q = theirs[0]
        if (q.hold or q.follow > 0 or q.chain is not None or q.length != MINOR_S
                or not any(p is s for s in t.penalties) or not any(q is s for s in o.penalties)):
            return False
        p.hold = q.hold = p.auto = q.auto = True
        return True

    def _unmark_coincidental(self, stop: int) -> None:
        """A penalty is entered in stoppage ``stop``: the auto-marks of a pair in it end (a third penalty makes the pair
        ambiguous, #387). A hold the operator set by hand is never touched."""
        for t in (self.home, self.guest):
            for q in (*t.penalties, *t.queue):
                if q.auto and q.stop == stop and q.period == self.period:
                    q.hold = q.auto = False

    def _unpair(self, t: Team, p: Penalty) -> None:
        """The operator removes ``p`` by hand (clear, or a time of zero): when it was half of an auto-marked pair, the
        other half is no longer coincidental and shows again (#387). A hand-set hold is never touched."""
        if p.auto:
            o = self.guest if t is self.home else self.home
            for q in (*o.penalties, *o.queue):
                if q.auto and q.stop == p.stop and q.period == p.period:
                    q.hold = q.auto = False
            p.hold = p.auto = False

    def _set_hold(self, t: Team, p: Penalty, hold: bool) -> None:
        """The hold of ``p`` by the operator. Taking back an auto-marked penalty takes back its partner of the pair in the
        same action (#387), so a pair is never half undone; a hand-set hold toggles alone."""
        if not hold and p.auto:
            o = self.guest if t is self.home else self.home
            for q in (*o.penalties, *o.queue):
                if q.auto and q.stop == p.stop and q.period == p.period:
                    q.hold = q.auto = False
        p.hold = hold
        if not hold:
            p.auto = False

    def clear_penalty(self, team: str, slot: int | None = None, pid: tuple | None = None) -> None:
        """End a penalty by hand: the one in ``slot``, the waiting or running one with ``pid`` (#121; a waiting one is
        removed from the queue, a 2+2 second minor with it), else the running one with the least time."""
        with self.lock:
            t = self.team(team)
            qi = None
            if pid is not None:
                slot, qi = self._locate(t, None, pid)
            self._begin()
            guard = None if pid is not None else self._slot_guard(t, slot)
            kw = {"team": team, "slot": slot if pid is None else None}
            if pid is not None:
                kw["pid"] = tuple(pid)
            if qi is not None:
                self._unpair(t, t.queue[qi])
                del t.queue[qi]
            elif slot is None:
                active = [p for p in t.penalties if p.active]
                if active:
                    p = min(active, key=lambda p: round(p.remaining * 1000))
                    self._unpair(t, p)
                    self._end(p)
            else:
                self._unpair(t, t.penalties[slot])
                self._end(t.penalties[slot])
            self._pull_queue(t)
            self._record("clear_penalty", kw, guard)
            self.touch()

    def set_penalty(self, team: str, slot: int, minutes: float, number: int | None) -> None:
        with self.lock:
            t = self.team(team)
            self._begin()
            guard = self._slot_guard(t, slot)
            if minutes <= 0:
                t.penalties[slot].clear()
                self._pull_queue(t)
            else:
                old = t.penalties[slot]
                # the slot keeps its chain: replacing a numberless 2+10 minor must not free its 10
                t.penalties[slot] = Penalty(number, self._align(minutes * 60), minutes * 60,
                                            chain=old.chain if old.active else None, pid=self._new_id())
            self._seat_tens(t)
            self._record("set_penalty", {"team": team, "slot": slot, "minutes": minutes, "number": number}, guard)
            self.touch()

    def _seat_tens(self, t: Team) -> None:
        """Place the 10s of ``t`` (Team.arrange) after any change that can free or block one or move a minor. A running
        10 that has no start time yet (it was freed by hand, or loaded from a save) began now, or that long ago."""
        now = self._last_elapsed if self._replaying else self._pen_time()
        for i in range(2):
            m = t.mis_meta[i]
            if t.misconducts[i] > 0 and m.get("t0") is None and not t.mis_waiting(i):
                m["t0"], m["t0_period"] = now - max(0.0, m["length"] - t.misconducts[i]), self.period
        for q in t.queue:
            if q.ten and q.active and q.t0 is None and not t.ten_blocked(q):
                q.t0, q.t0_period = now - max(0.0, q.length - q.remaining), self.period
        t.arrange()

    def _pull_queue(self, t: Team, over: dict[int, float] | None = None) -> list[int]:
        """Move queued penalties into free slots, each starting now with the clock's phase. Returns the slots filled.
        In a tick, "now" is just after the expiry that freed the slot (a clock instant), so this is exact. ``over``:
        per slot, how far (<= 0, game seconds) the tick ran past that expiry (a loop stall); the penalty starts at the
        expiry, so it has that much less left."""
        moved = []
        for i, s in enumerate(t.penalties):
            j = next((k for k, q in enumerate(t.queue) if not q.ten), None) if not s.active else None
            if j is not None:
                p = t.penalties[i] = t.queue.pop(j)
                o = (over or {}).get(i, 0.0)
                p.remaining = max(self._align(p.remaining, self._last_elapsed + o) + o,
                                  self._to_next_second())    # (a stall longer than the penalty: its last second)
                moved.append(i)
        self._seat_tens(t)           # the lamps that freed
        return moved

    # ---- autosave -------------------------------------------------------
    def is_pristine(self) -> bool:
        """True for an untouched fresh game (nothing worth saving)."""
        with self.lock:
            def untouched(t: Team) -> bool:
                return (t.score == 0 and t.misconduct_remaining == 0 and not t.ten_min_manual
                        and t.timeouts_used == 0 and not t.queue and not t.active_penalties())
            return (self.period == 1 and self.phase == "game" and not self.clock.running
                    and self.clock.elapsed() == 0 and not self.intermission.active and not self.timeout.active
                    and untouched(self.home) and untouched(self.guest))

    def export_state(self) -> dict:
        """Everything needed to resume the game after a restart. A running clock is saved as stopped."""
        def seqs(t: Team) -> dict:
            """The order of entry of the team's 10s (ids are not saved): a load keeps which 10 of a call serves first."""
            ids = [t.mis_meta[i].get("mid") for i in range(2) if t.misconducts[i] > 0]
            ids += [q.pid for q in t.queue if q.ten and q.active]
            return {pid: k for k, pid in enumerate(sorted(x for x in ids if x is not None))}

        def pen(p: Penalty, order: dict) -> dict:
            return {"number": p.number, "remaining": p.remaining, "length": p.length, "hold": p.hold,
                    "follow": p.follow, "name": p.name, "chain": p.chain, "at": p.at, "period": p.period,
                    "stop": p.stop,                     # the stoppage of every penalty: a resume pairs like before (#387)
                    **({"auto": True} if p.auto else {}),    # auto-marked half of an equal pair (#387)
                    **({"ten": True, "started": p.started, "seq": order.get(p.pid), "t0": p.t0, "t0_period": p.t0_period}
                       if p.ten else {})}

        def team(t: Team) -> dict:
            order = seqs(t)
            return {"score": t.score, "misconducts": list(t.misconducts),
                    "mis_meta": [{**{k: v for k, v in m.items() if k != "mid"}, "seq": order.get(m.get("mid"))} for m in t.mis_meta],
                    "ten_min_manual": t.ten_min_manual, "timeouts_used": t.timeouts_used, "color": t.color,
                    "penalties": [pen(p, order) for p in t.penalties], "queue": [pen(p, order) for p in t.queue],
                    "lamp_gap": list(t.lamp_gap)}

        with self.lock:
            now = time.monotonic()
            # the saved clock and the saved penalties are of one instant: the last tick's (at most one step old). No
            # catch-up here: moving the penalties outside tick() would skip the shift horn of that window.
            saved_elapsed = self._last_elapsed if self.clock.running else self.clock.elapsed(now)
            return {
                "version": 1,
                "preset": self.preset.key,
                "settings": {"periods": self.periods, "period_length": self.clock.period_length,
                             "count_down": self.clock.count_down, "intermission_s": self.intermission_s,
                             "timeouts_per_team": self.timeouts_per_team, "timeout_s": self.timeout_s,
                             "tenths_last_minute": self.tenths_last_minute},
                "horns": vars(self.horns).copy(),
                "clock_elapsed": saved_elapsed,
                "clock_starts": self.clock.starts,      # the stoppage count: an entry after a resume is in the same one (#387)
                "period": self.period,
                "phase": self.phase,
                "auto_release": self.auto_release,
                "intermission_remaining": self.intermission.remaining(now) if self.intermission.active else None,
                "intermission_resumes": self.intermission_resumes and self.phase == "intermission",
                "overtime": {"active": self.overtime_active, "sudden_death": self.overtime_sudden_death,
                             "minutes": self.overtime_minutes, "regular_length": self._regular_length},
                "shootout": {"active": self.shootout_active, "order": list(self.shootout_order),
                             "home": list(self.shootout_attempts["home"]),
                             "guest": list(self.shootout_attempts["guest"]), "winner": self.shootout_winner},
                "final": {"reason": self.final_reason, "overtime": self._final_overtime,
                          "goal": dict(self._sd_goal) if self._sd_goal else None},
                "pregame": {"active": self.pregame_active, "mode": self._pregame_mode,
                            "auto": warmup.to_dict(self.sequence) if self.sequence_on else None, "horned": list(self._horned),
                            "length": self.pregame_cd.length, "remaining": self.pregame_cd.remaining(now),
                            "done": self.pregame_cd.done},
                "prestart": {"time": self.prestart_time, "faceoff_at": self.faceoff_at},
                "home": team(self.home),
                "guest": team(self.guest),
            }

    def import_state(self, d: dict) -> None:
        """Load a dict from export_state. The clock comes back stopped."""
        def whole(v: object) -> int | None:      # a chain id, a game second or a period (an int; else None)
            return v if isinstance(v, int) and not isinstance(v, bool) else None

        def began(x: dict) -> tuple[float | None, int | None]:
            """A 10's saved start (game time, period); (None, None) for an older save: _seat_tens works it out."""
            t0, per = x.get("t0"), whole(x.get("t0_period"))
            ok = isinstance(t0, (int, float)) and not isinstance(t0, bool) and math.isfinite(t0) and per is not None
            return (float(t0), per) if ok else (None, None)

        def pen(x: dict) -> Penalty:
            per = whole(x.get("period"))
            if per is None and x.get("ten"):    # an older save without the period of a reserve 10's entry: the save's period,
                per = int(d["period"])          # so it never ranks ahead of a lamp 10 (a missing period would sort first)
            return Penalty(x.get("number"), float(x["remaining"]), float(x["length"]), bool(x.get("hold", False)),
                           float(x.get("follow", 0.0)), str(x.get("name", "")), whole(x.get("chain")),
                           ten=bool(x.get("ten", False)), started=bool(x.get("started", False)), at=whole(x.get("at")),
                           period=per, t0=began(x)[0], t0_period=began(x)[1], stop=whole(x.get("stop")),
                           auto=bool(x.get("auto", False)) and bool(x.get("hold", False)))   # (a "counts" of v1.9.7 is ignored, #422)

        def team(x: dict, side: str) -> Team:
            try:
                color = valid_color(x.get("color"))
            except ValueError:      # an older save, or anything unexpected: the side's default
                color = DEFAULT_TEAM_COLORS[side]
            slots = [pen(p) for p in x["penalties"]][:2]
            slots += [Penalty() for _ in range(2 - len(slots))]
            mis = [float(v) for v in x.get("misconducts", [x.get("misconduct_remaining", 0), 0])][:2]
            mis += [0.0] * (2 - len(mis))
            raw = list(x.get("mis_meta", []))[:2]
            raw += [{} for _ in range(2 - len(raw))]
            t = Team(int(x["score"]), mis, bool(x.get("ten_min_manual", False)),
                     int(x.get("timeouts_used", 0)), slots, [pen(p) for p in x.get("queue", [])],
                     [Team.blank_meta(), Team.blank_meta()], color)
            saved_gap = x.get("lamp_gap")     # (#249; older save: none; anything but a list counts as no gap)
            gaps = list(saved_gap) if isinstance(saved_gap, (list, tuple)) else []
            t.lamp_gap = [gap(v) for v in [*gaps[:2], 0.0, 0.0][:2]]
            for i, m in enumerate(raw):
                meta = {k: m[k] for k in ("number", "name", "length") if k in m}
                per = whole(m.get("period"))
                if per is None and mis[i] > 0:      # an older save: as for a 10 of the reserve list (``pen``, #211), so a
                    per = int(d["period"])          # waiting 10 keeps its rank when it leaves the lamp and is saved again
                t.mis_meta[i] = {**Team.blank_meta(), **meta, "chain": whole(m.get("chain")), "at": whole(m.get("at")),
                                 "period": per, "t0": began(m)[0], "t0_period": began(m)[1]}
                if "started" in m:
                    t.mis_meta[i]["started"] = bool(m["started"])
                elif "wait" in m:                               # save from before 2+10 chaining had "started"
                    t.mis_meta[i]["started"] = not m["wait"]
                else:
                    t.mis_meta[i]["started"] = 0 < mis[i] < float(t.mis_meta[i]["length"] or 0)
            # the 10s get their ids in their saved order of entry (two 10s of one call serve in that order, #203)
            tens: list[tuple[int, int, int | Penalty]] = [
                (seq(raw[i].get("seq"), 1000 + i), 0, i) for i in range(2) if mis[i] > 0]
            tens += [(seq(xq.get("seq"), 2000 + k), 1, q) for k, (xq, q) in enumerate(zip(x.get("queue", []), t.queue)) if q.ten]
            for _, _, ref in sorted(tens, key=lambda e: e[:2]):
                self._base_seq += 1
                if isinstance(ref, int):
                    t.mis_meta[ref]["mid"] = (0, self._base_seq)
                else:
                    ref.pid = (0, self._base_seq)
            return t

        def seq(v: object, default: int) -> int:
            return v if isinstance(v, int) and not isinstance(v, bool) else default

        def gap(v: object) -> float:
            """A lamp's dark gap (#249): 0 to LAMP_GAP_S seconds; anything else is no gap."""
            ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            return min(LAMP_GAP_S, max(0.0, float(v))) if ok else 0.0

        with self.lock:
            s = d["settings"]
            self.preset = self.find_preset(d["preset"]) or PRESETS[DEFAULT_PRESET]
            self.clock = GameClock(float(s["period_length"]), bool(s["count_down"]))
            self.periods = int(s["periods"])
            self.intermission_s = float(s["intermission_s"])
            self.timeouts_per_team = int(s["timeouts_per_team"])
            self.timeout_s = int(s["timeout_s"])
            self.tenths_last_minute = bool(s.get("tenths_last_minute", True))   # saves from before #259: on
            self.horns.intermission_warning = self.preset.intermission_warning_s > 0      # a save without them: the restored mode's own
            self.horns.intermission_warning_s = self.preset.intermission_warning_s or WARNING_DEFAULT_S
            for k, v in d.get("horns", {}).items():
                if hasattr(self.horns, k):
                    setattr(self.horns, k, v)
            self.clock.set_elapsed(float(d["clock_elapsed"]))
            self._last_elapsed = self.clock.elapsed()
            self.period = int(d["period"])
            self.phase = d["phase"]
            self.auto_release = bool(d.get("auto_release", True))
            self.home, self.guest = team(d["home"], "home"), team(d["guest"], "guest")
            self.intermission_resumes = d.get("intermission_resumes") is True and self.phase == "intermission"
            self.intermission.cancel()
            if d.get("intermission_remaining"):
                self.intermission.start(float(d["intermission_remaining"]))
            self.timeout.cancel()
            self.timeout_team = None
            self.last_release = None
            ot, so = d.get("overtime") or {}, d.get("shootout") or {}
            self.overtime_active = bool(ot.get("active", False))
            self.overtime_sudden_death = bool(ot.get("sudden_death", False))
            self.overtime_minutes = float(ot.get("minutes", 0.0))
            reg = ot.get("regular_length")
            self._regular_length = float(reg) if reg is not None else None
            self.shootout_active = bool(so.get("active", False))
            self.shootout_attempts = {"home": [bool(v) for v in so.get("home", [])],
                                      "guest": [bool(v) for v in so.get("guest", [])]}
            self.shootout_order = [t for t in so.get("order", []) if t in ("home", "guest")]
            self.shootout_winner = so.get("winner") if so.get("winner") in ("home", "guest") else None
            self._import_final(d.get("final") or {})
            self.final_at = -math.inf          # after a restart the final time was long visible: postgame at once
            self._import_pregame(d.get("pregame"))
            ps = d.get("prestart") if isinstance(d.get("prestart"), dict) else {}
            self.prestart_time = ps.get("time") is not False
            fo = ps.get("faceoff_at")
            self.faceoff_at = float(fo) if isinstance(fo, (int, float)) and not isinstance(fo, bool) and fo > 0 else None
            self._end_horned = self.phase != "game"
            chains = [p.chain for t in (self.home, self.guest) for p in [*t.penalties, *t.queue] if p.chain is not None]
            chains += [m["chain"] for t in (self.home, self.guest) for m in t.mis_meta if m["chain"] is not None]
            self._chain_seq = max([self._chain_seq, *chains])
            self._rephase()
            self._give_ids()            # (before the 10s are placed: two waiting 10s of one call keep their order)
            for t in (self.home, self.guest):
                self._seat_tens(t)      # (a save keeps the lamps as they were; this only puts the 10s in the one order)
            starts = whole(d.get("clock_starts"))
            if starts is not None and starts >= 0:
                self.clock.starts = starts      # the saved stoppage: a resume changes no pairing (#387)
            else:                               # a save from before it: a later entry is never in a saved stoppage
                stops = [p.stop for t in (self.home, self.guest) for p in [*t.penalties, *t.queue] if p.stop is not None]
                self.clock.starts = max(stops, default=-1) + 1
            self._rebase()              # the saved state is the checkpoint (the autosave format is unchanged)
            self.touch()

    def _import_pregame(self, pg: object) -> None:
        """A save from before the pregame (no key) of an untouched game comes back as the pregame in clock mode (the
        board showed the time of day before the update); one of a game under way, or anything unexpected, has no
        pregame. The countdown comes back paused at its saved time, like the game clock comes back stopped; one that runs by
        itself (#420) comes back as its plan and so goes on with the time of day."""
        self._pregame, self._pregame_mode = False, "clock"
        self.sequence, self._seq_seen = None, None
        self.pregame_cd.reset(DEFAULT_PREGAME_MINUTES * 60)
        if pg is None and self.is_pristine():
            self._pregame = True
            return
        if isinstance(pg, dict) and isinstance(pg.get("horned"), list):      # (what sounded in this process stays known)
            self._horned = tuple(sorted({*self._horned, *map(float, filter(warmup.instant, pg["horned"]))}))[-HORNED_KEPT:]
        if not isinstance(pg, dict) or not pg.get("active"):
            return
        try:
            length = min(float(MAX_PREGAME_S), max(1.0, float(pg.get("length", DEFAULT_PREGAME_MINUTES * 60))))
            left = float(pg.get("remaining", length))
        except (TypeError, ValueError):
            return
        self._pregame = True
        self._pregame_mode = pg.get("mode") if pg.get("mode") in PREGAME_MODES else "clock"
        self.sequence = warmup.from_dict(pg.get("auto"))
        self.pregame_cd.restore(length, left, bool(pg.get("done", False)))

    def _import_final(self, f: dict) -> None:
        """An older save without it, or anything unexpected: no reason, so nothing can be reopened."""
        reason = f.get("reason") if self.phase == "final" and f.get("reason") in FINAL_REASONS else None
        goal = f.get("goal")
        sd_goal = None
        if reason == "sudden_death" and isinstance(goal, dict) and goal.get("team") in ("home", "guest"):
            try:
                sd_goal = {"team": goal["team"], "score": int(goal["score"]), "elapsed": float(goal["elapsed"])}
            except (KeyError, TypeError, ValueError):
                sd_goal = None
        self.final_reason, self._final_overtime, self._sd_goal = None, False, None
        if reason is not None:
            self._finish(reason, overtime=bool(f.get("overtime", False)), goal=sd_goal)

    # ---- time -----------------------------------------------------------
    def tick(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        with self.lock:
            self.tick_at = now             # the instant the penalties are brought up to (readers snapshot at it)
            elapsed = self.clock.elapsed(now)
            delta = elapsed - self._last_elapsed
            prev = self._last_elapsed
            if delta > 0:
                self._play(prev, elapsed)     # expiry by expiry: a loop stall is as exact as a clock set (#71)
                if delta <= MANUAL_JUMP_S:
                    self._shift_horn(prev, elapsed)
                else:
                    log.warning("loop stall: game clock moved %.1f s in one tick, penalties caught up", delta)
            self._last_elapsed = elapsed
            if self.clock.running and self.clock.expired(now):
                self.end_period(now)   # sounds the end horn
            if self.intermission.active and self.intermission.remaining(now) <= 0:
                self.intermission.cancel()
                if self.horns.intermission_end:
                    self.horn("short", "intermission_end")      # one blast at the end of a break (#424)
                self.touch()
            elif self.intermission.active:
                self._intermission_warning(now)
            if self.timeout.active and self.timeout.remaining(now) <= 0:
                self.timeout.cancel()
                self.timeout_team = None
                if self.horns.timeout_end:
                    self.horn("short", "timeout_end")
                self.touch()
            cd = self.pregame_cd
            if cd.running and cd.remaining(now) <= 0:
                # warm-up over: the automatic horn once (done is terminal until reset), the board shows the game's
                # starting time. Game time, periods, penalties and timeouts are not touched.
                cd.expire()
                self.horn("end", "pregame_end")
                self.touch()
            self._sequence_tick()

    def _intermission_warning(self, now: float) -> None:
        """The warning horn of an intermission (#253): once, WARNING seconds before it ends. Never in multi-field mode, in a
        manual break inside a period, or when the intermission is not longer than the warning (it would sound at its start).
        A late tick (a stall past the moment) drops it: a late horn is worse than none. The flag lives in the countdown, a
        restore starts a new countdown with what is left, so a restart never replays a warning that already sounded."""
        cd, ws = self.intermission, self.horns.intermission_warning_s
        if cd.warned or cd.remaining(now) > ws:
            return
        cd.warned = True
        if (self.horns.intermission_warning and ws > 0 and cd.length > ws and self.phase == "intermission"
                and not self.intermission_resumes and not self.game_events_locked()
                and cd.remaining(now) > ws - WARNING_LATE_S):
            self.horn("warn", "intermission_warning")
            self.touch()

    def _advance_penalties(self, dt: float, prev: float, elapsed: float) -> None:
        """Run the penalties on from game time ``prev`` to ``elapsed`` (= self._last_elapsed). Every value is taken in
        the clock's phase at ``prev`` (a no-op for an aligned value) and snapped to the phase at ``elapsed``, so all
        penalty times stay locked to the clock and expire at a clock instant; what starts in this tick (2+2 follow-up,
        a queued penalty, a 10 whose minor ended) starts at that instant."""
        for team in (self.home, self.guest):
            changed = False
            blocked = [team.mis_blocked(i) for i in range(2)]
            blocked_q = [q.ten and team.ten_blocked(q) for q in team.queue]
            over: dict[int, float] = {}                # slot -> game seconds the tick ran past its expiry (<= 0)
            ended: list[tuple[int | None, int | None, float]] = []     # (number, chain, overshoot) of what ended
            for i, g in enumerate(team.lamp_gap):      # a dark lamp after an expiry (#249): free again at the gap's end
                if g > 0:
                    left = self._snap(self._align(g, prev) - dt, elapsed)
                    team.lamp_gap[i] = left if left > EPS else 0.0
                    changed = changed or left <= EPS
            for k, p in enumerate(team.penalties):
                if p.active:
                    left = self._snap(self._align(p.remaining, prev) - dt, elapsed)
                    if left > EPS:
                        p.remaining = left
                        continue
                    number, chain = p.number, p.chain
                    p.end()
                    changed = True
                    if p.active:                       # 2+2: the second minor runs from the expiry of the first
                        rest = self._snap(p.remaining + min(left, 0.0), elapsed)
                        if rest > EPS:
                            p.remaining = rest
                        else:                          # (a loop stall longer than the second minor)
                            p.clear()
                            over[k] = rest
                            ended.append((number, chain, rest))
                    else:
                        over[k] = min(left, 0.0)
                        ended.append((number, chain, over[k]))
            # the 10s: first the ones that counted in this tick (one that ends frees the next 10 of its call), then the
            # ones that waited and are free now: they begin at the expiry of the last penalty of their call that ended
            begin: list[tuple[int | None, Penalty | None]] = []
            for i in range(2):
                m = team.misconducts[i]
                if m <= 0:
                    continue
                meta = team.mis_meta[i]
                if blocked[i]:
                    begin.append((i, None))
                    continue
                meta["started"] = True
                left = self._snap(self._align(m, prev) - dt, elapsed)
                if left > EPS:
                    team.misconducts[i] = left
                else:
                    ended.append((meta["number"], meta.get("chain"), min(left, 0.0)))
                    team.clear_misconduct(i)
                    gap = self._snap(LAMP_GAP_S + min(left, 0.0), elapsed)    # dark from its expiry on (#249)
                    team.lamp_gap[i] = gap if gap > EPS else 0.0
                    changed = True
            kept = []
            for q, was_blocked in zip(list(team.queue), blocked_q):
                if q.ten and q.active:
                    if was_blocked:
                        begin.append((None, q))
                    else:
                        q.started = True
                        left = self._snap(self._align(q.remaining, prev) - dt, elapsed)
                        if left <= EPS:
                            ended.append((q.number, q.chain, min(left, 0.0)))
                            changed = True
                            continue
                        q.remaining = left
                kept.append(q)
            team.queue = kept
            gone: list[Penalty] = []
            for i, q in begin:
                if (q is None and team.mis_waiting(i)) or (q is not None and team.ten_blocked(q)):
                    continue                                         # its call still has time to serve
                chain = team.mis_meta[i].get("chain") if q is None else q.chain
                o = max((v for (_, ec, v) in ended if chain is not None and ec == chain), default=0.0)
                m = team.misconducts[i] if q is None else q.remaining
                left = self._snap(self._align(m, elapsed + o) + o, elapsed)
                if q is None:
                    team.mis_meta[i]["started"], team.mis_meta[i]["t0"] = True, elapsed + o
                    team.mis_meta[i]["t0_period"] = self.period
                    if left > EPS:
                        team.misconducts[i] = left
                    else:
                        team.clear_misconduct(i)
                        changed = True
                else:
                    q.started, q.t0, q.t0_period = True, elapsed + o, self.period
                    if left > EPS:
                        q.remaining = left
                    else:
                        gone.append(q)
                        changed = True
            if gone:
                team.queue = [q for q in team.queue if not any(q is g for g in gone)]
            if changed:
                self._pull_queue(team, over)
                self.touch()

    def _shift_horn(self, prev: float, elapsed: float) -> None:
        if not self.horns.shift_enabled:
            return
        iv = self.horns.shift_interval_s
        if elapsed >= self.clock.period_length:
            return  # period end horn wins
        if int(elapsed // iv) > int(prev // iv):
            self.horn("short", "shift")

    def remaining(self, now: float | None = None) -> float:
        """Time left in the period, whatever the counting direction."""
        return self.clock.period_length - self.clock.elapsed(now)

    def tenths_active(self, rem: float | None = None) -> bool:
        """The board shows the remaining time ``rem`` (default: now) as seconds, tenths and hundredths (#259): the
        last-minute option is on and less than a minute of the period is left, in either counting direction (a
        counting-up clock switches from 19:00 to 59:99 in a 20-minute period). Also at 0 (the period is over: the
        board stays at 0:00)."""
        if rem is None:
            rem = self.remaining()
        return self.tenths_last_minute and rem < LAST_MINUTE_S

    # ---- output ---------------------------------------------------------
    def snapshot(self, now: float | None = None) -> dict:
        """``now``: the instant of the last tick (the engine passes it), so the clock and the penalty times shown
        together are of the same game time."""
        with self.lock:
            now = time.monotonic() if now is None else now
            secs = self.clock.display_seconds(now)
            rem = self.remaining(now)
            # the panel mirrors the board: the time left with hundredths, also counting up; a period that is over reads
            # 00:00 (the board's 0:00) in both directions
            board_rem = self.tenths_active(rem)
            tenths = board_rem and rem > 0
            return {
                "preset": self.preset.key,
                "phase": self.phase,
                "final_reason": self.final_reason if self.phase == "final" else None,
                "reopens": self.reopens,
                "clock": {
                    "seconds": round(secs, 1),
                    "elapsed": round(self.clock.elapsed(now), 1),
                    "elapsed_exact": self.clock.elapsed(now),   # not rounded: whole seconds are cut from this one (#211)
                    "remaining": math.floor(max(rem, 0.0) * 1000 + 1e-6) / 1000,    # the time left, rounded down to the millisecond (#423)
                    "display": (fmt_last_minute(rem) if tenths else fmt_clock(0) if board_rem
                                else fmt_clock(self.clock.shown(secs))),
                    "tenths_last_minute": self.tenths_last_minute,
                    "tenths_active": tenths,
                    "running": self.clock.running,
                    "count_down": self.clock.count_down,
                    "period_length": self.clock.period_length,
                },
                "period": self.period,
                "periods": self.periods,
                "pristine": self.is_pristine(),      # the panel's "untouched game" (Zurück ins Pregame, no reset question)
                "intermission": {"active": self.intermission.active,
                                 "remaining": round(self.intermission.remaining(now), 1),
                                 "display": fmt_clock(math.ceil(self.intermission.remaining(now))),
                                 "length": self.intermission_s,
                                 "resumes": self.intermission_resumes and self.phase == "intermission"},
                "timeout": {"active": self.timeout.active, "team": self.timeout_team,
                            "remaining": math.ceil(self.timeout.remaining(now)), "length": self.timeout_s,
                            "per_team": self.timeouts_per_team},
                "horns": vars(self.horns).copy(),
                "auto_release": self.auto_release,
                "last_release": self._release_info() if self.last_release else None,
                "overtime": {"active": self.overtime_active, "sudden_death": self.overtime_active and self.overtime_sudden_death,
                             "minutes": self.overtime_minutes if self.overtime_active else 0,
                             "default_minutes": self.preset.overtime_minutes},
                "shootout": {"active": self.shootout_active, "home": list(self.shootout_attempts["home"]),
                             "guest": list(self.shootout_attempts["guest"]), "winner": self.shootout_winner},
                "pregame": self._pregame_dict(now),
                "prestart": {"active": self.prestart_active, "time": self.prestart_time,
                             "faceoff_at": None if self.faceoff_at is None else int(self.faceoff_at * 1000)},
                "postgame": {"active": self.phase == "final", "forced": self.postgame_clock_forced,
                             "pending": self.decision_pending},
                "tied": self.home.score == self.guest.score,
                "powerplay": self._powerplay(),
                "home": self._team_dict(self.home, self.clock.running),
                "guest": self._team_dict(self.guest, self.clock.running),
            }

    def _pregame_dict(self, now: float) -> dict:
        """``countdown`` is the one that runs: the countdown by hand or the one of ``auto`` (#420: the phase and the instants of
        the plan in epoch ms, None while nothing runs by itself)."""
        cd, p, (ph, rem) = self.pregame_cd, self.sequence if self.sequence_on else None, self.sequence_now()
        st, length = "running" if ph in warmup.RUNNING else "done", 0.0
        if ph in (None, "before"):
            st, rem, length = cd.state(now), cd.remaining(now), cd.length
        else:
            length = warmup.length(p, ph)
        auto = p and {"phase": ph, "opens_at": int(p.opens * 1000), "horn_at": int(p.horn * 1000), "start_at": int(p.start * 1000),
                      "shows_start_at": int((p.start - warmup.START_SHOWN_S) * 1000)}
        return {"active": self.pregame_active, "mode": "clock" if p and ph in (None, "before") else "countdown" if p else self._pregame_mode,
                "minutes": max(1, math.ceil(cd.length / 60)), "auto": auto,
                "countdown": {"state": st, "kind": "start" if ph in ("start", "over") else "warmup",
                              "remaining": round(rem, 1), "length": length, "display": fmt_clock(math.ceil(rem - EPS))}}

    def _powerplay(self) -> dict:
        """Read-only strength on ice (as hockey-online's chip). Skaters = 5 minus the counting penalties (a held
        penalty, a coincidental pair included (#422), and the 10-minute misconducts do not reduce the team), never below 3. ``next_change_s`` is when the
        strength of either team next changes (None at even strength or when no running penalty will change it): the
        running penalties are played forward with their 2+2 follow-ups and the queue, so an expiry that changes nothing
        (a second minor takes over, a held penalty ends) is skipped. A goal that releases a minor is not predicted."""
        sk = {n: max(3, 5 - t.strength_penalties()) for n, t in (("home", self.home), ("guest", self.guest))}
        adv = "home" if sk["home"] > sk["guest"] else "guest" if sk["guest"] > sk["home"] else None
        nxt = None
        if adv:
            times = [x for x in (self._strength_change_in(self.home), self._strength_change_in(self.guest)) if x is not None]
            nxt = round(min(times), 1) if times else None
        return {"home_skaters": sk["home"], "guest_skaters": sk["guest"], "advantage": adv, "next_change_s": nxt}

    @staticmethod
    def _strength_change_in(team: Team) -> float | None:
        """Seconds until the skater count of ``team`` first differs from now, played forward on game time."""
        slots = [[p.remaining, p.follow, p.hold] for p in team.penalties]   # [left, follow, not counting]
        queue = [[p.remaining, p.follow, p.hold] for p in team.queue if not p.ten]   # (left 0 = free)
        counting = lambda: sum(1 for r, _, h in slots if r > 0 and not h)
        now_count, t = counting(), 0.0
        while any(r > 0 for r, _, _ in slots):
            dt = min(r for r, _, _ in slots if r > 0)
            t += dt
            for sl in slots:
                if sl[0] > 0:
                    sl[0] = max(0.0, sl[0] - dt)
                    if sl[0] <= 1e-9:
                        sl[0] = 0.0
                        if sl[1] > 0:
                            sl[0], sl[1] = sl[1], 0.0                              # 2+2: the second minor takes over
            for sl in slots:
                if sl[0] <= 0 and queue:
                    sl[:] = queue.pop(0)
            if max(3, 5 - counting()) != max(3, 5 - now_count):
                return t
        return None

    @staticmethod
    def _team_dict(team: Team, running: bool = False) -> dict:
        return {
            "score": team.score,
            "color": team.color,
            "ten_min": team.ten_min,
            "misconduct_remaining": tenth_up(team.misconduct_remaining),
            "misconducts": [tenth_up(m) for m in team.misconducts],
            # per lamp: ``lamp`` its misconduct runs, ``lit`` the lamp as the board shows it at this instant (blink phase),
            # ``blink`` in its last 10 s, ``gap`` seconds the lamp stays dark after an expiry (#249)
            "misconduct_rows": [{"number": team.mis_meta[i]["number"], "name": team.mis_meta[i]["name"],
                                 "remaining": tenth_up(team.misconducts[i]), "length": team.mis_meta[i]["length"],
                                 "waiting": team.mis_waiting(i), "lamp": team.lamp(i), "lit": team.lamp_lit(i, running),
                                 "blink": team.lamp_blinks(i), "gap": tenth_up(team.lamp_gap[i])} for i in range(2)],
            "timeouts_used": team.timeouts_used,
            "queued": len(team.queue),
            # read-only, derived from team.queue in queue order (#121): the waiting penalties for the reserve row
            "queued_penalties": [{"number": p.number, "remaining": tenth_up(p.remaining), "length": p.length,
                                  "follow": p.follow, "hold": p.hold, "name": p.name, "misconduct": p.ten,
                                  "waiting": team.ten_blocked(p) if p.ten else True,
                                  "pid": list(p.pid) if p.pid is not None else None} for p in team.queue],
            "penalties": [{"number": p.number, "remaining": tenth_up(p.remaining), "length": p.length,
                           "hold": p.hold, "follow": p.follow, "name": p.name,
                           "display": penalty_display(p.remaining)} for p in team.penalties],
        }
