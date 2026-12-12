"""Issue #355 (owner 2026-12-12): a goal stops the running game clock.

AC1: a goal (+1 on the panel, in the Verlauf, the simple page, a remote command; the scorer pad only names the scorer of
a goal entered there) stops the running game clock in a period at the moment it is entered; a stopped clock stays as it is.
AC2: the stop is a normal stop: the stoppage music after the goal song (#324/#339/#349), the anchor to hockey-online,
the blink of a stopped last-minute clock (#329), the journal's ``clock.run`` as the Start/Stop key writes it.
AC3: taking a goal back (-1) never starts the clock again, a score typed in (set_score) never stops it.
AC4: the intermission and warm-up countdowns, Eisdisco and Training are untouched; a running-time mode (Bruttospielzeit,
presets.py: the clock never stops for play) keeps its clock running.
"""
import pytest
from fastapi.testclient import TestClient
from ho_relay_fakes import FakeRelay, wait_for
from test_last_minute_259 import a_frames, run, sim, start_at  # noqa: F401  (sim is a fixture)
from test_sound_background_follow import game as sound_game
from test_sound_background_follow import names

from stadionuhr import state as state_mod
from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.horelay import HoRelay
from stadionuhr.journal import Journal, attach
from stadionuhr.remote.commands import Dispatcher
from stadionuhr.server import create_app
from stadionuhr.sound.events import EventDetector
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


class FakeTime:
    def __init__(self, t=5000.0):
        self.t = t

    def monotonic(self):
        return self.t


@pytest.fixture
def ft(monkeypatch):
    f = FakeTime()
    monkeypatch.setattr(state_mod, "time", f)
    return f


def live(preset="DEB_SENIOR", elapsed=300.0, journal_dir=None):
    """A game in its first period, the clock running at ``elapsed`` seconds played."""
    b = Scoreboard(preset=preset)
    j = None
    if journal_dir is not None:
        j = Journal(journal_dir, wall=lambda: 1_795_543_261.5, wall_ok=lambda: True)
        attach(b, j)
    b.begin_game()
    b.clock.set_elapsed(elapsed)
    b.start_clock()
    b._last_elapsed = b.clock.elapsed()
    assert b.phase == "game" and b.clock.running
    return b, j


def types(j):
    return [e["type"] for e in j.since()]


# ---- AC1 ----------------------------------------------------------------------------------------------------------
def test_ac1_a_goal_stops_the_running_game_clock_at_the_moment_it_is_entered(ft):
    b, _ = live()
    ft.t += 12.3                                       # the period runs on to 5:12.3
    b.goal("home")
    assert b.clock.running is False
    assert b.clock.elapsed() == pytest.approx(312.3)   # the time at entry, not a tick before or after
    ft.t += 40                                         # the clock stands
    assert b.clock.elapsed() == pytest.approx(312.3)
    assert b.home.score == 1 and b.phase == "game"


def test_ac1_a_goal_on_a_stopped_clock_changes_nothing_on_the_clock(ft, tmp_path):
    b, j = live(journal_dir=tmp_path)
    ft.t += 5
    b.stop_clock()
    stopped_at, n = b.clock.elapsed(), len(types(j))
    ft.t += 20
    b.goal("guest")
    assert b.clock.running is False and b.clock.elapsed() == stopped_at
    assert types(j)[n:] == ["goal.mark"]               # no second stop in the journal


def test_ac1_the_score_route_stops_the_clock(tmp_path):
    """POST /api/score with a delta: the +1 of the panel's game page, of the Verlauf, of the simple page (the scorer pad
    then names the scorer of that goal: it never enters one)."""
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/clock/start").raise_for_status()
        s = c.post("/api/score", json={"team": "home", "delta": 1}).json()
        assert s["clock"]["running"] is False and s["home"]["score"] == 1 and s["goal_id"]
        entries = c.get("/api/journal").json()["entries"]
        assert [e["type"] for e in entries][-2:] == ["clock.run", "goal.mark"] and entries[-2]["body"] == {"running": False}


def test_ac1_the_remote_goal_command_stops_the_clock():
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    d = Dispatcher(engine)
    engine.board.begin_game()
    d.run("start", {})
    assert engine.board.clock.running
    d.run("goal", {"team": "guest", "delta": 1})
    assert engine.board.clock.running is False and engine.board.guest.score == 1


def test_ac1_a_clock_that_ran_out_is_left_to_the_period_end(ft):
    """A goal in the instant between the clock running out and the tick that sees it: the period ends by the clock as
    always (end horn, intermission), the goal does not freeze it at 0:00 as a stopped period that never ended."""
    b, _ = live(elapsed=1190.0)
    ft.t += 10.5                                        # past 20:00, no tick yet
    b.goal("home")
    b.tick()
    assert b.phase == "intermission" and b.home.score == 1
    assert [e["reason"] for e in b.drain_events() if e.get("type") == "horn"] == ["period_end"]


# ---- AC2 ----------------------------------------------------------------------------------------------------------
def test_ac2_the_journal_has_the_stop_of_the_start_stop_key_then_the_goal_at_its_time(ft, tmp_path):
    key, jk = live(journal_dir=tmp_path / "key")
    goal, jg = live(journal_dir=tmp_path / "goal")
    ft.t += 7.0
    key.stop_clock()                                    # the Start/Stop key
    key.goal("home")
    goal.goal("home")                                   # the same instant, the clock running
    by_key, by_goal = jk.since()[-2:], jg.since()[-2:]
    assert [e["type"] for e in by_key] == [e["type"] for e in by_goal] == ["clock.run", "goal.mark"]
    for a, z in zip(by_key, by_goal):                   # the same entries as the key and the goal one after the other
        assert a["body"] == z["body"] and (a["period"], a["elapsed"], a["gs"]) == (z["period"], z["elapsed"], z["gs"])
    assert by_goal[1]["gs"] == 307 and by_goal[1]["elapsed"] == pytest.approx(307.0)


def test_ac2_the_sound_detector_sees_the_goal_then_a_normal_clock_stop(ft):
    b, _ = live()
    det = EventDetector()
    det.feed(b.snapshot())
    ft.t += 3
    b.goal("home")
    assert det.feed(b.snapshot()) == ["goal_home", "clock_stop"]      # no jump: nothing is dropped
    assert EventDetector.in_play(b.snapshot())                         # a stoppage inside the period


@pytest.mark.parametrize("delay", [0, 3])
def test_ac2_the_goal_song_plays_then_the_stoppage_music_follows(tmp_path, delay):
    svc, g = sound_game(tmp_path, delay)               # b = goal song, c = stoppage song (10 s files)
    g.do(g.b.goal, "home")
    assert names(svc) == ["b"]                          # the goal song first, the stoppage music waits behind it
    g.time(delay * 1000 + 12_000)
    assert names(svc) == ["b", "c"]


def test_ac2_a_faceoff_after_the_goal_song_ends_the_stoppage_music(tmp_path):
    svc, g = sound_game(tmp_path, 0)
    g.do(g.b.goal, "home")
    g.time(12_000)
    assert names(svc) == ["b", "c"]
    g.do(g.b.start_clock)
    g.time(3000)
    assert [v.origin for v in svc.mixer.voices if v.layer == "music" and v.fade is None] == []


def test_ac2_hockey_online_gets_the_stop_anchor(tmp_path):
    fake = FakeRelay()
    b = Scoreboard()
    r = HoRelay(Config(tmp_path / "data"), tmp_path / "data", board=b, base=fake.base, ws_base=fake.ws_base,
                sample_s=0.02, backoff=(0.05, 0.1, 0.2), ping_first_s=0.05, ping_every_s=30.0, ack_timeout_s=2.0)
    try:
        r.start()
        link_id, code = fake.create_link()
        r.pair(code)
        room = fake.room(link_id)
        wait_for(lambda: r.status()["state"] == "online", what="online")
        a0 = wait_for(lambda: room.anchor, what="first anchor")
        b.begin_game()
        b.start_clock()
        a1 = wait_for(lambda: room.anchor if room.anchor["rev"] > a0["rev"] and room.anchor["running"] else None,
                      what="start anchor")
        b.goal("home")
        a2 = wait_for(lambda: room.anchor if room.anchor["rev"] > a1["rev"] and not room.anchor["running"] else None,
                      what="stop anchor")
        assert a2["lastStop"] is not None
    finally:
        r.close(3.0)
        fake.close()


@pytest.mark.parametrize("stop", ["key", "goal"])
def test_ac2_a_goal_in_the_last_minute_blinks_as_the_stop_key_does(sim, stop):  # noqa: F811
    ft, b, e, q = sim
    start_at(ft, b, 34.5)
    run(ft, e, q, 0.23)
    ft.t += 0.007
    stop_at = ft.t
    b.stop_clock() if stop == "key" else b.goal("home")
    run(ft, e, q, 2.0)
    after = [f for s, f in a_frames(q["xp"]) if s >= stop_at]
    assert len(after) >= 4
    on = after[0]
    blank = on[:1] + b"????" + on[5:9] + b"?" + on[10:]
    assert on.endswith(b"002\x03")                                   # the stop telegram, red lamp
    assert after == [on if i % 2 == 0 else blank for i in range(len(after))]


# ---- AC3 ----------------------------------------------------------------------------------------------------------
def test_ac3_taking_the_goal_back_leaves_the_clock_stopped(ft, tmp_path):
    b, j = live(journal_dir=tmp_path)
    ft.t += 4
    b.goal("home")
    stopped_at = b.clock.elapsed()
    assert b.clock.running is False
    ft.t += 6
    b.goal("home", -1)                                   # the panel's -1 (the undo of the goal)
    assert b.home.score == 0 and b.clock.running is False and b.clock.elapsed() == stopped_at
    assert types(j)[-3:] == ["clock.run", "goal.mark", "goal.revoke"]   # the stop is not taken back with the goal


def test_ac3_taking_a_goal_back_with_the_clock_running_does_not_stop_it(ft):
    b, _ = live()
    b.goal("home")
    b.start_clock()                                      # the faceoff after the goal
    ft.t += 8
    b.goal("home", -1)
    assert b.home.score == 0 and b.clock.running is True


def test_ac3_a_typed_score_neither_stops_nor_starts_the_clock(ft):
    b, _ = live()
    b.goal("home")
    assert b.clock.running is False
    b.set_score("home", 0)
    assert b.clock.running is False                      # a correction down does not start it
    b.start_clock()
    b.set_score("home", 3)
    b.set_score("guest", 2)
    assert b.clock.running is True and (b.home.score, b.guest.score) == (3, 2)


# ---- AC4 ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("preset", ["TRAINING", "DEB_U9_A", "DEB_U11_A"])
def test_ac4_a_running_time_mode_keeps_its_clock_running(ft, preset):
    b, _ = live(preset=preset)
    ft.t += 3
    b.goal("home")
    assert b.home.score == 1 and b.clock.running is True


def test_ac4_a_goal_in_a_break_leaves_the_intermission_countdown(ft):
    b, _ = live()
    b.goal("home")                                       # stops the game clock (AC1)
    b.start_intermission(120)                            # a break inside the period
    ft.t += 30
    b.goal("guest")
    assert b.phase == "intermission" and b.intermission.active
    assert b.intermission.remaining() == pytest.approx(90.0)
    b.start_clock()                                      # the break ends, the period goes on
    assert b.clock.running is True and b.phase == "game"


def test_ac4_the_warm_up_countdown_is_untouched(ft):
    b = Scoreboard()
    b.pregame_start()
    assert b.pregame_cd.running
    b.goal("home")                                       # (the routes refuse goals in the pregame: the board itself)
    assert b.pregame_cd.running and b.pregame_cd.remaining() == b.pregame_cd.length and not b.clock.running


@pytest.mark.parametrize("kind", ["disco", "training"])
def test_ac4_eisdisco_and_training_are_untouched(tmp_path, kind):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        c.post("/api/disco", json={"active": True, "kind": kind}).raise_for_status()
        c.post("/api/score", json={"team": "home", "delta": 1})
        assert engine.disco is True and engine.disco_kind == kind and engine.board.clock.running is False


def test_ac4_a_sudden_death_goal_still_ends_the_game_with_its_own_entries(ft, tmp_path):
    b, j = live(journal_dir=tmp_path)
    b.end_period()
    b.next_period()
    b.next_period()
    b.clock.set_elapsed(1200)
    b.end_period()
    b.start_overtime(5, sudden_death=True)
    b.start_clock()
    n = len(types(j))
    ft.t += 61
    b.goal("guest")
    assert b.phase == "final" and b.final_reason == "sudden_death" and b.clock.running is False
    assert types(j)[n:] == ["goal.mark", "period.end", "game.end"]       # as before #355: no clock.run of its own


# ---- owner extension 2026-12-12: a penalty, a goalie change and a timeout stop the clock too ----------------------
def api(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    return engine, TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}))


def faceoff(c):
    c.post("/api/pregame/begin").raise_for_status()
    c.post("/api/clock/start").raise_for_status()


def journal_types(c):
    return [e["type"] for e in c.get("/api/journal").json()["entries"]]


def test_ac5_a_penalty_stops_the_running_clock_at_the_moment_it_is_entered(ft, tmp_path):
    b, j = live(journal_dir=tmp_path)
    ft.t += 9.4
    b.add_penalty("guest", 2, number=17)
    assert b.clock.running is False and b.clock.elapsed() == pytest.approx(309.4)
    assert types(j)[-2:] == ["clock.run", "penalty.start"] and j.since()[-2]["body"] == {"running": False}
    assert j.since()[-1]["gs"] == 309


def test_ac5_the_penalty_route_and_the_remote_command_stop_the_clock(tmp_path):
    engine, c = api(tmp_path)
    with c:
        faceoff(c)
        s = c.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 4}).json()
        assert s["clock"]["running"] is False and journal_types(c)[-2:] == ["clock.run", "penalty.start"]
    eng = Engine(MockTransport(), Scoreboard(), auto_send=False)
    d = Dispatcher(eng)
    eng.board.begin_game()
    d.run("start", {})
    d.run("penalty_add", {"team": "guest", "minutes": 2})
    assert eng.board.clock.running is False


def test_ac5_a_refused_penalty_does_not_stop_the_clock(ft):
    b, _ = live()
    b.add_penalty("home", 2, number=4)
    b.start_clock()
    with pytest.raises(ValueError):
        b.add_penalty("home", 2, number=5, slot=0)          # slot 1 is taken: refused, nothing happens
    assert b.clock.running is True


def test_ac5_corrections_of_a_penalty_neither_stop_nor_start_the_clock(ft, tmp_path):
    b, j = live(journal_dir=tmp_path)
    b.add_penalty("home", 2, number=4)
    b.add_penalty("home", 2, number=5)
    b.start_clock()
    ft.t += 5
    b.edit_penalty("home", 0, remaining=100, number=9)
    b.set_penalty("home", 1, 2, 5)
    b.clear_penalty("home", 1)
    assert b.clock.running is True
    assert "clock.run" not in types(j)[-3:]
    b.stop_clock()
    b.clear_penalty("home", 0)
    assert b.clock.running is False


def test_ac5_a_penalty_played_again_after_a_clock_set_back_does_not_stop_the_clock(ft):
    b, _ = live()
    ft.t += 30
    b.add_penalty("guest", 2, number=17)              # at 5:30, stops the clock
    b.start_clock()
    ft.t += 10
    b.tick()
    b.set_clock_display(320)                           # back to 5:20: the penalty waits for its game time
    ft.t += 15                                         # the clock runs through 5:30: the penalty is played again
    b.tick()
    assert b.clock.running is True and b.guest.penalties[0].active


@pytest.mark.parametrize("preset", ["TRAINING", "DEB_U9_A"])
def test_ac5_a_running_time_mode_keeps_its_clock_running_on_a_penalty(ft, preset):
    b, _ = live(preset=preset)
    b.add_penalty("home", 2, number=4)
    assert b.clock.running is True


def test_ac6_a_goalie_change_stops_the_running_clock(tmp_path):
    engine, c = api(tmp_path)
    with c:
        faceoff(c)
        r = c.post("/api/goalie", json={"team": "home", "action": "empty"}).json()
        assert r["clock"]["running"] is False and r["entry_id"]
        assert journal_types(c)[-2:] == ["clock.run", "goalie.change"]
        c.post("/api/clock/start").raise_for_status()
        c.post("/api/goalie", json={"team": "home", "action": "in", "number": 30}).raise_for_status()
        assert engine.board.clock.running is False                      # goalie back: the same stop


def test_ac6_undo_and_correction_of_a_goalie_change_leave_the_clock(tmp_path):
    engine, c = api(tmp_path)
    with c:
        faceoff(c)
        eid = c.post("/api/goalie", json={"team": "home", "action": "empty"}).json()["entry_id"]
        c.post(f"/api/history/{eid}/correct", json={"number": 31}).raise_for_status()
        c.post(f"/api/history/{eid}/delete").raise_for_status()           # the panel's undo
        assert engine.board.clock.running is False                      # not started again
        c.post("/api/clock/start").raise_for_status()
        eid2 = c.post("/api/goalie", json={"team": "guest", "action": "empty"}).json()["entry_id"]
        c.post("/api/clock/start").raise_for_status()
        c.post(f"/api/history/{eid2}/correct", json={"delta": -2}).raise_for_status()
        c.post(f"/api/history/{eid2}/delete").raise_for_status()
        assert engine.board.clock.running is True                       # not stopped by an edit or an undo


def test_ac6_a_goalie_change_on_a_stopped_clock_writes_no_stop(tmp_path):
    engine, c = api(tmp_path)
    with c:
        faceoff(c)
        c.post("/api/clock/stop").raise_for_status()
        n = len(journal_types(c))
        c.post("/api/goalie", json={"team": "home", "action": "empty"}).raise_for_status()
        assert journal_types(c)[n:] == ["goalie.change"]


def test_ac7_a_timeout_stops_the_clock_through_the_same_stop_with_its_journal_entry(ft, tmp_path):
    b, j = live(journal_dir=tmp_path)
    ft.t += 2.5
    b.call_timeout("home")
    assert b.clock.running is False and b.clock.elapsed() == pytest.approx(302.5) and b.timeout.active
    stop, tmo = j.since()[-2:]
    assert (stop["type"], stop["body"], tmo["type"]) == ("clock.run", {"running": False}, "timeout")
    assert stop["elapsed"] == tmo["elapsed"] == pytest.approx(302.5)


def test_ac7_a_timeout_is_a_pause_also_in_a_running_time_mode(ft):
    """presets.py: running time stops only at the period end or an explicit pause; a timeout is one (a custom mode)."""
    b, _ = live(preset="TRAINING")
    b.timeouts_per_team = 1
    b.call_timeout("guest")
    assert b.clock.running is False and b.timeout.active


def test_ac7_the_sound_detector_sees_the_timeout_and_the_stop_as_before(ft):
    b, _ = live()
    det = EventDetector()
    det.feed(b.snapshot())
    b.call_timeout("home")
    assert det.feed(b.snapshot()) == ["timeout_home", "clock_stop"]


@pytest.mark.parametrize("act", ["penalty", "goalie"])
def test_ac8_a_penalty_or_goalie_change_in_eisdisco_or_a_break_changes_no_countdown(ft, act):
    b, _ = live()
    b.stop_clock()
    b.start_intermission(120)
    ft.t += 30
    if act == "penalty":
        b.add_penalty("home", 2, number=4)
    else:
        b.stop_for_game_event()
    assert b.phase == "intermission" and b.intermission.remaining() == pytest.approx(90.0) and not b.clock.running
