"""The hall light's webhook: the
Shelly calls the StadionUhr on every change of its relay. Accepted only from the stored Shelly address with the secret of
the URL (made in Admin > Licht, shown once, rotatable), never trusting a forwarding header, rate limited, the body only a
hint: the status is read again from the relay with the hardened client. The panels see it with the next state push; while
webhooks arrive the page polls stop reaching the relay. "Testen" only reads. No network beyond 127.0.0.1."""
import io
import json
import logging
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from shelly_fakes import FakeShelly
from sound_fakes import make_service

from stadionuhr import backup as backup_mod
from stadionuhr.auth import redact_override
from stadionuhr.engine import Engine
from stadionuhr.lights import hallhook
from stadionuhr.lights import shelly as sh
from stadionuhr.lights.service import LightService
from stadionuhr.lights.settings import LightSettings
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

SHELLY = ("127.0.0.1", 41000)      # the Shelly's own address (the fake listens on 127.0.0.1)
OTHER = ("192.168.9.9", 5000)
LOCAL = ("127.0.0.1", 5000)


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


@pytest.fixture
def rig(tmp_path, fakes):
    made, clients = [], []

    def make(gen=2, host="127.0.0.1", configure=True, hook_clock=time.monotonic):
        fake = fakes(gen=gen)
        settings = LightSettings(tmp_path / "data")
        if configure:
            settings.update({"shelly": {"host": host, "gen": fake.gen}})
        lights = LightService(settings, shelly=sh.ShellyController(settings, port=fake.port),
                             hook_clock=hook_clock)
        engine = Engine(MockTransport(), Scoreboard())
        app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", lights=lights,
                         sound=make_service(tmp_path / "snd"))
        made.append(lights)

        def client(peer=LOCAL, admin=False):
            c = TestClient(app, client=peer)
            c.__enter__()
            clients.append(c)
            if admin:
                assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
            return c
        return client, lights, fake, engine
    yield make
    for c in clients:
        c.__exit__(None, None, None)
    for lt in made:
        lt.close()


def wait_for(cond, limit=4.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


def new_hook(admin) -> str:
    r = admin.post("/api/light/hall/webhook")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["url"].endswith(body["path"]) and body["path"].startswith("/api/light/hall/hook/")
    return body["path"]


# ---- who may call it -----------------------------------------------------------------------------------------------------
def test_accepted_only_from_the_shelly_with_the_right_secret(rig):
    client, lights, f, _ = rig()
    admin = client(admin=True)
    path = new_hook(admin)
    shelly, other = client(SHELLY), client(OTHER)
    assert shelly.get(path).status_code == 202
    assert shelly.post(path, json={"output": True}).status_code == 202                 # Gen2+ may POST, the body is ignored
    r = other.get(path)                                                                # the right secret from another address
    assert r.status_code == 403 and r.json()["detail"]["code"] == "hook_refused"
    assert shelly.get(path[:-1] + ("A" if path[-1] != "A" else "B")).status_code == 403     # a wrong secret
    assert shelly.get("/api/light/hall/hook/").status_code in (403, 404, 405)          # missing
    assert shelly.get("/api/light/hall/hook").status_code in (403, 404, 405)
    assert shelly.get("/api/light/hall/hook/" + "x" * 500).status_code == 403          # nonsense
    assert other.get(path, headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 403
    # a forwarding header is never trusted, also from the Shelly's own address (uvicorn rewrites the peer from it on loopback)
    for hdr in ("X-Forwarded-For", "Forwarded", "X-Real-IP"):
        assert shelly.get(path, headers={hdr: "127.0.0.1"}).status_code == 403, hdr


def test_refused_without_a_secret_or_with_a_host_name(rig):
    client, lights, f, _ = rig()
    shelly = client(SHELLY)
    assert shelly.get("/api/light/hall/hook/" + "a" * 43).status_code == 403         # no webhook made yet
    client2, lights2, f2, _ = rig(host="localhost")                                    # a name: the peer cannot be compared
    admin2 = client2(admin=True)
    path = new_hook(admin2)
    assert client2(SHELLY).get(path).status_code == 403


def test_peer_address_compare_is_normalised():
    assert hallhook.peer_ip("::ffff:192.168.1.40") == "192.168.1.40"
    assert hallhook.peer_ip("192.168.1.40") == "192.168.1.40"
    assert hallhook.peer_ip("fe80::1") is None and hallhook.peer_ip("testclient") is None and hallhook.peer_ip(None) is None


def test_rotating_makes_the_old_url_useless_and_delete_turns_it_off(rig):
    client, lights, f, _ = rig()
    admin, shelly = client(admin=True), client(SHELLY)
    old = new_hook(admin)
    new = new_hook(admin)
    assert old != new
    assert shelly.get(old).status_code == 403 and shelly.get(new).status_code == 202
    assert admin.get("/api/light/config").json()["hall_hook"]["set"] is True
    assert admin.delete("/api/light/hall/webhook").status_code == 200
    assert shelly.get(new).status_code == 403
    assert admin.get("/api/light/config").json()["hall_hook"]["set"] is False


def test_only_the_admin_makes_a_webhook(rig):
    client, lights, f, _ = rig()
    op, viewer = client(), client(OTHER)
    assert op.post("/api/light/hall/webhook").status_code == 401
    assert viewer.post("/api/light/hall/webhook").status_code == 401
    assert op.delete("/api/light/hall/webhook").status_code == 401


def test_a_flood_is_limited_and_the_relay_is_read_only_a_few_times(rig):
    client, lights, f, _ = rig(hook_clock=lambda: 0.0)         # frozen: the buckets never refill
    path = new_hook(client(admin=True))
    shelly = client(SHELLY)
    codes = [shelly.get(path).status_code for _ in range(40)]
    assert codes[0] == 202 and 429 in codes and codes.count(202) <= hallhook.OK_BURST + 2
    time.sleep(0.3)
    wait_for(lambda: not lights.hall_hook.busy())
    assert f.count("/rpc/Switch.GetStatus") <= codes.count(202) + 3                # coalesced: the flood adds a trailing read or two
    assert f.count("/rpc/Switch.Set") == 0                                          # a webhook never switches
    # refused calls are limited too (a guessing loop gets 429 and costs nothing)
    other = client(OTHER)
    bad = [other.get(path).status_code for _ in range(40)]
    assert bad[0] == 403 and 429 in bad


def test_the_last_webhook_of_a_burst_over_the_limit_is_still_read(rig):
    """Six toggles 0.15 s apart with no accepted-call tokens left: every answer is 429, yet the cached state ends equal
    to the relay's final state (the trailing re-read of the last webhook)."""
    client, lights, f, _ = rig(hook_clock=lambda: 0.0)         # frozen: the buckets never refill
    path = new_hook(client(admin=True))
    shelly = client(SHELLY)
    lights.hall_hook._ok.tokens = 0.0
    codes = []
    for _ in range(6):
        f.state[0] = not f.state[0]
        codes.append(shelly.get(path).status_code)
    assert set(codes) == {429}
    final = "on" if f.state[0] else "off"
    assert wait_for(lambda: lights.shelly.peek()["state"] == final and not lights.hall_hook.busy())
    assert lights.shelly.hook_live() is True


def test_rotate_and_delete_end_the_live_state_at_once(rig):
    client, lights, f, _ = rig()
    admin, shelly = client(admin=True), client(SHELLY)
    path = new_hook(admin)
    assert shelly.get(path).status_code == 202 and wait_for(lambda: not lights.hall_hook.busy())
    assert lights.shelly.hook_live() is True
    new_hook(admin)                                             # rotate
    assert lights.shelly.hook_live() is False and lights.shelly.hook_age() is None
    path = new_hook(admin)
    assert client(SHELLY).get(path).status_code == 202 and lights.shelly.hook_live() is True
    assert admin.delete("/api/light/hall/webhook").status_code == 200
    assert lights.shelly.hook_live() is False
    assert admin.get("/api/light/config").json()["hall_hook"]["live"] is False


def test_a_new_shelly_host_drops_the_webhook_secret(rig, fakes):
    client, lights, f, _ = rig()
    admin = client(admin=True)
    path = new_hook(admin)
    assert lights.hall_hook.configured()
    same = admin.put("/api/light/config", json={"shelly": {"channel": 0, "gen": f.gen}})     # no host move: it stays
    assert same.status_code == 200 and lights.hall_hook.configured()
    assert admin.put("/api/light/config", json={"shelly": {"host": "127.0.0.2"}}).status_code == 200
    assert lights.hall_hook.configured() is False
    assert admin.get("/api/light/config").json()["hall_hook"]["set"] is False
    assert client(SHELLY).get(path).status_code == 403


def test_the_secret_is_never_stored_or_logged(rig, tmp_path, caplog):
    client, lights, f, _ = rig()
    admin = client(admin=True)
    with caplog.at_level(logging.DEBUG):
        path = new_hook(admin)
        secret = path.rsplit("/", 1)[1]
        assert len(secret) >= 32                                                     # code-sized: the access log masks it
        client(OTHER).get(path)
        client(SHELLY).get(path)
        client(SHELLY).get(path[:-2] + "zz")
        for resp in (admin.get("/api/light/config"), admin.get("/api/light/status"), admin.get("/api/admin/state")):
            assert secret not in resp.text
    server_side = [r.getMessage() for r in caplog.records if not r.name.startswith("httpx")]   # httpx: the test's own client
    assert server_side and not any(secret in m for m in server_side)
    assert secret not in redact_override(f'127.0.0.1:41000 - "GET {path} HTTP/1.1" 202')   # uvicorn.access filter
    cfg = json.loads((tmp_path / "data" / "config.json").read_text())
    assert secret not in json.dumps(cfg) and len(cfg[hallhook.HOOK_KEY]) == 64          # only its hash
    assert secret not in (tmp_path / "data" / "lights-settings.json").read_text()
    # the hash is a secret section of the backup: out by default, in with secrets=1
    assert hallhook.HOOK_KEY in backup_mod.SECRET_TOP
    z = zipfile.ZipFile(io.BytesIO(admin.get("/api/backup").content))
    assert hallhook.HOOK_KEY not in json.loads(z.read("config.json"))
    bundle = admin.get("/api/backup?secrets=1&confirm=export-secrets").content
    assert json.loads(zipfile.ZipFile(io.BytesIO(bundle)).read("config.json"))[hallhook.HOOK_KEY] == cfg[hallhook.HOOK_KEY]
    r = admin.post("/api/restore?secrets=1&confirm=export-secrets", content=bundle, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    assert json.loads((tmp_path / "data" / "config.json").read_text())[hallhook.HOOK_KEY] == cfg[hallhook.HOOK_KEY]


def test_the_url_points_at_this_clock(rig):
    client, lights, f, _ = rig()
    r = client(admin=True).post("/api/light/hall/webhook").json()
    assert r["url"].startswith("http://") and "/api/light/hall/hook/" in r["url"]
    assert r["url"].split("/")[2].split(":")[0] == "127.0.0.1"                       # the address the Shelly reaches us on


def test_making_a_webhook_needs_a_shelly_address(rig):
    client, lights, f, _ = rig(configure=False)
    r = client(admin=True).post("/api/light/hall/webhook")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "shelly_unconfigured"


# ---- what it does: read the relay again, push, stop polling --------------------------------------------------------------
@pytest.mark.parametrize("gen", [1, 2])
def test_a_webhook_reads_the_relay_again_and_the_state_push_carries_it(rig, gen):
    client, lights, f, engine = rig(gen=gen)
    op, shelly = client(), client(SHELLY)
    path = new_hook(client(admin=True))
    assert op.get("/api/light/hall").json()["state"] == "off"
    assert engine.state()["hall_light"] == {"configured": True, "state": "off", "live": False}
    f.state[0] = True                                         # the wall switch: the relay changed, the cache says off
    reads = f.count()
    assert shelly.get(path, params={"state": "off"}).status_code == 202               # the body or query is only a hint
    assert wait_for(lambda: engine.state()["hall_light"]["state"] == "on")
    assert f.count() == reads + 1                                                       # one fresh read, nothing switched
    assert all("turn" not in r["path"] and "Set" not in r["path"] for r in f.requests)
    assert engine.state()["hall_light"] == {"configured": True, "state": "on", "live": True}
    assert op.get("/api/light/hall").json()["live"] is True


def test_the_websocket_push_reaches_the_panel(rig):
    client, lights, f, engine = rig()
    path = new_hook(client(admin=True))
    op, shelly = client(), client(SHELLY)
    with op.websocket_connect("/ws") as ws:
        first = ws.receive_json()
        assert first["type"] == "state" and first["state"]["hall_light"]["configured"] is True
        f.state[0] = True
        assert shelly.get(path).status_code == 202
        seen = None
        for _ in range(200):
            m = ws.receive_json()
            if m.get("type") == "state" and m["state"]["hall_light"]["state"] == "on":
                seen = m["state"]["hall_light"]
                break
        assert seen == {"configured": True, "state": "on", "live": True}


def test_a_failed_reread_shows_unreachable(rig):
    client, lights, f, engine = rig()
    path = new_hook(client(admin=True))
    f.drop_next = 99
    assert client(SHELLY).get(path).status_code == 202
    assert wait_for(lambda: engine.state()["hall_light"]["state"] == "unreachable")


def test_polling_stops_while_webhooks_arrive(rig):
    client, lights, f, _ = rig()
    path = new_hook(client(admin=True))
    op = client()
    op.get("/api/light/status")
    assert client(SHELLY).get(path).status_code == 202
    assert wait_for(lambda: not lights.hall_hook.busy())
    n = f.count()
    sh_cache_wait = sh.STATUS_TTL_S + 0.2
    time.sleep(sh_cache_wait)                                  # past the normal 3 s cache: without webhooks this reads again
    for _ in range(5):
        op.get("/api/light/status")
        op.get("/api/light/hall")
    assert f.count() == n                                      # the relay reports its changes itself


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_controller_ttl_with_and_without_webhooks(fakes):
    assert sh.HOOK_TTL_S >= 60 and sh.HOOK_LIVE_S >= 10 * 60                             # "not at all" in practice
    f = fakes(gen=2)
    clock = Clock()
    settings = LightSettings(None)
    settings.update({"shelly": {"host": "127.0.0.1", "gen": 2}})
    c = sh.ShellyController(settings, port=f.port, clock=clock)
    assert c.peek() == {"configured": True, "state": "unknown", "live": False}           # nothing read yet: no I/O in peek
    assert f.count() == 0
    c.status()
    clock.t += sh.STATUS_TTL_S + 0.1
    c.status()
    assert f.count() == 2                                                                 # no webhook: the 3 s cache
    c.hook_seen()
    c.status(fresh=True)
    n = f.count()
    clock.t += sh.HOOK_TTL_S - 1
    c.status()
    assert f.count() == n and c.hook_live()                                               # webhooks: no poll
    clock.t += 2
    c.status()
    assert f.count() == n + 1                                                             # the rare safety read
    clock.t += sh.HOOK_LIVE_S
    assert not c.hook_live()                                                              # no webhook for long: poll again
    c.status()
    clock.t += sh.STATUS_TTL_S + 0.1
    c.status()
    assert f.count() == n + 3
    # a new address forgets the webhook (another device)
    c.hook_seen()
    with c.exclusive():
        c.commit(lambda: settings.update({"shelly": {"host": "127.0.0.2"}}))
    assert not c.hook_live() and c.peek()["state"] == "unknown"


def test_peek_without_a_shelly():
    c = sh.ShellyController(LightSettings(None))
    assert c.peek() == {"configured": False, "state": "unconfigured", "live": False}


# ---- "Testen" only reads ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("gen", [1, 2])
def test_testen_never_switches(rig, gen):
    client, lights, f, _ = rig(gen=gen)
    admin = client(admin=True)
    for on in (False, True, False):
        f.state[0] = on
        r = admin.post("/api/light/hall/test").json()
        assert r["ok"] is True and r["state"] == ("on" if on else "off") and f.state[0] is on
    assert all("turn" not in r["path"] and "Set" not in r["path"] for r in f.requests)
