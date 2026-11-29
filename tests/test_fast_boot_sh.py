"""deploy/fast-boot.sh (issue #69): opt-in service trimming. systemctl is a fake that keeps its state in a folder."""

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "deploy" / "fast-boot.sh"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

FAKE = """#!/usr/bin/env bash
d="$FAKE_UNITS"
case "$1" in
  is-enabled) [ -e "$d/$2" ] && echo enabled || { echo disabled; exit 1; } ;;
  disable) echo "disable $2" >> "$d/log"; rm -f "$d/$2" ;;
  enable) echo "enable $2" >> "$d/log"; [ -e "$d/fail-enable-$2" ] && exit 1; : > "$d/$2" ;;
esac
"""


@pytest.fixture
def env(tmp_path):
    units, state = tmp_path / "units", tmp_path / "state"
    units.mkdir()
    fake = tmp_path / "systemctl"
    fake.write_text(FAKE)
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    for u in ("NetworkManager-wait-online.service", "cups.service", "bluetooth.service", "ssh.service",
              "NetworkManager.service", "stadionuhr.service"):
        (units / u).touch()
    return units, state, {**os.environ, "FAKE_UNITS": str(units), "FASTBOOT_STATE": str(state),
                          "FASTBOOT_SYSTEMCTL": str(fake)}


def run(env, *args):
    return subprocess.run(["bash", str(SCRIPT), *args], env=env[2], capture_output=True, text=True, timeout=30)


def test_bash_syntax():
    assert subprocess.run(["bash", "-n", str(SCRIPT)]).returncode == 0


def test_dry_run_changes_nothing(env):
    p = run(env, "--dry-run")
    assert p.returncode == 0, p.stderr
    assert "would disable NetworkManager-wait-online.service" in p.stdout and "would disable cups.service" in p.stdout
    assert not (env[0] / "log").exists() and not env[1].exists()


def test_disables_only_the_unneeded_services_and_never_the_protected_ones(env):
    p = run(env)
    assert p.returncode == 0, p.stderr
    units = env[0]
    for gone in ("NetworkManager-wait-online.service", "cups.service"):
        assert not (units / gone).exists()
    for kept in ("bluetooth.service", "ssh.service", "NetworkManager.service", "stadionuhr.service"):
        assert (units / kept).exists(), kept


def test_bluetooth_only_with_the_flag(env):
    assert run(env, "--bluetooth").returncode == 0
    assert not (env[0] / "bluetooth.service").exists()
    assert (env[0] / "ssh.service").exists()


def test_second_run_does_nothing_and_restore_enables_exactly_what_was_disabled(env):
    assert run(env).returncode == 0
    p = run(env)
    assert "Nothing to do" in p.stdout
    assert (env[1] / "disabled").read_text().splitlines() == ["NetworkManager-wait-online.service", "cups.service"]
    assert run(env, "--restore").returncode == 0
    assert (env[0] / "NetworkManager-wait-online.service").exists() and (env[0] / "cups.service").exists()
    assert not (env[1] / "disabled").exists()
    assert "enable ssh" not in (env[0] / "log").read_text()


def test_restore_without_a_record_is_a_no_op(env):
    p = run(env, "--restore")
    assert p.returncode == 0 and "Nothing to restore" in p.stdout


def test_unknown_option_fails(env):
    assert run(env, "--nuke").returncode == 1


def test_failed_re_enable_keeps_the_unit_in_the_record_and_fails(env):
    assert run(env).returncode == 0
    (env[0] / "fail-enable-cups.service").touch()
    p = run(env, "--restore")
    assert p.returncode == 1 and "could not enable cups.service" in p.stdout
    assert (env[0] / "NetworkManager-wait-online.service").exists()
    assert (env[1] / "disabled").read_text().splitlines() == ["cups.service"]
    (env[0] / "fail-enable-cups.service").unlink()
    assert run(env, "--restore").returncode == 0
    assert not (env[1] / "disabled").exists()


@pytest.mark.parametrize("name", ["ssh", "NetworkManager", "stadionuhr", "rpi-connect", "sshd", "ssh.service", "display-manager", "display-manager.service", "lightdm"])
def test_protected_names_with_or_without_suffix(env, name):
    src = SCRIPT.read_text()
    probe = src[src.index("protected()"):src.index("for a in")]
    p = subprocess.run(["bash", "-c", probe + f'\nprotected "{name}"'], capture_output=True)
    assert p.returncode == 0, name
    p = subprocess.run(["bash", "-c", probe + '\nprotected "cups"'], capture_output=True)
    assert p.returncode == 1
