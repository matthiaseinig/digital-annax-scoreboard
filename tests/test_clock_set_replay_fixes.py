"""#71 replay, verifier findings on PR #85.

1. A replayed or pending action is the board's own implementation: with a Journal attached it writes no second line and
   announces no event (no penalty_released, no horn).
2. A goal taken back after a set back cancels the pending goal (it never releases a penalty later).
3. A replayed goal looks at the power-play rule again at its game time; a pid-targeted action whose target is gone is
   skipped with a debug line.
4. Near-equal times (floating noise) never decide which 10-min row or penalty is the shorter one.
5. Pending (hidden) penalties survive a rebase where the game time goes on (a period length change).
"""
import logging
import math

import pytest

from stadionuhr import state as state_mod
from stadionuhr.journal import Journal, attach
from stadionuhr.state import Scoreboard, Team


class FakeTime:
    t = 1000.0

    @staticmethod
    def monotonic():
        return FakeTime.t


@pytest.fixture(autouse=True)
def fake_time(monkeypatch):
    FakeTime.t = 1000.0
    monkeypatch.setattr(state_mod, "time", FakeTime)


def sec(r):
    return math.ceil(r - 1e-9) if r > 0 else 0


def run(b, secs, step=1.0):
    b.clock.start(now=FakeTime.t)
    end = FakeTime.t + secs
    while FakeTime.t < end - 1e-9:
        FakeTime.t = min(end, FakeTime.t + step)
        b.tick(now=FakeTime.t)
    b.clock.stop(now=FakeTime.t)


def slots(b, side="home"):
    return [(p.number, sec(p.remaining)) if p.active else None for p in b.team(side).penalties]


def counts(j):
    out = {}
    for e in j.entries():
        out[e["type"]] = out.get(e["type"], 0) + 1
    return out


# ---- 1. journal and events -------------------------------------------------------------------------------------------
def test_a_pending_action_applied_by_a_tick_writes_no_second_journal_line():
    b = Scoreboard()
    j = Journal(None)
    attach(b, j)
    b.set_clock_display(600)
    b.add_penalty("home", 2, 7)
    b.edit_penalty("home", 0, number=8, set_number=True)
    before = counts(j)
    assert before["penalty.start"] == 1 and before["penalty.correct"] == 1
    b.set_clock_display(590)                        # the penalty and its correction wait
    run(b, 30, 0.1)                                 # 10:20: tick applies them again
    assert slots(b) == [(8, 100), None]
    after = counts(j)
    assert after["penalty.start"] == 1 and after["penalty.correct"] == 1
    assert after["clock.set"] == before["clock.set"] + 1


def test_replay_and_catch_up_write_no_journal_line_and_no_event():
    b = Scoreboard()
    j = Journal(None)
    attach(b, j)
    b.add_penalty("guest", 2, 7)
    b.add_penalty("guest", 2, 8)
    run(b, 60)
    b.goal("home")                                  # releases #7 at 1:00 (one penalty_released event)
    assert [e["type"] for e in b.drain_events()] == ["penalty_released"]
    lines = len(j.entries())
    b.set_clock_display(30)                         # replay: the goal waits
    assert b.drain_events() == [] and len(j.entries()) == lines + 1       # only the clock.set line
    lines = len(j.entries())
    b.clock.start(now=FakeTime.t)                   # play on over the goal while running (catch up by a set)
    FakeTime.t += 0.5
    b.tick(now=FakeTime.t)
    b.set_clock_display(100)                        # forward over the goal: applied again, silently
    assert b.drain_events() == [] and len(j.entries()) == lines + 1
    b.set_clock_display(20)
    run(b, 50)                                      # ticks apply the goal again
    assert [e for e in b.drain_events() if e["type"] != "horn"] == []
    assert b.home.score == 1
    assert counts(j)["goal.mark"] == 1


# ---- 2. a goal taken back after a set back ---------------------------------------------------------------------------
def test_a_goal_taken_back_after_a_set_back_never_releases_later():
    b = Scoreboard()
    run(b, 600)
    b.add_penalty("guest", 2, 7)
    run(b, 60)
    b.goal("home")                                  # power play goal at 11:00
    assert slots(b, "guest") == [None, None]
    b.set_clock_display(655)                        # video review: 10:55
    assert slots(b, "guest") == [(7, 65), None]
    b.goal("home", -1)                              # disallowed
    assert b.home.score == 0
    run(b, 15)                                      # 11:10
    assert slots(b, "guest") == [(7, 50), None] and b.home.score == 0
    assert b.drain_events() == [] or all(e["type"] == "horn" for e in b.drain_events())


def test_a_typed_score_changes_the_shown_score_only_and_never_a_goal_or_a_penalty():
    b = Scoreboard()
    b.add_penalty("guest", 2, 1)
    b.add_penalty("guest", 2, 2)
    run(b, 40)
    b.goal("home")                                  # 0:40 releases #1
    run(b, 20)
    b.goal("home")                                  # 1:00 releases #2
    assert slots(b, "guest") == [None, None] and b.home.score == 2
    b.set_score("home", 1)                          # a typed score (remote, /api/score): penalties untouched
    assert slots(b, "guest") == [None, None] and b.home.score == 1
    b.set_clock_display(30)
    run(b, 40)                                      # both goals happen again at their time, the score stays as typed
    assert slots(b, "guest") == [None, None] and b.home.score == 1 and b._replay_matches()


def test_a_goal_taken_back_after_it_happened_takes_its_release_back_too_and_stays_gone_after_a_set():
    b = Scoreboard()
    b.add_penalty("guest", 2, 7)
    run(b, 30)
    b.goal("home")                                  # releases #7
    assert slots(b, "guest") == [None, None]
    run(b, 10)
    b.goal("home", -1)                              # taken back: as if the goal never happened, #7 runs on
    assert slots(b, "guest") == [(7, 80), None] and b.home.score == 0 and b.last_release is None
    assert b._replay_matches()
    b.set_clock_display(35)
    run(b, 10)
    assert slots(b, "guest") == [(7, 75), None] and b.home.score == 0


def test_a_sudden_death_goal_taken_back_then_set_back_does_not_release_again():
    b = Scoreboard()
    b.home.score = b.guest.score = 1
    b.period = b.periods
    b.end_period(now=FakeTime.t)
    b.start_overtime(5, sudden_death=True)
    b.add_penalty("guest", 2, 9)
    run(b, 50)
    b.clock.start(now=FakeTime.t)
    FakeTime.t += 0.3
    b.tick(now=FakeTime.t)
    b.goal("home")                                  # sudden death: ends the game, releases #9
    assert b.phase == "final"
    b.goal("home", -1)                              # taken back: the overtime resumes
    assert b.phase == "game" and b.home.score == 1
    b.set_clock_display(30)
    assert slots(b, "guest") == [(9, 90), None]
    run(b, 40)                                      # 1:10: the goal is gone, #9 runs on
    assert slots(b, "guest") == [(9, 50), None] and b.home.score == 1


# ---- 3. the rule is looked at again, a lost target is reported ---------------------------------------------------------
def test_a_replayed_goal_releases_by_the_rule_at_its_time_not_the_penalty_it_released_before():
    b = Scoreboard()
    b.add_penalty("guest", 2, 1)                    # 0:00
    run(b, 30)
    b.add_penalty("guest", 2, 2)                    # 0:30
    run(b, 60)
    b.goal("home")                                  # 1:30: #1 (30 left) is the shortest, it goes
    assert slots(b, "guest") == [None, (2, 60)]
    b.set_clock_display(60)
    b.clear_penalty("guest", 0)                     # #1 ended by hand at 1:00
    run(b, 40)                                      # 1:40: the goal at 1:30 releases #2 now (the rule, at its time)
    assert slots(b, "guest") == [None, None]
    assert b.home.score == 1


def test_an_action_whose_target_is_gone_is_skipped_and_logged(caplog):
    b = Scoreboard()
    b.add_penalty("home", 2, 4)
    run(b, 100)
    b.edit_penalty("home", 0, remaining=30.0)       # at 1:40
    b.set_clock_display(50)
    b.clear_penalty("home", 0)                      # #4 ended by hand at 0:50
    b.add_penalty("home", 2, 5)
    with caplog.at_level(logging.DEBUG, logger="stadionuhr.state"):
        run(b, 60)
    assert slots(b) == [(5, 60), None]
    assert any("skipped" in r.getMessage() and "edit_penalty" in r.getMessage() for r in caplog.records)


# ---- 4. floating noise never decides a tie -----------------------------------------------------------------------------
def test_near_equal_ten_minute_rows_are_a_tie_and_the_first_row_is_replaced():
    t = Team()
    t.misconducts = [600.0000000000009, 600.0]
    i = t.put_misconduct(300.0, 5)
    assert i == 0
    t = Team()
    t.misconducts = [600.0, 600.0000000000009]
    assert t.put_misconduct(300.0, 5) == 0


def test_near_equal_minors_are_a_tie_for_a_goal_and_for_clear():
    b = Scoreboard()
    b.add_penalty("guest", 2, 1)
    b.add_penalty("guest", 2, 2)
    b.guest.penalties[0].remaining = 90.0000000000009
    b.guest.penalties[1].remaining = 90.0
    b.goal("home")
    assert slots(b, "guest")[0] is None and slots(b, "guest")[1] == (2, 90)
    c = Scoreboard()
    c.add_penalty("guest", 2, 1)
    c.add_penalty("guest", 2, 2)
    c.guest.penalties[0].remaining = 90.0000000000009
    c.guest.penalties[1].remaining = 90.0
    c.clear_penalty("guest", None)
    assert slots(c, "guest")[0] is None and slots(c, "guest")[1] == (2, 90)


# ---- 5. pending penalties across a rebase ------------------------------------------------------------------------------
def test_a_hidden_penalty_survives_a_period_length_change():
    b = Scoreboard()
    run(b, 600)
    b.add_penalty("home", 2, 7)
    b.set_clock_display(590)                        # hidden until 10:00
    assert slots(b) == [None, None]
    b.set_period_length(25 * 60)                    # a settings change: a new checkpoint, the game time goes on
    assert slots(b) == [None, None]
    run(b, 30)                                      # 10:20
    assert slots(b) == [(7, 100), None]


def test_a_hidden_penalty_survives_a_game_mode_change_in_the_period():
    b = Scoreboard()
    b.begin_game()
    run(b, 600)
    b.add_penalty("home", 2, 7)
    b.set_clock_display(590)
    b.change_preset_midgame("DEB_U15")
    run(b, 30)
    assert slots(b) == [(7, 100), None]


def test_the_autosave_restore_forgets_hidden_penalties_by_design():
    b = Scoreboard()
    run(b, 600)
    b.add_penalty("home", 2, 7)
    b.set_clock_display(590)
    r = Scoreboard()
    r.import_state(b.export_state())                # the save format has no replay data (SPEC 4.3)
    run(r, 30)
    assert slots(r) == [None, None]


# ---- 6. a take-back leaves nothing behind that a later replay could apply to another goal -------------------------------
def test_two_ordinary_take_backs_in_one_period_each_remove_only_their_own_goal():
    b = Scoreboard()
    run(b, 180)
    b.goal("home")
    b.goal("home", -1)                              # 3:00 wrong goal, taken back at once
    run(b, 120)
    b.add_penalty("guest", 2, 7)                    # 5:00
    run(b, 30)
    b.goal("home")                                  # 5:30 PP goal: #7 released (valid)
    run(b, 30)
    b.goal("home")                                  # 6:00 wrong goal
    b.goal("home", -1)
    assert slots(b, "guest") == [None, None] and b.home.score == 1
    assert b._replay_matches()
    b.set_clock_display(350)                        # a small correction after the PP goal: still released
    assert slots(b, "guest") == [None, None] and b._replay_matches()


def test_a_score_correction_down_with_no_goal_to_cancel_never_hits_a_later_goal():
    b = Scoreboard()
    b.home.score = 2
    run(b, 120)
    b.set_score("home", 1)                          # 2:00 the score is corrected down (no goal of this period)
    run(b, 180)
    b.add_penalty("guest", 2, 7)                    # 5:00
    run(b, 30)
    b.goal("home")                                  # 5:30 PP goal: #7 released
    run(b, 30)
    b.goal("home")                                  # 6:00 a goal by mistake
    b.goal("home", -1)
    assert slots(b, "guest") == [None, None] and b.home.score == 2
    b.set_clock_display(345)
    assert slots(b, "guest") == [None, None] and b._replay_matches()


def test_a_correction_up_and_down_before_a_goal_leaves_the_goal_alone_when_the_clock_is_set():
    b = Scoreboard()
    run(b, 60)
    b.set_score("home", 2)
    run(b, 10)
    b.set_score("home", 1)
    run(b, 230)
    b.add_penalty("guest", 2, 7)
    run(b, 30)
    b.goal("home")                                  # 5:30 PP goal: #7 released
    run(b, 30)
    b.set_clock_display(345)
    assert slots(b, "guest") == [None, None]
    assert b._replay_matches()


def test_a_take_back_then_a_later_goal_survives_a_set_back_past_both():
    b = Scoreboard()
    run(b, 60)
    b.add_penalty("guest", 2, 7)
    run(b, 10)
    b.goal("home")                                  # 1:10 releases #7
    b.goal("home", -1)                              # taken back: #7 runs on
    assert slots(b, "guest") == [(7, 110), None]
    run(b, 20)
    b.add_penalty("guest", 2, 8)                    # 1:30
    run(b, 10)
    b.goal("home")                                  # 1:40 PP goal: releases the shortest, #7
    assert slots(b, "guest") == [None, (8, 110)] and b.home.score == 1
    run(b, 20)
    b.set_clock_display(110)                        # back to 1:50, after both
    assert slots(b, "guest") == [None, (8, 100)] and b.home.score == 1 and b._replay_matches()
    b.set_clock_display(70)                         # back before the second goal
    assert slots(b, "guest") == [(7, 110), None]
    run(b, 40)                                      # 1:50: the goal at 1:40 happens again, once
    assert slots(b, "guest") == [None, (8, 100)] and b._replay_matches()


def test_undo_release_never_overwrites_a_penalty_that_filled_the_slot_meanwhile():
    b = Scoreboard()
    b.add_penalty("guest", 2, 1)
    run(b, 30)
    b.goal("home")                                  # releases #1 from slot 0
    b.add_penalty("guest", 2, 2)                    # fills slot 0 meanwhile
    b.add_penalty("guest", 2, 3)                    # slot 1
    b.undo_release()                                # #1 comes back: both slots are full, #2 or #3 waits at the head
    running = sorted(x[0] for x in slots(b, "guest") if x)
    queued = [p.number for p in b.guest.queue]
    assert len(running) == 2 and 1 in running and len(queued) == 1 and set(running + queued) == {1, 2, 3}


# ---- 7. verifier round 5: undo release is tied to its goal, minus one takes the goal entered last, the right team -----
def test_an_undo_release_goes_with_its_goal_and_never_hits_an_older_goals_release():
    b = Scoreboard()
    run(b, 240)
    b.add_penalty("guest", 2, 7)                    # 4:00
    run(b, 30)
    b.add_penalty("guest", 2, 8)                    # 4:30
    run(b, 30)
    b.goal("home")                                  # 5:00 G1 releases #7 (the shortest)
    run(b, 30)
    b.goal("home")                                  # 5:30 G2 releases #8
    run(b, 1)
    b.undo_release()                                # #8 back (wrong release)
    assert slots(b, "guest")[0] is None and slots(b, "guest")[1][0] == 8
    run(b, 4)
    b.goal("home", -1)                              # G2 taken back, its undo with it
    assert [x[0] for x in slots(b, "guest") if x] == [8] and b.home.score == 1
    b.set_clock_display(300)                        # a replay: #7 stays released by G1, #8 is not touched by the old undo
    run(b, 40)
    assert [x[0] for x in slots(b, "guest") if x] == [8] and b._replay_matches()


def test_minus_one_takes_the_goal_entered_last_not_the_one_that_waits_or_the_latest_in_game_time():
    b = Scoreboard()
    run(b, 270)
    b.add_penalty("guest", 2, 7)                    # 4:30
    run(b, 90)
    b.goal("home")                                  # 6:00 PP goal releases #7
    run(b, 10)
    b.set_clock_display(300)                        # back to 5:00: the 6:00 goal waits
    assert slots(b, "guest") == [(7, 90), None]
    b.goal("home")                                  # 5:00 a mistaken press: releases #7
    assert slots(b, "guest") == [None, None]
    b.goal("home", -1)                              # taken back at once: the 5:00 goal, the 6:00 one stays
    assert slots(b, "guest") == [(7, 90), None] and b.home.score == 1
    run(b, 60)                                      # 6:00: the real goal releases #7
    assert slots(b, "guest") == [None, None] and b._replay_matches()


def test_minus_one_removes_the_goal_of_that_team_not_the_last_goal_of_the_other_team():
    b = Scoreboard()
    b.add_penalty("home", 2, 1)
    run(b, 30)
    b.goal("guest")                                 # 0:30 releases home #1
    run(b, 5)
    b.add_penalty("guest", 2, 2)                    # 0:35
    run(b, 5)
    b.goal("home")                                  # 0:40 entered last: home has no penalty, guest #2 is released
    assert slots(b, "home") == [None, None] and slots(b, "guest") == [None, None]
    b.goal("guest", -1)                             # the guest goal goes, the home goal (entered later) stays
    assert b.guest.score == 0 and b.home.score == 1
    assert slots(b, "home") == [(1, 80), None]      # #1 runs again; the home goal is no power play goal any more
    assert slots(b, "guest") == [(2, 115), None]
    b.set_clock_display(20)
    run(b, 30)
    assert slots(b, "home") == [(1, 70), None] and slots(b, "guest") == [(2, 105), None] and b._replay_matches()


def test_after_a_take_back_of_the_newest_goal_no_older_release_is_on_offer_also_after_a_set():
    b = Scoreboard()
    b.add_penalty("home", 2, 3, double=True)
    run(b, 20)
    b.goal("guest")                                 # G1 releases home #3's first minor
    run(b, 10)
    b.goal("home")                                  # G2 releases nothing
    assert b.last_release is None
    b.goal("home", -1)                              # G2 taken back: still nothing on offer (as before #71)
    assert b.last_release is None
    with pytest.raises(ValueError):
        b.undo_release()
    b.set_clock_display(25)
    run(b, 20)
    assert b.last_release is None and b._replay_matches()


# ---- 8. #92: the take-back marker, the goal guard, the goal id in the checkpoint, a hand fill onto a taken slot ----------
def test_a_waiting_goal_taken_back_never_cancels_the_undo_release_of_an_older_goal():
    b = Scoreboard()
    run(b, 60)
    b.add_penalty("guest", 2, 7)                    # 1:00 #7 to 3:00
    run(b, 30)
    b.goal("home")                                  # 1:30 G1 releases #7
    run(b, 10)
    b.undo_release()                                # 1:40 the release was wrong: #7 back
    b.goal("home")                                  # 1:40 a mistaken press: G2 releases #7 again
    assert slots(b, "guest") == [None, None]
    b.set_clock_display(97)                         # back to 1:37: the undo and G2 wait
    b.goal("home", -1)                              # G2 (it waits) is taken back
    run(b, 10)                                      # 1:47: the undo of G1's release has happened
    assert slots(b, "guest")[0] is not None and slots(b, "guest")[0][0] == 7 and b.home.score == 1
    assert b._replay_matches()


def test_a_later_release_is_not_hidden_by_the_take_back_of_an_earlier_goal():
    b = Scoreboard()
    run(b, 300)
    b.add_penalty("guest", 2, 7)                    # 5:00 #7 to 7:00
    run(b, 30)
    b.goal("home")                                  # 5:30 PP goal releases #7
    run(b, 30)
    b.goal("home", -1)                              # 6:00 taken back: #7 runs again (60 left)
    assert slots(b, "guest") == [(7, 60), None] and b.last_release is None
    b.set_clock_display(340)                        # back to 5:40
    b.goal("home")                                  # 5:40 the real PP goal releases #7
    assert slots(b, "guest") == [None, None] and b.last_release["penalty"].number == 7
    run(b, 25)                                      # 6:05, past the game time of the take-back
    assert b.last_release is not None and b.last_release["penalty"].number == 7
    b.undo_release()
    assert slots(b, "guest")[0][0] == 7


def test_the_take_back_of_the_newest_goal_leaves_no_release_on_offer():
    b = Scoreboard()
    b.add_penalty("guest", 2, 1)
    b.add_penalty("guest", 2, 2)
    run(b, 20)
    b.goal("home")                                  # G1 releases #1
    run(b, 10)
    b.goal("home")                                  # G2 releases #2
    assert b.last_release["penalty"].number == 2
    b.goal("home", -1)                              # G2 is the newest goal: not even G1's release is on offer
    assert b.last_release is None and [p.number for p in b.guest.penalties if p.active] == [2]
    run(b, 5)
    assert b.last_release is None


def test_the_take_back_of_an_older_goal_keeps_the_release_of_the_newest():
    c = Scoreboard()
    c.add_penalty("home", 2, 2)
    run(c, 20)
    c.goal("home")                                  # G1: home is short-handed, nothing is released
    run(c, 5)
    c.goal("guest")                                 # G2 releases home #2
    assert c.last_release["team"] == "home"
    c.goal("home", -1)                              # G1 is older than G2: G2's release stays on offer
    assert c.last_release is not None and c.last_release["team"] == "home" and c.last_release["penalty"].number == 2
    c.undo_release()
    assert [p.number for p in c.home.penalties if p.active] == [2]


def test_the_goal_guard_applies_an_undo_only_to_the_release_of_its_own_goal():
    b = Scoreboard()
    b.add_penalty("guest", 2, 7)
    run(b, 30)
    b.goal("home")                                  # releases #7
    gid = b.last_release["goal"]
    act = state_mod._Act(b._pen_time(), 99, "undo_release", {}, ("goal", gid + 1000))
    b._apply(act)                                   # another goal's undo: skipped
    assert b.last_release is not None and slots(b, "guest") == [None, None]
    b._apply(act._replace(guard=("goal", gid)))     # its own: applied
    assert b.last_release is None and slots(b, "guest")[0][0] == 7
    b._apply(act._replace(guard=("goal", gid)))     # nothing on offer: skipped, no exception
    assert slots(b, "guest")[0][0] == 7


def test_the_release_keeps_its_goal_id_through_a_checkpoint_and_a_replay():
    b = Scoreboard()
    b.add_penalty("guest", 2, 7)
    run(b, 30)
    b.goal("home")
    gid = b.last_release["goal"]
    assert gid is not None
    b._rebase()                                     # a new checkpoint (period, mode or length change, restore)
    assert b._pen_base["release"]["goal"] == gid
    assert b._base_release(b._pen_base)["goal"] == gid
    run(b, 20)
    b.set_clock_display(40)                         # a replay from that checkpoint
    assert b.last_release is not None and b.last_release["goal"] == gid
    b.undo_release()
    assert slots(b, "guest")[0][0] == 7
    assert b._pen_actions[-1].guard == ("goal", gid)


def test_a_hand_fill_never_overwrites_a_penalty_that_took_its_slot_it_goes_to_a_free_slot(caplog):
    b = Scoreboard()
    run(b, 100)
    b.edit_penalty("home", 0, remaining=300, number=58, set_number=True)    # 1:40 typed into the free slot 0
    assert slots(b) == [(58, 300), None]
    b.set_clock_display(20)                         # far back: the fill waits
    b.add_penalty("home", 2, 38)                    # 0:20 takes slot 0
    assert slots(b) == [(38, 120), None]
    b.set_clock_display(100)                        # forward again: the fill is at its time, slot 0 is taken
    assert slots(b) == [(38, 40), (58, 300)]        # #38 is alive, the fill goes to the free slot (never dropped)
    assert b._replay_matches()


def test_a_hand_fill_with_no_free_slot_waits_at_the_head_of_the_queue():
    b = Scoreboard()
    run(b, 100)
    b.edit_penalty("home", 0, remaining=300, number=58, set_number=True)
    b.set_clock_display(20)
    b.add_penalty("home", 5, 38)
    b.add_penalty("home", 5, 39)                    # both slots taken at 0:20
    b.set_clock_display(100)
    assert [x[0] for x in slots(b) if x] == [38, 39] and [p.number for p in b.home.queue] == [58]
    assert b._replay_matches()


def test_a_taken_back_goal_that_happened_never_cancels_a_waiting_undo_of_an_older_goal():
    b = Scoreboard()
    run(b, 60)
    b.add_penalty("home", 2, 1)                     # 1:00 home #1
    b.goal("guest")                                 # 1:00 G1 releases #1
    run(b, 30)
    b.undo_release()                                # 1:30 #1 back
    b.set_clock_display(70)                         # back to 1:10: the undo waits
    b.goal("guest")                                 # 1:10 a mistaken press G2
    b.goal("guest", -1)                             # taken back at once
    run(b, 30)                                      # 1:40: the undo is reached again
    assert slots(b, "home")[0] is not None and slots(b, "home")[0][0] == 1 and b.guest.score == 1
    assert b._replay_matches()


def test_after_a_set_back_to_before_a_take_back_the_offer_follows_the_play():
    b = Scoreboard()
    b.add_penalty("guest", 2, 1)
    b.add_penalty("guest", 2, 2)
    run(b, 20)
    b.goal("home")                                  # 0:20 G1 releases #1
    run(b, 10)
    b.goal("home")                                  # 0:30 G2 releases #2
    run(b, 10)
    b.goal("home", -1)                              # 0:40 G2 taken back: nothing on offer
    assert b.last_release is None
    b.set_clock_display(35)                         # 0:35: G2 would have happened by then, nothing on offer either
    assert b.last_release is None
    run(b, 10)
    assert b.last_release is None


def test_taking_back_an_older_goal_that_happened_while_a_newer_goal_waits_clears_no_release():
    b = Scoreboard()
    b.add_penalty("home", 2, 2)
    run(b, 20)
    b.goal("guest")                                 # 0:20 G0 releases home #2
    run(b, 10)
    b.goal("home")                                  # 0:30 G1 (no release)
    run(b, 10)
    b.goal("guest")                                 # 0:40 G2
    b.set_clock_display(35)                         # G2 waits, G1 has happened
    b.goal("home", -1)                              # G1 (older than G2, it happened) is taken back
    assert b.last_release is not None and b.last_release["penalty"].number == 2
    b.undo_release()
    assert [p.number for p in b.home.penalties if p.active] == [2]


def test_edit_penalty_with_a_number_and_an_adjust_applies_both():
    b = Scoreboard()
    b.add_penalty("home", 5, 7)
    run(b, 30)
    b.edit_penalty("home", 0, number=9, set_number=True, adjust=10)
    assert slots(b) == [(9, 280), None]
    b.set_clock_display(40)
    assert slots(b) == [(9, 270), None] and b._replay_matches()


def test_a_hand_fill_into_a_free_slot_replays_as_before():
    b = Scoreboard()
    run(b, 100)
    b.edit_penalty("home", 0, remaining=300, number=58, set_number=True)
    b.set_clock_display(60)
    assert slots(b) == [None, None]
    b.set_clock_display(110)
    assert slots(b) == [(58, 290), None] and b._replay_matches()


def test_a_held_penalty_keeps_its_hold_across_a_set_back_and_a_set_forward():
    b = Scoreboard()
    b.add_penalty("guest", 2, 44)
    b.add_penalty("guest", 5, 7)
    run(b, 20)
    b.edit_penalty("guest", 1, hold=True)           # 0:20 "Halten" on #7
    run(b, 40)
    b.set_clock_display(10)                         # back to 0:10: the hold waits
    assert [p.hold for p in b.guest.penalties] == [False, False]
    b.set_clock_display(50)                         # forward: the hold happens again at 0:20
    assert [(p.number, p.hold) for p in b.guest.penalties] == [(44, False), (7, True)] and b._replay_matches()
    b.set_clock_display(700)                        # past the end of the minors: a held minor runs out like any other
    assert [p.active for p in b.guest.penalties] == [False, False]
