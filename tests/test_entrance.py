"""The pregame Einlauf (docs/SPEC.md 4.11): POST /api/pregame/entrance runs hall light off (the Shelly), the Einlauf song and
the Einlauf light scene; /stop ends it. Real engine, light worker and loopback simulator, in-process sound service with a fake
player and a strict fake Shelly (no network beyond 127.0.0.1, no real sound)."""
import copy
import time

import pytest
from fastapi.testclient import TestClient
from shelly_fakes import FakeShelly
from sound_fakes import board, make_service, tile

from stadionuhr.engine import Engine
from stadionuhr.lights.service import LightService
from stadionuhr.lights.shelly import ShellyController
from stadionuhr.lights.settings import LightSettings
from stadionuhr.server import create_app
from stadionuhr.sound.entrance import find_tile
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)


@pytest.fixture
def rig(tmp_path):
    def make(song_label="Valhalla Calling", lights_online=True, hall=True):
        svc = make_service(tmp_path / "snd")
        tiles = [tile("calling", svc.ids["a"], label=song_label, kind="song"), tile("other", svc.ids["b"], label="Anderes", kind="song")]
        svc.put_board(board(tiles))
        settings = LightSettings(tmp_path / "data")
        fake = FakeShelly(on=True)                       # the hall is lit before the Einlauf
        shellies.append(fake)
        if hall:
            settings.update({"shelly": {"host": "127.0.0.1", "gen": 2}})
        shelly = ShellyController(settings, port=fake.port)
        lights = LightService.with_simulator(settings, shelly=shelly) if lights_online else LightService(settings, shelly=shelly)
        lights.fake_shelly = fake
        engine = Engine(MockTransport(), Scoreboard())
        app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", lights=lights, sound=svc)
        made.append(lights)

        def client(host=LOCAL, admin=False):
            c = TestClient(app, client=host)
            c.__enter__()
            clients.append(c)
            if admin:
                assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
            return c
        if lights_online:
            c = client()
            deadline = time.monotonic() + 5
            while c.get("/api/light/status").json()["connection"] != "online" and time.monotonic() < deadline:
                time.sleep(0.05)
            assert c.get("/api/light/status").json()["connection"] == "online"
        return client, svc, lights, engine
    clients, made, shellies = [], [], []
    yield make
    for f in shellies:
        f.close()
    for c in clients:
        c.__exit__(None, None, None)
    for lt in made:
        lt.close()


def music_tile(svc):
    return svc.snapshot()["music"]["tile_id"]


def test_the_whole_einlauf_and_its_stop(rig):
    client, svc, lights, engine = rig()
    c = client()
    assert c.get("/api/state").json()["pregame"]["entrance"] is False
    r = c.post("/api/pregame/entrance")
    assert r.status_code == 200, r.text
    res = r.json()["entrance_result"]
    assert res["lights"] == {"ok": True, "scene": "on"} and res["hall"] == {"ok": True, "code": "off"}
    assert lights.fake_shelly.state == [False]
    assert res["song"]["ok"] is True and res["song"]["tile"] == "calling"
    assert sorted(lights.simulator.on_buttons()) == ["Valhalla Callin"]          # the Einlauf scene is on (the hall light is the Shelly's)
    assert music_tile(svc) == "calling"
    assert r.json()["pregame"]["entrance"] is True and c.get("/api/state").json()["pregame"]["entrance"] is True
    r = c.post("/api/pregame/entrance/stop")
    assert r.status_code == 200 and r.json()["pregame"]["entrance"] is False
    assert lights.simulator.on_buttons() == [] and lights.fake_shelly.state == [False]   # the hall light stays off, the scene is off
    assert music_tile(svc) is None


def test_refused_outside_the_pregame(rig):
    client, svc, lights, engine = rig()
    c = client()
    assert c.post("/api/pregame/begin").status_code == 200
    for path in ("/api/pregame/entrance", "/api/pregame/entrance/stop"):
        r = c.post(path)
        assert r.status_code == 409 and "pregame" in r.json()["detail"], path
    assert lights.fake_shelly.state == [True] and music_tile(svc) is None     # nothing was touched


def test_operator_only(rig):
    client, svc, lights, engine = rig()
    viewer = client(OTHER)
    for path in ("/api/pregame/entrance", "/api/pregame/entrance/stop"):
        assert viewer.post(path).status_code == 401, path
    assert lights.fake_shelly.state == [True] and music_tile(svc) is None


def test_the_flag_ends_with_the_pregame(rig):
    client, svc, lights, engine = rig()
    c = client()
    c.post("/api/pregame/entrance")
    assert c.get("/api/state").json()["pregame"]["entrance"] is True
    s = c.post("/api/pregame/begin").json()
    assert s["pregame"]["active"] is False and s["pregame"]["entrance"] is False


def test_missing_song_says_so_and_the_lights_still_run(rig):
    client, svc, lights, engine = rig(song_label="Ganz anderer Titel")
    r = client().post("/api/pregame/entrance")
    assert r.status_code == 200
    res = r.json()["entrance_result"]
    assert res["song"]["ok"] is False and res["song"]["code"] == "not_found" and "Valhalla Calling" in res["song"]["message"]
    assert res["lights"]["scene"] == "on" and res["hall"]["ok"] is True
    assert lights.simulator.on_buttons() == ["Valhalla Callin"] and music_tile(svc) is None


def test_lights_not_connected_is_silent(rig):
    client, svc, lights, engine = rig(lights_online=False)
    r = client().post("/api/pregame/entrance")
    assert r.status_code == 200
    res = r.json()["entrance_result"]
    assert res["lights"] == {"ok": False, "code": "offline"}                      # no message: not connected is a normal state
    assert res["hall"] == {"ok": True, "code": "off"} and lights.fake_shelly.state == [False]   # the Shelly does not need Daslight
    assert res["song"]["ok"] is True and music_tile(svc) == "calling"


def test_music_lock_refuses_the_song_not_the_lights(rig):
    client, svc, lights, engine = rig()
    c = client()
    svc.lock_music()                    # internal since issue #372 (no route sets it): the song is refused, the lights go on
    r = c.post("/api/pregame/entrance")
    assert r.status_code == 200
    res = r.json()["entrance_result"]
    assert res["song"]["ok"] is False and res["song"]["code"] == "locked"
    assert res["lights"]["scene"] == "on"
    assert music_tile(svc) is None and svc.snapshot()["locked"] is True


def test_the_configured_song_and_scene_are_used(rig):
    client, svc, lights, engine = rig()
    admin = client(admin=True)
    assert admin.put("/api/light/config", json={"entrance": {"song": "Anderes", "scene": "Warriors Call", "hall_off": False}}).status_code == 200
    n = lights.fake_shelly.count()
    res = admin.post("/api/pregame/entrance").json()["entrance_result"]
    assert res["song"]["tile"] == "other" and res["lights"] == {"ok": True, "scene": "on"}
    assert res["hall"] == {"ok": False, "code": "skipped"} and lights.fake_shelly.state == [True] and lights.fake_shelly.count() == n
    assert sorted(lights.simulator.on_buttons()) == ["Warriors Call"]


def test_hall_light_not_set_up_is_skipped_silently(rig):
    client, svc, lights, engine = rig(hall=False)
    r = client().post("/api/pregame/entrance")
    res = r.json()["entrance_result"]
    assert res["hall"] == {"ok": False, "code": "unconfigured"}                   # no message: the reason is only in the result
    assert res["lights"] == {"ok": True, "scene": "on"} and res["song"]["ok"] is True
    assert lights.fake_shelly.count() == 0 and r.json()["pregame"]["entrance"] is True


def test_an_unreachable_hall_light_never_stops_the_song_or_the_scene(rig):
    client, svc, lights, engine = rig()
    lights.fake_shelly.drop_next = 99
    r = client().post("/api/pregame/entrance")
    res = r.json()["entrance_result"]
    assert res["hall"] == {"ok": False, "code": "unreachable", "message": "Shelly nicht erreichbar"}
    assert res["lights"]["scene"] == "on" and res["song"]["ok"] is True and music_tile(svc) == "calling"
    assert r.json()["pregame"]["entrance"] is True


def test_the_stop_leaves_the_hall_light_alone(rig):
    client, svc, lights, engine = rig()
    c = client()
    c.post("/api/pregame/entrance")
    n = lights.fake_shelly.count()
    c.post("/api/pregame/entrance/stop")
    assert lights.fake_shelly.count() == n


def test_the_hall_light_is_no_daslight_role_any_more(rig):
    client, svc, lights, engine = rig()
    c = client()
    assert c.post("/api/light/press", json={"role": "hall_light", "on": False}).status_code == 422
    assert "hall_light" not in c.get("/api/light/config").json()["roles"]


def test_entrance_config_is_admin_only_and_validated(rig):
    client, *_ = rig()
    op, admin = client(), client(admin=True)
    assert op.put("/api/light/config", json={"entrance": {"hall_off": False}}).status_code == 401
    assert admin.get("/api/light/config").json()["entrance"] == {"song": "Valhalla Calling", "scene": "Valhalla Callin", "hall_off": True}
    assert admin.put("/api/light/config", json={"entrance": {"hall_off": "no"}}).status_code in (400, 422)
    assert admin.put("/api/light/config", json={"entrance": {"song": "x" * 81}}).status_code in (400, 422)
    assert admin.put("/api/light/config", json={"entrance": {"song": "Eisbär Hymne"}}).json()["entrance"] == \
        {"song": "Eisbär Hymne", "scene": "Valhalla Callin", "hall_off": True}


def test_find_tile_order():
    b = {"tiles": [{"id": "fx", "label": "Valhalla Calling Sirene", "sound_id": "s1", "kind": "effect"},
                   {"id": "t1", "label": "Einlauf", "sound_id": "s2", "kind": "song"},
                   {"id": "t2", "label": "VALHALLA-CALLING", "sound_id": "s3", "kind": "song"},
                   {"id": "none", "label": "Valhalla Calling", "sound_id": None, "kind": "song"}]}
    lib = {"sounds": [{"id": "s2", "name": "valhalla_calling.mp3", "title": "Valhalla Calling"}]}
    assert find_tile(b, lib, "Valhalla Calling")["id"] == "t2"                    # label first
    assert find_tile({"tiles": b["tiles"][:2]}, lib, "valhalla calling")["id"] == "t1"   # then a library sound's title
    assert find_tile({"tiles": b["tiles"][:1]}, {"sounds": []}, "Valhalla Calling")["id"] == "fx"   # then a label containing it
    assert find_tile(b, lib, "Unbekannt") is None and find_tile(b, lib, "  ") is None
    assert copy.deepcopy(b) == b


# ---- review findings: stop never silences someone else's song, the flag follows the song, double tap, races ----------------
def test_stop_leaves_a_song_the_operator_started_since(rig, monkeypatch):
    monkeypatch.setattr("stadionuhr.server.ENTRANCE_GRACE_S", 0.0)
    client, svc, lights, engine = rig()
    c = client()
    c.post("/api/pregame/entrance")
    assert c.post("/api/sound/play", json={"tile_id": "other"}).status_code == 200
    assert music_tile(svc) == "other"
    assert c.get("/api/state").json()["pregame"]["entrance"] is False       # another song replaced it: not running any more
    c.post("/api/pregame/entrance/stop")
    assert music_tile(svc) == "other"


def test_the_running_flag_clears_when_the_song_ends(rig, monkeypatch):
    monkeypatch.setattr("stadionuhr.server.ENTRANCE_GRACE_S", 0.0)
    client, svc, lights, engine = rig()
    c = client()
    c.post("/api/pregame/entrance")
    assert c.get("/api/state").json()["pregame"]["entrance"] is True
    svc.fake_player.advance(60_000)
    svc.tick()
    assert music_tile(svc) is None
    assert c.get("/api/state").json()["pregame"]["entrance"] is False


def test_a_second_start_is_a_no_op_and_never_restarts_the_song(rig):
    client, svc, lights, engine = rig()
    c = client()
    first = c.post("/api/pregame/entrance").json()
    started = len(svc.fake_player.started())
    second = c.post("/api/pregame/entrance")
    assert second.status_code == 200 and "entrance_result" not in second.json() and second.json()["pregame"]["entrance"] is True
    assert "entrance_result" in first and len(svc.fake_player.started()) == started


def test_nothing_ran_means_not_running_and_the_reasons_come_back(rig):
    client, svc, lights, engine = rig(song_label="Ganz anderer Titel", lights_online=False, hall=False)
    r = client().post("/api/pregame/entrance").json()
    assert r["pregame"]["entrance"] is False
    assert r["entrance_result"]["song"]["code"] == "not_found" and r["entrance_result"]["lights"]["code"] == "offline"


def test_stop_does_not_wait_for_a_start_in_flight_and_that_start_undoes_itself(rig):
    import threading
    client, svc, lights, engine = rig()
    c1, c2 = client(), client()
    real, inside, release = lights.call, threading.Event(), threading.Event()

    def slow(op, *a, **kw):
        if op == "entrance" and not kw.get("stop"):
            inside.set()
            assert release.wait(10)
        return real(op, *a, **kw)
    lights.call = slow
    out = {}
    t = threading.Thread(target=lambda: out.update(r=c1.post("/api/pregame/entrance")))
    t.start()
    assert inside.wait(5)
    t0 = time.monotonic()
    assert c2.post("/api/pregame/entrance/stop").status_code == 200
    assert time.monotonic() - t0 < 2                                   # not blocked behind the start's light call
    release.set()
    t.join(10)
    assert out["r"].status_code == 200 and out["r"].json()["pregame"]["entrance"] is False
    assert music_tile(svc) is None and "Valhalla Callin" not in lights.simulator.on_buttons()


def test_entrance_config_refuses_empty_names(rig):
    client, *_ = rig()
    admin = client(admin=True)
    for body in ({"song": ""}, {"scene": ""}, {"song": "   "}):
        assert admin.put("/api/light/config", json={"entrance": body}).status_code in (400, 422), body
    assert admin.get("/api/light/config").json()["entrance"]["song"] == "Valhalla Calling"


def test_the_song_starts_before_the_hall_light_is_switched(rig, monkeypatch):
    """The music must not wait for the Shelly (up to 2.5 s when it is slow or gone): the song plays before the hall light
    is asked to switch."""
    client, svc, lights, engine = rig()
    seen = []
    real_set = lights.shelly.set

    def hall_set(on):
        seen.append(("hall", (svc.snapshot().get("music") or {}).get("tile_id")))
        return real_set(on)
    monkeypatch.setattr(lights.shelly, "set", hall_set)
    r = client().post("/api/pregame/entrance")
    assert r.status_code == 200, r.text
    assert seen == [("hall", "calling")]                                          # the song already played
    assert r.json()["entrance_result"]["hall"] == {"ok": True, "code": "off"} and lights.fake_shelly.state == [False]


def test_a_slow_hall_light_does_not_delay_the_song(rig):
    import threading
    client, svc, lights, engine = rig()
    lights.fake_shelly.delay = 1.0                                                 # the relay answers after 1 s
    started, stop = {}, threading.Event()

    def watch():
        while not stop.is_set():
            if (svc.snapshot().get("music") or {}).get("tile_id") == "calling":
                started.setdefault("at", time.monotonic())
                return
            time.sleep(0.01)
    w = threading.Thread(target=watch, daemon=True)
    t0 = time.monotonic()
    w.start()
    r = client().post("/api/pregame/entrance")
    stop.set()
    w.join(2)
    assert r.status_code == 200 and r.json()["entrance_result"]["song"]["ok"] is True
    assert r.json()["entrance_result"]["hall"] == {"ok": True, "code": "off"}
    assert started.get("at", float("inf")) - t0 < 0.6                                                # playing before the relay answered


def test_touch_audit_opens_the_mode_list_while_the_pregame_is_still_on():
    """The mode list of the setup sheet exists only in the pregame: its audit step must run before the step that posts
    "Spiel beginnen" (/api/pregame/begin), or it audits nothing."""
    import re
    from pathlib import Path
    src = (Path(__file__).parent / "touch_audit.mjs").read_text("utf-8")
    steps = re.findall(r"^\s*\{id: '([^']+)'(.*)$", src, re.MULTILINE)
    ids = [s[0] for s in steps]
    begin = next(i for i, s in enumerate(steps) if "/api/pregame/begin" in s[1])
    assert "pregame-setup-modes" in ids and ids.index("pregame-setup-modes") < begin, ids[:begin + 2]


def test_entrance_accepts_tag_title_or_file_name():
    b = {"tiles": [{"id": "t1", "label": "x", "sound_id": "s1", "kind": "song"}]}
    lib = {"sounds": [{"id": "s1", "name": "01_track.mp3", "title": "Valhalla Calling", "artist": "Band"}]}
    assert find_tile(b, lib, "Valhalla Calling")["id"] == "t1"
    assert find_tile(b, lib, "01_track")["id"] == "t1"
