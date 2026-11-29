"""What a test or practice game keeps when the switch to the next game is refused: a card that
takes no journal pointer, a clock that started during the read, crests the refused read stored."""
import errno

import pytest
from fastapi.testclient import TestClient

import stadionuhr.journal as jm
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import PUBLIC_ID, FakeHo, snapshot

REAL_ID = "ZyXwVuTsRqPoNmLkJiHgFe"
REAL = {"home": {"name": "ERC Westwald", "short": "ERC", "bg": "#123456", "fg": "#ffffff", "colorsChosen": True,
                 "logo": "/logos/team/21.png"},
        "away": {"name": "TSV Ostheim", "short": "TSV", "bg": "#654321", "fg": "#ffffff", "colorsChosen": True,
                 "logo": "/logos/team/22.png"}}


@pytest.fixture
def rig(tmp_path):
    fake = FakeHo()
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=fake)) as c:
        yield c, fake, engine, tmp_path


def files(tmp, sub):
    t = tmp / sub
    return sorted(str(p.relative_to(t)) for p in t.rglob("*") if p.is_file()) if t.exists() else []


def pointer_fails(monkeypatch, times=2):
    """The next ``times`` journal pointer saves raise ENOSPC (any other atomic write goes through)."""
    left, real = [times], jm.atomic_write_json

    def fake(path, data, *a, **k):
        if str(path).endswith("current.json") and left[0] > 0:
            left[0] -= 1
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(path, data, *a, **k)
    monkeypatch.setattr(jm, "atomic_write_json", fake)


@pytest.mark.parametrize("kind", ["practice", "ho-test"])
def test_a_real_link_on_a_card_without_pointer_changes_nothing(rig, monkeypatch, kind):
    c, fake, _engine, tmp = rig
    if kind == "practice":
        c.post("/api/practice/start").raise_for_status()
    else:
        fake.live[PUBLIC_ID] = snapshot()
        c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).raise_for_status()
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
    before = c.get("/api/state").json()
    kept = (files(tmp, "ho/test"), files(tmp, "crests"))
    fake.live[REAL_ID] = snapshot(**REAL)
    pointer_fails(monkeypatch)
    r = c.post("/api/ho/game", json={"ref": REAL_ID})
    monkeypatch.undo()
    assert r.status_code == 503 and r.json()["detail"]["code"] == "journal_error", r.text
    assert "weiter" in r.json()["detail"]["message"]
    after = c.get("/api/state").json()
    assert after["home"]["score"] == 1 and after["pregame"]["active"] is False       # the board was not reset
    assert all(after[k] == before[k] for k in ("home", "guest", "pregame", "ho"))
    assert after["journal"]["test"] == before["journal"]["test"] and after["journal"]["epoch"] == before["journal"]["epoch"]
    assert (files(tmp, "ho/test"), files(tmp, "crests")) == kept                       # no link, no crest left behind
    r = c.post("/api/ho/game", json={"ref": REAL_ID})                                  # the card is back: it works
    assert r.status_code == 200 and r.json()["journal"]["test"] is None


def test_a_test_link_over_a_practice_on_a_card_without_pointer_changes_nothing(rig, monkeypatch):
    c, fake, _engine, tmp = rig
    c.post("/api/practice/start").raise_for_status()
    before = c.get("/api/state").json()
    kept = (files(tmp, "ho/test"), files(tmp, "crests"))
    fake.live[PUBLIC_ID] = snapshot()
    pointer_fails(monkeypatch)
    r = c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True})
    monkeypatch.undo()
    assert r.status_code == 503 and r.json()["detail"]["code"] == "journal_error", r.text
    after = c.get("/api/state").json()
    assert after["journal"]["test"] == "practice" and after["journal"]["epoch"] == before["journal"]["epoch"]
    assert after["ho"] == {"linked": False} and after["home"] == before["home"] and after["guest"] == before["guest"]
    assert (files(tmp, "ho/test"), files(tmp, "crests")) == kept


def test_a_test_link_refused_after_the_read_leaves_no_link_and_no_crest(rig):
    """The clock started while the read ran: the after-read check refuses (409), nothing of the read stays."""
    c, fake, engine, tmp = rig
    fake.live[PUBLIC_ID] = snapshot()
    kept = (files(tmp, "ho"), files(tmp, "crests"))
    svc = c.app.state.ho
    orig = svc._read_all

    def slow(copy, first):
        out = orig(copy, first=first)
        engine.board.set_score("home", 1)
        return out
    svc._read_all = slow
    try:
        r = c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True})
    finally:
        svc._read_all = orig
    assert r.status_code == 409 and r.json()["detail"]["code"] == "game_running", r.text
    s = c.get("/api/state").json()
    assert s["ho"] == {"linked": False} and s["journal"]["test"] is None
    assert (files(tmp, "ho"), files(tmp, "crests")) == kept


def test_ending_a_hockey_online_test_clears_only_the_side_it_named(rig):
    c, fake, _engine, _tmp = rig
    fake.live[PUBLIC_ID] = snapshot(away={"name": "", "short": "", "bg": None, "fg": None, "colorsChosen": False,
                                          "logo": None})
    s = c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).json()
    assert s["home"]["name"] == "EV Nordstadt"
    c.post("/api/team/guest", json={"name": "Eigene Gaeste"}).raise_for_status()
    s = c.post("/api/ho/test/end").json()
    assert s["guest"]["name"] == "Eigene Gaeste" and s["home"]["name"] is None
