"""Durable file writes for the Pi's SD card (issue #275). Only the stdlib is imported here (sound/client.py uses it).

``os.replace`` makes new content visible at once and never half written, but the rename lives in the directory: until
the directory itself is fsynced, a power cut can bring back the old name and with it the old state (MUSIK STOPP off
again, a discarded game back, an old config). ``atomic_write_bytes`` therefore writes a temp file in the same folder,
fsyncs it, renames it over the target and then fsyncs the folder. Code that renames a file itself calls ``fsync_dir``.

A failed directory fsync is logged (once per error kind) and not raised: the rename has happened, every reader sees
the new content, and a caller that keeps memory and file in step must not be told the old value is still on disk.
"""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)

_warned: set = set()      # (errno) of directory fsync failures logged already


def fsync_dir(path: str | os.PathLike) -> None:
    """fsync the directory ``path``, so a rename or a new or removed name in it survives a power cut. Never raises."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError as e:
        _warn(path, e)
        return
    try:
        os.fsync(fd)
    except OSError as e:
        _warn(path, e)
    finally:
        os.close(fd)


def _warn(path: str | os.PathLike, e: OSError) -> None:
    if e.errno not in _warned:
        _warned.add(e.errno)
        log.warning("directory %s not fsynced (%s): a rename may not survive a power cut", path, e)


def atomic_write_bytes(path: str | os.PathLike, data: bytes, *, prefix: str | None = None) -> None:
    """Write ``data`` to ``path``: a temp file in the same folder (``<prefix>XXXX.tmp``, default ``<name>.``; mode 0600
    from mkstemp), fsync, rename over the target, fsync the folder. Raises OSError when the file is not in place (the
    old file then stays, and no temp file is left behind)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + "." if prefix is None else prefix, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise
    fsync_dir(path.parent)
