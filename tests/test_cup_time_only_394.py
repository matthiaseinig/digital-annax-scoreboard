"""#394, owner 2026-12-21: a U11 slot of the Celtics Cup is time only. On the wire, against the strict local fake relay: whatever link is
on, nothing of the slot reaches a scoresheet; the link stays, and the next U13, U15 or U20 game uses it as always."""
import json
import time

import pytest
from ho_cup_day import Day
from ho_relay_fakes import wait_for
from test_horelay_practice_441 import QUIET_S, about_the_game, fake, linked, site  # noqa: F401 - the fixtures
from test_horelay_restart_anchor import synced
from test_horelay_resume_number_433 import goal, resume, rising, rows


def load(site, slot):       # noqa: F811
    s = site.ok("/api/cup/load", {"slot": slot})
    assert s["cup"]["slot"] == slot
    return s


def play(site, *, whole=False):     # noqa: F811
    """The clock runs, stops, is set, and (``whole``) the period and the game end."""
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    site.ok("/api/clock", {"display": "05:00"})
    if whole:
        site.ok("/api/clock/start")
        site.ok("/api/clock/stop")
        site.ok("/api/period/end")


def sent(fake, lid):        # noqa: F811
    return len(about_the_game(fake, lid))


def gs(fake, lid, since=0):     # noqa: F811
    return [m["anchor"]["gsMs"] for m in about_the_game(fake, lid)[since:] if m["t"] == "anchor"]


def u20_the_evening_before(site, fake, state="final"):      # noqa: F811
    lid = linked(site, "A")["A"]
    load(site, "u20-g1")
    fake.host_mode("live", lid)
    play(site)
    goal(site)
    site.ok("/api/period/end")
    wait_for(lambda: [t for t, _ in rows(fake, lid)] == ["period.start", "goal.mark", "period.end"], what="the U20 game")
    fake.host_mode(state, lid)
    time.sleep(QUIET_S)
    return lid


def test_394_a_u15_sheet_opened_during_a_u11_slot_gets_the_u15_game_only(site, fake):      # noqa: F811
    lid = u20_the_evening_before(site, fake)
    before = sent(fake, lid)
    load(site, "u11-g1")
    play(site)
    fake.host_mode("pregame", lid)                                  # the U15 scoresheet takes the kept link over
    time.sleep(QUIET_S)
    site.ok("/api/clock/start")
    fake.drop_pi(lid)                                               # and the network goes for a moment
    wait_for(lambda: fake.room(lid).connects == 2, what="the reconnect")
    synced(site, "A")
    site.ok("/api/clock/stop")
    site.ok("/api/period/end")
    time.sleep(QUIET_S)
    assert about_the_game(fake, lid)[before:] == []
    assert site.fields.relay("A").status()["state"] == "online" and not site.fields.relay("A").status().get("apart")
    load(site, "u15-g1")
    fake.host_mode("live", lid)
    play(site)
    goal(site)
    wait_for(lambda: gs(fake, lid, before)[-1:] == [300_000], what="the clock of the U15 game")
    wait_for(lambda: len(rows(fake, lid)) == 5, what="its entries")
    site.ok("/api/period/end")
    wait_for(lambda: len(rows(fake, lid)) == 6, what="its end")
    time.sleep(QUIET_S)
    assert [t for t, _ in rows(fake, lid)][3:] == ["period.start", "goal.mark", "period.end"]
    if fake.takes_game:
        numbers = {n for _, n in rows(fake, lid)[3:]}
        assert len(numbers) == 1 and numbers.isdisjoint(n for _, n in rows(fake, lid)[:3])
    rising(fake, lid)
    assert not [m for m in fake.room(lid).pi_sent if m["t"] in ("resend", "nack")]


def test_394_a_link_made_during_a_u11_slot_gets_nothing_of_it(site, fake):     # noqa: F811
    load(site, "u11-g1")
    play(site)
    lid = linked(site, "A")["A"]
    fake.host_mode("pregame", lid)
    site.ok("/api/clock/start")
    time.sleep(QUIET_S)
    site.ok("/api/clock/stop")
    site.ok("/api/period/end")
    load(site, "u11-g4")                                            # and the next slot
    play(site, whole=True)
    time.sleep(QUIET_S)
    assert about_the_game(fake, lid) == []
    load(site, "u13-g1")
    play(site)
    goal(site)
    wait_for(lambda: [t for t, _ in rows(fake, lid)] == ["period.start", "goal.mark"], what="the U13 game")
    wait_for(lambda: gs(fake, lid)[-1:] == [300_000], what="its clock")


@pytest.mark.parametrize("fields", ["A", "ABC"], ids=["one-field", "three-fields"])
def test_394_a_restart_in_a_u11_slot_sends_nothing(site, fake, fields):        # noqa: F811
    ids = linked(site, fields)
    load(site, "u20-g1")
    time.sleep(QUIET_S)
    before = {f: sent(fake, lid) for f, lid in ids.items()}
    load(site, "u11-g1")
    play(site)
    site.engine.autosave(force=True)

    def quiet(what):
        time.sleep(QUIET_S)
        for f, lid in ids.items():
            assert about_the_game(fake, lid)[before[f]:] == [], (what, f)
    quiet("the slot")
    site.restart()
    site.online(*fields)
    synced(site, *fields)
    quiet("the board after the restart")
    resume(site)
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    quiet("the resumed slot")
    # nothing of it goes there, so it is held apart from no sheet: the chip has no "apart" line and the sheet's teams stay away
    assert not any(site.fields.relay(f).status().get("apart") for f in fields)
    site.ok("/api/reset")                                           # the slot once more with "Neues Spiel"
    play(site, whole=True)
    site.restart()
    site.online(*fields)
    synced(site, *fields)
    quiet("the slot once more")


def test_394_an_interrupted_game_goes_on_with_its_sheet_after_a_u11_slot(site, fake):      # noqa: F811
    lid = linked(site, "A")["A"]
    fake.host_mode("live", lid)
    load(site, "u13-g1")
    play(site)
    goal(site)
    wait_for(lambda: len(rows(fake, lid)) == 2, what="the U13 game")
    time.sleep(QUIET_S)
    before = sent(fake, lid)
    load(site, "u11-g1")
    play(site)
    time.sleep(QUIET_S)
    assert about_the_game(fake, lid)[before:] == []
    site.ok("/api/game/end")
    site.engine.autosave(force=True)
    resume(site)
    goal(site)
    wait_for(lambda: len(rows(fake, lid)) == 3, what="its next goal")
    time.sleep(QUIET_S)
    assert [t for t, _ in rows(fake, lid)] == ["period.start", "goal.mark", "goal.mark"]
    if fake.takes_game:
        assert len({n for _, n in rows(fake, lid)}) == 1


def test_394_the_teams_of_a_sheet_never_come_over_a_u11_slot(site, fake):      # noqa: F811
    lid = linked(site, "A")["A"]
    load(site, "u11-g1")
    fake.host_game_info({"t": "game-info", "rev": 1, "game": "cup-u15-g1", "rosters": 0,
                         **{s: {"name": n, "short": None, "bg": None, "ink": None, "logo": None}
                            for s, n in (("home", "Heimteam"), ("guest", "Gastteam"))}}, [], lid)
    wait_for(lambda: site.c.get("/api/state").json().get("ho_info"), what="the game info")
    time.sleep(0.5)
    s = site.c.get("/api/state").json()
    assert not s["home"]["name"] and not s["guest"]["name"]
    s = load(site, "u15-g1")
    want = s["home"]["name"], s["guest"]["name"]
    time.sleep(0.5)
    s = json.loads(site.c.get("/api/state").text)
    assert (s["home"]["name"], s["guest"]["name"]) == want


@pytest.mark.parametrize("v3", [True, False], ids=["v3", "v2"])
@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("live", [True, False], ids=["clock-runs", "clock-stands"])
def test_394_the_next_scoresheet_is_never_a_u11_slots(number, v3, live):
    """The rules of #451, #452 for the next scoresheet, with loads of cup games: a U15 game is refused by the signed U20 scoresheet,
    the next one opens while a U11 slot is on the board. It gets nothing of the slot, not even its number; the U15 game goes on with it,
    with what was refused before."""
    d = Day(number, v3)
    try:
        load(d.site, "u20-g1")
        d.open(1), d.pair(), d.begin(1)
        d.goal(), d.to("live"), d.settle(), d.end(), d.settle(), d.sign()
        load(d.site, "u15-g1")                                      # still the signed scoresheet
        d.begin(2)
        d.goal(), d.settle()
        d.site.ok("/api/clock/stop")
        d.site.engine.autosave(force=True)
        load(d.site, "u11-g1")
        slot = d.site.app.state.journal.game
        play(d.site)
        if live:
            d.site.ok("/api/clock/start")
        d.open(2), d.settle()                                       # the U15 scoresheet takes the link over
        d.site.ok("/api/clock/stop")
        d.site.ok("/api/period/end")
        time.sleep(QUIET_S)
        r = d.room()
        assert d.sheets[2, "A"].rows == [] and d.sheets[2, "A"].no != slot
        frames = [json.loads(m) for m in r.pi_frames]
        assert slot not in {m.get("game") for m in frames} | {(m.get("body") or {}).get("game") for m in frames}
        assert d.relay().status()["lost"] > 0, "what waits is counted"
        d.resume()                                                  # the U15 game goes on
        d.site.ok("/api/clock/start")
        d.to("live"), d.goal(), d.settle()
        assert d.missing(2) == [] and d.missing(1) == []
        assert d.has_the_clock() and d.relay().status()["lost"] == 0
    finally:
        d.close()
