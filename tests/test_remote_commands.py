"""Protocol and dispatcher tests; no aiortc needed."""

import json

import pytest

from stadionuhr.engine import Engine
from stadionuhr.remote.commands import Dispatcher, Session
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

TOKEN = "s3cret-token"


def make():
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    sent, closed = [], []
    session = Session(engine, Dispatcher(engine), TOKEN, sent.append, lambda: closed.append(True))
    return engine, session, sent, closed


def msgs(sent):
    return [json.loads(s) for s in sent]


def authed():
    engine, session, sent, closed = make()
    session.on_message(json.dumps({"type": "auth", "token": TOKEN}))
    sent.clear()
    return engine, session, sent, closed


def cmd(session, sent, name, **args):
    session.on_message(json.dumps({"type": "cmd", "id": "1", "cmd": name, "args": args}))
    return next(m for m in msgs(sent) if m["type"] == "ack")


def test_first_message_must_be_auth_and_closes():
    engine, session, sent, closed = make()
    session.on_message(json.dumps({"type": "cmd", "id": "1", "cmd": "start", "args": {}}))
    assert msgs(sent) == [{"type": "auth", "ok": False, "error": "auth required"}]
    assert closed and not engine.board.clock.running


def test_wrong_token_and_garbage_rejected():
    for raw in [json.dumps({"type": "auth", "token": "nope"}), "not json", json.dumps([1]), b"bytes"]:
        _, session, sent, closed = make()
        session.on_message(raw)
        assert closed and not session.authed and msgs(sent)[0]["ok"] is False


def test_auth_then_state_push():
    _, session, sent, _ = make()
    session.on_message(json.dumps({"type": "auth", "token": TOKEN}))
    m = msgs(sent)
    assert m[0] == {"type": "auth", "ok": True, "proto": 1}
    assert m[1]["type"] == "state" and "clock" in m[1]["state"]


def test_state_pushed_only_on_change():
    engine, session, sent, _ = authed()
    session.push_state()
    assert sent == []
    engine.board.goal("home")
    session.push_state()
    assert len(sent) == 1


def test_start_stop_and_stop_at_game_time():
    engine, session, sent, _ = authed()
    assert cmd(session, sent, "start")["ok"] and engine.board.clock.running
    sent.clear()
    assert cmd(session, sent, "stop", at_game_time="12:34")["ok"]
    assert not engine.board.clock.running
    assert engine.state()["clock"]["display"] == "12:34"


def test_stop_at_game_time_out_of_range_is_refused():
    _, session, sent, _ = authed()
    ack = cmd(session, sent, "stop", at_game_time="99:00")
    assert ack["ok"] is False


def test_pregame_refuses_goal_and_penalty_add():
    engine, session, sent, _ = authed()
    assert engine.board.pregame_active
    for name, args in (("goal", {"team": "home", "delta": 1}), ("goal", {"team": "home", "value": 2}),
                       ("penalty_add", {"team": "home", "minutes": 2, "number": 7})):
        sent.clear()
        ack = cmd(session, sent, name, **args)
        assert ack["ok"] is False and "Pregame" in ack["error"], (name, ack)
    assert engine.board.home.score == 0 and not engine.board.home.active_penalties()
    engine.board.begin_game()
    sent.clear()
    assert cmd(session, sent, "goal", team="home", delta=1)["ok"]


def test_set_clock_goal_penalty():
    engine, session, sent, _ = authed()
    engine.board.begin_game()
    assert cmd(session, sent, "set_clock", display="05:00")["ok"]
    assert engine.state()["clock"]["display"] == "05:00"
    assert cmd(session, sent, "goal", team="home", delta=1)["ok"]
    assert cmd(session, sent, "goal", team="guest", value=3)["ok"]
    assert (engine.board.home.score, engine.board.guest.score) == (1, 3)
    assert cmd(session, sent, "penalty_add", team="guest", minutes=2, number=44)["ok"]
    assert engine.state()["guest"]["penalties"][0]["number"] == 44
    assert cmd(session, sent, "penalty_edit", team="guest", slot=0, number=7, set_number=True)["ok"]
    assert engine.state()["guest"]["penalties"][0]["number"] == 7
    assert cmd(session, sent, "penalty_edit", team="guest", slot=0, remaining=0)["ok"]
    assert not engine.board.guest.penalties[0].active


@pytest.mark.parametrize("name,args", [
    ("goal", {"team": "nobody", "delta": 1}),
    ("goal", {"team": "home"}),
    ("goal", {"team": "home", "delta": "x"}),
    ("penalty_add", {"team": "home", "minutes": 99}),
    ("penalty_edit", {"team": "home", "slot": 5}),
    ("set_clock", {}),
    ("set_clock", {"display": "zz"}),
    ("explode", {}),
])
def test_bad_commands_get_a_refusing_ack_and_keep_the_channel(name, args):
    _, session, sent, closed = authed()
    ack = cmd(session, sent, name, **args)
    assert ack["ok"] is False and ack["error"] and not closed


def test_ping_pong_and_unknown_type_after_auth():
    _, session, sent, _ = authed()
    session.on_message(json.dumps({"type": "ping", "t": 5}))
    session.on_message(json.dumps({"type": "wat"}))
    m = msgs(sent)
    assert m[0] == {"type": "pong", "t": 5} and m[1]["type"] == "error"


def test_sound_position_alone_is_pushed_at_most_once_a_second():
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    sent, now = [], [100.0]
    session = Session(engine, Dispatcher(engine), TOKEN, sent.append, lambda: None, clock=lambda: now[0])
    session.on_message(json.dumps({"type": "auth", "token": TOKEN}))
    sent.clear()
    base = engine.state()

    def with_pos(ms, tile="song", fx_ms=0):
        return {**base, "sound": {"music": {"playing": True, "tile_id": tile, "pos_ms": ms, "dur_ms": 9000},
                                  "effects": [{"tile_id": "fx", "pos_ms": fx_ms, "dur_ms": 500}], "locked": False}}

    session.push_state(with_pos(0))
    assert len(sent) == 1
    for i in range(1, 5):                       # four engine publishes, 200 ms apart: only the position moved
        now[0] += 0.2
        session.push_state(with_pos(i * 200, fx_ms=i * 200))
    assert len(sent) == 1
    now[0] += 0.2                               # one second after the last push: the position goes out
    session.push_state(with_pos(1000))
    assert len(sent) == 2 and json.loads(sent[-1])["state"]["sound"]["music"]["pos_ms"] == 1000
    now[0] += 0.2
    session.push_state(with_pos(1200, tile="other"))      # a real change goes out at once
    assert len(sent) == 3
    now[0] += 0.2
    session.push_state(with_pos(1200, tile="other"))      # nothing changed at all
    assert len(sent) == 3


# ---- #128: penalty_edit / penalty_clear by pid (slot or waiting), as /api/penalty/edit and /clear -----------------
def three_penalties():
    engine, session, sent, _ = authed()
    engine.board.begin_game()
    for n in (1, 2, 3):
        engine.board.add_penalty("home", 2, n)
    pid = list(engine.board.home.queue[0].pid)
    sent.clear()
    return engine, session, sent, pid


def test_edit_a_waiting_penalty_by_pid():
    engine, session, sent, pid = three_penalties()
    assert cmd(session, sent, "penalty_edit", team="home", pid=pid, number=33, set_number=True, remaining="3:00")["ok"]
    q = engine.board.home.queue[0]
    assert q.number == 33 and q.pid == tuple(pid) and round(q.remaining) == 180
    assert engine.state()["home"]["queued_penalties"][0]["pid"] == pid


def test_edit_by_pid_finds_a_penalty_in_its_slot_and_slot_still_works():
    engine, session, sent, _ = three_penalties()
    pid0 = list(engine.board.home.penalties[0].pid)
    assert cmd(session, sent, "penalty_edit", team="home", pid=pid0, number=9, set_number=True)["ok"]
    sent.clear()
    assert cmd(session, sent, "penalty_edit", team="home", slot=1, number=8, set_number=True)["ok"]
    assert [p.number for p in engine.board.home.penalties] == [9, 8]


@pytest.mark.parametrize("args", [
    {"slot": 0, "pid": [1, 2]},      # both
    {"number": 5},                   # neither
    {"pid": [1]}, {"pid": "x"}, {"pid": [1, True]}, {"pid": [1, "a"]},
])
def test_edit_target_errors(args):
    engine, session, sent, _ = three_penalties()
    ack = cmd(session, sent, "penalty_edit", team="home", **args)
    assert ack["ok"] is False and ack["error"]


def test_edit_and_clear_of_a_vanished_pid_are_refused():
    engine, session, sent, pid = three_penalties()
    assert cmd(session, sent, "penalty_clear", team="home", pid=pid)["ok"]
    for name, extra in (("penalty_edit", {"number": 4, "set_number": True}), ("penalty_clear", {})):
        sent.clear()
        ack = cmd(session, sent, name, team="home", pid=pid, **extra)
        assert ack["ok"] is False and "not there" in ack["error"]


def test_clear_a_waiting_penalty_by_pid_leaves_the_running_ones():
    engine, session, sent, pid = three_penalties()
    assert cmd(session, sent, "penalty_clear", team="home", pid=pid)["ok"]
    assert not engine.board.home.queue
    assert [p.number for p in engine.board.home.penalties] == [1, 2]


def test_clear_by_slot_by_running_pid_and_without_target():
    engine, session, sent, _ = three_penalties()
    assert cmd(session, sent, "penalty_clear", team="home", slot=0)["ok"]       # the waiting one moves up
    assert [p.number for p in engine.board.home.penalties] == [3, 2]
    sent.clear()
    assert cmd(session, sent, "penalty_clear", team="home", pid=list(engine.board.home.penalties[1].pid))["ok"]
    assert [p.number for p in engine.board.home.penalties if p.active] == [3]
    sent.clear()
    assert cmd(session, sent, "penalty_clear", team="home")["ok"]               # least time: the last one
    assert not engine.board.home.active_penalties()


@pytest.mark.parametrize("args", [{"slot": 0, "pid": [1, 2]}, {"slot": 2}, {"pid": [1]}, {"team": "x"}])
def test_clear_target_errors(args):
    engine, session, sent, _ = three_penalties()
    ack = cmd(session, sent, "penalty_clear", **{"team": "home", **args})
    assert ack["ok"] is False and ack["error"] and len(engine.board.home.queue) == 1


@pytest.mark.parametrize("name", ["penalty_edit", "penalty_clear"])
def test_slot_and_an_existing_pid_together_are_refused(name):
    """A real waiting pid plus a slot must still be refused, so "not both" is what refuses it, not "not there"."""
    engine, session, sent, pid = three_penalties()
    extra = {"number": 9, "set_number": True} if name == "penalty_edit" else {}
    ack = cmd(session, sent, name, team="home", slot=0, pid=pid, **extra)
    assert ack["ok"] is False and "not both" in ack["error"]
    assert len(engine.board.home.queue) == 1 and engine.board.home.queue[0].number != 9


def test_a_fractional_slot_is_refused():
    engine, session, sent, _ = three_penalties()
    ack = cmd(session, sent, "penalty_clear", team="home", slot=0.5)
    before = engine.board.home.active_penalties()
    assert ack["ok"] is False and engine.board.home.active_penalties() == before and len(engine.board.home.queue) == 1


def test_remote_pid_actions_replay_after_the_clock_is_set_back():
    from tests.test_clock_set_penalties import played
    engine, session, sent, pid = three_penalties()
    b = engine.board
    played(b, 30)
    assert cmd(session, sent, "penalty_edit", team="home", pid=pid, number=33, set_number=True, remaining=300)["ok"]
    b.set_clock_display(20)                                  # before the edit: undone
    assert (b.home.queue[0].number, round(b.home.queue[0].remaining)) == (3, 120)
    b.set_clock_display(40)                                  # after it again
    assert (b.home.queue[0].number, round(b.home.queue[0].remaining)) == (33, 300)
    assert b._replay_matches()
    sent.clear()
    assert cmd(session, sent, "penalty_clear", team="home", pid=pid)["ok"]
    b.set_clock_display(20)                                  # before the clear: the waiting penalty is back
    assert b.home.queue and b.home.queue[0].number == 3
    b.set_clock_display(200)                                 # after it: gone
    assert not b.home.queue
    assert b._replay_matches()
