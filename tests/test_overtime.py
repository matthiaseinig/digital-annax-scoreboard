"""Overtime, shootout, period end horn and penalty names (state level and API level)."""
import json
import time

from guard_answer import OperatorClient as TestClient

from stadionuhr.engine import Engine
from stadionuhr.presets import PRESETS
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

import pytest


def finished(preset="DEB_SENIOR", home=1, guest=1):
    b = Scoreboard(preset=preset)
    b.home.score, b.guest.score = home, guest
    b.period = b.periods
    b.end_period(now=0.0)
    assert b.phase == "final"
    b.drain_events()
    return b


def horns(b):
    return [e for e in b.drain_events() if e["type"] == "horn"]


def make(tmp_path=None):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    engine.board.begin_game()   # a fresh game is in pregame, which refuses goals, penalties and timeouts
    return engine, TestClient(create_app(engine, "captures", trusted_hosts={"testclient"}, data_dir=tmp_path))


def to_final(c, home=1, guest=1):
    c.post("/api/score", json={"team": "home", "value": home})
    c.post("/api/score", json={"team": "guest", "value": guest})
    for _ in range(3):
        c.post("/api/period/end")
        c.post("/api/period/next")
    return c.post("/api/period/end").json()


# ---- presets ---------------------------------------------------------------
def test_preset_overtime_minutes():
    assert PRESETS["DEB_SENIOR"].overtime_minutes == 5
    assert PRESETS["BEV_BAYERNLIGA"].overtime_minutes == 5
    assert PRESETS["DEB_U7"].overtime_minutes == 0
    assert PRESETS["DEB_U11_D"].overtime_minutes == 0


# ---- overtime state ----------------------------------------------------------
def test_snapshot_defaults():
    s = Scoreboard().snapshot()
    assert s["overtime"] == {"active": False, "sudden_death": False, "minutes": 0, "default_minutes": 5}
    assert s["shootout"] == {"active": False, "home": [], "guest": [], "winner": None}
    assert s["tied"] is True


def test_overtime_only_from_final():
    b = Scoreboard()
    with pytest.raises(ValueError):
        b.start_overtime()
    assert b.period == 1


def test_start_overtime():
    b = finished()
    b.start_overtime()
    assert (b.period, b.phase, b.clock.running) == (4, "game", False)
    assert b.clock.period_length == 300 and b.clock.elapsed() == 0
    s = b.snapshot()
    assert s["overtime"] == {"active": True, "sudden_death": True, "minutes": 5, "default_minutes": 5}
    assert s["period"] == 4


def test_overtime_custom_minutes_and_count_down():
    b = Scoreboard(preset="TRAINING")        # count down, no overtime default
    b.period = b.periods
    b.end_period()
    b.start_overtime(minutes=3, sudden_death=False)
    assert b.clock.display_seconds() == 180 and b.clock.count_down
    assert b.snapshot()["overtime"]["sudden_death"] is False


def test_overtime_without_default_falls_back_to_five():
    b = finished("DEB_U7")
    b.start_overtime()
    assert b.clock.period_length == 300


def test_overtime_period_cap():
    b = Scoreboard()
    b.period = 9
    b.phase = "final"
    with pytest.raises(ValueError):
        b.start_overtime()


def test_sudden_death_goal_ends_game():
    b = finished()
    b.start_overtime()
    b.clock.start(now=0.0)
    b.goal("home")
    assert b.phase == "final" and not b.clock.running and not b.snapshot()["overtime"]["active"]
    assert b.home.score == 2
    assert [h["pattern"] for h in horns(b)] == ["end"]


def test_goal_removal_in_overtime_does_not_end():
    b = finished(home=2, guest=1)
    b.start_overtime()
    b.goal("home", -1)
    assert b.phase == "game" and b.overtime_active


def test_no_sudden_death_goal_keeps_playing():
    b = finished()
    b.start_overtime(sudden_death=False)
    b.goal("guest")
    assert b.phase == "game" and b.overtime_active


def test_overtime_expiry_ends_with_horn():
    b = finished()
    b.start_overtime(minutes=1)
    b.clock.start(now=0.0)
    b._last_elapsed = 0.0
    for i in range(1, 130):
        b.tick(now=i * 0.5)
    assert b.phase == "final" and not b.overtime_active
    assert [h["reason"] for h in horns(b)] == ["period_end"]


def test_reset_and_preset_change_clear_overtime():
    b = finished()
    b.start_overtime()
    b.reset()
    assert b.clock.period_length == 20 * 60 and b.period == 1
    assert b.snapshot()["overtime"]["active"] is False
    b = finished()
    b.start_overtime()
    b.apply_preset("DEB_U15")
    assert b.clock.period_length == 20 * 60 and not b.overtime_active
    b = finished()
    b.start_shootout()
    b.attempt("home", True)
    b.reset()
    assert b.snapshot()["shootout"] == {"active": False, "home": [], "guest": [], "winner": None}


# ---- shootout --------------------------------------------------------------
def test_shootout_flow():
    b = finished()
    with pytest.raises(ValueError):
        b.attempt("home", True)
    b.start_shootout()
    assert b.phase == "shootout" and not b.clock.running
    b.attempt("home", True)
    b.attempt("guest", False)
    b.attempt("home", False)
    s = b.snapshot()["shootout"]
    assert s == {"active": True, "home": [True, False], "guest": [False], "winner": None}
    b.undo_attempt()
    assert b.snapshot()["shootout"]["home"] == [True] and b.snapshot()["shootout"]["guest"] == [False]
    b.undo_attempt()
    b.undo_attempt()
    with pytest.raises(ValueError):
        b.undo_attempt()
    b.drain_events()
    b.finish_shootout("guest")
    s = b.snapshot()
    assert s["phase"] == "final" and s["shootout"]["winner"] == "guest" and not s["shootout"]["active"]
    assert (b.home.score, b.guest.score) == (1, 2)
    assert [h["pattern"] for h in horns(b)] == ["end"]
    with pytest.raises(ValueError):
        b.start_shootout()      # already decided


def test_shootout_requires_final_and_valid_winner():
    b = Scoreboard()
    with pytest.raises(ValueError):
        b.start_shootout()
    b = finished()
    b.start_shootout()
    with pytest.raises(ValueError):
        b.finish_shootout("nobody")
    with pytest.raises(ValueError):
        b.attempt("nobody", True)


def test_end_game_without_changes():
    b = finished()
    b.start_overtime()
    b.end_game()
    assert b.phase == "final" and not b.overtime_active and (b.home.score, b.guest.score) == (1, 1)
    b = finished()
    b.start_shootout()
    b.attempt("home", True)
    b.end_game()
    assert b.phase == "final" and not b.snapshot()["shootout"]["active"] and (b.home.score, b.guest.score) == (1, 1)


def test_tied_flag():
    b = Scoreboard()
    b.goal("home")
    assert b.snapshot()["tied"] is False


# ---- period end horn ---------------------------------------------------------
def test_manual_period_end_sounds_horn():
    b = Scoreboard()
    b.end_period(now=0.0)
    assert [(h["pattern"], h["reason"]) for h in horns(b)] == [("short", "period_end_manual")]   # a middle period: one blast (#424)


def test_manual_period_end_respects_setting():
    b = Scoreboard()
    b.horns.period_end = False
    b.end_period(now=0.0)
    assert horns(b) == []


def test_running_manual_end_uses_period_end_reason():
    b = Scoreboard()
    b.clock.start(now=0.0)
    b.end_period(now=10.0)
    assert [h["reason"] for h in horns(b)] == ["period_end"]


def test_no_double_horn_expiry_then_manual():
    b = Scoreboard(preset="DEB_U7")
    b.clock.start(now=0.0)
    b._last_elapsed = 0.0
    for i in range(1, 24 * 120 + 4):
        b.tick(now=i * 0.5)
    assert b.phase == "final"
    b.drain_events()
    b.end_period(now=10_000.0)
    assert horns(b) == []


def test_horn_again_in_next_period():
    b = Scoreboard()
    b.end_period(now=0.0)
    b.next_period()
    b.drain_events()
    b.end_period(now=1.0)
    assert len(horns(b)) == 1


# ---- penalty names ----------------------------------------------------------
def test_penalty_name_state():
    b = Scoreboard()
    b.add_penalty("home", 2, 7, name="Muster")
    assert b.snapshot()["home"]["penalties"][0]["name"] == "Muster"
    b.add_penalty("home", 2, 8)
    assert b.snapshot()["home"]["penalties"][1]["name"] == ""
    b.edit_penalty("home", 1, name="Neu")
    assert b.home.penalties[1].name == "Neu"
    b.edit_penalty("home", 1, name="")
    assert b.home.penalties[1].name == ""
    p = b.snapshot()["home"]["penalties"][0]
    assert p["length"] == 120 and p["remaining"] == 120


def test_penalty_name_survives_release_undo_and_queue():
    b = Scoreboard()
    b.add_penalty("guest", 2, 5, name="Gast")
    b.add_penalty("guest", 2, 6)
    b.add_penalty("guest", 2, 9, name="Warte")
    b.goal("home")                      # releases slot 0, the queued penalty moves up
    assert [p.name for p in b.guest.penalties] == ["Warte", ""]
    b.undo_release()
    assert [p.name for p in b.guest.penalties] == ["Gast", ""]
    assert [p.name for p in b.guest.queue] == ["Warte"]


def test_penalty_name_cleared_with_slot():
    b = Scoreboard()
    b.add_penalty("home", 2, 7, name="Muster")
    b.clear_penalty("home", 0)
    assert b.home.penalties[0].name == ""


def test_export_import_roundtrip():
    b = finished()
    b.add_penalty("home", 2, 7, name="Muster")
    b.add_penalty("home", 2, 8, name="Zwei")
    b.add_penalty("home", 2, 9, name="Queue")
    b.start_overtime(minutes=4)
    d = json.loads(json.dumps(b.export_state()))
    c = Scoreboard()
    c.import_state(d)
    assert c.snapshot()["overtime"] == b.snapshot()["overtime"]
    assert c.snapshot()["period"] == 4 and c.clock.period_length == 240
    assert [p.name for p in c.home.penalties] == ["Muster", "Zwei"] and c.home.queue[0].name == "Queue"
    c.reset()
    assert c.clock.period_length == 20 * 60      # regular length restored after a restore

    s = finished()
    s.start_shootout()
    s.attempt("home", True)
    s.attempt("guest", False)
    s.finish_shootout("home")
    r = Scoreboard()
    r.import_state(json.loads(json.dumps(s.export_state())))
    assert r.snapshot()["shootout"] == s.snapshot()["shootout"] and r.phase == "final"


def test_import_old_autosave_without_new_fields():
    b = Scoreboard()
    d = b.export_state()
    d.pop("overtime", None)
    d.pop("shootout", None)
    for t in ("home", "guest"):
        for p in d[t]["penalties"]:
            p.pop("name", None)
    c = Scoreboard()
    c.import_state(d)
    assert c.snapshot()["overtime"]["active"] is False


# ---- API --------------------------------------------------------------------
def test_api_overtime():
    _, c = make()
    with c:
        assert c.post("/api/game/overtime", json={}).status_code == 409
        to_final(c)
        s = c.post("/api/game/overtime", json={"minutes": 3}).json()
        assert s["phase"] == "game" and s["period"] == 4
        assert s["overtime"] == {"active": True, "sudden_death": True, "minutes": 3, "default_minutes": 5}
        assert s["clock"]["period_length"] == 180 and not s["clock"]["running"]
        s = c.post("/api/score", json={"team": "guest", "delta": 1}).json()
        assert s["phase"] == "final" and s["overtime"]["active"] is False and s["tied"] is False


def test_api_overtime_validation():
    _, c = make()
    with c:
        to_final(c)
        assert c.post("/api/game/overtime", json={"minutes": 0}).status_code == 422
        assert c.post("/api/game/overtime", json={"minutes": 99}).status_code == 422


def test_api_overtime_period_cap_is_409():
    engine, c = make()
    with c:
        to_final(c)
        engine.board.period = 9
        assert c.post("/api/game/overtime", json={}).status_code == 409


def test_api_overtime_not_sudden_death():
    _, c = make()
    with c:
        to_final(c)
        c.post("/api/game/overtime", json={"sudden_death": False})
        s = c.post("/api/score", json={"team": "guest", "delta": 1}).json()
        assert s["phase"] == "game" and s["overtime"]["active"] is True


def test_api_score_value_in_overtime_ends_game():
    _, c = make()
    with c:
        to_final(c)
        c.post("/api/game/overtime", json={})
        s = c.post("/api/score", json={"team": "home", "value": 2}).json()
        assert s["phase"] == "final"


def test_api_shootout():
    _, c = make()
    with c:
        assert c.post("/api/game/shootout").status_code == 409
        assert c.post("/api/shootout/attempt", json={"team": "home", "scored": True}).status_code == 409
        assert c.post("/api/shootout/undo").status_code == 409
        assert c.post("/api/shootout/finish", json={"winner": "home"}).status_code == 409
        to_final(c)
        s = c.post("/api/game/shootout").json()
        assert s["phase"] == "shootout" and s["shootout"]["active"] is True
        c.post("/api/shootout/attempt", json={"team": "home", "scored": True})
        s = c.post("/api/shootout/attempt", json={"team": "guest", "scored": False}).json()
        assert s["shootout"]["home"] == [True] and s["shootout"]["guest"] == [False]
        s = c.post("/api/shootout/undo").json()
        assert s["shootout"]["guest"] == []
        assert c.post("/api/shootout/attempt", json={"team": "x", "scored": True}).status_code == 400
        assert c.post("/api/shootout/finish", json={"winner": "x"}).status_code == 400
        s = c.post("/api/shootout/finish", json={"winner": "home"}).json()
        assert s["phase"] == "final" and s["shootout"]["winner"] == "home" and s["home"]["score"] == 2
        assert c.post("/api/game/shootout").status_code == 409


def test_api_game_end():
    _, c = make()
    with c:
        to_final(c)
        c.post("/api/game/overtime", json={})
        s = c.post("/api/game/end").json()
        assert s["phase"] == "final" and s["overtime"]["active"] is False and s["home"]["score"] == 1


def test_api_manual_period_end_horn_event():
    engine, c = make()
    engine.step = lambda: None   # the lifespan's engine.run() also drains the board events (#310): keep the loop off them
    with c:
        c.post("/api/period/end")
        evs = engine.board.drain_events()
        assert [(e["pattern"], e["reason"]) for e in evs if e["type"] == "horn"] == [("short", "period_end_manual")]   # a middle period: one blast (#424)


def test_api_penalty_name():
    _, c = make()
    with c:
        s = c.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 7, "name": "Muster"}).json()
        assert s["home"]["penalties"][0]["name"] == "Muster"
        s = c.post("/api/penalty/add", json={"team": "home", "minutes": 2}).json()
        assert s["home"]["penalties"][1]["name"] == ""
        s = c.post("/api/penalty/edit", json={"team": "home", "slot": 1, "name": "Neu"}).json()
        assert s["home"]["penalties"][1]["name"] == "Neu"
        s = c.post("/api/penalty/edit", json={"team": "home", "slot": 0, "adjust": -10}).json()
        assert s["home"]["penalties"][0]["name"] == "Muster"      # not touched when omitted
        assert c.post("/api/penalty/add", json={"team": "home", "name": "x" * 41}).status_code == 422


def test_api_restore_roundtrip(tmp_path):
    engine, c = make(tmp_path)
    with c:
        unlock(c)
        to_final(c)
        c.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 7, "name": "Muster"})
        c.post("/api/game/overtime", json={"minutes": 4})
        engine.autosave(force=True)
        engine.board.reset()
        assert c.post("/api/game/restore").status_code == 200
        s = c.get("/api/state").json()
        assert s["overtime"]["active"] is True and s["overtime"]["minutes"] == 4 and s["period"] == 4
        assert s["home"]["penalties"][0]["name"] == "Muster"


def unlock(client):
    client.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()


def test_name_never_reaches_the_board():
    def xd_frames(name):
        xp, xd = MockTransport(), MockTransport()
        engine = Engine(xp, Scoreboard(), auto_send=True, extra_lines={"xd": xd})
        engine.board.add_penalty("home", 2, 7, name=name)
        engine.step()
        deadline = time.time() + 2
        while time.time() < deadline and len(xd.sent) < 2:
            time.sleep(0.01)
        return xp.sent + xd.sent, xd.sent

    with_name, xd_with = xd_frames("Muster")
    without, xd_without = xd_frames("")
    assert len(xd_with) == 2 and xd_with == xd_without
    assert with_name == without and not any(b"Muster" in f for f in with_name)


# ---- review of the overtime commit (A to K) ---------------------------------
def sudden_death_goal(team="home"):
    b = finished()
    b.start_overtime()
    b.start_clock()
    time.sleep(0.02)
    b.goal(team)
    assert b.phase == "final" and not b.clock.running
    b.drain_events()
    return b


def test_clock_does_not_restart_after_a_sudden_death_goal():
    b = sudden_death_goal()
    b.start_clock()
    assert not b.clock.running and b.phase == "final"


def test_clock_does_not_restart_after_end_game_or_in_the_shootout():
    b = Scoreboard()
    b.start_clock()
    b.end_game()
    b.start_clock()
    assert not b.clock.running
    s = finished()
    s.start_shootout()
    s.start_clock()
    assert not s.clock.running and s.phase == "shootout"


def test_end_period_during_the_shootout_is_ignored():
    b = finished()
    b.start_shootout()
    b.end_period()
    assert b.phase == "shootout" and b.shootout_active
    b.attempt("home", True)
    b.finish_shootout("home")
    assert b.phase == "final" and b.shootout_winner == "home"


def test_lower_score_in_sudden_death_does_not_end_the_overtime():
    b = finished(home=2, guest=2)
    b.start_overtime()
    b.set_score("home", 1)
    assert b.phase == "game" and b.overtime_active


def test_removing_the_sudden_death_goal_resumes_the_overtime():
    b = sudden_death_goal()
    elapsed = b.clock.elapsed()
    b.goal("home", -1)
    assert b.phase == "game" and b.overtime_active and not b.clock.running
    assert b.clock.elapsed() == pytest.approx(elapsed) and b.home.score == 1
    b.goal("home")                                   # the next goal ends it again, with the horn
    assert b.phase == "final" and [h["reason"] for h in horns(b)] == ["overtime_goal"]


def test_removing_the_sudden_death_goal_with_set_score_resumes_the_overtime():
    b = sudden_death_goal("guest")
    b.set_score("guest", 1)
    assert b.phase == "game" and b.overtime_active


def test_sudden_death_end_is_not_undone_by_the_other_team():
    # (since the undo redesign the record is persisted: another action in between no longer blocks the take-back,
    # see tests/test_undo_end.py)
    c = sudden_death_goal()
    c.goal("guest", -1)                               # not the team that scored
    assert c.phase == "final"


def test_overtime_needs_the_last_period():
    b = Scoreboard()
    b.end_game()                                      # period 1 of 3
    with pytest.raises(ValueError):
        b.start_overtime()


def test_end_game_cancels_the_intermission():
    b = Scoreboard()
    b.end_period(now=0.0)
    assert b.intermission.active
    b.end_game()
    assert not b.intermission.active and b.phase == "final"
    b.drain_events()
    b.tick(now=10_000.0)
    assert horns(b) == []


def test_period_length_change_during_overtime_is_kept_after_reset(tmp_path):
    engine, c = make(tmp_path)
    with c:
        to_final(c)
        c.post("/api/game/overtime", json={"minutes": 5}).raise_for_status()
        c.post("/api/settings", json={"period_minutes": 5}).raise_for_status()    # panel resends the shown length
        assert engine.board.clock.period_length == 300
        c.post("/api/settings", json={"period_minutes": 15}).raise_for_status()
        assert engine.board.clock.period_length == 300                           # the overtime keeps its length
        c.post("/api/reset").raise_for_status()
        assert engine.board.clock.period_length == 15 * 60


def test_correcting_the_time_after_a_sudden_death_goal_does_not_horn_again():
    b = sudden_death_goal()
    b.set_clock_display(100)
    b.end_period()
    assert horns(b) == []


# ---- undo the period end (video review): explicit action, a clock correction alone changes nothing --------

def test_clock_correction_after_the_final_buzzer_needs_the_explicit_undo():
    b = finished()
    b.start_clock()
    assert b.phase == "final" and not b.clock.running      # a plain start is still protected
    b.set_clock_display(19 * 60 + 55)
    assert b.phase == "final"                               # a clock set never reopens the game
    b.undo_period_end()
    assert b.phase == "game"
    b.set_clock_display(19 * 60 + 55)
    b.start_clock()
    assert b.clock.running and b.clock.display_seconds() > 19 * 60


def test_clock_correction_to_the_period_end_or_in_other_phases_changes_nothing():
    b = finished()
    b.set_clock_display(0 if b.clock.count_down else b.clock.period_length)   # still the end of the period
    assert b.phase == "final"
    sd = sudden_death_goal()
    sd.set_clock_display(100)                               # a sudden-death end is not undone by the clock
    assert sd.phase == "final"
    s = finished()
    s.start_shootout()
    s.set_clock_display(600)
    assert s.phase == "shootout"
    s.attempt("home", True)
    s.finish_shootout("home")
    s.set_clock_display(600)
    assert s.phase == "final" and s.shootout_winner == "home"
    o = finished()
    o.start_overtime(minutes=5)
    o.set_clock_display(60)
    assert o.phase == "game" and o.overtime_active


def test_period_length_change_in_final_is_not_a_clock_correction():
    b = finished()
    b.clock.count_down = False
    b.set_clock_display(b.clock.period_length)
    b.set_period_length(25 * 60)
    assert b.phase == "final"


def test_correcting_after_the_end_horn_lets_the_horn_sound_again():
    b = finished()
    b.undo_period_end()
    b.set_clock_display(600)
    b.drain_events()
    b.clock.start(now=0.0)
    b._last_elapsed = b.clock.elapsed(0.0)
    b.tick(now=700.0)
    assert [h["reason"] for h in horns(b)] == ["period_end"]


def test_api_clock_start_in_final_is_409_and_undo_end_makes_it_work():
    engine, client = make()
    with client:
        engine.board.period = engine.board.periods
        client.post("/api/period/end")
        assert engine.board.phase == "final"
        r = client.post("/api/clock/start")
        assert r.status_code == 409 and "undo period end" in r.json()["detail"].lower()
        assert client.post("/api/clock/toggle").json()["clock"]["running"] is False
        client.post("/api/clock", json={"display": "19:55"}).raise_for_status()
        assert client.post("/api/clock/start").status_code == 409     # the clock set alone reopens nothing
        client.post("/api/period/undo-end").raise_for_status()
        client.post("/api/clock", json={"display": "19:55"}).raise_for_status()
        assert client.post("/api/clock/start").json()["clock"]["running"] is True


def test_api_clock_period_length_goes_through_the_overtime_guard():
    engine, client = make()
    with client:
        b = engine.board
        b.period = b.periods
        b.end_period()
        b.start_overtime(minutes=5)
        client.post("/api/clock", json={"period_length": 1500}).raise_for_status()
        assert b.clock.period_length == 300.0 and b._regular_length == 1500.0
