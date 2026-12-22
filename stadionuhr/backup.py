"""Backup and restore of the configuration (docs/API.md, "Backup und Restore"). Admin only.

    GET  /api/backup[?media=1][&secrets=1&confirm=<SECRETS_CONFIRM>]    a ZIP, streamed
    POST /api/restore[?secrets=1&confirm=<SECRETS_CONFIRM>]             body: that ZIP (application/zip)

The ZIP holds ``manifest.json`` (format, version, created, flags, size and sha256 of every member) and only members
from a fixed list (``MEMBER_RE``): ``config.json`` (secret sections left out unless asked for), ``soundboard.json``
(tiles, playlists, event bindings, as the sound process returns it), ``sound-settings.json`` (output device, duck
level, stoppage delay, volume), ``music-sync.json`` (the ids the music sync made, so it still knows its own after a restore), ``lights-settings.json`` and ``lights-owned.json``, ``teams.json``, ``crests/*``,
``logo.png``/``logo.svg``, ``cup-archive/<game>.json`` (the games of the Celtics Cup played on this clock, stadionuhr/cuparchive.py,
#394 AC22) and, with ``media=1``, ``sounds/index.json`` plus the audio files. A restore adds a game of the cup archive that is missing and
never replaces or removes one: a restore of an older backup keeps every game played since.

Secret sections of config.json are exactly the top-level sections listed in ``SECRET_TOP`` (the admin PIN hash, the
API token hashes, paired devices with their token hashes, the password of the hall light's Shelly relay, the hash of its
webhook secret, the private Eisplan feed address, the hockeydata API key ``hd_key`` (an older bundle's ``hockeydata_key``
is restored as ``hd_key``), the hockey-online relay link with its pi token (``ho_relay``, stadionuhr/horelay; in
multi-field mode also the links of fields B and C, ``ho_relay_b`` and ``ho_relay_c``, stadionuhr/horelay/fields.py), the
hockey-online device enrollment with its device token (``ho_device``, stadionuhr/horelay/device.py), the record of the
offers that belongs to that link (``ho_offer``, stadionuhr/horelay/offer.py: the link id an offer made and the games not to
offer again; it moves with ``ho_relay``), the paired signage screens with their tokens (``signage``,
stadionuhr/signage_link.py), and names
reserved for override codes; nothing else is
secret, whatever its name or its values say (a preset named "Salt Lake Cup" is configuration). A section that holds a secret field must be listed
here by name. They are exported only with ``secrets=1`` plus the confirmation, and
imported only the same way, and only from the PIN-unlocked admin area (``require_admin_session``): an API token asking
for secrets gets 403, and a token restore never imports them, whatever the manifest says; it keeps the current ones.
``SESSION_TOP`` (``public_url``, the host of the pairing link) is exported and restored, but only a restore from the
PIN-unlocked admin area applies it; a token restore keeps the current value (reported in ``kept``).

Restore: refused while the game clock runs. The body is read with a hard cap (413), every member is checked (name on
the list, no symlink, no duplicate, size caps, readable ZIP member, manifest checksum, JSON shape, image and audio
magic bytes, config.json sections against the same models as the routes) before anything is touched (422). A
config.json from before 2026-11-23 may still carry ``tx_on_start``: it is accepted and ignored (TX is always on, there
is no switch and no confirmation). Then the game clock is held stopped (``restore_hold``, checked by every clock start under
board.lock), an automatic backup of the current state is written (with secrets, kept in
``<data>/backups/config-<UTC>.zip``, the newest ``MAX_AUTO_BACKUPS``) and the sections are applied through their
owners (sound process, light settings, team library, config). If a step fails, the automatic backup is applied
again, store by store, with the rights of the failed restore (secrets only if it imported secrets, the pairing host
only if it came from the admin area); what it did not have is removed (a team library file that did not exist, crests
and audio the failed restore added). ``rolled_back`` is true only if every store came back; ``not_rolled_back`` names the others.
Audio files are added when missing (new ids; the board is rewired to them), never deleted by a successful restore.
The manifest carries the highest game number the clock has given (``game_top``, #433; journal.py "The game number"): the
numbers tell hockey-online the games of one link apart, so after a restore the next new game is far above that number and the
clock's own, at a random distance. The game on the board keeps its number, unless its link changes (``Journal.take_over``). A
failed restore puts the number back with the config. A backup without ``game_top`` restores as before.
``lights-owned.json`` is exported for reference but not restored: it is runtime state (which Touch buttons the Pi
switched on), restoring it could switch off buttons the Pi never switched on.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import logging
import re
import stat
import tempfile
import threading
import time
import zipfile
import zlib
from pathlib import Path
from typing import Any, Iterator

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from . import crests as crests_mod
from .config import atomic_write_json, last_minute_interval_s, migrate_hd_key
from .durable import atomic_write_bytes
from .journal import is_number

log = logging.getLogger(__name__)

FORMAT = "stadionuhr-backup"
VERSION = 1
SECRETS_CONFIRM = "export-secrets"
MAX_BUNDLE_BYTES = 1024 * 1024 * 1024     # the request body (a backup with audio)
MAX_JSON_BYTES = 4 * 1024 * 1024          # one JSON member
MAX_IMAGE_BYTES = 2 * 1024 * 1024         # logo (2 MB) and crests (1 MB, server.py)
MAX_AUDIO_BYTES = 50 * 1024 * 1024        # sound/library.py
MAX_ENTRIES = 1700                        # 1000 sounds (library cap) plus 50 crests plus the JSON files plus 500 games of the cup
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024  # all members together, uncompressed
MAX_RATIO = 200                           # uncompressed / compressed per member (JSON compresses well)
MAX_AUTO_BACKUPS = 10
AUDIO_EXT = ("mp3", "ogg", "wav", "m4a", "flac")
# the only secret sections of config.json (an allowlist: never guessed from field names or values)
SECRET_TOP = frozenset({"pin", "api_tokens", "devices", "override", "eismeister_link", "override_code", "override_pin", "hd_key",
                        "hockeydata_key", "shelly_pass", "shelly_hook", "eisplan", "ho_relay", "ho_relay_b", "ho_relay_c",
                        "ho_device", "ho_offer", "signage"})
SHELLY_SECRET = "shelly_pass"     # the hall light relay's password (lights/shelly.py SECRET_KEY)
# not secret, but security relevant (the host of the pairing link): applied only by a restore from the admin area
SESSION_TOP = frozenset({"public_url"})
# state of this device, not configuration: never exported; a bundle that still has it (older backups) is checked and
# ignored, and a restore keeps the device's current value (the test mode, issue #223, stadionuhr/testmode.py)
DEVICE_TOP = frozenset({"test_mode"})
JSON_MEMBERS = ("config.json", "soundboard.json", "sound-settings.json", "music-sync.json", "lights-settings.json", "lights-owned.json",
                "teams.json", "sounds/index.json")
# always used with fullmatch: ``$`` alone would accept a trailing newline ("crests/<id>.png\n" skips the image check)
LINK_SECTIONS = ("ho_relay", "ho_relay_b", "ho_relay_c")     # the links to hockey-online's scoresheets
MEMBER_RE = re.compile(r"(manifest\.json|config\.json|soundboard\.json|sound-settings\.json|music-sync\.json|lights-settings\.json|"
                       r"lights-owned\.json|teams\.json|logo\.(png|svg)|crests/[0-9a-f]{16}\.(png|svg)|sounds/index\.json|"
                       r"sounds/[0-9a-f]{32}\.(mp3|ogg|wav|m4a|flac)|cup-archive/[a-z0-9][a-z0-9-]{0,40}-[0-9]{1,10}\.json)")
# what a damaged or unsupported ZIP member raises while it is read (bad CRC, encrypted, unknown compression, a local
# header name that differs from the directory, truncated data)
ZIP_ERRORS = (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, NotImplementedError, EOFError, OSError,
              ValueError, zlib.error)
STORES = ("media", "soundboard", "music_sync", "sound_settings", "lights", "teams", "crests", "logo", "cup_archive", "config")


class BundleError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.message, self.status = message, status


def is_secret_section(key: str) -> bool:
    return key in SECRET_TOP


def public_config(data: dict) -> dict:
    return {k: v for k, v in data.items() if not is_secret_section(k)}


def _dumps(obj: Any) -> bytes:
    return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True).encode("utf-8")


def _image_ok(name: str, data: bytes) -> bool:
    if name.endswith(".png"):
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    head = data[:2048].lstrip().lower()
    return (b"<svg" in head and head.startswith((b"<svg", b"<?xml", b"<!--", b"<!doctype svg"))
            and crests_mod.svg_is_safe(data))


class _Sink:
    """A write-only, unseekable stream for zipfile; ``take`` hands out what was written since the last call."""

    def __init__(self):
        self.buf = bytearray()

    def write(self, b) -> int:
        self.buf += b
        return len(b)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        out = bytes(self.buf)
        self.buf.clear()
        return out


class Backup:
    def __init__(self, *, engine, config, data_dir, sound, lights, teams, apply_rotation=None, journal=None):
        self.journal = journal                 # the game numbers (journal.py, #433)
        self.engine, self.config, self.sound, self.lights, self.teams = engine, config, sound, lights, teams
        self.apply_rotation = apply_rotation   # server.py: turns the panel picture to the saved display_rotation
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self.cup_archive = None                # stadionuhr/cuparchive.py: told about the games a restore adds or takes back

    # ---- sound process -------------------------------------------------------------------------------------------
    def ask(self, op: str, args: dict | None = None, blob: bytes = b"", fds: list | tuple = (),
            timeout: float | None = None) -> Any:
        from .sound.errors import SoundError
        try:
            return self.sound.request(op, args, blob, fds, timeout).json()
        except SoundError as e:
            raise BundleError(f"sound: {e.message}", e.status if e.status >= 500 else 409) from e

    # ---- export --------------------------------------------------------------------------------------------------
    def sections(self, secrets: bool) -> dict[str, bytes]:
        """The JSON and image members of the current state (no audio)."""
        out: dict[str, bytes] = {}
        cfg = {k: v for k, v in self.config.snapshot().items() if k not in DEVICE_TOP}
        out["config.json"] = _dumps(cfg if secrets else public_config(cfg))
        if self.sound is not None:
            out["soundboard.json"] = _dumps(self.ask("board"))
            st = self.ask("settings")
            out["sound-settings.json"] = _dumps({k: st.get(k) for k in ("output_device", "duck_level",
                                                                        "stoppage_delay_s", "volume")})
            rec = self.ask("sync_record")
            out["music-sync.json"] = _dumps({k: rec.get(k, []) for k in ("v", "tiles", "playlists", "sounds")})
        if self.lights is not None:
            out["lights-settings.json"] = _dumps(self.lights.settings.get())
            out["lights-owned.json"] = _dumps({"owned": self.lights.settings.owned()})
        if self.data_dir is not None:
            teams = self.data_dir / "teams.json"
            if teams.is_file():
                out["teams.json"] = teams.read_bytes()
            for ext in ("png", "svg"):
                p = self.data_dir / f"logo.{ext}"
                if p.is_file():
                    out[f"logo.{ext}"] = p.read_bytes()
                    break
            crest_dir = self.data_dir / "crests"
            if crest_dir.is_dir():
                for p in sorted(crest_dir.iterdir()):
                    if MEMBER_RE.fullmatch(f"crests/{p.name}") and p.is_file() and not p.is_symlink():
                        out[f"crests/{p.name}"] = p.read_bytes()
            games = self.data_dir / "cup-archive"
            if games.is_dir():
                for p in sorted(games.iterdir()):
                    if MEMBER_RE.fullmatch(f"cup-archive/{p.name}") and p.is_file() and not p.is_symlink():
                        out[f"cup-archive/{p.name}"] = p.read_bytes()
        return out

    def media(self) -> list[tuple[str, dict, Path]]:
        """(member name, index entry, file) of every library sound."""
        if self.sound is None:
            return []
        root = Path(self.sound.library_root).resolve()
        out = []
        for s in self.ask("library").get("sounds", []):
            info = self.ask("library_file", {"id": s["id"]})
            p = Path(info["path"]).resolve()
            if p.parent != root or not p.is_file() or s.get("ext") not in AUDIO_EXT:
                continue
            entry = {k: s.get(k) for k in ("name", "ext", "size", "duration_ms", "title", "artist", "album",
                                               "track")}
            out.append((f"sounds/{s['id']}.{s['ext']}", entry, p))
        return out

    def manifest(self, files: dict[str, dict], media: bool, secrets: bool) -> bytes:
        from . import __version__
        extra = {}
        if self.journal is not None:
            with self.engine.board.lock:
                extra["game_top"] = self.journal.top()
        return _dumps({"format": FORMAT, "version": VERSION, "created": int(time.time()), "app_version": __version__,
                       "media": media, "secrets": secrets, **extra, "files": files})

    def build_bytes(self, secrets: bool) -> bytes:
        """The whole bundle without audio, in memory (the automatic backup)."""
        secs = self.sections(secrets)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            files = {}
            for name, data in secs.items():
                z.writestr(name, data)
                files[name] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            z.writestr("manifest.json", self.manifest(files, False, secrets))
        return buf.getvalue()

    def stream(self, secs: dict[str, bytes], tracks: list, media: bool, secrets: bool) -> Iterator[bytes]:
        """The bundle as a ZIP stream (``secs`` from sections, ``tracks`` from media); audio is copied in chunks,
        never held whole."""
        sink = _Sink()
        files: dict[str, dict] = {}
        with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in secs.items():
                z.writestr(name, data)
                files[name] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                yield sink.take()
            if media:
                index = {"v": 1, "sounds": {n.split("/")[1].split(".")[0]: e for n, e, _ in tracks}}
                data = _dumps(index)
                z.writestr("sounds/index.json", data)
                files["sounds/index.json"] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                yield sink.take()
                for name, _, path in tracks:
                    h, size = hashlib.sha256(), 0
                    with open(path, "rb") as src, z.open(zipfile.ZipInfo(name, time.gmtime()[:6]), "w") as dst:
                        while chunk := src.read(256 * 1024):
                            h.update(chunk)
                            size += len(chunk)
                            dst.write(chunk)
                            yield sink.take()
                    files[name] = {"size": size, "sha256": h.hexdigest()}
            z.writestr("manifest.json", self.manifest(files, media, secrets))
        yield sink.take()

    # ---- validation ----------------------------------------------------------------------------------------------
    def open_bundle(self, fileobj) -> "Bundle":
        try:
            z = zipfile.ZipFile(fileobj)
        except (zipfile.BadZipFile, OSError, ValueError) as e:
            raise BundleError("not a ZIP file") from e
        try:
            return Bundle(z)
        except BundleError:
            z.close()
            raise
        except ZIP_ERRORS as e:          # every member is read during the checks: a damaged one fails here, never later
            z.close()
            raise BundleError(f"damaged or unsupported ZIP member ({type(e).__name__})") from e


class Bundle:
    """A checked backup ZIP. Every check runs in __init__, nothing is extracted by its name."""

    def __init__(self, z: zipfile.ZipFile):
        self.z = z
        infos = z.infolist()
        if len(infos) > MAX_ENTRIES:
            raise BundleError("too many members")
        names, total = set(), 0
        for i in infos:
            n = i.filename
            if n in names:
                raise BundleError(f"duplicate member {n!r}")
            names.add(n)
            if not MEMBER_RE.fullmatch(n):
                raise BundleError(f"unexpected member {n[:80]!r}")
            mode = i.external_attr >> 16
            if stat.S_ISLNK(mode) or i.is_dir():
                raise BundleError(f"member {n!r} is not a regular file")
            cap = (MAX_AUDIO_BYTES if n.startswith("sounds/") and n != "sounds/index.json"
                   else MAX_IMAGE_BYTES if n.endswith((".png", ".svg")) else MAX_JSON_BYTES)
            if i.file_size > cap:
                raise BundleError(f"member {n!r} too large", 413)
            if i.compress_size and i.file_size / i.compress_size > MAX_RATIO and i.file_size > 1024 * 1024:
                raise BundleError(f"member {n!r} compresses suspiciously well")
            total += i.file_size
        if total > MAX_TOTAL_BYTES:
            raise BundleError("bundle too large", 413)
        if "manifest.json" not in names:
            raise BundleError("manifest.json missing")
        man = self._json("manifest.json")
        if not isinstance(man, dict) or man.get("format") != FORMAT:
            raise BundleError("not a StadionUhr backup")
        if man.get("version") != VERSION:
            raise BundleError(f"unsupported backup version {man.get('version')!r}")
        files = man.get("files")
        if not isinstance(files, dict) or set(files) != names - {"manifest.json"}:
            raise BundleError("manifest does not list the members")
        self.manifest, self.names = man, names - {"manifest.json"}
        for n in sorted(self.names):
            want = files[n]
            data_hash, size = self._digest(n)
            if not isinstance(want, dict) or want.get("size") != size or want.get("sha256") != data_hash:
                raise BundleError(f"checksum of {n!r} does not match")
        self.json: dict[str, Any] = {n: self._json(n) for n in sorted(self.names) if n in JSON_MEMBERS or n.startswith("cup-archive/")}
        self._shapes()
        for n in self.names:
            if n.endswith((".png", ".svg")) and not _image_ok(n, self.read(n)):
                raise BundleError(f"{n!r} is not a safe PNG or SVG")
        self.audio = sorted(n for n in self.names if n.startswith("sounds/") and n != "sounds/index.json")
        if self.audio and "sounds/index.json" not in self.names:
            raise BundleError("audio without sounds/index.json")
        index = self.json.get("sounds/index.json", {}).get("sounds", {})
        for n in self.audio:
            sid, ext = n[7:].split(".")
            if sid not in index or index[sid].get("ext") != ext:
                raise BundleError(f"{n!r} is not in sounds/index.json")
            from .sound.library import sniff
            with self.z.open(n) as f:
                if sniff(f.read(16)) != ext:
                    raise BundleError(f"{n!r} is not {ext} audio")

    def _digest(self, n: str) -> tuple[str, int]:
        h, size = hashlib.sha256(), 0
        with self.z.open(n) as f:
            while chunk := f.read(256 * 1024):
                size += len(chunk)
                if size > MAX_AUDIO_BYTES:
                    raise BundleError(f"member {n!r} too large", 413)
                h.update(chunk)
        return h.hexdigest(), size

    def read(self, n: str) -> bytes:
        with self.z.open(n) as f:
            return f.read(MAX_AUDIO_BYTES + 1)

    def _json(self, n: str) -> Any:
        raw = self.read(n)
        if len(raw) > MAX_JSON_BYTES:
            raise BundleError(f"{n!r} too large", 413)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError) as e:
            raise BundleError(f"{n!r} is not valid JSON") from e

    def _shapes(self) -> None:
        j = self.json

        def need(cond: bool, what: str):
            if not cond:
                raise BundleError(f"{what} has the wrong shape")
        if "config.json" in j:
            need(isinstance(j["config.json"], dict), "config.json")
        if "soundboard.json" in j:
            b = j["soundboard.json"]
            need(isinstance(b, dict) and isinstance(b.get("tiles"), list) and isinstance(b.get("playlists", []), list)
                 and isinstance(b.get("events", {}), dict), "soundboard.json")
        if "music-sync.json" in j:
            from .sound.board import normalize_sync_record
            from .sound.errors import SoundError
            try:
                normalize_sync_record(j["music-sync.json"])
            except SoundError as e:
                raise BundleError("music-sync.json has the wrong shape") from e
        if "sound-settings.json" in j:
            s = j["sound-settings.json"]
            need(isinstance(s, dict), "sound-settings.json")
            from pydantic import ValidationError

            from .api_sound import SettingsBody, VolumeBody     # the same limits as the HTTP routes
            try:
                SettingsBody.model_validate({k: s.get(k) for k in ("output_device", "duck_level", "stoppage_delay_s")})
                VolumeBody.model_validate(s.get("volume") or {})
            except ValidationError as e:
                raise BundleError("sound-settings.json has invalid values") from e
        if "lights-settings.json" in j:
            need(isinstance(j["lights-settings.json"], dict), "lights-settings.json")
        if "lights-owned.json" in j:
            need(isinstance(j["lights-owned.json"], dict), "lights-owned.json")
        if "teams.json" in j:
            need(isinstance(j["teams.json"], dict) and isinstance(j["teams.json"].get("teams"), list), "teams.json")
        from .cuparchive import STATUSES
        for n, g in j.items():
            if n.startswith("cup-archive/"):
                need(isinstance(g, dict) and g.get("key") == n[12:-5] and g.get("status") in STATUSES
                     and isinstance(g.get("entries"), list), n)
        if "sounds/index.json" in j:
            ix = j["sounds/index.json"]
            need(isinstance(ix, dict) and isinstance(ix.get("sounds"), dict), "sounds/index.json")
            for sid, e in ix["sounds"].items():
                need(bool(re.fullmatch(r"[0-9a-f]{32}", sid)) and isinstance(e, dict)
                     and e.get("ext") in AUDIO_EXT and isinstance(e.get("name", ""), str), "sounds/index.json")


def _config_model():
    """The model of config.json in a bundle: every section with the limits of the route that writes it (server.py
    ConfigSet, CustomPreset, TeamBody; tokens.py, config.py for the secret records). Unknown sections are refused."""
    from typing import Annotated, Literal

    from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt

    from . import hdkey, modememory
    from . import signage as signage_mod
    from .display_rotation import check_rotation
    from . import teams as teams_mod
    from .server import CustomPreset

    hexstr = r"^[0-9a-f]+$"

    class Strict(BaseModel):
        model_config = ConfigDict(extra="forbid")

    class StoredPreset(CustomPreset):
        key: str = Field(pattern=r"^CUSTOM_[A-Z0-9_]{1,40}$")
        running_time: StrictBool = False        # a string "false" would be stored and read back as true
        shift_horn: StrictBool = False
        count_down: StrictBool = False

    class TeamCfg(Strict):
        name: str = Field("", max_length=teams_mod.NAME_MAX)
        short: str = Field("", max_length=teams_mod.SHORT_MAX)
        ho_team_id: str | None = Field(None, max_length=64)
        color_custom: StrictBool = False
        color_auto: StrictBool = False
        jersey: Literal["home", "away", "custom"] | None = None
        logo_v: StrictInt = Field(0, ge=0)

    class TeamsCfg(Strict):
        home: TeamCfg | None = None
        guest: TeamCfg | None = None

    class PinRec(Strict):
        salt: str = Field(pattern=hexstr, min_length=16, max_length=128)
        hash: str = Field(pattern=r"^[0-9a-f]{64}$")
        iterations: StrictInt = Field(50_000, ge=1_000, le=10_000_000)

    class TokenRec(Strict):
        id: str = Field(min_length=1, max_length=16)
        name: str = Field(min_length=1, max_length=40)
        salt: str = Field(pattern=hexstr, min_length=16, max_length=128)
        hash: str = Field(pattern=r"^[0-9a-f]{64}$")
        created_at: StrictInt
        last_used_at: StrictInt | None = None

    class DeviceRec(Strict):
        id: str = Field(min_length=1, max_length=16)
        name: str = Field(max_length=200)
        token_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
        paired_at: StrictInt
        last_seen: StrictInt
        via: Literal["override", "eismeister"] = None    # type: ignore[assignment]  # paired with the emergency sheet or the Eismeister link (config.py)
        link_id: str = Field(None, pattern=r"^[0-9a-f]{1,16}$")      # type: ignore[assignment]  # the Eismeister link it was paired through (#66)
        role: Literal["trainer"] = None    # type: ignore[assignment]  # a trainer phone (issue #29, trainer.py)
        app_hash: str = Field(pattern=r"^[0-9a-f]{64}$", default=None)   # type: ignore[assignment]  # its home-screen app link (issue #75)
        playlists: Annotated[list[Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]],
                             Field(max_length=20)] = None              # type: ignore[assignment]  # its own playlists

    class OverrideRec(Strict):              # the emergency sheet: only HMAC(salt, code), never the code (config.py)
        id: str = Field(pattern=r"^[0-9a-f]{1,16}$")
        salt: str = Field(pattern=hexstr, min_length=16, max_length=128)
        hash: str = Field(pattern=r"^[0-9a-f]{64}$")
        created_at: StrictInt

    class EisplanRec(Strict):               # the private feed address (stadionuhr/eisplan/service.py)
        url: str = Field(max_length=500, pattern=r"^https://\S+$")

    class SignageScreenRec(Strict):         # a paired signage screen with its token (stadionuhr/signage_link.py)
        id: str = Field(pattern=r"^[0-9a-f]{8}$")
        name: str = Field(min_length=1, max_length=40)
        host: str = Field(max_length=253, pattern=r"^[a-z0-9.-]+$")
        token_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
        token: str = Field(pattern=r"^[A-Za-z0-9_-]{20,128}$")
        paired_at: StrictInt

    class SignageRec(Strict):
        screens: Annotated[list[SignageScreenRec], Field(max_length=8)] = None      # type: ignore[assignment]
        release: Annotated[list[Annotated[str, Field(pattern=signage_mod.RELEASE_PATTERN)]], Field(max_length=16)] = None  # type: ignore[assignment]

    class HoRelayRec(Strict):               # the hockey-online relay link (stadionuhr/horelay/service.py)
        link_id: str = Field(pattern=r"^[A-Za-z0-9_-]{22}$")
        token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
        base: str = Field(max_length=200, pattern=r"^https?://\S+$")
        paired_at: str = Field(max_length=40)
        gen: str = Field(pattern=r"^[0-9a-f]{1,32}$")
        ending: StrictBool = None                                                  # type: ignore[assignment]

    class HoFieldsRec(Strict):              # the field count of multi-field mode (stadionuhr/horelay/fields.py)
        count: StrictInt = Field(ge=1, le=3)

    class HoDeviceRec(Strict):              # the hockey-online device enrollment (stadionuhr/horelay/device.py)
        device_id: str = Field(pattern=r"^[A-Za-z0-9_-]{22}$")
        token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
        venue: Annotated[list[Annotated[str, Field(min_length=1, max_length=100)]], Field(min_length=1, max_length=4)]
        label: str = Field(min_length=1, max_length=60)
        base: str = Field(max_length=200, pattern=r"^https?://\S+$")
        enrolled_at: str = Field(max_length=40)

    from .horelay.offer import LINK_VIAS

    class HoOfferClosed(Strict):            # a game not to offer again by itself (stadionuhr/horelay/offer.py)
        why: str = Field(max_length=16, pattern=r"^[a-z_]+$")
        at: StrictFloat | StrictInt = Field(ge=0, le=1e12, allow_inf_nan=False)

    class HoOfferWords(Strict):
        home: str = Field("", max_length=120)
        guest: str = Field("", max_length=120)
        time: str = Field("", max_length=16)
        league: str = Field("", max_length=120)

    class HoOfferLink(Strict):              # the link an offer made (ends with a new game)
        link_id: str = Field(pattern=r"^[A-Za-z0-9_-]{22}$")
        uuid: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
        words: HoOfferWords
        teams: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=2)]
        via: Literal[LINK_VIAS] = "auto"                                           # type: ignore[valid-type]
        at: StrictFloat | StrictInt = Field(ge=0, le=1e12, allow_inf_nan=False)

    class HoOfferRec(Strict):
        closed: Annotated[dict[Annotated[str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")],
                               HoOfferClosed], Field(max_length=32)] = Field(default_factory=dict)
        link: HoOfferLink = None                                                   # type: ignore[assignment]
        read: str = Field(None, pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")  # type: ignore[assignment]

    class HoLeague(Strict):
        id: StrictInt = Field(ge=1, le=999_999_999)
        label: str = Field("", max_length=80)

    class HoVenueRec(Strict):               # Spielort and the watched leagues (stadionuhr/ho/venue.py)
        venue: str = Field("", max_length=120)
        leagues: Annotated[list[HoLeague], Field(max_length=6)] = Field(default_factory=list)

    class ModeMemoryRec(Strict):             # what one mode remembers (stadionuhr/modememory.py)
        playlist: str = Field(None, pattern=modememory.PLAYLIST_PATTERN)                 # type: ignore[assignment]
        volume: StrictFloat | StrictInt = Field(None, ge=0, le=1, allow_inf_nan=False)   # type: ignore[assignment]  # numbers only, no "0.5"
        scene: str = Field(None, pattern=modememory.SCENE_PATTERN)                       # type: ignore[assignment]

    from .testmode import BAUDS, LINES, PARITIES

    class TestModeRec(Strict):              # older bundles only: checked, then ignored (DEVICE_TOP)
        active: StrictBool
        line: Literal[LINES] = None                                                # type: ignore[valid-type,assignment]
        baud: Literal[BAUDS] = None                                                # type: ignore[valid-type,assignment]
        parity: Literal[PARITIES] = None                                           # type: ignore[valid-type,assignment]
        since: str | None = Field(None, max_length=40)

    class RestoreConfig(Strict):
        language: Literal["de", "en"] = None                                       # type: ignore[assignment]
        default_preset: Annotated[str, Field(min_length=1, max_length=64)] = None  # type: ignore[assignment]
        public_url: Annotated[str, Field(max_length=200, pattern=r"^https?://\S+$")] = None  # type: ignore[assignment]
        tx_on_start: StrictBool = None                     # type: ignore[assignment]  # older bundles: accepted, ignored
        screensaver_minutes: Annotated[StrictInt, Field(ge=0, le=120)] = None      # type: ignore[assignment]
        display_off_minutes: Annotated[StrictInt, Field(ge=0, le=240)] = None      # type: ignore[assignment]
        display_rotation: Annotated[StrictInt, AfterValidator(check_rotation)] = None  # type: ignore[assignment]
        idle_clock: StrictBool = None                                              # type: ignore[assignment]
        postgame_clock_delay_s: Annotated[StrictInt, Field(ge=0, le=600)] = None   # type: ignore[assignment]
        last_minute_interval_ms: Annotated[StrictInt, Field(ge=50, le=100)] = None  # type: ignore[assignment]
        custom_presets: dict[str, StoredPreset] = None                             # type: ignore[assignment]
        teams: TeamsCfg = None                                                     # type: ignore[assignment]
        sound: dict = None            # legacy: read once by sound/settings.py when sound-settings.json is missing
        pin: PinRec = None                                                         # type: ignore[assignment]
        api_tokens: Annotated[list[TokenRec], Field(max_length=20)] = None         # type: ignore[assignment]
        devices: Annotated[list[DeviceRec], Field(max_length=200)] = None          # type: ignore[assignment]
        override: OverrideRec = None                                               # type: ignore[assignment]
        eismeister_link: OverrideRec = None                                        # type: ignore[assignment]  # same shape (issue #66)
        shelly_pass: Annotated[str, Field(pattern=r"^[\x20-\x7e]{1,64}$")] = None   # type: ignore[assignment]  # hall light relay
        shelly_hook: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] = None   # type: ignore[assignment]  # its webhook (hash)
        eisplan: EisplanRec = None                                                 # type: ignore[assignment]
        signage: SignageRec = None                                                 # type: ignore[assignment]
        ho_relay: HoRelayRec = None                                                # type: ignore[assignment]
        ho_relay_b: HoRelayRec = None                                              # type: ignore[assignment]  # field B
        ho_relay_c: HoRelayRec = None                                              # type: ignore[assignment]  # field C
        ho_fields: HoFieldsRec = None                                              # type: ignore[assignment]
        ho_device: HoDeviceRec = None                                              # type: ignore[assignment]
        ho_offer: HoOfferRec = None                                                # type: ignore[assignment]
        mode_memory: Annotated[dict[Annotated[str, Field(pattern=modememory.KEY_PATTERN)], ModeMemoryRec],
                               Field(max_length=modememory.MAX_MODES)] = None          # type: ignore[assignment]
        ho_venue: HoVenueRec = None                                                # type: ignore[assignment]
        hd_key: Annotated[str, Field(pattern=hdkey.KEY_RE)] = None                 # type: ignore[assignment]  # hdkey.py
        hockeydata_key: Annotated[str, Field(pattern=hdkey.KEY_RE)] = None   # type: ignore[assignment]  # old name of hd_key
        test_mode: TestModeRec = None                                              # type: ignore[assignment]  # ignored

    return RestoreConfig


def normalized_custom_presets(cfg: dict) -> dict:
    """The custom presets of a validated config.json as the validated model holds them (what the route would have stored), so a restore
    writes these values and not the raw dict of the bundle. A mode without horns has no ``horns`` key."""
    model = _config_model().model_validate(cfg)
    out = {}
    for key, p in (model.custom_presets or {}).items():
        d = dict(cfg["custom_presets"][key])                  # the numbers keep the form they were written in
        d.update({f: getattr(p, f) for f in ("running_time", "shift_horn", "count_down")})
        if p.horns is None:
            d.pop("horns", None)
        else:
            d["horns"] = p.horns.model_dump()
        out[key] = d
    return out


def validate_config(cfg: dict) -> None:
    """Refuse (BundleError 422) a config.json the routes could never have written: unknown sections, values out of
    range, a default mode that does not exist. Only field names go into the message, never values."""
    from pydantic import ValidationError

    from .presets import PRESETS
    try:
        _config_model().model_validate(cfg)
    except ValidationError as e:
        where = sorted({".".join(str(x) for x in err["loc"][:2]) for err in e.errors()})
        raise BundleError(f"config.json has invalid or unknown sections: {', '.join(where)[:200]}") from e
    presets = cfg.get("custom_presets") or {}
    for key, p in presets.items():
        if p.get("key") != key:
            raise BundleError(f"config.json: custom preset {key[:40]!r} carries another key")
    dp = cfg.get("default_preset")
    if dp is not None and dp not in PRESETS and dp not in presets:
        raise BundleError("config.json: default_preset names a mode that does not exist")


def _teams_model():
    """The model of teams.json: every entry with the limits of the team routes (server.py TeamNew, TeamBody) and the
    fields the library stores (teams.py). Unknown fields are refused, like in config.json."""
    from typing import Annotated, Literal

    from pydantic import (
        BaseModel,
        ConfigDict,
        Field,
        StrictBool,
        StrictFloat,
        StrictInt,
    )

    from . import teams as teams_mod

    class Strict(BaseModel):
        model_config = ConfigDict(extra="forbid")

    class Entry(Strict):
        id: str | None = Field(None, max_length=128)       # older files: hash ids, replaced once at load (teams.py)
        name: str = Field(min_length=1, max_length=teams_mod.NAME_MAX, pattern=r"\S")
        short: str = Field("", max_length=teams_mod.SHORT_MAX)
        color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
        crest: str | None = Field(None, pattern=r"^[0-9a-f]{16}$")
        ho_team_id: str | None = Field(None, max_length=64)
        color_custom: StrictBool = False
        color_auto: StrictBool = False
        id_guessed: StrictBool = False                     # source id filled by a short-name guess (teams.py)
        color_away: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
        abbr: str = Field("", max_length=teams_mod.ABBR_MAX)
        aliases: Annotated[list[Annotated[str, Field(max_length=teams_mod.ALIAS_MAX)]], Field(max_length=teams_mod.ALIASES_MAX)] = []
        used_at: Annotated[StrictInt | StrictFloat, Field(ge=0)] = 0
        # club fields changed by hand / filled by hockey-online (teams.py MANUAL_FIELDS)
        manual: Annotated[list[Literal["short", "crest", "color_home", "color_away"]], Field(max_length=4)] = []
        ho: Annotated[list[Literal["short", "crest", "color_home", "color_away"]], Field(max_length=4)] = []

    class Library(Strict):
        version: StrictInt | None = None
        teams: Annotated[list[Entry], Field(max_length=teams_mod.MAX_TEAMS)]

    return Library


def validate_teams(data: dict) -> None:
    """Refuse (BundleError 422) a teams.json the team routes could never have written. Only field names go into the
    message, never values."""
    from pydantic import ValidationError
    try:
        _teams_model().model_validate(data)
    except ValidationError as e:
        where = sorted({".".join(str(x) for x in err["loc"][:3]) for err in e.errors()})
        raise BundleError(f"teams.json has invalid entries: {', '.join(where)[:200]}") from e


class Restorer:
    """Applies a checked bundle section by section, through each section's owner.

    ``import_secrets``: take the secret sections (``SECRET_TOP``) from a bundle that has them; else the current ones
    stay. ``session``: the request comes from the PIN-unlocked admin area; else the ``SESSION_TOP`` sections stay.

    ``rollback``: the bundle is the automatic backup taken just before (a complete snapshot, secrets included). It runs
    with the rights of the failed restore (``import_secrets`` and ``session`` of ``undo``): a token restore that failed
    never brings back a token revoked or a PIN changed meanwhile. Each store is restored on its own, a failure is
    recorded in ``failed`` and the next store still runs; what the snapshot does not have is removed (teams.json), and
    so is what the failed restore ``undo`` added (crests, audio)."""

    def __init__(self, backup: Backup, bundle: Bundle, import_secrets: bool, rollback: bool = False,
                 undo: Restorer | None = None, session: bool = False):
        self.b, self.bundle, self.import_secrets, self.session = backup, bundle, import_secrets, session
        self.rollback, self.undo = rollback, undo
        self.changed: dict[str, bool] = {}
        self.report: dict[str, Any] = {"skipped": {}}
        self.remap: dict[str, str] = {}
        self.created: list[tuple[str, Path]] = []      # (store, file) this run created; recorded before the write
        self.added_sounds: list[str] = []
        self.failed: list[str] = []
        self.shelly_cleared: tuple[str | None, int, str] | None = None   # (host, gen, password) before apply_lights
        self.numbers: tuple[tuple, tuple] | None = None      # the game numbers before and after this run (Journal.put_back)

    def run(self) -> None:
        steps = (("media", self.apply_media), ("soundboard", self.apply_soundboard), ("music_sync", self.apply_music_sync),
                 ("sound_settings", self.apply_sound_settings), ("lights", self.apply_lights),
                 ("teams", self.apply_teams), ("crests", self.apply_crests), ("logo", self.apply_logo),
                 ("cup_archive", self.apply_cup_archive), ("config", self.apply_config))
        for store, step in steps:
            if not self.rollback:
                step()
                continue
            try:
                step()
            except Exception as e:  # noqa: BLE001 - one store failing must not stop the others
                log.error("rollback of %s failed (%s)", store, type(e).__name__)
                self.failed.append(store)
        if self.rollback and self.undo is not None:
            self.remove_added(self.undo)
            self.restore_shelly_password(self.undo)
        if "lights-owned.json" in self.bundle.names:
            self.report["skipped"]["lights-owned.json"] = "runtime state, not restored"

    def remove_added(self, forward: Restorer) -> None:
        """Delete what the failed restore created and the snapshot does not have."""
        for store, path in forward.created:
            try:
                path.unlink(missing_ok=True)
            except OSError as e:
                log.error("rollback: %s not removed (%s)", path.name, type(e).__name__)
                if store not in self.failed:
                    self.failed.append(store)
        if self.b.cup_archive is not None:
            self.b.cup_archive.reload()
        for sid in forward.added_sounds:
            try:
                self.b.ask("delete", {"id": sid})
            except Exception as e:  # noqa: BLE001
                log.error("rollback: sound %s not removed (%s)", sid, type(e).__name__)
                if "media" not in self.failed:
                    self.failed.append("media")

    def apply_media(self) -> None:
        if not self.bundle.audio:
            return
        if self.b.sound is None:
            self.report["skipped"]["media"] = "no sound process"
            return
        present = {s["id"] for s in self.b.ask("library").get("sounds", [])}
        index = self.bundle.json["sounds/index.json"]["sounds"]
        added, rejected, kept = 0, [], 0
        for n in self.bundle.audio:
            sid = n[7:].split(".")[0]
            if sid in present:
                kept += 1
                continue
            with tempfile.TemporaryFile(dir=self.b.data_dir) as tmp:      # not /tmp: may be RAM on the Pi
                with self.bundle.z.open(n) as src:
                    while chunk := src.read(256 * 1024):
                        tmp.write(chunk)
                tmp.flush()
                tmp.seek(0)
                name = index[sid].get("name") or f"{sid}.{index[sid]['ext']}"
                res = self.b.ask("upload", {"names": [name]}, b"", [tmp.fileno()], 300.0)   # duplicated there
            if res.get("added"):
                self.remap[sid] = res["added"][0]["id"]
                self.added_sounds.append(res["added"][0]["id"])
                added += 1
            else:
                rejected.append({"name": name, "reason": (res.get("rejected") or [{}])[0].get("reason")})
        self.report["media"] = {"added": added, "present": kept, "rejected": rejected}
        self.changed["media"] = added > 0

    def apply_soundboard(self) -> None:
        if "soundboard.json" not in self.bundle.json:
            return
        if self.b.sound is None:
            self.report["skipped"]["soundboard.json"] = "no sound process"
            return
        board = json.loads(json.dumps(self.bundle.json["soundboard.json"]))
        for t in board.get("tiles", []):
            if isinstance(t, dict) and t.get("sound_id") in self.remap:
                t["sound_id"] = self.remap[t["sound_id"]]
        def content(bd: dict) -> dict:     # the write time is not content
            return {k: v for k, v in bd.items() if k != "updated_at"}
        before = content(self.b.ask("board"))
        self.b.ask("put_board", None, json.dumps(board).encode(), (), 10.0)
        self.changed["soundboard"] = content(self.b.ask("board")) != before

    def apply_music_sync(self) -> None:
        """The ids the music sync made. They follow the board: a bundle with a soundboard but without this member (made
        before it existed) leaves the device owning nothing, so a stale record can never name the owner's content in the
        restored board. Sound ids are mapped to the ids the restore gave the audio files."""
        if "soundboard.json" not in self.bundle.json and "music-sync.json" not in self.bundle.json:
            return
        if self.b.sound is None:
            self.report["skipped"]["music-sync.json"] = "no sound process"
            return
        rec = self.bundle.json.get("music-sync.json") or {}
        body = {"v": 1, "tiles": list(rec.get("tiles", [])), "playlists": list(rec.get("playlists", [])),
                "sounds": [self.remap.get(i, i) for i in rec.get("sounds", [])]}
        before = {k: self.b.ask("sync_record").get(k) for k in ("tiles", "playlists", "sounds")}
        self.b.ask("put_sync_record", {"force": True}, json.dumps(body).encode(), (), 10.0)
        self.changed["music_sync"] = {k: body[k] for k in before} != before

    def apply_sound_settings(self) -> None:
        s = self.bundle.json.get("sound-settings.json")
        if s is None:
            return
        if self.b.sound is None:
            self.report["skipped"]["sound-settings.json"] = "no sound process"
            return
        before = self.b.ask("settings")
        args = {k: s[k] for k in ("output_device", "duck_level", "stoppage_delay_s") if s.get(k) is not None}
        if args:
            self.b.ask("put_settings", args, timeout=5.0)
        vol = {k: v for k, v in (s.get("volume") or {}).items()
               if k in ("master", "music") and isinstance(v, (int, float)) and 0 <= v <= 1}
        if vol:
            self.b.ask("volume", vol)
        self.changed["sound_settings"] = self.b.ask("settings") != before

    def apply_lights(self) -> None:
        s = self.bundle.json.get("lights-settings.json")
        if s is None:
            return
        if self.b.lights is None:
            self.report["skipped"]["lights-settings.json"] = "no light control"
            return
        shelly = getattr(self.b.lights, "shelly", None)
        if shelly is None:
            before = self.b.lights.settings.get()
            after = self.b.lights.settings.replace(s)
        else:
            with shelly.exclusive():
                before = self.b.lights.settings.get()
                s, secret = self._shelly_move(shelly, before, s)
                old = shelly.store.get(SHELLY_SECRET)
                after = shelly.commit(lambda: self.b.lights.settings.replace(s), secret)
                if secret is None and old:
                    self.shelly_cleared = (before["shelly"]["host"], before["shelly"]["gen"], old)
        self.b.lights.settings_changed(before, after)
        self.changed["lights"] = after != before

    def restore_shelly_password(self, forward: Restorer) -> None:
        """The failed restore moved the host and dropped the password: once this rollback brought the host and the
        generation back, the password comes back with them (else the rollback is not complete: ``lights`` failed)."""
        shelly = getattr(self.b.lights, "shelly", None)
        if forward.shelly_cleared is None or shelly is None or "lights" in self.failed:
            return
        host, gen, old = forward.shelly_cleared
        try:
            with shelly.exclusive():
                cur = self.b.lights.settings.get()["shelly"]
                if (cur["host"], cur["gen"]) != (host, gen):
                    raise RuntimeError("the host did not come back")
                if not shelly.has_password():
                    shelly.commit(lambda: None, old)
        except Exception as e:  # noqa: BLE001 - reported as not rolled back, the other stores stay rolled back
            # only the exception type is logged, never the password
            log.error("Shelly access rollback failed (%s)", type(e).__name__)
            self.failed.append("lights")

    def _shelly_move(self, shelly, before: dict, s: dict) -> tuple[dict, Any]:
        """The hall light's password belongs to its relay (lights/shelly.py ``guard_move``): while one is set, a token
        restore keeps the current host and generation (reported in ``skipped``), and a restore that moves the host
        drops the password (a restore that imports secrets brings the bundle's own one with config.json)."""
        from .lights.shelly import KEEP, clean_shelly, guard_move
        new = clean_shelly(s.get("shelly"))
        move = guard_move(before["shelly"], new, shelly.has_password(), self.session)
        if move == "refuse":
            self.report["skipped"]["lights-settings.json shelly host/gen"] = \
                "kept: changes only from the PIN-unlocked admin area while a password is set"
            return {**s, "shelly": {**new, "host": before["shelly"]["host"], "gen": before["shelly"]["gen"]}}, KEEP
        return s, (None if move == "clear" else KEEP)

    def apply_teams(self) -> None:
        if self.b.data_dir is None:
            return
        path = self.b.data_dir / "teams.json"
        # write and reload hold the library lock (an RLock the library saves take too): no concurrent library save can
        # overwrite the restored file before the reload
        lock = self.b.teams.lock if self.b.teams is not None else contextlib.nullcontext()
        if "teams.json" not in self.bundle.names:
            if self.rollback and path.exists():      # the snapshot had no team library: it did not exist before
                with lock:
                    path.unlink()
                    if self.b.teams is not None:
                        self.b.teams.reload()
                self.changed["teams"] = True
            return
        with lock:
            before = path.read_bytes() if path.is_file() else None
            atomic_write_json(path, self.bundle.json["teams.json"])
            if self.b.teams is not None:
                self.b.teams.reload()
            self.changed["teams"] = path.read_bytes() != before

    def apply_crests(self) -> None:
        names = [n for n in self.bundle.names if n.startswith("crests/")]
        if not names or self.b.data_dir is None:
            return
        d = self.b.data_dir / "crests"
        added = 0
        for n in names:
            stem = n[7:].split(".")[0]
            if any((d / f"{stem}.{e}").exists() for e in ("png", "svg")):
                continue
            d.mkdir(parents=True, exist_ok=True)
            self.created.append(("crests", d / n[7:]))
            _write_atomic(d / n[7:], self.bundle.read(n))
            added += 1
        self.changed["crests"] = added > 0

    def apply_cup_archive(self) -> None:
        """Games of the cup that are missing here are added; one that is here is never replaced or removed (AC22)."""
        names = [n for n in self.bundle.names if n.startswith("cup-archive/")]
        if not names or self.b.data_dir is None:
            return
        d = self.b.data_dir / "cup-archive"
        added = 0
        for n in names:
            if (d / n[12:]).exists():
                continue
            d.mkdir(parents=True, exist_ok=True)
            self.created.append(("cup_archive", d / n[12:]))
            _write_atomic(d / n[12:], self.bundle.read(n))
            added += 1
        self.changed["cup_archive"] = added > 0
        if added and self.b.cup_archive is not None:
            self.b.cup_archive.reload()

    def apply_logo(self) -> None:
        logos = [n for n in self.bundle.names if n.startswith("logo.")]
        if self.b.data_dir is None:
            return
        current = [self.b.data_dir / f"logo.{e}" for e in ("png", "svg") if (self.b.data_dir / f"logo.{e}").is_file()]
        before = current[0].read_bytes() if current else None
        if not logos:
            for p in current:              # the backup had the default logo: remove the custom one
                p.unlink()
            self.changed["logo"] = before is not None
            return
        data = self.bundle.read(logos[0])
        _write_atomic(self.b.data_dir / logos[0], data)
        for p in current:
            if p.name != logos[0]:
                p.unlink()
        self.changed["logo"] = data != before

    def apply_config(self) -> None:
        new = self.bundle.json.get("config.json")
        if new is None:
            with self.b.engine.board.lock:
                self._game_numbers({}, False)
            return
        bundle_secrets = {k: v for k, v in new.items() if is_secret_section(k)}
        take_secrets = self.import_secrets and self.bundle.manifest.get("secrets") is True
        # sections this restore may not change: the current value stays (or stays absent)
        keep = (set() if take_secrets else set(SECRET_TOP)) | (set() if self.session else set(SESSION_TOP))
        changed_keys: list[str] = []
        kept: list[str] = []

        def merge(cur: dict) -> dict:
            # older bundles: tx_on_start and test_mode are ignored; the device keeps its own test mode
            out = {k: v for k, v in new.items() if k not in keep and k not in DEVICE_TOP and k != "tx_on_start"}
            out.update({k: v for k, v in cur.items() if k in keep or k in DEVICE_TOP})
            out = migrate_hd_key(out)          # an older bundle's "hockeydata_key" lands as "hd_key"
            if out.get("custom_presets"):
                out["custom_presets"] = normalized_custom_presets(new)
            if "pin" not in out:
                out["pin"] = cur["pin"]
            changed_keys.extend(sorted(k for k in set(cur) | set(out) if cur.get(k) != out.get(k)))
            kept.extend(sorted(k for k in keep if k in new and new[k] != cur.get(k)))
            return out
        with self.b.engine.board.lock:         # one hold: no clock position goes to a link under another clock's number
            self._game_numbers(new, take_secrets)
            try:
                self.b.config.replace_all(merge)
            except BaseException:
                self.numbers_back()
                raise
            if self.undo is not None:          # the link of before is back: only now its numbers
                self.undo.numbers_back()
        self.report["config_keys"] = changed_keys
        self.report["kept"] = kept
        self.report["secrets"] = "imported" if take_secrets else ("kept" if bundle_secrets else "none")
        self.changed["config"] = bool(changed_keys)
        eng = self.b.engine
        eng.idle_clock = bool(self.b.config.get("idle_clock", True))
        eng.postgame_delay_s = float(min(600, max(0, int(self.b.config.get("postgame_clock_delay_s", 60)))))
        eng.last_minute_interval_s = last_minute_interval_s(self.b.config.get("last_minute_interval_ms"))
        eng.board.touch()
        if self.b.apply_rotation is not None:
            self.b.apply_rotation()      # the restored display_rotation takes effect now, like idle_clock above

    def _game_numbers(self, new: dict, take_secrets: bool) -> None:
        """Before the config ``new`` of the bundle is written: the next game's number is far above the ones of the clock the backup
        is from (#433), which may have given more since. A link this device does not hold now: also the game on the board."""
        j, board = self.b.journal, self.b.engine.board
        if self.rollback or j is None:
            return
        top = self.bundle.manifest.get("game_top")
        floor = top if is_number(top) else 0

        def link(rec: object) -> object:
            return rec.get("link_id") if isinstance(rec, dict) else None
        theirs = {k: link(new.get(k)) for k in LINK_SECTIONS}
        was, game = j.numbers(), j.on_board()
        if take_secrets and any(v not in (None, link(self.b.config.get(k))) for k, v in theirs.items()):
            j.take_over(floor)
        elif floor or any(theirs.values()):
            j.at_least(floor, fresh=board.is_pristine() and not board.pregame_touched() and not board.sequence_on)
        self.numbers = was, j.numbers()
        self.b.engine.renumbered(game, j.on_board())      # its save goes on being its own, not another game's (#442)

    def numbers_back(self) -> None:
        """This restore's config is not in force (any more): the game numbers are as before it."""
        if self.numbers is not None:
            game = self.b.journal.on_board()
            self.b.journal.put_back(*self.numbers)
            self.b.engine.renumbered(game, self.b.journal.on_board())
            self.numbers = None


def _write_atomic(path: Path, data: bytes) -> None:
    atomic_write_bytes(path, data)


def install(app: FastAPI, *, engine, config, auth, data_dir, sound, lights, teams,
            restore_hold: threading.Event | None = None, apply_rotation=None, journal=None) -> Backup:
    """``restore_hold``: set while a restore applies; server.py refuses every game clock start while it is set."""
    b = Backup(engine=engine, config=config, data_dir=data_dir, sound=sound, lights=lights, teams=teams,
               apply_rotation=apply_rotation, journal=journal)
    b.cup_archive = getattr(getattr(app.state, "cup", None), "archive", None)
    admin = [Depends(auth.require_admin)]
    hold = restore_hold if restore_hold is not None else threading.Event()

    def fail(e: BundleError) -> HTTPException:
        return HTTPException(e.status, {"code": "bad_backup" if e.status == 422 else "too_large" if e.status == 413
                                        else "unavailable", "message": e.message})

    def is_session(request: Request) -> bool:
        """The request comes from the PIN-unlocked admin area (cookie session), not with an API token."""
        ident = auth.resolve(request)
        return ident.token_id is None and ident.admin_sid is not None

    def secrets_flag(request: Request) -> bool:
        """True for ``secrets=1&confirm=...`` from the PIN-unlocked admin area; 403 for an API token (it never reads
        or writes the PIN hash, token hashes or devices), 400 without the confirmation."""
        if request.query_params.get("secrets") not in ("1", "true"):
            return False
        auth.require_admin_session(request)
        if request.query_params.get("confirm") != SECRETS_CONFIRM:
            raise HTTPException(400, {"code": "confirm_required",
                                      "message": f"secrets=1 needs confirm={SECRETS_CONFIRM}"})
        return True

    @app.get("/api/backup", dependencies=admin)
    def get_backup(request: Request, media: bool = False):  # noqa: FBT001, FBT002 - a query flag
        secrets = secrets_flag(request)
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        try:                                       # fail before the stream starts (sound process down)
            secs = b.sections(secrets)
            tracks = b.media() if media else []
        except BundleError as e:
            raise fail(e) from e
        name = f"stadionuhr-backup-{stamp}{'-media' if media else ''}{'-secrets' if secrets else ''}.zip"
        return StreamingResponse(b.stream(secs, tracks, media, secrets), media_type="application/zip",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"',
                                          "Cache-Control": "no-store"})

    def auto_backup() -> str:
        d = b.data_dir / "backups"
        d.mkdir(parents=True, exist_ok=True)
        base = time.strftime("config-%Y%m%dT%H%M%SZ", time.gmtime())
        name, n = f"{base}.zip", 2
        while (d / name).exists():
            name, n = f"{base}-{n}.zip", n + 1
        _write_atomic(d / name, b.build_bytes(secrets=True))
        olds = sorted(d.glob("config-*.zip"), key=lambda p: (p.stat().st_mtime, p.name))
        for p in olds[:-MAX_AUTO_BACKUPS]:
            with contextlib.suppress(OSError):
                p.unlink()
        return name

    restoring = threading.Lock()

    def do_restore(fileobj, import_secrets: bool, session: bool = False) -> dict:
        if not restoring.acquire(blocking=False):
            raise HTTPException(409, {"code": "restore_running", "message": "Eine Wiederherstellung läuft bereits."})
        try:
            return restore_locked(fileobj, import_secrets, session)
        finally:
            restoring.release()

    clock_running = HTTPException(409, {"code": "clock_running",
                                        "message": "Die Spieluhr läuft. Wiederherstellen erst nach dem Spiel."})

    def restore_locked(fileobj, import_secrets: bool, session: bool) -> dict:
        if engine.board.clock.running:
            raise clock_running
        if b.data_dir is None:
            raise HTTPException(409, {"code": "no_data_dir", "message": "Kein Datenordner."})
        try:
            bundle = b.open_bundle(fileobj)
        except BundleError as e:
            raise fail(e) from e
        with contextlib.closing(bundle.z):
            if "teams.json" in bundle.json:     # like config.json: checked on the way in, not in the rollback snapshot
                try:
                    validate_teams(bundle.json["teams.json"])
                except BundleError as e:
                    raise fail(e) from e
            new_cfg = bundle.json.get("config.json")
            if new_cfg is not None:
                try:
                    validate_config(new_cfg)
                except BundleError as e:
                    raise fail(e) from e
            with engine.board.lock:            # atomic with every clock start (server.py checks the hold there)
                if engine.board.clock.running:
                    raise clock_running
                hold.set()
            try:
                return apply_locked(bundle, import_secrets, session)
            finally:
                hold.clear()

    def apply_locked(bundle: Bundle, import_secrets: bool, session: bool) -> dict:
        try:
            pre = auto_backup()
        except (BundleError, OSError) as e:
            raise HTTPException(500, {"code": "auto_backup_failed",
                                      "message": f"Automatische Sicherung fehlgeschlagen: {e}"}) from e
        r = Restorer(b, bundle, import_secrets, session=session)
        try:
            r.run()
        except Exception as e:  # noqa: BLE001 - every failure rolls back
            log.error("restore failed (%s), rolling back to %s", type(e).__name__, pre)
            not_back = list(STORES)
            try:
                with zipfile.ZipFile(b.data_dir / "backups" / pre) as z:
                    # secrets come back only if the failed restore actually imported some (not merely allowed it):
                    # otherwise a PIN, token or device change made meanwhile by the admin stays
                    took = r.report.get("secrets") == "imported"
                    rb = Restorer(b, Bundle(z), took, rollback=True, undo=r, session=r.session)
                    rb.run()
                not_back = rb.failed
            except Exception as e2:  # noqa: BLE001
                log.error("rollback failed (%s)", type(e2).__name__)
            raise HTTPException(500, {"code": "restore_failed", "message": str(getattr(e, "message", e))[:200],
                                      "rolled_back": not not_back, "not_rolled_back": not_back,
                                      "auto_backup": pre}) from e
        warnings: list[str] = []
        return {"ok": True, "auto_backup": pre, "changed": r.changed, "config_keys": r.report.get("config_keys", []),
                "secrets": r.report.get("secrets", "none"), "kept": r.report.get("kept", []),
                "media": r.report.get("media"),
                "skipped": r.report["skipped"],
                "warnings": warnings,
                "restart_recommended": bool(set(r.report.get("config_keys", [])) & {"default_preset"})}

    @app.post("/api/restore", dependencies=admin)
    async def post_restore(request: Request):
        import_secrets = secrets_flag(request)      # 403 for a token: a token restore never imports secrets
        session = is_session(request)               # only the admin area applies the pairing host (public_url)
        length = request.headers.get("content-length")
        if length is not None and length.isdigit() and int(length) > MAX_BUNDLE_BYTES:
            raise HTTPException(413, {"code": "too_large", "message": "Datei zu groß."})
        if b.data_dir is None:
            raise HTTPException(409, {"code": "no_data_dir", "message": "Kein Datenordner."})
        b.data_dir.mkdir(parents=True, exist_ok=True)
        # spooled to the data folder (the SD card), not /tmp, which may be RAM on the Pi
        tmp = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024, dir=b.data_dir)
        try:
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_BUNDLE_BYTES:
                    raise HTTPException(413, {"code": "too_large", "message": "Datei zu groß."})
                await run_in_threadpool(tmp.write, chunk)
            tmp.seek(0)
            return await run_in_threadpool(do_restore, tmp, import_secrets, session)
        finally:
            tmp.close()

    return b
