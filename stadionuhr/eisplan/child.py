"""The child process of isolate.py: limits first, then the parse. The feed bytes come on stdin, one JSON answer goes to
stdout (``{"ok": true, "events": [...], "skipped": n, "truncated": bool}`` or ``{"ok": false, "error": "<fixed text>"}``). The child
gets no feed URL, no environment and no open files besides its pipes.

Only the standard library is imported before the limits are set; the parser (icalendar) is imported after them.
Limits: no core file; a CPU-time limit a little above the wall-clock kill, so an orphaned child (the server died) still
ends; on Linux an address-space limit (``RLIMIT_AS``), so a runaway expansion ends with a MemoryError instead of eating
the Pi's memory. macOS ignores ``RLIMIT_AS``; there the parent's wall-clock kill is the bound.

The child runs single-threaded, so a timer signal can interrupt one series that loops without yielding (a rule that
never matches): that series is skipped, the rest of the feed is kept.

argv: wall_s mem_bytes start end max_events deadline_s series_s
"""

from __future__ import annotations

import contextlib
import json
import math
import resource
import signal
import sys
from typing import Iterator


class SeriesTooSlow(Exception):
    """Raised by the timer inside the expansion of one series; parse.py skips that series only."""


def limit(wall_s: float, mem_bytes: int) -> None:
    cpu = math.ceil(wall_s) + 1
    _lower(resource.RLIMIT_CORE, 0, 0)
    _lower(resource.RLIMIT_CPU, cpu, cpu + 1)
    if sys.platform.startswith("linux"):
        _lower(resource.RLIMIT_AS, mem_bytes, mem_bytes)


def _lower(which: int, soft: int, hard: int) -> None:
    """Never above the current hard limit: lowering a limit is always allowed, so this cannot fail for lack of
    rights."""
    _, cur_hard = resource.getrlimit(which)
    if cur_hard != resource.RLIM_INFINITY:
        hard = min(hard, cur_hard)
        soft = min(soft, hard)
    resource.setrlimit(which, (soft, hard))


@contextlib.contextmanager
def series_timer(seconds: float) -> Iterator[None]:
    def fire(signum, frame):
        raise SeriesTooSlow()
    old = signal.signal(signal.SIGALRM, fire)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def main(argv: list[str]) -> int:
    wall_s, mem_bytes = float(argv[0]), int(argv[1])
    limit(wall_s, mem_bytes)
    import datetime as dt

    from .parse import TZ, FeedError, parse_feed
    start, end = dt.datetime.fromisoformat(argv[2]).astimezone(TZ), dt.datetime.fromisoformat(argv[3]).astimezone(TZ)
    max_events, deadline_s, series_s = int(argv[4]), float(argv[5]), float(argv[6])
    data = sys.stdin.buffer.read()
    try:
        parsed = parse_feed(data, start, end, max_events, deadline_s, guard=lambda: series_timer(series_s))
        answer: dict = {"ok": True, "events": [e.to_json() for e in parsed.events], "skipped": parsed.skipped,
                  "truncated": parsed.truncated}
    except FeedError as e:              # fixed texts (parse.py), never feed content
        answer = {"ok": False, "error": str(e)}
    except MemoryError:
        answer = {"ok": False, "error": "the feed is too large to read"}
    except Exception as e:
        answer = {"ok": False, "error": f"unexpected error ({type(e).__name__})"}
    sys.stdout.buffer.write(json.dumps(answer).encode())
    sys.stdout.buffer.flush()
    return 0
