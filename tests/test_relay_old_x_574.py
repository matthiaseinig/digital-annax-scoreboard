"""#574: a game held under a reopen (D19, #523) does not become the old X at the next takeover only because its period copies went to the
reopened scoresheet. The outbox alone, the lowest seam that shows it (the walk of the advisor's note, constructed)."""
import pytest
from test_horelay_next_sheet_proof_451 import PEN, Clock, board, goal
from test_horelay_reopen_hold_523 import _held, signed_with_game_2


def reopened_holds_only_periods(number, tk3):
    """Scoresheet 1 (game 1) is signed, game 2 held under its reopen; game 2's period copy goes there and is applied, its new goal waits."""
    k, two, b = signed_with_game_2(number, tk3)
    if tk3:
        k.ob.on_sheet("S1", b)
    new = k.put("goal.mark", goal(11), epoch=2)
    assert _held(k, new)
    for e in k.ob.queued():
        assert e["type"] == "period.start"
        k.store(e, "applied")
    k.final(b)
    k.ob.on_host_mode("pregame", pi_game=(*b, True))
    if tk3:
        k.ob.on_sheet("S2", b)
    return k, new


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_574_ac1_a_held_games_goals_reach_the_next_scoresheet(number):
    """The game info names scoresheet 1 again, which applied game 1: that proves game 2 another game's, its own period copy does not speak
    against it. The held goal goes to scoresheet 2, and so does what game 2 writes from then on."""
    k, new = reopened_holds_only_periods(number, True)
    assert new["id"] in k.queued(), k.ob.entry(new["id"])
    after = k.put("goal.mark", goal(12), epoch=2)
    assert k.ob.entry(after["id"])["state"] == "queued", k.ob.entry(after["id"])
    assert k.ob.get("old_jepoch") != 2 and k.ob.lost(2) == 0


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_574_ac1_an_unproven_held_game_stays_the_old_x(number):
    """Without the game info and without another game's decided entries the "reopened" scoresheet may be the next one, live already, and
    the held game its own: it stays the old X (D19, fail closed). Its later entries are refused and counted."""
    k, new = reopened_holds_only_periods(number, False)
    assert new["id"] not in k.queued()
    before = k.ob.lost(2)
    after = k.put("goal.mark", goal(12), epoch=2)
    got = k.ob.entry(after["id"])
    assert (got["state"], got["code"]) == ("refused", "epoch-old"), got
    assert k.ob.lost(2) == before + 1


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_574_ac1_the_game_info_naming_the_scoresheet_again_is_proof_enough(number):
    """Scoresheet 1 took nothing of game 1, so no entries tell the games apart; the game info names it again under the reopen: it is not
    the next one, and game 2, held there, is not the old X. What it writes after the takeover goes to scoresheet 2."""
    k = Clock(number, acked_game_1=False)
    k.ob.on_sheet("S1", board(1))
    two = [k.put("period.start", {"period": 1, "gs": 0}, epoch=2), k.put("goal.mark", goal(), epoch=2)]
    b = board(2, frames=[{**two[0], "number": 2}])
    k.final(b)
    k.refuse(*two)
    k.ob.on_host_mode("live", pi_game=b)
    k.ob.on_sheet("S1", b)
    assert _held(k, k.put("goal.mark", goal(11), epoch=2))
    for e in k.ob.queued():
        k.store(e, "applied")
    k.final(b)
    k.ob.on_host_mode("pregame", pi_game=(*b, True))
    k.ob.on_sheet("S2", b)
    after = k.put("goal.mark", goal(12), epoch=2)
    assert k.ob.entry(after["id"])["state"] == "queued", k.ob.entry(after["id"])


def test_574_ac1_another_games_decided_entry_is_proof_enough():
    """Without the game info: the reopened scoresheet applied a goal of game 1 there, so it is not game 2's. Game 2's held goal reaches
    scoresheet 2. (With the game number only: a relay without it decides by journal epochs, where that goal's later one keeps game 2's
    entries behind.)"""
    k, two, b = signed_with_game_2(True, False)
    new = k.put("goal.mark", goal(11), epoch=2)
    assert _held(k, new)
    k.store(k.put("goal.mark", goal(30), epoch=3, number=1), "applied")
    for e in k.ob.queued():
        k.store(e, "applied")
    b = board(4, now=2, frames=b[1])
    k.final(b)
    k.ob.on_host_mode("pregame", pi_game=(*b, True))
    assert new["id"] in k.queued(), k.ob.entry(new["id"])


def refused_and_counted(k, lost):
    """Game 2's next goal: refused behind the old X, and counted with everything else of game 2 that is missing."""
    after = k.put("goal.mark", goal(12), epoch=2)
    got = k.ob.entry(after["id"])
    assert (got["state"], got["code"]) == ("refused", "epoch-old"), got
    assert k.ob.lost(2) == lost


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_574_ac1_a_goal_of_game_1_from_before_the_signature_is_no_proof(number):
    """The normal case: scoresheet 1 applied a goal of game 1 before it was signed. Without the game info that says nothing about the
    "reopened" one, which may be the next scoresheet: game 2 stays the old X."""
    k = Clock(number)
    k.store(k.put("goal.mark", goal(3)), "applied")
    two = [k.put("period.start", {"period": 1, "gs": 0}, epoch=2), k.put("goal.mark", goal(), epoch=2),
           k.put("penalty.start", PEN, epoch=2)]
    b = board(2, frames=[{**two[0], "number": 2}])
    k.final(b)
    k.refuse(*two)
    k.ob.on_host_mode("live", pi_game=b)
    assert _held(k, k.put("goal.mark", goal(11), epoch=2))
    for e in k.ob.queued():
        k.store(e, "applied")
    k.final(b)
    k.ob.on_host_mode("pregame", pi_game=(*b, True))
    refused_and_counted(k, 4)


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_574_ac1_another_scoresheet_named_twice_while_final_is_not_the_signed_one_again(number):
    """The reopened scoresheet is Final and the game info names another one, S9, then says it again: S9 is not the signed scoresheet open
    again, so it proves nothing about game 2."""
    k, two, b = signed_with_game_2(number, True)
    k.ob.on_sheet("S1", b)
    assert _held(k, k.put("goal.mark", goal(11), epoch=2))
    for e in k.ob.queued():
        k.store(e, "applied")
    k.final(b)
    k.ob.on_sheet("S9", b)
    k.ob.on_sheet("S9", b)
    k.ob.on_host_mode("pregame", pi_game=(*b, True))
    k.ob.on_sheet("S10", b)
    after = k.put("goal.mark", goal(12), epoch=2)
    got = k.ob.entry(after["id"])
    assert (got["state"], got["code"]) == ("refused", "epoch-old"), got


def test_574_ac1_a_voided_goal_of_another_game_is_no_proof():
    """The reopened scoresheet applied a goal of game 1, but then the game info names another one while Final: that goal went to a
    scoresheet before the one that has the link now and says nothing about it."""
    k, two, b = signed_with_game_2(True, True)
    k.ob.on_sheet("S1", b)
    assert _held(k, k.put("goal.mark", goal(11), epoch=2))
    for e in k.ob.queued():
        k.store(e, "applied")
    k.store(k.put("goal.mark", goal(30), epoch=2, number=1), "applied")
    k.final(b)
    k.ob.on_sheet("S9", b)
    k.ob.on_host_mode("pregame", pi_game=(*b, True))
    k.ob.on_sheet("S10", b)
    after = k.put("goal.mark", goal(12), epoch=2, number=2)
    got = k.ob.entry(after["id"])
    assert (got["state"], got["code"]) == ("refused", "epoch-old"), got


def test_574_ac1_a_takeover_without_an_old_x_at_the_reopen_goes_through():
    """The link was made on the blank board of game 2, which began after the Final: at the reopen there is no old X to fall back to. The
    next takeover goes through and game 2 goes on, as on main. (A relay without the game number compares journal epochs with X.)"""
    k = Clock(False, acked_game_1=False)
    k.ob.set_game_journal(2, 2)
    blank = board(2, blank=True)
    k.ob.on_sheet("S1", blank)
    k.final(blank)
    two = [k.put("period.start", {"period": 1, "gs": 0}, epoch=2), k.put("goal.mark", goal(), epoch=2)]
    k.refuse(*two)
    b = board(2, frames=[{**two[0], "number": 2}])
    k.ob.on_host_mode("live", pi_game=b)
    k.ob.on_sheet("S1", b)
    assert k.ob.get("old_jepoch") is None and _held(k, two[1])
    for e in k.ob.queued():
        k.store(e, "applied")
    k.final(b)
    k.ob.on_host_mode("pregame", pi_game=(*b, True))
    k.ob.on_sheet("S2", b)
    after = k.put("goal.mark", goal(12), epoch=2)
    assert k.ob.entry(after["id"])["state"] == "queued", k.ob.entry(after["id"])
