"""Sound library: upload validation by magic bytes, limits, traversal, zip-slip, size bombs, USB import."""
import io
import os
import zipfile

import pytest
from sound_fakes import EXE, FLAC, M4A, MP3, OGG, wav_bytes

from stadionuhr.sound import library as lib
from stadionuhr.sound.errors import SoundError
from stadionuhr.sound.library import Library


@pytest.fixture
def L(tmp_path):
    return Library(tmp_path / "sounds", disk_free=lambda p: 10 * 1024**3, probe=lambda p, ext: 1234)


def add(L, name, data):
    return L.add_stream(name, io.BytesIO(data))


def zipbytes(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members:
            z.writestr(name, data)
    return buf.getvalue()


@pytest.mark.parametrize("data,ext", [(MP3, "mp3"), (OGG, "ogg"), (wav_bytes(), "wav"), (M4A, "m4a"), (FLAC, "flac"),
                                      (b"\xff\xfb\x90\x00" + b"\x00" * 64, "mp3")])
def test_accepts_by_magic_bytes_whatever_the_name(L, data, ext):
    e = add(L, "whatever.txt", data)
    assert e["ext"] == ext and e["file"] == f"{e['id']}.{ext}" and e["name"] == "whatever.txt"
    assert e["duration_ms"] == 1234
    assert (L.root / e["file"]).read_bytes() == data


def test_wrong_magic_is_refused_even_with_audio_extension(L):
    with pytest.raises(SoundError) as ei:
        add(L, "evil.mp3", EXE)
    assert ei.value.code == "bad_type"
    assert L.list() == [] and not [p for p in L.root.iterdir() if p.name != "index.json"]


def test_oversize_is_refused_and_leaves_nothing(L, monkeypatch):
    monkeypatch.setattr(lib, "MAX_FILE_BYTES", 1000)
    with pytest.raises(SoundError) as ei:
        L.add_stream("big.wav", io.BytesIO(wav_bytes(200)))
    assert ei.value.code == "too_large"
    assert not [p for p in L.root.iterdir() if p.suffix == ".part"]
    assert L.list() == []


def test_default_limit_is_50_mb():
    assert lib.MAX_FILE_BYTES == 50 * 1024 * 1024 and lib.MIN_FREE_BYTES == 500 * 1024 * 1024


def test_refused_when_disk_is_nearly_full(tmp_path):
    L = Library(tmp_path / "s", disk_free=lambda p: 499 * 1024 * 1024, probe=lambda *a: None)
    with pytest.raises(SoundError) as ei:
        add(L, "a.mp3", MP3)
    assert ei.value.code == "disk_full" and ei.value.status == 507


@pytest.mark.parametrize("name", ["../../etc/passwd.mp3", "..\\..\\evil.mp3", "/abs/path/x.mp3", "a/b/c.mp3", "x\x00y.mp3", ".."])
def test_names_never_reach_the_file_system(L, name):
    e = add(L, name, MP3)
    assert "/" not in e["name"] and "\\" not in e["name"] and "\x00" not in e["name"]
    assert (L.root / e["file"]).parent == L.root
    assert e["file"] == f"{e['id']}.mp3"


def test_index_survives_restart_and_is_atomic(L):
    e = add(L, "a.mp3", MP3)
    again = Library(L.root, disk_free=lambda p: 10**10, probe=lambda *a: None)
    assert again.get(e["id"])["name"] == "a.mp3"
    assert not [p for p in L.root.iterdir() if p.name.endswith(".tmp")]


def test_rename_delete_and_usages(L):
    e = add(L, "a.mp3", MP3)
    assert L.rename(e["id"], "../b.mp3")["name"] == "b.mp3"
    with pytest.raises(SoundError) as ei:
        L.delete(e["id"], [{"tile_id": "t1", "label": "Tor"}])
    assert ei.value.code == "in_use" and ei.value.extra["usages"][0]["tile_id"] == "t1"
    assert L.path(e["id"]).is_file()
    L.delete(e["id"], [])
    assert L.get(e["id"]) is None and not (L.root / e["file"]).exists()
    with pytest.raises(SoundError):
        L.delete(e["id"], [])


def test_find_by_name_matches_full_name_then_stem(L):
    e = add(L, "Goal Horn.MP3", MP3)
    assert L.find_by_name("goal horn.mp3")["id"] == e["id"]
    assert L.find_by_name("Goal Horn")["id"] == e["id"]
    assert L.find_by_name("other") is None


def test_add_files_reports_each_rejection(L):
    res = L.add_files([("a.mp3", io.BytesIO(MP3)), ("b.mp3", io.BytesIO(EXE)), ("c.ogg", io.BytesIO(OGG))])
    assert [a["name"] for a in res["added"]] == ["a.mp3", "c.ogg"]
    assert res["rejected"] == [{"name": "b.mp3", "reason": "bad_type"}]


# ---- zip ------------------------------------------------------------------------------------------------------
def test_zip_flattens_and_checks_every_member(L):
    z = zipbytes([("music/a.mp3", MP3), ("music/sub/b.ogg", OGG), ("readme.txt", b"hello hello hello hello"),
                  ("__MACOSX/._a.mp3", b"x" * 20)])
    res = L.add_zip("s.zip", io.BytesIO(z))
    assert sorted(a["name"] for a in res["added"]) == ["a.mp3", "b.ogg"]
    assert res["rejected"] == [{"name": "readme.txt", "reason": "bad_type"}]
    assert sorted(p.name for p in L.root.iterdir() if p.suffix in (".mp3", ".ogg")) == sorted(a["file"] for a in res["added"])


def test_zip_slip_members_are_rejected_and_nothing_is_written_outside(L, tmp_path):
    z = zipbytes([("../../evil.mp3", MP3), ("/etc/evil2.mp3", MP3), ("a/../../evil3.mp3", MP3), ("ok.mp3", MP3)])
    res = L.add_zip("s.zip", io.BytesIO(z))
    assert [a["name"] for a in res["added"]] == ["ok.mp3"]
    assert {r["reason"] for r in res["rejected"]} == {"unsafe_path"} and len(res["rejected"]) == 3
    assert not (tmp_path / "evil.mp3").exists() and not any(p.name.startswith("evil") for p in tmp_path.rglob("*"))


def test_zip_symlink_member_is_rejected(L):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        info = zipfile.ZipInfo("link.mp3")
        info.external_attr = (0o120777 << 16)
        z.writestr(info, "/etc/passwd")
    res = L.add_zip("s.zip", io.BytesIO(buf.getvalue()))
    assert res["added"] == [] and res["rejected"] == [{"name": "link.mp3", "reason": "symlink"}]


def test_zip_bomb_by_ratio(L):
    z = zipbytes([("bomb.wav", b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * (8 * 1024 * 1024))])
    res = L.add_zip("s.zip", io.BytesIO(z))
    assert res["added"] == [] and res["rejected"][0]["reason"] == "zip_bomb"


def test_zip_limits_on_entries_total_and_member_size(L, monkeypatch):
    monkeypatch.setattr(lib, "MAX_ZIP_ENTRIES", 2)
    with pytest.raises(SoundError) as ei:
        L.add_zip("s.zip", io.BytesIO(zipbytes([(f"{i}.mp3", MP3) for i in range(3)])))
    assert ei.value.code == "zip_too_many"
    monkeypatch.setattr(lib, "MAX_ZIP_ENTRIES", 200)
    monkeypatch.setattr(lib, "MAX_ZIP_TOTAL", 100)
    with pytest.raises(SoundError) as ei:
        L.add_zip("s.zip", io.BytesIO(zipbytes([("a.mp3", MP3), ("b.mp3", MP3)])))
    assert ei.value.code == "zip_too_large"
    monkeypatch.setattr(lib, "MAX_ZIP_TOTAL", 10**9)
    monkeypatch.setattr(lib, "MAX_FILE_BYTES", 50)
    res = L.add_zip("s.zip", io.BytesIO(zipbytes([("a.mp3", MP3)])))
    assert res["rejected"] == [{"name": "a.mp3", "reason": "too_large"}]


def test_zip_that_is_not_a_zip(L):
    with pytest.raises(SoundError) as ei:
        L.add_zip("s.zip", io.BytesIO(b"PK nope"))
    assert ei.value.code == "bad_zip"


# ---- USB ------------------------------------------------------------------------------------------------------
@pytest.fixture
def usb(tmp_path):
    media = tmp_path / "media"
    (media / "pi" / "STICK").mkdir(parents=True)
    (media / "PLAIN").mkdir()
    (media / "pi" / "notmounted").mkdir()
    stick = media / "pi" / "STICK"
    (stick / "songs").mkdir()
    (stick / "songs" / "a.mp3").write_bytes(MP3)
    (stick / "fake.mp3").write_bytes(EXE)
    (stick / "notes.txt").write_text("x")
    (stick / "deep" / "d2" / "d3" / "d4").mkdir(parents=True)
    (stick / "deep" / "d2" / "d3" / "d4" / "too_deep.mp3").write_bytes(MP3)
    secret = tmp_path / "secret.mp3"
    secret.write_bytes(MP3)
    (stick / "link.mp3").symlink_to(secret)
    mounts = {str(stick), str(media / "PLAIN")}
    L = Library(tmp_path / "sounds", disk_free=lambda p: 10**10, probe=lambda *a: None,
                media_roots=(str(media), str(tmp_path / "nonexistent")), is_mount=lambda p: p in mounts)
    return L, str(stick), tmp_path


def test_usb_lists_only_mounted_volumes(usb):
    L, stick, _ = usb
    assert sorted(v["label"] for v in L.volumes()) == ["PLAIN", "STICK"]


def test_usb_files_and_import(usb):
    L, stick, _ = usb
    files = {f["path"] for f in L.usb_files(stick)}
    assert files == {"songs/a.mp3", "fake.mp3"}      # symlinks, hidden, non-audio and deeper than 3 levels are not listed
    res = L.usb_import(stick, ["songs/a.mp3", "fake.mp3"])
    assert [a["name"] for a in res["added"]] == ["a.mp3"]
    assert res["rejected"] == [{"name": "fake.mp3", "reason": "bad_type"}]


def test_usb_import_refuses_traversal_symlink_and_foreign_volume(usb):
    L, stick, tmp = usb
    res = L.usb_import(stick, ["../../../secret.mp3", "link.mp3", "/etc/passwd", "songs", "nope.mp3"])
    assert res["added"] == [] and {r["reason"] for r in res["rejected"]} == {"unsafe_path"}
    with pytest.raises(SoundError) as ei:
        L.usb_import(str(tmp), ["secret.mp3"])
    assert ei.value.code == "unknown_volume"
    with pytest.raises(SoundError):
        L.usb_files("/etc")


# ---- content hash (issue #169: the music sync recognises a song by its content, not by its name) -----------------------
def test_a_new_file_carries_the_sha256_of_its_content(L):
    import hashlib
    data = wav_bytes(300)
    e = add(L, "a.wav", data)
    assert e["sha256"] == hashlib.sha256(data).hexdigest()
    assert L.get(e["id"])["sha256"] == e["sha256"]
    assert add(L, "other-name.wav", data)["sha256"] == e["sha256"]          # same content, same hash, whatever the name


def test_hash_missing_fills_old_entries_and_keeps_new_ones(L, tmp_path):
    import hashlib
    e = add(L, "a.wav", wav_bytes(300))
    old = add(L, "b.wav", wav_bytes(400))
    del L._index[old["id"]]["sha256"]                    # an entry from before the hash existed
    assert L.unhashed() == 1
    assert L.hash_missing() == 1
    assert L.get(old["id"])["sha256"] == hashlib.sha256((L.root / old["file"]).read_bytes()).hexdigest()
    assert L.get(e["id"])["sha256"] and L.unhashed() == 0
    assert Library(L.root, disk_free=lambda p: 10**10, probe=lambda p, x: 1).get(old["id"])["sha256"]    # saved to the index


def test_hash_missing_skips_a_vanished_file_and_stops_on_request(L):
    a, b = add(L, "a.wav", wav_bytes(300)), add(L, "b.wav", wav_bytes(400))
    for x in (a, b):
        del L._index[x["id"]]["sha256"]
    (L.root / a["file"]).unlink()
    assert L.hash_missing() == 1 and "sha256" not in L.get(a["id"])
    del L._index[b["id"]]["sha256"]
    assert L.hash_missing(stop=lambda: True) == 0


def test_the_hash_runs_in_the_background_and_never_delays_the_start(tmp_path):
    import time
    L = Library(tmp_path / "s", disk_free=lambda p: 10**10, probe=lambda p, x: 1)
    ids = [add(L, f"{i}.wav", wav_bytes(100 + i))["id"] for i in range(5)]
    for i in ids:
        del L._index[i]["sha256"]
    L._save()
    t0 = time.monotonic()
    L2 = Library(L.root, disk_free=lambda p: 10**10, probe=lambda p, x: 1)       # opening reads no file for the hash
    assert time.monotonic() - t0 < 1 and L2.unhashed() == 5
    L2.start_hashing()
    for _ in range(100):
        if L2.unhashed() == 0:
            break
        time.sleep(0.05)
    L2.stop_hashing()
    assert L2.unhashed() == 0


def test_a_changed_file_loses_its_old_hash(L):
    e = add(L, "a.wav", wav_bytes(300))
    p = L.root / e["file"]
    p.write_bytes(wav_bytes(500))                         # replaced behind the library's back (size and mtime change)
    L._index[e["id"]]["sig"] = [1, 1]                     # the stamp the index remembers no longer fits the file
    L._refresh()
    assert "sha256" not in L.get(e["id"])
