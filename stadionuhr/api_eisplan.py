"""HTTP API of the Eisplan (docs/EISPLAN-ANALYSE.md, issue #19), read only except the feed address:

* public, no login: ``GET /api/eisplan?date=YYYY-MM-DD`` (the day's entries, sorted, with
  type, suggested mode, teams, start and end, all details) and ``GET /api/eisplan/status`` (never the feed address);
* operator: ``POST /api/eisplan/refresh`` (wakes the refresh thread, answers at once, at most once a minute);
* admin, PIN-unlocked admin area only (``require_admin_session``, like the override; an API token gets 403):
  ``POST /api/eisplan/config`` (``Content-Type: application/json``, at most 4 KB) with ``{"url": "<https address>"}``
  sets, with ``""`` or ``null`` removes the feed address. Saving the same address changes nothing. Write-only: no route
  returns it, the status shows only ``"set"`` and the host.

The config body is read by hand, not by a pydantic model: a validation error of FastAPI quotes the input, and the input
is the secret. Every refusal is one of two fixed answers (``bad_body``, ``bad_url``) and never contains any part of the
body, whatever was sent (a bare string, a form, nested values, extra fields, broken JSON, too large).

Failures answer ``{"detail": {"code": "<code>", "message": "<German text>"}}`` like api_light.py.
"""

from __future__ import annotations

import datetime as dt
import json

from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .auth import Auth
from .eisplan.fetch import valid_url
from .eisplan.parse import TZ
from .eisplan.service import EisplanService

BODY_MAX = 4096


def _fail(code: str, message: str, status: int) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


def _bad_body() -> HTTPException:
    return _fail("bad_body", 'Erwartet wird JSON der Form {"url": "https://..."}', 422)


async def _read_body(request: Request) -> bytes:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise _bad_body()
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > BODY_MAX:
            raise _bad_body()
        chunks.append(chunk)
    return b"".join(chunks)


def config_url(raw: bytes) -> str:
    """The address of a body ``{"url": "<https address>" | "" | null}`` ("" removes). Anything else raises a fixed
    HTTPException that never quotes the body."""
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):           # UnicodeDecodeError is a ValueError
        raise _bad_body() from None
    if not isinstance(body, dict) or set(body) - {"url"}:
        raise _bad_body()
    url = body.get("url")
    if url is None:
        return ""
    if not isinstance(url, str):
        raise _bad_body()
    url = url.strip()
    if url and not valid_url(url):
        raise _fail("bad_url", "Die Feed-Adresse muss eine öffentliche https-Adresse sein (kein IP-Literal)", 422)
    return url


def install(app: FastAPI, service: EisplanService, auth: Auth) -> None:
    @app.get("/api/eisplan")
    def day(date: str | None = None):
        try:
            d = dt.date.fromisoformat(date) if date else dt.datetime.now(TZ).date()
        except ValueError:
            raise _fail("bad_date", "Datum im Format JJJJ-MM-TT angeben", 422) from None
        return service.day(d)

    @app.get("/api/eisplan/status")
    def status():
        return service.status()

    @app.post("/api/eisplan/refresh", dependencies=[Depends(auth.require_operator)])
    def refresh():
        if service.url is None:
            raise _fail("not_configured", "Kein Eisplan-Feed eingerichtet", 409)
        return {"requested": service.request_refresh(), **service.status()}

    @app.post("/api/eisplan/config",
              dependencies=[Depends(auth.require_same_origin), Depends(auth.require_admin_session)])
    async def set_config(request: Request):
        url = config_url(await _read_body(request))
        try:
            await run_in_threadpool(service.set_url, url or None)
        except OSError as e:
            raise _fail("write_failed", f"Einstellung nicht gespeichert ({type(e).__name__})", 500) from None
        return await run_in_threadpool(service.status)
