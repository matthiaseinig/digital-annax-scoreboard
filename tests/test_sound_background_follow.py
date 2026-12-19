"""Background music that waits behind an event song: operator music, player, timeout, MUSIK STOPP, faceoff (issue #169, review of PR 171)."""
import pytest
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


def names(svc):
    by_file = {svc.library.path(sid).name: n for n, sid in svc.ids.items()}
    return [by_file[e[2]] for e in svc.fake_player.started()]


def live_music(svc):
    return [v.origin for v in svc.mixer.voices if v.layer == "music" and v.fade is None]


def game(tmp_path, delay=0, extra_events=None):
    # b = goal song, c = stoppage song, d = penalty / guest goal / operator song
    songs = [tile("goal", None, kind="song", stop_at_faceoff=False), tile("stop", None, kind="song", stop_at_faceoff=True),
             tile("pen", None, kind="song", stop_at_faceoff=False), tile("op", None, kind="song")]
    svc = make_service(tmp_path)
    ids = svc.ids
    for t, s in zip(songs, "bcdd"):
        t["sound_id"] = ids[s]
    ev = {"goal_home": {"playlist_id": "pg", "auto": True}, "stoppage": {"playlist_id": "pb", "auto": True},
          "penalty_home": {"playlist_id": "pp", "auto": True}, "goal_guest": {"playlist_id": "pp", "auto": True},
          **(extra_events or {})}
    svc.put_board(board(songs, [("pg", ["goal"], "cycle"), ("pb", ["stop"], "cycle"), ("pp", ["pen"], "cycle")], ev))
    svc.stoppage_delay_s = delay
    g = Game(svc)
    g.b.clock.set_elapsed(120)
    g.do(g.b.start_clock)
    return svc, g


def stop_then_goal(svc, g, delay):
    g.do(g.b.stop_clock)
    g.time(delay * 1000 + 2000)
    assert names(svc) == ["c"]
    g.do(g.b.goal, "home")
    assert names(svc) == ["c", "b"]


@pytest.mark.parametrize("delay", [0, 3])
def test_P1_operator_song_during_goal_song_is_not_replaced_by_stoppage(tmp_path, delay):
    svc, g = game(tmp_path, delay)
    stop_then_goal(svc, g, delay)
    g.time(2000)
    svc.play_tile("op")                       # the operator picks a song by hand while the goal song plays
    g.time(1000)
    print(delay, names(svc), live_music(svc))
    assert names(svc) == ["c", "b", "d"], names(svc)
    assert live_music(svc) == ["manual"], live_music(svc)


def test_P2_timeout_during_goal_song_no_stoppage(tmp_path):
    svc, g = game(tmp_path)
    stop_then_goal(svc, g, 0)
    g.time(2000)
    g.do(g.b.call_timeout, "home")
    g.time(15_000)
    assert names(svc) == ["c", "b"], names(svc)


def test_P3_musik_stopp_then_start_during_goal_song_then_the_stoppage_music(tmp_path):
    """MUSIK START resumes the held goal song: the stoppage music follows its end, as after any goal song (#345 AC2)."""
    svc, g = game(tmp_path)
    stop_then_goal(svc, g, 0)
    g.time(2000)
    svc.lock_music()
    g.time(500)
    svc.unlock_music(resume=True)
    assert names(svc) == ["c", "b"], names(svc)         # the goal song plays on first
    g.time(15_000)
    assert names(svc) == ["c", "b", "c"], names(svc)


def test_P3b_musik_stopp_drop_during_goal_song_then_the_stoppage_music(tmp_path):
    """MUSIK START that drops the held goal song, in a stoppage: the stoppage music starts at once (owner 2026-12-12, #339)."""
    svc, g = game(tmp_path)
    stop_then_goal(svc, g, 0)
    svc.lock_music()
    svc.unlock_music(resume=False)
    g.time(5_000)
    assert names(svc) == ["c", "b", "c"], names(svc)


def test_P4_end_period_during_goal_song_no_stoppage(tmp_path):
    svc, g = game(tmp_path)
    stop_then_goal(svc, g, 0)
    g.do(g.b.end_period)
    g.time(15_000)
    assert "c" not in names(svc)[2:], names(svc)


def test_P4b_end_game_during_goal_song_no_stoppage(tmp_path):
    svc, g = game(tmp_path)
    stop_then_goal(svc, g, 0)
    g.do(g.b.end_game)
    g.time(15_000)
    assert "c" not in names(svc)[2:], names(svc)


def test_P5_faceoff_during_goal_song_no_stoppage(tmp_path):
    svc, g = game(tmp_path)
    stop_then_goal(svc, g, 0)
    g.do(g.b.start_clock)
    g.time(15_000)
    assert names(svc) == ["c", "b"], names(svc)


def test_P6_guest_goal_cuts_home_goal_then_stoppage_once(tmp_path):
    svc, g = game(tmp_path)
    stop_then_goal(svc, g, 0)
    g.time(2000)
    g.do(g.b.goal, "guest")
    assert names(svc) == ["c", "b", "d"]
    g.time(11_000)
    assert names(svc) == ["c", "b", "d", "c"], names(svc)
    assert live_music(svc) == ["event:stoppage"]
    g.time(3000)
    assert names(svc).count("c") == 2


def test_P7_penalty_during_stoppage_then_goal(tmp_path):
    svc, g = game(tmp_path)
    g.do(g.b.stop_clock)
    g.time(2000)
    g.do(g.b.add_penalty, "home", 2, 12)
    print("after penalty", names(svc), live_music(svc))
    g.time(11_000)
    print("after penalty song", names(svc), live_music(svc))
    assert names(svc)[-1] == "c" and live_music(svc) == ["event:stoppage"]


def test_P8_faceoff_then_stop_again_while_goal_song_still_plays(tmp_path):
    svc, g = game(tmp_path)
    stop_then_goal(svc, g, 0)
    g.do(g.b.start_clock)                     # the game clock has priority (issue #324): the goal song stops too
    g.time(1000)
    assert live_music(svc) == []
    g.do(g.b.stop_clock)
    g.time(2000)
    assert names(svc) == ["c", "b", "c"], names(svc)
    assert live_music(svc) == ["event:stoppage"]


def test_P9_manual_goal_event_in_intermission_resumes_intermission_only_while_on(tmp_path):
    svc, g = game(tmp_path, extra_events={"intermission": {"playlist_id": "pb", "auto": True}})
    g.b.clock.set_elapsed(g.b.clock.length - 1 if hasattr(g.b.clock, "length") else 1199)
    g.do(g.b.end_period)
    g.time(1000)
    print("intermission", names(svc), live_music(svc), g.b.snapshot().get("phase"))


def test_P1b_preexisting_delay_fires_during_goal_song_then_operator_taps(tmp_path):
    svc, g = game(tmp_path, 3)
    g.do(g.b.stop_clock)
    g.time(500)
    g.do(g.b.goal, "home")                     # goal before the 3 s delay: stoppage waits behind the goal song
    g.time(4000)
    svc.play_tile("op")
    g.time(1000)
    print("P1b", names(svc), live_music(svc))
    assert live_music(svc) == ["manual"], (names(svc), live_music(svc))


def test_P10_timeout_jingle_song_during_stoppage_then_timeout_over(tmp_path):
    svc, g = game(tmp_path, 0, extra_events={"timeout_home": {"playlist_id": "pp", "auto": True}})
    g.do(g.b.stop_clock)
    g.time(2000)
    g.do(g.b.call_timeout, "home")
    g.time(40_000)
    g.feed()
    g.time(5000)
    print("P10", names(svc), live_music(svc), g.b.snapshot().get("timeout"))
    assert "c" not in names(svc)[1:], names(svc)


def test_operator_player_play_next_and_a_bluetooth_control_clear_the_waiting_stoppage_music(tmp_path, monkeypatch):
    for how in ("player", "next", "bluetooth"):
        svc, g = game(tmp_path / how, 3)
        g.do(g.b.stop_clock)
        g.time(500)
        g.do(g.b.goal, "home")
        g.time(4000)                                   # the stoppage music is due and waits behind the goal song
        assert svc._pending_bg == "stoppage"
        if how == "bluetooth":
            monkeypatch.setattr(svc.bt, "controls", lambda: True)
            monkeypatch.setattr(svc.bt, "control", lambda action, locked=False: {"ok": True})
            svc.external_control("playpause")
        elif how == "player":
            svc.put_board({**svc.board, "playlists": svc.board["playlists"] + [{"id": "pl", "tile_ids": ["op"]}]})
            svc.player_play("pl")
        else:
            svc.put_board({**svc.board, "playlists": svc.board["playlists"] + [{"id": "pl", "tile_ids": ["op"]}]})
            svc.player_skip(1, "pl")
        assert svc._pending_bg is None, how
        g.time(20_000)
        assert "c" not in names(svc), (how, names(svc))
