"""Team library on the clock (stadionuhr/teams.py, <data>/teams.json) and its API; the team colour field."""
import json
import os

import pytest
from fastapi.testclient import TestClient

from stadionuhr import teams
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import DEFAULT_TEAM_COLORS, Scoreboard
from stadionuhr.transport import MockTransport

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 64
CREST = "0123456789abcdef"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        self.t += 1
        return self.t


def lib(path=None, **kw):
    return teams.TeamLibrary(path, clock=Clock(), **kw)


# ---- library ---------------------------------------------------------------------------------------

def test_remember_and_get():
    L = lib()
    e = L.remember("EHC Köln", short="KEC", color="#C8102E", crest=CREST, ho_team_id="ho-7")
    assert e["name"] == "EHC Köln" and e["short"] == "KEC" and e["color"] == "#c8102e"
    assert e["crest"] == CREST and e["ho_team_id"] == "ho-7"
    assert L.get(e["id"]) == e and len(L.all()) == 1


def test_same_name_is_one_entry_case_and_umlaut_insensitive_and_updates_fields():
    L = lib()
    a = L.remember("EHC Köln", short="KEC", color="#c8102e")
    b = L.remember("ehc koln", short="kec", color="#0b2a5b", crest=CREST)
    assert a["id"] == b["id"] and len(L.all()) == 1
    e = L.get(b["id"])
    assert e["name"] == "ehc koln" and e["color"] == "#0b2a5b" and e["crest"] == CREST and e["short"] == "kec"
    c = L.remember("Ehc Koeln", color="#c8102e")              # oe = ö: the same full name, the same club
    assert c["id"] == a["id"] and L.remember("EHC KÖLN")["id"] == a["id"] and len(L.all()) == 1
    assert L.get(a["id"])["short"] == "kec"                   # no short name sent: the stored one stays


def test_the_full_name_is_the_key_and_a_new_hockeydata_id_updates_the_entry():
    """Changed: club identity is the folded full name, the short name is no key."""
    L = lib()
    a = L.remember("Kölner Haie", short="KEC", color="#1d5bd6", ho_team_id="ho-1")
    b = L.remember("Koelner Haie", short="kec", color="#1d5bd6", ho_team_id="ho-2")      # new season, new id
    assert a["id"] == b["id"] and len(L.all()) == 1 and L.get(a["id"])["ho_team_id"] == "ho-2"
    c = L.remember("Kölner Haie", color="#1d5bd6")          # no short name sent: the same club
    assert c["id"] == a["id"] and len(L.all()) == 1
    d = L.remember("Haie", short="KEC", color="#1d5bd6")    # the same short name, another full name: another club
    assert d["id"] != a["id"] and len(L.all()) == 2


def test_tev_miesbach_without_short_and_the_u20_with_short_stay_two_with_own_colours_and_crests(tmp_path):
    other = "fedcba9876543210"
    L = lib(tmp_path / "teams.json")
    a = L.remember("TEV Miesbach", color="#c8102e", crest=CREST, color_custom=True)
    b = L.remember("TEV Miesbach U20", short="TEV", color="#0b2a5b", crest=other)
    L.remember("TEV Miesbach")                                  # used again, nothing sent
    L.remember("TEV Miesbach U20", short="TEV")
    rows = {e["name"]: e for e in L.all()}
    assert len(rows) == 2 and a["id"] != b["id"]
    assert rows["TEV Miesbach"]["color"] == "#c8102e" and rows["TEV Miesbach"]["crest"] == CREST
    assert rows["TEV Miesbach U20"]["color"] == "#0b2a5b" and rows["TEV Miesbach U20"]["crest"] == other
    assert {e["id"]: e for e in lib(tmp_path / "teams.json").all()} == {e["id"]: e for e in L.all()}     # reload: same


def test_hamburg_and_crocodiles_hamburg_stay_two():
    L = lib()
    L.remember("Hamburg", color="#c8102e")
    L.remember("Crocodiles Hamburg", short="CHH", color="#0b2a5b")
    L.remember("hamburg")
    assert sorted(e["name"].lower() for e in L.all()) == ["crocodiles hamburg", "hamburg"]


def test_search_exact_short_name_comes_first():
    L = lib()
    L.remember("Kasseler Eishockey", short="KEH", color="#1d5bd6")          # prefix of the long name
    L.remember("EV Kas Nord", short="NOR", color="#1d5bd6")                 # word prefix
    L.remember("Haie", short="Kas", color="#1d5bd6")                        # exact short name
    assert [e["name"] for e in L.search("kas")] == ["Haie", "Kasseler Eishockey", "EV Kas Nord"]


def test_a_colour_the_user_chose_survives_a_later_remember_and_a_crest_change():
    L = lib()
    L.remember("Haie", short="KEC", color="#c8102e", color_custom=True)
    e = L.remember("Haie", short="KEC", color="#00ff00", crest=CREST)                    # crest change, auto colour offered
    assert e["color"] == "#c8102e" and e["color_custom"] is True
    f = L.remember("Haie", short="KEC", color="#0b2a5b", color_custom=True)              # the user picks again
    assert f["color"] == "#0b2a5b"


def test_recency_order_and_use_moves_to_front():
    L = lib()
    ids = [L.remember(n, color="#1d5bd6")["id"] for n in ("A", "B", "C")]
    assert [e["id"] for e in L.search("")] == ids[::-1]
    L.remember("A", color="#1d5bd6")
    assert [e["name"] for e in L.search("")] == ["A", "C", "B"]


def test_search_prefix_before_word_prefix_before_substring_umlauts_ignored():
    L = lib()
    for n in ("Mannheimer ERC", "Düsseldorfer EG", "EHC Düsseldorf", "Eisbären Berlin", "ERC Ingolstadt"):
        L.remember(n, color="#1d5bd6")
    assert [e["name"] for e in L.search("dus")] == ["Düsseldorfer EG", "EHC Düsseldorf"]       # prefix, then word prefix
    assert [e["name"] for e in L.search("dues")] == ["Düsseldorfer EG", "EHC Düsseldorf"]      # ue typed for ü
    assert [e["name"] for e in L.search("EISBAEREN")] == ["Eisbären Berlin"]
    assert [e["name"] for e in L.search("heim")] == ["Mannheimer ERC"]                          # substring
    assert next(e["name"] for e in L.search("erc")) == "ERC Ingolstadt"                          # prefix beats word and substring
    assert L.search("zzz") == []


def test_search_matches_short_name_and_collapses_spaces():
    L = lib()
    L.remember("Kölner Haie", short="KEC", color="#c8102e")
    assert [e["name"] for e in L.search("kec")] == ["Kölner Haie"]
    assert [e["name"] for e in L.search("  kolner   ha ")] == ["Kölner Haie"]


def test_validation():
    L = lib()
    for bad in ("red", "#12345", "#gggggg", "", None, "#1234567"):
        with pytest.raises(ValueError):
            L.remember("X", color=bad)
    with pytest.raises(ValueError):
        L.remember("   ", color="#1d5bd6")
    with pytest.raises(ValueError):
        L.remember("X", color="#1d5bd6", crest="../config")
    assert L.all() == []


def test_delete():
    L = lib()
    e = L.remember("A", color="#1d5bd6")
    assert L.delete(e["id"]) is True and L.delete(e["id"]) is False and L.all() == []


def test_cap_is_200_and_removes_least_recently_used_first():
    assert teams.MAX_TEAMS == 200
    L = lib()
    for i in range(teams.MAX_TEAMS + 5):
        L.remember(f"Team {i:03d}", color="#1d5bd6")
    names = {e["name"] for e in L.all()}
    assert len(names) == 200
    assert {f"Team {i:03d}" for i in range(5)}.isdisjoint(names) and "Team 204" in names


def test_cap_never_removes_a_team_in_use_and_use_refreshes_recency():
    keep = []
    L = lib(in_use=lambda: set(keep), max_entries=5)
    for i in range(5):
        e = L.remember(f"Team {i:03d}", color="#1d5bd6")
        if i == 0:
            keep.append(e["id"])
    L.remember("Team 099", color="#1d5bd6")
    names = [e["name"] for e in L.all()]
    assert len(names) == 5 and "Team 000" in names and "Team 001" not in names       # next oldest goes instead
    L.remember("Team 002", color="#1d5bd6")                                          # touched: now the youngest
    L.remember("Team 098", color="#1d5bd6")
    names = [e["name"] for e in L.all()]
    assert "Team 002" in names and "Team 003" not in names and "Team 000" in names


def test_persisted_atomically_and_reloaded_in_order(tmp_path):
    L = lib(tmp_path / "teams.json")
    L.remember("A", color="#1d5bd6")
    L.remember("B", color="#c8102e", crest=CREST)
    raw = json.loads((tmp_path / "teams.json").read_text(encoding="utf-8"))
    assert [t["name"] for t in raw["teams"]] == ["A", "B"] and raw["version"] == 1
    assert [p.name for p in tmp_path.iterdir()] == ["teams.json"]                       # no temp file left behind
    M = lib(tmp_path / "teams.json")
    assert [e["name"] for e in M.search("")] == ["B", "A"] and M.search("b")[0]["crest"] == CREST


def test_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    L = lib(tmp_path / "teams.json")
    L.remember("A", color="#1d5bd6")
    before = (tmp_path / "teams.json").read_bytes()

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        L.remember("B", color="#1d5bd6")
    assert (tmp_path / "teams.json").read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["teams.json"]


def test_corrupt_or_foreign_entries_are_ignored_on_load(tmp_path):
    p = tmp_path / "teams.json"
    p.write_text("{not json", encoding="utf-8")
    assert lib(p).all() == []
    p.write_text(json.dumps({"version": 1, "teams": [{"name": "Ok", "color": "#1d5bd6"}, {"name": "", "color": "#1d5bd6"},
                                                      {"name": "Bad", "color": "red"}, 5, {"color": "#1d5bd6"}]}), encoding="utf-8")
    assert [e["name"] for e in lib(p).all()] == ["Ok"]


# ---- colour field in the game state ----------------------------------------------------------------

def test_default_colors_per_side_and_snapshot():
    b = Scoreboard()
    s = b.snapshot()
    assert s["home"]["color"] == DEFAULT_TEAM_COLORS["home"] == "#1d5bd6"
    assert s["guest"]["color"] == DEFAULT_TEAM_COLORS["guest"] == "#eef4f9"


def test_set_team_color_validates_and_normalises():
    b = Scoreboard()
    b.set_team_color("home", "#C8102E")
    assert b.snapshot()["home"]["color"] == "#c8102e"
    for bad in ("red", "#fff", "#12345g", "", None, 5, "c8102e"):
        with pytest.raises(ValueError):
            b.set_team_color("guest", bad)
    assert b.snapshot()["guest"]["color"] == "#eef4f9"


def test_color_survives_export_import_and_reset():
    b = Scoreboard()
    b.set_team_color("guest", "#0a7d3e")
    d = b.export_state()
    assert d["guest"]["color"] == "#0a7d3e"
    c = Scoreboard()
    c.import_state(json.loads(json.dumps(d)))
    assert c.snapshot()["guest"]["color"] == "#0a7d3e" and c.snapshot()["home"]["color"] == "#1d5bd6"
    c.reset()
    assert c.snapshot()["guest"]["color"] == "#0a7d3e"           # like the team name: a new game keeps the teams


def test_import_of_an_older_save_or_a_bad_color_falls_back_to_the_side_default():
    b = Scoreboard()
    d = b.export_state()
    del d["home"]["color"]
    d["guest"]["color"] = "javascript:alert(1)"
    c = Scoreboard()
    c.import_state(d)
    s = c.snapshot()
    assert s["home"]["color"] == "#1d5bd6" and s["guest"]["color"] == "#eef4f9"


# ---- API -------------------------------------------------------------------------------------------

def make(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    return TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}))


def unlock(c):
    c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()


def test_team_color_endpoint_and_validation(tmp_path):
    with make(tmp_path) as c:
        s = c.post("/api/team/home", json={"color": "#C8102E"}).json()
        assert s["home"]["color"] == "#c8102e" and s["home"]["name"] is None
        for bad in ("red", "#fff", "#gggggg", "javascript:1", 5):
            assert c.post("/api/team/home", json={"color": bad}).status_code == 422
        assert c.post("/api/team/home", json={"color": "#c8102e", "evil": 1}).status_code == 422
        # a name-only request leaves the colour alone
        s = c.post("/api/team/home", json={"name": "Haie"}).json()
        assert s["home"]["color"] == "#c8102e" and s["home"]["name"] == "Haie"


def test_team_color_needs_operator(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts=set())) as c:
        assert c.post("/api/team/home", json={"color": "#c8102e"}).status_code == 401
        assert c.get("/api/teams").status_code == 401


def test_every_named_team_is_saved_and_listed_most_recent_first(tmp_path):
    with make(tmp_path) as c:
        assert c.get("/api/teams").json() == []
        c.post("/api/team/home", json={"name": "Kölner Haie", "short": "KEC", "color": "#c8102e"})
        c.post("/api/team/guest", json={"name": "Adler Mannheim", "color": "#0b2a5b"})
        lst = c.get("/api/teams").json()
        assert [t["name"] for t in lst] == ["Adler Mannheim", "Kölner Haie"]
        assert lst[1]["short"] == "KEC" and lst[1]["color"] == "#c8102e" and lst[1]["crest"] is None and lst[1]["crest_url"] is None
        assert [t["name"] for t in c.get("/api/teams", params={"q": "koln"}).json()] == ["Kölner Haie"]
    assert (tmp_path / "teams.json").exists()
    with make(tmp_path) as c:                                  # survives a restart
        assert len(c.get("/api/teams").json()) == 2


def test_crest_edits_update_the_library_entry_and_colours_only_by_an_explicit_save(tmp_path):
    """Changed: a colour edit on the board is a one-game colour; PATCH /api/teams/{id} saves it."""
    with make(tmp_path) as c:
        c.post("/api/team/home", json={"name": "Haie", "color": "#c8102e"})
        c.post("/api/team/home/logo", files={"file": ("a.png", PNG, "image/png")})
        c.post("/api/team/home", json={"color": "#0a7d3e"})
        lst = c.get("/api/teams").json()
        assert len(lst) == 1 and lst[0]["color"] == "#c8102e" and lst[0]["crest"] and lst[0]["crest_url"]
        c.patch(f"/api/teams/{lst[0]['id']}", json={"color_home": "#0a7d3e"}).raise_for_status()
        assert c.get("/api/teams").json()[0]["color"] == "#0a7d3e"
        c.delete("/api/team/home/logo")
        assert c.get("/api/teams").json()[0]["crest"] is None


def test_unnamed_team_is_not_saved(tmp_path):
    with make(tmp_path) as c:
        c.post("/api/team/home", json={"color": "#c8102e"})
        assert c.get("/api/teams").json() == []


def test_apply_sets_name_short_color_and_crest_in_one_call(tmp_path):
    with make(tmp_path) as c:
        c.post("/api/team/home", json={"name": "Haie", "short": "KEC", "color": "#c8102e"})
        c.post("/api/team/home/logo", files={"file": ("a.png", PNG, "image/png")})
        tid = c.get("/api/teams").json()[0]["id"]
        s = c.post("/api/team/guest/library", json={"id": tid}).json()
        g = s["guest"]
        assert g["name"] == "Haie" and g["short"] == "KEC" and g["color"] == "#c8102e" and g["logo_url"]
        assert c.post("/api/team/guest/library", json={"id": "nope"}).status_code == 404
        assert c.post("/api/team/side/library", json={"id": tid}).status_code == 404


def test_apply_with_a_pruned_crest_still_works_and_clears_the_logo(tmp_path):
    with make(tmp_path) as c:
        c.post("/api/team/home", json={"name": "Haie", "color": "#c8102e"})
        c.post("/api/team/home/logo", files={"file": ("a.png", PNG, "image/png")})
        cid = c.get("/api/crests").json()[0]["id"]
        tid = c.get("/api/teams").json()[0]["id"]
        unlock(c)
        assert c.delete(f"/api/crests/{cid}").status_code == 200       # the crest is gone from the crest library
        assert c.get("/api/teams").json()[0]["crest_url"] is None      # listing: no broken image
        s = c.post("/api/team/guest/library", json={"id": tid}).json()
        assert s["guest"]["name"] == "Haie" and s["guest"]["color"] == "#c8102e" and s["guest"]["logo_url"] is None


def test_apply_while_a_crest_exists_for_home_does_not_leak_it_to_a_crestless_team(tmp_path):
    with make(tmp_path) as c:
        c.post("/api/team/home", json={"name": "Haie"})
        c.post("/api/team/guest", json={"name": "Adler"})
        c.post("/api/team/guest/logo", files={"file": ("a.png", PNG, "image/png")})
        tid = c.get("/api/teams", params={"q": "haie"}).json()[0]["id"]
        s = c.post("/api/team/guest/library", json={"id": tid}).json()
        assert s["guest"]["name"] == "Haie" and s["guest"]["logo_url"] is None


def test_delete_needs_admin_and_does_not_touch_the_running_game(tmp_path):
    with make(tmp_path) as c:
        c.post("/api/team/home", json={"name": "Haie"})
        tid = c.get("/api/teams").json()[0]["id"]
        assert c.delete(f"/api/teams/{tid}").status_code == 401
        unlock(c)
        assert c.delete(f"/api/teams/{tid}").status_code == 200
        assert c.get("/api/teams").json() == [] and c.delete(f"/api/teams/{tid}").status_code == 404
        assert c.get("/api/state").json()["home"]["name"] == "Haie"
        c.post("/api/team/home", json={"color": "#c8102e"})        # a board edit does not bring it back ...
        assert c.get("/api/teams").json() == []
        assert c.patch(f"/api/teams/{tid}", json={"short": "KEC"}).status_code == 404     # ... nor a library edit
        assert c.get("/api/teams").json() == [] and c.get("/api/state").json()["home"]["club_id"] is None
        c.post("/api/team/home", json={"name": ""})                 # named again on the board: a new entry
        c.post("/api/team/home", json={"name": "Haie"})
        assert [t["name"] for t in c.get("/api/teams").json()] == ["Haie"]


def test_crest_in_use_counts_both_game_teams_and_library_teams(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})
    with TestClient(app) as c:
        c.post("/api/team/home", json={"name": "Haie"})
        c.post("/api/team/home/logo", files={"file": ("a.png", PNG, "image/png")})
        cid = c.get("/api/crests").json()[0]["id"]
        assert app.state.crest_in_use() == {cid}
        c.post("/api/team/home", json={"name": "Adler"})                 # Haie leaves the game, stays in the library
        c.delete("/api/team/home/logo")
        assert app.state.crest_in_use() == {cid}                         # ...and so does its crest
        unlock(c)
        tid = next(t["id"] for t in c.get("/api/teams").json() if t["name"] == "Haie")
        c.delete(f"/api/teams/{tid}")
        assert app.state.crest_in_use() == set()


def test_ho_team_id_is_accepted_and_kept(tmp_path):
    with make(tmp_path) as c:
        c.post("/api/team/home", json={"name": "Kölner Haie", "short": "KEC", "ho_team_id": "ho-1"})
        c.post("/api/team/home", json={"name": "Kölner Haie", "short": "KEC", "ho_team_id": "ho-2"})
        lst = c.get("/api/teams").json()
        assert len(lst) == 1 and lst[0]["name"] == "Kölner Haie" and lst[0]["ho_team_id"] == "ho-2"
        c.post("/api/team/home", json={"name": "Haie", "short": "KEC"})        # another full name: another club
        assert [t["name"] for t in c.get("/api/teams").json()] == ["Haie", "Kölner Haie"]
        assert next(t for t in c.get("/api/teams").json() if t["name"] == "Kölner Haie")["ho_team_id"] == "ho-2"


# ---- review fixes: merge, never wipe --------------------------------------------------------------------------

def test_remember_without_crest_ho_id_or_colour_keeps_them_and_a_sent_colour_is_custom():
    L = lib()
    L.remember("EHC Klostersee Grafing Wölfe", short="EHK", color="#c8102e", crest=CREST, ho_team_id="11")
    e = L.remember("EHC Klostersee Grafing Wölfe", short="EHK")
    assert e["crest"] == CREST and e["ho_team_id"] == "11" and e["color"] == "#c8102e"
    e = L.remember("EHC Klostersee Grafing Wölfe", short="EHK", color="#123456", color_custom=True)
    assert e["crest"] == CREST and e["ho_team_id"] == "11" and e["color"] == "#123456" and e["color_custom"] is True
    e = L.remember("EHC Klostersee Grafing Wölfe", short="EHK", crest=None)        # an explicit None removes it
    assert e["crest"] is None and e["color"] == "#123456"


# ---- final round: the short name is the club identifier, ids are stable random ids ---------------------------------

import re


def test_a_new_long_name_with_the_same_short_name_is_a_new_club_and_never_renames_the_entry():
    """Changed: the short name is no identity key."""
    L = lib()
    a = L.remember("Haie", short="KEC", color="#c8102e", crest=CREST, ho_team_id="ho-5", color_custom=True)
    b = L.remember("Kölner Haie", short="kec")
    assert b["id"] != a["id"] and len(L.all()) == 2
    e = L.get(a["id"])
    assert e["name"] == "Haie" and e["crest"] == CREST and e["color"] == "#c8102e"
    assert e["color_custom"] is True and e["ho_team_id"] == "ho-5"


def test_a_club_found_by_its_abbreviation_or_alias_keeps_its_name():
    L = lib()
    a = L.remember("ESV Kaufbeuren", short="ESVK", abbr="ESVK", aliases=["Kaufbeuren"], color="#0b2a5b")
    assert L.key_for("esvk") == a["id"] and L.key_for(" KAUFBEUREN ") == a["id"] and L.key_for("ESV") is None
    e = L.remember("ESVK", crest=CREST)
    assert e["id"] == a["id"] and e["name"] == "ESV Kaufbeuren" and e["crest"] == CREST and len(L.all()) == 1
    b = L.remember("Kaufbeuren 1b", short="ESVK")
    assert b["id"] != a["id"]


def test_update_changes_only_the_fields_passed_and_never_the_name(tmp_path):
    L = lib(tmp_path / "teams.json")
    a = L.remember("Haie", short="KEC", color="#c8102e", crest=CREST)
    e = L.update(a["id"], short="HAI", color_away="#ffffff", abbr="KEC", aliases=["Sharks"])
    assert (e["name"], e["short"], e["color"], e["color_away"], e["abbr"], e["aliases"], e["crest"]) == \
        ("Haie", "HAI", "#c8102e", "#ffffff", "KEC", ["Sharks"], CREST)
    assert lib(tmp_path / "teams.json").get(a["id"])["short"] == "HAI"
    with pytest.raises(ValueError):
        L.update(a["id"], color="red")
    with pytest.raises(ValueError):
        L.update(a["id"], crest="nope")
    assert L.get(a["id"])["color"] == "#c8102e" and L.update("nope", short="X") is None


def test_two_clubs_with_one_short_name_are_two_entries():
    """Changed: they never share an entry."""
    L = lib()
    a = L.remember("Eagles Alpha", short="EHC", color="#c8102e")
    b = L.remember("Bears Beta", short="EHC", color="#0b2a5b")
    assert a["id"] != b["id"] and len(L.all()) == 2 and L.get(a["id"])["name"] == "Eagles Alpha"
    c = L.remember("Eagles Alpha", short="EAG", color="#c8102e")
    assert c["id"] == a["id"] and L.get(a["id"])["short"] == "EAG" and len(L.all()) == 2


def test_ids_are_random_12_hex_and_not_derived_from_the_name():
    L = lib()
    a = L.remember("Haie", short="KEC")
    assert re.fullmatch(r"[0-9a-f]{12}", a["id"]) and a["id"] != lib().remember("Haie", short="KEC")["id"]


def test_old_file_gets_ids_once_keeps_every_entry_and_remember_picks_the_most_recent_of_one_short_name(tmp_path):
    rows = [{"id": "aaaaaaaaaaaaaaaa", "name": "Kölner Haie", "short": "KEC", "color": "#c8102e", "crest": CREST,
             "ho_team_id": "ho-1", "used_at": 1.0},
            {"id": "bbbbbbbbbbbbbbbb", "name": "Kölner Haie 1b", "short": "KEC", "color": "#0b2a5b", "crest": None,
             "ho_team_id": "ho-9", "used_at": 2.0},                 # short|long entry of an older version
            {"id": "dddddddddddddddd", "name": "Koelner Haie", "short": "kec", "color": "#00aa00", "crest": None,
             "ho_team_id": "ho-4", "used_at": 0.5, "color_custom": True},        # numbered duplicate
            {"id": "cccccccccccccccc", "name": "Eisbären", "short": "", "color": "#1d5bd6", "crest": None,
             "ho_team_id": "ho-3", "used_at": 3.0}]
    p = tmp_path / "teams.json"
    p.write_text(json.dumps({"version": 1, "teams": rows}), encoding="utf-8")
    L = lib(p)
    got = L.all()
    assert len(got) == 4 and [e["used_at"] for e in got] == [0.5, 1.0, 2.0, 3.0]
    assert all(re.fullmatch(r"[0-9a-f]{12}", e["id"]) for e in got) and len({e["id"] for e in got}) == 4
    assert [e["id"] for e in json.loads(p.read_text())["teams"]] == [e["id"] for e in got]      # saved once
    assert [e["id"] for e in lib(p).all()] == [e["id"] for e in got]                            # and stable
    by_ho = {e["ho_team_id"]: e for e in got}
    assert L.key_for("Kölner Haie") == by_ho["ho-1"]["id"]          # the most recent of the two with that full name
    assert L.key_for("Kölner Haie 1b") == by_ho["ho-9"]["id"]
    r = L.remember("Koelner Haie", short="KEC")
    assert r["id"] == by_ho["ho-1"]["id"] and len(L.all()) == 4
    assert all(L.get(e["id"]) for e in got)


def test_an_id_is_never_reused_after_a_delete_and_a_stale_delete_is_404(tmp_path):
    L = lib(tmp_path / "teams.json")
    a = L.remember("Haie", short="KEC")
    assert L.delete(a["id"])
    b = L.remember("Haie", short="KEC")
    assert b["id"] != a["id"] and not L.delete(a["id"]) and L.get(b["id"])
    with make(tmp_path / "srv") as c:
        unlock(c)
        tid = c.post("/api/teams", json={"name": "Haie", "short": "KEC"}).json()["id"]
        assert c.delete(f"/api/teams/{tid}").status_code == 200
        again = c.post("/api/teams", json={"name": "Haie", "short": "KEC"}).json()["id"]
        assert again != tid and c.delete(f"/api/teams/{tid}").status_code == 404
        assert [t["id"] for t in c.get("/api/teams").json()] == [again]


def test_applying_a_numbered_duplicate_touches_only_that_entry_and_keeps_its_ho_team_id(tmp_path):
    rows = [{"id": "aaaaaaaaaaaaaaaa", "name": "Haie", "short": "KEC", "color": "#c8102e", "crest": None,
             "ho_team_id": "ho-1", "used_at": 5.0},
            {"id": "bbbbbbbbbbbbbbbb", "name": "Haie alt", "short": "KEC", "color": "#0b2a5b", "crest": None,
             "ho_team_id": "ho-2", "used_at": 1.0}]
    (tmp_path / "teams.json").write_text(json.dumps({"version": 1, "teams": rows}), encoding="utf-8")
    with make(tmp_path) as c:
        before = {t["ho_team_id"]: t for t in c.get("/api/teams").json()}
        dup = before["ho-2"]
        g = c.post("/api/team/guest/library", json={"id": dup["id"]}).json()["guest"]
        assert g["name"] == "Haie alt" and g["color"] == "#0b2a5b"
        after = {t["ho_team_id"]: t for t in c.get("/api/teams").json()}
        assert set(after) == {"ho-1", "ho-2"} and after["ho-1"]["name"] == "Haie" and after["ho-1"]["color"] == "#c8102e"
        assert after["ho-2"]["id"] == dup["id"] and after["ho-2"]["name"] == "Haie alt"
        assert after["ho-2"]["used_at"] > after["ho-1"]["used_at"]               # touched: now the most recent


def test_an_absent_colour_keeps_an_existing_automatic_colour_and_its_flag():
    L = lib()
    L.remember("EV Neu", short="EVN", color="#123456", color_auto=True)
    e = L.remember("EV Neu", short="EVN")
    assert e["color"] == "#123456" and e["color_auto"] is True and e["color_custom"] is False
    e = L.remember("ev neu", short="EVN")                           # another spelling sends no colour either
    assert e["color"] == "#123456" and e["color_auto"] is True


def test_the_free_entry_endpoint_for_a_known_club_is_409_exists_and_changes_nothing(tmp_path):
    """Design E (was: merged into the entry): a name, abbreviation or alias that identifies a club is 409 ``exists``
    with that club's id; the library file stays byte for byte."""
    L = teams.TeamLibrary(tmp_path / "teams.json")
    known = L.remember("EV Neu", short="EVN", color="#123456", color_auto=True, abbr="EVN1", aliases=["Neue"])
    raw = (tmp_path / "teams.json").read_bytes()
    with make(tmp_path) as c:
        for name in ("EV Neu", "ev  NEU", "evn1", "NEUE"):
            for extra in ({}, {"color": "#ff0000"}, {"side": "guest"}):
                r = c.post("/api/teams", json={"name": name, "short": "XX", **extra})
                assert r.status_code == 409, r.text
                assert r.json()["detail"]["code"] == "exists" and r.json()["detail"]["id"] == known["id"]
        assert (tmp_path / "teams.json").read_bytes() == raw
        e = c.post("/api/teams", json={"name": "EV Neu 1b", "short": "EVN", "side": "guest"}).json()
        assert e["id"] != known["id"] and e["color"] == teams.DEFAULT_TEAM_COLORS["guest"]


# ---- confirm_alias: the call of a source after a confirmed match -----------
def test_confirm_alias_adds_the_spelling_and_skips_everything_that_is_not_a_clean_add(tmp_path, caplog):
    caplog.set_level("INFO")
    L = lib(tmp_path / "teams.json")
    a = L.create("ESV Türkheim", abbr="TUR", aliases=["Hand"])
    b = L.create("EV Buchloe", aliases=["Buch"])
    teams.confirm_alias(L, a["id"], "ESVT", "tur", "Türkheim", " hand ", "", "EV Buchloe", "Buch")
    # new spellings are appended after the manual ones; the abbreviation, an existing alias, the empty text and the
    # aliases of another club are skipped (the owned alias is never moved)
    assert L.get(a["id"])["aliases"] == ["Hand", "ESVT", "Türkheim"]
    assert L.get(b["id"])["aliases"] == ["Buch"]
    assert "Buch" in caplog.text
    assert lib(tmp_path / "teams.json").get(a["id"])["aliases"] == ["Hand", "ESVT", "Türkheim"]


def test_confirm_alias_keeps_the_order_of_use_and_respects_the_list_limit(tmp_path):
    L = lib(tmp_path / "teams.json")
    a = L.create("Alpha", aliases=[f"a{i}" for i in range(teams.ALIASES_MAX)])
    L.create("Beta")
    before = [e["id"] for e in L.all()]
    teams.confirm_alias(L, a["id"], "one more")
    assert len(L.get(a["id"])["aliases"]) == teams.ALIASES_MAX and [e["id"] for e in L.all()] == before


def test_confirm_alias_swallows_an_unwritable_library_and_an_unknown_club(tmp_path, monkeypatch, caplog):
    L = lib(tmp_path / "teams.json")
    a = L.create("Alpha")
    teams.confirm_alias(L, "nope", "X")                  # no club: nothing happens
    monkeypatch.setattr(L, "_save", lambda: (_ for _ in ()).throw(teams.LibraryUnavailable("disk")))
    teams.confirm_alias(L, a["id"], "Alp")
    assert L.get(a["id"])["aliases"] == [] and "Alp" in caplog.text


def test_a_spelling_longer_than_the_alias_limit_is_skipped_not_cut(tmp_path):
    L = lib(tmp_path / "teams.json")
    a = L.create("Alpha")
    teams.confirm_alias(L, a["id"], "x" * (teams.ALIAS_MAX + 1))
    assert L.get(a["id"])["aliases"] == []
    teams.confirm_alias(L, a["id"], "y" * teams.ALIAS_MAX)
    assert L.get(a["id"])["aliases"] == ["y" * teams.ALIAS_MAX]


def test_id_guessed_is_persisted_defaults_to_false_for_old_files_and_needs_an_id(tmp_path):
    path = tmp_path / "teams.json"
    L = lib(path)
    a = L.create("Alpha", ho_team_id="7")
    assert a["id_guessed"] is False
    L.update(a["id"], id_guessed=True)
    assert lib(path).get(a["id"])["id_guessed"] is True
    L.update(a["id"], ho_team_id=None, id_guessed=True)
    assert L.get(a["id"])["id_guessed"] is False                # no id, nothing guessed
    old = json.loads(path.read_text())
    for t in old["teams"]:
        t.pop("id_guessed", None)
    path.write_text(json.dumps(old))
    assert all(e["id_guessed"] is False for e in lib(path).all())
