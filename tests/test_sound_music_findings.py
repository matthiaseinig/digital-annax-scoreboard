"""review finding on the music player lane: explicit tile ownership, USB containment and ID3 bounds
(security paths), the MUSIK STOPP race at the start of a player track, USB resume and replay, repeat-off passes as a
set of remaining tracks, FIFOs on a stick, bounded ID3 parse time, tile id length, backup ordering, bad USB paths, and
the one-time notice for an old board that bound an event to the Eisdisco list."""
import io
import json
import os
import random
import shutil
import threading
import time

import pytest
from sound_fakes import (
    MP3,
    FakeClock,
    FakePlayer,
    StrictRunner,
    board,
    make_service,
    tile,
    wav_bytes,
)

from stadionuhr.sound import tags as tags_mod
from stadionuhr.sound.board import ID_RE
from stadionuhr.sound.errors import SoundError
from stadionuhr.sound.tags import read_tags


@pytest.fixture
def svc(tmp_path):
    return make_service(tmp_path)


def names(svc):
    return [os.path.basename(e[2]) for e in svc.fake_player.started()]


def wav(svc, k):
    return f"{svc.ids[k]}.wav"


def finish(svc, ms=10_000):
    svc.fake_player.advance(ms)
    svc.tick()


def tile_ids(svc):
    return {t["id"] for t in svc.board["tiles"]}


@pytest.fixture
def stick(svc, tmp_path):
    media = tmp_path / "media" / "STICK"
    (media / "Mix").mkdir(parents=True)
    for n in ("one", "two", "three"):
        (media / "Mix" / f"{n}.mp3").write_bytes(MP3)
    svc.library.media_roots, svc.library._is_mount = (str(tmp_path / "media"),), lambda p: True
    return str(media)


@pytest.fixture
def outside(tmp_path):
    """An EXISTING audio file outside the mount (the target every escape points at)."""
    d = tmp_path / "outside"
    d.mkdir()
    (d / "secret.mp3").write_bytes(MP3)
    (d / "two.mp3").write_bytes(MP3)
    return d


# ---- finding 1: ownership is explicit, never an id prefix ---------------------------------------------------------------
def test_admin_tiles_named_like_own_tiles_are_never_deleted(svc):
    """The review's example: an admin tile ``tore-tusch`` in playlist ``tore`` (the old prefix ``tore-t``) and an
    admin tile ``disco-x`` in the Eisdisco list (the old prefix ``disco-``)."""
    svc.put_board(board([tile("tore-tusch", svc.ids["a"]), tile("disco-x", svc.ids["b"])],
                        [("tore", ["tore-tusch"], None), ("eisdisco", ["disco-x"], None)],
                        {"goal_home": {"playlist_id": "tore", "auto": True}}))
    svc.update_playlist("tore", tile_ids=[])                  # removed from the list: unlisted, not deleted
    svc.set_disco([svc.ids["c"]])                             # the Eisdisco list replaced
    svc.update_playlist("eisdisco", tile_ids=[])
    assert {"tore-tusch", "disco-x"} <= tile_ids(svc)
    svc.delete_playlist("tore")
    assert {"tore-tusch", "disco-x"} <= tile_ids(svc)


def test_tiles_the_editor_created_carry_their_origin_and_go_with_the_list(svc):
    p = svc.create_playlist("Lauf")
    p = svc.update_playlist(p["id"], add_sound_ids=[svc.ids["a"], svc.ids["b"]])
    own = [t["tile_id"] for t in p["tracks"]]
    by_id = {t["id"]: t for t in svc.board["tiles"]}
    assert all(by_id[i]["origin"] == f"playlist:{p['id']}" for i in own)
    svc.set_disco([svc.ids["c"]])
    assert all(t["origin"] == "playlist:eisdisco" for t in svc.board["tiles"] if t["id"] not in own)
    svc.update_playlist(p["id"], tile_ids=[own[1]])
    assert own[0] not in tile_ids(svc)                         # its own tile is gone with it
    svc.put_board({**svc.board, "playlists": svc.board["playlists"] + [{"id": "other", "tile_ids": [own[1]]}]})
    svc.delete_playlist(p["id"])
    assert own[1] in tile_ids(svc)                             # another list still holds it


def test_old_disco_tiles_count_as_own_only_when_only_the_disco_list_uses_them(svc, tmp_path):
    """Migration: a tile the old Eisdisco editor made (``disco-`` + its sound id) that no other list holds is owned by
    the Eisdisco list; one that another list holds, or a look-alike name, stays foreign."""
    a, b, c = svc.ids["a"], svc.ids["b"], svc.ids["c"]
    legacy = {"format": "stadionuhr-soundboard", "v": 1, "tiles": [
        {"id": "disco-" + a[:12], "label": "A", "sound_id": a, "kind": "song"},
        {"id": "disco-" + b[:12], "label": "B", "sound_id": b, "kind": "song"},
        {"id": "disco-x", "label": "X", "sound_id": c, "kind": "song"},
        {"id": "disco-" + c[:12] + "-2", "label": "C2", "sound_id": c, "kind": "song"}],
        "playlists": [{"id": "eisdisco", "tile_ids": ["disco-" + a[:12], "disco-" + b[:12], "disco-x",
                                                      "disco-" + c[:12] + "-2"]},
                      {"id": "tore", "tile_ids": ["disco-" + b[:12]]}], "events": {}}
    (tmp_path / "soundboard.json").write_text(json.dumps(legacy))
    svc.board = svc._load_board()
    origin = {t["id"]: t["origin"] for t in svc.board["tiles"]}
    assert origin == {"disco-" + a[:12]: "playlist:eisdisco", "disco-" + b[:12]: None, "disco-x": None,
                      "disco-" + c[:12] + "-2": "playlist:eisdisco"}
    svc.set_disco([svc.ids["d"]])
    assert tile_ids(svc) >= {"disco-" + b[:12], "disco-x"}
    assert "disco-" + a[:12] not in tile_ids(svc) and "disco-" + c[:12] + "-2" not in tile_ids(svc)


# ---- finding 9: generated tile ids stay within ID_RE -------------------------------------------------------------------
def test_generated_tile_ids_fit_the_id_rule_for_a_60_char_playlist_id(svc):
    pid = "p" * 60
    svc.put_board(board([], [(pid, [], None)]))
    p = svc.update_playlist(pid, add_sound_ids=[svc.ids["a"], svc.ids["b"]])
    p = svc.update_playlist(pid, add_sound_ids=[svc.ids["c"]])
    assert len(p["tracks"]) == 3
    assert all(ID_RE.match(t["tile_id"]) for t in p["tracks"])


# ---- finding 2: USB containment (security path) ------------------------------------------------------------------------
ESCAPES = ("symlink", "absolute", "dotdot", "symdir")


def escape_path(kind, stick, outside):
    secret = outside / "secret.mp3"
    if kind == "symlink":
        os.symlink(secret, os.path.join(stick, "Mix", "link.mp3"))
        return "Mix/link.mp3"
    if kind == "absolute":
        return str(secret)
    if kind == "dotdot":
        return os.path.relpath(secret, stick)
    os.symlink(outside, os.path.join(stick, "Out"))
    return "Out/secret.mp3"


@pytest.mark.parametrize("kind", ESCAPES)
def test_usb_queue_refuses_a_path_that_leaves_the_stick(svc, stick, outside, kind):
    path = escape_path(kind, stick, outside)
    assert os.path.isfile(os.path.join(stick, path))          # the target exists: only containment refuses it
    with pytest.raises(SoundError) as e:
        svc.player_play(usb={"volume": stick, "paths": [path]})
    assert (e.value.status, e.value.code) == (400, "unsafe_path")
    assert svc.fake_player.started() == []


@pytest.mark.parametrize("kind", ESCAPES)
def test_usb_track_refuses_an_escape_that_appears_after_queueing(svc, stick, outside, kind):
    """The check at play time (_usb_track): the queue was fine when chosen, then a file or folder became an escape."""
    svc.player_play(usb={"volume": stick, "paths": ["Mix/one.mp3", "Mix/two.mp3"], "repeat": False})
    two = os.path.join(stick, "Mix", "two.mp3")
    if kind == "symlink":
        os.remove(two)
        os.symlink(outside / "secret.mp3", two)
    elif kind == "symdir":
        shutil.move(os.path.join(stick, "Mix"), os.path.join(stick, "Mix.old"))
        os.symlink(outside, os.path.join(stick, "Mix"))       # Mix/two.mp3 now names outside/two.mp3
    else:
        svc._src["paths"][1] = escape_path(kind, stick, outside)
    finish(svc)
    assert names(svc) == ["one.mp3"]
    assert all(outside.as_posix() not in e[2] for e in svc.fake_player.log if e[0] == "start")


# ---- finding 2: ID3 bounds (security path) -----------------------------------------------------------------------------
def syncsafe(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def frame(fid, payload):
    return fid.encode() + len(payload).to_bytes(4, "big") + b"\x00\x00" + payload


class Counting(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.nread = 0

    def read(self, n=-1):
        b = super().read(n)
        self.nread += len(b)
        return b


def test_a_tag_declaring_more_than_the_cap_is_ignored(tmp_path):
    body = frame("TIT2", b"\x03Title") + b"\x00" * 64
    p = tmp_path / "big.mp3"
    p.write_bytes(b"ID3\x03\x00\x00" + syncsafe(tags_mod.MAX_TAG_BYTES + 1) + body + b"\xff\xfb" * 8)
    assert "title" not in read_tags(p)


@pytest.mark.parametrize("size", [20_000, 150_000])     # over MAX_TEXT_BYTES; the second also over MAX_SCAN_BYTES
def test_a_huge_text_frame_is_skipped_not_read(size):
    data = b"ID3\x03\x00\x00" + syncsafe(200_000) + frame("TIT2", b"\x03" + b"A" * size)
    data += b"\x00" * (10 + 200_000 - len(data))
    f = Counting(data)
    out = tags_mod._v2(f)
    assert "title" not in out
    assert f.nread < 8 * 1024, f.nread                         # only headers were read, never the body


# ---- finding 8: the ID3 reader's worst case is bounded ------------------------------------------------------------------
def test_a_crafted_16mb_tag_of_tiny_frames_parses_in_under_50ms(tmp_path):
    one = frame("XXXX", b"\x00")
    n = (tags_mod.MAX_TAG_BYTES - 64) // len(one)
    body = one * n
    p = tmp_path / "crafted.mp3"
    p.write_bytes(b"ID3\x03\x00\x00" + syncsafe(len(body)) + body + frame("TIT2", b"\x03late"))
    best = min(_timed(read_tags, p) for _ in range(3))
    assert best < 0.05, f"{best * 1000:.1f} ms"


def _timed(fn, *a):
    t0 = time.perf_counter()
    fn(*a)
    return time.perf_counter() - t0


def test_frames_are_capped_and_the_reader_stops_once_it_has_all_four():
    junk = frame("XXXX", b"\x00") * (tags_mod.MAX_FRAMES + 5)
    data = b"ID3\x03\x00\x00" + syncsafe(len(junk) + 64) + junk + frame("TIT2", b"\x03late") + b"\x00" * 50
    assert tags_mod._v2(Counting(data)) == {}                  # past the frame cap: not parsed
    four = (frame("TIT2", b"\x03t") + frame("TPE1", b"\x03a") + frame("TALB", b"\x03l") + frame("TRCK", b"\x033")
            + frame("XXXX", b"\x00" * 9))
    data = b"ID3\x03\x00\x00" + syncsafe(len(four)) + four
    f = Counting(data)
    assert tags_mod._v2(f) == {"title": "t", "artist": "a", "album": "l", "track": "3"}
    assert f.nread == 10 + len(four) - len(frame("XXXX", b"\x00" * 9))


# ---- finding 3: MUSIK STOPP between the gate and the start ---------------------------------------------------------------
def test_a_lock_landing_inside_the_player_start_starts_no_voice(svc, monkeypatch):
    svc.set_disco([svc.ids["a"], svc.ids["b"]])
    orig = svc.rotation.next_tile

    def lock_then_pick(pl, *a, **k):
        svc.lock_music()                                      # MUSIK STOPP lands after the gate, before the start
        return orig(pl, *a, **k)
    monkeypatch.setattr(svc.rotation, "next_tile", lock_then_pick)
    with pytest.raises(SoundError) as e:
        svc.player_play()
    assert e.value.status == 423
    assert svc.fake_player.started() == []


def test_a_lock_and_unlock_inside_the_player_start_still_starts_no_voice(svc, monkeypatch):
    """The lock sequence: a MUSIK STOPP that came and went in the window still cancels the start."""
    svc.set_disco([svc.ids["a"]])
    orig = svc.rotation.next_tile

    def flick(pl, *a, **k):
        svc.lock_music()
        svc.unlock_music()
        return orig(pl, *a, **k)
    monkeypatch.setattr(svc.rotation, "next_tile", flick)
    with pytest.raises(SoundError) as e:
        svc.player_play()
    assert e.value.status == 423 and svc.fake_player.started() == []


def test_a_lock_landing_inside_the_players_start_call_stops_the_new_voice(svc, monkeypatch):
    """The last window: MUSIK STOPP lands while mpv is being started (its silencing listed the voices before this one
    existed). The check right after the start ends the new voice at once."""
    svc.set_disco([svc.ids["a"]])
    orig = svc.fake_player.start

    def lock_then_start(*a, **k):
        svc.lock_music()                                      # lists no voice yet: this one is not silenced by it
        orig(*a, **k)
    monkeypatch.setattr(svc.fake_player, "start", lock_then_start)
    with pytest.raises(SoundError) as e:
        svc.player_play()
    assert e.value.status == 423
    assert svc.fake_player.playing() == {} and svc.mixer.voices == []


def test_a_lock_landing_while_the_next_usb_track_is_resolved_starts_no_voice(svc, stick, monkeypatch):
    svc.player_play(usb={"volume": stick, "paths": ["Mix/one.mp3", "Mix/two.mp3"]})
    orig = svc.library.usb_resolve

    def lock_then_resolve(*a):
        svc.lock_music()
        return orig(*a)
    monkeypatch.setattr(svc.library, "usb_resolve", lock_then_resolve)
    svc.fake_player.advance(10_000)
    svc.tick()                                                # one.mp3 ended: the continuation runs into the lock
    assert names(svc) == ["one.mp3"]


def test_a_slow_usb_read_is_done_before_the_gate_off_the_worker(tmp_path):
    """A slow stick (volume scan) with MUSIK STOPP landing during it: the read runs on the caller, not on the sound
    worker, and the worker's gate then refuses: no voice starts."""
    from stadionuhr.config import Config
    from stadionuhr.sound.library import Library
    from stadionuhr.sound.service import SoundService

    clock = FakeClock()
    player = FakePlayer(clock)
    lib = Library(tmp_path / "sounds", disk_free=lambda p: 10**10, probe=lambda p, e: 10_000)
    lib.add_stream("a.wav", io.BytesIO(wav_bytes()))
    media = tmp_path / "media" / "STICK"
    media.mkdir(parents=True)
    (media / "one.mp3").write_bytes(MP3)
    lib.media_roots, lib._is_mount = (str(tmp_path / "media"),), lambda p: True
    svc = SoundService(tmp_path, Config(tmp_path), player=player, run=StrictRunner(), clock=clock, library=lib,
                       rng=random.Random(1))
    try:
        entered, release, threads, out = threading.Event(), threading.Event(), [], []
        orig = lib.usb_root

        def slow(volume):
            threads.append(threading.current_thread().name)
            entered.set()
            release.wait(5)
            return orig(volume)
        lib.usb_root = slow

        def play():
            try:
                out.append(svc.player_play(usb={"volume": str(media), "paths": ["one.mp3"]}))
            except SoundError as e:
                out.append(e)
        t = threading.Thread(target=play, name="api-caller")
        t.start()
        assert entered.wait(5)
        svc.lock_music()
        release.set()
        t.join(5)
        assert not t.is_alive()
        assert isinstance(out[0], SoundError) and out[0].status == 423
        assert player.started() == []
        assert "sound-worker" not in threads
    finally:
        svc.close()


# ---- finding 4: Pause then Play on a USB source resumes the same queue ----------------------------------------------------
def test_pause_then_play_with_the_same_usb_queue_resumes(svc, stick):
    q = {"volume": stick, "paths": ["Mix/one.mp3", "Mix/two.mp3", "Mix/three.mp3"], "shuffle": False, "repeat": True}
    svc.player_play(usb=dict(q))
    svc.player_skip(1)
    svc.fake_player.advance(2000)
    svc.player_pause()
    r = svc.player_play(usb=dict(q, paths=list(q["paths"])))      # the panel sends the same queue again
    assert names(svc) == ["one.mp3", "two.mp3"]
    assert r["tile_id"] == "usb:Mix/two.mp3"
    svc._publish()
    assert svc.snapshot()["player"]["playing"] is True
    svc.player_play(usb=dict(q, paths=["Mix/three.mp3"]))          # another queue starts fresh
    assert names(svc)[-1] == "three.mp3"


def test_play_with_the_same_usb_queue_after_its_track_was_cut_goes_on_with_the_queue(svc, stick):
    """A goal song (or Stop) cut the queue's track: Play with the same queue goes on with the next file, like a playlist,
    instead of starting the queue over."""
    q = {"volume": stick, "paths": ["Mix/one.mp3", "Mix/two.mp3", "Mix/three.mp3"]}
    svc.player_play(usb=dict(q))
    svc.stop("music")
    finish(svc, 1000)
    svc.player_play(usb=dict(q))
    assert names(svc) == ["one.mp3", "two.mp3"]


def test_pause_then_play_resumes_a_shuffled_usb_queue_too(svc, stick):
    q = {"volume": stick, "paths": ["Mix/one.mp3", "Mix/two.mp3", "Mix/three.mp3"], "shuffle": True}
    svc.player_play(usb=dict(q))
    svc.player_pause()
    svc.player_play(usb=dict(q))
    assert len(names(svc)) == 1


# ---- finding 5: a repeat-off pass is the set of remaining tracks ---------------------------------------------------------
def test_repeat_off_pass_plays_every_remaining_track_when_its_first_track_is_removed(svc):
    """The review's a, b, c, d: the pass starts at c (the rotation points there), d plays, c is removed from the
    list: a and b must still play once, then the pass ends."""
    ids = [svc.ids[k] for k in "abcd"]
    svc.set_disco(ids, repeat=True)
    svc.disco_play()
    finish(svc)                                               # a, b: the rotation now points at c
    svc.stop("music")
    finish(svc, 1000)
    svc.set_disco(ids, repeat=False)
    n = len(names(svc))
    svc.disco_play()                                          # c
    finish(svc)                                               # d
    svc.set_disco([svc.ids[k] for k in "abd"], repeat=False)  # c (where the pass began) removed mid-pass
    for _ in range(5):
        finish(svc)
    assert names(svc)[n:] == [wav(svc, k) for k in "cdab"]
    assert svc.snapshot()["music"]["playing"] is False


def test_a_track_added_mid_pass_joins_the_pass(svc):
    svc.set_disco([svc.ids[k] for k in "ab"], repeat=False)
    svc.disco_play()                                          # a
    svc.set_disco([svc.ids[k] for k in "abc"], repeat=False)
    for _ in range(4):
        finish(svc)
    assert names(svc) == [wav(svc, k) for k in "abc"]


# ---- finding 6: Play after a finished USB queue replays it -----------------------------------------------------------------
def test_play_after_a_finished_usb_queue_replays_it_never_the_disco_list(svc, stick):
    svc.set_disco([svc.ids["a"]])
    svc.player_play(usb={"volume": stick, "paths": ["Mix/one.mp3", "Mix/two.mp3"], "repeat": False})
    for _ in range(3):
        finish(svc)
    assert names(svc) == ["one.mp3", "two.mp3"] and svc.snapshot()["music"]["playing"] is False
    svc.player_play()
    assert names(svc)[-1] == "one.mp3"
    svc._publish()
    assert svc.snapshot()["player"]["source"] == "usb"
    for _ in range(3):
        finish(svc)
    svc.disco_play()                                          # the old Eisdisco endpoint follows the same rule
    assert names(svc)[-1] == "one.mp3" and wav(svc, "a") not in names(svc)


# ---- finding 7: FIFOs and other non-regular files on a stick ----------------------------------------------------------------
def _bounded(fn, *a):
    out = []
    t = threading.Thread(target=lambda: out.append(fn(*a)), daemon=True)
    t.start()
    t.join(3)
    assert not t.is_alive(), "blocked on a FIFO"
    return out[0]


def test_usb_files_skips_a_fifo_without_opening_it(svc, stick):
    fifo = os.path.join(stick, "Mix", "pipe.mp3")
    os.mkfifo(fifo)
    files = _bounded(svc.library.usb_files, stick)
    assert sorted(f["path"] for f in files) == ["Mix/one.mp3", "Mix/three.mp3", "Mix/two.mp3"]
    assert _bounded(read_tags, fifo) == {}


# ---- finding 10: backups from one clock read, ordered by a sequence --------------------------------------------------------
def test_backups_rotate_by_sequence_when_the_wall_clock_goes_backwards(svc, tmp_path):
    t = [2_000_000_000.0]

    def wall():
        t[0] -= 3600.0                                         # every read is an hour EARLIER than the last
        return t[0]
    svc.wall = wall
    for i in range(25):
        svc.update_playlist("eisdisco", name=f"E{i}")
    assert len(list((tmp_path / "backups").glob("soundboard-*.json"))) == 20
    newest = svc.backups()[0]["name"]
    kept = json.loads((tmp_path / "backups" / newest).read_text())
    assert next(p for p in kept["playlists"] if p["id"] == "eisdisco")["name"] == "E23"
    seqs = [int(b["name"].split("-")[1]) for b in svc.backups()]
    assert seqs == sorted(seqs, reverse=True) and seqs[0] - seqs[-1] == 19
    svc.restore_backup(newest)
    assert next(p for p in svc.board["playlists"] if p["id"] == "eisdisco")["name"] == "E23"


# ---- finding 11: a NUL byte or an over-long USB path is a 400 ---------------------------------------------------------------
@pytest.mark.parametrize("bad", ["Mix/one\x00.mp3", "Mix/" + "x" * 300 + ".mp3", "a/" * 3000 + "x.mp3", "Mix/\ud800.mp3"],
                         ids=["nul", "long-name", "long-path", "surrogate"])
def test_usb_play_with_a_nul_or_overlong_path_is_400(svc, stick, bad):
    with pytest.raises(SoundError) as e:
        svc.player_play(usb={"volume": stick, "paths": [bad]})
    assert e.value.status == 400


# ---- 12c: an old board that bound an event to the Eisdisco list leaves a one-time notice --------------------------------
def test_old_board_with_an_event_on_eisdisco_is_cleared_with_a_one_time_notice(svc, tmp_path):
    old = {"format": "stadionuhr-soundboard", "v": 1, "tiles": [], "playlists": [{"id": "eisdisco", "tile_ids": []}],
           "events": {"goal_home": {"playlist_id": "eisdisco", "auto": True}}}
    (tmp_path / "soundboard.json").write_text(json.dumps(old))
    from stadionuhr.config import Config
    from stadionuhr.sound.service import SoundService
    s = SoundService(tmp_path, Config(tmp_path), player=svc.player, run=StrictRunner(), clock=svc.clock,
                     start_thread=False, library=svc.library)
    assert s.board["events"]["goal_home"]["playlist_id"] is None
    assert [(n["code"], n["event"]) for n in s.notices()] == [("disco_binding_cleared", "goal_home")]
    assert "Tor Heim" in s.notices()[0]["message"] and "Eisdisco" in s.notices()[0]["message"]
    again = SoundService(tmp_path, Config(tmp_path), player=svc.player, run=StrictRunner(), clock=svc.clock,
                         start_thread=False, library=svc.library)
    assert len(again.notices()) == 1                           # recorded once, not again at every start
    again.dismiss_notices()
    third = SoundService(tmp_path, Config(tmp_path), player=svc.player, run=StrictRunner(), clock=svc.clock,
                         start_thread=False, library=svc.library)
    assert third.notices() == []


def test_putting_a_board_with_an_event_on_eisdisco_records_the_notice(svc):
    svc.put_board(board([], [("eisdisco", [], None)], {"period_end": {"playlist_id": "eisdisco", "auto": True}}))
    assert svc.board["events"]["period_end"]["playlist_id"] is None
    assert [n["event"] for n in svc.notices()] == ["period_end"]


# ---- 12b: the transport button follows the operator's pause, never an effect ----------------------------------------------
def test_the_snapshot_tells_the_operators_pause_from_an_effect_holding_the_song(svc):
    svc.set_disco([svc.ids["a"]])
    svc.put_board({**svc.board, "tiles": svc.board["tiles"] + [tile("horn", svc.ids["d"], kind="effect", music_bed="pause")]})
    svc.disco_play()
    svc.play_tile("horn")
    svc.tick()
    m = svc.snapshot()["music"]
    assert m["playing"] is True and m["paused"] is True and m["user_paused"] is False   # the horn holds it: still "audible"
    svc.player_pause()
    svc.tick()
    assert svc.snapshot()["music"]["user_paused"] is True
