#!/usr/bin/env python3
"""Write an invisible XCursor theme for the kiosk (issue #101).

    kiosk-cursor.py ICONS_DIR

Makes ICONS_DIR/stadionuhr-none/ (deploy/kiosk.sh passes ~/.icons) with index.theme and cursors/: one fully
transparent 24x24 cursor file, "default", and a symlink to it for every cursor name labwc and Chromium ask for. labwc
loads the theme named in XCURSOR_THEME (deploy/kiosk.sh sets it in ~/.config/labwc/environment) before its first frame
and shows its "default" cursor right away (labwc src/input/cursor.c cursor_init), so with this theme the pointer is
invisible from the compositor's first frame, before Chromium and the panel's own `cursor: none` exist. wlroots only
adds its built-in arrow to a theme that has no cursor at all, which is why every name points at the same picture.
Safe to run again: the folder is rebuilt in a temporary folder and swapped in. Exit 0 when written, 2 for wrong arguments.
"""

from __future__ import annotations

import os
import shutil
import struct
import sys
import tempfile
from pathlib import Path

THEME = "stadionuhr-none"
SIZE = 24                      # nominal size; wlroots picks the closest size, so any XCURSOR_SIZE gets this picture
IMAGE_TYPE = 0xFFFD0002        # XCursor image chunk
# labwc (both of its name sets), the cursor-spec names Chromium uses for CSS cursors, and their X11 aliases.
NAMES = (
    "default", "left_ptr", "arrow", "top_left_arrow", "pointer", "hand1", "hand2", "text", "xterm", "vertical-text",
    "wait", "watch", "progress", "left_ptr_watch", "half-busy", "crosshair", "cross", "tcross", "cell", "plus",
    "help", "question_arrow", "whats_this", "context-menu", "copy", "alias", "dnd-copy", "dnd-link", "dnd-move",
    "dnd-none", "dnd-ask", "no-drop", "not-allowed", "forbidden", "crossed_circle", "circle", "X_cursor",
    "move", "fleur", "all-scroll", "grab", "grabbing", "openhand", "closedhand", "size_all", "zoom-in", "zoom-out",
    "col-resize", "row-resize", "ew-resize", "ns-resize", "nesw-resize", "nwse-resize", "sb_h_double_arrow",
    "sb_v_double_arrow", "size_hor", "size_ver", "size_bdiag", "size_fdiag", "split_h", "split_v",
    "n-resize", "e-resize", "s-resize", "w-resize", "ne-resize", "nw-resize", "se-resize", "sw-resize",
    "top_side", "right_side", "bottom_side", "left_side", "top_left_corner", "top_right_corner",
    "bottom_left_corner", "bottom_right_corner", "pencil", "pirate", "right_ptr", "draft",
)
INDEX = (f"[Icon Theme]\nName={THEME}\n"
         "Comment=Invisible pointer for the StadionUhr kiosk (written by deploy/kiosk.sh, issue #101)\n")


def transparent_cursor(size: int = SIZE) -> bytes:
    """One XCursor file: file header, one table-of-contents entry, one image chunk of fully transparent ARGB pixels."""
    header = struct.pack("<4sIII", b"Xcur", 16, 0x10000, 1)
    toc = struct.pack("<III", IMAGE_TYPE, size, 16 + 12)
    chunk = struct.pack("<IIIIIIIII", 36, IMAGE_TYPE, size, 1, size, size, 0, 0, 0)
    return header + toc + chunk + bytes(4 * size * size)


def write_theme(icons: Path) -> Path:
    icons.mkdir(parents=True, exist_ok=True)
    final = icons / THEME
    tmp = Path(tempfile.mkdtemp(dir=icons, prefix=f".{THEME}."))
    try:
        (tmp / "index.theme").write_text(INDEX, encoding="utf-8")
        cursors = tmp / "cursors"
        cursors.mkdir()
        (cursors / "default").write_bytes(transparent_cursor())
        for name in NAMES:
            if name != "default":
                (cursors / name).symlink_to("default")
        os.chmod(tmp, 0o755)
        old = None
        if final.exists() or final.is_symlink():
            old = icons / f".{THEME}.old.{os.getpid()}"
            final.rename(old)
        tmp.rename(final)
        if old is not None:
            shutil.rmtree(old, ignore_errors=True)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return final


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    path = write_theme(Path(argv[1]))
    print(f"kiosk-cursor: invisible pointer theme written to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
