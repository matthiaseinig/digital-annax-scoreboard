"""Test mode API (issue #223, stadionuhr/testmode.py), admin only; every write also same origin.

    GET  /api/test             state {active, since, line, baud, parity, bauds, parities, lines, repeating, log}
    POST /api/test/enter       {} -> state; 409 clock_running while the game clock runs
    POST /api/test/leave       {"confirm": true} -> state (400 confirm without it): TX on, settings back, board refreshed
    POST /api/test/settings    {"line"?, "baud"?, "parity"?} -> state; 409 test_mode_off, 400 on a bad value
    POST /api/test/send        {"kind", ...} -> {"entry", "state"}; 409 test_mode_off, 400 on a bad value
    POST /api/test/stop        ends a repeat, sends nothing -> state

Refusals come back as ``{"detail": {"code", "message"}}`` like the other admin routes.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from .testmode import TEXT, TestMode, TestModeError


def refused(code: str = "test_mode", status: int = 409) -> HTTPException:
    return HTTPException(status, {"code": code, "message": TEXT.get(code, code)})


async def _body(request: Request) -> dict:
    """The JSON object of the request; an empty body is {} (enter, stop)."""
    raw = await request.body()
    if not raw.strip():
        return {}
    try:
        data = await request.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise refused("bad_request", 400)
    return data


def create_test_router(tm: TestMode, auth: Any) -> APIRouter:
    router = APIRouter(prefix="/api/test", dependencies=[Depends(auth.require_admin)])
    write = [Depends(auth.require_same_origin)]

    def run(fn, *args):
        try:
            return fn(*args)
        except TestModeError as e:
            raise refused(e.code, e.status) from e

    @router.get("")
    def state():
        return tm.state()

    @router.post("/enter", dependencies=write)
    def enter():
        return run(tm.enter)

    @router.post("/leave", dependencies=write)
    def leave(body: dict = Depends(_body)):
        return run(tm.leave, body.get("confirm"))

    @router.post("/settings", dependencies=write)
    def settings(body: dict = Depends(_body)):
        return run(tm.settings, body)

    @router.post("/send", dependencies=write)
    def send(body: dict = Depends(_body)):
        return run(tm.send, body)

    @router.post("/stop", dependencies=write)
    def stop():
        return tm.stop()

    return router
