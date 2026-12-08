"""HTTP API of multi-field mode (issue #217, stadionuhr/horelay/fields.py). The routes of the single link
(``/api/ho/relay/*``, api.py) stay and mean field A.

* ``GET /api/ho/fields``: ``{"count", "max", "multi", "fields": [{"field", "paired", "state", "since", "peer_mode",
  "open_entries", "free"}]}`` for the fields that are set up. Never a token.
* ``POST /api/ho/fields/count`` with ``{"count": n}``: "Anzahl Felder" (only with the clock stopped: 409
  ``clock_running``; 409 ``offer_link`` while field A holds a link of a device offer; 422 ``bad_count``). Fields that
  fall away are unpaired. Answers the status.
* ``POST /api/ho/fields/{A|B|C}/pair`` with ``{"code": "7KQ2-M9XD"}``: pairs that field (409 ``field_off`` for a field
  that is not set up, ``link_in_use`` for a link another field holds; the rest as ``/api/ho/relay/pair``). Answers the
  field's link status.
* ``POST /api/ho/fields/{A|B|C}/unpair``: ends that field's link (as ``/api/ho/relay/unpair``).

Roles as api.py: the GET takes the operator (or an API token), the POSTs the operator login and the same-origin check.
Failures answer ``{"detail": {"code": "<code>", "message": "<German text>"}}``; a bad field is 404 ``bad_field``.
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from ..auth import Auth
from .api import operator_login, read_code, read_json, relay_error
from .fields import HoFields
from .service import RelayError


def _bad_count_body() -> HTTPException:
    return HTTPException(422, {"code": "bad_body", "message": 'Erwartet wird JSON der Form {"count": 2}'})


def install(app: FastAPI, fields: HoFields, auth: Auth) -> None:
    login = [Depends(auth.require_same_origin), Depends(operator_login(auth))]

    @app.get("/api/ho/fields", dependencies=[Depends(auth.require_operator)])
    def status():
        return fields.status()

    @app.post("/api/ho/fields/count", dependencies=login)
    async def set_count(request: Request):
        body = await read_json(request, _bad_count_body)
        if not isinstance(body, dict) or set(body) != {"count"}:
            raise _bad_count_body()
        try:
            return await run_in_threadpool(fields.set_count, body["count"])
        except RelayError as e:
            return relay_error(e)

    @app.post("/api/ho/fields/{field}/pair", dependencies=login)
    async def pair(field: str, request: Request):
        if field not in fields.names:
            return relay_error(RelayError("bad_field", "Unbekanntes Feld.", 404))
        code = await read_code(request)
        try:
            return await run_in_threadpool(fields.pair, field, code)
        except RelayError as e:
            return relay_error(e)

    @app.post("/api/ho/fields/{field}/unpair", dependencies=login)
    async def unpair(field: str):
        if field not in fields.names:
            return relay_error(RelayError("bad_field", "Unbekanntes Feld.", 404))
        return await run_in_threadpool(fields.unpair, field)
