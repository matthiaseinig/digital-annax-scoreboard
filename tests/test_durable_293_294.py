"""Issues #293 and #294, follow-ups of #275: what index.json or a game refers to survives a power cut on the Pi's SD card.

#293: an uploaded song (also one from a ZIP or a USB stick) and its cover are fsynced, renamed into place and their folder
fsynced before the index entry that names them is written; otherwise the durable index could point at an empty or
partial file after a power cut.
#294: the folder of a journal file is fsynced once when the file is created (the first line of a new game), so the new
file's name survives a power cut; later lines fsync only the file, as before.
"""
import io
import os
import stat
import zipfile
from pathlib import Path

import pytest
from sound_fakes import MP3

import stadionuhr.journal as jm
from stadionuhr.journal import Journal, attach
from stadionuhr.sound.library import Library
from stadionuhr.state import Scoreboard


@pytest.fixture
def disk_log(monkeypatch):
    """Records, in order, every fsync and every rename. ``("file", inode, size)``: a regular file (a rename keeps the
    inode, so a temp file is matched to the name it gets); ``("dir", path)``; ``("replace", name)``."""
    events: list = []
    real_fsync, real_replace = os.fsync, os.replace

    def fsync(fd):
        st = os.fstat(fd)
        if stat.S_ISDIR(st.st_mode):
            events.append(("dir", known.get((st.st_dev, st.st_ino), f"<other dir {st.st_ino}>")))
        else:
            events.append(("file", st.st_ino, st.st_size))
        return real_fsync(fd)

    def replace(src, dst, *a, **k):
        events.append(("replace", Path(dst).name))
        return real_replace(src, dst, *a, **k)

    known: dict = {}

    def watch(*dirs):
        for d in dirs:
            st = os.stat(d)
            known[(st.st_dev, st.st_ino)] = Path(d)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", replace)
    return events, watch


def _durable_before_index(events, path: Path):
    """``path`` was fsynced with its full content, then renamed into place, then its folder fsynced, all before the next
    index.json is renamed into place (the index write that names it)."""
    st = path.stat()
    i = max(k for k, e in enumerate(events) if e == ("replace", path.name))
    idx = next(k for k in range(i + 1, len(events)) if events[k] == ("replace", "index.json"))
    assert ("file", st.st_ino, st.st_size) in events[:i], (path.name, events)
    assert ("dir", path.parent) in events[i + 1:idx], (path.name, events)


def lib(root):
    return Library(root, disk_free=lambda p: 10**10, probe=lambda p, x: 1000)


def png():
    import struct
    import zlib

    def chunk(k, d):
        return struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    raw = b"".join(b"\x00" + bytes((200, 30, 30)) * 8 for _ in range(8))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def song_with_cover():
    """An MP3 with an ID3v2.3 APIC frame holding a small PNG."""
    def syncsafe(n):
        return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])
    payload = b"\x00image/png\x00\x03\x00" + png()
    body = b"APIC" + len(payload).to_bytes(4, "big") + b"\x00\x00" + payload + b"\x00" * 32
    return b"ID3\x03\x00\x00" + syncsafe(len(body)) + body + b"\xff\xfb\x90\x00" + b"\x00" * 400


# ---- #293: songs and covers -------------------------------------------------------------------------------------------

def test_293_upload_fsyncs_song_and_cover_and_their_folder_before_the_index(tmp_path, disk_log):
    events, watch = disk_log
    L = lib(tmp_path / "s")
    L.root.mkdir(parents=True, exist_ok=True)
    watch(L.root)
    e = L.add_stream("a.mp3", io.BytesIO(song_with_cover()))
    assert e["cover"] == "png"
    _durable_before_index(events, L.root / e["file"])
    _durable_before_index(events, L.root / f"{e['id']}.cover.png")


def test_293_upload_keeps_mode_and_leaves_no_temp_file(tmp_path, disk_log):
    L = lib(tmp_path / "s")
    e = L.add_stream("a.mp3", io.BytesIO(song_with_cover()))
    for p in (L.root / e["file"], L.root / f"{e['id']}.cover.png"):
        assert stat.S_IMODE(p.stat().st_mode) == 0o644
    assert sorted(p.name for p in L.root.iterdir()) == sorted([e["file"], f"{e['id']}.cover.png", "index.json"])


def test_293_zip_members_are_durable_before_the_index_names_them(tmp_path, disk_log):
    events, watch = disk_log
    L = lib(tmp_path / "s")
    L.root.mkdir(parents=True, exist_ok=True)
    watch(L.root)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("dir/a.mp3", MP3)
        z.writestr("b.mp3", song_with_cover())
    out = L.add_zip("songs.zip", io.BytesIO(buf.getvalue()))
    assert len(out["added"]) == 2 and out["rejected"] == []
    for e in out["added"]:
        _durable_before_index(events, L.root / e["file"])
    b = next(e for e in out["added"] if e["cover"])
    _durable_before_index(events, L.root / f"{b['id']}.cover.png")


def test_293_background_cover_pass_fsyncs_the_cover_before_the_index(tmp_path, disk_log):
    events, watch = disk_log
    L = lib(tmp_path / "s")
    sid = L.add_stream("a.mp3", io.BytesIO(song_with_cover()))["id"]
    L.cover_path(sid).unlink()
    L._index[sid].pop("cover")                                  # as an index from before covers existed
    L._save()
    L2 = lib(L.root)
    watch(L.root)
    events.clear()
    assert L2.covers_missing() == 1
    _durable_before_index(events, L.root / f"{sid}.cover.png")


# ---- #294: the journal ------------------------------------------------------------------------------------------------

def _rig(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5)
    attach(b, j)
    return b, j


def test_294_a_new_journal_file_fsyncs_its_folder_once(tmp_path, disk_log):
    events, watch = disk_log
    b, j = _rig(tmp_path)
    watch(tmp_path / "journal")
    events.clear()
    assert not j.path().exists()
    b.goal("home")
    st = j.path().stat()
    assert events == [("file", st.st_ino, st.st_size), ("dir", tmp_path / "journal")]
    events.clear()
    b.goal("home")
    assert [e[0] for e in events] == ["file"]                   # later lines: the file only, as before


def test_294_a_new_game_file_fsyncs_its_folder_and_a_restart_does_not(tmp_path, disk_log):
    events, watch = disk_log
    b, j = _rig(tmp_path)
    b.goal("home")
    assert j.new_game() is True
    watch(tmp_path / "journal")
    events.clear()
    b.goal("guest")
    assert events[-1] == ("dir", tmp_path / "journal")
    b2, j2 = _rig(tmp_path)                                     # a restart appends to the file it finds
    j2.leave()                                                  # as the server at its start: the number of the new game (#433)
    events.clear()
    b2.goal("home")
    assert [e[0] for e in events] == ["file"]


def test_294_folder_fsync_follows_the_first_line_that_reaches_the_card(tmp_path, disk_log, monkeypatch):
    """A first append that fails (full card) leaves an empty file behind; the folder is fsynced with the next good one."""
    import builtins
    import errno
    events, watch = disk_log
    b, j = _rig(tmp_path)
    watch(tmp_path / "journal")
    real_open = builtins.open

    class Full:
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.f.close()

        def write(self, data):
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(jm, "open", lambda p, mode="r", *a, **k: Full(real_open(p, mode, *a, **k)) if mode == "ab"
                        else real_open(p, mode, *a, **k), raising=False)
    b.goal("home")
    assert j.error and j.path().exists()
    monkeypatch.setattr(jm, "open", real_open, raising=False)
    events.clear()
    b.goal("home")
    assert j.error is None and j.seq == 2                       # the waiting line and the new one
    assert [e[0] for e in events] == ["file", "dir", "file"] and events[1] == ("dir", tmp_path / "journal")
