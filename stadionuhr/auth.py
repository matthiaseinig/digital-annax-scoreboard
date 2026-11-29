"""Role resolution per request: viewer, trainer, operator, admin.

* Localhost (the touch panel itself) is operator.
* A cookie ``su_op`` holding the token of a paired device is operator.
* Admin is operator plus a server-side unlock (cookie ``su_admin`` = random session id, 10 minutes, sliding with explicit actions only: a GET poll does not extend it).
* ``Authorization: Bearer su_...`` (an API token, tokens.py) is admin for that request only; cookies are not looked
  at. A wrong token is 401 (never a silent viewer), failures are rate limited per address (docs/API.md).
* A token operates and configures the rink, but never changes or reads security credentials: the PIN, API tokens,
  paired devices and the pairing link, and secret sections of a backup need the PIN-unlocked admin area
  (``require_admin_session``, 403 for a token).
* A cookie ``su_op`` of a device paired with ``role: "trainer"`` (issue #29) is a trainer: below operator, music and the
  hall light only, never admin. Which routes a trainer reaches is the allow-list in trainer.py (default deny, enforced by
  ``TrainerGuard`` in front of every route); ``require_operator`` refuses a trainer with 403 as a second line.
* Everyone else is a viewer.

A device is paired either with a one-time token from the admin QR (``/r/<token>``) or with the reusable emergency
override code from the printed sheet (``/o/<code>``, docs/SPEC.md 5.2). Both give the same ``su_op`` cookie, so both
are operator; admin always needs the PIN. Wrong override codes are rate limited per client address.
"""

from __future__ import annotations

import logging
import re
import secrets
import socket
import threading
import time
from urllib.parse import urlsplit
from dataclasses import dataclass
from typing import Callable, Iterable

from fastapi import HTTPException, Request

from .config import Config
from .tokens import TokenStore

OP_COOKIE = "su_op"
ADMIN_COOKIE = "su_admin"
ADMIN_TTL_S = 600
PAIRING_TTL_S = 600
TRAINER_PAIRING_TTL_S = 600      # the one-time trainer QR (issue #29)
TRAINER_PAIRING_MAX = 8          # trainer pairing tokens outstanding at most; the oldest goes first
MAX_PIN_FAILURES = 5
PIN_LOCKOUT_S = 30
LOCAL_HOSTS = frozenset({"127.0.0.1", "::1"})
OVERRIDE_MAX_FAILURES = 5        # wrong override codes per client address ...
OVERRIDE_WINDOW_S = 60           # ... within this window, then 429 until the window passed
OVERRIDE_PAIR_MAX = 5            # successful override pairings per client address ...
OVERRIDE_PAIR_WINDOW_S = 600     # ... within this window, then 429 (a cookie-less GET loop must not mint devices)
OVERRIDE_MAX_TRACKED = 1024      # addresses remembered at most (memory bound)

log = logging.getLogger(__name__)
# /o/<code> (the emergency sheet), /t/<token> (the one-time trainer QR, issue #29) and /r/<token> (the one-time operator
# QR) and /e/<token> (the permanent Eismeister link, issue #66), any case, also percent-encoded, also with extra or encoded slashes after the prefix (/t//<token>, /t/%2F<token>)
# and the home-screen app links /t/app/<token> and /e/app/<token> (issue #75): the "app" segment is kept, the token is masked
_OVERRIDE_PATH = re.compile(r"(/(?:o|%6f|t|%74|r|%72|e|%65)(?:/|%2f)+(?:(?:app|%61%70%70)(?:/|%2f)+)?)[^/?#\s\"]+", re.IGNORECASE)
# Whatever the prefix (typo, other case, percent-encoding): a run of 32 or more URL-safe characters is code-sized.
_CODE_SHAPED = re.compile(r"(?:[A-Za-z0-9_-]|%[0-9A-Fa-f]{2}){32,}")


def redact_override(text: str) -> str:
    """Mask override codes: ``/o/<code>`` becomes ``/o/***`` (any case, also ``/%6F/``, extra slashes kept), likewise the
    trainer QR's ``/t/<token>`` (``/t/***``), the app links ``/t/app/<token>`` and ``/e/app/<token>`` (``/t/app/***``, ``/e/app/***``), the operator QR's ``/r/<token>`` (``/r/***``) and the Eismeister link's
    ``/e/<token>`` (``/e/***``), and any other run of 32 or
    more URL-safe characters (the code is 32) becomes ``***``, so ``/O/<code>``, ``/0/<code>`` and the like cannot
    leak it either."""
    return _CODE_SHAPED.sub("***", _OVERRIDE_PATH.sub(r"\1***", text))


class RedactOverrideFilter(logging.Filter):
    """Masks override codes in log records. Installed on ``uvicorn.access``, which logs every request path."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_override(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact_override(a) if isinstance(a, str) else a for a in record.args)
        return True


def install_log_redaction() -> None:
    """Idempotent. A filter on the logger object survives uvicorn's logging dictConfig (filters are only added)."""
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactOverrideFilter) for f in access.filters):
        access.addFilter(RedactOverrideFilter())


MAX_BEARER_FAILURES = 10
BEARER_LOCKOUT_S = 60


@dataclass
class Identity:
    role: str = "viewer"                 # viewer | trainer | operator | admin
    admin_until: float | None = None
    device_id: str | None = None
    admin_sid: str | None = None
    token_id: str | None = None          # set when the request carries a valid API token (bearer)
    token_name: str | None = None

    @property
    def trainer(self) -> bool:
        """A phone paired as trainer (music and the hall light only, trainer.py)."""
        return self.role == "trainer"

    @property
    def paired(self) -> bool:
        """Authenticated by a paired-device cookie (one-time QR or emergency sheet), not localhost, viewer or token."""
        return self.device_id is not None


def bearer_token(request) -> str | None:
    """The token of an ``Authorization: Bearer`` header ("" when the scheme is Bearer but the token is empty), or
    None when there is no such header."""
    value = request.headers.get("authorization")
    if value is None:
        return None
    scheme, _, rest = value.strip().partition(" ")
    if scheme.lower() != "bearer":
        return None
    return rest.strip()


def lan_ip() -> str | None:
    """First non-loopback IPv4 address of this machine, or None."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # UDP connect, no packet is sent
            ip = s.getsockname()[0]
            if not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return None


def device_name(user_agent: str) -> str:
    ua = user_agent or ""
    os_name = next((n for key, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                                     ("Windows", "Windows"), ("Macintosh", "Mac"), ("CrOS", "Chromebook"),
                                     ("Linux", "Linux")) if key in ua), "")
    browser = next((n for key, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox", "Firefox"),
                                     ("Chrome", "Chrome"), ("CriOS", "Chrome"), ("Safari", "Safari")) if key in ua), "")
    name = " ".join(x for x in (os_name, browser) if x)
    return name or ua[:60] or "Unbekannt"


class Auth:
    def __init__(self, config: Config, trusted_hosts: Iterable[str] | None = None,
                 admin_ttl_s: float = ADMIN_TTL_S, clock: Callable[[], float] = time.time):
        self.config = config
        self.trusted_hosts = frozenset(trusted_hosts) if trusted_hosts is not None else LOCAL_HOSTS
        self.admin_ttl_s = admin_ttl_s
        self.clock = clock
        self._lock = threading.Lock()
        self._admin: dict[str, float] = {}       # session id -> expiry
        self._pairing: dict[str, float] = {}     # one-time token -> expiry
        self._trainer_pairing: dict[str, float] = {}   # one-time trainer token -> expiry (never valid at /r/)
        self.trainer_gate: Callable[[], str | None] | None = None   # set by create_app: why a trainer may not act now
        self._pin_failures: dict[str, list[float]] = {}
        self._override_failures: dict[str, list[float]] = {}   # client address -> failure times in the window
        self._override_burst: dict[str, float] = {}            # client address -> last failure or refusal
        self._override_pairings: dict[str, list[float]] = {}   # client address -> successful pairing times
        self._eis_failures: dict[str, list[float]] = {}        # the permanent Eismeister link (issue #66), apart from the override
        self._eis_pairings: dict[str, list[float]] = {}
        self._bearer_failures: dict[str, list[float]] = {}
        self.tokens = TokenStore(config, clock=lambda: self.clock())

    # ---- role ------------------------------------------------------------
    def resolve(self, request: Request) -> Identity:
        cached = getattr(request.state, "identity", None)
        if cached is not None:
            return cached
        token = bearer_token(request)
        if token is not None:
            ident = self._bearer_identity(request, token)
            request.state.identity = ident
            return ident
        ident = Identity()
        host = request.client.host if request.client else None
        token = request.cookies.get(OP_COOKIE)
        if host in self.trusted_hosts:
            ident.role = "operator"
        elif token and (dev := self.config.find_device(token)):
            ident.role = "trainer" if dev.get("role") == "trainer" else "operator"
            ident.device_id = dev["id"]
            self.config.touch_device(dev["id"], self.clock())
        if ident.role == "operator":
            sid = request.cookies.get(ADMIN_COOKIE)
            # only an explicit action (a write) slides the session; a background poll (GET, HEAD, the WebSocket) reads it
            # without extending it, so a status chip on a screen cannot keep an unlocked admin alive for hours
            slide = getattr(request, "method", "GET") not in ("GET", "HEAD")
            until = self._touch_admin(sid, slide) if sid else None
            if until:
                ident.role, ident.admin_until, ident.admin_sid = "admin", until, sid
        request.state.identity = ident
        return ident

    def _bearer_identity(self, request: Request, token: str) -> Identity:
        """Admin for a valid API token; 429 while the address is locked out, else 401 for a wrong token."""
        now = self.clock()
        who = request.client.host if request.client else "?"
        with self._lock:
            if len(self._bearer_failures) > 256:      # many addresses: forget the ones without recent failures
                self._bearer_failures = {k: v for k, v in self._bearer_failures.items()
                                         if v and now - v[-1] < BEARER_LOCKOUT_S}
            fails = [t for t in self._bearer_failures.get(who, []) if now - t < BEARER_LOCKOUT_S]
            self._bearer_failures[who] = fails
            locked = len(fails) >= MAX_BEARER_FAILURES
        if locked:
            raise HTTPException(429, "too many attempts, wait a moment")
        rec = self.tokens.verify(token)
        if rec is None:
            with self._lock:
                self._bearer_failures.setdefault(who, []).append(now)
            raise HTTPException(401, "invalid token", headers={"WWW-Authenticate": "Bearer"})
        return Identity(role="admin", token_id=rec["id"], token_name=rec["name"])

    def require_admin_session(self, request: Request) -> Identity:
        """Admin through the PIN-unlocked admin area (cookie session), never through a token: every security-critical
        action (PIN, API tokens, paired devices and pairing, secrets in a backup)."""
        ident = self.require_admin(request)
        if ident.token_id is not None or ident.admin_sid is None:
            raise HTTPException(403, "needs the PIN-unlocked admin area, not an API token")
        return ident

    def keep_admin_alive(self, request: Request) -> None:
        """Slide the admin session of this request although it is a read: for the one poll that must not lose the admin view
        (the self-update status while the install runs). Does nothing without a valid admin session."""
        sid = request.cookies.get(ADMIN_COOKIE)
        if sid:
            self._touch_admin(sid, True)

    def _touch_admin(self, sid: str, slide: bool = True) -> float | None:
        """The expiry of a valid admin session, slid forward when ``slide``. None if unknown or expired."""
        now = self.clock()
        with self._lock:
            exp = self._admin.get(sid)
            if exp is None or exp <= now:
                self._admin.pop(sid, None)
                return None
            if slide:
                self._admin[sid] = now + self.admin_ttl_s
            return self._admin[sid]

    def require_operator(self, request: Request) -> Identity:
        ident = self.resolve(request)
        if ident.role == "viewer":
            raise HTTPException(401, "operator required")
        if ident.role == "trainer":
            raise HTTPException(403, "not allowed for a trainer device")
        return ident

    def require_music(self, request: Request) -> Identity:
        """Operator, admin or trainer: the routes a trainer phone may use (trainer.py TRAINER_ALLOW). A trainer's write
        (any method but GET/HEAD) is refused with 409 while ``trainer_gate`` names a reason (a game or Eisdisco runs)."""
        ident = self.resolve(request)
        if ident.role == "viewer":
            raise HTTPException(401, "operator required")
        if ident.role == "trainer" and request.method not in ("GET", "HEAD") and self.trainer_gate is not None:
            why = self.trainer_gate()
            if why:
                raise HTTPException(409, {"code": "trainer_busy", "message": why})
        return ident

    def require_music_ungated(self, request: Request) -> Identity:
        """Like ``require_music`` without the gate: a trainer's own playlists stay editable while a game runs."""
        ident = self.resolve(request)
        if ident.role == "viewer":
            raise HTTPException(401, "operator required")
        return ident

    def require_admin(self, request: Request) -> Identity:
        ident = self.resolve(request)
        if ident.role != "admin":
            raise HTTPException(401, "admin required")
        return ident

    @staticmethod
    def require_same_origin(request: Request) -> None:
        """Refuse a browser request that comes from another site: Origin (else Referer), when present, must name this
        host. Requests without either header (curl, the panel's own fetches in old browsers) pass."""
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        if origin is None:
            origin = request.headers.get("referer")
        if origin is not None and urlsplit(origin).netloc.lower() != host.lower():
            raise HTTPException(403, "cross-origin request refused")

    # ---- admin unlock ----------------------------------------------------
    def check_pin(self, request: Request, pin: str) -> None:
        """Raise 403 for a wrong PIN, 429 while the address is locked out (the unlock and the PIN change share the
        failure count)."""
        now = self.clock()
        who = request.client.host if request.client else "?"
        with self._lock:
            fails = [t for t in self._pin_failures.get(who, []) if now - t < PIN_LOCKOUT_S]
            self._pin_failures[who] = fails
            if len(fails) >= MAX_PIN_FAILURES:
                raise HTTPException(429, "too many attempts, wait a moment")
        if not self.config.verify_pin(pin):
            with self._lock:
                self._pin_failures.setdefault(who, []).append(now)
            raise HTTPException(403, "wrong PIN")
        with self._lock:
            self._pin_failures.pop(who, None)

    def unlock(self, request: Request, pin: str) -> str:
        """Check the PIN and open an admin session. Returns the session id. Raises 403 or 429."""
        self.check_pin(request, pin)
        now = self.clock()
        with self._lock:
            self._admin = {k: v for k, v in self._admin.items() if v > now}
            sid = secrets.token_urlsafe(24)
            self._admin[sid] = now + self.admin_ttl_s
        return sid

    def lock(self, sid: str | None) -> None:
        with self._lock:
            self._admin.pop(sid or "", None)

    def admin_until(self, sid: str) -> float | None:
        with self._lock:
            exp = self._admin.get(sid)
            return exp if exp and exp > self.clock() else None

    def drop_other_admin_sessions(self, keep: str | None) -> int:
        """Close every admin session except ``keep``. Returns how many were closed."""
        with self._lock:
            before = len(self._admin)
            self._admin = {k: v for k, v in self._admin.items() if k == keep}
            return before - len(self._admin)

    def change_pin(self, request: Request, keep_sid: str | None, current: str, new: str) -> int:
        """Check the PIN in force (403, 429 with the unlock's lockout), set the new one, close every other admin
        session. One audit line with the client address, never a PIN. Returns the number of closed sessions."""
        self.check_pin(request, current)
        self.config.set_pin(new)
        closed = self.drop_other_admin_sessions(keep_sid)
        who = request.client.host if request.client else "?"
        log.warning("admin PIN changed from %s; %d other admin session(s) closed", who, closed)
        return closed

    # ---- pairing ---------------------------------------------------------
    def current_pairing_token(self) -> tuple[str, float]:
        """The newest unused pairing token with more than a minute left, else a fresh one."""
        now = self.clock()
        with self._lock:
            self._pairing = {t: e for t, e in self._pairing.items() if e > now}
            if self._pairing:
                token, exp = max(self._pairing.items(), key=lambda kv: kv[1])
                if exp - now > 60:
                    return token, exp
            token = secrets.token_urlsafe(16)
            self._pairing[token] = now + PAIRING_TTL_S
            return token, now + PAIRING_TTL_S

    def consume_pairing_token(self, token: str) -> bool:
        with self._lock:
            exp = self._pairing.pop(token, None)
        return exp is not None and exp > self.clock()

    # ---- trainer pairing (issue #29): an operator shows a one-time QR, no admin PIN ----------------------------
    def new_trainer_token(self) -> tuple[str, float]:
        """A fresh one-time trainer pairing token (10 minutes). At most TRAINER_PAIRING_MAX are outstanding; the oldest
        is dropped first. Kept apart from the operator tokens: a trainer token never pairs an operator, and back."""
        now = self.clock()
        with self._lock:
            self._trainer_pairing = {t: e for t, e in self._trainer_pairing.items() if e > now}
            while len(self._trainer_pairing) >= TRAINER_PAIRING_MAX:
                self._trainer_pairing.pop(min(self._trainer_pairing, key=self._trainer_pairing.__getitem__))
            token = secrets.token_urlsafe(16)
            self._trainer_pairing[token] = now + TRAINER_PAIRING_TTL_S
            return token, now + TRAINER_PAIRING_TTL_S

    def consume_trainer_token(self, token: str) -> bool:
        """True once for a valid, unexpired trainer token; it is gone afterwards (a replay is refused)."""
        with self._lock:
            exp = self._trainer_pairing.pop(token, None)
        return exp is not None and exp > self.clock()

    # ---- emergency override ----------------------------------------------
    def check_override(self, request: Request, code: str) -> bool:
        """True if ``code`` is the configured override code. Raises 429 after OVERRIDE_MAX_FAILURES wrong codes from
        the same address within OVERRIDE_WINDOW_S (checked first, so a locked address learns nothing). Logs one line
        per burst of failures, with the address and never the code."""
        now = self.clock()
        who = request.client.host if request.client else "?"
        with self._lock:
            self._prune_override(now)
            fails = self._override_failures.get(who, [])
            if len(fails) >= OVERRIDE_MAX_FAILURES:
                self._override_burst[who] = now
                raise HTTPException(429, "too many attempts")
        if self.config.verify_override(code):
            with self._lock:
                self._override_failures.pop(who, None)
            return True
        with self._lock:
            new_burst = now - self._override_burst.get(who, float("-inf")) > OVERRIDE_WINDOW_S
            self._override_burst[who] = now
            self._override_failures.setdefault(who, []).append(now)
            if len(self._override_failures) > OVERRIDE_MAX_TRACKED:   # flood of addresses: forget the oldest
                oldest = min(self._override_failures, key=lambda k: self._override_failures[k][-1])
                self._override_failures.pop(oldest, None)
            if len(self._override_burst) > OVERRIDE_MAX_TRACKED:
                self._override_burst.pop(min(self._override_burst, key=self._override_burst.__getitem__), None)
        if new_burst:
            log.warning("emergency override: wrong code from %s (further failures from this address within %d s "
                        "are not logged, %d lock it for %d s)", who, OVERRIDE_WINDOW_S, OVERRIDE_MAX_FAILURES,
                        OVERRIDE_WINDOW_S)
        return False

    def allow_override_pairing(self, request: Request) -> bool:
        """Count one successful override pairing for the client address. False (and nothing counted) once
        OVERRIDE_PAIR_MAX happened within OVERRIDE_PAIR_WINDOW_S."""
        now = self.clock()
        who = request.client.host if request.client else "?"
        with self._lock:
            self._override_pairings = {k: kept for k, v in self._override_pairings.items()
                                       if (kept := [t for t in v if now - t < OVERRIDE_PAIR_WINDOW_S])}
            times = self._override_pairings.get(who, [])
            if len(times) >= OVERRIDE_PAIR_MAX:
                return False
            self._override_pairings[who] = [*times, now]
            if len(self._override_pairings) > OVERRIDE_MAX_TRACKED:      # flood of addresses: forget the oldest
                oldest = min(self._override_pairings, key=lambda k: self._override_pairings[k][-1])
                self._override_pairings.pop(oldest, None)
            return True

    # ---- permanent Eismeister link (issue #66): its own failure and pairing counters, so a guessing run on /e/ never
    #      locks the emergency sheet out (and back) -----------------------------------------------------------------
    def check_eismeister_link(self, request: Request, token: str) -> str | None:
        """The link id if ``token`` is the configured Eismeister link token, else None. Raises 429 after OVERRIDE_MAX_FAILURES wrong tokens
        from the same address within OVERRIDE_WINDOW_S (checked first). One log line per burst, never the token."""
        now = self.clock()
        who = request.client.host if request.client else "?"
        with self._lock:
            self._eis_failures = {k: kept for k, v in self._eis_failures.items()
                                  if (kept := [t for t in v if now - t < OVERRIDE_WINDOW_S])}
            if len(self._eis_failures.get(who, [])) >= OVERRIDE_MAX_FAILURES:
                raise HTTPException(429, "too many attempts")
        link_id = self.config.match_eismeister_link(token)
        if link_id is not None:
            with self._lock:
                self._eis_failures.pop(who, None)
            return link_id
        with self._lock:
            first = who not in self._eis_failures
            self._eis_failures.setdefault(who, []).append(now)
            if len(self._eis_failures) > OVERRIDE_MAX_TRACKED:
                oldest = min(self._eis_failures, key=lambda k: self._eis_failures[k][-1])
                self._eis_failures.pop(oldest, None)
        if first:
            log.warning("eismeister link: wrong token from %s (%d more from this address within %d s lock it)",
                        who, OVERRIDE_MAX_FAILURES - 1, OVERRIDE_WINDOW_S)
        return None

    def allow_eismeister_pairing(self, request: Request) -> bool:
        """Count one device paired through the Eismeister link for the client address; False once OVERRIDE_PAIR_MAX
        happened within OVERRIDE_PAIR_WINDOW_S (a cookie-less GET loop must not mint devices)."""
        now = self.clock()
        who = request.client.host if request.client else "?"
        with self._lock:
            self._eis_pairings = {k: kept for k, v in self._eis_pairings.items()
                                  if (kept := [t for t in v if now - t < OVERRIDE_PAIR_WINDOW_S])}
            times = self._eis_pairings.get(who, [])
            if len(times) >= OVERRIDE_PAIR_MAX:
                return False
            self._eis_pairings[who] = [*times, now]
            if len(self._eis_pairings) > OVERRIDE_MAX_TRACKED:
                oldest = min(self._eis_pairings, key=lambda k: self._eis_pairings[k][-1])
                self._eis_pairings.pop(oldest, None)
            return True

    def _prune_override(self, now: float) -> None:
        """Drop failures older than the window and addresses without any. Caller holds the lock."""
        self._override_failures = {k: kept for k, v in self._override_failures.items()
                                   if (kept := [t for t in v if now - t < OVERRIDE_WINDOW_S])}
        self._override_burst = {k: t for k, t in self._override_burst.items() if now - t <= OVERRIDE_WINDOW_S}
