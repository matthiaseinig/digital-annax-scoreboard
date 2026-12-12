"""Match the game being started on the StadionUhr to its HockeyOnline game (pure: no network, no clock, no state).

Input: the rows of ``venue.TodayGames.games()`` (``parse.read_schedule`` rows), the two local teams, a reference time
(epoch ms: the Eisplan faceoff or start, else now) and whether the Pi clock is synchronised. ``clubs`` is an optional
club table built once by the caller: ``{aliases.norm(text): club}`` (see ``AliasTable``); the matcher never calls out.

Candidates: rows that are not final and either scheduled/unknown with ``start_utc`` within ``WINDOW_MS`` (90 minutes,
inclusive) of the reference time, or live with a start between ``LIVE_BACK_MS`` (4 hours) before it and ``WINDOW_MS``
after it (a live row without a start time is kept). A scheduled row without a start time is dropped. A live row outside the window is a candidate
but is never offered automatically (``in_window`` False).

Side match of one local team against one schedule team, best level first:
  id     both ids present, not guessed, equal. When both ids are present and differ the side does not match, whatever
         the names say (an id beats a name, and a club table never overrides it).
  name   the full folded names are equal (capped at weak when the local id is confirmed and the row has none)
  weak   a guessed local id (``id_guessed``) equals the row id with different names (a guess never vetoes), or a short name or alias equals the other team's name or short name, or both resolve to the same club in ``clubs``
A side is vetoed (no match) when one team name carries an age, gender or team suffix (U13, Damen, Frauen, Junioren,
Jugend, Knaben, Schüler, 1a, 1b, II, 2, ...) and the other does not, or the suffixes differ. The veto does not apply to
an id match.

A game is *strong* when both sides are id or name level (in the given order or swapped, ``swapped`` is then set).

Decision (design 3, question 4):
  unsynced  the clock is not synchronised: no proposals at all, no candidates
  none      no candidate: the code path stays
  auto      exactly one candidate matches anything at all, it is strong and in the window
  propose   exactly one candidate, not eligible for auto
  choose    everything else: the operator picks
Every candidate is always returned, best first.

Venue rule (``venue_pick``, owner 2026-12-12, StadionUhr#322): where the board's teams name no game, a device at its venue
still offers itself for the venue's game, among the candidates at one of the device's venue strings (folded equality,
``fold_venue`` as hockey-online's ``foldVenue``) that are not closed:
  fresh board (pregame, or no period played), in this order (main loop decisions after the verifier of PR #346):
         1. a live game that started within ``RECENT_LIVE_MS`` (30 minutes): the scorekeeper often starts the game on
            hockey-online before the clock leaves the pregame; it beats a later scheduled game (two such: no pick);
         2. the game scheduled next: the one scheduled (not live) candidate in the window nearest the reference time,
            when no other is within ``SLOT_MS`` of it. A live game that started longer ago loses to it: at a changeover
            the previous game may still be live on HockeyData while the board prepares the next one;
         3. with no scheduled game in the window: the one live game that started within ``LIVE_BACK_MS`` (4 hours).
  running board (a period played): only a live game that the board's teams match (any side, any level), and only one.
Anything else is no clear game: the operator picks.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from .. import teams
from ..eisplan.aliases import norm

WINDOW_MS = 90 * 60 * 1000
SLOT_MS = 15 * 60 * 1000            # venue rule: the next game must be clearly nearer than any other
RECENT_LIVE_MS = 30 * 60 * 1000     # venue rule: a live game this young beats the next scheduled one on a fresh board
_JS_SPACE = frozenset("\t\n\v\f\r \u00a0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff") | frozenset(map(chr, range(0x2000, 0x200b)))
LIVE_BACK_MS = 4 * 60 * 60 * 1000

AUTO, PROPOSE, CHOOSE, NONE, UNSYNCED = "auto", "propose", "choose", "none", "unsynced"

_SUFFIX = re.compile(r"u\d+|damen|frauen|ladies|women|junioren|juniors?|jugend|bambini|kleinschuler|schuler|knaben|madchen|"
                     r"nachwuchs|herren|senioren|ii|iii|iv|[2-9]|[1-9][a-d]")


@dataclass(frozen=True)
class LocalTeam:
    name: str
    ho_team_id: str | None = None
    aliases: tuple[str, ...] = ()
    short: str = ""
    id_guessed: bool = False


@dataclass(frozen=True)
class Candidate:
    game: Mapping
    strong: bool
    swapped: bool
    reasons: tuple[str, ...]            # e.g. ("home: id", "guest: name"), "home"/"guest" are the local sides
    delta_ms: int | None                # start minus reference time, None without a start time
    in_window: bool = True


@dataclass(frozen=True)
class MatchResult:
    kind: str
    candidates: tuple[Candidate, ...] = field(default_factory=tuple)

    @property
    def candidate(self) -> Candidate | None:
        """The one candidate of auto and propose."""
        return self.candidates[0] if self.kind in (AUTO, PROPOSE) and self.candidates else None


def _suffix(text: object) -> frozenset[str]:
    """The age, gender and team markers of a team name: punctuation stripped, "U 15" / "U-15" / "(U15)" all u15, every word
    checked; a trailing "1" or "I" is the first-team marker "1"."""
    t = re.sub(r"[^a-z0-9]+", " ", teams.fold(text if isinstance(text, str) else ""))
    words = re.sub(r"\bu (\d+)", r"u\1", t).split()
    out = {w for w in words if _SUFFIX.fullmatch(w)}
    if len(words) > 1 and words[-1] in ("1", "i"):
        out.add("1")
    return frozenset(out)


def _own(t: LocalTeam) -> list[str]:
    return [x for x in (t.short, *t.aliases) if x]


def _side(local: LocalTeam, ref: Mapping, clubs: Mapping[str, str] | None) -> str | None:
    """How a local team matches a schedule team: "id", "name", "weak", or None."""
    hd, mine = ref.get("hd_id"), local.ho_team_id
    if hd and mine and not local.id_guessed:
        return "id" if str(hd) == str(mine) else None
    rname = ref.get("name") if isinstance(ref.get("name"), str) else ""
    rshort = ref.get("short") if isinstance(ref.get("short"), str) else ""
    same_name = bool(rname) and teams.fold(local.name) == teams.fold(rname)
    if hd and mine and str(hd) == str(mine):          # a guessed id: it never vetoes and never beats the name
        return "name" if same_name else "weak"
    if _suffix(local.name) != _suffix(rname):
        return None
    level = None
    if same_name:
        level = "name"
    else:
        mine_t = {teams.fold(x) for x in (local.name, *_own(local))}
        if any(teams.fold(x) in mine_t for x in (rname, rshort) if x):
            level = "weak"
        elif clubs:
            a = {clubs.get(norm(x)) for x in (local.name, *_own(local))} - {None}
            b = {clubs.get(norm(x)) for x in (rname, rshort) if x} - {None}
            level = "weak" if a & b else None
    if level == "name" and mine and not local.id_guessed and not hd:
        level = "weak"                                 # a confirmed local id the row cannot confirm
    return level


def _rank(hit: tuple[str | None, str | None]) -> tuple[int, int]:
    return sum(h in ("id", "name") for h in hit), sum(h is not None for h in hit)


def _score(game: Mapping, home: LocalTeam, guest: LocalTeam, clubs: Mapping[str, str] | None) -> tuple[bool, bool, tuple[str, ...]]:
    straight = (_side(home, game["home"], clubs), _side(guest, game["guest"], clubs))
    swapped = (_side(home, game["guest"], clubs), _side(guest, game["home"], clubs))
    use_swap = _rank(swapped) > _rank(straight)
    hit = swapped if use_swap else straight
    reasons = tuple(f"{label}: {how}" for label, how in zip(("home", "guest"), hit) if how)
    return _rank(hit)[0] == 2, use_swap, reasons


def _is_candidate(game: Mapping, ref_ms: int) -> tuple[bool, bool, int | None]:
    """(candidate, in window, start minus reference)."""
    state, start = game.get("state"), game.get("start_utc")
    delta = None if start is None else start - ref_ms
    if state == "final":
        return False, False, delta
    inside = delta is not None and abs(delta) <= WINDOW_MS
    if state == "live":
        return delta is None or -LIVE_BACK_MS <= delta <= WINDOW_MS, inside, delta
    return inside, inside, delta


def match_game(rows: Iterable[Mapping], home: LocalTeam, guest: LocalTeam, reference_ms: int, *, synced: bool,
               clubs: Mapping[str, str] | None = None) -> MatchResult:
    """The matcher. ``rows`` are schedule rows, ``reference_ms`` epoch milliseconds, ``synced`` the wall-clock sync flag."""
    if not synced:
        return MatchResult(UNSYNCED)
    found: list[Candidate] = []
    for g in rows:
        ok, inside, delta = _is_candidate(g, reference_ms)
        if ok:
            strong, swapped, reasons = _score(g, home, guest, clubs)
            found.append(Candidate(g, strong, swapped, reasons, delta, inside))
    if not found:
        return MatchResult(NONE)
    found.sort(key=lambda c: (not c.strong, -len(c.reasons), not c.in_window,
                              abs(c.delta_ms) if c.delta_ms is not None else 10**15, c.game.get("uuid", "")))
    out = tuple(found)
    matching = [c for c in found if c.reasons]
    if len(matching) == 1 and matching[0].strong and matching[0].in_window:
        return MatchResult(AUTO, out)
    return MatchResult(PROPOSE if len(found) == 1 else CHOOSE, out)


def fold_venue(text: object) -> str:
    """hockey-online's ``foldVenue`` (worker/src/tk/offerVerify.ts): NFKD, marks dropped, lower case, ß as ss, runs of
    white space (JavaScript's ``\\s``, U+FEFF included) and punctuation as one space, trimmed."""
    t = unicodedata.normalize("NFKD", text if isinstance(text, str) else "")
    t = "".join(c for c in t if not unicodedata.category(c).startswith("M")).lower().replace("ß", "ss")
    t = "".join(" " if c in _JS_SPACE or unicodedata.category(c).startswith("P") else c for c in t)
    return " ".join(w for w in t.split(" ") if w)


def venue_pick(candidates: Iterable[Candidate], venues: Iterable[str], closed: Iterable[str] = (), *,
               fresh: bool = True) -> Candidate | None:
    """The venue's game (see the module text), or None. ``closed``: uuids (lower case) that are neither picked nor block
    another game; ``fresh``: the board is in the pregame or no period was played."""
    want = {fold_venue(v) for v in venues} - {""}
    shut = {str(u).lower() for u in closed}
    here = [c for c in candidates if fold_venue(c.game.get("venue")) in want
            and str(c.game.get("uuid") or "").lower() not in shut]
    if not fresh:
        live = [c for c in here if c.game.get("state") == "live" and c.reasons]
        return live[0] if len(live) == 1 else None
    live = [c for c in here if c.game.get("state") == "live" and c.delta_ms is not None]
    recent = [c for c in live if c.delta_ms >= -RECENT_LIVE_MS]
    if recent:
        return recent[0] if len(recent) == 1 else None
    nxt = sorted((c for c in here if c.game.get("state") != "live" and c.in_window and c.delta_ms is not None),
                 key=lambda c: abs(c.delta_ms))
    if nxt:
        if len(nxt) > 1 and abs(nxt[1].delta_ms) - abs(nxt[0].delta_ms) <= SLOT_MS:
            return None
        return nxt[0]
    older = [c for c in live if c.delta_ms >= -LIVE_BACK_MS]
    return older[0] if len(older) == 1 else None
