"""#229, #397: the faults around the end of a practice ("Übungsmodus") that cost a real game or hang the server.

- Lock order: the team library first, then the board (saving a team takes them so). A request that ends a practice or a
  hockey-online test game never waits for the team library while it holds the board.
- A leftover file the card does not delete never stops the end of a practice. The board counts as a practice only while the
  journal says so, and a fresh or a resumed game never does: when in doubt the game is saved."""
import contextlib
import errno
import json
import threading

import pytest
from ho_fakes import PUBLIC_ID, FakeHo, snapshot
from test_practice_save_229 import (  # noqa: F401 (waiting: a fixture)
    ENDS,
    REAL,
    app,
    game_of,
    ok,
    pointer_fails,
    practise,
    saved_again,
    waiting,
)

import stadionuhr.journal as journal_module
from stadionuhr import server, teams

LIMIT = 5.0                # s: how long a thread of the lock test waits before it calls the other one stuck
RESTORE = ("/api/game/restore", {})


# ---- the lock order -------------------------------------------------------------------------------------------------
def ends_while_a_team_is_saved(c, engine, monkeypatch, library, call):
    """Two devices at once, step by step: one saves a team (it holds the team library and then needs the board), ``call``
    ends the practice. The saving thread asks for the board only once ``call`` waits for the library (or is done).
    Returns the answer of ``call`` and whether the saving thread got the board."""
    library_held, library_wanted, out = threading.Event(), threading.Event(), {}
    real = teams.TeamLibrary.crest_ids

    def crest_ids(self):
        library_wanted.set()
        return real(self)
    monkeypatch.setattr(teams.TeamLibrary, "crest_ids", crest_ids)

    def save_a_team():
        with library.lock:
            library_held.set()
            library_wanted.wait(LIMIT)
            out["board"] = engine.board.lock.acquire(timeout=LIMIT)
            if out["board"]:
                engine.board.lock.release()

    def end():
        library_held.wait(LIMIT)
        try:
            out["answer"] = call()
        finally:
            library_wanted.set()
    threads = [threading.Thread(target=f, daemon=True) for f in (save_a_team, end)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(4 * LIMIT)
    assert not any(t.is_alive() for t in threads), "a thread is stuck"
    return out["answer"], out["board"]


@pytest.fixture
def library(monkeypatch):
    """The team library of the next server (a list: filled when it starts)."""
    made, real = [], teams.TeamLibrary.__init__

    def init(self, *a, **k):
        real(self, *a, **k)
        made.append(self)
    monkeypatch.setattr(teams.TeamLibrary, "__init__", init)
    return made


@pytest.mark.parametrize("how", ["restore", *ENDS])
def test_229_no_end_of_a_practice_waits_for_the_library_with_the_board_locked(waiting, monkeypatch, library, how):  # noqa: F811
    data, _stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        path, body = RESTORE if how == "restore" else ENDS[how]
        r, got_the_board = ends_while_a_team_is_saved(c, engine, monkeypatch, library[-1],
                                                      lambda: c.post(path, json=body))
        assert got_the_board, f"{path} holds the board while it waits for the team library"
        assert r.status_code == 200, r.text
        assert c.get("/api/state").json()["journal"]["test"] is None


@pytest.mark.parametrize("how", ["abort", "discard"])
def test_229_no_removal_of_a_test_game_waits_for_the_library_with_the_board_locked(tmp_path, monkeypatch, library, how):
    """The same for a hockey-online test game: its sides are cleared and its crests and copies are deleted."""
    import test_practice_save_229 as base
    fake = FakeHo()
    fake.live[PUBLIC_ID] = snapshot()
    monkeypatch.setattr(base, "FakeHo", lambda: fake)
    engine, c = app(tmp_path)
    with c:
        ok(c, "/api/ho/game", {"ref": PUBLIC_ID, "test": True})
        assert c.get("/api/state").json()["home"]["name"]
        ok(c, "/api/pregame/begin", {"override": True})
        ok(c, "/api/score", {"team": "home", "value": 3})
        engine.autosave(force=True)

        def call():
            if how == "abort":
                return c.post("/api/game/abort", json={})
            s = c.get("/api/game/saved").json()
            return c.request("DELETE", "/api/game/saved", json={"id": s["id"], "live": True})
        r, got_the_board = ends_while_a_team_is_saved(c, engine, monkeypatch, library[-1], call)
        assert got_the_board, "the removal holds the board while it waits for the team library"
        assert r.status_code == 200 and "warnings" not in r.json(), r.text
        s = c.get("/api/state").json()
        assert s["journal"]["test"] is None and s["pristine"] and not s["home"]["name"]
        assert c.app.state.ho.test_copies() == [] and c.app.state.ho.ref is None


def test_229_the_second_of_two_ends_never_touches_the_game_begun_after_the_first(waiting, monkeypatch):  # noqa: F811
    """Two devices tap "Testspiel beenden": while the second is on its way the first is done and a real game began."""
    data, _stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        ho, real = c.app.state.ho, c.app.state.ho.test_sides

        def meanwhile():
            monkeypatch.setattr(ho, "test_sides", real)
            ok(c, "/api/ho/test/end")
            ok(c, "/api/pregame/begin")
            ok(c, "/api/score", {"team": "home", "value": 3})
            return real()
        monkeypatch.setattr(ho, "test_sides", meanwhile)
        assert c.post("/api/ho/test/end").status_code == 409
        assert engine.board.home.score == 3
        saved_again(c, engine, data)


# ---- a leftover file the card does not delete -----------------------------------------------------------------------
@contextlib.contextmanager
def undeletable(monkeypatch):
    """The card does not delete the practice's journal (I/O error) as long as the block runs."""
    real = journal_module.Path.unlink

    def unlink(self, *a, **k):
        if "test" in self.parts and self.suffix == ".jsonl" and self.exists():
            raise OSError(errno.EIO, "Input/output error")
        return real(self, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(journal_module.Path, "unlink", unlink)
        yield


def practice_files(data):
    return list((data / "ho" / "test" / "journal").glob("*.jsonl"))


@pytest.mark.parametrize("then", ["begin", "resume"])
@pytest.mark.parametrize("how", ["restore", *ENDS])
def test_229_a_practice_ends_also_when_its_journal_file_stays(waiting, monkeypatch, how, then):  # noqa: F811
    """The end goes through, the game played afterwards is saved, the file goes at the next new game."""
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        assert practice_files(data)
        with undeletable(monkeypatch):
            s = ok(c, *(RESTORE if how == "restore" else ENDS[how]))
            assert s["journal"]["test"] is None and practice_files(data)
            assert not engine.practice_on_board()
            if how == "restore":
                assert game_of(engine) == REAL
            else:
                assert s["pristine"] and (data / "game.json").read_bytes() == stored
        if how == "training":
            ok(c, "/api/disco", {"active": False})
        if how != "restore":
            ok(c, *(RESTORE if then == "resume" else ("/api/pregame/begin", {})))
        saved_again(c, engine, data)
        ok(c, "/api/reset")
        assert practice_files(data) == [], "the leftover file is deleted at the next opportunity"


def test_229_the_start_survives_a_journal_file_that_stays(waiting, monkeypatch):  # noqa: F811
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
    with undeletable(monkeypatch):
        engine, c = app(data)
        c.__enter__()
    try:
        assert c.get("/api/state").json()["journal"]["test"] is None
        assert (data / "game.json").read_bytes() == stored
        ok(c, "/api/pregame/begin")
        saved_again(c, engine, data)
    finally:
        c.__exit__(None, None, None)
    with app(data)[1]:
        assert practice_files(data) == []


@pytest.mark.parametrize("broken", ["end_test", "unlink"])
@pytest.mark.parametrize("how", ["restore", *ENDS])
def test_229_no_failing_step_leaves_a_game_unsaved(waiting, monkeypatch, how, broken):  # noqa: F811
    """Whatever fails after the practice's journal ended, the answer included: nothing of the practice is stored over the
    waiting game and the next game on the board is saved."""
    data, stored = waiting
    engine, c = app(data)
    c = type(c)(c.app, raise_server_exceptions=False)
    with c:
        practise(c, engine)
        with monkeypatch.context() as m:
            def fails(*_a, **_k):
                raise OSError(errno.EIO, "Input/output error")
            m.setattr(c.app.state.ho, broken, fails)
            path, body = RESTORE if how == "restore" else ENDS[how]
            r = c.post(path, json=body)
            if broken == "end_test":            # a leftover of the practice: nothing the operator has to know
                assert r.status_code == 200, r.text
        assert not engine.practice_on_board() and c.get("/api/state").json()["journal"]["test"] is None
        if how == "restore":
            assert game_of(engine) == REAL
        else:
            assert engine.board.home.score == 0 and (data / "game.json").read_bytes() == stored
            if how == "training":
                c.post("/api/disco", json={"active": False})
            ok(c, "/api/pregame/begin")
        saved_again(c, engine, data)


def test_229_the_board_is_a_practice_only_while_the_journal_says_so(waiting):  # noqa: F811
    """When in doubt the game is saved: a journal that left the practice alone, without the board, ends it too."""
    data, _stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        with engine.board.lock:
            assert c.app.state.journal.new_game() is True
            assert c.app.state.journal.practice_on_board is False and not engine.practice_on_board()
        saved_again(c, engine, data)


@pytest.mark.parametrize("left", [None, "practice"])
def test_229_every_resume_ends_the_practice_on_the_board(waiting, left):  # noqa: F811
    """Also when the journal does not say "practice" (any more): the resumed game is a real one."""
    data, _stored = waiting
    engine, c = app(data)
    with c:
        journal = c.app.state.journal
        with engine.board.lock:
            journal.practice_on_board, journal.test = True, left
        ok(c, "/api/game/restore")
        assert journal.practice_on_board is False and not engine.practice_on_board()
        assert game_of(engine) == REAL
        saved_again(c, engine, data)


# ---- "Spiel abbrechen" in a practice on a card that takes no pointer ---------------------------------------------------
def test_229_a_game_begun_after_an_abort_is_saved_also_when_the_practice_cannot_end(waiting, monkeypatch):  # noqa: F811
    """The card refuses the pointer, so the practice's journal and its band stay (a warning says so). The fresh board is no
    practice any more: the game begun there is saved. The waiting game was not touched by the abort."""
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        with monkeypatch.context() as m:
            pointer_fails(m)
            s = ok(c, "/api/game/abort")
        assert [w["code"] for w in s["warnings"]] == ["journal_error"] and s["journal"]["test"] == "practice"
        assert s["pristine"] and (data / "game.json").read_bytes() == stored
        ok(c, "/api/pregame/begin")
        saved_again(c, engine, data)


def test_229_the_warning_after_that_abort_is_safe_advice_also_for_the_next_game(waiting, monkeypatch):  # noqa: F811
    """"Testspiel beenden" takes a game begun meanwhile off the board: the warning allows it only on an empty board, in both
    languages of the panel (it shows its own text for the code; the German one is the server's)."""
    data, _stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        with monkeypatch.context() as m:
            pointer_fails(m)
            [warning] = ok(c, "/api/game/abort")["warnings"]
        ok(c, "/api/pregame/begin")
        ok(c, "/api/score", {"team": "home", "value": 4})
        assert ok(c, "/api/ho/test/end")["pristine"]          # why: the key clears the board, whatever game is on it
    de, en = (json.loads((server.WEB / "i18n" / f"{x}.json").read_text("utf-8")).get("abort.journalError", "") for x in ("de", "en"))
    assert warning == {"code": "journal_error", "message": de}
    assert "nur tippen, wenn kein Spiel auf der Tafel ist" in de
    assert "only while no game is on the board" in en


def test_229_a_practice_started_on_a_practice_journal_that_stayed_is_not_saved(waiting, monkeypatch):  # noqa: F811
    """After that abort the operator goes on practising: again a practice, the waiting game stays."""
    data, stored = waiting
    engine, c = app(data)
    with c:
        practise(c, engine)
        with monkeypatch.context() as m:
            pointer_fails(m)
            ok(c, "/api/game/abort")
        practise(c, engine)
        assert engine.practice_on_board() and engine.autosave(force=True) is False
        assert json.loads((data / "game.json").read_text()) == json.loads(stored)


def test_229_two_practices_started_at_once_never_store_the_practice(waiting, monkeypatch):  # noqa: F811
    """Another device starts one in between and the card then takes no pointer: the fresh board is a practice again."""
    data, stored = waiting
    engine, c = app(data)
    with c:
        ho, real = c.app.state.ho, c.app.state.ho.unlink

        def meanwhile():
            monkeypatch.setattr(ho, "unlink", real)
            ok(c, "/api/practice/start")
            pointer_fails(monkeypatch)
            return real()
        monkeypatch.setattr(ho, "unlink", meanwhile)
        assert ok(c, "/api/practice/start")["journal"]["test"] == "practice"
        ok(c, "/api/pregame/begin")
        ok(c, "/api/score", {"team": "home", "value": 7})
        assert engine.practice_on_board() and engine.autosave(force=True) is False
        assert (data / "game.json").read_bytes() == stored
