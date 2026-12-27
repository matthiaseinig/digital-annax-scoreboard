"""Celtics Cup 2026 (#394): the clock connects a U13, U15 or U20 game to its scoresheet (AC15 to AC18), after
tk-relay-protocol 9.12 of hockey-online #2072. Since #549 the game is chosen by hand ("Mit Spielbericht verbinden": ``connect``)
and offered while it is on the board; ``choose`` below is that (the load, then the choice), the old "explicit" load.
The lowest seam: CupOffers (stadionuhr/horelay/cup_offer.py) with the real OfferClient and HoDevice against the in-process
fake of tests/ho_cup_offer_fakes.py, the relay a stand-in, time the test's.
The parts that live in the app (the panel's status, "Als Nächstes" after an abort) are at the end, against create_app."""
import json

import pytest
from ho_cup_offer_fakes import FakeClockRelay, FakeCupServer, fixture_uuid as their_uuid

from stadionuhr import cup
from stadionuhr.config import Config
from stadionuhr.horelay.cup_offer import DRAIN_S, GRACE_S, POLL_S, CupOffers, Fixture, fixture_uuid
from stadionuhr.horelay.device import HoDevice

BASE = "http://127.0.0.1:9"
IDS = [g["id"] for g in cup.bundled()["schedule"]]


def fx(fid: str) -> Fixture:
    return Fixture(cup.CLUB, cup.SLUG, fid, fid.split("-")[0])


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class Rig:
    def __init__(self, tmp_path, server=None, clock=None, name="a", enrolled=True):
        self.tmp, self.name = tmp_path, name
        self.clock = clock or Clock()
        self.server = server or FakeCupServer(self.clock, fixtures=IDS)
        self.config = Config(tmp_path / f"cfg-{name}")
        self.device_id, self.token = self.server.add_device()
        if enrolled:
            self.config.set("ho_device", {"device_id": self.device_id, "token": self.token, "venue": ["Eisstadion Türkheim"],
                                          "label": "Türkheim", "base": BASE, "enrolled_at": "2026-12-20T10:00:00+00:00"})
        self.device = HoDevice(self.config, base=BASE, send=self.server.send)
        self.planned = {}
        self.boot()

    def boot(self):
        """A process start on the same card: a new relay stand-in that holds what the card held."""
        old = getattr(self, "relay", None)
        self.relay = FakeClockRelay(self.server, self.device_id)
        if old is not None:
            self.relay.rec, self.relay.outbox = old.rec, old.outbox
        self.offers = CupOffers(self.device, self.relay, path=self.tmp / f"cup-offer-{self.name}.json", mono=self.clock,
                                wall=lambda: 1_800_000_000 + self.clock(), allowed=lambda: None,
                                planned_again=lambda fid, at: self.planned.get(fid, False))

    def run(self, seconds: float, step: float = 0.5):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.offers.step()
            self.clock.t += step
        self.offers.step()

    def reqs(self, method=None):
        return [r for r in self.server.requests if r["device"] == self.device_id and (method is None or r["method"] == method)]

    def phase(self):
        return self.offers.status()["phase"]


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def choose(rig, f):
    """The game comes to the board and the operator connects it (#549 AC2)."""
    rig.offers.load(f)
    return rig.offers.connect(f)


def linked(rig, fid):
    """The scoresheet asks, the clock polls: the link is adopted."""
    assert rig.server.ask(fid)["state"] == "linked"
    rig.run(POLL_S + 1)
    lid = rig.server.link_of(fid)
    assert rig.relay.link()["link_id"] == lid and rig.phase() == "connected"
    return lid


def test_the_fixture_id_is_the_contracts_vector():
    assert fixture_uuid("esvt", "celticscup2026", "u15-g4") == "6375702d-e51f-8d1a-a60b-6f79accb2308"
    assert fixture_uuid("esvt", "celticscup2026", "u13-g1") == "6375702d-72e3-8ff8-a058-10a772fd632d"
    assert all(fixture_uuid(cup.CLUB, cup.SLUG, f) == their_uuid(cup.CLUB, cup.SLUG, f) for f in IDS)


# ---- AC15: offered by itself, U11 never ------------------------------------------------------------------------------------
def test_ac15_a_full_ice_game_is_offered_and_its_scoresheet_links(rig):
    choose(rig, fx("u15-g4"))
    assert rig.server.requests == []                          # the load itself sends nothing: the clock never waits
    rig.run(1)
    (post,) = rig.reqs("POST")
    assert json.loads(post["body"]) == {"v": 1, "cup": {"club": "esvt", "slug": "celticscup2026", "fixtureId": "u15-g4"}}
    assert rig.phase() == "offered"
    linked(rig, "u15-g4")
    assert len(rig.reqs("POST")) == 1 and rig.relay.adopted == [rig.server.link_of("u15-g4")]
    rig.run(120)
    assert len(rig.reqs("POST")) == 1                         # linked: never offered while it holds the link


def test_ac15_u11_never_offers_or_sends(rig):
    for fid in ("u11-g1", "u11-g17"):
        choose(rig, fx(fid))
        rig.run(60)
    assert rig.server.requests == [] and rig.offers.status()["phase"] == "none"


def test_ac15_restart_polls_the_stored_offer_first(rig, tmp_path):
    choose(rig, fx("u13-g1"))
    rig.run(1)
    (post,) = rig.reqs("POST")
    oid = rig.server.offers[next(iter(rig.server.offers))]["id"]
    rig.clock.t += 90                                         # the power was off for 90 s: the offer no longer counts
    assert rig.server.counting("u13-g1") == []
    rig.boot()
    rig.offers.load(fx("u13-g1"))                             # "Spiel fortsetzen" or the game standing on the board again
    rig.offers.start(thread=False)
    rig.run(1)
    after = rig.server.requests[rig.server.requests.index(post) + 1:]
    assert [(r["method"], r["path"]) for r in after] == [("GET", f"/api/tk/v1/offers/{oid}")]
    assert len(rig.server.counting("u13-g1")) == 1            # the poll made it count again
    linked(rig, "u13-g1")
    assert len(rig.reqs("POST")) == 1


def test_ac15_restart_without_the_game_withdraws_the_offer(rig):
    choose(rig, fx("u13-g1"))
    rig.run(1)
    oid = next(iter(rig.server.offers))
    rig.boot()
    rig.offers.start(thread=False)                            # nothing of the cup stands on the board
    rig.run(5)
    assert [(r["method"], r["path"]) for r in rig.reqs()][1:] == [("DELETE", f"/api/tk/v1/offers/{oid}")]
    assert rig.server.offers[oid]["state"] == "withdrawn"


def test_ac15_offers_again_when_the_offer_expires_or_the_link_is_lost(rig):
    choose(rig, fx("u20-g2"))
    rig.run(1)
    rig.run(2 * 3600 + 30, step=5)                            # the offer ran out: posted again
    assert len(rig.reqs("POST")) == 2 and rig.phase() == "offered"
    lid = linked(rig, "u20-g2")
    rig.server.discard("u20-g2")                              # the scoresheet ended the link (a new one in the console)
    assert rig.relay.link() is None
    rig.run(15)
    assert len(rig.reqs("POST")) == 3
    assert linked(rig, "u20-g2") != lid
    rig.server.end_link(rig.server.link_of("u20-g2"), "relay")   # a daily budget: a new link would spend more
    rig.run(120)
    assert len(rig.reqs("POST")) == 3 and rig.phase() == "off" and rig.offers.status()["note"] == "budget"


def test_ac15_lost_collect_answer_posts_again_and_links(rig):
    choose(rig, fx("u13-g3"))
    rig.run(1)
    assert rig.server.ask("u13-g3")["state"] == "linked"
    rig.server.lose_next = True
    rig.run(POLL_S + 1)                                       # the collect: its answer is lost
    assert rig.relay.link() is None
    rig.run(POLL_S + 1)                                       # 409 offer-gone: posted again, which ends the lost link
    assert len(rig.reqs("POST")) == 2 and rig.server.link_of("u13-g3") is None
    linked(rig, "u13-g3")


# ---- AC16: the link of the game before -------------------------------------------------------------------------------------
def test_ac16_the_old_link_waits_for_its_entries_then_ends(rig):
    choose(rig, fx("u13-g1"))
    rig.run(1)
    old = linked(rig, "u13-g1")
    rig.relay.entry("queued", type="goal")
    rig.relay.entry("stored", type="penalty")
    choose(rig, fx("u13-g2"))
    rig.run(DRAIN_S / 2)
    assert rig.relay.link()["link_id"] == old and not rig.relay.link().get("ending")   # still waiting for its entries
    assert len(rig.reqs("POST")) == 1                         # nothing new is offered while the old link is on
    rig.relay.settle()
    rig.run(1)
    assert rig.relay.link() is None and [lid for lid, _ in rig.relay.sent] == [old, old]
    rig.run(1)
    assert json.loads(rig.reqs("POST")[-1]["body"])["cup"]["fixtureId"] == "u13-g2"


def test_ac16_the_wait_is_bounded(rig):
    choose(rig, fx("u13-g1"))
    rig.run(1)
    linked(rig, "u13-g1")
    rig.relay.entry("waiting", type="goal")                   # one that never settles
    choose(rig, fx("u13-g2"))
    rig.run(DRAIN_S + GRACE_S + 1)
    assert rig.relay.link() is None and len(rig.reqs("POST")) == 2


def test_ac16_a_link_made_for_this_game_never_ends(rig):
    choose(rig, fx("u15-g1"))
    rig.run(1)
    lid = linked(rig, "u15-g1")
    rig.offers.load(None)                                     # "Nächstes Spiel" of the same game: the reset of the load,
    rig.offers.step()                                         # (the worker may come in between)
    choose(rig, fx("u15-g1"))              # then the same fixture again
    rig.run(60)
    assert rig.relay.link()["link_id"] == lid and not rig.relay.link().get("ending")
    assert len(rig.reqs("POST")) == 1


def test_ac16_the_withdraw_waits_for_the_network_and_goes_first(rig):
    choose(rig, fx("u15-g1"))
    rig.run(1)
    oid = next(iter(rig.server.offers))
    rig.server.reachable = False
    choose(rig, fx("u15-g2"))
    rig.run(30)
    rig.server.reachable = True
    rig.run(40)                                               # the backoff of 4.8 is at most 30 s
    seen = [(r["method"], r["path"]) for r in rig.reqs()]
    assert seen[1] == ("DELETE", f"/api/tk/v1/offers/{oid}") and seen[2][0] == "POST"
    assert json.loads(rig.reqs("POST")[-1]["body"])["cup"]["fixtureId"] == "u15-g2"


# ---- AC17: what the panel shows, the clock stays the clock ------------------------------------------------------------------
def test_ac17_not_enrolled_sends_nothing(tmp_path):
    r = Rig(tmp_path, enrolled=False)
    choose(r, fx("u13-g1"))
    r.run(60)
    assert r.server.requests == [] and r.offers.status() == {**r.offers.status(), "phase": "off", "note": "not_enrolled"}


def test_ac17_an_old_server_falls_back_to_the_code_and_says_so_once(rig, caplog):
    rig.server.old = True                                     # hockey-online production 1a446256: no cup form
    choose(rig, fx("u13-g1"))
    caplog.set_level("INFO")
    rig.run(9 * 60)
    assert len(rig.reqs("POST")) == 1 and rig.offers.status()["note"] == "old_server" and rig.phase() == "off"
    rig.run(2 * 60)                                           # asked again after 10 minutes
    assert len(rig.reqs("POST")) == 2
    assert sum("older" in m for m in caplog.messages) == 1


def test_ac17_refused_quota_rate_limit_and_offline_leave_the_code(rig):
    choose(rig, fx("u13-g1"))
    rig.server.fail_next = (429, {"error": "rate-limited"}, {"Retry-After": "60"})
    rig.run(30)
    assert len(rig.reqs()) == 1                               # Retry-After holds everything back
    rig.run(35)
    assert len(rig.reqs("POST")) == 2 and rig.phase() == "offered"
    rig.server.reachable = False
    rig.run(30)
    assert rig.offers.status()["note"] == "offline" and rig.phase() == "offered"
    rig.server.reachable = True
    rig.relay.pair_code()                                     # the code, one tap away: the open offer is withdrawn
    rig.run(35)
    assert rig.reqs()[-1]["method"] == "DELETE" and rig.phase() == "code"
    choose(rig, fx("u13-x9"))              # not in the tournament
    rig.relay.rec = None
    rig.run(30)
    assert rig.offers.status()["note"] == "refused" and len([r for r in rig.reqs("POST")]) == 3


def test_ac17_polling_stays_within_the_address_limit(rig):
    choose(rig, fx("u13-g1"))
    rig.run(1800, step=0.5)
    assert rig.server.window_max() <= 14 and len(rig.reqs("GET")) >= 170


# ---- AC18 and the signed scoresheet ----------------------------------------------------------------------------------------
def test_ac18_after_the_abort_the_re_offer_goes_and_nothing_is_offered_until_loaded_again(rig):
    choose(rig, fx("u13-g1"))
    rig.run(1)
    test = linked(rig, "u13-g1")
    rig.relay.entry("queued", type="goal")
    rig.server.discard("u13-g1")                              # the test run thrown away in the console: its host ends it
    rig.run(12)
    assert len(rig.reqs("POST")) == 2                         # 9.12.3: offered again while the game is loaded
    rig.offers.load(None)                                     # "Spiel abbrechen": a new game
    rig.run(60)
    assert rig.reqs()[-1]["method"] == "DELETE" and len(rig.reqs("POST")) == 2
    assert rig.server.counting("u13-g1") == [] and rig.phase() == "none"
    choose(rig, fx("u13-g1"))              # the real game
    rig.run(1)
    real = linked(rig, "u13-g1")
    assert real != test and rig.relay.outbox.entries() == [] and rig.relay.sent == []


def test_a_signed_scoresheets_game_is_never_offered_again(rig):
    choose(rig, fx("u15-g3"))
    rig.run(1)
    linked(rig, "u15-g3")
    rig.server.final("u15-g3")
    rig.run(1)
    rig.server.end_link(rig.server.link_of("u15-g3"), "host")   # the auto end after the final
    rig.run(60)
    rig.offers.load(None)
    choose(rig, fx("u15-g3"))              # loaded again by hand
    rig.boot()
    choose(rig, fx("u15-g3"))              # and after a restart
    rig.offers.start(thread=False)
    rig.run(60)
    assert len(rig.reqs("POST")) == 1 and rig.offers.status()["note"] == "final"
    rig.planned["u15-g3"] = True                              # the public copy says it is planned again: a discarded test
    rig.run(1)
    assert len(rig.reqs("POST")) == 2


# ---- in the app: the wiring, the panel's status, "Als Nächstes" after an abort ----------------------------------------------
import time as _time                                          # noqa: E402

from fastapi.testclient import TestClient                     # noqa: E402
from sound_fakes import make_service                          # noqa: E402
from test_cup_394 import LOCAL, Site                          # noqa: E402

from stadionuhr.engine import Engine                          # noqa: E402
from stadionuhr.server import create_app                      # noqa: E402
from stadionuhr.state import Scoreboard                       # noqa: E402
from stadionuhr.transport import MockTransport                # noqa: E402


class CupSite(Site):
    """The app with an enrolled device whose transport is the fake of 9.12 (real time, a short worker step)."""

    def __init__(self, tmp_path, enrolled=True):
        self.server = FakeCupServer(_time.monotonic, fixtures=IDS)
        self.device_id, self.token = self.server.add_device()
        self.enrolled = enrolled
        super().__init__(tmp_path)

    def start(self, at="2026-12-28T07:55", synced=None):
        self.engine = Engine(MockTransport(), Scoreboard())
        self.app = create_app(self.engine, self.tmp / "cap", data_dir=self.tmp / "data", cup_http=self.http,
                              sound=make_service(self.tmp / "snd"), ho_device_kw={"base": BASE, "send": self.server.send},
                              ho_cup_kw={"tick_s": 0.05})
        if self.enrolled:
            self.app.state.config.set("ho_device", {"device_id": self.device_id, "token": self.token, "venue": ["Türkheim"],
                                                    "label": "Türkheim", "base": BASE, "enrolled_at": "2026-12-20T10:00:00+00:00"})
        self.at(at) if synced is None else self.trust(at, synced)
        self.c = TestClient(self.app, client=LOCAL)
        self.c.__enter__()
        self.board, self.fields = self.engine.board, self.app.state.ho_fields

    def posts(self):
        return [json.loads(r["body"])["cup"]["fixtureId"] for r in self.server.requests
                if r["method"] == "POST" and r["path"] == "/api/tk/v1/offers"]


def wait(cond, timeout=8.0):
    end = _time.monotonic() + timeout
    while not cond():
        assert _time.monotonic() < end, "timed out"
        _time.sleep(0.02)


def chosen(s, slot):
    """The cup game is loaded and "Mit Spielbericht verbinden" picks it (#549 AC2)."""
    s.load(slot)
    r = s.c.post("/api/cup/connect", json={"slot": slot})
    assert r.status_code == 200, r.text


@pytest.fixture
def app_site(tmp_path):
    s = CupSite(tmp_path)
    yield s
    s.stop()


def test_ac15_in_the_app_a_full_ice_load_offers_and_u11_never(app_site):
    s = app_site
    u13 = s.view("u13")["slots"][0]["id"]
    chosen(s, u13)
    wait(lambda: s.posts() == [u13])
    assert s.state()["cup"]["link"]["phase"] == "offered"
    oid = next(iter(s.server.offers))
    u11 = s.view("u11")["slots"][0]["id"]
    s.load(u11, confirm=None)
    wait(lambda: s.server.offers[oid]["state"] == "withdrawn")    # the game before: its offer goes
    _time.sleep(1.5)
    assert s.posts() == [u13] and "link" not in s.state()["cup"]


def test_ac15_in_the_app_the_league_offers_stay_quiet_while_a_cup_game_is_loaded(app_site):
    s = app_site
    s.load(s.view("u15")["slots"][0]["id"])
    assert s.app.state.cup_offers.loaded() and not s.app.state.ho_offers.a._allowed_now()
    assert s.c.post("/api/reset").status_code == 200         # "Neues Spiel": the league offers may again
    assert not s.app.state.cup_offers.loaded() and s.app.state.ho_offers.a._allowed_now()


def test_ac17_the_state_shows_the_link_and_warns_when_the_game_starts_unconnected(tmp_path):
    s = CupSite(tmp_path, enrolled=False)
    try:
        chosen(s, s.view("u13")["slots"][0]["id"])
        link = s.state()["cup"]["link"]
        assert link["phase"] == "off" and link["note"] == "not_enrolled" and link["warn"] is False
        s.play()                                              # the clock runs: it never waits for a scoresheet
        st = s.state()
        assert st["clock"]["running"] and st["cup"]["link"]["warn"] is True and s.server.requests == []
    finally:
        s.stop()


def test_ac18_after_spiel_abbrechen_the_game_is_next_again_and_cannot_be_resumed(app_site):
    s = app_site
    slot = s.view("u13")["slots"][0]["id"]
    chosen(s, slot)
    wait(lambda: s.posts() == [slot])
    s.play()                                                  # the test run
    r = s.c.post("/api/game/abort")
    assert r.status_code == 200, r.text
    assert s.view("u13")["next"] == slot                      # "Als Nächstes" again
    assert s.c.get("/api/game/saved").json() is None          # "Spiel fortsetzen" cannot bring the test back
    oid = next(iter(s.server.offers))
    wait(lambda: s.server.offers[oid]["state"] == "withdrawn")
    _time.sleep(1.5)
    assert s.posts() == [slot] and s.app.state.cup_offers.status()["phase"] == "none"


def test_ac17_automatic_posts_are_paced_and_capped(rig):
    """Whatever ends the offer at once (here a second process with the same token), at most one post every 10 s and five in 10 min."""
    choose(rig, fx("u13-g5"))
    for _ in range(1200):
        for o in rig.server.offers.values():
            o["state"] = "withdrawn" if o["state"] == "open" else o["state"]
        rig.offers.step()
        rig.clock.t += 0.5
    at = [r["at"] for r in rig.reqs("POST")]
    assert len(at) == 5 and min(b - a for a, b in zip(at, at[1:])) >= 10


def test_ac17_withdraws_after_a_restart_stay_within_the_limit(rig):
    """A card with many withdraws that wait (a day offline): they go out, never more than the module's share of the limit."""
    ids = [f"{k:022d}" for k in range(16)]
    rig.offers.path.write_text(json.dumps({"v": 1, "deletes": ids, "final": {}}))
    rig.boot()
    rig.offers.start(thread=False)
    rig.run(120)
    assert len(rig.reqs("DELETE")) == 16 and rig.server.window_max() <= 14


def test_ac16_in_the_app_reloading_the_same_game_keeps_its_offer_however_slow_the_card(app_site, monkeypatch):
    """A reload of the game on the board resets the board first; a slow SD card (here 1.3 s for a crest) must not let the worker
    take the reset for another game: the offer, and so a link made for it, stays (review of PR #464, issue 1)."""
    from pathlib import Path
    s = app_site
    slot = s.view("u13")["slots"][0]["id"]
    chosen(s, slot)
    wait(lambda: s.posts() == [slot])
    oid = next(iter(s.server.offers))
    real, slow = Path.write_bytes, []

    def write_bytes(self, data):
        if self.name.startswith("team-"):
            slow.append(self.name)
            _time.sleep(1.3)
        return real(self, data)
    monkeypatch.setattr(Path, "write_bytes", write_bytes)
    s.load(slot)                                              # the same game again
    monkeypatch.setattr(Path, "write_bytes", real)
    _time.sleep(1.5)
    assert slow, "no crest was written: the test is not slow"
    assert s.server.offers[oid]["state"] == "open"
    assert [r for r in s.server.requests if r["method"] == "DELETE"] == [] and s.posts() == [slot]


def test_ac16_a_load_in_progress_never_ends_this_games_link(rig):
    """The same at the seam, with the link: during a load (reset, then the game written again) the gap is no change of game."""
    F = fx("u15-g4")
    choose(rig, F)
    rig.run(1)
    lid = linked(rig, "u15-g4")
    with rig.offers.loading():
        rig.offers.load(None)                                 # the reset of the reload
        rig.run(DRAIN_S + 2)                                  # the card is slow
        rig.offers.load(F)
    rig.run(DRAIN_S + 2)
    assert rig.relay.link()["link_id"] == lid and not rig.relay.link().get("ending") and rig.server.link_of("u15-g4") == lid


def test_ac17_offers_switched_off_before_the_withdraw_say_so_and_back_off(rig):
    """The switch goes off between a post and its withdraw (404 offers-off on the DELETE): the panel says "offers off", not
    "connecting", and the withdraw is not tried twice a minute (review of PR #464, issue 3)."""
    choose(rig, fx("u15-g4"))
    rig.run(1)
    assert len(rig.reqs("POST")) == 1
    rig.server.offers_on = False
    choose(rig, fx("u15-g5"))                                 # another game: its offer goes first
    rig.run(GRACE_S + 2)
    st = rig.offers.status()
    assert (st["phase"], st["note"]) == ("off", "offers_off"), st
    n = len(rig.reqs("DELETE"))
    rig.run(300, step=1)
    assert len(rig.reqs("DELETE")) == n                       # backed off (10 minutes), the withdraw waits
    rig.server.offers_on = True
    rig.run(400, step=5)
    assert len(rig.reqs("DELETE")) == n + 1 and len(rig.reqs("POST")) == 2
