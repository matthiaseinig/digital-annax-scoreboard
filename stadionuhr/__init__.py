"""StadionUhr: Raspberry Pi controller for an ANNAX XP 280 / XD 280 scoreboard."""

from pathlib import Path as _Path
import re as _re


def _read_version() -> str:
    """The release number from stadionuhr/VERSION (written by scripts/release.py in each release commit)."""
    try:
        text = (_Path(__file__).resolve().parent / "VERSION").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return "0+unknown"
    return text if _re.fullmatch(r"\d{1,4}(?:\.\d{1,4}){1,3}", text) else "0+unknown"


__version__ = _read_version()
