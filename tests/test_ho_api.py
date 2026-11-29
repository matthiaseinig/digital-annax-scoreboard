"""HTTP API of the hockey-online link (stadionuhr/api_ho.py) and the "Spiel beginnen" rule. Strict fake
hockey-online, no network."""
import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.ho.client import HoResp
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import (
    GAME_UUID,
    PUBLIC_ID,
    FakeHo,
    report,
    schedule_game,
    schedule_rows,
    snapshot,
)


@pytest.fixture
def rig(tmp_path):
    fake = FakeHo()
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=fake)
    with TestClient(app) as c:
        yield c, fake, engine, tmp_path


def link(c, ref=PUBLIC_ID, **kw):
    return c.post("/api/ho/game", json={"ref": ref, **kw})


def test_link_names_the_sides_with_crests_and_colours(rig):
    c, fake, _engine, _ = rig
    fake.live[PUBLIC_ID] = snapshot(guid=GAME_UUID)
    fake.games[GAME_UUID] = report()
    r = link(c, f"https://my.hockeyonline.app/live/{PUBLIC_ID}")
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["ho"]["linked"] and s["home"]["name"] == "EV Nordstadt" and s["guest"]["name"] == "EC Südhafen"
    assert s["home"]["logo_url"] and s["guest"]["logo_url"]
    assert s["home"]["color"] == "#c8102e" and s["guest"]["color"] == "#0b2a5b"
    assert s["home"]["jersey"] == "home" and s["guest"]["jersey"] == "away"
    roster = c.get("/api/roster/home").json()
    assert roster["linked"] and [p["n"] for p in roster["players"]] == [30, 19, 7]
    full = c.get("/api/ho").json()
    assert full["game"]["teams"]["home"]["hd_id"] == "11" and "etags" not in full["game"]
    lib = {e["name"]: e for e in c.get("/api/teams").json()}
    assert lib["EV Nordstadt"]["ho"] == ["short", "crest", "color_home"]


def test_bad_refs_and_unpublished_games_change_nothing(rig):
    c, _fake, _, _ = rig
    r = link(c, "hallo")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_ref"
    r = link(c)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_found"
    assert c.get("/api/state").json()["ho"] == {"linked": False}
    assert link(c, extra=1).status_code == 422


def test_hockey_online_busy_is_503_with_retry_after(rig):
    c, fake, _, _ = rig
    fake.fail = [HoResp(429, None, 30.0, b"")]
    r = link(c)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "busy" and r.headers["Retry-After"] == "31"


def test_begin_while_hockey_online_is_not_live_needs_the_override(rig):
    c, fake, _, _ = rig
    fake.live[PUBLIC_ID] = snapshot(phase="pre-game")
    link(c).raise_for_status()
    r = c.post("/api/pregame/begin")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ho_not_live"
    assert c.get("/api/state").json()["pregame"]["active"]
    s = c.post("/api/pregame/begin", json={"override": True}).json()
    assert not s["pregame"]["active"]


def test_begin_when_hockey_online_is_live_or_not_linked(rig):
    c, fake, _, _ = rig
    assert not c.post("/api/pregame/begin").json()["pregame"]["active"]          # not linked: as before
    c.post("/api/reset").raise_for_status()
    fake.live[PUBLIC_ID] = snapshot(phase="running")
    link(c).raise_for_status()
    assert c.get("/api/state").json()["ho"]["live"]
    assert not c.post("/api/pregame/begin").json()["pregame"]["active"]


def test_a_new_game_ends_the_link(rig):
    c, fake, _, tmp = rig
    fake.live[PUBLIC_ID] = snapshot()
    link(c).raise_for_status()
    assert c.post("/api/reset").json()["ho"] == {"linked": False}
    assert not (tmp / "ho" / "current.json").exists()
    assert (tmp / "ho" / f"p_{PUBLIC_ID}" / "game.json").exists()           # the copy stays (7 days)


def test_manual_short_name_is_kept_until_handed_back(rig):
    c, fake, _, _ = rig
    fake.live[PUBLIC_ID] = snapshot()
    link(c).raise_for_status()
    club = c.get("/api/state").json()["home"]["club_id"]
    r = c.patch(f"/api/teams/{club}", json={"short": "EVN"})
    assert r.status_code == 200 and r.json()["team"]["manual"] == ["short"]
    c.post("/api/ho/refresh").raise_for_status()
    assert c.get("/api/state").json()["home"]["short"] == "EVN"
    r = c.post(f"/api/teams/{club}/field-from-ho", json={"field": "short"})
    assert r.status_code == 200 and r.json()["team"]["short"] == "NORD" and r.json()["team"]["manual"] == []
    assert c.post(f"/api/teams/{club}/field-from-ho", json={"field": "name"}).status_code == 422
    assert c.post("/api/teams/000000000000/field-from-ho", json={"field": "short"}).status_code == 404


def test_schedule_lists_todays_games(rig):
    c, fake, _, _ = rig
    fake.schedules[5] = schedule_rows(schedule_game(), {"id": "not-a-uuid"})
    r = c.get("/api/ho/schedule", params={"division": 5, "team": 11})
    assert r.status_code == 200
    games = r.json()["games"]
    assert [g["uuid"] for g in games] == [GAME_UUID] and games[0]["home"]["name"] == "EV Nordstadt"
    url = fake.calls[-1][0]
    assert "teamId=11" in url and "from=" in url and "to=" in url
    assert c.get("/api/ho/schedule", params={"division": 0}).status_code == 422


def test_test_game_leaves_the_library_alone(rig):
    c, fake, _, _ = rig
    fake.live[PUBLIC_ID] = snapshot()
    s = link(c, test=True).json()
    assert s["ho"]["test"] == "manual-test" and s["home"]["name"] == "EV Nordstadt"
    assert c.get("/api/teams").json() == []


def test_saving_aliases_with_the_same_short_name_does_not_lock_it(rig):
    c, fake, _, _ = rig
    fake.live[PUBLIC_ID] = snapshot()
    link(c).raise_for_status()
    s = c.get("/api/state").json()
    assert s["home"]["from_ho"] == ["short", "crest", "color_home"] and s["home"]["manual"] == []
    r = c.patch(f"/api/teams/{s['home']['club_id']}", json={"short": "NORD", "abbr": "EVN", "aliases": ["Nordstadt"]})
    assert r.status_code == 200 and r.json()["team"]["manual"] == []
    r = c.patch(f"/api/teams/{s['home']['club_id']}", json={"color_home": "#112233"})
    assert r.json()["team"]["manual"] == ["color_home"] and r.json()["state"]["home"]["manual"] == ["color_home"]


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node is not installed")
def test_the_linked_sheet_never_shows_null_text():
    import json
    import subprocess
    from pathlib import Path
    out = subprocess.run(["node", str(Path(__file__).with_name("ho_sheet_check.mjs"))], capture_output=True, text=True,
                         timeout=60, check=True).stdout
    res = json.loads(out)
    relay = res.pop("relay")
    assert res == {"bad": [], "whileLinked": 0, "unlinked": 1, "relayReads": 1}     # the relay section reads once per paint burst
    assert relay["online"] == "horelay.card.online" and relay["connecting"] == "horelay.card.connecting"
    # paired without a connection, and the end still on its way, are not "getrennt" (only a link that is gone is)
    assert relay["offline"] == "horelay.card.offline" and relay["ending"] == "horelay.card.ending"
    assert relay["ended"] == "horelay.card.off" and len({relay["offline"], relay["ending"], relay["ended"]}) == 3
    assert relay["wrong_link"].startswith("horelay.card.wrongLink")
