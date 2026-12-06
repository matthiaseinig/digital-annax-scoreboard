"""#71 regression: the verifier's repros and fuzzers for PR #80, ported to the replay design.

* fuzz_diff: events at game times, runs and clock sets; after every run or set the board must equal a board that just played
  the same events to that time ("set to T equals play to T"). ``back``: the set may also go below the events of the period
  (the oracle then leaves out the events after T: they wait and happen when the game time reaches them). An early end and
  the next period (``end_next``) must equal playing on to the period's end and the next period (#206, ``_signature``).
* fuzz_struct: long random sequences without a reference, with the replay self-check after every step.
* p_typo, p_edit, p_revert, p_undo_free: the edits the undo log never captured, as scenarios against a played reference.
"""
import math
import random

import pytest

from stadionuhr import state as state_mod
from stadionuhr.state import Scoreboard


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


def view(b):
    out = {}
    for side in ("home", "guest"):
        t = b.team(side)
        out[side] = (sorted([(p.number, sec(p.remaining), sec(p.follow)) for p in t.penalties if p.active], key=str),
                     [(p.number, sec(p.remaining)) for p in t.queue],
                     sorted([(t.mis_meta[i]["number"], sec(t.misconducts[i]), t.mis_waiting(i))
                             for i in range(2) if t.misconducts[i] > 0], key=str))
    return out


def run(b, secs, step=1.0):
    b.clock.start(now=FakeTime.t)
    end = FakeTime.t + secs
    while FakeTime.t < end - 1e-9:
        FakeTime.t = min(end, FakeTime.t + step)
        b.tick(now=FakeTime.t)
    b.clock.stop(now=FakeTime.t)


def horns(b):
    return [e for e in b.drain_events() if e["type"] == "horn"]


KINDS = {"2": dict(minutes=2), "5": dict(minutes=5), "22": dict(minutes=2, double=True),
         "210": dict(minutes=2, misconduct=True), "2210": dict(minutes=2, double=True, misconduct=True),
         "10": dict(minutes=10), "5_10": dict(minutes=5, misconduct=True)}


def apply(b, ev):
    op, a = ev[0], ev[1:]
    try:
        if op == "add":
            side, kind, num = a
            k = dict(KINDS[kind])
            b.add_penalty(side, k.pop("minutes"), num, **k)
        elif op == "goal":
            b.goal(a[0])
        elif op == "undo_release":
            if b.last_release is not None:
                b.undo_release()
        elif op == "clear":
            b.clear_penalty(a[0], a[1])
        elif op == "edit":
            b.edit_penalty(a[0], a[1], remaining=a[2])
        elif op == "adjust":
            b.edit_penalty(a[0], a[1], adjust=a[2])
        elif op == "setpen":
            b.set_penalty(a[0], a[1], a[2], a[3])
        elif op == "mis_edit":
            b.edit_misconduct(a[0], a[1], remaining=a[2])
        elif op == "mis_clear":
            b.clear_misconduct(a[0], a[1])
        elif op == "end_next":
            b.end_period(now=FakeTime.t)
            b.next_period()
        elif op == "end_natural":
            run(b, b.clock.period_length - b.clock.elapsed() + 0.5)
            if b.phase == "intermission":
                b.next_period()
        elif op == "overtime":
            b.end_period(now=FakeTime.t)
            if b.phase == "final":
                b.start_overtime(5, sudden_death=False)
    except ValueError:
        pass


def build(plan, pi_now, to, step):
    """A board that just played the plan to game time ``to`` of the current period: the events of that period after
    ``to`` have not happened."""
    saved = FakeTime.t
    b = Scoreboard()
    cur = 0.0
    for pi, g, ev in plan:
        if pi == pi_now and g > to + 1e-9:
            continue
        if g > cur:
            run(b, g - cur, step)
            cur = g
        apply(b, ev)
        if ev[0] in ("end_next", "end_natural", "overtime"):
            cur = 0.0
    if to > cur:
        run(b, to - cur, step)
    b.drain_events()
    FakeTime.t = saved
    return b


def fuzz_diff(seed, steps, allow_above, frac, back, step=1.0):
    rng = random.Random(seed)
    b = Scoreboard()
    plan = []
    cur = hi = 0.0
    pi, num, periods_left, ot = 1, 1, 2, False
    for s in range(steps):
        length = b.clock.period_length
        r = rng.random()
        if r < 0.30 and cur >= hi - 1e-9:
            side = rng.choice(["home", "guest"])
            choice = rng.choices(["add", "goal", "undo_release", "clear", "edit", "adjust", "setpen", "mis_edit",
                                  "mis_clear"], [10, 4, 2, 1, 1, 1, 1, 1, 0.5])[0]
            if choice == "add":
                ev = ("add", side, rng.choice(list(KINDS)), num)
                num += 1
            elif choice == "goal":
                ev = ("goal", side)
            elif choice == "undo_release":
                ev = ("undo_release",)
            elif choice == "clear":
                ev = ("clear", side, rng.choice([None, 0, 1]))
            elif choice == "edit":
                ev = ("edit", side, rng.choice([0, 1]), float(rng.choice([0, 30, 90] + ([150, 300] if allow_above else []))))
            elif choice == "adjust":
                ev = ("adjust", side, rng.choice([0, 1]), float(rng.choice([-10, -1] + ([1, 10] if allow_above else []))))
            elif choice == "setpen":
                ev = ("setpen", side, rng.choice([0, 1]), rng.choice([2, 5]), num)
                num += 1
            elif choice == "mis_edit":
                ev = ("mis_edit", side, rng.choice([0, 1]), float(rng.choice([0, 60, 300])))
            else:
                ev = ("mis_clear", side, rng.choice([0, 1]))
            apply(b, ev)
            plan.append((pi, cur, ev))
            hi = cur
            continue
        if r < 0.33 and periods_left > 0 and cur > 0 and cur >= hi - 1e-9:
            ev = (rng.choice(["end_next", "end_natural"]),)
            apply(b, ev)
            if ev[0] == "end_next" and b.phase == "game":
                # #206: an early end runs the penalties on to the period's end, so it equals playing on to the end
                ref = build(plan + [(pi, cur, ("end_natural",))], pi + 1, 0.0, step)
                if b._signature() != ref._signature():
                    return ("end_next", seed, s, cur, b._signature(), ref._signature())
            plan.append((pi, cur, ev))
            cur = hi = 0.0
            pi += 1
            periods_left -= 1
            if b.phase != "game":
                return None
        elif r < 0.34 and periods_left == 0 and not ot and cur > 0 and cur >= hi - 1e-9:
            ev = ("overtime",)
            apply(b, ev)
            if b.phase != "game":
                return None
            plan.append((pi, cur, ev))
            cur = hi = 0.0
            pi += 1
            ot = True
        elif r < 0.6:
            k = rng.choice([1, 3, 7, 20, 60, 130])
            if cur + k >= length - 1:
                continue
            run(b, k, step)
            cur += k
        else:
            lo = 0 if back else int(hi + 0.999)
            if lo >= length - 1:
                continue
            to = float(rng.randint(lo, int(length) - 1))
            if frac and rng.random() < 0.5:
                to = min(length - 1, to + rng.choice([0.25, 0.5, 0.75]))
            b.set_clock_display(to)
            h = horns(b)
            if h:
                return ("horn", seed, s, h)
            cur = to
        b.drain_events()
        got, exp = view(b), view(build(plan, pi, cur, step))
        if got != exp:
            return ("diff", seed, s, cur, got, exp, plan)
        if back and not b._replay_matches():
            return ("replay", seed, s, cur)
    return None


# the verifier's settings (fuzz_diff.py 400 150 10000 above, 300 150 20000 frac: 0 differences, run by hand) in a
# smaller share to keep the suite fast; plus the set backs below the events (the owner's rule); seeds fixed
CHUNKS = [(base, 25) for base in range(0, 100, 25)]


@pytest.mark.parametrize("base,n", [(10000 + b, n) for b, n in CHUNKS])
def test_fuzz_diff_sets_at_or_after_the_last_event_equal_playing(base, n):
    fails = [r for r in (fuzz_diff(seed, 150, True, False, False) for seed in range(base, base + n)) if r]
    assert fails == []


@pytest.mark.parametrize("base,n", [(20000 + b, n) for b, n in CHUNKS[:2]])
def test_fuzz_diff_fractional_sets_equal_playing(base, n):
    fails = [r for r in (fuzz_diff(seed, 150, False, True, False) for seed in range(base, base + n)) if r]
    assert fails == []


@pytest.mark.parametrize("base,n", [(30000 + b, n) for b, n in CHUNKS[:2]])
def test_fuzz_diff_sets_below_the_events_equal_playing_without_the_later_events(base, n):
    fails = [r for r in (fuzz_diff(seed, 150, True, True, True) for seed in range(base, base + n)) if r]
    assert fails == []


def oracle(plan, to, step):
    """A fresh board that plays only the events with time <= ``to``, in time order (stable), to ``to``. An undo release
    applies only to the release of the goal it was pressed for (events: ("goal", side, id), ("undo_release", id))."""
    saved = FakeTime.t
    b = Scoreboard()
    cur, rel = 0.0, None
    for g, ev in sorted([x for x in plan if x[0] <= to + 1e-9], key=lambda x: x[0]):
        if g > cur:
            run(b, g - cur, step)
            cur = g
        if ev[0] == "undo_release":
            if b.last_release is not None and rel == ev[1]:
                b.undo_release()
            continue
        apply(b, ev)
        if ev[0] == "goal":
            rel = ev[2] if b.last_release is not None else None
    if to > cur:
        run(b, to - cur, step)
    b.drain_events()
    FakeTime.t = saved
    return b


def fuzz_owner(seed, steps, goals, step=1.0):
    """The owner rule: sets anywhere in the period (below the events too), sets while the clock runs, entries after a set
    back that go before later ones (also goals). Also: no horn and no event on a set, the score never moves on a set, the
    replay equals the live board. (Edits by slot are left out: they name a penalty by its id.)"""
    rng = random.Random(seed)
    b = Scoreboard()
    plan = []
    cur, num, tens, goal_of = 0.0, 1, {}, {}
    length = b.clock.period_length
    for s in range(steps):
        r = rng.random()
        side = rng.choice(["home", "guest"])
        if r < 0.35:
            c = rng.choice(["add"] * 10 + (["goal"] * 3 + ["undo_release"] if goals else []))
            if c == "add":
                kinds = list(KINDS) if tens.get(side, 0) < 4 else ["2", "5", "22"]
                k = rng.choice(kinds)
                ev = ("add", side, k, num)
                num += 1
                if k in ("10", "210", "2210", "5_10"):
                    tens[side] = tens.get(side, 0) + 1
            elif c == "goal":
                ev = ("goal", side, s)
                goal_of[s] = None
            else:
                if b.last_release is None or b.last_release.get("goal") not in goal_of.values():
                    continue                                # no button, no event
                ev = ("undo_release", [k for k, v in goal_of.items() if v == b.last_release["goal"]][0])
            apply(b, ev)
            if ev[0] == "goal" and b.last_release is not None:
                goal_of[s] = b.last_release["goal"]
            plan.append((cur, ev))
            b.drain_events()
            continue
        score = (b.home.score, b.guest.score)
        if r < 0.6:
            k = rng.choice([1, 3, 7, 20, 60, 130])
            if cur + k >= length - 1:
                continue
            run(b, k, step)
            cur += k
            b.drain_events()
        elif r < 0.75:                                      # a set while the clock runs: run a, set to T, run c
            a, c = rng.choice([0.5, 1, 2]), rng.choice([0.5, 1, 3])
            to = float(rng.randint(0, int(length) - 10)) + rng.choice([0, 0.5])
            if cur + a >= length - 1:
                continue
            b.clock.start(now=FakeTime.t)
            for _ in range(int(a / 0.1)):
                FakeTime.t += 0.1
                b.tick(now=FakeTime.t)
            b.drain_events()
            b.set_clock_display(to)
            assert b.drain_events() == [], (seed, s, "an event on a running set")
            for _ in range(int(c / 0.1)):
                FakeTime.t += 0.1
                b.tick(now=FakeTime.t)
            b.clock.stop(now=FakeTime.t)
            cur = round(b.clock.elapsed(), 6)
            if b.phase != "game":
                return ("phase", seed, s, b.phase)
            if [e for e in b.drain_events() if e["type"] != "horn" or e.get("reason") != "shift"]:
                return ("event", seed, s)
            if (b.home.score, b.guest.score) != score:
                return ("score", seed, s)
        else:
            to = float(rng.randint(0, int(length) - 1))
            if rng.random() < 0.3:
                to += rng.choice([0.25, 0.5])
            b.set_clock_display(to)
            if b.drain_events():
                return ("event on set", seed, s)
            if (b.home.score, b.guest.score) != score:
                return ("score on set", seed, s)
            cur = to
        got, exp = view(b), view(oracle(plan, cur, step))
        if got != exp:
            return ("diff", seed, s, cur, got, exp, plan)
        if not b._replay_matches():
            return ("replay", seed, s, cur)
    return None


# fixed seeds: plain (4+ 10s per team: ties), goals (entries before later goals, the rule again at the goal's time)
@pytest.mark.parametrize("base", range(0, 100, 25))
def test_fuzz_owner_plain_sets_below_events_running_sets_and_entries_before_later_ones(base):
    fails = [r for r in (fuzz_owner(seed, 100, False) for seed in range(41000 + base, 41000 + base + 25)) if r]
    assert fails == []


@pytest.mark.parametrize("base", range(0, 100, 25))
def test_fuzz_owner_goals_are_played_again_by_the_rule_at_their_time(base):
    fails = [r for r in (fuzz_owner(seed, 100, True) for seed in range(42000 + base, 42000 + base + 25)) if r]
    assert fails == []


@pytest.mark.parametrize("seed", [40019, 41008, 42053, 42032])
def test_fuzz_owner_the_verifiers_seeds(seed):
    assert fuzz_owner(seed, 100, False) is None
    assert fuzz_owner(seed, 100, True) is None


def tb_board(plan, to, step=0.5):
    """A fresh board that plays the plan events up to game time ``to``; the taken-back goals are not in the plan."""
    saved = FakeTime.t
    b = Scoreboard()
    cur = 0.0
    for g, ev in sorted([x for x in plan if x[0] <= to + 1e-9], key=lambda x: x[0]):
        if g > cur:
            run(b, g - cur, step)
            cur = g
        if ev[0] == "add":
            b.add_penalty(ev[1], ev[2], ev[3], double=ev[4])
        else:
            b.goal(ev[1])
    if to > cur:
        run(b, to - cur, step)
    FakeTime.t = saved
    return b


def fuzz_takeback(seed, steps, sets):
    """Goals taken back (goal minus one) mixed with penalties and goals, and with sets when ``sets``. Oracle: a fresh board
    that never had the taken-back goals (as hockey-online: the goal is gone from the game)."""
    rng = random.Random(seed)
    b = Scoreboard()
    plan, cur, num = [], 0.0, 1
    for s in range(steps):
        r = rng.random()
        side = rng.choice(["home", "guest"])
        if r < .35:
            k = rng.choice([1.5, 5, 12, 30])
            if cur + k >= 1100:
                continue
            run(b, k, 0.5)
            cur += k
        elif r < .6:
            ev = ("add", side, rng.choice([2, 2, 5]), num, rng.random() < .2)
            num += 1
            b.add_penalty(ev[1], ev[2], ev[3], double=ev[4])
            plan.append((cur, ev))
        elif r < .8:
            b.goal(side)
            plan.append((cur, ("goal", side)))
        elif r < .93 or not sets:
            before = b.team(side).score
            b.goal(side, -1)
            if b.team(side).score < before:
                goals = [i for i, x in enumerate(plan) if x[1] == ("goal", side)]
                if goals:
                    del plan[goals[-1]]                     # the goal entered last (entry order = plan order)
        else:
            to = float(rng.randint(0, int(max(cur, 1))))
            b.set_clock_display(to)
            cur = to
        got, exp = view(b), view(tb_board(plan, cur))
        if got != exp:
            return ("diff", seed, s, cur, got, exp, plan)
        if not b._replay_matches():
            return ("replay", seed, s, cur)
    return None


@pytest.mark.parametrize("base", range(0, 200, 50))
def test_fuzz_takeback_without_sets_equals_a_board_that_never_had_the_goal(base):
    fails = [r for r in (fuzz_takeback(seed, 40, False) for seed in range(base, base + 50)) if r]
    assert fails == []


@pytest.mark.parametrize("base", range(0, 100, 25))
def test_fuzz_takeback_with_set_backs_equals_a_board_that_never_had_the_goal(base):
    fails = [r for r in (fuzz_takeback(seed, 50, True) for seed in range(7000 + base, 7000 + base + 25)) if r]
    assert fails == []


def tb2_play(plan):
    b = Scoreboard()
    for ev in plan:
        k = ev[0]
        if k == "run":
            run(b, ev[1], 0.5)
        elif k == "add":
            b.add_penalty(ev[1], ev[2], ev[3], double=ev[4])
        elif k == "goal":
            b.goal(ev[1])
        elif k == "rev":
            b.goal(ev[1], -1)
        elif k == "undo":
            try:
                b.undo_release()
            except ValueError:
                pass
    return b


def fuzz_takeback_undo(seed):
    """tbfuzz2 (verifier): take-backs and undo release, no clock sets. Oracle: a fresh board without each taken-back goal
    (the last entered goal of that team) and without every undo whose goal (the latest goal entered before it) is gone."""
    rng = random.Random(seed)
    plan, num = [], 1
    for s in range(40):
        r = rng.random()
        side = rng.choice(["home", "guest"])
        if r < .33:
            plan.append(("run", rng.choice([1.5, 5, 12, 30])))
        elif r < .58:
            plan.append(("add", side, rng.choice([2, 2, 5]), num, rng.random() < .2))
            num += 1
        elif r < .8:
            plan.append(("goal", side, s))
        elif r < .9:
            plan.append(("undo", s))
        else:
            plan.append(("rev", side))
    dropped, live = set(), []
    for i, ev in enumerate(plan):
        if ev[0] == "goal":
            live.append(i)
        elif ev[0] == "rev":
            j = max((k for k in live if plan[k][1] == ev[1]), default=None)
            dropped.add(i)
            if j is not None:
                dropped.add(j)
                live.remove(j)
    orc = []
    for i, ev in enumerate(plan):
        if i in dropped:
            continue
        if ev[0] == "undo":
            tgt = max((k for k in range(i) if plan[k][0] == "goal"), default=None)
            if tgt is None or tgt in dropped:
                continue
        orc.append(ev)
    FakeTime.t = 1000.0
    a = tb2_play(plan)
    FakeTime.t = 1000.0
    o = tb2_play(orc)
    if view(a) != view(o) or (a.home.score, a.guest.score) != (o.home.score, o.guest.score):
        return ("diff", seed, view(a), view(o), plan)
    return None


@pytest.mark.parametrize("base", range(0, 300, 50))
def test_fuzz_takeback_with_undo_release_equals_a_board_without_the_taken_back_goals(base):
    fails = [r for r in (fuzz_takeback_undo(seed) for seed in range(8000 + base, 8000 + base + 50)) if r]
    assert fails == []


def fuzz_struct(seed, steps):
    rng = random.Random(seed)
    b = Scoreboard()
    num, ot = 1, False
    for s in range(steps):
        if b.phase != "game":
            return
        side = rng.choice(["home", "guest"])
        op = rng.choices(["add", "goal", "undo", "run", "set", "end", "ot", "clear", "mis_edit", "lamp_off"],
                         [8, 5, 3, 5, 8, 0.4, 0.3, 0.5, 0.5, 0.4])[0]
        where = (seed, s, op)
        if op == "add":
            apply(b, ("add", side, rng.choice(["2", "22", "22", "2210", "210", "5", "10"]), num))
            num += 1
        elif op == "goal":
            b.goal(side)
        elif op == "undo":
            if b.last_release is not None:
                b.undo_release()
        elif op == "run":
            k = min(rng.choice([1, 5, 30, 100]), b.clock.period_length - b.clock.elapsed() - 1)
            if k > 0:
                run(b, k, rng.choice([1.0, 0.1, 0.5]))
        elif op == "set":
            length = b.clock.period_length
            to = rng.uniform(0, length) if rng.random() < 0.5 else float(rng.randint(0, int(length)))
            b.set_clock_display(to)
            assert not horns(b), where
        elif op == "end":
            b.end_period(now=FakeTime.t)
            if b.phase == "intermission":
                b.next_period()
            elif b.phase == "final" and rng.random() < 0.5:
                b.undo_period_end()
                b.set_clock_display(rng.uniform(0, b.clock.period_length))
        elif op == "ot" and b.period >= b.periods and not ot:
            b.end_period(now=FakeTime.t)
            if b.phase == "final":
                b.start_overtime(5, sudden_death=False)
                ot = True
        elif op == "clear":
            b.clear_penalty(side, rng.choice([None, 0, 1]))
        elif op == "mis_edit":
            b.edit_misconduct(side, rng.choice([0, 1]), remaining=float(rng.choice([0, 60, 600])))
        elif op == "lamp_off":
            b.set_ten_min_lamp(side, False)             # a recorded penalty action: replayed after a set back (#206)
        b.drain_events()
        for sd in ("home", "guest"):
            t = b.team(sd)
            ids = [id(p) for p in t.penalties + t.queue]
            assert len(set(ids)) == len(ids), (where, sd, "a penalty in two places")
            assert all(p.active for p in t.queue), (where, sd, "inactive in the queue")
            assert all(p.remaining >= -1e-9 for p in t.penalties + t.queue), (where, "negative")
        assert b._replay_matches(), (where, "the replay differs from the live board")


@pytest.mark.parametrize("base", range(0, 300, 50))
def test_fuzz_struct_random_sequences_keep_the_structure_and_the_replay_equals_live(base):
    for seed in range(40000 + base, 40000 + base + 50):
        fuzz_struct(seed, 100)


# ---- the verifier's probes: edits the undo log never captured -----------------------------------------------------
def scen(fix, set_seq, ref_run, first=300):
    b = Scoreboard()
    run(b, first)
    fix(b)
    for to in set_seq:
        b.set_clock_display(to)
    r = Scoreboard()
    run(r, first)
    fix(r)
    run(r, ref_run)
    return view(b), view(r)


def test_p_typo_a_10_typed_by_mistake_and_corrected_then_a_set_forward_and_back():
    got, ref = scen(lambda b: (b.edit_misconduct("home", 0, remaining=60.0), b.edit_misconduct("home", 0, remaining=600.0)),
                    [360, 330], 30)
    assert got == ref


def test_p_typo_a_penalty_typed_into_a_free_row_by_mistake_and_corrected():
    got, ref = scen(lambda b: (b.edit_penalty("home", 0, remaining=20.0), b.edit_penalty("home", 0, remaining=120.0)),
                    [360, 330], 30)
    assert got == ref
    got, ref = scen(lambda b: (b.edit_penalty("home", 0, remaining=20.0), b.edit_penalty("home", 0, remaining=120.0)),
                    [390, 310], 10)
    assert got == ref


def test_p_edit_a_penalty_edited_above_its_length_follows_the_clock_both_ways():
    b = Scoreboard()
    b.add_penalty("home", 2, 7)
    run(b, 100)
    b.edit_penalty("home", 0, remaining=300.0)
    run(b, 60)
    b.set_clock_display(130)
    r = Scoreboard()
    r.add_penalty("home", 2, 7)
    run(r, 100)
    r.edit_penalty("home", 0, remaining=300.0)
    run(r, 30)
    assert view(b) == view(r)
    assert view(b)["home"][0] == [(7, 270, 0)]


def test_p_edit_adjust_on_a_fresh_penalty_and_back_to_zero():
    b = Scoreboard()
    b.add_penalty("home", 2, 8)
    b.edit_penalty("home", 0, adjust=10.0)
    b.set_clock_display(30)
    assert view(b)["home"][0] == [(8, 100, 0)]
    b.set_clock_display(0)
    assert view(b)["home"][0] == [(8, 130, 0)]


def test_p_edit_a_10_edited_above_its_length_and_a_penalty_edited_then_expired_then_set_back():
    b = Scoreboard()
    b.add_penalty("home", 10, 5)
    run(b, 60)
    b.edit_misconduct("home", 0, remaining=900.0)
    b.set_clock_display(120)
    b.set_clock_display(90)
    r = Scoreboard()
    r.add_penalty("home", 10, 5)
    run(r, 60)
    r.edit_misconduct("home", 0, remaining=900.0)
    run(r, 30)
    assert view(b) == view(r)
    c = Scoreboard()
    c.add_penalty("home", 2, 9)
    c.edit_penalty("home", 0, remaining=300.0)
    c.set_clock_display(400)
    assert view(c)["home"][0] == []
    c.set_clock_display(100)
    assert view(c)["home"][0] == [(9, 200, 0)]


def test_p_revert_edits_of_a_penalty_corrected_right_after_entering_it():
    b = Scoreboard()
    run(b, 300)
    b.edit_misconduct("home", 0, remaining=60.0)
    b.edit_misconduct("home", 0, remaining=600.0)
    b.set_clock_display(290)                                # the 10 was typed at 5:00: not started at 4:50
    assert view(b)["home"][2] == []
    b.set_clock_display(310)
    assert view(b)["home"][2] == [(None, 590, False)]
    c = Scoreboard()
    run(c, 300)
    c.add_penalty("home", 5, 9)
    c.edit_penalty("home", 0, remaining=270.0)
    c.set_clock_display(290)
    assert view(c)["home"][0] == []
    c.set_clock_display(305)
    assert view(c)["home"][0] == [(9, 265, 0)]
    d = Scoreboard()
    run(d, 300)
    d.add_penalty("home", 2, 9)
    d.edit_penalty("home", 0, adjust=-10.0)
    run(d, 20)
    d.set_clock_display(295)
    assert view(d)["home"][0] == []


def test_p_undo_free_a_release_undone_after_the_queue_moved_on_loses_no_penalty():
    b = Scoreboard()
    b.add_penalty("guest", 5, 3)
    run(b, 100)
    b.add_penalty("guest", 2, 5)
    b.add_penalty("guest", 5, 6)
    b.goal("home")
    run(b, 205)
    b.undo_release()
    t = b.team("guest")
    numbers = sorted(p.number for p in [*t.penalties, *t.queue] if p.active)
    assert numbers == sorted(set(numbers)) and 5 in numbers and 6 in numbers
    assert b._replay_matches()
