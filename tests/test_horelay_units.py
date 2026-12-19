"""hockey-online relay, Pi side (stadionuhr/horelay): protocol shapes, entry ids, server offset, outbox, clock feed."""
import json
import os
import stat

import pytest

from stadionuhr.horelay import protocol as p
from stadionuhr.horelay.clockfeed import AnchorEvent, ClockTracker, NewGame, PeriodEvent, read_clock
from stadionuhr.horelay.outbox import Outbox
from stadionuhr.horelay.timesync import OffsetEstimator
from stadionuhr.horelay.ulid import new_entry_id
from stadionuhr.state import Scoreboard


# ---- protocol --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("typed,want", [("7KQ2-M9XD", "7KQ2M9XD"), (" 7kq2 m9xd ", "7KQ2M9XD"), ("OIL0-ABCD", "0110ABCD"),
                                        ("7KQ2-M9X", None), ("7KQ2-M9XU", None), ("", None), (None, None), (42, None)])
def test_normalize_code(typed, want):
    assert p.normalize_code(typed) == want


# the on-screen keyboard's font made another dash look like "-" (#381): every hyphen, dash and minus, soft hyphen and zero-width
# character is dropped like "-"
DASHES = ["\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2015", "\u2212", "\ufe58", "\ufe63", "\uff0d", "\u2043", "\u00ad"]


@pytest.mark.parametrize("dash", DASHES)
def test_normalize_code_accepts_any_unicode_dash(dash):
    assert p.normalize_code(f"7KQ2{dash}M9XD") == "7KQ2M9XD"
    assert p.normalize_code(f"7kq2 {dash} m9xd") == "7KQ2M9XD"


@pytest.mark.parametrize("zw", ["\u200b", "\u200c", "\u200d", "\u2060", "\ufeff", "\u180e"])
def test_normalize_code_drops_zero_width_characters(zw):
    assert p.normalize_code(f"7KQ2{zw}-{zw}M9XD{zw}") == "7KQ2M9XD"


def test_normalize_code_still_refuses_other_symbols():
    assert p.normalize_code("7KQ2\u2022M9XD") is None          # a bullet is not a dash
    assert p.normalize_code("7KQ2/M9XD") is None
    assert p.normalize_code("7KQ2\u2013M9X") is None           # too short stays too short


def test_period_body_and_allow_list():
    assert p.period_body(1, 0) == {"period": 1, "gs": 0}
    assert p.period_body(3, 3600, "19:31") == {"period": 3, "gs": 3600, "wallClock": "19:31"}
    for bad in [(0, 0), (10, 0), (1, -1), (1, 36001), (True, 0)]:
        with pytest.raises(ValueError):
            p.period_body(*bad)
    with pytest.raises(ValueError):
        p.period_body(1, 0, "24:00")
    eid = new_entry_id()
    assert p.valid_entry(eid, "period.end", {"period": 2, "gs": 2400})
    assert not p.valid_entry(eid, "goal.mark", {"period": 2, "gs": 2400})
    assert not p.valid_entry(eid, "period.end", {"period": 2, "gs": 2400, "x": 1})
    assert not p.valid_entry("suj_#", "period.end", {"period": 2, "gs": 2400})


def test_parse_server_is_strict():
    ok = {"t": "ack", "id": new_entry_id(), "epoch": 1, "seq": 1, "status": "stored", "atServerMs": 5}
    assert p.parse_server(json.dumps(ok)) == ok
    assert p.parse_server(json.dumps({**ok, "extra": 1})) is not None      # fields the Pi does not know: ignored
    assert p.parse_server(json.dumps({**ok, "seq": 0})) is None
    assert p.parse_server(json.dumps({k: v for k, v in ok.items() if k != "epoch"})) is None   # every ack has its epoch
    assert p.parse_server(json.dumps({**ok, "epoch": 0})) is None
    assert p.parse_server(json.dumps({**ok, "dup": True})) is not None
    assert p.parse_server("not json") is None
    assert p.parse_server(json.dumps({"t": "nope"})) is None
    welcome = {"t": "welcome", "v": 1, "role": "pi", "linkId": "Zb3x0Qk9yU2mHq7wTt1aLg", "serverNow": 1, "peer": False,
               "epoch": 0, "lastSeq": 0, "anchor": None, "mode": None}
    assert p.parse_server(json.dumps(welcome)) is not None
    assert p.parse_server(json.dumps({k: v for k, v in welcome.items() if k != "linkId"})) is None   # linkId is required
    assert p.parse_server(json.dumps({**welcome, "linkId": "short"})) is None
    assert p.parse_server(json.dumps({**welcome, "role": "host"})) is None
    assert p.parse_server(json.dumps({"t": "result", "id": ok["id"], "epoch": 1, "seq": 1, "status": "rejected",
                                      "code": "engine.no-period"})) is not None
    assert p.parse_server(json.dumps({"t": "result", "id": ok["id"], "epoch": 1, "seq": 1, "status": "done"})) is None


def test_parse_server_nacks_rate_errors_ended_and_results():
    eid = new_entry_id()
    nack = {"t": "nack", "id": None, "seq": None, "code": "anchor-time", "rev": 42}
    assert p.parse_server(json.dumps(nack)) == nack
    assert p.parse_server(json.dumps({k: v for k, v in nack.items() if k != "rev"})) is None   # anchor-time names its rev
    assert p.parse_server(json.dumps({**nack, "rev": 0})) is None
    assert p.parse_server(json.dumps({"t": "nack", "id": eid, "seq": 3, "code": "id-conflict"})) is not None
    assert p.parse_server(json.dumps({"t": "error", "code": "rate", "id": eid})) is not None
    assert p.parse_server(json.dumps({"t": "error", "code": "rate", "id": "nope"})) is None
    assert p.parse_server(json.dumps({"t": "error", "code": "rate"})) is not None
    for by in ("host", "pi", "relay"):
        assert p.parse_server(json.dumps({"t": "ended", "by": by})) is not None
    assert p.parse_server(json.dumps({"t": "ended", "by": "other"})) is None
    item = {"id": eid, "seq": 1, "status": "applied"}
    assert p.parse_server(json.dumps({"t": "results", "epoch": 1, "results": [item] * 25})) is not None
    assert p.parse_server(json.dumps({"t": "results", "epoch": 1, "results": [item] * 26})) is None   # at most 25
    big = {"t": "error", "code": "x" * p.MAX_SERVER_FRAME}
    assert p.parse_server(json.dumps(big)) is None                          # no frame to the Pi is over 4 KB
    assert p.FINAL_CLOSES >= {4000, 4001, 4401, 4404, 4029}


# ---- entry ids --------------------------------------------------------------------------------------------------------
def test_entry_ids_are_ulids():
    a = new_entry_id(now_ms=1_795_543_200_000, randbytes=lambda n: b"\0" * n)
    b = new_entry_id(now_ms=1_795_543_200_001, randbytes=lambda n: b"\0" * n)
    assert p.ENTRY_ID_RE.fullmatch(a) and p.ENTRY_ID_RE.fullmatch(b) and a < b and "#" not in a
    ids = {new_entry_id() for _ in range(500)}
    assert len(ids) == 500


# ---- server offset ----------------------------------------------------------------------------------------------------
def test_offset_min_rtt_filter_keeps_last_eight():
    est = OffsetEstimator()
    assert est.best is None and est.server_now(1000) is None
    est.add(1000, 50_000 + 1010, 1020)     # rtt 20: offset = 51010 - 1010 = 50000
    est.add(2000, 60_000, 2400)            # rtt 400: a slow sample with a wrong offset
    assert est.best == (50_000, 20)
    for i in range(8):                     # the good sample falls out of the window of 8
        est.add(3000 + i * 100, 50_100 + 3000 + i * 100 + 50, 3000 + i * 100 + 100)
    off, rtt = est.best
    assert rtt == 100 and off == 50_100
    assert est.server_now(10_000) == 60_100
    est.add(5000, 1, 4000)                 # negative round trip: ignored
    assert est.best[1] == 100


# ---- outbox -----------------------------------------------------------------------------------------------------------
def body(period=1, gs=0):
    return {"period": period, "gs": gs}


def test_outbox_ack_results_and_restart(tmp_path):
    path = tmp_path / "ho-relay" / "outbox.json"
    ob = Outbox(path)
    a = ob.append(new_entry_id(), "period.start", body())
    b = ob.append(new_entry_id(), "period.end", body(1, 1200))
    assert (a["epoch"], a["seq"], b["seq"]) == (1, 1, 2)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert ob.on_ack(a["id"], 1, 1, 99) and ob.entry(a["id"])["state"] == "stored"
    assert ob.pull_points() == [(1, 1)]
    assert ob.on_result(a["id"], "waiting") and ob.on_result(a["id"], "applied")
    assert not ob.on_result(a["id"], "rejected", "final")            # a final result is never replaced
    assert ob.entry(a["id"])["state"] == "applied"
    assert not ob.on_result(b["id"], "applied")                       # not acknowledged yet
    again = Outbox(path)                                              # survives a restart
    assert [e["state"] for e in again.entries()] == ["applied", "queued"]
    assert [e["id"] for e in again.queued()] == [b["id"]]
    with pytest.raises(ValueError):
        again.append(b["id"], "period.end", body())                   # the id is known
    with pytest.raises(ValueError):
        again.append(new_entry_id(), "goal.mark", body())


def test_outbox_welcome_resend_and_nacks():
    ob = Outbox(None)
    ids = [ob.append(new_entry_id(), "period.start", body(i, 0))["id"] for i in (1, 2, 3, 4)]
    ob.on_welcome(1, 2)                      # the relay may hold 1 and 2 (acks lost): they are sent again, not assumed
    assert [e["state"] for e in ob.entries()] == ["queued"] * 4
    assert [e["seq"] for e in ob.queued()] == [1, 2, 3, 4]
    ob.on_ack(ids[0], 1, 1, 5)               # the relay's dup ack is what makes them stored
    ob.on_ack(ids[1], 1, 2, 6)
    assert [e["state"] for e in ob.entries()] == ["stored", "stored", "queued", "queued"]
    ob.on_nack(ids[2], "invalid")            # this entry only; the next one takes its place
    assert ob.entry(ids[2])["state"] == "refused" and ob.entry(ids[2])["code"] == "invalid"
    assert ob.entry(ids[3])["seq"] == 3
    ob.on_resend(1, 3)
    assert ob.entry(ids[3])["seq"] == 3
    ob.on_resend(1, 4)                       # the relay holds up to 3: the queued 3 is sent again, not assumed stored
    assert ob.entry(ids[3])["state"] == "queued" and ob.entry(ids[3])["seq"] == 3
    ob.on_ack(ids[3], 1, 3, 7)               # the dup ack
    assert ob.entry(ids[3])["state"] == "stored"
    e5 = ob.append(new_entry_id(), "period.end", body(4, 4800))
    e6 = ob.append(new_entry_id(), "period.end", body(5, 6000))
    assert (e5["seq"], e6["seq"]) == (4, 5)  # after the last acknowledged
    ob.on_nack(e5["id"], "final")            # the game is Final: this entry, the next takes its place
    assert ob.entry(e5["id"])["state"] == "refused" and ob.entry(e6["id"])["seq"] == 4
    ob.on_nack(e6["id"], "final")
    assert ob.queued() == []
    assert ob.requeue_final() == 2           # the host reopened the game: both are sent again, in order
    assert [(e["id"], e["seq"]) for e in ob.queued()] == [(e5["id"], 4), (e6["id"], 5)]
    ob.on_nack(e5["id"], "ended")            # the link is gone: nothing is ever stored again
    assert ob.queued() == [] and ob.entry(e6["id"])["code"] == "ended"


def test_outbox_epochs():
    ob = Outbox(None)
    a = ob.append(new_entry_id(), "period.start", body())
    assert ob.new_epoch() == 2
    b = ob.append(new_entry_id(), "period.start", body())
    assert (a["epoch"], a["seq"], b["epoch"], b["seq"]) == (1, 1, 2, 1)
    ob.on_welcome(0, 0)                      # an empty relay: epoch 1 first, then epoch 2 from 1
    assert [(e["epoch"], e["seq"]) for e in ob.queued()] == [(1, 1), (2, 1)]
    ob.on_nack(a["id"], "epoch-stale")       # the relay holds a newer epoch: continue after it
    assert [(e["epoch"], e["seq"]) for e in ob.queued()] == [(2, 1), (2, 2)]
    lost = Outbox(None)                      # the outbox was lost: the relay is further than the Pi
    c = lost.append(new_entry_id(), "period.start", body())
    lost.on_welcome(3, 7)
    assert (lost.entry(c["id"])["epoch"], lost.entry(c["id"])["seq"]) == (4, 1)
    assert lost.get("epoch") == 4


def test_outbox_ack_at_another_place_and_id_conflict():
    ob = Outbox(None)
    a, b, c = (ob.append(new_entry_id(), "period.start", body(i, 0)) for i in (1, 2, 3))
    assert ob.on_ack(a["id"], 1, 1, 10)
    # the relay had b at epoch 1 seq 5 already (an ack that got lost and a journal that moved): the ack names its place
    assert ob.on_ack(b["id"], 1, 5, 11)
    assert (ob.entry(b["id"])["epoch"], ob.entry(b["id"])["seq"], ob.entry(b["id"])["state"]) == (1, 5, "stored")
    assert ob.entry(c["id"])["seq"] == 6                      # the queued entry continues after the place taken
    assert ob.on_ack(c["id"], 2, 1, 12)                       # an ack of another epoch moves the entry there
    assert (ob.entry(c["id"])["epoch"], ob.entry(c["id"])["seq"]) == (2, 1)
    d = ob.append(new_entry_id(), "period.end", body(1, 1200))
    assert (d["epoch"], d["seq"]) == (2, 2)                 # new entries continue in the newest epoch
    ob.on_nack(d["id"], "id-conflict")                        # the id exists with another type or body: this entry only
    assert ob.entry(d["id"])["state"] == "refused" and ob.entry(d["id"])["code"] == "id-conflict"


def test_outbox_recovery_starts_a_new_epoch_when_the_relay_is_ahead():
    ob = Outbox(None)
    ids = [ob.append(new_entry_id(), "period.start", body(i, 0))["id"] for i in (1, 2)]
    ob.on_ack(ids[0], 1, 1, 5)
    ob.on_welcome(1, 7)                      # the relay holds seq 7 in epoch 1, the Pi knows 2: its journal was lost
    assert [(e["epoch"], e["seq"]) for e in ob.queued()] == [(2, 1)] and ob.get("epoch") == 2
    same = Outbox(None)
    e = same.append(new_entry_id(), "period.start", body())
    same.on_welcome(1, 1)                    # the relay holds 1 and the Pi knows its queued 1: a lost ack, no new epoch
    assert same.entry(e["id"])["state"] == "queued" and same.get("epoch") == 1     # sent again, the dup ack follows
    empty = Outbox(None)
    empty.on_welcome(4, 9)                   # nothing queued: the next entry starts epoch 5
    assert empty.get("epoch") == 5
    n = empty.append(new_entry_id(), "period.start", body())
    assert (n["epoch"], n["seq"]) == (5, 1)
    r = Outbox(None)
    x = [r.append(new_entry_id(), "period.start", body(i, 0))["id"] for i in (1, 2, 3)]
    r.on_ack(x[0], 1, 1, 5)
    r.on_resend(1, 6)                        # a resend asks for a seq the Pi does not have
    assert r.get("epoch") == 2 and [(e["epoch"], e["seq"]) for e in r.queued()] == [(2, 1), (2, 2)]
    q = Outbox(None)
    y = [q.append(new_entry_id(), "period.start", body(i, 0))["id"] for i in (1, 2, 3)]
    q.on_ack(y[0], 1, 1, 5)
    q.on_resend(1, 2)                        # it has them: they go out again, no new epoch
    assert q.get("epoch") == 1 and [e["seq"] for e in q.queued()] == [2, 3]


def test_outbox_anchor_revision_survives(tmp_path):
    path = tmp_path / "o.json"
    ob = Outbox(path)
    assert ob.next_rev() == 1 and ob.next_rev() == 2
    assert ob.next_rev(floor=10) == 11
    ob.reset()                                # a new link: entries go, the revision keeps counting
    assert Outbox(path).next_rev() == 12


# ---- clock feed -------------------------------------------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.t = 1000.0


def feed(tracker, board, mono):
    return tracker.feed(read_clock(board, mono))


def periods(events):
    return [(e.type, e.period, e.gs) for e in events if isinstance(e, PeriodEvent)]


def test_tracker_period_start_end_and_intermission():
    b = Scoreboard()                     # default preset: 3 x 20 min
    tr = ClockTracker()
    t = 100.0
    first = feed(tr, b, t)
    assert periods(first) == [] and isinstance(first[-1], AnchorEvent)     # the first sample is an anchor
    b.begin_game()
    b.clock.start(t)
    b._end_pregame()
    ev = feed(tr, b, t + 0.1)
    assert periods(ev) == [("period.start", 1, 0)]
    assert any(isinstance(e, AnchorEvent) and e.running for e in ev)
    b.clock.stop(t + 600)
    ev = feed(tr, b, t + 600.1)
    assert [e for e in ev if isinstance(e, AnchorEvent)][0].stopped
    b.start_intermission(60)             # a manual intermission inside the period: no period end
    assert b.intermission_resumes and periods(feed(tr, b, t + 601)) == []
    b.start_clock()                      # resumes period 1: no new start
    assert periods(feed(tr, b, None)) == []
    b.end_period()
    assert periods(feed(tr, b, None)) == [("period.end", 1, 1200)]
    assert periods(feed(tr, b, None)) == []                     # once
    b.start_clock()                      # leaves the intermission: period 2
    assert periods(feed(tr, b, None)) == [("period.start", 2, 1200)]
    b.end_period()
    b.start_clock()
    b.end_period()                       # the last period: final, all between two samples
    assert periods(feed(tr, b, None)) == [("period.end", 2, 2400), ("period.start", 3, 2400),
                                          ("period.end", 3, 3600)]


def test_tracker_coalesced_changes_and_set_anchor():
    b = Scoreboard()
    tr = ClockTracker()
    feed(tr, b, 10.0)
    b.begin_game()
    b.start_clock()
    b.stop_clock()                       # start and stop between two samples: still a period start
    ev = feed(tr, b, None)
    assert periods(ev) == [("period.start", 1, 0)]
    b.set_clock_display(300)             # a set while stopped: a new anchor
    ev = feed(tr, b, None)
    anchors = [e for e in ev if isinstance(e, AnchorEvent)]
    assert anchors and anchors[0].gs_ms == 300_000 and not anchors[0].running
    assert feed(tr, b, None) == []       # nothing changed: nothing


def test_tracker_overtime_numbering_in_a_two_period_game():
    b = Scoreboard()
    b.periods = 2                        # a 2-period game: periods 1 and 2, the first overtime is 3, the second 4
    tr = ClockTracker()
    feed(tr, b, None)
    b.begin_game()
    for _ in range(2):
        b.start_clock()
        b.end_period()
    regular = b.clock.period_length
    feed(tr, b, None)
    b.start_overtime(5)
    b.start_clock()
    assert periods(feed(tr, b, None)) == [("period.start", 3, int(2 * regular))]
    b.end_period()
    assert periods(feed(tr, b, None)) == [("period.end", 3, int(2 * regular + 300))]
    b.start_overtime(5)
    b.start_clock()
    assert periods(feed(tr, b, None)) == [("period.start", 4, int(2 * regular + 300))]


def test_tracker_overtime_new_game_and_adopt():
    b = Scoreboard()
    tr = ClockTracker()
    feed(tr, b, None)
    b.begin_game()
    for _ in range(3):
        b.start_clock()
        b.end_period()
    feed(tr, b, None)
    b.start_overtime(5)
    b.start_clock()
    ev = periods(feed(tr, b, None))
    assert ev == [("period.start", 4, 3600)]
    b.end_period()
    assert periods(feed(tr, b, None)) == [("period.end", 4, 3900)]
    b.start_overtime(5)                  # the second overtime of a 3-period game: 5 (N + k)
    b.start_clock()
    assert periods(feed(tr, b, None)) == [("period.start", 5, 3900)]
    b.end_period()
    assert periods(feed(tr, b, None)) == [("period.end", 5, 4200)]
    b.reset()                            # a new game: a new epoch
    ev = feed(tr, b, None)
    assert any(isinstance(e, NewGame) for e in ev)
    late = Scoreboard()                  # paired in the middle of period 2: no start for what came before
    late.begin_game()
    late.start_clock()
    late.end_period()
    late.start_clock()
    tr2 = ClockTracker()
    tr2.adopt(read_clock(late))
    assert periods(tr2.feed(read_clock(late))) == []
    late.end_period()
    assert periods(tr2.feed(read_clock(late))) == [("period.end", 2, 2400)]
    restored = ClockTracker(tr2.state())  # the tracker state survives a restart (outbox)
    assert periods(restored.feed(read_clock(late))) == []


def test_outbox_welcome_and_resend_never_mark_unacked_entries_stored():
    ob = Outbox(None)
    ids = [ob.append(new_entry_id(), "period.start", body(i, 0))["id"] for i in (1, 2, 3)]
    ob.on_welcome(1, 2)                                      # lastSeq 2: entries 1 and 2 are queued below it
    assert [(e["state"], e["seq"]) for e in ob.entries()] == [("queued", 1), ("queued", 2), ("queued", 3)]
    ob.on_nack(ids[1], "seq-conflict")                       # the relay holds another entry at that place
    assert ob.entry(ids[1])["epoch"] == 2 and ob.entry(ids[1])["state"] == "queued"      # renumber-into-new-epoch path
    r = Outbox(None)
    x = [r.append(new_entry_id(), "period.start", body(i, 0))["id"] for i in (1, 2, 3)]
    r.on_resend(1, 3)                                        # the relay holds up to 2
    assert [(e["state"], e["seq"]) for e in r.entries()] == [("queued", 1), ("queued", 2), ("queued", 3)]
    assert r.on_ack(x[0], 1, 1, 5) and r.entry(x[0])["state"] == "stored"
    assert r.entry(x[2])["seq"] == 3                         # the queued entries keep the relay's numbering
