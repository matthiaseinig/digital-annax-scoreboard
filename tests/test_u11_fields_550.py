"""#550: the U11 cup game page with its three fields (Celtics Cup, 29 Dec 2026). The server side of AC1, AC2, AC4 and AC6, and what the
big scoreboard shows during a U11 slot. The panel part (the field rows, no penalties, the period length) is tests/u11_fields_550_check.mjs.

* AC1: the state names the games of the slot on the board, one per field, with both teams (short name, logo) and the score of each.
* AC2: the score of a field is kept per cup game on the card (cup-results.json, stadionuhr/horelay/cup_results.py) and survives a
  restart.
* AC4: one horn at the start, the shift horn as before, three blasts at the end.
* AC6: one call per field and side, +1 or -1, idempotent per request id, operator only: POST /api/cup/fields/{field}/score over HTTP
  today, and the same step without HTTP (``app.state.cup_field_step``). The results page keeps POST /api/cup/results/score.
* AC6, the score from hockey-online (owner rule 2026-12-26, 9.15 cup-live): the absolute score per cup game with hockey-online's rev
  (``CupResults.remote``, ``app.state.cup_score_state``). A rev at or below the last is ignored, a newer one replaces the panel's
  score; ``source`` says ``ho`` or ``panel``.
* The board: only the time during a U11 slot; never a score of a field."""
import json
import time

import pytest
from fastapi.testclient import TestClient
from test_cup_results_476 import G1, TEAMS, Rig
from test_cup_results_app_476 import PHONE, S1, U11Site

from stadionuhr import protocol
from stadionuhr.horelay.cup_results import ResultProblem
from stadionuhr.presets import PRESETS
from stadionuhr.state import Scoreboard

assert TEAMS  # (the rig's teams)


@pytest.fixture
def site(tmp_path):
    s = U11Site(tmp_path)
    yield s
    s.server.reachable = True
    s.stop()


def tap(site, gid, side, delta, rid, status=200):
    r = site.c.post("/api/cup/results/score", json={"game": gid, "side": side, "delta": delta, "request_id": rid})
    assert r.status_code == status, r.text
    return r.json() if status == 200 else r.json()["detail"]["code"]


def begin(site):
    """The game begins as in the hall: "Spiel beginnen", then START at 0:00."""
    for path in ("/api/pregame/begin", "/api/clock/start"):
        r = site.c.post(path, json={})
        assert r.status_code == 200, (path, r.text)


# ---- AC1: the state of the slot on the board -------------------------------------------------------------------------------
@pytest.mark.parametrize("slot,fields", [("u11-g1", ["1", "2", "3"]), ("u11-g28", ["1"])])
def test_ac1_the_state_names_each_field_with_both_teams_and_its_score(site, slot, fields):
    site.load(slot)
    begin(site)
    st = site.state()
    games = st["cup"]["games"]
    assert [g["rink"] for g in games] == fields
    for g in games:
        for s in ("home", "away"):
            assert g[s]["team"]["short"] and "logo" in g[s]["team"]
    tap(site, games[-1]["id"], "away", 1, "ac1-" + slot)
    rows = {r["id"]: (r["home"], r["away"]) for r in site.state()["cup"]["results"]}
    assert list(rows) == [g["id"] for g in games] and rows[games[-1]["id"]] == (0, 1)


# ---- AC2 and AC6: kept per cup game, once per request id -------------------------------------------------------------------
def test_ac2_the_field_scores_are_kept_per_cup_game_and_survive_a_restart(site):
    site.load(S1[0])
    begin(site)
    tap(site, S1[0], "home", 1, "ac2-step-a"), tap(site, S1[0], "home", 1, "ac2-step-b"), tap(site, S1[1], "away", 1, "ac2-step-c")
    tap(site, S1[2], "home", 1, "ac2-step-d"), tap(site, S1[2], "home", -1, "ac2-step-e")
    card = json.loads((site.tmp / "data" / "cup-results.json").read_text("utf-8"))
    assert {g: card["games"][g]["score"] for g in S1 if g in card["games"]} == {
        S1[0]: {"home": 2, "away": 0}, S1[1]: {"home": 0, "away": 1}, S1[2]: {"home": 0, "away": 0}}
    site.restart()
    assert [site.game(g)["score"] for g in S1] == [{"home": 2, "away": 0}, {"home": 0, "away": 1}, {"home": 0, "away": 0}]
    assert [(r["home"], r["away"]) for r in site.state()["cup"]["results"]] == [(2, 0), (0, 1), (0, 0)]


def test_ac6_a_request_id_counts_once_also_after_a_restart(site):
    site.load(S1[0])
    begin(site)
    first = tap(site, S1[1], "home", 1, "phone-f2-0001")
    again = tap(site, S1[1], "home", 1, "phone-f2-0001")            # the phone did not hear the answer and sends it again
    assert site.game(S1[1])["score"] == {"home": 1, "away": 0}
    assert first["slots"][0]["games"][1]["score"] == again["slots"][0]["games"][1]["score"]
    site.restart()                                                    # the answer was lost in a restart of the clock
    tap(site, S1[1], "home", 1, "phone-f2-0001")
    assert site.game(S1[1])["score"] == {"home": 1, "away": 0}
    tap(site, S1[1], "home", 1, "phone-f2-0002")
    assert site.game(S1[1])["score"] == {"home": 2, "away": 0}


def test_ac6_a_request_id_used_for_another_change_is_refused(site):
    site.load(S1[0])
    tap(site, S1[0], "home", 1, "phone-f1-0001")
    assert tap(site, S1[0], "away", 1, "phone-f1-0001", 409) == "request_reused"
    assert tap(site, S1[1], "home", 1, "phone-f1-0001", 409) == "request_reused"
    assert tap(site, S1[0], "home", -1, "phone-f1-0001", 409) == "request_reused"
    assert site.game(S1[0])["score"] == {"home": 1, "away": 0} and site.game(S1[1])["score"] == {"home": 0, "away": 0}


@pytest.mark.parametrize("rid", ["", "short", "x" * 65, "a b c d e f", "<script>", 12345678])
def test_ac6_a_request_id_that_is_not_one_is_refused(site, rid):
    site.load(S1[0])
    r = site.c.post("/api/cup/results/score", json={"game": S1[0], "side": "home", "delta": 1, "request_id": rid})
    assert r.status_code == 422 and site.game(S1[0])["score"] == {"home": 0, "away": 0}


@pytest.mark.parametrize("delta", [2, 0, -2])
def test_ac6_only_one_goal_more_or_less(site, delta):
    site.load(S1[0])
    r = site.c.post("/api/cup/results/score", json={"game": S1[0], "side": "home", "delta": delta, "request_id": "phone-f1-0009"})
    assert r.status_code == 422


def test_ac6_only_an_operator_of_this_panel_changes_a_score(site):
    site.load(S1[0])
    body = {"game": S1[0], "side": "home", "delta": 1, "request_id": "phone-f1-0003"}
    other = TestClient(site.app, client=PHONE)
    assert other.post("/api/cup/results/score", json=body).status_code in (401, 403)
    assert site.c.post("/api/cup/results/score", json=body, headers={"Origin": "https://elsewhere.example"}).status_code == 403
    assert site.game(S1[0])["score"] == {"home": 0, "away": 0}
    tap(site, S1[0], "home", 1, "phone-f1-0003")                      # the id of a refused request is not spent
    assert site.game(S1[0])["score"] == {"home": 1, "away": 0}


def test_ac6_the_store_takes_a_request_once_and_keeps_the_ids_on_the_card(tmp_path):
    rig = Rig(tmp_path)
    rig.r.change(G1, "home", 1, request="phone-f1-0001")
    rig.r.change(G1, "home", 1, request="phone-f1-0001")
    assert rig.r.get(G1)["score"] == {"home": 1, "away": 0}
    with pytest.raises(ResultProblem) as e:
        rig.r.change(G1, "away", 1, request="phone-f1-0001")
    assert e.value.code == "request_reused"
    rig.boot()                                                        # the same card after a restart
    rig.r.change(G1, "home", 1, request="phone-f1-0001")
    assert rig.r.get(G1)["score"] == {"home": 1, "away": 0}
    rig.r.change(G1, "home", 1)                                       # the results page of #476 without an id: as before
    assert rig.r.get(G1)["score"] == {"home": 2, "away": 0}


def test_ac6_the_ids_kept_are_bounded_and_an_old_card_still_reads(tmp_path):
    rig = Rig(tmp_path)
    from stadionuhr.horelay import cup_results as mod
    for i in range(mod.MAX_REQUESTS + 20):
        rig.r.change(G1, "home", 1 if i % 2 == 0 else -1, request=f"phone-f1-{i:06d}")
    card = json.loads(rig.path.read_text("utf-8"))
    assert len(card["requests"]) == mod.MAX_REQUESTS and "phone-f1-000000" not in card["requests"]
    assert set(card) == {"v", "games", "requests"} and card["v"] == 1         # a build before #550 reads "games" alone
    rig.path.write_text(json.dumps({"v": 1, "games": card["games"]}), "utf-8")   # a card of a build before #550
    rig.boot()
    assert rig.r.get(G1)["score"] == {"home": 0, "away": 0}
    rig.path.write_text(json.dumps({"v": 1, "games": card["games"], "requests": {"bad id": ["x"], "phone-f1-1": 7}}), "utf-8")
    rig.boot()                                                        # a damaged list costs the ids, never the scores
    rig.r.change(G1, "home", 1, request="phone-f1-1")
    assert rig.r.get(G1)["score"] == {"home": 1, "away": 0}


# ---- AC6: the seam per field ---------------------------------------------------------------------------------------------------
def field(site, n, side, delta, rid, status=200, **kw):
    r = site.c.post(f"/api/cup/fields/{n}/score", json={"side": side, "delta": delta, "request_id": rid, **kw})
    assert r.status_code == status, r.text
    return r.json() if status == 200 else r.json()["detail"]["code"]


def test_ac6_one_call_per_field_and_side_counts_on_the_game_of_that_field(site):
    site.load(S1[0])
    begin(site)
    got = field(site, "2", "away", 1, "field-2-0001")
    assert got == {"field": "2", "game": S1[1], "home": 0, "away": 1, "phase": "open", "source": "panel"}
    field(site, "2", "away", 1, "field-2-0001")                       # again: counted once
    field(site, "3", "home", 1, "field-3-0001"), field(site, "3", "home", -1, "field-3-0002")
    assert [site.game(g)["score"] for g in S1] == [{"home": 0, "away": 0}, {"home": 0, "away": 1}, {"home": 0, "away": 0}]
    assert field(site, "2", "home", 1, "field-2-0001", 409) == "request_reused"


def test_ac6_a_step_meant_for_the_game_before_never_lands_on_the_next_slot(site):
    site.load(S1[0])
    field(site, "1", "home", 1, "field-1-0001", game=S1[0])
    site.load("u11-g4")                                               # the next slot is on the board now
    assert field(site, "1", "home", 1, "field-1-0002", 409, game=S1[0]) == "other_game"
    assert site.game("u11-g4")["score"] == {"home": 0, "away": 0} and site.game(S1[0])["score"] == {"home": 1, "away": 0}


def test_ac6_a_field_without_a_game_or_without_a_u11_slot_is_refused(site):
    site.load("u11-g28")                                              # 11:27: one game, on field 1
    assert field(site, "2", "home", 1, "field-2-0003", 404) == "unknown_field"
    assert field(site, "9", "home", 1, "field-9-0001", 404) == "unknown_field"
    site.load("u13-g1")
    assert field(site, "1", "home", 1, "field-1-0004", 409) == "no_slot"


def test_ac6_the_field_call_is_for_operators_of_this_panel_only(site):
    site.load(S1[0])
    body = {"side": "home", "delta": 1, "request_id": "field-1-0005"}
    other = TestClient(site.app, client=PHONE)
    assert other.post("/api/cup/fields/1/score", json=body).status_code in (401, 403)
    assert site.c.post("/api/cup/fields/1/score", json=body, headers={"Origin": "https://elsewhere.example"}).status_code == 403
    assert site.game(S1[0])["score"] == {"home": 0, "away": 0}


def test_ac6_the_same_step_runs_without_http(site):
    site.load(S1[0])
    step = site.app.state.cup_field_step                              # the step of a field without HTTP
    assert step("3", "home", 1, "relay-c-0001") == {"field": "3", "game": S1[2], "home": 1, "away": 0, "phase": "open", "source": "panel"}
    step("3", "home", 1, "relay-c-0001")
    with pytest.raises(ResultProblem) as e:
        step("3", "away", 1, "relay-c-0001")
    assert e.value.code == "request_reused" and site.game(S1[2])["score"] == {"home": 1, "away": 0}
    assert [(r["home"], r["away"]) for r in site.state()["cup"]["results"]][2] == (1, 0)


# ---- AC6: the absolute score from hockey-online (9.15 cup-live), a newer rev wins -----------------------------------------------
P = {"home": 2, "away": 1}


def test_ac6_the_score_from_hockeyonline_replaces_the_panels_and_an_old_rev_is_ignored(tmp_path):
    rig = Rig(tmp_path)
    rig.score(G1, 1, 0)                                               # the operator's +/- (live scores off or out of reach)
    assert rig.r.get(G1)["source"] == "panel"
    assert rig.r.remote(G1, P, rev=5) == "applied"
    rec = rig.r.get(G1)
    assert rec["score"] == P and rec["source"] == "ho" and (rec["remote"]["score"], rec["remote"]["rev"]) == (P, 5)
    assert rig.r.remote(G1, {"home": 0, "away": 0}, rev=5) == "stale"           # at the last rev
    assert rig.r.remote(G1, {"home": 0, "away": 0}, rev=4) == "stale"           # below it: late on the way
    assert rig.r.get(G1)["score"] == P
    rig.r.change(G1, "away", 1)                                       # hockey-online stale: the operator goes on from it
    assert rig.r.get(G1)["score"] == {"home": 2, "away": 2} and rig.r.get(G1)["source"] == "panel" and rig.r.phase(G1) == "open"
    assert rig.r.remote(G1, {"home": 3, "away": 1}, rev=6) == "applied"          # the newer state replaces it
    assert rig.r.get(G1)["score"] == {"home": 3, "away": 1} and rig.r.get(G1)["source"] == "ho"


def test_ac6_the_score_from_hockeyonline_is_on_the_card_and_an_old_card_still_reads(tmp_path):
    rig = Rig(tmp_path)
    rig.r.remote(G1, P, rev=7)
    card = json.loads(rig.path.read_text("utf-8"))
    assert card["games"][G1]["remote"]["rev"] == 7 and card["games"][G1]["source"] == "ho"
    rig.boot()
    assert rig.r.get(G1)["source"] == "ho" and rig.r.remote(G1, P, rev=7) == "stale"
    del card["games"][G1]["remote"], card["games"][G1]["source"]      # a card of a build before
    rig.path.write_text(json.dumps(card), "utf-8")
    rig.boot()
    assert rig.r.get(G1)["remote"] is None and rig.r.get(G1)["source"] is None and rig.r.get(G1)["score"] == P
    card["games"][G1].update(remote={"score": {"home": -1, "away": 0}, "rev": "x"}, source="phone")
    rig.path.write_text(json.dumps(card), "utf-8")
    rig.boot()                                                        # a damaged entry is dropped, the game stays
    assert rig.r.get(G1)["remote"] is None and rig.r.get(G1)["source"] is None and rig.r.get(G1)["score"] == P


@pytest.mark.parametrize("score,rev", [({"home": -1, "away": 0}, 1), ({"home": 100, "away": 0}, 1), ({"home": 1}, 1),
                                       ({"home": 1, "away": True}, 1), (P, 0), (P, -3), (P, 1.5), (P, True), (P, "2")])
def test_ac6_a_score_from_hockeyonline_that_is_not_one_is_refused(tmp_path, score, rev):
    rig = Rig(tmp_path)
    with pytest.raises(ResultProblem) as e:
        rig.r.remote(G1, score, rev=rev)
    assert e.value.code == "bad_score" and rig.r.get(G1)["score"] == {"home": 0, "away": 0}


def test_ac6_the_score_from_hockeyonline_waits_while_a_result_is_on_its_way(tmp_path):
    rig = Rig(tmp_path, at="08:10")                                   # after the planned end of the first slot
    rig.server.reachable = False
    rig.score(G1, 3, 2)
    rig.send(G1)
    assert rig.r.remote(G1, P, rev=2) == "busy" and rig.r.get(G1)["score"] == {"home": 3, "away": 2}
    assert rig.r.get(G1)["remote"] is None                            # not taken: the same rev applies once the send is through


def test_ac6_in_the_app_the_score_from_hockeyonline_reaches_the_state_marked_ho(site):
    site.load(S1[0])
    begin(site)
    tap(site, S1[1], "home", 1, "before-live-1")
    assert site.state()["cup"]["results"][1]["source"] == "panel"
    put = site.app.state.cup_score_state                              # what the poller of cup-live will call
    assert put(S1[1], 2, 0, 1) == {"game": S1[1], "home": 2, "away": 0, "phase": "open", "source": "ho", "taken": "applied"}
    assert put(S1[1], 1, 0, 1)["taken"] == "stale"
    row = site.state()["cup"]["results"][1]
    assert (row["home"], row["away"], row["source"]) == (2, 0, "ho") and site.game(S1[1])["source"] == "ho"
    assert put("u11-g4", 1, 1, 1)["taken"] == "applied"               # a game of another slot: kept as well
    assert site.game("u11-g4")["score"] == {"home": 1, "away": 1}
    got = field(site, "2", "home", 1, "after-live-1")                 # the panel after it: source panel again
    assert (got["home"], got["source"]) == (3, "panel")
    with pytest.raises(ResultProblem) as e:
        put("u13-g1", 1, 0, 1)
    assert e.value.code == "unknown_game"


# ---- the board: only the time ----------------------------------------------------------------------------------------------
def test_the_board_shows_only_the_time_during_a_u11_slot_never_a_field_score(site):
    site.load(S1[0])
    begin(site)
    for i, g in enumerate(S1):
        tap(site, g, "home", 1, f"board-{i}-a"), tap(site, g, "away", 1, f"board-{i}-b")
    time.sleep(0.6)                                                   # a few steps of the engine's loop
    sent = site.engine.transport.sent
    scores = {f for f in sent if f[:1] == b"b"}
    assert scores and scores == {protocol.encode_score_blank()}, scores
    st = site.state()
    assert st["home"]["score"] == st["guest"]["score"] == 0 and st["clock"]["running"]
    assert any(f[:1] == b"a" for f in sent)                           # the running time goes out


# ---- AC4: the horns ----------------------------------------------------------------------------------------------------------
def horns(b):
    return [(e["pattern"], e["reason"]) for e in b.drain_events() if e["type"] == "horn"]


@pytest.mark.parametrize("key,minutes", [("U11_TURNIER_GRUPPE", 16), ("U11_TURNIER_PLATZ", 24)])
def test_ac4_one_horn_at_the_start_the_shift_horn_and_three_blasts_at_the_end(key, minutes):
    b = Scoreboard()
    b.start_horn = lambda: True                                       # a U11 slot of the cup on the board (server.py)
    b.apply_preset(key)
    b.drain_events()
    t0 = time.monotonic()
    b.start_clock()
    assert horns(b) == [("short", "start")]
    t = t0
    while t < t0 + minutes * 60 + 2:
        t += 0.5
        b.tick(now=t)
    got = horns(b)
    assert got[:-1] == [("short", "shift")] * (minutes - 1) and got[-1] == ("end", "period_end") and b.phase == "final"


def test_ac4_no_start_horn_when_the_clock_goes_on_mid_game_or_outside_a_u11_slot():
    b = Scoreboard()
    b.start_horn = lambda: True
    b.apply_preset("U11_TURNIER_GRUPPE")
    b.start_clock()
    b.drain_events()
    time.sleep(0.05)
    b.stop_clock()
    b.start_clock()                                                   # a stop for an injury: the game goes on, no horn
    assert horns(b) == []
    other = Scoreboard()                                              # the same mode outside the cup: as before
    other.apply_preset("U11_TURNIER_GRUPPE")
    other.start_clock()
    assert horns(other) == []
    assert PRESETS["U11_TURNIER_GRUPPE"].shift_horn


@pytest.mark.parametrize("slot,horn", [(S1[0], True), ("u13-g1", False)])
def test_ac4_in_the_app_a_u11_slot_starts_with_the_board_horn_and_a_u13_game_does_not(site, slot, horn):
    site.load(slot)
    sent = site.engine.transport.sent
    assert site.c.post("/api/pregame/begin", json={}).status_code == 200
    time.sleep(0.3)
    n = len(sent)
    assert site.c.post("/api/clock/start", json={}).status_code == 200
    time.sleep(0.5)
    assert (protocol.AUTO_HORN in sent[n:]) is horn and site.board.clock.running


def test_ac4_after_neues_spiel_from_a_u11_slot_the_clock_starts_without_the_start_horn(site):
    """"Neues Spiel" from a U11 slot keeps the game time only (api_cup.py), but no cup game is on the board any more: no start horn."""
    site.load(S1[0])
    r = site.c.post("/api/reset", json={})
    assert r.status_code == 200, r.text
    assert site.state().get("time_only") and site.app.state.cup.on_board() is None     # the case: time only, no cup slot
    sent = site.engine.transport.sent
    assert site.c.post("/api/pregame/begin", json={}).status_code == 200
    time.sleep(0.3)
    n = len(sent)
    assert site.c.post("/api/clock/start", json={}).status_code == 200
    time.sleep(0.5)
    assert protocol.AUTO_HORN not in sent[n:] and site.board.clock.running
