"""Mixer: two layers, fades, ducking and pausing by effects, MUSIK STOPP timing. Strict fake player, manual clock."""
import pytest
from sound_fakes import FakeClock, FakePlayer

from stadionuhr.sound.mixer import Mixer, Track
from stadionuhr.sound.player import PlayerError


@pytest.fixture
def env(tmp_path):
    clock = FakeClock()
    p = FakePlayer(clock)
    ended = []
    m = Mixer(p, clock, on_end=ended.append)
    m.master = 1.0
    files = {}
    for n in "abc":
        f = tmp_path / f"{n}.wav"
        f.write_bytes(b"x")
        files[n] = str(f)

    def song(n="a", **kw):
        return Track(n, n, files[n], **kw)

    def effect(n="b", **kw):
        return Track(n, n, files[n], kind="effect", **{"music_bed": "pause", **kw})

    def run(ms, step=50):
        for _ in range(ms // step):
            p.advance(step)
            m.tick()

    return m, p, song, effect, run, ended


def vol(p, vid):
    return p.voices[vid]["vol"]


def test_fade_in_ramps_the_volume(env):
    m, p, song, _, run, _ = env
    v = m.play(song(fade_in_ms=1000))
    assert vol(p, v.id) == 0.0
    run(500)
    assert 0.45 <= vol(p, v.id) <= 0.55
    run(600)
    assert vol(p, v.id) == 1.0


def test_start_end_loop_and_gain_reach_the_player(env):
    m, p, song, _, run, _ = env
    m.master, m.music_volume = 0.5, 0.5
    m.play(song(start_ms=2000, end_ms=6000, loop=True, gain=0.8))
    assert p.started()[0][3:6] == (2000, 6000, True)
    run(100)
    assert p.voices["v1"]["vol"] == pytest.approx(0.2)


def test_natural_fade_out_before_the_end(env):
    m, p, song, _, run, ended = env
    v = m.play(song(fade_out_ms=1000, end_ms=5000))
    run(4000)
    assert vol(p, v.id) == pytest.approx(1.0, abs=0.06)
    run(500)
    assert 0.4 <= vol(p, v.id) <= 0.6
    run(600)
    assert v not in m.voices and ended == [v] and not p.voices


def test_new_song_fades_the_last_out_effects_stay(env):
    m, p, song, effect, run, _ = env
    a = m.play(song("a", fade_out_ms=400))
    e = m.play(effect("b", music_bed="none"))
    b = m.play(song("c"))
    run(200)
    assert a in m.voices and 0.4 < vol(p, a.id) < 0.6
    run(300)
    assert a not in m.voices and b in m.voices and e in m.voices
    assert m.snapshot()["music"]["tile_id"] == "c"


def test_effect_with_bed_pause_pauses_and_resumes_the_music(env):
    m, p, song, effect, run, _ = env
    a = m.play(song("a"))
    run(100)
    pos = p.voices[a.id]["pos"]
    e = m.play(effect("b", music_bed="pause"))
    assert p.voices[a.id]["paused"] is True and m.snapshot()["music"]["paused"]
    run(200)
    assert p.voices[a.id]["pos"] == pos
    run(10_000)       # the effect ends
    assert e not in m.voices and p.voices[a.id]["paused"] is False


def test_effect_with_bed_duck_lowers_the_music_to_the_level_and_back(env):
    m, p, song, effect, run, _ = env
    m.duck_level = 0.25
    a = m.play(song("a"))
    m.play(effect("b", music_bed="duck", end_ms=3000))
    run(400)
    assert vol(p, a.id) == pytest.approx(0.25)
    assert p.voices[a.id]["paused"] is False
    run(3500)
    assert vol(p, a.id) == pytest.approx(1.0)


def test_bed_none_leaves_the_music_alone(env):
    m, p, song, effect, run, _ = env
    a = m.play(song("a"))
    m.play(effect("b", music_bed="none"))
    run(300)
    assert vol(p, a.id) == 1.0 and not p.voices[a.id]["paused"]


def test_stop_all_is_silent_within_half_a_second(env):
    m, p, song, effect, run, _ = env
    m.play(song("a"))
    m.play(effect("b", music_bed="none"))
    m.play(song("c", fade_out_ms=10_000))     # replaced, fading out slowly
    t0 = m.clock()
    m.stop_all(fade_ms=5000)                  # capped
    while m.voices:
        run(50)
        assert m.clock() - t0 <= 0.5, "voices still playing after 0.5 s"
    assert not p.voices


def test_stop_all_also_cuts_a_slow_fade_that_was_already_running(env):
    m, p, song, _, run, _ = env
    a = m.play(song("a", fade_out_ms=10_000))
    m.play(song("c"))                         # a starts a 10 s fade
    run(100)
    t0 = m.clock()
    m.stop_all()
    run(500)
    assert a not in m.voices and m.clock() - t0 <= 0.55


def test_paused_music_is_stopped_at_once(env):
    m, p, song, effect, run, _ = env
    a = m.play(song("a"))
    m.play(effect("b"))
    m.fade_out(a, 1000)
    assert a not in m.voices


def test_natural_end_calls_back_stops_the_voice_and_loops_do_not_end(env):
    m, p, song, _, run, ended = env
    v = m.play(song("a", end_ms=1000))
    l = m.play(song("c", end_ms=500, loop=True))   # replaces v (fades out)
    run(2000)
    assert l in m.voices and v not in m.voices
    assert ended == []        # v was faded out, not ended by itself


def test_player_failure_propagates_and_registers_nothing(env):
    m, p, song, _, _, _ = env
    p.fail_start = True
    with pytest.raises(PlayerError):
        m.play(song("a"))
    assert m.voices == []


def test_a_song_that_ends_by_itself_reports_it(env):
    m, p, song, _, run, ended = env
    v = m.play(song("a", end_ms=1000))
    run(1200)
    assert ended == [v] and m.voices == [] and not p.voices


def test_effects_are_capped_and_the_oldest_fades_out_quickly(env):
    m, p, song, effect, run, _ = env
    loop = m.play(effect("c", loop=True, music_bed="none"))           # a looping effect counts as well
    vs = [m.play(effect("b", music_bed="none")) for _ in range(4)]
    active = [v for v in m.voices if v.layer == "effects" and v.fade is None]
    assert len(active) == 4 and loop not in active and loop.fade is not None
    run(200)
    assert loop not in m.voices and loop.id not in p.voices and [v for v in m.voices if v.layer == "effects"] == vs
    m.max_effects = 2
    m.play(effect("a", music_bed="none"))
    run(200)
    assert len([v for v in m.voices if v.layer == "effects"]) == 2
