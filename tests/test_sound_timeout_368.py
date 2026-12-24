"""Issue #368: after a timeout the music follows the game again. Seen in the live game of 2026-12-12: the timeout faded the
music out, nothing came back when it ended, and the music no longer followed the clock or the breaks.

The whole sequence of that game, on the real Scoreboard and the sound service: the stoppage music plays, the clock runs
(music off), a timeout is called (since #355 it stops the clock, as it always did), the timeout runs out, is cancelled
(POST /api/timeout/cancel, also the Start key while a timeout runs) or ends with a clock start. Then (owner decision
2026-12-12, #339) the stoppage music starts after the usual stoppage delay, and every following clock start, clock stop
and the intermission drive the music as before the timeout. The timeout is called once while the clock runs and once in
a stoppage (the usual moment in hockey), with and without a timeout jingle.

The acceptance criteria (issue #368, written 2026-12-23 with the owner decisions since: #339, #372 the Pause key only
pauses, #392 the music ends at once at the faceoff):

* AC1: a timeout called in a stoppage fades the music out in 0.4 s (a fade, not a cut); only the jingle plays in it.
* AC2: the timeout ends with the clock stopped (runs out, cancelled): the stoppage music after the stoppage delay; ended by
  a clock start: no music until the next stoppage.
* AC3: after it, for the rest of the game, the clock start ends the music at once, the clock stop and the intermission play
  their music; also when the Pause key was pressed before, in or after the timeout. In v1.9.2 (the game of
  2026-12-12) the in-game Pause key was MUSIK STOPP: a lock that refused the jingle and every later auto event and was
  saved across restarts, the lasting silence of the report. Since #372 it is a plain pause; a lock saved by an older
  version is lifted at the start (tests/test_sound_pause_only_372.py AC3).
* AC4: the tests of AC2 and AC3 run the expiry and the cancel path (``end``). The undo of a running timeout (#370) ends
  it as a cancel does: tests/test_timeout_undo_370.py ``test_ac3_sound_and_clock_after_an_undo_are_those_of_a_cancel``.

The board runs at the test's own time (tests/clock_fakes.py, #363), so the clock stop of the timeout and its expiry do not
depend on the host's uptime."""
import pytest
from clock_fakes import board_time
from sound_fakes import board, make_service, tile

from stadionuhr.sound.service import TIMEOUT_FADE_MS
from stadionuhr.state import Scoreboard

DELAY_MS = 3000          # the default stoppage delay (service.STOPPAGE_DELAY_DEFAULT_S)


class Game:
    def __init__(self, svc, bt):
        self.svc, self.bt, self.b = svc, bt, Scoreboard(preset="DEB_SENIOR")
        self.b.timeouts_per_team = 3
        self.feed()
        self.b.clock.set_elapsed(300)            # the game is under way
        self.feed()

    def feed(self):
        self.svc.on_state(self.b.snapshot())

    def do(self, fn, *a):
        fn(*a)
        self.feed()

    def time(self, ms, step=50):
        for _ in range(ms // step):
            self.svc.fake_player.advance(step)
            self.svc.tick()

    def run_out(self):                           # the engine's tick after the timeout's length
        self.b.tick(self.bt.t + self.b.timeout_s + 1)
        self.feed()

    def cancel(self):                            # POST /api/timeout/cancel (the Start key while a timeout runs sends it too)
        self.b.timeout.cancel()
        self.b.timeout_team = None
        self.b.touch()
        self.feed()


def setup(tmp_path, monkeypatch, jingle):
    bt = board_time(monkeypatch, 5.0)
    svc = make_service(tmp_path)
    ids = svc.ids
    events = {"stoppage": {"playlist_id": "pb", "auto": True}, "intermission": {"playlist_id": "pi", "auto": True}}
    if jingle:
        events |= {"timeout_home": {"playlist_id": "pj", "auto": True}, "timeout_guest": {"playlist_id": "pj", "auto": True}}
    svc.put_board(board([tile("bg", ids["c"], kind="song", loop=True), tile("brk", ids["b"], kind="song", loop=True),
                         tile("jingle", ids["d"], kind="song")],
                        [("pb", ["bg"], "cycle"), ("pi", ["brk"], "cycle"), ("pj", ["jingle"], "cycle")], events))
    return svc, Game(svc, bt)


def music(svc):
    """Music voices that sound (not fading out, not held)."""
    return [(v.origin, v.track.tile_id) for v in svc.mixer.voices if v.layer == "music" and v.fade is None and not v.held]


def sounding(svc):
    """``music`` without a paused song (the operator's Pause key): what the arena hears."""
    return [(v.origin, v.track.tile_id) for v in svc.mixer.voices
            if v.layer == "music" and v.fade is None and not v.held and not v.paused]


STOPPAGE = [("event:stoppage", "bg")]
JINGLE = [("event:timeout_home", "jingle")]


def stoppage(g):
    g.do(g.b.stop_clock)
    g.time(DELAY_MS + 100)


@pytest.mark.parametrize("jingle", [False, True], ids=["no_jingle", "jingle"])
@pytest.mark.parametrize("called", ["clock_running", "in_stoppage"])
@pytest.mark.parametrize("end", ["runs_out", "cancel"])
def test_368_AC2_AC4_after_a_timeout_the_stoppage_music_comes_back_and_the_music_follows_the_game(tmp_path, monkeypatch,
                                                                                                    end, called, jingle):
    svc, g = setup(tmp_path, monkeypatch, jingle)
    g.do(g.b.start_clock)
    g.time(1000)
    stoppage(g)
    assert music(svc) == STOPPAGE
    if called == "clock_running":
        g.do(g.b.start_clock)
        g.time(1000)
        assert music(svc) == []
    g.do(g.b.call_timeout, "home")
    assert not g.b.clock.running and g.b.timeout.active          # the timeout stops the clock (#355)
    g.time(1000)
    assert music(svc) == ([("event:timeout_home", "jingle")] if jingle else [])
    assert svc.snapshot()["timeout_hold"] is True

    g.run_out() if end == "runs_out" else g.cancel()
    assert not g.b.timeout.active and not g.b.clock.running
    assert svc.snapshot()["timeout_hold"] is False
    g.time(DELAY_MS - 500)
    assert music(svc) == []                                       # the stoppage delay, as after any whistle
    g.time(600)
    assert music(svc) == STOPPAGE                                 # the music comes back (owner decision, #339)

    for _ in range(3):                                            # and follows the clock for the rest of the game
        g.do(g.b.start_clock)
        g.time(1000)
        assert music(svc) == []
        stoppage(g)
        assert music(svc) == STOPPAGE
    g.do(g.b.start_clock)
    g.time(500)
    g.do(g.b.end_period)
    g.time(500)
    assert g.b.phase == "intermission" and music(svc) == [("event:intermission", "brk")]
    assert svc.snapshot()["timeout_hold"] is False and svc.snapshot()["locked"] is False


@pytest.mark.parametrize("jingle", [False, True], ids=["no_jingle", "jingle"])
def test_368_AC2_a_timeout_ended_by_the_clock_start_leaves_the_music_off_until_the_next_stop(tmp_path, monkeypatch,
                                                                                             jingle):
    svc, g = setup(tmp_path, monkeypatch, jingle)
    g.do(g.b.start_clock)
    g.time(1000)
    stoppage(g)
    g.do(g.b.call_timeout, "home")
    g.time(1000)
    g.do(g.b.start_clock)                                         # the engine ends the timeout on Start (state.py)
    assert g.b.clock.running and not g.b.timeout.active
    g.time(DELAY_MS + 1000)
    assert music(svc) == [] and svc.snapshot()["timeout_hold"] is False
    for _ in range(3):
        stoppage(g)
        assert music(svc) == STOPPAGE
        g.do(g.b.start_clock)
        g.time(1000)
        assert music(svc) == []
    g.do(g.b.end_period)
    g.time(500)
    assert g.b.phase == "intermission" and music(svc) == [("event:intermission", "brk")]


@pytest.mark.parametrize("jingle", [False, True], ids=["no_jingle", "jingle"])
def test_368_AC1_a_timeout_fades_the_stoppage_music_out_in_0_4_s_and_only_the_jingle_plays(tmp_path, monkeypatch, jingle):
    svc, g = setup(tmp_path, monkeypatch, jingle)
    g.do(g.b.start_clock)
    g.time(1000)
    stoppage(g)
    (bg,) = [v for v in svc.mixer.voices if v.origin == "event:stoppage"]
    g.do(g.b.call_timeout, "home")
    assert bg in svc.mixer.voices and bg.fade == (svc.fake_clock.t, float(TIMEOUT_FADE_MS))   # a fade, not a cut
    g.time(TIMEOUT_FADE_MS - 100)
    assert bg in svc.mixer.voices
    g.time(150)
    assert bg not in svc.mixer.voices
    assert sounding(svc) == (JINGLE if jingle else [])
    starts = len(svc.fake_player.started())
    for _ in range(g.b.timeout_s - 2):                            # the rest of the timeout: nothing else starts
        g.time(1000)
        assert all(o == "event:timeout_home" for o, _ in music(svc))
    assert len(svc.fake_player.started()) == starts and g.b.timeout.active and svc.snapshot()["timeout_hold"] is True


@pytest.mark.parametrize("pause", ["before_timeout", "in_timeout", "after_timeout"])
@pytest.mark.parametrize("end", ["runs_out", "cancel"])
def test_368_AC3_AC4_the_pause_key_in_or_after_the_timeout_never_keeps_the_music_off(tmp_path, monkeypatch, end, pause):
    """The reported sequence with the operator's Pause key (POST /api/sound/player/pause, the key of the Spiel strip). In
    v1.9.2 that key was MUSIK STOPP: pressed on the stoppage music before the timeout, the music faded, no jingle played,
    nothing came after the timeout and nothing on the clock or in the break, the whole report."""
    svc, g = setup(tmp_path, monkeypatch, jingle=True)
    g.do(g.b.start_clock)
    g.time(1000)
    stoppage(g)
    if pause == "before_timeout":
        assert svc.player_pause() == {"ok": True}                 # the Pause key on the stoppage music
        g.time(500)
        assert sounding(svc) == []
    g.do(g.b.call_timeout, "home")
    g.time(1000)
    assert sounding(svc) == JINGLE
    if pause == "in_timeout":
        assert svc.player_pause() == {"ok": True}                 # the Pause key on the jingle
        assert sounding(svc) == []
    g.run_out() if end == "runs_out" else g.cancel()
    g.time(DELAY_MS + 100)
    assert sounding(svc) == STOPPAGE                              # the stoppage music, not paused
    if pause == "after_timeout":
        assert svc.player_pause() == {"ok": True}                 # the Pause key on the stoppage music
        assert sounding(svc) == []

    for _ in range(3):
        g.do(g.b.start_clock)
        assert [v for v in svc.mixer.voices if v.layer == "music"] == []    # gone at once at the faceoff (#392), no fade
        g.time(1000)
        assert music(svc) == []
        stoppage(g)
        assert sounding(svc) == STOPPAGE
    g.do(g.b.start_clock)
    g.time(500)
    g.do(g.b.end_period)
    g.time(500)
    assert g.b.phase == "intermission" and sounding(svc) == [("event:intermission", "brk")]
    snap = svc.snapshot()
    assert snap["timeout_hold"] is False and snap["locked"] is False and snap["music"]["user_paused"] is False
