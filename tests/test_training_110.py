"""Training mit Wechselhupe (#110): the running training changes its duration and horn interval over the existing
settings routes; a clock that has not started shows the full new length (longer and shorter)."""
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def make():
    board = Scoreboard()
    engine = Engine(MockTransport(), board, auto_send=False)
    engine.board = board
    return engine, TestClient(create_app(engine, "captures", trusted_hosts={"testclient"}))


def test_training_duration_and_interval_change_while_running():
    engine, c = make()
    with c:
        s = c.post("/api/preset", json={"key": "TRAINING"}).json()
        assert s["clock"]["period_length"] == 3600 and s["horns"]["shift_enabled"]
        for minutes in (30, 45, 20, 60):          # shorter and longer, before the first start
            s = c.post("/api/settings", json={"period_minutes": minutes}).json()
            assert s["clock"]["period_length"] == minutes * 60
            assert s["clock"]["display"].startswith(f"{minutes}:00"), (minutes, s["clock"]["display"])
        c.post("/api/clock/toggle")                # running training: the change keeps the horn on
        s = c.post("/api/horns", json={"shift_interval_s": 90}).json()
        assert s["horns"]["shift_interval_s"] == 90 and s["horns"]["shift_enabled"]
        assert c.post("/api/horns", json={"shift_interval_s": 5}).status_code == 422
        s = c.post("/api/settings", json={"period_minutes": 30}).json()
        assert s["clock"]["period_length"] == 1800


def _play(engine, c, played_s, key="TRAINING"):
    """A game of the preset with 20 min and ``played_s`` seconds on the (stopped) clock."""
    c.post("/api/preset", json={"key": key})
    c.post("/api/settings", json={"period_minutes": 20})
    engine.board.clock.set_elapsed(played_s)
    engine.board._last_elapsed = played_s


def test_training_dialog_keeps_the_played_time_when_running():
    engine, c = make()
    with c:
        _play(engine, c, 1)                          # 19:59 left
        engine.board.clock.start()
        s = c.post("/api/settings", json={"period_minutes": 60, "keep_played": True}).json()
        assert s["clock"]["period_length"] == 3600 and s["clock"]["display"].startswith("59:5"), s["clock"]["display"]
        assert s["clock"]["running"]
        s = c.post("/api/settings", json={"period_minutes": 10, "keep_played": True}).json()
        assert s["clock"]["display"].startswith("09:5"), s["clock"]["display"]


def test_training_dialog_shrinking_below_played_ends_the_period():
    engine, c = make()
    with c:
        _play(engine, c, 12 * 60)
        s = c.post("/api/settings", json={"period_minutes": 10, "keep_played": True}).json()
        assert s["phase"] == "final" and s["clock"]["period_length"] == 600
        assert s["clock"]["display"].startswith("00:00"), s["clock"]["display"]


def test_keep_played_is_for_the_training_only():
    engine, c = make()
    with c:
        _play(engine, c, 60, key="DEB_SENIOR")
        # a counting-down game clock: without the route's TRAINING guard keep_played would show 24:00 here
        engine.board.clock.count_down = True
        before = c.get("/api/state").json()["clock"]["display"]
        assert before.startswith("19:00"), before
        s = c.post("/api/settings", json={"period_minutes": 25, "keep_played": True}).json()
        assert s["phase"] == "game" and s["clock"]["period_length"] == 1500
        assert s["clock"]["display"].startswith("19:00"), s["clock"]["display"]   # unchanged behaviour: shown time kept


def test_the_dialogs_offer_exactly_the_range_the_routes_accept():
    """#163: "any time" is the whole range of /api/settings and /api/horns, in steps of one minute. A changed limit on the server
    must reach the dialogs (trainingmode.js MINUTES, INTERVAL_S)."""
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "stadionuhr/web/panel/trainingmode.js").read_text("utf-8")
    nums = {name: {k: int(v) for k, v in re.findall(r"(\w+): (\d+)", re.search(rf"export const {name} = \{{([^}}]*)\}}", src).group(1))}
            for name in ("MINUTES", "INTERVAL_S")}
    assert nums["MINUTES"]["step"] == 1
    engine, c = make()
    with c:
        assert c.post("/api/preset", json={"key": "TRAINING"}).status_code == 200
        for path, key, r, below in (("/api/settings", "period_minutes", nums["MINUTES"], 0), ("/api/horns", "shift_interval_s", nums["INTERVAL_S"], 9)):
            for ok in (r["min"], r["max"]):
                assert c.post(path, json={key: ok}).status_code == 200, (path, ok)
            assert c.post(path, json={key: below}).status_code == 422 and r["min"] - below == 1
            assert c.post(path, json={key: r["max"] + 1}).status_code == 422, (path, r["max"] + 1)
