"""Which soundboard tile plays the pregame Einlauf song (server.py /api/pregame/entrance).

The admin names the song as text (default "Valhalla Calling"): a tile label first, else a library sound's title or file
name that a tile plays. Pure functions on the board and library views, no I/O.
"""

from __future__ import annotations

import re
from pathlib import PurePath


def norm(s: object) -> str:
    return re.sub(r"[^0-9a-z]+", "", str(s or "").lower())


def find_tile(board: dict, library: dict, wanted: str) -> dict | None:
    """The tile that plays ``wanted``: exact match of a tile label, then of a library sound's title or name, then a label
    that contains it. Songs before effects. None: nothing matches (or the matching sounds have no tile)."""
    want = norm(wanted)
    if not want:
        return None
    tiles = [t for t in board.get("tiles", []) if t.get("sound_id")]
    tiles.sort(key=lambda t: t.get("kind") == "effect")
    for t in tiles:
        if norm(t.get("label")) == want:
            return t
    ids = {s["id"] for s in library.get("sounds", [])
           if want in (norm(s.get("title")), norm(s.get("name")), norm(PurePath(str(s.get("name") or "")).stem))}
    for t in tiles:
        if t["sound_id"] in ids:
            return t
    for t in tiles:
        if want in norm(t.get("label")):
            return t
    return None
