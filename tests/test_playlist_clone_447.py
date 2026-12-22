"""Issue #447: "Duplizieren" copies a playlist on the server in one board write. One test per acceptance criterion."""
import json

import pytest
from fastapi.testclient import TestClient
from sound_fakes import board, make_service, tile
from test_musicsync import edit, sync, world, write_world  # noqa: F401

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.sound import service as svc_mod
from stadionuhr.sound.board import normalize_board
from stadionuhr.sound.errors import SoundError
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)


@pytest.fixture
def svc(tmp_path):
    s = make_service(tmp_path)
    s.put_board(board([tile("g1", s.ids["a"], start_ms=100, end_ms=400, label="Eins"),
                       tile("g2", s.ids["b"], label="Zwei", fade_out_ms=900),
                       tile("g3", s.ids["c"], label="Drei", origin="playlist:strafe-gast")],
                      [("strafe-gast", ["g2", "g1", "g3"], "shuffle")],
                      {"goal_home": {"playlist_id": "strafe-gast", "auto": True, "youth_playlist_id": "strafe-gast"}}))
    return s


def copy_of(s, pid="strafe-gast"):
    return s.clone_playlist(pid)


def test_AC1_the_copy_has_the_same_songs_order_start_points_and_names_and_a_numbered_name(svc):
    src = svc.playlists()[-1]
    c = copy_of(svc)
    assert c["name"] == "strafe-gast (Kopie)" and c["id"] != "strafe-gast"
    assert [(t["sound_id"], t["name"]) for t in c["tracks"]] == [(t["sound_id"], t["name"]) for t in src["tracks"]]
    tiles = {t["id"]: t for t in svc.board["tiles"]}
    keys = ("start_ms", "end_ms", "fade_out_ms", "label")
    assert [{k: tiles[t["tile_id"]][k] for k in keys} for t in c["tracks"]] == [{k: tiles[t][k] for k in keys} for t in ("g2", "g1", "g3")]
    assert copy_of(svc)["name"] == "strafe-gast (Kopie 2)"
    assert copy_of(svc, c["id"])["name"] == "strafe-gast (Kopie) (Kopie)"
    long = svc.create_playlist("x" * 60)
    assert len(copy_of(svc, long["id"])["name"]) <= 60 and copy_of(svc, long["id"])["name"].endswith("(Kopie 2)")


def test_AC2_the_copy_is_independent_and_copies_no_audio_file(svc):
    files = sorted(p.name for p in (svc.dir / "sounds").rglob("*") if p.is_file())
    c = copy_of(svc)
    assert not set(t["tile_id"] for t in c["tracks"]) & {"g1", "g2", "g3"}
    svc.update_playlist(c["id"], tile_ids=[c["tracks"][0]["tile_id"]], add_sound_ids=[svc.ids["d"]])
    src = next(p for p in svc.playlists() if p["id"] == "strafe-gast")
    assert [t["tile_id"] for t in src["tracks"]] == ["g2", "g1", "g3"]
    svc.update_playlist("strafe-gast", tile_ids=["g1"])
    assert [t["sound_id"] for t in next(p for p in svc.playlists() if p["id"] == c["id"])["tracks"]][0] == svc.ids["b"]
    svc.delete_playlist("strafe-gast")
    assert len(next(p for p in svc.playlists() if p["id"] == c["id"])["tracks"]) == 2      # its tiles survive the source
    assert sorted(p.name for p in (svc.dir / "sounds").rglob("*") if p.is_file()) == files


def test_AC3_the_copy_is_bound_to_no_event_and_no_youth_event(svc):
    c = copy_of(svc)
    assert c["bound"] == []
    ev = svc.board["events"]["goal_home"]
    assert ev["playlist_id"] == "strafe-gast" and ev["youth_playlist_id"] == "strafe-gast"
    assert all(c["id"] not in (b["playlist_id"], b.get("youth_playlist_id")) for b in svc.board["events"].values())


def test_AC4_the_copy_survives_a_restart_and_a_music_sync(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    src = next(x for x in w.svc.playlists() if x["name"] == "Warm-up")
    c = w.admin.post(f"/api/sound/playlists/{src['id']}/clone", headers={"Authorization": f"Bearer {w.token}"}).json()
    assert c["name"] == "Warm-up (Kopie)"
    before = json.dumps(next(x for x in w.svc.get_board()["playlists"] if x["id"] == c["id"]), sort_keys=True)
    edit(p, lambda d: d.update(songs=[x for x in d["songs"] if x["id"] != "s6"]))
    assert sync(capsys, p)[0] == 0
    after = next(x for x in w.svc.get_board()["playlists"] if x["id"] == c["id"])
    assert json.dumps(after, sort_keys=True) == before and len(after["tile_ids"]) == len(c["tracks"])
    on_disk = json.loads((w.svc.dir / "soundboard.json").read_text())           # what a restart loads
    assert next(x for x in normalize_board(on_disk)["playlists"] if x["id"] == c["id"]) == after


def test_AC5_a_mode_list_can_be_copied_into_an_ordinary_list_and_the_limit_answers(svc, monkeypatch):
    svc.update_playlist("eisdisco", add_sound_ids=[svc.ids["a"], svc.ids["b"]], shuffle=True)
    d = svc.clone_playlist("eisdisco")
    assert d["name"] == "Eisdisco (Kopie)" and [t["sound_id"] for t in d["tracks"]] == [svc.ids["a"], svc.ids["b"]]
    assert d["shuffle"] is True and d["group"] is None and d["rank"] is None
    assert svc.clone_playlist("training")["tracks"] == []                       # a mode list never edited is empty
    svc.update_playlist(d["id"], add_sound_ids=[svc.ids["c"]])                  # an ordinary list: editable
    n = len(svc.board["playlists"])
    monkeypatch.setattr(svc_mod, "MAX_PLAYLISTS", n)
    with pytest.raises(SoundError) as e:
        svc.clone_playlist("strafe-gast")
    assert e.value.status == 422 and e.value.code == "too_many" and "Duplizieren" in e.value.message
    assert len(svc.board["playlists"]) == n
    with pytest.raises(SoundError) as e:
        svc.clone_playlist("nope")
    assert e.value.status == 404


def test_AC6_an_operator_copies_over_the_api_and_a_viewer_may_not(tmp_path):
    s = make_service(tmp_path)
    s.put_board(board([tile("g1", s.ids["a"])], [("tor", ["g1"], "cycle")]))
    app = create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "captures", sound=s)
    r = TestClient(app, client=LOCAL).post("/api/sound/playlists/tor/clone")
    assert r.status_code == 200 and r.json()["name"] == "tor (Kopie)" and len(r.json()["tracks"]) == 1
    assert TestClient(app, client=("192.168.9.9", 5000)).post("/api/sound/playlists/tor/clone").status_code == 401
