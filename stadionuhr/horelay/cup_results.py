"""The results of the U11 of the Celtics Cup (issue #476; tk-relay-protocol 9.14, hockey-online #2187).

The U11 plays three games at once and has no scoresheet. The operator counts the goals of each game on the panel; nothing of it is
on the board, and **nothing is sent while the game runs**. After the game the operator confirms the final result and the clock sends it
once (``POST /api/tk/v1/devices/self/cup-results``). A result this clock sent itself can be corrected (``replaces`` with the ``rev`` of
its last answer); one by QR code, from the console or of another clock is shown and never replaced: hockey-online decides that.

* **On the card.** ``path`` (``cup-results.json``) holds per game the score, whether it was played (a run of it ended on this clock:
  one replaced, aborted or cut off is none, #494), the result that was sent with its ``rev``, the one on its way, a stored result
  of somebody else and why the last send was refused. It is written before the tap is answered and before a request goes out, whole
  or not at all. A card that refuses keeps the score in memory (``card_error``).
* **A goal more or less, once** (#550). A step may carry a request id: the same id again (a phone that did not hear the answer, also
  after a restart of the clock) changes nothing, the same id for another step is refused (``request_reused``). The last
  ``MAX_REQUESTS`` ids are on the card beside the games (``requests``); a build before #550 reads ``games`` alone.
* **The live score from hockey-online** (#550 AC6, owner rule 2026-12-26: for the U11 the scorer phones' score is authoritative). The
  phones of the fields keep the score of their game at hockey-online, and the clock takes it from there (tk-relay-protocol 9.15,
  ``GET .../cup-live`` ``{games: [{cup, home, away, rev}]}``; the poller is cup_live.py, #554): ``remote`` puts the absolute score of a
  game with hockey-online's rev. A rev at or below the last one of the game is ignored (``stale``); a newer one replaces the score,
  also one the operator counted. The operator's +/- is for live scores being off, stale or out of reach, and goes on from the last
  score. ``source`` says who set the score: ``panel`` or ``ho``. While a result of this clock is on its way the score is locked: the
  live score is not taken (``busy``) and the next rev applies. The record keeps ``remote`` ``{score, rev, at, key}`` and ``source``; a
  build before #550 drops both when it reads the card. 9.15.2: the last rev is forgotten when the game is loaded, the same one again
  too (``loaded``, #558); the score stays, and the next rev of hockey-online is taken whatever its number. ``key`` (#554, a guard of
  the clock's own, not part of 9.15.2): ``{host, club, slug, date}``, the hockey-online origin that answered, the cup and the game's
  date. The last rev holds back only a rev of the same key: one of another host or date is applied whatever its number, so a trial
  against staging never blocks the cup day. A card without a key (a build before) or with one that is not one holds back nothing. A
  reset of the game (``forget``) forgets it with the record.
* **On its way** (``pending``). The body is fixed when the operator confirms and never changes; the score is locked meanwhile. No
  answer, 5xx and an answer that is none say nothing about whether it was stored: the same body goes out again with the backoff of
  4.8 (hockey-online answers ``same`` when it was), also after a restart. ``maybe``: it may have been stored, so it cannot be taken
  back here; it is on the card before the request leaves. A request that surely never left (no network) can be taken back.
  ``too-early`` within ``EARLY_MAX_S`` keeps it until the window opens, only for a game that ran on this clock and ended before the
  operator confirmed (``ran``); else, and earlier than that, it is a refusal, so a trial in the morning never sends itself at noon. The
  game running again (``blocked``) holds it. No retry goes on after the game's ``closesAt`` (9.14.1), or, without the codes, 120 minutes
  after its planned end (``late``): then it is ``gave_up``, to be entered at the console.
* **Refused.** Every other answer ends it: ``problem`` says why, the score stays, nothing is sent again without a new confirmation.
* **The codes** (``GET .../cup-result-links``): read when a slot comes to the board, every ``refreshS`` while it stays there, and when
  the operator asks for one and the list is older than ``FRESH_S``. An address is only in memory and only in the answer of
  ``code``: never on the card, in the state, in a log line or an error. Without a network the last list is used for ``STALE_S``.

All requests of the worker run on one daemon thread, ``code`` on the thread of the request that asks. No lock is held during a
request or a write of the card but the one that puts the writes in order (``_card``), and neither the board nor its loop waits for
that one. At most ``RATE_MAX`` requests in 60 s: with the 14 of cup_offer.py inside the server's 20. Logs carry a code, never a token, a
device id or an address."""
from __future__ import annotations

import collections
import copy
import json
import logging
import re
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from ..durable import atomic_write_bytes
from . import protocol as p
from .offer_client import CUP_KEY_RE, RESULT_REFUSALS, OfferClient, OfferError, _pair, result_of

log = logging.getLogger(__name__)

RATE_MAX, RATE_WINDOW_S = 6, 60.0
RATE_RETRY_S = 60.0                    # a 429 without Retry-After
OFF_S = 600.0                          # the codes again after a 404 (older hockey-online, offers off)
FRESH_S = 60.0                         # a code on demand comes from a list at most this old, when hockey-online can be read
STALE_S = 2 * 3600.0                   # without a network: from one at most this old
EARLY_MAX_S = 30 * 60.0                # too early by at most this: it waits for the window; else it is refused
TICK_S = 0.5
MAX_GAMES = 100
MAX_REQUESTS = 256                     # the request ids of the last steps kept (#550): a phone resends within seconds
REQUEST_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
HOST_RE = re.compile(r"https?://([A-Za-z0-9.-]{1,253}|\[[0-9A-Fa-f:.]{2,45}\])(:\d{1,5})?")    # an origin (check_base)
DATE_RE = re.compile(r"\d{4}-\d\d-\d\d")
SETTLED = frozenset(RESULT_REFUSALS.values())      # answers that say what is stored: nothing of this clock is on its way any more
UNKNOWN = frozenset({"no_answer", "unavailable", "bad_answer"})     # the result may have been stored
SIDES = ("home", "away")


class ResultProblem(Exception):
    """A refusal here, by a fixed code; the words are the panel's."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def blank() -> dict:
    return {"score": {"home": 0, "away": 0}, "shootout": None, "played": False, "sent": None, "pending": None, "other": None,
            "problem": None, "teams": None, "remote": None, "source": None}


def _rev(v: object) -> bool:
    return type(v) is int and v >= 1


def _key(v: object) -> dict | None:
    """The key of a last rev on the card (#554): ``{host, club, slug, date}``; None when it is not one (then it holds back nothing)."""
    if not (isinstance(v, dict) and set(v) == {"host", "club", "slug", "date"} and all(isinstance(x, str) for x in v.values())):
        return None
    ok = (HOST_RE.fullmatch(v["host"]) and CUP_KEY_RE.fullmatch(v["club"]) and CUP_KEY_RE.fullmatch(v["slug"])
          and DATE_RE.fullmatch(v["date"]))
    return dict(v) if ok else None


def _remote(v: object) -> dict | None:
    """The last live score from hockey-online on the card (#550), checked; None when it is not one."""
    if not isinstance(v, dict) or _pair(v.get("score")) is None or not _rev(v.get("rev")):
        return None
    at = v.get("at")
    return {"score": _pair(v["score"]), "rev": v["rev"], "at": float(at) if isinstance(at, (int, float)) else 0.0,
            "key": _key(v.get("key"))}


def _teams(v: object, *, open_: bool = False) -> dict | None:
    ok = isinstance(v, dict) and set(v) == set(SIDES) and all(
        (open_ and v[k] is None) or (isinstance(v[k], str) and CUP_KEY_RE.fullmatch(v[k])) for k in SIDES)
    return dict(v) if ok else None


def _record(d: object) -> dict | None:
    """One game of the card, checked; None when it is not one."""
    if not isinstance(d, dict) or _pair(d.get("score")) is None:
        return None
    rec = {**blank(), "score": _pair(d["score"]), "shootout": _pair(d.get("shootout")), "played": d.get("played") is True,
           "teams": _teams(d.get("teams"), open_=True), "remote": _remote(d.get("remote")),
           "source": d.get("source") if d.get("source") in ("panel", "ho") else None}
    s, w, o, e = (d.get(k) for k in ("sent", "pending", "other", "problem"))
    if s is not None:
        got = result_of(s)
        if got is None or _teams(s.get("teams")) is None or type(s.get("rev")) is not int or s["rev"] < 1:
            return None
        rec["sent"] = {**got, "teams": _teams(s["teams"]), "rev": s["rev"]}
    if w is not None:
        body = w.get("body") if isinstance(w, dict) else None
        if result_of(body) is None or _teams(body.get("teams")) is None or not isinstance(body.get("cup"), dict):
            return None
        # a build before the flag (#494 item 2) kept every too-early within EARLY_MAX_S: its result waits as it did there
        rec["pending"] = {"body": body, "maybe": w.get("maybe") is not False, "ran": w.get("ran", True) is True}
    if o is not None:
        rec["other"] = {"result": result_of(o.get("result")) if isinstance(o, dict) else None,
                        "at": float(o["at"]) if isinstance(o, dict) and isinstance(o.get("at"), (int, float)) else 0.0}
    if isinstance(e, dict) and isinstance(e.get("code"), str) and re.fullmatch(r"[a-z_]{1,32}", e["code"]):
        rec["problem"] = {"code": e["code"], "opens_at": e.get("opens_at") if type(e.get("opens_at")) is int else None}
    return rec


class CupResults:
    def __init__(self, device, *, club: str, slug: str, path: Path | None = None, client: OfferClient | None = None,
                 on_change: Callable[[], None] | None = None, wall: Callable[[], float] = time.time,
                 mono: Callable[[], float] = time.monotonic, tick_s: float = TICK_S):
        self.device, self.club, self.slug, self.path = device, club, slug, path
        self.client = client or OfferClient(device)
        self._on_change, self.wall, self.mono, self.tick_s = on_change, wall, mono, tick_s
        self._blocked: Callable[[str], bool] = lambda gid: False
        self._played: Callable[[], Iterable[str]] = lambda: ()
        self._links_wanted: Callable[[], bool] = lambda: False
        self._late: Callable[[str], bool] = lambda gid: False
        self._mu = threading.Lock()              # the fields below; a leaf: nothing is asked for under it, nothing slow
        self._card = threading.Lock()            # one write at a time, each with the newest records
        self._act = threading.Lock()             # one step at a time
        self._fetching = threading.Lock()        # one read of the codes at a time
        self._games: dict[str, dict] = {}
        self._requests: collections.OrderedDict[str, list] = collections.OrderedDict()   # id -> [game, side, delta, shootout]
        self._due: dict[str, list] = {}          # game -> [next try (mono), tries]
        self._waits: dict[str, dict] = {}        # game -> {code, opens_at?}: why the result on its way is not there yet
        self._flying: set[str] = set()
        self._dirty = False                      # a change the worker writes to the card (``mark_played``: under the board lock)
        self._hits: collections.deque = collections.deque()
        self._rate_hold = float("-inf")
        self._list: dict | None = None           # the last good list of codes, replaced as a whole: {on, links, at (mono), server_now}
        self._links_due = float("-inf")
        self._links_off: tuple[float, str] | None = None     # (until, why): a 404
        self.card_error = False
        self.rev = int(wall() * 1000)            # counts every change; another number after a restart
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None
        self._load()

    def rules(self, *, blocked: Callable[[str], bool], played: Callable[[], Iterable[str]], links_wanted: Callable[[], bool],
              late: Callable[[str], bool] = lambda gid: False) -> None:
        """``blocked(game)``: it runs now, nothing of it goes out. ``played()``: the games on the board whose run ended (final).
        ``links_wanted()``: a slot of the U11 is on the board. ``late(game)``: 120 minutes after its planned end passed, by the clock's
        time (the end of the retries when the codes do not name its ``closesAt``). All are asked without a lock of this module."""
        self._blocked, self._played, self._links_wanted, self._late = blocked, played, links_wanted, late

    # ---- the card --------------------------------------------------------------------------------------------------------
    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            games = d["games"].items()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
            log.warning("cup results: the card's copy is not usable (%s)", type(e).__name__)
            return
        for gid, raw in list(games)[:MAX_GAMES]:
            rec = _record(raw) if CUP_KEY_RE.fullmatch(gid) else None
            if rec is None:
                log.warning("cup results: a game on the card is not usable")
            else:
                self._games[gid] = rec
        raw = d.get("requests") if isinstance(d, dict) else None
        for rid, step in list(raw.items())[-MAX_REQUESTS:] if isinstance(raw, dict) else ():
            ok = (isinstance(rid, str) and REQUEST_RE.fullmatch(rid) and isinstance(step, list) and len(step) == 4
                  and isinstance(step[0], str) and CUP_KEY_RE.fullmatch(step[0]) and step[1] in SIDES and step[2] in (-1, 1)
                  and type(step[3]) is bool)
            if ok:
                self._requests[rid] = list(step)
            else:
                log.warning("cup results: a request id on the card is not usable")

    def _save(self) -> None:
        """The newest records on the card. Never under ``_mu``; a card that refuses is said, the memory goes on."""
        if self.path is not None:
            with self._card:
                with self._mu:
                    data = json.dumps({"v": 1, "games": self._games, "requests": self._requests}).encode()
                try:
                    atomic_write_bytes(self.path, data)
                    self.card_error = False
                except OSError as e:
                    self.card_error = True
                    log.error("cup results: not saved (%s)", type(e).__name__)
        self._tell()

    def _tell(self) -> None:
        with self._mu:
            self.rev += 1
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:    # noqa: BLE001 - a push of the state never breaks a result
                log.warning("cup results: state push failed")

    # ---- what is known (no network, no card) ---------------------------------------------------------------------------------
    def get(self, gid: str) -> dict:
        with self._mu:
            return copy.deepcopy(self._games.get(gid) or blank())

    def all(self) -> dict[str, dict]:
        with self._mu:
            return copy.deepcopy(self._games)

    def wait(self, gid: str) -> dict | None:
        """Why the result on its way is not there yet: ``{code, opens_at?}``; None before its first try and without one."""
        with self._mu:
            return dict(self._waits[gid]) if gid in self._waits else None

    def phase(self, gid: str) -> str:
        return self.phase_of(self.get(gid))

    @staticmethod
    def phase_of(rec: dict) -> str:
        """``open`` (not sent), ``sending``, ``sent``, ``changed`` (sent, another score since), ``other`` (somebody else's result)."""
        if rec["pending"] is not None:
            return "sending"
        if rec["other"] is not None:
            return "other"
        if rec["sent"] is None:
            return "open"
        s = rec["sent"]
        level = rec["score"]["home"] == rec["score"]["away"]
        return "sent" if rec["score"] == s["score"] and (not level or rec["shootout"] == s["shootout"]) else "changed"

    # ---- what the operator does ---------------------------------------------------------------------------------------------
    def taken(self, request: str, gid: str, side: str, delta: int, *, shootout: bool = False) -> bool:
        """This step was taken already under ``request`` (#550): its answer is the one of now. Another step under it is refused."""
        with self._mu:
            had = self._requests.get(request)
        if had is not None and had != [gid, side, delta, shootout]:
            raise ResultProblem("request_reused")
        return had is not None

    def change(self, gid: str, side: str, delta: int, *, shootout: bool = False, request: str | None = None) -> None:
        """One goal more or less, also of the shootout. On the card when this returns. ``request``: the caller's id of this step; a
        step with an id already taken changes nothing (the same step) or is refused (another one, ``request_reused``)."""
        step = [gid, side, delta, shootout]
        with self._mu:
            if request is not None:
                if not REQUEST_RE.fullmatch(request):
                    raise ResultProblem("bad_request")
                if request in self._requests:
                    if self._requests[request] != step:
                        raise ResultProblem("request_reused")
                    return                                   # taken already: the same answer, nothing counted twice
            rec = self._games.get(gid) or blank()
            if rec["pending"] is not None:
                raise ResultProblem("busy")
            if rec["other"] is not None:
                raise ResultProblem("has_result")
            if shootout:
                if rec["score"]["home"] != rec["score"]["away"]:
                    raise ResultProblem("no_shootout")
                rec["shootout"] = rec["shootout"] or {"home": 0, "away": 0}
            else:
                rec["shootout"] = None                       # another score: a shootout of the one before says nothing
            pair = rec["shootout"] if shootout else rec["score"]
            pair[side] = min(99, max(0, pair[side] + delta))
            if rec["sent"] and rec["score"] == rec["sent"]["score"] and not shootout:
                rec["shootout"] = copy.copy(rec["sent"]["shootout"])      # back at what was sent
            if (rec["problem"] or {}).get("code") != "teams_changed":
                rec["problem"] = None
            rec["source"] = "panel"
            self._games[gid] = rec
            if request is not None:
                self._requests[request] = step
                while len(self._requests) > MAX_REQUESTS:
                    self._requests.popitem(last=False)
        self._save()

    def remote(self, gid: str, score: object, *, rev: object, key: dict | None = None) -> str:
        """The absolute score of this game at hockey-online, with its rev (#550 AC6, 9.15): ``applied``, ``stale`` (a rev at or below the
        last one of the same ``key``) or ``busy`` (a result of this clock is on its way). ``key``: ``{host, club, slug, date}`` (#554,
        the clock's own guard); a last rev of another key holds back nothing. Raises ``bad_score`` for a score or rev that is not one. On
        the card when it returns ``applied``."""
        pair = _pair(score)
        if pair is None or not _rev(rev):
            raise ResultProblem("bad_score")
        with self._mu:
            rec = self._games.get(gid) or blank()
            had = rec["remote"]
            if had is not None and had.get("key") == key and rev <= had["rev"]:
                return "stale"
            if rec["pending"] is not None:
                return "busy"
            if pair != rec["score"]:
                rec["shootout"] = None                       # another score: a shootout counted for the one before says nothing
            rec.update(score=dict(pair), remote={"score": dict(pair), "rev": rev, "at": self.wall(), "key": copy.copy(key)},
                       source="ho")
            if (rec["problem"] or {}).get("code") != "teams_changed":
                rec["problem"] = None
            self._games[gid] = rec
        self._save()
        return "applied"

    def send(self, gid: str, *, score: dict, shootout: dict | None, teams: dict, knockout: bool, ran: bool = False) -> None:
        """The operator confirmed this result with these teams: it goes out from the worker. Nothing is sent here. ``knockout``: a level
        score needs its shootout (the plan's ``decidedByShootout``). ``ran``: the game ran on this clock and ended; only then a
        ``too-early`` keeps it (the caller refuses a game that was not played)."""
        if self._blocked(gid):
            raise ResultProblem("playing")
        if not self.device.enrolled:
            raise ResultProblem("not_enrolled")
        with self._mu:
            rec = self._games.get(gid) or blank()
            if rec["pending"] is not None:
                raise ResultProblem("busy")
            if rec["other"] is not None:
                raise ResultProblem("has_result")
            need = knockout and rec["score"]["home"] == rec["score"]["away"]
            if (score, shootout) != (rec["score"], rec["shootout"] if need else None) or (rec["sent"] and teams != rec["sent"]["teams"]):
                raise ResultProblem("changed")
            if need and (rec["shootout"] is None or rec["shootout"]["home"] == rec["shootout"]["away"]):
                raise ResultProblem("no_winner")
            if self.phase_of(rec) == "sent":
                raise ResultProblem("already")
            body = {"v": 1, "cup": {"club": self.club, "slug": self.slug, "fixtureId": gid}, "teams": dict(teams),
                    "score": dict(rec["score"]), **({"shootout": dict(rec["shootout"])} if need else {}),
                    **({"replaces": rec["sent"]["rev"]} if rec["sent"] else {})}
            rec.update(pending={"body": body, "maybe": False, "ran": ran}, problem=None, played=True)
            self._games[gid] = rec
            self._due[gid] = [float("-inf"), 0]
            self._waits.pop(gid, None)
        self._save()
        self._wake.set()

    def cancel(self, gid: str) -> None:
        """Takes back a confirmed result that surely never reached hockey-online."""
        with self._mu:
            rec = self._games.get(gid)
            if rec is None or rec["pending"] is None:
                return
            if rec["pending"]["maybe"] or gid in self._flying:
                raise ResultProblem("busy")
            rec["pending"] = None
            self._waits.pop(gid, None)
        self._save()

    def forget_other(self, gid: str) -> None:
        """The public results show the game planned again: the organizers took the stored result back."""
        with self._mu:
            rec = self._games.get(gid)
            if rec is None or rec["other"] is None:
                return
            rec["other"] = None
        self._save()

    def forget(self, games: Iterable[str]) -> None:
        """These games were reset on the clock (#549 AC7, a test run): their scores, their played mark and what this clock sent are
        forgotten here; a result stored at hockey-online stays there. ResultProblem ``busy`` while one of them is on its way, and then
        nothing is forgotten."""
        gids = list(games)
        with self._mu:
            if any((self._games.get(g) or {}).get("pending") is not None or g in self._flying for g in gids):
                raise ResultProblem("busy")
            hit = [g for g in gids if g in self._games]
            for g in hit:
                del self._games[g]
                self._due.pop(g, None)
                self._waits.pop(g, None)
        if hit:
            self._save()

    def loaded(self, games: Iterable[str]) -> None:
        """These games were loaded on the clock, the same ones again too (9.15.2, #558): their last rev of hockey-online is forgotten,
        the score stays. Under the board lock: memory only, the worker writes the card at once."""
        with self._mu:
            for gid in games:
                rec = self._games.get(gid)
                if rec is not None and rec["remote"] is not None:
                    rec["remote"], self._dirty = None, True
        self._wake.set()

    def mark_played(self, games: Iterable[str]) -> None:
        """A run of these games ended and leaves the board now (before the worker's next pass saw it). Under the board lock: memory
        only, the worker writes the card at once."""
        with self._mu:
            for gid in games:
                rec = self._games.setdefault(gid, blank())
                if not rec["played"]:
                    rec["played"], self._dirty = True, True
        self._wake.set()

    def opened(self) -> None:
        """A slot came to the board: its codes are read (9.14.1). No network, no card, also under the board lock."""
        with self._mu:
            self._links_due = float("-inf")
        self._wake.set()

    # ---- the worker -----------------------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="ho-cup-results", daemon=True)
            self._thread.start()

    def close(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout)
        with self._mu:
            dirty, self._dirty = self._dirty, False
        if dirty:
            self._save()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception as e:    # noqa: BLE001 - the worker never dies; no text of the error, it may hold an address
                log.error("cup results: step failed (%s)", type(e).__name__)
            self._wake.wait(self.tick_s)
            self._wake.clear()

    def step(self) -> None:
        with self._act:
            self._mark_played()
            with self._mu:
                waiting = [gid for gid, rec in self._games.items() if rec["pending"] is not None]
            for gid in waiting:
                self._attempt(gid)
            if self._links_wanted() and self.device.enrolled and self.mono() >= self._links_due:
                try:
                    self._fetch()
                except ResultProblem as e:
                    log.info("cup codes: not read (%s)", e.code)

    def _mark_played(self) -> None:
        """The games on the board whose run ended are played; ``mark_played`` too, and the card gets both."""
        ids = [g for g in self._played()]
        with self._mu:
            new = [g for g in ids if not (self._games.get(g) or {}).get("played")]
            for g in new:
                self._games.setdefault(g, blank())["played"] = True
            dirty, self._dirty = self._dirty, False
        if new or dirty:
            self._save()

    def _may(self) -> bool:
        with self._mu:
            now = self.mono()
            while self._hits and self._hits[0] <= now - RATE_WINDOW_S:
                self._hits.popleft()
            if now < self._rate_hold or len(self._hits) >= RATE_MAX:
                return False
            self._hits.append(now)
            return True

    def _rate_limited(self, e: OfferError) -> None:
        with self._mu:
            self._rate_hold = self.mono() + min(max(e.retry_after or RATE_RETRY_S, 1.0), 3600.0)

    def _hold(self, gid: str, code: str, seconds: float, **more) -> None:
        with self._mu:
            if gid not in self._games:                       # reset meanwhile (``forget``): nothing waits for it any more
                return
            self._due[gid] = [self.mono() + seconds, self._due.get(gid, [0, 0])[1] + 1]
            new = {"code": code, **more}
            same, self._waits[gid] = self._waits.get(gid) == new, new
        if not same:
            self._tell()

    def _attempt(self, gid: str) -> None:
        """One try of the result on its way, when it is due. A game reset since the pass began (``forget``) is skipped."""
        with self._mu:
            if gid not in self._games:
                return
            due, tries = self._due.setdefault(gid, [float("-inf"), 0])
        if self.mono() < due:
            return
        if self._over(gid):
            self._give_up(gid)
            return
        if self._blocked(gid):
            self._hold(gid, "playing", 1.0)
            return
        if not self._may():
            if self.wait(gid) is None:
                self._hold(gid, "rate_limited", 0.0)
            return
        with self._mu:
            pending = (self._games.get(gid) or {}).get("pending")
            if pending is None:                              # taken back meanwhile, or reset
                return
            before, pending["maybe"] = pending["maybe"], True
            body = pending["body"]
            self._flying.add(gid)
        try:
            if not before:
                self._save()                                 # the card knows it before it leaves
            ans, err = None, None
            try:
                ans = self.client.post_cup_result(body)
            except OfferError as e:
                err = e
            except Exception as e:   # noqa: BLE001 - an answer nobody thought of says nothing
                log.warning("cup result: answer not read (%s)", type(e).__name__)
                err = OfferError("bad_answer")
            self._answered(gid, body, before, tries, ans, err)
        finally:
            with self._mu:
                self._flying.discard(gid)

    def _answered(self, gid: str, body: dict, before: bool, tries: int, ans: dict | None, err: OfferError | None) -> None:
        code = err.code if err is not None else None
        again = p.BACKOFF_S[min(tries, len(p.BACKOFF_S) - 1)]
        if code in UNKNOWN:
            self._hold(gid, code, again)
            return
        with self._mu:
            rec = self._games[gid]
            early = (code == "too_early" and err.data.get("opens_in_s", EARLY_MAX_S + 1) <= EARLY_MAX_S
                     and rec["pending"]["ran"])           # only a game that ran here and ended before the window opened
            if code in ("unreachable", "rate_limited") or early or (code is not None and code not in SETTLED and before):
                rec["pending"]["maybe"] = before and not early
                stays = True
            else:
                stays = False
                rec["pending"] = None
                self._waits.pop(gid, None)
                self._due.pop(gid, None)
                rec["problem"] = rec["teams"] = None
                if ans is not None:
                    rec.update(sent={"score": body["score"], "shootout": body.get("shootout"), "teams": body["teams"], "rev": ans["rev"]})
                elif code == "has_result" and not err.data.get("gone"):
                    rec.update(sent=None, other={"result": err.data.get("result"), "at": self.wall()})
                elif code == "has_result":
                    rec.update(sent=None, problem={"code": "gone", "opens_at": None})
                else:
                    rec["problem"] = {"code": code, "opens_at": err.data.get("opens_at")}
                    if code == "teams_changed":
                        rec["teams"] = {k: err.data.get(k) for k in SIDES}
        if ans is not None:
            log.info("cup result: stored (%s, rev %d)", ans["saved"], ans["rev"])
        else:
            log.info("cup result: not stored (%s)", code)
        if not stays:
            self._save()
        elif code == "rate_limited":
            self._rate_limited(err)
            self._hold(gid, code, 0.0)
        elif early:
            self._hold(gid, code, err.data["opens_in_s"] + 1.0, opens_at=err.data["opens_at"])
        elif code == "unreachable":
            self._hold(gid, "offline", again)
        else:
            self._hold(gid, code, OFF_S)

    def _over(self, gid: str) -> bool:
        """The retries of this game end: past its ``closesAt`` by the server's time of the last list of codes that names it, else
        ``late`` (120 minutes after the planned end by the clock's time)."""
        got = self._list
        x = got["links"].get(gid) if got is not None else None
        if x is not None:
            return got["server_now"] + (self.mono() - got["at"]) * 1000 >= x["closes_at"]
        return self._late(gid)

    def _give_up(self, gid: str) -> None:
        """No more tries: "not sent, enter it at the console". The score stays; a new confirmation is refused by hockey-online then."""
        with self._mu:
            rec = self._games.get(gid)
            if rec is None or rec["pending"] is None or gid in self._flying:
                return
            rec["pending"] = None
            rec["problem"] = {"code": "gave_up", "opens_at": None}
            self._waits.pop(gid, None)
            self._due.pop(gid, None)
        log.info("cup result: no more tries (gave_up)")
        self._save()

    # ---- the codes -------------------------------------------------------------------------------------------------------------
    def _older(self, seconds: float) -> bool:
        got = self._list
        return got is None or self.mono() - got["at"] > seconds

    def _fetch(self, fresh_s: float = -1.0) -> None:
        """Reads the list of today's codes, unless another thread just did (``fresh_s``). ResultProblem with the reason when that gave
        none."""
        with self._fetching:
            now = self.mono()
            if not self._older(fresh_s):
                return
            if self._links_off is not None and now < self._links_off[0]:
                raise ResultProblem(self._links_off[1])
            if not self._may():
                raise ResultProblem("rate_limited")
            self._links_due = now + FRESH_S                  # whatever happens: never on every step
            try:
                ans = self.client.cup_result_links()
            except OfferError as e:
                if e.code in ("old_server", "offers_off", "device_revoked", "not_enrolled", "not_at_venue"):
                    self._list = None
                if e.code in ("old_server", "offers_off"):
                    self._links_off = (now + OFF_S, e.code)
                    self._links_due = now + OFF_S
                elif e.code == "device_revoked":
                    self._links_due = now + OFF_S
                elif e.code == "rate_limited":
                    self._rate_limited(e)
                raise ResultProblem({"unreachable": "offline", "no_answer": "offline"}.get(e.code, e.code)) from None
            except Exception as e:   # noqa: BLE001 - never its text: it may hold an address
                log.warning("cup codes: answer not read (%s)", type(e).__name__)
                raise ResultProblem("bad_answer") from None
            self._list = {"on": ans["on"], "at": self.mono(), "server_now": ans["server_now"], "links": {
                x["fixture_id"]: x for x in ans["links"] if (x["club"], x["slug"]) == (self.club, self.slug)}}
            self._links_off, self._links_due = None, now + ans["refresh_s"]

    def code(self, gid: str) -> dict:
        """The QR code of a game for the operator who asked: ``{url, start, end, window, opens_at, final, stale}`` (``window``:
        ``early``, ``open``, ``late`` by the server's time). Reads hockey-online when the list is older than ``FRESH_S``, so only on
        the thread of a request. ``url`` is for the QR code on the panel and nothing else."""
        if not self.device.enrolled:
            raise ResultProblem("not_enrolled")
        stale = False
        if self._older(FRESH_S):
            try:
                self._fetch(FRESH_S)
            except ResultProblem:
                if self._older(STALE_S):
                    raise
                stale = True
        got = self._list
        if got is None or not got["on"]:
            raise ResultProblem("codes_off")
        x = got["links"].get(gid)
        if x is None:
            raise ResultProblem("no_code")
        now = got["server_now"] + (self.mono() - got["at"]) * 1000
        return {"url": x["url"], "start": x["start"], "end": x["end"], "opens_at": x["opens_at"], "final": x["final"], "stale": stale,
                "window": "early" if now < x["opens_at"] else "open" if now < x["closes_at"] else "late"}
