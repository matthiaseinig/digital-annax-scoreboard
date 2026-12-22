"""``stadionuhr-api music sync <settings file> [--dry-run]``: put the owner's songs, playlists, start points and game events
on the device from one settings file (docs/API.md, "Music sync"). Standard library only (plus the board rules of
``sound/board.py``, which import nothing else).

What the sync owns is an explicit record on the device (GET and PUT /api/sound/sync-record): the ids of the tiles, playlists
and library sounds the sync made. Only recorded items are ever changed or removed, never a guess from a name or id prefix.
A device without a record owns nothing: items that match the settings exactly are adopted, everything else is the owner's
(the sync then takes another id). A song is recognised by the SHA-256 of its content (the library keeps it per sound), never
by its name, so a song the owner already uploaded by hand is reused (and stays the owner's) and an interrupted run goes on
where it stopped.

The settings file (JSON): ``ziel_lautheit`` (LUFS), ``listen`` [{name, spielstart, reihenfolge fest|zufall,
stopp_beim_bully}], ``ereignisse`` {event name: {liste, automatisch, verzoegerung_s (Unterbrechung only), nachwuchs_liste}},
``songs`` [{id, datei (relative to the folder above the settings file), titel, interpret, laenge_s, lautheit, spielstart_s,
ende_s, listen [names]}].
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable

from .sound.board import (COLORS, DISCO_ID, DISCO_NAME, FIGURE_ID, FIGURE_NAME, FREE_ID, FREE_NAME, GROUPS, ICONS, ID_RE, MAX_BOARD_BYTES, MAX_LABEL,
                          MAX_PLAYLIST_TILES, MAX_PLAYLISTS, MAX_TILES, OWN_LISTS, TRAINING_ID, TRAINING_NAME, normalize_board, origin_of)
from .sound.errors import SoundError

PREFIX = "ms-"                      # the first part of the ids and names the sync gives; ownership is the record, not this
EFFECTS_LIST = "Effekte"            # its songs become effect tiles (horns, sirens), not songs
FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,24}")
AUDIO_EXT = (".mp3", ".ogg", ".wav", ".m4a", ".flac")
# the device's limits (sound/library.py; copied so the client does not import the sound process: a test keeps them equal)
MAX_FILE_BYTES = 50 * 1024 * 1024
MIN_FREE_BYTES = 500 * 1024 * 1024
MAX_LIBRARY_FILES = 1000
HASH_STALL_S = 60.0                 # the device is reading the content hash of its old files: give up after this long without progress
POLL_S = 2.0
LEASE_TTL_S = 300                   # a sync holds the device's lease this long after its last write; every write refreshes it
FADE_OUT_MS = 1500                  # as the playlist editor makes its song tiles
EVENTS = {"Tor Heim": "goal_home", "Tor Gast": "goal_guest", "Strafe Heim": "penalty_home", "Strafe Gast": "penalty_guest",
          "Unterbrechung": "stoppage", "Pause": "intermission", "Auszeit Heim": "timeout_home",
          "Auszeit Gast": "timeout_guest", "Drittelbeginn": "period_start", "Drittelende": "period_end"}
NO_EVENT_YET = ("Spielende Sieg", "Spielende Niederlage")      # the board has no win or loss event yet (issue #167)
STOPPAGE_EVENT = "Unterbrechung"
EVENT_FIELDS = ("liste", "automatisch", "verzoegerung_s", "nachwuchs_liste")
LIST_FIELDS = ("name", "spielstart", "reihenfolge", "stopp_beim_bully")
EXIT_OK, EXIT_ERROR, EXIT_BAD_SETTINGS, EXIT_REFUSED = 0, 1, 2, 3


class SettingsError(Exception):
    """The settings file is not usable: every problem found, one message each (nothing was sent)."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


class Refused(Exception):
    """The device cannot take the change now (clock running, game on the board, no space, limit): nothing was changed."""


# ---- gain -----------------------------------------------------------------------------------------------------------
def gain_for(lufs: float | None, target: float | None) -> float:
    """The tile gain that brings a song of loudness ``lufs`` down to ``target`` LUFS; it can only lower the volume.

    The mixer hands ``gain * master * music * ducking`` to mpv as ``--volume``/``volume`` in percent, and mpv applies that
    value cubed (player/audio.c: ``gain = pow(volume / 100, 3)``). Every factor is therefore a position on a cubic scale:
    a wanted change of ``d`` dB (an amplitude of ``10 ** (d / 20)``) is a gain of ``10 ** (d / 60)``. A song at or below the
    target, or without a loudness, keeps 1.0."""
    if lufs is None or target is None or lufs <= target:
        return 1.0
    return round(10 ** ((target - lufs) / 60), 3)


# ---- reading and checking the settings file ---------------------------------------------------------------------------
def slug(text: str, limit: int = 24) -> str:
    """A short ASCII id part from a name (umlauts spelled out)."""
    t = text.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:limit].strip("-") or "x"


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _label(text: str) -> str:
    return "".join(c for c in text if c.isprintable()).strip()[:MAX_LABEL]


def load_settings(path: Path) -> dict:
    """The checked settings: ``{target, lists, songs, events, stoppage_delay_s, not_applied, notes}``. Raises SettingsError
    with every problem found (a missing file, a start behind the end, an unknown playlist, a duplicate id ...)."""
    path = Path(path)
    try:
        raw = json.loads(path.read_text("utf-8-sig"))
    except FileNotFoundError:
        raise SettingsError([f"settings file not found: {path}"]) from None
    except (OSError, UnicodeDecodeError) as e:
        raise SettingsError([f"settings file cannot be read: {path} ({e.__class__.__name__})"]) from None
    except (ValueError, RecursionError) as e:
        raise SettingsError([f"settings file is not valid JSON: {path} ({e})"]) from None
    if not isinstance(raw, dict):
        raise SettingsError(["settings file: a JSON object is expected"])
    problems: list[str] = []
    notes: list[str] = []
    target = raw.get("ziel_lautheit")
    if target is not None and not _num(target):
        problems.append("ziel_lautheit: a number (LUFS) is expected")
        target = None
    lists = _check_lists(raw.get("listen"), problems)
    songs = _check_songs(raw.get("songs"), lists, path.resolve().parent.parent, problems, notes)
    events, delay, not_applied = _check_events(raw.get("ereignisse"), lists, problems)
    if problems:
        raise SettingsError(problems)
    return {"target": target, "lists": lists, "songs": songs, "events": events, "stoppage_delay_s": delay,
            "not_applied": not_applied, "notes": notes}


def _check_lists(raw: Any, problems: list[str]) -> dict[str, dict]:
    if not isinstance(raw, list) or not raw:
        problems.append("listen: a non-empty list is expected")
        return {}
    out: dict[str, dict] = {}
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip():
            problems.append(f"listen #{i}: an object with a name is expected")
            continue
        name = item["name"].strip()
        if name in out:
            problems.append(f"listen: the playlist {name!r} is defined twice")
            continue
        if len(_label(name)) != len(name) or len(name) > MAX_LABEL:
            problems.append(f"listen {name!r}: the name must be printable and at most {MAX_LABEL} characters")
        order = item.get("reihenfolge", "fest")
        if order not in ("fest", "zufall"):
            problems.append(f"listen {name!r}: reihenfolge must be fest or zufall, not {order!r}")
        for key in ("spielstart", "stopp_beim_bully"):
            if not isinstance(item.get(key, False), bool):
                problems.append(f"listen {name!r}: {key} must be true or false")
        group = item.get("gruppe")
        if group is not None and (not isinstance(group, str) or group.strip().casefold() not in GROUPS):
            problems.append(f"listen {name!r}: gruppe must be one of Spiel, Eisdisco, Weitere, Eigene, not {group!r}")
            group = None
        out[name] = {"name": name, "spielstart": item.get("spielstart") is True,
                     "shuffle": order == "zufall", "stop_at_faceoff": item.get("stopp_beim_bully") is True,
                     "group": group.strip().casefold() if isinstance(group, str) else None}
    ids: dict[str, str] = {}
    rank = 0
    for name in out:
        if name == EFFECTS_LIST:
            continue
        out[name]["rank"] = rank                                # the place in the file: the pickers list the playlists in this order
        rank += 1
        pid = {DISCO_NAME: DISCO_ID, FREE_NAME: FREE_ID, FIGURE_NAME: FIGURE_ID, TRAINING_NAME: TRAINING_ID}.get(name) or PREFIX + slug(name)
        base, n = pid, 2
        while pid in ids.values():
            pid, n = f"{base}-{n}", n + 1
        ids[name] = pid
        out[name]["id"] = pid
    return out


def _check_songs(raw: Any, lists: dict[str, dict], base: Path, problems: list[str], notes: list[str]) -> list[dict]:
    if not isinstance(raw, list) or not raw:
        problems.append("songs: a non-empty list is expected")
        return []
    out, seen = [], set()
    for i, s in enumerate(raw, 1):
        sid = s.get("id") if isinstance(s, dict) else None
        who = f"song {sid!r}" if isinstance(sid, str) else f"song #{i}"
        if not isinstance(s, dict):
            problems.append(f"{who}: an object is expected")
            continue
        if not isinstance(sid, str) or not FILE_ID.fullmatch(sid):
            problems.append(f"{who}: id must be 1 to 24 characters of A-Z a-z 0-9 _ -")
            continue
        if sid in seen:
            problems.append(f"{who}: duplicate id")
            continue
        seen.add(sid)
        n0 = len(problems)
        src = _song_file(s.get("datei"), base, who, problems)
        title = s.get("titel") if isinstance(s.get("titel"), str) and s["titel"].strip() else (src.stem if src else sid)
        length, start, end, lufs = s.get("laenge_s"), s.get("spielstart_s"), s.get("ende_s"), s.get("lautheit")
        for key, v in (("laenge_s", length), ("spielstart_s", start), ("ende_s", end), ("lautheit", lufs)):
            if v is not None and not _num(v):
                problems.append(f"{who}: {key} must be a number or null")
        if _num(length) and length <= 0:
            problems.append(f"{who}: laenge_s must be above 0")
        if _num(start) and start < 0:
            problems.append(f"{who}: spielstart_s must not be negative")
        if _num(start) and _num(length) and start >= length:
            problems.append(f"{who}: spielstart_s ({start}) is not before the end of the song (laenge_s {length})")
        if _num(end) and _num(length) and end > length + 0.05:
            problems.append(f"{who}: ende_s ({end}) is behind the end of the song (laenge_s {length})")
        if _num(end) and _num(start) and end <= start:
            problems.append(f"{who}: ende_s ({end}) is not behind spielstart_s ({start})")
        names = s.get("listen", [])
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            problems.append(f"{who}: listen must be a list of playlist names")
            names = []
        for n in dict.fromkeys(names):
            if n not in lists:
                problems.append(f"{who}: unknown playlist {n!r}")
        if len(set(names)) != len(names):
            problems.append(f"{who}: a playlist is named twice in listen")
        if len(problems) == n0 and src is not None:
            out.append({"id": sid, "path": src, "title": _label(title) or sid, "start_s": start, "end_s": end,
                        "lufs": lufs, "length_s": length, "lists": list(dict.fromkeys(names)), "size": src.stat().st_size})
    if sum(1 for s in out if not s["lists"]):
        notes.append(f"{sum(1 for s in out if not s['lists'])} songs are in no playlist and are not sent")
    return [s for s in out if s["lists"]]


def _song_file(datei: Any, base: Path, who: str, problems: list[str]) -> Path | None:
    if not isinstance(datei, str) or not datei.strip():
        problems.append(f"{who}: datei is missing")
        return None
    rel = Path(datei)
    if rel.is_absolute() or ".." in rel.parts:
        problems.append(f"{who}: datei must be a relative path inside the folder above the settings file ({datei})")
        return None
    p = base / rel
    if p.suffix.lower() not in AUDIO_EXT:
        problems.append(f"{who}: {datei} is not an audio file (mp3, ogg, wav, m4a, flac)")
        return None
    try:
        size = p.stat().st_size
    except OSError:
        problems.append(f"{who}: file not found: {datei}")
        return None
    if not p.is_file():
        problems.append(f"{who}: not a file: {datei}")
        return None
    if size > MAX_FILE_BYTES:
        problems.append(f"{who}: {datei} is larger than the device accepts (50 MB)")
        return None
    return p


def _check_events(raw: Any, lists: dict[str, dict], problems: list[str]) -> tuple[dict, float | None, list[str]]:
    events: dict[str, dict] = {}
    not_applied: list[str] = []
    delay = None
    if raw is None:
        return events, delay, not_applied
    if not isinstance(raw, dict):
        problems.append("ereignisse: an object is expected")
        return events, delay, not_applied
    for name, e in raw.items():
        if not isinstance(e, dict):
            problems.append(f"ereignisse {name!r}: an object is expected")
            continue
        for key in e:
            if key not in EVENT_FIELDS:
                problems.append(f"ereignisse {name!r}: unknown field {key!r}")
        if "verzoegerung_s" in e:
            v = e["verzoegerung_s"]
            if name != STOPPAGE_EVENT:
                problems.append(f"ereignisse {name!r}: verzoegerung_s is only for {STOPPAGE_EVENT} "
                                "(the delay before the stoppage music starts)")
            elif not _num(v) or not 0 <= v <= 30:
                problems.append(f"ereignisse {name!r}: verzoegerung_s must be a number from 0 to 30 seconds")
            else:
                delay = round(float(v), 1)
        if name in NO_EVENT_YET:
            not_applied.append(f"{name}: the board has no win or loss event yet, not applied")
            continue
        if name not in EVENTS:
            problems.append(f"ereignisse: unknown event {name!r} (known: {', '.join([*EVENTS, *NO_EVENT_YET])})")
            continue
        liste = e.get("liste")
        if liste is not None and liste not in lists:
            problems.append(f"ereignisse {name!r}: unknown playlist {liste!r}")
            continue
        if liste in (DISCO_NAME, FREE_NAME, FIGURE_NAME, TRAINING_NAME, EFFECTS_LIST):
            problems.append(f"ereignisse {name!r}: the list {liste!r} cannot play at a game event")
            continue
        auto = e.get("automatisch", False)
        if not isinstance(auto, bool):
            problems.append(f"ereignisse {name!r}: automatisch must be true or false")
            continue
        youth = e.get("nachwuchs_liste")
        if youth is not None and (not isinstance(youth, str) or youth not in lists):
            problems.append(f"ereignisse {name!r}: unknown playlist {youth!r} in nachwuchs_liste")
            continue
        if youth in (DISCO_NAME, FREE_NAME, FIGURE_NAME, TRAINING_NAME, EFFECTS_LIST):
            problems.append(f"ereignisse {name!r}: the list {youth!r} cannot play at a game event (nachwuchs_liste)")
            continue
        events[EVENTS[name]] = {"list": liste, "auto": auto, "youth": youth}
    return events, delay, not_applied


# ---- what the settings mean as board content --------------------------------------------------------------------------
def content_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(256 * 1024):
            h.update(chunk)
    return h.hexdigest()


def upload_name(song: dict) -> str:
    """The library name of a song the sync uploads (a readable marker; ownership is the device's record, never the name)."""
    title = re.sub(r'[\\/"\x00-\x1f]', " ", song["title"]).strip()[:100] or song["id"]
    return f"{PREFIX}{title}{song['path'].suffix.lower()}"


def _candidates(base: str):
    yield base
    n = 2
    while True:
        yield f"{base[:60]}-{n}"
        n += 1


def pick_id(base: str, owned: set[str], present: dict[str, Any], same: Callable[[Any], bool]) -> str:
    """The id for an item the sync wants. First a candidate the record says the sync made; else the first candidate that
    is free or already holds exactly what is wanted (adopted). Anything else on the device is the owner's: the sync takes
    the next candidate, it never changes it."""
    cands = []
    for c in _candidates(base):
        cands.append(c)
        if c not in present:
            break
        if len(cands) > 200:
            raise Refused(f"no free id for {base}")
    for c in cands:
        if c in owned and c in present:
            return c
    for c in cands:
        if c not in present or same(present[c]):
            return c
    raise Refused(f"no free id for {base}")


def desired(settings: dict, sound_of: Callable[[dict], str], device: dict, rec: dict) -> dict:
    """What the settings mean as board content, with the ids it will use on this device:
    ``{"tiles": [tile], "members": {playlist id: [tile ids]}, "lists": {name: playlist}, "owned_lists": set, "owned_tiles": set}``.
    ``lists`` maps a list name to ``{id, name, shuffle, own}``; ``own`` lists (Eisdisco, Freier Lauf) belong to the app."""
    old_lists = {p["id"]: p for p in device["playlists"]}
    old_tiles = {t["id"]: t for t in device["tiles"]}
    lists: dict[str, dict] = {}
    for name, l in settings["lists"].items():
        if name == EFFECTS_LIST:
            continue
        lists[name] = {"name": name, "shuffle": l["shuffle"], "stop_at_faceoff": l["stop_at_faceoff"], "spielstart": l["spielstart"],
                       "rank": l["rank"], "group": l["group"], "base": l["id"], "own": l["id"] in OWN_LISTS}
    used_ids: set[str] = set()
    for l in lists.values():
        l["id"] = l["base"]                                     # an own list's id is fixed, the others are picked below
    # playlists first: their ids go into the tile ids
    for l in lists.values():
        if l["own"]:
            continue
        # a list whose id is exactly the planned one is adopted even without a record (after a restore or a lost record), with
        # the owner's tiles in it: they stay, untouched
        l["id"] = pick_id(l["base"], set(rec["playlists"]) - used_ids, {**old_lists, **dict.fromkeys(used_ids)},
                          lambda p: p is not None)
        used_ids.add(l["id"])
    members: dict[str, list[str]] = {l["id"]: [] for l in lists.values()}
    tiles: list[dict] = []
    taken: set[str] = set()
    for s in settings["songs"]:
        gain = gain_for(s["lufs"], settings["target"])
        for name in s["lists"]:
            base = {"label": s["title"], "sound_id": sound_of(s), "gain": gain, "loop": False, "fade_in_ms": 0}
            if name == EFFECTS_LIST:
                t = {**base, "color": "orange", "icon": "horn", "kind": "effect", "music_bed": "pause", "start_ms": 0,
                     "end_ms": None, "fade_out_ms": 0, "stop_at_faceoff": False, "origin": None}
                bid = f"{PREFIX}{s['id']}-fx"
            else:
                l = lists[name]
                timed = l["spielstart"]
                t = {**base, "color": "pink", "icon": "music", "kind": "song", "music_bed": "pause",
                     "start_ms": round(s["start_s"] * 1000) if timed and s["start_s"] is not None else 0,
                     "end_ms": round(s["end_s"] * 1000) if timed and s["end_s"] is not None else None,
                     "fade_out_ms": FADE_OUT_MS, "stop_at_faceoff": l["stop_at_faceoff"], "origin": origin_of(l["id"])}
                bid = f"{PREFIX}{s['id']}-{l['id'].removeprefix(PREFIX)}"
            owned = set(rec["tiles"]) - taken
            in_list = set(old_lists[lists[name]["id"]]["tile_ids"]) if name != EFFECTS_LIST and lists[name]["id"] in old_lists else set()
            # an unrecorded tile is adopted when it is exactly what is wanted, or when it is the sync's kind of tile for this very
            # list (its origin) sitting in that list: the song may have changed since (a restored backup, a lost record)
            t["id"] = pick_id(bid, owned, {**old_tiles, **dict.fromkeys(taken)},
                              lambda x, t=t, in_list=in_list: x is not None and (
                                  all(x.get(k) == v for k, v in t.items())
                                  or (t["origin"] is not None and x.get("origin") == t["origin"] and x["id"] in in_list)))
            taken.add(t["id"])
            tiles.append(t)
            if name != EFFECTS_LIST:
                members[lists[name]["id"]].append(t["id"])
    return {"tiles": tiles, "members": members, "lists": lists, "taken": taken,
            "owned_lists": {l["id"] for l in lists.values() if not l["own"]}}


def order_of(l: dict) -> dict:
    """The picker order a list gets from the file (board.py ``rank``, ``group``); no group in the file: none on the device."""
    return {"rank": l["rank"], **({"group": l["group"]} if l["group"] else {})}


def build_board(device: dict, settings: dict, sound_of: Callable[[dict], str], rec: dict) -> tuple[dict, dict]:
    """(the device's board with the sync's part replaced by the settings, what the sync owns after this run). Only what the
    record names (and what matches the settings exactly) is changed or removed; everything else is carried over untouched,
    the owner's tiles keep their place and come first in a list, the synced tiles after them. Raises Refused when the
    result breaks a board limit or the board rules."""
    d = desired(settings, sound_of, device, rec)
    want = {t["id"]: t for t in d["tiles"]}
    stale_tiles = set(rec["tiles"]) - set(want)
    new_tiles = [want[t["id"]] if t["id"] in want else t for t in device["tiles"] if t["id"] not in stale_tiles]
    present = {t["id"] for t in device["tiles"]}
    new_tiles += [t for t in d["tiles"] if t["id"] not in present]
    live = {t["id"] for t in new_tiles}
    by_id = {l["id"]: l for l in d["lists"].values()}
    stale_lists = set(rec["playlists"]) - d["owned_lists"]
    out_lists: list[dict] = []
    seen: set[str] = set()
    for p in device["playlists"]:
        if p["id"] in by_id:
            l = by_id[p["id"]]
            # the owner's tiles keep their place relative to the synced ones: those in front of the first synced tile stay in
            # front, all others (also in a list that was restored without the record) stay behind; without synced tiles they come first
            mine_at = [n for n, i in enumerate(p["tile_ids"]) if i in want or i in stale_tiles]
            first = mine_at[0] if mine_at else len(p["tile_ids"])
            front = [i for i in p["tile_ids"][:first] if i in live and i not in want]
            back = [i for i in p["tile_ids"][first:] if i in live and i not in want and i not in stale_tiles]
            new = {**{k: v for k, v in p.items() if k not in ("rank", "group")}, "tile_ids": front + d["members"][p["id"]] + back,
                   **order_of(l)}
            if not l["own"]:                                                           # the app's own lists keep name, mode, repeat
                new.update(name=l["name"], mode="shuffle" if l["shuffle"] else "cycle")
            out_lists.append(new)
            seen.add(p["id"])
        elif p["id"] in stale_lists:
            continue                                                                    # a list the sync made, gone from the file
        else:
            out_lists.append({**p, "tile_ids": [i for i in p["tile_ids"] if i in live]})
    for l in d["lists"].values():
        if l["id"] not in seen:
            out_lists.append({"id": l["id"], "name": l["name"], "tile_ids": d["members"][l["id"]],
                              "mode": "shuffle" if l["shuffle"] else "cycle", "repeat": True, **order_of(l)})
    events = {}
    for ev, b in device["events"].items():
        if b.get("lead_id") is not None and b["lead_id"] not in live:
            b = {**b, "lead_id": None}
        if b.get("playlist_id") in stale_lists:
            b = {**b, "playlist_id": None}
        if b.get("youth_playlist_id") in stale_lists:
            b = {**b, "youth_playlist_id": None}
        if ev in settings["events"]:
            want_ev = settings["events"][ev]
            b = {**b, "playlist_id": d["lists"][want_ev["list"]]["id"] if want_ev["list"] else None, "auto": want_ev["auto"],
                 "youth_playlist_id": d["lists"][want_ev["youth"]]["id"] if want_ev["youth"] else None}
        events[ev] = b
    board = {**device, "tiles": new_tiles, "playlists": out_lists, "events": events}
    problems = limit_problems(board, set(want))
    if problems:
        raise Refused("; ".join(problems))
    try:
        board = normalize_board(board)
    except SoundError as e:
        raise Refused(f"the device would refuse this board: {e.message}") from None
    return board, {"tiles": set(want), "playlists": set(d["owned_lists"])}


def limit_problems(board: dict, ours: set[str]) -> list[str]:
    out = []
    if len(board["tiles"]) > MAX_TILES:
        out.append(f"{len(board['tiles'])} tiles do not fit the board (at most {MAX_TILES}); the device has "
                   f"{sum(1 for t in board['tiles'] if t['id'] not in ours)} tiles of its own")
    if len(board["playlists"]) > MAX_PLAYLISTS:
        out.append(f"{len(board['playlists'])} playlists do not fit the board (at most {MAX_PLAYLISTS})")
    for p in board["playlists"]:
        if len(p["tile_ids"]) > MAX_PLAYLIST_TILES:
            out.append(f"playlist {p['name']!r} would hold {len(p['tile_ids'])} entries (at most {MAX_PLAYLIST_TILES})")
    size = len(json.dumps(board, ensure_ascii=True))
    if size > MAX_BOARD_BYTES:
        out.append(f"the board would be {human(size)}, more than the {human(MAX_BOARD_BYTES)} the device takes")
    return out


def offset_problems(board: dict, previous: dict, ours: set[str], duration_ms: Callable[[str], int | None]) -> list[str]:
    """What the device's offset check would refuse (sound/board.py check_offsets), for the sync's tiles that are new or changed."""
    old = {t["id"]: t for t in previous["tiles"]}
    out = []
    for t in board["tiles"]:
        if t["id"] not in ours or old.get(t["id"]) == t:
            continue
        dur, end = duration_ms(t["sound_id"]) if t["sound_id"] else None, t["end_ms"]
        if (dur and t["start_ms"] >= dur) or (end is not None and end <= t["start_ms"]) or (dur and end is not None and end > dur):
            out.append(f"{t['label']}: start {t['start_ms'] / 1000:g} s and end "
                       f"{'-' if end is None else format(end / 1000, 'g') + ' s'} do not lie inside the song"
                       f"{'' if not dur else f' ({dur / 1000:.1f} s on the device)'}")
    return out


def board_content(b: dict) -> dict:
    return {k: v for k, v in b.items() if k != "updated_at"}


# ---- talking to the device ------------------------------------------------------------------------------------------
def human(n: float) -> str:
    return f"{n / 1024 / 1024 / 1024:.1f} GB" if n >= 1024**3 else f"{n / 1024 / 1024:.1f} MB"


class Sync:
    def __init__(self, client, settings: dict, dry_run: bool, out: Callable[[str], None] | None = None,
                 sleep: Callable[[float], None] = time.sleep, stall_s: float | None = None):
        self.c, self.s, self.dry = client, settings, dry_run
        self.say = out or (lambda m: print(m, flush=True))
        self.sleep, self.stall_s = sleep, HASH_STALL_S if stall_s is None else stall_s
        self.sent = 0                       # songs uploaded in this run (an error message must say so)
        self.lease_id = secrets.token_hex(16)
        self.leased = False                 # this run holds the device's lease (docs/API.md "Music sync")
        self.other_running: str | None = None
        self.last_record: dict = {"tiles": [], "playlists": [], "sounds": []}
        self.warnings: list[str] = []

    # -- reading
    def library(self) -> dict:
        """The device's library. Waits while the device is still reading the content hash of its old files, as long as that
        makes progress (and says how far it is); gives up after HASH_STALL_S without progress. An entry whose file is gone
        from the device cannot be hashed and is skipped with a warning."""
        left, since, shown = None, time.monotonic(), None
        while True:
            lib = self.c.call("GET", "/api/sound/library")
            gone = [x for x in lib["sounds"] if not x.get("sha256") and x.get("file_missing")]
            pending = [x for x in lib["sounds"] if not x.get("sha256") and not x.get("file_missing")]
            lib["sounds"] = [x for x in lib["sounds"] if x.get("sha256")]
            lib["skipped"] = gone
            if not pending:
                if gone:
                    names = ", ".join(x["name"] for x in gone[:5])
                    warn = f"{len(gone)} library entries have no file on the device and are skipped ({names})"
                    if warn not in self.warnings:
                        self.warnings.append(warn)
                        self.say(f"warning: {warn}")
                return lib
            if left is None or len(pending) < left:
                since = time.monotonic()
            elif time.monotonic() - since > self.stall_s:
                raise Refused(f"the device is still reading {len(pending)} of its songs and makes no progress (a content hash "
                              "is needed to compare); try again in a few minutes, or restart the device if this stays")
            if shown != len(pending):
                total = len(lib["sounds"]) + len(pending) + len(gone)
                self.say(f"waiting: the device is reading its songs, {total - len(gone) - len(pending)} of {total - len(gone)} done ...")
                shown = len(pending)
            left = len(pending)
            self.refresh_lease()                                    # waiting may take minutes: the lease must not run out
            self.sleep(POLL_S)

    def check_idle(self) -> str | None:
        """Why the board cannot be changed now, or None. Fails closed: a state without the two facts is not idle."""
        st = self.c.call("GET", "/api/state")
        running = (st.get("clock") or {}).get("running")
        if running is not False:
            return "the game clock runs" if running is True else "the state of the game clock is unknown"
        if st.get("game_on_board") is not False:
            return "a game is on the board" if st.get("game_on_board") is True else "the state of the board is unknown"
        return None

    def record(self) -> dict:
        try:
            rec = self.c.call("GET", "/api/sound/sync-record")
        except Exception as e:
            if getattr(e, "status", None) == 404:
                raise Refused("this device is too old for the music sync (no ownership record): update it first") from None
            raise
        lease = rec.get("lease")
        if lease and lease.get("expires", 0) > rec.get("now", 0) and lease.get("id") != self.lease_id:
            self.other_running = f"another music sync is running on this device (still {int(lease['expires'] - rec['now']) + 1} s)"
        return {k: list(rec.get(k, [])) for k in ("tiles", "playlists", "sounds")}

    def put_record(self, rec: dict, release: bool = False) -> None:
        """Write the record and, with it, take or refresh the lease (ttl LEASE_TTL_S; ``release`` gives it back). Only one
        sync at a time holds the lease: another run gets 409 ``locked`` from the device and refuses."""
        body = {"v": 1, "tiles": sorted(rec["tiles"]), "playlists": sorted(rec["playlists"]), "sounds": sorted(rec["sounds"]),
                "lease": {"id": self.lease_id, "ttl_s": 0 if release else LEASE_TTL_S, "hold": self.leased and not release}}
        try:
            self.c.call("PUT", "/api/sound/sync-record", body)
        except Exception as e:
            detail = getattr(e, "detail", None)
            if getattr(e, "status", None) == 409 and not release and isinstance(detail, dict) and detail.get("code") == "lease_lost":
                self.leased = False                                 # nothing more is written; the restore's record stands
                raise Refused("the lease of this run is gone (the device was restored or the lease ran out meanwhile): stopped, "
                              "nothing more was written"
                              + (f"; {self.sent} songs were uploaded and stay on the device" if self.sent else "")
                              + "; run the sync again") from None
            if getattr(e, "status", None) == 409 and not release:
                raise Refused(f"another music sync is running on this device: {getattr(e, 'detail', {}).get('message', e)}; "
                              "wait for it, or try again in a few minutes") from None
            raise
        self.leased = not release
        if not release:
            self.last_record = {k: sorted(rec[k]) for k in ("tiles", "playlists", "sounds")}

    def refresh_lease(self) -> None:
        if self.leased:
            self.put_record(self.last_record)

    def after_upload(self, text: str) -> Refused:
        """A refusal after songs were uploaded must not claim that nothing changed."""
        if not self.sent:
            return Refused(text)
        return Refused(f"{text}. The board was not changed, but {self.sent} songs were uploaded and stay on the device; "
                       "the next run reuses them")

    # -- the whole run
    def run(self) -> int:
        try:
            return self._run()
        finally:
            if self.leased:                                         # give the lease back (a crash lets it expire by itself)
                try:
                    self.put_record(self.last_record, release=True)
                except Exception:                                   # noqa: BLE001 - the lease expires anyway
                    pass

    def _run(self) -> int:
        s = self.s
        self.say(f"settings: {len(s['songs'])} songs, {len(s['lists'])} playlists, {len(s['events'])} events"
                 + (f", stoppage delay {s['stoppage_delay_s']:g} s" if s["stoppage_delay_s"] is not None else ""))
        for line in s["notes"]:
            self.say(f"note: {line}")
        busy = self.check_idle()
        if busy and not self.dry:
            raise Refused(f"{busy}: music can only be changed on an idle board; nothing was changed")
        rec = self.record()
        if self.other_running:
            if not self.dry:
                raise Refused(f"{self.other_running}: wait for it, or try again in a few minutes")
            self.say(f"note: {self.other_running}; a real run would be refused")
        lib, board = self.library(), self.c.call("GET", "/api/sound/board")
        dev_settings = self.c.call("GET", "/api/sound/settings")
        self.say(f"device: {len(lib['sounds'])} songs, {len(board['tiles'])} tiles, {len(board['playlists'])} playlists, "
                 f"{human(lib['free_bytes'])} free")
        by_hash = self.by_hash(lib, rec)
        self.say(f"reading {len(s['songs'])} song files ...")
        hashes = {x["id"]: content_hash(x["path"]) for x in s["songs"]}
        todo: dict[str, dict] = {}                                  # content hash -> the song to send
        for song in s["songs"]:
            if hashes[song["id"]] not in by_hash:
                todo.setdefault(hashes[song["id"]], song)
        need = sum(x["size"] for x in todo.values())
        sound_of = lambda song: (by_hash.get(hashes[song["id"]]) or {"id": hashes[song["id"]][:32]})["id"]  # noqa: E731
        new, ours = build_board(board, s, sound_of, rec)
        used = {t["sound_id"] for t in new["tiles"]}
        orphans = self.orphans(lib, rec, used)
        durations = {x["id"]: x.get("duration_ms") for x in lib["sounds"]}
        durations.update({hashes[x["id"]][:32]: round(x["length_s"] * 1000) for x in s["songs"] if x["length_s"]})
        self.check_offsets(new, board, ours["tiles"], durations.get)
        diff = self.diff(board, new, rec)
        delay_change = (s["stoppage_delay_s"] is not None
                        and abs(s["stoppage_delay_s"] - float(dev_settings.get("stoppage_delay_s", -1))) > 0.05)
        record_change = set(rec["tiles"]) != ours["tiles"] or set(rec["playlists"]) != ours["playlists"]    # e.g. items adopted
        self.plan(todo, need, orphans, diff, delay_change, dev_settings, busy, len(set(hashes.values())), record_change)
        for line in s["not_applied"]:
            self.say(f"not applied: {line}")
        if len(lib["sounds"]) + len(lib["skipped"]) + len(todo) - len(orphans) > MAX_LIBRARY_FILES:
            raise Refused(f"the library would hold more than {MAX_LIBRARY_FILES} songs")
        if todo and lib["free_bytes"] < need + MIN_FREE_BYTES:
            raise Refused(f"not enough free space: {human(need)} to send, {human(lib['free_bytes'])} free, the device "
                          f"keeps {human(MIN_FREE_BYTES)} free")
        if self.dry:
            self.say("dry run: nothing was sent")
            return EXIT_OK
        if self.nothing_to_do(todo, orphans, diff, delay_change, record_change):
            self.say("nothing to change")
            return EXIT_OK
        self.put_record(rec)                                        # takes the lease: from here on this run changes the device
        t0 = time.monotonic()
        rec_sounds = set(rec["sounds"])
        self.upload(todo, rec_sounds, rec)
        lib = self.library()
        by_hash = self.by_hash(lib, {**rec, "sounds": list(rec_sounds)})
        missing = [x["title"] for x in s["songs"] if hashes[x["id"]] not in by_hash]
        if missing:
            raise self.after_upload(f"the device does not list {len(missing)} songs after the upload; run the sync again")
        sound_of = lambda song: by_hash[hashes[song["id"]]]["id"]       # noqa: E731
        busy = self.check_idle()
        if busy:
            raise self.after_upload(f"{busy}: the board was not changed; run the sync again when it is idle")
        board = self.c.call("GET", "/api/sound/board")
        new, ours = build_board(board, s, sound_of, {**rec, "sounds": list(rec_sounds)})
        self.check_offsets(new, board, ours["tiles"], {x["id"]: x.get("duration_ms") for x in lib["sounds"]}.get)
        changed = board_content(new) != board_content(board)
        if changed:
            self.refresh_lease()
            self.say(f"[board] sending {len(new['tiles'])} tiles, {len(new['playlists'])} playlists ...")
            self.c.call("PUT", "/api/sound/board", new)
        if delay_change:
            self.c.call("PUT", "/api/sound/settings", {"stoppage_delay_s": s["stoppage_delay_s"]})
        used = {t["sound_id"] for t in new["tiles"]}
        known = {x["id"] for x in lib["sounds"]} | {x["id"] for x in lib["skipped"]}
        mine = {"tiles": ours["tiles"], "playlists": ours["playlists"], "sounds": rec_sounds & known}   # a sound the owner deleted drops out
        self.save_record(rec, mine)
        removed = self.remove_orphans(self.orphans(lib, mine, used), mine)
        self.save_record(rec, mine)
        self.summary(removed, changed, delay_change, diff, time.monotonic() - t0)
        return EXIT_OK

    @staticmethod
    def by_hash(lib: dict, rec: dict) -> dict[str, dict]:
        """content hash -> library entry; a sound the sync made comes first (so the owner's own copy is never the one removed)."""
        mine = set(rec["sounds"])
        out: dict[str, dict] = {}
        for x in sorted(lib["sounds"], key=lambda x: (x["id"] not in mine, x["id"])):
            out.setdefault(x["sha256"], x)
        return out

    @staticmethod
    def orphans(lib: dict, rec: dict, used: set[str]) -> list[dict]:
        """The library sounds the sync may remove: only the ones its record names, and only when no tile uses them. A sound
        that is not in the record is the owner's, whatever its content or name (a crash can leave one unrecorded copy; it stays)."""
        mine = set(rec["sounds"])
        return [x for x in lib["sounds"] if x["id"] in mine and x["id"] not in used]

    def save_record(self, old: dict, mine: dict) -> None:
        if (set(old["tiles"]), set(old["playlists"]), set(old["sounds"])) != (mine["tiles"], mine["playlists"], mine["sounds"]):
            self.put_record(mine)
            old.update(tiles=list(mine["tiles"]), playlists=list(mine["playlists"]), sounds=list(mine["sounds"]))

    def check_offsets(self, new: dict, board: dict, ours: set[str], duration_ms: Callable[[str], int | None]) -> None:
        bad = offset_problems(new, board, ours, duration_ms)
        if bad:
            text = "start or end points the device would refuse:\n  " + "\n  ".join(bad)
            raise self.after_upload(text) if self.sent else Refused(text + "\n(nothing was changed)")

    def diff(self, old: dict, new: dict, rec: dict) -> dict:
        def part(key: str, mine: set[str]) -> dict:
            o, n = {x["id"]: x for x in old[key]}, {x["id"]: x for x in new[key]}
            return {"added": sum(1 for i in n if i not in o), "removed": sum(1 for i in o if i not in n and i in mine),
                    "changed": sum(1 for i in n if i in o and n[i] != o[i])}
        ev = sum(1 for k in new["events"] if new["events"][k] != old["events"].get(k))
        return {"tiles": part("tiles", set(rec["tiles"])), "playlists": part("playlists", set(rec["playlists"])),
                "events": ev}

    @staticmethod
    def nothing_to_do(todo: dict, orphans: list, diff: dict, delay_change: bool, record_change: bool = False) -> bool:
        return not record_change and not todo and not orphans and not delay_change and not diff["events"] and not any(
            v for k in ("tiles", "playlists") for v in diff[k].values())

    def plan(self, todo: dict, need: int, orphans: list, diff: dict, delay_change: bool, dev: dict, busy: str | None,
             distinct: int, record_change: bool = False) -> None:
        d = diff
        self.say("plan:")
        self.say(f"  songs to send: {len(todo)} ({human(need)}), already on the device: {distinct - len(todo)}"
                 f" (by content), to remove: {len(orphans)}")
        self.say(f"  tiles: +{d['tiles']['added']} ~{d['tiles']['changed']} -{d['tiles']['removed']};"
                 f" playlists: +{d['playlists']['added']} ~{d['playlists']['changed']} -{d['playlists']['removed']};"
                 f" events changed: {d['events']}")
        if delay_change:
            self.say(f"  stoppage delay: {dev.get('stoppage_delay_s'):g} s -> {self.s['stoppage_delay_s']:g} s")
        if busy:
            self.say(f"  a real run would be refused now: {busy}")
        if record_change and self.nothing_to_do(todo, orphans, d, delay_change):
            self.say("  the ownership record is brought up to date")
        elif self.nothing_to_do(todo, orphans, d, delay_change, record_change):
            self.say("  no changes")

    def upload(self, todo: dict, rec_sounds: set[str], rec: dict) -> None:
        """One song per request, the board checked before each: when the clock starts or a game appears on the board the
        upload stops (the next run continues). Every song the device took is written into the ownership record at once."""
        songs = list(todo.values())
        for n, song in enumerate(songs, 1):
            busy = self.check_idle()
            if busy:
                raise Refused(f"{busy}: the upload stopped after {self.sent} of {len(songs)} songs; nothing on the board was "
                              "changed, the next run continues")
            res = self.c.upload("/api/sound/library/upload", "files", [song["path"]], names=[upload_name(song)])
            for x in res.get("added", []):
                rec_sounds.add(x["id"])
                self.put_record({"tiles": rec["tiles"], "playlists": rec["playlists"], "sounds": rec_sounds})
                rec["sounds"] = sorted(rec_sounds)
            if res.get("rejected"):
                bad = ", ".join(f"{x.get('name')}: {x.get('reason')}" for x in res["rejected"][:5])
                raise Refused(f"the device rejected a song ({bad}); fix that and run the sync again, "
                              f"{self.sent} songs were sent before")
            self.sent += 1
            self.say(f"[upload] {self.sent}/{len(songs)} songs")

    def remove_orphans(self, orphans: list[dict], mine: dict) -> int:
        """Remove the library sounds ``orphans`` names. A sound a tile of the owner's uses by now is kept (the device refuses
        to delete it) and no longer counted as the sync's."""
        gone = 0
        for x in orphans:
            try:
                self.c.call("DELETE", f"/api/sound/library/{x['id']}")
                gone += 1
            except Exception as e:
                status = getattr(e, "status", None)
                if status is None:
                    raise
                self.say(f"kept: {x['name']} ({getattr(e, 'detail', e.__class__.__name__)})")
                if status not in (404, 409):                    # 404: already gone, 409: a tile uses it by now, so it is not ours any more
                    continue
            mine["sounds"].discard(x["id"])
        return gone

    def summary(self, removed: int, board: bool, delay: bool, diff: dict, secs: float) -> None:
        t, p = diff["tiles"], diff["playlists"]
        self.say(f"done in {secs:.0f} s: songs sent {self.sent}, removed {removed}; tiles +{t['added']} ~{t['changed']} -{t['removed']}; "
                 f"playlists +{p['added']} ~{p['changed']} -{p['removed']}; events changed {diff['events']}"
                 + ("" if board or self.sent or removed or delay else "; nothing to change"))
        for w in self.warnings:
            self.say(f"warning: {w}")


def run(client, settings: dict, dry_run: bool = False, out: Callable[[str], None] | None = None, **kw) -> int:
    """Exit code: 0 done, 3 refused (the message says what was changed, if anything). Connection and HTTP errors propagate
    to apiclient.main."""
    try:
        return Sync(client, settings, dry_run, out, **kw).run()
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return EXIT_REFUSED
