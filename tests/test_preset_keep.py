"""Game mode change in the pregame without a reset: POST /api/preset {"key", "keep": true} (pregame setup sheet,
"Spielmodus wählen"). Allowed only in the pregame of a pristine game; 409 after "Spiel beginnen" or any game event."""
import pytest
from guard_answer import OperatorClient as TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)


@pytest.fixture
def rig(tmp_path):
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "cap")
    with TestClient(app, client=LOCAL) as c:
        yield c, engine


def rules(s):
    return s["preset"], s["periods"], s["clock"]["period_length"]


def test_mode_changes_without_resetting_the_pregame(rig):
    c, engine = rig
    assert rules(c.get("/api/state").json()) == ("DEB_SENIOR", 3, 1200)
    c.post("/api/team/home", json={"name": "Adler", "color": "#aa0000"}).raise_for_status()
    c.post("/api/pregame", json={"mode": "countdown", "minutes": 25}).raise_for_status()
    c.post("/api/pregame/start").raise_for_status()
    before = c.get("/api/state").json()
    version = before["version"] if "version" in before else None
    r = c.post("/api/preset", json={"key": "DEB_U7", "keep": True})
    assert r.status_code == 200, r.text
    s = r.json()
    assert rules(s) == ("DEB_U7", 1, 1440)                                  # period length, number of periods, mode
    assert s["pregame"]["active"] is True and s["pregame"]["mode"] == "countdown"
    assert s["pregame"]["countdown"]["state"] == "running"                  # the warm-up keeps running
    assert s["pregame"]["minutes"] == 25
    assert s["home"]["color"] == before["home"]["color"] == "#aa0000" and s["home"]["name"] == "Adler"   # teams and colours stay
    assert c.get("/api/state").json()["preset"] == "DEB_U7"
    assert version is None or s["version"] > version
    # and back, any number of times
    assert rules(c.post("/api/preset", json={"key": "DEB_SENIOR", "keep": True}).json()) == ("DEB_SENIOR", 3, 1200)


def test_the_new_mode_really_drives_the_game(rig):
    c, engine = rig
    assert c.post("/api/preset", json={"key": "DEB_U7", "keep": True}).status_code == 200
    c.post("/api/pregame/begin").raise_for_status()
    s = c.get("/api/state").json()
    assert s["periods"] == 1 and s["clock"]["period_length"] == 1440 and s["preset"] == "DEB_U7"
    assert engine.board.preset.key == "DEB_U7" and engine.board.periods == 1


def test_refused_after_spiel_beginnen(rig):
    c, engine = rig
    c.post("/api/pregame/begin").raise_for_status()
    r = c.post("/api/preset", json={"key": "DEB_U7", "keep": True})
    assert r.status_code == 409 and "pregame" in r.json()["detail"].lower()
    assert rules(c.get("/api/state").json()) == ("DEB_SENIOR", 3, 1200)


def test_refused_when_the_game_is_not_pristine(rig):
    c, engine = rig
    engine.board.home.score = 1                    # a goal cannot be entered in the pregame: only a restored game gets here
    r = c.post("/api/preset", json={"key": "DEB_U7", "keep": True})
    assert r.status_code == 409
    assert c.get("/api/state").json()["preset"] == "DEB_SENIOR"


def test_unknown_preset_and_roles(rig, tmp_path):
    c, engine = rig
    assert c.post("/api/preset", json={"key": "NOPE", "keep": True}).status_code == 404
    other = TestClient(c.app, client=("192.168.9.9", 5000))
    assert other.post("/api/preset", json={"key": "DEB_U7", "keep": True}).status_code == 401
    assert c.get("/api/state").json()["preset"] == "DEB_SENIOR"


def test_without_keep_it_still_resets(rig):
    c, engine = rig
    c.post("/api/pregame", json={"mode": "countdown"}).raise_for_status()
    c.post("/api/pregame/start").raise_for_status()
    s = c.post("/api/preset", json={"key": "DEB_U7"}).json()
    assert s["pregame"]["mode"] == "clock" and s["pregame"]["countdown"]["state"] == "ready"   # the old behaviour, unchanged


def test_not_during_eisdisco(rig):
    c, engine = rig
    c.post("/api/disco", json={"active": True}).raise_for_status()
    r = c.post("/api/preset", json={"key": "DEB_U7", "keep": True})
    assert r.status_code == 409
    assert c.get("/api/state").json()["disco"]["active"] is True


def test_the_board_gets_the_new_mode(rig):
    c, engine = rig
    engine._refresh = False
    c.post("/api/preset", json={"key": "DEB_U7", "keep": True}).raise_for_status()
    assert engine._refresh is True                   # time, score and penalties go out again like after a mode select
