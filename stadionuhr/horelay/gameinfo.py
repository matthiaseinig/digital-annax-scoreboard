"""Game info from hockey-online over the relay (protocol tk.v3, docs/HO-RELAY-GAMEINFO.md, issue #335).

On a v3 session the host sends ``game-info`` (team names, colours, logo paths, a revision) and ``roster`` frames (the
lineup per team, maybe split into parts); the Pi sends ``clock-info`` (its counting direction and period length). This
module reads those frames strictly (a frame that does not fit is dropped whole), keeps the latest game info with its
complete rosters on the card, and puts it on the clock through ``Hooks``:

* team heads: a side takes name, short name, colour and crest when hockey-online changed that team (not on a resend of
  the same data, not on a roster change), so an operator's edit stays until hockey-online changes the team again;
* crests: only a logo **path** of the hockey-online origin, PNG only (``ho.parse.logo_path``), fetched by the hooks
  through the allowlisted hockey-online client and checked on the bytes (``ho.parse.crest_ok``: PNG signature, IHDR,
  IEND, at most 1 MB and 2048 x 2048), kept in the crest library: the path is not fetched again for a day, a failed
  fetch is not repeated for 15 minutes, and an offline clock uses the cached crest;
* player names: ``names()`` and ``players(side)`` for the Verlauf, the scorer sheet and the penalty rows.

The data stays after the link ends until the next game: a game info of another ``game``, or a new game on the clock
while no link is on (``on_new_game``). Applying runs on a worker thread of its own, so the relay loop never waits for a
crest download. Player names are never logged.
"""
from __future__ import annotations

import copy
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any

from ..ho import parse as ho_parse

log = logging.getLogger(__name__)

TEAMS = ("home", "guest")
MAX_REV = 2 ** 53 - 1
MAX_INT = 2 ** 31
GAME_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")
NAME_MAX = 48
SHORT_MAX = 12
PLAYER_MAX = 60
PLAYERS_PER_FRAME = 40
PARTS_MAX = 8
ROSTERS_MAX = 16
POSITIONS = ("G", "D", "F", None)
DIRECTIONS = ("up", "down")
PERIOD_S_MIN, PERIOD_S_MAX = 60, 3600
BOARD_SHORT_MAX = 5                   # the board shows at most this many characters of the short name (teams.SHORT_MAX)
TEAM_KEYS = frozenset({"name", "short", "bg", "ink", "logo"})
HEAD_KEYS = frozenset({"name", "short", "bg", "logo"})   # what of a team goes on the board (the logo is part of it)
INFO_KEYS = frozenset({"t", "rev", "game", "home", "guest", "rosters"})
ROSTER_KEYS = frozenset({"t", "rev", "team", "part", "parts", "players"})
PLAYER_KEYS = frozenset({"n", "name", "pos"})
LOGO_RETRY_S = 900.0                  # a failed crest fetch of a path is not repeated sooner (as the P1 reader)
LOGO_REFRESH_S = 86400.0              # a cached crest path is asked again after a day (a changed logo under one path)
LOGOS_KEPT = 50                       # logo paths remembered (the oldest go first)
NO_LOGO = "-"                         # applied_logo of a side whose crest was cleared for a team without a logo
CREST_ID_RE = re.compile(r"[0-9a-f]{16}")


def _int_in(v: object, lo: int, hi: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _text(v: object, cap: int) -> str | None:
    """A name as the P1 reader cleans one (``ho.parse.text``: every C* character removed, bidi and format marks and
    private use included, whitespace collapsed); None when it is not a text, empty after that or longer than ``cap``."""
    if not isinstance(v, str) or len(v) > 4 * cap:
        return None
    clean = ho_parse.text(v, 4 * cap)
    return clean if 1 <= len(clean) <= cap else None


def _known(v: object, keys: frozenset) -> bool:
    """An object with at least ``keys``; keys it does not know are ignored (forward compatible, like every frame)."""
    return isinstance(v, dict) and keys <= set(v)


def _team(v: object) -> dict | None:
    if not _known(v, TEAM_KEYS):
        return None
    name = _text(v["name"], NAME_MAX)
    short = None if v["short"] is None else _text(v["short"], SHORT_MAX)
    if name is None or (v["short"] is not None and short is None):
        return None
    colors = {}
    for k in ("bg", "ink"):
        c = v[k]
        if c is not None and not (isinstance(c, str) and COLOR_RE.fullmatch(c)):
            return None
        colors[k] = c.lower() if c else None
    logo = v["logo"]
    if logo is not None and ho_parse.logo_path(logo) is None:
        return None                   # a same-origin PNG path only: never a URL, never SVG
    return {"name": name, "short": short, **colors, "logo": logo}


def parse_game_info(m: object) -> dict | None:
    """A ``game-info`` frame as ``{rev, game, teams: {home, guest}, rosters}``, or None when a known key does not fit."""
    if not _known(m, INFO_KEYS) or m["t"] != "game-info":
        return None
    if not _int_in(m["rev"], 1, MAX_REV) or not _int_in(m["rosters"], 0, ROSTERS_MAX):
        return None
    if not isinstance(m["game"], str) or not GAME_RE.fullmatch(m["game"]):
        return None
    teams = {s: _team(m[s]) for s in TEAMS}
    if None in teams.values():
        return None
    return {"rev": m["rev"], "game": m["game"], "teams": teams, "rosters": m["rosters"]}


def parse_roster(m: object) -> dict | None:
    """A ``roster`` frame as ``{rev, team, part, parts, players: [{n, name, pos}]}``, or None."""
    if not _known(m, ROSTER_KEYS) or m["t"] != "roster":
        return None
    if not _int_in(m["rev"], 1, MAX_REV) or m["team"] not in TEAMS:
        return None
    if not _int_in(m["parts"], 1, PARTS_MAX) or not _int_in(m["part"], 1, m["parts"]):
        return None
    out = _players(m["players"], PLAYERS_PER_FRAME)
    if out is None:
        return None
    return {"rev": m["rev"], "team": m["team"], "part": m["part"], "parts": m["parts"], "players": out}


def _players(ps: object, cap: int) -> list[dict] | None:
    """At most ``cap`` players ``{n, name, pos}``, each number once; None when one does not fit."""
    if not isinstance(ps, list) or len(ps) > cap:
        return None
    out, seen = [], set()
    for p in ps:
        if not _known(p, PLAYER_KEYS) or not _int_in(p["n"], 0, 99) or p["n"] in seen:
            return None
        name = _text(p["name"], PLAYER_MAX)
        if name is None or p["pos"] not in POSITIONS:
            return None
        seen.add(p["n"])
        out.append({"n": p["n"], "name": name, "pos": p["pos"]})
    return out


def parse_frame(m: object) -> dict | None:
    """``game-info`` or ``roster`` read strictly (unknown keys ignored); None for anything else."""
    t = m.get("t") if isinstance(m, dict) else None
    if t == "game-info":
        return parse_game_info(m)
    if t == "roster":
        return parse_roster(m)
    return None


def clock_info_frame(rev: int, info: dict) -> str:
    """The Pi's ``clock-info`` frame; ValueError when out of range."""
    if not _int_in(rev, 1, MAX_INT):
        raise ValueError("rev must be 1..2^31")
    if info.get("dir") not in DIRECTIONS or not _int_in(info.get("periodS"), PERIOD_S_MIN, PERIOD_S_MAX):
        raise ValueError("dir up|down, periodS 60..3600")
    return json.dumps({"t": "clock-info", "rev": rev, "dir": info["dir"], "periodS": info["periodS"]},
                      separators=(",", ":"))


def clock_info_of(board: Any) -> dict | None:
    """How the board's clock counts now: ``{dir, periodS}`` (the regular period length), None without a board."""
    if board is None:
        return None
    with board.lock:
        down = bool(board.clock.count_down)
        regular = getattr(board, "_regular_length", None)
        length = float(regular if regular is not None else board.clock.period_length)
    return {"dir": "down" if down else "up", "periodS": max(PERIOD_S_MIN, min(PERIOD_S_MAX, int(round(length))))}


class Hooks:
    """What the store needs from the clock (server.py wires the real ones; tests pass their own)."""

    def enabled(self) -> bool:                       # the board takes team data now (field A, one field)
        return False

    def fetch_logo(self, path: str) -> bytes | None:   # the bytes at a checked logo path; None: hockey-online has none
        return None

    def store_crest(self, data: bytes) -> str | None:  # crest library id
        return None

    def crest_exists(self, cid: str) -> bool:
        return False

    # the three below return False when the board took nothing because it does not take team data at that moment (``enabled``
    # checked again under the board lock: a resumed game held apart since, #589); anything else counts as applied
    def apply_team(self, side: str, name: str, short: str, bg: str | None) -> bool | None:
        pass

    def apply_crest(self, side: str, cid: str) -> bool | None:
        pass

    def clear_crest(self, side: str) -> bool | None:   # the side shows no crest
        pass

    def changed(self) -> None:
        pass


class _Moved(Exception):
    """The game info changed while a round was applying it."""


class _Held(Exception):
    """The board stopped taking team data while a round was applying (a resumed game held apart since, #589)."""


def _blank() -> dict:
    return {"v": 1, "info": None, "players": {s: [] for s in TEAMS}, "players_rev": 0,
            "applied": {s: None for s in TEAMS}, "applied_logo": {s: None for s in TEAMS}, "logos": {}}


class GameInfo:
    def __init__(self, path: Path | str | None, hooks: Hooks | None = None, *, threaded: bool = True,
                 clock=time.time):
        self.path = Path(path) if path is not None else None
        self.hooks = hooks or Hooks()
        self.clock = clock
        self._lock = threading.RLock()
        self._parts: dict[tuple[int, str], dict] = {}     # (rev, team) -> {"parts": n, "got": {part: players}}
        self._frames: set[tuple[str, int]] = set()         # (team, part) of the roster frames of the current rev
        self._failed: dict[str, float] = {}               # logo path -> when its fetch failed (memory only)
        self._threaded = threaded
        self._kick = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._d = self._load()

    # ---- persistence ------------------------------------------------------------------------------------------------
    def _load(self) -> dict:
        d = _blank()
        if self.path is None or not self.path.exists():
            return d
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("ho relay game info unreadable, starting empty")
            return d
        if not isinstance(raw, dict) or raw.get("v") != 1:
            return d
        info = raw.get("info")
        if isinstance(info, dict):
            frame = {"t": "game-info", "rev": info.get("rev"), "game": info.get("game"), "rosters": info.get("rosters"),
                     **(info.get("teams") or {})}
            d["info"] = parse_game_info(frame)
        for s in TEAMS:
            ps = _players((raw.get("players") or {}).get(s, []), PLAYERS_PER_FRAME * PARTS_MAX)
            d["players"][s] = ps if (ps and d["info"]) else []
            head = (raw.get("applied") or {}).get(s)
            d["applied"][s] = head if (isinstance(head, dict) and set(head) == HEAD_KEYS) else None
            logo = (raw.get("applied_logo") or {}).get(s)
            d["applied_logo"][s] = logo if logo == NO_LOGO or ho_parse.logo_path(logo) else None
        if _int_in(raw.get("players_rev"), 0, MAX_REV):
            d["players_rev"] = raw["players_rev"]
        logos = raw.get("logos")
        if isinstance(logos, dict):
            d["logos"] = {p: {"cid": v["cid"], "at": v["at"]} for p, v in logos.items()
                          if ho_parse.logo_path(p) and isinstance(v, dict) and isinstance(v.get("cid"), str)
                          and CREST_ID_RE.fullmatch(v["cid"]) and isinstance(v.get("at"), (int, float))
                          and not isinstance(v.get("at"), bool)}
        return d

    def _save(self) -> None:
        if self.path is None:
            return
        from ..config import atomic_write_json
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self.path, self._d)
        except OSError as e:     # the card refuses: the data lives on in memory
            log.warning("ho relay game info not saved (%s)", type(e).__name__)

    # ---- frames (the relay thread) ----------------------------------------------------------------------------------
    def on_frame(self, m: dict) -> None:
        """One ``game-info`` or ``roster`` frame of a v3 session. Never raises into the session."""
        try:
            f = parse_frame(m)
            if f is None:
                return
            changed = self._take_info(f) if m["t"] == "game-info" else self._take_roster(f)
        except Exception:   # noqa: BLE001 - a bug here never stops the link
            log.exception("ho relay game info")
            return
        if changed:
            self.hooks.changed()
            self.kick()

    def _take_info(self, f: dict) -> bool:
        with self._lock:
            cur = self._d["info"]
            if cur is not None and cur["game"] == f["game"] and f["rev"] <= cur["rev"]:
                return False                     # a resend or an older revision of this game
            if cur is None or cur["game"] != f["game"]:
                self._d["players"] = {s: [] for s in TEAMS}
                self._d["applied"] = {s: None for s in TEAMS}       # another game: its teams go on the board
                self._d["applied_logo"] = {s: None for s in TEAMS}
                self._d["players_rev"] += 1
            self._d["info"] = f
            self._parts = {k: v for k, v in self._parts.items() if k[0] == f["rev"]}
            self._frames = set()
            self._settle(f)                      # no roster frame announced: no team has a lineup any more
            self._save()
        return True

    def _settle(self, info: dict) -> None:
        """Once every roster frame the game info announced has come, a team none of them named has no lineup on
        hockey-online any more (a team without a lineup sends no frame, docs/HO-RELAY-GAMEINFO.md 3.2)."""
        if len(self._frames) < info["rosters"]:
            return
        named = {team for team, _part in self._frames}
        for s in TEAMS:
            if s not in named and self._d["players"][s]:
                self._d["players"][s] = []
                self._d["players_rev"] += 1

    def _take_roster(self, f: dict) -> bool:
        with self._lock:
            cur = self._d["info"]
            if cur is None or f["rev"] != cur["rev"]:
                return False                     # a roster belongs to the game info of its rev
            self._frames.add((f["team"], f["part"]))
            key = (f["rev"], f["team"])
            slot = self._parts.get(key)
            if slot is None or slot["parts"] != f["parts"]:
                slot = self._parts[key] = {"parts": f["parts"], "got": {}}
            slot["got"][f["part"]] = f["players"]
            before = self._d["players_rev"]
            if len(slot["got"]) >= slot["parts"]:       # half a lineup never replaces a whole one
                players = [p for i in sorted(slot["got"]) for p in slot["got"][i]]
                del self._parts[key]
                if len({p["n"] for p in players}) != len(players):
                    log.warning("ho relay roster with a number twice (ignored)")
                elif players != self._d["players"][f["team"]]:
                    self._d["players"][f["team"]] = players
                    self._d["players_rev"] += 1
            self._settle(cur)
            if self._d["players_rev"] == before:
                return False
            self._save()
        return True

    def on_new_game(self, paired: bool, v3: bool = False) -> None:
        """A new game on the clock. The last game's data stays only on a link that speaks v3 (that host sends the game
        info of the game it holds); without a link, or on a v1 or v2 link that never sends one, it is over."""
        if paired and v3:
            return
        self.clear()

    def reapply(self) -> None:
        """The board shows other teams than the sheet's (a resumed game held apart from it left the board, #442): the sheet's
        teams and crests go on the board again, as for a game info of another game."""
        with self._lock:
            if self._d["info"] is None:
                return
            self._d["applied"] = {s: None for s in TEAMS}
            self._d["applied_logo"] = {s: None for s in TEAMS}
            self._save()
        self.kick()

    def on_other_game(self, copy: dict | None) -> None:
        """The P1 reader linked a game (server.py ``ho_read_done``): data of another game is over."""
        if not self.matches(copy):
            self.clear()

    def clear(self) -> None:
        with self._lock:
            if self._d["info"] is None and not any(self._d["players"].values()):
                return
            logos = self._d["logos"]
            self._d = {**_blank(), "logos": logos, "players_rev": self._d["players_rev"] + 1}
            self._parts, self._frames = {}, set()
            self._save()
        self.hooks.changed()

    # ---- reading ----------------------------------------------------------------------------------------------------
    def summary(self) -> dict | None:
        """``state.ho_info``: small, no players' names."""
        with self._lock:
            info = self._d["info"]
            if info is None:
                return None
            return {"rev": info["rev"], "game": info["game"], "players_rev": self._d["players_rev"],
                    "teams": {s: {"name": info["teams"][s]["name"], "short": info["teams"][s]["short"]} for s in TEAMS},
                    "players": {s: len(self._d["players"][s]) for s in TEAMS}}

    def matches(self, copy: dict | None) -> bool:
        """Whether the relay's data belongs to the game the P1 reader linked (``copy``, its game copy). The relay's
        ``game`` is a HockeyData uuid (compared without case) or hockey-online's public id or game id (compared exactly:
        public ids are case-sensitive). True without a P1 link."""
        if not copy:
            return True
        ref, live = copy.get("ref") or {}, copy.get("live") or {}
        with self._lock:
            info = self._d["info"]
            if info is None:
                return False
            game = info["game"]
        if ho_parse.UUID.fullmatch(game):
            uuids = {str(x).lower() for x in (copy.get("uuid"), ref.get("uuid"), live.get("game_guid")) if x}
            return game.lower() in uuids
        return game in {x for x in (ref.get("public_id"), live.get("game_id")) if x}

    def players(self, side: str, copy: dict | None = None) -> list[dict]:
        """The side's lineup in the shape of the P1 game copy's lineups; nothing when ``copy`` (the P1 reader's linked
        game) is another game."""
        if not self.matches(copy):
            return []
        with self._lock:
            return [{"n": p["n"], "name": p["name"], "goalie": p["pos"] == "G", "starting": False, "pos": p["pos"] or ""}
                    for p in self._d["players"].get(side, [])]

    def names(self, copy: dict | None = None) -> dict:
        """{(side, number): name} for every player known; nothing when ``copy`` is another game."""
        if not self.matches(copy):
            return {}
        with self._lock:
            return {(s, p["n"]): p["name"] for s in TEAMS for p in self._d["players"][s]}

    def crest_ids(self) -> set[str]:
        """Crests this store keeps for the offline case (the crest library must not prune them)."""
        with self._lock:
            return {v["cid"] for v in self._d["logos"].values()}

    # ---- applying (worker thread) -----------------------------------------------------------------------------------
    def kick(self) -> None:
        if not self._threaded:
            return
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._thread = threading.Thread(target=self._work, name="ho-relay-info", daemon=True)
                self._thread.start()
        self._kick.set()

    def close(self) -> None:
        self._stop.set()
        self._kick.set()

    def _work(self) -> None:
        while not self._stop.is_set():
            self._kick.wait()
            self._kick.clear()
            if self._stop.is_set():
                return
            try:
                self.apply_now()
            except Exception:   # noqa: BLE001 - never takes the clock down
                log.exception("ho relay game info apply")

    def apply_now(self) -> None:
        """Puts what changed on the board: team heads, then crests (a download may take seconds)."""
        if not self.hooks.enabled():
            return
        with self._lock:
            info = copy.deepcopy(self._d["info"])
            applied, applied_logo = dict(self._d["applied"]), dict(self._d["applied_logo"])
        if info is None:
            return
        touched = False
        try:
            for s in TEAMS:
                t = info["teams"][s]
                head = {"name": t["name"], "short": t["short"], "bg": t["bg"], "logo": t["logo"]}
                old = applied[s] or {}
                if old != head:
                    # hockey-online changed this team (its logo included): what changed goes on the board, and the
                    # crest follows hockey-online again, so a crest set on the clock since stays only until then
                    self._still(info)
                    if any(old.get(k, ...) != head[k] for k in ("name", "short", "bg")):
                        short = " ".join((t["short"] or "").split())[:BOARD_SHORT_MAX]
                        self._took(self.hooks.apply_team(s, t["name"], short, t["bg"]))
                    if t["logo"] is None:
                        self._took(self.hooks.clear_crest(s))   # no crest for it: never the old one (maybe another team's)
                    applied_logo[s] = NO_LOGO if t["logo"] is None else None
                    self._mark(info, "applied_logo", s, applied_logo[s])
                    self._mark(info, "applied", s, head)
                    touched = True
                if t["logo"] and applied_logo[s] != t["logo"]:
                    cid = self._crest(t["logo"])
                    if cid is not None:
                        self._still(info)        # the download took time: another revision or a resume may have come meanwhile
                        self._took(self.hooks.apply_crest(s, cid))
                        self._mark(info, "applied_logo", s, t["logo"])
                        touched = True
        except _Moved:
            self.kick()                          # the newer revision is applied on the next round, nothing of this one
        except _Held:
            pass                                 # nothing more of it now: what is not marked goes on with the next round that may
        if touched:
            self.hooks.changed()

    def _still(self, info: dict) -> None:
        """Raises ``_Moved`` when the stored game info is no longer ``info`` (another game or a newer revision), ``_Held`` when
        the board does not take team data any more (``enabled`` is asked again before every apply, also after a crest download
        that took seconds: "Vorheriges Spiel fortsetzen" meanwhile holds the resumed game apart, #589)."""
        with self._lock:
            cur = self._d["info"]
            if cur is None or cur["game"] != info["game"] or cur["rev"] != info["rev"]:
                raise _Moved()
        if not self.hooks.enabled():
            raise _Held()

    @staticmethod
    def _took(result: object) -> None:
        """A hook that answered False took nothing (the board stopped taking team data under its lock): nothing is marked."""
        if result is False:
            raise _Held()

    def _mark(self, info: dict, key: str, side: str, value: Any) -> None:
        with self._lock:
            cur = self._d["info"]
            if cur is None or cur["game"] != info["game"] or cur["rev"] != info["rev"]:
                return                           # another revision came meanwhile: it is applied on the next round
            self._d[key][side] = value
            self._save()

    def _crest(self, path: str) -> str | None:
        """The crest library id of the logo at ``path``: cached, else fetched and checked; None when there is none."""
        now = self.clock()
        with self._lock:
            hit = self._d["logos"].get(path)
        cached = hit["cid"] if hit and self.hooks.crest_exists(hit["cid"]) else None
        if cached is not None and now - hit["at"] < LOGO_REFRESH_S:
            return cached
        if now - self._failed.get(path, -LOGO_RETRY_S) < LOGO_RETRY_S:
            return cached
        try:
            data = self.hooks.fetch_logo(path)
        except Exception as e:   # noqa: BLE001 - offline, refused, too big: the cached crest (if any) stays
            log.info("ho relay crest not loaded (%s)", type(e).__name__)
            self._failed[path] = now
            return cached
        if data is None:
            return None                          # hockey-online has no logo there
        if not ho_parse.crest_ok(data):
            log.warning("ho relay crest refused (not a checked PNG)")
            self._failed[path] = now
            return cached
        cid = self.hooks.store_crest(bytes(data))
        if cid is None:
            return cached
        with self._lock:
            logos = self._d["logos"]
            logos.pop(path, None)
            logos[path] = {"cid": cid, "at": now}
            while len(logos) > LOGOS_KEPT:
                logos.pop(next(iter(logos)))
            self._save()
        self._failed.pop(path, None)
        return cid
