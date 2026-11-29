"""#121: the snapshot lists each team's waiting penalties (``queued_penalties``) in queue order. Read-only and derived from
team.queue: no other snapshot key changes, the penalty model, replay and autosave format are untouched."""
import json

import pytest

from stadionuhr.state import Scoreboard
from tests.test_clock_set_penalties import played

TEAM_KEYS_BEFORE = ["score", "color", "ten_min", "misconduct_remaining", "misconducts", "misconduct_rows", "timeouts_used",
                    "queued", "penalties"]
PENALTY_KEYS = ["number", "remaining", "length", "hold", "follow", "name", "display"]


def listed(b, side="home"):
    return [(p["number"], p["length"]) for p in b.snapshot()[side]["queued_penalties"]]


def waiting(b, side="home"):
    return [(p.number, p.length) for p in b.team(side).queue]


def test_existing_snapshot_keys_are_unchanged():
    b = Scoreboard()
    for n in (1, 2, 3):
        b.add_penalty("home", 2, n)
    snap = b.snapshot()
    for side in ("home", "guest"):
        assert [k for k in snap[side] if k != "queued_penalties"] == TEAM_KEYS_BEFORE
        for p in snap[side]["penalties"]:
            assert list(p) == PENALTY_KEYS
    assert snap["home"]["queued"] == 1 and len(snap["home"]["penalties"]) == 2
    json.dumps(snap)                                   # the pid tuple goes out as a plain list


@pytest.mark.parametrize("count", [0, 1, 3])
def test_field_matches_the_queue_in_order(count):
    b = Scoreboard()
    for n in range(1, 3 + count):
        b.add_penalty("home", 2 if n % 2 else 5, n)
    assert b.snapshot()["home"]["queued"] == count
    assert listed(b) == waiting(b) and len(listed(b)) == count
    assert [p["number"] for p in b.snapshot()["home"]["queued_penalties"]] == list(range(3, 3 + count))
    assert b.snapshot()["guest"]["queued_penalties"] == []
    assert [p["pid"] for p in b.snapshot()["home"]["queued_penalties"]] == [list(p.pid) for p in b.home.queue]


def test_field_does_not_change_the_queue():
    b = Scoreboard()
    for n in range(1, 6):
        b.add_penalty("home", 2, n)
    before = [(p.number, p.remaining, p.length, p.pid) for p in b.home.queue]
    b.snapshot()
    assert [(p.number, p.remaining, p.length, p.pid) for p in b.home.queue] == before


def test_field_follows_a_clock_set_back_and_forward():
    b = Scoreboard()
    for n in range(1, 6):
        b.add_penalty("home", 2, n)
    assert listed(b) == waiting(b) == [(3, 120), (4, 120), (5, 120)]
    b.set_clock_display(300)                           # forward: everything ran out in between
    assert b.snapshot()["home"]["queued_penalties"] == [] and b.snapshot()["home"]["queued"] == 0
    b.set_clock_display(400)
    b.set_clock_display(30)                            # back: the queue is back, in the same order
    assert b.snapshot()["home"]["queued"] == 3
    assert listed(b) == waiting(b) == [(3, 120), (4, 120), (5, 120)]


def test_field_follows_a_replay_that_moves_a_queued_penalty_up():
    b = Scoreboard()
    for n in range(1, 5):
        b.add_penalty("home", 2, n)
    start = b.clock.display_seconds()
    played(b, 130)                                     # the first two ran out, 3 and 4 moved up
    assert b.snapshot()["home"]["queued_penalties"] == [] and b.snapshot()["home"]["queued"] == 0
    b.set_clock_display(start - 10)                    # set back (replay): 3 and 4 wait again
    assert [p["number"] for p in b.snapshot()["home"]["queued_penalties"]] == [3, 4]
    assert listed(b) == waiting(b)


def test_field_survives_autosave_and_restore():
    b = Scoreboard()
    for n in range(1, 6):
        b.add_penalty("home", 2, n)
    b.add_penalty("guest", 2, 9)
    want = b.snapshot()["home"]["queued_penalties"]
    b2 = Scoreboard()
    b2.import_state(json.loads(json.dumps(b.export_state())))
    got = b2.snapshot()["home"]["queued_penalties"]
    assert [(p["number"], p["length"], p["remaining"]) for p in got] == [(p["number"], p["length"], p["remaining"]) for p in want]
    assert listed(b2) == waiting(b2) == [(3, 120), (4, 120), (5, 120)]
    assert b2.snapshot()["guest"]["queued_penalties"] == []
    assert "queued_penalties" not in json.dumps(b.export_state())    # autosave format v1 unchanged
