"""#428: the engine loop (Engine.run) publishes the state on the event loop, and the state reads the team library
(server.py add_team_info). A team save holds the library lock while it writes teams.json; the state reads the library's
last saved entries without that lock (TeamLibrary.view), so the loop keeps stepping during the write and a goal from another
device is on the board at once."""
import threading
import time

import pytest
from test_abort_game_233 import make

from stadionuhr import teams

HOLD_S = 5.0          # the longest the test holds the file write


def test_428_ac1_the_engine_loop_steps_and_a_goal_lands_while_a_team_save_writes(tmp_path, monkeypatch):
    engine, _t, c = make(tmp_path)
    with c:
        for side, name in (("home", "EV Nordstadt"), ("guest", "EC Südhafen")):
            c.post(f"/api/team/{side}", json={"name": name}).raise_for_status()
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/clock/start").raise_for_status()
        steps = [0]
        real_step = engine.step

        def step(*a, **k):
            steps[0] += 1
            return real_step(*a, **k)
        monkeypatch.setattr(engine, "step", step)
        at_write, go_on, seen = threading.Event(), threading.Event(), {}
        real_write = teams.atomic_write_json

        def held_write(path, data, *a, **k):
            if str(path).endswith("teams.json") and not go_on.is_set():
                at_write.set()
                go_on.wait(HOLD_S)
                seen["written"] = True
            return real_write(path, data, *a, **k)
        monkeypatch.setattr(teams, "atomic_write_json", held_write)

        def save():
            seen["save"] = c.post("/api/team/home", json={"name": "ESC Westufer"}).status_code

        def goal():
            seen["goal"] = c.post("/api/score", json={"team": "guest", "delta": 1}).status_code
        saver = threading.Thread(target=save, daemon=True)
        saver.start()
        try:
            assert at_write.wait(HOLD_S), "the team save reaches its file write"
            time.sleep(0.4)                       # the loop publishes at least every 0.2 s: it has read the library by now
            n0 = steps[0]
            other = threading.Thread(target=goal, daemon=True)
            other.start()
            end = time.monotonic() + 2.0
            while time.monotonic() < end and not (engine.board.guest.score == 1 and steps[0] - n0 >= 10):
                time.sleep(0.02)
            stepped, score, writing = steps[0] - n0, engine.board.guest.score, "written" not in seen
            other.join(2.0)
            answered = seen.get("goal")
        finally:
            go_on.set()
            saver.join(HOLD_S)
        assert writing, "the save was still at its file write"
        assert stepped >= 10, f"the engine loop stepped {stepped} times in 2 s while the team was written"
        assert score == 1, "the goal from the other device is on the board while the team is written"
        assert answered == 200, "the goal is answered while the team is written"
        assert seen["save"] == 200
        s = c.get("/api/state").json()
        assert s["home"]["name"] == "ESC Westufer" and s["home"]["club_id"], "the saved club is in the state afterwards"


def test_428_ac1_the_view_changes_only_after_a_successful_write(tmp_path, monkeypatch):
    """The state reads the view without the lock: it must never show a change the card did not take (the write fails, the
    entries are rolled back, the view is the one of the last save)."""
    lib = teams.TeamLibrary(tmp_path / "teams.json")
    lib.remember("EV Nordstadt", color="#123456")
    before = lib.view()

    def no_card(*_a, **_k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(teams, "atomic_write_json", no_card)
    with pytest.raises(teams.LibraryUnavailable):
        lib.remember("ESC Westufer", color="#00ff00")
    assert lib.view() is before
    assert before.key_for("ESC Westufer") is None and before.key_for("EV Nordstadt")
    assert lib.key_for("ESC Westufer") is None                  # rolled back under the lock too
