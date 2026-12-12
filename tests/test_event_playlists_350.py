"""Playlisten für Ereignisse (issue #350): which roles may choose the playlist of a game event and its shuffle and repeat,
that a choice survives a restart, and that every event the server knows has its label. The page itself (the entry on the
Musik tab, the rows, the calls) is tests/event_playlists_350_check.mjs.

Role rule (AC4, narrow): operator and admin change it; the operator needs no PIN (the touch panel, a paired operator or
Eismeister device). A viewer (guest, display) and a trainer phone never change a binding, and a trainer never changes
shuffle or repeat of a list that is bound to an event."""
import json
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sound_fakes import FakeClock, FakePlayer, StrictRunner, board, make_service, tile

from stadionuhr.auth import OP_COOKIE
from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.sound.board import EVENTS
from stadionuhr.sound.library import Library
from stadionuhr.sound.service import SoundService
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
PHONE = ("192.168.1.60", 4000)
GUEST = ("192.168.1.61", 4001)
PANEL = Path(__file__).resolve().parent.parent / "stadionuhr" / "web"
DE = json.loads((PANEL / "i18n" / "de.json").read_text("utf-8"))
EN = json.loads((PANEL / "i18n" / "en.json").read_text("utf-8"))


@pytest.fixture
def rig(tmp_path):
    svc = make_service(tmp_path / "snd")
    svc.put_board(board([tile("s1", svc.ids["a"]), tile("s2", svc.ids["b"])],
                        [("tor", ["s1"], "cycle"), ("pause", ["s2"], "cycle")], {"goal_home": {"playlist_id": "tor", "auto": True}}))
    app = create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "captures", data_dir=tmp_path / "data", sound=svc)
    return app, svc


def trainer(app, op) -> TestClient:
    url = op.post("/api/trainer/pairing").json()["url"]
    c = TestClient(app, client=PHONE)
    assert c.get("/t/" + url.rsplit("/t/", 1)[1], follow_redirects=False).status_code == 303 and c.cookies.get(OP_COOKIE)
    return c


def operator_phone(app, op) -> TestClient:
    """A phone paired as an operator remote (one-time QR of Admin > Fernbedienung): operator, never admin."""
    adm = TestClient(app, client=LOCAL)
    assert adm.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    url = adm.get("/api/remote").json()["url"]
    c = TestClient(app, client=GUEST)
    c.get("/r/" + url.rsplit("/r/", 1)[1], follow_redirects=False)
    assert c.cookies.get(OP_COOKIE) and c.get("/api/session").json()["role"] == "operator"
    return c


def test_350_ac4_operator_without_pin_and_admin_may_change_event_playlists(rig):
    app, svc = rig
    op = TestClient(app, client=LOCAL)
    assert op.get("/api/session").json()["role"] == "operator"          # the touch panel, no PIN
    remote = operator_phone(app, op)
    adm = TestClient(app, client=LOCAL)
    assert adm.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    for who, c in (("panel", op), ("operator phone", remote), ("admin", adm)):
        assert c.get("/api/sound/board").status_code == 200, who
        r = c.put("/api/sound/events/intermission", json={"playlist_id": "pause"})
        assert r.status_code == 200 and r.json()["playlist_id"] == "pause", who
        assert c.put("/api/sound/events/intermission", json={"playlist_id": None}).json()["playlist_id"] is None, who
        r = c.put("/api/sound/playlists/tor", json={"shuffle": True, "repeat": False})
        assert r.status_code == 200 and (r.json()["shuffle"], r.json()["repeat"]) == (True, False), who
        c.put("/api/sound/playlists/tor", json={"shuffle": False, "repeat": True}).raise_for_status()


def test_350_ac4_guest_display_and_trainer_may_not_change_event_playlists(rig):
    app, svc = rig
    op = TestClient(app, client=LOCAL)
    guest = TestClient(app, client=GUEST)                                # a guest or display browser: viewer
    assert guest.get("/api/session").json()["role"] == "viewer"
    phone = trainer(app, op)
    assert phone.get("/api/session").json()["role"] == "trainer"
    before = op.get("/api/sound/board").json()
    for who, c, code in (("guest", guest, 401), ("trainer", phone, 403)):
        assert c.get("/api/sound/board").status_code == code, who
        for ev in ("goal_home", "intermission"):
            assert c.put(f"/api/sound/events/{ev}", json={"playlist_id": "pause"}).status_code == code, (who, ev)
            assert c.put(f"/api/sound/events/{ev}", json={"playlist_id": None}).status_code == code, (who, ev)
    assert guest.put("/api/sound/playlists/tor", json={"shuffle": True}).status_code == 401
    for body in ({"shuffle": True}, {"repeat": False}):                  # "tor" plays at Tor Heim: game sound, not the trainer's
        assert phone.put("/api/sound/playlists/tor", json=body).status_code in (403, 409), body
    assert op.get("/api/sound/board").json() == before


def _restart(svc_dir: Path) -> SoundService:
    """A new sound process over the same data folder (a restart; an update keeps the data folder too)."""
    clock = FakeClock()
    lib = Library(svc_dir / "sounds", disk_free=lambda p: 10**10, probe=lambda p, e: 10_000)
    return SoundService(svc_dir, Config(svc_dir), player=FakePlayer(clock), run=StrictRunner(), clock=clock, start_thread=False,
                        library=lib, rng=random.Random(1))


def test_350_ac3_a_choice_survives_a_restart(rig, tmp_path):
    app, svc = rig
    op = TestClient(app, client=LOCAL)
    op.put("/api/sound/events/intermission", json={"playlist_id": "pause"}).raise_for_status()
    op.put("/api/sound/events/goal_home", json={"playlist_id": None}).raise_for_status()
    op.put("/api/sound/playlists/pause", json={"shuffle": True, "repeat": False}).raise_for_status()
    b = _restart(tmp_path / "snd").get_board()
    assert b["events"]["intermission"]["playlist_id"] == "pause" and b["events"]["goal_home"]["playlist_id"] is None
    pl = next(p for p in b["playlists"] if p["id"] == "pause")
    assert (pl["mode"], pl["repeat"]) == ("shuffle", False)


def test_350_ac1_ac2_the_page_has_its_words_in_both_languages():
    for key in ("sound.evPage.open", "sound.evPage.openSub", "sound.evPage.title", "sound.ev.repeat", "sound.evSay.other"):
        assert key in DE and key in EN, key
    assert DE["sound.evPage.open"] == "Playlisten für Ereignisse" == DE["sound.evPage.title"]
    assert "{event}" in DE["sound.evSay.other"] and "{what}" in DE["sound.evSay.other"]
    for ev in EVENTS:                                                    # every event the server knows (#349 adds more)
        for key in (f"sound.ev.{ev}", f"sound.evSay.{ev}"):
            assert key in DE and key in EN, key
