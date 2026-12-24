"""The colours of a game with ESV Türkheim (owner 2026-12-21): blue as the home team, yellow as the away team, never a colour taken
from the crest. When the other club looks too similar, that one changes. Used by the games of the Celtics Cup (api_cup.py, #394 AC19)
and by every other way a game gets its teams (server.py ``home_club_rule``, #462): ``is_home_team`` knows all its teams there."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping

from .eisplan.aliases import CLUBS, HOME_CLUB, AliasTable, norm
from .state import DEFAULT_TEAM_COLORS
from .teams import colors_clash

HOME_CLUB_COLORS = {"home": "#1d5bd6", "guest": "#f2c100"}       # blue and yellow of the panel's palette (teamcolor.js)
OPPONENT_COLOR = "#eef4f9"                                       # white: stands out from both
# how ESV Türkheim is known besides its spellings: its teams in the bundled plan of the cup (stadionuhr/data/celticscup2026.json),
# its short name and its crest; so a refreshed plan that spells the name otherwise keeps the rule
HOME_CLUB_TEAMS = frozenset({"u13-1", "u20-a1", "u15-a1", "u11-t1"})
HOME_CLUB_SHORT, HOME_CLUB_CREST = "esvt", "celtics-logo.png"
_BUILT_IN = AliasTable()
SPELLINGS = frozenset(norm(a) for a in (HOME_CLUB, *CLUBS[HOME_CLUB]))     # "esvt", "türkheim", "tur", ...
_TOWN = r"t(?:ü|ue|u)rkheim"                                              # any umlaut spelling ("SV Türkheimer Land" is none, see \b below)
# its teams by the folded name (#512): "ESV Türkheim" or "Celtics Türkheim" anywhere, or a name that starts with the town and goes on
# with team markers only; every other club of the town ("SV Musterverein Türkheim", "Eisstadion Türkheim") is not it
TOWN_TEAM = re.compile(rf"\b(?:esv|celtics) {_TOWN}\b|^{_TOWN}(?: (?:celtics|u ?\d+|\d+[ab]?|[ab]|i{{1,3}}|junioren|jugend|damen|herren|e v))*$")
JOINT = re.compile(r"[/\-\u2013]")                                          # between the clubs of an "SG ..." joint team

Team = Mapping[str, str | None] | str


def nfc(text: str) -> str:
    """One Unicode form for every name: "ü" typed as u and a combining diaeresis (NFD, macOS) is "ü" (NFC)."""
    return unicodedata.normalize("NFC", text)


def names_home_club(name: str) -> bool:
    """A team of ESV Türkheim by its name, a joint team ("SG Musterdorf/Türkheim", any order, "/" or "-") by any of its clubs."""
    folded = norm(nfc(name))
    if TOWN_TEAM.search(folded):
        return True
    return bool(re.match(r"sg\b", folded)) and any(TOWN_TEAM.search(norm(p).removeprefix("sg ")) for p in JOINT.split(nfc(name)))


def is_home_club(team: Team, aliases: AliasTable | None = None) -> bool:
    """``team``: a name, or ``{"name", "short"?, "id"?, "logo"?}``. ``aliases``: the club spellings with the team library's
    (eisplan_service.aliases); the built-in ones without it."""
    t = {"name": team} if isinstance(team, str) else team
    if t.get("id") in HOME_CLUB_TEAMS or t.get("logo") == HOME_CLUB_CREST or norm(nfc(t.get("short") or "")) == HOME_CLUB_SHORT:
        return True
    table = aliases or _BUILT_IN
    names, _ = table.home()
    name = t.get("name") or ""
    return names_home_club(name) or table.resolve(nfc(name)) in names


def is_home_team(name: str, aliases: AliasTable | None = None, club: Mapping | None = None) -> bool:
    """A team of ESV Türkheim on a side of an ordinary game (#462 AC2): by ``is_home_club`` (``names_home_club``: "ESV Türkheim U13",
    "Celtics Türkheim", "SG Musterdorf/Türkheim"), or ``club``, the team library's club of the name (teams.py ``key_for``), when
    its name, abbreviation ("TUR") or an alias is one of these. Initials and a short name alone never count."""
    if not name:
        return False
    if is_home_club(name, aliases):
        return True
    texts = (club.get("name") or "", club.get("abbr") or "", *(club.get("aliases") or ())) if club else ()
    return any(norm(nfc(x)) in SPELLINGS or names_home_club(x) for x in texts if isinstance(x, str))


def home_club_colors(own: str, wanted: Mapping[str, str | None], keep: frozenset[str] | set[str] = frozenset()) -> dict[str, str]:
    """The rule for ESV Türkheim on side ``own``: blue at home, yellow away; the other side keeps ``wanted`` unless it is unknown or
    looks too similar, then white. A side in ``keep`` (a colour the operator picked by hand for this game, #462 AC4) keeps its
    ``wanted`` colour whatever the rule says."""
    other = "guest" if own == "home" else "home"
    color = wanted[own] if own in keep and wanted[own] else HOME_CLUB_COLORS[own]
    theirs = wanted[other]
    if other not in keep and (theirs is None or colors_clash(theirs, color)):
        theirs = OPPONENT_COLOR
    return {own: color, other: theirs or OPPONENT_COLOR}


def game_colors(teams: Mapping[str, Team], wanted: Mapping[str, str | None],
                aliases: AliasTable | None = None) -> dict[str, str]:
    """The colours of the sides ``home`` and ``guest`` for the clubs ``teams`` (see ``is_home_club``); ``wanted``: what each would
    wear by itself, None: not known. Without ESV Türkheim the guest yields to the home side when both look alike, else the home side,
    to the side's default."""
    own = next((s for s in HOME_CLUB_COLORS if is_home_club(teams[s], aliases)), None)
    if own is not None:
        return home_club_colors(own, wanted)
    out = {s: wanted[s] or DEFAULT_TEAM_COLORS[s] for s in DEFAULT_TEAM_COLORS}
    if colors_clash(out["home"], out["guest"]):
        for side, other in (("guest", "home"), ("home", "guest")):
            if not colors_clash(DEFAULT_TEAM_COLORS[side], out[other]):
                out[side] = DEFAULT_TEAM_COLORS[side]
                break
    return out
