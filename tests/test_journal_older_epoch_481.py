"""Issue #481: ``Journal.entries_of`` for an older epoch reads that file as the epoch it is. Each entry keeps its own epoch (and
``number_of`` is right) and an undamaged file logs nothing (AC1); a really damaged line of an older file is mended or skipped as in
the current epoch, mended to that file's epoch (AC2)."""
import json
import logging

from stadionuhr.journal import Journal, attach, number_of
from stadionuhr.state import Scoreboard

WALL = 1_795_543_261.5


def played(data):
    """A game with a period start, two goals and a penalty in epoch 1, then "Neues Spiel" (epoch 2) with one goal."""
    b, j = Scoreboard(), Journal(data, wall=lambda: WALL)
    attach(b, j)
    b.begin_game()
    b.start_clock()
    b.goal("home")
    b.add_penalty("guest", 2, number=17)
    b.goal("home")
    first = j.epoch
    b.reset()
    b.begin_game()
    b.start_clock()
    b.goal("guest")
    assert j.epoch != first
    return b, j, first


def test_481_ac1_an_older_epoch_keeps_its_own_epoch_and_logs_nothing(tmp_path, caplog):
    b, j, first = played(tmp_path)
    on_card = [json.loads(x) for x in j.path(first, None).read_text("utf-8").splitlines()]
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="stadionuhr.journal"):
        got = j.entries_of(first)
    assert [e["id"] for e in got] == [e["id"] for e in on_card] and len(got) >= 4
    assert {e["epoch"] for e in got} == {first}
    assert {number_of(e) for e in got} == {first}
    assert got == on_card                                        # nothing "mended" on a line that is whole
    assert not [r for r in caplog.records if "damaged line" in r.getMessage()]


def test_481_ac2_a_damaged_line_of_an_older_epoch_is_mended_to_that_epoch(tmp_path, caplog):
    b, j, first = played(tmp_path)
    path = j.path(first, None)
    lines = [json.loads(x) for x in path.read_text("utf-8").splitlines()]
    lines[1]["epoch"] = "x"                                      # damaged: the file's name says the epoch
    del lines[2]["gs"]                                           # damaged beyond mending: skipped
    path.write_text("".join(json.dumps(x, separators=(",", ":")) + "\n" for x in lines), "utf-8")
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="stadionuhr.journal"):
        got = j.entries_of(first)
    assert [e["id"] for e in got] == [lines[0]["id"], lines[1]["id"], *(x["id"] for x in lines[3:])]
    assert {e["epoch"] for e in got} == {first}
    msgs = [r.getMessage() for r in caplog.records if "damaged line" in r.getMessage()]
    assert len(msgs) == 2 and msgs[0].endswith("line 2 mended") and msgs[1].endswith("line 3 skipped")


def test_481_ac2_the_current_epoch_is_still_mended_to_itself(tmp_path, caplog):
    b, j, first = played(tmp_path)
    path = j.path()
    lines = [json.loads(x) for x in path.read_text("utf-8").splitlines()]
    lines[0]["epoch"] = first                                    # a line that names another epoch than its file
    path.write_text("".join(json.dumps(x, separators=(",", ":")) + "\n" for x in lines), "utf-8")
    with caplog.at_level(logging.WARNING, logger="stadionuhr.journal"):
        j2 = Journal(tmp_path, wall=lambda: WALL)
    assert {e["epoch"] for e in j2.entries()} == {j.epoch}
    assert any(r.getMessage().endswith("line 1 mended") for r in caplog.records)
