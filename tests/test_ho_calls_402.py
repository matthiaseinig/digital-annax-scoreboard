"""#402: the automatic game offer (#385) never takes teams or a game unasked. One group of tests per acceptance criterion
(the ID is in the name). hockey-online is the local fake of tests/ho_offer_fakes.py, the read side the fake of
tests/ho_fakes.py, the relay the fake of tests/ho_relay_fakes.py. No network, fictional teams only."""
import datetime as dt
import json
import time

import pytest
from ho_relay_fakes import wait_for
from test_ho_calls_382 import bodies, board_names, calls_of, read_game, tick
from test_ho_connect_322 import Rig322
from test_ho_keep_link_399 import code_link, mode, park
from test_ho_offer import MIN, U1, U2, U3, now_ms, row

from stadionuhr.ho import venue as hovenue
from stadionuhr.ho.client import HoResp
from stadionuhr.horelay import offer as offer_mod
from stadionuhr.horelay import offer_fields
from tests.ho_fakes import FakeHo, report, schedule_rows, team_ref

TODAY = hovenue.today_berlin
OTHER = {"home": team_ref(21, "EV Andere", "AND"), "away": team_ref(22, "EC Dritte", "DRI")}


def day(delta: int) -> str:
    return (dt.date.fromisoformat(TODAY()) + dt.timedelta(days=delta)).isoformat()


def at_time(minutes: int, **kw) -> dict:
    """A report whose start is ``minutes`` from now (the fake's fixed 19:30 would depend on the time of the run)."""
    start = dt.datetime.now(hovenue.TZ) + dt.timedelta(minutes=minutes)
    out = report(date=start.date().isoformat(), **kw)
    out["header"]["time"] = start.strftime("%H:%M")
    return out


@pytest.fixture
def rig(tmp_path):
    r = Rig322(tmp_path)
    r.offers.calls_on = True
    r.ho.schedules[5] = schedule_rows()               # no schedule game: the calls are the only source
    r.ho.games[U1] = at_time(10)
    r.ho.games[U2] = at_time(12, **OTHER)
    for u in (U1, U2, U3):
        r.offers.add_game(u, start_ms=now_ms() + 10 * MIN)
    yield r
    r.close()


def default_names(rig):
    rig.teams("Heim", "", "Gast", "")


def names(rig):
    st = rig.c.get("/api/state").json()
    return st["home"]["name"], st["guest"]["name"]


def posted(rig):
    return [b["gameUuid"] for b in bodies(rig)]


def shown(rig):
    return [c["uuid"] for c in rig.status()["calls"]]


def set_clock(rig, *, wall=None, mono=None):
    """Another wall or monotonic time for the offers of every field and the calls."""
    objs = [rig.ho_offers, *rig.ho_offers.by_field.values()]
    for o in objs:
        if wall is not None:
            o.wall = wall
        if mono is not None:
            o.mono = mono
    if mono is not None:
        rig.ho_offers.calls.mono = mono


def during_read(monkeypatch, rig, uuid, act, *, nth=1):
    """``act()`` runs while the ``nth`` report read of ``uuid`` is on its way (the answer is made before it)."""
    real, seen = FakeHo.__call__, []

    def call(self, url, headers=None, max_bytes=0):
        out = real(self, url, headers, max_bytes)
        if url.endswith(f"/games/{uuid}"):
            seen.append(url)
            if len(seen) == nth:
                act()
        return out
    monkeypatch.setattr(FakeHo, "__call__", call)
    return seen


# ---- AC1: only a final game or a game of a past day is stale; typed names stay ------------------------------------------
@pytest.mark.parametrize("restart", [False, True])
def test_ac1_402_a_linked_game_of_tomorrow_keeps_its_link_and_teams(rig, restart):
    read_game(rig, U3, date=day(1))                                     # the operator prepares tomorrow's game
    rig.game(U1)                                                        # one game at the venue now
    if restart:
        rig.restart()
    for _ in range(3):
        rig.discover()
    assert board_names(rig) == (U3, "EV Andere", "EC Dritte") and names(rig) == ("EV Andere", "EC Dritte")


@pytest.mark.parametrize("old", [{"state": "final"}, {"date": "2026-01-02"}])
@pytest.mark.parametrize("typed", [("EV Getippt", "EC Handschrift"), ("EV Andere", "EC Handschrift")])
def test_ac1_402_names_typed_over_a_stale_link_stay(rig, old, typed):
    read_game(rig, U3, **old)
    rig.teams(typed[0], "", typed[1], "")
    rig.offers.set_calls(U1)
    tick(rig)
    assert names(rig) == typed and board_names(rig)[0] == U3


def test_ac1_402_a_past_date_is_not_trusted_while_the_clock_is_not_synchronised(rig):
    """The clock runs two days ahead before the sync: today's game looks like a past one and must stay."""
    read_game(rig, U3)
    rig.sync["ok"] = False
    real, hovenue_today = hovenue.today_berlin, day(2)
    hovenue.today_berlin = lambda: hovenue_today
    try:
        assert rig.app.state.ho_offers.a._link_read(U1, background=True) is False
    finally:
        hovenue.today_berlin = real
    assert board_names(rig)[0] == U3


def test_ac1_402_a_stale_link_with_the_library_clubs_name_on_the_board_still_moves(rig):
    """The side shows the library club's name, not hockey-online's: the link put it there, nobody typed it."""
    rig.teams("EV Andere Stadt", "21", "EC Dritte", "22")               # the club 21 is known by another name
    read_game(rig, U3, state="final")
    assert names(rig) == ("EV Andere Stadt", "EC Dritte")
    rig.offers.set_calls(U1)
    tick(rig)
    assert board_names(rig)[0] == U1 and names(rig) == ("EV Nordstadt", "EC Südhafen")


@pytest.mark.parametrize("swapped", [False, True])
def test_ac1_402_a_triggers_strong_match_never_swaps_the_typed_sides(rig, swapped):
    rig.game(U1)
    typed = ("EC Südhafen", "EV Nordstadt") if swapped else ("EV Nordstadt", "EC Südhafen")
    rig.teams(typed[0], "", typed[1], "")
    assert rig.check("pregame")["phase"] == "offered"
    assert names(rig) == typed and rig.c.get("/api/state").json()["ho"]["linked"] is not swapped


# ---- AC2: the board is checked again right before the link is applied ----------------------------------------------------
CHANGES = {
    "clock": lambda r: r.live(),
    "score": lambda r: (r.post("/api/pregame/begin", {"override": True}), r.post("/api/score", {"team": "home", "delta": 1})),
    "penalty": lambda r: (r.post("/api/pregame/begin", {"override": True}),
                          r.post("/api/penalty/add", {"team": "home", "minutes": 2, "number": 7})),
    "name": lambda r: r.teams("EV Getippt", "", "Gast", ""),
}


@pytest.mark.parametrize("via", ["tick", "pick"])
@pytest.mark.parametrize("change", list(CHANGES))
def test_ac2_402_a_change_during_the_read_applies_nothing(rig, monkeypatch, change, via):
    default_names(rig)
    rig.offers.set_calls(*((U1,) if via == "tick" else (U1, U2)))
    if via == "pick":
        tick(rig)
    seen = during_read(monkeypatch, rig, U1, lambda: CHANGES[change](rig), nth=2 if via == "tick" else 1)
    if via == "tick":
        tick(rig)                                                       # 1st read: the call's names, 2nd: the link
    else:
        rig.post("/api/ho/offer/pick", {"uuid": U1})
    assert len(seen) == (2 if via == "tick" else 1)                     # the change came during the link's read
    assert rig.c.get("/api/state").json()["ho"]["linked"] is False
    assert names(rig) == (("EV Getippt", "Gast") if change == "name" else ("Heim", "Gast"))
    assert (rig.config.get("ho_offer") or {}).get("read") is None               # and the offers do not count it as theirs


def test_ac2_402_a_game_the_operator_unlinks_or_a_new_game_during_the_read_applies_nothing(rig, monkeypatch):
    read_game(rig, U3, state="final")
    rig.offers.set_calls(U1)
    during_read(monkeypatch, rig, U1, lambda: rig.c.delete("/api/ho/game"), nth=2)
    tick(rig)
    assert rig.c.get("/api/state").json()["ho"]["linked"] is False


def test_ac2_402_an_unchanged_board_still_takes_the_game(rig, monkeypatch):
    default_names(rig)
    rig.offers.set_calls(U1)
    seen = during_read(monkeypatch, rig, U1, lambda: None, nth=2)
    tick(rig)
    assert len(seen) == 2 and board_names(rig)[0] == U1 and names(rig) == ("EV Nordstadt", "EC Südhafen")


# ---- AC3: a call is posted by itself only when it cannot be the wrong game -----------------------------------------------
@pytest.mark.parametrize("linked", [{"date": None}, {"date": None, "state": "live"}, {"date": 1}])
def test_ac3_402_another_linked_game_that_is_not_stale_waits_for_one_tap(rig, linked):
    kw = dict(linked)
    kw["date"] = day(kw["date"] or 0)
    read_game(rig, U3, **kw)
    rig.offers.set_calls(U1)
    st = tick(rig)
    assert posted(rig) == [] and st["phase"] == "idle" and shown(rig) == [U1]
    assert rig.post("/api/ho/offer/pick", {"uuid": U1})["phase"] == "offered"      # the tap


def test_ac3_402_a_call_for_the_linked_game_itself_is_offered(rig):
    read_game(rig, U1)
    rig.offers.set_calls(U1)
    assert tick(rig)["phase"] == "offered" and posted(rig) == [U1]


@pytest.mark.parametrize("field,auto", [(None, True), ("A", True), ("B", False), ("C", False)])
def test_ac3_402_a_call_that_names_another_field_waits_on_a_one_field_clock(rig, field, auto):
    rig.offers.set_calls(U1, field=field)
    tick(rig)
    assert posted(rig) == ([U1] if auto else []) and shown(rig) == ([] if auto else [U1])


def test_ac3_402_an_open_spiel_suchen_list_stays_open(rig):
    rig.ho.schedules[5] = schedule_rows(row(U2, home=("EV Andere", 21), away=("EC Dritte", 22)),
                                        row(U3, minutes=15, home=("EV X", 51), away=("EC Y", 52)))
    st = rig.check("search")
    assert st["phase"] == "choose"
    rig.offers.set_calls(U1)
    st = tick(rig)
    assert posted(rig) == [] and st["phase"] == "choose" and {c["uuid"] for c in st["candidates"]} == {U2, U3}
    real = rig.ho_offers.mono                                           # the list's time is over: the call goes out
    set_clock(rig, mono=lambda: real() + offer_mod.MANUAL_HOLD_S + 1)
    assert tick(rig)["phase"] == "offered" and posted(rig) == [U1]


def test_ac3_402_an_answer_with_an_unreadable_row_never_counts_as_exactly_one_call(rig):
    rig.offers.calls = [{"gameUuid": U1, "field": None, "seenAt": now_ms()}, {"gameUuid": U2, "field": "Z", "seenAt": now_ms()}]
    tick(rig)
    assert posted(rig) == [] and shown(rig) == [U1]


# ---- AC4: an old call is ignored, a played game is not offered by itself again ------------------------------------------
def test_ac4_402_a_call_older_than_ten_minutes_is_ignored(rig):
    rig.offers.set_calls(U1, seen_ms=now_ms() - 11 * MIN)
    st = tick(rig)
    assert posted(rig) == [] and st["calls"] == []
    assert rig.c.post("/api/ho/offer/pick", json={"uuid": U1}).status_code == 409


def test_ac4_402_an_old_call_does_not_stop_the_one_fresh_call(rig):
    rig.offers.calls = [{"gameUuid": U2, "field": None, "seenAt": now_ms() - 11 * MIN},
                        {"gameUuid": U1, "field": None, "seenAt": now_ms() - 9 * MIN}]
    assert tick(rig)["phase"] == "offered" and posted(rig) == [U1]


@pytest.mark.parametrize("synced,off_min", [(False, -60), (False, 60), (False, 0), (True, -60)])
def test_ac4_402_a_clock_that_cannot_judge_the_age_waits_for_one_tap_and_never_hides_the_call(rig, synced, off_min):
    """Not synchronised (an hour behind, ahead, or right by luck), or a call from the future: one tap."""
    rig.sync["ok"] = synced
    set_clock(rig, wall=lambda: time.time() + off_min * 60)
    rig.offers.set_calls(U1)
    tick(rig)
    assert posted(rig) == [] and shown(rig) == [U1]
    rig.sync["ok"] = True                                               # the sync came: the call goes out by itself
    set_clock(rig, wall=time.time)
    assert tick(rig)["phase"] == "offered"


def play_by_code(rig):
    """The operator pairs by a code and unpairs, then "Neues Spiel"."""
    assert rig.pair_by_code().status_code == 200
    rig.discover()
    assert rig.c.post("/api/ho/relay/unpair").status_code == 200
    wait_for(lambda: rig.link() is None, what="the code link to end")
    assert rig.c.post("/api/reset").status_code == 200
    rig.app.state.ho_relay.base = rig.offers.base


@pytest.mark.parametrize("state", ["live", "scheduled"])
@pytest.mark.parametrize("read", [True, False])
@pytest.mark.parametrize("restart", [False, True])
def test_ac4_402_a_game_paired_by_code_and_unpaired_is_not_offered_again(rig, state, read, restart):
    """With the read link the clock knows the game; without it no one told the clock which game the code was for."""
    default_names(rig)
    rig.ho.games[U1] = at_time(-60 if state == "live" else 10, state=state)
    if read:
        assert rig.c.post("/api/ho/game", json={"ref": U1}).status_code == 200
    play_by_code(rig)
    if restart:
        rig.restart()
    rig.offers.set_calls(U1)                                            # the scorekeeper still has it open
    for _ in range(3):
        tick(rig)
    assert posted(rig) == [] and shown(rig) == [U1]                     # one tap offers it again
    rig.post("/api/ho/offer/pick", {"uuid": U1})
    assert posted(rig) == [U1]


def test_ac4_402_the_next_game_after_a_code_game_is_still_offered_by_itself(rig):
    play_by_code(rig)
    rig.offers.set_calls(U1)                                            # the old game, still open at first
    tick(rig)
    rig.offers.set_calls(U2)                                            # then the scorekeeper opens the next one
    assert tick(rig)["phase"] == "offered" and posted(rig) == [U2]


@pytest.mark.parametrize("report_,auto", [({"minutes": -60, "state": "live"}, False), ({"minutes": -20}, False),
                                          (None, False), ({"minutes": 20}, True)])
def test_ac4_402_after_a_code_nobody_named_a_game_that_had_started_waits_for_one_tap(rig, report_, auto):
    """The scorekeeper opens the game only later, so the first answer after the link did not have it: live, started, or a
    report that cannot be read may be the old game; one that starts later is not."""
    if report_ is None:
        del rig.ho.games[U1]
    else:
        rig.ho.games[U1] = at_time(report_["minutes"], state=report_.get("state", "scheduled"))
    play_by_code(rig)
    rig.offers.set_calls()
    tick(rig)                                                           # the first answer: nobody has a game open
    rig.offers.set_calls(U1)
    tick(rig)
    assert posted(rig) == ([U1] if auto else []) and shown(rig) == ([] if auto else [U1])


def test_402_a_freshly_booted_clock_offers_the_one_call(rig):
    """Monotonic time is small after a boot: no timer that starts at 0 may hold the first call back."""
    t0 = time.monotonic()
    set_clock(rig, mono=lambda: 5.0 + time.monotonic() - t0)
    rig.offers.set_calls(U1)
    assert rig.discover()["phase"] == "offered" and posted(rig) == [U1]


def test_ac4_402_the_venues_played_game_is_not_offered_by_itself_either(rig):
    """The schedule's own discovery (no calls at all): the game the code was for is still on the board and the schedule."""
    rig.game(U1)
    rig.offers.calls_on = False
    rig.discover()                                                      # offered by itself; the operator uses a code
    play_by_code(rig)
    n = len(rig.offers.posts())
    for _ in range(3):
        rig.discover()
    assert len(rig.offers.posts()) == n and [c["uuid"] for c in rig.status()["candidates"]] == [U1]


def test_ac4_402_the_game_the_relay_names_is_the_played_one(rig):
    """A tk.v3 host names its game: only that one needs a tap, another live game is offered as always."""
    off = rig.ho_offers
    off._link_game = lambda: U1
    play_by_code(rig)
    off._link_game = lambda: None
    assert {u: v["why"] for u, v in off.a._closed.items()} == {U1: "played"}
    rig.ho.games[U2] = at_time(-5, state="live", **OTHER)
    rig.offers.set_calls(U2)
    assert tick(rig)["phase"] == "offered" and posted(rig) == [U2]


def test_ac4_402_the_record_of_a_played_game_passes_the_backups_check(rig):
    from stadionuhr.backup import _config_model
    play_by_code(rig)
    rec = rig.config.get("ho_offer")
    assert rec["closed"] and _config_model().model_validate({"ho_offer": rec})


def test_ac2_413_a_clock_that_is_not_enrolled_writes_nothing_for_offers(rig, monkeypatch):
    """A code link whose game nobody names, ticked for an hour (the note is due every 5 minutes): no write to the card."""
    rig.config.delete("ho_device")
    writes, real = [], rig.config.set
    monkeypatch.setattr(rig.config, "set", lambda key, value: (writes.append(key), real(key, value))[1])
    assert rig.pair_by_code().status_code == 200
    t = {"s": 1000.0}
    set_clock(rig, mono=lambda: t["s"])
    for _ in range(12):
        t["s"] += 301.0
        rig.discover()
    assert rig.link() is not None and "ho_offer" not in writes


# ---- AC5: a refused call does not stop the board's own game --------------------------------------------------------------
@pytest.mark.parametrize("venue", ["Eishalle Woanders"])
def test_ac5_402_a_call_refused_at_the_post_lets_the_boards_game_be_offered(rig, venue):
    rig.game(U1)                                                        # the board's teams match U1
    rig.offers.add_game(U2, venue=venue, start_ms=now_ms() + 10 * MIN)
    rig.offers.set_calls(U2)
    st = tick(rig)
    assert posted(rig) == [U2, U1] and st["phase"] == "offered" and st["offer"]["uuid"] == U1


def test_ac5_402_a_declined_call_lets_the_boards_game_be_offered(rig):
    rig.offers.set_calls(U2)
    assert tick(rig)["phase"] == "offered"
    rig.offers.decline()
    rig.wait_phase("refused")
    assert tick(rig)["phase"] == "refused"                              # nothing else to offer: the card stays
    rig.game(U1)
    rig.ho_offers._last_forced = -1e9
    real = rig.ho_offers.a._games
    rig.ho_offers.a._games = lambda max_age=None: real(max_age=0.0)     # the schedule's cache is over
    st = tick(rig)
    assert posted(rig) == [U2, U1] and st["phase"] == "offered" and st["offer"]["uuid"] == U1


def test_ac5_402_abbrechen_on_the_refusal_closes_no_other_game(rig):
    """A refused call with two games at the venue: the card is about the call only."""
    rig.ho.schedules[5] = schedule_rows(row(U1, home=("EV X", 51), away=("EC Y", 52)),
                                        row(U3, minutes=12, home=("EV Z", 53), away=("EC Q", 54)))
    rig.offers.add_game(U2, venue="Eishalle Woanders", start_ms=now_ms() + 10 * MIN)
    rig.offers.set_calls(U2)
    assert tick(rig)["phase"] == "refused"
    rig.post("/api/ho/offer/dismiss")
    assert not {U1, U3} & set(rig.ho_offers.a._closed)


def test_ac5_402_a_pick_the_operator_made_keeps_its_refusal_on_show(rig):
    rig.offers.add_game(U2, venue="Eishalle Woanders", start_ms=now_ms() + 10 * MIN)
    rig.offers.set_calls(U1, U2)
    tick(rig)
    rig.post("/api/ho/offer/pick", {"uuid": U2})
    rig.game(U1)
    assert rig.discover()["phase"] == "refused" and posted(rig) == [U2]


# ---- AC6: a dismissed game stays dismissed -------------------------------------------------------------------------------
@pytest.mark.parametrize("behind_h", [1, 24 * 5])
def test_ac6_402_a_dismissed_game_stays_dismissed_after_a_restart_with_the_clock_behind(rig, monkeypatch, behind_h):
    rig.offers.set_calls(U1, U2)
    tick(rig)
    rig.post("/api/ho/offer/dismiss")
    rig.sync["ok"] = False
    kw = offer_fields.HoOfferFields.__init__.__kwdefaults__             # the wall clock the app is made with
    monkeypatch.setitem(kw, "wall", lambda: time.time() - behind_h * 3600)
    rig.restart()
    monkeypatch.undo()
    set_clock(rig, wall=time.time)
    assert {U1, U2} <= set(rig.ho_offers.a._closed)
    rig.sync["ok"] = True
    rig.offers.set_calls(U1)
    tick(rig)
    assert posted(rig) == [] and shown(rig) == []


def keeper(tmp_path, *, wall, synced):
    """One HoOffers on the config of ``tmp_path`` at a wall time."""
    from types import SimpleNamespace

    from stadionuhr.config import Config
    from stadionuhr.horelay.offer import HoOffers, LocalTeam
    none = LocalTeam("")
    return HoOffers(SimpleNamespace(enrolled=True), SimpleNamespace(paired=False, link=lambda: None), games=list,
                    teams=lambda: (none, none), synced=lambda: synced, config=Config(tmp_path), wall=lambda: wall)


@pytest.mark.parametrize("first_off_h", [-24 * 10, 24 * 10])
def test_ac6_402_a_game_dismissed_before_the_time_sync_stays_dismissed_after_it(tmp_path, first_off_h):
    """Dismissed with the clock ten days off and not synchronised, then a restart with the right time: the two days
    count from the sync."""
    t = 1_800_000_000.0
    a = keeper(tmp_path, wall=t + first_off_h * 3600, synced=False)
    a._close(U1, "dismissed")
    a._save()
    b = keeper(tmp_path, wall=t, synced=True)
    assert U1 in b._closed
    b._save()
    assert U1 in keeper(tmp_path, wall=t + 47 * 3600, synced=True)._closed
    assert U1 not in keeper(tmp_path, wall=t + 49 * 3600, synced=True)._closed      # and it is forgotten after two days


def test_ac6_402_a_clock_ahead_and_not_synchronised_forgets_nothing(tmp_path):
    t = 1_800_000_000.0
    a = keeper(tmp_path, wall=t, synced=True)
    a._close(U1, "dismissed")
    a._save()
    b = keeper(tmp_path, wall=t + 10 * 86400, synced=False)
    b._close(U2, "dismissed")
    b._save()
    assert {U1, U2} <= set(keeper(tmp_path, wall=t + 60, synced=True)._closed)


# ---- AC7: malformed numbers, and the report reads of the calls -----------------------------------------------------------
BAD_NUMBERS = [b"9" * 400, b"-" + b"9" * 400, b"1e999", b"-1e999", b"NaN", b"Infinity", b"-5", b"true", b'"now"', b"[]"]


@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_ac7_402_a_malformed_seenAt_is_no_calls_and_backs_off(rig, bad):
    raw = b'{"calls":[{"gameUuid":"%s","field":null,"seenAt":%s},{"gameUuid":"%s","field":null,"seenAt":%d}],"pollS":20}' % (
        U2.encode(), bad, U1.encode(), now_ms())
    assert calls_of(200, raw)["calls"] == []
    calls = rig.ho_offers.calls
    rig.offers.set_calls(U1, U2)
    tick(rig)
    assert len(shown(rig)) == 2
    calls.client.device.send = _canned(calls.client.device.send, raw)
    tick(rig)
    assert shown(rig) == [] and posted(rig) == [] and calls.next_at - rig.ho_offers.mono() > 50


@pytest.mark.parametrize("bad", [b"9" * 400, b"1e999", b"NaN", b"true", b'"x"'])
def test_ac7_402_a_malformed_pollS_is_no_calls_and_the_default_wait(bad):
    out = calls_of(200, b'{"calls":[{"gameUuid":"%s","field":null,"seenAt":5}],"pollS":%s}' % (U1.encode(), bad))
    assert out == {"calls": [], "poll_s": 60}


def test_ac7_402_an_unexpected_error_in_the_poll_backs_off_too(rig, monkeypatch):
    calls = rig.ho_offers.calls

    def boom():
        raise OverflowError("int too large to convert to float")
    monkeypatch.setattr(calls.client, "calls", boom)
    tick(rig)
    assert calls.next_at - rig.ho_offers.mono() > 50


def _canned(real, raw):
    from types import SimpleNamespace

    def send(method, url, body, headers, timeout):
        if url.endswith("/devices/self/calls"):
            return SimpleNamespace(status=200, body=raw, headers={})
        return real(method, url, body, headers, timeout)
    return send


@pytest.mark.parametrize("answer", [HoResp(503, None, None, b""), HoResp(429, None, 60.0, b""), "timeout"])
def test_ac7_402_an_error_on_a_calls_report_does_not_block_the_linked_games_report(rig, answer):
    read_game(rig, U3, state="live")
    rig.offers.set_calls(U1)
    rig.ho.fail = [answer]                                              # the next read: the call's report
    tick(rig)
    assert rig.ho.fail == [] and rig.ho.count(f"/games/{U1}") == 1
    n = rig.ho.count(f"/games/{U3}")
    assert rig.c.post("/api/ho/refresh").status_code == 200             # the linked game is read at once
    assert rig.ho.count(f"/games/{U3}") == n + 1


def test_402_the_calls_status_stays_json(rig):
    rig.offers.set_calls(U1, U2)
    json.dumps(tick(rig))


# ---- with the parked links of #399 ----------------------------------------------------------------------------------------
def test_ac4_402_the_next_game_read_under_a_parked_code_link_does_not_count_as_played(rig):
    """The scoresheet of the code's game is final and gone, the operator reads the next game already: that game was not
    played. Over the parked link it waits for one tap; once the link is gone it is offered by itself."""
    link = code_link(rig)
    rig.discover()                                                      # the link is noted, nobody names its game
    park(rig, link)
    rig.ho.games[U2] = at_time(20, **OTHER)
    assert rig.c.post("/api/ho/game", json={"ref": U2}).status_code == 200
    rig.offers.set_calls(U2)
    tick(rig)
    assert posted(rig) == [] and shown(rig) == [U2] and U2 not in rig.ho_offers.a._closed
    assert rig.c.post("/api/ho/relay/unpair").status_code == 200
    wait_for(lambda: rig.link() is None, what="the parked link to end")
    rig.offers.set_calls()
    tick(rig)                                                           # the first answer without the link
    rig.offers.set_calls(U2)
    assert tick(rig)["phase"] == "offered" and posted(rig) == [U2]


def test_ac4_402_the_second_game_of_a_kept_code_link_counts_as_played_too(rig):
    """U1 was named by the read side; the next scoresheet takes the link over and the board reads U2."""
    assert rig.c.post("/api/ho/game", json={"ref": U1}).status_code == 200
    link = code_link(rig)
    rig.discover()
    assert rig.ho_offers.a._closed[U1]["why"] == "played"
    park(rig, link)
    assert rig.c.post("/api/reset").status_code == 200
    rig.relay.host_here(True, link)
    mode(rig, link, "pregame")
    assert rig.ho_offers.a.relay.outbox.get("game") > 0
    rig.discover()                                                      # nobody names the second game yet
    assert offer_mod.UNNAMED in rig.ho_offers.a._closed
    assert rig.c.post("/api/ho/game", json={"ref": U2}).status_code == 200
    rig.discover()
    closed = rig.ho_offers.a._closed
    assert closed[U2]["why"] == "played" and offer_mod.UNNAMED not in closed
