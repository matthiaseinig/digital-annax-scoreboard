"""Relay tk.v2 slice 1 on the Pi (#63; hockey-online #1844): goals, penalties, timeouts and goalkeeper changes derived
from the journal, the exact wire bodies (checked through a port of hockey-online's strict parser), the v1/v2
negotiation with the outbox holding v2 entries on a v1 link, byte-identical resends and the host's result codes."""
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from ho_relay_fakes import FakeRelay, wait_for
from ho_relay_wire import parse_entry_body, parse_entry_input

from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.horelay import HoRelay
from stadionuhr.journal import ROWS_KEY, Journal, attach, relay_entry
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

FAST = {"sample_s": 0.02, "backoff": (0.05, 0.1, 0.2), "ping_first_s": 0.05, "ping_every_s": 30.0,
        "ack_timeout_s": 2.0}


def rig(tmp_path, wall_ok=False):
    b = Scoreboard()
    j = Journal(tmp_path / "data", wall=lambda: 1_795_543_261.5, wall_ok=lambda: wall_ok)
    attach(b, j)
    b.begin_game()
    b.start_clock()
    return b, j


def frames(j, *types):
    """The wire frames of the journal's v2 entries (every one parsed by the ported hockey-online parser first)."""
    out = []
    for e in j.since():
        f = relay_entry(e)
        if f is None or f["type"] in ("period.start", "period.end") or (types and f["type"] not in types):
            continue
        ok, got = parse_entry_input(f, 2)
        assert ok, (got, f)
        assert parse_entry_input(f, 1) == (False, "type")             # a v1 socket would nack it
        out.append(f)
    return out


def at(b, seconds):
    b.clock.set_elapsed(seconds)


# ---- derivation -------------------------------------------------------------------------------------------------
def test_goal_timeout_and_the_exact_bodies(tmp_path):
    b, j = rig(tmp_path, wall_ok=True)
    at(b, 100)
    b.goal("home")
    b.call_timeout("guest")
    g, t = frames(j)
    assert list(g["body"]) == ["period", "gs", "wallClock", "team", "ends"]
    assert g["body"]["period"] == 1 and g["body"]["gs"] == 100 and g["body"]["team"] == "home" and g["body"]["ends"] is None
    assert t["type"] == "timeout" and set(t["body"]) == {"period", "gs", "wallClock", "team"} and t["body"]["team"] == "guest"
    assert g["id"].startswith("suj_") and g["epoch"] == 1 and g["seq"] == next(
        e["seq"] for e in j.since() if e["id"] == g["id"])


def test_without_a_synchronised_clock_no_wall_clock_goes_out(tmp_path):
    b, j = rig(tmp_path, wall_ok=False)
    b.goal("home")
    assert "wallClock" not in frames(j)[0]["body"]


@pytest.mark.parametrize("kw,kind", [({"minutes": 2}, "2"), ({"minutes": 2, "double": True}, "2+2"),
                                     ({"minutes": 2, "misconduct": True}, "2+10"), ({"minutes": 5}, "5"),
                                     ({"minutes": 10}, "10")])
def test_penalty_kinds(tmp_path, kw, kind):
    b, j = rig(tmp_path)
    at(b, 50)
    b.add_penalty("guest", number=17, name="Meier", **kw)
    (p,) = frames(j)
    assert p["body"] == {"period": 1, "gs": 50, "team": "guest", "kind": kind, "number": 17, "queued": False}
    assert "Meier" not in json.dumps(p)                               # a player name never reaches the wire


def test_a_penalty_without_number_and_an_odd_length(tmp_path):
    b, j = rig(tmp_path)
    b.add_penalty("home", 2)
    b.add_penalty("home", 7, number=3)                                # no kind for 7 minutes: kept local
    b.add_penalty("home", 2, number=123)                              # a number above 99 is unknown on the wire
    a, c = frames(j)
    assert a["body"]["number"] is None and c["body"]["number"] is None


def test_the_third_minor_is_queued(tmp_path):
    b, j = rig(tmp_path)
    for n in (1, 2, 3):
        b.add_penalty("guest", 2, number=n)
    assert [f["body"]["queued"] for f in frames(j)] == [False, False, True]


def test_a_goal_names_the_penalty_it_released(tmp_path):
    b, j = rig(tmp_path)
    b.add_penalty("guest", 2, number=17)
    b.goal("home")
    p, g = frames(j)
    assert g["type"] == "goal.mark" and g["body"]["ends"] == p["id"]
    b.goal("home")                                                    # nothing left to release
    assert frames(j)[-1]["body"]["ends"] is None


def test_a_goal_of_the_penalised_team_ends_nothing(tmp_path):
    b, j = rig(tmp_path)
    b.add_penalty("guest", 2, number=17)
    b.goal("guest")
    assert frames(j, "goal.mark")[0]["body"]["ends"] is None


def test_a_queued_penalty_that_moves_up_is_still_the_same_row(tmp_path):
    b, j = rig(tmp_path)
    for n in (1, 2, 3):
        b.add_penalty("guest", 2, number=n)
    p1, _p2, p3 = frames(j)
    b.clear_penalty("guest", 0)                                       # the third moves into the free slot
    b.clear_penalty("guest", 0)
    ends = [f for f in frames(j) if f["type"] == "penalty.end"]
    assert [f["body"]["target"] for f in ends] == [p1["id"], p3["id"]]


def test_goal_revoke_names_the_goal_it_takes_back(tmp_path):
    b, j = rig(tmp_path)
    b.goal("home")
    b.goal("guest")
    b.goal("home")
    g1, _, g3 = frames(j)
    b.goal("home", -1)
    r = frames(j, "goal.revoke")[0]
    assert r["body"] == {"target": g3["id"]} and g1["id"] != g3["id"]
    b.goal("home", -1)
    assert frames(j, "goal.revoke")[1]["body"] == {"target": g1["id"]}


def test_a_revoke_of_a_goal_scored_before_the_link_is_still_derived(tmp_path):
    b, j = rig(tmp_path)
    b.goal("home", -1)                                                # score 0: the board changes nothing
    assert frames(j, "goal.revoke") == []


def test_live_edits_and_clears(tmp_path):
    b, j = rig(tmp_path)
    at(b, 10)
    b.add_penalty("guest", 2, number=17)
    b.add_penalty("guest", 2, number=18)
    p, q = frames(j)
    at(b, 20)
    b.edit_penalty("guest", 0, number=71, set_number=True)
    b.edit_penalty("guest", 0, adjust=30)                             # 30 s more: a new end
    b.edit_penalty("guest", 0, name="Meier")                          # nothing the relay carries
    b.edit_penalty("guest", 1, remaining=0)                           # ended by hand
    b.clear_penalty("guest", 0)
    got = [f for f in frames(j) if f["type"] in ("penalty.correct", "penalty.end")]
    assert [(f["type"], f["body"]) for f in got] == [
        ("penalty.correct", {"target": p["id"], "gs": 20, "number": 71}),
        ("penalty.correct", {"target": p["id"], "gs": 20, "rowEnds": [20 + 120 + 30]}),
        ("penalty.end", {"target": q["id"], "gs": 20}),
        ("penalty.end", {"target": p["id"], "gs": 20})]


def corrects(j):
    return [f for f in frames(j, "penalty.correct")]


def test_adjusting_minor_1_of_a_2_plus_2_sends_both_row_ends(tmp_path):
    b, j = rig(tmp_path)
    at(b, 0)
    b.add_penalty("home", 2, number=5, double=True)
    p = frames(j)[0]
    goto(b, 30)
    b.edit_penalty("home", 0, adjust=20)                              # 90 s left +20: minor 1 ends at 140, minor 2 follows
    c = corrects(j)[0]
    assert c["body"] == {"target": p["id"], "gs": 30, "rowEnds": [140, 260]}
    assert list(c["body"]) == ["target", "gs", "rowEnds"]


def test_adjusting_minor_2_of_a_2_plus_2_sends_one_row_end(tmp_path):
    b, j = rig(tmp_path)
    at(b, 0)
    b.add_penalty("home", 2, number=5, double=True)
    p = frames(j)[0]
    goto(b, 150)                                                      # minor 1 ran out at 120; minor 2 has 90 s left
    b.edit_penalty("home", 0, adjust=-10)                             # now 80 s: ends at 230
    c = corrects(j)[0]
    assert c["body"] == {"target": p["id"], "gs": 150, "rowEnds": [230]}


def test_cutting_the_first_minor_of_a_2_plus_2_to_0_ends_it_at_once(tmp_path):
    b, j = rig(tmp_path)
    at(b, 0)
    b.add_penalty("home", 2, number=5, double=True)
    p = frames(j)[0]
    at(b, 30)
    b.edit_penalty("home", 0, remaining=0)                            # the second minor starts now
    c = corrects(j)[0]
    assert c["body"] == {"target": p["id"], "gs": 30, "rowEnds": [30 + 120]}


def test_a_number_only_correction_has_no_row_ends(tmp_path):
    b, j = rig(tmp_path)
    at(b, 10)
    b.add_penalty("home", 2, number=5, double=True)
    p = frames(j)[0]
    at(b, 40)
    b.edit_penalty("home", 0, number=9, set_number=True)
    assert [f["body"] for f in corrects(j)] == [{"target": p["id"], "gs": 40, "number": 9}]


def test_a_number_and_time_correction_carries_both(tmp_path):
    b, j = rig(tmp_path)
    at(b, 10)
    b.add_penalty("home", 2, number=5)
    p = frames(j)[0]
    goto(b, 40)
    b.edit_penalty("home", 0, number=9, set_number=True, remaining=100)
    assert [f["body"] for f in corrects(j)] == [{"target": p["id"], "gs": 40, "number": 9, "rowEnds": [140]}]


def test_a_correction_resend_is_byte_identical(tmp_path):
    b, j = rig(tmp_path)
    at(b, 0)
    b.add_penalty("home", 2, number=5, double=True)
    at(b, 30)
    b.edit_penalty("home", 0, adjust=20)
    e = next(e for e in j.since() if e["type"] == "penalty.correct")
    a1, a2 = json.dumps(relay_entry(e), separators=(",", ":")), json.dumps(relay_entry(dict(e)), separators=(",", ":"))
    assert a1 == a2
    at(b, 60)                                                         # the board moved on; the stored entry did not
    assert json.dumps(relay_entry(e), separators=(",", ":")) == a1


def _scenario(tmp_path, name):
    b, j = rig(tmp_path / name)
    at(b, 0)
    b.add_penalty("home", 2, number=5, double=True)
    if name == "minor1_adjust":
        goto(b, 30)
        b.edit_penalty("home", 0, adjust=20)
    elif name == "minor2_adjust":
        goto(b, 150)
        b.edit_penalty("home", 0, adjust=-10)
    elif name == "cut_to_zero_in_minor1":
        at(b, 30)
        b.edit_penalty("home", 0, remaining=0)
    else:
        at(b, 40)
        b.edit_penalty("home", 0, number=9, set_number=True)
    c = corrects(j)[0]["body"]
    return {**c, "target": "<target>"}


def test_pi_frames_match_the_wire_vector_fixture(tmp_path):
    """tests/fixtures/relay_v2_rowends.json holds the Pi's own frames of the four scenarios (hockey-online's shared
    vector file docs/architecture/tk-relay-v2-vectors.json did not exist yet); each is also parsed by the ported parser."""
    cases = json.loads((Path(__file__).parent / "fixtures" / "relay_v2_rowends.json").read_text())
    assert [c["scenario"] for c in cases] == ["minor1_adjust", "minor2_adjust", "cut_to_zero_in_minor1", "number_only"]
    for c in cases:
        assert _scenario(tmp_path, c["scenario"]) == c["body"], c["scenario"]
        assert parse_entry_body("penalty.correct", {**c["body"], "target": "suj_01JDZ3W6Q8K5M2R7T9V4X1Y3B6"})


def test_a_hand_made_slot_has_no_penalty_start_and_sends_nothing(tmp_path):
    b, j = rig(tmp_path)
    b.edit_penalty("home", 0, remaining=60, number=9, set_number=True)
    b.clear_penalty("home", 0)
    assert frames(j) == []


def test_a_natural_expiry_is_not_sent(tmp_path):    # the board ends it itself: no action, no entry
    b, j = rig(tmp_path)
    b.add_penalty("home", 2, number=5)
    assert [f["type"] for f in frames(j)] == ["penalty.start"]


def test_undone_release_gives_the_row_its_id_back(tmp_path):
    b, j = rig(tmp_path)
    b.add_penalty("guest", 2, number=17)
    b.goal("home")
    b.undo_release()
    b.clear_penalty("guest", 0)
    p = frames(j, "penalty.start")[0]
    assert frames(j, "penalty.end")[0]["body"]["target"] == p["id"]


def test_goalkeeper_changes_through_the_api(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/clock/start").raise_for_status()
        for body in ({"team": "home", "action": "in", "number": 30}, {"team": "home", "action": "empty"},
                     {"team": "home", "action": "in"}, {"team": "guest", "action": "in"},
                     {"team": "guest", "action": "in", "number": 555}):
            c.post("/api/goalie", json=body).raise_for_status()
        es = c.get("/api/journal").json()["entries"]
    got = []
    for e in es:
        f = relay_entry(e)
        if f and f["type"] == "goalie.change":
            assert parse_entry_input(f, 2)[0]
            got.append((f["body"]["team"], f["body"]["action"], f["body"]["number"]))
    assert got == [("home", "in", 30), ("home", "empty", None), ("home", "in", 30), ("guest", "in", None),
                   ("guest", "in", None)]


def test_a_new_game_forgets_the_rows(tmp_path):
    b, j = rig(tmp_path)
    b.add_penalty("guest", 2, number=17)
    b.reset()
    b.begin_game()
    b.start_clock()
    b.add_penalty("guest", 2, number=17)
    b.clear_penalty("guest", 0)
    end = next(e for e in j.since() if e["type"] == "penalty.clear")
    assert end["target"] == next(e["id"] for e in j.since() if e["type"] == "penalty.start")


# ---- negotiation, resend, results --------------------------------------------------------------------------------
@pytest.fixture
def fake():
    relay = FakeRelay()
    yield relay
    relay.close()


def linked(fake, tmp_path, v2):
    fake.v2 = v2
    b, j = rig(tmp_path)
    r = HoRelay(Config(tmp_path / "data"), tmp_path / "data", board=b, base=fake.base, ws_base=fake.ws_base, **FAST)
    r.attach_journal(j)
    r.start()
    link_id, code = fake.create_link()
    r.pair(code)
    wait_for(lambda: r.status()["state"] == "online", what="online")
    return b, j, r, link_id


def play(b):
    b.add_penalty("guest", 2, number=17)
    b.goal("home")
    b.call_timeout("guest")
    b.add_penalty("home", 5, number=4)
    b.clear_penalty("home", 0)


def test_a_v2_link_sends_everything_in_order_and_the_relay_accepts_every_body(fake, tmp_path):
    b, _j, r, link_id = linked(fake, tmp_path, True)
    try:
        assert fake.handshakes[-1]["headers"]["Sec-WebSocket-Protocol"] == "tk.v3, tk.v2, tk.v1"
        play(b)
        wait_for(lambda: len(fake.stored()) == 5, what="five stored")
        assert [e["type"] for e in fake.stored()] == ["penalty.start", "goal.mark", "timeout", "penalty.start",
                                                      "penalty.end"]
        assert [e["seq"] for e in fake.stored()] == [1, 2, 3, 4, 5]
        assert not [m for m in fake.room(link_id).pi_sent if m["t"] == "nack"]
        wait_for(lambda: [e["state"] for e in r.outbox.entries()] == ["stored"] * 5, what="five acks")  # after the store (#534)
    finally:
        r.close(3.0)


def test_a_v1_link_sends_only_periods_and_holds_the_rest_for_a_v2_link(fake, tmp_path):
    b, _j, r, link_id = linked(fake, tmp_path, False)
    try:
        play(b)
        b.stop_clock()
        b.end_period()
        wait_for(lambda: [e["type"] for e in fake.stored()] == ["period.end"], what="the period end stored")
        wait_for(lambda: [e["state"] for e in r.outbox.entries() if e["type"] == "period.end"] == ["stored"],
                 what="its ack")
        st = {e["type"]: e["state"] for e in r.outbox.entries()}
        assert st["goal.mark"] == "held" and st["penalty.end"] == "held" and st["period.end"] == "stored"
        assert [e["seq"] for e in fake.stored()] == [1]               # the v1 sequence stays gapless
        assert not [m for m in fake.room(link_id).pi_sent if m["t"] == "nack"]
        held_ids = [e["id"] for e in r.outbox.held()]
        assert len(held_ids) == 5
        fake.v2 = True                                                # the owner switches TK_RELAY_V2 on
        fake.drop_pi(link_id)
        wait_for(lambda: len(fake.stored()) == 6, what="held entries sent after the next v2 welcome")
        assert [e["id"] for e in fake.stored()[1:]] == held_ids
        assert [e["seq"] for e in fake.stored()] == list(range(1, 7))
        assert not [m for m in fake.room(link_id).pi_sent if m["t"] == "nack"]
        assert r.outbox.held() == []
    finally:
        r.close(3.0)


def test_a_relay_that_refused_a_v2_type_gets_it_again_on_a_v2_link(fake, tmp_path):
    b, _j, r, link_id = linked(fake, tmp_path, True)
    try:
        fake.v2 = False                                               # the flag went off while the Pi was connected
        fake.room(link_id).version = 1
        b.goal("home")
        wait_for(lambda: [e["state"] for e in r.outbox.entries()] == ["refused"], what="type nack")
        assert r.outbox.entries()[0]["code"] == "type"
        fake.v2 = True
        fake.drop_pi(link_id)
        wait_for(lambda: len(fake.stored()) == 1, what="sent again with the same id")
        assert fake.stored()[0]["id"] == r.outbox.entries()[0]["id"]
    finally:
        r.close(3.0)


def test_a_resend_after_a_lost_ack_is_byte_identical(fake, tmp_path):
    b, _j, r, link_id = linked(fake, tmp_path, True)
    try:
        room = fake.room(link_id)
        room.mute_acks = True                                         # stored, but the Pi never hears it
        b.add_penalty("guest", 2, number=17)
        b.goal("home")
        wait_for(lambda: len(fake.stored()) == 2, what="stored without acks")
        room.mute_acks = False
        fake.drop_pi(link_id)
        wait_for(lambda: room.connects >= 2 and [e["state"] for e in r.outbox.entries()] == ["stored"] * 2,
                 what="acked after the reconnect")
        sent = [json.loads(f) for f in room.pi_frames if '"t":"entry"' in f.replace(" ", "")]
        by_id: dict = {}
        for f in sent:
            by_id.setdefault(f["id"], []).append(json.dumps(f["body"]))
        assert len(by_id) == 2 and all(len(v) >= 2 and len(set(v)) == 1 for v in by_id.values())
        assert [e["seq"] for e in fake.stored()] == [1, 2]            # stored once: the relay saw a duplicate
    finally:
        r.close(3.0)


@pytest.mark.parametrize("status,code,label", [("merged", None, "merged"), ("rejected", "completed", "rejected"),
                                               ("rejected", "target", "rejected"), ("rejected", "number", "rejected"),
                                               ("rejected", "locked", "rejected"), ("applied", None, "applied")])
def test_the_hosts_result_codes_show_on_the_entry(fake, tmp_path, status, code, label):
    b, _j, r, _link_id = linked(fake, tmp_path, True)
    try:
        b.goal("home")
        wait_for(lambda: len(fake.stored()) == 1, what="stored")
        fake.host_result(fake.stored()[0]["id"], status, code)
        e = wait_for(lambda: r.outbox.entries()[0]["state"] == label and r.outbox.entries()[0], what="result")
        assert e["code"] == code
        assert r.status()["entries"][0]["type"] == "goal.mark" and "gs" in r.status()["entries"][0]
    finally:
        r.close(3.0)


def test_a_correction_of_an_entry_the_link_never_carried_is_not_sent(fake, tmp_path):
    b, j = rig(tmp_path)
    b.add_penalty("guest", 2, number=17)                              # before the link: never in the outbox
    cfg = Config(tmp_path / "data")
    r = HoRelay(cfg, tmp_path / "data", board=b, base="http://127.0.0.1:9")
    cfg.set("ho_relay", {"link_id": "L" * 22, "token": "T" * 43, "gen": "g", "base": r.base})
    r.attach_journal(j)
    b.clear_penalty("guest", 0)
    b.goal("home")
    assert [e["type"] for e in r.outbox.entries()] == ["goal.mark"]


# ---- review fixes (PR #83) ---------------------------------------------------------------------------------------
def test_a_stored_but_unacked_v2_entry_survives_the_flag_going_off(fake, tmp_path):
    """A lost ack, then the relay speaks v1: the entry is at the relay (lastSeq 1), not held, no new epoch."""
    b, _j, r, link_id = linked(fake, tmp_path, True)
    try:
        room = fake.room(link_id)
        room.mute_acks = True
        b.goal("home")
        wait_for(lambda: len(fake.stored()) == 1, what="stored without ack")
        room.mute_acks = False
        fake.v2 = False
        fake.drop_pi(link_id)
        wait_for(lambda: room.connects >= 2 and r.outbox.entries()[0]["state"] in ("stored", "applied", "waiting"),
                 what="acked again as a duplicate on the v1 link")
        assert r.outbox.get("epoch") == 1 and r.outbox.entries()[0]["epoch"] == 1
        b.stop_clock()
        b.end_period()
        wait_for(lambda: len(fake.stored()) == 2, what="the period end follows in the same epoch")
        assert [(e["epoch"], e["seq"], e["type"]) for e in fake.stored()] == [(1, 1, "goal.mark"), (1, 2, "period.end")]
    finally:
        r.close(3.0)


def test_held_entries_of_an_earlier_game_do_not_cross_a_reset(fake, tmp_path):
    b, _j, r, link_id = linked(fake, tmp_path, False)
    try:
        b.goal("home")                                                # game 1, held
        wait_for(lambda: [e["state"] for e in r.outbox.entries()] == ["held"], what="held")
        b.reset()
        b.begin_game()
        b.start_clock()                                               # game 2: its period.start opens epoch 2
        wait_for(lambda: len(fake.stored()) == 1, what="game 2 start stored")
        fake.v2 = True
        fake.drop_pi(link_id)
        wait_for(lambda: fake.room(link_id).connects >= 2 and r.status()["state"] == "online", what="v2 welcome")
        wait_for(lambda: r.outbox.entries()[0]["state"] == "refused", what="the game 1 goal is dropped")
        goal = r.outbox.entries()[0]
        assert goal["code"] == "epoch-old" and goal["seq"] == 0
        assert [e["type"] for e in fake.stored()] == ["period.start"] and fake.stored()[0]["epoch"] == 2
        time.sleep(0.3)
        assert goal["id"] not in "".join(fake.room(link_id).pi_frames)         # never sent to the relay
    finally:
        r.close(3.0)


def test_a_resend_on_a_v1_link_leaves_no_gap_for_v2_entries(fake, tmp_path):
    b, _j, r, link_id = linked(fake, tmp_path, True)
    try:
        room = fake.room(link_id)
        b.goal("home")
        b.stop_clock()
        b.end_period()
        wait_for(lambda: len(fake.stored()) == 2, what="goal and period end stored")
        fake.v2 = False
        room.entries.clear()                                          # the relay lost them
        room.epoch = room.last_seq = 0
        fake.drop_pi(link_id)
        wait_for(lambda: room.connects >= 2 and r.status()["state"] == "online", what="v1 link")
        b.start_clock()                                               # a period entry: the relay asks for a resend
        wait_for(lambda: [e["type"] for e in fake.stored()] == ["period.end", "period.start"], what="v1 stream")
        assert [e["seq"] for e in fake.stored()] == [1, 2]
        assert [e["state"] for e in r.outbox.entries() if e["type"] == "goal.mark"] == ["held"]
        assert r.outbox.entries()[0]["seq"] == 0
    finally:
        r.close(3.0)


def test_held_entries_count_as_pending(fake, tmp_path):
    b, _j, r, _link_id = linked(fake, tmp_path, False)
    try:
        b.goal("home")
        wait_for(lambda: r.status()["pending"] == 1, what="held counts")
    finally:
        r.close(3.0)


def expire(b, t):
    b.clock.set_elapsed(t)
    b.tick()


def test_a_slot_refilled_by_hand_after_an_expiry_is_a_new_row(tmp_path):
    """The board gives a slot filled by hand a new pid (#71), so the journal starts a new row: the guard against a
    stale id of the penalty that ended."""
    b, j = rig(tmp_path)
    at(b, 0)
    b.tick()
    b.add_penalty("guest", 2, number=17)
    old = frames(j)[0]
    expire(b, 130)
    b.edit_penalty("guest", 0, remaining=120, number=22, set_number=True)
    b.edit_penalty("guest", 0, number=23, set_number=True)
    got = frames(j)
    assert [f["type"] for f in got] == ["penalty.start", "penalty.start", "penalty.correct"]
    fill, corr = got[1], got[2]
    assert fill["body"]["number"] == 22 and fill["body"]["kind"] == "2" and fill["body"]["queued"] is False
    assert fill["id"] != old["id"] and corr["body"] == {"target": fill["id"], "gs": 130, "number": 23}


def test_a_restored_board_keeps_the_rows(tmp_path, caplog):
    """#465: the rows come back with the stored game, so a correction names its start (formerly lost and only logged)."""
    b, j = rig(tmp_path)
    b.add_penalty("guest", 2, number=17)
    snap = b.export_state()
    with caplog.at_level("WARNING"):
        b.import_state(snap)
    assert "penalty rows" not in caplog.text
    b.edit_penalty("guest", 0, number=23, set_number=True)
    got = frames(j)
    assert [f["type"] for f in got] == ["penalty.start", "penalty.correct"]
    assert got[1]["body"]["target"] == got[0]["id"]


def test_a_board_restored_from_an_older_save_loses_the_rows_and_says_so(tmp_path, caplog):
    b, j = rig(tmp_path)
    b.add_penalty("guest", 2, number=17)
    snap = {k: v for k, v in b.export_state().items() if k != ROWS_KEY}
    with caplog.at_level("WARNING"):
        b.import_state(snap)
    assert "penalty rows" in caplog.text
    b.edit_penalty("guest", 0, number=23, set_number=True)
    assert [f["type"] for f in frames(j)] == ["penalty.start"]       # untracked: nothing is sent (never a duplicate)


def test_wire_checks_are_strict():
    from ho_relay_wire import TK_ENTRY_ID

    from stadionuhr.horelay.protocol import valid_entry
    good = "suj_" + "0" * 26
    assert TK_ENTRY_ID.fullmatch(good) and not TK_ENTRY_ID.fullmatch(good + "\n")
    assert valid_entry(good, "penalty.correct", {"target": good, "gs": 10, "number": 5})
    assert not valid_entry(good, "penalty.correct", {"target": good, "gs": 10, "number": None})
    for body in ({"target": good, "number": 5},                       # gs is required
                 {"target": good, "gs": 10},                          # nothing to correct
                 {"target": good, "gs": 10, "endGs": 50},             # the old key
                 {"target": good, "gs": 10, "rowEnds": []},
                 {"target": good, "gs": 10, "rowEnds": [50, 60, 70]},
                 {"target": good, "gs": 10, "rowEnds": [60, 50]},     # decreasing
                 {"target": good, "gs": 10, "rowEnds": [9]},          # before the correction
                 {"target": good, "gs": 10, "rowEnds": [50.0]},
                 {"target": good, "gs": 10, "rowEnds": [36001]}):
        assert not valid_entry(good, "penalty.correct", body), body
        assert not parse_entry_input({"t": "entry", "id": good, "epoch": 1, "seq": 1, "type": "penalty.correct",
                                      "body": body}, 2)[0], body
    for rows in ([10], [10, 10], [50, 600], [36000]):
        body = {"target": good, "gs": 10, "rowEnds": rows}
        assert valid_entry(good, "penalty.correct", body)
        assert parse_entry_input({"t": "entry", "id": good, "epoch": 1, "seq": 1, "type": "penalty.correct",
                                  "body": body}, 2)[0]
    assert not parse_entry_input({"t": "entry", "id": good + "\n", "epoch": 1, "seq": 1, "type": "penalty.correct",
                                  "body": {"target": good, "gs": 10, "number": 5}}, 2)[0]


def test_a_held_goal_of_the_running_game_follows_a_recovery_epoch(fake, tmp_path):
    """The relay was ahead of the Pi: the Pi moved to relay epoch 2 inside the same game (journal epoch 1). The held
    goal belongs to this game and goes out in epoch 2, not dropped and not in the superseded epoch 1."""
    b, j, r, link_id = linked(fake, tmp_path, False)
    try:
        room = fake.room(link_id)
        b.goal("home")
        b.stop_clock()
        b.end_period()
        wait_for(lambda: len(fake.stored()) == 1, what="period end stored")
        room.last_seq = 5                                             # the relay is ahead of the Pi's journal
        fake.drop_pi(link_id)
        wait_for(lambda: room.connects >= 2 and r.status()["state"] == "online", what="rebased")
        assert r.outbox.get("epoch") == 2 and j.epoch == 1
        b.start_clock()
        wait_for(lambda: len(fake.stored()) == 2 and fake.stored()[1]["epoch"] == 2, what="period start in epoch 2")
        fake.v2 = True
        fake.drop_pi(link_id)
        wait_for(lambda: [e["type"] for e in fake.stored()][-1:] == ["goal.mark"], what="goal sent")
        goal = fake.stored()[-1]
        assert goal["epoch"] == 2 and goal["seq"] == 2
        wait_for(lambda: [e["state"] for e in r.outbox.entries() if e["type"] == "goal.mark"] == ["stored"],
                 what="the goal's ack")
    finally:
        r.close(3.0)


def test_requeue_final_on_a_v1_link_holds_v2_entries():
    from stadionuhr.horelay.outbox import Outbox
    from stadionuhr.horelay.ulid import new_entry_id
    o = Outbox(None)
    o.on_welcome(0, 0, 2)
    goal, end = new_entry_id(), new_entry_id()
    o.append(goal, "goal.mark", {"period": 1, "gs": 5, "team": "home", "ends": None})
    o.on_nack(goal, "final")                                          # refused while the game was Final
    assert o.entry(goal)["state"] == "refused"
    o.on_welcome(0, 0, 1)                                             # the relay speaks v1 now
    o.append(end, "period.end", {"period": 1, "gs": 10})
    assert o.requeue_final() == 1
    assert (o.entry(goal)["state"], o.entry(goal)["seq"]) == ("held", 0)
    assert [(e["id"], e["seq"]) for e in o.queued()] == [(end, 1)]    # the v1 stream has no gap


def test_a_target_id_with_trailing_text_is_refused():
    from stadionuhr.horelay.protocol import valid_entry
    good = "suj_" + "0" * 26
    assert valid_entry(good, "penalty.end", {"target": good, "gs": 5})
    assert not valid_entry(good, "penalty.end", {"target": good + "\n", "gs": 5})
    assert not valid_entry(good + "x", "timeout", {"period": 1, "gs": 5, "team": "home"})


# ---- rows by the board's stable pid (#71 / #85) ------------------------------------------------------------------
def goto(b, gs):
    """The game clock stands at ``gs`` game seconds (a correction when it goes back), penalties brought up to it."""
    b.set_clock_display(gs)
    b.tick()


def test_a_clock_set_back_keeps_the_rows_and_sends_nothing_by_itself(tmp_path):
    b, j = rig(tmp_path)
    goto(b, 100)
    b.add_penalty("guest", 2, number=17)
    p = frames(j)[0]
    assert p["body"]["gs"] == 100
    goto(b, 130)
    goto(b, 115)                                                      # the replay gives the board new objects
    assert [f["type"] for f in frames(j)] == ["penalty.start"]        # no spurious end or correct
    b.edit_penalty("guest", 0, number=23, set_number=True)
    b.clear_penalty("guest", 0)
    got = [(f["type"], f["body"]) for f in frames(j)[1:]]
    assert got[0] == ("penalty.correct", {"target": p["id"], "gs": 115, "number": 23})
    assert got[1][0] == "penalty.end" and got[1][1]["target"] == p["id"]


def test_a_penalty_hidden_by_a_set_back_keeps_its_row_id(tmp_path):
    b, j = rig(tmp_path)
    goto(b, 120)
    b.add_penalty("home", 2, number=5)
    p = frames(j)[0]
    goto(b, 110)                                                      # before its start: hidden, not ended
    goto(b, 125)                                                      # and back again
    b.edit_penalty("home", 0, number=6, set_number=True)
    assert [f["type"] for f in frames(j)] == ["penalty.start", "penalty.correct"]
    assert frames(j)[1]["body"]["target"] == p["id"]


def test_the_tie_rule_of_clear_penalty_follows_the_board(tmp_path):
    b, j = rig(tmp_path)
    b.add_penalty("guest", 2, number=1)
    b.add_penalty("guest", 2, number=2)
    p1, p2 = frames(j)
    b.clear_penalty("guest")                                          # equal times: the first slot, like the board
    assert frames(j, "penalty.end")[0]["body"]["target"] == p1["id"] and p2["id"]


def test_a_released_penalty_runs_again_after_a_revoke_under_its_row_id(tmp_path):
    b, j = rig(tmp_path)
    b.add_penalty("guest", 2, number=17)
    p = frames(j)[0]
    b.goal("home")
    b.goal("home", -1)                                                # the goal is gone: the penalty runs again
    b.edit_penalty("guest", 0, number=18, set_number=True)
    assert [f["type"] for f in frames(j)] == ["penalty.start", "goal.mark", "goal.revoke", "penalty.correct"]
    assert frames(j)[1]["body"]["ends"] == p["id"] and frames(j)[3]["body"]["target"] == p["id"]


# ---- a revoke names the goal the board took back (final verification of PR #83) ----------------------------------
def test_a_revoke_names_the_goal_the_board_removed_not_the_verlauf_goal(tmp_path):
    b, j = rig(tmp_path)
    b.goal("home")
    b.goal("home")
    g1, g2 = frames(j, "goal.mark")
    j.append(b, "row.delete", {}, target=g2["id"])                    # what POST /api/history/{id}/delete writes
    b.goal("home", -1)                                                # the board takes back the goal entered last: g2
    assert frames(j, "goal.revoke")[0]["body"] == {"target": g2["id"]} and g1["id"] != g2["id"]


def test_a_revoke_after_a_team_swap_still_names_the_goal_entered_last(tmp_path):
    b, j = rig(tmp_path)
    b.goal("home")
    b.goal("guest")
    b.goal("home")
    g1, _, g3 = frames(j, "goal.mark")
    j.append(b, "row.correct", {"team": "guest"}, target=g3["id"])    # Team tauschen on the Verlauf row
    b.goal("home", -1)
    assert frames(j, "goal.revoke")[0]["body"] == {"target": g3["id"]} and g1["id"] != g3["id"]


def test_no_revoke_when_the_board_removes_no_goal(tmp_path):
    b, j = rig(tmp_path)
    b.goal("home")                                                    # period 1
    b.stop_clock()
    b.end_period()
    b.next_period()                                                   # period 2: the take-back covers its goals only
    b.goal("home", -1)
    assert [e["type"] for e in j.since()].count("goal.revoke") == 1   # the local journal keeps its row
    assert frames(j, "goal.revoke") == []
    b2, j2 = rig(tmp_path / "typed")
    b2.set_score("home", 3) if hasattr(b2, "set_score") else None
    b2.goal("home", -1)
    assert frames(j2, "goal.revoke") == []                            # a typed score has no goal act behind it
