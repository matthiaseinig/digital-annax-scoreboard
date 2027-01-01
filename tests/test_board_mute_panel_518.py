"""#518 on the panel (owner decision D21 point 2): a muted board is shown and can be driven again, without a HockeyOnline link or a test
game. The browser check is tests/board_mute_518_check.mjs (headless, three sizes)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from test_testgame import _playwright_node_path

HERE = Path(__file__).parent


def test_518_a_muted_board_is_shown_and_can_be_driven_again() -> None:
    np = _playwright_node_path()
    if np is None:
        pytest.skip("node with playwright is not installed")
    r = subprocess.run(["node", str(HERE / "board_mute_518_check.mjs")], capture_output=True, text=True, timeout=600, check=False,
                       cwd=HERE.parent, env={**os.environ, "NODE_PATH": np, "PYTHON": sys.executable})
    assert r.returncode == 0, r.stdout + r.stderr
