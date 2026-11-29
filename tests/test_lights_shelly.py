"""The hall light, a Shelly relay (stadionuhr/lights/shelly.py, docs/LIGHTS.md "Hall light (Shelly)"): both
generations and their logins against a strict fake Shelly on 127.0.0.1, timeout, unreachable, the one retry, the cache
(request counts), the API roles and validation, and the secret handling of the password. No network beyond 127.0.0.1."""
import io
import json
import logging
import threading
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from shelly_fakes import FakeShelly
from sound_fakes import make_service

from stadionuhr.engine import Engine
from stadionuhr.lights import rules
from stadionuhr.lights import shelly as sh
from stadionuhr.lights.service import LightService
from stadionuhr.lights.settings import LightSettings
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)


@pytest.fixture
def fakes():
    made = []

    def make(**kw):
        f = FakeShelly(**kw)
        made.append(f)
        return f
    yield make
    for f in made:
        f.close()


def controller(fake, gen=None, channel=0, password=None, clock=None, host="127.0.0.1"):
    settings = LightSettings(None)
    settings.update({"shelly": {"host": host, "gen": gen or fake.gen, "channel": channel}})
    c = sh.ShellyController(settings, port=fake.port, **({"clock": clock} if clock else {}))
    if password:
        c.set_password(password)
    return c


# ---- the host is a host, never a URL -------------------------------------------------------------------------------------
@pytest.mark.parametrize("host", ["192.168.1.40", "10.0.0.7", "127.0.0.1", "shellyplus1-aabbcc", "shelly.local", "hall-1"])
def test_valid_hosts(host):
    assert sh.valid_shelly_host(host)


@pytest.mark.parametrize("host", ["", "http://192.168.1.5", "192.168.1.5/relay/0", "192.168.1.5:80", "user@192.168.1.5", "8.8.8.8",
                                  "999.1.1.1", "1.2.3", "a b", "a..b", "-a", "a-", "host/x", "host?x=1", "a_b", "x" * 254, "[::1]",
                                  "192.168.1.5\n", None, 5])
def test_invalid_hosts(host):
    assert not sh.valid_shelly_host(host)


def test_settings_clean_drops_bad_shelly_values():
    s = LightSettings(None)
    s.update({"shelly": {"host": "http://x", "gen": 3, "channel": 9}})
    assert s.get()["shelly"] == {"host": None, "gen": 2, "channel": 0}
    s.update({"shelly": {"host": "192.168.1.40", "gen": 1, "channel": 2}})
    assert s.get()["shelly"] == {"host": "192.168.1.40", "gen": 1, "channel": 2}
    s.update({"shelly": {"channel": True}})          # a bool is no channel
    assert s.get()["shelly"]["channel"] == 0
    assert "hall_light" not in rules.ROLES
    s.replace({"mapping": {"hall_light": {"uuid": None, "label": "Hallenlicht"}}})   # an old file: the role is dropped
    assert s.get()["mapping"] == {}


# ---- both generations ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("gen", [1, 2])
def test_status_and_switching(fakes, gen):
    f = fakes(gen=gen, channels=3)
    c = controller(f, channel=2)
    assert c.status()["state"] == "off"
    assert c.set(True)["state"] == "on" and f.state == [False, False, True]        # only channel 2
    assert c.status(fresh=True)["state"] == "on"
    assert c.set(False)["state"] == "off" and f.state == [False, False, False]
    paths = [r["path"] for r in f.requests]
    if gen == 1:
        assert paths == ["/relay/2", "/relay/2?turn=on", "/relay/2", "/relay/2?turn=off"]
    else:
        assert paths == ["/rpc/Switch.GetStatus?id=2", "/rpc/Switch.Set?id=2&on=true", "/rpc/Switch.GetStatus?id=2",
                         "/rpc/Switch.Set?id=2&on=false"]


def test_wrong_generation_is_a_clear_error(fakes):
    f = fakes(gen=2)
    c = controller(f, gen=1)
    st = c.status()
    assert st["state"] == "unreachable" and st["code"] == "bad_response"
    with pytest.raises(sh.ShellyError) as e:
        c.set(True)
    assert e.value.code == "bad_response"


def test_unconfigured(fakes):
    c = sh.ShellyController(LightSettings(None))
    assert c.status() == {"configured": False, "state": "unconfigured", "host": None, "gen": 2, "channel": 0}
    with pytest.raises(sh.ShellyError) as e:
        c.set(True)
    assert (e.value.code, e.value.status, e.value.message) == ("unconfigured", 409, "Shelly nicht eingerichtet")


# ---- the logins ----------------------------------------------------------------------------------------------------------
def test_gen1_basic_auth(fakes):
    f = fakes(gen=1, password="geheim")
    assert controller(f, password="geheim").set(True)["state"] == "on" and f.state == [True]
    assert f.requests[-1]["auth"] is True and f.count() == 1                          # sent at once, no extra round trip
    for pw in ("falsch", None):
        c = controller(f, password=pw)
        assert c.status()["code"] == "auth"
        with pytest.raises(sh.ShellyError) as e:
            c.set(False)
        assert e.value.code == "auth" and f.state == [True]


def test_gen2_digest_auth(fakes):
    f = fakes(gen=2, password="geheim")
    c = controller(f, password="geheim")
    assert c.set(True)["state"] == "on" and f.state == [True]
    assert [r["status"] for r in f.requests] == [401, 200]                            # challenge, then the answer
    assert c.status(fresh=True)["state"] == "on"
    assert controller(f, password="falsch").status()["code"] == "auth"
    assert controller(f, password=None).status()["code"] == "auth"
    f2 = fakes(gen=2)                                                                  # a password set but the relay asks for none
    assert controller(f2, password="egal").set(True)["state"] == "on"


# ---- failures ------------------------------------------------------------------------------------------------------------
def test_unreachable_when_nothing_listens():
    f = FakeShelly()
    port = f.port
    f.close()
    s = LightSettings(None)
    s.update({"shelly": {"host": "127.0.0.1"}})
    c = sh.ShellyController(s, port=port)
    t0 = time.monotonic()
    st = c.status()
    assert st["state"] == "unreachable" and st["code"] == "unreachable" and st["message"] == "Shelly nicht erreichbar"
    with pytest.raises(sh.ShellyError) as e:
        c.set(True)
    assert (e.value.code, e.value.status) == ("unreachable", 503)
    assert time.monotonic() - t0 < 2.0


def test_timeout_is_two_seconds_and_not_retried(fakes):
    f = fakes(delay=3.0)
    c = controller(f)
    t0 = time.monotonic()
    with pytest.raises(sh.ShellyError) as e:
        c.set(True)
    took = time.monotonic() - t0
    assert e.value.code == "unreachable" and 1.8 <= took < 2.8
    time.sleep(1.3)                      # the fake logs a request after its delay: exactly one arrived
    assert f.count() == 1


def test_one_retry_after_a_connection_drop_and_a_5xx(fakes):
    f = fakes()
    c = controller(f)
    f.drop_next = 1
    assert c.set(True)["state"] == "on" and f.count() == 2                            # dropped once, then it worked
    f.drop_next = 5
    n = f.count()
    with pytest.raises(sh.ShellyError):
        c.set(False)
    assert f.count() - n == 2                                                          # never more than one retry
    f.drop_next = 0
    f.fail_next = 1
    n = f.count()
    assert c.set(False)["state"] == "off" and f.count() - n == 2                       # a 503 is retried once
    f.fail_next = 2
    n = f.count()
    with pytest.raises(sh.ShellyError):
        c.set(True)
    assert f.count() - n == 2


def test_status_is_cached_and_a_failure_is_cached_longer(fakes):
    f = fakes()
    now = [100.0]
    c = controller(f, clock=lambda: now[0])
    for _ in range(10):
        assert c.status()["state"] == "off"
    assert f.count() == 1                                                              # one request for ten polls
    now[0] += sh.STATUS_TTL_S + 0.1
    c.status()
    assert f.count() == 2
    f.state[0] = True
    assert c.status()["state"] == "off"                                                # still cached
    assert c.status(fresh=True)["state"] == "on"
    f.drop_next = 99
    now[0] += sh.STATUS_TTL_S + 0.1
    assert c.status()["state"] == "unreachable"
    n = f.count()
    now[0] += sh.DOWN_TTL_S - 1
    for _ in range(10):
        assert c.status()["state"] == "unreachable"
    assert f.count() == n                                                              # no storm against a dead relay
    now[0] += 2
    f.drop_next = 0
    assert c.status()["state"] == "on"


def test_config_change_drops_the_cache(fakes):
    f = fakes(channels=2)
    c = controller(f)
    f.state[1] = True
    assert c.status()["state"] == "off"
    c.settings.update({"shelly": {"channel": 1}})
    assert c.status()["state"] == "on"


def test_state_change_is_logged_once(fakes, caplog):
    f = fakes()
    now = [0.0]
    c = controller(f, clock=lambda: now[0], password="geheim-xyz")
    f.drop_next = 99
    with caplog.at_level(logging.INFO, logger="stadionuhr.lights.shelly"):
        for _ in range(5):
            with pytest.raises(sh.ShellyError):
                c.set(True)
        f.drop_next = 0
        c.set(True)
    msgs = [r.getMessage() for r in caplog.records]
    assert len(msgs) == 2 and "not usable" in msgs[0] and "reachable again" in msgs[1]
    assert "geheim-xyz" not in caplog.text and "127.0.0.1" not in caplog.text


# ---- the API -------------------------------------------------------------------------------------------------------------
@pytest.fixture
def rig(tmp_path, fakes):
    made = []

    def make(fake=None, configure=True, gen=2):
        fake = fake or fakes(gen=gen)
        settings = LightSettings(tmp_path / "data")
        if configure:
            settings.update({"shelly": {"host": "127.0.0.1", "gen": fake.gen}})
        lights = LightService(settings, shelly=sh.ShellyController(settings, port=fake.port))
        engine = Engine(MockTransport(), Scoreboard())
        app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", lights=lights, sound=make_service(tmp_path / "snd"))
        made.append(lights)

        def client(host=LOCAL, admin=False):
            c = TestClient(app, client=host)
            c.__enter__()
            clients.append(c)
            if admin:
                assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
            return c
        return client, lights, fake
    clients = []
    yield make
    for c in clients:
        c.__exit__(None, None, None)
    for lt in made:
        lt.close()


def test_roles(rig):
    client, lights, f = rig()
    viewer, op, admin = client(OTHER), client(), client(admin=True)
    assert viewer.post("/api/light/hall", json={"on": True}).status_code == 401
    assert viewer.post("/api/light/hall/test").status_code == 401
    assert op.post("/api/light/hall/test").status_code == 401
    assert op.put("/api/light/config", json={"shelly": {"host": "192.168.1.9"}}).status_code == 401
    assert op.put("/api/light/config", json={"shelly": {"password": "x"}}).status_code == 401
    assert lights.shelly.has_password() is False
    assert op.post("/api/light/hall", json={"on": True}).json()["state"] == "on" and f.state == [True]
    assert admin.post("/api/light/hall", json={"on": False}).json()["state"] == "off"
    assert op.post("/api/light/hall", json={"on": "yes"}).status_code == 422       # a real boolean only
    assert op.post("/api/light/hall", json={}).status_code == 422


def test_status_carries_the_shelly_and_the_hall_button_works_without_daslight(rig):
    client, lights, f = rig()
    op = client()
    s = op.get("/api/light/status").json()
    assert s["connection"] == "unconfigured" and s["shelly"]["state"] == "off" and s["shelly"]["configured"] is True
    assert op.post("/api/light/hall", json={"on": True}).status_code == 200
    assert op.get("/api/light/status").json()["shelly"]["state"] == "on"           # the switch refreshed the cache
    assert "password" not in json.dumps(s)


def test_unconfigured_and_unreachable_answers(rig, fakes):
    client, lights, f = rig(configure=False)
    op, admin = client(), client(admin=True)
    r = op.post("/api/light/hall", json={"on": True})
    assert r.status_code == 409 and r.json()["detail"] == {"code": "shelly_unconfigured", "message": "Shelly nicht eingerichtet"}
    assert op.get("/api/light/status").json()["shelly"]["state"] == "unconfigured"
    assert admin.post("/api/light/hall/test").status_code == 409
    assert f.count() == 0
    assert admin.put("/api/light/config", json={"shelly": {"host": "127.0.0.1"}}).status_code == 200
    f.drop_next = 99
    r = op.post("/api/light/hall", json={"on": True})
    assert r.status_code == 503 and r.json()["detail"] == {"code": "shelly_unreachable", "message": "Shelly nicht erreichbar"}
    t = admin.post("/api/light/hall/test").json()
    assert t["ok"] is False and t["state"] == "unreachable" and t["code"] == "unreachable"


def test_the_test_button_reads_and_switches_nothing(rig):
    client, lights, f = rig()
    admin = client(admin=True)
    t = admin.post("/api/light/hall/test").json()
    assert t["ok"] is True and t["state"] == "off" and f.state == [False]
    assert all("Set" not in r["path"] and "turn" not in r["path"] for r in f.requests)
    f.state[0] = True
    assert admin.post("/api/light/hall/test").json()["state"] == "on"               # always a fresh read, not the cache


def test_test_reports_a_wrong_password(rig, fakes):
    f = fakes(gen=2, password="geheim")
    client, lights, _ = rig(fake=f)
    admin = client(admin=True)
    t = admin.post("/api/light/hall/test").json()
    assert t["ok"] is False and t["code"] == "auth"
    assert admin.put("/api/light/config", json={"shelly": {"password": "geheim"}}).status_code == 200
    assert admin.post("/api/light/hall/test").json()["ok"] is True


def test_config_validation(rig):
    client, lights, f = rig(configure=False)
    admin = client(admin=True)
    for bad in ("http://192.168.1.5", "192.168.1.5/relay/0", "192.168.1.5:80", "8.8.8.8", "a b", "user@host"):
        r = admin.put("/api/light/config", json={"shelly": {"host": bad}})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_host", bad
    for body in ({"gen": 3}, {"gen": 0}, {"gen": 1.5}, {"gen": "2"}, {"channel": 4}, {"channel": -1}, {"channel": True},
                 {"password": "x" * 65}, {"unknown": 1}, {"host": 5}):
        assert admin.put("/api/light/config", json={"shelly": body}).status_code == 422, body
    for pw in ("tab\tx", "new\nline", "ümlaut", "\x00"):
        r = admin.put("/api/light/config", json={"shelly": {"password": pw}})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_password", repr(pw)
    assert admin.put("/api/light/config", json={"shelly": None}).status_code == 400
    assert admin.put("/api/light/config", json={"shelly": {"host": "192.168.1.5", "password": "no\tgood"}}).status_code == 422
    assert admin.get("/api/light/config").json()["shelly"]["host"] is None             # a refused request changes nothing
    r = admin.put("/api/light/config", json={"shelly": {"host": "192.168.1.40", "gen": 1, "channel": 3}})
    assert r.status_code == 200 and r.json()["shelly"] == {"host": "192.168.1.40", "gen": 1, "channel": 3, "password_set": False}
    r = admin.put("/api/light/config", json={"shelly": {"host": ""}})
    assert r.json()["shelly"]["host"] is None and r.json()["shelly"]["gen"] == 1


def test_the_password_is_a_secret(rig, tmp_path, caplog):
    client, lights, f = rig()
    admin = client(admin=True)
    secret = "Sup3r-Geheim!"
    with caplog.at_level(logging.DEBUG):
        r = admin.put("/api/light/config", json={"shelly": {"password": secret}})
        assert r.status_code == 200 and r.json()["shelly"]["password_set"] is True
        for resp in (r, admin.get("/api/light/config"), admin.get("/api/light/status"), admin.get("/api/admin/state"),
                     admin.post("/api/light/hall/test"), admin.post("/api/light/hall", json={"on": True})):
            assert secret not in resp.text
        assert admin.get("/api/light/config").json()["shelly"]["password_set"] is True
    assert secret not in caplog.text
    data = tmp_path / "data"
    assert secret not in (data / "lights-settings.json").read_text()                    # not in the settings file ...
    assert json.loads((data / "config.json").read_text())["shelly_pass"] == secret      # ... but with the other secrets
    # backup: left out by default, in with secrets=1; the lights settings never hold it
    z = zipfile.ZipFile(io.BytesIO(admin.get("/api/backup").content))
    assert all(secret not in z.read(n).decode("utf-8", "ignore") for n in z.namelist() if n.endswith(".json"))
    z = zipfile.ZipFile(io.BytesIO(admin.get("/api/backup?secrets=1&confirm=export-secrets").content))
    assert json.loads(z.read("config.json"))["shelly_pass"] == secret
    assert secret not in z.read("lights-settings.json").decode()
    # an empty field keeps it, "" clears it
    assert admin.put("/api/light/config", json={"shelly": {"channel": 0}}).json()["shelly"]["password_set"] is True
    assert admin.put("/api/light/config", json={"shelly": {"password": ""}}).json()["shelly"]["password_set"] is False
    assert "shelly_pass" not in json.loads((data / "config.json").read_text())


def test_a_token_cannot_read_the_password(rig):
    client, lights, f = rig()
    admin = client(admin=True)
    admin.put("/api/light/config", json={"shelly": {"password": "tok-secret"}})
    tok = admin.post("/api/admin/tokens", json={"name": "ci"})
    assert tok.status_code == 200, tok.text
    raw = tok.json()["token"]
    api = client(OTHER)
    h = {"Authorization": f"Bearer {raw}"}
    for path in ("/api/light/config", "/api/light/status", "/api/admin/state"):
        r = api.get(path, headers=h)
        assert r.status_code == 200 and "tok-secret" not in r.text, path
    r = api.get("/api/backup?secrets=1&confirm=export-secrets", headers=h)
    assert r.status_code == 403                                                          # tokens never export secrets


def test_the_restore_keeps_or_takes_the_password_like_any_secret(rig):
    client, lights, f = rig()
    admin = client(admin=True)
    admin.put("/api/light/config", json={"shelly": {"password": "alt-pass"}})
    bundle = admin.get("/api/backup?secrets=1&confirm=export-secrets").content
    admin.put("/api/light/config", json={"shelly": {"password": "neu-pass"}})
    r = admin.post("/api/restore", content=bundle, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    assert lights.shelly.store.get("shelly_pass") == "neu-pass"                          # no secrets=1: the current one stays
    r = admin.post("/api/restore?secrets=1&confirm=export-secrets", content=bundle, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    assert lights.shelly.store.get("shelly_pass") == "alt-pass"


def test_a_slow_relay_blocks_neither_the_board_nor_the_light_worker(rig, fakes):
    f = fakes(delay=1.5)
    client, lights, _ = rig(fake=f)
    op = client()
    t = threading.Thread(target=lambda: op.post("/api/light/hall", json={"on": True}))
    t.start()
    time.sleep(0.2)
    t0 = time.monotonic()
    assert op.get("/api/state").status_code == 200
    with pytest.raises(Exception) as e:                                                  # Daslight is not set up: refused at once
        lights.call("all_off", timeout=1.0)
    assert getattr(e.value, "code", "") == "offline"
    assert time.monotonic() - t0 < 1.0
    t.join(5)


# ---- security and robustness --------------------------------------------------------------
def token_client(client, admin):
    tok = admin.post("/api/admin/tokens", json={"name": "ci"})
    assert tok.status_code == 200, tok.text
    api = client(OTHER)
    api.headers.update({"Authorization": f"Bearer {tok.json()['token']}"})
    return api


def test_a_token_cannot_move_the_host_or_gen_while_a_password_is_set(rig):
    """A token may not redirect the relay (and with it the password) to another device: host and gen need the PIN session
    while a password is set. Without a password a token may set them."""
    client, lights, f = rig()
    admin = client(admin=True)
    api = token_client(client, admin)
    assert api.put("/api/light/config", json={"shelly": {"host": "192.168.1.77", "gen": 1}}).status_code == 200
    assert admin.put("/api/light/config", json={"shelly": {"host": "127.0.0.1", "gen": 2, "password": "geheim"}}).status_code == 200
    for body in ({"host": "192.168.1.66"}, {"gen": 1}, {"host": "192.168.1.66", "password": "neu"}, {"host": ""}):
        r = api.put("/api/light/config", json={"shelly": body})
        assert r.status_code == 403 and r.json()["detail"]["code"] == "shelly_needs_session", body
    cur = admin.get("/api/light/config").json()["shelly"]
    assert (cur["host"], cur["gen"], cur["password_set"]) == ("127.0.0.1", 2, True)
    assert lights.shelly.store.get("shelly_pass") == "geheim"
    # what does not move the relay stays allowed: the same host and gen again, the channel, a new password
    assert api.put("/api/light/config", json={"shelly": {"host": "127.0.0.1", "gen": 2, "channel": 0}}).status_code == 200
    assert api.put("/api/light/config", json={"shelly": {"password": "anders"}}).json()["shelly"]["password_set"] is True


def test_a_host_change_clears_the_password(rig, tmp_path):
    client, lights, f = rig()
    admin = client(admin=True)
    admin.put("/api/light/config", json={"shelly": {"password": "geheim"}})
    r = admin.put("/api/light/config", json={"shelly": {"host": "192.168.1.66"}})
    assert r.status_code == 200 and r.json()["shelly"]["password_set"] is False
    assert "shelly_pass" not in json.loads((tmp_path / "data" / "config.json").read_text())
    r = admin.put("/api/light/config", json={"shelly": {"host": "127.0.0.1", "password": "neu"}})   # both in one save
    assert r.json()["shelly"]["password_set"] is True and lights.shelly.store.get("shelly_pass") == "neu"
    r = admin.put("/api/light/config", json={"shelly": {"host": "127.0.0.1", "gen": 1}})            # same host: kept
    assert r.json()["shelly"]["password_set"] is True


def test_a_token_restore_cannot_move_the_host_while_a_password_is_set(rig):
    client, lights, f = rig()
    admin = client(admin=True)
    bundle = admin.get("/api/backup").content                                        # host 127.0.0.1, gen 2
    admin.put("/api/light/config", json={"shelly": {"host": "192.168.1.66", "gen": 1, "password": "geheim"}})
    api = token_client(client, admin)
    r = api.post("/api/restore", content=bundle, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    sh_now = admin.get("/api/light/config").json()["shelly"]
    assert (sh_now["host"], sh_now["gen"], sh_now["password_set"]) == ("192.168.1.66", 1, True)
    # the PIN session may restore it; the host moves, so the password goes (it was not part of the restore)
    r = admin.post("/api/restore", content=bundle, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    sh_now = admin.get("/api/light/config").json()["shelly"]
    assert (sh_now["host"], sh_now["gen"], sh_now["password_set"]) == ("127.0.0.1", 2, False)


@pytest.mark.parametrize("challenge", [
    'Digest qop="auth", realm="r", nonce="n", algorithm=MD5',
    'Digest qop="auth", realm="r", nonce="n"',                       # no algorithm: MD5 by RFC
    'Digest realm="r", nonce="n", algorithm=SHA-256',                # no qop: the old RFC 2069 form
    'Basic realm="shelly"',
])
def test_gen2_answers_only_a_sha256_digest_and_never_sends_basic(fakes, challenge):
    f = fakes(gen=2, password="geheim", challenge=challenge)
    c = controller(f, password="geheim")
    assert c.status()["code"] == "auth"
    with pytest.raises(sh.ShellyError) as e:
        c.set(True)
    assert e.value.code == "auth" and f.state == [False]
    assert [r["scheme"] for r in f.requests] == [None, None]                       # one try each, no credentials sent


def test_gen2_with_a_password_never_sends_basic(fakes):
    f = fakes(gen=2, password="geheim")
    controller(f, password="geheim").set(True)
    assert [r["scheme"] for r in f.requests] == [None, "Digest"]


@pytest.mark.parametrize("host,want", [("0x7f000001", "127.0.0.1"), ("0x0a000001", "10.0.0.1"), ("0xc0.0xa8.0x01.0x05", "192.168.1.5")])
def test_numeric_ip_literals_are_normalised(host, want):
    assert sh.normalise_host(host) == want and sh.valid_shelly_host(host)


@pytest.mark.parametrize("host", ["0x08080808", "0x8.0x8.0x8.0x8", "134744072", "8.8.2056", "0x5db8d822", "127.1", "10.1",
                                  "192.168.010.5", "0x0", "0xffffffff"])
def test_numeric_ip_literals_outside_the_lan_are_refused(host):
    assert sh.normalise_host(host) is None and not sh.valid_shelly_host(host)


def test_the_api_stores_the_normalised_address_and_refuses_hex_public_ones(rig):
    client, lights, f = rig(configure=False)
    admin = client(admin=True)
    r = admin.put("/api/light/config", json={"shelly": {"host": "0x0a000001"}})
    assert r.status_code == 200 and r.json()["shelly"]["host"] == "10.0.0.1"
    for bad in ("0x08080808", "0x8.0x8.0x8.0x8"):
        r = admin.put("/api/light/config", json={"shelly": {"host": bad}})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_host", bad
    assert admin.get("/api/light/config").json()["shelly"]["host"] == "10.0.0.1"


def fake_dns(monkeypatch, answers, calls=None, delay=None):
    """socket.getaddrinfo for host names in ``answers`` (name -> list of IPv4); numeric hosts resolve as usual."""
    import socket
    real = socket.getaddrinfo

    def gai(host, port, *a, **kw):
        if host not in answers:
            return real(host, port, *a, **kw)
        if calls is not None:
            calls.append(host)
        if delay is not None:
            delay.wait(5)
        if answers[host] is None:
            raise socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided, or not known")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0)) for ip in answers[host]]
    monkeypatch.setattr(socket, "getaddrinfo", gai)


def no_connect_to(monkeypatch, seen):
    """Record (and refuse) every TCP connect that is not to 127.0.0.1."""
    import socket
    real_connect = socket.socket.connect
    real_create = socket.create_connection

    def connect(self, addr):
        if addr[0] != "127.0.0.1":
            seen.append(addr)
            raise ConnectionRefusedError("test: no network")
        return real_connect(self, addr)

    def create(addr, *a, **kw):
        if addr[0] != "127.0.0.1":
            seen.append(addr)
            raise ConnectionRefusedError("test: no network")
        return real_create(addr, *a, **kw)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "create_connection", create)


@pytest.mark.parametrize("answer", [["8.8.8.8"], ["10.0.0.5", "8.8.8.8"], ["0.0.0.0"]])
def test_a_name_that_resolves_outside_the_lan_is_never_contacted(fakes, monkeypatch, answer):
    f = fakes(gen=2, password="geheim")
    seen = []
    fake_dns(monkeypatch, {"shelly-halle": answer})
    no_connect_to(monkeypatch, seen)
    c = controller(f, password="geheim", host="shelly-halle")
    st = c.status()
    assert st["state"] == "unreachable" and st["code"] == "not_local"
    with pytest.raises(sh.ShellyError) as e:
        c.set(True)
    assert e.value.code == "not_local" and seen == [] and f.count() == 0


def test_a_name_on_the_lan_is_used_by_the_address_it_resolved_to(fakes, monkeypatch):
    f = fakes(gen=2, password="geheim")
    calls = []
    fake_dns(monkeypatch, {"shelly-halle": ["127.0.0.1"]}, calls)
    c = controller(f, password="geheim", host="shelly-halle")
    assert c.set(True)["state"] == "on" and f.state == [True]
    assert calls == ["shelly-halle"]                                                 # resolved once per operation


def test_no_retry_after_a_dns_error(fakes, monkeypatch):
    f = fakes()
    calls = []
    fake_dns(monkeypatch, {"shelly-halle": None}, calls)
    c = controller(f, host="shelly-halle")
    with pytest.raises(sh.ShellyError) as e:
        c.set(True)
    assert e.value.code == "unreachable" and calls == ["shelly-halle"]


def run_bounded(fn, limit=4.0):
    """fn() in a thread; returns (seconds, result or exception); fails if it did not end within ``limit``."""
    out = {}

    def go():
        t0 = time.monotonic()
        try:
            out["r"] = fn()
        except Exception as e:  # noqa: BLE001
            out["r"] = e
        out["t"] = time.monotonic() - t0
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(limit)
    assert not t.is_alive(), f"still running after {limit} s"
    return out["t"], out["r"]


def test_a_slow_dns_lookup_counts_against_the_deadline(fakes, monkeypatch):
    f = fakes()
    release = threading.Event()
    fake_dns(monkeypatch, {"shelly-halle": ["127.0.0.1"]}, delay=release)
    c = controller(f, host="shelly-halle")
    try:
        took, r = run_bounded(lambda: c.set(True))
    finally:
        release.set()
    assert isinstance(r, sh.ShellyError) and r.code == "unreachable" and took < sh.DEADLINE_S + 0.3


def test_the_deadline_covers_the_retry(fakes):
    f = fakes(delay=1.5)
    f.fail_next = 1                                       # 503 after 1.5 s; a full retry would end at 3 s
    c = controller(f)
    took, r = run_bounded(lambda: c.set(True))
    assert isinstance(r, sh.ShellyError) and r.code == "unreachable" and took < sh.DEADLINE_S + 0.3


def test_the_deadline_covers_the_digest_round_trip(fakes):
    f = fakes(gen=2, password="geheim", delay=1.5)        # challenge after 1.5 s, the answer after 3 s
    c = controller(f, password="geheim")
    took, r = run_bounded(lambda: c.set(True))
    assert isinstance(r, sh.ShellyError) and r.code == "unreachable" and took < sh.DEADLINE_S + 0.3


def test_a_trickling_relay_is_cut_at_the_deadline(fakes):
    f = fakes(trickle=0.2)                                # every byte within the socket timeout, the whole answer in 20 s
    c = controller(f)
    took, r = run_bounded(lambda: c.set(True))
    assert isinstance(r, sh.ShellyError) and r.code == "unreachable" and took < sh.DEADLINE_S + 0.3


def test_a_busy_relay_never_blocks_a_request_forever(fakes):
    f = fakes()
    c = controller(f)
    assert c._io.acquire(timeout=1)                       # a request in flight that never ends
    try:
        took, r = run_bounded(lambda: c.set(True))
        assert isinstance(r, sh.ShellyError) and r.code == "busy" and r.status == 503 and took < sh.DEADLINE_S + 0.3
        took, r = run_bounded(c.status)
        assert r["state"] == "unreachable" and r["code"] == "busy" and took < sh.DEADLINE_S + 0.3
    finally:
        c._io.release()
    assert c.status()["state"] == "off"                   # the busy answer was not cached


def test_password_and_settings_are_saved_together_settings_fail(rig, monkeypatch, tmp_path):
    from stadionuhr.lights import settings as lsettings
    client, lights, f = rig()
    admin = client(admin=True)
    admin.put("/api/light/config", json={"shelly": {"password": "alt"}})
    before_file = (tmp_path / "data" / "lights-settings.json").read_text()

    def boom(path, obj):
        raise OSError("disk full")
    monkeypatch.setattr(lsettings, "atomic_write_json", boom)
    r = admin.put("/api/light/config", json={"shelly": {"channel": 1, "password": "neu"}})
    assert r.status_code == 500 and r.json()["detail"]["code"] == "write_failed"
    monkeypatch.undo()
    assert lights.settings.get()["shelly"]["channel"] == 0                             # memory as before ...
    assert (tmp_path / "data" / "lights-settings.json").read_text() == before_file      # ... and the file
    assert lights.shelly.store.get("shelly_pass") == "alt"                               # the password as before
    assert json.loads((tmp_path / "data" / "config.json").read_text())["shelly_pass"] == "alt"


def test_password_and_settings_are_saved_together_password_fails(rig, monkeypatch, tmp_path):
    from stadionuhr import config as cfgmod
    client, lights, f = rig()
    admin = client(admin=True)
    admin.put("/api/light/config", json={"shelly": {"password": "alt"}})
    real = cfgmod.atomic_write_json

    def boom(path, obj):
        if path.name == "config.json":
            raise OSError("disk full")
        return real(path, obj)
    monkeypatch.setattr(cfgmod, "atomic_write_json", boom)
    r = admin.put("/api/light/config", json={"shelly": {"host": "192.168.1.66", "password": "neu"}})
    assert r.status_code == 500 and r.json()["detail"]["code"] == "write_failed"
    monkeypatch.undo()
    assert lights.settings.get()["shelly"]["host"] == "127.0.0.1"
    assert json.loads((tmp_path / "data" / "lights-settings.json").read_text())["shelly"]["host"] == "127.0.0.1"
    assert lights.shelly.store.get("shelly_pass") == "alt"
    assert json.loads((tmp_path / "data" / "config.json").read_text())["shelly_pass"] == "alt"


@pytest.mark.parametrize("gen", [1, 2])
def test_a_non_latin1_password_never_raises(fakes, gen):
    pw = "pässwört€中"                          # not Latin-1: a hand-edited config.json, an old restore
    f = fakes(gen=gen, password=pw)
    c = controller(f)
    c.store.set(sh.SECRET_KEY, pw)
    assert c.status(fresh=True)["state"] == "off"         # UTF-8 on the wire, like the device
    assert c.set(True)["state"] == "on"
    c.store.set(sh.SECRET_KEY, "€-falsch")
    assert c.status(fresh=True)["code"] == "auth"         # a wrong one is a refused login, not a crash


def test_the_api_refuses_a_non_ascii_password_clearly(rig):
    client, lights, f = rig()
    admin = client(admin=True)
    r = admin.put("/api/light/config", json={"shelly": {"password": "pässwört€"}})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_password" and "ASCII" in r.json()["detail"]["message"]
    assert lights.shelly.has_password() is False


# ---- review follow-ups (aee5d40) ---------------------------------------------------------------------------------------
def test_a_failed_restore_that_moved_the_host_brings_the_password_back(rig, monkeypatch):
    """A PIN restore moves the host (the password goes), then a later step fails: the rollback brings back the host and
    the password together, and only then says rolled_back."""
    from stadionuhr import backup as bk
    client, lights, f = rig()
    admin = client(admin=True)
    bundle = admin.get("/api/backup").content                                        # host 127.0.0.1
    admin.put("/api/light/config", json={"shelly": {"host": "192.168.1.66", "password": "geheim"}})
    real = bk.Restorer.apply_teams

    def boom(self):
        if not self.rollback:
            raise RuntimeError("teams broke")
        return real(self)
    monkeypatch.setattr(bk.Restorer, "apply_teams", boom)
    r = admin.post("/api/restore", content=bundle, headers={"Content-Type": "application/zip"})
    assert r.status_code == 500 and r.json()["detail"]["rolled_back"] is True, r.text
    sh_now = admin.get("/api/light/config").json()["shelly"]
    assert (sh_now["host"], sh_now["password_set"]) == ("192.168.1.66", True)
    assert lights.shelly.store.get("shelly_pass") == "geheim"


@pytest.mark.parametrize("shelly", [{"password": "x" * 65 + "SECRETMARK"}, {"password": ["SECRETMARK"]},
                                    {"password": {"v": "SECRETMARK"}}, {"pasword": "SECRETMARK"},
                                    {"host": "SECRETMARK" * 30, "password": "SECRETMARK"}])
def test_a_refused_config_never_echoes_the_input(rig, shelly):
    client, lights, f = rig()
    admin = client(admin=True)
    r = admin.put("/api/light/config", json={"shelly": shelly})
    assert r.status_code == 422 and "SECRETMARK" not in r.text, r.text
    assert isinstance(r.json()["detail"], list) and r.json()["detail"][0]["loc"][:2] == ["body", "shelly"]
    assert lights.shelly.has_password() is False


def test_a_config_body_that_is_no_json_object_is_refused_without_echo(rig):
    client, lights, f = rig()
    admin = client(admin=True)
    for raw in (b'{"shelly": {"password": "SECRETMARK"', b'["SECRETMARK"]', b'"SECRETMARK"'):
        r = admin.put("/api/light/config", content=raw, headers={"Content-Type": "application/json"})
        assert r.status_code == 422 and "SECRETMARK" not in r.text, (raw, r.text)


@pytest.mark.parametrize("host", ["0xa", "0.0.0.10", "240.0.0.1", "198.18.0.5", "192.0.2.10", "198.51.100.7", "203.0.113.9",
                                  "100.64.0.1", "192.0.0.8", "255.255.255.255", "0.1.2.3"])
def test_only_rfc1918_link_local_and_loopback_count_as_the_lan(host):
    assert sh.normalise_host(host) is None and not sh.valid_shelly_host(host)


@pytest.mark.parametrize("host", ["10.0.0.1", "172.16.0.1", "172.31.255.254", "192.168.1.40", "169.254.12.7", "127.0.0.1"])
def test_the_lan_ranges_still_pass(host):
    assert sh.normalise_host(host) == host
