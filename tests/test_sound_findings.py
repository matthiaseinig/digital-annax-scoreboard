"""Pinned fixes from the second review (direct mode, the service in this process): MUSIK STOPP kills a voice that
does not confirm silence, silence comes before the (slow) save, set_volume shows at once, detection does not depend on
how late the worker is, period_start when Start ends an intermission, linear JSON parsing.

Every service with threads is closed at the end."""
import io
import threading
import time

import pytest
from sound_fakes import FakeClock, FakePlayer, board, make_service, tile, wav_bytes

from stadionuhr.config import Config
from stadionuhr.sound.board import parse_json
from stadionuhr.sound.errors import SoundError
from stadionuhr.sound.events import EventDetector
from stadionuhr.sound.library import Library
from stadionuhr.sound.service import SoundService
from stadionuhr.state import Scoreboard


def wait_for(cond, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.005)
    return cond()


class TimedPlayer(FakePlayer):
    """Records when each voice was silenced or killed (wall clock); voices in ``deaf`` never confirm silence (their
    silence call blocks 2 s, like an mpv that hangs)."""

    def __init__(self, clock):
        super().__init__(clock)
        self.mu = threading.RLock()
        self.deaf, self.silent_at, self.killed_at = set(), {}, {}

    def silence(self, voice_id, timeout):
        if voice_id in self.deaf:
            time.sleep(2.0)
            return False
        with self.mu:
            ok = super().silence(voice_id, timeout)
        self.silent_at.setdefault(voice_id, time.monotonic())
        return ok

    def kill(self, voice_id):
        with self.mu:
            super().kill(voice_id)
        self.killed_at.setdefault(voice_id, time.monotonic())

    def set_volume(self, voice_id, volume):
        with self.mu:
            super().set_volume(voice_id, volume)

    def pause(self, voice_id, paused):
        with self.mu:
            super().pause(voice_id, paused)


def timed_service(tmp_path, threads=False):
    clock = FakeClock() if not threads else (lambda: time.monotonic())
    player = TimedPlayer(clock)
    lib = Library(tmp_path / "sounds", disk_free=lambda p: 10**10, probe=lambda p, e: 10_000)
    ids = {n: lib.add_stream(f"{n}.wav", io.BytesIO(wav_bytes()))["id"] for n in "ab"}
    svc = SoundService(tmp_path, Config(tmp_path), player=player, run=lambda a, t: None, clock=clock,
                       start_thread=threads, library=lib)
    svc.put_board(board([tile("song", ids["a"]), tile("fx", ids["b"], kind="effect", music_bed="none", loop=True),
                         tile("pen", ids["b"], kind="effect", music_bed="none")],
                        [("pp", ["pen"], "cycle")], {"penalty_home": {"playlist_id": "pp", "auto": True}}))
    return svc, player


# ---- C: a voice that does not confirm silence is killed -------------------------------------------------------------
def test_musik_stopp_kills_a_voice_that_does_not_confirm_and_silences_the_others_in_parallel(tmp_path):
    svc, player = timed_service(tmp_path)
    svc.play_tile("song")
    svc.play_tile("fx")
    hung, ok = [v.id for v in svc.mixer.voices]
    player.deaf.add(hung)
    t0 = time.monotonic()
    r = svc.lock_music()
    took = time.monotonic() - t0
    print(f"\n MUSIK STOPP with a deaf voice: returned in {took * 1000:.0f} ms, other voice silent after "
          f"{(player.silent_at[ok] - t0) * 1000:.1f} ms, deaf voice killed after {(player.killed_at[hung] - t0) * 1000:.0f} ms")
    assert r["ok"] is True and r["locked"] is True
    assert player.killed_at[hung] - t0 < 0.3                  # 150 ms budget, then SIGKILL
    assert player.silent_at[ok] - t0 < 0.05                   # not delayed by the deaf voice (own thread)
    assert ok not in player.killed_at and took < 0.5
    assert player.voices[hung]["ended"] is True


# ---- G: silence first, then the (slow) save ----------------------------------------------------------------------------
def test_a_slow_save_never_delays_the_silence(tmp_path, monkeypatch):
    svc, player = timed_service(tmp_path)
    svc.play_tile("song")
    real = svc.config.update

    def slow_update(*a, **kw):
        time.sleep(2.0)                                       # fsync on a slow SD card
        return real(*a, **kw)

    monkeypatch.setattr(svc.config, "update", slow_update)
    vid = svc.mixer.voices[0].id
    t0 = time.monotonic()
    svc.lock_music()
    took = time.monotonic() - t0
    print(f"\n slow save (2 s): silent after {(player.silent_at[vid] - t0) * 1000:.1f} ms, lock_music returned after {took:.2f} s")
    assert player.silent_at[vid] - t0 < 0.1 and took >= 2.0
    assert Config(tmp_path).get("sound", {}).get("locked") is True


# ---- E: set_volume shows in the snapshot at once ----------------------------------------------------------------------
def test_set_volume_republishes_the_snapshot_at_once_even_while_the_worker_hangs(tmp_path):
    svc, _ = timed_service(tmp_path, threads=True)
    pushed = []
    svc.on_publish = lambda: pushed.append(svc.snapshot()["volume"])
    try:
        svc.play_tile("song")
        gate = threading.Event()
        svc._call(lambda: gate.wait(3), wait=False)          # the worker is stuck in a step
        time.sleep(0.05)
        t0 = time.perf_counter()
        r = svc.set_volume(master=0.3, music=0.5)
        took = time.perf_counter() - t0
        assert r == {"master": 0.3, "music": 0.5} and took < 0.1
        assert svc.snapshot()["volume"] == {"master": 0.3, "music": 0.5}
        assert {"master": 0.3, "music": 0.5} in pushed            # the daemon's pusher was told
        gate.set()
    finally:
        svc.close()


def test_set_volume_shows_at_once_inline(tmp_path):
    svc = make_service(tmp_path)
    svc.set_volume(master=0.25)
    assert svc.snapshot()["volume"] == {"master": 0.25, "music": 1.0}


# ---- F: a late worker does not change what is detected ---------------------------------------------------------------
class SlowPollPlayer(TimedPlayer):
    def __init__(self, clock):
        super().__init__(clock)
        self.slow = threading.Event()

    def poll(self, voice_id):
        if self.slow.is_set():
            time.sleep(1.5)                                   # the worker is 1.5 s late
        with self.mu:
            return super().poll(voice_id)


def test_a_new_penalty_plays_even_when_the_worker_reads_the_snapshots_seconds_late(tmp_path):
    clock = time.monotonic
    player = SlowPollPlayer(clock)
    lib = Library(tmp_path / "sounds", disk_free=lambda p: 10**10, probe=lambda p, e: 10_000)
    ids = {n: lib.add_stream(f"{n}.wav", io.BytesIO(wav_bytes()))["id"] for n in "ab"}
    svc = SoundService(tmp_path, Config(tmp_path), player=player, run=lambda a, t: None, clock=clock, library=lib)
    # "song" is an effect: music started by hand is refused while the game clock runs (issue #324); any voice makes the worker poll
    svc.put_board(board([tile("song", ids["a"], kind="effect", music_bed="none"), tile("pen", ids["b"], kind="effect", music_bed="none")],
                        [("pp", ["pen"], "cycle")], {"penalty_home": {"playlist_id": "pp", "auto": True}}))
    b = Scoreboard(preset="DEB_SENIOR")
    try:
        b.clock.set_elapsed(300)
        b.start_clock()
        b.tick()
        svc.on_state(b.snapshot())                            # baseline: the clock runs
        svc.play_tile("song")                                 # the worker now ticks (polls) every 50 ms
        player.slow.set()
        time.sleep(0.1)                                       # the worker is inside a slow poll
        b.add_penalty("home", 2, 12)
        for _ in range(12):                                   # 2.4 s of snapshots, every 0.2 s: the penalty runs down,
            b.tick()                                          # so a late look at it sees a penalty that has "run already"
            svc.on_state(b.snapshot())
            time.sleep(0.2)
        player.slow.clear()
        assert wait_for(lambda: any(e[2] == lib.path(ids["b"]).name for e in player.started()), 4.0), player.started()
    finally:
        player.slow.clear()
        svc.close()


# ---- H: Start pressed in the intermission is the start of the next period ------------------------------------------
def test_period_start_when_start_ends_the_intermission():
    b = Scoreboard(preset="DEB_SENIOR")
    d = EventDetector()
    d.feed(b.snapshot())
    b.start_clock()
    assert d.feed(b.snapshot()) == ["clock_start", "period_start"]
    b.clock.set_elapsed(b.clock.period_length if hasattr(b.clock, "period_length") else 1200)
    b.stop_clock()
    b.end_period()
    evs = d.feed(b.snapshot())
    assert "period_end" in evs and b.snapshot()["phase"] == "intermission"
    b.start_clock()                                           # Start in the intermission: next period, clock running
    s = b.snapshot()
    assert s["phase"] == "game" and s["period"] == 2 and s["clock"]["running"]
    evs = d.feed(s)
    assert "clock_start" in evs and "period_start" in evs


def test_restarting_the_clock_inside_a_period_is_not_a_period_start():
    b = Scoreboard(preset="DEB_SENIOR")
    d = EventDetector()
    d.feed(b.snapshot())
    b.start_clock()
    d.feed(b.snapshot())
    b.clock.set_elapsed(42)
    b.stop_clock()
    d.feed(b.snapshot())
    b.start_clock()
    assert d.feed(b.snapshot()) == ["clock_start"]


def test_resync_keeps_only_the_fades():
    b = Scoreboard(preset="DEB_SENIOR")
    d = EventDetector()
    d.feed(b.snapshot())
    b.goal("home")
    b.start_clock()
    assert d.feed(b.snapshot(), resync=True) == ["clock_start"]
    b.goal("home")
    assert "goal_home" in d.feed(b.snapshot())              # after the re-baseline, events play again


# ---- D: hostile JSON is linear -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("raw", [
    b'"' + b'\\"' * 1_000_000,                                 # an unterminated string of escaped quotes (2 MB)
    b"[" * 2_000_000,                                          # 2 MB of nesting
    b'{"a":' * 400_000,
    b"[" * 65 + b"]" * 65,                                     # just over the depth limit, valid JSON otherwise
])
def test_hostile_json_is_a_quick_422(raw):
    t0 = time.perf_counter()
    with pytest.raises(SoundError) as ei:
        parse_json(raw)
    took = time.perf_counter() - t0
    assert ei.value.status == 422 and ei.value.code == "bad_board"
    assert took < 0.5, took


def test_json_at_the_depth_limit_is_accepted():
    assert parse_json(b"[" * 64 + b"]" * 64) == parse_json("[" * 64 + "]" * 64)


# ---- review fix: the worker never starts a command after its deadline -----------------------------------------------
def test_worker_takes_a_command_after_its_deadline_and_does_not_run_it(tmp_path):
    from stadionuhr.sound.service import _Cmd
    svc, _ = timed_service(tmp_path, threads=True)
    try:
        ran = []
        late = _Cmd(lambda: ran.append("late"), time.monotonic() - 1.0)       # queued directly: _call's removal path is bypassed
        fresh = _Cmd(lambda: ran.append("fresh"), time.monotonic() + 30.0)
        with svc._cv:
            svc._cmds.append(late)
            svc._cmds.append(fresh)
            svc._ensure_worker()
            svc._cv.notify()
        assert late.done.wait(3) and fresh.done.wait(3)
        assert ran == ["fresh"]                                              # only the one inside its deadline ran
        assert isinstance(late.error, SoundError) and late.error.status == 503
    finally:
        svc.close()
