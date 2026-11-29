"""Multipart uploads that are parsed only after the role check, with a size cap enforced while reading.

FastAPI parses ``File(...)``/``Form(...)`` parameters before it runs any dependency (also router-level ones), so an
anonymous client could make the server spool a large body to disk before it is refused. Routes that take files
therefore declare no body parameter, depend on the role, and call ``read_form`` in the handler: the role check has run
by then. ``read_form`` refuses a missing or too large Content-Length (411/413) before reading a byte and stops reading
once the cap is passed (413), so a lying Content-Length cannot get past it either.
"""

from __future__ import annotations

from typing import AsyncIterator

from fastapi import HTTPException, Request
from starlette.datastructures import FormData
from starlette.formparsers import MultiPartException, MultiPartParser


def _err(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


async def read_form(request: Request, max_bytes: int, max_files: int, max_fields: int = 10) -> FormData:
    """Parse a multipart/form-data body of at most ``max_bytes``. The caller closes the form (``await form.close()``)."""
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise _err(415, "bad_content_type", "Erwartet multipart/form-data.")
    length = request.headers.get("content-length")
    if length is None or not length.isdigit():
        raise _err(411, "length_required", "Content-Length fehlt.")
    if int(length) > max_bytes:
        raise _err(413, "too_large", "Upload zu groß.")

    async def limited() -> AsyncIterator[bytes]:
        n = 0
        async for chunk in request.stream():
            n += len(chunk)
            if n > max_bytes:
                raise _err(413, "too_large", "Upload zu groß.")
            yield chunk

    try:
        return await MultiPartParser(request.headers, limited(), max_files=max_files, max_fields=max_fields).parse()
    except MultiPartException as e:
        raise _err(400, "bad_form", str(e)) from e
