"""Team picker API: local library and hockeydata teams in one list, per-league load, pick with logo and colour,
colour from the crest and the user's override. The hockeydata transport is a fake: no network."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hd_fakes import STANDINGS, Net, envelope, png, red_on_white

from stadionuhr import teams
from stadionuhr.engine import Engine
from stadionuhr.hdindex import Resp
from stadionuhr.server import create_app
from stadionuhr.state import DEFAULT_TEAM_COLORS, Scoreboard
from stadionuhr.transport import MockTransport

LEAGUE = 20971
BLUE = png(20, 20, lambda x, y: (10, 60, 200, 255) if 3 <= x < 17 else (255, 255, 255, 255), pad=300)
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><circle r="4" fill="red"/></svg>'


def make(tmp_path, net=None, key="test-key-not-real"):
    net = net or Net({"/Standings?": envelope(STANDINGS), "/11.png": Resp(200, None, red_on_white()),
                      "/12.png": Resp(404, None, b"")})
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, hd_http=net, hd_key=key)
    return TestClient(app), net


def hex_rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def test_new_game_has_no_names_no_crest_and_default_colours(tmp_path):
    with make(tmp_path)[0] as c:
        s = c.get("/api/state").json()
        assert s["home"]["name"] is None and s["home"]["logo_url"] is None and s["home"]["color_auto"] is False
        assert s["home"]["color"] == DEFAULT_TEAM_COLORS["home"] and s["guest"]["color"] == DEFAULT_TEAM_COLORS["guest"]


def test_league_search_is_offline_and_opening_a_league_costs_one_request_once(tmp_path):
    c, net = make(tmp_path)
    with c:
        leagues = c.get("/api/hd/leagues", params={"q": "u15"}).json()
        assert leagues and net.calls == []
        lg = c.get(f"/api/hd/leagues/{LEAGUE}").json()
        names = {t["name"]: t for t in lg["teams"]}
        assert names["TEV Miesbach"]["short"] == "" and names["ESV Kaufbeuren"]["short"] == "ESV"
        assert names["ESV Kaufbeuren"]["logo_url"] == "/api/hd/logo/12.png" and names["ESV Kaufbeuren"]["in_library"] is False
        c.get(f"/api/hd/leagues/{LEAGUE}")
        assert len(net.calls) == 1
        c.post(f"/api/hd/leagues/{LEAGUE}/refresh").raise_for_status()
        assert len(net.calls) == 2
        assert c.get("/api/hd/leagues/1").status_code == 404


def test_rate_limit_is_passed_on_with_retry_after(tmp_path):
    c, _ = make(tmp_path, Net({"/Standings?": Resp(429, 90.0, b"")}))
    with c:
        r = c.get(f"/api/hd/leagues/{LEAGUE}")
        assert r.status_code == 429 and int(r.headers["retry-after"]) >= 90


def test_search_lists_local_first_then_cached_hockeydata_teams_with_a_source_tag(tmp_path):
    c, net = make(tmp_path)
    with c:
        c.post("/api/team/home", json={"name": "Kölner Haie", "short": "KEC", "color": "#c8102e"})
        c.get(f"/api/hd/leagues/{LEAGUE}")
        n = len(net.calls)
        rows = c.get("/api/teams/search", params={"q": "e"}).json()
        assert rows[0]["source"] == "local" and rows[0]["name"] == "Kölner Haie"
        hd = [r for r in rows if r["source"] == "hd"]
        assert {r["name"] for r in hd} == {"EHC Klostersee Grafing Wölfe", "ESV Kaufbeuren", "TEV Miesbach"}
        assert all(r["leagues"] and r["crest_url"].startswith("/api/hd/logo/") for r in hd)
        assert [r["name"] for r in c.get("/api/teams/search", params={"q": "esv"}).json()] == ["ESV Kaufbeuren"]
        assert len(net.calls) == n                                       # searching never makes a request


def test_picking_a_hockeydata_team_stores_logo_colour_names_and_works_offline_next_time(tmp_path):
    c, net = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        s = c.post("/api/team/home/hd/11").json()
        h = s["home"]
        assert h["name"] == "EHC Klostersee Grafing Wölfe" and h["short"] == "EHK" and h["logo_url"] and h["color_auto"] is True
        assert hex_rgb(h["color"]) == (200, 16, 46)
        assert len(c.get("/api/crests").json()) == 1
        (lib,) = c.get("/api/teams").json()
        assert lib["ho_team_id"] == "11" and lib["short"] == "EHK" and lib["color_auto"] is True and lib["crest"]
        logo_calls = [u for u, _ in net.calls if "team-logos" in u]
        assert len(logo_calls) == 1
        assert c.get("/api/teams/search", params={"q": "ehk"}).json()[0]["source"] == "local"      # no duplicate hd row
        assert [r["source"] for r in c.get("/api/teams/search", params={"q": "ehk"}).json()] == ["local"]
    offline = Net()
    c2, _ = make(tmp_path, offline)
    with c2:
        c2.post("/api/team/guest/library", json={"id": lib["id"]}).raise_for_status()
        assert c2.get("/api/state").json()["guest"]["logo_url"] and offline.calls == []


def test_a_team_without_a_logo_applies_without_a_crest_and_with_the_default_colour(tmp_path):
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        g = c.post("/api/team/guest/hd/12").json()["guest"]
        assert g["name"] == "ESV Kaufbeuren" and g["logo_url"] is None and g["color"] == DEFAULT_TEAM_COLORS["guest"]
        assert c.get("/api/hd/logo/12.png").status_code == 404
        assert c.get("/api/hd/logo/11.png").headers["content-type"] == "image/png"
        assert c.post("/api/team/home/hd/999").status_code == 404           # only teams of an opened league


def test_picked_team_with_the_same_names_updates_the_entry_and_keeps_a_custom_colour(tmp_path):
    c, _ = make(tmp_path)
    with c:
        c.post("/api/team/home", json={"name": "EHC Klostersee Grafing Wölfe", "short": "EHK", "color": "#00aa00"})
        c.get(f"/api/hd/leagues/{LEAGUE}")
        h = c.post("/api/team/home/hd/11").json()["home"]
        assert h["name"] == "EHC Klostersee Grafing Wölfe" and h["color"] == "#00aa00" and h["color_auto"] is False
        (lib,) = c.get("/api/teams").json()
        assert lib["color_custom"] is True and lib["ho_team_id"] == "11" and lib["crest"]


def test_picked_team_with_the_same_short_but_another_long_name_is_another_club_and_never_renames_the_entry(tmp_path):
    """Changed: the short name is no identity key, a long name is."""
    c, _ = make(tmp_path)
    with c:
        c.post("/api/team/home", json={"name": "EHC Klostersee", "short": "EHK", "color": "#00aa00"})      # user colour
        c.get(f"/api/hd/leagues/{LEAGUE}")
        assert {t["id"]: t["in_library"] for t in c.get(f"/api/hd/leagues/{LEAGUE}").json()["teams"]}[11] is False
        h = c.post("/api/team/home/hd/11").json()["home"]
        assert h["name"] == "EHC Klostersee Grafing Wölfe" and h["color_auto"]
        lib = {e["name"]: e for e in c.get("/api/teams").json()}
        assert set(lib) == {"EHC Klostersee", "EHC Klostersee Grafing Wölfe"}
        assert lib["EHC Klostersee"]["color"] == "#00aa00" and lib["EHC Klostersee"]["ho_team_id"] is None
        e = lib["EHC Klostersee Grafing Wölfe"]
        assert e["crest"] and e["ho_team_id"] == "11" and not e["color_custom"]


def test_crest_sets_the_colour_unless_the_user_chose_one(tmp_path):
    c, _ = make(tmp_path)
    with c:
        h = c.post("/api/team/home/logo", files={"file": ("a.png", BLUE, "image/png")}).json()["home"]
        assert hex_rgb(h["color"]) == (10, 60, 200) and h["color_auto"] is True
        h = c.post("/api/team/home/logo", files={"file": ("b.png", red_on_white(), "image/png")}).json()["home"]
        assert hex_rgb(h["color"]) == (200, 16, 46) and h["color_auto"] is True          # still automatic: follows the crest
        h = c.post("/api/team/home", json={"color": "#00aa00"}).json()["home"]            # the user overrides
        assert h["color"] == "#00aa00" and h["color_auto"] is False
        h = c.post("/api/team/home/logo", files={"file": ("a.png", BLUE, "image/png")}).json()["home"]
        assert h["color"] == "#00aa00" and h["color_auto"] is False                       # a crest change never overwrites it


def test_the_override_survives_a_library_round_trip(tmp_path):
    c, _ = make(tmp_path)
    with c:
        c.post("/api/team/home", json={"name": "Haie", "short": "KEC", "color": "#00aa00"})
        c.post("/api/team/home/logo", files={"file": ("a.png", BLUE, "image/png")})
        (lib,) = c.get("/api/teams").json()
        assert lib["color"] == "#00aa00" and lib["color_custom"] is True
        c.post("/api/team/guest/library", json={"id": lib["id"]})
        c.post("/api/team/guest/logo", files={"file": ("r.png", red_on_white(), "image/png")})
        assert c.get("/api/state").json()["guest"]["color"] == "#00aa00"


def test_png_without_a_usable_colour_falls_back_to_the_side_default_and_svg_leaves_the_colour(tmp_path):
    c, _ = make(tmp_path)
    grey = png(8, 8, lambda x, y: (128, 128, 128, 255), pad=300)
    with c:
        c.post("/api/team/guest/logo", files={"file": ("a.png", BLUE, "image/png")})
        g = c.post("/api/team/guest/logo", files={"file": ("g.png", grey, "image/png")}).json()["guest"]
        assert g["color"] == DEFAULT_TEAM_COLORS["guest"] and g["color_auto"] is False
        c.post("/api/team/home/logo", files={"file": ("a.png", BLUE, "image/png")})
        h = c.post("/api/team/home/logo", files={"file": ("a.svg", SVG, "image/svg+xml")}).json()["home"]
        assert hex_rgb(h["color"]) == (10, 60, 200) and h["color_auto"] is False


def test_own_club_is_created_in_the_library_and_applied(tmp_path):
    c, _ = make(tmp_path)
    with c:
        e = c.post("/api/teams", json={"name": "EHC Eigenbau", "short": "EHE", "side": "home", "color": "#e8710a"}).json()
        assert e["short"] == "EHE" and e["crest_url"] is None
        s = c.post("/api/team/home/library", json={"id": e["id"]}).json()["home"]
        assert s["name"] == "EHC Eigenbau" and s["color"] == "#e8710a" and s["logo_url"] is None
        assert c.post("/api/teams", json={"name": "", "color": "#e8710a"}).status_code == 422
        assert c.post("/api/teams", json={"name": "X", "color": "red"}).status_code == 422


def test_team_names_up_to_48_characters_are_kept(tmp_path):
    long = "EHC Klostersee Grafing Wölfe 1957 e.V. Abt. Eishockey"[:48]
    c, _ = make(tmp_path)
    with c:
        assert c.post("/api/team/home", json={"name": long, "short": "EHK"}).json()["home"]["name"] == long
        assert c.get("/api/teams").json()[0]["name"] == long
        assert c.post("/api/team/home", json={"name": "x" * 49}).status_code == 422


def test_without_a_data_folder_the_picker_still_works_in_memory():
    net = Net({"/Standings?": envelope(STANDINGS), "/11.png": Resp(200, None, red_on_white())})
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", trusted_hosts={"testclient"}, hd_http=net, hd_key="k")) as c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        assert c.post("/api/team/home/hd/11").json()["home"]["logo_url"]


@pytest.mark.parametrize("path", ["/api/teams/search", "/api/hd/leagues", f"/api/hd/leagues/{LEAGUE}", "/api/hd/logo/11.png"])
def test_picker_endpoints_need_an_operator(tmp_path, path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path, trusted_hosts=set(), hd_http=Net(), hd_key="k")
    with TestClient(app) as c:
        assert c.get(path).status_code == 401


def test_free_entry_of_a_picked_club_is_409_exists_and_keeps_the_club_as_it_is(tmp_path):
    """Design E (was: merged into the picked club): the free entry never changes a club that exists."""
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        c.post("/api/team/home/hd/11").raise_for_status()
        (before,) = c.get("/api/teams").json()
        for body in ({"name": "EHC Klostersee Grafing Wölfe", "short": "EHK", "color": "#123456"},
                     {"name": "EHC Klostersee Grafing Wölfe", "short": "EHK"}):
            r = c.post("/api/teams", json=body)
            assert r.status_code == 409 and r.json()["detail"] == {**r.json()["detail"], "code": "exists",
                                                                    "id": before["id"]}
        assert c.get("/api/teams").json() == [before]


def test_a_malformed_http_answer_is_a_502_never_a_500(tmp_path):
    import http.client

    from stadionuhr.hdindex import HdHttp

    def connect(*a, **k):
        raise http.client.BadStatusLine("garbage")
    hosts = {"api.hockeydata.net", "my.hockeyonline.app"}
    transport = HdHttp(hosts, resolver=lambda host, port, type=0: [(2, 1, 6, "", ("93.184.216.34", port))], connect=connect)
    c, _ = make(tmp_path, transport)
    with c:
        assert c.get(f"/api/hd/leagues/{LEAGUE}").status_code == 502
        assert c.post(f"/api/hd/leagues/{LEAGUE}/refresh").status_code == 502
        assert c.get("/api/hd/logo/11.png").status_code == 502


# ---- review 2: colour and crest ownership, with the payloads the panel really sends ---------------------------------

TEAMLIB = Path(__file__).parent.parent / "stadionuhr" / "web" / "panel" / "teamlib.js"
FORM_CHECK = Path(__file__).parent / "teamlib_form_check.mjs"


def free_entry(name, short, side, picked=None):
    """The calls the real teamlib.js "Eigenen Verein anlegen" form makes when the user fills it in and taps "Anlegen",
    run through node with stubbed browser modules (tests/teamlib_form_check.mjs); ``picked`` taps the red colour tile.
    Returns the body of the POST /api/teams call."""
    args = ["node", str(FORM_CHECK), str(TEAMLIB), side, name, short] + (["1"] if picked else [])
    out = subprocess.run(args, capture_output=True, text=True, timeout=30, check=True).stdout
    calls = json.loads(out)
    assert [c["url"] for c in calls] == ["/api/teams", f"/api/team/{side}/library"]
    return calls[0]["body"]


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


@needs_node
def test_the_free_entry_form_applies_the_existing_club_on_409_exists():
    """Design E: "Anlegen" with the name of a club in the library loads that club (its id from the 409), unchanged."""
    out = subprocess.run(["node", str(FORM_CHECK), str(TEAMLIB), "guest", "EV Neu", "EVN"], capture_output=True, text=True,
                         timeout=30, check=True, env={**os.environ, "EXISTS_ID": "abcdef123456"}).stdout
    assert json.loads(out) == [{"url": "/api/teams", "body": {"name": "EV Neu", "short": "EVN", "side": "guest"}},
                               {"url": "/api/team/guest/library", "body": {"id": "abcdef123456"}}]


@needs_node
def test_the_panel_sends_a_colour_only_when_the_user_picked_one():
    assert free_entry("EV Neu", " EVN ", "guest") == {"name": "EV Neu", "short": "EVN", "side": "guest"}
    assert free_entry("EV Neu", "EVN", "home", picked=True) == {"name": "EV Neu", "short": "EVN", "side": "home",
                                                                "color": "#c8102e"}


@needs_node
def test_free_entry_with_an_untouched_colour_keeps_the_custom_colour_of_a_picked_team(tmp_path):
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        c.post("/api/team/home/hd/11").raise_for_status()
        cid = c.get("/api/state").json()["home"]["club_id"]
        c.patch(f"/api/teams/{cid}", json={"color_home": "#00aa00"}).raise_for_status()   # saved explicitly
        r = c.post("/api/teams", json=free_entry("EHC Klostersee Grafing Wölfe", "EHK", "home"))
        assert r.status_code == 409 and r.json()["detail"]["id"] == cid            # the panel then applies that club
        h = c.post("/api/team/home/library", json={"id": cid}).json()["home"]
        assert h["color"] == "#00aa00" and h["logo_url"]
        (lib,) = c.get("/api/teams").json()
        assert lib["color"] == "#00aa00" and lib["color_custom"] is True


@needs_node
def test_free_entry_of_a_new_club_without_a_picked_colour_gets_the_side_default_not_custom(tmp_path):
    c, _ = make(tmp_path)
    with c:
        e = c.post("/api/teams", json=free_entry("EV Neu", "EVN", "guest")).json()
        assert e["color"] == DEFAULT_TEAM_COLORS["guest"] and e["color_custom"] is False
        g = c.post("/api/team/guest/library", json={"id": e["id"]}).json()["guest"]
        assert g["color"] == DEFAULT_TEAM_COLORS["guest"]
        r = c.post("/api/teams", json=free_entry("EV Neu", "EVN", "guest", picked=True))     # exists now: unchanged
        assert r.status_code == 409 and r.json()["detail"]["id"] == e["id"]
        e = c.post("/api/teams", json=free_entry("EV Neu 1b", "EVN", "guest", picked=True)).json()
        assert e["color"] == "#c8102e" and e["color_custom"] is True


def test_typing_the_name_of_a_library_team_on_a_board_without_crest_keeps_the_library_crest(tmp_path):
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        c.post("/api/team/home/hd/11").raise_for_status()
        (lib,) = c.get("/api/teams").json()
        assert lib["crest"]
        # the guest board has no crest; the operator types the same club there (Modus page: name and short only): the
        # club is loaded onto the side with its crest, the library is not written
        g = c.post("/api/team/guest", json={"name": "EHC Klostersee Grafing Wölfe", "short": "EHK"}).json()["guest"]
        assert g["logo_url"]
        (after,) = c.get("/api/teams").json()
        assert after["crest"] == lib["crest"] and after["ho_team_id"] == "11"
        c.post("/api/team/guest", json={"color": "#123456"}).raise_for_status()             # any later edit: still kept
        assert c.get("/api/teams").json()[0]["crest"] == lib["crest"]
        c.delete("/api/team/guest/logo").raise_for_status()                                  # the user removes it: gone
        assert c.get("/api/teams").json()[0]["crest"] is None


# ---- review finding (8bd6226): a hockeydata pick of a library club loads that club, the library fields stay -------
# aliases are not here: a confirmed pick may append hockeydata's spellings
CLUB_FIELDS = ("name", "short", "abbr", "color", "color_away", "color_custom")


def lib_rows(c):
    return {e["id"]: e for e in c.get("/api/teams").json()}


def club_fields(e):
    return {k: e[k] for k in CLUB_FIELDS}


def test_hd_pick_of_a_library_club_by_name_keeps_its_short_and_colours_and_fills_the_empty_hd_id(tmp_path):
    """Probe: "ESV Kaufbeuren" / KAUF stays KAUF after the hockeydata pick of team 12 (hockeydata short "ESV")."""
    c, _ = make(tmp_path)
    with c:
        e0 = c.post("/api/teams", json={"name": "ESV Kaufbeuren", "short": "KAUF", "color": "#0b2a5b"}).json()
        c.get(f"/api/hd/leagues/{LEAGUE}")
        g = c.post("/api/team/guest/hd/12").json()["guest"]
        assert (g["name"], g["short"], g["color"], g["jersey"]) == ("ESV Kaufbeuren", "KAUF", "#0b2a5b", "home")
        (e1,) = lib_rows(c).values()
        assert e1["id"] == e0["id"] and club_fields(e1) == club_fields(e0) and e1["ho_team_id"] == "12"


def test_hd_pick_of_a_board_created_club_keeps_short_and_colour_and_only_fills_the_missing_crest(tmp_path):
    """Probe: the Klostersee entry keeps KLO and #eef4f9 after the hockeydata pick of team 11 (a crest in red)."""
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        c.post("/api/team/guest", json={"name": "EHC Klostersee Grafing Wölfe", "short": "KLO"}).raise_for_status()
        (e0,) = lib_rows(c).values()
        assert (e0["short"], e0["color"], e0["crest"]) == ("KLO", DEFAULT_TEAM_COLORS["guest"], None)
        c.post("/api/team/home", json={"name": "x"}).raise_for_status()
        h = c.post("/api/team/home/hd/11").json()["home"]
        assert (h["name"], h["short"], h["color"]) == ("EHC Klostersee Grafing Wölfe", "KLO", DEFAULT_TEAM_COLORS["guest"])
        assert h["logo_url"] and h["color_auto"] is False
        e1 = lib_rows(c)[e0["id"]]
        assert club_fields(e1) == club_fields(e0) and e1["crest"] and e1["ho_team_id"] == "11"
        assert not e1["color_auto"]


def test_hd_pick_never_replaces_a_crest_or_hd_id_the_club_has(tmp_path):
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        c.post("/api/team/home/hd/11").raise_for_status()
        (e0,) = lib_rows(c).values()
        c.post("/api/team/home", json={"ho_team_id": "777"}).raise_for_status()      # linked elsewhere meanwhile
        c.post("/api/team/guest", json={"name": "y"}).raise_for_status()
        g = c.post("/api/team/guest/hd/11").json()["guest"]
        e1 = lib_rows(c)[e0["id"]]
        assert e1["crest"] == e0["crest"] and e1["ho_team_id"] == "777" and club_fields(e1) == club_fields(e0)
        assert g["name"] == "EHC Klostersee Grafing Wölfe" and g["logo_url"]


@pytest.mark.parametrize("how", ["abbr", "alias_of_name", "alias_of_short", "ho_team_id"])
def test_hd_pick_matches_a_club_by_abbreviation_alias_or_hd_id_and_loads_it(tmp_path, how):
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        if how == "ho_team_id":
            c.post("/api/team/home", json={"name": "Wölfe", "short": "WÖL", "ho_team_id": "11"}).raise_for_status()
        else:
            c.post("/api/team/home", json={"name": "Wölfe", "short": "WÖL"}).raise_for_status()
            body = {"abbr": {"abbr": "EHK"}, "alias_of_name": {"aliases": ["EHC Klostersee Grafing Woelfe"]},
                    "alias_of_short": {"aliases": ["ehk"]}}[how]
            cid = c.get("/api/state").json()["home"]["club_id"]
            c.patch(f"/api/teams/{cid}", json=body).raise_for_status()
        (e0,) = lib_rows(c).values()
        c.post("/api/team/home", json={"name": ""}).raise_for_status()
        h = c.post("/api/team/guest/hd/11").json()["guest"]
        assert (h["name"], h["short"]) == ("Wölfe", "WÖL")
        (e1,) = lib_rows(c).values()                        # no second entry
        assert e1["id"] == e0["id"] and club_fields(e1) == club_fields(e0) and e1["ho_team_id"] == "11" and e1["crest"]


def test_hd_pick_of_an_unknown_club_creates_an_entry_from_the_hockeydata_data_and_leaves_others(tmp_path):
    c, _ = make(tmp_path)
    with c:
        other = c.post("/api/teams", json={"name": "EV Füssen", "short": "EVF", "color": "#ffd700"}).json()
        c.get(f"/api/hd/leagues/{LEAGUE}")
        c.post("/api/team/home/hd/11").raise_for_status()
        rows = {e["name"]: e for e in lib_rows(c).values()}
        assert set(rows) == {"EV Füssen", "EHC Klostersee Grafing Wölfe"}
        assert club_fields(rows["EV Füssen"]) == club_fields(other)
        new = rows["EHC Klostersee Grafing Wölfe"]
        assert new["short"] == "EHK" and new["ho_team_id"] == "11" and new["crest"] and new["color_auto"] is True


# ---- design D: a club linked to another hockeydata id is never found by the hockeydata short name ------------------
def test_hd_pick_never_takes_a_club_with_another_hd_id_by_the_short_name(tmp_path):
    """probe5 S3: "ESV Kempten" (abbreviation ESV, hockeydata id 999); the pick of hockeydata 12 "ESV Kaufbeuren"
    (short "ESV") creates Kaufbeuren and leaves Kempten as it is."""
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        cid = c.post("/api/team/home", json={"name": "ESV Kempten", "short": "KEM", "ho_team_id": "999"}).json()["home"]["club_id"]
        c.patch(f"/api/teams/{cid}", json={"abbr": "ESV"}).raise_for_status()
        c.post("/api/team/home", json={"name": ""}).raise_for_status()
        kempten = lib_rows(c)[cid]
        assert kempten["ho_team_id"] == "999" and kempten["abbr"] == "ESV"
        g = c.post("/api/team/guest/hd/12").json()["guest"]
        assert (g["name"], g["short"]) == ("ESV Kaufbeuren", "ESV") and g["club_id"] != cid
        rows = lib_rows(c)
        assert club_fields(rows[cid]) == club_fields(kempten) and rows[cid]["ho_team_id"] == "999"
        assert rows[g["club_id"]]["ho_team_id"] == "12" and rows[g["club_id"]]["name"] == "ESV Kaufbeuren"


def test_hd_pick_by_the_short_name_takes_a_club_without_an_hd_id_once_and_then_by_its_id(tmp_path):
    """probe5 S4: "Wölfe" with the alias EHK and no hockeydata id is the club of hockeydata 11 (short EHK); the pick
    links it, a second pick finds it by the id; other teams create their own entries."""
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        cid = c.post("/api/team/home", json={"name": "Wölfe", "short": "WÖL"}).json()["home"]["club_id"]
        c.patch(f"/api/teams/{cid}", json={"aliases": ["EHK"]}).raise_for_status()
        for n in range(2):
            g = c.post("/api/team/guest/hd/11").json()["guest"]
            assert g["club_id"] == cid and (g["name"], g["short"]) == ("Wölfe", "WÖL")
            assert lib_rows(c)[cid]["aliases"] == ["EHK"]     # a guess, then a pick by the guessed id: still no alias
        assert lib_rows(c)[cid]["ho_team_id"] == "11" and len(lib_rows(c)) == 1 and lib_rows(c)[cid]["id_guessed"] is True
        c.patch(f"/api/teams/{cid}", json={"short": "WÖL"}).raise_for_status()       # the user saves the club: confirmed
        assert lib_rows(c)[cid]["id_guessed"] is False
        c.post("/api/team/guest/hd/11").raise_for_status()
        assert lib_rows(c)[cid]["aliases"] == ["EHK", "EHC Klostersee Grafing Wölfe"]
        g = c.post("/api/team/guest/hd/12").json()["guest"]
        assert g["club_id"] != cid and len(lib_rows(c)) == 2
        e = lib_rows(c)[cid]
        assert (e["name"], e["short"], e["aliases"]) == ("Wölfe", "WÖL", ["EHK", "EHC Klostersee Grafing Wölfe"])   # confirmed by the save, then picked


def test_find_hd_short_name_route_only_matches_clubs_without_an_hd_id(tmp_path):
    L = teams.TeamLibrary(tmp_path / "teams.json")
    linked = L.remember("ESV Kempten", abbr="ESV", ho_team_id="999")
    assert L.find_hd("ESV Kaufbeuren", "ESV", "12") is None
    assert L.find_hd("ESV Kaufbeuren", "ESV", "999")["id"] == linked["id"]          # its own id still finds it
    assert L.find_hd("ESV Kempten", "XYZ", "12")["id"] == linked["id"]             # the full name always does
    free = L.remember("Wölfe", aliases=["EHK"])
    assert L.find_hd("EHC Klostersee", "ehk", "11")["id"] == free["id"]


def test_hd_pick_matches_and_writes_in_one_hold_of_the_library_lock(tmp_path, monkeypatch):
    seen: list = []
    for meth in ("update", "touch", "remember"):
        real = getattr(teams.TeamLibrary, meth)

        def wrap(self, *a, _real=real, _m=meth, **k):
            seen.append((_m, self.lock._is_owned()))
            return _real(self, *a, **k)
        monkeypatch.setattr(teams.TeamLibrary, meth, wrap)
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        c.post("/api/team/home/hd/11").raise_for_status()          # new club (create)
        c.post("/api/team/guest/hd/11").raise_for_status()         # known club with crest and id: touch
        c.post("/api/team/home", json={"name": "Wölfe"}).raise_for_status()
        c.post("/api/team/guest/hd/12").raise_for_status()         # another new club
    assert [m for m, _ in seen] == ["remember", "touch", "remember", "remember"]
    assert all(owned for _, owned in seen), seen


# ---- SPEC match order: hockeydata id, then full name/abbr/alias, then the short-name route -------------------------
def test_find_hd_matches_the_hd_id_before_the_name_and_never_gives_one_id_to_two_clubs(tmp_path):
    L = teams.TeamLibrary(tmp_path / "teams.json")
    linked = L.remember("Klostersee Wölfe", abbr="KLW", ho_team_id="11")
    named = L.remember("EHC Klostersee Grafing Wölfe")                     # the hockeydata name, no id, used later
    assert L.find_hd("EHC Klostersee Grafing Wölfe", "EHK", "11")["id"] == linked["id"]
    assert L.find_hd("EHC Klostersee Grafing Wölfe", "EHK", "")["id"] == named["id"]


def test_hd_pick_with_a_name_club_and_an_id_club_loads_the_id_club_and_writes_no_second_id(tmp_path):
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        c.post("/api/team/home", json={"name": "Wölfe", "short": "WÖL", "ho_team_id": "11"}).raise_for_status()
        c.post("/api/team/guest", json={"name": "EHC Klostersee Grafing Wölfe"}).raise_for_status()
        c.post("/api/team/home", json={"name": ""}).raise_for_status()
        c.post("/api/team/guest", json={"name": ""}).raise_for_status()
        before = lib_rows(c)
        g = c.post("/api/team/guest/hd/11").json()["guest"]
        rows = lib_rows(c)
        assert g["name"] == "Wölfe" and len(rows) == 2
        assert sorted(e["ho_team_id"] or "" for e in rows.values()) == ["", "11"]
        assert {k: club_fields(v) for k, v in rows.items()} == {k: club_fields(v) for k, v in before.items()}


def test_hd_pick_of_a_known_club_is_best_effort_when_the_library_cannot_be_written(tmp_path):
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        c.post("/api/teams", json={"name": "EHC Klostersee Grafing Wölfe", "short": "KLO", "color": "#0b2a5b"}).raise_for_status()
        (tmp_path / "teams.json").unlink()
        (tmp_path / "teams.json").mkdir()                                  # unwritable: the fill is skipped
        r = c.post("/api/team/guest/hd/11")
        assert r.status_code == 200, r.text
        assert (r.json()["guest"]["name"], r.json()["guest"]["short"]) == ("EHC Klostersee Grafing Wölfe", "KLO")


def test_hd_pick_adds_the_long_name_but_never_the_short_name_as_an_alias_of_a_club_found_by_id(tmp_path):
    """A confirmed pick: the club found by the hockeydata id learns the hockeydata
    long name; the short name (EHK) never; a manual alias stays first; a second pick adds nothing."""
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        cid = c.post("/api/team/home", json={"name": "Wölfe", "short": "WÖL", "ho_team_id": "11"}).json()["home"]["club_id"]
        c.patch(f"/api/teams/{cid}", json={"aliases": ["Hand"]}).raise_for_status()
        for _ in range(2):
            c.post("/api/team/guest/hd/11").raise_for_status()
        assert lib_rows(c)[cid]["aliases"] == ["Hand", "EHC Klostersee Grafing Wölfe"]


def test_hd_pick_of_an_unknown_club_and_a_taken_spelling_add_no_alias(tmp_path):
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        g = c.post("/api/team/guest/hd/11").json()["guest"]
        assert lib_rows(c)[g["club_id"]]["aliases"] == []            # a new club has its name, nothing else to add
        other = c.post("/api/teams", json={"name": "Wolfsrudel"}).json()
        c.patch(f"/api/teams/{other['id']}", json={"aliases": ["Wölfe XL"]}).raise_for_status()
        c.post("/api/team/home", json={"name": "Wölfe XL"}).raise_for_status()
        c.post("/api/team/home", json={"name": ""})
        h = c.post("/api/team/home/hd/11").json()["home"]            # the id finds the club of the first pick
        assert lib_rows(c)[h["club_id"]]["aliases"] == []


def test_hd_pick_in_a_test_game_never_writes_the_library_and_only_sets_the_board(tmp_path):
    """Owner rule (decision night item 8): a test or practice game never writes the library: no club is created, no
    hockeydata id or crest is filled, no alias is added; the pick still sets the side for that game."""
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        known = c.post("/api/teams", json={"name": "EHC Klostersee Grafing Wölfe", "short": "KLO", "color": "#0b2a5b"}).json()
        c.patch(f"/api/teams/{known['id']}", json={"aliases": ["Hand"]}).raise_for_status()
        before = lib_rows(c)
        assert c.post("/api/practice/start").json()["journal"]["test"] == "practice"
        h = c.post("/api/team/home/hd/11").json()["home"]                 # a library club: loaded as it is
        assert h["name"] == "EHC Klostersee Grafing Wölfe" and h["short"] == "KLO"
        g = c.post("/api/team/guest/hd/12").json()["guest"]               # no such club: the board only
        assert g["name"] == "ESV Kaufbeuren" and g["short"] == "ESV"
        assert lib_rows(c) == before


def test_a_jersey_change_on_a_side_set_board_only_by_a_test_game_pick_is_a_clear_409(tmp_path):
    c, _ = make(tmp_path)
    with c:
        c.get(f"/api/hd/leagues/{LEAGUE}")
        c.post("/api/practice/start").raise_for_status()
        c.post("/api/team/guest/hd/12").raise_for_status()
        r = c.post("/api/team/guest", json={"jersey": "home"})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "board_only"
        assert lib_rows(c) == {}
