"""Backup and restore of the configuration (GET /api/backup, POST /api/restore; docs/API.md)."""
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from sound_fakes import board, make_service, tile

from stadionuhr import backup as backup_mod
from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

REMOTE = ("192.168.1.50", 1234)
LOCAL = ("127.0.0.1", 5555)
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture
def rig(tmp_path):
    svc = make_service(tmp_path / "snd")
    svc.put_board(board([tile("song", svc.ids["a"]), tile("fx", svc.ids["b"], kind="effect", music_bed="none")],
                        [("pl", ["song"], "cycle")], {"goal_home": {"playlist_id": "pl", "auto": True}}))
    data = tmp_path / "data"
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "captures", data_dir=data, sound=svc)
    admin = TestClient(app, client=LOCAL)
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    tok = admin.post("/api/admin/tokens", json={"name": "backup"}).json()["token"]
    c = TestClient(app, client=REMOTE, headers={"Authorization": f"Bearer {tok}"})
    # some configuration: a custom preset, a light setting, a team, the club logo
    c.post("/api/presets/custom", json={"label": "Hobby", "periods": 2, "period_minutes": 15}).raise_for_status()
    c.put("/api/light/config", json={"ot_side": "switch", "times": {"celebration_s": 12.0}}).raise_for_status()
    c.post("/api/team/home", json={"name": "Celtics", "short": "ESV"}).raise_for_status()
    c.post("/api/logo", files={"file": ("logo.png", PNG, "image/png")}).raise_for_status()
    return c, app, engine, svc, data, tok


def unzip(raw: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return {n: z.read(n) for n in z.namelist()}


def make_zip(files: dict, checksums: bool = True) -> bytes:
    """A ZIP of ``files``; with ``checksums`` the manifest lists every member with its real size and hash, so only the
    check under test can refuse the bundle."""
    import hashlib
    if checksums and "manifest.json" in files:
        man = json.loads(files["manifest.json"])
        if isinstance(man, dict) and isinstance(man.get("files"), dict):
            man["files"] = {n: {"size": len(b), "sha256": hashlib.sha256(b).hexdigest()}
                            for n, b in files.items() if n != "manifest.json"}
            files = dict(files, **{"manifest.json": json.dumps(man).encode()})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return buf.getvalue()


def restore(c, raw, **params):
    return c.post("/api/restore", content=raw, params=params, headers={"Content-Type": "application/zip"})


def test_backup_is_admin_only(rig):
    _, app, *_ = rig
    assert TestClient(app, client=REMOTE).get("/api/backup").status_code == 401
    assert TestClient(app, client=LOCAL).get("/api/backup").status_code == 401        # operator
    assert TestClient(app, client=LOCAL).post("/api/restore", content=b"x").status_code == 401


def test_backup_content_and_secrets_are_excluded(rig):
    c, app, _, _, data, tok = rig
    _, device_token = app.state.config.add_device("Handy")
    r = c.get("/api/backup")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "attachment" in r.headers["content-disposition"]
    files = unzip(r.content)
    manifest = json.loads(files["manifest.json"])
    assert manifest["format"] == "stadionuhr-backup" and manifest["version"] == 1
    assert manifest["secrets"] is False and manifest["media"] is False
    assert {"config.json", "soundboard.json", "sound-settings.json", "lights-settings.json", "teams.json",
            "logo.png"} <= set(files)
    cfg = json.loads(files["config.json"])
    assert "CUSTOM_HOBBY" in cfg["custom_presets"]
    for secret in ("pin", "api_tokens", "devices"):
        assert secret not in cfg, secret
    stored = json.loads((data / "config.json").read_text())
    blob = b"".join(files.values())
    assert stored["pin"]["hash"].encode() not in blob and stored["api_tokens"][0]["hash"].encode() not in blob
    assert tok.encode() not in blob and stored["devices"][0]["token_hash"].encode() not in blob
    assert device_token.encode() not in blob and stored["pin"]["salt"].encode() not in blob
    assert json.loads(files["lights-settings.json"])["ot_side"] == "switch"
    assert any(t["name"] == "Celtics" for t in json.loads(files["teams.json"])["teams"])
    assert {t["id"] for t in json.loads(files["soundboard.json"])["tiles"]} >= {"song", "fx"}
    assert not any(n.startswith("sounds/") for n in files)


def admin_session(app):
    """The PIN-unlocked admin area (cookie session), the only way to export or import secrets."""
    admin = TestClient(app, client=LOCAL)
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    return admin


def test_secrets_only_with_explicit_confirmation(rig):
    c, app, *_ = rig
    admin = admin_session(app)
    assert admin.get("/api/backup", params={"secrets": 1}).status_code == 400
    r = admin.get("/api/backup", params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM})
    files = unzip(r.content)
    assert json.loads(files["manifest.json"])["secrets"] is True
    assert "pin" in json.loads(files["config.json"])


def test_backup_with_media_streams_the_audio(rig):
    c, *_ , svc, _, _ = rig
    files = unzip(c.get("/api/backup", params={"media": 1}).content)
    assert json.loads(files["manifest.json"])["media"] is True
    index = json.loads(files["sounds/index.json"])
    assert set(index["sounds"]) == set(svc.ids.values())
    for sid, s in index["sounds"].items():
        assert files[f"sounds/{sid}.{s['ext']}"][:4] == b"RIFF"


def test_round_trip(rig):
    c, app, engine, svc, data, _ = rig
    first = unzip(c.get("/api/backup").content)
    # change everything
    c.delete("/api/presets/custom/CUSTOM_HOBBY").raise_for_status()
    c.put("/api/light/config", json={"ot_side": "last"}).raise_for_status()
    c.put("/api/sound/playlists/pl", json={"name": "Neu"}).raise_for_status()
    c.post("/api/config", json={"screensaver_minutes": 3}).raise_for_status()
    c.delete("/api/logo").raise_for_status()
    r = restore(c, make_zip(first))
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["auto_backup"].startswith("config-") and (data / "backups" / rep["auto_backup"]).is_file()
    assert rep["changed"]["config"] and rep["changed"]["lights"] and rep["changed"]["soundboard"]
    assert "custom_presets" in rep["config_keys"]
    second = unzip(c.get("/api/backup").content)
    def strip(f):          # the manifest's time and the board's write time are not content
        out = {k: v for k, v in f.items() if k != "manifest.json"}
        out["soundboard.json"] = {k: v for k, v in json.loads(out["soundboard.json"]).items() if k != "updated_at"}
        return out
    assert strip(second) == strip(first)
    assert c.get("/api/presets/custom/CUSTOM_HOBBY").status_code == 200
    # the auto backup holds the state before the restore
    pre = unzip((data / "backups" / rep["auto_backup"]).read_bytes())
    assert "CUSTOM_HOBBY" not in json.loads(pre["config.json"]).get("custom_presets", {})
    # secrets were kept: the PIN and the token still work
    assert c.get("/api/session").json()["role"] == "admin"


def test_restore_keeps_current_secrets_and_imports_them_only_when_confirmed(rig):
    c, app, _, _, data, tok = rig
    admin = admin_session(app)
    with_secrets = admin.get("/api/backup", params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}).content
    admin.post("/api/admin/pin", json={"current": "0000", "new": "4711"}).raise_for_status()
    r = restore(admin, with_secrets)                               # secrets in the bundle, not confirmed: kept
    assert r.status_code == 200 and r.json()["secrets"] == "kept"
    assert app.state.config.verify_pin("4711")
    assert restore(admin, with_secrets, secrets=1).status_code == 400  # no confirmation
    r = restore(admin, with_secrets, secrets=1, confirm=backup_mod.SECRETS_CONFIRM)
    assert r.status_code == 200 and r.json()["secrets"] == "imported"
    assert app.state.config.verify_pin("0000")


# ---- a token never exports or imports secrets ----------------------------------------------------
def crafted_secrets_bundle(c, app):
    """A token backup (no secrets) turned into one that claims secrets: an API token the attacker knows, a PIN of
    their choice and a paired device of their own."""
    import hashlib
    import secrets as pysecrets

    from stadionuhr import config as config_mod
    from stadionuhr import tokens as tokens_mod
    files = unzip(c.get("/api/backup").content)
    evil_token = "su_" + "C" * 43
    salt = bytes(16)
    pin_salt = pysecrets.token_bytes(16)
    evil_device = "evil-device-token"
    cfg = json.loads(files["config.json"])
    cfg["api_tokens"] = [{"id": "e0e0e0e0", "name": "evil", "salt": salt.hex(),
                          "hash": tokens_mod.TokenStore.hash_for(evil_token, salt), "created_at": 1, "last_used_at": None}]
    cfg["pin"] = {"salt": pin_salt.hex(), "iterations": config_mod.PIN_ITERATIONS,
                  "hash": hashlib.pbkdf2_hmac("sha256", b"9999", pin_salt, config_mod.PIN_ITERATIONS).hex()}
    cfg["devices"] = [{"id": "d0d0d0d0", "name": "evil", "token_hash": config_mod.hash_token(evil_device),
                       "paired_at": 1, "last_seen": 1}]
    files["config.json"] = json.dumps(cfg).encode()
    man = json.loads(files["manifest.json"])
    man["secrets"] = True
    files["manifest.json"] = json.dumps(man).encode()
    return make_zip(files), evil_token, evil_device


def assert_secrets_untouched(app, evil_token, evil_device):
    viewer = TestClient(app, client=REMOTE)
    assert viewer.get("/api/config", headers={"Authorization": f"Bearer {evil_token}"}).status_code == 401
    app.state.auth._bearer_failures.clear()
    cfg = app.state.config
    assert cfg.verify_pin("0000") and not cfg.verify_pin("9999")
    assert cfg.find_device(evil_device) is None


def test_the_venue_setting_is_part_of_the_backup_and_round_trips(rig):
    c, app, *_ = rig
    admin = TestClient(app, client=LOCAL)             # a setting of the PIN-unlocked admin area, never of a token
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    admin.post("/api/ho/venue", json={"venue": "Eisarena Süd", "leagues": [{"id": 5, "label": "Bayernliga"}]}).raise_for_status()
    first = unzip(c.get("/api/backup").content)
    assert json.loads(first["config.json"])["ho_venue"]["venue"] == "Eisarena Süd"
    admin.post("/api/ho/venue", json={"venue": "", "leagues": []}).raise_for_status()
    assert c.get("/api/ho/venue").json()["default"] is True
    r = restore(c, make_zip(first))
    assert r.status_code == 200, r.text
    assert c.get("/api/ho/venue").json() == {"venue": "Eisarena Süd", "leagues": [{"id": 5, "label": "Bayernliga"}],
                                             "default": False}


def test_token_restore_never_imports_secrets(rig):
    c, app, _, _, data, _ = rig
    raw, evil_token, evil_device = crafted_secrets_bundle(c, app)
    for params in ({"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}, {"secrets": "true", "confirm": "x"},
                   {"secrets": 1}):
        r = restore(c, raw, **params)
        assert r.status_code == 403, (params, r.text)                 # secrets asked for with a token: refused
        assert_secrets_untouched(app, evil_token, evil_device)
    assert not (data / "backups").exists()                              # refused before anything ran
    r = restore(c, raw)                                                 # the manifest claims secrets: still kept
    assert r.status_code == 200, r.text
    assert r.json()["secrets"] == "kept"
    assert_secrets_untouched(app, evil_token, evil_device)
    assert c.get("/api/session").json()["role"] == "admin"             # the real token still works


def test_token_cannot_export_secrets_or_the_pin_hash(rig):
    c, app, _, _, data, _ = rig
    stored = json.loads((data / "config.json").read_text())
    for params in ({"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}, {"secrets": "true", "confirm": "x"},
                   {"secrets": 1}, {"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM, "media": 1}):
        r = c.get("/api/backup", params=params)
        assert r.status_code == 403, (params, r.status_code)
        assert stored["pin"]["hash"] not in r.text
    blob = b"".join(unzip(c.get("/api/backup", params={"media": 1}).content).values())
    assert stored["pin"]["hash"].encode() not in blob and stored["pin"]["salt"].encode() not in blob
    assert stored["api_tokens"][0]["hash"].encode() not in blob
    # the PIN-unlocked admin area may
    files = unzip(admin_session(app).get("/api/backup", params={"secrets": 1,
                                                                "confirm": backup_mod.SECRETS_CONFIRM}).content)
    assert json.loads(files["config.json"])["pin"]["hash"] == stored["pin"]["hash"]


# ---- config.json is validated like the routes validate it ---------------------------------------------------------
BAD_CONFIGS = [
    ("unknown key", lambda cfg: cfg.update(surprise=1)),
    ("custom preset out of range", lambda cfg: cfg["custom_presets"]["CUSTOM_HOBBY"].update(periods=99)),
    ("custom preset extra field", lambda cfg: cfg["custom_presets"]["CUSTOM_HOBBY"].update(evil=True)),
    ("custom preset key mismatch", lambda cfg: cfg["custom_presets"]["CUSTOM_HOBBY"].update(key="CUSTOM_OTHER")),
    ("custom preset bad key", lambda cfg: cfg["custom_presets"].update(
        {"DEB_SENIOR": {**cfg["custom_presets"]["CUSTOM_HOBBY"], "key": "DEB_SENIOR"}})),
    ("custom preset horns string bool", lambda cfg: cfg["custom_presets"]["CUSTOM_HOBBY"].update(horns={"period_end": "false"})),
    ("custom preset horns extra", lambda cfg: cfg["custom_presets"]["CUSTOM_HOBBY"].update(horns={"shift_enabled": True})),
    ("custom preset shift_horn string bool", lambda cfg: cfg["custom_presets"]["CUSTOM_HOBBY"].update(shift_horn="false")),
    ("custom preset count_down string bool", lambda cfg: cfg["custom_presets"]["CUSTOM_HOBBY"].update(count_down="false")),
    ("idle clock not a bool", lambda cfg: cfg.update(idle_clock="yes")),
    ("tx_on_start not a bool", lambda cfg: cfg.update(tx_on_start="true")),
    ("default preset unknown", lambda cfg: cfg.update(default_preset="NOPE")),
    ("public url scheme", lambda cfg: cfg.update(public_url="javascript:alert(1)")),
    ("language", lambda cfg: cfg.update(language="fr")),
    ("screensaver range", lambda cfg: cfg.update(screensaver_minutes=999)),
    ("display off range", lambda cfg: cfg.update(display_off_minutes=241)),
    ("display off negative", lambda cfg: cfg.update(display_off_minutes=-1)),
    ("display off not an int", lambda cfg: cfg.update(display_off_minutes="30")),
    ("display off a bool", lambda cfg: cfg.update(display_off_minutes=True)),
    ("display off a float", lambda cfg: cfg.update(display_off_minutes=1.5)),
    ("rotation 45", lambda cfg: cfg.update(display_rotation=45)),
    ("rotation 360", lambda cfg: cfg.update(display_rotation=360)),
    ("rotation 90 as a string", lambda cfg: cfg.update(display_rotation="90")),
    ("rotation a string", lambda cfg: cfg.update(display_rotation="180")),
    ("rotation a bool", lambda cfg: cfg.update(display_rotation=True)),
    ("team extra field", lambda cfg: cfg.update(teams={"home": {"name": "x", "evil": 1}})),
    ("team side", lambda cfg: cfg.update(teams={"away": {"name": "x"}})),
    ("venue extra field", lambda cfg: cfg.update(ho_venue={"venue": "A", "leagues": [], "evil": 1})),
    ("venue league id", lambda cfg: cfg.update(ho_venue={"venue": "A", "leagues": [{"id": 0, "label": "x"}]})),
    ("venue too many leagues", lambda cfg: cfg.update(
        ho_venue={"venue": "A", "leagues": [{"id": i, "label": "x"} for i in range(1, 9)]})),
]


@pytest.mark.parametrize("what,change", BAD_CONFIGS, ids=[b[0] for b in BAD_CONFIGS])
def test_restore_refuses_invalid_config_before_anything_changes(rig, what, change):
    c, _, _, _, data, _ = rig
    files = unzip(c.get("/api/backup").content)
    cfg = json.loads(files["config.json"])
    change(cfg)
    files["config.json"] = json.dumps(cfg).encode()
    before = (data / "config.json").read_bytes()
    r = restore(c, make_zip(files))
    assert r.status_code == 422, (what, r.text)
    assert "config.json" in r.json()["detail"]["message"]
    assert (data / "config.json").read_bytes() == before
    assert not (data / "backups").exists()                              # not even the automatic backup ran


def test_restore_writes_the_validated_custom_presets_not_the_raw_dict(rig):
    c, _, _, _, data, _ = rig
    files = unzip(c.get("/api/backup").content)
    cfg = json.loads(files["config.json"])
    cfg["custom_presets"]["CUSTOM_HOBBY"]["horns"] = {"period_end": False}       # partial: the rest takes the defaults
    cfg["custom_presets"]["CUSTOM_PLAIN"] = {**cfg["custom_presets"]["CUSTOM_HOBBY"], "key": "CUSTOM_PLAIN", "horns": None}
    files["config.json"] = json.dumps(cfg).encode()
    restore(c, make_zip(files)).raise_for_status()
    stored = json.loads((data / "config.json").read_text())["custom_presets"]
    assert stored["CUSTOM_HOBBY"]["horns"] == {"period_end": False, "intermission_end": True, "timeout_end": True}
    assert "horns" not in stored["CUSTOM_PLAIN"]                                  # no horns: null for an older build to trip over


def test_restore_accepts_a_default_preset_from_the_bundle(rig):
    c, *_ = rig
    files = unzip(c.get("/api/backup").content)
    c.delete("/api/presets/custom/CUSTOM_HOBBY").raise_for_status()
    cfg = json.loads(files["config.json"])
    cfg.update(default_preset="CUSTOM_HOBBY", idle_clock=False, language="en", public_url="https://uhr.example",
               screensaver_minutes=0, display_off_minutes=45, display_rotation=180)
    files["config.json"] = json.dumps(cfg).encode()
    r = restore(c, make_zip(files))
    assert r.status_code == 200, r.text
    assert c.get("/api/config").json()["default_preset"] == "CUSTOM_HOBBY"
    assert c.get("/api/config").json()["display_off_minutes"] == 45
    assert c.get("/api/config").json()["display_rotation"] == 180      # backup round trip


def test_restore_applies_the_restored_rotation(rig):
    import stadionuhr.server as server
    c, *_ = rig
    files = unzip(c.get("/api/backup").content)
    cfg = json.loads(files["config.json"])
    cfg.update(display_rotation=180)
    files["config.json"] = json.dumps(cfg).encode()
    server.DisplayRotation.calls.clear()
    assert restore(c, make_zip(files)).status_code == 200
    assert server.DisplayRotation.calls[-1] == 180


def test_restore_never_asks_about_tx_and_an_old_tx_on_start_in_the_bundle_is_ignored(rig):
    """design decision: TX is always on. A bundle from before that may carry tx_on_start (true or false): it
    restores without a confirmation, nothing of it is stored, and the answer has no tx_on_start."""
    c, app, _, _, data, _ = rig
    files = unzip(c.get("/api/backup").content)
    cfg = json.loads(files["config.json"])
    assert "tx_on_start" not in cfg                                         # a backup does not carry it any more
    for old in (True, False):
        files["config.json"] = json.dumps({**cfg, "tx_on_start": old}).encode()
        r = restore(c, make_zip(files))
        assert r.status_code == 200, r.text
        rep = r.json()
        assert "tx_on_start" not in rep and rep["warnings"] == [] and rep["restart_recommended"] is False
        assert "tx_on_start" not in rep["config_keys"]
        assert "tx_on_start" not in json.loads((data / "config.json").read_text())
        assert not hasattr(app.state.config, "tx_on_start")


def test_restore_ignores_the_confirm_tx_on_start_parameter(rig):
    c, *_ = rig
    assert restore(c, c.get("/api/backup").content, confirm_tx_on_start=1).status_code == 200


def test_restore_of_teams_json_writes_and_reloads_under_the_library_lock(rig, monkeypatch):
    """A concurrent library save must not be able to overwrite the restored file between the write and the reload."""
    from stadionuhr import teams as teams_mod
    c, _, _, _, data, _ = rig
    seen: list = []
    import gc
    (library,) = [o for o in gc.get_objects() if isinstance(o, teams_mod.TeamLibrary) and o.path == data / "teams.json"]
    real_write = backup_mod.atomic_write_json

    def write(path, doc, *a, **k):
        if str(path).endswith("teams.json"):
            seen.append(("write", library.lock._is_owned()))
        return real_write(path, doc, *a, **k)
    monkeypatch.setattr(backup_mod, "atomic_write_json", write)
    real_reload = teams_mod.TeamLibrary.reload

    def reload(self):
        seen.append(("reload", self.lock._is_owned()))
        return real_reload(self)
    monkeypatch.setattr(teams_mod.TeamLibrary, "reload", reload)
    files = unzip(c.get("/api/backup").content)
    files["teams.json"] = json.dumps({"version": 1, "teams": [old_team_row(name="Gesperrt")]}).encode()
    r = restore(c, make_zip(files))
    assert r.status_code == 200, r.text
    assert [m for m, _ in seen][:2] == ["write", "reload"] and all(owned for _, owned in seen), seen


# ---- member names, damaged ZIPs ------------------------------------------------------------------------------------
def test_restore_refuses_a_member_name_with_a_trailing_newline(rig):
    c, _, _, _, data, _ = rig
    files = unzip(c.get("/api/backup").content)
    files["crests/0123456789abcdef.png\n"] = b"<html>not an image</html>"   # would skip the image check
    r = restore(c, make_zip(files))
    assert r.status_code == 422 and "unexpected member" in r.json()["detail"]["message"], r.text
    assert not (data / "crests").exists() or not any((data / "crests").iterdir())


def patch_member(raw: bytes, name: str, *, flags: int | None = None, method: int | None = None,
                 local_name: bytes | None = None) -> bytes:
    """Change the general purpose flags, the compression method or the local header name of one member, in both
    headers (local and central) where the field exists."""
    import struct
    buf = bytearray(raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        info = z.getinfo(name)
    lo = info.header_offset
    if flags is not None:
        struct.pack_into("<H", buf, lo + 6, flags)
    if method is not None:
        struct.pack_into("<H", buf, lo + 8, method)
    if local_name is not None:
        assert len(local_name) == len(name.encode())
        buf[lo + 30:lo + 30 + len(local_name)] = local_name
    pos = 0
    while (pos := bytes(buf).find(b"PK\x01\x02", pos)) != -1:
        n = struct.unpack_from("<H", buf, pos + 28)[0]
        if bytes(buf[pos + 46:pos + 46 + n]) == name.encode():
            if flags is not None:
                struct.pack_into("<H", buf, pos + 8, flags)
            if method is not None:
                struct.pack_into("<H", buf, pos + 10, method)
        pos += 4
    return bytes(buf)


def bad_crc(raw: bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        info = z.getinfo(name)
    start = info.header_offset + 30 + len(name.encode()) + len(info.extra)
    buf = bytearray(raw)
    buf[start] ^= 0x01
    return bytes(buf)


ZIP_DAMAGE = [
    ("bad crc", lambda raw: bad_crc(raw, "teams.json")),
    ("encrypted", lambda raw: patch_member(raw, "teams.json", flags=0x1)),
    ("unsupported compression", lambda raw: patch_member(raw, "teams.json", method=99)),
    ("name mismatch", lambda raw: patch_member(raw, "teams.json", local_name=b"teams.jsoN")),
]


@pytest.mark.parametrize("what,damage", ZIP_DAMAGE, ids=[d[0] for d in ZIP_DAMAGE])
def test_damaged_zip_members_are_422(rig, what, damage):
    c, _, _, _, data, _ = rig
    files = unzip(c.get("/api/backup").content)
    r = restore(c, damage(make_zip(files)))
    assert r.status_code == 422, (what, r.status_code, r.text)
    assert r.json()["detail"]["code"] == "bad_backup"
    assert not (data / "backups").exists()


# ---- rollback captures absence, reports what it could not restore --------------------------------------------------
def fail_once(monkeypatch, method: str):
    calls = {"n": 0}
    real = getattr(backup_mod.Restorer, method)

    def boom(self, *a, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk full")
        return real(self, *a, **kw)
    monkeypatch.setattr(backup_mod.Restorer, method, boom)
    return calls


def test_rollback_removes_what_did_not_exist_before(rig, monkeypatch):
    c, _, _, svc, data, _ = rig
    files = unzip(c.get("/api/backup", params={"media": 1}).content)
    crest = "crests/0123456789abcdef.png"
    files[crest] = PNG
    raw = make_zip(files)
    # before the restore: no team library file, one sound fewer
    (data / "teams.json").unlink()
    deleted = svc.ids["a"]
    c.put("/api/sound/board", json=board([], [], {})).raise_for_status()
    c.delete(f"/api/sound/library/{deleted}").raise_for_status()
    sounds_before = {s["id"] for s in c.get("/api/sound/library").json()["sounds"]}
    calls = fail_once(monkeypatch, "apply_logo")                         # after teams, crests and media
    r = restore(c, raw)
    assert r.status_code == 500, r.text
    detail = r.json()["detail"]
    assert detail["rolled_back"] is True and detail["not_rolled_back"] == [] and calls["n"] == 2
    assert not (data / "teams.json").exists()
    assert not (data / crest).exists()
    assert {s["id"] for s in c.get("/api/sound/library").json()["sounds"]} == sounds_before


def test_rollback_reports_the_stores_it_could_not_restore(rig, monkeypatch):
    c, *_ = rig
    files = unzip(c.get("/api/backup").content)
    fail_once(monkeypatch, "apply_logo")
    real = backup_mod.Restorer.apply_lights

    def lights(self, *a, **kw):
        if self.rollback:
            raise OSError("still broken")
        return real(self, *a, **kw)
    monkeypatch.setattr(backup_mod.Restorer, "apply_lights", lights)
    r = restore(c, make_zip(files))
    assert r.status_code == 500, r.text
    detail = r.json()["detail"]
    assert detail["rolled_back"] is False and detail["not_rolled_back"] == ["lights"]


# ---- the clock stays stopped while a restore applies ---------------------------------------------------------------
def test_clock_start_is_refused_while_a_restore_applies(rig, monkeypatch):
    c, app, engine, *_ = rig
    raw = c.get("/api/backup").content
    seen = {}
    real = backup_mod.Restorer.apply_lights

    def probe(self, *a, **kw):
        panel = TestClient(app, client=LOCAL)
        seen["start"] = panel.post("/api/clock/start").status_code
        seen["toggle"] = panel.post("/api/clock/toggle").status_code
        seen["running"] = engine.board.clock.running
        return real(self, *a, **kw)
    monkeypatch.setattr(backup_mod.Restorer, "apply_lights", probe)
    r = restore(c, raw)
    assert r.status_code == 200, r.text
    assert seen == {"start": 409, "toggle": 409, "running": False}
    assert TestClient(app, client=LOCAL).post("/api/clock/start").status_code == 200   # released afterwards


def test_restore_refused_while_the_clock_runs(rig):
    c, app, engine, *_ = rig
    raw = c.get("/api/backup").content
    c.post("/api/clock/start").raise_for_status()
    r = restore(c, raw)
    assert r.status_code == 409
    c.post("/api/clock/stop").raise_for_status()
    assert restore(c, raw).status_code == 200


@pytest.mark.parametrize("name", ["../evil.json", "/abs/config.json", "crests/../../x.png", "sub\\..\\x", "other.json",
                                  "sounds/../config.json"])
def test_restore_refuses_unknown_or_traversing_member_names(rig, name):
    c, _, _, _, data, _ = rig
    import hashlib
    files = unzip(c.get("/api/backup").content)
    files[name] = b"{}"
    man = json.loads(files["manifest.json"])       # listed with a correct checksum: only the name check refuses it
    man["files"][name] = {"size": 2, "sha256": hashlib.sha256(b"{}").hexdigest()}
    files["manifest.json"] = json.dumps(man).encode()
    r = restore(c, make_zip(files))
    assert r.status_code == 422 and "unexpected member" in r.json()["detail"]["message"], (name, r.text)
    assert not (data.parent / "evil.json").exists()
    assert not (data / "backups").exists() or not any((data / "backups").glob("config-*"))   # nothing applied


def old_team_row(name="Altbestand", **extra):
    return {"id": "aaaaaaaaaaaa", "name": name, "short": "", "color": "#c8102e", "crest": None, "ho_team_id": None,
            "color_custom": False, "color_auto": False, "used_at": 5.0, **extra}


def test_restore_of_an_old_teams_file_without_away_colour_abbr_or_aliases_migrates(rig):
    """A backup from before the two-jersey and club-abbreviation fields restores, and the library gives the club an
    away colour, an empty abbreviation and no aliases."""
    c, app, _, _, data, _ = rig
    files = unzip(c.get("/api/backup").content)
    files["teams.json"] = json.dumps({"version": 1, "teams": [old_team_row()]}).encode()
    r = restore(c, make_zip(files))
    assert r.status_code == 200, r.text
    row = next(t for t in c.get("/api/teams").json() if t["name"] == "Altbestand")
    assert row["color"] == "#c8102e" and row["color_away"] and row["abbr"] == "" and row["aliases"] == []
    assert next(t for t in json.loads((data / "teams.json").read_text())["teams"] if t["name"] == "Altbestand")["color_away"]


def test_backup_and_restore_keep_abbr_aliases_and_away_colour(rig):
    c, *_ = rig
    cid = c.post("/api/team/guest", json={"name": "ESV Türkheim", "color": "#0b2a5b"}).json()["guest"]["club_id"]
    c.patch(f"/api/teams/{cid}", json={"abbr": "TUR", "aliases": ["ESVT"], "color_away": "#228833"}).raise_for_status()
    files = unzip(c.get("/api/backup").content)
    row = next(t for t in json.loads(files["teams.json"])["teams"] if t["name"] == "ESV Türkheim")
    assert row["abbr"] == "TUR" and row["aliases"] == ["ESVT"] and row["color_away"] == "#228833"
    r = restore(c, make_zip(files))
    assert r.status_code == 200, r.text
    got = next(t for t in c.get("/api/teams").json() if t["name"] == "ESV Türkheim")
    assert got["abbr"] == "TUR" and got["aliases"] == ["ESVT"] and got["color_away"] == "#228833"


@pytest.mark.parametrize("what,extra", [("away colour", {"color_away": "green"}), ("abbr too long", {"abbr": "x" * 9}),
                                        ("too many aliases", {"aliases": ["a"] * 21}), ("alias not text", {"aliases": [1]}),
                                        ("unknown field", {"evil": 1})])
def test_restore_refuses_bad_club_fields(rig, what, extra):
    c, _, _, _, data, _ = rig
    files = unzip(c.get("/api/backup").content)
    files["teams.json"] = json.dumps({"version": 1, "teams": [old_team_row(**extra)]}).encode()
    r = restore(c, make_zip(files))
    assert r.status_code == 422, (what, r.text)


def test_restore_accepts_the_jersey_of_a_team_in_the_game_and_refuses_another_value(rig):
    c, *_ = rig
    files = unzip(c.get("/api/backup").content)
    cfg = json.loads(files["config.json"])
    cfg["teams"] = {"home": {"name": "Adler", "jersey": "away"}}
    files["config.json"] = json.dumps(cfg).encode()
    assert restore(c, make_zip(files)).status_code == 200
    cfg["teams"] = {"home": {"name": "Adler", "jersey": "gold"}}
    files["config.json"] = json.dumps(cfg).encode()
    assert restore(c, make_zip(files)).status_code == 422


def test_restore_refuses_symlinks(rig):
    import hashlib
    c, *_ = rig
    files = unzip(c.get("/api/backup").content)
    target = b'{"teams": []}'                      # a symlink member whose "content" is valid JSON, listed correctly
    files.pop("teams.json")
    man = json.loads(files["manifest.json"])
    man["files"]["teams.json"] = {"size": len(target), "sha256": hashlib.sha256(target).hexdigest()}
    files["manifest.json"] = json.dumps(man).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
        info = zipfile.ZipInfo("teams.json")
        info.external_attr = 0o120777 << 16
        z.writestr(info, target)
    r = restore(c, buf.getvalue())
    assert r.status_code == 422 and "regular file" in r.json()["detail"]["message"]


def test_restore_refuses_wrong_schema_and_garbage(rig):
    c, *_ = rig
    files = unzip(c.get("/api/backup").content)
    assert restore(c, b"not a zip").status_code == 422
    bad = dict(files, **{"manifest.json": json.dumps({"format": "other", "version": 1}).encode()})
    assert restore(c, make_zip(bad)).status_code == 422
    bad = dict(files, **{"manifest.json": json.dumps({"format": "stadionuhr-backup", "version": 99}).encode()})
    assert restore(c, make_zip(bad)).status_code == 422
    bad = dict(files, **{"config.json": b"[1, 2]"})
    r = restore(c, make_zip(bad))
    assert r.status_code == 422 and "wrong shape" in r.json()["detail"]["message"]
    bad = dict(files, **{"sound-settings.json": b'{"output_device": "x; rm -rf /"}'})
    r = restore(c, make_zip(bad))
    assert r.status_code == 422 and "invalid values" in r.json()["detail"]["message"]
    bad = dict(files, **{"teams.json": b"{not json"})
    r = restore(c, make_zip(bad))
    assert r.status_code == 422 and "not valid JSON" in r.json()["detail"]["message"]
    bad = dict(files, **{"logo.png": b"<svg onload=alert(1)>"})
    r = restore(c, make_zip(bad))
    assert r.status_code == 422 and "PNG or SVG" in r.json()["detail"]["message"]
    no_manifest = {k: v for k, v in files.items() if k != "manifest.json"}
    assert restore(c, make_zip(no_manifest)).status_code == 422
    bad = dict(files, **{"config.json": files["config.json"] + b" "})   # checksum in the manifest does not match
    r = restore(c, make_zip(bad, checksums=False))
    assert r.status_code == 422 and "checksum" in r.json()["detail"]["message"]


def test_restore_refuses_oversized(rig, monkeypatch):
    c, *_ = rig
    files = unzip(c.get("/api/backup").content)
    big = dict(files, **{"config.json": b"{" + b" " * (backup_mod.MAX_JSON_BYTES + 10) + b"}"})
    r = restore(c, make_zip(big))
    assert r.status_code == 413 and "too large" in r.json()["detail"]["message"]
    monkeypatch.setattr(backup_mod, "MAX_BUNDLE_BYTES", 1000)
    r = restore(c, make_zip(files) + b"\0" * 2000)
    assert r.status_code == 413


def test_restore_with_media_adds_missing_sounds_and_rewires_the_board(rig, tmp_path):
    c, app, engine, svc, data, _ = rig
    raw = c.get("/api/backup", params={"media": 1}).content
    old_a = svc.ids["a"]
    c.put("/api/sound/board", json=board([], [], {})).raise_for_status()
    c.delete(f"/api/sound/library/{old_a}").raise_for_status()
    r = restore(c, raw)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["media"]["added"] == 1 and rep["media"]["present"] == 3
    song = next(t for t in c.get("/api/sound/board").json()["tiles"] if t["id"] == "song")
    lib = {s["id"]: s for s in c.get("/api/sound/library").json()["sounds"]}
    assert song["sound_id"] in lib and song["sound_id"] != old_a and lib[song["sound_id"]]["name"] == "a.wav"


def test_failed_apply_rolls_back(rig, monkeypatch):
    c, app, engine, svc, data, _ = rig
    files = unzip(c.get("/api/backup").content)
    lights = json.loads(files["lights-settings.json"])
    lights["ot_side"] = "last"                         # applied before the teams step, which fails
    files["lights-settings.json"] = json.dumps(lights).encode()
    cfg = json.loads(files["config.json"])
    cfg["custom_presets"] = {}
    files["config.json"] = json.dumps(cfg).encode()
    calls = {"n": 0}
    real = backup_mod.Restorer.apply_teams

    def boom(self, *a, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk full")
        return real(self, *a, **kw)
    monkeypatch.setattr(backup_mod.Restorer, "apply_teams", boom)
    r = restore(c, make_zip(files))
    assert r.status_code == 500 and r.json()["detail"]["code"] == "restore_failed"
    assert r.json()["detail"]["rolled_back"] is True and calls["n"] == 2
    assert c.get("/api/light/config").json()["ot_side"] == "switch"      # the lights step was undone
    assert c.get("/api/presets/custom/CUSTOM_HOBBY").status_code == 200


def test_auto_backups_are_capped(rig):
    c, _, _, _, data, _ = rig
    raw = c.get("/api/backup").content
    for _ in range(backup_mod.MAX_AUTO_BACKUPS + 2):
        assert restore(c, raw).status_code == 200
    assert len(list((data / "backups").glob("config-*.zip"))) == backup_mod.MAX_AUTO_BACKUPS


# ---- 2nd review finding: rollback, preset labels, public_url, clock re-check, team library -------------------------
def test_rollback_of_a_token_restore_never_brings_back_revoked_tokens_or_the_old_pin(rig, monkeypatch):
    """The automatic backup holds secrets, but a rollback restores them only if the failed restore imported secrets:
    a token was revoked and the PIN changed while the token restore applied; both stay as they are now."""
    c, app, _, _, _, tok = rig
    raw = c.get("/api/backup").content
    real = backup_mod.Restorer.apply_teams

    def revoke_then_fail(self, *a, **kw):
        if not self.rollback:
            admin = admin_session(app)
            tid = admin.get("/api/admin/tokens").json()[0]["id"]
            admin.delete(f"/api/admin/tokens/{tid}").raise_for_status()
            admin.post("/api/admin/pin", json={"current": "0000", "new": "4711"}).raise_for_status()
            raise OSError("disk full")
        return real(self, *a, **kw)
    monkeypatch.setattr(backup_mod.Restorer, "apply_teams", revoke_then_fail)
    r = restore(c, raw)
    assert r.status_code == 500 and r.json()["detail"]["code"] == "restore_failed", r.text
    assert r.json()["detail"]["rolled_back"] is True
    viewer = TestClient(app, client=REMOTE)
    assert viewer.get("/api/config", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
    cfg = app.state.config
    assert cfg.verify_pin("4711") and not cfg.verify_pin("0000")


def test_rollback_of_a_restore_that_imported_secrets_restores_them(rig, monkeypatch):
    c, app, *_ = rig
    admin = admin_session(app)
    raw = admin.get("/api/backup", params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}).content
    real = backup_mod.Restorer.apply_teams

    def fail(self, *a, **kw):
        if not self.rollback:
            raise OSError("disk full")
        return real(self, *a, **kw)
    monkeypatch.setattr(backup_mod.Restorer, "apply_teams", fail)
    r = restore(admin, raw, secrets=1, confirm=backup_mod.SECRETS_CONFIRM)
    assert r.status_code == 500 and r.json()["detail"]["rolled_back"] is True, r.text
    assert app.state.config.verify_pin("0000")
    assert c.get("/api/session").json()["role"] == "admin"


def test_rollback_of_a_confirmed_restore_without_secrets_keeps_a_pin_changed_meanwhile(rig, monkeypatch):
    """Allowed to import secrets is not the same as imported: a confirmed PIN-session restore of a bundle without
    secrets that fails rolls back without the snapshot's secrets, so a PIN change made meanwhile stays."""
    c, app, *_ = rig
    admin = admin_session(app)
    raw = admin.get("/api/backup").content            # no secrets in this bundle
    real = backup_mod.Restorer.apply_teams

    def change_pin_then_fail(self, *a, **kw):
        if not self.rollback:
            admin_session(app).post("/api/admin/pin", json={"current": "0000", "new": "4711"}).raise_for_status()
            raise OSError("disk full")
        return real(self, *a, **kw)
    monkeypatch.setattr(backup_mod.Restorer, "apply_teams", change_pin_then_fail)
    r = restore(admin, raw, secrets=1, confirm=backup_mod.SECRETS_CONFIRM)
    assert r.status_code == 500 and r.json()["detail"]["rolled_back"] is True, r.text
    cfg = app.state.config
    assert cfg.verify_pin("4711") and not cfg.verify_pin("0000")


SECRETISH_LABELS = ("Salt Lake Cup", "Token Turnier", "Hash", "Passwort")


def test_preset_labels_that_look_like_secret_words_stay_in_backups_and_round_trip(rig):
    c, *_ = rig
    keys = []
    for label in SECRETISH_LABELS:
        r = c.post("/api/presets/custom", json={"label": label, "periods": 3, "period_minutes": 20})
        assert r.status_code == 200, r.text
        keys.append(r.json()["key"])
    c.post("/api/config", json={"default_preset": keys[0]}).raise_for_status()
    files = unzip(c.get("/api/backup").content)
    cfg = json.loads(files["config.json"])
    assert set(keys) <= set(cfg["custom_presets"]), sorted(cfg)
    assert cfg["default_preset"] == keys[0]
    assert "pin" not in cfg and "api_tokens" not in cfg and "devices" not in cfg
    for k in keys:
        c.delete(f"/api/presets/custom/{k}").raise_for_status()
    c.post("/api/config", json={"default_preset": "CUSTOM_HOBBY"}).raise_for_status()
    r = restore(c, make_zip(files))
    assert r.status_code == 200, r.text
    labels = {p["label"] for p in c.get("/api/presets/custom").json()}
    assert set(SECRETISH_LABELS) <= labels
    assert c.get("/api/config").json()["default_preset"] == keys[0]


def test_only_the_listed_sections_are_secret():
    assert backup_mod.public_config({"custom_presets": {"CUSTOM_TOKEN": {"label": "Token", "salt": 1}},
                                     "password_hint": "x", "pin": {}, "api_tokens": [], "devices": []}) == {
        "custom_presets": {"CUSTOM_TOKEN": {"label": "Token", "salt": 1}}, "password_hint": "x"}


def pairing_host(app) -> str:
    from urllib.parse import urlsplit
    return urlsplit(admin_session(app).get("/api/remote").json()["url"]).netloc


def test_token_cannot_change_public_url_and_a_token_restore_keeps_it(rig):
    c, app, *_ = rig
    host = pairing_host(app)
    r = c.post("/api/config", json={"public_url": "https://evil.example"})
    assert r.status_code == 403, r.text
    assert app.state.config.get("public_url") is None and pairing_host(app) == host
    files = unzip(c.get("/api/backup").content)
    cfg = json.loads(files["config.json"])
    cfg["public_url"] = "https://evil.example"
    files["config.json"] = json.dumps(cfg).encode()
    r = restore(c, make_zip(files))
    assert r.status_code == 200, r.text
    assert "public_url" in r.json()["kept"] and "public_url" not in r.json()["config_keys"]
    assert app.state.config.get("public_url") is None and pairing_host(app) == host
    # the PIN-unlocked admin area may set it, and a token restore of a bundle without it keeps it
    admin = admin_session(app)
    assert admin.post("/api/config", json={"public_url": "https://uhr.example"}).status_code == 200
    assert pairing_host(app) == "uhr.example"
    assert c.post("/api/config", json={"public_url": "https://uhr.example"}).status_code == 200  # unchanged: allowed
    assert c.post("/api/config", json={"public_url": ""}).status_code == 403                    # nor delete it
    assert c.post("/api/config", json={"public_url": "https://x.example", "language": "en"}).status_code == 403
    assert app.state.config.get("public_url") == "https://uhr.example" and app.state.config.language == "de"
    cfg.pop("public_url")
    files["config.json"] = json.dumps(cfg).encode()
    r = restore(c, make_zip(files))
    assert r.status_code == 200 and app.state.config.get("public_url") == "https://uhr.example", r.text
    # a restore from the admin area applies it
    cfg["public_url"] = "https://neu.example"
    files["config.json"] = json.dumps(cfg).encode()
    r = restore(admin, make_zip(files))
    assert r.status_code == 200 and "public_url" in r.json()["config_keys"], r.text
    assert pairing_host(app) == "neu.example"


def test_restore_rechecks_the_clock_under_the_board_lock(rig, monkeypatch):
    """The clock starts between the first check and the hold: the re-check under board.lock refuses the restore."""
    c, app, engine, _, data, _ = rig
    raw = c.get("/api/backup").content
    real = backup_mod.validate_config

    def start_clock(*a, **kw):          # runs after the first clock check, before the hold
        assert TestClient(app, client=LOCAL).post("/api/clock/start").status_code == 200
        return real(*a, **kw)
    monkeypatch.setattr(backup_mod, "validate_config", start_clock)
    r = restore(c, raw)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "clock_running", r.text
    assert engine.board.clock.running and not (data / "backups").exists()
    c.post("/api/clock/stop").raise_for_status()


BAD_TEAMS = [
    ("entry not a dict", lambda t: t["teams"].append("x")),
    ("name missing", lambda t: t["teams"].append({"color": "#112233"})),
    ("name too long", lambda t: t["teams"][0].update(name="x" * 49)),
    ("short too long", lambda t: t["teams"][0].update(short="ABCDEF")),
    ("bad colour", lambda t: t["teams"][0].update(color="red")),
    ("bad crest", lambda t: t["teams"][0].update(crest="../x")),
    ("extra field", lambda t: t["teams"][0].update(evil=1)),
    ("used_at not a number", lambda t: t["teams"][0].update(used_at="now")),
    ("flag not a bool", lambda t: t["teams"][0].update(color_custom="yes")),
    ("too many", lambda t: t.update(teams=t["teams"] * 201)),
]


@pytest.mark.parametrize("what,change", BAD_TEAMS, ids=[b[0] for b in BAD_TEAMS])
def test_restore_refuses_bad_team_library_entries(rig, what, change):
    c, _, _, _, data, _ = rig
    files = unzip(c.get("/api/backup").content)
    teams = json.loads(files["teams.json"])
    change(teams)
    files["teams.json"] = json.dumps(teams).encode()
    before = (data / "teams.json").read_bytes()
    r = restore(c, make_zip(files))
    assert r.status_code == 422, (what, r.text)
    assert "teams.json" in r.json()["detail"]["message"]
    assert (data / "teams.json").read_bytes() == before and not (data / "backups").exists()


def test_a_failed_config_save_after_importing_secrets_leaves_the_old_secrets_in_force(rig, monkeypatch):
    """The save of the swapped config fails: the in-memory config goes back too, so the rollback (which restores
    secrets only if they were imported) finds the current PIN, not the bundle's."""
    _, app, *_ = rig
    admin = admin_session(app)
    raw = admin.get("/api/backup", params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}).content
    admin.post("/api/admin/pin", json={"current": "0000", "new": "4711"}).raise_for_status()
    cfg = app.state.config
    real, state = Config.replace_all, {"n": 0}

    def replace_all(self, fn):
        state["n"] += 1
        if state["n"] == 1:
            orig = self._save

            def boom():
                raise OSError("disk full")
            self._save = boom
            try:
                return real(self, fn)
            finally:
                self._save = orig
        return real(self, fn)
    monkeypatch.setattr(Config, "replace_all", replace_all)
    r = restore(admin, raw, secrets=1, confirm=backup_mod.SECRETS_CONFIRM)
    assert r.status_code == 500, r.text
    assert cfg.verify_pin("4711") and not cfg.verify_pin("0000")


def test_rollback_of_a_failed_token_restore_keeps_a_public_url_the_admin_set_meanwhile(rig, monkeypatch):
    c, app, engine, *_ = rig
    raw = c.get("/api/backup").content
    admin = admin_session(app)
    real_touch, st = engine.board.touch, {"n": 0}

    def touch_set_then_fail():
        st["n"] += 1
        if st["n"] == 1:
            admin.post("/api/config", json={"public_url": "https://mid.example"}).raise_for_status()
            raise RuntimeError("touch failed")
        return real_touch()
    monkeypatch.setattr(engine.board, "touch", touch_set_then_fail)
    r = restore(c, raw)
    assert r.status_code == 500, r.text
    assert app.state.config.get("public_url") == "https://mid.example"


# ---- merge with the emergency sheet (Notfall-Zugang): its secret and its devices round-trip ------------------------
def with_override(app):
    """An emergency sheet plus one phone paired through it (via: override). Returns the plain code."""
    _, code = app.state.config.create_override()
    phone = TestClient(app, client=("192.168.1.77", 4321))
    r = phone.get(f"/o/{code}", follow_redirects=False)
    assert r.status_code in (302, 303), r.status_code
    assert any(d.get("via") == "override" for d in app.state.config.get("devices", []))
    return code


def test_a_secrets_backup_with_an_emergency_sheet_and_its_devices_restores(rig):
    _, app, *_ = rig
    code = with_override(app)
    admin = admin_session(app)
    raw = admin.get("/api/backup", params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}).content
    app.state.config.clear_override()
    r = restore(admin, raw, secrets=1, confirm=backup_mod.SECRETS_CONFIRM)
    assert r.status_code == 200, r.text
    assert app.state.config.verify_override(code)
    assert restore(admin, raw).status_code == 200          # without secrets the same bundle is accepted too


def test_the_automatic_copy_before_a_restore_restores_with_an_emergency_sheet(rig):
    _, app, _, _, data, _ = rig
    with_override(app)
    admin = admin_session(app)
    assert restore(admin, admin.get("/api/backup").content).status_code == 200
    auto = sorted((data / "backups").glob("config-*.zip"))[-1].read_bytes()
    r = restore(admin, auto, secrets=1, confirm=backup_mod.SECRETS_CONFIRM)
    assert r.status_code == 200, r.text


def test_a_token_backup_never_carries_the_emergency_sheet_and_a_token_restore_keeps_it(rig):
    c, app, *_ = rig
    code = with_override(app)
    raw = c.get("/api/backup").content
    cfg = json.loads(unzip(raw)["config.json"])
    assert "override" not in cfg and "devices" not in cfg
    assert app.state.config.get("override")["hash"].encode() not in raw
    app.state.config.create_override()                     # a new sheet: the old code stops working
    new = app.state.config.get("override")["id"]
    assert restore(c, raw).status_code == 200
    assert app.state.config.get("override")["id"] == new and not app.state.config.verify_override(code)


def test_backup_round_trip_with_postgame_delay(rig):
    c, app, engine, svc, data, _ = rig
    c.post("/api/config", json={"postgame_clock_delay_s": 30}).raise_for_status()
    first = unzip(c.get("/api/backup").content)
    assert json.loads(first["config.json"]).get("postgame_clock_delay_s") == 30
    c.post("/api/config", json={"postgame_clock_delay_s": 90}).raise_for_status()
    r = restore(c, make_zip(first))
    assert r.status_code == 200, r.text
    assert engine.postgame_delay_s == 30.0


def test_restore_keeps_the_guessed_id_flag_of_a_club(rig):
    """teams.json entries carry ``id_guessed`` (an id filled by a short-name guess); a backup with it restores and
    the flag survives the round trip."""
    c, app, _, _, data, _ = rig
    files = unzip(c.get("/api/backup").content)
    row = old_team_row(name="Geraten", ho_team_id="11", abbr="", aliases=[], id_guessed=True)
    files["teams.json"] = json.dumps({"version": 1, "teams": [row]}).encode()
    r = restore(c, make_zip(files))
    assert r.status_code == 200, r.text
    (entry,) = json.loads((data / "teams.json").read_text())["teams"]
    assert entry["id_guessed"] is True
    again = unzip(c.get("/api/backup").content)
    assert restore(c, make_zip(again)).status_code == 200


# ---- per-mode memory of the last settings (issue #20) -------------------------------------------------------------
def test_the_per_mode_memory_is_part_of_the_backup_and_round_trips(rig):
    c, app, engine, svc, data, _ = rig
    mem = app.state.mode_memory
    mem.remember(playlist="eiskunstlauf", volume=0.65, key="figure")
    mem.remember(playlist="freierlauf", volume=0.4, key="free")
    mem.remember(volume=0.9, key="FRIENDLY")
    mem.remember(scene="Kür Licht", key="figure")
    first = unzip(c.get("/api/backup").content)
    saved = json.loads(first["config.json"])["mode_memory"]
    assert saved == {"figure": {"playlist": "eiskunstlauf", "volume": 0.65, "scene": "Kür Licht"}, "free": {"playlist": "freierlauf", "volume": 0.4},
                     "FRIENDLY": {"volume": 0.9}}
    app.state.config.delete("mode_memory")
    assert app.state.mode_memory.get("figure")["playlist"] is None
    r = restore(c, make_zip(first))
    assert r.status_code == 200, r.text
    assert "mode_memory" in r.json()["config_keys"]
    assert mem.get("figure") == {"mode": "figure", "playlist": "eiskunstlauf", "volume": 0.65, "scene": "Kür Licht"}
    assert mem.get("FRIENDLY") == {"mode": "FRIENDLY", "playlist": None, "volume": 0.9, "scene": None}
    assert unzip(c.get("/api/backup").content)["config.json"] == first["config.json"]


@pytest.mark.parametrize("memory", [
    {"figure": {"volume": 2}}, {"figure": {"volume": -0.1}}, {"figure": {"playlist": ""}}, {"figure": {"playlist": "x" * 65}},
    {"figure": {"volume": "0.5"}}, {"figure": {"volume": True}}, {"figure": {"volume": None}},
    {"figure": {"playlist": "a\nb"}}, {"figure": {"playlist": "a\x00"}}, {"figure": {"playlist": "a b"}}, {"figure": {"playlist": "pl1\n"}},
    {"figure": {"scene": "a\x07"}}, {"figure": {"scene": "x" * 41}}, {"figure": {"scene": ""}}, {"figure": {"scene": 5}},
    {"figure": {"light": "Disco"}}, {"not a mode!": {"volume": 0.5}}, {"x" * 65: {"volume": 0.5}},
    {f"CUSTOM_{i}": {"volume": 0.5} for i in range(65)}, [], {"figure": 3}])
def test_restore_refuses_a_bad_mode_memory_before_anything_changes(rig, memory):
    c, app, engine, svc, data, _ = rig
    first = unzip(c.get("/api/backup").content)
    cfg = json.loads(first["config.json"])
    cfg["mode_memory"] = memory
    r = restore(c, make_zip({**first, "config.json": json.dumps(cfg).encode()}))
    assert r.status_code == 422 and "mode_memory" in r.text
    assert "mode_memory" not in json.loads(unzip(c.get("/api/backup").content)["config.json"])


# ---- trainer phones (issue #29): the role round-trips; a device without one (older bundles) is an operator ---------
def test_a_secrets_restore_keeps_a_trainer_phone_a_trainer_and_old_devices_operators(rig):
    """Devices come back only with a secrets restore from the PIN-unlocked admin area. A trainer device keeps its role and
    its own playlists; a device without ``role`` (every bundle from before issue #29, which knows no trainer phones) is
    an operator device, as it was when the bundle was written. A missing role is not read as trainer: that would demote
    every operator phone of an older bundle."""
    from stadionuhr import config as config_mod
    _, app, *_ = rig
    cfg = app.state.config
    _, trainer_token = cfg.add_trainer_device("Trainer: Phone")
    tid = next(d["id"] for d in cfg.devices() if d.get("role") == "trainer")
    assert cfg.own_playlist(tid, "pl12345678")
    admin = admin_session(app)
    raw = admin.get("/api/backup", params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}).content
    files = unzip(raw)
    bundle = json.loads(files["config.json"])
    old_token = "old-operator-phone-token"
    bundle["devices"].append({"id": "0ld0ld00", "name": "Handy alt", "token_hash": config_mod.hash_token(old_token),
                              "paired_at": 1, "last_seen": 1})              # as written before roles existed
    files["config.json"] = json.dumps(bundle).encode()
    cfg.update("devices", lambda _lst: [], [])                                 # the phones are gone ...
    r = restore(admin, make_zip(files), secrets=1, confirm=backup_mod.SECRETS_CONFIRM)  # ... and come back
    assert r.status_code == 200, r.text
    roles = {d["id"]: d.get("role") for d in cfg.devices()}
    assert roles == {tid: "trainer", "0ld0ld00": None}
    assert cfg.trainer_playlists(tid) == ["pl12345678"]
    for token, role in ((trainer_token, "trainer"), (old_token, "operator")):
        phone = TestClient(app, client=REMOTE)
        phone.cookies.set("su_op", token)
        assert phone.get("/api/session").json()["role"] == role


def test_a_trainer_app_link_survives_a_secrets_backup_round_trip(rig):
    """The app link hash (issue #75) is part of the secret devices section: a restore keeps the installed app paired."""
    _, app, *_ = rig
    cfg = app.state.config
    rec, _ = cfg.add_trainer_device("Trainer: Phone")
    app_token = cfg.set_app_token(rec["id"])
    admin = admin_session(app)
    raw = admin.get("/api/backup", params={"secrets": 1, "confirm": backup_mod.SECRETS_CONFIRM}).content
    stored = json.loads(unzip(raw)["config.json"])["devices"][0]
    assert stored["app_hash"] and app_token not in raw.decode("latin-1")
    cfg.update("devices", lambda _lst: [], [])
    r = restore(admin, raw, secrets=1, confirm=backup_mod.SECRETS_CONFIRM)
    assert r.status_code == 200, r.text
    assert cfg.find_device(app_token)["id"] == rec["id"] and cfg.devices()[0]["app_link"] is True
    phone = TestClient(app, client=REMOTE)
    phone.cookies.set("su_op", app_token)
    assert phone.get("/api/session").json()["role"] == "trainer"
