"""HTTP API of the hockey-online relay link (slice P2a):

* ``POST /api/ho/relay/pair`` with ``{"code": "7KQ2-M9XD"}`` (``Content-Type: application/json``, at most 1 KB):
  redeems the scorekeeper's code and starts the link; answers the status.
* ``POST /api/ho/relay/unpair``: "Stadionuhr trennen"; answers the status plus ``end_confirmed`` (the relay ended the
  link for both sides) and ``end_pending`` (the relay is not reachable now, the end is sent once it is).
* ``GET /api/ho/relay/status``: link state, scorekeeper online, mode, clock sync, entries with their state. Never the
  token.

Role: operator. The two POSTs take the operator login only (the panel itself or a paired device, never an API token:
403) and the same-origin check; the status GET also takes a token. Pairing belongs to the timekeeper's pregame (the code is read out by the scorekeeper and valid for 10 minutes, single use):
asking for the admin PIN there would block the game start. The code grants nothing beyond what an operator can already
do (run the clock that is sent). The body is read by hand, so no refusal ever quotes the code.

Failures answer ``{"detail": {"code": "<code>", "message": "<German text>"}}`` like api_light.py and api_eisplan.py.
"""

from __future__ import annotations

import json
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from ..auth import Auth
from .service import HoRelay, RelayError

BODY_MAX = 1024


def _fail(code: str, message: str, status: int) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


def _bad_body() -> HTTPException:
    return _fail("bad_body", 'Erwartet wird JSON der Form {"code": "XXXX-XXXX"}', 422)


async def read_json(request: Request, bad: Callable[[], HTTPException]) -> object:
    """The JSON body (``Content-Type: application/json``, at most BODY_MAX bytes), read by hand so no refusal quotes
    it; ``bad()`` is raised for anything else."""
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise bad()
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > BODY_MAX:
            raise bad()
        chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks))
    except (ValueError, RecursionError):
        raise bad() from None


async def read_code(request: Request) -> str:
    body = await read_json(request, _bad_body)
    if not isinstance(body, dict) or set(body) != {"code"} or not isinstance(body["code"], str):
        raise _bad_body()
    return body["code"]



def relay_error(e: RelayError) -> JSONResponse:
    """A RelayError as the routes answer it: ``{"detail": {"code", "message"}}``, Retry-After when the relay asks."""
    headers = {"Retry-After": str(int(e.retry_after))} if e.retry_after else None
    return JSONResponse(status_code=e.status, content={"detail": {"code": e.code, "message": e.message}},
                        headers=headers)


def operator_login(auth: Auth) -> Callable[[Request], None]:
    """The dependency of the routes that pair or unpair: the operator login, never an API token (403)."""
    def require_operator_login(request: Request) -> None:
        """The link is a credential of its own (the token is stored): an API token may read the status but not pair
        or unpair. Calls ``auth.require_operator`` directly, like ``Auth.require_admin_session``."""
        if auth.require_operator(request).token_id is not None:
            raise HTTPException(403, "needs the operator login, not an API token")
    return require_operator_login


def install(app: FastAPI, relay: HoRelay, auth: Auth) -> None:
    require_operator_login = operator_login(auth)

    @app.get("/api/ho/relay/status", dependencies=[Depends(auth.require_operator)])
    def status():
        return relay.status()

    @app.post("/api/ho/relay/pair", dependencies=[Depends(auth.require_same_origin), Depends(require_operator_login)])
    async def pair(request: Request):
        code = await read_code(request)
        try:
            return await run_in_threadpool(relay.pair, code)
        except RelayError as e:
            return relay_error(e)

    @app.post("/api/ho/relay/unpair", dependencies=[Depends(auth.require_same_origin), Depends(require_operator_login)])
    async def unpair():
        return await run_in_threadpool(relay.unpair)
