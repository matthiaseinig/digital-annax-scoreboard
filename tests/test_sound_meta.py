"""Song metadata from tags (mutagen), fallbacks, and the cache of the library index."""
import io
import json
import os

import pytest
from mutagen.flac import FLAC as MFLAC
from mutagen.id3 import ID3, TALB, TIT2, TPE1, TRCK

from sound_fakes import FLAC, MP3
from stadionuhr.sound import library as lib
from stadionuhr.sound import meta
from stadionuhr.sound.library import Library


def mk(tmp_path):
    calls = []
    L = Library(tmp_path / "sounds", disk_free=lambda p: 10**10, probe=lambda p, ext: calls.append(p.name) or 4000)
    return L, calls


def mp3_with(tmp_path, name, *frames):
    p = tmp_path / name
    p.write_bytes(MP3 * 40)
    t = ID3()
    for f in frames:
        t.add(f)
    t.save(p)
    return p


def add_file(L, p, name=None):
    with open(p, "rb") as f:
        return L.add_stream(name or p.name, f)


def test_mp3_tags_are_read(tmp_path):
    p = mp3_with(tmp_path, "x.mp3", TIT2(encoding=3, text="Valhalla Calling"), TPE1(encoding=3, text="Miracle of Sound"),
                 TALB(encoding=3, text="Álbum"), TRCK(encoding=3, text="3/12"))
    m = meta.read_meta(p, "mp3")
    assert (m["title"], m["artist"], m["album"], m["track"]) == ("Valhalla Calling", "Miracle of Sound", "Álbum", 3)


def test_flac_tags_are_read(tmp_path):
    p = tmp_path / "a.flac"
    p.write_bytes(FLAC)
    try:
        f = MFLAC(p)
        f["title"], f["artist"] = "Flac Song", "Flac Artist"
        f.save()
    except Exception:
        pytest.skip("fixture FLAC is not a full stream mutagen can tag")
    m = meta.read_meta(p, "flac")
    assert m["title"] == "Flac Song" and m["artist"] == "Flac Artist"


def test_library_entry_carries_tags_and_track(tmp_path):
    L, _ = mk(tmp_path)
    p = mp3_with(tmp_path, "up.mp3", TIT2(encoding=3, text="Song"), TPE1(encoding=3, text="Band"), TRCK(encoding=3, text="7"))
    e = add_file(L, p, "01 up.mp3")
    assert (e["title"], e["artist"], e["track"]) == ("Song", "Band", 7)
    assert L.get(e["id"])["title"] == "Song" and L.list()[0]["artist"] == "Band"


def test_missing_tags_leave_the_title_empty(tmp_path):
    L, _ = mk(tmp_path)
    e = L.add_stream("My Goal Horn.mp3", io.BytesIO(MP3 * 40))
    assert e["title"] == "" and e["artist"] == "" and e["track"] is None and e["name"] == "My Goal Horn.mp3"


def test_empty_tag_falls_back_to_the_file_name(tmp_path):
    L, _ = mk(tmp_path)
    p = mp3_with(tmp_path, "e.mp3", TIT2(encoding=3, text="   "), TPE1(encoding=3, text="Band"))
    e = add_file(L, p, "Name.mp3")
    assert e["title"] == "" and e["artist"] == "Band"


def test_broken_tag_does_not_crash(tmp_path):
    L, _ = mk(tmp_path)
    bad = b"ID3\x04\x00\x00\x00\x00\x01\x00" + b"TIT2\xff\xff\xff\xff\x00\x00\x03junk" + MP3 * 5
    e = L.add_stream("broken.mp3", io.BytesIO(bad))
    assert e["title"] == "" and e["name"] == "broken.mp3"
    assert meta.read_meta(tmp_path / "does-not-exist.mp3", "mp3") == {}


def test_text_is_sanitized():
    assert meta.clean_text("A\x00B\x07C") == "A BC"
    assert meta.clean_text("Ã¤rger") == "ärger"
    assert len(meta.clean_text("x" * 1000)) == meta.MAX_FIELD
    assert meta.clean_track("3/12") == 3 and meta.clean_track("x") is None and meta.clean_track("0") is None


def test_ffprobe_is_the_last_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(meta, "_mutagen", lambda p, ext: ({}, None))
    monkeypatch.setattr(meta, "read_tags", lambda p: {})
    monkeypatch.setattr(meta, "_ffprobe", lambda p, ext: {"title": "From ffprobe"})
    assert meta.read_meta(tmp_path / "f.mp3", "mp3")["title"] == "From ffprobe"


def test_reload_does_not_reread_unchanged_files(tmp_path, monkeypatch):
    L, calls = mk(tmp_path)
    p = mp3_with(tmp_path, "c.mp3", TIT2(encoding=3, text="Cached"))
    e = add_file(L, p)
    reads = []
    real = lib.read_meta
    monkeypatch.setattr(lib, "read_meta", lambda *a, **k: reads.append(a) or real(*a, **k))
    L2 = Library(L.root, disk_free=lambda p: 10**10, probe=lambda p, ext: calls.append("again") or 1)
    assert reads == [] and "again" not in calls
    assert L2.get(e["id"])["title"] == "Cached"


def test_reload_rereads_a_changed_file(tmp_path):
    L, _ = mk(tmp_path)
    p = mp3_with(tmp_path, "c.mp3", TIT2(encoding=3, text="Old"))
    e = add_file(L, p)
    stored = L.root / e["file"]
    t = ID3(stored)
    t.add(TIT2(encoding=3, text="New title"))
    t.save(stored)
    os.utime(stored, ns=(1_000_000_000, 2_000_000_000))
    reprobed = []
    L2 = Library(L.root, disk_free=lambda p: 10**10, probe=lambda p, ext: reprobed.append(1) or 99)
    assert L2.get(e["id"])["title"] == "New title" and L2.get(e["id"])["duration_ms"] == 99 and reprobed
    assert json.loads((L.root / "index.json").read_text())["sounds"][e["id"]]["title"] == "New title"


def test_old_index_without_stamp_is_read_once(tmp_path):
    """An entry from before any tag reader (no tagged, no title) is read once at boot and stamped."""
    L, _ = mk(tmp_path)
    p = mp3_with(tmp_path, "o.mp3", TIT2(encoding=3, text="Read At Boot"), TRCK(encoding=3, text="4"))
    e = add_file(L, p, "Old Entry.mp3")
    idx = json.loads((L.root / "index.json").read_text())
    for k in ("sig", "tagged", "title", "artist", "album", "track"):
        idx["sounds"][e["id"]].pop(k, None)
    (L.root / "index.json").write_text(json.dumps(idx))
    L2 = Library(L.root, disk_free=lambda p: 10**10, probe=lambda p, ext: 5)
    got = L2.get(e["id"])
    assert (got["title"], got["track"]) == ("Read At Boot", 4) and got["sig"] and got["duration_ms"] == 4000
    assert json.loads((L.root / "index.json").read_text())["sounds"][e["id"]]["sig"] == got["sig"]


def test_usb_scan_caches_by_mtime_and_size(tmp_path, monkeypatch):
    vol = tmp_path / "media" / "stick"
    vol.mkdir(parents=True)
    mp3_with(vol, "s.mp3", TIT2(encoding=3, text="On Stick"))
    L = Library(tmp_path / "sounds", disk_free=lambda p: 10**10, probe=lambda p, e: 1,
                media_roots=[str(tmp_path / "media")], is_mount=lambda p: p.endswith("stick"))
    lib._usb_cache.clear()
    n = []
    real = lib.read_meta
    monkeypatch.setattr(lib, "read_meta", lambda *a, **k: n.append(1) or real(*a, **k))
    v = L.volumes()[0]["path"]
    assert L.usb_files(v)[0]["title"] == "On Stick"
    L.usb_files(v)
    assert len(n) == 1
