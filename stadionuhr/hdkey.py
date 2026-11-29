"""The hockeydata API key: a write-only secret set in Admin > System.

Precedence, read on every use (a change takes effect at once, no restart):
  1. the key set in Admin: config.json section ``hd_key`` (a backup secret, backup.SECRET_TOP);
  2. the environment variable ``STADIONUHR_HD_KEY``;
  3. the key built into the code (``hdindex.HOCKEYDATA_API_KEY``).
``create_app(hd_key=...)`` (tests) replaces 2 and 3, never 1.

An older config.json or backup may carry the key under the old name ``hockeydata_key``: config.py moves it to
``hd_key`` on load, backup.py on restore, and ``stored`` reads it as a fallback. ``set_key`` always drops the old name.

Never returned, never logged: the status names only the source ("admin", "env", "builtin" or None) and, for a key of at
least ``HINT_MIN`` characters, its last 4 characters.
"""
from __future__ import annotations

import os
import re
from typing import NamedTuple

from . import hdindex

SECTION = "hd_key"
LEGACY = "hockeydata_key"
ENV = "STADIONUHR_HD_KEY"
KEY_RE = r"^[\x21-\x7e]{8,128}$"       # printable ASCII without spaces (backup.py validates the same pattern)
HINT_MIN = 12                           # a shorter key shows no last 4 characters (they would be a third of it or more)
_KEY = re.compile(KEY_RE)


class Resolved(NamedTuple):
    key: str
    source: str | None      # "admin" | "env" | "builtin" | None (no key at all)


def valid(key: object) -> bool:
    return isinstance(key, str) and _KEY.fullmatch(key) is not None


def stored(config) -> str | None:
    """The key set in Admin, or None. A stored value of the wrong shape counts as unset."""
    for name in (SECTION, LEGACY):
        v = config.get(name)
        if valid(v):
            return v
    return None


def resolve(config, override: str | None = None) -> Resolved:
    admin = stored(config) if config is not None else None
    if admin:
        return Resolved(admin, "admin")
    if override is not None:
        return Resolved(override, "builtin" if override else None)
    env = os.environ.get(ENV) or ""
    if env:
        return Resolved(env, "env")
    builtin = hdindex.HOCKEYDATA_API_KEY or ""     # read at call time: the module constant may be patched (tests)
    return Resolved(builtin, "builtin" if builtin else None)


def set_key(config, key: str | None) -> bool:
    """Stores ``key`` (``None`` or ``""`` removes it). True when config.json changed. ``key`` must be ``valid``."""
    if key and not valid(key):
        raise ValueError("invalid key")          # never the key itself in the message
    changed = []

    def apply(cur: dict) -> dict:
        out = {k: v for k, v in cur.items() if k != LEGACY}
        if key:
            out[SECTION] = key
        else:
            out.pop(SECTION, None)
        changed.append(out != cur)
        return out
    if config.get(SECTION) == (key or None) and config.get(LEGACY) is None:
        return False
    config.replace_all(apply)
    return changed[0]


def hint(key: str) -> str | None:
    return key[-4:] if len(key) >= HINT_MIN else None


def status(config, override: str | None = None) -> dict:
    r = resolve(config, override)
    return {"source": r.source, "last4": hint(r.key) if r.key else None}
