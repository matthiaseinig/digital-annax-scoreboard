"""hockey-online relay, Pi side, against a strict local fake relay (tests/ho_relay_fakes.py): pairing, anchor with the
server offset, period entries from the scoreboard, results, link drop and reconnect, restart, unpair, final closes."""
import asyncio
import json
import logging
import os
import stat
import time

import pytest
from ho_relay_fakes import FakeRelay, wait_for

from stadionuhr.config import Config
from stadionuhr.horelay import HoRelay, RelayError
from stadionuhr.horelay.outbox import Outbox
from stadionuhr.horelay.session import Session
from stadionuhr.horelay.timesync import OffsetEstimator
from stadionuhr.horelay.ulid import new_entry_id
from stadionuhr.state import Scoreboard

FAST = {"sample_s": 0.02, "backoff": (0.05, 0.1, 0.2), "ping_first_s": 0.05, "ping_every_s": 30.0,
        "ack_timeout_s": 2.0}


class Wall:
    def __init__(self, hhmm=(19, 31)):
        self.v = hhmm

    def hhmm(self):
        return self.v


@pytest.fixture
def fake():
    relay = FakeRelay()
    yield relay
    relay.close()


@pytest.fixture
def rig(tmp_path, fake):
    made = []

    def make(board=None, data=None, wall=None, **kw):
        cfg = Config(data or tmp_path / "data")
        r = HoRelay(cfg, data or tmp_path / "data", board=board or Scoreboard(), wallclock=wall,
                    base=fake.base, ws_base=fake.ws_base, **{**FAST, **kw})
        r.start()
        made.append(r)
        return r
    yield make
    for r in made:
        r.close(3.0)
        assert r._thread is None or not r._thread.is_alive()


def paired(fake, rig, **kw):
    link_id, code = fake.create_link()
    r = rig(**kw)
    st = r.pair(code)
    assert st["paired"] and st["link"] == link_id[:4]
    wait_for(lambda: r.status()["state"] == "online", what="online")
    return r, fake.room(link_id)


def test_pair_stores_token_secretly_and_sends_no_origin(fake, rig, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    r, room = paired(fake, rig)
    rec = r.config.get("ho_relay")
    assert len(rec["token"]) == 43
    cfg = tmp_path / "data" / "config.json"
    assert stat.S_IMODE(os.stat(cfg).st_mode) == 0o600
    red = fake.redeems[-1]
    assert red["path"] == "/api/tk/v1/redeem" and "Origin" not in red["headers"]
    assert red["headers"]["Content-Type"] == "application/json"
    hs = fake.handshakes[-1]["headers"]
    assert hs["Authorization"] == "Bearer " + rec["token"] and "Origin" not in hs
    assert hs["Sec-WebSocket-Protocol"] == "tk.v3, tk.v2, tk.v1"
    assert rec["token"] not in str(r.status())
    assert rec["token"] not in caplog.text                     # never logged, not even by websockets at DEBUG


def test_pair_errors(fake, rig):
    r = rig()
    with pytest.raises(RelayError) as e:
        r.pair("7KQ2-M9X")                                     # malformed: no request at all
    assert e.value.code == "bad_code" and fake.redeems == []
    with pytest.raises(RelayError) as e:
        r.pair("7KQ2-M9XD")                                    # unknown at the relay
    assert e.value.code == "code_unknown" and e.value.status == 404
    _, code = fake.create_link()
    r.pair(code)
    with pytest.raises(RelayError) as e:
        r.pair(code)
    assert e.value.code == "already_paired"
    r2 = rig(data=r.outbox.path.parent.parent / "other")
    with pytest.raises(RelayError) as e:
        r2.pair(code)                                          # single use
    assert e.value.code == "code_unknown"
    fake.switched_off = True                                   # 404 with the body relay-off, not the not-found of a code
    _, code2 = fake.create_link()
    with pytest.raises(RelayError) as e:
        r2.pair(code2)
    assert e.value.code == "relay_off" and e.value.status == 503
    assert fake.redeems[-1]["path"] == "/api/tk/v1/redeem"


def test_unpaired_does_nothing(fake, rig):
    b = Scoreboard()
    r = rig(board=b)
    b.begin_game()
    b.start_clock()
    assert r._thread is None and r.enqueue("period.start", {"period": 1, "gs": 0}) is None
    assert r.status()["state"] == "unpaired" and r.status()["entries"] == []
    assert fake.handshakes == [] and not r.outbox.path.exists()


def test_anchor_uses_server_time(fake, rig):
    b = Scoreboard()
    r, room = paired(fake, rig, board=b)
    a0 = wait_for(lambda: room.anchor, what="first anchor")          # once after the connect
    assert a0["running"] is False and a0["gsMs"] == 0 and a0["lastStop"] is None
    assert not [m for m in room.pi_sent if m.get("code") == "anchor-time"]
    b.begin_game()
    b.start_clock()
    a1 = wait_for(lambda: room.anchor if room.anchor["rev"] > a0["rev"] else None, what="start anchor")
    assert a1["running"] is True and 0 <= a1["gsMs"] < 1000
    assert abs(a1["atServerMs"] - fake.now_ms()) < 2000                # in server time (skew 123 s), not Pi time
    b.stop_clock()
    a2 = wait_for(lambda: room.anchor if room.anchor["rev"] > a1["rev"] and not room.anchor["running"] else None)
    assert a2["lastStop"] is not None and abs(a2["lastStop"] - fake.now_ms()) < 3000
    assert wait_for(lambda: r.status()["anchor_rev"] == a2["rev"])
    assert r.status()["clock_sync"] == "ok"


def test_period_entries_results_and_host_view(fake, rig):
    b = Scoreboard()
    r, room = paired(fake, rig, board=b, wall=Wall())
    b.begin_game()
    b.start_clock()
    s1 = wait_for(lambda: fake.stored() and fake.stored()[0], what="period.start stored")
    assert (s1["type"], s1["body"], s1["epoch"], s1["seq"]) == ("period.start", {"period": 1, "gs": 0,
                                                                                "wallClock": "19:31"}, 1, 1)
    host = [f for f in room.host_frames if f["t"] == "entry"]
    assert host[0]["entry"]["id"] == s1["id"] and host[0]["entry"]["atServerMs"] == s1["at"]
    wait_for(lambda: r.status()["entries"][0]["state"] == "stored")
    fake.host_result(s1["id"], "waiting")
    wait_for(lambda: r.status()["entries"][0]["label"] == "wartet")
    fake.host_result(s1["id"], "applied")
    wait_for(lambda: r.status()["entries"][0]["label"] == "übernommen")
    b.end_period()
    s2 = wait_for(lambda: len(fake.stored()) == 2 and fake.stored()[1])
    assert (s2["type"], s2["body"]["gs"], s2["seq"]) == ("period.end", 1200, 2)
    fake.host_result(s2["id"], "rejected", "engine.no-period")
    st = wait_for(lambda: r.status()["entries"][1]["state"] == "rejected" and r.status())
    assert st["entries"][1]["code"] == "engine.no-period" and st["entries"][1]["label"] == "abgelehnt"
    fake.host_mode("live")
    wait_for(lambda: r.status()["mode"] == "live")


def test_no_wall_clock_while_unsynchronised(fake, rig):
    b = Scoreboard()
    r, room = paired(fake, rig, board=b, wall=Wall(None))
    b.begin_game()
    b.start_clock()
    s1 = wait_for(lambda: fake.stored() and fake.stored()[0])
    assert s1["body"] == {"period": 1, "gs": 0}


def test_link_drop_reconnects_and_resends(fake, rig):
    b = Scoreboard()
    r, room = paired(fake, rig, board=b)
    b.begin_game()
    b.start_clock()
    s1 = wait_for(lambda: fake.stored() and fake.stored()[0])
    fake.refuse_ws = True                      # offline: the relay cannot be reached for a while
    fake.drop_pi()
    wait_for(lambda: r.status()["state"] == "offline", what="offline")
    b.end_period()                             # recorded while offline
    wait_for(lambda: r.status()["pending"] == 1, what="queued locally")
    fake.host_result(s1["id"], "applied")      # a result while the Pi is away
    assert len(fake.stored()) == 1
    fake.refuse_ws = False
    s2 = wait_for(lambda: len(fake.stored()) == 2 and fake.stored()[1], what="resent after reconnect")
    assert (s2["type"], s2["seq"]) == ("period.end", 2)
    wait_for(lambda: r.status()["entries"][0]["state"] == "applied", what="pulled result")
    assert room.connects >= 2


def test_lost_ack_and_lost_entry_are_repaired(fake, rig):
    b = Scoreboard()
    r, room = paired(fake, rig, board=b)
    room.drop_next.add("entry")                # the entry frame is lost on the way: the ack timeout sends it again
    b.begin_game()
    b.start_clock()
    s1 = wait_for(lambda: fake.stored() and fake.stored()[0], timeout=10, what="entry after the ack timeout")
    assert s1["seq"] == 1
    wait_for(lambda: r.status()["pending"] == 0)


def test_outbox_survives_restart(fake, rig, tmp_path):
    b = Scoreboard()
    r, room = paired(fake, rig, board=b)
    fake.refuse_ws = True
    fake.drop_pi()
    wait_for(lambda: r.status()["state"] == "offline")
    b.begin_game()
    b.start_clock()
    wait_for(lambda: r.status()["pending"] == 1)
    rev_before = r.outbox.get("rev")
    r.close(3.0)                               # power cut / restart
    fake.refuse_ws = False
    r2 = rig(board=b)                          # same data folder: same token, same outbox
    s1 = wait_for(lambda: fake.stored() and fake.stored()[0], what="sent after restart")
    assert s1["type"] == "period.start" and s1["body"]["period"] == 1
    wait_for(lambda: room.anchor and room.anchor["rev"] > rev_before, what="anchor rev keeps rising")
    b.end_period()
    wait_for(lambda: len(fake.stored()) == 2)
    assert [e["type"] for e in fake.stored()] == ["period.start", "period.end"]   # no second period start
    wait_for(lambda: r2.status()["pending"] == 0, what="nothing pending after the second entry")


def test_unpair_ends_link_for_both(fake, rig):
    r, room = paired(fake, rig)
    out = r.unpair()
    assert out["end_confirmed"] is True and out["end_pending"] is False and out["state"] == "ended"
    assert r.config.get("ho_relay") is None
    assert {"t": "ended", "by": "pi"} in room.host_frames and room.link_id not in fake.rooms
    wait_for(lambda: r._thread is None, what="thread stops when unpaired")


def test_unpair_offline_is_sent_later(fake, rig):
    r, room = paired(fake, rig)
    fake.refuse_ws = True
    fake.drop_pi()
    wait_for(lambda: r.status()["state"] == "offline")
    out = r.unpair(wait_s=0.3)
    assert out["end_confirmed"] is False and out["end_pending"] is True and out["state"] == "ending"
    fake.refuse_ws = False
    wait_for(lambda: r.config.get("ho_relay") is None, what="end delivered once online")
    assert {"t": "ended", "by": "pi"} in room.host_frames


def test_host_end_and_wiped_link_are_final(fake, rig):
    r, room = paired(fake, rig)
    fake.end_by_host()
    wait_for(lambda: r.status()["state"] == "ended", what="ended by host")
    assert r.status()["ended"]["reason"] == "ended-host" and r.config.get("ho_relay") is None
    n = len(fake.handshakes)
    link_id, code = fake.create_link()
    r.pair(code)
    wait_for(lambda: r.status()["state"] == "online")
    fake.wipe(link_id)                         # retention: the socket closes with 4000, a connect would get 4404
    wait_for(lambda: r.status()["state"] == "ended")
    assert r.config.get("ho_relay") is None
    before = len(fake.handshakes)
    wait_for(lambda: True)
    import time
    time.sleep(0.5)
    assert len(fake.handshakes) == before and before > n      # no reconnect after a final close


def test_unknown_link_4404_and_wrong_token_4401_drop_the_token(fake, rig):
    r, room = paired(fake, rig)
    fake.refuse_ws = True
    fake.drop_pi()
    wait_for(lambda: r.status()["state"] == "offline")
    fake.rooms.pop(room.link_id)               # wiped while the Pi was away
    fake.refuse_ws = False
    wait_for(lambda: r.status()["state"] == "ended", what="4404")
    assert r.status()["ended"]["reason"] == "gone" and r.config.get("ho_relay") is None
    link_id, code = fake.create_link()
    r.pair(code)
    wait_for(lambda: r.status()["state"] == "online")
    fake.refuse_ws = True
    fake.drop_pi()
    wait_for(lambda: r.status()["state"] == "offline")
    fake.room(link_id).pi_hash = "0" * 64      # the relay no longer knows this token
    fake.refuse_ws = False
    wait_for(lambda: r.status()["state"] == "ended", what="4401")
    assert r.status()["ended"]["reason"] == "bad-token"


def test_final_mode_refuses_new_entries_visibly(fake, rig):
    b = Scoreboard()
    r, room = paired(fake, rig, board=b)
    fake.host_mode("final")
    wait_for(lambda: r.status()["mode"] == "final")
    b.begin_game()
    b.start_clock()
    st = wait_for(lambda: r.status()["entries"] and r.status()["entries"][0]["state"] == "refused" and r.status())
    assert st["entries"][0]["code"] == "final" and st["entries"][0]["label"] == "abgelehnt"
    assert fake.stored() == []
    fake.host_mode("live")                      # the scorekeeper reopened the game: the refused entry is sent again
    s1 = wait_for(lambda: fake.stored() and fake.stored()[0], what="accepted after reopening")
    assert (s1["type"], s1["seq"]) == ("period.start", 1)
    wait_for(lambda: r.status()["entries"][0]["state"] == "stored")


def test_replaced_socket_stands_down_and_never_reconnects(fake, rig):
    r, room = paired(fake, rig)
    fake.replace_pi()                           # 4001: another socket of this token is live, this one stands down
    wait_for(lambda: r.status()["state"] == "ended", what="stand down after 4001")
    assert r.status()["ended"]["reason"] == "replaced" and r.config.get("ho_relay") is None
    before = len(fake.handshakes)
    time.sleep(0.5)
    assert len(fake.handshakes) == before and room.connects == 1


def test_relay_budget_end_4029_is_final(fake, rig):
    r, room = paired(fake, rig)
    fake.end_by_relay()                         # the daily budget is spent: ended by relay, close 4029
    wait_for(lambda: r.status()["state"] == "ended", what="4029")
    assert r.status()["ended"]["reason"] == "ended-relay" and r.config.get("ho_relay") is None
    before = len(fake.handshakes)
    time.sleep(0.5)
    assert len(fake.handshakes) == before       # the link is gone: no reconnect


def test_switched_off_relay_is_retried_with_backoff(fake, rig):
    r, room = paired(fake, rig)
    fake.switched_off = True                    # HTTP 404 relay-off on the upgrade (not a final 4404)
    fake.drop_pi()
    wait_for(lambda: r.status()["state"] == "offline" and r.status()["error"] == "relay-off", what="relay-off seen")
    assert r.config.get("ho_relay") is not None
    n = len(fake.handshakes)
    wait_for(lambda: len(fake.handshakes) >= n + 2, what="retries")
    fake.switched_off = False
    wait_for(lambda: r.status()["state"] == "online", what="back online")
    assert r.config.get("ho_relay") is not None


def test_new_game_starts_a_new_epoch(fake, rig):
    b = Scoreboard()
    r, room = paired(fake, rig, board=b)
    b.begin_game()
    b.start_clock()
    wait_for(lambda: len(fake.stored()) == 1)
    b.stop_clock()
    b.reset()                                  # "Spiel zurücksetzen": a new journal generation
    wait_for(lambda: r.outbox.get("epoch") == 2, what="new epoch seen by the sampler")
    b.begin_game()
    b.start_clock()
    s2 = wait_for(lambda: len(fake.stored()) == 2 and fake.stored()[1])
    assert (s2["epoch"], s2["seq"], s2["type"]) == (2, 1, "period.start")
    wait_for(lambda: r.status()["pending"] == 0, what="the ack of the new epoch's entry")


def test_lost_acks_are_taken_from_the_welcome(fake, rig):
    b = Scoreboard()
    r, room = paired(fake, rig, board=b)
    room.mute_acks = True                      # stored at the relay, the ack never arrives
    b.begin_game()
    b.start_clock()
    wait_for(lambda: len(fake.stored()) == 1)
    assert r.status()["entries"][0]["state"] == "queued"
    room.mute_acks = False
    fake.drop_pi()
    wait_for(lambda: r.status()["entries"] and r.status()["entries"][0]["state"] == "stored", what="welcome lastSeq")
    assert len(fake.stored()) == 1             # not stored twice
    b.end_period()
    s2 = wait_for(lambda: len(fake.stored()) == 2 and fake.stored()[1])
    assert s2["seq"] == 2


def test_burst_stays_below_the_relay_bucket(fake, rig):
    r, room = paired(fake, rig)
    ids = [r.enqueue("period.start", {"period": 1 + i % 9, "gs": i})["id"] for i in range(30)]
    wait_for(lambda: len(fake.stored()) == 30, timeout=20, what="30 entries")
    assert [e["id"] for e in fake.stored()] == ids and [e["seq"] for e in fake.stored()] == list(range(1, 31))
    assert not [m for m in room.pi_sent if m.get("t") == "error"]       # never over the rate limit
    assert not [m for m in room.pi_sent if m.get("t") in ("nack", "resend")]
    with pytest.raises(ValueError):
        r.enqueue("goal.mark", {"period": 1, "gs": 0})                   # outside the P2a allow-list


def prestored(fake, entry_id, body, type_="period.start"):
    """A relay that already holds an entry at epoch 1 seq 1 before the Pi connects (the Pi lost its journal)."""
    link_id, code = fake.create_link()
    room = fake.room(link_id)
    room.entries[(1, 1)] = {"id": entry_id, "type": type_, "body": body, "at": fake.now_ms(), "status": None, "code": None}
    room.epoch, room.last_seq = 1, 1
    return room, code


def test_relay_ahead_of_the_journal_starts_a_new_epoch_and_acks_carry_the_place(fake, rig):
    eid, body = new_entry_id(), {"period": 1, "gs": 0}
    room, code = prestored(fake, eid, body)
    r = rig()
    r.pair(code)
    wait_for(lambda: r.status()["state"] == "online")
    assert r.outbox.get("epoch") == 2                          # recovery: welcome epoch + 1
    r.enqueue("period.start", body, entry_id=eid)              # the relay has this id at another place: acked there
    st = wait_for(lambda: r.status()["entries"][0]["state"] == "stored" and r.status())
    assert (st["entries"][0]["epoch"], st["entries"][0]["seq"]) == (1, 1)
    assert [m for m in room.pi_sent if m.get("t") == "ack"][-1]["dup"] is True
    assert len(fake.stored()) == 1
    y = r.enqueue("period.end", {"period": 1, "gs": 1200})
    wait_for(lambda: len(fake.stored()) == 2)
    assert (fake.stored()[1]["epoch"], fake.stored()[1]["seq"], fake.stored()[1]["id"]) == (2, 1, y["id"])
    assert room.violations == []


def test_id_conflict_refuses_that_entry_only(fake, rig):
    eid = new_entry_id()
    room, code = prestored(fake, eid, {"period": 1, "gs": 0})
    r = rig()
    r.pair(code)
    wait_for(lambda: r.status()["state"] == "online")
    r.enqueue("period.start", {"period": 2, "gs": 1200}, entry_id=eid)     # same id, another body
    ok = r.enqueue("period.end", {"period": 1, "gs": 1200})
    st = wait_for(lambda: r.status()["entries"][0]["state"] == "refused" and r.status())
    assert st["entries"][0]["code"] == "id-conflict"
    wait_for(lambda: len(fake.stored()) == 2)
    assert fake.stored()[1]["id"] == ok["id"]


def test_lost_journal_after_a_restart_starts_a_new_epoch(fake, rig, tmp_path):
    r, room = paired(fake, rig)
    r.enqueue("period.start", {"period": 1, "gs": 0})
    wait_for(lambda: len(fake.stored()) == 1)
    r.close(3.0)
    r.outbox.path.unlink()                                     # the outbox file is gone, the token is not
    r2 = rig()
    wait_for(lambda: r2.status()["state"] == "online")
    e = r2.enqueue("period.end", {"period": 1, "gs": 1200})
    wait_for(lambda: len(fake.stored()) == 2)
    assert (fake.stored()[1]["epoch"], fake.stored()[1]["seq"], fake.stored()[1]["id"]) == (2, 1, e["id"])


def test_pull_takes_25_results_at_a_time_and_pulls_again(fake, rig):
    fake.refuse_ws = True                                      # redeem works, the socket is refused: all offline
    link_id, code = fake.create_link()
    r = rig()
    r.pair(code)
    room = fake.room(link_id)
    for i in range(1, 31):                                     # 30 entries the relay holds, all with a result
        e = r.outbox.append(new_entry_id(), "period.start", {"period": 1 + i % 9, "gs": i})
        r.outbox.on_ack(e["id"], 1, i, 1)
        room.entries[(1, i)] = {"id": e["id"], "type": e["type"], "body": e["body"], "at": 1, "status": "applied",
                                "code": None}
    room.epoch, room.last_seq = 1, 30
    fake.refuse_ws = False
    wait_for(lambda: all(e["state"] == "applied" for e in r.status()["entries"]) and len(r.status()["entries"]) == 30,
             what="30 results pulled")
    pulls = [m for m in map(__import__("json").loads, room.pi_frames) if m["t"] == "pull"]
    assert [(m["epoch"], m["fromSeq"]) for m in pulls] == [(1, 1), (1, 26)]
    assert [len(m["results"]) for m in room.pi_sent if m.get("t") == "results"] == [25, 5]
    assert room.violations == []


def test_second_period_end_is_merged(fake, rig):
    r, room = paired(fake, rig)
    room.auto_host = True
    a = r.enqueue("period.end", {"period": 1, "gs": 1200})
    b = r.enqueue("period.end", {"period": 1, "gs": 1210})     # "Drittelende rückgängig" and ended again
    st = wait_for(lambda: all(e["state"] in ("applied", "merged") for e in r.status()["entries"])
                  and len(r.status()["entries"]) == 2 and r.status())
    assert [e["state"] for e in st["entries"]] == ["applied", "merged"] and st["entries"][1]["label"] == "zusammengeführt"
    assert (a["id"], b["id"]) == (st["entries"][0]["id"], st["entries"][1]["id"])


class StubConn:
    def __init__(self):
        self.sent = []

    async def send(self, text):
        self.sent.append(text)

    async def close(self):
        pass

    def __aiter__(self):
        return self

    async def __anext__(self):
        await asyncio.sleep(3600)


def run_session(coro_fn, status_log=None, **kw):
    async def go():
        conn = StubConn()
        status = status_log if status_log is not None else []
        s = Session(conn, Outbox(None), OffsetEstimator(), anchor=lambda: None, last_stop=lambda: None,
                    status=lambda **k: status.append(k), ending=lambda: False, **kw)
        await coro_fn(s, conn)
    asyncio.run(go())


def test_rate_error_names_the_dropped_entry_and_only_it_is_sent_again():
    a, b = new_entry_id(), new_entry_id()

    async def body(s, conn):
        s.inflight.update({a: 1.0, b: 1.0})
        assert s._handle({"t": "error", "code": "rate", "id": a}) is None
        assert list(s.inflight) == [b]                          # the entry that arrived stays in flight
        s.inflight.clear()
        s.anchor_sent, s.anchor_acked, s.anchor_dirty = 5, None, False
        s._handle({"t": "error", "code": "rate"})               # no id: an anchor, ping or pull was dropped
        assert s.anchor_dirty is True and s.pull_due is True
    run_session(body)


def test_anchor_time_nack_of_an_older_anchor_is_ignored():
    async def body(s, conn):
        s.anchor_sent, s.anchor_dirty, s.anchor_tries = 7, False, 0
        s._handle({"t": "nack", "id": None, "seq": None, "code": "anchor-time", "rev": 6})   # a late answer of rev 6
        assert s.anchor_dirty is False and s.anchor_tries == 0
        s._handle({"t": "nack", "id": None, "seq": None, "code": "anchor-time", "rev": 7})
        assert s.anchor_dirty is True and s.anchor_tries == 1
    run_session(body)


def test_pi_pacing_stays_below_the_relay_bucket():
    from stadionuhr.horelay import session as sess
    assert sess.PACE_BURST <= 5 and sess.PACE_PER_S <= 5.0     # the relay's Pi bucket: 5 at once, 5 a second


# ---- review round: link id, unacked entries, reopen while offline, stored base, 401, end retry, backoff ---------------
LINK_A, LINK_B = "A" * 22, "B" * 22


def welcome_msg(link_id=LINK_A, mode="live", epoch=1, last_seq=0):
    return {"t": "welcome", "v": 1, "role": "pi", "linkId": link_id, "serverNow": 1, "peer": True, "epoch": epoch,
            "lastSeq": last_seq, "anchor": None, "mode": mode}


def test_welcome_of_another_link_is_closed_without_resume_or_journal():
    seen = []

    async def body(s, conn):
        s.outbox.append(new_entry_id(), "period.start", {"period": 1, "gs": 0})
        end = s._handle(welcome_msg(LINK_B, epoch=3, last_seq=9))
        assert end is not None and (end.final, end.reason, end.welcomed) == (False, "wrong-link", False)
        assert s.welcomed is False and s.outbox.get("relay_epoch") == 0     # nothing journaled, nothing resumed
        assert s.outbox.queued()[0]["epoch"] == 1
    run_session(body, status_log=seen, link_id=LINK_A)
    assert {"error": "falscher Link"} in seen


def test_wrong_link_welcome_keeps_the_token_shows_an_error_and_backs_off(fake, rig):
    link_id, code = fake.create_link()
    r = rig()
    r.pair(code)
    wait_for(lambda: r.status()["state"] == "online")
    fake.room(link_id).welcome_link_id = LINK_B
    fake.drop_pi()
    st = wait_for(lambda: r.status()["error"] == "falscher Link" and r.status(), what="wrong link error")
    assert st["state"] != "ended" and r.config.get("ho_relay") is not None       # the token stays
    assert st["state"] in ("offline", "connecting", "wrong_link")
    time.sleep(0.4)
    assert r.status()["state"] != "online"
    assert r.status()["retry_in_s"] is not None or r.status()["state"] == "wrong_link"   # backing off, or parked


def test_unacked_entry_below_the_welcome_last_seq_is_sent_again_and_stored_by_the_dup_ack(fake, rig):
    b = Scoreboard()
    r, room = paired(fake, rig, board=b)
    room.mute_acks = True
    b.begin_game()
    b.start_clock()
    wait_for(lambda: len(fake.stored()) == 1)
    room.mute_acks = False
    fake.drop_pi()
    wait_for(lambda: any(f.get("dup") for f in room.pi_sent if f["t"] == "ack"), what="dup ack of the resent entry")
    wait_for(lambda: r.status()["entries"][0]["state"] == "stored")
    assert len(fake.stored()) == 1


def test_unacked_entry_never_stored_at_the_relay_is_not_called_stored_by_the_welcome():
    ob = Outbox(None)
    e = ob.append(new_entry_id(), "period.start", {"period": 1, "gs": 0})
    ob.on_welcome(1, 1)                       # another entry holds place 1 at the relay
    assert ob.entry(e["id"])["state"] == "queued"
    ob.on_nack(e["id"], "seq-conflict")
    assert ob.entry(e["id"])["state"] == "queued" and ob.entry(e["id"])["epoch"] == 2


def test_welcome_in_live_mode_sends_final_refused_entries_again():
    async def body(s, conn):
        e = s.outbox.append(new_entry_id(), "period.start", {"period": 1, "gs": 0})
        s.outbox.on_nack(e["id"], "final")
        assert s.outbox.entry(e["id"])["state"] == "refused"
        s._handle(welcome_msg(mode="final"))
        assert s.outbox.entry(e["id"])["state"] == "refused"                # still Final: stays refused
        s._handle(welcome_msg(mode="live"))                                  # reopened while the Pi was offline
        assert s.outbox.entry(e["id"])["state"] == "queued"
    run_session(body, link_id=LINK_A)


def test_ws_url_comes_from_the_stored_base_not_the_environment(tmp_path):
    cfg = Config(tmp_path / "data")
    r = HoRelay(cfg, tmp_path / "data", base="http://127.0.0.1:9", ws_base="http://127.0.0.1:10")
    link = "L" * 22
    assert r._ws_url({"link_id": link, "base": "https://my.hockeyonline.app"}) == f"wss://my.hockeyonline.app/api/tk/v1/links/{link}/ws"
    assert r._ws_url({"link_id": link, "base": "http://127.0.0.1:9"}) == f"ws://127.0.0.1:10/api/tk/v1/links/{link}/ws"
    assert r._ws_url({"link_id": link}) == f"ws://127.0.0.1:10/api/tk/v1/links/{link}/ws"   # an old record: configured


def test_handshake_401_keeps_the_token_and_retries_with_backoff(fake, rig):
    r, room = paired(fake, rig)
    fake.refuse_ws = True
    fake.drop_pi()
    wait_for(lambda: r.status()["state"] == "offline")
    fake.refuse_ws, fake.refuse_status = False, 401
    st = wait_for(lambda: r.status()["error"] == "http-401" and r.status(), what="visible 401")
    assert st["state"] in ("offline", "connecting") and r.config.get("ho_relay") is not None and st["ended"] is None
    n = len(fake.handshakes)
    wait_for(lambda: len(fake.handshakes) > n + 1, what="retried")
    fake.refuse_status = None                                               # the proxy is gone: the link comes back
    wait_for(lambda: r.status()["state"] == "online", what="online again")


def test_unacknowledged_end_is_sent_again_at_most_three_times():
    async def body(s, conn):
        s._ending = lambda: True
        s._handle(welcome_msg(LINK_A))
        task = asyncio.ensure_future(s._sender())
        for _ in range(6):
            s.wake()
            await asyncio.sleep(0.05)
            s._handle({"t": "error", "code": "rate"})                        # no id: the end was dropped
            await asyncio.sleep(0.05)
        task.cancel()
        ends = [x for x in conn.sent if json.loads(x)["t"] == "end"]
        assert len(ends) == 3
    run_session(body, link_id=LINK_A)


def test_backoff_resets_only_after_a_link_that_stayed_up(tmp_path):
    from stadionuhr.horelay.session import SessionEnd
    clock = {"t": 0.0}
    r = HoRelay(Config(tmp_path / "data"), tmp_path / "data", base="http://127.0.0.1:9", mono=lambda: clock["t"],
                backoff=(1.0, 2.0, 5.0, 10.0), stable_s=60.0)
    r.config.set("ho_relay", {"link_id": "L" * 22, "token": "T" * 43, "base": r.base, "gen": "g"})
    uptimes = iter([5, 5, 5, 61, 5])
    delays = []

    async def fake_connect(rec):
        clock["t"] += next(uptimes)
        return SessionEnd(False, 1011, "closed", True)

    async def fake_sleep(delay, rec):
        delays.append(delay)
        if len(delays) == 5:
            r._stop.set()

    r._connect_once, r._sleep_unless_new_link = fake_connect, fake_sleep
    asyncio.run(r._link_loop())
    assert delays == [1.0, 2.0, 5.0, 1.0, 2.0]            # a flapping link climbs; a 61 s one starts over


# ---- review round 2: end reopen, wrong link halt, allowed base, outbox types --------------------------------------------
def test_rate_error_reopens_an_outstanding_end_even_when_another_frame_went_out_after_it():
    async def body(s, conn):
        s._ending = lambda: True
        s._handle(welcome_msg(LINK_A))
        task = asyncio.ensure_future(s._sender())
        s.wake()
        await asyncio.sleep(0.05)
        assert s.end_sent is True
        await s._send(json.dumps({"t": "ping", "c": 1}))                      # a ping went out after the end
        s._handle({"t": "error", "code": "rate"})                              # the end is still unanswered: again
        await asyncio.sleep(0.05)
        assert len([x for x in conn.sent if json.loads(x)["t"] == "end"]) == 2
        task.cancel()
    run_session(body, link_id=LINK_A)


def test_end_without_an_answer_within_the_ack_timeout_is_sent_again_at_most_three_times():
    clock = {"t": 0.0}

    async def body(s, conn):
        s._ending = lambda: True
        s._handle(welcome_msg(LINK_A))
        tasks = [asyncio.ensure_future(s._sender()), asyncio.ensure_future(s._watchdog())]
        s.wake()
        for _ in range(8):
            await asyncio.sleep(0.06)
            clock["t"] += 5.0                                                  # no `ended` comes back
        for t in tasks:
            t.cancel()
        assert len([x for x in conn.sent if json.loads(x)["t"] == "end"]) == 3
    run_session(body, link_id=LINK_A, ack_timeout_s=0.1, mono=lambda: clock["t"])


def test_rate_error_without_an_outstanding_end_never_sets_one():
    async def body(s, conn):
        s.last_t = "end"
        s._handle({"t": "error", "code": "rate"})
        assert s.end_sent is False
    run_session(body, link_id=LINK_A)


def test_three_wrong_links_halt_the_link_keep_the_token_and_unpair_clears_locally(fake, rig):
    link_id, code = fake.create_link()
    r = rig()
    r.pair(code)
    wait_for(lambda: r.status()["state"] == "online")
    token = r.config.get("ho_relay")["token"]
    fake.room(link_id).welcome_link_id = LINK_B
    fake.drop_pi()
    st = wait_for(lambda: r.status()["state"] == "wrong_link" and r.status(), what="halted on a wrong link")
    assert st["error"] == "falscher Link, bitte neu koppeln" and r.config.get("ho_relay")["token"] == token
    n = len(fake.handshakes)
    time.sleep(0.6)
    assert len(fake.handshakes) == n and r.status()["state"] == "wrong_link"       # no further upgrades
    out = r.unpair(wait_s=1.0)
    assert r.config.get("ho_relay") is None and out["end_confirmed"] is False and out["end_pending"] is False
    assert out["state"] == "ended"


def test_wrong_link_halt_allows_pairing_again(fake, rig):
    link_id, code = fake.create_link()
    r = rig()
    r.pair(code)
    wait_for(lambda: r.status()["state"] == "online")
    fake.room(link_id).welcome_link_id = LINK_B
    fake.drop_pi()
    wait_for(lambda: r.status()["state"] == "wrong_link")
    link2, code2 = fake.create_link()
    r.pair(code2)
    wait_for(lambda: r.status()["state"] == "online", what="online with the new link")
    assert r.status()["link"] == link2[:4] and r.status()["error"] is None


def test_unpair_before_any_welcome_clears_locally_without_waiting(fake, rig):
    link_id, code = fake.create_link()
    fake.refuse_ws = True
    r = rig()
    r.pair(code)
    t0 = time.monotonic()
    out = r.unpair(wait_s=5.0)
    assert time.monotonic() - t0 < 2.0 and r.config.get("ho_relay") is None
    assert out["end_confirmed"] is False and out["end_pending"] is False


def test_stored_base_must_be_an_https_origin_on_an_allowed_host(tmp_path):
    cfg = Config(tmp_path / "data")
    r = HoRelay(cfg, tmp_path / "data", base="http://127.0.0.1:9", ws_base="http://127.0.0.1:10")
    link = "L" * 22
    ok = r._ws_url({"link_id": link, "base": "https://my.hockeyonline.app"})
    assert ok == f"wss://my.hockeyonline.app/api/tk/v1/links/{link}/ws"
    for bad in ("https://evil.example", "http://my.hockeyonline.app", "https://my.hockeyonline.app.evil.example",
                "https://my.hockeyonline.app:8443", "https://user@my.hockeyonline.app", "https://my.hockeyonline.app/x",
                "ws://127.0.0.1:9", 5, ""):
        assert r._ws_url({"link_id": link, "base": bad}) is None, bad


def test_a_refused_stored_base_never_connects_and_shows_a_status(fake, rig):
    link_id, code = fake.create_link()
    r = rig()
    r.pair(code)
    wait_for(lambda: r.status()["state"] == "online")
    rec = r.config.get("ho_relay")
    r.config.set("ho_relay", {**rec, "base": "https://evil.example"})
    fake.drop_pi()
    st = wait_for(lambda: r.status()["error"] == "base-not-allowed" and r.status(), what="refused base")
    assert st["state"] in ("offline", "connecting") and r.config.get("ho_relay")["token"] == rec["token"]
    n = len(fake.handshakes)
    time.sleep(0.4)
    assert len(fake.handshakes) == n


def test_outbox_with_bad_field_types_is_moved_to_corrupt(tmp_path):
    good = {"v": 1, "epoch": 1, "relay_epoch": 0, "relay_last": 0, "rev": 0, "last_stop": None, "tracker": None, "n": 0,
            "entries": []}
    entry = {"id": new_entry_id(), "type": "period.start", "body": {"period": 1, "gs": 0}, "epoch": 1, "seq": 1,
             "state": "queued", "code": None, "at": None, "n": 1}
    bads = [{**good, "epoch": "1"}, {**good, "epoch": True}, {**good, "relay_last": -1}, {**good, "relay_last": 1.5},
            {**good, "rev": None}, {**good, "entries": [{**entry, "seq": "1"}]}, {**good, "entries": [{**entry, "seq": -2}]},
            {**good, "entries": [{**entry, "epoch": None}]}, {**good, "entries": ["x"]},
            {**good, "entries": [{**entry, "state": "bogus"}]}, {**good, "entries": [{**entry, "body": []}]},
            {**good, "epoch": 0}, {**good, "last_stop": "1"}, {**good, "last_stop": 1.5}, {**good, "last_stop": -1},
            {**good, "tracker": "x"}, {**good, "tracker": {"period": "1", "started": True, "ended": False}},
            {**good, "tracker": {"period": 1, "started": 1, "ended": False}}, {**good, "tracker": {"period": 1}},
            {**good, "journal": {"epoch": 0, "seq": 0}}, {**good, "journal": {"epoch": 1}}, {**good, "journal": 3}]
    for i, bad in enumerate(bads):
        d = tmp_path / f"d{i}"
        d.mkdir()
        path = d / "outbox.json"
        path.write_text(json.dumps(bad))
        ob = Outbox(path)
        assert (d / "outbox.json.corrupt").exists() and not path.exists(), bad
        assert ob.get("epoch") == 1 and ob.entries() == []
    d = tmp_path / "ok"
    d.mkdir()
    (d / "outbox.json").write_text(json.dumps({**good, "n": 1, "entries": [entry], "last_stop": 1_795_543_261_000,
                                               "tracker": {"period": 2, "started": True, "ended": False},
                                               "journal": {"epoch": 4, "seq": 0}}))
    assert len(Outbox(d / "outbox.json").entries()) == 1 and not (d / "outbox.json.corrupt").exists()
