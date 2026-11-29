"""HTTP API of the Eisplan: roles, write-only secret address, backup, no network."""
import io
import json
import zipfile

import pytest
from eisplan_fakes import SAMPLE, URL, Clock, Feed
from fastapi.testclient import TestClient
from sound_fakes import make_service

from stadionuhr import backup as backup_mod
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    feed = Feed(SAMPLE)
    monkeypatch.setattr("stadionuhr.eisplan.service.fetch", feed)       # the default fetcher: nothing reaches a network
    monkeypatch.setattr("stadionuhr.eisplan.service._now", Clock())
    app = create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "captures", data_dir=tmp_path / "data",
                     sound=make_service(tmp_path / "snd"))
    clients = []

    def client(host=LOCAL, admin=False):
        c = TestClient(app, client=host)
        c.__enter__()
        clients.append(c)
        if admin:
            assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        return c
    yield client, app, feed, tmp_path / "data"
    for c in clients:
        c.__exit__(None, None, None)


def configure(admin, svc, url=URL):
    r = admin.post("/api/eisplan/config", json={"url": url})
    assert r.status_code == 200, r.text
    assert svc.refresh() is True          # the thread may race; the refresh lock makes a second call harmless
    return r


def test_roles(rig):
    client, *_ = rig
    viewer, op = client(OTHER), client()
    for method, path in [("post", "/api/eisplan/refresh"), ("post", "/api/eisplan/config")]:
        assert getattr(viewer, method)(path).status_code == 401, path
    for path in ("/api/eisplan", "/api/eisplan/status"):          # public: visible without login (owner 2026-11-23)
        assert viewer.get(path).status_code == 200, path
    r = op.post("/api/eisplan/config", json={"url": URL})
    assert r.status_code == 401 and r.json() == {"detail": "admin required"}
    assert op.get("/api/eisplan/status").status_code == 200 and op.get("/api/eisplan").status_code == 200


def test_public_reads_show_details_but_never_the_feed_address(rig):
    client, app, *_ = rig
    admin, viewer = client(admin=True), client(OTHER)
    configure(admin, app.state.eisplan)
    day = viewer.get("/api/eisplan", params={"date": "2026-11-28"}).json()
    assert day["entries"] and day["entries"][0]["home"] == "ESV Türkheim"
    st = viewer.get("/api/eisplan/status")
    assert st.json()["url"] == "set" and st.json()["host"] == "calendar.example.invalid"
    assert "SECRETTOKEN" not in st.text and "private-" not in st.text
    assert "SECRETTOKEN" not in viewer.get("/api/eisplan", params={"date": "2026-11-28"}).text


def test_cross_origin_config_refused(rig):
    client, *_ = rig
    admin = client(admin=True)
    r = admin.post("/api/eisplan/config", json={"url": URL}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_secret_is_write_only(rig, caplog):
    client, app, _, data = rig
    admin, op = client(admin=True), client()
    r = configure(admin, app.state.eisplan)
    assert r.json()["url"] == "set" and r.json()["host"] == "calendar.example.invalid"
    everything = [r.text, op.get("/api/eisplan/status").text, op.get("/api/eisplan?date=2026-11-28").text,
                  op.post("/api/eisplan/refresh").text, admin.get("/api/admin/state").text,
                  admin.get("/api/config").text, op.get("/api/config").text]
    for text in everything:
        assert "SECRETTOKEN" not in text and "private-" not in text
    assert "SECRETTOKEN" in (data / "config.json").read_text()          # stored in config.json, a secret section
    assert "SECRETTOKEN" not in caplog.text


def test_bad_address_refused_without_echo(rig):
    client, app, *_ = rig
    admin = client(admin=True)
    for bad in ("http://calendar.example.invalid/private-SECRETTOKEN/x.ics", "not a url SECRETTOKEN", "ftp://x/SECRETTOKEN"):
        r = admin.post("/api/eisplan/config", json={"url": bad})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_url" and "SECRETTOKEN" not in r.text
    r = admin.post("/api/eisplan/config", json={"url": "https://x.example/" + "SECRETTOKEN" * 60})
    assert r.status_code == 422 and "SECRETTOKEN" not in r.text
    r = admin.post("/api/eisplan/config", json={"url": 5})
    assert r.status_code == 422 and app.state.eisplan.url is None
    assert admin.post("/api/eisplan/config", json={"other": 1}).status_code == 422


def test_day_list_status_and_refresh(rig):
    client, app, feed, _ = rig
    admin, op = client(admin=True), client()
    st = op.get("/api/eisplan/status").json()
    assert st["configured"] is False and op.post("/api/eisplan/refresh").json()["detail"]["code"] == "not_configured"
    configure(admin, app.state.eisplan)
    day = op.get("/api/eisplan", params={"date": "2026-11-28"}).json()
    assert [e["start"][11:16] for e in day["entries"]] == ["09:00", "12:00"] and day["covered"] is True
    e = day["entries"][0]
    assert (e["type"], e["mode_kind"], e["mode"], e["age_class"], e["highlight"]) == ("game", "game", "DEB_U11_A", "U11", True)
    assert (e["home"], e["away"], e["end"][11:16]) == ("ESV Türkheim", "EV Buchloe", "11:00")
    assert op.get("/api/eisplan", params={"date": "2026-11-29"}).json()["entries"][-1]["type"] in ("public", "tournament")
    assert op.get("/api/eisplan", params={"date": "2026-12-06"}).json()["entries"][0]["mode_kind"] == "disco"
    assert op.get("/api/eisplan").status_code == 200                          # default: today
    assert op.get("/api/eisplan", params={"date": "28.11.2026"}).json()["detail"]["code"] == "bad_date"
    st = op.get("/api/eisplan/status").json()
    assert st["configured"] and st["error"] is None and st["last_fetch"] and st["events"] > 5
    r = op.post("/api/eisplan/refresh")
    assert r.status_code == 200 and r.json()["requested"] is False            # inside the one-minute gap


def test_removing_the_address(rig):
    client, app, *_ = rig
    admin = client(admin=True)
    configure(admin, app.state.eisplan)
    r = admin.post("/api/eisplan/config", json={"url": ""})
    assert r.json()["configured"] is False and app.state.eisplan.url is None
    assert admin.post("/api/eisplan/config", json={"url": None}).status_code == 200


def unzip(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_backup_holds_the_address_only_as_a_secret(rig):
    client, app, *_ = rig
    admin = client(admin=True)
    configure(admin, app.state.eisplan)
    assert "eisplan" in backup_mod.SECRET_TOP
    plain = unzip(admin.get("/api/backup").content)
    assert "SECRETTOKEN" not in b"".join(plain.values()).decode("utf-8", "replace")
    assert "eisplan-cache.json" not in plain
    full = unzip(admin.get("/api/backup", params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}).content)
    assert json.loads(full["config.json"])["eisplan"] == {"url": URL}


def test_restored_address_is_validated(rig):
    cfg_model = backup_mod._config_model()
    cfg_model.model_validate({"eisplan": {"url": URL}})
    for bad in ({"url": "http://x.example/a"}, {"url": URL, "extra": 1}, {"url": "https://x y"}, {}):
        with pytest.raises(Exception):
            cfg_model.model_validate({"eisplan": bad})


# ---- the config route never echoes its input (F1), needs the PIN session (F3), same address keeps the plan (F2) ----
SECRET_URL = "https://calendar.example.invalid/ical/x/private-SECRETTOKEN/basic.ics"
JSON = {"Content-Type": "application/json"}


@pytest.mark.parametrize("kw", [
    dict(content=json.dumps(SECRET_URL), headers=JSON),                                  # a bare string
    dict(data={"url": SECRET_URL}),                                                      # a form body
    dict(content=SECRET_URL.encode(), headers={"Content-Type": "text/plain"}),
    dict(content=json.dumps({"url": SECRET_URL}), headers={"Content-Type": "text/plain"}),
    dict(json={"url": [SECRET_URL]}), dict(json={"url": {"u": SECRET_URL}}),               # nested
    dict(json={"url": URL, "note": SECRET_URL}), dict(json={SECRET_URL: 1}),               # extra fields
    dict(json=[SECRET_URL]), dict(json={"url": 5}), dict(json={"other": 1}),
    dict(content=b'{"url": "' + SECRET_URL.encode(), headers=JSON),                        # broken JSON
    dict(content=b"[" * 3000 + SECRET_URL.encode(), headers=JSON),                         # deep nesting
    dict(content=json.dumps({"url": SECRET_URL + "/" + "x" * 9000}), headers=JSON),        # too large
    dict(content=b"\xff\xfe" + SECRET_URL.encode(), headers=JSON),                         # not UTF-8
    dict(),                                                                              # no body
], ids=lambda kw: "-".join(f"{k}" for k in kw) or "empty")
def test_no_refusal_ever_echoes_the_body(rig, kw):
    client, app, *_ = rig
    admin = client(admin=True)
    r = admin.post("/api/eisplan/config", **kw)
    assert r.status_code == 422, r.status_code
    assert "SECRETTOKEN" not in r.text and "private-" not in r.text and "calendar.example" not in r.text
    assert r.json()["detail"]["code"] in ("bad_body", "bad_url") and app.state.eisplan.url is None


def test_config_needs_the_pin_unlocked_admin_area_not_a_token(rig):
    client, app, *_ = rig
    admin = client(admin=True)
    tok = admin.post("/api/admin/tokens", json={"name": "eisplan"}).json()["token"]
    other = client(OTHER)
    auth = {"Authorization": f"Bearer {tok}"}
    r = other.post("/api/eisplan/config", json={"url": URL}, headers=auth)
    assert r.status_code == 403 and app.state.eisplan.url is None
    assert other.get("/api/eisplan/status", headers=auth).status_code == 200      # reading stays open to a token


def test_saving_the_same_address_keeps_the_plan(rig):
    client, app, feed, data = rig
    admin, op = client(admin=True), client()
    configure(admin, app.state.eisplan)
    before = op.get("/api/eisplan/status").json()
    calls = len(feed.calls)
    r = admin.post("/api/eisplan/config", json={"url": URL})
    assert r.status_code == 200 and r.json()["events"] == before["events"] > 5
    assert r.json()["last_fetch"] == before["last_fetch"] and (data / "eisplan-cache.json").exists()
    assert len(op.get("/api/eisplan", params={"date": "2026-11-28"}).json()["entries"]) == 2
    assert len(feed.calls) == calls


# ---- shutdown: the game state first, the Eisplan thread off the event loop (F12) ------------------------------------
def test_shutdown_saves_the_game_first_and_closes_the_eisplan_off_the_event_loop(tmp_path, monkeypatch):
    import asyncio

    from stadionuhr.eisplan.service import EisplanService
    order = []
    real_close = EisplanService.close

    def close(self, timeout=5.0):
        try:
            asyncio.get_running_loop()
            on_loop = True
        except RuntimeError:
            on_loop = False
        order.append(("eisplan", on_loop))
        real_close(self, timeout)
    monkeypatch.setattr(EisplanService, "close", close)
    engine = Engine(MockTransport(), Scoreboard())
    real_autosave = engine.autosave

    def autosave(*a, **k):
        order.append(("autosave", None))
        return real_autosave(*a, **k)
    monkeypatch.setattr(engine, "autosave", autosave)
    app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", sound=make_service(tmp_path / "snd"))
    with TestClient(app, client=LOCAL):
        pass
    assert ("eisplan", False) in order and ("eisplan", True) not in order
    assert order.index(("autosave", None)) < order.index(("eisplan", False))
