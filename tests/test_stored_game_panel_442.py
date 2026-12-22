"""#442 on the panel: the browser check tests/stored_game_442_check.mjs (headless; the question on Start, in the pregame, on the Eisplan
tab, with hockey-online and for Eisdisco, two devices, three sizes) and the wiring that needs no browser."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
WEB = HERE.parent / "stadionuhr" / "web"


def test_442_the_question_in_both_languages():
    """Every code of the guard has its text, and the line of the game stands in it."""
    from stadionuhr import gameguard
    for lang in ("de", "en"):
        texts = json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        for code in gameguard.TEXT:
            assert "{game}" in texts[f"stake.{code}"], (lang, code)


def playwright() -> bool:
    if not shutil.which("node"):
        return False
    look = "for (const p of ['playwright', (process.env.NODE_PATH || '') + '/playwright', '/opt/node22/lib/node_modules/playwright']) " \
           "try { require.resolve(p); process.exit(0); } catch {} process.exit(1)"
    return subprocess.run(["node", "-e", look], capture_output=True, timeout=60, check=False).returncode == 0


def test_442_the_question_on_two_devices_in_a_browser():
    if not playwright():
        pytest.skip("playwright is not installed")
    out = subprocess.run(["node", str(HERE / "stored_game_442_check.mjs")], capture_output=True, text=True, timeout=600, check=False,
                         env={**os.environ, "PYTHON": sys.executable})
    assert out.returncode == 0, "\n".join(re.findall(r"FAIL.*", out.stderr + out.stdout)) or out.stderr[-2000:]
