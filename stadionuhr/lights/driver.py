"""Light drivers. One interface, so an OSC driver can join the Touch driver later (docs/LIGHTS.md, "Drivers").

A driver is used from one thread only (the light worker, or the rink test CLI): it is not thread safe, and every
call returns within a few seconds (socket timeouts), never later.

``TouchDriver`` talks the Daslight Remote protocol like the phone app (port of hockey-online's Daslight analyser):

1. ``connect``: a probe to UDP 2430 of the PC (Daslight opens TCP 2431 for a client only after its probe), then TCP
   2431, then ``show.json``.
2. ``press``: an ``update.json`` frame in the show's value style. Nothing is assumed: the press is confirmed only by
   re-reading ``show.json`` about 0.8 s later (``refresh`` resolves it).
3. ``refresh``: Daslight pushed nothing at the rink, so the state is polled (``show.json`` again). A push that does
   arrive is applied on the way.
4. ``keepalive``: the probe again every 20 s, like the official app and the analyser.
"""

from __future__ import annotations

import contextlib
import ipaddress
import socket
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from . import touch

CONFIRMED, UNCONFIRMED, FAILED = "confirmed", "unconfirmed", "failed"


class DriverError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class LightDriver(Protocol):
    kind: str
    host: str

    @property
    def connected(self) -> bool: ...
    @property
    def project(self) -> str | None: ...
    @property
    def remote_name(self) -> str | None: ...
    def connect(self) -> None: ...
    def close(self) -> None: ...
    def buttons(self) -> list[dict]: ...
    def refresh(self) -> list[dict]: ...
    def press(self, button_id: str, on: bool) -> None: ...
    def keepalive(self) -> None: ...


@dataclass
class Pending:
    uuid: str
    want: bool
    at: float


# The rink LAN: the RFC 1918 ranges and link-local (a device without DHCP). Not ``is_private``: that also takes
# 0.0.0.0/8, 240.0.0.0/4, 198.18.0.0/15, 192.0.0.0/24 and the documentation ranges, none of which is a rink device.
LAN_NETS = tuple(ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"))
LOOPBACK_NET = ipaddress.IPv4Network("127.0.0.0/8")


def valid_host(host: str, allow_loopback: bool = True) -> bool:
    """An IPv4 address of the rink LAN (RFC 1918 or link-local), or loopback for the simulator and tests."""
    try:
        ip = ipaddress.IPv4Address(host)
    except (ipaddress.AddressValueError, ValueError):
        return False
    if ip in LOOPBACK_NET:
        return allow_loopback
    return any(ip in n for n in LAN_NETS)


class TouchDriver:
    kind = "touch"

    def __init__(self, host: str, discovery_port: int = touch.DISCOVERY_PORT, tcp_port: int = touch.TCP_PORT,
                 timeout_s: float = 1.5, probe_wait_s: float = 1.0, read_timeout_s: float = 3.0,
                 clock: Callable[[], float] = time.monotonic):
        self.host = host
        self.discovery_port = discovery_port
        self.tcp_port = tcp_port
        self.timeout_s = timeout_s
        self.probe_wait_s = probe_wait_s
        self.read_timeout_s = read_timeout_s
        self.clock = clock
        self.sock: socket.socket | None = None
        self.asm = touch.FrameAssembler(names=touch.EXPECTED_FILES)
        self.show: dict | None = None
        self.index: dict[str, dict] = {}
        self.pending: list[Pending] = []
        self._name: str | None = None
        self.pushes = 0
        # the last raw answers, for the admin's diagnosis and capture download (issue #236): bytes as received,
        # with the wall clock time they arrived (time.time, not ``clock``)
        self.last_reply: bytes | None = None
        self.last_reply_at: float | None = None
        self.last_show: bytes | None = None
        self.last_show_at: float | None = None
        self.last_show_chunks = 0
        self._diag: tuple[bytes | None, dict] | None = None

    # ---- state ------------------------------------------------------------------------------------------------
    @property
    def connected(self) -> bool:
        return self.sock is not None

    @property
    def project(self) -> str | None:
        return self.show.get("projectName") if isinstance(self.show, dict) else None

    @property
    def remote_name(self) -> str | None:
        return self._name

    def buttons(self) -> list[dict]:
        return touch.buttons(self.show) if self.show else []

    def diagnosis(self) -> dict | None:
        """What the last show.json offers (touch.summarize), None before the first one. Kept until Daslight sends a
        show.json with other bytes: the poll re-reads the show every few seconds, mostly unchanged."""
        if self.show is None:
            return None
        if self._diag is None:
            self._diag = (self.last_show, touch.summarize(self.show))
        return self._diag[1]

    def is_on(self, uuid: str) -> bool | None:
        c = self.index.get(uuid)
        return None if c is None else touch.button_on(c)

    # ---- session ----------------------------------------------------------------------------------------------
    def probe(self) -> dict | None:
        """One probe to the PC; the reply (name, TCP port) or None. Daslight answers the sender's port."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.settimeout(self.probe_wait_s)
            try:
                udp.sendto(touch.build_probe(), (self.host, self.discovery_port))
                deadline = self.clock() + self.probe_wait_s
                while True:
                    left = deadline - self.clock()
                    if left <= 0:
                        return None
                    udp.settimeout(left)
                    data, addr = udp.recvfrom(2048)
                    r = touch.parse_discovery(data)
                    if addr[0] == self.host and r and r["kind"] == "reply":
                        self._name = r["name"] or self._name
                        self.last_reply, self.last_reply_at = bytes(data), time.time()
                        return r
            except (TimeoutError, OSError):
                return None

    def connect(self) -> None:
        self.close()
        reply = self.probe()     # no reply is not fatal: the probe itself is what opens the listener
        port = reply["tcp_port"] if reply and reply.get("tcp_port") else self.tcp_port
        try:
            sock = socket.create_connection((self.host, port), timeout=self.timeout_s)
        except OSError as e:
            raise DriverError("offline", f"Daslight auf {self.host} nicht erreichbar ({e.__class__.__name__})") from e
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock = sock
        self.asm = touch.FrameAssembler(names=touch.EXPECTED_FILES)
        try:
            self.refresh()
        except DriverError:
            self.close()
            raise

    def close(self) -> None:
        if self.sock is not None:
            with contextlib.suppress(OSError):
                self.sock.close()
        self.sock = None
        self.pending.clear()

    def _fail(self, what: str, e: BaseException | None = None) -> DriverError:
        self.close()
        return DriverError("offline", f"Verbindung zu Daslight verloren ({what})" + (f": {e}" if e else ""))

    def _send(self, frame: bytes) -> None:
        if self.sock is None:
            raise DriverError("offline", "Nicht mit Daslight verbunden")
        try:
            self.sock.settimeout(self.timeout_s)
            self.sock.sendall(frame)
        except OSError as e:
            raise self._fail("senden", e) from e

    def _handle_file(self, f: dict) -> str:
        if f["name"] == "show.json":
            # kept before parsing: an unreadable show.json is exactly what the capture is for
            self.last_show, self.last_show_at, self.last_show_chunks = f["data"], time.time(), f.get("chunks", 1)
            show = touch.parse_json(f["data"])
            if not isinstance(show, dict):
                raise ValueError("show.json is not an object")
            self.show = show
            self.index = touch.index_controls(show)
            if self._diag is not None and self._diag[0] != f["data"]:
                self._diag = None
        elif f["name"] == "update.json":
            with contextlib.suppress(ValueError):
                touch.apply_update(self.index, touch.parse_json(f["data"]))
                self.pushes += 1
        return f["name"]

    def _read_until(self, name: str | None, deadline: float) -> bool:
        """Read frames until the file ``name`` arrived (True) or the deadline passed. ``name`` None: take what is
        there without waiting (pushes)."""
        if self.sock is None:
            raise DriverError("offline", "Nicht mit Daslight verbunden")
        while True:
            left = deadline - self.clock()
            if name is None:
                left = 0.0
            elif left <= 0:
                return False
            try:
                self.sock.settimeout(max(left, 0.0) if name is not None else 0.0)
                data = self.sock.recv(65536)
            except (TimeoutError, BlockingIOError):
                return False
            except OSError as e:
                raise self._fail("lesen", e) from e
            if not data:
                raise self._fail("vom PC geschlossen")
            try:
                events = self.asm.push(data)
            except touch.FrameTooLarge as e:
                self.close()
                raise DriverError("offline", f"Daslight schickt eine zu große Antwort ({e}), Verbindung getrennt. "
                                  "Daslight neu starten und neu verbinden.") from e
            for ev in events:
                if ev["type"] == "file":
                    try:
                        got = self._handle_file(ev)
                    except ValueError as e:
                        raise self._fail("show.json unlesbar", e) from e
                    if name is not None and got == name:
                        return True

    def refresh(self) -> list[dict]:
        """Re-read show.json (the poll; ``resolve`` then judges the pending presses). Raises DriverError when Daslight
        does not answer within ``read_timeout_s`` (the session is then closed)."""
        self._send(touch.build_request("show.json"))
        if not self._read_until("show.json", self.clock() + self.read_timeout_s):
            raise self._fail("keine Antwort auf show.json")
        return self.buttons()

    def drain(self) -> None:
        """Apply pushes that already arrived, without waiting."""
        if self.sock is not None:
            self._read_until(None, 0.0)

    def press(self, button_id: str, on: bool) -> None:
        control = self.index.get(button_id)
        if control is None:
            raise DriverError("unknown_button", "Diese Schaltfläche gibt es in der Daslight-Show nicht (mehr)")
        try:
            body = touch.build_button_update(control, on)
        except (TypeError, ValueError) as e:
            raise DriverError("not_a_button", str(e)) from e
        self._send(touch.build_request("update.json", body))
        self.pending = [p for p in self.pending if p.uuid != button_id]
        self.pending.append(Pending(button_id, bool(on), self.clock()))

    def resolve(self, confirm_s: float) -> list[tuple[str, bool, str]]:
        """Pending presses older than ``confirm_s``, judged against the last read show: (uuid, want, result)."""
        now = self.clock()
        due = [p for p in self.pending if now - p.at >= confirm_s - 1e-6]
        self.pending = [p for p in self.pending if now - p.at < confirm_s - 1e-6]
        return [(p.uuid, p.want, CONFIRMED if self.is_on(p.uuid) is p.want else UNCONFIRMED) for p in due]

    def keepalive(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp, contextlib.suppress(OSError):
            udp.sendto(touch.build_probe(), (self.host, self.discovery_port))

    def press_and_confirm(self, button_id: str, on: bool, confirm_s: float = 0.8,
                          sleep: Callable[[float], None] = time.sleep) -> str:
        """Blocking press then confirm (the rink test CLI). The light worker never uses this."""
        self.press(button_id, on)
        sleep(confirm_s)
        self.refresh()
        results = [r for u, _w, r in self.resolve(0.0) if u == button_id]
        return results[-1] if results else UNCONFIRMED


# ---- discovery ---------------------------------------------------------------------------------------------------

def local_broadcasts(timeout_s: float = 2.0) -> list[str]:
    """IPv4 broadcast addresses of this machine's interfaces (``ip -4 -o addr``), [] when unknown."""
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True, text=True, timeout=timeout_s,
                             check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in out.splitlines():
        words = line.split()
        if "brd" in words:
            b = words[words.index("brd") + 1]
            if b not in found:
                found.append(b)
    return found


def discover(targets: list[str], port: int = touch.DISCOVERY_PORT, wait_s: float = 1.2,
             clock: Callable[[], float] = time.monotonic, raw: list[dict] | None = None) -> list[dict]:
    """Probe every target (unicast or broadcast) and collect the Daslight replies: [{ip, name, tcp_port}], one per
    address. Other Nicolaudie traffic on UDP 2430 (``Siudi_7B`` and friends) is ignored. ``raw``: a list that gets
    every Daslight reply as received (``ip``, ``data``), for the capture download."""
    found: dict[str, dict] = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for t in targets:
            with contextlib.suppress(OSError):
                udp.sendto(touch.build_probe(), (t, port))
        deadline = clock() + wait_s
        while True:
            left = deadline - clock()
            if left <= 0:
                break
            udp.settimeout(left)
            try:
                data, addr = udp.recvfrom(2048)
            except (TimeoutError, OSError):
                break
            r = touch.parse_discovery(data)
            if r and r["kind"] == "reply" and addr[0] not in found:
                found[addr[0]] = {"ip": addr[0], "name": r["name"], "tcp_port": r["tcp_port"]}
                if raw is not None:
                    raw.append({"ip": addr[0], "data": bytes(data)})
    return sorted(found.values(), key=lambda d: d["ip"])
