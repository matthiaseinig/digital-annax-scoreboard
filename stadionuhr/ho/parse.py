"""Strict reading of hockey-online's answers: everything here is untrusted input.

Only the fields below are kept; a value of the wrong type is dropped, never guessed. Texts lose control characters, are
collapsed and capped (team names 48, players 60). Colours are ``#rrggbb`` or nothing. Logos are hockey-online's
same-origin PNG paths only (``LOGO_PATHS``), never a URL. hockey-online's side ``away`` is the StadionUhr's ``guest``.

Shapes read (hockey-online main 05db423): the live answer ``{snapshot, receivedAt, serverNow}`` of
``GET /api/live/v1/<publicId>``, the HockeyData game ``GET
/api/hd/v1/games/<uuid>`` and the schedule ``GET
/api/hd/v1/divisions/<id>/schedule`` (HdSchedule).
"""
from __future__ import annotations

import math
import re
import unicodedata
from urllib.parse import urlsplit

from ..state import valid_color
from .client import HoError

PUBLIC_ID = re.compile(r"^[A-Za-z0-9_-]{22}$")
GAME_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")      # hockey-online's own game id (the snapshot's gameId)
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
_UUID_IN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
# PNG only (owner rule for crests on the clock): the HockeyData logo proxy and the uploaded team logos as PNG
LOGO_PATHS = (re.compile(r"^/logos/team/([1-9][0-9]{0,8})\.png$"),
              re.compile(r"^/logos/up/[1-9][0-9]{0,8}/[0-9a-f]{64}\.png$"))
NAME_MAX = 48
SHORT_KEEP = 12              # the game copy keeps hockey-online's short name in full up to this (the library takes 5)
PLAYER_MAX = 60
LINEUP_MAX = 60
EVENTS_MAX = 300
CREST_MIN = 200              # smaller is hockeydata's "no logo" placeholder
CREST_MAX = 1024 * 1024
CREST_SIDE_MAX = 2048        # the IHDR may declare at most this width and height ...
CREST_PIXELS_MAX = 4_000_000  # ... and at most 4 megapixels (a small file can declare a huge image)
PHASES = ("pre-game", "running", "intermission", "overtime", "shootout", "final")
LIVE_PHASES = ("running", "intermission", "overtime", "shootout")
HD_STATES = ("scheduled", "live", "final", "unknown")


# ---- references ------------------------------------------------------------------------------------------------------
def parse_ref(text: object) -> dict:
    """What the operator typed or pasted: a public id (22 characters), a HockeyData game uuid, or a hockey-online link
    that contains one (only the id is taken, the link itself is never fetched). ValueError otherwise."""
    raw = str(text or "").strip()[:300]
    if PUBLIC_ID.match(raw):
        return {"public_id": raw}
    if UUID.match(raw):
        return {"uuid": raw.lower()}
    if "/" in raw:
        path = urlsplit(raw if "://" in raw else "https://x/" + raw.lstrip("/")).path
        m = _UUID_IN.search(path)
        if m:
            return {"uuid": m.group(0).lower()}
        for seg in reversed([s for s in path.split("/") if s]):
            if PUBLIC_ID.match(seg):
                return {"public_id": seg}
    raise ValueError("no hockey-online game in this text")


def ref_division(text: object) -> int | None:
    """The division a pasted hockey-online game link names (``/g/<uuid>?d=<divisionId>``), else None."""
    raw = str(text or "").strip()[:300]
    if "/" not in raw:
        return None
    m = re.search(r"(?:^|&)d=([1-9][0-9]{0,8})(?:&|$)", urlsplit(raw if "://" in raw else "https://x/" + raw.lstrip("/")).query)
    return int(m.group(1)) if m else None


def ref_key(ref: dict) -> str:
    """A file-safe key of the reference (the folder of the game copy)."""
    return ("p_" + ref["public_id"]) if ref.get("public_id") else ("u_" + ref["uuid"])


# ---- small readers ---------------------------------------------------------------------------------------------------
def text(v: object, cap: int) -> str:
    if not isinstance(v, str):
        return ""
    v = "".join(c for c in v if not unicodedata.category(c).startswith("C"))
    return " ".join(v.split())[:cap]


def integer(v: object, lo: int = 0, hi: int = 10**9) -> int | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    i = int(v)
    return i if lo <= i <= hi else None


def color(v: object) -> str | None:
    try:
        return valid_color(v) if isinstance(v, str) else None
    except ValueError:
        return None


def logo_path(v: object) -> str | None:
    """A logo path the clock fetches, matched in full (``$`` alone would also take a trailing newline)."""
    if isinstance(v, str) and len(v) <= 200:
        for p in LOGO_PATHS:
            if p.fullmatch(v):
                return v
    return None


def logo_team_id(path: str | None) -> str | None:
    m = LOGO_PATHS[0].fullmatch(path or "")
    return m.group(1) if m else None


def crest_key(path: str | None) -> str | None:
    """The crest library key of a club's hockey-online logo, ``ho-team-<teamId>`` (docs/REMOTE-WEBRTC.md decision
    2026-11-21); None for an uploaded logo (its path names the content already) and for no logo."""
    tid = logo_team_id(path)
    return f"ho-team-{tid}" if tid else None


def crest_ok(data: bytes | None) -> bool:
    """A crest the clock takes: a complete PNG (signature, IHDR first, IEND chunk, checked on the bytes, never the
    declared type), at least CREST_MIN and at most CREST_MAX bytes, whose IHDR declares a width and height of 1 to
    CREST_SIDE_MAX and at most CREST_PIXELS_MAX pixels (no decompression bomb reaches the crest code)."""
    if not (isinstance(data, (bytes, bytearray)) and CREST_MIN <= len(data) <= CREST_MAX
            and data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")):
        return False
    if data[8:16] != b"\x00\x00\x00\x0dIHDR":
        return False
    w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return 0 < w <= CREST_SIDE_MAX and 0 < h <= CREST_SIDE_MAX and w * h <= CREST_PIXELS_MAX


def side(v: object) -> str | None:
    return {"home": "home", "away": "guest"}.get(v) if isinstance(v, str) else None


def player(v: object) -> tuple[int | None, str]:
    if not isinstance(v, dict):
        return None, ""
    name = text(f"{text(v.get('firstName'), PLAYER_MAX)} {text(v.get('lastName'), PLAYER_MAX)}", PLAYER_MAX)
    return integer(v.get("jersey"), 0, 999), name


def _items(v: object) -> list:
    return v[:EVENTS_MAX] if isinstance(v, list) else []


# ---- events (the rows of the Spielverlauf) ---------------------------------------------------------------------------
def events(goals: object, penalties: object, goalies: object) -> list[dict]:
    out: list[dict] = []
    for g in _items(goals):
        if not isinstance(g, dict) or side(g.get("side")) is None or integer(g.get("time"), 0, 36000) is None:
            continue
        n, name = player(g.get("scorer"))
        assists = [a for a in (player(g.get("assist1")), player(g.get("assist2"))) if a[0] is not None or a[1]]
        out.append({"kind": "goal", "id": text(g.get("id"), 40), "side": side(g["side"]), "gs": integer(g["time"]),
                    "period": text(g.get("period"), 3), "n": n, "name": name,
                    "assists": [{"n": a[0], "name": a[1]} for a in assists], "score": text(g.get("score"), 9)})
    for p in _items(penalties):
        if not isinstance(p, dict) or side(p.get("side")) is None or integer(p.get("time"), 0, 36000) is None:
            continue
        n, name = player(p.get("offender"))
        out.append({"kind": "penalty", "id": text(p.get("id"), 40), "side": side(p["side"]), "gs": integer(p["time"]),
                    "period": text(p.get("period"), 3), "n": n, "name": name,
                    "seconds": integer(p.get("seconds"), 0, 36000) or 0, "offence": text(p.get("offence"), 20)})
    for c in _items(goalies):
        if not isinstance(c, dict) or side(c.get("side")) is None or integer(c.get("time"), 0, 36000) is None:
            continue
        if c.get("action") not in ("on", "off"):
            continue
        n, name = player(c.get("player"))
        out.append({"kind": "goalie", "id": "", "side": side(c["side"]), "gs": integer(c["time"]),
                    "period": text(c.get("period"), 3), "n": n, "name": name, "action": c["action"]})
    out.sort(key=lambda e: e["gs"])
    return out


# ---- the live snapshot -----------------------------------------------------------------------------------------------
def _snapshot_team(v: object) -> dict:
    v = v if isinstance(v, dict) else {}
    logo = logo_path(v.get("logo"))
    chosen = v.get("colorsChosen") is not False
    return {"name": text(v.get("name"), NAME_MAX), "short": text(v.get("short"), SHORT_KEEP),
            "color": color(v.get("bg")) if chosen else None, "logo": logo, "hd_id": logo_team_id(logo)}


def read_live(body: object) -> dict:
    """The live answer ``{snapshot, ...}``: teams, phase, events. HoError bad_answer when it is not one."""
    snap = body.get("snapshot") if isinstance(body, dict) else None
    if not isinstance(snap, dict) or snap.get("v") != 1:
        raise HoError("bad_answer", "Unerwartete Antwort von HockeyOnline")
    phase = snap.get("phase") if snap.get("phase") in PHASES else None
    score = snap.get("score") if isinstance(snap.get("score"), dict) else {}
    inter = snap.get("intermission") if isinstance(snap.get("intermission"), dict) else {}
    guid = snap.get("gameGuid")
    return {"teams": {"home": _snapshot_team(snap.get("home")), "guest": _snapshot_team(snap.get("away"))},
            "phase": phase, "live": phase in LIVE_PHASES, "final": phase == "final",
            "period": text(snap.get("period"), 3) or None,
            "score": {"home": integer(score.get("home"), 0, 99), "guest": integer(score.get("away"), 0, 99)},
            "periods": integer(snap.get("periods"), 1, 9), "period_s": integer(snap.get("periodSeconds"), 60, 3600),
            "intermission_s": integer(inter.get("lengthSeconds"), 0, 3600),
            "game_guid": guid.lower() if isinstance(guid, str) and UUID.match(guid) else None,
            # hockey-online's own id of the game: the relay's game info may name the game by it (#335)
            "game_id": gid if isinstance(gid := snap.get("gameId"), str) and GAME_ID.fullmatch(gid) else None,
            "jersey_only": snap.get("jerseyOnly") is True, "venue": text(snap.get("venue"), 100),
            "starts_at": text(snap.get("startsAt"), 40),
            "events": events(snap.get("goals"), snap.get("penalties"), snap.get("goalieChanges"))}


# ---- the HockeyData game ---------------------------------------------------------------------------------------------
def _ref_team(v: object) -> dict:
    v = v if isinstance(v, dict) else {}
    tid = integer(v.get("id"), 1, 999_999_999)
    logo = logo_path(v.get("logo"))
    return {"name": text(v.get("name"), NAME_MAX), "short": text(v.get("shortName"), SHORT_KEEP), "color": None,
            "logo": logo, "hd_id": str(tid) if tid else logo_team_id(logo)}


def _lineup(v: object) -> list[dict]:
    v = v if isinstance(v, dict) else {}
    out = []
    for goalie, rows in ((True, v.get("goalies")), (False, v.get("skaters"))):
        for p in rows if isinstance(rows, list) else []:
            if len(out) >= LINEUP_MAX:
                break
            n, name = player(p)
            if n is None and not name:
                continue
            out.append({"n": n, "name": name, "goalie": goalie, "starting": isinstance(p, dict) and p.get("starting") is True,
                        "pos": "G" if goalie else text(p.get("position"), 3)})
    return out


def hd_value(body: object, key: str) -> object:
    """The value of a /api/hd/v1 answer. hockey-online's gateway wraps every success as ``{"data": <value>, "meta":
    {...}}`` (hockeyonline worker/src/hd/gateway.ts, answer()); a bare value (``key`` at the top) is taken as it is.
    /api/live/v1 has no envelope and does not come here (#247)."""
    if isinstance(body, dict) and key not in body and isinstance(body.get("data"), dict):
        return body["data"]
    return body


def read_report(body: object) -> dict:
    """A HockeyData game (report or pre-game): teams, state, setup, lineups and events. HoError bad_answer otherwise."""
    body = hd_value(body, "header")
    if not isinstance(body, dict) or body.get("kind") not in ("report", "pregame") or not isinstance(body.get("header"), dict):
        raise HoError("bad_answer", "Unerwartete Antwort von HockeyOnline")
    hd = body["header"]
    setup = hd.get("setup") if isinstance(hd.get("setup"), dict) else {}
    state = hd.get("state") if hd.get("state") in HD_STATES else "unknown"
    lineups = body.get("lineups") if body["kind"] == "report" and isinstance(body.get("lineups"), dict) else {}
    return {"teams": {"home": _ref_team(hd.get("home")), "guest": _ref_team(hd.get("away"))},
            "state": state, "live": state == "live", "final": state == "final",
            "division": integer(hd.get("divisionId"), 1, 999_999_999),
            "periods": integer(setup.get("periods"), 1, 9), "period_s": integer(setup.get("periodSeconds"), 60, 3600),
            "venue": text(hd.get("venue"), 100), "date": text(hd.get("date"), 10), "time": text(hd.get("time"), 5),
            "lineups": {"home": _lineup(lineups.get("home")), "guest": _lineup(lineups.get("away"))},
            "has_lineups": body["kind"] == "report",
            "events": events(body.get("goals"), body.get("penalties"), body.get("goalieChanges"))
            if body["kind"] == "report" else []}


def read_schedule(body: object) -> list[dict]:
    """The games of a schedule answer, each {uuid, date, time, start_utc, venue, state, home, guest}."""
    body = hd_value(body, "games")
    games = body.get("games") if isinstance(body, dict) else None
    if not isinstance(games, list):
        raise HoError("bad_answer", "Unerwartete Antwort von HockeyOnline")
    out = []
    for g in games[:400]:
        if not isinstance(g, dict) or not isinstance(g.get("id"), str) or not UUID.match(g["id"]):
            continue
        out.append({"uuid": g["id"].lower(), "date": text(g.get("date"), 10), "time": text(g.get("time"), 5),
                    "start_utc": integer(g.get("startUtc"), 0, 10**14), "venue": text(g.get("venue"), 100),
                    "state": g.get("state") if g.get("state") in HD_STATES else "unknown",
                    "league": text(g.get("leagueName"), 60),
                    "home": _ref_team(g.get("home")), "guest": _ref_team(g.get("away"))})
    return out
