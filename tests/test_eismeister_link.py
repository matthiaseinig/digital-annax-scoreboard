"""The permanent Eismeister link (issue #66): /e/<token> in a bookmark opens the Eismeister page on the ice master's computer.

Every guard is pinned: the token is stored hashed and shown once, only the PIN-unlocked admin (never an API token, a plain
operator or a trainer) creates, regenerates and revokes it, a wrong token is 404 with per-address rate limiting, the opened
device is an operator and never admin, revoking or regenerating ends the old devices, and the token is neither an API
token, a device cookie, nor the emergency code, and never reaches the log or any response but the creation response."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from stadionuhr import auth as auth_mod
from stadionuhr.auth import OP_COOKIE, redact_override
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5555)
PC = ("192.168.1.80", 4000)
OTHER = ("192.168.1.81", 4001)
FIREFOX = {"user-agent": "Mozilla/5.0 (Windows NT 10.0) Gecko/20100101 Firefox/130.0"}


@pytest.fixture
def rig(tmp_path):
    app = create_app(Engine(MockTransport(), Scoreboard()), "captures", data_dir=tmp_path)
    admin = TestClient(app, client=LOCAL)
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    return app, admin, tmp_path


def create(admin):
    r = admin.post("/api/eismeister/link")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["qr"].startswith("<svg")
    return body, body["url"].rsplit("/e/", 1)[1]


def open_link(app, token, client=PC):
    c = TestClient(app, client=client, headers=FIREFOX)
    return c, c.get(f"/e/{token}", follow_redirects=False)


def test_the_link_opens_the_eismeister_page_as_an_operator_never_admin(rig):
    app, admin, _ = rig
    body, token = create(admin)
    assert len(token) >= 43 and body["devices"] == []                          # 256 bit, urlsafe
    c, r = open_link(app, token)
    assert r.status_code == 303 and r.headers["location"] == "/panel#eismeister"
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    assert c.cookies.get(OP_COOKIE)
    s = c.get("/api/session").json()
    assert s["role"] == "operator"
    assert c.post("/api/clock/start").status_code == 200                       # it operates ...
    assert c.get("/api/override").status_code == 401                          # ... but is no admin
    assert c.post("/api/eismeister/link").status_code == 401
    dev = admin.get("/api/eismeister/link").json()["devices"]
    assert len(dev) == 1 and dev[0]["via"] == "eismeister" and dev[0]["name"].startswith("Eismeister: Windows Firefox")
    assert "role" not in dev[0]


def test_an_already_paired_browser_is_sent_on_without_a_new_device(rig):
    app, admin, _ = rig
    _, token = create(admin)
    c, _ = open_link(app, token)
    r = c.get(f"/e/{token}", follow_redirects=False)
    assert r.status_code == 303 and "set-cookie" not in r.headers
    assert len(admin.get("/api/eismeister/link").json()["devices"]) == 1
    # the panel itself (localhost) needs no device either
    assert admin.get(f"/e/{token}", follow_redirects=False).status_code == 303
    assert len(admin.get("/api/eismeister/link").json()["devices"]) == 1


def test_a_trainer_phone_that_opens_the_link_becomes_an_eismeister_device(rig):
    app, admin, _ = rig
    _, token = create(admin)
    tq = admin.post("/api/trainer/pairing").json()["url"].rsplit("/t/", 1)[1]
    c = TestClient(app, client=PC, headers=FIREFOX)
    assert c.get(f"/t/{tq}", follow_redirects=False).status_code == 303
    assert c.get("/api/session").json()["role"] == "trainer"
    assert c.get(f"/e/{token}", follow_redirects=False).status_code == 303
    assert c.get("/api/session").json()["role"] == "operator"


def test_wrong_tokens_are_404_then_429_per_address_and_never_lock_the_override(rig):
    app, admin, _ = rig
    _, token = create(admin)
    assert admin.post("/api/override").status_code == 200
    bad = TestClient(app, client=PC)
    for _i in range(auth_mod.OVERRIDE_MAX_FAILURES):
        r = bad.get("/e/" + "x" * 43, follow_redirects=False)
        assert r.status_code == 404 and "set-cookie" not in r.headers
    r = bad.get(f"/e/{token}", follow_redirects=False)                          # even the right one: locked, learns nothing
    assert r.status_code == 429 and r.headers.get("retry-after") and "set-cookie" not in r.headers
    assert TestClient(app, client=OTHER).get(f"/e/{token}", follow_redirects=False).status_code == 303
    assert bad.get("/o/" + "y" * 32, follow_redirects=False).status_code == 404   # the override counters are separate


def test_the_lockout_ends_after_the_window(rig):
    app, admin, _ = rig
    _, token = create(admin)
    now = [1000.0]
    app.state.auth.clock = lambda: now[0]
    bad = TestClient(app, client=PC)
    for _i in range(auth_mod.OVERRIDE_MAX_FAILURES):
        bad.get("/e/nope", follow_redirects=False)
    assert bad.get(f"/e/{token}", follow_redirects=False).status_code == 429
    now[0] += auth_mod.OVERRIDE_WINDOW_S + 1
    assert bad.get(f"/e/{token}", follow_redirects=False).status_code == 303


def test_no_link_configured_means_nothing_opens(rig):
    app, admin, _ = rig
    for t in ("x", "x" * 43, "None", "null", "%00"):
        assert TestClient(app, client=PC).get(f"/e/{t}", follow_redirects=False).status_code == 404
    assert admin.get("/api/eismeister/link").json()["active"] is False


def test_pairing_a_cookieless_loop_is_bounded(rig):
    app, admin, _ = rig
    _, token = create(admin)
    codes = [TestClient(app, client=PC).get(f"/e/{token}", follow_redirects=False).status_code
             for _ in range(auth_mod.OVERRIDE_PAIR_MAX + 2)]
    assert codes == [303] * auth_mod.OVERRIDE_PAIR_MAX + [429, 429]
    assert len(admin.get("/api/eismeister/link").json()["devices"]) == auth_mod.OVERRIDE_PAIR_MAX


def test_device_list_stays_bounded(rig, monkeypatch):
    from stadionuhr import config as config_mod
    app, admin, _ = rig
    monkeypatch.setattr(config_mod, "EISMEISTER_MAX_DEVICES", 3)
    _, token = create(admin)
    for i in range(5):
        open_link(app, token, client=(f"192.168.2.{i}", 1))
    assert len(admin.get("/api/eismeister/link").json()["devices"]) == 3


def test_regenerating_replaces_the_token_and_ends_the_old_devices(rig):
    app, admin, _ = rig
    _, old = create(admin)
    pc, _ = open_link(app, old)
    assert pc.get("/api/session").json()["role"] == "operator"
    body, new = create(admin)
    assert new != old and body["revoked"] == 1 and body["devices"] == []
    assert pc.get("/api/session").json()["role"] == "viewer"
    assert TestClient(app, client=OTHER).get(f"/e/{old}", follow_redirects=False).status_code == 404
    assert open_link(app, new)[1].status_code == 303


def test_revoking_removes_the_link_and_its_devices_but_no_other_device(rig):
    app, admin, _ = rig
    _, token = create(admin)
    pc, _ = open_link(app, token)
    other_token = admin.get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    phone = TestClient(app, client=OTHER)
    assert phone.get(f"/r/{other_token}", follow_redirects=False).status_code == 303
    r = admin.post("/api/eismeister/link/revoke")
    assert r.status_code == 200 and r.json()["revoked"] == 1 and r.json()["active"] is False
    assert pc.get("/api/session").json()["role"] == "viewer"
    assert phone.get("/api/session").json()["role"] == "operator"
    assert open_link(app, token, client=("192.168.9.9", 1))[1].status_code == 404


def test_only_the_pin_unlocked_admin_manages_the_link(rig):
    app, admin, _ = rig
    _, token = create(admin)
    pc, _ = open_link(app, token)                                               # an operator device
    tok = admin.post("/api/admin/tokens", json={"name": "ci"}).json()["token"]
    tq = admin.post("/api/trainer/pairing").json()["url"].rsplit("/t/", 1)[1]
    trainer = TestClient(app, client=OTHER)
    trainer.get(f"/t/{tq}", follow_redirects=False)
    anyone = TestClient(app, client=("192.168.1.99", 1))
    for who, want in ((anyone, 401), (pc, 401), (trainer, 403), (TestClient(app, client=LOCAL), 401)):
        for method, path in (("GET", "/api/eismeister/link"), ("POST", "/api/eismeister/link"),
                             ("POST", "/api/eismeister/link/revoke")):
            r = who.request(method, path)
            assert r.status_code == want, (method, path, r.status_code)
    for method, path in (("GET", "/api/eismeister/link"), ("POST", "/api/eismeister/link"),
                         ("POST", "/api/eismeister/link/revoke")):
        r = anyone.request(method, path, headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 403, (method, path)                           # an API token never touches it
    assert admin.get("/api/eismeister/link").json()["active"] is True           # nothing changed
    assert admin.post("/api/eismeister/link", headers={"Origin": "http://evil.example"}).status_code == 403


def test_the_token_is_not_an_api_token_a_device_cookie_or_a_query_parameter(rig):
    app, admin, _ = rig
    _, token = create(admin)
    c = TestClient(app, client=PC)
    assert c.get("/api/admin/tokens", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert c.get("/api/state", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    c.cookies.set(OP_COOKIE, token)
    assert c.get("/api/session").json()["role"] == "viewer"
    assert c.get("/api/override").status_code == 401
    assert c.get(f"/api/session?token={token}").status_code == 400               # no credential in a query string
    assert c.get("/api/session?e=" + token).json().get("role") in (None, "viewer")
    assert c.get(f"/o/{token}", follow_redirects=False).status_code == 404       # not the emergency code
    assert c.get(f"/r/{token}", follow_redirects=False).status_code == 410       # not an operator QR
    assert c.get(f"/t/{token}", follow_redirects=False).status_code == 410       # not a trainer QR


def test_the_override_code_does_not_open_the_link(rig):
    app, admin, _ = rig
    create(admin)
    code = admin.post("/api/override").json()["code"]
    assert TestClient(app, client=PC).get(f"/e/{code}", follow_redirects=False).status_code == 404


def test_only_a_hash_is_stored_and_the_token_is_in_no_response_or_backup(rig):
    app, admin, tmp = rig
    body, token = create(admin)
    raw = "".join(p.read_text() for p in tmp.rglob("*.json"))
    assert token not in raw and "eismeister_link" in raw
    rec = json.loads((tmp / "config.json").read_text())["eismeister_link"]
    assert set(rec) == {"id", "salt", "hash", "created_at"} and len(rec["hash"]) == 64
    pc, _ = open_link(app, token)
    seen = [admin.get("/api/eismeister/link"), admin.get("/api/remote"), admin.get("/api/session"),
            pc.get("/api/session"), admin.get("/api/override"), admin.get("/api/admin/tokens")]
    for r in seen:
        assert token not in r.text and rec["hash"] not in r.text, r.request.url
    assert "eismeister_link" in __import__("stadionuhr.backup", fromlist=["x"]).SECRET_TOP


def test_the_token_is_masked_in_the_access_log_and_never_logged_elsewhere(rig, caplog):
    import uvicorn
    app, admin, _ = rig
    caplog.set_level(logging.DEBUG)
    _, token = create(admin)
    for path in (f"/e/{token}", f"/E/{token}", f"/%65/{token}", f"/e//{token}", f"/e/%2F{token}", f"//e//{token}",
                 f"/e/{token}?x=1"):
        out = redact_override(f'192.168.1.80:4000 - "GET {path} HTTP/1.1" 303')
        assert token not in out and "***" in out, path
    uvicorn.Config(app, log_level="info")
    seen = []

    class Grab(logging.Handler):
        def emit(self, record):
            seen.append(self.format(record))
    access = logging.getLogger("uvicorn.access")
    h = Grab()
    access.addHandler(h)
    try:
        access.info('%s - "%s %s HTTP/%s" %d', "192.168.1.80:4000", "GET", f"/e/{token}", "1.1", 303)
    finally:
        access.removeHandler(h)
    assert len(seen) == 1 and token not in seen[0] and "/e/***" in seen[0], seen
    open_link(app, token)
    TestClient(app, client=OTHER).get("/e/" + "z" * 43)
    own = [r for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))]
    assert own and not any(token in r.getMessage() or "z" * 43 in r.getMessage() for r in own)


def test_the_route_is_on_the_trainer_allow_list_and_the_management_routes_are_not():
    from stadionuhr.trainer import TRAINER_ALLOW
    assert "GET /e/{token}" in TRAINER_ALLOW
    assert not [k for k in TRAINER_ALLOW if "/api/eismeister" in k]


def test_only_the_pin_unlocked_admin_shows_a_one_time_operator_pairing_qr(rig):
    app, admin, _ = rig
    r = admin.post("/api/eismeister/pairing")                                   # the unlocked admin session
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["qr"].startswith("<svg") and "/r/" in body["url"]
    code = body["url"].rsplit("/r/", 1)[1]
    phone = TestClient(app, client=PC)
    assert phone.get(f"/r/{code}", follow_redirects=False).status_code == 303
    assert phone.get("/api/session").json()["role"] == "operator"
    assert TestClient(app, client=OTHER).get(f"/r/{code}", follow_redirects=False).status_code == 410   # once only
    # without the PIN: the panel itself (localhost operator), a paired operator device, a viewer: 401
    assert TestClient(app, client=LOCAL).post("/api/eismeister/pairing").status_code == 401
    assert phone.post("/api/eismeister/pairing").status_code == 401
    assert TestClient(app, client=OTHER).post("/api/eismeister/pairing").status_code == 401
    # a trainer phone: 403 (default deny); an API token: 403 (needs the PIN-unlocked area)
    tq = admin.post("/api/trainer/pairing").json()["url"].rsplit("/t/", 1)[1]
    trainer = TestClient(app, client=("192.168.1.90", 1))
    trainer.get(f"/t/{tq}", follow_redirects=False)
    assert trainer.post("/api/eismeister/pairing").status_code == 403
    tok = admin.post("/api/admin/tokens", json={"name": "ci"}).json()["token"]
    assert TestClient(app, client=OTHER).post("/api/eismeister/pairing",
                                              headers={"Authorization": f"Bearer {tok}"}).status_code == 403
    assert admin.post("/api/eismeister/pairing", headers={"Origin": "http://evil.example"}).status_code == 403


def test_trainer_pairing_still_needs_no_pin(rig):
    app, _admin, _ = rig
    assert TestClient(app, client=LOCAL).post("/api/trainer/pairing").status_code == 200   # an operator, no admin unlock


def test_the_panel_asks_for_the_pin_before_the_eismeister_code():
    from pathlib import Path
    src = (Path(__file__).parent.parent / "stadionuhr/web/panel/trainer-pair.js").read_text("utf-8")
    assert "kind === 'eismeister' && !isAdmin()" in src and "/api/admin/unlock" in src


def test_regenerating_replaces_the_token_before_the_devices_are_revoked(rig, monkeypatch):
    """The race: between revoking the old devices and replacing the token the old link still worked and could mint a device
    that survived. The token goes first, so inside the revoke the old link is already dead."""
    app, admin, _ = rig
    _, old = create(admin)
    config = app.state.config
    seen = []
    real = config.revoke_devices

    def hooked(*a, **kw):
        seen.append(TestClient(app, client=OTHER).get(f"/e/{old}", follow_redirects=False).status_code)
        return real(*a, **kw)
    monkeypatch.setattr(config, "revoke_devices", hooked)
    create(admin)
    assert seen == [404]
    assert admin.get("/api/eismeister/link").json()["devices"] == []


def test_the_revoke_route_refuses_a_cross_origin_request(rig):
    app, admin, _ = rig
    create(admin)
    r = admin.post("/api/eismeister/link/revoke", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    assert admin.get("/api/eismeister/link").json()["active"] is True


def test_the_emergency_sheet_lockout_does_not_lock_the_eismeister_link(rig):
    app, admin, _ = rig
    _, token = create(admin)
    admin.post("/api/override")
    bad = TestClient(app, client=PC)
    for _i in range(auth_mod.OVERRIDE_MAX_FAILURES):
        assert bad.get("/o/" + "q" * 32, follow_redirects=False).status_code == 404
    assert bad.get("/o/" + "q" * 32, follow_redirects=False).status_code == 429          # /o/ is locked for this address
    assert bad.get(f"/e/{token}", follow_redirects=False).status_code == 303             # /e/ is not


def test_each_log_masking_layer_works_on_its_own():
    short = "abc123"                                           # too short for the code-shaped rule: only the prefix rule masks it
    for path in (f"/e/{short}", f"/E/{short}", f"/%65/{short}", f"/e//{short}", f"/e/%2F{short}"):
        out = auth_mod._OVERRIDE_PATH.sub(r"\1***", f"GET {path} HTTP/1.1")
        assert short not in out and "***" in out, path
        assert short in auth_mod._CODE_SHAPED.sub("***", f"GET {path} HTTP/1.1")          # the other rule would not have
    long = "k" * 43                                            # a wrong prefix: only the code-shaped rule masks it
    for path in (f"/x/{long}", f"/api/{long}", f"/e{long}"):
        line = f"GET {path} HTTP/1.1"
        assert auth_mod._OVERRIDE_PATH.sub(r"\1***", line) == line
        assert long not in auth_mod._CODE_SHAPED.sub("***", line)
    # the logging filter alone, on the record's message and on its arguments
    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4:5", "GET", f"/e/{long}", "1.1", 200), None)
    assert auth_mod.RedactOverrideFilter().filter(rec)
    assert long not in rec.getMessage() and "/e/***" in rec.getMessage()
    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, f"GET /e/{long} HTTP/1.1", (), None)
    auth_mod.RedactOverrideFilter().filter(rec)
    assert long not in rec.getMessage()


def test_many_wrong_tokens_are_compared_at_full_length(rig, monkeypatch):
    from stadionuhr import config as config_mod
    app, admin, _ = rig
    _, token = create(admin)
    config = app.state.config
    lengths = []
    real = config_mod.hmac.compare_digest
    monkeypatch.setattr(config_mod.hmac, "compare_digest", lambda a, b: lengths.append((len(a), len(b))) or real(a, b))
    wrong = [token[:-1] + c for c in "ABCDEFGHIJ" if token[-1] != c] + [token[:i] + "_" + token[i + 1:] for i in range(0, 40, 4)]
    wrong += [token[:-1], token + "x", token.upper(), token.lower(), "", "x" * 129, token * 4]
    assert not any(config.verify_eismeister_link(w) for w in wrong if w != token)
    assert config.verify_eismeister_link(token)
    assert lengths and set(lengths) == {(64, 64)}              # every digest compare is the whole 256-bit HMAC
    assert len(lengths) >= len(wrong) - 3                     # (empty and over-long input never reach the hash)


def test_a_pin_entered_for_the_eismeister_code_does_not_outlive_the_polls(tmp_path):
    """The PIN is typed on the Eismeister page for one code. The page polls (state, session, relay status) every few
    seconds; none of that may keep the admin session alive: two hours later the computer is an operator again."""
    app = create_app(Engine(MockTransport(), Scoreboard()), "captures", data_dir=tmp_path)
    now = [5000.0]
    app.state.auth.clock = lambda: now[0]
    pc = TestClient(app, client=LOCAL)
    assert pc.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    assert pc.post("/api/eismeister/pairing").status_code == 200
    for _ in range(480):
        now[0] += 15
        for path in ("/api/session", "/api/state", "/api/sound/status"):
            pc.get(path)
    assert pc.get("/api/session").json()["role"] == "operator"
    assert pc.post("/api/eismeister/pairing").status_code == 401


def test_the_panel_locks_the_admin_session_again_when_the_eismeister_code_closes():
    from pathlib import Path
    src = (Path(__file__).parent.parent / "stadionuhr/web/panel/trainer-pair.js").read_text("utf-8")
    assert "/api/admin/lock" in src and "lockAfter: true" in src and "onClose: () => { if (lockAfter) relock(); }" in src


def test_a_request_that_verified_the_old_token_cannot_mint_a_device_after_a_regenerate(rig, monkeypatch):
    """Order 1: /e/ checked the old token, then the admin regenerated, then the device is created. The creation re-checks the
    stored link under the lock and refuses; no device exists afterwards."""
    app, admin, _ = rig
    _, old = create(admin)
    real = app.state.auth.check_eismeister_link

    def check_then_regenerate(request, token):
        link_id = real(request, token)
        assert link_id is not None
        create(admin)                                        # the regenerate lands between the check and the device
        return link_id
    monkeypatch.setattr(app.state.auth, "check_eismeister_link", check_then_regenerate)
    pc = TestClient(app, client=PC, headers=FIREFOX)
    r = pc.get(f"/e/{old}", follow_redirects=False)
    assert r.status_code == 404 and "set-cookie" not in r.headers
    assert admin.get("/api/eismeister/link").json()["devices"] == []
    assert pc.get("/api/session").json()["role"] == "viewer"


def test_a_device_of_the_old_link_is_dead_even_before_its_revoke_runs(rig, monkeypatch):
    """Order 2: the device was created through the old link just before the token was replaced, and the revoke has not run
    (or never does). find_device refuses a device whose link is not the current one."""
    app, admin, _ = rig
    _, old = create(admin)
    pc, r = open_link(app, old)
    assert r.status_code == 303 and pc.get("/api/session").json()["role"] == "operator"
    monkeypatch.setattr(app.state.config, "revoke_devices", lambda *a, **kw: 0)        # the revoke never happens
    _, new = create(admin)
    assert pc.get("/api/session").json()["role"] == "viewer"
    assert pc.post("/api/clock/start").status_code == 401
    # a device of the new link works; the stale one stays refused (also after a plain revoke of the link)
    pc2, _ = open_link(app, new, client=OTHER)
    assert pc2.get("/api/session").json()["role"] == "operator"
    monkeypatch.undo()
    admin.post("/api/eismeister/link/revoke")
    assert pc2.get("/api/session").json()["role"] == "viewer"


def test_the_config_creation_refuses_a_stale_or_missing_link(rig):
    app, admin, _ = rig
    config = app.state.config
    assert config.add_eismeister_device("x", "0" * 8) is None            # no link at all
    info, _ = create(admin)[0]["info"], None
    assert config.add_eismeister_device("x", "f" * 8) is None            # another link id
    made = config.add_eismeister_device("x", info["id"])
    assert made is not None and made[0]["via"] == "eismeister"


def test_an_eismeister_device_without_a_link_id_is_refused(rig):
    """None == None: a device tagged via eismeister but without a link id must not resolve while no link is configured, nor
    while one is."""
    app, admin, _ = rig
    config = app.state.config
    _rec, dev_token = config.add_device("old", via="eismeister")              # no link_id
    pc = TestClient(app, client=PC)
    pc.cookies.set(OP_COOKIE, dev_token)
    assert config.eismeister_link_info() is None and config.find_device(dev_token) is None
    assert pc.get("/api/session").json()["role"] == "viewer"
    create(admin)
    assert config.find_device(dev_token) is None
    assert pc.get("/api/session").json()["role"] == "viewer"
