"""#71: a clock set (the operator corrects the game time) moves the penalties with the game clock, as in hockey-online.

hockey-online keeps every penalty as an interval of game time and its penalty clock reads the intervals at the clock's game
time (domain/penalty-clock.ts, a clock/set has no events of its own). So a set back by n seconds gives every running penalty
n seconds more: a penalty that ran out in between comes back, a queued penalty that moved up goes back to the queue, a 2+2
is in its first minor again and a 10 waits for its minor again. A set forward runs them on: a penalty expires because of the
set and the next one starts at that expiry. A set never sounds a horn. Every penalty keeps the game time it started at (owner
decision): a penalty entered after the game time the clock is set back to is not shown there (it waits, not in a row and not
counting) and starts with its full time when the game time reaches its start again. What the operator ended by hand after
that game time is not ended yet at it. Implementation: the board plays its checkpoint and the recorded actions to the new game
time (Scoreboard._replay_to), so a set to T gives what playing to T gives.
"""
import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


class FakeTime:
    """Stands in for the ``time`` module of state: monotonic() is whatever the test set."""

    def __init__(self, t=0.0):
        self.t = t

    def monotonic(self):
        return self.t


def fake_time(monkeypatch, t=0.0):
    from stadionuhr import state as state_mod
    ft = FakeTime(t)
    monkeypatch.setattr(state_mod, "time", ft)
    return ft


def played(b, secs, step=0.5):
    """Run the game clock on for ``secs`` seconds of game time in ticks, then stop it."""
    b.clock.start(now=0.0)
    b._last_elapsed = b.clock.elapsed(0.0)
    t = 0.0
    while t < secs - 1e-9:
        t = min(secs, t + step)
        b.tick(now=t)
    b.clock.stop(now=secs)


def sec(r):
    """The whole second a penalty time shows (panel m:ss and the XD rows both round up)."""
    return -int(-(r - 1e-9) // 1) if r > 0 else 0


def pens(b, side="home"):
    return [(p.number, sec(p.remaining)) if p.active else None for p in b.team(side).penalties]


def horns(b):
    return [e for e in b.drain_events() if e["type"] == "horn"]


# ---- stopped clock -----------------------------------------------------------------------------------------------
def test_stopped_set_back_gives_one_penalty_the_same_seconds():
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    played(b, 30)
    assert pens(b) == [(4, 90), None]
    b.set_clock_display(20)
    assert b.clock.display_seconds() == pytest.approx(20)
    assert pens(b) == [(4, 100), None]


def test_stopped_set_forward_and_back_moves_two_penalties_of_both_teams_by_the_same_amount():
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    b.add_penalty("home", 2, 5)
    b.add_penalty("guest", 5, 9)
    played(b, 30)
    b.set_clock_display(50)                                 # forward 20 s
    assert pens(b) == [(4, 70), (5, 70)] and pens(b, "guest") == [(9, 250), None]
    b.set_clock_display(10)                                 # back 40 s
    assert pens(b) == [(4, 110), (5, 110)] and pens(b, "guest") == [(9, 290), None]
    assert horns(b) == []


def test_set_to_the_same_time_moves_nothing():
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    played(b, 30)
    b.set_clock_display(30)
    assert pens(b) == [(4, 90), None]


# ---- running clock -----------------------------------------------------------------------------------------------
def test_running_set_back_and_forward_moves_the_penalty_and_it_still_expires_with_the_clock(monkeypatch):
    ft = fake_time(monkeypatch)
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    b.add_penalty("home", 2, 5)
    b.clock.start(now=0.0)
    b._last_elapsed = 0.0
    b.tick(now=33.98)
    ft.t = 34.01                                            # the clock shows 0:34, the penalties 1:26
    b.set_clock_display(24)                                 # back 10 s while running
    assert pens(b) == [(4, 96), (5, 96)]
    ft.t = 44.01
    b.tick(now=44.01)                                       # 0:34 again
    assert pens(b) == [(4, 86), (5, 86)]
    b.set_clock_display(54)                                 # forward 20 s while running
    assert pens(b) == [(4, 66), (5, 66)]
    b.tick(now=44.01 + 65.99)                               # 1:59.99
    assert pens(b) == [(4, 1), (5, 1)]
    b.tick(now=44.01 + 66.01)                               # 2:00: both expire with the clock second
    assert pens(b) == [None, None]
    assert horns(b) == []


# ---- expiry because of the set, and back ---------------------------------------------------------------------------
def test_set_forward_expires_penalties_and_the_queued_one_starts_at_the_expiry_set_back_returns_it_to_the_queue():
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    b.add_penalty("home", 2, 5)
    b.add_penalty("home", 2, 6)                             # queued
    played(b, 100)
    assert pens(b) == [(4, 20), (5, 20)] and len(b.home.queue) == 1
    b.set_clock_display(130)                                # both expire at 2:00, #6 starts there: 10 s run
    assert pens(b) == [(6, 110), None] and b.home.queue == []
    b.set_clock_display(110)                                # back before the expiry
    assert pens(b) == [(4, 10), (5, 10)]
    assert [(p.number, p.remaining) for p in b.home.queue] == [(6, 120)]
    played(b, 10)                                           # the clock runs to 2:00: #6 moves up with its full time
    assert pens(b) == [(6, 120), None]
    assert horns(b) == []


def test_set_back_revives_a_penalty_that_ran_out():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, name="Muster")
    played(b, 150)
    assert pens(b, "guest") == [None, None]
    b.set_clock_display(100)
    assert pens(b, "guest") == [(17, 20), None]
    p = b.guest.penalties[0]
    assert p.name == "Muster" and p.length == 120
    b.set_clock_display(120)                                # exactly its expiry: over again
    assert pens(b, "guest") == [None, None]


def test_two_plus_two_follows_the_clock_both_ways():
    b = Scoreboard()
    b.add_penalty("home", 2, 7, double=True)
    played(b, 100)
    assert pens(b) == [(7, 20), None] and b.home.penalties[0].follow == 120
    b.set_clock_display(130)                                # into the second minor
    assert pens(b) == [(7, 110), None] and b.home.penalties[0].follow == 0
    b.set_clock_display(110)                                # back into the first minor
    assert pens(b) == [(7, 10), None] and b.home.penalties[0].follow == 120


def test_two_plus_ten_the_ten_waits_again_when_the_set_brings_its_minor_back():
    b = Scoreboard()
    b.add_penalty("home", 2, 8, misconduct=True)
    played(b, 130)
    assert pens(b) == [None, None]
    assert b.home.lamp(0) and sec(b.home.misconducts[0]) == 590
    b.set_clock_display(100)
    assert pens(b) == [(8, 20), None]
    assert b.home.mis_waiting(0) and not b.home.mis_meta[0]["started"] and b.home.misconducts[0] == 600
    b.set_clock_display(130)
    assert pens(b) == [None, None] and b.home.lamp(0) and sec(b.home.misconducts[0]) == 590


def test_a_misconduct_ends_because_of_the_set_and_comes_back():
    b = Scoreboard()
    b.add_penalty("guest", 10, 3)
    played(b, 590)
    assert sec(b.guest.misconducts[0]) == 10
    b.set_clock_display(610)
    assert b.guest.misconducts == [0.0, 0.0] and not b.guest.ten_min
    b.set_clock_display(595)
    assert sec(b.guest.misconducts[0]) == 5 and b.guest.mis_meta[0]["number"] == 3 and b.guest.lamp(0)


def test_a_penalty_entered_after_the_time_set_back_to_waits_and_starts_with_its_full_time_at_its_start():
    b = Scoreboard()
    b.add_penalty("home", 5, 9)
    played(b, 100)                                          # the clock ran on 5 s too long
    b.add_penalty("home", 2, 4)                             # entered at 1:40
    b.set_clock_display(95)                                 # corrected to 1:35: #4 has not started yet
    assert pens(b) == [(9, 205), None] and b.home.queue == []
    played(b, 25)                                           # 2:00: #4 started at 1:40 with its full time
    assert pens(b) == [(9, 180), (4, 100)]
    b.set_clock_display(100)                                # exactly its start: shown with its full time
    assert pens(b) == [(9, 200), (4, 120)]


def test_expiries_of_an_earlier_period_never_come_back():
    b = Scoreboard()
    b.clock.set_elapsed(1070)
    b._last_elapsed = 1070.0
    b.add_penalty("home", 2, 4)                             # expires at 19:50 of period 1
    b.add_penalty("home", 2, 5)
    played(b, 125)
    assert pens(b) == [None, None]
    b.next_period()
    played(b, 5)
    b.set_clock_display(0)
    assert pens(b) == [None, None]


# ---- period end and settings ---------------------------------------------------------------------------------------
def test_manual_end_of_the_last_period_runs_the_penalties_on_and_undone_a_set_back_restores_them():
    b = Scoreboard()
    b.period = b.periods
    b.clock.set_elapsed(900)
    b._last_elapsed = 900.0
    b.add_penalty("home", 2, 4)
    b.add_penalty("home", 5, 6)
    played(b, 33)                                           # 15:33
    b.end_period()                                          # "Drittel beenden" (#206): the penalties run on to 20:00
    assert b.phase == "final" and pens(b) == [None, None]
    b.undo_period_end()
    b.set_clock_display(933)                                # the time the period was ended at: played again to it
    assert pens(b) == [(4, 87), (6, 267)]
    b.set_clock_display(930)
    assert pens(b) == [(4, 90), (6, 270)]
    assert b._replay_matches()


def test_end_by_the_clock_undone_a_set_back_gives_the_penalty_its_time_again():
    b = Scoreboard()
    b.period = b.periods
    b.clock.set_elapsed(1140)
    b._last_elapsed = 1140.0
    b.add_penalty("home", 2, 4)
    played(b, 61)                                           # the clock runs out at 20:00
    assert b.phase == "final" and pens(b) == [(4, 60), None]
    b.undo_period_end()
    b.set_clock_display(1190)
    assert pens(b) == [(4, 70), None]


def test_a_period_length_change_is_no_clock_correction():
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    played(b, 30)
    b.set_period_length(15 * 60)
    assert pens(b) == [(4, 90), None]


def test_a_set_in_the_intermission_after_a_period_end_moves_no_penalty():
    b = Scoreboard()
    b.clock.set_elapsed(1170)
    b._last_elapsed = 1170.0
    b.add_penalty("home", 2, 4)
    played(b, 31)                                           # period 1 over, 1:30 carried into period 2
    assert b.phase == "intermission" and pens(b) == [(4, 90), None]
    b.set_clock_display(0)                                  # the clock prepared for the next period
    assert pens(b) == [(4, 90), None]


def test_a_set_never_sounds_a_horn():
    b = Scoreboard(preset="DEB_U7")                         # shift horn every minute
    b.add_penalty("home", 2, 4)
    b.add_penalty("home", 2, 5)
    b.add_penalty("home", 2, 6)
    b.set_clock_display(10 * 60)
    b.set_clock_display(60)
    b.set_clock_display(5 * 60)
    assert horns(b) == []


# ---- the "Training (Wechselhupe)" preset: counting down from 60:00 --------------------------------------------------
def test_training_preset_counting_down_the_penalties_follow_the_shown_time():
    b = Scoreboard(preset="TRAINING")
    assert b.clock.count_down and b.horns.shift_enabled
    b.add_penalty("home", 2, 4)
    b.add_penalty("guest", 2, 11)
    played(b, 30)                                           # 59:30 shown
    assert pens(b) == [(4, 90), None]
    b.set_clock_display(59 * 60 + 40)                       # shown time up 10 s = 10 s less played
    assert pens(b) == [(4, 100), None] and pens(b, "guest") == [(11, 100), None]
    b.set_clock_display(59 * 60)                            # shown time down = played on
    assert pens(b) == [(4, 60), None] and pens(b, "guest") == [(11, 60), None]
    b.set_clock_display(57 * 60 + 50)                       # past the expiry
    assert pens(b) == [None, None]
    b.set_clock_display(58 * 60 + 10)
    assert pens(b) == [(4, 10), None]
    assert horns(b) == []


def test_training_preset_over_the_api_and_a_direction_switch_moves_nothing(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(preset="TRAINING"), auto_send=False)
    c = TestClient(create_app(engine, "captures", trusted_hosts={"testclient"}, data_dir=tmp_path))
    c.post("/api/pregame/begin").raise_for_status()
    c.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 4}).raise_for_status()
    s = c.post("/api/clock", json={"display": "59:30"}).json()             # 30 s played
    assert s["home"]["penalties"][0]["remaining"] == pytest.approx(90)
    s = c.post("/api/clock", json={"display": "59:45"}).json()             # corrected: 15 s played
    assert s["home"]["penalties"][0]["remaining"] == pytest.approx(105)
    s = c.post("/api/clock", json={"count_down": False}).json()            # 0:15 counting up: the same game time
    assert s["home"]["penalties"][0]["remaining"] == pytest.approx(105)
    s = c.post("/api/clock", json={"seconds": 5}).json()                   # 0:05 counting up
    assert s["home"]["penalties"][0]["remaining"] == pytest.approx(115)


# ---- what the operator did after the time set back to ---------------------------------------------------------------
def test_what_the_operator_ended_by_hand_is_not_ended_before_that_game_time_and_ended_again_at_it():
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    b.add_penalty("home", 2, 5)
    b.add_penalty("home", 2, 6)                             # queued
    played(b, 30)
    b.clear_penalty("home", 0)                              # #4 ended by hand at 0:30, #6 moves up at 0:30
    assert pens(b) == [(6, 120), (5, 90)]
    b.set_clock_display(20)                                 # at 0:20 nothing had been done yet
    assert pens(b) == [(4, 100), (5, 100)] and [p.number for p in b.home.queue] == [6]
    b.set_clock_display(30)                                 # at 0:30 it is done again
    assert pens(b) == [(6, 120), (5, 90)] and b.home.queue == []


def test_a_penalty_that_moved_up_and_was_cleared_by_hand_comes_back_before_that_hand_and_not_after_it():
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    b.add_penalty("home", 2, 5)
    b.add_penalty("home", 2, 6)                             # queued
    played(b, 130)                                          # #4 and #5 out at 2:00, #6 moved up
    b.clear_penalty("home", 0)                              # the operator ends #6 at 2:10
    assert pens(b) == [None, None]
    b.set_clock_display(110)
    assert pens(b) == [(4, 10), (5, 10)] and [p.number for p in b.home.queue] == [6]
    b.set_clock_display(125)                                # #6 runs again since 2:00, not ended yet
    assert pens(b) == [(6, 115), None] and b.home.queue == []
    b.set_clock_display(130)
    assert pens(b) == [None, None]


def test_a_penalty_typed_into_the_freed_slot_waits_until_its_start_and_the_expired_one_comes_back():
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    played(b, 130)
    b.set_penalty("home", 0, 2, 8)                          # a new penalty typed into the free slot at 2:10
    b.set_clock_display(110)                                # #4 served at 1:50; #8 starts at 2:10
    assert pens(b) == [(4, 10), None]
    b.set_clock_display(140)                                # #4 out at 2:00, #8 started at 2:10
    assert pens(b) == [(8, 110), None]


def test_the_second_minor_of_a_2_plus_2_ended_by_hand_runs_again_before_that_hand():
    b = Scoreboard()
    b.add_penalty("home", 2, 7, double=True)
    played(b, 130)
    b.clear_penalty("home", 0)                              # second minor ended by hand at 2:10
    b.set_clock_display(110)                                # first minor, 10 s left
    assert pens(b) == [(7, 10), None] and b.home.penalties[0].follow == 120
    b.set_clock_display(125)                                # second minor since 2:00
    assert pens(b) == [(7, 115), None]
    b.set_clock_display(130)
    assert pens(b) == [None, None]


def test_a_set_back_and_forward_again_ends_where_it_started():
    b = Scoreboard()
    b.add_penalty("home", 2, 4, double=True)
    b.add_penalty("home", 2, 5, misconduct=True)
    b.add_penalty("home", 2, 6)                             # queued
    b.add_penalty("guest", 10, 9)
    played(b, 200)
    def state():
        t = b.home
        return (pens(b), [(p.number, p.remaining) for p in t.queue], [sec(m) for m in t.misconducts],
                [t.mis_waiting(i) for i in range(2)], pens(b, "guest"), [sec(m) for m in b.guest.misconducts])
    at_200 = state()
    for to in (100, 30, 250, 119, 121, 200):
        b.set_clock_display(to)
    assert state() == at_200


# ---- verifier findings on PR #80 ------------------------------------------------------------------------------------
def view(b, side="home"):
    t = b.team(side)
    return {"slots": [(p.number, sec(p.remaining), sec(p.follow)) if p.active else None for p in t.penalties],
            "queue": [(p.number, sec(p.remaining)) for p in t.queue],
            "ten": [(t.mis_meta[i]["number"], sec(t.misconducts[i]), "wait" if t.mis_waiting(i) else "run")
                    if t.misconducts[i] > 0 else None for i in range(2)]}


EMPTY = {"slots": [None, None], "queue": [], "ten": [None, None]}


def test_one_set_forward_over_two_expiries_in_a_row_runs_the_queued_penalty_out_too():
    b = Scoreboard()
    for n in (1, 2, 3):
        b.add_penalty("home", 2, n)
    b.set_clock_display(270)                                # #1, #2 out at 2:00, #3 2:00 to 4:00
    assert view(b) == EMPTY
    b.set_clock_display(230)
    assert view(b) == {"slots": [(3, 10, 0), None], "queue": [], "ten": [None, None]}


def test_one_set_forward_over_five_penalties():
    b = Scoreboard()
    for n in (1, 2, 3, 4, 5):
        b.add_penalty("home", 2, n)
    b.set_clock_display(300)
    assert view(b) == {"slots": [(5, 60, 0), None], "queue": [], "ten": [None, None]}
    b.set_clock_display(60)
    assert view(b) == {"slots": [(1, 60, 0), (2, 60, 0)], "queue": [(3, 120), (4, 120), (5, 120)], "ten": [None, None]}


def test_one_set_forward_a_queued_penalty_wholly_inside_the_jump_never_shows_its_last_second():
    b = Scoreboard()
    b.add_penalty("home", 2, 1)
    b.add_penalty("home", 5, 2)
    b.add_penalty("home", 2, 3)                             # queued: 2:00 to 4:00
    played(b, 60)
    b.set_clock_display(250)
    assert view(b) == {"slots": [None, (2, 50, 0)], "queue": [], "ten": [None, None]}


def test_two_plus_two_passed_in_one_set_comes_back_on_a_set_back():
    b = Scoreboard()
    b.add_penalty("home", 2, 7, double=True)
    b.set_clock_display(300)
    assert view(b) == EMPTY
    b.set_clock_display(180)
    assert view(b)["slots"] == [(7, 60, 0), None]
    b.set_clock_display(60)
    assert view(b)["slots"] == [(7, 60, 120), None]
    b2 = Scoreboard()
    b2.add_penalty("home", 2, 7, double=True)
    played(b2, 60)
    b2.set_clock_display(270)
    b2.set_clock_display(210)
    assert view(b2)["slots"] == [(7, 30, 0), None]


def test_two_plus_two_both_minors_passed_by_a_loop_stall_come_back_on_a_set_back():
    b = Scoreboard()
    b.add_penalty("home", 2, 7, double=True)
    b.clock.start(now=0.0)
    b._last_elapsed = 0.0
    b.tick(now=300.0)                                       # one tick over both minors
    b.clock.stop(now=300.0)
    assert view(b) == EMPTY
    b.set_clock_display(180)
    assert view(b)["slots"] == [(7, 60, 0), None]


def test_a_2_plus_10_queued_behind_two_minors_passed_in_one_set_runs_its_10():
    b = Scoreboard()
    b.add_penalty("home", 2, 1)
    b.add_penalty("home", 2, 2)
    b.add_penalty("home", 2, 4, misconduct=True)            # minor 2:00 to 4:00, its 10 from 4:00
    b.set_clock_display(300)
    assert view(b) == {"slots": [None, None], "queue": [], "ten": [(4, 540, "run"), None]}
    b.set_clock_display(30)
    assert view(b) == {"slots": [(1, 90, 0), (2, 90, 0)], "queue": [(4, 120)], "ten": [(4, 600, "wait"), None]}


def test_2_plus_2_plus_10_passed_in_one_set_and_back():
    b = Scoreboard()
    b.add_penalty("home", 2, 4, double=True, misconduct=True)
    b.set_clock_display(300)
    assert view(b) == {"slots": [None, None], "queue": [], "ten": [(4, 540, "run"), None]}
    b.set_clock_display(180)
    assert view(b) == {"slots": [(4, 60, 0), None], "queue": [], "ten": [(4, 600, "wait"), None]}


def test_after_a_restore_a_set_back_never_gives_a_penalty_more_than_its_length():
    b = Scoreboard()
    for n in (1, 2, 3):
        b.add_penalty("home", 2, n)
    played(b, 60)
    b.set_clock_display(150)
    b2 = Scoreboard()
    b2.import_state(b.export_state())
    assert view(b2)["slots"] == [(3, 90, 0), None]
    b2.set_clock_display(100)
    assert view(b2)["slots"] == [(3, 120, 0), None]
    b2.add_penalty("guest", 10, 9)
    b2.set_clock_display(150)
    b3 = Scoreboard()
    b3.import_state(b2.export_state())
    b3.set_clock_display(10)
    assert sec(b3.guest.misconducts[0]) == 600


def test_a_new_penalty_in_the_freed_slot_is_hidden_before_its_start_and_the_expired_one_comes_back():
    b = Scoreboard()
    b.add_penalty("home", 2, 1)
    played(b, 60)
    b.add_penalty("home", 2, 2)                             # 1:00 to 3:00
    played(b, 90)                                           # 2:30: #1 out at 2:00
    b.add_penalty("home", 2, 3)                             # into the freed slot 0 at 2:30
    b.set_clock_display(90)                                 # back to 1:30
    assert view(b) == {"slots": [(1, 30, 0), (2, 90, 0)], "queue": [], "ten": [None, None]}
    played(b, 30)                                           # 2:00: #1 out; #3 starts at 2:30, not before
    assert view(b) == {"slots": [None, (2, 60, 0)], "queue": [], "ten": [None, None]}
    played(b, 30)                                           # 2:30: #3 starts with its full time
    assert view(b) == {"slots": [(3, 120, 0), (2, 30, 0)], "queue": [], "ten": [None, None]}


def test_a_new_penalty_in_the_only_freed_slot_with_the_other_slot_free_too():
    b = Scoreboard()
    b.add_penalty("home", 2, 1)
    played(b, 150)                                          # #1 out at 2:00
    b.add_penalty("home", 2, 2)                             # into slot 0 at 2:30
    b.set_clock_display(90)
    assert view(b) == {"slots": [(1, 30, 0), None], "queue": [], "ten": [None, None]}
    b.set_clock_display(160)
    assert view(b) == {"slots": [(2, 110, 0), None], "queue": [], "ten": [None, None]}


def test_three_2_plus_2_plus_10_flip_flop_keeps_the_10_waiting_for_its_minor():
    def board():
        b = Scoreboard()
        for n in (1, 2, 3):
            b.add_penalty("guest", 2, n, double=True, misconduct=True)
        return b
    ref = board()
    played(ref, 30)
    b = board()
    for i in range(20):
        b.set_clock_display(600 if i % 2 == 0 else 30)
    b.set_clock_display(30)
    assert view(b, "guest") == view(ref, "guest")


# ---- verifier findings on PR #80, second round: every penalty keeps its start game time ---------------------------
def test_a_penalty_entered_later_and_set_back_twice_starts_at_its_start_with_its_full_time():
    b = Scoreboard()
    b.set_clock_display(600)
    b.add_penalty("home", 2, 7)                             # entered at 10:00
    b.set_clock_display(300)                                # not started at 5:00
    assert view(b) == EMPTY
    played(b, 150)                                          # 7:30: still not started
    assert view(b) == EMPTY
    b.set_clock_display(240)
    assert view(b) == EMPTY
    b.set_clock_display(700)                                # started at 10:00: 20 s left
    assert view(b)["slots"] == [(7, 20, 0), None]
    b.set_clock_display(600)
    assert view(b)["slots"] == [(7, 120, 0), None]


def test_a_penalty_typed_over_a_running_one_set_back_three_times_is_hidden_and_starts_at_its_start():
    b = Scoreboard()
    b.set_clock_display(600)
    b.add_penalty("home", 2, 1)
    b.set_penalty("home", 0, 2, 8)
    for to in (300, 480, 60):
        b.set_clock_display(to)
        assert view(b) == EMPTY
    b.set_clock_display(650)
    assert view(b)["slots"] == [(8, 70, 0), None]


def test_a_10_entered_later_and_set_back_twice_starts_at_its_start_with_its_full_time():
    b = Scoreboard()
    b.set_clock_display(600)
    b.add_penalty("guest", 10, 5)
    for to in (720, 300, 960):
        b.set_clock_display(to)
    assert view(b, "guest")["ten"] == [(5, 240, "run"), None]
    b.set_clock_display(120)
    assert view(b, "guest")["ten"] == [None, None]
    b.set_clock_display(700)
    assert view(b, "guest")["ten"] == [(5, 500, "run"), None]


def test_the_second_minor_of_a_2_plus_2_started_by_hand_follows_the_time_of_the_hand():
    b = Scoreboard()
    b.add_penalty("home", 2, 4, double=True)
    played(b, 60)
    b.clear_penalty("home", 0)                              # first minor ended by hand at 1:00, second starts
    for to in (30, 300):
        b.set_clock_display(to)
    assert view(b)["slots"] == [None, None]                 # the second minor from 1:00 ran out at 3:00
    b.set_clock_display(10)
    assert view(b)["slots"] == [(4, 110, 120), None]
    b.set_clock_display(90)
    assert view(b)["slots"] == [(4, 90, 0), None]


def test_undo_release_has_nothing_to_restore_before_the_goal_and_restores_after_it_happens_again():
    b = Scoreboard()
    b.add_penalty("guest", 2, 1)
    played(b, 60)
    b.add_penalty("guest", 2, 2)
    b.add_penalty("guest", 2, 3)                            # queued
    played(b, 30)
    b.goal("home")                                          # 1:30: releases #1, #3 moves up
    assert view(b, "guest")["slots"] == [(3, 120, 0), (2, 90, 0)]
    b.set_clock_display(30)                                 # the goal is in the future
    assert view(b, "guest") == {"slots": [(1, 90, 0), None], "queue": [], "ten": [None, None]}
    assert b.last_release is None
    with pytest.raises(ValueError):
        b.undo_release()
    b.set_clock_display(100)                                # past the goal again: it releases #1 again
    assert view(b, "guest")["slots"] == [(3, 110, 0), (2, 80, 0)]
    assert b.last_release is not None and b.home.score == 1
    b.undo_release()
    v = view(b, "guest")
    assert sorted(x for x in v["slots"] if x) == [(1, 30, 0), (2, 80, 0)] and v["queue"] == [(3, 110)]


def test_undo_release_of_a_2_plus_2_puts_the_first_minor_back_in_its_row_after_a_set_forward():
    b = Scoreboard()
    b.add_penalty("guest", 2, 1, double=True)
    played(b, 30)
    b.goal("home")                                          # releases the first minor, the second starts
    b.set_clock_display(20)
    assert view(b, "guest") == {"slots": [(1, 100, 120), None], "queue": [], "ten": [None, None]}
    b.set_clock_display(40)
    assert view(b, "guest")["slots"] == [(1, 110, 0), None]
    b.undo_release()
    assert view(b, "guest") == {"slots": [(1, 90, 120), None], "queue": [], "ten": [None, None]}


# ---- #71 replay: no action moves, insertion before later actions, checkpoints ---------------------------------------
def test_an_action_after_the_time_set_back_to_is_not_moved_to_it():
    b = Scoreboard()
    played(b, 100)
    b.add_penalty("home", 2, 4)                             # at 1:40
    b.set_clock_display(30)
    assert view(b) == EMPTY
    played(b, 80)                                           # 1:50: #4 started at 1:40, 10 s ago
    assert view(b)["slots"] == [(4, 110, 0), None]


def test_a_penalty_entered_before_a_later_one_after_a_set_back_leaves_the_later_one_at_its_time():
    b = Scoreboard()
    played(b, 100)
    b.add_penalty("home", 2, 4)                             # at 1:40
    b.set_clock_display(50)
    b.add_penalty("home", 2, 5)                             # entered at 0:50, before #4 in game time
    assert view(b)["slots"] == [(5, 120, 0), None]
    played(b, 50)                                           # 1:40: #4 starts now
    assert view(b)["slots"] == [(5, 70, 0), (4, 120, 0)]
    b.set_clock_display(60)
    assert view(b)["slots"] == [(5, 110, 0), None]
    b.set_clock_display(110)
    assert view(b)["slots"] == [(5, 60, 0), (4, 110, 0)]
    assert b._replay_matches()


def test_an_edit_of_a_penalty_that_is_not_there_any_more_is_skipped_not_applied_to_another():
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    played(b, 100)
    b.edit_penalty("home", 0, remaining=30.0)               # #4 shortened at 1:40
    b.set_clock_display(50)
    b.clear_penalty("home", 0)                              # #4 ended by hand at 0:50
    b.add_penalty("home", 2, 5)                             # #5 takes slot 0 at 0:50
    played(b, 60)                                           # 1:50: the edit of #4 (1:40) finds #4 gone
    assert view(b)["slots"] == [(5, 60, 0), None]


def test_a_penalty_that_expired_before_the_overtime_never_comes_back_in_it():
    b = Scoreboard()
    b.period = b.periods
    b.clock.set_elapsed(b.clock.period_length - 40)
    b._last_elapsed = b.clock.elapsed()
    b.add_penalty("home", 0.5, 4)                           # 30 s: out 10 s before the end
    played(b, 40)
    assert b.phase == "final" and view(b) == EMPTY
    b.start_overtime(5, sudden_death=False)
    played(b, 20)
    b.set_clock_display(0)
    assert view(b) == EMPTY
    b.add_penalty("home", 2, 5)
    b.set_clock_display(10)
    b.set_clock_display(3)                                  # #5 was entered at 0:00 of the overtime
    assert view(b)["slots"] == [(5, 117, 0), None]


def test_a_sudden_death_goal_taken_back_resumes_with_the_penalties_run_to_the_goal(monkeypatch):
    ft = fake_time(monkeypatch)
    b = Scoreboard()
    b.home.score = b.guest.score = 1
    b.period = b.periods
    b.end_period(now=0.0)
    b.start_overtime(5, sudden_death=True)
    b.add_penalty("guest", 2, 4)
    b.add_penalty("guest", 2, 5)
    b.add_penalty("guest", 2, 6)                            # queued
    b.clock.start(now=0.0)
    for i in range(1, 41):
        b.tick(now=float(i))
    ft.t = 40.5
    b.set_score("home", 2)                                  # sudden death: the game is over at 0:40.5
    assert b.phase == "final"
    b.set_score("home", 1)                                  # taken back: the overtime resumes
    assert b.phase == "game"
    assert b.guest.penalties[0].remaining == pytest.approx(79.5, abs=1e-6)
    assert b._replay_matches()
    b.set_clock_display(10)
    assert [p.number for p in b.guest.penalties] == [4, 5] and sec(b.guest.penalties[0].remaining) == 110
    assert b._replay_matches()


def test_a_set_back_before_the_checkpoint_after_a_restore_uses_the_capped_fallback():
    b = Scoreboard()
    b.add_penalty("home", 2, 1)
    played(b, 100)
    b2 = Scoreboard()
    b2.import_state(b.export_state())                       # a restore: the checkpoint is 1:40
    assert view(b2)["slots"] == [(1, 20, 0), None]
    b2.set_clock_display(30)                                # before the checkpoint: 70 s more, never above the length
    assert view(b2)["slots"] == [(1, 90, 0), None]
    b2.set_clock_display(5)                                 # more than the length: capped at it
    assert view(b2)["slots"] == [(1, 115, 0), None]
    b2.set_clock_display(0)
    assert view(b2)["slots"] == [(1, 120, 0), None]
    assert b2._replay_matches()


def test_the_autosave_has_no_replay_data_and_stays_version_1():
    b = Scoreboard()
    b.add_penalty("home", 2, 1, misconduct=True)
    d = b.export_state()
    assert d["version"] == 1
    assert "pid" not in str(d) and "mid" not in str(d)


def test_200_actions_replay_fast():
    import time as _t
    b = Scoreboard()
    for i in range(200):
        b.add_penalty("home" if i % 2 else "guest", 2, i % 90 + 1)
        played(b, 5)
        if i % 5 == 0:
            b.goal("home" if i % 2 else "guest")
        b.clock.set_elapsed(b.clock.elapsed() + 0)
    end = b.clock.elapsed()
    t0 = _t.perf_counter()
    for to in (end / 2, end / 3, 100.0, end):
        b.set_clock_display(to)
    assert _t.perf_counter() - t0 < 2.0
    assert b._replay_matches()
