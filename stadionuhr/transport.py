"""Serial line access: passive reading, optional transmitting, mock for development.

Frames are split on line idle time. At 9600 baud one byte takes about
1.04 ms, and the captured telegrams arrive as one burst, so a gap of a few
milliseconds reliably separates telegrams.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

log = logging.getLogger(__name__)

FrameCallback = Callable[[bytes, float], None]


class Transport:
    tx_enabled: bool = False
    loops_back: bool = False   # the transport reports its own sent frames as received (mock)

    def __init__(self) -> None:
        self._callbacks: list[FrameCallback] = []

    def on_frame(self, cb: FrameCallback) -> None:
        self._callbacks.append(cb)

    def _emit(self, data: bytes, t: float) -> None:
        for cb in self._callbacks:
            try:
                cb(data, t)
            except Exception:  # noqa: BLE001 - a bad consumer must not stop the reader
                log.exception("frame callback failed")

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def set_listen(self, on: bool) -> None: ...

    def send(self, data: bytes) -> None:
        raise NotImplementedError


class TxBlocked(PermissionError):
    """The line is held back ("Tafel nicht ansteuern", engine.board_mute): the telegram never reaches the board."""


class TxQueue:
    """One sender thread per line. Jobs (frames, spacing) leave strictly in submission order, so a telegram can
    never overtake an earlier one. A job with ``delay`` (later horn blasts) lets other jobs go first meanwhile.

    Every queued job ends exactly once (sent, failed, cancelled or dropped at stop): ``done`` is set and its
    ``on_done(job)`` runs; ``job["cancelled"]`` tells a job that never reached the line. A job refused at submit
    (queue stopping) comes back done and cancelled, without ``on_done``.

    ``blocked`` (engine: "Tafel nicht ansteuern"): checked right before each frame goes onto the line, the last gate of
    every telegram. A job it holds back before its first frame ends cancelled with a TxBlocked error; one held back in
    the middle ends with that error (its first frames are out)."""

    STOP_TIMEOUT_S = 5.0

    def __init__(self, transport: Transport, on_sent: Callable[[bytes], None],
                 on_error: Callable[[BaseException], None], name: str = "tx",
                 blocked: Callable[[], bool] | None = None):
        self.transport, self._on_sent, self._on_error, self._name = transport, on_sent, on_error, name
        self._blocked = blocked
        self._jobs: list[dict] = []
        self._cv = threading.Condition()
        self._thread: threading.Thread | None = None
        self._failing = False
        self._stopping = False
        self._abort = False   # stop() gave up waiting: the thread sends no further frame and releases the queue

    def submit(self, frames: list[bytes], spacing_s: float = 0.0, delay_s: float = 0.0,
               on_fail: Callable[[BaseException], None] | None = None,
               on_done: Callable[[dict], None] | None = None) -> dict:
        """``on_fail``: called with the send error of this job only (after the queue-wide ``on_error``).
        ``on_done``: called once when the queued job ended, from the sender thread (or from stop/cancel)."""
        job = {"frames": list(frames), "spacing": spacing_s, "due": time.monotonic() + delay_s,
               "done": threading.Event(), "error": None, "on_fail": on_fail, "on_done": on_done, "cancelled": False}
        with self._cv:
            if self._stopping:   # shutting down: nothing leaves any more
                job["error"] = RuntimeError(f"{self._name}: stopped")
                job["cancelled"] = True
                job["done"].set()
                return job
            self._jobs.append(job)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
                self._thread.start()
            self._cv.notify()
        return job

    def cancel(self, job: dict) -> bool:
        """Take a job out of the queue before it is sent. False when it is already on the line or done."""
        with self._cv:
            if job not in self._jobs:
                return False
            self._jobs.remove(job)
            self._drop(job, "cancelled")
        self._finished(job)
        return True

    def _drop(self, job: dict, why: str) -> None:   # under the lock
        job["cancelled"] = True
        job["error"] = RuntimeError(f"{self._name}: {why}")
        job["done"].set()

    @staticmethod
    def _finished(job: dict) -> None:
        if job["on_done"] is not None:
            try:
                job["on_done"](job)
            except Exception:  # a bad callback must not stop the sender
                log.exception("tx job callback failed")

    def stop(self, timeout_s: float | None = None) -> None:
        """Send what is already due, drop delayed jobs (later horn blasts), and wait for the thread (at most
        ``timeout_s``, default 5 s). If it does not finish in time, the rest of the queue is dropped and the thread
        sends no further frame (only one already on the wire completes), so nothing is written once this returned.
        Submitting is refused until the thread has exited, then works again (a new thread starts)."""
        timeout_s = self.STOP_TIMEOUT_S if timeout_s is None else timeout_s
        with self._cv:
            self._stopping = True
            now = time.monotonic()
            dropped = [j for j in self._jobs if j["due"] > now]
            for job in dropped:
                self._jobs.remove(job)
                self._drop(job, "stopped before the job was due")
            thread = self._thread
            self._cv.notify_all()
        for job in dropped:
            self._finished(job)
        if thread is not None:
            thread.join(timeout_s)
        with self._cv:
            if thread is None or not thread.is_alive():
                self._thread = None
                self._stopping = False
                return
            # still busy: drop what is left; the thread releases the queue when it exits
            self._abort = True
            dropped = list(self._jobs)
            self._jobs.clear()
            for job in dropped:
                self._drop(job, "stopped (shutdown timeout)")
            self._cv.notify_all()
        log.warning("%s: stop timed out after %.1f s, %d queued job(s) dropped", self._name, timeout_s, len(dropped))
        for job in dropped:
            self._finished(job)

    def _next(self) -> dict | None:
        with self._cv:
            while True:
                now = time.monotonic()
                job = next((j for j in self._jobs if j["due"] <= now), None)
                if job is not None:
                    self._jobs.remove(job)
                    if job["cancelled"]:   # never send a cancelled job
                        continue
                    return job
                if self._stopping or self._abort:
                    if self._abort:   # stop() gave up on this thread: release the queue for a new one
                        self._abort = self._stopping = False
                        if self._thread is threading.current_thread():
                            self._thread = None
                    return None
                self._cv.wait(min(j["due"] for j in self._jobs) - now if self._jobs else None)

    def _run(self) -> None:
        while True:
            job = self._next()
            if job is None:
                return
            try:
                for i, frame in enumerate(job["frames"]):
                    if i:
                        time.sleep(job["spacing"])
                    if self._abort:   # stop() returned: nothing more goes onto the line
                        raise RuntimeError(f"{self._name}: stopped (shutdown timeout)")
                    if self._blocked is not None and self._blocked():
                        job["error"] = TxBlocked(f"{self._name}: the board is not driven (Tafel nicht ansteuern)")
                        job["cancelled"] = i == 0
                        break
                    self.transport.send(frame)
                    self._on_sent(frame)
                else:
                    self._failing = False
            except Exception as e:  # the line must keep serving later jobs
                job["error"] = e
                if not self._abort:
                    if not self._failing:
                        log.exception("%s: send failed", self._name)
                    self._failing = True
                    self._on_error(e)
                    if job["on_fail"] is not None:
                        job["on_fail"](e)
            finally:
                job["done"].set()
                self._finished(job)


class SerialTransport(Transport):
    def __init__(self, port: str, baud: int = 9600, gap_ms: float = 4.0, tx_enabled: bool = False,
                 de_pin: int | None = None):
        """``de_pin``: optional GPIO driving a driver-enable pin (high = transmit), only for boards that switch it.
        The reader thread runs only while the line is passive (TX off: sniffing) or ``set_listen(True)``."""
        super().__init__()
        import serial  # imported lazily so the mock works without pyserial

        self.port_name = port
        self.gap = gap_ms / 1000.0
        self._ser = serial.Serial(port, baud, bytesize=8, parity="N", stopbits=1, timeout=0.001)
        self._byte_s = 10.0 / baud
        self._de = None
        if de_pin is not None:
            from gpiozero import DigitalOutputDevice  # only on the Pi

            self._de = DigitalOutputDevice(de_pin, initial_value=False)
        self._lock = threading.Lock()
        self._reader_lock = threading.Lock()
        self._started = self._listen = self._running = False
        self._thread: threading.Thread | None = None
        self._tx = tx_enabled

    @property
    def tx_enabled(self) -> bool:  # type: ignore[override]
        return self._tx

    @tx_enabled.setter
    def tx_enabled(self, on: bool) -> None:
        self._tx = bool(on)
        self._sync_reader()

    def set_listen(self, on: bool) -> None:
        self._listen = bool(on)
        self._sync_reader()

    def start(self) -> None:
        self._started = True
        self._sync_reader()

    def stop(self) -> None:
        self._started = False
        self._sync_reader()
        self._ser.close()

    def _sync_reader(self) -> None:
        with self._reader_lock:
            want = self._started and (self._listen or not self._tx)
            if want and not self._running:
                self._running = True
                self._thread = threading.Thread(target=self._read_loop, name="serial-reader", daemon=True)
                self._thread.start()
            elif not want and self._running:
                self._running = False
                if self._thread:
                    self._thread.join(timeout=1)
                self._thread = None

    def _read_loop(self) -> None:
        buf = bytearray()
        first = last = 0.0
        while self._running:
            chunk = self._ser.read(64)
            now = time.time()
            if chunk:
                if not buf:
                    first = now
                buf.extend(chunk)
                last = now
            elif buf and now - last >= self.gap:
                self._emit(bytes(buf), first)
                buf.clear()

    def send(self, data: bytes) -> None:
        if not self.tx_enabled:
            raise PermissionError("TX disabled. Start with --enable-tx after unplugging the original controller.")
        with self._lock:
            if self._de is not None:
                self._de.on()
                time.sleep(0.001)
            try:
                self._ser.write(data)
                self._ser.flush()
                if self._de is not None:
                    # flush() returns before the last byte has left the UART FIFO
                    # (only the FIFO is left, so at most ~70 ms; a long horn burst must not hold DE twice as long)
                    time.sleep(min(0.07, max(0.005, len(data) * self._byte_s * 1.5)))
            finally:
                if self._de is not None:
                    self._de.off()


class MockTransport(Transport):
    """Loops sent frames back as received frames. For UI and API development."""

    tx_enabled = True
    loops_back = True

    def __init__(self) -> None:
        super().__init__()
        self.sent: list[bytes] = []

    def send(self, data: bytes) -> None:
        self.sent.append(data)
        self._emit(data, time.time())
