"""Persistent JSON config store in the data directory (config.json).

Holds the language, the admin PIN (salted hash), custom presets, paired devices, the emergency override code (salted
hash only, docs/SPEC.md 5.2) and free sections that other
modules use through ``get`` / ``set`` / ``update``. Writes are atomic (temp file plus rename) and thread-safe.
``Config(None)`` keeps everything in memory (tests, no data dir).
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import hmac
import json
import logging
import os
import secrets
import tempfile
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

from .presets import Preset

log = logging.getLogger(__name__)

DEFAULT_PIN = "0000"
PIN_ITERATIONS = 50_000
LAST_SEEN_WRITE_S = 60
PUBLIC_KEYS = ("id", "name", "paired_at", "last_seen")
OPTIONAL_PUBLIC_KEYS = ("via", "role")  # via "override": paired with the emergency sheet (Notfall-Zugang); role "trainer"
TRAINER_MAX_DEVICES = 20                 # trainer phones kept at most; beyond that the oldest is replaced (issue #29)
# Trainer playlists (issue #29) share the board's MAX_PLAYLISTS (60, sound/board.py) with the operators. A trainer phone
# owns "its own playlist" or a few, never so many that the game sound runs out of room:
TRAINER_MAX_PLAYLISTS = 5                # playlists one trainer device owns at most
TRAINER_MAX_PLAYLISTS_TOTAL = 20         # playlists all trainer devices together own at most
TRAINER_OPERATOR_RESERVE = 20            # a trainer never creates a list that leaves fewer free board slots than this
OVERRIDE_CODE_BYTES = 24                 # 192 bits, 32 URL-safe characters
EISMEISTER_MAX_DEVICES = 10              # devices paired with the permanent Eismeister link (issue #66); the oldest is replaced
EISMEISTER_LINK_BYTES = 32               # 256 random bits in the permanent Eismeister link
OVERRIDE_MAX_DEVICES = 20                # override-paired devices kept at most; beyond that the oldest is replaced
OVERRIDE_MAX_LEN = 128                   # longer input is refused before hashing


def atomic_write_json(path: Path, obj: Any) -> None:
    """Write JSON to a temp file in the same folder, fsync, then rename over the target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def migrate_hd_key(data: dict) -> dict:
    """A copy of ``data`` with the old section name ``hockeydata_key`` moved to ``hd_key`` (stadionuhr/hdkey.py); a
    valid ``hd_key`` wins and the old one is dropped, a valid old key replaces a missing or invalid ``hd_key``.
    Also used by a restore (backup.py)."""
    if "hockeydata_key" not in data:
        return data
    from .hdkey import valid                   # late: hdkey imports hdindex
    out = {k: v for k, v in data.items() if k != "hockeydata_key"}
    if not valid(out.get("hd_key")) and (valid(data["hockeydata_key"]) or "hd_key" not in out):
        out["hd_key"] = data["hockeydata_key"]
    return out


def _migrate_hd_key(data: dict) -> bool:
    """In place, for the freshly read file only (nothing else holds it yet)."""
    new = migrate_hd_key(data)
    if new is data:
        return False
    data.clear()
    data.update(new)
    return True


class Config:
    def __init__(self, data_dir: str | Path | None = None, initial_pin: str | None = None):
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self._lock = threading.RLock()
        self._data: dict[str, Any] = {}
        self._last_seen_written: dict[str, float] = {}
        self._load()
        with self._lock:
            if "pin" not in self._data:
                self._set_pin_locked(initial_pin or DEFAULT_PIN)
                self._save()

    # ---- file ------------------------------------------------------------
    @property
    def path(self) -> Path | None:
        return self.data_dir / "config.json" if self.data_dir else None

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("config root is not an object")
            data.pop("tx_on_start", None)   # the TX switch is gone: a stored value is ignored
            migrated = _migrate_hd_key(data)
            self._data = data
        except (OSError, ValueError) as e:
            bad = self.path.with_name("config.json.corrupt")
            log.error("unreadable config %s (%s), moved to %s and starting fresh", self.path, e, bad)
            os.replace(self.path, bad)
            return
        if migrated:
            try:
                self._save()
            except OSError as e:          # the key is read under the old name too (hdkey.stored); the next save moves it
                log.warning("config %s: renaming the hockeydata key section not saved (%s)", self.path, type(e).__name__)

    def _save(self) -> None:
        if self.path:
            atomic_write_json(self.path, self._data)

    # ---- free sections ---------------------------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return copy.deepcopy(self._data.get(key, default))

    def _commit(self, new: dict) -> None:
        """Make ``new`` the config and write it; a failed write leaves the old config in force (memory equals the file),
        like ``replace_all``."""
        old, self._data = self._data, new
        try:
            self._save()
        except BaseException:
            self._data = old
            raise

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._commit({**self._data, key: copy.deepcopy(value)})

    def delete(self, key: str) -> None:
        with self._lock:
            if key in self._data:
                self._commit({k: v for k, v in self._data.items() if k != key})

    def update(self, key: str, fn: Callable[[Any], Any], default: Any = None) -> Any:
        """Read-modify-write under the lock. ``fn`` gets a copy and returns the new value."""
        with self._lock:
            value = fn(copy.deepcopy(self._data.get(key, default)))
            self._data[key] = copy.deepcopy(value)
            self._save()
            return copy.deepcopy(value)

    def snapshot(self) -> dict:
        """A copy of the whole config, secrets included (backup.py decides what leaves the Pi)."""
        with self._lock:
            return copy.deepcopy(self._data)

    def replace_all(self, fn: Callable[[dict], dict]) -> dict:
        """Replace the whole config under the lock (restore, backup.py). ``fn`` gets a copy and returns the new dict."""
        with self._lock:
            new = fn(copy.deepcopy(self._data))
            if not isinstance(new, dict) or "pin" not in new:
                raise ValueError("config must be an object with a pin")
            old, self._data = self._data, copy.deepcopy(new)
            try:
                self._save()
            except BaseException:
                self._data = old       # a failed save never leaves the new config (e.g. imported secrets) in force
                raise
            return copy.deepcopy(new)

    # ---- language --------------------------------------------------------
    @property
    def language(self) -> str:
        return self.get("language", "de")

    # ---- admin PIN -------------------------------------------------------
    def _set_pin_locked(self, pin: str) -> None:
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, PIN_ITERATIONS).hex()
        self._data["pin"] = {"salt": salt.hex(), "hash": digest, "iterations": PIN_ITERATIONS}

    def set_pin(self, pin: str) -> None:
        with self._lock:
            self._set_pin_locked(pin)
            self._save()

    def verify_pin(self, pin: str) -> bool:
        with self._lock:
            rec = dict(self._data["pin"])
        calc = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(rec["salt"]),
                                   int(rec.get("iterations", PIN_ITERATIONS))).hex()
        return hmac.compare_digest(calc, rec["hash"])

    @property
    def pin_is_default(self) -> bool:
        return self.verify_pin(DEFAULT_PIN)

    # ---- custom presets --------------------------------------------------
    def custom_presets(self) -> list[Preset]:
        return [Preset(**d) for d in self.get("custom_presets", {}).values()]

    def get_custom_preset(self, key: str) -> Preset | None:
        d = self.get("custom_presets", {}).get(key)
        return Preset(**d) if d else None

    def save_custom_preset(self, preset: Preset) -> None:
        # no "horns": null for a mode without them, no warning field at 0: an older build reads Preset(**d) without those fields
        d = {k: v for k, v in asdict(preset).items()
             if not (k == "horns" and v is None) and not (k == "intermission_warning_s" and not v)}
        self.update("custom_presets", lambda cur: {**cur, preset.key: d}, {})

    def delete_custom_preset(self, key: str) -> bool:
        found = key in self.get("custom_presets", {})
        if found:
            self.update("custom_presets", lambda d: {k: v for k, v in d.items() if k != key}, {})
        return found

    # ---- paired devices --------------------------------------------------
    @staticmethod
    def _public(d: dict) -> dict:
        pub = {**{k: d[k] for k in PUBLIC_KEYS}, **{k: d[k] for k in OPTIONAL_PUBLIC_KEYS if k in d}}
        if d.get("app_hash"):
            pub["app_link"] = True       # a device with a home-screen app link (trainer, Eismeister or operator; never the hash itself)
        return pub

    def devices(self, via: str | None = None) -> list[dict]:
        """Public view, without token hashes. ``via`` filters (e.g. "override")."""
        return [self._public(d) for d in self.get("devices", []) if via is None or d.get("via") == via]

    def add_device(self, name: str, via: str | None = None) -> tuple[dict, str]:
        """Create a device. Returns (public record, plain token). Only the token hash is stored."""
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        rec = {"id": secrets.token_hex(4), "name": name, "token_hash": hash_token(token),
               "paired_at": now, "last_seen": now}
        if via:
            rec["via"] = via
        self.update("devices", lambda lst: [*lst, rec], [])
        return self._public(rec), token

    def add_override_device(self, name: str) -> tuple[dict, str]:
        """Like ``add_device(name, via="override")``, but bounded: at OVERRIDE_MAX_DEVICES the oldest override device
        (by pairing time, then list order) is replaced, so a valid code cannot grow the list without limit."""
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        rec = {"id": secrets.token_hex(4), "name": name, "token_hash": hash_token(token),
               "paired_at": now, "last_seen": now, "via": "override"}
        with self._lock:
            devs = list(self._data.get("devices", []))
            mine = [d for d in devs if d.get("via") == "override"]
            while len(mine) >= OVERRIDE_MAX_DEVICES:
                oldest = min(mine, key=lambda d: d.get("paired_at", 0))      # min keeps the first of equal times
                mine.remove(oldest)
                devs.remove(oldest)
            self._data["devices"] = [*devs, rec]
            self._save()
        return self._public(rec), token

    def add_eismeister_device(self, name: str, link_id: str) -> tuple[dict, str] | None:
        """A computer opened the permanent Eismeister link (issue #66): an operator device ``via="eismeister"`` tagged with the
        id of the link it was paired through, bounded like the override devices (at EISMEISTER_MAX_DEVICES the oldest is
        replaced). Created under the lock with a re-check of the stored link: None when that link was replaced or revoked
        meanwhile (a request that verified the old token before a regenerate cannot mint a device). ``find_device`` also
        refuses an eismeister device whose link is not the current one."""
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        rec = {"id": secrets.token_hex(4), "name": name, "token_hash": hash_token(token),
               "paired_at": now, "last_seen": now, "via": "eismeister", "link_id": link_id}
        with self._lock:
            if self._current_eismeister_id() != link_id:
                return None
            devs = list(self._data.get("devices", []))
            mine = [d for d in devs if d.get("via") == "eismeister"]
            while len(mine) >= EISMEISTER_MAX_DEVICES:
                oldest = min(mine, key=lambda d: d.get("paired_at", 0))
                mine.remove(oldest)
                devs.remove(oldest)
            self._data["devices"] = [*devs, rec]
            self._save()
        return self._public(rec), token

    def add_trainer_device(self, name: str) -> tuple[dict, str]:
        """A phone paired as trainer (issue #29): ``role: "trainer"``, an empty list of own playlists. Bounded like the
        override devices: at TRAINER_MAX_DEVICES the oldest trainer device is replaced."""
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        rec = {"id": secrets.token_hex(4), "name": name, "token_hash": hash_token(token),
               "paired_at": now, "last_seen": now, "role": "trainer", "playlists": []}
        with self._lock:
            devs = list(self._data.get("devices", []))
            mine = [d for d in devs if d.get("role") == "trainer"]
            while len(mine) >= TRAINER_MAX_DEVICES:
                oldest = min(mine, key=lambda d: d.get("paired_at", 0))
                mine.remove(oldest)
                devs.remove(oldest)
            self._data["devices"] = [*devs, rec]
            self._save()
        return self._public(rec), token

    def trainer_playlists(self, device_id: str) -> list[str]:
        """The playlist ids a trainer device created (and so may edit and delete)."""
        with self._lock:
            for d in self._data.get("devices", []):
                if d["id"] == device_id and d.get("role") == "trainer":
                    return list(d.get("playlists") or [])
        return []

    def own_playlist(self, device_id: str, pid: str, owned: bool = True) -> bool:
        """Record (``owned``) or forget that trainer device ``device_id`` owns playlist ``pid``. False when the device is
        unknown, not a trainer, or already owns TRAINER_MAX_PLAYLISTS playlists."""
        with self._lock:
            for d in self._data.get("devices", []):
                if d["id"] != device_id or d.get("role") != "trainer":
                    continue
                cur = [x for x in (d.get("playlists") or []) if x != pid]
                if owned:
                    if len(cur) >= TRAINER_MAX_PLAYLISTS:
                        return False
                    cur.append(pid)
                d["playlists"] = cur
                self._save()
                return True
        return False

    def trainer_playlists_total(self) -> int:
        """How many playlists all trainer devices together own."""
        with self._lock:
            return sum(len(d.get("playlists") or []) for d in self._data.get("devices", []) if d.get("role") == "trainer")

    def forget_trainer_playlists(self, keep: Callable[[str], bool]) -> list[str]:
        """Drop every owned id for which ``keep(id)`` is False from every trainer device (a list deleted by an operator,
        gone after a board restore, or answered 404 by the sound process). Writes only when something changed; returns
        the dropped ids."""
        dropped: list[str] = []
        with self._lock:
            new_devs = []
            for d in self._data.get("devices", []):
                if d.get("role") == "trainer" and d.get("playlists"):
                    gone = [x for x in d["playlists"] if not keep(x)]
                    if gone:
                        dropped += gone
                        d = {**d, "playlists": [x for x in d["playlists"] if keep(x)]}
                new_devs.append(d)
            if dropped:
                self._data["devices"] = new_devs
                self._save()
        return dropped

    @staticmethod
    def _app_capable(d: dict) -> bool:
        """Devices that may own a home-screen app link (issue #75): a trainer phone, an Eismeister device, a plain paired
        operator device (``via`` unset). Never an emergency (override) device."""
        return d.get("role") == "trainer" or (d.get("role") is None and d.get("via") in (None, "eismeister"))

    def _link_current(self, d: dict) -> bool:
        """False for an Eismeister device whose link was replaced or revoked (or that has no link id)."""
        return d.get("via") != "eismeister" or bool(d.get("link_id") and d.get("link_id") == self._current_eismeister_id())

    def find_device(self, token: str) -> dict | None:
        """The device a cookie token belongs to: its device token, or (a trainer, Eismeister or paired operator device) its
        app link token. An Eismeister device is gone with its link, whichever of the two tokens is presented."""
        h = hash_token(token)
        with self._lock:
            for d in self._data.get("devices", []):
                if hmac.compare_digest(d["token_hash"], h) or (
                        d.get("app_hash") and self._app_capable(d) and hmac.compare_digest(d["app_hash"], h)):
                    return self._public(d) if self._link_current(d) else None
        return None

    def set_app_token(self, device_id: str) -> str | None:
        """Mint the home-screen app link token of a device (issue #75): random 256 bit, only its hash is stored, bound to
        this device record, gone with it on revoke. None when the device is unknown, cannot own one (an emergency
        device), or already has one (a lost token is not recoverable: pair the device again)."""
        token = secrets.token_urlsafe(32)
        with self._lock:
            for d in self._data.get("devices", []):
                if d["id"] == device_id and self._app_capable(d) and self._link_current(d):
                    if d.get("app_hash"):
                        return None
                    d["app_hash"] = hash_token(token)
                    self._save()
                    return token
        return None

    def app_token_valid(self, device_id: str, token: str) -> bool:
        """Whether ``token`` is the app link token of device ``device_id`` (and the device is still valid)."""
        h = hash_token(token or "")
        with self._lock:
            for d in self._data.get("devices", []):
                if d["id"] == device_id and self._app_capable(d) and d.get("app_hash") and self._link_current(d):
                    return hmac.compare_digest(d["app_hash"], h)
        return False

    def rename_device(self, device_id: str, name: str) -> dict | None:
        """Give a paired device a new name. Returns the public record, None if unknown."""
        with self._lock:
            for d in self._data.get("devices", []):
                if d["id"] == device_id:
                    d["name"] = name
                    self._save()
                    return self._public(d)
        return None

    def touch_device(self, device_id: str, now: float | None = None) -> None:
        """Update last_seen; written to disk at most once a minute per device."""
        now = time.time() if now is None else now
        with self._lock:
            for d in self._data.get("devices", []):
                if d["id"] == device_id:
                    d["last_seen"] = int(now)
                    if now - self._last_seen_written.get(device_id, 0) >= LAST_SEEN_WRITE_S:
                        self._last_seen_written[device_id] = now
                        self._save()
                    return

    def revoke_devices(self, device_id: str | None = None, via: str | None = None) -> int:
        """Revoke one device, all paired ``via`` a way (e.g. "override"), or all when both are None.
        Returns how many were removed."""
        with self._lock:
            before = self._data.get("devices", [])
            if device_id is not None:
                after = [d for d in before if d["id"] != device_id]
            elif via is not None:
                after = [d for d in before if d.get("via") != via]
            else:
                after = []
            self._data["devices"] = after
            self._save()
            return len(before) - len(after)

    # ---- emergency override code (Notfall-Zugang) ------------------------
    # One reusable code printed on the emergency sheet; it pairs a device as operator (never admin). Only a keyed
    # SHA-256 (HMAC with a fresh random salt per code) is stored; the plain code leaves the server once, in the
    # creation response. 192 random bits make a slow hash unnecessary.
    @staticmethod
    def _override_digest(salt: bytes, code: str) -> str:
        return hmac.new(salt, code.encode(), hashlib.sha256).hexdigest()

    def create_override(self) -> tuple[dict, str]:
        """Create or replace the override code. Returns (public info, plain code). The old code stops working."""
        code = secrets.token_urlsafe(OVERRIDE_CODE_BYTES)
        salt = secrets.token_bytes(16)
        rec = {"id": secrets.token_hex(4), "salt": salt.hex(), "hash": self._override_digest(salt, code),
               "created_at": int(time.time())}
        self.set("override", rec)
        return {"id": rec["id"], "created_at": rec["created_at"]}, code

    def override_info(self) -> dict | None:
        """{id, created_at} of the configured code, None when there is none. Never the hash."""
        rec = self.get("override")
        return {"id": rec["id"], "created_at": rec["created_at"]} if isinstance(rec, dict) and rec.get("hash") else None

    def verify_override(self, code: str) -> bool:
        """True only for the configured code. False for anything while none is configured, and for empty input."""
        with self._lock:
            rec = self._data.get("override")
            rec = dict(rec) if isinstance(rec, dict) else None
        if not rec or not rec.get("hash") or not rec.get("salt") or not isinstance(code, str):
            return False
        if not code or len(code) > OVERRIDE_MAX_LEN:
            return False
        calc = self._override_digest(bytes.fromhex(rec["salt"]), code)
        return hmac.compare_digest(calc, rec["hash"])

    def clear_override(self) -> None:
        self.delete("override")

    # ---- permanent Eismeister link (issue #66) ---------------------------
    # One reusable secret in a bookmark for the Eismeister's computer (/e/<token>). Like the override code: only a keyed
    # SHA-256 (HMAC, fresh random salt) is stored, the plain token leaves the server once, in the creation response.
    # It is a different secret, key and route than the override code and the API tokens, and opens one thing: an operator
    # device that shows the Eismeister page.
    def create_eismeister_link(self) -> tuple[dict, str]:
        """Create or replace the link token. Returns (public info, plain token). The old token stops working."""
        token = secrets.token_urlsafe(EISMEISTER_LINK_BYTES)
        salt = secrets.token_bytes(16)
        rec = {"id": secrets.token_hex(4), "salt": salt.hex(), "hash": self._override_digest(salt, token),
               "created_at": int(time.time())}
        self.set("eismeister_link", rec)
        return {"id": rec["id"], "created_at": rec["created_at"]}, token

    def eismeister_link_info(self) -> dict | None:
        """{id, created_at} of the configured link, None when there is none. Never the hash."""
        rec = self.get("eismeister_link")
        return {"id": rec["id"], "created_at": rec["created_at"]} if isinstance(rec, dict) and rec.get("hash") else None

    def _current_eismeister_id(self) -> str | None:
        """The id of the stored link, None when there is none. Caller holds the lock."""
        rec = self._data.get("eismeister_link")
        return rec.get("id") if isinstance(rec, dict) and rec.get("hash") else None

    def verify_eismeister_link(self, token: str) -> bool:
        return self.match_eismeister_link(token) is not None

    def match_eismeister_link(self, token: str) -> str | None:
        """The id of the link when ``token`` is the configured token, else None (also while none is configured, and for
        empty or over-long input)."""
        with self._lock:
            rec = self._data.get("eismeister_link")
            rec = dict(rec) if isinstance(rec, dict) else None
        if not rec or not rec.get("hash") or not rec.get("salt") or not isinstance(token, str):
            return None
        if not token or len(token) > OVERRIDE_MAX_LEN:
            return None
        calc = self._override_digest(bytes.fromhex(rec["salt"]), token)
        return rec["id"] if hmac.compare_digest(calc, rec["hash"]) else None

    def clear_eismeister_link(self) -> int:
        """Remove the link and revoke every device it paired. Returns how many devices were revoked."""
        self.delete("eismeister_link")
        return self.revoke_devices(via="eismeister")


LAST_MINUTE_INTERVAL_MS = 55   # default send interval of the last-minute clock (#259): varying hundredths on the board


def last_minute_interval_s(ms: object) -> float:
    """The config value "last_minute_interval_ms" as seconds for the engine, 50..100 ms, default 55 (also for junk)."""
    try:
        v = int(ms) if ms is not None and not isinstance(ms, bool) else LAST_MINUTE_INTERVAL_MS
    except (TypeError, ValueError):
        v = LAST_MINUTE_INTERVAL_MS
    return min(100, max(50, v)) / 1000
