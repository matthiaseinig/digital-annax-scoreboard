#!/usr/bin/env python3
"""Makes the bundled Celtics Cup 2026 data of stadionuhr/cup.py from a hockey-online checkout (read only):

    PYTHONPATH=. python scripts/cup_snapshot.py <path to hockeyonline>

Writes stadionuhr/data/celticscup2026.json (only what the clock needs, checked by cup.parse_doc), the crests as PNG
files of at most 256 x 256 pixels to stadionuhr/web/panel/cup/ (small enough for crests.dominant_color) and the cup logo for the
tile of the start page (celticscup-tile.png: its own size, without the empty border).
No network. Run it again after a change of the plan and commit the result."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image

from stadionuhr import cup

SIZE = 256
# Short names for the board (at most 5 letters, teams.SHORT_MAX): the document has none.
SHORT = {
    "ESV Türkheim": "ESVT", "EHC Klostersee": "EHCK", "EHC Nürnberg": "EHCN", "ESC River Rats Geretsried": "ESCG",
    "EV Pfronten": "EVP", "EVM Moosburg": "EVM", "EC Pfaffenhofen": "ECP", "ECDC Memmingen": "ECDCM",
    "EV Königsbrunn": "EVK", "ERSC Ottobrunn": "ERSCO", "Traunsee Sharks Gmunden": "TSG", "Freising Black Bears": "FBB",
    "EV Bad Wörishofen": "EVBW", "ESV Kaufbeuren": "ESVK", "SC Riessersee": "SCR", "ERC Ingolstadt": "ERCI",
}


def shrink(src: Path, dst: Path) -> None:
    img = Image.open(src).convert("RGBA")
    img.thumbnail((SIZE, SIZE), Image.Resampling.LANCZOS)
    img.save(dst, "PNG", optimize=True)


def crop(src: Path, dst: Path) -> None:
    img = Image.open(src).convert("RGBA")
    img.crop(img.getchannel("A").point(lambda a: 255 if a >= 16 else 0).getbbox()).save(dst, "PNG", optimize=True)


def main(root: Path) -> None:
    raw = json.loads((root / "app/src/domain/tournament-site/data/celticscup2026.json").read_text(encoding="utf-8"))
    public = root / "app/public"
    doc = cup.parse_doc(raw)
    paths = {t["id"]: t["logo"] for t in raw["teams"] if t.get("logo")}
    cup.CRESTS.mkdir(parents=True, exist_ok=True)
    for old in cup.CRESTS.glob("*.png"):
        old.unlink()
    for t in doc["teams"]:
        t.setdefault("shortName", SHORT[t["name"]])
        if t["id"] in paths:
            shrink(public / paths[t["id"]].lstrip("/"), cup.CRESTS / t["logo"])
    crop(public / raw["branding"]["logos"]["tournament"].lstrip("/"), cup.CRESTS / "celticscup-tile.png")
    cup.BUNDLE.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
