import json

import pytest
from fastapi.testclient import TestClient

from stadionuhr import auth as auth_mod
from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

REMOTE = ("192.168.1.50", 1234)
LOCAL = ("127.0.0.1", 5555)


def build(tmp_path, client=REMOTE, **kw):
    engine = Engine(MockTransport(), Scoreboard())
    engine.board.begin_game()   # a fresh game is in pregame, which refuses goals, penalties and timeouts
    app = create_app(engine, "captures", data_dir=tmp_path, **kw)
    return engine, app, TestClient(app, client=client)


@pytest.fixture
def remote(tmp_path):
    return build(tmp_path)


@pytest.fixture
def panel(tmp_path):
    return build(tmp_path, client=LOCAL)


def unlock(c, pin="0000"):
    return c.post("/api/admin/unlock", json={"pin": pin})


def test_roles_localhost_vs_remote(remote, panel):
    assert remote[2].get("/api/session").json()["role"] == "viewer"
    assert panel[2].get("/api/session").json()["role"] == "operator"
    s = panel[2].get("/api/session").json()
    assert s["language"] == "de" and s["pin_is_default"] is True and s["admin_until"] is None
    assert TestClient(panel[1], client=("::1", 1)).get("/api/session").json()["role"] == "operator"


def test_viewer_is_refused_game_and_lab_endpoints(remote):
    c = remote[2]
    assert c.get("/api/state").status_code == 200  # viewing stays open
    r = c.post("/api/clock/start")
    assert r.status_code == 401 and r.json() == {"detail": "operator required"}
    assert c.post("/api/score", json={"team": "home", "delta": 1}).status_code == 401
    assert c.post("/api/reset").status_code == 401
    assert c.post("/api/send/raw", json={"hex": "01"}).status_code == 401
    assert c.get("/api/config").status_code == 401
    assert c.get("/api/game/saved").status_code == 401
    assert unlock(c).status_code == 401  # a viewer cannot even try the PIN


def test_operator_needs_admin_for_lab_and_remote(panel):
    c = panel[2]
    assert c.post("/api/clock/start").status_code == 200
    r = c.post("/api/send/raw", json={"hex": "01"})
    assert r.status_code == 401 and r.json() == {"detail": "admin required"}
    assert c.get("/api/remote").status_code == 401
    assert c.get("/api/remote/qr.svg").status_code == 401
    assert c.post("/api/admin/pin", json={"new": "1234"}).status_code == 401


def test_admin_unlock_lock_and_expiry(panel):
    _, app, c = panel
    now = [1000.0]
    app.state.auth.clock = lambda: now[0]
    assert unlock(c, "1111").status_code == 403
    r = unlock(c)
    assert r.status_code == 200 and r.json()["role"] == "admin" and r.json()["admin_until"] == 1600.0
    assert c.get("/api/session").json()["role"] == "admin"
    now[0] += 500
    assert c.get("/api/session").json()["role"] == "admin"
    assert c.post("/api/clock/start").status_code == 200       # an explicit action slides the expiry: 1500 + 600
    now[0] += 599
    assert c.get("/api/session").json()["role"] == "admin"     # 2099 < 2100
    now[0] += 601  # polls alone did not extend it: idle longer than 10 minutes
    assert c.get("/api/session").json()["role"] == "operator"
    assert c.get("/api/remote").status_code == 401
    unlock(c)
    assert c.post("/api/admin/lock").json()["role"] == "operator"
    assert c.get("/api/session").json()["role"] == "operator"
    assert c.get("/api/remote").status_code == 401


def test_background_polls_never_keep_an_admin_session_alive(panel):
    _, app, c = panel
    now = [1000.0]
    app.state.auth.clock = lambda: now[0]
    unlock(c)
    for _ in range(480):                                   # two hours of a 15 s status poll
        now[0] += 15
        c.get("/api/session")
        c.get("/api/state")
    assert c.get("/api/session").json()["role"] == "operator"
    assert c.get("/api/remote").status_code == 401


def test_a_websocket_and_a_head_request_do_not_slide_the_admin_session(panel):
    from starlette.requests import HTTPConnection, Request
    _, app, c = panel
    now = [1000.0]
    auth = app.state.auth
    auth.clock = lambda: now[0]
    r = unlock(c)
    sid = c.cookies.get("su_admin")
    assert sid and r.json()["admin_until"] == 1600.0
    now[0] += 500
    with c.websocket_connect("/ws") as ws:                 # the state push: a connection, no explicit action
        ws.receive_json()
    head = Request({"type": "http", "method": "HEAD", "path": "/api/state", "headers": [
        (b"cookie", f"su_admin={sid}".encode())], "client": LOCAL, "query_string": b""})
    assert auth.resolve(head).role == "admin"              # a HEAD reads the session ...
    assert auth.admin_until(sid) == 1600.0                 # ... and moved nothing, nor did the WebSocket
    ws_scope = HTTPConnection({"type": "websocket", "path": "/ws", "headers": [(b"cookie", f"su_admin={sid}".encode())],
                        "client": LOCAL, "query_string": b""})
    assert auth.resolve(ws_scope).role == "admin" and auth.admin_until(sid) == 1600.0
    now[0] += 101
    assert c.get("/api/session").json()["role"] == "operator"


def test_admin_unlock_is_per_client(panel):
    _, app, c = panel
    unlock(c)
    other = TestClient(app, client=LOCAL)  # fresh cookie jar
    assert other.get("/api/session").json()["role"] == "operator"


def test_pin_attempts_are_throttled(panel):
    c = panel[2]
    for _ in range(auth_mod.MAX_PIN_FAILURES):
        assert unlock(c, "9999").status_code == 403
    assert unlock(c, "0000").status_code == 429


def test_pin_change(panel, tmp_path):
    _, app, c = panel
    unlock(c)
    assert c.post("/api/admin/pin", json={"current": "0000", "new": "12"}).status_code == 422
    assert c.post("/api/admin/pin", json={"current": "0000", "new": "abcd"}).status_code == 422
    assert c.post("/api/admin/pin", json={"new": "4711"}).status_code == 422          # the current PIN is required
    assert c.post("/api/admin/pin", json={"current": "1111", "new": "4711"}).status_code == 403
    c.post("/api/admin/pin", json={"current": "0000", "new": "4711"}).raise_for_status()
    assert c.get("/api/session").json()["pin_is_default"] is False
    c.post("/api/admin/lock")
    assert unlock(c, "0000").status_code == 403
    assert unlock(c, "4711").status_code == 200
    raw = (tmp_path / "config.json").read_text()
    assert "4711" not in raw and "salt" in raw  # stored as salted hash
    assert Config(tmp_path).verify_pin("4711")


def test_initial_pin_only_when_config_has_none(tmp_path):
    Config(tmp_path, initial_pin="2468")
    assert Config(tmp_path, initial_pin="1357").verify_pin("2468")
    assert Config(tmp_path / "x").verify_pin("0000")


def test_pairing_flow(remote):
    _, app, viewer = remote
    admin = TestClient(app, client=LOCAL)
    unlock(admin)
    info = admin.get("/api/remote").json()
    assert info["devices"] == [] and "/r/" in info["url"] and info["url"].startswith("http://")
    assert not info["url"].startswith("http://127.")
    qr = admin.get("/api/remote/qr.svg")
    assert qr.status_code == 200 and qr.headers["content-type"].startswith("image/svg+xml") and "<svg" in qr.text
    assert admin.get("/api/remote").json()["url"] == info["url"]  # QR and URL refer to the same token
    token = info["url"].rsplit("/r/", 1)[1]

    r = viewer.get(f"/r/{token}", follow_redirects=False,
                   headers={"user-agent": "Mozilla/5.0 (iPhone; CPU) Safari/604"})
    assert r.status_code == 303 and r.headers["location"] == "/panel"
    assert "httponly" in r.headers["set-cookie"].lower() and "su_op=" in r.headers["set-cookie"]
    assert viewer.get("/api/session").json()["role"] == "operator"
    assert viewer.post("/api/clock/start").status_code == 200
    assert viewer.get("/api/remote").status_code == 401  # a paired device is not admin
    # one-time: the link is dead now
    assert TestClient(app, client=REMOTE).get(f"/r/{token}", follow_redirects=False).status_code == 410
    devs = admin.get("/api/remote").json()["devices"]
    assert len(devs) == 1 and devs[0]["name"] == "iPhone Safari"
    assert set(devs[0]) == {"id", "name", "paired_at", "last_seen"}
    assert admin.get("/api/remote").json()["url"] != info["url"]  # next QR is a new token

    admin.post("/api/remote/revoke", json={"id": devs[0]["id"]}).raise_for_status()
    assert viewer.get("/api/session").json()["role"] == "viewer"
    assert admin.get("/api/remote").json()["devices"] == []


def test_pairing_token_expires_and_revoke_all(remote):
    _, app, viewer = remote
    admin = TestClient(app, client=LOCAL)
    unlock(admin)
    now = [5000.0]
    app.state.auth.clock = lambda: now[0]
    token = admin.get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    now[0] += auth_mod.PAIRING_TTL_S + 1
    assert viewer.get(f"/r/{token}", follow_redirects=False).status_code == 410
    unlock(admin)  # the admin session lapsed with the same jump
    for _ in range(2):
        t = admin.get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
        TestClient(app, client=REMOTE).get(f"/r/{t}", follow_redirects=False)
        admin.get("/api/session")  # keeps the admin session alive
    assert len(admin.get("/api/remote").json()["devices"]) == 2
    admin.post("/api/remote/revoke", json={}).raise_for_status()
    assert admin.get("/api/remote").json()["devices"] == []


def test_public_url_override(panel):
    c = panel[2]
    unlock(c)
    c.post("/api/config", json={"public_url": "http://stadion.local:8080/"}).raise_for_status()
    assert c.get("/api/remote").json()["url"].startswith("http://stadion.local:8080/r/")
    assert c.post("/api/config", json={"public_url": "ftp://x"}).status_code == 400
    c.post("/api/config", json={"public_url": ""})
    assert c.get("/api/config").json()["public_url"] is None


def test_config_roles_and_validation(panel):
    c = panel[2]
    cfg = c.get("/api/config").json()
    assert {k: cfg[k] for k in ("language", "default_preset", "public_url")} == \
        {"language": "de", "default_preset": None, "public_url": None}
    assert {"ip", "version", "tx_enabled"} <= set(cfg)
    assert c.post("/api/config", json={"language": "en"}).json()["language"] == "en"  # operator may switch language
    assert c.post("/api/config", json={"default_preset": "DEB_U9_A"}).status_code == 401
    assert c.post("/api/config", json={"language": "fr"}).status_code == 422
    assert c.post("/api/config", json={"nope": 1}).status_code == 422
    unlock(c)
    assert c.post("/api/config", json={"default_preset": "NOPE"}).status_code == 404
    assert c.post("/api/config", json={"default_preset": "DEB_U9_A"}).json()["default_preset"] == "DEB_U9_A"
    assert c.get("/api/session").json()["language"] == "en"


def test_config_atomic_persistence(tmp_path):
    cfg = Config(tmp_path)
    cfg.set("language", "en")
    cfg.set("commands", [{"id": 1}])
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]  # no temp files left
    again = Config(tmp_path)
    assert again.get("language") == "en" and again.get("commands") == [{"id": 1}]
    got = again.get("commands")
    got.append(2)  # callers get copies
    assert again.get("commands") == [{"id": 1}]
    assert again.update("counter", lambda n: n + 1, 0) == 1
    assert Config(tmp_path).get("counter") == 1


def test_config_write_failure_keeps_old_file(tmp_path, monkeypatch):
    cfg = Config(tmp_path)
    cfg.set("language", "en")

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr("stadionuhr.config.os.replace", boom)
    with pytest.raises(OSError):
        cfg.set("language", "de")
    assert json.loads((tmp_path / "config.json").read_text())["language"] == "en"
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]  # temp file cleaned up


def test_corrupt_config_is_set_aside(tmp_path):
    (tmp_path / "config.json").write_text("{not json")
    cfg = Config(tmp_path)
    assert cfg.language == "de" and (tmp_path / "config.json.corrupt").exists()


def test_custom_preset_crud_and_apply(panel):
    _, app, c = panel
    body = {"label": "Mein Modus", "periods": 2, "period_minutes": 25, "intermission_minutes": 5,
            "timeouts_per_team": 2, "timeout_seconds": 45, "shift_horn": True, "shift_interval_s": 90}
    p = c.post("/api/presets/custom", json=body).json()
    assert p["key"] == "CUSTOM_MEIN_MODUS" and p["periods"] == 2 and p["custom"] is True
    assert c.post("/api/presets/custom", json=body).json()["key"] == "CUSTOM_MEIN_MODUS_2"
    assert len(c.get("/api/presets/custom").json()) == 2
    assert c.get(f"/api/presets/custom/{p['key']}").json()["period_minutes"] == 25
    assert all(x["key"] != p["key"] for x in c.get("/api/presets").json())  # built-in list unchanged

    s = c.post("/api/preset", json={"key": p["key"]}).json()
    assert s["preset"] == p["key"] and s["periods"] == 2 and s["clock"]["period_length"] == 1500
    assert s["timeout"]["per_team"] == 2 and s["timeout"]["length"] == 45
    assert s["intermission"]["length"] == 300
    assert s["horns"]["shift_enabled"] and s["horns"]["shift_interval_s"] == 90

    upd = c.post("/api/presets/custom", json={**body, "key": p["key"], "periods": 3}).json()
    assert upd["periods"] == 3 and len(c.get("/api/presets/custom").json()) == 2
    assert c.post("/api/presets/custom", json={**body, "key": "DEB_SENIOR"}).status_code == 404

    for bad in ({"periods": 0}, {"period_minutes": 0}, {"period_minutes": 91}, {"timeouts_per_team": 4},
                {"timeout_seconds": 5}, {"label": ""}, {"shift_interval_s": 5}, {"bogus": 1}):
        assert c.post("/api/presets/custom", json={**body, **bad}).status_code == 422, bad

    assert c.delete(f"/api/presets/custom/{p['key']}").json() == {"deleted": p["key"]}
    assert c.get(f"/api/presets/custom/{p['key']}").status_code == 404
    assert c.delete(f"/api/presets/custom/{p['key']}").status_code == 404
    assert c.post("/api/preset", json={"key": p["key"]}).status_code == 404

    again = Config(app.state.config.data_dir)  # survives a restart
    assert [x.key for x in again.custom_presets()] == ["CUSTOM_MEIN_MODUS_2"]


def test_custom_preset_viewer_refused(remote):
    body = {"label": "x", "periods": 1, "period_minutes": 1}
    assert remote[2].post("/api/presets/custom", json=body).status_code == 401


def test_deb_standard_defaults():
    from stadionuhr.presets import PRESETS
    p = PRESETS["DEB_SENIOR"]
    assert (p.label, p.periods, p.period_minutes, p.intermission_minutes, p.timeouts_per_team, p.timeout_seconds) \
        == ("DEB Standard 3×20", 3, 20, 15, 1, 30)


def play_a_bit(c):
    # the clock first: since #71 a clock set forward plays the penalties to that time (a 5 min minor would be served)
    c.post("/api/clock", json={"display": "07:30"})
    c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
    c.post("/api/score", json={"team": "home", "delta": 1})
    c.post("/api/score", json={"team": "guest", "delta": 1})
    c.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": 44})
    c.post("/api/penalty/add", json={"team": "guest", "minutes": 5, "number": 7})
    c.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": 9})  # queued
    c.post("/api/penalty/edit", json={"team": "guest", "slot": 1, "hold": True})
    c.post("/api/penalty/add", json={"team": "home", "minutes": 10})
    c.post("/api/timeout", json={"team": "home"})
    c.post("/api/timeout/cancel")
    c.post("/api/period", json={"value": 2})
    c.post("/api/horns", json={"shift_enabled": True, "shift_interval_s": 45})


def test_autosave_restore_roundtrip(panel, tmp_path):
    engine, app, c = panel
    play_a_bit(c)
    c.post("/api/clock/start")
    assert engine.autosave(force=True) is True
    before = engine.state()

    summary = c.get("/api/game/saved").json()
    assert summary["home"] == 2 and summary["guest"] == 1 and summary["period"] == 2
    assert summary["clock"].startswith("07:3") and summary["preset"] == "DEB_SENIOR"
    assert summary["preset_label"] == "DEB Standard 3×20" and isinstance(summary["saved_at"], int)

    # a "power cut": brand new engine and app on the same data dir
    engine2 = Engine(MockTransport(), Scoreboard())
    app2 = create_app(engine2, "captures", data_dir=tmp_path)
    c2 = TestClient(app2, client=LOCAL)
    assert c2.get("/api/state").json()["home"]["score"] == 0
    after = c2.post("/api/game/restore").json()
    assert after["clock"]["running"] is False
    assert abs(after["clock"]["seconds"] - before["clock"]["seconds"]) < 2
    for k in ("period", "phase", "periods", "horns", "preset"):
        assert after[k] == before[k], k
    for team in ("home", "guest"):
        a, b = after[team], before[team]
        assert a["score"] == b["score"] and a["ten_min"] == b["ten_min"] and a["queued"] == b["queued"]
        assert [(p["number"], p["hold"], p["length"]) for p in a["penalties"]] == \
               [(p["number"], p["hold"], p["length"]) for p in b["penalties"]]
        for pa, pb in zip(a["penalties"], b["penalties"]):
            assert abs(pa["remaining"] - pb["remaining"]) < 2
    assert after["guest"]["penalties"][1]["hold"] is True and after["guest"]["queued"] == 1
    assert after["home"]["ten_min"] is True and after["home"]["timeouts_used"] == 1


def test_autosave_restore_keeps_custom_preset_and_settings(panel, tmp_path):
    engine, app, c = panel
    key = c.post("/api/presets/custom", json={"label": "K", "periods": 2, "period_minutes": 10}).json()["key"]
    c.post("/api/preset", json={"key": key})
    c.post("/api/pregame/begin")           # a preset starts a new game: pregame has no goals
    c.post("/api/score", json={"team": "guest", "delta": 3})
    c.post("/api/settings", json={"timeout_seconds": 60})
    engine.autosave(force=True)
    engine2 = Engine(MockTransport(), Scoreboard())
    c2 = TestClient(create_app(engine2, "captures", data_dir=tmp_path), client=LOCAL)
    s = c2.post("/api/game/restore").json()
    assert s["preset"] == key and s["periods"] == 2 and s["timeout"]["length"] == 60 and s["guest"]["score"] == 3
    assert engine2.board.preset.label == "K"


def test_no_autosave_for_untouched_game(panel, tmp_path):
    engine, _, c = panel
    assert engine.autosave(force=True) is False
    assert not (tmp_path / "game.json").exists()
    assert c.get("/api/game/saved").json() is None
    assert c.post("/api/game/restore").status_code == 404
    c.post("/api/preset", json={"key": "DEB_U9_A"})  # choosing a mode is not a game yet
    assert engine.autosave(force=True) is False
    c.post("/api/pregame/begin")
    c.post("/api/score", json={"team": "home", "delta": 1})
    assert engine.autosave(force=True) is True and (tmp_path / "game.json").exists()


def test_autosave_interval_and_unchanged_skip(panel):
    engine, _, c = panel
    c.post("/api/score", json={"team": "home", "delta": 1})
    assert engine.autosave() is True
    c.post("/api/score", json={"team": "home", "delta": 1})
    assert engine.autosave() is False  # inside the 2 s window
    engine._last_autosave -= 3
    assert engine.autosave() is True
    engine._last_autosave -= 3
    assert engine.autosave() is False  # stopped clock, nothing changed: no disk write


def test_autosave_runs_from_engine_step(panel, tmp_path):
    engine, _, c = panel
    c.post("/api/score", json={"team": "guest", "delta": 1})
    engine.step()
    assert (tmp_path / "game.json").exists()


def test_corrupt_autosave_is_ignored(panel, tmp_path):
    _, _, c = panel
    (tmp_path / "game.json").write_text("{broken")
    assert c.get("/api/game/saved").json() is None
    assert c.post("/api/game/restore").status_code == 404


def test_viewer_cannot_restore(remote):
    assert remote[2].post("/api/game/restore").status_code == 401


def test_extra_routers_static_and_panel(tmp_path):
    from fastapi import APIRouter, Depends

    from stadionuhr import server

    def factory(engine, config, auth):
        r = APIRouter()

        @r.get("/api/extra", dependencies=[Depends(auth.require_admin)])
        def extra():
            return {"lang": config.language, "preset": engine.board.preset.key}
        return r

    _, app, c = build(tmp_path, client=LOCAL, extra_routers=[factory])
    assert c.get("/api/extra").status_code == 401
    unlock(c)
    assert c.get("/api/extra").json() == {"lang": "de", "preset": "DEB_SENIOR"}
    assert c.get("/static/index.html").status_code == 200
    assert c.get("/").status_code == 200
    assert c.get("/panel").status_code == (200 if (server.WEB / "panel.html").exists() else 404)


def test_panel_served_when_present(tmp_path, monkeypatch):
    web = tmp_path / "web"
    web.mkdir()
    (web / "panel.html").write_text("<h1>panel</h1>")
    (web / "index.html").write_text("x")
    monkeypatch.setattr("stadionuhr.server.WEB", web)
    _, _, c = build(tmp_path / "d", client=REMOTE)
    assert c.get("/panel").text == "<h1>panel</h1>"


def test_logo_upload_png_svg_and_refusals(tmp_path):
    _, _, c = build(tmp_path / "d", client=LOCAL)
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    svg = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>'
    with c:
        r = c.get("/api/logo")
        assert r.status_code == 200 and r.headers.get("x-logo-default") == "1"   # shipped default logo
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        assert c.post("/api/logo", files={"file": ("x.png", png, "image/png")}).status_code == 200
        r = c.get("/api/logo")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        assert c.post("/api/logo", files={"file": ("x.svg", svg, "image/svg+xml")}).status_code == 200
        r = c.get("/api/logo")
        assert r.headers["content-type"].startswith("image/svg+xml") and "default-src 'none'" in r.headers["content-security-policy"]
        assert c.post("/api/logo", files={"file": ("x.png", b"GIF89a....", "image/png")}).status_code == 415
        assert c.post("/api/logo/url", json={"url": "ftp://example.org/logo.png"}).status_code == 400
        assert c.delete("/api/logo").status_code == 200
        assert c.get("/api/logo").headers.get("x-logo-default") == "1"   # back to the default


def test_team_names_and_crests_in_the_snapshot_with_strict_logo_rules(tmp_path):
    engine, app, c = build(tmp_path / "d", client=LOCAL)
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><script>alert(1)</script></svg>'
    with c:
        s = c.get("/api/state").json()
        assert s["home"]["name"] is None and s["home"]["logo_url"] is None and s["guest"]["name"] is None
        assert c.get("/api/team/home/logo").status_code == 404
        s = c.post("/api/team/home", json={"name": "  EV   Türkheim "}).json()
        assert s["home"]["name"] == "EV Türkheim" and s["guest"]["name"] is None
        assert engine.state()["home"]["name"] == "EV Türkheim"                       # the WebSocket path
        assert c.post("/api/team/home", json={"name": "x" * 49}).status_code == 422
        assert c.post("/api/team/side", json={"name": "x"}).status_code == 404
        r = c.post("/api/team/guest/logo", files={"file": ("x.svg", svg, "image/svg+xml")})
        assert r.status_code == 200 and r.json()["guest"]["logo_url"].startswith("/api/team/guest/logo?v=")
        r = c.get("/api/team/guest/logo")
        assert r.headers["content-type"].startswith("image/svg+xml") and "default-src 'none'" in r.headers["content-security-policy"]
        assert r.headers["x-content-type-options"] == "nosniff"
        assert c.post("/api/team/guest/logo", files={"file": ("x.png", b"GIF89a....", "image/png")}).status_code == 415
        assert c.post("/api/team/guest/logo", files={"file": ("x.png", png + b"0" * (1024 * 1024), "image/png")}).status_code == 413
        assert c.post("/api/team/guest/logo", files={"file": ("x.png", png, "image/png")}).status_code == 200
        assert c.get("/api/team/guest/logo").headers["content-type"] == "image/png"
        assert not list((tmp_path / "d").glob("team-guest.svg"))                      # the old crest is replaced
        assert c.post("/api/team/home", json={"name": ""}).json()["home"]["name"] is None
        s = c.delete("/api/team/guest/logo").json()
        assert s["guest"]["logo_url"] is None and c.get("/api/team/guest/logo").status_code == 404


def test_team_settings_need_the_operator(tmp_path):
    _, _, c = build(tmp_path / "d", client=REMOTE)
    assert c.post("/api/team/home", json={"name": "x"}).status_code == 401
    assert c.post("/api/team/home/logo", files={"file": ("x.png", b"\x89PNG\r\n\x1a\n", "image/png")}).status_code == 401
    assert c.delete("/api/team/home/logo").status_code == 401
