"""The colours of a game with ESV Türkheim (owner 2026-12-21): blue as the home team, yellow as the away team, never a colour taken
from the crest. When the other club looks too similar, that one changes. Used by the games of the Celtics Cup (api_cup.py, #394 AC19)."""
from __future__ import annotations

from collections.abc import Mapping

from .eisplan.aliases import AliasTable, norm
from .state import DEFAULT_TEAM_COLORS
from .teams import colors_clash

HOME_CLUB_COLORS = {"home": "#1d5bd6", "guest": "#f2c100"}       # blue and yellow of the panel's palette (teamcolor.js)
OPPONENT_COLOR = "#eef4f9"                                       # white: stands out from both
# how ESV Türkheim is known besides its spellings: its teams in the bundled plan of the cup (stadionuhr/data/celticscup2026.json),
# its short name and its crest; so a refreshed plan that spells the name otherwise keeps the rule
HOME_CLUB_TEAMS = frozenset({"u13-1", "u20-a1", "u15-a1", "u11-t1"})
HOME_CLUB_SHORT, HOME_CLUB_CREST = "esvt", "celtics-logo.png"
_BUILT_IN = AliasTable()

Team = Mapping[str, str | None] | str


def is_home_club(team: Team, aliases: AliasTable | None = None) -> bool:
    """``team``: a name, or ``{"name", "short"?, "id"?, "logo"?}``. ``aliases``: the club spellings with the team library's
    (eisplan_service.aliases); the built-in ones without it."""
    t = {"name": team} if isinstance(team, str) else team
    if t.get("id") in HOME_CLUB_TEAMS or t.get("logo") == HOME_CLUB_CREST or norm(t.get("short") or "") == HOME_CLUB_SHORT:
        return True
    table = aliases or _BUILT_IN
    names, _ = table.home()
    return table.resolve(t.get("name") or "") in names


def game_colors(teams: Mapping[str, Team], wanted: Mapping[str, str | None],
                aliases: AliasTable | None = None) -> dict[str, str]:
    """The colours of the sides ``home`` and ``guest`` for the clubs ``teams`` (see ``is_home_club``); ``wanted``: what each would
    wear by itself, None: not known. Without ESV Türkheim the guest yields to the home side when both look alike, else the home side,
    to the side's default."""
    own = next((s for s in HOME_CLUB_COLORS if is_home_club(teams[s], aliases)), None)
    if own is not None:
        other, color = "guest" if own == "home" else "home", HOME_CLUB_COLORS[own]
        theirs = wanted[other]
        return {own: color, other: OPPONENT_COLOR if theirs is None or colors_clash(theirs, color) else theirs}
    out = {s: wanted[s] or DEFAULT_TEAM_COLORS[s] for s in DEFAULT_TEAM_COLORS}
    if colors_clash(out["home"], out["guest"]):
        for side, other in (("guest", "home"), ("home", "guest")):
            if not colors_clash(DEFAULT_TEAM_COLORS[side], out[other]):
                out[side] = DEFAULT_TEAM_COLORS[side]
                break
    return out
