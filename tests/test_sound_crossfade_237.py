"""Manual next/previous crossfade (#237): the new song comes in over the length the old one goes out; a double press is safe."""
import random

import pytest
from sound_fakes import make_service

from stadionuhr.sound.mixer import DEFAULT_SWITCH_FADE_MS


@pytest.fixture
def svc(tmp_path):
    s = make_service(tmp_path)
    s.set_disco([s.ids["a"], s.ids["b"], s.ids["c"]])
    return s


def vols(svc):
    return {vid: v["vol"] for vid, v in svc.fake_player.voices.items()}


def steady(svc):
    return svc.mixer.master * svc.mixer.music_volume


def step(svc, ms):
    svc.fake_player.advance(ms)
    svc.tick()


def alive(svc):
    return [v.id for v in svc.mixer.voices if v.layer == "music"]


def fade_ms(svc):
    return svc.mixer.voices[0].track.fade_out_ms or DEFAULT_SWITCH_FADE_MS


def test_next_fades_the_old_song_out_and_the_new_one_in_over_the_same_length(svc):
    svc.disco_play()
    step(svc, 500)
    ms = fade_ms(svc)
    svc.disco_next()
    old, new = svc.mixer.voices[0], svc.mixer.voices[1]
    assert svc.fake_player.voices[new.id]["vol"] == 0.0                 # not abrupt: it starts silent
    step(svc, ms // 2)
    v = vols(svc)
    assert 0.4 <= v[old.id] / steady(svc) <= 0.6 and 0.4 <= v[new.id] / steady(svc) <= 0.6         # halfway: both at half
    step(svc, ms // 2 + 100)
    assert alive(svc) == [new.id] and vols(svc)[new.id] == steady(svc)


def test_previous_crossfades_too(svc):
    svc.disco_play()
    svc.disco_next()
    step(svc, 3000)
    svc.player_skip(-1)
    old, new = svc.mixer.voices[0], svc.mixer.voices[1]
    assert svc.fake_player.voices[new.id]["vol"] == 0.0
    step(svc, fade_ms(svc) + 100)
    assert alive(svc) == [new.id] and vols(svc)[new.id] == steady(svc)


def test_first_start_and_natural_end_are_not_crossfaded(svc):
    svc.disco_play()
    assert vols(svc)["v1"] == steady(svc)
    step(svc, 10_000)                                                    # the song ends by itself: the next starts plain
    assert alive(svc) == ["v2"] and vols(svc)["v2"] == steady(svc)


def test_next_while_paused_starts_plain(svc):
    svc.disco_play()
    svc.disco_pause()
    svc.disco_next()
    assert vols(svc)[svc.mixer.voices[-1].id] == steady(svc)


def sounding(svc):
    return [k for k, v in svc.fake_player.voices.items() if not v["ended"] and v["vol"] > 0]


def test_double_press_never_leaves_more_than_two_songs_sounding(svc):
    svc.disco_play()
    step(svc, 500)
    svc.disco_next()
    assert len(sounding(svc)) <= 2
    step(svc, 100)
    svc.disco_next()                                                     # second press in the middle of the first crossfade
    assert len(sounding(svc)) <= 2
    assert len([v for v in svc.mixer.voices if v.fade is None]) == 1     # only the newest is not on its way out
    step(svc, 3000)
    assert len(alive(svc)) == 1
    assert vols(svc)[alive(svc)[0]] == steady(svc)
    assert svc.snapshot()["music"]["playing"] is True


def test_double_press_ends_the_song_that_was_fading_out_at_once(svc):
    svc.disco_play()
    step(svc, 500)
    svc.disco_next()
    step(svc, 200)
    first_old = svc.mixer.voices[0]
    svc.disco_next()
    assert first_old not in svc.mixer.voices and first_old.id not in svc.fake_player.voices


def test_a_skipped_song_that_was_fading_in_only_gets_quieter(svc):
    svc.disco_play()
    step(svc, 500)
    svc.disco_next()
    step(svc, 300)                                                       # the second song is part way in
    second = svc.mixer.voices[-1]
    before = vols(svc)[second.id]
    assert 0 < before < steady(svc)
    svc.disco_next()
    last = vols(svc)[second.id]
    assert last <= before + 1e-9
    for _ in range(40):
        step(svc, 25)
        if second.id not in svc.fake_player.voices:
            break
        now = vols(svc)[second.id]
        assert now <= last + 1e-9
        last = now


@pytest.mark.parametrize("seed", range(8))
def test_random_fast_presses_never_pile_up_and_never_get_louder(svc, seed):
    rng = random.Random(seed)
    svc.disco_play()
    step(svc, 500)
    fading = {}                                                          # voice id -> its gain at the last look
    for _ in range(120):
        svc.player_skip(rng.choice([1, -1]))
        assert len(sounding(svc)) <= 2
        step(svc, rng.randint(0, 50))
        assert len(sounding(svc)) <= 2
        for v in svc.mixer.voices:
            if v.fade is not None and v.id in svc.fake_player.voices:
                g = vols(svc)[v.id]
                assert g <= fading.get(v.id, 1.0) + 1e-9, f"{v.id} got louder"
                fading[v.id] = g
    step(svc, 5000)
    assert len(alive(svc)) == 1 and vols(svc)[alive(svc)[0]] == steady(svc)
    svc.stop("all")
    for _ in range(40):
        step(svc, 50)
    assert not sounding(svc) and not svc.mixer.voices
