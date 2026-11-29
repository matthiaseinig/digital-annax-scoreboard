"""One error type for the sound package. The API answers {"detail": code, "message": German text}."""

from __future__ import annotations


class SoundError(Exception):
    def __init__(self, code: str, message: str = "", status: int = 400, **extra):
        super().__init__(message or code)
        self.code, self.message, self.status, self.extra = code, message or code, status, extra
