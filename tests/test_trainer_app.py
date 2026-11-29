"""The trainer home-screen app (issue #75): the per-device app link, the manifest, revoke, log masking, and "Training
starten" on an idle board only."""
import json
import re

from fastapi.testclient import TestClient
from test_trainer_role import LOCAL, OTHER, PHONE, admin, pair_trainer, qr, rig  # noqa: F401  (rig is a fixture)

from stadionuhr.auth import OP_COOKIE, redact_override
from stadionuhr.trainer import APP_COOKIE


def app_token(phone) -> str:
    token = phone.cookies.get(APP_COOKIE)
    assert token and len(token) >= 43              # 32 random bytes, urlsafe
    return token


def manifest(client) -> dict:
    r = client.get("/trainer/manifest.webmanifest")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/manifest+json")
    assert r.headers["cache-control"] == "no-store"
    return r.json()


# ---- the app link ------------------------------------------------------------------------------------------------
def test_pairing_gives_the_phone_an_app_link_stored_only_as_a_hash(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    token = app_token(phone)
    assert token != phone.cookies.get(OP_COOKIE)
    raw = (app.state.config.data_dir / "config.json").read_text()
    assert token not in raw and phone.cookies.get(OP_COOKIE) not in raw
    stored = json.loads(raw)["devices"][0]
    assert re.fullmatch(r"[0-9a-f]{64}", stored["app_hash"])
    devs = admin(app).get("/api/remote").json()["devices"]
    assert devs[0]["app_link"] is True and "app_hash" not in devs[0] and token not in json.dumps(devs)


def test_the_app_link_pairs_a_fresh_cookie_jar_as_the_same_trainer_device(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    token = app_token(phone)
    first = phone.get("/api/session").json()
    installed = TestClient(app, client=OTHER)                     # the iOS standalone app: its own, empty cookie storage
    r = installed.get(f"/t/app/{token}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/trainer"
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    s = installed.get("/api/session").json()
    assert s["role"] == "trainer" and s["paired"] is True
    assert len(admin(app).get("/api/remote").json()["devices"]) == 1       # the same device record, no new one
    assert installed.get("/trainer").status_code == 200
    assert first["role"] == "trainer"


def test_the_app_stays_paired_after_a_restart_of_the_clock(rig, tmp_path):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    token = app_token(phone)
    from stadionuhr.config import Config
    reloaded = Config(app.state.config.data_dir)                   # the Pi restarts: the config is read from disk again
    dev = reloaded.find_device(token)
    assert dev and dev["role"] == "trainer" and dev["id"] == app.state.config.find_device(token)["id"]


def test_an_installed_app_is_still_only_a_trainer(rig):
    app, op, *_ = rig
    token = app_token(pair_trainer(app, op))
    installed = TestClient(app, client=OTHER)
    installed.get(f"/t/app/{token}", follow_redirects=False)
    assert installed.get("/api/sound/stop").status_code in (403, 405)          # not on the allow-list for its method
    assert installed.get("/api/admin/devices").status_code in (403, 404)
    assert installed.post("/api/trainer/pairing").status_code == 403
    assert installed.post("/api/disco", json={"active": True, "kind": "disco"}).status_code == 403


def test_a_wrong_or_foreign_app_link_is_410_and_sets_nothing(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    c = TestClient(app, client=OTHER)
    for token in ("x" * 43, phone.cookies.get(OP_COOKIE), "a"):       # the device token itself is not an app link
        r = c.get(f"/t/app/{token}", follow_redirects=False)
        assert r.status_code == 410 and OP_COOKIE not in r.cookies and APP_COOKIE not in r.cookies
    assert c.get("/api/session").json()["role"] == "viewer"


def test_an_operator_cookie_token_is_not_an_app_link(rig):
    app, op, *_ = rig
    adm = admin(app)
    token = adm.get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    opphone = TestClient(app, client=OTHER)
    opphone.get(f"/r/{token}", follow_redirects=False)
    dev_token = opphone.cookies.get(OP_COOKIE)
    r = TestClient(app, client=PHONE).get(f"/t/app/{dev_token}", follow_redirects=False)
    assert r.status_code == 410


def test_revoking_the_device_kills_the_app_link_and_the_installed_app(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    token = app_token(phone)
    installed = TestClient(app, client=OTHER)
    installed.get(f"/t/app/{token}", follow_redirects=False)
    assert installed.get("/api/session").json()["role"] == "trainer"
    adm = admin(app)
    dev = adm.get("/api/remote").json()["devices"][0]
    assert adm.post("/api/remote/revoke", json={"id": dev["id"]}).status_code == 200
    assert installed.get("/api/session").json()["role"] == "viewer"            # its cookie is the app token: dead
    assert phone.get("/api/session").json()["role"] == "viewer"
    assert TestClient(app, client=PHONE).get(f"/t/app/{token}", follow_redirects=False).status_code == 410
    assert manifest(installed)["start_url"] == "/trainer"


# ---- the manifest ------------------------------------------------------------------------------------------------
def test_the_manifest_carries_the_app_link_only_for_the_paired_device(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    token = app_token(phone)
    m = manifest(phone)
    assert m["start_url"] == f"/t/app/{token}"
    assert m["display"] == "standalone" and m["name"] == "StadionUhr Trainer" and m["scope"] == "/"
    assert m["start_url"].startswith("/") and not m["start_url"].startswith("//")        # same origin
    for icon in m["icons"]:
        assert phone.get(icon["src"]).status_code == 200 and icon["sizes"] in ("192x192", "512x512")
    assert {i["sizes"] for i in m["icons"]} >= {"192x192", "512x512"}
    assert any(i["purpose"] == "maskable" for i in m["icons"])
    for who in (TestClient(app, client=OTHER), op):                    # a viewer, the panel itself: no token anywhere
        body = who.get("/trainer/manifest.webmanifest").text
        assert token not in body and json.loads(body)["start_url"] == "/trainer"
    forged = TestClient(app, client=OTHER)                              # a trainer cookie with someone else's app cookie
    other = pair_trainer(app, op, client=("192.168.1.70", 1))
    forged.cookies.set(OP_COOKIE, other.cookies.get(OP_COOKIE))
    forged.cookies.set(APP_COOKIE, token)
    assert manifest(forged)["start_url"] == "/trainer"


def test_the_trainer_page_links_the_manifest_and_the_apple_icon(rig):
    app, op, *_ = rig
    html = pair_trainer(app, op).get("/trainer").text
    assert 'rel="manifest" href="/trainer/manifest.webmanifest"' in html
    assert 'rel="apple-touch-icon" href="/panel/pwa/apple-touch-icon.png"' in html


def test_a_phone_paired_before_the_app_link_existed_gets_one_on_the_page(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    cfg = app.state.config
    dev_id = cfg.find_device(phone.cookies.get(OP_COOKIE))["id"]
    for d in cfg._data["devices"]:
        d.pop("app_hash", None)
    old = TestClient(app, client=OTHER)
    old.cookies.set(OP_COOKIE, phone.cookies.get(OP_COOKIE))
    assert APP_COOKIE not in old.cookies
    assert old.get("/trainer").status_code == 200
    token = app_token(old)
    assert manifest(old)["start_url"] == f"/t/app/{token}"
    assert cfg.app_token_valid(dev_id, token)
    old.cookies.clear()
    old.cookies.set(OP_COOKIE, phone.cookies.get(OP_COOKIE))                  # cookie lost: no second token is minted
    old.get("/trainer")
    assert APP_COOKIE not in old.cookies and cfg.app_token_valid(dev_id, token)


# ---- the log ---------------------------------------------------------------------------------------------------------
def test_the_app_link_token_is_masked_in_the_access_log(rig):
    app, op, *_ = rig
    token = app_token(pair_trainer(app, op))
    for path in (f"/t/app/{token}", f"/T/APP/{token}", f"/t/app/{token}?x=1", f"/%74/app/{token}", f"/t//app//{token}",
                 f"/t/app/%2F{token}", f"/t/%61%70%70/{token}"):
        out = redact_override(f'192.168.1.60:4000 - "GET {path} HTTP/1.1" 303')
        assert token not in out and "***" in out, path
    assert "/trainer/manifest.webmanifest" in redact_override("GET /trainer/manifest.webmanifest HTTP/1.1")
    assert "/t/app/***" in redact_override(f"GET /t/app/{token} HTTP/1.1")


# ---- Training starten: idle board only ----------------------------------------------------------------------------
def test_training_starts_from_an_idle_board(rig):
    app, op, engine, *_ = rig
    phone = pair_trainer(app, op)
    r = phone.post("/api/trainer/training", json={})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["disco"]["active"] is True and s["disco"]["kind"] == "training"
    assert engine.disco and engine.disco_kind == "training"


def test_training_start_is_refused_unless_the_board_is_idle(rig, monkeypatch):
    app, op, engine, *_ = rig
    phone = pair_trainer(app, op)
    assert phone.post("/api/trainer/training", json={}).status_code == 200
    r = phone.post("/api/trainer/training", json={})                           # a mode already runs
    assert r.status_code == 409 and r.json()["detail"]["code"] == "trainer_busy" and r.json()["detail"]["message"]
    assert phone.post("/api/disco", json={"active": False}).status_code == 200
    for mode in ("disco", "free"):
        op.post("/api/disco", json={"active": True, "kind": mode})
        r = phone.post("/api/trainer/training", json={})
        assert r.status_code == 409 and r.json()["detail"]["message"], mode
        assert engine.disco_kind == mode
        op.post("/api/disco", json={"active": False})
    assert engine.disco is False
    monkeypatch.setattr(type(engine.god), "active", property(lambda self: True))
    r = phone.post("/api/trainer/training", json={})
    assert r.status_code == 409 and "Gott" in r.json()["detail"]["message"]
    assert engine.disco is False


def test_training_start_is_refused_after_a_game_was_touched(rig):
    app, op, engine, *_ = rig
    phone = pair_trainer(app, op)
    engine.board.goal("home", 1)                                               # the game is no longer untouched
    r = phone.post("/api/trainer/training", json={})
    assert r.status_code == 409 and "Spiel" in r.json()["detail"]["message"] and engine.disco is False


def test_training_start_guards_every_role(rig):
    app, op, engine, *_ = rig
    assert TestClient(app, client=OTHER).post("/api/trainer/training", json={}).status_code == 401      # viewer
    assert op.post("/api/trainer/training", json={}).status_code == 403                                  # the panel (operator)
    assert admin(app).post("/api/trainer/training", json={}).status_code == 403                          # admin
    tok = admin(app).post("/api/admin/tokens", json={"name": "script"}).json()["token"]
    r = TestClient(app, client=OTHER).post("/api/trainer/training", json={}, headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 403                                                                           # an API token
    assert engine.disco is False
    phone = pair_trainer(app, op)
    assert phone.post("/api/trainer/training", json={}).status_code == 200


def test_the_new_routes_are_on_the_trainer_allow_list():
    from stadionuhr.trainer import TRAINER_ALLOW
    assert {"GET /t/app/{token}", "POST /t/app/{token}", "GET /trainer/manifest.webmanifest", "POST /api/trainer/training"} <= TRAINER_ALLOW


# ---- verifier round 1: login CSRF, cookie refresh, same origin, masking with /e/ ------------------------------------
def operator_phone(app, client=("192.168.1.80", 2)) -> TestClient:
    token = admin(app).get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    c = TestClient(app, client=client)
    assert c.get(f"/r/{token}", follow_redirects=False).status_code == 303
    assert c.get("/api/session").json()["role"] == "operator"
    return c


def test_an_app_link_never_replaces_the_cookie_of_another_device_without_a_confirm(rig):
    app, op, *_ = rig
    token = app_token(pair_trainer(app, op))
    for victim in (operator_phone(app), pair_trainer(app, op, client=("192.168.1.71", 3))):
        before = victim.cookies.get(OP_COOKIE)
        role = victim.get("/api/session").json()["role"]
        r = victim.get(f"/t/app/{token}", follow_redirects=False)
        assert r.status_code == 200 and "set-cookie" not in r.headers and "<form" in r.text      # a confirm page, nothing switched
        assert victim.cookies.get(OP_COOKIE) == before and victim.get("/api/session").json()["role"] == role
        r = victim.post(f"/t/app/{token}", headers={"Origin": "http://evil.example"}, follow_redirects=False)
        assert r.status_code == 403 and victim.cookies.get(OP_COOKIE) == before
        r = victim.post(f"/t/app/{token}", follow_redirects=False)                                 # the explicit confirm
        assert r.status_code == 303 and r.headers["location"] == "/trainer"
        assert victim.get("/api/session").json()["role"] == "trainer"


def test_an_app_link_switches_without_a_confirm_when_there_is_no_valid_other_cookie(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    token = app_token(phone)
    same = TestClient(app, client=OTHER)
    same.cookies.set(OP_COOKIE, phone.cookies.get(OP_COOKIE))                     # the same device (its device token)
    assert same.get(f"/t/app/{token}", follow_redirects=False).status_code == 303
    junk = TestClient(app, client=PHONE)
    junk.cookies.set(OP_COOKIE, "not-a-device-token")                              # an invalid cookie
    assert junk.get(f"/t/app/{token}", follow_redirects=False).status_code == 303
    assert junk.get("/api/session").json()["role"] == "trainer"


def test_the_trainer_page_refreshes_both_cookies_of_a_valid_trainer(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    r = phone.get("/trainer")
    sc = r.headers.get_list("set-cookie")
    assert any(c.startswith(OP_COOKIE + "=") and "Max-Age=315360000" in c for c in sc), sc
    assert any(c.startswith(APP_COOKIE + "=") and "Max-Age=315360000" in c for c in sc), sc
    assert phone.cookies.get(OP_COOKIE) and phone.get("/api/session").json()["role"] == "trainer"
    assert not any(c.startswith(OP_COOKIE) for c in op.get("/trainer").headers.get_list("set-cookie"))   # the panel: none
    assert not any(c.startswith(OP_COOKIE) for c in TestClient(app, client=OTHER).get("/trainer").headers.get_list("set-cookie"))


def test_training_start_checks_the_origin(rig):
    app, op, engine, *_ = rig
    phone = pair_trainer(app, op)
    assert phone.post("/api/trainer/training", json={}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert engine.disco is False
    assert phone.post("/api/trainer/training", json={}).status_code == 200


def test_the_manifest_link_sends_the_cookies(rig):
    app, op, *_ = rig
    assert 'rel="manifest" href="/trainer/manifest.webmanifest" crossorigin="use-credentials"' in pair_trainer(app, op).get("/trainer").text


def test_the_eismeister_and_app_link_tokens_are_both_masked():
    tok = "A" * 8 + "bcdEFG-_hi"
    for path in (f"/e/{tok}", f"/E/{tok}", f"/%65/{tok}", f"/e//{tok}", f"/t/app/{tok}", f"/%74/%61%70%70/{tok}"):
        out = redact_override(f'1.2.3.4 - "GET {path} HTTP/1.1" 303')
        assert tok not in out and "***" in out, path
    assert "/t/app/***" in redact_override(f"GET /t/app/{tok} HTTP/1.1") and "/e/***" in redact_override(f"GET /e/{tok} HTTP/1.1")


# ---- verifier round 2: the confirm page must work in a browser, headers, 410 on confirm, find_device roles ----------------
def test_the_confirm_post_needs_a_real_origin_and_the_page_sends_one(rig):
    app, op, *_ = rig
    token = app_token(pair_trainer(app, op))
    victim = operator_phone(app)
    page = victim.get(f"/t/app/{token}", follow_redirects=False)
    assert page.headers["referrer-policy"] == "strict-origin"          # not no-referrer: Chromium would send Origin: null
    assert page.headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert token not in page.headers["referrer-policy"]
    assert victim.post(f"/t/app/{token}", headers={"Origin": "null"}, follow_redirects=False).status_code == 403
    assert victim.get("/api/session").json()["role"] == "operator"
    r = victim.post(f"/t/app/{token}", headers={"Origin": "http://testserver"}, follow_redirects=False)
    assert r.status_code == 303 and victim.get("/api/session").json()["role"] == "trainer"


def test_the_trainer_page_cannot_be_framed(rig):
    app, op, *_ = rig
    r = pair_trainer(app, op).get("/trainer")
    assert r.headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_a_confirm_post_with_a_revoked_or_garbage_token_is_410(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    token = app_token(phone)
    c = TestClient(app, client=OTHER)
    assert c.post("/t/app/" + "x" * 43, follow_redirects=False).status_code == 410
    adm = admin(app)
    adm.post("/api/remote/revoke", json={"id": adm.get("/api/remote").json()["devices"][0]["id"]})
    r = c.post(f"/t/app/{token}", follow_redirects=False)
    assert r.status_code == 410 and OP_COOKIE not in r.cookies


def test_find_device_takes_an_app_token_for_app_capable_devices_only(rig):
    app, op, *_ = rig
    cfg = app.state.config
    token = app_token(pair_trainer(app, op))
    assert cfg.find_device(token)["role"] == "trainer"
    rec, dev_token = cfg.add_override_device("Notfall: phone")
    cfg.update("devices", lambda lst: [{**d, "app_hash": __import__("stadionuhr.config", fromlist=["x"]).hash_token("planted")}
                                        if d["id"] == rec["id"] else d for d in lst], [])
    assert cfg.find_device("planted") is None and cfg.set_app_token(rec["id"]) is None      # no app token for an emergency device (a plain operator device may have one since the Eismeister app, #75)
    assert cfg.find_device(dev_token)["id"] == rec["id"] and not cfg.app_token_valid(rec["id"], "planted")
    assert cfg.set_app_token("nonexistent") is None
