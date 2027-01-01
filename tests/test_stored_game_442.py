"""#442: a stored real game that is still offered ("Spiel fortsetzen") and a game that has begun on the board are never
replaced without a question, whatever device or route does it. The server's guard (stadionuhr/gameguard.py) answers 409 with a
code and what is at stake; the request that names it in ``confirm`` goes through, and what it gives up stays on the card.

AC4's list of routes is in tests/test_guarded_routes_442.py."""
import json
import threading
import time
from datetime import timedelta

import pytest
from ho_relay_fakes import wait_for
from test_horelay_restart_anchor import QUIET_S, anchors, clock_site, fake, mid_period, synced  # noqa: F401  (fixtures)
from test_practice_save_229 import app, ok, pointer_fails
from test_warmup_420 import T, adopted, mono, rink  # noqa: F401  (fixtures)
from test_warmup_439 import offered
from test_warmup_439 import real_game as rink_game

from stadionuhr.remote.commands import CommandError, Dispatcher


def board_of(c):
    d = c.app_board.export_state()
    return {**d, "pregame": {**d["pregame"], "remaining": None}}    # a countdown runs on


def ask(c, path, body=None, code="stored_game"):
    """The guard's question: 409, its code, and nothing changed on the board."""
    before = board_of(c)
    r = c.post(path, json=body or {})
    assert r.status_code == 409, f"{path} went through unasked: {r.status_code}"
    d = r.json()["detail"]
    assert d["code"] == code and d["confirm"] and d["message"], d
    assert board_of(c) == before, "a refused request changed the board"
    return d


def confirmed(c, path, body=None, code="stored_game"):
    d = ask(c, path, body, code)
    return ok(c, path, {**(body or {}), "confirm": d["confirm"]})


def start(data):
    engine, c = app(data)
    c.app_board, c.answers = engine.board, False         # the 409 is the subject here: nobody answers it unasked
    return engine, c


def play(c, engine, home, guest=0, clock=450.0, names=None):
    """A game under way, stopped at ``clock``, saved. Returns its number."""
    if names:
        for side, name in zip(("home", "guest"), names):
            ok(c, f"/api/team/{side}", {"name": name})
    if c.get("/api/state").json()["pregame"]["active"]:
        ok(c, "/api/pregame/begin")
    ok(c, "/api/score", {"team": "home", "value": home})
    ok(c, "/api/score", {"team": "guest", "value": guest})
    ok(c, "/api/clock", {"seconds": clock})
    engine.autosave(force=True)
    return read(engine)["game_no"]


def read(engine, name="game.json"):
    p = engine.autosave_path.with_name(name)
    return json.loads(p.read_text("utf-8")) if p.exists() else None


def score(d):
    return d and (d["home"]["score"], d["guest"]["score"])


def offer(c):
    r = c.get("/api/game/saved")
    s = r.json() if r.status_code == 200 else None
    return s and (s["home"], s["guest"], s["on_board"])


@pytest.fixture
def stored(tmp_path):
    """The service started again, the interrupted game 2:1 is offered: (engine, client, its number, data folder)."""
    engine, c = start(tmp_path)
    with c:
        no = play(c, engine, 2, 1, names=("EV Nordstadt", "EC Südhafen"))
    engine, c = start(tmp_path)
    with c:
        assert offer(c) == (2, 1, False)
        yield engine, c, no, tmp_path


# ---- AC1: the countdown ----------------------------------------------------------------------------------------------
def test_442_ac1_the_countdown_asks_before_it_replaces_the_offered_game(stored):
    engine, c, no, _ = stored
    d = ask(c, "/api/pregame/start")
    assert (d["game"]["home"], d["game"]["guest"], d["game"]["home_name"]) == (2, 1, "EV Nordstadt")
    engine.autosave(force=True)
    assert score(read(engine)) == (2, 1) and offer(c) == (2, 1, False)
    ok(c, "/api/pregame/start", {"confirm": d["confirm"]})
    engine.autosave(force=True)
    assert score(read(engine)) == (0, 0) and offer(c) == (0, 0, True)
    ok(c, "/api/pregame/pause")                                  # one question, then the countdown is the operator's
    ok(c, "/api/pregame/start")
    ok(c, "/api/pregame/begin")
    ok(c, "/api/clock/start")


@pytest.mark.parametrize("path,body", [
    ("/api/pregame/begin", None), ("/api/clock/start", None), ("/api/clock/toggle", None), ("/api/clock", {"seconds": 300}),
    ("/api/period", {"value": 2}), ("/api/period/next", None), ("/api/period/end", None), ("/api/game/end", None),
    ("/api/intermission", {"minutes": 5})])
def test_442_ac1_every_way_into_another_game_asks_the_same(stored, path, body):
    engine, c, no, _ = stored
    confirmed(c, path, body)
    ok(c, "/api/clock/stop")
    if path == "/api/pregame/begin":
        assert offer(c) == (2, 1, False), "begun and not played yet: the stored game is still there"
        ok(c, "/api/clock/start")                                # and nothing asks a second time
        ok(c, "/api/clock/stop")
    engine.autosave(force=True)
    assert score(read(engine, "game.replaced.json")) == (2, 1)


def test_442_ac1_pause_in_the_automatic_warm_up_asks(rink):  # noqa: F811
    r = rink(50)
    rink_game(r)
    r.client.app_board, r.client.answers = r.b, False
    r.to(T - timedelta(minutes=40))
    adopted(r)
    ok(r.client, "/api/pregame/pause")                           # before the warm-up: it only stops the plan, nothing is lost
    assert offered(r) == (2, 1, False)
    assert r.adopt().status_code == 200
    r.to(T - timedelta(minutes=20))
    d = ask(r.client, "/api/pregame/pause")
    r.run(3)
    assert r.pg["auto"]["phase"] == "warmup" and offered(r) == (2, 1, False)
    r.post("/api/pregame/pause", {"confirm": d["confirm"]})
    r.run(3)
    assert offered(r) == (0, 0, True)


# ---- AC2: other modes, a restart, the linked sheet --------------------------------------------------------------------
@pytest.mark.parametrize("use", [("/api/disco", {"active": True}), ("/api/disco", {"active": True, "kind": "free"}),
                                 ("/api/practice/start", {})])
def test_442_ac2_the_guard_holds_after_another_use_and_a_restart(stored, use):
    engine, c, no, data = stored
    ok(c, *use)                                                  # the stored game stays: nothing to ask
    ok(c, "/api/disco", {"active": False})
    engine.autosave(force=True)
    c.__exit__(None, None, None)
    engine, c = start(data)
    with c:
        assert offer(c) == (2, 1, False)
        ask(c, "/api/pregame/begin")
        ask(c, "/api/clock/start")
        engine.autosave(force=True)
        assert (score(read(engine)), read(engine)["game_no"]) == ((2, 1), no)


def strict(site):
    site.c.app_board, site.c.answers = site.engine.board, False
    return site


def test_442_ac2_no_anchor_of_the_fresh_board_reaches_the_sheet(clock_site, fake):  # noqa: F811
    """Case B as reported: Eisdisco over the running game, a restart, "Spiel beginnen" and Start."""
    site = strict(clock_site)
    link = site.pair("A")
    site.online("A")
    gs = mid_period(site)
    site.ok("/api/score", {"team": "home", "delta": 1})
    wait_for(lambda: anchors(fake, link) and anchors(fake, link)[-1]["gsMs"] == gs, what="the game's anchor")
    site.engine.autosave(force=True)
    confirmed(site.c, "/api/disco", {"active": True}, code="game_begun")
    site.restart()
    strict(site)
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    ask(site.c, "/api/pregame/begin")
    ask(site.c, "/api/clock/start")
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == [], "an anchor of the fresh board went to the sheet of the stored game"
    no = read(site.engine)["game_no"]
    site.ok("/api/game/restore")
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="the resumed game's anchor")
    assert (a["gsMs"], a.get("game", no)) == (gs, no)


# ---- AC3: the copies ----------------------------------------------------------------------------------------------------
def test_442_ac3_what_is_given_up_stays_on_the_card(stored):
    engine, c, no, _ = stored
    confirmed(c, "/api/pregame/begin")
    play(c, engine, 5)
    assert (score(read(engine, "game.replaced.json")), read(engine, "game.replaced.json")["game_no"]) == ((2, 1), no)
    ok(c, "/api/score", {"team": "home", "value": 6})            # not saved yet when the next mode comes
    confirmed(c, "/api/preset", {"key": "DEB_SENIOR"}, code="game_begun")
    assert score(read(engine)) == (6, 0) and offer(c) == (6, 0, False), "as it was, not as it was saved last"
    ok(c, "/api/pregame/begin")                                  # given up with the mode: no second question
    play(c, engine, 1)
    assert score(read(engine, "game.replaced.json")) == (6, 0) and score(read(engine, "game.discarded.json")) == (2, 1)


def test_442_ac3_an_empty_game_never_pushes_a_played_one_out(stored):
    engine, c, no, _ = stored
    s = c.get("/api/game/saved").json()
    c.request("DELETE", "/api/game/saved", json={"id": s["id"], "live": False})
    assert score(read(engine, "game.discarded.json")) == (2, 1)
    for leave in ("reset", "abort", "discard"):
        ok(c, "/api/pregame/start")                              # a warm-up and nothing more: 0:0
        engine.autosave(force=True)
        assert score(read(engine)) == (0, 0)
        if leave == "reset":
            confirmed(c, "/api/reset", code="game_begun")
        elif leave == "abort":
            ok(c, "/api/pregame/begin")
            ok(c, "/api/game/abort")
        else:
            ok(c, "/api/pregame/pause")          # a running countdown is another save at every autosave (#501)
            engine.autosave(force=True)
            s = c.get("/api/game/saved").json()
            r = c.request("DELETE", "/api/game/saved", json={"id": s["id"], "live": True})
            assert r.status_code == 200, r.text
        assert score(read(engine, "game.discarded.json")) == (2, 1), leave
        assert read(engine, "game.replaced.json") is None, leave


def test_442_ac3_the_net_under_the_guard_keeps_a_stored_game_nobody_asked_about(stored):
    """A way to a new game that no guard knows: the save that takes the place moves the played game aside first."""
    engine, c, no, _ = stored
    with engine.board.lock:
        engine.board.begin_game()
        engine.board.set_score("home", 1)
    engine.autosave(force=True)
    assert (score(read(engine)), score(read(engine, "game.replaced.json"))) == ((1, 0), (2, 1))


def test_442_ac3_a_card_that_takes_no_move_never_blocks_the_game(stored, monkeypatch):
    engine, c, no, _ = stored
    monkeypatch.setattr(engine, "_move_locked", lambda *a: False)
    confirmed(c, "/api/pregame/begin")
    play(c, engine, 1)
    ok(c, "/api/clock/start")
    ok(c, "/api/clock/stop")
    assert score(read(engine)) == (1, 0)


# ---- AC4: stale devices and other clients -----------------------------------------------------------------------------------
@pytest.mark.parametrize("path,body", [("/api/preset", {"key": "HOBBY_2X30"}), ("/api/reset", {}), ("/api/disco", {"active": True}),
                                       ("/api/disco", {"active": True, "kind": "training"}), ("/api/game/restore", {})])
def test_442_ac4_a_stale_device_never_takes_a_running_game_away(tmp_path, path, body):
    engine, c = start(tmp_path)
    with c:
        play(c, engine, 3)
        ok(c, "/api/clock/start")
        d = None
        r = c.post(path, json=body)
        assert r.status_code == 409 and (d := r.json()["detail"])["code"] == "game_begun", r.text
        assert engine.board.clock.running and engine.board.home.score == 3 and not engine.disco
        assert d["game"]["home"] == 3
        ok(c, path, {**body, "confirm": d["confirm"]})


def test_442_ac4_a_confirmation_names_the_game_it_was_shown(tmp_path):
    """Two panels: the one still shows the game before, its answer must not take the next game away."""
    engine, c = start(tmp_path)
    with c:
        play(c, engine, 3)
        old = ask(c, "/api/reset", code="game_begun")["confirm"]
        ok(c, "/api/reset", {"confirm": old})
        play(c, engine, 1)
        r = c.post("/api/preset", json={"key": "HOBBY_2X30", "confirm": old})
        assert r.status_code == 409 and r.json()["detail"]["confirm"] != old
        assert engine.board.home.score == 1


def test_442_ac4_a_stale_confirmation_does_not_give_up_another_stored_game(stored):
    engine, c, no, _ = stored
    old = ask(c, "/api/pregame/start")["confirm"]
    ok(c, "/api/game/restore")
    ok(c, "/api/score", {"team": "home", "value": 4})
    engine.autosave(force=True)
    c.__exit__(None, None, None)
    engine, c2 = start(engine.autosave_path.parent)
    with c2:
        r = c2.post("/api/pregame/start", json={"confirm": old})
        assert r.status_code == 409 and r.json()["detail"]["game"]["home"] == 4
        assert score(read(engine)) == (4, 1)


def test_442_ac4_the_state_names_the_game_a_panel_shows(tmp_path):
    engine, c = start(tmp_path)
    with c:
        assert c.get("/api/state").json()["game_token"] is None
        play(c, engine, 3)
        token = c.get("/api/state").json()["game_token"]
        assert token == ask(c, "/api/reset", code="game_begun")["confirm"]
        ok(c, "/api/preset", {"key": "HOBBY_2X30", "confirm": token})      # the panel's own question was the question
        assert c.get("/api/state").json()["game_token"] is None


def test_442_ac4_a_game_under_way_is_never_asked_about_its_own_actions(stored):
    """The timekeeper is never blocked: neither with another game on the card nor after a goal that was taken back."""
    engine, c, no, data = stored
    confirmed(c, "/api/pregame/begin")
    for path, body in (("/api/score", {"team": "home", "delta": 1}), ("/api/score", {"team": "home", "delta": -1})):
        ok(c, path, body)
        engine.autosave(force=True)                              # 1:0 is stored, the board is untouched again
    for path, body in (("/api/clock/start", None), ("/api/clock/stop", None), ("/api/clock", {"seconds": 100}),
                       ("/api/period/next", None), ("/api/clock/toggle", None), ("/api/clock/toggle", None),
                       ("/api/period/end", None), ("/api/intermission", {"minutes": 5}), ("/api/game/end", None)):
        ok(c, path, body)


def test_442_ac4_the_remote_commands_pass_the_same_guard(stored):
    engine, c, no, _ = stored
    remote = Dispatcher(engine)
    for cmd, args in (("start", {}), ("set_clock", {"seconds": 60}), ("stop", {"at_game_time": 60})):
        with pytest.raises(CommandError) as e:
            remote.run(cmd, args)
        assert e.value.code == "stored_game" and e.value.confirm, cmd
    assert engine.board.is_pristine()
    remote.run("stop", {})                                       # a stop takes nothing away
    remote.run("start", {"confirm": e.value.confirm})
    remote.run("stop", {})
    engine.autosave(force=True)
    assert score(read(engine, "game.replaced.json")) == (2, 1)


def test_442_ac4_the_check_and_the_change_are_one_step(stored):
    """"Spiel fortsetzen" on one device and "Spiel beginnen" on another, the stored game confirmed away: whoever is second finds
    the board of the first, so the resumed game is never reset and the new one never loaded over."""
    engine, c, no, _ = stored
    token = ask(c, "/api/pregame/begin")["confirm"]
    gate, out = threading.Barrier(2), {}

    def call(path, body):
        gate.wait(10)
        out[path] = c.post(path, json=body).status_code
    jobs = [threading.Thread(target=call, args=a) for a in (("/api/clock/start", {"confirm": token}), ("/api/game/restore", {}))]
    [j.start() for j in jobs], [j.join(20) for j in jobs]
    assert sorted(out.values()) in ([200, 200], [200, 409]), out
    engine.autosave(force=True)
    games = {score(read(engine)), score(read(engine, "game.replaced.json"))}
    assert (2, 1) in games, "the stored game is on the board or kept"
    assert engine.board.home.score == (2 if out["/api/game/restore"] == 200 else 0)


def test_442_ac4_a_practice_the_card_does_not_end_is_not_replaced(tmp_path, monkeypatch):
    engine, c = start(tmp_path)
    with c:
        ok(c, "/api/practice/start")
        ok(c, "/api/pregame/begin")
        ok(c, "/api/score", {"team": "home", "value": 2})
        token = ask(c, "/api/preset", {"key": "HOBBY_2X30"}, code="game_begun")["confirm"]
        pointer_fails(monkeypatch)
        r = c.post("/api/preset", json={"key": "HOBBY_2X30", "confirm": token})
        assert r.status_code == 503 and r.json()["detail"]["code"] == "journal_error"
        assert engine.board.home.score == 2 and engine.board.preset.key != "HOBBY_2X30"
        monkeypatch.undo()
        ok(c, "/api/preset", {"key": "HOBBY_2X30", "confirm": token})
        assert read(engine, "game.replaced.json") is None, "a practice is no game to keep"


# ---- AC5: the mistaken game -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("restart", [False, True])
def test_442_ac5_the_interrupted_game_comes_back_after_a_mistaken_one(stored, restart):
    engine, c, no, data = stored
    confirmed(c, "/api/pregame/begin")                           # confirmed by mistake
    other = play(c, engine, 0, clock=100.0)
    assert other != no and (score(read(engine)), offer(c)) == ((0, 0), (0, 0, True))
    if restart:
        c.__exit__(None, None, None)
        engine, c = start(data)
        c.__enter__()
        assert offer(c) == (0, 0, False)
        ok(c, "/api/game/restore")
    ok(c, "/api/game/abort")
    s = c.get("/api/game/saved").json()
    assert (s["home"], s["guest"], s["on_board"], s["replaced"]) == (2, 1, False, True)
    ok(c, "/api/game/restore", {"id": s["id"]})
    assert (engine.board.home.score, engine.board.guest.score, round(engine.board.clock.display_seconds())) == (2, 1, 450)
    assert engine.board.export_state()["game_no"] == no, "under its own number (#433)"
    ok(c, "/api/clock/start")
    ok(c, "/api/clock/stop")
    engine.autosave(force=True)
    assert score(read(engine)) == (2, 1) and read(engine, "game.replaced.json") is None
    if restart:
        c.__exit__(None, None, None)


def test_442_ac5_the_replaced_game_can_be_discarded_and_gets_old(clock_site):  # noqa: F811
    site = strict(clock_site)
    mid_period(site)
    site.ok("/api/score", {"team": "home", "value": 2})
    confirmed(site.c, "/api/reset", code="game_begun")
    site.ok("/api/clock/start")                                  # another game begins and goes again
    site.ok("/api/clock/stop")
    site.engine.autosave(force=True)
    site.ok("/api/game/abort")
    s = site.c.get("/api/game/saved").json()
    assert s["replaced"] and s["home"] == 2
    r = site.c.request("DELETE", "/api/game/saved", json={"id": s["id"], "live": False})
    assert r.json() == {"discarded": True, "cleared": False} and offer(site.c) is None
    assert score(read(site.engine, "game.discarded.json")) == (2, 0)
    for _ in range(2):
        mid_period(site)
        site.engine.autosave(force=True)
        confirmed(site.c, "/api/reset", code="game_begun")
    site.c.request("DELETE", "/api/game/saved", json={"id": site.c.get("/api/game/saved").json()["id"], "live": False})
    p = site.engine.autosave_path.with_name("game.replaced.json")
    d = json.loads(p.read_text())
    p.write_text(json.dumps({**d, "saved_at": d["saved_at"] - 5 * 3600}))
    assert offer(site.c) is None and not p.exists(), "older than 4 h"


def test_442_ac5_fortsetzen_resumes_only_the_game_it_shows(stored):
    engine, c, no, _ = stored
    r = c.post("/api/game/restore", json={"id": "0" * 16})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "changed"
    assert engine.board.is_pristine()


def test_442_ac5_a_mistaken_game_that_was_never_saved_takes_nothing_with_it(stored):
    """Begun and aborted before the first autosave: the file still holds the interrupted game, and it stays offered."""
    engine, c, no, _ = stored
    engine.autosave = lambda force=False: False                  # no save of it came through (also not the engine loop's)
    wait_for(lambda: engine._saving is None or engine._saving.done())    # nor one the loop had handed to a thread (#536)
    confirmed(c, "/api/pregame/begin")
    ok(c, "/api/clock/start")
    ok(c, "/api/game/abort")
    assert offer(c) == (2, 1, False) and read(engine)["game_no"] == no


def test_442_ac5_a_practice_in_between_does_not_hide_the_replaced_game(stored):
    engine, c, no, _ = stored
    confirmed(c, "/api/pregame/begin")
    play(c, engine, 0, clock=100.0)
    ok(c, "/api/game/abort")
    ok(c, "/api/practice/start")
    ok(c, "/api/pregame/begin")
    ok(c, "/api/score", {"team": "home", "value": 7})
    ok(c, "/api/game/restore")                                   # as a stored game ends a practice (#229)
    assert engine.board.home.score == 2 and engine.board.export_state()["game_no"] == no


def test_442_ac5_a_hockeyonline_test_is_no_game_to_keep(stored):
    """A test game pushes the stored game aside like any other, and is never kept itself."""
    engine, c, no, _ = stored
    journal = c.app.state.journal
    with engine.board.lock:
        journal.new_game(test="manual-test")
    confirmed(c, "/api/pregame/begin")
    play(c, engine, 9)
    ok(c, "/api/ho/test/end")
    assert offer(c) == (2, 1, False), "that game, not the test's save"
    ok(c, "/api/pregame/begin")                                  # asked once, before the test (#442 g3)
    play(c, engine, 1)
    assert score(read(engine, "game.replaced.json")) == (2, 1)


# ---- the Eisplan ------------------------------------------------------------------------------------------------------------
def test_442_ac4_an_entry_of_the_eisplan_takes_nothing_away_unless_it_is_named(rink):  # noqa: F811
    """Taking an entry over leaves the stored game stored (#420). The panel asks before it anyway: with the stored game named in
    that question "Spiel beginnen" asks nothing more."""
    r = rink(50)
    rink_game(r)
    r.client.app_board, r.client.answers = r.b, False
    r.to(T - timedelta(minutes=20))
    adopted(r)
    r.run(3)
    assert offered(r) == (2, 1, False)
    token = ask(r.client, "/api/pregame/begin")["confirm"]
    assert r.client.get("/api/game/saved").json()["confirm"] == token
    r.post("/api/pregame/reset")                                 # the plan is off; taken over again, the question answered
    e = next(x for x in r.client.get("/api/eisplan", params={"date": "2026-11-28"}).json()["entries"] if x.get("faceoff"))
    ok(r.client, "/api/eisplan/adopt", {"date": "2026-11-28", "start": e["start"], "title": e["title"], "confirm": token})
    assert r.client.get("/api/game/saved").json()["confirm"] is None and offered(r) == (2, 1, False)
    ok(r.client, "/api/pregame/begin")
    ok(r.client, "/api/clock/start")
    r.run(3)
    assert score(read(r.e, "game.replaced.json")) == (2, 1)


def test_442_ac4_an_entry_of_the_eisplan_never_replaces_a_game(rink):  # noqa: F811
    r = rink(50)
    r.feed("Spieltermin: Senioren ESVT - Musterstadt Spielbeginn: 19:30")
    r.post("/api/pregame/begin")
    r.post("/api/score", {"team": "home", "value": 3})
    a = r.adopt()
    assert a.status_code == 409 and a.json()["detail"]["code"] == "not_pregame" and r.b.home.score == 3
