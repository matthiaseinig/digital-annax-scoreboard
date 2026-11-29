"""Static IP address of the StadionUhr (stadionuhr/netpin.py, api_netpin.py): auth, validation, the helper's exact
argument lists (sudo -n, never a shell), the confirm on the new address and the rollback timer path."""
import json
from pathlib import Path
import subprocess

import pytest
from fastapi.testclient import TestClient

from stadionuhr import netpin as netpin_mod
from stadionuhr.engine import Engine
from stadionuhr.netpin import HELPER, Helper, NetError, NetPin, Simulated, check_static
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5555)
REMOTE = ("192.168.1.77", 4321)
NONCE = "ab" * 16
STATUS = {"interface": "eth0", "type": "ethernet", "connection": "Wired connection 1", "method": "auto",
          "address": "192.168.1.50", "prefix": 24, "gateway": "192.168.1.1", "dns": ["192.168.1.1"], "pending": None}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeHelperRun:
    """What ``sudo -n netpin-helper ...`` answers; records every argument list."""

    def __init__(self):
        self.calls, self.status, self.answers = [], dict(STATUS), {}
        self.probes, self.ping_ok, self.neigh = [], True, ""

    def __call__(self, args, timeout):
        assert isinstance(args, list) and all(isinstance(a, str) for a in args)
        if args[0] in ("ping", "ip"):                    # the gateway probe runs as the app user, never through sudo
            self.probes.append(args)
            assert timeout <= 3
            return (0 if self.ping_ok else 1, "") if args[0] == "ping" else (0, self.neigh)
        assert args[:3] == ["sudo", "-n", HELPER]
        self.calls.append(args[3:])
        cmd = args[3]
        if cmd in self.answers:
            return self.answers[cmd]
        if cmd == "status":
            return 0, json.dumps(self.status) + "\n"
        if cmd in ("apply", "dhcp"):
            self.status["pending"] = {"nonce": NONCE, "kind": cmd, "address": None, "deadline": 0}
            return 0, json.dumps({"nonce": NONCE})
        if cmd == "confirm":
            self.status["pending"] = None
            return 0, json.dumps({"confirmed": True})
        if cmd == "rollback":
            self.status["pending"] = None
            return 0, json.dumps({"rolled_back": True})
        if cmd == "reset":
            self.status["pending"] = None
            return 0, json.dumps({"reset": True, "up": True})
        raise AssertionError(args)


def build(tmp_path, net):
    engine = Engine(MockTransport(), Scoreboard())
    return create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", network=net)


def admin_client(app, **kw):
    c = TestClient(app, client=LOCAL, **kw)
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    return c


@pytest.fixture
def real(tmp_path):
    """The real Helper backend with a fake runner, and a controllable clock."""
    run, clock = FakeHelperRun(), Clock()
    net = NetPin(Helper(run=run), clock=clock)
    return build(tmp_path, net), net, run, clock


@pytest.fixture
def sim(tmp_path):
    clock = Clock()
    net = NetPin.simulated(clock=clock)
    return build(tmp_path, net), net, clock


# ---- auth ------------------------------------------------------------------------------------------------------------
def test_viewer_operator_and_token(real):
    app, _, run, _ = real
    viewer = TestClient(app, client=REMOTE)
    operator = TestClient(app, client=LOCAL)
    for c in (viewer, operator):
        assert c.get("/api/system/net").status_code == 401
        for path in ("/api/system/net/static", "/api/system/net/dhcp", "/api/system/net/revert"):
            assert c.post(path, json={"keep": True}).status_code == 401, path
    tok = admin_client(app).post("/api/admin/tokens", json={"name": "t"}).json()["token"]
    bearer = TestClient(app, client=REMOTE, headers={"Authorization": f"Bearer {tok}"})
    assert bearer.get("/api/system/net").status_code == 200                 # reading is not a credential
    for path in ("/api/system/net/static", "/api/system/net/dhcp", "/api/system/net/revert"):
        assert bearer.post(path, json={"keep": True}).status_code == 403, path
    assert not any(c[0] in ("apply", "dhcp", "rollback") for c in run.calls)


def test_cross_origin_change_is_refused(real):
    app, _, run, _ = real
    c = admin_client(app)
    r = c.post("/api/system/net/static", json={"keep": True}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    assert not any(x[0] == "apply" for x in run.calls)


# ---- validation over HTTP --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("body,code", [
    ({"address": "8.8.8.8", "prefix": 24, "gateway": "8.8.8.1", "dns": ["1.1.1.1"]}, "not_private"),
    ({"address": "192.168.1.60", "prefix": 31, "gateway": "192.168.1.1", "dns": ["1.1.1.1"]}, "bad_prefix"),
    ({"address": "192.168.1.60", "prefix": "24; reboot", "gateway": "192.168.1.1", "dns": ["1.1.1.1"]}, "bad_prefix"),
    ({"address": "192.168.1.60", "prefix": True, "gateway": "192.168.1.1", "dns": ["1.1.1.1"]}, "bad_prefix"),
    ({"address": "192.168.1.60", "prefix": 24, "gateway": "10.0.0.1", "dns": ["1.1.1.1"]}, "gateway_outside"),
    ({"address": "192.168.1.60 ipv4.method disabled", "prefix": 24, "gateway": "192.168.1.1", "dns": ["1.1.1.1"]},
     "bad_address"),
    ({"address": "192.168.1.60", "prefix": 24, "gateway": "$(reboot)", "dns": ["1.1.1.1"]}, "bad_gateway"),
    ({"address": "192.168.1.60", "prefix": 24, "gateway": "192.168.1.1", "dns": ["1.1.1.1,8.8.8.8"]}, "bad_dns"),
    ({"address": "192.168.1.60", "prefix": 24, "gateway": "192.168.1.1", "dns": ["--help"]}, "bad_dns"),
    ({"address": "192.168.1.60", "prefix": 24, "gateway": "192.168.1.1", "dns": []}, "bad_dns"),
    ({"address": "192.168.1.60", "prefix": 24, "gateway": "192.168.1.1", "dns": {"a": 1}}, "bad_dns"),
    ({"address": ["192.168.1.60"], "prefix": 24, "gateway": "192.168.1.1", "dns": ["1.1.1.1"]}, "bad_address"),
    ({}, "bad_address"),
])
def test_bad_input_is_refused_before_the_helper_runs(real, body, code):
    app, _, run, _ = real
    r = admin_client(app).post("/api/system/net/static", json=body)
    assert r.status_code == 400 and r.json()["detail"]["code"] == code, r.text
    assert not any(c[0] == "apply" for c in run.calls)


def test_not_a_json_object_is_400(real):
    app, *_ = real
    c = admin_client(app)
    assert c.post("/api/system/net/static", content=b"[1]", headers={"Content-Type": "application/json"}).status_code == 400
    assert c.post("/api/system/net/static", content=b"nope").status_code == 400


# ---- the helper's argument lists ---------------------------------------------------------------------------------
def test_manual_address_calls_the_helper_with_fixed_positions(real):
    app, net, run, _ = real
    r = admin_client(app).post("/api/system/net/static", json={"address": "192.168.1.60", "prefix": "24",
                                                               "gateway": "192.168.1.1",
                                                               "dns": ["192.168.1.1", "9.9.9.9"]})
    assert r.status_code == 202, r.text
    assert ["apply", "eth0", "192.168.1.60/24", "192.168.1.1", "192.168.1.1,9.9.9.9", "90"] in run.calls
    body = r.json()
    assert body["kind"] == "static" and body["address"] == "192.168.1.60" and body["rollback_s"] == 90
    assert body["confirm_urls"] == ["http://192.168.1.60"] and body["same_origin"] is False   # TestClient: port 80
    assert len(body["token"]) >= 20
    assert net.pending.state == "applied" and net.pending.nonce == NONCE


def test_keep_pins_the_current_lease(real):
    app, _, run, _ = real
    run.status["dns"] = ["192.168.1.1", "1.1.1.1"]
    r = admin_client(app).post("/api/system/net/static", json={"keep": True})
    assert r.status_code == 202, r.text
    assert ["apply", "eth0", "192.168.1.50/24", "192.168.1.1", "192.168.1.1,1.1.1.1", "90"] in run.calls


def test_dhcp_and_revert(real):
    app, net, run, _ = real
    c = admin_client(app)
    r = c.post("/api/system/net/dhcp", json={})
    assert r.status_code == 202 and ["dhcp", "eth0", "90"] in run.calls
    assert r.json()["same_origin"] is True
    assert c.post("/api/system/net/static", json={"keep": True}).status_code == 409    # one change at a time
    r = c.post("/api/system/net/revert", json={})
    assert r.status_code == 200 and r.json() == {"rolled_back": True}
    assert ["rollback", NONCE] in run.calls


def test_default_runner_uses_an_argument_list_and_no_shell(monkeypatch):
    seen = {}

    def fake_run(args, **kw):
        seen["args"], seen["kw"] = args, kw
        return subprocess.CompletedProcess(args, 0, '{"nonce": "%s"}' % NONCE, "")
    monkeypatch.setattr(netpin_mod.subprocess, "run", fake_run)
    h = Helper()
    out = h.apply("eth0", check_static("192.168.1.60", 24, "192.168.1.1", ["192.168.1.1"]), 90)
    assert out == {"nonce": NONCE}
    assert seen["args"] == ["sudo", "-n", HELPER, "apply", "eth0", "192.168.1.60/24", "192.168.1.1", "192.168.1.1",
                            "90"]
    assert seen["kw"]["shell"] is False and seen["kw"]["timeout"] > 0
    assert seen["kw"]["env"]["PATH"].startswith("/usr/sbin")


def test_helper_missing_or_refusing(real):
    app, _, run, _ = real
    run.answers["status"] = (1, "")                     # sudo: a password is required (no sudoers line)
    c = admin_client(app)
    st = c.get("/api/system/net").json()
    assert st["available"] is False and st["error"] == "helper_missing"
    r = c.post("/api/system/net/static", json={"keep": True})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "helper_missing"


def test_a_failed_apply_is_reported_and_nothing_waits(real):
    app, net, run, _ = real
    run.answers["apply"] = (4, '{"error": "activate_failed"}')
    c = admin_client(app)
    assert c.post("/api/system/net/static", json={"keep": True}).status_code == 202
    st = c.get("/api/system/net").json()
    assert st["pending"]["state"] == "failed" and st["pending"]["error"] == "activate_failed"
    assert c.get("/api/system/net").json()["pending"] is None                    # reported once
    run.answers.pop("apply")
    assert c.post("/api/system/net/static", json={"keep": True}).status_code == 202


# ---- confirm -----------------------------------------------------------------------------------------------------
def test_confirm_needs_the_token_and_the_new_address(real):
    app, net, run, clock = real
    token = admin_client(app).post("/api/system/net/static", json={
        "address": "192.168.1.60", "prefix": 24, "gateway": "192.168.1.1", "dns": ["192.168.1.1"]}).json()["token"]
    old = TestClient(app, client=REMOTE, base_url="http://192.168.1.50:8080")
    new = TestClient(app, client=REMOTE, base_url="http://192.168.1.60:8080")
    r = new.post("/api/system/net/confirm", content="wrong-token", headers={"Content-Type": "text/plain"})
    assert r.status_code == 404 and r.headers["access-control-allow-origin"] == "*"
    r = old.post("/api/system/net/confirm", content=token, headers={"Content-Type": "text/plain"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "wrong_address"      # still on the old address
    assert not any(c[0] == "confirm" for c in run.calls)
    r = new.post("/api/system/net/confirm", content=token, headers={"Content-Type": "text/plain"})
    assert r.status_code == 200 and r.json()["confirmed"] is True, r.text
    assert r.headers["access-control-allow-origin"] == "*"
    assert ["confirm", NONCE] in run.calls
    r = new.post("/api/system/net/confirm", json={"token": token})     # a second confirm (another base URL, a retry)
    assert r.status_code == 200 and r.json()["confirmed"] is True, r.text
    assert sum(c[0] == "confirm" for c in run.calls) == 1                # the helper confirmed once


def test_confirm_after_the_deadline_is_too_late(real):
    app, net, run, clock = real
    token = admin_client(app).post("/api/system/net/dhcp", json={}).json()["token"]
    clock.t += 91
    r = TestClient(app, client=REMOTE).post("/api/system/net/confirm", json={"token": token})
    assert r.status_code == 410 and r.json()["detail"]["code"] == "expired"
    assert not any(c[0] == "confirm" for c in run.calls)


def test_helper_rollback_wins_the_race(real):
    """The helper's timer restored the settings a moment before the confirm arrived: 410, not a false success."""
    app, net, run, clock = real
    token = admin_client(app).post("/api/system/net/dhcp", json={}).json()["token"]
    run.answers["confirm"] = (3, '{"error": "not_pending"}')
    r = TestClient(app, client=REMOTE).post("/api/system/net/confirm", json={"token": token})
    assert r.status_code == 410 and r.json()["detail"]["code"] == "expired"


def test_confirm_while_still_applying():
    clock = Clock()
    net = NetPin(Helper(run=FakeHelperRun()), clock=clock)
    p, job = net.start_dhcp()
    with pytest.raises(NetError) as e:
        net.confirm(p.token, None, REMOTE[0])
    assert e.value.code == "not_applied"
    job()
    assert net.confirm(p.token, None, REMOTE[0])["confirmed"] is True


def test_a_huge_or_binary_confirm_body_is_harmless(real):
    app, *_ = real
    c = TestClient(app, client=REMOTE)
    r = c.post("/api/system/net/confirm", content=b"\xff\xfe" * 5000)
    assert r.status_code == 413 and r.headers["access-control-allow-origin"] == "*"
    assert c.post("/api/system/net/confirm", content=b"\xff\xfe" * 256).status_code == 404      # 512 bytes: read
    assert c.post("/api/system/net/confirm", content=b"{not json").status_code == 404
    assert c.post("/api/system/net/confirm", content=b"").status_code == 404


# ---- rollback timer path (simulation: the same timing as the helper's systemd timer) ------------------------------
def test_simulated_rollback_after_the_deadline(sim):
    app, net, clock = sim
    c = admin_client(app)
    st = c.get("/api/system/net").json()
    assert st["simulated"] is True and st["method"] == "auto" and st["address"] == "192.168.178.42"
    r = c.post("/api/system/net/static", json={"address": "192.168.178.60", "prefix": 24,
                                               "gateway": "192.168.178.1", "dns": ["192.168.178.1"]})
    assert r.status_code == 202
    body = r.json()
    assert body["confirm_urls"] == [] and body["same_origin"] is True     # mock: confirm on the panel's own origin
    st = c.get("/api/system/net").json()
    assert st["address"] == "192.168.178.60" and st["method"] == "manual"
    assert st["pending"]["state"] == "applied" and st["pending"]["remaining_s"] == 90
    clock.t += 89
    assert c.get("/api/system/net").json()["pending"]["remaining_s"] == 1
    clock.t += 2
    st = c.get("/api/system/net").json()
    assert st["address"] == "192.168.178.42" and st["method"] == "auto"                 # rolled back
    assert st["pending"]["state"] == "expired"
    assert c.get("/api/system/net").json()["pending"] is None
    r = TestClient(app, client=REMOTE).post("/api/system/net/confirm", content=body["token"])
    assert r.status_code in (404, 410)


def test_simulated_confirm_keeps_the_address(sim):
    app, net, clock = sim
    c = admin_client(app)
    token = c.post("/api/system/net/static", json={"keep": True}).json()["token"]
    clock.t += 30
    r = c.post("/api/system/net/confirm", content=token)
    assert r.status_code == 200
    clock.t += 300
    st = c.get("/api/system/net").json()
    assert st["method"] == "manual" and st["address"] == "192.168.178.42"


def test_restart_inside_the_window_shows_the_helpers_pending_change(tmp_path):
    """The app restarted while a change waits: the helper still reports it, and revert still works."""
    run, clock = FakeHelperRun(), Clock()
    run.status["pending"] = {"nonce": NONCE, "kind": "static", "address": "192.168.1.60", "deadline": clock.t + 40}
    app = build(tmp_path, NetPin(Helper(run=run), clock=clock))
    c = admin_client(app)
    st = c.get("/api/system/net").json()
    assert st["pending"]["state"] == "applied" and st["pending"]["remaining_s"] == 40
    assert c.post("/api/system/net/static", json={"keep": True}).status_code == 409
    assert c.post("/api/system/net/revert", json={}).json() == {"rolled_back": True}
    assert ["rollback", NONCE] in run.calls


def test_for_platform_never_touches_the_system_off_linux(monkeypatch):
    monkeypatch.setattr(netpin_mod.sys, "platform", "darwin")
    assert isinstance(NetPin.for_platform().backend, Simulated)
    monkeypatch.setattr(netpin_mod.sys, "platform", "linux")
    assert isinstance(NetPin.for_platform().backend, Helper)


# ---- security review 2026-11-23 --------------------------------------------------------------------------------------
NEW = "http://192.168.1.60:8080"
STATIC = {"address": "192.168.1.60", "prefix": 24, "gateway": "192.168.1.1", "dns": ["192.168.1.1"]}


def post_confirm(app, token, client=REMOTE, base=NEW):
    return TestClient(app, client=client, base_url=base).post("/api/system/net/confirm", content=token,
                                                              headers={"Content-Type": "text/plain"})


def test_a_confirm_from_the_pi_itself_never_counts(real):
    """Loopback, or a connection whose peer is one of the Pi's own addresses (the old, the new, the one it arrived
    on): the touch panel would always reach itself, so that proves nothing about the network."""
    app, net, run, _ = real
    token = admin_client(app).post("/api/system/net/static", json=STATIC).json()["token"]
    for peer in ("127.0.0.1", "127.0.1.1", "::1", "::ffff:127.0.0.1", "192.168.1.60", "::ffff:192.168.1.60",
                 "192.168.1.50"):
        r = post_confirm(app, token, client=(peer, 4000))
        assert r.status_code == 403 and r.json()["detail"]["code"] == "self_confirm", (peer, r.text)
    assert not any(c[0] == "confirm" for c in run.calls)
    assert net.pending.state == "applied"
    assert post_confirm(app, token).status_code == 200


def test_a_dhcp_change_is_never_confirmed_by_the_panel_itself(real):
    app, _, run, _ = real
    token = admin_client(app).post("/api/system/net/dhcp", json={}).json()["token"]
    r = post_confirm(app, token, client=LOCAL, base="http://testserver")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "self_confirm"
    assert post_confirm(app, token, base="http://testserver").status_code == 200


def test_the_gateway_must_answer_before_a_confirm_counts(real):
    app, net, run, _ = real
    run.ping_ok = False
    token = admin_client(app).post("/api/system/net/static", json=STATIC).json()["token"]
    r = post_confirm(app, token)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "gateway_unreachable", r.text
    assert not any(c[0] == "confirm" for c in run.calls)
    assert ["ping", "-n", "-q", "-c", "1", "-W", "1", "192.168.1.1"] in run.probes
    assert ["ip", "-4", "neigh", "show", "192.168.1.1"] in run.probes
    run.neigh = "192.168.1.1 dev eth0 lladdr aa:bb:cc:dd:ee:ff STALE\n"           # an old entry proves nothing
    assert post_confirm(app, token).status_code == 409
    run.neigh = "192.168.1.1 dev eth0 lladdr aa:bb:cc:dd:ee:ff REACHABLE\n"       # ICMP filtered, ARP answered
    assert post_confirm(app, token).status_code == 200


def test_a_dhcp_confirm_probes_the_gateway_the_lease_brought(real):
    app, _, run, _ = real
    token = admin_client(app).post("/api/system/net/dhcp", json={}).json()["token"]
    run.status["gateway"] = "192.168.1.254"
    assert post_confirm(app, token, base="http://testserver").status_code == 200
    assert run.probes[-1] == ["ping", "-n", "-q", "-c", "1", "-W", "1", "192.168.1.254"]
    run.status["gateway"] = None


def test_a_dhcp_lease_without_gateway_is_not_confirmed(real):
    app, _, run, _ = real
    token = admin_client(app).post("/api/system/net/dhcp", json={}).json()["token"]
    run.status["gateway"] = None
    r = post_confirm(app, token, base="http://testserver")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "gateway_unreachable"


def test_a_second_confirm_after_the_status_forgot_the_change_is_still_confirmed(real):
    app, net, run, _ = real
    c = admin_client(app)
    token = c.post("/api/system/net/static", json=STATIC).json()["token"]
    assert post_confirm(app, token).status_code == 200
    assert c.get("/api/system/net").json()["pending"]["state"] == "confirmed"
    assert c.get("/api/system/net").json()["pending"] is None
    r = post_confirm(app, token)
    assert r.status_code == 200 and r.json()["confirmed"] is True
    assert sum(x[0] == "confirm" for x in run.calls) == 1


def test_concurrent_confirms_reach_the_helper_once():
    import threading

    class SlowConfirm(FakeHelperRun):
        def __init__(self):
            super().__init__()
            self.entered, self.gate = threading.Event(), threading.Event()

        def __call__(self, args, timeout):
            if args[3:4] == ["confirm"]:
                self.entered.set()
                assert self.gate.wait(5)
            return super().__call__(args, timeout)

    run = SlowConfirm()
    net = NetPin(Helper(run=run), clock=Clock())
    p, job = net.start_static(check_static(**STATIC))
    job()
    results = []

    def go():
        try:
            results.append(net.confirm(p.token, "192.168.1.60", REMOTE[0]))
        except NetError as e:
            results.append(e.code)
    t1 = threading.Thread(target=go)
    t1.start()
    assert run.entered.wait(5)
    t2 = threading.Thread(target=go)
    t2.start()
    t2.join(0.2)
    run.gate.set()
    t1.join(5)
    t2.join(5)
    assert [r["confirmed"] if isinstance(r, dict) else r for r in results] == [True, True], results
    assert sum(c[0] == "confirm" for c in run.calls) == 1


def test_a_failed_apply_answers_with_its_real_error_not_expired(real):
    app, _, run, _ = real
    run.answers["apply"] = (4, '{"error": "activate_failed"}')
    c = admin_client(app)
    body = c.post("/api/system/net/static", json=STATIC).json()
    r = post_confirm(app, body["token"])
    assert r.status_code == 410 and r.json()["detail"]["code"] == "activate_failed", r.text
    st = c.get("/api/system/net").json()
    assert st["pending"]["id"] == body["id"] and st["pending"]["state"] == "failed"
    st = c.get("/api/system/net").json()                 # the card's refresh took it: the dialog still finds it
    assert st["pending"] is None
    assert st["last"]["id"] == body["id"] and st["last"]["state"] == "failed"
    assert st["last"]["error"] == "activate_failed" and "token" not in st["last"]


def test_restore_failed_says_the_old_settings_were_not_restored():
    from stadionuhr.api_netpin import TEXT
    root = Path(__file__).resolve().parents[1] / "stadionuhr" / "web" / "i18n"
    de, en = (json.loads((root / f"{x}.json").read_text()) for x in ("de", "en"))
    assert "NICHT" in TEXT["restore_failed"] and "NICHT" in de["net.err.restore_failed"]
    assert "NOT" in en["net.err.restore_failed"]
    assert "neu starten" in de["net.err.restore_failed"] and "restart" in en["net.err.restore_failed"]


def test_helper_codes_are_mapped(real):
    app, _, run, _ = real
    run.answers["apply"] = (3, '{"error": "unsupported_current_settings"}')
    c = admin_client(app)
    assert c.post("/api/system/net/static", json=STATIC).status_code == 202
    st = c.get("/api/system/net").json()
    assert st["pending"]["state"] == "failed" and st["pending"]["error"] == "unsupported_current_settings"
    assert netpin_mod.HELPER_ERRORS["unsupported_current_settings"] == 409


def test_network_changes_are_refused_while_the_game_clock_runs(tmp_path):
    run, clock = FakeHelperRun(), Clock()
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data",
                     network=NetPin(Helper(run=run), clock=clock))
    c = admin_client(app)
    token = c.post("/api/system/net/dhcp", json={}).json()["token"]
    engine.board.start_clock()
    assert engine.board.clock.running
    for path, body in (("/api/system/net/static", STATIC), ("/api/system/net/static", {"keep": True}),
                       ("/api/system/net/dhcp", {}), ("/api/system/net/reset", {})):
        r = c.post(path, json=body)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "clock_running", (path, r.text)
    assert sum(x[0] in ("apply", "dhcp", "reset") for x in run.calls) == 1
    assert c.post("/api/system/net/revert", json={}).status_code == 200     # undoing is what the timer does anyway
    assert post_confirm(app, token, base="http://testserver").status_code in (404, 410)


def test_a_stuck_change_offers_revert_and_reset(real):
    """The helper still holds a backup long after the deadline (NetworkManager refused the restore)."""
    app, net, run, clock = real
    run.status["pending"] = {"nonce": NONCE, "kind": "static", "address": "192.168.1.60", "deadline": clock.t - 60}
    c = admin_client(app)
    assert c.get("/api/system/net").json()["pending"]["state"] == "stuck"
    assert c.post("/api/system/net/static", json={"keep": True}).status_code == 409
    r = c.post("/api/system/net/reset", json={})
    assert r.status_code == 200 and r.json()["reset"] is True, r.text
    assert ["reset"] in run.calls
    assert c.get("/api/system/net").json()["pending"] is None
    c.post("/api/system/net/static", json=STATIC)                        # a change of this process, then reset
    assert c.post("/api/system/net/reset", json={}).status_code == 200
    assert c.get("/api/system/net").json()["pending"]["state"] == "reset"
    r = c.post("/api/system/net/reset", json={})
    assert r.status_code == 410 and r.json()["detail"]["code"] == "not_pending"


def test_an_unconfirmed_change_whose_rollback_did_not_happen_becomes_stuck_not_expired(real):
    app, net, run, clock = real
    c = admin_client(app)
    c.post("/api/system/net/static", json=STATIC)
    run.status["pending"] = {"nonce": NONCE, "kind": "static", "address": "192.168.1.60",
                             "deadline": net.pending.deadline}
    clock.t += 91
    assert c.get("/api/system/net").json()["pending"]["state"] == "applied"      # the timer is restoring right now
    clock.t += 60
    assert c.get("/api/system/net").json()["pending"]["state"] == "stuck"
    assert c.get("/api/system/net").json()["pending"]["state"] == "stuck"        # stays until revert or reset
    run.status["pending"] = None
    assert c.get("/api/system/net").json()["pending"]["state"] == "expired"


def test_reset_while_a_change_waits_and_from_a_token_is_refused(real):
    app, _, run, _ = real
    c = admin_client(app)
    c.post("/api/system/net/static", json=STATIC)
    assert c.post("/api/system/net/reset", json={}).status_code == 200
    tok = c.post("/api/admin/tokens", json={"name": "t"}).json()["token"]
    bearer = TestClient(app, client=REMOTE, headers={"Authorization": f"Bearer {tok}"})
    assert bearer.post("/api/system/net/reset", json={}).status_code == 403
    assert TestClient(app, client=REMOTE).post("/api/system/net/reset", json={}).status_code == 401


def test_revert_reports_the_dhcp_fallback(real):
    app, _, run, _ = real
    c = admin_client(app)
    c.post("/api/system/net/dhcp", json={})
    run.answers["rollback"] = (0, '{"rolled_back": false, "fallback": "dhcp", "up": true}')
    r = c.post("/api/system/net/revert", json={})
    assert r.status_code == 200 and r.json() == {"rolled_back": False, "fallback": "dhcp"}


def test_revert_after_a_confirm_leaves_the_state_confirmed_and_says_so(real):
    app, net, run, _ = real
    c = admin_client(app)
    c.post("/api/system/net/dhcp", json={})
    net.pending.state = "confirmed"                                 # the confirm won; the revert only now arrives
    run.status["pending"] = {"nonce": NONCE, "kind": "dhcp", "address": None, "deadline": 0}
    run.answers["rollback"] = (0, '{"rolled_back": false}')
    r = c.post("/api/system/net/revert", json={})
    assert r.status_code == 200 and r.json() == {"rolled_back": False}, r.text
    assert net.pending.state == "confirmed"


def test_revert_and_reset_run_under_the_lock_of_confirm(real):
    app, net, run, _ = real
    c = admin_client(app)
    c.post("/api/system/net/dhcp", json={})
    held = []
    orig = run.__call__

    def spying(args, timeout):
        if args[:3] == ["sudo", "-n", HELPER] and args[3] in ("rollback", "reset"):
            held.append(net._lock.locked())
        return orig(args, timeout)
    net.backend.run = spying
    assert c.post("/api/system/net/revert", json={}).status_code == 200
    c.post("/api/system/net/dhcp", json={})
    assert c.post("/api/system/net/reset", json={}).status_code == 200
    assert held == [True, True], held


def test_reset_state_follows_the_helpers_answer(real):
    app, net, run, _ = real
    c = admin_client(app)
    c.post("/api/system/net/dhcp", json={})
    run.answers["reset"] = (0, '{"reset": false, "up": false}')
    r = c.post("/api/system/net/reset", json={})
    assert r.status_code == 200 and r.json() == {"reset": False, "up": False}
    assert net.pending.state != "reset"


def test_confirm_body_is_capped_while_streaming(real):
    app, *_ = real
    c = TestClient(app, client=REMOTE)
    r = c.post("/api/system/net/confirm", content=iter([b"a" * 300, b"b" * 300]))      # chunked, no length
    assert r.status_code == 413 and r.json()["detail"]["code"] == "too_large"
    r = c.post("/api/system/net/confirm", content=b"x", headers={"Content-Length": "100000"})
    assert r.status_code == 413


def test_confirm_is_rate_limited_per_client(real):
    from stadionuhr.api_netpin import CONFIRM_MAX, CONFIRM_WINDOW_S
    app, _, _, clock = real
    c = TestClient(app, client=REMOTE)
    for _ in range(CONFIRM_MAX):
        assert c.post("/api/system/net/confirm", content="nope").status_code == 404
    r = c.post("/api/system/net/confirm", content="nope")
    assert r.status_code == 429 and r.json()["detail"]["code"] == "too_many" and int(r.headers["retry-after"]) > 0
    assert r.headers["access-control-allow-origin"] == "*"
    other = TestClient(app, client=("192.168.1.78", 1))
    assert other.post("/api/system/net/confirm", content="nope").status_code == 404
    clock.t += CONFIRM_WINDOW_S + 1
    assert c.post("/api/system/net/confirm", content="nope").status_code == 404


def test_the_keep_page_for_a_phone(real):
    """The touch panel shows http://<new address>/net-keep#<token>; the phone opens it and the page sends the token.
    The token stays in the fragment (never in a request line or a log)."""
    import base64
    import hashlib
    import re
    app, *_ = real
    r = TestClient(app, client=REMOTE).get("/net-keep")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    csp = r.headers["content-security-policy"]
    script = re.search(r"<script>(.*?)</script>", r.text, re.S).group(1)
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert f"script-src 'sha256-{digest}'" in csp and "default-src 'none'" in csp and "connect-src 'self'" in csp
    assert "/api/system/net/confirm" in script and "location.hash" in script


def test_the_change_answer_carries_an_id_and_dhcp_also_lists_the_old_address(real):
    app, *_ = real
    body = admin_client(app).post("/api/system/net/dhcp", json={}).json()
    assert isinstance(body["id"], str) and body["id"] != body["token"]
    assert "http://192.168.1.50" in body["confirm_urls"]


def test_every_net_code_and_panel_key_is_translated():
    import re
    from stadionuhr.api_netpin import TEXT
    root = Path(__file__).resolve().parents[1] / "stadionuhr"
    de, en = (json.loads((root / "web" / "i18n" / f"{x}.json").read_text()) for x in ("de", "en"))
    codes = set(TEXT) | set(netpin_mod.HELPER_ERRORS) | {
        "not_pending", "expired", "not_applied", "wrong_address", "bad_backup", "self_confirm", "gateway_unreachable",
        "unsupported_current_settings", "clock_running", "too_large", "too_many"}
    for code in sorted(codes):
        assert f"net.err.{code}" in de and f"net.err.{code}" in en, code
    js = (root / "web" / "panel" / "admin-network.js").read_text()
    keys = set(re.findall(r"'(net\.[A-Za-z0-9_.]*[A-Za-z0-9_])'", js))      # every literal key, also in ternaries
    keys |= {f"net.state.{s}" for s in ("applying", "applied", "stuck", "failed", "confirmed", "expired", "reverted",
                                         "reset")}
    assert len(keys) > 40
    for key in sorted(keys):
        assert key in de and key in en, key
    for d in (de, en):
        assert not any("\u2014" in v or "\u2013" in v for k, v in d.items() if k.startswith("net."))


# ---- the peer address is the real one (uvicorn must not trust X-Forwarded-For) ------------------------------------
def _cli_uvicorn_kwargs(monkeypatch, tmp_path):
    import uvicorn

    from stadionuhr import cli

    seen = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.append(kw))
    cli.main(["serve", "--mock", "--data", str(tmp_path / "data")])
    return seen[0]


def test_serve_never_trusts_forwarded_headers(monkeypatch, tmp_path):
    kw = _cli_uvicorn_kwargs(monkeypatch, tmp_path)
    assert kw["proxy_headers"] is False and "forwarded_allow_ips" not in kw


def test_x_forwarded_for_cannot_fake_the_peer_of_a_confirm(real, monkeypatch, tmp_path):
    """A loopback request (the touch panel) claiming another client through X-Forwarded-For is still the Pi itself
    (403 self_confirm) and is counted under its real address in the rate limiter (429 after CONFIRM_MAX)."""
    import threading
    import time
    import urllib.error
    import urllib.request

    import uvicorn

    from stadionuhr.api_netpin import CONFIRM_MAX

    kw = {k: v for k, v in _cli_uvicorn_kwargs(monkeypatch, tmp_path).items() if k not in ("host", "port")}
    app, net, run, _ = real
    token = admin_client(app).post("/api/system/net/static", json=STATIC).json()["token"]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None, lifespan="off", **kw))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    try:
        for _ in range(250):
            if srv.started:
                break
            time.sleep(0.02)
        port = srv.servers[0].sockets[0].getsockname()[1]
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def confirm(i, body=token):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/system/net/confirm", data=body.encode(),
                                         headers={"Content-Type": "text/plain",
                                                  "X-Forwarded-For": f"192.168.1.{100 + i % 100}"})
            try:
                return opener.open(req, timeout=10).status
            except urllib.error.HTTPError as e:
                return e.code
        assert confirm(0) == 403                                   # not 409 wrong_address, not 200
        # the limiter counts wrong tokens only (the real one always gets through, e705455): one bucket for
        # 127.0.0.1 whatever the header says
        codes = [confirm(i, "wrong-token") for i in range(1, CONFIRM_MAX + 2)]
        assert codes[-1] == 429, codes[-3:]
        assert confirm(0) == 403                                   # the real token is still the Pi itself
        assert not any(c[0] == "confirm" for c in run.calls)
    finally:
        srv.should_exit = True
        th.join(10)


# ---- the rate limiter never forgets a client that is currently limited ---------------------------------------------
def test_limiter_eviction_spares_limited_clients_and_refuses_new_keys_when_all_are_limited():
    from stadionuhr.api_netpin import _Limiter
    clock = Clock()
    lim = _Limiter(clock, limit=2, window=60, tracked=3)
    for who in ("a", "b"):                                     # a and b are limited, c is not
        assert lim.hit(who) is None and lim.hit(who) is None and lim.hit(who) is not None
    clock.t += 1
    assert lim.hit("c") is None
    clock.t += 1
    assert lim.hit("d") is None                                # full: c (oldest non-limited) goes, a and b stay
    assert lim.hit("a") is not None and lim.hit("b") is not None
    clock.t += 1
    assert lim.hit("e") is None                                # d is the only non-limited one: evicted, not a or b
    assert lim.hit("a") is not None and lim.hit("b") is not None
    assert lim.hit("e") is None and lim.hit("e") is not None   # e is limited now too: all three are limited
    wait = lim.hit("f")
    assert wait is not None and wait >= 1                      # a new key is refused ...
    assert lim.hit("f") is not None
    clock.t += 61                                              # ... until a window expires
    assert lim.hit("f") is None


def test_a_flood_of_wrong_tokens_never_blocks_the_real_token(real):
    """Security review: the limiter refuses new addresses when its table is full of limited ones. A request with
    the real one-time token skips the limiter, so a flood from many addresses cannot block the real phone."""
    from stadionuhr.api_netpin import CONFIRM_MAX
    app, net, run, clock = real
    token = admin_client(app).post("/api/system/net/static", json={
        "address": "192.168.1.60", "prefix": 24, "gateway": "192.168.1.1", "dns": ["192.168.1.1"]}).json()["token"]
    new = TestClient(app, client=REMOTE, base_url="http://192.168.1.60:8080")
    for _ in range(CONFIRM_MAX + 5):                                  # this very address is now limited
        new.post("/api/system/net/confirm", content="wrong-token", headers={"Content-Type": "text/plain"})
    r = new.post("/api/system/net/confirm", content="wrong-token", headers={"Content-Type": "text/plain"})
    assert r.status_code == 429
    r = new.post("/api/system/net/confirm", content=token, headers={"Content-Type": "text/plain"})
    assert r.status_code == 200 and r.json()["confirmed"] is True, r.text
    assert net.knows_token(token) and not net.knows_token("wrong-token") and not net.knows_token(None)
