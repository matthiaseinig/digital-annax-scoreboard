"""Panel display on and off (only the local kiosk screen, never the LED scoreboard).

On the Pi kiosk (labwc on Wayland, deploy/kiosk.sh) the display is switched with DPMS through ``wlopm``: the output
stays enabled, so touch input still reaches Chromium and the touch that wakes the screen arrives. Without ``wlopm``
the backlight (``/sys/class/backlight/*/bl_power``) is the fallback; there the touch screen keeps working only if the
panel's touch controller does. Anywhere else (a dev machine) nothing happens and the answer says ``supported: false``.

Rules: fixed argument lists, never a shell and never user input; every call has a timeout. The server process runs
as a systemd service without a desktop session, so it finds the compositor itself: ``XDG_RUNTIME_DIR`` (the unit sets
it) and the first ``wayland-N`` socket in it. The runner and the file system paths are injectable, so tests never
touch a real display.
"""

from __future__ import annotations

import glob
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger("stadionuhr.display")

WLOPM = "wlopm"
TIMEOUT_S = 5
REPEAT_S = 2.0          # the same switch again within this time is answered from the last result (idempotent)
BACKLIGHT_DIR = "/sys/class/backlight"


@dataclass
class Result:
    returncode: int
    stdout: str = ""
    stderr: str = ""


Runner = Callable[[list[str], float, dict], Result]


def default_run(args: list[str], timeout: float, env: dict) -> Result:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False, env=env)
    except subprocess.TimeoutExpired:
        return Result(124, "", "timeout")
    except OSError as e:
        return Result(127, "", str(e))
    return Result(p.returncode, p.stdout, p.stderr)


class DisplayPower:
    def __init__(self, run: Runner = default_run, which: Callable[[str], str | None] = shutil.which,
                 backlight_dir: str = BACKLIGHT_DIR, runtime_dir: str | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self._run, self._which, self._backlight_dir = run, which, backlight_dir
        self._runtime_dir = runtime_dir
        self._clock = clock
        self._lock = threading.Lock()
        self._last: tuple[bool, float, dict] | None = None   # (wanted state, time, answer)

    def method(self) -> str | None:
        """``wlopm``, ``backlight`` or None (unsupported)."""
        if self._which(WLOPM) and self._wayland_env() is not None:
            return "wlopm"
        if self._backlight_files():
            return "backlight"
        return None

    def set(self, on: bool) -> dict:
        """Switch the display. Answer: ``{supported, ok, on, method}``; ``on`` is the requested state."""
        with self._lock:
            now = self._clock()
            if self._last and self._last[0] == on and now - self._last[1] < REPEAT_S and self._last[2]["ok"]:
                return dict(self._last[2])
            method = self.method()
            if method is None:
                return {"supported": False, "ok": False, "on": on, "method": None}
            ok = self._wlopm(on) if method == "wlopm" else self._backlight(on)
            answer = {"supported": True, "ok": ok, "on": on, "method": method}
            self._last = (on, now, answer)
            return dict(answer)

    # ---- wlopm ----------------------------------------------------------------------------------------------
    def _runtime(self) -> str:
        return self._runtime_dir or os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"

    def _wayland_env(self) -> dict | None:
        """The compositor socket: WAYLAND_DISPLAY when it names a live socket, else the newest ``wayland-N`` (highest N
        on a tie of age, numerically)."""
        rt = self._runtime()
        wanted = os.environ.get("WAYLAND_DISPLAY", "")
        name = None
        if wanted and os.path.basename(wanted) == wanted and os.path.exists(os.path.join(rt, wanted)):
            name = wanted
        else:
            found = []
            for p in glob.glob(os.path.join(rt, "wayland-*")):
                m = re.fullmatch(r"wayland-(\d+)", os.path.basename(p))
                if m and os.path.exists(p):
                    found.append((os.path.getmtime(p), int(m.group(1)), os.path.basename(p)))
            if found:
                name = max(found)[2]
        if name is None:
            return None
        return {"XDG_RUNTIME_DIR": rt, "WAYLAND_DISPLAY": name, "PATH": "/usr/local/bin:/usr/bin:/bin"}

    def _wlopm(self, on: bool) -> bool:
        env = self._wayland_env()
        if env is None:
            return False
        r = self._run([WLOPM, "--on" if on else "--off", "*"], TIMEOUT_S, env)
        if r.returncode != 0:
            log.warning("wlopm failed (rc %s): %s", r.returncode, (r.stderr or "").strip()[:200])
        return r.returncode == 0

    # ---- backlight ------------------------------------------------------------------------------------------
    def _backlight_files(self) -> list[str]:
        return sorted(glob.glob(os.path.join(self._backlight_dir, "*", "bl_power")))

    def _backlight(self, on: bool) -> bool:
        files = self._backlight_files()
        ok = bool(files)
        for f in files:
            try:
                with open(f, "w") as fh:
                    fh.write("0" if on else "1")        # bl_power: 0 = on, 1 = off (FB_BLANK_POWERDOWN)
            except OSError as e:
                log.warning("backlight %s not writable: %s", f, e)
                ok = False
        return ok
