"""The StadionUhr side of hockey-online's remote timekeeper relay (slice P2a).

Narrow interface for the rest of the StadionUhr:

* ``pair(code)``: redeems the scorekeeper's 8-character code (``POST /api/tk/v1/redeem``) and starts the link;
* ``unpair()``: "Stadionuhr trennen", ends the link at the relay (``{"t":"end"}``) and drops the token; offline the end
  is kept and sent as soon as the relay is reachable;
* ``status()``: link state, peer, mode, clock sync and every entry with its delivery state (never the token);
* ``enqueue(type, body, entry_id=None)``: one journal entry (``period.start``, ``period.end``; on a v2 session also
  the v2 events of protocol.V2_TYPES);
* ``attach_journal(journal)``: the P1 journal (stadionuhr/journal.py) is the one source of the entries (period start
  and end, goals, penalties, timeouts, goalkeeper changes; ``journal.relay_entry`` translates them): it
  feeds the outbox with its own ``suj_`` ids (no second id scheme), the relay epoch follows the journal's epoch (one per
  game), and at startup the journal entries after the outbox's journal mark are queued (a power cut between the
  journal's fsync and the outbox write loses nothing; idempotent by id); its clock and period entries wake the clock
  sampler at once;
* the clock feed: while paired the relay thread samples the scoreboard (``clockfeed.read_clock``) for the anchor and,
  without an attached journal, for period start and end and the new game;
* the game number (#419, #433, journal.py "The game number"): to a relay whose welcome takes it every entry goes out with the
  number of the game it was written in and every anchor with the number read together with the clock; a new game then sends
  an anchor also when the clock stood at 0:00 before, and the anchor of the game on the board goes before its entries
  (session.py ``_waits``). A relay that does not take it gets exactly the frames of 1.9.7;
* a practice (#441, ``Journal.local``) stays on the clock: no entry, no anchor and no clock-info of it goes out, on any
  field; the link goes on with the game after it.

Everything runs on one daemon thread with its own asyncio loop; the engine is never called back and never waits. Not
paired, the thread does not run: no sampling, no network, no file writes.

The link record (link id, pi token, ws path, base) lives in config.json section ``ho_relay`` (mode 0600 like every
config write; a secret section of backup.py, exported only with secrets). The token is never logged and never returned.

Multi-field mode (issue #217, stadionuhr/horelay/fields.py): one HoRelay per field. Field A is this module's defaults
(section ``ho_relay``, ``ho-relay/outbox.json``, the journal's own entry ids); fields B and C have their own section, outbox
and entry ids (``field_entry_id``). ``multi`` (more than one field paired) keeps everything but period start and end off
the wire; with ``shared_games`` (more than one field set up) the Pi's new game opens no relay epoch: each field's host
opens its next game itself and the outbox tells the games apart by the entries' journal epochs (``Outbox.on_host_mode``).

The end of a game (issue #399): no timer and no new game on the board ends a link. hockey-online ends it itself seconds
after the final, unless the scorekeeper ticked "Für die nächsten Spiele behalten": then it says ``final``, closes its
socket and sends nothing else (protocol 4.7), and the next scoresheet takes the link over. The Pi cannot tell that from a
browser closed too early, so ``final`` with the host gone is ``parked``: the link stays, and does not block. A code the
operator types or an offer the operator made replaces it (``_make_room``); a forgotten one ends by the relay's retention
(24 hours after the final), which frees the field like every end by the relay.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import hashlib
import ipaddress
import json
import logging
import secrets
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from . import protocol as p
from .clockfeed import AnchorEvent, ClockTracker, NewGame, PeriodEvent, read_clock
from .gameinfo import clock_info_of
from .outbox import Outbox
from .session import AnchorState, Session, SessionEnd
from .timesync import OffsetEstimator
from .ulid import new_entry_id
from ..hdindex import DEFAULT_HO_BASE, explicit_ho_base, ho_base

log = logging.getLogger(__name__)

SECTION = "ho_relay"
STRAY_TRIES = 20                      # connects to end a link that was not taken (end_stray)
STRAY_SESSION_S = 15.0                # one such session: welcome, end, ended
DEFAULT_BASE = DEFAULT_HO_BASE                    # production; ho_base() (STADIONUHR_HO_BASE) overrides it
ALLOWED_HOSTS = frozenset({urlsplit(DEFAULT_HO_BASE).hostname})   # the host the P1 client (stadionuhr/ho) talks to
REDEEM_PATH = "/api/tk/v1/redeem"
REDEEM_TIMEOUT_S = 10.0
ANSWER_MAX = 4096
PEER_OFFLINE_S = 60.0           # "Punktrichter offline" once the host is gone this long
WEAK_SYNC_RTT_MS = 800.0        # "Uhrabgleich schwach" above this round trip
WRONG_LINK_MAX = 3              # welcomes in a row that name another link: then the link is parked until re-paired
WRONG_LINK_TEXT = "falscher Link, bitte neu koppeln"
CLOCK_TYPES = frozenset({"period.start", "period.end", "period.set", "period.next", "clock.run", "clock.set",
                         "intermission.start", "overtime.start", "period.reopen"})   # the clock anchor may differ after these
STABLE_S = 60.0                 # a link must stay up this long before the reconnect backoff starts over
REPLACE_WAIT_S = 5.0            # a parked link that is replaced: how long its end at the relay may take
UNSEEN_END_S = 60.0             # an end of a link the relay never welcomed: given up (dropped here) after this long (#367)


def field_entry_id(field: str, journal_id: str) -> str:
    """The entry id of journal entry ``journal_id`` on field ``field``: field A keeps the journal's id (a v1.5.1 outbox
    dedups by it); another field gets ``suj_`` plus the id's 10 time characters plus 16 Crockford characters of
    sha256(field + id). Deterministic, so a replay after a restart rebuilds the same id; never the same on two links."""
    if field == "A":
        return journal_id
    v = int.from_bytes(hashlib.sha256((field + journal_id).encode()).digest()[:10], "big")
    tail = "".join(p.CROCKFORD[(v >> (5 * k)) & 31] for k in range(15, -1, -1))
    return "suj_" + journal_id[4:14] + tail


STATE_LABELS = {"queued": "lokal", "held": "lokal", "stored": "gesendet", "waiting": "wartet", "applied": "übernommen",
                "merged": "zusammengeführt", "rejected": "abgelehnt", "superseded": "ersetzt", "refused": "abgelehnt"}


class RelayError(Exception):
    def __init__(self, code: str, message: str, status: int, retry_after: float | None = None):
        super().__init__(code)
        self.code, self.message, self.status, self.retry_after = code, message, status, retry_after


@dataclass
class HttpAnswer:
    status: int
    headers: dict[str, str]
    body: bytes


def _loopback(host: str | None) -> bool:
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_base(base: str) -> str:
    """The hockey-online base URL: https, or http only to a loopback host (tests, a local relay)."""
    u = urlsplit(base)
    if u.scheme not in ("https", "http") or not u.hostname or u.path not in ("", "/") or u.query or u.username:
        raise ValueError("base must be an origin like https://host")
    if u.scheme == "http" and not _loopback(u.hostname):
        raise ValueError("plain http only to a loopback host")
    return f"{u.scheme}://{u.netloc}"


def allowed_hosts() -> frozenset:
    """Production only; plus the host of STADIONUHR_HO_BASE when the operator set it explicitly (a staging e2e)."""
    try:
        extra = urlsplit(explicit_ho_base() or "").hostname
    except ValueError:
        extra = None
    return ALLOWED_HOSTS | {extra} if extra else ALLOWED_HOSTS


def allowed_base(base: object) -> str | None:
    """A stored base the token may be sent to: an https origin (no port, path or user) on an allowed hockey-online host."""
    if not isinstance(base, str):
        return None
    try:
        u = urlsplit(base)
        port = u.port
    except ValueError:
        return None
    if (u.scheme != "https" or u.hostname not in allowed_hosts() or port is not None or u.path not in ("", "/")
            or u.query or u.fragment or u.username is not None or u.password is not None):
        return None
    return f"https://{u.hostname}"


def default_post(url: str, body: bytes, timeout: float) -> HttpAnswer:
    """POST JSON without an Origin header (the Pi is not a browser). At most ANSWER_MAX bytes of the answer are read."""
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "StadionUhr"})
    handlers = [urllib.request.ProxyHandler({})] if _loopback(urlsplit(url).hostname) else []
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as r:
            return HttpAnswer(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(ANSWER_MAX + 1))
    except urllib.error.HTTPError as e:
        with contextlib.closing(e):
            return HttpAnswer(e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read(ANSWER_MAX + 1))


# websockets logs the handshake headers at DEBUG, the Authorization header with the token included: its own logger,
# never below INFO, whatever the root level is
WS_LOG = logging.getLogger("stadionuhr.horelay.ws")
WS_LOG.setLevel(logging.INFO)


async def default_connect(url: str, token: str) -> Any:
    """The WebSocket to the relay: the token in ``Authorization: Bearer``, subprotocols tk.v2 then tk.v1 (the relay picks
    one; its welcome's ``v`` says which), no Origin header."""
    headers = {"Authorization": f"Bearer {token}"}
    loop_host = _loopback(urlsplit(url).hostname)
    try:
        from websockets.asyncio.client import connect          # websockets >= 13
    except ImportError:                                          # pragma: no cover - older websockets on a Pi image
        from websockets.client import connect as legacy          # type: ignore[no-redef]
        return await legacy(url, extra_headers=headers, subprotocols=list(p.SUBPROTOCOLS), open_timeout=10,
                            max_size=1 << 20, close_timeout=2, user_agent_header="StadionUhr", logger=WS_LOG)
    kw: dict[str, Any] = {"additional_headers": headers, "subprotocols": list(p.SUBPROTOCOLS), "open_timeout": 10,
                          "max_size": 1 << 20, "close_timeout": 2, "user_agent_header": "StadionUhr",
                          "logger": WS_LOG}
    if loop_host:
        kw["proxy"] = None
    try:
        return await connect(url, **kw)
    except TypeError:                                            # websockets 13/14: no proxy argument yet
        kw.pop("proxy", None)
        return await connect(url, **kw)


def handshake_status(exc: BaseException) -> int | None:
    resp = getattr(exc, "response", None)
    if resp is not None and isinstance(getattr(resp, "status_code", None), int):
        return resp.status_code
    code = getattr(exc, "status_code", None)
    return code if isinstance(code, int) else None


def handshake_error(exc: BaseException) -> str | None:
    """The ``error`` code of a refused handshake's JSON body (``relay-off`` of a switched-off relay), or None."""
    body = getattr(getattr(exc, "response", None), "body", None)
    if not isinstance(body, (bytes, bytearray)) or len(body) > ANSWER_MAX:
        return None
    try:
        data = json.loads(bytes(body))
    except ValueError:
        return None
    err = data.get("error") if isinstance(data, dict) else None
    return err if isinstance(err, str) and len(err) <= 40 else None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class HoRelay:
    def __init__(self, config, data_dir: str | Path | None = None, *, board=None, wallclock=None,
                 base: str | None = None, ws_base: str | None = None,
                 http_post: Callable[[str, bytes, float], HttpAnswer] = default_post,
                 ws_connect: Callable[[str, str], Any] = default_connect,
                 sample_s: float = 0.1, backoff: tuple[float, ...] = p.BACKOFF_S, ping_first_s: float = 1.0,
                 ping_every_s: float = 30.0, ack_timeout_s: float = 10.0, mono: Callable[[], float] = time.monotonic,
                 stable_s: float = STABLE_S, field: str = "A", section: str = SECTION, outbox: str = "outbox.json",
                 multi: Callable[[], bool] | None = None, shared_games: Callable[[], bool] | None = None,
                 link_taken: Callable[[str], bool] | None = None, anchor_hold: Callable[[], bool] | None = None,
                 hold_state: Callable[[], tuple] | None = None):
        self.config, self.board, self.wallclock = config, board, wallclock
        self.field, self.section = field, section
        self._multi = multi or (lambda: False)                  # wire filter: only period start and end (spec 2.1a)
        self._shared_games = shared_games or (lambda: False)    # a new Pi game opens no relay epoch
        self._link_taken = link_taken or (lambda _lid: False)   # another field holds this link
        # after a restart with a stored game that is not resumed yet: the fresh board is no game, no anchor of it goes
        # out (the clock is not even sampled) until the game is resumed or a new one starts (server.py AnchorHold)
        self._anchor_hold = anchor_hold or (lambda: False)
        # (held, generation, confirmed token) in one read (server.py AnchorHold.state): the real game's anchor during the hold (#526)
        self._hold_state = hold_state or (lambda: (self._anchor_hold(), 0, None))
        self.base = check_base(base or ho_base())
        self.ws_base = check_base(ws_base) if ws_base else self.base
        self.http_post, self.ws_connect = http_post, ws_connect
        self.sample_s, self.backoff = sample_s, tuple(backoff)
        self.ping_first_s, self.ping_every_s, self.ack_timeout_s = ping_first_s, ping_every_s, ack_timeout_s
        self.mono, self.stable_s = mono, stable_s
        self.unseen_end_s = UNSEEN_END_S
        self._unseen_end: tuple | None = None   # (gen, since, journal epoch) of an end the relay has not seen (#367)
        self.outbox = Outbox(Path(data_dir) / "ho-relay" / outbox if data_dir is not None else None)
        self.estimator = OffsetEstimator()
        self._lock = threading.RLock()        # status fields, thread handle
        self._pair_lock = threading.Lock()    # one pair or unpair at a time
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake: asyncio.Event | None = None
        self._stop = threading.Event()
        self._started = False
        self._session: Session | None = None
        self._anchor: AnchorState | None = None
        self._anchor_named: AnchorState | None = None   # for a relay that takes the game number: also new with each game
        self._tracker: ClockTracker | None = None
        self._gen: str | None = None          # link generation the tracker belongs to
        self._journal = None                  # the P1 journal: period start and end and the epoch; the tracker's are dropped
        self._local = False                   # the last clock sample was of a practice (#441)
        self._was_held = False                # a sample found the anchor hold (or ``apart``) on since the last read (#525, #578)
        # the last sample that read the board (#526): (the hold's generation, the journal number, the host game, the welcomed
        # session or None); the anchors of it are what may go during the next hold (``_kept``)
        self._stamp: tuple | None = None
        self._apart: int | None = None        # the number of a resumed game whose sheet this link's is not (resumed)
        self._apart_host: tuple = ()          # the host's game counter (Outbox "game") and the link when it was resumed
        self._left: int | None = None         # a game held apart that another game took the board from (left_apart)
        self._info_game: str | None = None    # the host game of the last tk.v3 game-info frame
        self._sample_now: asyncio.Event | None = None
        self._wrong_links = 0                 # welcomes in a row that named another link
        self.on_pair: list[Callable[[], None]] = []   # called after a code pairing went through (the offers, #196)
        self.on_change: list[Callable[[], None]] = []  # called after the link record was written or dropped (fields.py)
        # called when the link of a game that is over went after the board began a later one (server.py: the team data)
        self.on_done: list[Callable[[], None]] = []
        # tk.v3 (#335, gameinfo.py): the host's game-info and roster frames, on the relay thread (never blocking)
        self.game_info_listeners: list[Callable[[dict], None]] = []
        self._clock_info_seen: dict | None = None
        self._st: dict[str, Any] = self._blank_status()

    @staticmethod
    def _blank_status() -> dict:
        return {"conn": "idle", "since": None, "peer": None, "peer_since": None, "mode": None, "error": None,
                "offset_ms": None, "rtt_ms": None, "anchor_rev": None, "ended": None, "attempt": 0,
                "retry_in_s": None}

    # ---- link record (config section, secret) -------------------------------------------------------------------
    def link(self) -> dict | None:
        rec = self.config.get(self.section)
        if not isinstance(rec, dict):
            return None
        if not (isinstance(rec.get("link_id"), str) and p.LINK_ID_RE.fullmatch(rec["link_id"])
                and isinstance(rec.get("token"), str) and p.TOKEN_RE.fullmatch(rec["token"])):
            return None
        return rec

    @property
    def paired(self) -> bool:
        return self.link() is not None

    @property
    def sheet_final(self) -> bool:
        """The scoresheet of this link last said ``final`` (kept across a restart and while offline)."""
        return self.paired and self.outbox.get("host_mode") == "final"

    @property
    def sheet_live(self) -> bool:
        """The scoresheet of this link last said ``live``."""
        return self.paired and self.outbox.get("host_mode") == "live"

    @property
    def parked(self) -> bool:
        """The link waits for the next scoresheet (or was left behind): ``final`` and the host is gone. Only while the
        relay is reached: what the host does while this Pi is offline is unknown, so such a link is never replaced."""
        rec = self.link()
        with self._lock:
            host_gone = self._st["conn"] == "online" and self._st["peer"] is False
        return host_gone and rec is not None and not rec.get("ending") and self.sheet_final

    @property
    def occupied(self) -> bool:
        """A link holds this field: any but a parked one."""
        return self.paired and not self.parked

    def last_end(self) -> dict | None:
        """How the last link ended (``{"reason", "at"}``: ``ended-host``, ``ended-pi``, ``ended-relay``, ``budget``, ``gone``,
        ``bad-token``, ``replaced``, ``unpaired-local``, ...), None since a link was made."""
        with self._lock:
            ended = self._st.get("ended")
        return dict(ended) if isinstance(ended, dict) else None

    def outlived_its_game(self, link_id: str) -> bool:
        """Link ``link_id`` is on, and the scoresheet it was made for is final, or a later one took it over: from then on
        it follows its scoresheets, whatever the board does (offer.py). Not while that first scoresheet is still live
        (not signed): a new game on the board would write into it, so there the link ends (protocol 9.11.7)."""
        return ((self.link() or {}).get("link_id") == link_id
                and (self.outbox.get("host_mode") == "final" or self.outbox.get("game") > 0))

    def _ws_url(self, rec: dict) -> str | None:
        """The socket goes to the relay the link was paired with (its stored ``base``), whatever the environment says
        now. A stored base that is not the configured one must be an https origin on an allowed host (config.json can
        be restored from a bundle): else None and no connection, the token never leaves for another host. ``ws_base``
        only stands in for the current base (a test seam) and for records without a base."""
        base = self.ws_base
        stored = rec.get("base")
        if stored is not None and stored != self.base:
            ok = allowed_base(stored)
            if ok is None:
                return None
            base = ok
        scheme = "wss" if base.startswith("https:") else "ws"
        return f"{scheme}://{urlsplit(base).netloc}/api/tk/v1/links/{rec['link_id']}/ws"

    # ---- lifecycle --------------------------------------------------------------------------------------------------
    def start(self) -> None:
        """Called with the app's lifespan: the thread runs only while a link exists."""
        self._started = True
        if self.paired:
            self._ensure_thread()

    def close(self, timeout: float = 3.0) -> None:
        self._started = False
        self._stop.set()
        self._poke()
        t = self._thread
        if t is not None:
            t.join(timeout)

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                self._poke()
                return
            self._stop.clear()
            name = "ho-relay" if self.field == "A" else f"ho-relay-{self.field}"
            self._thread = threading.Thread(target=self._thread_main, name=name, daemon=True)
            self._thread.start()

    def _poke(self, anchor_changed: bool = False) -> None:
        loop, wake = self._loop, self._wake
        if loop is None or wake is None:
            return
        def _do() -> None:
            wake.set()
            if self._session is not None:
                self._session.wake(anchor_changed)
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(_do)

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception:   # noqa: BLE001 - the relay must never take the app down
            log.exception("ho relay thread")
        finally:
            with self._lock:
                self._loop = self._wake = self._sample_now = None
                self._thread = None
                # a pair that came while this thread was on its way out
                restart = self._started and not self._stop.is_set() and self.paired
            if restart:
                self._ensure_thread()

    async def _main(self) -> None:
        self._loop, self._wake, self._sample_now = asyncio.get_running_loop(), asyncio.Event(), asyncio.Event()
        tasks = [asyncio.create_task(self._sampler()), asyncio.create_task(self._link_loop())]
        while not self._stop.is_set() and self.link() is not None:
            await self._sleep(0.5)
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(BaseException):
                await t

    async def _sleep(self, seconds: float) -> None:
        wake = self._wake
        if wake is None:
            await asyncio.sleep(seconds)
            return
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(wake.wait(), seconds)
        wake.clear()

    def _set(self, **kw: Any) -> None:
        with self._lock:
            self._st.update(kw)

    # ---- clock feed ---------------------------------------------------------------------------------------------
    async def _sampler(self) -> None:
        while not self._stop.is_set():
            try:
                self._sample_once()
            except Exception:   # noqa: BLE001 - a sampling bug never stops the link
                log.exception("ho relay clock sample")
            ev = self._sample_now
            if ev is None:
                await asyncio.sleep(self.sample_s)
                continue
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(ev.wait(), self.sample_s)
            ev.clear()

    def _sample_once(self) -> None:
        rec = self.link()
        if self.board is None or rec is None or rec.get("ending"):
            return
        ci = clock_info_of(self.board)
        if ci != self._clock_info_seen:      # the counting direction or period length changed: clock-info (v3)
            self._clock_info_seen = ci
            self._poke()
        # the look at the hold and the read in one hold of the board lock: a mode sets the hold under it before the reset
        # (gameguard.py ``_leaves``), so a sample that saw no hold never reads the fresh board (#525). What the hold of a game
        # held apart asks of config.json and the outbox is asked before: their writes never hold up the board lock (#533)
        look = self._apart_look()
        # what the stamp names besides the board: the host game (the outbox, asked before the board lock, #533; it changes on this
        # thread only, or with a new link) and this connection, once welcomed: one sampled across a gap is never kept (D26)
        host, session = self._host_game(), self._session
        with self._board_lock():
            # the generation before the look: a hold is put on under this lock only, so a sample that finds none read the board in
            # that generation (a release may come meanwhile: the stamp is then of the hold, and no later hold's token names it)
            gen = self._hold_state()[1]
            if self._apart_settle(look) or self._held(session):
                self._was_held = True
                return
            s = read_clock(self.board, journal=self._journal)
            self._stamp = gen, s.game, host, session if session is not None and session.welcomed else None
        was, self._local = self._local, s.local
        if s.local:
            return                           # a practice (#441): its clock is not the link's
        if was or self._was_held:
            # an anchor or a clock-info that had to wait for the end of the practice or the hold goes now, also one the relay
            # refused or dropped before the hold: the clock may stand where it was, so no change of it kicks the sender (#525)
            self._was_held = False
            self._poke()
        if self._tracker is None or self._gen != rec.get("gen"):
            saved = self.outbox.get("tracker")
            self._gen = rec.get("gen")
            self._tracker = ClockTracker(saved if isinstance(saved, dict) else None)
            if not isinstance(saved, dict):
                self._tracker.adopt(s)       # paired in the middle of a game: what happened before is not sent
                self.outbox.set_tracker(self._tracker.state())
        for ev in self._tracker.feed(s):
            if isinstance(ev, (NewGame, PeriodEvent)):
                if self._journal is not None:
                    continue               # the journal's entries and epoch go out, never a guess from the clock
                if isinstance(ev, NewGame):
                    if not self._shared_games():
                        self.outbox.new_epoch()
                else:
                    self._append(ev.type, p.period_body(ev.period, ev.gs, self._wall_clock()))
            elif isinstance(ev, AnchorEvent):
                if ev.stopped:
                    srv = self.estimator.server_now(ev.mono * 1000)
                    # known smell (review finding 6, left as is): without a server offset yet the wall clock stands in
                    self.outbox.set_last_stop(srv if srv is not None else int(time.time() * 1000))
                self._anchor = AnchorState(ev.running, ev.gs_ms, ev.mono)
                self._anchor_named = AnchorState(ev.running, ev.gs_ms, ev.mono, s.game)
                self._poke(anchor_changed=True)
        if self._anchor_named is not None and self._anchor_named.game != s.game:
            # a new game and the clock did not move ("Neues Spiel" at 0:00): only the number tells, so only a relay that
            # takes it gets this anchor (now, or with the next welcome)
            self._anchor_named = AnchorState(s.running, s.gs_ms, s.mono, s.game)
            if self._session is not None and self._session.takes_game:
                self._poke(anchor_changed=True)
        self.outbox.set_tracker(self._tracker.state())

    def _wall_clock(self) -> str | None:
        """"HH:mm" local time, only while the Pi's clock is synchronised (else the host stamps its own)."""
        wc = self.wallclock
        hhmm = wc.hhmm() if wc is not None else None
        return f"{hhmm[0]:02d}:{hhmm[1]:02d}" if hhmm else None

    # ---- entries ------------------------------------------------------------------------------------------------
    def enqueue(self, type_: str, body: dict, entry_id: str | None = None) -> dict | None:
        """One entry for hockey-online (P2a allow-list). Not paired: nothing happens (None). ValueError when malformed."""
        if not self.paired or (self._multi() and type_ not in p.V1_TYPES):
            return None
        return self._append(type_, body, entry_id)

    def attach_journal(self, journal) -> None:
        """The P1 journal is the source of the entries: each period start and end it writes goes to the outbox with its
        own id. Called once, at startup (server.py), before ``start``: the entries the outbox missed are queued now. The
        listener runs inside the journal's flush under the scoreboard lock: it only appends to the outbox and never
        raises into the game."""
        self._journal = journal
        journal.listeners.append(self._on_journal)
        try:
            self._replay_journal()
        except Exception:   # noqa: BLE001 - a replay bug never stops the app
            log.exception("ho relay: journal replay")

    def _board_lock(self):
        return self.board.lock if self.board is not None else contextlib.nullcontext()

    def _replay_journal(self) -> None:
        """The journal entries after the outbox's journal mark (on the card, never in the outbox: a power cut between the
        two writes). An outbox without a mark (an older build) starts at the journal's head: nothing older is guessed."""
        j = self._journal
        if j is None or not self.paired:
            return
        with self._board_lock():
            mark = self.outbox.get("journal")
            if mark is None:
                self.outbox.set_journal_mark(*j.mark())
                return
            for e in j.since(mark["seq"] if mark["epoch"] == j.epoch else 0):
                self._take(e)

    def _on_journal(self, e: dict) -> None:
        if not self.paired:
            return
        if e.get("type") in CLOCK_TYPES:
            self._wake_sampler()
        self._take(e)

    def _own_ids(self, frame: dict) -> dict:
        """The frame with this field's entry ids (its own and the ones its body names)."""
        if self.field == "A":
            return frame
        body = dict(frame["body"])
        for k in ("target", "ends"):
            if isinstance(body.get(k), str):
                body[k] = field_entry_id(self.field, body[k])
        return {**frame, "id": field_entry_id(self.field, frame["id"]), "body": body}

    def _resolve(self, frame: dict) -> dict | None:
        """A v2 frame that names another entry names one this link carries: a correction, an end or a revoke whose
        target never went to the relay (it happened before the link) is not sent; a goal's ``ends`` that the relay
        never got becomes null."""
        body = frame["body"]
        if "target" in body and not self._offered(body["target"]):
            return None
        if body.get("ends") is not None and not self._offered(body["ends"]):
            return {**frame, "body": {**body, "ends": None}}
        return frame

    def _offered(self, entry_id: str) -> bool:
        e = self.outbox.entry(entry_id)
        return e is not None and e["code"] != "apart"

    def _take(self, e: dict) -> None:
        """One journal entry on the card: an entry the relay protocol carries (``relay_entry``: period start and end,
        and the v2 events) goes to the outbox once (by its id), also while the relay speaks v1 (then the outbox holds a
        v2 entry until a v2 welcome, so the journal mark may pass it); the first one of a newer journal epoch (a new
        game) opens the next relay epoch first."""
        from ..journal import number_of, relay_entry
        frame = relay_entry(e)
        if (self.outbox.waits(number_of(e)) and not self.apart()
                and (frame["type"] != "period.end" if frame is not None else e["type"] == "clock.run" and e["body"].get("running"))):
            # the game plays on under the open scoresheet: what waited of it goes, before this entry
            self.outbox.plays_on(self._pi_game(but=self._own_ids(frame)["id"] if frame is not None else None, alive=True))
            self._poke()
        if frame is not None:
            frame = self._resolve(self._own_ids(frame))
        if frame is None:
            return
        mark = self.outbox.get("journal")
        if mark is not None and e["epoch"] == mark["epoch"] and e["seq"] <= mark["seq"]:
            return                          # taken before (a replay at startup)
        if self.outbox.entry(frame["id"]) is not None:
            return
        # a resumed game of another sheet (#442): never sent, only counted, and it opens no relay epoch. Should the host open its next
        # game while it is on the board, that one takes its period start and end from the journal (Outbox._next_game)
        apart = self.apart()
        if mark is not None and e["epoch"] != mark["epoch"] and not self._shared_games() and not apart:
            self.outbox.new_epoch()         # more than one field: each host opens its next game (Outbox.on_host_mode)
        if ((self._multi() and frame["type"] not in p.V1_TYPES) or self._journal.local_entry(e)
                or (e.get("numbered") and self.outbox.numbered is False)):
            # never sent, not even after a restart: more than one field (spec 2.1a), a practice (#441), a period start only
            # a relay that takes the number gets (journal.py)
            self.outbox.set_journal_mark(e["epoch"], e["seq"])
            return
        try:
            self.outbox.append(frame["id"], frame["type"], frame["body"], journal=(e["epoch"], e["seq"]),
                               number=number_of(e), only_numbered=bool(e.get("numbered")), apart=apart)
        except ValueError as err:           # a full outbox, a body the relay would refuse
            log.warning("ho relay: journal entry not queued (%s)", err)
            if apart:                       # nor after a restart, when nothing is held apart yet
                self.outbox.set_journal_mark(e["epoch"], e["seq"])
            return
        if apart:
            return
        self.outbox.note_sheet(number_of(e), self._info_game)   # what the sheet is while this game is on the board (resumed)
        self._poke()

    def _on_host_mode(self, mode: object) -> bool:
        """The host's mode (the session's welcome or ``mode`` frame) to the outbox, with the Pi's current game read from
        the journal (read only at a next game or a first pregame). Under the scoreboard lock: no journal entry is
        written or taken meanwhile, so every one the journal holds has been offered to the outbox and the next one goes
        in after the next game opened."""
        lock = self.board.lock if self.board is not None else threading.RLock()
        with self.outbox.beside(lock):              # written after the board lock (#597)
            before = self.outbox.get("game"), self.outbox.game_number()
            nxt = self.outbox.on_host_mode(mode, self._multi(), self._pi_game)
            if (self.outbox.get("game"), self.outbox.game_number()) != before and not (nxt and self.outbox.goes_on()):
                self._unseen()
            self._apart_end()                       # the host's next game may end a hold (#625)
        return nxt

    def _unseen(self) -> None:
        """X of the host's current game was just taken (a next game, the link made): taken while the journal's game is not
        on the board (the idle board after a restart, before "Spiel fortsetzen"), it is no proof whose sheet that is (#442,
        ``resumed``). Under the scoreboard lock."""
        if self._journal is not None and self._journal.on_board() is None:
            self.outbox.mark_unseen()

    def _pi_game(self, but: str | None = None, held: bool = False, alive: bool = False) -> tuple | None:
        """(the journal's epoch, its frames with this field's ids, in order, the number of the game on the board, the highest number
        given, that game has not begun, the board holds a game the journal has no number for yet: restored, #452; that game is in
        play: its clock runs, or it does something (``alive``); False in a break or while the clock stands, which may also be a test or
        a game nobody ended; None on an idle board or when the game is over): the Pi game a next game may carry on
        (Outbox._next_game: the periods, the others only say that a game was played); None without a journal. No frame of a
        practice (#441), nor of the entry ``but``, which is on its way in. ``held``: the game on the board is held apart (``apart``),
        so for this scoresheet it is not in play."""
        from ..journal import number_of, relay_entry
        j = self._journal
        if j is None:
            return None
        epoch, out = j.epoch, []
        for e in j.since(0):
            frame = relay_entry(e) if e.get("epoch") == epoch and not j.local_entry(e) else None
            if frame is not None and (frame := self._own_ids(frame))["id"] != but:
                out.append({**frame, "number": number_of(e), "only_numbered": bool(e.get("numbered"))})
        blank = self.board is None or self.board.is_pristine()
        there, b = j.on_board() is not None, self.board
        plays = (None if not there or held or (b is not None and b.phase == "final")
                 else b is None or b.clock.running or b.phase == "shootout"
                 or alive and (b.phase != "intermission" or b.intermission_resumes))
        return epoch, out, j.game, j.top(), there and not j.begun and not j.played and blank, not there and not blank, plays

    def resample(self) -> None:
        """Sample the clock at once (the anchor hold ended): never blocks, a no-op while the thread is not running."""
        self._wake_sampler()

    def _wake_sampler(self) -> None:
        loop, ev = self._loop, self._sample_now
        if loop is not None and ev is not None:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(ev.set)

    def _append(self, type_: str, body: dict, entry_id: str | None = None) -> dict:
        e = self.outbox.append(entry_id or new_entry_id(), type_, body)
        self._poke()
        return e

    # ---- the link loop ------------------------------------------------------------------------------------------
    async def _link_loop(self) -> None:
        attempt = 0
        while not self._stop.is_set():
            rec = self.link()
            if rec is not None and self._give_up_unseen_end():
                rec = None
            if rec is None:
                await self._sleep(1.0)
                continue
            self._set(conn="connecting", attempt=attempt + 1, retry_in_s=None)
            started = self.mono()
            end = await self._connect_once(rec)
            if self._stop.is_set():
                return
            if end.final:
                self._finish(end.reason)
                attempt = 0
                continue
            if end.reason == "not-own":       # the record went or is another link's: that one connects at once
                attempt = 0
                continue
            if self.link() is None:
                continue
            if end.reason == "wrong-link":
                self._wrong_links += 1
                if self._wrong_links >= WRONG_LINK_MAX:
                    await self._park_wrong_link(rec)
                    attempt = 0
                    continue
            if end.welcomed and self.mono() - started >= self.stable_s:
                attempt = 0          # only a link that held resets the backoff: a flapping one keeps climbing
            delay = self.backoff[min(attempt, len(self.backoff) - 1)]
            attempt += 1
            with self._lock:
                since = self._st.get("since") if self._st.get("conn") == "offline" else _now_iso()
            self._set(conn="offline", since=since, retry_in_s=delay)
            await self._sleep_unless_new_link(delay, rec)

    async def _park_wrong_link(self, rec: dict) -> None:
        """Three welcomes named another link: no more connects (each one is an upgrade request at the relay). The token
        stays; the link waits for the user to pair again or to unpair, which drops it locally."""
        self._set(conn="wrong_link", error=WRONG_LINK_TEXT, retry_in_s=None)
        log.warning("ho relay: the relay names another link, stopped until paired again")
        while not self._stop.is_set():
            cur = self.link()
            if cur is None or cur.get("gen") != rec.get("gen"):
                return
            if cur.get("ending"):
                self._finish("unpaired-wrong-link")
                return
            await asyncio.sleep(0.25)

    async def _sleep_unless_new_link(self, delay: float, rec: dict) -> None:
        end_at = time.monotonic() + delay
        while not self._stop.is_set() and time.monotonic() < end_at:
            cur = self.link()
            if cur is None or cur.get("gen") != rec.get("gen") or (cur.get("ending") and not rec.get("ending")):
                return
            if self._give_up_unseen_end():
                return
            await asyncio.sleep(min(0.25, max(0.0, end_at - time.monotonic())))

    async def _connect_once(self, rec: dict) -> SessionEnd:
        url = self._ws_url(rec)
        if url is None:
            self._set(error="base-not-allowed")
            return SessionEnd(False, None, "unreachable", False)
        try:
            conn = await self.ws_connect(url, rec["token"])
        except Exception as e:   # noqa: BLE001 - every refusal or network failure is one reconnect decision
            status = handshake_status(e)
            if status == 404 and handshake_error(e) == "relay-off":
                self._set(error="relay-off")             # switched off: not a gone link, retry with backoff
            else:
                self._set(error=f"http-{status}" if status else "unreachable")
            # an HTTP 401 at the handshake (a proxy, a captive portal, a relay hiccup) does not end the link: only the
            # relay's own close 4401 or 4404 does (Session). It is shown as http-401 and retried with backoff.
            return SessionEnd(False, None, "unreachable", False)
        session = Session(conn, self.outbox, self.estimator, anchor=lambda: self._anchor_for(session),
                          last_stop=lambda: self.outbox.get("last_stop"), status=self._on_status,
                          ending=lambda: bool((self.link() or {}).get("ending")), ping_first_s=self.ping_first_s,
                          ping_every_s=self.ping_every_s, ack_timeout_s=self.ack_timeout_s, mono=self.mono,
                          link_id=rec["link_id"], multi=self._multi, host_mode=self._on_host_mode,
                          game_info=self._on_game_info, clock_info=self._clock_info, board_game=self._board_game,
                          own=lambda: self._owns(rec))
        self._session = session
        self.estimator.reset()
        watcher = asyncio.create_task(self._watch_link(session, rec))
        try:
            return await session.run()
        finally:
            watcher.cancel()
            self._session = None
            self._set(peer=None, peer_since=None)

    def _owns(self, rec: dict) -> bool:
        """The link record is still ``rec``'s link (same link id and generation; ``ending`` may have been set since)."""
        cur = self.link()
        return cur is not None and cur.get("link_id") == rec.get("link_id") and cur.get("gen") == rec.get("gen")

    def resumed(self, before: int | None = None) -> None:
        """"Spiel fortsetzen" brought a stored game back (#442): the journal holds its number. The sheet of this link is that
        game's only when the host's current game is (the outbox's ``holds_game``, by its number: X, where the link was made
        in it or the host opened its next game while it was on the board; or an entry of it queued or acknowledged in the
        host's current game, as #433 sends a game resumed after one in between), and the host's tk.v3 game-info still
        names the host game it named while the resumed one was last on the board (it arrived, or an entry was queued,
        then; kept in the outbox across a restart: ``sheet_of``; without tk.v3 only the outbox counts). What was learnt while
        the game was not on the board (the idle board after a restart: the host's next game then, the link made then, a
        game-info then) is no proof (``Outbox.mark_unseen``). Else, and when that is not known, the resumed game stays apart
        from this link (``apart``): no anchor, no entry, no clock-info of it goes there, and the sheet's teams do not come over
        it, until the game-info names its own sheet again (``_on_game_info``). The frames of a game resumed with its own sheet
        are the ones of before. ``before``: the number in the save, when a restore of a backup gave the game a new one
        (journal.py ``take_over``): what the outbox holds of that number is the game's own only on the link the outbox was made
        for (a restore moves the link record of another clock, not the outbox). A next game that took over with the resumed one last
        on the board is its sheet, idle board or not (``Outbox.goes_on``, #451), unless it left that game with the scoresheet
        before (``Outbox.stayed``: after "Neues Spiel" it writes in a later journal epoch, which the outbox would send): then only
        the game-info naming its sheet says otherwise. Under the scoreboard lock."""
        self._left = None
        if self._journal is None or not self.paired or self._journal.local:      # (a practice goes to no sheet at all)
            self._apart = None
            return
        n = self._journal.game
        own = [n] + ([before] if isinstance(before, int) and before != n
                     and self.outbox.made_for((self.link() or {}).get("link_id")) else [])
        known, now = next((k for k in map(self.outbox.sheet_of, own) if k is not None), None), self._info_game
        other = known is not None and now is not None and known != now    # tk.v3: the host's game-info names another game
        its = any(map(self.outbox.holds_game, own)) and ((known is not None and known == now) or not any(map(self.outbox.stayed, own)))
        self._apart = n if other or not its else None
        self._apart_host = self._host_game()
        if self._apart is not None:
            log.info("ho relay: the resumed game is not the game of the scoresheet (field %s): nothing of it goes there",
                     self.field)

    def _host_game(self) -> tuple:
        """The host's current game: the outbox's counter (the host's next game) and the link (made anew: its ``gen``). An ack
        that moves X is no new host game."""
        return self.outbox.get("game") or 0, (self.config.get(self.section) or {}).get("gen")

    def apart(self) -> bool:
        """The game on the board is a resumed one whose sheet this link's is not (``resumed``). Over once another game is on the
        board, the link ends, or the host opened its next game (or the link was made anew) while the resumed one was on the board:
        that is its sheet, unless it left the game with the scoresheet before (``Outbox.stayed``, #451). While apart, no anchor or
        clock-info of it goes to the sheet, its entries are counted (``lost``), and the panel shows the apart line next to that.
        It ends a hold only under the scoreboard lock, as ``resumed`` sets one: never between the two halves of it (#605).
        A caller that holds that lock already (the game-info hooks, ``_take``, ``left_apart``) asks no file (#625): only the
        journal ends the hold there. Where the host's game or the link change, the hold is decided in that very step
        (``_apart_end``: ``_on_host_mode``, ``_adopt``), so no journal entry after it finds a hold the change ended; also by
        the sampler and by every caller without the lock."""
        if self._apart is None:
            return False
        owned = getattr(getattr(self.board, "lock", None), "_is_owned", None)
        if owned is not None and owned():
            return self._apart_settle(None)
        look = self._apart_look()
        with self._board_lock():
            return self._apart_settle(look)

    def _apart_look(self) -> tuple | None:
        """What ``apart`` asks of the link record (config.json) and the outbox, for the game held apart now: (its number, the
        host's game when it was resumed, whether the files end the hold; None when the journal already does). Changes nothing.
        Each file has its own lock, held through the fsync of a write: the sampler looks before it takes the board lock (#533).
        None while no game is held apart."""
        n, host = self._apart, self._apart_host
        if n is None:
            return None
        if self._journal is None or self._journal.game != n:
            return n, host, None
        return n, host, not self.paired or (
            self._host_game() != host and self.outbox.holds_game(n) and not self.outbox.stayed(n))

    def _apart_settle(self, look: tuple | None) -> bool:
        """``apart`` with the files as ``look`` found them; reads no file. Under the scoreboard lock. A look older than a hold
        set since (``resumed``: another number or another host game, or nothing was held apart then), or one that found another
        game on the board that is not there any more, holds: the next look decides."""
        n = self._apart
        if n is None:
            return False
        if self._journal is None or self._journal.game != n:
            if self._journal is not None:
                self._left = n
            self._apart = None
            return False
        if look is None or look[0] != n or look[1] is not self._apart_host or look[2] is None:
            return True
        if look[2]:
            self._apart = None
            return False
        return True

    def _apart_end(self, gen: str | None = None) -> None:
        """Ends the hold where the host's next game, or the link made anew (``gen``), made the resumed game the sheet's: in the
        same hold of the scoreboard lock as that change (#625). Reads no config, and the outbox the step has just written."""
        n, host = self._apart, self._apart_host
        if n is None:
            return
        over = ((self.outbox.get("game") or 0, gen or host[1]) != host
                and self.outbox.holds_game(n) and not self.outbox.stayed(n))
        self._apart_settle((n, host, over))

    def left_apart(self) -> bool:
        """A new game took the board (server.py, after the journal's new game) from a resumed game held apart: its teams were
        not the sheet's, so the sheet's go on the board again (gameinfo.py ``reapply``). True once."""
        self.apart()
        n, self._left = self._left, None
        return n is not None

    def _held(self, session: Session | None) -> bool:
        """The stored game is not resumed yet (AnchorHold), or the resumed one is not this sheet's game (``apart``). A relay
        that takes the number can tell another game from it: once that one has an entry (in Training, say) the hold is over
        for it, so its anchor goes before the entry (#433)."""
        if self.apart():
            return True
        return self._hold_on(session)

    def _hold_on(self, session: Session | None, st: tuple | None = None) -> bool:
        """``_held`` without ``apart``; ``st``: the hold's state as the caller read it."""
        if not (self._anchor_hold() if st is None else st[0]):
            return False
        if session is None or not session.takes_game or self._journal is None:
            return True
        with self._board_lock():
            return not self._journal.played

    def _anchor_for(self, session: Session) -> AnchorState | None:
        """The anchor ``session`` may send now; None while the stored game is not resumed (but for the real game's own, ``_kept``),
        in a practice, and, for a relay that takes the number, as long as the board shows no game that has one (journal.py
        ``number_on_card``)."""
        if self.apart() or (self._journal is not None and self._journal.local):
            return None
        st = self._hold_state()
        if self._hold_on(session, st):
            return self._kept(session, st)
        # ``_was_held``: no sample since the hold, what is here is from before it, and the host may have opened its next game
        # meanwhile (#578). The sample that clears it renews every anchor the board does not match any more (clockfeed.py)
        if self._was_held:
            return None
        return self._current(session)

    def _current(self, session: Session) -> AnchorState | None:
        """The anchor of the last sample, as ``session`` takes it."""
        if not session.takes_game:
            return self._anchor
        a = self._anchor_named
        return None if a is None or (a.game is None and self._journal is not None) else a

    def _kept(self, session: Session, st: tuple) -> AnchorState | None:
        """During the hold (#526, D20): the anchor of the last sample before it, when the hold is the one that game's leaving put on
        and its route confirmed that game as the offered one (server.py AnchorHold: the token is of the generation right after
        the sample and of the sample's journal number), on the connection it was sampled on (welcomed then) and to the host game
        it was sampled in. Else None: a hold that names no game or another one, an anchor from before an earlier hold, one
        sampled across a link gap or before the host opened its next game. Marked ``kept``: a frame of it goes only while this
        is still so (session.py ``_send_anchor``)."""
        k = self._stamp
        if k is None or st[2] != (k[0] + 1, k[1]) or k[3] is not session or k[2] != self._host_game():
            return None
        a = self._current(session)
        return None if a is None else dataclasses.replace(a, kept=True)

    def wake_sender(self) -> None:
        """The sender looks at its anchor again (the hold's game was confirmed, #526). Never blocks."""
        self._poke()

    def _board_game(self) -> int | None:
        if self._journal is None:
            return None
        with self._board_lock():
            return self._journal.on_board()

    def _clock_info(self) -> dict | None:
        """The clock-info for the session; None in a practice (its game mode is not the link's, #441) and for a resumed game of
        another sheet (``apart``). The files are asked before the board lock (``_apart_look``, #597)."""
        look = self._apart_look()
        with self._board_lock():
            local = self._journal is not None and self._journal.local
            return None if local or self._apart_settle(look) else clock_info_of(self.board)

    async def _watch_link(self, session: Session, rec: dict) -> None:
        """The link record changed under the session (unpair, a restore): close it; an end request: send it."""
        while True:
            await asyncio.sleep(0.2)
            cur = self.link()
            if cur is None or cur.get("gen") != rec.get("gen"):
                with contextlib.suppress(Exception):
                    await session.conn.close()
                return
            if cur.get("ending"):
                session.wake()

    def speaks_info(self) -> bool:
        """Paired and the relay's last welcome spoke tk.v3 (the host can send game info, gameinfo.py)."""
        v = self.outbox.get("relay_v")
        return self.paired and isinstance(v, int) and v >= p.INFO_VERSION

    def _on_game_info(self, m: dict) -> None:
        note = None
        if isinstance(m.get("game"), str):
            look = self._apart_look()           # the files before the board lock (#597)
            lock = self.board.lock if self.board is not None else threading.RLock()
            # which scoresheet holds the link (#451, #452), the journal kept still; the outbox is written after the board lock
            # (#597), and the hold ends in the same step, so never one that ``resumed`` set meanwhile (#625)
            with self.outbox.beside(lock):
                self.outbox.on_sheet(m["game"], lambda: self._pi_game(held=self._apart_settle(look)))
                self._info_game = m["game"]
                back = self._apart_settle(look) and self.outbox.sheet_of(self._apart) == m["game"]
                if back:
                    # the host's game-info names the host game the resumed one's entries went to: its own sheet again (#442)
                    self._apart = None
                    self.outbox.plays_on(self._pi_game())
                on = None if self._journal is None else self._journal.on_board()
            if back:
                log.info("ho relay: the scoresheet holds the resumed game again (field %s)", self.field)
                self._wake_sampler()
                self._poke()
            # noted only for the game on the board (not the idle board after a restart) and not for one held apart: neither
            # makes that sheet the game's own
            if on is not None and not self.apart():
                note = on
        for fn in list(self.game_info_listeners):
            try:
                fn(m)
            except Exception as e:   # noqa: BLE001 - a listener never breaks the link
                log.warning("ho relay: game info listener failed (%s)", type(e).__name__)
        if note is not None:            # after the listeners: the card write never holds the teams back
            self.outbox.note_sheet(note, m["game"])

    def _on_status(self, **kw: Any) -> None:
        upd: dict[str, Any] = {}
        if kw.get("welcome"):
            self._wrong_links = 0
            upd.update(conn="online", since=_now_iso(), error=None, retry_in_s=None)
        if "peer" in kw:
            if kw["peer"] != self._st.get("peer"):
                upd["peer_since"] = time.monotonic()
            upd["peer"] = kw["peer"]
        for k_in, k_out in (("mode", "mode"), ("error", "error"), ("anchor_rev", "anchor_rev")):
            if k_in in kw:
                upd[k_out] = kw[k_in]
        if "offset" in kw:
            upd["offset_ms"] = None if kw["offset"] is None else round(kw["offset"])
            upd["rtt_ms"] = None if kw.get("rtt") is None else round(kw["rtt"])
        self._set(**upd)

    def _finish(self, reason: str) -> None:
        """The link is over (ended by either side, unknown at the relay, token refused): the token goes."""
        over = self._board_moved_on()
        with self._lock:         # one step for ``_make_room``: no status of the old link after the new one's record
            try:
                self.config.delete(self.section)
            except OSError as e:     # the card refuses the write: the link is over all the same, only the record stays
                log.error("ho relay link record not removed (%s)", type(e).__name__)
            self._tracker = None
            self._set(conn="ended", ended={"reason": reason, "at": _now_iso()}, peer=None, retry_in_s=None)
        log.info("ho relay link ended (%s, field %s)", reason, self.field)
        self._changed()
        if over:
            self._call(self.on_done, "game over")

    def _board_moved_on(self) -> bool:
        """The scoresheet's game is over and the board is on a later one, which kept the team data for this link's next
        scoresheet (gameinfo.py ``on_new_game``): without the link that data is nobody's."""
        its = self.outbox.get("game_jepoch")
        return (self.sheet_final and self._journal is not None and its is not None and self._journal.epoch > its
                and self._journal.game != self.outbox.game_number())       # not the same one, resumed in a later epoch

    def _changed(self) -> None:
        self._call(self.on_change, "change")

    @staticmethod
    def _call(listeners: list[Callable[[], None]], what: str) -> None:
        for fn in list(listeners):
            try:
                fn()
            except Exception as e:   # noqa: BLE001 - a listener never breaks the link
                log.warning("ho relay: %s listener failed (%s)", what, type(e).__name__)

    # ---- pairing ------------------------------------------------------------------------------------------------
    def pair(self, code: object) -> dict:
        normalized = p.normalize_code(code)
        if normalized is None:
            raise RelayError("bad_code", "Der Code hat 8 Zeichen (Buchstaben und Ziffern), z. B. 7KQ2-M9XD.", 422)
        with self._pair_lock:
            self._require_free()
            answer = self._redeem(normalized)         # first: a wrong code costs a parked link nothing
            try:
                self._make_room(answer)
            except RelayError as e:
                if e.code != "link_in_use":           # that one is another field's link: it lives on
                    self.end_stray(answer)            # not taken: ended at the relay, never dropped
                raise
            self._adopt(answer, self.base)
        if self._started:
            self._ensure_thread()
        for fn in list(self.on_pair):
            try:
                fn()
            except Exception as e:   # noqa: BLE001 - a listener never undoes the pairing
                log.warning("ho relay: pair listener failed (%s)", type(e).__name__)
        return self.status()

    def adopt_link(self, answer: object, base: str | None = None, *, still: Callable[[], bool] | None = None) -> dict:
        """The tail of ``pair`` for a link that came by hockey-online's device offer (issue #196, protocol 9.6): the
        collected answer ``{linkId, piToken, wsPath, serverNow}`` is the answer of the redeem, so it is checked and
        taken exactly like one. ``base``: the hockey-online origin the offer was made at (default: this relay's).
        ``still``: asked under the board lock right before the record is written (no journal entry, no reset between the
        answer and the write); False means the game this link was made for is over: the record is written as ending, so
        the relay ends the link for both sides as soon as it is reached (the end of ``unpair``), the token is not dropped
        unseen. A parked link is replaced, but only for a game that is still on; a link not taken is the caller's to end
        (``end_stray``)."""
        checked = self._check_answer(answer)
        with self._pair_lock:
            self._require_free()
            if self.parked and still is not None and not still():
                raise RelayError("game_over", "Das Spiel dieser Verbindung ist vorbei.", 409)
            self._make_room(checked)
            self._adopt(checked, base or self.base, still, offered=True)
        if self._started:
            self._ensure_thread()
        return self.status()

    def end_stray(self, answer: object, base: str | None = None) -> bool:
        """A link handed to this Pi that it does not take (another link is on, the card refused the record): it is ended
        at the relay for the host too, over a short session of its own (welcome, ``end``, ``ended``), retried with the
        backoff while the relay cannot be reached (at most STRAY_TRIES connects). Its token stays in memory only and is
        never logged. False when the answer is malformed or its base is not allowed (nothing to end)."""
        try:
            checked = self._check_answer(answer)
        except RelayError:
            return False
        rec = {"link_id": checked["linkId"], "token": checked["piToken"], "base": base or self.base}
        url = self._ws_url(rec)
        if url is None:
            return False
        threading.Thread(target=lambda: asyncio.run(self._end_stray(url, rec)), name="ho-relay-stray",
                         daemon=True).start()
        return True

    async def _end_stray(self, url: str, rec: dict) -> None:
        for attempt in range(STRAY_TRIES):
            if self._stop.is_set():
                return
            try:
                conn = await self.ws_connect(url, rec["token"])
            except Exception:   # noqa: BLE001 - offline, refused, a proxy: the next try (like the link loop)
                conn = None
            if conn is not None:
                try:
                    out = await asyncio.wait_for(self._stray_session(conn, rec["link_id"]), STRAY_SESSION_S)
                except Exception:   # noqa: BLE001 - a broken or slow socket: the next try
                    out = None
                finally:
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(conn.close(), 2.0)
                if out is not None:
                    log.info("ho relay: a link not taken is over (%s)", out)
                    return
            await asyncio.sleep(self.backoff[min(attempt, len(self.backoff) - 1)])
        log.warning("ho relay: a link not taken could not be ended (it dies by retention)")

    @staticmethod
    async def _stray_session(conn: Any, link_id: str) -> str | None:
        """"ended" once the relay confirmed the end (``ended``, the error ``ended``, close 4000 or 4029), "gone" or
        "refused" when there is nothing (more) to end (4404, 4401); None: try again."""
        try:
            async for raw in conn:
                try:
                    m = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                t = m.get("t") if isinstance(m, dict) else None
                if t == "welcome":
                    if m.get("linkId") != link_id:
                        return None
                    await conn.send(p.dumps({"t": "end"}))
                elif t == "ended" or (t == "error" and m.get("code") == "ended"):
                    return "ended"
        except Exception:   # noqa: BLE001 - the close is read below
            pass
        rcvd = getattr(conn, "close_rcvd", None)
        code = getattr(rcvd, "code", None) if rcvd is not None else getattr(conn, "close_code", None)
        return {p.CLOSE_ENDED: "ended", p.CLOSE_BUDGET: "ended", p.CLOSE_GONE: "gone",
                p.CLOSE_BAD_TOKEN: "refused"}.get(code)

    def _require_free(self) -> None:
        """Called with the pair lock held."""
        cur = self.link()
        if cur is not None and self._unseen_end_over(cur):
            self._finish("unpaired-local")            # the end never reached the relay in time: the clock is free
            cur = None
        if cur is not None and self._st.get("conn") != "wrong_link" and not self.parked:
            if cur.get("ending"):
                raise RelayError("ending", "Die alte Verbindung wird noch getrennt. Bitte kurz warten.", 409)
            raise RelayError("already_paired", "Die Stadionuhr ist schon verbunden. Erst trennen.", 409)

    def _make_room(self, answer: dict) -> None:
        """Called with the pair lock held, the new link ``answer`` in hand: a parked link is ended at the relay like
        "Stadionuhr trennen" (its browser is told too) and gone before the new one is written. RelayError, and the new
        link is not taken, when it is not parked any more (the next scoresheet took it over meanwhile: it stays) or when
        its end did not come through."""
        if self._link_taken(answer["linkId"]):
            raise RelayError("link_in_use", "Diese Verbindung gehört schon zu einem anderen Feld.", 409)
        with self._lock:                              # no end by the relay between the look and the write
            self._require_free()
            cur = self.link()
            if cur is None or self._st["conn"] == "wrong_link":
                return
            self.config.set(self.section, {**cur, "ending": True})
        log.info("ho relay: the parked link is replaced (field %s)", self.field)
        self._poke()
        deadline = time.monotonic() + REPLACE_WAIT_S
        while self.link() is not None:
            if time.monotonic() >= deadline:
                self._require_free()                  # RelayError ``ending``
            time.sleep(0.05)

    def _adopt(self, answer: dict, base: str, still: Callable[[], bool] | None = None, *, offered: bool = False) -> None:
        """Called with the pair lock held: marks the journal and writes the link record of a redeemed link."""
        if self._link_taken(answer["linkId"]):
            # the link of another field: never written twice (two sockets of one token would replace each other)
            raise RelayError("link_in_use", "Diese Verbindung gehört schon zu einem anderen Feld.", 409)
        gen = secrets.token_hex(4)          # tells this link from the one before (a session, the tracker)
        with self._board_lock():            # no journal entry between the mark and the link record
            ending = still is not None and not still()
            self.outbox.reset()
            self.outbox.set_link(answer["linkId"], offered=offered)
            if self._journal is not None:   # what the journal holds now (also waiting for the card) happened
                self.outbox.set_journal_mark(*self._journal.mark())   # before the link: never sent
                # the host's game is this Pi game (or later)
                self.outbox.set_game_journal(self._journal.epoch, self._journal.game)
                self._unseen()
            self._tracker, self._anchor, self._anchor_named, self._wrong_links = None, None, None, 0
            rec = {"link_id": answer["linkId"], "token": answer["piToken"], "base": base, "paired_at": _now_iso(),
                   "gen": gen}
            self.config.set(self.section, {**rec, "ending": True} if ending else rec)
            self._apart_end(gen)            # the link made anew may end a hold (#625)
        with self._lock:
            self._st = self._blank_status()
        log.info("ho relay paired (field %s, link %s...)", self.field, answer["linkId"][:4])
        self._changed()

    def _redeem(self, code: str) -> dict:
        body = json.dumps({"v": 1, "code": code}).encode()
        try:
            r = self.http_post(self.base + REDEEM_PATH, body, REDEEM_TIMEOUT_S)
        except Exception as e:   # noqa: BLE001 - DNS, TLS, timeout, refused: one answer, no details of the request
            log.warning("ho relay redeem: %s", type(e).__name__)
            raise RelayError("unreachable", "HockeyOnline ist nicht erreichbar. Netzwerk prüfen.", 503) from None
        data = None
        if len(r.body) <= ANSWER_MAX:
            with contextlib.suppress(ValueError):
                data = json.loads(r.body)
        err = data.get("error") if isinstance(data, dict) else None
        if r.status == 200:
            return self._check_answer(data)
        if r.status == 404 and err == "not-found":
            raise RelayError("code_unknown", "Code unbekannt, schon benutzt oder abgelaufen. Neuen Code beim "
                                             "Punktrichter holen.", 404)
        if r.status == 400:
            raise RelayError("bad_code", "Der Code hat 8 Zeichen (Buchstaben und Ziffern), z. B. 7KQ2-M9XD.", 422)
        if r.status == 429:
            retry = None
            with contextlib.suppress(TypeError, ValueError):
                retry = float(r.headers.get("retry-after", ""))
            raise RelayError("rate_limited", "Zu viele Versuche. Bitte später noch einmal.", 429, retry)
        if r.status == 404:
            raise RelayError("relay_off", "HockeyOnline nimmt gerade keine Stadionuhr an.", 503)
        log.warning("ho relay redeem refused: HTTP %s %s", r.status, (err or "")[:40] if isinstance(err, str) else "")
        raise RelayError("relay_unavailable", "HockeyOnline hat die Verbindung abgelehnt. Später noch einmal.", 503)

    @staticmethod
    def _check_answer(data: object) -> dict:
        ok = (isinstance(data, dict) and isinstance(data.get("linkId"), str) and p.LINK_ID_RE.fullmatch(data["linkId"])
              and isinstance(data.get("piToken"), str) and p.TOKEN_RE.fullmatch(data["piToken"])
              and data.get("wsPath") == f"/api/tk/v1/links/{data['linkId']}/ws")
        if not ok:
            raise RelayError("bad_answer", "HockeyOnline hat unerwartet geantwortet.", 502)
        return data   # type: ignore[return-value]

    def unpair(self, wait_s: float = 5.0) -> dict:
        """"Stadionuhr trennen": the relay ends the link for both sides. Offline the end waits for the connection."""
        with self._pair_lock:
            cur = self.link()
            if cur is None:
                return {**self.status(), "end_confirmed": True, "end_pending": False}
            unseen = not self.outbox.get("welcomed")
            if (self._st.get("conn") == "wrong_link" or (unseen and not self._ends_unseen(cur))
                    or (unseen and cur.get("ending"))):
                # the relay never answered this link (never reachable) or names another one (parked): there is no end to
                # send, the token is dropped here and the link dies at the relay by retention. So does an offer link whose
                # end the relay has not seen yet, at a second "Stadionuhr trennen" (#367): the clock is free at once
                self._finish("unpaired-local")
                return {**self.status(), "end_confirmed": False, "end_pending": False}
            starts_end = not cur.get("ending")
            if starts_end:
                self.config.set(self.section, {**cur, "ending": True})
                if unseen:
                    self._mark_unseen_end(cur)
        if starts_end:
            self._changed()                   # an ending link no longer counts as paired (fields.py)
        if self._started:
            self._ensure_thread()
        self._poke()
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline and self.link() is not None:
            time.sleep(0.05)
        gone = self.link() is None
        return {**self.status(), "end_confirmed": gone, "end_pending": not gone}

    def _mark_unseen_end(self, cur: dict) -> None:
        with self._lock:
            self._unseen_end = (cur.get("gen"), self.mono(), None if self._journal is None else self._journal.epoch)

    def _unseen_end_over(self, cur: dict) -> bool:
        """``cur`` is ending and the relay never welcomed it (its end has not gone out), since longer than ``unseen_end_s`` or
        since before the last reset (a new journal epoch): it is given up (#367). The time counts from the unpair, or for an
        end this process did not start (written ending at the handover, a restart) from when it is first seen here."""
        if not cur.get("ending") or self.outbox.get("welcomed"):
            return False
        with self._lock:
            mark = self._unseen_end
            if mark is None or mark[0] != cur.get("gen"):
                self._mark_unseen_end(cur)
                return False
        epoch = None if self._journal is None else self._journal.epoch
        return self.mono() - mark[1] >= self.unseen_end_s or (epoch is not None and mark[2] is not None and epoch > mark[2])

    def _give_up_unseen_end(self) -> bool:
        """The link loop: an end the relay never saw that is over (``_unseen_end_over``) is dropped here as before #367, so a
        network that never lets the socket through does not hold the clock. Never waits for a pairing in progress."""
        if not self._pair_lock.acquire(blocking=False):
            return False
        try:
            cur = self.link()
            if cur is None or not self._unseen_end_over(cur):
                return False
            log.warning("ho relay: the end of a link the relay never saw did not go out, dropped here (field %s)", self.field)
            self._finish("unpaired-local")
            return True
        finally:
            self._pair_lock.release()

    def _ends_unseen(self, cur: dict) -> bool:
        """A link the relay has not welcomed yet is ended there all the same (written as ending, the end goes out on its next
        connection) when it came by an offer: the host holds it from the accept on and would wait for a Pi until it expires
        (#367). A link by a code is dropped here as before, and so is one whose base can never be reached."""
        return bool(self.outbox.get("offered")) and self.outbox.made_for(cur["link_id"]) and self._ws_url(cur) is not None

    def forget(self) -> None:
        """Drop the link without telling the relay (it dies by retention): for a link that can never be ended."""
        with self._pair_lock:
            self._finish("forgotten")

    # ---- status -------------------------------------------------------------------------------------------------
    def status(self) -> dict:
        rec = self.link()
        if rec is not None and self._started and self._thread is None:
            self._ensure_thread()             # a link that came by a restore of the secrets
        with self._lock:
            st = dict(self._st)
        if rec is None:
            state = "ended" if st.get("ended") else "unpaired"
        elif rec.get("ending"):
            state = "ending"
        elif st["conn"] == "wrong_link":
            state = "wrong_link"
        else:
            state = st["conn"] if st["conn"] in ("connecting", "online", "offline") else "connecting"
        peer_offline = (state == "online" and st["peer"] is False and st["peer_since"] is not None
                        and time.monotonic() - st["peer_since"] >= PEER_OFFLINE_S)
        rtt = st["rtt_ms"]
        entries = [{"id": e["id"], "type": e["type"], "period": e["body"].get("period"), "gs": e["body"].get("gs"),
                    "epoch": e["epoch"], "seq": e["seq"], "state": e["state"], "code": e["code"],
                    "label": STATE_LABELS.get(e["state"], e["state"])} for e in self.outbox.entries()]
        board = None if self._journal is None else self._journal.on_board()
        lost, refused = (self.outbox.lost(board), self.outbox.refused(board)) if rec is not None else (0, 0)
        return {"paired": rec is not None, "state": state, "link": rec["link_id"][:4] if rec else None,
                "since": st["since"], "peer": st["peer"], "peer_offline": peer_offline, "mode": st["mode"],
                "error": st["error"], "retry_in_s": st["retry_in_s"], "ended": st["ended"],
                "clock_sync": None if rtt is None else ("weak" if rtt > WEAK_SYNC_RTT_MS else "ok"),
                "rtt_ms": rtt, "anchor_rev": st["anchor_rev"], "apart": self.apart(),
                "pending": sum(1 for e in entries if e["state"] in ("queued", "held")), "lost": lost, "refused": refused,
                "entries": entries}
