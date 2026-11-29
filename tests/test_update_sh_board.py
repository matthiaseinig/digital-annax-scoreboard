"""board_check() of deploy/update.sh on its own (issue #76): how root reads GET /api/state before it installs.

tests/test_update_sh.py runs the whole script and needs Linux tools (flock, runuser, GNU stat); this file runs only
the function, cut out of the script, with a fake curl on PATH, so it also runs on a Mac.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from stadionuhr.engine import Engine
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def board_check_source() -> str:
    script = (ROOT / "deploy" / "update.sh").read_text()
    m = re.search(r"^board_check\(\) \{\n.*?^\}\n", script, re.S | re.M)
    assert m, "board_check() not found in deploy/update.sh"
    return m.group(0)


def run_check(tmp_path: Path, body: str | None) -> tuple[int, str]:
    """(return code, BUSY) of board_check with curl answering ``body`` (None: curl fails, no server)."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    (tmp_path / "body.json").write_text(body or "")
    curl = bindir / "curl"
    curl.write_text("#!/bin/sh\n" + ("exit 7\n" if body is None else f'cat "{tmp_path / "body.json"}"\n'))
    curl.chmod(0o755)
    script = f'PORT=8080\n{board_check_source()}\nboard_check\nrc=$?\necho "$rc $BUSY"\n'
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True,
                       env={"PATH": f"{bindir}:/usr/bin:/bin"})
    rc, _, busy = p.stdout.strip().partition(" ")
    return int(rc), busy


def state_body(clock_running: bool, on_board: bool | None) -> str:
    st = {"phase": "game", "clock": {"seconds": 1.0, "running": clock_running, "count_down": True}}
    if on_board is not None:
        st["game_on_board"] = on_board
    return json.dumps(st)


@pytest.mark.parametrize("clock,on_board,rc,busy", [
    (False, False, 1, ""),                   # free: install
    (True, False, 0, "clock_running"),
    (False, True, 0, "game_on_board"),
    (True, True, 0, "clock_running"),
    (False, None, 2, ""),                    # cannot say whether a game is on the board: never "free"
])
def test_board_check_reads_clock_and_game(tmp_path, clock, on_board, rc, busy):
    assert run_check(tmp_path, state_body(clock, on_board)) == (rc, busy)


def test_board_check_without_a_server_cannot_say(tmp_path):
    assert run_check(tmp_path, None) == (2, "")


def test_board_check_understands_the_real_state_of_the_engine(tmp_path):
    """The body is what the server really publishes, so the grep in update.sh and engine.state() agree."""
    e = Engine(MockTransport(), Scoreboard())
    e.board.begin_game()
    assert run_check(tmp_path, json.dumps(e.state())) == (1, "")
    e.board.home.score = 1
    e.board.touch()
    assert run_check(tmp_path, json.dumps(e.state())) == (0, "game_on_board")
    e.board.clock.start()
    try:
        assert run_check(tmp_path, json.dumps(e.state())) == (0, "clock_running")
    finally:
        e.board.clock.stop()
