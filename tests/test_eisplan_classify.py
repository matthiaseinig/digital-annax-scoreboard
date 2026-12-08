"""Title classification, suggested modes (real preset keys), teams and the pluggable alias table."""
import pytest

from stadionuhr.eisplan.aliases import AliasTable
from stadionuhr.eisplan.classify import CLASS_PRESET, CUP_PRESET, FRIENDLY_PRESET, classify
from stadionuhr.presets import PRESETS


def test_every_suggested_preset_exists():
    assert set(CLASS_PRESET.values()) | {CUP_PRESET, FRIENDLY_PRESET} <= set(PRESETS)


@pytest.mark.parametrize("title,cls,preset,home,away,faceoff", [
    ("Spieltermin: U11 ESVT - Buchloe Spielbeginn: 10:30", "U11", "DEB_U11_A", "ESV Türkheim", "EV Buchloe", "10:30"),
    ("Spieltermin: U13 ESVT - Kaufbeuren 2 (Spielbeginn: 12:30)", "U13", "DEB_U13", "ESV Türkheim",
     "ESV Kaufbeuren 2", "12:30"),
    ("FS-Spieltermin: Senioren ESVT - ERZiel Echtbruck Spielbeginn: 19:30", "Senioren", "DEB_SENIOR",
     "ESV Türkheim", "ERC Lechbruck", "19:30"),
    ("Spieltermin: U15 ESVT - Lechbruck", "U15", "DEB_U15", "ESV Türkheim", "ERC Lechbruck", None),
    ("Spieltermin: U9 EVBW - ESVT", "U9", "DEB_U9_A", "ESV Türkheim", "EV Bad Wörishofen", None),   # club is home
    ("Spieltermin: U17 ESVT - Ulm/Burgau", "U17", "DEB_U17", "ESV Türkheim", "Ulm/Burgau", None),   # joint team kept
    ("Spieltermin: U13 ESVT - Unbekannter EC", "U13", "DEB_U13", "ESV Türkheim", "Unbekannter EC", None),
    ("Vorbereitungsspiel Senioren ESVT - Lindau", "Senioren", "FRIENDLY", "ESV Türkheim", "EV Lindau", None),
    ("Senioren PlayOff VF ESVT - Lindau", "Senioren", "DEB_SENIOR", "ESV Türkheim", "EV Lindau", None),
    # team suffixes of an age class (docs/EISPLAN-ANALYSE.md): the class keeps its suffix, the preset is the base class
    ("Spieltermin: U11B ESVT - Buchloe 1b Spielbeginn: 10:15", "U11B", "DEB_U11_A", "ESV Türkheim", "EV Buchloe",
     "10:15"),
    ("Spieltermin: U11C EVBW - ESVT", "U11C", "DEB_U11_A", "ESV Türkheim", "EV Bad Wörishofen", None),
    ("Spieltermin: U9A ESVT - Kaufbeuren (Spielbeginn: 9:00)", "U9A", "DEB_U9_A", "ESV Türkheim", "ESV Kaufbeuren",
     "09:00"),
    ("Spieltermin: u13b ESVT - Lindau", "U13B", "DEB_U13", "ESV Türkheim", "EV Lindau", None),
])
def test_games(title, cls, preset, home, away, faceoff):
    c = classify(title)
    assert (c.type, c.mode_kind, c.age_class, c.mode) == ("game", "game", cls, preset)
    assert (c.home, c.away, c.faceoff, c.highlight) == (home, away, faceoff, True)


def test_tournaments():
    c = classify("Spieltermin: U11 Turnier (ESVT,EVBW,Buchloe,Ulm) Spielbeginn: 09:30")
    assert (c.type, c.mode, c.age_class, c.faceoff) == ("tournament", "DEB_U11_A", "U11", "09:30")
    assert c.teams == ["ESV Türkheim", "EV Bad Wörishofen", "EV Buchloe", "EV Ulm"]
    assert classify("Spieltermin: U15 ESVT (Turnier - A, B, C)").teams == ["A", "B", "C"]
    c = classify("U9 Turnier")
    assert (c.type, c.mode, c.teams) == ("tournament", "DEB_U9_A", [])
    assert classify("LTP-Turnier").mode_kind is None            # no age class: nothing to suggest


def test_cups():
    c = classify("Penalty Cup: Eisbaeren - Pinguine")
    assert (c.type, c.mode, c.home, c.away) == ("cup", "HOBBY_2X30", "Eisbaeren", "Pinguine")
    assert classify("Hobby Cup").mode == "HOBBY_2X30" and classify("Blocker Celtics Cup").type == "cup"


@pytest.mark.parametrize("title,type_,kind", [
    ("Publikumslauf", "public", "free"), ("Öffentlicher Lauf", "public", "free"),
    ("Schlittschuhnacht", "party", "disco"), ("Eisdisco", "party", "disco"),
    ("Ausweichtermin U13", "reserve", None),
    ("U13 Training", "training", "training"), ("U11 - Training", "training", "training"), ("Torwarttraining", "training", "training"),
    ("Training Gruppe 2", "training", "training"), ("Trainingsspiel intern", "training", None), ("Trainings-Spiel", "training", None), ("TRAININGSPIEL", "training", None), ("Training spiel U13", "training", None), ("Hobbyeis Mitte", "training", None), ("Vermietung", "training", None),
    ("Eislaufschule Gruppe 3", "training", "figure"), ("Eiskunstlauf", "training", "figure"),
    ("Eiskunstlauf - Training", "training", "figure"), ("EISKUNSTLAUF Kür", "training", "figure"),
    ("Eislaufschule", "training", "figure"), ("Eistanz", "training", None), ("", "training", None),
])
def test_other_types(title, type_, kind):
    c = classify(title)
    assert (c.type, c.mode_kind, c.mode, c.highlight) == (type_, kind, None, kind is not None)


def test_alias_table_is_pluggable_and_library_wins():
    assert AliasTable().resolve("ESVT") == "ESV Türkheim"
    assert AliasTable().resolve("erziel echtbruck") == "ERC Lechbruck"
    lib = {"ESV Türkheim": ["Türkheim Stars"], "Neuer EC": ["NEC", "Buchloe"]}
    t = AliasTable(lambda: lib)
    assert t.resolve("Türkheim Stars") == "ESV Türkheim" and t.resolve("NEC") == "Neuer EC"
    assert t.resolve("Buchloe") == "Neuer EC"                              # the library overrides the built-in table
    assert classify("Spieltermin: U13 ESVT - NEC", t).away == "Neuer EC"

    def broken():
        raise RuntimeError("library down")
    assert AliasTable(broken).resolve("EVBW") == "EV Bad Wörishofen"       # a failing source never breaks the plan


@pytest.mark.parametrize("title,cls", [
    ("U11B Training", "U11B"), ("U9A Training", "U9A"), ("Ausweichtermin U11C", "U11C"), ("U11 Training", "U11"),
    ("U110 Training", None), ("U11BC Training", None), ("BU11 Training", None)])
def test_age_class_with_team_suffix(title, cls):
    assert classify(title).age_class == cls


def test_suffixed_tournament_suggests_the_base_class():
    c = classify("U11B Turnier (ESVT, Ulm)")
    assert (c.type, c.age_class, c.mode, c.teams) == ("tournament", "U11B", "DEB_U11_A", ["ESV Türkheim", "EV Ulm"])


def lib(*clubs):
    """A table fed by library clubs like the server does: {name: {"abbr", "aliases"}}."""
    return AliasTable(extra=lambda: {c["name"]: {"abbr": c.get("abbr") or "", "aliases": c.get("aliases", [])} for c in clubs})


def test_home_club_is_decided_by_identity_not_by_display_string():
    # the library club "Türkheim" (abbr ESVT) is the home club: it wins over the built-in "ESV Türkheim" for display
    table = lib({"name": "Türkheim", "abbr": "ESVT"})
    c = classify("Spieltermin: U15 EV Buchloe - ESVT", table)
    assert (c.home, c.away) == ("Türkheim", "EV Buchloe")
    c = classify("Spieltermin: U15 ESVT - EV Buchloe", table)
    assert (c.home, c.away) == ("Türkheim", "EV Buchloe")
    # every spelling of the home club is the home club
    for spelling in ("ESV Türkheim", "Türkheim", "ESVT", "TUR", "tuerkheim"):
        c = classify(f"Spieltermin: U13 Kaufbeuren 2 - {spelling}", table)
        assert (c.home, c.away) == ("Türkheim", "ESV Kaufbeuren 2"), spelling


def test_a_library_alias_of_the_home_club_is_home_too():
    table = lib({"name": "TSV Heimat", "abbr": "TUR", "aliases": ["Heimat Club"]})     # matches the built-in "TUR"
    c = classify("Spieltermin: U13 Ulm - Heimat Club", table)
    assert (c.home, c.away) == ("TSV Heimat", "EV Ulm")


def test_without_a_library_the_built_in_name_is_shown():
    c = classify("Spieltermin: U9 EVBW - ESVT")
    assert (c.home, c.away) == ("ESV Türkheim", "EV Bad Wörishofen")


def test_a_club_that_only_carries_the_home_abbreviation_as_an_alias_never_becomes_home():
    assert AliasTable(lambda: {"EHC Turmfalken": ["TUR"]}).home()[1] == "ESV Türkheim"      # a plain list: aliases only
    table = lib({"name": "EHC Turmfalken", "aliases": ["TUR"]})          # TUR is an alias there, not its abbreviation
    assert table.home() == (frozenset({"ESV Türkheim"}), "ESV Türkheim")
    c = classify("Spieltermin: U13 Ulm - ESV Türkheim", table)
    assert (c.home, c.away) == ("ESV Türkheim", "EV Ulm")
    c = classify("Spieltermin: U13 EHC Turmfalken - EV Ulm", table)
    assert (c.home, c.away) == ("EHC Turmfalken", "EV Ulm")             # a guest club, not the home club
    table = lib({"name": "EHC Turmfalken", "aliases": ["Türkheim"]})
    assert table.home()[1] == "ESV Türkheim"


def test_two_library_clubs_for_the_home_club_decide_deterministically():
    a, b = {"name": "Türkheim B", "abbr": "TUR"}, {"name": "Türkheim A", "abbr": "ESVT"}
    assert lib(a, b).home()[1] == lib(b, a).home()[1] == "Türkheim A"      # first by name, in either order
    named = {"name": "ESV Türkheim", "abbr": "XYZ"}
    assert lib(a, b, named).home()[1] == "ESV Türkheim"                    # a name match beats an abbreviation match
    assert lib(a, b).home()[0] == frozenset({"Türkheim A", "ESV Türkheim"})


def test_senioren_slots_are_always_deb_senioren_253():
    assert classify("Spieltermin: Senioren ESVT - Lindau").mode == "DEB_SENIOR"
    assert classify("Senioren PlayOff VF ESVT - Lindau").mode == "DEB_SENIOR"
    assert classify("Vorbereitungsspiel Senioren ESVT - Lindau").mode == "FRIENDLY"      # a friendly keeps its mode


def test_the_celtics_default_has_a_15_minute_intermission_253():
    assert PRESETS[classify("Spieltermin: Senioren ESVT - Lindau").mode].intermission_minutes == 15
