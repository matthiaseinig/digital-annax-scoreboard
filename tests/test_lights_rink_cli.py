"""tools/daslight_rink_test.py against the loopback simulator: dry run by default, --press switches and switches back."""
import importlib.util
from pathlib import Path

import pytest

from stadionuhr.lights.sim import DaslightSimulator

SPEC = importlib.util.spec_from_file_location("rink_test", Path(__file__).parent.parent / "tools" / "daslight_rink_test.py")
rink = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rink)


@pytest.fixture
def sim():
    s = DaslightSimulator()
    yield s
    s.close()


def args(sim, *extra):
    return ["--host", "127.0.0.1", "--discovery-port", str(sim.discovery_port), "--tcp-port", str(sim.tcp_port),
            "--wait", "0.3", "--hold", "0", "--confirm", "0.1", *extra]


def test_lists_buttons_read_only(sim, capsys):
    assert rink.main(args(sim, "--button", "Torjubel")) == 0
    out = capsys.readouterr().out
    assert "name 'SIMULATOR'" in out and "show '20261010_erste_neu', 7 Touch buttons" in out
    assert '{"controls":[{"uuid":"c0ca0eb2-ecee-4e6d-88dc-92c62948e995","state":"on"}]}' in out
    assert "dry run: nothing sent" in out
    assert sim.updates == []


def test_press_confirms_and_switches_back(sim, capsys):
    assert rink.main(args(sim, "--button", "torjubel", "--press")) == 0
    out = capsys.readouterr().out
    assert "pressed on: confirmed" in out and "back off: confirmed" in out
    assert [u["controls"][0]["state"] for u in sim.updates] == ["on", "off"]
    assert sim.on_buttons() == []


def test_refuses_a_running_scene_and_reports_unconfirmed(sim, capsys):
    sim.set_state("83272091-073b-4384-9b4c-a1f22b395c17", True)
    assert rink.main(args(sim, "--button", "Intro", "--press")) == 4
    assert sim.updates == []
    sim.set_fault("ignore_presses")
    assert rink.main(args(sim, "--button", "Tor Links", "--press")) == 3
    assert "pressed on: unconfirmed" in capsys.readouterr().out


def test_unknown_button_and_nobody_home(sim):
    assert rink.main(args(sim, "--button", "Nebel")) == 2
    sim.set_fault("refuse")
    assert rink.main(args(sim)) == 2
