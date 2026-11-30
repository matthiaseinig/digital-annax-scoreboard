"""LEGACY view of the ANNAX protocol: bytes as read through a MAX485 receiver with its A/B inputs swapped (first capture, 2026-11-19; the line itself is a 5 V TTL UART).

Kept to decode captures/2026-11-19_daten2.md. The real wire format is ASCII, see protocol.py.
In this inverted view each received byte r of an aligned frame maps to the true character (~r >> 1) & 0x7F.

Original notes:

Everything here is derived from passive captures (see captures/ and
docs/PROTOCOL.md). Confidence levels are noted per item. The bytes are
what a Raspberry Pi UART at 9600-8-N-1 reads from the line.

Confirmed
---------
* Two telegram types, distinguished by the first byte:
  ``0x4F`` time telegram (sent every second while the clock runs, twice,
  about 50 ms apart) and ``0xA7`` score telegram (sent on change).
* Every telegram ends with ``0xF9``. The trailing ``0x00`` in captures is
  the line going idle (break), not a data byte.
* Digit bytes: ``0x81 | ((~d & 0x0F) << 1)``. ``0x81`` (nibble 0xF) is a
  blank digit. Examples: 0 -> 0x9F, 1 -> 0x9D, 9 -> 0x8D.

Hypotheses (consistent with all captured data, not yet tested on the board)
------------------------------------------------------------------------
* Score telegram layout ``A7 HT HU GT GU 81 97 81 81 BF F9``
  (HT/HU = home tens/units, GT/GU = guest tens/units).
* Time telegram: the digit byte before ``F9`` is a status flag
  (1 = clock running tick, 2 = clock stopped). The stop telegram carries the
  tenth of a second at index 8.
* The minute/second bytes of the time telegram are not decoded yet.
  They do not follow the digit-byte pattern, which points to a framing
  issue that needs a bit-level capture to resolve.
"""

from __future__ import annotations

from dataclasses import dataclass, field

TIME_HEADER = 0x4F
SCORE_HEADER = 0xA7
TERMINATOR = 0xF9
BLANK = 0x81

STATUS_RUNNING = 1
STATUS_STOPPED = 2

# Bytes 5..10 of the score telegram, constant in every capture so far.
SCORE_TAIL = bytes.fromhex("81 97 81 81 bf f9")


class ProtocolError(ValueError):
    pass


def encode_digit(d: int | None) -> int:
    """Encode one decimal digit. ``None`` encodes a blank digit."""
    if d is None:
        return BLANK
    if not 0 <= d <= 9:
        raise ProtocolError(f"digit out of range: {d}")
    return 0x81 | ((~d & 0x0F) << 1)


def encode_nibble(n: int) -> int:
    """Encode a raw 4-bit value, including the undecoded codes 0xA..0xE.

    On a BCD-to-7-segment decoder these often render partial glyphs, which is
    worth testing on the board. 0xF is blank.
    """
    if not 0 <= n <= 0xF:
        raise ProtocolError(f"nibble out of range: {n}")
    return 0x81 | ((~n & 0x0F) << 1)


def is_digit_byte(b: int) -> bool:
    return (b & 0xE1) == 0x81


def decode_digit(b: int) -> int | None:
    """Decode a digit byte. Returns ``None`` for blank."""
    if not is_digit_byte(b):
        raise ProtocolError(f"not a digit byte: 0x{b:02x}")
    n = (~(b >> 1)) & 0x0F
    if n == 0x0F:
        return None
    if n > 9:
        raise ProtocolError(f"digit byte 0x{b:02x} decodes to nibble {n:#x}")
    return n


def encode_two_digits(value: int, blank_leading: bool = True) -> bytes:
    if not 0 <= value <= 99:
        raise ProtocolError(f"value out of range for two digits: {value}")
    tens, units = divmod(value, 10)
    t = None if (blank_leading and tens == 0) else tens
    return bytes([encode_digit(t), encode_digit(units)])


def _digits_value(tens: int | None, units: int | None) -> int | None:
    if units is None:
        return None
    return (tens or 0) * 10 + units


@dataclass
class Telegram:
    raw: bytes
    kind: str = "unknown"
    fields: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"hex": self.raw.hex(" "), "kind": self.kind, "fields": self.fields}


def strip_idle(raw: bytes) -> bytes:
    """Remove trailing break bytes (0x00) seen when the line goes idle."""
    end = len(raw)
    while end and raw[end - 1] == 0x00:
        end -= 1
    return raw[:end]


def encode_score(home: int, guest: int) -> bytes:
    """Build a score telegram. Supports 0..99 per team (hundreds not mapped yet)."""
    return bytes([SCORE_HEADER]) + encode_two_digits(home) + encode_two_digits(guest) + SCORE_TAIL


def encode_score_nibbles(nibbles: list[int]) -> bytes:
    """Score telegram from four raw nibbles (home tens, home units, guest tens, guest units)."""
    if len(nibbles) != 4:
        raise ProtocolError("need exactly 4 nibbles")
    return bytes([SCORE_HEADER, *(encode_nibble(n) for n in nibbles)]) + SCORE_TAIL


def decode(raw: bytes) -> Telegram:
    raw = strip_idle(bytes(raw))
    if not raw:
        return Telegram(raw, "empty")
    head = raw[0]
    if head == SCORE_HEADER and len(raw) >= 5:
        t = Telegram(raw, "score")
        try:
            ht, hu, gt, gu = (decode_digit(b) for b in raw[1:5])
            t.fields = {"home": _digits_value(ht, hu), "guest": _digits_value(gt, gu)}
        except ProtocolError as e:
            t.fields = {"error": str(e)}
        t.fields["tail_matches"] = raw[5:] == SCORE_TAIL
        return t
    if head == TIME_HEADER:
        t = Telegram(raw, "time")
        f: dict = {}
        if len(raw) >= 3 and raw[-1] == TERMINATOR and is_digit_byte(raw[-2]):
            status = decode_digit(raw[-2])
            f["status"] = {STATUS_RUNNING: "running", STATUS_STOPPED: "stopped"}.get(status, status)
            if status == STATUS_STOPPED and len(raw) > 8 and is_digit_byte(raw[8]):
                f["tenths"] = decode_digit(raw[8])
        # Undecoded clock region, kept visible for analysis.
        f["clock_bytes"] = raw[2:5].hex(" ")
        t.fields = f
        return t
    return Telegram(raw, "unknown")


def parse_hex(text: str) -> bytes:
    cleaned = text.replace(",", " ").replace("0x", " ").split()
    try:
        return bytes(int(tok, 16) for tok in cleaned)
    except ValueError as e:
        raise ProtocolError(f"invalid hex: {text!r}") from e
