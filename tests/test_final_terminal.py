"""Phase "final" is terminal: the only exits are the explicit ones. Every other route that could
leave "final" or move game time is refused (409), or is a no-op that keeps the phase and the reason."""
import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

from test_undo_end import api_final, finished, sudden_death_goal, ended_by_end_game, ended_by_shootout

ENDINGS = ["sudden_death", "end_game", "shootout"]
STATE_MAKERS = {"sudden_death": sudden_death_goal, "end_game": ended_by_end_game, "shootout": ended_by_shootout}


def make():
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    return engine, TestClient(create_app(engine, "captures", trusted_hosts={"testclient"}))


def still_final(b, how, period=None):
    assert b.phase == "final", b.phase
    assert b.final_reason == how
    assert not b.clock.running
    if period is not None:
        assert b.period == period


# ---- state layer -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("how", ENDINGS)
def test_state_overtime_and_shootout_refused_after_non_period_end(how):
    b = STATE_MAKERS[how]()
    period = b.period
    with pytest.raises(ValueError):
        b.start_overtime()
    with pytest.raises(ValueError):
        b.start_shootout()
    still_final(b, how, period)


@pytest.mark.parametrize("how", ENDINGS)
def test_state_intermission_period_and_next_refused(how):
    b = STATE_MAKERS[how]()
    period = b.period
    for call in (lambda: b.start_intermission(), lambda: b.start_intermission(30), lambda: b.next_period(),
                 lambda: b.set_period(1), lambda: b.set_period(b.period)):
        with pytest.raises(ValueError):
            call()
        still_final(b, how, period)
    b.start_clock()
    still_final(b, how, period)
    assert not b.intermission.active


@pytest.mark.parametrize("how", ENDINGS)
def test_state_end_period_and_end_game_are_noops_in_final(how):
    b = STATE_MAKERS[how]()
    b.period = 1                                    # a lowered period must not send it to an intermission
    b.end_period()
    b.end_game()
    still_final(b, how, 1)
    assert not b.intermission.active


@pytest.mark.parametrize("how", ENDINGS)
def test_state_score_and_penalty_corrections_never_change_the_phase(how):
    b = STATE_MAKERS[how]()
    b.add_penalty("home", 2, number=7)
    b.clear_penalty("home")
    b.set_score("guest", b.guest.score + 3)
    b.set_score("guest", b.guest.score - 3) if how != "sudden_death" else None
    still_final(b, how)


def test_state_period_end_keeps_its_exits():
    b = finished()
    b.undo_period_end()
    assert b.phase == "game"
    b = finished()
    b.start_overtime(minutes=1)
    assert b.phase == "game" and b.overtime_active
    b = finished()
    b.start_shootout()
    assert b.phase == "shootout"


def test_state_period_end_with_shootout_winner_refuses_overtime():
    b = finished()
    b.shootout_winner = "home"
    with pytest.raises(ValueError):
        b.start_overtime()
    assert b.phase == "final" and b.final_reason == "period_end"


def test_state_reset_and_preset_change_leave_final():
    b = sudden_death_goal()
    b.reset()
    assert b.phase == "game" and b.final_reason is None
    b = ended_by_end_game()
    b.apply_preset("DEB_SENIOR")
    assert b.phase == "game" and b.final_reason is None


# ---- API: every route the review used ---------------------------------------------------------------------
@pytest.mark.parametrize("how", ENDINGS)
def test_api_overtime_and_shootout_are_409(how):
    engine, c = make()
    with c:
        api_final(c, how)
        b = engine.board
        period = b.period
        assert c.post("/api/game/overtime", json={"minutes": 5}).status_code == 409
        assert c.post("/api/game/shootout").status_code == 409
        still_final(b, how, period)


@pytest.mark.parametrize("how", ENDINGS)
def test_api_intermission_then_clock_start_and_toggle(how):
    engine, c = make()
    with c:
        api_final(c, how)
        b = engine.board
        assert c.post("/api/intermission", json={}).status_code == 409
        assert c.post("/api/intermission", json={"minutes": 1}).status_code == 409
        assert c.post("/api/clock/start").status_code == 409
        c.post("/api/clock/toggle")
        still_final(b, how)
        assert not b.intermission.active


@pytest.mark.parametrize("how", ENDINGS)
def test_api_period_value_then_next(how):
    engine, c = make()
    with c:
        api_final(c, how)
        b = engine.board
        period = b.period
        assert c.post("/api/period", json={"value": 1}).status_code == 409
        assert c.post("/api/period/next").status_code == 409
        still_final(b, how, period)


@pytest.mark.parametrize("how", ENDINGS)
def test_api_lower_period_then_end_then_start(how):
    engine, c = make()
    with c:
        api_final(c, how)
        b = engine.board
        c.post("/api/period", json={"value": 1})
        c.post("/api/period/end")
        c.post("/api/clock/start")
        c.post("/api/game/end")
        still_final(b, how)
        assert not b.intermission.active


@pytest.mark.parametrize("how", ENDINGS)
def test_api_settings_periods_then_next(how):
    engine, c = make()
    with c:
        api_final(c, how)
        b = engine.board
        periods = b.periods
        assert c.post("/api/settings", json={"periods": 9}).status_code == 409
        assert c.post("/api/settings", json={"period_minutes": 45}).status_code == 409
        c.post("/api/period/next")
        c.post("/api/clock/start")
        still_final(b, how)
        assert b.periods == periods


@pytest.mark.parametrize("how", ENDINGS)
def test_api_settings_resend_of_unchanged_values_is_fine(how):
    engine, c = make()
    with c:
        api_final(c, how)
        b = engine.board
        r = c.post("/api/settings", json={"periods": b.periods, "intermission_minutes": 3})
        assert r.status_code == 200
        still_final(b, how)


@pytest.mark.parametrize("how", ENDINGS)
def test_api_clock_display_then_start(how):
    engine, c = make()
    with c:
        api_final(c, how)
        b = engine.board
        c.post("/api/clock", json={"display": "10:00"})
        c.post("/api/clock/start")
        c.post("/api/clock/toggle")
        still_final(b, how)


@pytest.mark.parametrize("how", ENDINGS)
def test_api_end_period_and_end_game_keep_final(how):
    engine, c = make()
    with c:
        api_final(c, how)
        b = engine.board
        assert c.post("/api/period/end").status_code == 200
        assert c.post("/api/game/end").status_code == 200
        still_final(b, how)
        assert c.get("/api/state").json()["final_reason"] == how


def test_api_period_end_ending_keeps_undo_overtime_and_shootout():
    engine, c = make()
    with c:
        api_final(c, "period_end")
        assert c.post("/api/period/undo-end").status_code == 200
        assert engine.board.phase == "game"
    engine, c = make()
    with c:
        api_final(c, "period_end")
        assert c.post("/api/game/overtime", json={"minutes": 5}).status_code == 200
        assert engine.board.phase == "game" and engine.board.overtime_active
    engine, c = make()
    with c:
        api_final(c, "period_end")
        assert c.post("/api/game/shootout").status_code == 200
        assert engine.board.phase == "shootout"


def test_api_period_end_ending_still_refuses_intermission_and_next():
    engine, c = make()
    with c:
        api_final(c, "period_end")
        assert c.post("/api/intermission", json={}).status_code == 409
        assert c.post("/api/period/next").status_code == 409
        assert c.post("/api/period", json={"value": 1}).status_code == 409
        assert c.post("/api/settings", json={"periods": 9}).status_code == 409
        still_final(engine.board, "period_end")
