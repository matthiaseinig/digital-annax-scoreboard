"""#607 (owner 2026-12-27, for the Celtics Cup of 28 and 29 Dec): one "verbinden" per tournament. With the switch on, every U13, U15 and
U20 game put on the board is offered by itself, as if "Mit Spielbericht verbinden" had been tapped for it; every rule of the offers stays
(U11 never, a signed scoresheet not again, the game before ends first, a restart polls the stored offer first, a 409 is not repeated).
The worker at its lowest seam, CupOffers (stadionuhr/horelay/cup_offer.py) against the in-process fake of tests/ho_cup_offer_fakes.py,
then the switch in the app (POST /api/cup/connect-all, cup.json). No test reaches the network. The panel (AC6) is
tests/cup_all_607_check.mjs."""
import json
import time as _time

import pytest
from test_cup_auto_link_394 import CupSite, Rig, fx, linked, wait

from stadionuhr.horelay.cup_offer import GRACE_S, POLL_S


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    r.offers.connect_all(True)
    return r


@pytest.fixture
def app_site(tmp_path):
    s = CupSite(tmp_path)
    yield s
    s.stop()


def posted(rig):
    return [json.loads(r["body"])["cup"]["fixtureId"] for r in rig.reqs("POST")]


def ok(s, path, body=None):
    r = s.c.post(path, json=body if body is not None else {})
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


# ---- AC1: every U13, U15, U20 game put on the board is offered by itself ------------------------------------------------------
def test_ac1_with_the_switch_on_a_loaded_game_is_offered_without_connect(rig):
    rig.offers.load(fx("u13-g1"))
    assert rig.server.requests == []                          # the load itself sends nothing: the clock never waits
    rig.run(1)
    assert posted(rig) == ["u13-g1"] and rig.phase() == "offered"
    assert rig.offers.status()["wanted"] is None              # no per-game pick was made
    linked(rig, "u13-g1")
    rig.run(120)
    assert posted(rig) == ["u13-g1"]                          # linked: never offered again while it holds the link


def test_ac1_naechstes_spiel_ends_the_link_of_the_game_before_first_then_offers_the_next(rig):
    rig.offers.load(fx("u13-g1"))
    rig.run(1)
    old = linked(rig, "u13-g1")
    with rig.offers.loading():                                # "Nächstes Spiel": the reset, then game 2
        rig.offers.load(None)
        rig.offers.load(fx("u13-g2"))
    rig.run(GRACE_S + 3)
    assert rig.relay.adopted == [old] and (rig.relay.link() or {}).get("link_id") != old
    assert posted(rig) == ["u13-g1", "u13-g2"] and rig.phase() == "offered"
    assert not rig.server.links[old]["open"]                  # the link of game 1 ended (the worker posts only once it is gone)
    linked(rig, "u13-g2")


def test_ac1_the_open_offer_of_the_game_before_is_withdrawn_first(rig):
    rig.offers.load(fx("u15-g1"))
    rig.run(1)
    oid = next(iter(rig.server.offers))
    rig.offers.load(fx("u15-g2"))
    rig.run(GRACE_S + 2)
    assert rig.server.offers[oid]["state"] == "withdrawn" and posted(rig) == ["u15-g1", "u15-g2"]
    kinds = [r["method"] for r in rig.reqs() if r["method"] in ("POST", "DELETE")]
    assert kinds == ["POST", "DELETE", "POST"]


def test_ac1_a_repeated_load_of_the_same_game_posts_nothing_more(rig):
    """Server fact (hockey-online, 2026-12-27): a new offer ends the link of the same fixture, so one post per load, never one per
    reload of the same game."""
    rig.offers.load(fx("u20-g1"))
    rig.run(1)
    lid = linked(rig, "u20-g1")
    for _ in range(3):
        with rig.offers.loading():
            rig.offers.load(None)
            rig.offers.load(fx("u20-g1"))
        rig.offers.load(fx("u20-g1"))                         # also told again without a reset
        rig.run(5)
    rig.offers.connect_all(True)                              # the switch sent again (a reload of the page)
    rig.run(60)
    assert posted(rig) == ["u20-g1"] and rig.relay.link()["link_id"] == lid and not rig.relay.link().get("ending")


def test_ac1_restart_restore_polls_the_stored_offer_first_and_posts_nothing(rig):
    rig.offers.load(fx("u13-g3"))
    rig.run(1)
    (post,) = rig.reqs("POST")
    oid = next(iter(rig.server.offers))
    rig.boot()
    rig.offers.connect_all(True)                              # as the app tells it at its start (cup.json)
    rig.offers.load(fx("u13-g3"))                             # the game standing on the board again ("Spiel fortsetzen", the restore)
    rig.offers.start(thread=False)
    rig.run(1)
    after = rig.server.requests[rig.server.requests.index(post) + 1:]
    assert [(r["method"], r["path"]) for r in after] == [("GET", f"/api/tk/v1/offers/{oid}")]
    linked(rig, "u13-g3")
    assert posted(rig) == ["u13-g3"]


def test_ac1_restart_restore_keeps_the_link_of_the_game_on_the_board(rig):
    rig.offers.load(fx("u15-g2"))
    rig.run(1)
    lid = linked(rig, "u15-g2")
    rig.boot()
    rig.offers.connect_all(True)
    rig.offers.load(fx("u15-g2"))
    rig.offers.start(thread=False)
    rig.run(60)
    assert posted(rig) == ["u15-g2"] and rig.relay.link()["link_id"] == lid and rig.phase() == "connected"


def test_ac1_in_the_app_plan_tap_and_naechstes_spiel_offer_each_game(app_site):
    s = app_site
    v = ok(s, "/api/cup/connect-all", {"on": True})
    assert v["connect_all"] is True
    u13 = s.view("u13")["slots"]
    s.load(u13[0]["id"])                                      # a tap on the plan (the console's "Laden" is the same load)
    wait(lambda: s.posts() == [u13[0]["id"]])
    wait(lambda: s.state()["cup"]["link"]["phase"] == "offered")
    first = next(iter(s.server.offers))
    s.load(u13[1]["id"])                                      # "Nächstes Spiel"
    wait(lambda: s.posts() == [u13[0]["id"], u13[1]["id"]])
    assert s.server.offers[first]["state"] == "withdrawn"
    _time.sleep(1.5)
    assert s.posts() == [u13[0]["id"], u13[1]["id"]]


def test_ac1_in_the_app_spiel_fortsetzen_offers_the_resumed_game_once(app_site):
    s = app_site
    ok(s, "/api/cup/connect-all", {"on": True})
    s.load("u13-g1")
    wait(lambda: s.posts() == ["u13-g1"])
    s.play()
    fresh(s)                                                  # "Neues Spiel": the cup game leaves the board, its offer goes
    oid = next(iter(s.server.offers))
    wait(lambda: s.server.offers[oid]["state"] == "withdrawn")
    assert s.c.post("/api/game/restore", json={}).status_code == 200      # "Spiel fortsetzen"
    wait(lambda: s.posts() == ["u13-g1", "u13-g1"], timeout=15)     # (at most one post of a fixture every 10 s)
    _time.sleep(1.5)
    assert s.posts() == ["u13-g1", "u13-g1"] and s.state()["cup"]["link"]["phase"] == "offered"


# ---- AC2: stored, off by default, off while the cup tile is off ----------------------------------------------------------------
def test_ac2_the_switch_is_off_by_default_and_a_load_then_offers_nothing(app_site):
    s = app_site
    assert s.view()["connect_all"] is False
    s.load("u13-g1")
    _time.sleep(GRACE_S + 0.5)
    assert s.posts() == [] and s.state()["cup"]["link"]["phase"] == "idle"


def test_ac2_the_switch_survives_a_restart_and_the_restored_game_polls_its_offer(app_site):
    s = app_site
    ok(s, "/api/cup/connect-all", {"on": True})
    s.load("u15-g1")
    wait(lambda: s.posts() == ["u15-g1"])
    oid = next(iter(s.server.offers))
    s.restart()
    assert s.view()["connect_all"] is True
    assert json.loads((s.tmp / "data" / "cup.json").read_text())["connect_all"] is True
    wait(lambda: any(r["method"] == "GET" and r["path"] == f"/api/tk/v1/offers/{oid}" for r in s.server.requests), timeout=POLL_S + 5)
    assert s.posts() == ["u15-g1"] and s.state()["cup"]["link"]["phase"] == "offered"


def test_ac2_a_hidden_cup_tile_turns_it_off_and_withdraws(app_site):
    s = app_site
    ok(s, "/api/cup/connect-all", {"on": True})
    s.load("u20-g1")
    wait(lambda: s.posts() == ["u20-g1"])
    oid = next(iter(s.server.offers))
    ok(s, "/api/admin/unlock", {"pin": "0000"})              # the tile's switch is in the admin area
    assert ok(s, "/api/cup/settings", {"hidden": True})["connect_all"] is False
    wait(lambda: s.server.offers[oid]["state"] == "withdrawn")
    s.restart()                                               # still off after a restart while the tile is off
    s.load("u20-g2")
    _time.sleep(GRACE_S + 0.5)
    assert s.posts() == ["u20-g1"] and s.view()["connect_all"] is False


def test_ac2_the_switch_is_for_the_operator_on_this_site(app_site):
    from fastapi.testclient import TestClient
    s = app_site
    r = s.c.post("/api/cup/connect-all", json={"on": True}, headers={"Origin": "https://example.org"})
    assert r.status_code == 403
    viewer = TestClient(s.app, client=("192.168.9.9", 5000))
    assert viewer.post("/api/cup/connect-all", json={"on": True}).status_code in (401, 403)
    assert s.c.post("/api/cup/connect-all", json={"on": "yes"}).status_code == 422
    assert s.view()["connect_all"] is False


# ---- AC3: U11 never, a signed scoresheet not again, a refused fixture not again ---------------------------------------------
def test_ac3_u11_is_never_offered(rig):
    for fid in ("u11-g1", "u11-g17"):
        rig.offers.load(fx(fid))
        rig.run(60)
    assert rig.server.requests == [] and rig.phase() == "none"


def test_ac3_in_the_app_a_u11_slot_posts_nothing(app_site):
    s = app_site
    ok(s, "/api/cup/connect-all", {"on": True})
    s.load(s.view("u11")["slots"][0]["id"])
    _time.sleep(GRACE_S + 0.5)
    assert s.posts() == []


def test_ac3_a_signed_scoresheet_is_not_offered_again(rig):
    rig.offers.load(fx("u15-g3"))
    rig.run(1)
    linked(rig, "u15-g3")
    rig.server.final("u15-g3")
    rig.run(1)
    rig.server.end_link(rig.server.link_of("u15-g3"), "host")   # the auto end after the final
    rig.run(60)
    rig.offers.load(None)
    rig.run(GRACE_S + 1)
    rig.offers.load(fx("u15-g3"))                             # loaded again
    rig.run(60)
    rig.boot()
    rig.offers.connect_all(True)
    rig.offers.load(fx("u15-g3"))                             # and after a restart
    rig.offers.start(thread=False)
    rig.run(60)
    assert posted(rig) == ["u15-g3"] and rig.offers.status()["note"] == "final"


def test_ac3_a_refused_fixture_is_not_posted_again(rig):
    rig.offers.load(fx("u13-x9"))                             # not in the tournament: 409 unknown-fixture
    rig.run(30)
    for _ in range(3):
        rig.offers.load(fx("u13-g1"))
        rig.run(GRACE_S + 1)
        rig.offers.load(fx("u13-x9"))
        rig.run(30)
    assert posted(rig).count("u13-x9") == 1 and rig.offers.status()["note"] == "refused"


def test_ac3_a_game_unpaired_on_the_clock_waits_for_its_connect(rig):
    rig.offers.load(fx("u20-g2"))
    rig.run(1)
    linked(rig, "u20-g2")
    rig.relay.unpair()                                        # "Trennen" as today
    rig.run(60)
    assert posted(rig) == ["u20-g2"] and rig.offers.status()["note"] == "stopped"
    rig.offers.connect(fx("u20-g2"))                          # "Mit Spielbericht verbinden" offers it again
    rig.run(1)
    assert posted(rig) == ["u20-g2", "u20-g2"] and rig.phase() == "offered"


# ---- AC4: off withdraws and returns to per-game connect ------------------------------------------------------------------
def test_ac4_switching_off_withdraws_the_open_offer(rig):
    rig.offers.load(fx("u13-g2"))
    rig.run(1)
    oid = next(iter(rig.server.offers))
    rig.offers.connect_all(False)
    rig.run(GRACE_S + 2)
    assert rig.server.offers[oid]["state"] == "withdrawn" and rig.phase() == "idle"
    rig.offers.load(fx("u13-g3"))
    rig.run(60)
    assert posted(rig) == ["u13-g2"]                          # per-game connect again: a load offers nothing


def test_ac4_after_off_a_game_chosen_by_hand_is_offered_as_today(rig):
    rig.offers.connect_all(False)
    rig.offers.load(fx("u13-g4"))
    rig.run(30)
    assert rig.server.requests == []
    rig.offers.connect(fx("u13-g4"))
    rig.run(1)
    assert posted(rig) == ["u13-g4"] and rig.phase() == "offered"


def test_ac4_in_the_app_off_withdraws(app_site):
    s = app_site
    ok(s, "/api/cup/connect-all", {"on": True})
    s.load("u13-g1")
    wait(lambda: s.posts() == ["u13-g1"])
    oid = next(iter(s.server.offers))
    assert ok(s, "/api/cup/connect-all", {"on": False})["connect_all"] is False
    wait(lambda: s.server.offers[oid]["state"] == "withdrawn")
    assert s.state()["cup"]["link"]["phase"] == "idle"


# ---- AC5: the panel's per-game status, as today ---------------------------------------------------------------------------
def test_ac5_the_status_says_offered_connected_and_off_per_game(rig):
    rig.offers.load(fx("u20-g3"))
    rig.run(1)
    assert rig.offers.status() == {"fixture": "u20-g3", "phase": "offered", "note": None, "wanted": None}
    linked(rig, "u20-g3")
    assert rig.offers.status()["phase"] == "connected"
    rig.offers.connect_all(False)
    rig.run(GRACE_S + 3)
    assert rig.offers.status() == {"fixture": "u20-g3", "phase": "idle", "note": None, "wanted": None}


def test_ac5_in_the_app_the_cup_state_carries_the_link_status(app_site):
    s = app_site
    ok(s, "/api/cup/connect-all", {"on": True})
    s.load("u15-g2")
    wait(lambda: s.state()["cup"]["link"]["phase"] == "offered")
    assert s.server.ask("u15-g2")["state"] == "linked"
    wait(lambda: s.state()["cup"]["link"]["phase"] == "connected", timeout=POLL_S + 5)
