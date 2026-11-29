#!/usr/bin/env python3
"""Touch mapping in labwc's rc.xml for deploy/kiosk.sh, so touch follows the display rotation.

    kiosk-touch.py install <rc.xml> <output>    add (or upgrade) our managed block
    kiosk-touch.py remove <rc.xml>              take our managed block out again

The block is ``<touch mapToOutput="OUTPUT"/>`` between two XML comment markers (labwc-config(5); no deviceName: an empty
attribute is a device literally named "" since labwc 0.9.2). Rules: the file is edited as text (single-line files work),
the result must parse as XML or the original stays untouched, an rc.xml with its own <touch> element is never changed,
a missing user rc.xml starts from /etc/xdg/labwc/rc.xml when that exists (override: KIOSK_SYSTEM_RC) so the system theme
and keybinds stay. Exit 0 always except for usage errors (also when rc.xml cannot be read or written), so kiosk.sh goes on;
the messages say what happened.
"""

from __future__ import annotations   # Python 3.9 can import it too

import os
import re
import sys
import tempfile
import xml.dom.minidom

BEGIN = "<!-- >>> stadionuhr touch mapping (managed by deploy/kiosk.sh) >>> -->"
END = "<!-- <<< stadionuhr touch mapping <<< -->"
BLOCK_RE = re.compile(r"[ \t]*<!-- >>> stadionuhr touch mapping.*?<<< stadionuhr touch mapping <<< -->[ \t]*\n?", re.S)
OUTPUT_RE = re.compile(r"[A-Za-z0-9_-]+")
CLOSE_RE = re.compile(r"</(labwc_config|openbox_config)\s*>")
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
TOUCH_RE = re.compile(r"<touch[\s/>]")
EMU_RE = re.compile(r"<touch\b[^>]*?(mouseEmulation\s*=\s*[\"\']yes[\"\'])[^>]*>", re.I)
MINIMAL = '<?xml version="1.0"?>\n<labwc_config>\n</labwc_config>\n'


def valid(text: str) -> bool:
    try:
        xml.dom.minidom.parseString(text.encode("utf-8"))
        return True
    except Exception:  # noqa: BLE001 - any parse problem means "do not write"
        return False


class Unreadable(Exception):
    """The file exists but cannot be read as UTF-8 text: never replaced by a copy of the system rc.xml."""


def write(path: str, text: str) -> None:
    path = os.path.realpath(path)          # a symlinked rc.xml (dotfiles) stays a symlink; its target is edited
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    try:
        mode = os.stat(path).st_mode & 0o777
    except FileNotFoundError:
        mode = 0o644
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".rc.xml.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)                # keep the file's permissions (mkstemp makes 0600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def read(path: str) -> str | None:
    """None when the file does not exist; Unreadable when it exists but cannot be read."""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise Unreadable(f"{path}: {e.__class__.__name__}") from e


def read_system(path: str) -> str | None:
    try:
        return read(path)
    except Unreadable:
        return None


def install(path: str, output: str) -> str:
    if not OUTPUT_RE.fullmatch(output):
        return f"Touch output {output!r} is not a plain output name (letters, digits, - and _): rc.xml not changed."
    cur = read(path)
    source = "existing"
    if cur is None or not cur.strip():
        sysrc = read_system(os.environ.get("KIOSK_SYSTEM_RC", "/etc/xdg/labwc/rc.xml"))
        if sysrc and sysrc.strip():
            cur, source = sysrc, "copy of the system rc.xml"
        else:
            cur, source = MINIMAL, "new"
    base = BLOCK_RE.sub("", cur)                     # an old managed block is replaced, not kept
    if TOUCH_RE.search(COMMENT_RE.sub("", base)):
        # Raspberry Pi OS' screen settings write <touch ... mouseEmulation="yes"/>: every touch becomes a mouse click,
        # so a finger drag never scrolls the panel. The kiosk needs real touch events: switch that one attribute off.
        fixed = EMU_RE.sub(lambda m: m.group(0).replace(m.group(1), 'mouseEmulation="no"'), cur)
        if fixed != cur and valid(fixed):
            write(path, fixed)
            return (f"{path} already has its own <touch> element: mouseEmulation switched off (touch scrolls the panel); "
                    "the rest of it is kept.")
        return (f"{path} already has its own <touch> element: not changed. Add mapToOutput=\"{output}\" to it by hand "
                "so touch follows the rotation.")
    ends = list(CLOSE_RE.finditer(base))
    if not ends:
        return f"{path} has no </labwc_config>: not changed. Add <touch mapToOutput=\"{output}\"/> by hand."
    i = ends[-1].start()
    block = f"  {BEGIN}\n  <touch mapToOutput=\"{output}\"/>\n  {END}\n"
    head = base[:i]
    if head and not head.endswith("\n"):
        head += "\n"
    new = head + block + base[i:]
    if not valid(new):
        return f"{path} would not be valid XML with the touch mapping: not changed. Add <touch mapToOutput=\"{output}\"/> by hand."
    if new == cur:
        return f"Touch mapping already in {path}, up to date."
    write(path, new)
    return f"Touch mapping written to {path} (output {output}, {source})."


def remove(path: str) -> str:
    cur = read(path)
    if cur is None or not BLOCK_RE.search(cur):
        return f"No touch mapping of ours in {path}."
    new = BLOCK_RE.sub("", cur)
    if not valid(new):
        return f"{path} would not be valid XML without the touch mapping: not changed, remove the block by hand."
    write(path, new)
    return f"Touch mapping removed from {path}."


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[1] == "install":
        job, hint = (lambda: install(argv[2], argv[3])), f'add <touch mapToOutput="{argv[3]}"/> to it by hand'
    elif len(argv) == 3 and argv[1] == "remove":
        job, hint = (lambda: remove(argv[2])), "remove our touch block by hand"
    else:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        print(job())
    except Exception as e:  # noqa: BLE001 - the kiosk install must go on whatever state rc.xml is in
        print(f"Touch mapping not changed ({argv[2]}: {e.__class__.__name__}: {e}); {hint}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
