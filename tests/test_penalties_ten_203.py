"""#203: a 10 sits beside its own player's row, the reserve holds waiting 10s, a third 10 waits instead of overwriting.
#249: the XD board shows a 10 by its lamp only, never on a penalty row; a lamp whose 10 expired is dark for 10 s."""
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


def slots(b, team="home"):
    return [p["number"] if p["remaining"] > 0 else None for p in b.snapshot()[team]["penalties"]]


def queue(b, team="home"):
    return [(p["number"], p["misconduct"]) for p in b.snapshot()[team]["queued_penalties"]]


def board_rows(b, team="home"):
    return Engine._board_rows(b.team(team))


# ---- the owner scenario ----------------------------------------------------------------------------------------------

def test_owner_scenario_the_10_shares_the_row_of_its_player():
    b = Scoreboard()
    b.add_penalty("home", 10, 5)            # A: a 10 alone, first free lamp (lamp 1)
    b.add_penalty("home", 2, 9, misconduct=True)   # B: 2+10
    assert slots(b) == [9, None]            # B's 2 on row 1
    assert lamps(b) == [(9, True, False), (5, False, True)]   # B's 10 beside it (waiting), A's 10 moved to lamp 2
    assert b.guest.ten_min is False and b.home.ten_min is True


def test_second_player_with_minor_in_row_two_gets_lamp_two():
    b = Scoreboard()
    b.add_penalty("home", 2, 3)
    b.add_penalty("home", 2, 9)
    b.add_penalty("home", 10, 9)
    assert lamps(b)[1][0] == 9 and lamps(b)[0][0] is None


def test_a_10_for_a_player_with_a_running_minor_goes_beside_the_minor_even_if_a_foreign_10_has_the_lamp():
    b = Scoreboard()
    b.add_penalty("home", 10, 5)            # lamp 1
    b.add_penalty("home", 2, 9)             # row 1
    b.add_penalty("home", 10, 9)
    assert [l[0] for l in lamps(b)] == [9, 5]


# ---- waiting 10s ------------------------------------------------------------------------------------------------------

def test_a_third_and_fourth_10_count_in_the_reserve_while_only_their_lamp_waits():
    b = Scoreboard()
    t = started(b)
    for n in (1, 2, 3, 4):
        b.add_penalty("home", 10, n)
    assert [l[0] for l in lamps(b)] == [1, 2]
    assert all(l[2] for l in lamps(b))
    assert queue(b) == [(3, True), (4, True)]
    assert b.snapshot()["home"]["queued"] == 2
    run(b, t, 30)
    q = b.snapshot()["home"]["queued_penalties"]
    assert [p["remaining"] for p in q] == [pytest.approx(570, abs=1.0)] * 2     # they count (hockey-online)
    assert not any(p["waiting"] for p in q) and b.home.strength_penalties() == 0


def test_a_lamp_that_frees_goes_to_the_first_running_10_with_the_time_it_has_left():
    b = Scoreboard()
    t = started(b)
    for n in (1, 2, 3, 4):
        b.add_penalty("home", 10, n)
    b.edit_misconduct("home", 0, adjust=-590)       # 10 s left on lamp 1
    t = run(b, t, 11)
    assert [l[0] for l in lamps(b)] == [None, 2]    # #249: lamp 1 is dark for 10 s after the expiry
    t = run(b, t, 10)
    assert [l[0] for l in lamps(b)] == [3, 2]       # then the one that began first of the reserve takes it
    assert queue(b) == [(4, True)]
    r = b.snapshot()["home"]["misconduct_rows"][0]
    assert r["remaining"] == pytest.approx(579, abs=1.0)    # it counted in the reserve
    b.clear_misconduct("home", 0)                           # deleting a running 10 by hand: no gap, one moves up at once
    assert [l[0] for l in lamps(b)] == [4, 2] and queue(b) == []


def test_a_waiting_10_gives_the_lamp_beside_its_own_2_to_a_running_10_without_a_lamp():
    b = Scoreboard()
    b.add_penalty("home", 2, 9, misconduct=True)    # lamp 1, beside its 2, waits for it
    b.add_penalty("home", 10, 5)                    # lamp 2 (the row without a minor), runs
    assert [l[0] for l in lamps(b)] == [9, 5]
    b.add_penalty("home", 10, 6)                    # a running 10 needs a lamp: the waiting one goes to the reserve
    assert [l[0] for l in lamps(b)] == [6, 5]
    assert queue(b) == [(9, True)]
    assert b.snapshot()["home"]["queued_penalties"][0]["waiting"] is True


def test_a_10_waiting_for_a_2_in_the_reserve_gives_its_lamp_to_a_running_10():
    b = Scoreboard()
    b.add_penalty("home", 2, 1)
    b.add_penalty("home", 2, 2)
    b.add_penalty("home", 2, 9, misconduct=True)    # its 2 waits in the reserve; its 10 takes a dark lamp
    assert lamps(b)[0][:2] == (9, True)
    b.add_penalty("home", 10, 5)
    b.add_penalty("home", 10, 6)                    # running 10s take both lamps, #9's waiting 10 goes to the reserve
    assert sorted(l[0] for l in lamps(b)) == [5, 6]
    assert [q for q in queue(b) if q[1]] == [(9, True)]
    assert [p["waiting"] for p in b.snapshot()["home"]["queued_penalties"] if p["misconduct"]] == [True]


def test_a_2_plus_10_starts_with_its_own_2_while_another_minor_of_the_player_still_runs():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 5, 9)                     # another call of #9 (another game second)
    t = run(b, t, 2)
    b.add_penalty("home", 2, 9, misconduct=True)
    row = next(r for r in b.snapshot()["home"]["misconduct_rows"] if r["number"] == 9)
    assert row["waiting"] and row["remaining"] == 600
    t = run(b, t, 121)                              # the 2 of the call is over, the 5 runs on
    row = next(r for r in b.snapshot()["home"]["misconduct_rows"] if r["number"] == 9)
    assert not row["waiting"] and row["lamp"] and 590 < row["remaining"] < 600
    assert b.home.penalties[0].remaining == pytest.approx(177, abs=1.5)     # the 5 still runs, the 10 did not wait for it


def test_a_waiting_10_is_not_a_minor_for_the_queue_and_the_strength():
    b = Scoreboard()
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
    b.add_penalty("home", 2, 7)
    b.add_penalty("home", 2, 8)
    b.add_penalty("home", 2, 6)             # waits in the reserve behind the 10
    assert queue(b) == [(3, True), (6, False)]
    assert b.home.strength_penalties() == 2
    b.clear_penalty("home", slot=0)
    assert slots(b) == [6, 8] and queue(b) == [(3, True)]    # the minor moved up, the 10 did not take its slot


def test_10_whose_minor_waits_in_the_reserve_takes_a_dark_lamp_and_follows_the_minor():
    b = Scoreboard()
    b.add_penalty("home", 2, 1)
    b.add_penalty("home", 2, 2)
    b.add_penalty("home", 2, 3, misconduct=True)    # the minor waits in the reserve
    assert queue(b) == [(3, False)]
    assert lamps(b)[0][:2] == (3, True)             # its 10 waits dark on lamp 1 (no running minor of its player yet)
    b.add_penalty("home", 10, 8)                    # a foreign 10 takes lamp 2
    b.clear_penalty("home", slot=1)                 # the minor moves up into row 2
    assert slots(b) == [1, 3]
    assert [l[0] for l in lamps(b)] == [8, 3]       # the 10 followed its player to lamp 2, the foreign one took lamp 1
    assert lamps(b)[1][:2] == (3, True)


def test_10_with_no_free_lamp_and_a_waiting_minor_stays_in_the_reserve():
    b = Scoreboard()
    b.add_penalty("home", 10, 8)
    b.add_penalty("home", 10, 9)
    for n in (1, 2, 3):
        b.add_penalty("home", 2, n)
    b.add_penalty("home", 10, 3)
    assert queue(b) == [(3, True), (3, False)]            # the 10s first, then the minors


def test_minor_added_after_the_10_of_its_player_does_not_pause_it_and_the_10_moves_beside_it():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 1)                     # row 1
    b.add_penalty("home", 10, 5)                    # runs on a lamp
    t = run(b, t, 2)
    b.add_penalty("home", 2, 5)                     # another call of #5, row 2: the 10 keeps running, on lamp 2 beside it
    assert slots(b) == [1, 5]
    assert lamps(b)[1] == (5, False, True)


def test_the_reserve_can_hold_a_10_alone_and_it_can_be_edited_and_cleared_by_pid():
    b = Scoreboard()
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
    pid = b.snapshot()["home"]["queued_penalties"][0]["pid"]
    b.edit_penalty("home", pid=tuple(pid), remaining=300)
    assert b.snapshot()["home"]["queued_penalties"][0]["remaining"] == 300
    b.clear_penalty("home", pid=tuple(pid))
    assert queue(b) == []


# ---- the board rows (XD) ----------------------------------------------------------------------------------------------

def test_board_2_plus_10_the_row_is_free_once_the_10_begins():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 9, misconduct=True)
    assert board_rows(b) == ("2", "")               # the 10 waits: lamp dark, no row
    t = run(b, t, 121)
    assert lamps(b)[0][2] is True
    assert board_rows(b) == ("", "")                # #249: the 10 is its lamp alone, the row is free
    assert b.snapshot()["home"]["misconduct_rows"][0]["remaining"] > 0     # panel and screens: still a misconduct
    assert b.snapshot()["home"]["penalties"][0]["remaining"] == 0


def test_board_10_alone_is_its_lamp_only():
    b = Scoreboard()
    b.add_penalty("home", 10, 5)
    assert board_rows(b) == ("", "")
    assert b.home.ten_min


def test_board_minors_take_the_rows_and_the_10s_stay_lamps():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 10, 5)                    # lamp 1
    b.add_penalty("home", 10, 6)                    # lamp 2
    assert board_rows(b) == ("", "")
    b.add_penalty("home", 2, 7)                     # a minor needs a row: row 1; the 10 of lamp 1 yields, no free row
    assert slots(b) == [7, None] or slots(b)[0] == 7
    rows = board_rows(b)
    assert rows[0] == "2" and rows[1] == ""
    assert b.home.lamp(0) and b.home.lamp(1)        # both lamps stay lit
    b.add_penalty("home", 2, 8)
    assert board_rows(b) == ("2", "2")              # both rows minors; the 10s show only by their lamps
    assert all(l[2] for l in lamps(b)) and queue(b) == []     # never pushed into the queue, no minor displaced
    b.clear_penalty("home", slot=1)
    assert board_rows(b) == ("2", "")               # a row free: it stays free (#249)
    assert slots(b)[0] == 7


def test_goal_during_the_10_releases_only_a_minor():
    b = Scoreboard()
    started(b)
    b.add_penalty("guest", 2, 4)
    b.add_penalty("guest", 10, 7)
    b.goal("home")
    assert slots(b, "guest") == [None, None]
    assert [l for l in lamps(b, "guest") if l[0] == 7][0][2] and not b.guest.strength_penalties()
    assert board_rows(b, "guest") == ("", "")       # #249: no 10 on a row
    b.undo_release()
    assert slots(b, "guest")[0] == 4 and [l for l in lamps(b, "guest") if l[0] == 7][0][2]
    assert board_rows(b, "guest") == ("2", "")


def test_undo_release_of_a_goal_puts_the_chained_10_back_to_waiting():
    b = Scoreboard()
    started(b)
    b.add_penalty("guest", 2, 4, misconduct=True)
    b.goal("home")
    assert lamps(b, "guest")[0][2] is True          # counting now, beside the row of the released minor
    assert board_rows(b, "guest") == ("", "")
    b.undo_release()
    assert lamps(b, "guest")[0][1] is True and board_rows(b, "guest") == ("2", "")


def test_undo_release_with_a_10_of_a_queued_minor():
    b = Scoreboard()
    started(b)
    b.add_penalty("guest", 2, 1)
    b.add_penalty("guest", 2, 2)
    b.add_penalty("guest", 2, 3, misconduct=True)
    b.goal("home")                                   # releases the shortest minor, #3 moves up, its 10 beside it
    assert 3 in slots(b, "guest") and 3 in [l[0] for l in lamps(b, "guest")]
    b.undo_release()
    assert queue(b, "guest") == [(3, False)] and 3 in [l[0] for l in lamps(b, "guest")]
    assert not b.guest.ten_min                       # the 10 waits for its minor again


# ---- state, saves, snapshot --------------------------------------------------------------------------------------------

def test_waiting_10_survives_export_import_and_json():
    b = Scoreboard()
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
    d = json.loads(json.dumps(b.export_state()))
    b2 = Scoreboard()
    b2.import_state(d)
    assert queue(b2) == [(3, True)] and [l[0] for l in lamps(b2)] == [1, 2]


def test_older_save_with_misconducts_in_the_old_layout_loads():
    b = Scoreboard()
    b.add_penalty("home", 2, 9, misconduct=True)
    d = json.loads(json.dumps(b.export_state()))
    for team in (d["home"], d["guest"]):
        for p in team["queue"] + team["penalties"]:
            p.pop("ten", None)
    b2 = Scoreboard()
    b2.import_state(d)
    assert lamps(b2)[0][:2] == (9, True) and slots(b2) == [9, None] and queue(b2) == []


def test_state_json_keeps_reporting_a_misconduct_not_a_minor():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2, 9, misconduct=True)
    run(b, t, 125)
    h = b.snapshot()["home"]
    assert h["misconduct_rows"][0]["number"] == 9 and h["misconduct_rows"][0]["lamp"] is True
    assert all(p["remaining"] == 0 for p in h["penalties"]) and h["ten_min"] is True


def test_replay_after_a_clock_set_keeps_the_seating():
    b = Scoreboard()
    b.clock.start(now=0.0)
    b._last_elapsed = 0.0
    b.add_penalty("home", 10, 5)
    b.add_penalty("home", 2, 9, misconduct=True)
    b.add_penalty("home", 10, 6)
    run(b, 0.0, 10)
    before = ([l[0] for l in lamps(b)], queue(b))
    b.clock.stop(now=10.0)
    b.set_clock_display(5)                           # back by 5 s: the board is played again to 0:05
    assert ([l[0] for l in lamps(b)], queue(b)) == before
    assert b._replay_matches()
