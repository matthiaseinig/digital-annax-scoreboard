"""Herunterfahren (issue #72): who may power the Pi off, the game guards, the save before it, and the call itself.

The real power-off never runs: ``api_system.run_poweroff`` is replaced by a recorder, subprocess.run by a strict fake."""
import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from stadionuhr import api_system
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

REMOTE = ("192.168.1.50", 1234)
LOCAL = ("127.0.0.1", 5555)
URL = "/api/system/shutdown"
GO = {"confirm": True}


class FakeUpdater:
    running = False

    def install_running(self):
        return FakeUpdater.running


@pytest.fixture(autouse=True)
def _no_update():
    FakeUpdater.running = False


@pytest.fixture
def rig(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(api_system, "run_poweroff", lambda: calls.append("poweroff") or True)
    monkeypatch.setattr(api_system, "POWEROFF_DELAY_S", 0)
    monkeypatch.setattr(api_system.os, "sync", lambda: calls.append("sync"))
    monkeypatch.setattr(api_system, "run_logsync", lambda: calls.append("logsync") or True)
    monkeypatch.setattr(api_system, "Updater", lambda: FakeUpdater())
    engine = Engine(MockTransport(), Scoreboard(), autosave_path=tmp_path / "data" / "game.json")
    app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data")
    return app, engine, calls, tmp_path


def admin(app, host=LOCAL):
    c = TestClient(app, client=host)
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    return c


def pair(app, kind):
    op = admin(app)
    if kind == "trainer":
        token = op.post("/api/trainer/pairing").json()["url"].rsplit("/t/", 1)[1]
        path = f"/t/{token}"
    else:
        token = op.get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
        path = f"/r/{token}"
    c = TestClient(app, client=REMOTE)
    assert c.get(path, follow_redirects=False).status_code == 303
    return c


def token_headers(app):
    tok = admin(app).post("/api/admin/tokens", json={"name": "t"}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


# the router's power state is reachable for the tests through the app's router object
@pytest.fixture(autouse=True)
def _expose(monkeypatch):
    orig = api_system.create_system_router

    def spy(*a, **kw):
        router = orig(*a, **kw)
        spy.last = router
        return router
    monkeypatch.setattr("stadionuhr.api_system.create_system_router", spy)
    spy.last = None
    yield spy


def join(spy):
    t = spy.last.power["thread"]
    if t is not None:
        t.join(5)
        assert not t.is_alive()


# ---- who may ----------------------------------------------------------------------------------------------------
def test_panel_itself_may_power_off_after_saving(rig, _expose):
    app, engine, calls, tmp = rig
    c = TestClient(app, client=LOCAL)
    assert c.get(URL).json()["allowed"] is True
    r = c.post(URL, json=GO)
    assert r.status_code == 202 and r.json()["started"] is True
    join(_expose)
    assert calls == ["sync", "logsync", "poweroff"]
    assert _expose.last.power["state"] == "powering_off"


def test_autosave_is_written_before_the_power_off(rig, _expose):
    app, engine, calls, tmp = rig
    c = TestClient(app, client=LOCAL)
    assert c.post("/api/clock/start").status_code == 200 and c.post("/api/clock/stop").status_code == 200
    assert c.post("/api/score", json={"team": "home", "delta": 1}).status_code == 200
    saved = tmp / "data" / "game.json"
    saved.unlink(missing_ok=True)
    assert c.post(URL, json={**GO, "force": True}).status_code == 202
    join(_expose)
    assert json.loads(saved.read_text())["home"]["score"] == 1 and calls[-1] == "poweroff"


def test_admin_session_from_another_device_may(rig, _expose):
    app, *_ = rig
    c = pair(app, "remote")
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    assert c.get(URL).json()["allowed"] is True
    assert c.post(URL, json=GO).status_code == 202
    join(_expose)


def test_unlocked_admin_on_the_panel_may(rig, _expose):
    app, *_ = rig
    c = admin(app)
    assert c.get(URL).json()["allowed"] is True
    assert c.post(URL, json=GO).status_code == 202
    join(_expose)


def test_viewer_is_unauthorized(rig):
    app, _, calls, _ = rig
    c = TestClient(app, client=REMOTE)
    assert c.get(URL).status_code == 401
    assert c.post(URL, json=GO).status_code == 401
    assert calls == []


def test_trainer_phone_is_refused(rig):
    app, _, calls, _ = rig
    phone = pair(app, "trainer")
    assert phone.get(URL).status_code in (401, 403)
    assert phone.post(URL, json=GO).status_code in (401, 403)
    assert calls == []


def test_paired_remote_without_pin_is_refused(rig):
    app, _, calls, _ = rig
    phone = pair(app, "remote")
    assert phone.get(URL).json()["allowed"] is False
    r = phone.post(URL, json=GO)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_allowed"
    assert calls == []


def test_api_token_is_refused(rig):
    app, _, calls, _ = rig
    h = token_headers(app)
    c = TestClient(app, client=REMOTE)
    assert c.get(URL, headers=h).json()["allowed"] is False
    assert c.post(URL, json=GO, headers=h).status_code == 403
    assert TestClient(app, client=LOCAL).post(URL, json=GO, headers=h).status_code == 403   # even from the panel's host
    assert calls == []


def test_cross_origin_post_is_refused(rig):
    app, _, calls, _ = rig
    c = TestClient(app, client=LOCAL)
    r = c.post(URL, json=GO, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and calls == []


def test_needs_explicit_confirm(rig):
    app, _, calls, _ = rig
    c = TestClient(app, client=LOCAL)
    for body in ({}, {"confirm": False}, {"confirm": "yes"}, {"force": True}):
        r = c.post(URL, json=body)
        assert r.status_code == 400 and r.json()["detail"]["code"] == "not_confirmed", body
    assert c.post(URL, content=b"nonsense").status_code == 400
    assert calls == []


# ---- guards ------------------------------------------------------------------------------------------------------
def test_refused_while_the_clock_runs_unless_forced(rig, _expose):
    app, engine, calls, _ = rig
    c = TestClient(app, client=LOCAL)
    assert c.post("/api/clock/start").status_code == 200
    info = c.get(URL).json()
    assert info["clock_running"] is True and info["game_on_board"] is True
    r = c.post(URL, json=GO)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "clock_running" and "Spieluhr" in r.json()["detail"]["message"]
    assert calls == []
    assert c.post(URL, json={**GO, "force": True}).status_code == 202
    join(_expose)
    assert calls[-1] == "poweroff"
    c.post("/api/clock/stop")


def test_refused_with_a_game_on_the_board_unless_forced(rig, _expose):
    app, engine, calls, _ = rig
    c = TestClient(app, client=LOCAL)
    assert c.post("/api/clock/start").status_code == 200 and c.post("/api/clock/stop").status_code == 200
    assert engine.game_on_board() and not engine.board.clock.running
    r = c.post(URL, json=GO)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "game_on_board"
    assert calls == []
    assert c.post(URL, json={**GO, "force": "true"}).status_code == 409      # only a real true forces
    assert c.post(URL, json={**GO, "force": True}).status_code == 202
    join(_expose)
    assert calls[-1] == "poweroff"


def test_pristine_board_goes_without_force_and_a_second_tap_is_idempotent(rig, _expose):
    app, engine, calls, _ = rig
    c = TestClient(app, client=LOCAL)
    assert c.get(URL).json() == {"allowed": True, "state": "idle", "game_on_board": False, "clock_running": False}
    assert c.post(URL, json=GO).status_code == 202
    join(_expose)
    again = c.post(URL, json=GO)
    assert again.status_code == 202 and calls.count("poweroff") == 1


def test_failed_poweroff_is_reported_and_can_be_retried(rig, monkeypatch, _expose):
    app, engine, calls, _ = rig
    monkeypatch.setattr(api_system, "run_poweroff", lambda: calls.append("poweroff") or False)
    c = TestClient(app, client=LOCAL)
    assert c.post(URL, json=GO).status_code == 202
    join(_expose)
    assert c.get(URL).json()["state"] == "failed"
    assert c.post(URL, json=GO).status_code == 202
    join(_expose)
    assert calls.count("poweroff") == 2


# ---- the call itself ---------------------------------------------------------------------------------------------
def test_poweroff_runs_exactly_systemctl_poweroff_without_a_shell_or_sudo(monkeypatch):
    seen = []

    def fake_run(args, **kw):
        seen.append((args, kw))
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(api_system.subprocess, "run", fake_run)
    assert api_system.run_poweroff() is True
    args, kw = seen[0]
    assert args == ["systemctl", "poweroff"] and "shell" not in kw and kw["timeout"] > 0


@pytest.mark.parametrize("res", [FileNotFoundError("systemctl"), subprocess.TimeoutExpired("systemctl", 20)])
def test_poweroff_without_systemctl_or_on_timeout_is_false(monkeypatch, res):
    def boom(*a, **k):
        raise res
    monkeypatch.setattr(api_system.subprocess, "run", boom)
    assert api_system.run_poweroff() is False


def test_poweroff_polkit_denied_is_false(monkeypatch):
    monkeypatch.setattr(api_system.subprocess, "run", lambda a, **k: subprocess.CompletedProcess(a, 1, "", "Access denied"))
    assert api_system.run_poweroff() is False


# ---- deploy ------------------------------------------------------------------------------------------------------
def test_polkit_rule_allows_power_off_only():
    from pathlib import Path
    rule = (Path(__file__).resolve().parent.parent / "deploy/system/50-stadionuhr.rules").read_text()
    assert rule.count("org.freedesktop.login1") == rule.count('"org.freedesktop.login1.power-off"') + 1   # +1: the comment
    for other in ("reboot", "suspend", "hibernate", "power-off-multiple-sessions", "power-off-ignore-inhibit"):
        assert f'"org.freedesktop.login1.{other}"' not in rule


# ---- log sync before the power-off ---------------------------------------------------------------------------------
def test_logsync_runs_exactly_the_logsync_unit_with_a_short_timeout(monkeypatch):
    seen = []

    def fake_run(args, **kw):
        seen.append((args, kw))
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(api_system.subprocess, "run", fake_run)
    assert api_system.run_logsync() is True
    args, kw = seen[0]
    assert args == ["systemctl", "start", "stadionuhr-logsync.service"] and "shell" not in kw and 0 < kw["timeout"] <= 10


@pytest.mark.parametrize("res", [FileNotFoundError("systemctl"), subprocess.TimeoutExpired("systemctl", 10)])
def test_logsync_failure_is_false_not_an_exception(monkeypatch, res):
    def boom(*a, **k):
        raise res
    monkeypatch.setattr(api_system.subprocess, "run", boom)
    assert api_system.run_logsync() is False
    monkeypatch.setattr(api_system.subprocess, "run", lambda a, **k: subprocess.CompletedProcess(a, 1, "", "denied"))
    assert api_system.run_logsync() is False


def test_a_failing_logsync_does_not_block_the_power_off(rig, monkeypatch, _expose):
    app, engine, calls, _ = rig

    def boom():
        calls.append("logsync")
        raise RuntimeError("unit failed")
    monkeypatch.setattr(api_system, "run_logsync", boom)
    assert TestClient(app, client=LOCAL).post(URL, json=GO).status_code == 202
    join(_expose)
    assert calls == ["sync", "logsync", "poweroff"]


def test_polkit_rule_starts_only_the_update_and_logsync_units():
    from pathlib import Path
    rule = (Path(__file__).resolve().parent.parent / "deploy/system/50-stadionuhr.rules").read_text()
    assert 'action.lookup("unit") === "stadionuhr-logsync.service"' in rule
    assert rule.count('action.id === "org.freedesktop.systemd1.manage-units"') == 2
    assert rule.count('action.lookup("verb") === "start"') == 2


# ---- every panel shows the shutdown -------------------------------------------------------------------------------
def test_state_carries_the_shutdown_phase_for_every_panel(rig, monkeypatch, _expose):
    app, engine, calls, _ = rig
    c = TestClient(app, client=LOCAL)
    other = TestClient(app, client=REMOTE)
    assert c.get("/api/state").json()["shutdown"] is None
    seen = []
    monkeypatch.setattr(api_system, "run_logsync", lambda: seen.append(engine.state()["shutdown"]) or True)
    assert c.post(URL, json=GO).status_code == 202
    assert c.get("/api/state").json()["shutdown"] in ("saving", "powering_off")
    assert other.get("/api/state").json()["shutdown"] in ("saving", "powering_off")      # a viewer's panel as well
    join(_expose)
    assert seen == ["saving"] and engine.state()["shutdown"] == "powering_off"


def test_failed_poweroff_reports_failed_explicitly_in_the_state(rig, monkeypatch, _expose):
    app, engine, calls, _ = rig
    monkeypatch.setattr(api_system, "run_poweroff", lambda: False)
    c = TestClient(app, client=LOCAL)
    c.post(URL, json=GO)
    join(_expose)
    assert c.get("/api/state").json()["shutdown"] == "failed"      # the panels drop the screen and say so, once
    c.post(URL, json=GO)
    join(_expose)
    assert c.get("/api/state").json()["shutdown"] == "failed"


# ---- a running self-update ----------------------------------------------------------------------------------------
def test_refused_while_an_update_runs_even_when_forced(rig, _expose):
    app, engine, calls, _ = rig
    FakeUpdater.running = True
    c = TestClient(app, client=LOCAL)
    for body in (GO, {**GO, "force": True}):
        r = c.post(URL, json=body)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "update_running" and "Update" in r.json()["detail"]["message"]
    assert calls == [] and engine.shutdown is None and c.get("/api/state").json()["shutdown"] is None
    FakeUpdater.running = False
    assert c.post(URL, json=GO).status_code == 202
    join(_expose)


# ---- an update never starts while the Pi shuts down ----------------------------------------------------------------
def test_update_install_refused_while_shutting_down(rig, monkeypatch, _expose):
    app, engine, calls, _ = rig
    c = admin(app)
    gate = __import__("threading").Event()
    monkeypatch.setattr(api_system, "run_poweroff", lambda: gate.wait(5) or True)
    assert c.post(URL, json=GO).status_code == 202
    for _ in range(100):                      # until the thread is past saving
        if _expose.last.power["state"] == "powering_off":
            break
        __import__("time").sleep(0.02)
    r = c.post("/api/system/update/install")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "shutting_down"
    gate.set()
    join(_expose)


def test_install_probe_runs_in_a_worker_thread_not_on_the_event_loop(rig, monkeypatch, _expose):
    import asyncio
    on_loop = []

    class Probe(FakeUpdater):
        def install_running(self):
            try:
                asyncio.get_running_loop()
                on_loop.append(True)
            except RuntimeError:
                on_loop.append(False)
            return False
    monkeypatch.setattr(api_system, "Updater", lambda: Probe())
    app, *_ = rig
    app2 = create_app(rig[1], "captures", data_dir=rig[3] / "data2")
    assert TestClient(app2, client=LOCAL).post(URL, json=GO).status_code == 202
    join(_expose)
    assert on_loop == [False]
