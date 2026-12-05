"""Is the kiosk and boot splash setup of this Pi as new as the release that is installed? (issue #168)

The in-app update (deploy/update.sh) replaces the program and the system units but never runs ``deploy/kiosk.sh`` or
``deploy/splash.sh``, so boot and touch fixes in those two scripts only arrive when somebody runs them again. Each script
has a setup version in the release (``deploy/kiosk.version``, ``deploy/splash.version``, one whole number, raised when the
script's result changes) and writes the number it ran with into the data folder (``setup-kiosk.version``,
``setup-splash.version``) when it finishes. This module compares the two and names the command to run. Admin > System shows
the answer (``GET /api/system/health``, field ``setup``).

A part that is not installed on this machine (no kiosk launcher, no Plymouth theme: a development machine, a headless Pi) is
never reported. A missing or unreadable marker on an installed part counts as version 0: it was set up before the markers.
Nothing here raises; nothing here runs the scripts.
"""

from __future__ import annotations

from pathlib import Path

THEMES_DIR = Path("/usr/share/plymouth/themes")


def _number(path: Path) -> int | None:
    """The whole number in a one-line file, or None (missing, unreadable, not a number, negative)."""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return int(text) if text.isascii() and text.isdigit() and len(text) < 9 else None


def check(repo: Path | str, data_dir: Path | str | None = None, home: Path | str | None = None,
          themes_dir: Path | str = THEMES_DIR) -> dict:
    """``{"outdated": bool, "items": [{name, installed, required, outdated, command}]}`` for the parts that are installed here.

    ``installed``: the marker's number, 0 when there is none. ``required``: the number in the release (a part without a
    version file in the release is left out). ``command``: what to run in a terminal on the Pi, from the program folder."""
    repo = Path(repo)
    data = Path(data_dir) if data_dir is not None else repo / "data"
    home = Path(home) if home is not None else Path.home()
    parts = (
        ("kiosk", home / ".local" / "bin" / "stadionuhr-kiosk", f"cd {repo} && ./deploy/kiosk.sh"),
        ("splash", Path(themes_dir) / "stadionuhr", f"cd {repo} && sudo ./deploy/splash.sh"),
    )
    items = []
    for name, marker_of_install, command in parts:
        required = _number(repo / "deploy" / f"{name}.version")
        if required is None or not marker_of_install.exists():
            continue
        installed = _number(data / f"setup-{name}.version") or 0
        items.append({"name": name, "installed": installed, "required": required, "outdated": installed < required, "command": command})
    return {"outdated": any(i["outdated"] for i in items), "items": items}
