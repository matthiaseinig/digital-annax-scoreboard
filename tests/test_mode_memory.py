"""Eiskunstlauf mode and the per-mode memory of the last settings (issue #20)."""
import json
import time
from pathlib import Path
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sound_fakes import make_service

from stadionuhr import modememory
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.wallclock import WallClock

LOCAL = ("127.0.0.1", 5000)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(modememory, "VOLUME_SETTLE_S", 0.05)
    svc = make_service(tmp_path / "snd")
    wall = WallClock(now=lambda: datetime(2026, 11, 22, 18, 45, tzinfo=timezone.utc), synced=lambda: True,
                     known=lambda: True, ttl=0)
    engine = Engine(MockTransport(), Scoreboard(), wallclock=wall)
    app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", sound=svc)
    return TestClient(app, client=LOCAL), app, engine, svc, tmp_path / "data"


def settle(app):
    app.state.mode_memory.flush()


def set_volume(c, app, v):
    """Like the panel: the slider names the mode it was moved in."""
    c.post("/api/sound/volume", json={"master": v, "mode": modememory.mode_key(app.state.mode_memory.engine)}).raise_for_status()
    settle(app)


def volume(svc):
    return svc.snapshot()["volume"]["master"]


# ---- the mode ---------------------------------------------------------------------------------------------------
def test_eiskunstlauf_is_the_eisdisco_mechanism_with_kind_figure(rig):
    c, app, engine, svc, _ = rig
    s = c.post("/api/disco", json={"active": True, "kind": "figure"}).json()
    assert s["disco"] == {"active": True, "kind": "figure"}
    assert s["idle_clock"]["active"] is True and s["idle_clock"]["time"] == "19:45"      # the board shows the time of day
    assert s["home"]["score"] == 0
    r = c.post("/api/clock/start")
    assert r.status_code == 409 and "Eiskunstlauf" in r.text                      # no game clock
    assert c.post("/api/disco", json={"active": True, "kind": "free"}).json()["disco"]["kind"] == "free"
    assert c.post("/api/disco", json={"active": True, "kind": "figure"}).json()["disco"]["kind"] == "figure"
    assert c.post("/api/disco", json={"active": False}).json()["disco"] == {"active": False, "kind": None}


def test_eiskunstlauf_has_its_own_playlist_the_player_starts_on(rig):
    c, app, engine, svc, _ = rig
    ids = [p["id"] for p in svc.playlists()]
    assert ids[:3] == ["eisdisco", "freierlauf", "eiskunstlauf"]
    assert next(p for p in svc.playlists() if p["id"] == "eiskunstlauf")["name"] == "Eiskunstlauf"
    svc.update_playlist("eiskunstlauf", add_sound_ids=[svc.ids["a"]])
    with pytest.raises(Exception) as e:
        svc.set_event("goal_home", "eiskunstlauf")
    assert getattr(e.value, "code", "") == "bad_binding"
    c.post("/api/disco", json={"active": True, "kind": "figure"}).raise_for_status()
    svc.on_state(c.get("/api/state").json())
    assert svc.player_play()["ok"]
    assert svc.snapshot()["player"]["playlist_id"] == "eiskunstlauf"


# ---- the memory ---------------------------------------------------------------------------------------------------
def test_nothing_is_remembered_before_the_operator_sets_something(rig):
    c, *_ = rig
    mem = c.get("/api/mode-memory").json()
    assert mem["playlist"] is None and mem["volume"] is None


def test_every_mode_remembers_its_own_playlist_and_volume(rig):
    c, app, engine, svc, _ = rig
    for kind, pl, vol in (("disco", "eisdisco", 0.3), ("free", "freierlauf", 0.5), ("figure", "eiskunstlauf", 0.7)):
        c.post("/api/disco", json={"active": True, "kind": kind}).raise_for_status()
        assert c.put("/api/mode-memory", json={"playlist": pl}).json()["mode"] == kind
        set_volume(c, app, vol)
    c.post("/api/preset", json={"key": "FRIENDLY"}).raise_for_status()
    assert c.get("/api/mode-memory").json() == {"mode": "FRIENDLY", "playlist": None, "volume": None, "scene": None}
    c.put("/api/mode-memory", json={"playlist": "pl1", "mode": "FRIENDLY"}).raise_for_status()      # the pregame names its mode
    set_volume(c, app, 0.9)
    for kind, pl, vol in (("disco", "eisdisco", 0.3), ("free", "freierlauf", 0.5), ("figure", "eiskunstlauf", 0.7)):
        c.post("/api/disco", json={"active": True, "kind": kind}).raise_for_status()
        mem = c.get("/api/mode-memory").json()
        assert (mem["mode"], mem["playlist"], mem["volume"]) == (kind, pl, vol)
        assert volume(svc) == vol                                  # restored when the mode started
        c.post("/api/disco", json={"active": False})
    c.post("/api/preset", json={"key": "FRIENDLY"}).raise_for_status()
    assert c.get("/api/mode-memory").json()["playlist"] == "pl1" and volume(svc) == 0.9
    c.post("/api/preset", json={"key": "DEB_SENIOR"}).raise_for_status()
    assert c.get("/api/mode-memory").json()["volume"] is None       # a mode never set keeps the current volume
    assert volume(svc) == 0.9


def test_restoring_never_plays_and_never_overrides_musik_stopp(rig):
    c, app, engine, svc, _ = rig
    c.post("/api/disco", json={"active": True, "kind": "free"}).raise_for_status()
    set_volume(c, app, 0.4)
    c.post("/api/disco", json={"active": False})
    set_volume(c, app, 0.8)
    svc.lock_music()                                               # internal since issue #372 (no route sets it)
    assert svc.snapshot()["locked"] is True
    c.post("/api/disco", json={"active": True, "kind": "free"}).raise_for_status()
    sn = svc.snapshot()
    assert sn["locked"] is True                                    # MUSIK STOPP stays
    assert sn["volume"]["master"] == 0.4
    assert not sn["music"].get("playing") and svc.fake_player.started() == []     # nothing started by itself


def test_restore_does_not_start_music_without_musik_stopp_either(rig):
    c, app, engine, svc, _ = rig
    c.post("/api/disco", json={"active": True, "kind": "figure"}).raise_for_status()
    set_volume(c, app, 0.6)
    c.post("/api/preset", json={"key": "FRIENDLY"}).raise_for_status()
    c.post("/api/disco", json={"active": True, "kind": "figure"}).raise_for_status()
    assert svc.fake_player.started() == [] and not svc.snapshot()["music"].get("playing")


def test_a_failing_sound_process_never_blocks_a_mode_start(rig, monkeypatch):
    c, app, engine, svc, _ = rig
    c.post("/api/disco", json={"active": True, "kind": "free"}).raise_for_status()
    set_volume(c, app, 0.4)
    c.post("/api/disco", json={"active": False})

    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(app.state.mode_memory.sound, "request", boom)
    assert c.post("/api/disco", json={"active": True, "kind": "free"}).status_code == 200


def test_the_memory_is_part_of_the_settings_file_and_survives_a_restart(rig, tmp_path):
    c, app, engine, svc, data = rig
    c.post("/api/disco", json={"active": True, "kind": "figure"}).raise_for_status()
    c.put("/api/mode-memory", json={"playlist": "eiskunstlauf"}).raise_for_status()
    set_volume(c, app, 0.65)
    cfg = json.loads((data / "config.json").read_text())
    assert cfg["mode_memory"] == {"figure": {"playlist": "eiskunstlauf", "volume": 0.65}}
    engine2 = Engine(MockTransport(), Scoreboard())
    app2 = create_app(engine2, tmp_path / "c2", data_dir=data, sound=make_service(tmp_path / "snd2"))
    c2 = TestClient(app2, client=LOCAL)
    c2.post("/api/disco", json={"active": True, "kind": "figure"}).raise_for_status()
    assert c2.get("/api/mode-memory").json() == {"mode": "figure", "playlist": "eiskunstlauf", "volume": 0.65, "scene": None}


def test_a_volume_drag_writes_the_settings_once_after_it_rests(rig, monkeypatch):
    c, app, engine, svc, data = rig
    writes = []
    real = app.state.mode_memory.config.update
    monkeypatch.setattr(app.state.mode_memory.config, "update", lambda *a, **k: writes.append(a[0]) or real(*a, **k))
    c.post("/api/disco", json={"active": True, "kind": "free"}).raise_for_status()
    for v in (0.1, 0.2, 0.3, 0.4):
        c.post("/api/sound/volume", json={"master": v}).raise_for_status()
    time.sleep(0.4)
    assert writes == ["mode_memory"]
    assert c.get("/api/mode-memory").json()["volume"] == 0.4


def test_the_memory_route_refuses_bad_bodies_and_other_fields(rig):
    c, *_ = rig
    assert c.put("/api/mode-memory", json={"playlist": ""}).status_code == 422
    assert c.put("/api/mode-memory", json={"playlist": "x" * 65}).status_code == 422
    assert c.put("/api/mode-memory", json={"playlist": "a", "volume": 2}).status_code == 422
    for bad in ({"playlist": "a\x00b"}, {"playlist": "a\nb"}, {"playlist": "a b"}, {"playlist": "ä"}, {"scene": "a\x07"},
                {"scene": "x" * 41}, {"scene": ""}, {"playlist": "a", "scene": "Show"}, {}):
        assert c.put("/api/mode-memory", json=bad).status_code == 422, bad


def test_memory_stays_bounded(rig):
    c, app, engine, svc, _ = rig
    m = app.state.mode_memory
    for i in range(modememory.MAX_MODES + 10):
        m.remember(playlist="p", key=f"CUSTOM_{i}")
    mem = app.state.mode_memory.config.get("mode_memory")
    assert len(mem) == modememory.MAX_MODES and f"CUSTOM_{modememory.MAX_MODES + 9}" in mem and "CUSTOM_0" not in mem




# ---- review round: idle volume, the race, playing music, the light scene ---------------------------------------------
def test_a_volume_set_while_no_mode_runs_is_not_saved_under_the_last_game_mode(rig):
    c, app, engine, svc, _ = rig
    c.post("/api/preset", json={"key": "FRIENDLY"}).raise_for_status()
    set_volume(c, app, 0.7)
    assert c.get("/api/mode-memory").json()["volume"] == 0.7
    c.post("/api/sound/volume", json={"master": 0.2, "mode": ""}).raise_for_status()      # the start page's slider says "no mode"
    settle(app)
    assert app.state.mode_memory.get("FRIENDLY")["volume"] == 0.7


def test_a_slider_event_lands_in_the_mode_it_was_made_in_not_in_the_one_running_by_then(rig):
    c, app, engine, svc, _ = rig
    c.post("/api/disco", json={"active": True, "kind": "disco"}).raise_for_status()
    c.post("/api/disco", json={"active": True, "kind": "figure"}).raise_for_status()      # the mode switched meanwhile
    c.post("/api/sound/volume", json={"master": 0.33, "mode": "disco"}).raise_for_status()   # the late Eisdisco event
    settle(app)
    assert app.state.mode_memory.get("disco")["volume"] == 0.33
    assert app.state.mode_memory.get("figure")["volume"] is None
    assert c.post("/api/sound/volume", json={"master": 0.5, "mode": "bad mode"}).status_code == 422


def test_only_known_modes_are_accepted_as_a_mode_tag(rig):
    c, app, engine, svc, _ = rig
    for tag in ("NOPE", "figure2", "x" * 64):
        assert c.post("/api/sound/volume", json={"master": 0.5, "mode": tag}).status_code == 422, tag
        assert c.put("/api/mode-memory", json={"scene": "X", "mode": tag}).status_code == 422, tag
    for tag in ("disco", "free", "figure", "FRIENDLY", ""):
        assert c.post("/api/sound/volume", json={"master": 0.5, "mode": tag}).status_code == 200, tag
        assert c.put("/api/mode-memory", json={"scene": "X", "mode": tag}).status_code == 200, tag
    settle(app)
    assert set(app.state.config.get("mode_memory")) == {"disco", "free", "figure", "FRIENDLY"}


def test_the_mode_is_read_before_the_sound_call_for_a_request_without_a_tag(rig, monkeypatch):
    c, app, engine, svc, _ = rig
    c.post("/api/disco", json={"active": True, "kind": "free"}).raise_for_status()
    snd = app.state.mode_memory.sound
    real = snd.request

    def switching(op, *a, **k):
        if op == "volume":
            engine.disco_kind = "figure"            # the mode changes while the sound call is under way
        return real(op, *a, **k)
    monkeypatch.setattr(snd, "request", switching)
    c.post("/api/sound/volume", json={"master": 0.44}).raise_for_status()
    settle(app)
    mem = app.state.mode_memory
    assert mem.get("free")["volume"] == 0.44 and mem.get("figure")["volume"] is None


def test_restoring_leaves_the_volume_alone_while_music_plays(rig):
    c, app, engine, svc, _ = rig
    c.post("/api/disco", json={"active": True, "kind": "figure"}).raise_for_status()
    set_volume(c, app, 0.7)
    c.post("/api/disco", json={"active": False})
    c.post("/api/disco", json={"active": True, "kind": "free"}).raise_for_status()
    set_volume(c, app, 0.3)
    svc.update_playlist("freierlauf", add_sound_ids=[svc.ids["a"]])
    svc.on_state(c.get("/api/state").json())
    assert svc.player_play()["ok"] and svc.snapshot()["music"]["playing"]
    c.post("/api/disco", json={"active": True, "kind": "figure"}).raise_for_status()     # switch while the music plays
    assert volume(svc) == 0.3                                        # no jump under the listeners
    assert c.get("/api/mode-memory").json()["volume"] == 0.7        # still remembered for the next start


def test_the_light_scene_is_remembered_per_mode_and_never_pressed(rig):
    c, app, engine, svc, _ = rig
    c.post("/api/disco", json={"active": True, "kind": "figure"}).raise_for_status()
    assert c.put("/api/mode-memory", json={"scene": "Kuer"}).json()["scene"] == "Kuer"
    c.post("/api/disco", json={"active": True, "kind": "free"}).raise_for_status()
    assert c.get("/api/mode-memory").json()["scene"] is None
    c.post("/api/disco", json={"active": True, "kind": "figure"}).raise_for_status()
    assert c.get("/api/mode-memory").json()["scene"] == "Kuer"      # offered again; starting the mode pressed nothing


def test_a_pick_names_its_mode_or_falls_back_to_the_running_one(rig):
    c, app, engine, svc, _ = rig
    assert c.put("/api/mode-memory", json={"playlist": "pl1", "mode": "FRIENDLY"}).json()["mode"] == "FRIENDLY"
    assert app.state.mode_memory.get("FRIENDLY")["playlist"] == "pl1"
    assert c.put("/api/mode-memory", json={"scene": "X", "mode": ""}).status_code == 200      # the panel says: no mode
    assert app.state.mode_memory.get("FRIENDLY")["scene"] is None


def test_a_pick_while_no_mode_runs_is_not_stored(rig):
    c, app, engine, svc, _ = rig
    assert modememory.active_key(engine) is None                     # a fresh clock: the start page
    assert c.put("/api/mode-memory", json={"scene": "X"}).status_code == 200
    assert app.state.config.get("mode_memory", {}) == {}
    c.post("/api/sound/volume", json={"master": 0.25}).raise_for_status()      # no tag, no mode: not saved either
    settle(app)
    assert app.state.config.get("mode_memory", {}) == {}


def test_a_pregame_pick_is_stored_under_the_selected_mode_and_preselected_next_start(rig):
    c, app, engine, svc, _ = rig
    c.post("/api/preset", json={"key": "FRIENDLY"}).raise_for_status()
    assert modememory.active_key(engine) is None                      # an untouched pregame: the server knows no mode in use
    assert c.get("/api/mode-memory").json()["playlist"] is None
    # the pregame page and the Musik tab tag the selected game mode, also before and right after "Spiel beginnen"
    assert c.put("/api/mode-memory", json={"playlist": "pl1", "mode": "FRIENDLY"}).json()["playlist"] == "pl1"
    assert app.state.mode_memory.get("FRIENDLY")["playlist"] == "pl1"
    c.post("/api/preset", json={"key": "FRIENDLY"}).raise_for_status()      # the next start of the mode
    assert c.get("/api/mode-memory").json()["playlist"] == "pl1"           # preselected for the panel
    # the start page and the Eismeister without a kind tag "": nothing is stored
    assert c.put("/api/mode-memory", json={"playlist": "pl2", "mode": ""}).status_code == 200
    assert app.state.mode_memory.get("FRIENDLY")["playlist"] == "pl1"


# ---- the panel wiring (the logic is in player_check.mjs) ------------------------------------------------------------
PANEL = Path(__file__).parent.parent / "stadionuhr" / "web" / "panel"


def test_the_player_follows_the_mode_and_every_volume_slider_names_its_mode():
    player = (PANEL / "player.js").read_text("utf-8")
    assert "mk !== lastMode) modeChanged()" in player and "mode: tag(state)" in player
    assert "tag: eisdiscKeyOf" in (PANEL / "eismeister.js").read_text("utf-8")           # the Eismeister tags only a running Eisdisco kind
    assert "first: s =>" in (PANEL / "eismeister.js").read_text("utf-8")                # the Eismeister's default list follows the mode
    # the top bar's volume button (topbar.js) is the one slider; it names the mode of the route it was moved in
    top = (PANEL / "topbar.js").read_text("utf-8")
    vm = (PANEL / "volume-math.js").read_text("utf-8")
    assert "masterVolume(v, volumeOptions(getRoute()))" in top and "{musik: true}" in vm and "{idle: true}" in vm
    for page in ("disco", "pregame", "sound", "start", "topbar", "eismeister"):
        assert "'/api/sound/volume', {master: v}" not in (PANEL / f"{page}.js").read_text("utf-8"), page
    eis = (PANEL / "eismeister.js").read_text("utf-8")
    assert "masterVolume" not in eis and "crescendo" not in eis                       # no in-page slider: the top bar's button (issue #50)
    assert "activeModeKeyOf" not in "".join(p.read_text("utf-8") for p in PANEL.glob("*.js"))


def test_the_light_scene_is_only_offered_by_the_panel_never_pressed_by_the_server():
    light = (PANEL / "light.js").read_text("utf-8")
    offer = light[light.index("export function sceneOfferButton"):light.index("export function errText")]
    assert "onclick" in offer and offer.count("press(") == 1                         # one press, inside the button's own onclick
    mem = Path(modememory.__file__).read_text("utf-8")
    assert ".press(" not in mem and "lights." not in mem                          # the memory module never reaches the light service


def test_the_pregame_page_keeps_picks_per_mode_and_the_light_scene_uses_the_selected_mode():
    pregame = (PANEL / "pregame.js").read_text("utf-8")
    assert "'/api/mode-memory', {playlist: sel, mode: modeKeyOf(state) || ''}" in pregame and "preselect(" in pregame
    assert "master.el, hall, scenes, offer.el, off, note" in pregame            # the offer sits below the scene buttons (800x480)
    assert "mode = modeKeyOf(state))" in (PANEL / "light.js").read_text("utf-8")
