"""Issue #425: in a youth game an event with a ``youth_playlist_id`` (the sync's ``nachwuchs_liste``) plays that list, every
other game plays ``playlist_id``. Same list for the automatic event and for the key; a youth list without a playable song
plays the normal list; the play position of each list is its own; an old board loads as before and the previous release
reads a board written now."""
import json
import subprocess
import sys

import pytest
from sound_fakes import board, make_service, tile

from stadionuhr.cup import CUP_PRESETS
from stadionuhr.presets import PRESETS
from stadionuhr.sound.board import default_board, normalize_board
from stadionuhr.sound.errors import SoundError
from stadionuhr.sound.events import YOUTH_PRESETS, youth_game
from stadionuhr.state import Scoreboard

# AC1: every built-in mode (also those of the Celtics Cup, #394) and whether it is a youth game. A new preset fails this table until someone decides.
YOUTH = {"DEB_SENIOR": False, "BEV_BAYERNLIGA": False, "DEB_U20": False, "DEB_U17": True, "DEB_U15": True, "DEB_U13": True,
         "DEB_U11_D": True, "DEB_U11_A": True, "DEB_U9_A": True, "DEB_U9_B": True, "DEB_U7": True, "U11_TURNIER_GRUPPE": True,
         "U11_TURNIER_PLATZ": True, "FRIENDLY": False, "FRIENDLY_SHORT": False, "HOBBY_2X30": False, "TRAINING": False,
         "CUP_1X20_STOP": True, "CUP_1X20_RUN": True, "CUP_U20_1X20_STOP": False, "CUP_U20_1X20_RUN": False}


class Game:
    def __init__(self, svc, preset):
        self.svc, self.b = svc, Scoreboard(preset=preset)
        self.feed()

    def feed(self):
        self.svc.on_state(self.b.snapshot())

    def do(self, fn, *a):
        fn(*a)
        self.feed()


def setup(tmp_path, preset, youth=("y1",), normal=("n1",), event="penalty_guest"):
    svc = make_service(tmp_path)
    ids = svc.ids
    tiles = [tile("n1", ids["a"], stop_at_faceoff=False), tile("n2", ids["c"], stop_at_faceoff=False),
             tile("y1", ids["b"], stop_at_faceoff=False), tile("y2", ids["d"], stop_at_faceoff=False)]
    lists = [("pn", list(normal), "cycle"), ("py", list(youth), "cycle")]
    svc.put_board(board(tiles, lists, {event: {"playlist_id": "pn", "youth_playlist_id": "py", "auto": True}}))
    return svc, Game(svc, preset)


def playing(svc, event="penalty_guest"):
    return [v.track.tile_id for v in svc.mixer.voices if v.origin == f"event:{event}"]


def penalty(g):
    g.do(g.b.add_penalty, "guest", 2, 9)


def key(svc, event="penalty_guest"):
    return svc.play_event(event)["tile_id"]


def test_AC1_every_preset_is_decided_and_youth_game_follows_the_table():
    assert set(YOUTH) == {*PRESETS, *CUP_PRESETS}, "a new or removed preset needs a decision in this table"
    for k in YOUTH:
        assert youth_game({"preset": k}) is YOUTH[k], k
    assert YOUTH_PRESETS == {k for k, v in YOUTH.items() if v}
    assert youth_game({"preset": "CUSTOM_MY_MODE"}) is False and youth_game({}) is False and youth_game(None) is False


@pytest.mark.parametrize("preset,want", [("DEB_U13", "y1"), ("DEB_U7", "y1"), ("DEB_U20", "n1"), ("DEB_SENIOR", "n1"),
                                         ("HOBBY_2X30", "n1"), ("FRIENDLY", "n1")])
def test_AC1_a_penalty_plays_the_youth_list_in_a_youth_game_and_the_normal_list_otherwise(tmp_path, preset, want):
    svc, g = setup(tmp_path, preset)
    penalty(g)
    assert playing(svc) == [want]


@pytest.mark.parametrize("preset,want", [("DEB_U13", "y1"), ("DEB_SENIOR", "n1")])
def test_AC1_the_key_plays_the_same_list_as_the_automatic_event(tmp_path, preset, want):
    svc, _ = setup(tmp_path, preset)
    assert key(svc) == want


def test_AC2_an_event_without_a_youth_list_plays_the_normal_list_in_a_youth_game(tmp_path):
    svc, g = setup(tmp_path, "DEB_U13", normal=("n1", "n2"))
    svc.set_event("penalty_guest", "pn", youth_playlist_id=None)
    penalty(g)
    assert playing(svc) == ["n1"]
    svc.stop()
    assert key(svc) == "n2"


def test_AC2_an_empty_youth_list_plays_the_normal_list(tmp_path):
    svc, g = setup(tmp_path, "DEB_U13", youth=(), normal=("n1", "n2"))
    penalty(g)
    assert playing(svc) == ["n1"]
    svc.stop()
    assert key(svc) == "n2"


def test_AC2_a_youth_list_without_a_playable_song_plays_the_normal_list(tmp_path):
    svc = make_service(tmp_path)
    svc.put_board(board([tile("n1", svc.ids["a"], stop_at_faceoff=False), tile("y1", None)],
                        [("pn", ["n1"], "cycle"), ("py", ["y1"], "cycle")],
                        {"penalty_guest": {"playlist_id": "pn", "youth_playlist_id": "py", "auto": True}}))
    g = Game(svc, "DEB_U13")
    penalty(g)
    assert playing(svc) == ["n1"]


def test_AC4_a_mode_change_before_the_game_switches_the_lists_at_once(tmp_path):
    svc, g = setup(tmp_path, "DEB_SENIOR")
    assert key(svc) == "n1"
    svc.stop()
    g.do(g.b.change_preset, "DEB_U13")
    assert key(svc) == "y1"
    svc.stop()
    g.do(g.b.change_preset, "DEB_SENIOR")
    assert key(svc) == "n1"


def test_AC4_a_restart_keeps_the_lists(tmp_path):
    svc, _ = setup(tmp_path, "DEB_U13")
    stored = json.loads((tmp_path / "soundboard.json").read_text())
    assert stored["events"]["penalty_guest"]["youth_playlist_id"] == "py"
    from stadionuhr.config import Config
    from stadionuhr.sound.service import SoundService
    svc2 = SoundService(tmp_path, Config(tmp_path), player=svc.fake_player, run=svc.runner, clock=svc.fake_clock,
                        start_thread=False, library=svc.library)
    g2 = Game(svc2, "DEB_U13")
    assert svc2.get_board()["events"]["penalty_guest"]["youth_playlist_id"] == "py"
    assert g2.svc.play_event("penalty_guest")["tile_id"] == "y1"


def test_AC4_each_list_keeps_its_own_play_position(tmp_path):
    svc, g = setup(tmp_path, "DEB_SENIOR", youth=("y1", "y2"), normal=("n1", "n2"))
    assert key(svc) == "n1"
    svc.stop()
    g.do(g.b.change_preset, "DEB_U13")
    assert key(svc) == "y1"
    svc.stop()
    assert key(svc) == "y2"
    svc.stop()
    g.do(g.b.change_preset, "DEB_SENIOR")
    assert key(svc) == "n2"                  # the normal list went on where it stood, the youth plays did not move it


def test_AC3_the_panel_route_sets_and_clears_the_youth_list_and_refuses_unknown_and_own_lists(tmp_path):
    svc, _ = setup(tmp_path, "DEB_U13")
    assert "youth_playlist_id" not in svc.set_event("penalty_guest", "pn", youth_playlist_id=None)
    assert svc.set_event("penalty_guest", "pn", youth_playlist_id="py")["youth_playlist_id"] == "py"
    assert svc.set_event("penalty_guest", "pn", auto=False)["youth_playlist_id"] == "py"       # left alone when not named
    with pytest.raises(SoundError) as e:
        svc.set_event("penalty_guest", "pn", youth_playlist_id="nirgends")
    assert e.value.status == 404
    with pytest.raises(SoundError) as e:
        svc.set_event("penalty_guest", "pn", youth_playlist_id="eisdisco")
    assert e.value.status == 409


def test_AC3_the_api_body_takes_the_field_and_the_list_view_names_both_events(tmp_path):
    from stadionuhr.api_sound import EventSet
    assert "youth_playlist_id" in EventSet(playlist_id="pn", youth_playlist_id="py").model_fields_set
    assert "youth_playlist_id" not in EventSet(playlist_id="pn").model_fields_set
    svc, _ = setup(tmp_path, "DEB_U13")
    assert {p["id"]: p["bound"] for p in svc.playlists()}["py"] == ["penalty_guest"]


def test_AC3_deleting_the_youth_list_clears_the_binding_and_the_normal_list_stays(tmp_path):
    svc, _ = setup(tmp_path, "DEB_U13")
    svc.delete_playlist("py")
    b = svc.get_board()["events"]["penalty_guest"]
    assert "youth_playlist_id" not in b and b["playlist_id"] == "pn"


def test_AC3_a_backup_of_the_board_keeps_both_lists(tmp_path):
    svc, _ = setup(tmp_path, "DEB_U13")
    raw = json.loads(json.dumps(svc.get_board()))
    svc2 = make_service(tmp_path / "other")
    svc2.put_board(raw)
    b = svc2.get_board()["events"]["penalty_guest"]
    assert (b["playlist_id"], b["youth_playlist_id"]) == ("pn", "py")


def test_AC2_an_old_board_without_the_field_loads_as_before():
    raw = {"format": "stadionuhr-soundboard", "v": 1, "tiles": [], "playlists": [{"id": "pn", "name": "pn", "tile_ids": []}],
           "events": {"penalty_guest": {"playlist_id": "pn", "auto": True, "lead_id": None, "combo": "after", "gap_ms": 0}}}
    b = normalize_board(raw)["events"]["penalty_guest"]
    assert b == {"playlist_id": "pn", "auto": True, "lead_id": None, "combo": "after", "gap_ms": 0}
    assert not any("youth_playlist_id" in x for x in default_board()["events"].values())
    bad = json.loads(json.dumps(raw))
    bad["events"]["penalty_guest"]["youth_playlist_id"] = "gone"
    with pytest.raises(SoundError):
        normalize_board(bad)


def test_AC3_the_previous_release_reads_a_board_written_now(tmp_path):
    """git fa3f94c (the release before this change): its real board.py normalizes a board with a youth list as before."""
    src = tmp_path / "old"
    src.mkdir()
    try:
        tar = subprocess.run(["git", "archive", "fa3f94c", "stadionuhr/sound", "stadionuhr/__init__.py"], check=True, capture_output=True,
                             cwd=__file__.rsplit("/tests/", 1)[0]).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        pytest.skip("commit fa3f94c is not in this clone")
    subprocess.run(["tar", "-x", "-C", str(src)], input=tar, check=True)
    svc, _ = setup(tmp_path / "new", "DEB_U13")
    (tmp_path / "board.json").write_text(json.dumps(svc.get_board()))
    code = ("import json,sys; from stadionuhr.sound.board import normalize_board; "
            "b=normalize_board(json.load(open(sys.argv[1]))); print(json.dumps(b['events']['penalty_guest']))")
    out = subprocess.run([sys.executable, "-c", code, str(tmp_path / "board.json")], check=True, capture_output=True, text=True,
                         cwd=src, env={"PYTHONPATH": str(src), "PATH": ""})
    old = json.loads(out.stdout)
    assert old["playlist_id"] == "pn" and old["auto"] is True            # the old release keeps the normal list and drops only the new field
