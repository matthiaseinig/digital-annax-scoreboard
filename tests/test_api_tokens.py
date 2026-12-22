"""Super admin API: bearer tokens (docs/API.md). Create, show once, hash only, revoke, rate limit, never logged."""
import json
import logging

import pytest
from fastapi.testclient import TestClient
from sound_fakes import make_service

from stadionuhr import auth as auth_mod
from stadionuhr import tokens as tokens_mod
from stadionuhr.api_lab import create_lab_router
from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

REMOTE = ("192.168.1.50", 1234)
LOCAL = ("127.0.0.1", 5555)


def build(tmp_path, sound=None):
    data = tmp_path / "data"
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "captures", data_dir=data, sound=sound,
                     extra_routers=[lambda e, c, a: create_lab_router(e, data, a.require_admin)])
    return engine, app


@pytest.fixture
def rig(tmp_path):
    engine, app = build(tmp_path)
    return engine, app


def admin_client(app):
    c = TestClient(app, client=LOCAL)
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    return c


def make_token(app, name="laptop"):
    r = admin_client(app).post("/api/admin/tokens", json={"name": name})
    assert r.status_code == 200, r.text
    return r.json()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


# ---- create, show once, hash only, revoke ------------------------------------------------------------------------
def test_token_is_shown_once_and_stored_as_salted_hash_only(rig, tmp_path):
    _, app = rig
    out = make_token(app)
    token = out["token"]
    assert token.startswith("su_") and len(token) >= 3 + 32          # >= 192 bits of urlsafe base64
    assert set(out) == {"token", "id", "name", "created_at", "last_used_at"}
    raw = (tmp_path / "data" / "config.json").read_text()
    assert token not in raw and token[3:] not in raw
    rec = json.loads(raw)["api_tokens"][0]
    assert set(rec) >= {"id", "name", "salt", "hash", "created_at", "last_used_at"}
    listed = admin_client(app).get("/api/admin/tokens").json()
    assert listed == [{"id": out["id"], "name": "laptop", "created_at": out["created_at"], "last_used_at": None}]
    assert token not in json.dumps(listed)


def test_two_tokens_with_the_same_secret_hash_differently(tmp_path):
    cfg = Config(tmp_path)
    store = tokens_mod.TokenStore(cfg)
    a, b = store.hash_for("su_same", bytes(16)), store.hash_for("su_same", bytes([1]) * 16)
    assert a != b                                                        # salted


def test_token_create_needs_the_pin_unlocked_admin_area(rig):
    _, app = rig
    tok = make_token(app)["token"]
    assert TestClient(app, client=REMOTE).post("/api/admin/tokens", json={"name": "x"}).status_code == 401
    assert TestClient(app, client=LOCAL).post("/api/admin/tokens", json={"name": "x"}).status_code == 401  # operator
    r = TestClient(app, client=REMOTE).post("/api/admin/tokens", json={"name": "x"}, headers=bearer(tok))
    assert r.status_code == 403                                          # a token never mints tokens
    assert admin_client(app).post("/api/admin/tokens", json={"name": ""}).status_code == 422


def test_revoke(rig):
    _, app = rig
    out = make_token(app)
    c = TestClient(app, client=REMOTE)
    assert c.get("/api/config", headers=bearer(out["token"])).status_code == 200
    assert admin_client(app).delete(f"/api/admin/tokens/{out['id']}").status_code == 200
    assert c.get("/api/config", headers=bearer(out["token"])).status_code == 401
    assert admin_client(app).delete(f"/api/admin/tokens/{out['id']}").status_code == 404
    assert admin_client(app).get("/api/admin/tokens").json() == []


def test_last_used_is_recorded(rig):
    _, app = rig
    out = make_token(app)
    TestClient(app, client=REMOTE).get("/api/config", headers=bearer(out["token"]))
    assert admin_client(app).get("/api/admin/tokens").json()[0]["last_used_at"] is not None


# ---- bearer grants admin -------------------------------------------------------------------------------------------
def test_bearer_grants_admin_without_cookies(rig):
    _, app = rig
    tok = make_token(app)["token"]
    c = TestClient(app, client=REMOTE)
    s = c.get("/api/session", headers=bearer(tok)).json()
    assert s["role"] == "admin"
    assert c.post("/api/send/raw", json={"hex": "01"}, headers=bearer(tok)).status_code != 401  # admin route
    assert c.get("/api/admin/state", headers=bearer(tok)).status_code == 200
    assert "set-cookie" not in c.get("/api/admin/state", headers=bearer(tok)).headers
    assert c.get("/api/session").json()["role"] == "viewer"             # for that request only
    assert c.cookies.get(auth_mod.ADMIN_COOKIE) is None


def test_no_or_wrong_token_is_401(rig):
    _, app = rig
    tok = make_token(app)["token"]
    c = TestClient(app, client=REMOTE)
    assert c.get("/api/remote").status_code == 401
    for bad in ("su_" + "A" * 43, tok[:-1] + ("A" if tok[-1] != "A" else "B"), "", "x" * 5000):
        r = c.get("/api/remote", headers={"Authorization": f"Bearer {bad}"})
        assert r.status_code == 401, bad[:20]
        assert r.headers.get("www-authenticate", "").lower().startswith("bearer")
    # a wrong token is refused even on a public route: a script never silently runs as a viewer
    assert c.get("/api/state", headers=bearer("su_" + "B" * 43)).status_code == 401
    # the panel on localhost keeps its operator role, but a wrong token there is refused too
    assert TestClient(app, client=LOCAL).post("/api/clock/start", headers=bearer("su_nope")).status_code == 401


def test_bearer_ignores_cookies_and_cookie_requests_are_not_weakened(rig):
    _, app = rig
    tok = make_token(app)["token"]
    c = admin_client(app)                     # holds a valid admin cookie
    tokens = app.state.auth.tokens
    tokens.revoke(tokens.list()[0]["id"])
    assert c.get("/api/remote", headers=bearer(tok)).status_code == 401   # revoked token + admin cookie: refused
    assert c.get("/api/remote").status_code == 200                        # the cookie alone still works
    forged = TestClient(app, client=REMOTE)
    forged.cookies.set(auth_mod.ADMIN_COOKIE, "forged")
    assert forged.get("/api/remote").status_code == 401


def test_failed_bearer_attempts_are_rate_limited_per_address(rig):
    _, app = rig
    tok = make_token(app)["token"]
    c = TestClient(app, client=REMOTE)
    for _ in range(auth_mod.MAX_BEARER_FAILURES):
        assert c.get("/api/config", headers=bearer("su_wrong")).status_code == 401
    assert c.get("/api/config", headers=bearer("su_wrong")).status_code == 429
    assert c.get("/api/config", headers=bearer(tok)).status_code == 429          # locked out, even with a good token
    assert TestClient(app, client=("192.168.1.51", 1)).get("/api/config", headers=bearer(tok)).status_code == 200
    now = app.state.auth.clock() + auth_mod.BEARER_LOCKOUT_S + 1
    app.state.auth.clock = lambda: now
    assert c.get("/api/config", headers=bearer(tok)).status_code == 200


def test_query_string_tokens_are_refused(rig):
    _, app = rig
    tok = make_token(app)["token"]
    c = TestClient(app, client=REMOTE)
    for q in (f"token={tok}", f"access_token={tok}", f"x={tok}", "token=abc"):
        r = c.get(f"/api/config?{q}")
        assert r.status_code == 400, q
        assert tok not in r.text
    assert c.get(f"/api/config?token={tok}", headers=bearer(tok)).status_code == 400


def test_token_never_in_logs_or_later_responses(rig, caplog):
    _, app = rig
    caplog.set_level(logging.DEBUG)
    out = make_token(app, "skript")
    tok = out["token"]
    c = TestClient(app, client=REMOTE)
    bodies = [c.get("/api/session", headers=bearer(tok)).text,
              c.post("/api/score", json={"team": "home", "delta": 1}, headers=bearer(tok)).text,
              c.get(f"/api/config?token={tok}").text,
              admin_client(app).get("/api/admin/tokens").text,
              c.get("/api/admin/state", headers=bearer(tok)).text,
              c.get("/openapi.json", headers=bearer(tok)).text]
    for b in bodies:
        assert tok not in b and tok[3:] not in b
    # an access log line that carries the token (uvicorn logs the request line with its query) is masked
    logging.getLogger("uvicorn.access").info('%s - "%s %s HTTP/1.1" %d', "1.2.3.4", "GET", f"/api/config?token={tok}", 400)
    logging.getLogger("stadionuhr").warning("Authorization: Bearer %s", tok)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert tok not in text and tok[3:] not in text
    assert "su_***" in text


def test_audit_line_per_bearer_write(rig, caplog):
    _, app = rig
    tok = make_token(app, "skript")["token"]
    c = TestClient(app, client=REMOTE)
    c.post("/api/pregame/begin", headers=bearer(tok))                               # pregame refuses goals (before the log)
    caplog.set_level(logging.INFO, logger="stadionuhr.audit")
    c.get("/api/config", headers=bearer(tok))                                       # a read: no line
    c.post("/api/score", json={"team": "home", "delta": 1, "note": "secret-payload"}, headers=bearer(tok))
    c.post("/api/score", json={"team": "nobody", "delta": 1}, headers=bearer(tok))
    lines = [r.getMessage() for r in caplog.records if r.name == "stadionuhr.audit"]
    assert len(lines) == 2, lines
    assert "POST /api/score" in lines[0] and "skript" in lines[0] and "200" in lines[0]
    assert "400" in lines[1]
    assert all("secret-payload" not in x and "home" not in x for x in lines)


# ---- OpenAPI only for admins ---------------------------------------------------------------------------------------
def test_openapi_and_docs_are_admin_only(rig):
    _, app = rig
    tok = make_token(app)["token"]
    viewer, op = TestClient(app, client=REMOTE), TestClient(app, client=LOCAL)
    for path in ("/openapi.json", "/docs", "/redoc"):
        assert viewer.get(path).status_code == 401, path
        assert op.get(path).status_code == 401, path
    spec = viewer.get("/openapi.json", headers=bearer(tok))
    assert spec.status_code == 200 and {"/api/backup", "/api/sound/play", "/api/light/config"} <= set(spec.json()["paths"])
    assert "bearerAuth" in spec.json()["components"]["securitySchemes"]
    assert admin_client(app).get("/docs").status_code == 200


# ---- every protected route accepts a token (route enumeration) ----------------------------------------------------
PUBLIC = {("GET", "/"), ("GET", "/classic"), ("GET", "/api/state"), ("GET", "/api/presets"), ("GET", "/api/frames"),
          ("POST", "/api/decode"), ("GET", "/api/session"), ("POST", "/api/admin/lock"), ("GET", "/r/{token}"), ("GET", "/o/{code}"),
          ("GET", "/api/logo"), ("GET", "/api/team/{side}/logo"), ("GET", "/api/crests/{cid}/image"),
          ("GET", "/panel"),
          ("GET", "/t/{token}"), ("GET", "/e/{token}"), ("GET", "/trainer"),   # the one-time trainer QR is the credential; the page itself (#29)
          ("GET", "/t/app/{token}"), ("POST", "/t/app/{token}"), ("GET", "/trainer/manifest.webmanifest"),
          ("GET", "/e/app/{token}"), ("POST", "/e/app/{token}"), ("GET", "/eismeister/manifest.webmanifest"),   # the same for the Eismeister app; an app link is the credential (#75), a manifest carries it only for its own device
          ("POST", "/api/system/net/confirm"),      # the one-time token of a pending IP change is the credential
          ("GET", "/net-keep"),                     # static page: sends the token from the URL fragment
          ("GET", "/api/eisplan"), ("GET", "/api/eisplan/status"),   # owner 2026-11-23: the Eisplan is public
          # the Shelly's webhook: no login possible, the sender address and the secret in the path decide (lights/hallhook.py)
          ("GET", "/api/light/hall/hook/{secret}"), ("POST", "/api/light/hall/hook/{secret}")}


SUBST = {"side": "home", "tid": "1", "did": "1", "step": "0", "event": "goal_home", "action": "play"}


def fill(path):
    import re
    return re.sub(r"\{(\w+)(:\w+)?\}", lambda m: SUBST.get(m.group(1), "x"), path)


def all_routes(app):
    """(methods, path) of every HTTP route, also those of included routers (newer FastAPI keeps them nested)."""
    from fastapi.routing import APIRoute
    out = []
    for r in app.routes:
        if isinstance(r, APIRoute):
            out.append((r.methods, r.path))
        elif hasattr(r, "effective_route_contexts"):
            out += [(c.original_route.methods, c.path or c.original_route.path) for c in r.effective_route_contexts()
                    if isinstance(c.original_route, APIRoute)]
    return out


def test_every_protected_route_accepts_a_token_and_refuses_without(tmp_path):
    from fastapi import HTTPException

    svc = make_service(tmp_path / "snd")
    _, app = build(tmp_path, sound=svc)
    tok = make_token(app)["token"]
    auth = app.state.auth
    viewer = TestClient(app, client=REMOTE)
    routes = sorted({(m, path) for methods, path in all_routes(app) for m in methods - {"HEAD"}})
    assert len(routes) > 150 and ("POST", "/api/sound/play") in routes and ("GET", "/api/lab/plans") in routes
    # the test mode (#223) is admin like the line test: a token may use it, a viewer never
    assert {("GET", "/api/test")} | {("POST", f"/api/test/{p}") for p in ("enter", "leave", "settings", "send", "stop")} \
        <= set(routes)
    # #370: taking a timeout back is an operator route like calling one (the role check below covers it)
    assert {("POST", "/api/timeout"), ("POST", "/api/timeout/undo")} <= set(routes)

    # 1. without credentials: every route is refused with 401, except the public ones (an explicit list)
    public = set()
    for method, path in routes:
        if (method, path) in PUBLIC:
            public.add((method, path))
            continue
        r = viewer.request(method, fill(path))
        assert r.status_code == 401, (method, path, r.status_code)
    assert public == PUBLIC

    # 2. with a token: the role check passes on every protected route. The endpoint never runs: an override raises a
    #    marker right after the real check, so no route acts (no network, no systemctl, no board writes).
    def passed(real):
        def dep(request: __import__("fastapi").Request):
            real(request)
            raise HTTPException(418, "auth passed")
        return dep
    app.dependency_overrides[auth.require_operator] = passed(auth.require_operator)
    app.dependency_overrides[auth.require_admin] = passed(auth.require_admin)
    app.dependency_overrides[auth.require_music] = passed(auth.require_music)
    app.dependency_overrides[auth.require_music_ungated] = passed(auth.require_music_ungated)
    bad = []
    for method, path in routes:
        if (method, path) in PUBLIC:
            continue
        url = fill(path)
        r = viewer.request(method, url, headers=bearer(tok))
        if r.status_code != 418:
            bad.append((method, path, r.status_code))
        assert viewer.request(method, url, headers=bearer("su_" + "Z" * 43)).status_code in (401, 429)
        auth._bearer_failures.clear()
    # the deliberate exceptions: security credentials need the PIN-unlocked admin area (403 for a token, never 401)
    assert sorted(bad) == sorted((m, p, 403) for m, p in TOKEN_FORBIDDEN), bad
    app.dependency_overrides.clear()


# ---- a token never changes or reads security credentials (PIN, tokens, devices, pairing) ---------------------------
TOKEN_FORBIDDEN = {("POST", "/api/admin/pin"), ("POST", "/api/admin/tokens"), ("DELETE", "/api/admin/tokens/{token_id}"),
                   ("GET", "/api/remote"), ("GET", "/api/remote/qr.svg"), ("POST", "/api/remote/revoke"),
                   ("POST", "/api/override"), ("POST", "/api/override/disable"),   # the emergency sheet pairs devices
                   ("GET", "/api/eismeister/link"), ("POST", "/api/eismeister/link"),   # the permanent Eismeister link (#66)
                   ("POST", "/api/eismeister/link/revoke"), ("POST", "/api/eismeister/pairing"),
                   ("POST", "/api/eisplan/config"),                                 # the private feed address
                   ("POST", "/api/hd/key"), ("POST", "/api/hd/key/test"),         # the hockeydata key
                   ("POST", "/api/signage/screens"), ("DELETE", "/api/signage/screens/{screen_id}"),   # the signage tokens
                   ("POST", "/api/signage/send"),
                   ("POST", "/api/ho/venue"),                                       # Spielort and the watched leagues
                   ("POST", "/api/ho/relay/pair"), ("POST", "/api/ho/relay/unpair"),   # the relay link and its token
                   # multi-field mode (#217): the same operator login as the relay pair/unpair (horelay/api.py
                   # operator_login); a field count that falls unpairs the fields beyond it
                   ("POST", "/api/ho/fields/count"), ("POST", "/api/ho/fields/{field}/pair"),
                   ("POST", "/api/ho/fields/{field}/unpair"),
                   ("POST", "/api/ho/device/enroll"), ("POST", "/api/ho/device/revoke"),   # the device token (#194)
                   ("POST", "/api/ho/offer/check"), ("POST", "/api/ho/offer/pick"),   # the offers to hockey-online (#196)
                   ("POST", "/api/ho/offer/another"), ("POST", "/api/ho/offer/dismiss"),
                   # #322: "Erneut anbieten" and "Mit Hockey Online verbinden", the same operator login as their siblings
                   ("POST", "/api/ho/offer/again"), ("POST", "/api/ho/offer/connect"),
                   ("POST", "/api/system/net/static"), ("POST", "/api/system/net/dhcp"),   # the Pi's address
                   ("POST", "/api/system/net/revert"), ("POST", "/api/system/net/reset"),
                   ("POST", "/api/light/hall/webhook"), ("DELETE", "/api/light/hall/webhook"),   # the Shelly webhook secret
                   ("POST", "/api/trainer/pairing"),           # the trainer QR pairs a device (issue #29)
                   ("POST", "/api/system/update/install"),     # hands a version to root (issue #76)
                   ("POST", "/api/system/shutdown"),           # powers the Pi off: the panel or the PIN session (issue #72)
                   ("POST", "/api/system/restart")}            # restarts the Pi: the same gate as the shutdown (#163)


def test_token_cannot_change_the_pin_or_get_a_pairing_link(rig):
    """The review's chain: a token changes the PIN, unlocks the admin area with it and mints tokens, or takes the
    pairing link and pairs a device of its own. Every step is refused with 403."""
    _, app = rig
    tok = make_token(app)["token"]
    other = make_token(app, "other")
    c = TestClient(app, client=REMOTE, headers=bearer(tok))
    cfg = app.state.config
    _, dev_token = cfg.add_device("Handy")
    r = c.post("/api/admin/pin", json={"current": "0000", "new": "4711"})
    assert r.status_code == 403, r.text
    r = c.post("/api/admin/pin", json={"new": "4711"})
    assert r.status_code == 403, r.text
    assert cfg.verify_pin("0000") and not cfg.verify_pin("4711")
    for path in ("/api/remote", "/api/remote/qr.svg"):
        r = c.get(path)
        assert r.status_code == 403 and "/r/" not in r.text, path
    assert c.post("/api/remote/revoke", json={}).status_code == 403
    assert cfg.find_device(dev_token) is not None                       # no device revoked
    assert c.delete(f"/api/admin/tokens/{other['id']}").status_code == 403
    assert {t["id"] for t in app.state.auth.tokens.list()} >= {other["id"]}
    assert c.post("/api/admin/tokens", json={"name": "x"}).status_code == 403
    # the PIN-unlocked admin area does all of it
    admin = admin_client(app)
    assert admin.get("/api/remote").status_code == 200 and admin.get("/api/remote/qr.svg").status_code == 200
    assert admin.delete(f"/api/admin/tokens/{other['id']}").status_code == 200
    assert admin.post("/api/admin/pin", json={"current": "0000", "new": "4711"}).status_code == 200
    assert cfg.verify_pin("4711")


def test_pin_change_needs_the_current_pin_and_is_throttled(rig):
    _, app = rig
    admin = admin_client(app)
    cfg = app.state.config
    assert admin.post("/api/admin/pin", json={"new": "4711"}).status_code == 422          # current missing
    assert admin.post("/api/admin/pin", json={"current": "1234", "new": "4711"}).status_code == 403
    assert cfg.verify_pin("0000")
    for _ in range(auth_mod.MAX_PIN_FAILURES - 1):
        assert admin.post("/api/admin/pin", json={"current": "1234", "new": "4711"}).status_code == 403
    assert admin.post("/api/admin/pin", json={"current": "0000", "new": "4711"}).status_code == 429
    assert cfg.verify_pin("0000")


def test_log_mask_keeps_uvicorn_access_lines_intact(rig):
    """uvicorn's AccessFormatter unpacks exactly five args: the mask rewrites them in place (same arity), so the access
    line of a request carrying a token is logged, masked, without a logging error."""
    import socket
    import threading
    import time
    import urllib.error
    import urllib.request

    import uvicorn
    from uvicorn.logging import AccessFormatter

    _, app = rig
    tok = make_token(app)["token"]
    lines, errors = [], []

    class Capture(logging.Handler):
        def emit(self, record):
            lines.append(self.format(record))

        def handleError(self, record):  # logging API name
            errors.append(record)

    handler = Capture()
    handler.setFormatter(AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False))
    access = logging.getLogger("uvicorn.access")
    old_level, old_prop = access.level, access.propagate
    access.addHandler(handler)
    access.setLevel(logging.INFO)
    access.propagate = False
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, access_log=True,
                                        lifespan="off"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    try:
        for _ in range(250):
            if srv.started:
                break
            time.sleep(0.02)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/x?token={tok}", headers=bearer(tok))
        with pytest.raises(urllib.error.HTTPError) as e:
            opener.open(req, timeout=10)
        assert e.value.code == 400
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/config", headers=bearer(tok))
        assert opener.open(req, timeout=10).status == 200
        for _ in range(100):
            if len(lines) >= 2:
                break
            time.sleep(0.02)
    finally:
        srv.should_exit = True
        th.join(5)
        access.removeHandler(handler)
        access.setLevel(old_level)
        access.propagate = old_prop
    assert not errors
    assert len(lines) == 2, lines
    assert "GET /api/x?token=su_***" in lines[0] and "400" in lines[0], lines[0]
    assert "GET /api/config" in lines[1] and "200" in lines[1]
    assert all(tok not in x and tok[3:] not in x for x in lines)
    # a record with a Bearer credential in its args keeps its args tuple (no arity change), masked
    rec = logging.getLogger("stadionuhr").makeRecord("stadionuhr", logging.INFO, __file__, 1,
                                                     "%s header %s (%d)", ("Authorization", f"Bearer {tok}", 7), None)
    assert isinstance(rec.args, tuple) and len(rec.args) == 3
    assert rec.getMessage() == "Authorization header Bearer *** (7)"
    rec = logging.getLogger("stadionuhr").makeRecord("stadionuhr", logging.INFO, __file__, 1,
                                                     "split su_%s at %d%%", (tok[3:], 5), None)
    assert isinstance(rec.args, tuple) and len(rec.args) == 2
    assert rec.getMessage() == "split su_*** at 5%"


# ---- 2nd review finding: unlock, percent-encoded token forms --------------------------------------------------------
def test_admin_unlock_refuses_a_bearer_token(rig):
    _, app = rig
    tok = make_token(app)["token"]
    for client in (TestClient(app, client=REMOTE), TestClient(app, client=LOCAL)):
        r = client.post("/api/admin/unlock", json={"pin": "0000"}, headers=bearer(tok))
        assert r.status_code == 403, r.text
        assert "set-cookie" not in r.headers
    assert TestClient(app, client=LOCAL).post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200


def encoded_forms(tok: str) -> list[str]:
    body = tok[3:]
    return ["su%5F" + body, "SU%5f" + body, "su%255F" + body, "su%5F" + body.replace("_", "%5F"),
            "%73%75%5F" + body, "Su_" + body]


def test_percent_encoded_tokens_are_refused_in_the_query(rig):
    _, app = rig
    tok = make_token(app)["token"]
    c = TestClient(app, client=REMOTE)
    for form in encoded_forms(tok):
        r = c.get(f"/api/state?q={form}")
        assert r.status_code == 400, form[:12]
        assert c.get(f"/api/state?{form}=1").status_code == 400, form[:12]
    assert c.get("/api/state?q=summary_of_a_long_harmless_value&n=su").status_code == 200


def test_percent_encoded_tokens_are_masked_in_access_lines(rig):
    from uvicorn.logging import AccessFormatter
    _, app = rig                                   # create_app installs the log mask
    tok = make_token(app)["token"]
    fmt = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False)
    log = logging.getLogger("uvicorn.access")
    for form in encoded_forms(tok):
        rec = log.makeRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                             ("192.168.1.50:1234", "GET", f"/api/state?q={form}", "1.1", 400), None)
        line = fmt.format(rec)
        assert isinstance(rec.args, tuple) and len(rec.args) == 5
        assert "GET /api/state?q=su_***" in line and "400" in line, line
        assert tok[3:] not in line and tok[3:13] not in line and form not in line, line


def _escape_all(text: str) -> str:
    return "".join(f"%{b:02X}" for b in text.encode())


def test_tokens_hidden_by_escapes_of_escapes_are_masked_in_access_lines(rig):
    """Every character escaped twice (%25%37%33 for s): the guard refuses it after decoding, and the log line never
    shows it either (the word is masked as a whole by the same decoding)."""
    from urllib.parse import unquote
    from uvicorn.logging import AccessFormatter
    _, app = rig
    tok = make_token(app)["token"]
    fmt = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False)
    log = logging.getLogger("uvicorn.access")
    c = TestClient(app, client=REMOTE)
    for form in (_escape_all(_escape_all(tok)), _escape_all(_escape_all("su_")) + tok[3:], "%7%33u_" + tok[3:]):
        assert c.get(f"/api/state?x={form}").status_code == 400, form[:20]
        rec = log.makeRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                             ("192.168.1.50:1234", "GET", f"/api/state?x={form}", "1.1", 400), None)
        line = fmt.format(rec)
        assert len(rec.args) == 5 and "400" in line, line
        decoded = line
        for _ in range(4):
            decoded = unquote(decoded)
        assert tok[3:13] not in decoded, line


def test_a_team_name_with_su_inside_a_word_is_not_taken_for_a_token(rig):
    _, app = rig
    c = TestClient(app, client=LOCAL)
    for q in ("Matsu_Hockeyclub_Berlin_eV", "Tsu_Rinkers_Allstars_2026_Team"):
        assert c.get("/api/teams/search", params={"q": q}).status_code != 400, q
