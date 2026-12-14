"""Issue #378 (Martin, 2026-12-13): a missed whistle let the clock run to the end of the last period (0:00 on the board,
60:00 at hockey-online). The timekeeper must set it back (0:05 left, 59:55) and play on, before "Spiel beenden".

AC1: after any period end (a middle period from its intermission, the last period tied or decided, an overtime) the
period opens again with the corrected time in one step (POST /api/period/undo-end with the time); penalties, score and
Verlauf stay consistent.
AC2: one tap and the clock dialog, no nested questions: the panel side is tests/reopen_378_check.mjs.
AC3: hockey-online learns what tk.v2 can carry: the corrected game time in the clock anchor and the second period end;
the reopen itself has no frame in tk.v2 (requested on matthiaseinig/hockey-online#1947) and stays local.
AC4: after "Spiel beenden" the game stays over (#331): no correction, with or without a time.
Effects: the game end effects (#349 song and light, #354 board) play at the real end. An explicit reopen of the final
("Uhr korrigieren" / "Drittelende rückgängig", a sudden-death goal taken back) arms them again, so the next end plays
them once; the reopen itself plays nothing, and a restore, an import or a restart still never plays them.
"""
from types import SimpleNamespace

import pytest
from clock_fakes import board_time
from fastapi.testclient import TestClient
from ho_relay_fakes import FakeRelay, wait_for
from test_multi_field_wiring import Site

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.sound.events import EventDetector
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

END = 20 * 60


@pytest.fixture
def rig(tmp_path, monkeypatch):
    """The API on a board whose time is the test's own (no engine loop: the test ticks the board)."""
    bt = board_time(monkeypatch, 100.0)
    engine = Engine(MockTransport(), Scoreboard(preset="DEB_SENIOR"), auto_send=False)
    c = TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}))
    c.post("/api/pregame/begin").raise_for_status()
    return SimpleNamespace(engine=engine, b=engine.board, c=c, bt=bt)


def ok(r, path, body=None):
    res = r.c.post(path) if body is None else r.c.post(path, json=body)
    assert res.status_code == 200, (path, res.text)
    return res.json()


def play(r, seconds):
    """The clock runs ``seconds`` (the board ticks every 0.1 s, as the engine does)."""
    for _ in range(int(round(seconds * 10))):
        r.bt.t += 0.1
        r.b.tick(now=r.bt.t)


def shown(r, elapsed):
    """The clock dialog's value for ``elapsed`` seconds played: what the board's counting direction shows."""
    v = END - elapsed if r.b.clock.count_down else elapsed
    return f"{int(v) // 60:02d}:{int(v) % 60:02d}"


def run_out(r):
    """The period runs out by the clock (the missed whistle): from 0:02 left to its end."""
    ok(r, "/api/clock", {"seconds": 2 if r.b.clock.count_down else END - 2})
    ok(r, "/api/clock/start")
    play(r, 3)


def to_last_period(r):
    for _ in range(r.b.periods - 1):
        ok(r, "/api/period/end")
        ok(r, "/api/period/next")


def history(r):
    return r.c.get("/api/history").json()["rows"]


# ---- AC1: every period end can be taken back with the corrected time, in one step ---------------------------------------
@pytest.mark.parametrize("count_down", [False, True], ids=["count_up", "count_down"])
@pytest.mark.parametrize("home,guest", [(3, 1), (2, 2)], ids=["decided", "tied"])
def test_ac1_378_after_the_last_period_the_clock_goes_back_to_0_05_left_and_play_goes_on(rig, home, guest, count_down):
    r = rig
    r.b.clock.count_down = count_down
    ok(r, "/api/score", {"team": "home", "value": home})
    ok(r, "/api/score", {"team": "guest", "value": guest})
    to_last_period(r)
    run_out(r)
    assert r.b.phase == "final" and r.b.final_reason == "period_end"
    s = ok(r, "/api/period/undo-end", {"display": shown(r, END - 5)})        # 0:05 left (19:55 counting up)
    assert s["phase"] == "game" and s["final_reason"] is None and s["period"] == r.b.periods
    assert s["clock"]["running"] is False and s["clock"]["elapsed"] == pytest.approx(END - 5)
    assert (s["home"]["score"], s["guest"]["score"]) == (home, guest)
    ok(r, "/api/clock/start")
    play(r, 3)
    assert r.b.phase == "game" and r.b.clock.running and r.b.clock.elapsed() == pytest.approx(END - 2, abs=0.05)
    play(r, 3)
    assert r.b.phase == "final" and r.b.final_reason == "period_end"
    assert (r.b.home.score, r.b.guest.score) == (home, guest)


def test_ac1_378_a_middle_period_opens_again_from_its_intermission(rig):
    r = rig
    run_out(r)                                                         # period 1 ran out: the break counts down
    assert r.b.phase == "intermission" and r.b.intermission.active and r.b.period == 1
    s = ok(r, "/api/period/undo-end", {"display": shown(r, END - 5)})
    assert s["phase"] == "game" and s["period"] == 1 and s["intermission"]["active"] is False
    assert s["clock"]["elapsed"] == pytest.approx(END - 5) and not s["clock"]["running"]
    ok(r, "/api/clock/start")
    play(r, 6)
    assert r.b.phase == "intermission" and r.b.period == 1             # the period ends again, its break follows
    ok(r, "/api/period/next")
    assert r.b.period == 2 and r.b.clock.elapsed() == 0


def test_ac1_378_an_overtime_opens_again_with_its_rules(rig):
    r = rig
    to_last_period(r)
    ok(r, "/api/period/end")                                           # tied after regulation
    ok(r, "/api/game/overtime", {"minutes": 5, "sudden_death": True})
    ok(r, "/api/clock", {"seconds": 2 if r.b.clock.count_down else 298})
    ok(r, "/api/clock/start")
    play(r, 3)
    assert r.b.phase == "final" and not r.b.overtime_active
    s = ok(r, "/api/period/undo-end", {"seconds": 5 if r.b.clock.count_down else 295})
    assert s["phase"] == "game" and s["overtime"]["active"] and s["overtime"]["sudden_death"]
    assert s["clock"]["elapsed"] == pytest.approx(295)
    ok(r, "/api/clock/start")
    play(r, 1)
    ok(r, "/api/score", {"team": "guest", "delta": 1})                 # sudden death still decides it
    assert r.b.phase == "final" and r.b.final_reason == "sudden_death"


@pytest.mark.parametrize("last", [False, True], ids=["middle", "last"])
def test_ac1_378_penalties_follow_the_corrected_time(rig, last):
    r = rig
    if last:
        ok(r, "/api/score", {"team": "home", "value": 1})
        to_last_period(r)
    ok(r, "/api/clock", {"seconds": END - 60 if not r.b.clock.count_down else 60})
    ok(r, "/api/clock/start")
    ok(r, "/api/penalty/add", {"team": "guest", "minutes": 2, "number": 17})   # 1:00 of it is left at the end
    ok(r, "/api/clock/start")                                          # the faceoff after the stop (#355)
    play(r, 61)
    assert r.b.phase == ("final" if last else "intermission")
    assert r.b.guest.penalties[0].remaining == pytest.approx(60, abs=0.05)
    ok(r, "/api/period/undo-end", {"display": shown(r, END - 5)})
    assert r.b.guest.penalties[0].remaining == pytest.approx(65, abs=0.05)    # the 5 s played again
    ok(r, "/api/clock/start")
    play(r, 6)
    assert r.b.guest.penalties[0].remaining == pytest.approx(60, abs=0.05)
    if not last:
        ok(r, "/api/period/next")
        assert r.b.guest.penalties[0].remaining == pytest.approx(60, abs=0.05)  # carried into period 2


def test_ac1_378_score_and_verlauf_show_one_end_after_the_correction(rig):
    r = rig
    ok(r, "/api/score", {"team": "home", "value": 1})
    to_last_period(r)
    run_out(r)                                                         # the wrong end at 60:00
    ok(r, "/api/period/undo-end", {"display": shown(r, END - 5)})
    ok(r, "/api/clock/start")
    play(r, 2)
    ok(r, "/api/score", {"team": "guest", "delta": 1})                 # a goal in the 5 s played again
    ok(r, "/api/score", {"team": "home", "value": 2})                  # (decided: the real end is the game end)
    ok(r, "/api/clock/start")
    play(r, 4)
    assert r.b.phase == "final" and (r.b.home.score, r.b.guest.score) == (2, 1)
    rows = history(r)
    ends = [x for x in rows if x["type"] == "period.end" and x["period"] == r.b.periods]
    assert len(ends) == 1 and ends[0]["gs"] == 3 * END                 # the period's end once, the real one
    assert len([x for x in rows if x["type"] == "game.end"]) == 1
    goal = [x for x in rows if x["kind"] == "goal" and x["side"] == "guest"]
    assert len(goal) == 1 and goal[0]["gs"] == 3 * END - 3 and goal[0]["period"] == r.b.periods
    assert rows.index(goal[0]) < rows.index(ends[0])


def test_ac1_378_a_bad_time_changes_nothing(rig):
    r = rig
    to_last_period(r)
    run_out(r)
    res = r.c.post("/api/period/undo-end", json={"display": "x5"})
    assert res.status_code in (400, 422)
    assert r.b.phase == "final" and r.b.final_reason == "period_end" and r.b.clock.elapsed() == END


def test_ac1_378_nothing_to_open_in_a_running_period_or_a_break_inside_it(rig):
    r = rig
    ok(r, "/api/clock", {"seconds": 600})
    assert r.c.post("/api/period/undo-end", json={"seconds": 500}).status_code == 409
    ok(r, "/api/intermission", {"minutes": 2})                         # a break in the middle of the period
    assert r.b.phase == "intermission" and r.b.intermission_resumes
    assert r.c.post("/api/period/undo-end", json={"seconds": 500}).status_code == 409
    assert r.b.phase == "intermission" and r.b.clock.elapsed() == pytest.approx(600)


# ---- AC4: after "Spiel beenden" nothing is corrected ---------------------------------------------------------------------
@pytest.mark.parametrize("body", [None, {"display": "19:55"}])
def test_ac4_378_after_spiel_beenden_the_clock_is_not_corrected(rig, body):
    r = rig
    ok(r, "/api/score", {"team": "home", "value": 2})
    to_last_period(r)
    run_out(r)
    ok(r, "/api/game/end")
    res = r.c.post("/api/period/undo-end") if body is None else r.c.post("/api/period/undo-end", json=body)
    assert res.status_code == 409
    assert r.b.phase == "final" and r.b.final_reason == "end_game" and r.b.clock.elapsed() == END


# ---- AC3: what hockey-online gets ----------------------------------------------------------------------------------------
@pytest.fixture
def fake():
    relay = FakeRelay()
    relay.v2 = True
    yield relay
    relay.close()


@pytest.fixture
def site(tmp_path, fake):
    s = Site(tmp_path, fake)
    yield s
    s.stop()


def test_ac3_378_the_corrected_time_goes_out_and_the_second_end_follows(site, fake):
    link = site.pair("A")
    site.online("A")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    site.ok("/api/score", {"team": "home", "value": 2})
    b = site.engine.board
    b.period = b.periods
    site.ok("/api/period/end")                                         # the wrong end (stands for the clock's)
    wait_for(lambda: [e["type"] for e in fake.stored(link)][-1:] == ["period.end"], what="first period.end")
    gs_end = 3 * END
    assert fake.stored(link)[-1]["body"]["gs"] == gs_end
    site.ok("/api/period/undo-end", {"seconds": END - 5 if not b.clock.count_down else 5})
    wait_for(lambda: (fake.room(link).anchor or {}).get("gsMs") == (gs_end - 5) * 1000, what="anchor at 59:55")
    assert fake.room(link).anchor["running"] is False
    site.ok("/api/clock/start")
    wait_for(lambda: fake.room(link).anchor["running"] is True, what="anchor running")
    site.ok("/api/period/end")                                         # the real end
    wait_for(lambda: [e["type"] for e in fake.stored(link)].count("period.end") == 2, what="second period.end")
    stored = fake.stored(link)
    assert "period.reopen" not in [e["type"] for e in stored]          # tk.v2 has no reopen frame (hockey-online#1947)
    assert stored[-1]["type"] == "period.end" and stored[-1]["body"]["period"] == b.periods


# ---- the game end effects: played at the real end, armed again by an explicit reopen ----------------------------------
def test_effects_378_a_reopened_final_plays_the_game_end_once_at_the_next_end():
    b, d = Scoreboard(preset="DEB_SENIOR"), EventDetector()
    b.begin_game()
    d.feed(b.snapshot())
    b.goal("home")
    b.period = b.periods
    d.feed(b.snapshot())
    b.end_period()
    assert "game_end" in d.feed(b.snapshot())                           # the wrong end at 60:00: the win plays
    b.undo_period_end(seconds=END - 5)
    assert d.feed(b.snapshot()) == []                                    # the correction itself plays nothing
    b.start_clock()
    d.feed(b.snapshot())
    b.end_period()
    assert d.feed(b.snapshot()).count("game_end") == 1                  # the real end plays it once
    b.end_game()
    assert "game_end" not in d.feed(b.snapshot())                       # "Spiel beenden" after it: nothing more


def test_effects_378_a_restore_into_the_open_period_still_plays_nothing():
    b, d = Scoreboard(preset="DEB_SENIOR"), EventDetector()
    b.begin_game()
    b.goal("home")
    b.period = b.periods
    b.clock.set_elapsed(END - 5)
    saved = b.export_state()
    d.feed(b.snapshot())
    b.end_period()
    assert "game_end" in d.feed(b.snapshot())
    b.import_state(saved)                                               # a restore of the open period: no reopen
    d.feed(b.snapshot())
    b.end_period()
    assert "game_end" not in d.feed(b.snapshot())
