"""#206: an early period end ("Drittel beenden", or the next period from a live period) runs every penalty on to the
period's nominal end, as hockey-online does: what expires in the skipped time ends, what starts there (the queue, a 2+2
second minor, a 10 whose minor ended, a reserve 10 that gets a lamp) starts and runs there, and only the true remainder
carries into the next period. A natural end and a sudden-death goal are unchanged. Plus the #205 review follow-ups: the
game second of a call survives an autosave, a call is one game second exactly, and an undone release never leaves a
minor waiting while a row is free."""
import math

import pytest

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.journal import Journal, attach
from stadionuhr.journal_events import relay_entry
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


class FakeTime:
    def __init__(self, t=0.0):
        self.t = t

    def monotonic(self):
        return self.t


def fake_time(monkeypatch, t=0.0):
    from stadionuhr import state as state_mod
    ft = FakeTime(t)
    monkeypatch.setattr(state_mod, "time", ft)
    return ft


def at(b, secs):
    """The stopped clock stands at ``secs`` of the period (a fresh period: nothing ran before)."""
    b.clock.set_elapsed(secs)
    b._last_elapsed = float(secs)


def played(b, secs, step=0.5):
    """The game clock runs on for ``secs`` seconds of game time in ticks, then stops."""
    b.clock.start(now=0.0)
    b._last_elapsed = b.clock.elapsed(0.0)
    t = 0.0
    while t < secs - 1e-9:
        t = min(secs, t + step)
        b.tick(now=t)
    b.clock.stop(now=secs)


def sec(r):
    return math.ceil(r - 1e-9) if r > 0 else 0


def pens(b, side="home"):
    return [(p.number, sec(p.remaining)) if p.active else None for p in b.team(side).penalties]


def queue(b, side="home"):
    return [(p.number, sec(p.remaining)) for p in b.team(side).queue]


def tens(b, side="home"):
    """(number, shown second, waiting) per lamp, None for a free lamp."""
    t = b.team(side)
    return [(t.mis_meta[i]["number"], sec(t.misconducts[i]), t.mis_waiting(i)) if t.misconducts[i] > 0 else None
            for i in range(2)]


def released(b):
    return [e for e in b.drain_events() if e["type"] == "penalty_released"]


# ---- the skip: an early end at 15:33, then the next period -----------------------------------------------------------
def test_a_minor_expiring_inside_the_skip_is_gone_in_the_next_period():
    b = Scoreboard()
    at(b, 900)
    b.add_penalty("home", 2, 4)                     # 15:00 to 17:00
    played(b, 33)                                   # 15:33
    b.end_period()
    assert b.phase == "intermission" and pens(b) == [None, None]
    b.next_period()
    assert b.period == 2 and pens(b) == [None, None] and queue(b) == []


def test_a_queued_minor_starts_and_ends_inside_the_skip_and_the_next_one_carries():
    b = Scoreboard()
    at(b, 900)
    for n in (1, 2, 3, 5, 8):                       # #3 and #5 wait for 17:00, #8 for 19:00
        b.add_penalty("home", 2, n)
    played(b, 33)
    b.end_period()
    assert pens(b) == [(8, 60), None] and queue(b) == []
    b.next_period()
    assert pens(b) == [(8, 60), None]


def test_a_5_carries_its_true_remainder():
    b = Scoreboard()
    at(b, 920)
    b.add_penalty("guest", 5, 6)                    # 15:20 to 20:20
    played(b, 13)
    b.end_period()
    b.next_period()
    assert pens(b, "guest") == [(6, 20), None]
    assert b.guest.penalties[0].remaining == pytest.approx(20.0, abs=1e-9)


def test_a_2_plus_10_whose_10_starts_inside_the_skip_carries_7_00():
    b = Scoreboard()
    at(b, 900)
    b.add_penalty("home", 2, 9, misconduct=True)    # the 2 ends at 17:00, the 10 runs from then
    played(b, 33)
    assert tens(b) == [(9, 600, True), None]
    b.end_period()
    assert pens(b) == [None, None] and tens(b) == [(9, 420, False), None] and b.home.lamp(0)
    b.next_period()
    assert tens(b) == [(9, 420, False), None] and b.home.mis_meta[0]["started"]


def test_a_2_plus_2_whose_second_minor_carries():
    b = Scoreboard()
    at(b, 1000)
    b.add_penalty("home", 2, 11, double=True)       # first minor to 18:40, the second to 20:40
    played(b, 10)
    b.end_period()
    b.next_period()
    assert pens(b) == [(11, 40), None] and b.home.penalties[0].follow == 0


def test_a_reserve_10_gets_a_lamp_inside_the_skip():
    b = Scoreboard()
    at(b, 400)
    b.add_penalty("home", 10, 21)                   # to 16:40
    played(b, 50)
    b.add_penalty("home", 10, 22)                   # to 17:30
    played(b, 250)
    b.add_penalty("home", 10, 23)                   # 11:40: no lamp free, it counts in the reserve list (to 21:40)
    assert [q.number for q in b.home.queue] == [23]
    played(b, 233)                                  # 15:33
    b.end_period()
    assert b.home.queue == [] and tens(b) == [(23, 100, False), None] and b.home.lamp(0)
    b.next_period()
    assert tens(b) == [(23, 100, False), None]


def test_an_early_end_equals_playing_on_to_the_end():
    def board():
        b = Scoreboard()
        at(b, 880)
        b.add_penalty("home", 2, 1, misconduct=True)
        b.add_penalty("home", 2, 2, double=True)
        b.add_penalty("home", 5, 3)
        b.add_penalty("guest", 2, 4)
        b.add_penalty("guest", 10, 5)
        b.add_penalty("guest", 2, 6)
        return b

    early, full = board(), board()
    played(early, 53)
    early.end_period()
    early.next_period()
    played(full, 400)                               # the clock runs out at 20:00
    assert full.phase == "intermission"
    full.next_period()
    assert early._signature() == full._signature()


# ---- undo, restore, a running clock ----------------------------------------------------------------------------------
def test_undo_in_the_last_period_and_a_set_back_restores_exactly():
    b = Scoreboard()
    b.period = b.periods
    at(b, 900)
    b.add_penalty("home", 2, 4)                     # 15:00 to 17:00
    played(b, 33)
    b.add_penalty("home", 5, 6)                     # 15:33 to 20:33
    b.add_penalty("home", 2, 7)                     # waits for 17:00, runs to 19:00
    before = b._signature()
    b.end_period()
    assert b.phase == "final" and pens(b) == [None, (6, 33)] and queue(b) == []
    b.undo_period_end()
    b.set_clock_display(933)                        # back to the time the period was ended at
    assert b._signature() == before and pens(b) == [(4, 87), (6, 300)] and queue(b) == [(7, 120)]
    b.set_clock_display(930)                        # before 15:33: #6 and #7 wait for their start
    assert pens(b) == [(4, 90), None] and queue(b) == []
    assert b._replay_matches()


def test_undo_after_a_restore_degrades_to_the_capped_fallback_without_errors():
    b = Scoreboard()
    b.period = b.periods
    at(b, 950)
    b.add_penalty("home", 2, 4)                     # expires inside the skip
    b.add_penalty("home", 5, 6)                     # carries 50
    played(b, 33)
    b.end_period()
    b2 = Scoreboard()
    b2.import_state(b.export_state())               # the checkpoint is the period end
    assert b2.phase == "final" and pens(b2) == [None, (6, 50)]
    b2.undo_period_end()
    b2.set_clock_display(983)                       # before the checkpoint: every counting time more, capped
    assert pens(b2) == [None, (6, 267)]             # (no structural undo: the expired minor stays gone)
    b2.set_clock_display(0)
    assert pens(b2) == [None, (6, 300)]
    assert b2._replay_matches()


def test_an_early_end_with_a_running_clock_carries_the_remainder_in_the_phase_of_the_period_end(monkeypatch):
    ft = fake_time(monkeypatch)
    b = Scoreboard()
    at(b, 1000)
    b.add_penalty("home", 5, 4)                     # to 21:40
    b.clock.start(now=0.0)
    b.tick(now=33.98)
    ft.t = 34.01
    b.end_period(now=34.01)
    assert b.home.penalties[0].remaining == pytest.approx(100.0, abs=1e-9)


# ---- next period from a live period, a break in the middle of a period -----------------------------------------------
def test_next_period_from_a_live_period_runs_the_penalties_on(monkeypatch):
    ft = fake_time(monkeypatch)
    b = Scoreboard()
    at(b, 950)
    b.add_penalty("home", 2, 4)
    b.add_penalty("home", 5, 6)
    b.clock.start(now=0.0)
    b.tick(now=10.0)
    ft.t = 12.5                                     # no tick since 10.0: next_period catches up first
    b.next_period()
    assert b.period == 2 and b.phase == "game" and pens(b) == [None, (6, 50)]
    assert b.home.penalties[1].remaining == pytest.approx(50.0, abs=1e-9)


def test_next_period_from_a_live_period_writes_one_period_end(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5)
    attach(b, j)
    b.begin_game()
    b.start_clock()
    b.stop_clock()
    at(b, 950)
    b.add_penalty("home", 5, 6)
    b.next_period()
    assert [e["type"] for e in j.since()].count("period.end") == 1
    assert pens(b) == [(6, 50), None]


@pytest.mark.parametrize("leave", ["end_period", "next_period"])
def test_a_break_in_the_middle_of_a_period_then_its_end_runs_the_penalties_on(leave):
    b = Scoreboard()
    at(b, 950)
    b.add_penalty("home", 2, 4)
    b.add_penalty("home", 5, 6)
    b.start_intermission()
    assert b.intermission_resumes
    getattr(b, leave)()
    if leave == "end_period":
        assert b.phase == "intermission" and not b.intermission_resumes
        b.next_period()
    assert b.period == 2 and pens(b) == [None, (6, 50)]


def test_regulation_ended_early_then_overtime_carries_the_true_remainder():
    b = Scoreboard()
    b.home.score = b.guest.score = 2
    b.period = b.periods
    at(b, 950)
    b.add_penalty("guest", 5, 6)
    b.add_penalty("guest", 2, 7)
    b.end_period()
    assert b.phase == "final" and pens(b, "guest") == [(6, 50), None]
    b.start_overtime(5, sudden_death=True)
    assert pens(b, "guest") == [(6, 50), None]
    assert b.guest.penalties[0].remaining == pytest.approx(50.0, abs=1e-9)


# ---- unchanged: a natural end, sudden death --------------------------------------------------------------------------
def test_a_natural_end_carries_as_before():
    b = Scoreboard()
    at(b, 950)
    b.add_penalty("home", 5, 6)
    played(b, 251)
    assert b.phase == "intermission" and pens(b) == [(6, 50), None]
    b.next_period()
    assert pens(b) == [(6, 50), None]


def test_a_sudden_death_goal_leaves_the_penalties_at_the_goal():
    b = Scoreboard()
    b.home.score = b.guest.score = 1
    b.period = b.periods
    b.end_period()
    b.start_overtime(5, sudden_death=True)
    b.add_penalty("guest", 2, 4)
    played(b, 40)
    b.set_score("home", 2)
    assert b.phase == "final" and b.final_reason == "sudden_death" and pens(b, "guest") == [(4, 80), None]


# ---- what waits after a set back happens inside the skip -------------------------------------------------------------
def test_a_goal_and_a_penalty_waiting_after_a_set_back_happen_inside_the_skip_without_a_release_event():
    b = Scoreboard()
    at(b, 900)
    b.add_penalty("guest", 2, 4)
    played(b, 100)                                  # 16:40
    b.goal("home")                                  # power play: releases #4
    assert released(b) and pens(b, "guest") == [None, None]
    b.add_penalty("guest", 5, 5)                    # 16:40 to 21:40
    b.set_clock_display(933)                        # back to 15:33: the goal and #5 wait for 16:40
    assert pens(b, "guest") == [(4, 87), None]
    b.drain_events()
    b.end_period()
    assert released(b) == []
    assert pens(b, "guest") == [(5, 100), None] and queue(b, "guest") == []
    b.next_period()
    assert pens(b, "guest") == [(5, 100), None]


# ---- journal and relay -----------------------------------------------------------------------------------------------
def test_journal_no_penalty_end_for_expiries_in_the_skip_and_an_edit_in_the_break_carries_the_true_row_end(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5)
    attach(b, j)
    b.begin_game()
    at(b, 950)
    b.add_penalty("guest", 2, 17)                   # ends at 17:50, inside the skip
    b.add_penalty("guest", 5, 18)                   # carries 50
    b.end_period()
    wire = [f for f in (relay_entry(e) for e in j.since()) if f is not None]
    assert [f["type"] for f in wire if f["type"] == "penalty.end"] == []
    start18 = next(e for e in j.since() if e["type"] == "penalty.start" and e["body"]["number"] == 18)
    b.edit_penalty("guest", 1, adjust=-10)          # in the intermission: 40 s left of the period end at gs 1200
    c = [relay_entry(e) for e in j.since() if e["type"] == "penalty.correct"][-1]
    assert c["type"] == "penalty.correct"
    assert c["body"] == {"target": start18["id"], "gs": 1200, "rowEnds": [1200 + 40]}


# ---- the board -------------------------------------------------------------------------------------------------------
def test_xd_frames_after_the_skip_show_the_true_remainder():
    b = Scoreboard()
    at(b, 900)
    b.add_penalty("home", 2, 9, misconduct=True)    # the 10 runs from 17:00: 7:00 left at the end
    played(b, 50)
    b.add_penalty("home", 5, 6)                     # 15:50 to 20:50
    b.end_period()
    b.next_period()
    e = Engine(MockTransport(), b)
    try:
        home, _ = e._pen_frames()
        assert home == protocol.encode_penalties("home", "", "50", True, False)   # #249: the 10 by its lamp only
    finally:
        e.close()


def test_count_down_clock_with_tenths():
    b = Scoreboard(count_down=True)
    b.tenths_last_minute = True
    at(b, 1170.37)                                  # 0:29.6 shown, tenths on
    assert b.tenths_active()
    b.add_penalty("home", 2, 4)                     # 1:59.63: ends 1:30 into the next period
    b.add_penalty("home", 0.25, 5)                  # 15 s: ends inside the skip
    b.end_period()
    assert pens(b) == [(4, 90), None]
    assert b.home.penalties[0].remaining == pytest.approx(90.0, abs=1e-9)
    b.next_period()
    assert b.clock.display_seconds() == b.clock.period_length and pens(b) == [(4, 90), None]


# ---- the #205 review follow-ups --------------------------------------------------------------------------------------
def test_the_game_second_of_a_minor_survives_an_autosave_so_a_10_of_the_same_second_joins_its_call():
    b = Scoreboard()
    at(b, 100.4)
    b.add_penalty("home", 2, 7)
    b2 = Scoreboard()
    b2.import_state(b.export_state())
    b2.add_penalty("home", 10, 7)                   # the same game second: one call, the 10 waits for the 2
    assert tens(b2) == [(7, 600, True), None]


def test_the_game_second_of_a_10_survives_an_autosave_so_a_minor_of_the_same_second_joins_its_call():
    b = Scoreboard()
    at(b, 100.4)
    b.add_penalty("home", 10, 7)
    b2 = Scoreboard()
    b2.import_state(b.export_state())
    b2.add_penalty("home", 2, 7)
    assert tens(b2) == [(7, 600, True), None]


def test_a_2_at_0_s_and_a_10_at_1_s_are_two_calls():
    b = Scoreboard()
    at(b, 0.0)
    b.add_penalty("home", 2, 7)
    at(b, 1.0)
    b.add_penalty("home", 10, 7)                    # the next game second: its own call, it counts at once
    assert tens(b) == [(7, 600, False), None] and b.home.lamp(0)
    assert b.home.penalties[0].chain is None


def test_an_undone_release_leaves_no_minor_waiting_while_a_row_is_free():
    b = Scoreboard()
    b.add_penalty("guest", 2, 1)                    # 0:00 to 2:00
    played(b, 30)
    b.add_penalty("guest", 2, 2)                    # 0:30 to 2:30
    b.add_penalty("guest", 2, 3)                    # waits
    played(b, 10)
    b.goal("home")                                  # 0:40: releases #1 (80 s left), #3 moves up into row 1
    assert pens(b, "guest") == [(3, 120), (2, 110)]
    played(b, 115)                                  # 2:35: #2 is over, nothing waits
    assert pens(b, "guest") == [(3, 5), None]
    b.undo_release()                                # #1 comes back to row 1; #3 goes back, row 2 is free: it moves up
    assert pens(b, "guest") == [(1, 80), (3, 5)] and queue(b, "guest") == []
    assert b._replay_matches()


# ---- #206 review: one period.end stamp for both buttons, the period in the call key ------------------------------------
def journal_end(tmp_path, leave, count_down=False):
    b = Scoreboard(count_down=count_down)
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5)
    attach(b, j)
    b.begin_game()
    b.start_clock()
    b.stop_clock()
    at(b, 754.6)
    getattr(b, leave)()
    end = [e for e in j.since() if e["type"] == "period.end"]
    assert len(end) == 1
    return {k: end[0][k] for k in ("type", "period", "gs", "elapsed", "body")}


@pytest.mark.parametrize("count_down", [False, True])
def test_both_buttons_stamp_period_end_at_the_nominal_period_end(tmp_path, count_down):
    by_end = journal_end(tmp_path / "end", "end_period", count_down)
    by_next = journal_end(tmp_path / "next", "next_period", count_down)
    assert by_end == by_next == {"type": "period.end", "period": 1, "gs": 1200, "elapsed": 1200.0, "body": {"period": 1}}


def test_next_period_from_a_mid_period_break_stamps_the_nominal_end_of_period_2(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5)
    attach(b, j)
    b.begin_game()
    b.end_period()
    b.next_period()
    b.start_clock()
    b.stop_clock()
    at(b, 300)
    b.start_intermission()
    b.next_period()
    end = [e for e in j.since() if e["type"] == "period.end"][-1]
    assert (end["period"], end["gs"], end["elapsed"]) == (2, 2400, 1200.0)


def carried_and_new(save):
    b = Scoreboard()
    at(b, 1199.4)
    b.add_penalty("home", 5, 7)                     # period 1 at 19:59, carries 4:59
    b.next_period()
    if save:
        b2 = Scoreboard()
        b2.import_state(b.export_state())
        b = b2
    at(b, 1199.4)
    b.add_penalty("home", 10, 7)                    # period 2 at 19:59: another call, the 10 counts at once
    return b


@pytest.mark.parametrize("save", [False, True])
def test_the_same_second_of_another_period_is_another_call(save):
    b = carried_and_new(save)
    assert pens(b) == [(7, 299), None] and b.home.penalties[0].chain is None
    assert tens(b) == [(7, 600, False), None] and b.home.lamp(0)


@pytest.mark.parametrize("save", [False, True])
def test_the_same_second_of_the_same_period_is_still_one_call_after_a_save(save):
    b = Scoreboard()
    b.period = 2
    at(b, 1199.4)
    b.add_penalty("home", 5, 7)
    if save:
        b2 = Scoreboard()
        b2.import_state(b.export_state())
        b = b2
    b.add_penalty("home", 10, 7)
    assert tens(b) == [(7, 600, True), None]


def test_an_older_save_without_the_period_still_loads():
    b = Scoreboard()
    at(b, 100.4)
    b.add_penalty("home", 2, 7)
    b.add_penalty("home", 10, 8)
    d = b.export_state()
    for p in [*d["home"]["penalties"], *d["home"]["queue"]]:
        p.pop("period", None)
        p.pop("at", None)
    for m in d["home"]["mis_meta"]:
        m.pop("period", None)
        m.pop("at", None)
    b2 = Scoreboard()
    b2.import_state(d)
    assert pens(b2) == [(7, 120), None] and tens(b2) == [None, (8, 600, False)]
    b2.add_penalty("home", 10, 7)                   # no game second saved: no call to join, it counts at once
    assert tens(b2) == [(7, 600, False), (8, 600, False)]


# ---- #206 review 2: 10s ranked by (start period, start time); the lamp switch off is a recorded penalty action ----------
def ten_board():
    """Period 1: 10s for #1 and #2 at 19:00 hold the lamps, #3 at 19:30 counts in the reserve. Period 2 at 0:00: #4."""
    b = Scoreboard()
    at(b, 1140)
    b.add_penalty("home", 10, 1)
    b.add_penalty("home", 10, 2)
    played(b, 30)
    b.add_penalty("home", 10, 3)
    played(b, 30)                                   # the clock runs out at 20:00
    b.next_period()
    return b


def lamp_numbers(b, side="home"):
    t = b.team(side)
    return [t.mis_meta[i]["number"] if t.misconducts[i] > 0 else None for i in range(2)]


@pytest.mark.parametrize("save", [False, True])
def test_a_10_of_period_1_ranks_ahead_of_one_that_began_in_period_2(save):
    b = ten_board()
    if save:
        b2 = Scoreboard()
        b2.import_state(b.export_state())
        b = b2
    b.add_penalty("home", 10, 4)                    # 0:00 of period 2: it began last, it goes to the reserve
    assert lamp_numbers(b) == [1, 2] and [q.number for q in b.home.queue] == [3, 4]
    b.clear_misconduct("home", 0)                   # a lamp frees: the 10 of period 1 gets one, not #4
    assert lamp_numbers(b) == [3, 2] and [q.number for q in b.home.queue] == [4]   # #3 takes the freed lamp (#249)


def test_an_older_save_without_the_start_period_still_loads():
    b = ten_board()
    d = b.export_state()
    for m in d["home"]["mis_meta"]:
        m.pop("t0_period", None)
        m.pop("t0", None)
    for q in d["home"]["queue"]:
        q.pop("t0_period", None)
        q.pop("t0", None)
    b2 = Scoreboard()
    b2.import_state(d)                              # the start times come from the times left, in this period
    b2.add_penalty("home", 10, 4)
    assert lamp_numbers(b2) == [1, 2] and [q.number for q in b2.home.queue] == [3, 4]


def test_the_lamp_switch_off_is_replayed_after_a_clock_set():
    b = Scoreboard()
    b.add_penalty("home", 10, 1)
    b.add_penalty("home", 10, 2)
    played(b, 100)
    b.set_ten_min_lamp("home", False)               # 1:40: both 10s are gone
    played(b, 100)
    assert lamp_numbers(b) == [None, None]
    b.set_clock_display(150)                        # back, but after the switch: they stay gone
    assert lamp_numbers(b) == [None, None] and b._replay_matches()
    b.set_clock_display(50)                         # before the switch: they are there, as with any later edit
    assert lamp_numbers(b) == [1, 2] and sec(b.home.misconducts[0]) == 550
    b.set_clock_display(150)                        # the game time reaches the switch again
    assert lamp_numbers(b) == [None, None] and b._replay_matches()


def test_the_lamp_switch_off_replayed_keeps_the_manual_lamp_the_operator_set_later():
    b = Scoreboard()
    b.add_penalty("home", 10, 1)
    played(b, 100)
    b.set_ten_min_lamp("home", False)
    b.set_ten_min_lamp("home", True)                # the operator lights the lamp by hand afterwards
    b.set_clock_display(120)
    b.set_clock_display(110)
    assert b.home.ten_min_manual and lamp_numbers(b) == [None, None]


def test_a_save_keeps_the_start_of_a_reserve_10_whose_time_was_edited():
    b = ten_board()
    b.add_penalty("home", 10, 4)
    three = next(q for q in b.home.queue if q.number == 3)
    b.edit_penalty("home", pid=three.pid, remaining=1190)   # its time typed above its length: the time left no longer
    played(b, 30)                                           # says when it began, only the saved start does
    assert [q.number for q in b.home.queue] == [3, 4]
    b2 = Scoreboard()
    b2.import_state(b.export_state())
    assert [q.number for q in b2.home.queue] == [3, 4]
    b2.clear_misconduct("home", 0)
    assert sorted(lamp_numbers(b2)) == [2, 3] and [q.number for q in b2.home.queue] == [4]


# ---- #206 review 3: the break after a natural end moves nothing; an older save's reserve 10 does not outrank a lamp ----
def test_ending_from_the_break_after_a_natural_period_end_does_not_move_the_penalties(monkeypatch):
    fake_time(monkeypatch)
    b = Scoreboard()
    at(b, 1140)
    b.add_penalty("home", 2, 4)                     # 19:00 to 21:00: 1:00 left at the period's end
    played(b, 60)
    b.end_period()                                  # the natural end
    assert b.phase == "intermission" and pens(b) == [(4, 60), None]
    b.set_clock_display(600)                        # the clock is made ready in the break (10:00)
    b.end_period()
    assert pens(b) == [(4, 60), None] and b.home.penalties[0].remaining == pytest.approx(60.0, abs=1e-9)
    b.next_period()
    assert b.period == 2 and pens(b) == [(4, 60), None]


def test_an_older_save_without_the_period_of_a_reserve_10_does_not_rank_it_ahead_of_a_lamp_10():
    b = Scoreboard()
    at(b, 100)
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)                # #1 and #2 on the lamps, #3 in the reserve, all at 1:40
    assert lamp_numbers(b) == [1, 2] and [q.number for q in b.home.queue] == [3]
    d = b.export_state()
    for q in d["home"]["queue"]:
        q.pop("period", None)
    d["period"] = 2                                 # the save is in period 2; the lamps were entered in period 1
    for m in d["home"]["mis_meta"]:
        m["at"] = 200
    b2 = Scoreboard()
    b2.import_state(d)
    assert lamp_numbers(b2) == [1, 2] and [q.number for q in b2.home.queue] == [3]
