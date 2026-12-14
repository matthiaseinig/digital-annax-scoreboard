"""Issue #354 (owner 2026-12-12, building on #349): on a home win the board shows its own Torjubel (the ``celebrate``
effect of the lab page) once in full (about 7 s), besides the Torjubel light, then exactly the final score again.

AC1: a home win (once per game, the triggers of #349) runs the board's Torjubel once in full (about 7 s, owner 2026-12-12), then exactly the final score.
AC2: never on a loss or a tie, never on an undo, a restore, an import or a restart. Since #378 an explicit reopen of the
ended game (period end or sudden-death goal taken back) arms it again: the next real end runs it once.
AC3: the penalty and clock telegrams are right again afterwards (the board never stays in an effect picture).

The trigger is seen at the engine seam: ``step`` then the published snapshot (``Engine.run``'s turn), on a stepped clock
(``SteppedTime`` of test_engine) with a recording stand-in for the effect player; the telegram tests run the real
player on the mock lines.
"""
import asyncio
import contextlib
import threading
import time

import pytest
from test_engine import SteppedTime, wait_for

from stadionuhr import effects, godmode, protocol
from stadionuhr import engine as engine_mod
from stadionuhr import state as state_mod
from stadionuhr.engine import Engine
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

SCORE_HEADER = protocol.encode_score(0, 0, 1)[:1]
CELEBRATE_FIRST = effects.encode_score_nibbles([effects.EIGHT] * 4)


class SpyEffects:
    """Stands in for the EffectPlayer: records what the engine plays, sends nothing, runs until stopped."""

    def __init__(self):
        self.plays: list[tuple] = []
        self.current: str | None = None
        self.stop_event: threading.Event | None = None

    def play(self, name, loops=0, speed=1.0, max_duration_s=60.0):
        self.plays.append((name, loops, max_duration_s))
        self.current = name
        self.stop_event = threading.Event()
        return self.stop_event

    def stop(self):
        self.current = None


def make(spy=True):
    xp, xd = MockTransport(), MockTransport()
    b = Scoreboard(preset="DEB_SENIOR")
    e = Engine(xp, b, extra_lines={"xd": xd}, auto_send=True)
    if spy:
        e.effects = SpyEffects()
    return e, b, xp, xd


def turn(e):
    """One turn of Engine.run: the step, then the snapshot it publishes (the one sound and light see)."""
    e.step()
    e._publish_state()


@pytest.fixture
def stepped(monkeypatch):
    ft = SteppedTime()
    monkeypatch.setattr(state_mod, "time", ft)
    monkeypatch.setattr(engine_mod, "time", ft)
    return ft


@pytest.fixture
def game(stepped):
    e, b, xp, xd = make()
    turn(e)                                      # the first snapshot: a fresh game
    yield e, b
    e.close()


def plays(e):
    return [p[0] for p in e.effects.plays]


def last_period(e, b):
    b.start_clock()
    b.period = b.periods
    turn(e)


def scores(frames):
    return [f for f in frames if f[:1] == SCORE_HEADER]


# ---- AC1: a home win, once per game, in full---------------------------------------------------------------------------------
def test_ac1_a_home_win_runs_the_board_torjubel_for_5_s_once_through_the_engine_loop():
    e, b, _, _ = make()

    async def main():
        task = asyncio.ensure_future(e.run())
        await asyncio.sleep(0.2)                 # the loop has published the fresh game
        b.goal("home")
        b.end_game()                             # "Spiel beenden" 1:0
        await asyncio.sleep(0.4)
        b.end_game()                             # nothing in the same final brings it back
        await asyncio.sleep(0.3)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    try:
        asyncio.run(main())
    finally:
        e.close()
    assert e.effects.plays == [("celebrate", 1, 15.0)]


@pytest.mark.parametrize("how", ["end_game", "period_end", "sudden_death", "shootout"])
def test_ac1_every_way_a_home_win_ends_the_game_runs_it_once(game, how):
    e, b = game
    last_period(e, b)
    if how in ("end_game", "period_end"):
        b.goal("home")
        turn(e)
        b.end_game() if how == "end_game" else b.end_period()
    else:
        b.end_period()                            # tied: overtime or a shootout follows, no game end yet
        turn(e)
        assert plays(e) == []
        if how == "sudden_death":
            b.start_overtime()
            b.start_clock()
            turn(e)
            b.goal("home")
        else:
            b.start_shootout()
            turn(e)
            b.finish_shootout("home")
    turn(e)
    turn(e)
    assert plays(e) == ["celebrate"]


def test_ac1_a_new_game_can_end_with_a_win_again(game):
    e, b = game
    b.goal("home")
    b.end_game()
    turn(e)
    e.effects.stop()
    b.reset()                                    # "Neues Spiel"
    turn(e)
    b.goal("home")
    b.end_game()
    turn(e)
    assert plays(e) == ["celebrate", "celebrate"]


# ---- AC2: never on a loss, a tie, an undo, a restore, an import or a restart -------------------------------------------
@pytest.mark.parametrize("home,guest", [(1, 2), (0, 0), (2, 2)])
def test_ac2_a_loss_or_a_tie_runs_nothing(game, home, guest):
    e, b = game
    last_period(e, b)
    b.home.score, b.guest.score = home, guest
    turn(e)
    b.end_period()
    turn(e)
    b.end_game()                                 # a tie: "Spiel beenden" decides it
    turn(e)
    assert plays(e) == []


def test_ac2_an_undo_of_the_period_end_runs_nothing_and_the_real_end_runs_it_once(game):
    """#378: the reopen itself runs nothing (and stops a Torjubel still running); the real end runs it once."""
    e, b = game
    last_period(e, b)
    b.goal("home")
    turn(e)
    b.end_period()                               # the last period ends decided: the game is over
    turn(e)
    assert plays(e) == ["celebrate"]
    b.undo_period_end(5)                         # "Uhr korrigieren"
    turn(e)
    assert plays(e) == ["celebrate"] and e.effects.stop_event.is_set()
    e.effects.stop()
    b.start_clock()
    turn(e)
    b.end_period()
    turn(e)
    b.end_game()
    turn(e)
    assert plays(e) == ["celebrate", "celebrate"]


def test_ac2_an_undo_of_the_sudden_death_goal_runs_nothing_and_the_next_winning_goal_runs_it_once(game):
    e, b = game
    last_period(e, b)
    b.end_period()
    turn(e)
    b.start_overtime()
    b.start_clock()
    turn(e)
    b.goal("home")
    turn(e)
    e.effects.stop()
    b.goal("home", -1)                           # taken back: the overtime goes on
    turn(e)
    assert plays(e) == ["celebrate"]
    b.start_clock()
    turn(e)
    b.goal("home")
    turn(e)
    assert plays(e) == ["celebrate", "celebrate"]


def test_ac2_restoring_or_importing_a_won_game_runs_nothing(game):
    e, b = game
    for _ in range(2):
        b.goal("home")
        turn(e)
    b.end_game()
    turn(e)
    e.effects.stop()
    saved = b.export_state()
    b.reset()                                    # a new game, then "Wiederherstellen" of the old one
    turn(e)
    assert e.restore_state(saved, persist=False)
    turn(e)
    turn(e)
    assert plays(e) == ["celebrate"]


def test_ac2_importing_a_won_game_into_a_running_one_runs_nothing(game):
    other = Scoreboard(preset="DEB_SENIOR")
    other.goal("home")
    other.goal("home")
    other.end_game()
    e, b = game
    b.start_clock()
    turn(e)
    b.stop_clock()
    turn(e)
    b.import_state(other.export_state())         # the import of a finished game (a jump)
    turn(e)
    assert plays(e) == []


def test_ac2_a_restart_in_the_postgame_runs_nothing(stepped):
    e, b, _, _ = make()
    b.goal("home")
    b.end_game()                                 # restored before the loop: its first snapshot is already final
    try:
        for _ in range(3):
            turn(e)
        assert plays(e) == []
    finally:
        e.close()


def multi_field(e):
    e.score_dark = lambda: True


@pytest.mark.parametrize("block", [
    lambda e: setattr(e, "board_mute", True),           # "Tafel nicht ansteuern"
    lambda e: setattr(e, "test_mode_on", True),
    lambda e: setattr(e, "auto_send", False),
    lambda e: setattr(e.transport, "tx_enabled", False),
    lambda e: setattr(e, "disco", True),
    multi_field,                                         # the board shows only the time
    lambda e: e.god.play(godmode.Still(godmode.make_frame()), {}),   # Gott-Modus: the operator's own picture
    lambda e: e.effects.play("blink"),                   # a lab effect plays: it is not cut
], ids=["mute", "test_mode", "no_auto_send", "tx_off", "disco", "multi_field", "god", "lab_effect"])
def test_ac2_the_board_is_not_the_engines_to_take_then(game, block):
    e, b = game
    b.goal("home")
    turn(e)
    block(e)
    b.end_game()
    turn(e)
    assert "celebrate" not in plays(e)


# ---- AC3: afterwards the board shows the game again --------------------------------------------------------------------
def test_ac3_after_the_torjubel_the_board_shows_exactly_the_final_score_and_the_penalties_again(monkeypatch):
    monkeypatch.setattr(engine_mod, "WIN_BOARD_S", 1.0)   # the player's shortest run: the real one plays the effect once in full (AC1)
    e, b, xp, xd = make(spy=False)
    try:
        b.goal("home")
        b.goal("home")
        b.goal("guest")
        b.add_penalty("guest", 2, 7)
        turn(e)
        final = protocol.encode_score(2, 1, b.period)
        assert wait_for(lambda: scores(xp.sent)[-1:] == [final])
        b.end_game()
        turn(e)
        assert e.effects.current == "celebrate"
        e.effects._thread.join(3)                        # it ends by itself
        assert e.effects.current is None and CELEBRATE_FIRST in xp.sent
        n_xp, n_xd = len(xp.sent), len(xd.sent)
        turn(e)                                           # the very next turn: score and penalties again
        with b.lock:
            pens = list(e._pen_frames())
        assert pens != list(e._pen_frames(blank=True))     # the guest penalty is on its row
        assert wait_for(lambda: scores(xp.sent[n_xp:]) == [final] and xd.sent[n_xd:] == pens)
        time.sleep(1.05)                                  # #318: the running penalty goes again every second
        turn(e)
        assert wait_for(lambda: len(xd.sent) == n_xd + 4)
        assert scores(xp.sent)[-1] == final
    finally:
        e.close()


def test_ac3_an_undo_during_the_torjubel_ends_it_at_once_and_the_clock_goes_out_again():
    e, b, xp, xd = make(spy=False)
    try:
        b.start_clock()
        b.period = b.periods
        turn(e)
        b.goal("home")
        turn(e)
        b.end_period()                                    # the last period ends decided: the Torjubel runs
        turn(e)
        assert e.effects.current == "celebrate"
        time.sleep(0.3)
        t0 = time.monotonic()
        b.undo_period_end()                               # "Drittelende rückgängig": the game goes on
        b.set_clock_display(600)                          # the operator corrects the time
        turn(e)
        e.effects._thread.join(2)
        assert e.effects.current is None and time.monotonic() - t0 < 1.5
        n_xp = len(xp.sent)
        b.start_clock()
        turn(e)
        assert wait_for(lambda: any(f[:1] == b"a" for f in xp.sent[n_xp:]))
        assert wait_for(lambda: scores(xp.sent[n_xp:]) == [protocol.encode_score(1, 0, b.period)])
    finally:
        e.close()


def test_ac3_a_lab_effect_is_never_cut_by_the_game_end_check():
    e, b, _, _ = make(spy=False)
    try:
        turn(e)
        e.effects.play("countdown", max_duration_s=30)
        b.goal("home")
        b.end_game()
        turn(e)
        b.reset()                                         # no longer over: only the engine's own Torjubel would end
        turn(e)
        assert e.effects.current == "countdown"
    finally:
        e.effects.stop()
        e.close()


def test_ac1_354_the_win_plays_the_whole_effect_once_under_its_guard_cap():
    """Owner 2026-12-12: show the whole Torjubel (about 7 s), not a 5 s cut. The engine asks for exactly one pass
    (loops=1), and the guard cap stays above one full pass even when a connected penalty line stretches each picture
    to 0.75 s (the slowest hold the player uses)."""
    from stadionuhr import effects as fx
    steps = fx.celebrate()
    one_pass = sum(hold for _, hold in steps)
    stretched = sum(max(hold, 0.75) for _, hold in steps)
    assert 5.0 < one_pass and stretched < engine_mod.WIN_BOARD_S
