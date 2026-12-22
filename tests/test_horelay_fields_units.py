"""Multi-field mode (#217) without the network: the outbox's next game and game boundary, the send that re-reads each
entry, the gate, a v1.5.1 device's files, the backup of the field links and the /api/ho/fields routes."""
import asyncio
import io
import json
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ho_relay_fakes import FakeRelay, wait_for
from sound_fakes import make_service

from stadionuhr.auth import Auth
from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.horelay import protocol as p
from stadionuhr.horelay.fields import HoFields
from stadionuhr.horelay.fields_api import install
from stadionuhr.horelay.outbox import Outbox, copy_id
from stadionuhr.horelay.service import field_entry_id
from stadionuhr.horelay.session import Session
from stadionuhr.horelay.timesync import OffsetEstimator
from stadionuhr.horelay.ulid import new_entry_id
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)
OFFLINE = "http://127.0.0.1:9"


def body(gs=0, period=1):
    return {"period": period, "gs": gs}


def rec(ch, **kw):
    return {"link_id": ch * 22, "token": ch * 43, "base": OFFLINE, "paired_at": "2026-12-07T10:00:00+00:00",
            "gen": "a1", **kw}


# ---- field ids ------------------------------------------------------------------------------------------------------
def test_field_entry_ids_are_valid_distinct_and_deterministic():
    for _ in range(200):
        jid = new_entry_id()
        ids = [field_entry_id(f, jid) for f in "ABC"]
        assert ids[0] == jid and len(set(ids)) == 3
        assert all(p.ENTRY_ID_RE.fullmatch(i) and i[4:14] == jid[4:14] for i in ids)
        assert ids == [field_entry_id(f, jid) for f in "ABC"]


# ---- the outbox: next game -------------------------------------------------------------------------------------------
class Pi:
    """The Pi's journal as the outbox sees it: entries per journal epoch (C is the newest), each taken by the outbox."""

    def __init__(self, ob, epoch=1):
        self.ob, self.epoch, self.games = ob, epoch, {}

    def new(self):
        self.epoch += 1

    def put(self, type_="period.start", jepoch=None, **kw):
        jepoch = self.epoch if jepoch is None else jepoch
        e = self.ob.append(new_entry_id(), type_, body(**kw) if type_ in p.V1_TYPES else kw,
                           journal=(jepoch, len(self.games.get(jepoch, [])) + 1))
        self.games.setdefault(jepoch, []).append(e)
        return e

    def game(self, c=None):
        """``pi_game`` of the service: (C, C's period entries in journal order, with the field's ids)."""
        c = self.epoch if c is None else c
        return c, [{"id": e["id"], "type": e["type"], "body": e["body"]} for e in self.games.get(c, [])
                   if e["type"] in p.V1_TYPES]

    def mode(self, mode, c=None, **kw):
        return self.ob.on_host_mode(mode, pi_game=self.game(c), **kw)


def game_outbox(path=None, jepoch=1):
    """An outbox paired in Pi game ``jepoch`` (the journal epoch), its relay welcomed, and its Pi."""
    ob = Outbox(path)
    ob.set_game_journal(jepoch)
    ob.on_welcome(0, 0)
    return ob, Pi(ob, jepoch)


def copies(ob):
    return [(e["type"], e["epoch"], e["seq"], e["copy_of"]) for e in ob.queued()]


def test_final_to_pregame_drops_the_buffered_old_game_in_one_write(tmp_path):
    ob, pi = game_outbox(tmp_path / "o.json")
    stored = pi.put()
    ob.on_ack(stored["id"], 1, 1, 5)
    assert pi.mode("final") is False
    refused = pi.put("period.end", gs=60)
    ob.on_nack(refused["id"], "final")
    queued = pi.put(period=2, gs=60)
    assert pi.mode("pregame") is True                                  # C is X: the new epoch starts empty
    disk = json.loads((tmp_path / "o.json").read_text())
    states = {e["id"]: (e["state"], e["code"]) for e in disk["entries"]}
    assert states == {stored["id"]: ("stored", None), refused["id"]: ("refused", "epoch-old"),
                      queued["id"]: ("refused", "epoch-old")}
    assert (disk["epoch"], disk["game"], disk["host_mode"], disk["game_jepoch"], disk["old_jepoch"]) == \
        (2, 1, "pregame", 1, 1)
    assert pi.mode("pregame") is False                                 # the same mode again: nothing
    pi.new()
    nxt = pi.put()                                                     # the Pi's next game
    assert (nxt["epoch"], nxt["seq"], nxt["state"]) == (2, 1, "queued")


def test_only_the_pi_game_current_now_is_carried_from_the_journal():
    """X is 1, the Pi is in game 2 (C): its period entries go into the next game as copies, read from the journal, in
    its order (also the one host game 1 stored), and what host game 1 refused of the others with its own id (#451)."""
    ob, pi = game_outbox()
    ob.on_welcome(0, 0, 2)
    first = pi.put()
    ob.on_ack(first["id"], 1, 1, 5)
    pi.mode("live")
    pi.new()
    start = pi.put()
    ob.on_ack(start["id"], 1, 2, 6)                                    # Pi game 2's start in host game 1
    pi.mode("final")
    goal = pi.put("goal.mark", period=1, gs=30, team="home", ends=None)
    end = pi.put("period.end", gs=60)
    for x in (goal, end):
        ob.on_nack(x["id"], "final")
    assert pi.mode("pregame") is True
    q = ob.queued()
    assert [(e["type"], e["epoch"], e["seq"], e.get("copy_of")) for e in q] == [
        ("period.start", 2, 1, start["id"]), ("goal.mark", 2, 2, None), ("period.end", 2, 3, end["id"])]
    assert q[1]["id"] == goal["id"] and all(p.ENTRY_ID_RE.fullmatch(e["id"]) for e in q)
    assert q[0]["id"] not in (start["id"], end["id"])
    assert [e["jepoch"] for e in q] == [2, 2, 2] and ob.get("game_jepoch") == 2 and ob.get("old_jepoch") == 1
    assert ob.entry(start["id"])["state"] == "stored"
    assert ob.entry(end["id"])["code"] == "epoch-old"
    ob.on_ack(q[0]["id"], 2, 1, 7)
    assert ob.get("game_jepoch") == 2


def test_the_pi_games_between_x_and_c_are_dropped():
    ob, pi = game_outbox()
    first = pi.put()
    ob.on_ack(first["id"], 1, 1, 5)
    pi.mode("live")
    pi.new()
    two = [pi.put(), pi.put("period.end", gs=60)]                     # Pi game 2, never sent (offline)
    pi.new()
    three = pi.put()
    assert pi.mode("pregame") is True
    assert copies(ob) == [("period.start", 2, 1, three["id"])]
    assert [ob.entry(x["id"])["code"] for x in two + [three]] == ["epoch-old"] * 3


def test_copies_are_deterministic_and_taken_once():
    """The ids of the copies follow from the field's id and the game: the same at every run, never a journal id."""
    runs = []
    for _ in range(2):
        ob, pi = game_outbox()
        pi.put()
        ob.on_ack(ob.entries()[0]["id"], 1, 1, 5)
        pi.mode("final")
        pi.new()
        e = ob.append("suj_01JDZ3W6Q8K5M2R7T9V4X1Y3B6", "period.start", body(), journal=(2, 1))
        pi.games[2] = [e]
        pi.mode("pregame")
        runs.append([x["id"] for x in ob.queued()])
    assert runs[0] == runs[1] and runs[0][0] == copy_id("suj_01JDZ3W6Q8K5M2R7T9V4X1Y3B6", 1)
    assert copy_id("suj_01JDZ3W6Q8K5M2R7T9V4X1Y3B6", 2) != runs[0][0]


def test_the_pi_still_ending_the_old_game_after_the_next_one_opened_is_refused(tmp_path):
    """Field A opened its next game while the Pi still ends the round (for B and C): never into A's next game."""
    ob, pi = game_outbox(tmp_path / "o.json")
    first = pi.put()
    ob.on_ack(first["id"], 1, 1, 5)
    pi.mode("final")
    assert pi.mode("pregame") is True
    late = pi.put("period.end", gs=60)                                 # Pi game 1 after the detection
    assert (late["state"], late["code"], late["seq"]) == ("refused", "epoch-old", 0)
    again = Outbox(tmp_path / "o.json")                                # a restart keeps the old game known
    pi.ob = again
    late2 = pi.put("period.start", period=2)
    assert (late2["state"], late2["code"]) == ("refused", "epoch-old") and again.queued() == []
    pi.new()
    nxt = pi.put()                                                     # a later Pi game goes to the new game
    assert (nxt["state"], nxt["epoch"], nxt["seq"]) == ("queued", 2, 1)
    assert [e["id"] for e in again.queued()] == [nxt["id"]]


def test_a_journal_below_the_field_game_starts_a_new_sequence(tmp_path, caplog):
    """The journal was lost or restored (epoch 1 again): its entries are not refused for good."""
    ob, pi = game_outbox(tmp_path / "o.json", jepoch=3)
    first = pi.put()
    ob.on_ack(first["id"], 1, 1, 5)
    pi.mode("final")
    pi.mode("pregame")
    assert pi.put("period.end", gs=60)["code"] == "epoch-old"
    with caplog.at_level("WARNING"):
        again = pi.put(jepoch=1)
    assert again["state"] == "queued" and (again["epoch"], again["seq"]) == (2, 1)
    assert "new Pi game sequence" in caplog.text
    assert Outbox(tmp_path / "o.json").get("old_jepoch") is None and ob.get("game_jepoch") == 1
    assert pi.put("period.end", jepoch=1, gs=60)["state"] == "queued"


def test_a_journal_below_x_at_the_next_game_carries_nothing(caplog):
    ob, pi = game_outbox(jepoch=5)
    first = pi.put()
    ob.on_ack(first["id"], 1, 1, 5)
    pi.mode("live")
    lost = Pi(ob, 1)                                                   # the journal was lost: epoch 1 again
    lost.put()
    with caplog.at_level("WARNING"):
        assert lost.mode("pregame") is True
    assert ob.queued() == [] and (ob.get("game_jepoch"), ob.get("old_jepoch")) == (1, 1)


def test_one_field_reuses_the_epoch_its_new_game_opened():
    """One field with a journal: live, the Pi's "Neues Spiel" opens epoch 2, Final, the start refused as Final,
    pregame: v1.5.1's place, epoch 2 seq 1 (not 3), as a copy."""
    ob, pi = game_outbox()
    first = pi.put()
    ob.on_ack(first["id"], 1, 1, 5)
    pi.mode("live")
    assert ob.new_epoch() == 2                                         # the Pi's new game (one field)
    pi.new()
    pi.mode("final")
    start = pi.put()
    ob.on_nack(start["id"], "final")
    assert pi.mode("pregame") is True
    assert copies(ob) == [("period.start", 2, 1, start["id"])] and ob.get("epoch") == 2


def test_an_epoch_holding_the_old_game_is_never_reused():
    ob, pi = game_outbox()
    first = pi.put()
    ob.on_ack(first["id"], 1, 1, 5)
    ob.new_epoch()                                                     # epoch 2, but the old game's end lands in it
    end = pi.put("period.end", gs=60)
    pi.mode("final")
    ob.on_nack(end["id"], "final")
    pi.new()
    nxt = pi.put()
    ob.on_nack(nxt["id"], "final")
    pi.mode("pregame")
    assert ob.entry(end["id"])["code"] == "epoch-old"
    assert copies(ob) == [("period.start", 3, 1, nxt["id"])]


def test_a_pi_game_started_before_the_final_counts_too():
    """A shootout: the Pi starts the next game while the host is still live, then the host reports Final."""
    ob, pi = game_outbox()
    first = pi.put()
    ob.on_ack(first["id"], 1, 1, 5)
    pi.mode("live")
    pi.new()
    nxt = pi.put()                                                     # buffered (offline) before the Final
    pi.mode("final")
    pi.mode("pregame")
    assert copies(ob) == [("period.start", 2, 1, nxt["id"])] and ob.entry(nxt["id"])["code"] == "epoch-old"


def test_the_host_game_follows_the_acknowledged_entries():
    """Game 2 got Pi game 2's entries: at game 3 Pi game 2 is the old game, nothing of it is carried on."""
    ob, pi = game_outbox()
    pi.mode("live")
    pi.mode("final")
    pi.mode("pregame")                                                 # game 2, the Pi's game 1 not begun: not the old one (#452)
    assert (ob.get("game_jepoch"), ob.get("old_jepoch")) == (1, None)
    pi.new()
    a = pi.put()
    ob.on_ack(a["id"], 2, 1, 5)
    assert ob.get("game_jepoch") == 2
    pi.mode("live")
    pi.mode("final")
    b = pi.put("period.end", gs=60)
    ob.on_nack(b["id"], "final")
    pi.mode("pregame")
    assert ob.entry(b["id"])["code"] == "epoch-old" and ob.get("game") == 2 and ob.queued() == []


def test_two_next_games_in_a_row_each_carry_their_pi_game():
    ob, pi = game_outbox()
    ob.on_ack(pi.put()["id"], 1, 1, 5)
    pi.mode("live")
    pi.new()
    s2 = pi.put()
    ob.on_ack(s2["id"], 1, 2, 6)                                      # Pi game 2 started in host game 1
    pi.mode("final")
    pi.mode("pregame")                                                 # host game 2: X 1, C 2
    c2 = ob.queued()[0]
    ob.on_ack(c2["id"], 2, 1, 7)
    pi.mode("live")
    pi.new()
    s3 = pi.put()
    ob.on_ack(s3["id"], 2, 2, 8)                                      # Pi game 3 started in host game 2
    pi.mode("final")
    pi.mode("pregame")                                                 # host game 3: X 2, C 3
    assert copies(ob) == [("period.start", 3, 1, s3["id"])]
    assert len({e["id"] for e in ob.entries()}) == len(ob.entries()) and ob.get("game") == 2


def test_a_pinned_entry_the_relay_stored_is_carried_as_a_copy():
    """The relay stored Pi game 2's start in host game 1 and the ack was lost: the welcome pins it, the next game
    refuses it and its copy (an id of its own) goes into the next game, never the stored id again."""
    ob, pi = game_outbox()
    ob.on_ack(pi.put()["id"], 1, 1, 5)
    pi.mode("live")
    pi.new()
    start = pi.put()                                                  # sent, stored at (1, 2), the ack lost
    ob.on_welcome(1, 2)
    assert ob.entry(start["id"])["pin"] is True
    assert pi.mode("pregame") is True
    assert ob.entry(start["id"])["code"] == "epoch-old"
    assert copies(ob) == [("period.start", 2, 1, start["id"])]


def test_a_resend_after_the_next_game_never_sends_the_old_game_again():
    ob, pi = game_outbox()
    a, b = pi.put(), pi.put("period.end", gs=60)
    ob.on_ack(a["id"], 1, 1, 5)
    ob.on_ack(b["id"], 1, 2, 6)
    pi.mode("final")
    pi.mode("pregame")
    ob.on_resend(1, 1)                                                 # the relay lacks the old epoch (not in practice)
    assert ob.queued() == [] and ob.entry(a["id"])["state"] == "stored"
    pi.new()
    c = pi.put()
    ob.on_ack(c["id"], 2, 1, 7)
    ob.on_resend(2, 1)                                                 # the current game's entries do go again
    assert [x["id"] for x in ob.queued()] == [c["id"]]


def test_an_old_entry_refused_as_an_unknown_type_never_comes_back():
    ob, pi = game_outbox()
    ob.on_welcome(0, 0, 2)
    ob.on_ack(pi.put()["id"], 1, 1, 5)
    goal = pi.put("goal.mark", period=1, gs=30, team="home", ends=None)
    ob.on_nack(goal["id"], "type")
    pi.mode("final")
    pi.mode("pregame")
    ob.on_welcome(1, 1, 2)                                             # a v2 welcome queues "type" refusals again
    assert ob.entry(goal["id"])["code"] == "epoch-old" and ob.queued() == []


def test_live_to_pregame_is_the_next_game():
    ob, pi = game_outbox()
    first = pi.put()
    ob.on_ack(first["id"], 1, 1, 5)
    pi.mode("live")
    end = pi.put("period.end", gs=60)                                  # buffered, the Final never seen
    assert pi.mode("pregame") is True
    assert ob.entry(end["id"])["code"] == "epoch-old" and ob.get("epoch") == 2 and ob.queued() == []
    assert pi.mode("live") is False                                    # pregame to live: the same game


def test_final_to_live_is_the_next_game_already_live():
    ob, pi = game_outbox()
    first = pi.put()
    ob.on_ack(first["id"], 1, 1, 5)
    pi.mode("final")
    e = pi.put("period.end", gs=60)
    ob.on_nack(e["id"], "final")
    assert pi.mode("live") is True
    assert ob.entry(e["id"])["code"] == "epoch-old" and ob.queued() == []
    assert (ob.get("game"), ob.get("epoch")) == (1, 2)


def test_without_a_known_pi_game_every_buffered_entry_moves():
    """No journal (the clock tracker alone, no Pi game known): every buffered entry moves. The relay holds nothing
    of epoch 1, so it stays epoch 1 seq 1, as v1.5.1's resend of a Final refusal."""
    ob = Outbox(None)
    ob.on_welcome(0, 0)
    ob.on_host_mode("final")
    e = ob.append(new_entry_id(), "period.start", body())
    ob.on_nack(e["id"], "final")
    ob.on_host_mode("live")
    assert [(x["id"], x["epoch"], x["seq"]) for x in ob.queued()] == [(e["id"], 1, 1)]


def v151_file(path, pi, ob):
    """``ob``'s file as v1.5.1 writes it: none of the next game's keys."""
    d = json.loads(path.read_text())
    for k in ("host_mode", "game", "game_jepoch", "old_jepoch", "game_acked"):
        d.pop(k)
    for e in d["entries"]:
        e.pop("g", None)
    path.write_text(json.dumps(d))
    again = Outbox(path)
    pi.ob = again
    return again, d


def test_an_older_outbox_without_a_mode_counts_final_refusals_as_final(tmp_path):
    for mode in ("live", "pregame"):
        path = tmp_path / f"{mode}.json"
        ob, pi = game_outbox(path)
        acked = pi.put()
        ob.on_ack(acked["id"], 1, 1, 5)
        old = pi.put("period.end", gs=60)
        pi.new()
        new = pi.put()
        for x in (old, new):
            ob.on_nack(x["id"], "final")
        again, d = v151_file(path, pi, ob)
        assert again.get("game_jepoch") == 1 and again.get("host_mode") is None
        assert path.read_text() == json.dumps(d)                       # read, not rewritten
        pi.mode(mode)
        assert again.entry(old["id"])["code"] == "epoch-old", mode
        assert copies(again) == [("period.start", 2, 1, new["id"])], mode


def test_a_v151_file_spanning_pi_games_is_the_latest_of_them(tmp_path):
    """v1.5.1 sent Pi games 1 and 2 into one host game: that host game's Pi game is 2, so the next game carries
    nothing of games 1 or 2, only a later one."""
    for c in (2, 3):
        path = tmp_path / f"{c}.json"
        ob, pi = game_outbox(path)
        a = pi.put()
        ob.on_ack(a["id"], 1, 1, 5)
        ob.on_ack(pi.put("period.end", gs=60)["id"], 1, 2, 6)
        pi.new()
        ob.new_epoch()
        ob.on_ack(pi.put()["id"], 2, 1, 7)
        again, _ = v151_file(path, pi, ob)
        assert again.get("game_jepoch") == 2
        pi.mode("live")
        if c == 3:
            pi.new()
            three = pi.put()
        pi.mode("final")
        assert pi.mode("pregame") is True
        assert copies(again) == ([] if c == 2 else [("period.start", 3, 1, three["id"])]), c


def test_a_v151_file_with_the_host_in_pregame_keeps_its_game_going(tmp_path):
    """v1.5.1's file (no stored mode), Pi game 1 start and end acknowledged, period 1's result waiting: the host's
    pregame is only stored. Period 2 of the same Pi game goes into the same host game, not refused epoch-old."""
    path = tmp_path / "o.json"
    ob, pi = game_outbox(path)
    start, end = pi.put(), pi.put("period.end", gs=60)
    ob.on_ack(start["id"], 1, 1, 5)
    ob.on_ack(end["id"], 1, 2, 6)
    ob.on_result(end["id"], "waiting")
    again, _ = v151_file(path, pi, ob)
    assert pi.mode("pregame") is False
    assert again.get("game") == 0 and again.get("host_mode") == "pregame" and copies(again) == []
    two = pi.put(period=2, gs=60)
    assert again.entry(two["id"])["state"] == "queued" and again.entry(two["id"])["epoch"] == 1
    assert pi.mode("live") is False and again.get("game") == 0
    assert again.entry(two["id"])["state"] == "queued"


def test_a_welcome_without_a_mode_then_pregame_then_live_keeps_the_game_going():
    """A fresh link whose welcome carries no mode stores nothing; the first mode learned later (pregame, then live) is
    only stored. Period 2 of the running Pi game is delivered, never refused epoch-old."""
    ob, pi = game_outbox()
    ob.on_ack(pi.put()["id"], 1, 1, 5)
    ob.on_ack(pi.put("period.end", gs=60)["id"], 1, 2, 6)
    assert pi.mode(None) is False and ob.get("host_mode") is None
    assert pi.mode("pregame") is False and ob.get("host_mode") == "pregame" and ob.get("game") == 0
    assert pi.mode("live") is False and ob.get("game") == 0
    two = pi.put(period=2, gs=60)
    assert (ob.entry(two["id"])["state"], ob.entry(two["id"])["epoch"]) == ("queued", 1)
    assert ob.get("old_jepoch") is None or ob.get("old_jepoch") < 1


def second_round(ob, pi):
    """The Pi's game 2 stored in the host game the first pregame opened; then the host goes live, Final, pregame."""
    pi.new()
    ob.new_epoch()
    ob.on_ack(pi.put()["id"], 2, 1, 7)
    ob.on_ack(pi.put("period.end", gs=60)["id"], 2, 2, 8)
    assert pi.mode("live") is False and pi.mode("final") is False
    return pi.mode("pregame")


def test_p3_a_v151_file_whose_host_opened_a_game_unseen_copies_nothing_the_game_holds(tmp_path):
    """P3: Pi game 1 acknowledged by v1.5.1, the host went Final and to pregame meanwhile: that pregame is stored (no
    next game seen) and X restarts. Pi game 2, stored in that host game, is not copied into the one after it."""
    path = tmp_path / "o.json"
    ob, pi = game_outbox(path)
    ob.on_ack(pi.put()["id"], 1, 1, 5)
    ob.on_ack(pi.put("period.end", gs=60)["id"], 1, 2, 6)
    again, _ = v151_file(path, pi, ob)
    assert pi.mode("pregame") is False and again.get("game_jepoch") == 1 and again.get("game") == 0
    assert second_round(again, pi) is True
    assert again.get("game") == 1 and copies(again) == []              # 7c8c1b1 copied Pi game 2 into host game 3
    assert again.get("game_jepoch") == 2


def test_p4_a_welcome_without_a_mode_then_pregame_copies_nothing_the_game_holds():
    """P4: the same on a fresh link: the welcome carries no mode, the first one learned is pregame."""
    ob, pi = game_outbox()
    ob.on_ack(pi.put()["id"], 1, 1, 5)
    ob.on_ack(pi.put("period.end", gs=60)["id"], 1, 2, 6)
    assert pi.mode(None) is False and pi.mode("pregame") is False
    assert second_round(ob, pi) is True
    assert copies(ob) == [] and ob.get("game") == 1


def test_a_first_live_keeps_x_and_a_first_pregame_restarts_it(tmp_path):
    """Only a host game opened unseen (preparation, pregame) restarts X; a first live may be the game v1.5.1 filled,
    its later Pi game is still carried on (F1)."""
    for mode, x in (("live", 1), ("pregame", 2), ("preparation", 2), ("final", 1)):
        ob, pi = game_outbox(tmp_path / f"{mode}.json")
        ob.on_ack(pi.put()["id"], 1, 1, 5)
        pi.new()
        assert pi.mode(mode) is False and ob.get("game") == 0 and ob.get("game_jepoch") == x, mode


def test_a_mode_already_stored_is_no_write(tmp_path, monkeypatch):
    """The welcome and every mode frame go through ``on_host_mode``: the same mode again writes nothing."""
    ob, pi = game_outbox(tmp_path / "o.json")
    ob.on_ack(pi.put()["id"], 1, 1, 5)
    assert pi.mode("live") is False
    saves = []
    monkeypatch.setattr(ob, "_save", lambda *a, **k: saves.append(1))
    for _ in range(3):
        assert pi.mode("live") is False
    assert saves == []
    assert pi.mode("final") is False and saves == [1]                  # a changed mode is stored


def test_v1_only_refuses_v2_entries_on_requeue_and_next_game():
    goal = {"period": 1, "gs": 10, "team": "home", "ends": None}
    ob = Outbox(None)
    ob.on_welcome(1, 0, 2)
    ob.on_host_mode("final")
    g = ob.append(new_entry_id(), "goal.mark", goal)
    s = ob.append(new_entry_id(), "period.end", body(60))
    for x in (g, s):
        ob.on_nack(x["id"], "final")
    ob.on_host_mode("live", v1_only=True)
    assert ob.entry(g["id"])["code"] == "multi-field" and ob.entry(s["id"])["state"] == "queued"


def test_refuse_types_closes_the_gap():
    ob = Outbox(None)
    ob.on_welcome(1, 0, 2)
    a = ob.append(new_entry_id(), "period.start", body())
    g = ob.append(new_entry_id(), "timeout", {"period": 1, "gs": 5, "team": "home"})
    c = ob.append(new_entry_id(), "period.end", body(60))
    assert ob.refuse_types(p.V2_TYPES, "multi-field") == 1
    assert [(x["id"], x["seq"]) for x in ob.queued()] == [(a["id"], 1), (c["id"], 2)]
    assert ob.entry(g["id"])["code"] == "multi-field"


def test_a_damaged_mode_is_set_aside(tmp_path):
    path = tmp_path / "o.json"
    path.write_text(json.dumps({"v": 1, "entries": [], "host_mode": "halftime"}))
    assert Outbox(path).get("host_mode") is None and (tmp_path / "o.json.corrupt").exists()


# ---- the send re-reads each entry ------------------------------------------------------------------------------------
class MidSendConn:
    """A socket whose first entry send lets a ``mode`` frame land (the receiver runs while the sender awaits)."""

    def __init__(self):
        self.sent, self.session = [], None

    async def send(self, text):
        self.sent.append(json.loads(text))
        if len(self.sent) == 1:
            self.session._handle({"t": "mode", "mode": "pregame"})
        await asyncio.sleep(0)

    async def close(self):
        pass


def test_the_mode_frame_landing_mid_send_stops_the_old_entries():
    ob, pi = game_outbox()
    pi.mode("final")
    es = [pi.put("period.end", gs=60 * k, period=k) for k in (1, 2, 3)]
    conn = MidSendConn()
    s = Session(conn, ob, OffsetEstimator(), anchor=lambda: None, last_stop=lambda: None, status=lambda **kw: None,
                ending=lambda: False, host_mode=pi.mode)
    conn.session = s
    asyncio.run(s._send_entries())
    assert [m["id"] for m in conn.sent] == [es[0]["id"]]               # the first was on the wire already
    assert [ob.entry(e["id"])["code"] for e in es[1:]] == ["epoch-old", "epoch-old"]


def test_a_v2_entry_that_slipped_in_is_refused_by_the_sender():
    class Conn:
        sent: list = []

        async def send(self, text):
            self.sent.append(json.loads(text))

        async def close(self):
            pass
    ob = Outbox(None)
    ob.on_welcome(1, 0, 2)
    a = ob.append(new_entry_id(), "period.start", body())
    g = ob.append(new_entry_id(), "timeout", {"period": 1, "gs": 5, "team": "home"})
    c = ob.append(new_entry_id(), "period.end", body(60))
    conn = Conn()
    s = Session(conn, ob, OffsetEstimator(), anchor=lambda: None, last_stop=lambda: None, status=lambda **kw: None,
                ending=lambda: False, multi=lambda: True)
    s.version = 2
    asyncio.run(s._send_entries())
    assert [(m["id"], m["seq"]) for m in conn.sent] == [(a["id"], 1), (c["id"], 2)]
    assert ob.entry(g["id"])["code"] == "multi-field"


# ---- the gate ---------------------------------------------------------------------------------------------------------
class Clock:
    running = False


def offline_fields(tmp_path, clock=None, records=("A", "B"), count=2):
    cfg = Config(tmp_path / "data")
    for f in records:
        cfg.set({"A": "ho_relay", "B": "ho_relay_b", "C": "ho_relay_c"}[f], rec(f))
    cfg.set("ho_fields", {"count": count})
    clock = clock or Clock()
    return HoFields(Config(tmp_path / "data"), tmp_path / "data", board=None, wallclock=None,
                    clock_running=lambda: clock.running, offer_link_active=lambda: False,
                    relay_kw={"base": OFFLINE})


def test_the_gate_turns_off_only_while_the_clock_is_stopped(tmp_path):
    clock = Clock()
    hf = offline_fields(tmp_path, clock)
    assert hf.multi() and hf.multi_setting() and hf.state() == {"on": True, "count": 2}
    clock.running = True
    hf.relay("B").forget()                                             # B's link is over while the clock runs
    assert hf.multi() is True                                          # the game-event keys stay off
    clock.running = False
    assert hf.multi() is False and hf.state() == {"on": False, "count": 2}


def test_an_ending_link_does_not_count_and_one_pairing_turns_it_on_at_once(tmp_path):
    hf = offline_fields(tmp_path, records=("A",))
    assert hf.multi() is False
    hf.config.set("ho_relay_b", rec("B", ending=True))
    assert hf.status()["multi"] is False
    hf.config.set("ho_relay_b", rec("B"))                              # a restore of the secrets
    assert hf.status()["multi"] is True


def welcomed_outbox(data, name):
    ob = Outbox(data / "ho-relay" / name)
    ob.on_welcome(0, 0)                                                # the relay knows the link: its end must be sent


def test_a_link_beyond_the_count_is_ended_at_load_and_never_counted(tmp_path):
    data = tmp_path / "data"
    cfg = Config(data)
    for sec, ch in (("ho_relay", "A"), ("ho_relay_b", "B"), ("ho_relay_c", "C")):
        cfg.set(sec, rec(ch))
    welcomed_outbox(data, "outbox-B.json")                             # B ends at the relay, C only locally
    hf = HoFields(Config(data), data, board=None, wallclock=None, clock_running=lambda: True,
                  offer_link_active=lambda: False, relay_kw={"base": OFFLINE})
    assert hf.count() == 1 and hf.multi() is False and hf.state() == {"on": False, "count": 1}
    assert hf.config.get("ho_relay_b")["ending"] is True and hf.config.get("ho_relay_c") is None
    st = hf.status()
    assert [(r["field"], r["state"]) for r in st["fields"]] == [("A", "connecting"), ("B", "ending")]
    assert st["multi"] is False


def test_a_restored_link_beyond_the_count_ends_and_does_not_count(tmp_path):
    hf = offline_fields(tmp_path, records=("A",), count=1)
    hf.config.set("ho_relay_c", rec("C"))                              # a restore brings a third field's link
    st = hf.status()
    assert st["multi"] is False and hf.config.get("ho_relay_c") is None
    assert [r["field"] for r in st["fields"]] == ["A"]


def v151_validate(cfg: dict) -> None:
    """``validate_config`` of v1.5.1 (b6a8c84, origin/main when #217 started) on ``cfg``; without the repository (a
    tree from git archive) at least its top-level sections."""
    import subprocess
    import types
    from pathlib import Path

    from stadionuhr.backup import _config_model
    root = Path(__file__).resolve().parent.parent
    known = set(_config_model().model_fields) - {"ho_relay_b", "ho_relay_c", "ho_fields"}
    assert set(cfg) <= known, sorted(set(cfg) - known)
    try:
        src = subprocess.run(["git", "-C", str(root), "show", "b6a8c84:stadionuhr/backup.py"], capture_output=True,
                             text=True, check=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return
    mod = types.ModuleType("stadionuhr._backup_v151")
    mod.__package__ = "stadionuhr"
    exec(compile(src, "backup_v151.py", "exec"), mod.__dict__)
    mod.validate_config(cfg)


def test_one_field_again_leaves_a_config_v151_can_back_up(tmp_path):
    data = tmp_path / "data"
    cfg = Config(data)
    cfg.set("ho_relay", rec("A"))
    cfg.set("ho_relay_b", rec("B"))
    cfg.set("ho_fields", {"count": 2})
    hf = HoFields(Config(data), data, board=None, wallclock=None, clock_running=lambda: False,
                  offer_link_active=lambda: False, relay_kw={"base": OFFLINE})
    with pytest.raises(Exception):
        v151_validate(hf.config.snapshot())                            # two fields: v1.5.1 refuses this config
    hf.set_count(1)                                                    # B never reached the relay: ends at once
    snap = hf.config.snapshot()
    assert not {"ho_relay_b", "ho_relay_c", "ho_fields"} & set(snap) and snap["ho_relay"] == rec("A")
    v151_validate(snap)
    cfg2 = Config(data)
    cfg2.set("ho_fields", {"count": 1})                                # a count of 1 left by a build in between
    HoFields(Config(data), data, board=None, wallclock=None, clock_running=lambda: False,
             offer_link_active=lambda: False, relay_kw={"base": OFFLINE})
    assert Config(data).get("ho_fields") is None


def test_the_count_cannot_change_between_the_field_check_and_the_pairing(tmp_path):
    import threading
    import time

    from stadionuhr.horelay import RelayError
    from stadionuhr.horelay.service import HttpAnswer
    hf = offline_fields(tmp_path, records=("A",), count=2)
    calls = []
    hf.relay("B").http_post = lambda *a: calls.append(a) or HttpAnswer(404, {}, b'{"error":"not-found"}')
    out = {}

    def run():
        try:
            hf.pair("B", "7KQ2-M9XD")
        except RelayError as e:
            out["code"] = e.code
    hf._pair_mu.acquire()                                              # a count change is under way
    t = threading.Thread(target=run)
    t.start()
    time.sleep(0.2)
    hf.config.set("ho_fields", {"count": 1})                           # ... and lowers the count
    hf._count = 1
    hf._pair_mu.release()
    t.join(5)
    assert out == {"code": "field_off"} and calls == []


def test_v151_config_and_outbox_load_unchanged_as_field_a(tmp_path):
    """The files of a v1.5.1 device: no ``ho_fields``, the link in ``ho_relay``, its outbox without the new fields."""
    data = tmp_path / "data"
    (data / "ho-relay").mkdir(parents=True)
    old_cfg = Config(data)                                             # what v1.5.1 wrote: the PIN, the link
    old_cfg.set("language", "de")
    old_cfg.set("ho_relay", rec("A"))
    ids = [new_entry_id() for _ in range(4)]
    outbox = {"v": 1, "epoch": 2, "relay_epoch": 2, "relay_last": 1, "rev": 7, "last_stop": None,
              "tracker": {"period": 1, "started": True, "ended": False}, "n": 4, "welcomed": True,
              "journal": {"epoch": 3, "seq": 12}, "relay_v": 1, "entries": [
                  {"id": ids[0], "type": "period.start", "body": body(), "epoch": 2, "seq": 1, "state": "applied",
                   "code": None, "at": 5, "n": 1, "jepoch": 3},
                  {"id": ids[1], "type": "goal.mark", "body": {"period": 1, "gs": 9, "team": "home", "ends": None},
                   "epoch": 2, "seq": 0, "state": "held", "code": None, "at": None, "n": 2, "jepoch": 3},
                  {"id": ids[2], "type": "period.end", "body": body(60), "epoch": 2, "seq": 2, "state": "refused",
                   "code": "final", "at": None, "n": 3, "jepoch": 3},
                  {"id": ids[3], "type": "period.start", "body": body(60, 2), "epoch": 2, "seq": 2, "state": "queued",
                   "code": None, "at": None, "n": 4, "jepoch": 3}]}
    raw = json.dumps(outbox)
    (data / "ho-relay" / "outbox.json").write_text(raw)
    before = (data / "config.json").read_bytes()
    hf = HoFields(Config(data), data, board=None, wallclock=None, clock_running=lambda: False,
                  offer_link_active=lambda: False, relay_kw={"base": OFFLINE})
    a = hf.relay("A")
    assert hf.count() == 1 and not hf.multi_setting() and not hf.multi() and a.paired
    assert a.outbox.entries() == outbox["entries"]
    assert all(a.outbox.get(k) == v for k, v in outbox.items() if k != "entries")
    assert a.outbox.get("host_mode") is None and a.outbox.get("game") == 0
    st = hf.status()
    assert [r["field"] for r in st["fields"]] == ["A"] and st["fields"][0]["paired"] is True
    assert st["fields"][0]["open_entries"] == 2
    assert (data / "config.json").read_bytes() == before                       # nothing rewritten
    assert (data / "ho-relay" / "outbox.json").read_text() == raw
    assert sorted(x.name for x in (data / "ho-relay").iterdir()) == ["outbox.json"]
    assert not hf.relay("B").paired and not hf.relay("C").paired


# ---- backup ----------------------------------------------------------------------------------------------------------
def test_backup_and_restore_of_the_field_links(tmp_path):
    app = create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "captures", data_dir=tmp_path / "data",
                     sound=make_service(tmp_path / "snd"), ho_relay_kw={"base": OFFLINE})
    with TestClient(app, client=LOCAL) as admin:
        assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        cfg = app.state.config
        b_, c_ = rec("B"), rec("C")
        cfg.set("ho_relay_b", b_)
        cfg.set("ho_relay_c", c_)
        cfg.set("ho_fields", {"count": 3})

        def config_of(resp):
            assert resp.status_code == 200, resp.text
            with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
                return json.loads(z.read("config.json"))
        plain = config_of(admin.get("/api/backup"))
        assert "ho_relay_b" not in plain and "ho_relay_c" not in plain and plain["ho_fields"] == {"count": 3}
        assert b_["token"] not in json.dumps(plain) and c_["token"] not in json.dumps(plain)
        secrets = {"secrets": 1, "confirm": "export-secrets"}
        bundle = admin.get("/api/backup", params=secrets).content
        full = config_of(admin.get("/api/backup", params=secrets))
        assert full["ho_relay_b"] == b_ and full["ho_relay_c"] == c_
        cfg.delete("ho_relay_b")
        cfg.set("ho_relay_c", rec("D"))
        cfg.set("ho_fields", {"count": 1})
        headers = {"Content-Type": "application/zip"}
        r = admin.post("/api/restore", content=bundle, headers=headers)          # secrets not confirmed: kept
        assert r.status_code == 200, r.text
        assert cfg.get("ho_relay_b") is None and cfg.get("ho_relay_c") == rec("D") and cfg.get("ho_fields") == {"count": 3}
        r = admin.post("/api/restore", params=secrets, content=bundle, headers=headers)
        assert r.status_code == 200, r.text
        assert cfg.get("ho_relay_b") == b_ and cfg.get("ho_relay_c") == c_


def test_a_bundle_with_a_bad_field_count_is_refused():
    from stadionuhr.backup import BundleError, is_secret_section, validate_config
    assert is_secret_section("ho_relay_b") and is_secret_section("ho_relay_c") and not is_secret_section("ho_fields")
    validate_config({"ho_fields": {"count": 3}, "ho_relay_b": rec("B")})
    for bad in ({"ho_fields": {"count": 4}}, {"ho_fields": {"count": "2"}}, {"ho_fields": {"count": 2, "x": 1}},
                {"ho_relay_c": {**rec("C"), "token": "short"}}, {"ho_relay_d": rec("D")}):
        with pytest.raises(BundleError):
            validate_config(bad)


# ---- HTTP ------------------------------------------------------------------------------------------------------------
@pytest.fixture
def api(tmp_path):
    fake = FakeRelay()
    clock = Clock()
    cfg = Config(tmp_path / "data")
    hf = HoFields(cfg, tmp_path / "data", board=None, wallclock=None, clock_running=lambda: clock.running,
                  offer_link_active=lambda: False,
                  relay_kw={"base": fake.base, "ws_base": fake.ws_base, "ping_first_s": 0.05, "backoff": (0.05, 0.1)})
    hf.start()
    app = FastAPI()
    install(app, hf, Auth(cfg))
    yield TestClient(app, client=LOCAL), TestClient(app, client=OTHER), hf, fake, clock
    hf.close(3.0)
    fake.close()


def test_fields_routes(api):
    op, viewer, hf, fake, clock = api
    for method, path in (("get", "/api/ho/fields"), ("post", "/api/ho/fields/count"),
                         ("post", "/api/ho/fields/B/pair"), ("post", "/api/ho/fields/B/unpair")):
        assert getattr(viewer, method)(path).status_code == 401, path
    st = op.get("/api/ho/fields").json()
    assert st == {"count": 1, "max": 3, "multi": False, "fields": [
        {"field": "A", "paired": False, "state": "unpaired", "since": None, "peer_mode": None, "open_entries": 0,
         "free": False, "lost": 0}]}
    assert op.post("/api/ho/fields/count", json={"count": 2}, headers={"Origin": "http://evil.example"}).status_code == 403
    clock.running = True
    r = op.post("/api/ho/fields/count", json={"count": 2})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "clock_running"
    clock.running = False
    for bad in ({"count": 9}, {"count": True}):
        r = op.post("/api/ho/fields/count", json=bad)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_count"
    assert op.post("/api/ho/fields/count", json={"n": 2}).status_code == 422
    assert op.post("/api/ho/fields/count", json={"count": 2}).json()["count"] == 2
    _, code = fake.create_link()
    r = op.post("/api/ho/fields/C/pair", json={"code": code})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "field_off"
    assert op.post("/api/ho/fields/D/pair", json={"code": code}).status_code == 404
    assert op.post("/api/ho/fields/D/unpair").status_code == 404
    r = op.post("/api/ho/fields/B/pair", json={"code": code})
    assert r.status_code == 200 and r.json()["paired"] is True
    token = hf.config.get("ho_relay_b")["token"]
    st = op.get("/api/ho/fields")
    assert token not in st.text and [f["paired"] for f in st.json()["fields"]] == [False, True]
    wait_for(lambda: hf.relay("B").status()["state"] == "online", what="B online")
    r = op.post("/api/ho/fields/B/unpair")
    assert r.status_code == 200 and r.json()["end_confirmed"] is True and hf.config.get("ho_relay_b") is None
