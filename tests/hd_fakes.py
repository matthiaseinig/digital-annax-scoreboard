"""Fakes for the hockeydata team source: synthetic PNGs and a scripted transport. Nothing here touches the network."""
import json
import struct
import zlib

from stadionuhr.hdindex import Resp


def png(w: int, h: int, pixel, ctype: int = 6, pad: int = 0) -> bytes:
    """A PNG of w x h; ``pixel(x, y)`` returns (r, g, b, a) for ctype 6, (r, g, b) for 2, (v,) for 0. ``pad`` bytes of
    ancillary data make the file larger than hockeydata's 200 byte "no logo" placeholder."""
    raw = b"".join(b"\x00" + b"".join(bytes(pixel(x, y)) for x in range(w)) for y in range(h))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0))
    if pad:
        out += chunk(b"tEXt", b"k\x00" + b"x" * pad)
    return out + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def red_on_white(w: int = 20, h: int = 20):
    return png(w, h, lambda x, y: (200, 16, 46, 255) if 4 <= x < 16 and 4 <= y < 16 else (255, 255, 255, 255), pad=300)


class Net:
    """Scripted transport: ``routes`` maps a substring of the URL to a Resp (or a callable returning one). Records the
    calls as (url, headers)."""

    def __init__(self, routes=None):
        self.routes, self.calls = routes or {}, []

    def __call__(self, url, headers=None, max_bytes=0):
        self.calls.append((url, headers or {}))
        for part, r in self.routes.items():
            if part in url:
                return r() if callable(r) else r
        return Resp(404, None, b"")


def ok(payload) -> Resp:
    return Resp(200, None, json.dumps(payload).encode())


def envelope(data, status=1, msg="") -> Resp:
    return ok({"statusId": status, "statusMsg": msg, "data": data})


STANDINGS = {"rows": [
    {"teamId": 11, "teamLongname": "EHC Klostersee Grafing Wölfe", "teamShortname": "EHK", "tableRank": 1},
    {"teamId": 12, "teamLongname": "ESV Kaufbeuren", "teamShortname": "ESV", "tableRank": 2},
    {"teamId": 13, "teamLongname": "TEV Miesbach", "tableRank": 3},                  # hockeydata has no short name
    {"teamId": 11, "teamLongname": "EHC Klostersee Grafing Wölfe", "teamShortname": "EHK", "tableRank": 9},
]}
SCHEDULE = {"rows": [
    {"id": "g1", "homeTeamId": 21, "homeTeamLongName": "EV Füssen", "homeTeamShortName": "EVF",
     "awayTeamId": 22, "awayTeamLongName": "SC Riessersee", "awayTeamShortName": "SCR"}]}
