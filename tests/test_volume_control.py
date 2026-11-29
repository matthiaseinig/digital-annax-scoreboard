"""The crescendo volume control's arithmetic (stadionuhr/web/panel/volume-math.js), run through node (no DOM)."""
import shutil
import subprocess
from pathlib import Path

import pytest

CHECK = Path(__file__).parent / "volume_check.mjs"
MATH = Path(__file__).parent.parent / "stadionuhr" / "web" / "panel" / "volume-math.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_volume_math():
    r = subprocess.run(["node", str(CHECK), str(MATH)], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, check=False)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_player_math():
    """Search folding (umlauts), the Play/Pause mapping onto MUSIK STOPP (game) or pause (no game), list moves."""
    check, mod = Path(__file__).parent / "player_check.mjs", MATH.parent / "player-math.js"
    r = subprocess.run(["node", str(check), str(mod)], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, check=False)
    assert r.returncode == 0, r.stdout + r.stderr
