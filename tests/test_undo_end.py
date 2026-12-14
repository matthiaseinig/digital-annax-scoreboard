"""Explicit "undo period end" and the persisted reason why the game is final.

A clock set never changes the phase. Only POST /api/period/undo-end reopens a period that ended by the clock (or by a
manual end of the last period / an overtime). Sudden-death, end-game and shootout endings are never reopened by a clock
action; a sudden-death ending reopens only when exactly that goal is taken back, also after an autosave restore.
"""
import json
import time

import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def finished(home=1, guest=1):
    b = Scoreboard(preset="DEB_SENIOR")
    b.home.score, b.guest.score = home, guest
    b.period = b.periods
    b.end_period(now=0.0)
    b.drain_events()
    return b


def sudden_death_goal(team="home"):
    b = finished()
    b.start_overtime()
    b.set_clock_display(120)
    b.start_clock()
    time.sleep(0.02)
    b.goal(team)
    assert b.phase == "final" and b.final_reason == "sudden_death"
    b.drain_events()
    return b


def ended_by_end_game():
    b = Scoreboard(preset="DEB_SENIOR")
    b.home.score, b.guest.score = 1, 1
    b.period = b.periods
    b.end_game()
    b.drain_events()
    return b


def ended_by_shootout():
    b = finished()
    b.start_shootout()
    b.attempt("home", True)
    b.finish_shootout("home")
    b.drain_events()
    return b


def restored(b):
    c = Scoreboard()
    c.import_state(json.loads(json.dumps(b.export_state())))
    return c


def horns(b):
    return [e for e in b.drain_events() if e["type"] == "horn"]


def make(tmp_path=None):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    return engine, TestClient(create_app(engine, "captures", trusted_hosts={"testclient"}, data_dir=tmp_path))


def api_final(c, how):
    """Bring the API game to final in one of the four ways."""
    c.post("/api/score", json={"team": "home", "value": 1})
    c.post("/api/score", json={"team": "guest", "value": 1})
    for _ in range(2):
        c.post("/api/period/end")
        c.post("/api/period/next")
    if how == "end_game":
        c.post("/api/game/end").raise_for_status()
        return
    c.post("/api/period/end").raise_for_status()
    if how == "shootout":
        c.post("/api/game/shootout").raise_for_status()
        c.post("/api/shootout/attempt", json={"team": "home", "scored": True}).raise_for_status()
        c.post("/api/shootout/finish", json={"winner": "home"}).raise_for_status()
    elif how == "sudden_death":
        c.post("/api/game/overtime", json={"minutes": 5}).raise_for_status()
        c.post("/api/clock", json={"display": "02:00"}).raise_for_status()
        c.post("/api/score", json={"team": "guest", "delta": 1}).raise_for_status()


# ---- item 1: a clock set never changes the phase -----------------------------------------------------------
def test_clock_set_before_the_period_end_does_not_reopen_the_game():
    b = finished()
    b.set_clock_display(19 * 60 + 55)
    assert b.phase == "final" and b.final_reason == "period_end"
    b.start_clock()
    assert not b.clock.running


def test_clock_set_after_an_overtime_expiry_does_not_reopen_the_overtime():
    b = finished()
    b.start_overtime(minutes=1)
    b.end_period()
    b.set_clock_display(30)
    assert b.phase == "final" and not b.overtime_active


def test_api_clock_display_and_count_down_in_final_keep_the_phase():
    engine, c = make()
    with c:
        api_final(c, "period_end")
        c.post("/api/clock", json={"display": "19:55"}).raise_for_status()
        c.post("/api/clock", json={"count_down": not engine.board.clock.count_down}).raise_for_status()
        c.post("/api/clock", json={"seconds": 10}).raise_for_status()
        s = c.get("/api/state").json()
        assert s["phase"] == "final" and s["final_reason"] == "period_end"
        assert c.post("/api/clock/start").status_code == 409


# ---- item 2: the persisted final reason ---------------------------------------------------------------------
@pytest.mark.parametrize("make_final, reason", [
    (finished, "period_end"), (sudden_death_goal, "sudden_death"),
    (ended_by_end_game, "end_game"), (ended_by_shootout, "shootout")])
def test_final_reason_is_set_snapshotted_and_survives_autosave(make_final, reason):
    b = make_final()
    assert b.final_reason == reason
    assert b.snapshot()["final_reason"] == reason
    assert b.export_state()["final"]["reason"] == reason
    c = restored(b)
    assert c.phase == "final" and c.final_reason == reason and c.snapshot()["final_reason"] == reason


def test_overtime_expiry_is_a_period_end():
    b = finished()
    b.start_overtime(minutes=1)
    b.clock.start(now=0.0)
    b._last_elapsed = 0.0
    b.tick(now=61.0)
    assert b.phase == "final" and b.final_reason == "period_end"


def test_final_reason_is_none_outside_final_and_for_old_autosaves():
    b = Scoreboard()
    assert b.final_reason is None and b.snapshot()["final_reason"] is None
    f = finished()
    f.start_overtime()
    assert f.final_reason is None and f.snapshot()["final_reason"] is None
    d = finished().export_state()
    d.pop("final")
    old = Scoreboard()
    old.import_state(d)
    assert old.phase == "final" and old.final_reason is None
    with pytest.raises(ValueError):
        old.undo_period_end()


def test_end_period_in_final_keeps_the_reason():
    for make_final, reason in ((sudden_death_goal, "sudden_death"), (ended_by_end_game, "end_game")):
        b = make_final()
        b.end_period()
        assert b.final_reason == reason
        with pytest.raises(ValueError):
            b.undo_period_end()


def test_end_game_in_final_keeps_the_existing_reason():
    b = finished(2, 1)          # decided by the score: "Spiel beenden" still ends it for good (#331), the exits close
    at = b.final_at
    b.end_game()
    assert b.final_reason == "end_game" and b.final_at == at     # its postgame time runs on from the period end
    b = finished()              # tied: "Spiel beenden" is the explicit end of a game that awaited a decision
    b.end_game()
    assert b.final_reason == "end_game" and not b.decision_pending
    b = ended_by_shootout()
    b.end_game()
    assert b.final_reason == "shootout"
    assert ended_by_end_game().final_reason == "end_game"


def test_score_resend_and_other_team_changes_keep_the_sudden_death_record():
    b = sudden_death_goal("home")
    b.set_score("home", 2)              # resend of the same value (delta 0)
    b.goal("guest", -1)                 # the other team
    b.set_score("guest", 1)
    b.goal("home", -1)
    assert b.phase == "game" and b.overtime_active and b.home.score == 1


# ---- item 3: the explicit undo action ----------------------------------------------------------------------
def test_undo_period_end_restores_the_game_stopped_at_the_end():
    b = finished()
    elapsed = b.clock.elapsed()
    b.undo_period_end()
    assert b.phase == "game" and b.final_reason is None and not b.overtime_active
    assert not b.clock.running and b.clock.elapsed() == elapsed == b.clock.period_length
    b.set_clock_display(19 * 60 + 55 if not b.clock.count_down else 5)
    b.start_clock()
    assert b.clock.running


def test_undo_period_end_rearms_the_end_horn():
    b = finished()
    b.undo_period_end()
    b.set_clock_display(5 if b.clock.count_down else 19 * 60 + 55)
    b.drain_events()
    b.clock.start(now=0.0)
    b._last_elapsed = b.clock.elapsed(0.0)
    b.tick(now=10.0)
    assert b.phase == "final" and [h["reason"] for h in horns(b)] == ["period_end"]


def test_undo_of_an_overtime_end_restores_the_overtime():   # item 10
    b = finished()
    b.start_overtime(minutes=5, sudden_death=True)
    b.end_period()
    assert not b.overtime_active
    b.undo_period_end()
    assert b.phase == "game" and b.overtime_active and b.overtime_sudden_death
    assert b.snapshot()["overtime"]["active"] is True and b.clock.period_length == 300
    b.set_clock_display(60)
    b.start_clock()
    time.sleep(0.02)
    b.goal("home")                                   # sudden death still applies
    assert b.final_reason == "sudden_death"


def test_undo_of_an_overtime_end_survives_autosave():
    b = finished()
    b.start_overtime(minutes=5)
    b.end_period()
    c = restored(b)
    c.undo_period_end()
    assert c.phase == "game" and c.overtime_active


def test_undo_of_a_regular_end_does_not_start_an_overtime():
    b = finished()
    b.undo_period_end()
    assert not b.overtime_active and b.snapshot()["overtime"]["active"] is False


@pytest.mark.parametrize("make_final", [sudden_death_goal, ended_by_end_game, ended_by_shootout])
def test_undo_period_end_is_refused_for_other_endings(make_final):
    b = make_final()
    with pytest.raises(ValueError):
        b.undo_period_end()
    assert b.phase == "final"


def test_undo_period_end_is_refused_without_a_period_end():
    b = Scoreboard()
    with pytest.raises(ValueError):
        b.undo_period_end()
    b.set_clock_display(600)
    b.start_intermission(120)            # a break inside period 1 (Start resumes it): no period ended
    with pytest.raises(ValueError):
        b.undo_period_end()
    assert b.phase == "intermission" and b.intermission_resumes


def test_undo_period_end_in_the_intermission_after_a_middle_period_reopens_it():   # #378
    b = Scoreboard()
    b.end_period()                       # intermission after period 1
    b.undo_period_end()
    assert b.phase == "game" and b.period == 1 and not b.intermission.active
    assert not b.clock.running and b.clock.elapsed() == b.clock.period_length


def test_api_undo_end():
    _, c = make()
    with c:
        assert c.post("/api/period/undo-end").status_code == 409
        api_final(c, "period_end")
        assert c.post("/api/clock/start").status_code == 409
        s = c.post("/api/period/undo-end").json()
        assert s["phase"] == "game" and s["final_reason"] is None and s["clock"]["running"] is False
        assert c.post("/api/period/undo-end").status_code == 409
        c.post("/api/clock", json={"display": "19:55"}).raise_for_status()
        assert c.post("/api/clock/start").json()["clock"]["running"] is True


@pytest.mark.parametrize("how", ["end_game", "shootout", "sudden_death"])
def test_api_undo_end_is_409_with_a_message_for_other_endings(how):
    engine, c = make()
    with c:
        api_final(c, how)
        r = c.post("/api/period/undo-end")
        assert r.status_code == 409 and len(r.json()["detail"]) > 10
        assert engine.board.phase == "final"


# ---- item 4: undo of the sudden-death goal -----------------------------------------------------------------
def test_taking_back_the_sudden_death_goal_resumes_where_the_clock_stopped():
    b = sudden_death_goal()
    elapsed = b.clock.elapsed()
    b.set_clock_display(0 if b.clock.count_down else b.clock.period_length)   # clock moved in final
    b.goal("home", -1)
    assert b.phase == "game" and b.overtime_active and not b.clock.running
    assert b.clock.elapsed() == pytest.approx(elapsed)
    assert b.final_reason is None


def test_taking_back_the_sudden_death_goal_works_after_autosave_restore():
    b = sudden_death_goal("guest")
    elapsed = b.clock.elapsed()
    c = restored(b)
    c.goal("guest", -1)
    assert c.phase == "game" and c.overtime_active and c.clock.elapsed() == pytest.approx(elapsed)


def test_taking_back_the_sudden_death_goal_works_after_another_action():
    b = sudden_death_goal()
    b.add_penalty("guest", 2)
    b.set_clock_display(10)
    b.goal("home", -1)
    assert b.phase == "game" and b.overtime_active


def test_sudden_death_end_is_not_reopened_by_other_actions():
    b = sudden_death_goal("home")
    for action in (lambda: b.goal("guest", -1), lambda: b.set_score("home", 2), lambda: b.set_clock_display(10),
                   lambda: b.set_period_length(25 * 60), b.start_clock, b.end_period, lambda: b.goal("home", 0)):
        action()
        assert b.phase == "final" and not b.overtime_active and b.final_reason == "sudden_death"


def test_only_exactly_that_goal_reopens():
    b = sudden_death_goal("home")       # 2:1
    b.goal("home")                      # 3:1, a later correction
    b.goal("home", -1)                  # back to 2:1: that is not taking back the deciding goal
    assert b.phase == "final"
    b.goal("home", -1)                  # 1:1: now it is
    assert b.phase == "game" and b.overtime_active
    c = sudden_death_goal("home")
    c.set_score("home", 0)              # more than that goal
    assert c.phase == "final"
    d = sudden_death_goal("home")       # 2:1
    d.goal("home")                      # 3:1
    d.set_score("home", 1)              # two goals off at once: not exactly that goal
    assert d.phase == "final"


def test_the_other_team_reaching_the_recorded_score_does_not_reopen():
    b = sudden_death_goal("home")       # 2:1
    b.set_score("guest", 2)             # a correction of the other team: 2:2
    b.goal("guest", -1)                 # guest 2 -> 1 matches the recorded score, but it is not the scoring team
    assert b.phase == "final" and b.final_reason == "sudden_death"
    b.goal("home", -1)
    assert b.phase == "game" and b.overtime_active


def test_a_period_end_reason_never_resumes_on_a_goal_removal():
    b = finished(home=2, guest=1)
    b.goal("home", -1)
    assert b.phase == "final" and b.final_reason == "period_end"


# ---- item 5: end_game and shootout endings are never reopened by a clock action -----------------------------
@pytest.mark.parametrize("make_final, reason", [(ended_by_end_game, "end_game"), (ended_by_shootout, "shootout")])
def test_state_clock_actions_never_reopen(make_final, reason):
    b = make_final()
    for action in (lambda: b.set_clock_display(100), lambda: b.set_clock_display(0),
                   lambda: b.set_period_length(25 * 60), b.start_clock, b.end_period):
        action()
        assert b.phase == "final" and b.final_reason == reason and not b.clock.running


@pytest.mark.parametrize("how", ["end_game", "shootout"])
def test_api_clock_actions_never_reopen(how):
    engine, c = make()
    with c:
        api_final(c, how)
        b = engine.board
        for path, body in (("/api/clock", {"display": "10:00"}), ("/api/clock", {"seconds": 5}),
                           ("/api/clock", {"count_down": True}), ("/api/clock", {"count_down": False}),
                           ("/api/clock", {"count_down": True, "display": "05:00"}),
                           ("/api/clock", {"period_length": 1500}),
                           ("/api/clock/toggle", {})):
            c.post(path, json=body).raise_for_status()
            assert b.phase == "final" and b.final_reason == how, (path, body)
        assert c.post("/api/clock/start").status_code == 409
        assert c.post("/api/period/undo-end").status_code == 409
        assert b.phase == "final" and not b.clock.running
