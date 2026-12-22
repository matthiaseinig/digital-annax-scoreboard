"""#233, owner: "Wenn ich ein Spiel verwerfe, dann sollte der Spielstand und die Strafen geloescht werden und nur noch die
Uhrzeit angezeigt werden." DELETE /api/game/saved ("Verwerfen") states what the question showed: the saved game's ``id``
and ``live`` (it named the game on the board). Checked under the board lock in the same hold as the change: a game that
went live since, a stored game that changed or a game another removal already took is 409 ``changed`` and nothing
changes. ``live: true``: the game on the board is removed like "Spiel abbrechen" (a running game is aborted first, then
the clear of "Neues Spiel"). ``live: false`` with no game on the board: the file goes and the board shows only the time
of day. Concurrent removals clear once. Roles and origin as before; the test mode and the multi-field mode do not stop
it, as they do not stop the abort."""
import json
import threading
import time

import pytest
from guard_answer import OperatorClient as TestClient
from ho_fakes import PUBLIC_ID, FakeHo, snapshot
from ho_relay_fakes import wait_for
from test_abort_game_233 import journal_lines, last, make, play
from test_idle_clock import Fake

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def no_game(c, engine):
    s = c.get("/api/state").json()
    assert s["phase"] == "game" and s["final_reason"] is None and s["pregame"]["active"]
    assert (s["home"]["score"], s["guest"]["score"]) == (0, 0)
    assert not any(p["remaining"] > 0 for p in s["home"]["penalties"] + s["guest"]["penalties"])
    assert engine.board.is_pristine() and engine.idle_active()
    assert c.get("/api/game/saved").json() is None
    return s


def offer(c) -> dict:
    s = c.get("/api/game/saved").json()
    assert s is not None and isinstance(s["id"], str) and s["id"]
    return s


def discard(c, s: dict | None = None, *, live: bool | None = None, sid: str | None = None):
    """DELETE /api/game/saved as the panel sends it: the id of the game the question showed and whether it was live."""
    body = {"id": sid if sid is not None else (s["id"] if s else None),
            "live": live if live is not None else bool(s and s["on_board"])}
    return c.request("DELETE", "/api/game/saved", json=body)


def epoch_of(c) -> int:
    return c.get("/api/journal").json()["head"]["epoch"]


def restarted_with_a_save(tmp_path):
    """Yesterday's game, autosaved; then a restart: the board is fresh, the save is offered (on_board false)."""
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        assert engine.autosave(force=True)
    return make(tmp_path)


def assert_changed(r, reason: str):
    """409 "changed": a code and a reason for the panel's own text, a German message for API clients."""
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["code"] == "changed" and d["reason"] == reason and "Bitte neu laden" in d["message"]
    if reason == "live":
        assert d["message"] == "Inzwischen läuft ein Spiel. Bitte neu laden."


def saved_paused(c, engine):
    """The live game paused and autosaved: the board is exactly the stored game (what "Verwerfen" live: true needs)."""
    c.post("/api/clock/stop").raise_for_status()
    engine.autosave(force=True)
    assert engine.saved_is_on_board()



def test_discarding_the_live_running_game_removes_it_like_the_abort(tmp_path):
    engine, t, c = make(tmp_path)
    with c:
        play(c)
        saved_paused(c, engine)
        assert c.get("/api/game/saved").json()["on_board"] is True
        epoch = c.get("/api/journal").json()["head"]["epoch"]
        r = discard(c, offer(c))
        assert r.status_code == 200, r.text
        assert r.json() == {"discarded": True, "cleared": True}
        no_game(c, engine)
        old = journal_lines(tmp_path, epoch)
        assert [e["type"] for e in old][-2:] == ["period.end", "game.end"] and old[-1]["body"] == {"reason": "aborted"}
        assert not (tmp_path / "game.json").exists()
        assert json.loads((tmp_path / "game.discarded.json").read_text("utf-8"))["home"]["score"] == 2
        engine.step()
        assert wait_for(lambda: last(t.sent, b"a") == protocol.encode_time_of_day(19, 45)
                        and last(t.sent, b"b") == protocol.encode_score_blank(), what="only the time of day")


def test_discarding_the_live_final_game_writes_no_second_end(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        c.post("/api/game/end").raise_for_status()
        engine.autosave(force=True)
        epoch = c.get("/api/journal").json()["head"]["epoch"]
        assert discard(c, offer(c)).json()["cleared"] is True
        no_game(c, engine)
        ends = [e for e in journal_lines(tmp_path, epoch) if e["type"] == "game.end"]
        assert len(ends) == 1 and ends[0]["body"] == {}              # the game's own end stays the only one


def test_discard_keeps_the_roles_and_the_origin_check(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        saved_paused(c, engine)
        r = c.request("DELETE", "/api/game/saved", json={"id": offer(c)["id"], "live": True},
                      headers={"Origin": "http://evil.example"})
        assert r.status_code == 403
        assert engine.game_on_board() and (tmp_path / "game.json").exists()
    eng2 = Engine(MockTransport(), Scoreboard(), auto_send=False)
    viewer = TestClient(create_app(eng2, "captures", trusted_hosts={"testclient"}, data_dir=tmp_path / "v"),
                        client=("192.168.1.99", 4000))
    with viewer:
        assert viewer.delete("/api/game/saved").status_code in (401, 403)


def test_discard_keeps_the_board_mute(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        saved_paused(c, engine)
        c.post("/api/ho/board-mute", json={"on": True}).raise_for_status()
        engine.autosave(force=True)                                   # the engine's next autosave: the same game
        assert discard(c, offer(c)).json()["cleared"] is True
        assert engine.board_mute is True and c.get("/api/state").json()["board_mute"] is True


def test_discard_in_the_test_mode_clears_the_game_and_sends_nothing(tmp_path):
    engine, t, c = make(tmp_path)
    with c:
        play(c)
        c.post("/api/clock/stop").raise_for_status()                  # the test mode is refused while the clock runs
        engine.autosave(force=True)
        assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        r = c.post("/api/test/enter", json={})
        assert r.status_code == 200, r.text
        engine.autosave(force=True)                                   # the engine's next autosave: the same game
        n = len(t.sent)
        assert discard(c, offer(c)).json()["cleared"] is True
        engine.step()
        no_game(c, engine)
        assert t.sent[n:] == []                                       # only the test page sends
        assert c.post("/api/game/abort").status_code == 409          # nothing runs any more


def test_discard_and_abort_in_the_multi_field_mode(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/clock/start").raise_for_status()
        engine.board.game_events_locked = lambda: True                # multi-field: goals and penalties on the sheet
        saved_paused(c, engine)
        assert discard(c, offer(c)).json()["cleared"] is True
        no_game(c, engine)
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/clock/start").raise_for_status()
        assert c.post("/api/game/abort").status_code == 200
        no_game(c, engine)

def test_two_devices_a_game_started_after_the_question_is_not_discarded(tmp_path):
    """Device 1 shows the card (no game live); device 2 resumes the stored game; device 1 confirms: 409, nothing changes."""
    engine, _t, c = restarted_with_a_save(tmp_path)
    with c:
        s = offer(c)
        assert s["on_board"] is False
        c.post("/api/game/restore").raise_for_status()                 # the other device: "Spiel fortsetzen"
        assert engine.game_on_board()
        epoch, version = epoch_of(c), engine.board.version
        assert_changed(discard(c, s), "live")
        assert engine.board.version == version and epoch_of(c) == epoch
        assert engine.board.home.score == 2 and (tmp_path / "game.json").exists()
        assert not (tmp_path / "game.discarded.json").exists()


def test_a_new_game_before_its_first_autosave_is_not_discarded(tmp_path):
    """The verifier's case on one panel: the card was loaded for yesterday's game B, the operator starts game C without
    resuming, game.json still holds B (C not yet autosaved); "Verwerfen" of B must not clear C."""
    engine, _t, c = restarted_with_a_save(tmp_path)
    with c:
        s = offer(c)
        engine.autosave_path, path = None, engine.autosave_path         # C is not saved yet
        c.post("/api/reset").raise_for_status()
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/clock/start").raise_for_status()
        c.post("/api/score", json={"team": "guest", "value": 5}).raise_for_status()
        engine.autosave_path = path
        assert json.loads((tmp_path / "game.json").read_text("utf-8"))["home"]["score"] == 2   # still B
        epoch = epoch_of(c)
        assert_changed(discard(c, s), "live")
        assert_changed(c.delete("/api/game/saved"), "live")          # a request that states nothing: the same
        st = c.get("/api/state").json()
        assert st["guest"]["score"] == 5 and st["clock"]["running"] and epoch_of(c) == epoch
        assert (tmp_path / "game.json").exists() and not (tmp_path / "game.discarded.json").exists()


def test_a_stored_game_replaced_since_the_question_is_not_discarded(tmp_path):
    engine, _t, c = restarted_with_a_save(tmp_path)
    with c:
        s = offer(c)
        d = json.loads((tmp_path / "game.json").read_text("utf-8"))
        d["guest"]["score"] = 7                                          # another game's save took its place
        (tmp_path / "game.json").write_text(json.dumps(d), "utf-8")
        assert offer(c)["id"] != s["id"]
        assert_changed(discard(c, s), "saved")
        assert (tmp_path / "game.json").exists() and not (tmp_path / "game.discarded.json").exists()


def test_live_true_without_a_game_on_the_board_is_refused(tmp_path):
    engine, _t, c = restarted_with_a_save(tmp_path)
    with c:
        s = offer(c)
        epoch = epoch_of(c)
        assert_changed(discard(c, s, live=True), "gone")
        assert (tmp_path / "game.json").exists() and epoch_of(c) == epoch


# ---- B: no game live: the file goes and the board shows only the time of day -------------------------------------
def test_discarding_a_stored_game_while_no_game_is_live_shows_only_the_time(tmp_path):
    engine, t, c = restarted_with_a_save(tmp_path)
    with c:
        s = offer(c)
        epoch = epoch_of(c)
        engine.step()
        n = len(t.sent)
        r = discard(c, s)
        assert r.status_code == 200, r.text
        assert r.json() == {"discarded": True, "cleared": False}
        assert epoch_of(c) == epoch                                      # the board was already fresh: no new game
        engine.step()                                                    # the board gets its idle frames again
        assert wait_for(lambda: last(t.sent[n:], b"a") == protocol.encode_time_of_day(19, 45)
                        and last(t.sent[n:], b"b") == protocol.encode_score_blank(), what="the idle frames sent again")
        assert not (tmp_path / "game.json").exists() and c.get("/api/game/saved").json() is None
        assert engine.idle_active() and engine.board.is_pristine()


def test_discarding_while_a_fresh_game_was_begun_puts_the_board_back_to_idle(tmp_path):
    """"Spiel beginnen" without a clock start leaves a fresh game that is not live: the board shows 0:0 and the game time.
    Verwerfen then puts it back to the idle state (time of day, score, period and penalties dark)."""
    engine, t, c = restarted_with_a_save(tmp_path)
    with c:
        c.post("/api/pregame/begin").raise_for_status()
        s = offer(c)
        assert s["on_board"] is False and not engine.no_game()
        epoch = epoch_of(c)
        r = discard(c, s)
        assert r.status_code == 200 and r.json() == {"discarded": True, "cleared": False}
        assert engine.no_game() and engine.idle_active()
        assert epoch_of(c) == epoch                                      # back into the pregame: no board reset
        engine.step()
        assert wait_for(lambda: last(t.sent, b"a") == protocol.encode_time_of_day(19, 45)
                        and last(t.sent, b"b") == protocol.encode_score_blank(), what="only the time of day")


def ho_rig(tmp_path):
    """make() with a fake hockey-online, after a restart with yesterday's game stored."""
    fake = FakeHo()

    def build():
        t = MockTransport()
        t.tx_enabled = True
        engine = Engine(t, Scoreboard(), wallclock=Fake().clock())
        return engine, t, TestClient(create_app(engine, "captures", trusted_hosts={"testclient"}, data_dir=tmp_path,
                                                ho_http=fake))
    engine, _t, c = build()
    with c:
        play(c)
        assert engine.autosave(force=True)
    fake.live[PUBLIC_ID] = snapshot()
    return (*build(), fake)


@pytest.mark.parametrize("kind", ["ho_test", "practice"])
def test_discarding_while_a_begun_test_game_is_on_the_board_keeps_the_test_game(tmp_path, kind):
    """A test game (hockey-online test link or Übungsmodus) begun but not started: "Verwerfen" of yesterday's stored game
    puts it back into the pregame, never resets the board, so the test journal, its link and "Testspiel beenden" stay."""
    engine, t, c, _fake = ho_rig(tmp_path)
    with c:
        if kind == "ho_test":
            c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).raise_for_status()
        else:
            c.post("/api/practice/start").raise_for_status()
        c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
        before = c.get("/api/state").json()
        test, epoch = before["journal"]["test"], epoch_of(c)
        assert test and not before["pregame"]["active"]
        r = discard(c, offer(c))
        assert r.status_code == 200 and r.json() == {"discarded": True, "cleared": False}, r.text
        after = c.get("/api/state").json()
        assert after["journal"]["test"] == test and after["ho"] == before["ho"] and epoch_of(c) == epoch
        assert after["pregame"]["active"] and engine.no_game()
        engine.step()
        assert wait_for(lambda: last(t.sent, b"b") == protocol.encode_score_blank(), what="dark score")
        assert c.post("/api/ho/test/end").status_code == 200            # "Testspiel beenden" still works


def test_discarding_in_a_prepared_countdown_pregame_keeps_it(tmp_path):
    """The verifier's case: a hockey-online test link, the warm-up countdown chosen but not started. Nothing of the
    pregame changes (mode, countdown, test journal, link); only the stored game goes."""
    engine, _t, c, _fake = ho_rig(tmp_path)
    with c:
        c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).raise_for_status()
        c.post("/api/pregame", json={"mode": "countdown", "minutes": 15}).raise_for_status()
        before = c.get("/api/state").json()
        epoch = epoch_of(c)
        assert discard(c, offer(c)).status_code == 200
        after = c.get("/api/state").json()
        assert after["pregame"] == before["pregame"] and after["journal"]["test"] == before["journal"]["test"]
        assert after["ho"] == before["ho"] and epoch_of(c) == epoch
        assert not (tmp_path / "game.json").exists()
        assert c.post("/api/ho/test/end").status_code == 200


def test_discarding_while_a_real_linked_game_is_begun_keeps_its_link_and_epoch(tmp_path):
    engine, _t, c, _fake = ho_rig(tmp_path)
    with c:
        c.post("/api/ho/game", json={"ref": PUBLIC_ID}).raise_for_status()
        c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
        before = c.get("/api/state").json()
        assert before["ho"]["linked"] and not before["journal"]["test"]
        epoch = epoch_of(c)
        assert discard(c, offer(c)).status_code == 200
        after = c.get("/api/state").json()
        assert epoch_of(c) == epoch and after["ho"] == before["ho"] and after["pregame"]["active"]


# ---- live: true removes only the stored game itself, never a newer or unsaved one ---------------------------------
def test_an_old_id_never_removes_a_newer_unsaved_game(tmp_path):
    """The verifier's case: game B is stored (id X) and on the board; "Neues Spiel", game C runs, not yet autosaved;
    DELETE {id: X, live: true} matches the file but not the board: 409, C stays."""
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        saved_paused(c, engine)
        old = offer(c)
        engine.autosave_path, path = None, engine.autosave_path         # C is not saved yet
        c.post("/api/reset").raise_for_status()
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/clock/start").raise_for_status()
        c.post("/api/score", json={"team": "guest", "value": 4}).raise_for_status()
        engine.autosave_path = path
        assert offer(c)["id"] == old["id"]                               # the file still holds B
        epoch = epoch_of(c)
        assert_changed(discard(c, old, live=True), "unsaved")
        assert engine.board.guest.score == 4 and epoch_of(c) == epoch and (tmp_path / "game.json").exists()


def test_a_change_since_the_autosave_is_not_removed(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        saved_paused(c, engine)
        s = offer(c)
        engine.autosave_path, path = None, engine.autosave_path
        c.post("/api/score", json={"team": "guest", "value": 3}).raise_for_status()
        engine.autosave_path = path
        assert_changed(discard(c, s), "unsaved")
        assert engine.board.guest.score == 3 and engine.game_on_board()


# ---- "Spiel fortsetzen" never slips between the check of "Verwerfen" and its discard ------------------------------
def test_a_resume_does_not_slip_into_a_discard(tmp_path, monkeypatch):
    engine, _t, c = restarted_with_a_save(tmp_path)
    with c:
        s = offer(c)
        real = engine.discard_saved

        def slow():
            time.sleep(0.3)                                              # between the check and the file move
            return real()
        monkeypatch.setattr(engine, "discard_saved", slow)
        r_discard, r_restore = race(lambda: discard(c, s), lambda: time.sleep(0.1) or c.post("/api/game/restore"))
        assert r_discard.status_code == 200 and r_restore.status_code == 404, (r_discard.text, r_restore.text)
        assert engine.board.is_pristine() and not engine.game_on_board()  # never the resumed game without its file


# ---- D: concurrent removals: one clear, the other one is refused -------------------------------------------------
def race(*calls):
    out = [None] * len(calls)
    bar = threading.Barrier(len(calls))

    def go(i, fn):
        bar.wait()
        out[i] = fn()
    th = [threading.Thread(target=go, args=(i, fn)) for i, fn in enumerate(calls)]
    for x in th:
        x.start()
    for x in th:
        x.join()
    return out


def widen_the_window(engine, monkeypatch):
    """The step between the first look at the board and the removal (the line test end) takes a while: without the
    check in the same hold of the board lock as the change, two removals would both pass and clear twice."""
    real = engine.line_test.end_for_game

    def slow():
        time.sleep(0.3)
        real()
    monkeypatch.setattr(engine.line_test, "end_for_game", slow)


def ends_in(tmp_path, epoch) -> list[dict]:
    return [e for e in journal_lines(tmp_path, epoch) if e["type"] == "game.end"]


@pytest.mark.parametrize("other", ["discard", "abort"])
def test_concurrent_removals_of_the_live_game_clear_once(tmp_path, monkeypatch, other):
    engine, _t, c = make(tmp_path)
    widen_the_window(engine, monkeypatch)
    with c:
        play(c)
        saved_paused(c, engine)
        s = offer(c)
        epoch = epoch_of(c)
        # the abort comes a moment later: it lands between the discard's first look and its removal
        second = (lambda: discard(c, s)) if other == "discard" else (lambda: time.sleep(0.1) or c.post("/api/game/abort"))
        r1, r2 = race(lambda: discard(c, s), second)
        assert sorted([r1.status_code, r2.status_code]) == [200, 409], (r1.text, r2.text)
        assert epoch_of(c) == epoch + 1                                  # one reset, no extra empty epoch
        assert len(ends_in(tmp_path, epoch)) == 1
        assert engine.board.is_pristine() and not (tmp_path / "game.json").exists()
        if r1.status_code == 200:
            assert r1.json()["discarded"] is True and r1.json()["cleared"] is True


def test_concurrent_discards_of_a_stored_game_discard_once(tmp_path):
    engine, _t, c = restarted_with_a_save(tmp_path)
    with c:
        s = offer(c)
        epoch = epoch_of(c)
        r1, r2 = race(lambda: discard(c, s), lambda: discard(c, s))
        codes = sorted([r1.status_code, r2.status_code])
        assert codes == [200, 409], (r1.text, r2.text)
        ok = r1 if r1.status_code == 200 else r2
        assert ok.json() == {"discarded": True, "cleared": False} and epoch_of(c) == epoch
