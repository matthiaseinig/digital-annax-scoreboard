"""MpvPlayer: the command line it builds and how it talks to mpv, with a fake process and a fake IPC socket."""
import json
import subprocess

import pytest

from stadionuhr.sound.player import TONE, MpvPlayer, PlayerError


class FakeProc:
    def __init__(self):
        self.alive, self.killed, self.waited = True, False, 0

    def poll(self):
        return None if self.alive else 0

    def wait(self, timeout=None):
        self.waited += 1
        if self.alive and self.stay:
            raise subprocess.TimeoutExpired("mpv", timeout)
        self.alive = False

    stay = False

    def kill(self):
        self.killed, self.alive = True, False


class FakeSock:
    def __init__(self, proc, answers):
        self.sent, self.buf, self.proc, self.answers, self.closed = [], b"", proc, answers, False

    def sendall(self, data):
        msg = json.loads(data)
        self.sent.append(msg["command"])
        if msg["command"][0] == "quit":
            self.proc.alive = False
        data = self.answers.get(tuple(msg["command"][:2]), None)
        self.buf += b'{"event":"noise"}\n' + json.dumps({"error": "success", "data": data}).encode() + b"\n"

    def recv(self, n):
        out, self.buf = self.buf, b""
        return out

    def close(self):
        self.closed = True


@pytest.fixture
def mp():
    procs, socks, calls, by_path = [], [], [], {}
    answers = {("get_property", "time-pos"): 12.5, ("get_property", "duration"): 200.0}

    def popen(args, **kw):
        calls.append(args)
        procs.append(FakeProc())
        by_path[next(x for x in args if x.startswith("--input-ipc-server=")).split("=", 1)[1]] = procs[-1]
        return procs[-1]

    def connect(path):
        socks.append(FakeSock(by_path[path], answers))
        return socks[-1]

    t = [0.0]
    p = MpvPlayer("mpv", popen, connect, clock=lambda: t[0])
    p.t, p.procs, p.socks, p.calls = t, procs, socks, calls
    yield p
    p.close()


def start(p, vid="v1", source="/data/sounds/x.mp3", **kw):
    args = dict(start_ms=0, end_ms=None, loop=False, volume=0.5, device=None)
    args.update(kw)
    p.start(vid, source, **args)


def test_command_line_has_the_track_fields_and_no_shell(mp):
    start(mp, source="/data/sounds/a b.mp3", start_ms=2500, end_ms=9000, loop=True, volume=0.8, device="pipewire/alsa_output.usb-X")
    a = mp.calls[0]
    assert a[0] == "mpv" and "--no-video" in a and "--idle=no" in a and "--no-config" in a and "--no-ytdl" in a
    assert "--start=2.500" in a and "--end=9.000" in a and "--loop-file=inf" in a and "--volume=80" in a
    assert "--audio-device=pipewire/alsa_output.usb-X" in a
    assert a[-2:] == ["--", "/data/sounds/a b.mp3"]                     # a path can never be taken for an option
    assert any(x.startswith("--input-ipc-server=") and x.endswith("v1.sock") for x in a)


def test_defaults_leave_out_optional_flags(mp):
    start(mp)
    a = mp.calls[0]
    assert not any(x.startswith(("--start", "--end", "--audio-device", "--loop")) for x in a)


def test_test_tone_is_a_generated_sine_of_a_few_seconds(mp):
    start(mp, source=TONE)
    a = mp.calls[0]
    assert "--length=3" in a and a[-1].startswith("av://lavfi:sine=") and "--" not in a


def test_popen_failure_becomes_player_error(mp):
    def boom(*a, **k):
        raise FileNotFoundError("mpv")
    mp._popen = boom
    with pytest.raises(PlayerError):
        start(mp)


def test_poll_reads_position_over_ipc_at_most_every_100ms_and_reports_exit(mp):
    start(mp)
    pos = mp.poll("v1")
    assert (pos.pos_ms, pos.dur_ms, pos.ended) == (12500, 200000, False)
    n = len(mp.socks[0].sent)
    mp.poll("v1")
    assert len(mp.socks[0].sent) == n
    mp.t[0] += 0.2
    mp.poll("v1")
    assert len(mp.socks[0].sent) == n + 2
    mp.procs[0].alive = False
    assert mp.poll("v1").ended is True
    assert mp.poll("unknown").ended is True


def test_volume_and_pause_commands(mp):
    start(mp)
    mp.set_volume("v1", 0.25)
    mp.set_volume("v1", 7)
    mp.pause("v1", True)
    assert mp.socks[0].sent == [["set_property", "volume", 25.0], ["set_property", "volume", 100.0], ["set_property", "pause", True]]
    mp.set_volume("ghost", 0.5)       # unknown voice: ignored


def test_stop_quits_politely_then_kills_a_stuck_process_and_forgets_the_voice(mp):
    start(mp, "v1")
    start(mp, "v2")
    mp.procs[1].stay = True
    mp.stop("v1")
    assert mp.socks[0].sent[-1] == ["quit"] and not mp.procs[0].killed and mp.socks[0].closed
    # a process that ignores quit: IPC dead, wait times out, kill
    mp._voices["v2"]["ipc"].request = lambda *a: (_ for _ in ()).throw(OSError("gone"))
    mp.stop("v2")
    assert mp.procs[1].killed
    assert mp._voices == {}
    mp.stop("v1")                     # twice is fine


def test_close_stops_every_voice_and_removes_the_socket_dir(mp):
    start(mp, "v1")
    d = mp._dir
    mp.close()
    assert all(not p.alive for p in mp.procs) and mp._dir is None
    import os
    assert not os.path.exists(d)
