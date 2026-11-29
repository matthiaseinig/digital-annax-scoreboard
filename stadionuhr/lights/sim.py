"""Daslight Remote ("Touch") simulator, loopback only: for tests and ``serve --mock``.

Python port of hockey-online's Daslight analyser (discovery plus TCP), with the fault switches
of the report (docs/LIGHTS.md, "Simulator"). It binds 127.0.0.1 only and only ever answers 127.0.0.1; there is no
option to change that.

* UDP: answers an accepted probe (``Daslight``, version >= 18) with the 58-byte reply to the sender's port, and
  remembers that client (Daslight opens TCP 2431 for a client only after its probe; ``require_probe`` mimics it).
* TCP: answers ``show.json`` with the show (Qt style: four-space indent, sorted keys, like the rink's file), applies
  ``update.json`` (unless ``ignore_presses``) and pushes the change to every client when ``push`` is on. The rink sent
  no pushes in about 95 minutes, so ``push`` is off by default.

Faults (``set_fault``): ``refuse`` (TCP connections are closed at once), ``stall`` (requests get no answer),
``ignore_presses`` (state unchanged: presses stay unconfirmed), ``mute_udp`` (no discovery reply). ``drop_clients()``
closes every session (a network blip), ``set_state()`` switches a button like an operator on the PC or the phone app,
``set_project()`` and ``remove_button()`` change the show.

Run by hand: ``python -m stadionuhr.lights.sim --discovery-port 12430 --tcp-port 12431``.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import json
import socket
import threading
import time
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import touch

if TYPE_CHECKING:
    from typing import Self

HOST = "127.0.0.1"


def sample_show() -> dict:
    """The rink's Touch page (show 20261010_erste_neu, captured 2026-10-18), shipped for the simulator."""
    return json.loads(resources.files(__package__).joinpath("sim_show.json").read_text("utf-8"))


def qt_json(show: Any) -> bytes:
    """Serialised like Daslight's QJsonDocument::Indented: four spaces, sorted keys, a final newline (the captured
    show.json comes out byte for byte)."""
    return (json.dumps(show, indent=4, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


class DaslightSimulator:
    def __init__(self, show: dict | None = None, discovery_port: int = 0, tcp_port: int = 0, name: str = "SIMULATOR",
                 chunk: int = 1400, push: bool = False, require_probe: bool = True):
        self.show = copy.deepcopy(show if show is not None else sample_show())
        self.name = name
        self.chunk = chunk
        self.push = push
        self.require_probe = require_probe
        self.faults = {"refuse": False, "stall": False, "ignore_presses": False, "mute_udp": False}
        self.probes: list[dict] = []
        self.requests: list[dict] = []
        self.updates: list[dict] = []
        self._probed = False
        self._mu = threading.Lock()
        self._clients: set[socket.socket] = set()
        self._stop = threading.Event()
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind((HOST, discovery_port))
        self.udp.settimeout(0.2)
        self.tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.tcp.bind((HOST, tcp_port))
        self.tcp.listen(8)
        self.tcp.settimeout(0.2)
        self.discovery_port = self.udp.getsockname()[1]
        self.tcp_port = self.tcp.getsockname()[1]
        self._threads = [threading.Thread(target=self._udp_loop, name="daslight-sim-udp", daemon=True),
                         threading.Thread(target=self._accept_loop, name="daslight-sim-tcp", daemon=True)]
        for t in self._threads:
            t.start()

    # ---- control from tests -----------------------------------------------------------------------------------
    def set_fault(self, name: str, on: bool = True) -> None:
        if name not in self.faults:
            raise KeyError(name)
        self.faults[name] = on

    def _control(self, uuid: str) -> dict | None:
        return touch.index_controls(self.show).get(uuid)

    def state(self, uuid: str) -> bool | None:
        with self._mu:
            c = self._control(uuid)
            return None if c is None else touch.button_on(c)

    def set_state(self, uuid: str, on: bool) -> None:
        """An operator press on the PC or the phone app."""
        with self._mu:
            c = self._control(uuid)
            if c is None:
                raise KeyError(uuid)
            c["state"] = "on" if on else "off"
            frame = touch.build_response("update.json", json.dumps({"controls": [{"uuid": uuid, "state": c["state"]}]})
                                         .encode()) if self.push else None
        if frame:
            self._broadcast(frame)

    def set_project(self, name: str) -> None:
        with self._mu:
            self.show["projectName"] = name

    def remove_button(self, uuid: str) -> None:
        with self._mu:
            for page in self.show.get("pages", []):
                page["controls"] = [c for c in page.get("controls", []) if c.get("uuid") != uuid]

    def on_buttons(self) -> list[str]:
        with self._mu:
            return [b["label"] for b in touch.buttons(self.show) if b["on"]]

    def drop_clients(self) -> None:
        with self._mu:
            clients, self._clients = list(self._clients), set()
        for c in clients:
            with contextlib.suppress(OSError):
                c.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                c.close()

    def close(self) -> None:
        self._stop.set()
        self.drop_clients()
        for t in self._threads:
            t.join(2)
        for s in (self.udp, self.tcp):
            with contextlib.suppress(OSError):
                s.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- network ----------------------------------------------------------------------------------------------
    def _udp_loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self.udp.recvfrom(2048)
            except TimeoutError:
                continue
            except OSError:
                return
            if addr[0] != HOST:
                continue
            p = touch.parse_discovery(data)
            self.probes.append({"from": addr, "parsed": p})
            if p and p["kind"] == "probe" and p["accepted"]:
                self._probed = True              # the listener opens even when the reply gets lost
                if self.faults["mute_udp"]:
                    continue
                with contextlib.suppress(OSError):
                    self.udp.sendto(touch.build_reply(self.name, self.tcp_port), addr)

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn, addr = self.tcp.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            if addr[0] != HOST or self.faults["refuse"] or (self.require_probe and not self._probed):
                with contextlib.suppress(OSError):
                    conn.close()
                continue
            conn.settimeout(0.2)
            with self._mu:
                self._clients.add(conn)
            threading.Thread(target=self._client_loop, args=(conn,), name="daslight-sim-client", daemon=True).start()

    def _client_loop(self, conn: socket.socket) -> None:
        buf = bytearray()
        while not self._stop.is_set():
            try:
                data = conn.recv(65536)
            except TimeoutError:
                continue
            except OSError:
                break
            if not data:
                break
            buf += data
            while len(buf) >= touch.HEADER:
                if not buf.startswith(touch.APP_ID):
                    del buf[:1]
                    continue
                length = int.from_bytes(buf[44:46], "little")
                if len(buf) < touch.HEADER + length:
                    break
                opcode = int.from_bytes(buf[8:10], "little")
                name = bytes(buf[10:42]).split(b"\x00", 1)[0].decode("utf-8", "replace")
                body = bytes(buf[touch.HEADER:touch.HEADER + length])
                del buf[:touch.HEADER + length]
                self.requests.append({"opcode": opcode, "name": name, "length": length})
                if opcode == touch.OP_REQUEST:
                    self._handle(conn, name, body)
        with self._mu:
            self._clients.discard(conn)
        with contextlib.suppress(OSError):
            conn.close()

    def _handle(self, conn: socket.socket, name: str, body: bytes) -> None:
        if self.faults["stall"]:
            return
        if name == "show.json":
            with self._mu:
                data = qt_json(self.show)
            self._send(conn, touch.build_response("show.json", data, self.chunk))
        elif name == "update.json":
            try:
                update = json.loads(body.decode("utf-8"))
            except ValueError:
                return                                   # Daslight logs "Invalid Update Message"
            self.updates.append(update)
            if self.faults["ignore_presses"]:
                return
            with self._mu:
                touch.apply_update(touch.index_controls(self.show), update)
            if self.push:
                self._broadcast(touch.build_response("update.json", json.dumps(update).encode()))

    def _send(self, conn: socket.socket, frame: bytes) -> None:
        with contextlib.suppress(OSError):
            conn.sendall(frame)

    def _broadcast(self, frame: bytes) -> None:
        with self._mu:
            clients = list(self._clients)
        for c in clients:
            self._send(c, frame)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Daslight Touch simulator on 127.0.0.1 (for tests and the rink test CLI)")
    ap.add_argument("--discovery-port", type=int, default=12430)
    ap.add_argument("--tcp-port", type=int, default=12431)
    ap.add_argument("--show", help="show.json to serve (default: the rink's Touch page)")
    ap.add_argument("--push", action="store_true", help="push update.json to every client on a change")
    a = ap.parse_args(argv)
    show = json.loads(Path(a.show).read_text("utf-8")) if a.show else None
    sim = DaslightSimulator(show, a.discovery_port, a.tcp_port, push=a.push)
    print(f"Daslight simulator on {HOST} (discovery {sim.discovery_port}, TCP {sim.tcp_port}). Ctrl+C stops.", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        sim.close()


if __name__ == "__main__":
    main()
