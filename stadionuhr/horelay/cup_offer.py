"""A Celtics Cup game connects to its scoresheet when the operator says so (issue #394 AC15 to AC18, #549 AC1 and AC2;
tk-relay-protocol 9.12, hockey-online #2072).

"Mit Spielbericht verbinden" on the panel names a game (``connect``); the clock offers that fixture (``POST /api/tk/v1/offers`` with
``cup``) while its game is on the board, polls the offer every ``POLL_S`` and takes the link the scoresheet made
(``HoRelay.adopt_link``, the tail of a code pairing). Putting a cup game on the board offers nothing by itself (#549 AC1, owner
2026-12-26) unless the tournament switch is on (``connect_all``, #607); the code stays one tap away.

* **What is offered.** Only the fixture the operator chose (``connect``), of U13, U15 or U20, and only while it is the one on the
  board (``load``, from stadionuhr/api_cup.py): a scoresheet never gets the entries of another game. A game chosen ahead (the next
  one, while its predecessor is still on the board) waits and is offered once it comes to the board, also after "Neues Spiel" or
  other games in between; the choice stays until another ``connect`` replaces it or ``connect(None)`` clears it (owner 2026-12-26:
  a pick waits until its game is on the board), and is kept across a restart. With the tournament switch on (``connect_all``, #607,
  owner 2026-12-27: one clock at the cup, one "verbinden" per tournament) every game of U13, U15 or U20 on the board counts as
  chosen: a load offers it as if ``connect`` had been tapped for it, with every rule below; off, only a ``connect`` choice counts
  again. The app keeps the switch (cup.json) and tells it at its start, before ``start``. U11 is time
  only: nothing is offered or sent for it (also when a caller passed one). Only while the device is enrolled, the field is free (a
  link by code holds it: nothing; a parked one is no hold), ``allowed`` gives no reason against it (a test game, Eisdisco, more
  than one field), and the clock holds no link for the fixture: a post would end that link (9.12.1).
* **Polling.** Every ``POLL_S`` (10 s) while the offer is open: an offer counts only while it is polled (the 60 second rule). A
  link comes once: its id is stored here first, then the relay writes its record. ``accepted`` without a link: poll on.
  ``expired``, ``withdrawn``, 404 and 409 ``offer-gone`` (a collect whose answer was lost): post again.
* **When it offers again.** After the link of the loaded fixture ended by its host or the relay forgot it (``ended-host``, 4404,
  4401), unless the last mode was ``final``. Not after an end by the relay (a daily budget, 4029), not after "Stadionuhr trennen"
  on the clock (a new ``connect`` of it offers it again), not for a fixture the server refused (409), and never for a fixture whose
  scoresheet was signed on this clock: that one only once the public copy of the tournament, read after the signing, shows it planned
  again (a test run thrown away, hockey-online #2073; ``planned_again``) or the operator reset the game on the clock (``forget``). At most one automatic post every ``REPEAT_GAP_S`` and ``REPEATS_MAX`` for one
  fixture in ``REPEATS_WINDOW_S``; the backoff of 4.8 after an error; ``Retry-After`` after a 429; ``OFF_S`` (10 minutes) after
  400 (an older Worker: said once in the log, the panel shows it), 404 ``offers-off`` and ``device-quota``.
* **Another game.** A load of another fixture, a reset, a new game, a mode: what belongs to the earlier fixture ends first, no
  earlier than ``GRACE_S`` after the change (the reset of a load followed by the same fixture again keeps everything): an open
  offer with ``DELETE`` (kept on the card until 204 or 404, delivered later when offline, before anything else is offered), a link
  by the relay's ``unpair`` once its entries without a final answer went out, at most ``DRAIN_S`` after the change. A link made
  for the fixture loaded now is never ended. Then the new fixture is offered: a new link is a new room, nothing of the earlier
  game goes on it (the relay's journal mark).
* **Restart.** The offer id, the withdraws that wait, the link id, the signed fixtures and the operator's choice are in ``path``
  (``cup-offer.json``, written whole or not at all). With the fixture loaded again (the game standing on the board, "Spiel fortsetzen") the stored
  offer is polled first and posted again only when the answer says so; without it the offer is withdrawn (``start``).
* **Never in the way.** ``load`` writes the card and wakes the worker; it never touches the network. All requests run on one
  daemon thread (``start``), at most ``RATE_MAX`` in any 60 s (the server's limit is 20 per address, shared with the league
  calls). Logs carry a code and never a token, an offer id or a link id.

``status()``: ``{"fixture", "phase", "note", "wanted"}``; ``fixture`` the game on the board, ``wanted`` the one chosen (None for none).
``phase``: ``none`` (no cup game of U13, U15 or U20 loaded), ``idle`` (the game on the board is not chosen: nothing is offered), ``connected``,
``code`` (a link by code holds the field), ``offered`` (waiting for the scoresheet), ``connecting`` (about to offer, the earlier
game's link or withdraw first, a backoff), ``off`` (it will not offer now; ``note`` says why: ``not_enrolled``, ``revoked``,
``old_server``, ``offers_off``, ``quota``, ``refused``, ``final``, ``stopped``, ``budget``, ``test``, ``disco``, ``fields``).
``note`` ``offline``: the last request did not get through.

**Calls of the console (AC21, tk-relay-protocol 9.13, hockey-online #2084).** "Spiel starten" in the tournament console calls
this clock. While ``calls_active`` (the cup tile is on) and enrolled, the worker reads ``GET /api/tk/v1/devices/self/cup-calls``
(OfferClient ``cup_calls``) every ``pollS`` of the answer (15 s around the cup, 300 s before, 3600 s otherwise); after 503, no
answer or an answer read as no calls, after that ``pollS`` but at least ``CALL_POLL_S``; 404 (offers off, a Worker older than
#2084, production today) means no calls and no read for ``CALL_OFF_S``, logged once; 401 stops until the token changes. The old
league route ``/devices/self/calls`` is not touched here. ``call()`` is the newest call of this tournament not answered here,
until its ``expiresAt`` (counted from ``serverNow``, never the clock's own time), at most ``CALL_SHOW_S`` after its first read,
whatever the poll interval (300 s before the cup) and whether the reads in between get through; a good read without it ends it.
``answer_call`` ("Nein") and ``calls_loaded`` (the game of the call came to the board, by any load, also when
it was already there) answer it: the answer goes to the console on the worker (``answer_cup_call``), again with the backoff of
4.8 until the call expires, and the call is not asked again whatever the network does (memory). A call
changes nothing by itself: no board, no clock, no horn; the panel asks, and its "Laden" is the normal cup load.
"""
from __future__ import annotations

import collections
import contextlib
import hashlib
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..durable import atomic_write_bytes
from . import protocol as p
from .offer_client import CUP_KEY_RE, OFFER_ID_RE, OfferClient, OfferError

log = logging.getLogger(__name__)

CONNECTS = ("u13", "u15", "u20")      # the divisions whose scoresheets connect (9.12.1); U11 is time only
POLL_S = 10.0                         # 9.12.3: every 10 s, nothing faster
REPEAT_GAP_S = 10.0                   # at most one automatic post every 10 s
REPEATS_MAX, REPEATS_WINDOW_S = 5, 600.0    # and five for one fixture in 10 minutes
OFF_S = 600.0                         # after 400 (older Worker), offers-off, device-quota
RATE_RETRY_S = 60.0                   # a 429 without Retry-After
RATE_MAX, RATE_WINDOW_S = 14, 60.0    # this module's requests in any 60 s (the server's limit: 20 per address, shared)
GRACE_S = 1.0                         # a change of game this old ends what belongs to the earlier fixture (never during a load)
DRAIN_S = 8.0                         # the earlier link waits at most this long (from the change) for its entries
TICK_S = 0.5                          # the worker's step
WAITING = frozenset({"queued", "held", "stored", "waiting"})   # outbox states without a final answer
REOFFER = frozenset({"ended-host", "gone", "bad-token"})       # the host ended it, or the relay does not know it (4404, 4401)
BUDGET = frozenset({"ended-relay", "budget"})                  # the relay ended it: a new link would spend more
MAX_DELETES = 16
CALL_POLL_S = 60.0                    # 9.13.3: the console's calls again after this without a good pollS (503, no answer: at least)
CALL_OFF_S = 600.0                    # 9.13.3: 404 (offers off, a Worker older than #2084): again after this
CALL_SHOW_S = 900.0                   # a call is shown at most this long after it was read (it counts 15 minutes, expiresAt)
_LINK_ID = re.compile(r"[A-Za-z0-9_-]{22}")


@dataclass(frozen=True)
class Fixture:
    club: str
    slug: str
    fixture_id: str
    division: str

    @property
    def key(self) -> str:
        return f"{self.club}/{self.slug}/{self.fixture_id}"

    def valid(self) -> bool:
        return all(isinstance(v, str) and CUP_KEY_RE.fullmatch(v) for v in (self.club, self.slug, self.fixture_id))


def fixture_uuid(club: str, slug: str, fixture_id: str) -> str:
    """The id hockey-online gives a fixture (9.12.2): ``cup-`` and the first 12 bytes of SHA-256 of
    ``hockeyonline-tk-cup-v1:<club>/<slug>/<fixtureId>``, version 8, variant bits, as a lower case UUID."""
    h = hashlib.sha256(f"hockeyonline-tk-cup-v1:{club}/{slug}/{fixture_id}".encode()).digest()
    b = bytearray(b"cup-" + h[:12])
    b[6] = (b[6] & 0x0F) | 0x80
    b[8] = (b[8] & 0x3F) | 0x80
    x = b.hex()
    return f"{x[:8]}-{x[8:12]}-{x[12:16]}-{x[16:20]}-{x[20:]}"


def _fixture_of(d: object) -> Fixture | None:
    if not isinstance(d, dict):
        return None
    f = Fixture(*(d.get(k) for k in ("club", "slug", "fixture_id", "division")))
    return f if f.valid() and isinstance(f.division, str) and CUP_KEY_RE.fullmatch(f.division) else None


def _as_dict(f: Fixture) -> dict:
    return {"club": f.club, "slug": f.slug, "fixture_id": f.fixture_id, "division": f.division}


class CupOffers:
    def __init__(self, device, relay, *, path: Path | None = None, client: OfferClient | None = None,
                 allowed: Callable[[], str | None] = lambda: None,
                 planned_again: Callable[[str, float], bool] = lambda fixture_id, since: False,
                 on_change: Callable[[], None] | None = None, wall: Callable[[], float] = time.time,
                 mono: Callable[[], float] = time.monotonic, tick_s: float = TICK_S,
                 calls_for: tuple[str, str] | None = None, calls_active: Callable[[], bool] = lambda: False):
        """``allowed``: a reason not to offer now (``test``, ``disco``, ``fields``), None when it may. ``planned_again(fixture_id,
        since)``: the public copy, read after the wall time ``since``, shows the fixture planned again. ``on_change``: the status
        changed (the caller pushes the state); never under this module's lock. ``calls_for``: (club, slug) whose console calls
        are read (AC21), None for none; ``calls_active``: they are read now (the cup's days)."""
        self.device, self.relay = device, relay
        self.client = client or OfferClient(device)
        self.path, self._allowed, self._planned_again, self._on_change = path, allowed, planned_again, on_change
        self.wall, self.mono, self.tick_s = wall, mono, tick_s
        self._mu = threading.Lock()            # the fields below; a leaf: nothing is asked for under it
        self._act = threading.Lock()           # one step at a time
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._on_board: Fixture | None = None     # the game on the board (only one that connects), ``load``
        self._wanted: Fixture | None = None    # the game the operator chose (``connect``, kept until the next one), None for none
        self._all = False                      # the tournament switch (#607): every game on the board counts as chosen
        self._fixture: Fixture | None = None   # the one this module works for: ``_wanted`` while it is the game on the board
        self._changed_at = float("-inf")       # mono of the last change of ``_fixture``
        self._offer: dict | None = None        # {id, fixture: Fixture}
        self._accepted = False
        self._deletes: list[str] = []          # offer ids whose DELETE waits
        self._link: dict | None = None         # {link_id, fixture: Fixture, mode}
        self._final: dict[str, float] = {}     # fixture key -> wall time its scoresheet was seen final
        self._stopped: str | None = None       # fixture key the operator unpaired ("Trennen") or the relay ended
        self._stop_note = "stopped"
        self._refused: dict[str, str] = {}     # fixture key -> 409 code: not posted again (this process)
        self._ending: str | None = None        # link id this module is ending
        self._posts: dict[str, collections.deque] = {}
        self._hits: collections.deque = collections.deque()
        self._hold = 0.0                       # no offer request before this mono (backoff, quota, offers off, older server)
        self._rate_hold = 0.0                  # no request at all before this mono: a 429 of the address limiter (shared)
        self._hold_note: str | None = None
        self._next_poll = 0.0
        self._fails = 0
        self._offline = False
        self._old_said = False
        self._revoked: str | None = None       # hash of the token hockey-online answered 401 for
        self._calls_for, self._calls_active = calls_for, calls_active
        self._loading = 0                      # loads under way (loading): no change of game counts meanwhile
        self._call_rows: list[dict] = []       # the console's calls of the last good read, newest first, with ``until`` (mono)
        self._call_answers: dict[str, list] = {}   # call id -> [answer, next try (mono), tries, until (mono)]: to be sent
        self._call_done: dict[str, float] = {}     # call id -> until: answered here, never asked again (memory, 9.13.4)
        self._calls_next = 0.0
        self._calls_poll = CALL_POLL_S         # pollS of the last good answer
        self._calls_revoked: str | None = None     # hash of the token the cup calls answered 401 for
        self._calls_said: set[str] = set()     # what was logged once: "off", "none"
        self._board: Callable[[], object] = lambda: ()
        self._load()

    # ---- the card ------------------------------------------------------------------------------------------------------
    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log.warning("cup offer: record unreadable (%s)", type(e).__name__)
            return
        if not isinstance(d, dict):
            return
        o = d.get("offer")
        if isinstance(o, dict) and isinstance(o.get("id"), str) and OFFER_ID_RE.fullmatch(o["id"]) and _fixture_of(o.get("fixture")):
            self._offer = {"id": o["id"], "fixture": _fixture_of(o["fixture"])}
        dels = d.get("deletes")
        self._deletes = [x for x in dels if isinstance(x, str) and OFFER_ID_RE.fullmatch(x)][:MAX_DELETES] \
            if isinstance(dels, list) else []
        ln = d.get("link")
        cur = self.relay.link()
        if (isinstance(ln, dict) and isinstance(ln.get("link_id"), str) and _LINK_ID.fullmatch(ln["link_id"])
                and _fixture_of(ln.get("fixture")) and cur is not None and cur.get("link_id") == ln["link_id"]):
            self._link = {"link_id": ln["link_id"], "fixture": _fixture_of(ln["fixture"]),
                          "mode": ln.get("mode") if isinstance(ln.get("mode"), str) else None}
            if cur.get("ending"):
                self._ending = ln["link_id"]
        fin = d.get("final")
        if isinstance(fin, dict):
            self._final = {k: float(v) for k, v in fin.items() if isinstance(k, str) and len(k) <= 130
                           and isinstance(v, (int, float)) and not isinstance(v, bool)}
        self._wanted = _fixture_of(d.get("wanted"))
        if isinstance(d.get("stopped"), str) and len(d["stopped"]) <= 130:
            self._stopped = d["stopped"]
            self._stop_note = "budget" if d.get("stop_note") == "budget" else "stopped"

    def _save(self) -> None:
        """Under ``_mu``. The whole record or nothing; a card that refuses keeps what this process holds."""
        if self.path is None:
            return
        rec = {"v": 1, "deletes": list(self._deletes), "final": dict(self._final)}
        if self._offer is not None:
            rec["offer"] = {"id": self._offer["id"], "fixture": _as_dict(self._offer["fixture"])}
        if self._link is not None:
            rec["link"] = {"link_id": self._link["link_id"], "fixture": _as_dict(self._link["fixture"]),
                           "mode": self._link.get("mode")}
        if self._stopped is not None:
            rec["stopped"], rec["stop_note"] = self._stopped, self._stop_note
        if self._wanted is not None:
            rec["wanted"] = _as_dict(self._wanted)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(self.path, json.dumps(rec).encode("utf-8"))
        except OSError as e:
            log.error("cup offer: record not saved (%s)", type(e).__name__)

    # ---- what the app tells ---------------------------------------------------------------------------------------------
    @staticmethod
    def _connects(fixture: Fixture | None) -> Fixture | None:
        return fixture if fixture is not None and fixture.division in CONNECTS and fixture.valid() else None

    def _aim(self) -> None:
        """Under ``_mu``: the fixture to work for follows the board and the choice (or the tournament switch, #607)."""
        if self._all:
            target = self._on_board
        else:
            target = self._wanted if self._wanted is not None and self._wanted == self._on_board else None
        if target != self._fixture:
            self._fixture, self._changed_at = target, self.mono()

    def load(self, fixture: Fixture | None) -> None:
        """The fixture whose game is on the board now (None: another game, a reset, a U11 slot). Offers nothing by itself (#549
        AC1): only a game the operator chose (``connect``), or any with the tournament switch on (#607). No network; may be called under the board lock (this module's lock is a
        leaf)."""
        fixture = self._connects(fixture)
        with self._mu:
            self._on_board = fixture
            self._aim()
        self._wake.set()

    def connect(self, fixture: Fixture | None) -> bool:
        """"Mit Spielbericht verbinden" (#549 AC2): the operator chose ``fixture``; None takes the choice back (an open offer is
        withdrawn, a link of it ends as at a change of game). Offered by the worker while it is the game on the board; the choice
        stays until the next ``connect`` (other games, "Neues Spiel" and a restart in between keep it). A fixture unpaired on the
        clock may be offered again. False for one that never connects (U11, not a fixture). No network."""
        if fixture is not None and self._connects(fixture) is None:
            return False
        with self._mu:
            self._wanted = fixture
            if fixture is not None and self._stopped == fixture.key:
                self._stopped = None
            self._aim()
            self._save()
        self._wake.set()
        return True

    def connect_all(self, on: bool) -> None:
        """The tournament switch (#607): on, every game of U13, U15 or U20 on the board is offered as if it were chosen by ``connect``;
        off, only the choice counts again (an offer of the game on the board that is not chosen is withdrawn, its link ends, as at
        ``connect(None)``). The app keeps it (cup.json, off while the cup tile is off) and tells it again at every start. No network;
        the same value again changes nothing."""
        with self._mu:
            self._all = bool(on)
            self._aim()
        self._wake.set()

    def forget(self, fixtures) -> None:
        """These games were reset on the clock (#549 AC7, a test run thrown away, "as never played"): a scoresheet signed for them or
        unpaired here no longer keeps them from being offered, and a pick of one of them goes (nothing is offered that was not chosen).
        No network."""
        keys = {f.key for f in fixtures}
        with self._mu:
            self._final = {k: v for k, v in self._final.items() if k not in keys}
            if self._stopped in keys:
                self._stopped = None
            if self._wanted is not None and self._wanted.key in keys:
                self._wanted = None
                self._aim()
            self._save()
        self._wake.set()

    @contextlib.contextmanager
    def loading(self):
        """A load of a game is under way: its reset (``load(None)``) and the game written again are one change, however long the
        card takes. Nothing of the fixture before is withdrawn or ended while it runs; afterwards the fixture then on the board
        counts (the same one: nothing happens)."""
        with self._mu:
            self._loading += 1
        try:
            yield
        finally:
            with self._mu:
                self._loading -= 1
            self._wake.set()

    def loaded(self) -> bool:
        """A fixture that connects is loaded: the league offers stay quiet (a post of theirs would withdraw this one)."""
        return self._on_board is not None

    def on_code_link(self) -> None:
        """A code pairing went through: the open offer goes at the next step."""
        self._wake.set()

    # ---- status (no network) --------------------------------------------------------------------------------------------
    def status(self) -> dict:
        with self._mu:
            fx, board, wanted = self._fixture, self._on_board, self._wanted
            chosen = wanted.fixture_id if wanted is not None else None
            if board is None:
                return {"fixture": None, "phase": "none", "note": None, "wanted": chosen}
            cur = self.relay.link()
            if fx is None:
                ours = self._link is not None and cur is not None and cur.get("link_id") == self._link["link_id"]
                code = cur is not None and not ours and not cur.get("ending") and self.relay.occupied
                return {"fixture": board.fixture_id, "phase": "code" if code else "idle", "note": None, "wanted": chosen}
            ours = (self._link is not None and cur is not None and cur.get("link_id") == self._link["link_id"]
                    and not cur.get("ending"))
            note = self._note(fx)
            if ours and self._link["fixture"] == fx:
                phase, note = "connected", None
            elif cur is not None and not ours and not cur.get("ending") and self.relay.occupied:
                phase, note = "code", None
            elif self._offer is not None and self._offer["fixture"] == fx:
                phase = "offered"
            elif note in (None, "offline"):
                phase = "connecting"
            else:
                phase = "off"
            return {"fixture": fx.fixture_id, "phase": phase, "note": note, "wanted": chosen}

    def _note(self, fx: Fixture) -> str | None:
        """Under ``_mu``: why the loaded fixture is not offered now, or ``offline``, or None."""
        if not self.device.enrolled:
            return "not_enrolled"
        if self._revoked is not None and self._revoked == self._token_hash():
            return "revoked"
        reason = self._reason()
        if reason is not None:
            return reason
        if fx.key in self._refused:
            return "refused"
        if fx.key in self._final:
            return "final"
        if self._stopped == fx.key:
            return self._stop_note
        if self._hold_note is not None and self.mono() < self._hold:
            return self._hold_note
        return "offline" if self._offline else None

    def _reason(self) -> str | None:
        try:
            r = self._allowed()
        except Exception:        # noqa: BLE001 - a failing predicate counts as a reason
            return "test"
        return r if isinstance(r, str) and r else None

    def _token_hash(self) -> str | None:
        cred = self.device.credentials()
        return hashlib.sha256(cred[1].encode()).hexdigest() if cred else None

    def _changed(self) -> None:
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:    # noqa: BLE001 - a push of the state never breaks an offer
                log.warning("cup offer: state push failed")

    # ---- the worker -----------------------------------------------------------------------------------------------------
    def start(self, *, thread: bool = True) -> None:
        """After the app restored the game on the board: an offer of a fixture that is not loaded is withdrawn. Then the worker."""
        with self._mu:
            self._aim()
            if self._offer is not None and self._offer["fixture"] != self._fixture:
                self._withdraw()
                self._save()
        if thread and (self._thread is None or not self._thread.is_alive()):
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="ho-cup-offer", daemon=True)
            self._thread.start()

    def close(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception:    # noqa: BLE001 - the worker never dies
                log.exception("cup offer: step failed")
            self._wake.wait(self.tick_s)
            self._wake.clear()

    def step(self) -> None:
        with self._act:
            before = (self.status(), self.call())
            self._step()
            self._calls_step()
            after = (self.status(), self.call())
        if after != before:
            self._changed()

    def _withdraw(self) -> None:
        """Under ``_mu``: the open offer goes to the withdraws that wait."""
        if self._offer is not None:
            if self._offer["id"] not in self._deletes:
                self._deletes = (self._deletes + [self._offer["id"]])[-MAX_DELETES:]
            self._offer, self._accepted = None, False

    def _step(self) -> None:
        now = self.mono()
        self._watch_link()
        if self._deliver(now):
            return
        with self._mu:
            fx, settled = self._fixture, now - self._changed_at >= GRACE_S and not self._loading
            offer, link = self._offer, self._link
        cur = self.relay.link()
        if offer is not None and offer["fixture"] != fx:
            if settled:
                with self._mu:
                    self._withdraw()
                    self._save()
                self._deliver(now)
            return
        if link is not None and cur is not None and cur.get("link_id") == link["link_id"] and link["fixture"] != fx:
            if settled and not cur.get("ending") and self._drained(now):
                log.info("cup offer: another game, the link of the game before ends")
                with self._mu:
                    self._ending = link["link_id"]
                try:
                    self.relay.unpair(0.0)
                except Exception as e:   # noqa: BLE001 - the card refused: the next step tries again
                    log.error("cup offer: the end of the link was not started (%s)", type(e).__name__)
            return
        if cur is not None and cur.get("ending"):
            return                                   # whatever ends there, ends first
        if fx is None:
            return
        if link is not None and link["fixture"] == fx:
            return                                   # connected: never offered while it holds the link
        if cur is not None and self.relay.occupied:  # a link by code holds the field
            if offer is not None:
                log.info("cup offer: paired by a code, the open offer is withdrawn")
                with self._mu:
                    self._withdraw()
                    self._save()
                self._deliver(now)
            return
        if offer is not None:
            if self._reason() is not None:           # a test game began, Eisdisco, more fields: not offered now
                with self._mu:
                    self._withdraw()
                    self._save()
                return
            if now >= self._next_poll and now >= self._hold:
                self._poll(offer, fx)
            return
        self._maybe_post(fx, now)

    def _drained(self, now: float) -> bool:
        """The earlier link's entries without a final answer went out, or ``DRAIN_S`` since the change are over."""
        if now - self._changed_at >= DRAIN_S:
            return True
        try:
            return not any(e.get("state") in WAITING for e in self.relay.outbox.entries())
        except Exception:        # noqa: BLE001 - an outbox that cannot be read: the bound decides
            return False

    def _watch_link(self) -> None:
        """The mode of this module's link, and its end."""
        with self._mu:
            link = self._link
        if link is None:
            return
        cur = self.relay.link()
        if cur is not None and cur.get("link_id") == link["link_id"]:
            mode = self.relay.outbox.get("host_mode")
            if mode != link.get("mode") or (mode == "final" and link["fixture"].key not in self._final):
                with self._mu:
                    link["mode"] = mode
                    if mode == "final":
                        self._final[link["fixture"].key] = self.wall()
                    self._save()
            return
        end = (self.relay.last_end() or {}) if cur is None else {}
        reason = end.get("reason")
        with self._mu:
            self._link = None
            key = link["fixture"].key
            if self._ending == link["link_id"]:
                self._ending = None
            elif link.get("mode") == "final":
                self._final[key] = self.wall()
            elif reason in REOFFER:
                log.info("cup offer: the scoresheet ended the link (%s), the game is offered again", reason)
            elif cur is None:
                self._stopped, self._stop_note = key, "budget" if reason in BUDGET else "stopped"
                log.info("cup offer: the link ended (%s), not offered again by itself", reason or "unknown")
            self._save()

    # ---- requests -------------------------------------------------------------------------------------------------------
    def _may(self, now: float, *, offers: bool = True) -> bool:
        """One more request now, inside RATE_MAX per RATE_WINDOW_S. ``offers``: also the offers' own hold (a quota or offers off
        never stops the console's calls)."""
        while self._hits and self._hits[0] <= now - RATE_WINDOW_S:
            self._hits.popleft()
        if (offers and now < self._hold) or now < self._rate_hold or len(self._hits) >= RATE_MAX:
            return False
        self._hits.append(now)
        return True

    def _failed(self, e: OfferError, now: float) -> None:
        """Network and server failures: the backoff of 4.8; a 429 its Retry-After."""
        if e.code == "rate_limited":
            self._rate_hold = now + min(max(e.retry_after or RATE_RETRY_S, 1.0), 3600.0)
            return
        if e.code in ("unreachable", "no_answer"):
            self._offline = True
        self._hold = now + p.BACKOFF_S[min(self._fails, len(p.BACKOFF_S) - 1)]
        self._hold_note = None
        self._fails += 1

    def _ok(self) -> None:
        self._fails, self._offline = 0, False

    def _deliver(self, now: float) -> bool:
        """The withdraws that wait go first. True while one is left (nothing else is sent then)."""
        while True:
            with self._mu:
                oid = self._deletes[0] if self._deletes else None
            if oid is None:
                return False
            if self.device.credentials() is None:   # not enrolled any more: there is nothing it could withdraw
                with self._mu:
                    self._deletes.clear()
                    self._save()
                return False
            if not self._may(now):
                return True
            try:
                self.client.delete(oid)
            except OfferError as e:
                if e.code == "offers_off":          # switched off since the post: said, and again in 10 minutes
                    log.info("cup offer: offers are off, the withdraw waits")
                    with self._mu:
                        self._hold, self._hold_note = now + OFF_S, "offers_off"
                    return True
                if e.code not in ("device_revoked", "not_enrolled", "bad_id"):
                    log.info("cup offer: withdraw not delivered (%s), again later", e.code)
                    self._failed(e, now)
                    return True
            self._ok()
            with self._mu:
                if oid in self._deletes:
                    self._deletes.remove(oid)
                self._save()

    def _maybe_post(self, fx: Fixture, now: float) -> None:
        with self._mu:
            if fx.key in self._final and self._planned_again_now(fx):
                del self._final[fx.key]
                self._save()
            note = self._note(fx)
        if note not in (None, "offline") or now < self._hold:
            return
        q = self._posts.setdefault(fx.key, collections.deque())
        while q and q[0] <= now - REPEATS_WINDOW_S:
            q.popleft()
        if len(q) >= REPEATS_MAX or (q and now - q[-1] < REPEAT_GAP_S):
            return
        if not self._may(now):
            return
        q.append(now)
        try:
            ans = self.client.post_cup(fx.club, fx.slug, fx.fixture_id)
        except OfferError as e:
            self._post_failed(e, fx, now)
            return
        self._ok()
        with self._mu:
            if ans["gameUuid"] != fixture_uuid(fx.club, fx.slug, fx.fixture_id):
                log.warning("cup offer: the answer names another game, the offer is withdrawn")
                self._deletes = (self._deletes + [ans["offerId"]])[-MAX_DELETES:]
                self._hold, self._hold_note = now + OFF_S, "refused"
            elif self._fixture != fx:                 # another game came while the post was on its way
                self._deletes = (self._deletes + [ans["offerId"]])[-MAX_DELETES:]
            else:
                self._offer, self._accepted, self._next_poll = {"id": ans["offerId"], "fixture": fx}, False, now + POLL_S
                log.info("cup offer posted (%s)", fx.division)
            self._save()

    def _planned_again_now(self, fx: Fixture) -> bool:
        try:
            return bool(self._planned_again(fx.fixture_id, self._final[fx.key]))
        except Exception:        # noqa: BLE001 - a copy that cannot be read says nothing
            return False

    def _post_failed(self, e: OfferError, fx: Fixture, now: float) -> None:
        with self._mu:
            if e.code == "old_server":
                if not self._old_said:
                    log.warning("cup offer: hockey-online is older than the fixture offers (#2072), the code is used")
                    self._old_said = True
                self._ok()
                self._hold, self._hold_note = now + OFF_S, "old_server"
            elif e.code == "offers_off":
                self._ok()
                self._hold, self._hold_note = now + OFF_S, "offers_off"
            elif e.code == "device_quota":
                self._ok()
                self._hold, self._hold_note = now + max(OFF_S, min(e.retry_after or 0.0, 86400.0)), "quota"
            elif e.code == "device_revoked":
                self._ok()
                self._revoked = self._token_hash()
            elif e.code in ("unknown_fixture", "division_excluded", "bad_fixture"):
                self._ok()
                self._refused[fx.key] = e.code
            else:
                self._failed(e, now)
        log.info("cup offer: not posted (%s)", e.code)

    def _poll(self, offer: dict, fx: Fixture) -> None:
        now = self.mono()
        if not self._may(now):
            return
        self._next_poll = now + POLL_S
        try:
            ans = self.client.get(offer["id"])
        except OfferError as e:
            with self._mu:
                if e.code == "gone":                 # 404, or 409 offer-gone: post again (which ends a lost link)
                    self._ok()
                    self._offer, self._accepted = None, False
                    self._save()
                elif e.code == "device_revoked":
                    self._ok()
                    self._offer, self._revoked = None, self._token_hash()
                    self._save()
                elif e.code == "offers_off":
                    self._ok()
                    self._offer, self._hold, self._hold_note = None, now + OFF_S, "offers_off"
                    self._save()
                else:
                    self._failed(e, now)
            log.info("cup offer: poll (%s)", e.code)
            return
        self._ok()
        state = ans["state"]
        if state == "open":
            return
        if state == "accepted":
            if ans["link"] is not None:
                self._collect(ans["link"], offer, fx)
            else:
                self._accepted = True
            return
        log.info("cup offer ended (%s)", state)    # expired, withdrawn (declined and taken do not occur): post again
        with self._mu:
            if self._offer is not None and self._offer["id"] == offer["id"]:
                self._offer, self._accepted = None, False
                self._save()

    def _collect(self, link: object, offer: dict, fx: Fixture) -> None:
        """The one collect: its link id is stored first, then the relay writes its record. ``still`` (asked under the board
        lock) is False when another game came meanwhile: the relay writes the link as ending and ends it for its host too."""
        lid = link.get("linkId") if isinstance(link, dict) else None
        if not isinstance(lid, str) or not _LINK_ID.fullmatch(lid):
            log.warning("cup offer: unexpected link in the collect")
            with self._mu:
                self._offer = None
                self._save()
            return
        with self._mu:
            self._link = {"link_id": lid, "fixture": fx, "mode": None}
            self._offer, self._accepted = None, False
            self._save()
        decided: list[bool] = []

        def still() -> bool:
            with self._mu:
                ok = self._fixture == fx and self._reason() is None
                if not ok:
                    self._ending = lid
            decided.append(ok)
            return ok

        cred = self.device.credentials()
        base = cred[0] if cred else None
        try:
            self.relay.adopt_link(link, base, still=still)
        except Exception as e:   # noqa: BLE001 - paired by a code meanwhile, a bad answer, the card: it ends at the relay
            log.info("cup offer: link not taken (%s)", getattr(e, "code", type(e).__name__))
            try:
                self.relay.end_stray(link, base)
            except Exception as e2:   # noqa: BLE001
                log.warning("cup offer: link not taken not ended (%s)", type(e2).__name__)
            with self._mu:
                if self._link is not None and self._link["link_id"] == lid:
                    self._link = None
                if self._ending == lid:
                    self._ending = None
                self._save()
            return
        log.info("cup offer collected, link handed to the relay" if decided[:1] != [False] else
                 "cup offer: the link came for a game that is over, the relay ends it")

    # ---- calls of the console (AC21) ------------------------------------------------------------------------------------
    def call(self) -> dict | None:
        """The call to ask about now (9.13.4: the first open one, newest first): ``{id, fixture_id, division, no, home, away}``,
        or None. No network."""
        if self._calls_for is None:
            return None
        with self._mu:
            now = self.mono()
            for c in self._call_rows:           # until its expiresAt, independent of the poll interval (staging 2026-12-22)
                if c["id"] in self._call_done or now >= c["until"]:
                    continue
                return {k: c[k] for k in ("id", "fixture_id", "division", "no", "home", "away")}
        return None

    def answer_call(self, call_id: str, answer: str = "declined") -> bool:
        """"Nein" (or the load of its game): not asked again, the answer goes to the console until the call expires. False for
        a call that is not open here."""
        with self._mu:
            row = next((c for c in self._call_rows if c["id"] == call_id), None)
            if row is None or call_id in self._call_done:
                return False
            self._call_done[call_id] = row["until"]
            self._call_answers[call_id] = [answer, 0.0, 0, row["until"]]
        self._wake.set()
        return True

    def board_from(self, fixture_ids: Callable[[], object]) -> None:
        """Where the fixtures of the game on the board are read: a call for one of them is answered ``loaded`` without asking
        (9.13.4; it was loaded by hand before the console called)."""
        self._board = fixture_ids

    def calls_loaded(self, fixture_ids) -> None:
        """The game of these fixtures came to the board: a call for one of them is answered ``loaded``."""
        ids = set(fixture_ids)
        with self._mu:
            hit = [c["id"] for c in self._call_rows if c["fixture_id"] in ids and c["id"] not in self._call_done]
        for cid in hit:
            self.answer_call(cid, "loaded")

    def _say_once(self, what: str, msg: str) -> None:
        if what not in self._calls_said:
            self._calls_said.add(what)
            log.info(msg)

    def _calls_step(self) -> None:
        if self._calls_for is None:
            return
        now = self.mono()
        with self._mu:
            pending = list(self._call_answers.items())
        for cid, (answer, at, tries, until) in pending:
            if now < at:
                continue
            if now >= until:
                with self._mu:
                    self._call_answers.pop(cid, None)
                continue
            if not self._may(now, offers=False):
                break
            try:
                self.client.answer_cup_call(cid, answer)
                done = True
            except OfferError as e:
                log.info("cup call: answer not delivered (%s)", e.code)
                done = e.code in ("call_gone", "device_revoked", "not_enrolled", "bad_id", "calls_off")
                if e.code == "rate_limited":
                    at = now + min(max(e.retry_after or RATE_RETRY_S, 1.0), 3600.0)
                else:
                    at = now + p.BACKOFF_S[min(tries, len(p.BACKOFF_S) - 1)]
            with self._mu:
                if done:
                    self._call_answers.pop(cid, None)
                elif cid in self._call_answers:
                    self._call_answers[cid] = [answer, at, tries + 1, until]
        try:
            active = bool(self._calls_active())
        except Exception:        # noqa: BLE001
            active = False
        if not active:                         # the cup tile is off: a stored call goes at once, not when it expires
            with self._mu:
                self._call_rows = []
        if not active or not self.device.enrolled or now < self._calls_next:
            return
        if self._calls_revoked is not None and self._calls_revoked == self._token_hash():
            return
        if not self._may(now, offers=False):
            return
        self._calls_next = now + max(self._calls_poll, CALL_POLL_S)
        try:
            ans = self.client.cup_calls()
        except OfferError as e:
            if e.code == "calls_off":
                self._calls_next = now + CALL_OFF_S
                self._say_once("off", "cup calls: hockey-online has none for this clock (404), asked again in 10 minutes")
                with self._mu:
                    self._call_rows = []
            elif e.code == "device_revoked":
                self._calls_revoked = self._token_hash()
                with self._mu:
                    self._call_rows = []
            elif e.code == "rate_limited":           # the address limiter is shared: the offers wait too
                self._calls_next = self._rate_hold = now + min(max(e.retry_after or RATE_RETRY_S, 1.0), 3600.0)
            # 503 or no answer: no new calls, and a call shown stays until its expiresAt (it counts on the server until then).
            # On purpose (#469): 9.13.3 says "no calls this time"; a dropped question would vanish for 60 s at least on a flaky wifi
            return
        if ans["poll_s"] is None:              # read as no calls (the log said why): as a 503, the call shown stays (#469)
            return
        self._calls_poll = ans["poll_s"]
        self._calls_next = now + ans["poll_s"]
        club, slug = self._calls_for
        with self._mu:                         # a call counts from its first read here at most CALL_SHOW_S, whatever it says later
            before = {c["id"]: c["until"] for c in self._call_rows}
        rows = [{**c, "until": min(before.get(c["id"], float("inf")), now + min(c["left_s"], CALL_SHOW_S))}
                for c in ans["calls"] if (c["club"], c["slug"]) == (club, slug)]
        if not rows:
            self._say_once("none", "cup calls: none for this clock yet (they reach a clock enrolled with the rink's venue)")
        with self._mu:
            self._call_rows = rows
            self._call_done = {k: v for k, v in self._call_done.items() if now < v}
        try:
            on = list(self._board() or ())
        except Exception:        # noqa: BLE001 - then it is asked
            on = []
        if on:
            self.calls_loaded(on)
