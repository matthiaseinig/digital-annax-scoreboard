"""Emergency takeover (Notfall-Zugang): a printed QR code with a reusable override code makes a device an operator.

Security properties pinned here: the code is stored only as a salted hash and compared in constant time; it pairs as
operator, never admin; wrong codes are rate limited per client address and logged once per burst; regenerating
invalidates the old code and optionally revokes the devices it paired; the code never shows up in logs, the config
file or any API response except the one-time creation response; no code works while none is configured.
"""

import json
import logging
import re

import pytest
from fastapi.testclient import TestClient

from stadionuhr import auth as auth_mod
from stadionuhr import config as config_mod
from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

REMOTE = ("192.168.1.50", 1234)
OTHER = ("192.168.1.77", 4321)
LOCAL = ("127.0.0.1", 5555)
IPHONE = {"user-agent": "Mozilla/5.0 (iPhone; CPU) Safari/604"}


def server_records(caplog):
    """Log records of the server side. The test client (httpx) logs its own request URLs; a real phone does not."""
    return [r for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))]


def build(tmp_path):
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, "captures", data_dir=tmp_path)
    return app, TestClient(app, client=LOCAL)


def unlock(c, pin="0000"):
    r = c.post("/api/admin/unlock", json={"pin": pin})
    assert r.status_code == 200, r.text
    return r


def create(admin, **body):
    r = admin.post("/api/override", json=body)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def setup(tmp_path):
    app, admin = build(tmp_path)
    unlock(admin)
    return app, admin, tmp_path


# ---- storage ------------------------------------------------------------------------------------------

def test_code_is_random_long_and_stored_only_as_salted_hash(tmp_path):
    cfg = Config(tmp_path)
    info, code = cfg.create_override()
    assert re.fullmatch(r"[A-Za-z0-9_-]{32,}", code)          # URL-safe, 24 random bytes = 192 bits
    raw = (tmp_path / "config.json").read_text()
    assert code not in raw
    rec = json.loads(raw)["override"]
    assert set(rec) == {"id", "salt", "hash", "created_at"}
    assert len(bytes.fromhex(rec["salt"])) >= 16 and len(rec["hash"]) == 64
    assert info == {"id": rec["id"], "created_at": rec["created_at"]}
    assert cfg.verify_override(code)
    assert Config(tmp_path).verify_override(code)              # survives a restart
    _, other = Config(tmp_path / "b").create_override()
    assert other != code


def test_verify_uses_constant_time_compare(tmp_path, monkeypatch):
    cfg = Config(tmp_path)
    _, code = cfg.create_override()
    calls = []
    real = config_mod.hmac.compare_digest

    def spy(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(config_mod.hmac, "compare_digest", spy)
    assert cfg.verify_override(code) and not cfg.verify_override(code[:-1] + ("A" if code[-1] != "A" else "B"))
    assert len(calls) == 2


def test_no_code_works_while_none_is_configured(tmp_path):
    cfg = Config(tmp_path)
    assert cfg.override_info() is None
    for code in ("", " ", "x", "None", "null", "0" * 64):
        assert cfg.verify_override(code) is False
    _, code = cfg.create_override()
    assert cfg.verify_override("") is False
    cfg.clear_override()
    assert cfg.override_info() is None and cfg.verify_override(code) is False


def test_route_refuses_everything_without_a_configured_code(tmp_path):
    app, _ = build(tmp_path)
    c = TestClient(app, client=REMOTE)
    for code in ("x", "%20", "None", "a" * 43):
        r = c.get(f"/o/{code}", follow_redirects=False)
        assert r.status_code == 404 and "set-cookie" not in r.headers
    assert c.get("/api/session").json()["role"] == "viewer"


# ---- pairing ------------------------------------------------------------------------------------------

def test_correct_code_pairs_as_operator_not_admin_and_is_reusable(setup):
    app, admin, _ = setup
    code = create(admin)["code"]
    phone = TestClient(app, client=REMOTE)
    r = phone.get(f"/o/{code}", follow_redirects=False, headers=IPHONE)
    assert r.status_code == 303 and r.headers["location"] == "/panel"
    cookie = r.headers["set-cookie"].lower()
    assert "su_op=" in cookie and "httponly" in cookie and "max-age=" in cookie
    assert r.headers.get("cache-control") == "no-store" and r.headers.get("referrer-policy") == "no-referrer"
    assert phone.get("/api/session").json()["role"] == "operator"
    assert phone.post("/api/clock/start").status_code == 200
    # several devices may take over with the same sheet
    laptop = TestClient(app, client=OTHER)
    assert laptop.get(f"/o/{code}", follow_redirects=False).status_code == 303
    assert laptop.get("/api/session").json()["role"] == "operator"
    devs = admin.get("/api/override").json()["devices"]
    assert len(devs) == 2 and all(d["via"] == "override" for d in devs)
    assert any(d["name"] == "Notfall: iPhone Safari" for d in devs)
    # the general device list marks them too, ordinary /r devices keep their old shape
    assert {d.get("via") for d in admin.get("/api/remote").json()["devices"]} == {"override"}


def test_device_with_a_valid_cookie_is_not_paired_twice(setup):
    app, admin, _ = setup
    code = create(admin)["code"]
    phone = TestClient(app, client=REMOTE)
    phone.get(f"/o/{code}", follow_redirects=False)
    r = phone.get(f"/o/{code}", follow_redirects=False)
    assert r.status_code == 303 and "set-cookie" not in r.headers
    assert len(admin.get("/api/override").json()["devices"]) == 1


def test_override_device_still_needs_the_pin_for_admin(setup):
    app, admin, _ = setup
    code = create(admin)["code"]
    phone = TestClient(app, client=REMOTE)
    phone.get(f"/o/{code}", follow_redirects=False)
    assert phone.get("/api/session").json()["role"] == "operator"
    assert phone.get("/api/override").status_code == 401
    assert phone.post("/api/override", json={}).status_code == 401
    assert phone.post("/api/override/disable", json={}).status_code == 401
    assert phone.get("/api/remote").status_code == 401
    assert phone.post("/api/remote/revoke", json={}).status_code == 401
    assert phone.post("/api/admin/pin", json={"new": "1234"}).status_code == 401
    assert phone.post("/api/config", json={"public_url": "http://evil"}).status_code == 401
    assert phone.post("/api/send/raw", json={"hex": "01"}).status_code == 401
    assert phone.post("/api/admin/unlock", json={"pin": "9999"}).status_code == 403
    unlock(phone)                                                   # with the PIN it becomes admin, as any operator
    assert phone.get("/api/session").json()["role"] == "admin"


def test_admin_routes_need_admin(tmp_path):
    app, panel = build(tmp_path)
    viewer = TestClient(app, client=REMOTE)
    for c in (viewer, panel):                                        # viewer and plain operator
        assert c.get("/api/override").status_code == 401
        assert c.post("/api/override", json={}).status_code == 401
        assert c.post("/api/override/disable", json={}).status_code == 401
    assert app.state.config.override_info() is None


# ---- wrong codes --------------------------------------------------------------------------------------

def test_wrong_codes_are_rate_limited_per_address(setup):
    app, admin, _ = setup
    now = [1000.0]
    app.state.auth.clock = lambda: now[0]
    code = create(admin)["code"]
    attacker = TestClient(app, client=REMOTE)
    for i in range(auth_mod.OVERRIDE_MAX_FAILURES):
        r = attacker.get(f"/o/wrong{i}", follow_redirects=False)
        assert r.status_code == 404 and "set-cookie" not in r.headers
        assert "text/html" in r.headers["content-type"]
    r = attacker.get("/o/wrong-again", follow_redirects=False)
    assert r.status_code == 429 and r.headers.get("retry-after")
    # locked out: even the right code is refused until the window passed
    assert attacker.get(f"/o/{code}", follow_redirects=False).status_code == 429
    assert attacker.get("/api/session").json()["role"] == "viewer"
    # other addresses are not affected
    assert TestClient(app, client=OTHER).get(f"/o/{code}", follow_redirects=False).status_code == 303
    now[0] += auth_mod.OVERRIDE_WINDOW_S + 1
    unlock(admin)
    assert attacker.get(f"/o/{code}", follow_redirects=False).status_code == 303


def test_failure_table_stays_bounded(setup):
    app, _, _ = setup
    now = [1000.0]
    a = app.state.auth
    a.clock = lambda: now[0]
    for i in range(auth_mod.OVERRIDE_MAX_TRACKED + 50):
        TestClient(app, client=(f"10.0.{i // 250}.{i % 250}", 1)).get("/o/nope", follow_redirects=False)
    assert len(a._override_failures) <= auth_mod.OVERRIDE_MAX_TRACKED
    assert len(a._override_burst) <= auth_mod.OVERRIDE_MAX_TRACKED
    now[0] += auth_mod.OVERRIDE_WINDOW_S + 1
    TestClient(app, client=REMOTE).get("/o/nope", follow_redirects=False)
    assert len(a._override_failures) == 1


def test_wrong_codes_are_logged_once_per_burst_without_the_code(setup, caplog):
    app, admin, _ = setup
    now = [1000.0]
    app.state.auth.clock = lambda: now[0]
    create(admin)
    attacker = TestClient(app, client=REMOTE)
    caplog.set_level(logging.DEBUG)
    for i in range(20):
        attacker.get(f"/o/secretguess{i}", follow_redirects=False)
        now[0] += 2
    burst = [r for r in caplog.records if r.name == "stadionuhr.auth"]
    assert len(burst) == 1 and "192.168.1.50" in burst[0].getMessage()
    assert not any("secretguess" in r.getMessage() for r in server_records(caplog))
    now[0] += auth_mod.OVERRIDE_WINDOW_S + 1                         # quiet for a minute: a new burst logs again
    attacker.get("/o/secretguess-late", follow_redirects=False)
    assert len([r for r in caplog.records if r.name == "stadionuhr.auth"]) == 2
    assert not any("secretguess" in r.getMessage() for r in server_records(caplog))


# ---- regenerate and disable ---------------------------------------------------------------------------

def test_regenerate_invalidates_old_code_and_keeps_devices_by_default(setup):
    app, admin, _ = setup
    old = create(admin)["code"]
    phone = TestClient(app, client=REMOTE)
    phone.get(f"/o/{old}", follow_redirects=False)
    new = create(admin)["code"]
    assert new != old
    assert TestClient(app, client=OTHER).get(f"/o/{old}", follow_redirects=False).status_code == 404
    assert phone.get("/api/session").json()["role"] == "operator"     # not asked to revoke
    assert TestClient(app, client=OTHER).get(f"/o/{new}", follow_redirects=False).status_code == 303


def test_regenerate_can_revoke_override_devices_only(setup):
    app, admin, _ = setup
    # an ordinary paired device (one-time /r token) must survive
    token = admin.get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    normal = TestClient(app, client=("192.168.1.60", 1))
    assert normal.get(f"/r/{token}", follow_redirects=False).status_code == 303
    old = create(admin)["code"]
    phone = TestClient(app, client=REMOTE)
    phone.get(f"/o/{old}", follow_redirects=False)
    res = create(admin, revoke_devices=True)
    assert res["revoked"] == 1 and res["devices"] == []
    assert phone.get("/api/session").json()["role"] == "viewer"
    assert normal.get("/api/session").json()["role"] == "operator"
    assert TestClient(app, client=OTHER).get(f"/o/{old}", follow_redirects=False).status_code == 404


def test_disable_turns_the_code_off(setup):
    app, admin, _ = setup
    code = create(admin)["code"]
    phone = TestClient(app, client=REMOTE)
    phone.get(f"/o/{code}", follow_redirects=False)
    r = admin.post("/api/override/disable", json={"revoke_devices": True})
    assert r.status_code == 200 and r.json()["configured"] is False and r.json()["revoked"] == 1
    assert phone.get("/api/session").json()["role"] == "viewer"
    assert TestClient(app, client=OTHER).get(f"/o/{code}", follow_redirects=False).status_code == 404


def test_revoke_single_override_device_through_the_remote_route(setup):
    app, admin, _ = setup
    code = create(admin)["code"]
    a, b = TestClient(app, client=REMOTE), TestClient(app, client=OTHER)
    a.get(f"/o/{code}", follow_redirects=False)
    b.get(f"/o/{code}", follow_redirects=False)
    first = admin.get("/api/override").json()["devices"][0]
    admin.post("/api/remote/revoke", json={"id": first["id"]}).raise_for_status()
    roles = sorted(c.get("/api/session").json()["role"] for c in (a, b))
    assert roles == ["operator", "viewer"]


# ---- the code never leaks -----------------------------------------------------------------------------

def test_code_only_in_the_creation_response(setup):
    app, admin, tmp_path = setup
    res = create(admin)
    code = res["code"]
    assert res["urls"] and all(u.endswith(f"/o/{code}") for u in res["urls"])
    assert len(res["qr"]) == len(res["urls"]) and all("<svg" in s for s in res["qr"])
    phone = TestClient(app, client=REMOTE)
    phone.get(f"/o/{code}", follow_redirects=False, headers=IPHONE)
    reads = [admin.get(p) for p in ("/api/override", "/api/remote", "/api/config", "/api/session", "/api/state",
                                    "/api/system/health")]
    reads.append(admin.post("/api/override/disable", json={}))
    for r in reads:
        assert r.status_code == 200, r.url                           # a real answer, not a trivial 404
        assert code not in r.text, r.url
    assert code not in (tmp_path / "config.json").read_text()
    info = admin.get("/api/override").json()
    assert set(info) >= {"configured", "created_at", "devices", "bases"}


def test_creation_response_is_not_cached(setup):
    _, admin, _ = setup
    r = admin.post("/api/override", json={})
    assert r.headers.get("cache-control") == "no-store"


def test_code_never_reaches_the_logs(setup, caplog):
    app, admin, _ = setup
    caplog.set_level(logging.DEBUG)
    code = create(admin)["code"]
    phone = TestClient(app, client=REMOTE)
    phone.get(f"/o/{code}", follow_redirects=False)
    for i in range(8):
        TestClient(app, client=OTHER).get(f"/o/{code}x{i}", follow_redirects=False)
    create(admin, revoke_devices=True)
    assert server_records(caplog)
    for rec in server_records(caplog):
        assert code not in rec.getMessage() and code not in repr(rec.args)


def test_access_log_redacts_override_paths(setup):
    """uvicorn logs every request path (journal and /var/log/stadionuhr): the /o/<code> part is masked."""
    import uvicorn

    app, admin, _ = setup
    code = create(admin)["code"]
    uvicorn.Config(app, log_level="info")                            # uvicorn configures its loggers here
    seen = []

    class Grab(logging.Handler):
        def emit(self, record):
            seen.append(self.format(record))

    access = logging.getLogger("uvicorn.access")
    h = Grab()
    access.addHandler(h)
    try:
        access.info('%s - "%s %s HTTP/%s" %d', "192.168.1.50:1234", "GET", f"/o/{code}", "1.1", 303)
        access.info('%s - "%s %s HTTP/%s" %d', "192.168.1.50:1234", "GET", f"/o/{code}?x=1", "1.1", 303)
        access.info('%s - "%s %s HTTP/%s" %d', "192.168.1.50:1234", "GET", "/api/state", "1.1", 200)
    finally:
        access.removeHandler(h)
    assert len(seen) == 3 and all(code not in s for s in seen)
    assert "/o/***" in seen[0] and "/api/state" in seen[2]


# ---- review finding: pairing flood, log masking, oversized input, cross-origin -----------------------

def test_override_devices_are_capped_and_the_oldest_is_replaced(setup):
    """A valid code must not grow the device list without bound: at the cap the oldest override device is replaced."""
    app, admin, _ = setup
    code = create(admin)["code"]
    phones = []
    for i in range(config_mod.OVERRIDE_MAX_DEVICES + 5):
        c = TestClient(app, client=(f"10.1.0.{i + 1}", 1))
        assert c.get(f"/o/{code}", follow_redirects=False).status_code == 303
        phones.append(c)
    devs = admin.get("/api/override").json()["devices"]
    assert len(devs) == config_mod.OVERRIDE_MAX_DEVICES
    roles = [c.get("/api/session").json()["role"] for c in phones]
    assert roles[:5] == ["viewer"] * 5                                             # the five oldest were replaced
    assert roles[5:] == ["operator"] * config_mod.OVERRIDE_MAX_DEVICES
    # ordinary /r devices do not count against the override cap
    token = admin.get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    assert TestClient(app, client=OTHER).get(f"/r/{token}", follow_redirects=False).status_code == 303
    assert len(admin.get("/api/override").json()["devices"]) == config_mod.OVERRIDE_MAX_DEVICES
    assert len(admin.get("/api/remote").json()["devices"]) == config_mod.OVERRIDE_MAX_DEVICES + 1


def test_successful_pairings_are_rate_limited_per_address(setup):
    app, admin, _ = setup
    now = [1000.0]
    app.state.auth.clock = lambda: now[0]
    code = create(admin)["code"]
    for _ in range(auth_mod.OVERRIDE_PAIR_MAX):
        r = TestClient(app, client=REMOTE).get(f"/o/{code}", follow_redirects=False)      # cookie-less every time
        assert r.status_code == 303 and "set-cookie" in r.headers
    r = TestClient(app, client=REMOTE).get(f"/o/{code}", follow_redirects=False)
    assert r.status_code == 429 and r.headers.get("retry-after") and "set-cookie" not in r.headers
    unlock(admin)
    assert len(admin.get("/api/override").json()["devices"]) == auth_mod.OVERRIDE_PAIR_MAX      # the 6th added none
    # a device that already holds a valid cookie is not counted and not refused
    phone = TestClient(app, client=OTHER)
    assert phone.get(f"/o/{code}", follow_redirects=False).status_code == 303
    for _ in range(10):
        assert phone.get(f"/o/{code}", follow_redirects=False).status_code == 303
    # other addresses are not affected, and the window passes
    assert TestClient(app, client=("10.9.9.9", 1)).get(f"/o/{code}", follow_redirects=False).status_code == 303
    now[0] += auth_mod.OVERRIDE_PAIR_WINDOW_S + 1
    unlock(admin)
    assert TestClient(app, client=REMOTE).get(f"/o/{code}", follow_redirects=False).status_code == 303


def test_pairing_table_stays_bounded(setup):
    app, admin, _ = setup
    code = create(admin)["code"]
    for i in range(auth_mod.OVERRIDE_MAX_TRACKED + 30):
        TestClient(app, client=(f"10.2.{i // 250}.{i % 250}", 1)).get(f"/o/{code}", follow_redirects=False)
    assert len(app.state.auth._override_pairings) <= auth_mod.OVERRIDE_MAX_TRACKED


@pytest.mark.parametrize("path", [
    "/o/{c}", "/O/{c}", "/0/{c}", "/o/{c}?x=1", "/O/{c}?x=1", "/x/{c}", "/{c}", "/ö/{c}",
    "/o/%43{c2}", "/%6F/{c}", "/%4f/{c}", "/%2Fo%2F{c}", "/o/{c}/", "/o/{c}%2Fmore", "/o/short",
])
def test_redaction_masks_codes_whatever_the_prefix(setup, path):
    app, admin, _ = setup
    code = create(admin)["code"]
    text = path.format(c=code, c2=code[1:])
    out = auth_mod.redact_override(f'192.168.1.50:1234 - "GET {text} HTTP/1.1" 404')
    assert code not in out and code[1:] not in out and "short" not in out
    assert "/api/state" in auth_mod.redact_override("GET /api/state HTTP/1.1")


def test_redaction_filter_masks_case_insensitively_and_percent_encoded(setup):
    app, admin, _ = setup
    code = create(admin)["code"]
    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                            ("192.168.1.50:1234", "GET", f"/O/{code}", "1.1", 404), None)
    assert auth_mod.RedactOverrideFilter().filter(rec)
    assert code not in rec.getMessage()
    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, f"GET /0/{code} done", None, None)
    assert auth_mod.RedactOverrideFilter().filter(rec)
    assert code not in rec.getMessage()


def test_verify_override_refuses_oversized_input_before_hashing(tmp_path, monkeypatch):
    cfg = Config(tmp_path)
    _, code = cfg.create_override()
    calls = []
    real = Config._override_digest
    monkeypatch.setattr(Config, "_override_digest", staticmethod(lambda s, c: calls.append(c) or real(s, c)))
    assert cfg.verify_override(code) is True and len(calls) == 1
    calls.clear()
    # oversized input is refused without hashing, even when its first OVERRIDE_MAX_LEN characters are the code
    assert cfg.verify_override(code + "A" * (config_mod.OVERRIDE_MAX_LEN + 1)) is False
    assert cfg.verify_override("A" * (config_mod.OVERRIDE_MAX_LEN + 1)) is False
    assert calls == []
    assert cfg.verify_override("A" * config_mod.OVERRIDE_MAX_LEN) is False and len(calls) == 1   # at the limit: hashed


def test_verify_override_accepts_a_code_at_the_limit(tmp_path, monkeypatch):
    """The boundary is exact: a stored code of OVERRIDE_MAX_LEN characters still verifies, one more does not."""
    cfg = Config(tmp_path)
    monkeypatch.setattr(config_mod.secrets, "token_urlsafe", lambda n: "k" * config_mod.OVERRIDE_MAX_LEN)
    _, code = cfg.create_override()
    assert len(code) == config_mod.OVERRIDE_MAX_LEN and cfg.verify_override(code) is True
    assert cfg.verify_override(code + "k") is False


@pytest.mark.parametrize("route,body", [("/api/override", {}), ("/api/override/disable", {}),
                                        ("/api/remote/rename", {"id": "abcd", "name": "Neu"})])
def test_admin_posts_refuse_cross_origin_requests(setup, route, body):
    app, admin, _ = setup
    create(admin)
    for hdrs in ({"origin": "http://evil.example"}, {"origin": "null"},
                 {"origin": "http://testserver.evil.example"}, {"referer": "http://evil.example/page"}):
        r = admin.post(route, json=body, headers=hdrs)
        assert r.status_code == 403, (hdrs, r.text)
    assert admin.get("/api/override").json()["configured"] is True              # nothing happened
    # same-origin (Origin or Referer matching Host) and header-less (curl, tests) requests still work
    for hdrs in ({"origin": "http://testserver"}, {"referer": "http://testserver/panel"}, {}):
        r = admin.post(route, json=body, headers=hdrs)
        assert r.status_code in (200, 404), (route, hdrs, r.status_code)
        create(admin)                                                         # re-arm (disable switched it off)
