"""#549 (owner 2026-12-26, for the Celtics Cup of 28 and 29 Dec): the scoresheet link is made by hand, the plan has end times and the
breaks, played games can be reset. The relay offer (AC1, AC2) at its lowest seam, CupOffers (stadionuhr/horelay/cup_offer.py) against
the in-process fake of tests/ho_cup_offer_fakes.py, then in the app; the plan (AC3, AC4) in stadionuhr/cup.py and GET /api/cup; the
resets (AC7) through their routes. No test reaches the network. The panel (AC2 to AC6) is tests/cup_ops_549_check.mjs."""
import copy
import json
import threading
import time as _time

import pytest
from fastapi.testclient import TestClient
from ho_cup_offer_fakes import FakeCupServer
from test_cup_394 import LOCAL, FakeCup, Site, public_doc
from test_cup_auto_link_394 import IDS, CupSite, Rig, fx, linked, wait
from test_cup_results_476 import G1, TEAMS, refused
from test_cup_results_476 import Rig as ResultsRig

from stadionuhr import cup
from stadionuhr.horelay.cup_offer import GRACE_S, POLL_S
from stadionuhr.horelay.cup_results import ResultProblem


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


@pytest.fixture
def app_site(tmp_path):
    s = CupSite(tmp_path)
    yield s
    s.stop()


@pytest.fixture
def site(tmp_path):
    s = Site(tmp_path)
    yield s
    s.stop()


def ok(s, path, body=None, client=None):
    r = (client or s.c).post(path, json=body if body is not None else {})
    assert r.status_code == 200, (path, r.text)
    return r.json()


def fresh(s):
    """"Neues Spiel", with every question of the guard answered."""
    said = []
    for _ in range(4):
        r = s.c.post("/api/reset", json={"confirm": ",".join(said)} if said else {})
        if r.status_code == 200:
            return r.json()
        said.append(r.json()["detail"]["confirm"])
    raise AssertionError(r.text)


# ---- AC1: no automatic scoresheet link -------------------------------------------------------------------------------------
def test_ac1_a_cup_game_on_the_board_is_not_offered(rig):
    rig.offers.load(fx("u15-g4"))
    rig.run(120)
    assert rig.server.requests == []
    st = rig.offers.status()
    assert (st["fixture"], st["phase"], st["wanted"]) == ("u15-g4", "idle", None)


def test_ac1_restart_with_the_game_on_the_board_offers_nothing(rig):
    rig.offers.load(fx("u13-g1"))
    rig.boot()
    rig.offers.load(fx("u13-g1"))                              # the game standing on the board again after a restart
    rig.offers.start(thread=False)
    rig.run(60)
    assert rig.server.requests == []


def test_ac1_in_the_app_loading_a_cup_game_offers_nothing(app_site):
    s = app_site
    slot = s.view("u13")["slots"][0]["id"]
    s.load(slot)
    _time.sleep(1.5)                                          # the worker steps every 0.05 s here
    assert s.posts() == [] and s.state()["cup"]["link"]["phase"] == "idle"
    s.load(s.view("u13")["slots"][1]["id"])                   # "Nächstes Spiel" too
    _time.sleep(1.5)
    assert s.posts() == []


# ---- AC2: "Mit Spielbericht verbinden" ------------------------------------------------------------------------------------
def test_ac2_connect_offers_the_game_on_the_board_by_the_existing_path(rig):
    rig.offers.load(fx("u15-g4"))
    rig.run(5)
    rig.offers.connect(fx("u15-g4"))
    assert rig.server.requests == []                          # the tap itself sends nothing: the clock never waits
    rig.run(1)
    (post,) = rig.reqs("POST")
    assert json.loads(post["body"]) == {"v": 1, "cup": {"club": "esvt", "slug": "celticscup2026", "fixtureId": "u15-g4"}}
    assert rig.offers.status()["wanted"] == "u15-g4" and rig.phase() == "offered"
    linked(rig, "u15-g4")
    rig.run(120)
    assert len(rig.reqs("POST")) == 1


def test_ac2_a_next_game_is_offered_once_it_is_on_the_board_never_before(rig):
    rig.offers.load(fx("u13-g3"))
    rig.offers.connect(fx("u13-g4"))                          # picked from the next ones while game 3 is on the board
    rig.run(60)
    assert rig.server.requests == [] and rig.offers.status()["wanted"] == "u13-g4" and rig.phase() == "idle"
    with rig.offers.loading():                                # "Nächstes Spiel": the reset, then game 4
        rig.offers.load(None)
        rig.offers.load(fx("u13-g4"))
    rig.run(1)
    assert [json.loads(r["body"])["cup"]["fixtureId"] for r in rig.reqs("POST")] == ["u13-g4"]
    linked(rig, "u13-g4")


def test_ac2_the_pick_stays_when_another_game_comes_to_the_board_and_waits_for_its_own(rig):
    """Verifier finding 5 (owner 2026-12-26: a pick waits until its game is on the board): only another pick or "Nicht verbinden"
    ends it, and it is offered only while its own game is on the board."""
    rig.offers.load(fx("u13-g3"))
    rig.offers.connect(fx("u13-g4"))
    rig.offers.load(fx("u13-g5"))                             # another game than the one picked
    rig.run(GRACE_S + 60)
    assert rig.offers.status()["wanted"] == "u13-g4" and rig.server.requests == [] and rig.phase() == "idle"
    rig.offers.load(fx("u13-g4"))                             # its game comes to the board later
    rig.run(1)
    assert [json.loads(r["body"])["cup"]["fixtureId"] for r in rig.reqs("POST")] == ["u13-g4"]


def test_ac2_a_pick_made_ahead_survives_neues_spiel_before_its_game_is_loaded(rig):
    """Verifier finding 5: "Neues Spiel" between the pick and the load of the picked game kept nothing before."""
    rig.offers.load(fx("u13-g3"))
    rig.offers.connect(fx("u13-g4"))
    rig.offers.load(None)                                     # "Neues Spiel": no cup game on the board
    rig.run(GRACE_S + 60)
    assert rig.offers.status()["wanted"] == "u13-g4" and rig.server.requests == []
    rig.boot()                                                # also across a restart
    rig.offers.load(None)
    rig.offers.start(thread=False)
    rig.run(GRACE_S + 2)
    assert rig.offers.status()["wanted"] == "u13-g4" and rig.server.requests == []
    rig.offers.load(fx("u13-g4"))
    rig.run(1)
    assert [json.loads(r["body"])["cup"]["fixtureId"] for r in rig.reqs("POST")] == ["u13-g4"]
    linked(rig, "u13-g4")


def test_ac2_a_pick_is_replaced_by_another_pick_and_cleared_by_nicht_verbinden(rig):
    rig.offers.load(None)
    rig.offers.connect(fx("u13-g4"))
    rig.offers.connect(fx("u13-g5"))                          # another pick replaces it
    rig.offers.load(fx("u13-g4"))
    rig.run(GRACE_S + 30)
    assert rig.offers.status()["wanted"] == "u13-g5" and rig.server.requests == []
    rig.offers.connect(None)                                  # "Nicht verbinden" clears it
    rig.offers.load(fx("u13-g5"))
    rig.run(GRACE_S + 30)
    assert rig.offers.status()["wanted"] is None and rig.server.requests == []


def test_ac2_in_the_app_a_pick_made_ahead_survives_neues_spiel(app_site):
    s = app_site
    u13 = s.view("u13")["slots"]
    s.load(u13[0]["id"])
    ok(s, "/api/cup/connect", {"slot": u13[1]["id"]})         # picked ahead while game 1 is on the board
    fresh(s)                                                  # "Neues Spiel" before game 2 is loaded
    _time.sleep(GRACE_S + 1.5)
    assert s.app.state.cup_offers.status()["wanted"] == u13[1]["id"] and s.posts() == []
    s.load(u13[1]["id"])
    wait(lambda: s.posts() == [u13[1]["id"]])
    assert s.state()["cup"]["link"]["wanted"] == u13[1]["id"]


def test_ac2_the_link_of_a_connected_game_ends_with_its_game_and_the_next_is_not_offered(rig):
    rig.offers.load(fx("u13-g1"))
    rig.offers.connect(fx("u13-g1"))
    rig.run(1)
    old = linked(rig, "u13-g1")
    rig.offers.load(fx("u13-g2"))
    rig.run(GRACE_S + 2)
    assert rig.relay.link() is None and rig.relay.adopted == [old]
    rig.run(60)
    assert len(rig.reqs("POST")) == 1 and rig.phase() == "idle"


def test_ac2_a_reload_of_the_connected_game_keeps_its_link(rig):
    rig.offers.load(fx("u15-g1"))
    rig.offers.connect(fx("u15-g1"))
    rig.run(1)
    lid = linked(rig, "u15-g1")
    with rig.offers.loading():
        rig.offers.load(None)
        rig.run(3)
        rig.offers.load(fx("u15-g1"))
    rig.run(30)
    assert rig.relay.link()["link_id"] == lid and not rig.relay.link().get("ending") and len(rig.reqs("POST")) == 1


def test_ac2_disconnect_stays_and_a_new_choice_connects_again(rig):
    rig.offers.load(fx("u20-g2"))
    rig.offers.connect(fx("u20-g2"))
    rig.run(1)
    linked(rig, "u20-g2")
    rig.relay.unpair()                                        # "Trennen" as today
    rig.run(60)
    assert len(rig.reqs("POST")) == 1 and rig.offers.status()["note"] == "stopped"
    rig.offers.connect(fx("u20-g2"))                          # "Mit Spielbericht verbinden" again
    rig.run(1)
    assert len(rig.reqs("POST")) == 2 and rig.phase() == "offered"


def test_ac2_cancel_withdraws_the_open_offer(rig):
    rig.offers.load(fx("u13-g2"))
    rig.offers.connect(fx("u13-g2"))
    rig.run(1)
    oid = next(iter(rig.server.offers))
    rig.offers.connect(None)
    rig.run(GRACE_S + 2)
    assert rig.server.offers[oid]["state"] == "withdrawn" and rig.phase() == "idle"


def test_ac2_the_choice_survives_a_restart_with_its_game_on_the_board(rig):
    rig.offers.load(fx("u13-g1"))
    rig.offers.connect(fx("u13-g1"))
    rig.run(1)
    (post,) = rig.reqs("POST")
    oid = next(iter(rig.server.offers))
    rig.boot()
    rig.offers.load(fx("u13-g1"))
    rig.offers.start(thread=False)
    rig.run(1)
    after = rig.server.requests[rig.server.requests.index(post) + 1:]
    assert [(r["method"], r["path"]) for r in after] == [("GET", f"/api/tk/v1/offers/{oid}")]
    linked(rig, "u13-g1")


def test_ac2_u11_and_unknown_games_cannot_be_chosen(app_site):
    s = app_site
    s.load(s.view("u11")["slots"][0]["id"])
    r = s.c.post("/api/cup/connect", json={"slot": s.view("u11")["slots"][0]["id"]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "time_only"
    r = s.c.post("/api/cup/connect", json={"slot": "u13-g99"})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "unknown_slot"
    _time.sleep(1)
    assert s.posts() == []


def test_ac2_in_the_app_the_picked_game_is_offered_and_links(app_site):
    s = app_site
    u13 = s.view("u13")["slots"]
    s.load(u13[0]["id"])
    st = ok(s, "/api/cup/connect", {"slot": u13[0]["id"]})
    assert st["cup"]["link"]["wanted"] == u13[0]["id"]
    wait(lambda: s.posts() == [u13[0]["id"]])
    wait(lambda: s.state()["cup"]["link"]["phase"] == "offered")
    assert s.server.ask(u13[0]["id"])["state"] == "linked"
    wait(lambda: s.state()["cup"]["link"]["phase"] == "connected", timeout=POLL_S + 5)
    ok(s, "/api/cup/connect", {"slot": u13[1]["id"]})         # the next one, picked ahead
    assert s.state()["cup"]["link"]["wanted"] == u13[1]["id"]
    s.load(u13[1]["id"])
    wait(lambda: s.posts() == [u13[0]["id"], u13[1]["id"]])
    st = ok(s, "/api/cup/connect", {"slot": None})            # "Nicht verbinden"
    assert st["cup"]["link"]["wanted"] is None


def test_ac2_connect_is_for_the_operator_on_this_site(app_site):
    s = app_site
    slot = s.view("u13")["slots"][0]["id"]
    s.load(slot)
    r = s.c.post("/api/cup/connect", json={"slot": slot}, headers={"Origin": "https://example.org"})
    assert r.status_code == 403
    viewer = TestClient(s.app, client=("192.168.9.9", 5000))
    assert viewer.post("/api/cup/connect", json={"slot": slot}).status_code in (401, 403)
    _time.sleep(1)
    assert s.posts() == []


# ---- AC3: end times and the breaks ------------------------------------------------------------------------------------------
BREAK_IDS = {"u13-ice1", "u13-ice5", "u13-awards", "cabins-day1", "u20-skills", "u20-awards", "u11-ice1", "u11-awards", "cabins-day2",
             "u15-ice5", "u15-awards"}


def test_ac3_the_bundled_plan_has_the_breaks_of_the_live_feed():
    b = cup.bundled()["breaks"]
    assert len(b) == 24 and BREAK_IDS <= {x["id"] for x in b}
    one = next(x for x in b if x["id"] == "u11-ice1")
    assert one == {"id": "u11-ice1", "division": "u11", "date": "2026-12-29", "start": "08:50", "end": "09:08",
                   "label": {"de": "Eisbereitung", "en": "Ice resurfacing"}}
    cabins = next(x for x in b if x["id"] == "cabins-day1")
    assert "division" not in cabins and cabins["label"]["de"] == "Kabinenwechsel"
    assert all(len(x["label"]["de"]) <= cup.BREAK_LABEL_MAX for x in b)
    assert "kind" not in str(cup.bundled()["schedule"]) or all(g["kind"] == "game" for g in cup.bundled()["schedule"])


def test_ac3_breaks_of_the_document_are_read_and_a_bad_one_is_left_out():
    raw = copy.deepcopy(public_doc())
    raw.pop("breaks")
    raw["schedule"] += [
        {"kind": "break", "id": "x-ice", "division": "u13", "date": "2026-12-28", "start": "08:20", "end": "08:27",
         "label": {"de": "Eisbereitung", "en": "Ice resurfacing"}},
        {"kind": "break", "id": "x-bad", "date": "2026-12-28", "start": "25:00", "end": "08:27", "label": {"de": "x", "en": "x"}},
        {"kind": "break", "id": "x-long", "date": "2026-12-28", "start": "08:00", "end": "08:10", "label": {"de": "y" * 500, "en": "y"}},
    ]
    doc = cup.parse_doc(raw)
    assert [x["id"] for x in doc["breaks"]] == ["x-ice"]               # the games are all there: a bad break never refuses the plan
    assert len(doc["schedule"]) == len(cup.bundled()["schedule"])
    assert cup.parse_doc(doc) == doc                                  # the stored form reads back the same


def test_ac3_a_copy_stored_before_the_breaks_keeps_the_bundled_ones(tmp_path):
    old = {k: v for k, v in cup.bundled().items() if k != "breaks"}
    (tmp_path / "f.json").write_text(json.dumps({"rev": 3, "doc": old, "live": {"rev": 0, "fixtures": []}}))
    feed = cup.CupFeed(tmp_path / "f.json", http=FakeCup())
    assert feed.rev == 3 and feed.doc["breaks"] == cup.bundled()["breaks"]


def test_ac3_the_view_has_start_end_and_the_breaks_of_each_day(site):
    v = site.view()
    u11 = next(d for d in v["divisions"] if d["id"] == "u11")
    assert (u11["slots"][0]["start"], u11["slots"][0]["end"]) == ("07:50", "08:06")
    days = {d["date"]: d for d in v["days"]}
    assert list(days) == ["2026-12-28", "2026-12-29"] and days["2026-12-28"]["divisions"] == ["u13", "u20"]
    assert days["2026-12-29"]["divisions"] == ["u11", "u15"]
    b = {x["id"]: x for x in days["2026-12-28"]["breaks"]}
    assert set(b) >= {"u13-ice1", "cabins-day1", "u20-skills"} and all(x["date"] == "2026-12-28" for x in b.values())
    assert b["u13-ice1"]["start"] == "08:47" and b["u13-ice1"]["end"] == "09:09"


# ---- AC4: a page per day, today first ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("now,today", [("2026-12-28T07:55", "2026-12-28"), ("2026-12-29T13:00", "2026-12-29"),
                                       ("2026-12-26T10:00", None)])
def test_ac4_the_days_say_which_is_today(site, now, today):
    site.at(now)
    days = site.view()["days"]
    assert [d["date"] for d in days if d["today"]] == ([today] if today else [])


# ---- AC7: reset played games -------------------------------------------------------------------------------------------------
def played(s, slot):
    s.load(slot)
    s.play()
    ok(s, "/api/period/end")
    s.app.state.cup.archive.tick()
    return [g["key"] for g in s.c.get("/api/cup/archive").json()["games"] if g["slot"] == slot]


def test_ac7_a_played_game_is_reset_and_is_the_next_again(site):
    keys = played(site, "u13-g1")
    assert keys and site.view("u13")["next"] == "u13-g2"
    assert site.c.post("/api/cup/reset", json={"slot": "u13-g1"}).json()["detail"]["code"] == "on_board"   # its game is on the board
    fresh(site)                                    # "Neues Spiel"
    v = ok(site, "/api/cup/reset", {"slot": "u13-g1"})
    assert not [g for g in v["archive"] if g["slot"] == "u13-g1"]
    assert site.view("u13")["next"] == "u13-g1"
    site.app.state.cup.archive.tick()
    assert not [g for g in site.c.get("/api/cup/archive").json()["games"] if g["slot"] == "u13-g1"]
    site.restart()                                            # it stays reset, and is not put on the board again
    assert site.view("u13")["next"] == "u13-g1" and "cup" not in site.state()
    assert not [g for g in site.c.get("/api/cup/archive").json()["games"] if g["slot"] == "u13-g1"]


def test_ac7_reset_refuses_an_unknown_game_and_other_sites(site):
    assert site.c.post("/api/cup/reset", json={"slot": "u13-g99"}).status_code == 404
    assert site.c.post("/api/cup/reset", json={"slot": "u13-g1"}, headers={"Origin": "https://example.org"}).status_code == 403


def test_ac7_reset_of_a_u11_slot_forgets_its_counted_scores(app_site):
    s = app_site
    slot = s.view("u11")["slots"][0]["id"]
    games = [g["id"] for g in s.view("u11")["slots"][0]["games"]]
    s.load(slot)
    res = s.app.state.cup_results
    res.change(games[0], "home", 1)
    fresh(s)
    assert res.get(games[0])["score"]["home"] == 1
    ok(s, "/api/cup/reset", {"slot": slot})
    assert res.get(games[0])["score"] == {"home": 0, "away": 0} and games[0] not in res.all()


def test_ac7_reset_lets_a_signed_scoresheet_be_connected_again(app_site):
    s = app_site
    slot = s.view("u15")["slots"][0]["id"]
    s.load(slot)
    ok(s, "/api/cup/connect", {"slot": slot})
    wait(lambda: s.posts() == [slot])
    offers = s.app.state.cup_offers
    with offers._mu:                                          # the scoresheet was signed on this clock (its link ended final)
        offers._final[fx(slot).key] = 1.0
        offers._offer = None
    fresh(s)
    ok(s, "/api/cup/reset", {"slot": slot})
    s.load(slot)
    ok(s, "/api/cup/connect", {"slot": slot})
    wait(lambda: s.posts() == [slot, slot], timeout=20)       # (at most one post of a game every 10 s)


def test_ac7_testlauf_zuruecksetzen_needs_the_pin_and_clears_every_result(app_site):
    s = app_site
    played(s, "u13-g1")
    u11 = s.view("u11")["slots"][0]
    s.load(u11["id"])
    s.app.state.cup_results.change(u11["games"][0]["id"], "away", 2)
    fresh(s)
    assert s.c.get("/api/cup/archive").json()["games"]
    assert s.c.post("/api/cup/reset-all", json={"pin": "1234"}).status_code == 403
    assert s.c.post("/api/cup/reset-all", json={}).status_code == 422
    assert s.c.get("/api/cup/archive").json()["games"]
    v = ok(s, "/api/cup/reset-all", {"pin": "0000"})
    assert v["archive"] == [] and s.app.state.cup_results.all() == {}
    s.app.state.cup.archive.tick()
    assert s.c.get("/api/cup/archive").json()["games"] == []
    assert s.view("u13")["next"] == "u13-g1"


def test_ac7_testlauf_zuruecksetzen_waits_for_the_cup_game_on_the_board(site):
    played(site, "u13-g1")
    r = site.c.post("/api/cup/reset-all", json={"pin": "0000"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "on_board"
    assert site.c.get("/api/cup/archive").json()["games"]


def saved(s):
    r = s.c.get("/api/game/saved")
    assert r.status_code == 200, r.text
    return r.json()


def test_ac7_a_reset_drops_its_game_from_spiel_fortsetzen(site):
    """Verifier finding 1: the "Spiel fortsetzen" card of the reset game stayed, and its restore put the game back on the board with
    its score and archived it again."""
    played(site, "u13-g1")
    fresh(site)
    card = saved(site)
    assert card and card["home"] == 1                         # the card offers the game played in the test run
    ok(site, "/api/cup/reset", {"slot": "u13-g1"})
    assert saved(site) is None                                # no card for it any more
    assert site.c.post("/api/game/restore", json={}).status_code == 404
    site.app.state.cup.archive.tick()
    assert not [g for g in site.c.get("/api/cup/archive").json()["games"] if g["slot"] == "u13-g1"]
    assert site.board.home.score == 0 and site.view("u13")["next"] == "u13-g1"
    site.restart()
    assert saved(site) is None


def test_ac7_a_reset_drops_only_the_stored_game_of_the_reset_game(site):
    """Both files of "Spiel fortsetzen": the stored game and the one it replaced. Each goes only with its own game. Only the game loaded
    last becomes "Als Nächstes" by a reset (the PR's claim corrected): a reset of an earlier one leaves the next one as it was."""
    played(site, "u13-g1")
    fresh(site)
    played(site, "u13-g2")
    fresh(site)
    second = saved(site)
    assert second and not second.get("replaced")              # game 2's, the game 1 it replaced waits behind it
    assert site.view("u13")["next"] == "u13-g3"
    ok(site, "/api/cup/reset", {"slot": "u13-g1"})            # an earlier game: game 2 and the next one stay
    assert saved(site)["id"] == second["id"] and site.view("u13")["next"] == "u13-g3"
    ok(site, "/api/cup/reset", {"slot": "u13-g2"})            # the game loaded last
    assert saved(site) is None and site.view("u13")["next"] == "u13-g1"


def test_ac7_a_reset_never_drops_the_stored_game_of_a_game_that_is_not_the_cups(site):
    site.c.post("/api/preset", json={"key": "HOBBY_2X30"})
    site.play()
    fresh(site)
    card = saved(site)
    assert card and card["home"] == 1
    played(site, "u13-g1")
    fresh(site)
    ok(site, "/api/cup/reset-all", {"pin": "0000"})           # "Testlauf zurücksetzen"
    assert saved(site)["id"] == card["id"]                    # the hobby game is still offered, the cup game is gone


def test_ac7_testlauf_zuruecksetzen_drops_the_stored_cup_games(site):
    played(site, "u13-g1")
    fresh(site)
    played(site, "u20-g1")
    fresh(site)
    assert saved(site)
    ok(site, "/api/cup/reset-all", {"pin": "0000"})
    assert saved(site) is None and site.c.post("/api/game/restore", json={}).status_code == 404


def test_ac7_a_reset_clears_the_pick_of_a_reset_game_and_only_that(rig):
    """Verifier round 2, finding 1: a reset is "as never played", and nothing is offered that was not chosen."""
    rig.offers.load(fx("u13-g1"))
    rig.offers.connect(fx("u13-g2"))                          # picked ahead
    rig.offers.forget([fx("u13-g5")])                         # another game reset: the pick stays
    assert rig.offers.status()["wanted"] == "u13-g2"
    rig.offers.forget([fx("u13-g2")])                         # its own game reset: the pick goes
    assert rig.offers.status()["wanted"] is None
    rig.boot()
    rig.offers.load(fx("u13-g2"))
    rig.offers.start(thread=False)
    rig.run(60)
    assert rig.server.requests == [] and rig.offers.status()["wanted"] is None


def test_ac7_testlauf_zuruecksetzen_clears_every_pick(app_site):
    """Verifier round 2, the scenario: pick u13-g2 ahead, "Neues Spiel", "Testlauf zurücksetzen", restart, load u13-g2: no offer."""
    s = app_site
    s.load("u13-g1")
    ok(s, "/api/cup/connect", {"slot": "u13-g2"})
    fresh(s)
    ok(s, "/api/cup/reset-all", {"pin": "0000"})
    assert s.app.state.cup_offers.status()["wanted"] is None
    s.restart()
    s.load("u13-g2")
    _time.sleep(GRACE_S + 1.5)
    assert s.posts() == [] and s.state()["cup"]["link"]["phase"] == "idle"


def test_ac7_a_spiel_fortsetzen_during_a_reset_comes_before_it_or_after_it(site, monkeypatch):
    """Verifier round 2, finding 2: "Spiel fortsetzen" between the reset's check of the board and its work put the game back on the
    board and the reset went on over it. Now the reset holds the board's removal lock from its check on: the restore waits for it
    and finds nothing to resume."""
    played(site, "u13-g1")
    fresh(site)
    assert saved(site)
    res, inner, answers = site.app.state.cup_results, site.app.state.cup_results.forget, []

    def forget(games):                                        # the reset has checked the board: a restore comes now
        t = threading.Thread(target=lambda: answers.append(site.c.post("/api/game/restore", json={}).status_code))
        t.start()
        t.join(1.0)                                           # done at once when nothing holds it
        inner(games)
    monkeypatch.setattr(res, "forget", forget)
    r = site.c.post("/api/cup/reset", json={"slot": "u13-g1"})
    wait(lambda: answers)
    assert (r.status_code, answers) == (200, [404])           # the reset first, then nothing is left to resume
    assert "cup" not in site.state() and saved(site) is None


def test_ac7_a_reset_never_drops_the_save_of_the_game_on_the_board(site):
    """Verifier round 2, finding 3 (``keep``): the game on the board whose save still names the reset slot (its mode changed mid-game,
    so it is no cup game on the board any more) keeps its save."""
    site.load("u13-g1")
    site.play()
    site.engine.autosave(True)
    path = site.engine.autosave_path
    before = json.loads(path.read_text())
    assert before["cup_slot"] == "u13-g1" and before["home"]["score"] == 1
    site.engine.autosave = lambda force=False: False         # no save after this one: it still names the slot
    ok(site, "/api/clock/stop")
    ok(site, "/api/preset", {"key": "HOBBY_2X30", "midgame": True})
    assert site.app.state.cup.on_board() is None
    ok(site, "/api/cup/reset", {"slot": "u13-g1"})
    after = json.loads(path.read_text())
    assert (after["game_no"], after["cup_slot"]) == (before["game_no"], "u13-g1")


def test_ac7_a_reset_ends_the_anchor_hold_when_nothing_is_offered_any_more(site):
    """Verifier round 2, finding 4: as "Verwerfen" does (``recheck_anchor_hold``)."""
    played(site, "u13-g1")
    fresh(site)
    site.restart()                                            # the played game waits for "Spiel fortsetzen": no clock anchor
    site.load("u13-g2")                                       # (its slot came back to the board with the restart)
    held = site.app.state.ho_relay._anchor_hold
    assert held() and saved(site)
    ok(site, "/api/cup/reset", {"slot": "u13-g1"})
    assert not held()


def test_ac7_forget_refuses_while_a_result_is_on_its_way_and_forgets_nothing(tmp_path):
    """Verifier finding 3: the ``busy`` guard of CupResults.forget, both halves: a result confirmed and waiting to go, and one in the
    air whose answer has come but is not written yet."""
    rig = ResultsRig(tmp_path)
    rig.score("u11-g2", 1, 0)                                 # counted only
    rig.score(G1, 3, 2)
    rig.send()                                                # confirmed, not gone yet
    refused("busy", rig.r.forget, ["u11-g2", G1])
    assert rig.r.get("u11-g2")["score"] == {"home": 1, "away": 0} and rig.r.get(G1)["pending"] is not None
    seen, inner = [], rig.r._save

    def save():                                               # in the air: the answer is read, the game is still flying
        if rig.r._games.get(G1, {}).get("pending") is None and G1 in rig.r._flying:
            with pytest.raises(ResultProblem) as e:
                rig.r.forget(["u11-g2", G1])
            seen.append(e.value.code)
        inner()
    rig.r._save = save
    rig.run()
    assert seen == ["busy"] and rig.r.get(G1)["sent"]["rev"] == 1 and rig.r.get("u11-g2")["score"]["home"] == 1
    rig.r.forget(["u11-g2", G1])                              # settled: now both go
    assert rig.r.all() == {}


def test_ac7_a_game_reset_during_a_pass_is_skipped_and_the_other_results_go(tmp_path):
    """Verifier finding 4: a reset between a cancel and the next send raised KeyError in ``_attempt`` and skipped the rest of the pass."""
    rig = ResultsRig(tmp_path)
    for gid, teams in ((G1, TEAMS), ("u11-g2", {"home": "u11-t3", "away": "u11-t7"}), ("u11-g3", {"home": "u11-t4", "away": "u11-t8"})):
        rig.score(gid, 1, 0)
        rig.send(gid, teams=teams)
    inner = rig.device.send

    def send(*a, **k):                                        # while game 1 goes out: game 2 is taken back and reset
        if (rig.r.all().get("u11-g2") or {}).get("pending") is not None:
            rig.r.cancel("u11-g2")
            rig.r.forget(["u11-g2"])
        return inner(*a, **k)
    rig.device.send = send
    rig.r.step()                                              # one pass
    assert [b["cup"]["fixtureId"] for b in rig.posts()] == [G1, "u11-g3"]
    assert "u11-g2" not in rig.r.all() and rig.r.phase("u11-g3") == "sent"
    assert "u11-g2" not in rig.r._due and len(rig.r._hits) == 2   # the guard on top: no retry slot, no rate slot for it
    rig.run(30)
    assert "u11-g2" not in rig.r.all() and len(rig.posts()) == 2


def test_ac7_every_cup_fixture_of_the_fakes_is_known():
    assert set(IDS) == {g["id"] for g in cup.bundled()["schedule"]} and FakeCupServer


def test_ac7_a_game_reset_while_its_try_waits_leaves_no_wait_behind(tmp_path):
    """Verifier round 2, finding 5 (the guard of ``_hold``): the game is reset while its try is held back (it plays): no "playing"
    wait and no retry stays for a game that is gone."""
    rig = ResultsRig(tmp_path)
    rig.score(G1, 1, 0)
    rig.send()

    def blocked(gid):                                         # asked in the try: the game is taken back and reset just now
        rig.r.cancel(gid)
        rig.r.forget([gid])
        return True
    rig.r._blocked = blocked
    rig.r.step()
    assert rig.r.wait(G1) is None and G1 not in rig.r._due and G1 not in rig.r.all() and rig.posts() == []


# ---- addition from the #550 lane: the U11 plan rows show the counted field scores ---------------------------------------------
def test_ac3_u11_plan_rows_carry_the_counted_scores_of_the_u11_store(app_site):
    """The U11 store (cup-results.json, #476, #550) holds the scores counted per field; the plan (GET /api/cup) carries them as
    ``counted`` on the U11 games that have one, with ``source`` when the store says who counted (``panel`` or ``ho``, #550).
    Full-ice games and U11 games nobody counted have none."""
    s = app_site
    u11 = s.view("u11")["slots"][0]
    games = [g["id"] for g in u11["games"]]
    assert all("counted" not in g for g in u11["games"])
    s.load(u11["id"])
    res = s.app.state.cup_results
    res.change(games[0], "home", 1)
    res.change(games[0], "home", 1)
    res.change(games[0], "away", 1)
    got = {g["id"]: g.get("counted") for g in s.view("u11")["slots"][0]["games"]}
    assert got[games[0]]["home"] == 2 and got[games[0]]["away"] == 1
    assert got[games[0]].get("source") in (None, "panel")       # "panel" once #550's store says who counted
    assert all(got[g] is None for g in games[1:])
    assert all("counted" not in g for sl in s.view("u13")["slots"] for g in sl["games"])
