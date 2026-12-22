"""What the relay learns from the game clock: period start and end (journal entries) and the clock anchor.

The relay samples the scoreboard itself (``read_clock``, a short read under ``board.lock``, on the relay's own thread)
and diffs the samples (``ClockTracker``). State-based detection survives coalesced changes: a period counts as started
once its clock ran or moved, as ended once the game left it for an intermission at the period end or the final. The
engine is never called back and never waits for the relay.

Game seconds count up over all periods, as hockey-online counts them: ``(period - 1) * regular length + elapsed``;
an overtime starts after ``periods * regular length``.

With the P1 journal attached (``HoRelay.attach_journal``) the journal's ``period.start``/``period.end`` entries are what
goes out, with the journal's ids, and the journal's epoch is the relay epoch: the period and new-game events of this
tracker are dropped, only the anchor part stays. Without a journal (the relay's own tests) the tracker still produces
the period entries and the new game.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from .protocol import MAX_GS, MAX_GS_MS, MAX_PERIOD

SET_TOLERANCE_MS = 300       # a running clock that moved this far from its projection was set
STOPPED_TOLERANCE_MS = 100   # a stopped clock that moved this far was set


@dataclass(frozen=True)
class ClockSample:
    mono: float                 # time.monotonic() of the read
    period: int
    periods: int
    phase: str                  # game | intermission | shootout | final
    running: bool
    elapsed: float              # seconds in this period
    length: float               # this period's length (an overtime's own)
    regular_length: float       # the regular period length
    overtime: bool
    pregame: bool
    resumes: bool               # a manual intermission inside a period (Start resumes it)
    final_reason: str | None
    game: int | None = None     # the number of the game at the read (#419, journal.py ``number_on_card``); None without a journal
    local: bool = False         # a practice is on the board (#441): its clock is nobody's but the panel's

    @property
    def base_s(self) -> float:
        """Game seconds before this period."""
        if self.period <= self.periods:
            return (self.period - 1) * self.regular_length
        return self.periods * self.regular_length + (self.period - self.periods - 1) * self.length

    @property
    def gs_ms(self) -> int:
        return max(0, min(MAX_GS_MS, int(round((self.base_s + self.elapsed) * 1000))))

    @property
    def at_end(self) -> bool:
        return self.elapsed >= self.length - 1e-6


def read_clock(board, mono: float | None = None, journal=None) -> ClockSample:
    """One consistent read of the scoreboard (stadionuhr/state.py Scoreboard), with the number of the game it shows when the
    ``journal`` is given: a new game changes both under the same lock (journal.py ``attach``)."""
    with board.lock:
        now = time.monotonic() if mono is None else mono
        clock = board.clock
        regular = getattr(board, "_regular_length", None)
        return ClockSample(mono=now, period=int(board.period), periods=int(board.periods), phase=board.phase,
                           running=bool(clock.running), elapsed=float(clock.elapsed(now)),
                           length=float(clock.period_length),
                           regular_length=float(regular if regular is not None else clock.period_length),
                           overtime=bool(board.overtime_active), pregame=bool(board.pregame_active),
                           resumes=bool(board.intermission_resumes),
                           final_reason=board.final_reason if board.phase == "final" else None,
                           game=None if journal is None else journal.number_on_card(),
                           local=journal is not None and journal.local)


def _gs(seconds: float) -> int:
    return max(0, min(MAX_GS, int(round(seconds))))


@dataclass(frozen=True)
class PeriodEvent:
    type: str        # period.start | period.end
    period: int
    gs: int


@dataclass(frozen=True)
class AnchorEvent:
    running: bool
    gs_ms: int
    mono: float      # the instant gs_ms describes
    stopped: bool    # this change stopped the clock (lastStop moves)


@dataclass(frozen=True)
class NewGame:
    """The game went back to a fresh start (reset, new game): a new journal epoch."""


class ClockTracker:
    def __init__(self, state: dict | None = None):
        st = state or {}
        self.period = int(st.get("period", 0))
        self.started = bool(st.get("started", False))
        self.ended = bool(st.get("ended", False))
        self._last: ClockSample | None = None

    def state(self) -> dict:
        return {"period": self.period, "started": self.started, "ended": self.ended}

    def adopt(self, s: ClockSample) -> None:
        """Paired in the middle of a game: the current period counts as started (and ended) as it stands, so nothing
        that happened before the link is sent. The scorekeeper has those already."""
        ended = self._ended(s)
        self.period = s.period
        self.ended = ended
        self.started = ended or s.phase in ("intermission", "shootout", "final") or (
            s.phase == "game" and not s.pregame and (s.running or s.elapsed > 0))

    @staticmethod
    def _ended(s: ClockSample) -> bool:
        return (s.phase == "intermission" and not s.resumes and s.at_end) or (
            s.phase == "final" and s.final_reason is not None)

    def feed(self, s: ClockSample) -> list:
        out: list = []
        last, self._last = self._last, s
        self._periods(last, s, out)
        a = self._anchor(last, s)
        if a is not None:
            out.append(a)
        return out

    # ---- period start and end ---------------------------------------------------------------------------------------
    def _periods(self, last: ClockSample | None, s: ClockSample, out: list) -> None:
        if s.pregame and (self.started or self.period > 1):
            # a fresh game (reset, new game, "Zurück ins Pregame"): a new journal epoch. A corrected period number
            # or clock is no new game.
            out.append(NewGame())
            self.period, self.started, self.ended = s.period, False, False
        if s.period != self.period:
            if (self.started and not self.ended and s.period == self.period + 1 and last is not None
                    and last.period == self.period):
                # the next period came between two samples (end and start at once): the old one ended at its length
                out.append(PeriodEvent("period.end", self.period, _gs(last.base_s + last.length)))
            # a period changed by "set period" in another way: an unended old one is not ended by guessing
            self.period, self.started, self.ended = s.period, False, False
        if not 1 <= s.period <= MAX_PERIOD:
            return
        ended_now = self._ended(s)
        if not self.started and not s.pregame and (
                (s.phase == "game" and (s.running or s.elapsed > 0)) or (ended_now and s.elapsed > 0)):
            self.started = True
            # the clock started at most one sample (100 ms) ago: the whole second it showed then; a period that ran
            # out between two samples started at its beginning
            out.append(PeriodEvent("period.start", s.period, _gs(math.floor(s.base_s + (0 if ended_now else s.elapsed)
                                                                             + 1e-6))))
        if self.started and not self.ended and ended_now:
            self.ended = True
            out.append(PeriodEvent("period.end", s.period, _gs(s.base_s + s.elapsed)))
        elif self.ended and s.phase == "game" and not ended_now:
            self.ended = False   # "Drittelende rückgängig": a later end is sent again (P2a has no period.reopen)

    # ---- anchor -----------------------------------------------------------------------------------------------------
    @staticmethod
    def _anchor(last: ClockSample | None, s: ClockSample) -> AnchorEvent | None:
        if last is None:
            return AnchorEvent(s.running, s.gs_ms, s.mono, stopped=False)
        if s.running != last.running:
            return AnchorEvent(s.running, s.gs_ms, s.mono, stopped=last.running and not s.running)
        if s.period != last.period:
            return AnchorEvent(s.running, s.gs_ms, s.mono, stopped=False)
        if not s.running:
            moved = abs(s.gs_ms - last.gs_ms) >= STOPPED_TOLERANCE_MS
        elif s.at_end or last.at_end:
            moved = False   # an expired clock still "runs" until the tick ends the period: no set
        else:
            projected = last.gs_ms + (s.mono - last.mono) * 1000
            moved = abs(s.gs_ms - projected) > SET_TOLERANCE_MS
        return AnchorEvent(s.running, s.gs_ms, s.mono, stopped=False) if moved else None
