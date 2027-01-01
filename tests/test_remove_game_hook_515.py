"""#515: a hook of the board reset that raises during a removal ("Spiel abbrechen", "Verwerfen" of the live stored game) is
logged and named in ``warnings``; the rest of the clear runs (the other hooks of the reset, the steps of "Neues Spiel", the
discard of the stored game) and the route answers 200. "Neues Spiel" itself keeps raising at the first failure, as before."""
import logging

import pytest
from test_abort_game_233 import make, play

from stadionuhr.horelay.gameinfo import GameInfo


def remove(engine, c, route):
    """A running game, autosaved, removed by ``route``. Returns the answer (inside ``with c``)."""
    play(c)
    if route == "abort":
        engine.autosave(force=True)
        return c.post("/api/game/abort")
    c.post("/api/clock/stop").raise_for_status()
    assert engine.autosave(force=True) and engine.saved_is_on_board()
    saved = c.get("/api/game/saved").json()
    return c.request("DELETE", "/api/game/saved", json={"id": saved["id"], "live": True})


@pytest.mark.parametrize("route", ["abort", "discard"])
def test_515_ac1_a_reset_hook_that_raises_is_named_and_the_clear_finishes(tmp_path, monkeypatch, caplog, route):
    engine, _t, c = make(tmp_path)
    with c:
        offers, ho = c.app.state.ho_offers, c.app.state.ho
        calls = []

        def hook_fails(*_a, **_k):
            raise RuntimeError("game info not cleared")
        real_new_game, real_unlink = offers.on_new_game, ho.unlink
        monkeypatch.setattr(GameInfo, "on_new_game", hook_fails)          # the first hook of the journal's new game
        monkeypatch.setattr(offers, "on_new_game", lambda *a, **k: (calls.append(("offers", a)), real_new_game(*a, **k))[1])
        monkeypatch.setattr(ho, "unlink", lambda *a, **k: (calls.append(("unlink", a)), real_unlink(*a, **k))[1])
        with caplog.at_level(logging.ERROR):
            r = remove(engine, c, route)
        assert r.status_code == 200, r.text
        assert [w["code"] for w in r.json()["warnings"]] == ["abort_incomplete"]
        assert any(rec.exc_info and str(rec.exc_info[1]) == "game info not cleared" for rec in caplog.records), \
            "the failing hook is logged with its error"
        assert ("offers", ()) in calls, "the hooks after the failing one still run"
        assert ("unlink", ()) in calls, "the steps of the new game after the reset still run (new_game_after)"
        assert engine.board.is_pristine() and not (tmp_path / "game.json").exists()
        assert c.get("/api/game/saved").json() is None, "the stored game is discarded: no \"Spiel fortsetzen\""


def test_515_ac1_after_a_removal_a_failing_reset_hook_raises_again(tmp_path, monkeypatch):
    """Only the removal's own reset goes on past a failing hook: its flag ends with it, so the next reset outside a removal
    ("Neues Spiel", a load, a mode) leaves with the hook's error as before."""
    engine, _t, c = make(tmp_path)
    with c:

        def hook_fails():
            raise RuntimeError("offer withdrawal failed")
        monkeypatch.setattr(c.app.state.ho_offers, "on_new_game", hook_fails)
        r = remove(engine, c, "abort")
        assert r.status_code == 200 and [w["code"] for w in r.json()["warnings"]] == ["abort_incomplete"]
        play(c)
        with pytest.raises(RuntimeError, match="offer withdrawal failed"):
            engine.board.reset()
