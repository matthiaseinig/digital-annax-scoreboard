"""HTTP API of the soundboard: roles, upload, library, board, play and lock, snapshot, engine integration."""
import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from sound_fakes import EXE, MP3, OGG, board, make_service, tile, wav_bytes

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)


@pytest.fixture
def rig(tmp_path):
    svc = make_service(tmp_path)
    svc.put_board(board([tile("song", svc.ids["a"]), tile("fx", svc.ids["b"], kind="effect", music_bed="none")],
                        [("pl", ["fx"], "cycle")], {"goal_home": {"playlist_id": "pl", "auto": True}}))
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, "captures", sound=svc)

    def client(host=LOCAL, admin=False):
        c = TestClient(app, client=host)
        if admin:
            assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        return c
    return client, svc, engine, app


def err(r):
    return r.json()["detail"]


def test_roles(rig):
    client, svc, *_ = rig
    viewer, op = client(OTHER), client()
    for method, path in [("get", "/api/sound/status"), ("post", "/api/sound/play"), ("post", "/api/sound/lock"),
                         ("get", "/api/sound/board"), ("get", "/api/sound/library"), ("post", "/api/sound/volume"),
                         ("post", "/api/sound/library/upload"), ("get", "/api/sound/backups"), ("put", "/api/sound/board")]:
        assert getattr(viewer, method)(path).status_code == 401, path
    for method, path in [("put", "/api/sound/board"),
                         ("post", "/api/sound/board/import"), ("put", "/api/sound/settings"), ("get", "/api/sound/settings"),
                         ("get", "/api/sound/devices"), ("get", "/api/sound/backups"), ("post", "/api/sound/backups/restore"),
                         ("delete", "/api/sound/library/x")]:
        r = getattr(op, method)(path)
        assert r.status_code == 401 and r.json() == {"detail": "admin required"}, path
    assert op.get("/api/sound/status").status_code == 200 and op.get("/api/sound/board").status_code == 200
    # design decision: operators edit every playlist, upload, rename and import from USB (admin: delete, system)
    for method, path in [("post", "/api/sound/library/upload"), ("post", "/api/sound/library/zip"), ("get", "/api/sound/usb"),
                         ("patch", "/api/sound/library/x"), ("post", "/api/sound/usb/import"), ("get", "/api/sound/playlists"),
                         ("post", "/api/sound/playlists"), ("put", "/api/sound/playlists/eisdisco"),
                         ("delete", "/api/sound/playlists/x"), ("put", "/api/sound/events/goal_home")]:
        assert getattr(op, method)(path).status_code not in (401, 403), path
    assert svc.fake_player.log == [] and svc.runner.calls == []


def test_status_and_the_state_snapshot_carry_sound(rig):
    client, svc, engine, _ = rig
    s = client().get("/api/sound/status").json()
    assert set(s) >= {"available", "locked", "music", "effects", "volume", "bluetooth"}
    assert s["music"] == {"playing": False, "paused": False, "held": False, "user_paused": False, "tile_id": None, "name": None, "artist": "",
                          "sound_id": "", "cover": "", "pos_ms": None, "dur_ms": None}
    assert s["volume"] == {"master": 0.8, "music": 1.0} and s["available"] is True and s["locked"] is False
    assert "spotify" not in s
    st = client().get("/api/state").json()
    assert st["sound"]["locked"] is False and st["phase"] == "game"
    assert engine.state()["sound"]["available"] is True


def test_play_stop_and_the_status_while_playing(rig):
    client, svc, *_ = rig
    c = client()
    assert c.post("/api/sound/play", json={"tile_id": "song"}).json() == {"ok": True, "tile_id": "song"}
    c.post("/api/sound/play", json={"tile_id": "fx"})
    svc.fake_player.advance(1500)
    svc.tick()
    s = c.get("/api/sound/status").json()
    assert s["music"]["playing"] and s["music"]["tile_id"] == "song" and s["music"]["pos_ms"] == 1500 and s["music"]["dur_ms"] == 10000
    assert [e["tile_id"] for e in s["effects"]] == ["fx"]
    assert c.post("/api/sound/stop", json={"layer": "effects"}).json()["stopped"] == 1
    assert c.post("/api/sound/stop", json={"layer": "nope"}).status_code == 422
    assert c.post("/api/sound/stop").json()["stopped"] >= 1
    assert err(c.post("/api/sound/play", json={"tile_id": "ghost"})) == {"code": "not_found", "message": "Kachel nicht gefunden."}
    assert c.post("/api/sound/play", json={"tile_id": "x", "extra": 1}).status_code == 422


def test_play_event_lock_unlock_volume(rig):
    client, svc, *_ = rig
    c = client()
    assert c.post("/api/sound/play_event", json={"event": "goal_home"}).json()["tile_id"] == "fx"
    assert err(c.post("/api/sound/play_event", json={"event": "goal_guest"}))["code"] == "nothing_to_play"
    assert err(c.post("/api/sound/play_event", json={"event": "moon"}))["code"] == "bad_event"
    assert svc.lock_music() == {"ok": True, "locked": True}      # internal since issue #372 (the routes answer 410)
    assert c.get("/api/sound/status").json()["locked"] is True
    r = c.post("/api/sound/play", json={"tile_id": "song"})
    assert r.status_code == 423 and err(r)["code"] == "locked"
    assert c.post("/api/sound/play_event", json={"event": "goal_home"}).status_code == 423
    assert svc.unlock_music()["locked"] is False
    assert c.post("/api/sound/play", json={"tile_id": "song"}).status_code == 200
    assert c.post("/api/sound/volume", json={"master": 0.3}).json() == {"master": 0.3, "music": 1.0}
    assert c.post("/api/sound/volume", json={"master": 3}).status_code == 422


def test_unavailable_player_answers_503(tmp_path):
    svc = make_service(tmp_path, ok=False)
    app = create_app(Engine(MockTransport(), Scoreboard()), "captures", sound=svc)
    c = TestClient(app, client=LOCAL)
    assert c.get("/api/sound/status").json()["available"] is False
    svc.put_board(board([tile("song", svc.ids["a"])]))
    assert c.post("/api/sound/play", json={"tile_id": "song"}).status_code == 503


def test_upload_several_files_reports_each(rig):
    client, svc, *_ = rig
    c = client(admin=True)
    r = c.post("/api/sound/library/upload", files=[("files", ("one.mp3", MP3, "audio/mpeg")), ("files", ("two.ogg", OGG, "x/y")),
                                                   ("files", ("evil.mp3", EXE, "audio/mpeg")),
                                                   ("files", ("../../etc/x.wav", wav_bytes(), "audio/wav"))])
    assert r.status_code == 200
    body = r.json()
    assert [a["name"] for a in body["added"]] == ["one.mp3", "two.ogg", "x.wav"]
    assert body["rejected"] == [{"name": "evil.mp3", "reason": "bad_type"}]
    lib = c.get("/api/sound/library").json()
    assert {s["name"] for s in lib["sounds"]} >= {"one.mp3", "two.ogg", "x.wav"} and "file" not in lib["sounds"][0]
    assert lib["free_bytes"] > 0
    sid = body["added"][0]["id"]
    r = c.get(f"/api/sound/library/{sid}/file")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content == MP3
    assert c.get("/api/sound/library/nothex/file").status_code == 404


def test_upload_zip(rig):
    client, svc, *_ = rig
    c = client(admin=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a/ok.mp3", MP3)
        z.writestr("../../escape.mp3", MP3)
    r = c.post("/api/sound/library/zip", files={"file": ("pack.zip", buf.getvalue(), "application/zip")})
    assert [a["name"] for a in r.json()["added"]] == ["ok.mp3"] and r.json()["rejected"][0]["reason"] == "unsafe_path"
    assert err(c.post("/api/sound/library/zip", files={"file": ("p.zip", b"nope", "application/zip")}))["code"] == "bad_zip"


def test_rename_and_delete_refused_while_used(rig):
    client, svc, *_ = rig
    c = client(admin=True)
    sid = svc.ids["a"]
    assert c.patch(f"/api/sound/library/{sid}", json={"name": "Neu.wav"}).json()["name"] == "Neu.wav"
    r = c.delete(f"/api/sound/library/{sid}")
    assert r.status_code == 409 and err(r)["code"] == "in_use" and err(r)["usages"] == [{"tile_id": "song", "label": "song"}]
    used = {x["id"]: x["used_by"] for x in c.get("/api/sound/library").json()["sounds"]}
    assert used[sid] == ["song"] and used[svc.ids["c"]] == []
    free = svc.ids["c"]
    assert c.delete(f"/api/sound/library/{free}").json() == {"ok": True}
    assert c.delete(f"/api/sound/library/{free}").status_code == 404


def test_board_put_get_and_validation(rig):
    client, svc, *_ = rig
    c = client(admin=True)
    new = board([tile("t1", svc.ids["c"], label="Neu")], [("p", ["t1"], "shuffle")], {"goal_guest": {"playlist_id": "p", "auto": True}})
    got = c.put("/api/sound/board", json=new).json()
    assert got["tiles"][0]["label"] == "Neu" and got["events"]["goal_guest"]["playlist_id"] == "p"
    assert c.get("/api/sound/board").json() == got
    r = c.put("/api/sound/board", json=board([tile("a/b")]))
    assert r.status_code == 422 and err(r)["code"] == "bad_board"
    assert c.put("/api/sound/board", content=b"{nope").status_code == 422
    assert c.put("/api/sound/board", content=b"x" * (2 * 1024 * 1024 + 1)).status_code == 413
    assert c.get("/api/sound/board").json() == got


def test_board_import(rig):
    client, svc, *_ = rig
    from test_sound_board import hockey_export
    c = client(admin=True)
    r = c.post("/api/sound/board/import", json={"export": hockey_export(), "dry_run": True})
    assert r.status_code == 200 and r.json()["applied"] is False and r.json()["report"]["unmatched"]
    assert [t["id"] for t in c.get("/api/sound/board").json()["tiles"]] == ["song", "fx"]
    r = c.post("/api/sound/board/import", json={"export": hockey_export()})
    assert r.json()["applied"] is True and "a-goal" in {t["id"] for t in c.get("/api/sound/board").json()["tiles"]}
    assert c.post("/api/sound/board/import", json={"export": "garbage"}).status_code == 422
    assert c.post("/api/sound/board/import", content=b"[]").status_code == 422


def test_settings_devices_and_test_tone(rig):
    client, svc, *_ = rig
    c = client(admin=True)
    assert c.put("/api/sound/settings", json={"output_device": "pipewire/alsa_output.usb-X", "duck_level": 0.1}).json() == {
        "output_device": "pipewire/alsa_output.usb-X", "duck_level": 0.1, "stoppage_delay_s": 3.0,
        "volume": {"master": 0.8, "music": 1.0}}
    assert c.put("/api/sound/settings", json={"output_device": "x; rm -rf /"}).status_code == 422
    assert c.put("/api/sound/settings", json={"stoppage_delay_s": 12}).json()["stoppage_delay_s"] == 12.0
    for bad in (-1, 31):
        assert c.put("/api/sound/settings", json={"stoppage_delay_s": bad}).status_code == 422
    assert c.post("/api/sound/test_tone").json() == {"ok": True}
    assert svc.fake_player.started()[0][6] == "pipewire/alsa_output.usb-X"
    svc.runner.expect(["pactl", "list", "short", "sinks"], out="0\tsink_a\tx\n")
    assert c.get("/api/sound/devices").json() == {"devices": [{"name": "sink_a", "device": "pipewire/sink_a"}]}


def test_usb_endpoints(rig, tmp_path):
    client, svc, *_ = rig
    media = tmp_path / "media" / "STICK"
    media.mkdir(parents=True)
    (media / "s.mp3").write_bytes(MP3)
    svc.library.media_roots, svc.library._is_mount = (str(tmp_path / "media"),), lambda p: True
    c = client(admin=True)
    vols = c.get("/api/sound/usb").json()["volumes"]
    assert [v["label"] for v in vols] == ["STICK"]
    assert c.get("/api/sound/usb/files", params={"volume": vols[0]["path"]}).json()["files"] == [
        {"path": "s.mp3", "size": len(MP3), "title": "", "artist": "", "album": "", "track": None, "tagged": True}]
    assert c.get("/api/sound/usb/files", params={"volume": "/etc"}).status_code == 404
    r = c.post("/api/sound/usb/import", json={"volume": vols[0]["path"], "paths": ["s.mp3", "../x.mp3"]}).json()
    assert [a["name"] for a in r["added"]] == ["s.mp3"] and r["rejected"][0]["reason"] == "unsafe_path"
    # a NUL byte or an over-long path in a USB queue is a 400 (never a 500)
    for bad in ["s\u0000.mp3", "x" * 300 + ".mp3", "a/" * 3000 + "s.mp3"]:
        r = c.post("/api/sound/player/play", json={"usb": {"volume": vols[0]["path"], "paths": [bad]}})
        assert r.status_code == 400 and err(r)["code"] == "unsafe_path", bad
    # an oversized queue never reaches the sound process (a frame over 1 MiB would restart it mid-game)
    for paths in (["x" * 1_126_400], ["y" * 2200] * 500, ["\u0001" * 1000] * 500):
        r = c.post("/api/sound/player/play", json={"usb": {"volume": vols[0]["path"], "paths": paths}})
        assert r.status_code == 422, len(paths)
    assert c.get("/api/sound/usb").status_code == 200
    assert svc.fake_player.started() == []


def test_notices_for_an_old_disco_binding_are_admin_only_and_dismissable(rig):
    client, svc, *_ = rig
    svc.put_board(board([], [("eisdisco", [], None)], {"goal_guest": {"playlist_id": "eisdisco", "auto": True}}))
    assert client().get("/api/sound/notices").status_code == 401
    c = client(admin=True)
    n = c.get("/api/sound/notices").json()
    assert [(x["code"], x["event"]) for x in n] == [("disco_binding_cleared", "goal_guest")]
    assert n[0]["message"] == "Ereignis Tor Gast war an Eisdisco gebunden und wurde gelöst."
    assert c.post("/api/sound/notices/dismiss").json() == {"ok": True}
    assert c.get("/api/sound/notices").json() == []


def test_spotify_endpoints_are_gone(rig):
    client, svc, *_ = rig
    c = client(admin=True)
    assert c.get("/api/sound/spotify").status_code == 404
    assert c.post("/api/sound/spotify/pair").status_code in (404, 405)
    assert c.put("/api/sound/spotify/config", json={"volume": 1}).status_code in (404, 405)
    assert svc.runner.calls == []


def test_engine_events_drive_the_sound_end_to_end(rig):
    client, svc, engine, app = rig
    with TestClient(app, client=LOCAL):          # runs the lifespan: the engine loop publishes to the sound listener
        time.sleep(0.3)                          # baseline snapshot
        engine.board.goal("home")
        for _ in range(60):
            if svc.fake_player.started():
                break
            time.sleep(0.05)
        assert [e[2] for e in svc.fake_player.started()] == [svc.library.path(svc.ids["b"]).name]
    assert svc.fake_player.voices == {}           # shutdown closed the mixer


def test_operator_may_trigger_the_test_tone_but_viewer_may_not(rig):
    client, svc, *_ = rig
    assert client(OTHER).post("/api/sound/test_tone").status_code == 401
    assert client().post("/api/sound/test_tone").json() == {"ok": True}
    assert len(svc.fake_player.started()) == 1


def test_unlock_resume_flag_and_snapshot_show_the_held_song(rig):
    """The lock is internal since issue #372 (no route sets or lifts it); the snapshot still shows a held song."""
    client, svc, *_ = rig
    c = client()
    tid = c.get("/api/sound/board").json()["tiles"][0]["id"]
    assert c.post("/api/sound/play", json={"tile_id": tid}).status_code == 200
    assert svc.lock_music() == {"ok": True, "locked": True}
    for _ in range(12):
        svc.fake_player.advance(50)
        svc.tick()
    m = c.get("/api/sound/status").json()["music"]
    assert m["held"] is True and m["playing"] is False and m["paused"] is True and m["tile_id"] == tid
    assert svc.unlock_music(resume=False) == {"ok": True, "locked": False, "resumed": False}
    assert c.get("/api/sound/status").json()["music"]["tile_id"] is None
    assert svc.unlock_music()["resumed"] is False


# ---- uploads: the role is checked before any multipart body is read ----------------------------------------------------
def test_unauthenticated_upload_is_refused_before_the_body_is_parsed(rig, monkeypatch):
    from starlette.formparsers import MultiPartParser
    client, svc, *_ = rig
    parsed = []
    real = MultiPartParser.parse

    async def spy(self):
        parsed.append(True)
        return await real(self)

    monkeypatch.setattr(MultiPartParser, "parse", spy)
    big = b"\x00" * (20 * 1024 * 1024)
    for c, code in ((client(OTHER), 401),):           # a viewer: refused before the body (operators may upload)
        for url, field in (("/api/sound/library/upload", "files"), ("/api/sound/library/zip", "file")):
            r = c.post(url, files={field: ("big.mp3", big, "audio/mpeg")})
            assert r.status_code == code, (url, r.status_code)
    assert parsed == []
    r = client(admin=True).post("/api/sound/library/upload", files={"files": ("one.mp3", MP3, "audio/mpeg")})
    assert r.status_code == 200 and parsed == [True]


def test_upload_size_is_capped_before_parsing(rig, monkeypatch):
    import stadionuhr.api_sound as api
    client, svc, *_ = rig
    monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 64 * 1024)
    c = client(admin=True)
    r = c.post("/api/sound/library/upload", files={"files": ("big.mp3", MP3 + b"\x00" * 100_000, "audio/mpeg")})
    assert r.status_code == 413 and err(r)["code"] == "too_large"
    assert c.post("/api/sound/library/upload", content=b"x", headers={"content-type": "text/plain"}).status_code == 415


# ---- hostile JSON ---------------------------------------------------------------------------------------------------------
def test_deeply_nested_json_is_a_422_not_a_500(rig):
    client, svc, *_ = rig
    c = client(admin=True)
    deep = b"[" * 100_000 + b"]" * 100_000
    r = c.put("/api/sound/board", content=deep)
    assert r.status_code == 422 and err(r)["code"] == "bad_board"
    r = c.post("/api/sound/board/import", content=b'{"export":' + deep + b"}")
    assert r.status_code == 422
    r = c.post("/api/sound/board/import", json={"export": (b"[" * 100_000 + b"]" * 100_000).decode()})
    assert r.status_code == 422
    r = c.put("/api/sound/board", content=b'{"tiles": [{"id": "t", "start_ms": 1e999, "gain": Infinity}]}')
    assert r.status_code in (200, 422)


# ---- MUSIK STOPP when the config cannot be written ----------------------------------------------------------------------
def test_lock_silences_first_and_reports_a_failed_save(rig, monkeypatch):
    client, svc, *_ = rig
    c = client()
    assert c.post("/api/sound/play", json={"tile_id": "song"}).status_code == 200

    def full(*a, **kw):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(svc.config, "update", full)
    body = svc.lock_music()                                       # internal since issue #372 (the route answers 410)
    assert body["ok"] is True and body["locked"] is True and body["persisted"] is False and body["warning"]
    assert svc.locked and [v.held for v in svc.mixer.voices] == [True]
    assert c.get("/api/sound/status").json()["locked"] is True
    assert c.post("/api/sound/play", json={"tile_id": "song"}).status_code == 423


# ---- Vorhören über den Pi --------------------------------------------------------------------------------------------------
def test_preview_route_is_admin_only_refused_while_the_clock_runs_and_stoppable(rig):
    client, svc, engine, app = rig
    assert client().post("/api/sound/preview", json={"tile_id": "song"}).status_code == 401
    assert client().post("/api/sound/preview/stop").status_code == 401
    c = client(admin=True)
    assert c.post("/api/sound/preview", json={"tile_id": "nope"}).status_code == 404
    r = c.post("/api/sound/preview", json={"tile_id": "song"})
    assert r.status_code == 200 and r.json() == {"ok": True, "tile_id": "song"}
    assert [v.origin for v in svc.mixer.voices] == ["preview"]
    assert c.post("/api/sound/preview/stop").json() == {"ok": True, "stopped": 1}
    engine.board.start_clock()
    svc.on_state(engine.board.snapshot())
    r = c.post("/api/sound/preview", json={"tile_id": "song"})
    assert r.status_code == 409 and err(r)["code"] == "clock_running"
