"""Test-wide guards."""
import os
import subprocess

import lock_order
import pytest

lock_order.install()


@pytest.fixture(autouse=True)
def team_lock_order():
    """Every test fails when a thread of the server asked for the team library, the board and the offers in another order than
    this one (#416, #431, lock_order.py): together with a team that is saved, the other order hangs the server."""
    lock_order.found.clear()
    yield lock_order.found
    assert not lock_order.found, "locks taken in the wrong order:\n" + "\n".join(lock_order.found[:5])


@pytest.fixture(autouse=True)
def systemctl_calls(monkeypatch):
    """No test ever runs the real ``systemctl`` from the test process: ``subprocess.Popen`` (so also ``run``,
    ``check_call`` ...) records a command whose program is ``systemctl`` or a path ending in ``/systemctl`` and runs
    ``true`` instead. Other commands run as usual.
    This covers the test process only, not a child process a test starts (those use fakes, see sound_fakes.py).
    The fixture returns the recorded calls."""
    calls: list = []
    real_popen = subprocess.Popen

    class GuardPopen(real_popen):
        def __init__(self, args, *a, **kw):
            if isinstance(args, (str, bytes, os.PathLike)):     # a lone program, or a shell command line
                argv = [os.fsdecode(args)]
            else:
                argv = [os.fsdecode(x) for x in args]
            if kw.get("shell"):                                  # any word of the command line (env prefixes, lists)
                argv = " ".join(argv).split()
                programs = [kw.get("executable")] + argv
            else:
                programs = [kw.get("executable"), argv[0] if argv else None]
            programs = [x for x in programs if x]
            if any(os.fsdecode(x) == "systemctl" or os.fsdecode(x).endswith("/systemctl") for x in programs):
                calls.append(tuple(argv))
                args, kw = ["true"], {k: v for k, v in kw.items() if k not in ("shell", "executable")}
            super().__init__(args, *a, **kw)

    monkeypatch.setattr(subprocess, "Popen", GuardPopen)
    return calls


@pytest.fixture(autouse=True)
def bt_silence_calls(monkeypatch):
    """The same fallback of a failed MUSIK STOPP mutes the phone's Bluetooth stream with pactl: never from a test either.
    Recorded here (not in systemctl_calls, whose exact lists other tests assert)."""
    calls: list = []
    monkeypatch.setattr("stadionuhr.sound.client.silence_bluetooth_streams", lambda: calls.append("silence_bluetooth_streams"))
    return calls


@pytest.fixture(autouse=True)
def wallclock_never_synced(monkeypatch):
    """The idle clock (docs/SPEC.md 4.8) depends on the host's time-sync state: create_app wires a real WallClock that
    reads /run/systemd/timesync/synchronized, so on a synced host (the Pi, Ubuntu) every test that expects the stopped
    0:00 or the 0:0 score would get the time of day instead. By default the host has no time source and is never
    synced. A test that needs the idle clock injects a fake WallClock (tests/test_idle_clock.py), which never reads
    these two functions."""
    monkeypatch.setattr("stadionuhr.wallclock.flag_synced", lambda now, flag=None: False)
    monkeypatch.setattr("stadionuhr.wallclock.flag_known", lambda flag=None: False)


@pytest.fixture(autouse=True)
def no_real_display(monkeypatch):
    """create_app builds a DisplayPower and switches the panel display on at start. On a Pi with wlopm that would reach
    the real screen: tests get a no-op display unless they pass their own (tests/test_display_power.py)."""
    class NoDisplay:
        def set(self, on):
            return {"supported": False, "ok": False, "on": on, "method": None}
    monkeypatch.setattr("stadionuhr.server.DisplayPower", NoDisplay)


@pytest.fixture(autouse=True)
def no_real_rotation(monkeypatch):
    """create_app builds a DisplayRotation and applies the saved rotation at start. On a Pi with wlr-randr that would turn
    the real screen: tests get a no-op unless they pass their own (tests/test_display_rotation.py)."""
    class NoRotation:
        calls: list = []             # what the app asked for, for tests that check it (a new class per test)

        def set(self, degrees):
            self.calls.append(degrees)
            return False
    monkeypatch.setattr("stadionuhr.server.DisplayRotation", NoRotation)


@pytest.fixture(autouse=True)
def no_github_api(monkeypatch):
    """No test reaches the GitHub releases API: the updater's default fetch answers "no network", so an updater
    without an injected fetch falls back to its (faked) git runner, exactly as before releases existed. The calls
    are recorded; a test that wants the API injects its own ``fetch`` (tests/test_selfupdate.py)."""
    from stadionuhr import selfupdate

    calls: list = []

    def blocked(url, headers, timeout):
        calls.append(url)
        return selfupdate.HttpResult(0, b"", "network blocked in tests")

    monkeypatch.setattr(selfupdate, "default_fetch", blocked)
    return calls
