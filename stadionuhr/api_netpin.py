"""HTTP API for the static IP address of the StadionUhr (stadionuhr/netpin.py, docs/INSTALL.md#9-wi-fi-at-home-and-at-the-rink).

    GET  /api/system/net            admin           {interface, type, connection, method, address, prefix, gateway,
                                                     dns, pending, available, error, simulated, rollback_s}
    POST /api/system/net/static     admin session   {keep: true} (pin the current DHCP lease) or
                                                     {address, prefix, gateway, dns: [..]} -> 202 {token, kind,
                                                     address, deadline, rollback_s, confirm_urls, same_origin}
    POST /api/system/net/dhcp       admin session   back to DHCP -> 202, same answer
    POST /api/system/net/revert     admin session   "Rückgängig": restore the old settings now (pending or stuck)
                                                     -> {rolled_back, fallback?: "dhcp"}
    POST /api/system/net/reset      admin session   "Zurück zu DHCP" while a change is pending or stuck: DHCP at once,
                                                     no timer -> {reset, up}; 410 not_pending otherwise
    POST /api/system/net/confirm    public, token   body: the token as text/plain (cross-origin callers must send
                                                     exactly this: a JSON content type needs a CORS preflight and
                                                     OPTIONS is not answered; JSON {"token"} works same-origin only),
                                                     at most
                                                     CONFIRM_BODY_MAX bytes (413), CONFIRM_MAX per client address and
                                                     CONFIRM_WINDOW_S (429); must come from another device (never the
                                                     Pi itself: 403 self_confirm), reach the server at the new address
                                                     (static) before the deadline, and the gateway must answer (409
                                                     gateway_unreachable)
    GET  /net-keep                  public          the page a phone opens from the touch panel's QR code
                                                     (``/net-keep#<token>``): it sends the token from the fragment

static, dhcp and reset answer 409 ``clock_running`` while the game clock runs; revert and confirm do
not change anything the timer would not. The change runs after the 202 is sent (it may cut this connection). Without a
confirm the helper's timer restores the old settings after ``rollback_s``. The confirm answers with
``Access-Control-Allow-Origin: *``: the panel that asked for the change still runs on the old address and sends the
token across origins; the token is the credential (one change, 128 bits, valid until the deadline), no cookie is
involved.

Failures answer ``{"detail": {"code": "<code>", "message": "<German text>"}}``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import socket
import threading
from typing import Callable

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from .auth import Auth
from .netpin import NetError, NetPin, check_static

TEXT = {
    "bad_request": "Ungültige Anfrage.",
    "bad_address": "Ungültige IP-Adresse.",
    "not_private": "Die Adresse muss aus einem privaten Netz stammen (10.x, 172.16 bis 172.31, 192.168.x).",
    "bad_prefix": "Ungültige Netzmaske (Präfix 8 bis 30).",
    "bad_gateway": "Ungültiges Gateway.",
    "gateway_outside": "Das Gateway liegt nicht im selben Netz wie die Adresse.",
    "bad_dns": "Ungültiger DNS-Server (eine bis drei IPv4-Adressen).",
    "no_connection": "Keine aktive LAN- oder WLAN-Verbindung gefunden.",
    "pending": "Eine Änderung wartet noch auf die Bestätigung.",
    "not_pending": "Keine Änderung wartet auf die Bestätigung.",
    "not_applied": "Die Änderung wird gerade angewendet. Gleich noch einmal.",
    "expired": "Zu spät: die alte Einstellung ist wiederhergestellt.",
    "wrong_address": "Die Bestätigung muss über die neue Adresse kommen.",
    "self_confirm": "Bestätigen muss ein anderes Gerät (Handy oder Tablet) über die neue Adresse, nicht der Pi "
                    "selbst.",
    "gateway_unreachable": "Das Gateway (Router) antwortet unter der neuen Einstellung nicht; nicht bestätigt.",
    "unsupported_current_settings": "Die aktuelle Netzwerk-Einstellung ließe sich nicht wiederherstellen; nichts wurde "
                                    "geändert.",
    "bad_backup": "Die gespeicherte alte Einstellung war unlesbar; die StadionUhr bezieht ihre Adresse per DHCP.",
    "clock_running": "Die Spieluhr läuft. Die Netzwerk-Einstellung erst nach dem Spiel ändern.",
    "too_large": "Anfrage zu groß.",
    "too_many": "Zu viele Versuche. Bitte kurz warten.",
    "helper_missing": "Das Netzwerk-Hilfsprogramm ist nicht eingerichtet (deploy/install-units.sh erneut ausführen).",
    "helper_failed": "Das Netzwerk-Hilfsprogramm hat nicht geantwortet.",
    "nmcli_failed": "NetworkManager hat den Befehl abgelehnt.",
    "activate_failed": "Die Verbindung ließ sich nicht neu aufbauen; die alte Einstellung ist wiederhergestellt.",
    "restore_failed": "Die alte Einstellung wurde NICHT wiederhergestellt. Unter Feste Adresse Rückgängig oder Zurück "
                      "zu DHCP wählen; hilft das nicht, den Pi neu starten (beim Start wird sie erneut versucht).",
    "timer_failed": "Der Sicherheits-Timer ließ sich nicht starten; nichts wurde geändert.",
    "lock_failed": "Das Netzwerk-Hilfsprogramm ist belegt.",
}


CONFIRM_BODY_MAX = 512          # a token is 22 characters; JSON {"token": ...} fits easily
CONFIRM_MAX = 60                # confirm requests per client address ... (the panel retries every 2 s per address)
CONFIRM_WINDOW_S = 60           # ... within this window, then 429
CONFIRM_MAX_TRACKED = 256       # addresses remembered at most (memory bound)
CORS = {"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"}


class _Limiter:
    """A sliding window per client address; refused requests do not count. A client that is currently limited is
    never forgotten to make room: the oldest client that is not limited goes, and when all of them are limited a new
    address is refused until one window expires."""

    def __init__(self, clock: Callable[[], float], limit: int, window: float, tracked: int):
        self.clock, self.limit, self.window, self.tracked = clock, limit, window, tracked
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def hit(self, who: str) -> float | None:
        """None when allowed, else the seconds until the next request is."""
        now = self.clock()
        with self._lock:
            hits = [t for t in self._hits.get(who, ()) if now - t < self.window]
            if len(hits) >= self.limit:
                self._hits[who] = hits
                return max(1.0, self.window - (now - hits[0]))
            if who not in self._hits and len(self._hits) >= self.tracked:
                wait = self._make_room(now)
                if wait is not None:
                    return wait
            hits.append(now)
            self._hits[who] = hits
        return None

    def _make_room(self, now: float) -> float | None:
        """Called under the lock. None when a slot is free, else the seconds until a limited client's window opens."""
        self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < self.window}
        if len(self._hits) < self.tracked:
            return None
        free = {k: v for k, v in self._hits.items()
                if len([t for t in v if now - t < self.window]) < self.limit}
        if free:
            del self._hits[min(free, key=lambda k: free[k][-1])]
            return None
        return max(1.0, min(self.window - (now - v[0]) for v in self._hits.values()))


class _TooLarge(Exception):
    pass


async def _capped_body(request: Request, limit: int) -> bytes:
    """The body, streamed: at most ``limit`` bytes are ever held (a declared or an actual larger body is refused)."""
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > limit):
        raise _TooLarge
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise _TooLarge
        chunks.append(chunk)
    return b"".join(chunks)


def _token_of(raw: bytes) -> str | None:
    try:
        text = raw.decode("ascii").strip()
    except UnicodeDecodeError:
        return None
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            return None
        return data.get("token") if isinstance(data, dict) else None
    return text or None


# The page a phone opens from the touch panel's QR code. The token is in the fragment: never in a request line, a
# log or a Referer. The script is allowed by its hash, nothing else runs or loads.
KEEP_SCRIPT = r"""
(function () {
  var T = {
    wait: ['Wird bestätigt ...', 'Confirming ...'],
    ok: ['Bestätigt: die StadionUhr behält diese Einstellung. Diese Seite kann geschlossen werden.',
         'Confirmed: the StadionUhr keeps this setting. You can close this page.'],
    gone: ['Keine Änderung wartet (mehr) auf die Bestätigung. Bitte am Touchpanel nachsehen.',
           'No change is waiting for a confirmation. Check the touch panel.'],
    failed: ['Die Änderung ist fehlgeschlagen. Bitte am Touchpanel nachsehen.',
             'The change failed. Check the touch panel.'],
    gateway: ['Das Gateway (Router) antwortet der StadionUhr noch nicht. Es wird weiter versucht; sonst kommt die alte Einstellung von selbst zurück.',
              'The gateway (router) does not answer the StadionUhr yet. Retrying; otherwise the old setting comes back by itself.'],
    self: ['Bitte mit einem anderen Gerät öffnen (Handy oder Tablet im Hallennetz).',
           'Open this on another device (a phone or tablet in the rink network).'],
    retry: ['Noch nicht bestätigt. Es wird weiter versucht.', 'Not confirmed yet. Retrying.'],
    none: ['Dieser Link enthält keinen Code. Bitte den QR-Code am Touchpanel scannen.',
           'This link holds no code. Scan the QR code on the touch panel.']
  };
  var msg = document.getElementById('msg'), en = document.getElementById('en'), btn = document.getElementById('again');
  var token = location.hash.slice(1), tries = 0, timer = null;
  function show(k) {
    msg.textContent = T[k][0]; en.textContent = T[k][1];
    btn.hidden = !(k === 'retry' || k === 'gateway');
  }
  function later() { if (++tries < 40) timer = setTimeout(send, 3000); }
  function send() {
    clearTimeout(timer);
    if (!/^[A-Za-z0-9_-]{16,64}$/.test(token)) { show('none'); return; }
    show('wait');
    fetch('/api/system/net/confirm', {method: 'POST', body: token, headers: {'Content-Type': 'text/plain'},
                                      cache: 'no-store', credentials: 'omit'})
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) { return [r.status, d]; });
      })
      .then(function (x) {
        var code = x[1] && x[1].detail && x[1].detail.code;
        if (x[0] === 200) { show('ok'); history.replaceState(null, '', location.pathname); return; }
        if (x[0] === 404 || x[0] === 410) { show(code === 'not_pending' || code === 'expired' ? 'gone' : 'failed'); return; }
        if (code === 'self_confirm') { show('self'); return; }
        show(code === 'gateway_unreachable' ? 'gateway' : 'retry');
        later();
      }, function () { show('retry'); later(); });
  }
  btn.addEventListener('click', function () { tries = 0; send(); });
  send();
})();
"""
KEEP_PAGE = ("""<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>StadionUhr: Adresse behalten</title>
<style>body{font-family:system-ui,sans-serif;max-width:32rem;margin:3rem auto;padding:0 1rem;line-height:1.5}
button{font-size:1.1rem;padding:.6rem 1.2rem}</style>
</head><body><h1>Adresse behalten</h1><p id="msg" role="status">Wird bestätigt ...</p>
<p lang="en"><small id="en">Confirming ...</small></p>
<p><button id="again" type="button" hidden>Erneut versuchen</button></p>
<p><a href="/panel">Zur Startseite</a></p>
<script>""" + KEEP_SCRIPT + """</script></body></html>""")
KEEP_CSP = ("default-src 'none'; script-src 'sha256-" + base64.b64encode(hashlib.sha256(KEEP_SCRIPT.encode()).digest())
            .decode() + "'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
            "frame-ancestors 'none'")


def _fail(status: int, code: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": TEXT.get(code, code)})


def _call(fn, *a):
    try:
        return fn(*a)
    except NetError as e:
        raise _fail(e.status, e.code) from e


async def _json_body(request: Request) -> dict:
    """Read as a plain dict and validated in netpin.py: no pydantic 422 echoing the input."""
    try:
        data = await request.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise _fail(400, "bad_request")
    return data


def install(app: FastAPI, net: NetPin, auth: Auth, clock_running: Callable[[], bool] = lambda: False) -> None:
    """``clock_running``: whether the game clock runs (changes are refused then)."""
    admin = [Depends(auth.require_admin)]
    session = [Depends(auth.require_same_origin), Depends(auth.require_admin_session)]
    limiter = _Limiter(net.clock, CONFIRM_MAX, CONFIRM_WINDOW_S, CONFIRM_MAX_TRACKED)
    app.state.netpin = net

    def not_during_game() -> None:
        if clock_running():
            raise _fail(409, "clock_running")
    change = [*session, Depends(not_during_game)]

    def started(request: Request, background: BackgroundTasks, pending, job) -> JSONResponse:
        background.add_task(job)          # after the answer is sent: the change may cut this connection
        port = (request.scope.get("server") or (None, None))[1]
        host = socket.gethostname().split(".")[0] or None
        body = net.pending_view(pending, port, host if host != "localhost" else None)
        return JSONResponse(body, status_code=202, headers={"Cache-Control": "no-store"})

    @app.get("/api/system/net", dependencies=admin)
    def net_status():
        return net.status()

    @app.post("/api/system/net/static", dependencies=change)
    async def net_static(request: Request, background: BackgroundTasks):
        body = await _json_body(request)
        if body.get("keep") is True:
            cfg = await run_in_threadpool(_call, net.current_static)
        else:
            cfg = _call(check_static, body.get("address"), body.get("prefix"), body.get("gateway"), body.get("dns"))
        pending, job = await run_in_threadpool(_call, net.start_static, cfg)
        return started(request, background, pending, job)

    @app.post("/api/system/net/dhcp", dependencies=change)
    async def net_dhcp(request: Request, background: BackgroundTasks):
        pending, job = await run_in_threadpool(_call, net.start_dhcp)
        return started(request, background, pending, job)

    @app.post("/api/system/net/revert", dependencies=session)
    async def net_revert():
        return await run_in_threadpool(_call, net.revert)

    @app.post("/api/system/net/reset", dependencies=change)
    async def net_reset():
        return await run_in_threadpool(_call, net.reset)

    def refused(status: int, code: str, headers: dict | None = None) -> JSONResponse:
        return JSONResponse({"detail": {"code": code, "message": TEXT.get(code, code)}}, status_code=status,
                            headers={**CORS, **(headers or {})})

    @app.post("/api/system/net/confirm")
    async def net_confirm(request: Request):
        peer = request.client.host if request.client else None
        try:
            raw = await _capped_body(request, CONFIRM_BODY_MAX)   # at most 512 bytes, so reading first is cheap
        except _TooLarge:
            return refused(413, "too_large")
        token = _token_of(raw)
        # the rate limit guards against load from wrong tokens only: a request with the real one-time token (128 bits,
        # not guessable) always gets through, so devices flooding the route can never block the real phone
        if not net.knows_token(token):
            wait = limiter.hit(peer or "?")
            if wait is not None:
                return refused(429, "too_many", {"Retry-After": str(math.ceil(wait))})
        arrival = (request.scope.get("server") or (None, None))[0]
        try:
            out = await run_in_threadpool(net.confirm, token, arrival, peer)
        except NetError as e:
            return refused(e.status, e.code)
        return JSONResponse(out, headers=CORS)

    @app.get("/net-keep", include_in_schema=False)
    def net_keep_page():
        return HTMLResponse(KEEP_PAGE, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                                "Content-Security-Policy": KEEP_CSP, "X-Frame-Options": "DENY"})
