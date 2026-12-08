"""Issue #243: the light check before the Eisdisco and a game. The expected show per mode (an admin setting) and the
name comparison, the status field the panel reads (``show_check``), and the roles the check looks for."""
import time

import pytest
from fastapi.testclient import TestClient
from sound_fakes import make_service

from stadionuhr.engine import Engine
from stadionuhr.lights import rules
from stadionuhr.lights.service import LightService
from stadionuhr.lights.settings import LightSettings, clean
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)


@pytest.mark.parametrize("loaded, expected, want", [
    ("20261010_erste_neu", "20261010_erste_neu", True),
    ("20261010_ERSTE_neu.dvc", "20261010_erste_neu", True),
    ("20261010_erste_neu*", "20261010_erste_neu", True),
    ("20261010_erste_neu.dvc*", "20261010_erste_neu", True),
    ("  Eisdisco.DVC  ", "Eisdisco", True),
    ("Eisdisco", "Eisdisco.dvc", True),
    ("eisdisco", "20261010_erste_neu", False),
    ("20261010_erste_neu", "Eisdisco", False),
    ("Eisdisco2", "Eisdisco", False),
    (None, "Eisdisco", None),
    ("", "Eisdisco", None),
    ("   ", "Eisdisco", None),
    ("Eisdisco", None, None),
    ("Eisdisco", "", None),
])
def test_show_matches(loaded, expected, want):
    assert rules.show_matches(loaded, expected) is want


def test_expected_show_defaults_and_clean():
    assert clean(None)["expected_show"] == {"game": "20261010_erste_neu", "disco": "Eisdisco"}
    got = clean({"expected_show": {"game": "  Spiel2  ", "disco": 5, "other": "x"}})["expected_show"]
    assert got == {"game": "Spiel2", "disco": "Eisdisco"}
    assert clean({"expected_show": "bad"})["expected_show"] == rules.EXPECTED_SHOW_DEFAULTS
    assert len(clean({"expected_show": {"game": "x" * 200}})["expected_show"]["game"]) == 80


def test_update_merges_expected_show_one_level_and_persists(tmp_path):
    s = LightSettings(tmp_path)
    assert s.update({"expected_show": {"disco": "Disco 2"}})["expected_show"] == {"game": "20261010_erste_neu", "disco": "Disco 2"}
    assert LightSettings(tmp_path).get()["expected_show"]["disco"] == "Disco 2"
    assert s.update({"expected_show": {"game": "G"}})["expected_show"] == {"game": "G", "disco": "Disco 2"}


@pytest.fixture
def rig(tmp_path):
    lights = LightService.with_simulator(LightSettings(tmp_path / "data"))
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", lights=lights,
                     sound=make_service(tmp_path / "snd"))
    clients = []

    def client(admin=False):
        c = TestClient(app, client=LOCAL)
        c.__enter__()
        clients.append(c)
        if admin:
            assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        return c
    yield client, lights
    for c in clients:
        c.__exit__(None, None, None)
    lights.close()


def wait_for(c, cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        s = c.get("/api/light/status").json()
        if cond(s):
            return s
        time.sleep(0.05)
    raise AssertionError(f"timeout: {s}")


def test_status_show_check_follows_the_loaded_show(rig):
    client, lights = rig
    c = client()
    s = wait_for(c, lambda s: s["connection"] == "online")
    assert s["show_check"]["expected"] == {"game": "20261010_erste_neu", "disco": "Eisdisco"}
    assert s["show_check"]["loaded"] == s["project"]
    lights.simulator.set_project("20261010_erste_neu.dvc")
    s = wait_for(c, lambda s: s["show_check"]["match"]["game"] is True)
    assert s["show_check"]["match"]["disco"] is False
    lights.simulator.set_show("eisdisco")
    s = wait_for(c, lambda s: s["show_check"]["match"]["disco"] is True)
    assert s["show_check"]["match"]["game"] is False


def test_status_show_check_not_checkable_without_a_show_name(rig):
    client, lights = rig
    c = client()
    wait_for(c, lambda s: s["connection"] == "online")
    lights.simulator.set_project("")
    s = wait_for(c, lambda s: s["show_check"]["loaded"] in ("", None) and s["show_check"]["match"]["game"] is None)
    assert s["show_check"]["match"] == {"game": None, "disco": None}


def test_expected_show_is_admin_only_and_validated(rig):
    client, lights = rig
    op = client()
    assert op.put("/api/light/config", json={"expected_show": {"disco": "X"}}).status_code == 401
    ad = client(admin=True)
    r = ad.put("/api/light/config", json={"expected_show": {"disco": " Eisdisco neu "}})
    assert r.status_code == 200 and r.json()["expected_show"] == {"game": "20261010_erste_neu", "disco": "Eisdisco neu"}
    assert ad.put("/api/light/config", json={"expected_show": {"disco": 3}}).status_code == 422
    assert ad.put("/api/light/config", json={"expected_show": {"other": "x"}}).status_code == 422
    assert ad.put("/api/light/config", json={"expected_show": {"game": "  "}}).json()["expected_show"]["game"] == "20261010_erste_neu"
    assert lights.settings.get()["expected_show"]["disco"] == "Eisdisco neu"
    assert op.get("/api/light/config").json()["expected_show"]["disco"] == "Eisdisco neu"


def test_admin_config_carries_the_effective_preset_default_and_off_persists_in_one_save(rig):
    client, lights = rig
    ad = client(admin=True)
    cfg = ad.get("/api/light/config").json()
    assert cfg["light_presets"] == list(rules.LIGHT_PRESETS) and cfg["presets"] == {}
    # the admin card shows DEB_SENIOR as on (unset = default on); one tap on it saves off, and that sticks
    assert ad.put("/api/light/config", json={"presets": {"DEB_SENIOR": False}}).json()["presets"] == {"DEB_SENIOR": False}
    assert lights.settings.get()["presets"] == {"DEB_SENIOR": False}
    assert rules.preset_enabled(lights.settings.get(), "DEB_SENIOR") is False
    assert rules.preset_enabled(lights.settings.get(), "BEV_BAYERNLIGA") is True


def test_status_game_light_follows_the_preset_and_the_admin_switch(rig):
    client, lights = rig
    ad = client(admin=True)
    c = client()
    assert c.post("/api/preset", json={"key": "BEV_BAYERNLIGA"}).status_code == 200
    wait_for(c, lambda s: True)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not c.get("/api/state").json()["lights"]["game_light"]:
        time.sleep(0.05)
    assert c.get("/api/state").json()["lights"]["game_light"] is True
    ad.put("/api/light/config", json={"presets": {"BEV_BAYERNLIGA": False}})
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and c.get("/api/state").json()["lights"]["game_light"]:
        time.sleep(0.05)
    assert c.get("/api/state").json()["lights"]["game_light"] is False
