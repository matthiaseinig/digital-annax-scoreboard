"""Panel display rotation, 0, 90, 180 or 270 degrees (only the local kiosk screen, never the LED scoreboard).

On the Pi kiosk (labwc on Wayland, deploy/kiosk.sh) the picture is turned with ``wlr-randr --output <name>
--transform <90|180|270>`` (``normal`` for 0). Touch follows because deploy/kiosk.sh maps the touch device to the output in
labwc's rc.xml. Same rules as stadionuhr/display_power.py: fixed argument lists, never a shell and never user input,
every call has a timeout, the compositor socket is found in ``XDG_RUNTIME_DIR``, the runner is injectable, and nothing
here raises into the caller. Without ``wlr-randr`` or a Wayland session (a dev machine) it logs once and answers False.

The output is the first one whose name starts with ``DSI`` (the official touch display), else the first one listed;
the choice is logged.
"""

from __future__ import annotations

import logging
import shutil
import threading
from typing import Callable

from .display_power import DisplayPower, Result, Runner, default_run

log = logging.getLogger("stadionuhr.display")

WLR_RANDR = "wlr-randr"
TIMEOUT_S = 5
ALLOWED = (0, 90, 180, 270)
TRANSFORMS = {0: "normal", 90: "90", 180: "180", 270: "270"}


def check_rotation(v: int) -> int:
    """Pydantic after-validator (config and backup): only 0, 90, 180 and 270."""
    if v not in ALLOWED:
        raise ValueError("display_rotation must be 0, 90, 180 or 270")
    return v


def parse_outputs(text: str) -> list[str]:
    """Output names from ``wlr-randr`` text: the first word of every line that is not indented."""
    names = []
    for line in (text or "").splitlines():
        if line and not line[0].isspace():
            names.append(line.split()[0])
    return names


def pick_output(names: list[str]) -> str | None:
    for n in names:
        if n.startswith("DSI"):
            return n
    return names[0] if names else None


class DisplayRotation:
    def __init__(self, run: Runner = default_run, which: Callable[[str], str | None] = shutil.which,
                 runtime_dir: str | None = None):
        self._run, self._which = run, which
        self._power = DisplayPower(run=run, which=which, runtime_dir=runtime_dir)   # only for its compositor lookup
        self._lock = threading.Lock()
        self._warned: set[str] = set()

    def _warn_once(self, key: str, msg: str, *args) -> None:
        if key not in self._warned:
            self._warned.add(key)
            log.warning(msg, *args)

    def set(self, degrees: int) -> bool:
        """Turn the panel picture to 0, 90, 180 or 270 degrees. True only when wlr-randr accepted it. Never raises."""
        try:
            return self._set(degrees)
        except Exception as e:  # noqa: BLE001 - a display problem must never break the caller
            log.warning("display rotation failed: %s", e)
            return False

    def _set(self, degrees: int) -> bool:
        if degrees not in ALLOWED or isinstance(degrees, bool):
            log.warning("display rotation %r is not 0, 90, 180 or 270, ignored", degrees)
            return False
        with self._lock:
            if not self._which(WLR_RANDR):
                self._warn_once("binary", "wlr-randr not installed: the display rotation setting needs it (sudo apt install wlr-randr)")
                return False
            env = self._power._wayland_env()
            if env is None:
                self._warn_once("wayland", "no Wayland session found: display rotation not applied")
                return False
            listing = self._run([WLR_RANDR], TIMEOUT_S, env)
            if listing.returncode != 0:
                log.warning("wlr-randr failed (rc %s): %s", listing.returncode, (listing.stderr or "").strip()[:200])
                return False
            names = parse_outputs(listing.stdout)
            output = pick_output(names)
            if output is None:
                log.warning("wlr-randr listed no output: display rotation not applied")
                return False
            if not output.startswith("DSI"):
                log.warning("no DSI output among %s: using the first one, %s", names, output)
            transform = TRANSFORMS[degrees]
            r = self._run([WLR_RANDR, "--output", output, "--transform", transform], TIMEOUT_S, env)
            if r.returncode != 0:
                log.warning("wlr-randr --transform failed (rc %s): %s", r.returncode, (r.stderr or "").strip()[:200])
                return False
            log.info("display rotation %s degrees on output %s", degrees, output)
            return True
