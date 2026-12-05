"""hockey-online device enrollment (issue #194, tk-relay-protocol section 9.3, D151): the one-time code in Admin, the
device token stored like the relay's pi token (config.json mode 0600, a backup secret, never logged or returned),
label and venue in the status, "Gerät abmelden" (self-revoke). hockey-online is a local fake that follows its worker
(tests/ho_device_fakes.py; hockey-online worker/src/tk/devices.ts, deviceSql.ts, tk-relay-protocol 9.9).
"""
import re
import io
import json
import logging
import os
import socket
import stat
import zipfile

import pytest
from fastapi.testclient import TestClient
from ho_device_fakes import FakeDevices
from sound_fakes import make_service

from stadionuhr.auth import OP_COOKIE
from stadionuhr.engine import Engine
from stadionuhr.horelay import device as dev
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)
PHONE = ("192.168.1.60", 4000)
ROUTES = [("get", "/api/ho/device"), ("post", "/api/ho/device/enroll"), ("post", "/api/ho/device/revoke")]


@pytest.fixture
def fake():
    f = FakeDevices()
    yield f
    f.close()


@pytest.fixture
def rig(tmp_path, fake):
    kw = {"base": fake.base}
    app = create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "captures", data_dir=tmp_path / "data",
                     sound=make_service(tmp_path / "snd"), ho_device_kw=kw)
    clients = []

    def client(host=LOCAL, admin=False):
        c = TestClient(app, client=host)
        c.__enter__()
        clients.append(c)
        if admin:
            assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        return c
    yield client, app
    for c in clients:
        c.__exit__(None, None, None)


def enroll(c, code):
    return c.post("/api/ho/device/enroll", json={"code": code})


def token_of(app):
    return app.state.config.get("ho_device")["token"]


# ---- enroll -----------------------------------------------------------------------------------------------------------
def test_enroll_stores_the_token_and_shows_label_and_venue(rig, fake, tmp_path):
    client, app = rig
    admin = client(admin=True)
    assert admin.get("/api/ho/device").json() == {"enrolled": False, "label": None, "venue": [], "enrolled_at": None}
    code = fake.issue_code()
    r = enroll(admin, f"{code[:4]}-{code[4:8]} {code[8:12]}-{code[12:]}".lower())   # typed with hyphens, lower case
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["enrolled"] is True and st["label"] == "Türkheim Hauptuhr" and st["venue"] == ["Eisstadion Türkheim"]
    assert st["enrolled_at"]
    token = token_of(app)
    assert fake.device_of(token)["revoked"] is False
    sent = fake.requests[-1]
    assert sent["method"] == "POST" and json.loads(sent["body"]) == {"v": 1, "enrollCode": code}
    assert "Origin" not in sent["headers"] and "origin" not in {k.lower() for k in sent["headers"]}
    assert admin.get("/api/ho/device").json() == st
    rec = app.state.config.get("ho_device")
    assert rec["base"] == fake.base and re.fullmatch(r"[A-Za-z0-9_-]{22}", rec["device_id"])


def test_the_owners_label_and_venue_array_are_shown(rig, fake):
    client, app = rig
    admin = client(admin=True)
    code = fake.issue_code(venues=("Eisstadion Türkheim", "Eishalle Türkheim Nebenfeld"), label="Owner Label")
    r = enroll(admin, code)
    assert r.status_code == 200
    assert r.json()["label"] == "Owner Label"
    assert r.json()["venue"] == ["Eisstadion Türkheim", "Eishalle Türkheim Nebenfeld"]
    assert fake.enroll_bodies[-1] == {"v": 1, "enrollCode": code}          # the Pi sends no label of its own


def test_a_label_in_the_body_is_refused_locally(rig, fake):
    client, _ = rig
    r = client(admin=True).post("/api/ho/device/enroll", json={"code": fake.issue_code(), "label": "Mine"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_body" and fake.requests == []


def test_config_file_is_mode_0600(rig, fake, tmp_path):
    client, app = rig
    assert enroll(client(admin=True), fake.issue_code()).status_code == 200
    path = tmp_path / "data" / "config.json"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert token_of(app) in path.read_text("utf-8")


@pytest.mark.parametrize("case", ["wrong", "used", "expired"])
def test_wrong_used_or_expired_code(rig, fake, case):
    client, app = rig
    admin = client(admin=True)
    code = fake.issue_code()
    if case == "wrong":
        code = ("0" if code[0] != "0" else "1") + code[1:]
    elif case == "used":
        assert enroll(admin, code).status_code == 200                 # used once: the device is enrolled
        assert admin.post("/api/ho/device/revoke", json={"local_only": True}).status_code == 200
    else:
        fake.expire(code)
    r = enroll(admin, code)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "code_unknown"
    assert code not in r.text and app.state.config.get("ho_device") is None


@pytest.mark.parametrize("code", ["", "short", "A" * 17, "ABCD-EFGH-JKMN-PQR!", "U" * 16])
def test_malformed_code_is_refused_locally(rig, fake, code):
    client, _ = rig
    r = enroll(client(admin=True), code)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_code"
    assert fake.requests == []
    if code:
        assert code not in r.text


@pytest.mark.parametrize("raw,ctype", [(b'"ABCDEFGHJKMNPQRS"', "application/json"),
                                       (b'{"code": "ABCDEFGHJKMNPQRS", "x": 1}', "application/json"),
                                       (b"code=ABCDEFGHJKMNPQRS", "application/x-www-form-urlencoded"),
                                       (b"{", "application/json"),
                                       (b'{"code": "ABCDEFGHJKMNPQRS", "label": 5}', "application/json"),
                                       (b'{"code": "' + b"ABCDEFGH" * 200 + b'"}', "application/json")])
def test_bad_bodies_never_quote_the_code(rig, fake, raw, ctype):
    client, _ = rig
    r = client(admin=True).post("/api/ho/device/enroll", content=raw, headers={"Content-Type": ctype})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_body"
    assert "ABCDEFGH" not in r.text and fake.requests == []


def test_network_failure(tmp_path):
    with socket.socket() as s:                          # a port nothing listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "captures", data_dir=tmp_path / "data",
                     sound=make_service(tmp_path / "snd"), ho_device_kw={"base": f"http://127.0.0.1:{port}"})
    with TestClient(app, client=LOCAL) as c:
        assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        r = enroll(c, "ABCDEFGHJKMNPQRS")
        assert r.status_code == 503 and r.json()["detail"]["code"] == "unreachable"
        assert "ABCDEFGHJKMNPQRS" not in r.text and app.state.config.get("ho_device") is None


def test_a_lost_201_asks_for_a_new_code(rig, fake):
    """The request reached hockey-online and used the code up, but the answer never came back: no token here, and the
    text says the code may be used up."""
    client, app = rig
    admin = client(admin=True)
    code = fake.issue_code()
    fake.drop_next = True
    r = enroll(admin, code)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "maybe_used", r.text
    assert "Neuen Code beim Betreiber anfordern" in r.json()["detail"]["message"] and code not in r.text
    assert fake.codes[code]["used"] is True and app.state.config.get("ho_device") is None
    r = enroll(admin, code)                                  # the retry: one answer, not found
    assert r.status_code == 404 and r.json()["detail"]["code"] == "code_unknown"


def test_a_timeout_after_sending_is_maybe_used():
    class Cfg(dict):
        pass
    d = dev.HoDevice(Cfg(), base="http://127.0.0.1:1", send=lambda *a: (_ for _ in ()).throw(TimeoutError()))
    with pytest.raises(dev.DeviceError) as e:
        d.enroll("ABCDEFGHJKMNPQRS")
    assert e.value.code == "maybe_used"


def test_switched_off_server_answers_404(rig, fake):
    client, app = rig
    admin = client(admin=True)
    code = fake.issue_code()
    fake.offers = False
    r = enroll(admin, code)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "offers_off"
    assert app.state.config.get("ho_device") is None and fake.codes[code]["used"] is False
    fake.offers = True
    assert enroll(admin, code).status_code == 200


@pytest.mark.parametrize("status,body,headers,code,http", [
    (429, b'{"error":"rate-limited"}', {"Retry-After": "30"}, "rate_limited", 429),
    (503, b'{"error":"unavailable"}', {}, "unavailable", 503),
    (500, b"", {}, "unavailable", 503),
    (404, b"<html>not here</html>", {}, "unavailable", 503),       # a 404 that is not hockey-online's JSON
    (404, b'{"error":"path"}', {}, "unavailable", 503),            # a 404 that is neither not-found nor offers-off
    (400, b'{"error":"bad-code"}', {}, "bad_code", 422),
    (400, b'{"error":"schema"}', {}, "unavailable", 503),          # a bug on this side, not the user's code
    (415, b'{"error":"media"}', {}, "unavailable", 503),
    (413, b'{"error":"too-large"}', {}, "unavailable", 503),
    (403, b'{"error":"origin"}', {}, "unavailable", 503),
    (200, b'{"deviceId":"x"}', {}, "unavailable", 503),            # only 201 is a success
])
def test_server_refusals_map_to_fixed_answers(rig, fake, status, body, headers, code, http):
    client, app = rig
    fake.fail_next = (status, body, headers)
    r = enroll(client(admin=True), fake.issue_code())
    assert r.status_code == http and r.json()["detail"]["code"] == code, r.text
    if status == 429:
        assert r.headers["retry-after"] == "30"
    assert app.state.config.get("ho_device") is None


DEV_ID, TOK = "D" * 22, "A" * 43
GOOD = {"deviceId": DEV_ID, "deviceToken": TOK, "venue": ["Eisstadion Türkheim"], "label": "Hauptuhr"}


@pytest.mark.parametrize("change", [
    {"deviceToken": "short"}, {"deviceId": "D" * 21}, {"deviceId": "bad id!" + "x" * 15},
    {"venue": "Eisstadion Türkheim"},                              # a string, not the array
    {"venue": []}, {"venue": ["a", "b", "c", "d", "e"]}, {"venue": ["a", "a"]}, {"venue": ["x" * 101]},
    {"venue": ["Eis\u200bstadion"]},                               # a format character
    {"label": None}, {"label": ""}, {"label": "x" * 61}, {"label": "a\x07b"},
    {"deviceId": None},
])
def test_unexpected_answer_stores_nothing_and_asks_for_a_new_code(rig, fake, change):
    client, app = rig
    fake.fail_next = (201, json.dumps({**GOOD, **change}).encode(), {"Content-Type": "application/json"})
    r = enroll(client(admin=True), fake.issue_code())
    assert r.status_code == 502 and r.json()["detail"]["code"] == "bad_answer"
    assert "Neuen Code" in r.json()["detail"]["message"]
    assert app.state.config.get("ho_device") is None and TOK not in r.text


def test_answer_text_is_normalised_like_hockey_online(rig, fake):
    client, _ = rig
    fake.fail_next = (201, json.dumps({**GOOD, "venue": ["Eisstadion Türkheim", " Eishalle  Türkheim "],
                                       "label": "x" * 60}).encode(), {"Content-Type": "application/json"})
    r = enroll(client(admin=True), fake.issue_code())
    assert r.status_code == 200 and r.json()["venue"] == ["Eisstadion Türkheim", "Eishalle Türkheim"]
    assert r.json()["label"] == "x" * 60


def test_the_fake_server_ignores_a_label_and_refuses_a_bad_one(fake):
    """The fake follows hockey-online's enroll: a label the device sends is ignored (owner's wins), a bad one is 400
    schema, a code is normalised. Guards the fake, which the other tests trust."""
    code = fake.issue_code(label="Owner")
    send = dev.default_send
    r = send("POST", fake.base + "/api/tk/v1/devices/enroll",
             json.dumps({"v": 1, "enrollCode": code, "label": "x" * 61}).encode(), {}, 5)
    assert r.status == 400 and json.loads(r.body) == {"error": "schema"}
    r = send("POST", fake.base + "/api/tk/v1/devices/enroll",
             json.dumps({"v": 1, "enrollCode": "-".join(code[i:i + 4] for i in range(0, 16, 4)).lower(),
                         "label": "Mine"}).encode(), {}, 5)
    assert r.status == 201 and json.loads(r.body)["label"] == "Owner"
    r = send("DELETE", fake.base + "/api/tk/v1/devices/enroll", None, {}, 5)
    assert r.status == 405
    r = send("DELETE", fake.base + "/api/tk/v1/devices/self", None, {"Authorization": "Bearer short"}, 5)
    assert r.status == 401 and json.loads(r.body) == {"error": "unauthorized"}


def test_already_enrolled(rig, fake):
    client, _ = rig
    admin = client(admin=True)
    assert enroll(admin, fake.issue_code()).status_code == 200
    n = len(fake.requests)
    r = enroll(admin, fake.issue_code())
    assert r.status_code == 409 and r.json()["detail"]["code"] == "already_enrolled" and len(fake.requests) == n


def test_enroll_attempts_are_rate_limited(rig, fake):
    client, app = rig
    admin = client(admin=True)
    for _ in range(5):
        assert enroll(admin, "ABCDEFGHJKMNPQRS").status_code == 404
    r = enroll(admin, "ABCDEFGHJKMNPQRS")
    assert r.status_code == 429 and r.json()["detail"]["code"] == "rate_limited"
    assert int(r.headers["retry-after"]) >= 1
    assert len(fake.requests) == 5                      # the sixth never left the Pi


def test_hourly_limit_unit():
    now = [0.0]

    class Cfg(dict):
        def get(self, k, d=None):
            return super().get(k, d)

    d = dev.HoDevice(Cfg(), base="http://127.0.0.1:1", mono=lambda: now[0],
                     send=lambda *a: dev.HttpAnswer(404, {}, b'{"error":"not-found"}'))
    for i in range(20):
        now[0] = i * 61.0
        with pytest.raises(dev.DeviceError) as e:
            d.enroll("ABCDEFGHJKMNPQRS")
        assert e.value.code == "code_unknown"
    now[0] = 20 * 61.0
    with pytest.raises(dev.DeviceError) as e:
        d.enroll("ABCDEFGHJKMNPQRS")
    assert e.value.code == "rate_limited" and e.value.retry_after > 0
    now[0] = 3600.0 + 61.0                               # the first two attempts are older than an hour
    with pytest.raises(dev.DeviceError) as e:
        d.enroll("ABCDEFGHJKMNPQRS")
    assert e.value.code == "code_unknown"


def test_enroll_that_cannot_be_saved_says_so_and_keeps_nothing(rig, fake, monkeypatch, tmp_path):
    """The file write fails (the card): the token must not stay in memory either, else a later save of any other
    section would write it after all, and the status would say enrolled while config.json says not."""
    import stadionuhr.config as config_mod
    client, app = rig
    admin = client(admin=True)
    real = config_mod.atomic_write_json

    def broken(*a, **k):
        raise OSError("card")
    monkeypatch.setattr(config_mod, "atomic_write_json", broken)
    r = enroll(admin, fake.issue_code())
    assert r.status_code == 500 and r.json()["detail"]["code"] == "write_failed"
    assert len(fake.devices) == 1                          # enrolled at hockey-online (the code is used up)
    assert admin.get("/api/ho/device").json()["enrolled"] is False
    assert app.state.config.get("ho_device") is None
    monkeypatch.setattr(config_mod, "atomic_write_json", real)
    app.state.config.set("language", "en")                 # a later write of another section
    text = (tmp_path / "data" / "config.json").read_text("utf-8")
    assert '"language": "en"' in text and "ho_device" not in text
    token = next(iter(fake.devices.values()))
    assert token["revoked"] is False and admin.get("/api/ho/device").json()["enrolled"] is False


def test_revoke_that_cannot_be_saved_keeps_the_token(rig, fake, monkeypatch, tmp_path):
    import stadionuhr.config as config_mod
    client, app = rig
    admin = client(admin=True)
    assert enroll(admin, fake.issue_code()).status_code == 200
    token = token_of(app)

    def broken(*a, **k):
        raise OSError("card")
    monkeypatch.setattr(config_mod, "atomic_write_json", broken)
    r = admin.post("/api/ho/device/revoke", json={"local_only": True})
    assert r.status_code == 500 and r.json()["detail"]["code"] == "write_failed"
    assert token_of(app) == token                          # memory still equals the file
    assert token in (tmp_path / "data" / "config.json").read_text("utf-8")


@pytest.mark.parametrize("typed", ["\ufeff{c}", "{a}\u200b{b}", "{a}\u00a0{b}", "{a}\u2060-{b}", " {a}\u3000{b}\u00ad"])
def test_invisible_characters_in_a_typed_code_are_removed(rig, fake, typed):
    client, _ = rig
    code = fake.issue_code()
    r = enroll(client(admin=True), typed.format(c=code, a=code[:8], b=code[8:]))
    assert r.status_code == 200, r.text
    assert fake.enroll_bodies[-1] == {"v": 1, "enrollCode": code}


def test_python_only_whitespace_is_not_removed():
    """Aligned with JavaScript's \\s of hockey-online's normaliser: \\x1c and \\x85 are no whitespace there."""
    assert dev.normalize_code("ABCDEFGH\x1cJKMNPQRS") is None
    assert dev.normalize_code("ABCDEFGH\x85JKMNPQRS") is None
    assert dev.device_text("a\x1cb", 10) is None
    assert dev.device_text(" a\u3000\u3000b\ufeff", 10) == "a b"


@pytest.mark.parametrize("value,expect", [("0.2", "1"), ("1.5", "2"), ("30", "30")])
def test_a_fractional_retry_after_rounds_up(rig, fake, value, expect):
    client, _ = rig
    fake.fail_next = (429, b'{"error":"rate-limited"}', {"Retry-After": value})
    r = enroll(client(admin=True), fake.issue_code())
    assert r.status_code == 429 and r.headers["retry-after"] == expect


# ---- revoke -----------------------------------------------------------------------------------------------------------
def test_self_revoke(rig, fake):
    client, app = rig
    admin = client(admin=True)
    assert enroll(admin, fake.issue_code()).status_code == 200
    token = token_of(app)
    r = admin.post("/api/ho/device/revoke")
    assert r.status_code == 200 and r.json()["revoked"] == "server" and r.json()["enrolled"] is False
    assert token not in r.text
    sent = fake.requests[-1]
    assert sent["method"] == "DELETE" and sent["path"] == "/api/tk/v1/devices/self"
    assert sent["headers"]["Authorization"] == f"Bearer {token}" and "Origin" not in sent["headers"]
    assert fake.device_of(token)["revoked"] is True
    assert app.state.config.get("ho_device") is None
    r = admin.post("/api/ho/device/revoke")                # nothing to revoke: no request
    assert r.status_code == 200 and r.json()["revoked"] is None and fake.requests[-1] is sent


def test_revoke_when_the_server_already_revoked_clears_locally(rig, fake):
    client, app = rig
    admin = client(admin=True)
    assert enroll(admin, fake.issue_code()).status_code == 200
    fake.revoke_by_owner(token_of(app))
    r = admin.post("/api/ho/device/revoke")
    assert r.status_code == 200 and r.json()["revoked"] == "already" and r.json()["enrolled"] is False
    assert app.state.config.get("ho_device") is None


@pytest.mark.parametrize("body", [b"", b"<html>login</html>", b'{"error":"other"}'])
def test_a_401_that_is_not_hockey_onlines_unauthorized_keeps_the_token(rig, fake, body):
    client, app = rig
    admin = client(admin=True)
    assert enroll(admin, fake.issue_code()).status_code == 200
    token = token_of(app)
    fake.fail_next = (401, body, {})
    r = admin.post("/api/ho/device/revoke")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "unavailable"
    assert token_of(app) == token


def test_a_lost_204_repeated_is_a_401_and_clears_locally(rig, fake):
    client, app = rig
    admin = client(admin=True)
    assert enroll(admin, fake.issue_code()).status_code == 200
    token = token_of(app)
    fake.drop_next = True                                   # revoked at hockey-online, the 204 is lost
    r = admin.post("/api/ho/device/revoke")
    assert r.status_code == 503 and token_of(app) == token
    assert fake.device_of(token)["revoked"] is True
    r = admin.post("/api/ho/device/revoke")                 # the repeat: 401, final
    assert r.status_code == 200 and r.json()["revoked"] == "already" and app.state.config.get("ho_device") is None


@pytest.mark.parametrize("mode,code", [("off", "offers_off"), ("500", "unavailable"), ("html404", "unavailable"),
                                       ("json404", "unavailable"), ("503", "unavailable"), ("down", "unreachable")])
def test_revoke_failures_keep_the_token_and_local_only_drops_it(rig, fake, mode, code):
    client, app = rig
    admin = client(admin=True)
    assert enroll(admin, fake.issue_code()).status_code == 200
    token = token_of(app)
    if mode == "off":
        fake.offers = False
    elif mode == "500":
        fake.fail_next = (500, b"", {})
    elif mode == "html404":
        fake.fail_next = (404, b"<html></html>", {})
    elif mode == "json404":
        fake.fail_next = (404, b'{"error":"not-found"}', {})          # no longer a "revoked" answer
    elif mode == "503":
        fake.fail_next = (503, b'{"error":"unavailable"}', {})
    else:
        app.state.ho_device.send = lambda *a: (_ for _ in ()).throw(OSError("down"))
    r = admin.post("/api/ho/device/revoke")
    assert r.status_code == 503 and r.json()["detail"]["code"] == code and token not in r.text
    assert token_of(app) == token
    r = admin.post("/api/ho/device/revoke", json={"local_only": True})
    assert r.status_code == 200 and r.json()["revoked"] == "local" and app.state.config.get("ho_device") is None
    assert fake.device_of(token)["revoked"] is False                 # still enrolled at hockey-online


def test_revoke_never_sends_the_token_to_a_foreign_base(rig, fake):
    client, app = rig
    admin = client(admin=True)
    assert enroll(admin, fake.issue_code()).status_code == 200
    rec = app.state.config.get("ho_device")
    app.state.config.set("ho_device", {**rec, "base": "https://evil.example"})
    n = len(fake.requests)
    r = admin.post("/api/ho/device/revoke")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "base_not_allowed" and len(fake.requests) == n


@pytest.mark.parametrize("raw", [b'{"local_only": "yes"}', b'{"x": 1}', b"[1]", b"{"])
def test_revoke_bad_bodies(rig, fake, raw):
    client, app = rig
    admin = client(admin=True)
    assert enroll(admin, fake.issue_code()).status_code == 200
    r = admin.post("/api/ho/device/revoke", content=raw, headers={"Content-Type": "application/json"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_body"
    assert app.state.config.get("ho_device") is not None


# ---- secrecy ----------------------------------------------------------------------------------------------------------
def test_token_and_code_never_in_logs(rig, fake, caplog):
    caplog.set_level(logging.DEBUG)
    client, app = rig
    admin = client(admin=True)
    code = fake.issue_code()
    assert enroll(admin, "ZZZZZZZZZZZZZZZZ").status_code == 404
    assert enroll(admin, code).status_code == 200
    token = token_of(app)
    fake.fail_next = (500, b'{"error":"unavailable"}', {})
    assert admin.post("/api/ho/device/revoke").status_code == 503
    assert admin.post("/api/ho/device/revoke").status_code == 200
    text = caplog.text
    assert token not in text and code not in text and "ZZZZZZZZZZZZZZZZ" not in text
    assert "ho device enrolled" in text


def test_token_never_in_status_api_or_plain_backup(rig, fake):
    client, app = rig
    admin, op = client(admin=True), client()
    assert enroll(admin, fake.issue_code()).status_code == 200
    token = token_of(app)
    for c, path in [(admin, "/api/ho/device"), (admin, "/api/config"), (admin, "/api/admin/state"),
                    (op, "/api/config"), (op, "/api/state"), (admin, "/api/state"), (op, "/api/session")]:
        r = c.get(path)
        assert token not in r.text, path

    def config_of(resp):
        assert resp.status_code == 200, resp.text
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            return json.loads(z.read("config.json"))
    plain = admin.get("/api/backup")
    assert token.encode() not in plain.content and "ho_device" not in config_of(plain)
    full = config_of(admin.get("/api/backup", params={"secrets": 1, "confirm": "export-secrets"}))
    assert full["ho_device"]["token"] == token


def test_restore_with_and_without_secrets(rig, fake):
    client, app = rig
    admin = client(admin=True)
    assert enroll(admin, fake.issue_code()).status_code == 200
    token = token_of(app)
    secret_bundle = admin.get("/api/backup", params={"secrets": 1, "confirm": "export-secrets"}).content
    plain_bundle = admin.get("/api/backup").content
    assert admin.post("/api/ho/device/revoke", json={"local_only": True}).status_code == 200
    r = admin.post("/api/restore", content=plain_bundle, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    assert app.state.config.get("ho_device") is None                 # a plain bundle brings no token
    r = admin.post("/api/restore", params={"secrets": 1, "confirm": "export-secrets"}, content=secret_bundle,
                   headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    assert token_of(app) == token and admin.get("/api/ho/device").json()["enrolled"] is True


def test_restore_refuses_a_malformed_device_section(rig, fake):
    client, app = rig
    admin = client(admin=True)
    assert enroll(admin, fake.issue_code()).status_code == 200
    bundle = admin.get("/api/backup", params={"secrets": 1, "confirm": "export-secrets"}).content
    src = zipfile.ZipFile(io.BytesIO(bundle))
    cfg = json.loads(src.read("config.json"))
    cfg["ho_device"]["token"] = "x"
    from stadionuhr.backup import validate_config, BundleError
    with pytest.raises(BundleError):
        validate_config(cfg)


# ---- roles -----------------------------------------------------------------------------------------------------------
def test_viewer_gets_401(rig, fake):
    client, _ = rig
    viewer = client(OTHER)
    for method, path in ROUTES:
        assert getattr(viewer, method)(path).status_code == 401, path
    assert fake.requests == []


def test_operator_without_pin_gets_401(rig, fake):
    client, _ = rig
    op = client()
    for method, path in ROUTES:
        assert getattr(op, method)(path).status_code == 401, path
    assert enroll(op, fake.issue_code()).status_code == 401 and fake.requests == []


def test_trainer_gets_403(rig, fake):
    client, app = rig
    op = client()
    url = op.post("/api/trainer/pairing").json()["url"]
    phone = client(PHONE)
    assert phone.get("/t/" + url.rsplit("/t/", 1)[1], follow_redirects=False).status_code == 303
    assert phone.cookies.get(OP_COOKIE)
    for method, path in ROUTES:
        assert getattr(phone, method)(path).status_code == 403, path
    assert fake.requests == []


def test_api_token_reads_the_status_but_cannot_enroll_or_revoke(rig, fake):
    client, app = rig
    admin = client(admin=True)
    tok = admin.post("/api/admin/tokens", json={"name": "laptop"}).json()["token"]
    other, h = client(OTHER), {"Authorization": f"Bearer {tok}"}
    r = other.post("/api/ho/device/enroll", json={"code": fake.issue_code()}, headers=h)
    assert r.status_code == 403 and fake.requests == []
    assert enroll(admin, fake.issue_code()).status_code == 200
    token = token_of(app)
    r = other.get("/api/ho/device", headers=h)
    assert r.status_code == 200 and r.json()["enrolled"] is True and token not in r.text
    assert other.post("/api/ho/device/revoke", headers=h).status_code == 403
    assert other.post("/api/ho/device/revoke", json={"local_only": True}, headers=h).status_code == 403
    assert token_of(app) == token


def test_admin_session_needs_same_origin(rig, fake):
    client, app = rig
    admin = client(admin=True)
    bad = {"Origin": "http://evil.example"}
    r = admin.post("/api/ho/device/enroll", json={"code": fake.issue_code()}, headers=bad)
    assert r.status_code == 403 and fake.requests == []
    assert enroll(admin, fake.issue_code()).status_code == 200
    assert admin.post("/api/ho/device/revoke", headers=bad).status_code == 403
    assert app.state.config.get("ho_device") is not None


# ---- the panel card ---------------------------------------------------------------------------------------------------
def test_card_strings_exist_in_both_languages_and_the_card_is_mounted():
    import re
    import shutil
    import subprocess
    from pathlib import Path
    web = Path(__file__).parent.parent / "stadionuhr" / "web"
    js = (web / "panel" / "admin-hodevice.js").read_text("utf-8")
    used = set(re.findall(r"t\('(hodevice\.[A-Za-z_.]+?)'", js))
    used |= {f"hodevice.err.{c}" for c in ("bad_code", "code_unknown", "offers_off", "rate_limited", "unreachable",
                                            "unavailable", "bad_answer", "already_enrolled", "base_not_allowed",
                                            "bad_body", "maybe_used", "session", "write_failed")}
    for lang in ("de", "en"):
        d = json.loads((web / "i18n" / f"{lang}.json").read_text("utf-8"))
        missing = {k for k in used if not k.endswith(".")} - set(d)
        assert not missing, (lang, sorted(missing))
    assert "hoDeviceCard()" in (web / "panel" / "admin.js").read_text("utf-8")
    node = shutil.which("node")
    if node:
        r = subprocess.run([node, "--check", str(web / "panel" / "admin-hodevice.js")], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
