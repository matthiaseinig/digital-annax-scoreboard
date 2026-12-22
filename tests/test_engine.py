"""Engine transmit behaviour: TX ordering, period end, refresh, retries, autosave, robustness."""
import asyncio
import contextlib
import math
import threading
import time

import pytest

from stadionuhr import engine as engine_mod
from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport, Transport


class LineTransport(Transport):
    """Like SerialTransport: one lock, held while the bytes are on the wire (at least ``min_s``)."""
    tx_enabled = True

    def __init__(self, min_s=0.015):
        super().__init__()
        self.frames: list[bytes] = []
        self.min_s = min_s
        self._lock = threading.Lock()

    def send(self, data):
        with self._lock:
            time.sleep(max(self.min_s, len(data) * protocol.BYTE_S))
            self.frames.append(data)


def wait_for(cond, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not cond():
        time.sleep(0.01)
    return cond()


def time_frames(frames):
    return [f for f in frames if f[:1] == b"a"]


def test_stop_is_never_overtaken_by_the_repeat_of_a_running_telegram():
    for _ in range(3):
        t, b = LineTransport(), Scoreboard()
        e = Engine(t, b, auto_send=True)
        b.set_clock_display(300)
        b.start_clock()
        e.step()                      # first running telegram (once)
        b.set_clock_display(301)
        e.step()                      # running follows running: twice, 40 ms apart
        b.stop_clock()
        e.step()                      # stop telegram
        time.sleep(0.4)
        last = time_frames(t.frames)[-1]
        assert last.endswith(b"002\x03"), last


def test_score_send_does_not_block_while_the_horn_holds_the_line():
    t, b = LineTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    e.step()
    with b.lock:
        b.horn("long", "manual")
    e.step()
    time.sleep(0.05)
    t0 = time.monotonic()
    e.send_score()
    assert time.monotonic() - t0 < 0.1


@pytest.mark.parametrize("last_minute", [False, True])
def test_period_end_without_horn_sends_no_e(last_minute):
    t, b = MockTransport(), Scoreboard()
    b.tenths_last_minute = last_minute   # off: the captured XP 280 sequence (20:00); on (#259 default): 0:00
    b.horns.period_end = False
    e = Engine(t, b, auto_send=True)
    b.set_clock_display(1199.9)
    b.start_clock()
    e.step()
    time.sleep(0.15)
    e.step()
    end_shown = 0 if last_minute else 1200
    stop = protocol.encode_time_stopped(end_shown, 0)
    assert wait_for(lambda: stop in t.sent)
    time.sleep(0.1)
    assert b"e\x03" not in t.sent
    assert protocol.encode_time_stopped(end_shown, 1, dark=True) in t.sent
    e.close()


def test_period_end_with_horn_sends_exactly_one_e_before_the_stop():
    t, b = MockTransport(), Scoreboard()
    b.tenths_last_minute = False   # the captured XP 280 behaviour (#259: the last-minute display is switched off)
    e = Engine(t, b, auto_send=True)
    b.set_clock_display(1199.9)
    b.start_clock()
    e.step()
    time.sleep(0.15)
    for _ in range(5):
        e.step()
    stop = protocol.encode_time_stopped(1200, 0)
    assert wait_for(lambda: stop in t.sent)
    time.sleep(0.1)
    assert t.sent.count(b"e\x03") == 1 and t.sent.index(b"e\x03") < t.sent.index(stop)


def test_manual_period_end_before_any_running_frame_still_sounds_once():
    """Drittel beenden right after the start: the engine never sent a running frame, the state says period_end."""
    t, b = MockTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    b.start_clock()
    b.end_period()
    for _ in range(5):
        e.step()
    time.sleep(0.2)
    assert t.sent.count(b"e\x03") == 1


def test_manual_period_end_while_stopped_sounds_once():
    t, b = MockTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    e.step()
    b.end_period()
    for _ in range(5):
        e.step()
    time.sleep(0.2)
    assert t.sent.count(b"e\x03") == 1


def test_running_clock_after_timeout_is_shown_at_once():
    t, b = MockTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    b.set_clock_display(300)
    b.call_timeout("home")
    e.step()
    time.sleep(0.15)
    t.sent.clear()
    b.start_clock()
    e.step()
    assert wait_for(lambda: any(f[13:14] == b"1" for f in time_frames(t.sent)), 0.3)


def test_failed_send_is_retried():
    class Flaky(MockTransport):
        fail = 1

        def send(self, data):
            if self.fail:
                self.fail -= 1
                raise OSError("line gone")
            super().send(data)

    t, b = Flaky(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    e.retry_s = 0.0
    b.set_clock_display(300)
    e.step()                       # first frame (time) fails
    time.sleep(0.15)
    e.step()
    assert wait_for(lambda: protocol.encode_time_stopped(300, 0) in t.sent, 0.5)


def test_countdown_display_rounds_up():
    t, b = MockTransport(), Scoreboard()
    b.tenths_last_minute = False   # the captured XP 280 behaviour (#259: the last-minute display is switched off)
    e = Engine(t, b, auto_send=True)
    b.clock.count_down, b.clock.period_length = True, 3600
    b.set_clock_display(3600)
    b.start_clock()
    e.step()
    assert wait_for(lambda: time_frames(t.sent))
    assert time_frames(t.sent)[0][1:5] == b"6000"
    assert b.snapshot()["clock"]["display"] == "60:00"
    b.set_clock_display(0.5)
    e.step()
    assert wait_for(lambda: time_frames(t.sent)[-1][1:5] == b"?001")
    b.stop_clock()


def test_tx_of_a_transport_that_does_not_loop_back_is_recorded():
    class Silent(Transport):
        tx_enabled = True

        def __init__(self):
            super().__init__()
            self.sent = []

        def send(self, data):
            self.sent.append(data)

    e = Engine(Silent(), Scoreboard())
    e.send(b"x\x03")
    assert wait_for(lambda: any(r.get("dir") == "tx" for r in e.recent))


def run_loop(engine, seconds):
    async def main():
        task = asyncio.create_task(engine.run())
        await asyncio.sleep(seconds)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    asyncio.run(main())


def test_an_exception_in_step_does_not_stop_the_loop():
    b = Scoreboard()
    e = Engine(MockTransport(), b, auto_send=True)
    calls = {"n": 0}
    orig = b.tick

    def tick(now=None):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("boom")
        orig(now)

    b.tick = tick
    run_loop(e, 0.4)
    assert calls["n"] > 3


def test_autosave_runs_off_the_event_loop(tmp_path, monkeypatch):
    threads = []
    real = engine_mod.atomic_write_json

    def spy(path, obj):
        threads.append(threading.current_thread())
        real(path, obj)

    monkeypatch.setattr(engine_mod, "atomic_write_json", spy)
    b = Scoreboard()
    e = Engine(MockTransport(), b, autosave_path=tmp_path / "game.json")
    b.goal("home")
    loop_thread = []

    async def main():
        loop_thread.append(threading.current_thread())
        task = asyncio.create_task(e.run())
        await asyncio.sleep(0.3)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    asyncio.run(main())
    assert threads and all(th is not loop_thread[0] for th in threads)


def test_autosave_while_running_at_most_every_10_s(tmp_path):
    b = Scoreboard()
    e = Engine(MockTransport(), b, autosave_path=tmp_path / "game.json")
    b.goal("home")
    b.start_clock()
    assert e.autosave() is True
    time.sleep(0.05)
    b.tick()
    e._last_autosave -= 3
    assert e.autosave() is False      # only the clock moved
    e._last_autosave -= 8
    assert e.autosave() is True
    b.goal("guest")
    e._last_autosave -= 3
    assert e.autosave() is True       # a change is written at once (2 s minimum)
    b.stop_clock()


# ---- horn blasts, shutdown, send failures (engine fix lane) ------------------------------------

class TimedTransport(Transport):
    """Records (kind, start, end) of every send, with the wire time of the bytes."""
    tx_enabled = True

    def __init__(self, fail_horn=False):
        super().__init__()
        self.log: list[tuple[str, float, float]] = []
        self.fail_horn = fail_horn
        self._lock = threading.Lock()

    def send(self, data):
        with self._lock:
            t0 = time.monotonic()
            time.sleep(len(data) * protocol.BYTE_S)
            if self.fail_horn and data[:1] == b"f":
                raise OSError("line down")
            self.log.append((data[:1].decode("latin1"), t0, time.monotonic()))


def blasts(t):
    return [(s, e) for k, s, e in t.log if k == "f"]


def pauses(bl):
    return [bl[i + 1][0] - bl[i][1] for i in range(len(bl) - 1)]


def manual_horn(e, b, pattern):
    with b.lock:
        b.horn(pattern, "manual")
    e.step()


def test_end_horn_keeps_its_pauses():
    t, b = TimedTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    manual_horn(e, b, "end")
    assert wait_for(lambda: len(blasts(t)) == 3, 6)
    assert [round(e_ - s, 1) for s, e_ in blasts(t)] == [0.9, 0.9, 0.9]
    assert all(0.3 <= p <= 0.5 for p in pauses(blasts(t))), pauses(blasts(t))
    e.close()


def test_long_then_end_horn_do_not_merge(monkeypatch):
    monkeypatch.setattr(Engine, "HORN_PATTERNS", {"short": [(0.2, 0.0)], "long": [(0.3, 0.0)], "end": [(0.2, 0.1)] * 3})
    monkeypatch.setattr(Engine, "HORN_PAUSE_S", 0.1)
    t, b = TimedTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    manual_horn(e, b, "long")
    manual_horn(e, b, "end")
    assert wait_for(lambda: len(blasts(t)) == 4, 4)
    assert all(p >= 0.08 for p in pauses(blasts(t))), pauses(blasts(t))   # was ~0: one 4.2 s blast
    e.close()


def test_time_frame_queued_during_a_horn_goes_out_within_one_pause(monkeypatch):
    monkeypatch.setattr(Engine, "HORN_PATTERNS", {"short": [(0.4, 0.0)], "end": [(0.4, 0.2)] * 3})
    monkeypatch.setattr(Engine, "HORN_PAUSE_S", 0.2)
    t, b = TimedTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    e.step()
    assert wait_for(lambda: any(k == "a" for k, *_ in t.log))
    manual_horn(e, b, "end")
    time.sleep(0.1)                       # inside the first blast
    queued = time.monotonic()
    b.set_clock_display(300)
    e.step()
    assert wait_for(lambda: len(blasts(t)) == 3 and sum(k == "a" for k, *_ in t.log) >= 2, 4)
    sent_at = [s for k, s, _ in t.log if k == "a" and s > queued][0]
    assert sent_at < blasts(t)[1][0], "the time frame waited for the next blast"
    assert sent_at - queued < 0.4 + 0.2
    e.close()


def test_failed_horn_is_logged_once_and_not_resent(caplog):
    t, b = TimedTransport(fail_horn=True), Scoreboard()
    e = Engine(t, b, auto_send=True)
    e.retry_s = 0.0
    e.step()
    with caplog.at_level("ERROR", logger="stadionuhr.engine"):
        manual_horn(e, b, "end")
        time.sleep(2.5)
        for _ in range(5):
            e.step()
            time.sleep(0.05)
    assert sum("not repeated" in r.getMessage() for r in caplog.records) == 1
    assert not [1 for k, *_ in t.log if k == "f"]    # nothing got through, and nothing was retried later
    e.close()


def test_idle_line_stop_is_last_even_without_wire_time():
    """A line that sends instantly: a repeat queued as a delayed job would land behind the stop telegram."""
    for _ in range(3):
        t, b = MockTransport(), Scoreboard()
        e = Engine(t, b, auto_send=True)
        b.set_clock_display(300)
        b.start_clock()
        e.step()
        b.set_clock_display(301)
        e.step()
        b.stop_clock()
        e.step()
        time.sleep(0.3)
        assert time_frames(t.sent)[-1].endswith(b"002\x03"), time_frames(t.sent)[-1]
        e.close()


def test_first_intermission_frame_is_sent_after_the_period_end_sequence():
    t, b = MockTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    b.set_clock_display(1199.9)
    b.start_clock()
    e.step()
    time.sleep(0.15)
    e.step()
    brk = protocol.encode_time(b.intermission_s)
    assert wait_for(lambda: brk in t.sent, 1), [f.hex(" ") for f in t.sent]
    assert t.sent.index(brk) > t.sent.index(protocol.encode_period_end(1200, horn=True)[-1])
    e.close()


@pytest.mark.parametrize("last_minute", [False, True])
def test_final_buzzer_with_a_timeout_used_records_what_was_sent(last_minute):
    t, b = MockTransport(), Scoreboard()
    b.tenths_last_minute = last_minute   # off: the captured XP 280 sequence (20:00); on (#259 default): 0:00
    b.periods = 1
    b.home.timeouts_used = 1
    e = Engine(t, b, auto_send=True)
    b.set_clock_display(1199.9)
    b.start_clock()
    e.step()
    time.sleep(0.15)
    e.step()
    seq = protocol.encode_period_end(0 if last_minute else 1200, horn=False)   # the game ends: three blasts, "f", no "e" (#424)
    assert wait_for(lambda: seq[-1] in t.sent)
    assert b.phase == "final"
    assert e._last["time"] == seq[-1]           # not the marked frame that never went out
    assert e._last["time"] != e._time_frame()[0]
    i = t.sent.index(seq[0])
    for _ in range(3):
        e.step()
        time.sleep(0.06)
    assert t.sent[i:i + 2] == seq and not any(f[:1] == b"a" for f in t.sent[i + 2:])   # stop, dark; no time telegram behind them
    e.close()


def test_send_wait_raises_when_the_frame_does_not_leave():
    class Stuck(Transport):
        tx_enabled = True

        def send(self, data):
            time.sleep(0.4)

    e = Engine(Stuck(), Scoreboard(), auto_send=True)
    e.send_timeout_s = 0.05
    with pytest.raises(TimeoutError):
        e.send(b"a")
    e.close()


def test_tx_queue_stop_drops_delayed_jobs_and_joins():
    t, b = MockTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    job = e._submit("xp", [b"x"], delay_s=30)
    e.send(b"y")
    thread = e._tx["xp"]._thread
    e.close()
    assert job["done"].is_set() and isinstance(job["error"], RuntimeError)
    assert not thread.is_alive()
    assert t.sent == [b"y"]


class SteppedTime:
    """Stands in for the ``time`` module of state and engine: monotonic() moves on by ``per_call`` on every call (time
    passes between two reads inside one step), ``advance`` moves it between steps; time() is real (frame records)."""

    def __init__(self, start=1000.0, per_call=0.013):
        self.t, self.per_call = start, per_call

    def monotonic(self):
        self.t += self.per_call
        return self.t

    def advance(self, dt):
        self.t += dt

    sleep = staticmethod(time.sleep)
    time = staticmethod(time.time)


def test_xd_penalty_telegrams_change_in_the_same_step_as_the_clock_second(monkeypatch):
    """The XD rows show seconds in a penalty's last minute: they must change in the step in which the XP running time
    telegram shows the next clock second, never one step later (one tick and one clock read per step)."""
    from stadionuhr import state as state_mod
    ft = SteppedTime()
    monkeypatch.setattr(state_mod, "time", ft)
    monkeypatch.setattr(engine_mod, "time", ft)
    xp, xd = MockTransport(), MockTransport()
    b = Scoreboard()
    e = Engine(xp, b, auto_send=True, extra_lines={"xd": xd})
    try:
        b.start_clock()
        for _ in range(7):
            ft.advance(0.05)
            e.step()
        b.add_penalty("home", 1, 17)                       # 1:00: the XD row shows seconds from the start
        b.start_clock()                                    # the faceoff after the penalty (#355 stops the clock)
        for _ in range(9):
            ft.advance(0.031)
            e.step()
        b.add_penalty("guest", 1, 8)                       # added at another sub-second phase
        b.edit_penalty("home", 0, hold=False)              # (an equal pair is marked held by itself, #387: both rows on)
        b.edit_penalty("guest", 0, hold=False)
        b.start_clock()
        e.step()                                           # (its own XD change: the new row appears)
        both = mismatched = 0
        last = (e._last.get("time"), e._last.get("pen"))
        while b.home.penalties[0].active or b.guest.penalties[0].active:
            ft.advance(0.04)
            e.step()
            now = (e._last.get("time"), e._last.get("pen"))
            clock_moved, pen_moved = now[0] != last[0], now[1] != last[1]
            both += clock_moved and pen_moved
            mismatched += clock_moved != pen_moved
            last = now
        assert mismatched == 0 and both >= 59
    finally:
        e.close()


def test_published_state_shows_the_clock_and_penalties_of_the_same_tick(monkeypatch):
    """run() publishes the state with the clock at the step's instant, not at a later read: the panel shows the clock
    second and the penalty second (m:ss rounds up) of one game time, so they change together."""
    from stadionuhr import state as state_mod
    ft = SteppedTime(per_call=0.1)
    monkeypatch.setattr(state_mod, "time", ft)
    monkeypatch.setattr(engine_mod, "time", ft)
    b = Scoreboard()
    e = Engine(MockTransport(), b)
    seen = []
    e.add_listener(lambda ev: seen.append(ev["state"]) if ev.get("type") == "state" else None)
    b.start_clock()
    ft.advance(0.37)
    b.tick()
    b.add_penalty("home", 2, 17)

    async def main():
        task = asyncio.ensure_future(e.run())
        await asyncio.sleep(2.0)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    try:
        asyncio.run(main())
    finally:
        e.close()
    sums = {int(s["clock"]["display"][-2:]) + 60 * int(s["clock"]["display"][:2]) + math.ceil(s["home"]["penalties"][0]["remaining"])
            for s in seen if s["home"]["penalties"][0]["remaining"] > 0}
    assert len(seen) > 20 and sums == {120}


def test_state_of_an_http_request_shows_clock_and_penalty_of_one_instant(monkeypatch):
    """/api/state, the WebSocket connect and the action responses call state() between two steps: the penalty second
    must not lag the clock second (clock 0:34 with the penalty still on 1:27). state() never ticks the board from a
    request thread; it snapshots at the last tick's instant."""
    from stadionuhr import state as state_mod
    ft = SteppedTime(start=0.0, per_call=0.0)
    monkeypatch.setattr(state_mod, "time", ft)
    monkeypatch.setattr(engine_mod, "time", ft)
    b = Scoreboard()
    e = Engine(MockTransport(), b)
    try:
        b.add_penalty("home", 2, 4)
        b.start_clock()
        ft.t = 33.98
        b.tick()
        ft.t = 34.01
        v = b.version
        s = e.state()
        clock_s = int(s["clock"]["display"][-2:]) + 60 * int(s["clock"]["display"][:2])
        assert clock_s + math.ceil(s["home"]["penalties"][0]["remaining"]) == 120     # one instant: 0:33 + 1:27
        assert b.version == v and b.tick_at == 33.98                                 # no tick from the request
    finally:
        e.close()
