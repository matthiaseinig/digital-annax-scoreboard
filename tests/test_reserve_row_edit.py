"""#121: the reserve row (a waiting penalty) is edited and ended like rows 1 and 2, named by its stable ``pid``.

The board takes ``pid`` on edit_penalty and clear_penalty (and the API on /api/penalty/edit and /api/penalty/clear) next to
the slot, which keeps working as before. A pid action is a recorded penalty action like a slot edit (#71): a clock set back
before it undoes it, a set forward does it again, and a replay finds the penalty by its pid wherever it is then. The relay
gets what it gets for a slot edit: penalty.correct (number) and penalty.end, both by the target of the penalty's
penalty.start; a time edit of a waiting penalty carries no row ends (it has none yet) and sends nothing on its own.
"""
import json

import pytest
from fastapi.testclient import TestClient
from ho_relay_wire import parse_entry_input

from stadionuhr.engine import Engine
from stadionuhr.journal import Journal, attach, relay_entry
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.test_clock_set_penalties import pens, played, sec


def three(b, side="home", numbers=(1, 2, 3), **kw):
    for n in numbers:
        b.add_penalty(side, 2, n, **kw)
    q = b.team(side).queue
    return q[0].pid if q else None


def waiting(b, side="home"):
    return [(p.number, sec(p.remaining), sec(p.length)) for p in b.team(side).queue]


# ---- the board ----------------------------------------------------------------------------------------------------
def test_edit_number_name_hold_of_a_waiting_penalty():
    b = Scoreboard()
    pid = three(b)
    b.edit_penalty("home", number=33, set_number=True, pid=pid)
    b.edit_penalty("home", name="Meier", pid=pid)
    b.edit_penalty("home", hold=True, pid=pid)
    q = b.home.queue[0]
    assert (q.number, q.name, q.hold, q.pid) == (33, "Meier", True, pid)
    assert pens(b) == [(1, 120), (2, 120)]                       # the running rows are untouched
    snap = b.snapshot()["home"]["queued_penalties"][0]
    assert (snap["number"], snap["name"], snap["hold"], snap["pid"]) == (33, "Meier", True, list(pid))
    assert b._replay_matches()


def test_a_time_edit_of_a_waiting_penalty_changes_only_the_remaining_time_and_does_not_count():
    b = Scoreboard()
    pid = three(b)
    b.edit_penalty("home", remaining=300, pid=pid)
    assert waiting(b) == [(3, 300, 120)]                          # only the remaining time; the length stays
    b.edit_penalty("home", adjust=-60, pid=pid)
    assert waiting(b) == [(3, 240, 120)]
    played(b, 60)
    assert waiting(b) == [(3, 240, 120)]                          # it does not count while it waits
    assert pens(b) == [(1, 60), (2, 60)]
    assert b._replay_matches()


def test_a_waiting_penalty_moves_up_with_its_edited_time_and_number():
    b = Scoreboard()
    pid = three(b)
    b.edit_penalty("home", remaining=300, number=33, set_number=True, pid=pid)
    b.clear_penalty("home", 0)                                    # a slot frees: the edited one moves up
    assert pens(b) == [(33, 300), (2, 120)] and b.home.queue == []
    assert b.home.penalties[0].pid == pid


def _edited_then_pp_goal(via_queue):
    b = Scoreboard()
    pid = three(b)
    if via_queue:
        b.edit_penalty("home", remaining=150, pid=pid)          # 2:30 on the waiting one
    else:
        b.edit_penalty("home", slot=1, remaining=150)           # 2:30 on a running one
    b.clear_penalty("home", 0)                                  # a slot frees: the waiting one moves up
    lengths = sorted(p.length for p in b.home.penalties if p.active)
    b.goal("guest")                                             # power-play goal against the short-handed team
    return b, lengths


def test_queue_edited_and_slot_edited_penalties_are_released_identically_by_a_pp_goal():
    q, q_len = _edited_then_pp_goal(True)
    s, s_len = _edited_then_pp_goal(False)
    assert q_len == s_len == [120, 120]                           # a time edit never changes the length
    for b in (q, s):
        assert len([p for p in b.home.penalties if p.active]) == 1            # one minor released
        assert [sec(p.remaining) for p in b.home.penalties if p.active] == [150]   # the edited one still counts
    assert q._replay_matches() and s._replay_matches()


def test_a_waiting_penalty_moves_up_at_the_expiry_with_its_edited_time():
    b = Scoreboard()
    pid = three(b)
    b.edit_penalty("home", remaining=300, pid=pid)
    played(b, 130)                                                # 1 and 2 ran out at 120: 3 counts from there
    assert pens(b) == [(3, 290), None] and b.home.penalties[0].pid == pid
    assert b._replay_matches()


@pytest.mark.parametrize("how", ["clear", "zero", "adjust"])
def test_delete_a_waiting_penalty(how):
    b = Scoreboard()
    pid = three(b, numbers=(1, 2, 3, 4))
    if how == "clear":
        b.clear_penalty("home", pid=pid)
    elif how == "zero":
        b.edit_penalty("home", remaining=0, pid=pid)
    else:
        b.edit_penalty("home", adjust=-600, pid=pid)
    assert [p.number for p in b.home.queue] == [4] and pens(b) == [(1, 120), (2, 120)]
    assert b._replay_matches()


def test_delete_a_waiting_2_plus_2_removes_both_minors():
    b = Scoreboard()
    three(b, numbers=(1, 2))
    b.add_penalty("home", 2, 9, double=True)
    b.clear_penalty("home", pid=b.home.queue[0].pid)
    assert b.home.queue == []


def test_a_pid_of_a_running_penalty_edits_its_slot_like_the_slot_does():
    a, b = Scoreboard(), Scoreboard()
    three(a)
    three(b)
    a.edit_penalty("home", 1, adjust=-30, number=7, set_number=True)
    b.edit_penalty("home", adjust=-30, number=7, set_number=True, pid=b.home.penalties[1].pid)
    assert pens(a) == pens(b) == [(1, 120), (7, 90)]
    b.clear_penalty("home", pid=b.home.penalties[1].pid)
    assert pens(b) == [(1, 120), (3, 120)]                        # the queue moves up as for a slot clear


def test_an_unknown_pid_and_bad_targets_are_refused_and_change_nothing():
    b = Scoreboard()
    three(b)
    v = b.version
    with pytest.raises(ValueError):
        b.edit_penalty("home", number=5, set_number=True, pid=(999, 1))
    with pytest.raises(ValueError):
        b.clear_penalty("home", pid=(999, 1))
    with pytest.raises(ValueError):
        b.edit_penalty("home", 0, number=5, set_number=True, pid=b.home.queue[0].pid)
    with pytest.raises(ValueError):
        b.edit_penalty("home", number=5, set_number=True)
    assert b.version == v and b._pen_actions[-1].op == "add_penalty"


def test_the_slot_path_records_exactly_as_before():
    b = Scoreboard()
    three(b)
    b.edit_penalty("home", 0, number=9, set_number=True)
    b.clear_penalty("home", 1)
    assert "pid" not in b._pen_actions[-2].kw and b._pen_actions[-1].kw == {"team": "home", "slot": 1}
    assert b._pen_actions[-2].guard[0] == "slot"


# ---- replay (#71): a clock set back before or after the edit ------------------------------------------------------
def test_a_set_back_before_the_edit_undoes_it_and_forward_does_it_again():
    b = Scoreboard()
    pid = three(b)
    played(b, 30)
    b.edit_penalty("home", remaining=300, number=33, set_number=True, pid=pid)
    b.set_clock_display(20)                                       # before the edit
    assert waiting(b) == [(3, 120, 120)]
    b.set_clock_display(40)                                       # after it again
    assert waiting(b) == [(33, 300, 120)] and b.home.queue[0].pid == pid
    b.set_clock_display(35)                                       # back, but still after the edit
    assert waiting(b) == [(33, 300, 120)]
    assert b._replay_matches()


def test_replay_of_a_queued_time_edit_before_and_after_the_move_up():
    b = Scoreboard()
    pid = three(b)
    played(b, 30)
    b.edit_penalty("home", remaining=150, pid=pid)
    assert waiting(b) == [(3, 150, 120)]
    b.set_clock_display(130)                                      # past the move up at 120: 10 s counted of 150
    assert pens(b) == [(3, 140), None] and b.home.penalties[0].length == 120 and b.home.queue == []
    assert b._replay_matches()
    b.set_clock_display(60)                                       # back before the move up: waiting, edited, length kept
    assert waiting(b) == [(3, 150, 120)]
    assert b._replay_matches()
    b.set_clock_display(10)                                       # before the edit
    assert waiting(b) == [(3, 120, 120)]
    b.set_clock_display(130)                                      # forward again: the edit is done again
    assert pens(b) == [(3, 140), None] and b.home.penalties[0].length == 120
    assert b._replay_matches()


def test_a_set_forward_past_the_move_up_runs_the_edited_penalty():
    b = Scoreboard()
    pid = three(b)
    played(b, 30)
    b.edit_penalty("home", remaining=300, number=33, set_number=True, pid=pid)
    b.set_clock_display(200)                                      # 1 and 2 end at 120, 33 counts from there
    assert pens(b) == [(33, 220), None] and b.home.queue == []
    b.set_clock_display(100)                                      # back: it waits again, edited
    assert waiting(b) == [(33, 300, 120)] and pens(b) == [(1, 20), (2, 20)]
    b.set_clock_display(10)                                       # before the edit: as entered
    assert waiting(b) == [(3, 120, 120)]
    assert b._replay_matches()


def test_a_delete_of_a_waiting_penalty_replays_and_set_back_brings_it_back():
    b = Scoreboard()
    pid = three(b)
    played(b, 30)
    b.clear_penalty("home", pid=pid)
    b.set_clock_display(20)
    assert waiting(b) == [(3, 120, 120)]
    b.set_clock_display(200)                                      # the delete happens again at 30: 3 never starts
    assert pens(b) == [None, None] and b.home.queue == []
    assert b._replay_matches()


def test_a_pid_edit_finds_the_penalty_in_its_slot_when_a_replay_moved_it_up_earlier():
    b = Scoreboard()
    pid = three(b)
    played(b, 30)
    b.edit_penalty("home", number=33, set_number=True, pid=pid)   # recorded at 30 while it waits
    b.set_clock_display(10)
    b.clear_penalty("home", 0)                                    # entered at 10: 3 moves up before the edit's time
    b.set_clock_display(40)
    assert pens(b) == [(33, 90), (2, 80)]                         # the edit still reaches it, now in its slot
    assert b._replay_matches()


# ---- autosave (format v1 unchanged) ------------------------------------------------------------------------------
def test_an_edited_waiting_penalty_survives_autosave():
    b = Scoreboard()
    pid = three(b)
    b.edit_penalty("home", remaining=300, number=33, set_number=True, name="Meier", pid=pid)
    saved = json.loads(json.dumps(b.export_state()))
    assert saved["version"] == 1 and "pid" not in json.dumps(saved)
    # #387 added "stop" (the stoppage of the entry, so a resume pairs coincidental penalties like before): extended on purpose
    assert list(saved["home"]["queue"][0]) == ["number", "remaining", "length", "hold", "follow", "name", "chain", "at", "period",
                                               "stop"]
    b2 = Scoreboard()
    b2.import_state(saved)
    assert waiting(b2) == [(33, 300, 120)] and b2.home.queue[0].name == "Meier"
    new = b2.home.queue[0].pid                                    # a restore gives new ids; the new one works
    b2.clear_penalty("home", pid=new)
    assert b2.home.queue == []


# ---- journal and relay (tk.v2 mapping) ----------------------------------------------------------------------------
def rig(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path / "data", wall=lambda: 1_795_543_261.5, wall_ok=lambda: False)
    attach(b, j)
    b.begin_game()
    b.start_clock()
    return b, j


def frames(j):
    out = []
    for e in j.since():
        f = relay_entry(e)
        if f is None or f["type"] in ("period.start", "period.end"):
            continue
        ok, got = parse_entry_input(f, 2)
        assert ok, (got, f)
        out.append(f)
    return out


def test_relay_number_edit_and_delete_of_a_waiting_penalty(tmp_path):
    b, j = rig(tmp_path)
    b.clock.set_elapsed(10)
    three(b, "guest", (1, 2, 3, 4))
    p1, _p2, p3, p4 = frames(j)
    assert (p3["body"]["queued"], p4["body"]["queued"]) == (True, True)
    b.clock.set_elapsed(20)
    pid3, pid4 = (p.pid for p in b.guest.queue)
    b.edit_penalty("guest", number=33, set_number=True, pid=pid3)
    b.edit_penalty("guest", remaining=300, pid=pid3)               # no row end while it waits: nothing goes out
    b.edit_penalty("guest", name="Meier", pid=pid3)                # nothing the relay carries
    b.clear_penalty("guest", pid=pid4)
    b.clear_penalty("guest", 0)                                    # 33 moves up
    b.edit_penalty("guest", 0, adjust=-60)                         # now it has a row end, by the slot as before
    b.edit_penalty("guest", remaining=0, pid=pid3)
    got = [(f["type"], f["body"]) for f in frames(j)[4:]]
    assert got == [
        ("penalty.correct", {"target": p3["id"], "gs": 20, "number": 33}),
        ("penalty.end", {"target": p4["id"], "gs": 20}),
        ("penalty.end", {"target": p1["id"], "gs": 20}),
        ("penalty.correct", {"target": p3["id"], "gs": 20, "rowEnds": [20 + 300 - 60]}),
        ("penalty.end", {"target": p3["id"], "gs": 20})]
    lines = [e for e in j.since() if e["type"] in ("penalty.correct", "penalty.clear")]
    assert [e["body"].get("pid") for e in lines] == [list(pid3)] * 3 + [list(pid4), None, None, list(pid3)]
    assert all("pid" not in e["body"] for e in lines if e["body"].get("slot") is not None)


def test_relay_a_pid_edit_of_a_running_penalty_sends_what_the_slot_edit_sends(tmp_path):
    a, ja = rig(tmp_path / "a")
    b, jb = rig(tmp_path / "b")
    for board in (a, b):
        board.clock.set_elapsed(10)
        three(board, "guest", (1, 2))
        board.clock.set_elapsed(20)
    a.edit_penalty("guest", 1, adjust=30, number=8, set_number=True)
    b.edit_penalty("guest", adjust=30, number=8, set_number=True, pid=b.guest.penalties[1].pid)
    a.clear_penalty("guest", 1)
    b.clear_penalty("guest", pid=b.guest.penalties[1].pid)
    strip = lambda fs: [(f["type"], {k: v for k, v in f["body"].items() if k != "target"}) for f in fs[2:]]
    assert strip(frames(ja)) == strip(frames(jb)) == [
        ("penalty.correct", {"gs": 20, "number": 8, "rowEnds": [20 + 120 + 30]}), ("penalty.end", {"gs": 20})]


def test_relay_an_unknown_pid_writes_no_line(tmp_path):
    b, j = rig(tmp_path)
    three(b, "guest")
    n = len(j.since())
    with pytest.raises(ValueError):
        b.clear_penalty("guest", pid=(999, 1))
    assert len(j.since()) == n


# ---- the API ------------------------------------------------------------------------------------------------------
@pytest.fixture
def client(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        c.post("/api/pregame/begin").raise_for_status()
        for n in (1, 2, 3):
            c.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": n}).raise_for_status()
        yield c


def test_api_edit_and_clear_by_pid(client):
    pid = client.get("/api/state").json()["home"]["queued_penalties"][0]["pid"]
    s = client.post("/api/penalty/edit", json={"team": "home", "pid": pid, "remaining": "5:00", "number": 33,
                                               "set_number": True}).json()
    q = s["home"]["queued_penalties"]
    assert [(p["number"], p["remaining"], p["length"]) for p in q] == [(33, 300, 120)]
    assert [p["number"] for p in s["home"]["penalties"]] == [1, 2]
    s = client.post("/api/penalty/clear", json={"team": "home", "pid": pid}).json()
    assert s["home"]["queued"] == 0 and s["home"]["queued_penalties"] == []
    r = client.post("/api/penalty/clear", json={"team": "home", "pid": pid})
    assert r.status_code == 409                                    # it is gone: a stale panel gets a clear answer
    assert client.post("/api/penalty/edit", json={"team": "home", "pid": pid, "number": 3, "set_number": True}).status_code == 409


def test_api_slot_calls_are_unchanged_and_targets_are_checked(client):
    s = client.post("/api/penalty/edit", json={"team": "home", "slot": 1, "number": 7, "set_number": True}).json()
    assert [p["number"] for p in s["home"]["penalties"]] == [1, 7]
    s = client.post("/api/penalty/clear", json={"team": "home", "slot": 0}).json()
    assert [p["number"] for p in s["home"]["penalties"]] == [3, 7] and s["home"]["queued"] == 0
    s = client.post("/api/penalty/clear", json={"team": "home"}).json()     # no target: the least time, as before
    assert sum(p["remaining"] > 0 for p in s["home"]["penalties"]) == 1
    assert client.post("/api/penalty/edit", json={"team": "home", "number": 7, "set_number": True}).status_code == 400
    assert client.post("/api/penalty/edit", json={"team": "home", "slot": 0, "pid": [1, 1]}).status_code == 400
    assert client.post("/api/penalty/clear", json={"team": "home", "slot": 0, "pid": [1, 1]}).status_code == 400
    assert client.post("/api/penalty/edit", json={"team": "home", "pid": [1], "number": 7}).status_code == 422
