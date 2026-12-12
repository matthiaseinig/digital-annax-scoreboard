"""Issue #324: the game clock has priority over music. Starting the game clock in a period stops every music, however it was
started (auto event, Musik page player, search song, tile tap); while it runs, a manual music start is refused. Auto music
at the clock stop still works; intermission, warm-up and Eisdisco are not affected."""
import pytest
from sound_fakes import board, make_service, tile

from stadionuhr.sound.errors import SoundError
from stadionuhr.state import Scoreboard


class Game:
    def __init__(self, svc):
        self.svc, self.b = svc, Scoreboard(preset="DEB_SENIOR")
        self.feed()

    def feed(self, **extra):
        self.svc.on_state({**self.b.snapshot(), **extra})

    def do(self, fn, *a, **kw):
        fn(*a, **kw)
        self.feed()

    def time(self, ms, step=50):
        for _ in range(ms // step):
            self.svc.fake_player.advance(step)
            self.svc.tick()


def setup(tmp_path):
    svc = make_service(tmp_path)
    ids = svc.ids
    tiles = [tile("goal", ids["a"], kind="song", stop_at_faceoff=False), tile("bg", ids["c"], kind="song", loop=True),
             tile("op", ids["b"], kind="song", stop_at_faceoff=False), tile("horn", ids["d"], kind="effect", music_bed="none")]
    svc.put_board(board(tiles, [("pg", ["goal"], "cycle"), ("pb", ["bg"], "cycle"), ("po", ["op"], "cycle")],
                        {"goal_home": {"playlist_id": "pg", "auto": True}, "stoppage": {"playlist_id": "pb", "auto": True},
                         "goal_guest": {"playlist_id": "po", "auto": False}}))
    svc.set_disco([ids["b"]])
    g = Game(svc)
    g.b.clock.set_elapsed(120)
    g.feed()
    return svc, g


def music(svc):
    """Music voices that still sound (not fading out, not held)."""
    return [v.origin for v in svc.mixer.voices if v.layer == "music" and v.fade is None and not v.held]


def started(svc):
    return len(svc.fake_player.started())


MANUAL = {
    "musik_page": lambda svc: svc.player_play("eisdisco"),
    "musik_row": lambda svc: svc.player_play("po", tile_id="op"),
    "search_song": lambda svc: svc.player_play(sound_id=svc.ids["b"]),
    "tile_tap": lambda svc: svc.play_tile("op"),
    "manual_event": lambda svc: svc.play_event("goal_guest"),
}


@pytest.mark.parametrize("how", sorted(MANUAL))
def test_AC1_clock_start_stops_music_started_by_hand(tmp_path, how):
    svc, g = setup(tmp_path)
    MANUAL[how](svc)
    assert music(svc), "the manual music plays before the faceoff"
    g.do(g.b.start_clock)
    g.time(2000)
    assert [v for v in svc.mixer.voices if v.layer == "music"] == []


def test_AC1_clock_start_stops_an_auto_event_song_without_stop_at_faceoff(tmp_path):
    svc, g = setup(tmp_path)
    g.do(g.b.goal, "home")
    assert music(svc) == ["event:goal_home"]
    g.do(g.b.start_clock)
    g.time(2000)
    assert [v for v in svc.mixer.voices if v.layer == "music"] == []


def test_AC1_clock_start_after_the_musik_page_restarted_the_stoppage_music(tmp_path):
    """The live report: stoppage music ran, the operator started music on the Musik page, the faceoff left it on."""
    svc, g = setup(tmp_path)
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)
    g.time(3100)
    assert music(svc) == ["event:stoppage"]
    svc.player_play("eisdisco")
    assert music(svc) == ["player"]
    g.do(g.b.start_clock)
    g.time(2000)
    assert [v for v in svc.mixer.voices if v.layer == "music"] == []


@pytest.mark.parametrize("how", sorted(MANUAL))
def test_AC2_manual_music_is_refused_while_the_game_clock_runs(tmp_path, how):
    svc, g = setup(tmp_path)
    g.do(g.b.start_clock)
    n = started(svc)
    with pytest.raises(SoundError) as ei:
        MANUAL[how](svc)
    assert ei.value.code == "clock_running" and ei.value.status == 409
    assert started(svc) == n and music(svc) == []


def test_AC2_next_and_prev_are_refused_and_effects_still_play_while_the_clock_runs(tmp_path):
    svc, g = setup(tmp_path)
    g.do(g.b.start_clock)
    for step in (1, -1):
        with pytest.raises(SoundError) as ei:
            svc.player_skip(step, "eisdisco")
        assert ei.value.code == "clock_running"
    svc.play_tile("horn")                          # an effect (horn) is no music: it plays
    assert [v.track.tile_id for v in svc.mixer.voices] == ["horn"]


def test_AC3_stoppage_music_still_starts_at_the_clock_stop_after_manual_music(tmp_path):
    svc, g = setup(tmp_path)
    svc.player_play("eisdisco")
    g.do(g.b.start_clock)
    g.time(2000)
    g.do(g.b.stop_clock)
    g.time(3100)                                   # default stoppage delay 3 s
    assert music(svc) == ["event:stoppage"]
    svc.player_play("eisdisco")                    # clock stopped: the operator may play again
    assert music(svc) == ["player"]


def test_AC4_intermission_warm_up_and_eisdisco_are_not_affected(tmp_path):
    svc, g = setup(tmp_path)
    # intermission: the clock stands, music plays
    g.do(g.b.start_intermission, 900)
    svc.player_play("eisdisco")
    assert music(svc) == ["player"]
    svc.stop()
    g.time(1000)
    # warm-up countdown runs before the first faceoff: music plays and goes on
    svc2, g2 = setup(tmp_path / "w")
    g2.b.clock.set_elapsed(0)
    g2.feed()
    svc2.player_play("eisdisco")
    g2.do(g2.b.pregame_start)
    g2.time(1000)
    assert music(svc2) == ["player"]
    # Eisdisco / Freier Lauf with a running clock: the clock is no game clock, music plays
    svc3, g3 = setup(tmp_path / "d")
    g3.feed(disco={"active": True, "kind": "free"})
    svc3.player_play("eisdisco")
    g3.b.start_clock()
    g3.feed(disco={"active": True, "kind": "free"})
    g3.time(2000)
    assert music(svc3) == ["player"]
    svc3.player_skip(1)
    assert music(svc3) == ["player"]
