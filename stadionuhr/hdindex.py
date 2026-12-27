"""Hockeydata teams on the clock, fetched per league on demand and cached (<data>/hd-teams.json, atomic writes).

hockeydata has no team search, so the picker works per league (division): the league list is the bundled catalogue
(stadionuhr/data/hd-divisions.json, offline), opening a league fetches its teams once, and the teams of every league
that was ever opened are cached and also found by the local search.

COST (the only requests this module makes, nothing runs in the background, there is no timer and no refresh):
  * 1 request per league the first time it is opened (Standings; Schedule as a fallback when Standings has no rows,
    so 2 at most), never again until the operator presses "Liste aktualisieren" in the league view. A league that was
    opened is used from the cache without any age limit.
  * 1 request per team logo, the first time it is shown or picked (cached in <data>/hd-logos, also "no logo").
  * Cache ceiling: MAX_LEAGUES leagues (least recently used goes first), MAX_LOGOS logo files.
  * A 429, a 5xx with Retry-After or a timeout stops at once and no further request is made before Retry-After
    (default 60 s, at most 15 minutes; seconds or an HTTP date) has passed. A 5xx without Retry-After fails only that
    request: the league tries its Schedule, other leagues are not blocked (#247).
  * No lock is held across a request: a league or a logo that is being fetched is an in-flight marker, a second caller of
    the same one waits for that answer, everything else (search, other leagues, other logos) goes on.
  * Timeouts: 10 s per request, bodies at most 4 MB (data) and 200 KB (logo). One summary log line per league load,
    counts only; no log line per request.
  * "Testen" in Admin (``test_key``): 1 Standings request of one league, at most once per KEY_TEST_INTERVAL_S, and
    only when there is a key; it honours the same Retry-After back-off.

Backends: "hockeydata" calls api.hockeydata.net directly with a key: the one set in Admin, else the environment
variable STADIONUHR_HD_KEY, else the public DEB key ``HOCKEYDATA_API_KEY`` (stadionuhr/hdkey.py, read on every use);
"hockeyonline" uses hockey-online's public keyless routes (base URL configurable). It is the fallback when the key is
empty or hockeydata rejects it (401, 403, or an envelope that says the key is wrong); a rejection holds for that key
only, a new key is tried again. The key is never logged and never part of an error message. Hosts are allowlisted: only the two configured hosts are ever contacted, redirects are not followed.
"""
from __future__ import annotations

import contextlib
import datetime
import email.utils
import errno
import http.client
import json
import logging
import os
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlencode, urlsplit

from . import crests
from .config import atomic_write_json
from .teams import fold, rank

log = logging.getLogger(__name__)

HOCKEYDATA_API_KEY = ""          # the public DEB key; the owner provides it, STADIONUHR_HD_KEY overrides it
HD_DATA = "https://api.hockeydata.net/data/ebel/"
HD_LOGO = "https://api.hockeydata.net/img/icehockey/ebel/team-logos/"
HD_REFERER = "deb-online.live"
DEFAULT_HO_BASE = "https://my.hockeyonline.app"
HO_BASE_ENV = "STADIONUHR_HO_BASE"


def explicit_ho_base() -> str | None:
    """The base the operator set in STADIONUHR_HO_BASE (a staging e2e), else None."""
    return os.environ.get(HO_BASE_ENV, "").strip() or None


def ho_base() -> str:
    """The one hockey-online base of this device: STADIONUHR_HO_BASE when set, else production. Every hockey-online
    request (reads, hdindex, relay, enrollment, offers) takes its base from here."""
    return explicit_ho_base() or DEFAULT_HO_BASE
SCHEDULE_OPTIONS = '{"semantic":true,"noScorers":true}'

MAX_LEAGUES = 100
MAX_LOGOS = 300
REQUEST_TIMEOUT = 10.0
MAX_DATA_BYTES = 4 * 1024 * 1024
MAX_LOGO_BYTES = 200 * 1024
MIN_LOGO_BYTES = 200             # hockeydata answers its "no logo" placeholder (95 bytes) as an image
DEFAULT_RETRY_S = 60.0
LOGO_FAIL_S = 60.0               # a failed logo request is not repeated for this long (per logo URL)
KEY_TEST_INTERVAL_S = 10.0       # "Testen" in Admin: at most one request per this many seconds
MAX_RETRY_S = 900.0
DIVISIONS_FILE = Path(__file__).parent / "data" / "hd-divisions.json"
# federation code -> region word, searchable ("Landesliga Bayern"); only what is certain
REGIONS = {"BEV": "Bayern", "EBW": "Baden-Württemberg", "HES": "Hessen", "NEV": "Niedersachsen", "NRW": "Nordrhein-Westfalen",
           "RLP": "Rheinland-Pfalz"}
_LOGO_ID = re.compile(r"^[1-9][0-9]{0,8}$")

# What the operator reads in the panel (German, specific, never the text or number of an OS error): {server} is
# "hockeydata" or "hockey-online" (server_label).
MSG_OFFLINE = "Keine Internetverbindung: {server} ist nicht erreichbar. Bereits geladene Ligen bleiben verfügbar."
MSG_TIMEOUT = "Zeitüberschreitung: {server} hat nicht innerhalb von {seconds} s geantwortet"
MSG_TLS = "Sichere Verbindung zu {server} fehlgeschlagen (Zertifikat ungültig; stimmt die Uhrzeit des Geräts?)"
MSG_BROKEN = "Verbindung zu {server} unterbrochen, bitte erneut versuchen"
MSG_STATUS = "{server} antwortet mit HTTP-Status {status}"
MSG_BUSY = "{server} ist ausgelastet (HTTP-Status 429), bitte später erneut versuchen"
MSG_DOWN = "{server} meldet einen Serverfehler (HTTP-Status {status}), bitte später erneut versuchen"
MSG_BLOCKED = "{server} ist ausgelastet, bitte in {seconds} s erneut versuchen"
# a league that left the catalogue or that hockey-online no longer answers (#547)
MSG_LEAGUE_GONE = "Diese Liga gibt es nicht mehr. Bitte eine andere Liga wählen."
# connect errors that mean "no way out": no network, no route, nothing listening (a captive or dead uplink)
_OFFLINE_ERRNOS = frozenset(getattr(errno, n) for n in (
    "ECONNREFUSED", "ENETUNREACH", "EHOSTUNREACH", "ENETDOWN", "EHOSTDOWN", "EADDRNOTAVAIL") if hasattr(errno, n))


def server_label(url: str) -> str:
    """The name of the service of ``url`` for a message: hockeydata or hockey-online."""
    return "hockeydata" if (urlsplit(url).hostname or "").lower().endswith("hockeydata.net") else "hockey-online"


class HdError(Exception):
    """Carries an HTTP status for the API and a (German) message for the operator."""

    def __init__(self, status: int, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.status, self.message, self.retry_after = status, message, retry_after


class HdTimeout(HdError):
    """A request that ran into its timeout: counts as a failure for the back-off."""

    def __init__(self, message: str):
        super().__init__(504, message)


class HdUpstream(HdError):
    """A 5xx without Retry-After: the service failed this one request. Nothing is blocked; the league tries its
    other source (Standings, then Schedule) and other leagues go on."""

    def __init__(self, message: str):
        super().__init__(502, message)


def _offline(server: str) -> HdError:
    return HdError(503, MSG_OFFLINE.format(server=server))


def _timeout(server: str) -> HdTimeout:
    return HdTimeout(MSG_TIMEOUT.format(server=server, seconds=int(REQUEST_TIMEOUT)))


def transport_error(e: BaseException, server: str) -> HdError:
    """The operator's message for a failed connect or read: offline, timeout, certificate, else "interrupted". The
    errno text never reaches the panel (#247: "[Errno 9] Bad file descriptor")."""
    if isinstance(e, TimeoutError):
        return _timeout(server)
    if isinstance(e, ssl.SSLCertVerificationError):
        return HdError(502, MSG_TLS.format(server=server))
    if isinstance(e, (socket.gaierror, ConnectionRefusedError)) or getattr(e, "errno", None) in _OFFLINE_ERRNOS:
        return _offline(server)
    return HdError(502, MSG_BROKEN.format(server=server))


def parse_retry_after(value: str | None, now: float | None = None) -> float | None:
    """Seconds from a Retry-After header (a number of seconds or an HTTP date), at most MAX_RETRY_S; None when it is
    missing or unreadable."""
    value = (value or "").strip()
    if not value:
        return None
    if value.isdigit():
        return min(float(value), MAX_RETRY_S)
    try:
        when = email.utils.parsedate_to_datetime(value)
        if when.tzinfo is None:                       # "-0000" (or no zone) gives a naive datetime: it is UTC
            when = when.replace(tzinfo=datetime.timezone.utc)
        when = when.timestamp()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    return min(max(0.0, when - (time.time() if now is None else now)), MAX_RETRY_S)


class _Flight:
    """One request in flight: later callers of the same thing wait on ``done`` and take its outcome."""

    def __init__(self):
        self.done, self.result, self.error = threading.Event(), None, None

    def outcome(self):
        """Waits for the leader. Its error is raised here too (an HdError as it is, anything else wrapped in one, so a
        waiter never gets None for a failure and never re-raises a KeyboardInterrupt of another thread)."""
        self.done.wait()
        if isinstance(self.error, HdError):
            raise self.error
        if self.error is not None:
            raise HdError(502, "Abruf fehlgeschlagen") from self.error
        return self.result


class Resp(NamedTuple):
    status: int
    retry_after: float | None
    body: bytes


class HdHttp:
    """One GET to an allowlisted host, with the crest fetch rules: the host is resolved here and must be public, the
    connection goes to the checked address, no redirect is followed, body size capped. ``connect`` and ``resolver``
    are injectable for tests."""

    def __init__(self, hosts: set[str], *, resolver=socket.getaddrinfo, connect: Callable = crests.real_connect):
        self.hosts, self.resolver, self.connect = {h.lower() for h in hosts if h}, resolver, connect

    def __call__(self, url: str, headers: dict[str, str] | None = None, max_bytes: int = MAX_DATA_BYTES) -> Resp:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or host not in self.hosts:
            raise HdError(400, "Server nicht erlaubt")
        port = parts.port or (443 if parts.scheme == "https" else 80)
        server = server_label(url)
        try:
            ip = crests.resolve_public(host, port, self.resolver)
            path = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
            resp = self.connect(parts.scheme, host, ip, port, path, REQUEST_TIMEOUT, **({"headers": headers} if headers else {}))
        except crests.FetchError as e:
            if e.status == 504:
                raise _timeout(server) from e
            if isinstance(e.__cause__, OSError):             # the name lookup failed: no DNS, no network
                raise _offline(server) from e
            raise HdError(502, e.message) from e
        except (OSError, http.client.HTTPException) as e:   # TimeoutError is an OSError
            raise transport_error(e, server) from e
        try:
            retry_after = parse_retry_after(resp.getheader("Retry-After"))
            if resp.status != 200:
                return Resp(resp.status, retry_after, b"")
            buf = bytearray()
            while True:
                try:
                    chunk = resp.read(16384)
                except (OSError, http.client.HTTPException) as e:
                    raise transport_error(e, server) from e
                if not chunk:
                    declared = resp.getheader("Content-Length")
                    if declared and declared.isdigit() and len(buf) < int(declared):      # cut short: never cached
                        raise HdError(502, MSG_BROKEN.format(server=server))
                    return Resp(200, retry_after, bytes(buf))
                buf += chunk
                if len(buf) > max_bytes:
                    raise HdError(502, f"Antwort von {server} zu groß")
        finally:
            for closer in (getattr(resp, "close", None), getattr(resp, "close_conn", None)):
                if closer:
                    with contextlib.suppress(Exception):
                        closer()


def _complete_png(b: bytes) -> bool:
    """A PNG that starts with the signature and ends with the IEND chunk (length 0, type, CRC)."""
    return b.startswith(b"\x89PNG\r\n\x1a\n") and b.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")


def _text(v: object) -> str:
    if isinstance(v, dict):
        v = v.get("value")
    return " ".join(str(v).split()) if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


def _team(tid: object, long: object, short: object) -> dict | None:
    """One team: id, long name, short name. The short name is only what hockeydata sent: never made up."""
    t = _text(tid)
    if not _LOGO_ID.match(t):
        return None
    name, sh = _text(long), _text(short)
    name = name or sh
    if not name:
        return None
    return {"id": int(t), "name": name, "short": "" if fold(sh) == fold(name) else sh}


def _rows(data: object) -> list:
    rows = data if isinstance(data, list) else (data or {}).get("rows") if isinstance(data, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def teams_of_standings(data: object) -> list[dict]:
    """hockeydata Standings rows: teamId (or id), teamLongname (or teamName), teamShortname."""
    return [t for r in _rows(data)
            if (t := _team(r.get("teamId", r.get("id")), r.get("teamLongname") or r.get("teamName"), r.get("teamShortname")))]


def teams_of_schedule(data: object) -> list[dict]:
    """hockeydata Schedule rows: homeTeamId / homeTeamLongName / homeTeamShortName and the same for away."""
    out = []
    for r in _rows(data):
        for side in ("home", "away"):
            t = _team(r.get(f"{side}TeamId"), r.get(f"{side}TeamLongName"), r.get(f"{side}TeamShortName"))
            if t:
                out.append(t)
    return out


def _distinct(teams: list[dict]) -> list[dict]:
    seen, out = set(), []
    for t in teams:
        if t["id"] not in seen:
            seen.add(t["id"])
            out.append(t)
    return sorted(out, key=lambda t: fold(t["name"]))


def _ref(v: object) -> dict | None:
    return _team(v.get("id"), v.get("name"), v.get("shortName")) if isinstance(v, dict) else None


def _ho_games(d: object) -> list[dict]:
    """The games of a hockey-online schedule value; anything but a list of objects is no games."""
    games = d.get("games") if isinstance(d, dict) else None
    return [g for g in games if isinstance(g, dict)] if isinstance(games, list) else []


class _KeyRejected(Exception):
    pass


class HdIndex:
    def __init__(self, path: Path | None = None, *, key: str | None = None, ho_base: str | None = None,
                 http: Callable[..., Resp] | None = None, clock: Callable[[], float] = time.time,
                 logo_dir: Path | None = None, divisions_file: Path = DIVISIONS_FILE,
                 key_source: Callable[[], str] | None = None):
        """``key_source`` (server.py: the Admin key by precedence, stadionuhr/hdkey.py) is asked on every use; without
        it ``key`` is used, else the environment variable or the built-in key."""
        self.path = Path(path) if path else None
        self.logo_dir = Path(logo_dir) if logo_dir else None
        self._fixed_key, self._key_source = key, key_source
        self._rejected_key: str | None = None           # the key hockeydata refused; a different key is tried again
        self._last_test = float("-inf")
        self.ho_base = (ho_base or globals()["ho_base"]()).rstrip("/")
        ho_host = urlsplit(self.ho_base).hostname or ""
        self.http = http or HdHttp({"api.hockeydata.net", ho_host})
        self.clock = clock
        self.blocked_until = 0.0
        self._lock = threading.RLock()                  # short critical sections only, never held across a request
        self._logo_lock = threading.Lock()
        self._flights: dict[str, _Flight] = {}          # league id -> fetch in flight (under _lock)
        self._logo_flights: dict[int, _Flight] = {}     # team id -> logo request in flight (under _logo_lock)
        self._leagues: dict[str, dict] = {}
        self._logo_mem: dict[int, bytes | None] = {}
        self._logo_failed: dict[str, tuple[float, HdError]] = {}   # logo URL -> (until, error) (under _logo_lock)
        self._div = self._load_divisions(divisions_file)
        self._load()

    # ---- key -------------------------------------------------------------------------------------------
    @property
    def key(self) -> str:
        if self._key_source is not None:
            return self._key_source() or ""
        if self._fixed_key is not None:
            return self._fixed_key
        return os.environ.get("STADIONUHR_HD_KEY") or HOCKEYDATA_API_KEY

    @property
    def key_rejected(self) -> bool:
        """hockeydata refused the current key (the picker then uses hockey-online until the key changes)."""
        return self._rejected_key is not None and self._rejected_key == self.key

    @key_rejected.setter
    def key_rejected(self, value: bool) -> None:
        self._rejected_key = self.key if value else None

    def test_key(self) -> dict:
        """"Testen" in Admin: one Standings request of the first league of the catalogue with the current key.
        ``{"ok": bool, "code": ...}``, code one of ok, rejected, no_key, busy (429 or a standing Retry-After),
        unreachable (any other failure), too_soon (KEY_TEST_INTERVAL_S). Never the key and never the text of a
        transport error (it could describe the request). The outcome updates ``key_rejected``."""
        key = self.key
        if not key:
            return {"ok": False, "code": "no_key"}
        with self._lock:
            now = time.monotonic()                      # immune to wall-clock jumps (NTP, manual set)
            if now - self._last_test < KEY_TEST_INTERVAL_S:
                return {"ok": False, "code": "too_soon"}
            self._last_test = now
        did = next(iter(self._div), None)
        if did is None:
            return {"ok": False, "code": "unreachable"}
        try:
            self._hd_get("Standings", did, key)
        except _KeyRejected:
            self._rejected_key = key
            log.warning("hockeydata key test: the key was rejected")
            return {"ok": False, "code": "rejected"}
        except HdError as e:
            log.warning("hockeydata key test failed (HTTP status %s)", e.status)
            return {"ok": False, "code": "busy" if e.status == 429 else "unreachable"}
        if self._rejected_key == key:
            self._rejected_key = None
        return {"ok": True, "code": "ok"}

    # ---- catalogue (offline) ---------------------------------------------------------------------------
    @staticmethod
    def _load_divisions(path: Path) -> dict[int, dict]:
        out: dict[int, dict] = {}
        try:
            comps = json.loads(path.read_text(encoding="utf-8"))["competitions"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.error("unreadable division catalogue %s (%s)", path, e)
            return out
        for c in comps:
            for did, name in c["divisions"]:
                label = c["competition"] if fold(name) == fold(c["competition"]) else f"{c['competition']} · {name}"
                sub = " · ".join(x for x in (c.get("ageClass"), c.get("federation"), c.get("season")) if x)
                out[int(did)] = {"id": int(did), "label": label, "sub": sub, "search": fold(" ".join(
                    x for x in (c["competition"], name, c.get("ageClass"), c.get("federation"),
                                                      REGIONS.get(c.get("federation") or "")) if x))}
        return out

    def search_leagues(self, q: str = "", limit: int = 60) -> list[dict]:
        """Leagues whose competition, division, age class or federation matches every word of ``q``."""
        words = fold(q).split()
        rows = [d for d in self._div.values() if all(w in d["search"] for w in words)]
        if words:       # a label starting with the query comes first
            rows.sort(key=lambda d: (not fold(d["label"]).startswith(words[0]), d["label"]))
        return [{"id": d["id"], "label": d["label"], "sub": d["sub"], "cached": str(d["id"]) in self._leagues}
                for d in rows[:limit]]

    def league_info(self, did: int) -> dict | None:
        d = self._div.get(did)
        return {"id": d["id"], "label": d["label"], "sub": d["sub"]} if d else None

    # ---- cache file ------------------------------------------------------------------------------------
    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            leagues = json.loads(self.path.read_text(encoding="utf-8")).get("leagues", {})
            for k, v in leagues.items():
                teams = [t for t in (_team(x.get("id"), x.get("name"), x.get("short")) for x in v["teams"]) if t]
                if k.isdigit() and teams:
                    self._leagues[k] = {"fetched_at": float(v.get("fetched_at", 0)), "used_at": float(v.get("used_at", 0)),
                                        "teams": teams}
        except (OSError, ValueError, AttributeError, TypeError, KeyError) as e:
            log.error("unreadable hockeydata cache %s (%s), starting empty", self.path, e)
            self._leagues = {}

    def _save(self) -> None:
        if self.path is not None:
            atomic_write_json(self.path, {"version": 1, "leagues": self._leagues})

    def _prune(self, keep: str) -> None:
        for k in sorted((k for k in self._leagues if k != keep), key=lambda k: self._leagues[k]["used_at"]):
            if len(self._leagues) <= MAX_LEAGUES:
                break
            del self._leagues[k]

    # ---- league ----------------------------------------------------------------------------------------
    def league(self, did: int, *, refresh: bool = False) -> dict:
        """The teams of a league: from the cache when it was opened before (any age), else one fetch. ``refresh``
        forces the fetch ("Liste aktualisieren"). If the fetch fails, an old cached list is still returned
        (``stale`` true) unless it was a forced refresh."""
        info = self.league_info(did)
        if info is None:
            raise HdError(404, MSG_LEAGUE_GONE)
        key = str(did)
        with self._lock:
            held = self._leagues.get(key)
            if held and not refresh:
                held["used_at"] = self.clock()
                return {**info, "teams": held["teams"], "fetched_at": held["fetched_at"], "cached": True}
            flight = self._flights.get(key)
            if flight is None:
                flight = self._flights[key] = _Flight()
                leader = True
            else:
                leader = False
        if not leader:                                  # the same league is being fetched: take that answer
            result = flight.outcome()
            if refresh:                                 # a refresh that joined still forgets the "no logo" answers
                self._clear_no_logo(result["teams"])
            return result
        try:
            teams, via, n = self._fetch_league(did)
            now = self.clock()
            with self._lock:
                self._leagues[key] = {"fetched_at": now, "used_at": now, "teams": teams}
                self._prune(key)
                self._save()
            if refresh:
                self._clear_no_logo(teams)
            log.info("hockeydata league %s: %d teams via %s, %d requests", did, len(teams), via, n)
            flight.result = {**info, "teams": teams, "fetched_at": now, "cached": False}
            return flight.result
        except BaseException as e:
            flight.error = e
            raise
        finally:
            with self._lock:
                self._flights.pop(key, None)
            flight.done.set()

    def _fetch_league(self, did: int) -> tuple[list[dict], str, int]:
        requests, failed = 0, None
        for service, parse, ho_path, ho_parse in (
                ("Standings", teams_of_standings, f"/api/hd/v1/divisions/{did}/standings",
                 lambda d: [t for r in _rows(d) if (t := _ref(r.get("team")))]),
                ("Schedule", teams_of_schedule, f"/api/hd/v1/divisions/{did}/schedule",
                 lambda d: [t for g in _ho_games(d) for t in (_ref(g.get("home")), _ref(g.get("away"))) if t])):
            data, via = None, "hockeyonline"
            key = self.key
            try:
                if key and key != self._rejected_key:
                    try:
                        requests += 1
                        data, via = self._hd_get(service, did, key), "hockeydata"
                    except _KeyRejected:
                        self._rejected_key = key
                        log.warning("hockeydata rejected the key, using hockey-online")
                if via == "hockeyonline":
                    requests += 1
                    data = self._get_json(self.ho_base + ho_path)
                    if isinstance(data, dict) and "data" in data:      # the gateway answers {"data": ..., "meta": ...}
                        data = data["data"]
            except HdUpstream as e:                     # this source of this league failed: try the next one
                failed = e
                continue
            teams = _distinct((parse if via == "hockeydata" else ho_parse)(data))
            if teams:
                return teams, via, requests
        if failed is not None:
            raise failed
        raise HdError(404, "Diese Liga hat keine Mannschaften")

    def _hd_get(self, service: str, did: int, key: str) -> object:
        q = [("apiKey", key), ("sport", "icehockey"), ("divisionId", str(did)), ("lang", "de"),
             ("referer", HD_REFERER), ("timestamp", str(int(self.clock() * 1000)))]
        if service == "Schedule":
            q.append(("widgetOptions", SCHEDULE_OPTIONS))
        r = self._send(f"{HD_DATA}{service}?{urlencode(q)}", {"Accept": "application/json", "Referer": HD_REFERER})
        if r.status in (401, 403):
            raise _KeyRejected
        payload = self._json(r)
        if not isinstance(payload, dict) or not isinstance(payload.get("statusId"), int):
            raise HdError(502, "Unerwartete Antwort")
        if payload["statusId"] == 3 or re.search(r"api\s*key", str(payload.get("statusMsg") or ""), re.IGNORECASE):
            raise _KeyRejected
        if payload["statusId"] <= 0:
            raise HdError(502, "Der Server meldet einen Fehler")
        return payload.get("data")

    def _get_json(self, url: str) -> object:
        return self._json(self._send(url, {"Accept": "application/json"}))

    @staticmethod
    def _json(r: Resp) -> object:
        try:
            return json.loads(r.body.decode("utf-8"))
        except ValueError as e:
            raise HdError(502, "Unerwartete Antwort") from e

    def _send(self, url: str, headers: dict[str, str], max_bytes: int = MAX_DATA_BYTES) -> Resp:
        """The one place that sends: honours a standing Retry-After; a 429, a 5xx with Retry-After (an explicit
        overload) or a timeout blocks every request until then; a 5xx without Retry-After fails this request only
        (HdUpstream); 404 is an answer; 401/403 is passed on only from hockeydata (a key problem)."""
        now = self.clock()
        server = server_label(url)
        if now < self.blocked_until:
            wait = self.blocked_until - now
            raise HdError(429, MSG_BLOCKED.format(server=server, seconds=max(1, int(wait + 0.999))), wait)
        try:
            r = self.http(url, headers, max_bytes)
        except (HdTimeout, TimeoutError) as e:
            self.blocked_until = max(self.blocked_until, now + DEFAULT_RETRY_S)
            if isinstance(e, HdTimeout):
                raise
            raise _timeout(server) from e
        if r.status == 429 or (r.status >= 500 and r.retry_after is not None):
            wait = min(r.retry_after if r.retry_after is not None else DEFAULT_RETRY_S, MAX_RETRY_S)
            self.blocked_until = now + wait
            if r.status == 429:
                raise HdError(429, MSG_BUSY.format(server=server), wait)
            raise HdError(502, MSG_DOWN.format(server=server, status=r.status), wait)
        if r.status >= 500:
            raise HdUpstream(MSG_DOWN.format(server=server, status=r.status))
        if r.status == 200 or (r.status in (401, 403) and server == "hockeydata"):
            return r
        if r.status == 404:
            return Resp(404, None, b"null")
        raise HdError(502, MSG_STATUS.format(server=server, status=r.status))

    # ---- search over the cache -------------------------------------------------------------------------
    def team(self, tid: int) -> dict | None:
        with self._lock:
            for v in self._leagues.values():
                for t in v["teams"]:
                    if t["id"] == tid:
                        return dict(t)
        return None

    def search(self, q: str = "", limit: int = 30) -> list[dict]:
        """Cached teams (all opened leagues, one row per team id) matching ``q``, each with its leagues. No empty
        query: the picker lists the local library first and only searches here when something was typed."""
        q = fold(q)
        if not q:
            return []
        rows: dict[int, dict] = {}
        with self._lock:
            for k, v in self._leagues.items():
                label = (self.league_info(int(k)) or {}).get("label", "")
                for t in v["teams"]:
                    row = rows.setdefault(t["id"], {**t, "leagues": []})
                    if label and label not in row["leagues"]:
                        row["leagues"].append(label)
        out = [(r, e) for e in rows.values() if (r := rank(q, e["name"], e["short"])) is not None]
        return [e for _, e in sorted(out, key=lambda x: (x[0], fold(x[1]["name"])))][:limit]

    # ---- logos -----------------------------------------------------------------------------------------
    def _logo_file(self, tid: int, ext: str) -> Path | None:
        return None if self.logo_dir is None else self.logo_dir / f"{tid}.{ext}"

    def _clear_no_logo(self, teams: list[dict]) -> None:
        """"Liste aktualisieren" also forgets the "no logo" answers of the teams of that league."""
        with self._logo_lock:
            for t in teams:
                none = self._logo_file(t["id"], "none")
                if none is not None:
                    none.unlink(missing_ok=True)
                if self._logo_mem.get(t["id"], 1) is None:
                    del self._logo_mem[t["id"]]

    def logo(self, tid: int) -> bytes | None:
        """The PNG logo of a team, or None when it has none. One request the first time, then from the cache (also
        the answer "none", which only a 404 or a placeholder-sized body gives). The cache lock is not held across the
        request: one request per team id at a time, other teams go on."""
        if tid < 1 or tid > 999_999_999:
            return None
        with self._logo_lock:
            png, none = self._logo_file(tid, "png"), self._logo_file(tid, "none")
            if png is not None and png.exists():
                cached = png.read_bytes()
                if _complete_png(cached):
                    os.utime(png)
                    return cached
                png.unlink(missing_ok=True)             # damaged (cut short, bad write): fetched again below
            if none is not None and none.exists():
                return None
            if tid in self._logo_mem:
                return self._logo_mem[tid]
            flight = self._logo_flights.get(tid)
            leader = flight is None
            if leader:
                flight = self._logo_flights[tid] = _Flight()
        if not leader:
            return flight.outcome()
        try:
            data = self._fetch_logo(tid)
            with self._logo_lock:
                if self.logo_dir is None:
                    self._logo_mem[tid] = data
                    while len(self._logo_mem) > MAX_LOGOS:
                        del self._logo_mem[next(iter(self._logo_mem))]
                else:
                    self.logo_dir.mkdir(parents=True, exist_ok=True)
                    (png if data else none).write_bytes(data or b"")
                    self._prune_logos()
            flight.result = data
            return data
        except BaseException as e:
            flight.error = e
            raise
        finally:
            with self._logo_lock:
                self._logo_flights.pop(tid, None)
            flight.done.set()

    def _fetch_logo(self, tid: int) -> bytes | None:
        """The logo, or None for "has none" (404, or the placeholder-sized body). Anything else that is not a logo (401,
        403, an error page) is an HdError and is not remembered."""
        hd = bool(self.key) and not self.key_rejected
        url = f"{HD_LOGO}{tid}.png" if hd else f"{self.ho_base}/logos/team/{tid}.png"
        with self._logo_lock:
            failed = self._logo_failed.get(url)
            if failed is not None and self.clock() < failed[0]:
                raise failed[1]                         # failed a moment ago: no new request yet
        try:
            data = self._fetch_logo_body(url)
        except HdError as e:
            with self._logo_lock:
                now = self.clock()
                for u in [u for u, (until, _) in self._logo_failed.items() if until <= now]:
                    del self._logo_failed[u]
                self._logo_failed[url] = (now + LOGO_FAIL_S, e)
            raise
        with self._logo_lock:
            self._logo_failed.pop(url, None)
        return data

    def _fetch_logo_body(self, url: str) -> bytes | None:
        r = self._send(url, {"Accept": "image/png"}, MAX_LOGO_BYTES)
        if r.status == 404 or (r.status == 200 and len(r.body) < MIN_LOGO_BYTES):
            return None
        if r.status != 200:
            raise HdError(502, MSG_STATUS.format(server=server_label(url), status=r.status))
        if not r.body.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HdError(502, "Unerwartete Antwort")
        return r.body

    def _prune_logos(self) -> None:
        files = sorted(self.logo_dir.iterdir(), key=lambda p: p.stat().st_mtime)
        for p in files[:max(0, len(files) - MAX_LOGOS)]:
            p.unlink(missing_ok=True)

