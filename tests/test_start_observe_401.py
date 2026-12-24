"""#401: the Start page never hands ResizeObserver.observe a missing element, and its fitting still follows the size after the page was
left and opened again. The browser part is tests/start_observe_401_check.mjs (headless); it is skipped without node or playwright."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent


@pytest.fixture(scope="module")
def seen():
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    out = subprocess.run(["node", str(HERE / "start_observe_401_check.mjs")], capture_output=True, text=True, timeout=90, check=False,
                         env={**os.environ, "PYTHON": sys.executable})
    if "playwright not found" in out.stderr:
        pytest.skip("playwright is not installed")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_ac1_401_leaving_the_start_page_while_it_loads_observes_nothing_missing(seen):
    assert seen["errors"] == []


def test_ac2_401_the_fitting_follows_a_size_change_after_the_page_was_opened_again(seen):
    assert seen["before"] and seen["after"] and seen["before"] != seen["after"]
