import os
import stat

from stadionuhr.sound import player


def test_resolve_binary_falls_back_to_homebrew_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    b = tmp_path / "mpv"
    b.write_text("#!/bin/sh\n")
    b.chmod(b.stat().st_mode | stat.S_IXUSR)
    assert player.resolve_binary("mpv", (str(tmp_path),)) == str(b)
    assert player.resolve_binary("mpv", ()) is None


def test_resolve_binary_prefers_path(tmp_path, monkeypatch):
    d = tmp_path / "bin"
    d.mkdir()
    b = d / "mpv"
    b.write_text("#!/bin/sh\n")
    b.chmod(0o755)
    monkeypatch.setenv("PATH", str(d))
    assert player.resolve_binary("mpv", ("/nonexistent",)) == os.path.join(str(d), "mpv")
