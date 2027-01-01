"""#233 "Spiel abbrechen" removes the game completely (POST /api/game/abort). The abort of #207 runs first, so everything a
game end reports is written: the journal's period end and game.end {reason: "aborted"} stay in the aborted game's journal
epoch (the history), and the relay outbox takes the period end before anything is cleared. Then the clear of "Neues Spiel"
(/api/reset): a fresh game in its pregame, the board back on the idle frames (time of day, 0:0, empty penalty rows), the
next journal epoch, and the stored game discarded, so the start page offers no "Spiel fortsetzen". 409 as before when no
game runs. The abort and the board reset are one step under the board lock; once the abort is taken the clear always
finishes (a failed step is named in ``warnings``); "Tafel nicht ansteuern" stays as it was."""
import errno
import json
import shutil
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


# ---- #450: the muted board stays dark through the removal, also for a step or the sender in the middle of it ---------
class RemovalGap:
    """A constructed interleaving, no sleep: inside the removal (its thread holds the board lock), at the first instant
    the mute is written once the board reset has begun, an engine step on another thread reads its send decision (then
    waits for the board lock) and the XP sender, held until then, takes the job that waited for the line (frames queued
    before the mute). Both happen there, every run."""

    def __init__(self, engine, monkeypatch):
        self.engine, self.armed, self.fired = engine, False, 0
        self.seen: list[bool] = []                   # the step's send decision in the gap
        self.stepper: threading.Thread | None = None
        self.read = threading.Event()
        self.go = threading.Event()
        cls = type(engine)

        def set_mute(e, v):
            e.__dict__["board_mute"] = v
            if e is engine:
                self.at_gap()
        # the engine's mute, watched: every write of it runs the probe once the removal is armed
        engine.__class__ = type("WatchedEngine", (cls,), {
            "board_mute": property(lambda e: e.__dict__["board_mute"], set_mute)})
        real_sending = cls._sending

        def sending(e):
            v = real_sending(e)
            if threading.current_thread() is self.stepper and not self.read.is_set():
                self.seen.append(v)                  # the step's first read: its decision for this step
                self.read.set()
            return v
        monkeypatch.setattr(engine.__class__, "_sending", sending)
        real_set = journal_module.Journal.set_board_mute

        def journal_set(j, on):
            self.at_gap()                            # the journal's mute: still inside the removal's hold
            return real_set(j, on)
        monkeypatch.setattr(journal_module.Journal, "set_board_mute", journal_set)

    def hold_the_line(self):
        """The XP sender stops on a job that waits for ``go``: what is queued behind it waits for the line."""
        tx, entered = self.engine._tx["xp"], threading.Event()
        self.held = tx.submit([lambda: (entered.set(), self.go.wait(10))[0] and None])
        assert entered.wait(5)
        self.waiting = tx.submit([self.engine._time_frame()[0]] * 2, 0.04)

    def at_gap(self):
        if not self.armed or self.fired:
            return
        self.fired += 1
        self.stepper = threading.Thread(target=self.engine.step, name="step-in-the-gap")
        self.stepper.start()
        assert self.read.wait(5)                     # the step has decided; it waits for the board lock now
        self.go.set()                                # the sender runs in the gap
        assert self.waiting["done"].wait(5)

    def settle(self):
        self.go.set()                                # (never fired: the held job must not block the line)
        if self.stepper is not None:
            self.stepper.join(5)
        tx = self.engine._tx["xp"]
        wait_for(lambda: not tx._jobs and tx.wait_idle(0.5), what="the XP line idle")


def removal_with_gap(engine, t, c, gap, route) -> list[bytes]:
    """A game on the muted board, removed by ``route`` with the step and the sender in the gap (inside ``with c``).
    Returns what reached the board from the mute on."""
    play(c)
    if route == "discard":
        c.post("/api/clock/stop").raise_for_status()
        assert engine.autosave(force=True) and engine.saved_is_on_board()
    gap.hold_the_line()
    c.post("/api/ho/board-mute", json={"on": True}).raise_for_status()
    if route == "discard":
        engine.autosave(force=True)                  # the engine's next autosave: the same game
        saved = c.get("/api/game/saved").json()
    n = len(t.sent)
    gap.armed = True
    if route == "abort":
        r = c.post("/api/game/abort")                # "Spiel abbrechen"
    else:
        r = c.request("DELETE", "/api/game/saved", json={"id": saved["id"], "live": True})   # "Verwerfen"
    gap.armed = False
    assert r.status_code == 200, r.text
    gap.settle()
    engine.step()
    return t.sent[n:]


@pytest.mark.parametrize("route", ["abort", "discard"])
def test_450_ac1_a_muted_board_gets_nothing_from_a_step_or_the_sender_in_the_removal(tmp_path, monkeypatch, route):
    engine, t, c = make(tmp_path)
    gap = RemovalGap(engine, monkeypatch)
    with c:
        sent = removal_with_gap(engine, t, c, gap, route)
        assert gap.fired == 1                         # the step and the sender did run inside the removal
        assert sent == []                             # nothing lit the board, not even for a moment
        assert gap.seen == [False]                    # the step in the gap did not decide to send
        assert engine.board_mute is True and c.get("/api/state").json()["board_mute"] is True


def test_450_ac2_neues_spiel_still_ends_the_mute(tmp_path, monkeypatch):
    engine, t, c = make(tmp_path)
    gap = RemovalGap(engine, monkeypatch)
    with c:
        removal_with_gap(engine, t, c, gap, "abort")
        assert engine.board_mute is True
        s = c.post("/api/reset").json()              # "Neues Spiel"
        assert s["board_mute"] is False and engine.board_mute is False
        n = len(t.sent)
        engine.step()
        assert wait_for(lambda: protocol.encode_time_of_day(19, 45) in t.sent[n:], what="the board lit again")


# ---- #503: the mute is on the card through the removal, a power cut at any point keeps the board dark -------------
def muted_removal(engine, c, route):
    """A game on the board, muted, then removed by ``route`` ("Spiel abbrechen" or "Verwerfen" of the live stored game).
    Returns the answer (inside ``with c``)."""
    play(c)
    c.post("/api/ho/board-mute", json={"on": True}).raise_for_status()
    if route == "abort":
        return c.post("/api/game/abort")
    c.post("/api/clock/stop").raise_for_status()
    assert engine.autosave(force=True) and engine.saved_is_on_board()
    saved = c.get("/api/game/saved").json()
    return c.request("DELETE", "/api/game/saved", json={"id": saved["id"], "live": True})


class PowerCuts:
    """The card as a power cut would leave it, at every point of the removal: the mute lives only in the journal pointer
    (Journal._load), and every pointer save is atomic, so the card holds one of the pointers saved so far. A copy of the
    data folder right after each pointer save is the card of a cut there, before the next step. No sleep, no thread."""

    def __init__(self, card, monkeypatch):
        self.card, self.armed, self.cuts = card, False, []
        real = journal_module.atomic_write_json

        def write(path, data, *a, **k):
            r = real(path, data, *a, **k)
            if self.armed and str(path).endswith("current.json"):
                self.cut()
            return r
        monkeypatch.setattr(journal_module, "atomic_write_json", write)

    def cut(self):
        dst = self.card.parent / f"cut{len(self.cuts)}"
        shutil.copytree(self.card, dst)
        self.cuts.append(dst)


def boot(card):
    """The clock started again on ``card``: the engine's mute, the panel's, and what a step sends to the board."""
    engine, t, c = make(card)
    with c:
        state_mute = c.get("/api/state").json()["board_mute"]
        engine.step()
        return engine.board_mute, state_mute, list(t.sent)


@pytest.mark.parametrize("route", ["abort", "discard"])
def test_503_ac1_a_power_cut_anywhere_in_a_muted_removal_keeps_the_board_dark(tmp_path, monkeypatch, route):
    card = tmp_path / "card"
    card.mkdir()
    engine, _t, c = make(card)
    cuts = PowerCuts(card, monkeypatch)
    with c:
        cuts.armed = True
        r = muted_removal(engine, c, route)
        cuts.armed = False
        assert r.status_code == 200, r.text
        assert engine.board_mute is True and c.get("/api/state").json()["board_mute"] is True
        assert cuts.cuts                               # the removal saved the new epoch's pointer
        cuts.cut()                                     # and a cut after the removal
    epoch = json.loads((card / "journal" / "current.json").read_text("utf-8"))["epoch"]
    epochs = [json.loads((cut / "journal" / "current.json").read_text("utf-8"))["epoch"] for cut in cuts.cuts]
    assert epochs[0] < epoch and epoch in epochs[1:-1]  # cuts before the new epoch, right after its save, and at the end
    for cut in cuts.cuts:
        assert boot(cut) == (True, True, []), cut.name  # muted after the restart, nothing reaches the board


def test_503_ac2_neues_spiel_still_ends_the_mute_on_the_card(tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    engine, _t, c = make(card)
    with c:
        assert muted_removal(engine, c, "abort").json()["board_mute"] is True
        s = c.post("/api/reset").json()                # "Neues Spiel"
        assert s["board_mute"] is False and engine.board_mute is False
    mute, state_mute, sent = boot(card)
    assert (mute, state_mute) == (False, False) and protocol.encode_time_of_day(19, 45) in sent   # lit after a restart too


@pytest.mark.parametrize("route", ["abort", "discard"])
@pytest.mark.parametrize("then", ["disco", "practice"])
def test_503_c1_after_a_muted_removal_the_next_mode_or_practice_ends_the_mute(tmp_path, route, then):
    engine, _t, c = make(tmp_path)
    with c:
        assert muted_removal(engine, c, route).status_code == 200
        assert engine.board_mute is True
        if then == "disco":
            s = c.post("/api/disco", json={"active": True, "kind": "disco"}).json()     # Eisdisco: a new mode
        else:
            s = c.post("/api/practice/start").json()
            assert s["journal"]["test"] == "practice"
        assert s["board_mute"] is False and engine.board_mute is False
        assert c.get("/api/state").json()["board_mute"] is False
    assert boot(tmp_path)[:2] == (False, False)


@pytest.mark.parametrize("route", ["abort", "discard"])
def test_503_c2_a_hook_that_raises_in_the_removal_leaves_engine_and_state_agreeing(tmp_path, monkeypatch, route):
    card = tmp_path / "card"
    card.mkdir()
    engine, _t, c = make(card)
    with c:
        offers, armed = c.app.state.ho_offers, []
        real_new_game = offers.on_new_game

        def on_new_game(*a, **k):
            if armed:
                raise RuntimeError("offer file unreadable")
            return real_new_game(*a, **k)
        monkeypatch.setattr(offers, "on_new_game", on_new_game)
        loose = TestClient(c.app, raise_server_exceptions=False)
        armed.append(True)
        r = muted_removal(engine, loose, route)
        armed.clear()
        assert r.status_code == 200, r.text            # the hook's failure is named, the clear finishes (#515)
        assert [w["code"] for w in r.json()["warnings"]] == ["abort_incomplete"]
        assert engine.board_mute is True                # the board stays dark ...
        assert c.get("/api/state").json()["board_mute"] is True     # ... and the panel says so
    assert boot(card)[:2] == (True, True)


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
