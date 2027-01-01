"""#569: a "Tafel nicht ansteuern" another device sets right after an end of a practice or test game let the board lock go
stays on. "Spiel fortsetzen" over a practice and every end of a test game (end_test_step) switch the journal in one hold of the
board lock, and the new epoch is unmuted there already (or keeps the operator's own mute, #541). The files of the test game are
removed after that hold (end_test_files); the mute another device sets meanwhile is the game's own and the request may not end it.

- AC1: "Spiel fortsetzen" over a running or a stale practice, muted or not: the other device's mute stays (engine, /api/state,
  journal pointer, after a restart too).
- AC2: a practice's mute still ends at "Spiel fortsetzen" (D21): the #541 and #518 D21 tests in test_practice_mute_518.py.
- AC3: "Testspiel beenden", a mode, Eisdisco: the same for the end of a test game.
- AC4: they still end a mute that was on before them: test_518_c2 in test_practice_mute_518.py.

#572, the same for "Neues Spiel" (new_game_reset): below."""
import threading

import pytest
from test_abort_game_233 import make
from test_practice_mute_518 import pointer, restart_muted_practice
from test_practice_save_229 import app, ok, practise, waiting  # noqa: F401 (a fixture)

from stadionuhr.ho.service import HoService

LIMIT = 5.0             # s: so long the other device waits for the board lock before it counts as stuck


def another_device_mutes_after_the_hold(m, c):
    """Another device taps "Tafel nicht ansteuern" while the request removes the test game's files, after its hold of the board
    lock (the first file step, HoService.end_test). The other device runs in its own thread: a board lock still held by the
    request makes it wait, which fails the test after LIMIT instead of hanging it. Returns what the other device got."""
    real, seen = HoService.end_test, {}

    def end_test(self, *a, **k):
        out = real(self, *a, **k)
        if "answer" not in seen:
            seen["answer"] = None
            t = threading.Thread(target=lambda: seen.update(answer=c.post("/api/ho/board-mute", json={"on": True})))
            t.start()
            t.join(LIMIT)
            assert not t.is_alive(), "the other device's mute waited for the board lock"
        return out
    m.setattr(HoService, "end_test", end_test)
    return seen


def stays_muted(engine, c, data, r, seen):
    assert seen["answer"] is not None and seen["answer"].status_code == 200, seen
    assert seen["answer"].json()["board_mute"] is True                  # the other device saw its mute on
    assert r["board_mute"] is True                                      # the request's own answer says so too
    assert engine.board_mute is True and c.get("/api/state").json()["board_mute"] is True
    assert pointer(data)["board_mute"] is True and pointer(data)["test"] is None     # on the card, in the real epoch


# ---- AC1: "Spiel fortsetzen" ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("muted", [True, False], ids=["muted practice", "unmuted practice"])
@pytest.mark.parametrize("where", ["running practice", "stale after restart"])
def test_569_ac1_a_mute_set_by_another_device_right_after_spiel_fortsetzen_stays(
        waiting, monkeypatch, where, muted):  # noqa: F811
    data, _stored = waiting
    if where == "stale after restart":          # the start could not end the practice's journal (the card took no pointer)
        engine, c = restart_muted_practice(data, monkeypatch, "no pointer")
        if not muted:
            ok(c, "/api/ho/board-mute", {"on": False})
    else:
        engine, c = app(data)
        c.__enter__()
        practise(c, engine)
        if muted:
            ok(c, "/api/ho/board-mute", {"on": True})
    try:
        assert c.get("/api/state").json()["journal"]["test"] == "practice" and engine.board_mute is muted
        with monkeypatch.context() as m:
            seen = another_device_mutes_after_the_hold(m, c)
            r = ok(c, "/api/game/restore")
        assert r["journal"]["test"] is None and r["home"]["score"] == 2      # the practice ended, the real game is back
        stays_muted(engine, c, data, r, seen)
    finally:
        c.__exit__(None, None, None)
    engine, c = app(data)
    with c:                                     # the game's own mute: a restart keeps it
        assert engine.board_mute is True and c.get("/api/state").json()["board_mute"] is True


# ---- AC3: the end of a test game (end_test_step) ------------------------------------------------------------------------
ENDS = {"Testspiel beenden": ("/api/ho/test/end", {}), "mode": ("/api/preset", {"key": "FRIENDLY"}),
        "Eisdisco": ("/api/disco", {"active": True, "kind": "disco"})}


@pytest.mark.parametrize("muted", [True, False], ids=["muted practice", "unmuted practice"])
@pytest.mark.parametrize("how", list(ENDS))
def test_569_ac3_a_mute_set_by_another_device_right_after_the_end_of_a_test_game_stays(tmp_path, monkeypatch, how, muted):
    engine, _t, c = make(tmp_path)
    with c:
        assert ok(c, "/api/practice/start")["journal"]["test"] == "practice"
        if muted:
            ok(c, "/api/ho/board-mute", {"on": True})
        with monkeypatch.context() as m:
            seen = another_device_mutes_after_the_hold(m, c)
            r = ok(c, *ENDS[how])
        stays_muted(engine, c, tmp_path, r, seen)
    engine, _t, c = make(tmp_path)
    with c:
        assert engine.board_mute is True and c.get("/api/state").json()["board_mute"] is True


# ---- #572: "Neues Spiel" ----------------------------------------------------------------------------------------------------
# - #572 AC1: a mute another device sets after "Neues Spiel" let the board lock go stays on (engine, /api/state, journal
#   pointer, after a restart too), with a practice on the board or without a test game.
# - #572 AC2: "Neues Spiel" still ends a mute that was on before it: test_518_c1 and test_518_c2 ("Neues Spiel") in
#   test_practice_mute_518.py.
def another_device_mutes_after_the_reset(m, engine, c):
    """Without a test game nothing of the test's files runs after the hold: the other device taps when the request first asks
    for the board lock again after its board reset, without holding it (lock_order.OrderedLock.before)."""
    lock, real_reset, seen = engine.board.lock, engine.board.reset, {}

    def reset(*a, **k):
        out = real_reset(*a, **k)
        seen.setdefault("thread", threading.get_ident())
        return out

    def before():
        if seen.get("thread") == threading.get_ident() and "answer" not in seen and not lock._is_owned():
            seen["answer"] = None
            t = threading.Thread(target=lambda: seen.update(answer=c.post("/api/ho/board-mute", json={"on": True})))
            t.start()
            t.join(LIMIT)
            assert not t.is_alive(), "the other device's mute waited"
    m.setattr(engine.board, "reset", reset)
    m.setattr(lock, "before", before)
    return seen


@pytest.mark.parametrize("muted", [True, False], ids=["muted before", "unmuted before"])
@pytest.mark.parametrize("game", ["practice", "real game"])
def test_572_ac1_a_mute_set_by_another_device_right_after_neues_spiel_stays(tmp_path, monkeypatch, game, muted):
    engine, _t, c = make(tmp_path)
    with c:
        if game == "practice":
            assert ok(c, "/api/practice/start")["journal"]["test"] == "practice"
        else:
            ok(c, "/api/pregame/begin")
            ok(c, "/api/score", {"team": "home", "value": 1})
        if muted:
            ok(c, "/api/ho/board-mute", {"on": True})
        with monkeypatch.context() as m:
            if game == "practice":
                seen = another_device_mutes_after_the_hold(m, c)
            else:
                seen = another_device_mutes_after_the_reset(m, engine, c)
            r = c.post("/api/reset")              # (the client answers the question about the begun game)
            assert r.status_code == 200, r.text
        assert r.json()["home"]["score"] == 0                               # a fresh game
        stays_muted(engine, c, tmp_path, r.json(), seen)
    engine, _t, c = make(tmp_path)
    with c:
        assert engine.board_mute is True and c.get("/api/state").json()["board_mute"] is True
