"""The webhook of the hall light's Shelly (design decision; docs/LIGHTS.md "Webhook from the
Shelly"): the relay calls ``/api/light/hall/hook/<secret>`` on every change (Gen1 "Actions" URL, GET; Gen2 and Gen3
"Webhooks", GET or POST), so a press on the wall switch shows on the panels at once.

A webhook cannot carry a login, so it counts only when all of this holds (``check``):

* the connection comes from the Shelly's own stored address (an IPv4 literal; a host name cannot be compared, so a
  webhook is refused while the Shelly is set up by name). The peer is the socket's address: a request that carries a
  forwarding header (``X-Forwarded-For``, ``Forwarded``, ``X-Real-IP``) is refused, because uvicorn rewrites the peer
  from ``X-Forwarded-For`` for a loopback connection and the Shelly never sends one;
* the path carries the secret made in Admin > Licht (``rotate``: 32 random bytes, 43 URL-safe characters, shown once as
  the full URL; only its SHA-256 is kept, ``shelly_hook`` in config.json, a backup secret). Compared in constant time.
  It is never logged: this module logs only the reason of a refusal, and uvicorn's access log masks any run of 32 or
  more URL-safe characters (auth.redact_override);
* the rate limit has room: accepted calls ``OK_BURST`` at once, then ``OK_RATE`` per second; refused calls have their
  own bucket (``BAD_BURST``, ``BAD_RATE``), so a guessing loop cannot starve the real Shelly. Over the limit: 429; a
  valid call over the limit still schedules the (coalesced) re-read, so the state after the last webhook is always read.

What a webhook says is only a hint and is never read: an accepted one reads the relay again with the hardened client
(shelly.ShellyController.status, its deadline and its lock) on one background thread, after the answer went back to the
Shelly. Reads are coalesced: one runs at a time, and calls during a read make at most one more read after it. The
fresh state lands in the controller's cache, and every state push carries it (``hall_light``, shelly.peek).
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

log = logging.getLogger(__name__)

HOOK_KEY = "shelly_hook"          # config.json: SHA-256 (hex) of the secret; listed in backup.SECRET_TOP
SECRET_BYTES = 32                 # token_urlsafe: 43 characters (the access log masks runs of 32 or more)
PATH = "/api/light/hall/hook/"
OK_BURST, OK_RATE = 5, 1.0        # accepted webhooks: 5 at once, then 1 per second
BAD_BURST, BAD_RATE = 10, 1.0     # refused ones
FORWARD_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip")
TRAIL_S = 0.5                     # a valid call over the limit: the one trailing re-read waits this long (no read flood)
LOG_EVERY_S = 30.0
_SECRET_RE = re.compile(r"[A-Za-z0-9_-]{32,128}")
_DUMMY = hashlib.sha256(b"no webhook secret set").hexdigest()


def peer_ip(peer: Any) -> str | None:
    """The IPv4 address of the connection (an IPv4-mapped IPv6 address counts as its IPv4 address), else None."""
    if not isinstance(peer, str):
        return None
    try:
        ip = ipaddress.ip_address(peer)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address):
        ip = ip.ipv4_mapped
    return str(ip) if ip is not None else None


def host_ip(host: Any) -> str | None:
    """The stored Shelly host when it is an IPv4 literal (the owner's static IP), else None."""
    try:
        return str(ipaddress.IPv4Address(host)) if isinstance(host, str) else None
    except ValueError:
        return None


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode("ascii", "replace")).hexdigest()


class Bucket:
    """A token bucket: ``burst`` at once, then ``rate`` per second."""

    def __init__(self, burst: int, rate: float, clock: Callable[[], float]):
        self.burst, self.rate, self.clock = burst, rate, clock
        self.tokens, self.at = float(burst), clock()

    def take(self) -> bool:
        now = self.clock()
        self.tokens = min(float(self.burst), self.tokens + (now - self.at) * self.rate)
        self.at = now
        if self.tokens < 1.0:
            return False
        self.tokens -= 1.0
        return True


class HallHook:
    def __init__(self, shelly: Any, clock: Callable[[], float] = time.monotonic,
                 spawn: Callable[[Callable[[], None]], None] | None = None):
        self.shelly = shelly              # shelly.ShellyController: its store holds the hash, its client reads the relay
        self.clock = clock
        self._spawn = spawn or _thread
        self._mu = threading.Lock()
        self._ok = Bucket(OK_BURST, OK_RATE, clock)
        self._bad = Bucket(BAD_BURST, BAD_RATE, clock)
        self._running = False             # a re-read thread is working
        self._again = False               # a webhook came during that read: one more read after it
        self._logged: dict[str, float] = {}

    # ---- the secret ---------------------------------------------------------------------------------------------
    def configured(self) -> bool:
        return bool(self.shelly.store.get(HOOK_KEY))

    def rotate(self) -> str:
        """A new secret; the old URL stops working at once. Returns the secret (shown once, never stored)."""
        secret = secrets.token_urlsafe(SECRET_BYTES)
        self.shelly.store.set(HOOK_KEY, digest(secret))
        self.shelly.hook_reset()          # the old address is dead: poll again until the new one reports
        return secret

    def clear(self) -> None:
        self.shelly.store.delete(HOOK_KEY)
        self.shelly.hook_reset()          # polling resumes at once, as the delete dialog promises

    # ---- one call -----------------------------------------------------------------------------------------------
    def check(self, peer: Any, secret: Any, headers: Mapping[str, str]) -> str:
        """``ok``, ``late`` (valid but over the accepted-call limit: answer 429, still ``accept`` it so the last webhook of
        a burst always gets its re-read), ``refused`` or ``limited``. No I/O beyond the config store's memory."""
        reason = self._reason(peer, secret, headers)
        with self._mu:
            if reason is None:
                return "ok" if self._ok.take() else "late"
            allowed = self._bad.take()
            self._log_refusal(reason)
        return "refused" if allowed else "limited"

    def _reason(self, peer: Any, secret: Any, headers: Mapping[str, str]) -> str | None:
        stored = self.shelly.store.get(HOOK_KEY)
        given = secret if isinstance(secret, str) and _SECRET_RE.fullmatch(secret) else ""
        same = hmac.compare_digest(digest(given) if given else _DUMMY, stored if isinstance(stored, str) else _DUMMY)
        if not stored or not given or not same:
            return "secret"
        if any(headers.get(h) is not None for h in FORWARD_HEADERS):
            return "forwarded"
        want = host_ip(self._host())
        if want is None:
            return "host_name"
        if peer_ip(peer) != want:
            return "peer"
        return None

    def _host(self) -> Any:
        view = getattr(self.shelly.settings, "shelly_view", None)
        return (view() if view is not None else self.shelly.settings.get()["shelly"]).get("host")

    def _log_refusal(self, reason: str) -> None:
        now = self.clock()
        if now - self._logged.get(reason, -1e9) >= LOG_EVERY_S:
            self._logged[reason] = now
            log.warning("shelly: webhook refused (%s)", reason)      # never the path: it holds the secret

    def accept(self, late: bool = False) -> None:
        """An accepted call: the relay reports its changes itself; read it again (coalesced, in the background).
        ``late``: over the rate limit; the read then waits ``TRAIL_S`` first, so a flood costs the relay one read per
        ``TRAIL_S`` at most, and the state after the last webhook of a burst is still always read."""
        self.shelly.hook_seen()
        with self._mu:
            if self._running:
                self._again = True
                return
            self._running = True
        try:
            self._spawn(self._trailing if late else self._reread)
        except RuntimeError:              # no thread to be had: the next webhook or page read tries again
            with self._mu:
                self._running = False

    def busy(self) -> bool:
        with self._mu:
            return self._running

    def _trailing(self) -> None:
        try:
            time.sleep(TRAIL_S)
        except BaseException:
            with self._mu:
                self._running = False
            raise
        self._reread()

    def _reread(self) -> None:
        try:
            while True:
                self.shelly.status(fresh=True)     # never raises; the deadline and the lock bound it
                with self._mu:
                    if not self._again:
                        self._running = False
                        return
                    self._again = False
        except BaseException:
            with self._mu:
                self._running = False
            raise


def _thread(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, name="shelly-hook", daemon=True).start()
