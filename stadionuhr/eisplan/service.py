"""Refresh thread and day queries. Requests only read memory; the thread does the network and the parsing.

Refresh rule (owner): the current day is fetched when the display starts and at least 4 times a day; future days once a
day. One download covers the whole window (yesterday to ``WINDOW_DAYS`` ahead), so one download every ``REFRESH_S``
(6 h) satisfies both. A failure keeps the last good data (also on disk, cache.py) and backs off: 15 minutes, doubling,
at most 4 hours; a refusal by the server (403, 429, ...) waits 4 hours. The feed URL lives in config.json (section
``eisplan``, a secret in backup.py) and is never returned or logged.

The memory state (plan, error, back-off) belongs to one feed address: every query and refresh first checks the address
in config.json, and when it changed (a new address, a removal, a restore) the old state is dropped, so a plan of
another feed is never served. Saving the same address changes nothing. Downloads after an address change keep the
one-minute gap of the manual refresh (``MANUAL_MIN_GAP_S``), whatever the number of saves. The disk cache is written
and cleared under the same lock as that check, so titles of an old feed never reach the disk after a change.

The feed is parsed in a child process (isolate.py) with a hard time and memory limit: a feed that would hang or eat
memory is a failed refresh like any other (last good data kept, back-off), never a stuck or swollen server. ``close``
kills a running child.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import threading
import time
from typing import Callable, Iterable, Mapping

from .aliases import AliasTable
from .cache import Cache, Snapshot
from .classify import classify
from .fetch import FetchError, Fetched, fetch, host_of, redact, valid_url
from .isolate import ParseRunner
from .parse import TZ, Event, FeedError

log = logging.getLogger(__name__)

SECTION = "eisplan"
WINDOW_DAYS = 60
REFRESH_S = 6 * 3600
BACKOFF_FIRST_S = 15 * 60
BACKOFF_MAX_S = 4 * 3600
MANUAL_MIN_GAP_S = 60
STALE_S = 24 * 3600
TICK_S = 30


def _now() -> float:
    return time.time()


def _fingerprint(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:12]


def _iso(ts: float | None) -> str | None:
    return None if ts is None else dt.datetime.fromtimestamp(ts, TZ).isoformat(timespec="seconds")


def _midnight(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(), tzinfo=TZ)


class EisplanService:
    def __init__(self, config, data_dir=None, fetcher: Callable[..., Fetched] | None = None,
                 clock: Callable[[], float] | None = None,
                 alias_extra: Callable[[], Mapping[str, Iterable[str] | Mapping]] | None = None,
                 parser: ParseRunner | None = None):
        """``alias_extra``: plug-in source of ``{club name: [alias, ...]}`` or ``{club name: {"abbr", "aliases"}}`` (the team library, aliases.py).
        ``parser``: the child-process parser (isolate.py); tests inject one with other limits."""
        self.config, self.fetcher, self.clock = config, fetcher or fetch, clock or _now
        self.parser = parser or ParseRunner()
        self.overlay: Callable[[dt.date, list[dict]], list[dict]] | None = None     # the games of the Celtics Cup on its days (api_cup.py, #394)
        self.aliases = AliasTable(alias_extra)
        self.cache = Cache(data_dir)
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._snap = Snapshot()
        self._error: str | None = None
        self._last_attempt: float | None = None     # of the current feed (status)
        self._last_download: float | None = None    # of any feed, never reset: the one-minute gap
        self._next_try = 0.0
        self._failures = 0
        self._started = False             # the first fetch after start is due at once
        self._forced = False
        snap, url = self.cache.load(), self.url
        self._bound = _fingerprint(url) if url is not None else None    # the feed the memory state belongs to
        if url is not None and snap.source == self._bound:
            self._snap = snap

    # ---- config (the secret) ---------------------------------------------
    @property
    def url(self) -> str | None:
        rec = self.config.get(SECTION)
        url = rec.get("url") if isinstance(rec, dict) else None
        return url if isinstance(url, str) and valid_url(url) else None

    def set_url(self, url: str | None) -> bool:
        """Store (or with None remove) the feed URL. The same address changes nothing (plan, cache and back-off stay);
        another one drops the old data (``_sync``). True when something changed."""
        if url is not None and not valid_url(url):
            raise ValueError("the feed address must be an https address")
        if url is None:
            if self.config.get(SECTION) is None:
                return False
            self.config.delete(SECTION)
        else:
            if url == self.url:
                return False
            self.config.set(SECTION, {"url": url})
        self._sync()
        return True

    def _sync(self) -> str | None:
        """The configured address; if it is not the one the memory state belongs to (set_url, a restore, a removal),
        drop the old plan, error and back-off and the disk cache. The next download waits for the one-minute gap
        after the last one, so saving addresses back and forth never makes the Pi hammer a feed."""
        url = self.url
        fp = _fingerprint(url) if url is not None else None
        with self._lock:
            if fp == self._bound:
                return url
            self._bound = fp
            self._snap, self._error, self._failures, self._forced = Snapshot(), None, 0, False
            self._last_attempt = None
            last = self._last_download
            self._next_try = 0.0 if last is None else last + MANUAL_MIN_GAP_S
            self.cache.clear()            # under the lock: a refresh of the old feed cannot write in between
        self._wake.set()
        return url

    # ---- status and queries (memory only) ----------------------------------
    def _stale(self, s: Snapshot) -> bool:
        return s.fetched_at is None or self.clock() - s.fetched_at > STALE_S

    def status(self) -> dict:
        url = self._sync()
        with self._lock:
            s, err, last, nxt = self._snap, self._error, self._last_attempt, self._next_try
        return {"configured": url is not None, "url": "set" if url else None, "host": host_of(url),
                "last_fetch": _iso(s.fetched_at), "last_attempt": _iso(last), "error": err,
                "window_from": s.window_from, "window_to": s.window_to, "events": len(s.events),
                "skipped": s.skipped, "truncated": s.truncated, "stale": self._stale(s),
                "next_try": _iso(nxt) if nxt > self.clock() else None}

    def day(self, day: dt.date) -> dict:
        self._sync()
        with self._lock:
            s = self._snap if self._snap.source == self._bound else Snapshot()
        start, end = _midnight(day), _midnight(day + dt.timedelta(days=1))
        covered = bool(s.window_from and s.window_to and s.window_from <= day.isoformat() < s.window_to)
        entries = [self._entry(e) for e in s.events if _overlaps(e, start, end)]
        return {"date": day.isoformat(), "configured": self._bound is not None, "covered": covered, "stale": self._stale(s),
                "entries": self.overlay(day, entries) if self.overlay else entries}

    def _entry(self, e: Event) -> dict:
        c = classify(e.title, self.aliases)
        faceoff = None
        if c.faceoff:
            h, m = map(int, c.faceoff.split(":"))
            at = e.start.replace(hour=h, minute=m, second=0, microsecond=0)
            if e.start - at > dt.timedelta(hours=12):      # a slot that begins before midnight, the game after it (#420)
                at += dt.timedelta(days=1)
            faceoff = at.isoformat()
        return {"title": e.title, "start": e.start.isoformat(), "end": e.end.isoformat(), "all_day": e.all_day,
                "type": c.type, "mode_kind": c.mode_kind, "mode": c.mode, "highlight": c.highlight,
                "age_class": c.age_class, "home": c.home, "away": c.away,
                "home_text": c.home_text, "away_text": c.away_text, "teams": c.teams, "faceoff": faceoff}

    # ---- refresh -----------------------------------------------------------
    def request_refresh(self) -> bool:
        """Wake the thread for a fetch now. False when the last download (of any feed) was less than a minute ago: a
        hammering client never makes the Pi hammer the feed."""
        if self._sync() is None:
            return False
        with self._lock:
            last = self._last_download
            if last is not None and self.clock() - last < MANUAL_MIN_GAP_S:
                return False
            self._forced = True
        self._wake.set()
        return True

    def _due(self) -> bool:
        if self._sync() is None:
            return False
        now = self.clock()
        with self._lock:
            if self._forced or not self._started:
                return True
            if now < self._next_try:
                return False
            return self._snap.fetched_at is None or now - self._snap.fetched_at >= REFRESH_S

    def refresh(self) -> bool:
        """One download plus parse (the thread calls this; tests call it directly). True on success."""
        url = self._sync()
        if url is None:
            return False
        fp = _fingerprint(url)
        with self._refresh_lock:
            now = self.clock()
            with self._lock:
                self._started, self._forced, self._last_attempt, self._last_download = True, False, now, now
            today = dt.datetime.fromtimestamp(now, TZ).date()
            wfrom, wto = today - dt.timedelta(days=1), today + dt.timedelta(days=WINDOW_DAYS)
            try:
                got = self.fetcher(url)       # unconditional: the window is recomputed from every download
                parsed = self.parser.parse(got.data, _midnight(wfrom), _midnight(wto))     # child process
                new = Snapshot(parsed.events, self.clock(), wfrom.isoformat(), wto.isoformat(), fp, parsed.skipped,
                               parsed.truncated)
            except (FetchError, FeedError) as e:
                if self._stop.is_set():       # shutdown killed the child parser: not a failure of the feed
                    return False
                self._failed(url, fp, e.reason if isinstance(e, FetchError) else str(e), getattr(e, "refused", False))
                return False
            except Exception as e:       # never kill the thread, never quote the exception text
                self._failed(url, fp, f"unexpected error ({type(e).__name__})")
                return False
            with self._lock:
                if self._bound != fp:         # the feed was changed meanwhile: this answer belongs to the old one
                    return False
                self._snap, self._error, self._failures, self._next_try = new, None, 0, 0.0
                self.cache.save(new)          # under the lock with the check above: never after an address change
            log.info("eisplan refresh: %d events in the window %s to %s, %d malformed left out", len(new.events),
                     new.window_from, new.window_to, new.skipped)
            return True

    def _failed(self, url: str, fp: str, reason: str, refused: bool = False) -> None:
        reason = redact(reason, url)
        with self._lock:
            if self._bound != fp:             # the feed was changed meanwhile: not this feed's failure
                return
            self._failures += 1
            wait = BACKOFF_MAX_S if refused else min(BACKOFF_FIRST_S * 2 ** (self._failures - 1), BACKOFF_MAX_S)
            self._error, self._next_try = reason, self.clock() + wait
        log.warning("eisplan refresh failed: %s (next try in %d min)", reason, wait // 60)

    # ---- thread ------------------------------------------------------------
    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="eisplan", daemon=True)
            self._thread.start()

    def close(self, timeout: float = 5.0) -> None:
        """Stop the thread; waits at most ``timeout`` (a download in progress ends on its own deadline, a running
        child parser is killed, the thread is a daemon). The server calls this off the event loop, after the game state
        is saved."""
        self._stop.set()
        self._wake.set()
        self.parser.close()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                if self._due():
                    self.refresh()
            except Exception:
                log.exception("eisplan thread")
            self._wake.wait(TICK_S)
            self._wake.clear()


def _overlaps(e: Event, start: dt.datetime, end: dt.datetime) -> bool:
    if e.end <= e.start:
        return start <= e.start < end
    return e.start < end and e.end > start
