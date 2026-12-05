"""The sound library: data/sounds/ with an index.json.

Files are stored as ``<uuid>.<ext>`` (the extension comes from the magic bytes, never from the upload's name); the
original name lives in the index. Uploads are streamed to a temp file under the size limits, then checked by magic
bytes. ZIP files are read member by member and flattened (a member's path is never used on disk), with limits against
size bombs. USB import reads files from mounted volumes under /media and /run/media only.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import BinaryIO, Callable, Iterable

from ..config import atomic_write_json
from .errors import SoundError
from .meta import clean_text, clean_track, probe_ms, read_meta

log = logging.getLogger(__name__)

MAX_FILE_BYTES = 50 * 1024 * 1024
MIN_FREE_BYTES = 500 * 1024 * 1024
MAX_ZIP_BYTES = 300 * 1024 * 1024        # the ZIP file itself
MAX_ZIP_ENTRIES = 200
MAX_ZIP_TOTAL = 500 * 1024 * 1024        # all members together, uncompressed
MAX_ZIP_RATIO = 100                      # uncompressed / compressed per member
MAX_LIBRARY_FILES = 1000
MAX_NAME = 120
AUDIO_EXT = (".mp3", ".ogg", ".wav", ".m4a", ".flac")
MEDIA_ROOTS = ("/media", "/run/media")
MAX_USB_PATH = 1024                  # a path on a stick as the panel sends it (UTF-8 bytes), one name at most 255
MAX_USB_NAME = 255
MAX_USB_LIST = 500
LOAD_BUDGET_S = 5.0                  # the boot reads tags for at most this long (the hello is due after 15 s)
SAVE_EVERY_S = 1.0                   # while reading tags at boot, the index is saved this often
TAG_KEYS = ("title", "artist", "album")
HASH_PAUSE_S = 0.02                  # the background hash rests this long between two chunks (the SD card serves the games first)
HASH_CHUNK = 256 * 1024


def file_sha256(path: Path, stop: Callable[[], bool] | None = None, pause_s: float = 0.0) -> str | None:
    """The SHA-256 of a file's content (hex), None when it cannot be read or ``stop`` says so."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while chunk := f.read(HASH_CHUNK):
                if stop is not None and stop():
                    return None
                h.update(chunk)
                if pause_s:
                    time.sleep(pause_s)
    except OSError:
        return None
    return h.hexdigest()


def sniff(head: bytes) -> str | None:
    """The audio type from the first bytes: mp3 | ogg | wav | m4a | flac, or None."""
    if head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0 and head[1] & 0x06 != 0):
        return "mp3"
    if head.startswith(b"OggS"):
        return "ogg"
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return "wav"
    if head.startswith(b"fLaC"):
        return "flac"
    if head[4:8] == b"ftyp" and head[8:12] in (b"M4A ", b"M4B ", b"mp42", b"isom", b"mp41", b"iso2", b"MSNV", b"dash"):
        return "m4a"
    return None


def clean_name(name: str) -> str:
    """A display name from an upload's file name: no path, no control characters, bounded."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = "".join(ch for ch in base if ch.isprintable()).strip().strip(".")
    return (base or "sound")[:MAX_NAME]


def default_probe(path: Path, ext: str) -> int | None:
    """Duration in ms, every read bounded (meta.probe_ms): wave, MP3 frame headers, FLAC STREAMINFO, mutagen on a capped
    copy, else ffprobe (file protocol only), else None."""
    return probe_ms(path, ext)


def boot_probe(path: Path, ext: str) -> int | None:
    """default_probe without ffprobe: the boot never waits for a subprocess."""
    return probe_ms(path, ext, ffprobe=False)


def _stamp(path: Path) -> list[int] | None:
    """[mtime_ns, size] of the file: the cache key of its tags (the library file name is a uuid, so the path is fixed)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_size]


def _tags(path: Path, ext: str = "", ffprobe: bool = True) -> dict:
    """Title, artist and album from the tags (empty strings when absent: the display falls back to the name, which a
    rename changes), track number (None when absent), the stamp the tags were read at and the marker that the file was
    read."""
    m = read_meta(path, ext or path.suffix.lstrip(".").lower(), ffprobe=ffprobe)
    return {"title": m.get("title", ""), "artist": m.get("artist", ""), "album": m.get("album", ""),
            "track": m.get("track"), "tagged": True, "sig": _stamp(path)}


_usb_cache: dict[tuple[str, int, int], dict] = {}
MAX_USB_CACHE = 2000


def _usb_tags(path: Path, st: os.stat_result) -> dict:
    """Tags of a file on a stick, remembered by path, mtime and size (a rescan of an unchanged stick reads nothing).
    Only the bounded in-process ID3 reader: no mutagen, no ffprobe (up to MAX_USB_LIST files of unknown origin)."""
    key = (str(path), st.st_mtime_ns, st.st_size)
    hit = _usb_cache.get(key)
    if hit is None:
        m = read_meta(path, path.suffix.lstrip(".").lower(), mutagen=False, ffprobe=False)
        hit = {"title": m.get("title", ""), "artist": m.get("artist", ""), "album": m.get("album", ""),
               "track": m.get("track"), "tagged": True}
        if len(_usb_cache) >= MAX_USB_CACHE:
            _usb_cache.clear()
        _usb_cache[key] = hit
    return dict(hit)


class Library:
    def __init__(self, root: str | Path, disk_free: Callable[[Path], int] | None = None,
                 probe: Callable[[Path, str], int | None] | None = None,
                 media_roots: Iterable[str] = MEDIA_ROOTS, is_mount: Callable[[str], bool] = os.path.ismount):
        self.root = Path(root)
        self._free = disk_free or (lambda p: shutil.disk_usage(p).free)
        self._probe = probe or default_probe
        self._boot_probe = probe or boot_probe
        self.media_roots, self._is_mount = tuple(media_roots), is_mount
        self._lock = threading.RLock()
        self._index: dict[str, dict] = {}
        self._ver, self._saved_ver = 0, 0
        self._save_mu = threading.Lock()                # one index write at a time, taken without the index lock by the hasher
        self._hasher: threading.Thread | None = None
        self._hash_stop = threading.Event()
        self._load()

    # ---- index -------------------------------------------------------------
    def _load(self) -> None:
        try:
            data = json.loads((self.root / "index.json").read_text("utf-8"))
            self._index = {k: v for k, v in data.get("sounds", {}).items()
                           if isinstance(v, dict) and re.fullmatch(r"[0-9a-f]{32}", k)}
        except (OSError, ValueError, AttributeError):
            self._index = {}
            return
        self._refresh()

    def _refresh(self) -> None:
        """Bring the tags of the index up to date at boot, before the sound process says hello (the server restarts a
        process that is silent for 15 s). An entry that already has tags but no stamp (written before the stamp, or by a
        restore) keeps them and only gets the stamp: no file is read. A file that is new to the index or changed is
        read again (bounded: meta.read_meta without ffprobe) while LOAD_BUDGET_S lasts; the rest stays unstamped and
        is read at the next boot. The index is saved every SAVE_EVERY_S while reading and once at the end."""
        deadline = time.monotonic() + LOAD_BUDGET_S
        last_save = time.monotonic()
        dirty = False
        for v in self._index.values():
            if not isinstance(v.get("file"), str):
                continue
            p = self.root / v["file"]
            sig = _stamp(p)
            if sig is None or (v.get("tagged") and v.get("sig") == sig):
                continue
            if not v.get("sig") and ("tagged" in v or any(k in v for k in TAG_KEYS)):
                v.update({k: clean_text(v.get(k)) if isinstance(v.get(k), str) else "" for k in TAG_KEYS})
                v.update({"track": clean_track(v.get("track")) if isinstance(v.get("track"), (int, str)) else None,
                          "tagged": True, "sig": sig})       # values from a restored bundle are sanitized once
                dirty = True
                continue
            if time.monotonic() > deadline:
                continue
            changed = bool(v.get("sig"))                    # the file itself changed (not only a new index format)
            if changed:
                v.pop("sha256", None)                       # the old hash no longer describes the file
            ext = str(v.get("ext") or "")
            v.update(_tags(p, ext, ffprobe=False))
            if changed or v.get("duration_ms") is None:
                v["duration_ms"] = self._boot_probe(p, ext)
            dirty = True
            if time.monotonic() - last_save >= SAVE_EVERY_S:
                with contextlib.suppress(OSError):
                    self._save()
                    dirty = False
                last_save = time.monotonic()
        if dirty:
            with contextlib.suppress(OSError):
                self._save()

    def _save(self) -> None:
        """Write the index (the caller holds the lock). Versioned, so a write that was slower never overwrites a newer one."""
        self._write(*self._snapshot())

    def _snapshot(self) -> tuple[int, dict]:
        """(version, a copy of the index to write); the caller holds the lock. Writing it needs no lock (``_write``)."""
        self._ver += 1
        return self._ver, {"v": 1, "sounds": {k: dict(v) for k, v in self._index.items()}}

    def _write(self, ver: int, data: dict) -> None:
        with self._save_mu:
            if ver > self._saved_ver:
                atomic_write_json(self.root / "index.json", data)
                self._saved_ver = ver

    # ---- content hash: the music sync (stadionuhr-api music sync) recognises a song by its content --------------------
    def unhashed(self) -> int:
        with self._lock:
            return sum(1 for v in self._index.values() if not v.get("sha256") and isinstance(v.get("file"), str))

    def hash_missing(self, stop: Callable[[], bool] | None = None, pause_s: float = 0.0) -> int:
        """Hash the entries that have no ``sha256`` yet (files from before the hash existed, or from a restore): one file
        at a time, outside the lock, the index saved every SAVE_EVERY_S and at the end. Returns how many were hashed."""
        with self._lock:
            todo = [(k, v["file"]) for k, v in self._index.items() if not v.get("sha256") and isinstance(v.get("file"), str)]
        done, last_save = 0, time.monotonic()
        for sid, name in todo:
            if stop is not None and stop():
                break
            digest = file_sha256(self.root / name, stop, pause_s)
            if digest is None:
                continue
            with self._lock:
                snap = None
                if sid in self._index and self._index[sid].get("file") == name:
                    self._index[sid]["sha256"] = digest
                    done += 1
                    if time.monotonic() - last_save >= SAVE_EVERY_S:
                        snap, last_save = self._snapshot(), time.monotonic()
            if snap is not None:                        # the fsync runs without the index lock: uploads and listings go on
                with contextlib.suppress(OSError):
                    self._write(*snap)
        if done:
            with self._lock:
                snap = self._snapshot()
            with contextlib.suppress(OSError):
                self._write(*snap)
        return done

    def start_hashing(self) -> None:
        """Hash the old entries in a background thread after the start (never part of the start itself)."""
        if self._hasher is not None and self._hasher.is_alive():
            return
        self._hash_stop.clear()
        self._hasher = threading.Thread(target=self._hash_loop, name="library-hash", daemon=True)
        self._hasher.start()

    def stop_hashing(self) -> None:
        self._hash_stop.set()
        if self._hasher is not None and self._hasher is not threading.current_thread():
            self._hasher.join(2)

    def _hash_loop(self) -> None:
        try:
            self.hash_missing(self._hash_stop.is_set, HASH_PAUSE_S)
        except Exception:           # a vanished folder (tests, a removed stick): the next start tries again
            log.exception("sound: hashing the library failed")

    def free_bytes(self) -> int:
        self.root.mkdir(parents=True, exist_ok=True)
        return self._free(self.root)

    def list(self) -> list[dict]:
        with self._lock:
            return sorted(({"id": k, **v} for k, v in self._index.items()), key=lambda s: (s["name"].lower(), s["id"]))

    def get(self, sound_id: str) -> dict | None:
        with self._lock:
            v = self._index.get(sound_id)
            return {"id": sound_id, **v} if v else None

    def path(self, sound_id: str) -> Path | None:
        s = self.get(sound_id)
        if not s:
            return None
        p = self.root / s["file"]
        return p if p.is_file() else None

    def find_by_name(self, name: str) -> dict | None:
        """The entry whose original file name matches (case-insensitive, first the full name, then the stem)."""
        want = name.strip().lower()
        stem = re.sub(r"\.(mp3|ogg|wav|m4a|flac)$", "", want)
        items = self.list()
        for s in items:
            if s["name"].lower() == want:
                return s
        for s in items:
            if re.sub(r"\.(mp3|ogg|wav|m4a|flac)$", "", s["name"].lower()) == stem:
                return s
        return None

    # ---- adding ------------------------------------------------------------
    def check_space(self) -> None:
        if self.free_bytes() < MIN_FREE_BYTES:
            raise SoundError("disk_full", "Zu wenig freier Speicher (mindestens 500 MB nötig).", 507)

    def add_stream(self, name: str, src: BinaryIO, max_bytes: int | None = None) -> dict:
        """Store one file from a stream. Raises SoundError (too_large, bad_type, disk_full, library_full)."""
        max_bytes = max_bytes or MAX_FILE_BYTES
        self.check_space()
        with self._lock:
            if len(self._index) >= MAX_LIBRARY_FILES:
                raise SoundError("library_full", "Die Bibliothek ist voll.", 409)
        self.root.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.root, prefix="upload-", suffix=".part")
        try:
            size, head, digest = 0, b"", hashlib.sha256()
            with os.fdopen(fd, "wb") as out:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        raise SoundError("too_large", "Datei größer als 50 MB.", 413)
                    if len(head) < 16:
                        head += chunk[:16 - len(head)]
                    out.write(chunk)
                    digest.update(chunk)
            ext = sniff(head)
            if ext is None or size < 16:
                raise SoundError("bad_type", "Kein unterstütztes Audioformat (mp3, ogg, wav, m4a, flac).", 415)
            sid = uuid.uuid4().hex
            dest = self.root / f"{sid}.{ext}"
            os.replace(tmp, dest)
            os.chmod(dest, 0o644)
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(tmp)
            raise
        entry = {"name": clean_name(name), "file": dest.name, "ext": ext, "size": size,
                 "duration_ms": self._probe(dest, ext), "added_at": int(time.time()), "sha256": digest.hexdigest(),
                 **_tags(dest, ext)}
        with self._lock:
            self._index[sid] = entry
            self._save()
        return {"id": sid, **entry}

    def add_files(self, items: Iterable[tuple[str, BinaryIO]]) -> dict:
        added, rejected = [], []
        for name, stream in items:
            try:
                added.append(self.add_stream(name, stream))
            except SoundError as e:
                rejected.append({"name": clean_name(name), "reason": e.code})
                if e.code in ("disk_full", "library_full"):
                    break
        return {"added": added, "rejected": rejected}

    def add_zip(self, name: str, src: BinaryIO) -> dict:
        """Every audio member of a ZIP, flattened. Members are never extracted by their path."""
        self.check_space()
        fd, tmp = tempfile.mkstemp(dir=self._ensure_root(), prefix="zip-", suffix=".part")
        try:
            size = 0
            with os.fdopen(fd, "wb") as out:
                while chunk := src.read(65536):
                    size += len(chunk)
                    if size > MAX_ZIP_BYTES:
                        raise SoundError("too_large", "ZIP-Datei zu groß.", 413)
                    out.write(chunk)
            try:
                zf = zipfile.ZipFile(tmp)
            except zipfile.BadZipFile as e:
                raise SoundError("bad_zip", "Keine gültige ZIP-Datei.", 415) from e
            with zf:
                infos = [i for i in zf.infolist() if not i.is_dir()]
                if len(infos) > MAX_ZIP_ENTRIES:
                    raise SoundError("zip_too_many", "Zu viele Dateien in der ZIP-Datei.", 413)
                if sum(i.file_size for i in infos) > MAX_ZIP_TOTAL:
                    raise SoundError("zip_too_large", "ZIP-Inhalt zu groß.", 413)
                added, rejected = [], []
                for info in infos:
                    member = info.filename
                    reason = None
                    parts = re.split(r"[\\/]", member)
                    if member.startswith(("/", "\\")) or ".." in parts or re.match(r"^[A-Za-z]:", member) or "\x00" in member:
                        reason = "unsafe_path"
                    elif (info.external_attr >> 16) & 0o170000 == 0o120000:
                        reason = "symlink"
                    elif info.flag_bits & 0x1:
                        reason = "encrypted"
                    elif info.file_size > MAX_FILE_BYTES:
                        reason = "too_large"
                    elif info.file_size > 0 and info.compress_size > 0 and info.file_size / info.compress_size > MAX_ZIP_RATIO \
                            and info.file_size > 1024 * 1024:
                        reason = "zip_bomb"
                    elif parts[-1].startswith("._") or "__MACOSX" in parts:
                        continue   # macOS resource forks: not audio, not worth a report line
                    if reason is None:
                        try:
                            with zf.open(info) as member_stream:
                                added.append(self.add_stream(parts[-1], member_stream))
                        except SoundError as e:
                            reason = e.code
                        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError):
                            reason = "bad_zip"
                    if reason is not None:
                        rejected.append({"name": clean_name(member), "reason": reason})
                        if reason in ("disk_full", "library_full"):
                            break
            return {"added": added, "rejected": rejected}
        finally:
            with contextlib.suppress(OSError):
                os.remove(tmp)

    def _ensure_root(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root

    # ---- rename, delete ----------------------------------------------------
    def rename(self, sound_id: str, name: str) -> dict:
        with self._lock:
            if sound_id not in self._index:
                raise SoundError("not_found", "Sound nicht gefunden.", 404)
            self._index[sound_id]["name"] = clean_name(name)
            self._save()
            return {"id": sound_id, **self._index[sound_id]}

    def delete(self, sound_id: str, usages: list[dict]) -> None:
        """Refuses (409 in_use, with the usages) while a tile still refers to the sound."""
        with self._lock:
            if sound_id not in self._index:
                raise SoundError("not_found", "Sound nicht gefunden.", 404)
            if usages:
                raise SoundError("in_use", "Der Sound wird noch von Kacheln verwendet.", 409, usages=usages)
            entry = self._index.pop(sound_id)
            self._save()
        with contextlib.suppress(OSError):
            os.remove(self.root / entry["file"])

    # ---- USB sticks --------------------------------------------------------
    def volumes(self) -> list[dict]:
        """Mounted volumes: /media/<label> and /media/<user>/<label>, likewise under /run/media."""
        found: list[dict] = []
        for root in self.media_roots:
            try:
                level1 = sorted((e for e in os.scandir(root) if e.is_dir(follow_symlinks=False)), key=lambda e: e.name)
            except OSError:
                continue
            for e1 in level1:
                if self._is_mount(e1.path):
                    found.append(self._volume(e1.path, e1.name))
                    continue
                with contextlib.suppress(OSError):
                    for e2 in sorted((e for e in os.scandir(e1.path) if e.is_dir(follow_symlinks=False)), key=lambda e: e.name):
                        if self._is_mount(e2.path):
                            found.append(self._volume(e2.path, e2.name))
        return found

    @staticmethod
    def _volume(path: str, label: str) -> dict:
        free = None
        with contextlib.suppress(OSError):
            free = shutil.disk_usage(path).free
        return {"path": path, "label": label, "free_bytes": free}

    def _volume_root(self, path: str) -> Path:
        if path not in {v["path"] for v in self.volumes()}:
            raise SoundError("unknown_volume", "Datenträger nicht gefunden.", 404)
        return Path(path).resolve()

    def usb_root(self, volume: str) -> Path:
        """The mounted stick's root (SoundError 404 when it is gone): the player reads from it directly. Scans the
        media folders: call it off the sound worker."""
        return self._volume_root(volume)

    def usb_present(self, root: Path) -> bool:
        """The stick at ``root`` (from usb_root) is still mounted: one stat, no scan (the sound worker checks this)."""
        try:
            return bool(self._is_mount(str(root)))
        except (OSError, ValueError):
            return False

    @staticmethod
    def usb_check_path(rel: object) -> str:
        """A relative path on a stick as sent by the panel, or SoundError 400: no NUL, valid UTF-8, bounded length."""
        if not isinstance(rel, str) or not rel or "\x00" in rel:
            raise SoundError("unsafe_path", "Ungültiger Pfad.", 400)
        try:
            raw = rel.encode("utf-8")
        except UnicodeEncodeError as e:
            raise SoundError("unsafe_path", "Ungültiger Pfad.", 400) from e
        if len(raw) > MAX_USB_PATH or any(len(part.encode()) > MAX_USB_NAME for part in rel.split("/")):
            raise SoundError("unsafe_path", "Ungültiger Pfad.", 400)
        return rel

    @staticmethod
    def usb_contained(root: Path, rel: str) -> bool:
        """``rel`` stays inside the stick at ``root`` once symlinks are resolved (no ``..``, absolute path or symlinked
        file or folder pointing outside). A missing file can be contained."""
        try:
            return root in (root / rel).resolve().parents
        except (OSError, ValueError):
            return False

    @staticmethod
    def usb_resolve(root: Path, rel: str) -> Path | None:
        """The regular file ``rel`` names inside the stick at ``root`` (symlinks resolved), or None when it leaves the
        stick (``..``, an absolute path, a symlinked file or folder pointing outside), is gone or is not a regular
        file (FIFO, device, socket, folder)."""
        try:
            p = (root / rel).resolve()
            if root not in p.parents:
                return None
            return p if stat.S_ISREG(os.stat(p).st_mode) else None
        except (OSError, ValueError):
            return None

    def usb_files(self, volume: str) -> list[dict]:
        """Audio files on the volume (up to 3 levels deep, at most MAX_USB_LIST), by extension: the type is checked on import."""
        root = self._volume_root(volume)
        out: list[dict] = []
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            rel_dir = Path(dirpath).relative_to(root)
            if len(rel_dir.parts) >= 3:
                dirnames[:] = []
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for fn in sorted(filenames):
                if fn.lower().endswith(AUDIO_EXT) and not fn.startswith("."):
                    p = Path(dirpath) / fn
                    try:
                        st = os.lstat(p)            # no symlink, no FIFO, device or socket: those are never opened
                    except OSError:
                        continue
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    with contextlib.suppress(OSError):
                        out.append({"path": str(rel_dir / fn) if rel_dir.parts else fn, "size": st.st_size,
                                    **_usb_tags(p, st)})
                    if len(out) >= MAX_USB_LIST:
                        return out
        return out

    def usb_import(self, volume: str, paths: list[str]) -> dict:
        root = self._volume_root(volume)
        added, rejected = [], []
        for rel in paths[:MAX_USB_LIST]:
            try:
                p = (root / rel).resolve()
                if root not in p.parents or not p.is_file():
                    raise SoundError("unsafe_path", "Ungültiger Pfad.", 400)
                with open(p, "rb") as f:
                    added.append(self.add_stream(p.name, f))
            except SoundError as e:
                rejected.append({"name": clean_name(rel), "reason": e.code})
                if e.code in ("disk_full", "library_full"):
                    break
            except OSError:
                rejected.append({"name": clean_name(rel), "reason": "unreadable"})
        return {"added": added, "rejected": rejected}
