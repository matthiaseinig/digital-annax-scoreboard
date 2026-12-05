"""Song covers: bounded extraction (MP3 APIC and PIC, FLAC PICTURE, M4A covr) with crafted hostile data, scaling, storing
next to the sound, the background pass, the HTTP route and the status's now-playing."""
import io
import json
import struct
import sys
import zlib

import pytest
from fastapi.testclient import TestClient
from sound_fakes import FLAC, M4A, MP3, board, make_service, tile

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.sound import library as soundlib
from stadionuhr.sound import meta, tags
from stadionuhr.sound.library import Library, make_cover
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)


def png(w=8, h=8, color=(200, 30, 30), alpha=False):
    def chunk(k, d):
        return struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    px = bytes(color) + (b"\xff" if alpha else b"")
    raw = b"".join(b"\x00" + px * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6 if alpha else 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def jpeg(w=8, h=8):
    PIL = pytest.importorskip("PIL.Image")
    out = io.BytesIO()
    PIL.new("RGB", (w, h), (20, 120, 220)).save(out, "JPEG")
    return out.getvalue()


def syncsafe(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def frame(fid, payload, ver=3, flags=b"\x00\x00"):
    size = syncsafe(len(payload)) if ver == 4 else len(payload).to_bytes(4, "big")
    return fid.encode() + size + flags + payload


def id3v2(frames, ver=3, pad=32, flags=0):
    body = b"".join(frames) + b"\x00" * pad
    return b"ID3" + bytes([ver, 0, flags]) + syncsafe(len(body)) + body


def apic(img, mime=b"image/png", enc=0, desc=b""):
    term = b"\x00\x00" if enc in (1, 2) else b"\x00"
    return bytes([enc]) + mime + b"\x00\x03" + desc + term + img


AUDIO = b"\xff\xfb\x90\x00" + b"\x00" * 400


def mp3(tmp_path, frames, ver=3, name="a.mp3", **kw):
    p = tmp_path / name
    p.write_bytes(id3v2(frames, ver, **kw) + AUDIO)
    return p


# ---- MP3 ---------------------------------------------------------------------------------------------------------
def test_mp3_v23_cover_after_text_frames(tmp_path):
    img = png()
    p = mp3(tmp_path, [frame("TIT2", b"\x00Song"), frame("APIC", apic(img, desc=b"front")), frame("TPE1", b"\x00Band")])
    assert tags.read_cover(p) == img
    assert meta.read_cover(p) == img


def test_mp3_v24_syncsafe_and_utf16_description(tmp_path):
    img = png(color=(1, 2, 3))
    p = mp3(tmp_path, [frame("APIC", apic(img, enc=1, desc="Cövér".encode("utf-16")), 4)], ver=4)
    assert tags.read_cover(p) == img


def test_mp3_v22_pic_frame(tmp_path):
    img = png()
    body = b"\x00PNG\x03" + b"\x00" + img
    fr = b"PIC" + len(body).to_bytes(3, "big") + body
    p = mp3(tmp_path, [fr], ver=2)
    assert tags.read_cover(p) == img


def test_mp3_type_comes_from_magic_not_the_declared_mime(tmp_path):
    img = png()
    p = mp3(tmp_path, [frame("APIC", apic(img, mime=b"image/jpeg"))])
    assert tags.read_cover(p) == img                     # declared jpeg, really png: accepted as what it is
    p = mp3(tmp_path, [frame("APIC", apic(b"GIF89a" + b"\x00" * 64, mime=b"image/png"))], name="gif.mp3")
    assert tags.read_cover(p) is None                    # declared png, really gif: refused
    p = mp3(tmp_path, [frame("APIC", apic(b"<svg onload=alert(1)/>", mime=b"image/png"))], name="svg.mp3")
    assert tags.read_cover(p) is None


def test_mp3_oversized_picture_is_skipped_unread(tmp_path, monkeypatch):
    big = png() + b"\x00" * (tags.MAX_COVER_BYTES + 10)
    p = mp3(tmp_path, [frame("APIC", apic(big))])
    reads = []
    real = tags._open_regular

    def spy(path):
        f = real(path)
        orig = f.read
        f.read = lambda n=-1: reads.append(n) or orig(n)
        return f
    monkeypatch.setattr(tags, "_open_regular", spy)
    assert tags.read_cover(p) is None
    assert max(reads) < 1024                             # headers only: the picture was seeked past


def test_mp3_huge_declared_sizes_and_truncation(tmp_path):
    p = tmp_path / "h.mp3"
    p.write_bytes(b"ID3\x03\x00\x00" + syncsafe(100) + b"APIC" + (2**31).to_bytes(4, "big") + b"\x00\x00" + b"\x00" * 80)
    assert tags.read_cover(p) is None                    # frame larger than the tag
    p.write_bytes(b"ID3\x03\x00\x00" + syncsafe(tags.MAX_TAG_BYTES + 1) + b"\x00" * 20)
    assert tags.read_cover(p) is None                    # tag larger than the cap
    good = id3v2([frame("APIC", apic(png()))]) + AUDIO
    for cut in (5, 12, 20, 30, 60):
        p.write_bytes(good[:cut])
        assert tags.read_cover(p) is None                # truncated anywhere: no cover, no exception
    p.write_bytes(b"")
    assert tags.read_cover(p) is None


def test_mp3_picture_after_too_many_frames_is_not_looked_for(tmp_path):
    many = [frame("TXXX", b"\x00a")] * (tags.MAX_FRAMES + 5)
    p = mp3(tmp_path, many + [frame("APIC", apic(png()))])
    assert tags.read_cover(p) is None


def test_mp3_wrong_picture_bodies(tmp_path):
    for body in (b"", b"\x00", b"\x09image/png\x00\x03\x00" + png(), b"\x00image/png", b"\x00image/png\x00\x03",
                 b"\x01image/png\x00\x03" + b"\x00\x00\x00"[:1], b"\x00" + b"x" * 300):
        p = mp3(tmp_path, [frame("APIC", body)] if body else [frame("TIT2", b"\x00x")], name="w.mp3")
        assert tags.read_cover(p) is None


def test_mp3_compressed_or_encrypted_frame_is_skipped(tmp_path):
    p = mp3(tmp_path, [frame("APIC", apic(png()), flags=b"\x00\x80")])
    assert tags.read_cover(p) is None
    p = mp3(tmp_path, [frame("APIC", apic(png()), 4, flags=b"\x00\x08")], ver=4)
    assert tags.read_cover(p) is None


def test_non_regular_file_is_never_opened(tmp_path):
    import os
    fifo = tmp_path / "f.mp3"
    os.mkfifo(fifo)
    assert tags.read_cover(fifo) is None                 # does not block
    assert meta.read_cover(fifo, "flac") is None and meta.read_cover(fifo, "m4a") is None


# ---- FLAC --------------------------------------------------------------------------------------------------------
def flac_picture(img, mime=b"image/png", lie=None):
    n = len(img) if lie is None else lie
    return (struct.pack(">I", 3) + struct.pack(">I", len(mime)) + mime + struct.pack(">I", 0)
            + struct.pack(">IIII", 8, 8, 24, 0) + struct.pack(">I", n) + img)


def flac_file(tmp_path, blocks, name="a.flac"):
    out = b"fLaC" + bytes([0x00]) + (34).to_bytes(3, "big") + b"\x00" * 34
    for i, (t, body) in enumerate(blocks):
        out += bytes([t | (0x80 if i == len(blocks) - 1 else 0)]) + len(body).to_bytes(3, "big") + body
    p = tmp_path / name
    p.write_bytes(out + b"\x00" * 64)
    return p


def test_flac_picture_found_after_other_blocks(tmp_path):
    img = png()
    p = flac_file(tmp_path, [(1, b"\x00" * 5000), (4, b"\x00" * 8), (6, flac_picture(img))])
    assert meta.read_cover(p) == img


def test_flac_hostile_pictures(tmp_path):
    img = png()
    for body in (flac_picture(img, lie=10**9), flac_picture(img, lie=len(img) + 1), flac_picture(b"GIF89a" + b"\x00" * 40),
                 struct.pack(">I", 3) + struct.pack(">I", 10**9) + b"x" * 30, b"\x00" * 40, flac_picture(img)[:20]):
        p = flac_file(tmp_path, [(6, body)])
        assert meta.read_cover(p) is None
    # a block larger than the cap is skipped, never read
    p = flac_file(tmp_path, [(6, flac_picture(png() + b"\x00" * (tags.MAX_COVER_BYTES + 5000)))])
    assert meta.read_cover(p) is None
    # truncated mid-block, many blocks
    good = flac_file(tmp_path, [(6, flac_picture(img))]).read_bytes()
    p = tmp_path / "t.flac"
    for cut in (4, 8, 50, 60, 70):
        p.write_bytes(good[:cut])
        assert meta.read_cover(p) is None
    p = flac_file(tmp_path, [(1, b"")] * (meta.MAX_FLAC_BLOCKS + 3) + [(6, flac_picture(img))])
    assert meta.read_cover(p) is None


# ---- M4A ---------------------------------------------------------------------------------------------------------
def atom(kind, payload, size=None):
    return (len(payload) + 8 if size is None else size).to_bytes(4, "big") + kind + payload


def m4a_file(tmp_path, img, mime_type=14, name="a.m4a", moov_last=True, size_lie=None):
    data = atom(b"data", struct.pack(">II", mime_type, 0) + img, size_lie)
    ilst = atom(b"ilst", atom(b"\xa9nam", atom(b"data", struct.pack(">II", 1, 0) + b"T")) + atom(b"covr", data))
    moov = atom(b"moov", atom(b"udta", atom(b"meta", b"\x00\x00\x00\x00" + ilst)))
    ftyp = atom(b"ftyp", b"M4A \x00\x00\x00\x00M4A ")
    mdat = atom(b"mdat", b"\x00" * 200)
    p = tmp_path / name
    p.write_bytes(ftyp + (mdat + moov if moov_last else moov + mdat))
    return p


def test_m4a_cover_with_moov_at_the_end_or_front(tmp_path):
    img = png()
    assert meta.read_cover(m4a_file(tmp_path, img)) == img
    assert meta.read_cover(m4a_file(tmp_path, img, moov_last=False, name="b.m4a")) == img
    jp = b"\xff\xd8\xff\xe0" + b"\x00" * 40
    assert meta.read_cover(m4a_file(tmp_path, jp, 13, "c.m4a")) == jp


def test_m4a_hostile_atoms(tmp_path):
    img = png()
    assert meta.read_cover(m4a_file(tmp_path, b"GIF89a" + b"\x00" * 30)) is None
    assert meta.read_cover(m4a_file(tmp_path, img, size_lie=2**31, name="l.m4a")) is None     # a child larger than its parent
    p = tmp_path / "z.m4a"
    p.write_bytes(M4A + atom(b"moov", b"", size=0))                                          # size 0: to the end, no loop
    assert meta.read_cover(p) is None
    p.write_bytes(M4A + (1).to_bytes(4, "big") + b"moov" + (2**62).to_bytes(8, "big"))       # 64-bit size beyond the file
    assert meta.read_cover(p) is None
    p.write_bytes(M4A + atom(b"free", b"") * 5000 + m4a_file(tmp_path, img, name="n.m4a").read_bytes())
    assert meta.read_cover(p) is None                                                        # more atoms than the walk allows
    good = m4a_file(tmp_path, img, name="g.m4a").read_bytes()
    for cut in (7, 20, 40, 100, len(good) - 10):
        p.write_bytes(good[:cut])
        assert meta.read_cover(p) is None
    p.write_bytes(M4A + b"\x00\x00\x00\x03moov")                                              # size smaller than its header
    assert meta.read_cover(p) is None


def test_other_formats_have_no_cover(tmp_path):
    p = tmp_path / "a.ogg"
    p.write_bytes(b"OggS" + png())
    assert meta.read_cover(p, "ogg") is None and meta.read_cover(p, "wav") is None


# ---- scaling and storing ---------------------------------------------------------------------------------------
def test_make_cover_scales_down_once_with_pillow():
    Image = pytest.importorskip("PIL.Image")
    big = io.BytesIO()
    Image.new("RGB", (3000, 2000), (10, 200, 50)).save(big, "JPEG")
    out, kind = make_cover(big.getvalue())
    im = Image.open(io.BytesIO(out))
    assert kind == "jpg" and max(im.size) == soundlib.COVER_PX and im.size[0] / im.size[1] == pytest.approx(1.5, abs=0.02)
    small = jpeg(100, 100)
    assert make_cover(small) == (small, "jpg")                            # small enough: stored as it is
    out, kind = make_cover(png(900, 900))                                 # opaque PNG becomes a JPEG
    assert kind == "jpg" and max(Image.open(io.BytesIO(out)).size) == soundlib.COVER_PX
    out, kind = make_cover(png(900, 900, alpha=True))                     # transparency keeps the PNG
    assert kind == "png"


def test_make_cover_refuses_bombs_broken_and_foreign_data():
    pytest.importorskip("PIL.Image")
    bomb = bytearray(png(8, 8))
    bomb[16:24] = struct.pack(">II", 40000, 40000)                        # IHDR claims 1.6 gigapixels
    bomb[29:33] = struct.pack(">I", zlib.crc32(bytes(bomb[12:29])))
    assert make_cover(bytes(bomb)) is None
    make_cover(png()[:-20])                                               # truncated: never raises
    assert make_cover(b"\xff\xd8\xff" + b"\x00" * 100) is None            # magic only, no picture
    assert make_cover(b"GIF89a....") is None and make_cover(b"") is None
    assert make_cover(png() + b"\x00" * (tags.MAX_COVER_BYTES + 1)) is None


def test_make_cover_without_pillow_keeps_only_small_pictures(monkeypatch):
    monkeypatch.setitem(sys.modules, "PIL", None)
    monkeypatch.setitem(sys.modules, "PIL.Image", None)
    img = png()
    assert make_cover(img) == (img, "png")
    assert make_cover(png() + b"\x00" * soundlib.COVER_RAW_MAX) is None
    assert make_cover(b"not an image") is None


# ---- the library ---------------------------------------------------------------------------------------------------
def lib(root):
    return Library(root, disk_free=lambda p: 10**10, probe=lambda p, x: 1000)


def song(tmp_path, img=None, name="s.mp3"):
    frames = [frame("TIT2", b"\x00Song")] + ([frame("APIC", apic(img))] if img else [])
    return id3v2(frames) + AUDIO


def test_upload_stores_a_cover_next_to_the_sound(tmp_path):
    L = lib(tmp_path / "s")
    img = png()
    e = L.add_stream("a.mp3", io.BytesIO(song(tmp_path, img)))
    assert e["cover"] == "png"
    p = L.cover_path(e["id"])
    assert p == L.root / f"{e['id']}.cover.png" and p.read_bytes() == img
    e2 = L.add_stream("b.mp3", io.BytesIO(song(tmp_path)))
    assert e2["cover"] == "" and L.cover_path(e2["id"]) is None
    assert not any(n.endswith(".part") for n in map(str, L.root.iterdir()))
    assert lib(L.root).get(e["id"])["cover"] == "png"                     # persisted in the index


def test_delete_removes_the_cover_and_a_bad_id_has_none(tmp_path):
    L = lib(tmp_path / "s")
    e = L.add_stream("a.mp3", io.BytesIO(song(tmp_path, png())))
    L.delete(e["id"], [])
    assert not list(L.root.glob("*.cover.*"))
    assert L.cover_path(e["id"]) is None and L.cover_path("../../etc/passwd") is None


def test_background_pass_derives_covers_of_old_entries_and_remembers_none(tmp_path):
    L = lib(tmp_path / "s")
    a = L.add_stream("a.mp3", io.BytesIO(song(tmp_path, png())))["id"]
    b = L.add_stream("b.mp3", io.BytesIO(song(tmp_path)))["id"]
    for sid in (a, b):                                                     # as an index from before covers existed
        L.cover_path(sid) and L.cover_path(sid).unlink()
        L._index[sid].pop("cover")
    L._save()
    L2 = lib(L.root)
    assert L2.uncovered() == 2
    assert L2.covers_missing() == 1
    assert L2.get(a)["cover"] == "png" and L2.get(b)["cover"] == "" and L2.uncovered() == 0
    assert L2.covers_missing() == 0                                        # nothing is looked at twice
    assert json.loads((L.root / "index.json").read_text())["sounds"][b]["cover"] == ""


def test_background_pass_stops_on_request_and_survives_a_vanished_file(tmp_path):
    L = lib(tmp_path / "s")
    ids = [L.add_stream(f"{i}.mp3", io.BytesIO(song(tmp_path, png(color=(i, 0, 0)))))["id"] for i in range(6)]
    for sid in ids:
        L.cover_path(sid).unlink()
        L._index[sid].pop("cover")
    (L.root / L._index[ids[0]]["file"]).unlink()                           # a file that is gone
    n = {"k": 0}

    def stop():
        n["k"] += 1
        return n["k"] > 3
    assert L.covers_missing(stop) == 2 and L.uncovered() == 4              # the vanished one stays unlooked, the stop leaves three
    assert L.covers_missing() == 3


def test_a_changed_file_loses_its_stale_cover_at_boot(tmp_path):
    L = lib(tmp_path / "s")
    e = L.add_stream("a.mp3", io.BytesIO(song(tmp_path, png())))
    (L.root / e["file"]).write_bytes(song(tmp_path) + b"\x00" * 10)        # the file changed on disk
    L2 = lib(L.root)
    assert "cover" not in L2.get(e["id"]) and L2.cover_path(e["id"]) is None
    assert not list(L.root.glob("*.cover.*"))
    L2.covers_missing()
    assert L2.get(e["id"])["cover"] == ""


def test_the_background_thread_runs_the_cover_pass(tmp_path):
    import time
    L = lib(tmp_path / "s")
    e = L.add_stream("a.mp3", io.BytesIO(song(tmp_path, png())))
    L.cover_path(e["id"]).unlink()
    L._index[e["id"]].pop("cover")
    L.start_hashing()
    for _ in range(200):
        if not L.uncovered():
            break
        time.sleep(0.02)
    L.stop_hashing()
    assert L.get(e["id"])["cover"] == "png"


def test_a_cover_file_that_is_a_symlink_is_never_served(tmp_path):
    L = lib(tmp_path / "s")
    e = L.add_stream("a.mp3", io.BytesIO(song(tmp_path, png())))
    p = L.cover_path(e["id"])
    p.unlink()
    secret = tmp_path / "secret"
    secret.write_text("x")
    p.symlink_to(secret)
    assert L.cover_path(e["id"]) is None


# ---- HTTP route and status -----------------------------------------------------------------------------------------
@pytest.fixture
def rig(tmp_path):
    svc = make_service(tmp_path)
    img = png()
    sid = svc.library.add_stream("c.mp3", io.BytesIO(song(tmp_path, img)))["id"]
    plain = svc.library.add_stream("p.mp3", io.BytesIO(song(tmp_path)))["id"]
    svc.put_board(board([tile("withcover", sid), tile("plain", plain)], [], {}))
    app = create_app(Engine(MockTransport(), Scoreboard()), "captures", sound=svc)
    return svc, app, sid, plain, img


def test_cover_route_serves_with_cache_headers_and_404s_without(rig):
    svc, app, sid, plain, img = rig
    c = TestClient(app, client=LOCAL)
    r = c.get(f"/api/sound/library/{sid}/cover")
    assert r.status_code == 200 and r.content == img and r.headers["content-type"] == "image/png"
    assert "max-age" in r.headers["cache-control"] and r.headers.get("etag")
    assert c.get(f"/api/sound/library/{plain}/cover").status_code == 404
    assert c.get("/api/sound/library/nothex/cover").status_code == 404
    assert c.get("/api/sound/library/..%2f..%2fetc%2fpasswd/cover").status_code == 404
    assert TestClient(app, client=("192.168.9.9", 5000)).get(f"/api/sound/library/{sid}/cover").status_code == 401


def test_library_list_and_the_playlist_view_carry_the_cover_flag(rig):
    svc, app, sid, plain, img = rig
    c = TestClient(app, client=LOCAL)
    by = {s["id"]: s for s in c.get("/api/sound/library").json()["sounds"]}
    assert by[sid]["cover"] == "png" and by[plain]["cover"] == ""
    tracks = svc.get_disco()["tracks"] if hasattr(svc, "get_disco") else []
    assert all("cover" in t for t in tracks)


def test_status_now_playing_names_the_sound_and_its_cover(rig):
    svc, app, sid, plain, img = rig
    c = TestClient(app, client=LOCAL)
    assert c.post("/api/sound/play", json={"tile_id": "withcover"}).status_code == 200
    m = c.get("/api/sound/status").json()["music"]
    assert m["sound_id"] == sid and m["cover"] and m["cover"] == svc.library.get(sid)["cover_v"]
    assert c.post("/api/sound/play", json={"tile_id": "plain"}).status_code == 200
    m = c.get("/api/sound/status").json()["music"]
    assert m["sound_id"] == plain and m["cover"] == ""


def test_a_trainer_phone_reads_covers_and_nothing_else_of_the_library(tmp_path):
    from stadionuhr.auth import OP_COOKIE
    svc = make_service(tmp_path / "snd")
    img = png()
    sid = svc.library.add_stream("c.mp3", io.BytesIO(song(tmp_path, img)))["id"]
    app = create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "cap", data_dir=tmp_path / "data", sound=svc)
    op = TestClient(app, client=LOCAL)
    pair = op.post("/api/trainer/pairing").json()["url"].rsplit("/t/", 1)[1]
    phone = TestClient(app, client=("192.168.1.60", 4000))
    assert phone.get(f"/t/{pair}", follow_redirects=False).status_code == 303 and phone.cookies.get(OP_COOKIE)
    r = phone.get(f"/api/sound/library/{sid}/cover")
    assert r.status_code == 200 and r.content == img
    assert phone.get("/api/sound/library/nothex/cover").status_code == 404
    assert phone.get("/api/sound/library").status_code == 200                       # the list stays allowed as before
    assert phone.get(f"/api/sound/library/{sid}/file").status_code == 403
    assert phone.post("/api/sound/library/zip").status_code == 403
    assert phone.patch(f"/api/sound/library/{sid}", json={"name": "x"}).status_code == 403
    assert phone.delete(f"/api/sound/library/{sid}").status_code == 403
    assert phone.post(f"/api/sound/library/{sid}/play").status_code == 403
    assert phone.post("/api/sound/library/upload").status_code != 403              # uploads were allowed before and stay so
    assert TestClient(app, client=("192.168.9.9", 5000)).get(f"/api/sound/library/{sid}/cover").status_code == 401


# ---- review of PR 180: changed files, why a cover is missing, 304, versions, nosniff ---------------------------------
def test_a_file_changed_after_the_boot_budget_gets_a_new_cover_from_the_background_pass(tmp_path, monkeypatch):
    L = lib(tmp_path / "s")
    e = L.add_stream("a.mp3", io.BytesIO(song(tmp_path, png(color=(9, 9, 9)))))
    old_v = L.get(e["id"])["cover_v"]
    (L.root / e["file"]).write_bytes(song(tmp_path, png(color=(200, 1, 1))) + b"\x00" * 7)
    monkeypatch.setattr(soundlib, "LOAD_BUDGET_S", -1.0)                  # the boot has no time left for tags
    L2 = lib(L.root)
    assert L2.get(e["id"])["cover"] == "png" and L2.uncovered() == 1       # still the old one, but known to be stale
    assert L2.covers_missing() == 1
    new = L2.get(e["id"])
    assert new["cover_v"] and new["cover_v"] != old_v
    assert L2.cover_path(e["id"]).read_bytes() == png(color=(200, 1, 1))
    assert L2.uncovered() == 0 and L2.covers_missing() == 0


def test_no_picture_is_never_retried_but_large_and_errors_are(tmp_path, monkeypatch):
    pytest.importorskip("PIL.Image")                                       # the retry of a large cover needs Pillow to appear
    L = lib(tmp_path / "s")
    plain = L.add_stream("n.mp3", io.BytesIO(song(tmp_path)))["id"]
    assert L.get(plain)["cover_why"] == "none"
    big = png() + b"\x00" * soundlib.COVER_RAW_MAX
    with monkeypatch.context() as m:
        m.setitem(sys.modules, "PIL", None)
        m.setitem(sys.modules, "PIL.Image", None)
        large = L.add_stream("l.mp3", io.BytesIO(song(tmp_path, big)))["id"]
    assert L.get(large)["cover"] == "" and L.get(large)["cover_why"] == "large"
    calls = []
    real = soundlib.read_cover
    monkeypatch.setattr(soundlib, "read_cover", lambda *a, **k: calls.append(a[0].name) or real(*a, **k))
    L2 = lib(L.root)
    assert L2.uncovered() == 1                                             # Pillow is there now: only the large one
    assert L2.covers_missing() == 1 and calls == [L2.get(large)["file"]]
    assert L2.get(large)["cover"] and L2.get(large)["cover_why"] == ""
    assert L2.get(plain)["cover_why"] == "none"
    # a read error is retried at the next boot, once per process
    L2._index[plain].pop("cover")
    L2._index[plain]["cover_why"] = "error"
    real_open = tags._open_regular
    monkeypatch.setattr(tags, "_open_regular", lambda p: (_ for _ in ()).throw(PermissionError("no")))
    assert L2.covers_missing() == 0 and L2.get(plain)["cover_why"] == "error"
    monkeypatch.setattr(tags, "_open_regular", real_open)
    assert L2.covers_missing() == 0 and L2.get(plain)["cover_why"] == "error"      # same process: not again
    L3 = lib(L2.root)
    assert L3.covers_missing() == 0 and L3.get(plain)["cover_why"] == "none"       # next boot: read fine, no picture


def test_stale_part_files_are_removed_by_the_background_pass(tmp_path):
    import os
    import time
    L = lib(tmp_path / "s")
    L.add_stream("a.mp3", io.BytesIO(song(tmp_path)))
    stale, fresh = L.root / ("a" * 32 + ".cover.part"), L.root / ("b" * 32 + ".cover.part")
    stale.write_bytes(b"x")
    fresh.write_bytes(b"x")
    os.utime(stale, (time.time() - 3600, time.time() - 3600))
    L.covers_missing()
    assert not stale.exists() and fresh.exists()


def test_cover_response_has_etag_304_nosniff_and_a_versioned_url(rig):
    svc, app, sid, plain, img = rig
    c = TestClient(app, client=LOCAL)
    r = c.get(f"/api/sound/library/{sid}/cover")
    ver = svc.library.get(sid)["cover_v"]
    assert r.headers["etag"] == f'"{ver}"' and r.headers["x-content-type-options"] == "nosniff"
    r2 = c.get(f"/api/sound/library/{sid}/cover", headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 304 and r2.content == b"" and r2.headers["etag"] == r.headers["etag"]
    assert "max-age" in r2.headers["cache-control"]
    assert c.get(f"/api/sound/library/{sid}/cover", headers={"If-None-Match": '"other"'}).status_code == 200
    assert c.get(f"/api/sound/library/{sid}/cover", headers={"If-None-Match": f'W/"x", "{ver}"'}).status_code == 304
    assert c.get(f"/api/sound/library/{sid}/cover?v={ver}").status_code == 200       # the version in the URL is ignored by the server
    lst = {s["id"]: s for s in c.get("/api/sound/library").json()["sounds"]}
    assert lst[sid]["cover_v"] == ver and not lst[plain].get("cover_v")
