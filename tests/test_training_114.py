"""Training duration dialog edge cases (#114): shrinking below the played time during a manual mid-period break ends the
period once (like "Drittel beenden" in a break), and the shrink is a recorded clock set back so the penalties replay."""
from stadionuhr.journal import Journal, attach
from stadionuhr.state import Scoreboard

from test_clock_set_penalties import pens, played


def test_shrink_in_a_manual_break_ends_the_period_once(tmp_path):
    b = Scoreboard(preset="TRAINING")
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5)
    attach(b, j)
    played(b, 700)
    b.start_intermission()
    assert b.phase == "intermission" and b.intermission_resumes
    b.drain_events()
    b.set_period_length(600, keep_played=True)
    assert b.phase == "final" and b.final_reason == "period_end" and not b.intermission_resumes
    assert [e["type"] for e in j.since() if e["type"] == "period.end"] == ["period.end"]
    b.set_period_length(300, keep_played=True)      # a repeat changes no second end
    assert [e["type"] for e in j.since() if e["type"] == "period.end"] == ["period.end"]
    assert len([e for e in b.drain_events() if e["type"] == "horn"]) == 1


def test_shrink_keeps_the_replay_and_undo_period_end_set_back_keeps_penalties():
    b = Scoreboard(preset="TRAINING")
    played(b, 500)
    b.add_penalty("home", 2, 4)
    played(b, 100)                                  # 600 played, the penalty has 20 s left
    assert pens(b) == [(4, 20), None]
    b.set_period_length(540, keep_played=True)      # the game time is cut back to 9:00
    assert b.phase == "final"
    assert pens(b) == [(4, 80), None] and b._replay_matches()
    b.undo_period_end()
    b.set_clock_display(20)                         # shown 0:20 = 520 played
    assert pens(b) == [(4, 100), None] and b._replay_matches()


def test_game_presets_unchanged_without_keep_played():
    b = Scoreboard()
    played(b, 100)
    b.add_penalty("home", 2, 4)
    b.set_period_length(15 * 60)
    assert b.phase == "game" and pens(b) == [(4, 120), None]
