"""#387: a coincidental (held) penalty is never on the scoreboard penalty rows. It keeps running on the panel (snapshot,
journal) and lights no lamp. An equal pair (same length, one per team, same stoppage, strength unchanged) is marked held by
itself; one edit with hold false takes it back. Unequal lengths, a different game time, majors and a third penalty are not
marked."""
from fastapi.testclient import TestClient
from test_idle_clock import Fake
from tests.test_clock_set_penalties import pens, played

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.remote.commands import Dispatcher
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def held(b, side="home"):
    return [p.hold if p.active else None for p in b.team(side).penalties]


def rows(b, side="home"):
    return Engine._board_rows(b.team(side))


# ---- the board rows ------------------------------------------------------------------------------------------------
def test_a_held_penalty_gives_a_blank_row_and_no_lamp_but_keeps_running():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("home", 5, 8)
    assert rows(b) == ("2", "5")
    b.edit_penalty("home", slot=0, hold=True)
    assert rows(b) == ("", "5")                      # the held row is blank, the other keeps its place
    assert Engine._lamps(b.home, False) == (False, False)
    assert pens(b) == [(7, 120), (8, 300)]           # still running and counted on the panel
    assert b.snapshot()["home"]["penalties"][0]["remaining"] == 120
    played(b, 10)
    assert b.home.penalties[0].remaining == 110 and rows(b) == ("", "5")
    b.edit_penalty("home", slot=0, hold=False)
    assert rows(b)[0] != "" and rows(b)[1] == "5"


def test_the_xd_frame_of_a_held_penalty_is_blank_and_not_repeated_as_live():
    e = Engine(MockTransport(), Scoreboard(), wallclock=Fake().clock())
    e.lines["xd"] = xd = MockTransport()
    xd.tx_enabled = True
    from stadionuhr.transport import TxQueue
    e._tx["xd"] = TxQueue(xd, lambda d: None, e._send_failed, "tx-xd")
    e.board.add_penalty("home", 2, 7)
    assert e._pen_frames()[0] == protocol.encode_penalties("home", "2", "")
    assert e._pens_live()
    e.board.edit_penalty("home", slot=0, hold=True)
    assert e._pen_frames()[0] == protocol.encode_penalties("home", "", "")
    assert not e._pens_live()                        # nothing to refresh on the board
    e.close()


# ---- the auto-mark ---------------------------------------------------------------------------------------------------
def test_an_equal_pair_at_one_stoppage_is_marked_held_on_both_teams():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    assert held(b) == [False, None]                  # nothing to pair with yet
    b.add_penalty("guest", 2, 9)
    assert held(b) == [True, None] and held(b, "guest") == [True, None]
    assert b.home.strength_penalties() == 0 and b.guest.strength_penalties() == 0   # #422: 5 against 5
    assert rows(b) == ("", "") and rows(b, "guest") == ("", "")
    assert b.snapshot()["home"]["penalties"][0]["hold"] is True


def test_the_remote_command_path_marks_the_pair_too():
    eng = Engine(MockTransport(), Scoreboard(), wallclock=Fake().clock())
    eng.board.begin_game()
    d = Dispatcher(eng)
    d.run("penalty_add", {"team": "home", "minutes": 2, "number": 7})
    d.run("penalty_add", {"team": "guest", "minutes": 2, "number": 9})
    assert held(eng.board) == [True, None] and held(eng.board, "guest") == [True, None]


def test_the_http_path_marks_the_pair_and_one_edit_undoes_it():
    eng = Engine(MockTransport(), Scoreboard(), wallclock=Fake().clock())
    c = TestClient(create_app(eng, "captures"), client=("127.0.0.1", 5000))
    c.post("/api/pregame/begin").raise_for_status()
    c.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 7}).raise_for_status()
    c.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": 9}).raise_for_status()
    s = c.get("/api/state").json()
    assert s["home"]["penalties"][0]["hold"] and s["guest"]["penalties"][0]["hold"]
    c.post("/api/penalty/edit", json={"team": "home", "slot": 0, "hold": False}).raise_for_status()
    assert eng.board.home.penalties[0].hold is False and eng.board.guest.penalties[0].hold is False   # both, one tap


def test_undo_with_one_edit_per_penalty_and_a_clock_set_replay_keeps_it():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    b.edit_penalty("home", slot=0, hold=False)
    b.edit_penalty("guest", slot=0, hold=False)
    assert held(b) == [False, None] and held(b, "guest") == [False, None]
    assert rows(b) == ("2", "") and rows(b, "guest") == ("2", "")
    played(b, 20)
    b.set_clock_display(5)                           # a replay of the recorded actions gives the same marks
    assert held(b) == [False, None] and held(b, "guest") == [False, None]


def test_a_clock_set_replay_keeps_the_auto_mark():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    played(b, 20)
    b.set_clock_display(5)
    assert held(b) == [True, None] and held(b, "guest") == [True, None]


def test_unequal_lengths_are_not_marked():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 5, 9)
    assert held(b) == [False, None] and held(b, "guest") == [False, None]


def test_a_different_game_time_is_not_marked():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    played(b, 30)
    b.add_penalty("guest", 2, 9)
    assert held(b) == [False, None] and held(b, "guest") == [False, None]


def test_a_third_penalty_at_the_stoppage_is_not_marked():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("home", 2, 8)
    b.add_penalty("guest", 2, 9)                     # two calls of home at this time: ambiguous, left to the operator
    assert held(b) == [False, False] and held(b, "guest") == [False, None]


def test_double_minor_and_2_plus_10_and_queued_are_not_marked():
    b = Scoreboard()
    b.add_penalty("home", 2, 7, double=True)
    b.add_penalty("guest", 2, 9)
    assert held(b) == [False, None] and held(b, "guest") == [False, None]
    c = Scoreboard()
    c.add_penalty("home", 2, 7, misconduct=True)
    c.add_penalty("guest", 2, 9)
    assert held(c) == [False, None] and held(c, "guest") == [False, None]
    d = Scoreboard()
    d.add_penalty("home", 2, 7)
    d.add_penalty("guest", 2, 1)
    d.edit_penalty("guest", slot=0, hold=False)
    d.edit_penalty("home", slot=0, hold=False)
    d.add_penalty("guest", 2, 2)
    d.add_penalty("guest", 2, 3)                     # waits in the queue of guest
    d.add_penalty("home", 2, 4)
    assert held(d) == [False, False] and held(d, "guest") == [False, False]


# ---- review findings (verifier REJECT of 9c931a7) --------------------------------------------------------------------
def played_to(b, secs):
    """The clock runs from 0 to ``secs`` of game time in one go (a faceoff), then stands again."""
    b.clock.start(now=0.0)
    b._last_elapsed = b.clock.elapsed(0.0)
    b.tick(now=secs)
    b.clock.stop(now=secs)


def test_two_majors_and_other_lengths_are_never_marked():
    b = Scoreboard()
    b.add_penalty("home", 5, 7)
    b.add_penalty("guest", 5, 9)
    assert held(b) == [False, None] and held(b, "guest") == [False, None]
    assert rows(b) == ("5", "") and rows(b, "guest") == ("5", "")
    c = Scoreboard()
    c.add_penalty("home", 3, 7)
    c.add_penalty("guest", 3, 9)
    assert held(c) == [False, None] and held(c, "guest") == [False, None]


def test_one_edit_takes_back_both_halves_of_an_auto_pair():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    assert held(b) == [True, None]
    b.edit_penalty("home", slot=0, hold=False)
    assert held(b) == [False, None] and held(b, "guest") == [False, None]     # the partner too, in the same action
    p = b.snapshot()["home"]
    assert (b.home.strength_penalties(), b.guest.strength_penalties()) == (1, 1)
    from tests.test_state import pp
    q = pp(b)
    assert (q["home_skaters"], q["guest_skaters"], q["advantage"]) == (4, 4, None)
    b.goal("home")                                     # nothing to release: both minors keep running
    assert pens(b) == [(7, 120), None] and pens(b, "guest") == [(9, 120), None]
    assert p["penalties"][0]["hold"] is False


def test_the_undo_from_the_guest_side_and_a_clock_set_replay_keep_it_whole():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    b.edit_penalty("guest", slot=0, hold=False)
    played_to(b, 20)
    b.set_clock_display(5)
    assert held(b) == [False, None] and held(b, "guest") == [False, None]


def test_a_hand_set_hold_toggles_alone():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 5, 9)                       # not a pair
    b.edit_penalty("home", slot=0, hold=True)
    b.edit_penalty("guest", slot=0, hold=True)
    b.edit_penalty("home", slot=0, hold=False)
    assert held(b) == [False, None] and held(b, "guest") == [True, None]


def test_the_auto_mark_survives_a_save_and_the_undo_still_takes_both_back():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    c = Scoreboard()
    c.import_state(b.export_state())
    assert held(c) == [True, None] and held(c, "guest") == [True, None]
    c.edit_penalty("guest", slot=0, hold=False)
    assert held(c) == [False, None] and held(c, "guest") == [False, None]


def test_a_faceoff_between_the_two_penalties_is_another_stoppage_even_in_the_same_game_second():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)                        # game time 0.0
    played_to(b, 0.4)                                  # a faceoff and 0.4 s of play: the same whole game second
    b.add_penalty("guest", 2, 9)
    assert b.home.penalties[0].at == b.guest.penalties[0].at
    assert held(b) == [False, None] and held(b, "guest") == [False, None]


def test_a_third_penalty_at_the_stoppage_ends_the_auto_marks_but_not_a_hand_hold():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    b.add_penalty("home", 2, 8)                        # order dependence: the pair is ambiguous now
    assert held(b) == [False, False] and held(b, "guest") == [False, None]
    c = Scoreboard()
    c.add_penalty("home", 2, 7)
    c.add_penalty("guest", 2, 9)
    c.add_penalty("guest", 10, 3)                      # a 10 counts as a third call too
    assert held(c) == [False, None] and held(c, "guest") == [False, None]
    d = Scoreboard()
    d.add_penalty("home", 2, 7)
    d.add_penalty("guest", 5, 9)
    d.edit_penalty("guest", slot=0, hold=True)         # a hand hold stays
    d.add_penalty("home", 2, 8)
    assert held(d, "guest") == [True, None]


def test_a_queued_penalty_is_not_marked_because_the_strength_would_change():
    b = Scoreboard()
    b.add_penalty("guest", 2, 1)
    b.add_penalty("guest", 5, 2)                       # both guest rows run (not an equal pair: 2 vs 5)
    played_to(b, 3)                                    # another stoppage
    b.add_penalty("guest", 2, 3)                       # waits in the queue
    b.add_penalty("home", 2, 4)
    assert [p.number for p in b.guest.queue] == [3]
    assert b.guest.queue[0].hold is False and b.home.penalties[0].hold is False


def test_running_time_mode_never_marks():
    import dataclasses
    b = Scoreboard()
    b.preset = dataclasses.replace(b.preset, running_time=True)
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    assert held(b) == [False, None] and held(b, "guest") == [False, None]


def test_a_running_clock_blocks_the_mark_but_not_the_replay_of_a_marked_pair():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    assert held(b) == [True, None]
    b.clock.start()                                    # the clock runs while it is set (the replay must still mark)
    b.set_clock_display(0)
    assert held(b) == [True, None] and held(b, "guest") == [True, None]
    b.clock.stop()


def test_the_virtual_board_viewer_hides_a_held_penalty():
    import pathlib
    js = (pathlib.Path(__file__).parent.parent / "stadionuhr/web/panel/board.js").read_text()
    assert "pen.remaining > 0 && !pen.hold" in js and "!q.misconduct && !q.hold" in js


def test_a_clock_that_has_run_out_but_still_runs_is_not_a_stoppage():
    b = Scoreboard()
    b.clock.start()
    b.clock._started_at -= b.clock.period_length + 5     # expired: #355 does not stop it for a penalty
    assert b.clock.running
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    assert b.clock.running
    assert held(b) == [False, None] and held(b, "guest") == [False, None]


# ---- review findings (verifier REJECT of 5b4713b): the pair decision is recorded, not worked out again ----------------
def resumed(b):
    """The board after an autosave and a restart (the JSON file in between)."""
    import json
    c = Scoreboard()
    c.import_state(json.loads(json.dumps(b.export_state())))
    return c


def test_a_third_penalty_after_a_resume_ends_the_auto_marks_like_without_it():
    live = Scoreboard()
    live.add_penalty("home", 2, 7)
    live.add_penalty("guest", 2, 9)
    c = resumed(live)
    assert held(c) == [True, None] and held(c, "guest") == [True, None]
    for b in (live, c):
        b.add_penalty("home", 2, 8)                    # the same stoppage: the pair is ambiguous now, on both boards
    assert held(c) == held(live) == [False, False] and held(c, "guest") == held(live, "guest") == [False, None]


def test_the_second_half_of_a_pair_after_a_resume_pairs_like_without_it():
    live = Scoreboard()
    live.add_penalty("home", 2, 7)
    c = resumed(live)
    for b in (live, c):
        b.add_penalty("guest", 2, 9)                   # the same stoppage as home's 2, saved and loaded in between
    assert held(c) == held(live) == [True, None] and held(c, "guest") == held(live, "guest") == [True, None]


def test_the_stoppage_count_and_every_penalty_stoppage_go_through_the_autosave():
    b = Scoreboard()
    for k in range(3):                                 # three faceoffs: the fourth stoppage
        played_to(b, k + 1)
    b.add_penalty("home", 5, 7)                        # never marked: its stoppage is saved all the same
    assert b.clock.starts == 3
    saved = b.export_state()
    assert saved["clock_starts"] == 3 and saved["home"]["penalties"][0]["stop"] == 3
    assert "auto" not in saved["home"]["penalties"][0]
    c = resumed(b)
    assert c.clock.starts == 3 and c.home.penalties[0].stop == 3
    played_to(c, 10)
    assert c.clock.starts == 4                          # the count goes on from the saved one


def test_a_save_from_before_the_stoppage_count_loads_as_before():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    saved = b.export_state()
    del saved["clock_starts"]
    for side in ("home", "guest"):
        for x in saved[side]["penalties"]:
            if not x.get("auto"):
                x.pop("stop")                          # the first #387 save: the stoppage of an auto pair only
    c = Scoreboard()
    c.import_state(saved)
    assert held(c) == [True, None] and c.clock.starts == 1    # a later entry is never in a saved stoppage
    old = b.export_state()
    del old["clock_starts"]
    for side in ("home", "guest"):
        for x in old[side]["penalties"]:
            x.pop("stop")
            x.pop("auto", None)                        # a save from before #387
    d = Scoreboard()
    d.import_state(old)
    assert d.clock.starts == 0 and [p.stop for p in d.home.penalties] == [None, None]


def test_the_replay_of_a_pair_entered_while_the_run_out_clock_still_runs_stays_unmarked():
    b = Scoreboard()
    b.clock.start()
    b.clock._started_at -= b.clock.period_length + 5     # expired: #355 does not stop it for a penalty
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    assert held(b) == [False, None] and held(b, "guest") == [False, None]
    assert [a.kw["coincidental"] for a in b._pen_actions] == [False, False]
    b.set_clock_display(0)                             # the replay follows the recorded decision
    assert held(b) == [False, None] and held(b, "guest") == [False, None]
    b.clock.stop()


def test_the_recorded_decision_is_replayed_and_an_older_action_without_it_is_worked_out():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    assert [a.kw["coincidental"] for a in b._pen_actions] == [False, True]
    b._pen_actions[1].kw["coincidental"] = False       # what was entered unmarked stays unmarked in every replay
    played_to(b, 20)
    b.set_clock_display(5)
    assert held(b) == [False, None] and held(b, "guest") == [False, None]
    c = Scoreboard()
    c.add_penalty("home", 2, 7)
    c.add_penalty("guest", 2, 9)
    for a in c._pen_actions:
        del a.kw["coincidental"]                       # an action recorded before the decision was kept
    played_to(c, 20)
    c.set_clock_display(5)
    assert held(c) == [True, None] and held(c, "guest") == [True, None]


# ---- removing one half of an auto pair -----------------------------------------------------------------------------
def test_clearing_one_half_of_an_auto_pair_shows_the_other_again():
    for remove in ("clear", "release", "auto"):
        b = Scoreboard()
        b.add_penalty("home", 2, 7)
        b.add_penalty("guest", 2, 9)
        assert held(b) == [True, None] and held(b, "guest") == [True, None]
        if remove == "clear":
            b.clear_penalty("guest", slot=0)
        elif remove == "release":
            b.edit_penalty("guest", slot=0, remaining=0)
        else:
            b.clear_penalty("guest")
        assert held(b) == [False, None], remove                  # home is short-handed again
        assert rows(b)[0] != "" and b.home.strength_penalties()
        assert b._replay_matches()


def test_clearing_one_half_of_a_hand_held_penalty_keeps_the_other_hold():
    b = Scoreboard()
    b.add_penalty("home", 5, 7)
    b.add_penalty("guest", 5, 9)
    b.edit_penalty("home", slot=0, hold=True)
    b.edit_penalty("guest", slot=0, hold=True)
    b.clear_penalty("guest", slot=0)
    assert held(b) == [True, None]


# ---- #422: a coincidental pair never changes the strength ----------------------------------------------------------
def strength(b):
    from tests.test_state import pp
    q = pp(b)
    return q["home_skaters"], q["guest_skaters"], q["advantage"]


def test_422_ac1_a_pair_stays_5_against_5_and_one_more_penalty_gives_5_against_4():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    assert held(b) == [True, None] and strength(b) == (5, 5, None)
    assert b.snapshot()["powerplay"]["next_change_s"] is None
    played_to(b, 10)
    b.add_penalty("guest", 2, 8)                       # another stoppage: one more penalty for one team
    assert strength(b) == (5, 4, "home")


def test_422_ac1_taking_a_pair_back_and_marking_it_again_keeps_the_rule():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    b.edit_penalty("home", slot=0, hold=False)         # one tap takes back both
    assert held(b) == [False, None] and strength(b) == (4, 4, None)
    b.edit_penalty("home", slot=0, hold=True)          # hand-set again: this one alone is held
    assert held(b) == [True, None] and held(b, "guest") == [False, None]
    assert strength(b) == (5, 4, "home")


def test_422_ac1_the_strength_holds_after_a_restart_and_after_uhr_stellen():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    played_to(b, 20)
    assert strength(resumed(b)) == (5, 5, None)
    assert resumed(b)._signature() == b._signature()
    assert b._replay_matches()
    b.set_clock_display(5)                             # "Uhr stellen": the replay marks the pair again
    assert held(b) == [True, None] and strength(b) == (5, 5, None)
    played_to(b, 100)
    assert strength(b) == (5, 5, None)
    d = Scoreboard()                                   # one team already short: the pair is a substitution, 5:4
    d.add_penalty("guest", 2, 5)
    played_to(d, 10)
    d.add_penalty("home", 2, 7)
    d.add_penalty("guest", 2, 9)
    assert strength(d) == (5, 4, "home") and strength(resumed(d)) == (5, 4, "home") and d._replay_matches()
    d.set_clock_display(15)
    assert strength(d) == (5, 4, "home")


def test_422_ac2_a_save_of_v1_9_7_with_the_old_flag_loads_as_5_against_5():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    old = b.export_state()
    assert all("counts" not in x for side in ("home", "guest") for x in old[side]["penalties"] if x)
    for side in ("home", "guest"):
        old[side]["penalties"][0]["counts"] = True     # what v1.9.7 saved
    d = Scoreboard()
    d.import_state(old)
    assert held(d) == [True, None] and strength(d) == (5, 5, None)
    assert "counts" not in d.export_state()["home"]["penalties"][0]
    e = Scoreboard()                                   # an action recorded by v1.9.7 carries "counted"
    e.add_penalty("home", 2, 7)
    e.add_penalty("guest", 2, 9)
    for a in e._pen_actions:
        a.kw["counted"] = True
    played_to(e, 20)
    e.set_clock_display(5)
    assert held(e) == [True, None] and strength(e) == (5, 5, None)


def test_422_ac3_a_goal_releases_neither_half_and_a_power_play_goal_releases_as_before():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    b.add_penalty("guest", 2, 9)
    played_to(b, 20)
    b.goal("home")
    b.goal("guest")
    assert pens(b) == [(7, 100), None] and pens(b, "guest") == [(9, 100), None]
    assert strength(b) == (5, 5, None)
    c = Scoreboard()
    c.add_penalty("home", 2, 7)
    c.add_penalty("guest", 2, 9)
    played_to(c, 10)
    c.add_penalty("home", 2, 8)                        # another stoppage: 4 against 5
    assert strength(c) == (4, 5, "guest")
    c.goal("guest")                                    # the plain minor goes, the held half runs on
    assert pens(c) == [(7, 110), None] and strength(c) == (5, 5, None)


def test_422_a_pair_while_one_team_is_already_short_keeps_the_strength():
    for short in ("home", "guest"):
        b = Scoreboard()
        b.add_penalty(short, 2, 5)
        played_to(b, 10)                              # another stoppage
        b.add_penalty("home", 2, 7)
        b.add_penalty("guest", 2, 9)
        first = 1 if short == "home" else 0
        assert held(b)[first] is True and held(b, "guest")[1 - first] is True, short
        adv = "guest" if short == "home" else "home"
        assert strength(b) == ((4, 5, adv) if short == "home" else (5, 4, adv)), short
        b.goal(adv)                                   # the power-play goal releases the earlier minor only
        assert [p.number for p in b.team(short).penalties if p.active] == [7 if short == "home" else 9], short
        assert strength(b) == (5, 5, None), short


def test_422_removing_one_half_of_a_pair_gives_a_normal_power_play():
    for remove in ("clear", "release", "auto"):
        b = Scoreboard()
        b.add_penalty("home", 2, 7)
        b.add_penalty("guest", 2, 9)
        if remove == "clear":
            b.clear_penalty("guest", slot=0)
        elif remove == "release":
            b.edit_penalty("guest", slot=0, remaining=0)
        else:
            b.clear_penalty("guest")
        assert held(b) == [False, None], remove
        assert strength(b) == (4, 5, "guest"), remove
        assert b._replay_matches(), remove
        b.goal("guest")
        assert pens(b) == [None, None], remove


def test_422_a_hand_set_hold_never_counts():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    played_to(b, 5)
    b.add_penalty("guest", 2, 9)                      # another stoppage: no auto pair
    b.edit_penalty("home", slot=0, hold=True)
    b.edit_penalty("guest", slot=0, hold=True)
    assert strength(b) == (5, 5, None)
