"""A strict local fake of hockey-online's StadionUhr relay (the relay protocol of hockey-online):
the redeem route over HTTP and the link room over a real WebSocket server on 127.0.0.1. No real network.

The room follows hockey-online's relay protocol: strict frame shapes for the pi role (unknown fields refused), the
entry rules in order (nack, resend, ack, dup), latest-wins anchors within [now - 2000, now] of the relay clock, results
(final never replaced), pull (at most 25 results), end, close codes 4000/4001/4029/4401/4404, the Pi bucket (5 at once,
5 a second), acks that carry their epoch and place, ``id-conflict``, ``relay-off`` as a 404 body, and a check that no
frame to the Pi is over 4,096 bytes (``Room.violations``). The relay clock runs
``skew_ms`` ahead of this machine, so only a correct server-offset estimate passes the anchor window.

``FakeRelay.takes_game`` (off: the relay before hockey-online PR #2020): the welcome ends with ``"game":true`` and the game
number is taken in entry bodies and anchors (4.2b) and ignored when an entry is compared with a stored one. Off, the key
is refused like every unknown one.

The host is virtual: tests drive it (``host_result``, ``host_mode``, ``end_by_host``) and read what it received.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

ENTRY_ID = re.compile(r"^suj_[0-9A-HJKMNP-TV-Z]{26}$")
TOKEN = re.compile(r"^[A-Za-z0-9_-]{43}$")
WS_PATH = re.compile(r"^/api/tk/v1/links/([^/]+)/ws$")
LINK_ID = re.compile(r"^[A-Za-z0-9_-]{22}$")
CODE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{8}$")
WALL = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_INT = 2 ** 31
MAX_SAFE = 2 ** 53 - 1
CROCK = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def _int_in(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _only(o, req, opt=()):
    return all(k in o for k in req) and all(k in req or k in opt for k in o)


from ho_relay_wire import parse_entry_input, without_game


def parse_body(type_, body):
    if type_ not in ("period.start", "period.end"):
        return None
    if not isinstance(body, dict) or not _only(body, ("period", "gs"), ("wallClock",)):
        return None
    if not _int_in(body["period"], 1, 9) or not _int_in(body["gs"], 0, 36000):
        return None
    if "wallClock" in body and (not isinstance(body["wallClock"], str) or not WALL.fullmatch(body["wallClock"])):
        return None
    return body


def parse_pi(frame, version=1, game=False):
    """The relay's client message parser for role pi: a message dict, or ("error", code) / ("nack", code, id, seq).
    ``game``: the relay takes the game number."""
    if not isinstance(frame, str) or len(frame.encode()) > 4096:
        return ("error", "bad-frame")
    try:
        o = json.loads(frame)
    except ValueError:
        return ("error", "bad-frame")
    if not isinstance(o, dict) or not isinstance(o.get("t"), str):
        return ("error", "bad-frame")
    t = o["t"]
    if t not in ("entry", "anchor", "pull", "result", "mode", "ping", "end") and not (t == "clock-info" and version >= 3):
        return ("error", "bad-frame")          # tk.v3 (docs/HO-RELAY-GAMEINFO.md): clock-info only on a v3 socket
    if t in ("result", "mode"):
        return ("error", "role")
    if t == "entry":
        ok_id = isinstance(o.get("id"), str) and ENTRY_ID.fullmatch(o["id"])
        nid = o["id"] if ok_id else None
        nseq = o["seq"] if _int_in(o.get("seq"), 1, MAX_INT) else None
        if not _only(o, ("t", "id", "epoch", "seq", "type", "body")):
            return ("nack", "invalid", nid, nseq)
        if not ok_id or not _int_in(o["epoch"], 1, MAX_INT) or not _int_in(o["seq"], 1, MAX_INT):
            return ("nack", "invalid", nid, nseq)
        ok, got = parse_entry_input(o, version, game)
        if not ok:
            return ("nack", got, nid, nseq)
        return {**o, "body": got["body"]}
    if t == "anchor":
        a = o.get("anchor")
        ok = (_only(o, ("t", "anchor")) and isinstance(a, dict)
              and _only(a, ("rev", "running", "gsMs", "atServerMs", "lastStop"), ("game",) if game else ())
              and _int_in(a.get("game", 1), 1, MAX_INT)
              and _int_in(a["rev"], 1, MAX_INT) and isinstance(a["running"], bool)
              and _int_in(a["gsMs"], 0, 36_000_000) and _int_in(a["atServerMs"], 0, MAX_SAFE)
              and (a["lastStop"] is None or _int_in(a["lastStop"], 0, MAX_SAFE)))
        return o if ok else ("error", "invalid")
    if t == "pull":
        ok = _only(o, ("t", "epoch", "fromSeq")) and _int_in(o["epoch"], 1, MAX_INT) and _int_in(o["fromSeq"], 1, MAX_INT)
        return o if ok else ("error", "invalid")
    if t == "ping":
        return o if _only(o, ("t", "c")) and _int_in(o["c"], 0, MAX_SAFE) else ("error", "invalid")
    if t == "clock-info":
        ok = (_only(o, ("t", "rev", "dir", "periodS")) and _int_in(o["rev"], 1, MAX_INT) and o["dir"] in ("up", "down")
              and _int_in(o["periodS"], 60, 3600))
        return o if ok else ("error", "invalid")
    return o if _only(o, ("t",)) else ("error", "invalid")


@dataclass
class Room:
    link_id: str
    host_hash: str
    code: str
    pi_hash: str | None = None
    epoch: int = 0
    last_seq: int = 0
    entries: dict = field(default_factory=dict)       # (epoch, seq) -> dict(id, type, body, at, status, code)
    anchor: dict | None = None
    mode: str | None = None
    final: bool = False
    host_present: bool = True
    host_frames: list = field(default_factory=list)   # what the virtual host received
    pi_frames: list = field(default_factory=list)     # every frame the pi sent (raw)
    wire: list = field(default_factory=list)          # (connect number, frame): the same, by connection
    pi_sent: list = field(default_factory=list)       # every frame sent to the pi
    pi_socket: object = None
    connects: int = 0
    tokens: float = 5.0
    refilled: float = field(default_factory=time.monotonic)
    drop_next: set = field(default_factory=set)       # message types to drop once (simulate a lost frame)
    welcome_link_id: str | None = None                # the welcome names another link (a wrong base or host name)
    mute_acks: bool = False                           # store entries but lose the acks (the link drops right after)
    auto_host: bool = False                           # the virtual host answers every stored entry (applied or merged)
    started: set = field(default_factory=set)         # periods the auto host saw started
    ended: set = field(default_factory=set)           # periods the auto host saw ended
    version: int = 1                                  # the protocol of the Pi's current socket (its welcome's v)
    takes_game: bool = False                          # the Pi's current socket was told "game": true in its welcome
    rate_ids: set = field(default_factory=set)        # entries dropped for the rate (error rate with the id) while in here
    violations: list = field(default_factory=list)    # spec violations of the relay itself (a frame to the Pi over 4 KB)
    refuse_anchors: int = 0                           # the next anchors are answered anchor-time (a bad offset estimate)
    game: int = 0                                     # the host's game: hockey-online's next game by its modes
    games: dict = field(default_factory=dict)         # (epoch, seq) -> the host game the entry was stored in
    game_info: dict | None = None                     # tk.v3: the host's latest game-info (latest wins) ...
    rosters: list = field(default_factory=list)       # ... and the roster frames of its rev, in the order stored
    clock_info: dict | None = None                    # tk.v3: the Pi's latest clock-info


class FakeRelay:
    def __init__(self, skew_ms: int = 123_456):
        self._fresh(skew_ms)
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self.loop.run_forever, name="fake-relay", daemon=True)
        self._thread.start()
        self._server = self._call(self._start_ws())
        self.ws_port = self._server.sockets[0].getsockname()[1]
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), self._http_handler())
        self.http_port = self.http.server_address[1]
        self._http_thread = threading.Thread(target=self.http.serve_forever, name="fake-relay-http", daemon=True)
        self._http_thread.start()

    def _fresh(self, skew_ms: int) -> None:
        """The relay's state without its servers (ho_frames.py runs the room on a loop of its own)."""
        self.skew_ms = skew_ms
        self.rooms: dict[str, Room] = {}
        self.codes: dict[str, str] = {}
        self.redeems: list[dict] = []          # {headers, body}
        self.handshakes: list[dict] = []       # {path, headers}
        self.switched_off = False
        self.v2 = False                        # the relay selects tk.v2 when offered (TK_RELAY_V2 "on"), else tk.v1
        self.v3 = False                        # the relay selects tk.v3 when offered (proposal TK_RELAY_V3, #335)
        self.takes_game = False                # the relay takes the game number (PR #2020): read at every welcome
        self.refuse_ws = False                 # offline: the WebSocket server answers 503
        self.refuse_status: int | None = None  # the handshake is refused with this HTTP status (401 of a proxy)
        self.refuse_links: set = set()         # these links are offline (their handshake answers 503), the others not
        self.welcome_delay_s = 0.0             # a slow relay: the welcome comes this long after the socket opened (#367)

    # ---- plumbing ---------------------------------------------------------------------------------------------------
    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.http_port}"

    @property
    def ws_base(self) -> str:
        return f"http://127.0.0.1:{self.ws_port}"

    def now_ms(self) -> int:
        return int(time.time() * 1000) + self.skew_ms

    def _call(self, coro, timeout=5.0):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def close(self):
        self.http.shutdown()
        self.http.server_close()
        async def stop():
            for r in self.rooms.values():
                if r.pi_socket is not None:
                    await r.pi_socket.close(1001)
            self._server.close()
            await self._server.wait_closed()
        try:
            self._call(stop())
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self._thread.join(5)
            self.loop.close()

    # ---- host side (POST /links and the virtual host) ---------------------------------------------------------------
    def create_link(self) -> tuple[str, str]:
        """What the host's POST /api/tk/v1/links does: (linkId, code)."""
        link_id = secrets.token_urlsafe(16)[:22]
        code = "".join(secrets.choice(CROCK) for _ in range(8))
        host_token = secrets.token_urlsafe(32)[:43]
        self.rooms[link_id] = Room(link_id, hashlib.sha256(host_token.encode()).hexdigest(), code)
        self.codes[code] = link_id
        return link_id, f"{code[:4]}-{code[4:]}"

    def room(self, link_id: str | None = None) -> Room:
        return self.rooms[link_id] if link_id else next(iter(self.rooms.values()))

    def host_result(self, entry_id: str, status: str, code: str | None = None, link_id: str | None = None):
        self._call(self._result(self.room(link_id), entry_id, status, code))

    def host_mode(self, mode: str, link_id: str | None = None):
        self._call(self._mode(self.room(link_id), mode))

    def host_here(self, here: bool, link_id: str | None = None):
        """The host's socket opens or closes (a kept link is parked: the scoresheet sends ``final``, then its socket
        closes without an ``end``, protocol 4.7): the Pi is told with ``peer``."""
        room = self.room(link_id)
        room.host_present = here
        self._call(self._send_pi(room, {"t": "peer", "connected": here}))

    def host_game_info(self, info: dict, rosters: tuple = (), link_id: str | None = None):
        """The host's tk.v3 game-info and its roster frames (docs/HO-RELAY-GAMEINFO.md section 4): stored when it is
        another game or a higher rev, forwarded to a v3 Pi; a roster of another rev is ignored."""
        self._call(self._game_info(self.room(link_id), info, rosters))

    async def _game_info(self, room: Room, info: dict, rosters):
        cur = room.game_info
        if cur is not None and cur["game"] == info["game"] and info["rev"] <= cur["rev"]:
            return
        room.game_info, room.rosters = info, []
        if room.version >= 3:
            await self._send_pi(room, info)
        for r in rosters:
            if r["rev"] != info["rev"]:
                continue
            room.rosters.append(r)
            if room.version >= 3:
                await self._send_pi(room, r)

    def send_pi(self, obj: dict, link_id: str | None = None):
        """Any frame straight to the Pi's socket, whatever its version (a relay that breaks its own rules)."""
        self._call(self._send_pi(self.room(link_id), obj))

    def end_by_host(self, link_id: str | None = None):
        self._call(self._end(self.room(link_id), "host"))

    def end_by_relay(self, link_id: str | None = None):
        """The link's daily budget is spent: ``ended`` by ``relay``, close 4029 (section 6)."""
        self._call(self._end(self.room(link_id), "relay"))

    def replace_pi(self, link_id: str | None = None):
        """Another socket with the same token took over: the old one is closed with 4001."""
        self.drop_pi(link_id, 4001)

    def offline(self, link_id: str, on: bool = True):
        """One link loses the network: its socket drops and reconnects are refused (503) until ``offline(.., False)``."""
        if on:
            self.refuse_links.add(link_id)
            self.drop_pi(link_id)
        else:
            self.refuse_links.discard(link_id)

    def gone(self, link_id: str):
        """The relay no longer knows the link (retention): the socket drops and the next connect gets 4404."""
        r = self.rooms.pop(link_id)
        if r.pi_socket is not None:
            self._call(r.pi_socket.close(1011))

    def drop_pi(self, link_id: str | None = None, code: int = 1011):
        """The link drops (abnormal close): the pi must reconnect with backoff."""
        r = self.room(link_id)
        if r.pi_socket is not None:
            self._call(r.pi_socket.close(code))

    def wipe(self, link_id: str | None = None):
        """Retention wiped the link: later connects get 4404."""
        r = self.room(link_id)
        self.rooms.pop(r.link_id)
        if r.pi_socket is not None:
            self._call(r.pi_socket.close(4000, "expired"))

    def stored(self, link_id: str | None = None) -> list[dict]:
        r = self.room(link_id)
        return [dict(v, epoch=k[0], seq=k[1]) for k, v in sorted(r.entries.items())]

    def stored_games(self, link_id: str | None = None) -> list[tuple[int, int, int, str, str]]:
        """(host game, epoch, seq, type, id) of every stored entry, in store order."""
        r = self.room(link_id)
        return [(r.games.get(k, 0), k[0], k[1], v["type"], v["id"]) for k, v in sorted(r.entries.items())]

    # ---- HTTP redeem ------------------------------------------------------------------------------------------------
    def _http_handler(self):
        relay = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self, status, obj, headers=None):
                data = json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(min(n, 2048))
                relay.redeems.append({"path": self.path, "headers": dict(self.headers), "body": raw})
                if relay.switched_off:
                    return self._answer(404, {"error": "relay-off"})
                if self.path != "/api/tk/v1/redeem":
                    return self._answer(404, {"error": "not-found"})
                if self.headers.get("Origin") is not None:
                    return self._answer(403, {"error": "origin"})
                if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                    return self._answer(415, {"error": "media"})
                if n > 1024:
                    return self._answer(413, {"error": "too-large"})
                try:
                    body = json.loads(raw)
                except ValueError:
                    return self._answer(400, {"error": "schema"})
                if not isinstance(body, dict) or set(body) != {"v", "code"} or body["v"] != 1 or not isinstance(body["code"], str):
                    return self._answer(400, {"error": "schema"})
                code = body["code"].upper().replace(" ", "").replace("-", "").replace("O", "0").replace("I", "1").replace("L", "1")
                if not CODE.match(code):
                    return self._answer(400, {"error": "bad-code"})
                link_id = relay.codes.pop(code, None)
                if link_id is None or link_id not in relay.rooms:
                    return self._answer(404, {"error": "not-found"})
                pi_token = secrets.token_urlsafe(32)[:43]
                relay.rooms[link_id].pi_hash = hashlib.sha256(pi_token.encode()).hexdigest()
                self._answer(200, {"linkId": link_id, "piToken": pi_token, "wsPath": f"/api/tk/v1/links/{link_id}/ws",
                                   "serverNow": relay.now_ms()})
        return H

    # ---- WebSocket --------------------------------------------------------------------------------------------------
    async def _start_ws(self):
        def select(_conn, offered):
            if self.v3 and "tk.v3" in offered:
                return "tk.v3"
            if self.v2 and "tk.v2" in offered:
                return "tk.v2"
            return "tk.v1" if "tk.v1" in offered else None

        def process_request(conn, request):
            self.handshakes.append({"path": request.path, "headers": dict(request.headers.raw_items())})
            if self.switched_off:
                return Response(404, "Not Found", Headers({"Content-Type": "application/json"}), b'{"error":"relay-off"}')
            if self.refuse_ws:
                return conn.respond(HTTPStatus.SERVICE_UNAVAILABLE, "x\n")
            if self.refuse_status is not None:
                return Response(self.refuse_status, "Refused", Headers(), b"")
            m = WS_PATH.match(request.path)
            if not m:
                return conn.respond(HTTPStatus.NOT_FOUND, "not-found\n")
            if m.group(1) in self.refuse_links:
                return conn.respond(HTTPStatus.SERVICE_UNAVAILABLE, "x\n")
            if not LINK_ID.match(m.group(1)):
                return Response(400, "Bad Request", Headers({"Content-Type": "application/json"}), b'{"error":"bad-link"}')
            if request.headers.get("Origin") is not None:
                return Response(403, "Forbidden", Headers(), b'{"error":"origin"}')
            auth = request.headers.get("Authorization") or ""
            protos = [x.strip() for x in (request.headers.get("Sec-WebSocket-Protocol") or "").split(",") if x.strip()]
            if any(x.startswith("tk.host.") for x in protos) or not auth.startswith("Bearer "):
                return Response(401, "Unauthorized", Headers(), b'{"error":"unauthorized"}')
            if not TOKEN.match(auth[7:]):
                return Response(401, "Unauthorized", Headers(), b'{"error":"unauthorized"}')
            return None

        quiet = logging.getLogger("tests.fake_relay")
        quiet.setLevel(logging.WARNING)
        return await serve(self._ws_handler, "127.0.0.1", 0, select_subprotocol=select, process_request=process_request,
                           max_size=1 << 20, logger=quiet)

    async def _send_pi(self, room: Room, obj: dict):
        if len(json.dumps(obj).encode()) > 4096:
            room.violations.append(("frame-over-4096", obj.get("t")))
        room.pi_sent.append(obj)
        if room.pi_socket is not None:
            try:
                await room.pi_socket.send(json.dumps(obj))
            except Exception:
                pass

    async def _ws_handler(self, conn):
        link_id = WS_PATH.match(conn.request.path).group(1)
        token = conn.request.headers["Authorization"][7:]
        room = self.rooms.get(link_id)
        if room is None:
            await conn.close(4404, "not-found")
            return
        digest = hashlib.sha256(token.encode()).hexdigest()
        if room.pi_hash is None or not secrets.compare_digest(digest, room.pi_hash):
            await conn.close(4401, "unauthorized")
            return
        old = room.pi_socket
        room.pi_socket = conn
        room.connects += 1
        if old is not None:
            await old.close(4001, "replaced")
        room.version = {"tk.v3": 3, "tk.v2": 2}.get(conn.subprotocol, 1)
        room.takes_game = self.takes_game
        if self.welcome_delay_s:
            await asyncio.sleep(self.welcome_delay_s)
        await self._send_pi(room, {"t": "welcome", "v": room.version, "role": "pi",
                                   "linkId": room.welcome_link_id or room.link_id, "future": True,
                                   "serverNow": self.now_ms(),
                                   "peer": room.host_present, "epoch": room.epoch, "lastSeq": room.last_seq,
                                   "anchor": room.anchor and without_game(room.anchor), "mode": room.mode,
                                   **({"game": True} if room.takes_game else {})})
        if room.version >= 3 and room.game_info is not None:       # the stored game info replayed after the welcome
            for f in [room.game_info, *room.rosters]:
                await self._send_pi(room, f)
        try:
            async for frame in conn:
                await self._message(room, conn, frame)
        except Exception:
            pass
        finally:
            if room.pi_socket is conn:
                room.pi_socket = None

    def _take(self, room: Room) -> bool:
        now = time.monotonic()
        room.tokens = min(5.0, room.tokens + (now - room.refilled) * 5)
        room.refilled = now
        if room.tokens < 1:
            return False
        room.tokens -= 1
        return True

    async def _message(self, room: Room, conn, frame):
        room.pi_frames.append(frame)
        room.wire.append((room.connects, frame))
        if not self._take(room):
            dropped = {}
            try:
                o = json.loads(frame)
                if isinstance(o, dict) and isinstance(o.get("id"), str) and ENTRY_ID.fullmatch(o["id"]):
                    dropped = {"id": o["id"]}          # the error names the dropped entry
            except ValueError:
                pass
            return await self._send_pi(room, {"t": "error", "code": "rate", **dropped})
        m = parse_pi(frame, room.version, room.takes_game)
        if isinstance(m, tuple) and m[:2] == ("nack", "type"):     # 4.2a: an entry stored already is acked dup first
            full = parse_pi(frame, 2, room.takes_game)
            if isinstance(full, dict) and any(self._same(room, r, full) for r in room.entries.values()):
                m = full
        if isinstance(m, tuple):
            if m[0] == "nack":
                return await self._send_pi(room, {"t": "nack", "id": m[2], "seq": m[3], "code": m[1]})
            await self._send_pi(room, {"t": "error", "code": m[1]})
            if m[1] == "bad-frame" and isinstance(frame, str) and len(frame.encode()) > 4096:
                await conn.close(1009, "too large")
            return
        if m["t"] == "entry" and m["id"] in room.rate_ids:
            return await self._send_pi(room, {"t": "error", "code": "rate", "id": m["id"]})
        if m["t"] in room.drop_next:            # a frame lost on the way (the test asked for it)
            room.drop_next.discard(m["t"])
            return
        if self.rooms.get(room.link_id) is not room:
            return await self._send_pi(room, {"t": "error", "code": "ended"})
        t = m["t"]
        if t == "ping":
            return await self._send_pi(room, {"t": "pong", "c": m["c"], "s": self.now_ms()})
        if t == "entry":
            return await self._entry(room, m)
        if t == "anchor":
            return await self._anchor(room, m["anchor"])
        if t == "pull":
            rows = [(k, v) for k, v in sorted(room.entries.items())
                    if k[0] == m["epoch"] and k[1] >= m["fromSeq"] and v["status"] is not None][:25]
            results = [{"id": v["id"], "seq": k[1], "status": v["status"], **({"code": v["code"]} if v["code"] else {})}
                       for k, v in rows]
            return await self._send_pi(room, {"t": "results", "epoch": m["epoch"], "results": results})
        if t == "end":
            return await self._end(room, "pi")
        if t == "clock-info":                   # latest wins by rev, forwarded to the (virtual) host
            if room.clock_info is None or m["rev"] > room.clock_info["rev"]:
                room.clock_info = m
                room.host_frames.append(m)

    @staticmethod
    def _same(room: Room, row: dict, e: dict) -> bool:
        """The same entry (sameEntry); a relay that takes the game number compares the bodies without it."""
        a, b = (without_game(row["body"]), without_game(e["body"])) if room.takes_game else (row["body"], e["body"])
        return row["id"] == e["id"] and row["type"] == e["type"] and a == b

    async def _entry(self, room: Room, e: dict):
        """Section 4.2, the rules in the spec's order; the first row that matches answers."""
        def nack(code):
            return self._send_pi(room, {"t": "nack", "id": e["id"], "seq": e["seq"], "code": code})

        def ack(epoch, seq, at, **extra):
            return self._send_pi(room, {"t": "ack", "id": e["id"], "epoch": epoch, "seq": seq, "status": "stored",
                                        "atServerMs": at, **extra})
        same = lambda row: self._same(room, row, e)                                                         # noqa: E731
        if e["epoch"] < room.epoch:                                                           # 3
            return await nack("epoch-stale")
        if e["epoch"] == room.epoch and e["seq"] <= room.last_seq:                            # 4, 5
            row = room.entries.get((e["epoch"], e["seq"]))
            if row and same(row):
                return await ack(e["epoch"], e["seq"], row["at"], dup=True)
            return await nack("seq-conflict")
        if room.final:                                                                        # 6
            return await nack("final")
        if e["epoch"] > room.epoch and e["seq"] != 1:                                         # 7
            return await self._send_pi(room, {"t": "resend", "epoch": e["epoch"], "from": 1})
        if e["epoch"] == room.epoch and e["seq"] > room.last_seq + 1:                         # 8
            return await self._send_pi(room, {"t": "resend", "epoch": room.epoch, "from": room.last_seq + 1})
        if len(room.entries) >= 5000:                                                         # 9
            return await nack("full")
        for (ep, seq), row in room.entries.items():
            if row["id"] == e["id"]:
                if same(row):                                                                 # 10
                    return await ack(ep, seq, row["at"], dup=True)
                return await nack("id-conflict")                                              # 11
        at = self.now_ms()                                                                    # 12
        room.entries[(e["epoch"], e["seq"])] = {"id": e["id"], "type": e["type"], "body": e["body"], "at": at,
                                                "status": None, "code": None}
        room.games[(e["epoch"], e["seq"])] = room.game
        room.epoch, room.last_seq = e["epoch"], e["seq"]
        if room.host_present:        # before the ack's await: a test that sees the entry stored also sees the host's frame
            room.host_frames.append({"t": "entry", "entry": {**{k: e[k] for k in ("id", "epoch", "seq", "type", "body")},
                                                             "atServerMs": at}})
        if not room.mute_acks:
            await ack(e["epoch"], e["seq"], at)
        if room.auto_host:
            if e["type"] not in ("period.start", "period.end"):
                return await self._result(room, e["id"], "applied", None)
            seen = room.started if e["type"] == "period.start" else room.ended
            period = e["body"]["period"]
            status = "merged" if period in seen else "applied"
            seen.add(period)
            await self._result(room, e["id"], status, None)

    async def _anchor(self, room: Room, a: dict):
        now = self.now_ms()
        if room.refuse_anchors > 0:
            room.refuse_anchors -= 1
            return await self._send_pi(room, {"t": "nack", "id": None, "seq": None, "code": "anchor-time",
                                              "rev": a["rev"]})
        if a["atServerMs"] > now or a["atServerMs"] < now - 2000:
            return await self._send_pi(room, {"t": "nack", "id": None, "seq": None, "code": "anchor-time",
                                              "rev": a["rev"]})
        await self._send_pi(room, {"t": "anchor-ack", "rev": a["rev"]})
        if room.anchor is not None and a["rev"] <= room.anchor["rev"]:
            return
        room.anchor = a
        if room.host_present:
            room.host_frames.append({"t": "anchor", "anchor": a})

    async def _result(self, room: Room, entry_id: str, status: str, code: str | None):
        assert status in ("applied", "merged", "waiting", "rejected", "superseded"), status
        assert (code is not None) == (status == "rejected") and (code is None or re.fullmatch(r"[a-z0-9.-]{1,40}", code))
        for (ep, seq), v in room.entries.items():
            if v["id"] == entry_id:
                if v["status"] not in (None, "waiting") or (v["status"] == "waiting" and status == "waiting"):
                    return                       # a final result is never replaced; a repeated waiting changes nothing
                v["status"], v["code"] = status, code
                await self._send_pi(room, {"t": "result", "id": entry_id, "epoch": ep, "seq": seq, "status": status,
                                           **({"code": code} if code else {})})
                return
        raise KeyError("unknown-entry")

    async def _mode(self, room: Room, mode: str):
        if (room.mode == "final" and mode != "final") or (room.mode == "live" and mode in ("preparation", "pregame")):
            room.game += 1                       # hockey-online never leaves final nor goes back from live: a new game
        room.mode = mode
        room.final = mode == "final"             # reopening a Final clears it
        await self._send_pi(room, {"t": "mode", "mode": mode})

    async def _end(self, room: Room, by: str):
        await self._send_pi(room, {"t": "ended", "by": by})
        room.host_frames.append({"t": "ended", "by": by})
        self.rooms.pop(room.link_id, None)
        if room.pi_socket is not None:
            await room.pi_socket.close(4029 if by == "relay" else 4000, "ended")


def wait_for(cond, timeout=8.0, step=0.02, what="condition"):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    raise AssertionError(f"timed out waiting for {what}")
