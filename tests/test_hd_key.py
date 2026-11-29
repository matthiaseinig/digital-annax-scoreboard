"""The hockeydata API key as a write-only secret in Admin > System.

Precedence (Admin, then STADIONUHR_HD_KEY, then the built-in key), write-only storage in config.json (``hd_key``, the old
name ``hockeydata_key`` is migrated), PIN session only, no echo of the key in any refusal, backup secret, the "Testen"
button, never logged. The hockeydata transport is a fake: nothing reaches a network."""
import hashlib
import io
import json
import logging
import re
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hd_fakes import STANDINGS, Net, envelope

from stadionuhr import backup as backup_mod
from stadionuhr import hdindex, hdkey
from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.hdindex import HdIndex, Resp
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

SECRET = "ADMINKEY-0123456789-wxyz"          # synthetic, never a real key
ENVKEY = "ENVKEY-abcdefghijkl-9876"
BUILTIN = "BUILTIN-key-000000-5555"
LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)
WEB = Path(__file__).resolve().parents[1] / "stadionuhr" / "web"
DASHES = (chr(0x2014), chr(0x2013))


def api_key_of(url: str) -> str | None:
    m = re.search(r"[?&]apiKey=([^&]*)", url)
    return m.group(1) if m else None


@pytest.fixture(autouse=True)
def no_env_key(monkeypatch):
    monkeypatch.delenv("STADIONUHR_HD_KEY", raising=False)
    monkeypatch.setattr(hdindex, "HOCKEYDATA_API_KEY", "")
    monkeypatch.setattr(hdindex, "KEY_TEST_INTERVAL_S", 0.0)


@pytest.fixture
def rig(tmp_path):
    net = Net({"/Standings?": envelope(STANDINGS)})
    app = create_app(Engine(MockTransport(), Scoreboard(), auto_send=False), tmp_path / "captures",
                     data_dir=tmp_path / "data", hd_http=net)
    clients = []

    def client(host=LOCAL, admin=False):
        c = TestClient(app, client=host)
        c.__enter__()
        clients.append(c)
        if admin:
            assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        return c
    yield client, app, net, tmp_path / "data"
    for c in clients:
        c.__exit__(None, None, None)


def set_key(c, key):
    return c.post("/api/hd/key", json={"key": key})


def league_key(c, net, did=20971):
    """Opens a league (refresh: always one request) and returns the apiKey hockeydata got, None for hockey-online."""
    n = len(net.calls)
    c.post(f"/api/hd/leagues/{did}/refresh")
    hd_calls = [u for u, _ in net.calls[n:] if "api.hockeydata.net" in u]
    return api_key_of(hd_calls[0]) if hd_calls else None


# ---- precedence -------------------------------------------------------------------------------------------------
def test_precedence_admin_then_environment_then_builtin(monkeypatch):
    cfg = Config(None)
    assert hdkey.resolve(cfg) == ("", None)
    monkeypatch.setattr(hdindex, "HOCKEYDATA_API_KEY", BUILTIN)
    assert hdkey.resolve(cfg) == (BUILTIN, "builtin")
    monkeypatch.setenv("STADIONUHR_HD_KEY", ENVKEY)
    assert hdkey.resolve(cfg) == (ENVKEY, "env")
    assert hdkey.set_key(cfg, SECRET) is True
    assert hdkey.resolve(cfg) == (SECRET, "admin")
    assert hdkey.set_key(cfg, None) is True
    assert hdkey.resolve(cfg) == (ENVKEY, "env")


def test_override_replaces_environment_and_builtin_but_not_admin(monkeypatch):
    cfg = Config(None)
    monkeypatch.setenv("STADIONUHR_HD_KEY", ENVKEY)
    assert hdkey.resolve(cfg, override="") == ("", None)
    assert hdkey.resolve(cfg, override="test-key") == ("test-key", "builtin")
    hdkey.set_key(cfg, SECRET)
    assert hdkey.resolve(cfg, override="test-key") == (SECRET, "admin")


def test_the_picker_uses_the_key_by_precedence_live(rig, monkeypatch):
    client, _app, net, _ = rig
    admin = client(admin=True)
    assert league_key(admin, net) is None                           # no key at all: hockey-online
    monkeypatch.setattr(hdindex, "HOCKEYDATA_API_KEY", BUILTIN)
    assert league_key(admin, net) == BUILTIN
    monkeypatch.setenv("STADIONUHR_HD_KEY", ENVKEY)
    assert league_key(admin, net) == ENVKEY
    assert set_key(admin, SECRET).status_code == 200
    assert league_key(admin, net) == SECRET                         # takes effect at once, no restart
    assert set_key(admin, None).status_code == 200
    assert league_key(admin, net) == ENVKEY


def test_a_new_key_is_tried_again_after_hockeydata_rejected_the_old_one(rig, monkeypatch):
    client, _app, net, _ = rig
    admin = client(admin=True)
    monkeypatch.setenv("STADIONUHR_HD_KEY", ENVKEY)
    net.routes = {"/Standings?": Resp(403, None, b""), "/api/hd/v1/": envelope(STANDINGS)}
    assert league_key(admin, net) == ENVKEY                         # rejected: falls back to hockey-online ...
    assert league_key(admin, net) is None                           # ... and stays there for this key
    assert admin.get("/api/hd/key").json()["rejected"] is True
    net.routes = {"/Standings?": envelope(STANDINGS)}
    set_key(admin, SECRET)
    assert admin.get("/api/hd/key").json()["rejected"] is False
    assert league_key(admin, net) == SECRET


# ---- write-only -------------------------------------------------------------------------------------------------
def test_key_is_write_only_and_stored_as_a_secret_section(rig):
    client, _app, _net, data = rig
    admin, op = client(admin=True), client()
    r = set_key(admin, SECRET)
    assert r.status_code == 200 and r.json() == {"source": "admin", "last4": "wxyz", "rejected": False}
    everything = [r.text, admin.get("/api/hd/key").text, admin.get("/api/admin/state").text, admin.get("/api/config").text,
                  op.get("/api/config").text, op.get("/api/state").text, admin.post("/api/hd/key/test").text,
                  admin.get("/api/backup").content.decode("latin-1")]
    for text in everything:
        assert SECRET not in text and SECRET[:-4] not in text
    stored = json.loads((data / "config.json").read_text())
    assert stored["hd_key"] == SECRET and "hockeydata_key" not in stored


def test_status_names_only_the_source_and_at_most_the_last_four(rig, monkeypatch):
    client, *_ = rig
    admin = client(admin=True)
    assert admin.get("/api/hd/key").json() == {"source": None, "last4": None, "rejected": False}
    monkeypatch.setattr(hdindex, "HOCKEYDATA_API_KEY", BUILTIN)
    assert admin.get("/api/hd/key").json() == {"source": "builtin", "last4": "5555", "rejected": False}
    monkeypatch.setenv("STADIONUHR_HD_KEY", ENVKEY)
    assert admin.get("/api/hd/key").json()["source"] == "env"
    set_key(admin, "short-k1")                                      # 8 characters: no hint at all
    assert admin.get("/api/hd/key").json() == {"source": "admin", "last4": None, "rejected": False}


def test_remove_and_same_key_and_legacy_name_migrates(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    cfg = Config(data)
    cfg.set("hockeydata_key", SECRET)                               # an older config.json
    raw = json.loads((data / "config.json").read_text())
    assert raw["hockeydata_key"] == SECRET
    cfg2 = Config(data)                                             # load migrates and writes the new name
    assert hdkey.resolve(cfg2) == (SECRET, "admin")
    raw = json.loads((data / "config.json").read_text())
    assert raw["hd_key"] == SECRET and "hockeydata_key" not in raw
    assert hdkey.set_key(cfg2, SECRET) is False                     # the same key changes nothing
    assert hdkey.set_key(cfg2, "") is True and hdkey.set_key(cfg2, None) is False
    assert "hd_key" not in json.loads((data / "config.json").read_text())


# ---- roles ------------------------------------------------------------------------------------------------------
def test_roles_token_403_operator_401_cross_origin_403(rig):
    client, app, *_ = rig
    viewer, op, admin = client(OTHER), client(), client(admin=True)
    token = admin.post("/api/admin/tokens", json={"name": "skript"}).json()["token"]
    bearer = client(OTHER)
    bearer.headers["Authorization"] = f"Bearer {token}"
    for path in ("/api/hd/key", "/api/hd/key/test"):
        assert viewer.post(path, json={"key": SECRET}).status_code == 401, path
        assert op.post(path, json={"key": SECRET}).status_code == 401, path
        r = bearer.post(path, json={"key": SECRET})
        assert r.status_code == 403 and SECRET not in r.text, path
        r = admin.post(path, json={"key": SECRET}, headers={"Origin": "https://evil.example"})
        assert r.status_code == 403 and SECRET not in r.text, path
    assert viewer.get("/api/hd/key").status_code == 401 and op.get("/api/hd/key").status_code == 401
    assert hdkey.resolve(app.state.config)[1] is None               # nothing was stored by any refused call


# ---- no echo ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("body,ctype", [
    (json.dumps({"key": SECRET + " with space"}), "application/json"),
    (json.dumps({"key": SECRET + "ä"}), "application/json"),
    (json.dumps({"key": "x" * 129 + SECRET}), "application/json"),
    (json.dumps({"key": SECRET, "extra": SECRET}), "application/json"),
    (json.dumps({"key": [SECRET]}), "application/json"),
    (json.dumps({"key": {"v": SECRET}}), "application/json"),
    (json.dumps(SECRET), "application/json"),
    (json.dumps([SECRET]), "application/json"),
    ('{"key": "' + SECRET, "application/json"),                     # broken JSON
    ("key=" + SECRET, "application/x-www-form-urlencoded"),
    (json.dumps({"key": SECRET}), "text/plain"),
    (json.dumps({"key": SECRET + "y" * 2000}), "application/json"),  # larger than the body cap
    (b'{"key": "' + SECRET.encode() + b'\xff"}', "application/json"),  # not UTF-8
])
def test_refusals_never_echo_the_key(rig, body, ctype):
    client, app, *_ = rig
    admin = client(admin=True)
    r = admin.post("/api/hd/key", content=body, headers={"Content-Type": ctype})
    assert r.status_code in (400, 422), r.status_code
    assert SECRET not in r.text and "ADMINKEY" not in r.text
    assert r.json()["detail"]["code"] in ("bad_body", "bad_key")
    assert hdkey.resolve(app.state.config)[1] is None


def test_short_key_is_refused_without_echo(rig):
    client, *_ = rig
    r = set_key(client(admin=True), "abc1234")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_key" and "abc1234" not in r.text


def test_whitespace_only_key_is_refused_not_a_removal(rig):
    client, *_ = rig
    admin = client(admin=True)
    assert set_key(admin, SECRET).status_code == 200
    for blank in (" ", "   ", "\t\n"):
        r = set_key(admin, blank)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_key"
    assert admin.get("/api/hd/key").json()["source"] == "admin"      # still set
    assert set_key(admin, "").status_code == 200 and admin.get("/api/hd/key").json()["source"] != "admin"


def test_migration_keeps_a_valid_legacy_key_when_hd_key_is_missing_or_invalid():
    from stadionuhr.config import migrate_hd_key
    assert migrate_hd_key({"hockeydata_key": SECRET}) == {"hd_key": SECRET}
    assert migrate_hd_key({"hockeydata_key": SECRET, "hd_key": "short"}) == {"hd_key": SECRET}
    assert migrate_hd_key({"hockeydata_key": SECRET, "hd_key": 5}) == {"hd_key": SECRET}
    assert migrate_hd_key({"hockeydata_key": SECRET, "hd_key": "B" * 12}) == {"hd_key": "B" * 12}


def test_key_test_rate_limit_uses_the_monotonic_clock(monkeypatch):
    net = Net({"/Standings?": envelope(STANDINGS)})
    ix = HdIndex(key="test-key-not-real", http=net, clock=lambda: 1e9)      # a frozen wall clock must not matter
    monkeypatch.setattr(hdindex, "KEY_TEST_INTERVAL_S", 10.0)
    now = [1000.0]
    monkeypatch.setattr(hdindex.time, "monotonic", lambda: now[0])
    assert ix.test_key()["ok"] is True
    assert ix.test_key()["code"] == "too_soon"
    now[0] += hdindex.KEY_TEST_INTERVAL_S + 1
    assert ix.test_key()["ok"] is True


# ---- backup -----------------------------------------------------------------------------------------------------
def zip_files(raw: bytes) -> dict:
    z = zipfile.ZipFile(io.BytesIO(raw))
    return {n: z.read(n) for n in z.namelist()}


def test_backup_exports_the_key_only_with_secrets_and_restores_it(rig):
    client, app, _, _data = rig
    admin = client(admin=True)
    set_key(admin, SECRET)
    plain = admin.get("/api/backup").content
    assert SECRET.encode() not in plain
    assert "hd_key" not in json.loads(zip_files(plain)["config.json"])
    full = admin.get("/api/backup", params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}).content
    assert json.loads(zip_files(full)["config.json"])["hd_key"] == SECRET
    set_key(admin, None)
    r = admin.post("/api/restore", content=plain, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200 and hdkey.resolve(app.state.config)[1] is None     # no secrets: nothing comes back
    r = admin.post("/api/restore", content=full, headers={"Content-Type": "application/zip"},
                   params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM})
    assert r.status_code == 200 and r.json()["secrets"] == "imported", r.text
    assert hdkey.resolve(app.state.config) == (SECRET, "admin")
    assert SECRET not in r.text


def test_restore_of_a_bundle_with_the_legacy_name_lands_as_hd_key(rig):
    client, _app, _, data = rig
    admin = client(admin=True)
    full = admin.get("/api/backup", params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}).content
    files = zip_files(full)
    cfg = json.loads(files["config.json"])
    cfg["hockeydata_key"] = SECRET
    files["config.json"] = json.dumps(cfg).encode()
    man = json.loads(files["manifest.json"])
    man["files"]["config.json"] = {"size": len(files["config.json"]), "sha256": hashlib.sha256(files["config.json"]).hexdigest()}
    files["manifest.json"] = json.dumps(man).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    r = admin.post("/api/restore", content=buf.getvalue(), headers={"Content-Type": "application/zip"},
                   params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM})
    assert r.status_code == 200, r.text
    stored = json.loads((data / "config.json").read_text())
    assert stored["hd_key"] == SECRET and "hockeydata_key" not in stored


def test_restore_refuses_a_malformed_key_without_echo(rig):
    _client, app, *_ = rig
    with pytest.raises(backup_mod.BundleError) as e:
        backup_mod.validate_config({"pin": json.loads(json.dumps(app.state.config.get("pin"))), "hd_key": SECRET + " x"})
    assert SECRET not in e.value.message and "hd_key" in e.value.message


# ---- "Testen" ---------------------------------------------------------------------------------------------------
def test_test_button_reports_ok_rejected_and_errors_without_the_key(rig, monkeypatch):
    client, app, net, _ = rig
    admin = client(admin=True)
    r = admin.post("/api/hd/key/test")
    assert r.status_code == 200 and r.json() == {"ok": False, "code": "no_key", "source": None}
    assert not net.calls                                            # no key: no request
    set_key(admin, SECRET)
    r = admin.post("/api/hd/key/test")
    assert r.json() == {"ok": True, "code": "ok", "source": "admin"} and SECRET not in r.text
    assert len(net.calls) == 1 and "/Standings?" in net.calls[0][0] and api_key_of(net.calls[0][0]) == SECRET
    net.routes = {"/Standings?": envelope(None, status=3, msg="invalid api key")}
    r = admin.post("/api/hd/key/test")
    assert r.json() == {"ok": False, "code": "rejected", "source": "admin"} and SECRET not in r.text
    assert admin.get("/api/hd/key").json()["rejected"] is True
    net.routes = {"/Standings?": Resp(401, None, b"")}
    assert admin.post("/api/hd/key/test").json()["code"] == "rejected"

    def boom():
        raise hdindex.HdError(502, f"Verbindung fehlgeschlagen: {SECRET}")   # a transport text is never passed on
    net.routes = {"/Standings?": boom}
    r = admin.post("/api/hd/key/test")
    assert r.json() == {"ok": False, "code": "unreachable", "source": "admin"} and SECRET not in r.text
    net.routes = {"/Standings?": envelope(STANDINGS)}
    app.state.hd.blocked_until = 0.0                                 # the 502 above is not a back-off; a 429 is:
    net.routes = {"/Standings?": Resp(429, 30.0, b"")}
    assert admin.post("/api/hd/key/test").json()["code"] == "busy"
    net.routes = {"/Standings?": envelope(STANDINGS)}
    assert admin.post("/api/hd/key/test").json()["code"] == "busy"   # inside Retry-After: nothing is sent
    app.state.hd.blocked_until = 0.0
    r = admin.post("/api/hd/key/test")
    assert r.json()["ok"] is True and admin.get("/api/hd/key").json()["rejected"] is False


def test_test_button_is_rate_limited(rig, monkeypatch):
    client, _app, net, _ = rig
    admin = client(admin=True)
    set_key(admin, SECRET)
    monkeypatch.setattr(hdindex, "KEY_TEST_INTERVAL_S", 3600.0)
    assert admin.post("/api/hd/key/test").json()["ok"] is True
    r = admin.post("/api/hd/key/test")
    assert r.json() == {"ok": False, "code": "too_soon", "source": "admin"} and len(net.calls) == 1


def test_index_test_key_uses_one_cheap_request():
    net = Net({"/Standings?": envelope(STANDINGS)})
    ix = HdIndex(key="test-key-not-real", http=net)
    assert ix.test_key() == {"ok": True, "code": "ok"}
    assert len(net.calls) == 1 and "/Standings?" in net.calls[0][0]


# ---- never logged -----------------------------------------------------------------------------------------------
def test_key_never_reaches_the_log(rig, caplog):
    client, _app, net, _ = rig
    caplog.set_level(logging.DEBUG)
    admin = client(admin=True)
    set_key(admin, SECRET)
    admin.post("/api/hd/key/test")
    net.routes = {"/Standings?": Resp(403, None, b""), "/api/hd/v1/": envelope(STANDINGS)}
    admin.post("/api/hd/leagues/20971/refresh")
    admin.post("/api/hd/key", json={"key": SECRET + " bad"})
    set_key(admin, None)
    assert SECRET not in caplog.text and "ADMINKEY" not in caplog.text


# ---- panel ------------------------------------------------------------------------------------------------------
def test_panel_card_texts_exist_in_both_languages_without_dashes():
    de = json.loads((WEB / "i18n" / "de.json").read_text("utf-8"))
    en = json.loads((WEB / "i18n" / "en.json").read_text("utf-8"))
    assert set(de) == set(en)
    src = (WEB / "panel" / "admin-hdkey.js").read_text("utf-8")
    keys = set(re.findall(r"\bt\('([a-zA-Z0-9_.]+)'", src)) | set(re.findall(r"'(hdkey\.[a-zA-Z0-9_.]+)'", src))
    assert keys and not sorted(k for k in keys if not k.endswith(".") and k not in de)
    for code in ("ok", "rejected", "no_key", "unreachable", "busy", "too_soon"):
        assert f"hdkey.test.{code}" in de
    for k in [k for k in de if k.startswith("hdkey.")] + ["cred.hdkey", "cred.hdkeySub"]:
        assert not any(d in de[k] or d in en[k] for d in DASHES), k
    assert not any(d in src for d in DASHES)
    admin_js = (WEB / "panel" / "admin.js").read_text("utf-8")
    assert "hdKeyCard" in admin_js and "admin-hdkey.js" in admin_js
    for k in ("hdkey.statusFailed", "hdkey.err.session"):
        assert k in de and k in en
    assert "hdkey.err.session" in src
    assert "cred.hdkey" in (WEB / "panel" / "admin-network.js").read_text("utf-8")
