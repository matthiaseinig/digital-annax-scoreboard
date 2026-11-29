"""Club abbreviation and aliases, home and away colour per club, per-game jersey choice and the clash hint
(stadionuhr/teams.py, POST /api/team/{side}, PATCH /api/teams/{club_id}, POST /api/teams/clash/switch). Teams and colours
stay editable at any time."""
import json
import logging
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stadionuhr import teams
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import DEFAULT_TEAM_COLORS, Scoreboard
from stadionuhr.transport import MockTransport

RED, BLUE, WHITE = "#c8102e", "#0b2a5b", "#eef4f9"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        self.t += 1
        return self.t


def lib(path=None):
    return teams.TeamLibrary(path, clock=Clock())


# ---- library: colours ------------------------------------------------------------------------------
def test_colour_distance_and_clash():
    assert teams.color_distance(RED, RED) == 0
    assert teams.color_distance("#000000", "#ffffff") > 600
    assert teams.colors_clash(RED, "#c81030") and teams.colors_clash("#101010", "#1a1a1a")
    assert not teams.colors_clash(RED, WHITE) and not teams.colors_clash(BLUE, WHITE)


def test_the_default_away_jersey_contrasts_with_home():
    assert teams.contrasting("#101010") == WHITE and teams.contrasting("#ffffff") == BLUE
    L = lib()
    e = L.remember("Adler", color=RED)
    assert e["color_away"] == teams.contrasting(RED) and not teams.colors_clash(e["color"], e["color_away"])


def test_an_explicit_away_colour_is_kept_and_a_later_remember_without_it_leaves_it():
    L = lib()
    L.remember("Adler", color=RED, color_away="#00aa00")
    e = L.remember("Adler", abbr="ADL")           # an edit that sends no colours
    assert e["color_away"] == "#00aa00" and e["color"] == RED
    assert L.remember("Adler", color_away="#112233")["color_away"] == "#112233"
    with pytest.raises(ValueError):
        L.remember("Adler", color_away="red")


def test_an_older_file_without_away_colour_gets_a_default_saved_at_once(tmp_path):
    p = tmp_path / "teams.json"
    p.write_text(json.dumps({"version": 1, "teams": [{"id": "aaaaaaaaaaaa", "name": "Adler", "short": "", "color": RED,
                                                     "crest": None, "ho_team_id": None, "used_at": 1.0}]}), encoding="utf-8")
    e = lib(p).all()[0]
    assert e["color_away"] == teams.contrasting(RED) and e["abbr"] == "" and e["aliases"] == []
    saved = json.loads(p.read_text())["teams"][0]
    assert saved["color_away"] == e["color_away"] and saved["abbr"] == "" and saved["aliases"] == []


# ---- library: abbreviation and aliases -------------------------------------------------------------
def test_find_club_by_abbreviation_or_alias_exact_and_folded():
    L = lib()
    L.remember("ESV Türkheim", short="ESVT", abbr="TUR", aliases=["ESV Tuerkheim", "ESVT"])
    L.remember("Kaufbeuren", abbr="ESVK")
    assert L.find_club("tur")["name"] == "ESV Türkheim"
    assert L.find_club(" ESV  Türkheim2 ") is None
    assert L.find_club("esv tuerkheim")["name"] == "ESV Türkheim"       # umlaut folded
    assert L.find_club("ESVK")["name"] == "Kaufbeuren"
    assert L.find_club("") is None and L.find_club("Türkheim") is None   # never the name, never fuzzy


def test_the_most_recently_used_club_wins_a_shared_alias():
    L = lib()
    L.remember("Club A", aliases=["X1"])
    L.remember("Club B", aliases=["X1"])
    assert L.find_club("x1")["name"] == "Club B"
    L.remember("Club A")
    assert L.find_club("x1")["name"] == "Club A"


def test_aliases_are_cleaned_capped_and_never_repeat_the_abbreviation():
    out = teams.clean_aliases(["  a  b ", "A B", "", "TUR", "x" * 100, None, "c"], abbr="tur")
    assert out == ["a b", "x" * teams.ALIAS_MAX, "c"]
    assert len(teams.clean_aliases([f"n{i}" for i in range(50)])) == teams.ALIASES_MAX
    assert teams.clean_aliases("nope") == []


def test_add_alias_after_a_confirmed_match(tmp_path):
    p = tmp_path / "teams.json"
    L = lib(p)
    e = L.remember("ESV Türkheim", short="ESVT", abbr="TUR")
    used = e["used_at"]
    got = L.add_alias(e["id"], "ESV Tuerkheim 1b")
    assert got["aliases"] == ["ESV Tuerkheim 1b"] and got["used_at"] == used          # order of use unchanged
    assert lib(p).get(e["id"])["aliases"] == ["ESV Tuerkheim 1b"]                    # persisted
    for same in ("esv tuerkheim 1b", "TUR", "ESV Türkheim", "ESVT", "", "  "):
        assert L.add_alias(e["id"], same)["aliases"] == ["ESV Tuerkheim 1b"]
    assert L.add_alias("nonexistent", "x") is None
    assert L.add_alias(L.get(e["id"]), "ESVT2")["aliases"][-1] == "ESVT2"            # an entry works as well as an id


def test_add_alias_keeps_the_entry_when_the_write_fails(tmp_path, monkeypatch):
    L = lib(tmp_path / "teams.json")
    e = L.remember("Adler")
    monkeypatch.setattr(L, "_save", lambda: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        L.add_alias(e["id"], "ADL")
    assert L.get(e["id"])["aliases"] == []


# ---- API ---------------------------------------------------------------------------------------------
@pytest.fixture
def rig(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})
    with TestClient(app) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        yield c, engine, tmp_path


def entry(tmp_path, name):
    return next(e for e in json.loads((tmp_path / "teams.json").read_text())["teams"] if e["name"] == name)


def club_id(c, side):
    """The club on ``side`` as the state names it (the id an explicit library edit names)."""
    return c.get("/api/state").json()[side]["club_id"]


def lib_edit(c, side, **fields):
    """The explicit library edit of the club on ``side`` (PATCH /api/teams/{club_id}); the response."""
    return c.patch(f"/api/teams/{club_id(c, side)}", json=fields)


def club(c, side, name, home, away=None):
    """A club named on the board in ``home`` colour; ``away`` saved explicitly as its away colour (a club named on the
    board has none). The side keeps wearing the home jersey."""
    c.post(f"/api/team/{side}", json={"name": name, "color": home}).raise_for_status()
    if away:
        lib_edit(c, side, color_away=away).raise_for_status()


def test_abbr_and_aliases_are_saved_in_the_library_and_shown_in_the_state(rig):
    c, _, tmp = rig
    c.post("/api/team/home", json={"name": "ESV Türkheim"}).raise_for_status()
    r = lib_edit(c, "home", abbr=" TUR ", aliases=["ESVT", " ESV  Türkheim 1b "]).json()   # In der Bibliothek speichern
    s = r["state"]
    assert r["team"]["abbr"] == "TUR" and r["team"]["id"] == s["home"]["club_id"]
    assert s["home"]["abbr"] == "TUR" and s["home"]["aliases"] == ["ESVT", "ESV Türkheim 1b"]
    e = entry(tmp, "ESV Türkheim")
    assert e["abbr"] == "TUR" and e["aliases"] == ["ESVT", "ESV Türkheim 1b"]
    s = c.post("/api/team/home", json={"color": RED}).json()          # an edit that sends neither keeps them
    assert s["home"]["abbr"] == "TUR" and s["home"]["aliases"] == ["ESVT", "ESV Türkheim 1b"]
    s = lib_edit(c, "home", aliases=[]).json()["state"]
    assert s["home"]["abbr"] == "TUR" and s["home"]["aliases"] == []
    before = entry(tmp, "ESV Türkheim")
    for bad in ({"abbr": "x" * 9}, {"aliases": ["a"] * 21}, {"aliases": ["a" * 49]}, {"short": "x" * 6},
                {"color_home": "red"}, {"color_away": "#12345"}, {"abbr": None}, {"name": "Neu"}, {"crest": None}):
        assert lib_edit(c, "home", **bad).status_code == 422, bad
    assert entry(tmp, "ESV Türkheim") == before


@pytest.mark.parametrize("field,value", [("library", True), ("library_color", "home"), ("abbr", "TUR"),
                                         ("aliases", ["ESVT"]), ("club", None)])
def test_the_side_route_refuses_every_library_field(rig, field, value):
    """Design A: the board side request never writes library fields; sending one is 422 and changes nothing."""
    c, _, tmp = rig
    c.post("/api/team/home", json={"name": "Adler", "color": RED}).raise_for_status()
    before, side = entry(tmp, "Adler"), worn(c)
    r = c.post("/api/team/home", json={"name": "Adler", "short": "ADL", field: value})
    assert r.status_code == 422, r.text
    assert entry(tmp, "Adler") == before and worn(c) == side


def test_the_library_listing_carries_abbr_aliases_and_away_colour(rig):
    c, _, _ = rig
    c.post("/api/team/home", json={"name": "Adler"}).raise_for_status()
    lib_edit(c, "home", abbr="ADL").raise_for_status()
    row = next(r for r in c.get("/api/teams").json() if r["name"] == "Adler")
    assert row["abbr"] == "ADL" and row["aliases"] == [] and row["color_away"] is None     # named on the board: no away yet
    lib_edit(c, "home", color_away=BLUE).raise_for_status()
    row = next(r for r in c.get("/api/teams").json() if r["name"] == "Adler")
    assert row["color_away"] == BLUE


def test_teams_and_colours_are_editable_at_any_time_without_touching_score_or_clock(rig):
    c, engine, _ = rig
    c.post("/api/pregame/begin").raise_for_status()
    c.post("/api/team/home", json={"name": "Adler", "color": RED}).raise_for_status()
    c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
    c.post("/api/clock/toggle").raise_for_status()
    s = c.post("/api/team/guest", json={"name": "Haie", "color": BLUE}).json()       # clock running, goal scored
    assert (s["home"]["score"], s["clock"]["running"]) == (1, True)
    assert s["guest"]["name"] == "Haie" and s["guest"]["color"] == BLUE
    c.post("/api/clock/toggle").raise_for_status()
    s = c.post("/api/team/home", json={"name": "Adler Mannheim", "color": "#112233"}).json()
    assert s["home"]["name"] == "Adler Mannheim" and s["home"]["color"] == "#112233" and s["home"]["score"] == 1
    c.post("/api/period/end").raise_for_status()
    assert c.post("/api/team/home", json={"color": "#445566"}).status_code == 200    # intermission too


def test_the_teams_page_is_reachable_after_the_game_ended(rig):
    c, engine, _ = rig
    c.post("/api/pregame/begin").raise_for_status()
    c.post("/api/game/end").raise_for_status()
    assert c.get("/api/state").json()["phase"] == "final"
    s = c.post("/api/team/guest", json={"name": "Haie", "color": BLUE}).json()
    assert s["guest"]["name"] == "Haie" and s["guest"]["color"] == BLUE


# ---- jersey ------------------------------------------------------------------------------------------
def test_jersey_home_away_custom(rig):
    c, engine, tmp = rig
    club(c, "home", "Adler", RED, away=WHITE)
    s = c.get("/api/state").json()
    away = entry(tmp, "Adler")["color_away"]
    assert away == WHITE and s["home"]["jersey"] == "home" and s["home"]["jerseys"] == {"home": RED, "away": away}
    s = c.post("/api/team/home", json={"jersey": "away"}).json()
    assert s["home"]["color"] == away and s["home"]["jersey"] == "away"
    assert entry(tmp, "Adler")["color"] == RED                                         # the library keeps the home colour
    s = c.post("/api/team/home", json={"jersey": "home"}).json()
    assert s["home"]["color"] == RED and s["home"]["jersey"] == "home"
    s = c.post("/api/team/home", json={"color": "#336699", "jersey": "custom"}).json()  # only for this game
    assert s["home"]["color"] == "#336699" and s["home"]["jersey"] == "custom"
    e = entry(tmp, "Adler")
    assert e["color"] == RED and e["color_away"] == away                               # library untouched
    assert c.post("/api/team/home", json={"jersey": "gold"}).status_code == 422


def test_a_colour_edit_while_the_away_jersey_is_on_changes_the_away_colour_only_when_saved(rig):
    """Changed: a colour edit alone is a one-game colour; PATCH /api/teams/{id} saves it explicitly
    (the one-game colour stays on the side until the jersey is picked)."""
    c, _, tmp = rig
    club(c, "guest", "Haie", BLUE, away=WHITE)
    c.post("/api/team/guest", json={"jersey": "away"}).raise_for_status()
    s = c.post("/api/team/guest", json={"color": "#228833"}).json()
    e = entry(tmp, "Haie")
    assert s["guest"]["color"] == "#228833" and s["guest"]["jersey"] == "custom" and e["color_away"] == WHITE
    s = lib_edit(c, "guest", color_away="#228833").json()["state"]
    e = entry(tmp, "Haie")
    assert (s["guest"]["jersey"], s["guest"]["color"]) == ("custom", "#228833")
    assert e["color_away"] == "#228833" and e["color"] == BLUE
    s = c.post("/api/team/guest", json={"jersey": "away"}).json()
    assert (s["guest"]["jersey"], s["guest"]["color"]) == ("away", "#228833")


def test_jersey_of_a_team_without_name_is_refused(rig):
    c, _, _ = rig
    r = c.post("/api/team/home", json={"jersey": "away"})
    assert r.status_code == 409


def test_picking_a_team_from_the_library_puts_the_home_jersey_on(rig):
    c, _, _ = rig
    club(c, "home", "Adler", RED, away=WHITE)
    c.post("/api/team/home", json={"jersey": "away"}).raise_for_status()
    row = next(r for r in c.get("/api/teams").json() if r["name"] == "Adler")
    s = c.post("/api/team/guest/library", json={"id": row["id"]}).json()
    assert s["guest"]["color"] == RED and s["guest"]["jersey"] == "home"


# ---- clash -------------------------------------------------------------------------------------------
def test_color_clash_flag_and_switch(rig):
    c, _, _ = rig
    c.post("/api/team/home", json={"name": "Adler", "color": RED}).raise_for_status()
    club(c, "guest", "Haie", "#c81030", away=WHITE)
    s = c.get("/api/state").json()
    assert s["color_clash"] is True
    s = c.post("/api/teams/clash/switch").json()         # the guest changes to its away jersey
    assert s["color_clash"] is False and s["guest"]["jersey"] == "away" and s["home"]["color"] == RED


def test_no_clash_means_the_switch_changes_nothing(rig):
    c, _, _ = rig
    c.post("/api/team/home", json={"name": "Adler", "color": RED}).raise_for_status()
    c.post("/api/team/guest", json={"name": "Haie", "color": BLUE}).raise_for_status()
    before = c.get("/api/state").json()
    s = c.post("/api/teams/clash/switch").json()
    assert s["color_clash"] is False and s["guest"]["color"] == before["guest"]["color"]


def dark_club(c, side, name, away="#151515"):
    """A club whose home jersey is near black and whose away jersey is set to near black too (so it does not help)."""
    club(c, side, name, "#101010", away=away)


def test_the_switch_falls_back_to_the_home_team_when_the_guest_has_nothing_better(rig):
    c, _, _ = rig
    club(c, "home", "Adler", "#101010", away=WHITE)
    dark_club(c, "guest", "Haie")
    assert c.get("/api/state").json()["color_clash"] is True
    s = c.post("/api/teams/clash/switch").json()
    assert s["color_clash"] is False and s["home"]["jersey"] == "away" and s["guest"]["jersey"] == "home"


def test_the_switch_is_409_when_no_jersey_helps(rig):
    c, _, _ = rig
    dark_club(c, "home", "Adler")
    dark_club(c, "guest", "Haie")
    before = c.get("/api/state").json()
    assert before["color_clash"] is True
    r = c.post("/api/teams/clash/switch")
    assert r.status_code == 409
    after = c.get("/api/state").json()
    assert (after["home"]["color"], after["guest"]["color"]) == (before["home"]["color"], before["guest"]["color"])


def test_no_clash_by_default(rig):
    c, _, _ = rig
    assert c.get("/api/state").json()["color_clash"] is False      # the side defaults differ


# ---- review finding (26d4775) -------------------------------------------------------------------
def worn(c, side="home"):
    return c.get("/api/state").json()[side]


@pytest.mark.parametrize("jersey", ["away", "custom"])
def test_a_case_correction_of_the_same_club_keeps_the_jersey_and_the_library_colours(rig, jersey):
    """F1: the colour worn as away or one-game colour never becomes the club's home colour."""
    c, _, tmp = rig
    club(c, "home", "Adler", RED, away=WHITE)
    before = entry(tmp, "Adler")
    body = {"jersey": "away"} if jersey == "away" else {"jersey": "custom", "color": "#336699"}
    c.post("/api/team/home", json=body).raise_for_status()
    shown = worn(c)["color"]
    s = c.post("/api/team/home", json={"name": "ADLER"}).json()
    assert s["home"]["jersey"] == jersey and s["home"]["color"] == shown and s["home"]["name"] == "ADLER"
    e = entry(tmp, "Adler")                         # changed: the board spelling never renames the club
    assert {**e, "used_at": 0} == {**before, "used_at": 0}


@pytest.mark.parametrize("jersey,haie_away,want", [("away", None, "home"), ("away", "#ffd700", "away"),
                                                   ("custom", "#ffd700", "home")])
def test_a_rename_to_another_known_club_puts_on_that_clubs_jersey(rig, jersey, haie_away, want):
    """Changed: the known club comes in its colour of the jersey worn; home when the
    side wore a one-game colour or the club has no away colour."""
    c, _, tmp = rig
    club(c, "guest", "Haie", BLUE, away=haie_away)
    haie = entry(tmp, "Haie")
    club(c, "home", "Adler", RED, away=WHITE)
    adler = entry(tmp, "Adler")
    body = {"jersey": "away"} if jersey == "away" else {"jersey": "custom", "color": "#336699"}
    c.post("/api/team/home", json=body).raise_for_status()
    s = c.post("/api/team/home", json={"name": "Haie"}).json()
    assert s["home"]["jersey"] == want and s["home"]["color"] == (BLUE if want == "home" else haie_away)
    assert entry(tmp, "Haie") == {**haie, "used_at": entry(tmp, "Haie")["used_at"]}
    assert {k: v for k, v in entry(tmp, "Adler").items() if k != "used_at"} == {k: v for k, v in adler.items() if k != "used_at"}


@pytest.mark.parametrize("jersey", ["away", "custom"])
def test_a_rename_to_a_new_club_never_takes_the_worn_away_or_one_game_colour_as_home(rig, jersey):
    c, _, tmp = rig
    club(c, "home", "Adler", RED, away=WHITE)
    body = {"jersey": "away"} if jersey == "away" else {"jersey": "custom", "color": "#336699"}
    c.post("/api/team/home", json=body).raise_for_status()
    shown = worn(c)["color"]
    s = c.post("/api/team/home", json={"name": "Wölfe"}).json()
    e = entry(tmp, "Wölfe")
    assert e["color"] != shown and s["home"]["jersey"] == "home" and s["home"]["color"] == e["color"]
    assert entry(tmp, "Adler")["color"] == RED


def test_a_rename_while_wearing_home_takes_the_home_colour_along(rig):
    """Unchanged behaviour: a team in its home colour that gets another name keeps that colour as the new club's home."""
    c, _, tmp = rig
    c.post("/api/team/home", json={"name": "Adler", "color": RED}).raise_for_status()
    s = c.post("/api/team/home", json={"name": "Wölfe"}).json()
    assert entry(tmp, "Wölfe")["color"] == RED and s["home"]["jersey"] == "home" and s["home"]["color"] == RED


def test_abbr_or_aliases_on_a_team_without_name_are_422_and_nothing_is_saved(rig):
    """F5 (now design A: the side route has no library field at all)"""
    c, _, tmp = rig
    for body in ({"abbr": "TUR"}, {"aliases": ["ESVT"]}, {"short": "X", "abbr": "TUR"}):
        r = c.post("/api/team/home", json=body)
        assert r.status_code == 422, r.text
    assert worn(c)["short"] is None and worn(c)["club_id"] is None and not (tmp / "teams.json").exists()


def test_a_colour_with_jersey_home_or_away_is_a_422_conflict(rig):
    """F6: nothing is replaced silently."""
    c, _, tmp = rig
    c.post("/api/team/home", json={"name": "Adler", "color": RED}).raise_for_status()
    for j in ("home", "away"):
        r = c.post("/api/team/home", json={"jersey": j, "color": "#336699", "name": "Haie"})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "jersey_color_conflict", r.text
    s = worn(c)
    assert s["name"] == "Adler" and s["color"] == RED and s["jersey"] == "home"


def test_a_missing_away_colour_is_refused_before_anything_is_saved(tmp_path):
    """F6: no partial update (the name was saved before the jersey was refused)."""
    (tmp_path / "teams.json").write_text(json.dumps({"version": 1, "teams": [
        {"id": "aaaaaaaaaaaa", "name": "Adler", "short": "", "color": RED, "color_away": None, "abbr": "", "aliases": [],
         "crest": None, "ho_team_id": None, "used_at": 1.0}]}))
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        c.post("/api/team/home", json={"name": "Haie", "color": BLUE}).raise_for_status()
        r = c.post("/api/team/home", json={"name": "Adler", "jersey": "away"})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "no_away_color", r.text
        s = c.get("/api/state").json()["home"]
        assert s["name"] == "Haie" and s["color"] == BLUE


@pytest.mark.parametrize("new_game", [("/api/reset", {}), ("/api/preset", {"key": "DEB_SENIOR"})])
def test_a_one_game_colour_goes_back_to_home_with_a_new_game(rig, new_game):
    """F7: "Nur dieses Spiel" means this game only."""
    c, _, tmp = rig
    c.post("/api/team/home", json={"name": "Adler", "color": RED}).raise_for_status()
    club(c, "guest", "Haie", BLUE, away=WHITE)
    c.post("/api/team/guest", json={"jersey": "away"}).raise_for_status()
    c.post("/api/team/home", json={"jersey": "custom", "color": "#336699"}).raise_for_status()
    s = c.post(*new_game[:1], json=new_game[1]).json()
    assert s["home"]["jersey"] == "home" and s["home"]["color"] == RED
    assert s["guest"]["jersey"] == "away"                   # a club jersey stays; only the one-game colour goes
    assert entry(tmp, "Adler")["color"] == RED


def test_the_first_load_of_an_older_file_keeps_a_copy_and_logs_unusable_entries(tmp_path, caplog):
    """F8: the original file is never lost; unusable entries stay out of the list and are logged."""
    p = tmp_path / "teams.json"
    original = json.dumps({"version": 1, "teams": [
        {"id": "aaaaaaaaaaaa", "name": "Adler", "short": "", "color": RED, "crest": None, "used_at": 1.0},
        {"id": "bbbbbbbbbbbb", "name": "", "short": "X", "color": BLUE, "used_at": 2.0},
        {"id": "cccccccccccc", "name": "Haie", "short": "", "color": "blue", "used_at": 3.0}]})
    p.write_text(original, encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="stadionuhr.teams"):
        L = lib(p)
    assert [e["name"] for e in L.all()] == ["Adler"]
    assert (tmp_path / "teams.json.bak").read_text(encoding="utf-8") == original
    assert "2 unusable" in caplog.text and "Haie" in caplog.text
    assert [e["name"] for e in json.loads(p.read_text())["teams"]] == ["Adler"]


def test_the_original_file_stays_when_its_copy_cannot_be_written(tmp_path, monkeypatch):
    p = tmp_path / "teams.json"
    original = json.dumps({"version": 1, "teams": [{"id": "aaaaaaaaaaaa", "name": "Adler", "color": RED, "used_at": 1.0}]})
    p.write_text(original, encoding="utf-8")
    monkeypatch.setattr(teams, "_write_backup_copy", lambda path: (_ for _ in ()).throw(OSError("disk")))
    L = lib(p)
    assert [e["name"] for e in L.all()] == ["Adler"] and p.read_text(encoding="utf-8") == original


def test_a_current_file_is_neither_copied_nor_rewritten(tmp_path):
    p = tmp_path / "teams.json"
    lib(p).remember("Adler", color=RED)
    before = p.read_text()
    lib(p)
    assert p.read_text() == before and not (tmp_path / "teams.json.bak").exists()


# ---- review finding (a48ead9): the library changes only by explicit library edits ------------------------------
FUESSEN = {"name": "EV Fuessen", "short": "EVF", "color": RED}
KAUFBEUREN = {"name": "ESV Kaufbeuren", "short": "ESVK", "color": BLUE}
KAUF_AWAY = "#ffd700"


def rows(tmp):
    """The library entries without the time of use (recency is no club field)."""
    return sorted(({k: v for k, v in e.items() if k != "used_at"} for e in json.loads((tmp / "teams.json").read_text())["teams"]),
                  key=lambda e: e["id"])


def two_clubs(c):
    """EV Fuessen (EVF, red) on home; ESV Kaufbeuren (ESVK, blue, away gold, abbr ESVK) in the library only."""
    c.post("/api/teams", json=FUESSEN).raise_for_status()
    kid = c.post("/api/teams", json=KAUFBEUREN).json()["id"]
    c.patch(f"/api/teams/{kid}", json={"color_away": KAUF_AWAY, "abbr": "ESVK", "aliases": ["Kaufbeuren"]}).raise_for_status()
    fid = next(r["id"] for r in c.get("/api/teams").json() if r["name"] == "EV Fuessen")
    c.post("/api/team/home/library", json={"id": fid}).raise_for_status()
    s = worn(c)
    assert (s["name"], s["short"], s["color"], s["jersey"]) == ("EV Fuessen", "EVF", RED, "home")


@pytest.mark.parametrize("requests", [
    [{"name": "ESV Kaufbeuren", "short": "EVF"}, {"name": "ESV Kaufbeuren", "short": "ESVK"}],     # the team dialog
    [{"name": "ESV Kaufbeuren"}, {"short": "ESVK"}],                                                # field by field
    [{"name": "esv  KAUFBEUREN"}, {"short": "ESVK"}],                                               # folded name
    [{"name": "ESVK"}],                                                                             # its abbreviation
    [{"name": "kaufbeuren"}],                                                                       # an alias
])
def test_a_known_club_typed_into_a_side_loads_it_and_leaves_the_library_alone(rig, requests):
    """(a): EV Fuessen/EVF red on home, typing ESV Kaufbeuren (then ESVK): no rename of Fuessen, no red Kaufbeuren."""
    c, _, tmp = rig
    two_clubs(c)
    before = rows(tmp)
    for body in requests:
        c.post("/api/team/home", json=body).raise_for_status()
    assert rows(tmp) == before
    s = worn(c)
    assert s["short"] == "ESVK" and s["color"] == BLUE and s["jersey"] == "home"
    assert teams.fold(s["name"]) == teams.fold("ESV Kaufbeuren")
    assert s["jerseys"] == {"home": BLUE, "away": KAUF_AWAY} and s["abbr"] == "ESVK"


def test_a_known_club_typed_while_wearing_away_comes_in_its_away_jersey(rig):
    c, _, tmp = rig
    two_clubs(c)
    c.post("/api/team/home", json={"jersey": "away"}).raise_for_status()
    before = rows(tmp)
    s = c.post("/api/team/home", json={"name": "ESV Kaufbeuren", "short": "EVF"}).json()["home"]
    assert (s["color"], s["jersey"], s["short"]) == (KAUF_AWAY, "away", "ESVK") and rows(tmp) == before


@pytest.mark.parametrize("jersey,color", [("home", BLUE), ("away", KAUF_AWAY)])
def test_a_rename_to_a_known_club_with_a_jersey_in_one_request(rig, jersey, color):
    """(b)"""
    c, _, tmp = rig
    two_clubs(c)
    before = rows(tmp)
    s = c.post("/api/team/home", json={"name": "ESV Kaufbeuren", "short": "EVF", "jersey": jersey}).json()["home"]
    assert (s["name"], s["short"], s["color"], s["jersey"]) == ("ESV Kaufbeuren", "ESVK", color, jersey)
    assert rows(tmp) == before


def test_a_rename_to_a_new_club_with_jersey_home_creates_it_and_away_is_refused_first(rig):
    """(b): a new club has no away colour yet: the request is refused before anything changes."""
    c, _, tmp = rig
    two_clubs(c)
    before = rows(tmp)
    r = c.post("/api/team/home", json={"name": "Neuer Club", "jersey": "away"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_away_color", r.text
    assert rows(tmp) == before and worn(c)["name"] == "EV Fuessen"
    s = c.post("/api/team/home", json={"name": "Neuer Club", "jersey": "home"}).json()["home"]
    new = entry(tmp, "Neuer Club")
    assert new["color"] == RED and new["color_away"] is None and new["short"] == ""      # wore home: its colour
    assert (s["color"], s["jersey"], s["short"]) == (RED, "home", None)
    assert [r for r in rows(tmp) if r["name"] != "Neuer Club"] == before


@pytest.mark.parametrize("jersey", ["away", "custom"])
def test_clearing_the_name_then_a_new_name_never_takes_the_worn_away_or_one_game_colour(rig, jersey):
    """(c)"""
    c, _, tmp = rig
    two_clubs(c)
    body = {"jersey": "away"} if jersey == "away" else {"jersey": "custom", "color": "#336699"}
    c.post("/api/team/home", json=body).raise_for_status()
    shown = worn(c)["color"]
    before = rows(tmp)
    c.post("/api/team/home", json={"name": "", "short": "EVF"}).raise_for_status()
    s = c.post("/api/team/home", json={"name": "Neuer Club", "short": ""}).json()["home"]
    new = entry(tmp, "Neuer Club")
    assert new["color"] == DEFAULT_TEAM_COLORS["home"] != shown and new["color_away"] is None
    assert s["color"] == new["color"] and s["jersey"] == "home"
    assert [r for r in rows(tmp) if r["name"] != "Neuer Club"] == before


@pytest.mark.parametrize("jersey", ["home", "away"])
@pytest.mark.parametrize("body", [{"short": "FUE"}, {"name": "EV Fuessen", "short": "FUE"}])
def test_a_short_name_change_changes_the_side_only(rig, jersey, body):
    """(d), (e)"""
    c, _, tmp = rig
    two_clubs(c)
    c.post("/api/team/home", json={"jersey": jersey}).raise_for_status()
    shown = worn(c)["color"]
    before = rows(tmp)
    s = c.post("/api/team/home", json=body).json()["home"]
    assert (s["short"], s["color"], s["jersey"]) == ("FUE", shown, jersey)
    assert rows(tmp) == before


def test_a_colour_edit_is_a_one_game_colour_until_it_is_saved_explicitly(rig):
    c, _, tmp = rig
    two_clubs(c)
    before = rows(tmp)
    s = c.post("/api/team/home", json={"color": "#228833"}).json()["home"]
    assert (s["color"], s["jersey"]) == ("#228833", "custom") and rows(tmp) == before
    fid = worn(c)["club_id"]
    s = c.patch(f"/api/teams/{fid}", json={"color_away": "#228833"}).json()["state"]["home"]
    assert (s["color"], s["jersey"]) == ("#228833", "custom")          # saved; the side keeps its one-game colour
    e = entry(tmp, "EV Fuessen")
    assert e["color_away"] == "#228833" and e["color"] == RED
    c.post("/api/team/home", json={"color": "#445566"}).raise_for_status()
    s = c.patch(f"/api/teams/{fid}", json={"color_home": "#445566"}).json()["state"]["home"]
    assert (s["color"], s["jersey"]) == ("#445566", "custom") and entry(tmp, "EV Fuessen")["color"] == "#445566"
    assert entry(tmp, "EV Fuessen")["color_custom"] is True
    s = c.post("/api/team/home", json={"jersey": "home"}).json()["home"]
    assert (s["color"], s["jersey"]) == ("#445566", "home")
    assert [r for r in rows(tmp) if r["name"] != "EV Fuessen"] == [r for r in before if r["name"] != "EV Fuessen"]


@pytest.mark.parametrize("jersey,field,color", [("home", "color_home", "#123456"), ("away", "color_away", "#654321")])
def test_a_library_colour_edit_refreshes_the_worn_jersey_of_a_side_with_that_club(rig, jersey, field, color):
    """Design B: a side that has the club shows the new colour of the jersey it wears; the other jersey's edit and a
    side with another club stay as they are."""
    c, _, tmp = rig
    two_clubs(c)
    kauf_before = entry(tmp, "ESV Kaufbeuren")
    c.post("/api/team/guest", json={"name": "ESV Kaufbeuren"}).raise_for_status()
    c.post("/api/team/home", json={"jersey": jersey}).raise_for_status()
    guest = worn(c, "guest")
    fid = worn(c)["club_id"]
    other = "color_away" if field == "color_home" else "color_home"
    shown = worn(c)["color"]
    s = c.patch(f"/api/teams/{fid}", json={other: "#0a0a0a"}).json()["state"]
    assert (s["home"]["color"], s["home"]["jersey"]) == (shown, jersey)          # the jersey not worn: no change
    s = c.patch(f"/api/teams/{fid}", json={field: color}).json()["state"]
    assert (s["home"]["color"], s["home"]["jersey"]) == (color, jersey)
    assert s["home"]["jerseys"][jersey] == color
    assert {k: s["guest"][k] for k in ("color", "jersey", "short")} == {k: guest[k] for k in ("color", "jersey", "short")}
    assert {k: v for k, v in entry(tmp, "ESV Kaufbeuren").items() if k != "used_at"} == \
        {k: v for k, v in kauf_before.items() if k != "used_at"}


def test_a_library_short_name_edit_refreshes_the_side_with_that_club_only(rig):
    c, _, tmp = rig
    two_clubs(c)
    c.post("/api/team/guest", json={"name": "ESV Kaufbeuren", "short": "KB1"}).raise_for_status()   # a one-game short
    fid = worn(c)["club_id"]
    s = c.patch(f"/api/teams/{fid}", json={"short": " FÜS "}).json()["state"]
    assert s["home"]["short"] == "FÜS" and entry(tmp, "EV Fuessen")["short"] == "FÜS"
    assert s["guest"]["short"] == "KB1" and entry(tmp, "ESV Kaufbeuren")["short"] == "ESVK"
    s = c.patch(f"/api/teams/{fid}", json={"abbr": "EVF"}).json()["state"]     # no short sent: the side keeps its own
    assert s["home"]["short"] == "FÜS"


def test_the_explicit_library_save_writes_short_abbr_and_aliases_of_the_sides_club_only(rig):
    c, _, tmp = rig
    two_clubs(c)
    before = rows(tmp)
    c.post("/api/team/home", json={"name": "EV Fuessen", "short": "FUE"}).raise_for_status()
    r = c.post("/api/team/home", json={"abbr": "EVF"})
    assert r.status_code == 422
    assert rows(tmp) == before
    lib_edit(c, "home", short="FUE", abbr=" EVF ", aliases=["Füssen"]).raise_for_status()
    e = entry(tmp, "EV Fuessen")
    assert (e["short"], e["abbr"], e["aliases"], e["name"], e["color"]) == ("FUE", "EVF", ["Füssen"], "EV Fuessen", RED)
    assert [r for r in rows(tmp) if r["name"] != "EV Fuessen"] == [r for r in before if r["name"] != "EV Fuessen"]


def test_a_crest_and_the_clash_switch_never_change_library_colours(rig):
    c, _, tmp = rig
    two_clubs(c)
    c.post("/api/team/guest", json={"name": "ESV Kaufbeuren"}).raise_for_status()
    c.post("/api/team/guest", json={"color": "#c81030"}).raise_for_status()      # one-game colour close to red
    before = rows(tmp)
    s = c.post("/api/teams/clash/switch").json()
    assert s["color_clash"] is False and rows(tmp) == before
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 64
    c.post("/api/team/home/logo", files={"file": ("a.png", png, "image/png")}).raise_for_status()
    after = {r["name"]: r for r in rows(tmp)}
    assert after["EV Fuessen"]["crest"]                                           # the crest goes to the club
    assert "crest" in after["EV Fuessen"]["manual"]          # the user's crest: hockey-online never overwrites it
    assert {k: v for k, v in after["EV Fuessen"].items() if k not in ("crest", "manual")} == \
        {k: v for k, v in next(r for r in before if r["name"] == "EV Fuessen").items() if k not in ("crest", "manual")}


def test_leaving_eisdisco_ends_a_one_game_colour(rig):
    c, _, _ = rig
    two_clubs(c)
    c.post("/api/team/home", json={"jersey": "custom", "color": "#336699"}).raise_for_status()
    c.post("/api/disco", json={"active": True}).raise_for_status()
    s = c.post("/api/disco", json={"active": False}).json()["home"]
    assert (s["jersey"], s["color"]) == ("home", RED)


# ---- (f) an unreadable teams.json is copied aside before anything else ---------------------------------------------
CORRUPT = [b"{not json", b"\xff\xfe\x00broken utf-8", b"[1, 2]", b'"teams"', b'{"teams": 5}', b'{"teams": null}', b"{}", b"",
           # 8bd6226 review: RecursionError (deep nesting). A used_at too big for a float is read as 0 now (F)
           b'{"teams": ' + b"[" * 100000 + b"]" * 100000 + b"}"]


def corrupt_copies(tmp):
    return sorted(p for p in tmp.glob("teams.json.corrupt-*") if not p.name.endswith(".tmp"))


@pytest.mark.parametrize("raw", CORRUPT)
def test_an_unreadable_file_is_copied_aside_and_the_library_recovers_on_the_next_write(tmp_path, raw, caplog):
    p = tmp_path / "teams.json"
    p.write_bytes(raw)
    with caplog.at_level(logging.ERROR, logger="stadionuhr.teams"):
        L = lib(p)
    assert L.all() == [] and p.read_bytes() == raw                          # nothing overwritten at load
    copies = corrupt_copies(tmp_path)
    assert len(copies) == 1 and copies[0].read_bytes() == raw and copies[0].name in caplog.text
    lib(p)                                                                  # a restart before a save: no second copy
    assert corrupt_copies(tmp_path) == copies
    L.remember("Adler", color=RED)
    assert [e["name"] for e in lib(p).all()] == ["Adler"]                   # recovered
    assert corrupt_copies(tmp_path) == copies and copies[0].read_bytes() == raw


def test_the_original_is_never_overwritten_while_its_copy_cannot_be_written(tmp_path, monkeypatch):
    p = tmp_path / "teams.json"
    p.write_bytes(b"{broken")
    real = teams._write_corrupt_copy
    monkeypatch.setattr(teams, "_write_corrupt_copy", lambda path, data: (_ for _ in ()).throw(OSError("disk full")))
    L = lib(p)
    with pytest.raises(OSError):
        L.remember("Adler", color=RED)
    assert p.read_bytes() == b"{broken" and L.all() == []                  # refused and rolled back
    monkeypatch.setattr(teams, "_write_corrupt_copy", real)
    L.remember("Adler", color=RED)                                          # the copy first, then the write
    assert [c.read_bytes() for c in corrupt_copies(tmp_path)] == [b"{broken"]
    assert [e["name"] for e in lib(p).all()] == ["Adler"]


def test_a_second_different_corrupt_file_gets_its_own_copy(tmp_path):
    p = tmp_path / "teams.json"
    p.write_bytes(b"{one")
    lib(p)
    p.write_bytes(b"{two")
    lib(p)
    assert sorted(c.read_bytes() for c in corrupt_copies(tmp_path)) == [b"{one", b"{two"]


def test_the_server_starts_with_an_unreadable_library_and_keeps_its_copy(tmp_path):
    (tmp_path / "teams.json").write_bytes(b"\x00\x01garbage")
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        assert c.get("/api/teams").json() == []
        c.post("/api/team/home", json={"name": "Adler", "color": RED}).raise_for_status()
        assert [r["name"] for r in c.get("/api/teams").json()] == ["Adler"]
    assert [c.read_bytes() for c in corrupt_copies(tmp_path)] == [b"\x00\x01garbage"]


def test_any_error_while_cleaning_the_file_counts_as_unreadable(tmp_path, monkeypatch):
    """8bd6226 review: whatever goes wrong while the file is decoded or cleaned, the raw file is copied aside first and
    the library starts empty; nothing raises."""
    p = tmp_path / "teams.json"
    raw = json.dumps({"version": 1, "teams": [{"id": "aaaaaaaaaaaa", "name": "A", "color": RED, "used_at": 1.0,
                                               "color_away": None, "abbr": "", "aliases": []}]}).encode()
    p.write_bytes(raw)
    monkeypatch.setattr(teams.TeamLibrary, "_clean", staticmethod(lambda raw: (_ for _ in ()).throw(RuntimeError("boom"))))
    L = lib(p)
    assert L.all() == [] and p.read_bytes() == raw
    assert [c.read_bytes() for c in corrupt_copies(tmp_path)] == [raw]


USED_AT_ODD = {"overflow": b"1" + b"0" * 400, "nan": b"NaN", "inf": b"Infinity", "-inf": b"-Infinity", "negative": b"-5",
               "too_big": b"1e300", "bool": b"true", "text": b'"x"'}


@pytest.mark.parametrize("label", USED_AT_ODD)
def test_an_odd_used_at_is_read_as_0_and_every_listing_answers(tmp_path, label):
    """F (probe4_nan): a non-finite or out-of-range used_at becomes 0; the entry stays, GET /api/teams never 500s."""
    raw = (b'{"version": 1, "teams": [{"id": "aaaaaaaaaaaa", "name": "A", "color": "#112233", "color_away": null, '
           b'"abbr": "", "aliases": [], "used_at": ' + USED_AT_ODD[label] + b"}]}")
    (tmp_path / "teams.json").write_bytes(raw)
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}),
                    raise_server_exceptions=False) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        for url in ("/api/state", "/api/teams", "/api/teams/search?q=A", "/api/teams/search?q="):
            assert c.get(url).status_code == 200, url
        (row,) = c.get("/api/teams").json()
        assert (row["name"], row["used_at"]) == ("A", 0.0)
        assert c.post("/api/team/home", json={"name": "A"}).json()["home"]["club_id"] == "aaaaaaaaaaaa"
        assert c.get("/api/teams").status_code == 200 and c.get("/api/state").status_code == 200
    assert corrupt_copies(tmp_path) == []
    assert teams.TeamLibrary._clean({"name": "A", "color": "#112233", "used_at": 1700000000.5})["used_at"] == 1700000000.5


# ---- 8bd6226 review: "In der Bibliothek speichern" names the club; an abbreviation or alias names one club ------------
def two_named(c):
    a = c.post("/api/teams", json={"name": "EV Türkheim", "short": "TÜR", "color": RED}).json()
    b = c.post("/api/teams", json={"name": "ESV Kaufbeuren", "short": "ESV", "color": BLUE}).json()
    return a, b


def lib_fields(c):
    return {e["id"]: {k: e[k] for k in ("name", "short", "abbr", "aliases", "color", "color_away")}
            for e in c.get("/api/teams").json()}


def test_the_state_names_the_club_on_each_side(rig):
    c, _, _ = rig
    a, _ = two_named(c)
    s = c.post("/api/team/home/library", json={"id": a["id"]}).json()
    assert s["home"]["club_id"] == a["id"] and s["guest"]["club_id"] is None


def test_a_library_edit_writes_exactly_the_named_club_whatever_is_on_the_side(rig):
    """Design B: the dialog was painted for club A, the side was renamed to club B meanwhile; a library edit of A writes A
    only. B, and the side (now B), stay as they are."""
    c, _, _ = rig
    a, b = two_named(c)
    c.post("/api/team/home/library", json={"id": a["id"]}).raise_for_status()
    c.post("/api/team/home", json={"name": "ESV Kaufbeuren", "short": "TÜR"}).raise_for_status()      # saveSide
    before, side = lib_fields(c), worn(c)
    r = c.patch(f"/api/teams/{a['id']}", json={"short": "EVT", "abbr": "TUR", "aliases": ["EVT1"], "color_home": WHITE})
    assert r.status_code == 200, r.text
    after = lib_fields(c)
    assert after[b["id"]] == before[b["id"]]
    assert {k: after[a["id"]][k] for k in ("short", "abbr", "aliases", "color")} == \
        {"short": "EVT", "abbr": "TUR", "aliases": ["EVT1"], "color": WHITE}
    assert worn(c) == side and r.json()["state"]["home"] == side


def test_a_library_edit_is_refused_whole_before_anything_is_written(rig):
    """Design B: unknown id 404, a taken alias 409, a bad value 422: nothing changes, no side either."""
    c, _, _ = rig
    a, b = two_named(c)
    c.post("/api/team/home/library", json={"id": a["id"]}).raise_for_status()
    c.patch(f"/api/teams/{b['id']}", json={"abbr": "ESVK"}).raise_for_status()
    before, side = lib_fields(c), worn(c)
    r = c.patch("/api/teams/ffffffffffff", json={"short": "ZZ"})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "unknown_club"
    r = c.patch(f"/api/teams/{a['id']}", json={"short": "ZZ", "abbr": "esvk", "color_home": WHITE})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "alias_taken"
    r = c.patch(f"/api/teams/{a['id']}", json={"short": "ZZ", "color_away": "white"})
    assert r.status_code == 422
    assert lib_fields(c) == before and worn(c) == side


def test_a_library_edit_of_a_deleted_club_is_404_and_does_not_bring_it_back(rig):
    c, _, _ = rig
    a, _ = two_named(c)
    c.post("/api/team/home/library", json={"id": a["id"]}).raise_for_status()
    c.delete(f"/api/teams/{a['id']}").raise_for_status()
    assert worn(c)["club_id"] is None
    r = c.patch(f"/api/teams/{a['id']}", json={"abbr": "TUR"})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "unknown_club"
    assert a["id"] not in lib_fields(c) and worn(c)["club_id"] is None


@pytest.mark.parametrize("body", [{"abbr": "TUR"}, {"abbr": "tür"}, {"aliases": ["Kauf", "EVT"]},
                                  {"aliases": ["ev tuerkheim"]}, {"abbr": "evt"}])
def test_an_abbreviation_or_alias_that_names_another_club_is_409_alias_taken(rig, body):
    c, _, _ = rig
    a, b = two_named(c)
    c.patch(f"/api/teams/{a['id']}", json={"abbr": "TUR", "aliases": ["EVT"]}).raise_for_status()
    c.post("/api/team/guest/library", json={"id": b["id"]}).raise_for_status()
    before = lib_fields(c)
    r = c.patch(f"/api/teams/{b['id']}", json=body)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "alias_taken", r.text
    assert lib_fields(c) == before
    c.post("/api/team/guest", json={"name": "TUR"}).raise_for_status()
    assert c.get("/api/state").json()["guest"]["name"] == "EV Türkheim"        # identity stays unambiguous


def test_library_update_refuses_a_taken_alias_but_keeps_the_clubs_own(tmp_path):
    L = lib(tmp_path / "teams.json")
    a = L.remember("EV Türkheim", color=RED, abbr="TUR", aliases=["EVT"])
    b = L.remember("ESV Kaufbeuren", color=BLUE)
    with pytest.raises(teams.AliasTaken) as e:
        L.update(b["id"], abbr="EVT")
    assert isinstance(e.value, ValueError) and e.value.code == "alias_taken"
    with pytest.raises(teams.AliasTaken):
        L.update(b["id"], aliases=["Kaufbeuren", "ESV Kaufbeuren 1b", "e.v. türkheim", "EV Tuerkheim"])
    assert L.get(b["id"])["abbr"] == "" and L.get(b["id"])["aliases"] == []
    assert L.update(a["id"], short="EVT", abbr="TUR", aliases=["EVT", "Türkheim"])["aliases"] == ["EVT", "Türkheim"]
    assert L.update(b["id"], abbr="ESVK", aliases=["Kaufbeuren"])["abbr"] == "ESVK"


# ---- the team dialog: library saves name the club id of the latest side answer ---------------------------------------
TEAMEDIT = Path(__file__).parent.parent / "stadionuhr" / "web" / "panel" / "teamedit.js"


def dialog_run():
    out = subprocess.run(["node", str(Path(__file__).with_name("teamedit_club_check.mjs")), str(TEAMEDIT)],
                         capture_output=True, text=True, timeout=60, check=True).stdout
    return json.loads(out)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_dialog_saves_a_new_club_typed_into_an_empty_side_with_everything_typed():
    """Review flow: empty side, "Neuer Club", Tab, "NEU", Tab, abbreviation "NC", save (tapped before the name saves
    answered): the new club gets NEU/NC, nothing is lost, and only that club id is written."""
    got = dialog_run()["new_club"]
    assert got["disabled_before"] is True                                    # no club yet: the saves are off
    patches = [c for c in got["calls"] if c["method"] == "PATCH"]
    assert patches == [{"url": "/api/teams/idC", "method": "PATCH", "body": {"short": "NEU", "abbr": "NC", "aliases": []},
                        "inflight": 0}]                                    # sent after both name saves answered
    posts = [c for c in got["calls"] if c["method"] == "POST"]
    assert [c["body"] for c in posts] == [{"name": "Neuer Club", "short": ""}, {"name": "Neuer Club", "short": "NEU"}]
    assert got["calls"].index(patches[0]) == 2 and posts[1]["inflight"] == 0     # the name saves ran one after the other
    assert got["clubs"]["idC"] == {"name": "Neuer Club", "short": "NEU", "abbr": "NC", "aliases": [], "color": "#1d5bd6",
                                   "color_away": None}
    assert got["side"]["short"] == "NEU" and got["fields"] == {"name": "Neuer Club", "short": "NEU", "abbr": "NC",
                                                               "aliases": ""}
    assert got["toasts"] == ["tedit.saved"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_dialog_names_the_club_of_the_latest_state_not_the_focused_field():
    """teamedit_stale_focus probe: a push puts another club on the side while a field has the focus; the saves go to the
    club of that push; a colour save then puts the saved jersey on while that club is still on the side."""
    got = dialog_run()["pushed_club"]
    lib = [c for c in got["calls"] if c["method"] == "PATCH"]
    assert [c["url"] for c in lib] == ["/api/teams/idB", "/api/teams/idB", "/api/teams/idB"]
    assert lib[1]["body"] == {"color_home": "#123456"} and lib[2]["body"] == {"color_away": "#123456"}
    posts = [c["body"] for c in got["calls"] if c["method"] == "POST"]
    assert posts == [{"jersey": "home"}, {"jersey": "away"}]
    assert got["clubs"]["idA"] == {"name": "Club A", "short": "A", "abbr": "", "aliases": [], "color": "#c8102e",
                                   "color_away": "#eef4f9"}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_dialog_writes_no_club_when_the_name_save_failed():
    got = dialog_run()["failed_name"]
    assert [c for c in got["calls"] if c["method"] == "PATCH"] == []
    assert got["toasts"] and all(x.startswith(("err.", "tedit.err.")) for x in got["toasts"])


def test_the_server_flow_of_the_dialog_for_a_new_club(rig):
    """probe5 S1 through the routes the dialog uses now."""
    c, _, tmp = rig
    s = c.post("/api/team/home", json={"name": "Neuer Club", "short": ""}).json()["home"]
    cid = s["club_id"]
    assert cid and entry(tmp, "Neuer Club")["short"] == ""
    s = c.post("/api/team/home", json={"name": "Neuer Club", "short": "NEU"}).json()["home"]
    assert s["club_id"] == cid and s["short"] == "NEU" and entry(tmp, "Neuer Club")["short"] == ""   # side only
    r = c.patch(f"/api/teams/{cid}", json={"short": "NEU", "abbr": "NC", "aliases": ["Neu C"]}).json()
    e = entry(tmp, "Neuer Club")
    assert (e["short"], e["abbr"], e["aliases"]) == ("NEU", "NC", ["Neu C"]) and r["state"]["home"]["short"] == "NEU"
    assert [x["name"] for x in c.get("/api/teams").json()] == ["Neuer Club"]


def test_add_alias_refuses_a_text_that_names_another_club(tmp_path):
    L = lib(tmp_path / "teams.json")
    a = L.remember("EV Türkheim", color=RED, abbr="TUR", aliases=["EVT"])
    b = L.remember("ESV Kaufbeuren", color=BLUE)
    for text in ("EV Tuerkheim", "tur", "evt"):
        with pytest.raises(teams.AliasTaken) as e:
            L.add_alias(b["id"], text)
        assert e.value.code == "alias_taken"
    assert L.get(b["id"])["aliases"] == [] and L.get(a["id"])["aliases"] == ["EVT"]
    assert L.add_alias(a["id"], "EVT")["aliases"] == ["EVT"]                 # its own alias: unchanged, no error
    assert L.add_alias(b["id"], "Kaufbeuren")["aliases"] == ["Kaufbeuren"]


# ---- design G: teams.json that cannot be written is 503 library_unavailable, nothing changes ------------------------
def test_library_writes_answer_503_when_teams_json_is_a_directory(rig):
    c, _, tmp = rig
    a = c.post("/api/teams", json={"name": "EV Türkheim", "short": "TÜR", "color": RED}).json()
    c.post("/api/team/guest", json={"name": "Adler", "color": BLUE}).raise_for_status()
    lib_before, state_before = lib_fields(c), c.get("/api/state").json()
    (tmp / "teams.json").unlink()
    (tmp / "teams.json").mkdir()                                  # a directory in the place of the file
    for r in (c.post("/api/teams", json={"name": "Neu"}),
              c.patch(f"/api/teams/{a['id']}", json={"short": "X", "abbr": "TUR"}),
              c.post("/api/team/home", json={"name": "Noch Neuer"}),
              c.delete(f"/api/teams/{a['id']}")):
        assert r.status_code == 503, r.text
        assert r.json()["detail"]["code"] == "library_unavailable"
    assert c.get("/api/teams").status_code == 200 and lib_fields(c) == lib_before
    s = c.get("/api/state").json()
    assert {k: s[k] for k in ("home", "guest")} == {k: state_before[k] for k in ("home", "guest")}
    c.post("/api/team/home", json={"short": "XY"}).raise_for_status()   # a board edit without a library write still works


def test_the_server_starts_with_teams_json_as_a_directory_and_answers_503_on_a_write(tmp_path):
    (tmp_path / "teams.json").mkdir()
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}),
                    raise_server_exceptions=False) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        assert c.get("/api/teams").json() == [] and c.get("/api/state").status_code == 200
        r = c.post("/api/teams", json={"name": "Neu"})
        assert r.status_code == 503 and r.json()["detail"]["code"] == "library_unavailable"
        assert c.get("/api/teams").json() == []


def test_library_unavailable_is_an_oserror_and_keeps_the_entries(tmp_path, monkeypatch):
    L = lib(tmp_path / "teams.json")
    a = L.remember("Adler", color=RED)
    monkeypatch.setattr(teams, "atomic_write_json", lambda *a, **k: (_ for _ in ()).throw(PermissionError("ro")))
    for call in (lambda: L.create("Neu", color=BLUE), lambda: L.update(a["id"], short="ADL"), lambda: L.touch(a["id"]),
                 lambda: L.delete(a["id"]), lambda: L.add_alias(a["id"], "Adl")):
        with pytest.raises(teams.LibraryUnavailable) as e:
            call()
        assert isinstance(e.value, OSError) and e.value.code == "library_unavailable"
    assert [(e["name"], e["short"], e["aliases"]) for e in L.all()] == [("Adler", "", [])]


# ---- design E at the library: create never merges --------------------------------------------------------------------
def test_create_refuses_a_name_that_identifies_a_club_and_changes_nothing(tmp_path):
    L = lib(tmp_path / "teams.json")
    a = L.remember("EV Türkheim", color=RED, short="TÜR", abbr="TUR", aliases=["EVT"])
    raw = (tmp_path / "teams.json").read_bytes()
    for name in ("EV Türkheim", "ev tuerkheim", " tur ", "evt"):
        with pytest.raises(teams.ClubExists) as e:
            L.create(name, short="ZZ", color=BLUE)
        assert e.value.id == a["id"] and e.value.code == "exists"
    assert (tmp_path / "teams.json").read_bytes() == raw
    assert L.create("EV Türkheim 1b", color=BLUE)["id"] != a["id"]


def test_two_creates_of_one_new_club_at_the_same_time_make_one_entry(tmp_path, monkeypatch):
    """Design B: check and write hold one lock: the second create sees the first one's entry (ClubExists)."""
    import threading
    import time as _time
    L = lib(tmp_path / "teams.json")
    real = teams.atomic_write_json
    monkeypatch.setattr(teams, "atomic_write_json", lambda *a, **k: (_time.sleep(0.05), real(*a, **k)))
    out: list = []

    def make():
        try:
            out.append(L.create("Neuer Club", color=RED)["id"])
        except teams.ClubExists as err:
            out.append(("exists", err.id))
    threads = [threading.Thread(target=make) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ids = [x for x in out if isinstance(x, str)]
    assert len(ids) == 1 and out.count(("exists", ids[0])) == 1 and len(L.all()) == 1


def test_every_library_write_of_the_team_routes_holds_the_library_lock(rig, monkeypatch):
    """Design B: the routes take the library lock around their check and write (the lock is owned by the calling thread
    when the write method is entered); create checks and writes in one hold by itself."""
    c, _, _ = rig
    seen: list = []
    for meth in ("update", "touch", "delete", "remember"):
        real = getattr(teams.TeamLibrary, meth)

        def wrap(self, *a, _real=real, _m=meth, **k):
            seen.append((_m, self.lock._is_owned()))
            return _real(self, *a, **k)
        monkeypatch.setattr(teams.TeamLibrary, meth, wrap)
    a = c.post("/api/teams", json={"name": "EV Türkheim", "color": RED}).json()        # create -> remember, locked
    c.post("/api/team/home", json={"name": "Neu"}).raise_for_status()                 # new club
    c.post("/api/team/home", json={"name": "EV Türkheim"}).raise_for_status()         # touch
    c.patch(f"/api/teams/{a['id']}", json={"abbr": "TUR"}).raise_for_status()         # update
    c.post("/api/team/guest/library", json={"id": a["id"]}).raise_for_status()        # touch
    c.delete(f"/api/teams/{a['id']}").raise_for_status()                              # delete
    assert [m for m, _ in seen] == ["remember", "remember", "touch", "update", "touch", "delete"]
    assert all(owned for _, owned in seen), seen


def test_recency_is_best_effort_when_teams_json_is_unwritable(rig):
    c, _, tmp = rig
    a = c.post("/api/teams", json={"name": "EV Türkheim", "short": "TÜR", "color": RED}).json()
    (tmp / "teams.json").unlink()
    (tmp / "teams.json").mkdir()
    r = c.post("/api/team/home", json={"name": "EV Türkheim"})                      # a known club by name
    assert r.status_code == 200, r.text
    assert r.json()["home"]["name"] == "EV Türkheim" and r.json()["home"]["short"] == "TÜR"
    r = c.post("/api/team/guest/library", json={"id": a["id"]})                     # from the list
    assert r.status_code == 200, r.text
    assert r.json()["guest"]["name"] == "EV Türkheim"
    r = c.post("/api/team/home", json={"name": "Ganz Neu"})                          # a new club still needs the library
    assert r.status_code == 503 and r.json()["detail"]["code"] == "library_unavailable"


def test_board_ho_team_id_writes_the_library_only_when_it_changed_and_is_best_effort(rig, monkeypatch):
    c, _, tmp = rig
    c.post("/api/teams", json={"name": "EV Türkheim", "short": "TÜR", "color": RED}).raise_for_status()
    calls: list = []
    real = teams.TeamLibrary.update

    def spy(self, key, **kw):
        calls.append(kw)
        return real(self, key, **kw)
    monkeypatch.setattr(teams.TeamLibrary, "update", spy)
    c.post("/api/team/home", json={"name": "EV Türkheim"}).raise_for_status()
    c.post("/api/team/home", json={"ho_team_id": "55"}).raise_for_status()
    assert calls == [{"ho_team_id": "55"}]
    c.post("/api/team/home", json={"ho_team_id": "55"}).raise_for_status()               # unchanged: no write
    assert calls == [{"ho_team_id": "55"}]
    (tmp / "teams.json").unlink()
    (tmp / "teams.json").mkdir()
    r = c.post("/api/team/home", json={"ho_team_id": "56"})                               # unwritable: still 200
    assert r.status_code == 200, r.text


SVG_CREST = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><circle r="4" fill="red"/></svg>'


def test_crest_upload_and_delete_stand_when_the_library_sync_fails(rig):
    """The side's crest change is the user's action: it stands (200, library_synced false), it is not a 503."""
    c, _, tmp = rig
    c.post("/api/teams", json={"name": "EV Türkheim", "short": "TÜR", "color": RED}).raise_for_status()
    c.post("/api/team/home", json={"name": "EV Türkheim"}).raise_for_status()
    (tmp / "teams.json").unlink()
    (tmp / "teams.json").mkdir()
    r = c.post("/api/team/home/logo", files={"file": ("c.svg", SVG_CREST, "image/svg+xml")})
    assert r.status_code == 200, r.text
    assert r.json()["library_synced"] is False and r.json()["home"]["logo_url"]
    assert c.get("/api/team/home/logo").status_code == 200
    r = c.delete("/api/team/home/logo")
    assert r.status_code == 200, r.text
    assert r.json()["library_synced"] is False and not r.json()["home"]["logo_url"]
    assert c.get("/api/team/home/logo").status_code == 404


def test_crest_upload_reports_nothing_extra_when_the_library_sync_works(rig):
    c, _, _ = rig
    c.post("/api/teams", json={"name": "EV Türkheim", "short": "TÜR", "color": RED}).raise_for_status()
    c.post("/api/team/home", json={"name": "EV Türkheim"}).raise_for_status()
    r = c.post("/api/team/home/logo", files={"file": ("c.svg", SVG_CREST, "image/svg+xml")})
    assert r.status_code == 200 and "library_synced" not in r.json()


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_aliases_field_splits_on_newlines_and_semicolons_only_so_a_comma_round_trips():
    got = dialog_run()["comma_alias"]
    assert got["shown"] == "Bee, Inc; Bumble"
    (patch,) = [c for c in got["calls"] if c["method"] == "PATCH"]
    assert patch["body"]["aliases"] == ["Bee, Inc", "Bumble", "Hum, Bug", "Wasp"]
    assert got["fields"]["aliases"] == "Bee, Inc; Bumble; Hum, Bug; Wasp"
