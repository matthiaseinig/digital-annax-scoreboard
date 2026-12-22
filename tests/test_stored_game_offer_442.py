"""#442, the findings of the independent check of PR #453: one function says which game is offered (Engine.offered), and the
question, the anchor hold, the card of the Start page and the age limit all go by it. Numbered as in the check; finding 10 is
tests/test_guarded_routes_442.py, finding 11 tests/test_stored_game_teams_442.py."""
import json
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from ho_relay_fakes import wait_for
from test_horelay_restart_anchor import QUIET_S, anchors, clock_site, fake, mid_period, synced  # noqa: F401  (fixtures)
from test_practice_save_229 import ok
from test_stored_game_442 import ask, confirmed, offer, play, read, score, start, stored, strict  # noqa: F401  (stored: a fixture)

from stadionuhr.engine import FINISHED, RESUMABLE, UNFINISHED, Engine
from stadionuhr.remote.commands import CommandError, Dispatcher
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.wallclock import WallClock


def boot(engine, c, data, cut=False):
    """The service starts again. ``cut``: the power went, nothing is saved at the end."""
    if cut:
        engine.autosave_path = None
    c.__exit__(None, None, None)
    engine, c = start(data)
    c.__enter__()
    return engine, c


def asked(c, path, body=None):
    """Sends what the panel sends; the question is answered with yes. Returns the scores it named, None when nothing was asked."""
    r = c.post(path, json=body or {})
    if r.status_code == 409 and r.json()["detail"].get("confirm"):
        d = r.json()["detail"]
        ok(c, path, {**(body or {}), "confirm": d["confirm"]})
        return d["game"]["home"], d["game"]["guest"]
    assert r.status_code == 200, r.text
    return None


# ---- 1: the kept game is asked about like the stored one
@pytest.mark.parametrize("cut", [False, True])
def test_442_f1_the_kept_game_is_never_given_up_unasked(stored, cut):
    """A (2:1) interrupted, B begun by mistake (its question names A) and aborted: A is offered again, the answer holds (#442 g3),
    so C asks nothing and A stays on the card behind it. D's question names C. A is in the discarded copy."""
    engine, c, no, data = stored
    confirmed(c, "/api/pregame/begin")
    play(c, engine, 5)
    ok(c, "/api/game/abort")
    assert offer(c) == (2, 1, False)
    engine, c = boot(engine, c, data, cut)
    assert c.get("/api/game/saved").json()["confirm"] is None
    ok(c, "/api/pregame/begin")
    play(c, engine, 6)
    assert score(read(engine, "game.replaced.json")) == (2, 1), "A is not lost"
    engine, c = boot(engine, c, data, cut)
    d = ask(c, "/api/pregame/begin")
    assert (d["game"]["home"], d["game"]["guest"]) == (6, 0), "D takes the place of C"
    ok(c, "/api/pregame/begin", {"confirm": d["confirm"]})
    play(c, engine, 7)
    assert [score(read(engine, f)) for f in ("game.json", "game.replaced.json", "game.discarded.json")] == [(7, 0), (6, 0), (2, 1)]
    c.__exit__(None, None, None)


def test_442_f1_the_answer_holds_after_the_next_game(stored):
    """A is offered again after B ended, at no stake: the operator answered for it already (#442 g3), nothing asks again."""
    engine, c, no, _ = stored
    assert asked(c, "/api/pregame/begin") == (2, 1)
    play(c, engine, 1)
    for path in ("/api/clock/start", "/api/clock/stop", "/api/period/next", "/api/game/end"):
        ok(c, path)
    ok(c, "/api/reset")
    assert offer(c) == (2, 1, False)
    assert asked(c, "/api/pregame/begin") is None


# ---- 2: no anchor of another game while one is offered
def linked_game(site, fake):  # noqa: F811
    strict(site)
    link = site.pair("A")
    site.online("A")
    gs = mid_period(site)
    site.ok("/api/score", {"team": "home", "value": 2})
    site.engine.autosave(force=True)
    wait_for(lambda: anchors(fake, link) and anchors(fake, link)[-1]["gsMs"] == gs, what="the game's anchor")
    return link, gs


def mistaken_game(site):
    confirmed(site.c, "/api/reset", code="game_begun")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    site.ok("/api/clock", {"seconds": 1000})         # its own time, so an anchor of 0:00 is the fresh board's
    site.engine.autosave(force=True)


def quiet(fake, link, before):  # noqa: F811
    """No anchor of the fresh board. (The end of the mistaken game may still send that game's own time.)"""
    time.sleep(QUIET_S)
    return 0 not in [a["gsMs"] for a in anchors(fake, link)[before:]]


def test_442_f2_no_anchor_after_the_abort_of_the_mistaken_game(clock_site, fake):  # noqa: F811
    site = clock_site
    link, gs = linked_game(site, fake)
    mistaken_game(site)
    time.sleep(QUIET_S)
    before = len(anchors(fake, link))
    site.ok("/api/game/abort")
    assert offer(site.c) == (2, 0, False)
    assert quiet(fake, link, before), "the fresh board sent its 0:00 to the sheet of the offered game"
    before = len(anchors(fake, link))
    site.ok("/api/game/restore")
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="the resumed game's anchor")
    assert a["gsMs"] == gs


@pytest.mark.parametrize("gone", ["confirmed", "discarded"])
def test_442_f2_no_anchor_after_a_restart_with_the_kept_game(clock_site, fake, gone):  # noqa: F811
    """The kept game holds the anchors after a restart as the stored one does. "Neues Spiel" asked about it already (#442 g3):
    "Spiel beginnen" asks nothing more and ends the hold."""
    site = clock_site
    link, gs = linked_game(site, fake)
    mistaken_game(site)
    site.ok("/api/game/abort")
    site.restart()
    strict(site)
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    assert offer(site.c) == (2, 0, False) and quiet(fake, link, before)
    assert site.c.get("/api/game/saved").json()["confirm"] is None
    if gone == "confirmed":
        site.ok("/api/pregame/begin")
    else:
        sid = site.c.get("/api/game/saved").json()["id"]
        assert site.c.request("DELETE", "/api/game/saved", json={"id": sid, "live": False}).status_code == 200
        site.ok("/api/pregame/begin")
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="the new game's anchor")
    assert a["gsMs"] == 0


def test_442_f2_back_in_the_pregame_the_hold_is_on_again(stored):
    """"Spiel beginnen" ends the hold; "Zurück ins Pregame" and "Verwerfen" take that back, with a game still offered after it."""
    engine, c, no, data = stored
    confirmed(c, "/api/pregame/begin")
    play(c, engine, 5)
    engine, c = boot(engine, c, data)                              # 5:0 is offered, 2:1 is the one it replaced
    held = c.app.state.ho_relay._anchor_hold
    assert held()
    confirmed(c, "/api/pregame/begin")
    assert not held()
    ok(c, "/api/pregame/back")
    assert held(), "back in the pregame: the clock of the fresh board goes out"
    ok(c, "/api/pregame/begin")
    sid = c.get("/api/game/saved").json()["id"]
    assert not held() and c.request("DELETE", "/api/game/saved", json={"id": sid, "live": False}).status_code == 200
    assert offer(c) == (2, 1, False) and held(), "5:0 is discarded, 2:1 is offered: the clock of the fresh board goes out"
    c.__exit__(None, None, None)


# ---- 3: a decided game is over
def finish(c, engine, how):
    """A game of three periods, 3:2 at the end, ended ``how``."""
    play(c, engine, 3, 2 if how in ("button", "horn") else 3)
    ok(c, "/api/period", {"value": 3})
    ok(c, "/api/clock", {"seconds": 0.05})
    if how == "button":
        ok(c, "/api/game/end")
    else:
        ok(c, "/api/period/end")
    if how == "shootout":
        ok(c, "/api/game/shootout")
        ok(c, "/api/shootout/finish", {"winner": "home"})
    if how == "sudden death":
        ok(c, "/api/game/overtime", {"minutes": 5, "sudden_death": True})
        ok(c, "/api/clock/start")
        ok(c, "/api/score", {"team": "home", "delta": 1})
    engine.autosave(force=True)


# the questions from the end of one game to "Spiel beginnen" of the next, as main asked them before #453 (the panel only): the game that is
# still on the board is asked about once, unless "Spiel beenden" ended it
ON_MAIN = {("button", "mode"): 0, ("button", "disco"): 0, ("button", "restart"): 0,
           ("horn", "mode"): 1, ("horn", "disco"): 1, ("horn", "restart"): 0,
           ("shootout", "mode"): 1, ("shootout", "disco"): 1, ("shootout", "restart"): 0,
           ("sudden death", "mode"): 1, ("sudden death", "disco"): 1, ("sudden death", "restart"): 0}


@pytest.mark.parametrize("how,between", list(ON_MAIN))
def test_442_f3_a_game_that_is_over_costs_no_question_more_than_before(tmp_path, how, between):
    engine, c = start(tmp_path)
    c.__enter__()
    ok(c, "/api/preset", {"key": "DEB_SENIOR"})
    finish(c, engine, how)
    n = 0
    if between == "disco":
        n += asked(c, "/api/disco", {"active": True, "kind": "free"}) is not None
        ok(c, "/api/disco", {"active": False})
    if between == "restart":
        engine, c = boot(engine, c, tmp_path)
    n += asked(c, "/api/preset", {"key": "DEB_SENIOR"}) is not None
    assert offer(c) == ((3, 2, False) if how == "horn" else None), "only the game the horn ended can be reopened"
    n += asked(c, "/api/pregame/start") is not None
    n += asked(c, "/api/pregame/begin") is not None
    assert n == ON_MAIN[how, between]
    play(c, engine, 1)
    ok(c, "/api/game/end")
    ok(c, "/api/reset")
    assert offer(c) is None, "a game that is over is not offered after the next one"
    c.__exit__(None, None, None)


def test_442_f3_a_game_the_horn_ended_is_still_there_when_the_kept_one_comes_back(stored):
    """It was offered behind the interrupted game, at no stake: the resume moves it to the discarded copy."""
    engine, c, no, _ = stored
    assert asked(c, "/api/pregame/begin") == (2, 1)
    finish(c, engine, "horn")
    asked(c, "/api/reset")
    assert (score(read(engine)), offer(c)) == ((3, 2), (2, 1, False))
    ok(c, "/api/game/restore")
    assert engine.board.export_state()["game_no"] == no
    assert (score(read(engine)), score(read(engine, "game.discarded.json"))) == ((2, 1), (3, 2))


def test_442_f3_what_the_standing_of_a_game_is():
    def board(**kw):
        b = Scoreboard()
        b.apply_preset("DEB_SENIOR")
        b.begin_game()
        for k, v in kw.items():
            setattr(b, k, v)
        return b
    of = Engine.standing
    assert of(Scoreboard()) == of(board()) == RESUMABLE, "untouched: nothing is lost with it"
    b = board()
    b.set_score("home", 1)
    assert of(b) == UNFINISHED
    b = board(period=3)
    b.end_period()
    assert b.phase == "final" and of(b) == UNFINISHED, "a tie: overtime or the shootout decides it"
    b = board(period=3)
    b.set_score("home", 1)
    b.end_period()
    assert of(b) == RESUMABLE, "the horn can be taken back"
    for end in ("end_game", "abort_game"):
        b = board()
        b.start_clock()
        getattr(b, end)()
        assert of(b) == FINISHED, end


# ---- 4: an empty game hides nothing
@pytest.mark.parametrize("then", ["reset", "restart", "cut", "mode", "disco", "back"])
def test_442_f4_a_countdown_by_mistake_never_hides_the_interrupted_game(stored, then):
    engine, c, no, data = stored
    assert asked(c, "/api/pregame/start") == (2, 1)
    engine.autosave(force=True)
    assert score(read(engine)) == (0, 0)
    if then in ("restart", "cut"):
        engine, c = boot(engine, c, data, then == "cut")
    elif then == "reset":
        ok(c, "/api/pregame/reset")
    elif then == "back":
        ok(c, "/api/pregame/begin")
        ok(c, "/api/pregame/back")
        ok(c, "/api/pregame/reset")
    else:
        confirmed(c, *{"mode": ("/api/preset", {"key": "HOBBY_2X30"}), "disco": ("/api/disco", {"active": True})}[then], code="game_begun")
        ok(c, "/api/disco", {"active": False})
    s = c.get("/api/game/saved").json()
    assert (s["home"], s["guest"], s["on_board"]) == (2, 1, False)
    ok(c, "/api/game/restore", {"id": s["id"]})
    assert engine.board.export_state()["game_no"] == no
    engine.autosave(force=True)
    assert score(read(engine)) == (2, 1) and read(engine, "game.replaced.json") is None
    if then in ("restart", "cut"):
        c.__exit__(None, None, None)


def test_442_f4_a_second_countdown_asks_once(stored):
    """The countdown, "Zurücksetzen" and the countdown again are one next game: one question."""
    engine, c, no, _ = stored
    assert asked(c, "/api/pregame/start") == (2, 1)
    engine.autosave(force=True)
    ok(c, "/api/pregame/reset")
    ok(c, "/api/pregame/start")
    ok(c, "/api/pregame/begin")
    play(c, engine, 1)
    assert score(read(engine, "game.replaced.json")) == (2, 1)


# ---- 5: the remote
def test_442_f5_no_remote_command_touches_a_board_no_game_has_begun_on(stored):
    """Every command of the table in the pregame: refused, asked about, or without any effect."""
    engine, c, no, _ = stored
    remote, b = Dispatcher(engine), engine.board

    def game():                                     # its number is no change: one drawn for nothing is never used again
        with b.lock:
            return {k: v for k, v in b.export_state().items() if k != "game_no"}
    before = game()
    calls = {"start": {}, "stop": {}, "set_clock": {"seconds": 60}, "goal": {"team": "home", "delta": 1},
             "penalty_add": {"team": "home", "minutes": 2, "number": 7},
             "penalty_edit": {"team": "home", "slot": 0, "remaining": 90}, "penalty_clear": {"team": "home", "slot": 0}}
    assert set(calls) == set(remote._table), "a new command: say here what it does in the pregame"
    codes = {}
    for cmd, args in calls.items():
        try:
            remote.run(cmd, args)
            codes[cmd] = "went through"
        except CommandError as e:
            codes[cmd] = e.code or "refused"
        assert game() == before and b.is_pristine(), cmd
    assert codes["start"] == codes["set_clock"] == "stored_game"
    assert "went through" not in {codes[k] for k in ("goal", "penalty_add", "penalty_edit")}
    engine.autosave(force=True)
    assert (score(read(engine)), read(engine)["game_no"]) == ((2, 1), no)


# ---- 6: one hold
def test_442_f6_a_game_begun_during_the_resume_never_swaps_the_files(stored, monkeypatch):
    """At the step of the resume that touches the file, another device begins a game, scores and the autosave runs."""
    engine, c, no, _ = stored
    confirmed(c, "/api/pregame/begin")
    play(c, engine, 5)
    ok(c, "/api/game/abort")
    token = c.get("/api/game/saved").json()["confirm"]
    name = "take_place_locked" if hasattr(engine, "take_place_locked") else "take_back_replaced"
    step, jobs = getattr(engine, name), []

    def other_device():
        c.post("/api/pregame/begin", json={"confirm": token})
        c.post("/api/score", json={"team": "guest", "value": 9})
        engine.autosave(force=True)

    def slow(*a):
        jobs.append(threading.Thread(target=other_device))
        jobs[0].start()
        jobs[0].join(0.5)
        return step(*a)
    monkeypatch.setattr(engine, name, slow)
    c.post("/api/game/restore", json={})
    jobs[0].join(20)
    assert not jobs[0].is_alive()
    ok(c, "/api/score", {"team": "home", "value": 4})
    engine.autosave(force=True)
    files = {n: d["game_no"] for n in ("game.json", "game.replaced.json") if (d := read(engine, n))}
    assert files["game.json"] == engine.board.export_state()["game_no"], "game.json is the game on the board"
    assert no in files.values(), "the interrupted game is in no file any more"


# ---- 7: the age of a save without a trustworthy time
class Clock:
    def __init__(self):
        self.at, self.ok = datetime(2026, 1, 1, tzinfo=timezone.utc), False


def aged(data, clock):
    e = Engine(MockTransport(), Scoreboard(), auto_send=False, autosave_interval_s=0.0,
               wallclock=WallClock(now=lambda: clock.at, synced=lambda: clock.ok, ttl=0))
    from fastapi.testclient import TestClient
    c = TestClient(create_app(e, data / "captures", data_dir=data, trusted_hosts={"testclient"}))
    c.__enter__()
    return e, c


@pytest.mark.parametrize("kept", [False, True])
def test_442_f7_a_save_without_a_synchronised_clock_ages_from_the_first_look_with_one(tmp_path, kept):
    """The Pi starts at a stale time. ``kept``: the same for the game another one replaced."""
    clock = Clock()
    e, c = aged(tmp_path, clock)
    play(c, e, 2, 1)
    if kept:
        confirmed_reset = c.post("/api/reset", json={}).json()["detail"]["confirm"]
        ok(c, "/api/reset", {"confirm": confirmed_reset})
        play(c, e, 1)
        ok(c, "/api/game/abort")
    c.__exit__(None, None, None)
    e, c = aged(tmp_path, clock)
    sid = c.get("/api/game/saved").json()["id"]
    clock.at, clock.ok = datetime(2026, 12, 20, 8, tzinfo=timezone.utc), True       # NTP, however long that was
    s = c.get("/api/game/saved").json()
    assert (s["home"], s["id"]) == (2, sid), "offered for 4 h from now, under the same name"
    c.__exit__(None, None, None)
    clock.at += timedelta(hours=3, minutes=59)
    e, c = aged(tmp_path, clock)                                                    # a restart does not start it again
    assert c.get("/api/game/saved").json()["id"] == sid
    clock.at += timedelta(minutes=2)
    r = c.get("/api/game/saved")
    assert r.status_code == 404 and c.get("/api/game/saved").json() is None and e.offered() is None
    ok(c, "/api/pregame/begin")                                                     # and nothing asks any more
    assert score(read(e, "game.discarded.json")) == (2, 1), "the way back by hand is there"
    c.__exit__(None, None, None)


# ---- 8: a save of v1.9.7
@pytest.mark.parametrize("way", ["abort", "discard"])
def test_442_f8_an_old_save_survives_a_mistaken_game_that_was_never_saved(stored, way):
    """The save has no game number: "the one of the aborted game" must not be guessed."""
    engine, c, no, data = stored
    c.__exit__(None, None, None)
    p = data / "game.json"
    p.write_text(json.dumps({k: v for k, v in json.loads(p.read_text("utf-8")).items() if k != "game_no"}), "utf-8")
    engine, c = start(data)
    with c:
        confirmed(c, "/api/pregame/begin")
        save, engine.autosave = engine.autosave, lambda force=False: False          # no save of it came through
        ok(c, "/api/clock/start")
        if way == "abort":
            ok(c, "/api/game/abort")
        else:
            s = c.get("/api/game/saved").json()
            c.request("DELETE", "/api/game/saved", json={"id": s["id"], "live": True})
            ok(c, "/api/game/abort")
        engine.autosave = save
        assert offer(c) == (2, 1, False)
        ok(c, "/api/game/restore")
        engine.autosave(force=True)
        assert score(read(engine)) == (2, 1) and read(engine)["game_no"] is not None
        ok(c, "/api/game/abort")                                                    # now it is that game's save
        assert offer(c) is None


# ---- 9: one question
def test_442_f9_the_state_names_the_game_from_its_first_moment(stored):
    """The panel asks by itself before a new mode and names the game with ``game_token``: the server must not ask again."""
    engine, c, no, _ = stored
    confirmed(c, "/api/pregame/start")
    token = c.get("/api/state").json()["game_token"]                                # no autosave has run
    assert token
    ok(c, "/api/preset", {"key": "HOBBY_2X30", "confirm": token})
    assert asked(c, "/api/clock/start") is None, "the interrupted game was given up for this one already"
    ok(c, "/api/clock/stop")
    token = c.get("/api/state").json()["game_token"]
    ok(c, "/api/reset", {"confirm": token})
