"""#595 (owner report 2026-12-27, a live league game): the Eisplan and the team library picked "EHC <town>" for the guest, a
different club of the same town than the "EV <town>" of the hockey-online game, and the clock kept that club's name, crest and
colours although it was linked. Fictional clubs only: "EV Nordstadt" and "EHC Nordstadt" are two clubs of one town.

AC1 a linked game whose game info names a club different from the Eisplan or alias pick shows the game info's club, crest and
    colours on panel and board, also mid-game in a pause, without touching score, penalties or clock;
AC2 the alias matching never takes "EV <town>" for "EHC <town>" or the other way round, and the town alone is not enough;
AC3 ESV Türkheim's own colour rule (blue at home, yellow away) still holds;
AC4 these tests.
The lowest seam: the club matching itself (eisplan/aliases.py, teams.py) for AC2, the app (create_app with a fake hockey-online)
for AC1 and AC3."""
import pytest
from fastapi.testclient import TestClient
from hd_fakes import png, red_on_white

from stadionuhr import teams
from stadionuhr.eisplan.aliases import CLUBS, AliasTable
from stadionuhr.eisplan.classify import classify
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import FakeHo, snapshot

BLUE, YELLOW = "#1d5bd6", "#f2c100"                  # ESV Türkheim at home and away (#462)
GOLD, RED, GREEN = "#d4a017", "#c8102e", "#1f9d3a"                     # EHC Nordstadt's jerseys; EV Nordstadt's colour on the sheet
REAL_ID = "ZyXwVuTsRqPoNmLkJiHgFe"
EV_ID = 13                                           # EV Nordstadt's hockeydata id (its logo path names it)
EHC_CREST = png(16, 16, lambda x, y: (212, 160, 23, 255), pad=300)     # gold: the other club's crest
EV_CREST = red_on_white(28, 28)                      # red and white: hockey-online's crest of EV Nordstadt


@pytest.fixture
def rig(tmp_path):
    ho = FakeHo()
    ho.logos[EV_ID] = EV_CREST
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=ho)
    with TestClient(app) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        yield c, app, ho


def state(c):
    return c.get("/api/state").json()


def club(c, team):
    return next(e for e in c.get("/api/teams", params={"q": team}).json() if e["name"] == team)


def sheet_team(team, short, bg, logo):
    return {"name": team, "short": short, "bg": bg, "fg": "#ffffff", "colorsChosen": bg is not None, "logo": logo}


def ehc_on_the_guest_side(c, *, aliases=("EV Nordstadt",), ho_team_id=None, home="ESV Türkheim"):
    """The board as the Eisplan left it: ESV Türkheim at home, the library's "EHC Nordstadt" (gold, its own crest) as the guest.
    ``aliases``: what an earlier "Übernehmen" taught the club (the title's spelling, teams.confirm_alias)."""
    c.post("/api/team/home", json={"name": home}).raise_for_status()
    c.post("/api/team/guest", json={"name": "EHC Nordstadt", "color": GOLD}).raise_for_status()
    c.post("/api/team/guest/logo", files={"file": ("ehc.png", EHC_CREST, "image/png")}).raise_for_status()
    c.patch(f"/api/teams/{club(c, 'EHC Nordstadt')['id']}",
            json={"color_away": GOLD, "aliases": list(aliases)}).raise_for_status()
    if ho_team_id:                                   # a hockeydata pick of earlier gave the club this id
        c.post("/api/team/guest", json={"ho_team_id": ho_team_id}).raise_for_status()
    s = state(c)
    assert s["guest"]["name"] == "EHC Nordstadt" and c.get("/api/team/guest/logo").content == EHC_CREST
    return club(c, "EHC Nordstadt")


def link_ev(c, ho, *, short="EVN", bg=RED, home=("ESV Türkheim", "ESVT")):
    ho.live[REAL_ID] = snapshot(home=sheet_team(*home, None, None),
                                away=sheet_team("EV Nordstadt", short, bg, f"/logos/team/{EV_ID}.png"))
    r = c.post("/api/ho/game", json={"ref": REAL_ID})
    assert r.status_code == 200, r.text
    return state(c)


def assert_ev_on_the_guest_side(c, s, before_ehc):
    assert s["guest"]["name"] == "EV Nordstadt"
    assert c.get("/api/team/guest/logo").content == EV_CREST          # hockey-online's crest, not the other club's
    assert s["guest"]["club_id"] != before_ehc["id"]
    after = club(c, "EHC Nordstadt")                                    # the other club is left as it was
    assert (after["ho_team_id"], after["crest"], after["color_away"], after["short"]) == \
        (before_ehc["ho_team_id"], before_ehc["crest"], GOLD, before_ehc["short"])


# ---- AC1: the linked game's club wins over the Eisplan and alias pick ----------------------------------------------------------
def test_ac1_595_a_linked_game_shows_its_club_crest_and_colour_over_an_alias_of_the_other_club(rig):
    c, _, ho = rig
    ehc = ehc_on_the_guest_side(c)
    s = link_ev(c, ho)
    assert_ev_on_the_guest_side(c, s, ehc)
    assert s["guest"]["color"] == RED


def test_ac1_595_a_town_alone_as_alias_and_short_name_does_not_pick_the_other_club(rig):
    c, _, ho = rig
    ehc = ehc_on_the_guest_side(c, aliases=("Nordstadt",))
    s = link_ev(c, ho, short="Nordstadt")
    assert_ev_on_the_guest_side(c, s, ehc)


def test_ac1_595_a_hockeydata_id_the_other_club_got_by_mistake_does_not_pick_it(rig):
    c, _, ho = rig
    ehc = ehc_on_the_guest_side(c, aliases=(), ho_team_id=str(EV_ID))
    s = link_ev(c, ho)
    assert_ev_on_the_guest_side(c, s, ehc)


def test_ac1_595_mid_game_in_a_pause_without_touching_score_penalties_or_clock(rig):
    c, _, ho = rig
    ehc = ehc_on_the_guest_side(c)
    c.post("/api/pregame/begin").raise_for_status()
    c.post("/api/clock/start").raise_for_status()
    c.post("/api/score", json={"team": "home", "value": 2}).raise_for_status()
    c.post("/api/score", json={"team": "guest", "value": 1}).raise_for_status()
    c.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": 17}).raise_for_status()
    c.post("/api/clock/stop").raise_for_status()                       # a pause in the game

    def game(s):
        return ({k: s[k] for k in ("period", "phase", "clock")},
                [(s[t]["score"], s[t]["penalties"]) for t in ("home", "guest")])
    before = game(state(c))
    s = link_ev(c, ho)
    assert_ev_on_the_guest_side(c, s, ehc)
    assert game(s) == before
    c.post("/api/ho/refresh").raise_for_status()                        # "Aktualisieren" in the pause: the same
    assert state(c)["guest"]["name"] == "EV Nordstadt" and game(state(c)) == before


def test_ac1_595_the_scoresheet_of_the_relay_never_takes_the_colour_of_the_other_club(rig):
    """The relay's game info names EV Nordstadt (no club of the library yet) without a colour: never the colour of the club
    whose alias it is; the side keeps its colour until the crest comes, as for any club the library does not know (#462)."""
    c, app, _ = rig
    ehc = ehc_on_the_guest_side(c)
    c.post("/api/team/guest", json={"name": "SC Weststadt", "color": GREEN}).raise_for_status()
    [hooks] = [f.__self__.hooks for f in app.state.ho_relay.game_info_listeners]
    hooks.apply_team("guest", "EV Nordstadt", "EVN", None)
    s = state(c)
    assert (s["guest"]["name"], s["guest"]["color"]) == ("EV Nordstadt", GREEN)
    assert s["guest"]["club_id"] != ehc["id"]


@pytest.mark.parametrize("aliases,ho_team_id", [(("EV Nordstadt",), None), ((), str(EV_ID))], ids=["alias", "id"])
def test_606_ac3_a_listed_type_as_abbreviation_does_not_pick_the_other_club(rig, aliases, ho_team_id):
    c, _, ho = rig
    ehc_on_the_guest_side(c, aliases=aliases, ho_team_id=ho_team_id)
    c.patch(f"/api/teams/{club(c, 'EHC Nordstadt')['id']}", json={"abbr": "EV"}).raise_for_status()
    ehc = club(c, "EHC Nordstadt")
    s = link_ev(c, ho)
    assert_ev_on_the_guest_side(c, s, ehc)


def test_606_ac3_a_listed_type_as_abbreviation_is_no_eisplan_spelling():
    t = AliasTable(lambda: {"EHC Nordstadt": {"abbr": "EV", "aliases": ["EV Nordstadt"]}})
    assert t.resolve("EV Nordstadt") is None


# ---- AC2: "EV <town>" is never "EHC <town>", the town alone is not enough -------------------------------------------------------
def table(**clubs):
    return AliasTable(lambda: {name: {"abbr": "", "aliases": list(aliases)} for name, aliases in clubs.items()})


def test_ac2_595_an_alias_with_another_club_type_never_maps_to_the_club():
    t = table(**{"EHC Nordstadt": ["EV Nordstadt", "E.V. Nordstadt"]})
    assert t.resolve("EV Nordstadt") is None and t.resolve("ev nordstadt") is None
    assert t.resolve("EHC Nordstadt") == "EHC Nordstadt"
    t = table(**{"EV Nordstadt": ["EHC Nordstadt"]})                    # and the other way round
    assert t.resolve("EHC Nordstadt") is None and t.resolve("EV Nordstadt") == "EV Nordstadt"
    t = table(**{"EHC Nordstadt": ["EV Nordstadt"], "EV Nordstadt": []})
    assert t.resolve("EV Nordstadt") == "EV Nordstadt" and t.resolve("EHC Nordstadt") == "EHC Nordstadt"


def test_ac2_595_the_town_alone_names_no_club_when_two_clubs_of_the_town_are_known():
    assert table(**{"EHC Nordstadt": ["Nordstadt"]}).resolve("Nordstadt") == "EHC Nordstadt"   # one club of the town: as before
    t = table(**{"EHC Nordstadt": ["Nordstadt"], "EV Nordstadt": []})
    assert t.resolve("Nordstadt") is None
    assert classify("ESVT - Nordstadt", t).away == "Nordstadt"                                  # the title's text, no club
    assert classify("ESVT - EV Nordstadt", table(**{"EHC Nordstadt": ["EV Nordstadt", "Nordstadt"]})).away == "EV Nordstadt"


def test_ac2_595_the_built_in_table_names_no_club_by_another_club_type():
    for name, aliases in CLUBS.items():
        own = teams.club_type(name)[0]
        assert not [a for a in aliases if teams.club_type(a)[0] not in ("", own)], name


def lib_with(tmp_path, *entries):
    lib = teams.TeamLibrary(tmp_path / "teams.json")
    for name, kw in entries:
        e = lib.create(name)
        if kw:
            lib.update(e["id"], **kw)
    return lib


def test_ac2_595_the_team_library_never_takes_one_club_of_a_town_for_the_other(tmp_path):
    lib = lib_with(tmp_path, ("EHC Nordstadt", {"aliases": ["EV Nordstadt", "Nordstadt"], "abbr": "EVN"}))
    ehc = lib.key_for("EHC Nordstadt")
    assert lib.key_for("EV Nordstadt") is None and lib.view().key_for("EV Nordstadt") is None
    assert lib.key_for("Nordstadt") == ehc and lib.key_for("EVN") == ehc       # one club of the town, its abbreviation: as before
    assert lib.find_hd("EV Nordstadt", "Nordstadt", "") is None                 # the short name alone
    assert lib.find_hd("EV Nordstadt", "EVN", "") is None
    lib.update(ehc, ho_team_id=str(EV_ID))
    assert lib.find_hd("EV Nordstadt", "EVN", str(EV_ID)) is None              # an id the other club got by mistake
    assert lib.find_hd("EHC Nordstadt", "", str(EV_ID))["id"] == ehc
    ev = lib.create("EV Nordstadt")["id"]
    assert lib.key_for("EV Nordstadt") == ev and lib.key_for("Nordstadt") is None   # two clubs of the town: the town alone is none
    assert lib.find_hd("EV Nordstadt", "Nordstadt", str(EV_ID))["id"] == ev


def test_ac2_595_another_club_type_in_the_alias_of_the_other_way_round(tmp_path):
    lib = lib_with(tmp_path, ("EV Nordstadt", {"aliases": ["EHC Nordstadt"]}))
    assert lib.key_for("EHC Nordstadt") is None and lib.find_hd("EHC Nordstadt", "", "") is None


def test_ac2_595_names_without_a_club_type_match_as_before(tmp_path):
    lib = lib_with(tmp_path, ("ESV Türkheim", {"abbr": "TUR", "aliases": ["ESVT", "Türkheim"]}),
                   ("Weststadt/SH", {"aliases": ["SG Weststadt/Südhafen"]}))
    tur = lib.key_for("ESV Türkheim")
    assert lib.key_for("Türkheim") == lib.key_for("ESVT") == lib.key_for("TUR") == tur
    assert lib.key_for("SG Weststadt/Südhafen") == lib.key_for("Weststadt/SH")


def test_ac2_595_a_joint_team_keeps_its_learned_alias(tmp_path):
    joint = "SG Nordstadt/Weststadt"
    lib = lib_with(tmp_path, (joint, {"aliases": ["EV Nordstadt"]}))
    assert lib.key_for("EV Nordstadt") == lib.view().key_for("EV Nordstadt") == lib.key_for(joint) is not None
    assert table(**{joint: ["EV Nordstadt"]}).resolve("EV Nordstadt") == joint


@pytest.mark.parametrize("a,b,other", [("EV Nordstadt", "EHC Nordstadt", True), ("ev nordstadt", "E.H.C. Nordstadt", True),
                                       ("EV Nordstadt", "Nordstadt", False), ("EV Nordstadt", "EV Nordstadt 1b", False),
                                       ("ESV Südhafen", "ESVS", False), ("Nordstädter EV", "NEV", False),
                                       ("ERC Südhafen", "EC Südhafen", True), ("1. EV Nordstadt", "EHC Nordstadt", True),
                                       ("1. EV Nordstadt", "EV Nordstadt", False), ("E. V. Nordstadt", "EV Nordstadt", False),
                                       ("ERV Nordstadt", "EHC Nordstadt", True), ("ESVS 2", "ESV Südhafen 2", False),
                                       ("SG Nordstadt", "EHC Nordstadt", False), ("BAD Nordstadt", "EV Nordstadt", False)])
def test_ac2_595_club_types(a, b, other):
    assert teams.other_club(a, b) is other and teams.other_club(b, a) is other


# ---- #606: numbered, dotted and unlisted prefixes ------------------------------------------------------------------------------
PREFIXED = ["ERV Nordstadt", "1. EV Nordstadt", "1.EV Nordstadt", "E.V. Nordstadt"]


@pytest.mark.parametrize("other", PREFIXED)
def test_606_ac1_ac3_a_prefixed_alias_of_another_type_never_names_the_club(tmp_path, other):
    lib = lib_with(tmp_path, ("EHC Nordstadt", {"aliases": [other]}))
    assert lib.key_for(other) is None and lib.view().key_for(other) is None and lib.find_hd(other, "", "") is None
    assert table(**{"EHC Nordstadt": [other]}).resolve(other) is None
    assert classify(f"ESVT - {other}", table(**{"EHC Nordstadt": [other]})).away == other      # the raw title


@pytest.mark.parametrize("second", ["ERV Nordstadt", "E.R.V. Nordstadt", "1. EV Nordstadt", "E.V. Nordstadt"])
def test_606_ac3_the_town_alone_names_no_club_beside_a_prefixed_second_club(tmp_path, second):
    lib = lib_with(tmp_path, ("EHC Nordstadt", {"aliases": ["Nordstadt"]}), (second, {}))
    assert lib.key_for("Nordstadt") is None
    assert table(**{"EHC Nordstadt": ["Nordstadt"], second: []}).resolve("Nordstadt") is None


@pytest.mark.parametrize("club_name,spelling", [("EV Nordstadt", "EVN Damen"), ("ESV Nordstadt 2", "ESVN II"),
                                                ("EHC Nordstadt", "EHCN Juniors")])
def test_606_ac3_the_clubs_own_initials_with_a_team_word_stay_its_spelling(tmp_path, club_name, spelling):
    lib = lib_with(tmp_path, (club_name, {"aliases": [spelling]}))
    assert lib.key_for(spelling) == lib.view().key_for(spelling) == lib.key_for(club_name) is not None
    assert lib.find_hd(spelling, "", "")["name"] == club_name
    assert table(**{club_name: [spelling]}).resolve(spelling) == club_name


def test_606_ac3_the_clubs_abbreviation_with_a_team_word_stays_its_spelling(tmp_path):
    lib = lib_with(tmp_path, ("EV Nordstadt", {"abbr": "NOS", "aliases": ["NOS Damen"]}))
    assert lib.key_for("NOS Damen") == lib.key_for("EV Nordstadt") is not None
    t = AliasTable(lambda: {"EV Nordstadt": {"abbr": "NOS", "aliases": ["NOS Damen"]}})
    assert t.resolve("NOS Damen") == "EV Nordstadt"


def test_606_ac3_the_home_colour_rule_knows_an_alias_of_initials_and_a_team_word(rig):
    c, _, _ = rig
    c.post("/api/team/home", json={"name": "ESV Türkheim"}).raise_for_status()
    c.patch(f"/api/teams/{club(c, 'ESV Türkheim')['id']}", json={"aliases": ["ESVT Damen"]}).raise_for_status()
    c.post("/api/team/home", json={"name": "SC Weststadt", "color": GREEN}).raise_for_status()
    c.post("/api/team/guest", json={"name": "ESVT Damen"}).raise_for_status()
    s = state(c)
    assert (s["guest"]["name"], s["guest"]["color"]) == ("ESV Türkheim", YELLOW)


@pytest.mark.parametrize("marker", ["SPG", "JSG", "SGM"])
def test_606_ac1_a_joint_team_marker_is_no_club_type(tmp_path, marker):
    joint = f"{marker} Nordstadt/Südhafen"
    lib = lib_with(tmp_path, (joint, {"aliases": ["EV Nordstadt"]}))
    assert lib.key_for("EV Nordstadt") == lib.key_for(joint) is not None
    assert table(**{joint: ["EV Nordstadt"]}).resolve("EV Nordstadt") == joint


# ---- AC3: ESV Türkheim blue at home, yellow away --------------------------------------------------------------------------------
def test_ac3_595_tuerkheim_blue_at_home(rig):
    c, _, ho = rig
    ehc_on_the_guest_side(c)
    s = link_ev(c, ho)
    assert (s["home"]["color"], s["guest"]["color"]) == (BLUE, RED)


def test_ac3_595_tuerkheim_yellow_away(rig):
    c, _, ho = rig
    c.post("/api/team/guest", json={"name": "ESV Türkheim"}).raise_for_status()
    c.post("/api/team/home", json={"name": "EHC Nordstadt", "color": GOLD}).raise_for_status()
    c.patch(f"/api/teams/{club(c, 'EHC Nordstadt')['id']}", json={"aliases": ["EV Nordstadt"]}).raise_for_status()
    ho.live[REAL_ID] = snapshot(home=sheet_team("EV Nordstadt", "EVN", RED, f"/logos/team/{EV_ID}.png"),
                                away=sheet_team("ESV Türkheim", "ESVT", "#c9bc30", None))
    c.post("/api/ho/game", json={"ref": REAL_ID}).raise_for_status()
    s = state(c)
    assert (s["home"]["name"], s["home"]["color"], s["guest"]["color"]) == ("EV Nordstadt", RED, YELLOW)

