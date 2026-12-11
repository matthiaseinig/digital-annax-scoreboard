"""Issue #275: a state file replaced atomically survives a power cut on the Pi's SD card.

``os.replace`` makes the new content visible at once, but the rename itself lives in the directory: until the directory
is fsynced, a power cut can bring back the old name, so MUSIK STOPP, a discarded game or an old config could come back.
``stadionuhr.durable`` writes the temp file, fsyncs it, renames it over the target and then fsyncs the directory; every
state writer below goes through it (or fsyncs the directory after its own rename).
"""
import json
import os
import stat
from pathlib import Path

import pytest

from stadionuhr import durable


class _Log(list):
    """A list of disk events with ``watch(*dirs)``: name these directories in the log (by inode)."""


@pytest.fixture
def disk_log(monkeypatch):
    """Records, in order, every fsync (with what was synced) and every rename the code under test makes.
    ``("file", size)``: a regular file with ``size`` bytes; ``("dir", path)``: a directory; ``("replace", dst)``."""
    events = _Log()
    real_fsync, real_replace = os.fsync, os.replace

    def fsync(fd):
        st = os.fstat(fd)
        if stat.S_ISDIR(st.st_mode):
            events.append(("dir", _dir_by_inode(st)))
        else:
            events.append(("file", st.st_size))
        return real_fsync(fd)

    def replace(src, dst, *a, **k):
        events.append(("replace", Path(dst).name))
        return real_replace(src, dst, *a, **k)

    known: dict = {}

    def _dir_by_inode(st):
        return known.get((st.st_dev, st.st_ino), f"<other dir {st.st_ino}>")

    def watch(*dirs):
        for d in dirs:
            st = os.stat(d)
            known[(st.st_dev, st.st_ino)] = Path(d)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", replace)
    events.watch = watch
    return events


def _durable_tail(events, name, folder):
    """The events end with: the temp file fsynced with its full content, renamed to ``name``, then ``folder`` fsynced."""
    i = max(k for k, e in enumerate(events) if e == ("replace", name))
    assert events[i - 1][0] == "file" and events[i - 1][1] > 0, events
    assert events[i + 1] == ("dir", folder), events
    return events[i - 1][1]


# ---- the helper -------------------------------------------------------------------------------------------------------

def test_275_helper_writes_fsyncs_the_file_replaces_then_fsyncs_the_directory(tmp_path, disk_log):
    disk_log.watch(tmp_path)
    data = b'{"locked": true}'
    durable.atomic_write_bytes(tmp_path / "state.json", data)
    assert disk_log == [("file", len(data)), ("replace", "state.json"), ("dir", tmp_path)]
    assert (tmp_path / "state.json").read_bytes() == data
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]          # no temp file left behind


def test_275_helper_keeps_the_temp_name_prefix_it_is_given(tmp_path, monkeypatch):
    seen = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda s, d: (seen.append(Path(s).name), real(s, d)))
    durable.atomic_write_bytes(tmp_path / "x.json", b"1", prefix=".x.json.")
    assert seen[0].startswith(".x.json.") and seen[0].endswith(".tmp")


def test_275_a_failed_file_fsync_raises_and_keeps_the_old_file(tmp_path, monkeypatch):
    (tmp_path / "s.json").write_bytes(b"old")

    def broken(fd):
        raise OSError(5, "I/O error")
    monkeypatch.setattr(os, "fsync", broken)
    with pytest.raises(OSError):
        durable.atomic_write_bytes(tmp_path / "s.json", b"new")
    assert (tmp_path / "s.json").read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["s.json"]


def test_275_a_failed_directory_fsync_is_logged_not_raised_the_new_content_is_in_place(tmp_path, monkeypatch, caplog):
    """After the rename the new content is what every reader sees: raising then would make a caller believe the old
    value is still on disk (lights and config settings keep memory and file in step on that), so it is logged."""
    real = os.fsync

    def no_dir_sync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(22, "Invalid argument")
        return real(fd)
    monkeypatch.setattr(os, "fsync", no_dir_sync)
    monkeypatch.setattr(durable, "_warned", set())
    durable.atomic_write_bytes(tmp_path / "s.json", b"new")
    durable.atomic_write_bytes(tmp_path / "s.json", b"newer")
    assert (tmp_path / "s.json").read_bytes() == b"newer"
    warnings = [r for r in caplog.records if r.levelname == "WARNING" and "directory" in r.getMessage()]
    assert len(warnings) == 1                                           # once, not on every save


def test_275_fsync_dir_syncs_the_directory_itself(tmp_path, disk_log):
    disk_log.watch(tmp_path)
    durable.fsync_dir(tmp_path)
    assert disk_log == [("dir", tmp_path)]


# ---- the writers ------------------------------------------------------------------------------------------------------

def test_275_atomic_write_json_is_durable(tmp_path, disk_log):
    from stadionuhr.config import atomic_write_json
    (tmp_path / "sub").mkdir()
    disk_log.watch(tmp_path / "sub")
    atomic_write_json(tmp_path / "sub" / "a.json", {"ä": 1})
    size = _durable_tail(disk_log, "a.json", tmp_path / "sub")
    raw = (tmp_path / "sub" / "a.json").read_bytes()
    assert size == len(raw) and json.loads(raw) == {"ä": 1}
    assert raw.decode("utf-8") == json.dumps({"ä": 1}, indent=2, ensure_ascii=False)     # the format is unchanged


def test_275_sound_lock_file_is_durable(tmp_path, disk_log):
    from stadionuhr.sound.client import LOCK_FILE, SoundClient
    disk_log.watch(tmp_path)
    c = SoundClient(tmp_path, bt_silence=None)                                           # never started
    c._write_lock_file(True)
    _durable_tail(disk_log, LOCK_FILE, tmp_path)
    assert json.loads((tmp_path / LOCK_FILE).read_text()) == {"locked": True}
    assert [p.name for p in tmp_path.iterdir()] == [LOCK_FILE]


def test_275_sound_lock_temp_file_stays_hidden(tmp_path, monkeypatch):
    from stadionuhr.sound.client import LOCK_FILE, SoundClient
    seen = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda s, d: (seen.append(Path(s).name), real(s, d)))
    SoundClient(tmp_path, bt_silence=None)._write_lock_file(False)
    assert seen[0].startswith("." + LOCK_FILE + ".")


def test_275_game_autosave_is_durable(tmp_path, disk_log):
    from stadionuhr.engine import Engine
    from stadionuhr.state import Scoreboard
    from stadionuhr.transport import MockTransport
    disk_log.watch(tmp_path)
    b = Scoreboard()
    e = Engine(MockTransport(), b, autosave_path=tmp_path / "game.json")
    b.goal("home")
    assert e.autosave(force=True) is True
    _durable_tail(disk_log, "game.json", tmp_path)


def test_275_discarding_the_saved_game_fsyncs_the_directory(tmp_path, disk_log):
    from stadionuhr.engine import Engine
    from stadionuhr.state import Scoreboard
    from stadionuhr.transport import MockTransport
    b = Scoreboard()
    e = Engine(MockTransport(), b, autosave_path=tmp_path / "game.json")
    b.goal("home")
    assert e.autosave(force=True) is True
    disk_log.watch(tmp_path)
    disk_log.clear()
    assert e.discard_saved() is True
    assert disk_log == [("replace", "game.discarded.json"), ("dir", tmp_path)]
    assert not (tmp_path / "game.json").exists()


def test_275_config_save_is_durable(tmp_path, disk_log):
    from stadionuhr.config import Config
    c = Config(tmp_path)
    disk_log.watch(tmp_path)
    disk_log.clear()
    c.set("idle_clock", True)
    _durable_tail(disk_log, "config.json", tmp_path)


def test_275_backup_restore_write_is_durable(tmp_path, disk_log):
    from stadionuhr.backup import _write_atomic
    disk_log.watch(tmp_path)
    _write_atomic(tmp_path / "logo.png", b"\x89PNG data")
    assert disk_log == [("file", 9), ("replace", "logo.png"), ("dir", tmp_path)]


def test_275_updater_records_are_durable(tmp_path, disk_log):
    from stadionuhr.updater import _atomic_write
    disk_log.watch(tmp_path)
    _atomic_write(tmp_path / "update-target", "abc main\n")
    assert disk_log == [("file", 9), ("replace", "update-target"), ("dir", tmp_path)]
    assert (tmp_path / "update-target").read_text() == "abc main\n"


def test_275_teams_backup_copy_is_durable(tmp_path, disk_log):
    from stadionuhr.teams import _write_backup_copy
    (tmp_path / "teams.json").write_bytes(b'{"v": 0}')
    disk_log.watch(tmp_path)
    assert _write_backup_copy(tmp_path / "teams.json") == tmp_path / "teams.json.bak"
    assert disk_log == [("file", 8), ("replace", "teams.json.bak"), ("dir", tmp_path)]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["teams.json", "teams.json.bak"]


def test_275_teams_corrupt_copy_is_durable(tmp_path, disk_log):
    from stadionuhr.teams import _write_corrupt_copy
    disk_log.watch(tmp_path)
    got = _write_corrupt_copy(tmp_path / "teams.json", b"{not json")
    assert got.name.startswith("teams.json.corrupt-") and got.read_bytes() == b"{not json"
    assert disk_log == [("file", 9), ("replace", got.name), ("dir", tmp_path)]
    assert [p.name for p in tmp_path.iterdir()] == [got.name]
    assert _write_corrupt_copy(tmp_path / "teams.json", b"{not json") == got           # the same bytes: reused


def test_275_lab_commands_are_durable(tmp_path, disk_log):
    from stadionuhr.commands import CommandStore
    s = CommandStore(tmp_path)
    folder = s.path.parent
    disk_log.watch(folder)
    s.upsert({"name": "Horn", "frames": ["01 02"]})
    _durable_tail(disk_log, s.path.name, folder)
    assert [c["name"] for c in json.loads(s.path.read_text(encoding="utf-8"))] == ["Horn"]
    assert sorted(p.name for p in folder.iterdir()) == [s.path.name]
