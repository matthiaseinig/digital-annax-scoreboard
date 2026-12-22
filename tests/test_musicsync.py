"""``stadionuhr-api music sync`` (issue #169): the settings file, the gain, and the whole sync against a real local server.
Songs are generated tones (a sine wave of its own pitch per song, so every file has its own content); no real music."""
import io
import json
import math
import socket
import struct
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sound_fakes import make_service

from stadionuhr import apiclient, musicsync
from stadionuhr.engine import Engine
from stadionuhr.musicsync import SettingsError, gain_for, load_settings
from stadionuhr.server import create_app
from stadionuhr.sound import library as soundlib
from stadionuhr.sound.board import MAX_TILES
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def tone(freq: int, seconds: float = 3.0, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / rate)))
                               for i in range(int(rate * seconds))))
    return buf.getvalue()


LISTS = [
    {"name": "Warm-up", "spielstart": False, "reihenfolge": "zufall", "stopp_beim_bully": False},
    {"name": "Tor Heim", "spielstart": True, "reihenfolge": "zufall", "stopp_beim_bully": True},
    {"name": "Unterbrechung", "spielstart": True, "reihenfolge": "fest", "stopp_beim_bully": True},
    {"name": "Pause", "spielstart": False, "reihenfolge": "zufall", "stopp_beim_bully": False},
    {"name": "Effekte", "spielstart": False, "reihenfolge": "fest", "stopp_beim_bully": False},
    {"name": "Eisdisco", "spielstart": False, "reihenfolge": "zufall", "stopp_beim_bully": False},
    {"name": "Freier Lauf", "spielstart": False, "reihenfolge": "fest", "stopp_beim_bully": False},
]
SONGS = [   # id, lists, lautheit, start, end
    ("s1", ["Warm-up", "Tor Heim"], -8.0, 1.0, 2.5),
    ("s2", ["Tor Heim", "Unterbrechung"], -12.0, 0.5, None),
    ("s3", ["Pause", "Eisdisco"], -16.0, None, None),
    ("s4", ["Effekte"], -6.0, None, None),
    ("s5", ["Freier Lauf", "Eisdisco", "Unterbrechung"], -10.0, 2.0, None),
    ("s6", ["Warm-up"], None, None, None),
]
EVENTS = {"Tor Heim": {"liste": "Tor Heim", "automatisch": True, "nachwuchs_liste": "Warm-up"},
          "Unterbrechung": {"liste": "Unterbrechung", "automatisch": True, "verzoegerung_s": 0},
          "Pause": {"liste": "Pause", "automatisch": False},
          "Spielende Sieg": {"liste": "Pause", "automatisch": False}}


def write_world(root: Path, songs=SONGS, lists=LISTS, events=EVENTS, target=-12) -> Path:
    """<root>/Songs/<id>.wav and <root>/Einstellungen/musik.json (paths are relative to the folder above the settings file)."""
    (root / "Songs").mkdir(parents=True, exist_ok=True)
    (root / "Einstellungen").mkdir(exist_ok=True)
    out = []
    for i, (sid, ls, lufs, start, end) in enumerate(songs):
        (root / "Songs" / f"{sid}.wav").write_bytes(tone(300 + 40 * int(sid[1:])))
        out.append({"id": sid, "datei": f"Songs/{sid}.wav", "titel": f"Titel {sid}", "interpret": "X", "laenge_s": 3.0,
                    "lautheit": lufs, "spielstart_s": start, "ende_s": end, "ab_alter": None, "listen": ls})
    p = root / "Einstellungen" / "musik.json"
    p.write_text(json.dumps({"_hinweis": "t", "ziel_lautheit": target, "listen": lists, "ereignisse": events, "songs": out}))
    return p


def edit(p: Path, fn) -> None:
    d = json.loads(p.read_text())
    fn(d)
    p.write_text(json.dumps(d))


# ---- gain -----------------------------------------------------------------------------------------------------------
def test_gain_only_lowers_and_follows_mpvs_cubic_volume_scale():
    assert gain_for(-8, -12) == pytest.approx(0.858, abs=0.001)         # -4 dB wanted: 10 ** (-4 / 60)
    assert gain_for(-12, -12) == 1.0 and gain_for(-16, -12) == 1.0 and gain_for(None, -12) == 1.0
    assert gain_for(-6, None) == 1.0
    # what mpv does with the value: (volume / 100) ** 3 is the amplitude, the dB change the owner asked for
    for lufs in (-5.0, -8.3, -11.9):
        amp = gain_for(lufs, -12) ** 3
        assert 20 * math.log10(amp) == pytest.approx(-12 - lufs, abs=0.05)


def test_the_sync_limits_equal_the_devices():
    assert (musicsync.MAX_FILE_BYTES, musicsync.MIN_FREE_BYTES, musicsync.MAX_LIBRARY_FILES) == (
        soundlib.MAX_FILE_BYTES, soundlib.MIN_FREE_BYTES, soundlib.MAX_LIBRARY_FILES)
    assert musicsync.AUDIO_EXT == soundlib.AUDIO_EXT


# ---- the settings file ----------------------------------------------------------------------------------------------
def test_a_good_file_is_read_with_its_meaning(tmp_path):
    s = load_settings(write_world(tmp_path))
    assert s["target"] == -12 and s["stoppage_delay_s"] == 0.0
    assert [x["id"] for x in s["songs"]] == [f"s{i}" for i in range(1, 7)]
    assert s["lists"]["Tor Heim"]["shuffle"] and s["lists"]["Unterbrechung"]["shuffle"] is False
    assert s["lists"]["Eisdisco"]["id"] == "eisdisco" and s["lists"]["Freier Lauf"]["id"] == "freierlauf"
    assert s["lists"]["Warm-up"]["id"] == "ms-warm-up" and "id" not in s["lists"]["Effekte"]
    assert s["events"]["goal_home"] == {"list": "Tor Heim", "auto": True, "youth": "Warm-up"}
    assert s["events"]["intermission"] == {"list": "Pause", "auto": False, "youth": None}
    assert len(s["not_applied"]) == 1 and any("Spielende Sieg" in x for x in s["not_applied"])   # #425 AC3: nachwuchs_liste is applied


def test_tiles_get_start_points_only_in_game_lists_and_one_tile_per_playlist(tmp_path):
    s = load_settings(write_world(tmp_path))
    d = musicsync.desired(s, lambda song: "a" * 32, {"tiles": [], "playlists": []}, {"tiles": [], "playlists": [], "sounds": []})
    tiles, members = d["tiles"], d["members"]
    by = {t["id"]: t for t in tiles}
    assert len(tiles) == 11 and set(members) == {"ms-warm-up", "ms-tor-heim", "ms-unterbrechung", "ms-pause", "eisdisco", "freierlauf"}
    assert (by["ms-s1-tor-heim"]["start_ms"], by["ms-s1-tor-heim"]["end_ms"]) == (1000, 2500)
    assert (by["ms-s1-warm-up"]["start_ms"], by["ms-s1-warm-up"]["end_ms"]) == (0, None)        # Warm-up plays from 0
    assert by["ms-s5-unterbrechung"]["start_ms"] == 2000 and by["ms-s5-freierlauf"]["start_ms"] == 0
    assert by["ms-s1-tor-heim"]["stop_at_faceoff"] and not by["ms-s1-warm-up"]["stop_at_faceoff"]
    assert by["ms-s4-fx"]["kind"] == "effect" and by["ms-s4-fx"]["origin"] is None
    assert by["ms-s3-eisdisco"]["origin"] == "playlist:eisdisco" and by["ms-s1-warm-up"]["origin"] == "playlist:ms-warm-up"
    assert by["ms-s1-tor-heim"]["gain"] == gain_for(-8, -12) and by["ms-s3-pause"]["gain"] == 1.0
    assert members["ms-tor-heim"] == ["ms-s1-tor-heim", "ms-s2-tor-heim"]


@pytest.mark.parametrize("change,expect", [
    (lambda d: d["songs"][0].update(spielstart_s=3.0), "spielstart_s (3.0) is not before the end of the song"),
    (lambda d: d["songs"][0].update(spielstart_s=9.0), "not before the end"),
    (lambda d: d["songs"][0].update(ende_s=2.0, spielstart_s=2.5), "ende_s (2.0) is not behind spielstart_s"),
    (lambda d: d["songs"][0].update(ende_s=9.0), "ende_s (9.0) is behind the end"),
    (lambda d: d["songs"][0].update(listen=["Nope"]), "unknown playlist 'Nope'"),
    (lambda d: d["songs"][1].update(id="s1"), "duplicate id"),
    (lambda d: d["songs"][0].update(datei="Songs/missing.wav"), "file not found: Songs/missing.wav"),
    (lambda d: d["songs"][0].update(datei="../x.wav"), "relative path inside"),
    (lambda d: d["songs"][0].update(datei="/etc/passwd.wav"), "relative path inside"),
    (lambda d: d["songs"][0].update(datei="Songs/s1.txt"), "not an audio file"),
    (lambda d: d["songs"][0].update(id="bad id!"), "id must be"),
    (lambda d: d["songs"][0].update(lautheit="loud"), "lautheit must be a number"),
    (lambda d: d["listen"].append(dict(d["listen"][0])), "defined twice"),
    (lambda d: d["listen"][0].update(reihenfolge="mix"), "reihenfolge must be fest or zufall"),
    (lambda d: d["ereignisse"]["Pause"].update(verzoegerung_s=2), "verzoegerung_s is only for Unterbrechung"),
    (lambda d: d["ereignisse"]["Unterbrechung"].update(verzoegerung_s=31), "from 0 to 30"),
    (lambda d: d["ereignisse"]["Unterbrechung"].update(verzoegerung_s=-1), "from 0 to 30"),
    (lambda d: d["ereignisse"]["Unterbrechung"].update(verzoegerung_s="3"), "from 0 to 30"),
    (lambda d: d["ereignisse"].update(Torjubel={"liste": "Pause"}), "unknown event 'Torjubel'"),
    (lambda d: d["ereignisse"]["Pause"].update(liste="Eisdisco"), "cannot play at a game event"),
    (lambda d: d["ereignisse"]["Pause"].update(liste="Effekte"), "cannot play at a game event"),
    (lambda d: d["ereignisse"]["Pause"].update(liste="Nirgends"), "unknown playlist 'Nirgends'"),
    (lambda d: d["ereignisse"]["Pause"].update(laut=1), "unknown field 'laut'"),
    (lambda d: d["ereignisse"]["Pause"].update(nachwuchs_liste="Nirgends"), "unknown playlist 'Nirgends' in nachwuchs_liste"),    # #425 AC3
    (lambda d: d["ereignisse"]["Pause"].update(nachwuchs_liste="Eisdisco"), "cannot play at a game event (nachwuchs_liste)"),
    (lambda d: d["ereignisse"]["Pause"].update(nachwuchs_liste=7), "unknown playlist 7 in nachwuchs_liste"),
    (lambda d: d.update(ziel_lautheit="x"), "ziel_lautheit"),
    (lambda d: d.update(songs=[]), "songs: a non-empty list"),
])
def test_a_bad_file_is_refused_with_a_clear_message(tmp_path, change, expect):
    p = write_world(tmp_path)
    edit(p, change)
    with pytest.raises(SettingsError) as ei:
        load_settings(p)
    assert any(expect in m for m in ei.value.problems), ei.value.problems


def test_every_problem_is_reported_at_once(tmp_path):
    p = write_world(tmp_path)

    def worse(d):
        d["songs"][0].update(spielstart_s=9, ende_s=None)
        d["songs"][1]["listen"] = ["Nope"]
        d["ereignisse"]["Pause"]["verzoegerung_s"] = 1
    edit(p, worse)
    with pytest.raises(SettingsError) as ei:
        load_settings(p)
    assert len(ei.value.problems) == 3


def test_missing_and_broken_files(tmp_path):
    with pytest.raises(SettingsError, match="not found"):
        load_settings(tmp_path / "nope.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(SettingsError, match="not valid JSON"):
        load_settings(bad)
    bad.write_text("[]")
    with pytest.raises(SettingsError, match="JSON object"):
        load_settings(bad)


def test_the_cli_checks_the_file_before_it_needs_a_device_or_a_token(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("STADIONUHR_URL", raising=False)
    monkeypatch.delenv("STADIONUHR_TOKEN", raising=False)
    p = write_world(tmp_path)
    edit(p, lambda d: d["songs"][0].update(spielstart_s=9))
    assert apiclient.main(["music", "sync", str(p)]) == 2
    err = capsys.readouterr().err
    assert "nothing was sent" in err and "spielstart_s" in err
    assert apiclient.main(["music", "sync", str(tmp_path / "missing.json")]) == 2
    assert apiclient.main(["music", "sync", str(write_world(tmp_path / "ok"))]) == 2          # valid: now it wants the token
    assert "STADIONUHR_TOKEN" in capsys.readouterr().err


# ---- against a real local server ------------------------------------------------------------------------------------
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def world(tmp_path, monkeypatch):
    svc = make_service(tmp_path / "snd", sounds=())
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", sound=svc)
    admin = TestClient(app, client=("127.0.0.1", 1))
    admin.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
    token = admin.post("/api/admin/tokens", json={"name": "sync"}).json()["token"]
    app.state.auth.trusted_hosts = frozenset()
    port = free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.02)
    monkeypatch.setenv("STADIONUHR_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("STADIONUHR_TOKEN", token)
    calls: list[tuple[str, str]] = []
    real = apiclient.Client._open

    def spy(self, method, path, *a, **kw):
        calls.append((method, path))
        return real(self, method, path, *a, **kw)
    monkeypatch.setattr(apiclient.Client, "_open", spy)

    class W:
        pass
    w = W()
    w.svc, w.engine, w.calls, w.root, w.token = svc, engine, calls, tmp_path / "world", token
    w.admin = admin
    yield w
    srv.should_exit = True
    th.join(5)


def sync(capsys, settings: Path, *flags) -> tuple[int, str, str]:
    rc = apiclient.main(["music", "sync", str(settings), *flags])
    out = capsys.readouterr()
    return rc, out.out, out.err


LEASE = ("PUT", "/api/sound/sync-record")


def writes(calls) -> list[tuple[str, str]]:
    """Every request that changes the device, apart from the record writes that only take, refresh and give back the lease."""
    return [c for c in calls if c[0] != "GET" and c != LEASE]


def board(w) -> dict:
    return w.svc.get_board()


def record(w) -> dict:
    return w.svc._op_sync_record({}, b"", [])


def test_the_first_sync_puts_everything_on_the_device(world, capsys):
    w = world
    p = write_world(w.root)
    rc, out, err = sync(capsys, p)
    assert rc == 0, err
    b = board(w)
    tiles = {t["id"]: t for t in b["tiles"]}
    assert len(tiles) == 11 and len(w.svc.library.list()) == 6
    pls = {x["id"]: x for x in b["playlists"]}
    assert set(pls) == {"ms-warm-up", "ms-tor-heim", "ms-unterbrechung", "ms-pause", "eisdisco", "freierlauf"}
    assert pls["ms-tor-heim"]["mode"] == "shuffle" and pls["ms-unterbrechung"]["mode"] == "cycle"
    assert pls["ms-tor-heim"]["tile_ids"] == ["ms-s1-tor-heim", "ms-s2-tor-heim"]
    assert set(pls["eisdisco"]["tile_ids"]) == {"ms-s3-eisdisco", "ms-s5-eisdisco"}
    assert b["events"]["goal_home"]["playlist_id"] == "ms-tor-heim" and b["events"]["goal_home"]["auto"] is True
    assert b["events"]["stoppage"]["playlist_id"] == "ms-unterbrechung" and b["events"]["intermission"]["auto"] is False
    assert w.svc.settings()["stoppage_delay_s"] == 0.0
    assert tiles["ms-s1-tor-heim"]["start_ms"] == 1000 and tiles["ms-s1-tor-heim"]["end_ms"] == 2500
    assert tiles["ms-s1-tor-heim"]["gain"] == gain_for(-8, -12)
    names = {s["name"] for s in w.svc.library.list()}
    assert all(n.startswith("ms-") and n.endswith(".wav") for n in names)
    sounds = {t["sound_id"] for t in tiles.values()}
    assert len(sounds) == 6 and sounds == {s["id"] for s in w.svc.library.list()}
    assert "not applied: Spielende Sieg" in out and "done in" in out and "6/6" in out
    assert w.token not in out + err


def test_425_AC3_the_sync_applies_the_youth_list_and_follows_the_file(world, capsys):
    w = world
    p = write_world(w.root)
    rc, out, err = sync(capsys, p)
    assert rc == 0, err
    assert "nachwuchs_liste" not in out                                   # no longer reported as not applied
    ev = board(w)["events"]
    assert ev["goal_home"]["playlist_id"] == "ms-tor-heim" and ev["goal_home"]["youth_playlist_id"] == "ms-warm-up"
    assert "youth_playlist_id" not in ev["intermission"]
    before = json.dumps(board(w), sort_keys=True)
    assert sync(capsys, p)[0] == 0 and json.dumps(board(w), sort_keys=True) == before      # unchanged file: nothing to do
    edit(p, lambda d: d["ereignisse"]["Tor Heim"].pop("nachwuchs_liste"))                  # taken out of the file: cleared
    assert sync(capsys, p)[0] == 0
    assert "youth_playlist_id" not in board(w)["events"]["goal_home"]
    edit(p, lambda d: d["ereignisse"]["Pause"].update(nachwuchs_liste="Warm-up"))
    assert sync(capsys, p)[0] == 0 and board(w)["events"]["intermission"]["youth_playlist_id"] == "ms-warm-up"


def test_425_AC3_a_removed_youth_list_is_cleared_from_its_event(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    edit(p, lambda d: (d["ereignisse"]["Tor Heim"].pop("nachwuchs_liste"), d["listen"].__setitem__(
        slice(None), [x for x in d["listen"] if x["name"] != "Warm-up"]),
        [s.update(listen=[n for n in s["listen"] if n != "Warm-up"]) for s in d["songs"]]))
    assert sync(capsys, p)[0] == 0
    b = board(w)
    assert "ms-warm-up" not in {x["id"] for x in b["playlists"]} and "youth_playlist_id" not in b["events"]["goal_home"]


def test_a_second_run_without_changes_sends_nothing(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    before = json.dumps(board(w), sort_keys=True)
    w.calls.clear()
    rc, out, err = sync(capsys, p)
    assert rc == 0 and [c for c in w.calls if c[0] != "GET"] == [] and "no changes" in out and "nothing to change" in out
    assert json.dumps(board(w), sort_keys=True) == before         # not even the write time moved


def test_a_dry_run_prints_the_plan_and_changes_nothing(world, capsys):
    w = world
    p = write_world(w.root)
    rc, out, err = sync(capsys, p, "--dry-run")
    assert rc == 0 and writes(w.calls) == []
    assert "songs to send: 6" in out and "tiles: +11" in out and "playlists: +6" in out
    assert "stoppage delay: 3 s -> 0 s" in out and "dry run: nothing was sent" in out
    assert board(w)["tiles"] == [] and w.svc.library.list() == []
    assert sync(capsys, p)[0] == 0
    w.calls.clear()
    rc, out, err = sync(capsys, p, "--dry-run")
    assert rc == 0 and "no changes" in out and writes(w.calls) == []


def test_a_changed_start_point_or_loudness_sends_only_the_board(world, capsys):
    w = world
    p = write_world(w.root)
    sync(capsys, p)
    edit(p, lambda d: d["songs"][0].update(spielstart_s=2.0, lautheit=-4.0))
    w.calls.clear()
    rc, out, err = sync(capsys, p)
    assert rc == 0, err
    assert [c for c in writes(w.calls)] == [("PUT", "/api/sound/board")]
    t = {x["id"]: x for x in board(w)["tiles"]}["ms-s1-tor-heim"]
    assert t["start_ms"] == 2000 and t["gain"] == gain_for(-4, -12)
    assert len(w.svc.library.list()) == 6


def test_a_removed_song_goes_with_its_tiles_and_its_sound_and_nothing_else(world, capsys):
    w = world
    p = write_world(w.root)
    sync(capsys, p)
    before = {t["id"]: t for t in board(w)["tiles"]}
    sound_s5 = before["ms-s5-freierlauf"]["sound_id"]
    edit(p, lambda d: d.update(songs=[s for s in d["songs"] if s["id"] != "s5"]))
    rc, out, err = sync(capsys, p)
    assert rc == 0, err
    b = board(w)
    ids = {t["id"] for t in b["tiles"]}
    assert not {i for i in ids if "-s5-" in i} and len(ids) == 8
    assert "ms-s5-unterbrechung" not in {i for p_ in b["playlists"] for i in p_["tile_ids"]}
    assert w.svc.library.get(sound_s5) is None and len(w.svc.library.list()) == 5
    assert {i: before[i] for i in ids} == {t["id"]: t for t in b["tiles"]}         # the others are untouched
    w.calls.clear()
    assert sync(capsys, p)[0] == 0 and writes(w.calls) == []


def test_a_removed_list_goes_and_its_event_is_cleared(world, capsys):
    w = world
    p = write_world(w.root)
    sync(capsys, p)

    def drop(d):
        d["listen"] = [x for x in d["listen"] if x["name"] != "Pause"]
        for s in d["songs"]:
            s["listen"] = [n for n in s["listen"] if n != "Pause"]
        del d["ereignisse"]["Pause"], d["ereignisse"]["Spielende Sieg"]
    edit(p, drop)
    rc, out, err = sync(capsys, p)
    assert rc == 0, err
    b = board(w)
    assert "ms-pause" not in {x["id"] for x in b["playlists"]} and b["events"]["intermission"]["playlist_id"] is None
    assert "ms-s3-pause" not in {t["id"] for t in b["tiles"]}


def test_what_the_owner_made_survives_every_run(world, capsys):
    w = world
    svc = w.svc
    own_sound = svc.library.add_stream("mine.wav", io.BytesIO(tone(990)))["id"]
    hand = svc.library.add_stream("same-as-s1.wav", io.BytesIO(tone(340)))["id"]       # the content of song s1, uploaded by hand
    mine = {"id": "my-horn", "label": "Mein Horn", "sound_id": own_sound, "kind": "effect"}
    svc.put_board({"tiles": [mine], "playlists": [{"id": "meine", "name": "Meine Liste", "tile_ids": ["my-horn"]}],
                   "events": {"timeout_home": {"playlist_id": "meine", "auto": True}}})
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    b = board(w)
    assert {t["id"]: t for t in b["tiles"]}["my-horn"] == {**mine, **{t["id"]: t for t in b["tiles"]}["my-horn"]}
    assert any(x["id"] == "meine" and x["tile_ids"] == ["my-horn"] for x in b["playlists"])
    assert b["events"]["timeout_home"]["playlist_id"] == "meine"
    assert svc.library.get(own_sound) and svc.library.get(hand)
    s1 = {t["id"]: t for t in b["tiles"]}["ms-s1-warm-up"]
    assert s1["sound_id"] == hand and len(svc.library.list()) == 7              # the hand-made copy was reused, not uploaded again
    # the owner adds a tile to a synced list and to Eisdisco, then the file loses s1 and s3
    svc.put_board({**b, "tiles": b["tiles"] + [{"id": "extra", "label": "Extra", "sound_id": own_sound}],
                   "playlists": [{**x, "tile_ids": x["tile_ids"] + ["extra"]} if x["id"] in ("ms-pause", "eisdisco") else x
                                 for x in b["playlists"]]})
    edit(p, lambda d: d.update(songs=[s for s in d["songs"] if s["id"] not in ("s1", "s3")]))
    rc, out, err = sync(capsys, p)
    assert rc == 0, err
    b = board(w)
    pls = {x["id"]: x for x in b["playlists"]}
    assert pls["ms-pause"]["tile_ids"] == ["extra"] and pls["eisdisco"]["tile_ids"] == ["ms-s5-eisdisco", "extra"]
    assert "extra" in {t["id"] for t in b["tiles"]} and "my-horn" in {t["id"] for t in b["tiles"]}
    assert svc.library.get(hand) is not None, "the sound the owner uploaded by hand is never removed"
    assert svc.library.get(own_sound) is not None
    w.calls.clear()
    assert sync(capsys, p)[0] == 0 and writes(w.calls) == []


def test_a_song_uploaded_twice_in_the_file_is_sent_once(world, capsys):
    w = world
    p = write_world(w.root)
    (w.root / "Songs" / "s2.wav").write_bytes((w.root / "Songs" / "s1.wav").read_bytes())      # two songs, one content
    rc, out, err = sync(capsys, p)
    assert rc == 0, err
    assert len(w.svc.library.list()) == 5
    t = {x["id"]: x for x in board(w)["tiles"]}
    assert t["ms-s1-tor-heim"]["sound_id"] == t["ms-s2-tor-heim"]["sound_id"]


def test_an_interrupted_upload_is_continued_without_sending_songs_again(world, capsys, monkeypatch):
    w = world
    p = write_world(w.root)
    real, sent = apiclient.Client.upload, []

    def flaky(self, path, field, files, names=None):
        if len(sent) >= 4:
            raise ConnectionResetError("cable pulled")
        sent.append([f.name for f in files])
        return real(self, path, field, files, names)
    monkeypatch.setattr(apiclient.Client, "upload", flaky)
    rc, out, err = sync(capsys, p)
    assert rc == 1 and "connection failed" in err
    assert len(w.svc.library.list()) == 4 and board(w)["tiles"] == []          # nothing half-applied on the board
    assert len(w.svc.library.list()) == len(record(w)["sounds"]), "every uploaded song was recorded at once"
    monkeypatch.setattr(apiclient.Client, "upload", real)
    sent.clear()
    seen = []

    def watch(self, path, field, files, names=None):
        seen.extend(f.name for f in files)
        return real(self, path, field, files, names)
    monkeypatch.setattr(apiclient.Client, "upload", watch)
    rc, out, err = sync(capsys, p)
    assert rc == 0, err
    assert len(seen) == 2 and len(w.svc.library.list()) == 6, "only the two missing songs were sent"
    assert len(board(w)["tiles"]) == 11


def test_nothing_is_sent_while_the_clock_runs_or_a_game_is_on_the_board(world, capsys):
    w = world
    p = write_world(w.root)
    w.engine.board.goal("home")                          # a game is on the board
    rc, out, err = sync(capsys, p)
    assert rc == 3 and "a game is on the board" in err and writes(w.calls) == []
    rc, out, err = sync(capsys, p, "--dry-run")          # the plan can still be read
    assert rc == 0 and "a real run would be refused now: a game is on the board" in out and writes(w.calls) == []
    assert w.svc.library.list() == [] and board(w)["tiles"] == []


def test_nothing_is_sent_while_the_clock_runs(world, capsys):
    w = world
    p = write_world(w.root)
    w.engine.board.start_clock()
    rc, out, err = sync(capsys, p)
    assert rc == 3 and "the game clock runs" in err and writes(w.calls) == []


def test_too_little_free_space_is_found_before_the_first_upload(world, capsys):
    w = world
    p = write_world(w.root)
    w.svc.library._free = lambda path: 500 * 1024 * 1024 + 1000         # the 500 MB the device keeps, plus 1 KB
    rc, out, err = sync(capsys, p)
    assert rc == 3 and "not enough free space" in err and writes(w.calls) == []
    assert w.svc.library.list() == []


def test_a_board_that_would_not_fit_is_found_before_the_first_upload(world, capsys, monkeypatch):
    w = world
    p = write_world(w.root)
    monkeypatch.setattr(musicsync, "MAX_TILES", 5)
    rc, out, err = sync(capsys, p)
    assert rc == 3 and "11 tiles do not fit" in err and writes(w.calls) == [] and w.svc.library.list() == []


def test_start_points_the_device_would_refuse_are_found_before_the_first_upload(world, capsys):
    w = world
    svc = w.svc
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    edit(p, lambda d: d["songs"][0].update(laenge_s=12.0, spielstart_s=2.9, ende_s=11.0))       # the file claims 12 s, the device has 10
    w.calls.clear()
    rc, out, err = sync(capsys, p)
    assert rc == 3 and "do not lie inside the song" in err and writes(w.calls) == []


def test_old_library_entries_without_a_hash_are_read_first(world, capsys):
    w = world
    svc = w.svc
    hand = svc.library.add_stream("old.wav", io.BytesIO(tone(340)))["id"]            # the content of s1
    del svc.library._index[hand]["sha256"]                                           # an entry from before the hash existed
    svc.library.start_hashing()                                                      # (the device does this at its start)
    p = write_world(w.root)
    rc, out, err = sync(capsys, p)
    assert rc == 0, err
    assert {t["id"]: t for t in board(w)["tiles"]}["ms-s1-warm-up"]["sound_id"] == hand and len(svc.library.list()) == 6


def test_a_device_that_never_hashes_is_not_guessed_about(world, capsys, monkeypatch):
    w = world
    svc = w.svc
    old = svc.library.add_stream("old.wav", io.BytesIO(tone(340)))["id"]
    del svc.library._index[old]["sha256"]
    monkeypatch.setattr(musicsync, "HASH_STALL_S", 0.0)
    monkeypatch.setattr(musicsync, "POLL_S", 0.01)
    p = write_world(w.root)
    rc, out, err = sync(capsys, p)
    assert rc == 3 and "still reading 1 of its songs and makes no progress" in err and writes(w.calls) == []


def test_the_stoppage_delay_is_left_alone_when_the_file_has_none(world, capsys):
    w = world
    p = write_world(w.root)
    edit(p, lambda d: d["ereignisse"]["Unterbrechung"].pop("verzoegerung_s"))
    assert sync(capsys, p)[0] == 0 and w.svc.settings()["stoppage_delay_s"] == 3.0
    edit(p, lambda d: d["ereignisse"]["Unterbrechung"].update(verzoegerung_s=1.5))
    rc, out, err = sync(capsys, p, "--dry-run")
    assert "stoppage delay: 3 s -> 1.5 s" in out and w.svc.settings()["stoppage_delay_s"] == 3.0
    assert sync(capsys, p)[0] == 0 and w.svc.settings()["stoppage_delay_s"] == 1.5
    w.calls.clear()
    assert sync(capsys, p)[0] == 0 and writes(w.calls) == []                       # the delay counts as "no change" too


def test_a_wrong_token_prints_the_http_error_and_never_the_token(world, capsys, monkeypatch):
    monkeypatch.setenv("STADIONUHR_TOKEN", "su_" + "z" * 43)
    rc, out, err = sync(capsys, write_world(world.root))
    assert rc == 1 and "401" in err and "su_zzz" not in out + err


def test_the_owners_effect_list_makes_effect_tiles_and_ids_stay_stable(world, capsys):
    w = world
    p = write_world(w.root)
    sync(capsys, p)
    t = {x["id"]: x for x in board(w)["tiles"]}["ms-s4-fx"]
    assert t["kind"] == "effect" and t["label"] == "Titel s4" and t["start_ms"] == 0 and t["end_ms"] is None
    assert t["gain"] == gain_for(-6, -12)
    assert not any(x["tile_ids"] and "ms-s4-fx" in x["tile_ids"] for x in board(w)["playlists"])


# ---- a real `serve --mock` process ----------------------------------------------------------------------------------
def test_a_real_mock_server_takes_the_sync_and_a_second_run_changes_nothing(tmp_path, monkeypatch, capsys):
    import http.cookiejar
    import urllib.request
    port = free_port()
    data = tmp_path / "data"
    log = open(tmp_path / "server.log", "wb")
    proc = subprocess.Popen([sys.executable, "-m", "stadionuhr", "serve", "--mock", "--host", "127.0.0.1", "--http-port", str(port),
                             "--data", str(data), "--captures", str(tmp_path / "cap")], stdout=log, stderr=log,
                            cwd=Path(__file__).resolve().parent.parent)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(300):
            try:
                urllib.request.urlopen(base + "/api/state", timeout=1).read()
                break
            except OSError:
                time.sleep(0.1)
        jar = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

        def post(path, body):
            req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
            return json.loads(op.open(req, timeout=10).read())
        post("/api/admin/unlock", {"pin": "0000"})
        monkeypatch.setenv("STADIONUHR_URL", base)
        monkeypatch.setenv("STADIONUHR_TOKEN", post("/api/admin/tokens", {"name": "t"})["token"])
        p = write_world(tmp_path / "w")
        rc, out, err = sync(capsys, p)
        assert rc == 0, err
        lib = json.loads(urllib.request.urlopen(urllib.request.Request(
            base + "/api/sound/library", headers={"Authorization": "Bearer " + __import__("os").environ["STADIONUHR_TOKEN"]})).read())
        assert len(lib["sounds"]) == 6 and all(len(s["sha256"]) == 64 for s in lib["sounds"])
        rc, out, err = sync(capsys, p)
        assert rc == 0 and "no changes" in out, out
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        log.close()


def test_the_board_limit_is_the_one_the_sync_checks_against():
    assert musicsync.MAX_TILES == MAX_TILES == 1000


# ---- ownership is the device's record, never a name or id prefix (review of PR 171) ---------------------------------------
def adm(w):
    return {"Authorization": f"Bearer {w.token}"}


def test_the_record_names_exactly_what_the_sync_made(world, capsys):
    w = world
    assert sync(capsys, write_world(w.root))[0] == 0
    rec = record(w)
    b = board(w)
    assert set(rec["tiles"]) == {t["id"] for t in b["tiles"]} and len(rec["tiles"]) == 11
    assert set(rec["playlists"]) == {"ms-warm-up", "ms-tor-heim", "ms-unterbrechung", "ms-pause"}      # not the app's own lists
    assert set(rec["sounds"]) == {x["id"] for x in w.svc.library.list()}


def test_S1_a_song_the_owner_adds_to_a_synced_list_in_the_editor_survives(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    own = w.svc.library.add_stream("mine.wav", io.BytesIO(tone(990)))["id"]
    r = w.admin.put("/api/sound/playlists/ms-pause", json={"add_sound_ids": [own]}, headers=adm(w))
    r.raise_for_status()
    added = [t for t in {x["id"]: x for x in board(w)["playlists"]}["ms-pause"]["tile_ids"] if t != "ms-s3-pause"]
    assert len(added) == 1 and added[0].startswith("ms-pause-")            # the editor's own id looks like the sync's
    assert sync(capsys, p)[0] == 0
    tiles = {t["id"] for t in board(w)["tiles"]}
    pl = {x["id"]: x for x in board(w)["playlists"]}["ms-pause"]
    assert added[0] in tiles and pl["tile_ids"] == ["ms-s3-pause", added[0]]
    edit(p, lambda d: d.update(songs=[x for x in d["songs"] if x["id"] != "s3"]))              # the file drops the synced song
    assert sync(capsys, p)[0] == 0
    assert {x["id"]: x for x in board(w)["playlists"]}["ms-pause"]["tile_ids"] == [added[0]]


def test_S2_a_hand_upload_named_like_the_sync_names_is_kept(world, capsys):
    w = world
    p = write_world(w.root)
    mine = w.svc.library.add_stream("ms-jingle.wav", io.BytesIO(tone(1234)))["id"]
    assert sync(capsys, p)[0] == 0
    assert sync(capsys, p)[0] == 0
    assert w.svc.library.get(mine) is not None and mine not in record(w)["sounds"]


def test_S3_a_tile_with_an_ms_id_of_the_owner_is_kept_and_its_id_is_never_taken(world, capsys):
    w = world
    own = w.svc.library.add_stream("mine.wav", io.BytesIO(tone(990)))["id"]
    w.svc.put_board({"tiles": [{"id": "ms-mine", "label": "Mine", "sound_id": own},
                               {"id": "ms-s1-warm-up", "label": "Der Besitzer", "sound_id": own}], "playlists": [], "events": {}})
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    t = {x["id"]: x for x in board(w)["tiles"]}
    assert t["ms-mine"]["label"] == "Mine" and t["ms-s1-warm-up"]["label"] == "Der Besitzer" and t["ms-s1-warm-up"]["sound_id"] == own
    assert "ms-s1-warm-up-2" in t and "ms-s1-warm-up-2" in record(w)["tiles"] and "ms-mine" not in record(w)["tiles"]
    assert sync(capsys, p)[0] == 0
    edit(p, lambda d: d.update(songs=[x for x in d["songs"] if x["id"] != "s1"]))
    assert sync(capsys, p)[0] == 0
    t = {x["id"]: x for x in board(w)["tiles"]}
    assert "ms-mine" in t and "ms-s1-warm-up" in t and "ms-s1-warm-up-2" not in t


def test_a_device_without_a_record_owns_nothing_and_adopts_what_matches_exactly(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    before = json.dumps(board(w), sort_keys=True)
    w.svc._op_put_sync_record({}, json.dumps({"v": 1, "tiles": [], "playlists": [], "sounds": []}).encode(), [])    # the record is lost
    w.calls.clear()
    rc, out, err = sync(capsys, p, "--dry-run")
    assert rc == 0 and "tiles: +0 ~0 -0" in out and "to remove: 0" in out
    assert sync(capsys, p)[0] == 0
    assert json.dumps(board(w), sort_keys=True) == before                  # same ids: everything matched exactly and was adopted
    assert len(record(w)["tiles"]) == 11 and len(record(w)["playlists"]) == 4
    assert record(w)["sounds"] == [], "sounds are never adopted: a hand upload with the same content must not be removed later"
    edit(p, lambda d: d.update(songs=[x for x in d["songs"] if x["id"] != "s5"]))
    assert sync(capsys, p)[0] == 0
    assert not [t for t in board(w)["tiles"] if "-s5-" in t["id"]]          # adopted tiles can be removed again
    assert len(w.svc.library.list()) == 6                                  # the sound itself stays: it was never recorded


def test_S4_the_app_own_lists_keep_their_settings_and_the_owners_tiles_come_first(world, capsys):
    w = world
    own = w.svc.library.add_stream("mine.wav", io.BytesIO(tone(990)))["id"]
    w.svc.put_board({"tiles": [{"id": "t1", "label": "Mine", "sound_id": own}, {"id": "t2", "label": "Mine 2", "sound_id": own}],
                     "playlists": [{"id": "eisdisco", "name": "Eisdisco", "tile_ids": ["t1", "t2"], "mode": "cycle", "repeat": False}],
                     "events": {}})
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    pl = {x["id"]: x for x in board(w)["playlists"]}["eisdisco"]
    assert (pl["mode"], pl["repeat"], pl["name"]) == ("cycle", False, "Eisdisco")
    assert pl["tile_ids"][:2] == ["t1", "t2"] and len(pl["tile_ids"]) == 4
    assert [t["id"] for t in board(w)["tiles"]][:2] == ["t1", "t2"]
    w.calls.clear()
    assert sync(capsys, p)[0] == 0 and writes(w.calls) == []


def test_S5_an_event_the_file_does_not_name_keeps_its_binding_and_lead_in(world, capsys):
    w = world
    own = w.svc.library.add_stream("horn.wav", io.BytesIO(tone(700)))["id"]
    w.svc.put_board({"tiles": [{"id": "t1", "label": "Horn", "sound_id": own, "kind": "effect"},
                               {"id": "t2", "label": "Song", "sound_id": own, "kind": "song"}],
                     "playlists": [{"id": "pl1", "name": "Mine", "tile_ids": ["t2"]}],
                     "events": {"penalty_home": {"playlist_id": "pl1", "auto": True, "lead_id": "t1", "combo": "after", "gap_ms": 0}}})
    before = board(w)["events"]["penalty_home"]
    edit(p := write_world(w.root), lambda d: d["ereignisse"].pop("Pause"))
    assert sync(capsys, p)[0] == 0
    assert board(w)["events"]["penalty_home"] == before


def test_a_list_named_like_an_app_list_is_that_list(world, capsys):
    w = world
    lists = LISTS + [{"name": "Training", "spielstart": False, "reihenfolge": "fest", "stopp_beim_bully": False}]
    songs = [(sg[0], sg[1] + (["Training"] if sg[0] == "s6" else []), *sg[2:]) for sg in SONGS]
    p = write_world(w.root, songs=songs, lists=lists)
    assert sync(capsys, p)[0] == 0
    ids = {x["id"] for x in board(w)["playlists"]}
    assert "training" in ids and "ms-training" not in ids      # Training is the app's own list (issue #179), never a second one


# ---- the rest of the review ------------------------------------------------------------------------------------------
def test_an_entry_whose_file_vanished_does_not_block_the_sync(world, capsys):
    w = world
    svc = w.svc
    gone = svc.library.add_stream("gone.wav", io.BytesIO(tone(222)))["id"]
    del svc.library._index[gone]["sha256"]
    (svc.library.root / svc.library.get(gone)["file"]).unlink()
    p = write_world(w.root)
    rc, out, err = sync(capsys, p)
    assert rc == 0, err
    assert "warning: 1 library entries have no file on the device and are skipped (gone.wav)" in out
    assert out.strip().splitlines()[-1].startswith("warning:") and svc.library.get(gone) is not None
    assert len(board(w)["tiles"]) == 11


def test_the_hash_wait_follows_progress_and_gives_up_only_without_it(world, capsys, monkeypatch):
    w = world
    svc = w.svc
    ids = [svc.library.add_stream(f"old{i}.wav", io.BytesIO(tone(400 + i)))["id"] for i in range(3)]
    for i in ids:
        del svc.library._index[i]["sha256"]
    monkeypatch.setattr(musicsync, "HASH_STALL_S", 0.3)
    monkeypatch.setattr(musicsync, "POLL_S", 0.12)
    real = apiclient.Client.call
    polls = []

    def hashing(self, method, path, *a, **kw):
        if (method, path) == ("GET", "/api/sound/library"):
            polls.append(1)
            if len(polls) in (2, 3, 4):                              # the device hashes one file per poll: progress each time
                svc.library._index[ids[len(polls) - 2]]["sha256"] = "ab" * 32
        return real(self, method, path, *a, **kw)
    monkeypatch.setattr(apiclient.Client, "call", hashing)
    rc, out, err = sync(capsys, write_world(w.root), "--dry-run")
    assert rc == 0, err
    assert out.count("waiting: the device is reading its songs") >= 3 and len(polls) >= 4, out      # longer than the stall time in total


def test_the_upload_stops_when_a_game_appears_between_two_files(world, capsys, monkeypatch):
    w = world
    p = write_world(w.root)
    real, n = apiclient.Client.upload, []

    def upload_then_goal(self, path, field, files, names=None):
        out = real(self, path, field, files, names)
        n.append(1)
        if len(n) == 2:
            w.engine.board.goal("home")                              # a game appears on the board
        return out
    monkeypatch.setattr(apiclient.Client, "upload", upload_then_goal)
    rc, out, err = sync(capsys, p)
    assert rc == 3 and "a game is on the board: the upload stopped after 2 of 6 songs" in err and "the next run continues" in err
    assert len(w.svc.library.list()) == 2 and board(w)["tiles"] == [] and len(record(w)["sounds"]) == 2
    monkeypatch.setattr(apiclient.Client, "upload", real)
    w.engine.board.goal("home", -1)
    w.engine.board.__dict__.pop("x", None)


def test_a_refusal_after_the_upload_says_that_songs_were_uploaded(world, capsys):
    w = world
    p = write_world(w.root)
    # the file claims 12 s for a 3 s song: the check before the upload passes, the device (10 s per fake file) refuses it after
    edit(p, lambda d: d["songs"][0].update(laenge_s=12.0, spielstart_s=2.9, ende_s=11.0))
    rc, out, err = sync(capsys, p)
    assert rc == 3 and "do not lie inside the song" in err
    assert "6 songs were uploaded and stay on the device" in err and "nothing was changed" not in err
    assert len(w.svc.library.list()) == 6 and board(w)["tiles"] == []


def test_a_refusal_before_any_upload_says_nothing_was_changed(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    edit(p, lambda d: d["songs"][0].update(laenge_s=12.0, spielstart_s=11.5, ende_s=None))      # past the 10 s the device knows
    rc, out, err = sync(capsys, p)
    assert rc == 3 and "do not lie inside the song" in err and "nothing was changed" in err


def test_the_record_endpoint_is_admin_only_and_checks_its_input(world):
    w = world
    h = adm(w)
    assert {k: v for k, v in w.admin.get("/api/sound/sync-record", headers=h).json().items() if k != "now"} == {
        "v": 1, "tiles": [], "playlists": [], "sounds": []}
    ok = {"v": 1, "tiles": ["ms-a", "ms-a"], "playlists": ["ms-p"], "sounds": ["a" * 32]}
    assert w.admin.put("/api/sound/sync-record", json=ok, headers=h).json()["tiles"] == ["ms-a"]
    for bad in ({"v": 2}, {"tiles": ["a/b"]}, {"sounds": ["xyz"]}, {"playlists": "x"}, [], {"tiles": ["a"] * 1001}):
        r = w.admin.put("/api/sound/sync-record", json=bad, headers=h)
        assert r.status_code == 422, (bad, r.status_code)
    assert w.admin.put("/api/sound/sync-record", content=b"x" * 300_000, headers=h).status_code in (413, 422)
    viewer = TestClient(w.admin.app, client=("10.9.9.9", 1))
    assert viewer.get("/api/sound/sync-record").status_code in (401, 403)
    assert viewer.put("/api/sound/sync-record", json=ok).status_code in (401, 403)
    assert w.admin.get("/api/sound/sync-record", headers=h).json()["tiles"] == ["ms-a"]
