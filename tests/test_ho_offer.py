"""The StadionUhr offers itself to the matched hockey-online game (issue #196, tk-relay-protocol section 9): every trigger,
every decision kind, poll and collect once, lost answers, refusals, withdraw on a new game, a declined uuid is not offered
again, the relay handover equal to pair(code), roles. hockey-online is a local fake that follows its worker
(tests/ho_offer_fakes.py), the relay a local fake too (tests/ho_relay_fakes.py)."""
import io
import json
import logging
import threading
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from ho_offer_fakes import FakeOffers
from ho_relay_fakes import FakeRelay, wait_for

from stadionuhr.auth import OP_COOKIE
from stadionuhr.engine import Engine
from stadionuhr.ho import venue as hovenue
from stadionuhr.horelay import protocol as p
from stadionuhr.horelay.offer import local_team
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.wallclock import WallClock
from tests.ho_fakes import GAME_UUID, FakeHo, report, schedule_game, schedule_rows, team_ref

U1 = GAME_UUID
U2 = "1f8fad5b-d9cb-469f-a165-70867728950e"
U3 = "2f8fad5b-d9cb-469f-a165-70867728950e"
OTHER = ("192.168.9.9", 5000)
PHONE = ("192.168.1.60", 4000)
MIN = 60_000


def now_ms() -> int:
    return int(time.time() * 1000)


def row(uuid=U1, *, minutes=10, state="scheduled", home=("EV Nordstadt", 11), away=("EC Südhafen", 12),
        venue="Eisstadion Türkheim", time_="19:30"):
    g = schedule_game(uuid, time=time_, state=state)
    g.update(venue=venue, date=hovenue.today_berlin(), startUtc=now_ms() + minutes * MIN,
             home=team_ref(home[1], home[0], "HOM"), away=team_ref(away[1], away[0], "AWY"))
    return g


class Rig:
    def __init__(self, tmp_path):
        self.tmp_path = tmp_path
        self.relay, self.ho = FakeRelay(), FakeHo()
        self.offers = FakeOffers(self.relay)
        self.sync = {"ok": True}
        self.clients = []
        self._start()
        self.device_id, self.token = self.offers.add_device()
        self.enroll()
        self.config.set("ho_venue", {"venue": "Türkheim", "leagues": [{"id": 5, "label": "Bayernliga"}]})
        self.teams("EV Nordstadt", "11", "EC Südhafen", "12")
        self.ho.games[U1] = report(date=hovenue.today_berlin())
        self.game(U1)

    def _start(self):
        self.engine = engine = Engine(MockTransport(), Scoreboard(), auto_send=False,
                                      wallclock=WallClock(synced=lambda: self.sync["ok"], ttl=0.0))
        self.app = create_app(
            engine, "captures", data_dir=self.tmp_path, trusted_hosts={"testclient"}, ho_http=self.ho,
            ho_device_kw={"base": self.offers.base},
            ho_relay_kw={"base": self.offers.base, "ws_base": self.relay.ws_base, "sample_s": 0.02,
                         "ping_first_s": 0.05, "backoff": (0.05, 0.1)},
            ho_offer_kw={"poll_s": 0.03, "tick_s": 0})          # the 10 s discovery (#322) only where a test ticks
        self.c = self.client()
        self.config = self.app.state.config

    def restart(self):
        """The process ends (the app shuts down) and a new one starts on the same data directory, same fakes."""
        for c in reversed(self.clients):
            c.__exit__(None, None, None)
        self.clients = []
        self._start()

    def client(self, host="testclient"):
        c = TestClient(self.app, client=(host, 5000) if isinstance(host, str) else host)
        c.__enter__()
        self.clients.append(c)
        return c

    def enroll(self):
        self.config.set("ho_device", {"device_id": self.device_id, "token": self.token, "venue": ["Eisstadion Türkheim"],
                                      "label": "Türkheim Hauptuhr", "base": self.offers.base,
                                      "enrolled_at": "2026-12-05T10:00:00+00:00"})

    def teams(self, home, hid, guest, gid):
        for side, name, tid in (("home", home, hid), ("guest", guest, gid)):
            assert self.c.post(f"/api/team/{side}", json={"name": name, "ho_team_id": tid}).status_code == 200

    def game(self, *uuids, **kw):
        """Today's games of the watched league (the schedule) and the verification of the fake worker."""
        rows = [row(u, **kw) for u in uuids]
        self.ho.schedules[5] = schedule_rows(*rows)
        for r in rows:
            self.offers.add_game(r["id"], start_ms=r["startUtc"], state=r["state"])
        return rows

    def check(self, trigger="pregame", client=None, **kw):
        r = (client or self.c).post("/api/ho/offer/check", json={"trigger": trigger, **kw})
        assert r.status_code == 200, r.text
        return r.json()

    def status(self):
        return self.c.get("/api/ho/offer").json()

    def phase(self):
        return self.status()["phase"]

    def wait_phase(self, want, timeout=6.0):
        wait_for(lambda: self.phase() == want, timeout=timeout, what=f"phase {want} (is {self.phase()})")

    def link(self):
        return self.app.state.ho_relay.link()

    def pair_by_code(self):
        """The code path: the relay redeems at the fake relay's own base (the offers fake serves no redeem)."""
        self.app.state.ho_relay.base = self.relay.base
        return self.c.post("/api/ho/relay/pair", json={"code": self.relay.create_link()[1]})

    def close(self):
        for c in reversed(self.clients):
            c.__exit__(None, None, None)
        self.relay.close()
        self.offers.close()


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    r.close()


def gets(rig):
    return [q for q in rig.offers.requests if q["method"] == "GET"]


def two_games(rig):
    """U1 (EV Nordstadt - EC Südhafen) and U2 (EV Andere - EC Dritte) today at the venue."""
    rig.ho.games[U2] = report(date=hovenue.today_berlin())
    rig.ho.schedules[5] = schedule_rows(row(U1), row(U2, home=("EV Andere", 21), away=("EC Dritte", 22)))
    rig.offers.add_game(U1, start_ms=now_ms() + 10 * MIN)
    rig.offers.add_game(U2, start_ms=now_ms() + 20 * MIN)


def linked(rig):
    """U1 offered, accepted, collected and online at the relay: the link id."""
    assert rig.check()["phase"] == "offered" and rig.offers.last()["uuid"] == U1
    link_id = rig.offers.accept()
    rig.wait_phase("linked")
    wait_for(lambda: rig.relay.rooms[link_id].connects >= 1, what="the relay socket")
    wait_for(lambda: rig.app.state.ho_relay.status()["state"] == "online", what="the relay welcome")
    return link_id


def offer_ids(rig, method):
    return [q["path"].rsplit("/", 1)[1] for q in rig.offers.requests if q["method"] == method and q["path"].count("/") == 5]


# ---- triggers and the auto offer -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("trigger", ["pregame", "mode", "eisplan"])
def test_every_trigger_offers_one_strong_match(rig, trigger):
    st = rig.check(trigger)
    assert st["phase"] == "offered" and st["decision"] is None and st["candidates"] == []
    assert st["offer"]["home"] == "EV Nordstadt" and st["offer"]["guest"] == "EC Südhafen" and st["offer"]["via"] == "auto"
    assert st["offer"]["time"] == "19:30" and st["offer"]["accepted"] is False
    (post,) = rig.offers.posts()
    assert json.loads(post["body"]) == {"v": 1, "gameUuid": U1}
    assert post["headers"]["Authorization"] == f"Bearer {rig.token}" and "Origin" not in post["headers"]
    assert rig.offers.last()["state"] == "open" and rig.offers.last()["uuid"] == U1
    assert rig.c.get("/api/state").json()["ho_offer"]["phase"] == "offered"       # the panel reads it from the state


def test_eisplan_reference_time_moves_the_window(rig):
    rig.game(U1, minutes=300)                          # five hours from now: outside the 90 minutes around now
    rig.offers.games[U1]["start_ms"] = now_ms() + 10 * MIN        # (the worker's own window is checked elsewhere)
    assert rig.check("pregame")["decision"] == "none"
    st = rig.check("eisplan", reference_ms=now_ms() + 300 * MIN)
    assert st["phase"] == "offered" and rig.offers.posts()
    rig.c.post("/api/ho/offer/dismiss")
    assert rig.check("eisplan", reference_ms=now_ms() + 10 * 10**9)["decision"] == "none"     # absurd reference: now


def test_the_read_side_is_linked_by_the_matched_uuid(rig):
    rig.check()
    s = rig.c.get("/api/state").json()
    assert s["ho"]["linked"] is True and s["ho"]["ref"]["uuid"] == U1


def test_a_game_that_is_linked_for_reading_stays(rig):
    rig.ho.games[U2] = report(date=hovenue.today_berlin())
    assert rig.c.post("/api/ho/game", json={"ref": U2}).status_code == 200
    rig.check()
    assert rig.c.get("/api/state").json()["ho"]["ref"]["uuid"] == U2
    assert rig.phase() == "offered"


# ---- every decision kind ---------------------------------------------------------------------------------------------------
def test_propose_one_weak_candidate_waits_for_one_tap(rig):
    """A game at a hall of the Spielort setting that is not one of the device's venues (#322: at the device's venue the
    one game offers itself, tests/test_ho_connect_322.py)."""
    rig.game(U1, venue="Eisstadion Türkheim Halle 2")
    rig.teams("EV Nordstadt", "11", "EHC Fremd", "99")
    st = rig.check()
    assert st["phase"] == "propose" and st["decision"] == "propose" and rig.offers.posts() == []
    (cand,) = st["candidates"]
    assert cand["uuid"] == U1 and cand["strong"] is False and cand["closed"] is False
    st = rig.c.post("/api/ho/offer/pick", json={"uuid": U1}).json()
    assert st["phase"] == "offered" and st["offer"]["via"] == "pick" and len(rig.offers.posts()) == 1


def test_choose_lists_candidates_and_picks_one(rig):
    rig.game(U1, U2)
    st = rig.check()
    assert st["phase"] == "choose" and st["decision"] == "choose" and rig.offers.posts() == []
    assert {c["uuid"] for c in st["candidates"]} == {U1, U2}
    st = rig.c.post("/api/ho/offer/pick", json={"uuid": U2}).json()
    assert st["phase"] == "offered" and rig.offers.last()["uuid"] == U2


def test_pick_only_takes_a_candidate_of_the_status(rig):
    rig.game(U1, U2)
    rig.check()
    r = rig.c.post("/api/ho/offer/pick", json={"uuid": U3})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_candidate" and rig.offers.posts() == []
    assert rig.c.post("/api/ho/offer/pick", json={"uuid": "nope"}).status_code == 422


def test_none_shows_nothing_new_and_sends_nothing(rig):
    rig.ho.schedules[5] = schedule_rows()
    st = rig.check()
    assert st["phase"] == "idle" and st["decision"] == "none" and st["candidates"] == [] and rig.offers.requests == []


def test_unsynced_clock_makes_no_proposals(rig):
    rig.sync["ok"] = False
    st = rig.check()
    assert st["phase"] == "idle" and st["decision"] == "unsynced" and rig.offers.requests == []


def test_a_schedule_that_cannot_be_read_is_no_candidate(rig):
    rig.ho.fail.append("timeout")
    st = rig.check()
    assert st["phase"] == "idle" and rig.offers.requests == []


def test_without_a_league_nothing_is_asked(rig):
    rig.config.set("ho_venue", {"venue": "Türkheim", "leagues": []})
    st = rig.check()
    assert st["decision"] == "none" and rig.offers.requests == []


# ---- gates -----------------------------------------------------------------------------------------------------------------
def test_not_enrolled_does_nothing_at_all(rig):
    rig.config.delete("ho_device")
    st = rig.check()
    assert st["phase"] == "off" and st["enrolled"] is False and rig.offers.requests == [] and rig.ho.calls == []


def test_offers_off_is_asked_once_then_left_alone(rig):
    rig.offers.offers_on = False
    st = rig.check()
    assert st["phase"] == "off" and len(rig.offers.requests) == 1
    rig.check("mode")
    rig.check("eisplan")
    assert len(rig.offers.requests) == 1                # not for ten minutes
    ho_offers = rig.app.state.ho_offers.a
    ho_offers._off_until = 0.0
    rig.offers.offers_on = True
    assert rig.check()["phase"] == "offered"


def test_a_test_or_practice_game_is_never_offered(rig):
    assert rig.c.post("/api/practice/start").status_code == 200
    assert rig.check()["phase"] == "idle" and rig.offers.requests == []


def test_a_paired_relay_is_left_alone(rig):
    assert rig.pair_by_code().status_code == 200
    n = len(rig.ho.calls)
    st = rig.check()
    assert st["phase"] == "idle" and rig.offers.requests == [] and len(rig.ho.calls) == n


def test_disco_is_not_offered(rig):
    rig.engine.disco = True
    assert rig.check()["phase"] == "idle" and rig.offers.requests == []


def test_bad_trigger_and_body(rig):
    assert rig.c.post("/api/ho/offer/check", json={"trigger": "x"}).status_code == 422
    assert rig.c.post("/api/ho/offer/check", json={"trigger": "pregame", "extra": 1}).status_code == 422
    assert rig.c.post("/api/ho/offer/check", json={"trigger": "pregame", "reference_ms": -1}).status_code == 422


# ---- poll, collect once, hand to the relay ---------------------------------------------------------------------------------
def test_accept_is_collected_once_and_handed_to_the_relay(rig):
    rig.check()
    link_id = rig.offers.accept()
    rig.wait_phase("linked")
    rec = rig.link()
    assert rec["link_id"] == link_id and rec["token"] == rig.offers.pi_tokens[0] and rec["base"] == rig.offers.base
    assert set(rec) == {"link_id", "token", "base", "paired_at", "gen"}          # the record pair(code) writes
    st = rig.status()
    assert st["linked"]["home"] == "EV Nordstadt" and st["offer"] is None
    wait_for(lambda: rig.relay.rooms[link_id].connects >= 1, what="the relay socket")
    n = len(gets(rig))
    time.sleep(0.3)
    assert len(gets(rig)) == n and len(rig.offers.pi_tokens) == 1               # polling stopped, one token ever
    wait_for(lambda: rig.app.state.ho_offers.a._thread is None, what="the poller to end")
    assert rig.c.get("/api/ho/relay/status").json()["paired"] is True


def test_polls_only_while_the_offer_is_open(rig):
    assert gets(rig) == []
    rig.check()
    wait_for(lambda: len(gets(rig)) >= 2, what="polls while open")
    rig.c.post("/api/ho/offer/dismiss")
    n = len(gets(rig))
    time.sleep(0.25)
    assert len(gets(rig)) == n


def test_waiting_until_the_link_follows(rig):
    rig.offers.hold_link = True     # "waiting" stays until released: one poll long, a loaded machine misses it (#496)
    rig.check()
    rig.offers.accept()
    rig.wait_phase("waiting")
    assert rig.link() is None
    rig.offers.hold_link = False
    rig.wait_phase("linked")


def test_the_handover_is_what_pair_does(tmp_path):
    from stadionuhr.config import Config
    from stadionuhr.horelay.service import HoRelay, HttpAnswer
    answer = {"linkId": "A" * 22, "piToken": "B" * 43, "wsPath": "/api/tk/v1/links/" + "A" * 22 + "/ws", "serverNow": 1}

    def make(name):
        cfg = Config(tmp_path / name)
        post = lambda url, body, timeout: HttpAnswer(200, {}, json.dumps(answer).encode())   # noqa: E731
        return cfg, HoRelay(cfg, tmp_path / name, base="http://127.0.0.1:9", http_post=post)

    cfg_a, a = make("a")
    cfg_b, b = make("b")
    a.pair("7KQ2-M9XD")
    b.adopt_link(dict(answer))
    ra, rb = cfg_a.get("ho_relay"), cfg_b.get("ho_relay")
    assert {k: v for k, v in ra.items() if k not in ("gen", "paired_at")} == {k: v for k, v in rb.items() if k not in ("gen", "paired_at")}
    assert a.status()["state"] == b.status()["state"] and a.outbox.entries() == b.outbox.entries() == []
    with pytest.raises(Exception) as e:                    # one link at a time, as for a code
        b.adopt_link(dict(answer))
    assert e.value.code == "already_paired"
    for bad in ({**answer, "piToken": "x"}, {**answer, "wsPath": "/elsewhere"}, "nope"):
        cfg_c, c = make("c" + str(abs(hash(str(bad)))))
        with pytest.raises(Exception) as e:
            c.adopt_link(bad)
        assert e.value.code == "bad_answer" and cfg_c.get("ho_relay") is None


def test_adopt_honours_the_base_of_the_offer(tmp_path):
    from stadionuhr.config import Config
    from stadionuhr.horelay.service import HoRelay
    answer = {"linkId": "A" * 22, "piToken": "B" * 43, "wsPath": "/api/tk/v1/links/" + "A" * 22 + "/ws", "serverNow": 1}
    cfg = Config(tmp_path)
    r = HoRelay(cfg, tmp_path, base="http://127.0.0.1:9")
    r.adopt_link(answer, "http://127.0.0.1:7")
    assert cfg.get("ho_relay")["base"] == "http://127.0.0.1:7"


def _offer_link(tmp_path, base=None):
    from stadionuhr.config import Config
    from stadionuhr.horelay.service import HoRelay
    answer = {"linkId": "A" * 22, "piToken": "B" * 43, "wsPath": "/api/tk/v1/links/" + "A" * 22 + "/ws", "serverNow": 1}
    r = HoRelay(Config(tmp_path), tmp_path, base="http://127.0.0.1:9")
    r.adopt_link(answer, base)
    return r


def test_367_ac4_an_offer_link_never_welcomed_is_written_as_ending(tmp_path):
    r = _offer_link(tmp_path)
    out = r.unpair(0.0)
    assert r.link() is not None and r.link()["ending"] is True
    assert (out["state"], out["end_confirmed"], out["end_pending"]) == ("ending", False, True)


def test_367_ac6_a_code_pairing_after_the_bound_takes_the_place_of_an_unseen_end(tmp_path):
    from stadionuhr.horelay.service import HttpAnswer, RelayError
    r = _offer_link(tmp_path)
    other = {"linkId": "C" * 22, "piToken": "D" * 43, "wsPath": "/api/tk/v1/links/" + "C" * 22 + "/ws", "serverNow": 1}
    r.http_post = lambda url, body, timeout: HttpAnswer(200, {}, json.dumps(other).encode())
    r.unpair(0.0)                                            # ending, its end not gone out (no link loop runs here)
    with pytest.raises(RelayError) as e:
        r.pair("7KQ2-M9XD")
    assert e.value.code == "ending"                          # within the bound the end still has its chance
    r.unseen_end_s = 0.0
    r.pair("7KQ2-M9XD")
    assert r.link()["link_id"] == "C" * 22 and not r.link().get("ending")


def test_367_ac5_an_offer_link_whose_base_is_never_reached_is_dropped_at_once(tmp_path):
    r = _offer_link(tmp_path, "http://127.0.0.1:7")          # not an allowed origin: no socket ever goes there
    r.unpair(0.0)
    assert r.link() is None and r.last_end()["reason"] == "unpaired-local"


def test_367_ac5_an_outbox_of_another_link_does_not_count_as_offered(tmp_path):
    r = _offer_link(tmp_path)
    r.outbox.set_link("C" * 22)                              # a restore moved the record, not the outbox
    r.unpair(0.0)
    assert r.link() is None and r.last_end()["reason"] == "unpaired-local"


# ---- lost answers, 409, quiet ends -------------------------------------------------------------------------------------------
def test_a_lost_collect_answer_ends_quietly_with_the_code_path_open(rig):
    rig.check()
    rig.offers.accept()
    rig.offers.drop_next = True                       # the collect is processed, its answer is lost
    rig.wait_phase("waiting")
    assert rig.link() is None
    rig.offers.age_collect()                          # past the 30 s: the server answers 409 offer-gone
    rig.wait_phase("idle")
    st = rig.status()
    assert st["refused"] is None and st["linked"] is None and rig.link() is None
    assert rig.pair_by_code().status_code == 200                                      # the code path works
    assert len(rig.offers.pi_tokens) == 1


def test_offer_gone_on_a_poll_ends_quietly(rig):
    rig.check()
    rig.offers.fail_next = (409, b'{"error":"offer-gone"}', {})
    rig.wait_phase("idle")
    assert rig.status()["refused"] is None and rig.link() is None


def test_an_offer_that_ran_out_ends_quietly_and_may_be_offered_again(rig):
    rig.check()
    rig.offers.expire()
    rig.wait_phase("idle")
    assert rig.status()["refused"] is None
    assert rig.check()["phase"] == "offered" and len(rig.offers.posts()) == 2


def test_hockey_online_unreachable_while_open_keeps_polling(rig):
    rig.check()
    rig.offers.fail_next = (503, b'{"error":"unavailable"}', {})
    rig.offers.accept()
    rig.wait_phase("linked")


def test_an_early_offer_is_refused_by_the_workers_window_and_shown(rig):
    rig.game(U1, minutes=300)                          # the Eisplan says 5 hours; the worker offers from 90 minutes before
    st = rig.check("eisplan", reference_ms=now_ms() + 300 * MIN)
    assert st["phase"] == "refused" and st["refused"]["code"] == "not_in_window"


# ---- refusals the operator sees --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("setup,code", [
    (lambda r: r.offers.add_game(U1, venue="Eisarena Süd", start_ms=now_ms() + 10 * MIN), "not_at_venue"),
    (lambda r: r.offers.add_game(U1, start_ms=now_ms() + 10 * MIN, state="final"), "not_in_window"),
    (lambda r: r.offers.games.pop(U1), "not_verifiable"),
])
def test_refusals_are_shown_and_the_code_path_stays(rig, setup, code):
    setup(rig)
    st = rig.check()
    assert st["phase"] == "refused" and st["refused"]["code"] == code and st["refused"]["home"] == "EV Nordstadt"
    assert rig.link() is None and len(rig.offers.posts()) == 1
    rig.check()                                        # the next trigger asks again, the refusal clears first
    assert len(rig.offers.posts()) == 2


def test_the_device_quota_is_shown(rig):
    rig.offers.fail_next = (429, b'{"error":"device-quota"}', {})
    st = rig.check()
    assert st["phase"] == "refused" and st["refused"]["code"] == "device_quota"


def test_a_rate_limit_is_quiet(rig):
    rig.offers.fail_next = (429, b'{"error":"rate-limited"}', {"Retry-After": "5"})
    st = rig.check()
    assert st["phase"] == "propose" and st["refused"] is None and st["candidates"][0]["uuid"] == U1   # one tap retries


def test_a_revoked_device_is_shown_and_its_token_kept(rig):
    rig.offers.revoke(rig.token)
    st = rig.check()
    assert st["phase"] == "refused" and st["refused"]["code"] == "device_revoked"
    assert rig.config.get("ho_device")["token"] == rig.token       # dropping it is Admin's "Gerät abmelden"


def test_declined_is_shown_and_not_offered_again_by_itself(rig):
    rig.check()
    rig.offers.decline()
    rig.wait_phase("refused")
    assert rig.status()["refused"]["code"] == "declined"
    for trigger in ("pregame", "mode", "eisplan"):
        assert rig.check(trigger)["phase"] != "offered"
    assert len(rig.offers.posts()) == 1
    st = rig.check("search")                              # the operator looks for a game: the declined one is flagged
    assert st["phase"] == "propose" and st["candidates"][0]["closed"] is True and len(rig.offers.posts()) == 1
    assert rig.c.post("/api/ho/offer/pick", json={"uuid": U1}).json()["phase"] == "offered"     # the tap decides


def test_taken_is_not_offered_again_by_itself(rig):
    rig.check()
    other_dev, other_token = rig.offers.add_device()
    rig.offers.offers[rig.offers.last()["id"]]["state"] = "taken"
    rig.wait_phase("refused")
    assert rig.status()["refused"]["code"] == "taken"
    assert rig.check()["phase"] != "offered" and len(rig.offers.posts()) == 1


def test_an_accepted_game_is_not_offered_again_after_its_link_ends(rig):
    rig.check()
    rig.offers.accept()
    rig.wait_phase("linked")
    rig.app.state.ho_relay.forget()                       # the link ended
    assert rig.phase() == "idle"
    assert rig.check()["phase"] != "offered" and len(rig.offers.posts()) == 1


# ---- withdraw --------------------------------------------------------------------------------------------------------------
def test_reset_withdraws_the_offer(rig):
    rig.check()
    offer_id = rig.offers.last()["id"]
    assert rig.c.post("/api/reset").status_code == 200
    assert rig.phase() == "idle"
    wait_for(lambda: rig.offers.offers[offer_id]["state"] == "withdrawn", what="the withdraw")
    n = len(gets(rig))
    time.sleep(0.2)
    assert len(gets(rig)) == n
    assert rig.check()["phase"] == "offered"            # a new game is matched anew (it is no declined one)


def test_a_new_game_drops_the_link_of_an_answer_already_on_its_way(rig):
    ho_offers = rig.app.state.ho_offers.a
    rig.check()
    offer = ho_offers._offer
    gen = ho_offers._gen
    ho_offers.on_new_game()
    ho_offers._collect({"linkId": "A" * 22, "piToken": "B" * 43, "wsPath": "/api/tk/v1/links/" + "A" * 22 + "/ws",
                        "serverNow": 1}, gen, offer)
    assert rig.status()["linked"] is None and (rig.link() or {"ending": True})["ending"] is True   # ended at the relay
    wait_for(lambda: rig.link() is None, what="the link of the old game to be over")


def test_a_new_game_during_the_post_withdraws_the_new_offer(rig):
    ho_offers = rig.app.state.ho_offers.a
    real = ho_offers.client.post

    def slow_post(uuid):
        ans = real(uuid)
        ho_offers.on_new_game()                          # the reset lands while the answer is on its way back
        return ans
    ho_offers.client.post = slow_post
    st = rig.check()
    assert st["phase"] == "idle"
    wait_for(lambda: rig.offers.last()["state"] == "withdrawn", what="the stale offer to be withdrawn")


def test_nicht_anbieten_withdraws_and_sticks(rig):
    rig.check()
    st = rig.c.post("/api/ho/offer/dismiss").json()
    assert st["phase"] == "idle" and rig.offers.last()["state"] == "withdrawn"
    assert rig.check("mode")["phase"] != "offered" and len(rig.offers.posts()) == 1


def test_anderes_spiel_withdraws_and_lists_the_candidates(rig):
    rig.game(U1, U2)
    rig.check()                                           # two games: choose
    rig.c.post("/api/ho/offer/pick", json={"uuid": U1})
    st = rig.c.post("/api/ho/offer/another").json()
    assert st["phase"] == "choose" and {c["uuid"] for c in st["candidates"]} == {U1, U2}
    assert [o["state"] for o in rig.offers.offers.values()] == ["withdrawn"]
    assert next(c for c in st["candidates"] if c["uuid"] == U1)["closed"] is True
    assert rig.c.post("/api/ho/offer/pick", json={"uuid": U2}).json()["offer"]["via"] == "pick"


def test_dismiss_hides_a_proposal(rig):
    rig.game(U1, venue="Eisstadion Türkheim Halle 2")      # not the device's venue: no venue offer (#322)
    rig.teams("EV Nordstadt", "11", "EHC Fremd", "99")
    assert rig.check()["phase"] == "propose"
    assert rig.c.post("/api/ho/offer/dismiss").json()["phase"] == "idle" and rig.offers.requests == []


def test_a_new_game_ends_the_offer_link_and_the_next_game_can_be_offered(rig):
    rows = rig.game(U1)
    rig.ho.schedules[5] = schedule_rows(rows[0], row(U2, home=("EV Andere", 21), away=("EC Dritte", 22)))
    rig.offers.add_game(U2, start_ms=now_ms() + 20 * MIN)
    rig.check()
    link_id = rig.offers.accept()
    rig.wait_phase("linked")
    wait_for(lambda: rig.relay.rooms[link_id].connects >= 1, what="the relay socket")
    assert rig.c.post("/api/reset").status_code == 200
    wait_for(lambda: rig.link() is None, what="the offer link to end")
    wait_for(lambda: link_id not in rig.relay.rooms, what="the end at the relay")      # sent like a manual unpair
    assert rig.phase() == "idle"
    assert rig.check()["phase"] != "offered"                       # the ended game is never offered again by itself
    rig.teams("EV Andere", "21", "EC Dritte", "22")
    st = rig.check()
    assert st["phase"] == "offered" and rig.offers.last()["uuid"] == U2


@pytest.mark.parametrize("trigger", ["eisplan", "mode"])
def test_a_different_game_by_adopt_or_tile_ends_the_offer_link(rig, trigger):
    two_games(rig)
    link_id = linked(rig)
    rig.teams("EV Andere", "21", "EC Dritte", "22")            # what an Eisplan adopt changes (no reset)
    st = rig.check(trigger)
    assert rig.link() is None and link_id not in rig.relay.rooms     # ended at the relay before the next offer
    assert st["phase"] == "offered" and rig.offers.last()["uuid"] == U2


def test_the_same_game_keeps_its_offer_link(rig):
    link_id = linked(rig)
    for trigger in ("eisplan", "mode", "pregame"):
        assert rig.check(trigger)["phase"] == "linked"
    time.sleep(0.2)
    assert rig.link()["link_id"] == link_id and len(rig.offers.posts()) == 1


def test_a_code_link_is_untouched_by_a_new_game(rig):
    assert rig.pair_by_code().status_code == 200
    rec = rig.link()
    assert rig.c.post("/api/reset").status_code == 200
    rig.check("eisplan")
    rig.check("mode")
    time.sleep(0.3)
    assert rig.link() == rec


# ---- roles ----------------------------------------------------------------------------------------------------------------
POSTS = [("/api/ho/offer/check", {"trigger": "pregame"}), ("/api/ho/offer/pick", {"uuid": U1}),
         ("/api/ho/offer/another", None), ("/api/ho/offer/dismiss", None)]


def test_viewer_never_triggers_an_offer(rig):
    viewer = rig.client(OTHER)
    for path, body in POSTS:
        assert viewer.post(path, json=body).status_code == 401, path
    assert viewer.get("/api/ho/offer").status_code == 401
    assert rig.offers.requests == [] and rig.ho.calls == []


def test_trainer_never_triggers_an_offer(rig):
    url = rig.c.post("/api/trainer/pairing").json()["url"]
    phone = rig.client(PHONE)
    assert phone.get("/t/" + url.rsplit("/t/", 1)[1], follow_redirects=False).status_code == 303
    assert phone.cookies.get(OP_COOKIE)
    for path, body in POSTS:
        assert phone.post(path, json=body).status_code == 403, path
    assert rig.offers.requests == [] and rig.ho.calls == []


def test_operator_device_and_admin_may_act(rig):
    admin = rig.client()
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    assert rig.check(client=admin)["phase"] == "offered"
    rig.c.post("/api/ho/offer/dismiss")
    token = admin.get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    phone = rig.client(PHONE)
    assert phone.get(f"/r/{token}", follow_redirects=False).status_code == 303
    assert rig.check(client=phone)["phase"] == "idle"       # the game was dismissed: not by itself again


def test_api_token_reads_but_cannot_trigger_and_same_origin_holds(rig):
    admin = rig.client()
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    tok = admin.post("/api/admin/tokens", json={"name": "laptop"}).json()["token"]
    other, h = rig.client(OTHER), {"Authorization": f"Bearer {tok}"}
    assert other.get("/api/ho/offer", headers=h).status_code == 200
    for path, body in POSTS:
        assert other.post(path, json=body, headers=h).status_code == 403, path
        assert rig.c.post(path, json=body, headers={"Origin": "http://evil.example"}).status_code == 403, path
    assert rig.offers.requests == []


# ---- secrets ---------------------------------------------------------------------------------------------------------------
def test_no_token_offer_id_or_uuid_is_logged_or_returned(rig, caplog):
    caplog.set_level(logging.DEBUG)
    rig.check()
    rig.offers.accept()
    rig.wait_phase("linked")
    rig.c.post("/api/reset")
    rig.app.state.ho_relay.forget()
    rig.check("search")
    rig.c.post("/api/ho/offer/pick", json={"uuid": U1})
    rig.offers.decline()
    rig.wait_phase("refused")
    pi = rig.offers.pi_tokens[0]
    ids = list(rig.offers.offers)
    for secret in (rig.token, pi, *ids, rig.device_id):
        assert secret not in caplog.text
    body = json.dumps([rig.status(), rig.c.get("/api/state").json()])
    for secret in (rig.token, pi, *ids, rig.device_id):
        assert secret not in body
    assert U1 not in caplog.text


# ---- the matcher input ---------------------------------------------------------------------------------------------------------
def test_local_team_takes_the_library_clubs_aliases_and_ids():
    class Lib:
        def key_for(self, name):
            return "k" if name == "ESV Türkheim" else None

        def get(self, key):
            return {"abbr": "TUR", "aliases": ["ESVT"], "ho_team_id": "101", "id_guessed": True, "short": "TÜR"}
    t = local_team({"name": "ESV  Türkheim"}, Lib())
    assert (t.name, t.ho_team_id, t.aliases, t.short, t.id_guessed) == ("ESV Türkheim", "101", ("TUR", "ESVT"), "TÜR", True)
    t = local_team({"name": "ESV Türkheim", "ho_team_id": "7", "short": "X"}, Lib())
    assert t.ho_team_id == "7" and t.id_guessed is False and t.short == "X"
    assert local_team({}, None).name == "" and local_team(None, None).ho_team_id is None


# ---- the _finish fix ------------------------------------------------------------------------------------------------------------
def test_finish_ends_the_link_even_when_the_record_cannot_be_removed(tmp_path, caplog):
    from stadionuhr.config import Config
    from stadionuhr.horelay.service import HoRelay
    cfg = Config(tmp_path)
    cfg.set("ho_relay", {"link_id": "A" * 22, "token": "B" * 43, "base": "http://127.0.0.1:9",
                         "paired_at": "2026-12-05T10:00:00+00:00", "gen": "ab"})
    relay = HoRelay(cfg, tmp_path, base="http://127.0.0.1:9")

    def broken(key):
        raise OSError("read-only file system")
    cfg.delete = broken
    caplog.set_level(logging.DEBUG)
    relay._finish("ended-by-host")
    st = relay.status()
    assert relay._st["conn"] == "ended" and relay._st["ended"]["reason"] == "ended-by-host"
    assert "B" * 43 not in caplog.text and "read-only" not in caplog.text and "OSError" in caplog.text
    assert st["ended"]["reason"] == "ended-by-host"


# ---- the panel's texts ------------------------------------------------------------------------------------------------------
def test_the_cards_texts_exist_in_both_languages_without_dashes():
    import re
    from pathlib import Path
    web = Path(__file__).resolve().parent.parent / "stadionuhr" / "web"
    de = json.loads((web / "i18n" / "de.json").read_text("utf-8"))
    en = json.loads((web / "i18n" / "en.json").read_text("utf-8"))
    src = (web / "panel" / "ho-offer.js").read_text("utf-8")
    keys = {k for k in re.findall(r"\bt\('([a-zA-Z0-9_.]+)'", src) if not k.endswith(".")}
    codes = ("not_at_venue", "not_in_window", "not_verifiable", "device_quota", "device_revoked", "declined", "taken")
    keys |= {f"hooffer.refused.{c}" for c in codes}
    assert keys and not sorted(k for k in keys if k not in de or k not in en)
    from stadionuhr.horelay.offer import SHOWN
    assert set(codes) == set(SHOWN)                          # every refusal the Pi shows has its text
    for lang in (de, en):
        assert not [k for k, v in lang.items() if k.startswith("hooffer.") and any(d in v for d in (chr(0x2014), chr(0x2013)))]
    assert de["hooffer.offered"].format(game="A gegen B, 19:30") == "Angeboten: A gegen B, 19:30"
    assert de["hooffer.another"] == "Anderes Spiel" and de["hooffer.dismiss"] == "Nicht anbieten"
    assert set(k for k in de if k.startswith("hooffer.")) == set(k for k in en if k.startswith("hooffer."))


# ---- a new game never inherits an offer or its link: panel flows, races, restarts (review of #200) -------------------------
def test_another_game_withdraws_the_open_offer_before_its_own_is_offered(rig):
    two_games(rig)
    assert rig.check("pregame")["offer"]["uuid"] == U1
    first = rig.offers.last()["id"]
    rig.teams("EV Andere", "21", "EC Dritte", "22")            # an Eisplan adopt of U2: no reset, no new journal
    st = rig.check("eisplan")
    assert st["phase"] == "offered" and st["offer"]["uuid"] == U2
    assert rig.offers.offers[first]["state"] == "withdrawn" and offer_ids(rig, "DELETE") == [first]
    assert [q["method"] for q in rig.offers.requests if q["method"] != "GET"] == ["POST", "DELETE", "POST"]
    assert rig.c.get("/api/state").json()["ho"]["ref"]["uuid"] == U2      # the read side follows the offers' own link
    rig.offers.accept()                                        # the only open offer is U2's
    rig.wait_phase("linked")
    assert rig.status()["linked"]["home"] == "EV Andere"


def test_the_same_game_keeps_its_open_offer(rig):
    rig.check()
    for trigger in ("eisplan", "mode", "pregame"):
        assert rig.check(trigger)["phase"] == "offered"
    assert len(rig.offers.posts()) == 1 and offer_ids(rig, "DELETE") == []


def test_an_accepted_offer_is_not_collected_for_the_old_game(rig):
    two_games(rig)
    ho = rig.app.state.ho_offers.a
    ho.poll_s = 3600                                           # the test polls by hand
    rig.check()
    first = rig.offers.last()["id"]
    rig.offers.accept()
    rig.offers.fail_next = (200, json.dumps({"state": "accepted"}).encode(), {"Content-Type": "application/json"})
    ho.poll_once()
    assert rig.phase() == "waiting"
    rig.teams("EV Andere", "21", "EC Dritte", "22")
    st = rig.check("eisplan")
    assert st["phase"] == "offered" and st["offer"]["uuid"] == U2 and offer_ids(rig, "DELETE") == [first]
    second = rig.offers.last()["id"]
    ho.poll_once()
    assert offer_ids(rig, "GET") == [first, second]            # the old one is never asked for its link again
    assert rig.offers.pi_tokens == [] and rig.link() is None


def test_a_reset_while_the_collect_waits_for_the_board_lock_ends_that_link(rig):
    ho, relay = rig.app.state.ho_offers.a, rig.app.state.ho_relay
    ho.poll_s = 3600
    rig.check()
    link_id = rig.offers.accept()
    entered = threading.Event()
    real = relay.adopt_link

    def adopt(*a, **kw):
        entered.set()
        return real(*a, **kw)
    relay.adopt_link = adopt
    with relay.board.lock:
        t = threading.Thread(target=ho.poll_once)
        t.start()
        assert entered.wait(5)
        time.sleep(0.2)                                        # the handover waits for the board lock
        relay.board.reset()                                    # a new game gets the lock first
    t.join(5)
    assert rig.status()["linked"] is None
    wait_for(lambda: link_id not in rig.relay.rooms, what="the end at the relay (the host is told)")
    wait_for(lambda: rig.link() is None, what="the link record to go")
    assert rig.phase() == "idle" and rig.check()["phase"] != "offered"      # that game is not offered by itself again


def test_a_reset_right_after_the_handover_ends_the_link(rig):
    ho, relay = rig.app.state.ho_offers.a, rig.app.state.ho_relay
    ho.poll_s = 3600
    rig.check()
    link_id = rig.offers.accept()
    real = relay.adopt_link

    def adopt(*a, **kw):
        out = real(*a, **kw)
        relay.board.reset()                                    # before the offers took note of the handover
        return out
    relay.adopt_link = adopt
    ho.poll_once()
    wait_for(lambda: rig.link() is None, what="the offer link to end")
    wait_for(lambda: link_id not in rig.relay.rooms, what="the end at the relay")
    assert rig.phase() == "idle"


def reset_at_the_handover(rig):
    """The offer link is collected, and a reset lands right after the relay wrote its record (#367)."""
    ho, relay = rig.app.state.ho_offers.a, rig.app.state.ho_relay
    ho.poll_s = 3600
    rig.check()
    link_id = rig.offers.accept()
    real = relay.adopt_link

    def adopt(*a, **kw):
        out = real(*a, **kw)
        relay.board.reset()
        return out
    relay.adopt_link = adopt
    ho.poll_once()
    return link_id


def test_367_ac3_a_reset_before_the_relays_welcome_ends_the_link_at_the_relay(rig):
    rig.relay.welcome_delay_s = 1.0                           # the reset lands between the handover and the welcome
    link_id = reset_at_the_handover(rig)
    wait_for(lambda: link_id not in rig.relay.rooms, what="the end at the relay (no host waits for a Pi)")
    wait_for(lambda: rig.link() is None, what="the offer link to end")
    assert rig.app.state.ho_relay.last_end()["reason"] != "unpaired-local"
    assert rig.phase() == "idle"


def test_367_ac4_offline_at_the_reset_the_end_goes_out_on_the_next_connection(rig):
    rig.relay.refuse_ws = True                                # the relay's socket cannot be reached (the offers can)
    link_id = reset_at_the_handover(rig)
    relay = rig.app.state.ho_relay
    wait_for(lambda: (rig.link() or {}).get("ending") is True, what="the offer link written as ending")
    time.sleep(0.3)                                           # a few connects with the backoff
    assert rig.link() is not None and relay.status()["state"] == "ending"      # not dropped: the end waits
    assert link_id in rig.relay.rooms
    rig.relay.refuse_ws = False
    wait_for(lambda: link_id not in rig.relay.rooms, what="the end at the relay once it is reached")
    wait_for(lambda: rig.link() is None, what="the offer link to end")
    assert relay.last_end()["reason"] != "unpaired-local"


def unseen_end(rig):
    """The socket never reaches the relay (HTTPS passes, the WebSocket upgrade does not) and the offer link ends at the
    handover: it is ending, its end has not gone out (#367)."""
    rig.relay.refuse_ws = True
    link_id = reset_at_the_handover(rig)
    wait_for(lambda: (rig.link() or {}).get("ending") is True, what="the offer link written as ending")
    return link_id


def free(rig):
    """The clock is free again: the link went here, and a code pairs (no 409 ``ending``)."""
    relay = rig.app.state.ho_relay
    assert rig.link() is None and relay.last_end()["reason"] == "unpaired-local"
    assert rig.pair_by_code().status_code == 200


def test_367_ac6_an_end_that_does_not_reach_the_relay_in_time_is_dropped(rig):
    relay = rig.app.state.ho_relay
    relay.unseen_end_s = 0.5                                  # 60 s in production
    unseen_end(rig)
    time.sleep(0.2)
    assert rig.link() is not None                             # still trying
    wait_for(lambda: rig.link() is None, what="the end given up after its bound")
    free(rig)


def test_367_ac6_the_next_reset_drops_an_end_that_did_not_reach_the_relay(rig):
    unseen_end(rig)
    time.sleep(0.3)
    assert rig.link() is not None
    with rig.app.state.ho_relay.board.lock:
        rig.app.state.ho_relay.board.reset()                  # the next "Neues Spiel"
    wait_for(lambda: rig.link() is None, what="the end given up at the next reset")
    free(rig)


def test_367_ac6_a_second_stadionuhr_trennen_frees_the_clock_at_once(rig):
    unseen_end(rig)
    out = rig.c.post("/api/ho/relay/unpair").json()
    assert (out["state"], out["end_pending"]) == ("ended", False)
    free(rig)


class WelcomeHook:
    """A relay socket that calls ``before`` right before the Pi reads the relay's welcome (the welcome in flight)."""
    def __init__(self, conn, before):
        self._c, self._before, self._done = conn, before, False

    def __getattr__(self, k):
        return getattr(self._c, k)

    def __aiter__(self):
        return self._frames()

    async def _frames(self):
        async for raw in self._c:
            if not self._done and json.loads(raw).get("t") == "welcome":
                self._done = True
                self._before()
            yield raw

    async def send(self, x):
        return await self._c.send(x)

    async def close(self, *a, **kw):
        return await self._c.close(*a, **kw)


def next_game(c):
    for path, body in (("/api/pregame/begin", {"override": True}), ("/api/clock/start", None),
                       ("/api/score", {"team": "home", "delta": 1}), ("/api/clock/stop", None)):
        r = c.post(path, json=body)
        assert r.status_code == 200, (path, r.text)


def sent_to(room) -> list[str]:
    """What the Pi sent to a room besides pings: ``entry:<type>``, ``anchor:None``, ``end:None``."""
    out = []
    for f in room.pi_frames:
        m = json.loads(f)
        if m.get("t") not in ("ping",):
            out.append(f'{m.get("t")}:{m.get("type")}')
    return out


@pytest.mark.parametrize("when", ["handshake", "welcome"])
@pytest.mark.parametrize("takes_game", [False, True], ids=["plain", "numbered"])
def test_367_ac7_a_link_dropped_while_its_socket_comes_up_sends_nothing_there(rig, takes_game, when):
    """The second "Stadionuhr trennen" drops an unseen end while the socket upgrade or its welcome is in flight: nothing of
    the next game (no anchor, no entry) goes to the old link's scoresheet."""
    relay = rig.app.state.ho_relay
    rig.relay.takes_game = takes_game
    link_id = unseen_end(rig)
    next_game(rig.c)                                          # the next game on the board while the old link ends
    assert relay.outbox.queued() and (relay.link() or {}).get("ending") is True
    real, pressed, opened = relay.ws_connect, [], []

    def press():
        pressed.append(rig.c.post("/api/ho/relay/unpair").json()["state"])

    async def connect(url, token):
        if opened:
            return await real(url, token)
        opened.append(1)
        rig.relay.refuse_ws = False                           # the network lets this socket through
        if when == "handshake":
            press()                                           # while the upgrade is under way
            return await real(url, token)
        return WelcomeHook(await real(url, token), press)
    relay.ws_connect = connect
    wait_for(lambda: pressed, what="the press while the socket comes up", timeout=10)
    assert pressed == ["ended"]
    wait_for(lambda: rig.relay.rooms[link_id].connects >= 1, what="the old link's socket")
    time.sleep(1.0)
    assert [s for s in sent_to(rig.relay.rooms[link_id]) if s.split(":")[0] in ("entry", "anchor")] == []


def test_367_ac7_the_old_links_welcome_does_not_mark_the_new_links_outbox(rig):
    """A code pairing takes the place of an unseen end while the old link's welcome is in flight: that welcome is not the
    new link's, so the new link's outbox does not count as welcomed (and its end keeps the bound)."""
    relay = rig.app.state.ho_relay
    unseen_end(rig)
    relay.unseen_end_s = 3600.0
    real, paired, opened = relay.ws_connect, [], []

    def pair_now():
        relay.unseen_end_s = 0.0                              # the bound runs out right now
        relay.base = rig.relay.base
        paired.append(relay.pair(rig.relay.create_link()[1])["link"])
        rig.relay.refuse_ws = True                            # the new link's socket is blocked from here on

    async def connect(url, token):
        if opened:
            return await real(url, token)
        opened.append(1)
        rig.relay.refuse_ws = False                           # the network lets this socket through
        return WelcomeHook(await real(url, token), pair_now)
    relay.ws_connect = connect
    wait_for(lambda: paired, what="the pairing while the old welcome is in flight", timeout=10)
    time.sleep(1.0)
    new = relay.link()
    assert new is not None and rig.relay.rooms[new["link_id"]].connects == 0
    assert relay.outbox.get("welcomed") is False and relay.outbox.made_for(new["link_id"])


def test_367_ac5_a_welcomed_link_is_never_given_up(rig):
    """A link the relay has welcomed keeps its end, whatever the bound, a reset or a second "Stadionuhr trennen" (base)."""
    relay = rig.app.state.ho_relay
    assert rig.pair_by_code().status_code == 200
    wait_for(lambda: relay.outbox.get("welcomed") is True, what="the welcome")
    relay.unseen_end_s = 0.0
    rig.relay.refuse_ws = True
    rig.relay.drop_pi()
    wait_for(lambda: relay.status()["state"] in ("offline", "connecting"), what="offline", timeout=10)
    assert rig.c.post("/api/ho/relay/unpair").json()["state"] == "ending"
    time.sleep(1.0)
    assert rig.c.post("/api/ho/relay/unpair").json()["state"] == "ending"
    with relay.board.lock:
        relay.board.reset()
    time.sleep(0.5)
    assert (relay.link() or {}).get("ending") is True
    r = rig.pair_by_code()
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ending", r.text


def test_367_ac6_the_bound_also_runs_out_during_a_long_backoff(rig):
    """The link loop waits out a long backoff between connects: the bound is checked while it waits, not only after."""
    relay = rig.app.state.ho_relay
    relay.backoff = (30.0,)
    relay.unseen_end_s = 0.5
    unseen_end(rig)
    wait_for(lambda: rig.link() is None, what="the end given up during the backoff", timeout=5)
    free(rig)


def test_367_ac5_a_code_link_never_welcomed_is_still_dropped_at_once(rig):
    rig.relay.refuse_ws = True                                # never reachable: the relay never welcomed it
    assert rig.pair_by_code().status_code == 200
    out = rig.c.post("/api/ho/relay/unpair").json()
    assert (out["end_confirmed"], out["end_pending"], out["state"]) == (False, False, "ended")
    assert rig.link() is None and rig.app.state.ho_relay.last_end()["reason"] == "unpaired-local"


def test_a_collect_dropped_by_a_new_game_ends_the_link_at_the_relay(rig):
    ho = rig.app.state.ho_offers.a
    ho.poll_s = 3600
    rig.check()
    link_id = rig.offers.accept()
    real = ho.client.get

    def get(offer_id):
        ans = real(offer_id)
        ho.on_new_game()                                       # the reset lands while the link is on its way back
        return ans
    ho.client.get = get
    ho.poll_once()
    assert rig.status()["linked"] is None
    wait_for(lambda: link_id not in rig.relay.rooms, what="the end at the relay (no host waits for a Pi)")
    wait_for(lambda: rig.link() is None, what="the link record to go")
    assert len(rig.offers.pi_tokens) == 1 and rig.check()["phase"] != "offered"


def test_a_link_lost_by_the_30_s_rule_closes_its_game(rig):
    rig.check()
    rig.offers.accept()
    rig.offers.drop_next = True                                # the collect is processed, its answer is lost
    rig.wait_phase("waiting")
    rig.offers.age_collect()                                   # 409 offer-gone: the host holds a link for this game
    rig.wait_phase("idle")
    assert rig.status()["refused"] is None
    for trigger in ("pregame", "mode", "eisplan"):
        assert rig.check(trigger)["phase"] != "offered"
    assert len(rig.offers.posts()) == 1
    assert rig.check("search")["candidates"][0]["closed"] is True          # a tap may still offer it


def test_an_unknown_offer_ends_quietly_and_may_be_offered_again(rig):
    rig.check()
    rig.offers.fail_next = (404, b'{"error":"not-found"}', {})
    rig.wait_phase("idle")
    assert rig.check()["phase"] == "offered" and len(rig.offers.posts()) == 2


def test_anderes_spiel_and_a_pick_move_the_read_side(rig):
    two_games(rig)
    assert rig.check()["offer"]["uuid"] == U1
    assert rig.c.get("/api/state").json()["ho"]["ref"]["uuid"] == U1
    st = rig.c.post("/api/ho/offer/another").json()
    assert U2 in {c["uuid"] for c in st["candidates"]}
    st = rig.c.post("/api/ho/offer/pick", json={"uuid": U2}).json()
    assert st["offer"]["uuid"] == U2
    assert rig.c.get("/api/state").json()["ho"]["ref"]["uuid"] == U2
    second = rig.offers.last()["id"]
    for trigger in ("pregame", "mode", "eisplan"):             # the tap overrules the match while the teams stay
        assert rig.check(trigger)["offer"]["uuid"] == U2
    assert second not in offer_ids(rig, "DELETE")


def test_with_the_relay_online_the_next_game_is_offered_right_after_the_tile(rig):
    two_games(rig)
    link_id = linked(rig)
    rig.teams("EV Andere", "21", "EC Dritte", "22")
    assert rig.c.post("/api/preset", json={"key": rig.engine.board.preset.key}).status_code == 200
    st = rig.check("mode")
    assert st["phase"] == "offered" and st["offer"]["uuid"] == U2
    assert rig.link() is None and link_id not in rig.relay.rooms


def test_with_the_relay_offline_the_next_trigger_waits_for_the_end(rig, monkeypatch):
    from stadionuhr.horelay import offer as offer_mod
    monkeypatch.setattr(offer_mod, "END_WAIT_S", 0.3)
    two_games(rig)
    link_id = linked(rig)
    rig.relay.refuse_ws = True
    rig.relay.drop_pi(link_id)
    wait_for(lambda: rig.app.state.ho_relay.status()["state"] != "online", what="the relay to be offline")
    rig.teams("EV Andere", "21", "EC Dritte", "22")
    assert rig.c.post("/api/reset").status_code == 200
    st = rig.status()
    assert st["phase"] == "idle" and st["linked"] is None              # the old game is not shown any more
    st = rig.check("mode")
    assert st["phase"] == "idle" and len(rig.offers.posts()) == 1      # nothing new while the old link ends
    wait_for(lambda: (rig.link() or {}).get("ending") is True, what="the end to be asked for")
    rig.relay.refuse_ws = False                                        # the relay is back: the end goes through
    wait_for(lambda: rig.link() is None, what="the end")
    assert link_id not in rig.relay.rooms
    rig.wait_phase("offered")                                          # the waiting trigger ran
    assert rig.offers.last()["uuid"] == U2 and len(rig.offers.posts()) == 2


def test_after_a_restart_a_new_game_still_ends_the_offer_link(rig):
    link_id = linked(rig)
    rec = rig.config.get("ho_offer")
    assert rec["link"]["link_id"] == link_id and rec["link"]["uuid"] == U1 and rec["closed"][U1]["why"] == "accepted"
    assert set(rig.link()) == {"link_id", "token", "base", "paired_at", "gen"}       # the relay record stays pair(code)'s
    rig.restart()
    wait_for(lambda: rig.app.state.ho_relay.status()["state"] == "online", what="the relay after the restart")
    assert rig.phase() == "linked"
    assert rig.c.post("/api/reset").status_code == 200
    wait_for(lambda: rig.link() is None, what="the offer link to end after the restart")
    assert link_id not in rig.relay.rooms
    assert rig.check()["phase"] != "offered" and len(rig.offers.posts()) == 1        # still closed after the restart
    assert "link" not in rig.config.get("ho_offer")


def test_a_declined_game_stays_closed_after_a_restart(rig):
    rig.check()
    rig.offers.decline()
    rig.wait_phase("refused")
    rig.restart()
    assert rig.check()["phase"] != "offered" and len(rig.offers.posts()) == 1


def test_a_code_link_is_untouched_after_a_restart(rig):
    assert rig.pair_by_code().status_code == 200
    rec = rig.link()
    rig.restart()
    rig.app.state.ho_relay.base = rig.relay.base
    assert rig.c.post("/api/reset").status_code == 200
    rig.check("eisplan")
    time.sleep(0.3)
    assert rig.link() == rec


def test_the_offer_record_is_bounded_and_forgets_after_two_days(tmp_path):
    from stadionuhr.config import Config
    from stadionuhr.horelay.offer import KEEP_S, MAX_CLOSED, SECTION, HoOffers

    def uid(i):
        return f"{i:08x}-0000-4000-8000-000000000000"
    now = time.time()
    closed = {uid(i): {"why": "declined", "at": now - i * 60} for i in range(MAX_CLOSED + 8)}
    closed[uid(999)] = {"why": "declined", "at": now - KEEP_S - 60}
    closed["not-a-uuid"] = {"why": "declined", "at": now}
    cfg = Config(tmp_path)
    cfg.set(SECTION, {"closed": closed, "link": {"link_id": "A" * 22, "uuid": U1, "words": {}, "teams": [], "at": now}})

    class Relay:
        paired = False

        def link(self):
            return None

    class Device:
        enrolled = True
    h = HoOffers(Device(), Relay(), games=list, teams=lambda: (local_team({}, None), local_team({}, None)),
                 synced=lambda: True, config=cfg)
    assert set(h._closed) == {uid(i) for i in range(MAX_CLOSED)}      # the newest, none older than two days
    assert h._offer_link is None                                       # the relay holds no such link
    h._save()
    rec = cfg.get(SECTION)
    assert set(rec) == {"closed"} and len(rec["closed"]) == MAX_CLOSED


def test_the_offer_record_is_a_backup_secret_and_restores(rig):
    linked(rig)
    admin = rig.client()
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200

    def config_of(content):
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            return json.loads(z.read("config.json"))
    assert "ho_offer" not in config_of(admin.get("/api/backup").content)
    bundle = admin.get("/api/backup", params={"secrets": 1, "confirm": "export-secrets"}).content
    assert config_of(bundle)["ho_offer"]["link"]["uuid"] == U1
    r = admin.post("/api/restore", params={"secrets": 1, "confirm": "export-secrets"}, content=bundle,
                   headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text


# ---- recheck of #200: code pairing, links not taken, the read side (P13, P9c) ------------------------------------------------
def read_ref(rig):
    return (rig.c.get("/api/state").json()["ho"].get("ref") or {}).get("uuid")


def test_a_code_pairing_withdraws_the_open_offer(rig):
    assert rig.check()["phase"] == "offered"
    first = rig.offers.last()["id"]
    assert rig.pair_by_code().status_code == 200
    code_rec = rig.link()
    assert rig.phase() == "idle"
    wait_for(lambda: rig.offers.offers[first]["state"] == "withdrawn", what="the withdraw")
    assert offer_ids(rig, "DELETE") == [first] and rig.offers.open_offers() == []
    time.sleep(0.2)
    assert rig.link() == code_rec


def test_a_link_collected_while_paired_by_code_is_ended_at_the_relay(rig):
    rig.app.state.ho_relay.on_pair.clear()               # the pairing and the collect cross (no withdraw in between)
    assert rig.check()["phase"] == "offered"
    assert rig.pair_by_code().status_code == 200
    rig.app.state.ho_relay.base = rig.offers.base      # one hockey-online for both (pair_by_code moved it for the redeem)
    code_rec = rig.link()
    link_id = rig.offers.accept()
    wait_for(lambda: rig.offers.last().get("collected_at"), what="the collect")
    wait_for(lambda: link_id not in rig.relay.rooms, what="the offer link ended at the relay (the host is told)")
    assert rig.link() == code_rec and rig.phase() == "idle" and rig.status()["linked"] is None


def test_a_link_whose_record_cannot_be_written_is_ended_at_the_relay(rig):
    cfg = rig.app.state.ho_relay.config
    real = cfg.set

    def broken(key, value):
        if key == "ho_relay":
            raise OSError("read-only file system")
        return real(key, value)
    assert rig.check()["phase"] == "offered"
    cfg.set = broken
    link_id = rig.offers.accept()
    wait_for(lambda: link_id not in rig.relay.rooms, what="the link not taken ended at the relay")
    cfg.set = real
    assert rig.link() is None and rig.status()["linked"] is None


def test_another_game_without_a_match_drops_the_offers_read_link(rig):
    link_id = linked(rig)
    assert read_ref(rig) == U1
    rig.teams("EHC Unbekannt", "77", "EV Niemand", "78")      # a friendly: no row in the schedule
    rig.check("eisplan")
    wait_for(lambda: rig.link() is None and link_id not in rig.relay.rooms, what="the offer link to end")
    wait_for(lambda: read_ref(rig) is None, what="the read link of game A to go")
    assert "read" not in rig.config.get("ho_offer")


def test_another_game_drops_the_read_link_of_a_withdrawn_offer(rig):
    two_games(rig)                                          # no one venue game (#322): another game is no venue offer
    assert rig.check()["offer"]["uuid"] == U1 and read_ref(rig) == U1
    rig.teams("EHC Unbekannt", "77", "EV Niemand", "78")
    assert rig.check("eisplan")["phase"] != "offered"
    assert read_ref(rig) is None and rig.offers.open_offers() == []


def test_after_a_restart_a_new_game_drops_the_offers_read_link(rig):
    linked(rig)
    assert read_ref(rig) == U1 and rig.config.get("ho_offer")["read"] == U1
    rig.restart()
    assert read_ref(rig) == U1
    key = rig.engine.board.preset.key                         # a mode tile (unlike "Neues Spiel" it keeps the read link)
    assert rig.c.post("/api/preset", json={"key": key}).status_code == 200
    wait_for(lambda: rig.link() is None, what="the offer link to end")
    wait_for(lambda: read_ref(rig) is None, what="the read link to go after the restart")


def test_a_read_link_made_by_hand_stays(rig):
    rig.ho.games[U2] = report(date=hovenue.today_berlin())
    assert rig.c.post("/api/ho/game", json={"ref": U2}).status_code == 200
    link_id = linked(rig)                                    # the auto offer leaves the operator's read link
    assert read_ref(rig) == U2
    rig.teams("EHC Unbekannt", "77", "EV Niemand", "78")      # another game (no reset)
    rig.check("eisplan")
    wait_for(lambda: link_id not in rig.relay.rooms, what="the offer link to end")
    time.sleep(0.3)
    assert read_ref(rig) == U2
