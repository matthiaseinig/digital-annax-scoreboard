"""Issue #179 point 6: a stored playlist order on the device (``rank`` and ``group`` per playlist on the board, normalised,
kept by edits and backups) that the music sync writes from the settings file's list order and the optional ``gruppe``."""
import json

import pytest
from sound_fakes import board as mkboard
from sound_fakes import make_service, tile
from test_musicsync import LISTS, board, edit, sync, world, writes, write_world  # noqa: F401  (world is a fixture)

from stadionuhr.musicsync import SettingsError, load_settings
from stadionuhr.sound.board import GROUPS, normalize_board

SID = "0" * 32


def lists_of(b):
    return {p["id"]: p for p in b["playlists"]}


def test_rank_and_group_are_kept_and_checked_by_the_board():
    raw = mkboard([tile("a")], [("p", ["a"], None), ("q", ["a"], None), ("r", ["a"], None)])
    raw["playlists"][0].update(rank=3, group="spiel")
    raw["playlists"][1].update(rank=-1, group="nonsense")
    raw["playlists"][2].update(rank=True, group=7)
    got = lists_of(normalize_board(raw))
    assert (got["p"]["rank"], got["p"]["group"]) == (3, "spiel")
    assert "rank" not in got["q"] and "group" not in got["q"]
    assert "rank" not in got["r"] and "group" not in got["r"]
    assert GROUPS == ("spiel", "eisdisco", "weitere", "eigene")
    again = lists_of(normalize_board(normalize_board(raw)))
    assert again["p"]["rank"] == 3


def test_an_edit_and_the_view_keep_the_order(tmp_path):
    svc = make_service(tmp_path, sounds=("a", "b"))
    pid = svc.create_playlist("Meine")["id"]
    b = svc.get_board()
    b["playlists"] = [{**p, "rank": 4, "group": "weitere"} if p["id"] == pid else p for p in b["playlists"]]
    svc.put_board(b)
    view = svc.update_playlist(pid, name="Meine 2", add_sound_ids=[svc.ids["a"]])
    assert (view["rank"], view["group"]) == (4, "weitere")
    again = svc.update_playlist(pid, shuffle=True)
    assert (again["rank"], again["group"]) == (4, "weitere")
    free = next(p for p in svc.playlists() if p["id"] == "freierlauf")
    assert free["rank"] is None and free["group"] is None


def test_the_settings_file_gives_the_order_and_the_group(tmp_path):
    p = write_world(tmp_path)
    s = load_settings(p)
    names = [n for n in s["lists"] if n != "Effekte"]
    assert [s["lists"][n]["rank"] for n in names] == list(range(len(names)))
    assert all(s["lists"][n]["group"] is None for n in names)
    edit(p, lambda d: [d["listen"][0].update(gruppe="Spiel"), d["listen"][5].update(gruppe="eisdisco"),
                       d["listen"][6].update(gruppe=" Weitere ")])
    s = load_settings(p)
    assert (s["lists"]["Warm-up"]["group"], s["lists"]["Eisdisco"]["group"], s["lists"]["Freier Lauf"]["group"]) == (
        "spiel", "eisdisco", "weitere")


@pytest.mark.parametrize("value", ["Mannschaft", 3, ""])
def test_an_unknown_group_is_refused(tmp_path, value):
    p = write_world(tmp_path)
    edit(p, lambda d: d["listen"][0].update(gruppe=value))
    with pytest.raises(SettingsError) as ei:
        load_settings(p)
    assert any("gruppe" in m for m in ei.value.problems), ei.value.problems


def test_the_sync_writes_rank_and_group_and_a_second_run_changes_nothing(world, capsys):
    w = world
    p = write_world(w.root)
    edit(p, lambda d: [d["listen"][0].update(gruppe="Spiel"), d["listen"][5].update(gruppe="Eisdisco")])
    assert sync(capsys, p)[0] == 0
    got = lists_of(board(w))
    names = [x["name"] for x in LISTS if x["name"] != "Effekte"]
    ids = {x["name"]: x["id"] for x in board(w)["playlists"]}
    assert [got[ids[n]]["rank"] for n in names] == list(range(len(names)))
    assert got[ids["Warm-up"]]["group"] == "spiel" and got[ids["Eisdisco"]]["group"] == "eisdisco"
    assert "group" not in got[ids["Pause"]]
    w.calls.clear()
    rc, out, err = sync(capsys, p)
    assert rc == 0 and writes(w.calls) == [] and "nothing to change" in out


def test_a_changed_order_or_group_in_the_file_reaches_the_device(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    edit(p, lambda d: (d["listen"].reverse(), d["listen"][0].update(gruppe="Weitere")))
    w.calls.clear()
    rc, out, err = sync(capsys, p)
    assert rc == 0, err
    assert writes(w.calls) == [("PUT", "/api/sound/board")]
    got = lists_of(board(w))
    assert got["freierlauf"]["rank"] == 0 and got["freierlauf"]["group"] == "weitere"
    assert got["ms-warm-up"]["rank"] == len([x for x in LISTS if x["name"] != "Effekte"]) - 1
    edit(p, lambda d: d["listen"][0].pop("gruppe"))
    assert sync(capsys, p)[0] == 0
    assert "group" not in lists_of(board(w))["freierlauf"]


def test_the_owners_own_list_keeps_no_order_and_the_backup_restores_it(world, capsys):
    w = world
    p = write_world(w.root)
    assert sync(capsys, p)[0] == 0
    w.svc.put_board({**board(w), "playlists": board(w)["playlists"] + [
        {"id": "mine1", "name": "Meine", "tile_ids": [], "mode": "cycle", "repeat": True}]})
    got = lists_of(board(w))
    assert "rank" not in got["mine1"] and got["ms-pause"]["rank"] is not None
    assert json.loads(json.dumps(board(w)))["playlists"][0].get("rank") is not None


def test_eiskunstlauf_and_training_are_the_apps_own_lists(world, capsys):
    """Like Eisdisco and Freier Lauf: ids eiskunstlauf and training, so a sync never makes a second list of the same name."""
    w = world
    lists = LISTS + [{"name": "Eiskunstlauf", "spielstart": False, "reihenfolge": "fest", "stopp_beim_bully": False},
                     {"name": "Training", "spielstart": False, "reihenfolge": "zufall", "stopp_beim_bully": False}]
    p = write_world(w.root, lists=lists)
    edit(p, lambda d: d["songs"][5]["listen"].extend(["Eiskunstlauf", "Training"]))
    s = load_settings(p)
    assert s["lists"]["Eiskunstlauf"]["id"] == "eiskunstlauf" and s["lists"]["Training"]["id"] == "training"
    assert sync(capsys, p)[0] == 0
    names = [x["name"] for x in board(w)["playlists"]]
    assert names.count("Eiskunstlauf") == 1 and names.count("Training") == 1
    assert {x["id"] for x in board(w)["playlists"]} >= {"eiskunstlauf", "training"}
    edit(p, lambda d: d["ereignisse"]["Pause"].update(liste="Training"))
    with pytest.raises(SettingsError):
        load_settings(p)
