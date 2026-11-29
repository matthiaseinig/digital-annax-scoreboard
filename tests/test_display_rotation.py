"""Panel display rotation: output detection, wlr-randr commands, failures, config validation, start and change."""

import logging

import pytest
from fastapi.testclient import TestClient

from stadionuhr.display_power import Result
from stadionuhr.display_rotation import DisplayRotation, parse_outputs, pick_output
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("192.168.1.50", 50000)

SAMPLE_DSI = '''HDMI-A-1 "Some Monitor (HDMI-A-1)"
  Make: Acme
  Enabled: yes
  Modes:
    1920x1080 px, 60.000000 Hz (preferred, current)
DSI-1 "Unknown Unknown (DSI-1)"
  Enabled: yes
  Transform: normal
'''
SAMPLE_HDMI_ONLY = '''HDMI-A-2 "Monitor (HDMI-A-2)"
  Enabled: yes
HDMI-A-1 "Monitor (HDMI-A-1)"
  Enabled: yes
'''


@pytest.fixture(autouse=True)
def no_wayland_env(monkeypatch):
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)


class FakeRunner:
    def __init__(self, listing=SAMPLE_DSI, rc=0, set_rc=0):
        self.listing, self.rc, self.set_rc, self.calls = listing, rc, set_rc, []

    def __call__(self, args, timeout, env):
        self.calls.append((list(args), timeout, dict(env)))
        if len(args) == 1:
            return Result(self.rc, self.listing if not self.rc else "", "boom" if self.rc else "")
        return Result(self.set_rc, "", "boom" if self.set_rc else "")


def wayland(tmp_path):
    rt = tmp_path / "run"
    rt.mkdir(exist_ok=True)
    (rt / "wayland-0").touch()
    return str(rt)


def rot(tmp_path, runner, binary=True, with_wayland=True):
    rt = wayland(tmp_path) if with_wayland else str(tmp_path / "none")
    return DisplayRotation(run=runner, which=lambda n: "/usr/bin/wlr-randr" if binary else None, runtime_dir=rt)


def test_parse_and_pick_output():
    assert parse_outputs(SAMPLE_DSI) == ["HDMI-A-1", "DSI-1"]
    assert pick_output(parse_outputs(SAMPLE_DSI)) == "DSI-1"            # DSI wins over an earlier HDMI
    assert pick_output(parse_outputs(SAMPLE_HDMI_ONLY)) == "HDMI-A-2"   # else the first listed
    assert pick_output([]) is None and parse_outputs("") == []


def test_180_and_0_commands(tmp_path):
    r = FakeRunner()
    d = rot(tmp_path, r)
    assert d.set(180) is True and d.set(0) is True
    cmds = [c[0] for c in r.calls]
    assert ["wlr-randr", "--output", "DSI-1", "--transform", "180"] in cmds
    assert cmds[-1] == ["wlr-randr", "--output", "DSI-1", "--transform", "normal"]
    assert all(c[1] == 5 and c[2]["WAYLAND_DISPLAY"] == "wayland-0" for c in r.calls)


@pytest.mark.parametrize("deg,transform", [(0, "normal"), (90, "90"), (180, "180"), (270, "270")])
def test_every_rotation_maps_to_its_transform(tmp_path, deg, transform):
    r = FakeRunner()
    assert rot(tmp_path, r).set(deg) is True
    assert [c[0] for c in r.calls][-1] == ["wlr-randr", "--output", "DSI-1", "--transform", transform]


@pytest.mark.parametrize("bad", [45, "90", 360, -90, True])
def test_other_values_are_refused_without_a_command(tmp_path, bad):
    r = FakeRunner()
    assert rot(tmp_path, r).set(bad) is False and r.calls == []


def test_fallback_output_is_logged(tmp_path, caplog):
    r = FakeRunner(listing=SAMPLE_HDMI_ONLY)
    with caplog.at_level(logging.INFO, logger="stadionuhr.display"):
        assert rot(tmp_path, r).set(180) is True
    assert r.calls[-1][0][2] == "HDMI-A-2"
    assert "no DSI output" in caplog.text


def test_missing_binary_logs_once(tmp_path, caplog):
    r = FakeRunner()
    d = rot(tmp_path, r, binary=False)
    with caplog.at_level(logging.WARNING, logger="stadionuhr.display"):
        assert d.set(180) is False and d.set(0) is False
    assert r.calls == [] and caplog.text.count("wlr-randr not installed") == 1


def test_no_wayland_session_logs_once(tmp_path, caplog):
    r = FakeRunner()
    d = rot(tmp_path, r, with_wayland=False)
    with caplog.at_level(logging.WARNING, logger="stadionuhr.display"):
        assert d.set(180) is False and d.set(180) is False
    assert r.calls == [] and caplog.text.count("no Wayland session") == 1


def test_timeout_and_failures_never_raise(tmp_path):
    assert rot(tmp_path, FakeRunner(rc=124)).set(180) is False          # listing timed out
    assert rot(tmp_path, FakeRunner(set_rc=124)).set(180) is False      # transform timed out
    assert rot(tmp_path, FakeRunner(listing="")).set(180) is False      # no output listed

    def boom(args, timeout, env):
        raise RuntimeError("x")
    d = DisplayRotation(run=boom, which=lambda n: "x", runtime_dir=wayland(tmp_path))
    assert d.set(180) is False


def test_invalid_degrees_do_nothing(tmp_path):
    r = FakeRunner()
    d = rot(tmp_path, r)
    assert d.set(45) is False and d.set(360) is False and d.set(True) is False and r.calls == []


# ---- config, start ----------------------------------------------------------------------------------------
class FakeRotation:
    def __init__(self):
        self.calls = []

    def set(self, degrees):
        self.calls.append(degrees)
        return True


def make(tmp_path, rotation):
    return create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "cap", data_dir=tmp_path / "data", rotation=rotation)


def test_config_default_values_and_applies_on_change(tmp_path):
    f = FakeRotation()
    with TestClient(make(tmp_path, f), client=LOCAL) as c:
        assert f.calls == [0]                                            # applied at start
        assert c.get("/api/config").json()["display_rotation"] == 0
        assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        assert c.post("/api/config", json={"display_rotation": 180}).json()["display_rotation"] == 180
        assert f.calls == [0, 180]
        c.post("/api/config", json={"display_rotation": 180})
        assert f.calls == [0, 180, 180]                                  # the same value again applies again
        assert c.post("/api/config", json={"display_rotation": 0}).json()["display_rotation"] == 0
        assert f.calls == [0, 180, 180, 0]
        for ok in (90, 270):
            assert c.post("/api/config", json={"display_rotation": ok}).json()["display_rotation"] == ok
        assert f.calls[-2:] == [90, 270]
        for bad in (45, "90", "180", 180.0, 360, True, -180, "x"):
            assert c.post("/api/config", json={"display_rotation": bad}).status_code == 422, bad


def test_saved_rotation_is_applied_at_start(tmp_path):
    with TestClient(make(tmp_path, FakeRotation()), client=LOCAL) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"})
        c.post("/api/config", json={"display_rotation": 180})
    f2 = FakeRotation()
    with TestClient(make(tmp_path, f2), client=LOCAL):
        assert f2.calls == [180]


def test_operator_cannot_set_it(tmp_path):
    with TestClient(make(tmp_path, FakeRotation()), client=REMOTE) as c:
        assert c.post("/api/config", json={"display_rotation": 180}).status_code in (401, 403)
