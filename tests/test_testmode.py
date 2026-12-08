"""Test mode (issue #223): while it is on, nothing automatic reaches the board, and the only serial writes are the explicit
sends of /api/test/send. Recording fake lines only (they note the baud and parity of every write) and a pty pair for
SerialTransport; no real device, no network."""
import json
import os
import pty
import threading
import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from stadionuhr import protocol, testmode
from stadionuhr.api_lab import create_lab_router
from stadionuhr.engine import Engine
from stadionuhr.linetest import XD_FRAMES, XP_FRAME
from stadionuhr.remote.commands import Dispatcher
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import Transport
from stadionuhr.wallclock import WallClock

LOCAL = ("127.0.0.1", 5555)
REMOTE = ("192.168.1.50", 1234)
MSG = "Testmodus aktiv: senden nur auf der Testseite"


class RecLine(Transport):
    """A line that records every write with the serial settings it was written with."""
    tx_enabled = True

    def __init__(self):
        super().__init__()
        self.sent: list[tuple[bytes, int, str]] = []
        self.fail = False

    def send(self, data):
        if self.fail:
            raise OSError("port gone")
        self.sent.append((data, self.baud, self.parity))

    @property
    def frames(self):
        return [d for d, _, _ in self.sent]


def synced_wallclock():
    """A synchronised clock: the idle clock would put the time of day on the board at once."""
    return WallClock(now=lambda: datetime(2026, 12, 8, 18, 45, tzinfo=timezone.utc), synced=lambda: True, ttl=0)


def wait_for(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not cond():
        time.sleep(0.01)
    return cond()


def write_config(data_dir, test_mode):
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "config.json").write_text(json.dumps({"test_mode": test_mode}), "utf-8")


class Rig:
    def __init__(self, tmp_path, persisted=None, lab=True, sound=None):
        self.data = tmp_path / "data"
        if persisted is not None:
            write_config(self.data, persisted)
        self.xp, self.xd = RecLine(), RecLine()
        self.engine = Engine(self.xp, Scoreboard(), auto_send=True, extra_lines={"xd": self.xd},
                             wallclock=synced_wallclock())
        routers = [lambda e, c, a: create_lab_router(e, self.data, a.require_admin)] if lab else []
        self.app = create_app(self.engine, tmp_path / "captures", data_dir=self.data, extra_routers=routers,
                              **({"sound": sound} if sound is not None else {}))
        self.tm = self.engine.test_mode

    def client(self, host=LOCAL):
        return TestClient(self.app, client=host)

    def admin(self, c=None):
        c = c or self.client()
        assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        return c

    def nothing_sent(self):
        return self.xp.sent == [] and self.xd.sent == []

    def config(self):
        return json.loads((self.data / "config.json").read_text("utf-8"))


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    r.tm.stop()


def enter(c):
    r = c.post("/api/test/enter", json={})
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ boot
def test_boot_with_persisted_test_mode_writes_nothing_even_with_the_idle_clock(tmp_path):
    rig = Rig(tmp_path, persisted={"active": True, "line": "XD", "baud": 4800, "parity": "E"})
    with rig.client() as c:                                  # the lifespan runs: lines open, the engine loop steps
        time.sleep(0.6)
        assert rig.nothing_sent(), (rig.xp.sent, rig.xd.sent)
        assert c.get("/api/state").json()["test_mode"] == {"active": True}
        st = rig.admin(c).get("/api/test").json()
        assert (st["active"], st["line"], st["baud"], st["parity"]) == (True, "XD", 4800, "E")
        assert (rig.xd.baud, rig.xd.parity) == (4800, "E") and (rig.xp.baud, rig.xp.parity) == (9600, "N")
    assert rig.nothing_sent()


def test_control_without_test_mode_the_same_boot_does_send(tmp_path):
    """Falsification of the test above: the rig does see the idle clock's telegrams when test mode is off."""
    rig = Rig(tmp_path)
    with rig.client():
        assert wait_for(lambda: len(rig.xp.sent) > 0)
    assert rig.engine.state()["test_mode"] == {"active": False}


def test_a_persisted_inactive_test_mode_boots_normally(tmp_path):
    rig = Rig(tmp_path, persisted={"active": False, "line": "XP", "baud": 9600, "parity": "N"})
    with rig.client():
        assert wait_for(lambda: len(rig.xp.sent) > 0)
    assert rig.engine.test_mode_on is False


# ------------------------------------------------------------------ zero bytes across every automatic and normal sender
def test_zero_bytes_in_test_mode_across_every_sender(tmp_path):
    rig = Rig(tmp_path, persisted={"active": True, "line": "XP", "baud": 9600, "parity": "N"})
    e, b = rig.engine, rig.engine.board
    with rig.client() as c:
        rig.admin(c)
        # running clock ticks, then a period end by the clock (count down to zero)
        with b.lock:
            b.clock.count_down = True
            b.set_clock_display(0.4)
            b.touch()
        assert c.post("/api/clock/start").status_code == 200
        assert wait_for(lambda: not b.clock.running, 3.0)
        time.sleep(0.2)
        # the shift horn of a preset and the other automatic horns
        with b.lock:
            b.horn("short", "shift")
            b.horn("short", "pregame_end")
            b.horn("short", "timeout_end")
        # the manual horn and the held horn
        r = c.post("/api/horn", json={"pattern": "short"})
        assert r.status_code == 409 and r.json()["detail"] == {"code": "test_mode", "message": MSG}
        r = c.post("/api/horn/hold", json={"id": "h1", "on": True})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "test_mode"
        assert c.post("/api/horn/hold", json={"id": "h1", "on": False}).status_code == 200   # a release is fine
        assert e.horn_press("h2") == "test_mode"
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_text(json.dumps({"type": "horn_hold", "id": "h3", "on": True}))
            msg = ws.receive_json()
            while msg.get("type") != "horn_hold_ended":
                msg = ws.receive_json()
            assert msg == {"type": "horn_hold_ended", "id": "h3", "reason": "test_mode"}
        # Gott-Modus rhythm
        r = c.post("/api/god/rhythm/play", json={"rhythm_id": "letsgo"})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "test_mode"
        # line test
        r = c.post("/api/system/line-test/start", json={"line": "xp"})
        assert r.status_code == 409 and r.json()["detail"] == {"code": "test_mode", "message": MSG}
        # raw, score, clear, effects, saved command
        for path, body in (("/api/send/raw", {"hex": "62 3f 31 32 3f 31 30 31 3f 3f 20 03", "line": "xp"}),
                           ("/api/send/score", None), ("/api/board/clear", None),
                           ("/api/effects/play", {"name": "blink"})):
            r = c.post(path, json=body) if body is not None else c.post(path)
            assert r.status_code == 409, (path, r.status_code, r.text)
            assert r.json()["detail"] == {"code": "test_mode", "message": MSG}, path
        cmd = c.post("/api/commands", json={"name": "x", "line": "xp", "frames": ["62 3f 03"]}).json()
        r = c.post(f"/api/commands/{cmd['id']}/send")
        assert r.status_code == 409 and r.json()["detail"] == {"code": "test_mode", "message": MSG}
        # a goal from the remote control
        Dispatcher(e).run("goal", {"team": "home", "delta": 1})
        assert b.home.score == 1
        time.sleep(0.5)                                      # the engine loop keeps stepping meanwhile
        assert rig.nothing_sent(), (rig.xp.sent, rig.xd.sent)
    assert rig.nothing_sent()


def test_the_engine_gates_hold_every_queued_telegram():
    xp, xd = RecLine(), RecLine()
    e = Engine(xp, Scoreboard(), auto_send=True, extra_lines={"xd": xd}, wallclock=synced_wallclock())
    e.test_mode_on = True
    assert e._sending() is False
    with pytest.raises(testmode.TestModeActive):
        e.send(b"b\x03")
    with pytest.raises(testmode.TestModeActive):
        e.clear_board()
    job = e._tx["xp"].submit([b"b\x03"])                     # something queued by any path is held back at the line
    assert job["done"].wait(2) and job["cancelled"]
    for _ in range(5):
        e.step()
    e.close()
    assert xp.sent == [] and xd.sent == []


# ------------------------------------------------------------------ per-kind sends
SEGMENTS_XP = [protocol.encode_time_digits([8, 8, 8, 8], lamp=True), protocol.encode_score_digits(8, 8, 8, 8, 8)]
SEGMENTS_XD = [protocol.encode_penalty_digits("home", (8, 8), (8, 8), True, True),
               protocol.encode_penalty_digits("guest", (8, 8), (8, 8), True, True)]
BLANK_XD = [protocol.encode_penalties("home", "", ""), protocol.encode_penalties("guest", "", "")]

CASES = [
    ("XP", {"kind": "pattern"}, [XP_FRAME]),
    ("XD", {"kind": "pattern"}, list(XD_FRAMES)),
    ("XP", {"kind": "digits", "time": "12:34"}, [protocol.encode_time_digits([1, 2, 3, 4])]),
    ("XD", {"kind": "digits", "time": "05:09"}, [protocol.encode_time_digits([0, 5, 0, 9])]),
    ("XP", {"kind": "segments"}, SEGMENTS_XP),
    ("XD", {"kind": "segments"}, SEGMENTS_XD),
    ("XP", {"kind": "blank"}, protocol.encode_clear()),
    ("XD", {"kind": "blank"}, BLANK_XD),
    ("XP", {"kind": "score", "home": 12, "away": 7}, [protocol.encode_score(12, 7, None)]),
    ("XD", {"kind": "penalty"}, list(XD_FRAMES)),
    ("XP", {"kind": "penalty"}, list(XD_FRAMES)),
    ("XD", {"kind": "hex", "hex": "62 3f 31 32 3f 31 30 31 3f 3f 20 03"}, [XP_FRAME]),
    ("XP", {"kind": "horn", "confirm": True}, [protocol.encode_horn(testmode.HORN_S)]),
]


@pytest.mark.parametrize("line,body,expected", CASES, ids=[f"{c[0]}-{c[1]['kind']}" for c in CASES])
@pytest.mark.parametrize("baud,parity", [(9600, "N"), (4800, "E"), (19200, "O")])
def test_each_kind_writes_exactly_its_bytes_on_the_chosen_line(rig, line, body, expected, baud, parity):
    c = rig.admin()
    enter(c)
    assert rig.nothing_sent()
    st = c.post("/api/test/settings", json={"line": line, "baud": baud, "parity": parity})
    assert st.status_code == 200 and (st.json()["line"], st.json()["baud"], st.json()["parity"]) == (line, baud, parity)
    r = c.post("/api/test/send", json=body)
    assert r.status_code == 200, r.text
    chosen, other = (rig.xp, rig.xd) if line == "XP" else (rig.xd, rig.xp)
    assert chosen.sent == [(f, baud, parity) for f in expected]
    assert other.sent == []
    entry = r.json()["entry"]
    assert set(entry) == {"t", "kind", "line", "baud", "parity", "hex", "decoded", "ok", "error"}
    assert (entry["kind"], entry["line"], entry["baud"], entry["parity"], entry["ok"], entry["error"]) == (
        body["kind"], line, baud, parity, True, None)
    assert isinstance(entry["hex"], str) and entry["hex"]
    datetime.fromisoformat(entry["t"])
    assert r.json()["state"]["log"][0] == entry


def test_the_pattern_bytes_are_the_line_test_ones():
    assert testmode.frames_for("pattern", "XP", {}) == [bytes.fromhex("62 3f 31 32 3f 31 30 31 3f 3f 20 03")]
    assert testmode.frames_for("pattern", "XD", {}) == [bytes.fromhex("67 3f 3f 3f 3f 3f 32 3f 3f 3f 3f 03"),
                                                        bytes.fromhex("68 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 03")]


def test_horn_needs_confirm(rig):
    c = rig.admin()
    enter(c)
    for body in ({"kind": "horn"}, {"kind": "horn", "confirm": False}, {"kind": "horn", "confirm": "yes"}):
        r = c.post("/api/test/send", json=body)
        assert r.status_code == 400 and r.json()["detail"]["code"] == "confirm", body
    assert rig.nothing_sent()
    assert c.post("/api/test/send", json={"kind": "horn", "confirm": True}).status_code == 200
    assert rig.xp.frames == [protocol.encode_horn(testmode.HORN_S)] and rig.xd.sent == []


@pytest.mark.parametrize("body", [
    {}, {"kind": "nope"}, {"kind": "digits"}, {"kind": "digits", "time": "1:2:3"}, {"kind": "digits", "time": "12:60"},
    {"kind": "digits", "time": "100:00"}, {"kind": "digits", "time": "ab:cd"}, {"kind": "score", "home": 1},
    {"kind": "score", "home": 100, "away": 0}, {"kind": "score", "home": -1, "away": 0},
    {"kind": "score", "home": True, "away": 0}, {"kind": "score", "home": "3", "away": 0},
    {"kind": "hex"}, {"kind": "hex", "hex": ""}, {"kind": "hex", "hex": "zz"}, {"kind": "hex", "hex": "00 " * 65},
    {"kind": "pattern", "repeat": "yes"},
])
def test_invalid_sends_are_400_and_write_nothing(rig, body):
    c = rig.admin()
    enter(c)
    r = c.post("/api/test/send", json=body)
    assert r.status_code == 400, (body, r.status_code, r.text)
    assert rig.nothing_sent()


def test_hex_takes_up_to_64_bytes(rig):
    c = rig.admin()
    enter(c)
    assert c.post("/api/test/send", json={"kind": "hex", "hex": "00 " * 64}).status_code == 200
    assert rig.xp.frames == [bytes(64)]


def test_a_serial_error_is_a_failed_entry_with_200(rig):
    c = rig.admin()
    enter(c)
    rig.xp.fail = True
    r = c.post("/api/test/send", json={"kind": "pattern"})
    assert r.status_code == 200
    entry = r.json()["entry"]
    assert entry["ok"] is False and "port gone" in entry["error"]
    assert r.json()["state"]["log"][0] == entry


def test_send_while_inactive_is_409_and_writes_nothing(rig):
    c = rig.admin()
    r = c.post("/api/test/send", json={"kind": "pattern"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "test_mode_off"
    assert c.post("/api/test/settings", json={"baud": 4800}).json()["detail"]["code"] == "test_mode_off"
    assert rig.nothing_sent()


def test_log_is_newest_first_and_capped(rig):
    c = rig.admin()
    enter(c)
    for i in range(testmode.LOG_MAX + 5):
        c.post("/api/test/send", json={"kind": "digits", "time": f"{i % 100:02d}:00"})
    log = c.get("/api/test").json()["log"]
    assert len(log) == testmode.LOG_MAX == 50
    assert log[0]["decoded"].startswith("time 54:00") and log[-1]["decoded"].startswith("time 5:00")


# ------------------------------------------------------------------ repeat
def test_repeat_defaults_are_2_s_and_300_s():
    assert (testmode.REPEAT_PERIOD_S, testmode.REPEAT_MAX_S) == (2.0, 300.0)


def test_repeat_sends_the_pattern_until_stop_and_nothing_after(rig):
    c = rig.admin()
    enter(c)
    rig.tm.period_s = 0.05
    r = c.post("/api/test/send", json={"kind": "pattern", "repeat": True})
    assert r.status_code == 200 and r.json()["state"]["repeating"] is True
    assert wait_for(lambda: len(rig.xp.sent) >= 4)
    st = c.post("/api/test/stop")
    assert st.status_code == 200 and st.json()["repeating"] is False
    n = len(rig.xp.sent)
    time.sleep(0.3)
    assert len(rig.xp.sent) == n and set(rig.xp.frames) == {XP_FRAME} and rig.xd.sent == []


def test_repeat_ends_by_itself_after_the_maximum(rig):
    c = rig.admin()
    enter(c)
    rig.tm.period_s, rig.tm.max_s = 0.05, 0.3
    c.post("/api/test/send", json={"kind": "pattern", "repeat": True})
    assert wait_for(lambda: c.get("/api/test").json()["repeating"] is False, 3.0)
    n = len(rig.xp.sent)
    assert 3 <= n <= 9, n
    time.sleep(0.25)
    assert len(rig.xp.sent) == n


def test_a_repeat_on_xd_repeats_the_pair_with_the_test_settings(rig):
    c = rig.admin()
    enter(c)
    c.post("/api/test/settings", json={"line": "XD", "baud": 2400, "parity": "O"})
    rig.tm.period_s = 0.05
    c.post("/api/test/send", json={"kind": "pattern", "repeat": True})
    assert wait_for(lambda: len(rig.xd.sent) >= 6)
    c.post("/api/test/stop")
    assert all(s == (f, 2400, "O") for s, f in zip(rig.xd.sent, list(XD_FRAMES) * 10)) and rig.xp.sent == []


def test_another_send_or_leaving_stops_the_repeat(rig):
    c = rig.admin()
    enter(c)
    rig.tm.period_s = 0.05
    c.post("/api/test/send", json={"kind": "pattern", "repeat": True})
    r = c.post("/api/test/send", json={"kind": "blank"})
    assert r.json()["state"]["repeating"] is False
    n = len(rig.xp.sent)
    time.sleep(0.2)
    assert len(rig.xp.sent) == n
    c.post("/api/test/send", json={"kind": "pattern", "repeat": True})
    assert c.post("/api/test/leave", json={"confirm": True}).json()["repeating"] is False


def test_stop_sends_nothing(rig):
    c = rig.admin()
    enter(c)
    assert c.post("/api/test/stop").status_code == 200
    assert rig.nothing_sent()


# ------------------------------------------------------------------ enter, settings, leave
def test_enter_is_refused_while_the_clock_runs(rig):
    c = rig.admin()
    assert c.post("/api/clock/start").status_code == 200
    r = c.post("/api/test/enter", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "clock_running"
    assert rig.engine.test_mode_on is False


def test_get_test_state_shape(rig):
    c = rig.admin()
    st = c.get("/api/test").json()
    assert st["active"] is False and st["since"] is None and st["repeating"] is False and st["log"] == []
    assert st["bauds"] == [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]
    assert st["parities"] == ["N", "E", "O"]
    assert (st["line"], st["baud"], st["parity"]) == ("XP", 9600, "N")
    st = enter(c)
    assert st["active"] is True and datetime.fromisoformat(st["since"])
    assert rig.engine.state()["test_mode"] == {"active": True}


@pytest.mark.parametrize("body", [{"line": "XQ"}, {"baud": 9601}, {"baud": "9600"}, {"parity": "M"}, {"line": 1}])
def test_settings_validation(rig, body):
    c = rig.admin()
    enter(c)
    r = c.post("/api/test/settings", json=body)
    assert r.status_code == 400, (body, r.text)
    assert (rig.xp.baud, rig.xp.parity) == (9600, "N")


def test_settings_apply_to_the_chosen_line_only_and_follow_a_line_change(rig):
    c = rig.admin()
    enter(c)
    c.post("/api/test/settings", json={"baud": 4800, "parity": "E"})
    assert (rig.xp.baud, rig.xp.parity, rig.xd.baud, rig.xd.parity) == (4800, "E", 9600, "N")
    c.post("/api/test/settings", json={"line": "XD"})
    assert (rig.xp.baud, rig.xp.parity, rig.xd.baud, rig.xd.parity) == (9600, "N", 4800, "E")
    assert rig.nothing_sent()


def test_leave_needs_confirm_restores_the_settings_and_normal_sending(rig):
    with rig.client() as c:
        rig.admin(c)
        assert wait_for(lambda: len(rig.xp.sent) > 0)     # the idle clock was on the board before
        enter(c)
        time.sleep(0.1)                                   # a telegram already on the wire at the switch completes
        rig.xp.sent.clear()
        rig.xd.sent.clear()
        c.post("/api/test/settings", json={"line": "XD", "baud": 1200, "parity": "O"})
        time.sleep(0.3)
        assert rig.nothing_sent()
        for body in ({}, {"confirm": False}):
            r = c.post("/api/test/leave", json=body)
            assert r.status_code == 400 and r.json()["detail"]["code"] == "confirm"
        assert rig.engine.test_mode_on is True
        for line in rig.engine.lines.values():
            line.tx_enabled = False                       # TX switched off meanwhile: leaving turns it back on
        st = c.post("/api/test/leave", json={"confirm": True})
        assert st.status_code == 200 and st.json()["active"] is False
        assert (rig.xd.baud, rig.xd.parity) == (9600, "N")
        assert all(line.tx_enabled for line in rig.engine.lines.values()) and rig.engine.auto_send
        assert rig.config()["test_mode"]["active"] is False
        assert wait_for(lambda: len(rig.xp.sent) > 0)     # the board gets its state back
        assert c.get("/api/state").json()["test_mode"] == {"active": False}
        assert c.post("/api/horn", json={"pattern": "short"}).status_code == 200


def test_enter_persists_and_a_restart_comes_back_in_test_mode(tmp_path):
    rig = Rig(tmp_path)
    c = rig.admin()
    enter(c)
    c.post("/api/test/settings", json={"line": "XD", "baud": 19200, "parity": "E"})
    saved = rig.config()["test_mode"]
    assert {k: saved[k] for k in ("active", "line", "baud", "parity")} == {"active": True, "line": "XD", "baud": 19200,
                                                                         "parity": "E"}
    rig2 = Rig(tmp_path)                                    # the same data folder, a new process
    assert rig2.engine.test_mode_on is True
    with rig2.client():
        time.sleep(0.3)
    assert rig2.nothing_sent()


def test_enter_stops_a_running_line_test_and_a_rhythm(rig):
    c = rig.admin()
    rig.engine.line_test.start("xp")
    assert rig.engine.line_test.active
    enter(c)
    assert not rig.engine.line_test.active and rig.engine.rhythm.active is False
    n = len(rig.xp.sent)
    time.sleep(0.3)
    assert len(rig.xp.sent) == n


def test_routes_are_admin_only_and_same_origin(rig):
    viewer = rig.client(("192.168.9.9", 1))
    for m, p in (("get", "/api/test"), ("post", "/api/test/enter"), ("post", "/api/test/leave"),
                 ("post", "/api/test/settings"), ("post", "/api/test/send"), ("post", "/api/test/stop")):
        assert getattr(viewer, m)(p, **({"json": {}} if m == "post" else {})).status_code == 401, p
    op = rig.client()                                       # the panel itself is an operator, not an admin
    assert op.post("/api/test/enter", json={}).status_code == 401
    c = rig.admin()
    r = c.post("/api/test/enter", json={}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and rig.engine.test_mode_on is False


# ------------------------------------------------------------------ the real serial transport
class Pty:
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


def test_serial_transport_open_writes_nothing_and_takes_baud_and_parity():
    import termios
    from stadionuhr.transport import SerialTransport
    p = Pty()
    attrs = termios.tcgetattr(p.slave)                       # some Linux ptys refuse even parity (EINVAL) on their own
    attrs[2] |= termios.PARENB
    attrs[2] &= ~termios.PARODD
    try:
        termios.tcsetattr(p.slave, termios.TCSANOW, attrs)
        if not termios.tcgetattr(p.slave)[2] & termios.PARENB:
            raise termios.error("PARENB not kept")
    except termios.error as e:
        p.close()
        pytest.skip(f"this pty does not take even parity ({e})")
    attrs[2] &= ~termios.PARENB
    termios.tcsetattr(p.slave, termios.TCSANOW, attrs)
    t = SerialTransport(p.tty, 9600, tx_enabled=True)
    try:
        t.start()
        assert p.data() == b""                                # opening and starting the port writes nothing
        assert t.serial_params() == (9600, "N")
        t.set_serial_params(4800, "E")
        assert (t._ser.baudrate, t._ser.parity) == (4800, "E") and t.serial_params() == (4800, "E")
        t.send(XP_FRAME)
        assert p.data() == XP_FRAME
        t.set_serial_params(9600, "N")
        assert (t._ser.baudrate, t._ser.parity) == (9600, "N")
    finally:
        t.stop()
        p.close()


# ------------------------------------------------------------------ review findings of PR #225
class TimedLine(RecLine):
    """A line on which a horn stream takes as long as it sounds (1 ms per byte, as at 9600 baud): records the start
    and end of every write, so a test can see whether a byte was still on the wire after a given moment. It writes a
    long horn stream in pieces, as SerialTransport does (``whole``: in one write, as the simple fakes)."""

    whole = False

    def __init__(self):
        super().__init__()
        self.writes: list[tuple[float, float, bytes]] = []    # (start, end, data) of every finished write
        self.started: list[bytes] = []                       # every write, as soon as it begins
        self.refuse: set[tuple[int, str]] = set()            # settings this port refuses

    def send(self, data):
        t0 = time.monotonic()
        self.started.append(data)
        n = len(data) // len(protocol.HORN)
        if n > 1 and data == protocol.HORN * n:
            time.sleep(len(data) * protocol.BYTE_S)
        super().send(data)
        self.writes.append((t0, time.monotonic(), data))

    def pieces(self, frame):
        return [frame] if self.whole else protocol.horn_chunks(frame)

    def set_serial_params(self, baud, parity):
        if (baud, parity) in self.refuse:
            raise OSError("the port refuses the setting")
        super().set_serial_params(baud, parity)

    def horn_bytes(self):
        return sum(len(d) for *_, d in self.writes if d[:1] == protocol.HORN[:1])


class TimedRig(Rig):
    def __init__(self, tmp_path, persisted=None, whole=False):
        self.data = tmp_path / "data"
        if persisted is not None:
            write_config(self.data, persisted)
        self.xp, self.xd = TimedLine(), TimedLine()
        self.xp.whole = self.xd.whole = whole
        self.engine = Engine(self.xp, Scoreboard(), auto_send=True, extra_lines={"xd": self.xd})
        self.app = create_app(self.engine, tmp_path / "captures", data_dir=self.data)
        self.tm = self.engine.test_mode


def no_byte_after(line, t):
    """Nothing was on ``line``'s wire after the monotonic instant ``t``."""
    return [(s, e) for s, e, _ in line.writes if e > t or s >= t] == []


def test_enter_cuts_a_manual_horn_already_on_the_wire(tmp_path):
    """Finding 3: a 1.5 s manual horn on the wire when enter is tapped: once enter answered 200, not one more byte."""
    rig = TimedRig(tmp_path)
    with rig.client() as c:
        rig.admin(c)
        assert c.post("/api/horn", json={"pattern": "long"}).status_code == 200
        assert wait_for(lambda: any(d[:1] == b"f" for d in rig.xp.started), 2.0)   # the blast is on the wire
        time.sleep(0.1)
        enter(c)
        t_entered = time.monotonic()
        time.sleep(1.8)                                # the rest of the blast would have been written by now
        assert no_byte_after(rig.xp, t_entered), [(s - t_entered, e - t_entered) for s, e, _ in rig.xp.writes[-3:]]
        assert no_byte_after(rig.xd, t_entered)
        assert rig.xp.horn_bytes() < len(protocol.encode_horn(1.5))   # the blast was cut, not completed
        rig.tm.stop()


def test_enter_waits_for_a_blast_written_in_one_piece(tmp_path):
    """Finding 3 on a line that writes a frame whole (the verifier's timing fake): enter answers only once the blast
    on the wire has ended (bounded wait), so again not one byte after its 200."""
    rig = TimedRig(tmp_path, whole=True)
    with rig.client() as c:
        rig.admin(c)
        assert c.post("/api/horn", json={"pattern": "long"}).status_code == 200
        assert wait_for(lambda: any(d[:1] == b"f" for d in rig.xp.started), 2.0)
        time.sleep(0.15)
        t0 = time.monotonic()
        enter(c)
        t_entered = time.monotonic()
        assert t_entered - t0 < testmode.QUIET_S + 0.5
        time.sleep(1.0)
        assert no_byte_after(rig.xp, t_entered) and no_byte_after(rig.xd, t_entered)
        rig.tm.stop()


def test_a_second_enter_during_the_quiet_wait_also_waits_until_quiet(tmp_path):
    """Enter twice (a double tap): the second one, arriving while the first still waits for a blast written whole,
    also answers only once the wire is quiet."""
    rig = TimedRig(tmp_path, whole=True)
    with rig.client() as c:
        rig.admin(c)
        assert c.post("/api/horn", json={"pattern": "long"}).status_code == 200
        assert wait_for(lambda: any(d[:1] == b"f" for d in rig.xp.started), 2.0)
        time.sleep(0.15)
        first = threading.Thread(target=lambda: rig.tm.enter(), daemon=True)
        first.start()
        time.sleep(0.2)                                # the first is inside its quiet wait
        enter(c)                                       # the second
        t_entered = time.monotonic()
        first.join(3)
        time.sleep(0.5)
        assert no_byte_after(rig.xp, t_entered) and no_byte_after(rig.xd, t_entered)
        rig.tm.stop()


def test_enter_ends_a_held_horn_and_its_leases(tmp_path):
    """Finding 3: a held horn (HUPE lease) streaming when enter is tapped: leases cancelled, nothing after enter."""
    rig = TimedRig(tmp_path)
    with rig.client() as c:
        rig.admin(c)
        stop = threading.Event()

        def hold():                                    # the panel renews the lease every 250 ms
            while not stop.is_set():
                c.post("/api/horn/hold", json={"id": "hold-1", "on": True})
                stop.wait(0.2)
        t = threading.Thread(target=hold, daemon=True)
        t.start()
        try:
            assert wait_for(lambda: any(d[:1] == b"f" for d in rig.xp.started), 2.0)
            time.sleep(0.2)
            enter(c)
            t_entered = time.monotonic()
            assert rig.engine.horn_leases.wanted() is False
            time.sleep(0.5)
            assert no_byte_after(rig.xp, t_entered)
        finally:
            stop.set()
            t.join(2)
        rig.tm.stop()


def test_a_long_horn_frame_is_written_in_chunks_with_the_gate_between_them():
    """Finding 3 at the queue: a horn stream goes out in pieces of whole "f" telegrams; a closed gate stops it between
    two pieces, and wait_idle returns once the piece on the wire is done."""
    from stadionuhr.transport import TxQueue
    line = TimedLine()
    gate = threading.Event()
    sent = []
    q = TxQueue(line, sent.append, lambda e: None, "tx-chunks", blocked=gate.is_set)
    frame = protocol.encode_horn(1.0)
    job = q.submit([frame])
    assert wait_for(lambda: len(line.started) >= 2, 2.0)
    gate.set()
    assert q.wait_idle(2.0) is True
    t_idle = time.monotonic()
    assert job["done"].wait(2.0)
    time.sleep(0.2)
    assert no_byte_after(line, t_idle)
    assert isinstance(job["error"], PermissionError) and job["cancelled"] is False
    out = b"".join(d for *_, d in line.writes)
    assert 0 < len(out) < len(frame) and out == protocol.HORN * (len(out) // len(protocol.HORN))
    assert sent == [out]                               # the monitor sees what really went out
    assert all(len(d) <= len(protocol.encode_horn(Engine.HOLD_CHUNK_S)) for *_, d in line.writes)
    q.stop()


def test_horn_chunks_split_only_horn_streams_at_telegram_boundaries():
    long = protocol.encode_horn(1.5)
    parts = protocol.horn_chunks(long)
    assert b"".join(parts) == long and len(parts) > 1
    assert all(p == protocol.HORN * (len(p) // len(protocol.HORN)) for p in parts)
    for frame in (XP_FRAME, protocol.AUTO_HORN, protocol.HORN, protocol.encode_horn(0.05)):
        assert protocol.horn_chunks(frame) == [frame]
    from stadionuhr.transport import MockTransport, SerialTransport
    from types import SimpleNamespace
    assert SerialTransport.pieces(SimpleNamespace(_de=None), long) == parts    # the real port writes a long blast in pieces
    assert SerialTransport.pieces(SimpleNamespace(_de=object()), long) == [long]   # a DE line writes it whole
    assert MockTransport().pieces(long) == [long]                 # a fake keeps writing it whole


def test_leave_with_a_failed_restore_stays_in_test_mode_and_sends_nothing(tmp_path):
    """Finding 4: the port refuses the configured settings on leave: 409 restore_failed, test mode stays on, the
    gate stays closed (no normal telegram at the test settings)."""
    rig = TimedRig(tmp_path)
    with rig.client() as c:
        rig.admin(c)
        enter(c)
        assert c.post("/api/test/settings", json={"baud": 1200, "parity": "E"}).status_code == 200
        rig.xp.refuse.add((9600, "N"))
        n, nd = len(rig.xp.writes), len(rig.xd.writes)
        r = c.post("/api/test/leave", json={"confirm": True})
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == {"code": "restore_failed", "message": "Leitungseinstellungen konnten nicht "
                                      "zurückgesetzt werden. Testmodus bleibt an."}
        assert rig.engine.test_mode_on is True and c.get("/api/test").json()["active"] is True
        assert rig.config()["test_mode"]["active"] is True
        time.sleep(0.6)
        assert (len(rig.xp.writes), len(rig.xd.writes)) == (n, nd)  # nothing automatic, the gate stays closed
        rig.xp.refuse.clear()                                       # the port takes it again: leaving works
        r = c.post("/api/test/leave", json={"confirm": True})
        assert r.status_code == 200 and r.json()["active"] is False
        assert (rig.xp.baud, rig.xp.parity) == (9600, "N")
        assert wait_for(lambda: len(rig.xp.writes) > n)


class RefusingSerial:
    """A pyserial port proxy whose driver refuses a parity other than N, after the baud rate was already taken."""

    def __init__(self, real):
        object.__setattr__(self, "_real", real)

    def __getattr__(self, k):
        return getattr(self._real, k)

    def __setattr__(self, k, v):
        if k == "parity" and v != "N":
            raise ValueError("the driver refuses the parity")
        setattr(self._real, k, v)


def test_serial_params_change_is_atomic_and_rolls_back():
    """Finding 5: a port that takes the baud rate but refuses the parity is rolled back to the old values; the
    tracked settings change only after success."""
    from stadionuhr.transport import SerialTransport
    p = Pty()
    t = SerialTransport(p.tty, 9600, tx_enabled=True)
    real = t._ser
    t._ser = RefusingSerial(real)
    try:
        with pytest.raises(ValueError):
            t.set_serial_params(1200, "E")
        assert (real.baudrate, real.parity) == (9600, "N")
        assert t.serial_params() == (9600, "N")
        t.set_serial_params(4800, "N")
        assert (real.baudrate, real.parity) == (4800, "N") and t.serial_params() == (4800, "N")
    finally:
        t.stop()
        p.close()


def test_leave_restores_the_port_itself_not_the_tracked_values(tmp_path):
    """Finding 5: a refused setting during test mode never leaves the port at the test baud after leave."""
    from stadionuhr.config import Config
    from stadionuhr.transport import SerialTransport
    p = Pty()
    t = SerialTransport(p.tty, 9600, tx_enabled=True)
    real = t._ser
    t._ser = RefusingSerial(real)
    e = Engine(t, Scoreboard(), auto_send=True)
    tm = testmode.TestMode(e, Config(tmp_path / "d"))
    e.test_mode = tm
    try:
        tm.enter()
        tm.settings({"baud": 1200, "parity": "E"})
        tm.leave(True)
        assert (real.baudrate, real.parity) == (9600, "N") and t.serial_params() == (9600, "N")
        assert e.test_mode_on is False
    finally:
        e.close()
        t.stop()
        p.close()


def test_restore_compares_with_the_values_recorded_at_enter(tmp_path):
    """Finding 5: leave sets every line back to what it had at enter, even when the line claims it already has them."""
    rig = TimedRig(tmp_path)
    c = rig.admin()
    enter(c)
    c.post("/api/test/settings", json={"baud": 1200, "parity": "E"})
    calls = []
    real = rig.xp.set_serial_params
    rig.xp.serial_params = lambda: (9600, "N")       # stale attributes: the port is still at 1200 E
    rig.xp.set_serial_params = lambda b, p: (calls.append((b, p)), real(b, p))
    assert c.post("/api/test/leave", json={"confirm": True}).status_code == 200
    assert calls == [(9600, "N")]
    assert (rig.xp.baud, rig.xp.parity) == (9600, "N")


def test_a_saved_line_that_is_missing_falls_back_to_xp_with_its_own_settings(tmp_path):
    """Finding 6: saved XD 1200 O on a device without XD: XP with XP's own baud and parity, not the saved ones."""
    data = tmp_path / "data"
    write_config(data, {"active": True, "line": "XD", "baud": 1200, "parity": "O"})
    xp = TimedLine()
    e = Engine(xp, Scoreboard(), auto_send=True)
    create_app(e, tmp_path / "captures", data_dir=data)
    assert xp.serial_params() == (9600, "N")
    st = e.test_mode.state()
    assert (st["active"], st["line"], st["baud"], st["parity"]) == (True, "XP", 9600, "N")


def test_no_repeat_survives_a_concurrent_settings_change(rig):
    """Finding 7: a repeat started while a settings change waits for the lock is stopped by that change."""
    rig.tm.period_s = 0.05
    c = rig.admin()
    enter(c)
    done = threading.Event()
    with rig.tm._lock:                                # a send holds the lock while settings arrives
        t = threading.Thread(target=lambda: (rig.tm.settings({"baud": 4800}), done.set()), daemon=True)
        t.start()
        time.sleep(0.2)                               # settings is waiting for the lock now
        rig.tm.send({"kind": "pattern", "repeat": True})
        assert rig.tm.repeating
    assert done.wait(3.0)
    assert rig.tm.repeating is False
    n = len(rig.xp.sent)
    time.sleep(0.3)
    assert len(rig.xp.sent) == n                      # nothing at the new settings


def test_no_repeat_survives_a_concurrent_send(rig):
    """Finding 7: the same for a send: it ends a repeat started while it waited for the lock."""
    rig.tm.period_s = 0.05
    c = rig.admin()
    enter(c)
    done = threading.Event()
    with rig.tm._lock:
        t = threading.Thread(target=lambda: (rig.tm.send({"kind": "blank"}), done.set()), daemon=True)
        t.start()
        time.sleep(0.2)
        rig.tm.send({"kind": "pattern", "repeat": True})
    assert done.wait(3.0)
    assert rig.tm.repeating is False
    n = len(rig.xp.sent)
    time.sleep(0.3)
    assert len(rig.xp.sent) == n


# ---- test mode and backup/restore (findings 1 and 2): device state, never backup content


def sound_rig(tmp_path):
    """A rig with the sound process faked (a backup asks it for the soundboard)."""
    from sound_fakes import make_service
    return Rig(tmp_path, sound=make_service(tmp_path / "snd"))


def token_client(app):
    admin = TestClient(app, client=LOCAL)
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    tok = admin.post("/api/admin/tokens", json={"name": "b"}).json()["token"]
    return admin, TestClient(app, client=REMOTE, headers={"Authorization": f"Bearer {tok}"})


def bundle_config(raw):
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return json.loads(z.read("config.json"))


def with_config(raw, cfg):
    """The bundle ``raw`` with another config.json (manifest checksums updated)."""
    import hashlib
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        files = {n: z.read(n) for n in z.namelist()}
    files["config.json"] = json.dumps(cfg).encode()
    man = json.loads(files["manifest.json"])
    man["files"]["config.json"] = {"size": len(files["config.json"]),
                                   "sha256": hashlib.sha256(files["config.json"]).hexdigest()}
    files["manifest.json"] = json.dumps(man).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return buf.getvalue()


def restore(c, raw):
    return c.post("/api/restore", content=raw, headers={"Content-Type": "application/zip"})


def test_a_backup_after_test_mode_was_used_restores(tmp_path):
    """Finding 1: enter, leave, backup, restore: 200 (the backup carries no test_mode)."""
    rig = sound_rig(tmp_path)
    admin, c = token_client(rig.app)
    enter(admin)
    assert admin.post("/api/test/leave", json={"confirm": True}).status_code == 200
    raw = c.get("/api/backup").content
    assert "test_mode" not in bundle_config(raw)
    r = restore(c, raw)
    assert r.status_code == 200, r.text
    assert "test_mode" not in r.json().get("config_keys", [])


def test_an_old_backup_with_a_test_mode_section_restores_and_it_is_ignored(tmp_path):
    """Finding 1: a backup from before this fix carries test_mode: its shape is checked, then it is ignored."""
    rig = sound_rig(tmp_path)
    admin, c = token_client(rig.app)
    raw = c.get("/api/backup").content
    cfg = bundle_config(raw)
    old = with_config(raw, {**cfg, "test_mode": {"active": True, "line": "XD", "baud": 1200, "parity": "E",
                                                  "since": "2026-12-08T10:00:00.000+00:00"}})
    r = restore(c, old)
    assert r.status_code == 200, r.text
    assert rig.engine.test_mode_on is False
    assert rig.config().get("test_mode", {}).get("active", False) is False
    assert sound_rig(tmp_path).engine.test_mode_on is False       # and not after a restart either
    for bad in ({"active": "yes"}, {"active": True, "line": "XZ"}, {"active": True, "baud": 1234},
                {"active": True, "parity": "M"}, {"active": True, "extra": 1}, ["active"]):
        r = restore(c, with_config(raw, {**cfg, "test_mode": bad}))
        assert r.status_code == 422, (bad, r.text)
        assert "test_mode" in r.json()["detail"]["message"]


def test_a_restore_during_test_mode_keeps_it_on_also_after_a_restart(tmp_path):
    """Finding 2: a restore while test mode is on keeps config.json's test_mode, so a restart stays silent."""
    rig = sound_rig(tmp_path)
    admin, c = token_client(rig.app)
    raw = c.get("/api/backup").content                          # from before test mode
    enter(admin)
    admin.post("/api/test/settings", json={"line": "XD", "baud": 4800, "parity": "O"})
    before = rig.config()["test_mode"]
    off = with_config(raw, {**bundle_config(raw), "test_mode": {"active": False, "line": "XP", "baud": 9600,
                                                                  "parity": "N"}})
    for bundle in (raw, off):
        r = restore(c, bundle)
        assert r.status_code == 200, r.text
        assert rig.engine.test_mode_on is True
        assert rig.config()["test_mode"] == before
    rig2 = sound_rig(tmp_path)                                  # a restart
    assert rig2.engine.test_mode_on is True
    st = rig2.tm.state()
    assert (st["line"], st["baud"], st["parity"]) == ("XD", 4800, "O")
    with rig2.client():
        time.sleep(0.3)
    assert rig2.nothing_sent()


# ------------------------------------------------------------------ board editor (issue #235)
def board(**over):
    body = {"kind": "board", "time": [1, 2, 3, 4], "score": [None, 3, None, 2, 1],
            "pen": {"home": [[None, 2], [None, None]], "guest": [[None, None], [3, 7]]},
            "lamps": {"home": [True, False], "guest": [False, True]}, "experimental": False}
    body.update(over)
    return body


def test_board_digits_write_the_measured_telegrams_on_both_lines(rig):
    c = rig.admin()
    enter(c)
    r = c.post("/api/test/send", json=board())
    assert r.status_code == 200, r.text
    assert rig.xp.frames == [protocol.encode_time_digits([1, 2, 3, 4]),
                             protocol.encode_score_digits(None, 3, None, 2, 1)]
    assert rig.xd.frames == [protocol.encode_penalty_digits("home", (None, 2), (None, None), True, False),
                             protocol.encode_penalty_digits("guest", (None, None), (3, 7), False, True)]
    assert rig.xp.frames[0] == bytes.fromhex("61 31 32 33 34 3f 3d 3f 3f 3f 3f 30 30 31 03")
    assert rig.xp.frames[1] == bytes.fromhex("62 3f 3f 33 3f 3f 32 31 3f 3f 20 03")
    assert rig.xd.frames[0] == bytes.fromhex("67 3d 3f 3f 3f 3f 32 3f 3f 3f 3f 03")
    xp_entry, xd_entry = r.json()["entries"]
    assert r.json()["entry"] == xd_entry and r.json()["state"]["log"][:2] == [xd_entry, xp_entry]
    assert (xp_entry["kind"], xp_entry["line"], xp_entry["ok"]) == ("board", "XP", True)
    assert (xd_entry["kind"], xd_entry["line"], xd_entry["ok"]) == ("board", "XD", True)
    assert xp_entry["hex"].count(" | ") == 1 and "61 31 32 33 34" in xp_entry["hex"] and xd_entry["hex"].count(" | ") == 1


def test_board_logs_each_line_with_its_own_baud_and_parity(rig):
    c = rig.admin()
    enter(c)
    c.post("/api/test/settings", json={"line": "XP", "baud": 4800, "parity": "E"})
    xd_conf = rig.xd.serial_params()
    r = c.post("/api/test/send", json=board())
    xp_entry, xd_entry = r.json()["entries"]
    assert (xp_entry["baud"], xp_entry["parity"]) == (4800, "E")
    assert (xd_entry["baud"], xd_entry["parity"]) == xd_conf
    assert all(b == 4800 and p == "E" for _, b, p in rig.xp.sent) and all((b, p) == xd_conf for _, b, p in rig.xd.sent)


def test_board_partial_failure_marks_what_was_not_sent(rig):
    c = rig.admin()
    enter(c)
    rig.xd.fail = True
    r = c.post("/api/test/send", json=board())
    assert r.status_code == 200
    xp_entry, xd_entry = r.json()["entries"]
    assert xp_entry["ok"] is True and "nicht gesendet" not in xp_entry["hex"]
    assert xd_entry["ok"] is False and "port gone" in xd_entry["error"]
    assert xd_entry["hex"].count("(nicht gesendet)") == 2
    assert len(rig.xp.frames) == 2 and rig.xd.sent == []


def test_board_xp_failure_leaves_xd_unsent_and_says_so(rig):
    c = rig.admin()
    enter(c)
    rig.xp.fail = True
    xp_entry, xd_entry = c.post("/api/test/send", json=board()).json()["entries"]
    assert xp_entry["ok"] is False and xp_entry["hex"].count("(nicht gesendet)") == 2
    assert xd_entry["ok"] is False and "not sent" in xd_entry["error"] and xd_entry["hex"].count("(nicht gesendet)") == 2
    assert rig.nothing_sent()


def test_board_raw_letter_is_placed_in_its_byte_position(rig):
    c = rig.admin()
    enter(c)
    body = board(experimental=True, time=["Z", 2, 3, None], score=[None, "<", None, 2, ">"],
                 pen={"home": [["X", 2], [None, None]], "guest": [[None, None], [3, "7"]]})
    r = c.post("/api/test/send", json=body)
    assert r.status_code == 200, r.text
    assert rig.xp.frames[0] == bytes.fromhex("61 5a 32 33 3f 3f 3d 3f 3f 3f 3f 30 30 31 03")      # "Z" at [1]
    assert rig.xp.frames[1] == bytes.fromhex("62 3f 3f 3c 3f 3f 32 3e 3f 3f 20 03")                # "<" = nibble 0xC at [3], ">" period
    assert rig.xd.frames[0] == bytes.fromhex("67 3d 3f 3f 3f 58 32 3f 3f 3f 3f 03")                # "X" at [5]
    assert rig.xd.frames[1][9:11] == b"37"
    for f in rig.xp.frames + rig.xd.frames:
        assert f[-1] == 3 and all(b >= 0x20 for b in f[:-1])


def test_board_without_xd_sends_the_clock_only_and_says_so(tmp_path):
    r = Rig(tmp_path)
    r.engine.lines.pop("xd")
    try:
        c = r.admin()
        enter(c)
        resp = c.post("/api/test/send", json=board())
        assert resp.status_code == 200 and r.xd.sent == [] and len(r.xp.frames) == 2
        assert resp.json()["entry"]["line"] == "XP" and "XD nicht eingerichtet" in resp.json()["entry"]["decoded"]
    finally:
        r.tm.stop()


@pytest.mark.parametrize("body", [
    board(time=[1, 2, 3]), board(time=[1, 2, 3, 4, 5]), board(time="12:34"), board(time=[1, 2, 3, 10]),
    board(time=[1, 2, 3, -1]), board(time=[True, 2, 3, 4]), board(time=[1.5, 2, 3, 4]), board(time=[1, 2, 3, {}]),
    board(score=[1, 2, 3, 4]), board(score=None), board(pen=None), board(pen={"home": [[1, 2], [3, 4]]}),
    board(pen={"home": [[1, 2]], "guest": [[1, 2], [3, 4]]}), board(pen={"home": [[1], [3, 4]], "guest": [[1, 2], [3, 4]]}),
    board(lamps={"home": [True, False]}), board(lamps={"home": [1, 0], "guest": [True, False]}),
    board(lamps={"home": [True], "guest": [True, False]}), board(experimental="yes"), board(time=None),
])
def test_board_bad_shapes_are_400_and_write_nothing(rig, body):
    c = rig.admin()
    enter(c)
    r = c.post("/api/test/send", json=body)
    assert r.status_code == 400 and r.json()["detail"]["code"] == "bad_board", (r.status_code, r.text)
    assert rig.nothing_sent()


def test_board_raw_character_needs_the_experimental_flag(rig):
    c = rig.admin()
    enter(c)
    r = c.post("/api/test/send", json=board(time=["Z", 2, 3, 4]))
    assert r.status_code == 400 and r.json()["detail"]["code"] == "experimental"
    assert rig.nothing_sent()


@pytest.mark.parametrize("ch", ["\x03", "\x00", "\x02", "\n", "\r", "\t", "\x1b", "\x7f", "\x80", "é", "a", "b", "e", "f",
                                "g", "h", "", "ab", "\x03\x03"])
def test_board_refuses_control_bytes_headers_and_non_ascii(rig, ch):
    c = rig.admin()
    enter(c)
    for body in (board(experimental=True, time=[ch, 2, 3, 4]), board(experimental=True, score=[1, 2, 3, 4, ch]),
                 board(experimental=True, pen={"home": [[ch, 2], [1, 2]], "guest": [[1, 2], [3, 4]]})):
        r = c.post("/api/test/send", json=body)
        assert r.status_code == 400 and r.json()["detail"]["code"] == "bad_char", (repr(ch), r.text)
    assert rig.nothing_sent()


def test_board_every_printable_ascii_except_headers_is_one_clean_telegram():
    for code in range(0x20, 0x7F):
        ch = chr(code)
        if code in protocol.RAW_HEADERS:
            with pytest.raises(testmode.TestModeError):
                testmode.board_frames(board(experimental=True, time=[ch, 1, 2, 3]))
            continue
        for f in sum(testmode.board_frames(board(experimental=True, time=[ch, 1, 2, 3], score=[ch, ch, ch, ch, ch],
                                                 pen={"home": [[ch, ch], [ch, ch]], "guest": [[ch, ch], [ch, ch]]})), []):
            assert f.count(3) == 1 and f[-1] == 3 and f[0] in (0x61, 0x62, 0x67, 0x68)


def test_board_is_refused_outside_the_test_mode_with_409(rig):
    c = rig.admin()
    r = c.post("/api/test/send", json=board())
    assert r.status_code == 409 and r.json()["detail"]["code"] == "test_mode_off"
    assert rig.nothing_sent()


def test_board_is_admin_only(rig):
    c = rig.client(REMOTE)
    r = c.post("/api/test/send", json=board())
    assert r.status_code in (401, 403)
    assert rig.nothing_sent()


def test_place_raw_never_touches_the_header_or_the_etx():
    frame = protocol.encode_time_digits([1, 2, 3, 4])
    for pos in (0, len(frame) - 1, len(frame), -1):
        with pytest.raises(protocol.ProtocolError):
            protocol.place_raw(frame, {pos: "Z"})
