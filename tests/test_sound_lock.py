"""MUSIK STOPP has exactly one owner, the server (sound/client.py; docs/SOUND.md, "MUSIK STOPP" and "Isolation").

The real sound process (python -m stadionuhr.sound.daemon) with fake players (sound_fakes.build_proc): the spawn race,
rapid MUSIK STOPP / MUSIK START taps, a failing lock, operator commands next to slow admin requests, requests that were
answered 503 and must never run later, close() with a stuck writer, a server that dies with a hung voice, MUSIK STOPP
while the process is still starting, and the lock file the server owns.

No mpv, pactl or systemctl is run (the Bluetooth mute is a recorder). Every client is closed and its process group is
checked to be gone."""
import json
import os
import random
import select
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from sound_fakes import alive, group_members, player_log, saved_lock, wait_for

from stadionuhr.sound import client as client_mod
from stadionuhr.sound.client import SoundClient
from stadionuhr.sound.errors import SoundError
from stadionuhr.state import Scoreboard

TESTS = str(Path(__file__).resolve().parent)
ROOT = str(Path(__file__).resolve().parents[1])
FACTORY = "sound_fakes:build_proc"


@pytest.fixture
def make(tmp_path):
    made = []

    def factory(path=None, start=True, client_kw=None, **setup):
        path = path or tmp_path
        path.mkdir(parents=True, exist_ok=True)
        (path / "fake-setup.json").write_text(json.dumps(setup))
        stops: list = []
        kw = {"ping_every": 0.2, "ping_timeout": 1.0, **(client_kw or {})}
        c = SoundClient(path, factory=FACTORY, env={"PYTHONPATH": TESTS}, bt_silence=lambda: stops.append(1), **kw)
        c.bt_silences = stops
        made.append(c)
        if start:
            c.start()
            assert wait_for(lambda: c.up, 20), "sound process did not start"
        return c

    yield factory
    pids = []
    for c in made:
        pids += [g for g in (c.pid,) if g]
        c.close()
    for pid in pids:
        assert wait_for(lambda p=pid: not alive(p) and not group_members(p), 5), f"sound process {pid} left behind"


def daemon_locked(c):
    return c.request("status").json()["locked"]


def goal_snapshots():
    b = Scoreboard()
    first = b.snapshot()
    b.goal("home")
    return first, b.snapshot()


# ---- finding 1: the spawn race -----------------------------------------------------------------------------------------
def test_lock_while_a_slow_spawn_runs_ends_locked_and_nothing_plays(make, monkeypatch):
    c = make(start=False)
    built = threading.Event()
    real = subprocess.Popen

    def slow_popen(args, **kw):                      # the arguments ("unlocked") are built, the process is not there yet
        built.set()
        time.sleep(0.6)
        return real(args, **kw)

    monkeypatch.setattr(client_mod.subprocess, "Popen", slow_popen)
    c.start()
    assert built.wait(5)
    t0 = time.monotonic()
    assert c.request("lock").json()["locked"] is True
    assert time.monotonic() - t0 < 0.3                # MUSIK STOPP never waits for a spawn
    assert c.snapshot()["locked"] is True
    assert wait_for(lambda: c.up, 20)
    monkeypatch.setattr(client_mod.subprocess, "Popen", real)
    assert wait_for(lambda: daemon_locked(c) is True, 2)          # the sound process itself is locked (state sync)
    with pytest.raises(SoundError) as ei:
        c.request("play", {"tile_id": "song"})
    assert ei.value.status == 423
    for st in goal_snapshots():                                  # an automatic event: refused by the sound process
        c.on_engine_event({"type": "state", "state": st})
    time.sleep(0.5)
    assert c.request("t_started").json() == []
    assert daemon_locked(c) is True and c.snapshot()["locked"] is True


# ---- rapid taps: the last tap wins, in the server, in the sound process and in the file ------------------------------
@pytest.mark.parametrize("gap", ["0-2ms", "150ms"])
def test_rapid_unlock_lock_taps_end_in_the_last_tap_everywhere(make, tmp_path, gap):
    c = make()
    rng = random.Random(11)
    fast = gap == "0-2ms"
    want = False
    for _run in range(40):
        if not c.snapshot()["locked"]:
            c.request("play", {"tile_id": "song"})
        taps = [rng.choice(["lock", "unlock"]) for _ in range(4 if fast else 2)]
        for op in taps:
            c.request(op)
            time.sleep(rng.uniform(0, 0.002) if fast else 0.15)
        want = taps[-1] == "lock"
        assert c.snapshot()["locked"] is want
        assert wait_for(lambda w=want: daemon_locked(c) is w, 2), (taps, daemon_locked(c))
        if want:                                                 # locked: nothing is audible
            voices = c.request("t_voices").json()
            assert all(v["ended"] or (v["paused"] and v["vol"] == 0.0) for v in voices.values()), voices
    time.sleep(0.05)
    assert daemon_locked(c) is want and c.snapshot()["locked"] is want
    assert wait_for(lambda: saved_lock(tmp_path) == {"locked": want}, 2)


def test_concurrent_taps_end_in_the_same_state_in_server_process_and_file(make, tmp_path):
    c = make()
    rng = random.Random(5)
    for _run in range(40):
        taps = [rng.choice(["lock", "unlock"]) for _ in range(4)]
        threads = []
        for op in taps:
            t = threading.Thread(target=c.request, args=(op,))
            threads.append(t)
            t.start()
            time.sleep(rng.uniform(0, 0.002))
        for t in threads:
            t.join(5)
        want = c.snapshot()["locked"]                            # whichever tap took the server's mutex last
        assert wait_for(lambda w=want: daemon_locked(c) is w, 2), taps
        assert wait_for(lambda w=want: saved_lock(tmp_path) == {"locked": w}, 2)


def test_the_sound_process_applies_only_the_newest_sequence(make):
    c = make()
    c.request("lock")
    c.request("unlock")
    p, _gen = c._send_req("lock", {"seq": 1, "locked": True}, b"", (), None)    # older than what it applied
    assert p.done.wait(2) and p.error is None
    assert json.loads(p.blob)["stale"] is True
    assert daemon_locked(c) is False and c.snapshot()["locked"] is False


# ---- finding 5 and 6: a lock that fails ---------------------------------------------------------------------------------
def test_an_error_reply_to_musik_stopp_kills_the_group_respawns_locked_and_mutes_bluetooth(make, tmp_path):
    c = make()
    c.request("play", {"tile_id": "song"})
    pid = c.pid
    child = c.request("t_child").json()["pid"]                  # stands for an mpv voice
    (tmp_path / "t-lock-error").write_text("")
    t0 = time.monotonic()
    r = c.request("lock").json()
    took = time.monotonic() - t0
    print(f"\n MUSIK STOPP answered with an error: process group killed, answered after {took * 1000:.0f} ms")
    assert r["ok"] is True and r["locked"] is True and took < 0.5
    assert not alive(pid) and not alive(child) and not group_members(pid)
    assert wait_for(lambda: c.bt_silences == [1], 2)           # the phone stream is outside the group: muted
    assert wait_for(lambda: c.pid not in (None, pid) and c.up, 10)
    assert daemon_locked(c) is True and c.snapshot()["locked"] is True
    with pytest.raises(SoundError) as ei:
        c.request("play", {"tile_id": "song"})
    assert ei.value.status == 423


def test_a_confirmed_musik_stopp_does_not_touch_bluetooth(make):
    c = make()
    c.request("play", {"tile_id": "song"})
    pid = c.pid
    c.request("lock")
    time.sleep(0.2)
    assert c.pid == pid and c.bt_silences == []


# ---- finding 4: operator commands never wait behind admin requests; a 503 is never executed later --------------------
def test_slow_admin_requests_never_delay_play_stop_and_musik_stopp(make):
    c = make()
    done = []
    admin = [threading.Thread(target=lambda: done.append(c.request("t_slow", {"s": 1.5}, timeout=5).json()))
             for _ in range(4)]
    for t in admin:
        t.start()
    time.sleep(0.2)                                              # the admin pool is full now
    t0 = time.monotonic()
    assert c.request("play", {"tile_id": "song"}, timeout=1.0).json()["ok"] is True
    t_play = time.monotonic() - t0
    t0 = time.monotonic()
    assert c.request("stop").json()["ok"] is True
    t_stop = time.monotonic() - t0
    t0 = time.monotonic()
    c.request("lock")
    c.request("unlock")
    t_lock = time.monotonic() - t0
    print(f"\n with 4 slow admin requests: play {t_play * 1000:.0f} ms, stop {t_stop * 1000:.0f} ms, "
          f"lock+unlock {t_lock * 1000:.0f} ms")
    assert t_play < 0.3 and t_stop < 0.3 and t_lock < 0.3
    for t in admin:
        t.join(5)
    assert len(done) == 4


def test_requests_answered_503_are_never_executed_later_by_the_sound_process(make):
    c = make(client_kw={"ping_timeout": 3.0})
    pid = c.pid
    os.kill(pid, signal.SIGSTOP)                                 # the sound process reads nothing for a while
    try:
        for op, args in (("play", {"tile_id": "song"}), ("play_event", {"event": "goal_home"}),
                         ("volume", {"master": 0.1})):           # volume applies without the worker: only the
            t0 = time.monotonic()                                # sound process's own deadline check stops it
            with pytest.raises(SoundError) as ei:
                c.request(op, args, timeout=0.3)
            assert ei.value.status == 503 and time.monotonic() - t0 < 0.45
    finally:
        time.sleep(0.2)
        os.kill(pid, signal.SIGCONT)                             # now it reads the requests: they expired
    time.sleep(0.8)
    assert c.pid == pid                                          # the same process (no restart hid anything)
    assert c.request("t_started").json() == []
    assert c.request("status").json()["volume"]["master"] == 0.8


def test_a_play_answered_503_while_the_worker_hangs_never_starts_when_it_recovers(make):
    c = make(client_kw={"ping_timeout": 3.0})
    c.request("play", {"tile_id": "song"})
    first = c.request("t_started").json()
    c.request("t_hang", {"which": "all"})
    time.sleep(0.2)                                              # the sound worker is stuck in the voice's IPC now
    t0 = time.monotonic()
    with pytest.raises(SoundError) as ei:                        # taken by the operator thread in time, but the
        c.request("play", {"tile_id": "song2"}, timeout=0.4)     # worker cannot start it before the deadline
    assert ei.value.status == 503 and time.monotonic() - t0 < 0.55
    time.sleep(0.2)
    c.request("t_unhang")                                        # the worker goes on (before API_WAIT_S ran out)
    time.sleep(0.8)
    assert c.request("t_started").json() == first                # song2 never started


# ---- finding 3: close() never hangs ---------------------------------------------------------------------------------------
def test_close_with_a_writer_stuck_in_a_3mb_frame_returns_quickly_and_leaves_no_process(make):
    c = make(client_kw={"ping_timeout": 10.0})
    pid = c.pid
    child = c.request("t_child").json()["pid"]
    os.kill(pid, signal.SIGSTOP)                                 # stops reading: the socket fills up

    def big():
        try:
            c.request("put_board", None, b" " * 3_000_000, timeout=10)
        except SoundError:
            pass

    threading.Thread(target=big, daemon=True).start()
    time.sleep(0.3)                                              # the writer is stuck in sendall now
    t0 = time.monotonic()
    closer = threading.Thread(target=c.close, daemon=True)
    closer.start()
    closer.join(5)
    took = time.monotonic() - t0
    try:
        print(f"\n close() with a writer stuck in a 3 MB frame: returned after {took * 1000:.0f} ms")
        assert not closer.is_alive() and took < 2.0
        assert wait_for(lambda: not alive(pid) and not alive(child) and not group_members(pid), 1)
    finally:
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def test_close_of_a_healthy_process_is_quick(make):
    c = make()
    c.request("play", {"tile_id": "song"})
    pid = c.pid
    t0 = time.monotonic()
    c.close()
    took = time.monotonic() - t0
    print(f"\n close() of a healthy sound process: {took * 1000:.0f} ms")
    assert took < 2.0 and not alive(pid) and not group_members(pid)


# ---- finding 7: the server dies, the sound process takes its voices with it ------------------------------------------
HELPER = r'''
import json, sys, time
from stadionuhr.sound.client import SoundClient
c = SoundClient(sys.argv[1], factory="sound_fakes:build_proc", env={"PYTHONPATH": sys.argv[2]}, bt_silence=lambda: None)
c.start()
end = time.monotonic() + 20
while not c.up and time.monotonic() < end:
    time.sleep(0.02)
c.request("play", {"tile_id": "song"})
child = c.request("t_child", {"ignore_term": True}).json()["pid"]
print(json.dumps({"daemon": c.pid, "child": child}), flush=True)
time.sleep(60)
'''


def test_a_server_killed_with_sigkill_leaves_no_orphan_voice(tmp_path):
    (tmp_path / "fake-setup.json").write_text("{}")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((ROOT, TESTS))}
    helper = subprocess.Popen([sys.executable, "-c", HELPER, str(tmp_path), TESTS], stdout=subprocess.PIPE,
                              stdin=subprocess.DEVNULL, env=env, start_new_session=True)
    daemon = child = None
    try:
        ready, _, _ = select.select([helper.stdout], [], [], 25)
        assert ready, "helper server did not start"
        info = json.loads(helper.stdout.readline())
        daemon, child = info["daemon"], info["child"]
        assert alive(daemon) and alive(child) and child in group_members(daemon)
        os.kill(helper.pid, signal.SIGKILL)                      # the server crashes (outside systemd: nobody cleans up)
        helper.wait(5)
        t0 = time.monotonic()
        gone = wait_for(lambda: not alive(daemon) and not alive(child) and not group_members(daemon), 3)
        print(f"\n server SIGKILL with a voice that ignores SIGTERM: group gone after {(time.monotonic() - t0) * 1000:.0f} ms")
        assert gone
    finally:
        for pg in (daemon, helper.pid):
            if pg:
                try:
                    os.killpg(pg, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
        helper.stdout.close()
        if helper.poll() is None:
            helper.kill()
            helper.wait(5)


# ---- finding 8: MUSIK STOPP while the process is still starting -----------------------------------------------------------
def test_musik_stopp_during_startup_does_not_grow_the_backoff_and_the_hello_sync_locks(make):
    c = make(start=False, slow_start_s=1.5)
    c.start()
    assert wait_for(lambda: c.pid is not None, 5)
    for _ in range(3):
        t0 = time.monotonic()
        assert c.request("lock").json()["locked"] is True
        assert time.monotonic() - t0 < 0.3
        time.sleep(0.3)
    assert not c.up                                              # still no hello
    assert wait_for(lambda: c.up, 20)
    assert c.restarts == 0 and len(c._restarts) == 1
    assert wait_for(lambda: daemon_locked(c) is True, 2)


# ---- the server owns the lock and its file ----------------------------------------------------------------------------------
def test_the_server_saves_the_lock_and_a_new_server_lifts_it(make, tmp_path):
    """Issue #372: no key sets MUSIK STOPP any more, so a saved one is lifted at the next start (and the file says so)."""
    c = make()
    c.request("lock")
    assert wait_for(lambda: saved_lock(tmp_path) == {"locked": True}, 2)
    settings = tmp_path / "sound-settings.json"
    if settings.exists():                                        # the sound process never saves the lock
        assert "locked" not in (json.loads(settings.read_text()).get("sound") or {})
    c.close()
    c2 = make(path=tmp_path)
    assert c2.snapshot()["locked"] is False and daemon_locked(c2) is False
    assert saved_lock(tmp_path) == {"locked": False}


def test_the_legacy_saved_lock_is_lifted(make, tmp_path):
    (tmp_path / "sound-settings.json").write_text(json.dumps({"sound": {"locked": True}}))
    c = make()
    assert c.snapshot()["locked"] is False and daemon_locked(c) is False     # issue #372


def test_a_failed_save_keeps_the_lock_in_memory_and_says_so(make):
    c = make()

    def full(value):
        raise OSError(28, "No space left on device")

    c._write_lock_file = full
    r = c.request("lock").json()
    assert r["ok"] is True and r["locked"] is True and r["persisted"] is False and r["warning"]
    assert c.snapshot()["locked"] is True and daemon_locked(c) is True


def test_a_slow_save_never_delays_the_silence_or_the_next_tap(make, tmp_path):
    c = make()
    real = c._write_lock_file

    def slow(value):
        time.sleep(2.0)
        real(value)

    c._write_lock_file = slow
    c.request("play", {"tile_id": "song"})
    vid = min(c.request("t_voices").json())
    t0 = time.monotonic()
    r = c.request("lock").json()
    t_lock = time.monotonic() - t0
    silent = [e["t"] - t0 for e in player_log(tmp_path) if e["ev"] == "silence" and e["vid"] == vid and e["t"] >= t0]
    t0 = time.monotonic()
    c.request("unlock")
    t_unlock = time.monotonic() - t0
    print(f"\n slow save (2 s) in the server: silent after {silent[0] * 1000:.0f} ms, lock answered after "
          f"{t_lock:.2f} s, the next tap after {t_unlock:.2f} s")
    assert silent and silent[0] < 0.5 and r == {"ok": True, "locked": True}
    assert t_lock < 1.3 and t_unlock < 1.3
    assert daemon_locked(c) is False
    assert wait_for(lambda: saved_lock(tmp_path) == {"locked": False}, 6)


def test_a_first_save_that_lands_after_both_answers_is_polled_until_it_lands(make, tmp_path, monkeypatch):
    """Issue #272, made deterministic: the first save is held until MUSIK STOPP and MUSIK START have both been answered,
    so the file does not exist yet when the test looks. Looking must say "not yet" (the old inline read raised
    FileNotFoundError here, about 1 run in 4 of the slow-save test above), and the newest state must land after it."""
    monkeypatch.setattr(client_mod, "PERSIST_WAIT_S", 0.2)     # the answers stop waiting for the save sooner
    c = make()
    real = c._write_lock_file
    gate = threading.Event()
    written: list = []

    def held(value):
        assert gate.wait(10)
        real(value)
        written.append(value)

    c._write_lock_file = held
    try:
        assert c.request("lock").json() == {"ok": True, "locked": True}
        c.request("unlock")
        assert daemon_locked(c) is False and c.snapshot()["locked"] is False
        assert saved_lock(tmp_path) is None and written == []          # both answered, nothing saved yet
        assert not wait_for(lambda: saved_lock(tmp_path) == {"locked": False}, 0.3)
    finally:
        gate.set()
    # ``written`` is appended after the file is in place (#459): wait for both, not for the file alone
    assert wait_for(lambda: written[-1:] == [False] and saved_lock(tmp_path) == {"locked": False}, 8)
    assert len(written) <= 2               # the newest state is the last one saved
