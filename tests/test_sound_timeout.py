"""Owner rule: during a timeout the music stops (short fade) and nothing starts by itself; the timeout jingle is the one
announcement that plays. The hold follows the snapshot, ends with the timeout (cancel included) and never resumes anything.
It shares MUSIK STOPP's lock sequence counter, so a Play that began before the timeout starts no voice."""
import pytest
from sound_fakes import board, make_service, tile

from stadionuhr.sound.errors import SoundError
from stadionuhr.state import Scoreboard


class Game:
    def __init__(self, svc, preset="DEB_SENIOR"):
        self.svc, self.b = svc, Scoreboard(preset=preset)
        self.feed()

    def feed(self):
        self.svc.on_state(self.b.snapshot())

    def do(self, fn, *a, **kw):
        fn(*a, **kw)
        self.feed()

    def cancel(self):                    # POST /api/timeout/cancel
        self.b.timeout.cancel()
        self.b.timeout_team = None
        self.feed()

    def mid_period(self, seconds=300.0):  # the game is under way (the first faceoff is past)
        self.b.clock.set_elapsed(seconds)
        self.feed()

    def time(self, ms, step=50):
        for _ in range(ms // step):
            self.svc.fake_player.advance(step)
            self.svc.tick()


def setup(tmp_path, events=None, jingle="effect", preset="DEB_SENIOR"):
    svc = make_service(tmp_path)
    ids = svc.ids
    ts = [tile("j", ids["a"], kind=jingle), tile("bg", ids["b"]), tile("song", ids["c"]),
          tile("fx", ids["d"], kind="effect", music_bed="none")]
    ev = {"timeout_home": {"playlist_id": "pj", "auto": True}, "stoppage": {"playlist_id": "pb", "auto": True},
          "goal_home": {"playlist_id": "pg", "auto": True}}
    svc.put_board(board(ts, [("pj", ["j"], "cycle"), ("pb", ["bg"], "cycle"), ("pg", ["song"], "cycle")], events or ev))
    svc.set_disco([ids["b"], ids["c"]])
    return svc, Game(svc, preset)


def started(svc):
    by_file = {svc.library.path(sid).name: n for n, sid in svc.ids.items()}
    return [by_file[e[2]] for e in svc.fake_player.started()]


def music_voices(svc):
    return [v for v in svc.mixer.voices if v.layer == "music"]


def test_timeout_fades_the_player_music_out_and_blocks_play_until_it_ends(tmp_path):
    svc, g = setup(tmp_path)
    svc.player_play()
    assert svc.snapshot()["music"]["playing"]
    t0 = svc.fake_clock()
    g.do(g.b.call_timeout, "guest")                       # guest has no bound jingle: silence
    assert svc.snapshot()["timeout_hold"] is True
    g.time(500)
    assert svc.mixer.voices == [] and svc.fake_clock() - t0 <= 0.5
    assert svc.snapshot()["locked"] is False             # not MUSIK STOPP: nothing to unlock
    for call in (svc.player_play, lambda: svc.player_skip(1), svc.disco_next):
        with pytest.raises(SoundError) as e:
            call()
        assert e.value.code == "timeout" and e.value.status == 423
    with pytest.raises(SoundError) as e:
        svc.play_tile("song")
    assert e.value.code == "timeout"
    with pytest.raises(SoundError) as e:
        svc.play_event("goal_home")
    assert e.value.code == "timeout"
    assert svc.fake_player.playing() == {}


def test_no_automatic_music_during_the_timeout(tmp_path):
    svc, g = setup(tmp_path)
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    g.do(g.b.call_timeout, "guest")                       # stops the clock: clock_stop, but a timeout is no stoppage
    g.time(5000)
    assert started(svc) == []
    g.b.add_penalty("home", 2, 7)                          # an event song of another event
    g.do(g.b.goal, "home")
    g.time(5000)
    assert started(svc) == []


def test_the_timeout_jingle_plays_whether_effect_or_song_and_the_music_before_it_fades(tmp_path):
    for kind in ("effect", "song"):
        svc, g = setup(tmp_path / kind, jingle=kind)
        svc.player_play()
        g.do(g.b.call_timeout, "home")
        assert started(svc) == ["b", "a"]
        g.time(600)
        assert [v.origin for v in svc.mixer.voices] == ["event:timeout_home"]
        with pytest.raises(SoundError):                   # the jingle does not open the door for anything else
            svc.player_play()


def test_the_end_of_the_timeout_releases_without_resuming(tmp_path):
    svc, g = setup(tmp_path)
    svc.player_play()
    g.do(g.b.call_timeout, "guest")
    g.time(500)
    g.b.timeout_team = None
    g.b.timeout.cancel()
    g.feed()
    assert svc.snapshot()["timeout_hold"] is False
    g.time(5000)
    assert svc.mixer.voices == [] and len(started(svc)) == 1       # nothing resumed (before the first faceoff: no stoppage music, #339)
    svc.player_play()                                              # the operator restarts it
    assert svc.snapshot()["music"]["playing"] and len(started(svc)) == 2


def test_cancel_counts_as_the_end_and_a_clock_start_ends_it_too(tmp_path):
    svc, g = setup(tmp_path)
    g.do(g.b.call_timeout, "guest")
    assert svc._tmo
    g.cancel()
    assert not svc._tmo
    svc.player_play()
    assert svc.snapshot()["music"]["playing"]
    svc.stop()
    g.time(1000)
    g.b.timeouts_per_team = 2
    g.do(g.b.call_timeout, "guest")
    g.do(g.b.start_clock)                                          # the engine cancels the timeout on Start
    assert not svc._tmo


def test_a_play_that_began_before_the_timeout_starts_no_voice(tmp_path, monkeypatch):
    svc, g = setup(tmp_path)
    orig = svc.rotation.next_tile

    def timeout_then_pick(pl, *a, **k):
        g.do(g.b.call_timeout, "guest")                            # lands after the gate, before the start
        return orig(pl, *a, **k)
    monkeypatch.setattr(svc.rotation, "next_tile", timeout_then_pick)
    with pytest.raises(SoundError) as e:
        svc.player_play()
    assert e.value.code == "timeout" and e.value.status == 423
    assert svc.fake_player.started() == []


def test_a_timeout_landing_inside_the_players_start_call_stops_the_new_voice(tmp_path, monkeypatch):
    svc, g = setup(tmp_path)
    orig = svc.fake_player.start

    def timeout_then_start(*a, **k):
        g.do(g.b.call_timeout, "guest")
        orig(*a, **k)
    monkeypatch.setattr(svc.fake_player, "start", timeout_then_start)
    with pytest.raises(SoundError) as e:
        svc.player_play()
    assert e.value.code == "timeout"
    assert svc.fake_player.playing() == {} and svc.mixer.voices == []


def test_a_track_ending_by_itself_during_the_timeout_is_not_followed(tmp_path):
    svc, g = setup(tmp_path, jingle="song")
    svc.player_play()
    g.do(g.b.call_timeout, "home")
    g.time(15_000)                                                # the jingle ends by itself
    assert started(svc) == ["b", "a"] and svc.mixer.voices == []


def test_effects_still_work_in_a_timeout_and_musik_stopp_wins_over_the_hold(tmp_path):
    svc, g = setup(tmp_path)
    g.do(g.b.call_timeout, "guest")
    svc.play_tile("fx")                                           # the horn stays
    assert [v.layer for v in svc.mixer.voices] == ["effects"]
    svc.lock_music()
    with pytest.raises(SoundError) as e:
        svc.play_tile("song")
    assert e.value.code == "locked"


def test_external_goes_down_in_the_timeout_and_stays_down_until_the_clock_runs(tmp_path):
    svc, g = setup(tmp_path)
    assert svc._external_target() == (1.0, False)
    g.mid_period()
    g.do(g.b.call_timeout, "guest")
    svc.tick()
    assert svc._external_target() == (0.0, False)
    assert svc._bt_target() == 0.0 and svc.bt._lv_target == 0.0   # the phone's Bluetooth stream follows
    g.cancel()
    assert svc._external_target() == (0.0, False)                   # no auto return
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)
    assert svc._external_target() == (1.0, False)
    assert svc._bt_target() == pytest.approx(0.8) and svc.bt._lv_target == pytest.approx(0.8)   # master x music


def test_a_restart_in_the_middle_of_a_timeout_holds_again(tmp_path):
    _, g = setup(tmp_path)
    g.do(g.b.call_timeout, "guest")
    svc2 = make_service(tmp_path / "again")
    svc2.on_state(g.b.snapshot())                                  # first snapshot: nothing played, but the hold stands
    assert svc2._tmo
    with pytest.raises(SoundError):
        svc2.player_play()


def test_the_hold_is_off_without_timeouts_eisdisco_and_a_game_without_them(tmp_path):
    svc, g = setup(tmp_path, preset="DEB_U7")                      # no timeouts in this mode
    with pytest.raises(ValueError):
        g.b.call_timeout("home")
    svc.player_play()
    g.do(g.b.goal, "home")
    assert svc.snapshot()["timeout_hold"] is False
    assert svc.snapshot()["music"]["playing"]
    svc.on_state({"phase": "pregame", "clock": {}, "timeout": {"active": False}})   # a disco state has no timeout
    svc.player_skip(1)
    assert svc.snapshot()["music"]["playing"]


def test_a_timeout_that_came_and_went_inside_the_player_start_still_starts_no_voice(tmp_path, monkeypatch):
    """The lock sequence: like MUSIK STOPP then MUSIK START in the window, a timeout that began and ended cancels the start."""
    svc, g = setup(tmp_path)
    orig = svc.rotation.next_tile

    def flick(pl, *a, **k):
        g.do(g.b.call_timeout, "guest")
        g.cancel()
        return orig(pl, *a, **k)
    monkeypatch.setattr(svc.rotation, "next_tile", flick)
    with pytest.raises(SoundError) as e:
        svc.player_play()
    assert e.value.status == 423 and svc.fake_player.started() == []


# ---- review finding fixes ---------------------------------------------------------------------------------------

def test_musik_start_in_a_timeout_does_not_resume_a_song_musik_stopp_had_held(tmp_path):
    svc, g = setup(tmp_path)
    svc.player_play()
    svc.lock_music()
    g.time(500)
    assert [v.held for v in music_voices(svc)] == [True]
    g.do(g.b.call_timeout, "guest")
    g.time(500)
    assert music_voices(svc) == []                                # the held song is dropped at the timeout start
    svc.unlock_music()                                            # MUSIK START inside the timeout
    g.time(2000)
    assert music_voices(svc) == [] and svc.fake_player.playing() == {}
    g.cancel()
    g.time(5000)
    assert music_voices(svc) == [] and len(started(svc)) == 1     # nothing resumes after the timeout either


def test_musik_start_in_a_timeout_drops_a_song_held_after_the_timeout_began(tmp_path):
    svc, g = setup(tmp_path, jingle="song")
    svc.player_play()
    g.do(g.b.call_timeout, "home")                                # the song jingle is the only music voice
    g.time(600)
    svc.lock_music()                                              # holds the jingle
    svc.unlock_music()
    g.time(1500)
    assert [v.origin for v in music_voices(svc)] == ["event:timeout_home"]   # the announcement goes on, nothing else


def quiet_state(g, **over):
    s = g.b.snapshot()
    s.update(over)
    return s


def test_external_quiet_ends_when_a_pregame_state_or_eisdisco_follows(tmp_path):
    svc, g = setup(tmp_path)
    g.mid_period()
    g.do(g.b.call_timeout, "guest")
    g.cancel()
    assert svc._ext_quiet and svc._external_target() == (0.0, False)
    svc.on_state(quiet_state(g, phase="pregame"))                 # not a game phase
    assert not svc._ext_quiet and svc._external_target() == (1.0, False)


def test_external_quiet_does_not_stick_into_eisdisco_or_freier_lauf_after_the_final(tmp_path):
    for kind in ("disco", "free"):
        svc, g = setup(tmp_path / kind)
        g.mid_period()
        g.do(g.b.call_timeout, "guest")
        g.cancel()
        assert svc._ext_quiet
        g.b.phase = "final"
        g.feed()
        assert not svc._ext_quiet                                  # game end
        svc.on_state(quiet_state(g, phase="game", disco={"active": True, "kind": kind}))
        assert svc._external_target() == (1.0, False)
    svc, g = setup(tmp_path / "direct")                            # entering Eisdisco while the quiet stands
    g.do(g.b.call_timeout, "guest")
    g.cancel()
    svc.on_state(quiet_state(g, disco={"active": True, "kind": "free"}))
    assert not svc._ext_quiet


def test_external_quiet_ends_with_intermission_a_board_reset_and_a_jump(tmp_path):
    svc, g = setup(tmp_path)
    g.b.timeouts_per_team = 3
    g.do(g.b.call_timeout, "guest")
    g.cancel()
    g.do(g.b.reset)
    assert not svc._ext_quiet and svc._external_target() == (1.0, False)
    g.do(g.b.call_timeout, "guest")
    g.cancel()
    g.do(g.b.clock.set_elapsed, 300)                               # the clock set by hand
    assert not svc._ext_quiet
    g.do(g.b.call_timeout, "guest")
    g.cancel()
    svc.on_state(quiet_state(g, phase="intermission"))
    assert not svc._ext_quiet


def test_external_quiet_stays_while_nothing_changed(tmp_path):
    svc, g = setup(tmp_path)
    g.mid_period()
    g.do(g.b.call_timeout, "guest")
    g.cancel()
    g.feed()
    g.feed()
    assert svc._ext_quiet and svc._external_target() == (0.0, False)


def test_a_stale_queued_clock_start_does_not_clear_the_quiet_that_a_later_timeout_set(tmp_path):
    svc, g = setup(tmp_path)
    stale = g.b.snapshot()                                         # the clock_start of an earlier snapshot, still queued
    stale["clock"] = {**stale["clock"], "running": True}
    g.do(g.b.call_timeout, "guest")                                # the timeout arrives (reader thread) and sets the quiet
    assert svc._ext_quiet
    svc._feed(stale, ["clock_start"])                              # the worker gets the old event late
    assert svc._ext_quiet and svc._external_target() == (0.0, False)


def test_a_running_clock_in_a_later_snapshot_clears_the_quiet_on_arrival(tmp_path):
    svc, g = setup(tmp_path)
    g.mid_period()
    g.do(g.b.call_timeout, "guest")
    g.cancel()
    assert svc._ext_quiet
    g.do(g.b.start_clock)
    assert not svc._ext_quiet


def test_a_timeout_jingle_that_still_plays_fades_out_when_the_timeout_ends(tmp_path):
    for end in ("cancel", "clock"):
        svc, g = setup(tmp_path / end, jingle="song")
        g.do(g.b.call_timeout, "home")
        g.time(600)
        assert [v.origin for v in svc.mixer.voices] == ["event:timeout_home"]
        if end == "cancel":
            g.cancel()
        else:
            g.do(g.b.start_clock)
        g.time(600)
        assert svc.mixer.voices == [] and svc.fake_player.playing() == {}


def test_a_timeout_jingle_that_ended_by_itself_is_left_alone_and_effects_survive_the_end(tmp_path):
    svc, g = setup(tmp_path)
    g.do(g.b.call_timeout, "home")
    svc.play_tile("fx")
    g.cancel()
    g.time(100)
    assert [v.layer for v in svc.mixer.voices if v.origin == "manual"] == ["effects"]


def test_preview_through_the_pi_stays_allowed_in_a_timeout(tmp_path):
    svc, g = setup(tmp_path)
    g.do(g.b.call_timeout, "guest")
    assert svc.preview_tile("song")["ok"] is True
    assert [v.origin for v in svc.mixer.voices] == ["preview"]


def test_a_timeout_before_the_first_faceoff_does_not_silence_external_for_the_warm_up(tmp_path):
    """Period 1 at 0:00: a tested or slipped timeout mutes the external music only while it runs."""
    svc, g = setup(tmp_path)
    g.do(g.b.call_timeout, "guest")
    assert svc._external_target()[0] == 0.0          # muted during the timeout itself
    g.cancel()
    assert not svc._ext_quiet


def test_a_stored_spotify_section_in_the_sound_settings_is_ignored(tmp_path):
    """Settings written before the direct Spotify integration was removed still load; the section is not used."""
    import json

    from stadionuhr.config import Config
    (tmp_path / "config.json").write_text(json.dumps({"sound": {"volume": {"master": 0.5, "music": 0.5}, "locked": False,
                                                                 "spotify": {"enabled": True, "name": "StadionUhr", "sink": "x"}}}))
    cfg = Config(tmp_path)
    assert cfg.get("sound", {}).get("spotify", {}).get("enabled") is True      # still stored as read ...
    svc = make_service(tmp_path)
    assert svc.mixer.master == 0.5 and "spotify" not in svc.snapshot()          # ... but nothing reads it
    assert svc.external()["available"] == {"bluetooth": False}
