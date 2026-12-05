"""Verifier probe for PR 171: a board at the new limits through PUT, GET, backup and restore."""
import json
import time

from test_backup import make_zip, restore, rig, unzip  # noqa: F401  (fixture import)

from stadionuhr.sound.board import MAX_PLAYLIST_TILES, MAX_PLAYLISTS, MAX_TILES


def worst(sid):
    emoji = "\U0001F600" * 60                      # 60 code points, 12 bytes each as an ASCII JSON escape
    tids = [("t" * 60 + f"{i:04d}") for i in range(MAX_TILES)]
    tiles = [{"id": t, "label": emoji, "sound_id": sid, "color": "pink", "icon": "music", "kind": "song",
              "music_bed": "pause", "fade_out_ms": 1500, "origin": "playlist:" + "p" * 55 + "0000"} for t in tids]
    lists, used = [], 0
    for k in range(MAX_PLAYLISTS - 4):
        n = MAX_PLAYLIST_TILES if k == 0 else min(80, 3000 - used)
        if 3000 - used - n < 0:
            n = 3000 - used
        lists.append({"id": "l" * 60 + f"{k:04d}", "name": emoji, "tile_ids": [tids[(k * 13 + j) % MAX_TILES] for j in range(n)]
                      if n <= MAX_TILES else [], "mode": "shuffle"})
        used += n
    # distinct ids inside a list: rotate through the tiles
    for p in lists:
        p["tile_ids"] = list(dict.fromkeys(p["tile_ids"]))
    return {"tiles": tiles, "playlists": lists, "events": {}}


def test_L1_worst_board_put_get_backup_restore(rig):
    c, app, engine, svc, data, _ = rig
    b = worst(svc.ids["a"])
    raw = json.dumps(b).encode()
    total = sum(len(p["tile_ids"]) for p in b["playlists"])
    print("PUT bytes (ascii escaped)", len(raw), "entries", total, "lists", len(b["playlists"]))
    t0 = time.perf_counter()
    r = c.put("/api/sound/board", content=raw, headers={"Content-Type": "application/json"})
    print("PUT", r.status_code, round(time.perf_counter() - t0, 3), "s", r.text[:200] if r.status_code != 200 else "")
    assert r.status_code == 200
    got = c.get("/api/sound/board").json()
    assert len(got["tiles"]) == MAX_TILES
    first = unzip(c.get("/api/backup", params={"media": 1}).content)
    print("backup soundboard.json bytes", len(first["soundboard.json"]))
    c.put("/api/sound/board", json={"tiles": [], "playlists": [], "events": {}}).raise_for_status()
    r = restore(c, make_zip(first))
    print("restore", r.status_code, r.text[:300] if r.status_code != 200 else "")
    assert r.status_code == 200
    back = c.get("/api/sound/board").json()
    assert len(back["tiles"]) == MAX_TILES and sum(len(p["tile_ids"]) for p in back["playlists"]) == total


def test_a_board_at_the_limits_of_the_earlier_versions_loads_saves_backs_up_and_restores_unchanged(rig, tmp_path):
    """Main accepted 200 tiles and 60 lists of 200 entries each (12000 entries). No limit raised since may make such a board
    unloadable (it would be replaced by the empty default board and moved to soundboard.json.bad)."""
    from sound_fakes import make_service
    c, app, engine, svc, data, _ = rig
    sid = svc.ids["a"]
    tiles = [{"id": f"t{i}", "label": f"T{i}", "sound_id": sid} for i in range(200)]
    lists = [{"id": f"p{k}", "name": f"P{k}", "tile_ids": [f"t{i}" for i in range(200)], "mode": "cycle"} for k in range(60)]
    raw = {"tiles": tiles, "playlists": lists, "events": {}, "updated_at": 1}
    # loads: a service started on a data folder that holds such a board
    root = tmp_path / "old"
    old = make_service(root)
    (old.dir / "soundboard.json").write_text(json.dumps(raw))
    loaded = make_service(root).get_board()
    assert len(loaded["tiles"]) == 200 and len(loaded["playlists"]) == 60 and not (old.dir / "soundboard.json.bad").exists()
    # saves
    r = c.put("/api/sound/board", json=raw)
    assert r.status_code == 200, r.text
    saved = c.get("/api/sound/board").json()
    assert sum(len(p["tile_ids"]) for p in saved["playlists"]) == 12000
    # backs up and restores unchanged
    first = unzip(c.get("/api/backup", params={"media": 1}).content)
    c.put("/api/sound/board", json={"tiles": [], "playlists": [], "events": {}}).raise_for_status()
    assert restore(c, make_zip(first)).status_code == 200
    back = c.get("/api/sound/board").json()
    assert {k: v for k, v in back.items() if k != "updated_at"} == {k: v for k, v in saved.items() if k != "updated_at"}
    # and the automatic board copy of the sound process restores it too
    name = c.get("/api/sound/backups").json()[0]["name"]
    assert c.post("/api/sound/backups/restore", json={"name": name}).status_code == 200
