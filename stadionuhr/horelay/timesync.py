"""Server time estimate from ping and pong (protocol section 4.6): ``offset = s - (c + rtt / 2)``, keeping the sample with
the smallest round trip of the last 8 (min-RTT filter).

``c`` is the Pi's monotonic clock in milliseconds (the relay echoes it unchanged), so a jump of the Pi's wall clock (NTP
after a cold start without RTC) never moves the estimate: server time = monotonic ms + offset.
"""

from __future__ import annotations

from collections import deque

WINDOW = 8


class OffsetEstimator:
    def __init__(self, window: int = WINDOW):
        self._samples: deque[tuple[float, float]] = deque(maxlen=window)    # (rtt, offset)

    def reset(self) -> None:
        self._samples.clear()

    def add(self, sent_ms: float, server_ms: float, recv_ms: float) -> None:
        rtt = recv_ms - sent_ms
        if rtt < 0:
            return
        self._samples.append((rtt, server_ms - (sent_ms + rtt / 2)))

    @property
    def best(self) -> tuple[float, float] | None:
        """(offset, rtt) of the sample with the smallest round trip, or None before the first pong."""
        if not self._samples:
            return None
        rtt, offset = min(self._samples, key=lambda s: s[0])
        return offset, rtt

    def server_now(self, mono_ms: float) -> int | None:
        b = self.best
        return None if b is None else int(mono_ms + b[0])
