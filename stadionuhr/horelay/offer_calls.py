"""The games a scorekeeper has open in HockeyOnline at this venue ("calls", StadionUhr#382; hockey-online
tk-relay-protocol section 9.12, pending on the host).

``HoCalls`` polls ``GET /api/tk/v1/devices/self/calls`` (stadionuhr/horelay/offer_client.py ``calls``) on the 10 s tick of
the offers (offer_fields.py ``discover``), never on a timer of its own and never with a sleep: the answer's ``pollS``
(20 to 300 s, default 60 s) is the earliest next poll. The caller polls only while a field is free (enrolled, allowed, no
link, no open offer), so there is no poll while a link exists, but for a parked one (#399). 404, 401 and 403 (offers
off, relay off, an older host without the route) mean no calls and no poll for ``OFF_S`` (10 minutes). Cost: at most one request every ``POLL_DEFAULT_S``
(1440 a day) while a field is free and the host answers; one every 10 minutes when it does not; none with a link.

The team names of a call come from the HockeyOnline read client (``words``, one report read by uuid), cached
``WORDS_TTL_S`` (a miss ``WORDS_MISS_S``), never from the calls answer. A call whose game is final is no candidate. The
rows are gone without a successful poll for ``STALE_S``, and a single call is ignored once its ``seenAt`` is older than
``SEEN_MAX_S`` (#402 AC4). ``seenAt`` is compared with the Pi's wall clock, so only a synchronised clock ignores a call; a
call whose age cannot be judged (``judged``) stays for one tap and is never offered by itself.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime

from ..ho.match import Candidate
from ..wallclock import TZ
from .offer_client import POLL_DEFAULT_S, OfferClient, OfferError

log = logging.getLogger(__name__)

OFF_S = 600.0            # no poll for this long after 404, 401 or 403
WORDS_TTL_S = 600.0      # a game's team names are read again after this long
WORDS_MISS_S = 60.0      # a game that could not be read is tried again after this long
STALE_S = 600.0          # the rows of a poll older than this are not shown or offered
SEEN_MAX_S = 600.0       # a call the scorekeeper's app last reported longer ago than this is ignored
AHEAD_S = 60.0           # a seenAt this far in the future: one of the two clocks is wrong, the age means nothing


def start_ms(words: dict | None) -> float | None:
    """The game's start (epoch ms) from the report's Berlin date and time, None when it names none."""
    try:
        return datetime.fromisoformat(f"{words['date']}T{words['time']}").replace(tzinfo=TZ).timestamp() * 1000
    except (TypeError, KeyError, ValueError, OverflowError):
        return None


class HoCalls:
    def __init__(self, client: OfferClient, words: Callable[[str], dict | None] | None = None, *,
                 mono: Callable[[], float] = time.monotonic):
        """``words(uuid)``: ``{home, guest, date, time, league, venue, live, final}`` of the game, or None (HockeyOnline
        read client)."""
        self.client, self._fetch, self.mono = client, words, mono
        self._mu = threading.Lock()
        self.rows: list[dict] = []           # [{uuid, field, seen_at}] of the last answer
        self.partial = False                 # the last answer had a row that could not be read
        self.next_at = 0.0                   # no poll before this (mono)
        self.off_until = 0.0
        self.last_ok = -STALE_S - 1
        self._words: dict[str, tuple[float, dict | None]] = {}   # uuid -> (valid until, words)

    def clear(self) -> bool:
        """No field is free (or the device is gone): nothing is shown. True when there was something."""
        with self._mu:
            had = bool(self.rows)
            self.rows, self.partial = [], False
        return had

    def poll(self) -> bool:
        """One poll when due. True when the rows changed. Never raises."""
        now = self.mono()
        if now < self.next_at or now < self.off_until:
            return False
        self.next_at = now + POLL_DEFAULT_S     # first, so no failure at all polls on every tick
        try:
            ans = self.client.calls()
        except OfferError as e:
            if e.code == "calls_off":
                log.info("ho calls: %s, no poll for %d s", e.status or e.code, int(OFF_S))
                self.off_until = self.next_at = now + OFF_S
                return self.clear()
            self.next_at = now + max(POLL_DEFAULT_S, min(float(e.retry_after or 0), 300.0))
            log.info("ho calls: %s", e.code)
            return False
        except Exception as e:   # noqa: BLE001 - an answer nobody thought of counts as no calls
            log.warning("ho calls: answer not read (%s)", type(e).__name__)
            return self.clear()
        self.next_at = now + ans["poll_s"]
        with self._mu:
            changed = ans["calls"] != self.rows
            self.rows, self.partial, self.last_ok = ans["calls"], bool(ans.get("partial")), now
        return changed

    def fresh_rows(self) -> list[dict]:
        with self._mu:
            return list(self.rows) if self.mono() - self.last_ok <= STALE_S else []

    @staticmethod
    def judged(row: dict, now_ms: float, synced: bool) -> bool | None:
        """The age of a call: True fresh, False too old (ignored), None not to be judged (the clock is not synchronised,
        or the call comes from the future): shown for one tap, never offered by itself."""
        age_s = (now_ms - row["seen_at"]) / 1000
        if not synced or age_s < -AHEAD_S:
            return None
        return age_s <= SEEN_MAX_S

    def prefetch(self) -> bool:
        """Reads the names of the rows' games that are not cached (the tick; at most ``MAX_CALLS`` reads, each game once
        per ``WORDS_TTL_S``). True when a name came in."""
        if self._fetch is None:
            return False
        got = False
        for row in self.fresh_rows():
            now = self.mono()
            hit = self._words.get(row["uuid"])
            if hit is not None and now < hit[0]:
                continue
            try:
                w = self._fetch(row["uuid"])
            except Exception as e:   # noqa: BLE001 - a game that cannot be read is shown without names
                log.info("ho calls: names not read (%s)", type(e).__name__)
                w = None
            self._words[row["uuid"]] = (now + (WORDS_TTL_S if w else WORDS_MISS_S), w)
            got = got or w is not None
        with self._mu:
            live = {r["uuid"] for r in self.rows}
        for u in [u for u in self._words if u not in live]:
            del self._words[u]
        return got

    def words(self, uuid: str) -> dict | None:
        hit = self._words.get(uuid)
        return hit[1] if hit else None

    def candidate(self, row: dict) -> Candidate | None:
        """A candidate for the row (None for a final game). Without names (not read yet) the sides are empty."""
        w = self.words(row["uuid"]) or {}
        if w.get("final"):
            return None
        game = {"uuid": row["uuid"], "home": {"name": w.get("home") or ""}, "guest": {"name": w.get("guest") or ""},
                "time": w.get("time") or "", "league": w.get("league") or "", "venue": w.get("venue") or "",
                "state": "live" if w.get("live") else "scheduled"}
        return Candidate(game, True, False, ("call",), None)
