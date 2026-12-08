"""Goal light rules (stadionuhr/lights/rules.py), pure, on a fake clock.

Owner rule (2026-11-22): the home team defends LEFT in period 1, RIGHT in period 2, LEFT in period 3 (overtime like
period 3 unless configured). A home goal lights the goal the home team attacks, a guest goal the other one. Home goal:
"Torjubel" for the hold time, then the goal light until the next faceoff, capped; guest goal: the goal light only.
"""
import pytest

from stadionuhr.lights import rules
from stadionuhr.lights.rules import (
    LEFT,
    RIGHT,
    GoalRules,
    auto_block,
    home_defends,
    preset_enabled,
    scored_side,
)

S = rules.default_settings()


def snap(period=1, periods=3, phase="game", preset="DEB_SENIOR", disco=False, shootout=False, overtime=False):
    return {"period": period, "periods": periods, "phase": phase, "preset": preset, "disco": {"active": disco},
            "shootout": {"active": shootout}, "overtime": {"active": overtime}}


@pytest.mark.parametrize(("period", "starts_left", "ot", "want"), [
    (1, True, "last", LEFT), (2, True, "last", RIGHT), (3, True, "last", LEFT), (4, True, "last", LEFT),
    (4, True, "switch", RIGHT),
    (1, False, "last", RIGHT), (2, False, "last", LEFT), (3, False, "last", RIGHT), (4, False, "last", RIGHT),
])
def test_home_defends(period, starts_left, ot, want):
    assert home_defends(period, 3, starts_left, ot) == want


def test_two_period_game_overtime_follows_the_last_period():
    assert home_defends(1, 2) == LEFT and home_defends(2, 2) == RIGHT and home_defends(3, 2) == RIGHT


@pytest.mark.parametrize(("period", "home", "guest"), [(1, RIGHT, LEFT), (2, LEFT, RIGHT), (3, RIGHT, LEFT),
                                                       (4, RIGHT, LEFT)])
def test_scored_side(period, home, guest):
    assert scored_side("home", period, 3) == home
    assert scored_side("guest", period, 3) == guest
    flipped = {LEFT: RIGHT, RIGHT: LEFT}
    assert scored_side("home", period, 3, home_starts_left=False) == flipped[home]
    assert scored_side("guest", period, 3, home_starts_left=False) == flipped[guest]


def test_overtime_flag_counts_as_overtime_even_inside_the_period_count():
    st = snap(period=3, overtime=True)
    assert rules.side_for("home", st, {**S, "ot_side": "switch"}) == LEFT     # OT switched: home defends RIGHT
    assert rules.side_for("home", snap(period=3), {**S, "ot_side": "switch"}) == RIGHT


def test_home_goal_celebration_then_goal_light_until_faceoff():
    r = GoalRules()
    assert r.on_event("goal_home", snap(1), S, 100.0) == [("on", "celebration")]
    assert r.next_due() == 108.0
    assert r.tick(107.9) == []
    assert r.tick(108.0) == [("off", "celebration"), ("on", "goal_right")]
    assert r.active()["stage"] == "light" and r.next_due() == 168.0
    assert r.on_event("clock_start", snap(1), S, 130.0) == [("off", "goal_right")]
    assert r.active() is None and r.next_due() is None and r.tick(500.0) == []


def test_goal_light_is_capped():
    r = GoalRules()
    r.on_event("goal_home", snap(2), S, 0.0)
    assert r.tick(8.0) == [("off", "celebration"), ("on", "goal_left")]       # period 2: home attacks LEFT
    assert r.tick(67.9) == []
    assert r.tick(68.0) == [("off", "goal_left")]
    assert r.active() is None


def test_guest_goal_light_only_and_its_setting():
    r = GoalRules()
    assert r.on_event("goal_guest", snap(1), S, 0.0) == [("on", "goal_left")]
    assert r.tick(60.0) == [("off", "goal_left")]
    assert r.on_event("goal_guest", snap(2), S, 100.0) == [("on", "goal_right")]
    r.cancel()
    assert GoalRules().on_event("goal_guest", snap(1), {**S, "guest_goal_light": False}, 0.0) == []


def test_all_three_periods_and_overtime_home_and_guest():
    want = {1: ("goal_right", "goal_left"), 2: ("goal_left", "goal_right"), 3: ("goal_right", "goal_left"),
            4: ("goal_right", "goal_left")}
    for period, (home, guest) in want.items():
        r = GoalRules()
        r.on_event("goal_home", snap(period), S, 0.0)
        assert r.tick(8.0)[1] == ("on", home), period
        r = GoalRules()
        assert r.on_event("goal_guest", snap(period), S, 0.0) == [("on", guest)], period


def test_flip_swaps_every_period():
    flip = {**S, "home_starts_left": False}
    r = GoalRules()
    r.on_event("goal_home", snap(1), flip, 0.0)
    assert r.tick(8.0) == [("off", "celebration"), ("on", "goal_left")]
    assert GoalRules().on_event("goal_guest", snap(2), flip, 0.0) == [("on", "goal_left")]


def test_faceoff_during_the_celebration_cuts_everything():
    r = GoalRules()
    r.on_event("goal_home", snap(1), S, 0.0)
    assert r.on_event("clock_start", snap(1), S, 3.0) == [("off", "celebration")]
    assert r.tick(8.0) == []


def test_second_goal_replaces_the_first_sequence():
    r = GoalRules()
    r.on_event("goal_home", snap(1), S, 0.0)
    r.tick(8.0)                                                              # goal_right on
    assert r.on_event("goal_guest", snap(1), S, 20.0) == [("off", "goal_right"), ("on", "goal_left")]
    assert r.on_event("goal_home", snap(1), S, 25.0) == [("off", "goal_left"), ("on", "celebration")]


def test_configurable_times_and_no_celebration():
    s = {**S, "times": {"celebration_s": 3, "goal_light_cap_s": 10}}
    r = GoalRules()
    r.on_event("goal_home", snap(1), s, 0.0)
    assert r.tick(3.0) == [("off", "celebration"), ("on", "goal_right")]
    assert r.tick(13.0) == [("off", "goal_right")]
    r = GoalRules()
    assert r.on_event("goal_home", snap(1), {**S, "home_celebration": False}, 0.0) == [("on", "goal_right")]
    r = GoalRules()
    no_light = {**S, "home_goal_light": False}
    r.on_event("goal_home", snap(1), no_light, 0.0)
    assert r.tick(8.0) == [("off", "celebration")] and r.active() is None


def test_other_events_change_nothing():
    r = GoalRules()
    for ev in ("penalty_home", "timeout_guest", "clock_stop", "period_end", "intermission_start", "game_end"):
        assert r.on_event(ev, snap(1), S, 0.0) == []


def test_auto_block_reasons():
    on = {**S, "auto": True, "presets": {"DEB_SENIOR": True}}
    assert auto_block(S, snap()) == "off"
    assert auto_block({**S, "auto": True}, snap()) is None           # no preset switch set: the senior modes use the light (#243)
    assert auto_block({**S, "auto": True}, snap(preset="DEB_U15")) == "preset"
    assert auto_block(on, snap()) is None
    assert auto_block(on, snap(disco=True)) == "disco"
    assert auto_block(on, snap(phase="shootout")) == "shootout"
    assert auto_block(on, snap(shootout=True)) == "shootout"
    assert auto_block(on, snap(preset="DEB_U11_A")) == "preset"
    assert auto_block(on, snap(preset="HOBBY_2X30")) == "preset"
    assert auto_block({**on, "presets": {"HOBBY_2X30": True}}, snap(preset="HOBBY_2X30")) is None
    assert auto_block({**on, "presets": {"DEB_SENIOR": False}}, snap()) == "preset"


def test_auto_block_pregame_and_postgame():
    """docs/SPEC.md 4.10: no goal light before the first faceoff, nor once the board shows the postgame display. The
    final time window (postgame delay) still lights a last-second goal entered after the end horn."""
    on = {**S, "auto": True, "presets": {"DEB_SENIOR": True}}
    assert auto_block(on, {**snap(), "pregame": {"active": True}}) == "pregame"
    assert auto_block(on, {**snap(), "pregame": {"active": False}}) is None
    assert auto_block(on, {**snap(phase="final"), "postgame": {"active": True, "board": False}}) is None
    assert auto_block(on, {**snap(phase="final"), "postgame": {"active": True, "board": True}}) == "postgame"
    assert auto_block(S, {**snap(), "pregame": {"active": True}}) == "off"


def test_preset_defaults():
    # #243: without an explicit switch only the Celtics senior modes use the light; youth, Hobby, Training and custom modes do not
    for k in ("DEB_SENIOR", "BEV_BAYERNLIGA", "FRIENDLY", "FRIENDLY_SHORT"):
        assert preset_enabled(S, k), k
    for k in ("custom_x", "DEB_U20", "DEB_U11_A", "DEB_U7", "HOBBY_2X30", "TRAINING", None):
        assert not preset_enabled(S, k), k
    chosen = {**S, "presets": {"DEB_SENIOR": False, "TRAINING": True, "custom_x": True}}
    assert preset_enabled(chosen, "TRAINING") and preset_enabled(chosen, "custom_x")
    assert not preset_enabled(chosen, "DEB_SENIOR") and preset_enabled(chosen, "FRIENDLY")


def test_existing_config_without_preset_switches_follows_the_new_default(tmp_path):
    import json

    from stadionuhr.lights.settings import LightSettings
    (tmp_path / "lights-settings.json").write_text(json.dumps({"auto": True, "presets": {}}))
    assert auto_block(LightSettings(tmp_path).get(), snap()) is None
    assert auto_block(LightSettings(tmp_path).get(), snap(preset="DEB_U15")) == "preset"
    (tmp_path / "lights-settings.json").write_text(json.dumps({"auto": True, "presets": {"DEB_SENIOR": False}}))
    assert auto_block(LightSettings(tmp_path).get(), snap()) == "preset"


def test_validate_settings_clamps_and_rejects():
    v = rules.clean_times({"celebration_s": 200, "goal_light_cap_s": 1})
    assert v == {"celebration_s": rules.TIME_LIMITS["celebration_s"][1], "goal_light_cap_s": rules.TIME_LIMITS["goal_light_cap_s"][0]}
