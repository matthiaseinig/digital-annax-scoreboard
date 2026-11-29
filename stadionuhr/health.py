"""Raspberry Pi health for the admin panel: CPU temperature, throttling flags, load, memory, disk, uptime.

Every value is optional: a source that is missing or unreadable (a non-Pi host, no vcgencmd) gives ``None`` for
that field and never an error. ``vcgencmd`` is called with an argument list (no shell) and a 2 s timeout through an
injectable runner ``run(args, timeout) -> (returncode, stdout)``. The sysfs and proc roots are injectable for tests.
The snapshot is cached for 2 s so a polling panel does not spawn vcgencmd on every request.

Throttled bitmask (``vcgencmd get_throttled``): bit 0 under-voltage now, 1 frequency capped now, 2 throttled now,
3 soft temperature limit now; bits 16 to 19 the same since boot.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

CACHE_SECONDS = 2.0
VCGENCMD_TIMEOUT = 2.0
FLAGS = {"under_voltage": 0, "freq_capped": 1, "throttled": 2, "soft_temp_limit": 3}


def default_run(args: list[str], timeout: float) -> tuple[int, str]:
    """Run a command without a shell. Never raises: a missing binary or a timeout is a non-zero code."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return 124, ""
    except OSError:
        return 127, ""
    return p.returncode, p.stdout


def parse_throttled(text: str) -> dict | None:
    """Parse ``throttled=0x50005`` into {raw, now: {...}, since_boot: {...}}; None when it does not parse."""
    key, sep, val = text.strip().partition("=")
    if key != "throttled" or not sep:
        return None
    try:
        raw = int(val.strip(), 16)
    except ValueError:
        return None
    if not 0 <= raw <= 0xFFFFFFFF:
        return None
    return {"raw": f"0x{raw:x}",
            "now": {name: bool(raw >> bit & 1) for name, bit in FLAGS.items()},
            "since_boot": {name: bool(raw >> (bit + 16) & 1) for name, bit in FLAGS.items()}}


class Health:
    def __init__(self, data_dir: str | Path | None = None, *, sys_root: str | Path = "/sys", proc_root: str | Path = "/proc",
                 run: Callable[[list[str], float], tuple[int, str]] = default_run, clock: Callable[[], float] = time.monotonic):
        self.data_dir = Path(data_dir) if data_dir is not None else Path(".")
        self.sys_root, self.proc_root = Path(sys_root), Path(proc_root)
        self.run, self.clock = run, clock
        self._lock = threading.Lock()
        self._cached: tuple[float, dict] | None = None

    def snapshot(self) -> dict:
        with self._lock:
            now = self.clock()
            if self._cached and 0 <= now - self._cached[0] < CACHE_SECONDS:
                return self._cached[1]
            snap = self._collect()
            self._cached = (now, snap)
            return snap

    def _read(self, path: Path) -> str | None:
        try:
            return path.read_text()
        except (OSError, ValueError):
            return None

    def _collect(self) -> dict:
        return {"cpu_temp_c": self._temp(), "throttled": self._throttled(), "load": self._load(), "memory": self._memory(),
                "disk": self._disk(), "uptime_s": self._uptime()}

    def _temp(self) -> float | None:
        raw = self._read(self.sys_root / "class/thermal/thermal_zone0/temp")
        try:
            return round(int(raw.strip()) / 1000, 1) if raw is not None else None
        except ValueError:
            return None

    def _throttled(self) -> dict | None:
        code, out = self.run(["vcgencmd", "get_throttled"], VCGENCMD_TIMEOUT)
        return parse_throttled(out) if code == 0 else None

    def _load(self) -> list[float] | None:
        try:
            return [round(x, 2) for x in os.getloadavg()]
        except OSError:
            return None

    def _memory(self) -> dict | None:
        raw = self._read(self.proc_root / "meminfo")
        if raw is None:
            return None
        kb: dict[str, int] = {}
        for line in raw.splitlines():
            name, _, rest = line.partition(":")
            parts = rest.split()
            if name in ("MemTotal", "MemAvailable") and parts and parts[0].isdigit():
                kb[name] = int(parts[0])
        if "MemTotal" not in kb or "MemAvailable" not in kb:
            return None
        return {"total_mb": kb["MemTotal"] // 1024, "available_mb": kb["MemAvailable"] // 1024}

    def _disk(self) -> dict | None:
        try:
            u = shutil.disk_usage(self.data_dir)
        except OSError:
            return None
        return {"total_mb": u.total // 1048576, "free_mb": u.free // 1048576}

    def _uptime(self) -> int | None:
        raw = self._read(self.proc_root / "uptime")
        try:
            return int(float(raw.split()[0])) if raw else None
        except (ValueError, IndexError):
            return None
