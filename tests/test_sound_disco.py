"""Eisdisco playlist: its own playlist in the board, play / pause / next, shuffle and repeat, MUSIK STOPP, the HTTP API."""
import pytest
from fastapi.testclient import TestClient
from sound_fakes import board, make_service, tile

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.sound.errors import SoundError
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)


@pytest.fixture
def svc(tmp_path):
    return make_service(tmp_path)


def names(svc):
    return [e[2] for e in svc.fake_player.started()]


def finish(svc, ms=10_000):
    svc.fake_player.advance(ms)
    svc.tick()


def test_set_disco_creates_its_own_playlist_with_one_tile_per_sound(svc):
    d = svc.set_disco([svc.ids["a"], svc.ids["b"]], shuffle=False, repeat=True)
    assert [t["sound_id"] for t in d["tracks"]] == [svc.ids["a"], svc.ids["b"]]
    assert d["shuffle"] is False and d["repeat"] is True
    pl = next(p for p in svc.board["playlists"] if p["id"] == "eisdisco")
    assert pl["name"] == "Eisdisco" and len(pl["tile_ids"]) == 2
    tiles = {t["id"]: t for t in svc.board["tiles"]}
    assert all(tiles[i]["kind"] == "song" and not tiles[i]["stop_at_faceoff"] for i in pl["tile_ids"])


def test_set_disco_keeps_tiles_of_sounds_that_stay_and_leaves_the_rest_of_the_board_alone(svc):
    svc.put_board(board([tile("goal1", svc.ids["a"])], [("tore", ["goal1"], "cycle")], {"goal_home": {"playlist_id": "tore", "auto": True}}))
    first = svc.set_disco([svc.ids["a"], svc.ids["b"]])
    keep = first["tracks"][1]["tile_id"]
    second = svc.set_disco([svc.ids["b"], svc.ids["c"]])
    assert second["tracks"][0]["tile_id"] == keep
    ids = {t["id"] for t in svc.board["tiles"]}
    assert "goal1" in ids and first["tracks"][0]["tile_id"] not in ids            # the removed one is gone, the goal tile stays
    assert svc.board["events"]["goal_home"]["playlist_id"] == "tore"


def test_set_disco_refuses_unknown_sounds_and_duplicates_collapse(svc):
    with pytest.raises(SoundError) as e:
        svc.set_disco(["0" * 32])
    assert e.value.status == 422
    d = svc.set_disco([svc.ids["a"], svc.ids["a"]])
    assert len(d["tracks"]) == 1


def test_get_disco_before_any_edit_is_empty(svc):
    d = svc.get_disco()
    assert d["tracks"] == [] and d["repeat"] is True and d["shuffle"] is False


def test_play_starts_the_first_track_and_the_next_follows_when_it_ends(svc):
    svc.set_disco([svc.ids["a"], svc.ids["b"]])
    assert svc.disco_play()["ok"]
    assert names(svc) == [f"{svc.ids['a']}.wav"]
    finish(svc)
    assert names(svc) == [f"{svc.ids['a']}.wav", f"{svc.ids['b']}.wav"]


def test_repeat_wraps_and_no_repeat_stops_after_the_last(svc):
    svc.set_disco([svc.ids["a"], svc.ids["b"]], repeat=True)
    svc.disco_play()
    finish(svc); finish(svc)
    assert len(names(svc)) == 3 and names(svc)[2] == f"{svc.ids['a']}.wav"
    svc.stop("music")
    svc.fake_player.advance(1000); svc.tick()
    svc.set_disco([svc.ids["a"], svc.ids["b"]], repeat=False)
    n = len(names(svc))
    svc.disco_play()
    finish(svc); finish(svc); finish(svc)
    assert len(names(svc)) == n + 2                     # a, b, then it stops
    assert svc.snapshot()["music"]["playing"] is False


def test_shuffle_plays_every_track_once_per_round(svc):
    svc.set_disco([svc.ids[k] for k in "abcd"], shuffle=True, repeat=False)
    svc.disco_play()
    for _ in range(5):
        finish(svc)
    assert sorted(names(svc)) == sorted(f"{svc.ids[k]}.wav" for k in "abcd")


def test_next_replaces_the_running_track(svc):
    svc.set_disco([svc.ids["a"], svc.ids["b"]])
    svc.disco_play()
    svc.disco_next()
    assert names(svc) == [f"{svc.ids['a']}.wav", f"{svc.ids['b']}.wav"]


def test_a_manual_song_ends_the_disco_run(svc):
    svc.set_disco([svc.ids["a"], svc.ids["b"]])
    svc.put_board({**svc.board, "tiles": svc.board["tiles"] + [tile("horn", svc.ids["c"])]})
    svc.disco_play()
    svc.play_tile("horn")
    svc.fake_player.advance(2000); svc.tick()     # the disco track faded out (replaced), no continuation
    finish(svc)                                          # the manual song ends
    assert names(svc) == [f"{svc.ids['a']}.wav", f"{svc.ids['c']}.wav"]


def test_pause_and_play_resume_the_same_track(svc):
    svc.set_disco([svc.ids["a"], svc.ids["b"]])
    svc.disco_play()
    assert svc.disco_pause()["ok"]
    m = svc.snapshot()["music"]
    assert m["playing"] is True and m["paused"] is True
    svc.fake_player.advance(5000); svc.tick()
    svc.disco_play()                                    # resumes, does not start a second voice
    assert len(names(svc)) == 1 and svc.snapshot()["music"]["paused"] is False
    assert svc.fake_player.log.count(("pause", "v1", True)) == 1 and ("pause", "v1", False) in svc.fake_player.log


def test_next_while_paused_plays_the_next_track_unpaused(svc):
    svc.set_disco([svc.ids["a"], svc.ids["b"]])
    svc.disco_play(); svc.disco_pause(); svc.disco_next()
    for _ in range(3):
        svc.fake_player.advance(1000); svc.tick()
    assert svc.snapshot()["music"]["paused"] is False and len(names(svc)) == 2


def test_musik_stopp_blocks_play_and_next_and_nothing_continues(svc):
    svc.set_disco([svc.ids["a"], svc.ids["b"]])
    svc.disco_play()
    svc.lock_music()
    for op in (svc.disco_play, svc.disco_next):
        with pytest.raises(SoundError) as e:
            op()
        assert e.value.status == 423
    finish(svc)
    assert len(names(svc)) == 1


def test_empty_playlist_has_nothing_to_play(svc):
    with pytest.raises(SoundError) as e:
        svc.disco_play()
    assert e.value.code == "nothing_to_play" and e.value.status == 409


def test_tracks_without_a_file_are_skipped(svc):
    svc.set_disco([svc.ids["a"], svc.ids["b"]])
    svc.library.delete(svc.ids["a"], [])
    svc.disco_play()
    assert names(svc) == [f"{svc.ids['b']}.wav"]


# ---- HTTP ----------------------------------------------------------------------------------------------------------
@pytest.fixture
def rig(tmp_path):
    svc = make_service(tmp_path)
    app = create_app(Engine(MockTransport(), Scoreboard()), "captures", sound=svc)

    def client(host=LOCAL, admin=False):
        c = TestClient(app, client=host)
        if admin:
            assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        return c
    return client, svc


def test_http_roles_and_flow(rig):
    client, svc = rig
    viewer, op = client(OTHER), client()
    for method, path in [("get", "/api/sound/disco"), ("put", "/api/sound/disco"), ("post", "/api/sound/disco/play"),
                         ("post", "/api/sound/disco/pause"), ("post", "/api/sound/disco/next")]:
        assert getattr(viewer, method)(path).status_code == 401, path
    r = op.put("/api/sound/disco", json={"sound_ids": [svc.ids["a"], svc.ids["b"]], "shuffle": True, "repeat": False})
    assert r.status_code == 200 and r.json()["shuffle"] is True and len(r.json()["tracks"]) == 2
    assert op.get("/api/sound/disco").json()["repeat"] is False
    assert op.post("/api/sound/disco/play").json()["ok"] is True
    assert op.post("/api/sound/disco/pause").json()["ok"] is True
    assert op.post("/api/sound/disco/next").json()["ok"] is True
    assert op.put("/api/sound/disco", json={"sound_ids": ["x" * 32]}).status_code == 422
    assert op.put("/api/sound/disco", json={"sound_ids": [], "bogus": 1}).status_code == 422
    assert op.put("/api/sound/disco", json={"sound_ids": [svc.ids["a"]] * 501}).status_code == 422


def test_http_locked_is_423(rig):
    client, svc = rig
    op = client()
    op.put("/api/sound/disco", json={"sound_ids": [svc.ids["a"]]})
    svc.lock_music()                                    # internal since issue #372 (no route sets it)
    assert op.post("/api/sound/disco/play").status_code == 423
    assert op.post("/api/sound/disco/next").status_code == 423


# ---- Freier Lauf: its own playlist "freierlauf", same player ---------------------------------------------------------
FREE = {"disco": {"active": True, "kind": "free"}}


def test_free_list_is_always_offered_next_to_eisdisco_and_editable_like_it(svc):
    ids = [p["id"] for p in svc.playlists()]
    assert ids[:2] == ["eisdisco", "freierlauf"]
    assert next(p for p in svc.playlists() if p["id"] == "freierlauf")["name"] == "Freier Lauf"
    d = svc.update_playlist("freierlauf", add_sound_ids=[svc.ids["a"], svc.ids["b"]])
    assert d["name"] == "Freier Lauf" and [t["sound_id"] for t in d["tracks"]] == [svc.ids["a"], svc.ids["b"]]
    assert svc.get_disco()["tracks"] == []                                       # the Eisdisco list is untouched
    own = {t["tile_id"] for t in d["tracks"]}
    assert all(t["origin"] == "playlist:freierlauf" for t in svc.board["tiles"] if t["id"] in own)
    d2 = svc.update_playlist("freierlauf", name="Freier Lauf Abend")
    assert d2["name"] == "Freier Lauf Abend" and len(d2["tracks"]) == 2
    assert [p["id"] for p in svc.playlists()][:2] == ["eisdisco", "freierlauf"]


def test_free_list_belongs_to_no_game_event(svc):
    svc.update_playlist("freierlauf", add_sound_ids=[svc.ids["a"]])
    with pytest.raises(SoundError) as e:
        svc.set_event("goal_home", "freierlauf")
    assert e.value.status == 409 and e.value.code == "bad_binding"


def test_play_without_a_playlist_plays_the_free_list_in_free_skate_and_eisdisco_otherwise(svc):
    svc.set_disco([svc.ids["a"]])
    svc.update_playlist("freierlauf", add_sound_ids=[svc.ids["b"]])
    svc.on_state(FREE)
    assert svc.player_play()["ok"]
    assert names(svc) == [f"{svc.ids['b']}.wav"]                                  # its own list, not Eisdisco's
    assert svc.snapshot()["player"]["playlist_id"] == "freierlauf"


def test_old_disco_play_endpoint_uses_the_mode_default_too(svc, tmp_path):
    svc.set_disco([svc.ids["a"]])
    svc.update_playlist("freierlauf", add_sound_ids=[svc.ids["b"]])
    svc.on_state({"disco": {"active": True, "kind": "disco"}})
    svc.disco_play()
    assert names(svc) == [f"{svc.ids['a']}.wav"]


def test_free_skate_pause_is_a_plain_pause_never_a_lock(svc):
    svc.update_playlist("freierlauf", add_sound_ids=[svc.ids["a"], svc.ids["b"]])
    svc.on_state(FREE)
    svc.player_play("freierlauf")
    assert svc.player_pause()["ok"]
    sn = svc.snapshot()
    assert sn["locked"] is False and sn["music"]["paused"] is True               # not MUSIK STOPP
    svc.player_play("freierlauf")
    assert svc.snapshot()["music"]["paused"] is False and len(names(svc)) == 1
