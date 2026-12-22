"""#442 and #433: a restored backup can give the game on the board another number. Its save stays its own: it is never moved
aside as a replaced game, after a restore that went through as after one that was rolled back."""
import json

import pytest
from test_game_number_restore_433 import fails_at, two  # noqa: F401 - two is a fixture
from test_horelay_restart_anchor import mid_period
from test_horelay_resume_number_433 import SECRETS, admin, board, bundle, fake, goal, link_a  # noqa: F401 - fake is a fixture


def same_save(s, goals):
    e, n = s.engine, board(s).game
    e.autosave(force=True)
    d = json.loads(e.autosave_path.read_text())
    assert (d["game_no"], d["home"]["score"]) == (n, goals)
    assert not e.replaced_path.exists() and not e.discarded_path.exists()


@pytest.mark.parametrize("where", [None, "config", "after", "after, saved between"])
def test_442_a_restore_never_makes_the_running_game_a_replaced_one(two, fake, monkeypatch, where):  # noqa: F811
    other = two("a")
    link_a(other)
    data = bundle(other)
    other.stop()
    s = two("b")
    link_a(s)
    s.ok("/api/reset")
    mid_period(s)
    goal(s)
    same_save(s, 1)
    n, saved = board(s).game, []
    with monkeypatch.context() as m:
        if where:
            fails_at(s, m, where.split(",")[0])
        if where and "," in where:          # an autosave wrote the game under its new number before the restore failed
            failing = s.engine.board.touch

            def saved_first():
                m.setattr(s.engine.board, "touch", failing)
                s.engine.autosave(force=True)
                saved.append(json.loads(s.engine.autosave_path.read_text())["game_no"])
                failing()
            m.setattr(s.engine.board, "touch", saved_first)
        r = admin(s).post("/api/restore", params=SECRETS, content=data, headers={"Content-Type": "application/zip"})
        assert r.status_code == (500 if where else 200), r.text
    assert (board(s).game == n) is bool(where) and all(x > n for x in saved)
    goal(s)
    same_save(s, 2)


def test_442_a_save_under_way_while_the_number_changes(two, monkeypatch):  # noqa: F811
    """The autosave has the game under its old number, the restore changes the number, then the file is written."""
    s = two("b")
    s.ok("/api/reset")
    mid_period(s)
    goal(s)
    same_save(s, 1)
    goal(s)
    real = s.engine._payload

    def slow(d, *rest):              # rest: what else goes into the file (the teams of the save)
        monkeypatch.setattr(s.engine, "_payload", real)
        board(s).take_over(0)
        s.engine.renumbered(d["game_no"], board(s).game)
        return real(d, *rest)
    monkeypatch.setattr(s.engine, "_payload", slow)
    s.engine.autosave(force=True)
    assert not s.engine.replaced_path.exists()
    same_save(s, 2)
