"""Team crest helpers: safe download of an image from a user-given URL, and checks on image content.

The fetch is the only place where the server makes an outgoing request on behalf of a user, so it is strict:
http/https only, the host is resolved here and every address must be public (re-checked on each redirect, at most 3),
the connection goes to the checked address (no second DNS lookup), connect timeout 5 s, total 15 s, at most 1 MB
read while streaming, no credentials and no cookies are sent. Resolver and connector are injectable for tests.
"""
from __future__ import annotations

import colorsys
import html
import http.client
import ipaddress
import re
import socket
import ssl
import struct
import threading
import time
import zlib
from typing import Callable
from urllib.parse import urljoin, urlsplit

MAX_BYTES = 1024 * 1024
MAX_REDIRECTS = 3
CONNECT_TIMEOUT = 5.0
TOTAL_TIMEOUT = 15.0


class FetchError(Exception):
    """Carries an HTTP status for the API and a message for the operator."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def is_public(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return not (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_reserved
                or a.is_unspecified or (isinstance(a, ipaddress.IPv4Address) and a in ipaddress.ip_network("100.64.0.0/10")))


def resolve_public(host: str, port: int, resolver=socket.getaddrinfo) -> str:
    """The first address of ``host``; refuses if ANY of its addresses is not public (no pick-the-good-one tricks)."""
    try:
        infos = resolver(host, port, type=socket.SOCK_STREAM)
    except OSError as e:
        raise FetchError(400, f"Host nicht gefunden: {host}") from e
    ips = [i[4][0] for i in infos]
    if not ips:
        raise FetchError(400, f"Host nicht gefunden: {host}")
    for ip in ips:
        if not is_public(ip):
            raise FetchError(400, "Adresse nicht erlaubt (nur öffentliche Server)")
    return ips[0]


def _expired(deadline: float, fired: threading.Event) -> bool:
    return fired.is_set() or time.monotonic() >= deadline


class _DeadlineResponse:
    """Wraps the HTTP response so no single read can block past the total deadline: the socket timeout is set to
    the time that is left before every read, and read1 returns what one recv gives instead of waiting for n bytes.
    Whatever a read raises or returns once the deadline has passed (the watchdog cut the socket) is a TimeoutError."""

    def __init__(self, resp, sock, deadline: float, watchdog: threading.Timer, fired: threading.Event):
        self._resp, self._sock, self._deadline, self._watchdog, self._fired = resp, sock, deadline, watchdog, fired
        self.status = resp.status

    def getheader(self, name):
        return self._resp.getheader(name)

    def read(self, n):
        # The body is complete: with "Connection: close" from the server, http.client closed the response and with it
        # the socket after the last byte (#247). Touching that socket again (settimeout) would be EBADF.
        if self._resp.isclosed():
            return b""
        left = self._deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("total timeout")
        self._sock.settimeout(left)
        try:
            chunk = self._resp.read1(n)
        except (OSError, http.client.HTTPException) as e:     # IncompleteRead, reset: after the deadline a timeout
            if _expired(self._deadline, self._fired):
                raise TimeoutError("total timeout") from e
            raise
        if not chunk and _expired(self._deadline, self._fired):   # the watchdog cut the socket: not a complete body
            raise TimeoutError("total timeout")
        return chunk

    def close(self):
        self._watchdog.cancel()
        self._watchdog.join()          # the timer thread is gone before the socket is closed
        self._resp.close()


def real_connect(scheme: str, host: str, ip: str, port: int, path: str, timeout_left: float,
                 headers: dict[str, str] | None = None):
    """One GET to the already checked ``ip``. Returns an object with status, getheader() and read(n).
    ``timeout_left`` is a hard deadline for connect, headers and body: a watchdog shuts the socket down when it runs
    out (so a server that drips the headers cannot hold the request), and every body read gets the remaining time.
    Once the deadline has passed, any error it causes (RemoteDisconnected, BadStatusLine, IncompleteRead, a reset) is
    raised as TimeoutError, so callers see a timeout and not a protocol error."""
    deadline = time.monotonic() + timeout_left
    fired = threading.Event()
    sock = socket.create_connection((ip, port), timeout=min(CONNECT_TIMEOUT, timeout_left))
    sock.settimeout(max(0.05, deadline - time.monotonic()))
    if scheme == "https":
        sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)

    def expire() -> None:
        fired.set()
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    watchdog = threading.Timer(max(0.0, deadline - time.monotonic()), expire)
    watchdog.daemon = True
    watchdog.start()
    try:
        conn = http.client.HTTPConnection(host, port)
        conn.sock = sock
        default_port = 443 if scheme == "https" else 80
        conn.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
        conn.putheader("Host", host if port == default_port else f"{host}:{port}")
        conn.putheader("User-Agent", "StadionUhr")
        extra = headers or {}
        conn.putheader("Accept", extra.get("Accept", "image/png,image/svg+xml,*/*;q=0.1"))
        for k, v in extra.items():
            if k != "Accept":
                conn.putheader(k, v)
        conn.putheader("Connection", "close")
        conn.endheaders()
        sock.settimeout(max(0.05, deadline - time.monotonic()))
        resp = conn.getresponse()
    except BaseException as e:
        watchdog.cancel()
        watchdog.join()
        sock.close()
        if isinstance(e, (OSError, http.client.HTTPException)) and _expired(deadline, fired):
            raise TimeoutError("total timeout") from e
        raise
    out = _DeadlineResponse(resp, sock, deadline, watchdog, fired)
    out.close_conn = conn.close   # type: ignore[attr-defined]
    return out


def fetch_image(url: str, *, resolver=socket.getaddrinfo, connect: Callable = real_connect,
                max_bytes: int = MAX_BYTES, clock: Callable[[], float] = time.monotonic) -> bytes:
    start = clock()
    url = (url or "").strip()
    for hop in range(MAX_REDIRECTS + 1):
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise FetchError(400, "Die Adresse muss mit http:// oder https:// beginnen")
        if parts.username or parts.password:
            raise FetchError(400, "Adressen mit Zugangsdaten sind nicht erlaubt")
        host = parts.hostname
        if not host:
            raise FetchError(400, "Ungültige Adresse")
        try:
            port = parts.port or (443 if parts.scheme == "https" else 80)
        except ValueError as e:
            raise FetchError(400, "Ungültiger Port") from e
        ip = resolve_public(host, port, resolver)
        path = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
        left = TOTAL_TIMEOUT - (clock() - start)
        if left <= 0:
            raise FetchError(504, "Zeitüberschreitung beim Laden")
        try:
            resp = connect(parts.scheme, host, ip, port, path, left)
        except (OSError, http.client.HTTPException) as e:
            if isinstance(e, TimeoutError) or clock() - start >= TOTAL_TIMEOUT:
                raise FetchError(504, "Zeitüberschreitung beim Laden") from e
            raise FetchError(502, f"Download fehlgeschlagen: {e}") from e
        try:
            if resp.status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location")
                if not loc:
                    raise FetchError(502, "Weiterleitung ohne Ziel")
                if hop == MAX_REDIRECTS:
                    raise FetchError(400, "Zu viele Weiterleitungen")
                url = urljoin(url, loc)
                continue
            if resp.status != 200:
                raise FetchError(502, f"Server antwortet mit {resp.status}")
            declared = resp.getheader("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError(413, "Bild zu groß (max. 1 MB)")
            buf = bytearray()
            while True:
                if clock() - start > TOTAL_TIMEOUT:
                    raise FetchError(504, "Zeitüberschreitung beim Laden")
                try:
                    chunk = resp.read(16384)
                except (OSError, http.client.HTTPException) as e:
                    if isinstance(e, TimeoutError) or clock() - start >= TOTAL_TIMEOUT:
                        raise FetchError(504, "Zeitüberschreitung beim Laden") from e
                    raise FetchError(502, f"Download fehlgeschlagen: {e}") from e
                if not chunk:
                    if declared and declared.isdigit() and len(buf) < int(declared):      # cut short: not an image
                        raise FetchError(502, "Download fehlgeschlagen: Antwort unvollständig")
                    return bytes(buf)
                buf += chunk
                if len(buf) > max_bytes:
                    raise FetchError(413, "Bild zu groß (max. 1 MB)")
        finally:
            for closer in (getattr(resp, "close", None), getattr(resp, "close_conn", None)):
                if closer:
                    try:
                        closer()
                    except Exception:  # noqa: BLE001
                        pass
    raise FetchError(400, "Zu viele Weiterleitungen")


_SVG_BAD = re.compile(r"<\s*(?:[\w.-]+:)?(script|foreignobject|iframe|object|embed|audio|video)\b|[\s:/\"']on\w+\s*=|javascript:|<!entity|"
                      r"attributename\s*=\s*[\"']\s*(?:[\w.-]+:)?href|"
                      r"(?:xlink:)?href\s*=\s*[\"']\s*(?!#|data:image/(?:png|jpeg|gif|webp);)[^\"']", re.I)


def svg_is_safe(data: bytes) -> bool:
    """Crests are shown as an image and served with a CSP that forbids scripts; this also refuses what has no
    business in a crest (scripts, event handlers, embedded documents, entities, links to other files).
    The text is checked the way a parser would read it: character references are decoded first (``jav&#x61;script:``),
    and element names may carry a namespace prefix (``<s:script>``). Animations that target an href are refused."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")) or b"\x00" in data:
        return False                                # a UTF-16/32 BOM or NULs: the checks below could not read it
    decl = re.match(rb"\s*(?:\xef\xbb\xbf)?<\?xml[^>]*?encoding\s*=\s*[\"']([^\"']*)", data[:512], re.IGNORECASE)
    if decl and decl.group(1).decode("ascii", "ignore").lower() not in ("utf-8", "utf8", "us-ascii", "ascii"):
        return False                                # another encoding would hide the words from these checks
    text = data.decode("utf-8", "ignore")
    for _ in range(3):
        decoded = html.unescape(text)
        if decoded == text:
            break
        text = decoded
    return _SVG_BAD.search(text) is None


# ---- colour of a crest ----------------------------------------------------------------------------------
# Pillow is not a dependency of the clock (pyproject.toml, docs/INSTALL), so a PNG is decoded here with zlib.
# SVG crests get no automatic colour (rendering one needs a rasteriser); the user picks the colour.
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
MAX_PIXELS = 1024 * 1024          # refused before anything is decoded
MAX_RAW = 320 * 1024              # decompressed bytes (the filtered rows): about 0.2 s of pure-Python unfiltering (Paeth, x86)


def png_pixels(data: bytes):
    """Yields (r, g, b, a) of a PNG (8 or 16 bit, palette up to 8 bit, not interlaced), thinned to about 40000
    pixels; None when the file is not such a PNG or is too large. Bounded: pixels, decompressed size (checked from the
    header, before decoding), memory (the image is inflated in 64 KB steps and only the previous row is kept) and CPU.
    A damaged data stream raises ValueError while the pixels are read."""
    if not data.startswith(_PNG_MAGIC):
        return None
    pos, ihdr, idat, plte, trns = 8, None, bytearray(), b"", b""
    try:
        while pos + 8 <= len(data):
            n, kind = struct.unpack(">I4s", data[pos:pos + 8])
            body = data[pos + 8:pos + 8 + n]
            pos += 12 + n
            if kind == b"IHDR":
                ihdr = struct.unpack(">IIBBBBB", body)
            elif kind == b"PLTE":
                plte = body
            elif kind == b"tRNS":
                trns = body
            elif kind == b"IDAT":
                idat += body
            elif kind == b"IEND":
                break
    except struct.error:
        return None
    if ihdr is None:
        return None
    w, hgt, depth, ctype, _, _, interlace = ihdr
    if interlace or ctype not in _CHANNELS or depth not in (1, 2, 4, 8, 16) or (ctype != 3 and depth < 8) \
            or w < 1 or hgt < 1 or w * hgt > MAX_PIXELS or (ctype == 3 and not plte):
        return None
    bpp_bits = _CHANNELS[ctype] * depth
    stride = (w * bpp_bits + 7) // 8
    expected = (stride + 1) * hgt
    if expected > MAX_RAW:
        return None
    bpp = max(1, bpp_bits // 8)
    step = max(1, int(((w * hgt) / 40000) ** 0.5))
    pal = [tuple(plte[i:i + 3]) for i in range(0, len(plte) - 2, 3)]

    def rows():
        """The unfiltered rows that are sampled (every ``step``-th), inflated and unfiltered one at a time."""
        d, inp, ipos, tail = zlib.decompressobj(), bytes(idat), 0, b""
        pending, prev, y = bytearray(), bytearray(stride), 0
        while y < hgt:
            while len(pending) < stride + 1:
                if d.eof or (not tail and ipos >= len(inp)):
                    raise ValueError("short image data")
                if not tail:
                    tail, ipos = inp[ipos:ipos + 16384], ipos + 16384
                out = d.decompress(tail, 65536)
                tail = d.unconsumed_tail
                pending += out
            ft, line = pending[0], pending[1:stride + 1]
            del pending[:stride + 1]
            if ft == 1:
                for i in range(bpp, stride):
                    line[i] = (line[i] + line[i - bpp]) & 255
            elif ft == 2:
                for i in range(stride):
                    line[i] = (line[i] + prev[i]) & 255
            elif ft == 3:
                for i in range(stride):
                    line[i] = (line[i] + (((line[i - bpp] if i >= bpp else 0) + prev[i]) >> 1)) & 255
            elif ft == 4:
                for i in range(min(bpp, stride)):
                    line[i] = (line[i] + prev[i]) & 255
                for i in range(bpp, stride):
                    a, b, c = line[i - bpp], prev[i], prev[i - bpp]
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - c - c)
                    line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            elif ft != 0:
                raise ValueError("bad filter")
            if y % step == 0:
                yield line
            prev = line
            y += 1

    def gen():
        for line in rows():
            for x in range(0, w, step):
                if ctype == 3:
                    idx = (line[x * depth // 8] >> (8 - depth - (x * depth) % 8)) & ((1 << depth) - 1) if depth < 8 else line[x]
                    if idx >= len(pal):
                        continue
                    yield (*pal[idx], trns[idx] if idx < len(trns) else 255)
                    continue
                o = x * bpp_bits // 8
                v = [line[o + k * (depth // 8)] for k in range(_CHANNELS[ctype])]   # 16 bit: the high byte
                if ctype == 0:
                    yield (v[0], v[0], v[0], 255)
                elif ctype == 4:
                    yield (v[0], v[0], v[0], v[1])
                elif ctype == 2:
                    yield (v[0], v[1], v[2], 255)
                else:
                    yield tuple(v)
    return gen()


def dominant_color(png: bytes) -> str | None:
    """The dominant saturated colour of a PNG crest as "#rrggbb", or None (not a readable PNG, or nothing qualifies).
    Transparent pixels (alpha < 128), near-white, near-black and greys are ignored; the rest is counted in 12 hue
    buckets of 30 degrees, the fullest bucket wins and its colour is the mean of its pixels."""
    px = png_pixels(png)
    if px is None:
        return None
    count, total = [0] * 12, [[0, 0, 0] for _ in range(12)]
    try:
        for r, g, b, a in px:
            if a < 128:
                continue
            hh, ss, vv = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
            if ss < 0.35 or vv < 0.2 or (vv > 0.95 and ss < 0.5):
                continue
            k = int(hh * 12) % 12
            count[k] += 1
            for i, c in enumerate((r, g, b)):
                total[k][i] += c
    except (ValueError, zlib.error):
        return None
    best = max(range(12), key=count.__getitem__)
    if count[best] == 0:
        return None
    return "#" + "".join(f"{round(c / count[best]):02x}" for c in total[best])
