"""Deploy files of the soundboard: the PipeWire runtime dir of the service user (not of root)."""
import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UNITS = ("deploy/stadionuhr.service",)


@pytest.mark.parametrize("unit", UNITS)
def test_units_take_the_uid_of_the_service_user_not_the_managers(unit):
    text = (ROOT / unit).read_text()
    # %U in a system unit is the UID of the service manager (root, 0): /run/user/0 has no PipeWire of the pi user
    assert "%U" not in text
    assert re.search(r"^Environment=XDG_RUNTIME_DIR=/run/user/__UID__$", text, re.M)


def fake_bin(tmp_path, uid="1000"):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "id").write_text(f'#!/bin/sh\nif [ "$1" = "-u" ]; then echo {uid}; else exec /usr/bin/id "$@"; fi\n')
    (bindir / "id").chmod(0o755)
    return bindir


def test_install_units_renders_the_numeric_uid_of_the_service_user(tmp_path):
    if os.geteuid() != 0:
        pytest.skip("install-units.sh uses install -o root")
    bindir = fake_bin(tmp_path, uid="1001")
    log = tmp_path / "calls.log"
    for name in ("systemctl", "runuser"):
        (bindir / name).write_text(f'#!/bin/sh\necho "{name} $*" >> "{log}"\n')
        (bindir / name).chmod(0o755)
    dest, app = tmp_path / "dest", tmp_path / "app"
    app.mkdir()
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "SU_DESTDIR": str(dest)}
    p = subprocess.run(["bash", str(ROOT / "deploy/install-units.sh"), str(app), "pi", "https://github.com/example/x.git"],
                       env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
    svc = (dest / "etc/systemd/system/stadionuhr.service").read_text()
    assert "Environment=XDG_RUNTIME_DIR=/run/user/1001\n" in svc and "__UID__" not in svc and "%U" not in svc


def test_install_units_refuses_a_non_numeric_uid(tmp_path):
    if os.geteuid() != 0:
        pytest.skip("install-units.sh uses install -o root")
    bindir = fake_bin(tmp_path, uid="abc")
    for name in ("systemctl", "runuser"):
        (bindir / name).write_text("#!/bin/sh\nexit 0\n")
        (bindir / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "SU_DESTDIR": str(tmp_path / "dest")}
    p = subprocess.run(["bash", str(ROOT / "deploy/install-units.sh"), str(tmp_path), "pi", "https://github.com/e/x.git"],
                       env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode != 0 and not (tmp_path / "dest/etc/systemd/system/stadionuhr.service").exists()


def test_install_units_removes_the_old_spotify_service_and_rule(tmp_path):
    if os.geteuid() != 0:
        pytest.skip("install-units.sh uses install -o root")
    bindir = fake_bin(tmp_path)
    log = tmp_path / "calls.log"
    for name in ("systemctl", "runuser"):
        (bindir / name).write_text(f'#!/bin/sh\necho "{name} $*" >> "{log}"\n')
        (bindir / name).chmod(0o755)
    dest, app = tmp_path / "dest", tmp_path / "app"
    app.mkdir()
    unit = dest / "etc/systemd/system/stadionuhr-spotify.service"
    rule = dest / "etc/polkit-1/rules.d/51-stadionuhr-spotify.rules"
    for f in (unit, rule):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("old\n")
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "SU_DESTDIR": str(dest)}
    for run in (1, 2):                                  # idempotent: the second run has nothing to remove
        p = subprocess.run(["bash", str(ROOT / "deploy/install-units.sh"), str(app), "pi", "https://github.com/e/x.git"],
                           env=env, capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stdout + p.stderr
        assert not unit.exists() and not rule.exists()
    calls = log.read_text().splitlines()
    assert calls.count("systemctl disable --now stadionuhr-spotify.service") == 1, calls


def test_the_old_spotify_data_folder_is_removed_at_start(tmp_path):
    from stadionuhr.sound.daemon import remove_old_spotify_data
    old = tmp_path / "spotify" / "cache"
    old.mkdir(parents=True)
    (old / "credentials.json").write_text("{}")
    keep = tmp_path / "sounds"
    keep.mkdir()
    remove_old_spotify_data(tmp_path)
    assert not (tmp_path / "spotify").exists() and keep.is_dir()
    remove_old_spotify_data(tmp_path)                    # nothing left: no error
