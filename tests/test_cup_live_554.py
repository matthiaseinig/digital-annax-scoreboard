"""#554: the live score of the U11 from hockey-online (tk-relay-protocol 9.15, hockey-online #2437, ``GET .../cup-live``). The scorer
phones are authoritative (owner D31, D32, D34 of 2026-12-26); the clock reads their score and puts it into the U11 store through
``app.state.cup_score_state`` (#552). Nothing here reaches the network: hockey-online is the fake of tests/ho_cup_offer_fakes.py.

* The lowest seam, ``CupLive`` (stadionuhr/horelay/cup_live.py) with the real OfferClient and HoDevice and the test's time: the wire
  form and the test vector of 9.15.3, the poll schedule (AC1, AC5), the refusals (AC3) and the logs (AC6).
* The app (``LiveSite``): the window of the U11 day and the slot on the board (AC1), the store (AC2, AC3), the state the panel shows
  (AC4) and the cup tile as the switch of a spare clock (AC5). The panel itself is tests/u11_live_554_check.mjs.
* The last rev applied: 9.15.2 forgets it when a game is loaded, the same one again too (#558). As a guard of the clock's own (not
  part of 9.15.2) it also belongs to the host the clock asked (the hockey-online origin), the cup (club, slug), the game and the
  game's date. A rev of another host or date never holds back a score, so a trial against staging cannot block the cup day. A reset
  of a U11 game (#551, "Testlauf zurücksetzen") forgets it.
* Verifier round 1 of #555 (``vr1_``): the panel says ``idle`` while nothing is asked, ``not_enrolled`` for a record the client
  refuses, and a ``pollS`` below 5 s is read as 5 s.
* Verifier round 2 of #555 (``vr2_``): a refused record that changes is asked at once, a 429 before the first answer waits at least
  5 s, ``revoked`` and ``not_enrolled`` come before ``idle``, and "Spiel fortsetzen" keeps the last rev while a load forgets it."""
import json
import logging
import time
from itertools import pairwise

import pytest
from fastapi.testclient import TestClient
from ho_cup_offer_fakes import CUP_LIVE, FakeCupServer
from test_cup_394 import LOCAL, make_service
from test_cup_auto_link_394 import BASE, IDS, Clock, wait
from test_cup_ops_549 import fresh, ok, saved
from test_cup_results_476 import G1, _Dev
from test_cup_results_476 import Rig as StoreRig
from test_cup_results_app_476 import S1, U11Site

from stadionuhr import cup
from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.horelay import offer_client
from stadionuhr.horelay.cup_live import CupLive
from stadionuhr.horelay.device import HoDevice
from stadionuhr.horelay.offer_client import OfferClient, OfferError
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

# ---- the test vector of 9.15.3, as it stands in hockey-online docs/architecture/tk-relay-protocol.md (c02c8dd19) ----------------
VECTOR = (b'{"v":1,"on":true,"games":[{"cup":{"club":"esvt","slug":"celticscup2026","fixtureId":"u11-g1"},"home":3,"away":1,"rev":5},'
          b'{"cup":{"club":"esvt","slug":"celticscup2026","fixtureId":"u11-g2"},"home":0,"away":2,"rev":7},'
          b'{"cup":{"club":"esvt","slug":"celticscup2026","fixtureId":"u11-g3"},"home":0,"away":0,"rev":0}],'
          b'"pollS":7,"serverNow":1798527480000}')
BETWEEN = b'{"v":1,"on":true,"games":[],"pollS":60,"serverNow":1798528140000}'
OFF = b'{"v":1,"on":false,"games":[],"pollS":60,"serverNow":1798527480000}'
ESVT = {"club": "esvt", "slug": "celticscup2026"}


@pytest.fixture(autouse=True)
def quick_floor(monkeypatch, request):
    """The app's tests let hockey-online say ``pollS`` 1 so they are quick: the clock's floor of 5 s (offer_client.py) is lowered for
    them. A test that asks for ``real_floor`` keeps it."""
    if "real_floor" not in request.fixturenames:
        monkeypatch.setattr(offer_client, "LIVE_POLL_FLOOR_S", 1, raising=False)


@pytest.fixture
def real_floor():
    """The clock's own floor of ``pollS``, as it ships."""


def game(fid, home, away, rev, **cup_over):
    return {"cup": {**ESVT, "fixtureId": fid, **cup_over}, "home": home, "away": away, "rev": rev}


# ---- the lowest seam -----------------------------------------------------------------------------------------------------------
class LiveRig:
    """CupLive with the real client and device against the fake; time is the test's. ``wanted``: a U11 slot on the board or the
    window of the U11 day. ``applied``: what went to the store."""

    def __init__(self, tmp_path, enrolled=True):
        self.clock = Clock()
        self.server = FakeCupServer(self.clock, fixtures=IDS)
        self.server.live_on = True
        self.server.rink_ms = lambda: 1798527480000 + int((self.clock.t - 1000.0) * 1000)
        self.device_id, self.token = self.server.add_device()
        self.config = Config(tmp_path / "cfg")
        if enrolled:
            self.enroll(self.device_id, self.token)
        self.tries: list[float] = []                   # every poll the clock tried, also those that never arrived
        self.device = HoDevice(self.config, base=BASE, send=self._send)
        self.wanted, self.applied, self.hosts, self.changes = True, [], [], 0
        self.live = CupLive(self.device, club=cup.CLUB, slug=cup.SLUG, mono=self.clock, on_change=self._changed)
        self.live.rules(wanted=lambda: self.wanted, apply=self._apply)

    def enroll(self, device_id, token):
        self.config.set("ho_device", {"device_id": device_id, "token": token, "venue": ["Türkheim"], "label": "Türkheim",
                                      "base": BASE, "enrolled_at": "2026-12-20T10:00:00+00:00"})

    def _send(self, *a, **kw):
        self.tries.append(self.clock.t)
        return self.server.send(*a, **kw)

    def _apply(self, gid, home, away, rev, *, host):
        self.applied.append((gid, home, away, rev))
        self.hosts.append(host)
        return {"game": gid, "home": home, "away": away, "taken": "applied"}

    def _changed(self):
        self.changes += 1

    def run(self, seconds, step=0.5):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.live.step()
            self.clock.t += step
        self.live.step()

    def polls(self):
        return [r["at"] for r in self.server.lives()]

    def next_poll(self, step=0.5, limit=8000.0):
        """Runs until the next poll reached hockey-online; the clock then stands at that poll."""
        n, end = len(self.polls()), self.clock.t + limit
        while True:
            self.live.step()
            if len(self.polls()) > n:
                return
            assert self.clock.t < end, "no poll"
            self.clock.t += step

    def gaps(self):
        at = self.polls()
        return [round(b - a, 1) for a, b in pairwise(at)]

    def phase(self):
        return self.live.status()["phase"]


@pytest.fixture
def rig(tmp_path):
    return LiveRig(tmp_path)


def test_ac2_the_test_vector_of_9_15_3_is_read_as_it_stands():
    dev = _Dev(200, None, raw=VECTOR)
    ans = OfferClient(dev).cup_live()
    method, url, body, headers = dev.sent[0]
    assert (method, url, body) == ("GET", BASE + CUP_LIVE, None)
    assert headers == {"Authorization": "Bearer " + "t" * 43} and "Origin" not in headers
    assert ans == {"on": True, "poll_s": 7, "server_now": 1798527480000, "host": BASE, "games": [
        {"club": "esvt", "slug": "celticscup2026", "fixture_id": "u11-g1", "home": 3, "away": 1, "rev": 5},
        {"club": "esvt", "slug": "celticscup2026", "fixture_id": "u11-g2", "home": 0, "away": 2, "rev": 7},
        {"club": "esvt", "slug": "celticscup2026", "fixture_id": "u11-g3", "home": 0, "away": 0, "rev": 0}]}
    assert OfferClient(_Dev(200, None, raw=BETWEEN)).cup_live() == {"on": True, "games": [], "poll_s": 60, "server_now": 1798528140000,
                                                                    "host": BASE}
    assert OfferClient(_Dev(200, None, raw=OFF)).cup_live()["on"] is False


def test_ac3_the_answers_of_9_15_3_that_are_no_answer_and_the_games_that_are_dropped():
    top = json.loads(VECTOR)
    for bad in ({**top, "v": 2}, {**top, "v": True}, {**top, "games": {}}, {**top, "on": "true"}, {**top, "pollS": 0},
                {**top, "pollS": 3601}, {**top, "pollS": 7.5}, {**top, "serverNow": None}, [], None):
        with pytest.raises(OfferError) as e:
            OfferClient(_Dev(200, bad)).cup_live()
        assert e.value.code == "bad_answer", bad
    with pytest.raises(OfferError) as e:
        OfferClient(_Dev(200, None, raw=b"<html>portal</html>")).cup_live()
    assert e.value.code == "bad_answer"
    keep = game("u11-g4", 1, 0, 1)
    for drop in (game("u11-g1", -1, 0, 1), game("u11-g1", 0, 100, 1), game("u11-g1", 0, 0, 1.5), game("u11-g1", 0, 0, -1),
                 game("u11-g1", True, 0, 1), {"cup": {"club": "esvt", "slug": "celticscup2026"}, "home": 1, "away": 0, "rev": 1},
                 game("u11-g1", 1, 0, 1, fixtureId="U11 G1"), {"home": 1, "away": 0, "rev": 1}, "u11-g1"):
        got = OfferClient(_Dev(200, {**top, "games": [drop, {**keep, "later": 1}]})).cup_live()
        assert [g["fixture_id"] for g in got["games"]] == ["u11-g4"], drop
    assert OfferClient(_Dev(200, {**top, "later": {"x": 1}})).cup_live()["poll_s"] == 7         # unknown keys are ignored


@pytest.mark.parametrize("status,err,code", [(404, "not-found", "old_server"), (404, "offers-off", "offers_off"),
                                             (405, "method", "old_server"), (401, "unauthorized", "device_revoked"),
                                             (429, "rate-limited", "rate_limited"), (503, "unavailable", "unavailable")])
def test_ac3_ac5_each_refusal_of_9_15_2_has_its_code(status, err, code):
    with pytest.raises(OfferError) as e:
        OfferClient(_Dev(status, {"error": err})).cup_live()
    assert e.value.code == code


def test_ac1_it_never_polls_without_enrollment(tmp_path):
    r = LiveRig(tmp_path, enrolled=False)
    r.run(120)
    assert r.polls() == [] and r.phase() == "not_enrolled"


def test_ac1_it_polls_only_while_wanted(rig):
    rig.wanted = False
    rig.run(120)
    assert rig.polls() == []
    rig.wanted = True
    rig.run(30)
    assert len(rig.polls()) == 1                       # pollS 60 between rounds: one poll in 30 s
    rig.wanted = False
    rig.run(600)
    assert len(rig.polls()) == 1


def test_ac1_ac5_it_obeys_poll_s_of_each_answer_and_never_polls_faster(rig):
    rig.server.live = {"u11-g1": [0, 0, 0]}
    rig.server.live_poll_s = 7
    rig.run(70)
    assert rig.gaps() and set(rig.gaps()) == {7.0}
    for poll_s in (60, 300, 3600):
        rig.server.live, rig.server.live_idle_s = {}, poll_s
        before = len(rig.polls())
        rig.run(poll_s * 2 + 7, step=1.0)
        assert rig.gaps()[before:] and min(rig.gaps()[before:]) >= poll_s and len(rig.polls()) - before <= 3, poll_s


def test_ac2_each_listed_game_with_a_rev_goes_to_the_store_and_rev_0_never(rig):
    rig.server.live_body = json.loads(VECTOR)
    rig.run(0)
    assert rig.applied == [("u11-g1", 3, 1, 5), ("u11-g2", 0, 2, 7)]       # field 3: nobody counts, the clock keeps its own
    assert rig.phase() == "live"


def test_ac2_a_game_of_another_tournament_is_never_applied(rig):
    rig.server.live_body = {"v": 1, "on": True, "games": [game("u11-g1", 3, 1, 5, club="other"), game("u11-g2", 1, 1, 2, slug="x"),
                                                          game("u11-g3", 2, 0, 1)], "pollS": 7, "serverNow": 1}
    rig.run(0)
    assert rig.applied == [("u11-g3", 2, 0, 1)]


def test_ac3_on_false_a_404_and_a_405_keep_the_score_and_never_apply(rig):
    rig.server.live_switch = False
    for body in (json.loads(OFF), {"v": 1, "on": False, "games": [game("u11-g1", 9, 9, 99)], "pollS": 60, "serverNow": 1}):
        rig.server.live_body = body
        rig.run(70, step=1.0)
        assert rig.applied == [] and rig.phase() == "off"
    for fail in ((404, {"error": "not-found"}, {}), (404, {"error": "offers-off"}, {}), (405, {"error": "method"}, {"Allow": "GET"})):
        rig.server.fail_next = fail
        rig.next_poll()
        assert rig.phase() == "off", fail
        rig.next_poll()
        assert rig.gaps()[-1] == 600.0, fail         # an older Worker or offers off: asked again after 600 s
    assert rig.applied == []


def test_ac5_it_backs_off_on_errors_up_to_60_s_and_goes_back_to_poll_s(rig):
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.run(14)
    rig.server.reachable = False
    rig.run(200)
    assert rig.phase() == "offline"
    rig.server.reachable = True
    rig.run(120)
    # every try: 7 s apart, then the failed ones (they never arrived) 10, 20, 40, 60 and 60 s apart, then 7 s again
    gaps = [round(b - a, 1) for a, b in pairwise(rig.tries)]
    assert gaps[:3] == [7.0, 7.0, 7.0] and gaps[3:8] == [10.0, 20.0, 40.0, 60.0, 60.0], gaps
    assert set(rig.gaps()[-5:]) == {7.0} and rig.phase() == "live"


@pytest.mark.parametrize("fail", [(503, {"error": "unavailable"}, {}), (200, {"v": 1, "on": True, "games": [], "pollS": 0, "serverNow": 1}, {}),
                                  "lost"])
def test_ac5_a_503_a_bad_answer_and_a_lost_answer_wait_at_least_10_s(rig, fail):
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.run(1)
    if fail == "lost":
        rig.server.lose_next = True
    else:
        rig.server.fail_next = fail
    rig.next_poll()
    assert rig.phase() == "offline" and rig.gaps()[-1] == 7.0
    rig.next_poll()
    assert rig.gaps()[-1] == 10.0 and rig.phase() == "live"


def test_ac5_a_long_poll_s_is_never_shortened_by_the_backoff(rig):
    rig.server.live_idle_s = 300
    rig.run(1)
    rig.server.reachable = False
    rig.run(1300, step=1.0)
    gaps = [round(b - a) for a, b in pairwise(rig.tries)]
    assert gaps and min(gaps) >= 300, gaps


def test_ac5_a_429_waits_for_retry_after_and_never_less_than_poll_s(rig):
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.run(1)
    rig.server.fail_next = (429, {"error": "rate-limited"}, {"Retry-After": "60"})
    rig.next_poll()
    assert rig.phase() == "offline"
    rig.next_poll()
    assert rig.gaps()[-1] == 60.0 and rig.phase() == "live"
    rig.server.fail_next = (429, {"error": "rate-limited"}, {"Retry-After": "2"})
    rig.next_poll()
    rig.next_poll()
    assert rig.gaps()[-1] == 7.0                        # Retry-After 2, but pollS 7


def test_ac5_one_clock_in_a_game_stays_far_below_the_limiter_of_hockey_online(rig):
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.run(3600)
    at = rig.polls()
    assert len(at) == 515 and all(r["path"] == CUP_LIVE for r in rig.server.requests)       # one route, nothing else asked
    assert max(sum(1 for t in at if s <= t < s + 60) for s in at) == 9 and rig.phase() == "live"    # 7 s: 9 a minute of the 20


def test_ac3_ac5_a_401_stops_until_the_clock_is_enrolled_again(rig):
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.run(1)
    rig.server.revoke(rig.token)
    rig.run(8)
    before = len(rig.polls())
    rig.run(7200, step=5.0)
    assert len(rig.polls()) == before and rig.phase() == "revoked"
    dev, token = rig.server.add_device()
    rig.enroll(dev, token)
    rig.run(1)
    assert len(rig.polls()) == before + 1 and rig.phase() == "live"


def test_ac4_the_status_says_what_the_panel_shows_and_tells_the_state(rig):
    assert rig.phase() == "waiting"
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.run(0)
    assert rig.phase() == "live" and rig.changes >= 1
    seen = rig.changes
    rig.run(14)
    assert rig.changes == seen                         # the same phase: no push of the state
    rig.server.live_switch = False
    rig.run(8)
    assert rig.phase() == "off" and rig.changes == seen + 1
    rig.server.reachable = False
    rig.run(61)
    assert rig.phase() == "offline"
    assert set(rig.live.status()) == {"phase"}


def test_ac6_the_token_is_in_no_log_line_on_any_path(rig, caplog):
    caplog.set_level(logging.DEBUG)
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.run(1)
    for fail in ((503, {"error": "unavailable"}, {}), (429, {"error": "rate-limited"}, {"Retry-After": "1"}),
                 (200, {"v": 2}, {}), (404, {"error": "offers-off"}, {})):
        rig.server.fail_next = fail
        rig.run(700, step=1.0)
    rig.server.lose_next = True
    rig.run(70)
    rig.server.reachable = False
    rig.run(70)
    rig.server.reachable = True

    def broken(*a, **kw):
        raise RuntimeError(f"Authorization: Bearer {rig.token}")     # a transport whose error text carries the request
    rig.device.send = broken
    rig.run(70)
    rig.device.send = rig._send
    rig.live.rules(wanted=lambda: True, apply=lambda *a, **kw: (_ for _ in ()).throw(RuntimeError(rig.token)))
    rig.server.live = {"u11-g1": [2, 0, 2]}
    rig.run(70)
    rig.server.revoke(rig.token)
    rig.run(70)
    assert caplog.records and rig.phase() == "revoked"
    for rec in caplog.records:
        text = rec.getMessage() + repr(rec.args) + (rec.exc_text or "") + repr(rec.exc_info)
        assert rig.token not in text and rig.device_id not in text, rec.getMessage()
    assert rig.token not in json.dumps(rig.live.status())


# ---- the app ----------------------------------------------------------------------------------------------------------------
class LiveSite(U11Site):
    """The app on the U11 day, enrolled at the fake with cup-live on; hockey-online says pollS 1 so a test is quick."""

    def __init__(self, tmp_path, enroll=True):
        self.live_kw, self.enroll, self.base = {"tick_s": 0.02}, enroll, BASE
        super().__init__(tmp_path)

    def start(self, at="2026-12-29T07:45", synced=None):
        self.server.live_on = True
        self.server.live_poll_s = self.server.live_idle_s = 1
        self.engine = Engine(MockTransport(), Scoreboard())
        self.app = create_app(self.engine, self.tmp / "cap", data_dir=self.tmp / "data", cup_http=self.http,
                              sound=make_service(self.tmp / "snd"), ho_device_kw={"base": self.base, "send": self.server.send},
                              ho_cup_kw={"tick_s": 0.05}, ho_results_kw={"tick_s": 0.02}, ho_live_kw=self.live_kw)
        if self.enroll:
            self.app.state.config.set("ho_device", {"device_id": self.device_id, "token": self.token, "venue": ["Türkheim"],
                                                    "label": "Türkheim", "base": self.base,
                                                    "enrolled_at": "2026-12-20T10:00:00+00:00"})
        self.at(at)
        self.c = TestClient(self.app, client=LOCAL)
        self.c.__enter__()
        self.board, self.fields, self.results = self.engine.board, self.app.state.ho_fields, self.app.state.cup_results

    def rows(self):
        return [(r["id"], r["home"], r["away"], r["source"]) for r in self.state()["cup"]["results"]]

    def live(self):
        return self.state().get("cup_live")

    def polls(self):
        return len(self.server.lives())

    def tap(self, gid, side, delta):
        r = self.c.post("/api/cup/results/score", json={"game": gid, "side": side, "delta": delta})
        assert r.status_code == 200, r.text

    def polled(self, n=2, timeout=8.0):
        """``n`` more polls reached hockey-online."""
        start = self.polls()
        wait(lambda: self.polls() >= start + n, timeout)
        time.sleep(0.1)


@pytest.fixture
def live_site(tmp_path):
    s = LiveSite(tmp_path)
    yield s
    s.server.reachable = True
    s.stop()


def begin(site):
    for path in ("/api/pregame/begin", "/api/clock/start"):
        assert site.c.post(path, json={}).status_code == 200, path


def test_ac1_the_app_polls_in_the_window_of_the_u11_day_and_with_a_slot_on_the_board_only(live_site):
    s = live_site
    s.polled()                                         # 07:45 on 29 Dec, 5 minutes before the first U11 game: in the window
    for at in ("2026-12-29T14:30", "2026-12-28T21:30", "2026-12-29T06:00"):
        s.at(at)
        time.sleep(1.3)                                # (a poll that was on its way)
        before = s.polls()
        time.sleep(2.5)
        assert s.polls() == before, at                 # outside the window, no U11 slot on the board: no poll
    s.load(S1[0])                                      # a U11 slot on the board at 06:00: polls also outside the window
    s.polled()


def test_ac1_the_cup_tile_switched_off_stops_the_polls(live_site):
    s = live_site
    s.polled()
    s.app.state.cup.store.data["hidden"] = True        # POST /api/cup/settings {"hidden": true}: a spare clock (AC5)
    time.sleep(1.3)
    before = s.polls()
    time.sleep(2.5)
    assert s.polls() == before


def test_ac1_an_app_without_enrollment_never_polls(tmp_path):
    s = LiveSite(tmp_path, enroll=False)
    try:
        s.load(S1[0])
        time.sleep(2.5)
        assert s.polls() == 0 and s.live() == {"phase": "not_enrolled"}
    finally:
        s.stop()


def test_ac2_the_test_vector_goes_into_the_u11_store_with_source_ho(live_site):
    s = live_site
    s.load(S1[0])
    begin(s)
    s.tap(S1[2], "home", 1)                            # field 3: the operator counted, nobody on the phone
    s.server.live = {S1[0]: [3, 1, 5], S1[1]: [0, 2, 7], S1[2]: [0, 0, 0]}
    s.server.live_body = json.loads(VECTOR)
    wait(lambda: s.rows()[0][1:] == (3, 1, "ho"))
    s.polled(timeout=20.0)                             # the vector says pollS 7: the next poll 7 s later
    assert s.rows() == [(S1[0], 3, 1, "ho"), (S1[1], 0, 2, "ho"), (S1[2], 1, 0, "panel")]
    card = json.loads((s.tmp / "data" / "cup-results.json").read_text("utf-8"))["games"]
    assert card[S1[0]]["remote"]["rev"] == 5 and card[S1[1]]["remote"]["rev"] == 7 and card[S1[2]]["remote"] is None
    s.server.live[S1[0]] = [4, 1, 5]                   # the same rev with another score: not newer
    s.polled()
    assert s.rows()[0] == (S1[0], 3, 1, "ho")
    s.server.live[S1[0]] = [2, 1, 6]                   # the phone took a goal back: lower, but newer
    wait(lambda: s.rows()[0] == (S1[0], 2, 1, "ho"))


def test_ac3_a_hand_change_stays_until_a_higher_rev_and_every_gap_keeps_the_score(live_site):
    s = live_site
    s.load(S1[0])
    begin(s)
    s.server.live = {S1[0]: [3, 1, 5]}
    wait(lambda: s.rows()[0] == (S1[0], 3, 1, "ho"))
    s.tap(S1[0], "away", 1)                            # the operator by hand
    s.polled()
    assert s.rows()[0] == (S1[0], 3, 2, "panel") and s.live() == {"phase": "live"}
    s.server.live_switch = False                       # switched off at the console
    s.polled()
    assert s.rows()[0] == (S1[0], 3, 2, "panel") and s.live() == {"phase": "off"}
    s.server.live_switch, s.server.live = True, {}     # the game is no longer listed
    s.polled()
    assert s.rows()[0] == (S1[0], 3, 2, "panel") and s.live() == {"phase": "live"}
    s.tap(S1[0], "home", 1)
    s.server.live = {S1[0]: [5, 1, 6]}                 # somebody counted on the phone meanwhile: HockeyOnline's whole score
    wait(lambda: s.rows()[0] == (S1[0], 5, 1, "ho"))
    s.server.reachable = False
    wait(lambda: s.live() == {"phase": "offline"})
    s.tap(S1[0], "home", 1)
    assert s.rows()[0] == (S1[0], 6, 1, "panel")       # the operator goes on by hand
    s.server.reachable = True


def test_ac4_the_state_of_a_u11_slot_says_where_the_scores_come_from(live_site):
    s = live_site
    assert "cup_live" not in s.state()                 # no U11 slot on the board
    s.load(S1[0])
    begin(s)
    s.server.live = {S1[1]: [0, 1, 1]}
    wait(lambda: s.live() == {"phase": "live"})
    s.tap(S1[0], "home", 1)
    wait(lambda: s.rows()[1][3] == "ho")
    assert [r[3] for r in s.rows()] == ["panel", "ho", None]
    s.server.reachable = False
    wait(lambda: s.live() == {"phase": "offline"})
    s.server.reachable = True


def test_ac6_no_token_in_the_state_the_card_or_a_log_line_of_the_app(live_site, caplog):
    caplog.set_level(logging.DEBUG)
    s = live_site
    s.load(S1[0])
    begin(s)
    s.server.live = {S1[0]: [1, 0, 1]}
    wait(lambda: s.rows()[0][1:] == (1, 0, "ho"))
    s.server.fail_next = (503, {"error": "unavailable"}, {})
    s.polled(1)
    text = json.dumps(s.state()) + (s.tmp / "data" / "cup-results.json").read_text("utf-8")
    assert s.token not in text
    assert not [r for r in caplog.records if s.token in r.getMessage() + repr(r.args)]


# ---- the last rev applied: host, cup, game and date (the clock's own guard, not part of 9.15.2) --------------------------------
STAGING, PRODUCTION = BASE, "http://localhost:9"          # two hockey-online origins (http only to a loopback host)
KEY = {"host": "https://staging.example", "club": "esvt", "slug": "celticscup2026", "date": "2026-12-29"}


def card_of(path):
    return json.loads(path.read_text("utf-8"))["games"]


def test_rev_key_a_rev_of_another_host_cup_or_date_never_holds_back_a_score(tmp_path):
    rig = StoreRig(tmp_path)
    assert rig.r.remote(G1, {"home": 5, "away": 4}, rev=9, key=KEY) == "applied"       # the staging trial counted up to 9
    assert rig.r.remote(G1, {"home": 0, "away": 0}, rev=9, key=KEY) == "stale"
    for other in ({**KEY, "host": "https://hockey-online.example"}, {**KEY, "date": "2026-12-28"}, {**KEY, "club": "other"},
                  {**KEY, "slug": "othercup"}):
        assert rig.r.remote(G1, {"home": 1, "away": 0}, rev=1, key=other) == "applied", other      # a rev of 1 of another key
        assert rig.r.get(G1)["score"] == {"home": 1, "away": 0} and rig.r.get(G1)["remote"]["key"] == other
        assert rig.r.remote(G1, {"home": 7, "away": 7}, rev=1, key=other) == "stale", other        # within one key: by rev
        assert rig.r.remote(G1, {"home": 5, "away": 4}, rev=9, key=KEY) == "applied"         # and back: staging's own rev 9
    assert rig.r.remote(G1, {"home": 1, "away": 0}, rev=1, key=KEY) == "stale"           # the same key: held back by rev
    assert rig.r.get(G1)["score"] == {"home": 5, "away": 4}


def test_rev_key_the_key_is_on_the_card_and_a_card_without_one_never_holds_back(tmp_path):
    rig = StoreRig(tmp_path)
    rig.r.remote(G1, {"home": 5, "away": 4}, rev=9, key=KEY)
    assert card_of(rig.path)[G1]["remote"]["key"] == KEY
    rig.boot()
    assert rig.r.remote(G1, {"home": 0, "away": 0}, rev=9, key=KEY) == "stale"       # after a restart: the same key, by rev
    card = json.loads(rig.path.read_text("utf-8"))
    for old in (None, {**KEY, "host": 5}, {**KEY, "date": "29.12.2026"}, {"host": KEY["host"]}, "staging"):
        if old is None:
            del card["games"][G1]["remote"]["key"]                    # a card of the build of the staging trial: no key
        else:
            card["games"][G1]["remote"]["key"] = old                  # a damaged key: dropped, the score stays
        rig.path.write_text(json.dumps(card), "utf-8")
        rig.boot()
        assert rig.r.get(G1)["score"] == {"home": 5, "away": 4} and rig.r.get(G1)["remote"]["key"] is None, old
        assert rig.r.remote(G1, {"home": 1, "away": 0}, rev=1, key=KEY) == "applied", old
        card = json.loads(rig.path.read_text("utf-8"))
        card["games"][G1]["remote"].update(score={"home": 5, "away": 4}, rev=9)
        card["games"][G1]["score"] = {"home": 5, "away": 4}


def test_rev_key_the_poller_names_the_host_it_asked(rig):
    rig.server.live_body = json.loads(VECTOR)
    rig.run(0)
    assert rig.applied and rig.hosts == [BASE] * len(rig.applied)


def test_rev_key_in_the_app_the_staging_trial_never_blocks_the_cup_day(tmp_path):
    s = LiveSite(tmp_path)
    try:
        s.load(S1[0])
        s.server.live = {S1[0]: [5, 4, 9]}                            # tonight's trial against staging: rev 9
        wait(lambda: s.game(S1[0])["score"] == {"home": 5, "away": 4})
        assert card_of(s.tmp / "data" / "cup-results.json")[S1[0]]["remote"]["key"] == {
            "host": STAGING, "club": "esvt", "slug": "celticscup2026", "date": "2026-12-29"}     # the plan's date of the game
        s.stop()
        s.base = PRODUCTION                                           # the update: the clock asks production from now on
        s.server.live = {S1[0]: [1, 0, 1]}                            # 29 Dec: the phone's first goal, rev 1
        s.start()
        wait(lambda: s.game(S1[0])["score"] == {"home": 1, "away": 0} and s.game(S1[0])["source"] == "ho")
        assert card_of(s.tmp / "data" / "cup-results.json")[S1[0]]["remote"]["key"]["host"] == PRODUCTION
        s.server.live = {S1[0]: [9, 9, 1]}                            # within production: by rev again
        s.polled()
        assert s.game(S1[0])["score"] == {"home": 1, "away": 0}
    finally:
        s.server.reachable = True
        s.stop()


# ---- a reset of a U11 game forgets its last rev (#551) --------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["slot", "all"])
def test_reset_a_reset_u11_game_forgets_its_last_rev(live_site, how):
    s = live_site
    s.load(S1[0])
    s.server.live = {S1[0]: [5, 4, 9]}                                # the trial: rev 9 at hockey-online
    wait(lambda: s.game(S1[0])["score"] == {"home": 5, "away": 4})
    s.server.live = {}                                                # the trial is over, nothing listed
    s.polled()
    fresh(s)                                                          # "Neues Spiel": the slot leaves the board
    if how == "slot":
        ok(s, "/api/cup/reset", {"slot": S1[0]})                      # this game reset
    else:
        ok(s, "/api/cup/reset-all", {"pin": "0000"})                  # "Testlauf zurücksetzen"
    assert S1[0] not in card_of(s.tmp / "data" / "cup-results.json") and s.results.get(S1[0])["remote"] is None
    s.restart()                                                       # also not on the card: a restart brings no rev back
    assert s.app.state.cup_results.get(S1[0])["remote"] is None
    s.server.live = {S1[0]: [1, 0, 1]}                                # the same host and day, counted again from 1
    wait(lambda: s.game(S1[0])["score"] == {"home": 1, "away": 0} and s.game(S1[0])["source"] == "ho")


# ---- what the panel says when nothing is asked (verifier round 1 of #555) -------------------------------------------------------
def test_vr1_1_the_status_says_not_polling_while_it_is_not_wanted(rig):
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.run(0)
    assert rig.phase() == "live"
    seen = rig.changes
    rig.wanted = False                                 # the cup tile off, or no U11 slot and outside the window of the day
    rig.run(1)
    assert rig.phase() == "idle" and rig.changes == seen + 1
    rig.run(60)
    assert rig.changes == seen + 1 and len(rig.polls()) == 1      # one push, not one per pass
    rig.wanted = True
    rig.next_poll()
    assert rig.phase() == "live" and len(rig.polls()) == 2


def test_vr1_1_a_clock_that_never_was_wanted_says_not_polling(rig):
    rig.wanted = False
    rig.run(30)
    assert rig.polls() == [] and rig.phase() == "idle"


def test_vr1_1_a_clock_that_starts_with_the_tile_off_and_a_u11_slot_says_not_polling(live_site):
    s = live_site
    s.load(S1[0])
    s.server.live = {S1[0]: [1, 0, 1]}
    wait(lambda: s.live() == {"phase": "live"})
    s.app.state.cup.store.put(hidden=True)            # POST /api/cup/settings {"hidden": true}
    wait(lambda: s.live() == {"phase": "idle"})
    s.restart()                                        # the clock starts with the tile off and the U11 slot on the board
    assert s.app.state.cup.store.data.get("hidden") is True and s.state()["cup"]["results"] is not None
    before = s.polls()
    wait(lambda: s.live() == {"phase": "idle"})
    time.sleep(1.5)
    assert s.live() == {"phase": "idle"} and s.polls() == before


# ---- a record the client refuses (verifier round 1 of #555) ----------------------------------------------------------------------
def bad_base(r):
    """The stored base is not an allowed origin: the record is one, but no token goes anywhere (device.py, ``credentials``)."""
    r.config.set("ho_device", {**r.config.get("ho_device"), "base": "https://elsewhere.example"})
    assert r.device.record() is not None and r.device.credentials() is None


def test_vr1_2_a_record_the_client_refuses_says_not_enrolled(rig):
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.run(0)
    assert rig.phase() == "live"
    bad_base(rig)
    before = len(rig.polls())
    rig.run(8)
    assert rig.phase() == "not_enrolled" and len(rig.polls()) == before
    rig.run(1200, step=5.0)
    assert rig.phase() == "not_enrolled" and len(rig.polls()) == before


def test_vr1_2_a_clock_that_starts_with_such_a_record_says_not_enrolled(tmp_path):
    r = LiveRig(tmp_path)
    bad_base(r)
    r.run(1)
    assert r.phase() == "not_enrolled" and r.polls() == []


# ---- the clock's floor of pollS (verifier round 1 of #555) ----------------------------------------------------------------------
def test_vr1_4_a_poll_s_below_5_is_read_as_5(real_floor):
    top = json.loads(VECTOR)
    for poll_s, read in ((1, 5), (4, 5), (5, 5), (7, 7), (3600, 3600)):
        assert OfferClient(_Dev(200, {**top, "pollS": poll_s})).cup_live()["poll_s"] == read, poll_s
    with pytest.raises(OfferError):
        OfferClient(_Dev(200, {**top, "pollS": 0})).cup_live()            # 0 is still no answer (9.15.3)


def test_vr1_4_hockey_online_saying_1_s_is_asked_every_5_s(rig, real_floor):
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.server.live_poll_s = 1
    rig.run(60)
    assert rig.gaps() and set(rig.gaps()) == {5.0}


# ---- a load forgets the last rev (9.15.2 as written; #558) -----------------------------------------------------------------------
def test_558_ac2_a_load_forgets_the_last_rev_at_the_score_store(tmp_path):
    rig = StoreRig(tmp_path)
    assert rig.r.remote(G1, {"home": 3, "away": 1}, rev=5, key=KEY) == "applied"
    rig.r.change(G1, "away", 1)                                       # the operator by hand
    assert rig.r.remote(G1, {"home": 3, "away": 1}, rev=5, key=KEY) == "stale"
    rig.r.loaded([G1])                                                # the game is loaded, the same one again
    assert rig.r.get(G1)["remote"] is None and rig.r.get(G1)["score"] == {"home": 3, "away": 2}   # the score stays
    rig.run()                                                         # the worker writes the card
    assert card_of(rig.path)[G1]["remote"] is None
    rig.boot()                                                        # a restart brings no rev back
    assert rig.r.remote(G1, {"home": 3, "away": 1}, rev=5, key=KEY) == "applied"   # not higher, and taken
    assert rig.r.get(G1)["score"] == {"home": 3, "away": 1} and rig.r.get(G1)["source"] == "ho"
    assert rig.r.remote(G1, {"home": 0, "away": 0}, rev=5, key=KEY) == "stale"     # from now on by rev again


def test_558_ac1_loading_the_same_u11_slot_again_takes_the_phone_score_at_the_same_rev(live_site):
    s = live_site
    s.load(S1[0])
    s.server.live = {S1[0]: [3, 1, 5]}
    wait(lambda: s.rows()[0] == (S1[0], 3, 1, "ho"))
    s.tap(S1[0], "away", 1)                                           # by hand: stands while the rev stays 5
    s.polled()
    assert s.rows()[0] == (S1[0], 3, 2, "panel")
    s.restart()                                                       # a restart is no load: the rev stays
    s.polled()
    assert s.rows()[0] == (S1[0], 3, 2, "panel")
    s.load(S1[0])                                                     # the same slot loaded again
    wait(lambda: s.rows()[0] == (S1[0], 3, 1, "ho"))


# ---- verifier round 2 of #555 ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["base", "device"])
def test_vr2_1_a_refused_record_that_changes_is_asked_within_one_pass(rig, how):
    """``not_enrolled`` waits ``OFF_S`` for the record it refused; a record that changed (its base fixed, or a new enrollment) is
    asked at the next pass, as after a 401."""
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.run(0)
    good = dict(rig.config.get("ho_device"))
    bad_base(rig)
    rig.run(8)
    assert rig.phase() == "not_enrolled"
    before = len(rig.polls())
    if how == "base":
        rig.config.set("ho_device", good)                         # the base fixed: the same device, an allowed origin
    else:
        rig.enroll(*rig.server.add_device())                      # enrolled again
    rig.live.step()                                               # one pass
    assert len(rig.polls()) == before + 1 and rig.phase() == "live"


def test_vr2_2_a_429_before_the_first_answer_waits_at_least_5_s(rig, real_floor):
    rig.server.live = {"u11-g1": [1, 0, 1]}
    rig.server.fail_next = (429, {"error": "rate-limited"}, {"Retry-After": "1"})
    rig.next_poll()
    assert rig.phase() == "offline"
    rig.next_poll()
    assert rig.gaps() == [5.0] and rig.phase() == "live"          # Retry-After 1 and no pollS yet: the floor of 5 s


def test_vr2_3_revoked_and_not_enrolled_say_so_also_while_nothing_is_asked(tmp_path):
    for refuse, phase in ((lambda r: r.server.revoke(r.token), "revoked"), (bad_base, "not_enrolled")):
        r = LiveRig(tmp_path / phase)
        r.server.live = {"u11-g1": [1, 0, 1]}
        r.run(0)
        refuse(r)
        r.run(8)
        assert r.phase() == phase
        r.wanted = False                                          # the cup tile off: still the refusal, not "idle"
        r.run(30)
        assert r.phase() == phase, phase


def test_vr2_4_spiel_fortsetzen_keeps_the_last_rev_and_a_load_forgets_it(live_site):
    s = live_site
    s.load(S1[0])
    s.server.live = {S1[0]: [3, 1, 5]}
    wait(lambda: s.rows()[0] == (S1[0], 3, 1, "ho"))
    s.play()
    s.tap(S1[0], "away", 1)                                           # by hand: stands while the rev stays 5
    s.polled()
    assert s.rows()[0] == (S1[0], 3, 2, "panel")
    fresh(s)                                                          # "Neues Spiel"
    assert saved(s)
    ok(s, "/api/game/restore")                                        # "Spiel fortsetzen" is no load: the rev 5 stays
    assert s.state()["cup"]["slot"] == S1[0]
    s.polled()
    assert s.rows()[0] == (S1[0], 3, 2, "panel")
    fresh(s)
    s.load(S1[0])                                                     # a load forgets it
    wait(lambda: s.rows()[0] == (S1[0], 3, 1, "ho"))
