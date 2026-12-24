"""#432 item 4: the answer to a goal (POST /api/score with a delta) carries the goal's id for the scorer pad. The answer is built
after the board lock (the lock order of #416), so another device's "Neues Spiel" can come in between: the answer then shows the
new game, and the id of a goal of the game before must not go with it."""
import threading

from guard_answer import OperatorClient as TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def site(tmp_path):
    engine = Engine(MockTransport(), Scoreboard())
    engine.board.begin_game()
    app = create_app(engine, tmp_path / "cap", data_dir=tmp_path / "data", trusted_hosts={"testclient"})
    return engine, app, TestClient(app)


def test_432_ac4_a_goal_answer_never_carries_the_id_with_another_games_state(tmp_path):
    engine, _app, c = site(tmp_path)
    c.post("/api/pregame/begin").raise_for_status()
    inner, once = engine.state, threading.Event()

    def state_after_a_reset():
        if not once.is_set():
            once.set()
            engine.board.reset()            # another device: "Neues Spiel" right after the goal's hold
        return inner()
    engine.state = state_after_a_reset
    r = c.post("/api/score", json={"team": "home", "delta": 1})
    assert r.status_code == 200 and once.is_set()
    s = r.json()
    assert s["home"]["score"] == 0 and "goal_id" not in s


def test_432_ac4_the_goal_answer_carries_its_id_when_nothing_came_between(tmp_path):
    _engine, _app, c = site(tmp_path)
    c.post("/api/pregame/begin").raise_for_status()
    s = c.post("/api/score", json={"team": "home", "delta": 1}).json()
    rows = c.get("/api/history").json()["rows"]
    assert s["home"]["score"] == 1 and s["goal_id"] == next(r["id"] for r in rows if r["kind"] == "goal")
