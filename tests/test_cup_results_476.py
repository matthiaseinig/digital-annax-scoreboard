"""The U11 of the Celtics Cup (#476): the scores the operator keeps on the panel, the final result sent once, its correction and the
QR codes on demand, after tk-relay-protocol 9.14 of hockey-online #2187. The lowest seam: CupResults (stadionuhr/horelay/cup_results.py)
with the real OfferClient and HoDevice against the in-process fake of tests/ho_cup_offer_fakes.py; time is the test's.
The parts in the app (the routes, the state, a game that runs, a restart, a power cut) are in tests/test_cup_results_app_476.py."""
import datetime as dt
import json
import logging

import pytest
from ho_cup_offer_fakes import RESULT_LINKS, RESULTS, FakeCupServer
from test_cup_auto_link_394 import BASE, IDS, Clock

from stadionuhr import cup
from stadionuhr.config import Config
from stadionuhr.horelay import offer_client
from stadionuhr.horelay.cup_results import RATE_MAX, CupResults, ResultProblem
from stadionuhr.horelay.device import HoDevice
from stadionuhr.horelay.offer_client import OfferClient, OfferError
from stadionuhr.horelay.service import HttpAnswer
from stadionuhr.wallclock import TZ

G1, FINAL = "u11-g1", "u11-g31"
TEAMS = {"home": "u11-t1", "away": "u11-t2"}


def ms(hhmm: str, day: str = "2026-12-29") -> int:
    return int(dt.datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=TZ).timestamp() * 1000)


class Rig:
    """The module on a card, the fake server, the rink's time at 08:03 (the first slot ends at 08:06)."""

    def __init__(self, tmp_path, at="08:03"):
        self.tmp, self.clock = tmp_path, Clock()
        self.server = FakeCupServer(self.clock, fixtures=IDS)
        self.server.results_on = True
        self.set(at)
        self.device_id, self.token = self.server.add_device()
        self.config = Config(tmp_path / "cfg")
        self.config.set("ho_device", {"device_id": self.device_id, "token": self.token, "venue": ["Eisstadion"], "label": "Uhr",
                                      "base": BASE, "enrolled_at": "2026-12-20T10:00:00+00:00"})
        self.running, self.on_board, self.changes, self.late = set(), [], 0, set()
        self.path = tmp_path / "cup-results.json"
        self.boot()

    def set(self, at):
        self.zero, self.zero_t = ms(at), self.clock.t
        self.server.rink_ms = lambda: self.zero + int((self.clock.t - self.zero_t) * 1000)

    def boot(self):
        """A start of the app on the same card; also what a power cut leaves."""
        self.device = HoDevice(self.config, base=BASE, send=self.server.send)
        self.r = CupResults(self.device, club=cup.CLUB, slug=cup.SLUG, path=self.path, mono=self.clock,
                            wall=lambda: 1_800_000_000 + self.clock(), on_change=self._changed)
        self.r.rules(blocked=lambda gid: gid in self.running, played=lambda: list(self.on_board), links_wanted=lambda: bool(self.on_board),
                     late=lambda gid: gid in self.late)

    def _changed(self):
        self.changes += 1

    def run(self, seconds: float = 0.0, step: float = 0.5):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.r.step()
            self.clock.t += step
        self.r.step()

    def score(self, gid, home, away):
        for side, n in (("home", home), ("away", away)):
            have = self.r.get(gid)["score"][side]
            for _ in range(abs(n - have)):
                self.r.change(gid, side, 1 if n > have else -1)

    def send(self, gid=G1, teams=None, knockout=False, ran=False):
        """``ran``: the game ran on this clock and ended before the operator confirmed (else its planned end had passed)."""
        rec = self.r.get(gid)
        self.r.send(gid, score=rec["score"], shootout=rec["shootout"] if knockout else None, teams=teams or TEAMS, knockout=knockout,
                    ran=ran)

    def final(self, home=3, away=2, gid=G1, **kw):
        self.score(gid, home, away)
        self.send(gid, **kw)
        self.run()

    def posts(self):
        return [json.loads(r["body"]) for r in self.server.requests if r["path"] == RESULTS]

    def gets(self):
        return [r for r in self.server.requests if r["path"] == RESULT_LINKS]

    def problem(self, gid=G1):
        p = self.r.get(gid)["problem"]
        return p and p["code"]


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def refused(code, fn, *a, **kw):
    with pytest.raises(ResultProblem) as e:
        fn(*a, **kw)
    assert e.value.code == code


# ---- the wire form (9.14.1, 9.14.2) --------------------------------------------------------------------------------------------
LINK = {"cup": {"club": "esvt", "slug": "celticscup2026", "fixtureId": "u11-g1"}, "division": "u11", "no": 1, "rink": "1",
        "date": "2026-12-29", "start": "07:50", "end": "08:06", "url": "https://esvt.hockeyonline.club/celticscup2026/ergebnis/u11-g1#0000000000",
        "opensAt": 1798527660000, "closesAt": 1798535160000, "final": False}


class _Dev:
    def __init__(self, status, obj, raw=None):
        self.status, self.raw, self.sent = status, raw if raw is not None else json.dumps(obj).encode(), []

    def credentials(self):
        return BASE, "t" * 43

    def send(self, method, url, body, headers, timeout, limit=4096):
        self.sent.append((method, url, body, headers))
        return HttpAnswer(self.status, {}, self.raw[:limit + 1])


def test_ac4_the_example_of_9_14_1_is_read_and_a_bad_row_is_dropped():
    top = {"v": 1, "on": True, "links": [LINK], "refreshS": 900, "serverNow": 1798527600000}
    dev = _Dev(200, {**top, "later": 1})
    ans = OfferClient(dev).cup_result_links()
    assert dev.sent[0][:3] == ("GET", BASE + RESULT_LINKS, None) and "Origin" not in dev.sent[0][3]
    assert ans == {"on": True, "refresh_s": 900, "server_now": 1798527600000, "links": [
        {"club": "esvt", "slug": "celticscup2026", "fixture_id": "u11-g1", "date": "2026-12-29", "start": "07:50", "end": "08:06",
         "url": LINK["url"], "opens_at": 1798527660000, "closes_at": 1798535160000, "final": False}]}
    for bad in ({"url": "http://x.example/a"}, {"url": "https://x.example/a b"}, {"url": None}, {"final": 1}, {"opensAt": "1"},
                {"start": "7:50"}, {"cup": {**LINK["cup"], "x": "y"}}, {"cup": None}):
        got = OfferClient(_Dev(200, {**top, "links": [{**LINK, **bad}, {**LINK, "more": 1}]})).cup_result_links()
        assert len(got["links"]) == 1, bad
    assert OfferClient(_Dev(200, {**top, "on": False})).cup_result_links()["links"] == []
    assert OfferClient(_Dev(200, {**top, "refreshS": 1})).cup_result_links()["refresh_s"] == 900
    for bad in ([], {**top, "links": {}}, {**top, "on": 1}, {**top, "serverNow": None}, {**top, "v": 2}):
        with pytest.raises(OfferError) as e:
            OfferClient(_Dev(200, bad)).cup_result_links()
        assert e.value.code == "bad_answer"


def test_ac2_a_200_that_does_not_name_the_sent_result_is_never_a_success():
    body = {"v": 1, "cup": LINK["cup"], "teams": TEAMS, "score": {"home": 3, "away": 2}}
    good = {"saved": "new", "result": {"score": {"home": 3, "away": 2}}, "rev": 1, "serverNow": 1}
    assert OfferClient(_Dev(200, good)).post_cup_result(body) == {"saved": "new", "rev": 1}
    for bad in (b"<html>Bitte anmelden</html>", b"", json.dumps({**good, "saved": "maybe"}).encode(), json.dumps({**good, "rev": 0}).encode(),
                json.dumps({**good, "rev": True}).encode(), json.dumps({**good, "result": {"score": {"home": 2, "away": 3}}}).encode(),
                json.dumps({**good, "result": {"score": {"home": 3, "away": 2}, "shootout": {"home": 1, "away": 0}}}).encode(),
                json.dumps({**good, "result": None}).encode(), b"[" * 3000):
        with pytest.raises(OfferError) as e:
            OfferClient(_Dev(200, None, raw=bad)).post_cup_result(body)
        assert e.value.code == "bad_answer", bad


# Every 409 of 9.14.2 with the body hockey-online's worker/src/tk/cupResult.ts (REFUSALS, postResult) sends on feat/qr-server-2187 48c5a695
NOW = 1798529000000
CONFLICTS = [
    ({"error": "has-result", "result": {"score": {"home": 1, "away": 1}}, "serverNow": NOW}, "has_result",
     {"result": {"score": {"home": 1, "away": 1}, "shootout": None}, "gone": False}),
    ({"error": "has-result", "result": {"score": {"home": 2, "away": 2}, "shootout": {"home": 3, "away": 2}}, "serverNow": NOW}, "has_result",
     {"result": {"score": {"home": 2, "away": 2}, "shootout": {"home": 3, "away": 2}}, "gone": False}),
    ({"error": "has-result", "result": None, "serverNow": NOW}, "has_result", {"result": None, "gone": True}),
    ({"error": "has-sheet", "serverNow": NOW}, "has_sheet", {}),
    ({"error": "too-early", "opensAt": NOW + 90_000, "serverNow": NOW}, "too_early", {"opens_at": NOW + 90_000, "opens_in_s": 90.0}),
    ({"error": "too-late", "serverNow": NOW}, "too_late", {}),
    ({"error": "teams-open", "serverNow": NOW}, "teams_open", {}),
    ({"error": "teams-changed", "home": "u11-t2", "away": "u11-t1", "serverNow": NOW}, "teams_changed", {"home": "u11-t2", "away": "u11-t1"}),
    ({"error": "teams-changed", "home": None, "away": "u11-t1", "serverNow": NOW}, "teams_changed", {"home": None, "away": "u11-t1"}),
    ({"error": "unknown-fixture"}, "unknown_fixture", {}),
    ({"error": "division-excluded"}, "division_excluded", {}),
]


@pytest.mark.parametrize("answer,code,data", CONFLICTS, ids=[f"{a['error']}-{i}" for i, (a, _, _) in enumerate(CONFLICTS)])
def test_ac2_ac3_ac5_every_409_of_9_14_2_is_read_with_what_helps_the_clock(answer, code, data):
    body = {"v": 1, "cup": LINK["cup"], "teams": TEAMS, "score": {"home": 3, "away": 2}}
    with pytest.raises(OfferError) as e:
        OfferClient(_Dev(409, answer)).post_cup_result(body)
    assert (e.value.code, e.value.status, e.value.data) == (code, 409, data)


@pytest.mark.parametrize("error,code", [("has-sheet", "has_sheet"), ("too-late", "too_late"), ("teams-open", "teams_open"),
                                        ("unknown-fixture", "unknown_fixture"), ("division-excluded", "division_excluded")])
def test_ac5_a_409_that_settles_it_is_said_once_and_never_sent_again_by_itself(rig, error, code):
    rig.server.fail_next = (409, {"error": error, "serverNow": rig.server.rink_ms()}, {})
    rig.final(3, 2)
    rec = rig.r.get(G1)
    assert rig.problem() == code and rec["pending"] is None and rec["sent"] is None and rig.r.phase(G1) == "open"
    rig.run(1200, step=5)
    assert len(rig.posts()) == 1 and rig.r.get(G1)["score"] == {"home": 3, "away": 2} and rig.server.rows == {}


def test_ac5_a_409_after_a_try_without_answer_settles_it_too(rig):
    """The first try may have been stored (no answer); a 409 that says what is stored then ends it: nothing more goes out."""
    rig.server.fail_next = (503, {"error": "unavailable"}, {})
    rig.final(3, 2)
    assert rig.r.get(G1)["pending"]["maybe"] is True
    rig.server.fail_next = (409, {"error": "too-late", "serverNow": rig.server.rink_ms()}, {})
    rig.run(2)
    assert rig.problem() == "too_late" and rig.r.get(G1)["pending"] is None
    rig.run(1200, step=5)
    assert len(rig.posts()) == 2


def test_ac5_retries_after_an_unclear_answer_end_at_closes_at_of_the_links(rig):
    """No answer, then a 404 (another Worker): it may have been stored, so it is asked again every 600 s, but only until the game's
    closesAt of 9.14.1 (10:06 here); then "not sent, enter it at the console" and nothing more."""
    rig.on_board = [G1]
    rig.run()                                                # the slot is on the board: its codes are read, with closesAt
    rig.on_board = []
    rig.server.fail_next = (503, {"error": "unavailable"}, {})
    rig.final(3, 2, ran=True)
    rig.server.results_on = False
    rig.run((ms("10:05") - rig.server.rink_ms()) / 1000, step=30)
    tried = len(rig.posts())
    assert rig.r.get(G1)["pending"] is not None and 10 <= tried <= 16          # every 600 s for two hours
    rig.run(15 * 60, step=30)                                # 10:20, past closesAt
    rec = rig.r.get(G1)
    assert rec["pending"] is None and rig.problem() == "gave_up" and rig.r.phase(G1) == "open"
    n = len(rig.posts())
    assert n <= tried + 1                                    # a try due between 10:05 and 10:06 at most
    rig.run(3 * 3600, step=60)
    assert len(rig.posts()) == n and rec["score"] == {"home": 3, "away": 2}


def test_ac5_retries_end_120_minutes_after_the_planned_end_without_the_links(rig):
    rig.server.reachable = False                             # no network: no links, the result waits with the backoff
    rig.final(3, 2, ran=True)
    rig.run(600, step=5)
    assert rig.r.get(G1)["pending"] is not None
    rig.late.add(G1)                                         # 120 minutes after the planned end by the plan and the clock's time
    rig.run(60, step=5)
    assert rig.r.get(G1)["pending"] is None and rig.problem() == "gave_up"
    n = len(rig.server.requests)
    rig.server.reachable = True
    rig.run(1800, step=30)
    assert [r for r in rig.server.requests[n:] if r["path"] == RESULTS] == []


def test_the_fake_takes_only_the_keys_of_the_contract(rig):
    head = {"Authorization": f"Bearer {rig.token}"}
    body = {"v": 1, "cup": LINK["cup"], "teams": TEAMS, "score": {"home": 3, "away": 2}}

    def post(b):
        a = rig.server.send("POST", BASE + RESULTS, json.dumps(b).encode(), head, 1)
        rig.clock.t += 10
        return a.status, json.loads(a.body).get("error")
    for bad in ({**body, "x": 1}, {**body, "score": {"home": 100, "away": 2}}, {**body, "score": {"home": True, "away": 2}},
                {**body, "shootout": {"home": 1, "away": 0}}, {**body, "replaces": 0}, {**body, "teams": {"home": "u11-t1"}},
                {k: v for k, v in body.items() if k != "teams"}):
        assert post(bad) == (400, "schema"), bad
    assert post({**body, "cup": {**LINK["cup"], "fixtureId": "u13-g1"}}) == (409, "division-excluded")
    assert post({**body, "cup": {**LINK["cup"], "fixtureId": "u11-g99"}}) == (409, "unknown-fixture")
    assert rig.server.rows == {} and post(body) == (200, None)


# ---- AC1: the score on the panel, nothing sent, kept on the card ----------------------------------------------------------------
def test_ac1_the_score_is_counted_per_game_and_nothing_is_sent(rig):
    rig.on_board = ["u11-g1", "u11-g2", "u11-g3"]
    rig.run(1)
    asked = len(rig.server.requests)
    rig.score(G1, 3, 2), rig.score("u11-g2", 0, 1), rig.score("u11-g3", 1, 0)
    rig.r.change("u11-g3", "home", -1)
    rig.r.change("u11-g3", "home", -1)                       # never below 0
    rig.run(300, step=5)
    assert [rig.r.get(g)["score"] for g in rig.on_board] == [{"home": 3, "away": 2}, {"home": 0, "away": 1}, {"home": 0, "away": 0}]
    assert rig.posts() == [] and len(rig.server.requests) == asked


def test_ac1_the_score_survives_a_power_cut_after_every_tap(rig):
    for n in range(1, 4):
        rig.r.change(G1, "home", 1)
        rig.boot()                                           # nothing was saved at an orderly end
        assert rig.r.get(G1)["score"] == {"home": n, "away": 0}
    assert not list(rig.tmp.glob("*.tmp"))


def test_ac1_a_game_that_was_played_is_known_after_a_restart_also_at_nil_nil(rig):
    rig.on_board = [G1]
    rig.run()
    rig.on_board = []
    rig.boot()
    assert rig.r.get(G1)["played"] is True and rig.r.get("u11-g4")["played"] is False


def test_ac1_a_damaged_card_loses_only_the_damaged_game(rig):
    rig.score(G1, 3, 2), rig.score("u11-g2", 1, 1)
    d = json.loads(rig.path.read_text())
    d["games"]["u11-g2"]["score"] = {"home": "x", "away": 1}
    d["games"]["../x"] = d["games"][G1]
    rig.path.write_text(json.dumps(d))
    rig.boot()
    assert rig.r.get(G1)["score"] == {"home": 3, "away": 2} and set(rig.r.all()) == {G1}
    for junk in ("", "[]", '{"games": []}', "\x00\x00"):
        rig.path.write_text(junk)
        rig.boot()
        assert rig.r.all() == {}
        rig.r.change(G1, "home", 1)                          # and it goes on


def test_ac1_a_card_that_refuses_keeps_the_score_and_says_so(rig, monkeypatch):
    from stadionuhr.horelay import cup_results
    real = cup_results.atomic_write_bytes
    monkeypatch.setattr(cup_results, "atomic_write_bytes", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "full")))
    rig.r.change(G1, "home", 1)
    assert rig.r.get(G1)["score"]["home"] == 1 and rig.r.card_error is True
    monkeypatch.setattr(cup_results, "atomic_write_bytes", real)
    rig.r.change(G1, "home", 1)
    assert rig.r.card_error is False


# ---- AC2: the final result, once --------------------------------------------------------------------------------------------------
def test_ac2_the_result_goes_out_once_as_the_contract_says(rig):
    rig.final(3, 2)
    assert rig.posts() == [{"v": 1, "cup": {"club": "esvt", "slug": "celticscup2026", "fixtureId": G1}, "teams": TEAMS,
                            "score": {"home": 3, "away": 2}}]
    rec = rig.r.get(G1)
    assert (rec["sent"]["rev"], rec["sent"]["score"], rec["pending"], rec["problem"]) == (1, {"home": 3, "away": 2}, None, None)
    rig.run(120)
    refused("already", rig.send)
    rig.boot()
    rig.run(60)
    assert len(rig.posts()) == 1 and rig.r.get(G1)["sent"]["rev"] == 1 and rig.r.phase(G1) == "sent"


def test_ac2_nothing_goes_out_while_the_game_runs_also_not_a_send_that_waits(rig):
    rig.score(G1, 1, 0)
    rig.running = {G1}
    refused("playing", rig.send)
    rig.running = set()
    rig.server.reachable = False
    rig.send()
    rig.run(5)
    rig.running, rig.server.reachable = {G1}, True           # "Spielende" was taken back: the game goes on
    rig.run(60)
    assert rig.posts() == [] and rig.r.wait(G1)["code"] == "playing"
    rig.running = set()
    rig.run(5)
    assert len(rig.posts()) == 1


def test_ac2_what_was_confirmed_is_what_goes_out(rig):
    rig.score(G1, 3, 2)
    rig.r.change(G1, "away", 1)                              # another device counted a goal meanwhile
    refused("changed", rig.r.send, G1, score={"home": 3, "away": 2}, shootout=None, teams=TEAMS, knockout=False)
    assert rig.r.get(G1)["pending"] is None


def test_ac2_a_lost_answer_sends_the_same_body_again_and_learns_same(rig):
    rig.server.lose_next = True
    rig.final(3, 2)
    rec = rig.r.get(G1)
    assert rec["sent"] is None and rec["pending"]["maybe"] is True and rig.r.phase(G1) == "sending"
    assert rig.r.wait(G1)["code"] == "no_answer"
    refused("busy", rig.r.change, G1, "home", 1)             # the body stays what it was until its fate is known
    refused("busy", rig.r.cancel, G1)
    rig.run(3)
    assert len(rig.posts()) == 2 and rig.posts()[0] == rig.posts()[1]
    assert rig.r.get(G1)["sent"]["rev"] == 1 and len(rig.server.taken) == 1


def test_ac2_a_power_cut_while_the_result_is_on_its_way(rig):
    """The power goes after the server took it and before the answer: the card says "maybe" already, the same body goes out again."""
    rig.score(G1, 3, 2)
    rig.send()
    seen = {}
    inner = rig.server.send

    def cut(*a, **k):
        seen["card"] = json.loads(rig.path.read_text())["games"][G1]["pending"]
        inner(*a, **k)
        raise SystemExit                                      # nothing after this line runs any more
    rig.device.send = cut
    with pytest.raises(SystemExit):
        rig.r.step()
    assert seen["card"]["maybe"] is True and rig.server.rows[G1]["rev"] == 1
    rig.boot()
    refused("busy", rig.r.change, G1, "home", 1)
    rig.run(1)
    assert rig.posts()[0] == rig.posts()[1] and rig.r.get(G1)["sent"]["rev"] == 1 and len(rig.server.taken) == 1


def test_ac5_without_a_network_it_waits_with_the_backoff_and_can_be_taken_back(rig):
    rig.server.reachable = False
    tries = []
    inner = rig.device.send
    rig.device.send = lambda *a, **k: (tries.append(rig.clock.t), inner(*a, **k))[1]
    rig.final(3, 2)
    rig.run(110, step=0.5)
    gaps = [b - a for a, b in zip(tries, tries[1:])]
    assert gaps[:5] == [1, 2, 5, 10, 30] and all(g == 30 for g in gaps[5:])
    assert rig.r.wait(G1)["code"] == "offline" and rig.r.get(G1)["sent"] is None and rig.r.get(G1)["pending"]["maybe"] is False
    rig.r.cancel(G1)                                         # it surely never left: the operator may correct it first
    rig.r.change(G1, "home", 1)
    rig.server.reachable = True
    rig.run(60)
    assert rig.posts() == [] and rig.r.phase(G1) == "open"
    rig.send()
    rig.run()
    assert rig.server.rows[G1]["score"] == {"home": 4, "away": 2}


def test_ac5_503_and_a_portal_page_are_tried_again_and_429_waits_as_long_as_it_says(rig):
    rig.server.fail_next = (503, {"error": "unavailable"}, {})
    rig.final(3, 2)
    assert rig.r.wait(G1)["code"] == "unavailable" and rig.r.get(G1)["sent"] is None and rig.r.get(G1)["pending"]["maybe"] is True
    rig.server.fail_next = (200, {"welcome": "to the hotel"}, {})
    rig.run(1)
    assert rig.r.wait(G1)["code"] == "bad_answer" and rig.r.get(G1)["sent"] is None
    rig.server.fail_next = (429, {"error": "rate-limited"}, {"Retry-After": "40"})
    rig.run(2)
    n = len(rig.posts())
    assert rig.r.wait(G1)["code"] == "rate_limited"
    rig.run(38)
    assert len(rig.posts()) == n
    rig.run(4)
    assert rig.r.get(G1)["sent"]["rev"] == 1 and all(b == rig.posts()[0] for b in rig.posts())


def test_ac5_an_older_hockeyonline_says_not_sent_and_is_not_asked_again(rig):
    rig.server.results_on = False
    rig.final(3, 2)
    assert rig.problem() == "old_server" and rig.r.get(G1)["pending"] is None and rig.r.phase(G1) == "open"
    rig.run(1200, step=5)
    assert len(rig.posts()) == 1 and rig.r.get(G1)["score"] == {"home": 3, "away": 2}
    rig.server.results_on = True
    rig.send()                                               # the operator sends it once HockeyOnline can take it
    rig.run()
    assert rig.r.phase(G1) == "sent"


@pytest.mark.parametrize("case,code", [("not_enrolled", "not_enrolled"), ("revoked", "device_revoked"), ("rink", "not_at_venue"),
                                       ("off", "offers_off"), ("sheet", "has_sheet"), ("late", "too_late"), ("schema", "refused")])
def test_ac5_every_refusal_is_said_and_nothing_is_claimed(rig, case, code):
    if case == "not_enrolled":
        rig.config.delete("ho_device")
    elif case == "revoked":
        rig.server.revoke(rig.token)
    elif case == "rink":
        next(iter(rig.server.devices.values()))["venue"] = "Eisstadion Nordstadt"
    elif case == "off":
        rig.server.offers_on = False
    elif case == "sheet":
        rig.server.sheets.add(G1)
    elif case == "late":
        rig.set("10:07")
    elif case == "schema":
        rig.server.fail_next = (400, {"error": "schema"}, {})
    if case == "not_enrolled":
        rig.score(G1, 3, 2)
        refused(code, rig.send)
    else:
        rig.final(3, 2)
        assert rig.problem() == code
    rig.run(120, step=1)
    rec = rig.r.get(G1)
    assert rec["sent"] is None and rec["pending"] is None and rig.r.phase(G1) == "open" and rig.server.rows == {}
    assert rec["score"] == {"home": 3, "away": 2} and len(rig.posts()) <= 1


def test_ac2_too_early_keeps_the_result_and_sends_it_when_the_window_opens(rig):
    rig.set("07:58")                                         # the slot ran here and ended early; HockeyOnline takes results from 08:01
    rig.final(3, 2, ran=True)
    w = rig.r.wait(G1)
    assert w["code"] == "too_early" and w["opens_at"] == ms("08:01") and rig.r.get(G1)["pending"]["maybe"] is False
    rig.run(178, step=1)
    assert len(rig.posts()) == 1
    rig.run(5, step=1)
    assert len(rig.posts()) == 2 and rig.r.phase(G1) == "sent"


def test_ac2_too_early_waits_only_for_a_game_that_ran_on_this_clock(rig):
    """Confirmed because its planned end had passed, but HockeyOnline's plan is later (a delay): refused, nothing kept to go later."""
    rig.set("07:58")
    rig.final(3, 2)
    rec = rig.r.get(G1)
    assert rig.problem() == "too_early" and rec["pending"] is None and rig.r.phase(G1) == "open"
    rig.run(600, step=1)
    assert len(rig.posts()) == 1 and rig.server.rows == {}


def test_ac2_far_too_early_is_a_refusal_and_never_sends_itself_hours_later(rig):
    rig.final(1, 0, gid="u11-g10", teams={"home": "u11-t1", "away": "u11-t4"})      # planned end 09:24
    assert rig.problem("u11-g10") == "too_early" and rig.r.get("u11-g10")["problem"]["opens_at"] == ms("09:19")
    rig.run(2 * 3600, step=30)
    assert len(rig.posts()) == 1 and rig.r.get("u11-g10")["pending"] is None


def test_ac2_a_restart_while_it_waits_for_the_window_asks_once_and_goes_on_waiting(rig):
    rig.set("07:58")
    rig.final(3, 2, ran=True)
    rig.boot()
    rig.run(170, step=1)
    assert len(rig.posts()) == 2 and rig.r.wait(G1)["code"] == "too_early"
    rig.run(15, step=1)
    assert rig.r.phase(G1) == "sent"


def test_ac2_a_level_placement_game_needs_its_shootout_and_only_that_one_has_it(rig):
    for n in range(1, 29):                                   # every group game: t1 wins all, a clear table
        g = rig.server.schedule[f"u11-g{n}"]
        h, a = int(g["home"]["team"][-1]), int(g["away"]["team"][-1])
        rig.server.console_result(g["id"], 10 - h, 10 - a)
    rig.set("12:52")
    teams = {"home": "u11-t1", "away": "u11-t2"}
    rig.score(FINAL, 2, 2)
    refused("no_winner", rig.send, FINAL, teams=teams, knockout=True)
    rig.r.change(FINAL, "home", 1, shootout=True)
    rig.r.change(FINAL, "away", 1, shootout=True)
    refused("no_winner", rig.send, FINAL, teams=teams, knockout=True)
    rig.r.change(FINAL, "home", 1, shootout=True)
    rig.send(FINAL, teams=teams, knockout=True)
    rig.run()
    assert rig.posts()[-1]["shootout"] == {"home": 2, "away": 1} and rig.r.phase(FINAL) == "sent"
    rig.r.change(FINAL, "home", 1)                           # 3:2 after all: the correction has no shootout
    rig.r.send(FINAL, score={"home": 3, "away": 2}, shootout=None, teams=teams, knockout=True)
    rig.run()
    assert "shootout" not in rig.posts()[-1] and rig.posts()[-1]["replaces"] == 1 and rig.r.get(FINAL)["sent"]["rev"] == 2


def test_ac2_open_and_changed_teams_are_said_and_asked_about_again(rig):
    rig.set("12:20")
    rig.final(1, 0, gid="u11-g29", teams={"home": "u11-t5", "away": "u11-t6"}, knockout=True)
    assert rig.problem("u11-g29") == "teams_open"
    rig.server.teams_now["u11-g29"] = ("u11-t6", "u11-t5")
    rig.send("u11-g29", teams={"home": "u11-t5", "away": "u11-t6"}, knockout=True)
    rig.run()
    rec = rig.r.get("u11-g29")
    assert rec["problem"]["code"] == "teams_changed" and rec["teams"] == {"home": "u11-t6", "away": "u11-t5"} and rec["pending"] is None
    rig.run(60)
    assert len(rig.posts()) == 2 and rig.server.rows == {}   # never by itself with other teams
    rig.send("u11-g29", teams={"home": "u11-t6", "away": "u11-t5"}, knockout=True)
    rig.run()
    assert rig.r.phase("u11-g29") == "sent"


# ---- AC3: the correction ----------------------------------------------------------------------------------------------------------
def test_ac3_a_result_of_this_clock_is_corrected_with_the_rev_of_its_last_answer(rig):
    rig.final(3, 2)
    rig.r.change(G1, "home", 1)
    assert rig.r.phase(G1) == "changed"
    rig.boot()                                               # also after a restart
    rig.send()
    rig.run()
    rig.r.change(G1, "away", -1)
    rig.send()
    rig.run()
    assert [b.get("replaces") for b in rig.posts()] == [None, 1, 2] and rig.r.get(G1)["sent"]["rev"] == 3
    assert rig.server.rows[G1]["score"] == {"home": 4, "away": 1}


def test_ac3_a_correction_whose_answer_was_lost_goes_again_with_the_same_body(rig):
    rig.final(3, 2)
    rig.r.change(G1, "home", 1)
    rig.server.lose_next = True
    rig.send()
    rig.run()
    assert rig.r.phase(G1) == "sending" and rig.r.get(G1)["sent"]["rev"] == 1
    rig.run(3)
    assert rig.posts()[1] == rig.posts()[2] and rig.posts()[1]["replaces"] == 1 and rig.r.get(G1)["sent"]["rev"] == 2
    assert len(rig.server.taken) == 2


@pytest.mark.parametrize("who", ["console_result", "qr_result"])
def test_ac3_a_result_of_somebody_else_is_shown_and_never_replaced(rig, who):
    getattr(rig.server, who)(G1, 5, 5)
    rig.final(3, 2)
    rec = rig.r.get(G1)
    assert rig.r.phase(G1) == "other" and rec["other"]["result"] == {"score": {"home": 5, "away": 5}, "shootout": None}
    assert rec["pending"] is None and rec["sent"] is None
    refused("has_result", rig.send)
    refused("has_result", rig.r.change, G1, "home", 1)
    rig.boot()
    rig.run(120)
    assert rig.r.phase(G1) == "other" and len(rig.posts()) == 1 and rig.server.rows[G1]["score"] == {"home": 5, "away": 5}


def test_ac3_a_result_the_console_corrected_is_not_corrected_back(rig):
    rig.final(3, 2)
    rig.server.console_result(G1, 3, 3)
    rig.r.change(G1, "home", 1)
    rig.send()
    rig.run()
    assert rig.r.phase(G1) == "other" and rig.r.get(G1)["other"]["result"]["score"] == {"home": 3, "away": 3}
    assert rig.server.rows[G1]["score"] == {"home": 3, "away": 3} and rig.r.get(G1)["sent"] is None


def test_ac3_a_result_the_console_took_back_is_sent_anew_after_a_new_confirmation(rig):
    rig.final(3, 2)
    rig.server.console_plans(G1)
    rig.r.change(G1, "home", 1)
    rig.send()
    rig.run(60)
    assert rig.problem() == "gone" and rig.r.phase(G1) == "open" and rig.server.rows[G1]["score"] is None
    rig.send()
    rig.run()
    assert "replaces" not in rig.posts()[-1] and rig.r.phase(G1) == "sent" and rig.r.get(G1)["sent"]["rev"] == 3


def test_ac3_the_teams_of_a_correction_are_those_of_the_stored_result(rig):
    rig.final(3, 2)
    rig.r.change(G1, "home", 1)
    rig.server.teams_now[G1] = ("u11-t8", "u11-t7")
    refused("changed", rig.send, teams={"home": "u11-t8", "away": "u11-t7"})
    rig.send()
    rig.run()
    assert rig.posts()[-1]["teams"] == TEAMS and rig.r.phase(G1) == "sent"


# ---- AC4: the codes on demand -------------------------------------------------------------------------------------------------------
def test_ac4_the_code_of_every_game_of_the_day_is_there_on_demand(rig):
    """32 games are far more than the 4 KB of every other answer: the last game's code must be there too."""
    raw = rig.server.send("GET", BASE + RESULT_LINKS, None, {"Authorization": f"Bearer {rig.token}"}, 1, limit=10**6)
    assert len(raw.body) > 2 * offer_client.ANSWER_MAX and len(json.loads(raw.body)["links"]) == 32
    for gid in (G1, "u11-g32"):
        c = rig.r.code(gid)
        assert c["url"] == rig.server.code_url(gid) and c["stale"] is False
    assert (rig.r.code(G1)["start"], rig.r.code(G1)["end"], rig.r.code(G1)["window"], rig.r.code("u11-g32")["window"]) == ("07:50", "08:06", "open", "early")
    assert len(rig.gets()) == 2                               # one by hand above, one for all of these


def test_ac4_the_list_is_read_at_a_load_and_after_refresh_s_only_while_a_slot_is_on_the_board(rig):
    rig.run(1200, step=5)
    assert rig.gets() == []
    rig.on_board = [G1]
    rig.r.opened()
    rig.run(890, step=5)
    assert len(rig.gets()) == 1
    rig.run(15, step=5)
    assert len(rig.gets()) == 2
    rig.r.opened()                                            # the next slot
    rig.run()
    assert len(rig.gets()) == 3


def test_ac4_a_moved_plan_and_a_rotated_code_are_shown_as_they_are_now(rig):
    old = rig.r.code(G1)
    rig.server.rotate()
    rig.server.delay_min = 10
    rig.clock.t += 61
    new = rig.r.code(G1)
    assert new["url"] == rig.server.code_url(G1) != old["url"] and (new["start"], new["end"], new["window"]) == ("08:00", "08:16", "early")


def test_ac4_without_a_network_the_code_read_last_is_shown_and_marked(rig):
    refused_offline = rig.r
    rig.server.reachable = False
    refused("offline", refused_offline.code, G1)
    rig.server.reachable = True
    rig.clock.t += 61
    url = rig.r.code(G1)["url"]
    rig.server.reachable = False
    rig.clock.t += 600
    c = rig.r.code(G1)
    assert c["url"] == url and c["stale"] is True
    rig.clock.t += 7200
    refused("offline", rig.r.code, G1)


@pytest.mark.parametrize("case,code", [("off", "codes_off"), ("rink", "codes_off"), ("old", "old_server"), ("secret", "unavailable"),
                                       ("day", "no_code"), ("revoked", "device_revoked"), ("none", "not_enrolled"), ("u13", "no_code")])
def test_ac4_no_code_is_said_in_a_word(rig, case, code):
    if case == "off":
        assert rig.r.code(G1)["url"]
        rig.clock.t += 61
        rig.server.codes_on = False                           # an older url is refused: it is not shown any more
    elif case == "rink":
        next(iter(rig.server.devices.values()))["venue"] = "Eisstadion Nordstadt"
    elif case == "old":
        rig.server.results_on = False
    elif case == "secret":
        rig.server.no_secret = True
    elif case == "day":
        rig.zero = ms("08:03", "2026-12-28")
    elif case == "revoked":
        rig.server.revoke(rig.token)
    elif case == "none":
        rig.config.delete("ho_device")
    refused(code, rig.r.code, "u13-g1" if case == "u13" else G1)
    n = len(rig.gets())
    refused(code, rig.r.code, "u13-g1" if case == "u13" else G1)
    if case == "old":
        assert len(rig.gets()) == n                           # asked again after 600 s
        rig.server.results_on = True
        rig.clock.t += 601
        assert rig.r.code(G1)["url"]


def test_ac4_the_code_shows_whether_the_game_has_a_result(rig):
    rig.server.qr_result(G1, 1, 0)
    assert rig.r.code(G1)["final"] is True and rig.r.code("u11-g2")["final"] is False


def test_ac4_no_address_and_no_token_in_a_log_or_on_the_card(rig, caplog):
    caplog.set_level(logging.DEBUG)
    rig.on_board = [G1]
    rig.r.opened()
    rig.run(2)
    rig.r.code(G1)
    rig.final(3, 2)
    for bad in ({"v": 1, "on": True, "links": [{**LINK, "url": "http://secret.example/#K0DE"}], "refreshS": 900, "serverNow": 1}, {"links": "#K0DE"}):
        rig.server.links_body = bad
        rig.r.opened()
        rig.run()
    rig.server.fail_next = (409, {"error": "x#K0DE"}, {})
    rig.r.change(G1, "home", 1)
    rig.send()
    rig.run(120)
    code = rig.server.code_url(G1).split("#")[1]
    text = caplog.text + "".join(p.read_text() for p in rig.tmp.glob("cup-results*"))
    assert code not in text and "ergebnis/" not in text and "secret.example" not in text and rig.token not in text and rig.device_id not in text


# ---- the budget of requests ----------------------------------------------------------------------------------------------------------
def test_three_results_at_once_stay_inside_the_servers_limit(rig):
    for gid, home, away in (("u11-g1", "u11-t1", "u11-t2"), ("u11-g2", "u11-t3", "u11-t7"), ("u11-g3", "u11-t4", "u11-t8")):
        rig.score(gid, 1, 0)
        rig.send(gid, teams={"home": home, "away": away})
    rig.server.fail_next = (503, {"error": "unavailable"}, {})
    rig.run(1)
    assert [rig.r.phase(g) for g in ("u11-g1", "u11-g2", "u11-g3")] == ["sent"] * 3
    rig.server.results_on, rig.server.offers_on = True, True
    for _ in range(40):
        rig.server.fail_next = (503, {"error": "unavailable"}, {})
        rig.score(G1, 2, 0) if rig.r.phase(G1) == "sent" else None
        if rig.r.phase(G1) == "changed":
            rig.send()
        rig.run(1)
    assert rig.server.window_max() <= RATE_MAX
