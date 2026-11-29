"""Admin PIN change: old PIN plus the new one twice, PIN session only,
rate limited with the unlock, every other admin session closed, one audit line without a PIN."""
import logging

import pytest
from fastapi.testclient import TestClient

from stadionuhr import auth as auth_mod
from stadionuhr.engine import Engine
from stadionuhr.netpin import NetPin
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5555)
REMOTE = ("192.168.1.77", 4321)


@pytest.fixture
def app(tmp_path):
    engine = Engine(MockTransport(), Scoreboard())
    return create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", network=NetPin.simulated())


def unlocked(app, pin="0000"):
    c = TestClient(app, client=LOCAL)
    assert c.post("/api/admin/unlock", json={"pin": pin}).status_code == 200
    return c


def test_change_closes_every_other_admin_session_and_keeps_this_one(app, caplog):
    me, other, third = unlocked(app), unlocked(app), unlocked(app)
    assert other.get("/api/session").json()["role"] == "admin"
    with caplog.at_level(logging.WARNING, logger="stadionuhr.auth"):
        r = me.post("/api/admin/pin", json={"current": "0000", "new": "4711", "repeat": "4711"})
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "admin" and r.json()["pin_is_default"] is False
    assert me.get("/api/session").json()["role"] == "admin"
    for c in (other, third):
        assert c.get("/api/session").json()["role"] == "operator"
    cfg = app.state.config
    assert cfg.verify_pin("4711") and not cfg.verify_pin("0000")
    lines = [rec.getMessage() for rec in caplog.records if "PIN changed" in rec.getMessage()]
    assert lines == ["admin PIN changed from 127.0.0.1; 2 other admin session(s) closed"]
    assert all("4711" not in rec.getMessage() and "0000" not in rec.getMessage() for rec in caplog.records)
    assert unlocked(app, "4711").get("/api/session").json()["role"] == "admin"


def test_repeat_must_match(app):
    c = unlocked(app)
    r = c.post("/api/admin/pin", json={"current": "0000", "new": "4711", "repeat": "4712"})
    assert r.status_code == 422 and "4711" not in r.text
    assert app.state.config.verify_pin("0000")


@pytest.mark.parametrize("new", ["123", "123456789", "12a4", " 1234", ""])
def test_new_pin_is_4_to_8_digits(app, new):
    c = unlocked(app)
    assert c.post("/api/admin/pin", json={"current": "0000", "new": new}).status_code == 422
    assert app.state.config.verify_pin("0000")


def test_wrong_current_pin_shares_the_unlock_lockout(app):
    c = unlocked(app)
    for _ in range(auth_mod.MAX_PIN_FAILURES):
        assert c.post("/api/admin/pin", json={"current": "9999", "new": "4711"}).status_code == 403
    assert c.post("/api/admin/pin", json={"current": "0000", "new": "4711"}).status_code == 429
    assert TestClient(app, client=LOCAL).post("/api/admin/unlock", json={"pin": "0000"}).status_code == 429
    assert app.state.config.verify_pin("0000")


def test_only_the_pin_session_changes_it(app):
    tok = unlocked(app).post("/api/admin/tokens", json={"name": "t"}).json()["token"]
    bearer = TestClient(app, client=REMOTE, headers={"Authorization": f"Bearer {tok}"})
    assert bearer.post("/api/admin/pin", json={"current": "0000", "new": "4711"}).status_code == 403
    assert TestClient(app, client=LOCAL).post("/api/admin/pin", json={"current": "0000", "new": "4711"}).status_code == 401
    assert TestClient(app, client=REMOTE).post("/api/admin/pin", json={"current": "0000", "new": "4711"}).status_code == 401
    assert app.state.config.verify_pin("0000")


def test_cross_origin_change_is_refused(app):
    c = unlocked(app)
    r = c.post("/api/admin/pin", json={"current": "0000", "new": "4711"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    assert app.state.config.verify_pin("0000")
