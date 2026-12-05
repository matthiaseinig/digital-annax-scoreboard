"""The kiosk and boot splash setup against the release (issue #168): stadionuhr/setupcheck.py (its answer is part of
GET /api/system/health, tested in tests/test_system.py). The scripts that write the markers are tested in tests/test_kiosk_sh.py and tests/test_splash_sh.py."""

from pathlib import Path

from stadionuhr import setupcheck

ROOT = Path(__file__).resolve().parents[1]


class Pi:
    """A program folder with version files, a data folder, a home and a Plymouth themes folder, all in tmp_path."""

    def __init__(self, tmp: Path, kiosk_required=2, splash_required=3):
        self.repo, self.home, self.themes = tmp / "StadionUhr", tmp / "home", tmp / "themes"
        (self.repo / "deploy").mkdir(parents=True)
        (self.repo / "data").mkdir()
        self.home.mkdir()
        self.themes.mkdir()
        if kiosk_required is not None:
            (self.repo / "deploy" / "kiosk.version").write_text(f"{kiosk_required}\n")
        if splash_required is not None:
            (self.repo / "deploy" / "splash.version").write_text(f"{splash_required}\n")

    def install_kiosk(self, marker=None):
        launcher = self.home / ".local" / "bin" / "stadionuhr-kiosk"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        launcher.write_text("#!/bin/sh\n")
        if marker is not None:
            (self.repo / "data" / "setup-kiosk.version").write_text(f"{marker}\n")

    def install_splash(self, marker=None):
        (self.themes / "stadionuhr").mkdir()
        if marker is not None:
            (self.repo / "data" / "setup-splash.version").write_text(f"{marker}\n")

    def check(self):
        return setupcheck.check(self.repo, self.repo / "data", home=self.home, themes_dir=self.themes)


def test_nothing_installed_nothing_reported(tmp_path):
    assert Pi(tmp_path).check() == {"outdated": False, "items": []}      # a development machine, a headless Pi


def test_an_installed_part_without_a_marker_is_version_0_and_outdated(tmp_path):
    pi = Pi(tmp_path)
    pi.install_kiosk()
    r = pi.check()
    assert r["outdated"] is True
    assert r["items"] == [{"name": "kiosk", "installed": 0, "required": 2, "outdated": True,
                           "command": f"cd {pi.repo} && ./deploy/kiosk.sh"}]


def test_the_commands_are_the_ones_of_the_docs(tmp_path):
    pi = Pi(tmp_path)
    pi.install_kiosk()
    pi.install_splash(marker=1)
    cmds = {i["name"]: i["command"] for i in pi.check()["items"]}
    assert cmds == {"kiosk": f"cd {pi.repo} && ./deploy/kiosk.sh", "splash": f"cd {pi.repo} && sudo ./deploy/splash.sh"}


def test_a_current_marker_is_fine_and_a_newer_one_too(tmp_path):
    pi = Pi(tmp_path)
    pi.install_kiosk(marker=2)
    pi.install_splash(marker=9)
    r = pi.check()
    assert r["outdated"] is False and [i["outdated"] for i in r["items"]] == [False, False]


def test_each_part_is_judged_on_its_own(tmp_path):
    pi = Pi(tmp_path)
    pi.install_kiosk(marker=2)
    pi.install_splash(marker=2)                        # the release wants 3
    r = pi.check()
    assert r["outdated"] is True
    assert {i["name"]: i["outdated"] for i in r["items"]} == {"kiosk": False, "splash": True}


def test_garbage_markers_count_as_0_and_nothing_raises(tmp_path):
    pi = Pi(tmp_path)
    pi.install_kiosk()
    for junk in ("", "abc", "-1", "1.5", "9" * 40, "\x00\xff"):
        (pi.repo / "data" / "setup-kiosk.version").write_bytes(junk.encode("latin-1"))
        assert pi.check()["items"][0]["installed"] == 0, junk


def test_a_release_without_a_version_file_never_reports_that_part(tmp_path):
    pi = Pi(tmp_path, kiosk_required=None)
    pi.install_kiosk()
    assert pi.check() == {"outdated": False, "items": []}


def test_the_version_files_of_the_release_are_one_whole_number():
    for name in ("kiosk", "splash"):
        text = (ROOT / "deploy" / f"{name}.version").read_text()
        assert text.endswith("\n") and text.strip().isdigit() and int(text) >= 1, name
