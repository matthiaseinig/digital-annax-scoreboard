"""Multi-field mode (#217, hockey-online docs/architecture/tk-multi-field.md) against the strict local fake relay
(tests/ho_relay_fakes.py), three links on it, one per field: every clock event on every paired field with ids of its
own, each field's journal, reconnect and final closes on their own, the next game per field (spec 2.7), the wire
filter while more than one field is paired (spec 2.1a)."""
import hashlib
import json
import shutil
import time

import pytest
from ho_game_matrix import legacy_folder
from ho_relay_fakes import FakeRelay, Room, wait_for

from stadionuhr.config import Config
from stadionuhr.horelay import RelayError
from stadionuhr.horelay.fields import HoFields
from stadionuhr.horelay.service import field_entry_id
from stadionuhr.journal import Journal, attach
from stadionuhr.state import Scoreboard

FAST = {"sample_s": 0.02, "backoff": (0.05, 0.1, 0.2), "ping_first_s": 0.05, "ping_every_s": 30.0,
        "ack_timeout_s": 2.0}


@pytest.fixture
def fake():
    relay = FakeRelay()
    yield relay
    relay.close()


class Game:
    def __init__(self, tmp_path):
        self.b = Scoreboard()
        self.j = Journal(tmp_path / "data", wall=lambda: 1_795_543_261.5)
        attach(self.b, self.j)

    def last(self, type_):
        return [e for e in self.j.since() if e["type"] == type_][-1]


@pytest.fixture
def rig(tmp_path, fake):
    made = []

    def make(game, offer=lambda: False):
        hf = HoFields(Config(tmp_path / "data"), tmp_path / "data", board=game.b, wallclock=None,
                      clock_running=lambda: game.b.clock.running, offer_link_active=offer,
                      relay_kw={"base": fake.base, "ws_base": fake.ws_base, **FAST})
        hf.attach_journal(game.j)
        hf.start()
        made.append(hf)
        return hf
    yield make
    for hf in made:
        hf.close(3.0)
        for f in hf.names:
            t = hf.relay(f)._thread
            assert t is None or not t.is_alive()


def pair_fields(fake, hf, fields):
    """Pairs ``fields``; their link ids."""
    hf.set_count(max(["ABC".index(f) + 1 for f in fields] + [hf.count()]))
    ids = {}
    for f in fields:
        link_id, code = fake.create_link()
        hf.pair(f, code)
        ids[f] = link_id
    for f in fields:
        wait_for(lambda: hf.relay(f).status()["state"] == "online", what=f"{f} online")
    return ids


def stored(fake, link_id):
    return [(e["epoch"], e["seq"], e["type"], e["id"]) for e in fake.stored(link_id)]


def copy_of(relay, row):
    """A stored row (epoch, seq, type, id) of a copy carried into the next game, with the id it is a copy of."""
    e = relay.outbox.entry(row[3])
    assert e.get("copy_of") and e["copy_of"] != row[3], "not a copy"
    return (*row[:3], e["copy_of"])


def frames_with(room, entry_id):
    return [f for f in room.pi_frames if entry_id in f]


def test_every_field_gets_every_clock_event_with_its_own_id(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "ABC")
    assert hf.multi() and hf.status()["multi"] is True
    g.b.begin_game()
    g.b.start_clock()
    for f in "ABC":
        wait_for(lambda: len(fake.stored(ids[f])) == 1, what=f"{f} period.start")
    jid = g.last("period.start")["id"]
    got = {f: fake.stored(ids[f])[0] for f in "ABC"}
    assert got["A"]["id"] == jid                                      # field A keeps the journal's id (v1.5.1 dedup)
    assert got["B"]["id"] == field_entry_id("B", jid) and got["C"]["id"] == field_entry_id("C", jid)
    assert len({e["id"] for e in got.values()}) == 3                  # never the same id on two links
    assert all(e["id"][4:14] == jid[4:14] for e in got.values())      # the journal entry's time
    assert {(e["epoch"], e["seq"], e["type"]) for e in got.values()} == {(1, 1, "period.start")}
    assert len({repr(e["body"]) for e in got.values()}) == 1          # one clock: the same body
    assert all(not r.violations for r in fake.rooms.values())


def test_field_ids_are_stable_across_a_replay(tmp_path):
    """A power cut between the journal and field B's outbox: the restart rebuilds the same id, once."""
    g = Game(tmp_path)
    cfg = Config(tmp_path / "data")
    for sec, ch in (("ho_relay", "A"), ("ho_relay_b", "B")):
        cfg.set(sec, {"link_id": ch * 22, "token": ch * 43, "base": "http://127.0.0.1:9", "gen": "a1"})
    cfg.set("ho_fields", {"count": 2})

    def boot():
        hf = HoFields(Config(tmp_path / "data"), tmp_path / "data", board=g.b, wallclock=None,
                      clock_running=lambda: False, offer_link_active=lambda: False,
                      relay_kw={"base": "http://127.0.0.1:9"})
        hf.attach_journal(g.j)
        return hf
    hf = boot()
    g.b.begin_game()
    g.b.start_clock()
    g.b.stop_clock()
    first = hf.relay("B").outbox.entries()
    g.j.listeners.remove(hf.relay("B")._on_journal)                   # the power cut, field B only
    g.b.end_period()
    jid = g.last("period.end")["id"]
    assert hf.relay("A").outbox.entry(jid) is not None
    hf2 = boot()
    again = hf2.relay("B").outbox.entries()
    assert [e["id"] for e in again] == [first[0]["id"], field_entry_id("B", jid)]
    hf3 = boot()
    assert [e["id"] for e in hf3.relay("B").outbox.entries()] == [e["id"] for e in again]   # nothing twice
    assert field_entry_id("B", jid) == field_entry_id("B", jid) != field_entry_id("C", jid)


def test_field_b_offline_across_a_period_end_catches_up_alone(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "ABC")
    g.b.begin_game()
    g.b.start_clock()
    for f in "ABC":
        wait_for(lambda: len(fake.stored(ids[f])) == 1, what=f"{f} start")
    fake.offline(ids["B"])
    wait_for(lambda: hf.relay("B").status()["state"] == "offline", what="B offline")
    g.b.stop_clock()
    g.b.end_period()
    for f in "AC":
        wait_for(lambda: len(fake.stored(ids[f])) == 2, what=f"{f} period.end at once")
    time.sleep(0.3)
    assert len(fake.stored(ids["B"])) == 1
    assert [e["state"] for e in hf.relay("B").outbox.entries()][-1] == "queued"
    fake.offline(ids["B"], False)
    wait_for(lambda: len(fake.stored(ids["B"])) == 2, what="B catches up")
    assert [(e[0], e[1], e[2]) for e in stored(fake, ids["B"])] == [(1, 1, "period.start"), (1, 2, "period.end")]
    assert fake.room(ids["A"]).connects == 1 and fake.room(ids["C"]).connects == 1     # A and C never noticed
    assert fake.room(ids["B"]).connects >= 2


def test_a_gone_link_on_b_leaves_a_and_c(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "ABC")
    fake.gone(ids["B"])                                               # the next connect of B gets 4404
    wait_for(lambda: not hf.relay("B").paired, what="B unpaired")
    assert hf.relay("B").status()["ended"]["reason"] == "gone"
    assert hf.config.get("ho_relay_b") is None and hf.config.get("ho_relay") and hf.config.get("ho_relay_c")
    assert hf.multi()                                                 # A and C still paired
    g.b.begin_game()
    g.b.start_clock()
    for f in "AC":
        wait_for(lambda: len(fake.stored(ids[f])) == 1, what=f"{f} still gets entries")
    assert [r["state"] for r in hf.status()["fields"]] == ["online", "ended", "online"]
    assert fake.room(ids["A"]).connects == 1 and fake.room(ids["C"]).connects == 1


def test_the_next_game_never_sends_a_buffered_entry_of_the_old_one(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "AB")
    a, room_a = hf.relay("A"), fake.room(ids["A"])
    g.b.begin_game()
    g.b.start_clock()
    g.b.stop_clock()
    wait_for(lambda: len(fake.stored(ids["A"])) == 1, what="A start")
    fake.host_mode("final", ids["A"])                                 # A's game is over
    wait_for(lambda: a.outbox.get("host_mode") == "final", what="final seen")
    fake.offline(ids["A"])
    wait_for(lambda: a.status()["state"] == "offline", what="A offline")
    g.b.end_period()                                                  # the old game's last entry, buffered
    old = field_entry_id("A", g.last("period.end")["id"])
    assert a.outbox.entry(old)["state"] == "queued"
    fake.host_mode("pregame", ids["A"])                               # A's scorekeeper opens the next game offline
    fake.offline(ids["A"], False)
    wait_for(lambda: a.outbox.entry(old)["state"] == "refused", what="old entry dropped")
    assert a.outbox.entry(old)["code"] == "epoch-old"
    assert a.outbox.get("epoch") == 2 and a.outbox.get("game") == 1
    time.sleep(0.3)
    assert frames_with(room_a, old) == []                             # never framed
    wait_for(lambda: len(fake.stored(ids["B"])) == 2, what="B got the period.end")   # B's game goes on


def test_entries_of_a_later_pi_game_survive_the_next_game(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "AB")
    a = hf.relay("A")
    g.b.begin_game()
    g.b.start_clock()
    g.b.stop_clock()
    wait_for(lambda: len(fake.stored(ids["A"])) == 1 and len(fake.stored(ids["B"])) == 1, what="starts")
    fake.host_mode("final", ids["A"])
    wait_for(lambda: a.outbox.get("host_mode") == "final", what="final seen")
    g.b.end_period()                                                  # old game: refused as Final
    old = g.last("period.end")["id"]
    wait_for(lambda: a.outbox.entry(old)["state"] == "refused", what="final nack")
    g.b.reset()                                                       # the Pi's "Neues Spiel": a boundary, no epoch
    g.b.begin_game()
    g.b.start_clock()
    new = g.last("period.start")["id"]
    wait_for(lambda: (a.outbox.entry(new) or {}).get("code") == "final", what="next game's start refused as Final")
    wait_for(lambda: len(fake.stored(ids["B"])) == 3, what="B")
    assert a.outbox.get("epoch") == 1 and hf.relay("B").outbox.get("epoch") == 1    # count > 1: no relay epoch
    fake.host_mode("pregame", ids["A"])                               # A opens the next game
    wait_for(lambda: len(fake.stored(ids["A"])) == 2, what="the next game's start in the new epoch")
    assert copy_of(a, stored(fake, ids["A"])[1]) == (2, 1, "period.start", new)
    assert a.outbox.entry(old)["code"] == "epoch-old" and frames_with(fake.room(ids["A"]), old) != []
    assert sum(1 for f in fake.room(ids["A"]).pi_frames if old in f) == 1            # refused once, never again


def test_final_to_live_is_the_next_game_and_a_free_field_drops_its_round(fake, rig, tmp_path):
    """hockey-online never leaves Final: Final then live is the next game already live, not a reopen."""
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "AC")
    a, c = hf.relay("A"), hf.relay("C")
    fake.host_mode("final", ids["C"])                                 # C is free this round (spec 2.9.6)
    wait_for(lambda: c.outbox.get("host_mode") == "final", what="C final")
    g.b.begin_game()
    g.b.start_clock()
    wait_for(lambda: len(fake.stored(ids["A"])) == 1, what="A start")
    fake.host_mode("final", ids["A"])
    wait_for(lambda: a.outbox.get("host_mode") == "final", what="A final")
    g.b.stop_clock()
    g.b.end_period()
    jid = g.last("period.end")["id"]
    wait_for(lambda: (a.outbox.entry(jid) or {}).get("code") == "final", what="A final nack")
    cid = field_entry_id("C", jid)
    wait_for(lambda: (c.outbox.entry(cid) or {}).get("code") == "final", what="C final nack")
    assert {r["field"]: r["free"] for r in hf.status()["fields"]} == {"A": True, "B": False, "C": True}
    fake.host_mode("live", ids["A"])                                  # A's next game, already live
    wait_for(lambda: a.outbox.entry(jid)["code"] == "epoch-old", what="A drops the old game's entry")
    assert (a.outbox.get("epoch"), a.outbox.get("game")) == (2, 1)
    fake.host_mode("final", ids["C"])                                 # C stays final: nothing goes again
    time.sleep(0.4)
    assert len(frames_with(fake.room(ids["A"]), jid)) == 1 and len(fake.stored(ids["A"])) == 1
    assert len(frames_with(fake.room(ids["C"]), cid)) == 1 and fake.stored(ids["C"]) == []
    fake.host_mode("pregame", ids["C"])                               # C's next game: the free round's entry is old
    wait_for(lambda: c.outbox.entry(cid)["code"] == "epoch-old", what="C drops it")
    time.sleep(0.3)
    assert len(frames_with(fake.room(ids["C"]), cid)) == 1 and fake.stored(ids["C"]) == []
    assert {r["field"]: r["free"] for r in hf.status()["fields"]} == {"A": False, "B": False, "C": False}


def test_live_then_pregame_while_offline_never_frames_the_old_period_end(fake, rig, tmp_path):
    """The Pi saw live, then lost the link; the host went Final and opened the next game meanwhile (the welcome only
    carries the current mode, lastSeq 1)."""
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "A")
    a = hf.relay("A")
    fake.host_mode("live", ids["A"])
    wait_for(lambda: a.outbox.get("host_mode") == "live", what="live seen")
    g.b.begin_game()
    g.b.start_clock()
    g.b.stop_clock()
    wait_for(lambda: len(fake.stored(ids["A"])) == 1, what="start stored")
    fake.offline(ids["A"])
    wait_for(lambda: a.status()["state"] == "offline", what="offline")
    g.b.end_period()
    old = g.last("period.end")["id"]
    fake.host_mode("final", ids["A"])
    fake.host_mode("pregame", ids["A"])
    fake.offline(ids["A"], False)
    wait_for(lambda: a.outbox.entry(old)["state"] == "refused", what="dropped at the welcome")
    assert a.outbox.entry(old)["code"] == "epoch-old" and fake.room(ids["A"]).last_seq == 1
    time.sleep(0.3)
    assert frames_with(fake.room(ids["A"]), old) == [] and a.outbox.get("game") == 1


def test_restart_with_a_stored_final_and_a_live_welcome_drops_the_old_entries(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "A")
    a = hf.relay("A")
    g.b.begin_game()
    g.b.start_clock()
    wait_for(lambda: len(fake.stored(ids["A"])) == 1, what="start stored")
    fake.host_mode("final", ids["A"])
    wait_for(lambda: a.outbox.get("host_mode") == "final", what="final seen")
    g.b.stop_clock()
    g.b.end_period()
    old = g.last("period.end")["id"]
    wait_for(lambda: (a.outbox.entry(old) or {}).get("code") == "final", what="refused as Final")
    hf.close(3.0)
    fake.host_mode("live", ids["A"])                                  # the next game went live meanwhile
    hf2 = rig(g)
    a2 = hf2.relay("A")
    wait_for(lambda: a2.outbox.get("game") == 1, what="next game at the welcome")
    time.sleep(0.4)
    assert a2.outbox.entry(old)["code"] == "epoch-old"
    assert len(frames_with(fake.room(ids["A"]), old)) == 1 and len(fake.stored(ids["A"])) == 1


def test_the_next_game_started_on_the_pi_during_a_shootout_reaches_the_next_game(fake, rig, tmp_path):
    """A live (shootout at the report), the Pi starts the next game and its period.start (A offline for a moment, so
    it waits in A's outbox), A reports Final, the period.start is refused as Final, A opens pregame: that period.start
    reaches A's next game."""
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "AB")
    a = hf.relay("A")
    fake.host_mode("live", ids["A"])
    g.b.begin_game()
    g.b.start_clock()
    g.b.stop_clock()
    wait_for(lambda: len(fake.stored(ids["A"])) == 1, what="game 1 start")
    fake.offline(ids["A"])
    wait_for(lambda: a.status()["state"] == "offline", what="A offline")
    g.b.reset()                                                       # the Pi's "Neues Spiel" during the shootout
    g.b.begin_game()
    g.b.start_clock()
    new = g.last("period.start")["id"]
    assert a.outbox.entry(new)["state"] == "queued"                   # taken while A's host was still live
    fake.host_mode("final", ids["A"])
    fake.offline(ids["A"], False)
    wait_for(lambda: (a.outbox.entry(new) or {}).get("code") == "final", what="refused as Final")
    fake.host_mode("pregame", ids["A"])
    wait_for(lambda: len(fake.stored(ids["A"])) == 2, what="the next game's start")
    assert copy_of(a, stored(fake, ids["A"])[1]) == (2, 1, "period.start", new)


def test_the_same_host_mode_again_reads_no_journal_and_writes_nothing(fake, rig, tmp_path):
    """Every welcome and mode frame runs under the scoreboard lock: the Pi's game is read from the journal only at a
    next game and when a host game that got nothing becomes Final, and the outbox is written only when the mode changes or a next game is detected."""
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "A")
    a = hf.relay("A")
    fake.host_mode("live", ids["A"])
    wait_for(lambda: a.outbox.get("host_mode") == "live", what="live seen")
    reads, saves = [], []
    real_game, real_save = a._pi_game, a.outbox._save
    a._pi_game = lambda: reads.append(1) or real_game()
    a.outbox._save = lambda *x, **k: saves.append(1) or real_save(*x, **k)
    assert [a._on_host_mode("live") for _ in range(3)] == [False] * 3
    assert reads == [] and saves == []
    # Final and nothing acknowledged: was the game on the board begun yet (#452)
    assert a._on_host_mode("final") is False and reads == [1] and saves == [1]
    assert a._on_host_mode("final") is False and reads == [1] and saves == [1]
    assert a._on_host_mode("pregame") is True and reads == [1, 1] and len(saves) == 2    # a next game: read and written


def test_restart_with_a_stored_final_and_a_pregame_welcome_is_the_next_game(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "AB")
    b_ = hf.relay("B")
    fake.host_mode("final", ids["B"])
    wait_for(lambda: b_.outbox.get("host_mode") == "final", what="final seen")
    g.b.begin_game()
    g.b.start_clock()
    old = field_entry_id("B", g.last("period.start")["id"])
    wait_for(lambda: (b_.outbox.entry(old) or {}).get("code") == "final", what="refused as Final")
    g.b.stop_clock()
    hf.close(3.0)                                                     # the Pi restarts
    fake.host_mode("pregame", ids["B"])                               # meanwhile B's next game is open
    hf2 = rig(g)
    b2 = hf2.relay("B")
    wait_for(lambda: b2.outbox.get("game") == 1, what="next game at the welcome")
    assert b2.outbox.entry(old)["code"] == "epoch-old" and b2.outbox.get("epoch") == 2
    g.b.end_period()                                                  # the same Pi game: B's previous game
    end = field_entry_id("B", g.last("period.end")["id"])
    assert b2.outbox.entry(end)["code"] == "epoch-old"
    g.b.reset()                                                       # the Pi's next game goes to B's next game
    g.b.begin_game()
    g.b.start_clock()
    wait_for(lambda: len(fake.stored(ids["B"])) == 1, what="B's next entry")
    assert [(e["epoch"], e["seq"], e["type"]) for e in fake.stored(ids["B"])] == [(2, 1, "period.start")]
    assert sum(1 for f in fake.room(ids["B"]).pi_frames if old in f) == 1 and frames_with(fake.room(ids["B"]), end) == []


def test_one_field_with_a_journal_keeps_the_epoch_its_new_game_opened(fake, rig, tmp_path):
    """v1.5.1's place for one field: live, the Pi's "Neues Spiel", Final, its start refused as Final, pregame:
    epoch 2 seq 1."""
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "A")
    a = hf.relay("A")
    fake.host_mode("live", ids["A"])
    g.b.begin_game()
    g.b.start_clock()
    wait_for(lambda: len(fake.stored(ids["A"])) == 1, what="game 1 start")
    g.b.stop_clock()
    g.b.reset()                                                       # the Pi's "Neues Spiel"
    fake.host_mode("final", ids["A"])
    wait_for(lambda: a.outbox.get("host_mode") == "final", what="final seen")
    g.b.begin_game()
    g.b.start_clock()
    new = g.last("period.start")["id"]
    wait_for(lambda: (a.outbox.entry(new) or {}).get("code") == "final", what="refused as Final")
    assert a.outbox.entry(new)["epoch"] == 2
    fake.host_mode("pregame", ids["A"])
    wait_for(lambda: len(fake.stored(ids["A"])) == 2, what="the next game's start")
    assert copy_of(a, stored(fake, ids["A"])[1]) == (2, 1, "period.start", new) and a.outbox.get("epoch") == 2


def test_a_pi_game_stored_in_the_old_host_game_goes_on_in_the_next_one(fake, rig, tmp_path):
    """One field, the host still live: the Pi's "Neues Spiel" and its start stored in host game 1; the scorekeeper
    reports Final and opens the next game: host game 2 gets that start again (its own id), then the period's end."""
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "A")
    a = hf.relay("A")
    fake.host_mode("live", ids["A"])
    g.b.begin_game()
    g.b.start_clock()
    g.b.stop_clock()
    g.b.reset()
    g.b.begin_game()
    g.b.start_clock()
    start = g.last("period.start")["id"]
    wait_for(lambda: len(fake.stored(ids["A"])) == 2, what="both starts in host game 1")
    assert stored(fake, ids["A"])[1] == (2, 1, "period.start", start)
    fake.host_mode("final", ids["A"])
    fake.host_mode("pregame", ids["A"])
    wait_for(lambda: len(fake.stored(ids["A"])) == 3, what="the start again in host game 2")
    g.b.stop_clock()
    g.b.end_period()
    end = g.last("period.end")["id"]
    wait_for(lambda: len(fake.stored(ids["A"])) == 4, what="the end in host game 2")
    got = stored(fake, ids["A"])[2:]
    assert [x[:3] for x in got] == [(3, 1, "period.start"), (3, 2, "period.end")]
    assert got[0][3] not in (start, g.last("period.start")["id"]) and a.outbox.entry(got[0][3])["copy_of"] == start
    assert got[1][3] == end
    assert all(not r.violations for r in fake.rooms.values())


def test_the_pi_ending_the_round_after_a_opened_its_next_game_never_reaches_it(fake, rig, tmp_path):
    """A's host is Final and opened its next game while the Pi still plays its game 1 for B: the period.end of Pi
    game 1 stays out of A's next game; the Pi's next game goes in."""
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "AB")
    a = hf.relay("A")
    g.b.begin_game()
    g.b.start_clock()
    wait_for(lambda: len(fake.stored(ids["A"])) == 1 and len(fake.stored(ids["B"])) == 1, what="starts")
    fake.host_mode("final", ids["A"])
    fake.host_mode("pregame", ids["A"])
    wait_for(lambda: a.outbox.get("game") == 1, what="A's next game")
    g.b.stop_clock()
    g.b.end_period()
    end = g.last("period.end")["id"]
    assert a.outbox.entry(end)["code"] == "epoch-old"
    wait_for(lambda: len(fake.stored(ids["B"])) == 2, what="B's period.end")
    time.sleep(0.3)
    assert frames_with(fake.room(ids["A"]), end) == [] and len(fake.stored(ids["A"])) == 1
    g.b.reset()
    g.b.begin_game()
    g.b.start_clock()
    new = g.last("period.start")["id"]
    wait_for(lambda: len(fake.stored(ids["A"])) == 2, what="A's next game's start")
    assert stored(fake, ids["A"])[1] == (2, 1, "period.start", new)


# ---- the verifier's orders through the real session (#219 round 4) ---------------------------------------------------
def host_games_of(fake, link_id):
    """(host game, type) of what the host stored, in store order."""
    return [(g, t) for g, _, _, t, _ in fake.stored_games(link_id)]


def pi_game_one(g, fake, link_id, n):
    """The Pi's game 1: start and end, stored by the host (``n`` entries in all)."""
    g.b.begin_game()
    g.b.start_clock()
    g.b.stop_clock()
    g.b.end_period()
    wait_for(lambda: len(fake.stored(link_id)) == n, what="Pi game 1 stored")


def new_pi_game(g):
    g.b.reset()
    g.b.begin_game()
    g.b.start_clock()
    return g.last("period.start")["id"]


def test_r1_the_pi_game_started_in_the_old_host_game_opens_the_next_one(fake, rig, tmp_path):
    """R1: the host still live, the Pi's "Neues Spiel" and its start go into host game 1; Final, pregame: host game 2
    gets that start again (an id of its own) and then its end, nothing of Pi game 1."""
    g = Game(tmp_path)
    hf = rig(g)
    lid = pair_fields(fake, hf, "A")["A"]
    a = hf.relay("A")
    fake.host_mode("live", lid)
    pi_game_one(g, fake, lid, 2)
    start = new_pi_game(g)
    wait_for(lambda: len(fake.stored(lid)) == 3, what="Pi game 2's start in host game 1")
    fake.host_mode("final", lid)
    fake.host_mode("pregame", lid)
    wait_for(lambda: len(fake.stored(lid)) == 4, what="the start in host game 2")
    g.b.stop_clock()
    g.b.end_period()
    end = g.last("period.end")["id"]
    wait_for(lambda: len(fake.stored(lid)) == 5, what="the end in host game 2")
    assert host_games_of(fake, lid) == [(0, "period.start"), (0, "period.end"), (0, "period.start"),
                                        (1, "period.start"), (1, "period.end")]
    rows = fake.stored_games(lid)
    assert a.outbox.entry(rows[3][4])["copy_of"] == start and rows[4][4] == end
    assert len(frames_with(fake.room(lid), start)) == 1
    assert all(not r.violations for r in fake.rooms.values())


def test_r1_with_the_ack_lost_never_sends_the_stored_id_again(fake, rig, tmp_path):
    """R1 with the ack of Pi game 2's start lost: the relay stored it in host game 1, the link dropped, the host went
    Final and pregame meanwhile. The welcome pins it, the next game refuses it: host game 2 gets its copy (once), then
    the end, and the stored id never goes out again."""
    g = Game(tmp_path)
    hf = rig(g)
    lid = pair_fields(fake, hf, "A")["A"]
    a, room = hf.relay("A"), fake.room(lid)
    fake.host_mode("live", lid)
    pi_game_one(g, fake, lid, 2)
    room.mute_acks = True
    start = new_pi_game(g)
    wait_for(lambda: len(fake.stored(lid)) == 3, what="stored, the ack lost")
    fake.offline(lid)
    wait_for(lambda: a.status()["state"] == "offline", what="offline")
    room.mute_acks = False
    sent = len(frames_with(room, start))
    assert a.outbox.entry(start)["state"] == "queued"
    fake.host_mode("final", lid)
    fake.host_mode("pregame", lid)
    fake.offline(lid, False)
    wait_for(lambda: len(fake.stored(lid)) == 4, what="the copy in host game 2")
    assert a.outbox.entry(start)["code"] == "epoch-old"
    g.b.stop_clock()
    g.b.end_period()
    wait_for(lambda: len(fake.stored(lid)) == 5, what="the end in host game 2")
    assert host_games_of(fake, lid)[2:] == [(0, "period.start"), (1, "period.start"), (1, "period.end")]
    assert a.outbox.entry(fake.stored_games(lid)[3][4])["copy_of"] == start
    time.sleep(0.3)
    assert len(frames_with(room, start)) == sent
    assert all(not r.violations for r in fake.rooms.values())


@pytest.fixture(scope="module")
def legacy(tmp_path_factory):
    return legacy_folder(tmp_path_factory.mktemp("legacy"))


def boot_v151_folder(fake, legacy, tmp_path):
    """v1.5.1's data folder (b6a8c84 sent Pi games 1 and 2 into one host game of field A) on this machine, its link
    on the fake relay as v1.5.1 left it; the board where the journal stands. The link id."""
    data = tmp_path / "data"
    shutil.copytree(legacy, data)
    host = json.loads((data / "host.json").read_text())
    cfg = Config(data)
    link = cfg.get("ho_relay")
    room = Room(link["link_id"], "0" * 64, "00000000", pi_hash=hashlib.sha256(link["token"].encode()).hexdigest(),
                epoch=host["epoch"], last_seq=host["last_seq"], mode="live")
    for r in host["rows"]:
        room.entries[(r["epoch"], r["seq"])] = {"id": r["id"], "type": r["type"], "body": r["body"], "at": 1,
                                                "status": None, "code": None}
    fake.rooms[room.link_id] = room
    cfg.set("ho_relay", {**link, "base": fake.base})
    assert "game_jepoch" not in json.loads((data / "ho-relay" / "outbox.json").read_text())
    return room.link_id


def test_f1_a_v151_outbox_of_several_pi_games_carries_none_of_them(fake, rig, legacy, tmp_path):
    """F1: after the update the host goes Final and opens its next game while the Pi is still in its game 2: nothing
    of Pi games 1 and 2 goes into host game 2, the end of Pi game 2 neither; the Pi's next game does."""
    lid = boot_v151_folder(fake, legacy, tmp_path)
    g = Game(tmp_path)
    g.b.begin_game()
    g.b.start_clock()
    hf = rig(g)
    a = hf.relay("A")
    wait_for(lambda: a.status()["state"] == "online", what="online")
    assert a.outbox.get("game_jepoch") == 2
    fake.host_mode("final", lid)
    fake.host_mode("pregame", lid)
    wait_for(lambda: a.outbox.get("game") == 1, what="the next game")
    g.b.stop_clock()
    g.b.end_period()
    end = g.last("period.end")["id"]
    assert a.outbox.entry(end)["code"] == "epoch-old"
    start = new_pi_game(g)
    wait_for(lambda: len(fake.stored(lid)) == 4, what="Pi game 3's start")
    time.sleep(0.3)
    assert host_games_of(fake, lid) == [(0, "period.start"), (0, "period.end"), (0, "period.start"),
                                        (1, "period.start")]
    assert fake.stored_games(lid)[3][4] == start and frames_with(fake.room(lid), end) == []


def test_f1_a_v151_outbox_carries_only_the_pi_game_current_at_the_next_game(fake, rig, legacy, tmp_path):
    """F1 with the Pi's game 3 started while the host was still live: host game 2 gets Pi game 3's start (a copy),
    nothing of Pi games 1 and 2."""
    lid = boot_v151_folder(fake, legacy, tmp_path)
    g = Game(tmp_path)
    g.b.begin_game()
    g.b.start_clock()
    hf = rig(g)
    a = hf.relay("A")
    wait_for(lambda: a.status()["state"] == "online", what="online")
    start = new_pi_game(g)
    wait_for(lambda: len(fake.stored(lid)) == 4, what="Pi game 3's start in host game 1")
    fake.host_mode("final", lid)
    fake.host_mode("pregame", lid)
    wait_for(lambda: len(fake.stored(lid)) == 5, what="the start in host game 2")
    time.sleep(0.3)
    assert host_games_of(fake, lid) == [(0, "period.start"), (0, "period.end"), (0, "period.start"),
                                        (0, "period.start"), (1, "period.start")]
    assert a.outbox.entry(fake.stored_games(lid)[4][4])["copy_of"] == start
    assert all(not r.violations for r in fake.rooms.values())


def test_anchor_rev_rises_per_link_across_a_restart(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "AB")
    first = {f: wait_for(lambda: fake.room(ids[f]).anchor, what=f"{f} anchor")["rev"] for f in "AB"}
    hf.close(3.0)
    hf2 = rig(g)
    for f in "AB":
        wait_for(lambda: fake.room(ids[f]).anchor["rev"] > first[f], what=f"{f} rev rises")
        assert hf2.relay(f).outbox.get("rev") >= fake.room(ids[f]).anchor["rev"]
    assert (tmp_path / "data" / "ho-relay" / "outbox-B.json").exists()


def test_anchor_time_nack_on_b_repings_only_b(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "AB")
    rooms = {f: fake.room(ids[f]) for f in "AB"}

    def pings(f):
        return sum(1 for x in rooms[f].pi_frames if '"t":"ping"' in x.replace(" ", ""))
    for f in "AB":
        wait_for(lambda: pings(f) >= 5 and rooms[f].anchor, what=f"{f} settled")
    time.sleep(0.2)
    before = {f: pings(f) for f in "AB"}
    rooms["B"].refuse_anchors = 1
    g.b.begin_game()
    g.b.start_clock()
    wait_for(lambda: rooms["A"].anchor["running"] and rooms["B"].anchor["running"], what="both anchors running")
    assert pings("B") > before["B"] and pings("A") == before["A"]
    assert any(m.get("code") == "anchor-time" for m in rooms["B"].pi_sent)
    assert not any(m.get("code") == "anchor-time" for m in rooms["A"].pi_sent)


def test_set_count_refused_while_the_clock_runs(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    g.b.begin_game()
    g.b.start_clock()
    with pytest.raises(RelayError) as e:
        hf.set_count(2)
    assert (e.value.code, e.value.status) == ("clock_running", 409) and hf.count() == 1
    g.b.stop_clock()
    assert hf.set_count(2)["count"] == 2 and hf.config.get("ho_fields") == {"count": 2}
    g.b.start_clock()
    with pytest.raises(RelayError) as e:
        hf.set_count(1)
    assert e.value.code == "clock_running" and hf.count() == 2
    assert hf.set_count(2)["count"] == 2                              # no change: no refusal


def test_lowering_the_count_ends_the_fields_that_fall_away(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "AB")
    assert hf.multi()
    st = hf.set_count(1)
    assert st["count"] == 1 and st["multi"] is False
    assert [r["field"] for r in st["fields"]] in (["A"], ["A", "B"])  # B is shown while its end is under way
    wait_for(lambda: hf.config.get("ho_relay_b") is None, what="B ended")
    assert ids["B"] not in fake.rooms and fake.room(ids["A"]).connects == 1
    assert [r["field"] for r in hf.status()["fields"]] == ["A"]
    wait_for(lambda: hf.config.get("ho_fields") is None, what="count section removed")
    from test_horelay_fields_units import v151_validate
    v151_validate(hf.config.snapshot())                               # a device back on v1.5.1 backs it up
    _, code = fake.create_link()
    with pytest.raises(RelayError) as e:
        hf.pair("B", code)                                            # not set up any more
    assert e.value.code == "field_off"


def test_offers_never_hold_the_count_and_a_change_tells_the_offers(fake, rig, tmp_path):
    """#322 (D156): offers are per field, so an offer or an offer link no longer refuses more fields; a real change
    tells the offers (a field that went withdraws its offer), a repeat of the same count does not."""
    g = Game(tmp_path)
    hf = rig(g, offer=lambda: True)
    told = []
    hf.on_count.append(lambda: told.append(hf.count()))
    hf.set_count(2)
    hf.set_count(2)
    hf.set_count(1)
    assert hf.count() == 1 and told == [2, 1]
    with pytest.raises(RelayError) as e:
        hf.set_count(4)
    assert e.value.code == "bad_count" and told == [2, 1]


def test_the_same_link_is_refused_on_a_second_field(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "A")
    hf.set_count(2)
    rec_a = hf.config.get("ho_relay")
    fake.codes["7KQ2M9XD"] = ids["A"]                                 # the relay hands out A's link again
    with pytest.raises(RelayError) as e:
        hf.pair("B", "7KQ2-M9XD")
    assert (e.value.code, e.value.status) == ("link_in_use", 409)
    assert hf.config.get("ho_relay_b") is None and hf.config.get("ho_relay") == rec_a
    assert not (tmp_path / "data" / "ho-relay" / "outbox-B.json").exists() or hf.relay("B").outbox.entries() == []
    assert hf.multi() is False


def test_more_than_one_field_sends_nothing_but_period_start_and_end(fake, rig, tmp_path):
    fake.v2 = True                                                    # even on tk.v2 sockets (spec 2.1a)
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "AB")
    g.b.begin_game()
    g.b.start_clock()
    g.b.goal("home")
    g.b.call_timeout("guest")
    g.b.stop_clock()
    g.b.end_period()
    for f in "AB":
        wait_for(lambda: len(fake.stored(ids[f])) == 2, what=f"{f} start and end")
    time.sleep(0.3)
    for f in "AB":
        assert [e["type"] for e in fake.stored(ids[f])] == ["period.start", "period.end"]
        assert [e["type"] for e in hf.relay(f).outbox.entries()] == ["period.start", "period.end"]
        assert not any("goal.mark" in x or '"timeout"' in x for x in fake.room(ids[f]).pi_frames)


def test_the_gate_turning_on_refuses_the_waiting_v2_entries(fake, rig, tmp_path):
    g = Game(tmp_path)
    hf = rig(g)
    ids = pair_fields(fake, hf, "A")                                  # one field, a tk.v1 relay: a goal is held
    g.b.begin_game()
    g.b.start_clock()
    g.b.goal("home")
    a = hf.relay("A")
    wait_for(lambda: [e["state"] for e in a.outbox.entries() if e["type"] == "goal.mark"] == ["held"], what="held")
    g.b.stop_clock()
    hf.set_count(2)
    _, code = fake.create_link()
    hf.pair("B", code)
    assert hf.multi()
    goal = [e for e in a.outbox.entries() if e["type"] == "goal.mark"][0]
    assert (goal["state"], goal["code"]) == ("refused", "multi-field")
    fake.v2 = True
    fake.drop_pi(ids["A"])                                            # a v2 welcome never brings it back
    wait_for(lambda: fake.room(ids["A"]).connects >= 2 and a.status()["state"] == "online", what="A back on v2")
    time.sleep(0.3)
    assert not any(goal["id"] in x for x in fake.room(ids["A"]).pi_frames)
    assert a.outbox.entry(goal["id"])["code"] == "multi-field"
