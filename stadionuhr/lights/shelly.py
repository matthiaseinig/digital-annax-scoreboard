"""The hall light: a Shelly relay behind the wall switch of the speaker booth (docs/LIGHTS.md, "Hall light (Shelly)").

Local HTTP only, no cloud: Gen1 ``GET /relay/<ch>?turn=on|off`` (status ``GET /relay/<ch>``, Basic auth), Gen2+ (Plus,
Pro) RPC ``GET /rpc/Switch.Set?id=<ch>&on=true|false`` (status ``Switch.GetStatus?id=<ch>``, digest auth SHA-256 only,
user ``admin``; a Gen2+ relay never gets Basic auth, and an MD5 or qop-less challenge is not answered).

Isolation: nothing here runs on the light worker or the event loop. Every call runs in the caller's thread (an API
request in the thread pool) and ends within ``DEADLINE_S`` (2.5 s) in total: the wait for the one request in flight (at
most one request to the Shelly at a time, the lock is taken with a timeout), the name lookup, the retry and the digest
round trip all count, and a relay that trickles its answer is cut at the deadline.

Where it connects: a host name is looked up once per operation and every address it resolves to must be on the rink
LAN (``driver.valid_host``), else nothing is contacted (``not_local``); the connection goes to the address that was
checked, never to the name again. A numeric literal like ``0x0a000001`` is normalised to its dotted form and checked
like any address (``normalise_host``).

The password is a secret: it lives in the config store (``shelly_pass`` in config.json, listed in backup.SECRET_TOP),
is never put in the settings file, never returned by the API and never logged. It belongs to the relay it was entered
for: while one is set, host and generation change only from the PIN-unlocked admin area (``guard_move``), and a new
host drops it. Password and settings are written together (``commit``): a failure of either leaves both as they were.

Cost: no background work and no timer. A status read happens only while a page asks for it, and is cached
(``STATUS_TTL_S``, a failure ``DOWN_TTL_S``), so an open Licht or Vor-dem-Spiel page makes at most one request per
3 s, and an unreachable relay one attempt per 10 s. Switching is one request per tap; a failed attempt is retried once
(connection errors and 5xx only, never a timeout, never a refusal of the login). A log line only when the state turns
unreachable or reachable again.

Webhooks (lights/hallhook.py): the Shelly calls the StadionUhr on every change of the relay. An accepted webhook makes a
fresh read (``status(fresh=True)``) and marks the relay as reporting its changes itself (``hook_seen``): while the last
webhook is younger than ``HOOK_LIVE_S``, a page's status read reaches the relay at most every ``HOOK_TTL_S`` (a safety
read for a webhook that got lost) instead of every 3 s. ``peek`` is what every state push carries: the last known
state, no I/O, no lock wait.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import ipaddress
import json
import logging
import re
import secrets
import socket
import threading
import time
from collections.abc import Callable
from typing import Any

from .driver import valid_host
from .hallhook import HOOK_KEY

log = logging.getLogger(__name__)

TIMEOUT_S = 2.0               # one socket operation
DEADLINE_S = 2.5              # one whole operation: lock wait, name lookup, every attempt, the digest round trip
MIN_RETRY_S = 0.3             # a retry only while at least this much of the deadline is left
RETRIES = 1                   # one more attempt after a connection error or a 5xx, never after a DNS error or timeout
LOOKUPS = threading.BoundedSemaphore(2)   # name lookups in flight (a hung resolver cannot pile up threads)
STATUS_TTL_S = 3.0
DOWN_TTL_S = 10.0
HOOK_LIVE_S = 1800.0          # after a webhook: the relay reports its changes itself for this long (no page poll)
HOOK_TTL_S = 120.0            # meanwhile a status read reaches the relay at most this often (a lost webhook)
MAX_BODY = 16 * 1024
SECRET_KEY = "shelly_pass"   # in the config store (config.json), listed in backup.SECRET_TOP
USER = "admin"                # fixed by Shelly
GENERATIONS = (1, 2)
CHANNELS = (0, 1, 2, 3)
DEFAULTS = {"host": None, "gen": 2, "channel": 0}
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_PASSWORD = re.compile(r"[\x20-\x7e]{1,64}")

MESSAGES = {
    "unconfigured": "Shelly nicht eingerichtet",
    "unreachable": "Shelly nicht erreichbar",
    "auth": "Shelly lehnt das Passwort ab",
    "bad_response": "Shelly hat unerwartet geantwortet (Generation und Kanal prüfen)",
    "not_local": "Shelly-Name zeigt auf keine Adresse im Hallennetz",
    "busy": "Shelly ist gerade beschäftigt, bitte gleich nochmal versuchen",
}
STATUS = {"unconfigured": 409, "unreachable": 503, "auth": 502, "bad_response": 502, "not_local": 502, "busy": 503}
KEEP = object()               # commit(): leave the password as it is


class ShellyError(Exception):
    def __init__(self, code: str):
        super().__init__(MESSAGES[code])
        self.code, self.message, self.status = code, MESSAGES[code], STATUS[code]


def normalise_host(host: Any) -> str | None:
    """The host to store: an IPv4 address of the rink LAN (private, or loopback for tests) in dotted form, or a plain
    host name; None for anything else. Never a URL: no scheme, port, path, user or space can pass.

    Digits and dots are read strictly (``192.168.010.5`` is refused: is 010 octal 8 or decimal 10?). Any other numeric
    form the C library would take as an address (hex like ``0x0a000001``, fewer parts like ``0x8.0x8.2056``) is
    normalised to the address it means and checked like one, so it can never pass as a "host name"."""
    if not isinstance(host, str) or not 1 <= len(host) <= 253 or not all(_LABEL.fullmatch(x) for x in host.split(".")):
        return None
    if re.fullmatch(r"[0-9.]+", host):
        return host if valid_host(host) else None
    try:
        ip = socket.inet_ntoa(socket.inet_aton(host))
    except OSError:
        return host              # a name: its addresses are checked at every request (_resolve)
    return ip if valid_host(ip) else None


def valid_shelly_host(host: Any) -> bool:
    return normalise_host(host) is not None


def guard_move(before: dict, after: dict, has_password: bool, session: bool) -> str:
    """May this change of the Shelly settings happen? ``ok``; ``clear`` (the host moves: the stored password must go,
    unless the same change brings a new one); ``refuse`` (host or generation moves while a password is set, and the
    caller is not the PIN-unlocked admin area: an API token must not point the relay, and with it the password, at
    another device or at the Basic login)."""
    host_moved = before.get("host") != after.get("host")
    gen_moved = before.get("gen") != after.get("gen")
    if (host_moved or gen_moved) and has_password and not session:
        return "refuse"
    return "clear" if host_moved and has_password else "ok"


def valid_password(pw: Any) -> bool:
    return isinstance(pw, str) and bool(_PASSWORD.fullmatch(pw))


def clean_shelly(raw: Any) -> dict:
    out = dict(DEFAULTS)
    if isinstance(raw, dict):
        host = normalise_host(raw.get("host"))
        if host is not None:
            out["host"] = host
        if raw.get("gen") in GENERATIONS and type(raw.get("gen")) is int:
            out["gen"] = raw["gen"]
        if raw.get("channel") in CHANNELS and type(raw.get("channel")) is int:
            out["channel"] = raw["channel"]
    return out


class _MemStore:
    """Where the password lives without a config (tests): the same three calls as stadionuhr.config.Config."""

    def __init__(self):
        self._d: dict[str, Any] = {}

    def get(self, key, default=None):
        return self._d.get(key, default)

    def set(self, key, value):
        self._d[key] = value

    def delete(self, key):
        self._d.pop(key, None)


class ShellyController:
    def __init__(self, settings, store: Any = None, port: int = 80, clock: Callable[[], float] = time.monotonic):
        self.settings = settings
        self.store = store if store is not None else _MemStore()
        self.port = port              # only tests use another port
        self.clock = clock
        self._mu = threading.Lock()   # the cache
        self._io = threading.Lock()   # one request to the relay at a time (and no request during commit)
        self._mono = time.monotonic   # the deadline runs on real time, whatever ``clock`` the cache uses
        self._cache: tuple[tuple, float, dict] | None = None    # (config key, when, status)
        self._down = False            # the last attempt failed (one log line per change)
        self._hook_at: float | None = None   # when the last accepted webhook came (``clock``), None: never

    # ---- the secret -----------------------------------------------------------------------------------------------
    def bind(self, store: Any) -> None:
        self.store = store

    def has_password(self) -> bool:
        return bool(self.store.get(SECRET_KEY))

    def set_password(self, password: str | None) -> None:
        """A new password, or None to clear it. The caller has checked ``valid_password``."""
        with self.exclusive():
            self.commit(lambda: None, password)

    @contextlib.contextmanager
    def exclusive(self):
        """No request to the relay meanwhile: for a change of the settings or the password and the checks before it.
        Waits a little longer than ``DEADLINE_S`` (the longest a request can hold the relay), else ShellyError busy."""
        if not self._io.acquire(timeout=DEADLINE_S + 0.5):
            raise ShellyError("busy")
        try:
            yield
        finally:
            self._io.release()

    def commit(self, write_settings: Callable[[], Any], password: Any = KEEP, drop_hook: bool = False) -> Any:
        """Write the password (a string, None to clear, KEEP to leave it) and then the settings (``write_settings``,
        which raises on failure without changing them, settings.LightSettings). ``drop_hook``: the webhook secret
        belongs to the old relay and goes with the host (same rule as the password). If either write fails, password
        and webhook secret are put back and the error raised: all change together or none does. Call it inside
        ``exclusive``."""
        old = self.store.get(SECRET_KEY)
        old_hook = self.store.get(HOOK_KEY) if drop_hook else None
        if password is not KEEP:
            try:
                if password:
                    self.store.set(SECRET_KEY, password)
                else:
                    self.store.delete(SECRET_KEY)
            except BaseException:
                self._restore_secret(old)
                raise
        if old_hook:
            try:
                self.store.delete(HOOK_KEY)
            except BaseException:
                self._restore_secret(old, password is not KEEP)
                raise
        try:
            out = write_settings()
        except BaseException:
            self._restore_secret(old, password is not KEEP, old_hook)
            raise
        with self._mu:
            self._cache = None
            self._hook_at = None      # another relay (or password) may never have sent a webhook
        return out

    def _restore_secret(self, old: str | None, password: bool = True, hook: str | None = None) -> None:
        # config.Config changes its memory before it writes: putting the old value back restores the memory even
        # when the write fails again (the file still holds the old value then, the new one never reached it)
        if password:
            with contextlib.suppress(OSError):
                if old:
                    self.store.set(SECRET_KEY, old)
                else:
                    self.store.delete(SECRET_KEY)
        if hook:
            with contextlib.suppress(OSError):
                self.store.set(HOOK_KEY, hook)

    # ---- status and switching ---------------------------------------------------------------------------------------
    def _conf(self) -> tuple[dict, str | None]:
        return self.settings.get()["shelly"], self.store.get(SECRET_KEY) or None

    @staticmethod
    def _key(cfg: dict, pw: str | None) -> tuple:
        return (cfg["host"], cfg["gen"], cfg["channel"], hashlib.sha256((pw or "").encode("utf-8")).hexdigest())

    @staticmethod
    def _view(cfg: dict, state: str, **extra) -> dict:
        return {"configured": bool(cfg["host"]), "state": state, "host": cfg["host"], "gen": cfg["gen"],
                "channel": cfg["channel"], **extra}

    def status(self, fresh: bool = False) -> dict:
        """``{configured, state, host, gen, channel[, code, message]}``; state is on, off, unreachable or unconfigured.
        Never raises. Cached; ``fresh`` reads the relay now (the admin's "Testen")."""
        deadline = self._mono() + DEADLINE_S
        cfg, pw = self._conf()
        if not cfg["host"]:
            return self._view(cfg, "unconfigured")
        key = self._key(cfg, pw)
        cached = self._cached(key)
        if cached is not None and not fresh:
            return cached
        if not self._io.acquire(timeout=_left(deadline)):
            e = ShellyError("busy")             # not cached: the relay itself may be fine
            return self._view(cfg, "unreachable", code=e.code, message=e.message)
        try:
            cfg, pw = self._conf()              # what holds now (a commit may have run while this waited)
            key = self._key(cfg, pw)
            if not cfg["host"]:
                return self._view(cfg, "unconfigured")
            cached = self._cached(key)
            if cached is not None and not fresh:
                return cached
            try:
                on = self._read(cfg, pw, deadline)
            except ShellyError as e:
                return self._fail(key, cfg, e)
            return self._ok(key, cfg, on)
        finally:
            self._io.release()

    def set(self, on: bool) -> dict:
        """Switch the relay; returns the status. Raises ShellyError (unconfigured, unreachable, auth, bad_response)."""
        deadline = self._mono() + DEADLINE_S
        if not self._conf()[0]["host"]:
            raise ShellyError("unconfigured")
        if not self._io.acquire(timeout=_left(deadline)):
            raise ShellyError("busy")
        try:
            cfg, pw = self._conf()              # read under the lock: never a password with a host it was not set for
            if not cfg["host"]:
                raise ShellyError("unconfigured")
            key = self._key(cfg, pw)
            try:
                state = self._switch(cfg, pw, bool(on), deadline)
            except ShellyError as e:
                self._fail(key, cfg, e)
                raise
            return self._ok(key, cfg, state)
        finally:
            self._io.release()

    def _cached(self, key: tuple) -> dict | None:
        with self._mu:
            c = self._cache
            live = self._live_locked()
        if c is None or c[0] != key:
            return None
        ttl = DOWN_TTL_S if c[2]["state"] == "unreachable" else HOOK_TTL_S if live else STATUS_TTL_S
        return c[2] if self.clock() - c[1] < ttl else None

    # ---- webhooks and the state push ----------------------------------------------------------------------------
    def hook_seen(self) -> None:
        """An accepted webhook (hallhook.py): the relay reports its changes itself from now on."""
        with self._mu:
            self._hook_at = self.clock()

    def hook_reset(self) -> None:
        """The webhook secret was rotated or removed: the relay no longer reports to us, page polls resume at once."""
        with self._mu:
            self._hook_at = None

    def _live_locked(self) -> bool:
        return self._hook_at is not None and self.clock() - self._hook_at < HOOK_LIVE_S

    def hook_live(self) -> bool:
        with self._mu:
            return self._live_locked()

    def hook_age(self) -> float | None:
        """Seconds since the last accepted webhook, None: none since the start (or since the settings changed)."""
        with self._mu:
            return None if self._hook_at is None else round(max(0.0, self.clock() - self._hook_at), 1)

    def peek(self) -> dict:
        """``{configured, state, live}`` for the state push (on the event loop): the last known state, also when it is
        older than the cache time (``unknown`` before the first read); never I/O, never a wait for the relay or behind a
        settings write."""
        view = getattr(self.settings, "shelly_view", None)
        cfg = view() if view is not None else self.settings.get()["shelly"]
        if not cfg.get("host"):
            return {"configured": False, "state": "unconfigured", "live": False}
        with self._mu:
            c = self._cache
            live = self._live_locked()
        state = "unknown"
        if c is not None and c[0][:3] == (cfg["host"], cfg["gen"], cfg["channel"]):
            state = c[2]["state"]
        return {"configured": True, "state": state, "live": live}

    def _ok(self, key: tuple, cfg: dict, on: bool) -> dict:
        st = self._view(cfg, "on" if on else "off")
        with self._mu:
            self._cache = (key, self.clock(), st)
        if self._down:
            self._down = False
            log.info("shelly: hall light relay reachable again")
        return st

    def _fail(self, key: tuple, cfg: dict, e: ShellyError) -> dict:
        st = self._view(cfg, "unreachable", code=e.code, message=e.message)
        with self._mu:
            self._cache = (key, self.clock(), st)
        if not self._down:
            self._down = True
            log.warning("shelly: hall light relay not usable (%s)", e.code)
        return st

    # ---- the two generations ----------------------------------------------------------------------------------------
    def _read(self, cfg: dict, pw: str | None, deadline: float) -> bool:
        if cfg["gen"] == 1:
            doc = self._get(cfg, pw, f"/relay/{cfg['channel']}", deadline)
            return _flag(doc, "ison")
        doc = self._get(cfg, pw, f"/rpc/Switch.GetStatus?id={cfg['channel']}", deadline)
        return _flag(doc, "output")

    def _switch(self, cfg: dict, pw: str | None, on: bool, deadline: float) -> bool:
        if cfg["gen"] == 1:
            doc = self._get(cfg, pw, f"/relay/{cfg['channel']}?turn={'on' if on else 'off'}", deadline)
            return _flag(doc, "ison")
        doc = self._get(cfg, pw, f"/rpc/Switch.Set?id={cfg['channel']}&on={'true' if on else 'false'}", deadline)
        _flag(doc, "was_on")           # the answer of a real Switch.Set; the new state is what was asked for
        return on

    def _get(self, cfg: dict, pw: str | None, path: str, deadline: float) -> dict:
        """GET ``path`` (a relative path built here, never from user input) and the JSON object that answers."""
        ip = _resolve(cfg["host"], self.port, deadline)          # once per operation; DNS errors are not retried
        for attempt in range(RETRIES + 1):
            retry = attempt < RETRIES
            try:
                status, body = self._once(ip, cfg, pw, path, deadline)
            except TimeoutError:
                raise ShellyError("unreachable") from None      # a device that does not answer is not asked twice
            except (OSError, http.client.HTTPException):
                if retry and _left(deadline) > MIN_RETRY_S:
                    continue
                raise ShellyError("unreachable") from None
            if status >= 500 and retry and _left(deadline) > MIN_RETRY_S:
                continue
            if status in (401, 403):
                raise ShellyError("auth")
            if status != 200:
                raise ShellyError("bad_response")
            try:
                doc = json.loads(body.decode("utf-8"))
            except ValueError:
                raise ShellyError("bad_response") from None
            if not isinstance(doc, dict):
                raise ShellyError("bad_response")
            return doc
        raise ShellyError("unreachable")

    def _once(self, ip: str, cfg: dict, pw: str | None, path: str, deadline: float) -> tuple[int, bytes]:
        conn = _Conn(ip, self.port, deadline)
        try:
            headers = {"Accept": "application/json", "Connection": "close"}
            if pw and cfg["gen"] == 1:              # Gen1 only: a Gen2+ relay never gets Basic
                headers["Authorization"] = "Basic " + base64.b64encode(f"{USER}:{pw}".encode("utf-8")).decode("ascii")
            status, head, body = _request(conn, path, headers)
            if status == 401 and pw and cfg["gen"] == 2:
                auth = _digest(head.get("www-authenticate"), USER, pw, path)
                if auth is None:
                    return 401, b""
                conn.close()
                conn = _Conn(ip, self.port, deadline)
                status, head, body = _request(conn, path, {**headers, "Authorization": auth})
            return status, body
        finally:
            conn.close()


def _left(deadline: float) -> float:
    return max(0.0, deadline - time.monotonic())


def _resolve(host: str, port: int, deadline: float) -> str:
    """The address to connect to. A literal is checked as it is; a name is looked up in a helper thread (the C resolver
    has no timeout of its own) bounded by the deadline, and every address it gives must be on the rink LAN. A failed
    or slow lookup is ``unreachable`` and never retried; an address off the LAN is ``not_local`` and nothing is
    contacted."""
    with contextlib.suppress(ValueError):
        ipaddress.IPv4Address(host)
        if not valid_host(host):
            raise ShellyError("not_local")
        return host
    if not LOOKUPS.acquire(timeout=_left(deadline)):
        raise ShellyError("unreachable")
    out: dict[str, Any] = {}

    def lookup():
        try:
            out["infos"] = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        except (OSError, UnicodeError) as e:
            out["error"] = e
        finally:
            LOOKUPS.release()
    try:
        t = threading.Thread(target=lookup, name="shelly-dns", daemon=True)
        t.start()
    except RuntimeError:
        LOOKUPS.release()
        raise ShellyError("unreachable") from None
    t.join(_left(deadline))
    if t.is_alive() or "infos" not in out:
        raise ShellyError("unreachable")
    addrs = [ai[4][0] for ai in out["infos"] if ai[0] == socket.AF_INET]
    if not addrs or not all(valid_host(a) for a in addrs):
        raise ShellyError("not_local")
    return addrs[0]


class _DeadlineSock(socket.socket):
    """The socket of one request with the deadline of the whole operation: every send and receive gets only the time
    that is left, so a relay that trickles its answer byte by byte is cut at the deadline (a plain socket timeout
    restarts with every byte). A real socket, so http.client's makefile and close work as usual."""

    deadline = 0.0

    def _arm(self) -> None:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("shelly: deadline")
        self.settimeout(min(left, TIMEOUT_S))

    def sendall(self, data, *args) -> None:
        self._arm()
        super().sendall(data, *args)

    def recv_into(self, buf, *args) -> int:
        self._arm()
        return super().recv_into(buf, *args)


class _Conn(http.client.HTTPConnection):
    """HTTP to the checked address (never the name again), within the deadline."""

    def __init__(self, ip: str, port: int, deadline: float):
        super().__init__(ip, port, timeout=TIMEOUT_S)
        self._deadline = deadline

    def connect(self) -> None:
        left = self._deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("shelly: deadline")
        sock = _DeadlineSock(socket.AF_INET, socket.SOCK_STREAM)
        sock.deadline = self._deadline
        try:
            sock.settimeout(min(left, TIMEOUT_S))
            sock.connect((self.host, self.port))
        except BaseException:
            sock.close()
            raise
        self.sock = sock


def _request(conn: http.client.HTTPConnection, path: str, headers: dict) -> tuple[int, dict, bytes]:
    conn.request("GET", path, headers=headers)
    resp = conn.getresponse()
    body = resp.read(MAX_BODY)
    return resp.status, {k.lower(): v for k, v in resp.getheaders()}, body


def _flag(doc: dict, key: str) -> bool:
    v = doc.get(key)
    if not isinstance(v, bool):
        raise ShellyError("bad_response")
    return v


def _digest(challenge: str | None, user: str, pw: str, path: str) -> str | None:
    """The Authorization header that answers a ``WWW-Authenticate: Digest`` challenge (RFC 7616): SHA-256 with qop auth
    only, what every Shelly Gen2+ sends. None for anything else (MD5, no algorithm, no qop, Basic): a weaker challenge
    is a downgrade the relay never asks for, so it is not answered."""
    if not challenge or not challenge.lower().startswith("digest "):
        return None
    params = {k.lower(): v.strip('"') if v.startswith('"') else v
              for k, v in re.findall(r'([A-Za-z]+)=("[^"]*"|[^,\s]+)', challenge[7:])}
    realm, nonce = params.get("realm"), params.get("nonce")
    algo = (params.get("algorithm") or "MD5").upper()
    qop = next((q for q in (params.get("qop") or "").replace(" ", "").split(",") if q == "auth"), None)
    if realm is None or nonce is None or algo != "SHA-256" or qop is None:
        return None

    def digest(s: str) -> str:
        return hashlib.sha256(s.encode("utf-8")).hexdigest()

    uri = path
    ha1, ha2 = digest(f"{user}:{realm}:{pw}"), digest(f"GET:{uri}")
    fields = {"username": user, "realm": realm, "nonce": nonce, "uri": uri, "algorithm": algo}
    cnonce, nc = secrets.token_hex(8), "00000001"
    fields.update(qop="auth", nc=nc, cnonce=cnonce, response=digest(f"{ha1}:{nonce}:{nc}:{cnonce}:auth:{ha2}"))
    quoted = {"qop", "nc", "algorithm"}
    return "Digest " + ", ".join(f'{k}={v}' if k in quoted else f'{k}="{v}"' for k, v in fields.items())

