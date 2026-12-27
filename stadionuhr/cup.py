"""Celtics Cup 2026 (issue #394): the plan, the results and who plays in each game. Pure data, no board, no routes.

The plan comes with the app (``data/celticscup2026.json``, made by ``scripts/cup_snapshot.py`` from the tournament document
of hockey-online), so everything works without internet. Online, ``CupFeed`` reads the public copies of the same document
and of the results, two fixed files on one fixed host, with the transport of ``ho/client.py`` (https only, the host is
resolved here and must be public, no redirects, a size limit). An answer is checked completely before it replaces what is
shown; a failed, odd or older one changes nothing.

A team that depends on results is filled in only when it is certain (the rules of hockey-online's resolve.ts and
standings.ts): a table place once every group game is final and the place is not shared, a winner or loser once that game is
final and decided. An entry of the organizer (``homeTeam`` / ``awayTeam``) wins. Player names in the answers are never
read, kept or logged.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .durable import atomic_write_bytes
from .ho.client import HoError, HoHttp, HoResp
from .presets import Preset

log = logging.getLogger(__name__)

SLUG, CLUB = "celticscup2026", "esvt"
HOST = "live.hockeyonline.club"
DOC_URL = f"https://{HOST}/v1/production/{CLUB}/{SLUG}.doc.json"
LIVE_URL = f"https://{HOST}/v1/production/{CLUB}/{SLUG}.json"
MAX_DOC_BYTES, MAX_LIVE_BYTES = 512 * 1024, 256 * 1024
MIN_INTERVAL_S = 60.0                     # both files together at most once a minute, whoever asks
MAX_RETRY_S = 900.0
HIDE_FROM = "2026-12-31"                  # from this day on the start page shows no tile

BUNDLE = Path(__file__).parent / "data" / f"{SLUG}.json"
CRESTS = Path(__file__).parent / "web" / "panel" / "cup"     # PNG files, also served with the panel

DIVISIONS = ("u13", "u20", "u11", "u15")                       # the order of the four keys
FULL_ICE = ("u13", "u20", "u15")
KNOCKOUT = ("placement", "semifinal", "final")
STAGES = ("group", *KNOCKOUT)
# U13, U20 and U15: one period of 20 minutes, no overtime, no shift horn. Stopped at the whistle or running time is a setting
# per class (api_cup.py); the regulations say running time (owner 2026-12-20), the operator stops it by hand for a penalty, an injury
# or the referee. The U20 has keys of its own because the key alone decides about the youth songs (sound/events.py YOUTH_PRESETS):
# the U13 and U15 play them, the U20 does not (owner 2026-12-20). Not in presets.PRESETS: the mode lists of the panel stay as they are.
TIMEOUTS_PER_TEAM = 0                     # the one place for the time-outs of these games
CLOCKS = ("stop", "running")
DEFAULT_CLOCK = "running"
CUP_PRESETS = {p.key: p for k in ("CUP_1X20", "CUP_U20_1X20") for p in (
    Preset(f"{k}_STOP", "Turnier 1×20 Stoppzeit", 1, 20, timeouts_per_team=TIMEOUTS_PER_TEAM, overtime_minutes=0),
    Preset(f"{k}_RUN", "Turnier 1×20 durchlaufend", 1, 20, running_time=True, timeouts_per_team=TIMEOUTS_PER_TEAM,
           overtime_minutes=0))}

ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
DATE = re.compile(r"2026-12-\d\d")
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
LOGO = re.compile(r"[a-z0-9][a-z0-9-]{0,40}\.png")
BREAKERS = ("headToHead", "goalDifference", "goalsFor", "shootout")
BREAK_LABEL_MAX = 160                     # "Skills Competition: härtester Schuss, ..." has 83 characters
MAX_BREAKS = 100


class BadCup(ValueError):
    """A document or an answer that is not what it must be. The message names the place, never the content."""


def preset_of(division: str, stage: str, clock: str = DEFAULT_CLOCK) -> str:
    if division != "u11":
        return ("CUP_U20_1X20" if division == "u20" else "CUP_1X20") + ("_RUN" if clock == "running" else "_STOP")
    return "U11_TURNIER_GRUPPE" if stage == "group" else "U11_TURNIER_PLATZ"


# ---- strict reading ----------------------------------------------------------------------------------------------------
def _need(ok: bool, where: str) -> None:
    if not ok:
        raise BadCup(where)


def _dict(v: Any, where: str) -> dict:
    _need(isinstance(v, dict), where)
    return v


def _list(v: Any, most: int, where: str) -> list:
    _need(isinstance(v, list) and len(v) <= most, where)
    return v


def _match(v: Any, rx: re.Pattern, where: str) -> str:
    _need(isinstance(v, str) and rx.fullmatch(v) is not None, where)
    return v


def _int(v: Any, lo: int, hi: int, where: str) -> int:
    _need(isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi, where)
    return v


def _text(v: Any, most: int, where: str) -> str:
    _need(isinstance(v, str) and 0 < len(v.strip()) <= most and v.isprintable(), where)
    return v.strip()


def _both(v: Any, where: str, most: int = 60) -> dict:
    v = _dict(v, where)
    return {k: _text(v.get(k), most, where) for k in ("de", "en")}


def _break(v: Any) -> dict | None:
    """A break of the plan (#549 AC3: Eisbereitung, Siegerehrung, Kabinenwechsel, Skills), or None when it is not one to show: it
    is only shown, so an odd one is left out and never refuses the plan."""
    try:
        v = _dict(v, "break")
        out = {"id": _match(v.get("id"), ID, "break id")}
        if v.get("division") is not None:
            _need(v["division"] in DIVISIONS, "break division")
            out["division"] = v["division"]
        out.update(date=_match(v.get("date"), DATE, "break date"), start=_match(v.get("start"), TIME, "break start"),
                   end=_match(v.get("end"), TIME, "break end"), label=_both(v.get("label"), "break label", BREAK_LABEL_MAX))
        _need(out["start"] <= out["end"], "break time")
        return out
    except BadCup:
        return None


def _ref(v: Any) -> dict:
    v = _dict(v, "slot")
    if set(v) == {"team"}:
        return {"team": _match(v["team"], ID, "slot team")}
    if set(v) == {"standing"}:
        s = _dict(v["standing"], "standing")
        out = {"rank": _int(s.get("rank"), 1, 32, "rank")}
        if s.get("group") is not None:
            out["group"] = _match(s["group"], ID, "standing group")
        return {"standing": out}
    for k in ("winnerOf", "loserOf"):
        if set(v) == {k}:
            return {k: _match(v[k], ID, k)}
    raise BadCup("slot kind")


def parse_doc(raw: Any) -> dict:
    """The part of a tournament document the clock needs, checked; also the form of the bundled file. BadCup otherwise."""
    raw = _dict(raw, "document")
    _need(raw.get("schema") == 1 and raw.get("slug") == SLUG and raw.get("club") == CLUB, "another document")
    teams: dict[str, dict] = {}
    for t in _list(raw.get("teams"), 100, "teams"):
        t = _dict(t, "team")
        tid, div = _match(t.get("id"), ID, "team id"), t.get("division")
        _need(tid not in teams and div in DIVISIONS, "team")
        out = {"id": tid, "division": div, "name": _text(t.get("name") or t.get("placeholder"), 48, "team name")}
        if t.get("shortName"):
            out["shortName"] = _text(t["shortName"], 24, "short name")
        if isinstance(t.get("logo"), str) and LOGO.fullmatch(t["logo"].rsplit("/", 1)[-1]):
            out["logo"] = t["logo"].rsplit("/", 1)[-1]        # only the file name: crests come with the app
        teams[tid] = out
    divisions = []
    for d in _list(raw.get("divisions"), 12, "divisions"):
        d = _dict(d, "division")
        did = d.get("id")
        _need(did in DIVISIONS and did not in [x["id"] for x in divisions], "division id")
        groups = []
        for g in _list(d.get("groups"), 8, "groups"):
            g = _dict(g, "group")
            ids = [_match(x, ID, "group team") for x in _list(g.get("teams"), 32, "group teams")]
            _need(len(set(ids)) == len(ids) and all(x in teams and teams[x]["division"] == did for x in ids), "group team")
            groups.append({"id": _match(g.get("id"), ID, "group id"), "name": _both(g.get("name"), "group name"), "teams": ids})
        divisions.append({"id": did, "name": _text(d.get("name"), 12, "division name"),
                          "date": _match(d.get("date"), DATE, "division date"), "groups": groups})
    _need({d["id"] for d in divisions} == set(DIVISIONS), "divisions missing")
    groups_of = {d["id"]: {g["id"] for g in d["groups"]} for d in divisions}
    games: dict[str, dict] = {}
    breaks: dict[str, dict] = {}
    for b in [*_list(raw.get("schedule"), 300, "schedule"), *(raw.get("breaks") or [] if isinstance(raw.get("breaks"), list) else [])]:
        if isinstance(b, dict) and (b.get("kind") == "break" or "kind" not in b):
            got = _break(b)
            if got is not None and got["id"] not in breaks and len(breaks) < MAX_BREAKS:
                breaks[got["id"]] = got
    for s in _list(raw.get("schedule"), 300, "schedule"):
        s = _dict(s, "schedule item")
        if s.get("kind") != "game":
            _need(s.get("kind") == "break", "schedule kind")
            continue
        gid, div = _match(s.get("id"), ID, "game id"), s.get("division")
        _need(gid not in games and div in DIVISIONS and s.get("stage") in STAGES, "game")
        g = {"kind": "game", "id": gid, "division": div, "no": _int(s.get("no"), 1, 300, "game number"),
             "date": _match(s.get("date"), DATE, "game date"), "start": _match(s.get("start"), TIME, "start"),
             "end": _match(s.get("end"), TIME, "end"), "stage": s["stage"], "home": _ref(s.get("home")),
             "away": _ref(s.get("away")), "decidedByShootout": s.get("decidedByShootout") is True}
        if s.get("group") is not None:
            _need(s["group"] in groups_of[div], "game group")
            g["group"] = s["group"]
        if s.get("rink") is not None:
            _need(s["rink"] in ("1", "2", "3"), "rink")
            g["rink"] = s["rink"]
        if s.get("label") is not None:
            g["label"] = _both(s["label"], "label")
        games[gid] = g
    for g in games.values():                                    # every reference leads somewhere in the same class
        for ref in (g["home"], g["away"]):
            if "team" in ref:
                _need(ref["team"] in teams and teams[ref["team"]]["division"] == g["division"], "game team")
            elif "standing" in ref:
                _need(ref["standing"].get("group") in {None, *groups_of[g["division"]]}, "standing group")
            else:
                other = games.get(ref.get("winnerOf") or ref.get("loserOf"))
                _need(other is not None and other["division"] == g["division"] and other["id"] != g["id"], "game reference")
    _need({g["division"] for g in games.values()} == set(DIVISIONS), "a class without games")
    sc = _dict(raw.get("scoring"), "scoring")
    scoring = {k: _int(sc.get(k), 0, 10, "points") for k in ("win", "draw", "loss")}
    scoring["tieBreakers"] = _list(sc.get("tieBreakers"), 8, "tie breakers")
    _need(all(b in BREAKERS for b in scoring["tieBreakers"]), "tie breaker")
    return {"schema": 1, "slug": SLUG, "club": CLUB, "name": _text(raw.get("name"), 40, "name"), "scoring": scoring,
            "divisions": divisions, "teams": list(teams.values()), "schedule": list(games.values()),
            "breaks": sorted(breaks.values(), key=lambda b: (b["date"], b["start"], b["end"], b["id"]))}


def parse_doc_answer(raw: Any) -> tuple[int, dict]:
    raw = _dict(raw, "answer")
    return _int(raw.get("rev"), 0, 10**9, "rev"), parse_doc(raw.get("doc"))


def _score(v: Any) -> dict | None:
    if v is None:
        return None
    v = _dict(v, "score")
    return {k: _int(v.get(k), 0, 99, "score") for k in ("home", "away")}


def parse_live(raw: Any) -> dict:
    """``{"version": [rev, liveSeq], "fixtures": {id: {status, score, shootout, home, away}}}``; names are not read."""
    raw = _dict(raw, "results")
    out: dict[str, dict] = {}
    for f in _list(raw.get("fixtures"), 300, "fixtures"):
        f = _dict(f, "fixture")
        fid = _match(f.get("fixtureId"), ID, "fixture id")
        _need(f.get("status") in ("scheduled", "live", "final") and fid not in out, "fixture")
        out[fid] = {"status": f["status"], "score": _score(f.get("score")), "shootout": _score(f.get("shootout")),
                    "home": None if f.get("homeTeam") is None else _match(f["homeTeam"], ID, "fixture team"),
                    "away": None if f.get("awayTeam") is None else _match(f["awayTeam"], ID, "fixture team")}
    seq = raw.get("liveSeq")
    return {"version": [_int(raw.get("rev"), 0, 10**9, "rev"), 0 if seq is None else _int(seq, 0, 10**12, "liveSeq")],
            "fixtures": out}


# ---- tables and who plays ------------------------------------------------------------------------------------------------
@dataclass
class Plan:
    """A document with the results: slots, sides, tables. Read only once made."""
    doc: dict
    results: dict = field(default_factory=dict)      # the "fixtures" of parse_live

    def __post_init__(self) -> None:
        self.teams = {t["id"]: t for t in self.doc["teams"]}
        self.games = {g["id"]: g for g in self.doc["schedule"]}
        self.divisions = {d["id"]: d for d in self.doc["divisions"]}
        self._tables: dict[tuple, list] = {}

    def result(self, gid: str) -> dict:
        return self.results.get(gid) or {"status": "scheduled", "score": None, "shootout": None, "home": None, "away": None}

    def _group_games(self, div: str, group: str | None) -> list[dict]:
        return [g for g in self.games.values() if g["division"] == div and g["stage"] == "group"
                and (group is None or g.get("group") == group)]

    def table(self, div: str, group: str | None) -> list[str | None]:
        """Teams by place of a settled table; a place shared by level teams is None. Empty while a group game is open."""
        key = (div, group)
        if key not in self._tables:
            self._tables[key] = self._table(div, group)
        return self._tables[key]

    def _table(self, div: str, group: str | None) -> list[str | None]:
        games, played = self._group_games(div, group), []
        for g in games:
            r = self.result(g["id"])
            home, away = r["home"] or g["home"].get("team"), r["away"] or g["away"].get("team")
            if r["status"] != "final" or r["score"] is None or home is None or away is None:
                return []
            played.append((home, away, r["score"]["home"], r["score"]["away"], r["shootout"]))
        if not games:
            return []
        teams = [t for x in self.divisions[div]["groups"] if group in (None, x["id"]) for t in x["teams"]]
        played = [p for p in played if p[0] in teams and p[1] in teams]
        blocks = [x for b in _blocks(teams, lambda t: (self._points(t, played),)) for x in self._break(b, 0, played)]
        return [b[0] if len(b) == 1 else None for b in blocks for _ in b]

    def _points(self, team: str, played: list) -> int:
        sc = self.doc["scoring"]
        own = [(a, b) if h == team else (b, a) for h, g, a, b, _ in played if team in (h, g)]
        return sum(sc["win"] if a > b else sc["draw"] if a == b else sc["loss"] for a, b in own)

    def _break(self, block: list[str], i: int, played: list) -> list[list[str]]:
        rules = self.doc["scoring"]["tieBreakers"]
        if len(block) < 2 or i >= len(rules):
            return [block]
        among = [p for p in played if p[0] in block and p[1] in block]

        def goals(team: str, games: list) -> tuple[int, int]:
            own = [(a, b) if h == team else (b, a) for h, g, a, b, _ in games if team in (h, g)]
            return sum(a - b for a, b in own), sum(a for a, _ in own)

        def key(team: str) -> tuple:
            if rules[i] == "headToHead":
                return (self._points(team, among), *goals(team, among))
            if rules[i] == "goalDifference":
                return (goals(team, played)[0],)
            if rules[i] == "goalsFor":
                return (goals(team, played)[1],)
            return (sum(1 for h, g, _, _, s in among if s and s["home"] != s["away"]
                        and (h if s["home"] > s["away"] else g) == team),)
        parts = _blocks(block, key)
        if len(parts) == 1:
            return self._break(block, i + 1, played)
        return [x for p in parts for x in self._break(p, i if rules[i] == "headToHead" else i + 1, played)]

    def decided(self, gid: str) -> str | None:
        """"home" or "away" once the game is final and decided (the shootout counts only where it decides)."""
        r, g = self.result(gid), self.games[gid]
        if r["status"] != "final" or r["score"] is None:
            return None
        for s in (r["score"], r["shootout"] if g["decidedByShootout"] else None):
            if s and s["home"] != s["away"]:
                return "home" if s["home"] > s["away"] else "away"
        return None

    def team_of(self, gid: str, side: str, seen: frozenset = frozenset()) -> str | None:
        """The team id of a side when it is certain, else None. An organizer's entry of another class does not count."""
        g = self.games[gid]
        if gid in seen:
            return None
        given = self.result(gid)[side]
        if given is not None:
            return given if given in self.teams and self.teams[given]["division"] == g["division"] else None
        ref = g[side]
        if "team" in ref:
            return ref["team"]
        if "standing" in ref:
            table, rank = self.table(g["division"], ref["standing"].get("group")), ref["standing"]["rank"]
            return table[rank - 1] if rank <= len(table) else None
        other = ref.get("winnerOf") or ref.get("loserOf")
        won = self.decided(other)
        if won is None:
            return None
        return self.team_of(other, won if "winnerOf" in ref else ("away" if won == "home" else "home"), seen | {gid})

    def source(self, gid: str, side: str) -> dict | None:
        """Where a team comes from, {"de", "en"}; None for a fixed team."""
        g, ref = self.games[gid], self.games[gid][side]
        if "team" in ref:
            return None
        if "standing" in ref:
            rank, group = ref["standing"]["rank"], ref["standing"].get("group")
            name = next((x["name"] for x in self.divisions[g["division"]]["groups"] if x["id"] == group), None)
            if name is None or name["en"] == "Table":
                return {"de": f"{rank}. der Tabelle", "en": f"No. {rank} of the table"}
            return {"de": f"{rank}. {name['de']}", "en": f"No. {rank} {name['en']}"}
        other = self.games[ref.get("winnerOf") or ref.get("loserOf")]
        label = other.get("label") or {"de": f"Spiel {other['no']}", "en": f"Game {other['no']}"}
        de, en = ("Sieger", "Winner") if "winnerOf" in ref else ("Verlierer", "Loser")
        return {"de": f"{de} {label['de']}", "en": f"{en} {label['en']}"}

    def slots(self, div: str) -> list[list[dict]]:
        """The games of a class in order; games that start together are one slot (U11, up to three fields)."""
        out: dict[tuple, list[dict]] = {}
        for g in sorted((g for g in self.games.values() if g["division"] == div),
                        key=lambda g: (g["date"], g["start"], g.get("rink") or "", g["no"])):
            out.setdefault((g["date"], g["start"]), []).append(g)
        return list(out.values())

    def slot(self, slot_id: str) -> list[dict] | None:
        """The slot named by the id of its first game."""
        g = self.games.get(slot_id)
        return next((s for s in self.slots(g["division"]) if s[0]["id"] == slot_id), None) if g else None

    def next_slot(self, div: str, last: str | None, day: str, hhmm: str) -> str | None:
        """The game to play now: the one after ``last`` (loaded today), else by the results and, on the day, the time."""
        slots = self.slots(div)
        ids = [s[0]["id"] for s in slots]
        rest = slots[ids.index(last) + 1:] if last in ids else slots
        rest = [s for s in rest if any(self.result(g["id"])["status"] != "final" for g in s)]
        if last not in ids and day == self.divisions[div]["date"]:
            rest = [s for s in rest if max(g["end"] for g in s) > hhmm] or rest[-1:]
        return rest[0][0]["id"] if rest else None


def _blocks(teams: list[str], key: Callable[[str], tuple]) -> list[list[str]]:
    """Teams in blocks of the same key, the best key first; the order inside a block is kept."""
    out: dict[tuple, list[str]] = {}
    for t in teams:
        out.setdefault(key(t), []).append(t)
    return [out[k] for k in sorted(out, reverse=True)]


def given_short(team: dict, limit: int = 5) -> str | None:
    """The short name the document or the bundled plan gives the team, None when neither does (never built from the name)."""
    for s in (team.get("shortName"), _bundled_shorts().get(team["name"])):
        if s and len(s) <= limit:
            return s
    return None


def short_of(team: dict, limit: int = 5) -> str:
    """The short name on the board: the document's when it fits, else the bundled one, else the initials."""
    given = given_short(team, limit)
    if given:
        return given
    words = re.findall(r"\w+", team["name"])
    return ("".join(w if w.isupper() else w[0].upper() for w in words) if len(words) > 1 else team["name"].upper())[:limit]


_shorts: dict[str, str] = {}


def _bundled_shorts() -> dict[str, str]:
    if not _shorts:
        _shorts.update({t["name"]: t["shortName"] for t in bundled()["teams"] if t.get("shortName")})
    return _shorts


def bundled() -> dict:
    return parse_doc(json.loads(BUNDLE.read_text(encoding="utf-8")))


# ---- the public copies -----------------------------------------------------------------------------------------------------
class CupFeed:
    """The plan shown now. ``refresh`` reads the two public files, at most once a minute in all; nothing else here touches
    the network, and no thread runs. The last good data is kept in ``path`` (``cup-feed.json``) across a restart."""

    def __init__(self, path: Path | None = None, *, http: Callable[..., HoResp] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.path, self.clock = path, clock
        self.http = http or HoHttp(HOST)
        self._mu = threading.Lock()          # one refresh at a time
        self._next = float("-inf")
        self._etags: dict[str, str | None] = {}
        self.failed: str | None = None       # why the last refresh gave nothing new to trust (a code), None when it was fine
        self.checked_at: float | None = None       # wall clock of the last good refresh
        self.rev, self.live = 0, {"version": [0, 0], "fixtures": {}}
        self.doc = bundled()
        self._load()
        self.plan = Plan(self.doc, self.live["fixtures"])

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            rev, doc = parse_doc_answer(d)
            live = parse_live(d["live"])
            if "breaks" not in d["doc"] and not any(isinstance(x, dict) and x.get("kind") == "break" for x in d["doc"]["schedule"]):
                doc["breaks"] = self.doc["breaks"]       # a copy kept before the breaks were read (#549): the bundled ones
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
            log.warning("cup: the stored copy is not usable (%s), the bundled plan is shown", type(e).__name__)
            return
        self.rev, self.doc, self.live = rev, doc, live

    def _save(self) -> None:
        if self.path is None:
            return
        rev, seq = self.live["version"]
        live = {"rev": rev, "liveSeq": seq, "fixtures": [
            {"fixtureId": k, "status": v["status"], "score": v["score"], "shootout": v["shootout"], "homeTeam": v["home"],
             "awayTeam": v["away"]} for k, v in self.live["fixtures"].items()]}
        try:
            atomic_write_bytes(self.path, json.dumps({"rev": self.rev, "doc": self.doc, "live": live},
                                                     ensure_ascii=False).encode("utf-8"))
        except OSError as e:
            log.warning("cup: the copy was not stored (%s)", type(e).__name__)

    def _read(self, url: str, limit: int) -> Any:
        """The parsed JSON, or None when nothing changed (304). HoError otherwise."""
        etag = self._etags.get(url)
        r = self.http(url, {"Accept": "application/json", **({"If-None-Match": etag} if etag else {})}, limit)
        if r.status == 304 and etag:
            return None
        if r.status != 200:
            raise HoError("server", "", r.retry_after)
        if len(r.body) > limit:
            raise HoError("bad_answer", "")
        try:
            return {"etag": r.etag, "data": json.loads(r.body.decode("utf-8"))}
        except (ValueError, RecursionError) as e:
            raise BadCup("not JSON") from e

    def refresh(self) -> bool:
        """Reads both files unless that happened within the last minute (or a refusal asked to wait). True when asked."""
        if not self._mu.acquire(blocking=False):
            return False                                        # another panel is reading right now
        try:
            now = self.clock()
            if now < self._next:
                return False
            self._next = now + MIN_INTERVAL_S
            changed, failed = False, None
            for url, limit, take in ((DOC_URL, MAX_DOC_BYTES, self._take_doc), (LIVE_URL, MAX_LIVE_BYTES, self._take_live)):
                try:
                    got = self._read(url, limit)
                    if got is not None:
                        changed |= take(got["data"])
                        self._etags[url] = got["etag"]          # only after the answer was good
                except BadCup as e:
                    failed = "bad_answer"
                    log.warning("cup: an answer was refused (%s)", e)
                except HoError as e:
                    failed = e.code
                    self._next = max(self._next, now + min(e.retry_after or 0.0, MAX_RETRY_S))
            if changed:
                self.plan = Plan(self.doc, self.live["fixtures"])
                self._save()
            self.failed = failed
            if failed is None:
                self.checked_at = time.time()
            return True
        finally:
            self._mu.release()

    def _take_doc(self, raw: Any) -> bool:
        rev, doc = parse_doc_answer(raw)
        if rev < self.rev or (rev, doc) == (self.rev, self.doc):
            return False
        # the public document may have no short names of its own: the board builds them (short_of), the document keeps none, so a
        # built one is never taken for a given one (clubcolors.py: initials such as "ESVT" are no mark of a club)
        changed = doc != self.doc or rev != self.rev
        self.rev, self.doc = rev, doc
        return changed

    def _take_live(self, raw: Any) -> bool:
        live = parse_live(raw)
        if live["version"] < self.live["version"] or live == self.live:
            return False
        self.live = live
        return True
