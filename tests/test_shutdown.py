"""Herunterfahren and Neu starten (issues #72, #163): who may power the Pi off or restart it, the game guards, the save before
it, and the call itself.

The real power-off and reboot never run: ``api_system.run_poweroff`` and ``run_reboot`` are replaced by a recorder,
subprocess.run by a strict fake."""
import json
import shutil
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
RESTART = "/api/system/restart"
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
    monkeypatch.setattr(api_system, "run_reboot", lambda: calls.append("reboot") or True)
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
def test_polkit_rule_allows_exactly_power_off_and_reboot():
    """The exact set of logind actions in the rule's code (#163 added the reboot): nothing else of login1, and no prefix or
    pattern match that could let more through."""
    import re
    from pathlib import Path
    rule = (Path(__file__).resolve().parent.parent / "deploy/system/50-stadionuhr.rules").read_text()
    code = "\n".join(line for line in rule.splitlines() if not line.lstrip().startswith("//"))
    assert re.findall(r"org\.freedesktop\.login1[\w.-]*", code) == ["org.freedesktop.login1.power-off", "org.freedesktop.login1.reboot"]
    for action in ("power-off", "reboot"):
        assert f'action.id === "org.freedesktop.login1.{action}"' in code
    assert not re.search(r"startsWith|\.match\(|\.test\(|substr|RegExp", code)
    comment = "\n".join(line for line in rule.splitlines() if line.lstrip().startswith("//"))
    assert "org.freedesktop.login1.reboot" in comment and "not reboot" not in comment


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_polkit_rule_answers_yes_for_the_two_logind_actions_and_the_service_user_only():
    """The rule itself, run: which logind actions polkit would allow without a password."""
    from pathlib import Path
    rule = (Path(__file__).resolve().parent.parent / "deploy/system/50-stadionuhr.rules").read_text().replace("__USER__", "pi")
    login1 = [f"org.freedesktop.login1.{a}" for a in (
        "power-off", "power-off-multiple-sessions", "power-off-ignore-inhibit", "reboot", "reboot-multiple-sessions",
        "reboot-ignore-inhibit", "halt", "suspend", "hibernate", "set-reboot-parameter", "set-reboot-to-firmware-setup",
        "set-reboot-to-boot-loader-menu", "set-self-linger", "lock-sessions", "manage")]
    js = """let rule; const polkit = {Result: {YES: 'yes', NOT_HANDLED: 'no'}, addRule: f => { rule = f; }};
%s
const ask = (id, user) => rule({id, lookup: () => undefined}, {user});
console.log(JSON.stringify(%s.map(id => [id, ask(id, 'pi'), ask(id, 'guest')])));""" % (rule, json.dumps(login1))
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, check=False)
    assert r.returncode == 0, r.stderr
    answers = json.loads(r.stdout)
    assert [a for a, mine, _ in answers if mine == "yes"] == ["org.freedesktop.login1.power-off", "org.freedesktop.login1.reboot"]
    assert all(other == "no" for _, _, other in answers)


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


# ---- Neu starten (#163): the same checks, the same save, another last command ----------------------------------------
def test_restart_saves_like_the_shutdown_and_then_reboots(rig, _expose):
    app, engine, calls, tmp = rig
    c = TestClient(app, client=LOCAL)
    assert c.post("/api/clock/start").status_code == 200 and c.post("/api/clock/stop").status_code == 200
    assert c.post("/api/score", json={"team": "home", "delta": 1}).status_code == 200
    saved = tmp / "data" / "game.json"
    saved.unlink(missing_ok=True)
    r = c.post(RESTART, json={**GO, "force": True})
    assert r.status_code == 202 and r.json()["started"] is True and r.json()["action"] == "restart"
    join(_expose)
    assert calls == ["sync", "logsync", "reboot"]                # never a power-off
    assert json.loads(saved.read_text())["home"]["score"] == 1


def test_shutdown_still_powers_off_and_says_so(rig, _expose):
    app, _, calls, _ = rig
    r = TestClient(app, client=LOCAL).post(URL, json=GO)
    assert r.json()["action"] == "poweroff"
    join(_expose)
    assert calls == ["sync", "logsync", "poweroff"]


def test_the_body_of_a_shutdown_never_turns_it_into_a_restart(rig, _expose):
    """The route decides, not a field: a page newer than a rolled-back server gets a 404 for the restart, never a power-off."""
    app, _, calls, _ = rig
    assert TestClient(app, client=LOCAL).post(URL, json={**GO, "action": "restart"}).status_code == 202
    join(_expose)
    assert calls[-1] == "poweroff"


def test_restart_permission_is_the_shutdowns(rig, _expose):
    app, _, calls, _ = rig
    viewer = TestClient(app, client=REMOTE)
    assert viewer.post(RESTART, json=GO).status_code == 401
    assert pair(app, "trainer").post(RESTART, json=GO).status_code in (401, 403)
    r = pair(app, "remote").post(RESTART, json=GO)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_allowed"
    token = token_headers(app)
    assert TestClient(app, client=REMOTE).post(RESTART, json=GO, headers=token).status_code == 403
    assert TestClient(app, client=LOCAL).post(RESTART, json=GO, headers=token).status_code == 403
    assert TestClient(app, client=LOCAL).post(RESTART, json=GO, headers={"Origin": "https://evil.example"}).status_code == 403
    assert calls == [] and _expose.last.power["state"] == "idle"
    phone = pair(app, "remote")                                  # with the PIN the phone may
    assert phone.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    assert phone.post(RESTART, json=GO).status_code == 202
    join(_expose)
    assert calls[-1] == "reboot"


def test_restart_needs_explicit_confirm(rig):
    app, _, calls, _ = rig
    c = TestClient(app, client=LOCAL)
    for body in ({}, {"confirm": False}, {"confirm": "yes"}, {"force": True}):
        r = c.post(RESTART, json=body)
        assert r.status_code == 400 and r.json()["detail"]["code"] == "not_confirmed", body
        assert "Neustart" in r.json()["detail"]["message"]
    assert c.get(RESTART).status_code in (404, 405)
    assert calls == []


def test_restart_refusals_are_the_shutdowns_with_their_own_words(rig, _expose):
    app, engine, calls, _ = rig
    c = TestClient(app, client=LOCAL)
    assert c.post("/api/clock/start").status_code == 200
    r = c.post(RESTART, json=GO)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "clock_running"
    assert "Neustart" in r.json()["detail"]["message"] and "Herunterfahren" not in r.json()["detail"]["message"]
    assert c.post("/api/clock/stop").status_code == 200
    assert c.post(RESTART, json=GO).json()["detail"]["code"] == "game_on_board"
    assert c.post(RESTART, json={**GO, "force": "true"}).status_code == 409
    FakeUpdater.running = True
    for body in (GO, {**GO, "force": True}):
        assert c.post(RESTART, json=body).status_code == 409
    assert c.post(RESTART, json={**GO, "force": True}).json()["detail"]["code"] == "update_running"
    assert calls == [] and engine.shutdown is None


def test_every_panel_learns_that_it_is_a_restart(rig, monkeypatch, _expose):
    app, engine, calls, _ = rig
    c = TestClient(app, client=LOCAL)
    other = TestClient(app, client=REMOTE)
    assert other.get("/api/state").json()["shutdown_action"] is None
    seen = []
    monkeypatch.setattr(api_system, "run_logsync", lambda: seen.append((engine.state()["shutdown"], engine.state()["shutdown_action"])) or True)
    assert c.post(RESTART, json=GO).status_code == 202
    join(_expose)
    assert seen == [("saving", "restart")]                       # from the first phase on
    s = other.get("/api/state").json()
    assert s["shutdown"] == "powering_off" and s["shutdown_action"] == "restart"


def test_failed_restart_is_reported_as_a_restart_and_a_shutdown_can_follow(rig, monkeypatch, _expose):
    app, _, calls, _ = rig
    monkeypatch.setattr(api_system, "run_reboot", lambda: calls.append("reboot") or False)
    c = TestClient(app, client=LOCAL)
    assert c.post(RESTART, json=GO).status_code == 202
    join(_expose)
    s = c.get("/api/state").json()
    assert s["shutdown"] == "failed" and s["shutdown_action"] == "restart"
    assert c.post(URL, json=GO).status_code == 202
    join(_expose)
    s = c.get("/api/state").json()
    assert calls[-1] == "poweroff" and s["shutdown"] == "powering_off" and s["shutdown_action"] == "poweroff"


def test_the_first_of_the_two_wins(rig, _expose):
    app, _, calls, _ = rig
    c = TestClient(app, client=LOCAL)
    assert c.post(RESTART, json=GO).json()["action"] == "restart"
    again = c.post(URL, json=GO)
    assert again.status_code == 202 and again.json()["action"] == "restart"      # the answer names what really runs
    join(_expose)
    assert calls.count("reboot") == 1 and "poweroff" not in calls


def test_update_install_refused_while_restarting(rig, monkeypatch, _expose):
    import threading
    app, *_ = rig
    c = admin(app)
    gate = threading.Event()
    monkeypatch.setattr(api_system, "run_reboot", lambda: gate.wait(5) or True)
    assert c.post(RESTART, json=GO).status_code == 202
    r = c.post("/api/system/update/install")
    gate.set()
    join(_expose)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "shutting_down" and "neu" in r.json()["detail"]["message"]


def test_reboot_runs_exactly_systemctl_reboot_without_a_shell_or_sudo(monkeypatch):
    seen = []

    def fake_run(args, **kw):
        seen.append((args, kw))
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(api_system.subprocess, "run", fake_run)
    assert api_system.run_reboot() is True
    args, kw = seen[0]
    assert len(seen) == 1 and args == ["systemctl", "reboot"] and "shell" not in kw and kw["timeout"] > 0


@pytest.mark.parametrize("res", [FileNotFoundError("systemctl"), subprocess.TimeoutExpired("systemctl", 20),
                                 subprocess.CompletedProcess(["systemctl"], 1, "", "Access denied")])
def test_reboot_that_did_not_start_is_false(monkeypatch, res):
    def run(*a, **k):
        if isinstance(res, Exception):
            raise res
        return res
    monkeypatch.setattr(api_system.subprocess, "run", run)
    assert api_system.run_reboot() is False
