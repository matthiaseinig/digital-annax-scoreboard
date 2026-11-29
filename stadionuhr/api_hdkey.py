"""HTTP API of the hockeydata key, Admin > System:

* ``GET /api/hd/key`` (admin): ``{"source": "admin" | "env" | "builtin" | null, "last4": "<4 chars>" | null,
  "rejected": bool}``; never the key;
* ``POST /api/hd/key`` (PIN-unlocked admin area only, ``require_admin_session`` and same origin; an API token gets
  403): ``Content-Type: application/json``, at most 1 KB, ``{"key": "<8 to 128 printable ASCII characters, no
  spaces>"}`` sets or replaces, ``""`` or ``null`` removes the Admin key (the environment or built-in key applies
  again). Answers the status;
* ``POST /api/hd/key/test`` (same rights): "Testen", one cheap hockeydata request with the current key
  (``HdIndex.test_key``): ``{"ok": bool, "code": "ok" | "rejected" | "no_key" | "busy" | "unreachable" | "too_soon",
  "source": ...}``.

The body is read by hand, not by a pydantic model: a validation error of FastAPI quotes the input, and the input is the
secret. Every refusal is one of two fixed answers (``bad_body``, ``bad_key``) and never contains any part of the body.
Nothing here logs the key; the one log line of a change says only "set" or "removed".
"""

from __future__ import annotations

import json
import logging

from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import hdkey
from .auth import Auth
from .hdindex import HdIndex

log = logging.getLogger(__name__)

BODY_MAX = 1024


def _fail(code: str, message: str, status: int) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


def _bad_body() -> HTTPException:
    return _fail("bad_body", 'Erwartet wird JSON der Form {"key": "..."}', 422)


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


def parse_key(raw: bytes) -> str:
    """The key of a body ``{"key": "<key>" | "" | null}`` ("" removes). Anything else raises a fixed HTTPException
    that never quotes the body."""
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):           # UnicodeDecodeError is a ValueError
        raise _bad_body() from None
    if not isinstance(body, dict) or set(body) - {"key"}:
        raise _bad_body()
    key = body.get("key")
    if key is None:
        return ""
    if not isinstance(key, str):
        raise _bad_body()
    raw_key = key                                  # only "" or null removes; whitespace alone is a bad key
    key = key.strip()
    if (key or raw_key) and not hdkey.valid(key):
        raise _fail("bad_key", "Der Schlüssel muss 8 bis 128 Zeichen lang sein (Buchstaben, Ziffern, Satzzeichen, "
                    "keine Leerzeichen)", 422)
    return key


def install(app: FastAPI, config, auth: Auth, hd: HdIndex, override: str | None = None) -> None:
    def status() -> dict:
        return {**hdkey.status(config, override), "rejected": hd.key_rejected}

    @app.get("/api/hd/key", dependencies=[Depends(auth.require_admin)])
    def get_status():
        return status()

    @app.post("/api/hd/key",
              dependencies=[Depends(auth.require_same_origin), Depends(auth.require_admin_session)])
    async def set_key(request: Request):
        key = parse_key(await _read_body(request))
        try:
            changed = await run_in_threadpool(hdkey.set_key, config, key or None)
        except OSError as e:
            raise _fail("write_failed", f"Einstellung nicht gespeichert ({type(e).__name__})", 500) from None
        if changed:
            log.info("hockeydata key %s in Admin", "set" if key else "removed")
        return await run_in_threadpool(status)

    @app.post("/api/hd/key/test",
              dependencies=[Depends(auth.require_same_origin), Depends(auth.require_admin_session)])
    async def test_key():
        source = hdkey.resolve(config, override).source
        out = await run_in_threadpool(hd.test_key)
        return {"ok": out["ok"], "code": out["code"], "source": source}
