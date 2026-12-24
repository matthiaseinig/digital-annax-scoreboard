"""ESV Türkheim is blue at home and yellow away in every game, not only in the cup (#462, owner 2026-12-21): a typed name, the team
library, hockeydata, HockeyOnline (the P1 link and the relay's scoresheet), the Eisplan, both sides. The rule is the one of the cup
(clubcolors.py, #394 AC19). Facing it the other club wears the scoresheet's colour, else hockeydata's, else the clock's (AC-opp,
owner 2026-12-23). The lowest seam is the app (create_app) with fakes for hockeydata, hockey-online and the Eisplan."""
import json
import unicodedata
from pathlib import Path

import pytest
from eisplan_fakes import SAMPLE, Clock, Feed
from fastapi.testclient import TestClient
from hd_fakes import Net, envelope, png, red_on_white

from stadionuhr import crests
from stadionuhr.clubcolors import game_colors, is_home_club, is_home_team
from stadionuhr.eisplan.aliases import CLUBS
from stadionuhr.engine import Engine
from stadionuhr.hdindex import Resp
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import FakeHo, snapshot

BLUE, YELLOW, WHITE = "#1d5bd6", "#f2c100", "#eef4f9"
RED, GREEN, NAVY = "#c8102e", "#1f9d3a", "#1e50d0"          # NAVY looks like Türkheim's blue
LEAGUE, OPP_ID, HOME_ID = 20971, 11, 21
REAL_ID = "ZyXwVuTsRqPoNmLkJiHgFe"
STANDINGS = {"rows": [{"teamId": OPP_ID, "teamLongname": "EHC Nordstadt", "teamShortname": "EHN", "tableRank": 1},
                      {"teamId": HOME_ID, "teamLongname": "ESV Türkheim", "teamShortname": "TUR", "tableRank": 2}]}
GREEN_LOGO = png(20, 20, lambda x, y: (31, 157, 58, 255) if 3 <= x < 17 else (255, 255, 255, 255), pad=300)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr("stadionuhr.eisplan.service.fetch", Feed(SAMPLE))
    monkeypatch.setattr("stadionuhr.eisplan.service._now", Clock())
    ho = FakeHo()
    hd = Net({"/Standings?": envelope(STANDINGS), f"/{OPP_ID}.png": Resp(200, None, red_on_white()),
              f"/{HOME_ID}.png": Resp(200, None, GREEN_LOGO)})
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=ho, hd_http=hd, hd_key="k")
    with TestClient(app) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        yield c, app, ho


def colors(c):
    s = c.get("/api/state").json()
    return s["home"]["color"], s["guest"]["color"]


def name(c, side, team, **kw):
    r = c.post(f"/api/team/{side}", json={"name": team, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def club_id(c, team):
    return next(e["id"] for e in c.get("/api/teams", params={"q": team}).json() if e["name"] == team)


def pick(c, side, team):
    r = c.post(f"/api/team/{side}/library", json={"id": club_id(c, team)})
    assert r.status_code == 200, r.text


def hd_pick(c, side, tid):
    c.get(f"/api/hd/leagues/{LEAGUE}").raise_for_status()
    r = c.post(f"/api/team/{side}/hd/{tid}")
    assert r.status_code == 200, r.text


def relay_hooks(app):
    [hooks] = [f.__self__.hooks for f in app.state.ho_relay.game_info_listeners]
    return hooks


def new_game(c):
    c.post("/api/preset", json={"key": "DEB_SENIOR"}).raise_for_status()


def sheet_team(team, short, bg, logo=None):
    return {"name": team, "short": short, "bg": bg, "fg": "#ffffff", "colorsChosen": bg is not None, "logo": logo}


# ---- AC1: every way a team comes to a side --------------------------------------------------------------------------------
def test_ac1_462_a_typed_name_and_swapped_sides(rig):
    c, _, _ = rig
    name(c, "home", "ESV Türkheim"), name(c, "guest", "EV Buchloe")
    assert colors(c) == (BLUE, colors(c)[1]) and colors(c)[1] != BLUE
    name(c, "home", "EV Buchloe"), name(c, "guest", "ESV Türkheim")          # the other way round
    assert colors(c)[1] == YELLOW
    assert all(e["color"] not in (BLUE, YELLOW) for e in c.get("/api/teams").json() if e["name"] == "EV Buchloe")


def test_ac1_462_the_team_library(rig):
    c, _, _ = rig
    name(c, "home", "ESV Türkheim"), name(c, "guest", "EV Buchloe")
    new_game(c)
    pick(c, "guest", "ESV Türkheim"), pick(c, "home", "EV Buchloe")
    assert colors(c)[1] == YELLOW
    pick(c, "home", "ESV Türkheim")
    assert colors(c)[0] == BLUE


def test_ac1_462_hockeydata(rig):
    c, _, _ = rig
    hd_pick(c, "guest", HOME_ID)                                            # its logo is green: never its colour
    assert colors(c)[1] == YELLOW
    hd_pick(c, "home", HOME_ID)
    assert colors(c)[0] == BLUE


def test_ac1_462_hockeyonline_link(rig):
    c, _, ho = rig
    ho.live[REAL_ID] = snapshot(home=sheet_team("EV Nordstadt", "EVN", "#123456", "/logos/team/11.png"),
                                away=sheet_team("ESV Türkheim", "ESVT", "#c9bc30", "/logos/team/12.png"))
    s = c.post("/api/ho/game", json={"ref": REAL_ID}).json()
    assert (s["home"]["name"], s["guest"]["name"]) == ("EV Nordstadt", "ESV Türkheim")
    assert colors(c) == ("#123456", YELLOW)


def test_ac1_462_hockeyonline_scoresheet_of_the_relay(rig):
    c, app, _ = rig
    hooks = relay_hooks(app)
    hooks.apply_team("home", "ESV Türkheim", "ET", "#c9bc30"), hooks.apply_team("guest", "EV Pfronten", "EP", "#c00000")
    assert colors(c) == (BLUE, "#c00000")
    hooks.apply_team("home", "EV Pfronten", "EP", "#c00000"), hooks.apply_team("guest", "ESV Türkheim", "ET", "#c9bc30")
    assert colors(c)[1] == YELLOW


def test_ac1_462_the_eisplan(rig):
    c, app, _ = rig
    name(c, "home", "ESV Türkheim", color=RED), name(c, "home", "EV Irgendwo")   # its library entry is red
    assert c.post("/api/eisplan/config", json={"url": "https://calendar.example.invalid/basic.ics"}).status_code == 200
    assert app.state.eisplan.refresh() is True
    e = next(e for e in c.get("/api/eisplan", params={"date": "2026-11-28"}).json()["entries"] if e["type"] == "game")
    assert (e["home"], e["away"]) == ("ESV Türkheim", "EV Buchloe")
    r = c.post("/api/eisplan/adopt", json={"date": "2026-11-28", "start": e["start"], "title": e["title"]})
    assert r.status_code == 200, r.text
    assert colors(c)[0] == BLUE


# ---- AC2: all its teams and spellings, through the library's name matching ------------------------------------------------
@pytest.mark.parametrize("team", ["ESV Türkheim", "ESVT", "Tuerkheim", "TÜRKHEIM", "ESV Türkheim U13", "Celtics Türkheim",
                                  "ESV Türkheim 1b", "ESV Turkheim", "TURKHEIM U15"])
def test_ac2_462_its_teams_and_spellings(rig, team):
    c, _, _ = rig
    name(c, "guest", team)
    assert colors(c)[1] == YELLOW, team


def test_ac2_462_a_library_club_of_it_by_its_abbreviation_or_an_alias(rig):
    c, _, _ = rig
    name(c, "home", "Celtics U15", color=GREEN)
    new_game(c)
    pick(c, "home", "Celtics U15")
    assert colors(c)[0] == GREEN                                            # "Celtics" alone is no mark of it
    c.patch(f"/api/teams/{club_id(c, 'Celtics U15')}", json={"abbr": "TUR"}).raise_for_status()
    name(c, "guest", "Celtics Junioren")
    c.patch(f"/api/teams/{club_id(c, 'Celtics Junioren')}", json={"aliases": ["ESVT Junioren", "Türkheim Junioren"]}).raise_for_status()
    new_game(c)
    pick(c, "home", "Celtics U15"), pick(c, "guest", "Celtics Junioren")
    assert colors(c) == (BLUE, YELLOW)


@pytest.mark.parametrize("team", ["Türkheimer SV", "Turkheimer SV", "Celtics", "ESV Traunstein", "Turkestan"])
def test_ac2_462_other_names_are_not_it(team):
    assert not is_home_team(team)


def test_ac2_462_a_reload_of_the_library_renews_the_check(rig, tmp_path):
    """A backup restore writes teams.json and reloads it: an abbreviation it brings counts at once (the check is kept per revision)."""
    c, app, _ = rig
    name(c, "home", "Celtics U15", color=GREEN)
    new_game(c)
    assert colors(c)[0] == GREEN
    raw = json.loads((tmp_path / "teams.json").read_text())
    for e in raw["teams"]:
        if e["name"] == "Celtics U15":
            e["abbr"] = "TUR"
    (tmp_path / "teams.json").write_text(json.dumps(raw))
    lib = app.state.cup.library                                              # the team library of the app
    before = lib.revision
    lib.reload()
    assert lib.revision != before
    new_game(c)
    assert colors(c)[0] == BLUE


def test_ac2_462_a_short_name_alone_is_not_it(rig):
    c, _, _ = rig
    name(c, "home", "ESV Traunstein", short="ESVT", color=GREEN)
    new_game(c)
    assert colors(c)[0] == GREEN


# ---- AC3: the other club changes, never Türkheim --------------------------------------------------------------------------
def test_ac3_462_an_opponent_that_looks_alike_wears_white(rig):
    c, _, _ = rig
    name(c, "home", "EV Blaustadt", color=NAVY), name(c, "guest", "EV Gelbstadt", color="#f0c20a")
    new_game(c)                                                             # their library colours, no hand colour any more
    pick(c, "home", "EV Blaustadt"), name(c, "guest", "ESV Türkheim")
    assert colors(c) == (NAVY, YELLOW)
    name(c, "home", "ESV Türkheim"), pick(c, "guest", "EV Blaustadt")
    assert colors(c) == (BLUE, WHITE)
    pick(c, "guest", "EV Gelbstadt")
    assert colors(c) == (BLUE, "#f0c20a")
    name(c, "home", "EV Gelbstadt"), name(c, "guest", "ESV Türkheim")
    assert colors(c) == (WHITE, YELLOW)


def test_ac3_462_trikot_wechseln_changes_the_other_club(rig):
    c, _, _ = rig
    name(c, "home", "EV Gelbstadt", color="#f0c20a")                          # by hand: it stays although it looks alike
    c.patch(f"/api/teams/{club_id(c, 'EV Gelbstadt')}", json={"color_away": RED}).raise_for_status()
    name(c, "guest", "ESV Türkheim")
    assert colors(c) == ("#f0c20a", YELLOW)
    assert c.post("/api/teams/clash/switch").status_code == 200              # the guest would go first: here the other club
    assert colors(c) == (RED, YELLOW)


# ---- AC4: a colour picked by hand wins, for that game only ----------------------------------------------------------------
def test_ac4_462_a_hand_colour_wins_for_that_game_only(rig):
    c, app, _ = rig
    name(c, "home", "ESV Türkheim"), name(c, "guest", "EV Buchloe")
    c.post("/api/team/home", json={"color": RED}).raise_for_status()
    pick(c, "guest", "EV Buchloe")                                          # another load in the same game
    relay_hooks(app).apply_team("home", "ESV Türkheim", "ET", "#c9bc30")    # and the scoresheet
    assert colors(c)[0] == RED
    new_game(c)
    assert colors(c)[0] == BLUE
    c.post("/api/team/home", json={"jersey": "away"}).raise_for_status()   # its away jersey at home, by hand
    assert colors(c)[0] == YELLOW
    new_game(c)
    assert colors(c)[0] == BLUE


# ---- AC5: an older library entry, and the other clubs ---------------------------------------------------------------------
def test_ac5_462_an_entry_with_another_colour_and_no_away_colour_gives_blue_and_yellow(rig):
    c, _, _ = rig
    name(c, "home", "ESV Türkheim"), name(c, "guest", "EV Buchloe", color=GREEN)
    cid = club_id(c, "ESV Türkheim")
    c.patch(f"/api/teams/{cid}", json={"color_home": RED}).raise_for_status()
    before = {e["name"]: e for e in c.get("/api/teams").json()}
    assert before["ESV Türkheim"]["color"] == RED and before["ESV Türkheim"]["color_away"] is None
    assert colors(c)[0] == BLUE
    new_game(c)
    pick(c, "home", "EV Buchloe"), pick(c, "guest", "ESV Türkheim")
    s = c.get("/api/state").json()
    assert colors(c) == (GREEN, YELLOW) and s["guest"]["jerseys"] == {"home": BLUE, "away": YELLOW}
    assert c.post("/api/team/guest", json={"jersey": "away"}).status_code == 200      # no 409 no_away_color
    after = {e["name"]: e for e in c.get("/api/teams").json()}
    for team in ("ESV Türkheim", "EV Buchloe"):                               # the library is not written by the rule
        assert {k: after[team][k] for k in ("color", "color_away")} == {k: before[team][k] for k in ("color", "color_away")}


def test_ac5_462_a_game_without_it_does_not_change(rig):
    c, app, _ = rig
    name(c, "home", "EV Blaustadt", color=NAVY), name(c, "guest", "EV Buchloe", color="#2050d8")
    new_game(c)
    pick(c, "home", "EV Blaustadt"), pick(c, "guest", "EV Buchloe")
    relay_hooks(app).apply_team("guest", "EV Buchloe", "EVB", "#2a55dd")
    assert colors(c) == (NAVY, "#2a55dd")                                    # no rule: a clash stays a hint


# ---- AC-opp: the other club's colour, scoresheet before hockeydata before the clock's -------------------------------------
def test_acopp_462_hockeyonline_link_scoresheet_then_hockeydata_crest_then_the_clock(rig):
    c, _, ho = rig
    home = sheet_team("ESV Türkheim", "ESVT", None, None)
    ho.live[REAL_ID] = snapshot(home=home, away=sheet_team("EV Nordstadt", "EVN", "#123456", "/logos/team/11.png"))
    c.post("/api/ho/game", json={"ref": REAL_ID}).raise_for_status()
    assert colors(c) == (BLUE, "#123456")                                    # the scoresheet's
    ho.live[REAL_ID] = snapshot(home=home, away=sheet_team("EV Nordstadt", "EVN", None, "/logos/team/11.png"), seq=2)
    c.post("/api/ho/refresh").raise_for_status()
    crest = crests.dominant_color(ho.logos[11])
    assert crest and colors(c) == (BLUE, crest)                              # none on the sheet: its hockeydata crest's
    ho.live[REAL_ID] = snapshot(home=home, away=sheet_team("EV Nordstadt", "EVN", None, None), seq=3)
    c.patch(f"/api/teams/{club_id(c, 'EV Nordstadt')}", json={"color_away": GREEN}).raise_for_status()
    c.post("/api/ho/refresh").raise_for_status()
    assert colors(c) == (BLUE, GREEN)                                        # neither: the clock's colour of the club (away jersey)


def test_acopp_462_hockeydata_before_the_clock(rig):
    c, _, _ = rig
    name(c, "guest", "EHC Nordstadt", color=GREEN)                          # the clock's colour of the club
    new_game(c)
    hd_pick(c, "guest", OPP_ID)
    assert colors(c)[1] == GREEN                                             # without Türkheim: as before
    name(c, "home", "ESV Türkheim"), hd_pick(c, "guest", OPP_ID)
    assert colors(c) == (BLUE, crests.dominant_color(red_on_white()))         # facing it: hockeydata's
    pick(c, "guest", "EHC Nordstadt")
    assert colors(c) == (BLUE, GREEN)                                        # the library alone gives the clock's


def test_acopp_462_relay_without_a_colour_or_crest_the_clubs_library_colour(rig):
    """The relay's sheet names another opponent without a colour and without a crest: the clock's colour of that club (its library
    entry), not the colour the side wore for the club before."""
    c, app, _ = rig
    name(c, "home", "ESV Türkheim"), name(c, "guest", "EV Pfronten", color=GREEN), name(c, "guest", "EV Buchloe", color=RED)
    new_game(c)
    assert colors(c) == (BLUE, RED)
    relay_hooks(app).apply_team("guest", "EV Pfronten", "EVP", None)
    assert colors(c) == (BLUE, GREEN)
    relay_hooks(app).apply_team("guest", "EV Unbekannt", "EVU", None)          # no club of the library: the side's colour stays
    assert colors(c) == (BLUE, GREEN)


def test_acopp_462_relay_the_home_side_first_then_tuerkheim_as_the_guest(rig):
    """The relay applies home before guest (gameinfo.py): the other club at home, without a colour or crest, still gets its library
    colour once ESV Türkheim arrives as the guest of the same frame."""
    c, app, _ = rig
    name(c, "home", "EV Pfronten", color=GREEN), name(c, "home", "EV Buchloe", color=RED), name(c, "guest", "EV Gelbstadt")
    new_game(c)
    assert colors(c)[0] == RED
    hooks = relay_hooks(app)
    hooks.apply_team("home", "EV Pfronten", "EVP", None)
    hooks.apply_team("guest", "ESV Türkheim", "ET", None)
    hooks.changed()
    assert colors(c) == (GREEN, YELLOW)


def test_acopp_462_relay_a_frames_colours_count_for_its_teams_and_that_frame_only(rig):
    """What a frame gave a side counts only while that side has the team it was given for, and only until the frame is applied."""
    c, app, _ = rig
    purple = "#7b2cbf"
    name(c, "home", "EV Pfronten", color=GREEN), name(c, "home", "EV Buchloe", color=RED), name(c, "guest", "EV Gelbstadt")
    new_game(c)
    hooks = relay_hooks(app)
    hooks.apply_team("home", "EV Pfronten", "EVP", None)
    name(c, "home", "EV Buchloe")                                           # the operator, before the guest of the frame comes in
    hooks.apply_team("guest", "ESV Türkheim", "ET", None)
    hooks.changed()
    assert colors(c) == (RED, YELLOW)
    hooks.apply_team("home", "EV Pfronten", "EVP", None)
    hooks.changed()
    assert colors(c) == (GREEN, YELLOW)
    c.patch(f"/api/teams/{club_id(c, 'EV Pfronten')}", json={"color_home": purple}).raise_for_status()
    new_game(c)                                                             # the club's new colour comes on with the next game
    assert colors(c) == (purple, YELLOW)
    hooks.apply_team("guest", "ESV Türkheim", "ET", "#c9bc30")              # a later frame with the guest only
    hooks.changed()
    assert colors(c) == (purple, YELLOW)


def test_acopp_462_relay_the_away_jersey_on_the_guest_side(rig):
    """The clock's colour of the other club on the relay: its away jersey on the guest side when it has one, its home jersey at home."""
    c, app, _ = rig
    name(c, "guest", "EV Pfronten", color=GREEN)
    c.patch(f"/api/teams/{club_id(c, 'EV Pfronten')}", json={"color_away": RED}).raise_for_status()
    name(c, "guest", "EV Gelbstadt"), name(c, "home", "EV Irgendwo")
    new_game(c)
    hooks = relay_hooks(app)
    hooks.apply_team("home", "ESV Türkheim", "ET", None), hooks.apply_team("guest", "EV Pfronten", "EVP", None)
    assert colors(c) == (BLUE, RED)
    hooks.changed()
    hooks.apply_team("home", "EV Pfronten", "EVP", None), hooks.apply_team("guest", "ESV Türkheim", "ET", None)
    assert colors(c) == (GREEN, YELLOW)


def test_ac1_462_two_of_its_teams_wear_their_own_jerseys(rig):
    c, _, _ = rig
    name(c, "home", "ESV Türkheim U13"), name(c, "guest", "ESV Türkheim U15")
    assert colors(c) == (BLUE, YELLOW)


def test_ac1_462_a_crest_never_gives_it_another_colour(rig):
    c, _, _ = rig
    name(c, "home", "ESV Türkheim")
    r = c.post("/api/team/home/logo", files={"file": ("a.png", red_on_white(), "image/png")})
    assert r.status_code == 200 and colors(c)[0] == BLUE


@pytest.mark.parametrize("form", ["NFC", "NFD"])
def test_ac2_462_a_name_in_any_unicode_form(form):
    for team in ("ESV Türkheim", "Celtics Türkheim", "TÜRKHEIM"):
        assert is_home_team(unicodedata.normalize(form, team)), (form, team)
    assert is_home_club(unicodedata.normalize(form, "ESV Türkheim"))


def test_acopp_462_relay_scoresheet_then_its_crest(rig):
    c, app, _ = rig
    hooks = relay_hooks(app)
    hooks.apply_team("home", "ESV Türkheim", "ET", None), hooks.apply_team("guest", "EV Pfronten", "EP", "#c00000")
    assert colors(c) == (BLUE, "#c00000")
    hooks.apply_team("guest", "EV Füssen", "EVF", None)
    hooks.apply_crest("guest", hooks.store_crest(red_on_white()))
    assert colors(c) == (BLUE, crests.dominant_color(red_on_white()))


# ---- #512: which names are ESV Türkheim, in a game and in the cup (``game_colors`` is the cup's check, api_cup.py) -----------
def blue_and_yellow(team):
    """``team`` on either side, ordinary game and cup: (blue at home, yellow away) or (nothing of the rule)."""
    wanted = {"home": RED, "guest": GREEN}
    cup = (game_colors({"home": team, "guest": "EV Pfronten"}, wanted)["home"] == BLUE,
           game_colors({"home": "EV Pfronten", "guest": team}, wanted)["guest"] == YELLOW)
    return (is_home_team(team), *cup)


@pytest.mark.parametrize("team", ["SG Buchloe/Türkheim", "SG Türkheim/Buchloe", "SG Buchloe-Türkheim", "SG Türkheim-Buchloe",
                                  "SG EV Pfronten / ESV Türkheim", "SG Buchloe/Turkheim U15", "SG Tuerkheim/Buchloe"])
def test_ac1_512_a_joint_team_with_tuerkheim(rig, team):
    assert blue_and_yellow(team) == (True, True, True)
    c, _, _ = rig
    name(c, "guest", team)
    assert colors(c)[1] == YELLOW


@pytest.mark.parametrize("team", ["TUS Türkheim", "TuS Tuerkheim", "TSV Türkheim", "Eisstadion Türkheim", "SG Buchloe/TUS Türkheim",
                                  "Türkheimer SV", "SG Buchloe/Türkheimer SV", "Bad Dürkheim", "Erkheim", "SG Erkheim/Buchloe",
                                  "Untertürkheim", "Obertürkheim"])
def test_ac2_512_other_clubs_are_not_it(rig, team):
    assert blue_and_yellow(team) == (False, False, False)
    c, _, _ = rig
    name(c, "guest", team, color=GREEN)
    new_game(c)
    assert colors(c)[1] == GREEN


@pytest.mark.parametrize("team", ["ESV Turkheim", "ESV Tuerkheim"])
def test_ac3_512_without_the_umlaut_also_in_the_cup(team):
    assert blue_and_yellow(team) == (True, True, True)


def test_ac4_512_of_the_cup_and_the_alias_table_only_tuerkheim_matches():
    plan = json.loads((Path(crests.__file__).parent / "data" / "celticscup2026.json").read_text(encoding="utf-8"))
    names = {t[k] for t in plan["teams"] for k in ("name", "shortName")}
    names |= {x for club, spellings in CLUBS.items() for x in (club, *spellings)}
    own = {"ESV Türkheim", "ESVT", "Türkheim", "Tuerkheim", "TUR"}
    assert own <= names and {n for n in names if any(blue_and_yellow(n))} == own
