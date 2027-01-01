"""One WebSocket session with the relay (protocol sections 4.1 to 4.8), on the relay thread's event loop.

The session sends the queued entries in seq order (a small window in flight, paced below the relay's message bucket),
the latest clock anchor projected to the present, pings for the server time, and pulls the results it missed. It ends
when the socket closes; the service decides about a reconnect (``SessionEnd``).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable

from . import protocol as p
from .gameinfo import clock_info_frame
from .outbox import Outbox, number_of
from .timesync import OffsetEstimator

log = logging.getLogger(__name__)

WINDOW = 4                  # entries in flight without an answer
PACE_BURST = 4              # the relay's Pi bucket holds 5 and refills 5 a second (spec 6): stay just below it
PACE_PER_S = 4.0
END_RETRIES = 3             # `end` frames per session while the relay answers none of them with `ended`
ANCHOR_RETRIES = 3          # anchor-time refusals per session before the anchor waits for the next change
ANCHOR_MARGIN_MS = 150      # an anchor describes a moment this much (plus half the round trip) before the estimate


@dataclass
class SessionEnd:
    final: bool                 # 4000, 4001, 4029, 4401, 4404 or "ended": the link is gone or stood down, no reconnect
    code: int | None            # close code (None: the socket failed without one)
    reason: str                 # ended-host, ended-pi, ended-relay, replaced, budget, gone, bad-token, closed, rate, error
    welcomed: bool


@dataclass
class AnchorState:
    running: bool
    gs_ms: int
    mono: float                 # the instant gs_ms describes (time.monotonic)
    game: int | None = None     # the number of the game this clock is of (#419)
    kept: bool = False          # the real game's anchor from before the anchor hold (#526): goes only while it may (_send_anchor)

    def gs_at(self, mono: float) -> int:
        gs = self.gs_ms + ((mono - self.mono) * 1000 if self.running else 0)
        return max(0, min(p.MAX_GS_MS, int(gs)))


class Pacer:
    """Token bucket for outgoing frames."""

    def __init__(self, burst: int = PACE_BURST, per_s: float = PACE_PER_S, mono: Callable[[], float] = time.monotonic):
        self.burst, self.per_s, self.mono = burst, per_s, mono
        self.tokens, self.at = float(burst), mono()

    async def take(self) -> None:
        while True:
            now = self.mono()
            self.tokens = min(self.burst, self.tokens + (now - self.at) * self.per_s)
            self.at = now
            if self.tokens >= 1:
                self.tokens -= 1
                return
            await asyncio.sleep((1 - self.tokens) / self.per_s)


def close_code(exc: BaseException) -> int | None:
    rcvd = getattr(exc, "rcvd", None)
    if rcvd is not None and getattr(rcvd, "code", None) is not None:
        return int(rcvd.code)
    code = getattr(exc, "code", None)                     # websockets < 13 (legacy ConnectionClosed)
    return int(code) if isinstance(code, int) else None


class Session:
    def __init__(self, conn: Any, outbox: Outbox, estimator: OffsetEstimator, *, anchor: Callable[[], AnchorState | None],
                 last_stop: Callable[[], int | None], status: Callable[..., None], ending: Callable[[], bool],
                 ping_first_s: float = 1.0, ping_every_s: float = 30.0, ack_timeout_s: float = 10.0,
                 mono: Callable[[], float] = time.monotonic, pacer: Pacer | None = None, link_id: str | None = None,
                 multi: Callable[[], bool] = lambda: False, host_mode: Callable[[object], bool] | None = None,
                 game_info: Callable[[dict], None] | None = None, clock_info: Callable[[], dict | None] | None = None,
                 board_game: Callable[[], int | None] = lambda: None, own: Callable[[], bool] = lambda: True):
        self.conn, self.outbox, self.est = conn, outbox, estimator
        # the link record is still the one this socket was opened for (HoRelay): once it is not (dropped, another link), the
        # session sends nothing more and reads nothing into the outbox, which may be another link's by then (#367)
        self._own = own
        self._multi = multi                 # more than one field paired: only period start and end go out (spec 2.1a)
        # the host's mode to the outbox (HoRelay: with the journal's current Pi game, under the scoreboard lock)
        self._host_mode = host_mode or (lambda mode: outbox.on_host_mode(mode, multi()))
        self._anchor, self._last_stop, self._status, self._ending = anchor, last_stop, status, ending
        self.ping_first_s, self.ping_every_s, self.ack_timeout_s = ping_first_s, ping_every_s, ack_timeout_s
        self.mono, self.link_id = mono, link_id
        self.pacer = pacer or Pacer(mono=mono)
        self.kick = asyncio.Event()
        self.welcomed = False
        self.version = 1                    # the protocol of this session (the welcome's ``v``)
        self.takes_game = False             # its welcome said ``"game": true``: entries and anchors carry the game number
        self.inflight: dict[str, float] = {}
        self.anchor_dirty = True            # once after each (re)connect
        self.anchor_tries = 0
        self.anchor_sent: int | None = None
        self.anchor_acked: int | None = None
        # the order of a relay that takes the number (#433): the game on the board is named by an anchor before its first
        # entry goes out on this connection (``_waits``)
        self._board_game = board_game       # the number of the game on the board now, None: no game
        self._anchor_numbers: dict[int, int | None] = {}     # rev -> number of the anchors without an answer yet
        self.named: int | None = None       # the number in the latest anchor the relay took on this connection
        self.waiting: tuple[int, float] | None = None     # (the number an entry waits for, since when)
        self._welcome_evt = asyncio.Event()
        self._ping_now = asyncio.Event()
        self.welcome_rev = 0
        self.pull_due = False
        self.end_sent = False               # an `end` is out and unanswered: the sender sends no other one
        self.end_tries = 0
        self.end_at: float | None = None    # when the outstanding `end` went out (no `ended` yet)
        self.ended_by: str | None = None
        self._send_lock = asyncio.Lock()
        # tk.v3 (docs/HO-RELAY-GAMEINFO.md): the host's game-info and roster frames go to ``game_info``; the clock's
        # counting direction goes out as clock-info after the welcome and on every change
        self._game_info = game_info or (lambda _m: None)
        self._clock_info = clock_info or (lambda: None)
        self.clock_info_sent: dict | None = None

    # ---- outside --------------------------------------------------------------------------------------------------
    def wake(self, anchor_changed: bool = False) -> None:
        if anchor_changed:
            self.anchor_dirty, self.anchor_tries = True, 0
        self.kick.set()

    async def run(self) -> SessionEnd:
        tasks = [asyncio.create_task(self._receiver()), asyncio.create_task(self._sender()),
                 asyncio.create_task(self._pinger()), asyncio.create_task(self._watchdog())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            end = None
            for t in done:
                if not t.cancelled() and t.exception() is None and isinstance(t.result(), SessionEnd):
                    end = t.result()
            if end is None:      # a send failed first: the close code is on its exception (or on the socket)
                for t in done:
                    if not t.cancelled() and t.exception() is not None:
                        exc = t.exception()
                        code = close_code(exc)
                        if code is None:
                            log.warning("relay session failed: %s", type(exc).__name__)
                        end = self._end_for(code if code is not None else self._closed_code())
            return end or SessionEnd(False, None, "error", self.welcomed)
        finally:
            for t in tasks:
                t.cancel()
            for t in tasks:
                try:
                    await t
                except BaseException:   # noqa: BLE001 - cancelled helpers; their failure is already reported
                    pass
            try:
                await asyncio.wait_for(self.conn.close(), 2.0)
            except BaseException:       # noqa: BLE001 - closing a broken socket
                pass

    # ---- sending --------------------------------------------------------------------------------------------------
    async def _send(self, text: str, still: Callable[[], bool] | None = None) -> bool:
        """``still``: asked after the pacer, right before the frame goes; False keeps it back. Returns whether it went."""
        await self.pacer.take()
        async with self._send_lock:
            if not self._own() or (still is not None and not still()):
                return False
            await self.conn.send(text)
            return True

    async def _sender(self) -> None:
        while True:
            await self.kick.wait()
            self.kick.clear()
            if not self._own():
                return SessionEnd(False, None, "not-own", self.welcomed)
            if not self.welcomed:
                continue
            if self._ending():
                if not self.end_sent and self.end_tries < END_RETRIES:
                    self.end_sent = True
                    self.end_tries += 1
                    self.end_at = self.mono()
                    await self._send(p.dumps({"t": "end"}))
                continue
            await self._send_anchor()
            await self._send_clock_info()
            await self._send_entries()
            if self.pull_due:
                self.pull_due = False
                for epoch, from_seq in self.outbox.pull_points():
                    await self._send(p.dumps({"t": "pull", "epoch": epoch, "fromSeq": from_seq}))

    async def _send_anchor(self) -> None:
        a = self._anchor()
        best = self.est.best
        if a is None or best is None or not self.anchor_dirty or self.anchor_tries >= ANCHOR_RETRIES:
            return
        offset, rtt = best
        margin = ANCHOR_MARGIN_MS + rtt / 2
        mono = self.mono() - margin / 1000
        at_server = int(mono * 1000 + offset)
        rev = self.outbox.next_rev(self.welcome_rev)
        self.anchor_sent, self.anchor_dirty = rev, False
        self._anchor_numbers[rev] = a.game
        # a kept anchor (#526) waited for the pacer: it goes only if it still may (the hold, the host game, the connection)
        still = (lambda: self._anchor() == a) if a.kept else None
        if not await self._send(p.anchor_frame(rev, a.running, a.gs_at(mono), at_server, self._last_stop(),
                                               a.game if self.takes_game else None), still):
            self.anchor_dirty = True        # not sent: it stays due, the next kick asks again
            self._anchor_numbers.pop(rev, None)

    async def _send_clock_info(self) -> None:
        if self.version < p.INFO_VERSION:
            return                          # an older relay refuses the type: never sent there
        info = self._clock_info()
        if info is None or info == self.clock_info_sent:
            return
        self.clock_info_sent = info
        await self._send(clock_info_frame(self.outbox.next_rev(), info))

    async def _send_entries(self) -> None:
        if self._multi() and any(e["type"] not in p.V1_TYPES for e in self.outbox.queued()):
            # more than one field: nothing but period start and end ever goes out; one that slipped in (the gate turned
            # on while it was taken) is refused here, so it takes no place in the seq stream
            self.outbox.refuse_types(p.V2_TYPES, "multi-field")
        for e in self.outbox.queued():
            if len(self.inflight) >= WINDOW:
                return
            if e["id"] in self.inflight or (p.entry_version(e["type"]) > self.version and not e.get("pin")):
                continue                    # the outbox holds v2 entries on a v1 session; only a pinned one (maybe
                                            # stored before the link dropped) is sent: the relay acks it as a duplicate
            if not await self._send_entry(e["id"]):
                return                      # and nothing after it: the entries keep their order

    def _waits(self, e: dict) -> bool:
        """The entry is of the game on the board and no anchor the relay took on this connection names that game yet: the
        latest anchor says which game the clock plays (#433). Entries of an earlier game go at any time. An anchor that does
        not get through never holds a goal back longer than the ack timeout."""
        n = number_of(e)
        if not self.takes_game or n is None or n == self.named or n != self._board_game():
            return False
        now = self.mono()
        if self.waiting is None or self.waiting[0] != n:
            self.waiting = n, now
        return now - self.waiting[1] < self.ack_timeout_s

    async def _send_entry(self, entry_id: str) -> bool:
        """One entry as the outbox holds it right now: the list above is a snapshot, and while this coroutine waited for
        the pacer or the socket the receiver may have handled a ``mode`` (the next game refuses the old one) or a nack.
        False: it has to wait for the anchor of its game."""
        e = self.outbox.entry(entry_id)
        if e is not None and self._waits(e):
            return False
        await self.pacer.take()
        async with self._send_lock:
            e = self.outbox.entry(entry_id)
            if e is None or e["state"] != "queued" or (self._multi() and e["type"] not in p.V1_TYPES):
                return True
            if self._waits(e):              # the board went on to its game while this coroutine waited
                return False
            if not self._own():
                return False
            if not self.outbox.sending(entry_id):
                return True                 # the signed scoresheet refused what it names: both go to the next one
            self.inflight[entry_id] = self.mono()
            # the number of the game it was written in, however late and in whatever epoch it goes out
            await self.conn.send(p.entry_frame(e["id"], e["epoch"], e["seq"], e["type"], e["body"],
                                               number_of(e) if self.takes_game else None))
            return True

    async def _pinger(self) -> None:
        """5 pings 1 s apart after the welcome, then one every 30 s; at once when the anchor needs a new estimate."""
        await self._welcome_evt.wait()
        n = 0
        while True:
            await self._send(p.dumps({"t": "ping", "c": int(self.mono() * 1000)}))
            n += 1
            try:
                await asyncio.wait_for(self._ping_now.wait(), self.ping_first_s if n < 5 else self.ping_every_s)
            except asyncio.TimeoutError:
                pass
            self._ping_now.clear()

    def _end_outstanding(self) -> bool:
        return self.end_sent and self.ended_by is None

    def _reopen_end(self) -> None:
        """The outstanding `end` may go out again (at most END_RETRIES per session in all)."""
        if self._end_outstanding():
            self.end_sent, self.end_at = False, None

    async def _watchdog(self) -> None:
        """An entry, or the `end`, without an answer within the ack timeout (a dropped frame) is sent again."""
        while True:
            await asyncio.sleep(min(1.0, self.ack_timeout_s / 2))
            now = self.mono()
            if any(now - at > self.ack_timeout_s for at in self.inflight.values()):
                self.inflight.clear()
                self.kick.set()
            if self.waiting is not None:
                self.kick.set()             # an entry waits for an anchor: is it time to send it all the same
            if self._end_outstanding() and self.end_at is not None and now - self.end_at > self.ack_timeout_s:
                self._reopen_end()
                self.kick.set()

    # ---- receiving ------------------------------------------------------------------------------------------------
    async def _receiver(self) -> SessionEnd:
        try:
            async for frame in self.conn:
                m = p.parse_server(frame)
                if m is None:
                    log.warning("relay sent a frame outside the protocol (ignored)")
                    continue
                end = self._handle(m)
                if end is not None:
                    return end
            exc = None
        except Exception as e:   # noqa: BLE001 - every close and transport failure ends the session the same way
            exc = e
        return self._end_for(close_code(exc) if exc is not None else self._closed_code())

    def _end_for(self, code: int | None) -> SessionEnd:
        if self.ended_by is not None or code == p.CLOSE_ENDED:
            return SessionEnd(True, code, f"ended-{self.ended_by or 'host'}", self.welcomed)
        if code == p.CLOSE_REPLACED:      # another socket of this token took over: stand down
            return SessionEnd(True, code, "replaced", self.welcomed)
        if code == p.CLOSE_BUDGET:        # the relay ended the link (daily budget)
            return SessionEnd(True, code, "budget", self.welcomed)
        if code == p.CLOSE_GONE:
            return SessionEnd(True, code, "gone", self.welcomed)
        if code == p.CLOSE_BAD_TOKEN:
            return SessionEnd(True, code, "bad-token", self.welcomed)
        return SessionEnd(False, code, "rate" if code == p.CLOSE_RATE else "closed", self.welcomed)

    def _closed_code(self) -> int | None:
        rcvd = getattr(self.conn, "close_rcvd", None)                    # websockets >= 13
        if rcvd is not None and getattr(rcvd, "code", None) is not None:
            return int(rcvd.code)
        code = getattr(self.conn, "close_code", None)
        return int(code) if isinstance(code, int) else None

    def _anchor_refused(self) -> None:
        self.anchor_tries += 1
        self.anchor_dirty = True
        self.est.reset()
        self._ping_now.set()

    def _handle(self, m: dict) -> SessionEnd | None:   # noqa: C901 - one branch per message type
        if not self._own():                 # not this socket's link any more: its welcome, acks and results are nobody's
            return SessionEnd(False, None, "not-own", self.welcomed)
        t = m["t"]
        if t == "welcome":
            if self.link_id is not None and m["linkId"] != self.link_id:
                # another link than the one this token belongs to (a wrong base or a moved host name): nothing of it
                # is resumed or journaled, the token stays, the service backs off
                self._status(error="falscher Link")
                return SessionEnd(False, None, "wrong-link", False)
            self.version = m["v"]
            self.takes_game = m.get("game") is True
            self.outbox.on_welcome(m["epoch"], m["lastSeq"], m["v"], self.takes_game)
            self.welcome_rev = m["anchor"]["rev"] if m["anchor"] else 0
            self.welcomed, self.pull_due = True, True
            self._welcome_evt.set()
            self.inflight.clear()
            self._status(welcome=True, peer=m["peer"], mode=m["mode"], server_now=m["serverNow"])
            if self._host_mode(m["mode"]):
                self.inflight.clear()          # the next game while the Pi was offline: sent anew
        elif t == "peer":
            self._status(peer=m["connected"])
        elif t == "ack":
            if (self.outbox.on_ack(m["id"], m["epoch"], m["seq"], m["atServerMs"])
                    and self.outbox.entry(m["id"]).get("g", 0) < self.outbox.get("game")):
                self.pull_due = True           # sent again for the next game, but the one before had it: what did that say
            self.inflight.pop(m["id"], None)
        elif t == "nack":
            self._status(error=m["code"])
            if m["code"] == "anchor-time" and m["id"] is None:
                if m.get("rev") != self.anchor_sent:
                    pass                      # the answer to an older anchor: the newer one is in flight
                else:
                    # the estimate was off: a fresh one (ping at once), then the anchor again, projected anew
                    self._anchor_refused()
            else:
                self.outbox.on_nack(m["id"], m["code"])
                if m["code"] in ("epoch-stale", "seq-conflict"):
                    self.inflight.clear()
                else:
                    self.inflight.pop(m["id"] or "", None)
        elif t == "resend":
            self.outbox.on_resend(m["epoch"], m["from"])
            self.inflight.clear()
        elif t == "anchor-ack":
            if m["rev"] in self._anchor_numbers:
                self.named, self.waiting = self._anchor_numbers[m["rev"]], None
                self._anchor_numbers = {r: n for r, n in self._anchor_numbers.items() if r > m["rev"]}
            if m["rev"] == self.anchor_sent:
                self.anchor_acked = m["rev"]
                self._status(anchor_rev=m["rev"])
        elif t == "result":
            self.outbox.on_result(m["id"], m["status"], m.get("code"))
        elif t == "results":
            for r in m["results"]:
                self.outbox.on_result(r["id"], r["status"], r.get("code"))
            if len(m["results"]) >= p.MAX_RESULTS:      # a full answer: more may follow
                last = max(r["seq"] for r in m["results"])
                asyncio.ensure_future(self._send(p.dumps({"t": "pull", "epoch": m["epoch"], "fromSeq": last + 1})))
        elif t == "mode":
            self._status(mode=m["mode"])
            self.outbox.on_way = bool(self.inflight)
            if self._host_mode(m["mode"]):
                self.inflight.clear()          # the next game: the old one's entries never go again, a new epoch
        elif t in ("game-info", "roster"):
            if self.version >= p.INFO_VERSION:
                self._game_info(m)
        elif t == "pong":
            self.est.add(m["c"], m["s"], self.mono() * 1000)
            b = self.est.best
            self._status(offset=b[0] if b else None, rtt=b[1] if b else None)
        elif t == "ended":
            self.ended_by = m["by"]
            return SessionEnd(True, None, f"ended-{m['by']}", self.welcomed)
        elif t == "error":
            self._status(error=m["code"])
            if m["code"] == "ended":
                return SessionEnd(True, None, "gone", self.welcomed)
            if m["code"] == "rate":
                if "id" in m:
                    self.inflight.pop(m["id"], None)       # the dropped entry: sent again, the others are not
                else:                                       # an anchor, a ping, a pull or the end was dropped
                    self._reopen_end()                      # an unanswered end goes again (END_RETRIES, paced)
                    if self.anchor_sent is not None and self.anchor_acked != self.anchor_sent:
                        self.anchor_dirty = True
                    self.clock_info_sent = None             # a dropped clock-info goes again (no answer to tell)
                    self.pull_due = True
            else:
                log.warning("relay error %s", json.dumps(m["code"])[:60])
        self.kick.set()
        return None
