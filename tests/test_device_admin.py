"""Paired devices: admin rename (POST /api/remote/rename) and the ``paired`` flag of /api/session."""

import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

REMOTE = ("192.168.1.50", 1234)
LOCAL = ("127.0.0.1", 5555)


@pytest.fixture
def env(tmp_path):
    app = create_app(Engine(MockTransport(), Scoreboard()), "captures", data_dir=tmp_path)
    admin = TestClient(app, client=LOCAL)
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    return app, admin


def pair(app, admin, client=REMOTE):
    token = admin.get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    c = TestClient(app, client=client)
    assert c.get(f"/r/{token}", follow_redirects=False).status_code == 303
    return c


def test_paired_flag_in_session(env):
    app, admin = env
    assert TestClient(app, client=REMOTE).get("/api/session").json()["paired"] is False      # viewer
    assert TestClient(app, client=LOCAL).get("/api/session").json()["paired"] is False       # the panel itself
    assert admin.get("/api/session").json()["paired"] is False                                # admin on localhost
    phone = pair(app, admin)
    s = phone.get("/api/session").json()
    assert s["paired"] is True and s["role"] == "operator"
    s = phone.post("/api/admin/unlock", json={"pin": "0000"}).json()
    assert s["paired"] is True and s["role"] == "admin"                                      # unlock keeps it
    assert phone.post("/api/admin/lock", json={}).json()["paired"] is True
    # an override device is paired too
    code = admin.post("/api/override", json={}).json()["code"]
    other = TestClient(app, client=("192.168.1.77", 1))
    other.get(f"/o/{code}", follow_redirects=False)
    assert other.get("/api/session").json()["paired"] is True
    # a dead cookie is a viewer again
    admin.post("/api/remote/revoke", json={}).raise_for_status()
    s = phone.get("/api/session").json()
    assert s["paired"] is False and s["role"] == "viewer"


def test_admin_renames_a_device(env):
    app, admin = env
    phone = pair(app, admin)
    dev = admin.get("/api/remote").json()["devices"][0]
    r = admin.post("/api/remote/rename", json={"id": dev["id"], "name": "  Eismeister  "})
    assert r.status_code == 200
    assert [d["name"] for d in r.json()["devices"]] == ["Eismeister"]
    assert phone.get("/api/session").json()["role"] == "operator"                           # cookie still valid
    from stadionuhr.config import Config
    assert Config(app.state.config.data_dir).devices()[0]["name"] == "Eismeister"           # persisted


def test_rename_validation(env):
    app, admin = env
    pair(app, admin)
    dev_id = admin.get("/api/remote").json()["devices"][0]["id"]
    for bad in ("", "   ", "x" * 41, "a\nb", "tab\there", "\x7f"):
        assert admin.post("/api/remote/rename", json={"id": dev_id, "name": bad}).status_code == 422, repr(bad)
    assert admin.post("/api/remote/rename", json={"id": dev_id}).status_code == 422
    assert admin.post("/api/remote/rename", json={"id": dev_id, "name": "ok", "x": 1}).status_code == 422
    assert admin.post("/api/remote/rename", json={"id": "nope", "name": "Eismeister"}).status_code == 404
    assert admin.post("/api/remote/rename", json={"id": dev_id, "name": "x" * 40}).status_code == 200


def test_rename_is_admin_only(env):
    app, admin = env
    phone = pair(app, admin)
    dev_id = admin.get("/api/remote").json()["devices"][0]["id"]
    body = {"id": dev_id, "name": "Eismeister"}
    assert TestClient(app, client=("192.168.1.99", 1)).post("/api/remote/rename", json=body).status_code == 401
    assert phone.post("/api/remote/rename", json=body).status_code == 401                    # paired operator
    assert TestClient(app, client=LOCAL).post("/api/remote/rename", json=body).status_code == 401   # panel, no PIN
    assert admin.get("/api/remote").json()["devices"][0]["name"] != "Eismeister"


def test_rename_rejects_invisible_and_bidi_characters(env):
    app, admin = env
    pair(app, admin)
    dev_id = admin.get("/api/remote").json()["devices"][0]["id"]
    for bad in ("evil‮gpj.exe", "a​b", "​", "​‍⁠", "﻿name", "a b", "a b",
                "‮", "⁦x⁩", "­", " ", "　", "‎‏", "x\u0085y", "⠀​"):
        r = admin.post("/api/remote/rename", json={"id": dev_id, "name": bad})
        assert r.status_code == 422, repr(bad)
    assert admin.get("/api/remote").json()["devices"][0]["name"] != "​"
    assert admin.post("/api/remote/rename", json={"id": dev_id, "name": "Kampfgericht Süd äö"}).status_code == 200
