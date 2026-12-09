"""Strict fakes for the sound tests: a player that records every command and simulates positions, a runner that only
answers calls it was told to expect, a manual clock, and tiny valid audio files. No mpv, pactl or systemctl is ever run."""

import io
import os
import wave

from stadionuhr.sound.player import TONE, Player, PlayerError, PlayerPos
from stadionuhr.updater import Result


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakePlayer(Player):
    """Strict: unknown voices, double starts, volumes outside 0..1 and commands to ended-and-stopped voices fail."""

    def __init__(self, clock, ok=True, default_dur_ms=10_000):
        self.clock, self.ok, self.default_dur = clock, ok, default_dur_ms
        self.voices, self.log, self.durations = {}, [], {}
        self.fail_start = False

    def available(self):
        return self.ok

    def start(self, voice_id, source, *, start_ms, end_ms, loop, volume, device):
        assert voice_id not in self.voices, f"double start {voice_id}"
        assert 0.0 <= volume <= 1.0, volume
        assert source == TONE or os.path.isfile(source), f"no such file {source}"
        assert start_ms >= 0 and (end_ms is None or end_ms > start_ms)
        if self.fail_start:
            raise PlayerError("boom")
        dur = self.durations.get(source, self.default_dur)
        self.voices[voice_id] = {"source": source, "start": start_ms, "end": end_ms, "loop": loop, "vol": volume,
                                 "paused": False, "pos": start_ms, "dur": dur, "ended": False, "device": device}
        self.log.append(("start", voice_id, os.path.basename(source), start_ms, end_ms, loop, device))

    def _v(self, voice_id):
        assert voice_id in self.voices, f"command for unknown voice {voice_id}"
        return self.voices[voice_id]

    def set_volume(self, voice_id, volume):
        assert 0.0 <= volume <= 1.0, volume
        self._v(voice_id)["vol"] = volume
        self.log.append(("volume", voice_id, round(volume, 3)))

    def pause(self, voice_id, paused):
        self._v(voice_id)["paused"] = paused
        self.log.append(("pause", voice_id, paused))

    def poll(self, voice_id):
        v = self._v(voice_id)
        return PlayerPos(v["pos"], v["dur"], v["ended"])

    def stop(self, voice_id):
        self._v(voice_id)
        del self.voices[voice_id]
        self.log.append(("stop", voice_id))

    def voice_ids(self):
        return [k for k, v in list(self.voices.items()) if not v["ended"]]

    def silence(self, voice_id, timeout):
        if voice_id not in self.voices:
            return True
        self.set_volume(voice_id, 0.0)
        self.pause(voice_id, True)
        return True

    def kill(self, voice_id):
        v = self.voices.get(voice_id)
        if v is not None:
            v["ended"] = v["killed"] = True
            self.log.append(("kill", voice_id))

    def advance(self, ms):
        """Time passes for the voices: the clock moves, positions follow, files end (or loop)."""
        self.clock.t += ms / 1000
        for v in self.voices.values():
            if v["paused"] or v["ended"]:
                continue
            v["pos"] += ms
            end = v["end"] if v["end"] is not None else v["dur"]
            if v["pos"] >= end:
                if v["loop"]:
                    v["pos"] = v["start"]
                else:
                    v["pos"], v["ended"] = end, True

    def started(self):
        return [e for e in self.log if e[0] == "start"]

    def playing(self):
        return {k: v for k, v in self.voices.items() if not v["ended"]}


class StrictRunner:
    """expect(args, rc, out) queues one call; any other call fails the test (same idea as tests/test_system.py)."""

    def __init__(self):
        self.queue, self.calls = [], []

    def expect(self, args, rc=0, out="", err=""):
        self.queue.append((list(args), rc, out, err))
        return self

    def __call__(self, args, timeout):
        self.calls.append(list(args))
        assert isinstance(args, list) and all(isinstance(a, str) for a in args), args
        assert timeout and timeout > 0
        assert self.queue, f"unexpected call {args}"
        want, rc, out, err = self.queue.pop(0)
        assert args == want, f"\n got  {args}\n want {want}"
        return Result(rc, out, err)

    def done(self):
        assert not self.queue, f"expected calls not made: {self.queue}"


def wav_bytes(ms=500, rate=8000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * (rate * ms // 1000))
    return buf.getvalue()


MP3 = b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" + b"\x00" * 64
OGG = b"OggS\x00\x02" + b"\x00" * 64
FLAC = b"fLaC\x00\x00\x00\x22" + b"\x00" * 64
M4A = b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00" + b"\x00" * 64
EXE = b"MZ\x90\x00" + b"\x00" * 64


# ---- a whole service on fakes -------------------------------------------------------------------------------------
def make_service(tmp_path, ok=True, sounds=("a", "b", "c", "d"), bluetooth=None):
    import random

    from stadionuhr.config import Config
    from stadionuhr.sound.library import Library
    from stadionuhr.sound.service import SoundService

    clock = FakeClock()
    player = FakePlayer(clock, ok)
    runner = StrictRunner()
    library = Library(tmp_path / "sounds", disk_free=lambda p: 10**10, probe=lambda p, e: 10_000)
    ids = {n: library.add_stream(f"{n}.wav", io.BytesIO(wav_bytes()))["id"] for n in sounds}
    svc = SoundService(tmp_path, Config(tmp_path), player=player, run=runner, clock=clock, start_thread=False,
                       library=library, rng=random.Random(1), bluetooth=bluetooth(clock) if bluetooth else None)
    svc.ids, svc.fake_player, svc.fake_clock, svc.runner = ids, player, clock, runner
    return svc


def tile(tid, sound_id=None, **kw):
    return {"id": tid, "label": kw.pop("label", tid), "sound_id": sound_id, **kw}


def board(tiles, playlists=(), events=None):
    return {"tiles": list(tiles), "playlists": [{"id": i, "name": i, "tile_ids": t, **({"mode": m} if m else {})}
                                                for i, t, m in playlists], "events": events or {}}


# ---- the real sound process with fake players (tests/test_sound_process.py) -----------------------------------------
# The daemon is started with ``--factory sound_fakes:build_proc``; ``fake-setup.json`` in the data folder says what to
# build. The player writes every silence, kill, start and stop with its CLOCK_MONOTONIC time (the same clock in every
# process) to ``fake-player.jsonl``, so a test can time MUSIK STOPP from outside. No mpv, pactl or systemctl is run.
PROC_HANG_S = 5.0


class ProcPlayer(FakePlayer):
    """Thread safe. Voices listed in ``hung`` block every IPC call (poll, volume, pause, silence) for PROC_HANG_S, like
    an mpv that stopped answering; ``kill`` ends the block at once (the socket closes when mpv dies)."""

    def __init__(self, logpath):
        import threading
        import time as _time
        super().__init__(lambda: _time.monotonic())
        self.mu = threading.RLock()
        self.hung, self.killed_ev, self.logpath = set(), {}, logpath

    def _rec(self, ev, vid):
        import json as _json
        import time as _time
        with self.mu, open(self.logpath, "a") as f:
            f.write(_json.dumps({"ev": ev, "vid": vid, "t": _time.monotonic()}) + "\n")

    def _block(self, vid):
        import threading
        if vid in self.hung:
            self.killed_ev.setdefault(vid, threading.Event()).wait(PROC_HANG_S)

    def start(self, voice_id, *a, **kw):
        with self.mu:
            super().start(voice_id, *a, **kw)
        self._rec("start", voice_id)

    def poll(self, voice_id):
        self._block(voice_id)
        with self.mu:
            return super().poll(voice_id)

    def set_volume(self, voice_id, volume):
        self._block(voice_id)
        with self.mu:
            super().set_volume(voice_id, volume)

    def pause(self, voice_id, paused):
        self._block(voice_id)
        with self.mu:
            super().pause(voice_id, paused)

    def voice_ids(self):
        with self.mu:
            return super().voice_ids()

    def silence(self, voice_id, timeout):
        self._block(voice_id)
        with self.mu:
            if voice_id not in self.voices or self.voices[voice_id].get("killed"):
                return True
            self.voices[voice_id]["vol"], self.voices[voice_id]["paused"] = 0.0, True
        self._rec("silence", voice_id)
        return True

    def kill(self, voice_id):
        import threading
        with self.mu:
            super().kill(voice_id)
        self.killed_ev.setdefault(voice_id, threading.Event()).set()
        self._rec("kill", voice_id)

    def stop(self, voice_id):
        with self.mu:
            super().stop(voice_id)
        self._rec("stop", voice_id)


def build_proc(data_dir):
    """The factory for the sound process under test: a SoundService on ProcPlayer, a library with sounds a and b, a
    board (songs, a looping effect, goal and penalty playlists) and a few test-only requests (``t_*``)."""
    import json as _json
    import threading
    import time as _time
    from pathlib import Path

    from stadionuhr.sound.library import Library
    from stadionuhr.sound.service import SoundService
    from stadionuhr.sound.settings import SoundSettings

    data_dir = Path(data_dir)
    setup = _json.loads((data_dir / "fake-setup.json").read_text())
    _time.sleep(setup.get("slow_start_s", 0))                 # Python starting from an SD card: no hello for a while
    player = ProcPlayer(str(data_dir / "fake-player.jsonl"))

    class Settings(SoundSettings):
        def update(self, key, fn, default=None):
            _time.sleep(setup.get("slow_save_s", 0))          # a slow SD card: fsync takes seconds
            return super().update(key, fn, default)

    class Svc(SoundService):
        def lock_music(self, on_silent=None):
            marker = data_dir / "t-lock-error"            # one MUSIK STOPP fails inside the sound process
            if marker.exists():
                marker.unlink()
                raise RuntimeError("lock failed (test)")
            return super().lock_music(on_silent)

        def _op_t_slow(self, a, blob, fds):              # a slow admin request (systemctl, SD card): sleeps on its thread
            _time.sleep(float(a.get("s", 1.0)))
            return {"slept": a.get("s", 1.0)}

        def _op_t_hang(self, a, blob, fds):
            ids = player.voice_ids()
            player.hung.update(ids if a.get("which") == "all" else ids[:1])
            return {"hung": sorted(player.hung)}

        def _op_t_unhang(self, a, blob, fds):              # the hung voices answer again (the worker goes on)
            with player.mu:
                ids, player.hung = sorted(player.hung), set()
            for v in ids:
                player.killed_ev.setdefault(v, threading.Event()).set()
            return {"unhung": ids}

        def _op_t_voices(self, a, blob, fds):
            with player.mu:
                return {k: {"paused": v["paused"], "vol": v["vol"], "ended": v["ended"]} for k, v in player.voices.items()}

        def _op_t_spin(self, a, blob, fds):
            end = _time.monotonic() + float(a.get("s", 1.0))
            n = 0
            while _time.monotonic() < end:                     # pure Python: holds this process's GIL
                n += 1
            return {"spins": n}

        def _op_t_started(self, a, blob, fds):
            return [e[2] for e in player.started()]

        def _op_t_child(self, a, blob, fds):
            import subprocess
            cmd = ["sh", "-c", "trap '' TERM; sleep 60"] if a.get("ignore_term") else ["sleep", "60"]   # hung: only SIGKILL
            return {"pid": subprocess.Popen(cmd, stdin=subprocess.DEVNULL).pid}

        def _op_t_pid(self, a, blob, fds):
            import os
            return {"pid": os.getpid(), "threads": [t.name for t in threading.enumerate()]}

    lib = Library(data_dir / "sounds", disk_free=lambda p: 10**10, probe=lambda p, e: 10_000)
    ids = {}
    for n in ("a", "b"):
        found = lib.find_by_name(f"{n}.wav")
        ids[n] = found["id"] if found else lib.add_stream(f"{n}.wav", io.BytesIO(wav_bytes()))["id"]
    svc = Svc(data_dir, Settings(data_dir), player=player, run=StrictRunner(), library=lib)
    if not (data_dir / "soundboard.json").exists():
        svc.put_board(board([tile("song", ids["a"]), tile("song2", ids["b"]),
                             tile("fx", ids["b"], kind="effect", music_bed="none", loop=True),
                             tile("pen", ids["b"], kind="effect", music_bed="none")],
                            [("pg", ["song2"], "cycle"), ("pp", ["pen"], "cycle")],
                            {"goal_home": {"playlist_id": "pg", "auto": True},
                             "penalty_home": {"playlist_id": "pp", "auto": True}}))
    return svc


# ---- helpers for tests that run the real sound process ----------------------------------------------------------------
def wait_for(cond, timeout, step=0.01):
    import time as _time
    end = _time.monotonic() + timeout
    while _time.monotonic() < end:
        if cond():
            return True
        _time.sleep(step)
    return cond()


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:                                   # a zombie counts as gone
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] != "Z"
    except OSError:
        return False


def group_members(pgid):
    out = []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/stat") as f:
                    fields = f.read().split(")")[-1].split()
                if int(fields[2]) == pgid and fields[0] != "Z":
                    out.append(int(d))
            except (OSError, ValueError, IndexError):
                pass
    return out


def saved_lock(path):
    """The content of ``sound-lock.json`` in ``path``, or None while it does not exist yet. The server writes it on a
    thread (os.replace, so it is never half written): a test that polls it must not fail on a first save that has not
    landed yet (issue #272: a 2 s save raced the poll and raised FileNotFoundError at the first look)."""
    import json as _json
    try:
        return _json.loads((path / "sound-lock.json").read_text())
    except FileNotFoundError:
        return None


def player_log(path):
    import json as _json
    p = path / "fake-player.jsonl"
    return [_json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
