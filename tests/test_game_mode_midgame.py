"""Game mode change after "Spiel beginnen" (POST /api/preset {"midgame": true}, the panel asks for a confirmation first) and
"Zurück ins Pregame" (POST /api/pregame/back) while the game is pristine. Score, penalties, timeouts and the clock stay."""
import dataclasses

import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.presets import PRESETS
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)


@pytest.fixture
def rig(tmp_path):
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "cap")
    with TestClient(app, client=LOCAL) as c:
        yield c, engine


def started(c):
    c.post("/api/pregame/begin").raise_for_status()


# ---- Scoreboard ----------------------------------------------------------------------------------
def board():
    b = Scoreboard()
    b.begin_game()
    return b


def test_midgame_change_keeps_score_penalties_and_the_clock():
    b = board()
    b.goal("home")
    b.change_preset_midgame("DEB_U7")
    assert b.preset.key == "DEB_U7" and b.periods == 1 and b.clock.period_length == 1440
    assert b.home.score == 1 and b.clock.running is False


def test_in_pregame_the_midgame_call_is_the_plain_change():
    b = Scoreboard()
    assert b.pregame_active
    b.change_preset_midgame("DEB_U7")
    assert b.preset.key == "DEB_U7" and b.pregame_active


def test_unknown_mode_is_a_key_error():
    with pytest.raises(KeyError):
        board().change_preset_midgame("NOPE")


def test_back_to_pregame_only_while_pristine_and_idempotent():
    b = board()
    assert not b.pregame_active
    b.back_to_pregame()
    assert b.pregame_active and b.pregame_mode == "clock"
    b.back_to_pregame()                                       # a repeat in the pregame changes nothing
    assert b.pregame_active
    b.begin_game()
    b.home.score = 1
    with pytest.raises(ValueError):
        b.back_to_pregame()
    assert not b.pregame_active


# ---- API -------------------------------------------------------------------------------------------
def test_midgame_change_keeps_everything_and_applies_the_new_rules(rig):
    c, engine = rig
    c.post("/api/team/home", json={"name": "Adler", "color": "#aa0000"}).raise_for_status()
    started(c)
    c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
    c.post("/api/penalty", json={"team": "guest", "slot": 0, "number": 7, "minutes": 2}).raise_for_status()
    c.post("/api/timeout", json={"team": "home"}).raise_for_status()
    c.post("/api/timeout/cancel").raise_for_status()
    before = c.get("/api/state").json()
    r = c.post("/api/preset", json={"key": "DEB_U7", "midgame": True})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["preset"] == "DEB_U7" and s["periods"] == 1 and s["clock"]["period_length"] == 1440
    assert s["clock"]["running"] is False and s["pregame"]["active"] is False
    assert s["home"]["score"] == 1 and s["home"]["name"] == "Adler" and s["home"]["color"] == "#aa0000"
    assert s["guest"]["penalties"][0]["number"] == 7
    assert s["timeout"]["active"] is False and engine.board.home.timeouts_used == 1      # the used timeout stays counted
    assert engine.board.preset.key == "DEB_U7"


def test_midgame_change_after_time_was_played_cuts_the_shown_time_to_the_new_length(rig):
    c, engine = rig
    started(c)
    c.post("/api/clock/toggle").raise_for_status()
    engine.board.clock.stop()
    engine.board.clock.set_elapsed(300)                       # five minutes played
    s = c.post("/api/preset", json={"key": "DEB_U7", "midgame": True}).json()
    assert s["clock"]["elapsed"] == 300 and s["clock"]["period_length"] == 1440
    assert s["home"]["score"] == 0 and s["period"] == 1


def test_midgame_change_is_refused_while_the_clock_runs(rig):
    c, engine = rig
    started(c)
    c.post("/api/clock/toggle").raise_for_status()
    r = c.post("/api/preset", json={"key": "DEB_U7", "midgame": True})
    assert r.status_code == 409
    assert c.get("/api/state").json()["preset"] == "DEB_SENIOR"


def test_midgame_change_is_refused_after_the_game(rig):
    c, _ = rig
    started(c)
    c.post("/api/game/end").raise_for_status()
    assert c.post("/api/preset", json={"key": "DEB_U7", "midgame": True}).status_code == 409


def test_midgame_change_is_refused_during_eisdisco_and_for_unknown_or_foreign_callers(rig):
    c, _ = rig
    assert c.post("/api/preset", json={"key": "NOPE", "midgame": True}).status_code == 404
    other = TestClient(c.app, client=("192.168.9.9", 5000))
    assert other.post("/api/preset", json={"key": "DEB_U7", "midgame": True}).status_code == 401
    c.post("/api/disco", json={"active": True}).raise_for_status()
    assert c.post("/api/preset", json={"key": "DEB_U7", "midgame": True}).status_code == 409


def test_midgame_in_pregame_behaves_like_the_plain_change(rig):
    c, _ = rig
    s = c.post("/api/preset", json={"key": "DEB_U7", "midgame": True}).json()
    assert s["preset"] == "DEB_U7" and s["pregame"]["active"] is True


def test_the_board_gets_the_new_mode_midgame(rig):
    c, engine = rig
    started(c)
    engine._refresh = False
    c.post("/api/preset", json={"key": "DEB_U7", "midgame": True}).raise_for_status()
    assert engine._refresh is True


def test_back_to_pregame_after_an_accidental_begin(rig):
    c, _ = rig
    c.post("/api/team/home", json={"name": "Adler"}).raise_for_status()
    started(c)
    assert c.get("/api/state").json()["pregame"]["active"] is False
    s = c.post("/api/pregame/back").json()
    assert s["pregame"]["active"] is True and s["pregame"]["mode"] == "clock" and s["home"]["name"] == "Adler"
    assert c.post("/api/pregame/back").status_code == 200       # a repeat is harmless


def test_back_to_pregame_is_refused_once_the_game_has_been_touched(rig):
    c, _ = rig
    started(c)
    c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
    assert c.post("/api/pregame/back").status_code == 409
    assert c.get("/api/state").json()["pregame"]["active"] is False
    other = TestClient(c.app, client=("192.168.9.9", 5000))
    assert other.post("/api/pregame/back").status_code == 401


def test_back_to_pregame_is_refused_after_the_clock_ran(rig):
    c, engine = rig
    started(c)
    c.post("/api/clock/toggle").raise_for_status()
    c.post("/api/clock/toggle").raise_for_status()
    engine.board.clock.set_elapsed(5)
    assert c.post("/api/pregame/back").status_code == 409


# ---- review finding (26d4775) -------------------------------------------------------------------
def in_intermission(b, period=1):
    for _ in range(period - 1):
        b.end_period()
        b.next_period()
    b.end_period()
    assert b.phase == "intermission" and b.period == period
    return b


def test_in_an_intermission_a_mode_with_no_further_period_is_refused():
    """F2: never period 2 of 1."""
    b = in_intermission(board())
    with pytest.raises(ValueError) as e:
        b.change_preset_midgame("DEB_U7")
    assert getattr(e.value, "code", None) == "periods"
    assert b.preset.key == "DEB_SENIOR" and b.periods == 3 and b.phase == "intermission"
    b = in_intermission(board(), period=2)
    with pytest.raises(ValueError):
        b.change_preset_midgame("HOBBY_2X30")                   # period 2 of 2 is over: no period 3 of 2
    assert b.periods == 3


def test_a_mode_with_fewer_periods_than_the_current_one_is_refused():
    b = board()
    b.end_period(); b.next_period(); b.end_period(); b.next_period()
    assert b.period == 3 and b.phase == "game"
    with pytest.raises(ValueError) as e:
        b.change_preset_midgame("HOBBY_2X30")
    assert e.value.code == "periods" and b.periods == 3


def test_in_an_intermission_a_mode_with_more_periods_left_is_fine_and_the_next_period_follows_it():
    """F3: the next period takes the new length and counting direction."""
    down = dataclasses.replace(PRESETS["HOBBY_2X30"], key="CUSTOM_DOWN", count_down=True)
    b = Scoreboard(preset_lookup=lambda k: down if k == "CUSTOM_DOWN" else None)
    b.begin_game()
    in_intermission(b)
    b.change_preset_midgame("CUSTOM_DOWN")
    assert b.periods == 2 and b.phase == "intermission" and b.clock.count_down is True
    b.next_period()
    assert b.period == 2 and b.clock.count_down is True and b.clock.period_length == 1800 and b.clock.elapsed() == 0


def test_the_refusal_carries_a_code_the_panel_translates(rig):
    c, engine = rig
    started(c)
    engine.board.end_period()
    r = c.post("/api/preset", json={"key": "DEB_U7", "midgame": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "periods", r.text
    c.post("/api/clock/toggle").raise_for_status()
    r = c.post("/api/preset", json={"key": "FRIENDLY", "midgame": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "clock_running"
    c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
    r = c.post("/api/pregame/back")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_pristine"


def test_the_state_carries_the_servers_pristine_flag(rig):
    """F4: a used timeout is not pristine, also after it ended (the panel's own check missed that)."""
    c, _ = rig
    started(c)
    assert c.get("/api/state").json()["pristine"] is True
    c.post("/api/timeout", json={"team": "home"}).raise_for_status()
    c.post("/api/timeout/cancel").raise_for_status()
    assert c.get("/api/state").json()["pristine"] is False
    assert c.post("/api/pregame/back").status_code == 409


# ---- review finding (a48ead9) -------------------------------------------------------------------
def manual_pause(b, period, played=300):
    """A manual intermission in the middle of ``period``: the period is not over."""
    for _ in range(period - 1):
        b.end_period()
        b.next_period()
    b.clock.set_elapsed(played)
    b.start_intermission()
    assert b.phase == "intermission" and b.period == period and b.clock.elapsed() < b.clock.period_length
    return b


FOUR = dataclasses.replace(PRESETS["DEB_SENIOR"], key="FOUR_X_15", periods=4, period_minutes=15)


def test_a_manual_intermission_mid_last_period_allows_a_mode_with_more_periods():
    """A manual break keeps the period open (owner 2026-11-23 evening item 8); the played time is kept."""
    b = Scoreboard(preset_lookup=lambda k: FOUR if k == "FOUR_X_15" else PRESETS.get(k))
    b.begin_game()
    manual_pause(b, 3)
    b.change_preset_midgame("FOUR_X_15")
    assert b.preset.key == "FOUR_X_15" and b.period == 3 and b.phase == "intermission"
    assert b.clock.elapsed() == 300 and b.clock.period_length == b.preset.period_minutes * 60


@pytest.mark.parametrize("key", ["DEB_SENIOR", "FRIENDLY_SHORT"])
def test_a_manual_intermission_mid_last_period_allows_a_mode_with_the_same_periods(key):
    """The start after the break continues period 3, so a 3-period mode gives "period 3 of 3", never "4 of 3"."""
    b = manual_pause(board(), 3)
    b.change_preset_midgame(key)
    assert b.preset.key == key and b.periods == 3 and b.period == 3
    b.start_clock()
    assert b.period == 3 and b.phase == "game"
    b.clock.stop()


@pytest.mark.parametrize("key", ["DEB_SENIOR", "FRIENDLY_SHORT"])
def test_after_a_completed_last_period_no_mode_without_a_period_after_it(key):
    """After the clock ended period 2 of 3 the next start goes to period 3: a 2-period mode is refused there."""
    b = in_intermission(board(), period=2)
    assert not b.intermission_resumes
    with pytest.raises(ValueError) as e:
        b.change_preset_midgame("HOBBY_2X30")
    assert e.value.code == "periods"


def test_a_manual_intermission_mid_period_two_allows_a_two_period_mode_and_start_resumes():
    """Owner 2026-11-23 evening item 8: a start after a manual break in a period that is not completed continues that
    period, so a 2-period mode is fine in period 2 (it would be "period 2 of 2"), and the start stays in period 2."""
    b = manual_pause(board(), 2)
    assert b.intermission_resumes
    b.change_preset_midgame("HOBBY_2X30")
    assert b.preset.key == "HOBBY_2X30" and b.periods == 2 and b.period == 2
    b.start_clock()
    assert b.period == 2 and b.periods == 2 and b.phase == "game"
    b.clock.stop()


def test_a_manual_intermission_mid_period_three_refuses_a_two_period_mode():
    b = manual_pause(board(), 3)
    with pytest.raises(ValueError) as e:
        b.change_preset_midgame("HOBBY_2X30")
    assert e.value.code == "periods" and b.periods == 3 and b.period == 3


def test_the_manual_intermission_refusal_reaches_the_panel_as_periods(rig):
    c, engine = rig
    started(c)
    for _ in range(2):
        engine.board.end_period(); engine.board.next_period()
    engine.board.clock.set_elapsed(300)
    c.post("/api/intermission", json={}).raise_for_status()
    assert engine.board.phase == "intermission" and engine.board.period == 3
    r = c.post("/api/preset", json={"key": "HOBBY_2X30", "midgame": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "periods", r.text
    assert engine.board.periods == 3


def test_a_completed_period_still_refuses_a_mode_without_a_period_after_it():
    b = in_intermission(board(), period=2)
    with pytest.raises(ValueError) as e:
        b.change_preset_midgame("HOBBY_2X30")
    assert e.value.code == "periods" and b.periods == 3
