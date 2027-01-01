"""The only place that talks to hockey-online (read only, public keyless routes).

Rules:
* one configured base (default the production app), https only, the host is resolved here and must be public, the
  connection goes to the checked address, redirects are never followed, 10 s per request;
* bodies at most 4 MB (JSON) and 1 MB (crests);
* conditional reads: the caller passes the ETag it holds, a 304 is "unchanged" and costs no parsing;
* a refused read backs off until Retry-After (else 60 s, doubled per failure in a row, at most 15 minutes) has passed;
  nothing is retried at once. A 429 (the server asks the clock to slow down) stops every request, except the one of a schedule request (the venue list
  and the league picker), which only backs off schedules, never the reads of the linked game; a 5xx or a timeout
  stops only requests of the same kind (snapshot, report, schedule, crest), so a broken crest never holds the
  snapshot back;
* every request is counted per kind (``counts``), so the read budget per game can be pinned in tests;
* no log line per request; the URL never carries anything secret (all routes here are public).

Transport: ``http(url, headers, max_bytes) -> HoResp``. Tests pass a fake (tests/ho_fakes.py); nothing in the tests
reaches the network.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import socket
import threading
import time
from collections import Counter
from collections.abc import Callable
from typing import NamedTuple
from urllib.parse import urlencode, urlsplit

from .. import crests
from ..hdindex import MSG_LEAGUE_GONE, ho_base, parse_retry_after

REQUEST_TIMEOUT = 10.0
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_CREST_BYTES = 1024 * 1024
DEFAULT_RETRY_S = 60.0
MAX_RETRY_S = 900.0


class HoResp(NamedTuple):
    status: int
    etag: str | None
    retry_after: float | None
    body: bytes


class HoError(Exception):
    """A read that gave no usable answer. ``code``: offline, busy, server, bad_answer, not_found, not_allowed,
    league_gone.
    ``message`` is German for the operator."""

    def __init__(self, code: str, message: str, retry_after: float | None = None, *, blocked: bool = False):
        super().__init__(message)
        self.code, self.message, self.retry_after = code, message, retry_after
        self.blocked = blocked                 # refused here by the back-off: nothing was sent


class HoHttp:
    """One GET to the allowlisted host with the crest fetch rules (crests.resolve_public, crests.real_connect)."""

    def __init__(self, host: str, *, resolver=socket.getaddrinfo, connect: Callable = crests.real_connect):
        self.host, self.resolver, self.connect = host.lower(), resolver, connect

    def __call__(self, url: str, headers: dict[str, str] | None = None, max_bytes: int = MAX_JSON_BYTES) -> HoResp:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or host != self.host:
            raise HoError("not_allowed", "Server nicht erlaubt")
        port = parts.port or 443
        try:
            ip = crests.resolve_public(host, port, self.resolver)
            path = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
            resp = self.connect("https", host, ip, port, path, REQUEST_TIMEOUT, headers=headers or {})
        except crests.FetchError as e:
            raise HoError("offline", e.message) from e
        except (OSError, http.client.HTTPException) as e:      # TimeoutError is an OSError
            raise HoError("offline", "HockeyOnline nicht erreichbar") from e
        try:
            etag = resp.getheader("ETag")
            retry = parse_retry_after(resp.getheader("Retry-After"))
            if resp.status != 200:
                return HoResp(resp.status, etag, retry, b"")
            buf = bytearray()
            while True:
                try:
                    chunk = resp.read(16384)
                except (OSError, http.client.HTTPException) as e:
                    raise HoError("offline", "HockeyOnline nicht erreichbar") from e
                if not chunk:
                    return HoResp(200, etag, retry, bytes(buf))
                buf += chunk
                if len(buf) > max_bytes:
                    raise HoError("bad_answer", "Antwort zu groß")
        finally:
            with contextlib.suppress(Exception):
                resp.close()


class HoClient:
    def __init__(self, base: str | None = None, *, http: Callable[..., HoResp] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.base = (base or ho_base()).rstrip("/")
        self.http = http or HoHttp(urlsplit(self.base).hostname or "")
        self.clock = clock
        self.blocked_until = 0.0               # every kind (a 429)
        self.kind_blocked: dict[str, float] = {}   # one kind (a 5xx or a timeout of that kind)
        self.failures: Counter = Counter()     # failures in a row per kind: the back-off doubles
        self.counts: Counter = Counter()       # requests sent per kind (snapshot, report, schedule, crest)
        self._mu = threading.Lock()

    # ---- the one sender ------------------------------------------------------------------------------------------
    def _send(self, kind: str, path: str, headers: dict[str, str], max_bytes: int) -> HoResp:
        now = self.clock()
        with self._mu:
            until = max(self.blocked_until, self.kind_blocked.get(kind, 0.0))
            if now < until:
                raise HoError("busy", "HockeyOnline überlastet, später erneut", until - now, blocked=True)
            self.counts[kind] += 1
        try:
            r = self.http(self.base + path, headers, max_bytes)
        except HoError as e:
            if e.code == "offline":
                self._fail(kind, now, None, every=False)
            raise
        if r.status == 429 or r.status >= 500:
            wait = self._fail(kind, now, r.retry_after, every=r.status == 429 and kind != "schedule")
            raise HoError("busy" if r.status == 429 else "server",
                          "HockeyOnline überlastet" if r.status == 429 else "HockeyOnline antwortet nicht", wait)
        with self._mu:
            self.failures[kind] = 0
        return r

    def _fail(self, kind: str, now: float, retry_after: float | None, *, every: bool) -> float:
        with self._mu:
            self.failures[kind] += 1
            n = self.failures[kind]
            wait = retry_after if retry_after is not None else DEFAULT_RETRY_S * (2 ** min(n - 1, 4))
            wait = min(max(wait, 1.0), MAX_RETRY_S)
            if every:
                self.blocked_until = max(self.blocked_until, now + wait)
            else:
                self.kind_blocked[kind] = max(self.kind_blocked.get(kind, 0.0), now + wait)
            return wait

    def forgive(self, kind: str) -> None:
        """An explicit "Aktualisieren": the back-off of one kind ends (never the one of a 429, which holds every kind)."""
        with self._mu:
            self.kind_blocked.pop(kind, None)

    def get_json(self, kind: str, path: str, etag: str | None = None) -> tuple[int, object, str | None]:
        """(status, data, etag): 200 with the parsed body, 304 unchanged (data None), 404 not found (data None)."""
        headers = {"Accept": "application/json"}
        if etag:
            headers["If-None-Match"] = etag
        r = self._send(kind, path, headers, MAX_JSON_BYTES)
        if r.status == 304:
            return 304, None, r.etag or etag
        if r.status == 404:
            return 404, None, None
        if r.status == 400 and kind == "schedule":      # the gateway's answer for a division it no longer serves (#547)
            raise HoError("league_gone", MSG_LEAGUE_GONE)
        if r.status != 200:
            raise HoError("bad_answer", f"HockeyOnline antwortet mit {r.status}")
        try:
            return 200, json.loads(r.body.decode("utf-8")), r.etag
        except (ValueError, UnicodeDecodeError) as e:
            raise HoError("bad_answer", "Unerwartete Antwort von HockeyOnline") from e

    # ---- routes (all public, read only) --------------------------------------------------------------------------
    def snapshot(self, public_id: str, etag: str | None = None):
        return self.get_json("snapshot", f"/api/live/v1/{public_id}", etag)

    def report(self, uuid: str, etag: str | None = None, division: int | None = None):
        """``division``: where the game is played, when the clock knows it (a "Gesamt" id works too). The gateway reads
        a game under its division and answers 404 for one it cannot place (#546)."""
        return self.get_json("report", f"/api/hd/v1/games/{uuid}"
                             + (("?" + urlencode({"divisionId": int(division)})) if division else ""), etag)

    def schedule(self, division: int, *, team: int | None = None, day_from: str | None = None,
                 day_to: str | None = None, etag: str | None = None):
        q = {k: v for k, v in (("teamId", team), ("from", day_from), ("to", day_to)) if v}
        return self.get_json("schedule", f"/api/hd/v1/divisions/{int(division)}/schedule"
                             + (("?" + urlencode(q)) if q else ""), etag)

    def crest_conditional(self, path: str, etag: str | None = None) -> tuple[int, bytes | None, str | None]:
        """(status, bytes, etag) of a checked logo path: 200 with the bytes, 304 unchanged (the caller holds the crest of
        ``etag``), 404 hockey-online has no logo (bytes None)."""
        headers = {"Accept": "image/png"}
        if etag:
            headers["If-None-Match"] = etag
        r = self._send("crest", path, headers, MAX_CREST_BYTES)
        if r.status == 304:
            return 304, None, r.etag or etag
        if r.status == 404:
            return 404, None, None
        if r.status != 200:
            raise HoError("bad_answer", f"HockeyOnline antwortet mit {r.status}")
        return 200, r.body, r.etag

    def crest(self, path: str) -> bytes | None:
        """The crest bytes at a checked logo path (parse.logo_path), or None when hockey-online has none (404)."""
        return self.crest_conditional(path)[1]
