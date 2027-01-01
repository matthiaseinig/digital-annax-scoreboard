"""Spielort: today's games at this rink, offered in the HockeyOnline connect sheet.

Setting (config.json section ``ho_venue``, Admin > Datenquellen): ``venue`` is free text, default "Türkheim"; several
names are separated by ``;`` or ``,``. A schedule row matches when one name, folded (case, umlauts, ß, ae/oe/ue as typed:
``teams.fold``), is contained in the folded ``venue`` of the row (HockeyData writes "Eisstadion Türkheim"). ``leagues``
are the divisions to watch, at most ``MAX_LEAGUES``.

Request budget: one conditional schedule request per watched league and day at most every ``CACHE_S`` (15 minutes), however
often the panel asks (the offers' discovery may ask for a shorter ``max_age`` while a game is expected and a field is free,
at least ``MIN_AGE_S``: stadionuhr/horelay/offer_fields.py, #322); a 304 keeps the parsed rows; a new day drops the cache; a refused read (429, 5xx, timeout) keeps the
stale rows of that league (marked ``stale``) and backs off in the client (client.py). A league that fails for any reason
(a refused read, a bad answer) never breaks the list of the others; its error is remembered for ``NEGATIVE_S`` (5 minutes)
so the league is not asked again meanwhile. Nothing is sent without leagues.
"""
from __future__ import annotations

import datetime as dt
import re
import threading
import time
from collections.abc import Callable

from .. import teams
from ..eisplan.parse import TZ
from . import parse
from .client import HoClient, HoError

SECTION = "ho_venue"
DEFAULT_VENUE = "Türkheim"
VENUE_MAX = 120
MAX_LEAGUES = 6
CACHE_S = 900.0
NEGATIVE_S = 300.0            # a failed league is not asked again for this long
MIN_AGE_S = 60.0              # the shortest max_age a caller may ask for (the gateway's edge TTL with live games)


def today_berlin() -> str:
    return dt.datetime.now(TZ).date().isoformat()


def names(text: object) -> list[str]:
    """The folded venue names of a setting text (empty entries dropped)."""
    return [f for f in (teams.fold(p) for p in re.split(r"[;,]", text if isinstance(text, str) else "")) if f]


def matches(venue_text: object, wanted: list[str]) -> bool:
    words = _words(venue_text) if isinstance(venue_text, str) else []
    return bool(words) and any(w and _contains(words, w) for w in map(_words, wanted))


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", teams.fold(text))


def _contains(words: list[str], sub: list[str]) -> bool:
    return any(words[i:i + len(sub)] == sub for i in range(len(words) - len(sub) + 1))


def _leagues(raw: object) -> list[dict]:
    out, seen = [], set()
    for item in raw if isinstance(raw, list) else []:
        i = item.get("id") if isinstance(item, dict) else None
        if isinstance(i, int) and not isinstance(i, bool) and 1 <= i <= 999_999_999 and i not in seen:
            seen.add(i)
            out.append({"id": i, "label": " ".join(str(item.get("label") or "").split())[:80]})
    return out[:MAX_LEAGUES]


def read(config) -> dict:
    sec = config.get(SECTION) if config is not None else None
    sec = sec if isinstance(sec, dict) else {}
    text = " ".join(sec.get("venue", "").split())[:VENUE_MAX] if isinstance(sec.get("venue"), str) else ""
    return {"venue": text or DEFAULT_VENUE, "leagues": _leagues(sec.get("leagues")), "default": not text}


def write(config, venue_text: str, leagues: list[dict]) -> dict:
    """Stores the setting (OSError propagates). An empty text brings the default back."""
    text = " ".join((venue_text or "").split())[:VENUE_MAX]
    leagues = _leagues(leagues)
    if text or leagues:
        config.set(SECTION, {"venue": text, "leagues": leagues})
    else:
        config.delete(SECTION)
    return read(config)


class TodayGames:
    def __init__(self, client: HoClient, *, clock: Callable[[], float] = time.monotonic,
                 today: Callable[[], str] | None = None):
        self.client, self.clock = client, clock
        self.today = today or (lambda: today_berlin())          # looked up on every call (tests patch it)
        self._cache: dict[int, dict] = {}        # division -> {day, at, etag, rows}
        self._bad: dict[int, dict] = {}          # division -> {day, until, error}: the negative cache of a failed league
        self._mu = threading.Lock()              # one refresh sequence at a time: concurrent panels cost one request

    def _league(self, division: int, day: str, max_age: float = CACHE_S) -> tuple[list[dict], HoError | None]:
        """The rows of one league and its error (None when fine). Never raises: whatever goes wrong with this league is
        its error, the cached rows (if any) stay."""
        now = self.clock()
        bad = self._bad.get(division)
        if bad and (bad["day"] != day or now >= bad["until"]):
            bad = self._bad.pop(division)
            bad = None
        if bad:
            held = self._cache.get(division)
            return (held["rows"] if held and held["day"] == day else []), bad["error"]
        try:
            return self._fetch(division, day, now, max_age)
        except HoError as e:
            err = e
        except Exception:                                   # a bad answer of one league must not break the others
            err = HoError("bad_answer", "Unerwartete Antwort von HockeyOnline")
        self._bad[division] = {"day": day, "until": now + NEGATIVE_S, "error": err}
        held = self._cache.get(division)
        return (held["rows"] if held and held["day"] == day else []), err

    def _fetch(self, division: int, day: str, now: float, max_age: float = CACHE_S) -> tuple[list[dict], None]:
        held = self._cache.get(division)
        if held and held["day"] != day:
            held = self._cache.pop(division)
            held = None
        if held and now - held["at"] < max_age:
            return held["rows"], None
        status, data, etag = self.client.schedule(division, day_from=day, day_to=day, etag=held["etag"] if held else None)
        if status == 304 and held:
            held["at"] = now
            return held["rows"], None
        rows = [g for g in parse.read_schedule(data) if g["date"] == day] if status == 200 else []
        self._cache[division] = {"day": day, "at": now, "etag": etag if status == 200 else None, "rows": rows}
        return rows, None

    def division_of(self, uuid: str) -> int | None:
        """The league whose held schedule lists the game (no request, no lock: a refresh may be on the network)."""
        uuid = uuid.lower()
        return next((division for division, held in list(self._cache.items())
                     if any(g["uuid"] == uuid for g in held["rows"])), None)

    def games(self, wanted: list[str], leagues: list[int], max_age: float = CACHE_S) -> dict:
        """{date, games, stale, errors}: today's games of the watched leagues whose venue matches ``wanted``, by start.
        HoError when every league failed and none has a cached list. ``max_age``: how old the cached rows of a league may
        be (CACHE_S at most, MIN_AGE_S at least, 0 for one forced conditional read: "Mit Hockey Online verbinden")."""
        max_age = 0.0 if max_age <= 0 else min(CACHE_S, max(MIN_AGE_S, float(max_age)))
        day = self.today()
        games, errors, cached = [], [], 0
        with self._mu:
            for division in leagues[:MAX_LEAGUES]:
                rows, err = self._league(division, day, max_age)
                if err is not None:
                    errors.append({"division": division, "code": err.code, "message": err.message,
                                   "retry_after": err.retry_after})
                    cached += division in self._cache
                games += [g for g in rows if matches(g["venue"], wanted)]
        if errors and len(errors) == len(leagues[:MAX_LEAGUES]) and not cached:
            first = errors[0]
            raise HoError(first["code"], first["message"], first["retry_after"])
        games.sort(key=lambda g: (g["start_utc"] if g["start_utc"] is not None else 10**15, g["time"], g["uuid"]))
        return {"date": day, "games": games, "stale": bool(errors), "errors": errors}
