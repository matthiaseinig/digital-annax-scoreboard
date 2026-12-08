"""One-off play of a library song (the Musik search, issue #257): ``player_play(sound_id=...)`` starts a song outside every
playlist, changes no list, and the playlist goes on after it; Prev restarts it, Next leaves it; the HTTP rules."""
import os

import pytest
from fastapi.testclient import TestClient
from sound_fakes import make_service

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.sound.errors import SoundError
from stadionuhr.sound.service import ONCE_PREFIX
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)


@pytest.fixture
def svc(tmp_path):
    s = make_service(tmp_path)
    s.set_disco([s.ids["a"], s.ids["b"], s.ids["c"]], shuffle=False, repeat=True)     # d is outside the playlist
    return s


def names(svc):
    return [e[2] for e in svc.fake_player.started()]


def finish(svc, ms=10_000):
    svc.fake_player.advance(ms)
    svc.tick()


def music(svc):
    return svc.snapshot()["music"]


def lists(svc):
    return ([dict(t) for t in svc.board["tiles"]], [dict(p) for p in svc.board["playlists"]])


def test_plays_a_song_outside_every_playlist_and_changes_no_list(svc):
    before = lists(svc)
    r = svc.player_play(sound_id=svc.ids["d"])
    assert r == {"ok": True, "tile_id": ONCE_PREFIX + svc.ids["d"][:12]}
    m = music(svc)
    assert m["playing"] and m["tile_id"] == r["tile_id"] and m["name"]
    assert lists(svc) == before


def test_the_playlist_goes_on_after_it_where_it_stood(svc):
    svc.disco_play()
    first = music(svc)["tile_id"]
    svc.player_play(sound_id=svc.ids["d"])
    finish(svc)
    after = music(svc)["tile_id"]
    assert after != first and not after.startswith(ONCE_PREFIX)        # the tile that followed the one before the search play
    tiles = next(p for p in svc.board["playlists"] if p["id"] == "eisdisco")["tile_ids"]
    assert tiles.index(after) == (tiles.index(first) + 1) % len(tiles)


def test_on_a_stopped_player_nothing_follows(svc):
    svc.disco_play()                                    # the player has a source ...
    svc.stop()                                          # ... and the operator stopped it
    finish(svc, 3000)
    assert not music(svc)["playing"] and svc._src
    svc.player_play(sound_id=svc.ids["d"])
    finish(svc)
    assert not music(svc)["playing"]


def test_stopped_player_then_two_oneoffs_nothing_follows(svc):
    svc.disco_play()
    svc.stop()
    finish(svc, 3000)
    svc.player_play(sound_id=svc.ids["d"])
    svc.player_play(sound_id=svc.ids["d"])              # a second hit while the first still runs: still no follower
    finish(svc, 2000)
    finish(svc)
    assert not music(svc)["playing"]


def test_a_oneoff_on_running_music_hands_the_playlist_on_even_after_two_oneoffs(svc):
    svc.disco_play()
    svc.player_play(sound_id=svc.ids["d"])
    svc.player_play(sound_id=svc.ids["d"])
    finish(svc, 2000)
    finish(svc)
    assert music(svc)["playing"] and not music(svc)["tile_id"].startswith(ONCE_PREFIX)


def test_next_leaves_it_for_the_following_tile_and_prev_restarts_it(svc):
    svc.disco_play()
    first = music(svc)["tile_id"]
    r = svc.player_play(sound_id=svc.ids["d"])
    svc.fake_player.advance(3000)
    svc.tick()
    n = len(svc.fake_player.started())
    assert svc.player_skip(-1)["tile_id"] == r["tile_id"]
    assert len(svc.fake_player.started()) == n + 1 and music(svc)["tile_id"] == r["tile_id"]
    nxt = svc.player_skip(1)["tile_id"]
    assert nxt != first and not nxt.startswith(ONCE_PREFIX)


def test_refusals(svc):
    with pytest.raises(SoundError) as e:
        svc.player_play(sound_id="0" * 32)
    assert e.value.status == 404
    os.unlink(svc.library.path(svc.ids["d"]))                          # a missing file answers like a tile without a file
    with pytest.raises(SoundError) as e:
        svc.player_play(sound_id=svc.ids["d"])
    assert e.value.status == 409 and e.value.code == "nothing_to_play"
    svc.lock_music()
    with pytest.raises(SoundError) as e:
        svc.player_play(sound_id=svc.ids["a"])
    assert e.value.status == 423


@pytest.fixture
def rig(svc):
    app = create_app(Engine(MockTransport(), Scoreboard()), "captures", sound=svc)

    def client(host=LOCAL):
        return TestClient(app, client=host)
    return client, svc


def test_http_play_by_sound_id_auth_and_shape(rig):
    client, svc = rig
    body = {"sound_id": svc.ids["d"]}
    assert client(OTHER).post("/api/sound/player/play", json=body).status_code == 401
    r = client().post("/api/sound/player/play", json=body)
    assert r.status_code == 200 and r.json()["tile_id"].startswith(ONCE_PREFIX)
    c = client()
    for bad in ({"sound_id": "../x"}, {"sound_id": "A" * 8}, {"sound_id": ""}, {"sound_id": "a" * 65},
                {"sound_id": svc.ids["d"], "playlist_id": "eisdisco"}, {"sound_id": svc.ids["d"], "tile_id": "x"}):
        assert c.post("/api/sound/player/play", json=bad).status_code == 422, bad
    assert c.post("/api/sound/player/play", json={"sound_id": "0" * 32}).status_code == 404
    svc.lock_music()
    assert c.post("/api/sound/player/play", json=body).status_code == 423
