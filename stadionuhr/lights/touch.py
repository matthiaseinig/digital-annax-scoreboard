"""Pure codecs of the Daslight Remote ("Touch") protocol. No sockets, no I/O: everything here is unit tested.

Ported from the Daslight protocol analyser of the hockey-online project; docs/LIGHTS.md describes the wire format and says
which facts the rink captures confirm and which are inferred.

* Discovery, UDP 2430: a 14-byte probe (``Daslight``, u16 ignored, u32 LE version >= 18); Daslight answers the
  sender's address and source port with 58 bytes (name at 10..20, TCP port at 56) and opens TCP 2431 for that client.
* Session, TCP 2431: frames with a 48-byte little-endian header: ``Daslight``, u16 opcode (0x1F request, 0x20
  response), 32-byte NUL-padded file name, byte 42 "more chunks follow", u16 length at 44, then the body.
* Files: ``show.json`` (the Touch pages and their controls), ``update.json`` (control changes, both directions).
"""

from __future__ import annotations

import json
import re
from typing import Any

APP_ID = b"Daslight"
DISCOVERY_PORT = 2430
TCP_PORT = 2431
OP_PROBE = 0x0000            # what the official app sends (capture); Daslight reads and discards the field
OP_REPLY = 0x00C9
OP_REQUEST = 0x001F
OP_RESPONSE = 0x0020
PROBE_VERSION = 18
HEADER = 48
NAME_SIZE = 32
REPLY_SIZE = 58
MAX_CHUNK = 0xFFFF


def _cstr(buf: bytes, start: int, end: int) -> str:
    part = buf[start:min(end, len(buf))]
    nul = part.find(b"\x00")
    return (part if nul == -1 else part[:nul]).decode("utf-8", "replace")


# ---- discovery, UDP 2430 ---------------------------------------------------------------------------------------

def build_probe(opcode: int = OP_PROBE, version: int = PROBE_VERSION) -> bytes:
    return APP_ID + (opcode & 0xFFFF).to_bytes(2, "little") + (version & 0xFFFFFFFF).to_bytes(4, "little")


def build_reply(name: str, tcp_port: int = TCP_PORT) -> bytes:
    """The 58-byte answer Daslight sends (used by the simulator)."""
    buf = bytearray(REPLY_SIZE)
    buf[0:8] = APP_ID
    buf[8:10] = OP_REPLY.to_bytes(2, "little")
    raw = name.encode("utf-8")[:10]
    buf[10:10 + len(raw)] = raw
    buf[56:58] = (tcp_port & 0xFFFF).to_bytes(2, "little")
    return bytes(buf)


def parse_discovery(buf: bytes) -> dict | None:
    """Classify a UDP 2430 datagram: a Daslight ``reply``, a remote's ``probe``, another Nicolaudie product's probe
    (``other``: same layout, another 8-byte id, e.g. ``Siudi_7B``), or None."""
    if not buf.startswith(APP_ID):
        if len(buf) < 14 or not re.fullmatch(rb"[\x21-\x7e]{8}", buf[:8]):
            return None
        return {"kind": "other", "product": buf[:8].decode("ascii"), "opcode": int.from_bytes(buf[8:10], "little"),
                "version": int.from_bytes(buf[10:14], "little"), "length": len(buf)}
    if len(buf) < 10:
        return None
    opcode = int.from_bytes(buf[8:10], "little")
    if opcode == OP_REPLY or len(buf) >= REPLY_SIZE:
        return {"kind": "reply", "opcode": opcode, "name": _cstr(buf, 10, 20),
                "tcp_port": int.from_bytes(buf[56:58], "little") if len(buf) >= REPLY_SIZE else TCP_PORT,
                "length": len(buf)}
    version = int.from_bytes(buf[10:14], "little") if len(buf) >= 14 else None
    return {"kind": "probe", "opcode": opcode, "version": version,
            "accepted": version is not None and version >= PROBE_VERSION, "length": len(buf)}


# ---- session frames, TCP 2431 ----------------------------------------------------------------------------------

def _header(opcode: int, name: str, length: int, more: bool = False) -> bytearray:
    raw = name.encode("utf-8")
    if len(raw) > NAME_SIZE:
        raise ValueError(f"file name longer than {NAME_SIZE} bytes: {name}")
    h = bytearray(HEADER)
    h[0:8] = APP_ID
    h[8:10] = opcode.to_bytes(2, "little")
    h[10:10 + len(raw)] = raw
    h[42] = 1 if more else 0
    h[44:46] = min(length, MAX_CHUNK).to_bytes(2, "little")
    return h


def build_request(name: str, body: bytes = b"") -> bytes:
    """A client request: ``show.json`` (no body) or ``update.json`` (compact JSON body). Daslight does not read
    bytes 42..47 of a request; like hockey-online we write the body length at 44."""
    if len(body) > MAX_CHUNK:
        raise ValueError("request body too long")
    return bytes(_header(OP_REQUEST, name, len(body))) + body


def build_response(name: str, data: bytes, chunk: int = MAX_CHUNK) -> bytes:
    """Daslight's answer: the file in chunks of at most ``chunk`` bytes, byte 42 set on all but the last."""
    out = bytearray()
    off = 0
    while True:
        part = data[off:off + chunk]
        more = off + chunk < len(data)
        out += _header(OP_RESPONSE, name, len(part), more) + part
        off += chunk
        if not more:
            return bytes(out)


class FrameAssembler:
    """Reassembles chunked frames into whole files; skips bytes before a frame header (resync)."""

    def __init__(self) -> None:
        self.buf = bytearray()
        self.partial: dict[str, list[bytes]] = {}
        self.stats = {"frames": 0, "resyncs": 0, "skipped": 0}

    def push(self, chunk: bytes) -> list[dict]:
        self.buf += chunk
        events: list[dict] = []
        while len(self.buf) >= len(APP_ID):
            if not self.buf.startswith(APP_ID):
                at = self.buf.find(APP_ID, 1)
                drop = at if at != -1 else max(0, len(self.buf) - len(APP_ID) + 1)
                if drop == 0:
                    break
                del self.buf[:drop]
                self.stats["resyncs"] += 1
                self.stats["skipped"] += drop
                events.append({"type": "garbage", "length": drop})
                continue
            if len(self.buf) < HEADER:
                break
            length = int.from_bytes(self.buf[44:46], "little")
            if len(self.buf) < HEADER + length:
                break
            opcode = int.from_bytes(self.buf[8:10], "little")
            name = _cstr(bytes(self.buf[10:10 + NAME_SIZE]), 0, NAME_SIZE)
            more = self.buf[42] == 1
            data = bytes(self.buf[HEADER:HEADER + length])
            del self.buf[:HEADER + length]
            self.stats["frames"] += 1
            events.append({"type": "frame", "opcode": opcode, "name": name, "more": more, "length": length})
            parts = self.partial.setdefault(name, [])
            parts.append(data)
            if not more:
                del self.partial[name]
                events.append({"type": "file", "opcode": opcode, "name": name, "data": b"".join(parts),
                               "chunks": len(parts)})
        return events

    def pending(self) -> int:
        return len(self.buf)


def parse_json(data: bytes | str) -> Any:
    """Remote JSON may carry NUL padding or a newline: take the outermost object."""
    text = data.decode("utf-8", "replace") if isinstance(data, (bytes, bytearray)) else str(data)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("no JSON object found")
    return json.loads(text[start:end + 1])


# ---- show.json and update.json ---------------------------------------------------------------------------------

STATE_KEYS = ("state", "value", "colour", "tilt", "stateBoolean", "stateFraction", "stateRGB", "statePanFraction",
              "stateTiltFraction")


def is_on(value: Any) -> bool:
    """Button states come as booleans, numbers or the strings "on"/"off" (Daslight 5 at the rink sends strings)."""
    if isinstance(value, str):
        return value.strip().lower() in ("on", "true", "1")
    if isinstance(value, bool):
        return value
    return isinstance(value, (int, float)) and value > 0


def _controls(show: Any):
    for page in (show or {}).get("pages") or []:
        if not isinstance(page, dict):
            continue
        for c in page.get("controls") or []:
            if isinstance(c, dict) and isinstance(c.get("uuid"), str):
                yield page, c


def index_controls(show: Any) -> dict[str, dict]:
    return {c["uuid"]: c for _page, c in _controls(show)}


def button_on(control: dict) -> bool:
    return is_on(control.get("state", control.get("stateBoolean")))


def buttons(show: Any) -> list[dict]:
    """Every Touch button, in page order, then row, then column (the Touch grid)."""
    out = []
    pages = [p for p in (show or {}).get("pages") or [] if isinstance(p, dict)]
    for pi, page in enumerate(pages):
        for c in page.get("controls") or []:
            if not isinstance(c, dict) or not isinstance(c.get("uuid"), str) or c.get("type") != "button":
                continue
            x, y = c.get("gridPosX", 0) or 0, c.get("gridPosY", 0) or 0
            out.append(((pi, y, x, len(out)),
                        {"uuid": c["uuid"], "label": str(c.get("label") or ""), "page": str(page.get("label") or ""),
                         "mode": c.get("mode"), "on": button_on(c), "x": x, "y": y,
                         "w": c.get("gridWidth", 1) or 1, "h": c.get("gridHeight", 1) or 1}))
    return [b for _k, b in sorted(out, key=lambda kb: kb[0])]


def apply_update(index: dict[str, dict], update: Any) -> list[dict]:
    """Apply an update.json to the control index. Returns the changes (``known`` False for a uuid not in the show)."""
    changes = []
    items = update.get("controls") if isinstance(update, dict) else None
    for c in items if isinstance(items, list) else []:
        if not isinstance(c, dict) or not isinstance(c.get("uuid"), str):
            continue
        target = index.get(c["uuid"])
        new = {k: c[k] for k in STATE_KEYS if k in c}
        if target is not None:
            target.update(new)
        changes.append({"uuid": c["uuid"], "known": target is not None, "after": new})
    return changes


def build_button_update(control: dict, on: bool) -> bytes:
    """The compact update.json that switches a Touch button, in the value style the show uses for it ("on"/"off"
    strings at the rink, booleans in doc 36 5.3, ``stateBoolean`` for remote JSON version 3)."""
    if not isinstance(control, dict):
        raise TypeError("control must be a dict")
    uuid = control.get("uuid")
    if not uuid or not isinstance(uuid, str):
        raise TypeError("control without uuid")
    if control.get("type") != "button":
        raise ValueError(f"{control.get('label') or control['uuid']} is a {control.get('type')}, not a button")
    key = "stateBoolean" if "stateBoolean" in control and "state" not in control else "state"
    value: Any = ("on" if on else "off") if isinstance(control.get(key), str) else bool(on)
    return json.dumps({"controls": [{"uuid": control["uuid"], key: value}]}, separators=(",", ":")).encode("utf-8")
