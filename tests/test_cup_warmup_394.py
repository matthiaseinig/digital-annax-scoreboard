"""#394 with the automatic warm-up (#420) and the horn pattern (#424): loading a cup game ends a pending warm-up for good, no
cup game has one, its period end is three blasts, and the stored game and the clock anchors stay as they are. The real server on
strict fake lines with clocks moved by hand (test_warmup_420.py), or against the local fake relay. No test reaches the network."""
import functools
import time
from datetime import timedelta

import pytest
import test_horelay_restart_anchor
import test_warmup_420
from ho_relay_fakes import wait_for
from test_cup_394 import FakeCup
from test_horelay_restart_anchor import QUIET_S, anchors, clock_site, fake, synced  # noqa: F401  (fixtures)
from test_horn_pattern_424 import WireTransport, blasts, end_the_period, frames, quick_horn  # noqa: F401  (fixture)
from test_horn_pattern_424 import settle as wire_settle
from test_prepost import AUTO_HORN, times
from test_warmup_420 import LATER, LONG_HORN, TITLE, T, adopted, mono, rink  # noqa: F401  (fixtures)
from test_warmup_439 import game_file, offered, plan_in

from stadionuhr import cup, server
from stadionuhr.engine import Engine
from stadionuhr.state import Scoreboard


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    for mod in (test_warmup_420, test_horelay_restart_anchor):
        monkeypatch.setattr(mod, "create_app", functools.partial(server.create_app, cup_http=FakeCup()))


def tap(r, path, body):
    """One request whose question is not answered (guard_answer.py answers all others)."""
    c = r.client if isinstance(r, test_warmup_420.Rink) else r.c
    c.answers = False
    try:
        return c.post(path, json=body)
    finally:
        c.answers = True


def load(r, slot="u13-g1", **kw):
    """One tap on the game; every question is answered with yes. Returns (the codes of the questions, the state)."""
    asked, yes = [], []
    while (a := tap(r, "/api/cup/load", {"slot": slot, "confirm": ",".join(yes) or None, **kw})).status_code == 409:
        assert len(asked) < 3, a.text
        asked.append(a.json()["detail"]["code"])
        yes.append(a.json()["detail"]["confirm"])
    assert a.status_code == 200, a.text
    return asked, a.json()


def warmup_file(r):
    return (r.data / "data" / "warmup.json").exists()


def quiet_until_after_the_start(r, slot):
    """From here past the planned start: no countdown by itself, no horn."""
    sounded = len(r.horns())
    while r.wall < T + timedelta(minutes=2):
        r.run(30)
        s = r.client.get("/api/state").json()
        assert (s["pregame"]["auto"], (s.get("cup") or {}).get("slot"), r.b.faceoff_at) == (None, slot, None), r.wall
        assert s["pregame"]["countdown"]["state"] == "ready"
    assert len(r.horns()) == sounded


# ---- a load ends a pending warm-up --------------------------------------------------------------------------------------
@pytest.mark.parametrize("cut", [True, False])
@pytest.mark.parametrize("before,phase", [(35, "before"), (20, "warmup"), (10, "start"), (-5, "over")])
def test_ac13_a_load_ends_the_pending_warm_up_also_when_the_power_goes_at_once(rink, before, phase, cut):  # noqa: F811
    r = rink(40)
    adopted(r)
    r.to(T - timedelta(minutes=before))
    r.run(3)
    assert r.pg["auto"]["phase"] == phase and warmup_file(r)
    got, s = load(r)
    assert (got, s["cup"]["slot"], s["pregame"]["auto"]) == (["confirm_needed"], "u13-g1", None)
    assert not warmup_file(r), "nothing may wait for the next save"
    r.restart(took=4, kill=cut)
    assert not warmup_file(r)
    quiet_until_after_the_start(r, "u13-g1")


def test_ac13_a_load_ends_a_warm_up_that_waits_for_the_time(rink):  # noqa: F811
    r = rink(35)
    adopted(r)
    r.run(3)
    r.stop(kill=True)
    r.synced = False
    r.start()
    assert r.e.sequence_waits()
    assert load(r, "u20-g1")[0] == ["confirm_needed"]
    assert not warmup_file(r) and not r.e.sequence_waits()
    r.synced = True
    assert r.app.state.resume_sequence() is False
    quiet_until_after_the_start(r, "u20-g1")


def refusal(r, slot="u13-g1", code="confirm_needed", **kw):
    a = tap(r, "/api/cup/load", {"slot": slot, **kw})
    assert a.status_code == 409 and a.json()["detail"]["code"] == code, a.text
    return a.json()["detail"]


def test_ac3_the_question_names_the_waiting_game_and_changes_nothing(rink):  # noqa: F811
    """Not confirmed, the warm-up goes on as if nobody had asked: same plan, same file, its horn at T-15."""
    r = rink(40)
    adopted(r)
    r.to(T - timedelta(minutes=35))
    plan, file = r.pg["auto"], (r.data / "data" / "warmup.json").read_bytes()
    no = refusal(r)
    home = r.client.get("/api/state").json()["home"]["name"]
    assert home and no["game"] == {"home": home, "guest": "Musterstadt", "start": int(T.timestamp() * 1000)}
    assert refusal(r, confirm="game:0")["confirm"] == no["confirm"]                # the answer to another question
    assert (r.pg["auto"], (r.data / "data" / "warmup.json").read_bytes()) == (plan, file)
    r.to(T - timedelta(minutes=14))
    assert r.pg["auto"]["phase"] == "start" and r.horns() == [LONG_HORN]
    assert refusal(r)["confirm"] == no["confirm"]                                  # still the same game
    r.client.post("/api/cup/load", json={"slot": "u13-g1", "confirm": no["confirm"]})
    quiet_until_after_the_start(r, "u13-g1")


OTHER = TITLE.replace("Musterstadt", "Andernort")                          # the same start, another guest


@pytest.mark.parametrize("title,guest,later", [(LATER, "Musterstadt", 30), (OTHER, "Andernort", 0)])
def test_ac3_another_warm_up_since_the_question_asks_again(rink, title, guest, later):  # noqa: F811
    r = rink(40, TITLE, title)
    adopted(r)
    no = refusal(r)
    adopted(r, title)
    again = refusal(r, confirm=no["confirm"])
    assert (again["game"]["guest"], again["game"]["start"]) == (guest, no["game"]["start"] + later * 60 * 1000)
    r.post("/api/pregame/begin")                                                   # and played since: it is a game now
    r.post("/api/score", {"team": "home", "delta": 1})
    refusal(r, confirm=again["confirm"], code="game_begun")


@pytest.mark.parametrize("ran", [False, True])
@pytest.mark.parametrize("synced", [True, False])
def test_ac3_a_stored_game_and_a_waiting_warm_up_are_both_asked_about(rink, synced, ran):  # noqa: F811
    """Also after a restart without the time, when the warm-up is only in its file; the clock that comes back meanwhile does not
    ask again: it is the same game."""
    r = rink(60, NO_MODE)
    load(r)
    r.post("/api/pregame/begin")
    r.post("/api/score", {"team": "guest", "delta": 1})
    r.post("/api/clock/start")
    r.run(65)
    r.post("/api/clock/stop")
    r.restart(kill=False)
    r.post("/api/reset")
    r.to(T - timedelta(minutes=20 if ran else 40))
    adopted(r, NO_MODE)
    r.run(3)
    r.synced = synced
    r.restart(kill=True)
    assert (r.pg["auto"] is not None, r.e.sequence_waits()) == (synced, not synced)
    no = refusal(r, "u13-g2")
    assert (no["game"]["guest"], no["game"]["start"]) == ("Musterstadt", int(T.timestamp() * 1000))
    if not synced:
        r.synced = True
        assert r.app.state.resume_sequence() is True and r.pg["auto"]
        assert refusal(r, "u13-g2")["confirm"] == no["confirm"]
    also = refusal(r, "u13-g2", "stored_game", confirm=no["confirm"])
    assert (also["game"]["home_name"], also["game"]["home"], also["game"]["guest"]) == ("ESV Türkheim", 0, 1) and warmup_file(r)
    a = r.client.post("/api/cup/load", json={"slot": "u13-g2", "confirm": f"{no['confirm']},{also['confirm']}"})
    assert a.status_code == 200 and not warmup_file(r) and offered(r) == (0, 1, False)      # still there, not asked about again
    r.restart(kill=True)
    quiet_until_after_the_start(r, "u13-g2")


def test_ac3_a_warm_up_the_operator_has_left_is_not_asked_about(rink):  # noqa: F811
    """Without the time after a restart: any choice ends the wait, so there is nothing left to lose."""
    r = rink(35)
    adopted(r)
    r.run(3)
    r.stop(kill=True)
    r.synced = False
    r.start()
    r.post("/api/pregame/reset")
    assert load(r)[0] == []


def test_ac3_a_game_begun_elsewhere_while_a_warm_up_waits_for_the_time_is_not_lost(rink):  # noqa: F811
    """The yes to the waiting warm-up is none to the game another device begins while the load is on its way."""
    r = rink(35)
    adopted(r)
    r.run(3)
    r.stop(kill=True)
    r.synced = False
    r.start()
    yes, guard = refusal(r)["confirm"], r.e.guard
    real = guard.replaces

    def meanwhile(*a, **kw):
        guard.replaces = real
        r.post("/api/pregame/begin")
        r.post("/api/score", {"team": "home", "delta": 1})
        return real(*a, **kw)
    guard.replaces = meanwhile
    refusal(r, confirm=yes, code="game_begun")
    assert not r.b.pregame_active and "cup" not in r.client.get("/api/state").json()


def test_ac3_a_countdown_by_hand_is_asked_about_as_a_warm_up(rink):  # noqa: F811
    r = rink(60)
    load(r)
    r.post("/api/pregame/start")
    no = refusal(r, "u13-g2")
    assert no["game"] == {"home": "ESV Türkheim", "guest": "EV Pfronten", "start": None}


@pytest.mark.parametrize("how", ["discard", "abort"])
def test_ac13_after_a_load_a_discard_and_a_restart_no_old_warm_up_starts(rink, how):  # noqa: F811
    r = rink(40)
    adopted(r)
    r.to(T - timedelta(minutes=25))
    load(r)
    r.post("/api/pregame/begin")
    r.post("/api/clock/start")
    r.run(5)
    r.post("/api/clock/stop")
    if how == "abort":
        r.post("/api/game/abort")
    else:
        r.restart()
        sid = r.client.get("/api/game/saved").json()["id"]
        a = r.client.request("DELETE", "/api/game/saved", json={"id": sid, "live": False})
        assert (a.status_code, a.json()["discarded"]) == (200, True), a.text
    r.restart(kill=True)
    assert not warmup_file(r) and offered(r) is None
    quiet_until_after_the_start(r, "u13-g1")          # the loaded game at its start again: api_cup.on_start


NO_MODE = "Spieltermin: ESVT - Musterstadt Spielbeginn: 19:30"             # both teams and a planned start, no mode


def test_ac13_an_eisplan_entry_taken_on_a_cup_game_starts_no_warm_up(rink):  # noqa: F811
    """Such an entry names only the teams: the board still carries the cup game, so there is no planned start."""
    r = rink(40, NO_MODE)
    load(r)
    s = adopted(r, NO_MODE)
    assert (s["preset"], s["cup"]["slot"], s["guest"]["name"]) == ("CUP_1X20_RUN", "u13-g1", "Musterstadt")
    quiet_until_after_the_start(r, "u13-g1")
    assert not warmup_file(r)


# ---- and the other way round: the Eisplan game is the later choice -------------------------------------------------------
@pytest.mark.parametrize("title,between", [(TITLE, []), (TITLE, ["/api/reset"]), (NO_MODE, ["/api/reset"])])
def test_ac3_a_game_of_the_eisplan_taken_after_a_cup_game_goes_on_after_a_restart(rink, title, between):  # noqa: F811
    r = rink(40, title)
    load(r)
    for path in between:
        r.post(path)
    key = adopted(r, title)["preset"]
    r.run(3)
    for _ in range(2):
        r.restart(took=4)
        s = r.client.get("/api/state").json()
        assert (s["preset"], "cup" in s, s["guest"]["name"], s["pregame"]["auto"]["phase"]) == (key, False, "Musterstadt", "before")
    r.to(T - timedelta(minutes=14))
    assert r.horns() == [LONG_HORN]
    r.post("/api/pregame/begin")
    r.post("/api/clock/start")


# ---- the board: the countdown by hand (#420) and the horn at the end (#424), as for any game --------------------------------
@pytest.mark.parametrize("key", [*cup.CUP_PRESETS, "U11_TURNIER_GRUPPE", "U11_TURNIER_PLATZ"])
def test_424_a_cup_game_ends_with_three_blasts_and_no_board_horn(quick_horn, key):  # noqa: F811
    t, b = WireTransport(), Scoreboard()
    b.preset_lookup = cup.CUP_PRESETS.get
    b.apply_preset(key)
    e = Engine(t, b, auto_send=True)
    end_the_period(b, e)
    wire_settle(t, 3)
    assert len(blasts(t)) == 3 and AUTO_HORN not in frames(t) and b.phase == "final"
    e.close()


def test_420_the_countdown_by_hand_shows_on_the_board_as_before_any_game(rink):  # noqa: F811
    r, seen = rink(60), []
    for start in (lambda: load(r), lambda: r.post("/api/preset", {"key": "DEB_U15"})):
        start()
        r.run(1)
        r.settle()
        n, h = len(times(r.xp)), len(r.horns())
        r.post("/api/pregame", {"mode": "countdown", "seconds": 90})
        r.post("/api/pregame/start")
        r.run(95)
        r.settle()
        seen.append((times(r.xp)[n:], r.horns()[h:]))
    assert seen[0] == seen[1] and len(seen[0][0]) > 90


# ---- the stored game and the clock anchors after a restart ---------------------------------------------------------------
@pytest.mark.parametrize("key", ["DEB_SENIOR", "DEB_U15"])
@pytest.mark.parametrize("keep", [True, False])
def test_ac3_a_cup_game_continued_after_another_mode_was_picked_is_guarded_again(rink, key, keep):  # noqa: F811
    """The pick left the stored game alone; "Spiel fortsetzen" takes the pick back, also for the restart after it."""
    r = rink(50)
    load(r)
    r.post("/api/pregame/begin")
    r.post("/api/clock/start")
    r.run(65)
    r.post("/api/clock/stop")
    r.restart(kill=False)
    r.post("/api/preset", {"key": key, "keep": keep})
    for _ in range(2):
        assert r.post("/api/game/restore")["cup"]["slot"] == "u13-g1"
        r.restart()
        assert tap(r, "/api/pregame/begin", {}).json()["detail"]["code"] == "stored_game"
    r.post("/api/preset", {"key": "DEB_SENIOR"})                            # and a pick after that counts again
    r.restart()
    r.post("/api/pregame/begin")


def test_ac3_a_pick_after_a_continued_warm_up_counts_also_in_a_new_game(rink):  # noqa: F811
    r = rink(50)
    load(r)
    r.post("/api/pregame/start")
    r.run(3)
    r.restart()
    assert r.post("/api/game/restore")["cup"]["slot"] == "u13-g1"
    r.run(3)
    r.post("/api/reset")
    r.restart()
    assert r.client.get("/api/state").json()["cup"]["slot"] == "u13-g1"
    r.post("/api/preset", {"key": "DEB_U15", "keep": True})
    r.run(3)
    r.restart()
    assert "cup" not in r.client.get("/api/state").json()
    r.post("/api/pregame/begin")


@pytest.mark.parametrize("kill", [True, False])
def test_ac3_a_stored_cup_game_stays_offered_behind_the_warm_up_of_another_game(rink, kill):  # noqa: F811
    r = rink(50)
    load(r)
    r.post("/api/pregame/begin")
    r.post("/api/score", {"team": "home", "delta": 1})
    r.post("/api/clock/start")
    r.run(65)
    r.post("/api/clock/stop")
    r.run(3)
    r.restart()
    stored = game_file(r)
    assert tap(r, "/api/pregame/begin", {}).json()["detail"]["code"] == "stored_game"
    r.to(T - timedelta(minutes=40))
    adopted(r)
    for at, phase in ((-35, "before"), (-25, "warmup"), (-10, "start")):
        r.to(T + timedelta(minutes=at), dt=1)
        r.restart(took=4, kill=kill)
        assert (r.pg["auto"]["phase"], game_file(r), offered(r)) == (phase, stored, (1, 0, False))
    s = r.post("/api/game/restore")
    assert (s["cup"]["slot"], s["preset"], s["home"]["score"], s["pregame"]["auto"]) == ("u13-g1", "CUP_1X20_RUN", 1, None)
    r.run(3)
    assert not warmup_file(r)
    r.restart(kill=kill)
    assert r.pg["auto"] is None and offered(r) == (1, 0, False)
    assert tap(r, "/api/pregame/begin", {}).json()["detail"]["code"] == "stored_game", "the continued cup game is guarded again"
    r.post("/api/disco", {"active": True, "kind": "disco"})
    r.post("/api/disco", {"active": False})
    r.restart(kill=kill)
    assert tap(r, "/api/pregame/begin", {}).json()["detail"]["code"] == "stored_game"


def test_ac3_no_anchor_until_the_stored_cup_game_goes_on(clock_site, fake, monkeypatch):  # noqa: F811
    """The sheet keeps its time behind the fresh board, also behind the automatic warm-up of another game."""
    monkeypatch.setattr(server, "ANCHOR_HOLD_RECHECK_S", 0.1)
    site = clock_site
    load(site)
    link = site.pair("A")
    site.online("A")
    for path, body in (("/api/pregame/begin", {}), ("/api/clock/start", None), ("/api/clock/stop", None), ("/api/clock", {"seconds": 450.0})):
        site.ok(path, body) if body is not None else site.ok(path)
    wait_for(lambda: anchors(fake, link) and abs(anchors(fake, link)[-1]["gsMs"] - 450_000) <= 1000, what="mid-period anchor")
    gs = anchors(fake, link)[-1]["gsMs"]
    before = None
    for step in ("the stored game", "the warm-up of another game", "a restart in it"):
        if step != "the warm-up of another game":
            site.restart()
            site.online("A")
            synced(site, "A")
            before = before or len(anchors(fake, link))
        else:
            plan_in(site, 20)
            time.sleep(2.5)                                                 # longer than the autosave waits
        time.sleep(QUIET_S)
        assert anchors(fake, link)[before:] == [], step
    assert site.ok("/api/game/restore")["cup"]["slot"] == "u13-g1"
    assert wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="anchor after the resume")["gsMs"] == gs


def test_ac3_a_cup_game_back_on_the_board_is_the_clock_of_the_sheet(clock_site, fake):  # noqa: F811
    """Nobody played it: after a restart it stands at its start and its anchor goes out at once, no old warm-up in its place."""
    site = clock_site
    plan_in(site, 20)
    time.sleep(2.5)
    load(site)
    link = site.pair("A")
    site.online("A")
    site.restart()
    site.online("A")
    synced(site, "A")
    before = len(anchors(fake, link))
    s = site.c.get("/api/state").json()
    assert (s["cup"]["slot"], s["pregame"]["auto"]) == ("u13-g1", None)
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    assert wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[-1], what="anchor of the cup game")["running"] is True
