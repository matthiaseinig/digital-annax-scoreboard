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


# The most the assembler holds at once (issue #236 review): every partial file plus the unparsed buffer. The rink
# show.json is 7.6 KB; a peer that keeps sending "more" frames, under one name or many, must not grow the Pi's memory
# without bound.
MAX_FILE = 4 * 1024 * 1024
# Files assembled at the same time; Daslight answers one request at a time and pushes update.json in between.
MAX_PENDING = 4
# The files the driver asks for or Daslight pushes; frames of any other name are dropped, not kept.
EXPECTED_FILES = frozenset({"show.json", "update.json"})


class FrameTooLarge(ValueError):
    """What the assembler holds grew past its cap (``MAX_FILE`` bytes or ``MAX_PENDING`` open files); it has dropped
    everything it held."""


class FrameAssembler:
    """Reassembles chunked frames into whole files; skips bytes before a frame header (resync). Frames of a name
    outside ``names`` (None: any name) are dropped. When the partial files plus the unparsed buffer exceed
    ``max_file`` bytes, or more than ``max_pending`` files are open, it raises FrameTooLarge and drops all it held."""

    def __init__(self, max_file: int = MAX_FILE, names: frozenset[str] | None = None,
                 max_pending: int = MAX_PENDING) -> None:
        self.max_file = max_file
        self.names = names
        self.max_pending = max_pending
        self.buf = bytearray()
        self.partial: dict[str, list[bytes]] = {}
        self.sizes: dict[str, int] = {}
        self.total = 0                       # sum of self.sizes
        self.stats = {"frames": 0, "resyncs": 0, "skipped": 0, "dropped": 0}

    def reset(self) -> None:
        self.buf = bytearray()
        self.partial = {}
        self.sizes = {}
        self.total = 0

    def _refuse(self, why: str) -> FrameTooLarge:
        self.reset()
        return FrameTooLarge(why)

    def _mib(self) -> str:
        mib = 1024 * 1024
        return f"{self.max_file // mib} MiB" if self.max_file % mib == 0 else f"{self.max_file} Bytes"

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
            if self.names is not None and name not in self.names:
                self.stats["dropped"] += length
                events.append({"type": "dropped", "name": name, "length": length})
                continue
            if name not in self.partial and len(self.partial) >= self.max_pending:
                raise self._refuse(f"mehr als {self.max_pending} offene Dateien")
            if self.total + len(data) > self.max_file:
                raise self._refuse(f"{name or 'Datei'}: zusammen über {self._mib()}")
            parts = self.partial.setdefault(name, [])
            parts.append(data)
            self.sizes[name] = self.sizes.get(name, 0) + len(data)
            self.total += len(data)
            if not more:
                del self.partial[name]
                self.total -= self.sizes.pop(name)
                events.append({"type": "file", "opcode": opcode, "name": name, "data": b"".join(parts),
                               "chunks": len(parts)})
        if self.total + len(self.buf) > self.max_file:          # the running total, unparsed bytes included
            raise self._refuse(f"zusammen über {self._mib()}")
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
#
# Daslight 5 writes show.json in one of two styles (``QDasJsonControl::writeShow``, doc 36 5.3; issue #236):
#
# * remote JSON version 1 and 2 (the default of the analysed build 25.0905 and the rink capture of 2026-10-18): a
#   control carries ``uuid``, a button ``state`` ("on"/"off");
# * version 3 and later: the same control carries ``uid`` instead of ``uuid`` and ``stateBoolean`` instead of
#   ``state`` (the version branch at 0x10035ebb9 of the binary). A reader that wants ``uuid`` drops every control of
#   such a show: Daslight is found, the session is online, and no button shows up.
#
# update.json is keyed ``uuid`` in every version (``updateApp`` reads it before the version switch), so a press always
# sends ``uuid``. Pages and controls are a flat list in both styles (``generateShowFile`` loops pages, then their
# controls): nothing nests deeper. ``summarize`` still counts control-like objects outside ``pages[].controls`` so a
# future format change shows up in the diagnosis instead of as an empty list.

STATE_KEYS = ("state", "value", "colour", "tilt", "stateBoolean", "stateFraction", "stateRGB", "statePanFraction",
              "stateTiltFraction")
ID_KEYS = ("uuid", "uid")          # uid: remote JSON version 3


def is_on(value: Any) -> bool:
    """Button states come as booleans, numbers or the strings "on"/"off" (Daslight 5 at the rink sends strings)."""
    if isinstance(value, str):
        return value.strip().lower() in ("on", "true", "1")
    if isinstance(value, bool):
        return value
    return isinstance(value, (int, float)) and value > 0


def control_id(control: Any) -> str | None:
    """The control's id: ``uuid`` (versions 1 and 2) or ``uid`` (version 3); None when it has neither as a string."""
    if not isinstance(control, dict):
        return None
    for key in ID_KEYS:
        v = control.get(key)
        if isinstance(v, str) and v:
            return v
    return None


def control_type(control: dict) -> str:
    """The control type in lower case ("button", "hslider", ...); "" when missing."""
    t = control.get("type")
    return t.strip().lower() if isinstance(t, str) else ""


def is_button(control: Any) -> bool:
    return isinstance(control, dict) and control_type(control) == "button"


def _pages(show: Any) -> list[dict]:
    pages = show.get("pages") if isinstance(show, dict) else None
    return [p for p in pages if isinstance(p, dict)] if isinstance(pages, list) else []


def _page_controls(page: dict) -> list:
    controls = page.get("controls")
    return controls if isinstance(controls, list) else []


def _controls(show: Any):
    for page in _pages(show):
        for c in _page_controls(page):
            if control_id(c) is not None:
                yield page, c


def index_controls(show: Any) -> dict[str, dict]:
    return {control_id(c): c for _page, c in _controls(show)}


def button_on(control: dict) -> bool:
    return is_on(control.get("state", control.get("stateBoolean")))


def _grid(control: dict, key: str, default: int) -> int:
    v = control.get(key)
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else default


def buttons(show: Any) -> list[dict]:
    """Every Touch button, in page order, then row, then column (the Touch grid)."""
    out = []
    for pi, page in enumerate(_pages(show)):
        for c in _page_controls(page):
            uid = control_id(c)
            if uid is None or not is_button(c):
                continue
            x, y = _grid(c, "gridPosX", 0), _grid(c, "gridPosY", 0)
            out.append(((pi, y, x, len(out)),
                        {"uuid": uid, "label": str(c.get("label") or ""), "page": str(page.get("label") or ""),
                         "mode": c.get("mode"), "on": button_on(c), "x": x, "y": y,
                         "w": max(1, _grid(c, "gridWidth", 1)), "h": max(1, _grid(c, "gridHeight", 1))}))
    return [b for _k, b in sorted(out, key=lambda kb: kb[0])]


def _loose_controls(node: Any, depth: int = 0) -> int:
    """Control-like objects (an id and a type) anywhere in ``node``: used to spot controls outside pages[].controls."""
    if depth > 8:
        return 0
    if isinstance(node, dict):
        own = 1 if control_id(node) is not None and isinstance(node.get("type"), str) else 0
        return own + sum(_loose_controls(v, depth + 1) for v in node.values())
    if isinstance(node, list):
        return sum(_loose_controls(v, depth + 1) for v in node)
    return 0


def summarize(show: Any) -> dict:
    """What the show offers the Pi, for the admin's diagnosis (issue #236): project, pages, controls by type, Touch
    buttons, the JSON style, buttons sharing a label, and controls the reader cannot use. ``problem`` names the first
    reason the Pi has no usable button: ``no_pages``, ``empty`` (pages without controls), ``no_buttons`` (controls,
    none a button), ``format`` (controls without an id or outside the pages), or None."""
    pages = _pages(show)
    by_type: dict[str, int] = {}
    unreadable = 0
    version = None
    on_pages = 0
    for page in pages:
        for c in _page_controls(page):
            if not isinstance(c, dict):
                unreadable += 1
                continue
            on_pages += 1
            if control_id(c) is None:
                unreadable += 1
                continue
            if "uid" in c and "uuid" not in c or "stateBoolean" in c and "state" not in c:
                version = 3
            elif version is None and ("uuid" in c or "state" in c):
                version = 2
            kind = control_type(c) or "?"
            by_type[kind] = by_type.get(kind, 0) + 1
    btns = buttons(show)
    labels: dict[str, int] = {}
    for b in btns:
        labels[b["label"]] = labels.get(b["label"], 0) + 1
    outside = max(0, _loose_controls(show) - (on_pages - unreadable))
    if not pages:
        problem = "format" if outside else "no_pages"
    elif not btns and (unreadable or outside):
        problem = "format"
    elif not on_pages:
        problem = "empty"
    elif not btns:
        problem = "no_buttons"
    else:
        problem = None
    project = show.get("projectName") if isinstance(show, dict) else None
    return {"project": project if isinstance(project, str) else None, "pages": len(pages),
            "page_labels": [str(p.get("label") or "") for p in pages], "controls": on_pages,
            "by_type": dict(sorted(by_type.items())), "buttons": len(btns), "json_version": version,
            "unreadable": unreadable, "outside": outside,
            "duplicates": sorted(k for k, n in labels.items() if n > 1), "problem": problem}


def apply_update(index: dict[str, dict], update: Any) -> list[dict]:
    """Apply an update.json to the control index. Returns the changes (``known`` False for a uuid not in the show)."""
    changes = []
    items = update.get("controls") if isinstance(update, dict) else None
    for c in items if isinstance(items, list) else []:
        uid = control_id(c)
        if uid is None:
            continue
        target = index.get(uid)
        new = {k: c[k] for k in STATE_KEYS if k in c}
        if target is not None:
            target.update(new)
        changes.append({"uuid": uid, "known": target is not None, "after": new})
    return changes


def build_button_update(control: dict, on: bool) -> bytes:
    """The compact update.json that switches a Touch button, in the value style the show uses for it ("on"/"off"
    strings at the rink, booleans in doc 36 5.3, ``stateBoolean`` for remote JSON version 3). The id key is always
    ``uuid``: Daslight reads that in every version, also when its show.json says ``uid``."""
    if not isinstance(control, dict):
        raise TypeError("control must be a dict")
    uid = control_id(control)
    if uid is None:
        raise TypeError("control without uuid")
    if not is_button(control):
        raise ValueError(f"{control.get('label') or uid} is a {control.get('type')}, not a button")
    key = "stateBoolean" if "stateBoolean" in control and "state" not in control else "state"
    value: Any = ("on" if on else "off") if isinstance(control.get(key), str) else bool(on)
    return json.dumps({"controls": [{"uuid": uid, key: value}]}, separators=(",", ":")).encode("utf-8")
