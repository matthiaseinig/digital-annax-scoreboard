"""Training mode (issue #29): the fourth Eisdisco kind, music only, its own playlist and its own per-mode memory."""
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sound_fakes import make_service

from stadionuhr import modememory
from stadionuhr.engine import Engine
from stadionuhr.remote.commands import CommandError, Dispatcher
from stadionuhr.server import create_app
from stadionuhr.sound.board import OWN_LISTS, TRAINING_ID
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.wallclock import WallClock

LOCAL = ("127.0.0.1", 5000)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(modememory, "VOLUME_SETTLE_S", 0.05)
    svc = make_service(tmp_path / "snd")
    wall = WallClock(now=lambda: datetime(2026, 11, 25, 17, 30, tzinfo=timezone.utc), synced=lambda: True,
                     known=lambda: True, ttl=0)
    engine = Engine(MockTransport(), Scoreboard(), wallclock=wall)
    app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", sound=svc)
    return TestClient(app, client=LOCAL), app, engine, svc, tmp_path / "data"


def test_training_is_a_kind_of_the_eisdisco_mechanism(rig):
    c, app, engine, svc, _ = rig
    assert "training" in modememory.KINDS
    s = c.post("/api/disco", json={"active": True, "kind": "training"}).json()
    assert s["disco"] == {"active": True, "kind": "training"}
    assert s["idle_clock"]["active"] is True and s["idle_clock"]["time"] == "18:30"      # the time of day on the board
    r = c.post("/api/clock/start")
    assert r.status_code == 409 and "Training is on" in r.text                     # no game clock
    assert c.post("/api/disco", json={"active": True, "kind": "free"}).json()["disco"]["kind"] == "free"
    assert c.post("/api/disco", json={"active": True, "kind": "training"}).json()["disco"]["kind"] == "training"
    assert c.post("/api/disco", json={"active": False}).json()["disco"] == {"active": False, "kind": None}
    assert c.post("/api/disco", json={"active": True, "kind": "nope"}).status_code == 422


def test_training_has_its_own_playlist_that_no_event_may_use(rig):
    c, app, engine, svc, _ = rig
    assert OWN_LISTS[TRAINING_ID] == "Training"
    ids = [p["id"] for p in svc.playlists()]
    assert ids[:4] == ["eisdisco", "freierlauf", "eiskunstlauf", "training"]
    with pytest.raises(Exception) as e:
        svc.set_event("goal_home", TRAINING_ID)
    assert getattr(e.value, "code", "") == "bad_binding"
    svc.update_playlist(TRAINING_ID, add_sound_ids=[svc.ids["b"]])
    c.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    svc.on_state(c.get("/api/state").json())
    assert svc.player_play()["ok"]
    assert svc.snapshot()["player"]["playlist_id"] == TRAINING_ID              # the default source while Training runs


def test_training_remembers_its_own_playlist_and_volume(rig):
    c, app, engine, svc, _ = rig
    c.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    assert c.put("/api/mode-memory", json={"playlist": "training"}).json()["mode"] == "training"
    c.post("/api/sound/volume", json={"master": 0.35, "mode": "training"}).raise_for_status()
    app.state.mode_memory.flush()
    c.post("/api/disco", json={"active": True, "kind": "figure"}).raise_for_status()
    c.post("/api/sound/volume", json={"master": 0.8, "mode": "figure"}).raise_for_status()
    app.state.mode_memory.flush()
    c.post("/api/disco", json={"active": False}).raise_for_status()
    c.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    mem = c.get("/api/mode-memory").json()
    assert (mem["mode"], mem["playlist"], mem["volume"]) == ("training", "training", 0.35)
    assert svc.snapshot()["volume"]["master"] == 0.35


def test_a_volume_tag_training_is_known(rig):
    c, *_ = rig
    assert c.post("/api/sound/volume", json={"master": 0.5, "mode": "training"}).status_code == 200
    assert c.put("/api/mode-memory", json={"playlist": "training", "mode": "training"}).status_code == 200


def test_a_backup_keeps_the_training_memory(rig):
    from stadionuhr.backup import validate_config
    validate_config({"mode_memory": {"training": {"playlist": "training", "volume": 0.4}}})


def test_the_remote_command_channel_names_training(rig):
    c, app, engine, svc, _ = rig
    c.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    with pytest.raises(CommandError, match="Training is on"):
        Dispatcher(engine).run("start", {})


def test_the_config_file_keeps_the_training_memory(rig):
    c, app, engine, svc, data = rig
    c.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    c.put("/api/mode-memory", json={"playlist": "training"}).raise_for_status()
    assert json.loads((data / "config.json").read_text())["mode_memory"]["training"] == {"playlist": "training"}
