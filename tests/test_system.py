"""Update and Wi-Fi: unit tests with a strict fake runner. No git remote, no nmcli, no systemctl, no network.

The fake asserts every command against an expected list of exact argument lists (and timeouts where they matter)
and fails on any call that is not expected, so a stray call can never reach the real tool.
"""

import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stadionuhr import api_system
from stadionuhr import updater as up
from stadionuhr import wifi as wf
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

SHA1 = "1" * 40
SHA2 = "2" * 40
SHA3 = "3" * 40


class StrictRunner:
    """expect(args, rc, stdout, stderr, timeout=None) queues one call. Any other call fails the test."""

    def __init__(self, result_cls):
        self.result_cls = result_cls
        self.queue = []
        self.calls = []

    def expect(self, args, rc=0, out="", err="", timeout=None):
        self.queue.append((list(args), rc, out, err, timeout))
        return self

    def __call__(self, args, timeout):
        self.calls.append((list(args), timeout))
        assert isinstance(args, list) and all(isinstance(a, str) for a in args), args
        assert self.queue, f"unexpected call {args}"
        want, rc, out, err, want_timeout = self.queue.pop(0)
        assert args == want, f"\n got  {args}\n want {want}"
        assert timeout and timeout > 0, "every call needs a timeout"
        if want_timeout is not None:
            assert timeout == want_timeout
        return self.result_cls(rc, out, err)

    def done(self):
        assert not self.queue, f"expected calls not made: {self.queue}"


# =============================================================================== updater
def git(repo, *a):
    return ["git", "-C", str(repo), *a]


def make_updater(tmp_path, now=1000.0):
    run = StrictRunner(up.Result)
    u = up.Updater(repo=tmp_path / "repo", state_dir=tmp_path / "state", run=run, clock=lambda: now, version="0.3.0",
                   release_repo=lambda: ("matthiaseinig/digital-annax-scoreboard", "default"))   # not the host's config
    return u, run


TAGS = (f"{SHA2}\trefs/tags/v0.4.0\n{SHA3}\trefs/tags/v0.4.0^{{}}\n"
        f"{SHA1}\trefs/tags/v0.9.0\n{SHA2}\trefs/tags/v0.10.0\n"
        f"{SHA1}\trefs/tags/v1.0-rc1\n{SHA1}\trefs/tags/vfoo\n")


def test_parse_latest_picks_highest_numeric_tag_and_peeled_commit():
    assert up.parse_latest(TAGS)["ref"] == "v0.10.0"
    only_annotated = f"{SHA2}\trefs/tags/v0.4.0\n{SHA3}\trefs/tags/v0.4.0^{{}}\n"
    latest = up.parse_latest(only_annotated)
    assert latest == {"ref": "v0.4.0", "kind": "tag", "sha": SHA3, "commit": "3333333"}


def test_parse_latest_ignores_junk_and_falls_back_to_main():
    junk = f"{SHA1}\trefs/tags/v1.0-rc1\nnot a sha\trefs/tags/v2.0\n{SHA1}\trefs/tags/release\n"
    assert up.parse_latest(junk) is None
    assert up.parse_latest(junk, f"{SHA2}\trefs/heads/main\n") == {"ref": "main", "kind": "branch", "sha": SHA2, "commit": "2222222"}
    assert up.parse_latest("", f"{SHA2}\trefs/heads/dev\n") is None


def test_check_finds_newer_tag_and_persists(tmp_path):
    u, run = make_updater(tmp_path)
    repo = u.repo
    run.expect(git(repo, "ls-remote", "--tags", "origin", "refs/tags/v*"), out=TAGS, timeout=up.GIT_TIMEOUT_S)
    run.expect(git(repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    snap = u.check()
    run.done()
    assert snap == {"available": True, "current": {"version": "0.3.0", "commit": "1111111"},
                    "latest": {"ref": "v0.10.0", "kind": "tag", "sha": SHA2, "commit": "2222222"},
                    "checked_at": 1000.0, "error": None, "source": "git",
                    "repo": "matthiaseinig/digital-annax-scoreboard"}   # the releases API was not reachable
    assert json.loads((tmp_path / "state" / "check.json").read_text())["latest"]["ref"] == "v0.10.0"


def test_check_up_to_date_when_head_contains_latest(tmp_path):
    u, run = make_updater(tmp_path)
    run.expect(git(u.repo, "ls-remote", "--tags", "origin", "refs/tags/v*"), out=f"{SHA2}\trefs/tags/v0.4.0\n")
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=0)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA3 + "\n")
    assert u.check()["available"] is False
    run.done()


def test_check_without_tags_uses_origin_main(tmp_path):
    u, run = make_updater(tmp_path)
    run.expect(git(u.repo, "ls-remote", "--tags", "origin", "refs/tags/v*"), out="")
    run.expect(git(u.repo, "ls-remote", "origin", "refs/heads/main"), out=f"{SHA2}\trefs/heads/main\n")
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=128)   # object not known locally
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    snap = u.check()
    run.done()
    assert snap["available"] is True and snap["latest"]["ref"] == "main" and snap["latest"]["kind"] == "branch"


@pytest.mark.parametrize("stderr,rc,code", [
    ("fatal: could not read Username for 'https://github.com': terminal prompts disabled", 128, "auth"),
    ("remote: Repository not found.\nfatal: repository 'https://github.com/x/y/' not found", 128, "auth"),
    ("fatal: unable to access 'https://github.com/x/y/': Could not resolve host: github.com", 128, "network"),
    ("timeout", 124, "timeout"),
    ("not found", 127, "no_git"),
    ("fatal: something odd", 128, "git"),
])
def test_check_failure_is_a_clear_code_not_an_exception(tmp_path, stderr, rc, code):
    u, run = make_updater(tmp_path)
    run.expect(git(u.repo, "ls-remote", "--tags", "origin", "refs/tags/v*"), rc=rc, err=stderr)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    snap = u.check()
    run.done()
    assert snap["error"] == code and snap["available"] is False and snap["latest"] is None
    assert snap["error"] in up.ERROR_TEXT


def test_snapshot_reads_file_without_network(tmp_path):
    u, run = make_updater(tmp_path)
    u.state_dir.mkdir(parents=True)
    latest = {"ref": "v0.4.0", "kind": "tag", "sha": SHA2, "commit": "2222222"}
    (u.state_dir / "check.json").write_text(json.dumps({"checked_at": 5.0, "latest": latest, "error": None}))
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    snap = u.snapshot()
    run.done()
    assert snap["available"] is True and snap["checked_at"] == 5.0


def test_snapshot_without_check_file_is_empty(tmp_path):
    u, run = make_updater(tmp_path)
    run.expect(git(u.repo, "rev-parse", "HEAD"), rc=128)
    snap = u.snapshot()
    assert snap == {"available": False, "current": {"version": "0.3.0", "commit": None}, "latest": None,
                    "checked_at": None, "error": None, "source": None, "repo": None}


def seed_check(u, sha=SHA2, ref="v0.4.0"):
    u.state_dir.mkdir(parents=True, exist_ok=True)
    (u.state_dir / "check.json").write_text(json.dumps(
        {"checked_at": 5.0, "latest": {"ref": ref, "kind": "tag", "sha": sha, "commit": sha[:7]}, "error": None}))


UNIT_STATE = ["systemctl", "show", "--property=ActiveState", "--value", "stadionuhr-update.service"]


def test_install_refused_while_clock_runs_and_touches_nothing(tmp_path):
    u, run = make_updater(tmp_path)
    seed_check(u)
    with pytest.raises(up.UpdateRefused) as e:
        u.start_install(clock_running=True)
    assert e.value.code == "clock_running" and "Spieluhr" in str(e.value)
    assert run.calls == [] and not u.target_file.exists()


def test_install_refused_when_already_running(tmp_path):
    u, run = make_updater(tmp_path)
    seed_check(u)
    run.expect(UNIT_STATE, out="activating\n")
    with pytest.raises(up.UpdateRefused) as e:
        u.start_install(clock_running=False)
    assert e.value.code == "already_running"
    run.done()


def test_install_refused_without_update(tmp_path):
    u, run = make_updater(tmp_path)
    seed_check(u)
    run.expect(UNIT_STATE, out="inactive\n")
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=0)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA2 + "\n")
    with pytest.raises(up.UpdateRefused) as e:
        u.start_install(clock_running=False)
    assert e.value.code == "no_update"
    assert not u.target_file.exists()
    run.done()


def test_install_writes_target_and_starts_exactly_the_update_unit(tmp_path):
    u, run = make_updater(tmp_path)
    seed_check(u)
    run.expect(UNIT_STATE, out="inactive\n")
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    run.expect(["systemctl", "start", "--no-block", "stadionuhr-update.service"])
    out = u.start_install(clock_running=False)
    run.done()
    assert out["started"] is True
    assert u.target_file.read_text() == f"{SHA2} v0.4.0\n"


def test_install_start_failure_is_reported(tmp_path):
    u, run = make_updater(tmp_path)
    seed_check(u)
    run.expect(UNIT_STATE, out="inactive\n")
    run.expect(git(u.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    run.expect(git(u.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    run.expect(["systemctl", "start", "--no-block", "stadionuhr-update.service"], rc=1, err="Access denied")
    with pytest.raises(up.UpdateRefused) as e:
        u.start_install(clock_running=False)
    assert e.value.code == "start_failed"


def test_status_reads_result_and_log_tail(tmp_path):
    u, run = make_updater(tmp_path)
    u.state_dir.mkdir(parents=True)
    (u.state_dir / "status.json").write_text(json.dumps({"state": "rolled_back", "reason": "health_failed"}))
    (u.state_dir / "update.log").write_text("\n".join(f"line {i}" for i in range(100)))
    run.expect(UNIT_STATE, out="inactive\n")
    st = u.status()
    assert st["result"]["state"] == "rolled_back" and st["installing"] is False
    assert st["log"][0] == "line 40" and st["log"][-1] == "line 99" and len(st["log"]) == up.LOG_TAIL_LINES


def test_default_runner_never_prompts_and_survives_missing_binary(monkeypatch):
    seen = {}

    def fake_run(args, **kw):
        seen.update(kw)
        raise FileNotFoundError

    monkeypatch.setattr(up.subprocess, "run", fake_run)
    res = up.default_run(["git", "x"], 5)
    assert res.returncode == 127
    assert seen["env"]["GIT_TERMINAL_PROMPT"] == "0" and seen["timeout"] == 5 and "shell" not in seen


# =============================================================================== wifi
def nm(*a):
    return ["nmcli", *a]


DEV_SHOW = nm("-t", "-f", "GENERAL.DEVICE,GENERAL.TYPE,GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS,IP6.ADDRESS",
              "device", "show")
DEV_OUT = ("GENERAL.DEVICE:eth0\nGENERAL.TYPE:ethernet\nGENERAL.STATE:100 (connected)\nGENERAL.CONNECTION:Wired\n"
           "IP4.ADDRESS[1]:192.168.1.20/24\nIP6.ADDRESS[1]:2001\\:db8\\:1\\:\\:20/64\nIP6.ADDRESS[2]:fe80\\:\\:e/64\n\n"
           "GENERAL.DEVICE:wlan0\nGENERAL.TYPE:wifi\nGENERAL.STATE:100 (connected)\nGENERAL.CONNECTION:Halle\n"
           "IP4.ADDRESS[1]:192.168.50.10/24\nIP6.ADDRESS[1]:2001\\:db8\\:50\\:\\:10/64\nIP6.ADDRESS[2]:fe80\\:\\:a/64\n\n"
           "GENERAL.DEVICE:lo\nGENERAL.TYPE:loopback\nGENERAL.STATE:10 (unmanaged)\nGENERAL.CONNECTION:\n"
           "IP4.ADDRESS[1]:127.0.0.1/8\n")
SAVED = nm("-t", "-f", "NAME,UUID,TYPE", "connection", "show")
SAVED_OUT = "Wired:aaaa:802-3-ethernet\nHalle:uuid-halle:802-11-wireless\nCafe\\:Gast:uuid-cafe:802-11-wireless\n"


def make_wifi():
    run = StrictRunner(wf.Result)
    return wf.Wifi(run=run), run


def test_split_terse_handles_escaped_colons_and_backslashes():
    assert wf.split_terse("yes:Cafe\\:Gast:80:WPA2") == ["yes", "Cafe:Gast", "80", "WPA2"]
    assert wf.split_terse("a\\\\b:c") == ["a\\b", "c"]
    assert wf.split_terse(":x:") == ["", "x", ""]


def test_security_kind():
    assert [wf.security_kind(s) for s in ("", "--", "WPA2", "WPA2 WPA3", "WPA2 802.1X", "WPA3")] == \
        ["open", "open", "personal", "personal", "enterprise", "personal"]


def test_status_connected():
    w, run = make_wifi()
    run.expect(nm("radio", "wifi"), out="enabled\n")
    run.expect(DEV_SHOW, out=DEV_OUT)
    run.expect(nm("-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", "wlan0", "--rescan", "no"),
               out="no:Other:40:WPA2\nyes:Halle:72:WPA2\n")
    st = w.status("192.168.50.7")
    run.done()
    assert st == {"available": True, "radio": True, "connected": True, "ssid": "Halle", "signal": 72,
                  "security": "WPA2", "eth_ip": ["192.168.1.20"], "wlan_ip": ["192.168.50.10"], "client_via_wifi": True,
                  "client_network": "wifi"}


def test_status_radio_off_skips_the_list_call_and_wired_client_is_not_via_wifi():
    w, run = make_wifi()
    run.expect(nm("radio", "wifi"), out="disabled\n")
    run.expect(DEV_SHOW, out=DEV_OUT)
    st = w.status("192.168.1.99")
    run.done()
    assert st["radio"] is False and st["connected"] is False and st["ssid"] is None and st["client_via_wifi"] is False


def test_status_localhost_client_is_never_via_wifi():
    w, run = make_wifi()
    run.expect(nm("radio", "wifi"), out="disabled\n").expect(DEV_SHOW, out=DEV_OUT)
    assert w.status("127.0.0.1")["client_via_wifi"] is False


def test_scan_dedupes_sorts_and_marks_saved():
    w, run = make_wifi()
    base = ["-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", "wlan0"]
    run.expect(DEV_SHOW, out=DEV_OUT)
    run.expect(nm(*base, "--rescan", "yes"), timeout=wf.SCAN_S,
               out="no:Halle:50:WPA2\nyes:Halle:72:WPA2\nno::30:WPA2\nno:Cafe\\:Gast:90:\nno:Uni:65:WPA2 802.1X\nno:Nah:88:WPA3\n")
    run.expect(SAVED, out=SAVED_OUT)
    nets = w.scan()
    run.done()
    assert [n["ssid"] for n in nets] == ["Halle", "Cafe:Gast", "Nah", "Uni"]   # in use first, then by signal
    by = {n["ssid"]: n for n in nets}
    assert by["Halle"] == {"ssid": "Halle", "signal": 72, "security": "WPA2", "kind": "personal", "in_use": True, "saved": True}
    assert by["Cafe:Gast"]["kind"] == "open" and by["Cafe:Gast"]["saved"] is True
    assert by["Uni"]["kind"] == "enterprise" and by["Nah"]["saved"] is False


def test_scan_falls_back_to_cache_when_rescan_is_refused():
    w, run = make_wifi()
    base = ["-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", "wlan0"]
    run.expect(DEV_SHOW, out=DEV_OUT)
    run.expect(nm(*base, "--rescan", "yes"), rc=1, err="Error: Scanning not allowed immediately following previous scan.")
    run.expect(nm(*base, "--rescan", "no"), out="no:Halle:50:WPA2\n")
    run.expect(SAVED, out=SAVED_OUT)
    assert [n["ssid"] for n in w.scan()] == ["Halle"]
    run.done()


def test_scan_timeout_and_missing_nmcli():
    w, run = make_wifi()
    run.expect(DEV_SHOW, rc=127, err="not found")
    with pytest.raises(wf.WifiError) as e:
        w.scan()
    assert e.value.code == "nmcli_missing"
    w, run = make_wifi()
    base = ["-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", "wlan0"]
    run.expect(DEV_SHOW, out=DEV_OUT).expect(nm(*base, "--rescan", "yes"), rc=124).expect(nm(*base, "--rescan", "no"), rc=124)
    with pytest.raises(wf.WifiError) as e:
        w.scan()
    assert e.value.code == "timeout"


TMP_HALLE = wf.temp_name("Halle")
SEC_LIST = ["-t", "-f", "SSID,SECURITY", "device", "wifi", "list", "ifname", "wlan0", "--rescan", "no"]


def connect_prefix(run, saved_out="Wired:aaaa:802-3-ethernet\n"):
    run.expect(DEV_SHOW, out=DEV_OUT)
    run.expect(SAVED, out=saved_out)


def add_args(name, ssid, *tail, hidden="no"):
    return nm("connection", "add", "type", "wifi", "con-name", name, "ifname", "wlan0", "ssid", ssid,
              "wifi.hidden", hidden, *tail)


def up_tmp(name):
    return nm("-w", "30", "connection", "up", "id", name, "ifname", "wlan0")


def finish_ok(run, ssid, saved_after, old_uuids=()):
    run.expect(SAVED, out=saved_after)
    for u in old_uuids:
        run.expect(nm("connection", "delete", "uuid", u))
    run.expect(nm("connection", "modify", "uuid", "uuid-new", "connection.id", ssid))


def test_connect_personal_exact_arguments():
    w, run = make_wifi()
    tmp = wf.temp_name("Meine Halle")
    connect_prefix(run)
    run.expect(nm(*SEC_LIST), out="Meine Halle:WPA2\nAndere:WPA3\n")
    run.expect(add_args(tmp, "Meine Halle", "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", "geheim123"),
               timeout=wf.QUICK_S)
    run.expect(up_tmp(tmp), timeout=wf.CONNECT_S)
    finish_ok(run, "Meine Halle", f"Wired:aaaa:802-3-ethernet\n{tmp}:uuid-new:802-11-wireless\n")
    assert w.connect("Meine Halle", "geheim123") == {}
    run.done()


def test_connect_wpa3_only_network_uses_sae():
    w, run = make_wifi()
    tmp = wf.temp_name("Neu")
    connect_prefix(run)
    run.expect(nm(*SEC_LIST), out="Neu:WPA3\n")
    run.expect(add_args(tmp, "Neu", "wifi-sec.key-mgmt", "sae", "wifi-sec.psk", "geheim123"))
    run.expect(up_tmp(tmp))
    finish_ok(run, "Neu", f"{tmp}:uuid-new:802-11-wireless\n")
    w.connect("Neu", "geheim123")
    run.done()


def test_connect_hidden_and_open_network():
    w, run = make_wifi()
    tmp = wf.temp_name("Gast")
    connect_prefix(run)
    run.expect(add_args(tmp, "Gast", hidden="yes"))     # open: no security settings, hidden: no scan lookup
    run.expect(up_tmp(tmp))
    finish_ok(run, "Gast", f"{tmp}:uuid-new:802-11-wireless\n")
    w.connect("Gast", None, hidden=True)
    run.done()


def test_connect_replaces_an_older_profile_only_after_the_new_one_is_up():
    w, run = make_wifi()
    connect_prefix(run, SAVED_OUT)
    run.expect(nm(*SEC_LIST), out="Halle:WPA2\n")
    run.expect(add_args(TMP_HALLE, "Halle", "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", "neues-passwort"))
    run.expect(up_tmp(TMP_HALLE))
    finish_ok(run, "Halle", SAVED_OUT + f"{TMP_HALLE}:uuid-new:802-11-wireless\n", old_uuids=["uuid-halle"])
    w.connect("Halle", "neues-passwort")
    run.done()


def test_connect_removes_a_temporary_profile_left_by_a_crash_first():
    w, run = make_wifi()
    connect_prefix(run, SAVED_OUT + f"{TMP_HALLE}:uuid-stale:802-11-wireless\n")
    run.expect(nm("connection", "delete", "uuid", "uuid-stale"))
    run.expect(nm(*SEC_LIST), out="Halle:WPA2\n")
    run.expect(add_args(TMP_HALLE, "Halle", "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", "neues-passwort"))
    run.expect(up_tmp(TMP_HALLE))
    finish_ok(run, "Halle", SAVED_OUT + f"{TMP_HALLE}:uuid-new:802-11-wireless\n", old_uuids=["uuid-halle"])
    w.connect("Halle", "neues-passwort")
    run.done()


ENT = ["wifi-sec.key-mgmt", "wpa-eap", "802-1x.eap", "peap", "802-1x.phase2-auth", "mschapv2",
       "802-1x.identity", "max@example.invalid", "802-1x.password", "pw!"]


def test_connect_enterprise_peap_mschapv2_warns_without_server_verification():
    w, run = make_wifi()
    tmp = wf.temp_name("Uni")
    connect_prefix(run)
    run.expect(add_args(tmp, "Uni", *ENT))
    run.expect(up_tmp(tmp), timeout=wf.CONNECT_S)
    finish_ok(run, "Uni", f"{tmp}:uuid-new:802-11-wireless\n")
    assert w.connect("Uni", "pw!", username="max@example.invalid", enterprise=True) == {"warning": "server_cert_not_verified"}
    run.done()


@pytest.mark.parametrize("ca,domain,tail,warning", [
    ("system", "radius.uni.de", ["802-1x.system-ca-certs", "yes", "802-1x.domain-suffix-match", "radius.uni.de"], None),
    ("/etc/ssl/certs/uni-ca.pem", "uni.de", ["802-1x.ca-cert", "/etc/ssl/certs/uni-ca.pem",
                                             "802-1x.domain-suffix-match", "uni.de"], None),
    ("system", None, ["802-1x.system-ca-certs", "yes"], "server_cert_not_verified"),
    (None, "uni.de", ["802-1x.domain-suffix-match", "uni.de"], "server_cert_not_verified"),
])
def test_connect_enterprise_with_ca_and_domain(ca, domain, tail, warning):
    w, run = make_wifi()
    tmp = wf.temp_name("Uni")
    connect_prefix(run)
    run.expect(add_args(tmp, "Uni", *ENT, *tail))
    run.expect(up_tmp(tmp))
    finish_ok(run, "Uni", f"{tmp}:uuid-new:802-11-wireless\n")
    out = w.connect("Uni", "pw!", username="max@example.invalid", enterprise=True, ca_cert=ca, domain_suffix=domain)
    assert out == ({"warning": warning} if warning else {})
    run.done()


@pytest.mark.parametrize("ca,domain,code", [
    ("/etc/shadow", None, "bad_ca_cert"),
    ("/etc/ssl/certs/../../shadow", None, "bad_ca_cert"),
    ("relative.pem", None, "bad_ca_cert"),
    (5, None, "bad_ca_cert"),
    ("system", "-evil", "bad_domain"),
    ("system", "a b", "bad_domain"),
])
def test_connect_enterprise_validates_ca_and_domain_before_any_command(ca, domain, code):
    w, run = make_wifi()
    with pytest.raises(wf.WifiError) as e:
        w.connect("Uni", "pw", username="max", enterprise=True, ca_cert=ca, domain_suffix=domain)
    assert e.value.code == code and run.calls == []


def test_untrusted_values_stay_single_arguments():
    w, run = make_wifi()
    ssid, pw = "x; reboot $(id) --help", "a b;c|d`e`$f'\"g"
    tmp = wf.temp_name(ssid)
    connect_prefix(run)
    run.expect(nm(*SEC_LIST), out="")
    run.expect(add_args(tmp, ssid, "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", pw))
    run.expect(up_tmp(tmp))
    finish_ok(run, ssid, f"{tmp}:uuid-new:802-11-wireless\n")
    w.connect(ssid, pw)
    run.done()
    assert all(isinstance(a, list) for a, _ in run.calls)


def test_wrong_password_for_the_current_network_keeps_the_working_profile(caplog):
    """The client is on "Halle" (active on wlan0). A typo must not delete the saved Halle profile."""
    w, run = make_wifi()
    connect_prefix(run, SAVED_OUT)
    run.expect(nm(*SEC_LIST), out="Halle:WPA2\n")
    run.expect(add_args(TMP_HALLE, "Halle", "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", "TopSecret99"))
    run.expect(up_tmp(TMP_HALLE), rc=4,
               err="Error: Connection activation failed: (7) Secrets were required, but not provided. TopSecret99")
    run.expect(SAVED, out=SAVED_OUT + f"{TMP_HALLE}:uuid-new:802-11-wireless\n")
    run.expect(nm("connection", "delete", "uuid", "uuid-new"))                     # only the temporary profile
    run.expect(nm("-w", "30", "connection", "up", "uuid", "uuid-halle", "ifname", "wlan0"), timeout=wf.CONNECT_S)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(wf.WifiError) as e:
            w.connect("Halle", "TopSecret99")
    run.done()
    assert not any(a[:3] == ["nmcli", "connection", "delete"] and "uuid-halle" in a for a, _ in run.calls)
    assert e.value.code == "auth_failed" and e.value.status == 400
    assert "TopSecret99" not in repr(e.value) and "TopSecret99" not in str(e.value)
    assert "TopSecret99" not in caplog.text


def test_failed_add_deletes_nothing_and_restores_the_active_profile():
    w, run = make_wifi()
    tmp = wf.temp_name("Nah")
    connect_prefix(run, SAVED_OUT)
    run.expect(nm(*SEC_LIST), out="Nah:WPA2\n")
    run.expect(add_args(tmp, "Nah", "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", "password1"), rc=2,
               err="Error: failed to modify 802-11-wireless-security.psk: invalid")
    run.expect(SAVED, out=SAVED_OUT)
    run.expect(nm("-w", "30", "connection", "up", "uuid", "uuid-halle", "ifname", "wlan0"))
    with pytest.raises(wf.WifiError):
        w.connect("Nah", "password1")
    run.done()


@pytest.mark.parametrize("err,rc,code", [
    ("Error: No network with SSID 'X' found.", 10, "not_found"),
    ("Error: Timeout expired (30 seconds)", 3, "timeout"),
    ("", 124, "timeout"),
    ("Error: something else", 1, "connect_failed"),
])
def test_connect_error_codes(err, rc, code):
    assert wf._connect_error(wf.Result(rc, "", err)) == code


@pytest.mark.parametrize("ssid,pw,enterprise,user,code", [
    ("", "password1", False, None, "bad_ssid"),
    ("a" * 33, "password1", False, None, "bad_ssid"),
    ("ä" * 17, "password1", False, None, "bad_ssid"),   # 34 bytes
    ("bad\nname", "password1", False, None, "bad_ssid"),
    (123, "password1", False, None, "bad_ssid"),
    ("Halle", "short", False, None, "bad_password"),
    ("Halle", "x" * 64, False, None, "bad_password"),
    ("Halle", "pass\x00word1", False, None, "bad_password"),
    ("Uni", "pw", True, None, "bad_username"),
    ("Uni", "pw", True, "u\nser", "bad_username"),
    ("Uni", "", True, "max", "bad_password"),
])
def test_connect_validates_before_any_command(ssid, pw, enterprise, user, code):
    w, run = make_wifi()   # empty expectation list: any command fails the test
    with pytest.raises(wf.WifiError) as e:
        w.connect(ssid, pw, username=user, enterprise=enterprise)
    assert e.value.code == code and run.calls == []


def test_connect_accepts_64_hex_psk_and_multibyte_ssid():
    w, run = make_wifi()
    psk, ssid = "ab" * 32, "Hallé-Ä"
    tmp = wf.temp_name(ssid)
    connect_prefix(run)
    run.expect(nm(*SEC_LIST), out="Hallé-Ä:WPA2 WPA3\n")
    run.expect(add_args(tmp, ssid, "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", psk))
    run.expect(up_tmp(tmp))
    finish_ok(run, ssid, f"{tmp}:uuid-new:802-11-wireless\n")
    w.connect(ssid, psk)
    run.done()


@pytest.mark.parametrize("ip,net", [
    ("127.0.0.1", "local"), ("::1", "local"), ("::ffff:127.0.0.1", "local"),
    ("192.168.50.10", "local"), ("192.168.1.20", "local"),             # the Pi's own addresses
    ("192.168.50.7", "wifi"), ("::ffff:192.168.50.7", "wifi"), ("2001:db8:50::99", "wifi"),
    ("192.168.1.99", "wired"), ("::ffff:192.168.1.99", "wired"), ("2001:db8:1::99", "wired"),
    ("fe80::5%wlan0", "wifi"), ("fe80::5%eth0", "wired"), ("fe80::5%tun0", "unknown"), ("fe80::5", "unknown"),
    ("10.9.9.9", "unknown"), ("2001:db8:99::1", "unknown"), ("", "unknown"), (None, "unknown"), ("junk", "unknown"),
])
def test_client_network_placement(ip, net):
    nets = {"wifi": ["192.168.50.10/24", "2001:db8:50::10/64", "fe80::a/64"],
            "wired": ["192.168.1.20/24", "2001:db8:1::20/64", "fe80::e/64"]}
    assert wf.client_network(ip, nets, {"wlan0": "wifi", "eth0": "wired"}) == net


def test_connect_saved_uses_the_stored_secrets_by_uuid():
    w, run = make_wifi()
    run.expect(DEV_SHOW, out=DEV_OUT).expect(SAVED, out=SAVED_OUT)
    run.expect(nm("-w", "30", "connection", "up", "uuid", "uuid-halle", "ifname", "wlan0"), timeout=wf.CONNECT_S)
    w.connect_saved("Halle")
    run.done()


def test_connect_saved_unknown_and_failure_keep_the_profile():
    w, run = make_wifi()
    run.expect(DEV_SHOW, out=DEV_OUT).expect(SAVED, out="")
    with pytest.raises(wf.WifiError) as e:
        w.connect_saved("Halle")
    assert e.value.code == "not_saved"
    run.expect(DEV_SHOW, out=DEV_OUT).expect(SAVED, out=SAVED_OUT)
    run.expect(nm("-w", "30", "connection", "up", "uuid", "uuid-halle", "ifname", "wlan0"), rc=4, err="Error: Timeout expired")
    with pytest.raises(wf.WifiError) as e:
        w.connect_saved("Halle")   # no delete call queued: a saved network is never removed by a failed join
    assert e.value.code == "timeout" and e.value.status == 504
    run.done()


def test_forget_deletes_every_profile_of_that_name_by_uuid():
    w, run = make_wifi()
    run.expect(SAVED, out="Halle:u1:802-11-wireless\nHalle:u2:802-11-wireless\nWired:u3:802-3-ethernet\n")
    run.expect(nm("connection", "delete", "uuid", "u1")).expect(nm("connection", "delete", "uuid", "u2"))
    w.forget("Halle")
    run.done()


def test_forget_unknown_and_wired_profile_refused():
    w, run = make_wifi()
    run.expect(SAVED, out="Wired:u3:802-3-ethernet\n")
    with pytest.raises(wf.WifiError) as e:
        w.forget("Wired")   # not a wifi profile: never deletable here
    assert e.value.code == "not_saved" and e.value.status == 404


def test_radio_on_off():
    w, run = make_wifi()
    run.expect(nm("radio", "wifi", "off")).expect(nm("radio", "wifi", "on"))
    w.set_radio(False)
    w.set_radio(True)
    run.done()


def test_default_runner_uses_arg_list_timeout_and_no_shell(monkeypatch):
    seen = {}

    def fake_run(args, **kw):
        seen["args"] = args
        seen.update(kw)
        raise wf.subprocess.TimeoutExpired(args, 3)

    monkeypatch.setattr(wf.subprocess, "run", fake_run)
    res = wf.default_run(["nmcli", "radio", "wifi"], 3)
    assert res.returncode == 124 and seen["args"] == ["nmcli", "radio", "wifi"] and seen["timeout"] == 3
    assert "shell" not in seen


# =============================================================================== API
LOCAL = ("127.0.0.1", 5555)
WIFI_CLIENT = ("192.168.50.7", 4444)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    """App with strict fakes behind the system router. Returns (client, updater runner, wifi runner)."""
    urun, wrun = StrictRunner(up.Result), StrictRunner(wf.Result)
    updater = up.Updater(repo=tmp_path / "repo", state_dir=tmp_path / "state", run=urun, clock=lambda: 1000.0, version="0.3.0")
    monkeypatch.setattr(api_system, "Updater", lambda: updater)
    monkeypatch.setattr(api_system, "Wifi", lambda: wf.Wifi(run=wrun))
    engine = Engine(MockTransport(), Scoreboard())

    def client(host=LOCAL, **kw):
        app = create_app(engine, "captures", data_dir=tmp_path / "data", **kw)
        return TestClient(app, client=host)
    return client, urun, wrun, engine, updater


def admin(c):
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    return c


def test_roles(rig):
    client, urun, wrun, _, updater = rig
    viewer = client(host=("192.168.9.9", 1))
    for method, path in [("get", "/api/system/update"), ("get", "/api/system/wifi"), ("post", "/api/system/update/check"),
                         ("post", "/api/system/update/install"), ("get", "/api/system/update/status"),
                         ("get", "/api/system/wifi/networks"), ("post", "/api/system/wifi/connect"),
                         ("post", "/api/system/wifi/forget"), ("post", "/api/system/wifi/radio")]:
        assert getattr(viewer, method)(path).status_code == 401, path
    op = client()
    urun.expect(["git", "-C", str(updater.repo), "rev-parse", "HEAD"], rc=128)
    assert op.get("/api/system/update").status_code == 200   # the banner is for operators
    for method, path in [("get", "/api/system/wifi"), ("post", "/api/system/update/check"),
                         ("post", "/api/system/update/install"), ("get", "/api/system/update/status"),
                         ("get", "/api/system/wifi/networks"), ("post", "/api/system/wifi/connect"),
                         ("post", "/api/system/wifi/forget"), ("post", "/api/system/wifi/radio")]:
        r = getattr(op, method)(path, **({"json": {}} if method == "post" else {}))
        assert r.status_code == 401 and r.json() == {"detail": "admin required"}, path
    assert len(urun.calls) == 1 and wrun.calls == []   # only the banner's local rev-parse


def test_update_state_endpoint_for_operator(rig):
    client, urun, _, _, updater = rig
    seed_check(updater)
    urun.expect(git(updater.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    urun.expect(git(updater.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    body = client().get("/api/system/update").json()
    urun.done()
    assert set(body) == {"available", "current", "latest", "checked_at", "error", "error_text", "source", "repo",
                         "game_on_board"}
    assert body["game_on_board"] is False
    assert body["available"] is True and body["latest"]["ref"] == "v0.4.0" and body["current"]["version"] == "0.3.0"


def test_update_check_error_has_german_text(rig):
    client, urun, _, _, updater = rig
    urun.expect(git(updater.repo, "ls-remote", "--tags", "origin", "refs/tags/v*"), rc=128,
                err="fatal: could not read Username for 'https://github.com': terminal prompts disabled")
    urun.expect(git(updater.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    body = admin(client()).post("/api/system/update/check").json()
    assert body["error"] == "auth" and "Anmeldung" in body["error_text"] and body["available"] is False


def test_install_refused_while_game_clock_runs(rig):
    client, urun, _, engine, updater = rig
    c = admin(client())
    seed_check(updater)
    assert c.post("/api/clock/start").status_code == 200
    r = c.post("/api/system/update/install")
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "clock_running" and "Spieluhr" in r.json()["detail"]["message"]
    assert urun.calls == [] and not updater.target_file.exists()
    c.post("/api/clock/stop")


def test_install_starts_unit_when_clock_stopped(rig):
    client, urun, _, _, updater = rig
    c = admin(client())
    seed_check(updater)
    urun.expect(UNIT_STATE, out="inactive\n")
    urun.expect(git(updater.repo, "merge-base", "--is-ancestor", SHA2, "HEAD"), rc=1)
    urun.expect(git(updater.repo, "rev-parse", "HEAD"), out=SHA1 + "\n")
    urun.expect(["systemctl", "start", "--no-block", "stadionuhr-update.service"])
    r = c.post("/api/system/update/install")
    urun.done()
    assert r.status_code == 202 and r.json()["started"] is True


def test_update_status_endpoint(rig):
    client, urun, _, _, updater = rig
    updater.state_dir.mkdir(parents=True)
    (updater.state_dir / "status.json").write_text(json.dumps({"state": "ok", "reason": "ok"}))
    urun.expect(UNIT_STATE, out="inactive\n")
    body = admin(client()).get("/api/system/update/status").json()
    assert body["result"]["state"] == "ok" and body["installing"] is False and body["log"] == []


def test_wifi_status_endpoint_reports_client_via_wifi(rig):
    client, _, wrun, *_ = rig
    wrun.expect(nm("radio", "wifi"), out="disabled\n").expect(DEV_SHOW, out=DEV_OUT)
    c = admin(client(host=WIFI_CLIENT, trusted_hosts={"192.168.50.7"}))
    body = c.get("/api/system/wifi").json()
    wrun.done()
    assert body["client_via_wifi"] is True and body["radio"] is False


def test_radio_off_needs_confirmation_when_client_is_on_wifi(rig):
    client, _, wrun, *_ = rig
    c = admin(client(host=WIFI_CLIENT, trusted_hosts={"192.168.50.7"}))
    wrun.expect(nm("radio", "wifi"), out="enabled\n").expect(DEV_SHOW, out=DEV_OUT)
    wrun.expect(nm("-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", "wlan0", "--rescan", "no"),
                out="yes:Halle:72:WPA2\n")
    r = c.post("/api/system/wifi/radio", json={"on": False})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "client_via_wifi"
    wrun.expect(nm("radio", "wifi", "off"))
    assert c.post("/api/system/wifi/radio", json={"on": False, "confirm": True}).status_code == 200
    wrun.done()


def test_radio_off_from_the_panel_itself_needs_no_confirmation(rig):
    client, _, wrun, *_ = rig
    c = admin(client())
    wrun.expect(nm("radio", "wifi", "off"))   # loopback client: no status lookup at all
    assert c.post("/api/system/wifi/radio", json={"on": False}).json() == {"ok": True}
    wrun.done()


def expect_status(wrun, active=True):
    wrun.expect(nm("radio", "wifi"), out="enabled\n").expect(DEV_SHOW, out=DEV_OUT)
    wrun.expect(nm("-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", "wlan0", "--rescan", "no"),
                out="yes:Halle:72:WPA2\n" if active else "no:Halle:72:WPA2\n")


@pytest.mark.parametrize("host,code", [
    ("10.9.9.9", "client_unknown"),              # another subnet (routed, VPN): cannot tell, ask
    ("::ffff:192.168.50.7", "client_via_wifi"),  # IPv4-mapped IPv6 of a Wi-Fi client
    ("fe80::7%wlan0", "client_via_wifi"),        # link-local with zone
    ("fe80::7", "client_unknown"),
    ("192.168.1.99", None),                      # wired client: no question
])
def test_radio_off_confirmation_by_client_network(rig, host, code):
    client, _, wrun, *_ = rig
    c = admin(client(host=(host, 4444), trusted_hosts={host}))
    expect_status(wrun)
    if code:
        r = c.post("/api/system/wifi/radio", json={"on": False})
        assert r.status_code == 409 and r.json()["detail"]["code"] == code
        assert r.json()["detail"]["message"] == api_system.WIFI_TEXT[code]
    else:
        wrun.expect(nm("radio", "wifi", "off"))
        assert c.post("/api/system/wifi/radio", json={"on": False}).status_code == 200
    wrun.done()


def test_connect_from_a_wifi_client_needs_confirmation(rig):
    client, _, wrun, *_ = rig
    c = admin(client(host=WIFI_CLIENT, trusted_hosts={"192.168.50.7"}))
    expect_status(wrun)
    r = c.post("/api/system/wifi/connect", json={"ssid": "Nah", "password": "Geheimnis99"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "connect_drops_client" and "Geheimnis99" not in r.text
    expect_status(wrun)
    r = c.post("/api/system/wifi/connect", json={"ssid": "Halle", "use_saved": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "connect_drops_client"
    wrun.done()
    # confirmed: no status lookup, straight to the connect
    tmp = wf.temp_name("Halle")
    wrun.expect(DEV_SHOW, out=DEV_OUT).expect(SAVED, out=SAVED_OUT).expect(nm(*SEC_LIST), out="Halle:WPA2\n")
    wrun.expect(add_args(tmp, "Halle", "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", "Geheimnis99"))
    wrun.expect(up_tmp(tmp))
    finish_ok(wrun, "Halle", SAVED_OUT + f"{tmp}:uuid-new:802-11-wireless\n", old_uuids=["uuid-halle"])
    r = c.post("/api/system/wifi/connect", json={"ssid": "Halle", "password": "Geheimnis99", "confirm": True})
    assert r.status_code == 200 and r.json() == {"ok": True}
    wrun.done()


def test_connect_from_a_wifi_client_while_wifi_is_not_connected_needs_no_confirmation(rig):
    client, _, wrun, *_ = rig
    c = admin(client(host=("10.9.9.9", 1), trusted_hosts={"10.9.9.9"}))
    expect_status(wrun, active=False)
    wrun.expect(DEV_SHOW, out=DEV_OUT).expect(SAVED, out=SAVED_OUT)
    wrun.expect(nm("-w", "30", "connection", "up", "uuid", "uuid-halle", "ifname", "wlan0"))
    assert c.post("/api/system/wifi/connect", json={"ssid": "Halle", "use_saved": True}).json() == {"ok": True}
    wrun.done()


def test_connect_enterprise_answers_the_certificate_warning(rig):
    client, _, wrun, *_ = rig
    c = admin(client())
    tmp = wf.temp_name("Uni")
    wrun.expect(DEV_SHOW, out=DEV_OUT).expect(SAVED, out="")
    wrun.expect(add_args(tmp, "Uni", *ENT))
    wrun.expect(up_tmp(tmp))
    finish_ok(wrun, "Uni", f"{tmp}:uuid-new:802-11-wireless\n")
    r = c.post("/api/system/wifi/connect", json={"ssid": "Uni", "password": "pw!", "username": "max@example.invalid",
                                                 "enterprise": True})
    assert r.json() == {"ok": True, "warning": "server_cert_not_verified"} and "pw!" not in r.text
    wrun.done()


def test_radio_needs_an_explicit_boolean(rig):
    client, _, wrun, *_ = rig
    c = admin(client())
    for body in ({}, {"on": "false"}, {"on": None}):
        r = c.post("/api/system/wifi/radio", json=body)
        assert r.status_code == 400
    assert wrun.calls == []


def test_connect_endpoint_and_password_never_comes_back(rig):
    client, _, wrun, *_ = rig
    c = admin(client())
    tmp = wf.temp_name("Halle")
    wrun.expect(DEV_SHOW, out=DEV_OUT).expect(SAVED, out="Wired:aaaa:802-3-ethernet\n").expect(nm(*SEC_LIST), out="")
    wrun.expect(add_args(tmp, "Halle", "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", "Geheimnis99"))
    wrun.expect(up_tmp(tmp))
    finish_ok(wrun, "Halle", f"{tmp}:uuid-new:802-11-wireless\n")
    r = c.post("/api/system/wifi/connect", json={"ssid": "Halle", "password": "Geheimnis99"})
    assert r.status_code == 200 and "Geheimnis99" not in r.text
    # a malformed body must not echo the password in a 422 either
    r = c.post("/api/system/wifi/connect", json={"ssid": 123, "password": "Geheimnis99"})
    assert r.status_code == 400 and "Geheimnis99" not in r.text and r.json()["detail"]["code"] == "bad_ssid"
    r = c.post("/api/system/wifi/connect", content=b'"Geheimnis99"', headers={"content-type": "application/json"})
    assert r.status_code == 400 and "Geheimnis99" not in r.text
    wrun.done()


def test_connect_saved_endpoint(rig):
    client, _, wrun, *_ = rig
    wrun.expect(DEV_SHOW, out=DEV_OUT).expect(SAVED, out=SAVED_OUT)
    wrun.expect(nm("-w", "30", "connection", "up", "uuid", "uuid-halle", "ifname", "wlan0"))
    assert admin(client()).post("/api/system/wifi/connect", json={"ssid": "Halle", "use_saved": True}).json() == {"ok": True}
    wrun.done()


def test_connect_failure_answers_a_code(rig):
    client, _, wrun, *_ = rig
    c = admin(client())
    tmp = wf.temp_name("Halle")
    wrun.expect(DEV_SHOW, out=DEV_OUT).expect(SAVED, out="").expect(nm(*SEC_LIST), out="")
    wrun.expect(add_args(tmp, "Halle", "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", "Geheimnis99"))
    wrun.expect(up_tmp(tmp), rc=4, err="Error: Connection activation failed: Secrets were required")
    wrun.expect(SAVED, out=f"{tmp}:uuid-new:802-11-wireless\n").expect(nm("connection", "delete", "uuid", "uuid-new"))
    r = c.post("/api/system/wifi/connect", json={"ssid": "Halle", "password": "Geheimnis99"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "auth_failed" and "Geheimnis99" not in r.text


def test_networks_and_forget_endpoints(rig):
    client, _, wrun, *_ = rig
    c = admin(client())
    base = ["-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", "wlan0"]
    wrun.expect(DEV_SHOW, out=DEV_OUT).expect(nm(*base, "--rescan", "yes"), out="no:Halle:50:WPA2\n")
    wrun.expect(SAVED, out=SAVED_OUT).expect(SAVED, out=SAVED_OUT)
    body = c.get("/api/system/wifi/networks").json()
    assert body["networks"][0]["ssid"] == "Halle" and body["saved"][0] == {"name": "Halle", "uuid": "uuid-halle"}
    wrun.expect(SAVED, out=SAVED_OUT).expect(nm("connection", "delete", "uuid", "uuid-halle"))
    assert c.post("/api/system/wifi/forget", json={"name": "Halle"}).status_code == 200
    wrun.expect(SAVED, out=SAVED_OUT)
    r = c.post("/api/system/wifi/forget", json={"name": "Nope"})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_saved"
    wrun.done()


def test_wifi_without_networkmanager_is_a_clean_503(rig):
    client, _, wrun, *_ = rig
    wrun.expect(nm("radio", "wifi"), rc=127, err="not found")
    r = admin(client()).get("/api/system/wifi")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "nmcli_missing"


# =============================================================================== CLI: clock check fails closed
class _Resp:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        import io
        return io.BytesIO(self.body)

    def __exit__(self, *a):
        return False


@pytest.mark.parametrize("answer,expected", [
    (b'{"clock": {"running": true}}', True),
    (b'{"clock": {"running": false}}', False),
    (b'{"clock": {}}', None),            # not a state: nobody can say
    (b'not json', None),
    (OSError("connection refused"), None),
])
def test_clock_running_via_http_says_none_when_it_cannot_tell(monkeypatch, answer, expected):
    import urllib.request

    def fake_urlopen(url, timeout):
        assert url == "http://127.0.0.1:8080/api/state" and timeout > 0
        if isinstance(answer, Exception):
            raise answer
        return _Resp(answer)
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert up.clock_running_via_http() is expected


class _FakeUpdater:
    started = []

    def check(self):
        return {"current": {"version": "0.3.0", "commit": "1111111"}, "error": None, "available": True,
                "latest": {"ref": "v0.4.0", "commit": "2222222"}}

    def start_install(self, clock_running, game_on_board):
        self.started.append((clock_running, game_on_board))
        if clock_running:
            raise up.UpdateRefused("clock_running")
        if game_on_board:
            raise up.UpdateRefused("game_on_board")
        return {"started": True}

    def status(self):
        return {"installing": False, "result": {"state": "postponed"}, "log": ["== Result: postponed"]}


@pytest.mark.parametrize("force", [False, True])
def test_cli_update_refuses_when_the_server_does_not_answer_unless_forced(monkeypatch, capsys, force):
    from stadionuhr import cli
    _FakeUpdater.started = []
    monkeypatch.setattr(up, "Updater", _FakeUpdater)
    monkeypatch.setattr(up, "board_via_http", lambda port: None)
    monkeypatch.setattr(cli.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit) as e:
        cli.main(["update", "--wait", "5"] + (["--force"] if force else []))
    out = capsys.readouterr().out
    assert e.value.code == 1
    if force:
        assert _FakeUpdater.started == [(False, False)] and "verschoben" in out
    else:
        assert _FakeUpdater.started == [] and "antwortet nicht" in out


def test_update_force_help_says_the_root_installer_still_postpones(capsys):
    """Issue #81: --force only skips the CLI refusal; deploy/update.sh asks again and postpones when still no answer."""
    from stadionuhr import cli
    with pytest.raises(SystemExit):
        cli.main(["update", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "postpones" in text and "asks the server again" in text


@pytest.mark.parametrize("force", [False, True])
def test_cli_update_refuses_a_game_on_the_board_even_when_forced(monkeypatch, capsys, force):
    """Issue #76: the terminal command refuses like the admin route; --force only covers a server that cannot say."""
    from stadionuhr import cli
    _FakeUpdater.started = []
    monkeypatch.setattr(up, "Updater", _FakeUpdater)
    monkeypatch.setattr(up, "board_via_http", lambda port: {"clock_running": False, "game_on_board": True})
    with pytest.raises(SystemExit) as e:
        cli.main(["update", "--wait", "5"] + (["--force"] if force else []))
    out = capsys.readouterr().out
    assert e.value.code == 1 and _FakeUpdater.started == [(False, True)] and "Spiel ist auf der Tafel" in out


@pytest.mark.parametrize("answer,expected", [
    (b'{"clock": {"running": false}, "update_blocked": true}', {"clock_running": False, "game_on_board": True}),
    (b'{"clock": {"running": true}, "update_blocked": false}', {"clock_running": True, "game_on_board": False}),
    (b'{"clock": {"running": false}}', None),                  # cannot say whether a game blocks the update
    (b'{"clock": {"running": false}, "game_on_board": true}', {"clock_running": False, "game_on_board": True}),   # old server
    (b'{"clock": {"running": false}, "game_on_board": false}', {"clock_running": False, "game_on_board": False}),
    (b'{"clock": {"running": false}, "game_on_board": true, "update_blocked": false}',
     {"clock_running": False, "game_on_board": False}),                # the new field wins
    (b'{"clock": {"running": false}, "update_blocked": "no"}', None),
    (b'[1, 2]', None),
    (b'[' * 100_000 + b']' * 100_000, None),                    # deeply nested: no RecursionError escapes
    (OSError("connection refused"), None),
])
def test_board_via_http_says_none_when_it_cannot_tell(monkeypatch, answer, expected):
    import urllib.request

    def fake_urlopen(url, timeout):
        assert url == "http://127.0.0.1:8080/api/state" and timeout > 0
        if isinstance(answer, Exception):
            raise answer
        return _Resp(answer)
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert up.board_via_http() == expected


def test_board_via_http_catches_a_recursion_error_from_the_json_parser(monkeypatch):
    """Issue #81: the nesting depth that overflows json differs per Python version, so raise it deterministically."""
    import urllib.request

    def too_deep(fp):
        raise RecursionError("maximum recursion depth exceeded")
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: _Resp(b"[]"))
    monkeypatch.setattr(up.json, "load", too_deep)
    assert up.board_via_http() is None


# =============================================================================== health
from stadionuhr import health as hl  # noqa: E402


class FakeVcgencmd:
    """Strict: only ['vcgencmd', 'get_throttled'] with a 2 s timeout is accepted."""

    def __init__(self, rc=0, out="throttled=0x0\n"):
        self.rc, self.out, self.calls = rc, out, 0

    def __call__(self, args, timeout):
        assert args == ["vcgencmd", "get_throttled"], args
        assert timeout == 2.0
        self.calls += 1
        return self.rc, self.out


def fake_roots(tmp_path, temp="64200\n", meminfo="MemTotal:        3887104 kB\nMemFree:  100 kB\nMemAvailable:    2775040 kB\n",
               uptime="93784.12 351000.00\n"):
    sys_root, proc_root = tmp_path / "sys", tmp_path / "proc"
    (sys_root / "class/thermal/thermal_zone0").mkdir(parents=True, exist_ok=True)
    proc_root.mkdir(exist_ok=True)
    if temp is not None:
        (sys_root / "class/thermal/thermal_zone0/temp").write_text(temp)
    if meminfo is not None:
        (proc_root / "meminfo").write_text(meminfo)
    if uptime is not None:
        (proc_root / "uptime").write_text(uptime)
    return sys_root, proc_root


def make_health(tmp_path, run=None, clock=None, **kw):
    sys_root, proc_root = fake_roots(tmp_path, **kw)
    (tmp_path / "data").mkdir(exist_ok=True)
    return hl.Health(tmp_path / "data", sys_root=sys_root, proc_root=proc_root, run=run or FakeVcgencmd(),
                     clock=clock or (lambda: 0.0))


def test_health_full_snapshot(tmp_path):
    snap = make_health(tmp_path, run=FakeVcgencmd(out="throttled=0x50005\n")).snapshot()
    assert set(snap) == {"cpu_temp_c", "throttled", "load", "memory", "disk", "uptime_s"}
    assert snap["cpu_temp_c"] == 64.2
    assert snap["throttled"]["raw"] == "0x50005"
    assert snap["throttled"]["now"] == {"under_voltage": True, "freq_capped": False, "throttled": True, "soft_temp_limit": False}
    assert snap["throttled"]["since_boot"] == {"under_voltage": True, "freq_capped": False, "throttled": True, "soft_temp_limit": False}
    assert len(snap["load"]) == 3
    assert snap["memory"] == {"total_mb": 3796, "available_mb": 2710}
    assert snap["disk"]["free_mb"] > 0 and snap["disk"]["total_mb"] >= snap["disk"]["free_mb"]
    assert snap["uptime_s"] == 93784


def test_health_throttled_bits():
    assert hl.parse_throttled("throttled=0x0")["now"] == {k: False for k in hl.FLAGS}
    only_since = hl.parse_throttled("throttled=0x80000\n")
    assert only_since["now"]["soft_temp_limit"] is False and only_since["since_boot"]["soft_temp_limit"] is True
    now = hl.parse_throttled("throttled=0x2")
    assert now["now"]["freq_capped"] is True and now["now"]["under_voltage"] is False
    for bad in ["", "throttled=", "throttled=zz", "other=0x1", "0x1", "throttled=0x1ffffffff", "throttled=-0x1"]:
        assert hl.parse_throttled(bad) is None, bad


def test_health_missing_sources_are_none(tmp_path):
    h = make_health(tmp_path, run=FakeVcgencmd(rc=127), temp=None, meminfo=None, uptime=None)
    snap = h.snapshot()
    assert snap["cpu_temp_c"] is None and snap["throttled"] is None and snap["memory"] is None and snap["uptime_s"] is None
    assert snap["disk"] is not None


def test_health_vcgencmd_error_and_garbage(tmp_path):
    assert make_health(tmp_path, run=FakeVcgencmd(rc=1, out="throttled=0x1")).snapshot()["throttled"] is None
    assert make_health(tmp_path, run=FakeVcgencmd(out="VCHI initialization failed")).snapshot()["throttled"] is None


def test_health_garbage_files_do_not_raise(tmp_path):
    snap = make_health(tmp_path, temp="hot\n", meminfo="MemTotal: lots kB\n", uptime="soon").snapshot()
    assert snap["cpu_temp_c"] is None and snap["memory"] is None and snap["uptime_s"] is None
    assert make_health(tmp_path, meminfo="MemTotal: 1024 kB\n").snapshot()["memory"] is None   # no MemAvailable


def test_health_missing_data_dir_gives_no_disk(tmp_path):
    sys_root, proc_root = fake_roots(tmp_path)
    h = hl.Health(tmp_path / "nope", sys_root=sys_root, proc_root=proc_root, run=FakeVcgencmd())
    assert h.snapshot()["disk"] is None


def test_health_cache_two_seconds(tmp_path):
    t = [100.0]
    run = FakeVcgencmd()
    h = make_health(tmp_path, run=run, clock=lambda: t[0])
    first = h.snapshot()
    t[0] = 101.9
    assert h.snapshot() is first and run.calls == 1
    t[0] = 102.0
    h.snapshot()
    assert run.calls == 2


def test_health_default_run_never_raises(monkeypatch):
    def boom(args, **kw):
        raise FileNotFoundError(args[0])
    monkeypatch.setattr(hl.subprocess, "run", boom)
    assert hl.default_run(["vcgencmd", "get_throttled"], 2) == (127, "")

    def slow(args, **kw):
        raise hl.subprocess.TimeoutExpired(args, kw["timeout"])
    monkeypatch.setattr(hl.subprocess, "run", slow)
    assert hl.default_run(["vcgencmd", "get_throttled"], 2) == (124, "")


def test_health_endpoint_roles_and_shape(tmp_path, monkeypatch):
    engine = Engine(MockTransport(), Scoreboard())
    h = make_health(tmp_path, run=FakeVcgencmd(out="throttled=0x1\n"))
    monkeypatch.setattr(api_system, "Health", lambda *a, **k: h)

    def client(host):
        return TestClient(create_app(engine, "captures", data_dir=tmp_path / "data"), client=host)
    assert client(("192.168.9.9", 1)).get("/api/system/health").status_code == 401   # viewer
    op = client(LOCAL)
    r = op.get("/api/system/health")
    assert r.status_code == 401 and r.json() == {"detail": "admin required"}
    body = admin(op).get("/api/system/health").json()
    assert body["throttled"]["now"]["under_voltage"] is True and body["memory"]["total_mb"] == 3796


def test_health_endpoint_carries_the_setup_check_of_the_program_folder(tmp_path, monkeypatch):
    """Issue #168: ``setup`` is the kiosk and splash check for the updater's program folder and the app's data folder."""
    engine = Engine(MockTransport(), Scoreboard())
    monkeypatch.setattr(api_system, "Health", lambda *a, **k: make_health(tmp_path, run=FakeVcgencmd()))
    asked = []
    answer = {"outdated": True, "items": [{"name": "kiosk", "installed": 0, "required": 1, "outdated": True, "command": "cd /x && ./deploy/kiosk.sh"}]}
    monkeypatch.setattr(api_system.setupcheck, "check", lambda repo, data_dir=None, **kw: asked.append((repo, data_dir)) or answer)
    app = create_app(engine, "captures", data_dir=tmp_path / "data")
    body = admin(TestClient(app, client=LOCAL)).get("/api/system/health").json()
    assert body["setup"] == answer
    assert asked and asked[0][1] == tmp_path / "data" and (Path(asked[0][0]) / "deploy" / "kiosk.sh").exists()
