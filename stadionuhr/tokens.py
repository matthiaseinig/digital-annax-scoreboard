"""API tokens for the super admin API (docs/API.md).

An admin creates a named token in the admin area (PIN unlocked). The plain token is shown once: ``su_`` plus 43
characters of URL-safe base64 (256 random bits). config.json keeps only a per-token salt and the HMAC-SHA256 of the
token under that salt, plus name, created and last-used times. ``Authorization: Bearer <token>`` on a request grants
the admin role for that request (auth.py). Verification computes the hash for every stored token and compares each
in constant time, without stopping at the first match.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from typing import Callable

from .config import Config

PREFIX = "su_"
SECRET_BYTES = 32                 # 256 bits (>= 192 required)
MAX_TOKENS = 20
MAX_TOKEN_LEN = 128               # longer headers are refused before any hashing
LAST_USED_WRITE_S = 60            # last_used_at reaches the disk at most once a minute per token
PUBLIC_KEYS = ("id", "name", "created_at", "last_used_at")
KEY = "api_tokens"
TOKEN_RE = re.compile(r"su_[A-Za-z0-9_-]{20,}")


def mask(text: str) -> str:
    """Every token-shaped string replaced by ``su_***``."""
    return TOKEN_RE.sub("su_***", text)


class TokenError(Exception):
    pass


class TokenStore:
    def __init__(self, config: Config, clock: Callable[[], float] = time.time):
        self.config = config
        self.clock = clock
        self._lock = threading.Lock()
        self._written: dict[str, float] = {}

    @staticmethod
    def hash_for(token: str, salt: bytes) -> str:
        return hmac.new(salt, token.encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()

    def _records(self) -> list[dict]:
        recs = self.config.get(KEY, [])
        return [r for r in recs if isinstance(r, dict)] if isinstance(recs, list) else []

    def list(self) -> list[dict]:
        return [{k: r.get(k) for k in PUBLIC_KEYS} for r in self._records()]

    def create(self, name: str) -> tuple[dict, str]:
        """A new token. Returns (public record, plain token); the plain token is never stored."""
        name = " ".join(str(name).split())[:40]
        if not name:
            raise TokenError("name required")
        token = PREFIX + secrets.token_urlsafe(SECRET_BYTES)
        salt = secrets.token_bytes(16)
        rec = {"id": secrets.token_hex(4), "name": name, "salt": salt.hex(), "hash": self.hash_for(token, salt),
               "created_at": int(self.clock()), "last_used_at": None}

        def add(lst):
            lst = [r for r in lst if isinstance(r, dict)] if isinstance(lst, list) else []
            if len(lst) >= MAX_TOKENS:
                raise TokenError(f"at most {MAX_TOKENS} tokens")
            return [*lst, rec]
        self.config.update(KEY, add, [])
        return {k: rec[k] for k in PUBLIC_KEYS}, token

    def revoke(self, token_id: str) -> bool:
        found = any(r.get("id") == token_id for r in self._records())
        if found:
            self.config.update(KEY, lambda lst: [r for r in lst if r.get("id") != token_id], [])
        return found

    def verify(self, token: str) -> dict | None:
        """The public record of the token, or None. Every stored token is checked (constant time per compare)."""
        if not token or len(token) > MAX_TOKEN_LEN or not token.startswith(PREFIX):
            return None
        match = None
        for r in self._records():
            try:
                calc = self.hash_for(token, bytes.fromhex(r.get("salt", "")))
            except (ValueError, TypeError):
                continue
            if hmac.compare_digest(calc, str(r.get("hash", ""))) and match is None:
                match = r
        if match is None:
            return None
        self._touch(match["id"])
        return {k: match.get(k) for k in PUBLIC_KEYS}

    def _touch(self, token_id: str) -> None:
        now = self.clock()
        with self._lock:
            if now - self._written.get(token_id, -1e18) < LAST_USED_WRITE_S:
                return
            self._written[token_id] = now
        self.config.update(KEY, lambda lst: [{**r, "last_used_at": int(now)} if r.get("id") == token_id else r
                                             for r in lst], [])
