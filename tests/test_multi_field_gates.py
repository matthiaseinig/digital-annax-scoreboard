"""#217 multi-field mode, lane 2: the game-event key gate (HTTP routes and remote commands answer 409 multi_field while
``board.game_events_locked`` is on; clock, horn stay), the board showing only the time (``engine.score_dark``), the two U11
tournament presets and the state() field. Both predicates default to off."""
import json
import time

import pytest
from fastapi.testclient import TestClient
from test_idle_clock import make, score_sent, time_sent, wait_for
from test_overtime import finished

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.presets import PRESETS
from stadionuhr.remote.commands import Dispatcher, Session
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport, TxQueue

TOKEN = "s3cret-token"
MULTI = {"code": "multi_field", "message": "Bei mehreren Feldern am Spielbericht erfassen"}

GATED = [
    ("/api/score", {"team": "home", "delta": 1}),
    ("/api/penalty/add", {"team": "home", "minutes": 2}),
    ("/api/penalty/clear", {"team": "home"}),
    ("/api/penalty/edit", {"team": "home", "slot": 0, "remaining": "1:00"}),
    ("/api/misconduct/edit", {"team": "home", "row": 0, "remaining": "1:00"}),
    ("/api/misconduct/clear", {"team": "home", "row": 0}),
    ("/api/penalty/undo-release", None),
    ("/api/penalty", {"team": "home", "slot": 0, "minutes": 2}),
    ("/api/timeout", {"team": "home"}),
    ("/api/tenmin", {"team": "home", "on": True}),
    ("/api/history/x/correct", {"gs": 5}),
    ("/api/history/x/delete", None),
    ("/api/goalie", {"team": "home", "action": "empty"}),
    ("/api/goal/scorer", {"index": 0, "scorer": 7}),
]


def rig():
    eng = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(eng, "captures", trusted_hosts={"testclient"})
    return eng, TestClient(app)


def post(c, path, body):
    return c.post(path) if body is None else c.post(path, json=body)


def lock(eng, on=True):
    eng.board.game_events_locked = lambda: on


@pytest.mark.parametrize("path,body", GATED, ids=[g[0] for g in GATED])
def test_every_gated_route_answers_409_multi_field(path, body):
    eng, c = rig()
    eng.board.begin_game()
    lock(eng)
    r = post(c, path, body)
    assert r.status_code == 409 and r.json()["detail"] == MULTI


@pytest.mark.parametrize("path,body", GATED, ids=[g[0] for g in GATED])
def test_gated_routes_are_not_multi_field_when_off(path, body):
    eng, c = rig()
    eng.board.begin_game()
    r = post(c, path, body)
    assert not (r.status_code == 409 and isinstance(r.json().get("detail"), dict) and r.json()["detail"].get("code") == "multi_field")


def test_locked_routes_change_nothing():
    eng, c = rig()
    eng.board.begin_game()
    lock(eng)
    v = eng.board.version
    c.post("/api/score", json={"team": "home", "delta": 1})
    c.post("/api/penalty/add", json={"team": "home", "minutes": 2})
    assert eng.board.home.score == 0 and eng.board.version == v


def test_clock_and_horn_still_work_in_multi_field_mode():
    eng, c = rig()
    eng.board.begin_game()
    lock(eng)
    assert c.post("/api/clock/start").status_code == 200 and eng.board.clock.running
    assert c.post("/api/clock/stop").status_code == 200 and not eng.board.clock.running
    assert c.post("/api/clock/toggle").status_code == 200 and eng.board.clock.running
    assert c.post("/api/clock/toggle").status_code == 200 and not eng.board.clock.running
    assert c.post("/api/horn", json={"pattern": "short"}).status_code == 200
    d = Dispatcher(eng)
    d.run("start", {})
    assert eng.board.clock.running
    d.run("stop", {})
    assert not eng.board.clock.running
    d.run("set_clock", {"display": "5:00"})


# ---- remote commands -----------------------------------------------------------------------------------------
def remote():
    eng = Engine(MockTransport(), Scoreboard(), auto_send=False)
    sent = []
    s = Session(eng, Dispatcher(eng), TOKEN, sent.append, lambda: None)
    s.on_message(json.dumps({"type": "auth", "token": TOKEN}))
    sent.clear()
    return eng, s, sent


def ack(s, sent, name, **args):
    sent.clear()
    s.on_message(json.dumps({"type": "cmd", "id": "1", "cmd": name, "args": args}))
    return next(m for m in map(json.loads, sent) if m["type"] == "ack")


REMOTE_GATED = [("goal", {"team": "home", "delta": 1}), ("penalty_add", {"team": "home"}),
                ("penalty_edit", {"team": "home", "slot": 0, "remaining": "1:00"}), ("penalty_clear", {"team": "home"})]


@pytest.mark.parametrize("name,args", REMOTE_GATED, ids=[g[0] for g in REMOTE_GATED])
def test_every_gated_remote_command_is_refused_with_multi_field(name, args):
    eng, s, sent = remote()
    eng.board.begin_game()
    lock(eng)
    a = ack(s, sent, name, **args)
    assert a["ok"] is False and a["code"] == "multi_field" and a["error"] == MULTI["message"]
    assert eng.board.home.score == 0


def test_remote_clock_commands_work_in_multi_field_mode():
    eng, s, sent = remote()
    eng.board.begin_game()
    lock(eng)
    assert ack(s, sent, "start")["ok"] is True and eng.board.clock.running
    assert ack(s, sent, "stop")["ok"] is True and not eng.board.clock.running
    assert ack(s, sent, "set_clock", display="3:00")["ok"] is True


def test_remote_goal_works_when_off_and_ack_has_no_code():
    eng, s, sent = remote()
    eng.board.begin_game()
    a = ack(s, sent, "goal", team="home", delta=1)
    assert a["ok"] is True and "code" not in a and eng.board.home.score == 1
    assert "code" not in ack(s, sent, "goal", team="home")      # an ordinary refusal carries no code


# ---- the board shows only the time ---------------------------------------------------------------------------
def test_score_dark_blanks_score_penalty_and_period_but_the_time_shows():
    e, t, _ = make()
    e.lines["xd"] = xd = MockTransport()
    xd.tx_enabled = True
    e._tx["xd"] = TxQueue(xd, lambda d: None, e._send_failed, "tx-xd")
    e.board.begin_game()
    e.board.home.score = 3
    e.board.add_penalty("home", 2, number=17)
    e.score_dark = lambda: True
    blank_pens = tuple(protocol.encode_penalties(n, "", "") for n in ("home", "guest"))
    assert e._pen_frames() == blank_pens
    assert e.send_score() == protocol.encode_score_blank()
    e.step()
    assert wait_for(lambda: time_sent(t) and score_sent(t) and len(xd.sent) >= 2)
    time.sleep(0.1)
    e.close()
    assert score_sent(t)[-1] == protocol.encode_score_blank()
    assert xd.sent[:2] == list(blank_pens)
    assert time_sent(t)                                       # the time is still on the board
    assert time_sent(t)[-1][1:5] != b"\x3f" * 4


def test_score_and_penalties_show_when_score_dark_is_off():
    e, _t, _ = make()
    e.board.begin_game()
    e.board.home.score = 3
    e.board.add_penalty("home", 2, number=17)
    assert e.score_dark() is False
    assert e.send_score() == protocol.encode_score(3, 0, e.board.period)
    assert e._pen_frames() != tuple(protocol.encode_penalties(n, "", "") for n in ("home", "guest"))
    e.close()


# ---- presets -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key,label,minutes", [("U11_TURNIER_GRUPPE", "U11 Turnier Gruppe", 16),
                                               ("U11_TURNIER_PLATZ", "U11 Turnier Platzierung", 24)])
def test_u11_tournament_presets(key, label, minutes):
    p = PRESETS[key]
    assert (p.label, p.periods, p.period_minutes) == (label, 1, minutes)
    assert p.running_time and p.shift_horn and p.shift_interval_s == 60
    assert p.timeouts_per_team == 0 and p.overtime_minutes == 0


def test_u11_presets_apply_to_the_board_and_are_listed():
    eng, c = rig()
    keys = [p["key"] for p in c.get("/api/presets").json()]
    assert "U11_TURNIER_GRUPPE" in keys and "U11_TURNIER_PLATZ" in keys
    s = c.post("/api/preset", json={"key": "U11_TURNIER_PLATZ"}).json()
    assert eng.board.clock.period_length == 24 * 60 and eng.board.periods == 1
    assert eng.board.timeouts_per_team == 0 and eng.board.horns.shift_enabled and eng.board.horns.shift_interval_s == 60
    assert s["multi_field"] == {"on": False, "count": 1}


# ---- state() -------------------------------------------------------------------------------------------------
def test_state_multi_field_field():
    eng, c = rig()
    assert c.get("/api/state").json()["multi_field"] == {"on": False, "count": 1}
    lock(eng)
    eng.multi_field_count = lambda: 2
    assert c.get("/api/state").json()["multi_field"] == {"on": True, "count": 2}


# ---- verifier findings (PR #220) -----------------------------------------------------------------------------
SHOOTOUT = [("/api/game/shootout", None), ("/api/shootout/attempt", {"team": "home", "scored": True}),
            ("/api/shootout/undo", None), ("/api/shootout/finish", {"winner": "home"})]


@pytest.mark.parametrize("path,body", SHOOTOUT, ids=[g[0] for g in SHOOTOUT])
def test_shootout_routes_are_gated_on_a_tied_final(path, body):
    eng, c = rig()
    eng.board = finished()          # tied final after the period end
    app = create_app(eng, "captures", trusted_hosts={"testclient"})
    c = TestClient(app)
    lock(eng)
    before = (eng.board.home.score, eng.board.guest.score, eng.board.phase)
    r = post(c, path, body)
    assert r.status_code == 409 and r.json()["detail"] == MULTI
    assert (eng.board.home.score, eng.board.guest.score, eng.board.phase) == before


def test_shootout_works_when_off():
    eng, _ = rig()
    eng.board = finished()
    c = TestClient(create_app(eng, "captures", trusted_hosts={"testclient"}))
    assert c.post("/api/game/shootout").status_code == 200
    assert eng.board.phase == "shootout"


def test_timeout_cancel_stays_open_but_calling_one_is_gated():
    eng, c = rig()
    eng.board.begin_game()
    eng.board.timeouts_per_team = 1
    assert c.post("/api/timeout", json={"team": "home"}).status_code == 200 and eng.board.timeout.active
    lock(eng)
    assert c.post("/api/timeout", json={"team": "guest"}).json()["detail"] == MULTI
    r = c.post("/api/timeout/cancel")
    assert r.status_code == 200 and not eng.board.timeout.active


def test_timeout_lamps_are_dark_while_score_dark_is_on():
    e, _t, _ = make()
    e.board.begin_game()
    e.board.timeouts_per_team = 1
    e.board.call_timeout("home")        # used before the gate turned on
    e.board.timeout.cancel()
    e.board.timeout_team = None
    e.board.set_clock_display(600)
    lit = e._time_frame(time.monotonic())[0]
    assert lit == protocol.encode_time_stopped(600, 0, False, True, False)
    e.score_dark = lambda: True
    dark = e._time_frame(time.monotonic())[0]
    assert dark == protocol.encode_time_stopped(600, 0, False, False, False)
    e.close()


def test_one_predicate_drives_key_gate_darkness_and_state():
    e, _t, _ = make()
    assert e.score_dark() is False
    e.board.game_events_locked = lambda: True
    assert e.score_dark() is True and e.state()["multi_field"]["on"] is True
    assert e.send_score() == protocol.encode_score_blank()
    e.close()


def test_the_refusal_is_decided_inside_the_board_lock():
    """Every gated HTTP route (the 14 of GATED plus the 4 shootout routes) checks while it holds the board lock."""
    eng, c = rig()
    eng.board.begin_game()
    owned = []
    real = eng.board.refuse_game_events
    eng.board.refuse_game_events = lambda what: (owned.append(eng.board.lock._is_owned()), real(what))
    routes = GATED + SHOOTOUT
    for path, body in routes:
        before = len(owned)
        post(c, path, body)
        assert len(owned) == before + 1, path           # the route reached its gate exactly once
    assert len(owned) == len(routes) == 18 and all(owned)


def test_remote_refusal_is_decided_inside_the_board_lock():
    eng, s, sent = remote()
    eng.board.begin_game()
    owned = []
    real = eng.board.refuse_game_events
    eng.board.refuse_game_events = lambda what: (owned.append(eng.board.lock._is_owned()), real(what))
    for name, args in REMOTE_GATED:
        before = len(owned)
        ack(s, sent, name, **args)
        assert len(owned) == before + 1, name
    assert len(owned) == 4 and all(owned)


def test_running_shootout_is_frozen_when_the_gate_turns_on():
    eng, _ = rig()
    eng.board = finished()
    c = TestClient(create_app(eng, "captures", trusted_hosts={"testclient"}))
    assert c.post("/api/game/shootout").status_code == 200
    assert c.post("/api/shootout/attempt", json={"team": "home", "scored": True}).status_code == 200
    b = eng.board
    before = (b.home.score, b.guest.score, b.phase, b.shootout_winner, list(b.shootout_attempts["home"]))
    lock(eng)
    for path, body in SHOOTOUT:
        r = post(c, path, body)
        assert r.status_code == 409 and r.json()["detail"] == MULTI, path
    assert (b.home.score, b.guest.score, b.phase, b.shootout_winner, list(b.shootout_attempts["home"])) == before
    lock(eng, False)                      # and it carries on once the gate is off
    assert post(c, "/api/shootout/finish", {"winner": "home"}).status_code == 200
    assert b.shootout_winner == "home"


def test_effects_are_refused_in_multi_field_mode_and_play_when_off():
    eng, c = rig()
    c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
    lock(eng)
    r = c.post("/api/effects/play", json={"name": "blink"})
    assert r.status_code == 409 and r.json()["detail"] == MULTI and eng.effects.current is None
    lock(eng, False)
    assert c.post("/api/effects/play", json={"name": "blink"}).status_code == 200
    eng.effects.stop()
