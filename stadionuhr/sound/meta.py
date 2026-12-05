"""Song metadata of an audio file: title, artist, album, track number, and a duration. Every read is bounded.

Tags, in this order, each step only when the one before found neither title nor artist:

1. ``tags.py``: the small in-process ID3 reader (MP3), bounded in bytes and frames, covers are seeked past. MP3 tags
   come only from here: mutagen's ID3 parser costs about 5 s per MB of a tag made of tiny frames.
2. mutagen's easy tags (FLAC, OGG, M4A), never on the file itself: on the first ``HEAD_BYTES`` (plus the last
   ``TAIL_BYTES`` for Ogg, where the length is; for FLAC only its STREAMINFO and VORBIS_COMMENT blocks, covers are
   seeked past) copied into memory, so a huge tag or cover costs at most that. An OGG or M4A whose tags lie beyond
   that (a large embedded cover before them) has no tags from this step.
   Optional: without mutagen this step finds nothing.
3. ffprobe's format tags merged with the tags of the first audio stream (Ogg keeps its Vorbis comments on the stream,
   not on the format), ``ffprobe=True`` only: an upload, never the boot or a USB listing; file protocol only, with
   the demuxer of the sniffed type, 10 s at most. This is what recovers an M4A whose moov atom lies beyond
   ``HEAD_BYTES`` and an OGG whose comments lie beyond the capped copy (a large picture first), when ffprobe is
   installed. At boot such a file keeps no tags.

Covers (``read_cover``): the embedded picture of an MP3 (ID3 APIC, tags.py), FLAC (PICTURE block) or M4A (``covr`` atom),
read by the same rules: block and atom headers are walked by seeking (at most MAX_FLAC_BLOCKS and MAX_ATOMS headers), one
picture of at most MAX_COVER_BYTES is read, the type comes from the magic bytes (JPEG or PNG), no external tool.

Every value is sanitized (control characters, bounded length, Unicode NFC, UTF-8 text that was decoded as Latin-1 is
repaired). A missing, empty or broken tag never raises. Pure reads, no writes.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import subprocess
import unicodedata
import wave
from pathlib import Path

from .tags import MAX_COVER_BYTES, _open_regular, image_kind, read_cover as _mp3_cover, read_tags

MAX_FIELD = 200
KEYS = ("title", "artist", "album")
HEAD_BYTES = 256 * 1024          # what mutagen sees of a FLAC, OGG or M4A file
TAIL_BYTES = 64 * 1024           # Ogg: the last page holds the length
MAX_FLAC_BLOCKS = 64             # FLAC metadata block headers walked
MAX_ATOMS = 200                  # M4A atom headers walked looking for the cover
FFPROBE_TIMEOUT_S = 10
FFPROBE_FORMAT = {"mp3": "mp3", "ogg": "ogg", "wav": "wav", "flac": "flac", "m4a": "mov"}


def clean_text(v: object) -> str:
    """One tag value as display text: first value of a list, no control characters, NFC, bounded."""
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    s = str(v if v is not None else "").replace("\x00", " ")
    with contextlib.suppress(UnicodeError):          # UTF-8 bytes that a reader took for Latin-1 (Ã¤ for ä)
        if re.search("[Â-ô][\u0080-¿]", s):
            s = s.encode("latin-1").decode("utf-8")
    s = unicodedata.normalize("NFC", s)
    return " ".join("".join(c for c in s if c.isprintable() or c.isspace()).split())[:MAX_FIELD]


def clean_track(v: object) -> int | None:
    """"3", "3/12" or 3 as the track number; None when it is not a number from 1 to 9999."""
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    m = re.match(r"\s*(\d{1,4})\b", str(v if v is not None else ""))
    n = int(m.group(1)) if m else 0
    return n if 1 <= n <= 9999 else None


def _flac_head(f) -> bytes:
    """fLaC with only its STREAMINFO and VORBIS_COMMENT blocks (when they fit in HEAD_BYTES); every other block (cover,
    padding, seek table) is seeked past, never read. At most MAX_FLAC_BLOCKS block headers."""
    if f.read(4) != b"fLaC":
        return b""
    kept: list[tuple[int, bytes]] = []
    total = 4
    for _ in range(MAX_FLAC_BLOCKS):
        h = f.read(4)
        if len(h) < 4:
            break
        last, btype, size = h[0] & 0x80, h[0] & 0x7F, int.from_bytes(h[1:4], "big")
        if btype in (0, 4) and total + 4 + size <= HEAD_BYTES:
            data = f.read(size)
            if len(data) < size:
                break
            kept.append((btype, data))
            total += 4 + size
        else:
            f.seek(size, io.SEEK_CUR)
        if last:
            break
    return b"fLaC" + b"".join(bytes([t | (0x80 if i == len(kept) - 1 else 0)]) + len(d).to_bytes(3, "big") + d
                              for i, (t, d) in enumerate(kept))


def _capped(path: Path, ext: str) -> io.BytesIO | None:
    """The head of a regular file (and for Ogg its tail behind it; for FLAC only its stream info and comments) in
    memory; None when it cannot be read."""
    with contextlib.suppress(OSError, ValueError):
        f = _open_regular(path)
        if f is None:
            return None
        with f:
            if ext == "flac":
                return io.BytesIO(_flac_head(f))
            data = f.read(HEAD_BYTES)
            if ext == "ogg":
                size = f.seek(0, io.SEEK_END)
                if size > HEAD_BYTES:
                    f.seek(max(HEAD_BYTES, size - TAIL_BYTES))
                    data += f.read(TAIL_BYTES)
            return io.BytesIO(data)
    return None


def _mutagen(path: Path, ext: str) -> tuple[dict, int | None]:
    """Tags and length from mutagen on the capped copy (never MP3, never WAV); ({}, None) without mutagen."""
    if ext in ("mp3", "wav"):
        return {}, None
    try:
        import mutagen  # type: ignore
    except ImportError:
        return {}, None
    buf = _capped(path, ext)
    if buf is None:
        return {}, None
    out: dict = {}
    dur = None
    with contextlib.suppress(Exception):             # a broken or cut file raises anything: that is "no tags"
        f = mutagen.File(buf, easy=True)
        info = getattr(f, "info", None)
        if info is not None and getattr(info, "length", 0):
            dur = round(info.length * 1000)
        tags = getattr(f, "tags", None) or {}
        for k in KEYS:
            v = clean_text(tags.get(k))
            if v:
                out[k] = v
        n = clean_track(tags.get("tracknumber"))
        if n:
            out["track"] = n
    return out, dur


def ffprobe_cmd(exe: str, path: Path, ext: str, entries: str, fmt: str, select: str = "") -> list[str]:
    """ffprobe on a local file only: no other protocol, the demuxer of the sniffed type (no probing of formats)."""
    cmd = [exe, "-v", "error", "-protocol_whitelist", "file"]
    if ext in FFPROBE_FORMAT:
        cmd += ["-f", FFPROBE_FORMAT[ext]]
    if select:
        cmd += ["-select_streams", select]
    return cmd + ["-show_entries", entries, "-of", fmt, "file:" + str(path)]


def _ffprobe(path: Path, ext: str) -> dict:
    exe = shutil.which("ffprobe")
    if not exe:
        return {}
    out: dict = {}
    with contextlib.suppress(Exception):
        r = subprocess.run(ffprobe_cmd(exe, path, ext, "format_tags:stream_tags", "json", "a:0"),
                           capture_output=True, text=True, timeout=FFPROBE_TIMEOUT_S, check=False)
        data = json.loads(r.stdout or "{}")
        streams = data.get("streams") or [{}]
        tags: dict = {}
        for raw in ((streams[0] or {}).get("tags"), (data.get("format") or {}).get("tags")):   # format wins
            tags.update({str(k).lower(): v for k, v in (raw or {}).items()})
        for k in KEYS:
            v = clean_text(tags.get(k))
            if v:
                out[k] = v
        n = clean_track(tags.get("track") or tags.get("tracknumber"))
        if n:
            out["track"] = n
    return out


def read_meta(path: str | Path, ext: str = "", mutagen: bool = True, ffprobe: bool = True) -> dict:
    """{"title", "artist", "album", "track"} as far as present, plus "duration_ms" when mutagen knew it (keys without
    a value are left out); never raises. ``mutagen=False, ffprobe=False``: only the in-process ID3 reader (USB)."""
    p = Path(path)
    ext = ext or p.suffix.lstrip(".").lower()
    meta: dict = {}
    for k, v in read_tags(p).items():
        v = clean_track(v) if k == "track" else clean_text(v)
        if v:
            meta[k] = v
    dur = None
    if mutagen and not meta.get("title") and not meta.get("artist"):
        found, dur = _mutagen(p, ext)
        for k, v in found.items():
            meta.setdefault(k, v)
    if ffprobe and not meta.get("title") and not meta.get("artist") and ext != "wav":
        for k, v in _ffprobe(p, ext).items():
            meta.setdefault(k, v)
    if dur:
        meta["duration_ms"] = dur
    return meta


def _mp3_ms(path: Path) -> int | None:
    """MP3 length from the first frames (Xing/VBRI header or the bitrate), the ID3 tag skipped by its size: mutagen's
    MPEGInfo searches at most 1 MB for a frame and never parses the tag."""
    from mutagen.mp3 import MPEGInfo  # type: ignore

    f = _open_regular(path)
    if f is None:
        return None
    with f:
        n = MPEGInfo(f).length
    return round(n * 1000) if n else None


def _flac_ms(path: Path) -> int | None:
    """FLAC length from STREAMINFO, the first metadata block (42 bytes in)."""
    buf = _capped(path, "flac")
    head = buf.read(42) if buf else b""
    if len(head) < 42 or head[:4] != b"fLaC" or head[4] & 0x7F != 0:
        return None
    rate = int.from_bytes(head[18:21], "big") >> 4
    total = int.from_bytes(head[21:26], "big") & 0xFFFFFFFFF
    return round(total * 1000 / rate) if rate and total else None


def probe_ms(path: str | Path, ext: str, ffprobe: bool = True) -> int | None:
    """Duration in ms, bounded: wave (WAV), the MP3 frame headers or FLAC STREAMINFO, mutagen on the capped copy (OGG,
    M4A), else ffprobe (``ffprobe=True``), else None. Never raises."""
    p = Path(path)
    if ext == "wav":
        with contextlib.suppress(Exception), wave.open(str(p), "rb") as w:
            if w.getframerate():
                return round(w.getnframes() * 1000 / w.getframerate())
    ms = None
    with contextlib.suppress(Exception):
        if ext == "mp3":
            ms = _mp3_ms(p)
        elif ext == "flac":
            ms = _flac_ms(p)
        elif ext in ("ogg", "m4a"):
            ms = _mutagen_length(p, ext)
    if ms:
        return ms
    exe = shutil.which("ffprobe") if ffprobe else None
    if exe:
        with contextlib.suppress(Exception):
            r = subprocess.run(ffprobe_cmd(exe, p, ext, "format=duration", "csv=p=0"),
                               capture_output=True, text=True, timeout=FFPROBE_TIMEOUT_S, check=False)
            return round(float(r.stdout.strip()) * 1000)
    return None


def _mutagen_length(path: Path, ext: str) -> int | None:
    try:
        import mutagen  # type: ignore
    except ImportError:
        return None
    buf = _capped(path, ext)
    if buf is None:
        return None
    f = mutagen.File(buf)
    n = getattr(getattr(f, "info", None), "length", 0)
    return round(n * 1000) if n else None


def _flac_cover(f) -> bytes | None:
    """The first PICTURE block (type 6) of a FLAC file that holds a JPEG or PNG within MAX_COVER_BYTES."""
    if f.read(4) != b"fLaC":
        return None
    for _ in range(MAX_FLAC_BLOCKS):
        h = f.read(4)
        if len(h) < 4:
            return None
        last, btype, size = h[0] & 0x80, h[0] & 0x7F, int.from_bytes(h[1:4], "big")
        if btype == 6 and 32 <= size <= MAX_COVER_BYTES + 4096:
            body = f.read(size)
            if len(body) < size:
                return None
            img = _flac_picture(body)
            if img:
                return img
        else:
            f.seek(size, io.SEEK_CUR)
        if last:
            return None
    return None


def _flac_picture(b: bytes) -> bytes | None:
    """The picture data of a METADATA_BLOCK_PICTURE body: type, mime, description, size and depth fields, then the data;
    every length is checked against the body."""
    pos = 4
    for _ in range(2):                               # mime type, description: a length and that many bytes
        if pos + 4 > len(b):
            return None
        pos += 4 + int.from_bytes(b[pos:pos + 4], "big")
    pos += 16                                        # width, height, depth, colours
    if pos + 4 > len(b):
        return None
    n = int.from_bytes(b[pos:pos + 4], "big")
    pos += 4
    if n > MAX_COVER_BYTES or pos + n > len(b):
        return None
    img = b[pos:pos + n]
    return img if image_kind(img) else None


def _atom(f, limit: int) -> tuple[bytes, int, int] | None:
    """(type, payload start, payload end) of the atom at the position, None past ``limit`` or on a bad size."""
    start = f.tell()
    h = f.read(8)
    if len(h) < 8 or start + 8 > limit:
        return None
    size, kind = int.from_bytes(h[:4], "big"), h[4:8]
    hdr = 8
    if size == 1:
        ext = f.read(8)
        if len(ext) < 8:
            return None
        size, hdr = int.from_bytes(ext, "big"), 16
    elif size == 0:
        size = limit - start                         # runs to the end of the enclosing atom or file
    if size < hdr or start + size > limit:
        return None
    return kind, start + hdr, start + size


def _m4a_cover(f) -> bytes | None:
    """The first ``covr`` image of an M4A: moov, udta, meta (four bytes of version first), ilst, covr, data (eight bytes of
    type and locale first). Atoms are walked by seeking; at most MAX_ATOMS headers."""
    f.seek(0, io.SEEK_END)
    end = f.tell()
    f.seek(0)
    path = (b"moov", b"udta", b"meta", b"ilst", b"covr")
    budget = [MAX_ATOMS]

    def walk(lo: int, hi: int, depth: int) -> bytes | None:
        pos = lo
        while pos < hi and budget[0] > 0:
            budget[0] -= 1
            f.seek(pos)
            a = _atom(f, hi)
            if a is None:
                return None
            kind, ps, pe = a
            if depth == len(path):                   # inside covr: its data atoms
                if kind == b"data" and 8 <= pe - ps <= MAX_COVER_BYTES + 8:
                    f.seek(ps + 8)
                    img = f.read(pe - ps - 8)
                    if len(img) == pe - ps - 8 and image_kind(img):
                        return img
            elif kind == path[depth]:
                got = walk(ps + 4 if kind == b"meta" else ps, pe, depth + 1)
                if got:
                    return got
            pos = pe
        return None

    return walk(0, end, 0)


def read_cover(path: str | Path, ext: str = "", errors: list | None = None) -> bytes | None:
    """The embedded picture of an MP3, FLAC or M4A as JPEG or PNG bytes (type by magic bytes, at most MAX_COVER_BYTES,
    every read bounded); None for no picture, any other format, or a damaged file. Never raises. A file that cannot be read
    appends "error" to ``errors`` (so the caller can tell it from a file without a picture)."""
    p = Path(path)
    ext = ext or p.suffix.lstrip(".").lower()
    if ext == "mp3":
        return _mp3_cover(p, errors)
    if ext not in ("flac", "m4a"):
        return None
    try:
        f = _open_regular(p)
        if f is None:
            return None
        with f:
            return _flac_cover(f) if ext == "flac" else _m4a_cover(f)
    except OSError:
        if errors is not None:
            errors.append("error")
    except (ValueError, OverflowError):
        pass
    return None
