"""#433 with the automatic time before a game (#420, warmup.json): the warm-up that a restart brings back keeps the number of its
game and sends no entry by itself; the game begun from it has that number, never the stored real game's; while it waits for the
synchronised clock the fresh board is no game yet."""
import time

import pytest
from ho_relay_fakes import wait_for
from test_horelay_restart_anchor import mid_period, synced
from test_horelay_resume_number_433 import anchor_now, board, fake, goal, in_order, rows, site, stored_goals, wire  # noqa: F401  (fixtures)
from test_warmup_439 import plan_in

from stadionuhr import server, warmup
from stadionuhr.wallclock import WallClock

QUIET_S = 1.5


@pytest.fixture
def clock(monkeypatch):
    """The time of day: ``synced`` as the system says it."""
    monkeypatch.setattr(server, "SEQUENCE_RECHECK_S", 0.05)

    class Time:
        synced = True
    monkeypatch.setattr(WallClock, "synced", lambda self: Time.synced)
    return Time


def linked(s):
    lid = s.pair("A")
    s.online("A")
    synced(s, "A")
    return lid


def again(s):
    s.engine.autosave(force=True)
    s.restart()
    s.online("A")
    synced(s, "A")


def automatic(s):
    return s.c.get("/api/state").json()["pregame"]["auto"]


def warm_up_after_a_game(s, fake, lid):  # noqa: F811
    """A game that is over, then a game from the Eisplan in its automatic warm-up. Returns both numbers."""
    s.ok("/api/reset")
    mid_period(s)
    goal(s)
    stored_goals(fake, lid, 1)
    old = board(s).game
    s.ok("/api/game/end")
    s.ok("/api/reset")
    plan_in(s, 20)
    anchor_now(fake, lid, board(s).game)
    assert board(s).game > old
    return old, board(s).game


def begin(s, fake, lid, number, before):  # noqa: F811
    """The game begins from here: complete, all under its number, its anchor first."""
    s.ok("/api/pregame/begin")
    s.ok("/api/clock/start")
    goal(s)
    wait_for(lambda: len(rows(fake, lid)) >= before + 2, what="start and goal")
    assert rows(fake, lid)[before:] == [("period.start", number), ("goal.mark", number)]
    in_order(fake, lid, None)


def test_433_the_restored_warm_up_has_its_number_and_sends_no_entry(site, fake, clock):  # noqa: F811
    lid = linked(site)
    _, n = warm_up_after_a_game(site, fake, lid)
    sent, seen = len(rows(fake, lid)), len(wire(fake, lid))
    again(site)
    assert automatic(site)["phase"] == "warmup" and board(site).game == n
    anchor_now(fake, lid, n)
    time.sleep(QUIET_S)
    assert {(k, g, m["gsMs"]) for _, k, g, m in wire(fake, lid)[seen:]} == {("anchor", n, 0)}
    begin(site, fake, lid, n, sent)


@pytest.mark.parametrize("then", ["begin", "resume"])
def test_433_the_warm_up_next_to_a_stored_game_has_a_number_of_its_own(site, fake, clock, then):  # noqa: F811
    lid = linked(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    stored_goals(fake, lid, 1)
    real = board(site).game
    again(site)
    plan_in(site, 20)
    again(site)
    seen, sent = len(wire(fake, lid)), len(rows(fake, lid))
    assert automatic(site)["phase"] == "warmup" and site.c.get("/api/game/saved").json()["on_board"] is False
    time.sleep(QUIET_S)
    assert wire(fake, lid)[seen:] == []
    if then == "begin":
        assert board(site).game > real
        begin(site, fake, lid, board(site).game, sent)
    else:
        site.ok("/api/game/restore")
        goal(site)
        assert stored_goals(fake, lid, 2) == [real, real]
        in_order(fake, lid, None)


def test_433_while_the_warm_up_waits_for_the_clock_the_board_is_no_game(site, fake, clock):  # noqa: F811
    lid = linked(site)
    _, n = warm_up_after_a_game(site, fake, lid)
    sent, seen = len(rows(fake, lid)), len(wire(fake, lid))
    clock.synced = False
    again(site)
    time.sleep(QUIET_S)
    assert site.engine.sequence_waits() and automatic(site) is None
    assert wire(fake, lid)[seen:] == []                         # neither the warm-up's number nor another one
    clock.synced = True
    wait_for(lambda: {g for _, _, g, _ in wire(fake, lid)[seen:]} == {n}, what="the anchor of the warm-up")
    assert automatic(site)["phase"] == "warmup"
    begin(site, fake, lid, n, sent)


def test_433_a_game_begun_while_the_warm_up_waits_is_another_one(site, fake, clock):  # noqa: F811
    lid = linked(site)
    _, n = warm_up_after_a_game(site, fake, lid)
    sent = len(rows(fake, lid))
    clock.synced = False
    again(site)
    site.ok("/api/pregame/begin")
    wait_for(lambda: (board(site).on_board() or 0) > n, what="the number of the game begun")
    begin(site, fake, lid, board(site).game, sent)


def test_433_verwerfen_does_not_end_the_wait_of_the_warm_up(site, fake, clock):  # noqa: F811
    """Nor does the fresh board become a game of its own in between."""
    lid = linked(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    stored_goals(fake, lid, 1)
    again(site)
    real = board(site).game
    plan_in(site, 20)
    site.engine.autosave(force=True)
    n, seen = board(site).game, len(wire(fake, lid))
    assert n > real
    clock.synced = False
    again(site)
    sid = site.c.get("/api/game/saved").json()["id"]
    assert site.c.request("DELETE", "/api/game/saved", json={"live": False, "id": sid}).status_code == 200
    site.engine.autosave(force=True)
    time.sleep(QUIET_S)
    assert site.engine.sequence_waits() and wire(fake, lid)[seen:] == []
    clock.synced = True
    wait_for(lambda: automatic(site), what="the warm-up")
    wait_for(lambda: {g for _, _, g, _ in wire(fake, lid)[seen:]} == {n}, what="its anchor, and no other")


def test_433_after_a_warm_up_that_is_over_the_board_is_another_game(site, fake, clock, monkeypatch):  # noqa: F811
    lid = linked(site)
    _, n = warm_up_after_a_game(site, fake, lid)
    sent = len(rows(fake, lid))
    site.engine.autosave(force=True)
    site.engine.autosave_path = None                             # a power cut: the file is still there
    site.stop()
    monkeypatch.setattr(warmup, "NEVER_BEGAN_S", -86400)         # over only for the next start, or the running one drops it (#484)
    site._start()
    site.online("A")
    synced(site, "A")
    assert automatic(site) is None and board(site).game > n
    begin(site, fake, lid, board(site).game, sent)
