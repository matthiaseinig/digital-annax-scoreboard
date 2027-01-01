"""The threads inside the sound process (docs/SOUND.md, Isolation): a hung mpv or a slow systemctl must not delay the
service's snapshot, its listener or an engine-like step loop, and MUSIK STOPP stays quick. Here the service runs in
this process (direct mode); the process boundary itself is tested in tests/test_sound_process.py.

These run the real worker threads with the wall clock and deliberately slow fakes: IPC that blocks 2 s, systemctl
restart that takes 3 s. Every service is closed at the end (no thread is left behind)."""
import io
import threading
import time

from sound_fakes import FakePlayer, board, tile, wav_bytes

from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.sound.library import Library
from stadionuhr.sound.service import SoundService
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.updater import Result

FAST_S = 0.005          # engine.state(), snapshot() and the listener must answer within 5 ms
HANG_S = 2.0


class Wall:
    t = 0.0

    def __call__(self):
        return time.monotonic()


class HungPlayer(FakePlayer):
    """A FakePlayer that is safe across threads; while ``hung`` is set every IPC call (poll, volume, pause) blocks
    HANG_S, like an mpv that stopped answering. Records when each voice was last set to silence or paused."""

    def __init__(self, clock):
        super().__init__(clock)
        self.hung = threading.Event()
        self.mu = threading.Lock()
        self.ipc_calls = 0
        self.silent_at = {}

    def _block(self):
        self.ipc_calls += 1
        if self.hung.is_set():
            time.sleep(HANG_S)

    def start(self, *a, **kw):
        with self.mu:
            return super().start(*a, **kw)

    def poll(self, voice_id):
        self._block()
        with self.mu:
            return super().poll(voice_id)

    def set_volume(self, voice_id, volume):
        self._block()
        with self.mu:
            super().set_volume(voice_id, volume)
            if volume == 0.0:
                self.silent_at.setdefault(voice_id, time.monotonic())

    def pause(self, voice_id, paused):
        self._block()
        with self.mu:
            super().pause(voice_id, paused)
            if paused:
                self.silent_at.setdefault(voice_id, time.monotonic())

    def stop(self, voice_id):
        with self.mu:
            super().stop(voice_id)
            self.silent_at.setdefault(voice_id, time.monotonic())


class Runner:
    """Every external command answers at once. Thread safe, records every call."""

    def __init__(self):
        self.calls, self.mu = [], threading.Lock()

    def __call__(self, args, timeout):
        assert isinstance(args, list) and timeout > 0
        with self.mu:
            self.calls.append(list(args))
        return Result(0, "", "")


def make(tmp_path, runner=None):
    lib = Library(tmp_path / "sounds", disk_free=lambda p: 10**10, probe=lambda p, e: 10_000)
    ids = {n: lib.add_stream(f"{n}.wav", io.BytesIO(wav_bytes()))["id"] for n in "ab"}
    clock = Wall()
    player = HungPlayer(clock)
    svc = SoundService(tmp_path, Config(tmp_path), player=player, run=runner or Runner(), clock=clock, library=lib)
    svc.put_board(board([tile("song", ids["a"]), tile("song2", ids["b"]),
                         tile("fx", ids["b"], kind="effect", music_bed="none", loop=True)]))
    return svc, player


def worst(fn, n=40):
    out = 0.0
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        out = max(out, time.perf_counter() - t0)
        time.sleep(0.002)
    return out


def wait_for(cond, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.005)
    return cond()


def test_hung_player_never_delays_engine_state_the_snapshot_or_the_listener(tmp_path):
    svc, player = make(tmp_path)
    engine = Engine(MockTransport(), Scoreboard())
    svc.attach(engine)
    try:
        svc.play_tile("song")
        player.hung.set()
        n = player.ipc_calls
        assert wait_for(lambda: player.ipc_calls > n, 1.0)          # the worker is now inside a 2 s IPC call
        # One scheduler stall of a loaded machine alone is longer than FAST_S, so that bound has to hold in one of three
        # rounds; a call that waits for the hung player takes about HANG_S and fails the first round it happens in.
        rounds = []
        for _ in range(3):
            t_state = worst(engine.state)
            t_snap = worst(svc.snapshot)
            t_pub = worst(lambda: engine._publish({"type": "state", "state": engine.board.snapshot()}))
            engine.board.goal("home")
            t_goal = worst(lambda: engine._publish({"type": "state", "state": engine.board.snapshot()}), n=5)
            print(f"\n hung mpv: engine.state {t_state * 1000:.2f} ms, snapshot {t_snap * 1000:.2f} ms, "
                  f"listener {t_pub * 1000:.2f} ms, listener with a change {t_goal * 1000:.2f} ms (worst)")
            rounds.append(max(t_state, t_snap, t_pub, t_goal))
            assert rounds[-1] < HANG_S / 4, "a call waited for the hung player"
            if rounds[-1] < FAST_S:
                break
        assert rounds[-1] < FAST_S, f"slower than {FAST_S} s in every round: {rounds}"
        assert engine.state()["sound"]["music"]["tile_id"] == "song"
    finally:
        player.hung.clear()
        svc.close()


def test_engine_step_loop_keeps_its_timing_while_the_player_hangs(tmp_path):
    svc, player = make(tmp_path)
    engine = Engine(MockTransport(), Scoreboard())
    svc.attach(engine)
    try:
        svc.play_tile("song")
        svc.play_tile("fx")
        player.hung.set()
        steps, t_start = [], time.monotonic()
        for i in range(20):                                          # the engine loop: step, publish, 50 ms
            t0 = time.perf_counter()
            engine.step()
            if i % 5 == 0:
                engine.board.goal("home")
            engine._publish({"type": "state", "state": engine.state()})
            steps.append(time.perf_counter() - t0)
            time.sleep(0.05)
        total = time.monotonic() - t_start
        print(f"\n hung mpv: engine step+publish worst {max(steps) * 1000:.2f} ms, 20 steps took {total:.3f} s")
        assert max(steps) < FAST_S
        assert total < 20 * 0.05 + 0.25
    finally:
        player.hung.clear()
        svc.close()


def test_musik_stopp_silences_music_within_half_a_second(tmp_path):
    svc, player = make(tmp_path, Runner())
    engine = Engine(MockTransport(), Scoreboard())
    svc.attach(engine)
    try:
        svc.play_tile("song")
        svc.play_tile("fx")
        music = [v.id for v in svc.mixer.voices if v.layer == "music"]
        t0 = time.monotonic()
        r = svc.lock_music()
        t_call = time.monotonic() - t0
        silenced = wait_for(lambda: all(v in player.silent_at for v in music), 0.5)
        t_silent = max(player.silent_at.get(v, 1e9) for v in music) - t0
        t_snap = worst(svc.snapshot)
        print(f"\n lock_music returned in {t_call * 1000:.1f} ms, music silent after "
              f"{t_silent * 1000:.0f} ms, snapshot {t_snap * 1000:.2f} ms (worst)")
        assert r["ok"] is True and r["locked"] is True
        assert t_call < 0.1 and silenced and t_silent <= 0.5 and t_snap < FAST_S
        assert svc.snapshot()["locked"] is True
    finally:
        svc.close()


def test_close_leaves_no_sound_thread_behind(tmp_path):
    svc, player = make(tmp_path)
    svc.attach(Engine(MockTransport(), Scoreboard()))
    svc.play_tile("song")
    svc.close()
    assert [t.name for t in threading.enumerate() if t.name.startswith("sound-")] == []
    assert player.voices == {}
