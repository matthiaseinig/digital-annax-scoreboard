"""The game report read names its division (#546): hockey-online's gateway reads a game under its division. Strict fake
hockey-online, no network."""
import pytest

from stadionuhr.ho import venue
from stadionuhr.ho.client import HoError
from tests.ho_fakes import BASE, GAME_UUID, report, schedule_rows
from tests.test_ho_service import rig as service_rig
from tests.test_ho_venue import DAY, game, rig  # noqa: F401  (``rig`` is a fixture)

PLAIN = f"{BASE}/api/hd/v1/games/{GAME_UUID}"


def reads(fake):
    return [(url, headers.get("If-None-Match")) for url, headers in fake.calls if "/games/" in url]


def test_ho546_ac1_the_report_read_of_a_game_with_a_known_division_sends_it(rig, monkeypatch, tmp_path):
    c, fake, _ = rig
    monkeypatch.setattr(venue, "today_berlin", lambda: DAY)
    fake.games[GAME_UUID] = report()                                             # its header says division 5
    # a pasted game link that names the division
    c.post("/api/ho/game", json={"ref": f"{BASE}/g/{GAME_UUID}?d=21643"}).raise_for_status()
    assert reads(fake)[0] == (f"{PLAIN}?divisionId=21643", None)
    c.delete("/api/ho/game").raise_for_status()
    # a game of today's list: the league whose schedule lists it
    fake.schedules[21614] = schedule_rows(game(GAME_UUID, "Eisstadion Türkheim"))
    c.post("/api/ho/venue", json={"venue": "Türkheim", "leagues": [{"id": 21614, "label": "x"}]}).raise_for_status()
    c.get("/api/ho/games").raise_for_status()
    fake.calls.clear()
    c.post("/api/ho/game", json={"ref": GAME_UUID}).raise_for_status()
    assert reads(fake)[0] == (f"{PLAIN}?divisionId=21614", None)

    # later reads take the division of the report itself, and a 304 keeps the copy
    svc, fake, _, _ = service_rig(tmp_path / "svc")
    fake.games[GAME_UUID] = report()
    svc.link({"uuid": GAME_UUID})
    before = svc.game()["teams"]
    fake.calls.clear()
    svc.refresh()                                                                # drops the ETag: a 200
    svc._read_report(svc.copy, first=False)                                      # a poll: a 304
    assert [url for url, _ in reads(fake)] == [f"{PLAIN}?divisionId=5"] * 2 and reads(fake)[1][1]
    assert svc.game()["teams"] == before


def test_ho546_ac2_an_unknown_division_leaves_the_read_as_it_was(tmp_path):
    svc, fake, _, _ = service_rig(tmp_path)
    with pytest.raises(HoError) as e:
        svc.link({"uuid": GAME_UUID})                                            # not there: "Spiel nicht gefunden"
    assert e.value.code == "not_found"
    answer = report()
    del answer["header"]["divisionId"]
    fake.games[GAME_UUID] = answer
    svc.link({"uuid": GAME_UUID})
    svc.refresh()
    assert [url for url, _ in reads(fake)] == [PLAIN] * 3
    assert svc.game()["teams"]["home"]["name"] == "EV Nordstadt"
