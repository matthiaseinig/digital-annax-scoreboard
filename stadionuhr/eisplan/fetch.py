"""Download of the ICS feed: https only (also across redirects), public addresses only, connect/read timeout, an overall
deadline that also holds while a server trickles, size limit. The feed URL is a secret (its path holds a token): errors
carry short fixed texts, never the URL, and ``redact`` removes it from any text that might quote it.

Public addresses only: the host must be a name (no IP literal), and every address it resolves to must be global
(no loopback, private, link-local, CGNAT, multicast or unspecified address); IPv6 forms that carry an IPv4 address
(IPv4-mapped, NAT64 64:ff9b::/96) are judged by that IPv4 address, tunnel and legacy forms (IPv4-compatible ::/96,
6to4 2002::/16, Teredo 2001::/32, local NAT64 64:ff9b:1::/48, IPv4-translated ::ffff:0:0:0/96) are refused. The check runs on every connection, so
also after a redirect, and the connection goes to the checked address (no second lookup). A refused target always
reports ``NOT_ALLOWED``. Proxies from the environment are not used. The name lookup runs in a helper thread inside the
overall deadline (at most ``DNS_SLOTS`` lookups at once; one that outlives the deadline is abandoned and keeps its
slot until it returns). Control characters in the address are refused.

No conditional GET: the whole window is recomputed from every download (one download every 6 hours).
"""

from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

TIMEOUT_S = 20
DEADLINE_S = 60
MAX_BYTES = 8 * 1024 * 1024
URL_MAX = 500
USER_AGENT = "StadionUhr-Eisplan/1"
NOT_ALLOWED = "the feed address is not allowed"
TOO_LONG = "the download took too long"
NUMERIC_HOST_RE = re.compile(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*\.?", re.IGNORECASE)
NAT64 = ipaddress.ip_network("64:ff9b::/96")
REFUSED_V6 = tuple(ipaddress.ip_network(n) for n in ("::/96", "2002::/16", "2001::/32", "64:ff9b:1::/48", "::ffff:0:0:0/96"))
DNS_SLOTS = 2
_dns_slots = threading.BoundedSemaphore(DNS_SLOTS)


class FetchError(Exception):
    """``reason`` is safe to show and log. ``refused``: the server turned us away (back off for hours, not minutes)."""

    def __init__(self, reason: str, refused: bool = False):
        super().__init__(reason)
        self.reason, self.refused = reason, refused


@dataclass(frozen=True)
class Fetched:
    data: bytes


def _numeric_host(host: str) -> bool:
    """An IP literal in any spelling (``127.0.0.1``, ``[::1]``, ``2130706433``, ``0x7f.1``)."""
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        return True
    except ValueError:
        return bool(NUMERIC_HOST_RE.fullmatch(host))


def _target_ok(url: str) -> bool:
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port                      # noqa: B018 (raises ValueError for a broken port)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(host) and not _numeric_host(host)


def valid_url(url: object) -> bool:
    if not isinstance(url, str) or not url or len(url) > URL_MAX:
        return False
    if any(c.isspace() or ord(c) < 0x20 or ord(c) == 0x7F for c in url):
        return False
    return _target_ok(url)


def public_address(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except ValueError:
        return False
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        elif any(ip in net for net in REFUSED_V6):
            return False
    return ip.is_global and not ip.is_multicast


def _resolve(host: str, port: int, wait_s: float) -> list:
    """``getaddrinfo`` in a helper thread; the caller waits at most ``wait_s`` (TOO_LONG after that). At most
    ``DNS_SLOTS`` lookups run at once: an abandoned lookup keeps its slot until it returns, so a resolver that hangs
    never piles up threads."""
    end = time.monotonic() + wait_s
    if not _dns_slots.acquire(timeout=max(wait_s, 0.0)):
        raise FetchError(TOO_LONG)
    box: dict = {}
    done = threading.Event()

    def run() -> None:
        try:
            box["infos"] = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except Exception as e:
            box["error"] = e
        finally:
            _dns_slots.release()
            done.set()
    try:
        threading.Thread(target=run, name="eisplan-dns", daemon=True).start()
    except RuntimeError:
        _dns_slots.release()
        raise FetchError("network error (RuntimeError)") from None
    if not done.wait(max(end - time.monotonic(), 0.0)):
        raise FetchError(TOO_LONG)
    if "error" in box:
        raise FetchError(f"network error ({type(box['error']).__name__})")
    return box["infos"]


def host_of(url: str | None) -> str | None:
    return urlsplit(url).hostname if url else None


def redact(text: str, url: str | None) -> str:
    """Remove the feed URL (and its path and query, where the token is) from ``text``."""
    if not url:
        return text
    parts = urlsplit(url)
    for secret in (url, parts.path, parts.query):
        if len(secret) > 3:
            text = text.replace(secret, "[feed]")
    return text


class _Guard:
    """One download (redirects included): the address check for every connection and the overall deadline. A timer
    shuts the open sockets down when the deadline passes, so a blocked connect, handshake or read ends at once."""

    def __init__(self, deadline_s: float, allow_private: bool):
        self.end = time.monotonic() + deadline_s
        self.allow_private = allow_private
        self.expired = False
        self._socks: list[socket.socket] = []
        self._lock = threading.Lock()
        self._timer = threading.Timer(max(deadline_s, 0.0), self._expire)
        self._timer.daemon = True

    def start(self) -> None:
        self._timer.start()

    def cancel(self) -> None:
        self._timer.cancel()

    def remaining(self) -> float:
        return self.end - time.monotonic()

    def _expire(self) -> None:
        with self._lock:
            self.expired = True
            socks = list(self._socks)
        for s in socks:
            _shutdown(s)

    def register(self, sock: socket.socket) -> None:
        with self._lock:
            self._socks.append(sock)
            expired = self.expired
        if expired:
            _shutdown(sock)

    def tighten(self, timeout: float) -> None:
        """Before each read: the socket timeout is at most what is left of the deadline."""
        left = self.remaining()
        if left <= 0 or self.expired:
            raise FetchError(TOO_LONG)
        with self._lock:
            socks = list(self._socks)
        for s in socks:
            try:
                s.settimeout(min(timeout, left))
            except OSError:
                pass

    def connect(self, address, timeout=None, source_address=None, *args) -> socket.socket:
        """``socket.create_connection`` with the address check, connecting to the checked address only."""
        host, port = address[0], address[1]
        if self.remaining() <= 0 or self.expired:
            raise FetchError(TOO_LONG)
        infos = _resolve(host, port, self.remaining())
        if not infos or not (self.allow_private or all(public_address(i[4][0]) for i in infos)):
            raise FetchError(NOT_ALLOWED)
        per_op = timeout if isinstance(timeout, (int, float)) and timeout > 0 else TIMEOUT_S
        last: Exception | None = None
        for family, type_, proto, _, sockaddr in infos:
            left = self.remaining()
            if left <= 0:
                raise FetchError(TOO_LONG)
            sock = socket.socket(family, type_, proto)
            self.register(sock)
            try:
                sock.settimeout(min(per_op, left))
                sock.connect(sockaddr)
                return sock
            except OSError as e:
                last = e
                sock.close()
        raise last if last is not None else FetchError("network error")


def _shutdown(sock: socket.socket) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise FetchError("redirect to a non-https address")
        if not _target_ok(newurl):
            raise FetchError(NOT_ALLOWED)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _GuardedHttps(urllib.request.HTTPSHandler):
    def __init__(self, guard: _Guard, context: ssl.SSLContext | None):
        super().__init__(context=context)
        self.guard = guard

    def https_open(self, req):
        guard = self.guard

        class Conn(http.client.HTTPSConnection):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                self._create_connection = guard.connect

            def connect(self):
                super().connect()
                guard.register(self.sock)          # the TLS socket (the plain one was registered while connecting)

        return self.do_open(Conn, req, context=self._context)


def fetch(url: str, timeout: float = TIMEOUT_S, max_bytes: int = MAX_BYTES, deadline_s: float = DEADLINE_S, *,
          allow_private: bool = False, context: ssl.SSLContext | None = None) -> Fetched:
    """``allow_private`` and ``context`` exist for the tests (a local TLS server); production never sets them."""
    if not valid_url(url):
        raise FetchError("the feed address must be an https address")
    headers = {"User-Agent": USER_AGENT, "Accept": "text/calendar, */*;q=0.1"}
    guard = _Guard(deadline_s, allow_private)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _HttpsOnly(), _GuardedHttps(guard, context))
    guard.start()
    try:
        with opener.open(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
            declared = resp.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError("the feed is too large")
            chunks, size = [], 0
            while True:
                guard.tighten(timeout)
                chunk = resp.read(64 * 1024)
                if guard.expired or guard.remaining() < 0:
                    raise FetchError(TOO_LONG)        # a shut-down socket reads as the end: never take it as data
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise FetchError("the feed is too large")
                chunks.append(chunk)
            return Fetched(b"".join(chunks))
    except FetchError:
        raise
    except urllib.error.HTTPError as e:
        raise FetchError(f"http {e.code}", refused=e.code in (401, 403, 404, 429, 503)) from None
    except Exception as e:
        if guard.expired:
            raise FetchError(TOO_LONG) from None
        if isinstance(e, TimeoutError):
            raise FetchError("timeout") from None
        reason = getattr(e, "reason", e)
        if isinstance(reason, FetchError):
            raise reason from None
        if isinstance(reason, TimeoutError):
            raise FetchError("timeout") from None
        raise FetchError(f"network error ({type(reason).__name__})") from None
    finally:
        guard.cancel()
