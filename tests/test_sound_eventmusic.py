"""Event music: shuffle per event playlist, the lead-in sound before the song (after / together, gap), the start
offset of songs, the migration of an old board and the unchanged hard rules (MUSIK STOPP, timeout, faceoff)."""
import json
import random

import pytest
from sound_fakes import board, make_service, tile

from stadionuhr.sound.board import default_board, normalize_board
from stadionuhr.sound.errors import SoundError
from stadionuhr.state import Scoreboard


class Game:
    def __init__(self, svc):
        self.svc, self.b = svc, Scoreboard(preset="DEB_SENIOR")
        self.feed()

    def feed(self):
        self.svc.on_state(self.b.snapshot())

    def do(self, fn, *a, **kw):
        fn(*a, **kw)
        self.feed()

    def time(self, ms, step=50):
        for _ in range(ms // step):
            self.svc.fake_player.advance(step)
            self.svc.tick()


def setup(tmp_path, tiles, playlists, events, lead_ms=2000):
    """Sound ``a`` is the 2 s lead-in (an effect tile ``lead``); every other sound is 10 s."""
    svc = make_service(tmp_path)
    ids = svc.ids
    svc.fake_player.durations[str(svc.library.path(ids["a"]))] = lead_ms
    ts = [tile(t[0], ids.get(t[1]), **(t[2] if len(t) > 2 else {})) for t in tiles]
    svc.put_board(board(ts, playlists, events))
    return svc, Game(svc)


LEAD = ("lead", "a", {"kind": "effect", "music_bed": "pause"})
SONG = ("song", "b", {"kind": "song", "stop_at_faceoff": False})


def ev(**kw):
    return {"goal_home": {"playlist_id": "pl", "auto": True, **kw}}


def names(svc):
    by_file = {svc.library.path(sid).name: n for n, sid in svc.ids.items()}
    return [by_file[e[2]] for e in svc.fake_player.started()]


# ---- shuffle per event playlist -------------------------------------------------------------------------------------
def test_event_binding_shuffle_plays_every_song_once_per_round(tmp_path):
    songs = [(f"s{i}", n, {"kind": "effect"}) for i, n in enumerate("abcd")]
    svc, g = setup(tmp_path, songs, [("pl", [s[0] for s in songs], "shuffle")], ev())
    svc.rotation.rng = random.Random(7)
    for _ in range(8):
        g.do(g.b.goal, "home")
    got = names(svc)
    assert sorted(got[:4]) == list("abcd") and sorted(got[4:]) == list("abcd")
    assert got != list("abcdabcd")                      # not the cycle order
    assert got[3] != got[4]                             # a new round never starts with the last song of the old one


# ---- combo: lead-in sound, then the song ----------------------------------------------------------------------------
def test_combo_after_starts_the_song_when_the_lead_in_ended_plus_the_gap(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead", combo="after", gap_ms=500))
    g.do(g.b.goal, "home")
    assert names(svc) == ["a"]                          # only the lead-in at first
    g.time(1900)
    assert names(svc) == ["a"]
    g.time(300)                                         # the lead-in ended at 2.0 s
    assert names(svc) == ["a"]                          # the gap (0.5 s) has not passed yet
    g.time(400)                                         # 2.0 s + 0.5 s = 2.5 s
    assert names(svc) == ["a", "b"]
    assert svc.mixer.snapshot()["music"]["name"] == "song"


def test_combo_after_with_no_gap_starts_the_song_at_once(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead", combo="after", gap_ms=0))
    g.do(g.b.goal, "home")
    g.time(2100)
    assert names(svc) == ["a", "b"]


def test_combo_together_starts_the_song_with_the_lead_in_and_ducks_it(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead", combo="together", gap_ms=0))
    g.do(g.b.goal, "home")
    assert names(svc) == ["a", "b"]                     # the lead-in first, the song in the same moment
    lead = next(v for v in svc.mixer.voices if v.layer == "effects")
    assert lead.track.music_bed == "duck"               # the song is ducked while the lead-in plays (a "pause" tile too)
    g.time(500)
    assert svc.mixer._duck < 1.0
    g.time(2500)                                        # the lead-in is over: the song comes back to full level
    assert svc.mixer._duck == pytest.approx(1.0, abs=0.01)


def test_combo_together_with_a_gap_delays_the_song(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead", combo="together", gap_ms=800))
    g.do(g.b.goal, "home")
    assert names(svc) == ["a"]
    g.time(700)
    assert names(svc) == ["a"]
    g.time(200)
    assert names(svc) == ["a", "b"]


def test_no_lead_in_plays_the_song_alone_and_a_lead_without_sound_is_skipped(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev())
    g.do(g.b.goal, "home")
    assert names(svc) == ["b"]
    svc2, g2 = setup(tmp_path / "x", [("lead", None, {"kind": "effect"}), SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead"))
    g2.do(g2.b.goal, "home")
    assert names(svc2) == ["b"]


def test_a_stopped_lead_in_never_starts_the_song(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead", combo="after"))
    g.do(g.b.goal, "home")
    svc.stop("effects")
    g.time(4000)
    assert names(svc) == ["a"]


def test_combo_does_not_repeat_the_lead_in_for_every_song_of_background_music(tmp_path):
    songs = [("s1", "b", {"kind": "song"}), ("s2", "c", {"kind": "song"})]
    svc, g = setup(tmp_path, [LEAD, *songs], [("pb", ["s1", "s2"], "cycle")],
                   {"stoppage": {"playlist_id": "pb", "auto": True, "lead_id": "lead", "combo": "after", "gap_ms": 0}})
    svc.stoppage_delay_s = 0
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)
    g.time(2100)
    assert names(svc) == ["a", "b"]
    g.time(10_100)                                      # the first song ended: the next follows without the lead-in
    assert names(svc) == ["a", "b", "c"]


# ---- the hard rules still hold --------------------------------------------------------------------------------------
def test_music_stopp_blocks_the_combo_song_after_and_together(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead", combo="after", gap_ms=300))
    g.do(g.b.goal, "home")
    svc.lock_music()
    g.time(4000)
    assert names(svc) == ["a"]                          # the song never starts
    svc.unlock_music(resume=False)
    g.time(2000)
    assert names(svc) == ["a"]                          # and unlocking does not start it either
    svc2, g2 = setup(tmp_path / "t", [LEAD, SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead", combo="together", gap_ms=800))
    g2.do(g2.b.goal, "home")
    svc2.lock_music()
    g2.time(2000)
    assert names(svc2) == ["a"]


def test_a_locked_board_plays_no_lead_in_at_all(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead"))
    svc.lock_music()
    g.do(g.b.goal, "home")
    g.time(3000)
    assert names(svc) == []


def test_timeout_blocks_stoppage_lead_in_and_song(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")],
                   {"stoppage": {"playlist_id": "pl", "auto": True, "lead_id": "lead", "combo": "after", "gap_ms": 0}})
    svc.stoppage_delay_s = 0
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.call_timeout, "home")                      # the timeout holds the stoppage music back
    g.time(4000)
    assert names(svc) == []


def test_a_timeout_that_starts_while_the_stoppage_lead_in_plays_drops_the_song(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")],
                   {"stoppage": {"playlist_id": "pl", "auto": True, "lead_id": "lead", "combo": "after", "gap_ms": 0}})
    svc.stoppage_delay_s = 0
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)
    assert names(svc) == ["a"]
    g.do(g.b.call_timeout, "home")
    g.time(4000)
    assert names(svc) == ["a"]


def test_the_clock_starting_drops_a_waiting_faceoff_song(tmp_path):
    svc, g = setup(tmp_path, [LEAD, ("song", "b", {"kind": "song", "stop_at_faceoff": True})], [("pl", ["song"], "cycle")],
                   ev(lead_id="lead", combo="after", gap_ms=1000))
    g.do(g.b.goal, "home")
    g.time(2500)
    g.do(g.b.start_clock)
    g.time(3000)
    assert names(svc) == ["a"]


# ---- start offset ---------------------------------------------------------------------------------------------------
def test_start_offset_reaches_the_player_from_event_combo_and_manual_play(tmp_path):
    song = ("song", "b", {"kind": "song", "start_ms": 4000, "end_ms": 9000})
    svc, g = setup(tmp_path, [LEAD, song], [("pl", ["song"], "cycle")], ev(lead_id="lead", combo="together"))
    g.do(g.b.goal, "home")
    assert names(svc) == ["a", "b"]
    assert [(e[3], e[4]) for e in svc.fake_player.started()] == [(0, None), (4000, 9000)]
    svc.play_tile("song")
    assert svc.fake_player.started()[-1][3:5] == (4000, 9000)


def test_start_offset_is_used_by_the_playlist_player_too(tmp_path):
    song = ("song", "b", {"kind": "song", "start_ms": 2500})
    svc, _ = setup(tmp_path, [song], [("pl", ["song"], "cycle")], {})
    svc.player_play("pl")
    assert svc.fake_player.started()[-1][3] == 2500


def test_offsets_are_validated_against_the_length_of_the_sound(tmp_path):
    svc, _ = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], {})
    cur = svc.get_board()

    def put(**kw):
        b = json.loads(json.dumps(cur))
        b["tiles"][1].update(kw)
        return svc.put_board(b)

    assert put(start_ms=9999)["tiles"][1]["start_ms"] == 9999       # 0 .. length (the fake sounds are 10 s)
    for bad in (dict(start_ms=10_000), dict(start_ms=12_000), dict(start_ms=3000, end_ms=3000), dict(start_ms=3000, end_ms=2000),
                dict(end_ms=11_500)):
        with pytest.raises(SoundError) as e:
            put(**bad)
        assert e.value.code == "bad_offset" and e.value.status == 422, bad
    assert put(start_ms=0, end_ms=10_000)["tiles"][1]["end_ms"] == 10_000


def test_an_old_tile_with_an_offset_beyond_its_sound_does_not_block_other_edits(tmp_path):
    svc = make_service(tmp_path)
    old = board([tile("lead", svc.ids["a"], kind="effect"), tile("song", svc.ids["b"], kind="song", start_ms=50_000)],
                [("pl", ["song"], "cycle")], {})
    (tmp_path / "soundboard.json").write_text(json.dumps(old))
    from stadionuhr.config import Config
    from stadionuhr.sound.service import SoundService
    svc = SoundService(tmp_path, Config(tmp_path), player=svc.fake_player, run=svc.runner, clock=svc.fake_clock,
                       start_thread=False, library=svc.library)
    assert svc.get_board()["tiles"][1]["start_ms"] == 50_000        # loaded as it was (normalize stays lenient)
    b = json.loads(json.dumps(svc.get_board()))
    b["tiles"][0]["label"] = "renamed"
    assert svc.put_board(b)["tiles"][0]["label"] == "renamed"


# ---- schema, migration ----------------------------------------------------------------------------------------------
def test_an_old_board_loads_unchanged_with_the_new_fields_off(tmp_path):
    svc = make_service(tmp_path)
    old = {"format": "stadionuhr-soundboard", "v": 1, "updated_at": 5,
           "tiles": [{"id": "t1", "label": "x", "sound_id": svc.ids["a"], "kind": "effect"}],
           "playlists": [{"id": "pl", "name": "pl", "tile_ids": ["t1"], "mode": "shuffle"}],
           "events": {"goal_home": {"playlist_id": "pl", "auto": True}}}
    (tmp_path / "soundboard.json").write_text(json.dumps(old))
    from stadionuhr.config import Config
    from stadionuhr.sound.service import SoundService
    svc2 = SoundService(tmp_path, Config(tmp_path), player=svc.fake_player, run=svc.runner, clock=svc.fake_clock,
                        start_thread=False, library=svc.library)
    e = svc2.get_board()["events"]
    assert e["goal_home"] == {"playlist_id": "pl", "auto": True, "lead_id": None, "combo": "after", "gap_ms": 0}
    assert all(b["lead_id"] is None and b["gap_ms"] == 0 for b in e.values())
    assert svc2.get_board()["playlists"][0]["mode"] == "shuffle"
    assert default_board()["events"]["stoppage"]["lead_id"] is None


def test_event_schema_is_checked(tmp_path):
    base = board([tile("e", None, kind="effect"), tile("s", None, kind="song")], [("pl", ["s"], "cycle")], ev())
    ok = normalize_board({**base, "events": ev(lead_id="e", combo="together", gap_ms=5000)})
    assert ok["events"]["goal_home"]["gap_ms"] == 2000 and ok["events"]["goal_home"]["combo"] == "together"
    assert normalize_board({**base, "events": ev(gap_ms=-5)})["events"]["goal_home"]["gap_ms"] == 0
    for bad in (dict(lead_id="nope"), dict(lead_id="s"), dict(combo="sideways"), dict(gap_ms="x"), dict(lead_id=7)):
        with pytest.raises(SoundError):
            normalize_board({**base, "events": ev(**bad)})


def test_set_event_keeps_the_lead_in_settings(tmp_path):
    svc, _ = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead", combo="together", gap_ms=300))
    svc.set_event("goal_home", "pl", auto=False)
    assert svc.get_board()["events"]["goal_home"] == {"playlist_id": "pl", "auto": False, "lead_id": "lead", "combo": "together", "gap_ms": 300}
    svc.set_event("goal_home", "pl", lead_id=None, gap_ms=0)
    assert svc.get_board()["events"]["goal_home"]["lead_id"] is None


def test_deleting_a_tile_the_lead_in_uses_is_refused_by_the_schema_not_silently_kept(tmp_path):
    svc, _ = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead"))
    b = json.loads(json.dumps(svc.get_board()))
    b["tiles"] = [t for t in b["tiles"] if t["id"] != "lead"]
    with pytest.raises(SoundError):
        svc.put_board(b)


# ---- HTTP -----------------------------------------------------------------------------------------------------------
def test_api_event_set_with_lead_in_and_the_offset_error(tmp_path):
    from fastapi.testclient import TestClient

    from stadionuhr.engine import Engine
    from stadionuhr.server import create_app
    from stadionuhr.transport import MockTransport

    svc, _ = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev())
    c = TestClient(create_app(Engine(MockTransport(), Scoreboard()), "captures", sound=svc), client=("127.0.0.1", 5000))
    r = c.put("/api/sound/events/goal_home", json={"playlist_id": "pl", "lead_id": "lead", "combo": "together", "gap_ms": 400})
    assert r.status_code == 200 and r.json()["lead_id"] == "lead" and r.json()["gap_ms"] == 400
    r = c.put("/api/sound/events/goal_home", json={"playlist_id": "pl", "auto": False})
    assert r.json()["lead_id"] == "lead" and r.json()["auto"] is False             # not given: kept
    assert c.put("/api/sound/events/goal_home", json={"playlist_id": "pl", "lead_id": None}).json()["lead_id"] is None
    assert c.put("/api/sound/events/goal_home", json={"playlist_id": "pl", "gap_ms": 5000}).status_code == 422
    assert c.put("/api/sound/events/goal_home", json={"playlist_id": "pl", "combo": "x"}).status_code == 422
    assert c.put("/api/sound/events/goal_home", json={"playlist_id": "pl", "lead_id": "song"}).status_code == 422
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    b = c.get("/api/sound/board").json()
    b["tiles"][1]["start_ms"] = 20_000
    r = c.put("/api/sound/board", json=b)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_offset"


# ---- a pending combo counts as the running event song (lead-in playing, or the gap after it) -------------------------
def two_playlists_setup(tmp_path, events, lead_ms=5000):
    songs = [("b1", "b", {"kind": "song", "stop_at_faceoff": False}), ("c1", "c", {"kind": "song", "stop_at_faceoff": False}),
             ("d1", "d", {"kind": "song", "stop_at_faceoff": False})]
    return setup(tmp_path, [LEAD, *songs], [("pg", ["b1"], "cycle"), ("pb", ["c1"], "cycle"), ("pp", ["d1"], "cycle")],
                 events, lead_ms=lead_ms)


def test_stoppage_music_waits_for_a_goal_lead_in_and_plays_after_the_goal_song(tmp_path):
    svc, g = two_playlists_setup(tmp_path, {
        "goal_home": {"playlist_id": "pg", "auto": True, "lead_id": "lead", "combo": "after", "gap_ms": 0},
        "stoppage": {"playlist_id": "pb", "auto": True}})
    svc.stoppage_delay_s = 3
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.goal, "home")
    g.do(g.b.stop_clock)
    g.time(3500)                                        # the stoppage delay (3 s) passed inside the 5 s lead-in
    assert names(svc) == ["a"]
    g.time(2000)                                        # the lead-in ended: the goal song, not the stoppage music
    assert names(svc) == ["a", "b"]
    g.time(10_500)                                      # the goal song ended: the stoppage music follows
    assert names(svc) == ["a", "b", "c"]


def test_intermission_waits_for_the_period_end_lead_in_and_plays_after_the_period_end_song(tmp_path):
    svc, g = two_playlists_setup(tmp_path, {
        "period_end": {"playlist_id": "pg", "auto": True, "lead_id": "lead", "combo": "after", "gap_ms": 0},
        "intermission": {"playlist_id": "pb", "auto": True}})
    g.do(g.b.start_clock)
    g.do(g.b.end_period)
    assert names(svc) == ["a"]                          # only the period-end lead-in
    g.time(5500)
    assert names(svc) == ["a", "b"]
    g.time(10_500)
    assert names(svc) == ["a", "b", "c"]


def test_a_penalty_song_during_the_goal_lead_in_queues_behind_the_goal_song(tmp_path):
    svc, g = two_playlists_setup(tmp_path, {
        "goal_home": {"playlist_id": "pg", "auto": True, "lead_id": "lead", "combo": "after", "gap_ms": 0},
        "penalty_home": {"playlist_id": "pp", "auto": True}})
    g.do(g.b.goal, "home")
    g.time(1000)
    g.do(g.b.add_penalty, "home", 2, 7)
    assert names(svc) == ["a"]                          # not started, the goal combo goes on
    g.time(4500)
    assert names(svc) == ["a", "b"]
    g.time(10_500)
    assert names(svc) == ["a", "b", "d"]


def test_a_queued_second_goal_combo_is_not_killed_by_waiting_stoppage_music(tmp_path):
    svc, g = two_playlists_setup(tmp_path, {
        "goal_home": {"playlist_id": "pg", "auto": True, "lead_id": "lead", "combo": "after", "gap_ms": 0},
        "stoppage": {"playlist_id": "pb", "auto": True}}, lead_ms=2000)
    svc.stoppage_delay_s = 0
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.goal, "home")                              # goal 1: lead-in, then its song
    g.time(2500)
    assert names(svc) == ["a", "b"]
    g.do(g.b.stop_clock)                                # stoppage music waits behind the song
    g.do(g.b.goal, "home")                              # goal 2 queues
    assert names(svc) == ["a", "b"]
    g.time(9600)                                        # goal 1 song ended at 12 s: goal 2 lead-in, then its song
    assert names(svc) == ["a", "b", "a"]
    g.time(2500)
    assert names(svc) == ["a", "b", "a", "b"]
    g.time(10_500)                                      # only then the stoppage music
    assert names(svc) == ["a", "b", "a", "b", "c"]


def test_operator_music_during_a_lead_in_clears_the_combo_and_the_tick_stays_clean(tmp_path, caplog):
    svc, g = setup(tmp_path, [LEAD, SONG, ("op", "c", {"kind": "song"})], [("pl", ["song"], "cycle")],
                   ev(lead_id="lead", combo="after", gap_ms=0))
    g.do(g.b.goal, "home")
    g.time(500)
    svc.play_tile("op")                                 # the lead-in (bed pause) holds the operator's song paused
    with caplog.at_level("ERROR"):
        g.time(2500)
    assert "sound tick failed" not in caplog.text       # the strict fake: no command to an unknown voice
    assert names(svc) == ["a", "c"]
    assert svc.mixer.snapshot()["music"]["name"] == "op"


def test_operator_player_play_during_a_lead_in_clears_the_combo(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG, ("t1", "c", {"kind": "song"})], [("pl", ["song"], "cycle"), ("pp", ["t1"], "cycle")],
                   ev(lead_id="lead", combo="after", gap_ms=0))
    g.do(g.b.goal, "home")
    g.time(500)
    svc.player_play("pp")
    g.time(3000)
    assert names(svc) == ["a", "c"]
    assert svc.mixer.snapshot()["music"]["name"] == "t1"


def test_two_same_team_goals_inside_one_lead_in_do_not_start_the_first_song_early(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], {
        "goal_home": {"playlist_id": "pl", "auto": True, "lead_id": "lead", "combo": "after", "gap_ms": 0},
        "goal_guest": {"playlist_id": "pl", "auto": True, "lead_id": "lead", "combo": "after", "gap_ms": 0}}, lead_ms=2000)
    g.do(g.b.goal, "home")
    g.time(500)
    g.do(g.b.goal, "guest")                             # cuts the home combo
    g.time(500)
    g.do(g.b.goal, "home")                              # cuts the guest combo; the first home lead-in still sounds
    assert names(svc) == ["a", "a", "a"]
    g.time(1100)                                        # t=2.1 s: the FIRST home lead-in ended, the combo is the third's
    assert names(svc) == ["a", "a", "a"]
    g.time(1000)                                        # t=3.1 s: the third lead-in (started at 1.0 s) ended
    assert names(svc) == ["a", "a", "a", "b"]


# ---- a lead-in tile that stops being an effect, or goes away with a playlist operation, is cleared (with a notice) ----
def test_changing_a_lead_in_tile_to_a_song_clears_the_reference_with_a_notice(tmp_path):
    svc, _ = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], ev(lead_id="lead"))
    b = json.loads(json.dumps(svc.get_board()))
    next(t for t in b["tiles"] if t["id"] == "lead")["kind"] = "song"
    svc.put_board(b)                                    # no 422
    assert svc.get_board()["events"]["goal_home"]["lead_id"] is None
    assert [(n["code"], n["event"]) for n in svc.notices()] == [("lead_binding_cleared", "goal_home")]


def test_a_playlist_operation_that_removes_the_lead_in_tile_clears_the_reference(tmp_path):
    from stadionuhr.sound.board import origin_of
    svc, _ = setup(tmp_path, [("lead", "a", {"kind": "effect", "origin": origin_of("pl")}), SONG],
                   [("pl", ["lead", "song"], "cycle")], ev(lead_id="lead", playlist_id="pl"))
    assert svc.get_board()["events"]["goal_home"]["lead_id"] == "lead"
    svc.update_playlist("pl", tile_ids=["song"])        # drops the playlist's own tile "lead"
    assert svc.get_board()["events"]["goal_home"]["lead_id"] is None
    assert [(n["code"], n["event"]) for n in svc.notices()] == [("lead_binding_cleared", "goal_home")]


def test_stoppage_music_that_waited_behind_a_lead_in_is_dropped_when_the_clock_restarts(tmp_path):
    svc, g = two_playlists_setup(tmp_path, {
        "goal_home": {"playlist_id": "pg", "auto": True, "lead_id": "lead", "combo": "after", "gap_ms": 0},
        "stoppage": {"playlist_id": "pb", "auto": True}})
    svc.stoppage_delay_s = 3
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.goal, "home")
    g.do(g.b.stop_clock)
    g.time(3500)                                        # the stoppage music is due and waits (as background music)
    g.do(g.b.start_clock)                               # the faceoff: the stoppage is over
    g.time(5000)
    assert names(svc) == ["a"]                          # the game clock has priority (issue #324): no goal song follows
    g.time(12_000)
    assert names(svc) == ["a"]                          # and no stoppage music


def test_operator_next_during_a_lead_in_clears_the_combo(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG, ("t1", "c", {"kind": "song"})], [("pl", ["song"], "cycle"), ("pp", ["t1"], "cycle")],
                   ev(lead_id="lead", combo="after", gap_ms=0))
    svc.player_play("pp")
    g.do(g.b.goal, "home")
    g.time(500)
    svc.player_skip(1)                                  # the operator moves on: the goal song must not replace it
    g.time(3000)
    assert svc.mixer.snapshot()["music"]["name"] == "t1"
    assert svc._combo is None


def test_a_newer_combo_counts_as_running_over_an_older_song_under_its_lead_in(tmp_path):
    svc, g = setup(tmp_path, [LEAD, SONG], [("pl", ["song"], "cycle")], {
        "goal_home": {"playlist_id": "pl", "auto": True},
        "goal_guest": {"playlist_id": "pl", "auto": True, "lead_id": "lead", "combo": "after", "gap_ms": 0}}, lead_ms=5000)
    g.do(g.b.goal, "home")                              # home song plays
    g.time(500)
    g.do(g.b.goal, "guest")                             # guest combo cuts it; the home song still fades under the lead-in
    assert svc._running_event() == "goal_guest"


# ---- stoppage delay 0 (issue #169: the owner's settings file sets verzoegerung_s 0 for Unterbrechung) -----------------
def stoppage_game(tmp_path):
    songs = [("goal", "b", {"kind": "song", "stop_at_faceoff": False, "start_ms": 500}),
             ("stop", "c", {"kind": "song", "stop_at_faceoff": True, "start_ms": 1500})]
    svc, g = setup(tmp_path, songs, [("pg", ["goal"], "cycle"), ("pb", ["stop"], "cycle")],
                   {"goal_home": {"playlist_id": "pg", "auto": True}, "stoppage": {"playlist_id": "pb", "auto": True}})
    svc.set_settings(None, None, 0)
    assert svc.stoppage_delay_s == 0
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    return svc, g


def test_with_delay_0_the_clock_stop_starts_the_stoppage_song_at_its_start_point_at_once(tmp_path):
    svc, g = stoppage_game(tmp_path)
    g.do(g.b.stop_clock)
    assert names(svc) == ["c"]
    assert svc.fake_player.started()[-1][3] == 1500                 # from its start point, no waiting time


def test_a_goal_a_few_seconds_into_the_stoppage_replaces_it_and_the_stoppage_music_follows(tmp_path):
    svc, g = stoppage_game(tmp_path)
    g.do(g.b.stop_clock)
    g.time(3000)
    assert names(svc) == ["c"]
    g.do(g.b.goal, "home")                                           # the clock is still stopped
    assert names(svc) == ["c", "b"]
    assert svc.fake_player.started()[-1][3] == 500                   # the goal song at its own start point
    g.time(10_000)                                                   # the goal song ends (10 s file, started at 0.5 s)
    g.time(1000)
    assert names(svc) == ["c", "b", "c"]                             # the clock is still stopped: the stoppage music follows
    assert svc.fake_player.started()[-1][3] == 1500


def test_the_stoppage_music_does_not_follow_the_goal_song_when_the_clock_runs_again(tmp_path):
    svc, g = stoppage_game(tmp_path)
    g.do(g.b.stop_clock)
    g.time(2000)
    g.do(g.b.goal, "home")
    g.do(g.b.start_clock)
    g.time(12_000)
    assert names(svc) == ["c", "b"]
