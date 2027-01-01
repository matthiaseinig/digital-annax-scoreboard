"""#583: a browser check that leaves a pipe of its server unread hangs once the pipe is full (tests/drain_pipes.mjs)."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = """
import {spawn} from 'node:child_process';
import {drainPipes} from %r;
// more than any pipe buffer holds, written blocking: the child ends only when somebody reads
const CHILD = "const fs = require('fs'); for (const fd of [1, 2]) fs.writeFileSync(fd, 'x'.repeat(1 << 20));";
const child = drainPipes(spawn(process.execPath, ['-e', CHILD], {stdio: ['ignore', 'pipe', 'pipe']}));
const timer = setTimeout(() => { child.kill('SIGKILL'); process.exit(1); }, 15000);
child.on('exit', code => { clearTimeout(timer); process.exit(code); });
"""


def test_583_ac1_a_drained_server_never_blocks_on_its_output():
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    helper = (Path(__file__).parent / "drain_pipes.mjs").as_uri()
    r = subprocess.run(["node", "--input-type=module", "-e", SCRIPT % helper], capture_output=True, text=True, check=False, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr
