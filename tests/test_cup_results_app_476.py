"""The U11 of the Celtics Cup (#476) in the app: the scores and the results on the real routes, with the game on the board, a restart, a
power cut, the next slot, a slow network and the state every device of the hall can read. The module is tests/test_cup_results_476.py."""
import json
import logging
import threading
import time

import pytest
from fastapi.testclient import TestClient
from ho_cup_offer_fakes import RESULT_LINKS, RESULTS
from test_cup_394 import LOCAL, make_service
from test_cup_auto_link_394 import BASE, CupSite, wait
from test_cup_results_476 import ms

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

S1, S2 = ["u11-g1", "u11-g2", "u11-g3"], ["u11-g4", "u11-g5", "u11-g6"]
PHONE = ("192.168.1.60", 4000)


class U11Site(CupSite):
    """The app on the cup's second day; hockey-online is the fake of 9.14 at the rink's 08:03."""

    def __init__(self, tmp_path):
        self.rink = "08:03"
        super().__init__(tmp_path)
        self.server.results_on = True
        self.server.rink_ms = lambda: ms(self.rink)

    def start(self, at="2026-12-29T07:45", synced=None):
        self.engine = Engine(MockTransport(), Scoreboard())
        self.app = create_app(self.engine, self.tmp / "cap", data_dir=self.tmp / "data", cup_http=self.http,
                              sound=make_service(self.tmp / "snd"), ho_device_kw={"base": BASE, "send": self.server.send},
                              ho_cup_kw={"tick_s": 0.05}, ho_results_kw={"tick_s": 0.02})
        self.app.state.config.set("ho_device", {"device_id": self.device_id, "token": self.token, "venue": ["Türkheim"],
                                                "label": "Türkheim", "base": BASE, "enrolled_at": "2026-12-20T10:00:00+00:00"})
        self.at(at)
        self.c = TestClient(self.app, client=LOCAL)
        self.c.__enter__()
        self.board, self.fields, self.results = self.engine.board, self.app.state.ho_fields, self.app.state.cup_results

    def ask(self, what, status=200, **body):
        r = self.c.post(f"/api/cup/results/{what}", json=body)
        assert r.status_code == status, r.text
        return r.json() if status == 200 else r.json()["detail"]["code"]

    def goals(self, gid, home, away):
        for side, n in (("home", home), ("away", away)):
            for _ in range(n):
                self.ask("score", game=gid, side=side, delta=1)

    def game(self, gid):
        v = self.c.get("/api/cup/results").json()
        return next(g for s in v["slots"] for g in s["games"] if g["id"] == gid)

    def send(self, gid, status=200, **over):
        g = self.game(gid)
        body = {"game": gid, "home": g["score"]["home"], "away": g["score"]["away"],
                "teams": {s: g[s]["team"]["id"] for s in ("home", "away")}, **({"shootout": g["shootout"]} if g["shootout"] else {}), **over}
        return self.ask("send", status, **body)

    def over(self):
        """The game on the board ends as in the hall: its clock runs out."""
        assert self.c.post("/api/clock", json={"display": "15:59"}).status_code == 200
        if not self.board.clock.running:                     # "Spiel fortsetzen" brings the clock back stopped
            self.c.post("/api/clock/start")
        wait(lambda: self.board.phase == "final")

    def result_posts(self):
        return [json.loads(r["body"]) for r in self.server.requests if r["path"] == RESULTS]


@pytest.fixture
def site(tmp_path):
    s = U11Site(tmp_path)
    yield s
    s.server.reachable = True
    s.stop()


def test_ac1_the_three_scores_are_counted_while_the_game_runs_and_the_board_never_shows_them(site):
    site.load(S1[0])
    site.play()
    before = site.board.export_state()
    site.goals(S1[0], 3, 2), site.goals(S1[1], 0, 1), site.goals(S1[2], 1, 1)
    st = site.state()
    assert [(r["home"], r["away"], r["phase"]) for r in st["cup"]["results"]] == [(3, 2, "open"), (0, 1, "open"), (1, 1, "open")]
    assert st["home"]["score"] == st["guest"]["score"] == 0 and st["time_only"] is True and st["clock"]["running"]
    after = site.board.export_state()
    assert {k: after[k] for k in ("home", "guest", "period", "phase", "preset")} == {k: before[k] for k in ("home", "guest", "period", "phase", "preset")}
    assert site.send(S1[0], 409) == "playing"
    time.sleep(0.3)
    assert site.result_posts() == []
    entries = site.app.state.journal.entries_of(site.app.state.journal.epoch)
    assert not [e for e in entries if e["type"].startswith("goal")]


def test_ac1_ac2_the_scores_survive_the_next_slot_and_a_restart_and_are_sent_from_there(site):
    site.load(S1[0])
    site.play()
    site.goals(S1[0], 3, 2), site.goals(S1[1], 0, 1)
    site.over()
    assert site.state()["cup_results"]["open"] == 3           # also the 0:0 of field 3
    site.load(S2[0])
    site.restart()
    site.play()                                              # the next slot runs
    st = site.state()
    assert st["cup"]["slot"] == S2[0] and st["cup_results"]["open"] == 3
    assert site.game(S1[0])["score"] == {"home": 3, "away": 2} and site.game(S1[2])["played"] is True
    for gid in S1:
        site.send(gid)
    wait(lambda: site.state()["cup_results"]["open"] == 0)
    assert {k: (r["score"]["home"], r["score"]["away"]) for k, r in site.server.rows.items()} == {S1[0]: (3, 2), S1[1]: (0, 1), S1[2]: (0, 0)}
    assert site.send(S2[0], 409) == "playing" and site.state()["clock"]["running"]
    site.restart()
    time.sleep(0.2)
    assert len(site.result_posts()) == 3 and site.game(S1[0])["phase"] == "sent"


def test_ac1_ac2_a_power_cut_in_the_game_keeps_the_scores_and_sends_nothing_before_its_end(site):
    site.load(S1[0])
    site.play()
    site.goals(S1[0], 2, 0)
    site.engine.autosave(force=True)
    site.cut()
    assert site.game(S1[0])["score"] == {"home": 2, "away": 0} and site.state()["cup"]["slot"] == S1[0]
    assert site.send(S1[0], 409) == "playing"                 # the board is fresh, the game is offered by "Spiel fortsetzen"
    r = site.c.post("/api/game/restore", json={})
    assert r.status_code == 200, r.text
    assert site.send(S1[0], 409) == "playing"
    site.goals(S1[0], 1, 0)
    site.over()
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["phase"] == "sent")
    assert site.server.rows[S1[0]]["score"] == {"home": 3, "away": 0}


def test_ac2_a_power_cut_after_the_end_leaves_the_results_to_send(site):
    site.load(S1[0])
    site.play()
    site.over()
    site.goals(S1[0], 1, 0)
    site.engine.autosave(force=True)
    site.server.reachable = False
    site.send(S1[0])
    wait(lambda: (site.game(S1[0])["wait"] or {}).get("code") == "offline")
    site.cut()
    site.server.reachable = True
    wait(lambda: site.game(S1[0])["phase"] == "sent")         # confirmed before the cut: it goes on by itself
    site.send(S1[1])
    wait(lambda: site.game(S1[1])["phase"] == "sent")
    assert len(site.server.taken) == 2


def test_ac2_a_slot_only_loaded_has_no_result_to_send(site):
    site.load(S1[0])
    assert site.send(S1[0], 409) == "not_played" and site.state()["cup_results"]["open"] == 0


# ---- AC2: the clock never sends a result for a game that had not been played when the operator confirmed (verifier of #488) --------
def test_ac2_a_score_confirmed_for_a_game_of_the_next_slot_is_refused_and_never_sent(site):
    site.load(S1[0])
    site.play()                                              # slot 1 runs at 08:03; u11-g4 plays 08:13 to 08:29
    site.goals(S2[0], 2, 0)
    assert site.send(S2[0], 409) == "not_played"
    g = site.game(S2[0])
    assert g["phase"] == "open" and g["over"] is False and g["score"] == {"home": 2, "away": 0}
    site.over()
    site.rink = "08:30"                                      # its window opens: nothing was kept to go out by itself
    time.sleep(0.5)
    assert site.result_posts() == [] and site.server.rows == {}


def test_ac2_a_score_tapped_before_start_on_the_slot_on_the_board_is_refused(site):
    site.load(S1[0])
    site.goals(S1[0], 2, 0)
    assert site.send(S1[0], 409) == "not_played" and site.game(S1[0])["over"] is False
    time.sleep(0.3)
    assert site.result_posts() == [] and site.game(S1[0])["phase"] == "open"
    site.play(), site.over()                                 # played and over now: the same score may go
    assert site.game(S1[0])["over"] is True
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["phase"] == "sent")


def test_ac2_a_game_whose_planned_end_passed_may_be_sent_without_running_here(site):
    site.at("2026-12-29T08:06")                              # the planned end of slot 1, which never ran on this clock
    site.goals(S1[1], 1, 0)
    assert site.game(S1[1])["over"] is True
    site.send(S1[1])
    wait(lambda: site.game(S1[1])["phase"] == "sent")
    assert site.game(S2[0])["over"] is False and site.send(S2[0], 409) == "not_played"


# ---- AC2: the shootout is the plan's decidedByShootout, as on the server (verifier of #488) -------------------------------------------
def test_ac2_the_shootout_follows_decided_by_shootout_not_the_stage(site):
    plan = site.app.state.cup.feed.plan
    plan.games[S1[0]]["decidedByShootout"] = True            # a group game decided by a shootout
    plan.games["u11-g29"]["decidedByShootout"] = False       # a placement game that is not
    site.server.schedule[S1[0]]["decidedByShootout"] = True  # hockey-online's copy of the plan says the same
    site.load(S1[0])
    site.play(), site.over()
    site.goals(S1[0], 1, 1)
    assert site.game(S1[0])["by_shootout"] is True and site.game("u11-g29")["by_shootout"] is False
    assert site.send(S1[0], 409) == "no_winner"
    site.ask("score", game=S1[0], side="home", delta=1, shootout=True)
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["phase"] == "sent")
    assert site.result_posts()[-1]["shootout"] == {"home": 1, "away": 0}
    assert site.ask("score", 409, game="u11-g29", side="home", delta=1, shootout=True) == "no_shootout"


def test_ac2_the_question_names_what_goes_out(site):
    site.load(S1[0])
    site.play(), site.over()
    site.goals(S1[0], 3, 2)
    assert site.send(S1[0], 409, home=2) == "changed"
    assert site.send(S1[0], 409, teams={"home": "u11-t2", "away": "u11-t1"}) == "changed"
    assert site.result_posts() == []
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["phase"] == "sent")
    assert site.send(S1[0], 409) == "already"


def test_ac3_a_correction_and_a_result_of_somebody_else(site):
    site.load(S1[0])
    site.play(), site.over()
    site.goals(S1[0], 3, 2)
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["phase"] == "sent")
    site.ask("score", game=S1[0], side="home", delta=1)
    g = site.game(S1[0])
    assert g["phase"] == "changed" and g["sent"]["score"] == {"home": 3, "away": 2}
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["phase"] == "sent")
    assert site.server.rows[S1[0]]["score"] == {"home": 4, "away": 2} and site.result_posts()[-1]["replaces"] == 1
    site.server.qr_result(S1[1], 5, 5)
    site.goals(S1[1], 1, 0)
    site.send(S1[1])
    wait(lambda: site.game(S1[1])["phase"] == "other")
    assert site.game(S1[1])["other"]["score"] == {"home": 5, "away": 5} and site.state()["cup"]["results"][1]["home"] == 5
    assert site.ask("score", 409, game=S1[1], side="home", delta=1) == "has_result"
    assert site.server.rows[S1[1]]["score"] == {"home": 5, "away": 5}


def test_ac3_a_result_in_the_public_copy_is_shown_and_not_sent_over(tmp_path):
    s = U11Site(tmp_path)
    try:
        s.load(S1[0])
        s.play(), s.over()
        feed = s.app.state.cup.feed
        feed.live["fixtures"][S1[0]] = {"status": "final", "score": {"home": 6, "away": 1}, "shootout": None, "home": None, "away": None}
        g = s.game(S1[0])
        assert (g["phase"], g["other"]["score"]) == ("other", {"home": 6, "away": 1}) and s.send(S1[0], 409) == "has_result"
        assert s.result_posts() == []
    finally:
        s.stop()


def test_ac3_a_stored_result_that_was_taken_back_can_be_sent_again(site):
    site.load(S1[0])
    site.play(), site.over()
    site.server.console_result(S1[0], 9, 9)
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["phase"] == "other")
    site.server.console_plans(S1[0])
    site.app.state.cup.feed.checked_at = time.time() + 60     # not older than the copy may be
    assert site.game(S1[0])["phase"] == "other"
    site.app.state.cup.feed.checked_at = time.time() + 180    # read well after: planned again
    assert site.game(S1[0])["phase"] == "open"
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["phase"] == "sent")


def test_ac4_the_code_comes_only_when_asked_with_field_teams_and_time(site):
    site.load(S1[0])
    c = site.ask("code", game=S1[1])
    assert c["url"] == site.server.code_url(S1[1]) and (c["rink"], c["start"], c["end"], c["window"]) == ("2", "07:50", "08:06", "open")
    assert (c["home"]["team"]["id"], c["away"]["team"]["id"]) == ("u11-t3", "u11-t7")
    r = site.c.post("/api/cup/results/code", json={"game": S1[1]})
    assert r.headers["cache-control"] == "no-store"
    site.server.codes_on = False
    site.results._list = None
    assert site.ask("code", 409, game=S1[1]) == "codes_off" and site.ask("code", 404, game="u13-g1") == "unknown_game"


def test_ac4_no_address_reaches_the_state_the_card_a_log_or_somebody_without_the_role(site, caplog):
    caplog.set_level(logging.DEBUG)
    site.load(S1[0])
    site.ask("code", game=S1[0])
    site.play(), site.over()
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["phase"] == "sent")
    code = site.server.code_url(S1[0]).split("#")[1]
    with site.c.websocket_connect("/ws") as ws:
        first = json.dumps(ws.receive_json())
    other = TestClient(site.app, client=PHONE)
    seen = other.get("/api/state").text + first + site.c.get("/api/cup/results").text + site.c.get("/api/cup").text + caplog.text
    files = b"".join(p.read_bytes() for p in (site.tmp / "data").rglob("*") if p.is_file())
    assert code not in seen and "ergebnis/" not in seen and site.token not in seen
    assert code.encode() not in files and b"ergebnis/" not in files
    for what, body in (("code", {"game": S1[0]}), ("score", {"game": S1[0], "side": "home", "delta": 1}), ("cancel", {"game": S1[0]}),
                       ("send", {"game": S1[0], "home": 1, "away": 0, "teams": {"home": "u11-t1", "away": "u11-t2"}})):
        assert other.post(f"/api/cup/results/{what}", json=body).status_code in (401, 403), what
        r = site.c.post(f"/api/cup/results/{what}", json=body, headers={"Origin": "https://elsewhere.example"})
        assert r.status_code == 403, what
    assert other.get("/api/cup/results").status_code in (401, 403)


def test_ac5_a_hockeyonline_without_the_routes_changes_nothing_on_the_clock(site):
    site.server.results_on = False
    site.load(S1[0])
    site.play(), site.over()
    site.goals(S1[0], 2, 1)
    site.send(S1[0])
    wait(lambda: site.game(S1[0])["problem"])
    g = site.game(S1[0])
    assert (g["problem"]["code"], g["phase"], g["score"]) == ("old_server", "open", {"home": 2, "away": 1})
    assert site.ask("code", 409, game=S1[0]) == "old_server"
    site.load(S2[0])                                          # the clock goes on
    site.play()
    assert site.state()["clock"]["running"]


def test_ac5_a_network_that_hangs_never_holds_the_clock_or_the_board(site):
    """hockey-online takes the connection and says nothing: the send and a code hang, the clock, the goals and the next slot do not."""
    gate, inner, hangs = threading.Event(), site.server.send, []

    def hang(method, url, *a, **k):
        if RESULTS in url or RESULT_LINKS in url:
            hangs.append(url)
            gate.wait(20)
            raise TimeoutError
        return inner(method, url, *a, **k)
    site.app.state.cup_results.device.send = hang
    try:
        site.load(S1[0])
        site.play(), site.over()
        site.goals(S1[0], 1, 0)
        site.send(S1[0])
        asking = threading.Thread(target=lambda: site.c.post("/api/cup/results/code", json={"game": S1[0]}))
        asking.start()
        wait(lambda: hangs)
        t0 = time.monotonic()
        assert site.state()["cup"]["results"][0]["phase"] == "sending"
        site.goals(S1[1], 1, 0)
        site.load(S2[0])
        site.play()
        ticks = site.engine.board.clock.elapsed()
        time.sleep(0.3)
        assert site.engine.board.clock.elapsed() > ticks and site.c.get("/api/cup/results").status_code == 200
        assert site.c.post("/api/clock/stop").status_code == 200
        assert time.monotonic() - t0 < 6 and not gate.is_set()
    finally:
        gate.set()
        asking.join(20)
        site.app.state.cup_results.device.send = inner


def test_ac6_the_other_classes_know_nothing_of_it(site):
    site.load("u15-g1")
    st = site.state()
    assert "results" not in st["cup"] and "cup_results" not in st and st["cup"]["link"]
    for what, body in (("score", {"side": "home", "delta": 1}), ("send", {"home": 1, "away": 0, "teams": {"home": "u15-a1", "away": "u15-a2"}}),
                       ("cancel", {}), ("code", {})):
        assert site.ask(what, 404, game="u15-g1", **body) == "unknown_game"
    time.sleep(0.2)
    assert not [r for r in site.server.requests if r["path"] in (RESULTS, RESULT_LINKS)]
    assert not (site.tmp / "data" / "cup-results.json").exists()

