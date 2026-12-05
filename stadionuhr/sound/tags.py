"""Title, artist, album and track of an audio file: ID3v2 (2.2, 2.3, 2.4) text frames, else an ID3v1 tag at the end.

The no-dependency reader and the only one meta.py uses for MP3 tags (also for USB listings and at boot). It reads only
frame headers and the four text frames it needs, seeks past everything else (cover images), and never trusts a size: every read is bounded, and so is
the work: at most MAX_FRAMES frame headers and MAX_SCAN_BYTES read bytes per tag (a crafted 16 MB tag of tiny frames
costs 200 header reads, not 1.5 million). Only regular files are opened, never blocking (a FIFO on a stick).

``read_cover`` is the one reader that does take a picture (ID3 APIC, 2.2 PIC), with its own bounds: at most MAX_FRAMES
frame headers, one picture of at most MAX_COVER_BYTES, and the type by its magic bytes (JPEG or PNG), never by the
declared mime type.
"""

from __future__ import annotations

import contextlib
import os
import stat
from typing import BinaryIO

MAX_TAG_BYTES = 16 * 1024 * 1024     # an ID3v2 tag larger than this is ignored
MAX_TEXT_BYTES = 4096                # one text frame
MAX_FRAMES = 200                     # frame headers parsed per tag (title, artist and album come first in practice)
MAX_SCAN_BYTES = 64 * 1024           # bytes read per tag (headers plus at most three text frames; skipped frames are seeked)
MAX_FIELD = 200
FRAMES = {"TIT2": "title", "TPE1": "artist", "TALB": "album", "TRCK": "track",
          "TT2": "title", "TP1": "artist", "TAL": "album", "TRK": "track"}
WANT = len(set(FRAMES.values()))
MAX_COVER_BYTES = 8 * 1024 * 1024    # one embedded picture; a larger one is skipped unread
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"


def image_kind(data: bytes) -> str | None:
    """"jpg" or "png" by the magic bytes, None for anything else (the declared mime type is never trusted)."""
    if data.startswith(JPEG_MAGIC):
        return "jpg"
    if data.startswith(PNG_MAGIC):
        return "png"
    return None


def _syncsafe(b: bytes) -> int:
    return (b[0] & 0x7F) << 21 | (b[1] & 0x7F) << 14 | (b[2] & 0x7F) << 7 | (b[3] & 0x7F)


def _text(data: bytes) -> str:
    if not data:
        return ""
    enc, body = data[0], data[1:]
    try:
        if enc == 0:
            s = body.decode("latin-1")
        elif enc == 1:
            s = body.decode("utf-16")
        elif enc == 2:
            s = body.decode("utf-16-be")
        elif enc == 3:
            s = body.decode("utf-8")
        else:
            return ""
    except UnicodeDecodeError:
        return ""
    s = s.split("\x00")[0]          # 2.4 may hold several values: the first one
    return "".join(c for c in s if c.isprintable()).strip()[:MAX_FIELD]


def _v2(f: BinaryIO) -> dict[str, str]:
    head = f.read(10)
    if len(head) < 10 or head[:3] != b"ID3" or head[3] not in (2, 3, 4) or any(b & 0x80 for b in head[6:10]):
        return {}
    ver, flags, size = head[3], head[5], _syncsafe(head[6:10])
    if size > MAX_TAG_BYTES:
        return {}
    end = 10 + size
    if ver == 3 and flags & 0x40:          # extended header (2.3: size excludes itself)
        ext = f.read(4)
        if len(ext) < 4:
            return {}
        f.seek(int.from_bytes(ext, "big"), os.SEEK_CUR)
    elif ver == 4 and flags & 0x40:        # 2.4: syncsafe size includes itself
        ext = f.read(4)
        if len(ext) < 4:
            return {}
        f.seek(_syncsafe(ext) - 4, os.SEEK_CUR)
    out: dict[str, str] = {}
    hlen, idlen = (6, 3) if ver == 2 else (10, 4)
    frames = scanned = 0
    while f.tell() + hlen <= end and len(out) < WANT and frames < MAX_FRAMES and scanned + hlen <= MAX_SCAN_BYTES:
        frames += 1
        scanned += hlen
        fh = f.read(hlen)
        if len(fh) < hlen or fh[0] == 0:
            break                               # padding
        fid = fh[:idlen].decode("latin-1", "replace")
        if ver == 2:
            fsize = int.from_bytes(fh[3:6], "big")
        elif ver == 4:
            fsize = _syncsafe(fh[4:8])
        else:
            fsize = int.from_bytes(fh[4:8], "big")
        if fsize <= 0 or f.tell() + fsize > end:
            break
        key = FRAMES.get(fid)
        compressed = ver != 2 and (fh[9] & (0x0C if ver == 4 else 0xC0))
        if key and key not in out and fsize <= MAX_TEXT_BYTES and not compressed and scanned + fsize <= MAX_SCAN_BYTES:
            scanned += fsize
            v = _text(f.read(fsize))
            if v:
                out[key] = v
        else:
            f.seek(fsize, os.SEEK_CUR)
    return out


def _v1(f: BinaryIO) -> dict[str, str]:
    try:
        f.seek(-128, os.SEEK_END)
    except OSError:
        return {}
    t = f.read(128)
    if len(t) != 128 or t[:3] != b"TAG":
        return {}
    out = {}
    for key, a, b in (("title", 3, 33), ("artist", 33, 63), ("album", 63, 93)):
        v = t[a:b].split(b"\x00")[0].decode("latin-1").strip()
        if v:
            out[key] = "".join(c for c in v if c.isprintable())[:MAX_FIELD]
    if t[125] == 0 and t[126]:              # ID3v1.1: the track number in the last comment byte
        out["track"] = str(t[126])
    return out


def _open_regular(path: str | os.PathLike) -> BinaryIO | None:
    """The file opened for reading if it is a regular file; never blocks (O_NONBLOCK: a FIFO or a device would)."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOCTTY", 0))
    try:
        if stat.S_ISREG(os.fstat(fd).st_mode):
            f, fd = os.fdopen(fd, "rb"), -1
            return f
        return None
    finally:
        if fd >= 0:
            os.close(fd)


def read_tags(path: str | os.PathLike) -> dict[str, str]:
    """{"title", "artist", "album", "track"} as far as present (the track as its text, "3/12"); {} for a file without
    tags, one that cannot be read, or anything that is not a regular file."""
    with contextlib.suppress(OSError, ValueError):
        f = _open_regular(path)
        if f is None:
            return {}
        with f:
            return _read(f)
    return {}


def _read(f: BinaryIO) -> dict[str, str]:
    tags = _v2(f)
    if len(tags) < WANT:
        for k, v in _v1(f).items():
            tags.setdefault(k, v)
    return tags


def _picture(data: bytes, ver: int) -> bytes | None:
    """The image bytes of an APIC (2.3, 2.4) or PIC (2.2) frame body: encoding, mime type (PIC: three letters), picture type,
    description, then the data. None when the frame is cut short or holds no JPEG or PNG."""
    if len(data) < 6 or data[0] > 3:
        return None
    enc = data[0]
    i = 4 if ver == 2 else data.find(b"\x00", 1) + 1
    if i <= 0 or i >= len(data):
        return None
    i += 1                                       # the picture type
    wide = enc in (1, 2)                         # UTF-16 descriptions end with two zero bytes (on an even offset)
    if wide:
        while i + 1 < len(data) and data[i:i + 2] != b"\x00\x00":
            i += 2
        i += 2
    else:
        j = data.find(b"\x00", i)
        i = len(data) if j < 0 else j + 1
    img = data[i:]
    return img if image_kind(img) else None


def _cover(f: BinaryIO) -> bytes | None:
    head = f.read(10)
    if len(head) < 10 or head[:3] != b"ID3" or head[3] not in (2, 3, 4) or any(b & 0x80 for b in head[6:10]):
        return None
    ver, flags, size = head[3], head[5], _syncsafe(head[6:10])
    if size > MAX_TAG_BYTES:
        return None
    end = 10 + size
    if ver == 3 and flags & 0x40:
        ext = f.read(4)
        if len(ext) < 4:
            return None
        f.seek(int.from_bytes(ext, "big"), os.SEEK_CUR)
    elif ver == 4 and flags & 0x40:
        ext = f.read(4)
        if len(ext) < 4:
            return None
        f.seek(_syncsafe(ext) - 4, os.SEEK_CUR)
    hlen, idlen = (6, 3) if ver == 2 else (10, 4)
    want = "PIC" if ver == 2 else "APIC"
    for _ in range(MAX_FRAMES):
        if f.tell() + hlen > end:
            break
        fh = f.read(hlen)
        if len(fh) < hlen or fh[0] == 0:
            break
        fid = fh[:idlen].decode("latin-1", "replace")
        if ver == 2:
            fsize = int.from_bytes(fh[3:6], "big")
        elif ver == 4:
            fsize = _syncsafe(fh[4:8])
        else:
            fsize = int.from_bytes(fh[4:8], "big")
        if fsize <= 0 or f.tell() + fsize > end:
            break
        fflags = fh[9] if ver != 2 else 0
        plain = not (fflags & (0x0C if ver == 4 else 0xC0))          # not compressed, not encrypted
        if fid == want and plain and fsize <= MAX_COVER_BYTES:
            data = f.read(fsize)
            if len(data) < fsize:
                return None
            if (ver == 4 and fflags & 0x02) or (ver != 4 and flags & 0x80):    # unsynchronisation: FF 00 stands for FF
                data = data.replace(b"\xff\x00", b"\xff")
            if ver == 4 and fflags & 0x01:                                    # a data length indicator in front
                data = data[4:]
            img = _picture(data, ver)
            if img:
                return img
        else:
            f.seek(fsize, os.SEEK_CUR)
    return None


def read_cover(path: str | os.PathLike, errors: list | None = None) -> bytes | None:
    """The embedded picture (JPEG or PNG bytes) of an MP3's ID3v2 tag, None when there is none or the tag is damaged. A file
    that cannot be read (not a missing picture) appends "error" to ``errors``."""
    try:
        f = _open_regular(path)
        if f is None:
            return None
        with f:
            return _cover(f)
    except OSError:
        if errors is not None:
            errors.append("error")
    except ValueError:
        pass
    return None
