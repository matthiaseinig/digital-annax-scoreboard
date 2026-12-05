"""HTTP API of the hockey-online device enrollment (issue #194; stadionuhr/horelay/device.py), Admin > System:

* ``GET /api/ho/device`` (admin; an API token may read it): ``{"enrolled": bool, "label": str | null, "venue": [str],
  "enrolled_at": str | null}``. Never the token, never the device id.
* ``POST /api/ho/device/enroll`` (PIN-unlocked admin area only, ``require_admin_session`` and same origin; an API token
  gets 403): ``Content-Type: application/json``, at most 1 KB, ``{"code": "<16 characters>"}``. Answers the status
  (the label is the owner's, from hockey-online's answer).
* ``POST /api/ho/device/revoke`` (same rights): "Gerät abmelden". No body, or ``{"local_only": true}`` to drop the
  token here without asking hockey-online (when it cannot be reached). Answers the status plus ``revoked``
  ("server", "already" when hockey-online had it revoked, "local", or null when nothing was enrolled).

The device token is a credential of its own (it lets the StadionUhr post offers for games at its venue): enrolling and
revoking belong to the admin, never to an operator or a token. The body is read by hand, not by a pydantic model (a
validation error of FastAPI quotes the input, and the input is the code). Failures answer ``{"detail": {"code":
"<code>", "message": "<German text>"}}`` with fixed texts that never contain the code or the token.
"""

from __future__ import annotations

import json
import math

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from ..auth import Auth
from .device import DeviceError, HoDevice

BODY_MAX = 1024


def _bad_body() -> HTTPException:
    return HTTPException(422, {"code": "bad_body", "message": "Ungültige Eingabe"})


async def _read_json(request: Request, allow_empty: bool = False) -> object:
    raw_type = request.headers.get("content-type", "")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > BODY_MAX:
            raise _bad_body()
        chunks.append(chunk)
    raw = b"".join(chunks)
    if allow_empty and not raw.strip():
        return {}
    if raw_type.split(";", 1)[0].strip().lower() != "application/json":
        raise _bad_body()
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):           # UnicodeDecodeError is a ValueError
        raise _bad_body() from None


def _refusal(e: DeviceError) -> JSONResponse:
    # whole seconds, rounded up and never 0 (a fractional Retry-After of hockey-online must not become "try now")
    headers = {"Retry-After": str(max(1, math.ceil(e.retry_after)))} if e.retry_after else None
    return JSONResponse(status_code=e.status, content={"detail": {"code": e.code, "message": e.message}},
                        headers=headers)


def install(app: FastAPI, device: HoDevice, auth: Auth) -> None:
    admin_write = [Depends(auth.require_same_origin), Depends(auth.require_admin_session)]

    @app.get("/api/ho/device", dependencies=[Depends(auth.require_admin)])
    def status():
        return device.status()

    @app.post("/api/ho/device/enroll", dependencies=admin_write)
    async def enroll(request: Request):
        body = await _read_json(request)
        if not isinstance(body, dict) or set(body) != {"code"} or not isinstance(body["code"], str):
            raise _bad_body()
        try:
            return await run_in_threadpool(device.enroll, body["code"])
        except DeviceError as e:
            return _refusal(e)

    @app.post("/api/ho/device/revoke", dependencies=admin_write)
    async def revoke(request: Request):
        body = await _read_json(request, allow_empty=True)
        if not isinstance(body, dict) or set(body) - {"local_only"} \
                or not isinstance(body.get("local_only", False), bool):
            raise _bad_body()
        try:
            return await run_in_threadpool(device.revoke, bool(body.get("local_only", False)))
        except DeviceError as e:
            return _refusal(e)
