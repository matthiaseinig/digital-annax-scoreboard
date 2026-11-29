"""The Eismeister home-screen app (issue #75): the per-device app link /e/app/<token>, the manifest, roles, revoke, log
masking and the confirm page for a browser that is already paired as another device. Starting modes needs nothing new: the
Eismeister device is an operator (see the last test)."""
import json
import re

from fastapi.testclient import TestClient
from test_eismeister_link import FIREFOX, LOCAL, OTHER, PC, create, open_link, rig  # noqa: F401  (rig is a fixture)

from stadionuhr.auth import OP_COOKIE, redact_override
from stadionuhr.trainer import APP_COOKIE

PAIR_PC = ("192.168.1.90", 4000)


def ready(app, token, client=PC):
    """An Eismeister device that opened the link and asked for its app (what the Eismeister page does on mount)."""
    c, r = open_link(app, token, client)
    assert r.status_code == 303
    a = c.post("/api/eismeister/app")
    assert a.status_code == 200 and a.json() == {"app": True}
    assert a.headers["cache-control"] == "no-store"
    return c, c.cookies.get(APP_COOKIE)


def manifest(client) -> dict:
    r = client.get("/eismeister/manifest.webmanifest")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/manifest+json")
    assert r.headers["cache-control"] == "no-store"
    return r.json()


def test_the_device_makes_its_app_link_once_stored_only_as_a_hash(rig):
    app, admin, _ = rig
    _, token = create(admin)
    c, app_token = ready(app, token)
    assert app_token and len(app_token) >= 43 and app_token != c.cookies.get(OP_COOKIE)
    raw = (app.state.config.data_dir / "config.json").read_text()
    assert app_token not in raw and c.cookies.get(OP_COOKIE) not in raw
    assert re.fullmatch(r"[0-9a-f]{64}", json.loads(raw)["devices"][0]["app_hash"])
    again = c.post("/api/eismeister/app")                                    # the same token, a fresh cookie, nothing new
    assert again.json() == {"app": True} and app_token not in again.text and c.cookies.get(APP_COOKIE) == app_token
    devs = admin.get("/api/eismeister/link").json()["devices"]
    assert devs[0]["app_link"] is True and "app_hash" not in devs[0] and app_token not in json.dumps(devs)
    assert app_token not in admin.get("/api/remote").text


def test_who_may_make_an_app_link(rig):
    app, admin, _ = rig
    _, token = create(admin)
    assert TestClient(app, client=OTHER).post("/api/eismeister/app").status_code == 401           # unpaired
    assert TestClient(app, client=OTHER).post("/api/eismeister/app", headers={"Origin": "http://evil.example"}).status_code in (401, 403)
    c, _ = open_link(app, token)
    assert c.post("/api/eismeister/app", headers={"Origin": "http://evil.example"}).status_code == 403
    assert c.cookies.get(APP_COOKIE) is None
    assert admin.post("/api/eismeister/app").json() == {"app": False}                               # the board's own panel: no device
    # an emergency (override) device never owns one
    ov, _ = app.state.config.add_override_device("Notfall: x")
    assert app.state.config.set_app_token(ov["id"]) is None


def test_a_trainer_phone_cannot_make_or_use_an_eismeister_app(rig):
    app, admin, _ = rig
    rec, tok = app.state.config.add_trainer_device("Trainer: x")
    c = TestClient(app, client=OTHER)
    c.cookies.set(OP_COOKIE, tok)
    assert c.post("/api/eismeister/app").status_code == 403
    _, link = create(admin)
    _, eis_app = ready(app, link)
    r = c.get(f"/t/app/{eis_app}", follow_redirects=False)                          # an Eismeister token is no trainer link
    assert r.status_code == 410


def test_a_plain_paired_operator_device_can_have_the_app_too(rig):
    app, admin, _ = rig
    token = admin.get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    c = TestClient(app, client=OTHER, headers=FIREFOX)
    assert c.get(f"/r/{token}", follow_redirects=False).status_code == 303
    assert c.post("/api/eismeister/app").json() == {"app": True}
    start = manifest(c)["start_url"]
    assert start == f"/e/app/{c.cookies.get(APP_COOKIE)}"
    installed = TestClient(app, client=PAIR_PC)
    r = installed.get(start, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/panel"            # a plain operator lands on the panel
    assert installed.get("/api/session").json()["role"] == "operator"


def test_a_plain_operator_tablet_that_never_opened_the_eismeister_page_gets_the_app(rig):
    app, admin, _ = rig
    token = admin.get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    tablet = TestClient(app, client=OTHER, headers=FIREFOX)
    tablet.get(f"/r/{token}", follow_redirects=False)
    assert tablet.get("/panel").status_code == 200
    assert tablet.post("/api/eismeister/app").json() == {"app": True}      # what app.js asks once per session, on any page
    m = manifest(tablet)
    assert m["name"] == "StadionUhr" and m["id"] == "/panel" and m["start_url"].startswith("/e/app/")
    r = TestClient(app, client=PAIR_PC).get(m["start_url"], follow_redirects=False)
    assert r.headers["location"] == "/panel"


def test_the_app_link_pairs_a_fresh_cookie_jar_as_the_same_device_never_admin(rig):
    app, admin, _ = rig
    _, token = create(admin)
    c, app_token = ready(app, token)
    installed = TestClient(app, client=PAIR_PC)                       # the iOS standalone app: its own, empty cookie storage
    r = installed.get(f"/e/app/{app_token}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/panel#eismeister"
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    assert installed.get("/api/session").json()["role"] == "operator"
    assert len(admin.get("/api/eismeister/link").json()["devices"]) == 1           # the same device record
    assert installed.post("/api/eismeister/link").status_code == 401                # not admin
    assert installed.post("/api/eismeister/app").json() == {"app": True}
    assert c.get("/api/session").json()["role"] == "operator"


def test_wrong_or_foreign_links_are_410_and_set_nothing(rig):
    app, admin, _ = rig
    _, token = create(admin)
    c, app_token = ready(app, token)
    fresh = TestClient(app, client=OTHER)
    for bad in ("x" * 43, c.cookies.get(OP_COOKIE), token, "a"):       # the device token and the /e/ token are no app link
        r = fresh.get(f"/e/app/{bad}", follow_redirects=False)
        assert r.status_code == 410 and OP_COOKIE not in r.cookies and APP_COOKIE not in r.cookies
    assert fresh.post(f"/e/app/{'x' * 43}").status_code == 410
    assert fresh.get("/api/session").json()["role"] == "viewer"


def test_a_browser_paired_as_another_device_gets_a_confirm_page_first(rig):
    app, admin, _ = rig
    _, token = create(admin)
    _, app_token = ready(app, token)
    other, _ = open_link(app, token, client=("192.168.1.91", 1))       # a second Eismeister device
    before = other.cookies.get(OP_COOKIE)
    r = other.get(f"/e/app/{app_token}", follow_redirects=False)
    assert r.status_code == 200 and "<form" in r.text and f'action="/e/app/{app_token}"' in r.text
    assert r.headers["referrer-policy"] == "strict-origin" and r.headers["cache-control"] == "no-store"
    assert r.headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert OP_COOKIE not in r.cookies and other.cookies.get(OP_COOKIE) == before            # nothing switched by a GET
    assert other.post(f"/e/app/{app_token}", headers={"Origin": "http://evil.example"}).status_code == 403
    assert other.cookies.get(OP_COOKIE) == before
    ok = other.post(f"/e/app/{app_token}", follow_redirects=False)
    assert ok.status_code == 303 and ok.headers["location"] == "/panel#eismeister"
    assert other.cookies.get(OP_COOKIE) == app_token
    same, _ = ready(app, token, client=("192.168.1.92", 1))              # the device that owns the link: no confirm page
    assert same.get(f"/e/app/{app_token}", follow_redirects=False).status_code in (303, 200)


def test_revoking_the_device_kills_the_app_link_and_the_installed_app(rig):
    app, admin, _ = rig
    _, token = create(admin)
    c, app_token = ready(app, token)
    installed = TestClient(app, client=PAIR_PC)
    installed.get(f"/e/app/{app_token}", follow_redirects=False)
    dev = admin.get("/api/eismeister/link").json()["devices"][0]
    assert admin.post("/api/remote/revoke", json={"id": dev["id"]}).status_code == 200
    assert installed.get("/api/session").json()["role"] == "viewer"
    assert c.get("/api/session").json()["role"] == "viewer"
    assert TestClient(app, client=OTHER).get(f"/e/app/{app_token}", follow_redirects=False).status_code == 410
    assert manifest(installed)["start_url"] == "/panel"


def test_revoking_or_replacing_the_link_kills_the_app_links(rig):
    app, admin, _ = rig
    _, token = create(admin)
    c, app_token = ready(app, token)
    installed = TestClient(app, client=PAIR_PC)
    installed.get(f"/e/app/{app_token}", follow_redirects=False)
    assert admin.post("/api/eismeister/link/revoke").status_code == 200
    for who in (c, installed):
        assert who.get("/api/session").json()["role"] == "viewer"
    assert TestClient(app, client=OTHER).get(f"/e/app/{app_token}", follow_redirects=False).status_code == 410
    _, token2 = create(admin)
    d, app2 = ready(app, token2)
    admin.post("/api/eismeister/link")                                  # replaced again: the second app link is dead too
    assert d.get("/api/session").json()["role"] == "viewer"
    assert TestClient(app, client=OTHER).get(f"/e/app/{app2}", follow_redirects=False).status_code == 410


def test_the_app_token_is_masked_in_logs_and_never_in_a_body(rig):
    app, admin, _ = rig
    _, token = create(admin)
    c, app_token = ready(app, token)
    for line in (f"GET /e/app/{app_token} HTTP/1.1", f"GET /E/APP/{app_token}", f"GET /e//app//{app_token}",
                 f"GET /e/%61%70%70/{app_token}", f"GET /e/app/%2F{app_token}"):
        assert app_token not in redact_override(line), line
    assert redact_override(f"GET /e/app/{app_token} HTTP/1.1") == "GET /e/app/*** HTTP/1.1"
    for r in (c.get("/api/session"), c.get("/api/state"), c.get("/panel"), c.get("/api/remote")):
        assert app_token not in r.text


def test_the_manifest_carries_the_app_link_only_for_the_paired_device(rig):
    app, admin, _ = rig
    _, token = create(admin)
    c, app_token = ready(app, token)
    m = manifest(c)
    assert m["start_url"] == f"/e/app/{app_token}"
    assert m["display"] == "standalone" and m["name"] == "StadionUhr" and m["short_name"] == "StadionUhr" and m["scope"] == "/" and m["id"] == "/panel"
    assert m["start_url"].startswith("/") and not m["start_url"].startswith("//")
    for icon in m["icons"]:
        assert c.get(icon["src"]).status_code == 200
    for who in (TestClient(app, client=OTHER), admin):                  # a viewer, the panel itself: no token anywhere
        body = who.get("/eismeister/manifest.webmanifest").text
        assert app_token not in body and json.loads(body)["start_url"] == "/panel"
    forged = TestClient(app, client=OTHER)                              # someone's device cookie with another device's app cookie
    other, _ = open_link(app, token, client=("192.168.1.93", 1))
    forged.cookies.set(OP_COOKIE, other.cookies.get(OP_COOKIE))
    forged.cookies.set(APP_COOKIE, app_token)
    assert manifest(forged)["start_url"] == "/panel"
    junk = TestClient(app, client=OTHER)
    junk.cookies.set(APP_COOKIE, app_token)                              # an app cookie without a device cookie
    assert manifest(junk)["start_url"] == "/panel"


def test_the_panel_links_the_manifest_with_credentials(rig):
    app, admin, _ = rig
    html = admin.get("/panel").text
    assert '<link rel="manifest" href="/eismeister/manifest.webmanifest" crossorigin="use-credentials">' in html
    assert 'rel="apple-touch-icon"' in html


def test_an_eismeister_device_starts_modes_like_any_operator(rig):
    app, admin, _ = rig
    _, token = create(admin)
    c, app_token = ready(app, token)
    installed = TestClient(app, client=PAIR_PC)
    installed.get(f"/e/app/{app_token}", follow_redirects=False)
    for kind in ("free", "figure", "training", "disco"):
        r = installed.post("/api/disco", json={"active": True, "kind": kind})
        assert r.status_code == 200 and r.json()["disco"]["kind"] == kind
    assert installed.post("/api/disco", json={"active": False}).status_code == 200
