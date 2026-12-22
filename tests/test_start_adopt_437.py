"""#437: a tap on a game of today in the Eisplan column of the Start page takes the entry over like "Übernehmen" of the Eisplan tab.
The decision is a pure helper (eisplan-math.js ``columnTap``), run by node in tests/start_adopt_437_math.mjs; the wiring, the question, the
hockey-online check and the fit of the panel are in the browser check tests/start_adopt_437_check.mjs (headless, as the other panel checks)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).parent


@pytest.fixture(scope="module")
def answers():
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    out = subprocess.run(["node", str(HERE / "start_adopt_437_math.mjs")], capture_output=True, text=True, timeout=60, check=False)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.parametrize("name", [
    "ac1_untouched_board_takes_the_game_over_without_a_question",
    "ac2_a_stored_game_offered_asks_first",
    "ac2_a_test_game_asks_first",
    "ac2_another_entrys_warmup_asks_first",
    "ac3_a_game_on_the_board_is_todays_start",
    "ac4_a_game_of_another_day_is_todays_start",
    "ac5_entries_that_are_no_game_stay_todays_start",
    "ac6_what_holds_already_is_todays_start",
])
def test_column_tap(answers, name):
    assert answers[name] is True
