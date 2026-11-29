"""Review findings on the song tags (PR #124): rename of an untagged sound, raw upload names, bounded reads at boot and
for USB listings, ffprobe on local files only, backups carry the track, and the code without mutagen."""
import builtins
import io
import json
import time
import uuid

from mutagen.id3 import ID3, TIT2, TPE1, TRCK
from sound_fakes import MP3, board, make_service, tile

from stadionuhr.sound import library as lib
from stadionuhr.sound import meta
from stadionuhr.sound.library import Library

MP3_FRAME = b"\xff\xfb\x90\x00" + b"\x00" * 413      # one 128 kbps MPEG-1 Layer III frame


def syncsafe(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def frame_flood(size=4 * 1024 * 1024):
    """An ID3v2.4 tag of `size` bytes made of 11-byte PRIV frames (about 380 000 of them), then real MPEG frames."""
    one = b"PRIV" + syncsafe(1) + b"\x00\x00" + b"x"
    body = one * (size // len(one))
    return b"ID3\x04\x00\x00" + syncsafe(len(body)) + body + MP3_FRAME * 200


def mk(root, probe=None):
    return Library(root, disk_free=lambda p: 10**10, probe=probe or (lambda p, ext: 1000))


def write_index(root, sounds):
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.json").write_text(json.dumps({"v": 1, "sounds": sounds}))


def tagged_mp3(path, title="Song", artist="Band", track=None):
    path.write_bytes(MP3_FRAME * 20)
    t = ID3()
    t.add(TIT2(encoding=3, text=title))
    t.add(TPE1(encoding=3, text=artist))
    if track:
        t.add(TRCK(encoding=3, text=track))
    t.save(path)
    return path


# ---- finding 1: renaming an untagged sound changes what is shown ----------------------------------------------------
def test_rename_of_an_untagged_sound_changes_the_shown_title(tmp_path):
    svc = make_service(tmp_path, sounds=())
    sid = svc.library.add_stream("Goal.mp3", io.BytesIO(MP3 * 40))["id"]
    svc.library.rename(sid, "Tor Horn")
    svc.put_board(board([tile("t1", sid, label="")], [("list", ["t1"], "cycle")]))
    assert svc._track(svc.board["tiles"][0]).name == "Tor Horn"
    assert svc._view(svc._playlist("list"))["tracks"][0]["name"] == "Tor Horn"
    assert svc.library.get(sid)["title"] == ""


def test_a_tag_title_still_wins_over_the_name(tmp_path):
    svc = make_service(tmp_path, sounds=())
    p = tagged_mp3(tmp_path / "x.mp3", title="Valhalla Calling")
    with open(p, "rb") as f:
        sid = svc.library.add_stream("01.mp3", f)["id"]
    svc.library.rename(sid, "Einlauf")
    svc.put_board(board([tile("t1", sid, label="")]))
    assert svc._track(svc.board["tiles"][0]).name == "Valhalla Calling"


# ---- finding 2: the raw upload name (a path) never reaches an index field -------------------------------------------
def test_upload_name_with_a_path_never_reaches_the_index(tmp_path):
    L = mk(tmp_path / "sounds")
    a = L.add_stream("C:\\Users\\x\\Win Song.mp3", io.BytesIO(MP3 * 40))
    b = L.add_stream("../../etc/evil.mp3", io.BytesIO(MP3 * 40))
    assert (a["name"], b["name"]) == ("Win Song.mp3", "evil.mp3")
    for e in (a, b):
        text = " ".join(str(v) for v in e.values() if isinstance(v, str))
        assert "\\" not in text and ".." not in text and "etc/" not in text and "Users" not in text, e


# ---- finding 3: the boot is bounded -----------------------------------------------------------------------------------
def test_frame_flood_tag_is_read_fast(tmp_path):
    p = tmp_path / "flood.mp3"
    p.write_bytes(frame_flood())
    t0 = time.perf_counter()
    m = meta.read_meta(p, "mp3")
    t1 = time.perf_counter()
    ms = meta.probe_ms(p, "mp3", ffprobe=False)
    t2 = time.perf_counter()
    assert "title" not in m and t1 - t0 < 1.0, t1 - t0
    assert ms and t2 - t1 < 1.0, t2 - t1


def test_frame_flood_in_the_library_loads_well_under_the_hello_timeout(tmp_path):
    root = tmp_path / "sounds"
    sid = uuid.uuid4().hex
    write_index(root, {sid: {"name": "flood.mp3", "file": f"{sid}.mp3", "ext": "mp3", "size": 1}})
    (root / f"{sid}.mp3").write_bytes(frame_flood())
    t0 = time.perf_counter()
    L = Library(root, disk_free=lambda p: 10**10)              # the real probe, as on the Pi
    took = time.perf_counter() - t0
    assert took < 2.0, took
    assert L.get(sid)["sig"] and L.get(sid)["duration_ms"]


def test_old_tagged_index_without_stamp_migrates_without_reading(tmp_path, monkeypatch):
    root = tmp_path / "sounds"
    root.mkdir(parents=True)
    ids = [uuid.uuid4().hex for _ in range(3)]
    for i in ids:
        tagged_mp3(root / f"{i}.mp3")
    write_index(root, {
        ids[0]: {"name": "a.mp3", "file": f"{ids[0]}.mp3", "ext": "mp3", "title": "Kept", "artist": "", "album": "",
                 "tagged": True, "duration_ms": 7},                                  # written by main
        ids[1]: {"name": "b.mp3", "file": f"{ids[1]}.mp3", "ext": "mp3", "title": "Restored", "artist": "X",
                 "album": "", "duration_ms": None},                                  # a restore: tags, no marker
        ids[2]: {"name": "c.mp3", "file": f"{ids[2]}.mp3", "ext": "mp3", "duration_ms": 9},   # before any tags
    })
    reads, probes = [], []
    real = lib.read_meta
    monkeypatch.setattr(lib, "read_meta", lambda *a, **k: reads.append(a[0].name) or real(*a, **k))
    L = mk(root, probe=lambda p, ext: probes.append(p.name) or 1)
    assert reads == [f"{ids[2]}.mp3"] and probes == []
    a, b, c = (L.get(i) for i in ids)
    assert (a["title"], a["duration_ms"], a["track"]) == ("Kept", 7, None) and a["sig"] and a["tagged"]
    assert (b["title"], b["artist"]) == ("Restored", "X") and b["sig"] and b["tagged"]
    assert c["title"] == "Song" and c["sig"]
    saved = json.loads((root / "index.json").read_text())["sounds"]
    assert all(saved[i]["sig"] for i in ids)
    reads.clear()
    mk(root)
    assert reads == []                                                                  # the next boot reads nothing


def test_load_budget_leaves_the_rest_for_the_next_boot(tmp_path, monkeypatch):
    root = tmp_path / "sounds"
    root.mkdir(parents=True)
    ids = [uuid.uuid4().hex for _ in range(4)]
    for i in ids:
        tagged_mp3(root / f"{i}.mp3")
    write_index(root, {i: {"name": f"{i}.mp3", "file": f"{i}.mp3", "ext": "mp3"} for i in ids})
    monkeypatch.setattr(lib, "LOAD_BUDGET_S", -1.0)
    L = mk(root)
    assert not any(L.get(i).get("sig") for i in ids)
    monkeypatch.setattr(lib, "LOAD_BUDGET_S", 5.0)
    L = mk(root)
    assert all(L.get(i)["sig"] and L.get(i)["title"] == "Song" for i in ids)


def test_load_saves_while_reading(tmp_path, monkeypatch):
    root = tmp_path / "sounds"
    root.mkdir(parents=True)
    ids = [uuid.uuid4().hex for _ in range(3)]
    for i in ids:
        tagged_mp3(root / f"{i}.mp3")
    write_index(root, {i: {"name": f"{i}.mp3", "file": f"{i}.mp3", "ext": "mp3"} for i in ids})
    monkeypatch.setattr(lib, "SAVE_EVERY_S", 0.0)
    saves = []
    real = Library._save
    monkeypatch.setattr(Library, "_save", lambda self: saves.append(1) or real(self))
    mk(root)
    assert len(saves) >= len(ids)


# ---- finding 4 and 5: USB listings only use the in-process reader; ffprobe only on local files -----------------------
def test_usb_listing_uses_only_the_bounded_reader(tmp_path, monkeypatch):
    vol = tmp_path / "media" / "stick"
    vol.mkdir(parents=True)
    tagged_mp3(vol / "s.mp3", title="On Stick", track="2/9")
    (vol / "f.flac").write_bytes(b"fLaC" + b"\x00" * 100)
    L = Library(tmp_path / "sounds", disk_free=lambda p: 10**10, probe=lambda p, e: 1,
                media_roots=[str(tmp_path / "media")], is_mount=lambda p: p.endswith("stick"))
    lib._usb_cache.clear()

    def boom(*a, **k):
        raise AssertionError("not on a USB listing")

    monkeypatch.setattr(meta, "_mutagen", boom)
    monkeypatch.setattr(meta, "_ffprobe", boom)
    monkeypatch.setattr(meta.subprocess, "run", boom)
    files = {f["path"]: f for f in L.usb_files(L.volumes()[0]["path"])}
    assert (files["s.mp3"]["title"], files["s.mp3"]["track"]) == ("On Stick", 2)
    assert files["f.flac"]["title"] == ""


def test_ffprobe_reads_local_files_only_with_the_sniffed_demuxer(tmp_path, monkeypatch):
    calls = []

    class R:
        stdout = "{}"

    def run(cmd, **k):
        calls.append(cmd)
        r = R()
        r.stdout = "1.5" if "format=duration" in cmd else "{}"
        return r

    monkeypatch.setattr(meta.shutil, "which", lambda n: "/usr/bin/ffprobe")
    monkeypatch.setattr(meta.subprocess, "run", run)
    monkeypatch.setattr(meta, "_mutagen", lambda p, ext: ({}, None))
    monkeypatch.setattr(meta, "_mutagen_length", lambda p, ext: None)
    p = tmp_path / "a.m4a"
    p.write_bytes(b"\x00" * 64)
    meta.read_meta(p, "m4a")
    assert lib.default_probe(p, "m4a") == 1500
    assert len(calls) == 2
    for cmd in calls:
        i = cmd.index("-protocol_whitelist")
        assert cmd[i + 1] == "file" and cmd[cmd.index("-f") + 1] == "mov" and cmd[-1] == "file:" + str(p)


def test_boot_never_calls_ffprobe(tmp_path, monkeypatch):
    root = tmp_path / "sounds"
    sid = uuid.uuid4().hex
    write_index(root, {sid: {"name": "x.ogg", "file": f"{sid}.ogg", "ext": "ogg"}})
    (root / f"{sid}.ogg").write_bytes(b"OggS" + b"\x00" * 200)
    monkeypatch.setattr(meta.shutil, "which", lambda n: "/usr/bin/ffprobe")
    calls = []

    def record(cmd, *a, **k):                        # recorded, not raised: meta swallows exceptions
        calls.append(cmd)
        raise OSError("no ffprobe in tests")

    monkeypatch.setattr(meta.subprocess, "run", record)
    L = Library(root, disk_free=lambda p: 10**10)
    assert L.get(sid)["sig"] and L.get(sid)["duration_ms"] is None
    assert calls == []


def test_boot_guard_sees_an_ffprobe_call(tmp_path, monkeypatch):
    """The recorder above works: the same file with ffprobe=True does reach subprocess.run."""
    p = tmp_path / "x.ogg"
    p.write_bytes(b"OggS" + b"\x00" * 200)
    calls = []
    monkeypatch.setattr(meta.shutil, "which", lambda n: "/usr/bin/ffprobe")
    monkeypatch.setattr(meta.subprocess, "run", lambda cmd, *a, **k: calls.append(cmd) or (_ for _ in ()).throw(OSError()))
    meta.read_meta(p, "ogg", ffprobe=True)
    meta.probe_ms(p, "ogg", ffprobe=True)
    assert len(calls) == 2


def test_ffprobe_recovers_ogg_vorbis_comments_from_the_stream_tags(tmp_path, monkeypatch):
    calls = []

    class R:
        stdout = json.dumps({"streams": [{"tags": {"TITLE": "Stream Title", "ARTIST": "Stream Band", "TRACKNUMBER": "4"}}],
                             "format": {"tags": {}}})

    def run(cmd, *a, **k):
        calls.append(cmd)
        return R()

    monkeypatch.setattr(meta.shutil, "which", lambda n: "/usr/bin/ffprobe")
    monkeypatch.setattr(meta.subprocess, "run", run)
    monkeypatch.setattr(meta, "_mutagen", lambda p, ext: ({}, None))
    p = tmp_path / "a.ogg"
    p.write_bytes(b"OggS" + b"\x00" * 64)
    m = meta.read_meta(p, "ogg")
    assert (m["title"], m["artist"], m["track"]) == ("Stream Title", "Stream Band", 4)
    cmd = calls[0]
    assert cmd[cmd.index("-show_entries") + 1] == "format_tags:stream_tags"
    assert cmd[cmd.index("-select_streams") + 1] == "a:0"
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file" and cmd[cmd.index("-f") + 1] == "ogg"
    assert cmd[-1] == "file:" + str(p)


def test_ffprobe_format_tags_win_over_stream_tags(tmp_path, monkeypatch):
    class R:
        stdout = json.dumps({"streams": [{"tags": {"title": "S", "album": "Stream Album"}}], "format": {"tags": {"TITLE": "F"}}})

    monkeypatch.setattr(meta.shutil, "which", lambda n: "/usr/bin/ffprobe")
    monkeypatch.setattr(meta.subprocess, "run", lambda *a, **k: R())
    m = meta._ffprobe(tmp_path / "a.m4a", "m4a")
    assert m["title"] == "F" and m["album"] == "Stream Album"


def test_mp3_tags_never_go_through_mutagen(tmp_path, monkeypatch):
    """meta._mutagen must not parse an MP3 (its ID3 parser is about 5 s per MB of tiny frames): fail if mutagen.File
    is called for an .mp3, by read_meta or directly."""
    import mutagen

    seen = []

    def fake_file(*a, **k):
        seen.append(a)
        raise AssertionError("mutagen.File called for an mp3")

    monkeypatch.setattr(mutagen, "File", fake_file)
    p = tagged_mp3(tmp_path / "t.mp3", title="T", artist="A")
    assert meta.read_meta(p, "mp3", ffprobe=False)["title"] == "T"
    assert meta._mutagen(p, "mp3") == ({}, None)
    bare = tmp_path / "u.mp3"
    bare.write_bytes(MP3_FRAME * 20)                 # untagged: still no mutagen fallback for MP3 tags
    meta.read_meta(bare, "mp3", ffprobe=False)
    assert seen == []


# ---- finding 6: backups carry the track; no mutagen still works -------------------------------------------------------
def test_backup_media_entry_carries_the_track(tmp_path):
    from stadionuhr.backup import Backup

    L = mk(tmp_path / "sounds")
    with open(tagged_mp3(tmp_path / "t.mp3", title="T", track="3"), "rb") as f:
        e = L.add_stream("t.mp3", f)

    class Resp:
        def __init__(self, v):
            self.v = v

        def json(self):
            return self.v

    class Sound:
        library_root = str(L.root)

        def request(self, op, args=None, *rest):
            return Resp({"sounds": L.list()} if op == "library" else {"path": str(L.path(args["id"]))})

    b = Backup(engine=None, config=None, data_dir=None, sound=Sound(), lights=None, teams=None)
    [(member, entry, _)] = b.media()
    assert member == f"sounds/{e['id']}.mp3" and (entry["title"], entry["track"]) == ("T", 3)


def test_tags_and_durations_work_without_mutagen(tmp_path, monkeypatch):
    p = tagged_mp3(tmp_path / "t.mp3", title="No Mutagen", track="5")
    fl = tmp_path / "f.flac"
    packed = (44100 << 44) | (1 << 41) | (15 << 36) | 441_000          # 44.1 kHz, stereo, 16 bit, 10 s
    fl.write_bytes(b"fLaC\x80\x00\x00\x22" + b"\x00" * 10 + packed.to_bytes(8, "big") + b"\x00" * 16)
    real = builtins.__import__

    def no_mutagen(name, *a, **k):
        if name == "mutagen" or name.startswith("mutagen."):
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_mutagen)
    monkeypatch.setattr(meta.shutil, "which", lambda n: None)
    m = meta.read_meta(p, "mp3")
    assert (m["title"], m["track"]) == ("No Mutagen", 5)
    assert meta.read_meta(tmp_path / "x.ogg", "ogg") == {}
    assert meta.probe_ms(p, "mp3") is None                     # no mutagen, no ffprobe: unknown, never an error
    assert meta.probe_ms(fl, "flac") == 10_000                 # STREAMINFO needs no library
    L = mk(tmp_path / "sounds")
    with open(p, "rb") as f:
        e = L.add_stream("t.mp3", f)
    assert (e["title"], e["track"]) == ("No Mutagen", 5)


def flac_block(btype, data, last=False):
    return bytes([btype | (0x80 if last else 0)]) + len(data).to_bytes(3, "big") + data


def test_flac_cover_is_never_read_and_tags_behind_it_are_found(tmp_path, monkeypatch):
    packed = (44100 << 44) | (1 << 41) | (15 << 36) | 441_000
    info = flac_block(0, b"\x00" * 10 + packed.to_bytes(8, "big") + b"\x00" * 16)
    items = [b"TITLE=Flac Title", b"ARTIST=Flac Band", b"TRACKNUMBER=7"]
    vc = (4).to_bytes(4, "little") + b"test" + len(items).to_bytes(4, "little") + b"".join(
        len(i).to_bytes(4, "little") + i for i in items)
    cover = flac_block(6, b"\x89" * (4 << 20))                     # a 4 MB picture block before the comments
    p = tmp_path / "c.flac"
    p.write_bytes(b"fLaC" + info + cover + flac_block(4, vc, last=True))
    t0 = time.perf_counter()
    m = meta.read_meta(p, "flac", ffprobe=False)
    assert (m["title"], m["artist"], m["track"], m["duration_ms"]) == ("Flac Title", "Flac Band", 7, 10_000)
    assert meta.probe_ms(p, "flac", ffprobe=False) == 10_000 and time.perf_counter() - t0 < 0.5
    assert len(meta._capped(p, "flac").getvalue()) < 1024              # the cover never reaches memory
