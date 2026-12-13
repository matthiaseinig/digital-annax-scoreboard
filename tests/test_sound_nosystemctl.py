"""The default sound client that locks the sound must hit the recorder (tests/conftest.py), never the real systemctl. Since
issue #372 no HTTP route locks (410): the lock is the client's own call, the machinery the route used to reach."""
import subprocess
import time
from pathlib import Path

from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.sound.client import SoundClient
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def test_default_sound_client_mutes_bluetooth_through_the_recorder_not_pactl(tmp_path, systemctl_calls, bt_silence_calls):
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, "captures", data_dir=tmp_path)           # default SoundClient, process not started
    c = TestClient(app, client=("127.0.0.1", 5000))                   # no lifespan: no process, so nobody can mute the phone stream
    assert c.post("/api/sound/lock").status_code == 410               # issue #372: the route locks nothing any more
    sound = SoundClient(tmp_path)                                     # default arguments, never started
    assert sound.request("lock").json() == {"ok": True, "locked": True}
    deadline = time.monotonic() + 2
    while not bt_silence_calls and time.monotonic() < deadline:
        time.sleep(0.01)
    assert bt_silence_calls == ["silence_bluetooth_streams"] and systemctl_calls == []
    # and the guard on subprocess.run itself: a systemctl argv is recorded, never executed
    r = subprocess.run(["systemctl", "stop", "x.service"], check=False)
    assert r.returncode == 0 and systemctl_calls[-1] == ("systemctl", "stop", "x.service")
    subprocess.Popen(["/usr/bin/systemctl", "stop", "y.service"]).wait()
    assert systemctl_calls[-1] == ("/usr/bin/systemctl", "stop", "y.service")
    subprocess.Popen("/usr/bin/systemctl", shell=False).wait()               # a lone str
    assert systemctl_calls[-1] == ("/usr/bin/systemctl",)
    subprocess.Popen(Path("/usr/bin/systemctl")).wait()                      # a lone Path
    assert systemctl_calls[-1] == ("/usr/bin/systemctl",)
    subprocess.Popen(["x", "stop"], executable="/usr/bin/systemctl").wait()  # executable= overrides argv[0]
    assert systemctl_calls[-1] == ("x", "stop")
    assert subprocess.run(["echo", "hi"], capture_output=True, check=False).stdout == b"hi\n"   # other commands still run


def test_shell_command_lines_with_systemctl_anywhere_are_recorded(systemctl_calls):
    import subprocess
    subprocess.run(["systemctl stop c"], shell=True, check=True)
    subprocess.run("FOO=1 systemctl stop d", shell=True, check=True)
    assert len(systemctl_calls) == 2
