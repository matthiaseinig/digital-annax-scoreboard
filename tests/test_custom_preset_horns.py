"""Custom modes keep their three horn switches (#172): POST /api/presets/custom accepts ``horns``, GET returns them, an old saved
preset without them loads with today's defaults, and starting the preset applies them to the board."""
import json

import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.presets import Preset
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
BASE = {"label": "Hobby", "periods": 2, "period_minutes": 15}
HORNS = {"period_end": False, "intermission_end": True, "timeout_end": False}


@pytest.fixture
def rig(tmp_path):
    engine = Engine(MockTransport(), Scoreboard())
    with TestClient(create_app(engine, tmp_path / "cap", data_dir=tmp_path), client=LOCAL) as c:
        yield c, engine


def test_the_whole_body_the_panel_sends_is_accepted_and_the_horns_come_back(rig):
    c, _ = rig
    # what start.js sends: every field of the form, the horns object, running_time from its defaults
    body = {**BASE, "intermission_minutes": 5, "timeouts_per_team": 2, "timeout_seconds": 60, "count_down": True, "shift_horn": True,
            "shift_interval_s": 90, "running_time": False, "horns": HORNS}
    r = c.post("/api/presets/custom", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["horns"] == HORNS
    assert c.get("/api/presets/custom").json()[0]["horns"] == HORNS
    assert c.get("/api/presets/custom/" + r.json()["key"]).json()["horns"] == HORNS


def test_a_saved_custom_preset_can_be_saved_again_as_the_panel_sends_it_back(rig):
    c, _ = rig
    saved = c.post("/api/presets/custom", json={**BASE, "horns": HORNS}).json()
    again = {k: v for k, v in saved.items() if k != "custom"}
    r = c.post("/api/presets/custom", json={**again, "label": "Hobby 2"})
    assert r.status_code == 200, r.text
    assert r.json()["horns"] == HORNS


def test_horns_are_optional_an_old_preset_has_none(rig):
    c, _ = rig
    r = c.post("/api/presets/custom", json=BASE)
    assert r.status_code == 200, r.text
    assert r.json().get("horns") is None
    assert c.get("/api/presets/custom/" + r.json()["key"]).status_code == 200


@pytest.mark.parametrize("horns", [{"period_end": "maybe"}, {"period_end": "false"}, {"period_end": 0}, {"period_end": 1}, {"period_end": True, "evil": True}, {"shift_enabled": True}, "all", 3])
def test_horns_are_validated(rig, horns):
    c, _ = rig
    assert c.post("/api/presets/custom", json={**BASE, "horns": horns}).status_code == 422


def test_a_partial_horns_object_fills_the_rest_with_the_defaults(rig):
    c, _ = rig
    r = c.post("/api/presets/custom", json={**BASE, "horns": {"period_end": False}})
    assert r.status_code == 200, r.text
    assert r.json()["horns"] == {"period_end": False, "intermission_end": True, "timeout_end": True}


def test_starting_the_preset_applies_its_horns(rig):
    c, engine = rig
    key = c.post("/api/presets/custom", json={**BASE, "horns": HORNS}).json()["key"]
    c.post("/api/preset", json={"key": "DEB_SENIOR"}).raise_for_status()
    h = engine.board.horns
    h.period_end = h.intermission_end = h.timeout_end = True
    c.post("/api/preset", json={"key": key}).raise_for_status()
    assert (h.period_end, h.intermission_end, h.timeout_end) == (False, True, False)


def test_a_preset_without_horns_sets_all_three_switches_on(rig):
    c, engine = rig
    key = c.post("/api/presets/custom", json=BASE).json()["key"]
    h = engine.board.horns
    h.period_end = h.intermission_end = h.timeout_end = False
    c.post("/api/preset", json={"key": key}).raise_for_status()
    assert (h.period_end, h.intermission_end, h.timeout_end) == (True, True, True)


OFF = {"period_end": False, "intermission_end": False, "timeout_end": False}


def switches(b):
    return (b.horns.period_end, b.horns.intermission_end, b.horns.timeout_end)


def board_with(horns, **kw):
    custom = Preset("CUSTOM_OFF", "Off", 2, 15, horns=horns)
    return Scoreboard(preset_lookup=lambda k: custom if k == "CUSTOM_OFF" else None, **kw)


@pytest.mark.parametrize("key", ["DEB_SENIOR", "TRAINING", "DEB_U7", "FRIENDLY"])
def test_a_custom_modes_horns_do_not_carry_over_into_a_later_built_in_mode(key):
    b = board_with(OFF)
    b.apply_preset("CUSTOM_OFF")
    assert switches(b) == (False, False, False)
    b.apply_preset(key)
    assert switches(b) == (True, True, True)


def test_the_api_path_custom_then_built_in(rig):
    c, engine = rig
    k = c.post("/api/presets/custom", json={**BASE, "horns": OFF}).json()["key"]
    c.post("/api/preset", json={"key": k}).raise_for_status()
    assert switches(engine.board) == (False, False, False)
    c.post("/api/preset", json={"key": "DEB_SENIOR"}).raise_for_status()
    assert switches(engine.board) == (True, True, True)
    assert c.get("/api/state").json()["horns"]["period_end"] is True


def test_the_pregame_sheet_path_sets_the_switches_both_ways():
    b = board_with(OFF)
    b.change_preset("CUSTOM_OFF")
    assert switches(b) == (False, False, False)
    b.change_preset("DEB_SENIOR")
    assert switches(b) == (True, True, True)


def test_a_mid_game_mode_change_applies_the_switches_both_ways():
    b = board_with(OFF)
    b.begin_game()
    b.change_preset_midgame("CUSTOM_OFF")
    assert switches(b) == (False, False, False)
    b.change_preset_midgame("DEB_SENIOR")
    assert switches(b) == (True, True, True)


def test_a_server_start_with_a_custom_default_preset_applies_its_horns():
    assert switches(board_with(OFF, preset="CUSTOM_OFF")) == (False, False, False)
    assert switches(board_with(None, preset="CUSTOM_OFF")) == (True, True, True)
    assert switches(Scoreboard()) == (True, True, True)


def test_the_stored_config_has_no_horns_key_when_there_are_none(rig, tmp_path):
    c, _ = rig
    c.post("/api/presets/custom", json=BASE).raise_for_status()
    c.post("/api/presets/custom", json={**BASE, "label": "Other", "horns": HORNS}).raise_for_status()
    stored = json.loads((tmp_path / "config.json").read_text())["custom_presets"]
    assert "horns" not in stored["CUSTOM_HOBBY"]
    assert stored["CUSTOM_OTHER"]["horns"] == HORNS


def test_the_built_in_modes_are_unchanged(rig):
    c, _ = rig
    assert all("horns" not in p for p in c.get("/api/presets").json())
