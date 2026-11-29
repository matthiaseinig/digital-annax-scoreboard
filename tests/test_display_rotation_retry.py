"""Panel rotation in the server: retry until the session appears, re-press, warning, malformed value, launcher endpoint."""

import logging
import time

import pytest
from fastapi.testclient import TestClient

import stadionuhr.server as server
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("192.168.1.50", 50000)


class FakeRotation:
    def __init__(self):
        self.calls = []

    def set(self, degrees):
        self.calls.append(degrees)
        return True


class FlakyRotation:
    """The compositor socket 'appears' after ``fail`` calls."""

    def __init__(self, fail):
        self.fail, self.calls = fail, []

    def set(self, degrees):
        self.calls.append(degrees)
        return len(self.calls) > self.fail


def make(tmp_path, rotation):
    return create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "cap", data_dir=tmp_path / "data", rotation=rotation)


def save_180(tmp_path):
    with TestClient(make(tmp_path, FakeRotation()), client=LOCAL) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"})
        assert c.post("/api/config", json={"display_rotation": 180}).status_code == 200


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_saved_180_is_retried_until_the_session_appears(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ROTATION_RETRY_S", 0.05)
    save_180(tmp_path)
    f = FlakyRotation(fail=3)
    with TestClient(make(tmp_path, f), client=LOCAL):
        assert wait_for(lambda: len(f.calls) >= 4)
        time.sleep(0.25)
        assert f.calls == [180] * 4                                      # stops after the first success


def test_retry_gives_up_after_the_time_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ROTATION_RETRY_S", 0.02)
    monkeypatch.setattr(server, "ROTATION_RETRY_MAX_S", 0.2)
    save_180(tmp_path)
    f = FlakyRotation(fail=10 ** 6)
    with TestClient(make(tmp_path, f), client=LOCAL):
        time.sleep(0.6)
        n = len(f.calls)
        assert 2 <= n < 40
        time.sleep(0.2)
        assert len(f.calls) == n


def test_default_rotation_is_not_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ROTATION_RETRY_S", 0.02)
    f = FlakyRotation(fail=10 ** 6)
    with TestClient(make(tmp_path, f), client=LOCAL):
        time.sleep(0.2)
    assert f.calls == [0]


def test_pressing_the_same_value_applies_again(tmp_path):
    f = FakeRotation()
    with TestClient(make(tmp_path, f), client=LOCAL) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"})
        for _ in range(3):
            assert c.post("/api/config", json={"display_rotation": 180}).status_code == 200
        assert f.calls == [0, 180, 180, 180]


def test_failure_warns_but_saves(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ROTATION_RETRY_S", 60)
    f = FlakyRotation(fail=10 ** 6)
    with TestClient(make(tmp_path, f), client=LOCAL) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"})
        r = c.post("/api/config", json={"display_rotation": 180}).json()
        assert r["display_rotation"] == 180 and r["warnings"] == ["display_rotation_not_applied"]
        assert "warnings" not in c.post("/api/config", json={"language": "en"}).json()
    g = FakeRotation()
    with TestClient(make(tmp_path, g), client=LOCAL):
        assert g.calls == [180]                                          # saved despite the failure


@pytest.mark.parametrize("bad", [None, "x", [180], 45, "90", 360, True, 180.5])
def test_malformed_saved_value_reads_as_0(tmp_path, bad, caplog):
    app = make(tmp_path, FakeRotation())
    app.state.config.set("display_rotation", bad)
    f = FakeRotation()
    with caplog.at_level(logging.WARNING):
        with TestClient(make(tmp_path, f), client=LOCAL):
            pass
    assert f.calls == [0] and "using 0" in caplog.text


def test_launcher_endpoint_applies_the_saved_rotation(tmp_path):
    save_180(tmp_path)
    f = FakeRotation()
    with TestClient(make(tmp_path, f), client=LOCAL) as c:
        f.calls.clear()
        r = c.post("/api/display/rotation")
        assert r.status_code == 200 and r.json() == {"display_rotation": 180, "applied": True}
        assert f.calls == [180]
        assert c.post("/api/display/rotation", headers={"Origin": "http://evil.example"}).status_code == 403
    with TestClient(make(tmp_path, FakeRotation()), client=REMOTE) as c:
        assert c.post("/api/display/rotation").status_code in (401, 403)


class Switchable:
    """Works while ``ok`` is true; records every call."""

    def __init__(self):
        self.ok, self.calls = True, []

    def set(self, degrees):
        self.calls.append(degrees)
        return self.ok


def test_a_failed_switch_back_to_0_is_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ROTATION_RETRY_S", 0.03)
    r = Switchable()
    with TestClient(make(tmp_path, r), client=LOCAL) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"})
        assert c.post("/api/config", json={"display_rotation": 180}).status_code == 200   # shown: 180
        r.ok = False
        assert c.post("/api/config", json={"display_rotation": 0}).json()["warnings"] == ["display_rotation_not_applied"]
        n = len(r.calls)
        assert wait_for(lambda: len(r.calls) >= n + 2)                   # the picture may still be turned: retried
        r.ok = True
        assert wait_for(lambda: r.calls[-1] == 0 and len(r.calls) >= n + 3)
        time.sleep(0.15)
        assert r.calls[-1] == 0 and r.calls.count(0) >= 2


def test_a_late_failed_save_gets_a_fresh_window(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ROTATION_RETRY_S", 0.02)
    monkeypatch.setattr(server, "ROTATION_RETRY_MAX_S", 0.3)
    save_180(tmp_path)
    r = Switchable()
    r.ok = False
    with TestClient(make(tmp_path, r), client=LOCAL) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"})
        time.sleep(0.25)                                                 # near the end of the start-up window
        c.post("/api/config", json={"display_rotation": 180})
        time.sleep(0.2)                                                  # past the first window, inside the new one
        n = len(r.calls)
        assert wait_for(lambda: len(r.calls) > n, timeout=0.2)


class OkDisplay:
    def set(self, on):
        return {"supported": True, "ok": True, "on": on, "method": "wlopm"}


def test_display_off_does_not_touch_the_rotation(tmp_path, monkeypatch):
    save_180(tmp_path)
    r = Switchable()
    monkeypatch.setattr(server, "DisplayPower", OkDisplay)
    with TestClient(make(tmp_path, r), client=LOCAL) as c:
        n = len(r.calls)
        c.post("/api/display", json={"on": False})
        assert len(r.calls) == n
        c.post("/api/display", json={"on": True})
        assert len(r.calls) == n + 1


def test_a_crashed_retry_thread_does_not_block_later_retries(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ROTATION_RETRY_S", 0.02)

    class Boom:
        def __init__(self):
            self.calls = []

        def set(self, degrees):
            self.calls.append(degrees)
            if len(self.calls) == 3:
                raise RuntimeError("broken")
            return False

    r = Boom()
    with TestClient(make(tmp_path, r), client=LOCAL) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"})
        c.post("/api/config", json={"display_rotation": 180})
        assert wait_for(lambda: len(r.calls) >= 3)
        time.sleep(0.1)
        n = len(r.calls)
        c.post("/api/config", json={"display_rotation": 180})
        assert wait_for(lambda: len(r.calls) >= n + 2)                   # its own call plus a new retry thread
