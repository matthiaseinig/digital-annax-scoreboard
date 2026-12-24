"""#530: the saved cup games after one real interruption. A cup game that a power cut (or a restart) interrupts, that "Spiel
fortsetzen" brings back and that is then played to its end is one row of the list, "beendet", with its final score (AC1); a game
that is interrupted and never resumed stays "unterbrochen" (AC2).

The rows of the update drill 1.9.8 to 1.9.9 (ten of U13 Spiel 1) are not this sequence: each drill run loads the slot anew (a new
game each time), and the empty "unterbrochen" 0:0 rows come from starts of 1.9.8 (#479, fixed by #500), the 1:0 one from a game
finished on 1.9.7, which keeps no archive."""
import pytest
from test_cup_394 import Site, site  # noqa: F401 - the fixture
from test_cup_archive_394 import games, ok, tick


def rows(site):      # noqa: F811
    """The saved games as the list shows them: key, status, score."""
    return {k: (g["status"], g["score"]) for k, g in games(site).items()}


def begun(site):      # noqa: F811
    """U13 Spiel 1 under way: a goal, a penalty, the clock running. Its key."""
    site.load("u13-g1")
    ok(site, "/api/pregame/begin")
    ok(site, "/api/clock/start")
    ok(site, "/api/score", {"team": "home", "delta": 1})
    ok(site, "/api/penalty/add", {"team": "guest", "minutes": 2, "number": 17})
    ok(site, "/api/clock/start")
    tick(site)
    return f"u13-g1-{site.app.state.journal.on_board()}"


def interrupt(site, how):      # noqa: F811
    """The game is interrupted: ``cut`` the power goes (the stored game is of some seconds ago, a goal after it is in the journal
    only, and the archive makes no pass after it), ``restart`` the service restarts (it stores the game on its way down)."""
    if how == "cut":
        site.engine.autosave(force=True)
        ok(site, "/api/score", {"team": "home", "delta": 1})
        site.app.state.cup.archive.cut()
        site.cut()
    else:
        site.restart()
    tick(site)


def resume(site):      # noqa: F811
    r = site.c.post("/api/game/restore")                              # "Spiel fortsetzen"
    assert r.status_code == 200, r.text
    tick(site)


@pytest.mark.parametrize("end", ["clock", "Spiel beenden"])
@pytest.mark.parametrize("how", ["cut", "restart", "two cuts"])
def test_530_ac1_an_interrupted_and_resumed_cup_game_is_one_finished_row_with_its_final_score(site, how, end):      # noqa: F811
    key = begun(site)
    interrupt(site, "cut" if how == "two cuts" else how)
    assert list(rows(site)) == [key] and rows(site)[key][0] == "interrupted"     # while the board waits for "Spiel fortsetzen"
    resume(site)
    if how == "two cuts":                                             # the power goes once more in the same game
        ok(site, "/api/clock/start")
        interrupt(site, "cut")
        resume(site)
    assert list(rows(site)) == [key] and rows(site)[key][0] == "open"
    ok(site, "/api/clock/start")
    ok(site, "/api/score", {"team": "guest", "delta": 1})
    ok(site, "/api/clock/start")
    ok(site, "/api/period/end")                                       # the end of its one period: the game is over
    if end == "Spiel beenden":
        ok(site, "/api/game/end")                                     # the operator's key after it (#331)
    tick(site)
    home = {"cut": 2, "restart": 1, "two cuts": 3}[how]                # every goal entered, also one the board lost with the power
    assert rows(site) == {key: ("finished", {"home": home, "guest": 1})}
    # the cup goes on: a restart with the slot on the board again, then the next game. The list keeps the one row of this game
    site.restart()
    tick(site)
    site.load("u13-g2")
    tick(site)
    assert {k: v for k, v in rows(site).items() if not k.startswith("u13-g2-")} == {key: ("finished", {"home": home, "guest": 1})}


@pytest.mark.parametrize("then", ["next game", "restart", "Neues Spiel"])
def test_530_ac2_an_interrupted_game_never_resumed_stays_interrupted(site, then):      # noqa: F811
    key = begun(site)
    interrupt(site, "cut")
    assert rows(site) == {key: ("interrupted", {"home": 2, "guest": 0})}
    if then == "next game":                                           # the next slot instead of "Spiel fortsetzen"
        site.load("u13-g2", confirm=site.load("u13-g2", status=409)["confirm"])
    elif then == "restart":
        site.restart()
    else:
        r = site.c.post("/api/reset", json={})
        if r.status_code == 409:
            r = site.c.post("/api/reset", json={"confirm": r.json()["detail"]["confirm"]})
        assert r.status_code == 200, r.text
    tick(site)
    site.restart()
    tick(site)
    assert {k: v for k, v in rows(site).items() if not k.startswith("u13-g2-")} == {key: ("interrupted", {"home": 2, "guest": 0})}
