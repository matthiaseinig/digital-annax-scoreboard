"""The real separate sound process (python -m stadionuhr.sound.daemon) with fake players (sound_fakes.build_proc):
spawn, ping, requests, the HTTP API through it, watchdog restarts, MUSIK STOPP with a hung voice and with a hung
process, and the server's asyncio loop staying responsive while the sound process is busy, parsing hostile JSON or hung.

No mpv, pactl or systemctl is run. Every client is closed and its process group is checked to be gone."""
import asyncio
import io
import itertools
import json
import os
import signal
import statistics
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sound_fakes import MP3, alive, group_members, player_log, saved_lock, wait_for, wav_bytes

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.sound import client as client_mod
from stadionuhr.sound.client import SoundClient
from stadionuhr.sound.errors import SoundError
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

TESTS = str(Path(__file__).resolve().parent)
FACTORY = "sound_fakes:build_proc"
LOCAL = ("127.0.0.1", 5000)
MAX_GAP_S = 0.020
BYSTANDER = """import select, sys, time
worst, last = 0.0, time.perf_counter()
print(flush=True)
while not select.select([sys.stdin], [], [], 0.005)[0]:
    now = time.perf_counter()
    worst, last = max(worst, now - last - 0.005), now
print(worst)
"""


@pytest.fixture
def make(tmp_path):
    made = []

    def factory(path=None, start=True, **setup):
        path = path or tmp_path
        path.mkdir(parents=True, exist_ok=True)
        (path / "fake-setup.json").write_text(json.dumps(setup))
        stops: list = []
        c = SoundClient(path, factory=FACTORY, env={"PYTHONPATH": TESTS}, ping_every=0.2, ping_timeout=1.0,
                        bt_silence=lambda: stops.append(1))       # never pactl in a test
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


def test_spawn_ping_request_and_close_leave_no_process(make):
    c = make()
    pid = c.pid
    assert pid and alive(pid) and group_members(pid) == [pid]          # own process group
    assert c.request("t_pid").json()["pid"] == pid
    assert c.request("status").json()["locked"] is False
    assert [t["id"] for t in c.request("board").json()["tiles"]] == ["song", "song2", "fx", "pen"]
    with pytest.raises(SoundError) as ei:
        c.request("play", {"tile_id": "nope"})
    assert ei.value.status == 404 and ei.value.code == "not_found"
    with pytest.raises(SoundError) as ei:
        c.request("no_such_op")
    assert ei.value.code == "bad_op"
    assert wait_for(lambda: c.snapshot()["available"] is True and c.snapshot()["error"] is None, 2)
    c.close()
    assert wait_for(lambda: not alive(pid), 3)


def test_the_http_api_goes_through_the_sound_process(make, tmp_path):
    c = make(start=False)
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, "captures", sound=c)
    with TestClient(app, client=LOCAL) as http:
        assert wait_for(lambda: c.up, 20)
        assert http.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        assert http.post("/api/sound/play", json={"tile_id": "song"}).json() == {"ok": True, "tile_id": "song"}
        assert wait_for(lambda: http.get("/api/sound/status").json()["music"]["tile_id"] == "song", 2)
        assert wait_for(lambda: engine.state()["sound"]["music"]["tile_id"] == "song", 2)
        # E: the new volume is in the snapshot right away (pushed, not waiting for a tick)
        assert http.post("/api/sound/volume", json={"master": 0.3}).json() == {"master": 0.3, "music": 1.0}
        assert wait_for(lambda: http.get("/api/sound/status").json()["volume"]["master"] == 0.3, 0.5)
        # uploads: the files are handed over as open file descriptors
        r = http.post("/api/sound/library/upload", files=[("files", ("one.mp3", MP3, "audio/mpeg")),
                                                          ("files", ("x.wav", wav_bytes(), "audio/wav"))])
        assert r.status_code == 200 and [a["name"] for a in r.json()["added"]] == ["one.mp3", "x.wav"]
        sid = r.json()["added"][0]["id"]
        f = http.get(f"/api/sound/library/{sid}/file")
        assert f.status_code == 200 and f.content == MP3 and f.headers["content-type"] == "audio/mpeg"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("d/z.mp3", MP3)
        r = http.post("/api/sound/library/zip", files={"file": ("p.zip", buf.getvalue(), "application/zip")})
        assert [a["name"] for a in r.json()["added"]] == ["z.mp3"]
        assert {s["name"] for s in http.get("/api/sound/library").json()["sounds"]} >= {"one.mp3", "x.wav", "z.mp3"}
        # board JSON is parsed in the sound process only
        board = http.get("/api/sound/board").json()
        board["tiles"][0]["label"] = "Neu"
        assert http.put("/api/sound/board", json=board).json()["tiles"][0]["label"] == "Neu"
        assert http.put("/api/sound/board", content=b"{nope").status_code == 422
        assert http.put("/api/sound/board", content=b"[" * 100_000).status_code == 422
        assert http.put("/api/sound/board", content=b"x" * (2 * 1024 * 1024 + 1)).status_code == 413
        assert http.post("/api/sound/board/import", content=b"[]").status_code == 422
        # MUSIK STOPP and START: no routes since issue #372 (410, nothing changes); the client's own lock still gates plays
        assert http.post("/api/sound/lock").status_code == 410 and http.get("/api/sound/status").json()["locked"] is False
        assert c.request("lock").json() == {"ok": True, "locked": True}
        assert http.get("/api/sound/status").json()["locked"] is True
        assert http.post("/api/sound/play", json={"tile_id": "song"}).status_code == 423
        assert c.request("unlock", {"resume": False}).json()["locked"] is False
        assert http.get("/api/sound/status").json()["locked"] is False
        # engine snapshots reach the detector in the sound process: a goal plays the goal playlist
        n = len(c.request("t_started").json())
        engine.board.goal("home")
        assert wait_for(lambda: len(c.request("t_started").json()) > n, 3)
        pid = c.pid
    assert wait_for(lambda: not alive(pid), 4)                         # the lifespan closed the process


def test_watchdog_restarts_a_crashed_process_and_requests_work_again(make):
    c = make()
    pid = c.pid
    os.kill(pid, signal.SIGKILL)
    assert wait_for(lambda: c.pid not in (None, pid) and c.up, 10)
    assert c.restarts == 1 and not alive(pid)
    assert c.request("t_pid").json()["pid"] == c.pid


def test_watchdog_restarts_a_hung_process_and_its_whole_process_group(make):
    c = make()
    pid = c.pid
    child = c.request("t_child").json()["pid"]                              # stands for an mpv voice
    assert alive(child) and sorted(group_members(pid)) == sorted([pid, child])
    os.kill(pid, signal.SIGSTOP)                                            # hung: no pong any more
    t0 = time.monotonic()
    assert wait_for(lambda: c.pid not in (None, pid) and c.up, 10)
    took = time.monotonic() - t0
    print(f"\n hung sound process replaced after {took:.2f} s (ping timeout 1.0 s)")
    assert not alive(pid) and not alive(child) and not group_members(pid) and took < 5


def test_musik_stopp_with_a_hung_voice_is_silent_within_half_a_second(make, tmp_path):
    c = make()
    c.request("play", {"tile_id": "song"})
    c.request("play", {"tile_id": "fx"})
    voices = sorted(c.request("t_voices").json())
    assert len(voices) == 2
    assert c.request("t_hang", {"which": "first"}).json()["hung"] == [voices[0]]
    time.sleep(0.2)                                       # the sound worker is now stuck in that voice's IPC
    t0 = time.monotonic()
    r = c.request("lock").json()
    t_call = time.monotonic() - t0
    assert r["ok"] is True and r["locked"] is True
    assert wait_for(lambda: {e["vid"] for e in player_log(tmp_path) if e["ev"] in ("silence", "kill")} >= set(voices), 1)
    first = {}
    for e in player_log(tmp_path):
        if e["ev"] in ("silence", "kill") and e["t"] >= t0:
            first.setdefault(e["vid"], (e["ev"], e["t"] - t0))
    print(f"\n MUSIK STOPP with a hung voice (process): call {t_call * 1000:.0f} ms, "
          + ", ".join(f"{v} {ev} after {dt * 1000:.0f} ms" for v, (ev, dt) in sorted(first.items())))
    assert first[voices[0]][0] == "kill" and first[voices[1]][0] == "silence"
    assert max(dt for _, dt in first.values()) < 0.5
    assert c.snapshot()["locked"] is True


def test_musik_stopp_when_the_whole_sound_process_hangs_kills_it_and_restarts_it_locked(make, tmp_path):
    c = make()
    c.request("play", {"tile_id": "song"})
    pid = c.pid
    os.kill(pid, signal.SIGSTOP)                          # the sound process hangs entirely (GIL, swap, a bug)
    t0 = time.monotonic()
    r = c.request("lock").json()
    took = time.monotonic() - t0
    print(f"\n MUSIK STOPP with a hung sound process: answered after {took * 1000:.0f} ms, process group killed")
    assert r == {"ok": True, "locked": True} and took < 0.5
    assert not alive(pid) and not group_members(pid)      # no process, no sound (mpv voices are in that group)
    assert c.snapshot()["locked"] is True
    assert wait_for(lambda: c.pid not in (None, pid) and c.up, 10)
    assert c.request("status").json()["locked"] is True   # started with --locked
    assert wait_for(lambda: saved_lock(tmp_path) == {"locked": True}, 2)
    assert c.bt_silences == [1]                         # the phone stream is outside the group: muted
    with pytest.raises(SoundError) as ei:
        c.request("play", {"tile_id": "song"})
    assert ei.value.status == 423


def test_a_slow_settings_save_never_delays_musik_stopp_in_the_process(make, tmp_path):
    c = make(slow_save_s=2.0)                             # the sound process saves no lock, other settings are slow
    c.request("play", {"tile_id": "song"})
    vid = min(c.request("t_voices").json())
    t0 = time.monotonic()
    r = c.request("lock").json()
    took = time.monotonic() - t0
    silent = [e["t"] - t0 for e in player_log(tmp_path) if e["ev"] == "silence" and e["vid"] == vid and e["t"] >= t0]
    print(f"\n slow save (2 s) in the process: silent after {silent[0] * 1000:.0f} ms, lock answered after {took:.2f} s")
    assert silent and silent[0] < 0.5 and r["ok"] is True and r["locked"] is True
    assert c.pid is not None                              # the ack came in time: the process was not killed


def test_a_restarted_process_starts_locked_from_the_mirror(make):
    c = make()
    c.request("lock")
    pid = c.pid
    os.kill(pid, signal.SIGKILL)
    assert wait_for(lambda: c.pid not in (None, pid) and c.up, 10)
    assert c.request("status").json()["locked"] is True and c.snapshot()["locked"] is True
    c.request("unlock")
    assert c.snapshot()["locked"] is False and c.request("status").json()["locked"] is False


def test_requests_answer_503_while_the_process_is_hung_and_never_block_longer_than_the_timeout(make):
    c = make()
    os.kill(c.pid, signal.SIGSTOP)
    t0 = time.monotonic()
    with pytest.raises(SoundError) as ei:
        c.request("status", timeout=0.3)
    assert ei.value.status == 503 and time.monotonic() - t0 < 0.5


# ---- the server's asyncio loop while the sound process is busy, parses hostile JSON or hangs -----------------------
def _loop_while_the_sound_process_misbehaves(c):
    """One run of the scenario beside the real engine loop: the loop's largest gap and step interval."""
    engine = Engine(MockTransport(), Scoreboard())
    c.attach(engine)
    c.request("play", {"tile_id": "song"})
    c.request("play", {"tile_id": "fx"})
    results: dict = {}
    hostile = [b'"' + b'\\"' * 1_000_000, b"[" * 2_000_000]

    def scenario():
        try:
            time.sleep(0.3)
            t = time.monotonic()
            c.request("t_spin", {"s": 1.0}, timeout=3)                      # busy: pure Python, the sound GIL held
            results["spin_s"] = time.monotonic() - t
            for i, raw in enumerate(hostile):                                # D: 2 MB of hostile JSON
                t = time.monotonic()
                try:
                    c.request("put_board", None, raw, timeout=5)
                except SoundError as e:
                    results[f"json{i}"] = (e.status, time.monotonic() - t)
            c.request("t_hang", {"which": "all"})                            # every voice hangs
            time.sleep(0.5)
            pid = c.pid
            os.kill(pid, signal.SIGSTOP)                                     # then the whole process hangs
            t = time.monotonic()
            c.request("lock")
            results["lock_s"] = time.monotonic() - t
            results["restarted"] = wait_for(lambda: c.pid not in (None, pid) and c.up, 10)
            time.sleep(0.3)
        except BaseException as e:                                          # reported by the test
            results["error"] = repr(e)

    async def main():
        gaps, steps = [], []
        step = engine.step

        def timed_step():
            steps.append(time.perf_counter())
            step()

        engine.step = timed_step
        run = asyncio.create_task(engine.run())                             # the real engine loop: step, publish
        th = threading.Thread(target=scenario, name="test-scenario")
        th.start()
        last = time.perf_counter()
        i = 0
        while th.is_alive():
            await asyncio.sleep(0.005)
            now = time.perf_counter()
            gaps.append(now - last - 0.005)
            last = now
            i += 1
            if i % 40 == 0:
                engine.board.goal("home")                                   # changes: snapshots with events
        run.cancel()
        return gaps, steps

    gaps, steps = asyncio.run(main())
    step_iv = [b - a for a, b in itertools.pairwise(steps)]
    print(f"\n asyncio loop while the sound process is busy/parsing/hung: max gap {max(gaps) * 1000:.1f} ms, "
          f"median {statistics.median(gaps) * 1000:.2f} ms, {len(gaps)} samples; engine step interval max "
          f"{max(step_iv) * 1000:.1f} ms; busy {results.get('spin_s', 0):.2f} s; hostile JSON "
          f"{[(s, round(t * 1000, 1)) for s, t in (results.get('json0', (0, 0)), results.get('json1', (0, 0)))]} (status, ms); "
          f"MUSIK STOPP on the hung process {results.get('lock_s', 0) * 1000:.0f} ms")
    assert "error" not in results, results["error"]
    assert results["json0"][0] == 422 and results["json1"][0] == 422
    assert results["json0"][1] < 0.5 and results["json1"][1] < 0.5
    assert results["restarted"]
    return max(gaps), max(step_iv), results["lock_s"]


def test_engine_loop_stays_responsive_while_the_sound_process_is_busy_parsing_or_hung(make, tmp_path):
    """A loaded machine alone can hold the loop back for more than 20 ms, or MUSIK STOPP for more than 0.5 s (#459), so the
    time bounds have to hold in one of up to eight runs; a loop that waits for the sound process is late in every one of
    them. Where a bystander process, which shares nothing with the server, was held back that long too in every run, the
    machine is starved and nothing can be judged: the test is skipped, never on an idle machine."""
    seen = []
    for n in range(8):
        bystander = subprocess.Popen([sys.executable, "-c", BYSTANDER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            bystander.stdout.readline()                                     # it measures from here on
            gap, step_iv, lock_s = _loop_while_the_sound_process_misbehaves(make(path=tmp_path / f"run{n}"))
        finally:
            worst = float(bystander.communicate(timeout=10)[0])             # closing its stdin ends it
        seen.append((gap, step_iv, lock_s, worst))
        if gap < MAX_GAP_S and step_iv < 0.05 + MAX_GAP_S and lock_s < 0.5:
            return
    if all(worst >= MAX_GAP_S for *_, worst in seen):
        pytest.skip(f"starved machine, a bystander process was late too (loop gap, step interval, MUSIK STOPP, bystander gap in s): {seen}")
    raise AssertionError(f"late in every run (max gap, max step interval, MUSIK STOPP, bystander gap in s): {seen}")


def test_full_snapshot_queue_drops_the_oldest_and_resyncs(make):
    c = make()
    os.kill(c.pid, signal.SIGSTOP)
    t0 = time.perf_counter()
    for i in range(client_mod.STATE_QUEUE_MAX * 40):                       # far more than the socket and queue hold
        c.on_engine_event({"type": "state", "state": {"i": i, "pad": "x" * 2000}})
    took = (time.perf_counter() - t0) / (client_mod.STATE_QUEUE_MAX * 40)
    assert took < 0.0005                                                    # the listener never blocks
    assert len(c._states) <= client_mod.STATE_QUEUE_MAX and c._resync is True
    os.kill(c.pid, signal.SIGCONT)


def test_player_ops_are_gated_in_the_client_under_musik_stopp(make, monkeypatch):
    """Process mode: play, next and prev of the music player (and the Eisdisco aliases) are refused by the client
    while MUSIK STOPP holds, before anything is sent to the sound process; pause still goes through."""
    c = make()
    c.request("lock")
    sent = []
    real = c._send_req
    monkeypatch.setattr(c, "_send_req", lambda op, *a, **k: (sent.append(op), real(op, *a, **k))[1])
    for op in ("player_play", "player_next", "player_prev", "disco_play", "disco_next"):
        assert op in client_mod.GATED
        with pytest.raises(SoundError) as ei:
            c.request(op)
        assert ei.value.status == 423, op
    assert sent == []
    with pytest.raises(SoundError) as ei:
        c.request("player_pause")                 # reaches the process: nothing plays, so 409
    assert ei.value.status == 409 and sent == ["player_pause"]


class _MemCfg:
    def get(self, key, default=None):
        return {"figure": {"volume": 0.4}}


def test_a_mode_restore_right_after_stop_sees_the_live_player_not_the_lagging_snapshot(make):
    """modememory.restore() sets the volume unless music plays, decided in the sound process against the live player: the
    snapshot the server holds lags by PUSH_MIN_S after a stop (issue #20 review)."""
    from stadionuhr.modememory import ModeMemory
    c = make()
    mem = ModeMemory(_MemCfg(), None, c)
    c.request("volume", {"master": 0.9})
    c.request("play", {"tile_id": "song"})
    assert wait_for(lambda: c.snapshot()["music"]["playing"], 3)
    assert mem.restore("figure")["volume"] == 0.4
    assert c.request("status").json()["volume"]["master"] == 0.9         # music plays: the volume stays
    for _ in range(10):
        c.request("play", {"tile_id": "song"})
        c.request("stop", {"layer": "music"})
        c.request("volume", {"master": 0.9})
        mem.restore("figure")                                            # at once: the cached snapshot may still say playing
        assert c.request("status").json()["volume"]["master"] == 0.4
