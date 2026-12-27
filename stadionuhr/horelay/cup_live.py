"""The live score of the U11 from hockey-online (issue #554; tk-relay-protocol 9.15, hockey-online #2437).

During a U11 game of the Celtics Cup a helper counts the goals of each field on a phone; hockey-online keeps that score per game
with a ``rev``. Owner D31, D32, D34 (2026-12-26): the phone is authoritative, the clock only reads. This module polls
``GET /api/tk/v1/devices/self/cup-live`` and puts each listed game into the U11 store through ``apply`` (``app.state.cup_score_state``,
#552), which takes a rev only when it is higher than the last one applied for that game and marks the score ``source: ho``. 9.15.2:
the last rev applied belongs to the loaded game and is forgotten when a game is loaded, the same one again too (#558,
api_cup_results.py). As a guard of the clock's own, not part of 9.15.2, the last rev also belongs to the hockey-online origin that
answered (``host``), the cup and the game's date: a rev of another host or date never holds back a score, so a trial against staging
never blocks the cup day.

* **The game.** ``cup: {club, slug, fixtureId}`` is the clock's cup game ``fixtureId`` when ``club`` and ``slug`` are this cup's
  (``cup.CLUB``, ``cup.SLUG``), as the results of 9.14 send it (cup_results.py). A game of another tournament, one the plan does not
  know (``unknown_game``) and ``rev`` 0 (nobody entered a score) are never applied: the clock keeps its own score.
* **When.** Only an enrolled clock, only while ``wanted()`` (the cup tile on, and a U11 slot on the board or the window of the U11
  day, api_cup_results.py), and never faster than ``pollS`` of the last answer (9.15.2: 7 s in a game, 60 between rounds, 300 on other
  days, 3600 after the cup), and never faster than every 5 s whatever it says (``LIVE_POLL_FLOOR_S``, offer_client.py). Without an
  answer yet it asks at once.
* **Fail soft** (AC3). ``on`` false, a 404 or 405 (an older Worker, offers off: again after ``OFF_S``), no answer, 503, an answer it
  cannot read (again after ``pollS`` of the last good answer, at least ``RETRY_MIN_S``, doubled up to ``RETRY_MAX_S`` while it goes on
  failing, never below that ``pollS``), 429 (after ``Retry-After``, never below ``pollS`` nor the floor of 5 s, also before the first
  answer) and a game not listed change nothing: the last score stays and the operator goes on by hand. 401: the device is revoked,
  no poll until the clock is enrolled again. A record the client refuses (``not_enrolled``) is tried again after ``OFF_S``, and at
  the next pass once the record changes.
* **What the panel shows** (AC4): ``status()`` ``{phase}``, one of ``waiting`` (no answer yet), ``live``, ``off`` (``on`` false, 404,
  405), ``offline`` (no answer, 5xx, 429, an answer that is none), ``revoked``, ``not_enrolled`` (no record, or one the client refuses:
  its base is not an allowed origin) and ``idle``: not wanted now, nothing is asked (the cup tile off, or no U11 slot on the board
  and outside the window of the day). When it is wanted again the last answer's phase shows until the next one. A change of what is
  shown calls ``on_change`` (the state is pushed); the scores push themselves through the store.

One daemon thread; no lock is held during a request or ``apply``, and ``apply`` takes no lock of the board. hockey-online counts this
route under limiter keys of its own (``tk:live:*``, 20 a minute), apart from the 20 of the offers and results. Logs carry a code or the
type of an error, never a token, a device id or the text of an error (it may hold the request)."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from .cup_results import ResultProblem
from . import offer_client
from .offer_client import OfferClient, OfferError

log = logging.getLogger(__name__)

TICK_S = 0.5
OFF_S = 600.0                    # 404 (an older Worker, offers off) and 405: ask again after this
RETRY_MIN_S, RETRY_MAX_S = 10.0, 60.0
RATE_RETRY_S = 60.0              # a 429 without Retry-After
PHASES = ("waiting", "live", "off", "offline", "revoked", "not_enrolled", "idle")


class CupLive:
    def __init__(self, device, *, club: str, slug: str, client: OfferClient | None = None,
                 on_change: Callable[[], None] | None = None, mono: Callable[[], float] = time.monotonic, tick_s: float = TICK_S):
        self.device, self.club, self.slug = device, club, slug
        self.client = client or OfferClient(device)
        self._on_change, self.mono, self.tick_s = on_change, mono, tick_s
        self._wanted: Callable[[], bool] = lambda: False
        self._apply: Callable[..., dict] | None = None
        self._mu = threading.Lock()              # the fields below; a leaf
        self._phase = "waiting"
        self._idle = False                       # not wanted at the last pass: ``idle`` is shown, the phase stays for later
        self._due = float("-inf")                # the next poll (mono)
        self._poll_s: int | None = None          # pollS of the last good answer
        self._fails = 0
        self._revoked: str | None = None         # the device id that got 401, only in memory, never logged
        self._refused: dict | None = None        # the record the client refused (``not_enrolled``), only in memory, never logged
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None

    def rules(self, *, wanted: Callable[[], bool], apply: Callable[..., dict]) -> None:
        """``wanted()``: poll now (cup tile on, a U11 slot on the board or the window of the U11 day). ``apply(game, home, away, rev,
        host=origin)``: the store (``app.state.cup_score_state``), raises ResultProblem. Both are asked without a lock of this module."""
        self._wanted, self._apply = wanted, apply

    # ---- what is shown ----------------------------------------------------------------------------------------------------------
    def status(self) -> dict:
        """``{phase}`` for the panel. Memory only."""
        if not self.device.enrolled:
            return {"phase": "not_enrolled"}
        with self._mu:
            return {"phase": self._shown()}

    def _shown(self) -> str:
        """Under ``_mu``. A device that is revoked or refused says so also while nothing is asked."""
        return "idle" if self._idle and self._phase not in ("revoked", "not_enrolled") else self._phase

    def _set(self, phase: str | None = None, *, idle: bool | None = None) -> None:
        with self._mu:
            before = self._shown()
            if phase is not None:
                self._phase = phase
            if idle is not None:
                self._idle = idle
            same = self._shown() == before
        if not same and self._on_change is not None:
            try:
                self._on_change()
            except Exception:    # noqa: BLE001 - a push of the state never stops the poller
                log.warning("cup live: state push failed")

    # ---- the worker -------------------------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="ho-cup-live", daemon=True)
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
            except Exception as e:    # noqa: BLE001 - the worker never dies; never the text of the error
                log.error("cup live: step failed (%s)", type(e).__name__)
            self._wake.wait(self.tick_s)
            self._wake.clear()

    def step(self) -> None:
        """One pass: a poll when it is wanted and due."""
        rec = self.device.record()
        if rec is None:
            return
        if self._revoked is not None:
            if rec["device_id"] == self._revoked:
                return                                   # 401: stopped until the clock is enrolled again (9.9)
            self._revoked, self._due = None, float("-inf")
            self._set("waiting")
        if self._refused is not None and rec != self._refused:   # another record than the one refused: asked at once
            self._refused, self._due = None, float("-inf")
            self._set("waiting")
        wanted = bool(self._wanted())
        self._set(idle=not wanted)
        if not wanted or self.mono() < self._due:
            return
        self._poll(rec)

    def _wait(self, seconds: float) -> None:
        self._due = self.mono() + seconds

    def _failed(self) -> None:
        """No answer, 503, an answer that is none: pollS of the last good answer, at least 10 s, doubled up to 60 s, never below it."""
        self._fails += 1
        base = max(RETRY_MIN_S, float(self._poll_s or 0))
        self._wait(max(base, min(RETRY_MAX_S, base * 2 ** (self._fails - 1))))
        self._set("offline")

    def _poll(self, rec: dict) -> None:
        try:
            ans = self.client.cup_live()
        except OfferError as e:
            code = e.code
            if code in ("old_server", "offers_off"):
                self._fails = 0
                self._wait(OFF_S)
                self._set("off")
            elif code == "device_revoked":
                self._revoked = rec["device_id"]
                self._wait(OFF_S)
                self._set("revoked")
            elif code == "not_enrolled":             # a record the client refuses (its base is not an allowed origin)
                self._refused = dict(rec)
                self._wait(OFF_S)
                self._set("not_enrolled")
            elif code == "rate_limited":
                self._fails += 1
                self._wait(max(min(max(e.retry_after or RATE_RETRY_S, 1.0), 3600.0), float(self._poll_s or 0),
                               float(offer_client.LIVE_POLL_FLOOR_S)))   # also before the first answer: never below the floor
                self._set("offline")
            else:
                self._failed()
            log.info("cup live: no score (%s)", code)
            return
        except Exception as e:   # noqa: BLE001 - never its text
            log.warning("cup live: answer not read (%s)", type(e).__name__)
            self._failed()
            return
        self._fails, self._poll_s = 0, ans["poll_s"]
        self._wait(ans["poll_s"])
        if ans["on"]:
            self._take(ans["games"], ans["host"])
        self._set("live" if ans["on"] else "off")

    def _take(self, games: list[dict], host: str) -> None:
        """Each listed game of this cup with a rev into the store; the store keeps the newest rev per game of ``host`` (AC2)."""
        apply = self._apply
        if apply is None:
            return
        for g in games:
            if (g["club"], g["slug"]) != (self.club, self.slug) or g["rev"] < 1:
                continue
            try:
                apply(g["fixture_id"], g["home"], g["away"], g["rev"], host=host)
            except ResultProblem as e:
                log.info("cup live: a game not taken (%s)", e.code)
            except Exception as e:   # noqa: BLE001 - one game never stops the others; never its text
                log.warning("cup live: a game not taken (%s)", type(e).__name__)
