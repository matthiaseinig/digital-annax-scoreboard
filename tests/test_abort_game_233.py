"""#233 "Spiel abbrechen" removes the game completely (POST /api/game/abort). The abort of #207 runs first, so everything a
game end reports is written: the journal's period end and game.end {reason: "aborted"} stay in the aborted game's journal
epoch (the history), and the relay outbox takes the period end before anything is cleared. Then the clear of "Neues Spiel"
(/api/reset): a fresh game in its pregame, the board back on the idle frames (time of day, 0:0, empty penalty rows), the
next journal epoch, and the stored game discarded, so the start page offers no "Spiel fortsetzen". 409 as before when no
game runs. The abort and the board reset are one step under the board lock; once the abort is taken the clear always
finishes (a failed step is named in ``warnings``); "Tafel nicht ansteuern" stays as it was."""
import errno
import json
import threading

from guard_answer import OperatorClient as TestClient
from ho_relay_fakes import FakeRelay, wait_for
from test_idle_clock import Fake
from test_multi_field_wiring import Site, three_fields

import pytest

from stadionuhr import journal as journal_module
from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.history import local_rows
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def make(tmp_path):
    t = MockTransport()
    t.tx_enabled = True
    engine = Engine(t, Scoreboard(), wallclock=Fake().clock())
    app = create_app(engine, "captures", trusted_hosts={"testclient"}, data_dir=tmp_path)
    return engine, t, TestClient(app)


def play(c):
    """A running game with a score and a penalty, autosaved (game.json holds it)."""
    c.post("/api/pregame/begin").raise_for_status()
    c.post("/api/clock/start").raise_for_status()
    c.post("/api/score", json={"team": "home", "value": 2}).raise_for_status()
    c.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": 17}).raise_for_status()


def journal_lines(tmp_path, epoch) -> list[dict]:
    return [json.loads(x) for x in (tmp_path / "journal" / f"{epoch}.jsonl").read_text("utf-8").splitlines()]


def last(frames, prefix: bytes) -> bytes | None:
    return next((f for f in reversed(frames) if f[:1] == prefix), None)


# ---- the route: the board, the state, the stored game -----------------------------------------------------------
def test_after_the_abort_get_state_has_no_game(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        r = c.post("/api/game/abort")
        assert r.status_code == 200, r.text
        assert r.json()["phase"] == "game" and r.json()["final_reason"] is None     # the answer is the cleared board
        s = c.get("/api/state").json()
        assert s["phase"] == "game" and s["final_reason"] is None and s["pregame"]["active"]
        assert s["period"] == 1 and (s["home"]["score"], s["guest"]["score"]) == (0, 0)
        assert not s["clock"]["running"] and s["clock"]["elapsed"] == 0
        assert not any(p["remaining"] > 0 for p in s["home"]["penalties"] + s["guest"]["penalties"])
        assert s["idle_clock"]["active"] is True
        assert engine.board.is_pristine() and not engine.game_on_board()


def test_after_the_abort_the_board_sends_the_idle_frames(tmp_path):
    engine, t, c = make(tmp_path)
    with c:
        play(c)
        engine.step()
        wait_for(lambda: protocol.encode_score(2, 0, 1) in t.sent, what="the game on the board")
        c.post("/api/game/abort").raise_for_status()
        engine.step()
        # as after "Neues Spiel": only the time of day, score and period dark (owner decision 2026-12-08)
        assert wait_for(lambda: last(t.sent, b"a") == protocol.encode_time_of_day(19, 45)
                        and last(t.sent, b"b") == protocol.encode_score_blank(), what="the idle frames after the abort")
        assert engine._time_frame()[1] == "idle"
        assert engine._pen_frames() == tuple(protocol.encode_penalties(n, "", "") for n in ("home", "guest"))
        # the same frames as the existing full reset leaves
        c.post("/api/reset").raise_for_status()
        assert engine._time_frame()[0] == protocol.encode_time_of_day(19, 45)


def test_after_the_abort_no_saved_game_is_offered(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        assert engine.autosave(force=True)
        assert c.get("/api/game/saved").json()["on_board"] is True
        c.post("/api/game/abort").raise_for_status()
        r = c.get("/api/game/saved")
        assert r.status_code == 200 and r.json() is None                    # no "Spiel fortsetzen" card
        assert not (tmp_path / "game.json").exists()
        kept = json.loads((tmp_path / "game.discarded.json").read_text("utf-8"))
        assert kept["home"]["score"] == 2                                   # "Verwerfen": the way back stays manual
        assert c.post("/api/game/restore").status_code == 404
        assert not engine.autosave(force=True)                              # the fresh board is nothing to save
        assert not (tmp_path / "game.json").exists()


def test_after_the_abort_the_history_keeps_the_entry(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        epoch = c.get("/api/journal").json()["head"]["epoch"]
        c.post("/api/game/abort").raise_for_status()
        old = journal_lines(tmp_path, epoch)
        assert [e["type"] for e in old][-2:] == ["period.end", "game.end"]
        assert old[-1]["body"] == {"reason": "aborted"}
        ends = [r for r in local_rows(old, 1200) if r["kind"] == "end"]
        assert len(ends) == 1 and ends[0]["reason"] == "aborted"
        assert {"period.start", "score.set", "penalty.start"} <= {e["type"] for e in old}   # the game's rows stay with it
        head = c.get("/api/journal").json()
        assert head["head"]["epoch"] > epoch and head["entries"] == []      # the next game starts a new epoch
        assert [r for r in c.get("/api/history").json()["rows"] if r["source"] == "local"] == []


def test_abort_is_still_refused_when_no_game_runs(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        assert c.post("/api/game/abort").status_code == 409                 # fresh game: pregame
        play(c)
        engine.autosave(force=True)
        c.post("/api/game/abort").raise_for_status()
        epoch = c.get("/api/journal").json()["head"]["epoch"]
        r = c.post("/api/game/abort")
        assert r.status_code == 409                                         # the aborted game is gone: nothing runs
        assert c.get("/api/journal").json()["head"]["epoch"] == epoch       # a refused abort clears nothing
        assert (tmp_path / "game.discarded.json").exists()


def test_a_refused_abort_keeps_the_stored_game_and_the_final(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        c.post("/api/game/end").raise_for_status()
        engine.autosave(force=True)
        assert c.post("/api/game/abort").status_code == 409                 # already over
        assert c.get("/api/state").json()["final_reason"] == "end_game"
        assert (tmp_path / "game.json").exists()


def test_no_engine_step_sees_the_aborted_final(tmp_path):
    """Abort and reset under one hold of the board lock: a thread that waits for the lock right after the abort (the
    engine step, a state broadcast, the relay's clock sample) gets it only once the board is fresh again."""
    engine, _t, c = make(tmp_path)
    b, seen, blocked = engine.board, [], []
    orig = b.abort_game

    def spy():
        orig()
        def look():
            with b.lock:
                seen.append((b.phase, b.final_reason, b.pregame_active))
        th = threading.Thread(target=look)
        th.start()
        th.join(0.3)
        blocked.append(th.is_alive())
    with c:
        play(c)
        b.abort_game = spy
        c.post("/api/game/abort").raise_for_status()
        wait_for(lambda: seen, what="the waiting reader")
    assert blocked == [True]                            # it waited ...
    assert seen == [("game", None, True)]               # ... and saw the fresh game, never the aborted final


def _pointer_fails(monkeypatch):
    """Every journal pointer save fails (the card takes nothing): a test game cannot end its journal."""
    real = journal_module.atomic_write_json

    def fake(path, data, *a, **k):
        if str(path).endswith("current.json"):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(path, data, *a, **k)
    monkeypatch.setattr(journal_module, "atomic_write_json", fake)


def test_the_clear_finishes_when_the_test_game_cannot_end(tmp_path, monkeypatch):
    engine, _t, c = make(tmp_path)
    with c:
        assert c.post("/api/practice/start").json()["journal"]["test"] == "practice"
        play(c)
        engine.autosave(force=True)
        _pointer_fails(monkeypatch)
        r = c.post("/api/game/abort")
        assert r.status_code == 200, r.text                                    # the game is gone all the same
        s = r.json()
        assert [w["code"] for w in s["warnings"]] == ["journal_error"] and s["warnings"][0]["message"]
        assert s["phase"] == "game" and s["final_reason"] is None and s["pregame"]["active"]
        assert engine.board.is_pristine() and engine.idle_active()
        assert c.get("/api/game/saved").json() is None and not (tmp_path / "game.json").exists()
        assert s["journal"]["test"] == "practice"                             # the test keeps its journal (the card)
        assert c.post("/api/game/abort").status_code == 409                    # nothing runs any more
        monkeypatch.undo()
        assert c.post("/api/ho/test/end").json()["journal"]["test"] is None    # ends once the card takes it


def test_any_failing_step_of_the_clear_is_named_and_the_rest_runs(tmp_path, monkeypatch):
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        engine.autosave(force=True)
        ho = c.app.state.ho

        def broken():
            raise RuntimeError("unlink failed")
        monkeypatch.setattr(ho, "unlink", broken)
        r = c.post("/api/game/abort")
        assert r.status_code == 200, r.text
        assert [w["code"] for w in r.json()["warnings"]] == ["abort_incomplete"]
        assert engine.board.is_pristine() and not (tmp_path / "game.json").exists()


def test_a_clean_abort_has_no_warnings(tmp_path):
    _engine, _t, c = make(tmp_path)
    with c:
        play(c)
        assert "warnings" not in c.post("/api/game/abort").json()


def test_the_abort_keeps_the_board_mute(tmp_path):
    engine, t, c = make(tmp_path)
    with c:
        play(c)
        c.post("/api/ho/board-mute", json={"on": True}).raise_for_status()
        n = len(t.sent)
        s = c.post("/api/game/abort").json()
        assert s["board_mute"] is True and engine.board_mute is True         # the board stays dark
        engine.step()
        assert t.sent[n:] == []                                               # nothing lights it up
        assert c.post("/api/reset").json()["board_mute"] is False            # "Neues Spiel" ends it, as before


def test_an_unmuted_board_stays_unmuted(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        play(c)
        assert c.post("/api/game/abort").json()["board_mute"] is False and engine.board_mute is False


# ---- hockey-online: the relay gets the period end of the aborted game -------------------------------------------
@pytest.fixture
def fake():
    relay = FakeRelay()
    yield relay
    relay.close()


@pytest.fixture
def site(tmp_path, fake):
    s = Site(tmp_path, fake)
    yield s
    s.stop()


def _journal_ids(site, epoch, type_) -> list[str]:
    return [e["id"] for e in journal_lines(site.tmp_path / "data", epoch) if e["type"] == type_]


def test_the_relay_gets_the_period_end_of_the_aborted_game(site, fake):
    link = site.pair("A")
    site.online("A")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    epoch = site.c.get("/api/journal").json()["head"]["epoch"]
    wait_for(lambda: [e["type"] for e in fake.stored(link)] == ["period.start"], what="period.start stored")
    site.ok("/api/game/abort")
    s = wait_for(lambda: len(fake.stored(link)) == 2 and fake.stored(link), what="the aborted game's period end stored")
    assert [e["type"] for e in s] == ["period.start", "period.end"]
    assert s[1]["id"] == _journal_ids(site, epoch, "period.end")[0]     # the journal's own entry, in order
    assert site.c.get("/api/state").json()["final_reason"] is None
    # the next game goes on in the relay's next epoch, after the aborted game's end
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    s = wait_for(lambda: len(fake.stored(link)) == 3 and fake.stored(link), what="the next game's start stored")
    assert [e["type"] for e in s] == ["period.start", "period.end", "period.start"]
    assert s[2]["epoch"] > s[1]["epoch"]


def test_the_relay_gets_the_period_end_offline_too_once_back(site, fake):
    link = site.pair("A")
    site.online("A")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    wait_for(lambda: len(fake.stored(link)) == 1, what="period.start stored")
    fake.offline(link)
    site.ok("/api/game/abort")
    queued = site.fields.relay("A").outbox.entries()
    assert [e["type"] for e in queued] == ["period.start", "period.end"]     # in the outbox before the clear
    fake.offline(link, False)
    s = wait_for(lambda: len(fake.stored(link)) == 2 and fake.stored(link), what="period end after the reconnect")
    assert [e["type"] for e in s] == ["period.start", "period.end"]


def test_multi_field_every_field_gets_the_period_end(site, fake):
    ids = three_fields(site)
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    for link in ids.values():
        wait_for(lambda link=link: len(fake.stored(link)) == 1, what="period.start on every field")
    site.ok("/api/game/abort")
    for f, link in ids.items():
        s = wait_for(lambda link=link: len(fake.stored(link)) == 2 and fake.stored(link), what=f"field {f} period end")
        assert [e["type"] for e in s] == ["period.start", "period.end"]
    assert site.c.get("/api/state").json()["final_reason"] is None
