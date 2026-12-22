"""HTTP API of the light control: roles (viewer, operator, admin), config validation, and the full path through the
worker thread to the loopback simulator (serve --mock wiring). No network beyond 127.0.0.1."""
import time

import pytest
from guard_answer import OperatorClient as TestClient
from sound_fakes import make_service

from stadionuhr.engine import Engine
from stadionuhr.lights.service import LightService
from stadionuhr.lights.settings import LightSettings
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)
INTRO = "83272091-073b-4384-9b4c-a1f22b395c17"


@pytest.fixture
def rig(tmp_path):
    lights = LightService.with_simulator(LightSettings(tmp_path / "data"))
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", lights=lights,
                     sound=make_service(tmp_path / "snd"))
    clients = []

    def client(host=LOCAL, admin=False):
        c = TestClient(app, client=host)
        c.__enter__()
        clients.append(c)
        if admin:
            assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        return c
    yield client, lights, engine
    for c in clients:
        c.__exit__(None, None, None)
    lights.close()


def wait_online(c, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        s = c.get("/api/light/status").json()
        if s["connection"] == "online":
            return s
        time.sleep(0.05)
    raise AssertionError(f"not online: {s}")


def test_roles(rig):
    client, *_ = rig
    viewer, op = client(OTHER), client()
    for method, path in [("get", "/api/light/status"), ("get", "/api/light/buttons"), ("post", "/api/light/press"),
                         ("post", "/api/light/off"), ("get", "/api/light/config"), ("put", "/api/light/config"),
                         ("post", "/api/light/discover"), ("post", "/api/light/test"), ("post", "/api/light/reconnect")]:
        assert getattr(viewer, method)(path).status_code == 401, path
    for method, path in [("post", "/api/light/discover"), ("post", "/api/light/test")]:
        r = getattr(op, method)(path, **({"json": {"role": "goal_left"}} if path.endswith("test") else {}))
        assert r.status_code == 401 and r.json() == {"detail": "admin required"}, path
    for body in ({"pc": {"host": "192.168.1.20"}}, {"mapping": {"celebration": {"label": "X"}}},
                 {"times": {"celebration_s": 5}}, {"presets": {"DEB_SENIOR": False}}, {"guest_goal_light": False},
                 {"ot_side": "switch"}, {"auto": True, "times": {"celebration_s": 5}},
                 {"scenes": [{"label": "Intro", "uuid": INTRO}]}):
        r = op.put("/api/light/config", json=body)
        assert r.status_code == 401 and r.json() == {"detail": "admin required"}, body
    r = op.put("/api/light/config", json={"auto": True, "home_starts_left": False})
    assert r.status_code == 200 and r.json()["auto"] is True and r.json()["home_starts_left"] is False


def test_admin_config_and_validation(rig, tmp_path):
    client, *_ = rig
    admin = client(admin=True)
    r = admin.put("/api/light/config", json={"pc": {"host": "192.168.1.20", "name": "DAYSLIGHT1"},
                                             "times": {"celebration_s": 6, "goal_light_cap_s": 45},
                                             "mapping": {"celebration": {"uuid": "c0ca0eb2-ecee-4e6d-88dc-92c62948e995",
                                                                         "label": "Torjubel"}},
                                             "presets": {"HOBBY_2X30": True}, "ot_side": "switch"})
    assert r.status_code == 200, r.text
    cfg = r.json()
    assert cfg["pc"] == {"host": "192.168.1.20", "name": "DAYSLIGHT1"} and cfg["times"] == {
        "celebration_s": 6.0, "goal_light_cap_s": 45.0} and cfg["presets"] == {"HOBBY_2X30": True}
    assert LightSettings(tmp_path / "data").get()["mapping"]["celebration"]["label"] == "Torjubel"   # persisted
    assert admin.put("/api/light/config", json={"mapping": {"celebration": None}}).json()["mapping"] == {}
    assert admin.put("/api/light/config", json={"pc": {"host": ""}}).json()["pc"]["host"] is None
    for bad, code in [({"pc": {"host": "8.8.8.8"}}, 422), ({"pc": {"host": "rink.local"}}, 422),
                      ({"times": {"celebration_s": 0}}, 422), ({"times": {"goal_light_cap_s": 999}}, 422),
                      ({"mapping": {"nope": {"label": "x"}}}, 422), ({"ot_side": "left"}, 422), ({"what": 1}, 422)]:
        assert admin.put("/api/light/config", json=bad).status_code == code, bad
    full = admin.get("/api/light/config").json()
    assert full["roles"][:3] == ["celebration", "goal_left", "goal_right"] and full["simulator"] is True


def test_light_center_role_is_display_only_and_admin_mapped(rig):
    client, *_ = rig
    op, admin = client(), client(admin=True)
    body = {"mapping": {"light_center": {"uuid": "c0ca0eb2-ecee-4e6d-88dc-92c62948e995", "label": "Mitte"}}}
    r = op.put("/api/light/config", json=body)
    assert r.status_code == 401 and r.json() == {"detail": "admin required"}
    r = admin.put("/api/light/config", json=body)
    assert r.status_code == 200 and r.json()["mapping"]["light_center"]["label"] == "Mitte"
    full = admin.get("/api/light/config").json()
    assert "light_center" in full["roles"] and full["default_labels"]["light_center"] == "Mitte"
    assert admin.put("/api/light/config", json={"mapping": {"light_centre": {"label": "x"}}}).status_code == 422
    from stadionuhr.lights import rules
    assert "light_center" not in rules.CUE_ROLES and "light_center" not in rules.GOAL_ROLE.values()


def test_bench_home_role_is_manual_only_and_admin_mapped(rig, tmp_path):
    client, lights, _ = rig
    op, admin = client(), client(admin=True)
    body = {"mapping": {"bench_home": {"uuid": "c0ca0eb2-ecee-4e6d-88dc-92c62948e995", "label": "Strafbank Heim"}}}
    r = op.put("/api/light/config", json=body)
    assert r.status_code == 401 and r.json() == {"detail": "admin required"}
    r = admin.put("/api/light/config", json=body)
    assert r.status_code == 200 and r.json()["mapping"]["bench_home"]["label"] == "Strafbank Heim"
    assert LightSettings(tmp_path / "data").get()["mapping"]["bench_home"]["label"] == "Strafbank Heim"   # persisted
    full = admin.get("/api/light/config").json()
    assert "bench_home" in full["roles"] and full["default_labels"]["bench_home"] == "Strafbank Heim"
    s = wait_online(op)
    assert s["roles"]["bench_home"]["uuid"] == "c0ca0eb2-ecee-4e6d-88dc-92c62948e995" and s["roles"]["bench_home"]["picked"]
    assert op.post("/api/light/press", json={"role": "bench_home", "on": True}).status_code in (200, 502, 504)  # the role is known
    assert admin.post("/api/light/test", json={"role": "bench_hom"}).status_code == 422
    from stadionuhr.lights import rules
    assert "bench_home" not in rules.CUE_ROLES and "bench_home" not in rules.GOAL_ROLE.values()


def test_scene_buttons_default_validation_and_admin_only_write(rig, tmp_path):
    client, *_ = rig
    op, admin = client(), client(admin=True)
    default = op.get("/api/light/config").json()["scenes"]
    assert [s["label"] for s in default] == ["Intro", "Valhalla Callin", "Warriors Call"]
    assert all(s["uuid"] is None for s in default)
    assert "Warrios Call" not in [s.get("match") or s["label"] for s in default]    # the show's typo duplicate
    r = admin.put("/api/light/config", json={"scenes": [{"uuid": INTRO, "label": "Einlauf", "match": "Intro"},
                                                         {"uuid": None, "label": "Warriors", "match": "Warriors Call"}]})
    assert r.status_code == 200, r.text
    assert r.json()["scenes"] == [{"uuid": INTRO, "label": "Einlauf", "match": "Intro"},
                                  {"uuid": None, "label": "Warriors", "match": "Warriors Call"}]   # order kept
    assert LightSettings(tmp_path / "data").get()["scenes"] == r.json()["scenes"]                  # persisted
    assert op.get("/api/light/config").json()["scenes"] == r.json()["scenes"]                      # operator reads
    assert admin.put("/api/light/config", json={"scenes": []}).json()["scenes"] == []              # all removed
    for bad in ({"scenes": [{"label": ""}]}, {"scenes": [{"label": "x" * 41}]}, {"scenes": [{"label": "A", "x": 1}]},
                {"scenes": [{"label": "A"}] * 13}, {"scenes": "Intro"}, {"scenes": [{"uuid": "u" * 65, "label": "A"}]}):
        assert admin.put("/api/light/config", json=bad).status_code == 422, bad
    # the same show button twice is kept once (a duplicate tile would be one button pressed from two places)
    dup = admin.put("/api/light/config", json={"scenes": [{"uuid": INTRO, "label": "A"}, {"uuid": INTRO, "label": "B"}]})
    assert [s["label"] for s in dup.json()["scenes"]] == ["A"]


@pytest.mark.parametrize("key,wrong", [("auto", "yes"), ("home_starts_left", 1), ("ot_side", 5), ("home_celebration", []),
                                       ("home_goal_light", {}), ("guest_goal_light", "x"), ("pc", "host"), ("times", 3),
                                       ("mapping", []), ("presets", "x"), ("scenes", {})])
def test_every_config_key_rejects_null_and_wrong_type_and_changes_nothing(rig, key, wrong):
    client, *_ = rig
    admin = client(admin=True)
    admin.put("/api/light/config", json={"times": {"celebration_s": 6}, "mapping": {"celebration": {"label": "Torjubel"}},
                                         "pc": {"host": "192.168.1.20"}, "presets": {"HOBBY_2X30": True}})
    before = admin.get("/api/light/config").json()
    assert admin.put("/api/light/config", json={key: None}).status_code == 400, key
    assert admin.put("/api/light/config", json={key: wrong}).status_code in (400, 422), key
    assert admin.get("/api/light/config").json() == before, key


def test_press_toggle_off_and_status_through_the_worker(rig):
    client, lights, engine = rig
    op = client()
    s = wait_online(op)
    assert s["simulator"] and s["project"] == "20261010_erste_neu" and len(s["buttons"]) == 7
    assert s["roles"]["goal_left"]["found"] and s["roles"]["cue_intro"]["uuid"] == INTRO
    r = op.post("/api/light/press", json={"uuid": INTRO})
    assert r.status_code == 200 and r.json() == {"uuid": INTRO, "on": True, "result": "confirmed"}
    assert lights.simulator.on_buttons() == ["Intro"]
    r = op.post("/api/light/press", json={"role": "cue_valhalla", "on": True})
    assert r.json()["result"] == "confirmed"
    deadline = time.monotonic() + 2
    while op.get("/api/light/status").json()["owned"] != 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert op.post("/api/light/off").json() == {"switched_off": 2}
    deadline = time.monotonic() + 2             # the presses are sent; Daslight applies them a moment later
    while lights.simulator.on_buttons() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert lights.simulator.on_buttons() == []
    assert op.post("/api/light/press", json={}).status_code == 422
    assert op.post("/api/light/press", json={"role": "x"}).status_code == 422
    r = op.post("/api/light/press", json={"uuid": "missing"})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "unknown_button"
    assert engine.state()["lights"]["connection"] == "online"
    assert op.get("/api/light/buttons").json()["project"] == "20261010_erste_neu"


def test_admin_discover_and_test_press(rig):
    client, lights, _ = rig
    admin = client(admin=True)
    wait_online(admin)
    found = admin.post("/api/light/discover").json()["found"]
    assert found == [{"ip": "127.0.0.1", "name": "SIMULATOR", "tcp_port": lights.simulator.tcp_port}]
    r = admin.post("/api/light/test", json={"role": "goal_right"})
    assert r.status_code == 200 and r.json()["result"] == "confirmed"
    assert lights.simulator.on_buttons() == ["Tor Rechts"]
    deadline = time.monotonic() + 6
    while lights.simulator.on_buttons() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert lights.simulator.on_buttons() == []          # back off after the test hold


def test_offline_press_answers_503(rig):
    client, lights, _ = rig
    op = client()
    wait_online(op)
    lights.simulator.set_fault("refuse")
    lights.simulator.drop_clients()
    deadline = time.monotonic() + 6
    while op.get("/api/light/status").json()["connection"] != "offline" and time.monotonic() < deadline:
        time.sleep(0.1)
    r = op.post("/api/light/press", json={"uuid": INTRO, "on": True})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "offline"
    assert op.post("/api/light/off").status_code == 503


def test_unconfigured_app_has_lights_but_no_network(tmp_path):
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "c", data_dir=tmp_path / "d", sound=make_service(tmp_path / "snd"))
    with TestClient(app, client=LOCAL) as c:
        s = c.get("/api/light/status").json()
        assert s["configured"] is False and s["connection"] == "unconfigured"
        assert c.get("/api/state").json()["lights"]["configured"] is False
        assert c.post("/api/light/press", json={"uuid": INTRO}).status_code == 503


# ---- review finding 2: opt-in per game through the real app (real engine snapshots, real worker) ----------------

def wait_seen(lights, pred, timeout=5.0):
    """Until the light worker has consumed a snapshot matching ``pred`` (the engine publishes, the worker feeds)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if lights._last_state and pred(lights._last_state):
            return
        time.sleep(0.02)
    raise AssertionError(f"the light worker never saw it: {lights._last_state.get('home')}")


def auto(c):
    return c.get("/api/light/config").json()["auto"]


@pytest.mark.parametrize("start", [("/api/reset", {}), ("/api/preset", {"key": "DEB_SENIOR"})])
def test_new_game_endpoint_switches_the_master_off(rig, start):
    client, lights, _ = rig
    op = client()
    wait_online(op)
    assert op.put("/api/light/config", json={"auto": True}).json()["auto"] is True
    assert op.post("/api/pregame/begin").status_code == 200          # pregame has no goals
    assert op.post("/api/score", json={"team": "home", "delta": 1}).status_code == 200
    wait_seen(lights, lambda s: s["home"]["score"] == 1)
    assert op.post(start[0], json=start[1]).status_code == 200
    assert auto(op) is False                     # in the request itself, not on the worker
    deadline = time.monotonic() + 3              # the status chip follows on the worker's next step
    while op.get("/api/light/status").json()["block"] != "off" and time.monotonic() < deadline:
        time.sleep(0.02)
    assert op.get("/api/light/status").json()["block"] == "off"
    assert op.get("/api/state").json()["lights"]["auto"] is False


def test_corrections_and_eisdisco_through_the_app_keep_the_master_on(rig):
    """False start (clock back to 0:00 at 0:0 in P1), a goal corrected to 0 before the faceoff, Eisdisco in and out:
    none of them is a new game."""
    client, lights, _ = rig
    op = client()
    wait_online(op)
    op.put("/api/light/config", json={"auto": True})
    op.post("/api/clock/start")
    time.sleep(0.15)
    op.post("/api/clock/stop")
    st = op.post("/api/clock", json={"seconds": 0}).json()
    assert st["clock"]["elapsed"] == 0 and st["period"] == 1 and st["home"]["score"] == st["guest"]["score"] == 0
    op.post("/api/score", json={"team": "guest", "delta": 1})
    wait_seen(lights, lambda s: s["guest"]["score"] == 1)
    op.post("/api/score", json={"team": "guest", "value": 0})
    wait_seen(lights, lambda s: s["guest"]["score"] == 0)
    op.post("/api/disco", json={"active": True})
    wait_seen(lights, lambda s: s["disco"]["active"])
    op.post("/api/disco", json={"active": False})
    wait_seen(lights, lambda s: not s["disco"]["active"])
    assert auto(op) is True


def test_restart_mid_game_and_restore_keep_the_master_on(tmp_path):
    """Played game saved, the Pi restarts (new engine, new app, new light service on the same data folder): the first
    snapshot is a fresh board, then the operator restores the game. The master stays as it was."""
    data = tmp_path / "data"
    lights = LightService.with_simulator(LightSettings(data))
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "c", data_dir=data, lights=lights, sound=make_service(tmp_path / "snd"))
    with TestClient(app, client=LOCAL) as c:
        c.put("/api/light/config", json={"auto": True})
        c.post("/api/pregame/begin")                       # pregame has no goals
        c.post("/api/score", json={"team": "home", "delta": 2})
        assert engine.autosave(force=True) is True
    lights.close()
    lights2 = LightService.with_simulator(LightSettings(data))
    engine2 = Engine(MockTransport(), Scoreboard())
    app2 = create_app(engine2, tmp_path / "c", data_dir=data, lights=lights2, sound=make_service(tmp_path / "snd2"))
    try:
        with TestClient(app2, client=LOCAL) as c2:
            wait_seen(lights2, lambda s: s["home"]["score"] == 0)    # the first snapshot: a fresh board
            assert auto(c2) is True
            assert c2.post("/api/game/restore").json()["home"]["score"] == 2
            wait_seen(lights2, lambda s: s["home"]["score"] == 2)
            assert auto(c2) is True
    finally:
        lights2.close()


@pytest.mark.parametrize("wrong", ["9", True, "8.5", False])
def test_times_must_be_numbers(rig, wrong):
    client, *_ = rig
    admin = client(admin=True)
    before = admin.get("/api/light/config").json()["times"]
    for key in ("celebration_s", "goal_light_cap_s"):
        r = admin.put("/api/light/config", json={"times": {key: wrong}})
        assert r.status_code == 422, (key, r.text)
    assert admin.get("/api/light/config").json()["times"] == before
    assert admin.put("/api/light/config", json={"times": {"celebration_s": 9}}).json()["times"]["celebration_s"] == 9.0
