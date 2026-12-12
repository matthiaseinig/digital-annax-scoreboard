"""#249 (owner rules 2026-12-08): a 10-min misconduct is its "10 Min" lamp only, never digits on a penalty row; a 2+10
hands over from the row to the lamp; the lamp blinks in the last 10 s; a third 10 per team takes a lamp that expired
after the lamp was dark for 10 s, or simply ends while it waits. Exact XD frames over simulated game time."""
import json

import pytest
from clock_fakes import faceoff_after_event  # noqa: F401 (the fixture)

from stadionuhr import engine as engine_mod
from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.journal import Journal, attach
from stadionuhr.journal_events import relay_entry
from stadionuhr.state import LAMP_GAP_S, Scoreboard
from stadionuhr.transport import MockTransport

# #355: a penalty or a goal stops the running clock. These rules are about penalty timing on a running clock, so
# each such entry is followed by the faceoff at the same instant, at the test's own time (tests/clock_fakes.py, #363)
pytestmark = pytest.mark.usefixtures("faceoff_after_event")

STEP = 0.05          # the engine's step


def g(row1="", row2="", l1=False, l2=False):
    return protocol.encode_penalties("home", row1, row2, l1, l2)


@pytest.fixture
def board():
    b = Scoreboard()
    b.begin_game()
    e = Engine(MockTransport(), b)
    yield b, e
    e.close()


def start(b, now=0.0):
    b.clock.start(now=now)
    b._last_elapsed = b.clock.elapsed(now)
    return now


def frames(b, e, t, seconds, step=STEP):
    """Tick the board in engine steps for ``seconds`` and record (game time, home XD frame) after every step."""
    out = []
    end = t + seconds
    while t < end - 1e-9:
        t = round(t + step, 6)
        b.tick(now=t)
        out.append((t, e._pen_frames()[0]))
    return t, out


def changes(seq):
    """The frames the engine sends: only on a change (Engine.step compares with the last one)."""
    out, last = [], None
    for t, f in seq:
        if f != last:
            out.append((t, f))
            last = f
    return out


# ---- 1. the lamp only ------------------------------------------------------------------------------------------------

def test_a_10_is_its_lamp_only_no_digits_in_the_rows(board):
    b, e = board
    b.add_penalty("home", 10, 7)
    assert e._pen_frames()[0] == b"g=?????????\x03" == g(l1=True)
    t = start(b)
    t, seq = frames(b, e, t, 120)
    assert {f for _, f in seq} == {g(l1=True)}       # two minutes of a running 10: the same frame, no digits
    assert changes(seq) == [(STEP, g(l1=True))]
    b.add_penalty("home", 2, 9)                       # a minor of another player: the row shows it, the lamp stays
    assert e._pen_frames()[0] == g("2", "", True)
    s = b.snapshot()["home"]
    assert [p["display"] for p in s["penalties"]] == ["2", ""]
    assert s["misconduct_rows"][0]["number"] == 7 and s["misconduct_rows"][0]["lit"]


def test_two_10s_two_lamps_rows_free(board):
    b, e = board
    b.add_penalty("home", 10, 7)
    b.add_penalty("home", 10, 8)
    assert e._pen_frames()[0] == b"g==????????\x03"


# ---- 2. the 2+10 handoff ---------------------------------------------------------------------------------------------

def test_2_plus_10_the_minor_runs_in_its_row_then_only_the_lamp(board):
    b, e = board
    b.add_penalty("home", 2, 17, misconduct=True)
    assert e._pen_frames()[0] == g("2", "", False)   # the 10 waits: lamp off
    t = start(b)
    t, seq = frames(b, e, t, 125)
    sent = changes(seq)
    # the minor counts down in its row with the lamp dark, then the lamp lights in the step the minor ends
    before = [f for tt, f in sent if tt < 120 - 1e-9]
    assert all(f[1:2] == b"?" for f in before)
    assert before[-1] == g("1", "", False)
    handoff = next((tt, f) for tt, f in sent if tt >= 120 - 1e-9)
    assert handoff == (pytest.approx(120.0), g("", "", True))   # the row is free, the lamp lit
    assert sent[-1][1] == g("", "", True)
    m = b.home.misconducts[0]
    assert m == pytest.approx(595.0, abs=0.01)          # it began at the end of the 2
    assert b.home.mis_meta[0]["t0"] == pytest.approx(120.0)


# ---- 3. the blink ----------------------------------------------------------------------------------------------------

def test_the_lamp_blinks_in_the_last_10_seconds_lit_in_the_first_half_of_every_second(board):
    b, e = board
    b.add_penalty("home", 10, 7)
    b.edit_misconduct("home", 0, remaining=15)
    t = start(b)
    t, seq = frames(b, e, t, 16)
    sent = changes(seq)
    on, off = g(l1=True), g()
    want = [(STEP, on)]
    for k in range(10):                    # 10 s left at game time 5: dark at 5.5, lit at 6, ..., dark at 14.5, ends at 15
        want.append((5.5 + k, off))
        if k < 9:
            want.append((6.0 + k, on))
    assert [(round(tt, 2), f) for tt, f in sent] == [(round(tt, 2), f) for tt, f in want]
    assert b.home.misconducts == [0.0, 0.0] and b.home.lamp_gap[0] == pytest.approx(LAMP_GAP_S - 1.0)


def test_the_blink_sends_twice_per_second_at_most(board):
    b, e = board
    b.add_penalty("home", 10, 7)
    b.add_penalty("home", 2, 9)                       # a minor in its last minute: its row changes every second too
    b.edit_misconduct("home", 0, remaining=10)
    b.edit_penalty("home", slot=0, remaining=30)
    t = start(b)
    t, seq = frames(b, e, t, 10)
    sent = changes(seq)
    per_second = {}
    for tt, _ in sent[1:]:                            # (the first is the start's frame)
        per_second[int(tt - 1e-9)] = per_second.get(int(tt - 1e-9), 0) + 1
    assert max(per_second.values()) == 2            # the lit step is the step the row changes: one send, + one dark
    assert len(sent) == 21                            # start, then 10 dark halves and 10 row changes (lit, then expired)


def test_a_stopped_clock_keeps_the_lamp_lit_in_the_blink_time(board):
    b, e = board
    b.add_penalty("home", 10, 7)
    b.edit_misconduct("home", 0, remaining=8)
    t = start(b)
    t, _ = frames(b, e, t, 0.6)                       # in the dark half of a second
    assert e._pen_frames()[0] == g()
    b.clock.stop(now=t)
    b.tick(now=t)
    assert e._pen_frames()[0] == g(l1=True)
    r = b.snapshot(now=t)["home"]["misconduct_rows"][0]
    assert r["blink"] and r["lit"] and r["lamp"]


def test_the_engine_sends_the_blink_on_the_xd_line(monkeypatch):
    """Through Engine.step with its own clock reads: in the blink time the XD line gets two g/h pairs per second."""
    from stadionuhr import state as state_mod

    class Clock:
        t = 1000.0

        def monotonic(self):
            return self.t

        sleep = staticmethod(lambda s: None)
        time = staticmethod(lambda: 0.0)

    ft = Clock()
    monkeypatch.setattr(state_mod, "time", ft)
    monkeypatch.setattr(engine_mod, "time", ft)
    xp, xd = MockTransport(), MockTransport()
    b = Scoreboard()
    b.begin_game()
    e = Engine(xp, b, auto_send=True, extra_lines={"xd": xd})
    try:
        b.add_penalty("home", 10, 7)
        b.edit_misconduct("home", 0, remaining=12)
        b.start_clock()
        e.step()
        for _ in range(int(14 / STEP)):
            ft.t += STEP
            e.step()
        deadline = __import__("time").time() + 2
        while __import__("time").time() < deadline and len([f for f in xd.sent if f[:1] == b"g"]) < 22:
            __import__("time").sleep(0.02)
        home = [f for f in xd.sent if f[:1] == b"g"]
        # lit at 0 s, again once per second while it runs (#318) at 1 s and 2 s (the first lit half of the blink)
        assert home[:3] == [g(l1=True)] * 3
        assert home[3:] == [g(), g(l1=True)] * 9 + [g()]     # 10 dark halves, 9 lit ones, then dark (expired)
    finally:
        e.close()


# ---- 4. the third 10 -------------------------------------------------------------------------------------------------

def three_tens(b):
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
    b.edit_misconduct("home", 0, remaining=5)         # #1 on lamp 1 ends at game time 5
    assert [b.home.mis_meta[i]["number"] for i in range(2)] == [1, 2]
    assert [q.number for q in b.home.queue] == [3]


def test_a_third_10_counts_from_its_own_start_and_takes_the_lamp_after_a_10_s_gap(board):
    b, e = board
    three_tens(b)
    t = start(b)
    t, seq = frames(b, e, t, 20)
    sent = changes(seq)
    assert [(round(tt, 2), f) for tt, f in sent] == [
        (0.05, g(l1=True, l2=True)),
        (0.5, g(l2=True)), (1.0, g(l1=True, l2=True)),      # #1 blinks from its start (5 s left)
        (1.5, g(l2=True)), (2.0, g(l1=True, l2=True)),
        (2.5, g(l2=True)), (3.0, g(l1=True, l2=True)),
        (3.5, g(l2=True)), (4.0, g(l1=True, l2=True)),
        (4.5, g(l2=True)),                                   # dark half, #1 expires at 5: lamp 1 stays dark 10 s
        (15.0, g(l1=True, l2=True)),                         # then #3 takes lamp 1
    ]
    assert [b.home.mis_meta[i]["number"] for i in range(2)] == [3, 2]
    assert b.home.misconducts[0] == pytest.approx(600 - 20, abs=0.01)    # it counted from its own start
    assert b.home.queue == [] and b.home.lamp_gap == [0.0, 0.0]
    s = b.snapshot()["home"]
    assert s["misconduct_rows"][0]["number"] == 3 and s["misconduct_rows"][0]["lit"]
    assert b._replay_matches()


def test_the_gap_shows_in_the_snapshot_and_the_third_waits_for_a_lamp_meanwhile(board):
    b, e = board
    three_tens(b)
    t = start(b)
    t, _ = frames(b, e, t, 8)
    s = b.snapshot()["home"]
    assert s["misconduct_rows"][0]["remaining"] == 0 and s["misconduct_rows"][0]["gap"] == pytest.approx(7.0)
    q = s["queued_penalties"]
    assert len(q) == 1 and q[0]["misconduct"] and not q[0]["waiting"] and q[0]["number"] == 3   # counts, no lamp
    b.add_penalty("home", 10, 4)                      # a new 10 in the gap: no lamp either
    assert [p.number for p in b.home.queue] == [3, 4] and b.home.misconducts[0] == 0
    t, _ = frames(b, e, t, 7)
    assert [b.home.mis_meta[i]["number"] for i in range(2)] == [3, 2]    # the one that began first
    assert [p.number for p in b.home.queue] == [4]


def test_a_third_that_expires_while_it_waits_for_a_lamp_simply_ends(board):
    b, e = board
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
    pid = b.home.queue[0].pid
    b.edit_penalty("home", pid=pid, remaining=4)      # #3 in the reserve, 4 s left
    t = start(b)
    t, seq = frames(b, e, t, 6)
    assert changes(seq) == [(STEP, g(l1=True, l2=True))]  # the board never shows it
    assert b.home.queue == [] and [b.home.mis_meta[i]["number"] for i in range(2)] == [1, 2]
    assert b.home.lamp_gap == [0.0, 0.0]              # no expiry on a lamp, no gap


def test_a_third_that_expires_in_the_gap_leaves_the_lamp_dark(board):
    b, e = board
    three_tens(b)
    b.edit_penalty("home", pid=b.home.queue[0].pid, remaining=9)     # #3 ends at 9, in lamp 1's gap (5 to 15)
    t = start(b)
    t, seq = frames(b, e, t, 20)
    sent = changes(seq)
    assert sent[-1] == (pytest.approx(4.5), g(l2=True))
    assert b.home.queue == [] and b.home.misconducts[0] == 0 and b.home.lamp_gap == [0.0, 0.0]


def test_a_hand_release_has_no_gap(board):
    b, e = board
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
    b.clear_misconduct("home", 0)
    assert [b.home.mis_meta[i]["number"] for i in range(2)] == [3, 2] and b.home.lamp_gap == [0.0, 0.0]


def test_the_lamp_switch_off_clears_the_gap(board):
    b, e = board
    three_tens(b)
    t = start(b)
    t, _ = frames(b, e, t, 6)
    assert b.home.lamp_gap[0] > 0
    b.set_ten_min_lamp("home", False)
    assert b.home.lamp_gap == [0.0, 0.0]
    assert [b.home.mis_meta[i]["number"] for i in range(2)] == [3, None]


def test_a_clock_set_back_into_the_gap_replays_it(board):
    b, e = board
    three_tens(b)
    t = start(b)
    t, _ = frames(b, e, t, 20)
    b.clock.stop(now=t)
    b.tick(now=t)
    b.set_clock_display(8)                            # back to game time 8: lamp 1 dark, #3 in the reserve
    assert b.home.misconducts[0] == 0 and b.home.lamp_gap[0] == pytest.approx(7.0)
    assert [q.number for q in b.home.queue] == [3]
    assert b._replay_matches()


# ---- 4b. lamp holders are sticky (verifier of PR #265) ----------------------------------------------------------------

def nums(b):
    return [b.home.mis_meta[i]["number"] for i in range(2)], [q.number for q in b.home.queue if q.ten]


def test_rule_a_takes_only_its_own_lamp_the_other_holder_keeps_its_blinking_lamp(board):
    b, e = board
    b.add_penalty("home", 10, 1)
    b.add_penalty("home", 10, 2)
    b.edit_misconduct("home", 1, remaining=20)        # #2 on lamp 2 ends at game time 20
    t = start(b)
    t, _ = frames(b, e, t, 5)
    b.add_penalty("home", 10, 3)                      # #3 counts in the reserve list from game time 5
    t, _ = frames(b, e, t, 6.2)
    assert b.home.misconducts[1] == pytest.approx(8.8) and b.home.lamp_blinks(1)
    assert nums(b) == ([1, 2], [3])
    b.add_penalty("home", 2, 3)                       # a minor of #3 on row 1: rule a gives #3 lamp 1
    assert b.home.penalties[0].number == 3
    assert nums(b) == ([3, 2], [1])                   # #1 is displaced to the reserve, #2 keeps lamp 2
    assert b.home.misconducts[1] == pytest.approx(8.8) and b.home.lamp_blinks(1)
    assert b._replay_matches()


def test_a_rule_a_10_keeps_its_lamp_when_its_minor_ends(board):
    b, e = board
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)                  # #1, #2 on the lamps, #3 in the reserve (all from game time 0)
    t = start(b)
    t, _ = frames(b, e, t, 5)
    b.add_penalty("home", 10, 4)                      # #4 from game time 5: ranks behind #1, #2 and #3
    t, _ = frames(b, e, t, 1)                         # (begun: a minor now is a new call, not one its 10 waits for)
    b.add_penalty("home", 2, 4)                       # rule a: lamp 1 for #4
    assert nums(b) == ([4, 2], [1, 3])
    t, _ = frames(b, e, t, 125)                       # the minor of #4 ends on a plain tick
    assert not b.home.penalties[0].active
    assert nums(b) == ([4, 2], [1, 3])                # #4 keeps lamp 1; the higher-ranked #1 does not take it
    assert b._replay_matches()


def test_at_the_gap_end_the_third_takes_the_lamp_that_freed_despite_a_waiting_2_plus_10(board):
    b, e = board
    three_tens(b)                                     # #1 on lamp 1 ends at 5, #2 on lamp 2, #3 in the reserve
    b.add_penalty("home", 2, 6)                       # row 1: #6
    b.add_penalty("home", 2, 5, misconduct=True)      # row 2: #5, whose 10 waits and needs lamp 2
    assert [p.number for p in b.home.penalties] == [6, 5]
    t = start(b)
    t, _ = frames(b, e, t, 8)
    assert nums(b)[0] == [None, 2] and b.home.lamp_gap[0] > 0
    t, _ = frames(b, e, t, 8)                         # the gap of lamp 1 ends at 15
    assert nums(b)[0] == [3, 2]                       # #2 stays on lamp 2, #3 takes lamp 1
    assert b.home.lamp(0) and b.home.lamp(1)
    assert b._replay_matches()


def test_a_10_typed_onto_a_lamp_in_its_gap_takes_that_lamp_now(board):
    b, e = board
    three_tens(b)
    t = start(b)
    t, _ = frames(b, e, t, 7)
    assert b.home.lamp_gap[0] > 0 and nums(b) == ([None, 2], [3])
    b.edit_misconduct("home", 0, remaining=300, number=9, set_number=True)
    assert b.home.lamp_gap == [0.0, 0.0]
    assert nums(b) == ([9, 2], [3])                   # the typed 10 holds lamp 1, #3 stays in the reserve
    assert e._pen_frames()[0] == g(l1=True, l2=True)
    t, _ = frames(b, e, t, 3)
    assert nums(b) == ([9, 2], [3])
    assert b._replay_matches()


# ---- 5. save and resume ----------------------------------------------------------------------------------------------

def test_resume_in_the_gap_keeps_it(board):
    b, e = board
    three_tens(b)
    t = start(b)
    t, _ = frames(b, e, t, 8)
    b.clock.stop(now=t)
    b.tick(now=t)
    d = json.loads(json.dumps(b.export_state()))      # game.json
    assert d["home"]["lamp_gap"][0] == pytest.approx(7.0) and d["home"]["lamp_gap"][1] == 0
    b2 = Scoreboard()
    b2.import_state(d)
    assert b2.home.lamp_gap[0] == pytest.approx(7.0) and b2.home.misconducts[0] == 0
    assert [q.number for q in b2.home.queue] == [3]
    e2 = Engine(MockTransport(), b2)
    try:
        assert e2._pen_frames()[0] == g(l2=True)
        t2 = start(b2, 50.0)
        t2, seq = frames(b2, e2, t2, 8)
        assert changes(seq) == [(pytest.approx(50.05), g(l2=True)), (pytest.approx(57.0), g(l1=True, l2=True))]
        assert [b2.home.mis_meta[i]["number"] for i in range(2)] == [3, 2]
    finally:
        e2.close()


def test_an_old_save_without_lamp_gap_loads_unchanged():
    b = Scoreboard()
    b.begin_game()
    for n in (1, 2, 3):
        b.add_penalty("home", 10, n)
    b.add_penalty("guest", 2, 17, misconduct=True)
    d = json.loads(json.dumps(b.export_state()))
    for side in ("home", "guest"):
        del d[side]["lamp_gap"]                       # the two-row format from before #249
    b2 = Scoreboard()
    b2.import_state(d)
    assert b2.home.lamp_gap == [0.0, 0.0] and b2.guest.lamp_gap == [0.0, 0.0]
    for side in ("home", "guest"):
        s1, s2 = b.snapshot()[side], b2.snapshot()[side]
        assert s1["misconduct_rows"] == s2["misconduct_rows"]
        assert [(q["number"], q["misconduct"], q["waiting"]) for q in s1["queued_penalties"]] == \
               [(q["number"], q["misconduct"], q["waiting"]) for q in s2["queued_penalties"]]
    assert b2.export_state()["home"]["lamp_gap"] == [0.0, 0.0]


@pytest.mark.parametrize("bad", [None, "x", 5, 3.5, True, {"a": 1}, [float("nan"), 3], [-4, 99], [True, 2]])
def test_a_broken_lamp_gap_in_a_save_is_clamped(bad):
    b = Scoreboard()
    b.begin_game()
    d = b.export_state()
    d["home"]["lamp_gap"] = bad
    b2 = Scoreboard()
    b2.import_state(d)
    assert all(0.0 <= x <= LAMP_GAP_S for x in b2.home.lamp_gap) and len(b2.home.lamp_gap) == 2


# ---- 6. the journal and the relay ------------------------------------------------------------------------------------

def test_a_third_10_goes_to_the_journal_and_the_relay_as_a_10(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5)
    attach(b, j)
    b.begin_game()
    for n in (4, 5, 6):
        b.add_penalty("guest", 10, n)
    wire = [f for f in (relay_entry(x) for x in j.since()) if f is not None]
    starts = [f for f in wire if f["type"] == "penalty.start"]
    assert [(f["body"]["number"], f["body"]["kind"], f["body"]["queued"]) for f in starts] == \
           [(4, "10", False), (5, "10", False), (6, "10", False)]
