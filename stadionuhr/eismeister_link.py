"""The permanent Eismeister link (issue #66): a bookmark for the ice master's computer, no re-pairing.

* Admin (PIN-unlocked session, never an API token) creates it in Admin > Fernbedienung: ``POST /api/eismeister/link``
  returns ``{url, qr, created_at}`` once. Only a salted HMAC of the 256-bit token is stored (config.py), so the URL cannot be
  shown again; creating again replaces the token and revokes every device the old link paired. ``POST
  /api/eismeister/link/revoke`` removes it and those devices.
* ``GET /e/<token>`` pairs the opening browser as an operator device (``via: "eismeister"``, listed and revocable like any
  paired device, never admin) and sends it to ``/panel#eismeister``. A browser that already has an operator cookie is just
  sent on. A wrong token is 404 (429 after repeated failures per address, its own counters); the response is never cached
  and sends no referrer. The token is masked in the access log (auth.redact_override) and logged nowhere else.
* ``POST /api/eismeister/pairing`` (PIN-unlocked admin session only, like the pairing code of Admin > Fernbedienung; the
  dialog asks for the PIN first) shows a one-time QR that pairs a
  phone or computer as a normal operator remote ("Geraet koppeln" > Eismeister): the ``/r/<token>`` code of server.py.
* Home-screen app (issue #75): an Eismeister device (``via: "eismeister"``) or a plain paired operator device owns an app
  link ``/e/app/<token>`` (random 256 bit, only its hash on the device record, ``config.set_app_token``; never an
  emergency device, never admin). The panel asks ``POST /api/eismeister/app`` (its own device cookie, same
  origin, no API token) once: that mints the link when the device has none and sets the ``su_app`` cookie (a fresh
  max-age on every call); the answer says only whether the app is ready, never the token. Opening the link sets the device
  cookie to the app token (the installed iOS app has its own cookie storage) and goes to ``/panel#eismeister`` (an Eismeister-link device) or ``/panel`` (a plain operator); a browser
  holding the cookie of another device gets a confirm page first (login CSRF), a revoked device or replaced link is 410.
  ``/eismeister/manifest.webmanifest`` (name StadionUhr, id /panel; linked ``crossorigin="use-credentials"`` from panel.html) carries the link as
  ``start_url`` only for that device's own cookie, else ``/panel``. Starting modes needs nothing new: the device
  is an operator and uses the Eismeister page's ``POST /api/disco`` with its usual reset confirmation.
* The token is nothing else: not an API token (``Authorization: Bearer`` accepts ``su_`` tokens only), not a device cookie,
  not the emergency code, and never read from a query string.
"""

from __future__ import annotations

import io
import json
import logging

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from .auth import OP_COOKIE, Auth, Identity, bearer_token, device_name
from .trainer import APP_COOKIE, CONFIRM_HEADERS, COOKIE_AGE_S, NO_FRAMING

log = logging.getLogger(__name__)

PAGE = """<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>
<style>body{{font:18px/1.4 system-ui,sans-serif;margin:0;padding:24px;background:#0f1720;color:#eef3f8}}
h1{{font-size:24px}}</style></head><body><h1>{title}</h1><p>{text}</p><p><a href="/panel">Zur Startseite</a></p></body></html>"""
NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
SWITCH_PAGE = """<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Eismeister-App koppeln</title>
<style>body{{font:18px/1.4 system-ui,sans-serif;margin:0;padding:24px;background:#0f1720;color:#eef3f8}}
h1{{font-size:24px}}button{{font:inherit;min-height:56px;padding:0 24px;border-radius:12px;border:0;background:#c62f27;color:#fff}}</style></head>
<body><h1>Dieses Gerät ist schon gekoppelt</h1><p>Dieser Link koppelt das Gerät als Eismeister-App neu. Die bisherige Kopplung
dieses Browsers geht dabei verloren.</p><form method="post" action="{action}"><button type="submit">Als Eismeister koppeln</button></form>
</body></html>"""
START = "/panel#eismeister"            # where an Eismeister-link device lands
PANEL = "/panel"                        # a plain paired operator lands on the panel itself


def install(app: FastAPI, auth: Auth, pairing_base) -> None:
    """The Eismeister link routes. ``pairing_base(request)`` is the base URL a computer reaches the clock under."""
    config = auth.config

    def view(**extra) -> dict:
        return {"active": config.eismeister_link_info() is not None, "info": config.eismeister_link_info(),
                "devices": config.devices(via="eismeister"), **extra}

    def answer(data: dict) -> Response:
        return Response(json.dumps(data), media_type="application/json",
                        headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

    @app.get("/api/eismeister/link", dependencies=[Depends(auth.require_admin_session)])
    def link_get():
        """Whether a link exists and which devices it paired. Never the token."""
        return answer(view())

    @app.post("/api/eismeister/link", dependencies=[Depends(auth.require_same_origin)])
    def link_create(request: Request, _ident: Identity = Depends(auth.require_admin_session)):
        """A new permanent link; the old one and its devices stop working. The only response that carries the token."""
        import segno
        _, token = config.create_eismeister_link()               # the old token is dead first, then its devices go: no
        revoked = config.revoke_devices(via="eismeister")       # device can be minted with it in between
        url = f"{pairing_base(request).rstrip('/')}/e/{token}"
        buf = io.BytesIO()
        segno.make(url, error="m").save(buf, kind="svg", border=2, xmldecl=False, omitsize=True)
        log.warning("eismeister link created; %d device(s) of the old link revoked", revoked)
        return answer(view(url=url, qr=buf.getvalue().decode(), revoked=revoked))

    @app.post("/api/eismeister/link/revoke", dependencies=[Depends(auth.require_same_origin),
                                                           Depends(auth.require_admin_session)])
    def link_revoke():
        revoked = config.clear_eismeister_link()
        log.warning("eismeister link revoked; %d device(s) revoked", revoked)
        return answer(view(revoked=revoked))

    @app.post("/api/eismeister/pairing", dependencies=[Depends(auth.require_same_origin)])
    def eismeister_pairing(request: Request, _ident: Identity = Depends(auth.require_admin_session)):
        """A one-time operator pairing QR (10 minutes, the PIN-unlocked admin only): ``{url, expires_at, qr}``. Not cached."""
        import segno
        token, expires = auth.current_pairing_token()
        url = f"{pairing_base(request).rstrip('/')}/r/{token}"
        buf = io.BytesIO()
        segno.make(url, error="m").save(buf, kind="svg", border=2, xmldecl=False, omitsize=True)
        log.info("eismeister pairing code shown (expires in 10 minutes)")
        return answer({"url": url, "expires_at": expires, "qr": buf.getvalue().decode()})

    def page(status: int, title: str, text: str, headers: dict | None = None) -> HTMLResponse:
        return HTMLResponse(PAGE.format(title=title, text=text), status_code=status, headers={**NO_STORE, **(headers or {})})

    @app.get("/e/{token}", include_in_schema=False)
    def eismeister_open(token: str, request: Request):
        try:
            link_id = auth.check_eismeister_link(request, token)
        except HTTPException as e:
            if e.status_code != 429:
                raise
            return page(429, "Zu viele Versuche", "Bitte eine Minute warten.", {"Retry-After": "60"})
        if link_id is None:
            return page(404, "Link ungültig", "Dieser Eismeister-Link gilt nicht (mehr). Bitte im Admin unter "
                        "Fernbedienung einen neuen Link holen.")
        resp = RedirectResponse("/panel#eismeister", status_code=303, headers=NO_STORE)
        if auth.resolve(request).role not in ("viewer", "trainer"):     # already an operator (cookie or the panel itself)
            return resp
        if not auth.allow_eismeister_pairing(request):
            return page(429, "Zu viele Geräte", "Von diesem Gerät wurden zu viele Zugänge eingerichtet. Bitte zehn "
                        "Minuten warten.", {"Retry-After": "600"})
        made = config.add_eismeister_device("Eismeister: " + device_name(request.headers.get("user-agent", "")), link_id)
        if made is None:                                  # the link was replaced or revoked after the token was checked
            return page(404, "Link ungültig", "Dieser Eismeister-Link gilt nicht (mehr). Bitte im Admin unter "
                        "Fernbedienung einen neuen Link holen.")
        rec, device_token = made
        log.warning("eismeister device %s paired through the permanent link", rec["id"])
        resp.set_cookie(OP_COOKIE, device_token, httponly=True, samesite="lax", path="/", max_age=10 * 365 * 24 * 3600)
        return resp


    # ---- home-screen app (issue #75) ----------------------------------------------------------------------------------
    def set_app_cookie(resp: Response, app_token: str) -> None:
        resp.set_cookie(APP_COOKIE, app_token, httponly=True, samesite="lax", path="/", max_age=COOKIE_AGE_S)

    def own_ident(request: Request) -> Identity:
        """Who asks, by cookie only (a bearer header on these routes is not looked at)."""
        return auth.resolve(request) if OP_COOKIE in request.cookies and bearer_token(request) is None else Identity()

    def app_device(token: str) -> dict | None:
        dev = config.find_device(token)
        return dev if dev and dev.get("role") != "trainer" and config.app_token_valid(dev["id"], token) else None

    def app_link_gone() -> HTMLResponse:
        return page(410, "Link ungültig", "Diese Eismeister-App ist nicht mehr gekoppelt (das Gerät oder der Link wurde "
                    "entfernt). Bitte im Admin unter Fernbedienung einen neuen Link holen.")

    def landing(dev: dict) -> str:
        return START if dev.get("via") == "eismeister" else PANEL

    def app_link_enter(token: str, dev: dict) -> Response:
        resp = RedirectResponse(landing(dev), status_code=303, headers=NO_STORE)
        resp.set_cookie(OP_COOKIE, token, httponly=True, samesite="lax", path="/", max_age=COOKIE_AGE_S)
        set_app_cookie(resp, token)
        return resp

    @app.get("/e/app/{token}", include_in_schema=False)
    def eismeister_app_link(token: str, request: Request):
        """The home-screen app's start link: the device that owns this token is paired again in this browser context, then
        the Eismeister page. Unknown or revoked: 410. A browser holding the valid cookie of a different device is never
        switched by a link alone (login CSRF): it gets a confirm page whose button POSTs the same path."""
        dev = app_device(token)
        if dev is None:
            return app_link_gone()
        mine = request.cookies.get(OP_COOKIE)
        other = config.find_device(mine) if mine else None
        if other is not None and other["id"] != dev["id"]:
            return HTMLResponse(SWITCH_PAGE.format(action=f"/e/app/{token}"), headers=CONFIRM_HEADERS)
        return app_link_enter(token, dev)

    @app.post("/e/app/{token}", include_in_schema=False, dependencies=[Depends(auth.require_same_origin)])
    def eismeister_app_link_confirm(token: str):
        """The confirmed switch of a browser that was paired as another device (same origin only)."""
        dev = app_device(token)
        return app_link_enter(token, dev) if dev else app_link_gone()

    @app.post("/api/eismeister/app", dependencies=[Depends(auth.require_same_origin)])
    def eismeister_app(request: Request, _ident: Identity = Depends(auth.require_operator)):
        """Called once per session by app.js on any panel page of a paired device: makes this device's app link on first use (once; a lost token
        is not recoverable) and sets the ``su_app`` cookie, with a fresh max-age when it is already there. ``{app: bool}``
        says whether the device has an app link that this browser holds. Never the token."""
        ident = own_ident(request)
        if ident.token_id is not None or not ident.device_id:
            return answer({"app": False})
        mine = request.cookies.get(APP_COOKIE)
        token = mine if mine and config.app_token_valid(ident.device_id, mine) else config.set_app_token(ident.device_id)
        resp = answer({"app": token is not None})
        if token:
            set_app_cookie(resp, token)
        return resp

    @app.get("/eismeister/manifest.webmanifest", include_in_schema=False)
    def eismeister_manifest(request: Request):
        """The web app manifest of the Eismeister app. ``start_url`` is the per-device app link only for a device whose
        ``su_app`` cookie is its own token; everybody else gets ``/panel`` (no token, nothing to leak). Neutral name: the
        panel is one app for every operator; the link then lands an Eismeister-link device on its page."""
        ident = own_ident(request)
        start = PANEL
        app_token = request.cookies.get(APP_COOKIE)
        if ident.role in ("operator", "admin") and ident.device_id and app_token \
                and config.app_token_valid(ident.device_id, app_token):
            start = f"/e/app/{app_token}"
        manifest = {
            "id": "/panel", "name": "StadionUhr", "short_name": "StadionUhr", "lang": "de",
            "start_url": start, "scope": "/", "display": "standalone", "orientation": "any",
            "background_color": "#000000", "theme_color": "#000000",
            "icons": [
                {"src": "/panel/pwa/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                {"src": "/panel/pwa/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                {"src": "/panel/pwa/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ],
        }
        return Response(json.dumps(manifest), media_type="application/manifest+json", headers=NO_STORE)
