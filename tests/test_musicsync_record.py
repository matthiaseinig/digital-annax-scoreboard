"""The ownership record of the music sync: lost or restored record, two syncs at once, owner edits, vanished files (issue #169,
review of PR 171)."""
import io
import json
import os
import threading
import zipfile
from collections import Counter

from fastapi.testclient import TestClient

from test_musicsync import board, edit, sync, tone, world, write_world, writes  # noqa: F401

from stadionuhr import apiclient, musicsync


def H(w):
    return {"Authorization": f"Bearer {w.token}"}


def rec_path(w):
    return w.svc.dir / "music-sync.json"


def list_of(w, pid):
    return {x["id"]: x for x in board(w)["playlists"]}[pid]


def dup_report(w):
    """Per synced list: sound ids appearing more than once; and the library's duplicate contents."""
    tiles = {t["id"]: t for t in board(w)["tiles"]}
    out = {}
    for p in board(w)["playlists"]:
        c = Counter(tiles[i]["sound_id"] for i in p["tile_ids"])
        d = {k: v for k, v in c.items() if v > 1}
        if d:
            out[p["id"]] = len(d)
    lib = Counter(s.get("sha256") for s in w.svc.library.list())
    return out, sum(1 for v in lib.values() if v > 1), len(w.svc.library.list()), len(tiles)


def test_R1_lost_record_same_file_changes_nothing_then_change(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    before = json.dumps(board(w), sort_keys=True)
    os.remove(rec_path(w))
    w.calls.clear()
    rc, out, err = sync(capsys, p)
    print("R1 rerun writes", writes(w.calls), "rc", rc)
    assert json.dumps(board(w), sort_keys=True) == before
    edit(p, lambda d: d["songs"][0].update(spielstart_s=2.0))
    rc, out, err = sync(capsys, p)
    print("R1 after change:", [l for l in out.splitlines() if "tiles:" in l], dup_report(w))
    assert dup_report(w)[0] == {}, ("duplicate tiles in synced lists after a lost record", dup_report(w))


def test_R2_corrupt_record(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    rec_path(w).write_text("{not json")
    print("R2 GET record:", w.admin.get("/api/sound/sync-record", headers=H(w)).json())
    edit(p, lambda d: d.update(songs=[s for s in d["songs"] if s["id"] != "s6"]))
    rc, out, err = sync(capsys, p)
    print("R2", rc, [l for l in out.splitlines() if "tiles:" in l or "remove" in l], dup_report(w))
    assert rc == 0


def test_R3_restore_on_wiped_device_then_sync_then_change(world, capsys):
    w = world
    p = write_world(w.root)
    own = w.svc.library.add_stream("mine.wav", io.BytesIO(tone(990)))["id"]
    assert sync(capsys, p)[0] == 0
    r = w.admin.put("/api/sound/playlists/ms-pause", json={"add_sound_ids": [own]}, headers=H(w))
    r.raise_for_status()
    owner_tile = [i for i in list_of(w, "ms-pause")["tile_ids"] if i != "ms-s3-pause"][0]
    bk = w.admin.get("/api/backup", params={"media": 1}, headers=H(w))
    bk.raise_for_status()
    names = zipfile.ZipFile(io.BytesIO(bk.content)).namelist()
    print("R3 backup has record:", any("music-sync" in n for n in names))
    # wipe: empty board, no sounds, no record (a new device)
    w.svc.put_board({"tiles": [], "playlists": [], "events": {}})
    for s in w.svc.library.list():
        w.svc.library.delete(s["id"], [])
    if rec_path(w).exists():
        os.remove(rec_path(w))
    print("R3 wiped: sounds", len(w.svc.library.list()), "tiles", len(board(w)["tiles"]))
    r = w.admin.post("/api/restore", content=bk.content, headers={**H(w), "Content-Type": "application/zip"})
    print("R3 restore", r.status_code, r.text[:200] if r.status_code != 200 else "")
    assert r.status_code == 200
    after_restore = dup_report(w)
    w.calls.clear()
    rc, out, err = sync(capsys, p)
    print("R3 sync after restore:", rc, [l for l in out.splitlines() if "songs to send" in l or "tiles:" in l], dup_report(w))
    assert owner_tile in list_of(w, "ms-pause")["tile_ids"], "owner tile lost after restore + sync"
    assert dup_report(w)[1] == 0 and dup_report(w)[2] == after_restore[2], "songs duplicated after restore"
    edit(p, lambda d: d["songs"][0].update(spielstart_s=2.0))
    rc, out, err = sync(capsys, p)
    print("R3 after a change:", rc, [l for l in out.splitlines() if "tiles:" in l], dup_report(w))
    assert owner_tile in list_of(w, "ms-pause")["tile_ids"]
    assert dup_report(w)[0] == {}, ("duplicate tiles after restore and a change", dup_report(w))


def test_R4_older_backup_restored_on_same_device_with_record(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    bk = w.admin.get("/api/backup", params={"media": 1}, headers=H(w)).content
    edit(p, lambda d: d.update(songs=[s for s in d["songs"] if s["id"] != "s6"]))
    assert sync(capsys, p)[0] == 0
    own = w.svc.library.add_stream("mine.wav", io.BytesIO(tone(990)))["id"]
    w.admin.put("/api/sound/playlists/ms-pause", json={"add_sound_ids": [own]}, headers=H(w)).raise_for_status()
    r = w.admin.post("/api/restore", content=bk, headers={**H(w), "Content-Type": "application/zip"})
    assert r.status_code == 200
    rc, out, err = sync(capsys, p)
    print("R4", rc, [l for l in out.splitlines() if "tiles:" in l or "songs to send" in l], dup_report(w),
          "s6 tiles left:", [t["id"] for t in board(w)["tiles"] if "s6" in t["id"]])


def test_R5_two_syncs_at_once(world, capsys):
    w = world
    p = write_world(w.root)
    settings = musicsync.load_settings(p)
    base, tok = os.environ["STADIONUHR_URL"], os.environ["STADIONUHR_TOKEN"]
    res = []

    def go(k):
        lines = []
        try:
            res.append((k, musicsync.run(apiclient.Client(base, tok), settings, False, out=lines.append), lines[-1:]))
        except Exception as e:
            res.append((k, repr(e)[:200], lines[-1:]))
    ts = [threading.Thread(target=go, args=(k,)) for k in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(120)
    codes = sorted(r[1] for r in res)
    assert codes[0] == 0 and codes in ([0, 0], [0, 3]), res          # one runs; the other refuses (or ran after it)
    assert dup_report(w)[1] == 0 and len(w.svc.library.list()) == 6, dup_report(w)
    rc, out, err = sync(capsys, p)
    print("R5 third run:", rc, [l for l in out.splitlines() if "songs to send" in l or "tiles:" in l], dup_report(w),
          "library now", len(w.svc.library.list()))
    assert dup_report(w)[1] == 0 and dup_report(w)[0] == {}, dup_report(w)


def test_R6_operator_and_viewer_cannot_use_the_record(world, capsys):
    w = world
    app = w.admin.app
    viewer = TestClient(app, client=("192.168.1.50", 1))
    w.admin.app.state.auth.trusted_hosts = frozenset({"127.0.0.1"})
    operator = TestClient(app, client=("127.0.0.1", 2))
    for who, c in (("viewer", viewer), ("operator", operator)):
        g = c.get("/api/sound/sync-record").status_code
        pu = c.put("/api/sound/sync-record", json={"v": 1, "tiles": ["t1"], "playlists": [], "sounds": []}).status_code
        print("R6", who, "GET", g, "PUT", pu)
        assert g in (401, 403) and pu in (401, 403)


def test_R7_owner_edits_after_sync(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    b = json.loads(json.dumps(board(w)))
    own = w.svc.library.add_stream("mine.wav", io.BytesIO(tone(990)))["id"]
    # owner: a tile of his own in his own list that also holds a synced tile, a lead-in on a synced effect, a renamed synced list
    b["tiles"].append({"id": "t77", "label": "Mine", "sound_id": own, "kind": "song"})
    b["playlists"].append({"id": "pl77", "name": "Meine", "tile_ids": ["t77", "ms-s1-warm-up"]})
    b["events"]["timeout_home"] = {"playlist_id": "pl77", "auto": True, "lead_id": "ms-s4-fx", "combo": "after", "gap_ms": 0}
    w.svc.put_board(b)
    edit(p, lambda d: d.update(songs=[s for s in d["songs"] if s["id"] not in ("s1", "s4")]))
    rc, out, err = sync(capsys, p)
    nb = board(w)
    pl = {x["id"]: x for x in nb["playlists"]}
    print("R7", rc, "pl77", pl["pl77"]["tile_ids"], "timeout_home", nb["events"]["timeout_home"],
          "t77 kept", "t77" in {t["id"] for t in nb["tiles"]})
    assert "t77" in {t["id"] for t in nb["tiles"]} and "pl77" in pl and nb["events"]["timeout_home"]["playlist_id"] == "pl77"


def test_R8_upgrade_board_with_more_than_3000_entries(tmp_path):
    """A board that main accepts (60 lists of 200, 200 tiles: entries are references) loaded by the branch."""
    from sound_fakes import make_service
    svc = make_service(tmp_path / "a")
    tiles = [{"id": f"t{i}", "label": f"T{i}", "sound_id": svc.ids["a"]} for i in range(200)]
    lists = [{"id": f"p{k}", "name": f"P{k}", "tile_ids": [f"t{i}" for i in range(200)], "mode": "cycle"} for k in range(16)]
    raw = {"tiles": tiles, "playlists": lists, "events": {}, "updated_at": 1}
    (svc.dir / "soundboard.json").write_text(json.dumps(raw))
    svc2 = make_service(tmp_path / "a")
    print("R8 entries", 16 * 200, "loaded tiles", len(svc2.get_board()["tiles"]),
          ".bad exists", (svc.dir / "soundboard.json.bad").exists())
    assert len(svc2.get_board()["tiles"]) == 200, "a board main accepted is replaced by the default board after the upgrade"


def test_R9_vanished_file_does_not_block_sync(world, capsys):
    w = world
    sid = w.svc.library.add_stream("gone.wav", io.BytesIO(tone(321)))["id"]
    del w.svc.library._index[sid]["sha256"]
    (w.svc.library.root / w.svc.library.get(sid)["file"]).unlink()
    p = write_world(w.root)
    rc, out, err = sync(capsys, p)
    print("R9", rc, [l for l in (out + err).splitlines() if "warning" in l][:1])
    assert rc == 0


def test_a_second_sync_is_refused_while_the_first_holds_the_lease(world, capsys):
    w = world
    p = write_world(w.root)
    first = musicsync.Sync(apiclient.Client(os.environ["STADIONUHR_URL"], os.environ["STADIONUHR_TOKEN"]), musicsync.load_settings(p), False)
    first.put_record({"tiles": [], "playlists": [], "sounds": []})                 # the first run holds the lease
    rc, out, err = sync(capsys, p)
    assert rc == 3 and "another music sync is running" in err and writes(w.calls) == [] and w.svc.library.list() == []
    rc, out, err = sync(capsys, p, "--dry-run")                                      # reading the plan is still fine
    assert rc == 0 and "a real run would be refused" in out
    assert w.admin.put("/api/sound/sync-record", json={"v": 1, "tiles": ["x"]}, headers=H(w)).status_code == 409    # nobody else writes it
    first.put_record({"tiles": [], "playlists": [], "sounds": []}, release=True)
    assert sync(capsys, p)[0] == 0                                                   # released: the next run goes ahead


def test_a_lease_that_ran_out_does_not_block_and_a_run_gives_it_back(world, capsys):
    w = world
    p = write_world(w.root)
    stale = musicsync.Sync(apiclient.Client(os.environ["STADIONUHR_URL"], os.environ["STADIONUHR_TOKEN"]), musicsync.load_settings(p), False)
    stale.put_record({"tiles": [], "playlists": [], "sounds": []})                   # a crashed run left its lease
    raw = json.loads(rec_path(w).read_text())
    raw["lease"]["expires"] = w.svc.wall() - 1                                       # ... and it has expired
    rec_path(w).write_text(json.dumps(raw))
    assert sync(capsys, p)[0] == 0
    assert "lease" not in w.admin.get("/api/sound/sync-record", headers=H(w)).json()
    assert "lease" not in json.loads(rec_path(w).read_text())


def test_the_lease_is_refreshed_while_the_run_works(world, capsys, monkeypatch):
    w = world
    p = write_world(w.root)
    seen = []
    real = apiclient.Client.upload

    def spy(self, path, field, files, names=None):
        seen.append(json.loads(rec_path(w).read_text())["lease"]["expires"])
        return real(self, path, field, files, names)
    monkeypatch.setattr(apiclient.Client, "upload", spy)
    assert sync(capsys, p)[0] == 0
    assert len(seen) == 6 and all(b >= a for a, b in zip(seen, seen[1:])) and seen[-1] > seen[0]


def test_O1_the_owners_own_copies_of_a_song_are_never_removed(world, capsys):
    w = world
    p = write_world(w.root)
    data = (w.root / "Songs" / "s3.wav").read_bytes()
    a = w.svc.library.add_stream("My song.wav", io.BytesIO(data))["id"]
    b = w.svc.library.add_stream("My song (copy).wav", io.BytesIO(data))["id"]
    assert sync(capsys, p)[0] == 0
    assert w.svc.library.get(a) and w.svc.library.get(b)
    edit(p, lambda d: d.update(songs=[x for x in d["songs"] if x["id"] != "s3"]))      # the file drops the song the sync uses
    assert sync(capsys, p)[0] == 0
    assert w.svc.library.get(a) and w.svc.library.get(b)


def test_O1b_an_unrecorded_copy_a_crash_left_stays(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    copy = w.svc.library.add_stream("ms-copy.wav", io.BytesIO((w.root / "Songs" / "s1.wav").read_bytes()))["id"]
    assert sync(capsys, p)[0] == 0
    assert w.svc.library.get(copy) is not None


def test_O2_a_restored_record_never_touches_uploads_the_owner_made_under_other_ids(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    bk = w.admin.get("/api/backup", params={"media": 1}, headers=H(w)).content
    w.svc.put_board({"tiles": [], "playlists": [], "events": {}})
    for s in w.svc.library.list():
        w.svc.library.delete(s["id"], [])
    os.remove(rec_path(w))
    mine = [w.svc.library.add_stream(f"mine-{f.stem}.wav", io.BytesIO(f.read_bytes()))["id"] for f in sorted((w.root / "Songs").glob("*.wav"))]
    r = w.admin.post("/api/restore", content=bk, headers={**H(w), "Content-Type": "application/zip"})
    assert r.status_code == 200
    assert sync(capsys, p)[0] == 0
    assert all(w.svc.library.get(x) for x in mine)


def test_L2_a_lease_from_before_a_clock_rewind_is_stale(world, capsys):
    w = world
    p = write_world(w.root)
    musicsync.Sync(apiclient.Client(os.environ["STADIONUHR_URL"], os.environ["STADIONUHR_TOKEN"]), None, False,
                   out=lambda m: None).put_record({"tiles": [], "playlists": [], "sounds": []})       # a run that took it and died
    real = w.svc.wall
    w.svc.wall = lambda: real() - 3600                                                                 # the Pi booted an hour behind
    rc, out, err = sync(capsys, p)
    assert rc == 0, err


def test_F1_a_sync_whose_lease_a_restore_dropped_stops_and_writes_nothing_over_the_restore(world, capsys, monkeypatch):
    import threading
    w = world
    p = write_world(w.root)
    own = w.svc.library.add_stream("mine.wav", io.BytesIO(tone(990)))["id"]
    w.svc.put_board({"tiles": [{"id": "t1", "label": "Mine", "sound_id": own}],
                     "playlists": [{"id": "pl1", "name": "Meine", "tile_ids": ["t1"]}], "events": {}})
    bk = w.admin.get("/api/backup", params={"media": 1}, headers=H(w)).content
    real, gate, hit, n = apiclient.Client.upload, threading.Event(), threading.Event(), {"k": 0}

    def slow(self, *a, **kw):
        n["k"] += 1
        if n["k"] == 3:
            hit.set()
            gate.wait(20)
        return real(self, *a, **kw)
    monkeypatch.setattr(apiclient.Client, "upload", slow)
    res = {}
    th = threading.Thread(target=lambda: res.setdefault("rc", sync(capsys, p)))
    th.start()
    assert hit.wait(20)
    r = w.admin.post("/api/restore", content=bk, headers={**H(w), "Content-Type": "application/zip"})
    assert r.status_code == 200
    gate.set()
    th.join(60)
    assert res["rc"][0] == 3 and "the lease of this run is gone" in res["rc"][2] and "run the sync again" in res["rc"][2]
    b = board(w)
    assert [t["id"] for t in b["tiles"]] == ["t1"] and [x["id"] for x in b["playlists"]] == ["pl1"]      # the restored board stands
    assert w.admin.get("/api/sound/sync-record", headers=H(w)).json()["tiles"] == []
    assert "lease" not in w.admin.get("/api/sound/sync-record", headers=H(w)).json()


def test_the_record_is_part_of_a_backup_and_a_restore_brings_it_back(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    rec = {k: v for k, v in w.svc._op_sync_record({}, b"", []).items() if k in ("tiles", "playlists", "sounds")}
    bk = w.admin.get("/api/backup", params={"media": 1}, headers=H(w)).content
    z = zipfile.ZipFile(io.BytesIO(bk))
    assert json.loads(z.read("music-sync.json"))["tiles"] == rec["tiles"] and "lease" not in json.loads(z.read("music-sync.json"))
    os.remove(rec_path(w))
    r = w.admin.post("/api/restore", content=bk, headers={**H(w), "Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    assert {k: w.svc._op_sync_record({}, b"", [])[k] for k in rec} == rec
    w.calls.clear()
    assert sync(capsys, p)[0] == 0 and [c for c in w.calls if c[0] != "GET"] == []


def test_a_backup_without_a_record_leaves_the_device_owning_nothing(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    bk = w.admin.get("/api/backup", params={"media": 1}, headers=H(w)).content
    z = zipfile.ZipFile(io.BytesIO(bk))
    import hashlib
    members = {n: z.read(n) for n in z.namelist() if n not in ("music-sync.json", "manifest.json")}
    man = json.loads(z.read("manifest.json"))
    man["files"] = {n: {"size": len(d), "sha256": hashlib.sha256(d).hexdigest()} for n, d in members.items()}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zo:
        zo.writestr("manifest.json", json.dumps(man))
        for n, d in members.items():
            zo.writestr(n, d)
    r = w.admin.post("/api/restore", content=out.getvalue(), headers={**H(w), "Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    got = w.svc._op_sync_record({}, b"", [])
    assert got["tiles"] == [] and got["playlists"] == [] and got["sounds"] == []
    edit(p, lambda d: d.update(songs=[s for s in d["songs"] if s["id"] != "s6"]))
    assert sync(capsys, p)[0] == 0                      # adopts what matches, removes s6 only because it was adopted first
    own = w.svc.library.add_stream("mine.wav", io.BytesIO(tone(990)))["id"]
    w.admin.put("/api/sound/playlists/ms-pause", json={"add_sound_ids": [own]}, headers=H(w)).raise_for_status()
    assert len([t for t in list_of(w, "ms-pause")["tile_ids"]]) == 2


def test_a_planned_list_id_is_adopted_with_the_owners_tiles_behind_the_synced_ones(world, capsys):
    w = world
    own = w.svc.library.add_stream("mine.wav", io.BytesIO(tone(990)))["id"]
    w.svc.put_board({"tiles": [{"id": "t1", "label": "Mine", "sound_id": own}],
                     "playlists": [{"id": "ms-pause", "name": "Pause alt", "tile_ids": ["t1"]}], "events": {}})
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    ids = [x["id"] for x in board(w)["playlists"]]
    assert ids.count("ms-pause") == 1 and not [i for i in ids if i.startswith("ms-pause-")], ids
    assert list_of(w, "ms-pause")["tile_ids"] == ["t1", "ms-s3-pause"], "no synced tile yet: the owner's tile stays first"
    edit(p, lambda d: d["ereignisse"]["Pause"].update(automatisch=True))
    assert sync(capsys, p)[0] == 0
    assert list_of(w, "ms-pause")["tile_ids"] == ["t1", "ms-s3-pause"]
