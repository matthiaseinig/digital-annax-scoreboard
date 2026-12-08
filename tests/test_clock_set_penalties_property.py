"""#71 property tests (fixed seeds): random clock sets mixed with every penalty action of the operator.

* A clock set to game time T gives the board that played to T: the actions made at game times up to T have happened, the
  later ones have not (owner decision: every penalty keeps its start game time, as in hockey-online). Running on from T
  brings them back at their times.
* A set never sounds a horn. Playing the checkpoint and the recorded actions to the current game time gives the live board
  (Scoreboard._replay_matches) after every step.
* No penalty is ever lost or in two places: undo release, sets, edits and goals keep every running penalty somewhere;
  the queue holds only running penalties and never waits while a row is free.
"""
import math
import random

import pytest

from stadionuhr import state as state_mod
from stadionuhr.state import Scoreboard


class FakeTime:
    def __init__(self, t=1000.0):
        self.t = t

    def monotonic(self):
        return self.t


@pytest.fixture
def ft(monkeypatch):
    f = FakeTime()
    monkeypatch.setattr(state_mod, "time", f)
    return f


def sec(r):
    return math.ceil(r - 1e-9) if r > 0 else 0


def view(b):
    out = {}
    for side in ("home", "guest"):
        t = b.team(side)
        out[side] = (sorted([(p.number, sec(p.remaining), sec(p.follow)) for p in t.penalties if p.active], key=str),
                     [(p.number, sec(p.remaining)) for p in t.queue],
                     sorted([(t.mis_meta[i]["number"], sec(t.misconducts[i]), t.mis_waiting(i))
                             for i in range(2) if t.misconducts[i] > 0], key=str))
    return out


def run(b, ft, secs, step=1.0):
    b.clock.start(now=ft.t)
    end = ft.t + secs
    while ft.t < end - 1e-9:
        ft.t = min(end, ft.t + step)
        b.tick(now=ft.t)
    b.clock.stop(now=ft.t)


def horns(b):
    return [e for e in b.drain_events() if e["type"] == "horn"]


KINDS = {"2": dict(minutes=2), "5": dict(minutes=5), "22": dict(minutes=2, double=True),
         "210": dict(minutes=2, misconduct=True), "2210": dict(minutes=2, double=True, misconduct=True),
         "10": dict(minutes=10)}


def enter(b, side, kind, number):
    k = dict(KINDS[kind])
    b.add_penalty(side, k.pop("minutes"), number, **k)


def build(ft, plan, to):
    """A board that played from 0, entering plan[(g, side, kind, number)] at game time g, up to game time ``to``."""
    saved = ft.t
    b = Scoreboard()
    cur = 0.0
    for g, side, kind, number in plan:
        if g > to + 1e-9:
            break
        if g > cur:
            run(b, ft, g - cur)
            cur = g
        enter(b, side, kind, number)
    if to > cur:
        run(b, ft, to - cur)
    b.drain_events()
    ft.t = saved
    return b


def rand_plan(rng, per_team, spread):
    plan, number = [], 1
    for side in ("home", "guest"):
        tens = 0
        for _ in range(per_team):
            kind = rng.choice(["2", "2", "5", "22"] + (["210", "2210", "10"] if tens < 2 else []))
            tens += kind in ("210", "2210", "10")
            plan.append((float(rng.randint(0, spread)), side, kind, number))
            number += 1
    return sorted(plan, key=lambda x: x[0])


def test_a_set_to_t_equals_playing_to_t_also_below_the_entries_and_running_on_brings_them_back(ft):
    rng = random.Random(71)
    for case in range(40):
        plan = rand_plan(rng, rng.randint(3, 7), 300)
        b = build(ft, plan, 301.0)
        for j in range(6):
            to = float(rng.randint(0, 700))
            b.set_clock_display(to)
            assert horns(b) == [], (case, j)
            assert view(b) == view(build(ft, plan, to)), (case, j, to, plan)
            assert b._replay_matches(), (case, j, to)
        to = float(rng.randint(0, 200))
        b.set_clock_display(to)
        run(b, ft, 150.0)                                    # on from T: what waited starts at its time
        assert view(b) == view(build(ft, plan, to + 150.0)), (case, to, plan)
        assert b._replay_matches(), case


def test_all_entered_at_zero_one_set_forward_and_back_equals_playing(ft):
    rng = random.Random(80)
    for case in range(25):
        plan = [(0.0, s, k, n) for _, s, k, n in rand_plan(rng, 6, 0)]
        b = build(ft, plan, 0.0)
        for to in (float(rng.randint(1, 1199)), float(rng.randint(0, 600))):
            b.set_clock_display(to)
            assert view(b) == view(build(ft, plan, to)), (case, to, plan)


def objects(b, side):
    t = b.team(side)
    return [p for p in t.penalties if p.active] + list(t.queue)


def check_structure(b, where):
    for side in ("home", "guest"):
        t = b.team(side)
        ids = [id(p) for p in t.penalties + t.queue]
        assert len(set(ids)) == len(ids), (where, side, "a penalty in two places")
        assert all(p.active for p in t.queue), (where, side, "a finished penalty in the queue")
        assert not [p for p in t.queue if not p.ten] or all(p.active for p in t.penalties), (where, side, "the queue waits with a row free")
        # (a lamp in its dark gap after an expiry is not free, #249)
        assert not any(p.ten for p in t.queue) or all(m > 0 or t.lamp_gap[i] > 0 for i, m in enumerate(t.misconducts)), (
            where, side, "a 10 waits with a lamp free")
        assert all(p.remaining >= 0 for p in t.penalties + t.queue) and min(t.misconducts) >= 0, where
    assert b._replay_matches(), (where, "the replay differs from the live board")


OPS = ["add", "run", "set", "set", "setf", "clear", "edit", "adjust", "setpen", "goal", "undo_release", "mis_edit",
       "runset", "end_period"]
WEIGHTS = [6, 4, 5, 3, 2, 1, 1, 1, 1, 2, 1, 1, 2, 0.3]


def test_random_operator_actions_mixed_with_clock_sets_keep_every_invariant(ft):
    for seed in range(300):
        rng = random.Random(seed)
        b = Scoreboard()
        number = 1
        for step in range(40):
            op = rng.choices(OPS, WEIGHTS)[0]
            side = rng.choice(["home", "guest"])
            where = (seed, step, op)
            alive = {side_: [p for p in objects(b, side_)] for side_ in ("home", "guest")}
            if op == "add":
                enter(b, side, rng.choice(list(KINDS)), number)
                number += 1
            elif op == "run" and b.phase == "game":
                run(b, ft, rng.choice([0.3, 1.0, 7.7, 30.0, 95.0]))
            elif op in ("set", "setf"):
                to = float(rng.randint(0, 1200)) if op == "set" else rng.uniform(0, 1200)
                b.set_clock_display(to)
                assert horns(b) == [], where
            elif op == "clear":
                b.clear_penalty(side, rng.choice([None, 0, 1]))
            elif op == "edit":
                b.edit_penalty(side, rng.choice([0, 1]), remaining=float(rng.choice([0, 30, 90, 150, 300])))
            elif op == "adjust":
                b.edit_penalty(side, rng.choice([0, 1]), adjust=float(rng.choice([-10, -1, 1, 10])))
            elif op == "setpen":
                b.set_penalty(side, rng.choice([0, 1]), rng.choice([2, 5]), number)
                number += 1
            elif op == "goal":
                b.goal(side)
            elif op == "undo_release":
                if b.last_release is not None:
                    team, own = b.last_release["team"], b.last_release["obj"]   # (its own 2+2 second minor goes)
                    b.undo_release()
                    now = {p.pid for p in objects(b, team)}
                    assert all(p.pid in now for p in alive[team] if p.pid != own.pid), (where, "undo release lost a penalty")
            elif op == "mis_edit":
                b.edit_misconduct(side, rng.choice([0, 1]), remaining=float(rng.choice([0, 60, 600])))
            elif op == "runset" and b.phase == "game":
                b.clock.start(now=ft.t)
                for _ in range(rng.randint(1, 40)):
                    ft.t += 0.1
                    b.tick(now=ft.t)
                b.drain_events()
                b.set_clock_display(rng.uniform(0, 1200))
                assert horns(b) == [], where
                for _ in range(rng.randint(1, 20)):
                    ft.t += 0.1
                    b.tick(now=ft.t)
                b.clock.stop(now=ft.t)
            elif op == "end_period" and b.phase == "game":
                b.end_period(now=ft.t)
                if b.phase == "intermission":
                    b.next_period()
            b.drain_events()
            check_structure(b, where)
