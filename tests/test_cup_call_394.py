"""Celtics Cup 2026 (#394 AC21): "Spiel starten" in the tournament console asks the clock "HockeyOnline: U13, Spiel 3 laden?";
one tap loads the game through the normal cup load, then AC15 connects the scoresheet. "Nein" or no answer changes nothing,
and the call never touches the board, the clock or the horn. Against a server without the route nothing is shown.

The contract is tk-relay-protocol 9.13 of hockey-online PR #2088 (#2084, branch lane/cup-call-clock 79a6c2ac): its own route
``/api/tk/v1/devices/self/cup-calls``, the test vector of 9.13.5. The fake (tests/ho_cup_offer_fakes.py) follows 9.13. The lowest
seams: OfferClient for the wire form, CupOffers for the polling and the answers, create_app for the state, the load and "Nein"."""
import json
import logging
import time as _time

import pytest
from ho_cup_offer_fakes import RINK, FakeCupServer
from test_cup_auto_link_394 import BASE, IDS, CupSite, Rig, choose, fx, wait

from stadionuhr import cup
from stadionuhr.horelay import offer_client
from stadionuhr.horelay.cup_offer import CALL_OFF_S, CALL_POLL_S, CALL_SHOW_S, CupOffers
from stadionuhr.horelay.offer_client import CALLS_PATH, CUP_CALLS_PATH, OfferClient, OfferError
from stadionuhr.horelay.service import HttpAnswer

U13 = next(i for i in IDS if i.startswith("u13-"))
U11 = next(i for i in IDS if i.startswith("u11-"))
SCHEDULE = {g["id"]: g for g in cup.bundled()["schedule"]}


class CallRig(Rig):
    """Rig of the auto link with the console's calls read (unless ``active``, the cup tile, is switched off)."""

    active = True

    def boot(self):
        super().boot()
        self.offers = CupOffers(self.device, self.relay, path=self.tmp / f"cup-offer-{self.name}.json", mono=self.clock,
                                wall=lambda: 1_800_000_000 + self.clock(), allowed=lambda: None,
                                planned_again=lambda fid, at: False, calls_for=(cup.CLUB, cup.SLUG),
                                calls_active=lambda: self.active)

    def gets(self):
        return [r for r in self.reqs("GET") if r["path"] == CUP_CALLS_PATH]

    def offer_posts(self):
        return [r for r in self.reqs("POST") if r["path"] == "/api/tk/v1/offers"]


@pytest.fixture
def crig(tmp_path):
    r = CallRig(tmp_path)
    r.server.calls_on = True
    return r


# ---- the wire form: the test vector of 9.13.5 -------------------------------------------------------------------------------
VECTOR = {"calls": [{"callId": "c2084example0000000001", "cup": {"club": "esvt", "slug": "celticscup2026", "fixtureId": "u13-g3"},
                     "division": "u13", "no": 3, "home": "u13-2", "away": "u13-1", "calledAt": 1798447260000,
                     "expiresAt": 1798448160000}], "pollS": 15, "serverNow": 1798447275000}


class _Dev:
    def __init__(self, status, obj):
        self.status, self.obj, self.sent = status, obj, []

    def credentials(self):
        return BASE, "t" * 43

    def send(self, method, url, body, headers, timeout):
        self.sent.append((method, url, body, headers))
        return HttpAnswer(self.status, {}, b"" if self.obj is None else json.dumps(self.obj).encode())


def _read(obj):
    return OfferClient(_Dev(200, obj)).cup_calls()


def test_ac21_the_test_vector_of_9_13_5_is_read_and_answered_as_the_contract_says():
    dev = _Dev(200, VECTOR)
    ans = OfferClient(dev).cup_calls()
    assert dev.sent[0][:3] == ("GET", BASE + "/api/tk/v1/devices/self/cup-calls", None) and "Origin" not in dev.sent[0][3]
    assert ans == {"poll_s": 15, "calls": [{"id": "c2084example0000000001", "club": "esvt", "slug": "celticscup2026",
                                            "fixture_id": "u13-g3", "division": "u13", "no": 3, "home": "u13-2",
                                            "away": "u13-1", "left_s": 885.0}]}
    dev = _Dev(204, None)
    OfferClient(dev).answer_cup_call("c2084example0000000001", "loaded")
    method, url, body, headers = dev.sent[0]
    assert (method, url, json.loads(body)) == ("POST", BASE + "/api/tk/v1/devices/self/cup-calls/c2084example0000000001",
                                              {"v": 1, "answer": "loaded"})
    assert headers["Authorization"].startswith("Bearer ")


def test_ac21_the_answers_9_13_5_reads_as_no_calls_and_the_calls_it_drops():
    for bad in ({"calls": {}, "pollS": 15, "serverNow": 1798447275000}, {"calls": [], "pollS": "15", "serverNow": 1798447275000},
                {"calls": [], "pollS": 15, "serverNow": 1.5}, [], {"calls": [], "pollS": True, "serverNow": 1798447275000}):
        assert _read(bad) == {"calls": [], "poll_s": None}, bad
    good = VECTOR["calls"][0]
    for drop in ({**good, "expiresAt": 1798447275000}, {**good, "cup": {**good["cup"], "x": "y"}}, {**good, "no": "3"},
                 {**good, "callId": "short"}, {k: v for k, v in good.items() if k != "home"}):
        ans = _read({**VECTOR, "calls": [drop, {**good, "callId": "c2084example0000000002", "x": 1}]})
        assert [c["id"] for c in ans["calls"]] == ["c2084example0000000002"], drop      # the rest stays; unknown keys ignored
    assert _read({**VECTOR, "pollS": 5})["poll_s"] == 60 and _read({**VECTOR, "pollS": 3600})["poll_s"] == 3600


def test_ac21_the_answer_routes_say_when_the_question_goes():
    for status, err in ((409, "call-gone"), (404, "not-found"), (400, "schema")):
        with pytest.raises(OfferError) as e:
            OfferClient(_Dev(status, {"error": err})).answer_cup_call("c2084example0000000001", "declined")
        assert e.value.code == "call_gone"
    with pytest.raises(OfferError) as e:
        OfferClient(_Dev(503, {"error": "unavailable"})).answer_cup_call("c2084example0000000001", "declined")
    assert e.value.code != "call_gone"
    with pytest.raises(OfferError) as e:
        OfferClient(_Dev(404, {"error": "not-found"})).cup_calls()
    assert e.value.code == "calls_off"


# ---- CupOffers: polling and answers -------------------------------------------------------------------------------------------
def test_ac21_a_call_is_offered_and_nein_tells_the_console_and_changes_nothing(crig):
    assert crig.server.start(U13)
    crig.run(1)
    c = crig.offers.call()
    assert c["fixture_id"] == U13
    assert crig.offers.answer_call(c["id"], "declined")
    crig.run(1)
    assert crig.offers.call() is None
    assert crig.server.answers == [{"callId": c["id"], "fixture": U13, "answer": "declined", "device": crig.device_id}]
    assert crig.offer_posts() == [] and crig.offers.status()["phase"] == "none" and not crig.offers.answer_call(c["id"])


def test_ac21_no_answer_changes_nothing_and_the_question_goes_after_15_minutes(crig):
    crig.server.call_ttl_s = 3600                             # even if the server kept it longer
    crig.server.start(U13)
    crig.run(1)
    assert crig.offers.call() is not None
    crig.run(CALL_SHOW_S + 30, step=5)
    assert crig.offers.call() is None and crig.server.answers == [] and crig.offer_posts() == []


def test_ac21_a_call_stays_between_reads_until_its_expires_at_whatever_the_poll(crig):
    """Staging 2026-12-22: before 27 December the server asks for a read every 300 s, and a call vanished 120 s after a read. A call
    counts until its expiresAt (by serverNow), independent of the poll interval and of reads that fail meanwhile."""
    crig.server.calls_poll_s = 300
    crig.server.calls_body = {**VECTOR, "pollS": 300, "calls": [{**VECTOR["calls"][0], "expiresAt": VECTOR["serverNow"] + 600_000}]}
    crig.run(1)
    assert crig.offers.call() is not None
    crig.run(290, step=5)                                     # the next read is 300 s after this one
    assert crig.offers.call() is not None and len(crig.gets()) == 1
    crig.server.reachable = False                             # reads fail: the call still counts until it expires
    crig.run(300, step=5)
    assert crig.offers.call() is not None
    crig.run(15, step=1)
    assert crig.offers.call() is None and crig.server.answers == []     # 600 s after the read: expired


@pytest.mark.parametrize("bad", [(503, {"error": "unavailable"}, {}), "not one"])
def test_469_a_503_or_a_malformed_answer_keeps_the_call_shown_until_its_expires_at(crig, bad):
    """#469, a deliberate reading of 9.13.3: such an answer says nothing about the calls, so it adds none and takes none away. The
    question shown stays until its expiresAt (it counts on the server until then) or a good read without it; the next read is
    after pollS of the last good answer, at least 60 s, as 9.13.3 says."""
    crig.server.start(U13)
    crig.run(1)
    shown = crig.offers.call()
    assert shown is not None
    if bad == "not one":
        crig.server.calls_body = {"calls": "none", "pollS": 15, "serverNow": 1}
    else:
        crig.server.fail_next = bad
    crig.run(16, step=1)                                      # the read at 15 s gets the bad answer
    n = len(crig.gets())
    assert crig.offers.call() == shown
    crig.run(CALL_POLL_S - 5, step=1)
    assert crig.offers.call() == shown and len(crig.gets()) == n
    for c in crig.server.calls.values():                      # the next good read without it ends it
        c["state"] = "cancelled"
    crig.run(10, step=1)
    assert len(crig.gets()) == n + 1 and crig.offers.call() is None


def test_ac21_a_call_the_console_took_back_goes_with_the_next_read(crig):
    crig.server.start(U13)
    crig.run(1)
    assert crig.offers.call() is not None
    for c in crig.server.calls.values():                      # the console took it back: the next good read has it no more
        c["state"] = "cancelled"
    crig.run(20, step=1)
    assert crig.offers.call() is None and crig.server.answers == []


def test_ac21_loading_the_game_answers_loaded_and_the_scoresheet_link_follows(crig):
    crig.server.start(U13)
    crig.run(1)
    c = crig.offers.call()
    crig.offers.calls_loaded([U13])                           # what api_cup's load does once the game is on the board
    choose(crig, fx(U13))
    crig.run(1)
    assert [a["answer"] for a in crig.server.answers] == ["loaded"] and crig.offers.call() is None
    assert [json.loads(r["body"])["cup"]["fixtureId"] for r in crig.offer_posts()] == [U13] and c["id"]


def test_ac21_against_a_server_without_the_route_nothing_shows_and_it_asks_seldom(tmp_path):
    r = CallRig(tmp_path)                                     # production today: calls_on False, the route is 404
    r.server.start(U13)
    r.run(2 * CALL_OFF_S + 1, step=5)
    assert r.offers.call() is None and len(r.gets()) == 3     # at 0, 600 and 1200 s


def test_ac21_calls_are_not_read_with_the_cup_tile_off_and_only_this_cups_are_asked(crig):
    crig.active = False
    crig.server.start(U13)
    crig.run(60)
    assert crig.gets() == []
    crig.active = True
    crig.server.tournament = ("esvt", "another-cup")
    crig.run(1)
    assert len(crig.gets()) == 1 and crig.offers.call() is None


def test_ac21_a_call_goes_at_once_when_the_cup_tile_is_switched_off(crig):
    crig.server.start(U13)
    crig.run(1)
    assert crig.offers.call() is not None
    crig.active = False                                       # the tile is hidden: polling stops, the stored call must not stay
    crig.run(1)
    assert crig.offers.call() is None

def test_ac21_polls_as_often_as_the_server_says(crig):
    crig.server.calls_poll_s = 300                            # before the cup's window
    crig.run(900, step=5)
    assert len(crig.gets()) == 4                              # 0, 300, 600, 900
    crig.server.calls_poll_s = 15                             # 27 to 29 December: from the next read on
    crig.run(360, step=1)
    assert [r["at"] - 1000 for r in crig.gets()[4:]] == [1200, 1215, 1230, 1245, 1260]


def test_ac21_a_failed_read_tries_again_after_at_least_60_seconds_and_401_stops(crig):
    crig.run(1)
    crig.server.fail_next = (503, {"error": "unavailable"}, {})
    crig.run(15, step=1)                                      # the read at 15 s fails
    n = len(crig.gets())
    crig.run(CALL_POLL_S - 5, step=1)
    assert len(crig.gets()) == n
    crig.run(10, step=1)
    assert len(crig.gets()) == n + 1
    crig.server.revoke(crig.token)
    crig.run(15 * 5, step=1)
    every = [r for r in crig.server.requests if r["path"] == CUP_CALLS_PATH]
    assert len(every) == n + 2 and every[-1]["device"] is None        # the 401, then nothing more


def test_ac21_an_answer_is_tried_again_until_the_call_expires_and_a_gone_call_ends_it(crig):
    crig.server.start(U13)
    crig.run(1)
    c = crig.offers.call()
    crig.server.reachable = False
    crig.offers.answer_call(c["id"], "declined")
    crig.run(60, step=1)
    assert crig.offers.call() is None and crig.server.answers == []   # never asked again, whatever the network does
    crig.server.reachable = True
    crig.run(60, step=1)
    assert [a["answer"] for a in crig.server.answers] == ["declined"]
    crig.server.start(IDS[1])                                 # the next call, its answer refused as gone (replaced meanwhile)
    crig.run(15, step=1)
    c2 = crig.offers.call()
    crig.server.start(IDS[2])
    crig.offers.answer_call(c2["id"], "declined")
    crig.run(2, step=1)
    posts = [r for r in crig.reqs("POST") if r["path"].endswith(c2["id"])]
    crig.run(120, step=1)
    assert len(posts) == 1 == len([r for r in crig.reqs("POST") if r["path"].endswith(c2["id"])])


def test_ac21_a_clock_of_another_venue_gets_no_call_and_says_so_once(tmp_path, caplog):
    srv = FakeCupServer(lambda: 0.0, fixtures=IDS)
    r = CallRig(tmp_path, server=srv)
    srv.calls_on = True
    srv.devices[next(k for k, d in srv.devices.items() if d["id"] == r.device_id)]["venue"] = "Eisstadion Türkheim"
    caplog.set_level(logging.INFO, logger="stadionuhr.horelay.cup_offer")
    srv.now = r.clock
    srv.start(U13)
    r.run(120, step=5)
    assert r.offers.call() is None and len(r.gets()) >= 8
    assert sum("none for this clock" in m for m in caplog.messages) == 1


def test_ac21_the_vector_through_the_worker_asks_for_u13_game_3(crig):
    crig.server.calls_body = VECTOR
    crig.run(1)
    assert crig.offers.call() == {"id": "c2084example0000000001", "fixture_id": "u13-g3", "division": "u13", "no": 3,
                                  "home": "u13-2", "away": "u13-1"}


def test_ac21_a_call_counts_until_its_expires_at_by_the_servers_time(crig):
    crig.clock.t = 5.0                                        # a Pi after a cold boot: its own time says nothing
    crig.server.calls_body = {**VECTOR, "calls": [{**VECTOR["calls"][0], "expiresAt": VECTOR["serverNow"] + 30_000}]}
    crig.run(1)
    assert crig.offers.call() is not None
    crig.server.reachable = False
    crig.run(25, step=1)
    assert crig.offers.call() is not None
    crig.run(6, step=1)
    assert crig.offers.call() is None                         # 30 s after the read, by the server's time


def test_ac21_calls_and_the_offer_stay_within_the_address_limit(crig):
    choose(crig, fx(U13))
    for i in range(20):                                       # the console calls again and again for ten minutes
        crig.server.start(IDS[i % len(IDS)])
        crig.run(30)
    assert crig.server.window_max(crig.device_id) <= 14 and len(crig.gets()) >= 15


# ---- in the app -----------------------------------------------------------------------------------------------------------------
class CallSite(CupSite):
    """The app; the console called for ``fixture`` before the clock started, so the first read finds it."""

    def __init__(self, tmp_path, fixture, poll_s=30):
        self._fixture, self._poll_s = fixture, poll_s
        super().__init__(tmp_path)

    def start(self, *a, **kw):
        self.server.calls_on, self.server.calls_poll_s = True, self._poll_s
        if self._fixture:
            self.server.start(self._fixture)
        super().start(*a, **kw)

    def answers(self):
        return [x["answer"] for x in self.server.answers]


def _still(st: dict) -> dict:
    """The board, the clock and the horn of a state, without the question."""
    return {k: v for k, v in st.items() if k not in ("cup_call", "server_time", "now", "wall")}


def test_ac21_in_the_app_the_question_shows_and_one_load_puts_the_game_on_the_link_by_hand(tmp_path):
    s = CallSite(tmp_path, U13)
    try:
        before = s.state()
        wait(lambda: "cup_call" in s.state())
        st = s.state()
        k = st["cup_call"]
        slot = next(sl for sl in s.view("u13")["slots"] if U13 in [g["id"] for g in sl["games"]])
        assert (k["slot"], k["division"], k["division_name"], k["time_only"]) == (slot["id"], "u13", "U13", False)
        assert k["nos"] == [g["no"] for g in slot["games"]]
        assert _still(st) == _still(before)                   # the question touches nothing
        s.load(k["slot"])
        wait(lambda: s.answers() == ["loaded"])
        assert "cup_call" not in s.state()
        _time.sleep(1.5)
        assert s.posts() == []                                # #549 AC1: the load offers nothing, also out of a call
        assert s.c.post("/api/cup/connect", json={"slot": k["slot"]}).status_code == 200
        wait(lambda: s.posts() == [U13])                     # "Mit Spielbericht verbinden": AC15 takes over
    finally:
        s.stop()


def test_ac21_in_the_app_a_u11_call_loads_time_only(tmp_path):
    s = CallSite(tmp_path, U11)
    try:
        wait(lambda: "cup_call" in s.state())
        k = s.state()["cup_call"]
        assert k["division"] == "u11" and k["time_only"] is True
        s.load(k["slot"], confirm=None)
        wait(lambda: s.answers() == ["loaded"])
        st = s.state()
        assert st.get("time_only") is True and "cup_call" not in st
        _time.sleep(1)
        assert s.posts() == []                                # U11 never offers
    finally:
        s.stop()


def test_ac21_in_the_app_nein_changes_nothing(tmp_path):
    s = CallSite(tmp_path, U13)
    try:
        wait(lambda: "cup_call" in s.state())
        before = s.state()
        k = before["cup_call"]
        r = s.c.post("/api/cup/call", json={"id": k["id"], "answer": "declined"})
        assert r.status_code == 200, r.text
        assert "cup_call" not in r.json() and _still(r.json()) == _still(before)
        wait(lambda: s.answers() == ["declined"])
        assert s.c.post("/api/cup/call", json={"id": k["id"], "answer": "declined"}).status_code == 404
        assert s.c.post("/api/cup/call", json={"id": k["id"], "answer": "loaded"}).status_code == 422
        _time.sleep(1)
        assert s.posts() == [] and "cup" not in s.state()
    finally:
        s.stop()


def test_ac21_in_the_app_a_call_for_the_game_on_the_board_is_answered_loaded_and_not_asked(tmp_path, monkeypatch):
    monkeypatch.setattr(offer_client, "CUP_POLL_MIN_S", 1)   # the server's pollS of 1 s is taken as it is
    s = CallSite(tmp_path, None, poll_s=1)
    try:
        slot = next(sl for sl in s.view("u13")["slots"] if U13 in [g["id"] for g in sl["games"]])
        s.load(slot["id"])                                    # loaded by hand before the console's call was read
        s.server.start(U13)
        wait(lambda: s.answers() == ["loaded"])
        assert "cup_call" not in s.state()
        _time.sleep(1.5)
        assert s.answers() == ["loaded"]
    finally:
        s.stop()


def test_ac21_in_the_app_the_calls_teams_win_for_a_placement_game(tmp_path):
    s = CallSite(tmp_path, None)
    s.server.start("u13-g11", home="u13-4", away="u13-5")    # placement: the clock's copy does not know the teams yet
    s.restart()
    try:
        wait(lambda: "cup_call" in s.state())
        k = s.state()["cup_call"]
        assert k["pick"] == {"home": "u13-4", "away": "u13-5"} and k["teams"]["home"]["id"] == "u13-4"
        s.load(k["slot"], **k["pick"])                        # what "Laden" sends
        wait(lambda: s.answers() == ["loaded"])
    finally:
        s.stop()


def test_ac21_in_the_app_the_vector_names_the_teams_of_the_plan(tmp_path):
    s = CallSite(tmp_path, None)
    s.server.calls_body = VECTOR
    s.restart()
    try:
        wait(lambda: "cup_call" in s.state())
        k = s.state()["cup_call"]
        names = {t["id"]: t["name"] for t in cup.bundled()["teams"]}
        assert (k["teams"]["home"]["name"], k["teams"]["away"]["name"]) == (names["u13-2"], names["u13-1"])
        assert k["pick"] is None and k["nos"] == [3] and k["division_name"] == "U13"
    finally:
        s.stop()


def test_ac21_in_the_app_without_the_route_nothing_is_shown(tmp_path):
    s = CupSite(tmp_path)                                     # calls_on False: production today
    try:
        s.server.start(U13)
        _time.sleep(1)
        assert "cup_call" not in s.state()
        assert [r["path"] for r in s.server.requests if "calls" in r["path"]] in ([CUP_CALLS_PATH], [CUP_CALLS_PATH, CALLS_PATH],
                                                                                 [CALLS_PATH, CUP_CALLS_PATH])
    finally:
        s.stop()


def test_ac21_the_fake_follows_9_13(tmp_path):
    """The fake's own rules that the tests above lean on: a newer call replaces the older, a final fixture is refused, only a
    clock of the rink is called."""
    srv = FakeCupServer(lambda: 0.0, fixtures=IDS)
    srv.calls_on = True
    srv.add_device()
    srv.add_device(venue="Eisstadion Türkheim")
    assert srv.start(IDS[0]) and srv.start(IDS[1]) and len(srv.calls) == 1
    assert next(iter(srv.calls.values()))["fixture"] == IDS[1] and RINK.startswith("Türkheim - ")
    srv.finals.add(IDS[2])
    assert not srv.start(IDS[2])


def test_ac21_a_quota_on_the_offers_never_stops_the_calls(crig):
    """Offers and calls keep separate holds: after a device-quota refusal (24 h) the calls are still read and answered (review of
    PR #464, issue 3)."""
    crig.server.fail_next = (429, {"error": "device-quota"}, {"Retry-After": "86400"})
    choose(crig, fx(U13))
    crig.run(1)
    assert crig.offers.status()["note"] == "quota"
    n = len(crig.gets())
    crig.server.start(IDS[1])
    crig.run(20, step=1)
    c = crig.offers.call()
    assert len(crig.gets()) > n and c is not None and c["fixture_id"] == IDS[1]
    crig.offers.answer_call(c["id"], "declined")
    crig.run(2, step=1)
    assert [a["answer"] for a in crig.server.answers] == ["declined"]
    assert crig.offer_posts()[1:] == []                       # and the offers keep their quota hold
