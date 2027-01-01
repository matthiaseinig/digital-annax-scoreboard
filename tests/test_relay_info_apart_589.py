"""#589: the relay's game info puts team names and crests on the board only while the game is still not held apart at the moment
of applying, also after a crest download that took seconds ("Neues Spiel", then "Vorheriges Spiel fortsetzen" meanwhile).

AC1 names and crests go on only if the board takes them at that moment (gameinfo.py re-checks ``enabled`` before every apply, and
    the clock's hooks check it again under the board lock, the lock a resume holds);
AC2 a delayed crest download reproduces it."""
import hashlib

import pytest
from fastapi.testclient import TestClient
from hd_fakes import red_on_white

from stadionuhr.engine import Engine
from stadionuhr.horelay.gameinfo import GameInfo
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import FakeHo

GAME = "6f1c2a3e-4b5d-4e6f-8a7b-9c0d1e2f3a4b"
CREST = red_on_white()


def team(name, short=None, bg=None, logo=None):
    return {"name": name, "short": short, "bg": bg, "ink": None, "logo": logo}


def info(rev, home, guest, game=GAME):
    return {"t": "game-info", "rev": rev, "game": game, "home": home, "guest": guest, "rosters": 0}


class Hooks:
    """The board takes team data while ``on``; ``during_fetch`` runs inside the crest download (the resume meanwhile)."""

    def __init__(self, during_fetch=None):
        self.on, self.during_fetch = True, during_fetch
        self.crests, self.applied, self.crest_on = {}, [], {}

    def enabled(self):
        return self.on

    def fetch_logo(self, path):
        if self.during_fetch:
            self.during_fetch(self)
        return CREST

    def store_crest(self, data):
        cid = hashlib.sha256(data).hexdigest()[:16]
        self.crests[cid] = data
        return cid

    def crest_exists(self, cid):
        return cid in self.crests

    def apply_team(self, s, name, short, bg):
        self.applied.append((s, name))
        if s == "home" and getattr(self, "held_after_home", False):
            self.on = False

    def apply_crest(self, s, cid):
        self.crest_on[s] = cid

    def clear_crest(self, s):
        self.crest_on.pop(s, None)

    def changed(self):
        pass


def held(h):
    h.on = False                                      # "Vorheriges Spiel fortsetzen" while the crest downloads


def test_ac2_589_a_crest_that_arrives_after_the_resume_is_not_applied(tmp_path):
    hooks = Hooks(during_fetch=held)
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(1, team("SC Weststadt", "SCW", "#00aa00", "/logos/team/11.png"), team("TSV Ostheim")))
    gi.apply_now()
    assert hooks.crest_on == {}, "the crest went on the board over the resumed game"
    assert ("guest", "TSV Ostheim") not in hooks.applied, "the next team head went on after the resume"


def test_ac1_589_what_was_held_back_goes_on_once_the_board_takes_team_data_again(tmp_path):
    hooks = Hooks(during_fetch=held)
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(1, team("SC Weststadt", "SCW", "#00aa00", "/logos/team/11.png"), team("TSV Ostheim")))
    gi.apply_now()
    hooks.on, hooks.during_fetch = True, None
    gi.reapply()                                      # the resumed game left the board (server.py sheet_teams_again)
    gi.apply_now()
    assert "home" in hooks.crest_on and ("guest", "TSV Ostheim") in hooks.applied


def test_ac1_589_a_team_head_after_the_board_stopped_taking_team_data_is_not_applied(tmp_path):
    hooks = Hooks()
    hooks.held_after_home = True
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(1, team("SC Weststadt"), team("TSV Ostheim")))
    gi.apply_now()
    assert hooks.applied == [("home", "SC Weststadt")]


@pytest.fixture
def app_rig(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=FakeHo())
    with TestClient(app) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        yield c, app


def test_ac1_589_the_clocks_hooks_check_again_under_the_board_lock(app_rig, monkeypatch):
    c, app = app_rig
    c.post("/api/team/guest", json={"name": "EV Nordstadt", "color": "#c8102e"}).raise_for_status()
    c.post("/api/team/guest/logo", files={"file": ("a.png", CREST, "image/png")}).raise_for_status()
    [hooks] = [f.__self__.hooks for f in app.state.ho_relay.game_info_listeners]
    monkeypatch.setattr(app.state.ho_relay, "apart", lambda: True)    # the resumed game is held apart from the sheet
    assert hooks.apply_team("guest", "HC Nordheim", "HCN", "#aaaa00") is False
    assert hooks.clear_crest("guest") is False
    cid = hooks.store_crest(red_on_white(24, 24))
    assert hooks.apply_crest("guest", cid) is False
    s = c.get("/api/state").json()
    assert (s["guest"]["name"], s["guest"]["color"]) == ("EV Nordstadt", "#c8102e")
    assert c.get("/api/team/guest/logo").content == CREST
    monkeypatch.setattr(app.state.ho_relay, "apart", lambda: False)
    assert hooks.apply_team("guest", "HC Nordheim", "HCN", "#aaaa00") is not False
    assert c.get("/api/state").json()["guest"]["name"] == "HC Nordheim"


def test_ac1_589_a_crest_the_board_refused_under_its_lock_is_applied_on_the_next_round(tmp_path):
    class Refusing(Hooks):
        def apply_crest(self, s, cid):
            if not getattr(self, "refused", False):
                self.refused = True
                return False                          # the board's own check under its lock: held apart at that moment
            return super().apply_crest(s, cid)
    hooks = Refusing()
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(1, team("SC Weststadt", "SCW", "#00aa00", "/logos/team/11.png"), team("TSV Ostheim")))
    gi.apply_now()
    assert hooks.crest_on == {} and ("guest", "TSV Ostheim") not in hooks.applied
    gi.apply_now()
    assert "home" in hooks.crest_on and ("guest", "TSV Ostheim") in hooks.applied
