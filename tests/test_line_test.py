"""Line test for the scoreboard link (issue #185): reference telegrams on XP and XD, paused normal sending, refusals,
the ways a test ends (Stop, 5 minutes, page left, game on the board, shutdown) and a restart. Fake lines only: a recording
transport and a pty pair for SerialTransport; no real device."""
import importlib.util
import os
import pty
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stadionuhr import linetest, protocol
from stadionuhr.engine import Engine
from stadionuhr.linetest import FRAMES, XD_FRAMES, XD_REFERENCE_FRAME, XP_FRAME, LineTest
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import Transport

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ("127.0.0.1", 5555)
HORN_BYTES = (protocol.HORN, protocol.AUTO_HORN)


class RecLine(Transport):
    """A line that only records (bytes and the instant they were written)."""
    tx_enabled = True

    def __init__(self):
        super().__init__()
        self.sent: list[tuple[float, bytes]] = []
        self.fail = False

    def send(self, data):
        if self.fail:
            raise OSError("port gone")
        self.sent.append((time.monotonic(), data))

    @property
    def frames(self):
        return [f for _, f in self.sent]


def rig(**kw):
    xp, xd = RecLine(), RecLine()
    e = Engine(xp, Scoreboard(), auto_send=True, extra_lines={"xd": xd})
    e.line_test = LineTest(e, **kw)
    return e, xp, xd


def wait_for(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not cond():
        time.sleep(0.01)
    return cond()


def load_script():
    spec = importlib.util.spec_from_file_location("line_test_script", ROOT / "tools" / "line_test.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------ the telegrams
def test_xp_frame_is_what_the_encoder_makes_for_12_10_period_1():
    assert XP_FRAME.hex(" ") == "62 3f 31 32 3f 31 30 31 3f 3f 20 03"
    assert protocol.encode_score(12, 10, 1) == XP_FRAME
    d = protocol.decode(XP_FRAME)
    assert (d.fields["home"], d.fields["guest"], d.fields["period"]) == (12, 10, 1)


def test_xd_is_a_real_penalty_pair_from_our_encoder():
    home, guest = XD_FRAMES
    assert home == protocol.encode_penalties("home", "2", "") and guest == protocol.encode_penalties("guest", "", "")
    assert home.hex(" ") == "67 3f 3f 3f 3f 3f 32 3f 3f 3f 3f 03" and guest.hex(" ") == "68 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 03"
    d = protocol.decode(home).fields
    assert d["team"] == "home" and d["rows"] == ["2", ""] and d["ten_min"] == [False, False] and "error" not in d
    assert protocol.decode(guest).fields["rows"] == ["", ""]


def test_the_reference_xd_bytes_are_kept_only_for_comparison():
    assert XD_REFERENCE_FRAME.hex(" ") == "62 3f 3f 41 3f 31 30 31 3f 3f 20 03"
    assert "error" in protocol.decode(XD_REFERENCE_FRAME).fields
    assert XD_REFERENCE_FRAME not in FRAMES["xd"]


def test_no_horn_telegram_among_the_test_frames():
    for f in [f for fs in FRAMES.values() for f in fs]:
        assert not f.startswith(HORN_BYTES) and f.endswith(b"\x03") and f[:1] in (b"b", b"g", b"h")


def test_the_script_carries_the_same_two_telegrams():
    s = load_script()
    assert s.XP_FRAME == XP_FRAME and s.XD_FRAMES == XD_FRAMES and s.XD_REFERENCE_FRAME == XD_REFERENCE_FRAME
    assert s.PERIOD_S == linetest.PERIOD_S and s.OFFSET_S == linetest.OFFSET_S
    assert (linetest.PERIOD_S, linetest.OFFSET_S, linetest.MAX_S) == (2.0, 1.0, 300.0)


# ------------------------------------------------------------------ bytes and timing on both ports
def test_both_lines_xp_then_xd_half_a_period_later_every_period():
    e, xp, xd = rig(period_s=0.2, offset_s=0.1)
    e.line_test.start("both")
    assert wait_for(lambda: len(xp.sent) >= 3 and len(xd.sent) >= 3)
    e.line_test.stop()
    assert set(xp.frames) == {XP_FRAME} and set(xd.frames) == set(XD_FRAMES)
    gaps = [b[0] - a[0] for a, b in zip(xp.sent, xp.sent[1:])]
    assert all(0.17 < g < 0.35 for g in gaps), gaps
    for (tp, _), (td, _) in zip(xp.sent, xd.sent[::2]):   # the g of each pair
        assert 0.07 < td - tp < 0.2, (tp, td)                         # XP first, XD about offset_s later


@pytest.mark.parametrize("which,quiet", [("xp", "xd"), ("xd", "xp")])
def test_one_line_only(which, quiet):
    e, xp, xd = rig(period_s=0.1, offset_s=0.05)
    lines = {"xp": xp, "xd": xd}
    e.line_test.start(which)
    assert wait_for(lambda: len(lines[which].sent) >= 3)
    e.line_test.stop()
    assert lines[quiet].sent == [] and set(lines[which].frames) == set(FRAMES[which])


def test_status_counts_what_was_sent():
    e, xp, xd = rig(period_s=0.1, offset_s=0.05)
    e.line_test.start("both")
    assert wait_for(lambda: len(xd.sent) >= 5)
    st = e.line_test.status()
    e.line_test.stop()
    assert st["running"] and st["line"] == "both" and st["sent"]["xp"] >= 2 and st["sent"]["xd"] >= 2
    assert e.line_test.status()["running"] is False and e.line_test.status()["last_stop"] == "stopped"


# ------------------------------------------------------------------ normal sending pauses and resumes
def test_normal_sending_pauses_during_the_test_and_resumes_after_stop():
    e, xp, xd = rig(period_s=0.1, offset_s=0.05)
    e.step()
    time.sleep(0.2)
    normal = len(xp.sent)
    assert normal > 0                                                  # the board is driven normally
    e.line_test.start("both")
    xp.sent.clear(); xd.sent.clear()
    for _ in range(5):
        e.step(); time.sleep(0.05)
    assert wait_for(lambda: len(xp.sent) >= 2)
    e.line_test.stop()
    assert set(xp.frames) == {XP_FRAME} and set(xd.frames) <= set(XD_FRAMES)   # only test telegrams, no time, no penalties
    xp.sent.clear(); xd.sent.clear()
    e.step()
    assert wait_for(lambda: len(xp.sent) > 0)                          # resumes, with a full refresh
    assert any(f[:1] == b"a" for f in xp.frames) and any(f[:1] == b"b" for f in xp.frames)   # time and score again
    assert XP_FRAME not in xp.frames                                   # the 12 : 10 of the test is gone


def test_queued_frames_and_explicit_sends_do_not_reach_the_line_during_the_test():
    e, xp, xd = rig(period_s=5.0, offset_s=1.0)
    e.line_test.start("xp")
    assert wait_for(lambda: len(xp.sent) == 1)                         # the first telegram goes at once
    with pytest.raises(PermissionError):
        e.send(protocol.encode_score(3, 4, 1))
    job = e._tx["xp"].submit([protocol.encode_score(3, 4, 1)])         # even straight into the queue: the gate holds it
    assert job["done"].wait(1.0)
    e.line_test.stop()
    assert xp.frames == [XP_FRAME]


def test_horn_never_goes_out_during_the_test():
    e, xp, xd = rig(period_s=0.1, offset_s=0.05)
    e.line_test.start("both")
    e.horn_hold("h1")
    with e.board.lock:
        e.board.horn("long", "manual")
    for _ in range(6):
        e.step(); time.sleep(0.05)
    e.line_test.stop()
    assert xp.frames and all(f in (XP_FRAME, *XD_FRAMES) for f in xp.frames + xd.frames)
    assert not any(f.startswith(HORN_BYTES) for f in xp.frames + xd.frames)


# ------------------------------------------------------------------ refusals
def test_refused_while_a_game_is_on_the_board():
    e, xp, xd = rig()
    e.board.home.score = 1
    e.board.touch()
    with pytest.raises(linetest.LineTestRefused) as r:
        e.line_test.start("xp")
    assert r.value.code == "game_on_board" and not e.line_test_on and xp.sent == []


def test_refused_while_the_clock_runs():
    e, xp, xd = rig()
    e.board.set_clock_display(300)
    e.board.start_clock()
    with pytest.raises(linetest.LineTestRefused) as r:
        e.line_test.start("xp")
    assert r.value.code == "clock_running" and not e.line_test_on


def test_other_refusals():
    e, xp, xd = rig()
    for bad, code in (("zz", "bad_line"), ("", "bad_line")):
        with pytest.raises(linetest.LineTestRefused) as r:
            e.line_test.start(bad)
        assert r.value.code == code and r.value.status == 400
    e.board_mute = True
    with pytest.raises(linetest.LineTestRefused) as r:
        e.line_test.start("xp")
    assert r.value.code == "board_muted" and r.value.status == 409
    e.board_mute = False
    xd.tx_enabled = False
    with pytest.raises(linetest.LineTestRefused) as r:
        e.line_test.start("both")
    assert r.value.code == "tx_off"
    xd.tx_enabled = True
    e.line_test.start("xp")
    with pytest.raises(linetest.LineTestRefused) as r:
        e.line_test.start("xp")
    assert r.value.code == "running"
    e.line_test.stop()
    assert not e.line_test_on


def test_no_xd_line_refuses_xd_and_both():
    e = Engine(RecLine(), Scoreboard(), auto_send=True)
    for w in ("xd", "both"):
        with pytest.raises(linetest.LineTestRefused) as r:
            e.line_test.start(w)
        assert r.value.code == "no_line"


# ------------------------------------------------------------------ the ways a test ends
def test_ends_after_the_maximum_time_and_normal_sending_resumes():
    e, xp, xd = rig(period_s=0.1, offset_s=0.05, max_s=0.45)
    e.line_test.start("xp")
    assert wait_for(lambda: not e.line_test.active)
    assert e.line_test.last_stop == "timeout" and not e.line_test_on and e._refresh
    n = len(xp.sent)
    time.sleep(0.3)
    assert len(xp.sent) == n                                           # nothing more after the end


def test_ends_when_the_page_stops_asking():
    e, xp, xd = rig(period_s=0.05, offset_s=0.02, idle_s=0.3)
    e.line_test.start("xp")
    for _ in range(6):                                                 # a page that keeps asking keeps it alive
        time.sleep(0.1)
        e.line_test.touch()
    assert e.line_test.active
    assert wait_for(lambda: not e.line_test.active)
    assert e.line_test.last_stop == "page_left" and not e.line_test_on


def test_ends_when_a_game_appears_on_the_board():
    e, xp, xd = rig(period_s=0.05, offset_s=0.02)
    e.line_test.start("xp")
    assert wait_for(lambda: len(xp.sent) >= 1)
    e.board.home.score = 2
    e.board.touch()
    assert wait_for(lambda: not e.line_test.active)
    assert e.line_test.last_stop == "game" and not e.line_test_on


def test_a_dead_port_ends_the_test_with_an_error():
    e, xp, xd = rig(period_s=0.05, offset_s=0.02)
    xp.fail = True
    e.line_test.start("xp")
    assert wait_for(lambda: not e.line_test.active)
    assert e.line_test.last_stop == "error" and "xp" in e.line_test.error and not e.line_test_on


def test_stop_returns_only_after_nothing_more_is_written():
    e, xp, xd = rig(period_s=0.02, offset_s=0.01)
    e.line_test.start("both")
    assert wait_for(lambda: len(xp.sent) >= 3)
    e.line_test.stop()
    n = (len(xp.sent), len(xd.sent))
    time.sleep(0.15)
    assert (len(xp.sent), len(xd.sent)) == n


def test_engine_close_ends_the_test():
    e, xp, xd = rig(period_s=0.05, offset_s=0.02)
    e.line_test.start("both")
    e.close()
    assert not e.line_test.active and not e.line_test_on


def test_a_restart_never_starts_paused():
    e, xp, xd = rig(period_s=0.05, offset_s=0.02)
    e.line_test.start("both")                                          # the old process dies with the test running
    e2, xp2, xd2 = rig()                                               # the new process
    assert e2.line_test_on is False and e2.line_test.active is False
    e2.step()
    assert wait_for(lambda: len(xp2.sent) > 0) and XP_FRAME not in xp2.frames
    e.line_test.stop()


# ------------------------------------------------------------------ the API
@pytest.fixture
def api(tmp_path):
    e, xp, xd = rig(period_s=0.1, offset_s=0.05)
    app = create_app(e, "captures", data_dir=tmp_path / "data")

    def client(host=LOCAL):
        return TestClient(app, client=host)
    yield client, e, xp, xd
    e.line_test.stop()


def admin(c):
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    return c


def test_api_roles_and_origin(api):
    client, e, xp, xd = api
    viewer = client(("192.168.9.9", 1))
    for m, p in (("get", "/api/system/line-test"), ("post", "/api/system/line-test/start"),
                 ("post", "/api/system/line-test/stop")):
        assert getattr(viewer, m)(p).status_code == 401, p
        assert getattr(client(), m)(p).status_code == 401, p            # an operator is not enough
    c = admin(client())
    r = c.post("/api/system/line-test/start", json={"line": "xp"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and not e.line_test_on
    r = c.post("/api/system/line-test/stop", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_api_start_status_stop(api):
    client, e, xp, xd = api
    c = admin(client())
    st = c.get("/api/system/line-test").json()
    assert st["running"] is False and st["blocked"] is None and st["lines"] == ["xd", "xp"] and st["max_s"] == 300.0
    r = c.post("/api/system/line-test/start", json={"line": "both"})
    assert r.status_code == 200 and r.json()["running"] is True and e.line_test_on
    assert c.get("/api/system/line-test").json()["line"] == "both"
    assert c.get("/api/state").json()["link"]["line_test"] is True
    r = c.post("/api/system/line-test/start", json={"line": "xp"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "running"
    r = c.post("/api/system/line-test/stop")
    assert r.status_code == 200 and r.json()["running"] is False and r.json()["last_stop"] == "stopped"
    assert not e.line_test_on and c.get("/api/state").json()["link"]["line_test"] is False


def test_api_refusals_carry_a_code_and_a_german_message(api):
    client, e, xp, xd = api
    c = admin(client())
    r = c.post("/api/system/line-test/start", json={"line": "nope"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "bad_line"
    e.board.home.score = 1
    e.board.touch()
    assert c.get("/api/system/line-test").json()["blocked"] == "game_on_board"
    r = c.post("/api/system/line-test/start", json={"line": "xp"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "game_on_board"
    assert "Spiel" in r.json()["detail"]["message"] and xp.sent == [] and not e.line_test_on


def test_status_poll_keeps_the_test_alive(api):
    client, e, xp, xd = api
    e.line_test.idle_s = 0.4
    c = admin(client())
    c.post("/api/system/line-test/start", json={"line": "xp"})
    for _ in range(8):
        time.sleep(0.1)
        assert c.get("/api/system/line-test").json()["running"] is True
    assert wait_for(lambda: not e.line_test.active) and e.line_test.last_stop == "page_left"


# ------------------------------------------------------------------ real serial transport on a pty pair
def test_bytes_on_a_serial_port_through_a_pty_pair():
    from stadionuhr.transport import SerialTransport
    ps = [Pty(), Pty()]
    ts = [SerialTransport(p.tty, tx_enabled=True) for p in ps]
    try:
        e = Engine(ts[0], Scoreboard(), auto_send=True, extra_lines={"xd": ts[1]})
        e.line_test = LineTest(e, period_s=0.1, offset_s=0.05)
        e.line_test.start("both")
        time.sleep(0.45)
        e.line_test.stop()
        xp, xd = ps[0].data(), ps[1].data()
        assert xp and xp == XP_FRAME * (len(xp) // len(XP_FRAME))
        pair = b"".join(XD_FRAMES)
        assert xd and xd == pair * (len(xd) // len(pair))
    finally:
        for t in ts:
            t.stop()
        _close(ps)


# ------------------------------------------------------------------ tools/line_test.py
class _Run:
    def __init__(self, rc, out="inactive\n"):
        self.rc, self.out, self.calls = rc, out, []

    def __call__(self, args, **kw):
        self.calls.append(args)
        return type("R", (), {"returncode": self.rc, "stdout": self.out})()


class Pty:
    """A pty pair whose master side is read by a thread (tcdrain on a pty blocks until the master is read)."""

    def __init__(self):
        self.master, self.slave = pty.openpty()
        self.tty = os.ttyname(self.slave)
        self.buf = bytearray()
        self._run = True
        self._t = threading.Thread(target=self._read, daemon=True)
        self._t.start()

    def _read(self):
        import select
        while self._run:
            if select.select([self.master], [], [], 0.05)[0]:
                try:
                    self.buf += os.read(self.master, 4096)
                except OSError:
                    return

    def data(self):
        time.sleep(0.1)
        return bytes(self.buf)

    def close(self):
        self._run = False
        self._t.join(1)
        os.close(self.master)
        os.close(self.slave)


def _ptys(n):
    ps = [Pty() for _ in range(n)]
    return ps, [p.tty for p in ps]


def _drain(p):
    return p.data()


def _close(ps):
    for p in ps:
        p.close()


def test_script_header_credits_the_reference_script():
    head = (ROOT / "tools" / "line_test.py").read_text().split('"""')[1]
    assert "Based on a test script by Christian Fischbach (fishbach)" in head


def test_script_refuses_while_the_service_runs_and_names_the_stop_command(capsys):
    s = load_script()
    run = _Run(0, "active\n")
    import io
    e = io.StringIO()
    assert s.main(["--xp-port", "/nonexistent/xp", "--xd-port", "/nonexistent/xd"], run=run, err=e) == 3
    assert "sudo systemctl stop stadionuhr" in e.getvalue()
    assert run.calls == [["systemctl", "show", "-p", "ActiveState", "--value", "stadionuhr"]]


def test_script_both_lines_sends_the_telegrams_and_prints_each_send():
    import io
    s = load_script()
    pairs, (xp_tty, xd_tty) = _ptys(2)
    try:
        out = io.StringIO()
        rc = s.main(["--xp-port", xp_tty, "--xd-port", xd_tty, "--period", "0.1", "--offset", "0.05", "--count", "3"],
                    run=_Run(3), out=out)
        assert rc == 0
        xp, xd = _drain(pairs[0]), _drain(pairs[1])
        assert xp == XP_FRAME * 3 and xd == b"".join(XD_FRAMES) * 3
        text = out.getvalue()
        assert text.count(" XP 62 3f 31 32 3f 31 30 31 3f 3f 20 03") == 3
        assert text.count(" XD 67 3f 3f 3f 3f 3f 32 3f 3f 3f 3f 03") == 3 and text.count(" XD 68 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 03") == 3
        assert "systemctl start stadionuhr" in text
    finally:
        _close(pairs)


@pytest.mark.parametrize("flag,want,quiet", [("--xp-only", XP_FRAME, 1), ("--xd-only", b"".join(XD_FRAMES), 0)])
def test_script_one_line_only(flag, want, quiet):
    import io
    s = load_script()
    pairs, (xp_tty, xd_tty) = _ptys(2)
    try:
        rc = s.main([flag, "--xp-port", xp_tty, "--xd-port", xd_tty, "--period", "0.05", "--count", "2"],
                    run=_Run(3), out=io.StringIO())
        assert rc == 0
        got = [_drain(pairs[0]), _drain(pairs[1])]
        assert got[1 - quiet] == want * 2 and got[quiet] == b""
    finally:
        _close(pairs)


def test_script_reference_option_sends_the_original_xd_bytes():
    import io
    s = load_script()
    pairs, (xp_tty, xd_tty) = _ptys(2)
    try:
        rc = s.main(["--xd-only", "--reference", "--xd-port", xd_tty, "--period", "0.05", "--count", "2"],
                    run=_Run(3), out=io.StringIO())
        assert rc == 0 and _drain(pairs[1]) == XD_REFERENCE_FRAME * 2
    finally:
        _close(pairs)


def test_script_cannot_open_a_missing_port(tmp_path):
    import io
    s = load_script()
    e = io.StringIO()
    assert s.main(["--xp-only", "--xp-port", str(tmp_path / "nope")], run=_Run(3), err=e) == 2
    assert "cannot open" in e.getvalue()


def test_script_both_flags_at_once_is_a_usage_error():
    s = load_script()
    with pytest.raises(SystemExit) as r:
        s.parse(["--xp-only", "--xd-only"])
    assert r.value.code == 2


def test_script_service_check_without_systemctl_is_not_active(monkeypatch):
    s = load_script()
    monkeypatch.setattr(s.shutil, "which", lambda _: None)
    assert s.service_active() is False
    assert s.service_active(_Run(3, "")) is False and s.service_active(_Run(0, "inactive\n")) is False
    for state in ("active", "activating", "reloading", "deactivating"):
        assert s.service_active(_Run(0, state + "\n")) is True, state       # an activating unit counts as running
    assert s.service_active(_Run(0, "failed\n")) is False


def test_script_refuses_a_port_another_process_holds(tmp_path):
    import io
    s = load_script()
    port = tmp_path / "ttyFAKE"
    port.write_text("")
    proc = tmp_path / "proc"
    (proc / "4242" / "fd").mkdir(parents=True)
    (proc / "4242" / "comm").write_text("minicom\n")
    os.symlink(port, proc / "4242" / "fd" / "5")
    (proc / "4343" / "fd").mkdir(parents=True)
    os.symlink(tmp_path / "other", proc / "4343" / "fd" / "3")
    assert s.port_holders(str(port), proc=str(proc)) == [(4242, "minicom")]
    assert s.port_holders(str(tmp_path / "free"), proc=str(proc)) == []
    assert s.port_holders(str(port), proc=str(tmp_path / "no-proc")) == []          # no /proc (macOS): nothing found
    # main() scans the real /proc path: point it at the fake one
    real = s.port_holders
    s.port_holders = lambda p: real(p, proc=str(proc))
    e = io.StringIO()
    assert s.main(["--xp-only", "--xp-port", str(port)], run=_Run(3), err=e) == 3
    assert "minicom (pid 4242)" in e.getvalue() and "sudo systemctl stop stadionuhr" in e.getvalue()


def test_script_ctrl_c_never_leaves_half_a_pair():
    import io
    import signal
    s = load_script()
    ps, (xp_tty, xd_tty) = _ptys(2)
    try:
        timer = threading.Timer(0.07, lambda: os.kill(os.getpid(), signal.SIGINT))   # lands inside the first XD pair
        before = signal.getsignal(signal.SIGINT)
        timer.start()
        out = io.StringIO()
        rc = s.main(["--xd-only", "--xd-port", xd_tty, "--period", "0.1"], run=_Run(3), out=out)
        timer.join()
        got = _drain(ps[1])
        pair = b"".join(XD_FRAMES)
        assert rc == 0 and got and len(got) % len(pair) == 0 and got == pair * (len(got) // len(pair))
        assert signal.getsignal(signal.SIGINT) is before and "Stopped." in out.getvalue()
    finally:
        _close(ps)


# ------------------------------------------------------------------ review fixes
def test_a_game_action_ends_the_test_synchronously_and_the_horn_reaches_the_line(api):
    client, e, xp, xd = api
    e.line_test.max_s = 300
    c = admin(client())
    c.post("/api/system/line-test/start", json={"line": "both"})
    assert e.line_test_on
    r = c.post("/api/horn", json={"pattern": "short"})
    assert r.status_code == 200, r.text
    assert not e.line_test_on and not e.line_test.active and e.line_test.last_stop == "game"   # before the horn is applied
    xp.sent.clear()
    for _ in range(4):
        e.step()
        time.sleep(0.05)
    assert wait_for(lambda: any(f.startswith(HORN_BYTES[0]) for f in xp.frames))              # the horn arrives within a send cycle
    assert XP_FRAME not in xp.frames


def _running(client, e):
    c = admin(client())
    e.line_test.stop()
    assert c.post("/api/system/line-test/start", json={"line": "xp"}).status_code == 200 and e.line_test.active
    return c


def test_a_request_that_is_not_a_board_action_leaves_the_test_running(api):
    client, e, xp, xd = api
    c = _running(client, e)
    assert c.post("/api/config", json={"language": "en"}).status_code == 200
    assert e.line_test.active


def test_refused_or_unmatched_requests_never_end_the_test(api):
    from stadionuhr.auth import OP_COOKIE
    client, e, xp, xd = api
    c = _running(client, e)
    trainer_client = client(("192.168.1.60", 4000))
    r = c.post("/api/trainer/pairing")                                  # an operator pairs a trainer phone
    assert r.status_code == 200
    assert trainer_client.get(f"/t/{r.json()['url'].rsplit('/t/', 1)[1]}", follow_redirects=False).status_code == 303
    unpaired = client(("192.168.9.9", 1))
    forged = client(("192.168.9.8", 1))
    forged.cookies.set(OP_COOKIE, "x" * 43)
    cases = [("viewer", unpaired, "/api/horn", 401), ("forged cookie", forged, "/api/horn", 401),
             ("bad token", client(("192.168.9.7", 1)), "/api/horn", 401), ("trainer", trainer_client, "/api/horn", 403),
             ("operator, unmatched path", client(), "/api/no-such-route", 404)]
    for name, who, path, want in cases:
        headers = {"Authorization": "Bearer su_" + "z" * 30} if name == "bad token" else {}
        r = who.post(path, json={"pattern": "short"}, headers=headers)
        assert r.status_code == want, (name, r.status_code)
        assert e.line_test.active and e.line_test_on, name


def test_an_operator_an_admin_session_and_an_admin_token_end_the_test(api):
    client, e, xp, xd = api
    c = _running(client, e)
    tok = c.post("/api/admin/tokens", json={"name": "laptop"}).json()["token"]
    for name, who, headers in (("operator", client(), {}), ("admin session", c, {}),
                               ("admin token", client(("192.168.9.5", 1)), {"Authorization": f"Bearer {tok}"})):
        _running(client, e) if not e.line_test.active else None
        assert e.line_test.active, name
        r = who.post("/api/horn", json={"pattern": "short"}, headers=headers)
        assert r.status_code == 200, (name, r.text)
        assert not e.line_test.active and not e.line_test_on and e.line_test.last_stop == "game", name


def test_god_mode_play_and_rhythm_play_end_the_test_and_no_horn_step_is_held_back(api):
    from stadionuhr import godmode
    client, e, xp, xd = api
    sid = next(iter(godmode.SAMPLES))
    c = _running(client, e)
    xp.sent.clear()
    assert c.post("/api/god/play", json={"template_id": "all8"}).status_code == 200
    assert not e.line_test.active and not e.line_test_on and e.line_test.last_stop == "game"
    assert c.post("/api/god/rhythm/play", json={"rhythm_id": sid}).status_code == 200
    end = time.monotonic() + 3
    while time.monotonic() < end and not any(f[:1] in (b"e", b"f") for f in xp.frames):
        e.step()
        time.sleep(0.02)
    assert any(f[:1] in (b"e", b"f") for f in xp.frames)                  # the horn steps go out now, not after the test
    assert XP_FRAME not in xp.frames[-3:]
    c.post("/api/god/stop")


def test_trainer_disco_and_training_are_refused_during_a_test_with_a_clear_message(api):
    client, e, xp, xd = api
    c = _running(client, e)
    phone = client(("192.168.1.60", 4000))
    r = c.post("/api/trainer/pairing")
    assert phone.get(f"/t/{r.json()['url'].rsplit('/t/', 1)[1]}", follow_redirects=False).status_code == 303
    for path, body in (("/api/disco", {"active": True, "kind": "training"}), ("/api/trainer/training", None)):
        r = phone.post(path, json=body) if body else phone.post(path)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "trainer_busy", (path, r.text)
        assert "Leitungstest" in r.json()["detail"]["message"] and e.line_test.active


def test_eisplan_adopt_ends_the_test_and_eisdisco_or_god_count_as_board_use():
    assert linetest.ends_test("POST", "/api/eisplan/adopt") and not linetest.ends_test("POST", "/api/eisplan/refresh")
    assert not linetest.ends_test("GET", "/api/clock") and linetest.ends_test("POST", "/api/clock/start")
    e, xp, xd = rig(period_s=0.05, offset_s=0.02)
    e.line_test.start("xp")
    e.disco = True                                                        # Eisdisco or Freier Lauf
    assert wait_for(lambda: not e.line_test.active) and e.line_test.last_stop == "game"


def test_sigint_stays_pending_while_a_pair_goes_out():
    import signal
    s = load_script()
    hits = []
    old = signal.signal(signal.SIGINT, lambda *_: hits.append(1))
    try:
        with s.sigint_blocked():
            signal.pthread_kill(threading.get_ident(), signal.SIGINT)   # at this thread, as Ctrl+C reaches the script's only one
            time.sleep(0.05)
            assert hits == []                                              # not delivered inside the pair
        time.sleep(0.05)
        assert hits == [1]                                                 # delivered right after it
    finally:
        signal.signal(signal.SIGINT, old)


def test_the_dependency_hops_to_a_thread_only_while_a_test_runs():
    src = (ROOT / "stadionuhr" / "server.py").read_text("utf-8")
    assert "async def end_line_test" in src and "if engine.line_test.active and ends_test(" in src
    assert "before=end_line_test" in src


def test_a_held_horn_over_the_websocket_ends_the_test(api):
    client, e, xp, xd = api
    c = admin(client())
    c.post("/api/system/line-test/start", json={"line": "xp"})
    with c.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_text('{"type": "horn_hold", "id": "h1", "on": true}')
        assert wait_for(lambda: not e.line_test.active)
    assert e.line_test.last_stop == "game"


def test_a_thread_that_cannot_start_leaves_no_pause(monkeypatch):
    e, xp, xd = rig()
    monkeypatch.setattr(threading.Thread, "start", lambda self: (_ for _ in ()).throw(RuntimeError("can't start new thread")))
    with pytest.raises(linetest.LineTestRefused) as r:
        e.line_test.start("xp")
    assert r.value.code == "error" and not e.line_test_on and not e.line_test.active
    e.line_test.stop()                                                  # never raises


def test_stop_never_raises(monkeypatch):
    e, xp, xd = rig()
    monkeypatch.setattr(e.line_test, "_lock", None)                     # any failure inside
    assert e.line_test.stop()["running"] is False and e.line_test_on is False


def test_an_unexpected_exception_is_an_error_not_a_normal_stop(monkeypatch):
    e, xp, xd = rig(period_s=0.05, offset_s=0.02)
    monkeypatch.setattr(e.line_test, "_watch", lambda: 1 / 0)
    e.line_test.start("xp")
    assert wait_for(lambda: not e.line_test.active)
    assert e.line_test.last_stop == "error" and "ZeroDivisionError" in e.line_test.error and not e.line_test_on


def test_tx_off_during_the_test_ends_it_with_its_own_reason():
    e, xp, xd = rig(period_s=0.05, offset_s=0.02)
    e.line_test.start("both")
    assert wait_for(lambda: len(xp.sent) >= 1)
    xd.tx_enabled = False
    assert wait_for(lambda: not e.line_test.active)
    assert e.line_test.last_stop == "tx_off" and not e.line_test_on


def test_the_card_polls_while_visible_and_only_the_starter_stops_on_leaving():
    src = (ROOT / "stadionuhr" / "web" / "panel" / "admin-linetest.js").read_text("utf-8")
    assert "visibilitychange" in src and "setInterval(refresh, POLL_MS)" in src       # a second admin sees the test
    assert "if (mine && running()) fetch(" in src                                      # and does not stop it on leaving


# ------------------------------------------------------------------ panel texts
def test_panel_texts_in_both_languages_without_dashes():
    import json
    import re
    web = ROOT / "stadionuhr" / "web"
    de = json.loads((web / "i18n" / "de.json").read_text("utf-8"))
    en = json.loads((web / "i18n" / "en.json").read_text("utf-8"))
    assert set(de) == set(en)
    src = (web / "panel" / "admin-linetest.js").read_text("utf-8")
    static = set(re.findall(r"\bt\('(linetest\.[a-zA-Z0-9_.]+)'\)", src))
    dynamic = ({f"linetest.choice.{c}" for c in ("xp", "xd", "both")} | {f"linetest.garbage.{n}" for n in (1, 2, 3)}
               | {f"linetest.expect.{c}" for c in ("xp", "xd")}
               | {f"linetest.err.{c}" for c in linetest.TEXT} | {"linetest.err.session"}
               | {f"linetest.ended.{c}" for c in ("page_left", "timeout", "game", "error", "board_muted", "shutdown", "tx_off")})
    for k in static | dynamic:
        assert k in de and k in en, k
    for k in [k for k in de if k.startswith("linetest.")]:
        assert not any(d in de[k] or d in en[k] for d in ("\u2014", "\u2013")), k
    assert "DN" in de["linetest.garbage.2"] and "J1" in en["linetest.garbage.2"]
    assert "4 = DP" in de["linetest.garbage.3"] and "5 = DN" in en["linetest.garbage.3"]
    assert "lineTestCard" in (web / "panel" / "admin.js").read_text("utf-8")
