"""Playlists and the music player: create, rename, reorder, add, delete; own tiles only; event bindings; repeat-off
passes on the rotation round; Prev; MUSIK STOPP guard; board backups; USB stick as a direct source (fake mount)."""
import json
import os

import pytest
from sound_fakes import MP3, board, make_service, tile

from stadionuhr.sound.board import normalize_board
from stadionuhr.sound.errors import SoundError


@pytest.fixture
def svc(tmp_path):
    return make_service(tmp_path)


def names(svc):
    return [e[2] for e in svc.fake_player.started()]


def wav(svc, k):
    return f"{svc.ids[k]}.wav"


def finish(svc, ms=10_000):
    svc.fake_player.advance(ms)
    svc.tick()


# ---- review finding 3: own tiles only, no event binding to the Eisdisco list ----------------------------------------
def test_disco_edit_never_removes_a_foreign_tile(svc):
    svc.put_board(board([tile("goal1", svc.ids["a"])], [("eisdisco", ["goal1"], "cycle"), ("tore", [], "cycle")]))
    svc.set_disco([svc.ids["b"]])
    assert "goal1" in {t["id"] for t in svc.board["tiles"]}            # put there by an admin: never dropped
    assert [t["id"][:6] for t in svc.board["tiles"] if t["id"] != "goal1"] == ["disco-"]


def test_no_event_may_bind_the_disco_list(svc):
    b = normalize_board(board([], [("eisdisco", [], None)], {"goal_home": {"playlist_id": "eisdisco", "auto": True}}))
    assert b["events"]["goal_home"]["playlist_id"] is None
    with pytest.raises(SoundError) as e:
        svc.set_event("goal_home", "eisdisco")
    assert e.value.status == 409


def test_playlist_edit_leaves_event_bindings_alone(svc):
    svc.put_board(board([tile("g", svc.ids["a"])], [("tore", ["g"], None)], {"goal_home": {"playlist_id": "tore", "auto": True}}))
    svc.update_playlist("tore", name="Tore neu", add_sound_ids=[svc.ids["b"]])
    assert svc.board["events"]["goal_home"] == {"playlist_id": "tore", "auto": True, "lead_id": None, "combo": "after", "gap_ms": 0}
    assert svc.board["playlists"][0]["name"] == "Tore neu" and len(svc.board["playlists"][0]["tile_ids"]) == 2


# ---- playlists ------------------------------------------------------------------------------------------------------
def test_create_add_reorder_remove_and_delete(svc):
    p = svc.create_playlist("Freier Lauf")
    assert p["id"].startswith("pl") and p["name"] == "Freier Lauf" and p["tracks"] == []
    p = svc.update_playlist(p["id"], add_sound_ids=[svc.ids["a"], svc.ids["b"], svc.ids["a"]])
    ids = [t["tile_id"] for t in p["tracks"]]
    assert [t["sound_id"] for t in p["tracks"]] == [svc.ids["a"], svc.ids["b"]]
    p = svc.update_playlist(p["id"], tile_ids=[ids[1], ids[0]])
    assert [t["tile_id"] for t in p["tracks"]] == [ids[1], ids[0]]
    with pytest.raises(SoundError):
        svc.update_playlist(p["id"], tile_ids=["nope"])
    p = svc.update_playlist(p["id"], tile_ids=[ids[1]])
    assert ids[0] not in {t["id"] for t in svc.board["tiles"]}           # its own tile is gone with it
    svc.set_event("goal_home", p["id"])
    assert svc.playlists()[-1]["bound"] == ["goal_home"]
    svc.delete_playlist(p["id"])
    assert svc.board["events"]["goal_home"]["playlist_id"] is None and ids[1] not in {t["id"] for t in svc.board["tiles"]}
    assert svc.playlists()[0]["id"] == "eisdisco"                          # always offered


def test_tracks_show_id3_title_and_artist(svc, tmp_path):
    from test_sound_tags import AUDIO, frame, id3v2
    f = tmp_path / "x.mp3"
    f.write_bytes(id3v2([frame("TIT2", b"\x03Song"), frame("TPE1", b"\x03Band")]) + MP3 + AUDIO)
    with open(f, "rb") as fh:
        sid = svc.library.add_stream("x.mp3", fh)["id"]
    assert svc.library.get(sid)["title"] == "Song" and svc.library.get(sid)["artist"] == "Band"
    t = svc.update_playlist("eisdisco", add_sound_ids=[sid])["tracks"][0]
    assert (t["name"], t["title"], t["artist"]) == ("Song", "Song", "Band")


# ---- review finding 4: repeat off plays each track exactly once per pass -------------------------------------------
@pytest.mark.parametrize("shuffle", [False, True])
def test_repeat_off_with_a_missing_file_plays_each_track_once(svc, shuffle):
    svc.set_disco([svc.ids[k] for k in "abcd"], shuffle=shuffle, repeat=False)
    os.remove(svc.library.path(svc.ids["c"]))                 # one file is missing
    for _ in range(3):                                        # several passes, shuffle rounds out of step with them
        n = len(names(svc))
        svc.disco_play()
        for _ in range(6):
            finish(svc)
        got = names(svc)[n:]
        assert sorted(got) == sorted(wav(svc, k) for k in "abd"), got
        assert svc.snapshot()["music"]["playing"] is False


def test_repeat_off_cycle_starting_mid_list_wraps_once(svc):
    svc.set_disco([svc.ids[k] for k in "abc"], repeat=True)
    svc.disco_play()
    finish(svc)                                               # a, b plays: the rotation now points at c
    svc.stop("music")
    finish(svc, 1000)
    svc.set_disco([svc.ids[k] for k in "abc"], repeat=False)
    n = len(names(svc))
    svc.disco_play()
    for _ in range(5):
        finish(svc)
    assert names(svc)[n:] == [wav(svc, "c"), wav(svc, "a"), wav(svc, "b")]


# ---- review finding 5: the continuation honours MUSIK STOPP ---------------------------------------------------------
def test_no_next_track_under_musik_stopp(svc):
    svc.set_disco([svc.ids["a"], svc.ids["b"]])
    svc.disco_play()
    svc.locked = True                                         # the flag alone (as lock_music sets it first)
    v = svc._player_voice()
    svc._voice_ended(v)
    assert names(svc) == [wav(svc, "a")]
    with pytest.raises(SoundError) as e:
        svc.player_skip(1)
    assert e.value.status == 423


# ---- player ---------------------------------------------------------------------------------------------------------
def test_player_plays_any_playlist_prev_and_snapshot(svc):
    p = svc.create_playlist("Lauf")
    svc.update_playlist(p["id"], add_sound_ids=[svc.ids["a"], svc.ids["b"], svc.ids["c"]])
    svc.player_play(p["id"])
    svc.player_skip(1)
    assert names(svc) == [wav(svc, "a"), wav(svc, "b")]
    svc.player_skip(-1)
    assert names(svc)[-1] == wav(svc, "a")
    svc.player_skip(1)
    assert names(svc)[-1] == wav(svc, "b")                    # after Prev the list goes on in order
    svc._publish()
    snap = svc.snapshot()["player"]
    assert snap["playlist_id"] == p["id"] and snap["source"] == "playlist" and snap["playing"] is True
    svc.player_pause()
    svc._publish()
    assert svc.snapshot()["player"]["paused"] is True
    svc.player_play()                                          # resume, no new track
    assert names(svc)[-1] == wav(svc, "b") and len(names(svc)) == 4


def test_player_plays_the_tapped_song_and_goes_on_after_it(svc):
    """Issue #179 point 1: a tap on a row plays that song of the list now (also while another one plays or after a pause)."""
    p = svc.create_playlist("Lauf")
    view = svc.update_playlist(p["id"], add_sound_ids=[svc.ids["a"], svc.ids["b"], svc.ids["c"]])
    tiles = [x["tile_id"] for x in view["tracks"]]
    svc.player_play(p["id"], tile_id=tiles[1])
    assert names(svc) == [wav(svc, "b")]
    svc.player_play(p["id"], tile_id=tiles[0])                 # another song while one plays: it takes over
    assert names(svc)[-1] == wav(svc, "a")
    svc.player_skip(1)
    assert names(svc)[-1] == wav(svc, "b")                     # the list goes on after the tapped song
    svc.player_pause()
    svc.player_play(p["id"], tile_id=tiles[2])                 # a pause does not keep the tapped song from starting
    assert names(svc)[-1] == wav(svc, "c")
    with pytest.raises(SoundError) as e:
        svc.player_play(p["id"], tile_id="nope")
    assert e.value.code == "bad_tile"
    other = svc.create_playlist("Andere")
    with pytest.raises(SoundError):
        svc.player_play(other["id"], tile_id=tiles[0])         # a song of another list
    with pytest.raises(SoundError):
        svc.player_play(tile_id=tiles[0])                      # the song needs its list


def test_a_tapped_song_counts_as_played_for_the_pass_and_the_shuffle_round(svc):
    p = svc.create_playlist("Lauf")
    view = svc.update_playlist(p["id"], add_sound_ids=[svc.ids["a"], svc.ids["b"], svc.ids["c"]], repeat=False)
    tiles = [x["tile_id"] for x in view["tracks"]]
    svc.player_play(p["id"], tile_id=tiles[1])
    played = [names(svc)[-1]]
    for _ in range(2):
        finish(svc)
        played.append(names(svc)[-1])
    assert sorted(played) == sorted(wav(svc, k) for k in "abc")       # one pass: the tapped song once, the others once
    finish(svc)
    assert len(names(svc)) == 3                                        # the pass is over
    q = svc.create_playlist("Mix")
    view = svc.update_playlist(q["id"], add_sound_ids=[svc.ids["a"], svc.ids["b"], svc.ids["c"]], shuffle=True)
    t2 = [x["tile_id"] for x in view["tracks"]]
    svc.player_play(q["id"], tile_id=t2[0])
    assert svc.rotation.state[q["id"]]["played"] == [t2[0]]            # in the round's history: no repeat before the others


# ---- backups --------------------------------------------------------------------------------------------------------
def test_every_board_write_keeps_a_backup_rotated_to_20_and_restore(svc, tmp_path):
    svc.create_playlist("A")
    first = svc.board
    for i in range(25):
        svc.create_playlist(f"P{i}") if i < 20 else svc.update_playlist("eisdisco", name=f"E{i}")
    files = sorted((tmp_path / "backups").glob("soundboard-*.json"))
    assert len(files) == 20 and len(svc.backups()) == 20
    newest = svc.backups()[0]["name"]
    kept = json.loads((tmp_path / "backups" / newest).read_text())       # the version before the last write
    assert next(p for p in kept["playlists"] if p["id"] == "eisdisco")["name"] == "E23"
    restored = svc.restore_backup(svc.backups()[-1]["name"])
    assert len(restored["playlists"]) < len(first["playlists"]) + 20
    with pytest.raises(SoundError):
        svc.restore_backup("../soundboard.json")


# ---- USB stick as a direct source ------------------------------------------------------------------------------------
@pytest.fixture
def stick(svc, tmp_path):
    media = tmp_path / "media" / "STICK"
    (media / "Mix").mkdir(parents=True)
    for n in ("one", "two", "three"):
        (media / "Mix" / f"{n}.mp3").write_bytes(MP3)
    svc.library.media_roots, svc.library._is_mount = (str(tmp_path / "media"),), lambda p: True
    return str(media)


def test_usb_queue_plays_from_the_stick_without_copying(svc, stick):
    before = len(svc.library.list())
    svc.player_play(usb={"volume": stick, "paths": ["Mix/one.mp3", "Mix/two.mp3"], "repeat": False})
    finish(svc)
    finish(svc)
    assert [os.path.basename(n) for n in names(svc)] == ["one.mp3", "two.mp3"]
    assert len(svc.library.list()) == before
    with pytest.raises(SoundError):
        svc.player_play(usb={"volume": stick, "paths": ["../../etc/passwd"]})


def test_usb_stick_removed_stops_cleanly(svc, stick, tmp_path):
    svc.player_play(usb={"volume": stick, "paths": ["Mix/one.mp3", "Mix/two.mp3", "Mix/three.mp3"]})
    os.remove(os.path.join(stick, "Mix", "two.mp3"))           # a file gone: skipped
    finish(svc)
    assert os.path.basename(names(svc)[-1]) == "three.mp3"
    svc.library._is_mount = lambda p: False                    # the stick is pulled
    finish(svc)
    assert len(names(svc)) == 2 and svc.snapshot()["error"] == "usb_gone"
    assert svc.snapshot()["music"]["playing"] is False


def test_usb_queue_refused_under_musik_stopp(svc, stick):
    svc.locked = True
    with pytest.raises(SoundError) as e:
        svc.player_play(usb={"volume": stick, "paths": ["Mix/one.mp3"]})
    assert e.value.status == 423 and names(svc) == []


# ---- external sources: the contract (Bluetooth) ------------------------------------------------------------
def test_external_contract_and_control_not_supported_yet(svc):
    e = svc.external()
    assert e["source"] is None and e["available"] == {"bluetooth": False} and e["controls"] is False
    assert e["now_playing"] is None and "spotify" not in e
    for action in ("prev", "playpause", "next"):
        with pytest.raises(SoundError) as ex:
            svc.external_control(action)
        assert ex.value.status == 501
    with pytest.raises(SoundError) as ex:
        svc.external_control("eject")
    assert ex.value.status == 400


def test_snapshot_music_carries_the_artist_of_the_playing_song(svc, tmp_path):
    from test_sound_tags import AUDIO, frame, id3v2
    f = tmp_path / "y.mp3"
    f.write_bytes(id3v2([frame("TIT2", b"\x03Song"), frame("TPE1", b"\x03Band")]) + MP3 + AUDIO)
    with open(f, "rb") as fh:
        sid = svc.library.add_stream("y.mp3", fh)["id"]
    svc.update_playlist("eisdisco", add_sound_ids=[sid])
    svc.disco_play()
    m = svc.snapshot()["music"]
    assert (m["name"], m["artist"]) == ("Song", "Band")


def test_snapshot_music_artist_is_empty_for_an_untagged_song(svc):
    svc.set_disco([svc.ids["a"]])
    svc.disco_play()
    assert svc.snapshot()["music"]["artist"] == ""


def _tagged_sound(svc, tmp_path):
    from test_sound_tags import AUDIO, frame, id3v2
    f = tmp_path / "t.mp3"
    f.write_bytes(id3v2([frame("TIT2", b"\x03Song"), frame("TPE1", b"\x03Band")]) + MP3 + AUDIO)
    with open(f, "rb") as fh:
        return svc.library.add_stream("t.mp3", fh)["id"]


def test_track_of_a_sound_deleted_mid_start_is_none_not_an_attribute_error(svc, monkeypatch):
    t = tile("gone", svc.ids["a"], label="")
    monkeypatch.setattr(svc.library, "get", lambda sound_id: None)     # path() found the file, the entry is gone by now
    monkeypatch.setattr(svc.library, "path", lambda sound_id: "/x/a.wav")
    assert svc._track(t) is None
    with pytest.raises(SoundError) as ex:                              # a clean 409 for the play call, not a crash
        svc.put_board(board([t], [("pl", ["gone"], None)]))
        svc._tile_track("gone")
    assert ex.value.status == 409


def test_a_labelled_tile_shows_its_label_without_the_artist(svc, tmp_path):
    sid = _tagged_sound(svc, tmp_path)
    svc.put_board(board([tile("l", sid, label="Torhorn"), tile("u", sid, label=""), tile("p", sid, label="Song")]))
    tiles = svc._tiles()
    tr = svc._track(tiles["l"])
    assert (tr.name, tr.artist) == ("Torhorn", "")
    tr = svc._track(tiles["u"])
    assert (tr.name, tr.artist) == ("Song", "Band")
    tr = svc._track(tiles["p"])                                          # a playlist tile: its label is the title
    assert (tr.name, tr.artist) == ("Song", "Band")
