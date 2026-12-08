"""#217 multi-field mode wired into the server (stadionuhr/server.py): HoFields in place of the single relay link, the
fields routes mounted, and the key gate, the board darkness and state()["multi_field"] following HoFields. End to end
against the strict local fake relay (tests/ho_relay_fakes.py), three links on it, one per field."""
import pytest
from fastapi.testclient import TestClient
from ho_relay_fakes import FakeRelay, wait_for
from sound_fakes import make_service
from test_ho_offer import Rig, linked

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.horelay.service import HoRelay, field_entry_id
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)
MULTI = {"code": "multi_field", "message": "Bei mehreren Feldern am Spielbericht erfassen"}
FAST = {"sample_s": 0.02, "backoff": (0.05, 0.1, 0.2), "ping_first_s": 0.05, "ack_timeout_s": 2.0}


class Site:
    """One StadionUhr (create_app on a data folder) and the fake relay; ``restart`` rebuilds the app on the same folder."""

    def __init__(self, tmp_path, fake):
        self.tmp_path, self.fake = tmp_path, fake
        self.clients: list[TestClient] = []
        self._start()

    def _start(self):
        self.engine = Engine(MockTransport(), Scoreboard())
        self.app = create_app(self.engine, self.tmp_path / "captures", data_dir=self.tmp_path / "data",
                              sound=make_service(self.tmp_path / "snd"),
                              ho_relay_kw={"base": self.fake.base, "ws_base": self.fake.ws_base, **FAST})
        self.c = self.client()

    def client(self, host=LOCAL) -> TestClient:
        c = TestClient(self.app, client=host)
        c.__enter__()
        self.clients.append(c)
        return c

    def stop(self):
        for c in reversed(self.clients):
            c.__exit__(None, None, None)
        self.clients = []

    def restart(self):
        self.stop()
        self._start()

    @property
    def fields(self):
        return self.app.state.ho_fields

    def ok(self, path, body=None):
        r = self.c.post(path) if body is None else self.c.post(path, json=body)
        assert r.status_code == 200, (path, r.text)
        return r.json()

    def multi(self) -> dict:
        return self.c.get("/api/state").json()["multi_field"]

    def pair(self, f) -> str:
        link_id, code = self.fake.create_link()
        self.ok(f"/api/ho/fields/{f}/pair", {"code": code})
        return link_id

    def online(self, *fields):
        for f in fields:
            wait_for(lambda: self.fields.relay(f).status()["state"] == "online", what=f"field {f} online")


@pytest.fixture
def fake():
    relay = FakeRelay()
    yield relay
    relay.close()


@pytest.fixture
def site(tmp_path, fake):
    s = Site(tmp_path, fake)
    yield s
    s.stop()
    for f in ("A", "B", "C"):
        t = s.fields.relay(f)._thread
        assert t is None or not t.is_alive(), f"field {f} thread still runs after the shutdown"


def three_fields(site) -> dict:
    """Count 3 and all three fields paired over the HTTP routes: their link ids."""
    assert site.ok("/api/ho/fields/count", {"count": 3})["count"] == 3
    ids = {f: site.pair(f) for f in ("A", "B", "C")}
    site.online("A", "B", "C")
    return ids


def journal_ids(site, type_) -> list[str]:
    return [e["id"] for e in site.c.get("/api/journal").json()["entries"] if e["type"] == type_]


def score_frames(site) -> list[bytes]:
    return [f for f in site.engine.lines["xp"].sent if f[:1] == b"b"]


def time_frames(site) -> list[bytes]:
    return [f for f in site.engine.lines["xp"].sent if f[:1] == b"a"]


# ---- count 1: the server of before ------------------------------------------------------------------------------------
def test_count_one_is_the_single_link_of_before(site, fake):
    f = site.fields
    a = f.relay("A")
    assert isinstance(a, HoRelay) and site.app.state.ho_relay is a        # /api/ho/relay/* and the offers: field A
    assert (a.section, a.field) == ("ho_relay", "A") and a.outbox.path.name == "outbox.json"
    assert site.app.state.ho_offers.relay is a
    assert f.count() == 1 and not f.multi() and site.multi() == {"on": False, "count": 1}
    assert site.app.state.journal.listeners.count(a._on_journal) == 1    # the journal is attached, before start
    link_id, code = fake.create_link()
    site.ok("/api/ho/relay/pair", {"code": code})                          # the route of before pairs field A
    site.online("A")
    st = site.c.get("/api/ho/fields").json()
    assert st["count"] == 1 and [r["field"] for r in st["fields"]] == ["A"] and st["fields"][0]["paired"] is True
    assert site.c.get("/api/ho/relay/status").json()["link"] == link_id[:4]
    assert site.app.state.config.get("ho_relay")["link_id"] == link_id
    assert site.app.state.config.get("ho_fields") is None                 # a v1.5.1 config.json stays as it was
    site.ok("/api/pregame/begin")
    site.ok("/api/score", {"team": "home", "delta": 1})                   # game keys work with one field
    assert site.engine.send_score() != protocol.encode_score_blank()
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    site.ok("/api/period/end")
    wait_for(lambda: len(fake.stored(link_id)) >= 2, what="period start and end on field A")
    assert [e["id"] for e in fake.stored(link_id)] == journal_ids(site, "period.start") + journal_ids(site, "period.end")
    assert not (site.tmp_path / "data" / "ho-relay" / "outbox-B.json").exists()


def test_fields_routes_roles(site):
    viewer = site.client(OTHER)
    for method, path in [("get", "/api/ho/fields"), ("post", "/api/ho/fields/count"), ("post", "/api/ho/fields/B/pair"),
                         ("post", "/api/ho/fields/B/unpair")]:
        assert getattr(viewer, method)(path).status_code == 401, path
    r = site.c.post("/api/ho/fields/count", json={"count": 2}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and site.fields.count() == 1
    r = site.c.post("/api/ho/fields/B/pair", json={"code": "7KQ2-M9XD"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "field_off"
    r = site.c.post("/api/ho/fields/D/pair", json={"code": "7KQ2-M9XD"})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "bad_field"


# ---- three fields -----------------------------------------------------------------------------------------------------
def test_three_fields_lock_the_keys_darken_the_board_and_feed_every_relay(site, fake):
    site.ok("/api/pregame/begin")
    site.ok("/api/score", {"team": "home", "delta": 2})
    site.ok("/api/penalty/add", {"team": "guest", "minutes": 2})
    wait_for(lambda: score_frames(site) and score_frames(site)[-1] != protocol.encode_score_blank(), what="score shown")
    ids = three_fields(site)
    assert site.multi() == {"on": True, "count": 3}
    assert site.c.get("/api/ho/fields").json()["multi"] is True
    for path, body in [("/api/score", {"team": "home", "delta": 1}), ("/api/penalty/add", {"team": "home", "minutes": 2}),
                       ("/api/timeout", {"team": "home"})]:
        r = site.c.post(path, json=body)
        assert r.status_code == 409 and r.json()["detail"] == MULTI, path
    assert site.engine.board.home.score == 2
    # the board shows only the time: score, period and penalties dark (the one predicate of keys, board and state)
    assert site.engine.score_dark() is True
    assert site.engine._pen_frames() == tuple(protocol.encode_penalties(n, "", "") for n in ("home", "guest"))
    site.ok("/api/clock/start")
    n = len(time_frames(site))
    wait_for(lambda: score_frames(site)[-1] == protocol.encode_score_blank(), what="the score goes dark")
    wait_for(lambda: len(time_frames(site)) > n + 2, what="the time keeps going out")
    assert time_frames(site)[-1][1:5] != b"\x3f" * 4
    site.ok("/api/clock/stop")
    site.ok("/api/period/end")
    for f in ids.values():
        wait_for(lambda: len(fake.stored(f)) >= 2, what="period start and end on every field")
    got = {f: [(e["type"], e["id"]) for e in fake.stored(ids[f])] for f in ids}
    start, end = journal_ids(site, "period.start"), journal_ids(site, "period.end")
    assert got["A"] == [("period.start", start[0]), ("period.end", end[0])]           # A: the journal's ids
    for f in ("B", "C"):
        assert got[f] == [("period.start", field_entry_id(f, start[0])), ("period.end", field_entry_id(f, end[0]))]
    every = [i for rows in got.values() for _t, i in rows]
    assert len(set(every)) == 6                                                       # distinct on every link
    for f in ids:                                                                     # nothing but period start and end
        assert {e["type"] for e in fake.stored(ids[f])} == {"period.start", "period.end"}


def test_neues_spiel_with_more_fields_leaves_the_relay_epochs_alone(site, fake):
    ids = three_fields(site)
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    for f in ids.values():
        wait_for(lambda: len(fake.stored(f)) >= 1, what="period.start")
    before = {f: site.fields.relay(f).outbox.get("epoch") for f in ids}
    jepoch = site.app.state.journal.epoch
    site.ok("/api/reset")                                                             # "Neues Spiel"
    assert site.app.state.journal.epoch == jepoch + 1                                 # the Pi's own new game stays
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    for f in ids.values():
        wait_for(lambda: len(fake.stored(f)) >= 2, what="the next game's period.start")
    for f, link in ids.items():
        assert site.fields.relay(f).outbox.get("epoch") == before[f], f
        assert [e["epoch"] for e in fake.stored(link)] == [before[f], before[f]], f
    assert all(site.fields.relay(f).paired for f in ids)                              # no link ends with the new game


def test_neues_spiel_with_one_field_opens_the_next_relay_epoch(site, fake):
    link_id = site.pair("A")
    site.online("A")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    wait_for(lambda: len(fake.stored(link_id)) >= 1, what="period.start")
    first = fake.stored(link_id)[0]["epoch"]
    site.ok("/api/reset")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    wait_for(lambda: len(fake.stored(link_id)) >= 2, what="the next game's period.start")
    assert fake.stored(link_id)[1]["epoch"] == first + 1


def test_back_to_one_field_opens_the_keys_only_with_the_clock_stopped(site, fake):
    three_fields(site)
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    r = site.c.post("/api/ho/fields/count", json={"count": 1})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "clock_running"
    for f in ("B", "C"):
        assert site.ok(f"/api/ho/fields/{f}/unpair")["end_confirmed"] is True
    assert site.multi() == {"on": True, "count": 3}                     # a running game never opens the keys half way
    r = site.c.post("/api/score", json={"team": "home", "delta": 1})
    assert r.status_code == 409 and r.json()["detail"] == MULTI
    assert site.engine.score_dark() is True
    site.ok("/api/clock/stop")
    assert site.multi() == {"on": False, "count": 3}
    site.ok("/api/score", {"team": "home", "delta": 1})
    assert site.engine.board.home.score == 1 and site.engine.score_dark() is False
    st = site.ok("/api/ho/fields/count", {"count": 1})
    assert st["count"] == 1 and [r["field"] for r in st["fields"]] == ["A"] and site.multi() == {"on": False, "count": 1}
    assert site.fields.relay("A").paired                                # field A keeps its link


def test_restart_restores_all_three_links(site, fake):
    ids = three_fields(site)
    site.restart()
    assert site.multi() == {"on": True, "count": 3}                     # the gate is on from the first state
    site.online("A", "B", "C")
    st = site.c.get("/api/ho/fields").json()
    assert st["count"] == 3 and st["multi"] is True
    assert [(r["field"], r["paired"], r["state"]) for r in st["fields"]] == [(f, True, "online") for f in "ABC"]
    for f, link in ids.items():
        assert fake.room(link).connects >= 2, f                         # each field reconnected its own link
    site.ok("/api/pregame/begin")
    r = site.c.post("/api/score", json={"team": "home", "delta": 1})
    assert r.status_code == 409 and r.json()["detail"] == MULTI


def test_a_restore_refreshes_the_fields(site, fake):
    """A restore brings a count and links: the gate follows at once, not at the next fields read."""
    import io
    import json
    import zipfile
    admin = site.c
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    three_fields(site)
    secrets = {"secrets": 1, "confirm": "export-secrets"}
    bundle = admin.get("/api/backup", params=secrets).content
    assert json.loads(zipfile.ZipFile(io.BytesIO(bundle)).read("config.json"))["ho_fields"] == {"count": 3}
    for f in ("B", "C"):
        site.ok(f"/api/ho/fields/{f}/unpair")
    site.ok("/api/ho/fields/count", {"count": 1})
    assert site.multi() == {"on": False, "count": 1}
    r = admin.post("/api/restore", params=secrets, content=bundle, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    assert site.fields.count() == 3 and site.multi()["count"] == 3     # read at the end of the restore


# ---- offers: field A only, never with more fields ---------------------------------------------------------------------
@pytest.fixture
def offers(tmp_path):
    r = Rig(tmp_path)
    yield r
    r.close()


def test_no_offer_while_more_fields_are_set_up(offers):
    assert offers.c.post("/api/ho/fields/count", json={"count": 2}).status_code == 200
    assert offers.check()["phase"] != "offered"
    assert [q for q in offers.offers.requests if q["method"] == "POST"] == []
    assert offers.c.post("/api/ho/fields/count", json={"count": 1}).status_code == 200
    assert offers.check()["phase"] == "offered"


def test_more_fields_refused_while_an_offer_is_open_or_linked(offers):
    assert offers.check()["phase"] == "offered"
    r = offers.c.post("/api/ho/fields/count", json={"count": 2})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "offer_link"
    linked_before = offers.offers.accept()
    offers.wait_phase("linked")
    wait_for(lambda: offers.app.state.ho_relay.link() is not None, what="the offer link")
    assert offers.app.state.ho_relay.link()["link_id"] == linked_before
    r = offers.c.post("/api/ho/fields/count", json={"count": 3})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "offer_link"
    assert offers.app.state.ho_fields.count() == 1


def test_offer_link_still_ends_with_neues_spiel(offers):
    link_id = linked(offers)
    assert offers.c.post("/api/reset").status_code == 200
    wait_for(lambda: offers.app.state.ho_relay.link() is None
             or offers.app.state.ho_relay.link().get("ending"), what="the offer link to end")
    assert offers.app.state.ho_fields.relay("A") is offers.app.state.ho_relay
    assert link_id


# ---- the offer / field count race (#217) --------------------------------------------------------------------------------
def _block_post(rig):
    """The offers' POST waits on ``release`` (the schedule fetch is done, the network round trip is on its way)."""
    import threading
    entered, release = threading.Event(), threading.Event()
    real = rig.app.state.ho_offers.client.post

    def slow(uuid):
        entered.set()
        assert release.wait(10)
        return real(uuid)
    rig.app.state.ho_offers.client.post = slow
    return entered, release


def test_a_count_raised_during_the_offer_post_stores_no_offer(offers):
    import threading
    entered, release = _block_post(offers)
    t = threading.Thread(target=lambda: offers.check(), daemon=True)
    t.start()
    try:
        assert entered.wait(5)
        assert offers.c.post("/api/ho/fields/count", json={"count": 3}).status_code == 200
    finally:
        release.set()
        t.join(10)
    assert not t.is_alive()
    ho = offers.app.state.ho_offers
    assert ho._offer is None and ho.status()["phase"] != "offered" and ho._offer_link is None
    assert offers.app.state.ho_relay.link() is None
    wait_for(lambda: [q for q in offers.offers.requests if q["method"] == "DELETE"], what="the stray offer withdrawn")


def test_a_count_raised_between_offer_and_acceptance_adopts_no_link(offers):
    assert offers.check()["phase"] == "offered"
    offers.app.state.ho_fields._count = 3       # what the race leaves behind (set_count itself refuses with an offer open)
    link_id = offers.offers.accept()
    wait_for(lambda: offers.app.state.ho_offers._offer is None, what="the offer to be dropped")
    assert offers.app.state.ho_relay.link() is None
    assert offers.app.state.ho_offers._offer_link is None and offers.app.state.ho_offers._adopting is None
    assert link_id


def test_offer_link_active_reads_the_offer_first(offers):
    ho = offers.app.state.ho_offers
    assert not ho.link_or_offer_active()
    assert offers.check()["phase"] == "offered"
    assert ho.link_or_offer_active()
    r = offers.c.post("/api/ho/fields/count", json={"count": 2})
    assert r.status_code == 409 and r.json()["detail"]["message"] == (
        "Feld A ist über ein Spielangebot gekoppelt oder ein Angebot ist offen. Erst trennen, dann mehrere Felder "
        "einstellen.")


def test_a_restore_that_raises_the_count_ends_the_offer_link_on_a(offers, caplog):
    import io
    import json
    import logging
    import zipfile
    admin = offers.c
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    assert offers.c.post("/api/ho/fields/count", json={"count": 3}).status_code == 200
    bundle = admin.get("/api/backup").content
    assert json.loads(zipfile.ZipFile(io.BytesIO(bundle)).read("config.json"))["ho_fields"] == {"count": 3}
    assert offers.c.post("/api/ho/fields/count", json={"count": 1}).status_code == 200
    token = offers.token
    linked(offers)
    assert offers.app.state.ho_relay.link() is not None
    with caplog.at_level(logging.WARNING):
        r = admin.post("/api/restore", content=bundle, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    assert offers.app.state.ho_fields.count() == 3
    ho = offers.app.state.ho_offers
    wait_for(lambda: offers.app.state.ho_relay.link() is None or offers.app.state.ho_relay.link().get("ending"),
             what="the offer link on A to end")
    assert ho._offer_link is None and ho._offer is None
    assert any("restore set up more fields" in m for m in caplog.messages)
    assert token not in caplog.text


# ---- the window between the two checks (write first, then check) --------------------------------------------------------
def test_offer_passes_its_check_set_count_runs_completely_then_the_offer_stores(offers):
    """The exact window: the offer's POST is on its way (allowed was true), set_count checks for an offer (none yet),
    the offer then stores, set_count writes. Whatever the order inside, no offer may stand with more fields."""
    import threading
    ho, fields = offers.app.state.ho_offers, offers.app.state.ho_fields
    entered, release = _block_post(offers)
    t = threading.Thread(target=lambda: offers.check(), daemon=True)
    t.start()
    assert entered.wait(5)
    real = fields._offer_link_active

    def window():
        active = real()
        release.set()           # the offer's round trip ends and it stores (or not) right here
        t.join(10)
        return active
    fields._offer_link_active = window
    r = offers.c.post("/api/ho/fields/count", json={"count": 3})
    assert not t.is_alive()
    count = fields.count()
    offered = ho._offer is not None
    assert not (count > 1 and offered), (r.status_code, count, offered)
    assert (r.status_code == 200 and count == 3 and not offered) or (r.status_code == 409 and count == 1)


def test_set_count_writes_first_the_offer_stored_in_between_rolls_the_count_back(offers):
    """The mirror: the offer has stored but not checked yet; set_count runs completely, sees it and refuses; the offer's
    check then still finds one field."""
    from stadionuhr.horelay.fields import RelayError
    ho, fields = offers.app.state.ho_offers, offers.app.state.ho_fields
    real, fired = ho._allowed, []

    def allowed():
        if ho._offer is not None and not fired:        # the check after the store
            try:
                fields.set_count(3)
                fired.append("raised")
            except RelayError as e:
                fired.append(e.code)
        return real()
    ho._allowed = allowed
    assert offers.check()["phase"] == "offered"
    assert fired == ["offer_link"]
    assert fields.count() == 1 and ho._offer is not None
    assert offers.config.get("ho_fields") in (None, {"count": 1})


def test_collect_marks_the_link_first_a_count_raised_in_between_is_refused(offers):
    from stadionuhr.horelay.fields import RelayError
    ho, fields = offers.app.state.ho_offers, offers.app.state.ho_fields
    assert offers.check()["phase"] == "offered"
    real, fired = ho._allowed, []

    def allowed():
        if ho._adopting is not None and not fired:     # the check after the mark
            try:
                fields.set_count(3)
                fired.append("raised")
            except RelayError as e:
                fired.append(e.code)
        return real()
    ho._allowed = allowed
    offers.offers.accept()
    offers.wait_phase("linked")
    assert fired == ["offer_link"] and fields.count() == 1
    wait_for(lambda: offers.app.state.ho_relay.link() is not None, what="the offer link")
