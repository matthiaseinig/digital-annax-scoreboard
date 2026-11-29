"""Eisdisco review finding: no game frames or automatic horns reach the board, an idempotent leave, an unsynced
clock shows 0:00 and a blank score, the blank-penalty branch with real penalties present, the remote start guard."""
import time

import pytest
from fastapi.testclient import TestClient
from test_idle_clock import Fake, make, score_sent, time_sent, wait_for

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.remote.commands import CommandError, Dispatcher
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def client(eng):
    return TestClient(create_app(eng, "captures"), client=("127.0.0.1", 5000))


def test_clock_start_is_refused_in_disco():
    eng = Engine(MockTransport(), Scoreboard(), wallclock=Fake().clock())
    c = client(eng)
    c.post("/api/disco", json={"active": True}).raise_for_status()
    for path in ("/api/clock/start", "/api/clock/toggle"):
        r = c.post(path)
        assert r.status_code == 409 and "Eisdisco" in r.json()["detail"]
    assert eng.board.clock.running is False


def test_remote_start_command_is_refused_in_disco():
    eng = Engine(MockTransport(), Scoreboard(), wallclock=Fake().clock())
    eng.disco = True
    with pytest.raises(CommandError):
        Dispatcher(eng).run("start", {})
    assert eng.board.clock.running is False


def test_disco_skips_the_period_end_sequence_and_the_automatic_horns():
    e, t, _ = make()
    b = e.board
    b.set_clock_display(1199.9)
    b.start_clock()                 # a clock that was running when Eisdisco came on (guard in the engine itself)
    e.disco = True
    e.step()
    time.sleep(0.15)
    for _ in range(4):
        e.step()
    with b.lock:
        b.horn("end", "intermission_end")
        b.horn("short", "timeout_end")
    e.step()
    time.sleep(0.2)
    e.close()
    assert b"e\x03" not in t.sent and protocol.AUTO_HORN not in t.sent
    assert protocol.encode_time_stopped(1200, 1, dark=True) not in t.sent       # no period-end sequence
    assert all(f == protocol.encode_time_of_day(19, 45) for f in time_sent(t))


def test_manual_horn_still_sounds_in_disco():
    e, t, _ = make()
    e.disco = True
    with e.board.lock:
        e.board.horn("short", "manual")
    e.step()
    assert wait_for(lambda: any(f[:1] == b"f" for f in t.sent))
    e.close()


def test_disco_blanks_real_penalties():
    e, _t, _ = make()
    e.lines["xd"] = xd = MockTransport()
    xd.tx_enabled = True
    from stadionuhr.transport import TxQueue
    e._tx["xd"] = TxQueue(xd, lambda d: None, e._send_failed, "tx-xd")
    e.board.add_penalty("home", 2, number=17)
    e.board.add_penalty("guest", 5, number=4)
    assert e._pen_frames() != tuple(protocol.encode_penalties(n, "", "") for n in ("home", "guest"))
    e.disco = True
    assert e._pen_frames() == tuple(protocol.encode_penalties(n, "", "") for n in ("home", "guest"))
    e.step()
    assert wait_for(lambda: len(xd.sent) >= 2)
    e.close()
    assert xd.sent[:2] == [protocol.encode_penalties("home", "", ""), protocol.encode_penalties("guest", "", "")]


def test_disco_with_unsynced_clock_shows_zero_and_a_blank_score():
    e, t, _ = make(Fake(synced=False))
    e.board.home.score = 3
    e.board.set_clock_display(600)
    e.disco = True
    e.step()
    assert wait_for(lambda: time_sent(t) and score_sent(t))
    time.sleep(0.1)
    e.close()
    assert time_sent(t)[-1] == protocol.encode_time_stopped(0, 0)
    assert score_sent(t)[-1] == protocol.encode_score_blank()


def test_leaving_disco_when_not_in_disco_does_nothing():
    eng = Engine(MockTransport(), Scoreboard(), wallclock=Fake().clock())
    c = client(eng)
    eng.board.home.score = 2
    eng.board.set_clock_display(300)
    v = eng.board.version
    s = c.post("/api/disco", json={"active": False}).json()
    assert s["home"]["score"] == 2 and eng.board.version == v and eng.disco is False
    c.post("/api/disco", json={"active": True})
    eng.board.guest.score = 1
    c.post("/api/disco", json={"active": True})     # entering again while on resets nothing either
    assert eng.board.guest.score == 1


# ---- Freier Lauf blocks what Eisdisco blocks ---------------------------------------------------------------------
def test_free_skate_refuses_the_game_clock_and_names_itself():
    eng = Engine(MockTransport(), Scoreboard(), wallclock=Fake().clock())
    c = client(eng)
    c.post("/api/disco", json={"active": True, "kind": "free"}).raise_for_status()
    for path in ("/api/clock/start", "/api/clock/toggle"):
        r = c.post(path)
        assert r.status_code == 409 and "Freier Lauf" in r.json()["detail"]
    assert eng.board.clock.running is False
    eng.disco_kind = "disco"
    assert "Eisdisco" in c.post("/api/clock/start").json()["detail"]


def test_free_skate_remote_start_is_refused_and_no_automatic_horn_reaches_the_board():
    e, t, _ = make()
    e.disco, e.disco_kind = True, "free"
    with pytest.raises(CommandError):
        Dispatcher(e).run("start", {})
    with e.board.lock:
        e.board.horn("end", "intermission_end")
    e.step()
    time.sleep(0.2)
    e.close()
    assert protocol.AUTO_HORN not in t.sent and e.board.clock.running is False
