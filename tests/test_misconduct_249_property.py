"""#249 property test (fixed seeds): a "10 Min" lamp never moves between running 10s without a reason.

Random 10s, 2+10s, minors, hand edits, hand releases and clock sets on both teams, the game clock ticking in engine steps.
After every step, for every lamp whose running 10 (the holder) still runs:

* it keeps its lamp, or
* rule a took the lamp: the 10 now on it (running, or the waiting 10 of a 2+10) belongs to the player whose minor is on
  that row, or the holder itself moved to the other lamp because its own player's minor is on that row; a holder
  displaced by rule a goes to the other lamp only if that one is free (not in its gap, its holder gone), else to the
  reserve list, and then only if the other lamp is not free; a waiting 10 never pushes a holder into the reserve list.

Hand edits, releases and clock sets may move lamps (the operator's choice, or the replay of the game time) and are not
checked for moves. Always: no 10 on a lamp in its gap, no running 10 in the reserve list while a lamp is free, and the
replay from the checkpoint gives the live board.
"""
import random

import pytest
from clock_fakes import faceoff_after_event  # noqa: F401 (the fixture)

from stadionuhr.state import LAMP_GAP_S, Scoreboard, Team

# since #355 a penalty or a goal stops the running clock at the host's time; this test ticks with its own instants, so the
# entry is followed by the faceoff at the same instant, at the test's own time (tests/clock_fakes.py, #363)
pytestmark = pytest.mark.usefixtures("faceoff_after_event")

SIDES = ("home", "guest")
STEP = 0.05


def holders(t: Team) -> list:
    return [t.mis_meta[i]["mid"] if t.lamp(i) else None for i in range(2)]


def running_ids(t: Team) -> set:
    ids = {t.mis_meta[i]["mid"] for i in range(2) if t.lamp(i)}
    return ids | {q.pid for q in t.queue if q.ten and q.active and not t.ten_blocked(q)}


def lamp_of(t: Team, mid: tuple) -> int | None:
    return next((i for i in range(2) if t.misconducts[i] > 0 and t.mis_meta[i]["mid"] == mid), None)


def beside(t: Team, row: int, mid: tuple) -> bool:
    """The 10 ``mid`` (on a lamp) belongs to the player whose minor is on ``row``."""
    j = lamp_of(t, mid)
    s = t.penalties[row]
    return j is not None and s.active and t._same(t.mis_meta[j]["number"], t.mis_meta[j].get("chain"), s.number, s.chain)


def unexplained_moves(before: dict, t: Team) -> list[str]:
    out = []
    run = running_ids(t)
    for i, x in enumerate(before["holders"]):
        if x is None or x not in run or lamp_of(t, x) == i:
            continue
        o, j = 1 - i, lamp_of(t, x)
        y = t.mis_meta[i]["mid"] if t.misconducts[i] > 0 else None
        took = y is not None and beside(t, i, y)                  # rule a for another player (or its 2+10) took lamp i
        moved_by_a = j == o and beside(t, o, x)                    # rule a for the holder's own player
        if not (took or moved_by_a):
            out.append(f"lamp {i + 1}: holder left without rule a")
            continue
        if took and not t.lamp(i) and j != o:
            out.append(f"lamp {i + 1}: a waiting 10 pushed a running one into the reserve list")
        if j == o and not moved_by_a:
            prev = before["holders"][o]
            gone = prev is None or prev not in run or (lamp_of(t, prev) == i and beside(t, i, prev))
            if not gone:                                   # (a 10 on a lamp in its gap: see always())
                out.append(f"lamp {i + 1}: displaced holder took the other lamp that was not free")
        if j is None and (t.misconducts[o] <= 0 and t.lamp_gap[o] <= 0):
            out.append(f"lamp {i + 1}: displaced holder went to the reserve list while lamp {o + 1} was free")
    return out


def always(t: Team) -> list[str]:
    out = []
    if any(not 0 <= g <= LAMP_GAP_S + 1e-6 for g in t.lamp_gap):
        out.append(f"gap out of range {t.lamp_gap}")
    if any(t.lamp_gap[i] > 0 and t.misconducts[i] > 0 for i in range(2)):
        out.append("a 10 on a lamp in its gap")
    free = any(t.misconducts[i] <= 0 and t.lamp_gap[i] <= 0 for i in range(2))
    if free and any(q.ten and q.active and not t.ten_blocked(q) for q in t.queue):
        out.append("a running 10 in the reserve list while a lamp is free")
    return out


def snap(b: Scoreboard) -> dict:
    return {s: {"holders": holders(b.team(s))} for s in SIDES}


def operator_step(b: Scoreboard, rng: random.Random, now: float) -> bool:
    """One random action; True when it is a hand edit, release or clock set (lamp moves are the operator's)."""
    r = rng.random()
    side, n = rng.choice(SIDES), rng.randint(1, 6)
    t = b.team(side)
    if r < 0.04:
        b.add_penalty(side, 10, n)
    elif r < 0.06:
        b.add_penalty(side, 2, n, misconduct=True)
    elif r < 0.09:
        b.add_penalty(side, 2, n)
    elif r < 0.095:
        i = rng.randint(0, 1)
        if t.misconducts[i] > 0:
            b.clear_misconduct(side, i)
        return True
    elif r < 0.10:
        i = rng.randint(0, 1)
        if t.misconducts[i] > 0:
            b.edit_misconduct(side, i, remaining=rng.choice([3, 8, 15]))
        return True
    elif r < 0.105:
        b.clock.stop(now=now)
        b.tick(now=now)
        b.set_clock_display(max(0, b.clock.display_seconds() + rng.choice([-30, -12, -5, 5, 12, 30])))
        b.clock.start(now=now)
        b._last_elapsed = b.clock.elapsed(now)
        return True
    return False


def play(seed: int, steps: int = 400) -> list[str]:
    rng = random.Random(seed)
    b = Scoreboard()
    b.begin_game()
    now = 0.0
    b.clock.start(now=now)
    b._last_elapsed = 0.0
    bad: list[str] = []
    for step in range(steps):
        before = snap(b)
        by_hand = operator_step(b, rng, now)
        if not by_hand:
            bad += [f"seed {seed} step {step} {s} action: {m}" for s in SIDES for m in unexplained_moves(before[s], b.team(s))]
        end = round(now + rng.choice([0.05, 0.05, 0.5, 1.0, 3.0]), 6)
        while now < end - 1e-9:                    # the engine's steps: one game event at a time
            before = snap(b)
            now = round(now + STEP, 6)
            b.tick(now=now)
            if not b.clock.running:
                b.clock.start(now=now)
                b._last_elapsed = b.clock.elapsed(now)
            bad += [f"seed {seed} step {step} {s} tick: {m}" for s in SIDES
                    for m in unexplained_moves(before[s], b.team(s)) + always(b.team(s))]
        if step % 50 == 0 and not b._replay_matches():
            bad.append(f"seed {seed} step {step}: replay differs from the live board")
    return bad


@pytest.mark.parametrize("seed", range(24))
def test_no_lamp_moves_between_running_10s_without_rule_a(seed):
    bad = play(seed)
    assert bad == [], bad[:5]
