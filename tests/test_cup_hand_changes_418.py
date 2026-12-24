"""#418: what the operator changes by hand on a loaded cup game before the faceoff (period length, number of periods, time-outs, the
horns, both colours) is there again after a restart, without the game becoming one to "Spiel fortsetzen" (stadionuhr/api_cup.py,
the setup kept with the loaded slot in cup.json). Without a cup game nothing changes."""
import json

import pytest
from test_cup_394 import Site, offered, site  # noqa: F401 - the fixture

from stadionuhr.clubcolors import OPPONENT_COLOR
from stadionuhr.state import HornConfig

SETTINGS = {"periods": 2, "period_minutes": 15, "intermission_minutes": 3, "timeouts_per_team": 1, "timeout_seconds": 45,
            "tenths_last_minute": False}
HORNS = {"shift_enabled": True, "shift_interval_s": 90, "period_end": False, "timeout_end": False, "intermission_warning": True}
COLORS = {"home": "#123456", "guest": "#abcdef"}


def ok(site, path, body=None):      # noqa: F811
    r = site.c.post(path, json=body if body is not None else {})
    assert r.status_code == 200, (path, r.text)
    return r.json()


def by_hand(site):      # noqa: F811
    ok(site, "/api/settings", SETTINGS)
    ok(site, "/api/horns", HORNS)
    for side, color in COLORS.items():
        ok(site, f"/api/team/{side}", {"color": color})


def setup_of(site):      # noqa: F811
    b = site.board
    return {"preset": b.preset.key, "periods": b.periods, "period_length": b.clock.period_length, "intermission_s": b.intermission_s,
            "timeouts_per_team": b.timeouts_per_team, "timeout_s": b.timeout_s, "tenths": b.tenths_last_minute,
            "horns": vars(b.horns).copy(), "colors": {s: b.team(s).color for s in ("home", "guest")}}


@pytest.mark.parametrize("how", ["restart", "power cut after the last save"])
@pytest.mark.parametrize("begun", [False, True])
@pytest.mark.parametrize("slot", ["u13-g1", "u11-g1"])
def test_418_ac1_changes_by_hand_before_the_faceoff_are_there_after_a_restart(site, slot, begun, how):      # noqa: F811
    site.load(slot)
    if begun:
        ok(site, "/api/pregame/begin")                               # "Spiel beginnen": still before the faceoff
    by_hand(site)
    want = setup_of(site)
    assert want["periods"] == 2 and want["period_length"] == 900 and want["horns"]["shift_interval_s"] == 90
    if how == "restart":
        site.restart()
    else:
        site.engine.autosave(force=True)                             # the save of the engine's loop, then the power goes
        site.cut()
    assert setup_of(site) == want and site.state()["cup"]["slot"] == slot
    site.play()                                                      # the game is played under those rules
    assert setup_of(site) == want and site.state()["cup"]["slot"] == slot


def test_418_ac1_a_change_after_the_faceoff_is_the_game_s_not_the_slot_s(site):      # noqa: F811
    """After the faceoff the game itself is stored (game.json): the slot that stands again after it keeps what was set before."""
    site.load("u13-g1")
    ok(site, "/api/settings", {"timeouts_per_team": 1})
    site.engine.autosave(force=True)                                 # a save of the engine's loop before the faceoff
    site.play()
    ok(site, "/api/clock/stop")
    ok(site, "/api/settings", {"periods": 2})
    site.engine.autosave(force=True)
    ok(site, "/api/game/end")
    site.restart()
    got = setup_of(site)
    assert site.board.is_pristine() and (got["periods"], got["timeouts_per_team"]) == (1, 1)


def test_418_ac2_no_spiel_fortsetzen_and_no_question_for_a_game_nobody_played(site):      # noqa: F811
    site.load("u13-g1")
    by_hand(site)
    site.restart()
    assert setup_of(site)["periods"] == 2 and site.board.is_pristine()
    assert offered(site) is None and site.c.get("/api/game/saved").json() is None
    assert site.load("u13-g2")["cup"]["slot"] == "u13-g2"            # loading another cup game asks nothing about it
    assert setup_of(site)["periods"] == 1 and setup_of(site)["period_length"] == 1200      # the next game comes in its mode


def test_418_ac2_a_new_load_of_the_same_slot_starts_from_its_mode(site):      # noqa: F811
    site.load("u13-g1")
    by_hand(site)
    site.load("u13-g1")
    site.restart()
    got = setup_of(site)
    assert (got["periods"], got["period_length"], got["horns"]["shift_interval_s"]) == (1, 1200, HornConfig.shift_interval_s)


@pytest.mark.parametrize("before", ["no cup game", "another mode after the cup game"])
def test_418_ac3_without_a_cup_game_nothing_changes(site, before):      # noqa: F811
    if before == "another mode after the cup game":
        site.load("u13-g1")
        ok(site, "/api/preset", {"key": "DEB_U15"})
    store = site.app.state.cup.store
    kept = dict(store.data)
    by_hand(site)
    site.engine.autosave(force=True)
    assert store.data == kept                                        # nothing of it goes to cup.json
    site.restart()
    got = setup_of(site)                                             # a restart empties the board, as it always did
    assert (got["preset"], got["periods"], got["period_length"]) == ("DEB_SENIOR", 3, 1200) and site.state().get("cup") is None


def test_418_ac1_a_hand_colour_stays_the_operator_s_after_a_restart(site):      # noqa: F811
    """With #490 (the ESV Türkheim rule, tests/test_tuerkheim_colours_462.py): the colour put back is a hand colour of that game, so
    the next change of the other side keeps it, as before the restart."""
    assert site.load("u13-g1")["home"]["name"] == "ESV Türkheim"
    ok(site, "/api/team/home", {"color": "#00ff00"})
    site.restart()
    assert site.board.home.color == "#00ff00"
    ok(site, "/api/team/guest", {"color": "#abcdef"})
    assert (site.board.home.color, site.board.guest.color) == ("#00ff00", "#abcdef")


def test_418_ac1_only_the_known_horn_settings_come_back(site):      # noqa: F811
    """A setup on the card that is damaged or edited: what is no horn setting of the panel, or out of its limits, is dropped."""
    site.load("u13-g1")
    want = setup_of(site)
    site.stop()
    path = site.tmp / "data" / "cup.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    d["loaded"]["setup"] = {"periods": True, "period_length": -5, "timeouts_per_team": 7, "horns": {
        "__dict__": {"period_end": False}, "__class__": "x", "shift_interval_s": 5, "period_end": "no", "intermission_warning_s": 1,
        "unknown": True, "timeout_end": False}}
    path.write_text(json.dumps(d), encoding="utf-8")
    site.start()
    got = setup_of(site)
    assert got == {**want, "horns": {**want["horns"], "timeout_end": False}}
    assert set(vars(site.board.horns)) == set(vars(HornConfig()))


def test_418_ac2_a_save_that_races_the_next_load_writes_nothing_of_the_old_game(site):      # noqa: F811
    """The save reads the board, then writes the card: a load between the two keeps its own record."""
    site.engine.autosave_interval_s = 3600                           # no save of the engine's loop in between
    site.load("u13-g1")
    ok(site, "/api/settings", {"periods": 2})
    store, fired = site.app.state.cup.store, []
    inner = store.update

    def racing(fn):
        if not fired:
            fired.append(True)
            site.load("u13-g2")
        return inner(fn)
    store.update = racing
    site.engine.autosave(force=True)
    del store.update
    assert fired and store.loaded()["slot"] == "u13-g2" and (store.loaded().get("setup") or {}).get("periods", 1) == 1


def test_418_ac1_a_colour_of_the_load_is_no_hand_colour_after_a_restart(site):      # noqa: F811
    """Only a colour given by hand is marked so again: the opponent's colour of the load still gives way to the rule of #490."""
    site.load("u13-g1")
    site.restart()
    guest = site.board.guest.color
    ok(site, "/api/team/home", {"color": guest})                    # ESV Türkheim in the opponent's colour, by hand
    assert site.board.home.color == guest and site.board.guest.color == OPPONENT_COLOR
