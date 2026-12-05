"""Verifier probe for PR 171: background hashing (restart midway, vanished file, start time, old index)."""
import hashlib
import io
import json
import threading
import time

from sound_fakes import wav_bytes

from stadionuhr.sound import library as soundlib
from stadionuhr.sound.library import Library


def mk(root):
    return Library(root, disk_free=lambda p: 10**10, probe=lambda p, x: 1)


def test_H1_restart_midway_keeps_done_and_finishes_rest(tmp_path, monkeypatch):
    L = mk(tmp_path / "s")
    ids = [L.add_stream(f"{i}.wav", io.BytesIO(wav_bytes(200 + i)))["id"] for i in range(40)]
    for i in ids:
        del L._index[i]["sha256"]
    L._save()
    monkeypatch.setattr(soundlib, "SAVE_EVERY_S", 0.0)          # save after every file so a stop midway keeps progress
    L2 = mk(L.root)
    n = {"k": 0}

    def stop():
        n["k"] += 1
        return n["k"] > 30                                      # the device stops (restart) midway
    done = L2.hash_missing(stop)
    print("hashed before stop", done)
    assert 0 < done < 40
    L3 = mk(L.root)                                             # the next start
    assert L3.unhashed() == 40 - done
    L3.start_hashing()
    for _ in range(200):
        if L3.unhashed() == 0:
            break
        time.sleep(0.02)
    L3.stop_hashing()
    assert L3.unhashed() == 0
    for i in ids:
        e = L3.get(i)
        assert e["sha256"] == hashlib.sha256((L3.root / e["file"]).read_bytes()).hexdigest()


def test_H2_old_index_without_hash_loads_and_list_works(tmp_path):
    L = mk(tmp_path / "s")
    sid = L.add_stream("a.wav", io.BytesIO(wav_bytes(300)))["id"]
    raw = json.loads((L.root / "index.json").read_text())
    for v in raw["sounds"].values():
        v.pop("sha256", None)
    (L.root / "index.json").write_text(json.dumps(raw))
    L2 = mk(L.root)
    assert L2.get(sid) and "sha256" not in L2.get(sid)


def test_H3_an_entry_whose_file_vanished_is_flagged_and_never_hashed(tmp_path):
    from sound_fakes import make_service
    svc = make_service(tmp_path / "snd", sounds=("a", "b"))
    L = svc.library
    gone = svc.ids["a"]
    del L._index[gone]["sha256"]
    del L._index[svc.ids["b"]]["sha256"]
    L._save()
    (L.root / L.get(gone)["file"]).unlink()
    L.hash_missing()
    view = {x["id"]: x for x in svc.library_view()["sounds"]}
    assert view[gone].get("file_missing") is True and "sha256" not in view[gone]
    assert view[svc.ids["b"]]["sha256"] and "file_missing" not in view[svc.ids["b"]]


def test_H4_the_index_fsync_runs_without_the_library_lock(tmp_path, monkeypatch):
    """A reader (the sound worker calling library.get) never waits for the hash thread's index write."""
    L = mk(tmp_path / "s")
    ids = [L.add_stream(f"{i}.wav", io.BytesIO(wav_bytes(100 + i)))["id"] for i in range(5)]
    for i in ids:
        del L._index[i]["sha256"]
    real = L._write

    def slow_write(ver, data):
        time.sleep(0.3)                                         # an SD card write with fsync
        real(ver, data)
    monkeypatch.setattr(L, "_write", slow_write)
    monkeypatch.setattr(soundlib, "SAVE_EVERY_S", 0.0)
    th = threading.Thread(target=L.hash_missing)
    th.start()
    time.sleep(0.05)
    waits = []
    while th.is_alive():
        t0 = time.monotonic()
        L.get(ids[0])
        waits.append(time.monotonic() - t0)
        time.sleep(0.01)
    assert waits and max(waits) < 0.1, max(waits)


def test_H5_a_slow_older_write_never_overwrites_a_newer_index(tmp_path):
    L = mk(tmp_path / "s")
    with L._lock:
        old = L._snapshot()
    a = L.add_stream("a.wav", io.BytesIO(wav_bytes(120)))["id"]           # a newer write (add_stream saves)
    L._write(*old)                                                         # the older snapshot arrives late
    assert a in json.loads((L.root / "index.json").read_text())["sounds"]
