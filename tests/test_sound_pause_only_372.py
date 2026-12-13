"""Issue #372 (owner 2026-12-13): in a game the Pause key only pauses; MUSIK STOPP / MUSIK START is gone.

AC1 and AC2 are the panel's (tests/pause_only_372_check.mjs, tests/player_check.mjs); the server side of AC1 (a plain pause
in a stoppage, then clock start and stop: the stoppage music as if nobody had paused) is pinned by
tests/test_sound_normal_mode_339.py (``pause``). Here:

* AC3: a lock saved by an older version (``sound-lock.json``, or ``sound`` ``locked`` in ``sound-settings.json`` /
  ``config.json``) is lifted when the server starts, and the lock file says so (a rollback to an older version starts
  unlocked too). The in-process service (tests, direct mode) never starts locked either.
* AC4: ``POST /api/sound/lock`` and ``POST /api/sound/unlock`` answer 410 ``removed`` and change nothing (no lock, the music
  plays on); the role check stays in front of them (a viewer gets 401, a trainer phone 403)."""
import json

import pytest
from fastapi.testclient import TestClient
from sound_fakes import board, make_service, tile

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.sound.client import LOCK_FILE, SoundClient
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)


# ---- AC3: a saved lock is lifted at the start -------------------------------------------------------------------------------
@pytest.mark.parametrize("name,content", [
    (LOCK_FILE, {"locked": True}),                                  # saved by the server of 1.9.x
    ("sound-settings.json", {"sound": {"locked": True}}),          # older versions
    ("config.json", {"sound": {"locked": True}}),
])
def test_AC3_a_lock_saved_before_the_start_is_lifted(tmp_path, name, content):
    (tmp_path / name).write_text(json.dumps(content))
    c = SoundClient(tmp_path, bt_silence=None)                      # never started: the state is decided in the constructor
    try:
        assert c.snapshot()["locked"] is False
        assert c._locked is False
        # the file says so: an older version started after this one (rollback) reads the lock file first
        assert json.loads((tmp_path / LOCK_FILE).read_text()) == {"locked": False}
    finally:
        c.close()


def test_AC3_no_saved_lock_writes_nothing(tmp_path):
    c = SoundClient(tmp_path, bt_silence=None)
    try:
        assert c.snapshot()["locked"] is False and not (tmp_path / LOCK_FILE).exists()
    finally:
        c.close()


def test_AC3_a_lock_file_that_cannot_be_written_still_starts_unlocked(tmp_path, monkeypatch):
    (tmp_path / LOCK_FILE).write_text(json.dumps({"locked": True}))

    def full(self, value):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(SoundClient, "_write_lock_file", full)
    c = SoundClient(tmp_path, bt_silence=None)
    try:
        assert c.snapshot()["locked"] is False
    finally:
        c.close()


def test_AC3_the_in_process_service_never_starts_locked(tmp_path):
    (tmp_path / "config.json").write_text(json.dumps({"sound": {"locked": True}}))
    svc = make_service(tmp_path)
    assert svc.locked is False and svc.snapshot()["locked"] is False


# ---- AC4: the lock routes are gone (410) and change nothing ----------------------------------------------------------------
@pytest.fixture
def rig(tmp_path):
    svc = make_service(tmp_path)
    svc.put_board(board([tile("song", svc.ids["a"], kind="song")]))
    app = create_app(Engine(MockTransport(), Scoreboard()), "captures", sound=svc)
    return app, svc


@pytest.mark.parametrize("path", ["/api/sound/lock", "/api/sound/unlock"])
def test_AC4_the_lock_routes_answer_410_and_change_nothing(rig, path):
    app, svc = rig
    c = TestClient(app, client=LOCAL)
    assert c.post("/api/sound/play", json={"tile_id": "song"}).status_code == 200
    r = c.post(path, json={"resume": True} if path.endswith("unlock") else None)
    assert r.status_code == 410
    assert r.json()["detail"]["code"] == "removed" and "Pause" in r.json()["detail"]["message"]
    s = c.get("/api/sound/status").json()
    assert s["locked"] is False and svc.locked is False
    assert s["music"]["playing"] is True and s["music"]["held"] is False      # the music plays on
    assert c.post("/api/sound/play", json={"tile_id": "song"}).status_code == 200   # nothing is refused afterwards


@pytest.mark.parametrize("path", ["/api/sound/lock", "/api/sound/unlock"])
def test_AC4_the_role_check_stays_in_front(rig, path):
    app, _ = rig
    assert TestClient(app, client=OTHER).post(path).status_code == 401
