"""Display effects on the four score digits (raw nibbles, so also the codes 0xA..0xE).

Each effect is a list of (telegram, hold seconds) steps, played in a loop. While an effect plays the engine sends no
automatic telegrams; the score is sent again when it ends.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from .protocol import encode_score_nibbles

BLANK = 0xF
EIGHT = 8

Step = tuple[bytes, float]

# Safety limits. The original controller sends roughly one telegram per
# second (each time telegram twice, 50 ms apart). Effects stay close to that
# rate and always end on their own, so a forgotten effect cannot run all night.
MIN_HOLD_S = 0.25
MAX_DURATION_S = 60.0


def blink(on_s: float = 0.5, off_s: float = 0.5) -> list[Step]:
    return [(encode_score_nibbles([EIGHT] * 4), on_s), (encode_score_nibbles([BLANK] * 4), off_s)]


def wave(step_s: float = 0.25) -> list[Step]:
    """A single lit '8' running left to right and back across the four digits."""
    order = [0, 1, 2, 3, 2, 1]
    steps = []
    for pos in order:
        nib = [BLANK] * 4
        nib[pos] = EIGHT
        steps.append((encode_score_nibbles(nib), step_s))
    return steps


def fill(step_s: float = 0.25) -> list[Step]:
    """Digits light up one after another, then clear."""
    steps = []
    for n in range(5):
        steps.append((encode_score_nibbles([EIGHT if i < n else BLANK for i in range(4)]), step_s))
    return steps


def count(step_s: float = 0.3) -> list[Step]:
    """All digits count 0..9 together."""
    return [(encode_score_nibbles([d] * 4), step_s) for d in range(10)]


def nibble_sweep(step_s: float = 2.0) -> list[Step]:
    """Lab: show every nibble 0x0..0xF on all digits, to see what 0xA..0xE render as."""
    return [(encode_score_nibbles([n] * 4), step_s) for n in range(16)]


EFFECTS: dict[str, Callable[..., list[Step]]] = {
    "blink": blink,
    "wave": wave,
    "fill": fill,
    "count": count,
    "nibble_sweep": nibble_sweep,
}


class EffectPlayer:
    def __init__(self, send: Callable[[bytes], None]):
        self._send = send
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.current: str | None = None
        self._deadline_s = MAX_DURATION_S
        self.error: str | None = None

    def play(self, name: str, loops: int = 0, speed: float = 1.0,
             max_duration_s: float = MAX_DURATION_S) -> None:
        if name not in EFFECTS:
            raise KeyError(name)
        speed = max(0.1, min(speed, 1.0))
        self._deadline_s = max(1.0, min(max_duration_s, MAX_DURATION_S))
        self.stop()
        steps = EFFECTS[name]()
        self._stop.clear()
        self.current, self.error = name, None
        self._thread = threading.Thread(target=self._run, args=(steps, loops, speed), daemon=True)
        self._thread.start()

    def _run(self, steps: list[Step], loops: int, speed: float) -> None:
        n = 0
        deadline = time.monotonic() + self._deadline_s
        try:
            while not self._stop.is_set() and (loops == 0 or n < loops):
                for data, hold in steps:
                    if self._stop.is_set() or time.monotonic() >= deadline:
                        return
                    self._send(data)
                    self._stop.wait(max(MIN_HOLD_S, hold / speed))
                n += 1
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
        finally:
            self.current = None

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)
        self.current = None
