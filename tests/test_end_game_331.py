"""#331 "Spiel beenden" ends the game for good. Before it, a period end that finished the game (by the clock or "Drittel
beenden", tied or decided) keeps its exits: overtime, shootout and "Drittelende rückgängig" (final_reason "period_end").
"Spiel beenden" turns every such final into final_reason "end_game", the decided one too (it used to keep "period_end", so
the game stayed open and the Start page showed it as running). The ended game stays on the board as the final (postgame,
journal, history, the hockey-online link untouched), but it is nothing to resume: after a restart GET /api/game/saved
offers nothing and POST /api/game/restore refuses it. The Start page side (no running-game bar) is in
tests/end_game_331_check.mjs."""
import json

import pytest
from fastapi.testclient import TestClient
from ho_relay_fakes import FakeRelay, wait_for
from test_multi_field_wiring import Site

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

def finished(home, guest):
    """The last period ended by the clock: a final that still has its exits (final_reason "period_end")."""
    b = Scoreboard(preset="DEB_SENIOR")
    b.begin_game()
    b.home.score, b.guest.score = home, guest
    b.period = b.periods
    b.end_period(now=0.0)
    b.drain_events()
    assert b.phase == "final" and b.final_reason == "period_end"
    return b


def app_on(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(preset="DEB_SENIOR"))
    return engine, TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}))


def play_to_the_final(engine, c, home=3, guest=1):
    """A played game whose last period ended (decided unless the scores are equal), autosaved."""
    c.post("/api/pregame/begin").raise_for_status()
    c.post("/api/clock/start").raise_for_status()
    c.post("/api/clock/stop").raise_for_status()
    c.post("/api/score", json={"team": "home", "value": home}).raise_for_status()
    c.post("/api/score", json={"team": "guest", "value": guest}).raise_for_status()
    engine.board.period = engine.board.periods
    c.post("/api/period/end").raise_for_status()
    s = c.get("/api/state").json()
    assert s["phase"] == "final" and s["final_reason"] == "period_end"
    assert engine.autosave(force=True)


# ---- AC1: after "Spiel beenden" the game is over --------------------------------------------------------------------
@pytest.mark.parametrize("home,guest", [(3, 1), (2, 2)], ids=["decided", "tied"])
def test_ac1_331_end_game_ends_a_period_end_final_for_good(home, guest):
    b = finished(home, guest)
    v = b.version
    b.end_game()
    assert b.phase == "final" and b.final_reason == "end_game" and not b.decision_pending
    assert b.version != v                                   # a change: broadcast and autosave see the ended game
    assert (b.home.score, b.guest.score) == (home, guest)   # the result stays
    for exit_ in (b.start_overtime, b.start_shootout, b.undo_period_end):
        with pytest.raises(ValueError):
            exit_()
    assert b.phase == "final" and b.final_reason == "end_game"


def test_ac1_331_the_api_answers_the_ended_game_and_refuses_its_exits(tmp_path):
    engine, c = app_on(tmp_path)
    with c:
        play_to_the_final(engine, c)
        s = c.post("/api/game/end").json()
        assert s["phase"] == "final" and s["final_reason"] == "end_game"
        assert (s["home"]["score"], s["guest"]["score"]) == (3, 1)
        for path, body in (("/api/game/overtime", {"minutes": 5, "sudden_death": True}), ("/api/game/shootout", None),
                           ("/api/period/undo-end", None)):
            r = c.post(path) if body is None else c.post(path, json=body)
            assert r.status_code == 409, (path, r.text)
        assert c.get("/api/state").json()["final_reason"] == "end_game"


# ---- AC2: before "Spiel beenden" the exits stay ----------------------------------------------------------------------
@pytest.mark.parametrize("home,guest", [(3, 1), (2, 2)], ids=["decided", "tied"])
def test_ac2_331_before_end_game_the_period_end_keeps_overtime_shootout_and_undo(home, guest):
    b = finished(home, guest)
    b.undo_period_end()
    assert b.phase == "game"
    b = finished(home, guest)
    b.start_overtime(5, True)
    assert b.overtime_active and b.phase == "game"
    b = finished(home, guest)
    b.start_shootout()
    assert b.phase == "shootout"


# ---- AC3: history and the hockey-online link stay as they are -------------------------------------------------------
@pytest.fixture
def fake():
    relay = FakeRelay()
    yield relay
    relay.close()


@pytest.fixture
def site(tmp_path, fake):
    s = Site(tmp_path, fake)
    yield s
    s.stop()


def test_ac3_331_end_game_keeps_the_journal_one_game_end_and_the_relay_link(site, fake):
    link = site.pair("A")
    site.online("A")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    wait_for(lambda: [e["type"] for e in fake.stored(link)] == ["period.start"], what="period.start stored")
    site.ok("/api/clock/stop")
    site.ok("/api/score", {"team": "home", "value": 3})
    site.engine.board.period = site.engine.board.periods
    site.ok("/api/period/end")                                  # decided: its game.end is written here
    wait_for(lambda: [e["type"] for e in fake.stored(link)] == ["period.start", "period.end"], what="period.end stored")
    epoch = site.c.get("/api/journal").json()["head"]["epoch"]
    assert site.ok("/api/game/end")["final_reason"] == "end_game"
    j = site.c.get("/api/journal").json()
    assert j["head"]["epoch"] == epoch                          # the same game: no new journal epoch, the history keeps it
    assert [e["type"] for e in j["entries"]].count("game.end") == 1     # its own end, not a second one
    fake.host_mode("final", link)                               # hockey-online goes final and parks the link, as before
    site.c.get("/api/state").raise_for_status()
    relay = site.fields.relay("A")
    assert relay.link() is not None and relay.status()["paired"]   # "Spiel beenden" never unpairs or unlinks
    assert [e["type"] for e in fake.stored(link)] == ["period.start", "period.end"]   # nothing more is sent


# ---- AC4: a restart does not bring the ended game back -------------------------------------------------------------
@pytest.mark.parametrize("home,guest", [(3, 1), (2, 2)], ids=["decided", "tied"])
def test_ac4_331_after_a_restart_the_ended_game_is_not_offered_or_restored(tmp_path, home, guest):
    engine, c = app_on(tmp_path)
    with c:
        play_to_the_final(engine, c, home, guest)
        c.post("/api/game/end").raise_for_status()
        engine.autosave(force=True)
        saved = json.loads((tmp_path / "game.json").read_text("utf-8"))
        assert saved["phase"] == "final" and saved["final"]["reason"] == "end_game"   # the ended game is what is stored
    engine2, c2 = app_on(tmp_path)                              # the restart: a fresh board on the same data folder
    with c2:
        assert c2.get("/api/game/saved").json() is None         # no "Spiel fortsetzen"
        assert c2.post("/api/game/restore").status_code == 404
        s = c2.get("/api/state").json()
        assert s["phase"] == "game" and s["final_reason"] is None and s["pristine"]
        assert not engine2.game_blocks_update()
    assert (tmp_path / "game.json").exists()                    # kept on the card, only not offered


def test_ac4_331_an_ended_game_restored_by_the_update_resume_stays_ended():
    b = finished(3, 1)
    b.end_game()
    c = Scoreboard()
    c.import_state(json.loads(json.dumps(b.export_state())))
    assert c.phase == "final" and c.final_reason == "end_game" and not c.clock.running
    with pytest.raises(ValueError):
        c.start_overtime()
