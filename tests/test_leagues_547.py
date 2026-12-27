"""The league catalogue after hockey-online stopped serving some divisions (#547). Fakes only."""
import json

from fastapi.testclient import TestClient
from hd_fakes import Net, ok

from stadionuhr.engine import Engine
from stadionuhr.ho.client import HoResp
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import FakeHo

GONE = "Diese Liga gibt es nicht mehr. Bitte eine andere Liga wählen."
AUSTRIA, NATIONAL, REFUSED = 3601, 21428, 20971      # ÖEHV U12 2018/19, Nationalteam Männer, DEB U15 (400)
KEPT, KEPT_SCHEDULE_ONLY = 21610, 22124              # Oberliga Nord; standings 404, schedule 200


def client(tmp_path, *, hd=None, ho=None):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    return TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"},
                                 hd_http=hd or Net(), hd_key="", ho_http=ho or FakeHo()))


def test_547_ac1_catalogue_lists_only_served_german_leagues(tmp_path):
    with client(tmp_path) as c:
        ix = c.app.state.hd
        assert len(ix._div) == 131
        assert not [i for i in (AUSTRIA, NATIONAL, REFUSED) if ix.league_info(i)]
        assert ix.league_info(KEPT) and ix.league_info(KEPT_SCHEDULE_ONLY)
        for q in ("alps", "österreich", "nationalteam", "turnier", "bayerischer löwe", "sichtung"):
            assert c.get("/api/hd/leagues", params={"q": q}).json() == []


def test_547_ac2_removed_saved_or_cached_league_fails_softly(tmp_path):
    cache = {"version": 1, "leagues": {str(NATIONAL): {"fetched_at": 1, "used_at": 1,
                                                       "teams": [{"id": 77, "name": "EV Nordstadt", "short": "NOR"}]}}}
    (tmp_path / "hd-teams.json").write_text(json.dumps(cache), encoding="utf-8")
    net, fake = Net(), FakeHo()
    with client(tmp_path, hd=net, ho=fake) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        # a league cached on the device: plain message, no request, its teams stay
        for r in (c.get(f"/api/hd/leagues/{NATIONAL}"), c.post(f"/api/hd/leagues/{NATIONAL}/refresh", json={})):
            assert r.status_code == 404 and r.json()["detail"] == GONE
        assert net.calls == [] and [t["name"] for t in c.get("/api/teams/search", params={"q": "nordstadt"}).json()] == ["EV Nordstadt"]
        assert json.loads((tmp_path / "hd-teams.json").read_text("utf-8")) == cache
        # the league remembered by "Spiel aus Liste"
        fake.fail = [HoResp(400, None, None, b"")]
        r = c.get("/api/ho/schedule", params={"division": REFUSED})
        assert r.status_code == 404 and r.json()["detail"] == {"code": "league_gone", "message": GONE}
        # a saved venue league beside a served one, then chosen again
        saved = [{"id": AUSTRIA, "label": "ÖEHV U12"}, {"id": KEPT, "label": "Oberliga Nord"}]
        c.post("/api/ho/venue", json={"venue": "Halle", "leagues": saved}).raise_for_status()
        fake.fail = [HoResp(400, None, None, b"")]
        body = c.get("/api/ho/games").json()
        assert [(e["division"], e["code"], e["message"]) for e in body["errors"]] == [(AUSTRIA, "league_gone", GONE)]
        assert body["leagues"] == saved
        r = c.post("/api/ho/venue", json={"venue": "Halle", "leagues": saved[1:]})
        assert r.json()["leagues"] == saved[1:] and c.get("/api/ho/games").json()["errors"] == []


def test_547_ac3_served_leagues_work_as_before(tmp_path):
    rows = {"data": {"games": [{"home": {"id": 11, "name": "EV Nordstadt", "shortName": "NOR"},
                                "away": {"id": 12, "name": "EC Südhafen", "shortName": "ECS"}}]}}
    fake = FakeHo()
    with client(tmp_path, hd=Net({f"/divisions/{KEPT_SCHEDULE_ONLY}/schedule": ok(rows)}), ho=fake) as c:
        r = c.get(f"/api/hd/leagues/{KEPT_SCHEDULE_ONLY}")
        assert r.status_code == 200 and [t["name"] for t in r.json()["teams"]] == ["EC Südhafen", "EV Nordstadt"]
        r = c.get("/api/ho/schedule", params={"division": KEPT})
        assert r.status_code == 200 and r.json()["games"] == [] and fake.count(f"/divisions/{KEPT}/schedule") == 1
