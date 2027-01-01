"""Follow-ups of "Verwerfen" (#564): #575 the state tells a discard apart, #576 a mode picked on another device right after the
discard's reset stays, #579 the stored warm-up goes with the reset. The panel side of #575, #577 and #580 is
``node tests/pregame_575_check.mjs``."""
import shutil

import pytest

from test_pregame_564 import make, prepare


@pytest.mark.parametrize("pick", ["change_preset", "apply_preset"])      # the pregame's mode sheet, the Start page
def test_576_ac1_a_mode_picked_after_the_discards_reset_stays(tmp_path, monkeypatch, pick):
    engine, _app, c = make(tmp_path)
    with c:
        prepare(c)
        real, picked = engine.refresh_board, []

        def another_device():        # runs after the reset's hold, before the discard answers
            if not picked:
                picked.append(True)
                getattr(engine.board, pick)("HOBBY_2X30")
            real()

        monkeypatch.setattr(engine, "refresh_board", another_device)
        r = c.post("/api/pregame/discard")
        assert r.status_code == 200, r.text
        assert picked and c.get("/api/state").json()["preset"] == "HOBBY_2X30"


@pytest.mark.parametrize("route", ["/api/pregame/discard", "/api/reset"])
def test_579_ac1_a_power_cut_right_after_leaves_no_warm_up(tmp_path, route):
    data, cut = tmp_path / "data", tmp_path / "cut"
    data.mkdir()
    engine, _app, c = make(data)
    with c:
        engine.board.set_faceoff(engine.wallclock.now().timestamp() + 3600)      # an Eisplan entry with a planned start
        assert engine.board.sequence_on
        engine.autosave(force=True)
        assert (data / "warmup.json").exists(), "the repro needs the warm-up stored"
        r = c.post(route)
        assert r.status_code == 200, r.text
        shutil.copytree(data, cut)          # the card as it is when the power goes, before any autosave or shutdown
    assert not (cut / "warmup.json").exists()
    again, _app, c2 = make(cut)
    with c2:
        assert not again.board.sequence_on and c2.get("/api/state").json()["pregame"]["auto"] is None


def test_575_ac1_the_state_tells_a_discard_apart(tmp_path):
    _engine, _app, c = make(tmp_path)
    mark = lambda: c.get("/api/state").json()["pregame"]["discarded"]
    with c:
        prepare(c)
        assert mark() == 0
        c.post("/api/pregame/discard").raise_for_status()
        first = mark()
        assert first > 0
        prepare(c)
        assert mark() == first       # a new preparation is not a discard
        c.post("/api/pregame/discard").raise_for_status()
        assert mark() > first


def test_580_ac1_a_lock_meant_for_another_session_is_refused(tmp_path):
    """The panel says which session it means (``admin_ref``): one unlocked between its look and its lock stays."""
    _engine, _app, c = make(tmp_path)
    with c:
        unlock = lambda: c.post("/api/admin/unlock", json={"pin": "0000"}).json()["admin_ref"]
        session = lambda: c.get("/api/session").json()
        old, new = unlock(), unlock()
        assert old != new
        r = c.post("/api/admin/lock", json={"admin_ref": old})
        assert r.status_code == 409, r.text
        assert (session()["role"], session()["admin_ref"]) == ("admin", new)
        assert c.post("/api/admin/lock", json={"admin_ref": new}).json()["role"] == "operator"
        assert session()["role"] == "operator"
