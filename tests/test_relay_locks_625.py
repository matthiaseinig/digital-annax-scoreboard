"""#625, #597: the apart hold of a game info and of callers that hold the board lock.

- #625 AC1: a ``resumed()`` that runs while ``_on_game_info`` handles a game info keeps its new hold.
- #625 AC2: a caller that holds the board lock (server.py game-info hooks, ``_take``, ``left_apart``) asks no config or outbox
  file for the apart look; a hold the host's next game ends is over all the same.
- #597 AC2: a game info waits for no outbox write under the board lock, and writes the outbox with the board lock free."""
import threading

import pytest
from test_horelay_restart_anchor import QUIET_S
from test_relay_apart_lock_605_597 import Read
from test_sampler_lock_533 import LIMIT, apart_relay, board_wait_during_a_write, gated_write

from stadionuhr import config as config_mod
from stadionuhr.engine import Engine
from stadionuhr.horelay import outbox as outbox_mod
from stadionuhr.horelay.outbox import Outbox
from stadionuhr.horelay.ulid import new_entry_id


def test_625_ac1_a_resume_while_a_game_info_is_handled_keeps_its_new_hold(tmp_path, monkeypatch):
    """The game info names the sheet of held game 7 again; just as the hold is about to end, "Spiel fortsetzen" brings game 8 back
    on another thread, held apart too: that hold stays."""
    relay, _config, board = apart_relay(tmp_path)
    relay._journal = Read()
    relay.outbox.note_sheet(7, "S1")
    real, other = relay.outbox.sheet_of, []

    def resume():
        with board.lock:
            relay._journal.game = 8
            relay.resumed()

    def sheet_of(n):
        out = real(n)
        if n == 7 and not other:
            other.append(threading.Thread(target=resume, daemon=True))
            other[0].start()
            other[0].join(QUIET_S)                  # it resumes now, or waits for the board lock this thread holds
        return out
    monkeypatch.setattr(relay.outbox, "sheet_of", sheet_of)
    relay._on_game_info({"t": "game-info", "game": "S1"})
    other[0].join(LIMIT)
    assert not other[0].is_alive()
    assert relay._apart == 8 and relay.apart(), "the hold of the game resumed meanwhile was lost"


class AfterTheStep:
    """The board lock, with ``then`` run once, right after the next outermost release: the first moment another thread can have
    it after the step that held it."""

    def __init__(self, real, then):
        self.real, self.then = real, then

    def acquire(self, *a, **k):
        return self.real.acquire(*a, **k)

    def release(self):
        self.real.release()
        then = self.then
        if then is not None and not self.real._is_owned():
            self.then = None
            then()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *_exc):
        self.release()

    def _is_owned(self):
        return self.real._is_owned()


def test_625_ac1_a_resume_right_after_the_game_infos_step_keeps_its_new_hold(tmp_path):
    """The hold ends inside the locked step that decided it: "Spiel fortsetzen" that gets the board lock next is not undone."""
    relay, _config, board = apart_relay(tmp_path)
    relay._journal = Read()
    relay.outbox.note_sheet(7, "S1")

    def resume():
        with board.lock:
            relay._journal.game = 8
            relay.resumed()
    board.lock = lock = AfterTheStep(board.lock, resume)
    relay._on_game_info({"t": "game-info", "game": "S1"})
    assert lock.then is None, "the game info took no board lock"
    assert relay._apart == 8 and relay.apart(), "the hold of the game resumed meanwhile was lost"


def period_start(epoch=7, seq=1):
    """Game 7's journal line of a period start."""
    return {"id": new_entry_id().replace("su_", "suj_"), "epoch": epoch, "seq": seq, "game": 7, "type": "period.start",
            "period": 1, "gs": 0, "body": {"period": 1}}


@pytest.mark.parametrize("change", ["host mode", "pairing"])
def test_625_ac2_an_entry_taken_right_after_the_step_that_ends_the_hold_is_not_refused(tmp_path, monkeypatch, change):
    """The host's next game (or the link made anew) makes held game 7 the sheet's. The journal takes its period start as soon as
    the board lock is free again: it is not refused as apart. Meanwhile a config write holds the config lock (host mode)."""
    relay, config, board = apart_relay(tmp_path)
    relay._journal = Read()
    relay._journal.local_entry = lambda e: False
    entry = period_start()

    def take():
        with board.lock:
            relay._take(entry)
    go = threading.Event()
    if change == "host mode":
        relay.outbox.on_host_mode("live", pi_game=relay._pi_game)
        relay._on_host_mode("final")
        writing, go = gated_write(monkeypatch, config_mod)
        writer = threading.Thread(target=config.set, args=("language", "de"), daemon=True)
        writer.start()
        assert writing.wait(LIMIT)
        step = lambda: relay._on_host_mode("pregame")                 # noqa: E731
    else:
        step = lambda: relay._adopt({"linkId": "b" * 22, "piToken": "u" * 43, "wsPath": "/api/tk/v1/ws"}, relay.base)  # noqa: E731
    board.lock = lock = AfterTheStep(board.lock, take)
    t = threading.Thread(target=step, daemon=True)
    try:
        t.start()
        t.join(LIMIT)
        assert not t.is_alive(), "the step waited for the config write"
    finally:
        go.set()
        t.join(LIMIT)
    assert lock.then is None, "the step took no board lock"
    got = relay.outbox.entry(entry["id"])
    assert got is not None and got["code"] != "apart", got


def test_625_ac2_apart_under_the_board_lock_asks_no_file(tmp_path, monkeypatch):
    relay, config, board = apart_relay(tmp_path)
    asked = []
    for owner, name in ((config, "get"), (relay.outbox, "get"), (relay.outbox, "holds_game"), (relay.outbox, "stayed")):
        real = getattr(owner, name)
        monkeypatch.setattr(owner, name, lambda *a, _r=real, _n=name, **k: (asked.append(_n), _r(*a, **k))[1])
    with board.lock:
        assert relay.apart()
        assert not relay.left_apart()
        relay._journal.game = 8                     # "Neues Spiel": the journal alone ends the hold
        assert relay.left_apart() and not relay.apart()
    assert asked == []


def test_625_ac2_the_hosts_next_game_ends_the_hold_for_a_caller_under_the_board_lock(tmp_path):
    """The files end the hold at the host's next game: a journal entry taken right after it (``_take``, under the board lock,
    where no file is asked) is the sheet's."""
    relay, _config, board = apart_relay(tmp_path)
    relay._journal = Read()
    relay.outbox.on_host_mode("live", pi_game=relay._pi_game)
    relay._on_host_mode("final")
    relay._on_host_mode("pregame")
    with board.lock:
        assert not relay.apart()


@pytest.mark.parametrize("skip", [0, 1])
def test_597_ac2_the_game_info_never_waits_for_an_outbox_write_under_the_board_lock(tmp_path, monkeypatch, skip):
    relay, _config, board = apart_relay(tmp_path)
    relay._journal = Read()
    relay.outbox.on_sheet("S1")
    done = []

    def game_info():
        relay._on_game_info({"t": "game-info", "game": "S2"})
        done.append(True)
    relay._sample_once = game_info                  # the thread the helper watches
    got, waited = board_wait_during_a_write(relay, board, relay.outbox, monkeypatch, outbox_mod,
                                            lambda: relay.outbox.set_last_stop(1), skip=skip)
    assert got, f"the board lock was held across an outbox write: waited {waited * 1000:.0f} ms"
    assert done and relay.apart()
    assert Outbox(relay.outbox.path).get("sheet")["id"] == "S2"


def test_597_ac2_the_game_info_writes_the_outbox_with_the_board_lock_free(tmp_path, monkeypatch):
    relay, _config, board = apart_relay(tmp_path)
    relay._journal = Read()
    writing, go = gated_write(monkeypatch, outbox_mod)
    t = threading.Thread(target=relay._on_game_info, args=({"t": "game-info", "game": "S1"},), daemon=True)
    t.start()
    try:
        assert writing.wait(LIMIT), "the game info wrote nothing"
        got = board.lock.acquire(timeout=Engine.LAST_MINUTE_LOCK_S)
        if got:
            board.lock.release()
    finally:
        go.set()
        t.join(LIMIT)
    assert not t.is_alive()
    assert got, "the board lock was held across the game info's own outbox write"
    assert Outbox(relay.outbox.path).get("sheet")["id"] == "S1", "the named scoresheet is on the card"


def test_625_ac2_a_link_made_anew_ends_the_hold_for_a_caller_under_the_board_lock(tmp_path):
    """Paired again with game 7 on the board: that game is the new link's (``_adopt``), also for the next journal entry."""
    relay, _config, board = apart_relay(tmp_path)
    relay._journal = Read()
    relay._adopt({"linkId": "b" * 22, "piToken": "u" * 43, "wsPath": "/api/tk/v1/ws"}, relay.base)
    with board.lock:
        assert not relay.apart()


def test_625_ac2_a_mode_that_opens_no_next_game_keeps_the_hold(tmp_path):
    """Game 7 is X and its entries went to S1; the game info names S2 and "Spiel fortsetzen" holds game 7 apart. "live" again and
    the intermission open no next game: the hold stays, though the outbox still counts game 7 as the host game's."""
    relay, _config, board = apart_relay(tmp_path)
    relay._journal = Read()
    relay.outbox.set_game_journal(7, 7)
    relay._on_host_mode("live")
    relay.outbox.on_sheet("S1")
    relay.outbox.note_sheet(7, "S1")
    relay._on_game_info({"t": "game-info", "game": "S2"})
    with board.lock:
        relay.resumed()
    assert relay.apart() and relay.outbox.holds_game(7) and not relay.outbox.stayed(7)
    relay._on_host_mode("live")
    relay._on_host_mode("intermission")
    assert relay._apart == 7 and relay.apart(), "a mode without a next game ended the hold"


def test_625_ac2_a_next_game_that_is_not_the_held_games_keeps_the_hold(tmp_path):
    """The host opens its next game while the journal says no game is on the board: that X is no proof for game 7
    (``Outbox.mark_unseen``, #442), so the hold stays."""
    relay, _config, _board = apart_relay(tmp_path)
    relay._journal = Read()
    relay._journal.on_board = lambda: None
    relay.outbox.on_host_mode("live", pi_game=relay._pi_game)
    relay._on_host_mode("final")
    relay._on_host_mode("pregame")
    assert relay.outbox.get("game") != relay._apart_host[0], "no next game"
    assert not relay.outbox.holds_game(7) and not relay.outbox.stayed(7)
    assert relay._apart == 7 and relay.apart(), "the hold ended for a game the host's next one does not hold"


def test_597_ac2_the_host_mode_writes_the_outbox_with_the_board_lock_free(tmp_path, monkeypatch):
    relay, _config, board = apart_relay(tmp_path)
    relay._journal = Read()
    writing, go = gated_write(monkeypatch, outbox_mod)
    t = threading.Thread(target=relay._on_host_mode, args=("live",), daemon=True)
    t.start()
    try:
        assert writing.wait(LIMIT), "the host mode wrote nothing"
        got = board.lock.acquire(timeout=Engine.LAST_MINUTE_LOCK_S)
        if got:
            board.lock.release()
    finally:
        go.set()
        t.join(LIMIT)
    assert not t.is_alive()
    assert got, "the board lock was held across the host mode's outbox write"
    assert Outbox(relay.outbox.path).get("host_mode") == "live", "the mode is on the card"
