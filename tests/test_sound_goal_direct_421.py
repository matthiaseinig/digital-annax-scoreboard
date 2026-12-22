"""Issue #421 AC2: the goal event (and so the goal music, when a song is bound to it) starts with the very snapshot the tap on
"+" produces: the clock running, the clock stopped, a goal and then the whistle, the whistle and then a goal. Without a
bound sound nothing plays and nothing fails."""
from sound_fakes import board, make_service, tile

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


def setup(tmp_path, bind_goal=True):
    svc = make_service(tmp_path)
    ids = svc.ids
    tiles = [tile("goal", ids["a"], kind="song", stop_at_faceoff=False), tile("bg", ids["c"], kind="song", loop=True)]
    events = {"stoppage": {"playlist_id": "pb", "auto": True}}
    if bind_goal:
        events["goal_home"] = {"playlist_id": "pg", "auto": True}
    svc.put_board(board(tiles, [("pg", ["goal"], "cycle"), ("pb", ["bg"], "cycle")], events))
    g = Game(svc)
    g.b.clock.set_elapsed(120)
    g.feed()
    return svc, g


def music(svc):
    return [v.origin for v in svc.mixer.voices if v.layer == "music" and v.fade is None and not v.held]


def test_AC2_goal_with_the_clock_running_plays_the_goal_song_in_the_same_snapshot(tmp_path):
    svc, g = setup(tmp_path)
    g.do(g.b.start_clock)
    assert music(svc) == []
    g.do(g.b.goal, "home")
    assert music(svc) == ["event:goal_home"]


def test_AC2_goal_with_the_clock_stopped_plays_the_goal_song_in_the_same_snapshot(tmp_path):
    svc, g = setup(tmp_path)
    g.do(g.b.goal, "home")
    assert music(svc) == ["event:goal_home"]


def test_AC2_goal_then_whistle_goal_song_first_and_the_stoppage_music_waits_behind_it(tmp_path):
    svc, g = setup(tmp_path)
    g.do(g.b.start_clock)
    g.do(g.b.goal, "home")
    assert music(svc) == ["event:goal_home"]
    g.do(g.b.stop_clock)
    g.time(3100)
    assert music(svc) == ["event:goal_home"], "the goal song is not cut by the stoppage music"


def test_AC2_whistle_then_goal_goal_song_starts_at_once_over_the_stoppage_music(tmp_path):
    svc, g = setup(tmp_path)
    g.do(g.b.start_clock)
    g.do(g.b.stop_clock)
    g.time(3100)
    assert music(svc) == ["event:stoppage"]
    g.do(g.b.goal, "home")
    assert music(svc) == ["event:goal_home"], "the stoppage music fades out, the goal song sounds"


def test_AC2_goal_without_a_bound_sound_plays_nothing_and_reports_no_error(tmp_path):
    svc, g = setup(tmp_path, bind_goal=False)
    g.do(g.b.goal, "home")
    assert music(svc) == []
    assert svc.snapshot()["error"] is None and svc._auto_err is None
