"""Issue #399 with the offers (#196, #322) and the calls (#382): over a parked link (the scoresheet is final and gone, maybe
kept for the next one) nothing is offered by itself and nothing replaces it unasked; the operator's tap offers a game and the
scorekeeper's accept replaces the link. An offer-made link whose scoresheet is final follows its scoresheets from then on.
The rig is the one of tests/test_ho_connect_322.py; the link itself: tests/test_horelay_keep_link_399.py."""
import pytest
from ho_relay_fakes import wait_for
from test_ho_calls_382 import tick
from test_ho_connect_322 import Rig322
from test_ho_offer import MIN, U1, U2, linked, now_ms, row

from stadionuhr.ho import venue as hovenue
from tests.ho_fakes import report, schedule_rows, team_ref


@pytest.fixture
def rig(tmp_path):
    r = Rig322(tmp_path)
    r.offers.calls_on = True
    yield r
    r.close()


def relay_of(rig, field="A"):
    return rig.app.state.ho_relay if field == "A" else rig.ho_offers.by_field[field].relay


def mode(rig, link, value):
    rig.relay.host_mode(value, link)
    wait_for(lambda: relay_of(rig).outbox.get("host_mode") == value, what=f"host {value}")


def park(rig, link):
    mode(rig, link, "final")
    rig.relay.host_here(False, link)
    wait_for(lambda: relay_of(rig).parked, what="parked")


def code_link(rig):
    assert rig.pair_by_code().status_code == 200
    wait_for(lambda: relay_of(rig).status()["state"] == "online", what="online")
    rig.app.state.ho_relay.base = rig.offers.base        # one hockey-online for both (pair_by_code moved it), once online
    return rig.link()["link_id"]


def next_game(rig):
    """U2 is the venue's one game now: what a free clock would offer by itself."""
    rig.ho.games[U2] = report(date=hovenue.today_berlin(), home=team_ref(21, "EV Andere", "AND"),
                              away=team_ref(22, "EC Dritte", "DRI"))
    rig.ho.schedules[5] = schedule_rows(row(U2, home=("EV Andere", 21), away=("EC Dritte", 22)))
    rig.offers.add_game(U2, start_ms=now_ms() + 10 * MIN)
    rig.teams("EV Andere", "21", "EC Dritte", "22")


def kept(rig, link):
    rec = rig.link()
    return rec is not None and rec["link_id"] == link and not rec.get("ending") and link in rig.relay.rooms


# ---- AC1, AC4: nothing replaces a parked link unasked, one tap does ------------------------------------------------------
def test_ac1_over_a_parked_link_no_trigger_tick_or_call_offers_by_itself(rig):
    link = code_link(rig)
    park(rig, link)
    next_game(rig)
    rig.offers.set_calls(U2)
    for st in (rig.check("pregame"), rig.check("eisplan"), rig.check("mode"), tick(rig), tick(rig)):
        assert st["phase"] == "propose" and [c["uuid"] for c in st["candidates"]] == [U2]
    rig.ho.schedules[5] = schedule_rows()                     # and the one call alone, on a fresh board
    rig.ho_offers.dismiss()
    with rig.ho_offers._shared.mu:
        rig.ho_offers._shared.closed.clear()
    tick(rig)
    assert [c["uuid"] for c in rig.status()["calls"]] == [U2]
    assert rig.offers.posts() == [] and kept(rig, link)


@pytest.mark.parametrize("way", ["candidate", "call", "connect"])
def test_ac4_one_tap_and_the_accept_replace_a_parked_link(rig, way):
    link = code_link(rig)
    park(rig, link)
    next_game(rig)
    if way == "call":
        rig.ho.schedules[5] = schedule_rows()
        rig.offers.set_calls(U2)
    tick(rig)
    st = rig.post("/api/ho/offer/connect") if way == "connect" else rig.post("/api/ho/offer/pick", {"uuid": U2})
    assert st["phase"] == "offered" and kept(rig, link)       # offered is not accepted: the parked link stays
    new = rig.offers.accept()
    wait_for(lambda: kept(rig, new), what="the offer link")
    assert link not in rig.relay.rooms                        # ended at the relay, its browser knows
    rig.wait_phase("linked")
    assert rig.status()["linked"]["home"] == "EV Andere"


def test_ac4_an_offer_is_withdrawn_when_the_next_scoresheet_takes_the_parked_link_over(rig):
    link = code_link(rig)
    park(rig, link)
    next_game(rig)
    tick(rig)
    assert rig.post("/api/ho/offer/pick", {"uuid": U2})["phase"] == "offered"
    rig.relay.host_here(True, link)
    mode(rig, link, "pregame")
    wait_for(lambda: rig.offers.last()["state"] == "withdrawn", what="the withdraw")
    assert kept(rig, link) and tick(rig)["phase"] == "idle" and len(rig.offers.posts()) == 1


def test_ac4_a_new_game_before_the_collect_keeps_the_parked_link(rig):
    link = code_link(rig)
    park(rig, link)
    next_game(rig)
    tick(rig)
    rig.post("/api/ho/offer/pick", {"uuid": U2})
    ho = rig.ho_offers.a
    get = ho.client.get

    def late(offer_id):
        out = get(offer_id)
        if out.get("link") is not None:
            ho.on_new_game()                                  # the reset lands while the link is on its way back
        return out
    with ho._act:                                             # no poll in flight that was sent with the real get (#459)
        ho.client.get = late
        new = rig.offers.accept()
    wait_for(lambda: rig.offers.last().get("collected_at"), what="the collect")
    wait_for(lambda: new not in rig.relay.rooms, what="the new link ended")
    assert kept(rig, link)


def test_ac4_with_more_fields_a_parked_field_is_free_for_one_tap(rig):
    rig.offers.fields = True
    rig.fields(2)
    link = code_link(rig)
    park(rig, link)
    next_game(rig)
    st = tick(rig)
    assert st["free"] == ["A", "B"] and [c["uuid"] for c in st["candidates"]] == [U2] and rig.offers.posts() == []
    rig.post("/api/ho/offer/pick", {"uuid": U2, "field": "A"})
    new = rig.offers.accept()
    wait_for(lambda: kept(rig, new), what="the offer link on A")
    assert link not in rig.relay.rooms


# ---- AC2: an offer-made link whose scoresheet is final follows its scoresheets -----------------------------------------------
@pytest.mark.parametrize("state", ["parked", "taken-over"])
@pytest.mark.parametrize("how", ["reset", "eisplan", "mode"])
def test_ac2_a_new_game_on_the_board_keeps_an_offer_link_whose_scoresheet_is_final(rig, state, how):
    link = linked(rig)
    park(rig, link)
    if state == "taken-over":
        rig.relay.host_here(True, link)
        mode(rig, link, "pregame")
    if how == "reset":
        assert rig.c.post("/api/reset").status_code == 200
    next_game(rig)
    if how != "reset":
        rig.check(how)
    for _ in range(3):
        st = tick(rig)
    assert kept(rig, link) and len(rig.offers.posts()) == 1 and st["linked"] is None
    rig.restart()                                             # the mark of the old offer is gone for good
    wait_for(lambda: relay_of(rig).status()["state"] == "online", what="online again")
    assert rig.c.post("/api/reset").status_code == 200
    rig.check("mode")
    assert kept(rig, link) and len(rig.offers.posts()) == 1


@pytest.mark.parametrize("state", ["pregame", "live"])
def test_ac2_an_offer_link_whose_scoresheet_is_not_final_still_ends_with_its_game(rig, state):
    """Not signed yet: the new game must not write into the old scoresheet (as in v1.9.6, protocol 9.11.7)."""
    link = linked(rig)
    mode(rig, link, state)
    assert rig.c.post("/api/reset").status_code == 200
    wait_for(lambda: rig.link() is None and link not in rig.relay.rooms, what="the offer link ends (D151)")
