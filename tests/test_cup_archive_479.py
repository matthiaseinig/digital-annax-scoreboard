"""#479: the slot that stands on the board again after a restart opens a record in the cup archive only once its first journal entry
is written (the main loop's default, awaiting the owner). Before, a restart after a finished cup game gave the fresh board a new game
number and the archive an empty record for it, which turned "interrupted" 0:0 once the next slot was loaded."""
from test_cup_394 import Site, site  # noqa: F401 - the fixture
from test_cup_archive_394 import games, ok, tick


def statuses(site):      # noqa: F811
    return {k: (g["status"], g["score"]) for k, g in games(site).items()}


def finished_then_restarted(site):      # noqa: F811
    """The drill of the issue: a cup game with a goal, a restart in it, "Spiel fortsetzen", "Spiel beenden", a restart."""
    site.load("u13-g1")
    ok(site, "/api/pregame/begin")
    ok(site, "/api/clock/start")
    ok(site, "/api/score", {"team": "home", "delta": 1})
    ok(site, "/api/clock/stop")
    key = f"u13-g1-{site.app.state.journal.on_board()}"
    site.engine.autosave(force=True)
    site.restart()
    assert site.c.post("/api/game/restore").status_code == 200
    ok(site, "/api/game/end")
    tick(site)
    assert statuses(site) == {key: ("finished", {"home": 1, "guest": 0})}
    site.restart()
    assert site.app.state.cup.on_board() == "u13-g1"                 # the slot stands on the board again, as before
    return key


def test_479_ac1_a_restart_after_a_finished_cup_game_opens_no_empty_record(site):      # noqa: F811
    key = finished_then_restarted(site)
    tick(site)
    assert statuses(site) == {key: ("finished", {"home": 1, "guest": 0})}
    site.load("u13-g2")                                              # the next slot: nothing of the slot that stood again
    tick(site)
    assert {k: v for k, v in statuses(site).items() if not k.startswith("u13-g2-")} == {key: ("finished", {"home": 1, "guest": 0})}


def test_479_ac2_the_slot_that_stands_again_gets_its_record_at_its_first_entry(site):      # noqa: F811
    key = finished_then_restarted(site)
    tick(site)
    ok(site, "/api/pregame/begin")                                   # the faceoff of a game played again
    tick(site)
    again = f"u13-g1-{site.app.state.journal.on_board()}"
    assert again != key and statuses(site) == {key: ("finished", {"home": 1, "guest": 0}), again: ("open", {"home": 0, "guest": 0})}
    ok(site, "/api/score", {"team": "guest", "delta": 1})
    tick(site)
    assert statuses(site)[again] == ("open", {"home": 0, "guest": 1})


def test_479_ac3_a_load_still_opens_its_record_at_once(site):      # noqa: F811
    """#394 AC22: the archive knows a loaded game from its load on, also when it leaves the board at once."""
    site.load("u13-g1")
    key = f"u13-g1-{site.app.state.journal.on_board()}"
    site.load("u13-g2")
    tick(site)
    assert statuses(site)[key] == ("interrupted", {"home": 0, "guest": 0})
