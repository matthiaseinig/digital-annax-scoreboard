"""#203 review: lamps follow the player at all times (also for running 10s), the board's digits and its lit lamp share a
row, the 10s are placed again after every change that can free or block one, an undo resets only the 10s of the
released penalty's call; an invariant fuzz over random operator actions (rules 1 to 3) and tests that fail on mutants of
the reserve list (a 2+10 whose 2 ends in the reserve, the lamp order, the strength forecast, the relay journal, the
undo of a release, the clock set fallback)."""
import math
import random

import pytest
from clock_fakes import faceoff_after_event  # noqa: F401 (the fixture)

from stadionuhr.engine import Engine
from stadionuhr.journal_events import penalty_rows
from stadionuhr.state import Scoreboard, Team, penalty_display

# #355: a penalty or a goal stops the running clock. These rules are about penalty timing on a running clock, so
# each such entry is followed by the faceoff at the same instant, at the test's own time (tests/clock_fakes.py, #363)
pytestmark = pytest.mark.usefixtures("faceoff_after_event")


def run(board, start, seconds, step=0.5):
    t = start
    while t < start + seconds:
        t += step
        board.tick(now=t)
    return t


def started(board, now=0.0):
    board.clock.start(now=now)
    board._last_elapsed = board.clock.elapsed(now)
    return now


def lamps(b, team="home"):
    return [(r["number"], r["waiting"], r["lamp"]) for r in b.snapshot()[team]["misconduct_rows"]]


def reserve(b, team="home"):
    return [(p["number"], p["misconduct"], p["waiting"]) for p in b.snapshot()[team]["queued_penalties"]]


def slots(b, team="home"):
    return [p["number"] if p["remaining"] > 0 else None for p in b.snapshot()[team]["penalties"]]


# ---- the invariants (decided rules 1 to 4, #203 review at c715fec) ------------------------------------------------------
def check_invariants(b, where=""):
    for side in ("home", "guest"):
        t = b.team(side)
        # every 10: (number, chain, running, rank, lamp or None), rank as Team.arrange ranks running ones
        def key(t0, t0_period, period, at, ident):     # (start period, start), (entry period, entry second), entry
            return ((-1 if t0_period is None else t0_period, t0), (-1 if period is None else period, -1 if at is None else at),
                    ident or (0, 0))

        tens = [(t.mis_meta[i]["number"], t.mis_meta[i].get("chain"), t.lamp(i),
                 key(t.mis_meta[i]["t0"], t.mis_meta[i].get("t0_period"), t.mis_meta[i].get("period"), t.mis_meta[i].get("at"),
                     t.mis_meta[i]["mid"]), i)
                for i in range(2) if t.misconducts[i] > 0]
        tens += [(q.number, q.chain, not t.ten_blocked(q), key(q.t0, q.t0_period, q.period, q.at, q.pid), None)
                 for q in t.queue if q.ten and q.active]
        res = [x for x in tens if x[4] is None]
        on = {x[4]: x for x in tens if x[4] is not None}
        dark = [t.lamp_gap[i] > 0 for i in range(2)]     # #249: a lamp in its gap after an expiry holds no 10
        for i in range(2):
            assert not (dark[i] and i in on), (where, side, "a 10 on a lamp in its dark gap", i, tens)

        def beside(x, r):
            s_ = t.penalties[r]
            return s_.active and Team._same(x[0], x[1], s_.number, s_.chain)

        def owned(i):            # 4a: lamp i holds a running 10 of the player whose minor is on row i
            return i in on and on[i][2] and beside(on[i], i)

        for x in tens:
            mine = [r for r in range(2) if beside(x, r)]
            if not mine:
                continue
            r = mine[0]               # the first row of the player
            # 4a: a running 10 of the player with a minor on row r: lamp r holds one of that player's running 10s
            if x[2]:
                assert owned(r) or dark[r], (where, side, "4a: running 10 not beside its player's minor", r, tens)
            # 4c: a waiting 10 of the player with a minor on row r is on lamp r, unless lamp r holds a 10 of that player
            # or a running 10 that needs it (it is owned, or the other lamp holds a running 10 too or a 10 beside its
            # own player's minor, or is in its gap after an expiry: #249, the holder has no free lamp to move to)
            elif not dark[r] and not (r in on and beside(on[r], r)) and not (x[4] is not None and x[4] in mine):
                o = on.get(1 - r)
                assert r in on and on[r][2] and (owned(r) or dark[1 - r] or (o is not None and (o[2] or beside(o, 1 - r)))), (
                    where, side, "4c: waiting 10 kept off the lamp beside its minor", r, tens)
        # no free lamp while a 10 is in the reserve; no running 10 in the reserve while a lamp holds a waiting 10
        if res:
            assert all(i in on or dark[i] for i in range(2)), (where, side, "reserve 10 with a free lamp", tens)
        if any(x[2] for x in res):
            assert all(x[2] for x in on.values()), (where, side, "4b: running 10 without a lamp, a waiting one has one", tens)
        # 4b: no longer "a lamp not owned by 4a shows a running 10 that began no later than every running 10 of the
        # reserve": #249 makes a lamp holder sticky (only rule a moves it), so a 10 that began later keeps its lamp; a
        # lamp that frees goes to the first of the reserve. tests/test_misconduct_249_property.py checks the moves.
        # (#203 rule 1, a 10 never hidden behind another player's 2 while a row is free, was about its digits on the
        # rows: #249 shows a 10 by its lamp alone and a running 10 keeps its lamp)
        # rule 3: one 10 of a call counts at a time
        for c in {x[1] for x in tens if x[1] is not None}:
            assert sum(1 for x in tens if x[1] == c and x[2]) <= 1, (where, side, "rule 3: two 10s of one call count", tens)
        # the board rows show the minors and majors only, never a 10 (#249: a 10 is its lamp alone)
        rows = Engine._board_rows(t)
        for i in range(2):
            want = penalty_display(t.penalties[i].remaining) if t.penalties[i].active and not t.penalties[i].hold else ""   # #387: held rows are blank
            assert rows[i] == want, (where, side, "a board row shows something else than its minor", rows, i)
        assert t.strength_penalties() == sum(p.active and not p.hold for p in t.penalties)


def test_f1_a_running_10_follows_its_player_whatever_the_clock_did():
    for run_clock in (True, False):
        b = Scoreboard()
        t = started(b)
        b.add_penalty("home", 10, 5)
        if run_clock:
            t = run(b, t, 10)
        b.add_penalty("home", 2, 3)
        b.add_penalty("home", 2, 5)                  # another game second or not: #5's minor is on row 2
        if not run_clock:
            pass
        assert slots(b) == [3, 5] and lamps(b)[1][0] == 5, run_clock
        check_invariants(b)


def test_f1_a_foreign_10_moves_to_the_other_lamp():
    b = Scoreboard()
    b.add_penalty("home", 10, 5)                     # lamp 1
    b.add_penalty("home", 2, 9)                      # row 1
    b.add_penalty("home", 10, 9)                     # same second: one call, waits; its lamp is beside its 2
    assert [l[0] for l in lamps(b)] == [9, 5]
    check_invariants(b)


def test_f2_the_10_is_its_lamp_alone_and_the_minor_keeps_its_row():
    b = Scoreboard()
    b.add_penalty("home", 10, 5)                     # lamp 1, row 1 free
    b.add_penalty("home", 2, 3)                      # a foreign minor takes row 1: the 10 moves to lamp 2 (rule 1)
    assert Engine._board_rows(b.home) == ("2", "")   # #249: no digits of the 10 on a penalty row, only its lamp
    assert b.home.lamp(0) and not b.home.lamp(1)     # and it keeps its lamp
    check_invariants(b)


def test_f3_undo_release_places_the_10s_again():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 7, misconduct=True)
    b.add_penalty("home", 10, 5)
    t = run(b, t, 5)
    b.goal("guest")                                  # releases #7's 2: its 10 runs
    t = run(b, t, 3)
    b.add_penalty("home", 10, 9)
    t = run(b, t, 3)
    check_invariants(b)
    b.undo_release()                                 # #7's 2 is back, its 10 waits again (rule 4: in the reserve, the
    check_invariants(b)                              # two running 10s keep the lamps)
    assert reserve(b) == [(7, True, True)]
    assert b._replay_matches()
    run(b, t, 3)
    check_invariants(b)


def test_f3_an_edit_to_zero_of_a_reserve_10_by_pid_and_of_a_lamp_places_the_rest_again():
    b = Scoreboard()
    for n in (1, 2, 3, 4):
        b.add_penalty("home", 10, n)
    pid = tuple(b.snapshot()["home"]["queued_penalties"][0]["pid"])
    b.edit_penalty("home", pid=pid, remaining=0)
    assert reserve(b) == [(4, True, False)]
    check_invariants(b)
    b.edit_misconduct("home", 0, remaining=0)
    assert [l[0] for l in lamps(b)] == [4, 2] and reserve(b) == []    # #4 takes the lamp that freed (#249)
    check_invariants(b)


def test_f3_tenmin_off_places_the_reserve_10s():
    b = Scoreboard()
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
    b.set_ten_min_lamp("home", False)                # POST /api/tenmin off
    assert [l[0] for l in lamps(b)] == [3, None] and reserve(b) == []
    check_invariants(b)


def test_f3b_a_10_the_lamp_switch_frees_begins_now_and_ranks_after_the_ones_that_ran():
    """Seeds 95, 426, 510, ... of the invariant fuzz (#206 review): the lamp switch off cleared both rows with
    Team.arrange alone, so a 10 it freed (its call's first 10 was on a cleared lamp) ran without a start time, ranked
    before every running 10 and took a lamp from one that began earlier."""
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 4)
    b.add_penalty("home", 10, 4)                     # the same second: one call, this one waits for the first
    for n in (5, 6, 7):
        b.add_penalty("home", 10, n)
    assert [l[0] for l in lamps(b)] == [4, 5] and reserve(b) == [(6, True, False), (7, True, False), (4, True, True)]
    t = run(b, t, 30)
    b.set_ten_min_lamp("home", False)                # 0:30: lamps cleared, #4's second 10 begins now
    freed = next(q for q in b.home.queue if q.number == 4)
    assert freed.t0 == pytest.approx(30.0) and not b.home.ten_blocked(freed)
    assert sorted(l[0] for l in lamps(b)) == [6, 7] and reserve(b) == [(4, True, False)]
    check_invariants(b)
    assert not b.home.ten_min_manual


def test_f6_a_time_edit_does_not_change_which_10s_hold_the_lamps():
    b = Scoreboard()
    t = started(b)
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
        t = run(b, t, 2)
    b.edit_misconduct("home", 1, remaining=1190)     # a lamp 10 gets more time than the one in the reserve
    b.edit_misconduct("home", 0, remaining=5)
    assert sorted(l[0] for l in lamps(b)) == [1, 2] and reserve(b) == [(3, True, False)]
    check_invariants(b)


def test_f4_undo_of_a_release_resets_only_the_10s_of_the_released_penaltys_call():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 9)
    t = run(b, t, 60)
    b.add_penalty("home", 2, 7, misconduct=True)
    t = run(b, t, 40)
    b.goal("guest")                                  # releases #9 (20 s left), not #7
    t = run(b, t, 100)                               # #7's 2 ended at 180: its 10 counts since then
    before = next(r["remaining"] for r in b.snapshot()["home"]["misconduct_rows"] if r["number"] == 7)
    assert before == pytest.approx(580, abs=1.5)
    b.undo_release()                                 # #9 comes back: #7's 10 is not its call, it keeps counting
    now = next(r for r in b.snapshot()["home"]["misconduct_rows"] if r["number"] == 7)
    assert now["remaining"] == pytest.approx(before, abs=0.1) and not now["waiting"]
    check_invariants(b)


# ---- mutants of the reserve list -------------------------------------------------------------------------------------
def test_m1_the_10_in_the_reserve_whose_2_waits_too_starts_when_that_2_is_taken_away():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 1)
    b.add_penalty("home", 2, 2)
    b.add_penalty("home", 10, 5)
    b.add_penalty("home", 10, 6)
    b.add_penalty("home", 2, 9, misconduct=True)     # its 2 waits in the reserve, so does its 10 (no lamp is free)
    assert [r for r in reserve(b) if r[1]] == [(9, True, True)]
    pid = next(p["pid"] for p in b.snapshot()["home"]["queued_penalties"] if not p["misconduct"])
    b.clear_penalty("home", pid=tuple(pid))
    assert [r for r in reserve(b) if r[1]] == [(9, True, False)]     # no 2 of its call is left: it counts in the reserve
    t = run(b, t, 10)
    ten = next(p for p in b.snapshot()["home"]["queued_penalties"] if p["misconduct"])
    assert ten["remaining"] == pytest.approx(590, abs=1.5)
    check_invariants(b)


def test_m4_a_freed_lamp_goes_to_the_10_that_began_first():
    b = Scoreboard()
    t = started(b)
    for n in (1, 2, 3, 4):
        b.add_penalty("home", 10, n)
        t = run(b, t, 2)
    b.clear_misconduct("home", 0)
    assert sorted(l[0] for l in lamps(b)) == [2, 3] and reserve(b) == [(4, True, False)]
    check_invariants(b)


def test_m5_a_10_in_the_reserve_is_no_penalty_in_the_strength_forecast():
    b = Scoreboard()
    b.add_penalty("home", 10, 5)
    b.add_penalty("home", 10, 6)
    b.add_penalty("home", 10, 7)                      # a 10 in the reserve list
    t = started(b)
    b.add_penalty("home", 2, 1)
    b.add_penalty("home", 2, 2)
    b.add_penalty("home", 2, 3)                       # a minor in the reserve, behind the 10
    assert [q[1] for q in reserve(b)] == [True, False]
    p = b.snapshot()["powerplay"]
    assert (p["home_skaters"], p["next_change_s"]) == (3, 120)    # both minors end, the queued minor takes one: 4 skaters


def test_m6_the_relay_journal_sees_no_10_in_the_reserve():
    b = Scoreboard()
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
    rows = penalty_rows(b)["home"]
    assert rows["queue"] == [] and rows["pids"] == set()
    b.add_penalty("home", 2, 1)
    b.add_penalty("home", 2, 2)
    b.add_penalty("home", 2, 3)
    rows = penalty_rows(b)["home"]
    assert len(rows["queue"]) == 1 and len(rows["pids"]) == 3     # only the minors


def test_m7_undo_of_a_release_resets_the_10_of_its_call_in_the_reserve():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 5)
    b.add_penalty("home", 10, 9)                      # lamps: #5, #9
    t = run(b, t, 2)
    b.add_penalty("home", 2, 9, misconduct=True)      # #9's minor on row 1; its alone 10 keeps lamp 1, the 2+10's 10 waits in the reserve
    assert [r for r in reserve(b) if r[1]] == [(9, True, True)]
    b.goal("guest")                                   # the power-play goal releases #9's 2: the 10 of its call counts
    t = run(b, t, 20)
    assert [r for r in reserve(b) if r[1]] == [(9, True, False)]
    b.undo_release()
    assert [r for r in reserve(b) if r[1]] == [(9, True, True)]
    ten = next(p for p in b.snapshot()["home"]["queued_penalties"] if p["misconduct"])
    assert ten["remaining"] == 600
    run(b, t, 5)
    assert next(p for p in b.snapshot()["home"]["queued_penalties"] if p["misconduct"])["remaining"] == 600


def test_m12_the_capped_fallback_of_a_clock_set_back_gives_a_reserve_10_its_time_back():
    b = Scoreboard()
    t = started(b)
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
    t = run(b, t, 100)
    b.clock.stop(now=t)
    b.import_state(b.export_state())                  # a new checkpoint (a restart): a set before it has no replay
    before = b.snapshot()["home"]["queued_penalties"][0]["remaining"]
    assert before == pytest.approx(500, abs=1.5)
    b.set_clock_display(50)                            # 50 s earlier: the capped fallback gives every counting time 50 s more
    assert b.snapshot()["home"]["queued_penalties"][0]["remaining"] == pytest.approx(550, abs=1.5)


# ---- an invariant fuzz over random operator actions ---------------------------------------------------------------------
KINDS = [dict(minutes=2), dict(minutes=2, double=True), dict(minutes=5), dict(minutes=10), dict(minutes=10),
         dict(minutes=2, misconduct=True), dict(minutes=2, double=True, misconduct=True)]


def fuzz(seed, steps=70):
    rng = random.Random(seed)
    b = Scoreboard()
    t = started(b)
    for k in range(steps):
        side = rng.choice(("home", "guest"))
        tm = b.team(side)
        op = rng.choices(["add", "run", "goal", "undo", "clear_slot", "edit_slot", "clear_mis", "edit_mis", "pid", "off"],
                         [14, 8, 2, 2, 2, 2, 2, 2, 3, 1])[0]
        try:
            if op == "add":
                b.add_penalty(side, number=rng.choice((1, 2, 3, 4, None)), **rng.choice(KINDS))
            elif op == "run":
                t = run(b, t, rng.choice((1, 2, 30, 125)))
            elif op == "goal":
                b.goal(rng.choice(("home", "guest")))
            elif op == "undo":
                b.undo_release()
            elif op == "clear_slot":
                b.clear_penalty(side, slot=rng.randrange(2))
            elif op == "edit_slot":
                b.edit_penalty(side, slot=rng.randrange(2), number=rng.choice((1, 2, 3, 4)), set_number=True)
            elif op == "clear_mis":
                b.clear_misconduct(side, rng.randrange(2))
            elif op == "edit_mis":
                b.edit_misconduct(side, rng.randrange(2), remaining=rng.choice((5, 300, 1190)))
            elif op == "pid":
                q = [p for p in tm.queue if p.pid is not None]
                if q:
                    p = rng.choice(q)
                    if rng.random() < 0.5:
                        b.edit_penalty(side, pid=p.pid, remaining=rng.choice((0, 40, 400)))
                    else:
                        b.clear_penalty(side, pid=p.pid)
            elif op == "off":
                b.set_ten_min_lamp(side, False)          # POST /api/tenmin off
        except ValueError:
            pass
        check_invariants(b, (seed, k, op))


@pytest.mark.parametrize("seed", range(60))
def test_invariant_fuzz_lamps_follow_the_player_the_board_rows_agree_and_the_10s_are_placed(seed):
    fuzz(seed)


def test_m15_a_minor_typed_into_a_slot_with_the_number_of_a_10_moves_that_10_beside_it():
    b = Scoreboard()
    b.add_penalty("home", 10, 5)                     # lamp 1
    b.add_penalty("home", 10, 6)                     # lamp 2
    b.set_penalty("home", 1, 2, 6)                   # #6's minor typed into row 2: the lamps already agree
    assert [l[0] for l in lamps(b)] == [5, 6]
    b.set_penalty("home", 0, 2, 6)                   # a minor for #6 on row 1 too (first row wins): #6's 10 moves to lamp 1
    assert [l[0] for l in lamps(b)] == [6, 5]
    check_invariants(b)
