"""#322: "Spiel auf Hockey Online gefunden im <Stadion>, Stadionuhr verbinden / Abbrechen" on the StadionUhr, pregame and live,
the Modus entry "Mit Hockey Online verbinden", offers per field with more fields (hockey-online D156, protocol 9.11,
#1939), discovery every 10 s. hockey-online is the strict local fake of tests/ho_offer_fakes.py (``fields`` off is
today's host, on is the D156 host), the relay the fake of tests/ho_relay_fakes.py. One test per acceptance criterion
(IDs in the names); the rendered dialog is tests/ho_connect_322_check.mjs."""
import json
import shutil
import subprocess
import time

import pytest
from ho_relay_fakes import wait_for
from test_ho_offer import MIN, U1, U2, U3, Rig, now_ms, row

from stadionuhr.ho import venue as hovenue
from stadionuhr.ho.match import fold_venue
from stadionuhr.horelay import offer as offer_mod
from stadionuhr.horelay import offer_fields
from tests.ho_fakes import report, schedule_rows


class Rig322(Rig):
    """The rig of test_ho_offer with the discovery tick under the test's hand (``discover``), or running (``tick_s``)."""

    def __init__(self, tmp_path, tick_s=0.0):
        self.tick_s = tick_s
        super().__init__(tmp_path)

    def _start(self):
        from stadionuhr.engine import Engine
        from stadionuhr.server import create_app
        from stadionuhr.state import Scoreboard
        from stadionuhr.transport import MockTransport
        from stadionuhr.wallclock import WallClock
        self.engine = engine = Engine(MockTransport(), Scoreboard(), auto_send=False,
                                      wallclock=WallClock(synced=lambda: self.sync["ok"], ttl=0.0))
        self.app = create_app(
            engine, "captures", data_dir=self.tmp_path, trusted_hosts={"testclient"}, ho_http=self.ho,
            ho_device_kw={"base": self.offers.base},
            ho_relay_kw={"base": self.offers.base, "ws_base": self.relay.ws_base, "sample_s": 0.02,
                         "ping_first_s": 0.05, "backoff": (0.05, 0.1)},
            ho_offer_kw={"poll_s": 0.03, "tick_s": self.tick_s})
        self.c = self.client()
        self.config = self.app.state.config

    @property
    def ho_offers(self):
        return self.app.state.ho_offers

    def discover(self):
        self.ho_offers.discover()
        return self.status()

    def post(self, path, body=None):
        r = self.c.post(path, json=body or {})
        assert r.status_code == 200, (path, r.text)
        return r.json()

    def fields(self, n):
        self.post("/api/ho/fields/count", {"count": n})

    def live(self):
        """The game began and its clock runs."""
        self.post("/api/pregame/begin", {"override": True})             # the read side's game is not live yet
        self.post("/api/clock/start")
        assert self.c.get("/api/state").json()["clock"]["running"] is True

    def bodies(self):
        return [json.loads(q["body"]) for q in self.offers.posts()]


@pytest.fixture
def rig(tmp_path):
    r = Rig322(tmp_path)
    yield r
    r.close()


def two_games(rig, minutes=(10, 20)):
    """U1 (EV Nordstadt - EC Südhafen) and U2 (EV Andere - EC Dritte) today at the venue: no clear match."""
    rig.ho.games[U2] = report(date=hovenue.today_berlin())
    rows = [row(U1, minutes=minutes[0]), row(U2, minutes=minutes[1], home=("EV Andere", 21), away=("EC Dritte", 22))]
    rig.ho.schedules[5] = schedule_rows(*rows)
    for r in rows:
        rig.offers.add_game(r["id"], start_ms=r["startUtc"], state=r["state"])
    rig.teams("EV Andere", "21", "EC Südhafen", "12")                  # one weak side each: choose, never auto


def board(rig, when):
    if when == "live":
        rig.live()


# ---- AC1: the dialog's game is found without a trigger, pregame and live; "Abbrechen" closes it for that game ----------
@pytest.mark.parametrize("when", ["pregame", "live"])
def test_ac1_322_the_tick_finds_the_venues_games_and_the_dialog_offers_one(rig, when):
    two_games(rig)
    board(rig, when)
    st = rig.discover()                                                # no trigger at all: the 10 s tick
    assert st["phase"] == "choose" and {c["uuid"] for c in st["candidates"]} == {U1, U2}
    assert st["venue"] == "Eisstadion Türkheim" and rig.offers.posts() == []
    st = rig.post("/api/ho/offer/pick", {"uuid": U2})                  # "Stadionuhr verbinden"
    assert st["phase"] == "offered" and rig.bodies() == [{"v": 1, "gameUuid": U2}]


def test_ac1_322_abbrechen_closes_the_dialog_for_that_game(rig):
    two_games(rig)
    assert rig.discover()["phase"] == "choose"
    st = rig.post("/api/ho/offer/dismiss")                             # "Abbrechen": local, nothing is sent
    assert st["phase"] == "idle" and rig.offers.requests == []
    assert rig.discover()["phase"] == "idle" and rig.check("mode")["phase"] == "idle"
    assert rig.offers.requests == []
    st = rig.check("search")                                           # the way back lists them again
    assert {c["uuid"]: c["closed"] for c in st["candidates"]} == {U1: True, U2: True}


# ---- AC2: a clear match offers itself; the dialog waits for the scorekeeper ----------------------------------------------
def test_ac2_322_a_clear_match_offers_itself_on_the_tick_and_waits(rig):
    st = rig.discover()
    assert st["phase"] == "offered" and st["offer"]["via"] == "auto" and st["venue"] == "Eisstadion Türkheim"
    assert rig.discover()["phase"] == "offered" and len(rig.offers.posts()) == 1      # asks once, then waits


def test_ac2_322_the_venues_one_game_offers_itself_without_a_team_match(rig):
    """Owner input 2026-12-12: at the device's venue the clock offers itself for the venue's game (pregame: the next one)."""
    rig.teams("Heim", "", "Gast", "")
    st = rig.discover()
    assert st["phase"] == "offered" and st["offer"]["via"] == "venue" and rig.bodies() == [{"v": 1, "gameUuid": U1}]


def test_ac2_322_in_a_running_game_only_the_live_game_the_board_matches_offers_itself(rig):
    """Main loop decision 1 (verifier of PR #346): once a period was played the venue's live game offers itself only when
    the board's teams match it; with the default names the operator taps the HO mark instead."""
    rig.game(U1, minutes=-40, state="live")
    rig.teams("Heim", "", "Gast", "")
    rig.live()
    assert rig.discover()["phase"] == "propose" and rig.offers.posts() == []
    rig.teams("EV Nordstadt", "", "Gast", "")                          # one side named as on the schedule (a weak match)
    st = rig.discover()
    assert st["phase"] == "offered" and st["offer"]["via"] == "venue" and rig.bodies() == [{"v": 1, "gameUuid": U1}]


def test_ac2_322_a_declined_game_waits_for_erneut_anbieten(rig):
    rig.discover()
    rig.offers.decline()
    rig.wait_phase("refused")
    assert rig.status()["refused"]["code"] == "declined" and rig.status()["refused"]["uuid"] == U1
    for _ in range(3):
        rig.discover()
    assert len(rig.offers.posts()) == 1                                # never by itself again
    st = rig.post("/api/ho/offer/again")                               # "Erneut anbieten"
    assert st["phase"] == "offered" and st["offer"]["via"] == "pick" and len(rig.offers.posts()) == 2


def test_ac2_322_an_offer_that_ran_out_is_posted_again_while_the_field_is_free(rig):
    two_games(rig)                                                     # a picked game: the tick would only list it
    rig.discover()
    rig.post("/api/ho/offer/pick", {"uuid": U2})
    rig.offers.expire()
    wait_for(lambda: rig.status()["offer"] is None, what="the expired offer to end")
    st = rig.discover()
    assert st["phase"] == "offered" and st["offer"]["via"] == "pick" and [b["gameUuid"] for b in rig.bodies()] == [U2, U2]


# ---- AC3: "Mit Hockey Online verbinden" in the Modus menu, while the game runs -------------------------------------------
def test_ac3_322_connect_offers_again_while_the_clock_runs(rig):
    rig.ho.schedules[5] = schedule_rows()                              # the game is not on the schedule yet
    rig.live()
    assert rig.discover()["phase"] == "idle"                           # read once, cached for 15 minutes
    rig.game(U1)                                                       # now it is (the cache does not know it)
    assert rig.discover()["phase"] == "idle" and rig.offers.posts() == []
    before = rig.c.get("/api/state").json()
    reads = rig.ho.count("/schedule")
    st = rig.post("/api/ho/offer/connect")
    assert st["phase"] == "offered" and st["offer"]["via"] == "pick" and len(rig.offers.posts()) == 1
    assert rig.ho.count("/schedule") == reads + 1                      # the schedule is read again (conditional)
    after = rig.c.get("/api/state").json()
    assert after["clock"]["running"] is True and after["period"] == before["period"]
    assert after["home"] == before["home"] and after["guest"] == before["guest"] and after["phase"] == before["phase"]


def test_ac3_322_connect_never_offers_a_closed_game_but_lists_it(rig):
    """Main loop decision 1: "Mit Hockey Online verbinden" does not offer a dismissed or declined game again by itself;
    the list shows it for a tap."""
    rig.discover()
    rig.post("/api/ho/offer/dismiss")                                  # U1 withdrawn and closed
    st = rig.post("/api/ho/offer/connect")
    assert st["phase"] == "propose" and st["candidates"][0]["uuid"] == U1 and st["candidates"][0]["closed"] is True
    assert len(rig.offers.posts()) == 1
    assert rig.post("/api/ho/offer/pick", {"uuid": U1})["phase"] == "offered"     # the tap decides


def test_ac3_322_connect_lists_the_games_when_none_is_clear(rig):
    two_games(rig)
    rig.discover()
    rig.post("/api/ho/offer/dismiss")
    st = rig.post("/api/ho/offer/connect")
    assert st["phase"] == "choose" and {c["uuid"] for c in st["candidates"]} == {U1, U2}
    assert rig.offers.posts() == []


# ---- AC4: offers per field (hockey-online D156) --------------------------------------------------------------------------
def test_ac4_322_offers_per_field_name_their_field_and_links_land_on_their_field(rig):
    rig.offers.fields = True
    two_games(rig)
    rig.fields(2)
    st = rig.discover()
    assert st["multi"] is True and st["free"] == ["A", "B"] and st["offer"] is None
    assert {c["uuid"] for c in st["candidates"]} == {U1, U2} and rig.offers.posts() == []     # never by itself
    st = rig.post("/api/ho/offer/pick", {"uuid": U1, "field": "B"})
    st = rig.post("/api/ho/offer/pick", {"uuid": U2, "field": "A"})
    assert rig.bodies() == [{"v": 1, "gameUuid": U1, "field": "B"}, {"v": 1, "gameUuid": U2, "field": "A"}]
    by = {f["field"]: f for f in st["fields"]}
    assert by["B"]["phase"] == "offered" and by["B"]["offer"]["uuid"] == U1 and by["A"]["offer"]["uuid"] == U2
    assert st["free"] == [] and st["candidates"] == []
    b_offer = next(o for o in rig.offers.offers.values() if o["field"] == "B")
    link_id = rig.offers.accept(b_offer["id"])
    fields = rig.app.state.ho_fields
    wait_for(lambda: (fields.relay("B").link() or {}).get("link_id") == link_id, what="B's link on field B")
    assert fields.relay("A").link() is None and fields.relay("C").link() is None
    a_offer = next(o for o in rig.offers.offers.values() if o["field"] == "A")
    assert a_offer["state"] == "open" and rig.status()["fields"][0]["phase"] == "offered"


def test_ac4_322_one_fields_new_game_and_end_never_touch_another_field(rig):
    rig.offers.fields = True
    two_games(rig)
    rig.fields(2)
    rig.discover()
    rig.post("/api/ho/offer/pick", {"uuid": U1, "field": "B"})
    b_offer = rig.offers.last()
    link_id = rig.offers.accept(b_offer["id"])
    fields = rig.app.state.ho_fields
    wait_for(lambda: (fields.relay("B").link() or {}).get("link_id") == link_id, what="B linked")
    rig.post("/api/ho/offer/pick", {"uuid": U2, "field": "A"})
    a_offer = rig.offers.last()
    assert rig.c.post("/api/reset").status_code == 200                # "Neues Spiel" with two fields
    wait_for(lambda: rig.offers.offers[a_offer["id"]]["state"] == "withdrawn", what="A's open offer withdrawn")
    time.sleep(0.2)
    rec = fields.relay("B").link()
    assert rec is not None and rec["link_id"] == link_id and not rec.get("ending")   # B's link stays
    rig.post("/api/ho/offer/dismiss", {"field": "A"})                  # A's "Abbrechen" touches only A
    assert fields.relay("B").link()["link_id"] == link_id


def test_ac4_322_the_field_count_changes_with_offers_and_a_field_that_goes_withdraws_its_offer(rig):
    rig.offers.fields = True
    assert rig.discover()["phase"] == "offered"                        # one field: no field in the offer
    rig.fields(3)                                                      # the one-field rule is gone (no 409 offer_link)
    a_offer = rig.offers.last()
    assert a_offer["state"] == "open" and a_offer["field"] is None     # it stays, it is field A's
    rig.ho.games[U2] = report(date=hovenue.today_berlin())
    rig.ho.schedules[5] = schedule_rows(row(U1), row(U2, home=("EV Andere", 21), away=("EC Dritte", 22)))
    rig.offers.add_game(U2, start_ms=now_ms() + 10 * MIN)
    rig.post("/api/ho/offer/connect")
    rig.post("/api/ho/offer/pick", {"uuid": U2, "field": "C"})
    c_offer = rig.offers.last()
    assert c_offer["field"] == "C" and c_offer["state"] == "open"
    rig.fields(2)                                                      # C goes: its offer is withdrawn, A's stays
    wait_for(lambda: rig.offers.offers[c_offer["id"]]["state"] == "withdrawn", what="C's offer withdrawn")
    assert rig.offers.offers[a_offer["id"]]["state"] == "open"


def test_ac4_322_a_game_offered_on_one_field_is_no_candidate_for_another(rig):
    rig.offers.fields = True
    two_games(rig)
    rig.fields(3)
    rig.discover()
    st = rig.post("/api/ho/offer/pick", {"uuid": U1, "field": "A"})
    assert st["free"] == ["B", "C"] and [c["uuid"] for c in st["candidates"]] == [U2]
    st = rig.post("/api/ho/offer/pick", {"uuid": U1, "field": "C"})    # the operator moves the game to C
    by = {f["field"]: f for f in st["fields"]}
    assert by["A"]["offer"] is None and by["C"]["offer"]["uuid"] == U1
    assert [o["state"] for o in rig.offers.offers.values()] == ["withdrawn", "open"]


def test_ac4_322_todays_host_refuses_the_field_and_the_code_path_stays(rig):
    assert rig.offers.fields is False                                  # hockey-online before D156: 400 schema
    two_games(rig)
    rig.fields(2)
    rig.discover()
    st = rig.post("/api/ho/offer/pick", {"uuid": U1, "field": "B"})
    assert all(f["offer"] is None for f in st["fields"]) and rig.offers.open_offers() == []
    assert rig.bodies() == [{"v": 1, "gameUuid": U1, "field": "B"}]
    assert rig.c.post("/api/ho/offer/pick", json={"uuid": U2, "field": "A"}).status_code == 409   # no field offers now
    rig.discover()
    assert len(rig.offers.posts()) == 1                                # 10 minutes without field offers
    rig.fields(1)                                                      # one field: no field, today's host takes it
    rig.teams("EV Nordstadt", "11", "EC Südhafen", "12")
    assert rig.discover()["phase"] == "offered" and rig.bodies()[-1] == {"v": 1, "gameUuid": U1}


# ---- AC6: discovery every 10 s, the schedule faster only while a game is expected ----------------------------------------
def test_ac6_322_discovery_runs_every_ten_seconds_without_a_trigger(tmp_path):
    assert offer_fields.DISCOVER_S == 10.0
    r = Rig322(tmp_path)
    try:
        r.ho_offers.tick_s = 0.05                                      # the lifespan's thread, faster
        r.ho_offers.start()
        wait_for(lambda: r.offers.posts(), what="an offer without any trigger")
        assert r.status()["phase"] == "offered"
    finally:
        r.close()


def test_ac6_322_the_schedule_is_read_every_minute_only_while_a_game_is_expected():
    now = 1_800_000_000_000
    soon = {"state": "scheduled", "start_utc": now + 60 * MIN, "uuid": U1}
    later = {"state": "scheduled", "start_utc": now + 200 * MIN, "uuid": U2}
    live = {"state": "live", "start_utc": now - 100 * MIN, "uuid": U3}
    done = {"state": "final", "start_utc": now - 10 * MIN, "uuid": U3}
    assert offer_fields.schedule_age([soon], now, free=True) == 60.0
    assert offer_fields.schedule_age([live], now, free=True) == 60.0
    assert offer_fields.schedule_age([later, done], now, free=True) == hovenue.CACHE_S
    assert offer_fields.schedule_age([soon], now, free=False) == hovenue.CACHE_S     # linked or offered: nothing to find
    clock = {"t": 0.0}
    from stadionuhr.ho.client import HoClient
    from tests.ho_fakes import BASE, FakeHo
    fake = FakeHo()
    fake.schedules[5] = schedule_rows(row(U1))
    todays = hovenue.TodayGames(HoClient(BASE, http=fake, clock=lambda: clock["t"]), clock=lambda: clock["t"])
    todays.games(["turkheim"], [5])
    clock["t"] = 61.0
    todays.games(["turkheim"], [5])                                   # the 15 minute cache holds
    assert fake.count("/schedule") == 1
    todays.games(["turkheim"], [5], max_age=60.0)
    assert fake.count("/schedule") == 2                                # a conditional read after a minute


def test_ac6_322_a_refused_offer_is_not_posted_on_every_tick(rig):
    rig.offers.fail_next = (409, b'{"error":"not-in-window"}', {"Content-Type": "application/json"})
    assert rig.discover()["phase"] == "refused"
    for _ in range(5):
        rig.discover()
    assert len(rig.offers.posts()) == 1
    assert offer_mod.RETRY_S >= 300


def test_ac6_322_a_post_that_did_not_get_through_waits_a_minute(rig):
    rig.offers.fail_next = (503, b'{"error":"unavailable"}', {"Content-Type": "application/json"})
    st = rig.discover()
    assert st["phase"] != "offered" and st["refused"] is None          # quiet: nothing to show
    for _ in range(5):
        rig.discover()
    assert len(rig.offers.posts()) == 1 and offer_mod.NET_RETRY_S == 60.0



def test_ac6_322_three_fields_poll_their_offers_at_most_seven_and_a_half_times_a_minute(rig):
    """Main loop decision 6: the device stays under 12 hockey-online requests a minute with three fields (the batched
    poll of protocol 9.11.4 is #347): one open offer every 10 s, two every 16 s each, three every 24 s each."""
    assert [offer_fields.poll_interval(n) for n in (1, 2, 3)] == [10.0, 16.0, 24.0]
    assert max(n * 60 / offer_fields.poll_interval(n) for n in (1, 2, 3)) <= 7.5
    rig.offers.fields = True
    rig.ho.games[U2] = rig.ho.games[U3] = report(date=hovenue.today_berlin())
    rows = [row(U1), row(U2, home=("EV Andere", 21), away=("EC Dritte", 22)), row(U3, home=("EV X", 51), away=("EC Y", 52))]
    rig.ho.schedules[5] = schedule_rows(*rows)
    for r in rows:
        rig.offers.add_game(r["id"], start_ms=r["startUtc"])
    rig.fields(3)
    rig.discover()
    for u, f in ((U1, "A"), (U2, "B"), (U3, "C")):
        rig.post("/api/ho/offer/pick", {"uuid": u, "field": f})
    waits = [rig.ho_offers.by_field[f]._poll_wait() for f in "ABC"]
    assert all(abs(w - 0.03 * 2.4) < 1e-9 for w in waits), waits       # the rig's 10 s are 0.03 s


def test_ac6_322_a_429_on_a_poll_waits_for_its_retry_after(rig):
    assert rig.discover()["phase"] == "offered"
    wait_for(lambda: len(gets(rig)) >= 2, what="the poll running")
    rig.offers.fail_next = (429, b'{"error":"rate-limited"}', {"Content-Type": "application/json", "Retry-After": "3"})
    n = len(rig.offers.requests)
    wait_for(lambda: len(rig.offers.requests) > n, what="the refused poll")
    m = len(gets(rig))
    time.sleep(1.0)                                                    # about 30 polls at the rig's pace without it
    assert len(gets(rig)) == m and rig.status()["phase"] == "offered"


def gets(rig):
    return [q for q in rig.offers.requests if q["method"] == "GET"]



# ---- the venue rule on a fresh board (verifier round 2, main loop decision) -------------------------------------------------
V = "Eisstadion Türkheim"


def cand(uuid, delta_min, state="scheduled", venue=V):
    from stadionuhr.ho.match import Candidate
    return Candidate({"uuid": uuid, "venue": venue, "state": state}, False, False, (), delta_min * MIN, abs(delta_min) <= 90)


def pick_of(*cands, closed=()):
    from stadionuhr.ho.match import venue_pick
    got = venue_pick(list(cands), [V], closed)
    return got.game["uuid"] if got else None


def test_ac2_322_fresh_board_a_live_game_younger_than_30_minutes_beats_the_next_scheduled_one():
    assert pick_of(cand(U1, -10, "live"), cand(U2, 60)) == U1           # started on hockey-online, clock still in the pregame
    assert pick_of(cand(U1, -30, "live"), cand(U2, 10)) == U1           # 30 minutes: still young
    assert pick_of(cand(U1, -5, "live"), cand(U2, 10), cand(U3, 12)) == U1   # beats a tie of scheduled games too
    assert pick_of(cand(U1, -5, "live"), cand(U2, -20, "live")) is None     # two young live games: the operator picks


def test_ac2_322_fresh_board_an_older_live_game_loses_to_the_next_scheduled_one():
    assert pick_of(cand(U1, -31, "live"), cand(U2, 10)) == U2           # changeover: the previous game is still live
    assert pick_of(cand(U1, -110, "live"), cand(U2, 80)) == U2
    assert pick_of(cand(U1, -110, "live"), cand(U2, 10), cand(U3, 20)) is None   # the 15-minute tie still holds


def test_ac2_322_fresh_board_without_a_scheduled_game_offers_a_live_one_up_to_4_hours():
    assert pick_of(cand(U1, -110, "live")) == U1
    assert pick_of(cand(U1, -239, "live")) == U1
    assert pick_of(cand(U1, -241, "live")) is None                     # older than 4 hours
    assert pick_of(cand(U1, -110, "live"), cand(U2, 120)) == U1         # the next game is outside the 90 minutes
    assert pick_of(cand(U1, -110, "live"), cand(U2, -150, "live")) is None   # two: the operator picks
    assert pick_of(cand(U1, -10, "live"), cand(U2, 60), closed=[U1]) == U2   # a closed game neither wins nor blocks


def test_ac2_322_fresh_board_offers_the_venue_game_the_scorekeeper_already_started(rig):
    rig.teams("Heim", "", "Gast", "")
    rig.ho.schedules[5] = schedule_rows(row(U1, minutes=-5, state="live"), row(U2, minutes=60, home=("EV B", 41), away=("EC B", 42)))
    for u, m, st in ((U1, -5, "live"), (U2, 60, "scheduled")):
        rig.ho.games.setdefault(u, report(date=hovenue.today_berlin()))
        rig.offers.add_game(u, start_ms=now_ms() + m * MIN, state=st)
    st = rig.discover()
    assert st["phase"] == "offered" and st["offer"]["via"] == "venue" and rig.bodies() == [{"v": 1, "gameUuid": U1}]

# ---- decision 2: a background offer never changes the board's team names ----------------------------------------------------
def names(rig):
    st = rig.c.get("/api/state").json()
    return st["home"]["name"], st["guest"]["name"], st.get("ho", {}).get("linked")


def test_ac2_322_a_venue_offer_in_a_running_game_leaves_the_board_names(rig):
    rig.game(U1, minutes=-40, state="live")
    rig.teams("EV Nordstadt", "", "Gast", "")                          # typed by the operator, one side as on the schedule
    rig.live()
    assert rig.discover()["phase"] == "offered"                        # the venue's live game the board matches
    time.sleep(0.3)
    assert names(rig) == ("EV Nordstadt", "Gast", False)               # no read link: HO's "EC Südhafen" stays away


def test_ac2_322_a_pregame_venue_offer_leaves_typed_names_and_fills_default_ones(rig):
    rig.teams("Rot", "", "Blau", "")                                   # typed names of another game
    assert rig.discover()["phase"] == "offered"                        # the venue's next game offers itself
    time.sleep(0.3)
    assert names(rig) == ("Rot", "Blau", False)


def test_ac2_322_a_pregame_venue_offer_over_the_default_names_reads_the_game(tmp_path):
    r = Rig322(tmp_path)
    try:
        r.teams("Heim", "", "Gast", "")                                # the default names, no period played
        assert r.discover()["phase"] == "offered"
        wait_for(lambda: names(r)[2] is True, what="the read side linked")
        assert names(r)[:2] == ("EV Nordstadt", "EC Südhafen")
    finally:
        r.close()

# ---- the verifier's adversarial tests of PR #346 (main loop decisions 1 to 8), adopted ------------------------------------
def set_rows(rig, *rows):
    rig.ho.schedules[5] = schedule_rows(*rows)
    for r in rows:
        rig.ho.games.setdefault(r["id"], report(date=hovenue.today_berlin()))
        rig.offers.add_game(r["id"], start_ms=r["startUtc"], state=r["state"], venue=r["venue"])


# ---- (1) wrong game ----------------------------------------------------------------------------------------------------
def test_adv_changeover_offers_the_previous_still_live_game_not_the_next_one(rig):
    """Back-to-back games at one rink, board names not set ("Heim"/"Gast"): the previous game (started 110 min ago) is still
    'live' on HockeyData while the next one starts in 10 minutes. Safe: offer the next game, or nothing. venue_pick lets a
    live game win, so the clock offers itself for the game that is ending."""
    rig.teams("Heim", "", "Gast", "")
    set_rows(rig, row(U1, minutes=-110, state="live", home=("EV Alt", 31), away=("EC Alt", 32)),
             row(U2, minutes=10, home=("EV Neu", 41), away=("EC Neu", 42)))
    st = rig.discover()
    posted = [json.loads(q["body"])["gameUuid"] for q in rig.offers.posts()]
    assert posted != [U1], f"offered the previous, still-live game: {st['phase']} {posted}"


def test_adv_previous_live_game_closed_blocks_the_next_venue_game(rig):
    """Same changeover, but the previous game is closed (dismissed): it must not block the next game at the venue.
    (Adapted from the verifier's test: "Mit Hockey Online verbinden" no longer offers the closed game, decision 1.)"""
    rig.teams("Heim", "", "Gast", "")
    set_rows(rig, row(U1, minutes=-110, state="live", home=("EV Alt", 31), away=("EC Alt", 32)))
    rig.discover()
    rig.post("/api/ho/offer/dismiss")                                  # withdraws and closes U1
    set_rows(rig, row(U1, minutes=-110, state="live", home=("EV Alt", 31), away=("EC Alt", 32)),
             row(U2, minutes=10, home=("EV Neu", 41), away=("EC Neu", 42)))
    n = len(rig.offers.posts())
    rig.post("/api/ho/offer/connect")                                  # a fresh read: the next game, never the closed one
    assert len(rig.offers.posts()) > n and json.loads(rig.offers.posts()[-1]["body"])["gameUuid"] == U2, \
        "the venue's next game was not offered"
    rig.post("/api/ho/offer/dismiss")                                  # U2 closed too: nothing is left to offer
    rig.discover()
    # U1 alone (no scheduled game within 90 minutes) was offered once at first (round 2 rule 3), then never again
    assert [json.loads(q["body"])["gameUuid"] for q in rig.offers.posts()] == [U1, U2]


@pytest.mark.parametrize("dev,game,same", [
    ("Eisstadion Türkheim", "EISSTADION  TÜRKHEIM", True),
    ("Eisstadion Türkheim", "Eisstadion Tuerkheim", False),      # HO folds the same way: no match either side
    ("Eisstadion Türkheim", "Eisstadion Türkheim Halle 2", False),
    ("Eisstadion Türkheim", "Türkheim", False),
    ("Eis-Stadion Türkheim", "Eis Stadion Türkheim", True),
])
def test_adv_fold_venue_parity_with_hockey_online(dev, game, same):
    assert (fold_venue(dev) == fold_venue(game)) is same


def test_adv_fold_venue_matches_js_foldVenue_on_tricky_text():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    samples = ["Straße", "STRASSE", "Eisstadion Türkheim", "İnönü Arena", "Ice\u200bArena", "Halle (Nord)",
               "Eis+Halle", "Café́", "\ufeffArena", "ＡＲＥＮＡ", "Arena Nord", "Ärena_Nord", "Arena\u2013Nord"]
    js = ("const f=t=>t.normalize('NFKD').replace(/\\p{M}+/gu,'').toLowerCase().replace(/ß/g,'ss')"
          ".replace(/[\\s\\p{P}]+/gu,' ').trim();console.log(JSON.stringify(JSON.parse(process.argv[1]).map(f)))")
    out = json.loads(subprocess.run([node, "-e", js, json.dumps(samples)], capture_output=True, text=True, check=True).stdout)
    diff = [(s, fold_venue(s), j) for s, j in zip(samples, out) if fold_venue(s) != j]
    assert diff == [], diff


# ---- (2) multi-field isolation -----------------------------------------------------------------------------------------
def _two_fields_b_linked(rig):
    rig.offers.fields = True
    set_rows(rig, row(U1, minutes=10), row(U2, minutes=20, home=("EV Andere", 21), away=("EC Dritte", 22)))
    rig.teams("EV Andere", "21", "EC Südhafen", "12")
    rig.fields(3)
    rig.discover()
    rig.post("/api/ho/offer/pick", {"uuid": U1, "field": "B"})
    link_id = rig.offers.accept(rig.offers.last()["id"])
    fields = rig.app.state.ho_fields
    wait_for(lambda: (fields.relay("B").link() or {}).get("link_id") == link_id, what="B linked")
    return link_id


def test_adv_multi_pick_of_a_game_linked_on_another_field_is_refused(rig):
    """Protocol 9.11.7: a candidate is 'not offered or linked on another field'. The status hides U1 from the list, but
    the pick route still offers it on C."""
    _two_fields_b_linked(rig)
    st = rig.status()
    assert U1 not in [c["uuid"] for c in st["candidates"]]
    r = rig.c.post("/api/ho/offer/pick", json={"uuid": U1, "field": "C"})
    assert r.status_code == 409, f"pick of B's linked game on C answered {r.status_code}, posts {[q['body'] for q in rig.offers.posts()]}"


def test_adv_multi_after_restart_a_linked_game_is_listed_for_another_field(rig):
    """B's offer link is not in any record (fields B and C keep nothing). After a restart the list offers B's game to C."""
    _two_fields_b_linked(rig)
    rig.restart()
    st = rig.discover()
    assert st["multi"] is True
    assert U1 not in [c["uuid"] for c in st["candidates"]], f"B's linked game listed for {st['free']} after a restart"


def test_adv_multi_an_expired_pick_is_posted_again_while_the_field_is_free(rig):
    """Protocol 9.11.6 / AC2 refined: an offer that ran out is posted again at the next tick while its field is free. With
    more fields the tick never runs a field's discover, so it is not."""
    rig.offers.fields = True
    set_rows(rig, row(U1, minutes=10), row(U2, minutes=20, home=("EV Andere", 21), away=("EC Dritte", 22)))
    rig.fields(2)
    rig.discover()
    rig.post("/api/ho/offer/pick", {"uuid": U1, "field": "B"})
    rig.offers.expire()
    wait_for(lambda: rig.status()["fields"][1]["offer"] is None, what="B's offer to run out")
    rig.discover()
    bodies = [json.loads(q["body"]) for q in rig.offers.posts()]
    assert len(bodies) == 2 and bodies[-1] == {"v": 1, "gameUuid": U1, "field": "B"}, bodies


# ---- (3) request load ----------------------------------------------------------------------------------------------------
def test_adv_tick_reads_no_schedule_while_linked_by_code(rig):
    rig.discover()                                                     # first read (cache warm), offers U1
    rig.post("/api/ho/offer/dismiss")
    reads = rig.ho.count("/schedule")
    for _ in range(30):
        rig.discover()
    assert rig.ho.count("/schedule") == reads                          # within 60 s: cache only


def test_adv_connect_taps_each_force_a_schedule_read(rig):
    """'Mit Hockey Online verbinden' has no local spacing: every tap with nothing clear is a forced read per league."""
    set_rows(rig, row(U1, minutes=10), row(U2, minutes=20, home=("EV Andere", 21), away=("EC Dritte", 22)))
    rig.teams("EV Andere", "21", "EC Südhafen", "12")
    reads = rig.ho.count("/schedule")
    for _ in range(10):
        rig.post("/api/ho/offer/connect")
    assert rig.ho.count("/schedule") - reads <= 2, f"{rig.ho.count('/schedule') - reads} schedule reads for 10 taps"


def test_adv_changeover_venue_offer_rewrites_the_board_teams_mid_game(rig):
    """The tick's venue offer links the read side when none is linked; the read side's link applies the HO game's sides to
    the board. During a live game on the Pi with "Heim"/"Gast", the old game's teams land on the board."""
    rig.teams("Heim", "", "Gast", "")
    set_rows(rig, row(U1, minutes=-110, state="live", home=("EV Alt", 31), away=("EC Alt", 32)),
             row(U2, minutes=10, home=("EV Neu", 41), away=("EC Neu", 42)))
    rig.live()
    before = rig.c.get("/api/state").json()
    rig.discover()
    time.sleep(0.5)
    after = rig.c.get("/api/state").json()
    names = lambda s: (s["home"].get("name"), s["guest"].get("name"), s["home"]["score"], s["guest"]["score"], s["clock"]["running"])
    assert names(after) == names(before), (names(before), names(after))


def test_adv_background_tick_overwrites_operator_typed_team_names_mid_game(rig):
    """The operator typed the names of a game that is not on the schedule's team list ("Rot"/"Blau", a practice match at
    the rink while the venue's league game is listed). The 10 s tick offers the venue's one game and links the read side,
    which writes the HO teams over the operator's names while the clock runs."""
    rig.teams("Rot", "", "Blau", "")
    set_rows(rig, row(U1, minutes=-30, state="live"))
    rig.live()
    rig.discover()
    time.sleep(0.5)
    s = rig.c.get("/api/state").json()
    assert (s["home"]["name"], s["guest"]["name"]) == ("Rot", "Blau"), (s["home"]["name"], s["guest"]["name"])
