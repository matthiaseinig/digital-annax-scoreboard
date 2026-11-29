"""hockey-online crests keyed by ``ho-team-<teamId>`` and replaced in place when the logo changes (stadionuhr/ho/service.py). Strict fake hockey-online, no network."""
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.ho.client import HoClient, HoResp
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.hd_fakes import red_on_white
from tests.ho_fakes import PUBLIC_ID, FakeHo, snapshot
from tests.test_ho_service import FakeHooks, rig


def cid(data):
    return hashlib.sha256(data).hexdigest()[:16]


class Hooks(FakeHooks):
    def __init__(self, library=None):
        super().__init__(library)
        self.dropped = []

    def crest_exists(self, c):
        return c in self.crests

    def drop_crests(self, ids):
        self.dropped += ids
        for c in ids:
            self.crests.pop(c, None)


def make(tmp_path):
    svc, fake, hooks, clock = rig(tmp_path)
    hooks.__class__ = Hooks
    hooks.dropped = []
    fake.live[PUBLIC_ID] = snapshot()
    return svc, fake, hooks, clock


NEW = red_on_white(32, 32)


def keys(tmp_path):
    return json.loads((tmp_path / "ho" / "crest-keys.json").read_text("utf-8"))


def home_club(hooks):
    return hooks.library.get(hooks.library.key_for("EV Nordstadt"))


def test_the_crest_is_kept_under_the_key_ho_team_id(tmp_path):
    svc, fake, hooks, _ = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    old = cid(fake.logos[11])
    k = keys(tmp_path)
    assert set(k) == {"ho-team-11", "ho-team-12"} and k["ho-team-11"]["id"] == old and k["ho-team-11"]["etag"]
    assert svc.game()["teams"]["home"]["crest"] == old and home_club(hooks)["crest"] == old     # content id stays the id


def test_an_unchanged_logo_is_a_304_and_costs_no_second_store(tmp_path):
    svc, fake, hooks, _ = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    stored = dict(hooks.crests)
    svc.refresh()
    logo_calls = [h for u, h in fake.calls if "/logos/" in u]
    assert len(logo_calls) == 4 and [bool(h.get("If-None-Match")) for h in logo_calls] == [False, False, True, True]
    assert hooks.crests == stored and hooks.dropped == [] and svc.game()["teams"]["home"]["crest_status"] == "ok"


def test_a_changed_logo_replaces_the_crest_in_place(tmp_path):
    svc, fake, hooks, _ = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    old = cid(fake.logos[11])
    club = home_club(hooks)["id"]
    fake.logos[11] = NEW
    svc.refresh()
    new = cid(NEW)
    assert new != old and svc.game()["teams"]["home"]["crest"] == new
    assert keys(tmp_path)["ho-team-11"]["id"] == new and hooks.library.get(club)["crest"] == new   # same club entry
    assert len(hooks.library.all()) == 2 and old in hooks.dropped and old not in hooks.crests       # no second entry
    assert hooks.applied[-1][0]["home"]["crest"] == new                                              # the sides follow
    assert svc.game()["teams"]["guest"]["crest"] == cid(fake.logos[12]) and cid(fake.logos[12]) not in hooks.dropped


def test_a_crest_the_user_set_by_hand_stays_in_the_library(tmp_path):
    svc, fake, hooks, _ = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    club = home_club(hooks)["id"]
    hooks.library.update(club, crest="0123456789abcdef", manual_add=("crest",))
    fake.logos[11] = NEW
    svc.refresh()
    assert hooks.library.get(club)["crest"] == "0123456789abcdef"            # the manual flag holds
    assert svc.game()["teams"]["home"]["crest"] == cid(NEW)                  # the game copy shows hockey-online's
    lib_crest_now = hooks.library.get(club)["crest"]
    hooks.library.clear_manual(club, "crest")
    svc.resync_library()
    assert hooks.library.get(club)["crest"] == cid(NEW) != lib_crest_now     # "HockeyOnline-Wert uebernehmen"


def test_same_bytes_with_a_new_etag_changes_nothing_but_the_etag(tmp_path):
    svc, fake, hooks, _ = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    old = cid(fake.logos[11])
    svc._crest_keys["ho-team-11"]["etag"] = 'W/"stale"'
    svc.refresh()
    assert keys(tmp_path)["ho-team-11"]["id"] == old and keys(tmp_path)["ho-team-11"]["etag"] != 'W/"stale"'
    assert hooks.dropped == []


def test_a_pruned_crest_is_fetched_in_full_again(tmp_path):
    svc, fake, hooks, _ = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    old = cid(fake.logos[11])
    hooks.crests.pop(old)                                                    # the crest file is gone
    svc.refresh()
    homes = [h for u, h in fake.calls if u.endswith("/logos/team/11.png")]
    assert not homes[-1].get("If-None-Match") and old in hooks.crests


def test_a_failing_check_keeps_the_crest_the_game_has(tmp_path):
    svc, fake, hooks, _ = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    old = cid(fake.logos[11])
    real = svc.client.http
    svc.client.http = lambda url, headers=None, max_bytes=0: (HoResp(503, None, None, b"") if "/logos/" in url
                                                              else real(url, headers, max_bytes))
    svc.refresh()                                        # the snapshot works, the logo route does not
    g = svc.game()
    assert g["teams"]["home"]["crest"] == old and keys(tmp_path)["ho-team-11"]["id"] == old


def test_polls_do_not_recheck_the_logo(tmp_path):
    svc, fake, _, clock = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    n = fake.count("/logos/")
    for _ in range(30):
        clock.t += 31
        svc.poll_once(clock.t)
    assert fake.count("/logos/") == n


def test_a_removed_logo_drops_the_key_and_keeps_the_library_crest(tmp_path):
    svc, fake, hooks, _ = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    old = cid(fake.logos[11])
    del fake.logos[11]
    svc.refresh()
    assert "ho-team-11" not in keys(tmp_path) and svc.game()["teams"]["home"]["crest_status"] == "none"
    assert home_club(hooks)["crest"] == old


def test_the_key_map_survives_a_restart(tmp_path):
    svc, fake, hooks, clock = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    again, _, _, _ = rig(tmp_path, fake=fake)
    assert again._crest_keys["ho-team-11"]["id"] == cid(fake.logos[11])


def test_upload_logos_have_no_key_and_follow_their_path(tmp_path):
    from stadionuhr.ho import parse
    assert parse.crest_key("/logos/team/11.png") == "ho-team-11"
    assert parse.crest_key("/logos/up/5/" + "a" * 64 + ".png") is None and parse.crest_key(None) is None


# ---- the whole clock: board side and library follow ---------------------------------------------------------------------
@pytest.fixture
def app_rig(tmp_path):
    fake = FakeHo()
    fake.live[PUBLIC_ID] = snapshot()
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=fake)) as c:
        yield c, fake, tmp_path


def side_logo(c, side="home"):
    r = c.get(f"/api/team/{side}/logo")
    return r.content if r.status_code == 200 else None


def test_board_side_and_library_follow_a_changed_logo(app_rig):
    c, fake, tmp = app_rig
    c.post("/api/ho/game", json={"ref": PUBLIC_ID}).raise_for_status()
    assert side_logo(c) == fake.logos[11]
    old_id = [t for t in c.get("/api/teams").json() if t["name"] == "EV Nordstadt"][0]["crest"]
    fake.logos[11] = NEW
    c.post("/api/ho/refresh").raise_for_status()
    assert side_logo(c) == NEW
    lib = [t for t in c.get("/api/teams").json() if t["name"] == "EV Nordstadt"]
    assert len(lib) == 1 and lib[0]["crest"] == cid(NEW) and lib[0]["crest"] != old_id
    assert not (tmp / "crests" / f"{old_id}.png").exists() and (tmp / "crests" / f"{cid(NEW)}.png").exists()   # in place
    assert json.loads((tmp / "ho" / "crest-keys.json").read_text("utf-8"))["ho-team-11"]["id"] == cid(NEW)


def test_a_hand_set_crest_is_not_replaced_on_the_board_or_in_the_library(app_rig):
    c, fake, _ = app_rig
    c.post("/api/ho/game", json={"ref": PUBLIC_ID}).raise_for_status()
    mine = red_on_white(40, 40)
    c.post("/api/team/home/logo", files={"file": ("x.png", mine, "image/png")}).raise_for_status()
    club = [t for t in c.get("/api/teams").json() if t["name"] == "EV Nordstadt"][0]
    assert club["crest"] == cid(mine) and "crest" in club["manual"]
    fake.logos[11] = NEW
    c.post("/api/ho/refresh").raise_for_status()
    assert side_logo(c) == mine
    club = [t for t in c.get("/api/teams").json() if t["name"] == "EV Nordstadt"][0]
    assert club["crest"] == cid(mine) and "crest" in club["manual"]


def test_a_poll_that_moves_the_key_drops_the_replaced_crest(tmp_path):
    svc, fake, hooks, clock = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    old = cid(fake.logos[11])
    with svc._mu:                                        # the home crest is missing (a failed read), the key is known
        svc.copy = {**svc.copy, "teams": {**svc.copy["teams"], "home": {**svc.copy["teams"]["home"], "crest": None, "crest_status": "error"}}}
    fake.logos[11] = NEW
    clock.t += 600
    svc.poll_once(clock.t)
    assert svc.game()["teams"]["home"]["crest"] == cid(NEW) and keys(tmp_path)["ho-team-11"]["id"] == cid(NEW)
    assert old in hooks.dropped and old not in hooks.crests


def test_in_a_test_game_a_hand_set_club_crest_also_wins_on_the_board(app_rig):
    c, fake, _ = app_rig
    c.post("/api/ho/game", json={"ref": PUBLIC_ID}).raise_for_status()
    mine = red_on_white(40, 40)
    c.post("/api/team/home/logo", files={"file": ("x.png", mine, "image/png")}).raise_for_status()
    club = [t for t in c.get("/api/teams").json() if t["name"] == "EV Nordstadt"][0]
    assert "crest" in club["manual"]
    c.request("DELETE", "/api/ho/game").raise_for_status()
    c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).raise_for_status()
    assert side_logo(c) == mine                                              # the club's own crest, as in a real game
    assert side_logo(c, "guest") == fake.logos[12]                           # a team without a hand-set crest: hockey-online's
    assert [t["crest"] for t in c.get("/api/teams").json() if t["name"] == "EV Nordstadt"] == [cid(mine)]   # library untouched


def test_a_replaced_crest_refused_as_in_use_is_dropped_on_a_later_poll(tmp_path):
    svc, fake, hooks, clock = make(tmp_path)
    svc.link({"public_id": PUBLIC_ID})
    old = cid(fake.logos[11])
    in_use = {old}                                       # the board still shows the old crest
    hooks.drop_crests = lambda ids: [hooks.crests.pop(c, None) for c in ids if c not in in_use]
    fake.logos[11] = NEW
    svc.refresh()
    assert old in hooks.crests                           # refused: in use
    in_use.clear()                                       # the sides switched to the new crest
    svc.poll_once(clock() + 3600)
    assert old not in hooks.crests and cid(NEW) in hooks.crests
