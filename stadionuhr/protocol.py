"""ANNAX XP 280 / XD 280 display protocol (ASCII).

Measured 2026-11-21 with the MAX485 receiver polarity corrected (the line is a 5 V TTL UART), 9600 baud 8-N-1:

    a ? 5 3 5 ? = ? ? ? ? 0 0 1 ETX        -> game clock " 5:35", running, counting up

* Telegrams are ASCII and end with ETX (0x03).
* Digits are ASCII "0".."9". "?" (0x3F) is an empty digit, so a digit is 0x30 plus a 4-bit value and
  0x3F is the blank code 0xF.
* Time telegram, header "a", 15 bytes:
    [0] "a"   [1..4] minutes tens, minutes, seconds tens, seconds   [5] "?"   [6] "="
    [7..10] "????" (unknown, constant so far)   [11..13] "001" (status, 1 = running)   [14] ETX
  Sent once per second while the clock runs, repeated after about 40 ms.

* Score telegram, header "b", 12 bytes, sent once per change (measured: guest goal 1, guest goal 2):
    b ? ? 0 ? 1 ? 1 ? ? " " ETX
    [1..3] home, right-aligned: "??6", "?10", "?12"
    [4..6] guest, left-aligned toward the center: 1 -> "?1?", 10 -> "?10"
    The board has two digits per team, no hundreds: [1] and [4] stay blank, scores stop at 99.
    [7] period (confirmed: T10 gives "2", then "3")   [8..9] "??"   [10] " "   [11] ETX
  Measured: goals guest 1 and 2, home 1, then home 6..12 with guest 10, and the clock at 13:09..13:11.

* Horn telegram "f" ETX, repeated back to back (every ~2.1 ms, the line is never idle) for as long as the horn
  sounds. Measured: 09:56:22.015 to .050 and on, "66 03" each.

* Stop telegram "a?045=???7?002": [5] "=", [9] tenths of the stop moment (0:45.7), status 002.
  Status (last digit) is the red lamp left of the clock: 1 = running, lamp off, 2 = stopped, lamp on. The lamp stays
  on until the next telegram. On a restart the running telegram is sent once at once, then twice per new second.
  Same layout at a period end and at a reset ("a?000=???0?002" then the score telegram).
* Period end (measured at 20:00 of the 3rd period):
    e ETX                                   (automatic horn, fixed length, timed by the board)
    a 2 0 0 0 = ? ? ? 0 ? 0 0 2 ETX          (stopped: "=" moves to [5], [9] digit "0", status 002)
    a B0 B0 B0 B0 = ? ? ? 1 ? 0 0 2 ETX      (repeat: all four digits 0xB0, not the time, [9] "1")
  Hypothesis: 0xB0 = dark digit, the board blinks the final time; [9] = blink phase. To confirm with more lines.

* Horns: "e" ETX = automatic horn with a fixed length (period end, timeout end), "f" ETX = manual horn (T7),
  repeated for as long as it sounds.
* Timeouts (XP T9 home, T11 guest): the main clock shows the 30 s countdown, twice per second, lamp stays on.
  "Timeout taken" markers stay set for the rest of the game (stopped layout):
    [7] "8" home taken   [8] "8" guest taken   [11] "1" home taken   [12] "1" guest taken   [13] 2 = stopped
    a?026=?8???102   home timeout running, 26 s left
    a?004=?88??112   guest timeout running (home already taken), 4 s left
    e, a?048=?888?112   end of the guest timeout: automatic horn, game time 0:48.8 stopped, both markers
  Running layout uses the same marker positions: a?110?=88??111 (1:10 running, both taken).
* Clear (T1) and switching the XP 280 off, whole board dark, lamp off:  a??????????   ETX  (status three spaces)  then  b????????? ETX

* SHIFT+T2 "Betriebsart fixieren": dark telegram (a B0 B0 B0 B0 ...) plus 0x11 ETX. Not needed for game operation.

XD 280 (penalties, own cable), measured 2026-11-21:
* "g" = home penalties, "h" = guest penalties, each 12 bytes, sent together (h 14 ms after g), once on every
  change and once per second while penalties run (the board does not count penalties itself):
    g ? ? ? ? 3 7 ? ? ? 5 ETX     [5..6] row 1 ("37" = 37 s left), [9..10] row 2 ("?5" = 5 min)
  Rows show whole minutes while >= 1:00, seconds below. An expired row shows "0" until deleted (XD behaviour).
  [1] "=" 10-min lamp 1 (T16 home / T12 guest), [2] "=" 10-min lamp 2 (T17 / T13): the two small lamps next to
  "10 Min" on each side. No digits, the XD counts the 10 minutes itself. Measured with two 10-min penalties per
  team plus guest 2 and 5 min: g==???????? / h==??56???5. [3..4] and [7..8] not known yet.

* Last minute of every period (#259, not captured, the XP 280 at the rink counts up), in both counting directions
  (a counting-up clock shows the time left from 19:00 of a 20-minute period on): seconds on D1 D2
  (leading blank), tenth on D3, hundredth on D4, in the measured running layout: a?947?=????001 = " 9:47" running,
  a5999?=????001 = "59:99". Stop: the measured stop layout with the same four digits and the tenth in [9]:
  a?947=???4?002. Sent at most every ``last_minute_interval_ms`` (config, 50..100 ms, default 55), the value is the
  remaining time at the instant of sending, rounded down to the hundredth.
  Stopped in the last minute (#329, not captured): the stop telegram blinks, 0.5 s as is, 0.5 s with the four clock
  digits and [9] blank ("?", the captured dark digit), status 002 and the markers unchanged: a?947=???4?002 /
  a????=?????002. Never at 0.00 (a period end stays static) and never after the game.

Still hypotheses: [9] of the stop telegram as the tenths of the stop moment, the dark repeat after a period end as
the board's blink phase, the last-minute layout above (seconds, tenth and hundredth on the four clock digits, and
whether the board keeps up with a telegram every 50 to 100 ms), and the XD bytes [3..4] and [7..8].
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, Decimal

from . import legacy

ETX = 0x03
BLANK = 0x3F            # "?"
TIME_HEADER = 0x61      # "a"
HORN = b"f\x03"
AUTO_HORN = b"e\x03"    # automatic horn, fixed length
# Stop telegram. [1..4] mm:ss, [9] tenths of the stop moment, status 002 (red lamp on).
TIME_STOP_TEMPLATE = b"a2000=???0?002\x03"
BYTE_S = 10 / 9600      # one 8-N-1 byte at 9600 baud
SCORE_HEADER: int | None = 0x62   # "b"

STATUS_RUNNING = 1
STATUS_STOPPED = 2

# Running telegram as captured, digits [1..4] and status [11..13] are filled in by encode_time.
TIME_TEMPLATE = b"a?000?=????001\x03"
# Score telegram as captured (home 0, guest 1, period 1). Digits and period are filled in by encode_score.
SCORE_TEMPLATE = b"b??0?1?1?? \x03"


class ProtocolError(ValueError):
    pass


def encode_digit(d: int | None) -> int:
    """ASCII digit, ``None`` is blank ("?")."""
    if d is None:
        return BLANK
    if not 0 <= d <= 9:
        raise ProtocolError(f"digit out of range: {d}")
    return 0x30 + d


def encode_nibble(n: int) -> int:
    """Raw 4-bit code 0x0..0xF as 0x30 + n (0xA..0xE are ":;<=>", 0xF is blank)."""
    if not 0 <= n <= 0xF:
        raise ProtocolError(f"nibble out of range: {n}")
    return 0x30 + n


def is_digit_byte(b: int) -> bool:
    return 0x30 <= b <= 0x3F


def decode_digit(b: int) -> int | None:
    if not is_digit_byte(b):
        raise ProtocolError(f"not a digit byte: 0x{b:02x}")
    n = b - 0x30
    if n == 0xF:
        return None
    if n > 9:
        raise ProtocolError(f"digit byte 0x{b:02x} is code {n:#x}")
    return n


def encode_two_digits(value: int, blank_leading: bool = True) -> bytes:
    if not 0 <= value <= 99:
        raise ProtocolError(f"value out of range for two digits: {value}")
    tens, units = divmod(value, 10)
    return bytes([encode_digit(None if blank_leading and tens == 0 else tens), encode_digit(units)])


def _value(digits: bytes) -> int | None:
    vals = [decode_digit(b) for b in digits]
    if all(v is None for v in vals):
        return None
    return int("".join(str(v or 0) for v in vals))


@dataclass
class Telegram:
    raw: bytes
    kind: str = "unknown"
    fields: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"hex": self.raw.hex(" "), "kind": self.kind, "fields": self.fields}


def strip_idle(raw: bytes) -> bytes:
    """Remove trailing 0x00 (line idle / break, only seen with the inverted wiring)."""
    end = len(raw)
    while end and raw[end - 1] == 0x00:
        end -= 1
    return raw[:end]


def ascii_text(raw: bytes) -> str:
    return "".join(chr(b) if 32 <= b < 127 else f"<{b:02x}>" for b in raw)


def _set_timeout_markers(out: bytearray, home: bool, guest: bool) -> None:
    """"Timeout taken" markers in the stopped layout: [7] home, [8] guest ("8"), status [11] home, [12] guest ("1")."""
    out[7] = encode_digit(8) if home else BLANK
    out[8] = encode_digit(8) if guest else BLANK
    out[11] = ord("1") if home else ord("0")
    out[12] = ord("1") if guest else ord("0")


CLEAR = [b"a??????????   \x03", b"b????????? \x03"]


def encode_clear() -> list[bytes]:
    """Blank the whole board (time, lamp, score, period), as T1 does."""
    return list(CLEAR)


def encode_time(seconds: float, status: int = STATUS_RUNNING, template: bytes = TIME_TEMPLATE,
                home_timeout: bool = False, guest_timeout: bool = False) -> bytes:
    """Time telegram for the shown clock value (mm:ss, leading minute digit blank).
    Running layout with "timeout taken" markers: a?110?=88??111."""
    s = max(0, int(seconds))
    m, sec = divmod(s, 60)
    if m > 99:
        raise ProtocolError(f"clock out of range: {seconds}")
    out = bytearray(template)
    out[1:3] = encode_two_digits(m)
    out[3:5] = encode_two_digits(sec, blank_leading=False)
    out[11:14] = f"{status:03d}".encode()
    if home_timeout or guest_timeout:
        _set_timeout_markers(out, home_timeout, guest_timeout)
    return bytes(out)


def encode_time_of_day(hour: int, minute: int) -> bytes:
    """Idle clock: HH:MM in the mm:ss digits ("a1945?=????001"), zero padded, status 1 (running layout, lamp off).
    Not captured from an original controller: the layout is the measured running telegram with other digits."""
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ProtocolError(f"time of day out of range: {hour}:{minute}")
    out = bytearray(TIME_TEMPLATE)
    out[1:3] = encode_two_digits(hour, blank_leading=False)
    out[3:5] = encode_two_digits(minute, blank_leading=False)
    return bytes(out)


LAST_MINUTE_S = 60       # below this much time left the board shows seconds, tenths and hundredths (#259)


def last_minute_hundredths(seconds: float) -> int:
    """Remaining time in whole hundredths, strictly rounded down (never up: 0.00 is shown only when less than 0.01 is
    left, a value is never shown before the clock has reached it), at most 59.99. Computed on the shortest decimal form
    of the float, so 9.47 is 947 (its binary value 9.4699999... must not read 9.46) and 59.999999999 is 5999, never
    6000."""
    if not seconds > 0:                         # also NaN
        return 0
    if seconds >= LAST_MINUTE_S:                # also inf
        return LAST_MINUTE_S * 100 - 1
    hundredths = int((Decimal(repr(float(seconds))) * 100).to_integral_value(rounding=ROUND_FLOOR))
    return min(hundredths, LAST_MINUTE_S * 100 - 1)


def _last_minute_digits(seconds: float) -> bytes:
    """Last minute on the four clock digits (#259): D1 D2 = seconds (leading blank), D3 = tenth, D4 = hundredth.
    59.99 -> "5999" (board: 59:99), 9.47 -> "?947" (board: " 9:47"), 0.05 -> "?005", 0.0 -> "?000"."""
    secs, frac = divmod(last_minute_hundredths(seconds), 100)
    tenth, hundredth = divmod(frac, 10)
    return encode_two_digits(secs) + bytes([encode_digit(tenth), encode_digit(hundredth)])


def encode_time_last_minute(seconds: float, home_timeout: bool = False, guest_timeout: bool = False) -> bytes:
    """Running time telegram in the last minute of a countdown: seconds, tenths and hundredths on the clock digits
    (running layout, status 001). Paced by the engine, at most one per ``last_minute_interval``."""
    out = bytearray(encode_time(0, home_timeout=home_timeout, guest_timeout=guest_timeout))
    out[1:5] = _last_minute_digits(seconds)
    return bytes(out)


def encode_time_stopped(seconds: float, digit9: int | None = 0, dark: bool = False,
                        home_timeout: bool = False, guest_timeout: bool = False, last_minute: bool = False) -> bytes:
    """Stop telegram (status 002, red lamp on). ``digit9`` is the tenths digit of the stop moment.
    ``digit9`` None leaves [9] blank (timeout countdown).
    ``dark`` gives the repeat captured after a period end (four digits 0xB0, digit 9 = 1).
    ``home_timeout`` / ``guest_timeout``: "timeout taken" markers (captured after both timeouts: a?048=?888?112).
    ``last_minute`` (#259): ``seconds`` is the exact remaining time of the stop moment; the clock digits show it as
    seconds, tenth and hundredth (9.47 -> "?947") and [9] its tenth (``digit9`` is ignored)."""
    out = bytearray(encode_time(seconds, STATUS_STOPPED, template=TIME_STOP_TEMPLATE))
    if dark:
        out[1:5] = b"\xb0" * 4   # captured as B0 B0 B0 B0 regardless of the time (dark digits, blink phase)
    if last_minute:
        out[1:5] = _last_minute_digits(seconds)
        digit9 = last_minute_hundredths(seconds) % 100 // 10
    out[9] = encode_digit(digit9)
    _set_timeout_markers(out, home_timeout, guest_timeout)
    return bytes(out)


def blank_clock_digits(frame: bytes) -> bytes:
    """A time telegram with its four clock digits and [9] blank ("?"), everything else as is: the status (red lamp)
    and the "timeout taken" markers stay. The off phase of a stopped clock blinking in the last minute (#329). "?" is
    the code the original controller sends for a dark digit (the leading blank of every time telegram, and T1 clear
    a??????????, captures/2026-11-21_ascii_korrekte_polaritaet.md); no native blink of the board is captured."""
    if len(frame) != 15 or frame[0] != TIME_HEADER or frame[-1] != ETX:
        raise ProtocolError(f"not a time telegram: {frame!r}")
    out = bytearray(frame)
    out[1:5] = bytes([BLANK]) * 4
    out[9] = BLANK
    return bytes(out)


def encode_timeout(remaining: float, home_timeout: bool, guest_timeout: bool) -> bytes:
    """Timeout countdown on the main clock, stopped layout, markers of the timeouts taken (incl. the running one).
    Captured: home a?026=?8???102, guest (after home) a?004=?88??112. The stop layout with [9] blank."""
    return encode_time_stopped(remaining, None, False, home_timeout, guest_timeout)


HOME_PEN_HEADER = 0x67   # "g"
GUEST_PEN_HEADER = 0x68  # "h"


def _pen_digits(display: str) -> bytes:
    """Two-digit penalty row, right-aligned, blank = "?" ("2" -> "?2", "37" -> "37", "" -> "??")."""
    d = display[-2:].rjust(2, "?") if display else "??"
    return d.encode()


def encode_penalties(team: str, row1: str, row2: str, ten_min: bool = False, ten_min2: bool = False) -> bytes:
    """XD 280 penalty telegram for one team. row1/row2 are the board texts ("2", "5", "37" or "").
    ``ten_min`` / ``ten_min2`` light the two "10 Min" lamps ("=" at [1] and [2])."""
    out = bytearray(b"??????????\x03")
    if ten_min:
        out[0] = ord("=")
    if ten_min2:
        out[1] = ord("=")
    out[4:6] = _pen_digits(row1)
    out[8:10] = _pen_digits(row2)
    return bytes([HOME_PEN_HEADER if team == "home" else GUEST_PEN_HEADER]) + bytes(out)


# ---- free digits (Gott-Modus, docs/SPEC.md 4.10) -------------------------------------------------------------
# Each digit is 0..9 or None (blank "?"), placed in the measured layouts above. Which digit combinations the board
# shows as sent (e.g. a seconds tens digit above 5, a non-blank minutes tens digit in the running layout, "88" in a
# penalty row) is not measured: the board is a plain display, so it is expected but needs a test on the real board.

def encode_time_digits(digits, lamp: bool = False) -> bytes:
    """Time telegram with four free clock digits. ``lamp`` False: the measured running layout, status 001 (red lamp
    off): "a1234?=????001". ``lamp`` True: the measured stop layout with [9] blank, status 002 (red lamp on), the
    bytes of the captured timeout countdown without markers: "a8888=?????002"."""
    if len(digits) != 4:
        raise ProtocolError("need exactly 4 clock digits")
    out = bytearray(TIME_STOP_TEMPLATE if lamp else TIME_TEMPLATE)
    out[1:5] = bytes(encode_digit(d) for d in digits)
    if lamp:
        out[9] = BLANK
    return bytes(out)


def encode_score_digits(home10, home1, guest10, guest1, period) -> bytes:
    """Score telegram with free digits: home [2][3], guest [5][6] (the left guest digit is [5], measured "?1?" for 1
    and "?10" for 10), period [7]. [1] and [4] stay blank (no hundreds digits on the board)."""
    out = bytearray(SCORE_TEMPLATE)
    out[1:8] = bytes([BLANK, encode_digit(home10), encode_digit(home1), BLANK,
                      encode_digit(guest10), encode_digit(guest1), encode_digit(period)])
    return bytes(out)


def encode_penalty_digits(team: str, row1, row2, ten_min: bool = False, ten_min2: bool = False) -> bytes:
    """XD 280 penalty telegram with free row digits: row 1 [5][6], row 2 [9][10], 10-min lamps [1][2] ("=").
    [3..4] and [7..8] stay "?" (meaning not known)."""
    if len(row1) != 2 or len(row2) != 2:
        raise ProtocolError("need exactly 2 digits per penalty row")
    out = bytearray(b"??????????\x03")
    if ten_min:
        out[0] = ord("=")
    if ten_min2:
        out[1] = ord("=")
    out[4:6] = bytes(encode_digit(d) for d in row1)
    out[8:10] = bytes(encode_digit(d) for d in row2)
    return bytes([HOME_PEN_HEADER if team == "home" else GUEST_PEN_HEADER]) + bytes(out)


def encode_period_end(seconds: float, horn: bool = True) -> list[bytes]:
    """Telegram sequence the XP 280 sends when a period ends, as captured. ``horn`` False drops the "e"."""
    frames = [encode_time_stopped(seconds, 0), encode_time_stopped(seconds, 1, dark=True)]
    return [AUTO_HORN, *frames] if horn else frames


def encode_horn(seconds: float) -> bytes:
    """Back-to-back horn telegrams covering ``seconds`` (the board sounds while they keep arriving)."""
    n = max(1, round(seconds / (len(HORN) * BYTE_S)))
    return HORN * n


HORN_CHUNK_S = 0.05     # a horn stream leaves the TX queue in pieces of this length (24 telegrams, as a held-horn chunk)


def horn_chunks(frame: bytes) -> list[bytes]:
    """``frame`` as the TX queue writes it: a horn stream longer than HORN_CHUNK_S in pieces of whole "f" telegrams
    (the queue's gate is checked between two pieces, so a closed gate cuts a long blast within HORN_CHUNK_S), any other
    frame whole. The pieces joined are ``frame``."""
    size = len(encode_horn(HORN_CHUNK_S))
    if len(frame) <= size or frame != HORN * (len(frame) // len(HORN)):
        return [frame]
    return [frame[i:i + size] for i in range(0, len(frame), size)]


# ---- raw characters (test mode board editor, issue #235) -----------------------------------------------------
# Experiment: any printable ASCII byte placed as is into one digit position, to see what the board renders. Never a
# control byte (so never ETX inside a telegram) and never a telegram header byte.
RAW_HEADERS = frozenset({TIME_HEADER, SCORE_HEADER, HOME_PEN_HEADER, GUEST_PEN_HEADER, ord("e"), ord("f")})


def encode_raw_char(ch: str) -> int:
    """The byte of one raw experimental character: printable ASCII 0x20..0x7E, no header byte (a b e f g h)."""
    if not isinstance(ch, str) or len(ch) != 1 or not 0x20 <= ord(ch) <= 0x7E or ord(ch) in RAW_HEADERS:
        raise ProtocolError(f"raw character not allowed: {ch!r}")
    return ord(ch)


def place_raw(frame: bytes, raw: dict[int, str]) -> bytes:
    """``frame`` with the raw characters ``{position: char}`` placed into their byte positions. The header (0) and the
    last byte (ETX) are never replaced, so the telegram keeps exactly one ETX at its end and no other control byte."""
    out = bytearray(frame)
    for pos, ch in raw.items():
        if not 0 < pos < len(out) - 1:
            raise ProtocolError(f"raw position outside the digits: {pos}")
        out[pos] = encode_raw_char(ch)
    return bytes(out)


MAX_SCORE = 99   # the board has two digits per team, no hundreds


def encode_score(home: int, guest: int, period: int | None = 1) -> bytes:
    """Score telegram, 0..99 per team. [1] and [4] (hundreds positions in the telegram) always stay blank."""
    for name, v in (("home", home), ("guest", guest)):
        if not 0 <= v <= MAX_SCORE:
            raise ProtocolError(f"{name} score out of range 0..{MAX_SCORE}: {v}")
    out = bytearray(SCORE_TEMPLATE)
    out[1] = BLANK
    out[2:4] = encode_two_digits(home)
    out[4:7] = _guest_digits(guest)
    out[7] = encode_digit(period if period is not None and 0 <= period <= 9 else None)
    return bytes(out)


def encode_score_blank() -> bytes:
    """Score telegram with every digit blank (home, guest, period), the "b" half of the clear telegram: "b????????? ".
    Idle clock: the board shows the time of day and no score."""
    out = bytearray(SCORE_TEMPLATE)
    out[1:8] = bytes([BLANK]) * 7
    return bytes(out)


def _guest_digits(guest: int) -> bytes:
    """Guest score is left-aligned toward the center: 1 -> "?1?", 10 -> "?10"."""
    if guest < 10:
        return bytes([BLANK, encode_digit(guest), BLANK])
    return bytes([BLANK]) + encode_two_digits(guest, blank_leading=False)


def _decode_guest(field: bytes) -> int:
    digits = [decode_digit(b) for b in field]
    return int("".join(str(d) for d in digits if d is not None) or "0")


def encode_score_nibbles(nibbles: list[int]) -> bytes:
    """Score telegram from four raw codes (home tens, home units, guest tens, guest units), for effects."""
    if len(nibbles) != 4:
        raise ProtocolError("need exactly 4 nibbles")
    out = bytearray(SCORE_TEMPLATE)
    out[1] = BLANK
    out[2:4] = bytes(encode_nibble(n) for n in nibbles[:2])
    out[4] = BLANK
    out[5:7] = bytes(encode_nibble(n) for n in nibbles[2:])
    return bytes(out)


def decode(raw: bytes) -> Telegram:
    raw = strip_idle(bytes(raw))
    if not raw:
        return Telegram(raw, "empty")
    head = raw[0]
    if head in (legacy.TIME_HEADER, legacy.SCORE_HEADER):
        t = legacy.decode(raw)
        t.kind = "legacy-" + t.kind
        return t
    if len(raw) % 2 == 0 and raw == HORN * (len(raw) // 2):
        n = len(raw) // 2
        return Telegram(raw, "horn", {"count": n, "duration_ms": round(n * len(HORN) * BYTE_S * 1000)})
    if raw == AUTO_HORN:
        return Telegram(raw, "auto_horn", {"text": "e"})
    if raw[-1] != ETX:
        return Telegram(raw, "unknown", {"text": ascii_text(raw)})
    if head == TIME_HEADER and len(raw) == 15:
        f: dict = {"text": ascii_text(raw)}
        try:
            dark = any(b & 0x80 for b in raw[1:5])
            if dark:
                f["dark"] = True
            digits = bytes(b & 0x7F for b in raw[1:5])
            m, s = _value(digits[0:2]) or 0, _value(digits[2:4]) or 0
            f["clock"] = f"{m}:{s:02d}"
            f["seconds"] = m * 60 + s
            status = int(raw[11:14].decode())
            f["status"] = {STATUS_RUNNING: "running", STATUS_STOPPED: "stopped"}.get(status % 10, status)
            taken = [team for team, d in (("home", raw[11]), ("guest", raw[12])) if d == ord("1")]
            if taken:
                f["timeouts_taken"] = taken
        except (ProtocolError, ValueError) as e:
            f["error"] = str(e)
        f["unknown"] = ascii_text(raw[5:11])
        return Telegram(raw, "time", f)
    if head in (HOME_PEN_HEADER, GUEST_PEN_HEADER) and len(raw) == 12:
        rows = [ascii_text(raw[5:7]).replace("?", ""), ascii_text(raw[9:11]).replace("?", "")]
        return Telegram(raw, "penalties", {"text": ascii_text(raw), "team": "home" if head == HOME_PEN_HEADER else "guest",
                                           "rows": rows, "ten_min": [raw[1] == ord("="), raw[2] == ord("=")],
                                           "unknown": ascii_text(raw[3:5] + raw[7:9])})
    if head == SCORE_HEADER and len(raw) == 12:
        f = {"text": ascii_text(raw)}
        try:
            f["home"], f["guest"] = _value(raw[1:4]) or 0, _decode_guest(raw[4:7])
            f["period"] = decode_digit(raw[7]) if is_digit_byte(raw[7]) else None
        except ProtocolError as e:
            f["error"] = str(e)
        f["unknown"] = ascii_text(raw[8:11])
        return Telegram(raw, "score", f)
    return Telegram(raw, "ascii", {"text": ascii_text(raw), "header": chr(head) if 32 <= head < 127 else head})


def parse_hex(text: str) -> bytes:
    cleaned = text.replace(",", " ").replace("0x", " ").split()
    try:
        return bytes(int(tok, 16) for tok in cleaned)
    except ValueError as e:
        raise ProtocolError(f"invalid hex: {text!r}") from e
