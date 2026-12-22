"""#207 "Spiel abbrechen": the running game ends at once as final_reason "aborted" (Scoreboard.abort_game). Operator and same
origin only; refused (409) when no game runs or it is over; clock stopped, score kept, no horn, no undo; the journal writes the
period end (when a period was live) and a game.end with the reason; hockey-online gets the period end like for any end (the
relay has no reason field and takes no game.end, docs/API.md); the Verlauf row says aborted; autosave keeps the reason.
Since #233 the route then removes the game (tests/test_abort_game_233.py): what it answers is the fresh, idle board."""
import json

import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.history import local_rows
from stadionuhr.journal import Journal, attach, relay_entry
from stadionuhr.server import create_app
from stadionuhr.state import FINAL_REASONS, Scoreboard
from stadionuhr.transport import MockTransport

from test_undo_end import api_final, ended_by_end_game, ended_by_shootout, finished, restored, sudden_death_goal


def make(tmp_path=None, client=None):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", trusted_hosts={"testclient"}, data_dir=tmp_path)
    return engine, TestClient(app) if client is None else TestClient(app, client=client)


def running(b, seconds=300):
    b.begin_game()
    b.start_clock()
    b.clock.set_elapsed(seconds)


def rig(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5)
    attach(b, j)
    return b, j


# ---- state ---------------------------------------------------------------------------------------------------
def test_aborted_is_a_final_reason():
    assert "aborted" in FINAL_REASONS


def test_abort_in_a_running_period_stops_the_clock_and_keeps_the_score():
    b = Scoreboard()
    running(b)
    b.goal("home")
    b.goal("guest")
    b.goal("home")
    b.abort_game()
    assert b.phase == "final" and b.final_reason == "aborted"
    assert not b.clock.running
    assert (b.home.score, b.guest.score) == (2, 1)
    assert not b.decision_pending                    # no overtime or shootout offer after an abort, even when tied
    snap = b.snapshot()
    assert snap["final_reason"] == "aborted" and snap["home"]["score"] == 2


def test_abort_in_a_break_a_timeout_and_the_shootout():
    b = Scoreboard()
    running(b)
    b.end_period()
    assert b.phase == "intermission"
    b.abort_game()
    assert b.final_reason == "aborted" and not b.intermission.active
    b = Scoreboard()
    running(b)
    b.call_timeout("home")
    b.abort_game()
    assert b.final_reason == "aborted" and not b.timeout.active and b.timeout_team is None
    b = finished()
    b.start_shootout()
    b.abort_game()
    assert b.final_reason == "aborted" and not b.shootout_active


def test_abort_is_refused_in_pregame_and_when_final():
    b = Scoreboard()
    assert b.pregame_active
    with pytest.raises(ValueError):
        b.abort_game()
    assert b.phase == "game"
    for make_final in (finished, sudden_death_goal, ended_by_end_game, ended_by_shootout):
        f = make_final()
        reason = f.final_reason
        with pytest.raises(ValueError):
            f.abort_game()
        assert f.final_reason == reason              # the existing reason stays


def test_abort_sounds_no_horn_and_no_other_event():
    b = Scoreboard()
    running(b)
    b.drain_events()
    b.abort_game()
    assert [e for e in b.drain_events() if e["type"] == "horn"] == []


def test_an_aborted_game_cannot_be_reopened_and_the_clock_does_not_start():
    b = Scoreboard()
    running(b)
    b.abort_game()
    with pytest.raises(ValueError, match="aborted"):
        b.undo_period_end()
    b.start_clock()
    assert b.phase == "final" and not b.clock.running


def test_aborted_survives_autosave_and_a_new_game_clears_it():
    b = Scoreboard()
    running(b)
    b.goal("home")
    b.abort_game()
    c = restored(b)
    assert c.phase == "final" and c.final_reason == "aborted" and c.home.score == 1
    assert c.snapshot()["final_reason"] == "aborted"
    c.reset()
    assert c.final_reason is None and c.phase == "game"


# ---- journal, Verlauf, relay ---------------------------------------------------------------------------------
def test_journal_period_end_then_game_end_with_the_reason(tmp_path):
    b, j = rig(tmp_path)
    running(b, 754.6)
    b.abort_game()
    es = j.since()[-2:]
    assert [e["type"] for e in es] == ["period.end", "game.end"]
    assert es[1]["body"] == {"reason": "aborted"}
    assert [e["type"] for e in j.since()].count("game.end") == 1


def test_journal_in_a_break_has_only_the_game_end(tmp_path):
    b, j = rig(tmp_path)
    running(b, 300)
    b.end_period()
    n = len([e for e in j.since() if e["type"] == "period.end"])
    b.abort_game()
    assert [e["type"] for e in j.since()][-1] == "game.end"
    assert len([e for e in j.since() if e["type"] == "period.end"]) == n


def test_a_refused_abort_writes_nothing(tmp_path):
    b, j = rig(tmp_path)
    before = len(j.since())
    with pytest.raises(ValueError):
        b.abort_game()
    assert len(j.since()) == before


def test_verlauf_row_says_aborted(tmp_path):
    b, j = rig(tmp_path)
    running(b)
    b.abort_game()
    ends = [r for r in local_rows(j.since(), 1200) if r["kind"] == "end"]
    assert len(ends) == 1 and ends[0]["reason"] == "aborted"
    b2, j2 = rig(tmp_path / "n")
    running(b2)
    b2.end_game()
    assert [r["reason"] for r in local_rows(j2.since(), 1200) if r["kind"] == "end"] == [None]


def test_relay_gets_the_period_end_like_a_normal_end_and_no_reason(tmp_path):
    b, j = rig(tmp_path)
    running(b, 600)
    b.abort_game()
    wire = [f for f in (relay_entry(e) for e in j.since()) if f]
    assert [f["type"] for f in wire] == ["period.start", "period.end"]
    assert "reason" not in json.dumps(wire)          # the relay protocol has no reason field: the end is what a normal end sends


# ---- the route -------------------------------------------------------------------------------------------------
def test_route_aborts_a_running_game_and_then_removes_it(tmp_path):
    engine, c = make(tmp_path)
    with c:
        c.post("/api/clock/start").raise_for_status()
        c.post("/api/score", json={"team": "home", "value": 3}).raise_for_status()
        r = c.post("/api/game/abort")
        assert r.status_code == 200, r.text
        s = r.json()
        assert s["phase"] == "game" and s["final_reason"] is None and s["pregame"]["active"]     # #233: a fresh game
        assert s["home"]["score"] == 0 and not s["clock"]["running"]
        assert engine.board.is_pristine()


def test_route_refuses_when_no_game_runs_or_it_is_over(tmp_path):
    engine, c = make(tmp_path)
    with c:
        assert c.post("/api/game/abort").status_code == 409          # fresh game: pregame
        assert engine.board.phase == "game"
        api_final(c, "end_game")
        assert c.post("/api/game/abort").status_code == 409          # already over
        assert c.get("/api/state").json()["final_reason"] == "end_game"


def test_route_refuses_a_foreign_origin_and_a_viewer(tmp_path):
    engine, c = make(tmp_path)
    with c:
        c.post("/api/clock/start").raise_for_status()
        assert c.post("/api/game/abort", headers={"Origin": "http://evil.example"}).status_code == 403
        assert engine.board.phase == "game"
    engine2, v = make(tmp_path / "v", client=("192.168.1.99", 4000))
    with v:
        assert v.post("/api/game/abort").status_code in (401, 403)
        assert engine2.board.phase == "game"


def test_route_writes_the_history_entry_into_the_aborted_games_journal(tmp_path):
    engine, c = make(tmp_path)
    with c:
        c.post("/api/clock/start").raise_for_status()
        c.post("/api/score", json={"team": "guest", "value": 1}).raise_for_status()
        epoch = c.get("/api/journal").json()["head"]["epoch"]
        c.post("/api/game/abort").raise_for_status()
        old = [json.loads(line) for line in (tmp_path / "journal" / f"{epoch}.jsonl").read_text("utf-8").splitlines()]
        ends = [r for r in local_rows(old, 1200) if r["kind"] == "end"]
        assert len(ends) == 1 and ends[0]["reason"] == "aborted"
        assert c.get("/api/state").json()["final_reason"] is None        # #233: the game is gone from the board


def test_the_autosave_file_holds_the_aborted_game_which_is_not_offered(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False, autosave_path=tmp_path / "game.json")
    running(engine.board)
    engine.board.goal("home")
    engine.board.abort_game()
    assert engine.autosave(force=True)
    saved = json.loads((tmp_path / "game.json").read_text(encoding="utf-8"))
    assert saved["final"]["reason"] == "aborted" and saved["home"]["score"] == 1
    again = Engine(MockTransport(), Scoreboard(), auto_send=False, autosave_path=tmp_path / "game.json")
    assert again.offered() is None and not again.restore_saved(), "it is over (#442)"
    assert again.restore_state(saved, persist=False)             # the format holds it all the same (/api/state/import)
    assert again.board.phase == "final" and again.board.final_reason == "aborted" and again.board.home.score == 1
