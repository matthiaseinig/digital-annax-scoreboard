"""#301: the goalie key needs no number ("Wechsel", "Leeres Tor", "Zurück ins Tor"). The API takes the entries, the Verlauf rows say
what happened, and the relay v2 outbox sends them (number null) without a nack. Wire bodies go through the ported hockey-online parser."""
import pytest
from fastapi.testclient import TestClient
from ho_relay_fakes import FakeRelay, wait_for
from ho_relay_wire import parse_entry_input

from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.horelay import HoRelay
from stadionuhr.journal import Journal, attach, relay_entry
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

FAST = {"sample_s": 0.02, "backoff": (0.05, 0.1, 0.2), "ping_first_s": 0.05, "ping_every_s": 30.0, "ack_timeout_s": 2.0}
KEYS = ({"team": "home", "action": "in"},        # Wechsel
        {"team": "home", "action": "empty"},     # Leeres Tor
        {"team": "home", "action": "in"},        # Zurück ins Tor
        {"team": "guest", "action": "in"})       # Wechsel of the other team


@pytest.fixture
def fake():
    relay = FakeRelay()
    yield relay
    relay.close()


def test_AC_T1_goalie_keys_without_a_number_through_api_history_and_relay_frames(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/clock/start").raise_for_status()
        for body in KEYS:
            r = c.post("/api/goalie", json=body)
            assert r.status_code == 200, r.text
        goalies = r.json()["goalies"]
        rows = [x for x in c.get("/api/history").json()["rows"] if x["kind"] == "goalie"]
        entries = c.get("/api/journal").json()["entries"]
    assert goalies["home"] == {"empty": False, "number": None} and goalies["guest"] == {"empty": False, "number": None}
    assert [(x["side"], x["action"], x["n"], x["back"]) for x in rows] == [
        ("home", "in", None, False), ("home", "empty", None, False), ("home", "in", None, True), ("guest", "in", None, False)]
    frames = [f for f in map(relay_entry, entries) if f and f["type"] == "goalie.change"]
    assert [(f["body"]["team"], f["body"]["action"], f["body"]["number"]) for f in frames] == [
        ("home", "in", None), ("home", "empty", None), ("home", "in", None), ("guest", "in", None)]
    assert all(parse_entry_input(f, 2)[0] for f in frames)


def test_AC_T1_the_relay_v2_outbox_stores_number_less_goalie_entries_without_a_nack(fake, tmp_path):
    fake.v2 = True
    b = Scoreboard()
    j = Journal(tmp_path / "data", wall=lambda: 1_795_543_261.5, wall_ok=lambda: False)
    attach(b, j)
    b.begin_game()
    b.start_clock()
    r = HoRelay(Config(tmp_path / "data"), tmp_path / "data", board=b, base=fake.base, ws_base=fake.ws_base, **FAST)
    r.attach_journal(j)
    r.start()
    link_id, code = fake.create_link()
    r.pair(code)
    try:
        wait_for(lambda: r.status()["state"] == "online", what="online")
        for body in KEYS:
            j.append(b, "goalie.change", dict(body))
        wait_for(lambda: len(fake.stored()) == 4, what="four goalie entries stored")
        wait_for(lambda: [e["state"] for e in r.outbox.entries()] == ["stored"] * 4, what="the acks")   # they come after (#484)
        assert [e["type"] for e in fake.stored()] == ["goalie.change"] * 4
        assert [e["body"]["number"] for e in fake.stored()] == [None] * 4
        assert not [m for m in fake.room(link_id).pi_sent if m["t"] == "nack"]
        assert [e["state"] for e in r.outbox.entries()] == ["stored"] * 4
    finally:
        r.close(3.0)
