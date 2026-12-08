"""Gott-Modus (hidden admin mode, docs/SPEC.md 4.10): every digit of the board set freely, templates, animations.

The board can only show 0..9 or blank per digit (docs/PROTOCOL.md). A frame is one value per digit position plus the
lamps; it encodes to exactly four telegrams: "a" and "b" on the XP line, "g" and "h" on the XD line.

Digit positions (telegram byte in brackets, all confirmed by captures unless noted):

* clock ("a"): m10 [1], m1 [2], s10 [3], s1 [4]
* score ("b"): home h10 [2], h1 [3]; guest g10 [5] (the left guest digit, "?1?" for 1), g1 [6]; period [7]
* penalties (XD "g" home, "h" guest): row 1 [5][6], row 2 [9][10] -> hp1_10 hp1_1 hp2_10 hp2_1, gp1_10 ... gp2_1

Lamps: "clock" is the red lamp left of the clock (status digit of "a": 1 off, 2 on; lamp on uses the stop layout);
home_ten1/2, guest_ten1/2 are the two "10 Min" lamps per team ("=" at [1] and [2] of "g"/"h").
Not used: the 0xB0 "dark digit" (a hypothesis; blank is "?"), the XD bytes [3..4] and [7..8] (meaning unknown, maybe
player numbers), the timeout markers of "a" (what they light on the board is not known).

Rate: an animation shows at most 10 frames per second (MIN_FRAME_S). The engine sends a telegram only when its bytes
change, so a frame costs at most 27 bytes on the XP line (28 ms at 9600 baud) and 24 on the XD line: at most 270 and
240 bytes per second (28 % and 25 % of the 960 bytes per second the line carries).
"""

from __future__ import annotations

import json
import logging
import math
import random
import re
import secrets
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from . import protocol
from .config import atomic_write_json

log = logging.getLogger(__name__)

DIGIT_KEYS = ("m10", "m1", "s10", "s1", "h10", "h1", "g10", "g1", "period",
              "hp1_10", "hp1_1", "hp2_10", "hp2_1", "gp1_10", "gp1_1", "gp2_10", "gp2_1")
LAMP_KEYS = ("clock", "home_ten1", "home_ten2", "guest_ten1", "guest_ten2")
# The board as docs/SPEC.md 2.1 describes it (panel god.js draws the same): clock center top, "10 Min" lamps left and
# right top, penalty rows left and right (middle, bottom), score home / period / score guest center bottom.
# Left to right, top to bottom: clock, penalty row 1 (home, guest), row 2 home, score home, period, score guest, row 2 guest
READING_ORDER = ("m10", "m1", "s10", "s1", "hp1_10", "hp1_1", "gp1_10", "gp1_1",
                 "hp2_10", "hp2_1", "h10", "h1", "period", "g10", "g1", "gp2_10", "gp2_1")
# Clockwise around the "HEIM ANNAX GAST" label in the middle: clock, the guest rows, the bottom row right to left,
# the home rows back up (every digit sits on this ring)
BORDER_ORDER = ("m10", "m1", "s10", "s1", "gp1_10", "gp1_1", "gp2_1", "gp2_10", "g1", "g10", "period",
                "h1", "h10", "hp2_1", "hp2_10", "hp1_10", "hp1_1")
CHASE_LENGTH = 3

MIN_FRAME_S = 0.1          # at most 10 frames per second
MAX_FRAMES = 200
MAX_TEMPLATES = 50
NAME_MAX = 40
STORE_FILE = "god_templates.json"
STORE_MAX_BYTES = 64 * 1024


class GodError(ValueError):
    pass


class GodRefused(GodError):
    """God mode cannot start now. ``code``: clock, timeout, intermission, disco."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Frame:
    digits: tuple            # one per DIGIT_KEYS: 0..9 or None (blank)
    lamps: tuple             # one bool per LAMP_KEYS

    def to_dict(self) -> dict:
        return {"digits": dict(zip(DIGIT_KEYS, self.digits)), "lamps": dict(zip(LAMP_KEYS, self.lamps))}

    def digit(self, key: str):
        return self.digits[DIGIT_KEYS.index(key)]

    def lamp(self, key: str) -> bool:
        return self.lamps[LAMP_KEYS.index(key)]


def make_frame(digits: dict | None = None, lamps: dict | None = None) -> Frame:
    digits, lamps = digits or {}, lamps or {}
    return Frame(tuple(digits.get(k) for k in DIGIT_KEYS), tuple(bool(lamps.get(k)) for k in LAMP_KEYS))


def parse_frame(obj: Any) -> Frame:
    """Validate {"digits": {position: 0..9 | null}, "lamps": {lamp: bool}}. Missing = blank / off."""
    if not isinstance(obj, dict) or set(obj) - {"digits", "lamps"}:
        raise GodError("a frame is an object with 'digits' and 'lamps'")
    digits, lamps = obj.get("digits") or {}, obj.get("lamps") or {}
    if not isinstance(digits, dict) or not isinstance(lamps, dict):
        raise GodError("'digits' and 'lamps' must be objects")
    for k, v in digits.items():
        if k not in DIGIT_KEYS:
            raise GodError(f"unknown digit position {k!r}")
        if v is not None and (type(v) is not int or not 0 <= v <= 9):
            raise GodError(f"{k}: a digit is 0..9 or null (blank), got {v!r}")
    for k, v in lamps.items():
        if k not in LAMP_KEYS:
            raise GodError(f"unknown lamp {k!r}")
        if type(v) is not bool:
            raise GodError(f"lamp {k}: true or false, got {v!r}")
    return make_frame(digits, lamps)


def encode_frame(f: Frame) -> dict[str, list[bytes]]:
    """The four telegrams of a frame: {"xp": [time, score], "xd": [home penalties, guest penalties]}."""
    d = f.to_dict()["digits"]
    lamp = f.to_dict()["lamps"]
    return {
        "xp": [protocol.encode_time_digits([d["m10"], d["m1"], d["s10"], d["s1"]], lamp["clock"]),
               protocol.encode_score_digits(d["h10"], d["h1"], d["g10"], d["g1"], d["period"])],
        "xd": [protocol.encode_penalty_digits(team, (d[p + "1_10"], d[p + "1_1"]), (d[p + "2_10"], d[p + "2_1"]),
                                              lamp[team + "_ten1"], lamp[team + "_ten2"])
               for team, p in (("home", "hp"), ("guest", "gp"))],
    }


# ---- sources: what the board shows over time ------------------------------------------------------------------
class Source(Protocol):
    def frame_at(self, elapsed: float) -> Frame: ...


class Still:
    """One frame (a template)."""

    def __init__(self, frame: Frame):
        self.frame = frame

    def frame_at(self, elapsed: float) -> Frame:
        return self.frame


class TimeOfDay:
    """Built-in template "now": the time of day HH:MM on the clock, the rest blank. Live: it follows the wall clock.
    An unsynchronised clock shows a blank clock (never a wrong time, as the idle clock)."""

    def __init__(self, wallclock):
        self.wallclock = wallclock

    def frame_at(self, elapsed: float) -> Frame:
        hhmm = self.wallclock.hhmm() if self.wallclock is not None else None
        if hhmm is None:
            return make_frame()
        (h, m) = hhmm
        return make_frame({"m10": h // 10, "m1": h % 10, "s10": m // 10, "s1": m % 10})


class Animation:
    def __init__(self, key: str, frames: list[Frame], frame_s: float, loop: bool):
        if not frame_s <= 10:
            raise GodError(f"frame duration {frame_s} s above 10 s")
        frame_s = max(frame_s, MIN_FRAME_S)       # faster is clamped to the rate floor
        if not 1 <= len(frames) <= MAX_FRAMES:
            raise GodError(f"an animation has 1..{MAX_FRAMES} frames")
        self.key, self.frames, self.frame_s, self.loop = key, list(frames), float(frame_s), bool(loop)

    def index_at(self, elapsed: float) -> int:
        n = int(max(0.0, elapsed) / self.frame_s + 1e-9)
        return n % len(self.frames) if self.loop else min(n, len(self.frames) - 1)

    def frame_at(self, elapsed: float) -> Frame:
        return self.frames[self.index_at(elapsed)]

    def info(self) -> dict:
        return {"id": self.key, "frames": len(self.frames), "frame_s": self.frame_s, "loop": self.loop}


# ---- built-in templates ---------------------------------------------------------------------------------------
def _all(value, lamps: bool = False) -> Frame:
    return make_frame({k: value for k in DIGIT_KEYS}, {k: lamps for k in LAMP_KEYS})


def _ordered(values, lamps: dict | None = None) -> Frame:
    """Values along READING_ORDER (repeated as needed)."""
    values = list(values)
    return make_frame({k: values[i % len(values)] for i, k in enumerate(READING_ORDER)}, lamps)


def _mirror(home: tuple, clock: tuple, period, pen1: tuple, pen2: tuple, lamps: bool = False) -> Frame:
    """Left-right symmetric frame: the guest side mirrors the home side, the clock reads the same both ways."""
    return make_frame({"h10": home[0], "h1": home[1], "g10": home[1], "g1": home[0],
                       "m10": clock[0], "m1": clock[1], "s10": clock[1], "s1": clock[0], "period": period,
                       "hp1_10": pen1[0], "hp1_1": pen1[1], "gp1_10": pen1[1], "gp1_1": pen1[0],
                       "hp2_10": pen2[0], "hp2_1": pen2[1], "gp2_10": pen2[1], "gp2_1": pen2[0]},
                      {k: lamps for k in LAMP_KEYS})


BUILTIN_TEMPLATES: dict[str, Callable[[], Frame] | None] = {
    "all8": lambda: _all(8, lamps=True),
    "all0": lambda: _all(0),
    "dark": lambda: _all(None),
    "sweep": lambda: _ordered([1, 2, 3, 4, 5, 6, 7, 8, 9, 0]),
    "now": None,                     # live, see TimeOfDay
    "year": lambda: make_frame({"m10": 2, "m1": 0, "s10": 2, "s1": 6}),
    "mirror": lambda: _mirror((1, 2), (3, 4), 5, (6, 7), (8, 9)),
    "frame": lambda: _mirror((8, 0), (0, 8), 0, (8, 0), (0, 8), lamps=True),
}


def builtin_template(key: str) -> Frame:
    fn = BUILTIN_TEMPLATES[key]
    if fn is None:
        raise KeyError(f"{key} is live, use builtin_source")
    return fn()


def builtin_source(key: str, wallclock=None) -> Source:
    if key == "now":
        if wallclock is None:
            from .wallclock import WallClock
            wallclock = WallClock()
        return TimeOfDay(wallclock)
    return Still(builtin_template(key))


# ---- built-in animations (generated, never hand-written frames) -----------------------------------------------
def _run8() -> Animation:
    return Animation("run8", [make_frame({k: 8}) for k in READING_ORDER], 0.1, True)


def _wave() -> Animation:
    return Animation("wave", [_ordered([(n + i) % 10 for i in range(len(READING_ORDER))]) for n in range(10)],
                     0.15, True)


def _rollover() -> Animation:
    return Animation("rollover", [_all(d) for d in range(9, -1, -1)], 0.3, True)


def _slot(seed: int = 2026) -> Animation:
    """Every digit flickers at random, then the digits settle on 8 one after another (reading order); holds 8888."""
    rng = random.Random(seed)
    first_settle = 8
    total = first_settle + len(READING_ORDER)
    frames = []
    for n in range(total):
        last = n == total - 1
        digits = {k: 8 if n >= first_settle + i else rng.randrange(10) for i, k in enumerate(READING_ORDER)}
        frames.append(make_frame(digits, {k: last for k in LAMP_KEYS}))
    return Animation("slot", frames, 0.1, False)


def _blink() -> Animation:
    return Animation("blink", [_all(8, lamps=True), _all(None)], 0.5, True)


def _chase() -> Animation:
    n = len(BORDER_ORDER)
    return Animation("chase", [make_frame({BORDER_ORDER[(i + j) % n]: 8 for j in range(CHASE_LENGTH)})
                               for i in range(n)], 0.1, True)


HOME_KEYS = ("h10", "h1", "hp1_10", "hp1_1", "hp2_10", "hp2_1")
GUEST_KEYS = ("g10", "g1", "gp1_10", "gp1_1", "gp2_10", "gp2_1")
PEN_KEYS = ("hp1_10", "hp1_1", "hp2_10", "hp2_1", "gp1_10", "gp1_1", "gp2_10", "gp2_1")
# Outside in, row by row (penalty rows 1 and 2, the score, then period and clock in the middle)
STACK_LAYERS = (("hp1_10", "hp1_1", "gp1_10", "gp1_1"), ("hp2_10", "hp2_1", "gp2_10", "gp2_1"),
                ("h10", "h1", "g10", "g1"), ("period", "m10", "m1", "s10", "s1"))
# One lamp each with the digits beside it, around the board
LAMP_RING = (("home_ten1", ("hp1_10", "hp1_1")), ("clock", ("m10", "m1", "s10", "s1")),
             ("guest_ten1", ("gp1_10", "gp1_1")), ("guest_ten2", ("gp2_10", "gp2_1")),
             ("home_ten2", ("hp2_10", "hp2_1")))


def _penblink() -> Animation:
    """The penalty rows and the four 10-min lamps blink on 8, the rest of the board stays dark."""
    return Animation("penblink", [make_frame({k: 8 for k in PEN_KEYS}, {k: True for k in LAMP_KEYS if k != "clock"}),
                                  _all(None)], 0.4, True)


def _pingpong() -> Animation:
    """The home side (score, penalty rows, its lamps) and the guest side light up in turn."""
    return Animation("pingpong", [make_frame({k: 8 for k in HOME_KEYS}, {"home_ten1": True, "home_ten2": True}),
                                  make_frame({k: 8 for k in GUEST_KEYS}, {"guest_ten1": True, "guest_ten2": True})],
                     0.3, True)


def _fillsides() -> Animation:
    """Rows light up one after another, from the penalty rows in to the clock, hold full with all lamps, then clear."""
    frames = [_all(None)]
    for n in range(1, len(STACK_LAYERS) + 1):
        frames.append(make_frame({k: 8 for layer in STACK_LAYERS[:n] for k in layer}))
    frames += [_all(8, lamps=True), _all(8, lamps=True)]
    return Animation("fillsides", frames, 0.25, True)


def _lampchase() -> Animation:
    """One lamp runs around the board, the digits beside it are lit (penalty rows and clock)."""
    return Animation("lampchase", [make_frame({k: 8 for k in keys}, {lamp: True}) for lamp, keys in LAMP_RING],
                     0.2, True)


ANIMATIONS: dict[str, Callable[[], Animation]] = {
    "run8": _run8, "wave": _wave, "rollover": _rollover, "slot": _slot, "blink": _blink, "chase": _chase,
    "penblink": _penblink, "pingpong": _pingpong, "fillsides": _fillsides, "lampchase": _lampchase,
}


def animation(key: str) -> Animation:
    return ANIMATIONS[key]()


# ---- player (engine side) -------------------------------------------------------------------------------------
class GodPlayer:
    """What god mode shows. Pure: the frame is computed from the elapsed time, so the engine step never waits."""

    def __init__(self):
        self._lock = threading.Lock()
        self.source: Source | None = None
        self.meta: dict | None = None
        self.started = 0.0

    @property
    def active(self) -> bool:
        return self.source is not None

    def play(self, source: Source, meta: dict, now: float | None = None) -> None:
        with self._lock:
            self.source, self.meta = source, dict(meta)
            self.started = time.monotonic() if now is None else now

    def stop(self) -> bool:
        with self._lock:
            was, self.source, self.meta = self.source is not None, None, None
            return was

    def frame_at(self, now: float | None = None) -> Frame | None:
        with self._lock:
            src, started = self.source, self.started
        if src is None:
            return None
        return src.frame_at((time.monotonic() if now is None else now) - started)

    def state(self, now: float | None = None) -> dict:
        with self._lock:
            src, meta, started = self.source, self.meta, self.started
        if src is None:
            return {"active": False, "playing": None, "frame": None}
        now = time.monotonic() if now is None else now
        out = {"active": True, "playing": meta, "frame": src.frame_at(now - started).to_dict()}
        if isinstance(src, Animation):
            out["animation"] = {**src.info(), "index": src.index_at(now - started)}
        return out


# ---- user templates (data folder) -----------------------------------------------------------------------------
# Printable but shows nothing: Hangul fillers, the blank Braille pattern, the halfwidth Hangul filler; on their own
# also combining marks (Mn, Me: grapheme joiner, variation selectors), checked by category below
_BLANK_CHARS = frozenset("\u3164\u2800\u115f\u1160\uffa0")


def _visible(c: str) -> bool:
    return not (c.isspace() or c in _BLANK_CHARS or unicodedata.category(c) in ("Cf", "Zs", "Mn", "Me"))


def _check_name(name: Any) -> str:
    if not isinstance(name, str):
        raise GodError("name must be text")
    name = name.strip()
    # printable only: no control, C1, bidi (RLO) or zero-width characters; and at least one visible character
    # (not only spaces, format characters or blank fillers such as U+3164, U+2800)
    if not 1 <= len(name) <= NAME_MAX or not name.isprintable() or not any(_visible(c) for c in name):
        raise GodError(f"name: 1..{NAME_MAX} printable characters, at least one visible")
    return name


class TemplateStore:
    """User templates in <data>/god_templates.json (atomic write, validated on load, size-bounded). ``None`` keeps
    them in memory."""

    def __init__(self, data_dir: str | Path | None):
        self.path = Path(data_dir) / STORE_FILE if data_dir is not None else None
        self._lock = threading.Lock()
        self._items: list[dict] = self._load()

    def _load(self) -> list[dict]:
        """Total: whatever the file holds (wrong types, deep nesting), it never raises; a bad file starts empty."""
        if self.path is None:
            return []
        try:
            return self._read_entries()
        except Exception as e:      # also RecursionError of a deeply nested file
            log.warning("god templates %s not usable (%s: %s), starting empty", self.path, type(e).__name__, e)
            return []

    def _read_entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        if self.path.stat().st_size > STORE_MAX_BYTES:
            raise GodError("file too large")
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        entries = raw.get("templates") if isinstance(raw, dict) else None
        if not isinstance(entries, list):
            raise GodError("expected an object with a 'templates' list")
        out, names = [], set()
        for t in entries[:MAX_TEMPLATES]:
            try:
                if not isinstance(t, dict):
                    raise GodError("not an object")
                tid, name = t["id"], _check_name(t["name"])
                if not isinstance(tid, str) or not re.fullmatch(r"u[0-9a-f]{1,16}", tid) or name.lower() in names:
                    raise GodError("bad id or duplicate name")
                out.append({"id": tid, "name": name, "frame": parse_frame(t["frame"]).to_dict()})
                names.add(name.lower())
            except (GodError, KeyError, TypeError) as e:
                log.warning("god template skipped: %s", e)
        return out

    def _write(self, items: list[dict]) -> None:
        if self.path is None:
            return
        data = {"version": 1, "templates": items}
        if len(json.dumps(data, ensure_ascii=False, indent=2).encode()) > STORE_MAX_BYTES:
            raise GodError("too many templates")
        atomic_write_json(self.path, data)

    def list(self) -> list[dict]:
        with self._lock:
            return [dict(t) for t in self._items]

    def get(self, tid: str) -> dict | None:
        with self._lock:
            return next((dict(t) for t in self._items if t["id"] == tid), None)

    def find(self, name: str) -> dict | None:
        with self._lock:
            return next((dict(t) for t in self._items if t["name"].lower() == name.strip().lower()), None)

    def save(self, name: Any, frame: Frame) -> dict:
        """Save under ``name``; an existing template of that name (case-insensitive) is replaced."""
        name = _check_name(name)
        with self._lock:
            items = [dict(t) for t in self._items]
            old = next((t for t in items if t["name"].lower() == name.lower()), None)
            if old is None:
                if len(items) >= MAX_TEMPLATES:
                    raise GodError(f"at most {MAX_TEMPLATES} templates, delete one first")
                taken = {t["id"] for t in items}
                tid = "u" + secrets.token_hex(4)
                while tid in taken:
                    tid = "u" + secrets.token_hex(4)
                old = {"id": tid}
                items.append(old)
            old.update(name=name, frame=frame.to_dict())
            self._write(items)
            self._items = items
            return dict(old)

    def delete(self, tid: str) -> bool:
        with self._lock:
            items = [t for t in self._items if t["id"] != tid]
            if len(items) == len(self._items):
                return False
            self._write(items)
            self._items = items
            return True


# ---- horn rhythms (docs/SPEC.md 4.10) ----------------------------------------------------------------------------
# A rhythm is a list of (on_ms, off_ms) steps: the horn sounds for on_ms, then is silent for off_ms. Only the rhythm
# is modelled, never a melody (the board horn has one pitch). Played in god mode only, on the XP line as the manual
# horn's "f" stream (docs/PROTOCOL.md), at a tempo of 60..180 BPM (120 = the steps as written).
ON_MIN_MS, ON_MAX_MS = 80, 1500
OFF_MIN_MS, OFF_MAX_MS = 60, 2000
MAX_STEPS = 64
MAX_TOTAL_S = 20.0           # one play, all repeats, at the chosen tempo
REPEAT_MAX = 4
BPM_MIN, BPM_MAX, BPM_BASE = 60, 180, 120
RHYTHM_COOLDOWN_S = 3.0      # pause after a play (also after a stop) before another one can start
MIN_SEND_S = 0.02            # a step with less than this left is skipped (never a late blip)
MAX_RHYTHMS = 30
RHYTHM_STORE_FILE = "god_rhythms.json"
_EPS = 1e-6


def _is_int(v: Any) -> bool:
    return type(v) is int


@dataclass(frozen=True)
class Rhythm:
    name: str
    steps: tuple            # ((on_ms, off_ms), ...)
    repeat: int = 1

    def validate(self) -> Rhythm:
        """Every bound of the model (also for a Rhythm built by hand: the player checks again)."""
        _check_name(self.name)
        if not _is_int(self.repeat) or not 1 <= self.repeat <= REPEAT_MAX:
            raise GodError(f"repeat: a whole number 1..{REPEAT_MAX}")
        if not isinstance(self.steps, (tuple, list)) or not 1 <= len(self.steps) <= MAX_STEPS:
            raise GodError(f"a rhythm has 1..{MAX_STEPS} steps")
        total = 0
        for st in self.steps:
            if not isinstance(st, (tuple, list)) or len(st) != 2 or not all(_is_int(x) for x in st):
                raise GodError("a step is [on_ms, off_ms], two whole numbers")
            on, off = st
            if not ON_MIN_MS <= on <= ON_MAX_MS:
                raise GodError(f"on: {ON_MIN_MS}..{ON_MAX_MS} ms, got {on}")
            if not OFF_MIN_MS <= off <= OFF_MAX_MS:
                raise GodError(f"off: {OFF_MIN_MS}..{OFF_MAX_MS} ms, got {off}")
            total += on + off
        if total * self.repeat / 1000 > MAX_TOTAL_S:
            raise GodError(f"a rhythm plays at most {MAX_TOTAL_S:g} s in total (with repeats)")
        return self

    def timeline(self, bpm: Any = BPM_BASE) -> list[tuple[float, float]]:
        """(on_s, off_s) per step with every repeat, tempo applied. Scaling can push a step past the limits: on is
        clamped to 80..1500 ms, off to 60..2000 ms; a play longer than 20 s at this tempo is refused."""
        self.validate()
        if type(bpm) not in (int, float) or not BPM_MIN <= bpm <= BPM_MAX:
            raise GodError(f"tempo: {BPM_MIN}..{BPM_MAX} BPM")
        scale = BPM_BASE / bpm
        one = [(min(ON_MAX_MS, max(ON_MIN_MS, on * scale)) / 1000, min(OFF_MAX_MS, max(OFF_MIN_MS, off * scale)) / 1000)
               for on, off in self.steps]
        out = one * self.repeat
        if sum(on + off for on, off in out) > MAX_TOTAL_S + _EPS:
            raise GodError(f"at {bpm:g} BPM this rhythm plays longer than {MAX_TOTAL_S:g} s")
        return out

    def to_dict(self) -> dict:
        return {"name": self.name, "steps": [list(s) for s in self.steps], "repeat": self.repeat}


def parse_rhythm(obj: Any) -> Rhythm:
    """Validate {"name", "steps": [[on_ms, off_ms], ...], "repeat": 1..4 (optional)}; "id" is ignored (stored ones)."""
    if not isinstance(obj, dict) or set(obj) - {"name", "steps", "repeat", "id"} or "name" not in obj or "steps" not in obj:
        raise GodError("a rhythm is an object with 'name', 'steps' and optionally 'repeat'")
    if not isinstance(obj["steps"], list):
        raise GodError("'steps' is a list of [on_ms, off_ms]")
    steps = []
    for st in obj["steps"]:
        if not isinstance(st, (list, tuple)):
            raise GodError("a step is [on_ms, off_ms], two whole numbers")
        steps.append(tuple(st))
    return Rhythm(_check_name(obj["name"]), tuple(steps), obj.get("repeat", 1)).validate()


def _beats(name: str, steps: list[tuple[int, int]], repeat: int = 1) -> Callable[[], Rhythm]:
    return lambda: Rhythm(name, tuple(steps), repeat).validate()


def _charge() -> Rhythm:
    """13 short notes that speed up (the pause shrinks from 300 to 60 ms), then one long blast."""
    steps = [(120, max(60, int(round(300 * 0.8 ** i, -1)))) for i in range(13)] + [(900, 200)]
    return Rhythm("Angriff", tuple(steps), 1).validate()


_RIFF_EIGHTH = 160       # the 7 notes last 3 1 2 2 2 2 4 eighths, each note a little shorter than its slot


def _riff() -> Rhythm:
    gap = 70
    notes = [3, 1, 2, 2, 2, 2, 4]
    steps = [(_RIFF_EIGHTH * d - gap, gap) for d in notes[:-1]] + [(_RIFF_EIGHTH * notes[-1] - gap, 700)]
    return Rhythm("Riff 7", tuple(steps), 2).validate()


# id -> rhythm; names are German and neutral (the panel translates them by id). Values are ms at 120 BPM.
SAMPLES: dict[str, Callable[[], Rhythm]] = {
    # 2 short, pause, 3 fast
    "letsgo": _beats("Let's go", [(220, 160), (220, 520), (110, 90), (110, 90), (110, 500)], 2),
    # stomp, stomp, clap (the clap is the longer one)
    "stomp": _beats("Stampf-Stampf-Klatsch", [(180, 160), (180, 160), (320, 640)], 4),
    "riff7": _riff,
    # one long, pause, 3 short
    "hey": _beats("Hey-Ruf", [(700, 450), (150, 110), (150, 110), (150, 900)], 2),
    # "O-le" three times (long, short), then three quick ones and a closing blast
    "ole": _beats("Olé", [(260, 70), (140, 330)] * 3 + [(110, 90), (110, 90), (110, 90), (300, 800)], 1),
    "charge": _charge,
    # 20 fast shorts, one long blast
    "drumroll": _beats("Trommelwirbel", [(80, 60)] * 20 + [(1200, 200)], 1),
    # 3 - 2 - 1 - long
    "countdown": _beats("Countdown", [(150, 150), (150, 150), (150, 850), (150, 150), (150, 850), (150, 900),
                                      (1200, 100)], 1),
    # Morse S O S: dot 150, dash 450, gap 150, letter gap 450
    "sos": _beats("SOS", [(150, 150), (150, 150), (150, 450), (450, 150), (450, 150), (450, 450),
                          (150, 150), (150, 150), (150, 900)], 2),
    # lub-dub, pause
    "heartbeat": _beats("Herzschlag", [(220, 120), (160, 560), (220, 120), (160, 560)], 4),
}


def sample(key: str) -> Rhythm:
    return SAMPLES[key]()


class RhythmPlayer:
    """Where a rhythm is in time. Pure: ``due(now)`` hands out the next on-step that has started, the engine submits
    it; nothing sleeps. One play at a time; after a play (or a stop) the pause of RHYTHM_COOLDOWN_S must pass."""

    def __init__(self):
        self._lock = threading.Lock()
        self.active = False
        self.meta: dict | None = None
        self.rhythm: Rhythm | None = None
        self.bpm: float = BPM_BASE
        self.started = 0.0
        self._windows: list[tuple[float, float]] = []   # on windows, seconds from the start
        self._total = 0.0
        self._next = 0
        self._free_at = -math.inf

    def start(self, rhythm: Rhythm, bpm: Any, meta: dict, now: float) -> None:
        """Raises GodError (limits) or GodRefused (``busy``, ``cooldown``)."""
        tl = rhythm.timeline(bpm)
        with self._lock:
            self._settle(now)
            if self.active:
                raise GodRefused("busy", "A horn rhythm is playing: stop it first.")
            if now < self._free_at - _EPS:
                raise GodRefused("cooldown", f"Pause of {RHYTHM_COOLDOWN_S:g} s between two rhythms: "
                                 f"{self._free_at - now:.1f} s to go.")
            t, windows = 0.0, []
            for on, off in tl:
                windows.append((t, t + on))
                t += on + off
            self._windows, self._total, self._next = windows, t, 0
            self.rhythm, self.bpm, self.meta, self.started, self.active = rhythm, bpm, dict(meta), now, True

    def _settle(self, now: float) -> None:   # under the lock: the play ended by itself
        if self.active and now - self.started >= self._total - _EPS:
            self.active = False
            self._free_at = self.started + self._total + RHYTHM_COOLDOWN_S

    def due(self, now: float) -> tuple[int, float, float] | None:
        """The next on-step that has started and is not over: (index, start, end) in the same clock as ``now``."""
        with self._lock:
            while self.active and self._next < len(self._windows):
                start, end = (self.started + w for w in self._windows[self._next])
                if now < start - _EPS:
                    break
                idx, self._next = self._next, self._next + 1
                if end - now >= MIN_SEND_S:
                    return idx, start, end
            self._settle(now)
            return None

    def playing(self, now: float) -> bool:
        """Is a play running at ``now`` (a play that ran out by itself counts as over)?"""
        with self._lock:
            self._settle(now)
            return self.active

    def stop(self, now: float) -> bool:
        with self._lock:
            self._settle(now)
            if not self.active:
                return False
            self.active = False
            self._free_at = now + RHYTHM_COOLDOWN_S
            return True

    def state(self, now: float) -> dict:
        with self._lock:
            self._settle(now)
            left = max(0.0, self._free_at - now) if not self.active and self._free_at > -math.inf else 0.0
            if not self.active:
                return {"active": False, "cooldown_s": round(left, 2)}
            el = now - self.started
            return {"active": True, "playing": self.meta, "name": self.rhythm.name, "bpm": self.bpm,
                    "step": sum(1 for s, _ in self._windows if s <= el + _EPS) - 1, "steps": len(self._windows),
                    "elapsed_s": round(el, 3), "total_s": self._total, "cooldown_s": 0.0}


class RhythmStore:
    """User rhythms in <data>/god_rhythms.json (atomic write, validated on load, at most MAX_RHYTHMS, size-bounded).
    ``None`` keeps them in memory."""

    def __init__(self, data_dir: str | Path | None):
        self.path = Path(data_dir) / RHYTHM_STORE_FILE if data_dir is not None else None
        self._lock = threading.Lock()
        self._items: list[dict] = self._load()

    def _load(self) -> list[dict]:
        """Total: whatever the file holds (wrong types, deep nesting), it never raises; a bad file starts empty, bad
        entries are skipped."""
        if self.path is None:
            return []
        try:
            return self._read_entries()
        except Exception as e:  # noqa: BLE001  # also RecursionError of a deeply nested file
            log.warning("god rhythms %s not usable (%s: %s), starting empty", self.path, type(e).__name__, e)
            return []

    def _read_entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        if self.path.stat().st_size > STORE_MAX_BYTES:
            raise GodError("file too large")
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        entries = raw.get("rhythms") if isinstance(raw, dict) else None
        if not isinstance(entries, list):
            raise GodError("expected an object with a 'rhythms' list")
        out, names = [], set()
        for t in entries[:MAX_RHYTHMS]:
            try:
                if not isinstance(t, dict):
                    raise GodError("not an object")
                rid = t["id"]
                r = parse_rhythm(t)
                if not isinstance(rid, str) or not re.fullmatch(r"r[0-9a-f]{1,16}", rid) or r.name.lower() in names:
                    raise GodError("bad id or duplicate name")
                out.append({"id": rid, **r.to_dict()})
                names.add(r.name.lower())
            except (GodError, KeyError, TypeError) as e:
                log.warning("god rhythm skipped: %s", e)
        return out

    def _write(self, items: list[dict]) -> None:
        if self.path is None:
            return
        data = {"version": 1, "rhythms": items}
        if len(json.dumps(data, ensure_ascii=False, indent=2).encode()) > STORE_MAX_BYTES:
            raise GodError("too many or too long rhythms")
        atomic_write_json(self.path, data)

    def list(self) -> list[dict]:
        with self._lock:
            return [dict(t) for t in self._items]

    def get(self, rid: str) -> dict | None:
        with self._lock:
            return next((dict(t) for t in self._items if t["id"] == rid), None)

    def save(self, rhythm: Rhythm) -> dict:
        """Save under the rhythm's name; an existing one of that name (case-insensitive) is replaced."""
        rhythm.validate()
        with self._lock:
            items = [dict(t) for t in self._items]
            old = next((t for t in items if t["name"].lower() == rhythm.name.lower()), None)
            if old is None:
                if len(items) >= MAX_RHYTHMS:
                    raise GodError(f"at most {MAX_RHYTHMS} rhythms, delete one first")
                taken = {t["id"] for t in items}
                rid = "r" + secrets.token_hex(4)
                while rid in taken:
                    rid = "r" + secrets.token_hex(4)
                old = {"id": rid}
                items.append(old)
            old.update(rhythm.to_dict())
            self._write(items)
            self._items = items
            return dict(old)

    def delete(self, rid: str) -> bool:
        with self._lock:
            items = [t for t in self._items if t["id"] != rid]
            if len(items) == len(self._items):
                return False
            self._write(items)
            self._items = items
            return True
