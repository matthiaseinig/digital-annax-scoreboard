"""#397: a restart ends a practice ("Übungsmodus"). A practice is never saved (#229), so after a restart nothing of it is left
but its label; a real game begun under that label would not be saved and its journal would be deleted. The practice ends at
the server's start: its journal and its label. Its "Tafel nicht ansteuern" stays until a real game is resumed or begun (#518,
owner decisions D18 and D21; tests/test_practice_mute_518.py). The stored real game stays. A hockey-online test game goes on
as before, and an update's restart brings a practice back as a practice (tests/test_update_resume.py)."""
import errno
import json

import pytest
from ho_fakes import PUBLIC_ID, snapshot
from ho_relay_fakes import wait_for
from test_practice_save_229 import (  # noqa: F401 (a fixture)
    app,
    ok,
    pointer_fails,
    practise,
    saved_again,
    stored_game,
    waiting,
)

import stadionuhr.journal as journal_module


def practice_journals(data):
    return list((data / "ho" / "test" / "journal").glob("*.jsonl"))


def test_397_ac1_a_game_begun_after_a_restart_in_a_practice_is_a_real_one(waiting):  # noqa: F811
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        ok(c, "/api/ho/board-mute", {"on": True})
        assert practice_journals(data)
    engine, c = app(data)
    with c:
        s = c.get("/api/state").json()
        assert s["journal"]["test"] is None and s["pristine"] and s["pregame"]["active"]
        assert s["board_mute"] is True and engine.board_mute is True       # the mute stays (#518)
        assert practice_journals(data) == []
        assert json.loads((data / "journal" / "current.json").read_text())["test"] is None
        assert (data / "game.json").read_bytes() == stored
        saved = c.get("/api/game/saved").json()
        assert saved["home"] == 2 and saved["on_board"] is False             # still offered
        epoch = s["journal"]["epoch"]
        assert ok(c, "/api/pregame/begin")["board_mute"] is False             # a real game on the fresh board: lit (D21)
        ok(c, "/api/clock/start")
        wait_for(lambda: (g := stored_game(data)) is not None and g != json.loads(stored), what="the new game is saved")
        saved_again(c, engine, data)
        assert c.post("/api/ho/test/end").status_code == 409                  # nothing to end: it is no test
    lines = [json.loads(x) for x in (data / "journal" / f"{epoch}.jsonl").read_text("utf-8").splitlines()]
    assert "period.start" in [e["type"] for e in lines], "the game is in the real journal"


@pytest.mark.parametrize("card", ["no pointer", "nothing", "broken end"])
def test_397_ac1_a_card_that_takes_no_writes_at_the_start_never_stops_it(waiting, monkeypatch, card):  # noqa: F811
    """The server starts, the stored game stays, the board stays muted (#518), and a game begun there is saved once the card
    takes it; also after that game was aborted and the next one began."""
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        ok(c, "/api/ho/board-mute", {"on": True})
    with monkeypatch.context() as m:
        if card == "no pointer":
            pointer_fails(m)
        elif card == "nothing":
            def fails(*_a, **_k):
                raise OSError(errno.EROFS, "Read-only file system")
            m.setattr(journal_module, "atomic_write_json", fails)
            m.setattr("stadionuhr.engine.atomic_write_json", fails)
            m.setattr(journal_module.Path, "unlink", fails)
        else:
            def broken(*_a, **_k):
                raise RuntimeError("end failed")
            m.setattr("stadionuhr.ho.service.HoService.end_test", broken)
        engine, c = app(data)
        c.__enter__()
    try:
        assert (data / "game.json").read_bytes() == stored and engine.board_mute is True    # (#518)
        assert c.get("/api/state").json()["board_mute"] is True
        assert c.get("/api/game/saved").json()["home"] == 2
        assert ok(c, "/api/pregame/begin")["board_mute"] is False and engine.board_mute is False     # (D21)
        ok(c, "/api/clock/start")
        saved_again(c, engine, data)
        with monkeypatch.context() as m:
            pointer_fails(m)
            ok(c, "/api/game/abort")
        ok(c, "/api/pregame/begin")
        ok(c, "/api/score", {"team": "home", "value": 4})
        wait_for(lambda: (stored_game(data) or {}).get("home", {}).get("score") == 4, what="the next game is saved")
    finally:
        c.__exit__(None, None, None)


def test_397_a_hockey_online_test_game_goes_on_after_a_restart(tmp_path, monkeypatch):
    import test_practice_save_229 as base
    fake = base.FakeHo()
    fake.live[PUBLIC_ID] = snapshot()
    monkeypatch.setattr(base, "FakeHo", lambda: fake)
    engine, c = app(tmp_path)
    with c:
        before = ok(c, "/api/ho/game", {"ref": PUBLIC_ID, "test": True})
        ok(c, "/api/ho/board-mute", {"on": True})
        ok(c, "/api/pregame/begin", {"override": True})
        ok(c, "/api/score", {"team": "home", "value": 3})
        engine.autosave(force=True)
    engine, c = app(tmp_path)
    with c:
        s = c.get("/api/state").json()
        assert s["journal"]["test"] == "manual-test" and s["journal"]["epoch"] == before["journal"]["epoch"]
        assert s["ho"]["test"] == "manual-test" and s["board_mute"] is True
        assert ok(c, "/api/game/restore")["home"]["score"] == 3                # saved and resumed as a test, as before
        assert c.get("/api/state").json()["journal"]["test"] == "manual-test"
