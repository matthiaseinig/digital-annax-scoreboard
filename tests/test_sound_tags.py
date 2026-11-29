"""ID3 reader: v2.3 and v2.4 text frames, UTF-16 and Latin-1, a cover image skipped, v1 fallback, hostile sizes."""
from stadionuhr.sound.tags import read_tags


def syncsafe(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def frame(fid, payload, ver=3):
    size = syncsafe(len(payload)) if ver == 4 else len(payload).to_bytes(4, "big")
    return fid.encode() + size + b"\x00\x00" + payload


def id3v2(frames, ver=3, pad=32):
    body = b"".join(frames) + b"\x00" * pad
    return b"ID3" + bytes([ver, 0, 0]) + syncsafe(len(body)) + body


AUDIO = b"\xff\xfb\x90\x00" + b"\x00" * 400


def test_v23_utf16_and_latin1_with_a_cover_in_between(tmp_path):
    p = tmp_path / "a.mp3"
    p.write_bytes(id3v2([frame("TIT2", b"\x01" + "Süße Ölung".encode("utf-16")),
                         frame("APIC", b"\x00image/jpeg\x00\x03\x00" + b"\xaa" * 50_000),
                         frame("TPE1", b"\x00" + "Mötley".encode("latin-1")),
                         frame("TALB", b"\x00Live")]) + AUDIO)
    assert read_tags(p) == {"title": "Süße Ölung", "artist": "Mötley", "album": "Live"}


def test_v24_utf8_syncsafe_frame_sizes(tmp_path):
    p = tmp_path / "b.mp3"
    p.write_bytes(id3v2([frame("TPE1", b"\x03" + "Die Ärzte".encode(), 4), frame("TIT2", b"\x03Schrei nach Liebe\x00", 4)], 4)
                  + AUDIO)
    assert read_tags(p) == {"title": "Schrei nach Liebe", "artist": "Die Ärzte"}


def test_v1_fallback_and_no_tags(tmp_path):
    p = tmp_path / "c.mp3"
    v1 = b"TAG" + b"Titel".ljust(30, b"\x00") + b"Band".ljust(30, b"\x00") + b"".ljust(30, b"\x00") + b"\x00" * 35
    p.write_bytes(AUDIO + v1)
    assert read_tags(p) == {"title": "Titel", "artist": "Band"}
    q = tmp_path / "d.mp3"
    q.write_bytes(AUDIO)
    assert read_tags(q) == {}
    assert read_tags(tmp_path / "missing.mp3") == {}


def test_hostile_sizes_never_read_past_the_tag(tmp_path):
    p = tmp_path / "e.mp3"
    bad = b"TIT2" + (10 ** 9).to_bytes(4, "big") + b"\x00\x00" + b"\x00x"
    p.write_bytes(b"ID3\x03\x00\x00" + syncsafe(len(bad)) + bad + AUDIO)
    assert read_tags(p) == {}
    q = tmp_path / "f.mp3"
    q.write_bytes(b"ID3\x03\x00\x00\x7f\x7f\x7f\x7f" + AUDIO)     # tag size far beyond the file
    assert read_tags(q) == {}
