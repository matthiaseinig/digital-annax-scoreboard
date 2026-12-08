"""The intermission warning horn (#253): one 3 s horn 3 minutes before an intermission ends, from U13 upward, switchable per
mode and per game, never in multi-field mode, test mode, "Tafel nicht ansteuern" or for an intermission not longer than the warning."""
import time

import pytest

from stadionuhr.engine import Engine
from stadionuhr.presets import PRESETS, Preset
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

WARNED = ["DEB_SENIOR", "BEV_BAYERNLIGA", "DEB_U20", "DEB_U17", "DEB_U15", "DEB_U13", "FRIENDLY", "FRIENDLY_SHORT", "HOBBY_2X30"]
NOT_WARNED = ["DEB_U11_D", "DEB_U11_A", "DEB_U9_A", "DEB_U9_B", "DEB_U7", "U11_TURNIER_GRUPPE", "U11_TURNIER_PLATZ", "TRAINING"]
T0 = 1000.0


def warnings(b, start, seconds, step=0.25):
    """Tick a board from ``start`` for ``seconds`` and return (time, event) of every warning horn."""
    out, t = [], start
    while t <= start + seconds:
        b.tick(t)
        out += [(round(t - start, 2), e) for e in b.drain_events() if e.get("reason") == "intermission_warning"]
        t += step
    return out


def into_intermission(b, now=T0):
    b.end_period(now)
    b.drain_events()
    assert b.phase == "intermission" and b.intermission.active
    return now


def test_the_celtics_default_is_the_senior_variant_with_15_minutes():
    assert PRESETS["DEB_SENIOR"].intermission_minutes == 15
    assert PRESETS["BEV_BAYERNLIGA"].intermission_minutes == 18      # stays a variant
    src = open("stadionuhr/web/panel/start.js", encoding="utf-8").read()
    assert "const seniorMain = by.DEB_SENIOR || by.BEV_BAYERNLIGA" in src
    assert "[seniorMain, by.BEV_BAYERNLIGA, ...builtIn" in src
    assert "variants.find(p => p.key === defaultKey) || seniorMain" in src       # the stored choice wins


@pytest.mark.parametrize("key", WARNED)
def test_one_three_second_warning_at_three_minutes_left(key):
    p = PRESETS[key]
    assert p.intermission_warning_s == 180
    b = Scoreboard(preset=key)
    into_intermission(b)
    got = warnings(b, T0, p.intermission_minutes * 60 + 5)
    assert len(got) == 1
    at, ev = got[0]
    assert abs(at - (p.intermission_minutes * 60 - 180)) <= 0.5
    assert ev == {"type": "horn", "pattern": "warn", "reason": "intermission_warning"}


@pytest.mark.parametrize("key", NOT_WARNED)
def test_no_warning_for_u11_u9_and_smaller_or_training(key):
    p = PRESETS[key]
    assert p.intermission_warning_s == 0
    b = Scoreboard(preset=key)
    assert b.horns.intermission_warning is False
    b.intermission.start(600, T0)       # even a long intermission
    b.phase = "intermission"
    assert warnings(b, T0, 605) == []


def test_off_per_preset_and_per_game():
    b = Scoreboard(preset="DEB_SENIOR")
    b.horns.intermission_warning = False                  # Modus > Dieses Spiel > Hupen
    into_intermission(b)
    assert warnings(b, T0, 905) == []
    off = Preset("CUSTOM_X", "x", 3, 20, intermission_warning_s=0)
    b2 = Scoreboard(preset="CUSTOM_X", preset_lookup=lambda k: off if k == "CUSTOM_X" else None)
    into_intermission(b2)
    assert warnings(b2, T0, 905) == []


def test_a_custom_mode_with_its_own_seconds():
    p = Preset("CUSTOM_Y", "y", 3, 20, intermission_warning_s=60)
    b = Scoreboard(preset="CUSTOM_Y", preset_lookup=lambda k: p if k == "CUSTOM_Y" else None)
    into_intermission(b)
    got = warnings(b, T0, 905)
    assert len(got) == 1 and abs(got[0][0] - 840) <= 0.5


def test_the_game_switch_comes_back_with_the_next_mode():
    b = Scoreboard(preset="DEB_SENIOR")
    b.horns.intermission_warning = False
    b.apply_preset("DEB_SENIOR")
    assert b.horns.intermission_warning is True


@pytest.mark.parametrize("seconds", [60, 150, 180])
def test_no_warning_for_a_short_intermission(seconds):
    b = Scoreboard(preset="DEB_SENIOR")
    b.intermission_s = seconds
    into_intermission(b)
    assert warnings(b, T0, seconds + 5) == []


def test_no_warning_when_the_intermission_is_skipped():
    b = Scoreboard(preset="DEB_SENIOR")
    into_intermission(b)
    assert warnings(b, T0, 700) == []
    b.start_clock()                     # the operator starts the next period: the intermission is skipped
    b.drain_events()
    assert not b.intermission.active
    assert warnings(b, T0 + 700, 400) == []


def test_no_warning_without_an_intermission():
    b = Scoreboard(preset="DEB_SENIOR")
    b.intermission_s = 0
    b.end_period(T0)
    assert not b.intermission.active
    assert warnings(b, T0, 900) == []


def test_no_warning_in_a_manual_break_inside_a_period():
    b = Scoreboard(preset="DEB_SENIOR")
    b.start_intermission()
    b.intermission.start(600, T0)
    assert b.intermission_resumes
    assert warnings(b, T0, 605) == []


def test_no_warning_in_multi_field_mode():
    b = Scoreboard(preset="DEB_SENIOR")
    b.game_events_locked = lambda: True
    into_intermission(b)
    assert warnings(b, T0, 905) == []


def test_a_stall_past_the_moment_drops_it():
    b = Scoreboard(preset="DEB_SENIOR")
    into_intermission(b)
    b.tick(T0 + 735)                    # the loop stalled across the 3:00 mark: 165 s are left, 15 s late
    assert [e for e in b.drain_events() if e.get("reason") == "intermission_warning"] == []
    assert warnings(b, T0 + 735.25, 170) == []


def test_no_replay_after_a_restart_or_resume():
    b = Scoreboard(preset="DEB_SENIOR")
    into_intermission(b)
    assert len(warnings(b, T0, 760)) == 1                    # sounded at 12:00 elapsed; now 2:20 are left
    saved = {**b.export_state(), "intermission_remaining": 140.0}      # what the save holds at that instant
    r = Scoreboard(preset="DEB_SENIOR")
    r.import_state(saved)
    assert r.intermission.active
    assert warnings(r, r.intermission.ends_at - 140, 145) == []                  # the restart (and every later tick) stays quiet
    # a restart before the warning still gets it once
    b2 = Scoreboard(preset="DEB_SENIOR")
    into_intermission(b2)
    warnings(b2, T0, 100)
    r2 = Scoreboard(preset="DEB_SENIOR")
    r2.import_state({**b2.export_state(), "intermission_remaining": 800.0})
    assert len(warnings(r2, r2.intermission.ends_at - 800, 805)) == 1


def test_the_state_shows_the_switch():
    b = Scoreboard(preset="DEB_SENIOR")
    h = b.snapshot()["horns"]
    assert h["intermission_warning"] is True and h["intermission_warning_s"] == 180


# ---- engine: what reaches the line and the devices -------------------------------------------------------------
def rig(**kw):
    t, b = MockTransport(), Scoreboard(preset="DEB_SENIOR")
    e = Engine(t, b, auto_send=True)
    seen = []
    e.add_listener(seen.append)
    for k, v in kw.items():
        setattr(e, k, v)
    b.phase = "intermission"
    b.intermission.start(185, time.monotonic() - 6)          # 179 s left: inside the warning window
    return t, b, e, seen


def horn_frames(t):
    time.sleep(0.4)
    return [f for f in t.sent if f[:1] == b"f"]


def test_engine_sounds_one_3s_blast_and_tells_the_devices():
    t, b, e, seen = rig()
    e.step()
    e.step()
    assert [x["pattern"] for x in seen if x.get("reason") == "intermission_warning"] == ["warn"]
    from stadionuhr import protocol
    assert sum(len(f) for f in horn_frames(t)) >= len(protocol.encode_horn(2.9))


@pytest.mark.parametrize("flag", ["board_mute", "test_mode_on"])
def test_engine_no_warning_when_muted_or_in_test_mode(flag):
    t, b, e, seen = rig(**{flag: True})
    e.step()
    assert [x for x in seen if x.get("reason") == "intermission_warning"] == []
    assert horn_frames(t) == []


def test_engine_no_warning_over_a_manual_horn_or_a_lease():
    t, b, e, seen = rig()
    e._horn_busy = True                  # a manual blast sounds or is queued
    e.step()
    assert horn_frames(t) == []
    e._horn_busy = False


# ---- API: the field of a custom mode and the per-game switch ---------------------------------------------------
def test_custom_mode_keeps_the_warning_field_and_the_game_switch_works(tmp_path):
    from fastapi.testclient import TestClient
    from stadionuhr.server import create_app
    engine = Engine(MockTransport(), Scoreboard())
    base = {"label": "Warn", "periods": 3, "period_minutes": 20}
    with TestClient(create_app(engine, tmp_path / "cap", data_dir=tmp_path), client=("127.0.0.1", 5000)) as c:
        r = c.post("/api/presets/custom", json={**base, "intermission_warning_s": 120})
        assert r.status_code == 200 and r.json()["intermission_warning_s"] == 120
        assert c.post("/api/presets/custom", json={**base, "intermission_warning_s": True}).status_code == 422
        assert c.post("/api/presets/custom", json={**base, "intermission_warning_s": 601}).status_code == 422
        old = c.post("/api/presets/custom", json=base).json()
        assert old["intermission_warning_s"] == 0                      # a mode saved before has no warning
        assert [p["intermission_warning_s"] for p in c.get("/api/presets").json() if p["key"] == "DEB_SENIOR"] == [180]
        assert c.post("/api/horns", json={"intermission_warning": False}).json()["horns"]["intermission_warning"] is False
        assert engine.board.horns.intermission_warning is False
        assert c.post("/api/horns", json={"intermission_warning": True}).json()["horns"]["intermission_warning"] is True


def test_an_old_save_without_the_keys_takes_the_restored_modes_switch():
    saved = Scoreboard(preset="DEB_U11_A").export_state()
    for k in ("intermission_warning", "intermission_warning_s"):
        saved["horns"].pop(k, None)
    r = Scoreboard(preset="DEB_SENIOR")                    # booted in a mode that warns
    r.import_state(saved)
    assert r.preset.key == "DEB_U11_A" and r.horns.intermission_warning is False
    saved = Scoreboard(preset="DEB_U13").export_state()
    for k in ("intermission_warning", "intermission_warning_s"):
        saved["horns"].pop(k, None)
    r2 = Scoreboard(preset="DEB_U11_A")
    r2.import_state(saved)
    assert r2.horns.intermission_warning is True and r2.horns.intermission_warning_s == 180


def test_restarting_the_intermission_after_the_warning():
    b = Scoreboard(preset="DEB_SENIOR")
    into_intermission(b)
    assert len(warnings(b, T0, 760)) == 1
    b.start_intermission(150)                              # already inside the warning time: nothing more
    b.intermission.start(150, T0 + 760)
    assert warnings(b, T0 + 760, 155) == []
    b.intermission.start(600, T0 + 1000)                   # a longer new break may warn again
    assert len(warnings(b, T0 + 1000, 605)) == 1
