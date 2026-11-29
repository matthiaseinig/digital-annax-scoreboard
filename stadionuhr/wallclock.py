"""Time of day for the idle clock: local time (Europe/Berlin) and whether the system clock can be trusted.

The Pi has no RTC: after a power loss the clock starts at the last saved time until NTP (systemd-timesyncd) has
synchronised it. ``/run/systemd/timesync/synchronized`` exists once that happened. A clock that is not synchronised, or
whose year is before 2025, is reported as unsynchronised and the board then never shows a (wrong) time of day.
Both the time source and the sync check are injectable for tests. The sync result is cached for ``ttl`` seconds, so
the engine's 50 ms step does not touch the file system.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")
MIN_YEAR = 2025
SYNC_FLAG = Path("/run/systemd/timesync/synchronized")
SYNC_TTL_S = 30.0


def flag_known(flag: Path = SYNC_FLAG) -> bool:
    """True when this host has a time source at all: systemd-timesyncd creates the flag's folder when it runs
    (no folder = no timesyncd, e.g. a dev machine: "unknown", not "not synchronised")."""
    return flag.parent.is_dir()


def flag_synced(now: datetime, flag: Path = SYNC_FLAG) -> bool:
    """True when timesyncd reports a synchronised clock and the year is plausible."""
    return now.year >= MIN_YEAR and flag.exists()


class WallClock:
    def __init__(self, now: Callable[[], datetime] | None = None, synced: Callable[[], bool] | None = None,
                 ttl: float = SYNC_TTL_S, mono: Callable[[], float] = time.monotonic,
                 known: Callable[[], bool] | None = None):
        self._now = now or (lambda: datetime.now(TZ))
        self._synced = synced or (lambda: flag_synced(self._now()))
        # an injected sync source is a known time source; the default one is known when timesyncd has a state folder
        self._known = known or ((lambda: True) if synced else (lambda: flag_known()))
        self.ttl, self._mono = ttl, mono
        self._checked: tuple[float, bool] | None = None

    def now(self) -> datetime:
        """Local time (Europe/Berlin)."""
        return self._now().astimezone(TZ)

    def synced(self) -> bool:
        t = self._mono()
        if self._checked is None or not 0 <= t - self._checked[0] < self.ttl:
            self._checked = (t, bool(self._synced()))
        return self._checked[1]

    def sync_state(self) -> bool | None:
        """True / False when a time source reports it, None when the host has no time source (health, panel hint)."""
        return self.synced() if self._known() else None

    def hhmm(self) -> tuple[int, int] | None:
        """(hour, minute) local, or None while the clock is not synchronised."""
        if not self.synced():
            return None
        n = self.now()
        return n.hour, n.minute
