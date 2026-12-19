"""Event rules on real Scoreboard snapshots: auto events, faceoff fade, stoppage, intermission, MUSIK STOPP lock."""
import pytest
from sound_fakes import board, make_service, tile

from stadionuhr.sound.errors import SoundError
from stadionuhr.sound.events import EventDetector
from stadionuhr.state import Scoreboard


class Game:
    """A real Scoreboard; every change is fed to the service as the engine would publish it."""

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


def setup(tmp_path, tiles, playlists, events):
    svc = make_service(tmp_path)
    ids = svc.ids
    ts = [tile(t[0], ids.get(t[1]), **(t[2] if len(t) > 2 else {})) for t in tiles]
    svc.put_board(board(ts, playlists, {k: {"playlist_id": v[0], "auto": v[1]} for k, v in events.items()}))
    return svc, Game(svc)


def started_tiles(svc):
    by_file = {svc.library.path(sid).name: n for n, sid in svc.ids.items()}
    return [by_file[e[2]] for e in svc.fake_player.started()]


def test_first_snapshot_plays_nothing_and_a_goal_plays_the_next_tile(tmp_path):
    svc, g = setup(tmp_path, [("g1", "a", {"kind": "effect"}), ("g2", "b", {"kind": "effect"})], [("pl", ["g1", "g2"], "cycle")],
                   {"goal_home": ("pl", True)})
    assert started_tiles(svc) == []
    g.do(g.b.goal, "home")
    g.do(g.b.goal, "home")
    g.do(g.b.goal, "home")
    assert started_tiles(svc) == ["a", "b", "a"]


def test_home_and_guest_have_their_own_playlists(tmp_path):
    svc, g = setup(tmp_path, [("h", "a", {"kind": "effect"}), ("v", "b", {"kind": "effect"})],
                   [("ph", ["h"], "cycle"), ("pg", ["v"], "cycle")],
                   {"goal_home": ("ph", True), "goal_guest": ("pg", True)})
    g.do(g.b.goal, "guest")
    g.do(g.b.goal, "home")
    assert started_tiles(svc) == ["b", "a"]


def test_auto_off_plays_nothing_but_manual_play_event_does(tmp_path):
    svc, g = setup(tmp_path, [("g1", "a", {"kind": "effect"})], [("pl", ["g1"], "cycle")], {"goal_home": ("pl", False)})
    g.do(g.b.goal, "home")
    assert started_tiles(svc) == []
    svc.play_event("goal_home")
    assert started_tiles(svc) == ["a"]


def test_defaults_without_playlists_play_nothing_and_do_not_break(tmp_path):
    svc, g = setup(tmp_path, [], [], {})
    g.do(g.b.goal, "home")
    g.do(g.b.call_timeout, "home")
    g.b.timeout.cancel()                      # the timeout hold would answer "timeout" (tests/test_sound_timeout.py)
    g.b.timeout_team = None
    g.feed()
    assert started_tiles(svc) == []
    with pytest.raises(SoundError) as ei:
        svc.play_event("goal_home")
    assert ei.value.code == "nothing_to_play"
    with pytest.raises(SoundError) as ei:
        svc.play_event("goal_moon")
    assert ei.value.code == "bad_event"


@pytest.mark.parametrize("action,event", [
    (lambda b: b.add_penalty("home", 2, 7), "penalty_home"),
    (lambda b: b.add_penalty("guest", 2, 9), "penalty_guest"),
    (lambda b: b.call_timeout("home"), "timeout_home"),
    (lambda b: b.call_timeout("guest"), "timeout_guest"),
])
def test_penalty_and_timeout_events(tmp_path, action, event):
    svc, g = setup(tmp_path, [("t", "a", {"kind": "effect"})], [("pl", ["t"], "cycle")], {event: ("pl", True)})
    g.do(action, g.b)
    assert started_tiles(svc) == ["a"]


def test_period_start_only_for_the_first_start_of_a_period(tmp_path):
    svc, g = setup(tmp_path, [("ps", "a", {"kind": "effect"})], [("pl", ["ps"], "cycle")], {"period_start": ("pl", True)})
    g.do(g.b.start_clock)
    assert started_tiles(svc) == ["a"]
    g.do(g.b.stop_clock)
    g.b.clock.set_elapsed(300)
    g.feed()
    g.do(g.b.start_clock)
    assert started_tiles(svc) == ["a"]


def test_period_end_intermission_and_game_end(tmp_path):
    svc, g = setup(tmp_path, [("pe", "a", {"kind": "effect"}), ("im", "b", {"loop": True}), ("ge", "c", {"kind": "effect"})],
                   [("p1", ["pe"], "cycle"), ("p2", ["im"], "cycle"), ("p3", ["ge"], "cycle")],
                   {"period_end": ("p1", True), "intermission": ("p2", True), "game_end": ("p3", True)})
    g.do(g.b.start_clock)
    g.do(g.b.end_period)
    assert started_tiles(svc) == ["a", "b"]
    g.do(g.b.start_clock)         # next period
    g.b.period = g.b.periods
    g.feed()                      # the engine publishes the period change (set_period) on its own
    g.do(g.b.goal, "guest")       # decided (a tie waits for overtime, a shootout or "Spiel beenden", issue #349)
    g.do(g.b.end_period)          # the last period: final
    assert started_tiles(svc)[-2:] == ["a", "c"]


def test_game_end_by_the_operator_without_period_end(tmp_path):
    svc, g = setup(tmp_path, [("pe", "a", {"kind": "effect"}), ("ge", "c", {"kind": "effect"})],
                   [("p1", ["pe"], "cycle"), ("p3", ["ge"], "cycle")], {"period_end": ("p1", True), "game_end": ("p3", True)})
    g.do(g.b.end_game)
    assert started_tiles(svc) == ["c"]


def test_clock_start_ends_faceoff_tiles_and_stoppage_music_at_once_but_not_others(tmp_path):
    """#392 (owner 2026-12-19): in a period the faceoff ends every music abruptly, the tile's own fade out is ignored;
    effects play on."""
    svc, g = setup(tmp_path, [("song", "a", {"stop_at_faceoff": True, "fade_out_ms": 600}),
                              ("keep", "b", {"kind": "effect", "music_bed": "none", "stop_at_faceoff": False}),
                              ("bg", "c", {"stop_at_faceoff": False, "loop": True})],
                   [("ps", ["song"], "cycle"), ("pb", ["bg"], "cycle")], {"goal_home": ("ps", True), "stoppage": ("pb", True)})
    g.b.clock.set_elapsed(120)
    g.feed()                                    # the engine publishes the corrected clock (200 ms at most)
    g.do(g.b.goal, "home")                      # song (stop_at_faceoff)
    svc.play_tile("keep")
    g.do(g.b.start_clock)
    g.time(100)                                 # one worker tick: the song is gone, not fading
    assert {v.track.tile_id for v in svc.mixer.voices} == {"keep"}
    # stoppage music: a clock stop starts it, the next faceoff ends it at once although the tile does not ask for it
    g.do(g.b.stop_clock)
    g.time(3100)                                # default stoppage delay is 3 s
    assert started_tiles(svc)[-1] == "c"
    g.do(g.b.start_clock)
    g.time(100)
    assert {v.track.tile_id for v in svc.mixer.voices} == {"keep"}


def test_stoppage_is_off_by_default_and_only_inside_a_period(tmp_path):
    svc, g = setup(tmp_path, [("bg", "c")], [("pb", ["bg"], "cycle")], {"stoppage": ("pb", False)})
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)
    assert started_tiles(svc) == []
    svc2, g2 = setup(tmp_path / "x", [("bg", "c")], [("pb", ["bg"], "cycle")], {"stoppage": ("pb", True)})
    g2.do(g2.b.start_clock)       # elapsed 0: a period start, a stop right away is not a stoppage worth music
    g2.do(g2.b.stop_clock)
    assert started_tiles(svc2) == []
    g2.b.clock.set_elapsed(120)
    g2.do(g2.b.start_clock)
    g2.do(g2.b.stop_clock)
    g2.time(3100)
    assert started_tiles(svc2) == ["c"]


def test_no_stoppage_music_during_a_timeout(tmp_path):
    svc, g = setup(tmp_path, [("bg", "c")], [("pb", ["bg"], "cycle")], {"stoppage": ("pb", True)})
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.call_timeout, "home")
    assert started_tiles(svc) == []


def test_intermission_music_follows_the_situation_and_fades_at_its_end(tmp_path):
    svc, g = setup(tmp_path, [("m1", "a"), ("m2", "b")], [("pm", ["m1", "m2"], "cycle")], {"intermission": ("pm", True)})
    svc.fake_player.durations[svc.library.path(svc.ids["a"]).as_posix()] = 1000
    g.do(g.b.start_clock)
    g.do(g.b.end_period)
    assert started_tiles(svc) == ["a"]
    g.time(1200)                                   # the first tile ends by itself: the next one follows
    assert started_tiles(svc) == ["a", "b"]
    g.do(g.b.start_clock)                          # intermission over, next period begins: #392 the faceoff ends the music at once
    g.time(100)
    assert svc.mixer.voices == []
    g.time(5000)
    assert started_tiles(svc) == ["a", "b"]        # nothing follows any more


# ---- MUSIK STOPP -----------------------------------------------------------------------------------------------------
def test_lock_stops_everything_within_half_a_second_and_refuses_all_music(tmp_path):
    svc, g = setup(tmp_path, [("song", "a"), ("fx", "b", {"kind": "effect"})], [("pl", ["fx"], "cycle")], {"goal_home": ("pl", True)})
    svc.play_tile("song")
    svc.play_tile("fx")
    t0 = svc.fake_clock()
    svc.lock_music()
    while any(v.layer == "effects" or not v.paused for v in svc.mixer.voices):     # the song is held: silent and paused
        g.time(50)
        assert svc.fake_clock() - t0 <= 0.5
    assert svc.snapshot()["locked"] is True and svc.snapshot()["music"]["playing"] is False
    assert [v for v in svc.mixer.voices if v.layer == "music"][0].last_vol == 0.0
    with pytest.raises(SoundError) as ei:
        svc.play_tile("song")
    assert ei.value.code == "locked" and ei.value.status == 423
    with pytest.raises(SoundError):
        svc.play_event("goal_home")
    with pytest.raises(SoundError):
        svc.test_tone()
    g.do(g.b.goal, "home")                         # automatic events too
    assert [v.track.tile_id for v in svc.mixer.voices] == ["song"] and svc.mixer.voices[0].held


def test_lock_survives_clock_start_and_stoppage_until_unlocked_but_never_a_restart(tmp_path):
    """Issue #372: a restart never takes a saved lock over (the in-process service; the server's is tests/test_sound_pause_only_372.py)."""
    svc, g = setup(tmp_path, [("bg", "c")], [("pb", ["bg"], "cycle")], {"stoppage": ("pb", True), "intermission": ("pb", True)})
    svc.lock_music()
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)
    g.do(g.b.end_period)
    assert svc.snapshot()["locked"] and svc.mixer.voices == []
    from stadionuhr.config import Config
    from stadionuhr.sound.service import SoundService
    svc2 = SoundService(tmp_path, Config(tmp_path), player=svc.fake_player, run=svc.runner, clock=svc.fake_clock,
                        start_thread=False, library=svc.library)
    assert svc2.snapshot()["locked"] is False
    svc2.play_tile("bg")
    assert svc2.snapshot()["music"]["playing"]
    assert SoundService(tmp_path, Config(tmp_path), player=svc.fake_player, start_thread=False, library=svc.library).locked is False


def test_unlock_does_not_start_anything_by_itself(tmp_path):
    svc, g = setup(tmp_path, [("bg", "c")], [("pb", ["bg"], "cycle")], {"stoppage": ("pb", True)})
    svc.lock_music()
    svc.unlock_music()
    assert svc.fake_player.started() == []


# ---- play, stop, errors ------------------------------------------------------------------------------------------------------
def test_manual_play_errors_and_stop_layers(tmp_path):
    svc, g = setup(tmp_path, [("song", "a"), ("fx", "b", {"kind": "effect", "music_bed": "none"}), ("empty", None)], [], {})
    with pytest.raises(SoundError) as ei:
        svc.play_tile("ghost")
    assert ei.value.status == 404
    with pytest.raises(SoundError) as ei:
        svc.play_tile("empty")
    assert ei.value.code == "no_sound"
    svc.play_tile("song")
    svc.play_tile("fx")
    assert svc.stop("effects")["stopped"] == 1
    g.time(700)
    assert [v.layer for v in svc.mixer.voices] == ["music"]
    svc.stop("music")
    g.time(2000)
    assert svc.mixer.voices == []


def test_tiles_without_a_sound_are_skipped_in_a_playlist(tmp_path):
    svc, g = setup(tmp_path, [("none", None, {"kind": "effect"}), ("ok", "a", {"kind": "effect"})], [("pl", ["none", "ok"], "cycle")],
                   {"goal_home": ("pl", True)})
    g.do(g.b.goal, "home")
    assert started_tiles(svc) == ["a"]


def test_unavailable_player_and_failing_player(tmp_path):
    svc = make_service(tmp_path, ok=False)
    svc.put_board(board([tile("t", svc.ids["a"])]))
    assert svc.snapshot()["available"] is False
    with pytest.raises(SoundError) as ei:
        svc.play_tile("t")
    assert ei.value.status == 503
    svc2 = make_service(tmp_path / "b")
    svc2.put_board(board([tile("t", svc2.ids["a"])]))
    svc2.fake_player.fail_start = True
    with pytest.raises(SoundError) as ei:
        svc2.play_tile("t")
    assert ei.value.code == "player_failed" and svc2.snapshot()["error"] == "player_failed"
    svc2.fake_player.fail_start = False
    svc2.play_tile("t")
    assert svc2.snapshot()["error"] is None


def test_volume_is_clamped_applied_and_persisted(tmp_path):
    svc, g = setup(tmp_path, [("song", "a")], [], {})
    svc.play_tile("song")
    svc.set_volume(master=0.5, music=0.5)
    g.time(100)
    assert svc.fake_player.voices["v1"]["vol"] == pytest.approx(0.25)
    assert svc.snapshot()["volume"] == {"master": 0.5, "music": 0.5}
    svc.set_volume(master=5)
    assert svc.mixer.master == 1.0
    from stadionuhr.config import Config
    from stadionuhr.sound.service import SoundService
    assert SoundService(tmp_path, Config(tmp_path), player=svc.fake_player, start_thread=False, library=svc.library).mixer.master == 1.0


def test_test_tone_and_output_device(tmp_path):
    svc = make_service(tmp_path)
    svc.set_settings(output_device="pipewire/alsa_output.usb-X", duck_level=0.1)
    svc.test_tone()
    e = svc.fake_player.started()[0]
    assert e[2] == "tone:440" and e[6] == "pipewire/alsa_output.usb-X"
    assert svc.settings()["duck_level"] == 0.1
    svc.runner.expect(["pactl", "list", "short", "sinks"], out="1\talsa_output.usb-X\tPipeWire\ts16le\tIDLE\n")
    assert svc.devices() == [{"name": "alsa_output.usb-X", "device": "pipewire/alsa_output.usb-X"}]
    svc.runner.done()


def test_detector_ignores_decreases_and_undo(tmp_path):
    d = EventDetector()
    b = Scoreboard(preset="DEB_SENIOR")
    d.feed(b.snapshot())
    b.goal("home")
    assert d.feed(b.snapshot()) == ["goal_home"]
    b.goal("home", -1)
    assert d.feed(b.snapshot()) == []


def test_worker_thread_runs_while_voices_exist_and_ends_by_itself(tmp_path, monkeypatch):
    import threading
    import time as _t
    from stadionuhr.config import Config
    from stadionuhr.sound.library import Library
    from stadionuhr.sound.service import SoundService
    from sound_fakes import FakeClock, FakePlayer, StrictRunner
    import io
    from sound_fakes import wav_bytes

    class Wall(FakeClock):
        def __call__(self):
            return _t.monotonic()

    import stadionuhr.sound.service as service_mod
    monkeypatch.setattr(service_mod, "WORKER_IDLE_S", 0.3)
    lib = Library(tmp_path / "sounds", disk_free=lambda p: 10**10, probe=lambda p, e: 10_000)
    sid = lib.add_stream("a.wav", io.BytesIO(wav_bytes()))["id"]
    clock = Wall()
    svc = SoundService(tmp_path, Config(tmp_path), player=FakePlayer(clock), run=StrictRunner(), clock=clock, library=lib)
    svc.put_board(board([tile("song", sid)]))
    svc.play_tile("song")
    th = svc._worker
    assert th is not None and th.is_alive()
    svc.lock_music()
    th.join(3)
    assert not th.is_alive() and [v.held for v in svc.mixer.voices] == [True]     # a held song needs no ticks
    svc.unlock_music()                                                            # the next action starts a new one
    assert svc._worker is not None and svc._worker.is_alive()
    svc.close()
    assert svc.player.voices == {}
    assert [t.name for t in threading.enumerate() if t.name.startswith("sound-")] == []


def test_stoppage_music_waits_for_the_delay_and_a_quick_restart_stays_silent(tmp_path):
    svc, g = setup(tmp_path, [("bg", "c")], [("pb", ["bg"], "cycle")], {"stoppage": ("pb", True)})
    assert svc.stoppage_delay_s == 3.0
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)
    g.time(2500)
    assert started_tiles(svc) == []
    g.do(g.b.start_clock)                       # whistle, quick restart: nothing ever played
    g.time(5000)
    assert started_tiles(svc) == []
    g.do(g.b.stop_clock)
    g.time(2900)
    assert started_tiles(svc) == []
    g.time(300)
    assert started_tiles(svc) == ["c"]


def test_stoppage_delay_zero_plays_at_once_and_is_stored_clamped(tmp_path):
    svc, g = setup(tmp_path, [("bg", "c")], [("pb", ["bg"], "cycle")], {"stoppage": ("pb", True)})
    assert svc.set_settings(stoppage_delay_s=0)["stoppage_delay_s"] == 0.0
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)
    assert started_tiles(svc) == ["c"]
    assert svc.set_settings(stoppage_delay_s=99)["stoppage_delay_s"] == 30.0
    assert svc.set_settings(stoppage_delay_s=-5)["stoppage_delay_s"] == 0.0
    from stadionuhr.config import Config
    from stadionuhr.sound.service import SoundService
    svc.set_settings(stoppage_delay_s=7.5)
    assert SoundService(tmp_path, Config(tmp_path), player=svc.fake_player, start_thread=False, library=svc.library).stoppage_delay_s == 7.5


def test_pending_stoppage_music_is_dropped_by_lock_and_by_leaving_the_period(tmp_path):
    svc, g = setup(tmp_path, [("bg", "c")], [("pb", ["bg"], "cycle")], {"stoppage": ("pb", True)})
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)
    svc.lock_music()
    g.time(4000)
    assert started_tiles(svc) == []
    svc.unlock_music()
    assert started_tiles(svc) == ["c"]         # MUSIK START in the stoppage: its music at once (owner 2026-12-12, #339)
    g.time(4000)
    assert started_tiles(svc) == ["c"]         # the dropped stoppage timer does not start it a second time
    svc.lock_music()
    g.do(g.b.start_clock)
    svc.unlock_music()
    g.time(4000)
    assert started_tiles(svc) == ["c"]         # the clock runs: MUSIK START starts nothing


# ---- MUSIK STOPP pauses the music, MUSIK START goes on --------------------------------------------------------------------
def test_lock_pauses_music_keeping_track_and_position_and_unlock_resumes_with_a_fade_in(tmp_path):
    svc, g = setup(tmp_path, [("song", "a"), ("fx", "b", {"kind": "effect", "music_bed": "none"})], [], {})
    svc.play_tile("song")
    svc.play_tile("fx")
    g.time(2000)
    svc.lock_music()
    g.time(600)
    m = svc.snapshot()["music"]
    assert m["playing"] is False and m["paused"] is True and m["held"] is True and m["tile_id"] == "song"
    assert 2000 <= m["pos_ms"] <= 2500 and svc.snapshot()["effects"] == []        # position kept, effects gone
    pos = m["pos_ms"]
    g.time(3000)
    assert svc.snapshot()["music"]["pos_ms"] == pos                                 # really paused
    r = svc.unlock_music()
    assert r == {"ok": True, "locked": False, "resumed": True}
    g.time(100)
    voice = svc.mixer.voices[0]
    assert not voice.paused and 0.0 < voice.last_vol < 0.2                           # fading in from silence
    g.time(1100)
    assert voice.last_vol == pytest.approx(0.8)                                      # master 0.8 x music 1.0
    s = svc.snapshot()["music"]
    assert s["playing"] is True and s["held"] is False and s["pos_ms"] > pos


def test_unlock_without_music_just_unlocks_and_resume_false_drops_the_held_song(tmp_path):
    svc, g = setup(tmp_path, [("song", "a")], [], {})
    svc.lock_music()
    assert svc.unlock_music() == {"ok": True, "locked": False, "resumed": False}
    svc.play_tile("song")
    svc.lock_music()
    g.time(500)
    assert svc.unlock_music(resume=False)["resumed"] is False
    assert svc.mixer.voices == [] and svc.fake_player.voices == {}


def test_held_song_is_not_replayed_by_effect_beds_and_a_new_song_after_unlock_replaces_it(tmp_path):
    svc, g = setup(tmp_path, [("song", "a"), ("fx", "b", {"kind": "effect", "music_bed": "pause"})], [], {})
    svc.play_tile("song")
    svc.lock_music()
    g.time(500)
    held = svc.mixer.voices[0]
    assert held.paused
    svc.unlock_music(resume=False)
    svc.play_tile("song")
    svc.play_tile("fx")
    g.time(300)
    svc.lock_music()
    g.time(500)
    assert all(v.paused for v in svc.mixer.voices if v.layer == "music")


# ---- jumps of the game state (restore, reset, preset) are not game events -------------------------------------------
def horn_setup(tmp_path):
    fx = {"kind": "effect", "music_bed": "none"}
    return setup(tmp_path, [("gh", "a", fx), ("gg", "b", fx), ("ph", "c", fx), ("pg", "d", fx)],
                 [("p1", ["gh"], "cycle"), ("p2", ["gg"], "cycle"), ("p3", ["ph"], "cycle"), ("p4", ["pg"], "cycle")],
                 {"goal_home": ("p1", True), "goal_guest": ("p2", True), "penalty_home": ("p3", True),
                  "penalty_guest": ("p4", True), "period_end": ("p1", True), "intermission": ("p2", True)})


def saved_game(**kw):
    other = Scoreboard(preset="DEB_SENIOR")
    other.clock.set_elapsed(kw.get("elapsed", 734))
    for _ in range(kw.get("home", 3)):
        other.goal("home")
    for _ in range(kw.get("guest", 1)):
        other.goal("guest")
    for _ in range(kw.get("pens", 1)):
        other.add_penalty("guest", 2, 12)
    if kw.get("intermission"):
        other.end_period()
    return other.export_state()


@pytest.mark.parametrize("kw", [{}, {"home": 1, "guest": 0, "pens": 0}, {"home": 0, "guest": 0, "pens": 2},
                                {"home": 1, "guest": 0, "pens": 0, "elapsed": 0, "intermission": True},
                                {"home": 2, "guest": 0, "pens": 0, "elapsed": 0}])
def test_restoring_the_autosave_plays_no_goal_or_penalty_sound(tmp_path, kw):
    svc, g = horn_setup(tmp_path)
    g.do(g.b.import_state, saved_game(**kw))         # POST /api/game/restore
    assert started_tiles(svc) == []
    g.do(g.b.goal, "home")                           # the next real goal plays again
    assert started_tiles(svc) == ["a"]


def test_reset_and_preset_change_play_nothing_and_later_events_still_play(tmp_path):
    svc, g = horn_setup(tmp_path)
    g.do(g.b.goal, "guest")
    g.do(g.b.reset)
    g.do(g.b.import_state, saved_game())
    g.do(g.b.import_state, saved_game(home=0, guest=2, pens=0))
    g.do(g.b.apply_preset, "DEB_U9_A")
    assert started_tiles(svc) == ["b"]
    g.do(g.b.add_penalty, "home", 2, 4)
    assert started_tiles(svc) == ["b", "c"]


# ---- a penalty sound only for a newly added penalty ------------------------------------------------------------------
@pytest.mark.parametrize("ran", [True, False])
def test_undo_release_does_not_play_the_penalty_sound_again(tmp_path, ran):
    svc, g = horn_setup(tmp_path)
    g.do(g.b.add_penalty, "guest", 2, 12)
    assert started_tiles(svc) == ["d"]
    if ran:
        g.do(g.b.edit_penalty, "guest", 0, adjust=-30)     # the penalty has run for 30 s
    g.do(g.b.goal, "home")                                  # power-play goal releases it
    assert g.b.last_release is not None
    g.do(g.b.undo_release)                                  # the operator takes the release back
    assert started_tiles(svc) == ["d", "a"]


def test_queued_penalties_play_once_when_added_and_never_when_they_move_up(tmp_path):
    svc, g = horn_setup(tmp_path)
    for n in (4, 5, 6):
        g.do(g.b.add_penalty, "home", 2, n)                 # two slots and one in the queue
    assert started_tiles(svc) == ["c", "c", "c"]
    g.do(g.b.clear_penalty, "home", 0)                      # the queued one moves up into the slot
    g.do(g.b.add_penalty, "home", 2, 7, double=True)        # 2+2 is one penalty
    g.do(g.b.add_penalty, "home", 10, 8)                    # misconduct
    assert started_tiles(svc) == ["c"] * 5


# ---- auto events: one failure does not cost the others ---------------------------------------------------------------
def test_a_failing_auto_event_does_not_lose_the_other_events_of_the_snapshot(tmp_path, caplog):
    svc, g = horn_setup(tmp_path)
    calls = {"n": 0}
    real = svc.fake_player.start

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            from stadionuhr.sound.player import PlayerError
            raise PlayerError("boom")
        return real(*a, **kw)

    svc.fake_player.start = flaky
    g.b.goal("home")
    g.b.add_penalty("guest", 2, 9)
    g.feed()                                                # one snapshot: goal_home (fails), penalty_guest
    assert started_tiles(svc) == ["d"]
    assert svc.snapshot()["error"] is None                  # the later success cleared the error


def test_no_auto_event_without_a_player(tmp_path):
    svc, g = horn_setup(tmp_path)
    svc.fake_player.ok = False
    svc._avail = (-1e9, False)
    g.do(g.b.goal, "home")
    g.do(g.b.add_penalty, "guest", 2, 9)
    assert svc.fake_player.log == []


# ---- event songs are not cut by later songs --------------------------------------------------------------------------
def song_setup(tmp_path):
    return setup(tmp_path, [("gh", "a"), ("gg", "b"), ("bg", "c", {"loop": True}), ("ge", "d")],
                 [("p1", ["gh"], "cycle"), ("p2", ["gg"], "cycle"), ("p3", ["bg"], "cycle"), ("p4", ["ge"], "cycle")],
                 {"goal_home": ("p1", True), "goal_guest": ("p2", True), "stoppage": ("p3", True),
                  "intermission": ("p3", True), "game_end": ("p4", True), "period_end": ("p4", True)})


def music(svc):
    return [(v.track.tile_id, v.fade is not None) for v in svc.mixer.voices if v.layer == "music"]


def test_stoppage_music_waits_for_the_goal_song_and_starts_when_it_ends(tmp_path):
    svc, g = song_setup(tmp_path)
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)                     # whistle
    g.do(g.b.goal, "home")                   # goal song (10 s)
    g.time(3500)                             # the stoppage delay is over: background music must not cut the goal song
    assert started_tiles(svc) == ["a"] and music(svc) == [("gh", False)]
    g.time(7000)                             # the goal song ends: now the stoppage music
    assert started_tiles(svc) == ["a", "c"]


def test_stoppage_music_is_skipped_when_the_clock_started_before_the_goal_song_ended(tmp_path):
    svc, g = song_setup(tmp_path)
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)
    g.do(g.b.goal, "home")
    g.time(4000)
    g.do(g.b.start_clock)                    # faceoff while the goal song still plays
    g.time(8000)
    assert started_tiles(svc) == ["a"]


def test_intermission_music_follows_the_period_end_song(tmp_path):
    svc, g = song_setup(tmp_path)
    g.do(g.b.start_clock)
    g.do(g.b.end_period)                     # period_end song, then intermission music
    assert started_tiles(svc) == ["d"]
    g.time(10_500)
    assert started_tiles(svc) == ["d", "c"]


def test_game_end_song_queues_behind_the_goal_song_but_a_goal_of_the_other_team_cuts_it(tmp_path):
    svc, g = song_setup(tmp_path)
    g.do(g.b.goal, "home")
    g.do(g.b.end_game)                       # e.g. right after the sudden-death goal
    assert started_tiles(svc) == ["a"] and music(svc) == [("gh", False)]
    g.time(10_500)
    assert started_tiles(svc) == ["a", "d"]
    svc2, g2 = song_setup(tmp_path / "x")
    g2.do(g2.b.goal, "home")
    g2.do(g2.b.goal, "home")                 # a second goal of the same team queues as well
    assert started_tiles(svc2) == ["a"]
    g2.do(g2.b.goal, "guest")                # the other team: cuts at once
    assert started_tiles(svc2) == ["a", "b"] and ("gg", False) in music(svc2) and ("gh", True) in music(svc2)


def test_manual_stop_and_lock_drop_queued_songs(tmp_path):
    svc, g = song_setup(tmp_path)
    g.do(g.b.goal, "home")
    g.do(g.b.end_game)
    svc.stop("all")
    g.time(11_000)
    assert started_tiles(svc) == ["a"]
    g2svc, g2 = song_setup(tmp_path / "y")
    g2.do(g2.b.goal, "home")
    g2.do(g2.b.end_game)
    g2svc.lock_music()
    g2svc.unlock_music(resume=False)
    g2.time(11_000)
    assert started_tiles(g2svc) == ["a"]


# ---- Vorhören über den Pi --------------------------------------------------------------------------------------------
def test_preview_plays_the_tile_segment_quietly_on_the_effects_layer_and_is_refused_while_the_clock_runs(tmp_path):
    svc, g = setup(tmp_path, [("song", "a", {"start_ms": 1000, "end_ms": 4000, "gain": 0.8}), ("bg", "b")], [], {})
    svc.play_tile("bg")
    r = svc.preview_tile("song")
    assert r == {"ok": True, "tile_id": "song"}
    start = svc.fake_player.started()[-1]
    assert start[3:5] == (1000, 4000)
    pv = [v for v in svc.mixer.voices if v.origin == "preview"]
    assert len(pv) == 1 and pv[0].layer == "effects" and pv[0].track.music_bed == "none"
    assert svc.fake_player.voices[pv[0].id]["vol"] == pytest.approx(0.8 * 0.8 * 0.5)    # gain x master x preview level
    assert music(svc) == [("bg", False)]                                                 # the music goes on
    svc.stop_preview()
    g.time(400)
    assert [v.origin for v in svc.mixer.voices] == ["manual"]
    g.do(g.b.start_clock)
    with pytest.raises(SoundError) as ei:
        svc.preview_tile("song")
    assert ei.value.code == "clock_running" and ei.value.status == 409
    g.do(g.b.stop_clock)
    svc.preview_tile("song")
    g.do(g.b.start_clock)                                                                # faceoff ends a preview
    g.time(400)
    assert not [v for v in svc.mixer.voices if v.origin == "preview"]
    g.do(g.b.stop_clock)
    svc.lock_music()
    with pytest.raises(SoundError) as ei:
        svc.preview_tile("song")
    assert ei.value.code == "locked"


def test_manual_intermission_mid_period_is_no_period_end_but_a_period_end_is():
    b = Scoreboard(preset="DEB_SENIOR")
    b.clock.set_elapsed(300)
    d = EventDetector()
    d.feed(b.snapshot())
    b.start_intermission(60)
    out = d.feed(b.snapshot())
    assert "period_end" not in out and "intermission_start" in out
    b.start_clock()
    assert "period_start" not in d.feed(b.snapshot())
    b.end_period()
    assert "period_end" in d.feed(b.snapshot())


def test_an_aborted_game_plays_no_game_end_sound(tmp_path):
    svc, g = setup(tmp_path, [("pe", "a", {"kind": "effect"}), ("ge", "c", {"kind": "effect"})],
                   [("p1", ["pe"], "cycle"), ("p3", ["ge"], "cycle")], {"period_end": ("p1", True), "game_end": ("p3", True)})
    g.do(g.b.start_clock)
    g.do(g.b.abort_game)
    assert g.b.final_reason == "aborted"
    assert started_tiles(svc) == []
