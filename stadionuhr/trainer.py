"""The trainer role (issue #29): a phone paired as trainer runs music and the main hall light, nothing else.

* Pairing: an operator (the panel, a paired operator phone; never an API token) asks for a one-time QR
  (``POST /api/trainer/pairing``, 10 minutes, no admin PIN). ``GET /t/<token>`` pairs the phone: a device record with
  ``role: "trainer"`` (config.py, hashed token like every paired device), the ``su_op`` cookie, then ``/trainer``. Expired or
  used tokens answer 410. Admin lists trainer devices with the other paired devices and revokes them there.
* Default deny: ``TrainerGuard`` sits in front of every route. A request whose ``su_op`` cookie belongs to a trainer device
  reaches only the routes in ``TRAINER_ALLOW`` (method and path template); everything else, also a route added later, is
  403 before it runs. The WebSocket ``/ws`` is allowed (the state push); its only command, the held horn, is refused for a
  trainer in server.py. ``auth.require_operator`` refuses a trainer too (second line).
* Home-screen app (issue #75): a trainer device also owns an app link ``/t/app/<token>`` (random 256 bit, only its hash is
  stored on the device record, ``config.set_app_token``). Opening it sets the device cookie to that token (same role
  trainer, so the installed app stays paired in its own cookie storage on iOS) and goes to ``/trainer``. The page
  ``/trainer`` serves ``/trainer/manifest.webmanifest`` whose ``start_url`` is that link, taken from the ``su_app``
  cookie only after it is checked against the device; a phone without one gets ``/trainer``. Revoking the device ends
  the link (410). The token is masked in the access log (auth.redact_override) and never in an API response.
* Inside the allowed routes (server.py, api_sound.py, api_light.py): modes only Training, Freier Lauf and Eiskunstlauf
  (``TRAINER_KINDS``), started only from an untouched board, stopped only while one of them runs; music transport, volume,
  any playlist to play, own playlists to create, edit and delete; the hall light on and off. While a game, Eisdisco,
  Gott-Modus or a test game holds the board every trainer write except the own playlists is 409 ``trainer_busy``
  (``auth.trainer_gate``). MUSIK STOPP wins: a trainer can neither engage nor release it, and play under it stays 423.
"""

from __future__ import annotations

import io
import json
import logging
import re
from types import SimpleNamespace

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection
from fastapi.routing import APIRoute, APIWebSocketRoute
from starlette.routing import Match, Mount, Route, WebSocketRoute, compile_path

from .auth import OP_COOKIE, Auth, Identity, bearer_token, device_name
from .web_assets import versioned_html

APP_COOKIE = "su_app"                                # the app link token of this trainer phone (issue #75), for the manifest
COOKIE_AGE_S = 10 * 365 * 24 * 3600

log = logging.getLogger(__name__)

TRAINER_KINDS = ("training", "free", "figure")       # the music-only Eisdisco kinds a trainer may start and stop

# Every route a trainer cookie may reach, as "METHOD /path/template" (a static mount: "GET /mount/*"). Anything else is 403.
TRAINER_ALLOW = frozenset({
    # pages and assets: "/" and "/panel" send a trainer to "/trainer"
    "GET /", "GET /panel", "GET /trainer", "GET /panel/*", "GET /i18n/*",
    # who am I, what runs (the WebSocket carries the same state; its horn command is refused for a trainer)
    "GET /api/session", "GET /api/state", "WS /ws",
    # pairing again: a new trainer QR, an operator QR or the emergency sheet (each needs its own valid code)
    "GET /t/{token}", "GET /r/{token}", "GET /o/{code}", "GET /e/{token}", "GET /e/app/{token}", "POST /e/app/{token}",
    # the home-screen app (issue #75): its per-device start link, the manifest that carries it
    "GET /t/app/{token}", "POST /t/app/{token}", "GET /trainer/manifest.webmanifest",
    # Training, Freier Lauf, Eiskunstlauf: start and stop (server.py checks the kind and the board)
    "POST /api/disco", "GET /api/mode-memory", "PUT /api/mode-memory",
    "POST /api/trainer/training",      # "Training starten" on an idle board (server.py)
    # music: status, transport, volume, playlists (own ones writable), the library to pick from and to upload into
    "GET /api/sound/status", "POST /api/sound/stop", "POST /api/sound/volume",
    "POST /api/sound/player/play", "POST /api/sound/player/pause", "POST /api/sound/player/next",
    "POST /api/sound/player/prev",
    "GET /api/sound/playlists", "POST /api/sound/playlists", "POST /api/sound/playlists/{pid}/clone", "PUT /api/sound/playlists/{pid}",
    "DELETE /api/sound/playlists/{pid}",
    "GET /api/sound/library", "POST /api/sound/library/upload",
    "GET /api/sound/library/{sound_id}/cover",      # the picture of a song, nothing else of the library (not the file)
    # the main hall light (Shelly relay): status, on and off
    "GET /api/light/hall", "POST /api/light/hall",
})

FORBIDDEN = {"detail": {"code": "trainer_forbidden", "message": "Mit dem Trainer-Handy nicht erlaubt."}}


def _flatten(routes) -> list[tuple[str, re.Pattern, frozenset[str] | None, str]]:
    """(kind, path regex, methods, template) of every route in routing order, included routers expanded in place (newer
    FastAPI keeps them nested). kind: "http", "ws", "mount", or "other" (the route object itself: a kind not known here,
    which denies whatever it matches)."""
    out = []
    for r in routes:
        if isinstance(r, Mount):
            out.append(("mount", re.compile("^" + re.escape(r.path) + "/"), None, f"{r.path}/*"))
        elif isinstance(r, (APIWebSocketRoute, WebSocketRoute)):
            out.append(("ws", compile_path(r.path)[0], None, r.path))
        elif isinstance(r, (APIRoute, Route)):
            out.append(("http", compile_path(r.path)[0], frozenset(r.methods or ()), r.path))
        elif hasattr(r, "effective_route_contexts"):
            for c in r.effective_route_contexts():
                inner = c.original_route
                path = c.path or getattr(inner, "path", "")
                if isinstance(inner, (APIWebSocketRoute, WebSocketRoute)):
                    out.append(("ws", compile_path(path)[0], None, path))
                elif isinstance(inner, (APIRoute, Route)):
                    out.append(("http", compile_path(path)[0], frozenset(inner.methods or ()), path))
                else:
                    out.append(("other", inner, None, ""))
        else:
            out.append(("other", r, None, ""))    # a route kind not known here: if it matches, nothing is allowed
    return out


class RouteTable:
    """The flattened route table of a router, rebuilt when its routes change (a router included or extended later)."""

    def __init__(self, router):
        self.router = router
        self._sig: tuple | None = None
        self._flat: list = []

    def _signature(self) -> tuple:
        return tuple((id(r), len(getattr(getattr(r, "original_router", None), "routes", ()) or ()))
                     for r in self.router.routes)

    def key(self, scope) -> str | None:
        """``"METHOD /template"`` of the route that would serve ``scope`` (the first full match, as Starlette routes), a
        mount as ``"GET /mount/*"``, None when nothing matches (404 or 405)."""
        sig = self._signature()
        if sig != self._sig:
            self._flat, self._sig = _flatten(self.router.routes), sig
        path = scope.get("path", "")
        if scope["type"] == "websocket":
            for kind, rx, _m, template in self._flat:
                if kind == "other" and rx.matches(scope)[0] != Match.NONE:
                    return None
                if kind == "ws" and rx.match(path):
                    return f"WS {template}"
            return None
        method = scope.get("method", "GET")
        for kind, rx, methods, template in self._flat:
            if kind == "other":
                if rx.matches(scope)[0] != Match.NONE:
                    return None
                continue
            if kind == "mount" and rx.match(path):
                return f"{method} {template}"
            if kind == "http" and rx.match(path) and method in methods:
                return f"{method} {template}"
        return None


def route_key(routes, scope) -> str | None:
    """``RouteTable.key`` for a one-off lookup (tests)."""
    return RouteTable(SimpleNamespace(routes=routes)).key(scope)


class TrainerGuard:
    """ASGI middleware: default deny for trainer devices (module docstring). ``router`` is the app's router; its routes
    are read per request, so routes added after the middleware are covered too."""

    def __init__(self, app, auth: Auth, router):
        self.app, self.auth, self.table = app, auth, RouteTable(router)

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        conn = HTTPConnection(scope)
        if bearer_token(conn) is not None or not conn.cookies.get(OP_COOKIE):
            await self.app(scope, receive, send)        # an API token is checked by ApiGuard; no cookie: no trainer
            return
        # the role check may write the config (touch_device): never on the event loop
        ident = await run_in_threadpool(self.auth.resolve, conn)
        if ident.role != "trainer" or self.table.key(scope) in TRAINER_ALLOW:
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        body = json.dumps(FORBIDDEN).encode()
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


PAIRED_PAGE = """<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>
<style>body{{font:18px/1.4 system-ui,sans-serif;margin:0;padding:24px;background:#0f1720;color:#eef3f8}}
h1{{font-size:24px}}</style></head><body><h1>{title}</h1><p>{text}</p><p><a href="/panel">Zur Startseite</a></p></body></html>"""


LINK_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
NO_FRAMING = {"X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'"}
# The confirm page keeps the token out of the Referer (strict-origin sends the origin only) but, unlike no-referrer, lets the
# browser send a real Origin on its form POST (no-referrer makes Chromium send "Origin: null", which the same-origin check refuses).
CONFIRM_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "strict-origin", **NO_FRAMING}
SWITCH_PAGE = """<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Trainer-App koppeln</title>
<style>body{{font:18px/1.4 system-ui,sans-serif;margin:0;padding:24px;background:#0f1720;color:#eef3f8}}
h1{{font-size:24px}}button{{font:inherit;min-height:56px;padding:0 24px;border-radius:12px;border:0;background:#c62f27;color:#fff}}</style></head>
<body><h1>Dieses Gerät ist schon gekoppelt</h1><p>Dieser Link koppelt das Gerät als Trainer-Handy neu. Die bisherige Kopplung
dieses Browsers geht dabei verloren.</p><form method="post" action="{action}"><button type="submit">Als Trainer koppeln</button></form>
</body></html>"""


def install(app: FastAPI, auth: Auth, web_dir, pairing_base, asset_build: str | None = None) -> None:
    """The trainer routes. ``pairing_base(request)`` is the base URL a phone reaches the clock under (server.py).
    ``asset_build``: the build prefix of the page's asset URLs (web_assets.py, #103); None serves trainer.html unchanged."""
    config = auth.config

    def operator_not_token(request: Request) -> Identity:
        ident = auth.require_operator(request)
        if ident.token_id is not None:
            raise HTTPException(403, "an API token never creates pairing codes")
        return ident

    @app.post("/api/trainer/pairing", dependencies=[Depends(auth.require_same_origin)])
    def trainer_pairing(request: Request, _ident: Identity = Depends(operator_not_token)):
        """A fresh one-time trainer QR (10 minutes): ``{url, expires_at, qr}`` (``qr``: an SVG). Not cached."""
        import segno
        token, expires = auth.new_trainer_token()
        url = f"{pairing_base(request).rstrip('/')}/t/{token}"
        buf = io.BytesIO()
        segno.make(url, error="m").save(buf, kind="svg", border=2, xmldecl=False, omitsize=True)
        log.info("trainer pairing code shown (expires in 10 minutes)")
        return Response(json.dumps({"url": url, "expires_at": expires, "qr": buf.getvalue().decode()}),
                        media_type="application/json", headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

    @app.get("/t/{token}", include_in_schema=False)
    def trainer_pair(token: str, request: Request):
        headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
        if not auth.consume_trainer_token(token):
            return HTMLResponse(PAIRED_PAGE.format(
                title="Link abgelaufen", text="Dieser Trainer-Code ist abgelaufen oder wurde schon benutzt. Bitte am "
                "Panel einen neuen Code zeigen lassen (Trainer-Handy koppeln)."), status_code=410, headers=headers)
        rec, device_token = config.add_trainer_device("Trainer: " + device_name(request.headers.get("user-agent", "")))
        log.warning("trainer device %s paired", rec["id"])
        resp = RedirectResponse("/trainer", status_code=303, headers=headers)
        resp.set_cookie(OP_COOKIE, device_token, httponly=True, samesite="lax", path="/", max_age=COOKIE_AGE_S)
        set_app_cookie(resp, config.set_app_token(rec["id"]))
        return resp

    def trainer_ident(request: Request) -> Identity:
        """Who asks, by cookie only (a bearer header on these pages is not looked at)."""
        return auth.resolve(request) if OP_COOKIE in request.cookies and bearer_token(request) is None else Identity()

    def set_app_cookie(resp: Response, app_token: str | None) -> None:
        if app_token:
            resp.set_cookie(APP_COOKIE, app_token, httponly=True, samesite="lax", path="/", max_age=COOKIE_AGE_S)

    def app_device(token: str) -> dict | None:
        dev = config.find_device(token)
        return dev if dev and dev.get("role") == "trainer" and config.app_token_valid(dev["id"], token) else None

    def app_link_gone() -> HTMLResponse:
        return HTMLResponse(PAIRED_PAGE.format(
            title="Link ungültig", text="Diese Trainer-App ist nicht mehr gekoppelt (das Handy wurde entfernt). "
            "Bitte am Panel einen neuen Code zeigen lassen (Trainer-Handy koppeln)."), status_code=410, headers=LINK_HEADERS)

    def app_link_enter(token: str) -> Response:
        resp = RedirectResponse("/trainer", status_code=303, headers=LINK_HEADERS)
        resp.set_cookie(OP_COOKIE, token, httponly=True, samesite="lax", path="/", max_age=COOKIE_AGE_S)
        set_app_cookie(resp, token)
        return resp

    @app.get("/t/app/{token}", include_in_schema=False)
    def trainer_app_link(token: str, request: Request):
        """The home-screen app's start link: the trainer device that owns this token is paired again in this browser
        context (iOS standalone apps keep their own cookies), then ``/trainer``. Unknown or revoked: 410. A browser that
        already holds the valid cookie of a different device (an operator, the Eismeister, another trainer) is never
        switched by a link alone (login CSRF): it gets a confirm page whose button POSTs the same path."""
        dev = app_device(token)
        if dev is None:
            return app_link_gone()
        mine = request.cookies.get(OP_COOKIE)
        other = config.find_device(mine) if mine else None
        if other is not None and other["id"] != dev["id"]:
            return HTMLResponse(SWITCH_PAGE.format(action=f"/t/app/{token}"), headers=CONFIRM_HEADERS)
        return app_link_enter(token)

    @app.post("/t/app/{token}", include_in_schema=False, dependencies=[Depends(auth.require_same_origin)])
    def trainer_app_link_confirm(token: str):
        """The confirmed switch of a browser that was paired as another device (same origin only)."""
        return app_link_enter(token) if app_device(token) else app_link_gone()

    @app.get("/trainer", include_in_schema=False)
    def trainer_page(request: Request):
        page = web_dir / "trainer.html"
        if not page.exists():
            raise HTTPException(404, "trainer page not installed")
        headers = {"Cache-Control": "no-cache", **NO_FRAMING}
        resp = (HTMLResponse(versioned_html(page.read_text("utf-8"), asset_build), headers=headers) if asset_build
                else FileResponse(page, headers=headers))
        ident = trainer_ident(request)
        if ident.trainer:       # a fresh max-age on every visit: a browser that caps cookie life (Chromium, 400 days) never unpairs it
            resp.set_cookie(OP_COOKIE, request.cookies[OP_COOKIE], httponly=True, samesite="lax", path="/", max_age=COOKIE_AGE_S)
            mine = request.cookies.get(APP_COOKIE)
            if mine and config.app_token_valid(ident.device_id, mine):
                set_app_cookie(resp, mine)
        # a phone paired before the app link existed gets one now (once: a lost token is not recoverable)
        if ident.trainer and not request.cookies.get(APP_COOKIE):
            set_app_cookie(resp, config.set_app_token(ident.device_id))
        return resp

    @app.get("/trainer/manifest.webmanifest", include_in_schema=False)
    def trainer_manifest(request: Request):
        """The web app manifest of the trainer app. ``start_url`` is the per-device app link only for a trainer phone whose
        ``su_app`` cookie is that device's token; everybody else gets ``/trainer`` (no token, nothing to leak)."""
        ident = trainer_ident(request)
        start = "/trainer"
        app_token = request.cookies.get(APP_COOKIE)
        if ident.trainer and app_token and config.app_token_valid(ident.device_id, app_token):
            start = f"/t/app/{app_token}"
        manifest = {
            "id": "/trainer", "name": "StadionUhr Trainer", "short_name": "Trainer", "lang": "de",
            "start_url": start, "scope": "/", "display": "standalone", "orientation": "any",
            "background_color": "#000000", "theme_color": "#000000",
            "icons": [
                {"src": "/panel/pwa/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                {"src": "/panel/pwa/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                {"src": "/panel/pwa/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ],
        }
        return Response(json.dumps(manifest), media_type="application/manifest+json",
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
