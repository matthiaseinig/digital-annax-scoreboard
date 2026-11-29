"""The feed parse in a child process: whatever the ICS holds, the server process neither hangs nor grows.

``ParseRunner.parse`` starts ``python -I`` (no environment variables, no user site, not the working folder on the
path) with an empty environment, writes the feed bytes to its stdin and reads one JSON answer (child.py). The child
never sees the feed URL. A hard wall-clock limit (``CHILD_WALL_S``) kills it; on Linux it also runs under an address
space limit (``CHILD_MEM_BYTES``). The answer is read incrementally: more than ``OUTPUT_MAX`` bytes kills the child at
once, so the parent never buffers more than the cap. A kill (time or size) or an answer that does not check out is the
FeedError ``FAILED``, a child that exits non-zero is ``CRASHED`` (both fixed texts, nothing from the child): the service
keeps the last good plan and backs off. ``close`` kills a running child (server shutdown).

The in-child limits come first: the parse deadline (``PARSE_DEADLINE_S``, a clean "took too long") and the per-series
timer (``SERIES_S``, that series skipped). The wall-clock kill is the last line.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import select
import subprocess
import sys
import threading
import time
from pathlib import Path

from .parse import MAX_EVENTS, PARSE_DEADLINE_S, TITLE_MAX, Event, FeedError, Parsed

CHILD_WALL_S = 30.0
CHILD_MEM_BYTES = 256 * 1024 * 1024
SERIES_S = 2.0
OUTPUT_MAX = 16 * 1024 * 1024
FAILED = "the feed could not be read in time"
CRASHED = "the feed reader failed to start"                 # the child exited non-zero (crash at start, bad code)
NOT_STARTED = "the feed reader could not be started"
ROOT = str(Path(__file__).resolve().parents[2])             # the folder that holds the stadionuhr package
BOOT = ("import sys\nsys.path.insert(0, sys.argv[1])\nfrom stadionuhr.eisplan.child import main\n"
        "sys.exit(main(sys.argv[2:]))\n")
SAFE_ERROR = re.compile(r"[ -~]{1,120}")                    # one short printable line, as the child's fixed texts


class ParseRunner:
    def __init__(self, wall_s: float = CHILD_WALL_S, mem_bytes: int = CHILD_MEM_BYTES,
                 deadline_s: float = PARSE_DEADLINE_S, series_s: float = SERIES_S, max_events: int = MAX_EVENTS, *,
                 child_code: str | None = None):
        """``child_code`` replaces the child's program (tests inject a child that hangs or allocates)."""
        self.wall_s, self.mem_bytes, self.deadline_s, self.series_s = wall_s, mem_bytes, deadline_s, series_s
        self.max_events, self.code = max_events, child_code or BOOT
        self._lock = threading.Lock()
        self._procs: set[subprocess.Popen] = set()
        self._closed = False
        self.last_pid: int | None = None

    def _command(self, start: dt.datetime, end: dt.datetime) -> list[str]:
        return [sys.executable, "-I", "-c", self.code, ROOT, repr(self.wall_s), str(self.mem_bytes),
                start.isoformat(), end.isoformat(), str(self.max_events), repr(self.deadline_s), repr(self.series_s)]

    def parse(self, data: bytes, start: dt.datetime, end: dt.datetime) -> Parsed:
        with self._lock:
            if self._closed:
                raise FeedError("the feed reader is stopped")
            try:
                proc = subprocess.Popen(self._command(start, end), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, env={}, close_fds=True)
            except (OSError, ValueError):
                raise FeedError(NOT_STARTED) from None
            self._procs.add(proc)
            self.last_pid = proc.pid
        try:
            out = _talk(proc, data, self.wall_s)
        finally:
            _reap(proc)
            with self._lock:
                self._procs.discard(proc)
        if self._closed:                # close() killed the child
            raise FeedError(FAILED)
        if proc.returncode != 0:
            raise FeedError(CRASHED)
        return self._decode(out)

    def _decode(self, out: bytes) -> Parsed:
        if len(out) > OUTPUT_MAX:
            raise FeedError(FAILED)
        try:
            answer = json.loads(out)
            if answer.get("ok") is True:
                events, skipped = answer["events"], answer["skipped"]
                truncated = answer.get("truncated", False)
                if not isinstance(events, list) or len(events) > self.max_events or type(truncated) is not bool:
                    raise ValueError
                if type(skipped) is not int or skipped < 0:
                    raise ValueError
                if not all(isinstance(e, dict) and isinstance(e.get("title"), str) and len(e["title"]) <= TITLE_MAX
                           for e in events):
                    raise ValueError
                return Parsed([Event.from_json(e) for e in events], skipped, truncated)
            error = answer.get("error")
        except (ValueError, TypeError, KeyError, AttributeError):
            raise FeedError(FAILED) from None
        raise FeedError(error if isinstance(error, str) and SAFE_ERROR.fullmatch(error) else FAILED)

    def close(self) -> None:
        """Kill a running child and refuse new ones (server shutdown). Safe from any thread."""
        with self._lock:
            self._closed = True
            procs = list(self._procs)
        for proc in procs:
            _kill(proc)


def _talk(proc: subprocess.Popen, data: bytes, wall_s: float) -> bytes:
    """Write ``data`` (in a helper thread, so a child that does not read cannot block us) and read the answer in small
    pieces. Over ``OUTPUT_MAX`` bytes or ``wall_s`` seconds the child is killed and FAILED raised."""
    def write() -> None:
        try:
            proc.stdin.write(data)
            proc.stdin.close()
        except (OSError, ValueError):   # the child is gone or was killed
            pass
    writer = threading.Thread(target=write, name="eisplan-feed-writer", daemon=True)
    writer.start()
    end = time.monotonic() + wall_s
    fd, out = proc.stdout.fileno(), bytearray()
    try:
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise FeedError(FAILED)
            if not select.select([fd], [], [], min(left, 0.5))[0]:
                continue
            chunk = os.read(fd, min(65536, OUTPUT_MAX + 1 - len(out)))
            if not chunk:
                break
            out += chunk
            if len(out) > OUTPUT_MAX:
                raise FeedError(FAILED)
        try:
            proc.wait(timeout=max(end - time.monotonic(), 0.1))
        except subprocess.TimeoutExpired:
            raise FeedError(FAILED) from None
    except (OSError, ValueError):       # the pipe broke
        raise FeedError(FAILED) from None
    finally:
        if proc.poll() is None:
            _kill(proc)
        writer.join(2)
    return bytes(out)


def _kill(proc: subprocess.Popen) -> None:
    try:
        proc.kill()
    except OSError:
        pass


def _reap(proc: subprocess.Popen) -> None:
    """Kill the child if it still runs and wait for it, so no zombie and no orphan is left."""
    if proc.poll() is None:
        _kill(proc)
    for pipe in (proc.stdin, proc.stdout):
        try:
            if pipe is not None:
                pipe.close()
        except OSError:
            pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:   # cannot happen after SIGKILL short of a kernel hang; never block the thread
        pass
