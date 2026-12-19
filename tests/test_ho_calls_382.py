"""#382: the clock is offered the game a scorekeeper opened in HockeyOnline ("calls", hockey-online tk-relay-protocol 9.12,
pending on the host), no GUID typing. The strict parsing of the client, the auto offer of exactly one call against the
waiting picks, the back-off, no poll while a link exists, the stale teams bug (the read link of a game that is final or from
another day moves to the offered game). hockey-online is the local fake of tests/ho_offer_fakes.py (``calls_on``), the
read side the fake of tests/ho_fakes.py. No network."""
import json
from types import SimpleNamespace

import pytest
from test_ho_connect_322 import Rig322
from test_ho_offer import MIN, U1, U2, U3, linked, now_ms

from stadionuhr.ho import venue as hovenue
from stadionuhr.horelay.offer_client import OfferClient, OfferError
from tests.ho_fakes import report, schedule_rows, team_ref

TODAY = hovenue.today_berlin


class Dev:
    """A device with one canned answer: what the client sees on the wire, without a socket."""

    def __init__(self, status, body):
        self.answer = SimpleNamespace(status=status, body=body if isinstance(body, bytes) else json.dumps(body).encode(),
                                      headers={})

    def credentials(self):
        return "http://127.0.0.1:9", "t" * 43

    def send(self, method, url, body, headers, timeout):
        assert method == "GET" and url.endswith("/api/tk/v1/devices/self/calls") and body is None
        assert headers == {"Authorization": "Bearer " + "t" * 43}
        return self.answer


def calls_of(status, body):
    return OfferClient(Dev(status, body)).calls()


# ---- the client: strict parsing ----------------------------------------------------------------------------------------
def test_calls_parsing_takes_the_shape_and_ignores_unknown_keys():
    out = calls_of(200, {"calls": [{"gameUuid": U1.upper(), "field": None, "seenAt": 1700000000000, "extra": 1},
                                   {"gameUuid": U2, "field": "B", "seenAt": 1700000001000}], "pollS": 45, "more": True})
    assert out == {"calls": [{"uuid": U1, "field": None, "seen_at": 1700000000000},
                             {"uuid": U2, "field": "B", "seen_at": 1700000001000}], "poll_s": 45}


@pytest.mark.parametrize("body", [b"not json", b"[]", {"calls": "x"}, {"calls": {}}, {}, {"calls": None, "pollS": 30}])
def test_calls_parsing_a_bad_shape_is_no_calls(body):
    assert calls_of(200, body)["calls"] == []


def test_calls_parsing_drops_a_bad_entry_and_keeps_the_good_ones():
    """What is left is marked ``partial``: the dropped row was a call too, so it is never "exactly one call" (#402)."""
    bad = [{"gameUuid": "nope", "field": None, "seenAt": 1}, {"gameUuid": U2, "field": "Z", "seenAt": 1}, "x", None,
           {"field": None, "seenAt": 1}]
    good = {"gameUuid": U1, "field": "A", "seenAt": 5}
    out = calls_of(200, {"calls": [*bad, good, dict(good)]})
    assert out["calls"] == [{"uuid": U1, "field": "A", "seen_at": 5}] and out["partial"] is True


@pytest.mark.parametrize("seen", [b'1e999', b'-1e999', b'NaN', b'Infinity', b'"now"', b'true', b'-5'])
def test_calls_parsing_a_malformed_seenAt_is_no_calls_at_all_not_an_overflow(seen):
    """#402 AC7: any malformed number in the answer counts as no calls (before, only its own row was dropped)."""
    body = b'{"calls":[{"gameUuid":"%s","field":null,"seenAt":%s},{"gameUuid":"%s","field":"A","seenAt":5}]}' % (
        U2.encode(), seen, U1.encode())
    assert calls_of(200, body)["calls"] == []


def test_calls_parsing_takes_at_most_five_and_clamps_poll_s():
    many = [{"gameUuid": f"{i}f8fad5b-d9cb-469f-a165-70867728950e", "field": None, "seenAt": i} for i in range(8)]
    assert len(calls_of(200, {"calls": many})["calls"]) == 5
    for given, want in ((5, 20), (20, 20), (120, 120), (999, 300), ("x", 60), (None, 60), (True, 60), (30.5, 60)):
        assert calls_of(200, {"calls": [], "pollS": given})["poll_s"] == want
    assert calls_of(200, {"calls": []})["poll_s"] == 60


@pytest.mark.parametrize("status", [404, 401, 403])
def test_calls_404_401_403_are_no_calls_and_a_back_off(status):
    with pytest.raises(OfferError) as e:
        calls_of(status, {"error": "offers-off"})
    assert e.value.code == "calls_off"


def test_calls_a_429_and_a_5xx_are_refusals_that_are_not_a_back_off_of_ten_minutes():
    with pytest.raises(OfferError) as e:
        calls_of(429, {"error": "rate-limited"})
    assert e.value.code == "rate_limited"
    with pytest.raises(OfferError) as e:
        calls_of(503, b"")
    assert e.value.code == "unavailable"


# ---- the clock: the decision ---------------------------------------------------------------------------------------------
@pytest.fixture
def rig(tmp_path):
    r = Rig322(tmp_path)
    r.offers.calls_on = True
    r.ho.schedules[5] = schedule_rows()               # no schedule game: the calls are the only source
    r.ho.games[U1] = report(date=TODAY())
    r.ho.games[U2] = report(date=TODAY(), home=team_ref(21, "EV Andere", "AND"), away=team_ref(22, "EC Dritte", "DRI"))
    for u in (U1, U2, U3):
        r.offers.add_game(u, start_ms=now_ms() + 10 * MIN)
    yield r
    r.close()


def tick(rig):
    """One 10 s tick with the poll due."""
    rig.ho_offers.calls.next_at = 0.0
    return rig.discover()


def bodies(rig):
    return [json.loads(q["body"]) for q in rig.offers.posts()]


def test_one_call_offers_itself_at_once_with_the_names_from_hockey_online(rig):
    rig.teams("Heim", "", "Gast", "")                 # the board still has its default names
    rig.offers.set_calls(U1)
    st = tick(rig)
    assert st["phase"] == "offered" and st["offer"]["via"] == "call"
    assert (st["offer"]["home"], st["offer"]["guest"], st["offer"]["time"]) == ("EV Nordstadt", "EC Südhafen", "19:30")
    assert bodies(rig) == [{"v": 1, "gameUuid": U1}] and len(rig.offers.call_requests) == 1
    assert st["calls"] == []                          # held by the offer: not a pick as well
    assert rig.c.get("/api/state").json()["ho"]["ref"]["uuid"] == U1       # the read side follows the offer


def test_a_call_needs_no_schedule_and_no_team_match(rig):
    rig.teams("EV Fremd", "", "EC Anders", "")        # the board names two other teams, the schedule has no game
    rig.offers.set_calls(U2)
    assert tick(rig)["phase"] == "offered" and bodies(rig) == [{"v": 1, "gameUuid": U2}]


def test_two_calls_wait_for_one_tap_and_post_nothing(rig):
    rig.offers.set_calls(U1, U2)
    st = tick(rig)
    assert st["phase"] == "idle" and rig.offers.posts() == []
    assert {c["uuid"]: (c["home"], c["guest"], c["time"], c["field"]) for c in st["calls"]} == {
        U1: ("EV Nordstadt", "EC Südhafen", "19:30", None), U2: ("EV Andere", "EC Dritte", "19:30", None)}
    assert tick(rig)["phase"] == "idle" and rig.offers.posts() == []          # and stays so
    st = rig.post("/api/ho/offer/pick", {"uuid": U2})                          # the tap
    assert st["phase"] == "offered" and st["offer"]["via"] == "pick" and bodies(rig) == [{"v": 1, "gameUuid": U2}]


def test_a_board_that_is_not_fresh_gets_no_automatic_offer_but_a_pick(rig):
    rig.live()                                         # a period is running: the board is in use
    rig.offers.set_calls(U1)
    st = tick(rig)
    assert st["phase"] == "idle" and rig.offers.posts() == [] and [c["uuid"] for c in st["calls"]] == [U1]
    assert rig.post("/api/ho/offer/pick", {"uuid": U1})["phase"] == "offered"


def test_a_pick_of_a_game_that_is_no_call_is_refused(rig):
    rig.offers.set_calls(U1, U2)
    tick(rig)
    r = rig.c.post("/api/ho/offer/pick", json={"uuid": U3})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_candidate"


def test_a_closed_game_is_not_offered_again_by_itself(rig):
    rig.offers.set_calls(U1)
    assert tick(rig)["phase"] == "offered"
    rig.offers.decline()
    rig.wait_phase("refused")
    st = tick(rig)                                     # the scorekeeper still has the game open
    assert len(rig.offers.posts()) == 1 and st["calls"] == []
    assert tick(rig)["phase"] == "refused" and len(rig.offers.posts()) == 1


def test_dismiss_closes_the_calls_on_show(rig):
    rig.offers.set_calls(U1, U2)
    assert len(tick(rig)["calls"]) == 2
    st = rig.post("/api/ho/offer/dismiss")
    assert st["calls"] == [] and tick(rig)["calls"] == [] and rig.offers.posts() == []


def test_a_final_game_is_no_call(rig):
    rig.ho.games[U1] = report(state="final", date=TODAY())
    rig.offers.set_calls(U1)
    st = tick(rig)
    assert st["phase"] == "idle" and st["calls"] == [] and rig.offers.posts() == []


def test_names_that_cannot_be_read_still_offer_the_game(rig):
    del rig.ho.games[U1]                               # HockeyOnline's read route does not know the game
    rig.offers.set_calls(U1)
    st = tick(rig)
    assert st["phase"] == "offered" and bodies(rig) == [{"v": 1, "gameUuid": U1}] and st["offer"]["home"] == ""


# ---- the poll -------------------------------------------------------------------------------------------------------------
def test_pollS_is_honoured_and_a_loop_on_the_tick_never_polls_early(rig):
    rig.offers.poll_s = 120
    rig.offers.set_calls(U1, U2)
    tick(rig)
    for _ in range(5):
        rig.discover()                                 # more ticks: the answer said 120 s
    assert len(rig.offers.call_requests) == 1
    assert 100 < rig.ho_offers.calls.next_at - rig.ho_offers.mono() <= 120
    tick(rig)
    assert len(rig.offers.call_requests) == 2


@pytest.mark.parametrize("answer", [(404, {"error": "not-found"}), (404, {"error": "offers-off"}), (401, {"error": "unauthorized"}),
                                    (403, {"error": "forbidden"})])
def test_404_401_403_back_off_ten_minutes(rig, answer):
    rig.offers.set_calls(U1, U2)
    rig.offers.calls_fail_next = answer
    st = tick(rig)
    assert st["calls"] == [] and len(rig.offers.call_requests) == 1
    calls = rig.ho_offers.calls
    assert 590 < calls.off_until - rig.ho_offers.mono() <= 600
    tick(rig)
    tick(rig)
    assert len(rig.offers.call_requests) == 1          # tick() makes the poll due; the back-off holds anyway
    calls.off_until = 0.0                              # ten minutes later
    assert len(tick(rig)["calls"]) == 2 and len(rig.offers.call_requests) == 2


def test_an_older_host_without_the_route_is_a_quiet_404(rig):
    rig.offers.calls_on = False                        # today's host
    st = tick(rig)
    assert st["calls"] == [] and st["phase"] == "idle" and len(rig.offers.call_requests) == 1
    assert rig.offers.posts() == []


def test_no_poll_while_a_link_exists_and_none_for_a_device_that_is_not_enrolled(rig):
    rig.game(U1)                                       # the schedule's game offers itself, the scorekeeper accepts
    linked(rig)
    n = len(rig.offers.call_requests)
    rig.offers.set_calls(U2)
    tick(rig)
    tick(rig)
    assert len(rig.offers.call_requests) == n and rig.status()["calls"] == []


def test_a_device_that_is_not_enrolled_polls_nothing(rig):
    rig.config.set("ho_device", {})
    tick(rig)
    assert rig.offers.call_requests == []


# ---- more fields: one pick per field -------------------------------------------------------------------------------------
def test_with_more_fields_nothing_is_automatic_and_there_is_one_pick_per_field(rig):
    rig.offers.fields = True
    rig.fields(2)
    t0 = now_ms()
    rig.offers.calls = [{"gameUuid": U1, "field": "A", "seenAt": t0 - 5000}, {"gameUuid": U3, "field": "A", "seenAt": t0 - 1000},
                        {"gameUuid": U2, "field": "B", "seenAt": t0 - 2000}]
    st = tick(rig)
    assert rig.offers.posts() == []
    assert {c["uuid"]: c["field"] for c in st["calls"]} == {U3: "A", U2: "B"}      # the newest call of field A, then B
    st = rig.post("/api/ho/offer/pick", {"uuid": U2, "field": "B"})
    assert [b.get("field") for b in bodies(rig)] == ["B"] and {f["field"]: f["phase"] for f in st["fields"]}["B"] == "offered"
    assert [c["uuid"] for c in st["calls"]] == [U3]


# ---- the stale teams bug: the read link of a finished or an older game moves --------------------------------------------
def read_game(rig, uuid, **kw):
    rig.ho.games[uuid] = report(date=kw.pop("date", TODAY()), home=team_ref(21, "EV Andere", "AND"),
                                away=team_ref(22, "EC Dritte", "DRI"), **kw)
    assert rig.c.post("/api/ho/game", json={"ref": uuid}).status_code == 200


def board_names(rig):
    st = rig.c.get("/api/state").json()
    return st["ho"]["ref"]["uuid"], st["ho"]["teams"]["home"]["name"], st["ho"]["teams"]["guest"]["name"]


@pytest.mark.parametrize("old", [{"state": "final"}, {"date": "2026-01-02"}])
def test_the_read_link_of_a_final_or_an_older_game_moves_to_the_offered_game(rig, old):
    read_game(rig, U3, **old)
    assert board_names(rig) == (U3, "EV Andere", "EC Dritte")
    rig.offers.set_calls(U1)
    assert tick(rig)["phase"] == "offered"
    assert board_names(rig) == (U1, "EV Nordstadt", "EC Südhafen")                    # the board takes this game's teams
    assert rig.c.get("/api/state").json()["home"]["name"] == "EV Nordstadt"


def test_the_read_link_of_a_running_game_of_another_uuid_stays(rig):
    read_game(rig, U3, state="live")
    rig.offers.set_calls(U1)
    st = tick(rig)
    assert st["phase"] == "idle" and bodies(rig) == [] and [c["uuid"] for c in st["calls"]] == [U1]   # one tap (#402 AC3)
    assert board_names(rig) == (U3, "EV Andere", "EC Dritte")                        # the board stays on the running game


def test_a_board_in_use_is_never_overwritten_not_even_over_a_final_game(rig):
    read_game(rig, U3, state="final")
    rig.live()
    rig.offers.set_calls(U1)
    tick(rig)
    assert board_names(rig)[0] == U3 and rig.offers.posts() == []                    # not fresh: no auto offer either
    rig.post("/api/ho/offer/pick", {"uuid": U1})
    assert board_names(rig)[0] == U3                                                 # a pick links by force only when fresh


def test_the_tick_offer_of_the_venues_game_moves_a_stale_read_link_too(rig):
    rig.game(U1)
    rig.teams("Heim", "", "Gast", "")
    read_game(rig, U3, state="final")
    rig.ho_offers.calls.off_until = 10**9              # no calls at all: the schedule's tick alone
    assert rig.discover()["phase"] == "offered"
    assert board_names(rig)[0] == U1


def test_a_failing_calls_tick_never_skips_the_rest_of_discovery(rig, monkeypatch):
    def boom():
        raise OverflowError("cannot convert float infinity to integer")
    monkeypatch.setattr(rig.ho_offers, "_calls_tick", boom)
    seen = []
    real = rig.ho_offers.a.discover
    monkeypatch.setattr(rig.ho_offers.a, "discover", lambda **kw: seen.append(kw) or real(**kw))
    tick(rig)
    assert seen, "discovery of the venue and the schedule ran although the calls tick failed"
