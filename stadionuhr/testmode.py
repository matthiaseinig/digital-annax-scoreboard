"""Test mode (issue #223): on-site troubleshooting of the scoreboard link without a measuring adapter.

While test mode is on, the device sends nothing by itself: ``engine.test_mode_on`` closes every gate of the normal
sending (``Engine._sending``, the TX queues' last gate, ``Engine.refuse_if_muted``, the held horn, the god mode rhythm,
the line test). The only serial writes come from :meth:`TestMode.send`, one explicit tap each (``pattern`` may repeat
every 2 s until stopped, at most 5 minutes). They go straight to the chosen line, written with the baud and parity set
on the test page; leaving restores the configured values, switches TX on and refreshes the board.

The state is persisted in config.json (key ``test_mode``), so a device that restarts in test mode stays silent: the
gate is closed in create_app, before the lines open and before the engine loop runs.

The pattern bytes are the line test's (linetest.py, after the reference script by Christian Fischbach); nothing here
duplicates them.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

from . import linetest, protocol
from .transport import TxBlocked

log = logging.getLogger(__name__)

CONFIG_KEY = "test_mode"
LINES = ("XP", "XD")
BAUDS = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
PARITIES = ("N", "E", "O")
KINDS = ("pattern", "digits", "segments", "blank", "score", "penalty", "hex", "horn", "board")
REPEAT_PERIOD_S = linetest.PERIOD_S     # 2 s, as the line test
REPEAT_MAX_S = linetest.MAX_S           # a repeat ends by itself after 5 minutes
FRAME_GAP_S = linetest.PAIR_GAP_S       # between the telegrams of one send (g and h, a and b)
HORN_S = 0.5                            # the test horn: one short "f" stream, then nothing (the horn stops by itself)
HEX_MAX = 64                            # bytes of a free hex send
LOG_MAX = 50
QUIET_S = 2.0                           # enter waits at most this long for a write already on a line to end

TEXT = {
    "test_mode": linetest.TEST_MODE_TEXT,
    "test_mode_off": "Der Testmodus ist aus: erst den Testmodus starten.",
    "clock_running": "Die Spieluhr läuft. Den Testmodus erst ohne laufende Uhr starten.",
    "confirm": "Bitte bestätigen.",
    "bad_kind": "Unbekannte Art.",
    "bad_line": "Unbekannte Leitung (XP oder XD).",
    "no_line": "Diese Leitung ist nicht eingerichtet (XD: Dienst mit --xd-port starten).",
    "bad_baud": "Diese Baudrate gibt es nicht.",
    "bad_parity": "Parität: N, E oder O.",
    "bad_time": "Zeit als MM:SS (00:00 bis 99:59).",
    "bad_score": "Stand: 0 bis 99 je Mannschaft.",
    "bad_hex": f"Hex: 1 bis {HEX_MAX} Bytes, z. B. 62 3f 03.",
    "bad_board": "Tafel: Zeit 4 Stellen, Stand 4 Stellen und Periode, je Mannschaft 2 Strafzeit-Zeilen mit 2 Stellen, 2 Lampen.",
    "bad_char": "Zeichen nicht erlaubt: nur ein sichtbares ASCII-Zeichen, kein Kopfbyte (a b e f g h).",
    "experimental": "Ein Versuchszeichen braucht experimental: true.",
    "bad_repeat": "repeat ist true oder false (nur bei pattern).",
    "bad_request": "Ungültige Anfrage.",
    "restore_failed": "Leitungseinstellungen konnten nicht zurückgesetzt werden. Testmodus bleibt an.",
}


class TestModeActive(TxBlocked):
    """A normal telegram (lab, effects, commands, clear) while test mode is on: refused, never held back."""
    __test__ = False                    # not a pytest test class

    code = "test_mode"

    def __init__(self) -> None:
        super().__init__(TEXT["test_mode"])


class TestModeError(Exception):
    """A refused test mode request: ``status`` (400, 409) and ``code`` for the HTTP answer."""
    __test__ = False

    def __init__(self, status: int, code: str):
        super().__init__(TEXT.get(code, code))
        self.status, self.code = status, code


def _bad(code: str) -> TestModeError:
    return TestModeError(400, code)


# ---- the telegrams of each kind (pure) ----------------------------------------------------------------------------
_TIME = re.compile(r"^(\d{2}):(\d{2})$")


def _int(v: Any, lo: int, hi: int, code: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise _bad(code)
    return v


def frames_for(kind: str, line: str, body: dict) -> list[bytes]:
    """The telegrams one send of ``kind`` writes on ``line`` ("XP" or "XD"). TestModeError 400 on a bad value."""
    xd = line == "XD"
    if kind == "pattern":                   # the line test's telegram of that line
        return list(linetest.FRAMES["xd" if xd else "xp"])
    if kind == "penalty":                   # the line test's penalty pair (home 2:00 standing, guest dark)
        return list(linetest.XD_FRAMES)
    if kind == "digits":
        m = _TIME.match(body.get("time") if isinstance(body.get("time"), str) else "")
        if not m or int(m.group(2)) > 59:
            raise _bad("bad_time")
        return [protocol.encode_time_digits([int(ch) for ch in m.group(1) + m.group(2)])]
    if kind == "segments":                  # every digit 8 and every lamp on
        if xd:
            return [protocol.encode_penalty_digits(team, (8, 8), (8, 8), True, True) for team in ("home", "guest")]
        return [protocol.encode_time_digits([8, 8, 8, 8], lamp=True), protocol.encode_score_digits(8, 8, 8, 8, 8)]
    if kind == "blank":                     # everything off
        if xd:
            return [protocol.encode_penalties(team, "", "") for team in ("home", "guest")]
        return protocol.encode_clear()
    if kind == "score":                     # home : away, the period digit dark
        home = _int(body.get("home"), 0, protocol.MAX_SCORE, "bad_score")
        away = _int(body.get("away"), 0, protocol.MAX_SCORE, "bad_score")
        return [protocol.encode_score(home, away, None)]
    if kind == "hex":
        text = body.get("hex")
        if not isinstance(text, str):
            raise _bad("bad_hex")
        try:
            data = protocol.parse_hex(text)
        except protocol.ProtocolError as e:
            raise _bad("bad_hex") from e
        if not 1 <= len(data) <= HEX_MAX:
            raise _bad("bad_hex")
        return [data]
    if kind == "horn":
        if body.get("confirm") is not True:
            raise _bad("confirm")
        return [protocol.encode_horn(HORN_S)]
    if kind == "board":
        xp, xd = board_frames(body)
        return xp + xd
    raise _bad("bad_kind")


# ---- the board editor (issue #235) -----------------------------------------------------------------------------------
# One cell is a digit 0..9, null (blank) or, only with "experimental": true, one raw printable ASCII character that is
# placed as is into the byte position of that digit (":" ";" "<" "=" ">" are the nibbles 0xA..0xE of effects.nibble_sweep).
_SCORE_POS = (2, 3, 5, 6, 7)            # byte positions in the b telegram: home 10, 1, guest 10, 1, period
_PEN_POS = ((5, 6), (9, 10))            # byte positions of the two rows in a g / h telegram


def _cell(v: Any, experimental: bool) -> tuple[int | None, str | None]:
    """(digit or None, raw character or None) of one cell."""
    if v is None:
        return None, None
    if isinstance(v, bool):
        raise _bad("bad_board")
    if isinstance(v, int):
        if not 0 <= v <= 9:
            raise _bad("bad_board")
        return v, None
    if isinstance(v, str):
        if len(v) != 1:
            raise _bad("bad_char")
        if not experimental:
            raise _bad("experimental")
        try:
            protocol.encode_raw_char(v)
        except protocol.ProtocolError as e:
            raise _bad("bad_char") from e
        return None, v
    raise _bad("bad_board")


def _cells(v: Any, n: int, experimental: bool) -> list[tuple[int | None, str | None]]:
    if not isinstance(v, list) or len(v) != n:
        raise _bad("bad_board")
    return [_cell(c, experimental) for c in v]


def _raw_at(cells: list, positions: tuple) -> dict[int, str]:
    return {pos: c[1] for pos, c in zip(positions, cells) if c[1] is not None}


def board_frames(body: dict) -> tuple[list[bytes], list[bytes]]:
    """The telegrams of one board send: (XP: time, score; XD: home penalties, guest penalties). TestModeError 400."""
    experimental = body.get("experimental", False)
    if not isinstance(experimental, bool):
        raise _bad("bad_board")
    time_c = _cells(body.get("time"), 4, experimental)
    score_c = _cells(body.get("score"), 5, experimental)
    pen, lamps = body.get("pen"), body.get("lamps")
    if not isinstance(pen, dict) or not isinstance(lamps, dict):
        raise _bad("bad_board")
    xp = [protocol.place_raw(protocol.encode_time_digits([c[0] for c in time_c]), _raw_at(time_c, (1, 2, 3, 4))),
          protocol.place_raw(protocol.encode_score_digits(*(c[0] for c in score_c)), _raw_at(score_c, _SCORE_POS))]
    xd = []
    for team in ("home", "guest"):
        rows, lamp = pen.get(team), lamps.get(team)
        if not isinstance(rows, list) or len(rows) != 2:
            raise _bad("bad_board")
        if not isinstance(lamp, list) or len(lamp) != 2 or not all(isinstance(x, bool) for x in lamp):
            raise _bad("bad_board")
        cells = [_cells(r, 2, experimental) for r in rows]
        frame = protocol.encode_penalty_digits(team, [c[0] for c in cells[0]], [c[0] for c in cells[1]], lamp[0], lamp[1])
        xd.append(protocol.place_raw(frame, _raw_at(cells[0], _PEN_POS[0]) | _raw_at(cells[1], _PEN_POS[1])))
    return xp, xd


def _hex(frame: bytes) -> str:
    n = len(frame) // len(protocol.HORN)
    if n > 1 and frame == protocol.HORN * n:     # a horn stream: hundreds of "f" ETX, shown once with the count
        return f"{protocol.HORN.hex(' ')} (x{n})"
    return frame.hex(" ")


def describe(frame: bytes) -> str:
    """A short reading of one telegram for the log."""
    try:
        tel = protocol.decode(frame)
    except (protocol.ProtocolError, ValueError):     # a raw experimental character the decoder does not read
        return "raw " + protocol.ascii_text(frame)
    f = tel.fields
    if tel.kind == "time":
        return f"time {f.get('clock', '?')} {f.get('status', 'blank') if 'error' not in f else 'blank'}"
    if tel.kind == "score":
        period = f.get("period")
        return f"score {f.get('home', '?')}:{f.get('guest', '?')} period {'-' if period is None else period}"
    if tel.kind == "penalties":
        rows = " / ".join(r or "-" for r in f["rows"])
        lamps = "".join("1" if on else "0" for on in f["ten_min"])
        return f"penalties {f['team']} {rows} 10min {lamps}"
    if tel.kind == "horn":
        return f"horn {f['duration_ms']} ms"
    return tel.kind


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class TestMode:
    """Controller of the test mode of one engine. Thread safe: requests and the repeat thread share ``_lock``."""
    __test__ = False

    def __init__(self, engine: Any, config: Any, period_s: float = REPEAT_PERIOD_S, max_s: float = REPEAT_MAX_S):
        self.engine, self.config = engine, config
        self.period_s, self.max_s = period_s, max_s
        self._lock = threading.RLock()
        # the settings of each line before the test mode (at start; enter records them again): leaving restores these
        self._configured = {name: line.serial_params() for name, line in engine.lines.items()}
        self.since: str | None = None
        self.line = "XP"
        self.baud, self.parity = self._configured["xp"]
        self._log: deque[dict] = deque(maxlen=LOG_MAX)
        self._repeat: threading.Thread | None = None
        self._repeat_stop = threading.Event()

    # ---- persistence ----------------------------------------------------
    def load(self) -> None:
        """At start (create_app, before the lines open): a device that was in test mode stays in it, silent."""
        saved = self.config.get(CONFIG_KEY)
        if not isinstance(saved, dict) or saved.get("active") is not True:
            return
        line = saved.get("line")
        if line in LINES and self._has(line):
            baud = saved.get("baud") if saved.get("baud") in BAUDS and not isinstance(saved.get("baud"), bool) else None
            parity = saved.get("parity") if saved.get("parity") in PARITIES else None
        else:                                    # the saved line is gone (XD not set up): XP with its own settings
            line, baud, parity = "XP", None, None
        default = self._configured[line.lower()]
        with self._lock:
            self.engine.test_mode_on = True
            self.since = saved.get("since") if isinstance(saved.get("since"), str) else _now_iso()
            self.line, self.baud, self.parity = line, baud or default[0], parity or default[1]
            self._apply()

    def _persist(self) -> None:
        try:
            self.config.set(CONFIG_KEY, {"active": self.active, "line": self.line, "baud": self.baud,
                                         "parity": self.parity, "since": self.since})
        except Exception:  # noqa: BLE001 - the mode itself works without the file; say so in the log
            log.exception("test mode: could not save the state")

    # ---- state ----------------------------------------------------------
    @property
    def active(self) -> bool:
        return bool(self.engine.test_mode_on)

    @property
    def repeating(self) -> bool:
        t = self._repeat
        return t is not None and t.is_alive()

    def state(self) -> dict:
        with self._lock:
            return {"active": self.active, "since": self.since if self.active else None, "line": self.line,
                    "baud": self.baud, "parity": self.parity, "bauds": list(BAUDS), "parities": list(PARITIES),
                    "lines": [n for n in LINES if self._has(n)], "repeating": self.repeating,
                    "log": list(reversed(self._log))}

    def _has(self, line: Any) -> bool:
        return isinstance(line, str) and line.lower() in self.engine.lines

    # ---- serial settings ------------------------------------------------
    def _apply(self) -> None:
        """Every line back to its configured settings, the chosen one to the test settings (under the lock)."""
        for name, line in self.engine.lines.items():
            want = (self.baud, self.parity) if name == self.line.lower() else self._configured[name]
            if line.serial_params() != want:
                try:
                    line.set_serial_params(*want)
                except Exception:  # noqa: BLE001 - a port that refuses a setting: the send says so
                    log.exception("test mode: %s refused %s", name, want)

    def _restore(self) -> list[str]:
        """Every line back to the settings recorded before the test mode, always set (never skipped because the line
        claims to have them already). Returns the lines that refused (each keeps the settings it had)."""
        failed = []
        for name, line in self.engine.lines.items():
            try:
                line.set_serial_params(*self._configured[name])
            except Exception:  # noqa: BLE001 - the other lines are still restored; leave says which failed
                log.exception("test mode: could not restore the settings of %s", name)
                failed.append(name)
        return failed

    # ---- control --------------------------------------------------------
    def enter(self) -> dict:
        e = self.engine
        with self._lock:
            already = self.active
            if not already:
                with e.board.lock:
                    if e.board.clock.running:
                        raise TestModeError(409, "clock_running")
                    e.test_mode_on = True        # from here on nothing automatic leaves (all gates read this)
                self._configured = {name: line.serial_params() for name, line in e.lines.items()}
                self.since = _now_iso()
                self.line = "XP"
                self.baud, self.parity = self._configured["xp"]
                self._apply()
                self._persist()
        if already:                              # a second enter while the first still waits: also answers only when quiet
            if not e.quiet_lines(QUIET_S):
                log.warning("test mode: a line was still writing %.1f s after enter", QUIET_S)
            return self.state()
        # what may still be running ends (each refuses to start again while the flag is on)
        e.line_test.stop("test_mode")
        e.effects.stop()
        # horns end (leases, manual chain, rhythm) and a write already on a line finishes (a long horn stream is cut
        # between two of its pieces): once enter answered, not one more byte reaches a line
        if not e.quiet_lines(QUIET_S):
            log.warning("test mode: a line was still writing %.1f s after enter", QUIET_S)
        e.board.touch()                          # every screen shows the banner at once
        return self.state()

    def leave(self, confirm: Any) -> dict:
        if confirm is not True:
            raise _bad("confirm")
        e = self.engine
        with self._lock:
            self._stop_locked()
            if self.active:
                if self._restore():              # a port refused its settings: stay in test mode, TX stays gated
                    self._apply()                # the chosen line keeps its test settings
                    raise TestModeError(409, "restore_failed")
                for line in e.lines.values():    # back to normal: TX on, as at every start
                    line.tx_enabled = True
                e.auto_send = True
                e.test_mode_on = False
                self.since = None
                self._persist()
        e.refresh_board()                        # the board gets the current state back on the next step
        e.board.touch()
        return self.state()

    def settings(self, body: dict) -> dict:
        line, baud, parity = body.get("line"), body.get("baud"), body.get("parity")
        if line is not None:
            if not isinstance(line, str) or line.upper() not in LINES:
                raise _bad("bad_line")
            if not self._has(line):
                raise _bad("no_line")
            line = line.upper()
        if baud is not None and (isinstance(baud, bool) or baud not in BAUDS):
            raise _bad("bad_baud")
        if parity is not None and parity not in PARITIES:
            raise _bad("bad_parity")
        with self._lock:
            if not self.active:
                raise TestModeError(409, "test_mode_off")
            self._stop_locked()                  # a repeat never continues with other settings
            changed = (line or self.line, baud or self.baud, parity or self.parity)
            if changed != (self.line, self.baud, self.parity):
                self.line, self.baud, self.parity = changed
                self._apply()
                self._persist()
            return self.state()

    def send(self, body: dict) -> dict:
        """One explicit send. TestModeError 409 ``test_mode_off`` / 400 on bad input; a serial error is an entry with
        ``ok`` false."""
        if not isinstance(body, dict):
            raise _bad("bad_kind")
        kind = body.get("kind")
        if kind not in KINDS:
            raise _bad("bad_kind")
        repeat = body.get("repeat", False)
        if not isinstance(repeat, bool) or (repeat and kind != "pattern"):
            raise _bad("bad_repeat")
        with self._lock:
            if not self.active:
                raise TestModeError(409, "test_mode_off")
            frames = frames_for(kind, self.line, body)
            names = None
            if kind == "board":                  # the clock and score go on XP, the penalties on XD (when it is set up)
                xp, xd = board_frames(body)
                names = ["xp"] * len(xp) + (["xd"] * len(xd) if self._has("XD") else [])
                frames = (xp + xd)[:len(names)]
                no_xd = not self._has("XD")
            self._stop_locked()                  # one thing at a time: a new send ends a running repeat
            entries = self._write(kind, frames, names)
            entry = entries[-1]
            if kind == "board" and no_xd:
                entry["decoded"] += " | XD nicht eingerichtet: Strafzeiten nicht gesendet"
            if repeat and entry["ok"]:
                self._start_repeat(frames)
            return {"entry": entry, "entries": entries, "state": self.state()}

    def stop(self) -> dict:
        """End a running repeat: nothing is written once this returned. Sends nothing."""
        with self._lock:
            t = self._stop_locked()
        if t is not None and t is not threading.current_thread():
            t.join(5.0)                          # the thread itself (it writes nothing more after _stop_locked)
        return self.state()

    def _stop_locked(self) -> threading.Thread | None:
        """Under the lock: the running repeat writes nothing more (it checks its stop event under this lock before
        every write), so no repeat outlives the request that holds the lock. Returns its thread."""
        t, self._repeat = self._repeat, None
        self._repeat_stop.set()
        return t

    # ---- writing --------------------------------------------------------
    def _write(self, kind: str, frames: list[bytes], names: list[str] | None = None) -> list[dict]:
        """Write ``frames`` (under the lock), each on the chosen line or on ``names[i]`` (the board send uses both lines;
        the other line keeps its configured settings). One log entry per line, with that line's own baud and parity; after
        an error the telegrams not written are marked and a line never reached gets a failed entry. The only serial write
        of the test mode."""
        chosen = self.line.lower()
        names = names or [chosen] * len(frames)
        order = list(dict.fromkeys(names))
        entries, failed = [], None
        for name in order:
            mine = [f for f, n in zip(frames, names) if n == name]
            line = self.engine.lines[name]
            written, error = 0, failed and f"not sent: {failed} failed before"
            if not error:
                try:
                    if name == chosen and line.serial_params() != (self.baud, self.parity):
                        line.set_serial_params(self.baud, self.parity)
                    for frame in mine:
                        if written or entries:
                            time.sleep(FRAME_GAP_S)
                        line.send(frame)
                        written += 1
                        self.engine._sent(frame, name)   # the frame monitor sees it as every sent telegram
                except Exception as exc:  # noqa: BLE001 - a dead port is an entry with ok false, never an HTTP error
                    error = f"{type(exc).__name__}: {exc}"
                    failed = name.upper()
            baud, parity = (self.baud, self.parity) if name == chosen else line.serial_params()
            entry = self._entry(kind, mine, error, name.upper(), baud, parity, written)
            entries.append(entry)
            self._log.append(entry)
        self.engine.board.touch()
        return entries

    def _entry(self, kind: str, frames: list[bytes], error: str | None, line: str | None = None,
               baud: int | None = None, parity: str | None = None, written: int | None = None) -> dict:
        """A log entry; ``written`` (when given) marks the telegrams after the first ``written`` as not sent."""
        mark = lambda i, text: text if written is None or i < written else f"{text} (nicht gesendet)"  # noqa: E731
        return {"t": _now_iso(), "kind": kind, "line": line or self.line, "baud": baud or self.baud,
                "parity": parity or self.parity,
                "hex": " | ".join(mark(i, _hex(f)) for i, f in enumerate(frames)),
                "decoded": " | ".join(describe(f) for f in frames), "ok": error is None, "error": error}

    def _start_repeat(self, frames: list[bytes]) -> None:   # under the lock
        self._repeat_stop = stop = threading.Event()
        self._repeat = threading.Thread(target=self._run_repeat, args=(frames, stop), name="test-repeat", daemon=True)
        self._repeat.start()

    def _run_repeat(self, frames: list[bytes], stop: threading.Event) -> None:
        end = time.monotonic() + self.max_s
        n = 1
        start = time.monotonic()
        try:
            while True:
                due = start + n * self.period_s
                if due >= end or stop.wait(max(0.0, due - time.monotonic())):
                    return
                with self._lock:
                    if stop.is_set() or not self.active:
                        return
                    name = self.line.lower()
                    line = self.engine.lines[name]
                    try:
                        for i, frame in enumerate(frames):
                            if i:
                                time.sleep(FRAME_GAP_S)
                            line.send(frame)
                            self.engine._sent(frame, name)
                    except Exception as exc:  # noqa: BLE001 - a failed repeat is logged once and ends the repeat
                        self._log.append(self._entry("pattern", frames, f"{type(exc).__name__}: {exc}"))
                        return
                n += 1
        finally:
            self.engine.board.touch()            # "repeating" changed
