"""Club alias table: spellings seen in Eisplan titles to a club name.

``CLUBS`` is data: ``name`` is the display name prefilled as team name, ``aliases`` are the spellings (matching ignores
case, dots and punctuation). The team library will hold aliases per club (docs/EISPLAN-ANALYSE.md, owner decision
2026-11-23): ``AliasTable(extra=callable)`` merges ``{club name: [alias, ...]}`` or ``{club name: {"abbr": ..., "aliases": [...]}}`` from such a source on every lookup, so the library can be plugged in later without a change here. Library aliases win over the built-in ones.
"""

from __future__ import annotations

import re
from typing import Callable, Iterable, Mapping

from ..teams import other_club, town_alone, town_types

HOME_CLUB = "ESV Türkheim"

CLUBS: dict[str, tuple[str, ...]] = {
    "ESV Türkheim": ("ESVT", "ESV Türkheim", "Türkheim", "Tuerkheim", "TUR"),
    "EV Bad Wörishofen": ("EVBW", "EV Bad Wörishofen", "Bad Wörishofen", "Bad Woerishofen", "Wörishofen"),
    "EV Buchloe": ("Buchloe", "EV Buchloe", "Buchloe 1b", "Buchloe 1a", "Buchloe 2"),
    "ESV Kaufbeuren": ("Kaufbeuren", "ESV Kaufbeuren", "ESVK", "Kaufbeuren 1"),
    "ESV Kaufbeuren 2": ("Kaufbeuren 2", "ESV Kaufbeuren 2", "ESVK 2"),
    "ERC Lechbruck": ("Lechbruck", "ERC Lechbruck", "ERZiel Echtbruck", "Echtbruck", "ERC Lechbruck e.V."),
    "EV Burgau": ("Burgau",),
    "Senden/MM": ("Senden", "Senden/MM"),
    "EV Königsbrunn": ("Königsbrunn", "Koenigsbrunn", "EV Königsbrunn"),
    "EV Pfronten": ("Pfronten", "EV Pfronten"),
    "EV Ulm": ("Ulm", "EV Ulm"),
    "EV Lindau": ("Lindau", "EV Lindau"),
    "EC Schongau": ("Schongau", "EC Schongau"),
    "EV Sonthofen": ("Sonthofen", "EV Sonthofen"),
    "Würzburg": ("Würzburg", "Wuerzburg"),
    "EV Oberstdorf": ("Oberstdorf", "EV Oberstdorf"),
    "EHC Fürstenfeldbruck": ("Fürstenfeldbruck", "FFB"),
    "EV Ravensburg": ("Ravensburg", "EV Ravensburg"),
    "SC Reichersbeuern": ("Reichersbeuern", "SC Reichersbeuern"),
    "Augsburger EV": ("Augsburg", "AEV"),
    "ESC Kempten": ("Kempten", "ESC Kempten"),
    "EC Peißenberg": ("Peißenberg", "Peissenberg", "EC Peißenberg"),
    "EC Dachau": ("Dachau", "EC Dachau"),
    "EV Waldkraiburg": ("Waldkraiburg",),
    "DEC Inzell": ("Inzell", "DEC Inzell Frillensee"),
    "München/Germering": ("München/Germering", "Germering"),
    "ECDC Memmingen": ("Memmingen", "MM"),
}


def norm(text: str) -> str:
    """Casefolded, punctuation (except the joint-team slash) and extra spaces removed."""
    t = text.casefold().replace("ß", "ss")
    t = re.sub(r"[^\w/ ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


class AliasTable:
    def __init__(self, extra: Callable[[], Mapping[str, Iterable[str]]] | None = None):
        self.extra = extra

    def _library(self) -> list[tuple[str, str, list[str]]]:
        """The plug-in clubs as ``(name, abbreviation, aliases)``. A club's texts are a list (all aliases, the
        abbreviation is not known) or ``{"abbr": str, "aliases": [str, ...]}`` (the team library)."""
        out: list[tuple[str, str, list[str]]] = []
        if self.extra is not None:
            try:
                # self.extra is the team library alias callable, not a Django QuerySet.extra()
                for name, texts in self.extra().items():  # nosemgrep
                    abbr, texts = (texts.get("abbr") or "", texts.get("aliases") or []) if isinstance(texts, Mapping) else ("", texts)
                    out.append((name, abbr if isinstance(abbr, str) else "", [a for a in texts if isinstance(a, str)]))
            except Exception:       # a broken plug-in source never breaks the plan
                return []
        return out

    def _index(self) -> dict[str, str]:
        """Every spelling to its club; the library's last, so they win. A spelling with another club type than its club's name
        ("EV Nordstadt" for "EHC Nordstadt") is no spelling of it, and a town alone is none while two clubs of the town with
        different types are known (#595 AC2: the town alone is not enough)."""
        lib = self._library()
        clubs = [(name, "", aliases) for name, aliases in CLUBS.items()] + [(name, abbr, (abbr, *aliases)) for name, abbr, aliases in lib]
        towns = town_types(name for name, _, _ in clubs)
        idx: dict[str, str] = {}
        for name, abbr, aliases in clubs:
            idx[norm(name)] = name
            for a in aliases:
                if norm(a) and not other_club(a, name, abbr) and not town_alone(a, towns):
                    idx[norm(a)] = name
        return idx

    def index(self) -> dict[str, str]:
        """``{normalised spelling: club name}`` of every club, the library's included (the HockeyOnline matcher's table)."""
        return self._index()

    def home(self) -> tuple[frozenset[str], str]:
        """The home club, decided once: ``(names, display)``. The home club is ONE club: the library club whose name
        (preferred) or abbreviation is a built-in spelling of ESV Türkheim, the first by name when several match; else
        the built-in club. ``names`` are the club names its spellings resolve to (the chosen club, and the built-in
        name while the library does not take it over); another library club that merely carries "TUR" or "Türkheim" as
        an alias is not the home club. ``display`` is the chosen club's name."""
        spell = {norm(a) for a in (HOME_CLUB, *CLUBS[HOME_CLUB])}
        ranked = sorted((0 if norm(name) in spell else 1, name) for name, abbr, _ in self._library()
                        if norm(name) in spell or (norm(abbr) and norm(abbr) in spell))
        if not ranked:
            return frozenset({HOME_CLUB}), HOME_CLUB
        shown = ranked[0][1]
        return frozenset({shown, HOME_CLUB}), shown

    def resolve(self, text: str) -> str | None:
        """The club name for a spelling, or None. Exact (normalised) match only."""
        return self._index().get(norm(text))
