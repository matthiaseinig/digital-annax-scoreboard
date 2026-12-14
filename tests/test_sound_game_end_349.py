"""Issue #349 (owner 2026-12-12, building on #167 point 3): the game end by its outcome.

A home win: the Torjubel light (the home goal's celebration role) for 5 s, then the win song (event ``game_win``, the
"Sieg" list), then the postgame list (event ``postgame``, background music while the game is final). A home loss or an
undecided tie: the postgame list at once. Once per game: never again after an undo, a restore, an import or a restart;
since #378 an explicit reopen of the ended game arms it again for the real end (played once there).
The intermission, stoppage, pregame and postgame lists shuffle and repeat unless the operator chose otherwise.
"""
import json

import pytest
from sound_fakes import board, make_service, tile

from stadionuhr.lights import rules
from stadionuhr.lights.rules import GoalRules
from stadionuhr.sound.board import AUTO_DEFAULT, EVENTS, default_board
from stadionuhr.sound.events import EventDetector, outcome
from stadionuhr.state import Scoreboard

SOUNDS = ("w1", "w2", "p1", "p2", "p3", "ge", "pe", "gh", "bg")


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


def setup(tmp_path, events, extra_lists=()):
    """Songs (10 s each): Sieg w1 w2, Postgame p1 p2 p3, Spielende ge, Drittelende pe, Tor Heim gh."""
    svc = make_service(tmp_path, sounds=SOUNDS)
    ts = [tile(n, svc.ids[n]) for n in SOUNDS]
    lists = [("sieg", ["w1", "w2"], "cycle"), ("post", ["p1", "p2", "p3"], "cycle"), ("ende", ["ge"], "cycle"),
             ("drittel", ["pe"], "cycle"), ("tor", ["gh"], "cycle"), *extra_lists]
    svc.put_board(board(ts, lists, {k: {"playlist_id": v, "auto": True} for k, v in events.items()}))
    return svc, Game(svc)


def started(svc):
    by_file = {svc.library.path(sid).name: n for n, sid in svc.ids.items()}
    return [by_file[e[2]] for e in svc.fake_player.started()]


def last_period(g):
    g.do(g.b.start_clock)
    g.b.period = g.b.periods
    g.feed()


WIN_POST = {"game_win": "sieg", "postgame": "post"}


# ---- the detector: one game end per game, by its outcome ---------------------------------------------------------------
def test_ac1_the_detector_reports_the_final_game_end_once_with_its_outcome():
    b, d = Scoreboard(preset="DEB_SENIOR"), EventDetector()
    d.feed(b.snapshot())
    b.goal("home")
    d.feed(b.snapshot())
    b.end_game()
    st = b.snapshot()
    assert d.feed(st) == ["game_end"] and outcome(st) == "win"
    b.guest.score = 3                            # anything later in the same final plays nothing again
    assert "game_end" not in d.feed(b.snapshot())
    assert outcome(b.snapshot()) == "loss"


def test_ac4_a_tied_period_end_is_no_game_end_until_spiel_beenden():
    b, d = Scoreboard(preset="DEB_SENIOR"), EventDetector()
    b.period = b.periods
    d.feed(b.snapshot())
    b.end_period()
    out = d.feed(b.snapshot())
    assert "period_end" in out and "game_end" not in out          # overtime or a shootout may follow
    b.end_game()                                                   # "Spiel beenden": the tie is the result
    st = b.snapshot()
    assert d.feed(st) == ["game_end"] and outcome(st) == "tie"


@pytest.mark.parametrize("how", ["sudden_death", "shootout"])
def test_ac1_overtime_and_shootout_end_the_game_once(how):
    b, d = Scoreboard(preset="DEB_SENIOR"), EventDetector()
    b.period = b.periods
    d.feed(b.snapshot())
    b.end_period()
    d.feed(b.snapshot())
    if how == "sudden_death":
        b.start_overtime()
        d.feed(b.snapshot())
        b.start_clock()
        d.feed(b.snapshot())
        b.goal("home")
    else:
        b.start_shootout()
        d.feed(b.snapshot())
        b.finish_shootout("home")
    st = b.snapshot()
    out = d.feed(st)
    assert out.count("game_end") == 1 and outcome(st) == "win"


# ---- AC1: the Torjubel light for 5 s ------------------------------------------------------------------------------------
def final_snap(home, guest):
    return {"period": 3, "periods": 3, "phase": "final", "preset": "DEB_SENIOR", "disco": {"active": False},
            "shootout": {"active": False}, "overtime": {"active": False}, "final_reason": "end_game",
            "home": {"score": home}, "guest": {"score": guest}}


def test_ac1_a_home_win_runs_the_torjubel_for_5_s_and_no_goal_light_after_it():
    r, s = GoalRules(), rules.default_settings()
    assert r.on_event("game_end", final_snap(3, 2), s, 100.0) == [("on", "celebration")]
    assert r.tick(104.9) == []
    assert r.tick(105.0) == [("off", "celebration")] and r.active() is None


@pytest.mark.parametrize("home,guest", [(1, 2), (2, 2)])
def test_ac3_ac4_a_loss_or_a_tie_runs_no_torjubel(home, guest):
    assert GoalRules().on_event("game_end", final_snap(home, guest), rules.default_settings(), 0.0) == []


def test_ac1_the_torjubel_follows_the_home_goal_setting():
    s = {**rules.default_settings(), "home_celebration": False}
    assert GoalRules().on_event("game_end", final_snap(3, 2), s, 0.0) == []


def test_ac1_a_sudden_death_home_goal_keeps_its_torjubel_on_for_5_s_without_switching_it_off_and_on():
    r, s = GoalRules(), rules.default_settings()
    snap = {**final_snap(3, 2), "period": 4}
    assert r.on_event("goal_home", snap, s, 0.0) == [("on", "celebration")]
    assert r.on_event("game_end", snap, s, 0.0) == []                  # already on: it only ends 5 s from now
    assert r.tick(5.0) == [("off", "celebration")] and r.active() is None


# ---- AC2, AC3, AC4: the music ---------------------------------------------------------------------------------------------
def test_ac2_a_home_win_plays_the_win_song_then_the_postgame_list(tmp_path):
    svc, g = setup(tmp_path, WIN_POST)
    g.do(g.b.goal, "home")
    g.do(g.b.end_game)
    assert started(svc) == ["w1"]
    g.time(10_500)                                   # the win song ended: the postgame list
    assert started(svc) == ["w1", "p1"]
    g.time(10_500)                                   # one song after the other while the game is final
    assert started(svc) == ["w1", "p1", "p2"]


def test_ac2_the_win_song_comes_first_also_after_a_period_end_song(tmp_path):
    svc, g = setup(tmp_path, {**WIN_POST, "period_end": "drittel"})
    last_period(g)
    g.do(g.b.goal, "home")
    g.do(g.b.end_period)                             # the last period ends decided: the game is over
    assert started(svc) == ["pe", "w1"]
    assert [v.track.tile_id for v in svc.mixer.voices if v.layer == "music" and v.fade is None] == ["w1"]
    g.time(10_500)
    assert started(svc)[-1] == "p1"


def test_ac3_a_home_loss_goes_straight_to_the_postgame_list(tmp_path):
    svc, g = setup(tmp_path, WIN_POST)
    g.do(g.b.goal, "guest")
    g.do(g.b.end_game)
    assert started(svc) == ["p1"]


def test_ac4_an_undecided_tie_goes_straight_to_the_postgame_list_at_spiel_beenden(tmp_path):
    svc, g = setup(tmp_path, WIN_POST)
    last_period(g)
    g.do(g.b.end_period)
    assert started(svc) == []                        # tied: overtime or a shootout may follow
    g.do(g.b.end_game)
    assert started(svc) == ["p1"]


def test_the_postgame_list_stops_following_once_the_game_is_no_longer_final(tmp_path):
    svc, g = setup(tmp_path, WIN_POST)
    g.do(g.b.goal, "guest")
    g.do(g.b.end_game)
    g.do(g.b.reset)                                  # "Neues Spiel"
    g.time(10_500)
    assert started(svc) == ["p1"]


# ---- backward compatibility: a board that binds only game_end ----------------------------------------------------------
@pytest.mark.parametrize("scorer", ["home", "guest"])
def test_a_board_with_only_a_game_end_list_still_plays_it_at_the_game_end(tmp_path, scorer):
    svc, g = setup(tmp_path, {"game_end": "ende"})
    g.do(g.b.goal, scorer)
    g.do(g.b.end_game)
    assert started(svc) == ["ge"]


def test_with_a_win_list_the_game_end_list_plays_only_after_a_loss(tmp_path):
    svc, g = setup(tmp_path, {"game_end": "ende", "game_win": "sieg"})
    g.do(g.b.goal, "home")
    g.do(g.b.end_game)
    assert started(svc) == ["w1"]
    svc2, g2 = setup(tmp_path / "x", {"game_end": "ende", "game_win": "sieg"})
    g2.do(g2.b.goal, "guest")
    g2.do(g2.b.end_game)
    assert started(svc2) == ["ge"]


# ---- AC5: MUSIK STOPP, undo, restore, restart ---------------------------------------------------------------------------
def test_ac5_musik_stopp_holds_at_the_game_end_and_nothing_follows_after_musik_start(tmp_path):
    svc, g = setup(tmp_path, WIN_POST)
    g.do(g.b.goal, "home")
    svc.lock_music()
    g.do(g.b.end_game)
    svc.unlock_music(resume=False)
    g.time(11_000)
    assert started(svc) == []


def test_ac5_undo_of_the_period_end_plays_nothing_and_the_real_end_plays_the_win_once(tmp_path):
    """#378: the end came too early (a missed whistle). The undo plays nothing; the real end plays the win song once."""
    svc, g = setup(tmp_path, WIN_POST)
    last_period(g)
    g.do(g.b.goal, "home")
    g.do(g.b.end_period)
    assert started(svc) == ["w1"]
    g.do(g.b.undo_period_end, 5)                     # "Uhr korrigieren": 0:05 played again
    assert started(svc) == ["w1"]
    g.do(g.b.start_clock)                            # the faceoff stops the music
    g.do(g.b.end_period)
    g.do(g.b.end_game)
    assert started(svc) == ["w1", "w2"]


def test_ac5_undo_of_the_sudden_death_goal_plays_nothing_and_the_next_winning_goal_plays_once(tmp_path):
    svc, g = setup(tmp_path, WIN_POST)
    last_period(g)
    g.do(g.b.end_period)
    g.do(g.b.start_overtime)
    g.do(g.b.start_clock)
    g.do(g.b.goal, "home")
    assert started(svc) == ["w1"]
    g.do(g.b.goal, "home", -1)                       # taken back: the overtime goes on
    assert started(svc) == ["w1"]
    g.do(g.b.start_clock)
    g.do(g.b.goal, "home")
    assert started(svc) == ["w1", "w2"]


def test_ac5_restoring_a_finished_game_plays_nothing(tmp_path):
    svc, g = setup(tmp_path, WIN_POST)
    g.do(g.b.goal, "home")
    g.do(g.b.goal, "home")
    g.do(g.b.end_game)
    saved = g.b.export_state()
    g.do(g.b.reset)                                  # a new game, then "Wiederherstellen" of the old one
    g.do(g.b.import_state, saved)
    assert started(svc) == ["w1"]


def test_ac5_a_restart_or_update_in_the_postgame_plays_nothing(tmp_path):
    svc, g = setup(tmp_path, WIN_POST)
    g.b.goal("home")
    g.b.end_game()
    g.feed()                                         # the sound process's first snapshot is already final
    svc2 = make_service(tmp_path / "x", sounds=SOUNDS)
    svc2.on_state(g.b.snapshot())
    svc2.on_state(g.b.snapshot())
    assert started(svc2) == []


def test_ac5_a_new_game_can_end_with_a_win_again(tmp_path):
    svc, g = setup(tmp_path, WIN_POST)
    g.do(g.b.goal, "home")
    g.do(g.b.end_game)
    g.time(10_500)                                   # the win song ended, the postgame list plays
    g.do(g.b.reset)                                  # "Neues Spiel"
    g.do(g.b.goal, "home")
    g.do(g.b.end_game)
    assert started(svc) == ["w1", "p1", "w2"]


# ---- AC6: repeat and shuffle by default ----------------------------------------------------------------------------------
def test_ac6_the_new_events_exist_with_automatic_play_for_win_and_postgame():
    evs = default_board()["events"]
    assert {"game_win", "postgame", "pregame"} <= set(EVENTS) and {"game_win", "postgame", "pregame"} <= set(evs)
    assert evs["game_win"]["auto"] and evs["postgame"]["auto"] and not evs["pregame"]["auto"]
    assert {"game_win", "postgame"} <= AUTO_DEFAULT


def old_board_file(tmp_path, svc_ids, lists, events):
    """A soundboard.json as an installation before #349 saved it (every old event key, none of the new ones)."""
    from stadionuhr.sound.board import normalize_board
    ts = [tile(n, svc_ids[n]) for n in ("p1", "p2", "bg", "gh")]
    b = normalize_board(board(ts, lists, events))
    for e in ("game_win", "postgame", "pregame"):
        b["events"].pop(e, None)
    (tmp_path / "soundboard.json").write_text(json.dumps(b))


def test_ac6_an_existing_installation_gets_shuffle_and_repeat_on_its_intermission_and_stoppage_lists(tmp_path):
    svc = make_service(tmp_path, sounds=SOUNDS)
    old_board_file(tmp_path, svc.ids, [("pause", ["p1", "p2"], "cycle"), ("unterbr", ["bg"], "cycle"),
                                       ("tor", ["gh"], "cycle")],
                   {"intermission": {"playlist_id": "pause", "auto": True},
                    "stoppage": {"playlist_id": "unterbr", "auto": True}, "goal_home": {"playlist_id": "tor"}})
    svc2 = make_service(tmp_path, sounds=())
    lists = {p["id"]: p for p in svc2.playlists()}
    assert lists["pause"]["shuffle"] and lists["pause"]["repeat"]
    assert lists["unterbr"]["shuffle"] and lists["unterbr"]["repeat"]
    assert not lists["tor"]["shuffle"]                          # a goal list keeps its order
    saved = json.loads((tmp_path / "soundboard.json").read_text())
    assert "postgame" in saved["events"]                       # saved once: the next start changes nothing
    svc2.update_playlist("pause", shuffle=False)               # the operator's own choice
    svc3 = make_service(tmp_path, sounds=())
    assert not {p["id"]: p for p in svc3.playlists()}["pause"]["shuffle"]


def test_ac6_binding_a_list_to_a_background_event_shuffles_and_repeats_it_unless_the_operator_chose(tmp_path):
    svc, _ = setup(tmp_path, {})
    for ev, pid in (("postgame", "post"), ("pregame", "drittel"), ("intermission", "ende"), ("stoppage", "tor")):
        svc.set_event(ev, pid)
        view = {p["id"]: p for p in svc.playlists()}[pid]
        assert view["shuffle"] and view["repeat"], (ev, pid)
    svc.update_playlist("sieg", shuffle=False, repeat=False)  # chosen by hand first: binding keeps it
    svc.set_event("postgame", "sieg")
    view = {p["id"]: p for p in svc.playlists()}["sieg"]
    assert not view["shuffle"] and not view["repeat"]
    svc.set_event("game_win", "ende")                          # the win list is a song, not background music
    svc.update_playlist("ende", shuffle=False)
    svc.set_event("goal_home", "ende")
    assert not {p["id"]: p for p in svc.playlists()}["ende"]["shuffle"]
