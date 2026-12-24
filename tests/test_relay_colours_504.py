"""Issue #504: on the HockeyOnline relay the opponent of ESV Türkheim wears the scoresheet's colour, else its crest's, else its library
colour (the away jersey on the guest side), whatever the frame order, roster frames or later revisions; and the colour the rule gave
it goes when ESV Türkheim leaves the sheet (owner 2026-12-23, #462 AC-opp). AC1 runs the real threaded relay flow (FakeRelay, the
GameInfo worker, a crest download that takes 0.5 s); AC2 pins the guards of the relay hooks at the hook seam."""
import time

import pytest
from eisplan_fakes import SAMPLE, Clock, Feed
from fastapi.testclient import TestClient
from hd_fakes import png
from ho_relay_fakes import FakeRelay, wait_for

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import FakeHo

BLUE, YELLOW, WHITE = "#1d5bd6", "#f2c100", "#eef4f9"
RED, GREEN, NAVY, GOLD = "#c8102e", "#1f9d3a", "#1e50d0", "#ffd700"      # NAVY looks like Türkheim's blue
FAST = {"sample_s": 0.02, "backoff": (0.05, 0.1, 0.2), "ping_first_s": 0.05, "ping_every_s": 30.0, "ack_timeout_s": 2.0}
GAME = "6f1c2a3e-4b5d-4e6f-8a7b-9c0d1e2f3a4b"
GREY_LOGO = png(20, 20, lambda x, y: (128, 128, 128, 255), pad=300)                      # a crest without a strong colour
GREEN_LOGO = png(20, 20, lambda x, y: (31, 157, 58, 255) if 3 <= x < 17 else (255, 255, 255, 255), pad=300)


class SlowHo(FakeHo):
    """hockey-online whose crests take ``delay`` seconds to download (the verifier's reproduction of #504 finding 1)."""
    delay = 0.5

    def __call__(self, url, headers=None, max_bytes=0):
        if "/logos/" in url:
            time.sleep(self.delay)
        return super().__call__(url, headers, max_bytes)


def team(name, short=None, bg=None, logo=None):
    return {"name": name, "short": short, "bg": bg, "ink": None, "logo": logo}


def info(rev, home, guest, rosters=0):
    return {"t": "game-info", "rev": rev, "game": GAME, "home": home, "guest": guest, "rosters": rosters}


def roster(rev, side):
    return {"t": "roster", "rev": rev, "team": side, "part": 1, "parts": 1, "players": [{"n": 1, "name": "Max Keller", "pos": "G"}]}


def colors(c):
    s = c.get("/api/state").json()
    return s["home"]["color"].lower(), s["guest"]["color"].lower()


def name(c, side, club, **kw):
    r = c.post(f"/api/team/{side}", json={"name": club, **kw})
    assert r.status_code == 200, r.text


def club_id(c, club):
    return next(e["id"] for e in c.get("/api/teams", params={"q": club}).json() if e["name"] == club)


def new_game(c):
    c.post("/api/preset", json={"key": "DEB_SENIOR"}).raise_for_status()


@pytest.fixture
def relay(tmp_path, monkeypatch):
    """The app with a paired v3 relay link; hockey-online's crests download slowly."""
    monkeypatch.setattr("stadionuhr.eisplan.service.fetch", Feed(SAMPLE))
    monkeypatch.setattr("stadionuhr.eisplan.service._now", Clock())
    fake = FakeRelay()
    fake.v2 = fake.v3 = True
    ho = SlowHo()
    ho.logos[13] = GREY_LOGO
    app = create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "captures", data_dir=tmp_path / "data", ho_http=ho,
                     ho_relay_kw={"base": fake.base, "ws_base": fake.ws_base, **FAST})
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()

        def pair():
            _link, code = fake.create_link()
            assert c.post("/api/ho/relay/pair", json={"code": code}).status_code == 200
            wait_for(lambda: c.get("/api/ho/relay/status").json()["state"] == "online", what="online")
        yield c, fake, pair
    fake.close()


def side_of(c, s):
    return c.get("/api/state").json()[s]


# ---- AC1: the threaded relay flow ----------------------------------------------------------------------------------------
def test_ac1_504_a_roster_frame_during_the_crest_download_of_the_home_side(relay):
    """Finding 1: Buchloe red at home, then Pfronten (no colour, a crest without a strong colour) at home and ESV Türkheim as the
    guest, with one roster frame that comes while the home crest downloads: Pfronten wears its library colour, not Buchloe's red."""
    c, fake, pair = relay
    name(c, "home", "EV Pfronten", color=GREEN), name(c, "home", "EV Buchloe", color=RED), name(c, "guest", "EV Gelbstadt")
    new_game(c)
    assert colors(c)[0] == RED
    pair()
    fake.host_game_info(info(1, team("EV Pfronten", "EVP", None, "/logos/team/13.png"), team("ESV Türkheim", "ESVT"), rosters=1),
                        [roster(1, "home")])
    wait_for(lambda: side_of(c, "guest")["name"] == "ESV Türkheim" and side_of(c, "home")["logo_url"], what="both sides applied")
    wait_for(lambda: (c.get("/api/state").json()["ho_info"] or {}).get("players", {}).get("home") == 1, what="the roster")
    assert colors(c) == (GREEN, YELLOW)


def test_ac1_504_tuerkheim_arrives_in_a_later_revision(relay):
    """Finding 2: revision 1 Pfronten (no colour) against another guest, revision 2 changes only the guest to ESV Türkheim: Pfronten,
    whose head revision 2 does not apply again, wears its library colour."""
    c, fake, pair = relay
    name(c, "home", "EV Pfronten", color=GREEN), name(c, "home", "EV Buchloe", color=RED), name(c, "guest", "EV Irgendwo")
    new_game(c)
    pair()
    home = team("EV Pfronten", "EVP")
    fake.host_game_info(info(1, home, team("EV Gelbstadt", "EVG", GOLD)))
    wait_for(lambda: side_of(c, "guest")["name"] == "EV Gelbstadt", what="revision 1")
    assert colors(c) == (RED, GOLD)                                             # no ESV Türkheim: as before
    fake.host_game_info(info(2, home, team("ESV Türkheim", "ESVT")))
    wait_for(lambda: side_of(c, "guest")["name"] == "ESV Türkheim", what="revision 2")
    assert colors(c) == (GREEN, YELLOW)


@pytest.mark.parametrize("sheet", [NAVY, None], ids=["the-sheets-colour", "the-library-colour"])
def test_ac1_504_the_opponent_leaves_white_when_tuerkheim_leaves_the_sheet(relay, sheet):
    """Finding 3: facing ESV Türkheim at home a club that looks like its blue wears white; a later revision puts another club at home
    instead: the guest wears its own colour again (the sheet's, else its library colour), no leftover white."""
    c, fake, pair = relay
    name(c, "guest", "EV Blaustadt", color=NAVY), name(c, "guest", "EV Irgendwo"), name(c, "home", "EV Irgendwo II")
    new_game(c)
    pair()
    guest = team("EV Blaustadt", "EVB", sheet)
    fake.host_game_info(info(1, team("ESV Türkheim", "ESVT"), guest))
    wait_for(lambda: side_of(c, "guest")["name"] == "EV Blaustadt" and side_of(c, "home")["name"] == "ESV Türkheim", what="rev 1")
    assert colors(c) == (BLUE, WHITE)
    fake.host_game_info(info(2, team("EV Gelbstadt", "EVG", GOLD), guest))
    wait_for(lambda: side_of(c, "home")["name"] == "EV Gelbstadt", what="revision 2")
    assert colors(c) == (GOLD, NAVY)


# ---- AC2: the guards of the relay hooks ----------------------------------------------------------------------------------
@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr("stadionuhr.eisplan.service.fetch", Feed(SAMPLE))
    monkeypatch.setattr("stadionuhr.eisplan.service._now", Clock())
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=FakeHo(), hd_key="k")
    with TestClient(app) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        [hooks] = [f.__self__.hooks for f in app.state.ho_relay.game_info_listeners]
        yield c, hooks


def test_ac2_504_the_sheets_colour_comes_before_its_crest(rig):
    """A crest with a strong colour never replaces the colour the sheet gave the opponent (``side in self.bare``)."""
    c, hooks = rig
    hooks.apply_team("home", "ESV Türkheim", "ET", None), hooks.apply_team("guest", "EV Pfronten", "EVP", "#c00000")
    hooks.apply_crest("guest", hooks.store_crest(GREEN_LOGO))
    hooks.changed()
    assert colors(c) == (BLUE, "#c00000")


def test_ac2_504_a_crest_without_a_colour_leaves_the_library_colour(rig):
    """The opponent at home without a sheet colour and with a grey crest, ESV Türkheim the guest of the same frame: the library
    colour, not the colour the side wore before (the crest-colour fallback of ``apply_crest``)."""
    c, hooks = rig
    name(c, "home", "EV Pfronten", color=GREEN), name(c, "home", "EV Buchloe", color=RED), name(c, "guest", "EV Gelbstadt")
    new_game(c)
    hooks.apply_team("home", "EV Pfronten", "EVP", None)
    hooks.apply_crest("home", hooks.store_crest(GREY_LOGO))
    hooks.apply_team("guest", "ESV Türkheim", "ET", None)
    hooks.changed()
    assert colors(c) == (GREEN, YELLOW)


def test_ac2_504_a_hand_colour_ends_with_its_game_also_without_the_colours_step(rig):
    """A new journal epoch ends a hand colour even where the new game keeps the teams without the colours step (a practice start):
    the next scoresheet frame gives the opponent its own colour again (the ``journal.epoch`` check of ``hand_color``)."""
    c, hooks = rig
    name(c, "guest", "EV Pfronten", color=GREEN), name(c, "home", "ESV Türkheim")
    new_game(c)
    assert colors(c) == (BLUE, GREEN)
    c.post("/api/team/guest", json={"color": RED}).raise_for_status()          # by hand, for this game
    hooks.apply_team("guest", "EV Pfronten", "EVP", None)
    assert colors(c) == (BLUE, RED)
    assert c.post("/api/practice/start").status_code == 200
    assert colors(c) == (BLUE, RED)                                             # the board keeps its colours
    hooks.apply_team("guest", "EV Pfronten", "EVP", None)
    assert colors(c) == (BLUE, GREEN)


def test_ac2_504_a_crest_takes_the_team_library_before_the_board(rig, team_lock_order):
    """``apply_crest`` runs the rule, which reads the team library: it takes the library lock before the board lock (#416). The
    autouse fixture fails on the other order; here it is asked right after the crest."""
    c, hooks = rig
    hooks.apply_team("home", "ESV Türkheim", "ET", None), hooks.apply_team("guest", "EV Füssen", "EVF", None)
    hooks.apply_crest("guest", hooks.store_crest(GREEN_LOGO))
    assert team_lock_order == [] and colors(c)[1] == "#1f9d3a"


# ---- AC1 at the hook seam: what the sheet gave a side, and the end of the rule ------------------------------------------
def test_ac1_504_a_hand_colour_stays_when_tuerkheim_leaves_the_sheet(rig):
    """The colour the rule gave the other club goes when ESV Türkheim leaves the sheet, but not one the operator picked by hand."""
    c, hooks = rig
    name(c, "guest", "EV Blaustadt", color=NAVY)
    new_game(c)
    hooks.apply_team("home", "ESV Türkheim", "ET", None), hooks.apply_team("guest", "EV Blaustadt", "EVB", None)
    assert colors(c) == (BLUE, WHITE)
    c.post("/api/team/guest", json={"color": WHITE}).raise_for_status()        # white by hand, for this game
    hooks.apply_team("home", "EV Gelbstadt", "EVG", GOLD)
    assert colors(c) == (GOLD, WHITE)


def test_ac1_504_a_crest_taken_away_no_longer_gives_its_colour(rig):
    """A later revision takes the crest of the club at home away; when ESV Türkheim then comes as the guest, the club wears its
    library colour, not the colour of the crest it no longer has."""
    c, hooks = rig
    purple = png(20, 20, lambda x, y: (123, 44, 191, 255), pad=300)
    name(c, "home", "EV Pfronten", color=GREEN), name(c, "home", "EV Buchloe", color=RED), name(c, "guest", "EV Gelbstadt")
    new_game(c)
    hooks.apply_team("home", "EV Pfronten", "EVP", None)
    hooks.apply_crest("home", hooks.store_crest(purple))
    hooks.clear_crest("home")
    hooks.apply_team("guest", "ESV Türkheim", "ET", None)
    assert colors(c) == (GREEN, YELLOW)


def test_ac1_504_a_club_the_rule_left_alone_keeps_its_colour_when_tuerkheim_leaves(rig):
    """Only a colour the rule chose over the club's own goes when ESV Türkheim leaves: a club the library does not know, without a
    colour on the sheet, keeps the side's colour (#462) before and after."""
    c, hooks = rig
    name(c, "guest", "EV Buchloe", color=RED)
    new_game(c)
    hooks.apply_team("home", "ESV Türkheim", "ET", None), hooks.apply_team("guest", "EV Unbekannt", "EVU", None)
    assert colors(c) == (BLUE, RED)
    hooks.apply_team("home", "EV Gelbstadt", "EVG", GOLD)
    assert colors(c) == (GOLD, RED)
