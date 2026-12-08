"""#262: a penalty entered by a tap on an empty penalty clock goes on exactly that row (``slot`` of add_penalty and of
/api/penalty/add). A taken row is refused (409, nothing changes) so the panel can offer the default seating; a 10 has no
clock row; a clock set back that takes the row replays the penalty on the default seating, never loses it."""
import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.journal import Journal, attach
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.test_clock_set_penalties import pens, played

REMOTE = ("192.168.1.50", 1234)


# ---- the board ----------------------------------------------------------------------------------------------------
def test_ac1_a_free_second_row_takes_the_penalty_though_the_first_is_free_too():
    b = Scoreboard()
    b.add_penalty("home", 2, 7, slot=1)
    assert pens(b) == [None, (7, 120)]
    assert not b.home.queue


def test_ac2_row_one_beside_a_running_row_two():
    b = Scoreboard()
    b.add_penalty("home", 2, 3, slot=1)
    b.add_penalty("home", 2, 4, slot=0)
    assert pens(b) == [(4, 120), (3, 120)]


def test_ac3_a_taken_row_is_refused_and_nothing_changes():
    b = Scoreboard()
    b.add_penalty("home", 2, 3)
    v = b.version
    with pytest.raises(ValueError, match="taken"):
        b.add_penalty("home", 2, 9, slot=0)
    assert pens(b) == [(3, 120), None] and not b.home.queue and b.version == v


def test_ac4_a_ten_has_no_clock_row_and_a_bad_slot_is_refused():
    b = Scoreboard()
    with pytest.raises(ValueError, match="no penalty clock"):
        b.add_penalty("home", 10, 5, slot=0)
    with pytest.raises(ValueError, match="slot must be"):
        b.add_penalty("home", 2, 5, slot=2)
    assert pens(b) == [None, None]


def test_ac5_two_plus_two_and_two_plus_ten_on_a_chosen_row():
    b = Scoreboard()
    b.add_penalty("home", 2, 6, double=True, slot=1)
    assert pens(b)[1] == (6, 120) and b.home.penalties[1].follow == 120
    b.add_penalty("guest", 2, 8, misconduct=True, slot=1)
    assert pens(b, "guest") == [None, (8, 120)]
    assert b.guest.misconducts[1] == 600                   # its 10 waits on the lamp of that row


def test_ac6_without_slot_the_default_seating_is_unchanged():
    b = Scoreboard()
    b.add_penalty("home", 2, 1)
    b.add_penalty("home", 2, 2)
    b.add_penalty("home", 2, 3)
    assert pens(b) == [(1, 120), (2, 120)] and [q.number for q in b.home.queue] == [3]


def test_ac7_a_clock_set_back_that_gives_the_row_to_an_earlier_penalty_replays_this_one_on_the_default_seating():
    b = Scoreboard()
    played(b, 100)
    b.add_penalty("home", 2, 4, slot=1)                     # at 1:40, aimed at row 2
    b.set_clock_display(50)
    b.add_penalty("home", 2, 5, slot=1)                     # entered at 0:50, before #4 in game time: row 2 is #5's
    assert pens(b) == [None, (5, 120)]
    played(b, 50)                                           # 1:40: #4 starts now, its row is taken: row 1, not lost
    assert pens(b) == [(4, 120), (5, 70)] and not b.home.queue


# ---- the API ------------------------------------------------------------------------------------------------------
@pytest.fixture
def client(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})
    with TestClient(app) as c:
        c.post("/api/pregame/begin").raise_for_status()
        c.engine = engine
        yield c


def rows(c, team="home"):
    return [p["number"] if p["remaining"] > 0 else None for p in c.get("/api/state").json()[team]["penalties"]]


def test_ac8_api_puts_the_penalty_on_the_row_and_refuses_a_taken_one_with_409(client):
    assert client.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 7, "slot": 1}).status_code == 200
    assert rows(client) == [None, 7]
    r = client.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 8, "slot": 1})
    assert r.status_code == 409 and "taken" in r.json()["detail"]
    assert rows(client) == [None, 7]
    assert client.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 8}).status_code == 200
    assert rows(client) == [8, 7]


def test_ac9_api_validates_the_slot(client):
    assert client.post("/api/penalty/add", json={"team": "home", "minutes": 2, "slot": 2}).status_code == 422
    assert client.post("/api/penalty/add", json={"team": "home", "minutes": 10, "number": 5, "slot": 0}).status_code == 400
    for bad in (True, "1", 1.0):
        assert client.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 5, "slot": bad}).status_code == 422
    assert rows(client) == [None, None]


def test_ac10_multi_field_gate_refuses_a_slot_penalty(client):
    client.engine.board.game_events_locked = lambda: True
    r = client.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 7, "slot": 0})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "multi_field"
    assert rows(client) == [None, None]


def test_ac11_a_viewer_cannot_add_a_slot_penalty(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path)
    c = TestClient(app, client=REMOTE)
    r = c.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 7, "slot": 0})
    assert r.status_code in (401, 403)
    assert not any(p.active for p in engine.board.home.penalties)


def test_ac12_the_journal_line_is_a_penalty_start_as_before(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path / "data", wall=lambda: 1_795_543_261.5, wall_ok=lambda: False)
    attach(b, j)
    b.begin_game()
    b.start_clock()
    b.add_penalty("home", 2, 7, slot=1)
    types = [e["type"] for e in j.since()]
    assert types.count("penalty.start") == 1
