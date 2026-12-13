"""Issue #339 (follow-up of #324): the game clock's start and stop restore the normal game music, also after the operator
changed the music on the Musik tab. Every test runs the same game twice, once with a manual intervention and once without,
and compares what the operator hears and what the status shows: after the next clock start and stop they must be the same.
Owner decision 2026-12-12: when a timeout ends while the clock stands (it runs out or is cancelled), the stoppage music
starts as in any stoppage; MUSIK STOPP stays over clock start and stop, and MUSIK START in a stoppage starts the stoppage
music at once (AC4)."""
import time

import pytest
from sound_fakes import board, make_service, tile

from stadionuhr.sound.errors import SoundError
from stadionuhr.state import Scoreboard


class Game:
    def __init__(self, svc):
        self.svc, self.b = svc, Scoreboard(preset="DEB_SENIOR")
        self.svc.on_state(self.b.snapshot())

    def feed(self):
        self.svc.on_state(self.b.snapshot())

    def do(self, fn, *a, **kw):
        fn(*a, **kw)
        self.feed()

    def time(self, ms, step=50):
        for _ in range(ms // step):
            self.svc.fake_player.advance(step)
            self.svc.tick()

    def cancel_timeout(self):                     # POST /api/timeout/cancel
        self.b.timeout.cancel()
        self.b.timeout_team = None
        self.feed()


def setup(tmp_path):
    svc = make_service(tmp_path)
    ids = svc.ids
    tiles = [tile("bg", ids["c"], kind="song", loop=True), tile("op", ids["b"], kind="song"),
             tile("op2", ids["a"], kind="song"), tile("horn", ids["d"], kind="effect", music_bed="none")]
    svc.put_board(board(tiles, [("pb", ["bg"], "cycle"), ("po", ["op", "op2"], "cycle")],
                        {"stoppage": {"playlist_id": "pb", "auto": True}, "intermission": {"playlist_id": "pb", "auto": True}}))
    svc.set_disco([ids["b"]])
    g = Game(svc)
    g.b.clock.set_elapsed(120)                    # the game is under way
    g.b.timeouts_per_team = 2
    g.feed()
    return svc, g


def stoppage(g):
    """One faceoff and one whistle: the clock runs, stops in the period and the stoppage music has started."""
    g.do(g.b.start_clock)
    g.time(1000)
    g.do(g.b.stop_clock)
    g.time(3100)                                  # the default stoppage delay is 3 s


def norm(tile_id):
    """A tile id the two services share: the Eisdisco and search tiles are named after a sound id (random per service)."""
    return tile_id.split("-", 1)[0] if tile_id and tile_id.startswith(("disco-", "once-")) else tile_id


def music(svc):
    """Music voices that sound (not fading out, not held), with their tile."""
    return [(v.origin, norm(v.track.tile_id)) for v in svc.mixer.voices if v.layer == "music" and v.fade is None and not v.held]


def heard(svc):
    """What the operator hears and what the status shows (ids that differ between two services left out)."""
    snap = svc.snapshot()
    m = {k: snap["music"][k] for k in ("playing", "paused", "held", "user_paused", "name")} | {"tile_id": norm(snap["music"]["tile_id"])}
    p = {k: snap["player"][k] for k in ("source", "playlist_id", "title", "playing", "paused")}
    return music(svc), m, p, snap["locked"], svc.mixer.user_paused


# the Musik tab's interventions (and the calls behind them): start, switch, pause, stop
MANUAL = {
    "pause": lambda svc: svc.player_pause(),                               # a plain pause of the stoppage music
    "stop": lambda svc: svc.stop(),
    "stop_music": lambda svc: svc.stop("music"),
    "play_list": lambda svc: svc.player_play("po"),
    "play_default": lambda svc: svc.player_play(),
    "play_row": lambda svc: svc.player_play("po", tile_id="op2"),
    "search_song": lambda svc: svc.player_play(sound_id=svc.ids["a"]),
    "next": lambda svc: svc.player_skip(1),
    "prev": lambda svc: svc.player_skip(-1),
    "tile_tap": lambda svc: svc.play_tile("op"),
    "switch_list": lambda svc: (svc.player_play("po"), svc.player_play("eisdisco")),
    "play_then_pause": lambda svc: (svc.player_play("po", tile_id="op2"), svc.player_pause()),
    "play_then_stop": lambda svc: (svc.player_play("po"), svc.stop("music")),
}


def run(tmp_path, how, after):
    """The same game with (``how``) and without (None) the intervention in a stoppage; ``after`` continues it."""
    out = []
    for name, act in (("with", MANUAL.get(how)), ("without", None)):
        svc, g = setup(tmp_path / name)
        stoppage(g)
        assert music(svc) == [("event:stoppage", "bg")]
        if act:
            act(svc)
            g.time(500)
        out.append(after(svc, g))
    return out


@pytest.mark.parametrize("how", sorted(MANUAL))
def test_AC1_the_next_clock_stop_starts_the_stoppage_music_as_without_the_intervention(tmp_path, how):
    def after(svc, g):
        stoppage(g)
        return heard(svc)
    with_, without = run(tmp_path, how, after)
    assert without[0] == [("event:stoppage", "bg")]
    assert with_ == without


@pytest.mark.parametrize("how", ["pause", "play_list", "play_then_pause", "search_song"])
def test_AC1_an_intervention_in_the_intermission_is_gone_at_the_first_stop_of_the_period(tmp_path, how):
    out = []
    for name, act in (("with", MANUAL[how]), ("without", None)):
        svc, g = setup(tmp_path / name)
        g.do(g.b.start_intermission, 900)
        g.time(500)
        assert music(svc) == [("event:intermission", "bg")]
        if act:
            act(svc)
            g.time(500)
        stoppage(g)                               # Start in the intermission begins the next period
        out.append(heard(svc))
    assert out[0][0] == [("event:stoppage", "bg")]
    assert out[0] == out[1]


@pytest.mark.parametrize("how", sorted(MANUAL))
def test_AC2_the_clock_start_resets_to_the_normal_game_mode(tmp_path, how):
    def after(svc, g):
        g.do(g.b.start_clock)
        g.time(2000)
        state = heard(svc)
        g.do(g.b.stop_clock)
        g.time(3100)
        svc.player_skip(1)                        # Next on the Musik tab in the following stoppage
        g.time(500)
        return state, heard(svc)
    (with_run, with_next), (without_run, without_next) = run(tmp_path, how, after)
    assert without_run[0] == [] and with_run == without_run
    assert with_next == without_next


def expire_timeout(g):
    """The timeout runs out (the engine's tick after its length)."""
    g.b.tick(time.monotonic() + g.b.timeout_s + 1)
    g.feed()


TIMEOUT_ENDS = {"runs_out": expire_timeout, "cancel": Game.cancel_timeout}


@pytest.mark.parametrize("how", [None, "pause", "play_list", "play_then_pause", "search_song", "switch_list"])
@pytest.mark.parametrize("end", sorted(TIMEOUT_ENDS))
def test_AC3_the_stoppage_music_starts_when_the_timeout_ends_with_the_clock_stopped(tmp_path, how, end):
    """Owner decision 2026-12-12: after the timeout the music starts again and the game goes on in its normal mode."""
    def after(svc, g):
        g.do(g.b.call_timeout, "home")
        g.time(3500)
        during = music(svc)                       # the timeout's own rule: music off (no jingle bound here)
        TIMEOUT_ENDS[end](g)
        assert g.b.timeout.active is False and not g.b.clock.running
        g.time(3100)                              # the stoppage delay, as in any stoppage
        return during, heard(svc)
    with_, without = run(tmp_path, how, after)
    assert without[0] == [] and without[1][0] == [("event:stoppage", "bg")]
    assert with_ == without


def test_AC3_the_stoppage_music_after_the_timeout_waits_for_the_stoppage_delay(tmp_path):
    svc, g = setup(tmp_path)
    stoppage(g)
    g.do(g.b.call_timeout, "home")
    g.time(1000)
    g.cancel_timeout()
    g.time(2500)
    assert music(svc) == []                       # 3 s like after a whistle: a quick faceoff stays silent
    g.time(600)
    assert music(svc) == [("event:stoppage", "bg")]


def test_AC3_a_timeout_ended_by_the_clock_start_keeps_the_music_off(tmp_path):
    svc, g = setup(tmp_path)
    stoppage(g)
    g.do(g.b.call_timeout, "home")
    g.time(1000)
    g.do(g.b.start_clock)                         # the engine cancels the timeout on Start (#324: the clock runs, no music)
    assert g.b.timeout.active is False
    g.time(5000)
    assert svc.mixer.voices == []
    g.do(g.b.stop_clock)
    g.time(3100)
    assert music(svc) == [("event:stoppage", "bg")]


def test_AC3_musik_stopp_still_wins_when_the_timeout_ends(tmp_path):
    svc, g = setup(tmp_path)
    stoppage(g)
    g.do(g.b.call_timeout, "home")
    svc.lock_music()
    g.cancel_timeout()
    g.time(4000)
    assert svc.mixer.voices == [] and svc.snapshot()["locked"] is True


@pytest.mark.parametrize("how", ["pause", "play_list", "play_then_pause", "search_song", "switch_list"])
@pytest.mark.parametrize("end", ["cancel", "clock_start"])
def test_AC3_after_a_timeout_the_game_music_runs_in_the_normal_mode(tmp_path, how, end):
    def after(svc, g):
        g.do(g.b.call_timeout, "home")
        g.time(1000)
        assert music(svc) == []
        if end == "cancel":
            g.cancel_timeout()
            g.time(4000)
            ended = heard(svc)                    # owner 2026-12-12: the stoppage music starts again
            svc.player_play("pb")                 # the operator's Play (in a game the Musik tab plays the stoppage list)
            g.time(500)
            played = heard(svc)
        else:
            ended = played = None
        stoppage(g)                               # the engine cancels a running timeout on Start
        return ended, played, heard(svc)
    with_, without = run(tmp_path, how, after)
    if end == "cancel":
        assert without[0][0] == [("event:stoppage", "bg")] and without[1][0] == [("player", "bg")]
    assert without[2][0] == [("event:stoppage", "bg")]
    assert with_ == without


def test_AC4_musik_stopp_holds_over_clock_start_and_stop_and_musik_start_brings_the_stoppage_music(tmp_path):
    """MUSIK STOPP is no manual music state: the clock does not lift it. MUSIK START in a stoppage starts the stoppage music
    at once (owner 2026-12-12, the recommendation on #339)."""
    svc, g = setup(tmp_path)
    stoppage(g)
    svc.lock_music()                              # internal since issue #372 (no key or route sets it)
    g.time(500)
    g.do(g.b.start_clock)
    g.time(2000)
    g.do(g.b.stop_clock)
    g.time(3100)
    assert svc.snapshot()["locked"] is True and svc.mixer.voices == []          # no stoppage music under the lock
    with pytest.raises(SoundError) as e:
        svc.player_play("pb")
    assert e.value.code == "locked"
    out = svc.unlock_music()                      # MUSIK START in the stoppage
    assert out["locked"] is False and music(svc) == [("event:stoppage", "bg")]  # at once, no stoppage delay
    g.time(3100)
    assert music(svc) == [("event:stoppage", "bg")]                            # once: the delay does not start it again
    assert [e[0] for e in svc.fake_player.started()].count("start") == 2       # the first stoppage and this one


def test_AC4_musik_start_resumes_held_music_instead_of_starting_the_stoppage_music(tmp_path):
    svc, g = setup(tmp_path)
    stoppage(g)
    svc.player_play("po")
    svc.lock_music()
    g.time(500)
    svc.unlock_music()                            # the held song goes on where it stopped
    assert music(svc) == [("player", "op")]
    svc.lock_music()
    g.time(500)
    svc.unlock_music(resume=False)                # the held song is dropped: the stoppage music takes over
    g.time(1000)
    assert music(svc) == [("event:stoppage", "bg")]


@pytest.mark.parametrize("where", ["clock_running", "timeout", "intermission"])
def test_AC4_musik_start_outside_a_stoppage_starts_nothing(tmp_path, where):
    svc, g = setup(tmp_path)
    if where == "clock_running":
        g.do(g.b.start_clock)
    elif where == "timeout":
        g.do(g.b.call_timeout, "home")
    else:
        g.do(g.b.start_intermission, 900)
    g.time(500)
    svc.stop()
    g.time(1000)
    svc.lock_music()
    svc.unlock_music()
    g.time(1000)
    assert svc.mixer.voices == []
