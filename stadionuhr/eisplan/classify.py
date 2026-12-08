"""Title to type, suggested mode and teams (approach of hockey-online: lowercase substring rules, first match wins;
patterns and examples in docs/EISPLAN-ANALYSE.md).

Types: ``party`` (Schlittschuhnacht), ``public`` (Publikumslauf), ``reserve`` (Ausweichtermin), ``cup`` (Penalty Cup,
Celtics Cup, Hobby Cup), ``tournament`` (youth tournament days), ``game`` (Spieltermin, friendlies, playoffs),
``training`` (everything else: training and rentals).

``mode_kind`` is what the panel starts: ``game`` (with ``mode`` = a key of presets.PRESETS), ``disco`` (Eisdisco),
``free`` (Freier Lauf), ``figure`` (Eiskunstlauf, also Eislaufschule), ``training`` (a title with "Training", the Training mode of the Start page) or None (rentals and the rest). Home and away are the team names to prefill (ESVT is the home club).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..teams import NAME_MAX
from .aliases import AliasTable

CLASS_PRESET = {"U7": "DEB_U7", "U9": "DEB_U9_A", "U11": "DEB_U11_A", "U13": "DEB_U13", "U15": "DEB_U15",
                "U17": "DEB_U17", "U20": "DEB_U20", "Senioren": "DEB_SENIOR"}     # always DEB Senioren (15 min break), whatever the Celtics tile default is (#253)
CUP_PRESET = "HOBBY_2X30"
FRIENDLY_PRESET = "FRIENDLY"

# an age class with an optional team letter (U11B, U11C, U9A: docs/EISPLAN-ANALYSE.md); the letter picks the team, the
# preset comes from the base class
CLASS_RE = re.compile(r"(?<![\w])U ?(7|9|11|13|15|17|20)([A-D])?(?![\w])", re.IGNORECASE)
SENIOR_RE = re.compile(r"senioren|herren", re.IGNORECASE)
FACEOFF_RE = re.compile(r"spielbeginn\s*:?\s*(\d{1,2})[:.](\d{2})", re.IGNORECASE)
PAREN_RE = re.compile(r"\(([^()]*)\)")
VS_RE = re.compile(r"\s(?:-|vs\.?|gegen)\s", re.IGNORECASE)


@dataclass(frozen=True)
class Classified:
    type: str
    mode_kind: str | None = None
    mode: str | None = None
    age_class: str | None = None
    home: str | None = None
    away: str | None = None
    teams: list[str] = field(default_factory=list)
    faceoff: str | None = None       # "HH:MM" from "Spielbeginn: HH:MM"
    home_text: str | None = None     # the spelling of the title that gave ``home`` / ``away`` (an alias once the user confirms)
    away_text: str | None = None

    @property
    def highlight(self) -> bool:
        return self.mode_kind is not None


def age_class(title: str) -> str | None:
    """``U11``, ``U11B`` (team letter kept, upper case), ``Senioren`` or None."""
    m = CLASS_RE.search(title)
    if m:
        return f"U{m.group(1)}{(m.group(2) or '').upper()}"
    return "Senioren" if SENIOR_RE.search(title) else None


def class_preset(cls: str | None) -> str | None:
    """The preset of an age class; a team letter does not change it (U11B plays like U11)."""
    if cls is None:
        return None
    return CLASS_PRESET.get(cls.rstrip("ABCD") if cls.startswith("U") else cls)


def faceoff(title: str) -> str | None:
    m = FACEOFF_RE.search(title)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return f"{int(m.group(1)):02d}:{m.group(2)}"


NOISE_RE = re.compile(r"\b(?:fs-)?spieltermin\b|\bvorbereitungsspiel\b|\bfreundschaftsspiel\b|\bplay-?off\b|"
                      r"\b(?:viertel|halb|achtel)?finale\b|\bvf\b|\babstieg\b|\bsenioren\b|\bherren\b", re.IGNORECASE)
GAME_WORD_RE = re.compile(r"\b(?:vs\.?|gegen)\b|\besvt\s+-\s+\S", re.IGNORECASE)


def _matchup_text(title: str) -> str:
    """The part with the two teams: without "Spielbeginn...", brackets, class, and the words around them."""
    t = re.sub(r"\(?\s*spielbeginn.*$", "", title, flags=re.IGNORECASE)
    t = PAREN_RE.sub(" ", t)
    t = t.split(":", 1)[1] if ":" in t else t          # "Spieltermin: ..." / "Penalty Cup: ..." prefix
    t = NOISE_RE.sub(" ", CLASS_RE.sub(" ", t))
    return re.sub(r"\s+", " ", t).strip(" -:")


def _team(text: str, table: AliasTable) -> str | None:
    text = text.strip(" -:,.")
    if not text:
        return None
    return table.resolve(text) or text[:NAME_MAX].rstrip()


def _split_teams(title: str, table: AliasTable) -> tuple[str | None, str | None, str | None, str | None]:
    """``(home, away, home spelling, away spelling)``; the spellings are the title's own texts, the club is home."""
    parts = VS_RE.split(f" {_matchup_text(title)} ", maxsplit=1)
    if len(parts) != 2:
        return None, None, None, None
    a, b = _team(parts[0], table), _team(parts[1], table)
    if not a or not b:
        return None, None, None, None
    ta, tb = parts[0].strip(" -:,."), parts[1].strip(" -:,.")
    names, shown = table.home()
    a_home, b_home = a in names, b in names
    if a_home:
        a = shown
    if b_home:
        b = shown
    if b_home and not a_home:
        a, b, ta, tb = b, a, tb, ta          # the club is always the home team (the feed is the home rink's plan)
    return a, b, ta, tb


def _tournament_teams(title: str, table: AliasTable) -> list[str]:
    out: list[str] = []
    for inner in PAREN_RE.findall(title):
        inner = re.sub(r"^\s*(end)?turnier\s*[-:]?\s*", "", inner, flags=re.IGNORECASE)
        if re.match(r"\s*spielbeginn", inner, re.IGNORECASE):
            continue
        for tok in re.split(r"[,;]", inner):
            name = _team(tok, table)
            if name and name not in out:
                out.append(name)
    return out


def classify(title: str, table: AliasTable | None = None) -> Classified:
    table = table or AliasTable()
    low = title.casefold()
    cls, fo = age_class(title), faceoff(title)
    if "schlittschuhnacht" in low or "eisdisco" in low:
        return Classified("party", "disco")
    if "publikum" in low or "öffentlicher lauf" in low or "oeffentlicher lauf" in low:
        return Classified("public", "free")
    if "eiskunstlauf" in low or "eislaufschule" in low:        # a training or school slot that runs music (issue #20)
        return Classified("training", "figure", age_class=cls)
    if "ausweichtermin" in low:
        return Classified("reserve", age_class=cls)
    if any(k in low for k in ("penalty cup", "celtics cup", "hobby cup")):
        a, b, ta, tb = _split_teams(title, table)
        return Classified("cup", "game", CUP_PRESET, home=a, away=b, faceoff=fo, home_text=ta, away_text=tb)
    if "turnier" in low:
        return Classified("tournament", "game" if cls else None, class_preset(cls), age_class=cls,
                          teams=_tournament_teams(title, table), faceoff=fo)
    friendly = "vorbereitungsspiel" in low or "freundschaft" in low
    if "spieltermin" in low or friendly or "playoff" in low or "play-off" in low or GAME_WORD_RE.search(title):
        a, b, ta, tb = _split_teams(title, table)
        preset = FRIENDLY_PRESET if friendly and cls in (None, "Senioren") else class_preset(cls)
        return Classified("game", "game", preset, age_class=cls, home=a, away=b, faceoff=fo,
                          home_text=ta, away_text=tb)
    squeezed = re.sub(r"[\s-]+", "", low)           # "Trainings-Spiel", "Training spiel": a game, not a training
    if "training" in low and "trainingsspiel" not in squeezed and "trainingspiel" not in squeezed:       # "U13 Training", "Torwarttraining": the Training mode (music, no game clock), as the Start tile
        return Classified("training", "training", age_class=cls)
    return Classified("training", age_class=cls)
