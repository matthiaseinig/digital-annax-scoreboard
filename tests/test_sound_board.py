"""Board schema, rotation per playlist (persisted), import of a hockey-online export (built from its documented export format)."""
import io
import json
import random

import pytest
from sound_fakes import board as mkboard
from sound_fakes import make_service, tile

from stadionuhr.sound.board import (EVENTS, MAX_BOARD_BYTES, MAX_PLAYLIST_TILES, MAX_PLAYLISTS, MAX_TILES,
                                    Rotation, default_board, import_hockey, normalize_board)
from stadionuhr.sound.errors import SoundError

SID = "0" * 32


def test_defaults_auto_on_for_goal_penalty_period_end_win_and_postgame_only():
    ev = default_board()["events"]
    assert set(ev) == set(EVENTS)
    assert {k for k, v in ev.items() if v["auto"]} == {"goal_home", "goal_guest", "penalty_home", "penalty_guest", "period_end",
                                                       "game_win", "postgame"}      # issue #349: they play nothing until bound
    assert not ev["stoppage"]["auto"] and not ev["intermission"]["auto"]
    assert all(v["playlist_id"] is None for v in ev.values())


def test_normalize_clamps_and_fills_defaults():
    b = normalize_board(mkboard([tile("t1", SID, gain=7, fade_in_ms=10**9, start_ms=-5, color="nope", icon="x", label=" Tor ")]))
    t = b["tiles"][0]
    assert (t["gain"], t["fade_in_ms"], t["start_ms"], t["color"], t["icon"], t["label"]) == (1.0, 10_000, 0, "grey", None, "Tor")
    assert t["kind"] == "song" and t["music_bed"] == "pause" and t["stop_at_faceoff"] is False and t["end_ms"] is None


@pytest.mark.parametrize("raw", [
    [], {"v": 2}, {"format": "other"}, {"tiles": "x"},
    mkboard([tile("a/b")]), mkboard([tile("a"), tile("a")]), mkboard([tile("a", "../../etc")]),
    mkboard([tile("a", kind="loud")]), mkboard([tile("a", music_bed="x")]), mkboard([tile("a", gain="1")]),
    mkboard([tile("a")], [("p", ["ghost"], None)]), mkboard([tile("a")], [("p", ["a"], "random")]),
    mkboard([tile("a")], [("p", ["a"], None), ("p", ["a"], None)]),
    mkboard([tile("a")], events={"goal_moon": {}}), mkboard([tile("a")], events={"goal_home": {"playlist_id": "ghost"}}),
    mkboard([tile(f"t{i}") for i in range(MAX_TILES + 1)]),
    mkboard([tile(f"t{i}") for i in range(MAX_PLAYLIST_TILES + 1)], [("p", [f"t{i}" for i in range(MAX_PLAYLIST_TILES + 1)], None)]),
    mkboard([tile("a")], [("p", [{"x": 1}], None)]),
])
def test_normalize_refuses_bad_boards(raw):
    with pytest.raises(SoundError) as ei:
        normalize_board(raw)
    assert ei.value.code == "bad_board" and ei.value.status == 422


def pl(ids, mode="cycle", pid="p"):
    return {"id": pid, "tile_ids": ids, "mode": mode}


def test_cycle_rotation_wraps_and_is_kept_per_playlist():
    r = Rotation()
    assert [r.next_tile(pl(["a", "b", "c"])) for _ in range(5)] == ["a", "b", "c", "a", "b"]
    assert r.next_tile(pl(["x", "y"], pid="q")) == "x"
    assert r.next_tile(pl(["a", "b", "c"])) == "c"          # p kept its place
    assert r.next_tile(pl([], pid="e")) is None


def test_rotation_survives_playlist_edits():
    r = Rotation()
    r.next_tile(pl(["a", "b", "c"]))                          # next is b
    assert r.next_tile(pl(["z", "b", "c"])) == "b"
    assert r.next_tile(pl(["z", "c"])) == "c"                 # next 'c' still there
    assert r.next_tile(pl(["q", "r"])) == "q"                 # next tile gone: start over


def test_shuffle_plays_everything_before_repeating_and_not_twice_across_rounds():
    r = Rotation(rng=random.Random(3))
    p = pl(list("abcd"), "shuffle")
    seq = [r.next_tile(p) for _ in range(12)]
    for i in range(0, 12, 4):
        assert sorted(seq[i:i + 4]) == list("abcd")
    assert all(seq[i] != seq[i + 1] for i in range(11))


def test_rotation_is_persisted_across_restart(tmp_path):
    svc = make_service(tmp_path)
    a, b, c = svc.ids["a"], svc.ids["b"], svc.ids["c"]
    fx = {"kind": "effect"}      # effects: a second goal song of the same team would wait for the first (docs/SOUND.md)
    svc.put_board(mkboard([tile("t1", a, **fx), tile("t2", b, **fx), tile("t3", c, **fx)], [("main", ["t1", "t2", "t3"], "cycle")],
                          {"goal_home": {"playlist_id": "main", "auto": True}}))
    svc.on_state({"home": {"score": 0}, "guest": {"score": 0}})
    for score in (1, 2):
        svc.on_state({"home": {"score": score}, "guest": {"score": 0}})
    assert [e[2] for e in svc.fake_player.started()] == [svc.library.path(svc.ids[n]).name for n in "ab"]
    from stadionuhr.config import Config
    from stadionuhr.sound.service import SoundService
    svc2 = SoundService(tmp_path, Config(tmp_path), player=svc.fake_player, run=svc.runner, clock=svc.fake_clock,
                        start_thread=False, library=svc.library)
    assert svc2.board["playlists"][0]["tile_ids"] == ["t1", "t2", "t3"]
    assert svc2.rotation.next_tile(svc2.board["playlists"][0]) == "t3"


# ---- import of a hockey-online export, built from its documented export format --------------------
def hockey_tile(tid, **kw):
    base = {"id": tid, "label": "", "look": "grey", "icon": None, "track": {"kind": "file", "soundId": None},
            "startMs": 0, "endMs": None, "fadeInMs": 0, "fadeOutMs": 1500, "gain": 1, "kind": "song", "musicBed": "pause",
            "stopAtFaceoff": True, "steps": [], "loop": False, "key": None, "playlistId": None}
    base.update(kw)
    return base


def hockey_export(v=2):
    tiles = {
        "a-goal": hockey_tile("a-goal", preset="goal", label="Tor Heim", look="goal", icon="situation", kind="effect",
                              musicBed="duck", stopAtFaceoff=False, fadeOutMs=0, startMs=1500, endMs=9000, gain=0.7,
                              track={"kind": "file", "soundId": "snd-17", "fileName": "goal horn.mp3"},
                              steps=[{"kind": "own", "gapMs": 0}, {"kind": "tile", "tileId": "a-goal-song", "gapMs": 0}]),
        "a-goal-song": hockey_tile("a-goal-song", preset="goalSong", look="goal", track={"kind": "file", "soundId": "snd-3"},
                                   label="Torlied"),
        "b-goal": hockey_tile("b-goal", preset="goal", look="goal", kind="effect", label="Tor Gast",
                              track={"kind": "file", "soundId": "snd-99"}),
        "a-penalty": hockey_tile("a-penalty", preset="penalty", look="penalty", kind="effect", musicBed="duck", label="Strafe"),
        "horn-siren": hockey_tile("horn-siren", preset="siren", kind="effect", look="grey",
                                  track={"kind": "builtin", "sound": "siren", "signal": "end"}),
        "general-intermission": hockey_tile("general-intermission", preset="intermission", loop=True, playlistId="pause-music",
                                            look="period"),
        "general-periodStart": hockey_tile("general-periodStart", preset="periodStart", look="period",
                                           track={"kind": "file", "soundId": "snd-5"}, label="Anpfiff.wav"),
        "secret": hockey_tile("secret", hidden=True),
        "__proto__": hockey_tile("__proto__"),
    }
    songs = [{"id": "s1", "refs": {"spotify": "spotify:track:1"}, "link": "x", "isrc": None, "title": "Seven Nation Army",
              "artist": "The White Stripes", "durationMs": 230000, "startMs": 5000, "endMs": None, "enabled": True,
              "availability": {}},
             {"id": "s2", "refs": {}, "link": "", "isrc": None, "title": "Unknown Song", "artist": "Nobody",
              "durationMs": None, "startMs": 0, "endMs": None, "enabled": True, "availability": {}},
             {"id": "s3", "refs": {}, "link": "", "isrc": None, "title": "Disabled", "artist": "", "durationMs": None,
              "startMs": 0, "endMs": None, "enabled": False, "availability": {}}]
    board = {"v": v, "tiles": tiles,
             "columns": {"A": ["a-goal", "a-goal-song"], "B": ["b-goal"], "general": ["general-intermission"]},
             "chains": {"A": {"goal": "a-goal", "penalty": "a-penalty"}, "B": {"goal": "b-goal"}},
             "playlists": {"main": {"id": "main", "name": "", "songs": []},
                           "pause-music": {"id": "pause-music", "name": "Pausenmusik", "songs": songs, "shuffle": True, "loop": False}},
             "level": 80, "updatedAt": 1}
    return {"format": "hockeyonline-soundboard", "v": v, "exportedAt": "2026-10-18T10:00:00.000Z", "board": board}


@pytest.fixture
def lib_names(tmp_path):
    svc = make_service(tmp_path, sounds=())
    for name in ("goal horn.mp3", "Torlied.wav", "The White Stripes - Seven Nation Army.mp3"):
        from sound_fakes import MP3
        svc.library.add_stream(name, io.BytesIO(MP3))
    return svc


@pytest.mark.parametrize("v", [1, 2, 3])
def test_import_maps_tiles_playlists_and_events(lib_names, v):
    svc = lib_names
    res = svc.import_board(json.dumps(hockey_export(v)))
    board, rep = res["board"], res["report"]
    tiles = {t["id"]: t for t in board["tiles"]}
    goal = tiles["a-goal"]
    assert (goal["label"], goal["color"], goal["icon"], goal["kind"], goal["music_bed"], goal["start_ms"], goal["end_ms"],
            goal["gain"], goal["stop_at_faceoff"], goal["fade_out_ms"]) == ("Tor Heim", "red", "goal", "effect", "duck", 1500, 9000, 0.7, False, 0)
    assert goal["sound_id"] == svc.library.find_by_name("goal horn.mp3")["id"]
    assert tiles["a-goal-song"]["sound_id"] == svc.library.find_by_name("Torlied")["id"]      # by label
    assert "secret" not in tiles
    # the unmatched are reported, with a reason, never guessed
    um = {(u["tile"], u["reason"]) for u in rep["unmatched"]}
    assert ("Tor Gast", "no_match") in um and ("Strafe", "no_sound") in um and ("siren", "builtin_horn") in um
    assert ("Nobody - Unknown Song", "no_match") in um
    assert {"tile": "secret", "reason": "hidden"} in rep["dropped"]
    assert any("Folge-Kachel" in n for n in rep["notes"]) and any("nicht wiederholen" in n for n in rep["notes"])
    # playlist songs become tiles, disabled ones are skipped, shuffle is kept
    pls = {p["id"]: p for p in board["playlists"]}
    pause = pls["pause-music"]
    assert pause["mode"] == "shuffle" and pause["name"] == "Pausenmusik" and len(pause["tile_ids"]) == 2
    seven = tiles[pause["tile_ids"][0]]
    assert seven["start_ms"] == 5000 and seven["sound_id"] == svc.library.find_by_name("The White Stripes - Seven Nation Army.mp3")["id"]
    # chain slots and period keys become event bindings (A home, B guest)
    ev = board["events"]
    assert pls[ev["goal_home"]["playlist_id"]]["tile_ids"] == ["a-goal"]
    assert pls[ev["goal_guest"]["playlist_id"]]["tile_ids"] == ["b-goal"]
    assert pls[ev["penalty_home"]["playlist_id"]]["tile_ids"] == ["a-penalty"]
    assert ev["intermission"]["playlist_id"] == "pause-music"
    assert pls[ev["period_start"]["playlist_id"]]["tile_ids"] == ["general-periodStart"]
    assert ev["goal_home"]["auto"] and not ev["intermission"]["auto"] and ev["timeout_home"]["playlist_id"] is None
    assert svc.get_board() == board           # applied and valid
    assert res["applied"] is True


def test_import_dry_run_changes_nothing(lib_names):
    svc = lib_names
    before = svc.get_board()
    res = svc.import_board(hockey_export(), dry_run=True)
    assert res["applied"] is False and res["report"]["counts"]["tiles"] > 0 and svc.get_board() == before


@pytest.mark.parametrize("raw", ["not json", "[]", {"format": "hockeyonline-soundboard", "v": 9, "board": {"v": 9}},
                                 {"v": 2, "tiles": []}, {"format": "hockeyonline-soundboard", "board": None}, "x" * (2 * 1024 * 1024 + 1)])
def test_import_refuses_what_is_not_a_board(lib_names, raw):
    with pytest.raises(SoundError):
        lib_names.import_board(raw)


def test_import_accepts_a_bare_board_without_the_wrapper(lib_names):
    assert lib_names.import_board(hockey_export()["board"])["report"]["counts"]["tiles"] >= 5


def test_board_is_written_atomically_and_reloaded(tmp_path):
    svc = make_service(tmp_path)
    svc.put_board(mkboard([tile("t1", svc.ids["a"])]))
    assert json.loads((tmp_path / "soundboard.json").read_text())["tiles"][0]["id"] == "t1"
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
    (tmp_path / "soundboard.json").write_text("{broken")
    svc2 = make_service(tmp_path)
    assert svc2.get_board() == default_board()
    assert (tmp_path / "soundboard.json.bad").exists()


def test_import_survives_infinite_numbers(lib_names):
    exp = hockey_export()
    for t in exp["board"]["tiles"].values():
        if isinstance(t, dict):
            t["startMs"] = float("inf")
            t["fadeInMs"] = float("-inf")
            t["fadeOutMs"] = float("nan")
    board = lib_names.import_board(exp, dry_run=True)["board"]
    from_tiles = [t for t in board["tiles"] if t["id"] in exp["board"]["tiles"]]
    assert from_tiles and all(t["start_ms"] == 0 and t["fade_in_ms"] == 0 for t in from_tiles)


def test_import_of_deeply_nested_json_text_is_refused_cleanly():
    with pytest.raises(SoundError) as ei:
        import_hockey("[" * 100_000 + "]" * 100_000, lambda n: None)
    assert ei.value.status == 422


def test_playlist_repeat_defaults_to_true_and_is_kept():
    b = normalize_board({"tiles": [], "playlists": [{"id": "a"}, {"id": "b", "repeat": False}, {"id": "c", "repeat": "no"}]})
    assert [p["repeat"] for p in b["playlists"]] == [True, False, True]     # only an explicit false turns it off


# ---- the limits (issue #169: about 550 entries for 250 songs, one tile per song and playlist) -----------------------------
def test_the_limits_fit_the_music_plan_and_the_board_size():
    assert (MAX_TILES, MAX_PLAYLIST_TILES, MAX_PLAYLISTS) == (1000, 500, 100)
    assert MAX_TILES >= 600 and MAX_PLAYLIST_TILES >= 250


def test_a_full_board_is_accepted_and_stays_far_below_the_size_limit():
    """The worst board the limits allow: 1000 tiles with the longest label of two byte characters (escaped to 6 bytes
    each), the longest ids and origins, 5000 playlist entries with the longest ids."""
    sid = "a" * 32
    tiles = [tile("t" * 60 + f"{i:04d}", sid, label="\u00e4" * 60, origin="playlist:" + "p" * 55 + "00", color="pink", icon="music",
                  fade_out_ms=1500) for i in range(MAX_TILES)]
    ids = [t["id"] for t in tiles]
    lists = [("l" * 60 + f"{i:04d}", ids[(i * 83) % 500:(i * 83) % 500 + 42], "shuffle") for i in range(60)]
    lists[0] = (lists[0][0], ids[:MAX_PLAYLIST_TILES], "shuffle")
    out = normalize_board(mkboard(tiles, lists))
    assert len(out["tiles"]) == MAX_TILES and len(out["playlists"][0]["tile_ids"]) == MAX_PLAYLIST_TILES
    assert len(json.dumps(out)) < MAX_BOARD_BYTES * 0.6


def test_the_most_entries_all_playlists_may_hold_still_fit_the_size_limit():
    ids = [f"{'t' * 60}{i:04d}" for i in range(MAX_TILES)]
    tiles = [tile(i, "a" * 32, label="\u00e4" * 60, origin="playlist:" + "p" * 64) for i in ids]
    per = 30
    lists = [("l" * 60 + f"{k:04d}", ids[k * 9:k * 9 + per], "cycle") for k in range(MAX_PLAYLISTS)]
    assert len(json.dumps(normalize_board(mkboard(tiles, lists)))) < MAX_BOARD_BYTES


def test_normalizing_a_plan_sized_board_is_quick():
    import time
    tiles = [tile(f"t{i}", SID) for i in range(MAX_TILES)]
    lists = [(f"p{k}", [f"t{i}" for i in range(k * 30, k * 30 + 100)], "shuffle") for k in range(15)]
    t0 = time.perf_counter()
    for _ in range(20):
        normalize_board(mkboard(tiles, lists))
    assert (time.perf_counter() - t0) / 20 < 0.25


def test_the_rotation_state_of_big_shuffle_lists_stays_small():
    r = Rotation(rng=random.Random(3))
    for k in range(15):
        p = pl([f"t{k}-{i}" for i in range(MAX_PLAYLIST_TILES)], "shuffle", pid=f"p{k}")
        for _ in range(MAX_PLAYLIST_TILES - 1):
            r.next_tile(p)
    assert len(json.dumps(r.state)) < 200_000


def test_the_worst_board_fits_what_backup_and_trainer_rules_depend_on():
    from stadionuhr import backup
    from stadionuhr.config import TRAINER_MAX_PLAYLISTS_TOTAL, TRAINER_OPERATOR_RESERVE
    ids = [f"{'t' * 60}{i:04d}" for i in range(MAX_TILES)]
    tiles = [tile(i, "a" * 32, label="\u00e4" * 60, origin="playlist:" + "p" * 64) for i in ids]
    lists = [("l" * 60 + f"{k:04d}", ids[k * 9:k * 9 + 30], "cycle") for k in range(MAX_PLAYLISTS)]
    worst = len(json.dumps(normalize_board(mkboard(tiles, lists))))
    assert worst < backup.MAX_JSON_BYTES / 2 and worst < MAX_BOARD_BYTES      # a backup member and the board size cap
    assert backup.MAX_ENTRIES >= 1000 + 50 + 7                                   # a library of 1000 sounds still restores
    # the owner keeps 20 slots for hand-made lists next to all trainer lists, the 4 own lists and 16 synced lists
    assert MAX_PLAYLISTS - TRAINER_MAX_PLAYLISTS_TOTAL - 4 - 16 >= 20
    assert MAX_PLAYLISTS - TRAINER_OPERATOR_RESERVE >= TRAINER_MAX_PLAYLISTS_TOTAL + 4 + 16
