import math
import random
import time

import pytest
from clock_fakes import faceoff_after_event  # noqa: F401 (the fixture)

from stadionuhr.presets import PRESETS
from stadionuhr.state import Scoreboard

# #355: a penalty or a goal stops the running clock. Tests about penalty timing on a running clock that tick with their
# own time take the faceoff at once after such an entry, at the test's own time (tests/clock_fakes.py, #363)
ON_A_RUNNING_CLOCK = pytest.mark.usefixtures("faceoff_after_event")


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


def test_presets_match_hockey_online():
    assert PRESETS["DEB_SENIOR"].periods == 3 and PRESETS["DEB_SENIOR"].period_minutes == 20
    assert PRESETS["DEB_U9_A"].periods == 1 and PRESETS["DEB_U9_A"].period_minutes == 32
    assert PRESETS["DEB_U7"].running_time and PRESETS["DEB_U7"].timeouts_per_team == 0


def test_shift_horn_every_minute_and_end():
    b = Scoreboard(preset="DEB_U7")           # 1 x 24 min, shift horn on
    t = started(b)
    run(b, t, 24 * 60 + 2)
    horns = [e["reason"] for e in b.drain_events()]
    assert horns.count("shift") == 23          # minutes 1..23, minute 24 is the end signal
    assert horns[-1] == "period_end"
    assert b.phase == "final"


def test_manual_jump_is_silent_and_runs_the_penalties_on_with_the_game_time():
    # #71: a clock set moves the penalties with the game clock (tests/test_clock_set_penalties.py), never with a horn
    b = Scoreboard(preset="DEB_U7")
    b.add_penalty("home", 2)
    b.set_clock_display(10 * 60)
    b.tick(now=0)
    assert b.drain_events() == []
    assert not b.home.penalties[0].active


def test_penalties_run_on_game_time_only():
    b = Scoreboard()
    b.add_penalty("home", 2, 44)
    t = started(b)
    t = run(b, t, 30)
    b.clock.stop(now=t)
    run(b, t, 100)                            # clock stopped, penalty must not move
    assert b.home.penalties[0].remaining == pytest.approx(90, abs=0.6)


def test_third_penalty_waits_and_moves_up():
    b = Scoreboard()
    for _ in range(3):
        b.add_penalty("guest", 2)
    assert b.guest.active_penalties() == 2 and len(b.guest.queue) == 1
    t = started(b)
    run(b, t, 121)
    assert b.guest.active_penalties() == 1 and not b.guest.queue


def test_powerplay_goal_ends_shortest_minor():
    b = Scoreboard()
    b.add_penalty("guest", 2)
    t = started(b)
    run(b, t, 30)
    b.add_penalty("guest", 2)
    b.goal("home")
    rem = [p.remaining for p in b.guest.penalties]
    assert sorted(rem)[0] == 0 and max(rem) == pytest.approx(120, abs=0.6)
    assert b.home.score == 1


def test_major_not_ended_by_goal():
    b = Scoreboard()
    b.add_penalty("guest", 5)
    b.goal("home")
    assert b.guest.penalties[0].remaining == 300


def test_misconduct_lights_ten_min_and_expires():
    b = Scoreboard()
    b.add_penalty("home", 10)
    assert b.home.ten_min and b.home.active_penalties() == 0
    t = started(b)
    run(b, t, 601)
    assert not b.home.ten_min


def test_period_end_starts_intermission_and_next_period():
    b = Scoreboard()
    b.intermission_s = 60
    t = started(b)
    t = run(b, t, 20 * 60 + 1, step=1)
    assert b.phase == "intermission" and b.intermission.active
    run(b, t, 61)
    reasons = [e["reason"] for e in b.drain_events()]
    assert reasons == ["period_end", "intermission_end"]
    b.start_clock()
    assert b.period == 2 and b.phase == "game"


def test_timeout_stops_clock_and_counts_down():
    b = Scoreboard()
    t = started(b)
    b.call_timeout("home")
    assert not b.clock.running and b.timeout.active
    with pytest.raises(ValueError):
        b.call_timeout("home")


def test_held_penalty_survives_goal_and_undo_restores_release():
    b = Scoreboard()
    b.add_penalty("guest", 2, 12)
    b.add_penalty("guest", 2, 7)
    b.edit_penalty("guest", 0, hold=True)
    b.goal("home")                               # guest has 1 strength penalty vs 0, releases #7 only
    assert b.guest.penalties[0].number == 12 and b.guest.penalties[0].active
    assert not b.guest.penalties[1].active
    b.undo_release()
    assert b.guest.penalties[1].number == 7 and b.guest.penalties[1].remaining == 120


def test_coincidental_held_penalties_do_not_create_powerplay():
    b = Scoreboard()
    b.add_penalty("home", 2, 5)
    b.add_penalty("guest", 2, 9)
    b.edit_penalty("home", 0, hold=True)
    b.edit_penalty("guest", 0, hold=True)
    b.goal("home")
    assert b.guest.penalties[0].active


def test_auto_release_off_and_manual_time_edit():
    b = Scoreboard()
    b.auto_release = False
    b.add_penalty("guest", 2)
    b.goal("home")
    assert b.guest.penalties[0].active
    b.edit_penalty("guest", 0, remaining=37)
    assert b.guest.penalties[0].remaining == 37
    b.edit_penalty("guest", 0, adjust=-40)
    assert not b.guest.penalties[0].active
    b.edit_penalty("guest", 1, remaining=90, number=21, set_number=True)
    assert b.guest.penalties[1].number == 21 and b.guest.penalties[1].length == 90


def test_hobby_preset_two_halves_of_30():
    b = Scoreboard(preset="HOBBY_2X30")
    assert b.periods == 2 and b.clock.period_length == 30 * 60
    assert b.intermission_s == 5 * 60 and b.timeouts_per_team == 1 and b.timeout_s == 30


def test_double_minor_runs_in_one_row_one_after_the_other():
    b = Scoreboard()
    b.add_penalty("home", 2, 8, double=True)
    assert b.home.active_penalties() == 1 and b.home.penalties[0].follow == 120
    t = started(b)
    t = run(b, t, 121)
    p = b.home.penalties[0]
    assert p.active and p.number == 8 and p.follow == 0 and p.remaining > 118
    run(b, t, 121)
    assert not b.home.penalties[0].active


def test_powerplay_goal_on_double_minor_starts_second_part():
    b = Scoreboard()
    b.add_penalty("guest", 2, 4, double=True)
    b.goal("home")
    p = b.guest.penalties[0]
    assert p.active and p.remaining == 120 and p.follow == 0


@ON_A_RUNNING_CLOCK
def test_two_misconduct_rows_per_team():
    b = Scoreboard()
    b.add_penalty("home", 10, 3)
    t = started(b)
    t = run(b, t, 60)
    b.add_penalty("home", 10, 9)
    assert sorted(round(m) for m in b.home.misconducts) == [540, 600]
    run(b, t, 545)
    assert b.home.ten_min and b.home.misconducts.count(0.0) == 1


def test_score_stops_at_99():
    b = Scoreboard()
    b.home.score = 98
    b.goal("home")
    b.goal("home")
    assert b.home.score == 99


# ---- review fixes ---------------------------------------------------------
def test_undo_release_of_a_double_minor_adds_no_time():
    b = Scoreboard()
    b.add_penalty("guest", 2, 4, double=True)
    b.goal("home")                        # first minor released, the second one starts
    b.undo_release()
    p = b.guest.penalties[0]
    assert p.remaining == 120 and p.follow == 120 and p.number == 4
    assert b.guest.queue == [] and not b.guest.penalties[1].active


def test_undo_release_puts_the_moved_up_penalty_back_in_the_queue():
    b = Scoreboard()
    b.add_penalty("guest", 2, 5)
    b.add_penalty("guest", 2, 6)
    b.add_penalty("guest", 2, 9)
    b.goal("home")
    assert b.guest.penalties[0].number == 9 and b.guest.queue == []
    b.undo_release()
    assert [p.number for p in b.guest.penalties] == [5, 6] and [p.number for p in b.guest.queue] == [9]


def test_loop_stall_keeps_penalty_time_correct(caplog):
    b = Scoreboard()
    b.add_penalty("home", 2)
    started(b)
    b.tick(now=8.0)                       # the loop stalled 8 s while the clock ran
    assert b.home.penalties[0].remaining == pytest.approx(112)
    assert "stall" in caplog.text.lower()


def test_start_intermission_stops_the_clock():
    b = Scoreboard()
    b.start_clock()
    b.start_intermission(60)
    assert not b.clock.running and b.intermission.active


def pp(b):
    return b.snapshot()["powerplay"]


def test_powerplay_even_strength():
    assert pp(Scoreboard()) == {"home_skaters": 5, "guest_skaters": 5, "advantage": None, "next_change_s": None}


def test_powerplay_5v4_with_time_to_next_change():
    b = Scoreboard()
    b.add_penalty("guest", 2)
    p = pp(b)
    assert (p["home_skaters"], p["guest_skaters"], p["advantage"]) == (5, 4, "home")
    assert p["next_change_s"] == 120


def test_powerplay_5v3_two_minors_uses_shortest():
    b = Scoreboard()
    b.add_penalty("home", 2)
    t = started(b)
    run(b, t, 30)
    b.add_penalty("home", 2)
    p = pp(b)
    assert (p["home_skaters"], p["guest_skaters"], p["advantage"]) == (3, 5, "guest")
    assert p["next_change_s"] == pytest.approx(90, abs=0.6)


def test_powerplay_4v4_coincidental_has_no_advantage():
    b = Scoreboard()
    b.add_penalty("home", 2)
    b.add_penalty("guest", 2)
    p = pp(b)
    assert (p["home_skaters"], p["guest_skaters"], p["advantage"], p["next_change_s"]) == (5, 5, None, None)   # #387, #422: held, stays 5 on 5
    b.edit_penalty("home", 0, hold=False)
    b.edit_penalty("guest", 0, hold=False)          # undone: they count again
    p = pp(b)
    assert (p["home_skaters"], p["guest_skaters"], p["advantage"], p["next_change_s"]) == (4, 4, None, None)


def test_powerplay_misconduct_has_no_effect():
    b = Scoreboard()
    b.add_penalty("guest", 10)
    assert pp(b)["advantage"] is None and pp(b)["guest_skaters"] == 5


def test_powerplay_held_penalty_does_not_count():
    b = Scoreboard()
    b.add_penalty("guest", 2)
    b.add_penalty("home", 2)
    b.edit_penalty("guest", 0, hold=False)          # (an equal pair is marked held by itself, #387: one edit takes back both)
    b.edit_penalty("home", 0, hold=True)            # then a hold by hand on home alone
    p = pp(b)
    assert (p["home_skaters"], p["guest_skaters"], p["advantage"]) == (5, 4, "home")


def test_powerplay_ends_with_goal_on_minor():
    b = Scoreboard()
    b.add_penalty("guest", 2)
    assert pp(b)["advantage"] == "home"
    b.goal("home")
    assert pp(b)["advantage"] is None


# ---- 10-minute rows (two lamps per team) and 2+10 ----------------------------------------------------------

def rows(b, team="guest"):
    return b.snapshot()[team]["misconduct_rows"]


def test_misconduct_goes_to_first_free_row_with_number_and_name():
    b = Scoreboard()
    b.add_penalty("guest", 10, 44, name="Berger")
    b.add_penalty("guest", 10, 7)
    r = rows(b)
    assert (r[0]["number"], r[0]["name"], r[0]["remaining"], r[0]["lamp"]) == (44, "Berger", 600, True)
    assert (r[1]["number"], r[1]["lamp"]) == (7, True)
    assert b.snapshot()["guest"]["misconducts"] == [600, 600]


def test_two_plus_ten_waits_until_the_minor_of_that_player_ends():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, misconduct=True)
    r = rows(b)
    assert r[0]["waiting"] and not r[0]["lamp"] and r[0]["remaining"] == 600
    assert not b.guest.ten_min
    t = started(b)
    run(b, t, 60)
    assert rows(b)[0]["remaining"] == 600           # still waiting while the minor runs
    run(b, t, 61)                                   # minor over
    r = rows(b)
    assert not r[0]["waiting"] and r[0]["lamp"] and b.guest.ten_min
    run(b, t, 30)
    assert rows(b)[0]["remaining"] == pytest.approx(570, abs=1.0)


def test_two_plus_ten_of_another_player_does_not_wait():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17)
    b.add_penalty("guest", 10, 9)
    r = next(x for x in rows(b) if x["number"] == 9)     # (#203: on the lamp of the row without a minor)
    assert not r["waiting"] and r["lamp"]


def test_waiting_misconduct_starts_when_the_minor_is_released_by_a_goal():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, misconduct=True)
    b.goal("home")
    assert not rows(b)[0]["waiting"] and rows(b)[0]["lamp"]


def test_waiting_misconduct_survives_save_and_restore():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, name="Kowalski", misconduct=True)
    b2 = Scoreboard()
    b2.import_state(b.export_state())
    r = rows(b2)[0]
    assert r["waiting"] and r["number"] == 17 and r["name"] == "Kowalski"


def test_edit_and_clear_misconduct_row():
    b = Scoreboard()
    b.add_penalty("guest", 10, 5)
    b.add_penalty("guest", 10, 6)
    b.edit_misconduct("guest", 1, adjust=-60, set_number=True, number=8, name="X")
    r = rows(b)
    assert (r[1]["remaining"], r[1]["number"], r[1]["name"]) == (540, 8, "X")
    b.edit_misconduct("guest", 0, remaining=125)
    assert rows(b)[0]["remaining"] == 125 and rows(b)[0]["number"] == 5
    b.clear_misconduct("guest", 0)
    r = rows(b)
    assert r[0]["remaining"] == 0 and r[0]["number"] is None and not r[0]["lamp"] and r[1]["lamp"]   # the one left keeps lamp 2 (#249)


def test_misconduct_row_clears_itself_at_zero():
    b = Scoreboard()
    b.add_penalty("guest", 10, 5)
    t = started(b)
    run(b, t, 601)
    r = rows(b)[0]
    assert r["remaining"] == 0 and r["number"] is None and not b.guest.ten_min


# ---- review fixes: next_change_s, undo after ticks, minor added after the 10 ------------------------------------

def test_powerplay_next_change_skips_the_expiry_that_changes_nothing():
    b = Scoreboard()
    b.add_penalty("home", 2)
    t = started(b)
    run(b, t, 30)
    b.add_penalty("home", 2)                       # 3v5: first minor ends in 90 s, but the second keeps it at 4v5
    p = pp(b)
    assert (p["home_skaters"], p["advantage"]) == (3, "guest")
    assert p["next_change_s"] == pytest.approx(90, abs=0.6)    # 3 -> 4 skaters at the first expiry
    b2 = Scoreboard()
    b2.add_penalty("home", 2, double=True)         # 2+2: one row, 4v5 for 4 minutes
    assert pp(b2)["next_change_s"] == 240
    b3 = Scoreboard()                              # both slots busy, a third queued: 5v3 until a slot frees, then still 4
    for _ in range(3):
        b3.add_penalty("home", 2)
    assert (pp(b3)["home_skaters"], pp(b3)["next_change_s"]) == (3, 120)
    b4 = Scoreboard()
    b4.add_penalty("home", 2)
    b4.add_penalty("home", 2)
    b4.add_penalty("home", 2)
    t = started(b4)
    run(b4, t, 120)                                # first two end together, the queued one takes a slot: 4 skaters, ends in 120
    assert (pp(b4)["home_skaters"], pp(b4)["next_change_s"]) == (4, pytest.approx(120, abs=0.6))


def test_powerplay_next_change_ignores_a_held_penalty_expiring_first():
    b = Scoreboard()
    b.add_penalty("guest", 2)
    b.add_penalty("home", 2)
    b.edit_penalty("guest", 0, hold=False)          # (an equal pair is marked held by itself, #387: one edit takes back both)
    b.edit_penalty("home", 0, hold=True)            # then a hold by hand on home alone
    b.add_penalty("guest", 5)
    b.edit_penalty("guest", 1, remaining=300)
    p = pp(b)
    assert p["advantage"] == "home" and p["next_change_s"] == 120


def test_powerplay_next_change_is_none_when_nothing_running_changes_it():
    b = Scoreboard()
    b.add_penalty("home", 2)
    b.edit_penalty("home", 0, hold=True)
    b.add_penalty("guest", 2)
    assert pp(b)["next_change_s"] is not None      # 5v4: guest minor ends in 120
    b.edit_penalty("guest", 0, hold=True)
    assert pp(b)["advantage"] is None and pp(b)["next_change_s"] is None


def test_undo_release_after_ticks_restores_the_waiting_misconduct():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, misconduct=True)
    b.goal("home")                                 # releases the minor, the 10 runs
    t = started(b)
    run(b, t, 20)
    assert rows(b)[0]["lamp"] and rows(b)[0]["remaining"] == pytest.approx(580, abs=1.0)
    b.undo_release()                               # minor is back: the 10 waits again and does not run
    r = rows(b)[0]
    assert r["waiting"] and not r["lamp"] and not b.guest.ten_min
    left = r["remaining"]
    run(b, t + 20, 30)
    assert rows(b)[0]["remaining"] == left


@ON_A_RUNNING_CLOCK
def test_a_10_counts_at_once_whatever_other_minors_of_the_player_run_or_come_later():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("guest", 2, 17)
    t = run(b, t, 2)
    b.add_penalty("guest", 10, 17)                  # another call (another game second): it does not wait (hockey-online, #203)
    assert any(r["lamp"] for r in rows(b))
    b2 = Scoreboard()
    t = started(b2)
    b2.add_penalty("guest", 10, 17)
    t = run(b2, t, 2)
    b2.add_penalty("guest", 2, 17)                  # a minor after the 10 does not pause it either
    assert any(r["lamp"] and not r["waiting"] for r in rows(b2)) and b2.guest.ten_min
    b3 = Scoreboard()                               # a queued minor of that player does not matter
    t = started(b3)
    for n in (1, 2, 17):
        b3.add_penalty("guest", 2, n)
    t = run(b3, t, 2)
    b3.add_penalty("guest", 10, 17)
    assert any(r["lamp"] for r in rows(b3))


def test_a_2_and_a_10_of_one_player_entered_in_the_same_game_second_are_one_call():
    """hockey-online sameCall (team, offender, time): the 10 starts after that 2, whichever was entered first."""
    for first in ("2", "10"):
        b = Scoreboard()
        for kind in ((2, 10) if first == "2" else (10, 2)):
            b.add_penalty("guest", kind, 17)
        assert any(r["waiting"] and r["number"] == 17 for r in rows(b)) and not b.guest.ten_min
        t = started(b)
        run(b, t, 121)
        assert any(r["lamp"] and r["number"] == 17 for r in rows(b)) and b.guest.ten_min


@ON_A_RUNNING_CLOCK
def test_minor_after_a_counting_misconduct_does_not_pause_it():
    b = Scoreboard()
    b.add_penalty("guest", 10, 17)
    t = started(b)
    run(b, t, 240)
    left = rows(b)[0]["remaining"]
    assert left == pytest.approx(360, abs=1.0)
    b.add_penalty("guest", 2, 17)                  # served by a substitute: the 10 keeps running
    r = rows(b)[0]
    assert not r["waiting"] and r["lamp"] and b.guest.ten_min
    run(b, t + 240, 30)
    assert rows(b)[0]["remaining"] == pytest.approx(left - 30, abs=1.0)


def test_edits_of_the_minor_number_and_time_do_not_change_when_the_10_of_its_call_starts():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, misconduct=True)
    b.edit_penalty("guest", 0, number=71, set_number=True)
    b.set_penalty("guest", 0, 2, 5)                 # the slot keeps its chain: replacing the minor does not free its 10
    assert rows(b)[0]["waiting"]
    b.clear_penalty("guest", slot=0)
    assert rows(b)[0]["lamp"]


def test_ten_waits_until_both_minors_of_the_player_are_served():
    b = Scoreboard()
    b.add_penalty("guest", 2, 5)
    b.add_penalty("guest", 2, 6)
    b.add_penalty("guest", 2, 17, misconduct=True)  # queued (both slots busy), its 10 waits with it
    b.add_penalty("guest", 2, 17)                   # another call of #17: does not matter for that 10
    assert any(r["waiting"] and r["number"] == 17 for r in rows(b))
    t = started(b)
    t = run(b, t, 121)                             # #5 and #6 end, the queued #17 minor moves up
    assert any(r["waiting"] and r["number"] == 17 and r["remaining"] == 600 for r in rows(b))
    run(b, t, 120)
    assert any(r["lamp"] and r["number"] == 17 for r in rows(b))


def test_renumbered_minor_keeps_the_ten_of_its_call_waiting():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, misconduct=True)
    assert rows(b)[0]["waiting"]
    b.edit_penalty("guest", 0, number=71, set_number=True)      # the call, not the number, ties them (hockey-online, #203)
    assert rows(b)[0]["waiting"] and not b.guest.ten_min


def test_held_minor_and_second_half_of_a_double_minor_keep_the_ten_waiting():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, double=True, misconduct=True)
    t = started(b)
    t = run(b, t, 125)                             # first half over, the second half runs
    assert rows(b)[0]["waiting"]
    run(b, t, 120)
    assert not rows(b)[0]["waiting"]
    b2 = Scoreboard()
    b2.add_penalty("guest", 2, 17, misconduct=True)
    b2.edit_penalty("guest", 0, hold=True)
    assert rows(b2)[0]["waiting"]


def test_undo_release_after_ticks_waits_again_with_the_time_restored():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, misconduct=True)
    b.goal("home")
    t = started(b)
    run(b, t, 20)
    assert rows(b)[0]["remaining"] == pytest.approx(580, abs=1.0)
    b.undo_release()
    r = rows(b)[0]
    assert r["waiting"] and not r["lamp"] and r["remaining"] == 600
    run(b, t + 20, 30)
    assert rows(b)[0]["remaining"] == 600


def test_export_import_round_trip_keeps_started_and_waiting(monkeypatch):
    fake_time(monkeypatch, 10.0)                    # the export reads the clock: the test's game time, not the real one
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, misconduct=True)
    b.add_penalty("guest", 10, 5)
    t = started(b)
    run(b, t, 10)
    d = b.export_state()
    assert [m["started"] for m in d["guest"]["mis_meta"]] == [False, True]
    b2 = Scoreboard()
    b2.import_state(d)
    assert [r["waiting"] for r in rows(b2)] == [True, False]
    b2.goal("home")                                 # releases the minor: the 10 for #17 is free
    assert not rows(b2)[0]["waiting"]


def test_old_saves_map_to_started():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, misconduct=True)
    b.add_penalty("guest", 2, 17, misconduct=True)
    base = b.export_state()
    ch = [p["chain"] for p in base["guest"]["penalties"]]

    def load(m0, m1, mis=(600.0, 600.0)):
        m0, m1 = {**m0, "chain": ch[0]}, {**m1, "chain": ch[0]}      # (a saved 2+10 chain; old saves waited by number)
        d = {**base, "guest": {**base["guest"], "misconducts": list(mis), "mis_meta": [m0, m1]}}
        x = Scoreboard()
        x.import_state(d)
        return rows(x)

    def started_flags(r):               # the lamps are in the order of the player's row (#203): compare what waits, not where
        return sorted(x["waiting"] for x in r)

    r = load({"number": 17, "name": "", "length": 600.0, "wait": True}, {"number": 17, "name": "", "length": 600.0, "wait": False})
    assert started_flags(r) == [False, True]                                    # started = not wait
    r = load({"number": 17, "name": "", "length": 600.0, "link": 3, "started": False},
             {"number": 17, "name": "", "length": 600.0, "link": 9, "started": True})   # 2e9137c saves: link is ignored
    assert started_flags(r) == [False, True]
    r = load({"number": 17, "name": "", "length": 600.0, "link": 3}, {"number": 17, "name": "", "length": 600.0}, (600.0, 300.0))
    assert started_flags(r) == [False, True]                                    # neither: started = remaining < length


def test_undo_release_keeps_an_unnumbered_ten_entered_after_the_release():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17)
    b.goal("home")
    b.add_penalty("guest", 10)                      # no number, entered during the stoppage
    assert b.guest.misconduct_remaining == 600
    b.undo_release()
    assert b.guest.misconduct_remaining == 600 and b.snapshot()["guest"]["ten_min"]


@ON_A_RUNNING_CLOCK
def test_undo_release_does_not_rewind_a_ten_that_was_counting_before():
    b = Scoreboard()
    b.add_penalty("guest", 10, 7)
    t = started(b)
    run(b, t, 10)                                   # #7's 10 counts: 590
    b.add_penalty("guest", 2, 5)
    b.goal("home")                                  # releases #5
    run(b, t + 10, 60)
    before = b.guest.misconduct_remaining           # (#203: the lamp follows the rows, the time is what counts)
    assert before == pytest.approx(530, abs=1.0)
    b.undo_release()
    assert b.guest.misconduct_remaining == pytest.approx(before, abs=0.01)


def test_a_goal_that_releases_nothing_ends_the_undo_of_the_previous_release():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17)
    b.goal("home")
    b.goal("home")                                  # nothing to release now
    with pytest.raises(ValueError):
        b.undo_release()



# ---- penalty seconds tick in sync with the game clock (owner finding: jittery panel and board) -------------------
def pen_second(r):
    """The whole second a penalty time shows (panel m:ss and the XD rows both round up)."""
    return math.ceil(r - 1e-9) if r > 0 else 0


def shown_clock(b):
    """The clock second shown at the game time the penalties were last brought up to (the last tick)."""
    e = b._last_elapsed
    return b.clock.shown(b.clock.period_length - e if b.clock.count_down else e)


def locked(b, r):
    """``r`` has the sub-second phase of the game clock: it reaches a whole second exactly when the clock's shown
    second changes (penalties expire at a game-clock instant; whole period lengths, so up and down agree)."""
    return abs((r + b._last_elapsed + 0.5) % 1 - 0.5) < 1e-6


def items(b):
    """Every penalty time that counts right now: slots and 10-min rows that are not waiting, keyed by identity."""
    out = {}
    for side in ("home", "guest"):
        t = b.team(side)
        for i, p in enumerate(t.penalties):
            if p.active:
                out[(side, "slot", i, id(p), p.follow > 0)] = p.remaining
        for i in range(2):
            if t.misconducts[i] > 0 and not t.mis_waiting(i):
                out[(side, "mis", i, t.mis_meta[i]["number"])] = t.misconducts[i]
    return out


class Sync:
    """Ticks a board with ragged steps and checks after every tick that every counting penalty time is phase-locked
    to the clock and changes its shown second in exactly the ticks in which the clock's shown second changes; and
    that the snapshot (what the panel renders with m:ss, rounding up) shows the same seconds."""

    def __init__(self, b, now, seed=7):
        self.b, self.now, self.rng = b, now, random.Random(seed)
        self.prev = shown_clock(b), items(b)
        self.changes = 0

    def check(self):
        b = self.b
        shown, its = shown_clock(b), items(b)
        pshown, pits = self.prev
        for k, r in its.items():
            assert locked(b, r), (k, r, b._last_elapsed)
            if k in pits:
                assert (pen_second(r) != pen_second(pits[k])) == (shown != pshown), (k, pits[k], r, pshown, shown)
        snap = b.snapshot()
        for side in ("home", "guest"):
            d, t = snap[side], b.team(side)
            assert [math.ceil(p["remaining"]) for p in d["penalties"]] == [pen_second(p.remaining) for p in t.penalties]
            assert [math.ceil(r["remaining"]) for r in d["misconduct_rows"]] == [pen_second(m) for m in t.misconducts]
        self.changes += shown != pshown
        self.prev = shown, its

    def to(self, target, exact=()):
        while self.now < target - 1e-12:
            nxt = self.now + min(self.rng.uniform(0.013, 0.11), target - self.now)
            for x in exact:                                # also land exactly on some whole seconds
                if self.now < x < nxt:
                    nxt = x
            self.now = nxt
            self.b.tick(now=self.now)
            self.check()
        return self.now


@ON_A_RUNNING_CLOCK
def test_penalties_added_apart_tick_in_the_same_ticks_as_the_clock():
    b = Scoreboard()
    started(b, 0.0)
    s = Sync(b, 0.0)
    s.to(5.21)
    b.add_penalty("home", 2, 17)
    s.to(5.58)                                             # 0.37 s later
    b.add_penalty("home", 2, 23)
    s.check()
    s.to(12.83)
    b.add_penalty("home", 10, 23)                          # waits for #23's minor, starts later
    s.to(40.63)
    b.add_penalty("guest", 10, 9)                          # starts at once, mid-second
    s.to(50.91)
    b.add_penalty("guest", 2, 4, double=True)              # 2+2: the second minor starts when the first ends
    s.to(60.47)
    b.add_penalty("home", 2, 30)                           # queued, moves up when #17's minor ends
    assert len(b.home.queue) == 1
    s.check()
    s.to(400.0, exact=[float(x) for x in range(100, 400, 7)])
    assert s.changes > 390
    assert not b.home.queue and next(m for m in b.home.mis_meta if m["number"] == 23)["started"]   # the queue moved up, the 10 started (on the lamp of its own row since #203)
    assert b.guest.misconducts[0] > 0 and b.guest.mis_meta[0]["number"] == 9


@ON_A_RUNNING_CLOCK
def test_count_down_with_tenths_in_the_last_minute_stays_locked():
    b = Scoreboard()
    b.clock.count_down = True
    b.tenths_last_minute = True
    b.set_clock_display(150)
    started(b, 0.0)
    s = Sync(b, 0.0, seed=11)
    s.to(3.37)
    b.add_penalty("guest", 2, 8)
    s.to(3.74)
    b.add_penalty("guest", 1, 12)
    b.add_penalty("home", 2, 5, double=True)
    s.to(9.06)
    b.add_penalty("home", 10, 77)
    s.to(149.5, exact=[float(x) for x in range(95, 149, 3)])            # through the last minute with tenths
    assert b.tenths_active(b.clock.period_length - b._last_elapsed)
    s.to(152.0)                                            # period end
    assert not b.clock.running and b.phase == "intermission"


def test_stopped_clock_edits_keep_whole_seconds_and_take_the_clock_phase():
    b = Scoreboard()
    started(b, 0.0)
    b.tick(now=33.37)
    b.clock.stop(now=33.37)
    b.add_penalty("home", 2, 17)
    p = b.home.penalties[0]
    assert pen_second(p.remaining) == 120 and locked(b, p.remaining)
    b.edit_penalty("home", 0, adjust=1)
    assert pen_second(p.remaining) == 121 and locked(b, p.remaining)
    b.edit_penalty("home", 0, adjust=-10)
    assert pen_second(p.remaining) == 111 and locked(b, p.remaining)
    b.edit_penalty("home", 0, remaining=90)                # typed 1:30
    assert pen_second(p.remaining) == 90 and locked(b, p.remaining)
    b.edit_penalty("home", 1, remaining=75, number=4, set_number=True)  # typed into a free slot
    assert pen_second(b.home.penalties[1].remaining) == 75 and locked(b, b.home.penalties[1].remaining)
    b.add_penalty("home", 10, 9)
    b.edit_misconduct("home", 0, remaining=570)            # typed 9:30
    assert pen_second(b.home.misconducts[0]) == 570 and locked(b, b.home.misconducts[0])
    b.edit_misconduct("home", 0, adjust=-1)
    assert pen_second(b.home.misconducts[0]) == 569 and locked(b, b.home.misconducts[0])
    b.set_clock_display(40)                                # the operator corrects the clock: 6.63 s on (#71)
    assert [pen_second(x.remaining) for x in b.home.penalties] == [83, 68] and pen_second(b.home.misconducts[0]) == 562
    assert all(locked(b, x.remaining) for x in b.home.penalties) and locked(b, b.home.misconducts[0])
    b.add_penalty("home", 2, 30)                           # queued
    b.clock.start(now=200.0)
    b.tick(now=200.42)
    b.clock.stop(now=200.42)                               # stopped at a fraction again
    assert locked(b, b.home.penalties[0].remaining)
    b.clear_penalty("home", 0)                             # the queued one moves up now: aligned at once
    assert pen_second(b.home.penalties[0].remaining) == 120 and locked(b, b.home.penalties[0].remaining)
    b.clear_penalty("home", 1)
    b.add_penalty("guest", 2, 4, double=True)
    b.add_penalty("guest", 2, 6)
    b.goal("home")                                         # 5 on 4: releases the first half, the second starts aligned
    g = b.guest.penalties[0]
    assert pen_second(g.remaining) == 120 and g.follow == 0 and locked(b, g.remaining)
    b.clock.start(now=300.0)
    Sync(b, 300.0, seed=3).to(500.0)


# ---- 2+10 in one action chains without a number ---------------------------------------------------------------------
def test_two_plus_ten_in_one_action_chains_without_a_number_and_survives_undo_and_restore():
    b = Scoreboard()
    b.add_penalty("guest", 2, None, misconduct=True)
    b.add_penalty("guest", 2, None)                    # another unnumbered minor is not the 10's minor
    assert rows(b)[0]["waiting"] and not b.guest.ten_min and rows(b)[0]["remaining"] == 600
    b2 = Scoreboard()
    b2.import_state(b.export_state())
    assert rows(b2)[0]["waiting"]
    b2.add_penalty("home", 2, None, misconduct=True)
    assert b2.home.penalties[0].chain not in (None, b2.guest.penalties[0].chain)   # fresh chain after a restore
    b.goal("home")                                     # releases the chained minor (first of the two, same time)
    assert not rows(b)[0]["waiting"] and b.guest.ten_min
    t = started(b)
    run(b, t, 20)
    b.undo_release()                                   # the minor is back: the 10 waits again with its time
    assert rows(b)[0]["waiting"] and rows(b)[0]["remaining"] == 600
    with pytest.raises(ValueError):
        b.add_penalty("guest", 10, 5, misconduct=True)


def test_two_plus_ten_in_one_action_starts_the_ten_when_the_minor_expires():
    b = Scoreboard()
    b.add_penalty("guest", 2, 17, misconduct=True)
    t = started(b)
    t = run(b, t, 119.5)
    assert rows(b)[0]["waiting"] and rows(b)[0]["remaining"] == 600
    run(b, t, 30.5)
    r = rows(b)[0]
    assert not r["waiting"] and r["lamp"] and r["remaining"] == pytest.approx(570, abs=0.01)


def test_undo_release_after_the_clock_ran_restores_the_time_in_the_clock_phase():
    b = Scoreboard()
    b.add_penalty("guest", 2, 4)
    b.add_penalty("guest", 2, 6)
    t = started(b)
    b.tick(now=t + 10.21)
    b.goal("home")
    b.tick(now=t + 13.58)                           # play went on before the operator undid the release
    b.clock.stop(now=t + 13.58)
    b.undo_release()
    p = b.guest.penalties[0]
    assert pen_second(p.remaining) == 110 and locked(b, p.remaining)


def test_ticking_relocks_a_time_that_came_in_off_phase():
    """Safety net: whatever sets a penalty time without the clock's phase (an older save edited by hand, a future
    code path), the next tick takes it into the phase without changing the second it shows."""
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    b.add_penalty("home", 10, 9)
    t = started(b)
    b.tick(now=t + 3.31)
    b.home.penalties[0].remaining = 100.93          # off phase, shows 1:41
    b.home.misconducts[0] = 500.12                  # off phase, shows 8:21
    b.tick(now=t + 3.32)
    assert pen_second(b.home.penalties[0].remaining) == 101 and locked(b, b.home.penalties[0].remaining)
    assert pen_second(b.home.misconducts[0]) == 501 and locked(b, b.home.misconducts[0])
    Sync(b, t + 3.32, seed=5).to(t + 130.0)


# ---- one instant for clock and penalties: autosave, manual changes while running, loop stalls, chains --------------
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


def test_autosave_of_a_running_clock_restores_clock_and_penalty_of_one_instant(monkeypatch):
    ft = fake_time(monkeypatch)
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    started(b)
    b.tick(now=33.98)
    ft.t = 34.01                                      # the autosave reads the clock after the last tick
    b2 = Scoreboard()
    b2.import_state(b.export_state())
    p = b2.home.penalties[0]
    assert b2.clock.elapsed() + p.remaining == pytest.approx(120.0, abs=1e-6)     # expires at 2:00, not 1 s later
    assert p.remaining == pytest.approx(86.02, abs=1e-6) and locked(b2, p.remaining)   # the last tick's instant


def test_manual_clock_set_while_running_moves_the_second_the_penalty_shows_now_by_the_set(monkeypatch):
    ft = fake_time(monkeypatch)
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    started(b)
    b.tick(now=33.98)
    ft.t = 34.01                                      # the clock shows 0:34, so the penalty shows 1:26
    b.set_clock_display(30)                           # 4 s back (#71): the penalty shows 1:30
    assert b.clock.display_seconds() == pytest.approx(30, abs=0.01)
    assert pen_second(b.home.penalties[0].remaining) == 90 and locked(b, b.home.penalties[0].remaining)


def test_manual_period_end_while_running_runs_the_penalties_on_in_the_phase_of_the_clock(monkeypatch):
    ft = fake_time(monkeypatch)
    b = Scoreboard()
    b.clock.set_elapsed(700)
    b._last_elapsed = 700.0
    started(b)
    b.tick(now=33.37)
    ft.t = 33.37
    b.add_penalty("home", 10, 4)                      # at 12:13.37: 9:59.63 left, ends at 22:13 of the clock
    b.start_clock()                                   # the faceoff (#355: the penalty stopped the clock)
    b.tick(now=33.98)
    ft.t = 34.01
    b.end_period(now=34.01)                           # caught up to 12:14.01, then on to 20:00 (#206)
    m = b.home.misconducts[0]
    assert m == pytest.approx(133.0, abs=1e-6) and locked(b, m) and b.home.lamp(0)
    b.next_period()
    assert b.home.misconducts[0] == pytest.approx(133.0, abs=1e-6) and pen_second(b.home.misconducts[0]) == 133


def test_loop_stall_over_a_minors_expiry_starts_the_chained_ten_at_the_expiry():
    b = Scoreboard()
    b.add_penalty("home", 2, misconduct=True)
    started(b)
    for k in range(1, 1200):
        b.tick(now=k / 10)                            # up to 119.9, the minor has 0.1 s left
    b.tick(now=123.4)                                 # stall over the expiry of the minor at 120.0
    assert b._last_elapsed == pytest.approx(123.4)
    m = b.home.misconducts[0]
    assert b._last_elapsed + m == pytest.approx(720.0, abs=1e-6) and locked(b, m)
    assert b.home.mis_meta[0]["started"]


def test_loop_stall_over_a_minors_expiry_starts_the_queued_penalty_at_the_expiry():
    b = Scoreboard()
    for n in (1, 2, 3):
        b.add_penalty("home", 2, n)                   # the third one waits in the queue
    started(b)
    for k in range(1, 1200):
        b.tick(now=k / 10)                            # up to 119.9, the minor has 0.1 s left
    b.tick(now=123.4)
    assert 3 in [p.number for p in b.home.penalties] and not b.home.queue
    third = next(p for p in b.home.penalties if p.number == 3)
    assert b._last_elapsed + third.remaining == pytest.approx(240.0, abs=1e-6) and locked(b, third.remaining)


def test_set_penalty_keeps_the_chain_of_a_replaced_minor():
    b = Scoreboard()
    b.add_penalty("home", 2, misconduct=True)         # numberless 2+10: only the chain holds the 10
    b.set_penalty("home", 0, 2, 7)
    assert b.home.penalties[0].chain is not None and b.home.penalties[0].number == 7
    assert b.home.mis_waiting(0)
    b.set_penalty("home", 1, 2, 8)                    # an empty slot has no chain to keep
    assert b.home.penalties[1].chain is None


def test_autosave_between_two_ticks_never_swallows_a_shift_horn(monkeypatch):
    """The autosave runs between engine steps; it must not move the penalties or the game time the shift horn is
    checked against, or a shift boundary in that window is never sounded."""
    ft = fake_time(monkeypatch)
    b = Scoreboard()
    b.horns.shift_enabled, b.horns.shift_interval_s = True, 60
    started(b)
    b.tick(now=59.98)
    b.drain_events()
    ft.t = 60.01
    b.export_state()
    b.tick(now=60.03)
    assert any(ev.get("type") == "horn" and ev.get("reason") == "shift" for ev in b.drain_events())


def test_start_after_manual_intermission_mid_period_resumes_same_period():
    b = Scoreboard()
    b.clock.set_elapsed(0)
    b.next_period()
    assert b.period == 2
    b.clock.set_elapsed(7 * 60)
    b._last_elapsed = b.clock.elapsed()
    b.start_intermission(60)
    assert b.phase == "intermission"
    b.start_clock()
    assert b.period == 2 and b.phase == "game" and not b.intermission.active
    assert b.clock.running and b.clock.elapsed() >= 7 * 60 and b.clock.elapsed() < 7 * 60 + 1


def test_start_after_manual_intermission_in_last_period_never_goes_past_it():
    b = Scoreboard()
    b.next_period()
    b.next_period()
    assert b.period == b.periods == 3
    b.clock.set_elapsed(5 * 60)
    b.start_intermission(60)
    b.start_clock()
    assert b.period == 3 and b.snapshot()["period"] == 3 and b.phase == "game"


def test_start_after_automatic_end_of_period_intermission_still_advances():
    b = Scoreboard()
    b.intermission_s = 60
    t = started(b)
    run(b, t, 20 * 60 + 1, step=1)
    assert b.phase == "intermission"
    b.start_clock()
    assert b.period == 2 and b.clock.elapsed() < 1


def test_start_after_manual_end_period_intermission_still_advances():
    b = Scoreboard()
    b.start_clock()
    b.end_period()
    assert b.phase == "intermission"
    b.start_clock()
    assert b.period == 2


@ON_A_RUNNING_CLOCK
def test_penalty_keeps_running_across_manual_intermission_resume():
    b = Scoreboard()
    t = started(b)
    b.add_penalty("home", 2)
    t = run(b, t, 30, step=1)
    b.clock.stop(t)
    before = b.home.penalties[0].remaining
    b.start_intermission(60)
    assert b.intermission_resumes
    b.start_clock()
    assert b.period == 1 and b.phase == "game" and b.clock.running
    assert b.home.penalties[0].remaining == before and b.home.penalties[0].active
    b._last_elapsed = b.clock.elapsed()
    run(b, t, 10, step=1)                             # on from the resume, at the test's own time (#363)
    assert b.home.penalties[0].remaining < before


def auto_intermission(**kw):
    b = Scoreboard()
    b.intermission_s = 60
    t = started(b)
    run(b, t, 20 * 60 + 1, step=1)
    assert b.phase == "intermission" and not b.intermission_resumes
    return b


def test_manual_intermission_flag_set_and_end_period_clears_it():
    b = Scoreboard()
    b.clock.set_elapsed(100)
    b.start_intermission(60)
    assert b.intermission_resumes and b.snapshot()["intermission"]["resumes"] is True
    b.end_period()
    assert not b.intermission_resumes and b.snapshot()["intermission"]["resumes"] is False
    assert b.phase == "intermission"


def test_start_intermission_at_period_end_is_a_period_end():
    b = Scoreboard()
    b.clock.set_elapsed(b.clock.period_length)
    b.start_intermission(60)
    assert b.phase == "intermission" and not b.intermission_resumes and b.period == 1
    b.start_clock()
    assert b.period == 2


def test_start_intermission_at_end_of_last_period_goes_final():
    b = Scoreboard()
    b.next_period()
    b.next_period()
    b.clock.set_elapsed(b.clock.period_length)
    b.start_intermission(60)
    assert b.phase == "final" and b.period == 3


def test_start_intermission_at_end_of_overtime_goes_final():
    b = Scoreboard()
    b.next_period()
    b.next_period()
    b.clock.set_elapsed(b.clock.period_length)
    b.end_period()
    b.start_overtime(5)
    b.clock.set_elapsed(b.clock.period_length)
    b.start_intermission(60)
    assert b.phase == "final"


def test_next_period_never_exceeds_the_last_period():
    b = Scoreboard()
    b.next_period()
    b.next_period()
    b.clock.set_elapsed(100)
    b.start_intermission(60)          # manual intermission in P3
    b.next_period()
    assert b.period == 3 and b.phase == "final"
    assert not b.intermission.active and not b.snapshot()["intermission"]["active"]
    b.drain_events()
    b.tick(now=time.monotonic() + 120)
    assert "intermission_end" not in [e["reason"] for e in b.drain_events()]
    with pytest.raises(ValueError):
        b.next_period()
    assert b.period == 3


def test_next_period_after_lowering_periods_in_an_intermission_finishes_without_countdown():
    b = auto_intermission()
    b.periods = 1
    b.next_period()
    assert b.phase == "final" and not b.intermission.active


def test_start_intermission_at_period_end_uses_the_requested_length():
    b = Scoreboard()
    b.intermission_s = 900
    b.clock.set_elapsed(b.clock.period_length)
    b.start_intermission(60)
    assert b.phase == "intermission" and 55 < b.intermission.remaining(time.monotonic()) <= 60


def test_import_takes_only_a_real_true_as_resumable():
    b = Scoreboard()
    b.clock.set_elapsed(300)
    b.start_intermission(60)
    d = b.export_state()
    for bad in ("false", "yes", 1, [1]):
        c = Scoreboard()
        c.import_state({**d, "intermission_resumes": bad})
        assert c.intermission_resumes is False


def test_period_length_change_during_automatic_intermission_does_not_change_the_advance():
    b = auto_intermission()
    b.clock.period_length = 30 * 60
    b.clock.set_elapsed(0)
    b.start_clock()
    assert b.period == 2 and b.phase == "game"


def test_clock_set_during_automatic_intermission_still_advances():
    for count_down, shown in ((True, 20 * 60), (False, 0)):
        b = auto_intermission()
        b.clock.count_down = count_down
        b.set_clock_display(shown)
        assert b.phase == "intermission" and not b.intermission_resumes
        b.start_clock()
        assert b.period == 2 and b.phase == "game"


def test_resume_flag_survives_export_restore_and_old_saves_default_false():
    b = Scoreboard()
    b.next_period()
    b.clock.set_elapsed(300)
    b.start_intermission(60)
    d = b.export_state()
    c = Scoreboard()
    c.import_state(d)
    assert c.intermission_resumes and c.snapshot()["intermission"]["resumes"]
    c.start_clock()
    assert c.period == 2 and c.phase == "game"
    old = dict(d)
    del old["intermission_resumes"]
    e = Scoreboard()
    e.import_state(old)
    assert not e.intermission_resumes
    e.start_clock()
    assert e.period == 3
