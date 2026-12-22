"""The local journal (stadionuhr/journal.py): one entry per action in
game seconds, none for a refused or empty action, suj_ + ULID ids, gapless seq per epoch, torn last line dropped."""
import json
import re

import pytest
from guard_answer import OperatorClient as TestClient

from stadionuhr.engine import Engine
from stadionuhr.journal import Journal, Ulid, attach, game_seconds, relay_entry
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

ULID = re.compile(r"^suj_[0-9A-HJKMNP-TV-Z]{26}$")


def rig(tmp_path, wall_ok=False):
    b = Scoreboard()
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5, wall_ok=lambda: wall_ok)
    attach(b, j)
    return b, j


def types(j):
    return [e["type"] for e in j.since()]


def test_ulids_are_crockford_and_strictly_increasing():
    u = Ulid(lambda: 1_795_543_261.0)
    ids = [u() for _ in range(500)]
    assert all(re.match(r"^[0-9A-HJKMNP-TV-Z]{26}$", i) for i in ids)
    assert ids == sorted(ids) and len(set(ids)) == 500


def test_game_seconds_count_up_over_periods_and_overtime():
    b = Scoreboard()
    b.period = 2
    b.clock.set_elapsed(754.6)
    assert game_seconds(b) == (1954, 754.6)
    b.clock.count_down = True                      # the display direction never changes game seconds
    assert game_seconds(b)[0] == 1954
    b.period, b.overtime_active, b._regular_length = 4, True, 1200.0
    b.clock.period_length = 300.0
    b.clock.set_elapsed(30)
    assert game_seconds(b)[0] == 3 * 1200 + 30


def test_one_entry_per_action_in_game_order(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    b.start_clock()
    b.clock.set_elapsed(312.0)
    b.stop_clock()
    b.stop_clock()                                  # already stopped: nothing new
    b.goal("home")
    b.add_penalty("guest", 2, number=17)
    b.end_period()
    assert types(j) == ["pregame.begin", "period.start", "clock.run", "clock.run", "goal.mark", "penalty.start",
                        "period.end"]
    es = j.since()
    assert [e["seq"] for e in es] == list(range(1, 8)) and all(ULID.match(e["id"]) for e in es)
    goal = es[4]
    assert goal["gs"] == 312 and goal["period"] == 1 and goal["body"] == {"team": "home"}
    assert es[5]["body"] == {"team": "guest", "minutes": 2, "number": 17, "kind": "2", "queued": False}
    assert es[6]["gs"] == 1200 and es[6]["body"] == {"period": 1}
    assert es[0]["wall"] == "2026-11-24T18:01:01.500Z" and es[0]["wall_ok"] is False
    b.start_clock()                                 # START in the break: the next period starts
    assert types(j)[-2:] == ["period.start", "clock.run"] and j.since()[-1]["period"] == 2 and j.since()[-1]["gs"] == 1200


def test_refused_and_empty_actions_write_nothing(tmp_path):
    b, j = rig(tmp_path)
    with pytest.raises(ValueError):
        b.start_overtime()                          # not after the game
    b.begin_game()
    b.begin_game()                                  # a repeat changes nothing
    assert types(j) == ["pregame.begin"]
    b.period = 3
    b.end_period()
    b.goal("home")                                  # a tie decided after the last period end: the game ends
    assert types(j)[-3:] == ["period.end", "goal.mark", "game.end"]
    b2, j2 = rig(tmp_path / "x")
    b2.begin_game()
    b2.period = 3
    b2.goal("home")
    b2.end_period()
    assert types(j2)[-2:] == ["period.end", "game.end"]
    n = len(j2.since())
    b2.start_clock()                                # final: no clock, no entry
    b2.end_period()
    assert len(j2.since()) == n


def test_a_new_game_starts_the_next_epoch(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    first = j.epoch
    b.reset()
    assert j.epoch == first + 1 and j.seq == 0 and j.since() == []
    b.begin_game()
    assert j.since()[0]["seq"] == 1 and j.since()[0]["epoch"] == first + 1
    assert (tmp_path / "journal" / f"{first}.jsonl").exists()


def test_restart_keeps_the_journal_and_a_torn_line_is_dropped(tmp_path):
    b, j = rig(tmp_path)
    b.begin_game()
    b.start_clock()
    path = j.path()
    good = path.read_bytes()
    path.write_bytes(good + b'{"id": "suj_torn", "seq"')          # power cut mid-line
    j2 = Journal(tmp_path)
    assert [e["seq"] for e in j2.since()] == [1, 2, 3] and j2.epoch == j.epoch
    assert path.read_bytes() == good                               # earlier lines untouched
    b2 = Scoreboard()
    attach(b2, j2)
    b2.goal("guest")
    assert j2.since()[-1]["seq"] == 4
    lines = path.read_text().splitlines()
    assert len(lines) == 4 and json.loads(lines[-1])["type"] == "goal.mark"


def test_relay_frame_of_period_start(tmp_path):
    b, j = rig(tmp_path, wall_ok=True)
    b.start_clock()
    e = next(x for x in j.since() if x["type"] == "period.start")
    f = relay_entry(e)
    assert f["t"] == "entry" and f["id"] == e["id"] and f["seq"] == e["seq"] and f["epoch"] == e["epoch"]
    assert f["body"]["period"] == 1 and f["body"]["gs"] == 0 and re.match(r"^\d\d:\d\d$", f["body"]["wallClock"])
    assert relay_entry({**e, "wall_ok": False})["body"] == {"period": 1, "gs": 0}
    assert relay_entry(next(x for x in j.since() if x["type"] == "clock.run")) is None


def test_api_routes_write_entries_and_refusals_do_not(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        assert c.post("/api/score", json={"team": "home", "delta": 1}).status_code == 409    # pregame: refused
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/clock/start").raise_for_status()
        c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
        c.post("/api/timeout", json={"team": "guest"}).raise_for_status()
        c.post("/api/timeout/cancel").raise_for_status()
        r = c.get("/api/journal").json()
        assert [e["type"] for e in r["entries"]] == ["pregame.begin", "period.start", "clock.run", "clock.run",
                                                     "goal.mark", "timeout", "timeout.cancel"]   # the goal stopped it (#355)
        assert c.get("/api/state").json()["journal"]["seq"] == 7
        assert [e["seq"] for e in c.get("/api/journal", params={"after": 5}).json()["entries"]] == [6, 7]
        c.post("/api/reset").raise_for_status()
        assert c.get("/api/journal").json()["entries"] == []
