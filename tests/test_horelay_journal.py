"""The P1 journal drives the relay: its period entries go out with their own ids, the relay epoch follows the journal's
epoch (a new game), never the clock tracker's pregame guess, and at startup the journal entries the outbox never took
(a power cut between the journal's fsync and the outbox write) are queued once, idempotent by their suj id."""
import time

import pytest
from ho_relay_fakes import FakeRelay, wait_for

from stadionuhr.config import Config
from stadionuhr.horelay import HoRelay
from stadionuhr.journal import Journal, attach
from stadionuhr.state import Scoreboard

FAST = {"sample_s": 0.02, "backoff": (0.05, 0.1, 0.2), "ping_first_s": 0.05, "ping_every_s": 30.0,
        "ack_timeout_s": 2.0}
LINK = {"link_id": "L" * 22, "token": "T" * 43, "gen": "g"}


@pytest.fixture
def fake():
    relay = FakeRelay()
    yield relay
    relay.close()


def game(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path / "data", wall=lambda: 1_795_543_261.5)
    attach(b, j)
    return b, j


def offline_relay(tmp_path, b, j):
    """A paired relay that never connects (no thread): what reaches its outbox is what the journal handed over."""
    cfg = Config(tmp_path / "data")
    r = HoRelay(cfg, tmp_path / "data", board=b, base="http://127.0.0.1:9")
    if cfg.get("ho_relay") is None:
        cfg.set("ho_relay", {**LINK, "base": r.base})
    r.attach_journal(j)
    return r


def test_relay_epoch_follows_the_journal_epoch_and_not_the_trackers_pregame(fake, tmp_path):
    b, j = game(tmp_path)
    r = HoRelay(Config(tmp_path / "data"), tmp_path / "data", board=b, base=fake.base, ws_base=fake.ws_base, **FAST)
    r.attach_journal(j)
    r.start()
    try:
        link_id, code = fake.create_link()
        r.pair(code)
        wait_for(lambda: r.status()["state"] == "online", what="online")
        b.begin_game()
        b.start_clock()
        b.stop_clock()
        wait_for(lambda: len(fake.stored()) == 1, what="period.start stored")
        b.reset()                                    # "Spiel zuruecksetzen": the journal's next epoch
        time.sleep(0.3)                              # many sampler rounds see the fresh pregame
        assert r.outbox.get("epoch") == 1            # the tracker's guess no longer moves the relay epoch
        b.begin_game()
        b.start_clock()
        s = wait_for(lambda: len(fake.stored()) == 2 and fake.stored()[1], what="second game's start stored")
        assert (s["epoch"], s["seq"], s["type"]) == (2, 1, "period.start")
        b.stop_clock()
        with b.lock:
            assert j.new_game(test="manual-test")    # a test game: a journal epoch without a board reset
        b.start_clock()
        s = wait_for(lambda: len(fake.stored()) == 3 and fake.stored()[2], what="test game's start stored")
        assert (s["epoch"], s["seq"]) == (3, 1)
        assert [e["id"] for e in fake.stored()] == [e["id"] for e in r.outbox.entries()]
    finally:
        r.close(3.0)


def test_startup_replays_journal_entries_the_outbox_never_took_once(tmp_path):
    b, j = game(tmp_path)
    b.start_clock()                                  # before the link: never sent, not even after a restart
    b.stop_clock()
    r = offline_relay(tmp_path, b, j)
    assert r.outbox.entries() == [] and r.outbox.get("journal") == {"epoch": j.epoch, "seq": j.seq}
    b.end_period()
    taken = [e["id"] for e in r.outbox.entries()]
    assert len(taken) == 1
    j.listeners.remove(r._on_journal)                # the power cut: on the card, never in the outbox
    b.start_clock()
    b.stop_clock()
    b.end_period()
    lost = [e["id"] for e in j.since() if e["type"] in ("period.start", "period.end")][-2:]
    assert not set(lost) & set(taken)
    r2 = offline_relay(tmp_path, b, j)               # the restart
    assert [e["id"] for e in r2.outbox.entries()] == taken + lost
    j.listeners.remove(r2._on_journal)
    r3 = offline_relay(tmp_path, b, j)               # once more: nothing twice
    assert [e["id"] for e in r3.outbox.entries()] == taken + lost
    assert r3.outbox.get("journal") == {"epoch": j.epoch, "seq": j.since()[-1]["seq"]}


def test_startup_replay_of_a_new_journal_epoch_starts_a_new_relay_epoch(tmp_path):
    b, j = game(tmp_path)
    r = offline_relay(tmp_path, b, j)
    b.start_clock()
    assert [e["epoch"] for e in r.outbox.entries()] == [1]
    j.listeners.remove(r._on_journal)
    b.reset()
    b.start_clock()                                  # the new game's first start, never in the outbox
    r2 = offline_relay(tmp_path, b, j)
    es = r2.outbox.entries()
    assert [(e["epoch"], e["seq"], e["type"]) for e in es] == [(1, 1, "period.start"), (2, 1, "period.start")]


def test_pairing_marks_the_journal_head_so_earlier_entries_never_go_out(fake, tmp_path):
    b, j = game(tmp_path)
    b.start_clock()
    b.stop_clock()
    r = HoRelay(Config(tmp_path / "data"), tmp_path / "data", board=b, base=fake.base, ws_base=fake.ws_base, **FAST)
    r.attach_journal(j)
    r.start()
    try:
        _, code = fake.create_link()
        r.pair(code)
        assert r.outbox.get("journal") == {"epoch": j.epoch, "seq": j.seq}
        b.end_period()
        wait_for(lambda: len(fake.stored()) == 1, what="period.end stored")
        assert fake.stored()[0]["type"] == "period.end"
    finally:
        r.close(3.0)


def test_pairing_marks_past_entries_still_waiting_for_the_card(fake, tmp_path, monkeypatch):
    from test_journal_write_errors import full_card
    b, j = game(tmp_path)
    full_card(monkeypatch, 0)                        # the card takes nothing: the entries wait in the journal
    b.start_clock()
    b.stop_clock()
    waiting = len(j.pending)
    assert waiting == 3 and j.seq == 0               # period.start and two clock.run, no seq yet
    r = HoRelay(Config(tmp_path / "data"), tmp_path / "data", board=b, base=fake.base, ws_base=fake.ws_base, **FAST)
    r.attach_journal(j)
    r.start()
    try:
        _, code = fake.create_link()
        r.pair(code)
        assert r.outbox.get("journal") == {"epoch": j.epoch, "seq": waiting}
        monkeypatch.undo()                           # the card takes writes again: the waiting entries go first
        b.end_period()
        wait_for(lambda: len(fake.stored()) == 1, what="period.end stored")
        time.sleep(0.3)
        assert [e["type"] for e in fake.stored()] == ["period.end"] and len(r.outbox.entries()) == 1
    finally:
        r.close(3.0)


def test_an_old_outbox_marks_past_waiting_entries_at_startup(tmp_path, monkeypatch):
    from test_journal_write_errors import full_card
    b, j = game(tmp_path)
    full_card(monkeypatch, 0)
    b.start_clock()
    r = offline_relay(tmp_path, b, j)                # paired, its outbox has no mark yet
    assert r.outbox.get("journal") == {"epoch": j.epoch, "seq": len(j.pending)}
    monkeypatch.undo()
    b.stop_clock()
    assert r.outbox.entries() == []
