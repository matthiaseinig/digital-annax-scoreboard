"""Light settings, ``lights-settings.json`` in the data folder (own file, same reasoning as sound/settings.py).

The protocol has no secrets, so nothing here is sensitive (the Shelly password is not here: config.json, shelly.py). ``lights-owned.json`` keeps the Touch buttons the Pi
switched on, so they are switched off again after a restart or a reconnect (a toggle left on loops forever).
"""

from __future__ import annotations

import copy
import json
import logging
import threading
from pathlib import Path
from typing import Any

from ..config import atomic_write_json
from . import rules
from .driver import valid_host
from .shelly import DEFAULTS as SHELLY_DEFAULTS
from .shelly import clean_shelly

log = logging.getLogger(__name__)

FILE = "lights-settings.json"
OWNED_FILE = "lights-owned.json"
OPERATOR_KEYS = frozenset({"auto", "home_starts_left"})
ADMIN_KEYS = frozenset({"pc", "mapping", "times", "ot_side", "home_celebration", "home_goal_light",
                        "guest_goal_light", "presets", "scenes", "entrance", "shelly", "expected_show"})
MAX_SCENES = 12
# Einlauf buttons of the Licht page. ``match`` is the show button's name (found again by name while no uuid is
# picked); the typo duplicate "Warrios Call" of the show is deliberately not here.
DEFAULT_SCENES = ({"uuid": None, "label": "Intro", "match": "Intro"},
                  {"uuid": None, "label": "Valhalla Callin", "match": "Valhalla Callin"},
                  {"uuid": None, "label": "Warriors Call", "match": "Warriors Call"})
# The Einlauf of the pregame (server.py /api/pregame/entrance): hall light off (the Shelly, shelly.py), this song (a soundboard tile label or a
# library sound title), this scene (a label of ``scenes``, else a show button name).
DEFAULT_ENTRANCE = {"song": "Valhalla Calling", "scene": "Valhalla Callin", "hall_off": True}


def clean_entrance(raw: Any) -> dict:
    out = dict(DEFAULT_ENTRANCE)
    if isinstance(raw, dict):
        for k in ("song", "scene"):
            if isinstance(raw.get(k), str) and raw[k].strip():
                out[k] = raw[k].strip()[:80]
        if isinstance(raw.get("hall_off"), bool):
            out["hall_off"] = raw["hall_off"]
    return out


def defaults() -> dict:
    return {"pc": {"host": None, "name": None}, **rules.default_settings(), "mapping": {},
            "scenes": [dict(x) for x in DEFAULT_SCENES], "entrance": dict(DEFAULT_ENTRANCE),
            "shelly": dict(SHELLY_DEFAULTS)}


def clean_scenes(raw: Any) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not isinstance(x.get("label"), str) or not x["label"].strip():
            continue
        uuid = x.get("uuid") if isinstance(x.get("uuid"), str) and x.get("uuid") else None
        match = x.get("match") if isinstance(x.get("match"), str) and x.get("match") else None
        if uuid:
            if uuid in seen:
                continue
            seen.add(uuid)
        out.append({"uuid": uuid[:64] if uuid else None, "label": x["label"].strip()[:40], "match": match[:80] if match else None})
    return out[:MAX_SCENES]


def clean(raw: Any) -> dict:
    """Whatever the file holds, as a complete and valid settings dict (unknown keys dropped, bad values defaulted)."""
    out = defaults()
    if not isinstance(raw, dict):
        return out
    pc = raw.get("pc")
    if isinstance(pc, dict):
        host = pc.get("host")
        out["pc"] = {"host": host if isinstance(host, str) and valid_host(host) else None,
                     "name": str(pc["name"])[:32] if isinstance(pc.get("name"), str) else None}
    for k in ("auto", "home_starts_left", "home_celebration", "home_goal_light", "guest_goal_light"):
        if isinstance(raw.get(k), bool):
            out[k] = raw[k]
    if raw.get("ot_side") in ("last", "switch"):
        out["ot_side"] = raw["ot_side"]
    out["times"] = rules.clean_times(raw.get("times") or {})
    if isinstance(raw.get("presets"), dict):
        out["presets"] = {str(k)[:40]: v for k, v in raw["presets"].items() if isinstance(v, bool)}
    if isinstance(raw.get("scenes"), list):
        out["scenes"] = clean_scenes(raw["scenes"])
    out["expected_show"] = rules.clean_expected_show(raw.get("expected_show"))
    out["entrance"] = clean_entrance(raw.get("entrance"))
    out["shelly"] = clean_shelly(raw.get("shelly"))
    mapping = raw.get("mapping")
    if isinstance(mapping, dict):
        for role, m in mapping.items():
            if role in rules.ROLES and isinstance(m, dict) and isinstance(m.get("label"), str):
                uuid = m.get("uuid")
                out["mapping"][role] = {"uuid": uuid if isinstance(uuid, str) and uuid else None,
                                        "label": m["label"][:80]}
    return out


class LightSettings:
    """Thread safe; ``data_dir`` None keeps everything in memory (tests)."""

    def __init__(self, data_dir: str | Path | None):
        self.dir = Path(data_dir) if data_dir is not None else None
        self._mu = threading.Lock()
        self._data = clean(self._read(FILE))
        owned = self._read(OWNED_FILE)
        self._owned = [u for u in (owned.get("owned") if isinstance(owned, dict) else None) or []
                       if isinstance(u, str)][:32]

    def _read(self, name: str) -> Any:
        if self.dir is None:
            return None
        try:
            return json.loads((self.dir / name).read_text("utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, RecursionError) as e:
            log.warning("lights: %s not readable (%s), defaults used", name, e)
            return None

    def get(self) -> dict:
        with self._mu:
            return copy.deepcopy(self._data)

    def shelly_view(self) -> dict:
        """The Shelly settings only (host, gen, channel), for every state push (shelly.peek, on the event loop). Without
        the lock: ``_data`` is only ever replaced whole (``_store``), never changed in place, so this never waits behind
        a settings write and its file I/O."""
        return dict(self._data["shelly"])

    def update(self, patch: dict) -> dict:
        """Merge ``patch`` (top-level keys; ``times``, ``mapping``, ``presets``, ``entrance``, ``shelly``, ``expected_show`` and ``pc`` merge one level down),
        clean, write. Returns the new settings. A failed write raises OSError and changes nothing."""
        with self._mu:
            data = copy.deepcopy(self._data)
            for k, v in patch.items():
                if k in ("times", "pc", "presets", "entrance", "shelly", "expected_show") and isinstance(v, dict):
                    data[k] = {**(data.get(k) or {}), **v}
                elif k == "mapping" and isinstance(v, dict):
                    m = dict(data.get("mapping") or {})
                    for role, val in v.items():
                        if val is None:
                            m.pop(role, None)
                        else:
                            m[role] = val
                    data["mapping"] = m
                else:
                    data[k] = v
            return self._store(clean(data))

    def replace(self, raw: dict) -> dict:
        """The whole settings dict (restore, backup.py), cleaned like the file. Returns the new settings."""
        with self._mu:
            return self._store(clean(raw))

    def _store(self, new: dict) -> dict:
        """File first (temp file + os.replace), then memory, under the lock: a failed write raises and changes neither,
        so the Shelly password and these settings can be committed together (shelly.ShellyController.commit)."""
        if self.dir is not None:
            atomic_write_json(self.dir / FILE, new)
        self._data = new
        return copy.deepcopy(new)

    def owned(self) -> list[str]:
        with self._mu:
            return list(self._owned)

    def set_owned(self, owned: list[str]) -> None:
        with self._mu:
            if owned == self._owned:
                return
            self._owned = list(owned)
        if self.dir is not None:
            try:
                atomic_write_json(self.dir / OWNED_FILE, {"owned": list(owned)})
            except OSError as e:
                log.warning("lights: %s not written (%s)", OWNED_FILE, e)
