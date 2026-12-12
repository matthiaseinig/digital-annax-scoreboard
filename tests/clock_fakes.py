"""The board's time in tests that tick with their own ``now`` (#363).

Most penalty tests drive the board with ``clock.start(now=...)`` and ``tick(now=...)`` and never touch the host's clock.
Since #355 a game event (a penalty, a goal) stops the running game clock at ``time.monotonic()``, the host's real
uptime, which then mixes with the test's own instants: on a host that has been up for days the clock looked run out and
was not stopped (the tests passed), on a freshly booted CI guest it was stopped at the guest's uptime (the tests failed).

``board_time`` replaces the ``time`` of stadionuhr.state with a clock that stands at the latest instant the test gave
the board (a tick, a clock start or stop), so a game event happens at the test's own time on every host.

``faceoff_after_event`` (a fixture) adds the faceoff: when entering a penalty or a goal stopped the running clock, the
clock starts again at the same instant. For tests about penalty timing on a running clock (misconduct lamps, calls,
queues, power-play releases, expiry); the stop itself is pinned in tests/test_goal_stops_clock_355.py.
"""
from __future__ import annotations

import functools

import pytest

from stadionuhr import state as state_mod
from stadionuhr.state import GameClock, Scoreboard


class BoardTime:
    """Stands in for the ``time`` module of stadionuhr.state: monotonic() is the latest instant the test gave the board."""

    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def monotonic(self) -> float:
        return self.t


def board_time(monkeypatch, t: float = 0.0) -> BoardTime:
    bt = BoardTime(t)
    monkeypatch.setattr(state_mod, "time", bt)

    def follows(real):
        @functools.wraps(real)                          # the journal binds the arguments by the signature
        def method(self, now=None, *args, **kwargs):
            if now is not None:
                bt.t = now
            return real(self, now, *args, **kwargs)
        return method

    monkeypatch.setattr(Scoreboard, "tick", follows(Scoreboard.tick))
    monkeypatch.setattr(GameClock, "start", follows(GameClock.start))
    monkeypatch.setattr(GameClock, "stop", follows(GameClock.stop))
    return bt


def _faceoff_after(monkeypatch, name: str) -> None:
    real = getattr(Scoreboard, name)

    @functools.wraps(real)
    def event(self, *args, **kwargs):
        running = self.clock.running
        out = real(self, *args, **kwargs)
        if running and not self.clock.running:        # #355: the event stopped the clock; the faceoff follows at once
            self.clock.start()
        return out

    monkeypatch.setattr(Scoreboard, name, event)


@pytest.fixture
def faceoff_after_event(monkeypatch) -> BoardTime:
    bt = board_time(monkeypatch)
    _faceoff_after(monkeypatch, "add_penalty")
    _faceoff_after(monkeypatch, "goal")
    return bt
