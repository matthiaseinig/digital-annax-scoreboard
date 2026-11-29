"""Leaving a test or practice game for a real one, and what a running test refuses:
a real link reads hockey-online first and ends the test only when that read worked; Eisplan "Uebernehmen" and a new test
never run over a test or a real game."""
import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import PUBLIC_ID, FakeHo, snapshot

REAL_ID = "ZyXwVuTsRqPoNmLkJiHgFe"
REAL = {"home": {"name": "ERC Westwald", "short": "ERC", "bg": "#123456", "fg": "#ffffff", "colorsChosen": True,
                 "logo": "/logos/team/11.png"},
        "away": {"name": "TSV Ostheim", "short": "TSV", "bg": "#654321", "fg": "#ffffff", "colorsChosen": True,
                 "logo": "/logos/team/12.png"}}


@pytest.fixture
def rig(tmp_path):
    fake = FakeHo()
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=fake)) as c:
        yield c, fake, engine, tmp_path


def leftovers(tmp):
    t = tmp / "ho" / "test"
    return sorted(str(p.relative_to(t)) for p in t.rglob("*") if p.is_file()) if t.exists() else []


def crest_files(tmp):
    return sorted(p.name for p in (tmp / "crests").glob("*")) if (tmp / "crests").exists() else []


def start_test(c, fake, kind):
    if kind == "practice":
        s = c.post("/api/practice/start").json()
    else:
        fake.live[PUBLIC_ID] = snapshot()
        s = c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).json()
    assert s["journal"]["test"] == ("practice" if kind == "practice" else "manual-test")
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    c.post("/api/clock/start").raise_for_status()
    c.post("/api/clock/stop").raise_for_status()
    return c.get("/api/state").json()


# ---- 1. a real link during a test: read first, end the test only on success ----------------------------------------
@pytest.mark.parametrize("kind", ["practice", "ho-test"])
def test_a_real_link_that_cannot_be_read_leaves_the_test_running(rig, kind):
    c, fake, _engine, tmp = rig
    before = start_test(c, fake, kind)
    files = leftovers(tmp)
    journal_file = tmp / "ho" / "test" / "journal" / f"{before['journal']['epoch']}.jsonl"
    assert journal_file.exists()
    fake.fail[:] = ["timeout"] * 6
    r = c.post("/api/ho/game", json={"ref": REAL_ID})
    fake.fail[:] = []
    assert r.status_code == 503 and r.json()["detail"]["code"] == "offline"
    after = c.get("/api/state").json()
    assert after["journal"] == before["journal"]                       # same test journal, same epoch, same seq
    assert after["pregame"]["active"] is False and after["ho"] == before["ho"]
    assert after["home"]["name"] == before["home"]["name"] and after["guest"]["name"] == before["guest"]["name"]
    assert journal_file.exists() and leftovers(tmp) == files


@pytest.mark.parametrize("kind", ["practice", "ho-test"])
def test_a_real_link_that_reads_ends_the_test_and_keeps_the_real_sides(rig, kind):
    c, fake, _engine, tmp = rig
    before = start_test(c, fake, kind)
    fake.live[REAL_ID] = snapshot(**REAL)
    r = c.post("/api/ho/game", json={"ref": REAL_ID})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["journal"]["test"] is None and s["journal"]["epoch"] > before["journal"]["epoch"]
    assert s["ho"]["linked"] and s["ho"]["test"] is None and s["ho"]["ref"] == {"public_id": REAL_ID}
    assert s["pregame"]["active"] and leftovers(tmp) == []
    assert s["home"]["name"] == "ERC Westwald" and s["guest"]["name"] == "TSV Ostheim"   # never cleared after the apply
    assert s["home"]["logo_url"] and s["guest"]["logo_url"]
    assert len(crest_files(tmp)) == 2                                  # the real game's crests survive the test's prune
    for side in ("home", "guest"):
        assert c.get(s[side]["logo_url"]).status_code == 200


def test_a_practice_keeps_a_side_the_real_game_does_not_name(rig):
    """Practice filled no side from hockey-online: a side the real game leaves empty keeps what the operator typed."""
    c, fake, _engine, _tmp = rig
    c.post("/api/practice/start").raise_for_status()
    c.post("/api/team/guest", json={"name": "Eigene Gaeste"}).raise_for_status()
    fake.live[REAL_ID] = snapshot(home=REAL["home"], away={"name": "", "short": "", "bg": None, "fg": None,
                                                            "colorsChosen": False, "logo": None})
    s = c.post("/api/ho/game", json={"ref": REAL_ID}).json()
    assert s["journal"]["test"] is None and s["home"]["name"] == "ERC Westwald"
    assert s["guest"]["name"] == "Eigene Gaeste"


# ---- 3. a test link or a practice never runs over a game ------------------------------------------------------------
def test_a_test_link_or_a_practice_is_refused_while_a_real_game_runs(rig):
    c, fake, _engine, tmp = rig
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
    before = c.get("/api/state").json()
    assert before["home"]["score"] == 1 and before["journal"]["test"] is None
    fake.live[PUBLIC_ID] = snapshot()
    calls = len(fake.calls)
    r = c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "game_running"
    assert len(fake.calls) == calls                                    # refused before any read
    r = c.post("/api/practice/start")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "game_running"
    after = c.get("/api/state").json()
    assert after["journal"] == before["journal"] and after["home"]["score"] == 1 and after["ho"] == {"linked": False}
    assert leftovers(tmp) == [] and (tmp / "journal" / f"{before['journal']['epoch']}.jsonl").exists()


@pytest.mark.parametrize("touch", ["warmup", "begun"])
def test_a_test_link_is_refused_once_the_pregame_was_touched(rig, touch):
    c, fake, _engine, _tmp = rig
    if touch == "warmup":
        c.post("/api/pregame/start").raise_for_status()               # the warm-up countdown of a real game runs
    else:
        c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    fake.live[PUBLIC_ID] = snapshot()
    r = c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "game_running"
    assert c.post("/api/practice/start").status_code == 409


def test_a_test_link_and_a_practice_start_from_a_pristine_pregame(rig):
    c, fake, _engine, _tmp = rig
    s = c.post("/api/practice/start").json()
    assert s["journal"]["test"] == "practice"
    fake.live[PUBLIC_ID] = snapshot()
    s = c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).json()          # practice, untouched: switches
    assert s["journal"]["test"] == "manual-test"
    s = c.post("/api/practice/start").json()
    assert s["journal"]["test"] == "practice" and s["ho"] == {"linked": False}


# ---- 4. "Tafel nicht ansteuern" holds back every telegram, also the explicit ones -----------------------------------
def test_board_mute_refuses_every_explicit_board_telegram(rig):
    import time
    c, _fake, engine, _tmp = rig
    c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
    c.post("/api/ho/board-mute", json={"on": True}).raise_for_status()
    time.sleep(0.2)
    sent = list(engine.transport.sent)
    for path, body in (("/api/board/clear", {}), ("/api/send/raw", {"hex": "62 30 30"}), ("/api/send/score", {}),
                       ("/api/effects/play", {"name": "blink", "loops": 1})):
        r = c.post(path, json=body)
        assert r.status_code == 409, (path, r.status_code, r.text)
    with pytest.raises(PermissionError):
        engine.send(b"b00", wait=True)                                 # the lab commands and effects send this way
    with pytest.raises(PermissionError):
        engine.clear_board()
    time.sleep(0.3)
    assert engine.transport.sent == sent and engine.effects.current is None
    c.post("/api/ho/board-mute", json={"on": False}).raise_for_status()
    assert c.post("/api/board/clear").status_code == 200               # unmuted it works again


def test_board_mute_drops_telegrams_already_queued_and_horns_on_the_way(rig):
    import time

    from stadionuhr import protocol
    c, _fake, engine, _tmp = rig
    time.sleep(0.2)
    sent = len(engine.transport.sent)
    job = engine._tx["xp"].submit([b"queued-before-mute"], delay_s=0.3)   # e.g. a later horn blast or a hold chunk
    c.post("/api/ho/board-mute", json={"on": True}).raise_for_status()
    engine._horn("triple")                                             # a horn chain that was already started
    engine.horn_hold("h1")
    for _ in range(10):
        engine.step()
        time.sleep(0.05)
    assert job["done"].wait(1.0) and job["cancelled"]
    new = engine.transport.sent[sent:]
    horn = protocol.encode_horn(0.1)[:1]
    assert b"queued-before-mute" not in new and not any(f[:1] == horn for f in new)
