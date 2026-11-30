"""Horn blast spacing on the real wire, send(wait=True) timeouts and TxQueue shutdown."""
import threading
import time
import typing

import pytest

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.state import Scoreboard
from stadionuhr.transport import Transport, TxQueue


class WireTransport(Transport):
    """Holds the line for the wire time of every byte (9600 baud) and records (kind, start, end) per frame."""
    tx_enabled = True

    def __init__(self, extra_s=0.0):
        super().__init__()
        self.log: list[tuple[bytes, float, float]] = []
        self.extra_s = extra_s
        self._lock = threading.Lock()

    def send(self, data):
        with self._lock:
            t0 = time.monotonic()
            time.sleep(len(data) * protocol.BYTE_S + self.extra_s)
            self.log.append((data, t0, time.monotonic()))


def blasts(t):
    return [(s, e) for d, s, e in t.log if d[:1] == b"f"]


def pauses(bl):
    return [round(bl[i + 1][0] - bl[i][1], 3) for i in range(len(bl) - 1)]


def wait_for(cond, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not cond():
        time.sleep(0.01)
    return cond()


def manual_horn(e, b, pattern):
    with b.lock:
        b.horn(pattern, "manual")
    e.step()


# ---- item 7: horn pauses measured from the real end of the previous blast ---------------------------------
def test_end_horn_pauses_hold_with_a_lab_burst_and_time_frames_queued_ahead():
    t, b = WireTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    e.send(b"x" * 400, wait=False)                     # lab burst ahead: about 0.42 s on the wire
    for s in (300, 301, 302):                          # time telegrams queued ahead
        e._submit("xp", [protocol.encode_time(s)] * 2, 0.04)
    manual_horn(e, b, "end")
    for s in (303, 304):                               # and time telegrams while the horn sounds
        time.sleep(0.5)
        e._submit("xp", [protocol.encode_time(s)] * 2, 0.04)
    assert wait_for(lambda: len(blasts(t)) == 3, 8)
    p = pauses(blasts(t))
    assert all(x >= Engine.HORN_PAUSE_S for x in p), p
    assert all(x < Engine.HORN_PAUSE_S + 0.3 for x in p), p     # a pause, not a long gap
    assert [round(e_ - s, 1) for s, e_ in blasts(t)] == [0.9, 0.9, 0.9]
    e.close()


def test_two_horns_with_a_burst_ahead_keep_every_pause(monkeypatch):
    monkeypatch.setattr(Engine, "HORN_PATTERNS", {"short": [(0.2, 0.0)], "long": [(0.3, 0.0)],
                                                  "end": [(0.2, 0.35)] * 3})
    t, b = WireTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    e.send(b"x" * 600, wait=False)                     # about 0.62 s ahead: the old schedule merged the blasts
    manual_horn(e, b, "long")
    manual_horn(e, b, "end")
    e.send(b"y" * 200, wait=False)                     # another burst queued behind the horn
    assert wait_for(lambda: len(blasts(t)) == 4, 8)
    p = pauses(blasts(t))
    assert all(x >= Engine.HORN_PAUSE_S for x in p), p
    e.close()


def test_frames_still_go_out_in_the_pauses(monkeypatch):
    monkeypatch.setattr(Engine, "HORN_PATTERNS", {"short": [(0.2, 0.0)], "end": [(0.3, 0.35)] * 3})
    t, b = WireTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    manual_horn(e, b, "end")
    assert wait_for(lambda: len(blasts(t)) == 1, 2)
    time.sleep(0.32)                                     # first blast over, inside the pause
    queued = time.monotonic()
    e._submit("xp", [protocol.encode_time(5)])
    assert wait_for(lambda: len(blasts(t)) == 3, 4)
    sent = next(s for d, s, _ in t.log if d[:1] == b"a" and s >= queued)
    assert sent < blasts(t)[1][0] and sent - queued < 0.1
    e.close()


def test_horn_after_close_does_not_hang_the_chain():
    t, b = WireTransport(), Scoreboard()
    e = Engine(t, b, auto_send=True)
    manual_horn(e, b, "end")
    assert wait_for(lambda: len(blasts(t)) == 1, 2)
    e.close()                                            # later blasts are dropped
    n = len(blasts(t))
    manual_horn(e, b, "short")                          # the chain is free again, the next horn sounds
    assert wait_for(lambda: len(blasts(t)) == n + 1, 3)
    e.close()


# ---- item 8: a timed-out send(wait=True) is cancelled, never sent late -----------------------------------
def test_send_wait_timeout_cancels_the_job():
    t = WireTransport(extra_s=0.4)
    e = Engine(t, Scoreboard(), auto_send=True)
    e.send(b"A", wait=False)                             # holds the line for 0.4 s
    e.send_timeout_s = 0.05
    with pytest.raises(TimeoutError):
        e.send(b"B")
    time.sleep(0.8)
    assert [d for d, *_ in t.log] == [b"A"]              # B was not sent late
    e.send_timeout_s = 2
    e.send(b"C")                                         # the line keeps working
    assert [d for d, *_ in t.log] == [b"A", b"C"]
    e.close()


def test_tx_queue_skips_cancelled_jobs():
    t = WireTransport(extra_s=0.2)
    q = TxQueue(t, lambda d: None, lambda e: None, "tx-test")
    q.submit([b"1"])
    job = q.submit([b"2"])
    assert q.cancel(job) is True and job["done"].is_set() and job["error"] is not None
    q.submit([b"3"])
    assert wait_for(lambda: len(t.log) == 2, 2)
    time.sleep(0.3)
    assert [d for d, *_ in t.log] == [b"1", b"3"]
    assert q.cancel(job) is False
    q.stop()


# ---- item 9: TxQueue.stop waits for due jobs, bounded, and never writes after it returned ------------------
def test_stop_sends_every_due_job_before_returning():
    t = WireTransport(extra_s=0.25)
    q = TxQueue(t, lambda d: None, lambda e: None, "tx-test")
    jobs = [q.submit([bytes([65 + i])]) for i in range(10)]   # 2.5 s of due work (the old stop gave up at 2 s)
    q.stop()
    returned = len(t.log)
    time.sleep(0.4)
    assert returned == 10 and len(t.log) == 10
    assert all(j["done"].is_set() and j["error"] is None for j in jobs)


def test_stop_is_bounded_and_nothing_starts_after_it_returned():
    t = WireTransport(extra_s=0.5)
    q = TxQueue(t, lambda d: None, lambda e: None, "tx-test")
    jobs = [q.submit([b"x", b"y"]) for _ in range(6)]
    t0 = time.monotonic()
    q.stop(timeout_s=0.2)                                # gives up inside the first frame of the first job
    stopped_at = time.monotonic()
    assert stopped_at - t0 < 0.45
    late = q.submit([b"late"])                           # the old thread is still finishing its frame: refused
    assert late["done"].is_set() and late["error"] is not None
    time.sleep(1.2)
    assert all(start < stopped_at for _, start, _ in t.log), (stopped_at, t.log)
    assert all(j["done"].is_set() for j in jobs)
    assert b"late" not in [d for d, *_ in t.log]
    assert q._thread is None                             # the old thread exited and released the queue
    again = q.submit([b"again"])                         # submitting works again afterwards
    assert again["done"].wait(2) and again["error"] is None
    q.stop()


# ---- a line that switches a driver-enable pin -------------------------------------------------------------------
class FifoSerial:
    """pyserial stand-in with a UART FIFO: write() queues the bytes, which leave one by one at BYTE_S each; flush()
    returns only when the FIFO is empty (tcdrain). Records the wire time (first byte starts, last byte ends) of every
    write."""

    def __init__(self, *a, **kw):
        self.wire: list[tuple[bytes, float, float]] = []
        self._fifo_end = 0.0

    def write(self, data):
        start = max(time.monotonic(), self._fifo_end)
        self._fifo_end = start + len(data) * protocol.BYTE_S
        self.wire.append((data[:1], start, self._fifo_end))

    def flush(self):
        left = self._fifo_end - time.monotonic()
        if left > 0:
            time.sleep(left)

    def read(self, n):
        threading.Event().wait(0.001)
        return b""

    def close(self):
        pass


class DePin:
    """gpiozero.DigitalOutputDevice stand-in: records every switch of DE."""
    instances: typing.ClassVar[list] = []

    def __init__(self, pin, initial_value=False):
        self.value = initial_value
        self.events: list[tuple[bool, float]] = []
        DePin.instances.append(self)

    def on(self):
        self.value = True
        self.events.append((True, time.monotonic()))

    def off(self):
        self.value = False
        self.events.append((False, time.monotonic()))

    def on_during(self, start, end):
        """DE was on for the whole of [start, end]."""
        state = False
        for on, t in self.events:
            if t > start:
                break
            state = on
        return state and all(on for on, t in self.events if start < t <= end)


@pytest.fixture
def de_line(monkeypatch):
    import sys
    import types
    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=FifoSerial))
    monkeypatch.setitem(sys.modules, "gpiozero", types.SimpleNamespace(DigitalOutputDevice=DePin))
    from stadionuhr.transport import SerialTransport
    DePin.instances.clear()
    t = SerialTransport("/dev/fake", tx_enabled=True, de_pin=17)
    yield t, DePin.instances[0]
    t.stop()


def test_de_a_telegram_after_a_horn_chunk_keeps_de_until_its_own_last_byte(de_line):
    """Design decision: every frame raises DE, sleeps the drain time after the flush and drops DE.
    A telegram right behind a held-horn chunk is still driven onto the bus until its last byte has left the UART.
    (Between two horn chunks DE drops briefly: short gaps in a held horn on boards with a DE pin, docs/SPEC.md 4.5.)"""
    t, de = de_line
    t.send(protocol.encode_horn(0.05))
    t.send(b"a1234\x03")                              # a time telegram right behind the horn chunk
    assert [kind for kind, *_ in t._ser.wire] == [b"f", b"a"]
    for kind, start, end in t._ser.wire:
        assert de.on_during(start, end), (kind, start, end, de.events)
    assert de.value is False                           # released after the telegram
    assert de.events[-1][1] >= t._ser.wire[-1][2]      # not before its last byte had left
    assert [on for on, _ in de.events] == [True, False, True, False]
