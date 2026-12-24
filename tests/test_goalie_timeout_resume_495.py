"""Issue #495: after "Neues Spiel" by accident and "Spiel fortsetzen" the goalkeeper state and the timeout undo read the resumed
game's entries from before the resume too (``Journal.game_entries``, #445), never those of the game in between.

AC1: ``Journal.goalies()`` reflects the resumed game's goalie changes from before the resume ("Tor leer" and the goalie in net,
row deletions applied), so a later goalie change without a number carries ``known_number`` to the scoresheet.
AC2: a ``timeout.undo`` after the resume can take back a timeout from before it (local only, nothing goes out)."""
import threading

import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.journal import Journal, attach, relay_entry
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

WALL = 1_795_543_261.5
NONE = {"empty": False, "number": None}


def clock(data):
    b, j = Scoreboard(), Journal(data, wall=lambda: WALL)
    attach(b, j)
    b.timeouts_per_team = 3
    return b, j


def goalie(b, j, team, action, number=None):
    body = {"team": team, "action": action, **({"number": number} if number is not None else {})}
    with b.lock:
        return j.append(b, "goalie.change", body)


def accident_and_resume(b, j, between=None):
    """'Neues Spiel' by accident, ``between(b, j)`` in the game in between, 'Spiel fortsetzen' of the game saved before."""
    saved, first = b.export_state(), j.game
    b.reset()
    b.begin_game()
    b.start_clock()
    if between is not None:
        between(b, j)
    b.stop_clock()
    b.import_state(saved)
    assert j.game == first != j.epoch


# ---- AC1: goalies() after the resume ---------------------------------------------------------------------------------
@pytest.mark.parametrize("restart", [False, True], ids=["same-process", "restart-in-between"])
def test_495_ac1_goalies_keep_the_empty_net_and_the_goalie_from_before_the_resume(tmp_path, restart):
    b, j = clock(tmp_path)
    b.begin_game()
    b.start_clock()
    goalie(b, j, "home", "in", 30)
    goalie(b, j, "home", "empty")
    goalie(b, j, "guest", "in", 1)
    want = {"home": {"empty": True, "number": 30}, "guest": {"empty": False, "number": 1}}
    assert j.goalies() == want
    saved, first = b.export_state(), j.game
    b.reset()
    b.begin_game()
    if restart:
        b, j = clock(tmp_path)                         # a power cut in the game in between
    b.import_state(saved)                              # "Spiel fortsetzen"
    assert j.game == first != j.epoch
    assert j.goalies() == want


def test_495_ac1_a_goalie_change_of_the_game_in_between_is_not_the_resumed_games(tmp_path):
    b, j = clock(tmp_path)
    b.begin_game()
    b.start_clock()
    goalie(b, j, "home", "in", 30)
    accident_and_resume(b, j, lambda b, j: (goalie(b, j, "home", "in", 77), goalie(b, j, "guest", "empty")))
    assert j.goalies() == {"home": {"empty": False, "number": 30}, "guest": NONE}


def test_495_ac1_a_goalie_row_deleted_before_the_resume_stays_deleted(tmp_path):
    b, j = clock(tmp_path)
    b.begin_game()
    b.start_clock()
    goalie(b, j, "home", "in", 30)
    wrong = goalie(b, j, "home", "in", 31)
    with b.lock:
        j.append(b, "row.delete", {}, target=wrong["id"])
    accident_and_resume(b, j)
    assert j.goalies()["home"] == {"empty": False, "number": 30}


def test_495_ac1_a_goalie_row_of_before_the_resume_deleted_after_it(tmp_path):
    b, j = clock(tmp_path)
    b.begin_game()
    b.start_clock()
    goalie(b, j, "home", "in", 30)
    wrong = goalie(b, j, "home", "empty")
    accident_and_resume(b, j)
    with b.lock:
        j.append(b, "row.delete", {}, target=wrong["id"])
    assert j.goalies()["home"] == {"empty": False, "number": 30}


def test_495_ac1_goalie_changes_before_and_after_the_resume_in_action_order(tmp_path):
    b, j = clock(tmp_path)
    b.begin_game()
    b.start_clock()
    goalie(b, j, "home", "in", 30)
    accident_and_resume(b, j)
    goalie(b, j, "home", "empty")
    assert j.goalies()["home"] == {"empty": True, "number": 30}
    goalie(b, j, "home", "in", 35)
    assert j.goalies()["home"] == {"empty": False, "number": 35}



def test_495_ac1_the_next_game_after_a_restart_has_no_goalie_of_the_game_before(tmp_path):
    """Two games in one epoch (a restart after a game, the next one begun on the fresh board: a new number, no new epoch).
    goalies() is the game's, so the next game does not take the goalie of the one before (before #495 it did, and a goalie
    change there without a number sent that one to the next game's scoresheet)."""
    b, j = clock(tmp_path)
    b.begin_game()
    b.start_clock()
    goalie(b, j, "home", "in", 30)
    goalie(b, j, "guest", "empty")
    b.stop_clock()
    first = j.game
    b, j = clock(tmp_path)                             # the restart
    b.begin_game()
    b.start_clock()
    assert j.game != first and j.epoch == first
    assert j.goalies() == {"home": NONE, "guest": NONE}

# ---- AC1 at the API: the panel state and what reaches the scoresheet --------------------------------------------------
@pytest.fixture
def rig(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        yield c, engine, tmp_path


def ok(c, path, body=None):
    r = c.post(path, json=body)
    assert r.status_code == 200, (path, r.text)
    return r.json()


def confirmed(c, path):
    """A step that ends the game on the board, confirmed as the panel does it (409 ``game_begun`` names the game)."""
    r = c.post(path, json={})
    if r.status_code == 409:
        r = c.post(path, json={"confirm": r.json()["detail"]["confirm"]})
    assert r.status_code == 200, (path, r.text)
    return r.json()


def api_resume(rig, between=None):
    """The game on the board is stored, 'Neues Spiel' by accident (``between(c)`` there), 'Spiel fortsetzen'."""
    c, engine, data = rig
    engine.autosave(force=True)
    saved = (data / "game.json").read_bytes()
    confirmed(c, "/api/reset")
    ok(c, "/api/pregame/begin", {"override": True})
    ok(c, "/api/clock/start")
    if between is not None:
        between(c)
    ok(c, "/api/clock/stop")
    (data / "game.json").write_bytes(saved)
    return confirmed(c, "/api/game/restore")


def test_495_ac1_the_scoresheet_gets_the_goalie_from_before_the_resume(rig):
    c = rig[0]
    ok(c, "/api/pregame/begin", {"override": True})
    ok(c, "/api/clock/start")
    ok(c, "/api/goalie", {"team": "home", "action": "in", "number": 30})
    ok(c, "/api/goalie", {"team": "home", "action": "empty"})
    ok(c, "/api/clock/stop")
    st = api_resume(rig, lambda c: ok(c, "/api/goalie", {"team": "home", "action": "in", "number": 77}))
    assert st["goalies"]["home"] == {"empty": True, "number": 30}          # the panel's "Tor leer"
    out = ok(c, "/api/goalie", {"team": "home", "action": "in"})          # "Zurück ins Tor", no number typed
    j = c.app.state.journal
    e = next(x for x in j.entries() if x["id"] == out["entry_id"])
    assert e["body"].get("known_number") == 30
    assert relay_entry(e)["body"]["number"] == 30                         # not null on the scoresheet
    assert out["goalies"]["home"] == {"empty": False, "number": 30}


# ---- AC2: timeout.undo after the resume ------------------------------------------------------------------------------
def undos(j):
    return [e.get("target") for e in j.entries() if e["type"] == "timeout.undo"]


def timeout_ids(j, entries=None):
    return [e["id"] for e in (j.game_entries() if entries is None else entries) if e["type"] == "timeout"]


def test_495_ac2_an_undo_after_the_resume_takes_back_a_timeout_from_before_it(tmp_path):
    b, j = clock(tmp_path)
    b.begin_game()
    b.start_clock()
    b.call_timeout("home")
    before = timeout_ids(j)
    accident_and_resume(b, j)
    b.undo_timeout("home")
    assert undos(j) == before


def test_495_ac2_the_undo_skips_one_taken_back_before_the_resume(tmp_path):
    b, j = clock(tmp_path)
    b.begin_game()
    b.start_clock()
    b.call_timeout("home")
    b.timeout.cancel()
    b.timeout_team = None
    b.call_timeout("home")
    first, second = timeout_ids(j)
    b.undo_timeout("home")                                   # before the resume: the second one
    accident_and_resume(b, j)
    b.undo_timeout("home")
    got = [e.get("target") for e in j.game_entries() if e["type"] == "timeout.undo"]
    assert got == [second, first]


def test_495_ac2_the_undo_never_takes_back_a_timeout_of_the_game_in_between(tmp_path):
    b, j = clock(tmp_path)
    b.begin_game()
    b.start_clock()
    b.call_timeout("home")
    mine = timeout_ids(j)
    accident_and_resume(b, j, lambda b, j: b.call_timeout("home"))
    b.undo_timeout("home")
    assert undos(j) == mine


def test_495_ac2_the_verlauf_drops_the_timeout_taken_back_after_the_resume(rig):
    c, engine, _ = rig
    ok(c, "/api/pregame/begin", {"override": True})
    engine.board.timeouts_per_team = 1
    ok(c, "/api/clock/start")
    ok(c, "/api/timeout", {"team": "home"})
    ok(c, "/api/timeout/cancel", {"team": "home"})
    rows = [r for r in c.get("/api/history").json()["rows"] if r["kind"] == "timeout"]
    assert len(rows) == 1
    api_resume(rig)
    ok(c, "/api/timeout/undo", {"team": "home"})
    assert not [r for r in c.get("/api/history").json()["rows"] if r["kind"] == "timeout"]
    j = c.app.state.journal
    assert [e.get("target") for e in j.entries() if e["type"] == "timeout.undo"] == [rows[0]["id"]]
    assert all(relay_entry(e) is None for e in j.entries() if e["type"] == "timeout.undo")     # local only


def test_495_the_panel_state_reads_the_goalies_under_the_board_lock(rig, monkeypatch):
    """The state frames are built outside the board lock; ``goalies()`` now reads ``game_entries`` (older files once per
    resume, cached), so it takes the lock like every other reader of them."""
    c, engine, _ = rig
    held = []
    real = Journal.goalies

    def other_thread():
        got = engine.board.lock.acquire(blocking=False)
        if got:
            engine.board.lock.release()
        held.append(not got)

    def probe(self):
        t = threading.Thread(target=other_thread)
        t.start()
        t.join()
        return real(self)
    monkeypatch.setattr(Journal, "goalies", probe)
    engine.state()
    assert held and all(held)
