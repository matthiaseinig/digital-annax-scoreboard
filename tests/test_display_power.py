"""Panel display power: module with a fake runner (argv, timeout, unsupported, failures), the route and the start."""

import pytest
from fastapi.testclient import TestClient

from stadionuhr.auth import OP_COOKIE
from stadionuhr.display_power import DisplayPower, Result
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("192.168.1.50", 50000)


@pytest.fixture(autouse=True)
def no_wayland_env(monkeypatch):
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)


class FakeRunner:
    def __init__(self, rc=0):
        self.rc, self.calls = rc, []

    def __call__(self, args, timeout, env):
        self.calls.append((list(args), timeout, dict(env)))
        return Result(self.rc, "", "boom" if self.rc else "")


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def wayland(tmp_path):
    rt = tmp_path / "run"
    rt.mkdir(exist_ok=True)
    (rt / "wayland-0").touch()
    (rt / "wayland-0.lock").touch()
    return str(rt)


def power(tmp_path, runner, wlopm=True, bl=None, clock=None, with_wayland=True):
    return DisplayPower(run=runner, which=lambda n: "/usr/bin/wlopm" if wlopm else None,
                        backlight_dir=str(bl or tmp_path / "nobl"),
                        runtime_dir=wayland(tmp_path) if with_wayland else str(tmp_path / "none"),
                        clock=clock or Clock())


def test_off_and_on_use_fixed_argv_timeout_and_wayland_env(tmp_path):
    r = FakeRunner()
    d = power(tmp_path, r)
    assert d.set(False) == {"supported": True, "ok": True, "on": False, "method": "wlopm"}
    assert d.set(True)["ok"]
    assert [c[0] for c in r.calls] == [["wlopm", "--off", "*"], ["wlopm", "--on", "*"]]
    assert all(c[1] == 5 for c in r.calls)
    assert r.calls[0][2]["WAYLAND_DISPLAY"] == "wayland-0" and r.calls[0][2]["XDG_RUNTIME_DIR"] == str(tmp_path / "run")


def test_wayland_socket_choice(tmp_path, monkeypatch):
    import os
    rt = tmp_path / "run"
    rt.mkdir()
    for n, age in (("wayland-2", 100), ("wayland-10", 100), ("wayland-1", 50)):
        (rt / n).touch()
        os.utime(rt / n, (age, age))
    (rt / "wayland-10.lock").touch()
    r = FakeRunner()
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    d = DisplayPower(run=r, which=lambda n: "x", backlight_dir=str(tmp_path / "nb"), runtime_dir=str(rt))
    d.set(False)
    assert r.calls[-1][2]["WAYLAND_DISPLAY"] == "wayland-10"      # newest, ties numerically (not "wayland-2")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    DisplayPower(run=r, which=lambda n: "x", backlight_dir=str(tmp_path / "nb"), runtime_dir=str(rt)).set(False)
    assert r.calls[-1][2]["WAYLAND_DISPLAY"] == "wayland-1"      # the environment wins when it names a live socket
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-9")           # stale name: fall back
    DisplayPower(run=r, which=lambda n: "x", backlight_dir=str(tmp_path / "nb"), runtime_dir=str(rt)).set(False)
    assert r.calls[-1][2]["WAYLAND_DISPLAY"] == "wayland-10"


def test_same_switch_twice_is_idempotent(tmp_path):
    r, clock = FakeRunner(), Clock()
    d = power(tmp_path, r, clock=clock)
    d.set(False)
    d.set(False)
    assert len(r.calls) == 1
    clock.t += 3
    d.set(False)
    assert len(r.calls) == 2


def test_unsupported_is_a_noop(tmp_path):
    r = FakeRunner()
    for d in (power(tmp_path, r, wlopm=False), power(tmp_path, r, with_wayland=False)):
        assert d.set(False) == {"supported": False, "ok": False, "on": False, "method": None}
    assert r.calls == []


def test_failure_is_reported_and_not_cached(tmp_path):
    r = FakeRunner(rc=1)
    d = power(tmp_path, r)
    assert d.set(False)["ok"] is False
    assert d.set(False)["ok"] is False
    assert len(r.calls) == 2
    r.rc = 124
    assert d.set(True)["ok"] is False


def test_backlight_fallback_when_wlopm_is_missing(tmp_path):
    bl = tmp_path / "bl"
    (bl / "rpi_backlight").mkdir(parents=True)
    f = bl / "rpi_backlight" / "bl_power"
    f.write_text("0")
    r = FakeRunner()
    d = power(tmp_path, r, wlopm=False, bl=bl)
    assert d.set(False) == {"supported": True, "ok": True, "on": False, "method": "backlight"}
    assert f.read_text() == "1"
    assert d.set(True)["ok"] and f.read_text() == "0"
    assert r.calls == []


def test_backlight_write_failure(tmp_path):
    bl = tmp_path / "bl"
    (bl / "x" / "bl_power").mkdir(parents=True)        # a directory: opening it for writing fails
    d = power(tmp_path, FakeRunner(), wlopm=False, bl=bl)
    assert d.set(False)["ok"] is False


# ---- route and start --------------------------------------------------------------------------------------
class FakeDisplay:
    def __init__(self, supported=True, ok=True):
        self.calls, self.supported, self.ok = [], supported, ok

    def set(self, on):
        self.calls.append(on)
        return {"supported": self.supported, "ok": self.ok and self.supported, "on": on,
                "method": "wlopm" if self.supported else None}


def make(tmp_path, display):
    app = create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "cap", data_dir=tmp_path / "data", display=display)
    return app


def test_switched_on_at_every_start(tmp_path):
    d = FakeDisplay()
    with TestClient(make(tmp_path, d)):
        pass
    assert d.calls == [True]


def test_route_from_the_kiosk_itself(tmp_path):
    d = FakeDisplay()
    with TestClient(make(tmp_path, d), client=LOCAL) as c:
        d.calls.clear()
        r = c.post("/api/display", json={"on": False})
        assert r.status_code == 200 and r.json()["on"] is False
        assert c.post("/api/display", json={"on": False}).status_code == 200      # idempotent, no error
        assert d.calls == [False, False]


def test_route_unsupported_reports_it(tmp_path):
    with TestClient(make(tmp_path, FakeDisplay(supported=False)), client=LOCAL) as c:
        r = c.post("/api/display", json={"on": False})
        assert r.status_code == 200 and r.json()["supported"] is False


def test_route_failure_is_502(tmp_path):
    with TestClient(make(tmp_path, FakeDisplay(ok=False)), client=LOCAL) as c:
        assert c.post("/api/display", json={"on": False}).status_code == 502


def test_route_refuses_an_unknown_phone_and_a_token(tmp_path):
    d = FakeDisplay()
    app = make(tmp_path, d)
    with TestClient(app, client=LOCAL) as local:
        assert local.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        tok = local.post("/api/admin/tokens", json={"name": "t"}).json()["token"]
        d.calls.clear()
        phone = TestClient(app, client=REMOTE)
        assert phone.post("/api/display", json={"on": False}).status_code == 401      # not even an operator
        net_tok = TestClient(app, client=REMOTE, headers={"Authorization": f"Bearer {tok}"})
        assert net_tok.post("/api/display", json={"on": False}).status_code == 403
        assert d.calls == []


def test_route_refuses_a_paired_operator_phone(tmp_path):
    d = FakeDisplay()
    app = make(tmp_path, d)
    with TestClient(app, client=LOCAL) as local:
        cfg = app.state.config
        _, dev_token = cfg.add_device("phone")
        d.calls.clear()
        phone = TestClient(app, client=REMOTE)
        phone.cookies.set(OP_COOKIE, dev_token)
        assert phone.post("/api/config", json={"language": "de"}).status_code == 200   # it is an operator
        assert phone.post("/api/display", json={"on": False}).status_code == 403
        assert d.calls == []


def test_route_allows_the_admin_session_and_refuses_other_sites(tmp_path):
    d = FakeDisplay()
    app = make(tmp_path, d)
    app.state.auth.trusted_hosts = frozenset()                       # the browser is no longer "the panel"
    _, dev_token = app.state.config.add_device("operator")
    with TestClient(app, client=REMOTE) as c:
        c.cookies.set(OP_COOKIE, dev_token)
        assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        d.calls.clear()
        assert c.post("/api/display", json={"on": False}).status_code == 200
        assert c.post("/api/display", json={"on": False}, headers={"Origin": "http://evil.example"}).status_code == 403
        assert c.post("/api/display", json={"on": "yes"}).status_code == 422
        assert d.calls == [False]


def test_config_field_default_range_and_admin_only(tmp_path):
    app = make(tmp_path, FakeDisplay())
    with TestClient(app, client=LOCAL) as c:
        assert c.get("/api/config").json()["display_off_minutes"] == 30
        assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        assert c.post("/api/config", json={"display_off_minutes": 0}).json()["display_off_minutes"] == 0
        assert c.post("/api/config", json={"display_off_minutes": 240}).status_code == 200
        for bad in (241, -1, "5", 1.5, True):
            assert c.post("/api/config", json={"display_off_minutes": bad}).status_code == 422, bad
