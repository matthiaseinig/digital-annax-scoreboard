"""The sound board in our own JSON schema (modelled on hockey-online's soundboard), rotation and import.

Schema ``stadionuhr-soundboard`` v1::

    {"format": "stadionuhr-soundboard", "v": 1, "updated_at": 0,
     "tiles":     [{"id", "label", "color", "icon", "sound_id", "start_ms", "end_ms", "fade_in_ms", "fade_out_ms",
                    "gain", "loop", "kind": "song|effect", "music_bed": "pause|duck|none", "stop_at_faceoff",
                    "origin": null | "playlist:<id>"}],
     "playlists": [{"id", "name", "tile_ids": [], "mode": "cycle|shuffle", "repeat": true,
                    "rank": 0..9999 (optional), "group": "spiel|eisdisco|weitere|eigene" (optional),
                    "order_set": true (optional: the operator chose shuffle or repeat)}],
     "events":    {"goal_home": {"playlist_id": null, "auto": true, "lead_id": null, "combo": "after|together",
                                 "gap_ms": 0}, ...}}

``lead_id`` (optional) is an effect tile that plays first when the event fires; the playlist's song follows: ``after``
= when the lead-in has ended, ``together`` = with it (the lead-in ducks the song), ``gap_ms`` (0..2000) = the pause
between the two. Boards from before these fields load with ``lead_id`` null, ``combo`` "after", ``gap_ms`` 0.

Everything read from a file or a request is checked and bounded; nothing here trusts its input.

``origin`` marks a tile the playlist editor created for a library sound ("playlist:<id>"): only such a tile may that
playlist's editor delete, and only once no playlist holds it. Every other tile (an admin's, an import's) is foreign and
is never deleted by a playlist edit, whatever its id looks like. Boards from before ``origin`` existed: a tile the old
Eisdisco editor made (id ``disco-`` plus the first 12 characters of its own sound id, optionally ``-<n>``) that only the
Eisdisco list holds counts as the Eisdisco list's own (``adopt_legacy``); anything else stays foreign.
"""

from __future__ import annotations

import json
import math
import random
import re
import time
from typing import Any, Callable

from .errors import SoundError

FORMAT = "stadionuhr-soundboard"
HOCKEY_FORMAT = "hockeyonline-soundboard"
# Issue #349: ``game_win`` (Sieg: the song of a home win), ``postgame`` (background music while the game is over) and
# ``pregame`` (background music before the first faceoff, played by hand) came after the others; ``game_end`` stays the
# song of every game end (a board that binds only it plays it as before), a win plays ``game_win`` instead when bound.
EVENTS = ("goal_home", "goal_guest", "penalty_home", "penalty_guest", "timeout_home", "timeout_guest",
          "period_start", "period_end", "game_end", "intermission", "stoppage", "game_win", "postgame", "pregame")
NEW_EVENTS_349 = ("game_win", "postgame", "pregame")      # a saved board without them is from before issue #349
COMBOS = ("after", "together")
MAX_GAP_MS = 2000
AUTO_DEFAULT = {"goal_home", "goal_guest", "penalty_home", "penalty_guest", "period_end", "game_win", "postgame"}
# The lists of these events shuffle and repeat unless the operator chose their order (issue #349, AC6): ``order_set``
# on a playlist marks the operator's own choice of shuffle or repeat.
SHUFFLE_DEFAULT = ("intermission", "stoppage", "pregame", "postgame")
COLORS = ("red", "orange", "yellow", "green", "teal", "blue", "indigo", "purple", "pink", "grey")
ICONS = ("horn", "megaphone", "music", "goal", "penalty", "timeout", "goalie", "period")
# 1000 tiles: one song in several playlists needs one tile per playlist (each with its own start point); the owner's
# music plan is about 550 entries. 100 playlists: 20 for trainers, the 16 of the music sync, the app's own lists and at least
# 20 for the owner's hand-made ones. A playlist holds at most 500 of them (the Eisdisco list can carry every song).
# There is no cap on the entries of all playlists together (main never had one: a board it accepted must load): the 2 MB board
# size cap (checked on every write and restore) and the per-list cap bound the board.
MAX_TILES, MAX_PLAYLISTS, MAX_PLAYLIST_TILES = 1000, 100, 500
MAX_LABEL = 60
MAX_FADE_MS = 10_000
MAX_SOUND_MS = 3 * 60 * 60 * 1000
MAX_BOARD_BYTES = 2 * 1024 * 1024
MAX_JSON_DEPTH = 64          # a board is about 5 levels deep; deeper input is refused before json.loads recurses
DISCO_ID = "eisdisco"        # the playlist of the Eisdisco page (its own list, no event is bound to it)
DISCO_NAME = "Eisdisco"
FREE_ID = "freierlauf"       # the playlist of the Freier Lauf page (its own list, no event is bound to it)
FREE_NAME = "Freier Lauf"
FIGURE_ID = "eiskunstlauf"   # the playlist of the Eiskunstlauf page (its own list, no event is bound to it)
FIGURE_NAME = "Eiskunstlauf"
TRAINING_ID = "training"     # the playlist of the Training page (its own list, no event is bound to it; issue #29)
TRAINING_NAME = "Training"
OWN_LISTS = {DISCO_ID: DISCO_NAME, FREE_ID: FREE_NAME, FIGURE_ID: FIGURE_NAME,
             TRAINING_ID: TRAINING_NAME}      # the lists the mode pages always offer (empty until first edited)
MAX_DISCO_TRACKS = MAX_PLAYLIST_TILES
# The order the pickers list the playlists in (issue #179): ``rank`` (the place in the music sync's settings file) and ``group``
# (its ``gruppe``) per playlist, both optional; a list without them is the owner's own and comes last, alphabetically.
GROUPS = ("spiel", "eisdisco", "weitere", "eigene")
MAX_RANK = 9999
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
ORIGIN_PREFIX = "playlist:"


MAX_SYNC_SOUNDS = 1000        # the library's file cap (library.MAX_LIBRARY_FILES)
MAX_SYNC_RECORD_BYTES = 256 * 1024


def empty_sync_record() -> dict:
    return {"v": 1, "tiles": [], "playlists": [], "sounds": []}


def normalize_sync_record(raw: Any) -> dict:
    """The ownership record of the music sync (``stadionuhr-api music sync``): the ids of the tiles, playlists and library
    sounds the sync created and may therefore change or remove, never a guess from a name or id prefix, and the optional
    ``lease`` (``{id, expires}``, device time) of the sync that runs now. Ids that do not have the form of their kind are
    refused (422 ``bad_record``); duplicates and unknown fields are dropped."""
    def bad(what: str) -> SoundError:
        return SoundError("bad_record", f"Ungültiger Abgleich-Eintrag: {what}", 422)
    if not isinstance(raw, dict) or raw.get("v", 1) != 1:
        raise bad("Format")
    out = empty_sync_record()
    lease = raw.get("lease")
    if isinstance(lease, dict) and isinstance(lease.get("id"), str) and re.fullmatch(r"[0-9a-f]{32}", lease["id"]) \
            and isinstance(lease.get("expires"), (int, float)) and not isinstance(lease["expires"], bool) \
            and math.isfinite(lease["expires"]):
        out["lease"] = {"id": lease["id"], "expires": float(lease["expires"])}   # one sync at a time (service.py)
    for key, cap, ok in (("tiles", MAX_TILES, lambda i: bool(ID_RE.match(i))), ("playlists", MAX_PLAYLISTS, lambda i: bool(ID_RE.match(i))),
                         ("sounds", MAX_SYNC_SOUNDS, lambda i: bool(re.fullmatch(r"[0-9a-f]{32}", i)))):
        items = raw.get(key, [])
        if not isinstance(items, list) or len(items) > cap or not all(isinstance(i, str) and ok(i) for i in items):
            raise bad(key)
        out[key] = list(dict.fromkeys(items))
    return out


def origin_of(pid: str) -> str:
    return ORIGIN_PREFIX + pid


def event_binding(playlist_id: str | None, auto: bool, lead_id: str | None = None, combo: str = "after",
                  gap_ms: int = 0, youth_playlist_id: str | None = None) -> dict:
    """``youth_playlist_id`` (issue #425): the list this event plays in a youth game instead of ``playlist_id``. Without one,
    or with a list that has no playable song, the event plays ``playlist_id``. The key is only there when a list is set,
    so a board without youth lists is the same file as before."""
    b = {"playlist_id": playlist_id, "auto": auto, "lead_id": lead_id, "combo": combo, "gap_ms": gap_ms}
    if youth_playlist_id is not None:
        b["youth_playlist_id"] = youth_playlist_id
    return b


def default_board() -> dict:
    return {"format": FORMAT, "v": 1, "updated_at": 0, "tiles": [], "playlists": [],
            "events": {e: event_binding(None, e in AUTO_DEFAULT) for e in EVENTS}}


def parse_json(raw: str | bytes, max_depth: int = MAX_JSON_DEPTH) -> Any:
    """Parse untrusted JSON (a board, an import body) in linear time: the C-accelerated ``json.loads`` (its recursion
    guard turns absurd nesting into RecursionError), then an iterative walk that refuses more than ``max_depth`` levels.
    Every failure is a SoundError 422 ``bad_board`` (never a 500, never a regex that backtracks). Runs in the sound
    process only: the server never parses board JSON."""
    try:
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
        obj = json.loads(text.lstrip("\ufeff"))
    except (ValueError, RecursionError, MemoryError) as e:
        raise SoundError("bad_board", "Keine gültige JSON-Datei.", 422) from e
    if json_depth(obj) > max_depth:
        raise SoundError("bad_board", "Keine gültige JSON-Datei (zu tief verschachtelt).", 422)
    return obj


def json_depth(obj: Any) -> int:
    """How deeply lists and objects nest in a parsed JSON value; iterative (no recursion), linear in its size."""
    deepest, stack = 0, [(obj, 1)]
    while stack:
        v, d = stack.pop()
        if isinstance(v, dict):
            v = v.values()
        elif not isinstance(v, list):
            continue
        deepest = max(deepest, d)
        stack.extend((x, d + 1) for x in v if isinstance(x, (dict, list)))
    return deepest


def _bad(msg: str) -> SoundError:
    return SoundError("bad_board", f"Ungültiges Soundboard: {msg}", 422)


def _int(v: Any, lo: int, hi: int, default: int, what: str) -> int:
    if v is None:
        return default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise _bad(what)
    return int(max(lo, min(hi, v)))


def _tile(raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise _bad("Kachel")
    tid = raw.get("id")
    if not isinstance(tid, str) or not ID_RE.match(tid):
        raise _bad("Kachel-ID")
    kind = raw.get("kind", "song")
    bed = raw.get("music_bed", "pause")
    if kind not in ("song", "effect") or bed not in ("pause", "duck", "none"):
        raise _bad(f"Kachel {tid}: kind oder music_bed")
    color = raw.get("color", "grey")
    icon = raw.get("icon")
    sound_id = raw.get("sound_id")
    if sound_id is not None and not (isinstance(sound_id, str) and re.fullmatch(r"[0-9a-f]{32}", sound_id)):
        raise _bad(f"Kachel {tid}: sound_id")
    end = raw.get("end_ms")
    gain = raw.get("gain", 1.0)
    if isinstance(gain, bool) or not isinstance(gain, (int, float)) or gain != gain:
        raise _bad(f"Kachel {tid}: gain")
    label = raw.get("label", "")
    if not isinstance(label, str):
        raise _bad(f"Kachel {tid}: label")
    origin = raw.get("origin")
    if origin is not None and not (isinstance(origin, str) and origin.startswith(ORIGIN_PREFIX)
                                   and ID_RE.match(origin[len(ORIGIN_PREFIX):])):
        raise _bad(f"Kachel {tid}: origin")
    return {
        "id": tid, "label": label.strip()[:MAX_LABEL], "color": color if color in COLORS else "grey",
        "icon": icon if icon in ICONS else None, "sound_id": sound_id,
        "start_ms": _int(raw.get("start_ms"), 0, MAX_SOUND_MS, 0, "start_ms"),
        "end_ms": None if end is None else _int(end, 0, MAX_SOUND_MS, 0, "end_ms"),
        "fade_in_ms": _int(raw.get("fade_in_ms"), 0, MAX_FADE_MS, 0, "fade_in_ms"),
        "fade_out_ms": _int(raw.get("fade_out_ms"), 0, MAX_FADE_MS, 0, "fade_out_ms"),
        "gain": round(max(0.0, min(1.0, float(gain))), 3),
        "loop": raw.get("loop") is True, "kind": kind, "music_bed": bed,
        "stop_at_faceoff": raw.get("stop_at_faceoff") is True, "origin": origin,
    }


_LEGACY_DISCO_TILE = re.compile(r"disco-([0-9a-f]{12})(?:-\d{1,4})?")


def adopt_legacy(raw_tiles: list, tiles: list[dict], lists: list[dict]) -> None:
    """Migration (in place): a tile without an ``origin`` field that the old Eisdisco editor made and that only the
    Eisdisco list holds becomes the Eisdisco list's own. A tile another list also holds, or one whose id does not have
    the old editor's form for its own sound, stays foreign (never deleted by a playlist edit)."""
    holders: dict[str, set[str]] = {}
    for p in lists:
        for i in p["tile_ids"]:
            holders.setdefault(i, set()).add(p["id"])
    for raw, t in zip(raw_tiles, tiles):
        if "origin" in raw or t["origin"] is not None or not t["sound_id"]:
            continue
        m = _LEGACY_DISCO_TILE.fullmatch(t["id"])
        if m and m.group(1) == t["sound_id"][:12] and holders.get(t["id"]) == {DISCO_ID}:
            t["origin"] = origin_of(DISCO_ID)


def normalize_board(raw: Any, now: int | None = None, cleared: list[str] | None = None,
                    leads_cleared: list[str] | None = None) -> dict:
    """The checked board (numbers clamped, unknown fields dropped, dangling references refused) or SoundError.
    ``cleared`` (optional) collects the events whose binding to the Eisdisco list was dropped (an old board).
    ``leads_cleared`` (optional) collects the events whose lead-in tile is no longer an effect: the reference is dropped
    instead of refused (a tile that does not exist at all is still refused)."""
    if not isinstance(raw, dict):
        raise _bad("kein Objekt")
    if raw.get("format", FORMAT) != FORMAT or raw.get("v", 1) != 1:
        raise _bad("Format oder Version")
    tiles_raw, lists_raw = raw.get("tiles", []), raw.get("playlists", [])
    if not isinstance(tiles_raw, list) or not isinstance(lists_raw, list):
        raise _bad("tiles/playlists")
    if len(tiles_raw) > MAX_TILES or len(lists_raw) > MAX_PLAYLISTS:
        raise _bad("zu viele Kacheln oder Playlists")
    tiles = [_tile(t) for t in tiles_raw]
    ids = {t["id"] for t in tiles}
    if len(ids) != len(tiles):
        raise _bad("doppelte Kachel-ID")
    lists = []
    for p in lists_raw:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not ID_RE.match(p["id"]):
            raise _bad("Playlist-ID")
        tile_ids = p.get("tile_ids", [])
        if not isinstance(tile_ids, list) or len(tile_ids) > MAX_PLAYLIST_TILES or not all(isinstance(i, str) and i in ids for i in tile_ids):
            raise _bad(f"Playlist {p['id']}: tile_ids")
        mode = p.get("mode", "cycle")
        if mode not in ("cycle", "shuffle"):
            raise _bad(f"Playlist {p['id']}: mode")
        name = p.get("name", "")
        entry = {"id": p["id"], "name": name.strip()[:MAX_LABEL] if isinstance(name, str) else "",
                 "tile_ids": list(tile_ids), "mode": mode, "repeat": p.get("repeat", True) is not False}
        rank, group = p.get("rank"), p.get("group")
        if isinstance(rank, int) and not isinstance(rank, bool) and 0 <= rank <= MAX_RANK:
            entry["rank"] = rank
        if isinstance(group, str) and group in GROUPS:
            entry["group"] = group
        if p.get("order_set") is True:
            entry["order_set"] = True
        lists.append(entry)
    if len({p["id"] for p in lists}) != len(lists):
        raise _bad("doppelte Playlist-ID")
    events = default_board()["events"]
    list_ids = {p["id"] for p in lists}
    tile_by_id = {t["id"]: t for t in tiles}
    ev_raw = raw.get("events", {})
    if not isinstance(ev_raw, dict):
        raise _bad("events")
    for name, b in ev_raw.items():
        if name not in EVENTS:
            raise _bad(f"unbekanntes Ereignis {name}")
        if not isinstance(b, dict):
            raise _bad(f"Ereignis {name}")
        pid = b.get("playlist_id")
        if pid is not None and pid not in list_ids:
            raise _bad(f"Ereignis {name}: playlist_id")
        if pid in OWN_LISTS:    # the Eisdisco, Freier Lauf, Eiskunstlauf and Training lists belong to no game event (operators edit them freely)
            if cleared is not None and pid == DISCO_ID:
                cleared.append(name)
            pid = None
        yid = b.get("youth_playlist_id")     # absent in a board from before issue #425
        if yid is not None and (not isinstance(yid, str) or yid not in list_ids):
            raise _bad(f"Ereignis {name}: youth_playlist_id")
        if yid in OWN_LISTS:
            yid = None
        lead = b.get("lead_id")
        if lead is not None:
            t = tile_by_id.get(lead) if isinstance(lead, str) else None
            if t is not None and t["kind"] != "effect" and leads_cleared is not None:
                leads_cleared.append(name)
                lead = None
            elif t is None or t["kind"] != "effect":
                raise _bad(f"Ereignis {name}: lead_id (eine Effekt-Kachel)")
        combo = b.get("combo", "after")
        if combo not in COMBOS:
            raise _bad(f"Ereignis {name}: combo")
        events[name] = event_binding(pid, b.get("auto", name in AUTO_DEFAULT) is True, lead, combo,
                                     _int(b.get("gap_ms"), 0, MAX_GAP_MS, 0, "gap_ms"), yid)
    adopt_legacy(tiles_raw, tiles, lists)
    return {"format": FORMAT, "v": 1, "updated_at": int(time.time()) if now is None else now,
            "tiles": tiles, "playlists": lists, "events": events}


def order_defaults(board: dict, events: tuple[str, ...] = SHUFFLE_DEFAULT) -> tuple[dict, list[str]]:
    """Issue #349 (AC6): the playlists bound to ``events`` (by default the background music: intermission, stoppage,
    pregame, postgame) shuffle and repeat unless the operator chose their order (``order_set``). Returns the board (a
    new dict when something changed) and the ids of the lists it changed."""
    bound = {i for e, b in board["events"].items() if e in events for i in (b.get("playlist_id"), b.get("youth_playlist_id")) if i}
    changed = [p["id"] for p in board["playlists"] if p["id"] in bound and not p.get("order_set")
               and (p["mode"] != "shuffle" or p.get("repeat", True) is not True)]
    if not changed:
        return board, []
    lists = [{**p, "mode": "shuffle", "repeat": True} if p["id"] in changed else p for p in board["playlists"]]
    return {**board, "playlists": lists}, changed


def from_before_349(raw: Any) -> bool:
    """A board saved before issue #349: its events lack the new ones (every later save writes all of them)."""
    ev = raw.get("events") if isinstance(raw, dict) else None
    return isinstance(ev, dict) and not any(e in ev for e in NEW_EVENTS_349)


def check_offsets(board: dict, previous: dict | None, duration_ms: Callable[[str], int | None]) -> None:
    """Strict check for what an operator saves: a tile's start second lies inside its sound (0 up to its length) and its
    end second behind the start and not behind the length. Only tiles that are new or whose sound, start or end changed
    are checked, so an old board with an odd tile stays editable. ``duration_ms`` is None/0 for an unknown length."""
    old = {t["id"]: t for t in (previous or {}).get("tiles", [])}
    for t in board["tiles"]:
        o = old.get(t["id"])
        if o and (o["sound_id"], o["start_ms"], o["end_ms"]) == (t["sound_id"], t["start_ms"], t["end_ms"]):
            continue
        dur = duration_ms(t["sound_id"]) if t["sound_id"] else None
        end = t["end_ms"]
        if (dur and t["start_ms"] >= dur) or (end is not None and end <= t["start_ms"]) or (dur and end is not None and end > dur):
            raise SoundError("bad_offset", f"Kachel {t['label'] or t['id']}: Start und Ende müssen innerhalb des Sounds liegen "
                             "(Start vor Ende, beides höchstens so lang wie der Sound).", 422, tile_id=t["id"])


def sound_usages(board: dict, sound_id: str) -> list[dict]:
    return [{"tile_id": t["id"], "label": t["label"]} for t in board["tiles"] if t["sound_id"] == sound_id]


class Rotation:
    """Where each playlist continues, kept per playlist and persisted (tile ids, so an edited playlist keeps its place).

    cycle: the next tile in order, wrapping. shuffle: random, none twice until every tile has played (and the first
    of a new round is never the last of the previous one).
    """

    def __init__(self, state: dict | None = None, save: Callable[[dict], None] | None = None,
                 rng: random.Random | None = None):
        self.state: dict[str, dict] = state if isinstance(state, dict) else {}
        self._save, self.rng = save, rng or random.Random()

    def next_tile(self, playlist: dict, only: set[str] | None = None) -> str | None:
        """The next tile; ``only`` (a repeat-off pass: the tracks it has not played yet) limits the choice to those
        (cycle: the next of them in order; shuffle: a random one of them, preferring the round's unplayed ones)."""
        order = playlist["tile_ids"]
        allowed = order if only is None else [t for t in order if t in only]
        if not allowed:
            return None
        st = self.state.setdefault(playlist["id"], {})
        if playlist["mode"] == "shuffle":
            played = [t for t in st.get("played", []) if t in order]
            left = [t for t in allowed if t not in played]
            if not left:
                last = played[-1] if played else None
                if only is None:
                    played = []
                left = [t for t in allowed if t != last] or list(allowed)
            pick = self.rng.choice(left)
            st["played"] = [t for t in played if t != pick] + [pick]
            st.pop("next", None)
        else:
            start = st.get("next") if st.get("next") in order else order[0]
            i = order.index(start)
            pick = next(t for t in order[i:] + order[:i] if t in allowed)
            st["next"] = order[(order.index(pick) + 1) % len(order)]
            st.pop("played", None)
        if self._save:
            self._save(self.state)
        return pick

    def continue_after(self, playlist: dict, tile_id: str) -> None:
        """Prev went back to ``tile_id``: in cycle mode the list goes on after it."""
        order = playlist["tile_ids"]
        if tile_id in order and playlist.get("mode") != "shuffle":
            self.state.setdefault(playlist["id"], {})["next"] = order[(order.index(tile_id) + 1) % len(order)]

    def mark_played(self, playlist: dict, tile_id: str) -> None:
        """The operator picked ``tile_id`` by hand: it counts as played (shuffle: in the round's history, so it does not come
        again before the others; cycle: the list goes on after it)."""
        order = playlist["tile_ids"]
        if tile_id not in order:
            return
        if playlist.get("mode") == "shuffle":
            st = self.state.setdefault(playlist["id"], {})
            st["played"] = [t for t in st.get("played", []) if t in order and t != tile_id] + [tile_id]
            st.pop("next", None)
            if self._save:
                self._save(self.state)
        else:
            self.continue_after(playlist, tile_id)
            if self._save:
                self._save(self.state)

    def forget(self, live_ids: set[str]) -> None:
        for k in [k for k in self.state if k not in live_ids]:
            del self.state[k]


# ---- import of a hockey-online export -----------------------------------------------------------------------------

LOOK_COLOR = {"goal": "red", "penalty": "orange", "timeout": "blue", "goalie": "teal", "period": "indigo",
              "teamA": "blue", "teamB": "orange"}
LOOK_ICON = {"goal": "goal", "penalty": "penalty", "timeout": "timeout", "goalie": "goalie", "period": "period"}
CHAIN_EVENT = {"goal": "goal", "penalty": "penalty", "timeout": "timeout"}
PRESET_EVENT = {"periodStart": "period_start", "periodEnd": "period_end", "intermission": "intermission"}


def _n(v: Any, default: int = 0) -> int:
    """A whole number from the export; NaN and infinity (JSON 1e999) are not numbers here (normalize_board clamps)."""
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else default


def _slug(text: str, used: set[str], fallback: str) -> str:
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", text).strip("-")[:48] or fallback
    out, n = base, 2
    while out in used:
        out, n = f"{base}-{n}", n + 1
    used.add(out)
    return out


def import_hockey(raw: Any, find_sound: Callable[[str], dict | None]) -> tuple[dict, dict]:
    """A hockey-online board export (format ``hockeyonline-soundboard``, board v1, v2 or v3) as our board plus a report.

    The export carries no sound files and no file names (the files stay in the browser), so a sound is matched to the
    library by name: the first of ``track.fileName``, ``track.name``, the tile label, the sound id that equals an
    original file name of a library entry. Playlist songs (Spotify links in hockey-online) become tiles named
    "Artist - Title", matched the same way. Returns (board, report); the board is NOT saved here.
    """
    if isinstance(raw, str):
        if len(raw.encode()) > MAX_BOARD_BYTES:
            raise SoundError("too_large", "Datei zu groß.", 413)
        raw = parse_json(raw)
    if isinstance(raw, dict) and raw.get("format") == HOCKEY_FORMAT:
        raw = raw.get("board")
    if not isinstance(raw, dict) or raw.get("v") not in (1, 2, 3) or not isinstance(raw.get("tiles"), dict):
        raise SoundError("bad_board", "Kein Soundboard von hockey-online (Version 1 bis 3).", 422)
    report: dict = {"source_version": raw["v"], "matched": [], "unmatched": [], "dropped": [], "notes": []}
    used_tiles: set[str] = set()
    tiles: list[dict] = []
    tile_map: dict[str, str] = {}         # hockey tile id -> our tile id

    def match(candidates: list[str]) -> tuple[dict | None, str | None]:
        for c in candidates:
            if isinstance(c, str) and c.strip():
                s = find_sound(c)
                if s:
                    return s, c
        return None, None

    def add_tile(src_id: str, label: str, t: dict, sound: dict | None) -> str:
        tid = _slug(src_id, used_tiles, "tile")
        look = t.get("look", t.get("color"))
        tiles.append({
            "id": tid, "label": label, "color": look if look in COLORS else LOOK_COLOR.get(look, "grey"),
            "icon": t.get("icon") if t.get("icon") in ICONS else (LOOK_ICON.get(look) if t.get("icon") == "situation" else None),
            "sound_id": sound["id"] if sound else None, "start_ms": _n(t.get("startMs")),
            "end_ms": t["endMs"] if isinstance(t.get("endMs"), (int, float)) and not isinstance(t.get("endMs"), bool) else None,
            "fade_in_ms": _n(t.get("fadeInMs")), "fade_out_ms": _n(t.get("fadeOutMs")),
            "gain": t.get("gain", 1.0) if isinstance(t.get("gain"), (int, float)) and not isinstance(t.get("gain"), bool) else 1.0,
            "loop": t.get("loop") is True, "kind": "effect" if t.get("kind") == "effect" else "song",
            "music_bed": t.get("musicBed") if t.get("musicBed") in ("pause", "duck", "none") else "pause",
            "stop_at_faceoff": t.get("stopAtFaceoff") is True,
        })
        return tid

    for key, t in raw["tiles"].items():
        if not isinstance(t, dict) or len(tiles) >= MAX_TILES:
            report["dropped"].append({"tile": str(key)[:60], "reason": "unreadable_or_limit"})
            continue
        if t.get("hidden") is True:
            report["dropped"].append({"tile": str(t.get("label") or key)[:60], "reason": "hidden"})
            continue
        track = t.get("track") if isinstance(t.get("track"), dict) else {}
        label = str(t.get("label") or t.get("preset") or key)[:MAX_LABEL]
        sound, by = None, None
        if track.get("kind") == "builtin":
            report["unmatched"].append({"tile": label, "reason": "builtin_horn"})
        elif t.get("playlistId"):
            pass   # the tile plays a playlist of songs, which come over as tiles of their own
        elif track.get("soundId") is None:
            report["unmatched"].append({"tile": label, "reason": "no_sound"})
        else:
            sound, by = match([track.get("fileName"), track.get("name"), t.get("label"), track.get("soundId")])
            if sound:
                report["matched"].append({"tile": label, "sound": sound["name"], "by": by})
            else:
                report["unmatched"].append({"tile": label, "reason": "no_match"})
        if t.get("steps") or t.get("then"):
            report["notes"].append(f"Kachel '{label}': Folge-Kachel (steps/then) wird nicht übernommen.")
        tile_map[str(key)] = add_tile(str(key), label, t, sound)

    lists: list[dict] = []
    used_lists: set[str] = set()
    list_map: dict[str, str] = {}         # hockey playlist id -> our playlist id
    raw_lists = raw.get("playlists") if isinstance(raw.get("playlists"), dict) else {}
    for pid, p in raw_lists.items():
        if not isinstance(p, dict) or len(lists) >= MAX_PLAYLISTS:
            continue
        songs = [s for s in p.get("songs", []) if isinstance(s, dict) and s.get("enabled", True) is not False] \
            if isinstance(p.get("songs"), list) else []
        if not songs:
            continue
        tids = []
        for s in songs[:MAX_PLAYLIST_TILES]:
            if len(tiles) >= MAX_TILES:
                report["dropped"].append({"tile": "Songs der Playlist " + str(p.get("name") or pid), "reason": "limit"})
                break
            title = str(s.get("title") or "")[:MAX_LABEL]
            artist = str(s.get("artist") or "")[:MAX_LABEL]
            label = (f"{artist} - {title}" if artist and title else title or artist or "Song")[:MAX_LABEL]
            sound, by = match([f"{artist} - {title}", title])
            if sound:
                report["matched"].append({"tile": label, "sound": sound["name"], "by": by})
            else:
                report["unmatched"].append({"tile": label, "reason": "no_match"})
            tids.append(add_tile(f"{pid}-{s.get('id') or title}", label,
                                 {"startMs": s.get("startMs"), "endMs": s.get("endMs"), "kind": "song", "musicBed": "pause",
                                  "stopAtFaceoff": True, "fadeOutMs": 1500, "look": "grey"}, sound))
        name = str(p.get("name") or ("Hauptmusik" if pid == "main" else pid))[:MAX_LABEL]
        our = _slug(str(pid), used_lists, "list")
        list_map[str(pid)] = our
        lists.append({"id": our, "name": name, "tile_ids": tids, "mode": "shuffle" if p.get("shuffle") is True else "cycle"})
        if p.get("loop") is False:
            report["notes"].append(f"Playlist '{name}': 'nicht wiederholen' gibt es hier nicht, sie läuft im Kreis.")

    board = default_board()

    def single(label: str, tid: str) -> str:
        our = _slug("pl-" + tid, used_lists, "list")
        lists.append({"id": our, "name": label, "tile_ids": [tid], "mode": "cycle"})
        return our

    def bind(event: str, src_tile: Any) -> None:
        t = raw["tiles"].get(src_tile) if isinstance(src_tile, str) else None
        if not isinstance(t, dict) or src_tile not in tile_map or board["events"][event]["playlist_id"]:
            return
        pl = list_map.get(str(t.get("playlistId"))) if t.get("playlistId") else None
        board["events"][event]["playlist_id"] = pl or single(str(t.get("label") or src_tile)[:MAX_LABEL], tile_map[src_tile])

    chains = raw.get("chains") if isinstance(raw.get("chains"), dict) else {}
    for side, team in (("A", "home"), ("B", "guest")):
        ch = chains.get(side) if isinstance(chains.get(side), dict) else {}
        for slot, ev in CHAIN_EVENT.items():
            bind(f"{ev}_{team}", ch.get(slot))
    for key, t in raw["tiles"].items():
        if isinstance(t, dict) and t.get("preset") in PRESET_EVENT:
            bind(PRESET_EVENT[t["preset"]], key)
    main = list_map.get("main")
    if main and not board["events"]["stoppage"]["playlist_id"]:
        report["notes"].append("Die Hauptmusik wurde als Playlist übernommen, aber keinem Ereignis zugeordnet.")
    board["tiles"], board["playlists"] = tiles, lists
    board = normalize_board(board)
    report["counts"] = {"tiles": len(board["tiles"]), "playlists": len(board["playlists"]),
                        "bound_events": sum(1 for b in board["events"].values() if b["playlist_id"])}
    return board, report
