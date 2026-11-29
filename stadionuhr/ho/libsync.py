"""hockey-online as the second writer of the team library.

Per team of a linked game, under the library lock:
* the club is found as a hockeydata pick finds it (``TeamLibrary.find_hd``: the hockeydata id, the folded name,
  abbreviation or alias, else the short name as an alias of a club without an id);
* a known club gets hockey-online's short name, crest and colour only in fields that are not "manuell geaendert"
  (``TeamLibrary.update_from_ho``, the same checks as the PATCH edit), and on connect or "Aktualisieren" its full name
  becomes an alias of the club (``teams.confirm_alias``; not for a club found by the short name, not on a poll); the colour goes to the jersey slot the side wears
  (home side: home jersey, guest side: away jersey, unless the game says otherwise); the name never changes;
* an unknown club is added (name, short name cut to 5, crest, colour of the slot, hockeydata id); no prompt.
Test games never write the library, the caller skips them.
"""
from __future__ import annotations

import logging

from .. import teams
from ..state import DEFAULT_TEAM_COLORS

log = logging.getLogger(__name__)


def slot_of(side: str, jersey: str | None) -> str:
    """The library colour slot hockey-online's game colour of ``side`` updates: the jersey the side wears, else by side."""
    if jersey in ("home", "away"):
        return jersey
    return "home" if side == "home" else "away"


def sync_team(library: teams.TeamLibrary, t: dict, side: str, jersey: str | None = None, *, aliases: bool = False) -> dict | None:
    """Writes one team of the game copy (``t``: name, short, color, crest, hd_id) to the library; returns the club entry,
    None when the team has no name. ``aliases``: the user's connect or refresh (never a background poll), which confirms
    the match: the full name becomes an alias of a club found by the hockeydata id, its name, abbreviation or alias (never
    one found by the short name, a guess; never the short name itself). LibraryUnavailable (an OSError) and ValueError propagate; nothing changed then."""
    name = t.get("name") or ""
    if not name:
        return None
    slot = slot_of(side, jersey)
    col = t.get("color")
    color_kw = ({"color": col} if slot == "home" else {"color_away": col}) if col else {}
    cid, hd_id, short = t.get("crest"), t.get("hd_id") or "", t.get("short") or ""
    with library.lock:
        held = library.find_hd(name, short, hd_id)
        if held is not None:
            # before the id is filled: only the id (unless it was a guess itself), the name, an abbreviation or an alias
            # confirm the club; the short-name fallback and an id that a guess filled do not
            sure = library.find_hd(name, "", "" if held["id_guessed"] else hd_id)
            e, _ = library.update_from_ho(held["id"], short=short, crest=cid or teams.UNSET,
                                          ho_team_id=hd_id or teams.UNSET, guessed=sure is None, **color_kw)
            if aliases and sure is not None and sure["id"] == held["id"]:
                teams.confirm_alias(library, held["id"], name)
                e = library.get(held["id"]) or e
            return e
        cut = " ".join(short.split())[:teams.SHORT_MAX]
        came = [f for f, ok in (("short", bool(cut)), ("crest", bool(cid)),
                                ("color_home", slot == "home" and bool(col)),
                                ("color_away", slot == "away" and bool(col))) if ok]
        try:
            return library.create(name, short=cut, color=col if (slot == "home" and col) else DEFAULT_TEAM_COLORS[side],
                                  color_away=col if (slot == "away" and col) else teams.UNSET,
                                  crest=cid or teams.UNSET, ho_team_id=hd_id or None, ho=came)
        except teams.ClubExists as err:              # cannot happen under the lock (find_hd found none)
            return library.get(err.id)


def sync_game(library: teams.TeamLibrary, game_teams: dict, jerseys: dict | None = None, *,
              aliases: bool = False) -> dict[str, dict]:
    """Both teams; a side whose write fails is left out and logged once per call (best-effort, like recency)."""
    out: dict[str, dict] = {}
    for side in ("home", "guest"):
        try:
            e = sync_team(library, game_teams.get(side) or {}, side, (jerseys or {}).get(side), aliases=aliases)
        except (OSError, ValueError) as err:
            log.warning("team library update from hockey-online skipped for %s (%s)", side, err)
            continue
        if e is not None:
            out[side] = e
    return out
