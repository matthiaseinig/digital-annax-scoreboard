"""Display effects on the whole board: the four score digits (raw nibbles, so also the codes 0xA..0xE) and the XD 280
penalty digits and 10-min lamps (g/h telegrams).

Each effect is a list of steps (the telegrams of one picture, hold seconds), played in a loop. While an effect plays the
engine sends no automatic telegrams; the score and the penalties are sent again when it ends. Without an XD line the
penalty telegrams of a step are skipped.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from .protocol import encode_penalty_digits, encode_score_nibbles

BLANK = 0xF
EIGHT = 8

Out = tuple[str, bytes]               # (line, telegram)
Step = tuple[tuple[Out, ...], float]  # the telegrams of one picture, hold seconds
Cols = tuple                          # eight columns, left to right (see picture)

# Safety limits. The original controller sends roughly one telegram per
# second (each time telegram twice, 50 ms apart). Effects stay close to that
# rate and always end on their own, so a forgotten effect cannot run all night.
# MIN_HOLD_S is the hold per telegram sent: a picture that changes score and both penalty telegrams holds 3 x 0.25 s.
MIN_HOLD_S = 0.25
MAX_DURATION_S = 60.0

# The eight columns of a picture, left to right: home penalty tens and units (both rows), home score tens and units,
# guest score tens and units, guest penalty tens and units (both rows). Each holds a digit 0..9 or None (dark).
NCOLS = 8
SCORE_COLS = (2, 3, 4, 5)
HOME_COLS = (0, 1, 2, 3)
GUEST_COLS = (4, 5, 6, 7)


def score_only(nibbles: list[int]) -> tuple[Out, ...]:
    return (("xp", encode_score_nibbles(nibbles)),)


def picture(cols: Cols, home_lamps: bool = False, guest_lamps: bool = False) -> tuple[Out, ...]:
    """Score telegram plus the XD 280 g and h telegrams for eight columns; the 10-min lamps per side."""
    if len(cols) != NCOLS:
        raise ValueError("a picture has eight columns")
    nib = [BLANK if cols[i] is None else cols[i] for i in SCORE_COLS]
    return (("xp", encode_score_nibbles(nib)),
            ("xd", encode_penalty_digits("home", cols[0:2], cols[0:2], home_lamps, home_lamps)),
            ("xd", encode_penalty_digits("guest", cols[6:8], cols[6:8], guest_lamps, guest_lamps)))


def lit(on: tuple, value: int = EIGHT) -> Cols:
    """Columns listed in ``on`` show ``value``, the rest is dark."""
    return tuple(value if i in on else None for i in range(NCOLS))


ALL_ON = lit(range(NCOLS))
ALL_OFF = lit(())


def blink(on_s: float = 0.75, off_s: float = 0.75) -> list[Step]:
    """Score and penalty digits blink together."""
    return [(picture(ALL_ON), on_s), (picture(ALL_OFF), off_s)]


def board_blink(on_s: float = 0.75, off_s: float = 0.75) -> list[Step]:
    """Everything on the board blinks: all digits and both 10-min lamps."""
    return [(picture(ALL_ON, True, True), on_s), (picture(ALL_OFF), off_s)]


def pingpong(step_s: float = 0.75) -> list[Step]:
    """The home side (penalty rows, score, lamps) and the guest side light up in turn."""
    return [(picture(lit(HOME_COLS), home_lamps=True), step_s), (picture(lit(GUEST_COLS), guest_lamps=True), step_s)]


def celebrate(step_s: float = 0.5) -> list[Step]:
    """Goal party: a fast full-board flash, then the sides ping-pong, then the digits fill in from the outside."""
    flash = [(picture(ALL_ON, True, True), step_s), (picture(ALL_OFF), step_s)] * 2
    sides = [(picture(lit(HOME_COLS), True), step_s), (picture(lit(GUEST_COLS), guest_lamps=True), step_s)] * 2
    order = [(0, 7), (1, 6), (2, 5), (3, 4)]
    grow = [(picture(lit([c for pair in order[:n] for c in pair])), step_s) for n in range(1, 5)]
    return flash + sides + grow + [(picture(ALL_ON, True, True), step_s * 2)]


def countdown(step_s: float = 0.75) -> list[Step]:
    """All digits, penalty rows included, count 9..0, then the board flashes."""
    steps = [(picture(tuple([d] * NCOLS)), step_s) for d in range(9, -1, -1)]
    return steps + [(picture(ALL_ON, True, True), step_s), (picture(ALL_OFF), step_s)] * 2


def rows_wave(step_s: float = 0.5) -> list[Step]:
    """A column of 8s runs across all rows, penalty rows and score, left to right and back."""
    order = list(range(NCOLS)) + list(range(NCOLS - 2, 0, -1))
    return [(picture(lit((c,))), step_s) for c in order]


def wave(step_s: float = 0.25) -> list[Step]:
    """A single lit '8' running left to right and back across the four digits."""
    order = [0, 1, 2, 3, 2, 1]
    steps = []
    for pos in order:
        nib = [BLANK] * 4
        nib[pos] = EIGHT
        steps.append((score_only(nib), step_s))
    return steps


def fill(step_s: float = 0.25) -> list[Step]:
    """Digits light up one after another, then clear."""
    steps = []
    for n in range(5):
        steps.append((score_only([EIGHT if i < n else BLANK for i in range(4)]), step_s))
    return steps


def count(step_s: float = 0.3) -> list[Step]:
    """All digits count 0..9 together."""
    return [(score_only([d] * 4), step_s) for d in range(10)]


def nibble_sweep(step_s: float = 2.0) -> list[Step]:
    """Lab: show every nibble 0x0..0xF on all digits, to see what 0xA..0xE render as."""
    return [(score_only([n] * 4), step_s) for n in range(16)]


EFFECTS: dict[str, Callable[..., list[Step]]] = {
    "blink": blink,
    "board_blink": board_blink,
    "pingpong": pingpong,
    "celebrate": celebrate,
    "countdown": countdown,
    "rows_wave": rows_wave,
    "wave": wave,
    "fill": fill,
    "count": count,
    "nibble_sweep": nibble_sweep,
}


class EffectPlayer:
    def __init__(self, send: Callable[[bytes, str], None], on_end: Callable[[], None] | None = None):
        """``send(data, line)``; ``on_end``: called when an effect has ended or was stopped (the engine resends)."""
        self._send = send
        self._on_end = on_end
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.current: str | None = None
        self._deadline_s = MAX_DURATION_S
        self.error: str | None = None

    def play(self, name: str, loops: int = 0, speed: float = 1.0,
             max_duration_s: float = MAX_DURATION_S) -> threading.Event:
        """Play ``name`` (a running effect is stopped first). Returns this run's own stop flag: setting it ends this run
        within one hold without waiting (the engine's win Torjubel, issue #354), and never a later run."""
        if name not in EFFECTS:
            raise KeyError(name)
        speed = max(0.1, min(speed, 1.0))
        self._deadline_s = max(1.0, min(max_duration_s, MAX_DURATION_S))
        self.stop()
        steps = EFFECTS[name]()
        self._stop = stop = threading.Event()
        self.current, self.error = name, None
        self._thread = threading.Thread(target=self._run, args=(steps, loops, speed, stop), daemon=True)
        self._thread.start()
        return stop

    def _run(self, steps: list[Step], loops: int, speed: float, stop: threading.Event) -> None:
        n = 0
        deadline = time.monotonic() + self._deadline_s
        shown: dict[tuple[str, int], bytes] = {}   # the telegram last sent per line and header: unchanged ones are not repeated
        try:
            while not stop.is_set() and (loops == 0 or n < loops):
                shown.clear()                      # every picture is fully resent at least once per cycle
                for outs, hold in steps:
                    if stop.is_set() or time.monotonic() >= deadline:
                        return
                    due = [(line, data) for line, data in outs if shown.get((line, data[0])) != data]
                    for line, data in due:
                        self._send(data, line)
                        shown[(line, data[0])] = data
                    left = max(0.0, deadline - time.monotonic())   # never run past the duration cap
                    stop.wait(min(left, max(MIN_HOLD_S * max(1, len(due)), hold / speed)))
                n += 1
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
        finally:
            self.current = None
            if self._on_end:
                self._on_end()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)
        self.current = None
