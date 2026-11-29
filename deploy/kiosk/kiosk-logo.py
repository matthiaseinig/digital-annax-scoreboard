#!/usr/bin/env python3
"""Put the club logo next to the kiosk loading page and make the black wallpaper behind Chromium (issue #69).

    kiosk-logo.py DIR NAME < logo-bytes

DIR is the loading page folder (~/.local/share/stadionuhr/kiosk). NAME is the logo's file name; only its extension
counts (.svg or a raster picture). The bytes come on stdin, so deploy/splash.sh (root) can hand over a file the user
cannot read and still run this as the folder's owner. Called by deploy/kiosk.sh and deploy/splash.sh.

1. logo.png (or logo.svg for an SVG) is replaced atomically, the other one is removed: the page shows logo.png, else
   logo.svg, else only the text.
2. wallpaper.png: the logo and "Wird geladen..." on transparent, laid out like the Plymouth theme of deploy/splash.sh
   (logo at most 480 px, 60 % of the panel's short side, text 40 px below it, 44 px DejaVu Sans, light grey), on a
   canvas that keeps the logo exactly in its middle. The kiosk launcher shows it with swaybg (centred, black around it)
   while Chromium starts, so the screen never goes black between labwc and the loading page. Needs Pillow; an SVG
   needs rsvg-convert. Without them the wallpaper is left out (and a stale one removed): the launcher then starts no
   swaybg and labwc's own background is black.
Never raises on a bad picture: it prints what it did and exits 0. Exit 2 only for wrong arguments.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

LOGO_MAX = 480           # 0.6 x 800, the short side of the Waveshare panel (deploy/splash.sh: side * 0.6)
TEXT = "Wird geladen..."  # the Plymouth theme's third frame
TEXT_PX = 44              # deploy/splash.sh TEXT_PX
TEXT_GAP = 40             # deploy/splash.sh TEXT_GAP
TEXT_RGBA = (230, 230, 230, 255)
FONT = os.environ.get("KIOSK_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
MAX_BYTES = 20 * 1024 * 1024


def write_atomic(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".kiosk-logo.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def svg_to_png(data: bytes) -> bytes | None:
    if not shutil.which("rsvg-convert"):
        return None
    try:
        r = subprocess.run(["rsvg-convert", "-w", "1024", "-a"], input=data, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 and r.stdout else None


def wallpaper(raster: bytes) -> bytes | None:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    try:
        logo = Image.open(io.BytesIO(raster)).convert("RGBA")
        logo.thumbnail((LOGO_MAX, LOGO_MAX))
        lw, lh = logo.size
        text = None
        if os.path.isfile(FONT):
            font = ImageFont.truetype(FONT, TEXT_PX)
            asc, desc = font.getmetrics()
            tw, th = int(font.getbbox(TEXT)[2]) + 4, asc + desc + 4
            text = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
            ImageDraw.Draw(text).text((2, 2), TEXT, font=font, fill=TEXT_RGBA)
        pad = TEXT_GAP + text.size[1] if text else 0
        w = max(lw, text.size[0] if text else 0)
        canvas = Image.new("RGBA", (w, lh + 2 * pad), (0, 0, 0, 0))
        canvas.paste(logo, ((w - lw) // 2, pad), logo)
        if text:
            canvas.paste(text, ((w - text.size[0]) // 2, pad + lh + TEXT_GAP), text)
        out = io.BytesIO()
        canvas.save(out, "PNG")
        return out.getvalue()
    except Exception as e:  # noqa: BLE001 - a broken picture must not stop the kiosk install
        print(f"kiosk-logo: no wallpaper ({type(e).__name__}: {e})")
        return None


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    folder, name = Path(argv[1]), argv[2]
    if not folder.is_dir():
        print(f"kiosk-logo: {folder} is not a folder", file=sys.stderr)
        return 2
    data = sys.stdin.buffer.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        print("kiosk-logo: no logo (empty or larger than 20 MB): the page shows the text alone")
        return 0
    is_svg = name.lower().endswith(".svg")
    keep, drop = ("logo.svg", "logo.png") if is_svg else ("logo.png", "logo.svg")
    write_atomic(folder / keep, data)
    (folder / drop).unlink(missing_ok=True)
    raster = svg_to_png(data) if is_svg else data
    paper = wallpaper(raster) if raster else None
    if paper:
        write_atomic(folder / "wallpaper.png", paper)
        print(f"kiosk-logo: {keep} and wallpaper.png written to {folder}")
    else:
        (folder / "wallpaper.png").unlink(missing_ok=True)
        print(f"kiosk-logo: {keep} written to {folder}; no wallpaper (needs python3-pil"
              f"{' and librsvg2-bin for an SVG logo' if is_svg else ''}), Chromium starts on black")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
