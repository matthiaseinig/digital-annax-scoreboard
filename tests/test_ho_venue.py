"""Spielort and today's games at that rink (stadionuhr/ho/venue.py, GET /api/ho/games, POST /api/ho/venue). Strict fake hockey-online, no network."""
import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.ho import venue
from stadionuhr.ho.client import HoClient, HoResp
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import BASE, FakeHo, schedule_game, schedule_rows

U1 = "0f8fad5b-d9cb-469f-a165-70867728950e"
U2 = "1f8fad5b-d9cb-469f-a165-70867728950e"
U3 = "2f8fad5b-d9cb-469f-a165-70867728950e"
U4 = "3f8fad5b-d9cb-469f-a165-70867728950e"
DAY = "2026-11-23"
W = venue.names("Türkheim")


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def game(uuid, venue_name, time="19:30", date=DAY, **kw):
    return {**schedule_game(uuid, time=time), "venue": venue_name, "date": date, **kw}


@pytest.fixture
def rig(tmp_path):
    fake = FakeHo()
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    app = create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=fake)
    with TestClient(app) as c:
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        yield c, fake, tmp_path


# ---- matching ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name,wanted,ok", [
    ("Eisstadion Türkheim", "Türkheim", True),
    ("Eisstadion Tuerkheim", "Türkheim", True),
    ("EISSTADION TURKHEIM", "türkheim", True),
    ("Eisstadion Türkheim", "Turkheim; Köln", True),
    ("Eisstadion Köln", "Koeln, Türkheim", True),
    ("Eisstadion Nordstadt", "Türkheim", False),
    ("", "Türkheim", False),
    (None, "Türkheim", False),
    ("Eisstadion Türkheim", "", False),
    ("Eisstadion Türkheimer Land", "Türkheim", False),              # whole words only
    ("Halle Unterturkheim", "Türkheim", False),
    ("Eisstadion Türkheim-Nord", "Türkheim", True),
    ("Eissporthalle Bad Tölz", "Bad Tölz", True),
    ("Bad Wörishofen, Tölz", "Bad Tölz", False),                      # the words of one name stay together
])
def test_venue_matching_ignores_case_and_umlauts(name, wanted, ok):
    assert venue.matches(name, venue.names(wanted)) is ok


def test_default_and_stored_settings(tmp_path):
    from stadionuhr.config import Config
    cfg = Config(tmp_path)
    assert venue.read(cfg) == {"venue": "Türkheim", "leagues": [], "default": True}
    venue.write(cfg, "  Eisarena   Süd ", [{"id": 5, "label": "Bayernliga"}, {"id": 5, "label": "again"}])
    assert venue.read(cfg) == {"venue": "Eisarena Süd", "leagues": [{"id": 5, "label": "Bayernliga"}], "default": False}
    venue.write(cfg, "", [])
    assert venue.read(cfg)["default"] is True


# ---- the service ------------------------------------------------------------------------------------------------------
def svc_rig():
    fake, clock = FakeHo(), Clock()
    client = HoClient(BASE, http=fake, clock=clock)
    return venue.TodayGames(client, clock=clock, today=lambda: DAY), fake, clock


def test_only_games_of_the_venue_and_the_day_sorted_across_leagues():
    svc, fake, _ = svc_rig()
    fake.schedules[5] = schedule_rows(game(U1, "Eisstadion Türkheim", "20:00"), game(U2, "Halle Nord"),
                                      game(U3, "Eisstadion Türkheim", "12:00", date="2026-11-24"))
    fake.schedules[6] = schedule_rows(game(U4, "Eissporthalle Tuerkheim", "17:00", leagueName="Kreisliga"))
    out = svc.games(W, [5, 6])
    assert [g["uuid"] for g in out["games"]] == [U4, U1] and out["date"] == DAY and not out["stale"]
    assert out["games"][0]["league"] == "Kreisliga" and out["errors"] == []
    urls = [u for u, _ in fake.calls]
    assert len(urls) == 2 and all(f"from={DAY}" in u and f"to={DAY}" in u for u in urls)


def test_one_request_per_league_per_quarter_hour_then_conditional():
    svc, fake, clock = svc_rig()
    fake.schedules[5] = schedule_rows(game(U1, "Eisstadion Türkheim"))
    first = svc.games(W, [5])
    for _ in range(5):
        assert svc.games(W, [5]) == first
    assert fake.count("/schedule") == 1                        # cached: the panel may ask as often as it wants
    clock.t += venue.CACHE_S + 1
    assert svc.games(W, [5]) == first
    assert fake.count("/schedule") == 2 and fake.calls[-1][1].get("If-None-Match")   # 304: no parsing, same games


def test_a_new_day_drops_the_cache():
    svc, fake, _ = svc_rig()
    day = [DAY]
    svc.today = lambda: day[0]
    fake.schedules[5] = schedule_rows(game(U1, "Eisstadion Türkheim"), game(U2, "Eisstadion Türkheim", date="2026-11-24"))
    assert [g["uuid"] for g in svc.games(W, [5])["games"]] == [U1]
    day[0] = "2026-11-24"
    out = svc.games(W, [5])
    assert [g["uuid"] for g in out["games"]] == [U2] and fake.count("/schedule") == 2
    assert "If-None-Match" not in fake.calls[-1][1]


def test_a_failing_league_keeps_the_stale_list_and_backs_off():
    svc, fake, clock = svc_rig()
    fake.schedules[5] = schedule_rows(game(U1, "Eisstadion Türkheim"))
    svc.games(W, [5])
    clock.t += venue.CACHE_S + 1
    fake.fail = [HoResp(429, None, 120.0, b"")]
    out = svc.games(W, [5])
    assert [g["uuid"] for g in out["games"]] == [U1] and out["stale"] and out["errors"][0]["code"] == "busy"
    n = fake.count("/schedule")
    clock.t += 30
    out = svc.games(W, [5])
    assert out["stale"] and fake.count("/schedule") == n         # inside the back-off nothing is sent
    clock.t += 400                                               # the negative cache (5 min) is over
    assert not svc.games(W, [5])["stale"]


def test_one_bad_league_never_breaks_the_list_and_its_error_is_cached_per_league():
    svc, fake, clock = svc_rig()
    fake.schedules[5] = {"games": "garbage"}                     # a bad answer (not even a list)
    fake.schedules[6] = schedule_rows(game(U1, "Eisstadion Türkheim"))
    out = svc.games(W, [5, 6])
    assert [g["uuid"] for g in out["games"]] == [U1] and out["stale"]
    assert [e["division"] for e in out["errors"]] == [5] and out["errors"][0]["code"] == "bad_answer"
    n5 = sum(1 for u, _ in fake.calls if "/divisions/5/" in u)
    clock.t += 60
    assert svc.games(W, [5, 6])["errors"][0]["division"] == 5
    assert sum(1 for u, _ in fake.calls if "/divisions/5/" in u) == n5      # the bad league is not asked again for 5 min
    clock.t += venue.NEGATIVE_S + 1
    svc.games(W, [5, 6])
    assert sum(1 for u, _ in fake.calls if "/divisions/5/" in u) == n5 + 1


def test_an_unexpected_exception_of_one_league_is_contained(monkeypatch):
    svc, fake, _ = svc_rig()
    fake.schedules[5] = schedule_rows(game(U1, "Eisstadion Türkheim"))
    fake.schedules[6] = schedule_rows(game(U2, "Eisstadion Türkheim", "20:00"))
    real = venue.parse.read_schedule

    def boom(data):
        if any(g["id"] == U1 for g in data["games"]):         # league 5's answer
            raise KeyError("x")
        return real(data)
    monkeypatch.setattr(venue.parse, "read_schedule", boom)
    out = svc.games(W, [5, 6])
    assert [g["uuid"] for g in out["games"]] == [U2] and out["errors"][0]["division"] == 5


def test_all_leagues_failing_without_a_cache_raises():
    svc, fake, _ = svc_rig()
    fake.fail = [HoResp(503, None, None, b"")]
    from stadionuhr.ho.client import HoError
    with pytest.raises(HoError) as e:
        svc.games(W, [5])
    assert e.value.code == "server"


def test_no_leagues_no_requests():
    svc, fake, _ = svc_rig()
    assert svc.games(W, [])["games"] == [] and not fake.calls


# ---- the API ----------------------------------------------------------------------------------------------------------
def test_games_endpoint_uses_the_setting_and_an_etag(rig, monkeypatch):
    c, fake, _ = rig
    monkeypatch.setattr(venue, "today_berlin", lambda: DAY)
    fake.schedules[5] = schedule_rows(game(U1, "Eisstadion Türkheim"), game(U2, "Halle Nord"))
    r = c.get("/api/ho/games")
    assert r.status_code == 200 and r.json()["games"] == [] and r.json()["leagues"] == []      # no leagues set yet
    assert c.post("/api/ho/venue", json={"venue": "Türkheim", "leagues": [{"id": 5, "label": "Bayernliga"}]}).status_code == 200
    r = c.get("/api/ho/games")
    body = r.json()
    assert [g["uuid"] for g in body["games"]] == [U1] and body["venue"] == "Türkheim"
    assert body["games"][0]["home"]["name"] == "EV Nordstadt" and body["leagues"] == [{"id": 5, "label": "Bayernliga"}]
    tag = r.headers["ETag"]
    r2 = c.get("/api/ho/games", headers={"If-None-Match": tag})
    assert r2.status_code == 304 and r2.headers["ETag"] == tag and r2.content == b""
    assert fake.count("/schedule") == 1
    fake.schedules[5] = schedule_rows(game(U1, "Eisstadion Türkheim"), game(U2, "Halle Nord"), game(U3, "Türkheim", "21:00"))
    assert c.post("/api/ho/venue", json={"venue": "Halle Nord", "leagues": [{"id": 5, "label": "Bayernliga"}]}).status_code == 200
    assert [g["uuid"] for g in c.get("/api/ho/games", headers={"If-None-Match": tag}).json()["games"]] == [U2]


def test_games_endpoint_errors_carry_retry_after(rig, monkeypatch):
    c, fake, _ = rig
    c.post("/api/ho/venue", json={"venue": "Türkheim", "leagues": [{"id": 5, "label": "x"}]}).raise_for_status()
    fake.fail = [HoResp(429, None, 30.0, b"")]
    r = c.get("/api/ho/games")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "busy" and r.headers["Retry-After"] == "31"


def test_venue_setting_rules(rig):
    c, _, tmp = rig
    assert c.get("/api/ho/venue").json() == {"venue": "Türkheim", "leagues": [], "default": True}
    for bad in ({"venue": "x" * 200, "leagues": []}, {"venue": "A", "leagues": [{"id": 0, "label": "x"}]},
                {"venue": "A", "leagues": [{"id": i, "label": "x"} for i in range(1, 12)]}, {"venue": "A", "extra": 1}):
        assert c.post("/api/ho/venue", json=bad).status_code == 422, bad
    assert c.post("/api/ho/venue", json={"venue": "Eisarena", "leagues": []}).json()["venue"] == "Eisarena"
    assert "Eisarena" in (tmp / "config.json").read_text("utf-8")


def test_venue_setting_is_admin_only_and_same_origin(rig, tmp_path):
    c, _, _ = rig
    r = c.post("/api/ho/venue", json={"venue": "A", "leagues": []}, headers={"Origin": "https://evil.example"})
    assert r.status_code in (400, 403)
    other = TestClient(c.app, base_url="http://testserver")
    assert other.post("/api/ho/venue", json={"venue": "A", "leagues": []}).status_code in (401, 403)


def test_panel_texts_exist_in_german_and_english_and_the_card_is_wired():
    import json
    import re
    from pathlib import Path
    web = Path(__file__).parent.parent / "stadionuhr" / "web"
    texts = {lang: json.loads((web / "i18n" / f"{lang}.json").read_text("utf-8")) for lang in ("de", "en")}
    for mod in ("ho.js", "admin-venue.js"):
        src = (web / "panel" / mod).read_text("utf-8")
        keys = set(re.findall(r"\bt\('([a-z][\w.]+)'", src)) | {"venue.err.write_failed"}
        for lang in ("de", "en"):
            assert not sorted(k for k in keys if k not in texts[lang] and not k.endswith('.')), (mod, lang)
        assert "\u2014" not in src and "\u2013" not in src
    assert "venueCard().el" in (web / "panel" / "admin.js").read_text("utf-8")
    assert "ho-ext.css" in (web / "panel.html").read_text("utf-8")
    assert "/api/ho/games" in (web / "panel" / "ho.js").read_text("utf-8")
    for lang in ("de", "en"):
        assert all("\u2014" not in v and "\u2013" not in v for k, v in texts[lang].items() if k.startswith(("venue.", "ho.today")))
