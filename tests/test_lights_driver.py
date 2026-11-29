"""TouchDriver against the loopback simulator: session, press then confirm by re-reading show.json, faults.

Loopback only (127.0.0.1, ephemeral ports); every simulator is closed by its fixture.
"""
import json
import socket
import time
from pathlib import Path

import pytest

from stadionuhr.lights import touch
from stadionuhr.lights.driver import (
    CONFIRMED,
    UNCONFIRMED,
    DriverError,
    TouchDriver,
    discover,
    valid_host,
)
from stadionuhr.lights.sim import DaslightSimulator, qt_json, sample_show

FIX = Path(__file__).parent / "fixtures" / "daslight"
TORJUBEL = "c0ca0eb2-ecee-4e6d-88dc-92c62948e995"
INTRO = "83272091-073b-4384-9b4c-a1f22b395c17"


@pytest.fixture
def sim():
    s = DaslightSimulator()
    yield s
    s.close()


def driver_for(s: DaslightSimulator, **kw) -> TouchDriver:
    kw.setdefault("timeout_s", 1.0)
    kw.setdefault("probe_wait_s", 0.5)
    kw.setdefault("read_timeout_s", 1.0)
    return TouchDriver("127.0.0.1", s.discovery_port, s.tcp_port, **kw)


def test_simulator_serves_the_captured_show_byte_for_byte():
    raw = (FIX / "show-erste-neu.json").read_bytes()
    assert qt_json(json.loads(raw)) == raw
    assert [b["label"] for b in touch.buttons(sample_show())] == [b["label"] for b in touch.buttons(json.loads(raw))]


def test_discover_finds_the_simulator(sim):
    found = discover(["127.0.0.1"], port=sim.discovery_port, wait_s=0.5)
    assert found == [{"ip": "127.0.0.1", "name": "SIMULATOR", "tcp_port": sim.tcp_port}]
    sim.set_fault("mute_udp")
    assert discover(["127.0.0.1"], port=sim.discovery_port, wait_s=0.3) == []


def test_connect_press_confirm_and_switch_back(sim):
    d = driver_for(sim)
    d.connect()
    assert d.connected and d.project == "20261010_erste_neu" and d.remote_name == "SIMULATOR"
    assert len(d.buttons()) == 7
    d.press(TORJUBEL, True)
    d.refresh()          # one TCP stream: the press is handled before the show.json request behind it
    assert sim.updates[-1] == {"controls": [{"uuid": TORJUBEL, "state": "on"}]}   # the show's string style
    assert d.resolve(0.0) == [(TORJUBEL, True, CONFIRMED)]
    assert sim.state(TORJUBEL) is True
    assert d.press_and_confirm(TORJUBEL, False, confirm_s=0.0) == CONFIRMED
    assert sim.state(TORJUBEL) is False
    d.close()


def test_ignored_press_stays_unconfirmed(sim):
    d = driver_for(sim)
    d.connect()
    sim.set_fault("ignore_presses")
    assert d.press_and_confirm(TORJUBEL, True, confirm_s=0.0) == UNCONFIRMED
    d.close()


def test_resolve_waits_for_the_confirm_delay(sim):
    t = [100.0]
    d = driver_for(sim, clock=lambda: t[0])
    d.connect()
    d.press(TORJUBEL, True)
    t[0] += 0.3
    d.refresh()
    assert d.resolve(0.8) == []
    t[0] += 0.6
    d.refresh()
    assert d.resolve(0.8) == [(TORJUBEL, True, CONFIRMED)]
    d.close()


def test_tcp_opens_only_after_a_probe():
    with DaslightSimulator() as s:
        raw = socket.create_connection(("127.0.0.1", s.tcp_port), timeout=1)
        raw.settimeout(1)
        assert raw.recv(10) == b""        # closed at once: nobody probed
        raw.close()
        d = driver_for(s)
        d.connect()                        # the driver probes first
        assert d.connected
        d.close()


def test_connect_without_reply_still_tries_tcp(sim):
    sim.set_fault("mute_udp")             # the probe arrives (listener opens), the reply is lost
    d = driver_for(sim)
    d.connect()
    assert d.connected and d.remote_name is None
    d.close()


def test_refused_and_stalled_and_dropped(sim):
    sim.set_fault("refuse")
    d = driver_for(sim)
    with pytest.raises(DriverError) as e:
        d.connect()
    assert e.value.code == "offline" and not d.connected
    sim.set_fault("refuse", False)
    d.connect()
    sim.set_fault("stall")
    t0 = time.monotonic()
    with pytest.raises(DriverError):
        d.refresh()
    assert time.monotonic() - t0 < 2.0 and not d.connected
    sim.set_fault("stall", False)
    d.connect()
    sim.drop_clients()
    with pytest.raises(DriverError):
        for _ in range(3):
            d.refresh()
            time.sleep(0.05)
    assert not d.connected
    d.connect()
    assert d.connected
    d.close()


def test_unknown_button(sim):
    d = driver_for(sim)
    d.connect()
    with pytest.raises(DriverError) as e:
        d.press("nope", True)
    assert e.value.code == "unknown_button"
    d.close()


def test_pushes_are_applied_when_daslight_sends_them():
    with DaslightSimulator(push=True) as s:
        d = driver_for(s)
        d.connect()
        s.set_state(INTRO, True)          # the operator on the phone
        deadline = time.monotonic() + 1
        while d.is_on(INTRO) is not True and time.monotonic() < deadline:
            d.drain()
            time.sleep(0.02)
        assert d.is_on(INTRO) is True and d.pushes >= 1
        d.close()


def test_valid_host():
    assert valid_host("192.168.1.20") and valid_host("10.0.0.5") and valid_host("127.0.0.1")
    assert not valid_host("127.0.0.1", allow_loopback=False)
    for bad in ("8.8.8.8", "255.255.255.255", "0.0.0.0", "224.0.0.1", "example.com", "192.168.1", ""):
        assert not valid_host(bad), bad
