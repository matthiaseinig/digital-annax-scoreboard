"""#203 review at c715fec, decided rules (owner: "as in hockey-online"; a 10 is never hidden behind another player's 2):
1 a 10 without a minor of its own prefers a lamp whose row has no minor, then the lowest free lamp;
2 a call (same team, same player, same game second, any order) links a 10 to every time penalty of that call: the 10
  starts when the last of them ends (hockey-online disciplinaryStart);
3 two 10s in one call: the second starts when the first ends (hockey-online servesBefore);
4 lamps: (a) a running 10 of a player with a minor on a row takes that row's lamp, (b) the other lamps go to the running
  10s by start time, (c) a waiting 10 takes the lamp beside its player's minor only if no running 10 needs it;
5 a same-second join keeps an operator time edit of the 10."""
import itertools
import json

import pytest
from clock_fakes import faceoff_after_event  # noqa: F401 (the fixture)

from stadionuhr.engine import Engine
from stadionuhr.state import Scoreboard

# #355: a penalty or a goal stops the running clock. These rules are about penalty timing on a running clock, so
# each such entry is followed by the faceoff at the same instant, at the test's own time (tests/clock_fakes.py, #363)
pytestmark = pytest.mark.usefixtures("faceoff_after_event")


def run(board, start, seconds, step=0.5):
    t = start
    while t < start + seconds - 1e-9:
        t += step
        board.tick(now=t)
    return t


def started(board, now=0.0):
    board.clock.start(now=now)
    board._last_elapsed = board.clock.elapsed(now)
    return now


def lamps(b, team="home"):
    """Per lamp: (number, waiting, lit) or None."""
    return [(r["number"], r["waiting"], r["lamp"]) if r["remaining"] > 0 else None
            for r in b.snapshot()[team]["misconduct_rows"]]


def tens(b, team="home"):
    """Every 10 of the team: (number, whole seconds left, waiting, lamp index or None), lamps first."""
    s = b.snapshot()[team]
    out = [(r["number"], round(r["remaining"]), r["waiting"], i) for i, r in enumerate(s["misconduct_rows"]) if r["remaining"] > 0]
    return out + [(p["number"], round(p["remaining"]), p["waiting"], None) for p in s["queued_penalties"] if p["misconduct"]]


def ten_of(b, number, team="home"):
    found = [x for x in tens(b, team) if x[0] == number]
    assert len(found) == 1, found
    return found[0]


def slots(b, team="home"):
    return [p["number"] if p["remaining"] > 0 else None for p in b.snapshot()[team]["penalties"]]


def rows(b, team="home"):
    return Engine._board_rows(b.team(team))


KINDS = {"2": dict(minutes=2), "5": dict(minutes=5), "10": dict(minutes=10)}


def add(b, kind, number, team="home"):
    kw = dict(KINDS[kind])
    b.add_penalty(team, kw.pop("minutes"), number, **kw)


# ---- rule 1: a 10 without a minor of its own prefers a row without a minor when it gets a lamp; a running 10 keeps its
# lamp (#249: no digits on the rows, so a lamp never jumps to another running 10) ----------------------------------------

def test_rule1_a_running_10_keeps_its_lamp_when_a_foreign_minor_takes_its_row():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 5)
    t = run(b, t, 5)
    b.add_penalty("home", 2, 9)                       # takes row 1 (the first free slot)
    assert slots(b) == [9, None]
    assert lamps(b) == [(5, False, True), None]       # #5's 10 stays on lamp 1 (#249: a lamp alone, no digits to hide)
    assert rows(b) == ("2", "")
    assert b._replay_matches()


def test_rule1_running_10s_keep_their_lamps_when_a_minor_comes():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 5)
    t = run(b, t, 5)
    b.add_penalty("home", 10, 6)
    t = run(b, t, 5)
    b.add_penalty("home", 2, 9)
    assert [l[0] for l in lamps(b)] == [5, 6]         # #249: both keep their lamps
    assert rows(b) == ("2", "")


def test_rule1_with_no_row_free_of_minors_the_lowest_free_lamp():
    b = Scoreboard()
    b.add_penalty("home", 2, 1)
    b.add_penalty("home", 2, 2)
    b.add_penalty("home", 10, 5)
    assert lamps(b) == [(5, False, True), None]


# ---- rule 2: a call links a 10 to every time penalty of it -------------------------------------------------------------

@pytest.mark.parametrize("order", list(itertools.permutations(["2", "5", "10"])))
def test_rule2_2_5_and_10_of_one_call_the_10_starts_after_the_5(order):
    b = Scoreboard()
    t = started(b)
    for kind in order:
        add(b, kind, 7)
    t = run(b, t, 130)
    five = slots(b).index(7)
    assert ten_of(b, 7) == (7, 600, True, five)       # waits beside the 5, dark
    assert rows(b)[five] == "3" and rows(b)[1 - five] == ""
    t = run(b, t, 200)                                 # 5:30: the 5 ended at 5:00
    number, left, waiting, lamp = ten_of(b, 7)
    assert not waiting and 569 <= left <= 571
    assert b._replay_matches()


def test_rule2_a_2_plus_10_and_another_2_of_the_player_in_that_second_the_10_waits_for_both():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 3)
    b.add_penalty("home", 2, 4)
    t = run(b, t, 60)
    b.add_penalty("home", 2, 11, misconduct=True)     # both rows taken: the 2 waits in the reserve
    b.add_penalty("home", 2, 11)                      # same second: the same call
    t = run(b, t, 125)                                 # 3:05: both 2s of #11 run (2:00 to 4:00)
    assert slots(b) == [11, 11]
    assert ten_of(b, 11)[2] is True
    t = run(b, t, 85)                                  # 4:30: both 2s ended at 4:00
    number, left, waiting, lamp = ten_of(b, 11)
    assert not waiting and 569 <= left <= 571
    assert b._replay_matches()


def test_rule2_a_2_plus_2_and_a_10_of_one_call_the_10_starts_after_both_minors():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 7, double=True)
    b.add_penalty("home", 10, 7)
    t = run(b, t, 200)
    assert ten_of(b, 7)[2] is True
    t = run(b, t, 60)                                  # 4:20
    assert not ten_of(b, 7)[2] and 579 <= ten_of(b, 7)[1] <= 581


def test_rule2_a_minor_of_the_player_in_another_second_is_another_call():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 7, misconduct=True)
    t = run(b, t, 5)
    b.add_penalty("home", 2, 7)                       # 0:05: another call, it does not delay the 10
    t = run(b, t, 130)                                 # 2:15: the 10 began at 2:00
    number, left, waiting, lamp = ten_of(b, 7)
    assert not waiting and 584 <= left <= 586


def test_rule2_a_minor_of_another_player_in_that_second_is_another_call():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 7)
    b.add_penalty("home", 2, 8)
    t = run(b, t, 10)
    assert not ten_of(b, 7)[2] and 589 <= ten_of(b, 7)[1] <= 591


def test_rule2_a_numberless_10_joins_no_call():
    b = Scoreboard()
    b.add_penalty("home", 2, None)
    b.add_penalty("home", 10, None)
    assert [x[2] for x in tens(b)] == [False]


# ---- rule 3: two 10s of one call serve one after the other --------------------------------------------------------------

def test_rule3_two_10s_of_one_call_the_second_starts_when_the_first_ends():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 7)
    b.add_penalty("home", 10, 7)
    t = run(b, t, 30)
    assert sorted((x[1], x[2]) for x in tens(b)) == [(570, False), (600, True)]
    assert rows(b) == ("", "")                        # #249: no 10 on a row, running or waiting
    t = run(b, t, 600)                                 # 10:30: the first ended at 10:00
    assert [(x[1], x[2]) for x in tens(b)] == [(570, False)]
    assert b._replay_matches()


def test_rule3_a_2_plus_10_and_a_second_10_of_the_call_one_after_the_other():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 7, misconduct=True)
    b.add_penalty("home", 10, 7)
    t = run(b, t, 130)                                 # 2:10: the first 10 began at 2:00, the second waits for it
    assert sorted((x[1], x[2]) for x in tens(b)) == [(590, False), (600, True)]
    t = run(b, t, 600)                                 # 12:10: the second began at 12:00
    assert [(x[1], x[2]) for x in tens(b)] == [(590, False)]
    assert b._replay_matches()


def test_rule3_a_10_entered_before_the_2_plus_10_of_its_call_serves_first():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 7)
    first = b.home.mis_meta[0]["mid"]
    b.add_penalty("home", 2, 7, misconduct=True)
    assert all(x[2] for x in tens(b))                  # both wait for the 2 of the call
    t = run(b, t, 130)
    running = [m for i, m in enumerate(b.home.mis_meta) if b.home.lamp(i)]
    assert [m["mid"] for m in running] == [first]
    assert sorted((x[1], x[2]) for x in tens(b)) == [(590, False), (600, True)]


def test_rule3_clearing_the_first_10_starts_the_second():
    b = Scoreboard()
    started(b)
    b.add_penalty("home", 10, 7)
    b.add_penalty("home", 10, 7)
    row = next(i for i in range(2) if b.home.lamp(i))
    b.clear_misconduct("home", row)
    assert [x[2] for x in tens(b)] == [False]


def test_rule3_the_second_10_still_waits_after_a_save_and_load():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 7)
    b.add_penalty("home", 10, 7)
    run(b, t, 10)
    b.clock.stop(now=10.0)
    b2 = Scoreboard()
    b2.import_state(json.loads(json.dumps(b.export_state())))
    assert sorted((x[1], x[2]) for x in tens(b2)) == [(590, False), (600, True)]


def test_rule3_two_2_plus_10s_of_one_player_in_one_second_are_one_call():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 7, misconduct=True)
    b.add_penalty("home", 2, 7, misconduct=True)      # the same second: both 2s run, the 10s follow one after the other
    t = run(b, t, 130)
    assert sorted((x[1], x[2]) for x in tens(b)) == [(590, False), (600, True)]
    t = run(b, t, 600)
    assert [(x[1], x[2]) for x in tens(b)] == [(590, False)]
    assert b._replay_matches()


def test_rule3_a_load_keeps_which_10_of_the_call_serves_first():
    b = Scoreboard()
    b.add_penalty("home", 2, 3)                       # row 1: a foreign minor
    b.add_penalty("home", 10, 7)                      # runs (not counted yet), on lamp 2 (the row without a minor)
    b.add_penalty("home", 10, 7)                      # waits for it, on lamp 1
    assert lamps(b) == [(7, True, False), (7, False, True)]
    b2 = Scoreboard()
    b2.import_state(json.loads(json.dumps(b.export_state())))
    assert lamps(b2) == [(7, True, False), (7, False, True)]


# ---- rule 4: lamp priority -----------------------------------------------------------------------------------------------

def test_rule4_two_running_10s_keep_the_lamps_over_a_waiting_2_plus_10():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 1)
    t = run(b, t, 5)
    b.add_penalty("home", 10, 2)
    t = run(b, t, 5)
    b.add_penalty("home", 2, 7, misconduct=True)
    assert lamps(b) == [(1, False, True), (2, False, True)]    # both running ones keep their lamps (#249)
    assert ten_of(b, 7) == (7, 600, True, None)                 # waits in the reserve
    assert rows(b) == ("2", "")


def test_rule4a_a_running_10_beside_its_players_minor_takes_only_that_lamp():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 1)
    t = run(b, t, 2)
    b.add_penalty("home", 10, 2)
    t = run(b, t, 2)
    b.add_penalty("home", 10, 7)                      # the third running 10: in the reserve
    assert ten_of(b, 7)[3] is None
    t = run(b, t, 2)
    b.add_penalty("home", 2, 7)                       # another call of #7: its 10 runs on and follows the player
    assert slots(b) == [7, None]
    # #249: rule a takes lamp 1 only; #2 keeps lamp 2 (a holder is sticky), #1 has no free lamp and counts in the reserve
    assert lamps(b) == [(7, False, True), (2, False, True)]
    assert ten_of(b, 1)[2:] == (False, None)


def test_rule4c_a_waiting_10_takes_the_lamp_beside_its_minor_when_no_running_10_needs_it():
    b = Scoreboard()
    b.add_penalty("home", 2, 9, misconduct=True)
    b.add_penalty("home", 10, 5)
    assert lamps(b) == [(9, True, False), (5, False, True)]


def test_rule4c_running_10s_take_both_lamps_the_waiting_one_goes_to_the_reserve():
    b = Scoreboard()
    b.add_penalty("home", 2, 9, misconduct=True)
    b.add_penalty("home", 10, 5)
    b.add_penalty("home", 10, 6)
    assert sorted(l[0] for l in lamps(b)) == [5, 6] and all(l[2] for l in lamps(b))
    assert ten_of(b, 9) == (9, 600, True, None)
    assert rows(b) == ("2", "")


def test_rule4c_a_running_10_leaves_the_lamp_beside_a_waiting_10s_minor_when_another_lamp_serves():
    b = Scoreboard()
    b.add_penalty("home", 2, 9, misconduct=True)      # row 1, its 10 waits
    b.add_penalty("home", 2, 3)                       # row 2, a foreign minor without a 10
    b.add_penalty("home", 10, 5)                      # runs: hidden either way, so it takes lamp 2
    assert lamps(b) == [(9, True, False), (5, False, True)]


def test_rule4_after_an_undo_of_a_release_the_running_10s_hold_the_lamps():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 7, misconduct=True)
    b.add_penalty("home", 10, 5)
    t = run(b, t, 5)
    b.goal("guest")                                   # releases #7's 2, its 10 begins
    t = run(b, t, 3)
    b.add_penalty("home", 10, 9)
    t = run(b, t, 3)
    b.undo_release()                                  # #7's 10 waits again
    assert sorted(l[0] for l in lamps(b)) == [5, 9] and all(l[2] for l in lamps(b))
    assert ten_of(b, 7) == (7, 600, True, None)
    assert b._replay_matches()


# ---- rule 5: a same-second join keeps an operator time edit ---------------------------------------------------------------

def test_rule5_a_join_keeps_the_time_typed_for_the_10_on_a_lamp():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 7)
    b.edit_misconduct("home", 0, remaining=300)
    b.add_penalty("home", 2, 7)
    assert ten_of(b, 7) == (7, 300, True, 0)
    t = run(b, t, 150)                                 # 2:30: began at 2:00 with 5:00
    assert not ten_of(b, 7)[2] and 269 <= ten_of(b, 7)[1] <= 271
    assert b._replay_matches()


def test_rule5_a_join_keeps_the_time_typed_for_the_10_in_the_reserve():
    b = Scoreboard()
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
    pid = next(p["pid"] for p in b.snapshot()["home"]["queued_penalties"] if p["number"] == 3)
    b.edit_penalty("home", pid=tuple(pid), remaining=300)
    b.add_penalty("home", 2, 3)
    assert ten_of(b, 3)[1:3] == (300, True)


def test_rule5_a_10_that_counted_part_of_the_second_waits_with_its_whole_time():
    b = Scoreboard()
    b.clock.start(now=0.0)
    b._last_elapsed = 0.0
    run(b, 0.0, 0.2, step=0.1)
    b.add_penalty("home", 10, 7)                      # at 0:00.2
    run(b, 0.2, 0.5, step=0.1)
    b.add_penalty("home", 2, 7)                       # at 0:00.7: the same game second
    assert ten_of(b, 7)[1:3] == (600, True)
    assert b._replay_matches()


# ---- undo of a release with two 10s of one call -------------------------------------------------------------------------

def test_undo_release_puts_each_10_of_the_call_back_with_its_own_time():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 7, misconduct=True)
    mid = next(m["mid"] for m in b.home.mis_meta if m["number"] == 7)       # the 10 of the 2+10
    b.add_penalty("home", 10, 7)
    first = next(i for i in range(2) if b.home.mis_meta[i]["mid"] == mid)
    b.edit_misconduct("home", first, remaining=300)
    t = run(b, t, 5)
    b.goal("guest")                                   # #7's 2 released: the first 10 begins with 5:00
    t = run(b, t, 3)
    assert sorted((x[1], x[2]) for x in tens(b)) == [(297, False), (600, True)]
    b.undo_release()
    assert sorted((x[1], x[2]) for x in tens(b)) == [(300, True), (600, True)]
    assert b._replay_matches()


def test_undo_release_matches_each_10_by_its_id_whatever_lamp_it_is_on():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 5, 3)                       # row 1: a 5, never released by a goal
    b.add_penalty("home", 2, 7, misconduct=True)      # row 2
    mid = next(m["mid"] for m in b.home.mis_meta if m["number"] == 7)
    b.add_penalty("home", 10, 7)                      # the second 10 of the call takes lamp 1, the first sits on lamp 2
    first = next(i for i in range(2) if b.home.mis_meta[i]["mid"] == mid)
    assert first == 1
    b.edit_misconduct("home", first, remaining=300)
    t = run(b, t, 5)
    b.goal("guest")                                   # releases #7's 2: the first 10 begins with 5:00
    t = run(b, t, 3)
    b.undo_release()
    assert sorted((x[1], x[2]) for x in tens(b)) == [(300, True), (600, True)]


# ---- what the review mutants showed --------------------------------------------------------------------------------------

def test_a_renumbered_minor_stays_in_its_call_when_the_call_grows():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 7, double=True, misconduct=True)    # 2+2+10: the 10 waits 4:00
    b.edit_penalty("home", 0, number=8, set_number=True)          # a correction: the minor stays in its call
    b.add_penalty("home", 2, 7, misconduct=True)                  # the same second: one call
    t = run(b, t, 130)
    assert all(x[2] for x in tens(b))                  # the 2+2 runs on: no 10 of the call counts yet
    t = run(b, t, 120)                                 # 4:10: the first 10 began at 4:00
    assert sorted((x[1], x[2]) for x in tens(b)) == [(590, False), (600, True)]


def test_the_second_10_begins_at_the_expiry_of_the_first_also_after_a_long_step():
    b = Scoreboard()
    b.add_penalty("home", 10, 7)
    b.add_penalty("home", 10, 7)
    row = next(i for i in range(2) if b.home.lamp(i))
    b.edit_misconduct("home", row, remaining=10)
    b._last_elapsed = 15.0
    b._advance_penalties(15.0, 0.0, 15.0)               # one step 5 s past the expiry of the first 10
    assert [(x[1], x[2]) for x in tens(b)] == [(595, False)]


def test_the_reserve_lists_running_10s_before_waiting_ones():
    b = Scoreboard()
    b.add_penalty("home", 2, 9, misconduct=True)
    for n in (5, 6, 8):
        b.add_penalty("home", 10, n)
    assert [(p["number"], p["waiting"]) for p in b.snapshot()["home"]["queued_penalties"]] == [(8, False), (9, True)]


def test_a_10_of_the_call_of_a_released_minor_waits_for_it_after_the_undo():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 7)
    b.goal("guest")                                   # releases #7's 2
    b.add_penalty("home", 10, 7)                      # the same second: the call of that 2; it counts (the 2 is over)
    assert ten_of(b, 7)[2] is False
    b.undo_release()                                  # the 2 is back: its 10 waits for it
    assert ten_of(b, 7)[1:3] == (600, True)
    t = run(b, t, 130)
    assert not ten_of(b, 7)[2] and 589 <= ten_of(b, 7)[1] <= 591
    assert b._replay_matches()
