"""#564: the prepared game can be discarded ("Verwerfen", POST /api/pregame/discard), and the phone remote of the hobby league
pregame is the Eismeister pairing with its gates. The panel side (the button, the QR in the column, 800x480) is
``node tests/pregame_564_check.mjs``."""
import time

import pytest
from fastapi.testclient import TestClient as PlainClient

from guard_answer import OperatorClient as TestClient
from test_idle_clock import Fake

from stadionuhr.engine import Engine
from stadionuhr.journal import Journal
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def make(tmp_path):
    t = MockTransport()
    t.tx_enabled = True
    engine = Engine(t, Scoreboard(), wallclock=Fake().clock())
    app = create_app(engine, "captures", trusted_hosts={"testclient"}, data_dir=tmp_path)
    return engine, app, TestClient(app)


def prepare(c):
    """A hobby league game set up in the pregame, its warm-up countdown started (so it is on the card too)."""
    c.post("/api/preset", json={"key": "HOBBY_2X30"}).raise_for_status()
    c.post("/api/team/home", json={"name": "Beispielheim"}).raise_for_status()
    c.post("/api/team/guest", json={"name": "Musterstadt"}).raise_for_status()
    c.post("/api/pregame/start").raise_for_status()


def assert_nothing_prepared(c):
    s = c.get("/api/state").json()
    assert s["pregame"]["active"] and s["preset"] == "DEB_SENIOR"
    assert (s["home"]["name"], s["guest"]["name"]) == (None, None)
    assert s["pregame"]["countdown"]["state"] == "ready"
    assert c.get("/api/game/saved").json() is None


def test_ac1_discard_clears_teams_mode_and_countdown(tmp_path):
    engine, _app, c = make(tmp_path)
    with c:
        prepare(c)
        assert engine.autosave(force=True)
        r = c.post("/api/pregame/discard")
        assert r.status_code == 200, r.text
        assert_nothing_prepared(c)


@pytest.mark.parametrize("started", ["clock", "goal"])
def test_ac1_a_started_game_is_never_discarded(tmp_path, started):
    _engine, _app, c = make(tmp_path)
    with c:
        prepare(c)
        c.post("/api/pregame/begin").raise_for_status()
        if started == "clock":
            c.post("/api/clock/start").raise_for_status()
        else:
            c.post("/api/score", json={"team": "home", "value": 1}).raise_for_status()
        before = c.get("/api/state").json()
        r = c.post("/api/pregame/discard")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "not_pristine"
        after = c.get("/api/state").json()
        assert (after["preset"], after["home"]["name"], after["home"]["score"]) == (before["preset"], "Beispielheim", before["home"]["score"])


def play_then_go_back(c, engine, started):
    """The verifier's repros (#564 round 1): the game began and ran (the clock for a moment, or a goal), was saved, was put back to
    an untouched board (the clock back at its start, the goal taken back) and went back into the pregame: the board is pristine
    again, the game is not."""
    prepare(c)
    c.post("/api/pregame/begin").raise_for_status()
    if started == "clock":
        shown = c.get("/api/state").json()["clock"]["display"]
        c.post("/api/clock/start").raise_for_status()
        time.sleep(0.2)
        c.post("/api/clock/stop").raise_for_status()
        assert engine.autosave(force=True)
        c.post("/api/clock", json={"display": shown}).raise_for_status()
    else:
        c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
        assert engine.autosave(force=True)
        c.post("/api/score", json={"team": "home", "delta": -1}).raise_for_status()
    c.post("/api/pregame/back").raise_for_status()
    s = c.get("/api/state").json()
    assert s["pregame"]["active"] and s["pristine"], "the repro needs the board pristine in the pregame again"


@pytest.mark.parametrize("started", ["clock", "goal"])
def test_ac1_a_game_that_ran_is_never_discarded_after_going_back_to_the_pregame(tmp_path, started):
    engine, _app, c = make(tmp_path)
    with c:
        play_then_go_back(c, engine, started)
        saved = c.get("/api/game/saved").json()
        r = c.post("/api/pregame/discard")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "not_pristine", r.text
        after = c.get("/api/state").json()
        assert (after["preset"], after["home"]["name"], after["guest"]["name"]) == ("HOBBY_2X30", "Beispielheim", "Musterstadt")
        assert c.get("/api/game/saved").json()["id"] == saved["id"]


def test_ac1_the_stored_game_of_another_day_stays(tmp_path):
    engine, _app, c = make(tmp_path)
    with c:
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/score", json={"team": "guest", "value": 1}).raise_for_status()
        assert engine.autosave(force=True)
        c.post("/api/reset").raise_for_status()
        c.post("/api/pregame/discard").raise_for_status()
        assert c.get("/api/game/saved").json()["guest"] == 1


def test_ac2_after_a_restart_the_discarded_game_is_gone(tmp_path):
    engine, _app, c = make(tmp_path)
    with c:
        prepare(c)
        assert engine.autosave(force=True)
        c.post("/api/pregame/discard").raise_for_status()
    _engine, _app, again = make(tmp_path)
    with again:
        assert_nothing_prepared(again)


def test_ac4_the_code_needs_the_unlocked_admin_carries_no_pin_and_works_once(tmp_path):
    _engine, app, c = make(tmp_path)
    with c:
        assert c.post("/api/eismeister/pairing").status_code == 401          # the panel as it stands: locked
        assert PlainClient(app, client=("192.0.2.9", 1000)).post("/api/eismeister/pairing").status_code == 401
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        c.post("/api/admin/pin", json={"current": "0000", "new": "918273"}).raise_for_status()
        r = c.post("/api/eismeister/pairing")
        assert r.status_code == 200 and "918273" not in r.text
        url = r.json()["url"]
        assert "/r/" in url and "?" not in url
        path = "/r/" + url.split("/r/")[1]
        phone = PlainClient(app, client=("192.0.2.9", 1000))
        assert phone.get(path, follow_redirects=False).status_code == 303
        assert PlainClient(app, client=("192.0.2.10", 1000)).get(path, follow_redirects=False).status_code == 410


def test_ac2_after_a_restart_discard_removes_the_preparations_save(tmp_path):
    engine, _app, c = make(tmp_path)
    with c:
        prepare(c)
        assert engine.autosave(force=True)
    _engine, _app, again = make(tmp_path)
    with again:
        assert again.get("/api/game/saved").json() is not None, "the repro needs the preparation stored over the restart"
        r = again.post("/api/pregame/discard")
        assert r.status_code == 200, r.text
        assert_nothing_prepared(again)
    _engine, _app, third = make(tmp_path)
    with third:
        assert_nothing_prepared(third)


@pytest.mark.parametrize("started", ["clock", "goal", "on_board", "journal_lost"])
def test_ac2_after_a_restart_discard_keeps_the_save_of_a_game_that_ran(tmp_path, monkeypatch, started):
    engine, _app, c = make(tmp_path)
    with c:
        if started in ("on_board", "journal_lost"):     # a real game, saved while it stood at 0:1
            prepare(c)
            c.post("/api/pregame/begin").raise_for_status()
            if started == "journal_lost":    # the card took its save but not its journal: only the save says it was played
                monkeypatch.setattr(Journal, "_write", lambda *_a, **_k: (_ for _ in ()).throw(OSError(28, "No space left")))
            c.post("/api/score", json={"team": "guest", "delta": 1}).raise_for_status()
        else:                         # the repros: it ran, then went back into the pregame untouched, and was saved so (0:0 at 00:00)
            play_then_go_back(c, engine, started)
        assert engine.autosave(force=True)
        saved = c.get("/api/game/saved").json()
    monkeypatch.undo()
    _engine, _app, again = make(tmp_path)
    with again:
        r = again.post("/api/pregame/discard")
        assert r.status_code in (200, 409), r.text
        assert again.get("/api/game/saved").json()["id"] == saved["id"]
