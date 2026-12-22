"""HTTP API of the signage link, Admin > System > Bildschirme (stadionuhr/signage_link.py, docs/SIGNAGE.md):

* ``GET /api/signage`` (admin): ``{screens: [{id, name, host, url, token_id, paired_at, state, code, mode, action, at}],
  mode, release, modes}``; never a token;
* ``POST /api/signage/screens`` (PIN-unlocked admin area only, same origin; an API token gets 403): JSON, at most 1 KB,
  ``{"address", "code", "name"}`` pairs a screen and answers its record;
* ``DELETE /api/signage/screens/{id}`` (same rights): removes the screen and its token from this device;
* ``POST /api/signage/send`` (same rights): ``{}`` or ``{"id"}``, sends the current mode now (in the background).

The body is read by hand, not by a pydantic model: a validation error of FastAPI quotes the input, and the input holds
the one-time code. Every refusal is a fixed sentence with a code and never contains a value the person sent.
Nothing here logs the code or a token; the one log line of a change says only "paired" or "removed" and the id.
"""

from __future__ import annotations

import json
import logging
import re

from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import signage
from .auth import Auth
from .signage import SignageError
from .signage_link import SignageLink

log = logging.getLogger(__name__)

BODY_MAX = 1024
ID_RE = re.compile(r"^[0-9a-f]{8}$")

# code -> (HTTP status, fixed German sentence)
ERRORS = {
    "bad_body": (422, 'Erwartet wird JSON der Form {"address": "...", "code": "...", "name": "..."}'),
    "bad_address": (422, "Die Adresse muss im lokalen Netz liegen: eine Adresse wie 192.168.1.50 oder ein Name wie "
                         "bildschirm.local, nur http und Port 8080."),
    "bad_code": (422, "Der Code ist falsch, abgelaufen oder schon benutzt. Er hat 8 Zeichen (Buchstaben und Ziffern) und "
                      "steht auf der Admin-Seite des Bildschirms."),
    "bad_name": (422, "Der Name ist 1 bis 40 Zeichen lang."),
    "duplicate": (409, "Dieser Bildschirm ist schon gekoppelt."),
    "screen_full": (409, "Der Bildschirm hat schon zu viele Kopplungen. Bitte auf seiner Admin-Seite alte Kopplungen "
                         "entfernen und es noch einmal versuchen."),
    "too_many": (409, f"Es sind höchstens {signage.MAX_SCREENS} Bildschirme möglich."),
    "not_local": (502, "Die Adresse zeigt nicht ins lokale Netz."),
    "unreachable": (502, "Der Bildschirm antwortet nicht."),
    "rate_limited": (429, "Zu viele Versuche. Bitte später noch einmal versuchen."),
    "failed": (502, "Der Bildschirm hat die Anfrage nicht angenommen."),
    "not_found": (404, "Diesen Bildschirm gibt es nicht."),
    "write_failed": (500, "Einstellung nicht gespeichert."),
}


def _fail(code: str) -> HTTPException:
    status, message = ERRORS.get(code, ERRORS["failed"])
    return HTTPException(status, {"code": code, "message": message})


async def _read_json(request: Request, allow_empty: bool = False) -> dict:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise _fail("bad_body")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > BODY_MAX:
            raise _fail("bad_body")
        chunks.append(chunk)
    raw = b"".join(chunks)
    if allow_empty and not raw.strip():
        return {}
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):           # UnicodeDecodeError is a ValueError
        raise _fail("bad_body") from None
    if not isinstance(body, dict):
        raise _fail("bad_body")
    return body


def install(app: FastAPI, auth: Auth, link: SignageLink) -> None:
    mutating = [Depends(auth.require_same_origin), Depends(auth.require_admin_session)]

    def view() -> dict:
        try:
            mode = link.mode_fn()
        except Exception:                          # a status read never fails because of the mode
            mode = None
        return {"screens": link.list(), "mode": mode, "release": link.release(), "modes": list(signage.MODES)}

    @app.get("/api/signage", dependencies=[Depends(auth.require_admin)])
    def get_state():
        return view()

    @app.post("/api/signage/screens", dependencies=mutating)
    async def pair(request: Request):
        body = await _read_json(request)
        if set(body) != {"address", "code", "name"} or not all(isinstance(v, str) for v in body.values()):
            raise _fail("bad_body")
        try:
            rec = await run_in_threadpool(link.pair, body["address"], body["code"], body["name"])
        except SignageError as e:
            raise _fail(e.code) from None
        except OSError:
            raise _fail("write_failed") from None
        log.info("signage screen %s paired", rec["id"])
        return rec

    @app.delete("/api/signage/screens/{screen_id}", dependencies=mutating)
    async def unpair(screen_id: str):
        try:
            found = ID_RE.fullmatch(screen_id) and await run_in_threadpool(link.unpair, screen_id)
        except OSError:
            raise _fail("write_failed") from None
        if not found:
            raise _fail("not_found")
        log.info("signage screen %s removed", screen_id)
        return {"ok": True}

    @app.post("/api/signage/send", dependencies=mutating)
    async def send(request: Request):
        body = await _read_json(request, allow_empty=True)
        sid = body.get("id")
        if set(body) - {"id"} or (sid is not None and not isinstance(sid, str)):
            raise _fail("bad_body")
        if not link.send_now(sid):
            raise _fail("not_found")
        return {"ok": True}
