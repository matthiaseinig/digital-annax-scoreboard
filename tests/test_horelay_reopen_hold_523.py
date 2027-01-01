"""#523, owner decision D19: when a signed scoresheet is reopened (``final``, then ``live``: ``reopen``), what a game resumed with
"Spiel fortsetzen" writes from then on is held back and shown, not sent to the reopened scoresheet, when it is a game of that
scoresheet's time (begun before this clock saw it Final) that the scoresheet does not own (``owns``: a goal, penalty or correction of
it the host decided there; a period proves nothing; the old X where it holds such an entry, or where nothing else is owned; AC3 to
AC9). "Wrong goals on a scoresheet are worse than missing goals that are shown" (tests/test_horelay_next_sheet_proof_451.py). Its
periods go as e3a05e07 sent them, as the period copies at that takeover do. The held entries wait (``wait``, counted in ``lost``) until
the game info names another scoresheet (``plays_on``: the game on the board goes on with the open one, proven or not) or the next
takeover decides them like anything refused as Final (``_given_up``): they go, or they are shown, and stay counted. The reopened
scoresheet's own games send to it as before, and so does a game begun after the Final ("Neues Spiel"): hockey-online production runs
without tk.v3, so ``reopen`` lasts until the next takeover, and held back such a game's goals were lost (verifier on PR #539).

Both ways the clock learns of the withdrawal are pinned: seen live (a ``mode`` frame) and only after a reconnect (the welcome's mode),
each end to end with the panel's count, and the rule at the outbox, the lowest seam that shows it."""
import json
import time

import ho_outbox_phases
import pytest
from ho_relay_fakes import wait_for
from test_horelay_gameinfo_335 import info, team
from test_horelay_next_sheet_proof_451 import PEN, Clock, board, goal, reopened
from test_horelay_restart_anchor import QUIET_S, clock_site, fake, synced  # noqa: F401  (fixtures)
from test_horelay_takeover_483 import game_2_rejected_and_resumed
from test_stored_game_recheck_442 import GAME_A, host_next_game

from stadionuhr.horelay.outbox import Outbox


def _held(k, e):
    """Not sent, waiting in the reopened host game, refused as Final until it is decided."""
    got = k.ob.entry(e["id"])
    return got["state"] == "refused" and got["code"] == "final" and got.get("wait") == k.ob.get("game")


def signed_with_game_2(number, tk3, one="applied"):
    """Scoresheet 1 holds game 1 (its period start, with the host's result ``one``) and got game 2's period start, goal and penalty
    before it was signed; the signature rejects game 2's as Final (seen: game 2 was played before it), "Spiel fortsetzen" back to game 2,
    the signature withdrawn (final, then live)."""
    k = Clock(number, acked_game_1=False)
    if tk3:
        k.ob.on_sheet("S1", board(1))
    k.store(k.put("period.start", {"period": 1, "gs": 0}), one)
    two = [k.store(k.put("period.start", {"period": 1, "gs": 0}, epoch=2)), k.store(k.put("goal.mark", goal(), epoch=2)),
           k.store(k.put("penalty.start", PEN, epoch=2))]
    b = board(2, frames=[{**two[0], "number": 2}])
    k.final(b)
    for e in two:
        k.ob.on_result(e["id"], "rejected", "final")
    k.ob.on_host_mode("live", pi_game=b)
    return k, two, b


# ---- AC2, the outbox ----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("tk3", [True, False], ids=["tk3", "no-tk3"])
def test_523_ac2_a_game_other_than_the_reopened_scoresheets_holds_back_what_it_writes_after_the_reopen(number, tk3):
    """Scoresheet 1 (game 1) is signed, game 2 (played before) refused as Final, resumed, the signature is withdrawn: game 2's new goal,
    penalty and their corrections wait and are counted; its period end goes as e3a05e07 (periods are no goals)."""
    k, two, b = signed_with_game_2(number, tk3)
    if tk3:
        k.ob.on_sheet("S1", b)
    before = k.ob.lost(2)
    new = [k.put("goal.mark", goal(11), epoch=2), k.put("penalty.start", PEN, epoch=2)]
    fix = k.put("penalty.correct", {"target": new[1]["id"], "gs": 12, "number": 5}, epoch=2)
    end = k.put("period.end", {"period": 1, "gs": 1200}, epoch=2)
    assert all(_held(k, e) for e in (*new, fix)), [k.ob.entry(e["id"]) for e in (*new, fix)]
    assert not {e["id"] for e in (*new, fix)} & {e["id"] for e in k.ob.queued()}
    assert k.ob.entry(end["id"])["state"] == "queued", "a period of the game on the board goes as e3a05e07"
    assert k.ob.lost(2) == before + 2, "the goal and the penalty are shown as not sent (a correction next to its entry is not counted)"


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_523_ac2_the_reopened_scoresheets_own_game_still_sends_to_it(number):
    """"Spiel fortsetzen" back to game 1, the reopened scoresheet's own game (the old X), in a later journal epoch: its goal goes."""
    k, two, b = signed_with_game_2(number, True)
    k.ob.on_sheet("S1", b)
    one = k.put("goal.mark", goal(30), epoch=3, number=1)
    assert k.ob.entry(one["id"])["state"] == "queued" and "wait" not in k.ob.entry(one["id"])


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_523_ac2_after_a_reconnect_the_withdrawal_holds_back_what_comes_after_it(number):
    """Final seen, the link drops, the signature is withdrawn meanwhile; the welcome says ``live``. What game 2 queued while the clock was
    away waits (as before), and so does what it writes after the reconnect."""
    k = Clock(number)
    k.ob.on_sheet("S1", board(1))
    two = [k.store(k.put("period.start", {"period": 1, "gs": 0}, epoch=2)), k.store(k.put("goal.mark", goal(), epoch=2))]
    b = board(2, frames=[{**two[0], "number": 2}])
    k.final(b)
    for e in two:
        k.ob.on_result(e["id"], "rejected", "final")
    away = k.put("goal.mark", goal(9), epoch=2)                     # resumed while the clock was offline: queued
    k.ob.on_welcome(k.ob.get("relay_epoch"), k.ob.get("relay_last"), 2, number)
    k.ob.on_host_mode("live", pi_game=b)                            # the welcome's mode after the reconnect
    k.ob.on_sheet("S1", b)
    assert _held(k, away)
    before = k.ob.lost(2)
    after = [k.put("goal.mark", goal(10), epoch=2), k.put("penalty.start", PEN, epoch=2)]
    assert all(_held(k, e) for e in after) and k.ob.lost(2) == before + 2
    assert [e["type"] for e in k.ob.queued()] == ["period.start"], "only game 2's period copy, as e3a05e07"


def test_523_ac2_the_game_info_naming_another_scoresheet_sends_what_was_held_back_in_order():
    """The game info after the mode names another scoresheet: the next one, live already. Game 2 is on the board and goes on with it,
    proven or not (here not: scoresheet 1 holds game 1 only waiting, and game 2 began before its Final), so what it wrote after the
    takeover goes, each entry before what names it, and none of it is counted any more. What it wrote before the takeover stays where it
    is and is shown, as before."""
    k, two, b = signed_with_game_2(True, True, one="waiting")
    assert 2 not in k.ob.get("went"), "nothing proves game 2 another game's"
    new = k.put("goal.mark", goal(11), epoch=2)
    back = k.put("goal.revoke", {"target": new["id"]}, epoch=2)
    pen = k.put("penalty.start", PEN, epoch=2)
    assert all(_held(k, e) for e in (new, back, pen))
    k.ob.on_sheet("S2", (*b, True))                                 # game 2 in play
    q = [e for e in k.ob.queued() if e["type"] not in ("period.start", "period.end")]
    assert [e.get("copy_of") or e["id"] for e in q] == [new["id"], back["id"], pen["id"]]
    assert q[1]["body"]["target"] == q[0]["id"]
    assert k.ob.lost(2) == 2 and not any("wait" in e for e in k.ob.entries()), "only the goal and the penalty from before the takeover"


@pytest.mark.parametrize("tk3", [True, False], ids=["tk3", "no-tk3"])
def test_523_ac2_signed_again_the_next_takeover_decides_what_was_held_back(tk3):
    """The reopened scoresheet 1 is signed again and scoresheet 2 takes over: game 2's held goal is decided like anything refused as
    Final. With the game info naming scoresheet 1 again its evidence (it applied only game 1) proves game 2 another game's: the goal goes
    to scoresheet 2. Without it nothing proves it: it stays and is shown (``miss``), never dropped unseen. Nothing waits past that
    takeover."""
    k, two, b = signed_with_game_2(True, tk3)
    if tk3:
        k.ob.on_sheet("S1", b)
    new = k.put("goal.mark", goal(11), epoch=2)
    assert _held(k, new)
    for e in k.ob.queued():
        k.store(e, "waiting")
    k.final(b)
    for e in k.ob.entries():
        if e["state"] == "waiting":
            k.ob.on_result(e["id"], "rejected", "final")
    k.ob.on_host_mode("pregame", pi_game=(*b, True))
    if tk3:
        k.ob.on_sheet("S2", b)
        assert new["id"] in k.queued() and k.ob.lost(2) == 0
    else:
        assert new["id"] not in k.queued()
        assert k.ob.lost(1) == 3, "game 2's goals and penalty, the held one among them, are shown in that host game, whatever is on the board"
    assert not any("wait" in e for e in k.ob.entries())


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("tk3", [True, False], ids=["tk3", "no-tk3"])
def test_523_ac2_a_game_begun_after_the_final_sends_as_before(number, tk3):
    """Narrowed (verifier on PR #539): game 2 began after this clock saw scoresheet 1 Final ("Neues Spiel"), then final, then live. It is
    not a resumed game of the signed scoresheet's time: what it writes from then on goes to the open scoresheet, as on main."""
    k, two, b = reopened(number, tk3)
    if tk3:
        k.ob.on_sheet("S1", b)
    new = [k.put("goal.mark", goal(11), epoch=2), k.put("penalty.start", PEN, epoch=2)]
    fix = k.put("penalty.correct", {"target": new[1]["id"], "gs": 12, "number": 5}, epoch=2)
    assert all(k.ob.entry(e["id"])["state"] == "queued" and "wait" not in k.ob.entry(e["id"]) for e in (*new, fix))


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("what", ["applied", "waiting"])
def test_523_ac2_a_correction_of_a_game_the_reopened_scoresheet_holds_goes_there(number, what):
    """Finding 2 (verifier on PR #539): scoresheet 1 holds a penalty of game 2 (applied: ``took``, or still waiting there); a correction
    of it and what else game 2 writes after the withdrawal go to the reopened scoresheet as on main. Held, a correction of a game in
    ``had`` went nowhere and was not counted (``_missing``: a correction of a game a signed scoresheet had)."""
    k = Clock(number)
    pen = k.store(k.put("penalty.start", PEN, epoch=2), what)
    b = board(2, frames=[])
    k.final(b)
    k.ob.on_host_mode("live", pi_game=b)
    fix = k.put("penalty.correct", {"target": pen["id"], "gs": 12, "number": 5}, epoch=2)
    more = k.put("goal.mark", goal(13), epoch=2)
    assert [k.ob.entry(e["id"])["state"] for e in (fix, more)] == ["queued", "queued"]
    assert k.ob.lost(2) == 0


# ---- AC3 to AC8: which games the reopened scoresheet owns (the advisor's design on #523) ------------------------------------------
def _sheet_holds(number, tk3, game_2, results=True):
    """Scoresheet 1 holds game 1's period start (applied) and game 2's entries ``game_2`` (type, host result or None: only stored)
    besides game 2's goal and penalty, which the signature rejects as Final (game 2 was played before it); "Spiel fortsetzen" back to
    game 2, the signature withdrawn (final, then live). ``results`` False: the link drops after the Final and the welcome says live
    before the host's results for game 2 come (the reconnect path)."""
    k = Clock(number, acked_game_1=False)
    if tk3:
        k.ob.on_sheet("S1", board(1))
    k.store(k.put("period.start", {"period": 1, "gs": 0}), "applied")
    kinds = {"period": ("period.start", {"period": 1, "gs": 0}), "penalty": ("penalty.start", PEN), "goal": ("goal.mark", goal(5))}
    held = [k.store(k.put(*kinds[t], epoch=2), r) for t, r in game_2]
    refused = [k.store(k.put("goal.mark", goal(), epoch=2)), k.store(k.put("penalty.start", {**PEN, "gs": 7}, epoch=2))]
    starts = [e for e in held if e["type"] == "period.start"]
    b = board(2, frames=[{**starts[0], "number": 2}] if starts else [])
    k.final(b)
    if not results:
        k.ob.on_welcome(k.ob.get("relay_epoch"), k.ob.get("relay_last"), 2, number)
        k.ob.on_host_mode("live", pi_game=b)
    for e in refused:
        k.ob.on_result(e["id"], "rejected", "final")
    if results:
        k.ob.on_host_mode("live", pi_game=b)
    if tk3:
        k.ob.on_sheet("S1", b)
    return k, b


def _new_of_game_2(k):
    new = [k.put("goal.mark", goal(11), epoch=2), k.put("penalty.start", PEN, epoch=2)]
    return [*new, k.put("penalty.correct", {"target": new[1]["id"], "gs": 12, "number": 5}, epoch=2)]


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("tk3", [True, False], ids=["tk3", "no-tk3"])
@pytest.mark.parametrize("period", ["applied", "merged", None], ids=["applied", "merged", "stored"])
def test_523_ac3_a_game_with_only_periods_on_the_reopened_scoresheet_is_not_its(number, tk3, period):
    """Verifier round 3, finding 1: scoresheet 1 holds game 2's period start (every scoresheet has its first period: no proof of whose
    game it is). Game 2's new goal, penalty and correction wait, the goal and the penalty counted; held as not its, they went to game 1's
    reopened scoresheet and nothing counted them."""
    k, b = _sheet_holds(number, tk3, [("period", period)])
    before = k.ob.lost(2)
    new = _new_of_game_2(k)
    assert all(_held(k, e) for e in new), [k.ob.entry(e["id"]) for e in new]
    assert k.ob.lost(2) == before + 2
    assert 2 not in k.ob.get("owns")["games"]


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("tk3", [True, False], ids=["tk3", "no-tk3"])
def test_523_ac4_a_game_whose_entries_had_no_host_result_at_the_reopen_is_not_its(number, tk3):
    """The reconnect path: Final seen, the link drops, the signature is withdrawn; the welcome says live while game 2's goal and penalty
    are only stored (the host's results, rejected as Final, come after). Stored proves nothing: game 2 is held and counted."""
    k, b = _sheet_holds(number, tk3, [("period", None)], results=False)
    before = k.ob.lost(2)
    new = _new_of_game_2(k)
    assert all(_held(k, e) for e in new), [k.ob.entry(e["id"]) for e in new]
    assert k.ob.lost(2) == before + 2
    assert 2 not in k.ob.get("owns")["games"]


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("result", ["applied", "merged", "waiting", "superseded"])
def test_523_ac5_a_game_whose_goal_or_penalty_the_host_decided_there_is_its(number, result):
    """Scoresheet 1 holds a penalty of game 2 the host decided there (or keeps waiting): the reopened scoresheet is game 2's too, so
    game 2's new goal, penalty and correction go there, none counted."""
    k, b = _sheet_holds(number, False, [("period", "merged"), ("penalty", result)])
    new = _new_of_game_2(k)
    assert [(k.ob.entry(e["id"])["state"], "wait" in k.ob.entry(e["id"])) for e in new] == [("queued", False)] * 3
    assert 2 in k.ob.get("owns")["games"]


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("game_1", ["periods only", "a goal stored"])
def test_523_ac6_the_old_x_is_its_only_with_a_goal_or_penalty_there_or_when_nothing_else_is(number, game_1):
    """Scoresheet 1 applied game 2's goal; of game 1 (the old X: its period start came first) it holds the period start alone, or also a
    goal the host has not answered yet. "Spiel fortsetzen" back to game 1: with only periods there nothing says the scoresheet is game
    1's (it holds another game's goal), so game 1's goal waits and is counted; with its goal there (in any form) it goes. With nothing
    else owned the old X stays its own (test_523_ac2_the_reopened_scoresheets_own_game_still_sends_to_it)."""
    k = Clock(number, acked_game_1=False)
    k.store(k.put("period.start", {"period": 1, "gs": 0}), "applied")
    if game_1 == "a goal stored":
        k.store(k.put("goal.mark", goal(3)))
    k.store(k.put("goal.mark", goal(5), epoch=2), "applied")
    b = board(2, frames=[])
    k.final(b)
    k.ob.on_host_mode("live", pi_game=b)
    assert k.ob._numbers()[1] == 1
    one = k.put("goal.mark", goal(30), epoch=3, number=1)
    if game_1 == "periods only":
        assert _held(k, one) and k.ob.get("owns")["games"] == [2]
    else:
        assert k.ob.entry(one["id"])["state"] == "queued" and "wait" not in k.ob.entry(one["id"])


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_523_ac7_withdrawn_twice_the_scoresheet_keeps_its_own_game(number):
    """Verifier round 3, finding 3: scoresheet 1 (game 1) is withdrawn, game 2 (held) plays on, only its period copies reach it; signed
    again and withdrawn again, no takeover between and no game info. What the first reopen owned stays owned: game 1, resumed, sends
    its goal; game 2's goal reaches no scoresheet and is counted. Before, the second reopen made game 2 the old X from its period copies
    and held game 1 instead."""
    k, two, b = signed_with_game_2(number, False)
    for e in k.ob.queued():
        k.store(e, "merged")
    first = k.put("goal.mark", goal(11), epoch=2)
    assert _held(k, first)
    k.final(b)
    k.ob.on_host_mode("live", pi_game=b)
    assert k.ob.get("reopen") == k.ob.get("game")
    before = k.ob.lost(2)
    again = k.put("goal.mark", goal(12), epoch=2)
    one = k.put("goal.mark", goal(30), epoch=3, number=1)
    assert k.ob.entry(again["id"])["state"] == "refused" and again["id"] not in k.queued() and k.ob.lost(2) == before + 1
    assert k.ob.entry(one["id"])["state"] == "queued" and "wait" not in k.ob.entry(one["id"])
    assert k.ob.get("owns")["games"] == [1]


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_523_ac8_a_held_correction_stays_counted_after_the_next_takeover_keeps_it(number):
    """Verifier round 3, finding 2: game 1 (``had``, an older scoresheet's) corrects and ends its penalty under the reopen of scoresheet
    1, held and counted; scoresheet 1 is signed again and the next one takes over without the game info: nothing proves game 1 the next
    one's, so they stay. They are still counted: before, once they stopped waiting, they dropped out of every count (``_missing``: what
    only corrects a signed scoresheet's game)."""
    k = Clock(number)
    pen = k.store(k.put("penalty.start", PEN), "applied")
    k.final(board(1))
    k.ob.on_host_mode("pregame", pi_game=board(1))
    two = k.store(k.put("period.start", {"period": 1, "gs": 0}, epoch=2), "applied")
    b = board(2, frames=[{**two, "number": 2}])
    k.final(b)
    k.ob.on_host_mode("live", pi_game=b)
    held = [k.put("penalty.correct", {"target": pen["id"], "gs": 12, "number": 5}, epoch=3, number=1),
            k.put("penalty.end", {"target": pen["id"], "gs": 14}, epoch=3, number=1)]
    assert all(_held(k, e) for e in held)
    for e in k.ob.queued():
        k.store(e, "merged")
    k.final(b)
    k.ob.on_host_mode("pregame", pi_game=b)
    assert not {e["id"] for e in held} & set(k.queued())
    with k.ob._lock:
        missing = {e.get("copy_of") or e["id"] for e in k.ob._missing(1)}
    assert {e["id"] for e in held} <= missing, [k.ob.entry(e["id"]) for e in held]


# ---- verifier round 2 on PR #539: what an older build left, a held entry of a game an older scoresheet had ---------------------------
@pytest.fixture(scope="module")
def v199(tmp_path_factory):
    tree = ho_outbox_phases.v199_tree(tmp_path_factory.mktemp("v199"))
    if tree is None:
        pytest.skip("v1.9.9 not reachable: no git history here; set STADIONUHR_V199_TREE to a v1.9.9 tree")
    return tree


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("seq", ["new-game", "correction"])
def test_523_r2_finding_1_an_outbox_1_9_9_wrote_under_a_reopen_sends_as_1_9_9(v199, tmp_path, seq, number):
    """The upgrade: 1.9.9 writes the outbox while ``reopen`` holds (it keeps no ``owns``), this build reads it on. After "Neues Spiel"
    game 2's goal and penalty, and a correction of a penalty the reopened scoresheet holds, go as 1.9.9 sends them, none counted. Held,
    they brought back both failures of round 1 (the goals of a whole game lost; a correction held and not counted)."""
    ours, theirs = tmp_path / "ours.json", tmp_path / "theirs.json"
    for p in (ours, theirs):
        ho_outbox_phases.run(v199, seq, "1", p, number)
    got, want = ho_outbox_phases.here(seq, "2", ours, number), ho_outbox_phases.run(v199, seq, "2", theirs, number)
    assert got["reopen"] == got["game"], "the reopen 1.9.9 began holds on"
    assert got["states"] == want["states"] and [s[1:] for s in got["states"]] == [["queued", None, False]] * 2
    assert got["lost"] == want["lost"] == 0


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_523_r2_finding_2_after_a_rollback_to_1_9_9_and_back_its_reopen_sends_as_1_9_9(v199, tmp_path, number):
    """This build begins reopen 1 (``owns``, Final seen with games 1 to 3); rolled back, 1.9.9 runs on through scoresheet B and a reopen
    2 of its own, and leaves that ``owns`` behind; this build again: game 3 (begun before B's Final, not B's) plays on. What was kept for
    reopen 1 says nothing about reopen 2: the goal goes as 1.9.9 sends it, as if 1.9.9 had run all along."""
    ours, theirs = tmp_path / "ours.json", tmp_path / "theirs.json"
    ho_outbox_phases.here("rollback", "1", ours, number)
    ho_outbox_phases.run(v199, "rollback", "1", theirs, number)
    for p in (ours, theirs):
        ho_outbox_phases.run(v199, "rollback", "2", p, number)
    got, want = ho_outbox_phases.here("rollback", "3", ours, number), ho_outbox_phases.run(v199, "rollback", "3", theirs, number)
    assert got["reopen"] == got["game"] == want["game"]
    assert got["states"] == want["states"] == [["goal.mark", "queued", None, False]]
    assert got["lost"] == want["lost"]


@pytest.mark.parametrize("ends", ["game info", "takeover"])
def test_523_ac9_nothing_kept_for_a_reopen_stays_behind_it(ends):
    """The reopen ends: the game info names another scoresheet, or the next takeover. What was kept for it (``owns``) goes with it."""
    k, two, b = signed_with_game_2(True, True)
    assert k.ob.get("owns")["game"] == k.ob.get("reopen") == k.ob.get("game")
    if ends == "game info":
        k.ob.on_sheet("S2", (*b, True))
    else:
        k.final(b)
        k.ob.on_host_mode("pregame", pi_game=b)
    assert k.ob.get("reopen") is None and k.ob.get("owns") is None


@pytest.mark.parametrize("bad", [{"games": ["2"]}, {"games": 2}, {"game": -1}, {"seen": {"top": 1}}, {"more": 1}])
def test_523_ac9_a_damaged_owns_sets_the_outbox_aside(tmp_path, bad):
    """What was kept for a reopen is read only in the shape this build writes: anything else is a damaged outbox, set aside."""
    path = tmp_path / "ob.json"
    ho_outbox_phases.here("new-game", "1", path, True)
    d = json.loads(path.read_text())
    d["owns"] = {**d["owns"], **bad}
    path.write_text(json.dumps(d))
    assert Outbox(path).get("reopen") is None and path.with_name("ob.json.corrupt").exists()


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_523_ac9_a_rhold_an_earlier_head_of_the_pr_wrote_is_ignored_and_dropped(tmp_path, number):
    """Earlier heads of PR #539 kept ``rhold`` (its ``has`` counted a period as owning a game: verifier round 3). Read on, it is no
    damage and says nothing: the outbox is not set aside, that reopen sends as 1.9.9 does (here a correction of a penalty the reopened
    scoresheet holds, and a goal of that game, both held under that ``rhold``), and the key is gone from the file."""
    path = tmp_path / "ob.json"
    ho_outbox_phases.here("correction", "1", path, number)
    d = json.loads(path.read_text())
    d.pop("owns", None)
    d["rhold"] = {"game": d["reopen"], "has": [], "seen": d.get("seen")}
    path.write_text(json.dumps(d))
    got = ho_outbox_phases.here("correction", "2", path, number)
    assert not path.with_name("ob.json.corrupt").exists() and got["reopen"] == got["game"]
    assert [s[1:] for s in got["states"]] == [["queued", None, False]] * 2 and got["lost"] == 0
    assert "rhold" not in json.loads(path.read_text())


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_523_r2_finding_3_a_held_correction_of_a_game_an_older_scoresheet_had_is_counted(number):
    """Scoresheet 0 has game 1 and its penalty, signed, scoresheet 1 takes over and gets game 2 ("Neues Spiel"), signed, withdrawn.
    Game 1 (``had``: scoresheet 0's, not the reopened one's) is resumed after a restart and corrects and ends its penalty: held back,
    so counted while it waits. Not counted, they went nowhere unseen (``_missing``: what only corrects a signed scoresheet's game)."""
    k = Clock(number)
    pen = k.store(k.put("penalty.start", PEN), "applied")
    k.final(board(1))
    k.ob.on_host_mode("pregame", pi_game=board(1))
    two = k.store(k.put("period.start", {"period": 1, "gs": 0}, epoch=2), "applied")
    b = board(2, frames=[{**two, "number": 2}])
    k.final(b)
    k.ob.on_host_mode("live", pi_game=b)
    assert 1 in k.ob.get("had") and 1 not in k.ob.get("owns")["games"]
    before = k.ob.lost(1)
    held = [k.put("penalty.correct", {"target": pen["id"], "gs": 12, "number": 5}, epoch=3, number=1),
            k.put("penalty.end", {"target": pen["id"], "gs": 14}, epoch=3, number=1)]
    assert all(_held(k, e) for e in held), [k.ob.entry(e["id"]) for e in held]
    assert k.ob.lost(1) == before + 2


# ---- verifier round 4 on PR #539: another scoresheet named while Final, a second withdrawal of the same one --------------------------
def _signed_again_then_s2_named_while_final(k, b):
    """Scoresheet 1, reopened, is signed again; the clock goes offline, scoresheet 2 takes the link over and is signed; the reconnect: the
    welcome says Final (no next game seen), the game info names scoresheet 2."""
    k.final(b)
    k.ob.on_welcome(k.ob.get("relay_epoch"), k.ob.get("relay_last"), 2, k.ob.numbered)
    k.ob.on_host_mode("final", pi_game=b)
    k.ob.on_sheet("S2", b)


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_523_r4_finding_1_another_scoresheet_named_while_final_owns_only_what_it_answered(number):
    """Scoresheet 1 applied a goal of game 1 and of game 2 (game 2 on the board); withdrawn, it owns both. Signed again, scoresheet 2 takes
    over unseen and is signed; the game info names scoresheet 2 while the host is Final; scoresheet 2 is withdrawn. It answered nothing of
    game 1: resumed, game 1's goal waits and is counted. Before, the reopen of scoresheet 2 kept what scoresheet 1's owned, and game 1's
    goal went to scoresheet 2."""
    k = Clock(number, acked_game_1=False)
    k.ob.on_sheet("S1", board(1))
    k.store(k.put("goal.mark", goal(3)), "applied")
    k.store(k.put("goal.mark", goal(5), epoch=2), "applied")
    b = board(2)
    k.final(b)
    k.ob.on_host_mode("live", pi_game=b)
    k.ob.on_sheet("S1", b)
    assert k.ob.get("owns")["games"] == [1, 2]
    _signed_again_then_s2_named_while_final(k, b)
    assert k.ob.get("owns") is None, "what scoresheet 1's reopen owned is not scoresheet 2's"
    k.ob.on_host_mode("live", pi_game=b)
    k.ob.on_sheet("S2", b)
    assert 1 not in k.ob.get("owns")["games"]
    before = k.ob.lost(1)
    one = k.put("goal.mark", goal(30), epoch=3, number=1)
    assert _held(k, one) and one["id"] not in k.queued(), k.ob.entry(one["id"])
    assert k.ob.lost(1) == before + 1


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_523_r4_finding_1_what_was_held_back_stays_held_and_counted_when_another_scoresheet_is_named_while_final(number):
    """Game 2's goal is held back under scoresheet 1's reopen. Scoresheet 1 signed again, scoresheet 2 named while Final: the goal still
    waits for the next takeover, also when game 2 plays on (no Final scoresheet gets it), and stays counted after that takeover."""
    k, two, b = signed_with_game_2(number, True)
    k.ob.on_sheet("S1", b)
    new = k.put("goal.mark", goal(11), epoch=2)
    assert _held(k, new)
    for e in k.ob.queued():
        k.store(e, "merged")
    before = k.ob.lost(2)
    _signed_again_then_s2_named_while_final(k, b)
    k.ob.plays_on((*b, True))                                       # game 2 in play (HoRelay: the clock runs)
    assert _held(k, new) and new["id"] not in k.queued() and k.ob.lost(2) == before
    k.ob.on_host_mode("live", pi_game=b)                            # scoresheet 2 withdrawn: the next takeover decides it
    assert new["id"] not in k.queued()
    with k.ob._lock:
        missing = {e.get("copy_of") or e["id"] for e in k.ob._missing(2)}
    assert new["id"] in missing, k.ob.entry(new["id"])


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("game_2,tk3", [("periods only", True), ("periods only", False), ("a goal applied", True)],
                         ids=["periods-only-tk3", "periods-only-no-tk3", "a-goal-applied-tk3"])
def test_523_r4_finding_2_withdrawn_twice_a_game_begun_in_the_first_reopen_is_owned_only_by_its_goal_there(number, tk3, game_2):
    """Fail-closed reading (#523): scoresheet 1 (game 1) is withdrawn; "Neues Spiel" in that reopen, game 2 sends to it as before (begun
    after the Final). Signed again and withdrawn again, the game info naming scoresheet 1: game 2 began before this second Final, so it is
    the reopened scoresheet's only where that one holds a goal, penalty, time-out or correction of it the host decided there. With only its
    period start merged there, game 2's goal reaches no scoresheet and is counted (held back), as without the game info (there game 2 is
    the signed scoresheet's game of that host game, X: dropped, shown). Before, with the game info the first Final stayed the mark and the
    goal went to scoresheet 1. A game begun after the second Final still sends as before."""
    k = Clock(number, acked_game_1=False)
    if tk3:
        k.ob.on_sheet("S1", board(1))
    k.store(k.put("goal.mark", goal(3)), "applied")
    k.final(board(1))
    k.ob.on_host_mode("live", pi_game=board(1))
    if tk3:
        k.ob.on_sheet("S1", board(1))
    start = k.store(k.put("period.start", {"period": 1, "gs": 0}, epoch=2), "merged")
    if game_2 == "a goal applied":
        k.store(k.put("goal.mark", goal(7), epoch=2), "applied")
    b = board(2, frames=[{**start, "number": 2}])
    k.final(b)
    k.ob.on_host_mode("live", pi_game=b)
    if tk3:
        k.ob.on_sheet("S1", b)
    assert k.ob.get("reopen") == k.ob.get("game")
    before = k.ob.lost(2)
    g = k.put("goal.mark", goal(11), epoch=2)
    if game_2 == "periods only":
        assert g["id"] not in k.queued() and k.ob.lost(2) == before + 1, k.ob.entry(g["id"])
        assert _held(k, g) or not tk3, k.ob.entry(g["id"])
    else:
        assert k.ob.entry(g["id"])["state"] == "queued" and "wait" not in k.ob.entry(g["id"])
    three = k.put("goal.mark", goal(13), epoch=3)                  # "Neues Spiel" after the second Final
    assert k.ob.entry(three["id"])["state"] == "queued" and "wait" not in k.ob.entry(three["id"])



@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_523_r4_finding_2_the_final_marks_when_it_is_first_seen_not_when_a_welcome_repeats_it(number):
    """Withdrawn, signed again (the Final seen: game 2 on the board), "Neues Spiel" game 3 while the scoresheet is Final; a reconnect's
    welcome says Final again, then the scoresheet is withdrawn again. Game 3 began after that Final: its goal sends as before. Marked
    again at the repeated Final, game 3 would count as of the scoresheet's time and be held."""
    k = Clock(number, acked_game_1=False)
    k.ob.on_sheet("S1", board(1))
    k.store(k.put("goal.mark", goal(3)), "applied")
    k.final(board(1))
    k.ob.on_host_mode("live", pi_game=board(1))
    k.ob.on_sheet("S1", board(1))
    start = k.store(k.put("period.start", {"period": 1, "gs": 0}, epoch=2), "merged")
    k.final(board(2, frames=[{**start, "number": 2}]))
    three = k.put("period.start", {"period": 1, "gs": 0}, epoch=3)
    b3 = board(3, frames=[{**three, "number": 3}])
    k.ob.on_welcome(k.ob.get("relay_epoch"), k.ob.get("relay_last"), 2, number)
    k.ob.on_host_mode("final", pi_game=b3)
    k.ob.on_sheet("S1", b3)
    k.ob.on_host_mode("live", pi_game=b3)
    k.ob.on_sheet("S1", b3)
    g = k.put("goal.mark", goal(13), epoch=3)
    assert k.ob.entry(g["id"])["state"] == "queued" and "wait" not in k.ob.entry(g["id"])

# ---- AC2, end to end: both paths of #523, the panel's count --------------------------------------------------------------------------
def _goal_and_penalty(site):
    site.ok("/api/score", {"team": "guest", "delta": 1})
    site.ok("/api/penalty/add", {"team": "home", "minutes": 2, "number": 17})
    site.engine.autosave(force=True)


def test_523_ac2_withdrawn_signature_seen_live_holds_back_the_resumed_game(clock_site, fake):  # noqa: F811
    """#523 path 1: game 2's entries rejected as Final by the signed scoresheet 1, game 2 resumed, then the clock sees the signature
    withdrawn (``mode`` final, then live). Game 2's new goal and penalty do not reach scoresheet 1; the panel counts them."""
    site = clock_site
    link, relay = game_2_rejected_and_resumed(site, fake, "final", signed=True)
    host_next_game(site, fake, "live", link)                     # the signature withdrawn
    wait_for(lambda: relay.status()["pending"] == 0, what="the period copy sent")
    before, lost = len(fake.stored(link)), relay.status()["lost"]
    _goal_and_penalty(site)
    time.sleep(QUIET_S)
    assert [r["type"] for r in fake.stored(link)[before:]] == [], "game 2's goal and penalty went to game 1's reopened scoresheet"
    assert relay.status()["lost"] == lost + 2, "the panel shows them as not sent"


def test_523_ac2_withdrawn_signature_learnt_after_a_reconnect_holds_back_the_resumed_game(clock_site, fake):  # noqa: F811
    """#523 path 2 (verifier round 3 on PR #521): Final seen, the signature withdrawn while the clock is offline, game 2 resumed; after
    the reconnect (the welcome says live: ``on_host_mode`` Final then live) a goal and a penalty. None of it reaches scoresheet 1."""
    site = clock_site
    fake.v2 = fake.takes_game = True
    link = site.pair("A")
    site.online("A")
    host_next_game(site, fake, "live", link)
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    time.sleep(0.05)
    site.ok("/api/clock/stop")
    relay = site.fields.relay("A")
    wait_for(lambda: relay.status()["pending"] == 0 and fake.stored(link), what="game 1 on the scoresheet")
    for r in fake.stored(link):
        fake.host_result(r["id"], "applied", link_id=link)
    taken = len(fake.stored(link))
    site.ok("/api/reset")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/score", {"team": "home", "delta": 1})
    site.ok("/api/clock/stop")
    site.engine.autosave(force=True)
    wait_for(lambda: relay.status()["pending"] == 0 and len(fake.stored(link)) > taken + 1, what="game 2 on the open scoresheet")
    two = fake.stored(link)[taken:]
    host_next_game(site, fake, "final", link)                    # seen
    for r in two:
        fake.host_result(r["id"], "rejected", "final", link_id=link)
    wait_for(lambda: all(relay.outbox.entry(r["id"])["state"] == "rejected" for r in two), what="game 2 rejected as final")
    fake.offline(link)
    wait_for(lambda: relay.status()["state"] != "online", what="the clock offline")
    fake.host_mode("live", link)                                 # withdrawn while the clock is away
    site.restart()
    site.ok("/api/game/restore", {"id": site.c.get("/api/game/saved").json()["id"]})
    relay = site.fields.relay("A")
    assert relay.status()["apart"] is False
    before = len(fake.stored(link))
    fake.offline(link, False)
    site.online("A")
    synced(site, "A")
    wait_for(lambda: relay.outbox.get("host_mode") == "live", what="the withdrawal, learnt from the welcome")
    assert relay.outbox.get("reopen") == relay.outbox.get("game")
    wait_for(lambda: relay.status()["pending"] == 0, what="the period copy sent")
    stored, lost = len(fake.stored(link)), relay.status()["lost"]
    _goal_and_penalty(site)
    time.sleep(QUIET_S)
    assert [r["type"] for r in fake.stored(link)[stored:]] == [], "game 2's goal and penalty went to game 1's reopened scoresheet"
    assert all(r["type"] in ("period.start", "period.end") for r in fake.stored(link)[before:])
    assert relay.status()["lost"] == lost + 2, "the panel shows them as not sent"


def test_523_verifier_finding_1_a_new_game_after_the_final_reaches_the_next_scoresheet_without_the_game_info(clock_site, fake):  # noqa: F811
    """Verifier on PR #539, finding 1 end to end. hockey-online production runs without tk.v3 (TK_RELAY_V3 off): no game info, so
    ``reopen`` lasts until the next takeover. The clock sees scoresheet A Final and goes offline; the host takes over to scoresheet B,
    which goes live; the clock does "Neues Spiel" and reconnects (the welcome says live: final, then live), then a goal and a penalty.
    They go to scoresheet B, as on main; held back, a whole game's goals were lost."""
    site = clock_site
    fake.v2 = fake.takes_game = True                             # no tk.v3
    link = site.pair("A")
    site.online("A")
    host_next_game(site, fake, "live", link)
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    time.sleep(0.05)
    site.ok("/api/clock/stop")
    relay = site.fields.relay("A")
    wait_for(lambda: relay.status()["pending"] == 0 and fake.stored(link), what="game 1 on scoresheet A")
    for r in fake.stored(link):
        fake.host_result(r["id"], "applied", link_id=link)
    host_next_game(site, fake, "final", link)                    # A signed, seen
    a = fake.room(link).game
    fake.offline(link)
    wait_for(lambda: relay.status()["state"] != "online", what="the clock offline")
    fake.host_mode("live", link)                                 # B took the link over, live (unseen)
    site.ok("/api/reset")                                        # "Neues Spiel" while offline
    site.ok("/api/pregame/begin")
    fake.offline(link, False)
    site.online("A")
    wait_for(lambda: relay.outbox.get("host_mode") == "live", what="the takeover, learnt from the welcome")
    assert relay.outbox.get("reopen") == relay.outbox.get("game"), "final, then live: the clock cannot tell B from A reopened"
    site.ok("/api/clock/start")
    _goal_and_penalty(site)
    site.ok("/api/clock/stop")
    site.engine.autosave(force=True)
    wait_for(lambda: {"goal.mark", "penalty.start"} <= {t for g, _, _, t, _ in fake.stored_games(link) if g > a},
             what="the new game's goal and penalty on scoresheet B")
    wait_for(lambda: relay.status()["pending"] == 0, what="all of it sent")
    assert relay.status()["lost"] == 0


# ---- the walk's gaps (verifier round 4 on PR #539): the old X held, an owned game after a second withdrawal, end to end ------------
def _two_games_on_scoresheet_1(site, fake, game_1_goal, tk3=False):
    """Game 1 (its period start, a goal too where ``game_1_goal``) on scoresheet 1, then "Neues Spiel": game 2, its period start and a
    goal; the host applies all of it while the scoresheet is live. ``tk3``: the game info names scoresheet 1 from the start."""
    fake.v2 = fake.takes_game = True
    fake.v3 = tk3
    link = site.pair("A")
    site.online("A")
    relay = site.fields.relay("A")
    host_next_game(site, fake, "live", link)
    if tk3:
        wait_for(lambda: fake.room(link).version == 3, what="tk.v3")
        fake.host_game_info(info(1, team("EV Nordstadt"), team("EC Suedhafen"), game=GAME_A), link_id=link)
        wait_for(lambda: (relay.outbox.get("sheet") or {}).get("id") == GAME_A, what="the game info naming scoresheet 1")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    time.sleep(0.05)
    if game_1_goal:
        site.ok("/api/score", {"team": "home", "delta": 1})
    site.ok("/api/clock/stop")
    wait_for(lambda: relay.status()["pending"] == 0 and len(fake.stored(link)) >= 1 + game_1_goal, what="game 1 on scoresheet 1")
    taken = len(fake.stored(link))
    site.ok("/api/reset")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/score", {"team": "home", "delta": 1})
    site.ok("/api/clock/stop")
    site.engine.autosave(force=True)
    wait_for(lambda: relay.status()["pending"] == 0 and any(r["type"] == "goal.mark" for r in fake.stored(link)[taken:]),
             what="game 2's goal on scoresheet 1")
    _apply(fake, link, relay)
    return link, relay


def _apply(fake, link, relay):
    for r in fake.stored(link):
        if r["status"] is None:
            fake.host_result(r["id"], "applied", link_id=link)
    wait_for(lambda: all(relay.outbox.entry(r["id"])["state"] == "applied" for r in fake.stored(link)), what="the host's results")


def test_523_ac6_end_to_end_the_old_x_with_only_periods_on_the_reopened_scoresheet_holds_its_goal(clock_site, fake):  # noqa: F811
    """Scoresheet 1 holds game 1's period start only and applied game 2's goal; game 2 discarded ("Verwerfen"), game 1 resumed ("Spiel
    fortsetzen"), still on the scoresheet's time; signed and withdrawn. Nothing says the scoresheet is game 1's (the old X: AC6), so game
    1's goal reaches no scoresheet and the panel counts it; game 1 is not held apart (#442), the reopen holds it. The walk never checks
    this: it leaves the old X out of what it holds back."""
    site = clock_site
    link, relay = _two_games_on_scoresheet_1(site, fake, game_1_goal=False)
    saved = site.c.get("/api/game/saved").json()
    r = site.c.request("DELETE", "/api/game/saved", json={"id": saved["id"], "live": True})
    assert r.status_code == 200, r.text
    offer = site.c.get("/api/game/saved").json()
    assert offer and offer.get("replaced"), offer
    site.ok("/api/game/restore", {"id": offer["id"]})
    assert relay.status()["apart"] is False
    host_next_game(site, fake, "final", link)
    host_next_game(site, fake, "live", link)                     # the signature withdrawn
    with site.engine.board.lock:
        one = site.app.state.journal.game
    assert relay.outbox.get("reopen") == relay.outbox.get("game") and one not in relay.outbox.get("owns")["games"]
    wait_for(lambda: relay.status()["pending"] == 0, what="what goes sent")
    before, lost = len(fake.stored(link)), relay.status()["lost"]
    site.ok("/api/score", {"team": "guest", "delta": 1})
    site.engine.autosave(force=True)
    time.sleep(QUIET_S)
    assert relay.status()["apart"] is False
    assert [r["type"] for r in fake.stored(link)[before:]] == [], "game 1's goal went to the reopened scoresheet"
    assert relay.status()["lost"] == lost + 1, "the panel shows it as not sent"


def test_523_ac7_end_to_end_an_owned_game_reaches_the_scoresheet_withdrawn_a_second_time(clock_site, fake):  # noqa: F811
    """The game info names scoresheet 1, which applied a goal of game 1 and of game 2 (on the board): it owns both. Withdrawn, game 2's
    next goal reaches it; signed again and withdrawn again, no takeover between: game 2's next goal reaches it again, not held, not
    counted (AC5, AC7). The walk never checks this: it expects nothing of a game after a withdrawal."""
    site = clock_site
    link, relay = _two_games_on_scoresheet_1(site, fake, game_1_goal=True, tk3=True)
    with site.engine.board.lock:
        two = site.app.state.journal.game
    for n in (1, 2):
        host_next_game(site, fake, "final", link)
        host_next_game(site, fake, "live", link)                 # withdrawn (again)
        assert relay.outbox.get("reopen") == relay.outbox.get("game") and two in relay.outbox.get("owns")["games"]
        wait_for(lambda: relay.status()["pending"] == 0, what="what goes sent")
        before, lost = len(fake.stored(link)), relay.status()["lost"]
        site.ok("/api/score", {"team": "guest", "delta": 1})
        site.engine.autosave(force=True)
        wait_for(lambda: [r["type"] for r in fake.stored(link)[before:]] == ["goal.mark"],
                 what=f"game 2's goal on the scoresheet withdrawn {n} times")
        assert relay.status()["lost"] == lost
        _apply(fake, link, relay)


# ---- #603: a rollback inside a reopen -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_603_ac1_an_owns_superseded_by_a_final_only_an_older_build_saw_is_not_reused(v199, tmp_path, number):
    """This build begins a reopen owning games 1 and 2; rolled back, 2.0.1 (the outbox code of 1.9.9) sees the next Final and the
    game info naming scoresheet 2; this build again: that scoresheet withdrawn owns nothing of the record kept before, so game 1's
    goal waits and is counted."""
    path = tmp_path / "ob.json"
    assert ho_outbox_phases.here("resheet-s2", "1", path, number)["owns"] == [1, 2]
    ho_outbox_phases.run(v199, "resheet-s2", "2", path, number)
    got = ho_outbox_phases.here("resheet-s2", "3", path, number)
    assert got["states"] == [["goal.mark", "refused", "final", True]] and got["lost"] == 1, got
    assert 1 not in got["owns"]


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("seq", ["resheet-s1", "resheet-named-late"])
def test_603_ac2_a_clock_that_stayed_on_this_build_keeps_its_owns_across_restarts(tmp_path, seq, number):
    """The same scoresheet signed again, restarts in between, no older build: what the reopen owned stays owned (#523 AC7), also when
    the game info names the scoresheet for the first time while it is Final."""
    path = tmp_path / "ob.json"
    for phase in ("1", "2"):
        ho_outbox_phases.here(seq, phase, path, number)
    assert Outbox(path).get("owns")["games"] == [1, 2], "read on after a restart while Final"
    got = ho_outbox_phases.here(seq, "3", path, number)
    assert got["states"] == [["goal.mark", "queued", None, False]] and got["owns"] == [1, 2], got


# ---- #604: another scoresheet named while Final -----------------------------------------------------------------------------------
@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_604_ac1_a_new_entry_of_a_held_game_stays_held_after_s2_is_named_while_final(number):
    """Game 2 is held under scoresheet 1's reopen; scoresheet 1 signed again, scoresheet 2 named while Final: game 2's next goal waits
    and is counted, not queued (in flight while scoresheet 2 is withdrawn, the host would apply it there). Across a restart too: the
    hold is what this build saved."""
    k, two, b = signed_with_game_2(number, True)
    k.ob.on_sheet("S1", b)
    assert _held(k, k.put("goal.mark", goal(11), epoch=2))
    for e in k.ob.queued():
        k.store(e, "merged")
    _signed_again_then_s2_named_while_final(k, b)
    before = k.ob.lost(2)
    later = k.put("goal.mark", goal(12), epoch=2)
    assert _held(k, later) and later["id"] not in k.queued(), k.ob.entry(later["id"])
    assert k.ob.lost(2) == before + 1
    assert k.ob.get("owns")["games"] == [] and k.ob.get("owns")["final"] == "S2"


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_604_ac1_the_hold_is_read_back_from_the_outbox_file_after_a_restart(monkeypatch, tmp_path, number):
    """The same with an outbox on a file, read anew after scoresheet 2 is named while Final: game 2's next goal still waits."""
    path = tmp_path / "ob.json"
    monkeypatch.setattr("test_horelay_next_sheet_proof_451.Outbox", lambda _none: Outbox(path))
    k, two, b = signed_with_game_2(number, True)
    k.ob.on_sheet("S1", b)
    _signed_again_then_s2_named_while_final(k, b)
    k.ob = Outbox(path)                                             # the restart
    k.ob.on_welcome(k.ob.get("relay_epoch"), k.ob.get("relay_last"), 2, number)
    before = k.ob.lost(2)
    later = k.put("goal.mark", goal(12), epoch=2)
    assert _held(k, later) and later["id"] not in k.queued(), k.ob.entry(later["id"])
    assert k.ob.lost(2) == before + 1
    assert k.ob.get("owns")["games"] == [] and k.ob.get("owns")["final"] == "S2"


# ---- #594 case 1 (D41): "Spiel fortsetzen" back to a game the reopened scoresheet owns ----------------------------------------------
@pytest.mark.parametrize("game_1_goal", [True, False], ids=["owned", "periods-only"])
def test_594_ac2_a_resumed_game_the_reopened_scoresheet_owns_reaches_it(clock_site, fake, game_1_goal):  # noqa: F811
    """Game 1 and game 2 on scoresheet 1, signed and withdrawn with game 2 on the board (X); then back to game 1. Where scoresheet 1
    holds game 1's goal it owns game 1 and its next goal goes there; with periods only it stays held apart and is counted."""
    site = clock_site
    link, relay = _two_games_on_scoresheet_1(site, fake, game_1_goal=game_1_goal)
    host_next_game(site, fake, "final", link)
    host_next_game(site, fake, "live", link)                     # the signature withdrawn, game 2 on the board
    saved = site.c.get("/api/game/saved").json()
    r = site.c.request("DELETE", "/api/game/saved", json={"id": saved["id"], "live": True})
    assert r.status_code == 200, r.text
    site.ok("/api/game/restore", {"id": site.c.get("/api/game/saved").json()["id"]})
    with site.engine.board.lock:
        one = site.app.state.journal.game
    assert relay.outbox.get("reopen") == relay.outbox.get("game")
    assert (one in relay.outbox.get("owns")["games"]) is game_1_goal
    assert relay.status()["apart"] is not game_1_goal
    wait_for(lambda: relay.status()["pending"] == 0, what="what goes sent")
    before, lost = len(fake.stored(link)), relay.status()["lost"]
    site.ok("/api/score", {"team": "guest", "delta": 1})
    site.engine.autosave(force=True)
    if game_1_goal:
        wait_for(lambda: "goal.mark" in [r["type"] for r in fake.stored(link)[before:]], what="game 1's goal on scoresheet 1")
        assert relay.status()["lost"] == lost
    else:
        time.sleep(QUIET_S)
        assert [r["type"] for r in fake.stored(link)[before:]] == [], "game 1's goal went to the reopened scoresheet"
        assert relay.status()["lost"] == lost + 1, "the panel shows it as not sent"


# ---- #594 case 2 (D41): not sent --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_594_ac1_case_2_the_signed_game_carrying_on_stays_unsent_at_a_second_withdrawal(number):
    """Without tk.v3: game 1, which scoresheet 1 holds a goal of and owns, carries on on the board in its own journal epoch.
    Withdrawn twice, its next goal is counted and not sent ("X stays")."""
    k = Clock(number, acked_game_1=False)
    k.store(k.put("goal.mark", goal(3)), "applied")
    b = board(1)
    for _ in range(2):
        k.final(b)
        k.ob.on_host_mode("live", pi_game=b)
    assert k.ob.get("owns")["games"] == [1]
    before = k.ob.lost(1)
    one = k.put("goal.mark", goal(12))
    assert k.ob.entry(one["id"])["state"] == "refused" and one["id"] not in k.queued(), k.ob.entry(one["id"])
    assert k.ob.lost(1) == before + 1
