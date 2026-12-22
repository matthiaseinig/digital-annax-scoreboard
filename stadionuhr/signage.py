"""The signage link, client side (docs/SIGNAGE.md): the LAN API of the hockey-signage screens on the rink network.

A screen is paired once with the 8-character code of its admin page (``POST /lan/v1/pair``), then switched by mode with
``PUT /lan/v1/mode`` and released with ``DELETE /lan/v1/mode`` (Bearer token, port 8080, 60 requests a minute per token).
This module holds what does not depend on the rest of the server: the allow list for screen addresses, the mode names the
StadionUhr sends, and the HTTP client. The service that decides what to send and when is signage_link.py.

Where it connects (an allow list, never a deny list): only an IPv4 address of the rink LAN (RFC 1918 or link-local) or a
``.local`` name, plain http on port 8080, no user, path or query. A name is looked up once per request and every address it
resolves to must be on the LAN (``not_local`` otherwise); the connection goes to the address that was checked, never to the
name again. Redirects are never followed: any 3xx is a failure.

Every call ends within ``TIMEOUT_S`` (2 s in total: name lookup, connect and the whole answer) and runs in a thread that is not the engine's, the event
loop or a request of the panel. The token is a secret: it only ever travels in the Authorization header, is never part of an
exception text and never logged. Failures are the fixed codes of ``SignageError``; nothing here quotes the server's text.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import re
import socket
import threading
import time
from collections.abc import Callable
from urllib.parse import urlsplit

from .lights.driver import LAN_NETS, LOOPBACK_NET

PORT = 8080                                  # the signage LAN API listens here and nowhere else
TIMEOUT_S = 2.0                              # one whole call: name lookup, connect, send and the answer
MAX_BODY = 4096                              # an answer is a few bytes; more is not read
MAX_SCREENS = 8
CLIENT_NAME = "StadionUhr"                   # the name the screen shows for this pairing
MODE_MINUTES = 25                            # every PUT lasts this long: the 10 minute refresh renews it, a dead StadionUhr releases the screens
SHUTDOWN_S = 3.0                             # a clean shutdown releases the screens within this long, however many answer
REFRESH_S = 600                              # every screen hears the mode again every 10 minutes (a rebooted one catches up)
RETRY_S = 30                                 # a screen that failed is tried again after this long

# The mode names sent to the screens (PUT /lan/v1/mode). Stable, lower case; the signage config maps them to scenes
# (``stadionuhr.modeMap``). IDLE is never sent as a mode: the start screen releases the screens (DELETE).
MODES = ("game", "pregame", "eisdisco", "freier-lauf", "eiskunstlauf", "training")
IDLE = "idle"
DEFAULT_RELEASE = (IDLE,)
RELEASE_PATTERN = "^(" + "|".join((*MODES, IDLE)) + ")$"
DISCO_MODES = {"disco": "eisdisco", "free": "freier-lauf", "figure": "eiskunstlauf", "training": "training"}

_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"              # no leading zero: 010 is not read as 8 or 10
_IPV4 = re.compile(rf"^{_OCTET}(?:\.{_OCTET}){{3}}$")
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"        # the agent's pairing codes (its lan.py): no 0, 1, I, L, O
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
TOKEN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class SignageError(Exception):
    """A failure with a fixed code (never the text of the screen, never a value that was sent):
    bad_address, bad_code, bad_name, duplicate, too_many, screen_full, not_local, unreachable, rejected, unmapped, rate_limited, failed."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def normalise_code(text) -> str | None:
    """The pairing code as the agent wants it: upper case, spaces and hyphens ignored, 8 characters of its alphabet; else None."""
    if not isinstance(text, str) or len(text) > 40:
        return None
    code = text.replace(" ", "").replace("-", "").upper()
    return code if len(code) == 8 and all(c in CODE_ALPHABET for c in code) else None


def mode_name(engine) -> str:
    """The mode the StadionUhr is in now, as the name sent to the screens: ``eisdisco``, ``freier-lauf``, ``eiskunstlauf``,
    ``training`` (the Eisdisco mechanism's kinds), ``game`` (a game is on the board or "Spiel beginnen" was pressed),
    ``pregame`` (the warm-up countdown before a game) or ``idle`` (the start page: a fresh game with the clock showing)."""
    if engine.disco:
        return DISCO_MODES.get(engine.disco_kind, "eisdisco")
    board = engine.board
    if not board.is_pristine():
        return "game"
    if board.pregame_active:
        return "pregame" if board.pregame_mode == "countdown" else IDLE
    return "game"


def _split_hostport(netloc: str) -> str | None:
    """The host of ``host`` or ``host:8080``; None for any other port, an empty port or anything with more colons."""
    if netloc.count(":") > 1:
        return None
    host, _, port = netloc.partition(":")
    if ":" in netloc and port != str(PORT):
        return None
    return host


def parse_address(text, allow_loopback: bool = False) -> str | None:
    """The host to store for an address an admin typed, or None. Accepts ``host``, ``host:8080`` and ``http://host[:8080][/]``
    where host is an IPv4 address of the rink LAN (RFC 1918 or link-local; loopback only for tests) or a ``.local`` name."""
    if not isinstance(text, str):
        return None
    t = text.strip(" ")
    if not t or len(t) > 300:
        return None
    if "://" in t:
        try:
            parts = urlsplit(t)
        except ValueError:
            return None
        if parts.scheme != "http" or parts.path not in ("", "/") or parts.query or parts.fragment or "?" in t or "#" in t:
            return None
        netloc = parts.netloc
    else:
        netloc = t
    if "@" in netloc or "/" in netloc:
        return None
    host = _split_hostport(netloc)
    if host is None:
        return None
    host = host.lower()
    if _IPV4.fullmatch(host):
        return host if _on_lan(host, allow_loopback) else None
    labels = host.split(".")
    if len(host) > 253 or len(labels) < 2 or labels[-1] != "local" or not all(_LABEL.fullmatch(x) for x in labels):
        return None
    return host


def _on_lan(ip: str, allow_loopback: bool) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    if addr in LOOPBACK_NET:
        return allow_loopback
    return any(addr in n for n in LAN_NETS)


def _system_resolver(port: int) -> Callable[[str], list[str]]:
    def resolve(host: str) -> list[str]:
        if _IPV4.fullmatch(host):
            return [host]                            # a literal address is not looked up
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        return list(dict.fromkeys(i[4][0] for i in infos))
    return resolve


class Client:
    """Calls to one signage screen. Stateless: the host and the token come with every call.

    ``port`` is the signage LAN port; only tests use another one (a fake screen on 127.0.0.1) together with
    ``allow_loopback``. ``resolver`` (host to a list of addresses) is the name lookup; tests replace it."""

    def __init__(self, port: int = PORT, allow_loopback: bool = False, timeout: float = TIMEOUT_S,
                 resolver: Callable[[str], list[str]] | None = None):
        self.port, self.allow_loopback, self.timeout = port, allow_loopback, timeout
        self.resolver = resolver or _system_resolver(port)

    # ---- calls ---------------------------------------------------------------------------------------------------
    def pair(self, host: str, code: str, name: str = CLIENT_NAME) -> tuple[str, str]:
        """Pair with the one-time ``code``: (token, token id). The caller stores the token and never logs it."""
        status, doc = self._call(host, "POST", "/lan/v1/pair", {"code": code, "name": name})
        if status == 429:
            raise SignageError("rate_limited")
        if status == 409:
            raise SignageError("screen_full")             # the screen holds too many pairings: remove old ones there
        if status in (400, 401, 403, 404):
            raise SignageError("bad_code")
        if not 200 <= status < 300 or not isinstance(doc, dict):
            raise SignageError("failed")
        token, token_id = doc.get("token"), doc.get("tokenId")
        if not (isinstance(token, str) and TOKEN_RE.fullmatch(token) and isinstance(token_id, str)
                and TOKEN_ID_RE.fullmatch(token_id)):
            raise SignageError("failed")
        return token, token_id

    def put_mode(self, host: str, token: str, mode: str) -> None:
        self._checked(*self._call(host, "PUT", "/lan/v1/mode", {"mode": mode, "minutes": MODE_MINUTES}, token), unmapped=True)

    def clear_mode(self, host: str, token: str) -> None:
        self._checked(*self._call(host, "DELETE", "/lan/v1/mode", None, token))

    @staticmethod
    def _checked(status: int, _doc, unmapped: bool = False) -> None:
        if 200 <= status < 300:
            return
        if status in (401, 403):
            raise SignageError("rejected")
        if status == 429:
            raise SignageError("rate_limited")
        if status == 400 and unmapped:
            raise SignageError("unmapped")                 # 400 "Unbekannter Modus.": not in the screen's modeMap
        raise SignageError("failed")

    # ---- one request ---------------------------------------------------------------------------------------------
    def _lookup(self, host: str, deadline: float) -> list[str]:
        """The addresses of ``host`` from the resolver, in a thread that is given up on at the deadline (a name lookup
        can hang far longer than any socket timeout)."""
        box: list = []

        def run() -> None:
            try:
                box.append(self.resolver(host))
            except Exception:                        # OSError or a broken resolver: the same answer
                box.append(None)
        t = threading.Thread(target=run, name="signage-lookup", daemon=True)
        t.start()
        t.join(max(0.0, deadline - time.monotonic()))
        if t.is_alive() or not box or not box[0]:
            raise SignageError("unreachable")
        return box[0]

    def _address(self, host: str, deadline: float) -> str:
        """The address to connect to: the one checked here, so a name is never looked up a second time."""
        ips = self._lookup(host, deadline)
        if not all(_on_lan(ip, self.allow_loopback) for ip in ips):
            raise SignageError("not_local")
        return ips[0]

    def _call(self, host: str, method: str, path: str, body: dict | None = None, token: str | None = None):
        """One request that ends within ``timeout`` in total (name lookup, connect, send and the whole answer): a timer
        closes the socket at the deadline, so a screen that trickles its answer byte by byte is cut off too."""
        deadline = time.monotonic() + self.timeout
        ip = self._address(host, deadline)
        headers = {"Host": f"{host}:{self.port}", "Accept": "application/json", "Connection": "close"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = "Bearer " + token
        conn = _Conn(ip, self.port, deadline)
        try:
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            raw = resp.read(MAX_BODY)
            status = resp.status                     # a 3xx stays a 3xx: nothing follows a redirect
        except (OSError, http.client.HTTPException):
            raise SignageError("unreachable") from None
        finally:
            conn.close()
        try:
            doc = json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            doc = None
        return status, doc


class _DeadlineSock(socket.socket):
    """The socket of one request with the deadline of the whole call: every send and receive gets only the time that is
    left, so a screen that trickles its answer byte by byte is cut at the deadline (a plain socket timeout restarts with
    every byte). A real socket, so http.client's makefile and close work as usual."""

    deadline = 0.0

    def _arm(self) -> None:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("signage: deadline")
        self.settimeout(left)

    def sendall(self, data, *args) -> None:
        self._arm()
        super().sendall(data, *args)

    def recv_into(self, buf, *args) -> int:
        self._arm()
        return super().recv_into(buf, *args)


class _Conn(http.client.HTTPConnection):
    """An HTTP connection to the checked address, within the deadline."""

    def __init__(self, ip: str, port: int, deadline: float):
        super().__init__(ip, port, timeout=max(0.05, deadline - time.monotonic()))
        self._deadline = deadline

    def connect(self) -> None:
        sock = _DeadlineSock(socket.AF_INET, socket.SOCK_STREAM)
        sock.deadline = self._deadline
        try:
            sock._arm()
            sock.connect((self.host, self.port))
        except BaseException:
            sock.close()
            raise
        self.sock = sock
