"""Request guard for the super admin API (docs/API.md), a plain ASGI middleware in front of every route.

* Tokens are accepted in the ``Authorization`` header only: a query string that carries one (``token=``,
  ``access_token=`` ... or any ``su_`` value) is refused with 400 before any route runs.
* A request with ``Authorization: Bearer`` is checked here (auth.resolve): a wrong token is 401 (429 while the address
  is locked out) on every path, public ones included, so a script never runs as a silent viewer.
* One audit line (``api write``) per bearer-authenticated write: method, path, token name, status. Never a body, a query or a token.

``install_log_redaction`` masks token-shaped strings and ``Bearer`` credentials in every log record (uvicorn logs the
request line with its query string, still percent-encoded). A token counts in any case and percent-encoded at any depth
(``su%5F...``, ``SU%5f...``, ``su%255F...``, ``%73%75%5F...``): ``ANY_TOKEN_RE`` lets every character be literal or a
``%XX`` escape, ``%25`` repeated; the guard also decodes the query step by step. It rewrites the message and each
argument in place and never changes the number or kind of arguments: uvicorn's AccessFormatter unpacks exactly five.
"""

from __future__ import annotations

import json
import logging
import re
from urllib.parse import parse_qsl, unquote_plus

from fastapi import HTTPException
from starlette.requests import Request

from .auth import Auth, bearer_token
from .tokens import mask

audit = logging.getLogger("stadionuhr.audit")

QUERY_TOKEN_NAMES = frozenset({"token", "access_token", "api_token", "apikey", "api_key", "bearer", "auth",
                               "authorization"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
BEARER_RE = re.compile(r"(?i)(bearer\s+)\S+")
_ESC = r"%(?:25)*"                                  # one percent escape, itself percent-encoded any number of times
# a token starts at a word boundary: "Matsu_Hockeyclub_Berlin" is a team name, not a token
ANY_TOKEN_RE = re.compile(rf"(?i)(?<![a-z0-9])(?:s|{_ESC}[57]3)(?:u|{_ESC}[57]5)(?:_|{_ESC}5f)"
                          rf"(?:[a-z0-9_-]|{_ESC}[0-9a-f]{{2}}){{20,}}")
MAX_DECODE_ROUNDS = 8


def mask_any(text: str) -> str:
    """Every token-shaped string, in any case and percent-encoded or not, replaced by ``su_***``."""
    return ANY_TOKEN_RE.sub("su_***", mask(text))


def redact(text: str) -> str:
    """Tokens masked in ``text``. A word that only shows a token after percent-decoding (an encoding the pattern does
    not spell out, such as escapes of escapes) is replaced as a whole: the same decoding the query guard uses."""
    out = BEARER_RE.sub(r"\1***", mask_any(text))
    if any(ANY_TOKEN_RE.search(d) for d in _decodings(out)[1:]):
        out = " ".join("***" if any(ANY_TOKEN_RE.search(d) for d in _decodings(w)) else w for w in out.split(" "))
    return out


def _decodings(text: str) -> list[str]:
    """``text`` and each step of percent-decoding it, until it no longer changes."""
    out = [text]
    for _ in range(MAX_DECODE_ROUNDS):
        nxt = unquote_plus(out[-1], encoding="latin-1")
        if nxt == out[-1]:
            break
        out.append(nxt)
    return out


def query_has_token(query: bytes) -> bool:
    raw = query.decode("latin-1")
    if any(ANY_TOKEN_RE.search(t) for t in _decodings(raw)):
        return True
    try:
        pairs = parse_qsl(raw, keep_blank_values=True)
    except ValueError:
        return True
    return any(name.lower() in QUERY_TOKEN_NAMES for k, _ in pairs for name in _decodings(k))


class ApiGuard:
    def __init__(self, app, auth: Auth):
        self.app = app
        self.auth = auth

    async def _send_json(self, send, status: int, detail, headers: dict | None = None) -> None:
        body = json.dumps({"detail": detail}).encode()
        hdrs = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        hdrs += [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        await send({"type": "http.response.start", "status": status, "headers": hdrs})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if query_has_token(scope.get("query_string", b"")):
            await self._send_json(send, 400, "tokens are accepted in the Authorization header only")
            return
        request = Request(scope)
        if bearer_token(request) is None:
            await self.app(scope, receive, send)
            return
        try:
            ident = self.auth.resolve(request)
        except HTTPException as e:
            await self._send_json(send, e.status_code, e.detail, e.headers)
            return
        status = {"code": 500}

        async def capture(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)
        try:
            await self.app(scope, receive, capture)
        finally:
            if scope["method"] not in SAFE_METHODS:
                audit.info("api write %s %s token=%s status=%d", scope["method"], redact(scope.get("path", "")),
                           ident.token_name, status["code"])


_installed = False


def _suspect(text: str) -> bool:
    return "earer" in text.lower() or ANY_TOKEN_RE.search(text) is not None or (
        "%" in text and any(ANY_TOKEN_RE.search(d) for d in _decodings(text)[1:]))


def _clean_arg(value):
    """A str argument masked; any other argument kept as it is unless its text carries a token, then its masked text
    (a number or None never does, so ``%d`` and friends keep their type)."""
    if isinstance(value, str):
        return redact(value) if _suspect(value) else value
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    try:
        text = str(value)
    except Exception:  # noqa: BLE001 - an argument that cannot print stays as it is
        return value
    if _suspect(text):
        clean = redact(text)
        if clean != text:
            return clean
    return value


def mask_record(record: logging.LogRecord) -> None:
    """Mask tokens in the message and in every argument, element by element: a tuple stays a tuple of the same
    length, a mapping keeps its keys."""
    if isinstance(record.msg, str) and _suspect(record.msg):
        # with arguments the message is a template: only whole tokens go, ``Bearer %s`` keeps its placeholder
        record.msg = mask_any(record.msg) if record.args else redact(record.msg)
    args = record.args
    if isinstance(args, tuple):
        record.args = tuple(_clean_arg(a) for a in args)
    elif isinstance(args, dict):
        record.args = {k: _clean_arg(v) for k, v in args.items()}
    elif not isinstance(record.msg, str) and _suspect(str(record.msg)):
        record.msg = redact(str(record.msg))
    formatted = record.getMessage()
    if not _suspect(formatted):
        return
    clean = redact(formatted)
    if clean == formatted:
        return
    # a token split between the message and an argument: print the masked text, still consuming every argument
    # (``%.0s`` prints nothing of any value), so the arguments keep their number and order
    if isinstance(record.args, tuple) and record.args:
        record.msg = clean.replace("%", "%%") + "%.0s" * len(record.args)
    elif isinstance(record.args, dict) and record.args:
        record.msg = clean.replace("%", "%%")
    else:
        record.msg = clean


def install_log_redaction() -> None:
    """Mask tokens in every log record from now on (idempotent)."""
    global _installed
    if _installed:
        return
    _installed = True
    previous = logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        record = previous(*args, **kwargs)
        try:
            mask_record(record)
        except Exception:  # noqa: BLE001 - logging must never fail because of the mask
            pass
        return record
    logging.setLogRecordFactory(factory)
