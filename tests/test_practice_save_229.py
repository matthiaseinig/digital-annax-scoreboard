"""#229: a practice ("Übungsmodus", /api/practice/start) never writes the stored game and never removes it. Real games are
played with this: the stored game of an interrupted real game is the only way back to it. So while a practice is on the
board every save (the running autosave, a forced one, the shutdown, an update's resume) leaves game.json byte for byte as
it is, also in the moment between the end of the practice's journal and the reset of the board. "Spiel fortsetzen" ends a
practice and brings back the real game with its own clock, score and penalties, and the real game is saved again."""
import errno
import json
import pathlib
import shutil
import threading

import pytest
from guard_answer import OperatorClient as TestClient
from ho_fakes import FakeHo
from ho_relay_fakes import wait_for

import stadionuhr.journal as journal_module
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

REAL_CLOCK = 450.0        # shown seconds of the stored real game


def app(data):
    """A server on the data folder ``data``; the autosave is due at every step, also while only the clock runs."""
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False, autosave_interval_s=0.0)
    engine.AUTOSAVE_RUNNING_S = 0.0
    c = TestClient(create_app(engine, data / "captures", data_dir=data, trusted_hosts={"testclient"}, ho_http=FakeHo()))
    return engine, c


def ok(c, path, body=None):
    r = c.post(path, json=body or {})
    assert r.status_code == 200, f"{path}: {r.status_code} {r.text}"
    return r.json()


def real_game(c, engine):
    """A real game in period 2, stopped: home 2, guest 1, a guest penalty with time left. Saved."""
    ok(c, "/api/pregame/begin")
    ok(c, "/api/period", {"value": 2})
    ok(c, "/api/score", {"team": "home", "value": 2})
    ok(c, "/api/score", {"team": "guest", "value": 1})
    ok(c, "/api/clock", {"seconds": REAL_CLOCK})
    ok(c, "/api/penalty/add", {"team": "guest", "number": 12, "minutes": 2, "double": False, "name": "", "misconduct": False})
    engine.autosave(force=True)


def game_of(engine):
    b = engine.board
    p = b.guest.penalties[0]
    return (b.period, round(b.clock.display_seconds(), 2), b.home.score, b.guest.score, p.number, round(p.remaining, 1))


REAL = (2, REAL_CLOCK, 2, 1, 12, 120.0)


@pytest.fixture
def waiting(tmp_path):
    """The stored real game after a restart: (data folder, the bytes of its game.json)."""
    engine, c = app(tmp_path)
    with c:
        real_game(c, engine)
    stored = (tmp_path / "game.json").read_bytes()
    assert json.loads(stored)["home"]["score"] == 2
    return tmp_path, stored


def practise(c, engine):
    """A practice under way: its clock ran, it has a goal and a penalty, the clock still runs."""
    assert ok(c, "/api/practice/start")["journal"]["test"] == "practice"
    ok(c, "/api/pregame/begin")
    ok(c, "/api/score", {"team": "home", "value": 7})
    ok(c, "/api/penalty/add", {"team": "home", "number": 99, "minutes": 5, "double": False, "name": "", "misconduct": False})
    ok(c, "/api/clock/start")
    wait_for(lambda: engine.board.clock.elapsed() > 0.2, what="the practice clock runs")
    assert engine.game_on_board()


def pointer_fails(monkeypatch):
    """The card takes no journal pointer: a practice cannot end its journal."""
    real = journal_module.atomic_write_json

    def fails(path, d, *a, **k):
        if str(path).endswith("current.json"):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(path, d, *a, **k)
    monkeypatch.setattr(journal_module, "atomic_write_json", fails)


def stored_game(data) -> dict | None:
    """What game.json holds; None while the file is away. The first save of the next game moves the stored one aside and writes
    its own file after that (#442): a look may come in between, also between a check that the file is there and its read."""
    try:
        return json.loads((data / "game.json").read_text())
    except FileNotFoundError:
        return None


def saved_again(c, engine, data):
    """The next change of the game on the board reaches game.json (the normal autosave)."""
    ok(c, "/api/score", {"team": "guest", "value": 5})
    wait_for(lambda: (stored_game(data) or {}).get("guest", {}).get("score") == 5, what="the game is saved")


def test_442_the_save_check_looks_again_while_the_stored_game_is_away(waiting, monkeypatch):
    """The first save of the next game moves the stored one aside and writes its own file after that: a look at game.json in
    between finds no file (#442). Here that moment lands right before the read of ``saved_again``, every time: it looks again."""
    data, _stored = waiting
    engine, c = app(data)
    game, looking = data / "game.json", threading.main_thread()
    looked, moved, read = threading.Event(), threading.Event(), threading.Event()
    real_make_room, real_read_text = engine._make_room_locked, pathlib.Path.read_text

    def make_room(number):              # the autosave in its executor: the move waits for the look, the write for the read
        looked.wait(5)
        real_make_room(number)
        moved.set()
        read.wait(5)

    def read_text(self, *a, **k):       # the test's own look at game.json: the move comes between it and the read
        if self != game or threading.current_thread() is not looking or read.is_set():
            return real_read_text(self, *a, **k)
        looked.set()
        moved.wait(5)
        try:
            return real_read_text(self, *a, **k)
        finally:
            read.set()
    with c:
        ok(c, "/api/pregame/begin")
        monkeypatch.setattr(engine, "_make_room_locked", make_room)
        monkeypatch.setattr(pathlib.Path, "read_text", read_text)
        saved_again(c, engine, data)
    assert looked.is_set() and moved.is_set() and read.is_set(), "the move came between the look and the read"
    assert json.loads((data / "game.replaced.json").read_text())["home"]["score"] == 2


# ---- AC1: the stored game stays byte for byte -----------------------------------------------------------------------
def test_229_ac1_a_running_practice_never_writes_the_stored_game(waiting):
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        before = engine._last_autosave
        wait_for(lambda: engine._last_autosave > before + 0.3, what="the loop's autosave ran more than once")
        assert (data / "game.json").read_bytes() == stored, "the running autosave"
        assert engine.autosave(force=True) is False             # "Herunterfahren" and "Neustart" (api_system.py)
        assert (data / "game.json").read_bytes() == stored, "a forced save"
        ok(c, "/api/game/end")                                  # a finished practice is no game to keep either
        assert engine.autosave(force=True) is False
        assert (data / "game.json").read_bytes() == stored, "a finished practice"
    assert (data / "game.json").read_bytes() == stored, "the shutdown"


def test_229_ac1_without_a_restart_the_last_real_game_stays_too(tmp_path):
    engine, c = app(tmp_path)
    with c:
        real_game(c, engine)
        ok(c, "/api/reset")
        stored = (tmp_path / "game.json").read_bytes()
        practise(c, engine)
        engine.autosave(force=True)
        assert (tmp_path / "game.json").read_bytes() == stored


def test_229_ac1_a_practice_alone_leaves_no_stored_game(tmp_path):
    engine, c = app(tmp_path)
    with c:
        practise(c, engine)
        engine.autosave(force=True)
    assert not (tmp_path / "game.json").exists()


def test_229_ac1_a_started_practice_countdown_is_not_saved(waiting):
    data, stored = waiting
    engine, c = app(data)
    with c:
        ok(c, "/api/practice/start")
        ok(c, "/api/pregame", {"mode": "countdown", "minutes": 15})
        ok(c, "/api/pregame/start")
        assert engine.game_on_board()
        assert engine.autosave(force=True) is False
    assert (data / "game.json").read_bytes() == stored


def test_229_ac1_the_resume_of_an_update_never_stores_the_practice(waiting):
    """The update's marker brings a practice back on its practice journal (resume.py loads it with a forced save)."""
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        marker = engine.board.export_state()
        assert engine.restore_state(marker) is True
        assert engine.board.home.score == 7
        engine.autosave(force=True)
        assert (data / "game.json").read_bytes() == stored


ENDS = {"end": ("/api/ho/test/end", {}), "new game": ("/api/reset", {}), "mode": ("/api/preset", {"key": "FRIENDLY"}),
        "training": ("/api/disco", {"active": True, "kind": "training"}), "abort": ("/api/game/abort", {})}


@pytest.mark.parametrize("how", ["new game", "mode", "training"])
def test_229_ac1_a_save_while_the_practice_ends_never_stores_it(waiting, monkeypatch, how):
    """The practice leaves the journal and the board in one step: an autosave during the file work after it sees a fresh
    board, and nothing of the practice is stored."""
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        ho, seen = c.app.state.ho, []
        real_end = ho.end_test

        def end_test():
            seen.append((c.app.state.journal.test, engine.board.home.score))
            engine.autosave(force=True)
            return real_end()
        monkeypatch.setattr(ho, "end_test", end_test)
        ok(c, *ENDS[how])
        assert seen == [(None, 0)], "the journal and the board left the practice together"
        assert (data / "game.json").read_bytes() == stored


# ---- AC2: "Spiel fortsetzen" brings back the real game --------------------------------------------------------------
def resumed(c, engine, data):
    s = c.get("/api/game/saved").json()
    assert (s["home"], s["guest"], s["period"], s["clock"], s["on_board"]) == (2, 1, 2, "07:30", False)
    s = ok(c, "/api/game/restore")
    assert game_of(engine) == REAL
    assert s["journal"]["test"] is None, "a resumed real game never runs on a practice journal"
    assert c.post("/api/ho/test/end").status_code == 409        # so "Testspiel beenden" cannot remove it
    assert game_of(engine) == REAL
    saved_again(c, engine, data)


@pytest.mark.parametrize("how", list(ENDS))
def test_229_ac2_the_real_game_comes_back_after_a_practice(waiting, how):
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        ok(c, *ENDS[how])
        assert (data / "game.json").read_bytes() == stored, "the end of a practice removes no stored game"
        resumed(c, engine, data)


def test_229_ac2_verwerfen_never_takes_the_practice_for_the_stored_game(waiting):
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        s = c.get("/api/game/saved").json()
        assert s["home"] == 2 and s["on_board"] is True
        for live in (True, False):
            assert c.request("DELETE", "/api/game/saved", json={"id": s["id"], "live": live}).status_code == 409
        assert (data / "game.json").read_bytes() == stored and engine.board.home.score == 7


@pytest.mark.parametrize("died", [False, True], ids=["clean restart", "power cut"])
def test_229_ac2_the_real_game_comes_back_after_a_restart_in_the_practice(waiting, tmp_path_factory, died):
    """``died``: the data folder as it is on the card while the practice runs (nothing is saved at a shutdown)."""
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        ok(c, "/api/ho/board-mute", {"on": True})
        if died:
            after = tmp_path_factory.mktemp("after") / "data"
            shutil.copytree(data, after)
    data = after if died else data
    assert (data / "game.json").read_bytes() == stored
    engine, c = app(data)
    with c:
        assert (data / "game.json").read_bytes() == stored, "the start"
        assert engine.board_mute is True    # the practice's "Tafel nicht ansteuern" stays over the restart (#518) ...
        resumed(c, engine, data)
        assert engine.board_mute is False   # ... and ends with the real game resumed (D21)


def test_229_ac2_the_real_game_resumed_over_a_running_practice_ends_it(waiting):
    data, _stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        ok(c, "/api/ho/board-mute", {"on": True})
        s = ok(c, "/api/game/restore")
        assert game_of(engine) == REAL and s["journal"]["test"] is None and engine.board_mute is False
        saved_again(c, engine, data)


def test_229_ac2_a_resumed_game_is_saved_also_when_the_practice_cannot_end(waiting, monkeypatch):
    """The card takes no journal pointer: the practice's journal stays (journal_error says so), the real game is resumed
    all the same and it is saved."""
    data, _stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        pointer_fails(monkeypatch)
        s = ok(c, "/api/game/restore")
        assert game_of(engine) == REAL and s["journal_error"]
        saved_again(c, engine, data)


def test_229_ac2_a_failed_resume_changes_no_practice(tmp_path):
    engine, c = app(tmp_path)
    with c:
        practise(c, engine)
        assert c.post("/api/game/restore").status_code == 404
        assert c.get("/api/state").json()["journal"]["test"] == "practice" and engine.board.home.score == 7


# ---- AC3: the normal autosave afterwards ----------------------------------------------------------------------------
@pytest.mark.parametrize("how", [k for k in ENDS if k != "training"])
def test_229_ac3_the_next_real_game_is_saved(tmp_path, how):
    engine, c = app(tmp_path)
    with c:
        practise(c, engine)
        ok(c, *ENDS[how])
        ok(c, "/api/pregame/begin")
        ok(c, "/api/clock/start")
        wait_for(lambda: (tmp_path / "game.json").exists(), what="the running game is saved")
        ok(c, "/api/clock/stop")
        saved_again(c, engine, tmp_path)
    engine, c = app(tmp_path)
    with c:
        ok(c, "/api/game/restore")
        assert engine.board.guest.score == 5 and engine.board.home.score == 0


# ---- AC4: Eisdisco, Freier Lauf, Eiskunstlauf, Training -------------------------------------------------------------
@pytest.mark.parametrize("kind", ["disco", "free", "figure", "training"])
def test_229_ac4_the_other_boards_keep_a_waiting_game(waiting, kind):
    """No game clock runs in these modes (409) and their board stays a fresh game, so nothing is ever saved over the
    waiting one; it can be resumed during the mode and after a restart."""
    data, stored = waiting
    engine, c = app(data)
    with c:
        assert ok(c, "/api/disco", {"active": True, "kind": kind})["disco"]["active"]
        for path in ("/api/clock/start", "/api/clock/toggle", "/api/pregame/start"):
            assert c.post(path, json={}).status_code == 409, path
        assert not engine.game_on_board() and engine.autosave(force=True) is False
        assert (data / "game.json").read_bytes() == stored
    assert (data / "game.json").read_bytes() == stored
    engine, c = app(data)
    with c:
        resumed(c, engine, data)


def test_229_ac4_a_training_with_a_clock_is_still_resumed_after_a_restart(tmp_path):
    """The mode "Training (Wechselhupe)" is a game with a running clock: it is saved and resumed as before."""
    engine, c = app(tmp_path)
    with c:
        ok(c, "/api/preset", {"key": "TRAINING"})
        ok(c, "/api/pregame/begin")
        ok(c, "/api/clock", {"seconds": 600})
        ok(c, "/api/clock/start")
        ok(c, "/api/clock/stop")
    engine, c = app(tmp_path)
    with c:
        assert c.get("/api/game/saved").json()["preset"] == "TRAINING"
        ok(c, "/api/game/restore")
        assert engine.board.preset.key == "TRAINING" and 598 < engine.board.clock.display_seconds() <= 600
