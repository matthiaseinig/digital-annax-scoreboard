"""Issue #45: the start page's "Spiel fortsetzen" bar. Details of the saved game, Verwerfen (DELETE /api/game/saved,
the autosave moves to game.discarded.json) and the automatic discard after SAVED_MAX_AGE_S with a trusted clock.

``make_save`` plays a game and saves it (engine A); ``fresh`` is the board after a power cut: a new engine on the same
data folder with an untouched board, the case the automatic discard is for."""
import json
import time
from datetime import datetime, timezone

import pytest
from guard_answer import OperatorClient as TestClient
from test_trainer_role import pair_trainer, rig  # noqa: F401  (the trainer rig and pairing helper)

from stadionuhr.engine import SAVED_MAX_AGE_S, Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.wallclock import WallClock

LOCAL = ("127.0.0.1", 5555)
REMOTE = ("192.168.1.50", 1234)
NOW = time.time()     # the injected wall clock reads this fixed "now"; the autosave stamps the real time


def engine_at(synced, now=NOW):
    return Engine(MockTransport(), Scoreboard(), wallclock=WallClock(
        now=lambda: datetime.fromtimestamp(now, timezone.utc), synced=lambda: synced, ttl=0))


def make_save(tmp_path, synced=True):
    engine = engine_at(synced)
    engine.board.begin_game()
    app = create_app(engine, "captures", data_dir=tmp_path)
    c = TestClient(app, client=LOCAL)
    c.post("/api/score", json={"team": "home", "delta": 2})
    c.post("/api/score", json={"team": "guest", "delta": 1})
    assert engine.autosave(force=True)
    return engine, c


def fresh(tmp_path, synced=True):
    engine = engine_at(synced)
    app = create_app(engine, "captures", data_dir=tmp_path)
    return engine, TestClient(app, client=LOCAL)


def edit_save(tmp_path, **changes):
    p = tmp_path / "game.json"
    d = json.loads(p.read_text())
    for k, v in changes.items():
        if v is None:
            d.pop(k, None)
        else:
            d[k] = v
    p.write_text(json.dumps(d))


def age_save(tmp_path, seconds_ago):
    edit_save(tmp_path, saved_at=int(NOW - seconds_ago))


def confirmed(c) -> dict:
    """The body of "Verwerfen" (#233): the saved game's id and whether the question named it the game on the board."""
    s = c.get("/api/game/saved").json()
    return {"id": s["id"], "live": s["on_board"]}


def kept(tmp_path):
    return (tmp_path / "game.json").exists() and not (tmp_path / "game.discarded.json").exists()


def test_the_save_records_the_clock_state_and_the_team_names(tmp_path):
    (tmp_path / "config.json").write_text(json.dumps(
        {"teams": {"home": {"name": "EV Musterstadt", "short": "EVM"}, "guest": {"name": "Gast"}}}))
    make_save(tmp_path, synced=True)
    d = json.loads((tmp_path / "game.json").read_text())
    assert d["saved_synced"] is True and isinstance(d["saved_at"], int)
    assert d["home_name"] == "EV Musterstadt" and d["home_short"] == "EVM" and d["guest_name"] == "Gast"
    assert d["guest_short"] is None
    tmp2 = tmp_path / "u"
    tmp2.mkdir()
    make_save(tmp2, synced=False)
    assert json.loads((tmp2 / "game.json").read_text())["saved_synced"] is False


def test_summary_has_the_details(tmp_path):
    engine, c = make_save(tmp_path)
    s = c.get("/api/game/saved").json()
    assert s["home"] == 2 and s["guest"] == 1 and s["period"] >= 1 and s["clock"]
    assert s["preset_label"] and isinstance(s["saved_at"], int) and s["on_board"] is True
    for k in ("home_name", "home_short", "guest_name", "guest_short"):
        assert k in s


def test_summary_shows_the_saved_games_teams_not_the_next_ones(tmp_path):
    (tmp_path / "config.json").write_text(json.dumps(
        {"teams": {"home": {"name": "EV Musterstadt", "short": "EVM"}, "guest": {"name": "Gast"}}}))
    make_save(tmp_path)
    # the next game's teams are set up already
    (tmp_path / "config.json").write_text(json.dumps({"teams": {"home": {"name": "Andere", "short": "AND"}}}))
    engine, c = fresh(tmp_path)
    s = c.get("/api/game/saved").json()
    assert s["home_name"] == "EV Musterstadt" and s["home_short"] == "EVM" and s["guest_name"] == "Gast"
    assert s["on_board"] is False


def test_an_older_save_without_names_falls_back_to_the_current_ones(tmp_path):
    make_save(tmp_path)
    for k in ("home_name", "home_short", "guest_name", "guest_short"):
        edit_save(tmp_path, **{k: None})
    (tmp_path / "config.json").write_text(json.dumps({"teams": {"home": {"name": "Heim e.V.", "short": "HEI"}}}))
    engine, c = fresh(tmp_path)
    s = c.get("/api/game/saved").json()
    assert s["home_name"] == "Heim e.V." and s["home_short"] == "HEI" and s["guest_name"] is None


def test_discard_moves_the_autosave(tmp_path):
    engine, c = make_save(tmp_path)
    assert (tmp_path / "game.json").exists()
    (tmp_path / "game.discarded.json").write_text('{"old": true}')      # an older discard is overwritten
    r = c.request("DELETE", "/api/game/saved", json=confirmed(c))
    assert r.status_code == 200 and r.json() == {"discarded": True, "cleared": True}   # it was on the board (#233)
    assert not (tmp_path / "game.json").exists()
    assert json.loads((tmp_path / "game.discarded.json").read_text())["home"]["score"] == 2
    assert c.get("/api/game/saved").json() is None
    assert c.post("/api/game/restore").status_code == 404
    assert c.delete("/api/game/saved").status_code == 404                # nothing left to discard


def test_discard_refuses_a_cross_origin_request(tmp_path):
    engine, c = make_save(tmp_path)
    r = c.delete("/api/game/saved", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and (tmp_path / "game.json").exists()


def test_a_viewer_cannot_discard(tmp_path):
    engine, c = make_save(tmp_path)
    v = TestClient(c.app, client=REMOTE)
    assert v.delete("/api/game/saved").status_code == 401
    assert (tmp_path / "game.json").exists()


def test_an_api_token_can_discard(tmp_path):
    engine, c = make_save(tmp_path)
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    tok = c.post("/api/admin/tokens", json={"name": "t"}).json()["token"]
    bearer = TestClient(c.app, client=REMOTE, headers={"Authorization": f"Bearer {tok}"})
    assert bearer.request("DELETE", "/api/game/saved", json=confirmed(c)).status_code == 200
    assert (tmp_path / "game.discarded.json").exists() and not (tmp_path / "game.json").exists()


def test_a_trainer_phone_cannot_discard(rig):  # noqa: F811
    app, op, engine, svc, fake = rig
    op.post("/api/score", json={"team": "home", "delta": 1})
    engine.board.begin_game()
    op.post("/api/score", json={"team": "home", "delta": 1})
    engine.autosave(force=True)
    saved = engine.autosave_path
    assert saved.exists()
    phone = pair_trainer(app, op)
    r = phone.delete("/api/game/saved")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "trainer_forbidden"
    assert phone.get("/api/game/saved").status_code == 403
    assert saved.exists() and not saved.with_name("game.discarded.json").exists()


def test_discarding_the_game_on_the_board_removes_it(tmp_path):
    """Owner decision 2026-12-08 (#233, replaces "the game on the board stays"): discarding the game on the board clears
    score and penalties and the board shows only the time of day, like "Spiel abbrechen"."""
    engine, c = make_save(tmp_path)
    assert c.delete("/api/game/saved").status_code == 409          # a request that does not say it is the live game
    assert engine.game_on_board()
    r = c.request("DELETE", "/api/game/saved", json=confirmed(c))
    assert r.status_code == 200 and r.json()["cleared"] is True
    s = c.get("/api/state").json()
    assert (s["home"]["score"], s["guest"]["score"]) == (0, 0) and s["pregame"]["active"]
    assert engine.board.is_pristine() and not engine.game_on_board()
    assert not engine.autosave(force=True)                  # nothing left to save again
    assert not (tmp_path / "game.json").exists()


@pytest.mark.parametrize("ago,is_kept", [(SAVED_MAX_AGE_S - 60, True), (SAVED_MAX_AGE_S + 60, False)])
def test_auto_discard_after_four_hours_with_a_synced_clock(tmp_path, ago, is_kept):
    make_save(tmp_path, synced=True)
    age_save(tmp_path, ago)
    engine, c = fresh(tmp_path, synced=True)
    r = c.get("/api/game/saved")
    if is_kept:
        assert r.status_code == 200 and r.json()["home"] == 2 and kept(tmp_path)
    else:
        assert r.status_code == 404
        assert not (tmp_path / "game.json").exists() and (tmp_path / "game.discarded.json").exists()
        assert c.get("/api/game/saved").json() is None          # gone, the next look is a plain "none"


def test_a_stale_game_is_not_restorable_either(tmp_path):
    make_save(tmp_path, synced=True)
    age_save(tmp_path, SAVED_MAX_AGE_S + 60)
    engine, c = fresh(tmp_path, synced=True)
    assert c.post("/api/game/restore").status_code == 404
    assert (tmp_path / "game.discarded.json").exists()


def test_no_auto_discard_with_an_unsynchronised_clock(tmp_path):
    make_save(tmp_path, synced=True)
    age_save(tmp_path, 3 * SAVED_MAX_AGE_S)
    engine, c = fresh(tmp_path, synced=False)
    r = c.get("/api/game/saved")
    assert r.status_code == 200 and r.json()["home"] == 2 and kept(tmp_path)
    assert c.post("/api/game/restore").status_code == 200


def test_a_save_written_before_the_clock_synced_is_kept_after_it_syncs(tmp_path):
    """The Pi starts hours behind: saved_at of an unsynced save means nothing once NTP has caught up."""
    make_save(tmp_path, synced=False)
    age_save(tmp_path, 3 * SAVED_MAX_AGE_S)                 # "5 h old" by the now correct clock
    assert json.loads((tmp_path / "game.json").read_text())["saved_synced"] is False
    engine, c = fresh(tmp_path, synced=True)
    assert c.get("/api/game/saved").status_code == 200 and kept(tmp_path)
    assert c.post("/api/game/restore").status_code == 200


def test_a_save_without_saved_synced_is_never_auto_discarded(tmp_path):
    make_save(tmp_path, synced=True)
    edit_save(tmp_path, saved_synced=None)                  # an older save
    age_save(tmp_path, 3 * SAVED_MAX_AGE_S)
    engine, c = fresh(tmp_path, synced=True)
    assert c.get("/api/game/saved").status_code == 200 and kept(tmp_path)


def test_no_auto_discard_for_a_time_in_the_future(tmp_path):
    make_save(tmp_path, synced=True)
    age_save(tmp_path, -10 * SAVED_MAX_AGE_S)
    engine, c = fresh(tmp_path, synced=True)
    assert c.get("/api/game/saved").status_code == 200 and kept(tmp_path)


def test_no_auto_discard_without_a_saved_time(tmp_path):
    make_save(tmp_path, synced=True)
    edit_save(tmp_path, saved_at=None)
    engine, c = fresh(tmp_path, synced=True)
    assert c.get("/api/game/saved").status_code == 200 and kept(tmp_path)


def test_the_game_on_the_board_is_never_auto_discarded(tmp_path):
    """A game paused for over 4 h with no change looks stale, but it is the one in use."""
    engine, c = make_save(tmp_path, synced=True)
    age_save(tmp_path, 3 * SAVED_MAX_AGE_S)
    assert c.get("/api/game/saved").status_code == 200 and kept(tmp_path)
    assert c.post("/api/game/restore").status_code == 200 and kept(tmp_path)


def test_the_stale_check_and_the_move_happen_under_the_save_lock(tmp_path, monkeypatch):
    """A fresher autosave cannot slip in between the check and the move: both run holding the lock autosave() needs."""
    make_save(tmp_path, synced=True)
    age_save(tmp_path, SAVED_MAX_AGE_S + 60)
    engine, c = fresh(tmp_path, synced=True)
    seen = {}
    real_read, real_move = engine._read_saved, engine._discard_locked
    monkeypatch.setattr(engine, "_read_saved", lambda *a: seen.setdefault("read", engine._save_lock.locked()) and real_read(*a))
    monkeypatch.setattr(engine, "_discard_locked", lambda: seen.setdefault("move", engine._save_lock.locked()) and real_move())
    assert engine.discard_saved_if_stale() is True
    assert seen == {"read": True, "move": True}


def test_autosave_extras_are_limited_to_the_name_keys(tmp_path):
    engine, c = make_save(tmp_path)
    engine.autosave_extra = lambda: {"home_name": "EVM", "version": 2, "guest_name": object()}
    c.post("/api/score", json={"team": "home", "delta": 1})
    assert engine.autosave(force=True)                       # an odd extra never stops the save
    d = json.loads((tmp_path / "game.json").read_text())
    assert d["home_name"] == "EVM" and d["version"] == 1 and "guest_name" not in d


def test_a_non_finite_saved_at_is_never_discarded(tmp_path):
    engine, c = make_save(tmp_path)
    p = tmp_path / "game.json"
    d = json.loads(p.read_text())
    d["saved_at"] = float("-inf")
    p.write_text(json.dumps(d))
    engine2, c2 = fresh(tmp_path)
    assert c2.get("/api/game/saved").status_code == 200 and p.exists()
