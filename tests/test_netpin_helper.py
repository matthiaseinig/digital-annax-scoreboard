"""deploy/netpin-helper (root, through sudo): validation at the privileged boundary, exact argument lists for nmcli,
systemd-run and systemctl (never a shell), the rollback timer, confirm against rollback, the boot rollback."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

from stadionuhr import netpin as app_netpin

ROOT = Path(__file__).resolve().parents[1]
HELPER_PATH = ROOT / "deploy" / "netpin-helper"


def load_helper():
    loader = importlib.machinery.SourceFileLoader("netpin_helper", str(HELPER_PATH))
    spec = importlib.util.spec_from_loader("netpin_helper", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


H = load_helper()
UUID = "0b1c2d3e-4f50-6172-8394-a5b6c7d8e9f0"


class FakeSystem:
    """nmcli, ip, systemd-run and systemctl as a recorder with a tiny NetworkManager model."""

    def __init__(self, method="auto", fail=()):
        self.calls: list[list[str]] = []
        self.timeouts: list[float] = []
        self.fail = set(fail)
        self.settings = {"ipv4.method": method, "ipv4.addresses": "" if method == "auto" else "192.168.1.50/24",
                         "ipv4.gateway": "" if method == "auto" else "192.168.1.1",
                         "ipv4.dns": "" if method == "auto" else "192.168.1.1", "ipv4.ignore-auto-dns": "no"}
        self.timer = None

    def __call__(self, args, timeout=20):
        assert isinstance(args, list) and all(isinstance(a, str) for a in args), args
        self.calls.append(list(args))
        self.timeouts.append(timeout)
        cmd = args[0]
        if cmd in self.fail or " ".join(args[:3]) in self.fail:
            return 1, ""
        if args[:3] == ["ip", "-4", "-o"]:
            return 0, "default via 192.168.1.1 dev eth0 proto dhcp src 192.168.1.50 metric 100\n"
        if args[:5] == ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CON-UUID", "device"]:
            return 0, f"eth0:ethernet:connected:{UUID}\nwlan0:wifi:disconnected:\nlo:loopback:connected (externally):x\n"
        if args[:2] == ["nmcli", "-g"]:
            field = args[2]
            if args[3:5] == ["connection", "show"]:
                return 0, self.settings.get(field, "") + "\n"
            dev = {"IP4.ADDRESS": "192.168.1.50/24", "IP4.GATEWAY": "192.168.1.1", "IP4.DNS": "192.168.1.1 | 9.9.9.9",
                   "GENERAL.CONNECTION": "Wired connection 1"}
            return 0, dev.get(field, "") + "\n"
        if args[:3] == ["nmcli", "connection", "modify"]:
            it = iter(args[5:])
            for k in it:
                self.settings[k] = next(it)
            return 0, ""
        if args[:4] == ["nmcli", "-w", "30", "connection"]:
            return 0, ""
        if cmd == "systemd-run":
            self.timer = args
            return 0, ""
        if cmd == "systemctl":
            return 0, ""
        raise AssertionError(f"unexpected command {args}")


def run(argv, sys_, tmp_path, capsys):
    rc = H.main(argv, run=sys_, state_dir=str(tmp_path / "state"))
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    return rc, out


# ---- validation: the same table for the helper and the app ---------------------------------------------------------
GOOD = [("192.168.1.60", 24, "192.168.1.1", ["192.168.1.1"]),
        ("10.0.0.5", 8, "10.255.255.254", ["9.9.9.9", "1.1.1.1"]),
        ("172.16.4.9", 12, "172.31.0.1", ["172.16.0.1", "8.8.8.8", "1.1.1.1"]),
        ("192.168.1.2", 30, "192.168.1.1", ["192.168.1.1"])]
BAD = [  # (address, prefix, gateway, dns, code)
    ("8.8.8.8", 24, "8.8.8.1", ["8.8.8.8"], "not_private"),            # public range
    ("100.64.0.5", 24, "100.64.0.1", ["1.1.1.1"], "not_private"),      # carrier-grade NAT is not private here
    ("169.254.1.5", 16, "169.254.0.1", ["1.1.1.1"], "not_private"),    # link-local
    ("127.0.0.5", 8, "127.0.0.1", ["1.1.1.1"], "not_private"),
    ("172.32.0.5", 16, "172.32.0.1", ["1.1.1.1"], "not_private"),      # just outside 172.16/12
    ("192.168.1.0", 24, "192.168.1.1", ["1.1.1.1"], "bad_address"),    # network address
    ("192.168.1.255", 24, "192.168.1.1", ["1.1.1.1"], "bad_address"),  # broadcast
    ("192.168.1.60", 7, "192.168.1.1", ["1.1.1.1"], "bad_prefix"),
    ("192.168.1.60", 31, "192.168.1.1", ["1.1.1.1"], "bad_prefix"),
    ("192.168.1.60", 24, "192.168.2.1", ["1.1.1.1"], "gateway_outside"),
    ("192.168.1.60", 24, "192.168.1.255", ["1.1.1.1"], "gateway_outside"),
    ("192.168.1.60", 24, "192.168.1.60", ["1.1.1.1"], "bad_gateway"),
    ("192.168.1.60", 24, "192.168.1.1", ["127.0.0.53"], "bad_dns"),
    ("192.168.1.60", 24, "192.168.1.1", ["224.0.0.1"], "bad_dns"),
    ("192.168.1.60", 24, "192.168.1.1", ["0.0.0.0"], "bad_dns"),
    ("192.168.1.60", 24, "192.168.1.1", ["255.255.255.255"], "bad_dns"),
    ("192.168.1.60", 24, "192.168.1.1", ["1.1.1.1", "8.8.8.8", "9.9.9.9", "8.8.4.4"], "bad_dns"),
    ("192.168.01.60", 24, "192.168.1.1", ["1.1.1.1"], "bad_address"),  # leading zero (octal reading elsewhere)
    ("192.168.1.256", 24, "192.168.1.1", ["1.1.1.1"], "bad_address"),
]
INJECTION = ["192.168.1.60; reboot", "192.168.1.60 ipv4.method disabled", "$(reboot)", "`id`", "--help",
             "-w", "192.168.1.60\n", "192.168.1.60\x00", "192.168.1.60,10.0.0.1", "１９２.168.1.60", "",
             "192.168.1.60/24", "0x0a.0.0.1", "192.168.1"]


@pytest.mark.parametrize("addr,prefix,gw,dns", GOOD)
def test_good_configs_pass_both_validators(addr, prefix, gw, dns):
    assert H.check_static(f"{addr}/{prefix}", gw, ",".join(dns)) == (addr, prefix, gw, dns)
    cfg = app_netpin.check_static(addr, prefix, gw, dns)
    assert (cfg.address, cfg.prefix, cfg.gateway, list(cfg.dns)) == (addr, prefix, gw, dns)


@pytest.mark.parametrize("addr,prefix,gw,dns,code", BAD)
def test_bad_configs_fail_both_validators_with_the_same_code(addr, prefix, gw, dns, code):
    with pytest.raises(H.Fail) as e:
        H.check_static(f"{addr}/{prefix}", gw, ",".join(dns))
    assert e.value.code == code and e.value.exit_code == 2
    with pytest.raises(app_netpin.NetError) as e2:
        app_netpin.check_static(addr, prefix, gw, dns)
    assert e2.value.code == code


@pytest.mark.parametrize("evil", INJECTION)
def test_injection_in_every_field_is_refused(evil, tmp_path, capsys):
    good = ("192.168.1.60/24", "192.168.1.1", "192.168.1.1")
    legit = {(0, "192.168.1.60/24"), (2, "192.168.1.60,10.0.0.1")}     # a valid address, a valid DNS list
    for pos in range(3):
        if (pos, evil) in legit:
            continue
        args = list(good)
        args[pos] = evil if pos else evil + ("/24" if "/" not in evil else "")
        sys_ = FakeSystem()
        rc, out = run(["apply", "eth0", *args, "90"], sys_, tmp_path, capsys)
        assert rc == 2 and out["error"] in {"bad_address", "bad_prefix", "bad_gateway", "bad_dns", "gateway_outside",
                                            "not_private"}, (pos, evil, out)
        assert sys_.calls == []                                   # nothing ran
    for bad_iface in ("eth0; reboot", "-a", "../eth0", "e" * 16, "", "eth0\n"):
        sys_ = FakeSystem()
        rc, out = run(["apply", bad_iface, *good, "90"], sys_, tmp_path, capsys)
        assert (rc, out["error"], sys_.calls) == (2, "bad_interface", [])
    for bad_s in ("5", "1000", "90s", "-90", "9 0", "90\n"):
        sys_ = FakeSystem()
        rc, out = run(["apply", "eth0", *good, bad_s], sys_, tmp_path, capsys)
        assert (rc, out["error"], sys_.calls) == (2, "bad_seconds", [])
    for bad_nonce in ("x", "A" * 32, "0" * 31, "0" * 32 + ";", "0" * 32 + "\n"):
        rc, out = run(["confirm", bad_nonce], FakeSystem(), tmp_path, capsys)
        assert (rc, out["error"]) == (2, "bad_nonce")
    rc, out = run(["apply", "eth0", *good], FakeSystem(), tmp_path, capsys)      # missing argument
    assert (rc, out["error"]) == (2, "usage")
    rc, out = run(["shell"], FakeSystem(), tmp_path, capsys)
    assert (rc, out["error"]) == (2, "usage")


# ---- apply, confirm, rollback -------------------------------------------------------------------------------------
def test_apply_saves_the_old_settings_starts_the_timer_then_changes(tmp_path, capsys):
    sys_ = FakeSystem()
    rc, out = run(["apply", "eth0", "192.168.1.60/24", "192.168.1.1", "192.168.1.1,9.9.9.9", "90"], sys_, tmp_path,
                  capsys)
    assert rc == 0, out
    nonce = out["nonce"]
    assert len(nonce) == 32
    backup = json.loads((tmp_path / "state" / "backup.json").read_text())
    assert backup["settings"]["ipv4.method"] == "auto" and backup["uuid"] == UUID and backup["nonce"] == nonce
    assert oct((tmp_path / "state" / "backup.json").stat().st_mode & 0o777) == "0o600"
    i_timer = sys_.calls.index(sys_.timer)
    modify = ["nmcli", "connection", "modify", "uuid", UUID, "ipv4.method", "manual", "ipv4.addresses",
              "192.168.1.60/24", "ipv4.gateway", "192.168.1.1", "ipv4.dns", "192.168.1.1,9.9.9.9",
              "ipv4.ignore-auto-dns", "yes"]
    assert sys_.calls.index(modify) > i_timer                       # the timer runs before anything changes
    assert sys_.timer == ["systemd-run", "--unit=stadionuhr-netpin-rollback", "--on-active=90s",
                          "--timer-property=AccuracySec=1s",
                          "--description=StadionUhr: undo an unconfirmed IP address change",
                          "/usr/local/lib/stadionuhr/netpin-helper", "rollback", nonce]
    assert sys_.calls[-1] == ["nmcli", "-w", "30", "connection", "up", "uuid", UUID]
    # a second change while this one waits is refused
    rc, out = run(["dhcp", "eth0", "90"], sys_, tmp_path, capsys)
    assert (rc, out["error"]) == (3, "pending")


def test_confirm_stops_the_timer_and_a_late_rollback_does_nothing(tmp_path, capsys):
    sys_ = FakeSystem()
    _, out = run(["apply", "eth0", "192.168.1.60/24", "192.168.1.1", "192.168.1.1", "90"], sys_, tmp_path, capsys)
    nonce = out["nonce"]
    rc, out = run(["confirm", nonce], sys_, tmp_path, capsys)
    assert (rc, out) == (0, {"confirmed": True})
    assert ["systemctl", "stop", "stadionuhr-netpin-rollback.timer"] in sys_.calls
    assert not (tmp_path / "state" / "backup.json").exists()
    n = len(sys_.calls)
    rc, out = run(["rollback", nonce], sys_, tmp_path, capsys)          # the timer's service was already waiting
    assert (rc, out) == (0, {"rolled_back": False}) and len(sys_.calls) == n
    assert sys_.settings["ipv4.method"] == "manual"
    rc, out = run(["confirm", nonce], sys_, tmp_path, capsys)
    assert (rc, out["error"]) == (3, "not_pending")


def test_rollback_restores_the_saved_settings_exactly(tmp_path, capsys):
    sys_ = FakeSystem(method="manual")
    before = dict(sys_.settings)
    _, out = run(["dhcp", "eth0", "90"], sys_, tmp_path, capsys)
    assert sys_.settings["ipv4.method"] == "auto" and sys_.settings["ipv4.addresses"] == ""
    rc, out2 = run(["rollback", "f" * 32], sys_, tmp_path, capsys)        # another change's timer: ignored
    assert out2 == {"rolled_back": False} and sys_.settings["ipv4.method"] == "auto"
    rc, out2 = run(["rollback", out["nonce"]], sys_, tmp_path, capsys)
    assert rc == 0 and out2["rolled_back"] is True
    assert sys_.settings == before
    assert not (tmp_path / "state" / "backup.json").exists()
    rc, out3 = run(["confirm", out["nonce"]], sys_, tmp_path, capsys)    # too late
    assert (rc, out3["error"]) == (3, "not_pending")


def test_boot_rolls_back_whatever_is_pending(tmp_path, capsys):
    sys_ = FakeSystem()
    run(["apply", "eth0", "192.168.1.60/24", "192.168.1.1", "192.168.1.1", "90"], sys_, tmp_path, capsys)
    sys2 = FakeSystem()
    sys2.settings = dict(sys_.settings)                                    # after the power cut: the new profile
    rc, out = run(["boot"], sys2, tmp_path, capsys)
    assert rc == 0 and out["rolled_back"] is True and sys2.settings["ipv4.method"] == "auto"
    rc, out = run(["boot"], FakeSystem(), tmp_path, capsys)
    assert out == {"rolled_back": False}


def test_a_failed_activation_restores_at_once(tmp_path, capsys):
    sys_ = FakeSystem(fail={"nmcli -w 30"})
    rc, out = run(["apply", "eth0", "192.168.1.60/24", "192.168.1.1", "192.168.1.1", "90"], sys_, tmp_path, capsys)
    assert (rc, out["error"]) == (4, "activate_failed")
    assert sys_.settings["ipv4.method"] == "auto"                          # restored
    assert not (tmp_path / "state" / "backup.json").exists()
    assert sys_.calls[-2:] == [["systemctl", "stop", "stadionuhr-netpin-rollback.timer"],
                               ["systemctl", "reset-failed", "stadionuhr-netpin-rollback.timer",
                                "stadionuhr-netpin-rollback.service"]]


def test_no_timer_no_change(tmp_path, capsys):
    sys_ = FakeSystem(fail={"systemd-run"})
    rc, out = run(["apply", "eth0", "192.168.1.60/24", "192.168.1.1", "192.168.1.1", "90"], sys_, tmp_path, capsys)
    assert (rc, out["error"]) == (5, "timer_failed")
    assert not any(c[:3] == ["nmcli", "connection", "modify"] for c in sys_.calls)
    assert not (tmp_path / "state" / "backup.json").exists()


def test_only_a_connected_ethernet_or_wifi_device(tmp_path, capsys):
    for iface in ("wlan0", "lo", "eth1"):
        rc, out = run(["dhcp", iface, "90"], FakeSystem(), tmp_path, capsys)
        assert (rc, out["error"]) == (3, "no_connection"), iface


def test_status_reports_the_default_route_interface(tmp_path, capsys):
    rc, out = run(["status"], FakeSystem(), tmp_path, capsys)
    assert rc == 0
    assert out == {"interface": "eth0", "type": "ethernet", "connection": "Wired connection 1", "method": "auto",
                   "address": "192.168.1.50", "prefix": 24, "gateway": "192.168.1.1",
                   "dns": ["192.168.1.1", "9.9.9.9"], "pending": None}


def test_a_tampered_backup_value_is_not_passed_to_nmcli(tmp_path):
    with pytest.raises(H.Fail):
        H.settings_args({"ipv4.method": "manual", "ipv4.addresses": "1.2.3.4/24 ipv4.method disabled"})
    with pytest.raises(H.Fail):
        H.settings_args({"ipv4.method": "--help"})


def test_the_helper_never_uses_a_shell_and_runs_as_isolated_python():
    src = HELPER_PATH.read_text()
    assert src.startswith("#!/usr/bin/python3 -I\n")
    assert "shell=True" not in src and "os.system" not in src and "popen" not in src.lower().replace("subprocess", "")
    assert "import stadionuhr" not in src and "from stadionuhr" not in src       # never the app's (user-owned) code
    assert HELPER_PATH.stat().st_mode & 0o111


def test_install_units_installs_helper_sudoers_and_boot_unit():
    units = (ROOT / "deploy" / "install-units.sh").read_text()
    assert '"$SRC/netpin-helper"' in units and "visudo -cqf" in units and "stadionuhr-netpin-boot.service" in units
    sudoers = (ROOT / "deploy" / "system" / "sudoers-stadionuhr-netpin").read_text()
    rules = [ln for ln in sudoers.splitlines() if ln and not ln.startswith("#")]
    assert rules == ["__USER__ ALL=(root) NOPASSWD: /usr/local/lib/stadionuhr/netpin-helper"]
    update = (ROOT / "deploy" / "update.sh").read_text()
    for f in ("/usr/local/lib/stadionuhr/netpin-helper", "/etc/systemd/system/stadionuhr-netpin-boot.service",
              "/etc/sudoers.d/stadionuhr-netpin"):
        assert f"  {f}\n" in update                                       # backed up and restored by an update


# ---- security review 2026-11-23: never stuck, refuse what cannot be restored, durable state -------------------------
DHCP_MODIFY = ["nmcli", "connection", "modify", "uuid", UUID, "ipv4.method", "auto", "ipv4.addresses", "",
               "ipv4.gateway", "", "ipv4.dns", "", "ipv4.ignore-auto-dns", "no"]
APPLY = ["apply", "eth0", "192.168.1.60/24", "192.168.1.1", "192.168.1.1", "90"]


@pytest.mark.parametrize("key,value", [("ipv4.method", "weird"), ("ipv4.method", ""),
                                       ("ipv4.gateway", "fe80::1"), ("ipv4.dns", "dns.example")])
def test_apply_refuses_up_front_when_the_current_settings_could_not_be_restored(key, value, tmp_path, capsys):
    sys_ = FakeSystem(method="manual")
    sys_.settings[key] = value
    for argv in (APPLY, ["dhcp", "eth0", "90"]):
        rc, out = run(argv, sys_, tmp_path, capsys)
        assert (rc, out["error"]) == (3, "unsupported_current_settings"), (key, value, argv)
        assert not (tmp_path / "state" / "backup.json").exists()
        assert sys_.timer is None
        assert not any(c[:3] == ["nmcli", "connection", "modify"] for c in sys_.calls)


def _write_backup(tmp_path, data):
    d = tmp_path / "state"
    d.mkdir(exist_ok=True)
    (d / "backup.json").write_text(data if isinstance(data, str) else json.dumps(data))


@pytest.mark.parametrize("argv", [["rollback", "c" * 32], ["boot"]])
def test_a_bad_backup_falls_back_to_dhcp_and_clears_the_pending_state(argv, tmp_path, capsys):
    sys_ = FakeSystem(method="manual")
    _write_backup(tmp_path, {"nonce": "c" * 32, "kind": "static", "uuid": UUID, "iface": "eth0",
                             "settings": {"ipv4.method": "manual", "ipv4.addresses": "1.2.3.4/24 ipv4.method x"}})
    rc, out = run(argv, sys_, tmp_path, capsys)
    assert rc == 0 and out == {"rolled_back": False, "fallback": "dhcp", "up": True}, out
    assert DHCP_MODIFY in sys_.calls
    assert sys_.settings["ipv4.method"] == "auto"
    assert not (tmp_path / "state" / "backup.json").exists()                 # not stuck: a new change may start
    rc, out = run(APPLY, sys_, tmp_path, capsys)
    assert rc == 0, out


@pytest.mark.parametrize("argv", [["rollback", "c" * 32], ["boot"]])
def test_an_unreadable_backup_falls_back_to_dhcp_on_the_default_route_device(argv, tmp_path, capsys):
    sys_ = FakeSystem(method="manual")
    _write_backup(tmp_path, "{not json")
    rc, out = run(argv, sys_, tmp_path, capsys)     # an unreadable backup has no nonce: any rollback cleans it up
    assert rc == 0 and out == {"rolled_back": False, "fallback": "dhcp", "up": True}, out
    assert DHCP_MODIFY in sys_.calls
    assert not (tmp_path / "state" / "backup.json").exists()


def test_a_failed_fallback_keeps_the_backup_and_the_timer(tmp_path, capsys):
    sys_ = FakeSystem(method="manual", fail={"nmcli connection modify"})
    _write_backup(tmp_path, {"nonce": "c" * 32, "uuid": UUID, "settings": {"ipv4.method": "--help"}})
    rc, out = run(["rollback", "c" * 32], sys_, tmp_path, capsys)
    assert (rc, out["error"]) == (4, "restore_failed")
    assert (tmp_path / "state" / "backup.json").exists()                   # a later reset or boot tries again
    assert ["systemctl", "stop", "stadionuhr-netpin-rollback.timer"] not in sys_.calls


def test_a_failed_reset_keeps_the_good_backup_and_the_timer(tmp_path, capsys):
    sys_ = FakeSystem()
    _, out = run(APPLY, sys_, tmp_path, capsys)
    sys_.fail.add("nmcli connection modify")
    sys_.calls.clear()
    rc, out2 = run(["reset"], sys_, tmp_path, capsys)
    assert (rc, out2["error"]) == (4, "restore_failed")
    assert (tmp_path / "state" / "backup.json").exists()                   # rollback or boot still undo the address
    assert not any(c[:2] == ["systemctl", "stop"] for c in sys_.calls)
    sys_.fail.discard("nmcli connection modify")
    rc, out3 = run(["boot"], sys_, tmp_path, capsys)                       # and they can
    assert rc == 0 and out3["rolled_back"] is True
    assert not (tmp_path / "state" / "backup.json").exists()


def test_a_failed_restore_of_a_good_backup_says_restore_failed_and_keeps_it(tmp_path, capsys):
    sys_ = FakeSystem()
    _, out = run(APPLY, sys_, tmp_path, capsys)
    sys_.fail.add("nmcli connection modify")
    rc, out2 = run(["rollback", out["nonce"]], sys_, tmp_path, capsys)
    assert (rc, out2["error"]) == (4, "restore_failed")
    assert (tmp_path / "state" / "backup.json").exists()                     # "Rückgängig" or the boot unit retry


def test_reset_sets_dhcp_at_once_and_clears_whatever_is_pending(tmp_path, capsys):
    sys_ = FakeSystem()
    _, out = run(APPLY, sys_, tmp_path, capsys)
    sys_.timer = None
    rc, out = run(["reset"], sys_, tmp_path, capsys)
    assert rc == 0 and out == {"reset": True, "up": True}, out
    assert sys_.calls[-4:] == [DHCP_MODIFY, ["nmcli", "-w", "30", "connection", "up", "uuid", UUID],
                               ["systemctl", "stop", "stadionuhr-netpin-rollback.timer"],
                               ["systemctl", "reset-failed", "stadionuhr-netpin-rollback.timer",
                                "stadionuhr-netpin-rollback.service"]]
    assert sys_.timer is None                                                 # the escape hatch has no timer
    assert not (tmp_path / "state" / "backup.json").exists()
    rc, out = run(["reset", "eth0"], sys_, tmp_path, capsys)
    assert (rc, out["error"]) == (2, "usage")


def test_reset_with_a_broken_backup_uses_the_default_route_device(tmp_path, capsys):
    sys_ = FakeSystem(method="manual")
    _write_backup(tmp_path, "{not json")
    rc, out = run(["reset"], sys_, tmp_path, capsys)
    assert rc == 0 and out["reset"] is True and DHCP_MODIFY in sys_.calls
    assert not (tmp_path / "state" / "backup.json").exists()


def test_the_state_directory_is_fsynced_after_the_backup_is_created_and_removed(tmp_path, capsys, monkeypatch):
    import os
    import stat
    synced = []
    real_fsync = os.fsync

    def spy(fd):
        synced.append("dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file")
        return real_fsync(fd)
    monkeypatch.setattr(H.os, "fsync", spy)
    sys_ = FakeSystem()
    _, out = run(APPLY, sys_, tmp_path, capsys)
    assert synced == ["file", "dir"], synced                   # the data, then the rename in the directory
    synced.clear()
    run(["confirm", out["nonce"]], sys_, tmp_path, capsys)
    assert synced == ["dir"], synced                           # the unlink
