"""Issue #465: a penalty that comes back with the game ("Spiel fortsetzen", with or without a restart, also after a mistaken "Neues
Spiel") keeps its ``penalty.start``: a goal that releases it names it in ``goal.mark.ends`` (AC1), a live edit or clear names it as
target (AC2). A save whose journal does not hold that ``penalty.start`` sends ``ends: null`` and never another penalty's id (AC3)."""
import json

import pytest

from stadionuhr.journal import GAME_KEY, ROWS_KEY, Journal, attach, relay_entry
from stadionuhr.state import Scoreboard

WALL = 1_795_543_261.5


def clock(data):
    b, j = Scoreboard(), Journal(data, wall=lambda: WALL)
    attach(b, j)
    return b, j


def starts(j) -> list[str]:
    return [e["id"] for e in j.entries() if e["type"] == "penalty.start"]


def last(j, typ: str) -> dict:
    return relay_entry([e for e in j.entries() if e["type"] == typ][-1])


def penalised(b, j, numbers=(17,)) -> list[str]:
    b.begin_game()
    b.start_clock()
    for n in numbers:
        b.add_penalty("guest", 2, number=n)
    b.start_clock()
    return starts(j)


def restore(how: str, b, j, data, saved: dict | None = None):
    """The game comes back by "Spiel fortsetzen"; returns the board and journal that play on."""
    s = b.export_state() if saved is None else saved
    if how == "same-board":
        b.import_state(s)
    elif how == "neues-spiel":
        b.reset()                                    # by mistake
        b.import_state(s)
    else:                                            # a restart: a new board and journal on the same card
        b, j = clock(data)
        b.import_state(s)
    b.start_clock()
    return b, j


HOW = ["same-board", "restart", "neues-spiel"]


@pytest.mark.parametrize("how", HOW)
def test_465_ac1_a_goal_releasing_a_restored_penalty_names_its_start(tmp_path, how):
    b, j = clock(tmp_path)
    [pen] = penalised(b, j)
    b, j = restore(how, b, j, tmp_path)
    b.goal("home")
    assert last(j, "goal.mark")["body"]["ends"] == pen


@pytest.mark.parametrize("how", HOW)
def test_465_ac2_a_live_edit_and_a_clear_of_restored_penalties_name_their_own_start(tmp_path, how):
    b, j = clock(tmp_path)
    p17, p23 = penalised(b, j, (17, 23))
    b, j = restore(how, b, j, tmp_path)
    b.edit_penalty("guest", slot=0, remaining=60)
    edit = last(j, "penalty.correct")
    assert edit is not None and (edit["type"], edit["body"]["target"]) == ("penalty.correct", p17)
    b.clear_penalty("guest", slot=1)
    end = last(j, "penalty.clear")
    assert (end["type"], end["body"]["target"]) == ("penalty.end", p23)


def test_465_ac2_a_penalty_restored_twice_keeps_its_start(tmp_path):
    b, j = clock(tmp_path)
    [pen] = penalised(b, j)
    b, j = restore("restart", b, j, tmp_path)
    b, j = restore("restart", b, j, tmp_path)
    b.goal("home")
    assert last(j, "goal.mark")["body"]["ends"] == pen


def test_465_ac3_another_clocks_journal_sends_null(tmp_path):
    b, j = clock(tmp_path / "one")
    penalised(b, j)
    saved = b.export_state()
    b, j = clock(tmp_path / "two")                   # a journal that never held that penalty.start
    b.import_state(saved)
    b.start_clock()
    b.goal("home")
    assert last(j, "goal.mark")["body"]["ends"] is None
    b.add_penalty("guest", 2, number=9)              # what is set from here on is tracked as always
    b.clear_penalty("guest", slot=0)
    assert last(j, "penalty.clear") is not None


def test_465_ac3_an_older_save_sends_null(tmp_path):
    b, j = clock(tmp_path)
    penalised(b, j)
    saved = b.export_state()
    older = {k: v for k, v in saved.items() if k in Scoreboard().export_state() or k == GAME_KEY}
    b, j = restore("restart", b, j, tmp_path, older)
    b.goal("home")
    assert last(j, "goal.mark")["body"]["ends"] is None


@pytest.mark.parametrize("other", ["goal", "game-2-penalty"])
def test_465_ac3_an_id_that_is_no_penalty_start_of_this_game_is_never_sent(tmp_path, other):
    b, j = clock(tmp_path)
    [pen] = penalised(b, j)
    b.goal("guest")                                  # (short-handed: releases nothing)
    saved = b.export_state()
    if other == "goal":
        wrong = [e["id"] for e in j.entries() if e["type"] == "goal.mark"][-1]
    else:
        b.reset()
        penalised(b, j, (5,))
        wrong = starts(j)[-1]                        # a penalty.start of another game
    tampered = json.loads(json.dumps(saved).replace(pen, wrong))
    assert tampered != saved
    b, j = restore("restart", b, j, tmp_path, tampered)
    b.goal("home")
    assert last(j, "goal.mark")["body"]["ends"] is None


def test_465_ac3_the_other_teams_penalty_start_is_never_sent(tmp_path):
    """The journal holds the id, of this game, but as the other team's penalty: never that team's start."""
    b, j = clock(tmp_path)
    b.begin_game()
    b.start_clock()
    b.add_penalty("home", 2, number=4)
    home = starts(j)[-1]
    b.clear_penalty("home", slot=0)                  # (so the guest penalty alone is released by a home goal)
    b.add_penalty("guest", 2, number=17)
    b.start_clock()
    saved = b.export_state()
    saved[ROWS_KEY]["guest"]["slots"][0][0] = home
    b, j = restore("restart", b, j, tmp_path, saved)
    b.goal("home")
    assert last(j, "goal.mark")["body"]["ends"] is None


def test_465_ac3_a_penalty_start_of_another_game_is_never_sent(tmp_path):
    """The journal holds the id, of the same team, but in another game (named with that game's epoch): never sent."""
    b, j = clock(tmp_path)
    penalised(b, j)
    saved = b.export_state()
    b.reset()
    penalised(b, j, (5,))
    other = [starts(j)[-1], j.epoch]                 # the guest penalty.start of game 2, where it really is
    saved[ROWS_KEY]["guest"]["slots"][0] = other
    b, j = restore("restart", b, j, tmp_path, saved)
    b.goal("home")
    assert last(j, "goal.mark")["body"]["ends"] is None


@pytest.mark.parametrize("how", HOW)
def test_465_ac1_a_penalty_given_after_a_resume_in_a_later_epoch_keeps_its_start(tmp_path, how):
    """The penalty is given after "Spiel fortsetzen" in a later epoch: its line carries the game's number, not its epoch.
    Restored once more, the goal that releases it still names it."""
    b, j = clock(tmp_path)
    b.begin_game()
    b.start_clock()
    b.goal("home")
    b, j = restore("neues-spiel", b, j, tmp_path)             # by mistake: the game goes on in a later epoch
    b.add_penalty("guest", 2, number=17)
    b.start_clock()
    [pen] = starts(j)
    line = next(e for e in j.entries() if e["id"] == pen)
    assert line["game"] != line["epoch"]
    b, j = restore(how, b, j, tmp_path)
    b.goal("home")
    assert last(j, "goal.mark")["body"]["ends"] == pen
