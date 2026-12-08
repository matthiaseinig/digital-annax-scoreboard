"""Torhueterwechsel: recorded locally in the journal with the game second of the tap, state.goalies,
undo by deleting the row, refused outside a running period."""
import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


@pytest.fixture
def rig(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        yield c, engine.board


def started(c, board, period=3, elapsed=1127.0):
    c.post("/api/pregame/begin").raise_for_status()
    with board.lock:
        board.period = period
        board.clock.set_elapsed(elapsed)


def test_empty_net_and_back_with_the_tap_second(rig):
    c, board = rig
    started(c, board)
    r = c.post("/api/goalie", json={"team": "guest", "action": "empty", "elapsed": 1126})
    assert r.status_code == 200 and r.json()["goalies"]["guest"] == {"empty": True, "number": None}
    e = c.get("/api/journal").json()["entries"][-1]
    assert e["type"] == "goalie.change" and e["body"] == {"team": "guest", "action": "empty"}
    assert e["gs"] == 2 * 1200 + 1126 and e["elapsed"] == 1126.0 and e["id"] == r.json()["entry_id"]
    s = c.post("/api/goalie", json={"team": "guest", "action": "in", "number": 30}).json()
    assert s["goalies"]["guest"] == {"empty": False, "number": 30}
    rows = [x for x in c.get("/api/history").json()["rows"] if x["kind"] == "goalie"]
    assert [(x["action"], x["n"], x["clock"]) for x in rows] == [("empty", None, "18:46"), ("in", 30, "18:47")]


def test_undo_deletes_the_entry_and_the_state_follows(rig):
    c, board = rig
    started(c, board)
    eid = c.post("/api/goalie", json={"team": "home", "action": "empty"}).json()["entry_id"]
    c.post(f"/api/history/{eid}/delete").raise_for_status()
    assert c.get("/api/state").json()["goalies"]["home"]["empty"] is False


def test_refused_before_the_game_at_00_00_and_in_the_break(rig):
    c, board = rig
    assert c.post("/api/goalie", json={"team": "home", "action": "empty"}).status_code == 409       # pregame
    started(c, board, period=1, elapsed=1200)
    assert c.post("/api/goalie", json={"team": "home", "action": "empty"}).json()["detail"]["code"] == "goalie_not_now"
    c.post("/api/period/end").raise_for_status()
    assert c.post("/api/goalie", json={"team": "home", "action": "empty"}).status_code == 409       # break
    assert c.post("/api/goalie", json={"team": "home", "action": "out"}).status_code == 422
    assert [e for e in c.get("/api/journal").json()["entries"] if e["type"] == "goalie.change"] == []


def test_refill_without_a_number_clears_the_empty_net(rig):
    """#252: after "Tor leer" with no goalie number known, "in" without a number clears the empty-net state."""
    c, board = rig
    started(c, board)
    c.post("/api/goalie", json={"team": "home", "action": "empty"}).raise_for_status()
    assert c.get("/api/state").json()["goalies"]["home"] == {"empty": True, "number": None}
    r = c.post("/api/goalie", json={"team": "home", "action": "in"})
    assert r.status_code == 200 and r.json()["goalies"]["home"] == {"empty": False, "number": None}
    c.post(f"/api/history/{r.json()['entry_id']}/delete").raise_for_status()
    assert c.get("/api/state").json()["goalies"]["home"]["empty"] is True
