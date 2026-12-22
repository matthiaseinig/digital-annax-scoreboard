"""#424: the horn pattern. One blast at the end of a break and after every regular period but the last; three blasts where
the game ends (the last regular period, the overtime, the sudden death goal, the shootout) and at every period end in a
mode with the shift horn. The board's "e" is one blast of its own length, so three blasts are the "f" stream of the manual
horn; the period-end sequence keeps its recorded order (e, stop, dark) when it carries the "e", and goes without it
(stop, dark) when the "f" stream follows. The automatic 2 s horn (#420), the 3 s warning, the timeout and the manual horn
are as before."""
import threading
import time

import pytest

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.state import Scoreboard
from stadionuhr.transport import Transport


def patterns(b):
    return [(e["pattern"], e["reason"]) for e in b.drain_events() if e["type"] == "horn"]


def run(b, start, seconds, step=0.5):
    t = start
    while t < start + seconds:
        t += step
        b.tick(now=t)
    return t


def play_period(b, t=0.0):
    """Start the clock and let the period run out (the intermission, if any, starts)."""
    b.clock.start(now=t)
    b._last_elapsed = b.clock.elapsed(t)
    return run(b, t, b.clock.period_length + 1)


# ---- state: which pattern sounds -------------------------------------------------------------------------------------
def test_ac1_one_blast_at_the_end_of_a_break():
    b = Scoreboard()
    b.intermission_s = 60
    t = play_period(b)
    b.drain_events()
    run(b, t, 61)
    assert patterns(b) == [("short", "intermission_end")]


@pytest.mark.parametrize("period", [1, 2])
def test_ac2_one_blast_after_the_first_and_second_period(period):
    b = Scoreboard()                                   # 3 x 20 min, no shift horn
    assert not b.horns.shift_enabled
    b.period = period
    play_period(b)
    assert patterns(b) == [("short", "period_end")]


def test_ac2_any_regular_period_but_the_last_is_one_blast():
    b = Scoreboard()
    b.periods = 4
    b.period = 3
    play_period(b)
    assert patterns(b) == [("short", "period_end")]


def test_ac2_a_manual_end_of_a_middle_period_is_one_blast():
    b = Scoreboard()
    b.end_period(now=0.0)
    assert patterns(b) == [("short", "period_end_manual")]


def test_ac3_three_blasts_after_the_last_regular_period():
    b = Scoreboard()
    b.period = 3
    play_period(b)
    assert patterns(b) == [("end", "period_end")] and b.phase == "final"


def test_ac3_a_one_period_game_ends_with_three_blasts():
    b = Scoreboard()
    b.periods = 1
    play_period(b)
    assert patterns(b) == [("end", "period_end")]


def test_ac3_a_manual_end_of_the_last_period_is_three_blasts():
    b = Scoreboard()
    b.period = b.periods
    b.end_period(now=0.0)
    assert patterns(b) == [("end", "period_end_manual")]


def test_ac4_overtime_sudden_death_goal_and_shootout_are_three_blasts():
    b = Scoreboard()
    b.period = b.periods
    b.end_period(now=0.0)
    b.drain_events()
    b.start_overtime()
    b.clock.start(now=0.0)
    b.goal("home")
    assert patterns(b) == [("end", "overtime_goal")]
    s = Scoreboard()
    s.period = s.periods
    s.end_period(now=0.0)
    s.drain_events()
    s.start_overtime(sudden_death=False)
    play_period(s)
    assert patterns(s) == [("end", "period_end")]                       # the overtime runs out
    c = Scoreboard()
    c.period = c.periods
    c.end_period(now=0.0)
    c.drain_events()
    c.start_shootout()
    c.finish_shootout("home")
    assert patterns(c) == [("end", "shootout_end")]


def test_ac5_a_mode_with_the_shift_horn_sounds_three_at_every_period_end_and_one_at_the_end_of_a_break():
    b = Scoreboard()
    b.horns.period_end = False                         # the shift horn alone wants the end horn
    b.horns.shift_enabled, b.horns.shift_interval_s = True, 10 ** 6    # no minute blast in between
    b.intermission_s = 30
    t = play_period(b)
    assert patterns(b) == [("end", "period_end")]
    run(b, t, 31)
    assert patterns(b) == [("short", "intermission_end")]


def test_ac5_the_end_horn_switch_off_keeps_every_period_end_silent():
    b = Scoreboard()
    b.horns.period_end = False
    play_period(b)
    assert patterns(b) == []


# ---- engine: what goes on the line ------------------------------------------------------------------------------------
class WireTransport(Transport):
    """Records (data, start, end) per frame."""
    tx_enabled = True

    def __init__(self):
        super().__init__()
        self.log: list[tuple[bytes, float, float]] = []
        self._lock = threading.Lock()

    def send(self, data):
        with self._lock:
            t0 = time.monotonic()
            time.sleep(len(data) * protocol.BYTE_S)
            self.log.append((data, t0, time.monotonic()))


def blasts(t):
    """The horn blasts as runs of "f" frames (a blast leaves in pieces)."""
    out: list[list[float]] = []
    for d, s, e in t.log:
        if d[:1] != b"f":
            continue
        if out and s - out[-1][1] < 0.02:
            out[-1][1] = e
        else:
            out.append([s, e])
    return out


def wait_for(cond, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not cond():
        time.sleep(0.01)
    return cond()


@pytest.fixture
def quick_horn(monkeypatch):
    monkeypatch.setattr(Engine, "HORN_PATTERNS", {"short": [(0.05, 0.0)], "long": [(0.1, 0.0)], "end": [(0.05, 0.1)] * 3})
    monkeypatch.setattr(Engine, "HORN_PAUSE_S", 0.1)


def end_the_period(b, e):
    """The running clock reaches the end of the period."""
    b.set_clock_display(b.clock.period_length - 0.1)
    b.start_clock()
    e.step()
    time.sleep(0.15)
    e.step()


def frames(t):
    return [d for d, _, _ in t.log]


def settle(t, n_blasts):
    assert wait_for(lambda: len(blasts(t)) >= n_blasts)
    time.sleep(0.3)         # nothing else follows


def test_ac6_one_blast_at_a_period_end_is_the_boards_e_first_in_the_recorded_sequence(quick_horn):
    t, b = WireTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    end_the_period(b, e)
    seq = protocol.encode_period_end(1200, horn=True) if not b.tenths_last_minute else protocol.encode_period_end(0, horn=True)
    assert wait_for(lambda: seq[-1] in frames(t))
    time.sleep(0.3)
    sent = frames(t)
    i = sent.index(seq[0])
    assert sent[i:i + 3] == seq and sent.count(protocol.AUTO_HORN) == 1 and blasts(t) == []
    e.close()


def test_ac7_three_blasts_at_the_end_of_the_game_are_an_f_stream_behind_the_sequence_without_the_e(quick_horn):
    t, b = WireTransport(), Scoreboard()
    b.periods = 1
    e = Engine(t, b, auto_send=True)
    end_the_period(b, e)
    settle(t, 3)
    seq = protocol.encode_period_end(0 if b.tenths_last_minute else 1200, horn=False)
    sent = frames(t)
    assert protocol.AUTO_HORN not in sent and len(blasts(t)) == 3
    i = sent.index(seq[0])
    assert sent[i:i + 2] == seq, "stop, dark: the recorded order, behind no e"
    first_blast = min(s for d, s, _ in t.log if d[:1] == b"f")
    stop_end = next(en for d, s, en in t.log if d == seq[-1])
    assert first_blast >= stop_end - 1e-3, "the stream follows the sequence, never ahead of the stop telegram"
    assert all(0.08 <= blasts(t)[k + 1][0] - blasts(t)[k][1] for k in range(2))
    e.close()


def test_ac7_the_shift_horn_mode_gets_the_stream_at_a_middle_period_end_too(quick_horn):
    t, b = WireTransport(), Scoreboard()
    b.horns.shift_enabled, b.horns.shift_interval_s = True, 10 ** 6
    e = Engine(t, b, auto_send=True)
    end_the_period(b, e)
    settle(t, 3)
    assert protocol.AUTO_HORN not in frames(t) and len(blasts(t)) == 3
    e.close()


@pytest.mark.parametrize("how", ["sudden_death", "shootout"])
def test_ac8_the_other_ends_of_the_game_are_the_three_blast_stream_not_an_e(quick_horn, how):
    t, b = WireTransport(), Scoreboard()
    b.period = b.periods
    e = Engine(t, b, auto_send=True)
    b.end_period(now=0.0)
    e.step()
    settle(t, 3)
    t.log.clear()
    if how == "sudden_death":
        b.start_overtime()
        b.start_clock()
        e.step()
        b.goal("home")
        e.step()
    else:
        b.start_shootout()
        b.finish_shootout("home")
        e.step()
    settle(t, 3)
    assert protocol.AUTO_HORN not in frames(t) and len(blasts(t)) == 3
    e.close()


def test_ac8_a_manual_end_of_a_middle_period_and_the_end_of_a_break_are_the_boards_e(quick_horn):
    t, b = WireTransport(), Scoreboard()
    b.intermission_s = 1
    e = Engine(t, b, auto_send=True)
    b.end_period()
    e.step()
    assert wait_for(lambda: frames(t).count(protocol.AUTO_HORN) == 1)       # the manual end
    deadline = time.monotonic() + 3
    while frames(t).count(protocol.AUTO_HORN) < 2 and time.monotonic() < deadline:
        e.step()
        time.sleep(0.05)
    assert frames(t).count(protocol.AUTO_HORN) == 2 and blasts(t) == []     # the break ends with its e
    e.close()


def test_ac9_the_published_event_tells_the_devices_the_same_pattern():
    t, b = WireTransport(), Scoreboard()
    b.intermission_s = 0
    e = Engine(t, b, auto_send=False)
    seen: list = []
    e.add_listener(lambda ev: seen.append(ev) if ev.get("type") == "horn" else None)
    b.period = 1
    b.end_period(now=0.0)
    e.step()
    b.period = b.periods
    b._end_horned = False
    b.end_period(now=0.0)
    e.step()
    assert [(h["pattern"], h["reason"]) for h in seen] == [("short", "period_end_manual"), ("end", "period_end_manual")]
    e.close()
