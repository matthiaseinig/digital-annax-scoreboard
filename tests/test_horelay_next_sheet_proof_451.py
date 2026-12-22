"""#451, #452, the second check of PR #454: a game goes to the next scoresheet only when it provably is not the signed one's.

The proof: its number differs from a game the signed scoresheet acknowledged entries of, or it began after this clock itself saw the
scoresheet Final (on a blank board, or after a "Neues Spiel"). Anything else stays and is shown (``lost``). Wrong goals on a
scoresheet are worse than missing goals that are shown. Each test is named after the finding it pins (F1 to F7); the outbox alone,
the lowest seam that shows it (the relay's and the host's answers by hand, as room.ts and host-connection.ts give them)."""
import asyncio
import json
import tempfile
import time
from pathlib import Path

import pytest

from stadionuhr.horelay.outbox import Outbox, copy_id
from stadionuhr.horelay.protocol import V2_TYPES
from stadionuhr.horelay.ulid import new_entry_id

PEN = {"period": 1, "gs": 6, "team": "home", "kind": "2", "number": 4, "queued": False}


def goal(gs=8, ends=None):
    return {"period": 1, "gs": gs, "team": "home", "ends": ends}


def board(c, now=None, frames=(), top=None, blank=False, held=False):
    """HoRelay._pi_game."""
    now = c if now is None else now
    return c, list(frames), now, max(c, now) if top is None else top, blank, held


class Clock:
    """An outbox and the journal behind it: ``put`` writes an entry of game ``number`` in journal epoch ``epoch``."""

    def __init__(self, number=True, acked_game_1=True):
        self.ob = Outbox(None)
        self.ob.set_game_journal(1, 1)
        self.ob.on_welcome(0, 0, 2, number)
        self.ob.on_host_mode("live", pi_game=board(1))
        self.seq, self.relay = {}, [1, 0]
        if acked_game_1:
            one = self.put("period.start", {"period": 1, "gs": 0})
            self.store(one, "applied")

    def put(self, type_, body, epoch=1, number=None):
        self.seq[epoch] = self.seq.get(epoch, 0) + 1
        return self.ob.append(new_entry_id(), type_, body, journal=(epoch, self.seq[epoch]), number=number)

    def store(self, e, result=None, code=None):
        """The relay stores the queued entry at the next place; the host's result."""
        e = self.ob.entry(e["id"])
        if e["epoch"] > self.relay[0]:
            self.relay = [e["epoch"], 0]
        self.relay[1] += 1
        assert self.ob.on_ack(e["id"], *self.relay, 5)
        if result:
            self.ob.on_result(e["id"], result, code)
        return self.ob.entry(e["id"])

    def final(self, b):
        self.ob.on_host_mode("final", pi_game=b)

    def refuse(self, *es):
        for e in es:
            self.ob.on_nack(e["id"], "final")

    def queued(self):
        return [e.get("copy_of") or e["id"] for e in self.ob.queued()]


# ---- F1 ---------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("connects", ["late in game 1", "after the signature"])
def test_f1_a_spare_clock_with_a_backup_sends_the_game_begun_after_the_signature(number, connects):
    """The spare acknowledged nothing of game 1 (or nothing at all), its board was blank at the Final; "Neues Spiel", game 2: all of it,
    also what comes after the takeover."""
    k = Clock(number, acked_game_1=False)
    if connects == "after the signature":
        k.ob.on_host_mode("final", pi_game=board(1, blank=True))
    else:
        k.final(board(1, blank=True))
    two = [k.put("period.start", {"period": 1, "gs": 0}, epoch=2), k.put("goal.mark", goal(), epoch=2)]
    k.refuse(*two)
    k.ob.on_host_mode("pregame", pi_game=board(2, frames=[{**two[0], "number": 2}]))
    assert set(k.queued()) >= {two[1]["id"]} and len(k.queued()) == 2
    after = k.put("goal.mark", goal(9), epoch=2)
    assert k.ob.entry(after["id"])["state"] == "queued" and k.ob.lost(2) == 0


def test_f1_a_game_on_a_restored_board_without_its_number_stays_and_is_shown():
    """The board held a game without a number at the Final (a restored backup, not blank): the number its next entry draws may be that
    game's, so it is no proof. It stays and is shown."""
    k = Clock(True, acked_game_1=False)
    k.final(board(1, top=1, held=True))
    late = k.put("goal.mark", goal(), epoch=1, number=7)
    k.refuse(late)
    k.ob.on_host_mode("pregame", pi_game=board(1, now=7, top=7))
    assert k.queued() == [] and k.ob.lost(7) == 1


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("when", ["after the signature", "before the signature"])
def test_f1_the_spare_clock_end_to_end(number, when):
    """The checker's e2e_spare.py: clock A plays game 1 and is backed up, the spare restores the backup and connects late in game 1;
    scoresheet 1 is signed; "Neues Spiel" (before or after the signature); game 2; the next scoresheet takes over; one more goal."""
    from ho_relay_fakes import FakeRelay, wait_for
    from test_horelay_restart_anchor import mid_period, synced
    from test_horelay_resume_number_433 import bundle, goal as score, link_a, put
    from test_multi_field_wiring import Site
    fake = FakeRelay()
    fake.v2, fake.takes_game = True, number
    t = Path(tempfile.mkdtemp())
    (t / "a").mkdir()
    (t / "b").mkdir()
    a = Site(t / "a", fake)
    lid = link_a(a)
    fake.host_mode("live", lid)
    mid_period(a)
    score(a)
    wait_for(lambda: len(fake.stored(lid)) >= 2, what="game 1 from clock A")
    data = bundle(a)
    a.stop()
    b = Site(t / "b", fake)
    try:
        put(b, data)
        b.online("A")
        synced(b, "A")
        ob = b.fields.relay("A").outbox
        wait_for(lambda: ob.get("host_mode") == "live", what="the spare online")
        if when == "before the signature":
            b.ok("/api/reset")
        for r in fake.stored(lid):
            fake.host_result(r["id"], "applied", link_id=lid)
        fake.host_mode("final", lid)
        wait_for(lambda: ob.get("host_mode") == "final", what="the signature")
        if when == "after the signature":
            b.ok("/api/reset")
        n = len(fake.stored(lid))
        mid_period(b)
        score(b)
        score(b)
        time.sleep(0.3)
        fake.host_mode("pregame", lid)
        wait_for(lambda: ob.get("host_mode") == "pregame", what="the takeover")
        score(b)
        wait_for(lambda: len(fake.stored(lid)) >= n + 4, what="game 2 on the next scoresheet")
        assert [r["type"] for r in fake.stored(lid)[n:]] == ["period.start", "goal.mark", "goal.mark", "goal.mark"]
        assert b.c.get("/api/ho/relay/status").json()["lost"] == 0
    finally:
        b.stop()
        fake.close()


# ---- F2 ---------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_f2_the_goals_of_a_game_played_offline_and_signed_by_hand_do_not_go_to_the_scoresheet_after_it(number):
    """Scoresheet 2 took over (seen), game 2 ran while the clock was offline, scoresheet 2 was signed by hand; the clock comes back to
    Final, scoresheet 3 takes over with game 2 still on the board: scoresheet 2 acknowledged nothing of this clock, game 2 began before
    its Final: nothing proves whose it is. Its goals and penalties stay and are shown; its periods go, as before #451: for all this clock
    knows game 2 may be in play, and then what it enters from here on needs them."""
    k = Clock(number)
    k.final(board(1))
    k.ob.on_host_mode("pregame", pi_game=board(1, top=1, blank=True))
    k.ob.on_host_mode("live")
    two = [k.put("period.start", {"period": 1, "gs": 0}, epoch=2), k.put("goal.mark", goal(), epoch=2),
           k.put("penalty.start", PEN, epoch=2), k.put("period.end", {"period": 1, "gs": 1200}, epoch=2)]
    k.final(board(2, frames=[{**two[0], "number": 2}]))            # back: the welcome says Final
    k.refuse(*two)
    k.ob.on_host_mode("pregame", pi_game=board(2, frames=[{**two[0], "number": 2}, {**two[3], "number": 2}]))
    assert k.queued() == [two[0]["id"], two[3]["id"]] and k.ob.lost(2) == 2


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_f2_another_scoresheet_named_in_the_game_info_voids_what_the_one_before_acknowledged(number):
    """The same with the takeover unseen too: the game info (tk.v3) names another scoresheet than the one that acknowledged game 1, so
    that one's game 1 does not prove that game 2 is not the signed one's: its goal stays."""
    k = Clock(number)
    k.ob.on_sheet("S1", board(1))
    two = [k.put("period.start", {"period": 1, "gs": 0}, epoch=2), k.put("goal.mark", goal(), epoch=2)]
    k.final(board(2, frames=[{**two[0], "number": 2}]))
    k.ob.on_sheet("S2", board(2, frames=[{**two[0], "number": 2}]))
    k.refuse(*two)
    k.ob.on_host_mode("pregame", pi_game=board(2, frames=[{**two[0], "number": 2}]))
    k.ob.on_sheet("S3")
    assert k.queued() == [two[0]["id"]] and k.ob.lost(2) == 1


def test_f2_the_same_scoresheet_reopened_keeps_what_it_acknowledged():
    """A withdrawn signature (final, live) with the same scoresheet named: its evidence holds, game 2 goes at the next takeover."""
    k = Clock(True)
    k.ob.on_sheet("S1", board(1))
    k.final(board(1))
    k.ob.on_host_mode("live", pi_game=board(1))
    k.ob.on_sheet("S1", board(1))
    k.final(board(1))
    two = k.put("goal.mark", goal(), epoch=2)
    k.refuse(two)
    k.ob.on_host_mode("pregame", pi_game=board(2))
    assert k.queued() == [two["id"]]


# ---- F4 ---------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("what", ["goal.revoke", "penalty.correct"])
def test_f4_a_correction_of_what_the_signed_scoresheet_refused_never_goes_before_it(what):
    """The relay took the takeover before the clock heard it: a correction written then must not reach the next scoresheet before the
    entry it names (the host merges an unknown revoke and the goal stays). It waits here and goes behind it."""
    k = Clock(True)
    k.final(board(1))
    if what == "goal.revoke":
        first = k.put("goal.mark", goal(), epoch=2)
        k.refuse(first)
        fix = k.put("goal.revoke", {"target": first["id"]}, epoch=2)
    else:
        first = k.put("penalty.start", PEN, epoch=2)
        k.refuse(first)
        fix = k.put("penalty.correct", {"target": first["id"], "gs": 7, "number": 5}, epoch=2)
    assert k.ob.entry(fix["id"])["state"] == "refused" and k.ob.queued() == []
    k.ob.on_host_mode("pregame", pi_game=board(2))
    assert k.queued() == [first["id"], fix["id"]]


def test_f4_one_queued_before_the_signature_is_held_back_when_it_would_go_out():
    k = Clock(True)
    first = k.put("goal.mark", goal(), epoch=2)
    fix = k.put("goal.revoke", {"target": first["id"]}, epoch=2)
    k.final(board(2))
    k.refuse(first)
    assert k.ob.sending(fix["id"]) is False and k.ob.entry(fix["id"])["code"] == "final"
    k.ob.on_host_mode("pregame", pi_game=board(2))
    new = k.put("goal.mark", goal(9), epoch=2)
    assert k.queued() == [first["id"], fix["id"], new["id"]]       # a new entry behind the resend


# ---- F5 ---------------------------------------------------------------------------------------------------------------------------
def test_f5a_goals_refused_when_a_second_field_is_paired_are_shown():
    k = Clock(True)
    goals = [k.put("goal.mark", goal(gs)) for gs in (8, 9)]
    assert k.ob.refuse_types(V2_TYPES, "multi-field") == 2
    assert k.ob.lost(1) == 2
    k.final(board(1))
    rest = k.put("goal.mark", goal(10), epoch=2)
    k.refuse(rest)
    k.ob.on_host_mode("pregame", v1_only=True, pi_game=board(2))
    assert k.ob.lost(2) == 1 and k.ob.queued() == [] and all(k.ob.entry(g["id"])["code"] == "multi-field" for g in goals)


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_f5b_game_2_over_and_an_accident_on_the_board_at_the_takeover(number):
    """Game 2 is not on the board: it may have had no scoresheet at all, so nothing of it goes on its own, all of it is shown. Resumed
    ("Neues Spiel" was an accident) and in play, it goes."""
    k = Clock(number)
    k.final(board(1))
    two = [k.put("goal.mark", goal(gs), epoch=2) for gs in (8, 9)]
    k.refuse(*two)
    k.ob.on_host_mode("pregame", pi_game=board(3, blank=True))
    assert k.queued() == [] and k.ob.lost(3) == 2 and k.ob.waits(2)
    k.ob.plays_on(board(3, now=2))
    assert k.queued() == [e["id"] for e in two] and k.ob.lost(2) == 0


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_f5c_game_2_complete_and_game_3_begun_at_the_takeover(number):
    k = Clock(number)
    k.final(board(1))
    two = [k.put("goal.mark", goal(gs), epoch=2) for gs in (8, 9)]
    three = k.put("period.start", {"period": 1, "gs": 0}, epoch=3)
    k.refuse(*two, three)
    k.ob.on_host_mode("pregame", pi_game=board(3, frames=[{**three, "number": 3}]))
    assert [e["id"] for e in two if e["id"] in k.queued()] == [] and k.ob.lost(3) == 2
    k.ob.plays_on(board(3, frames=[{**three, "number": 3}]))             # game 3 plays: nothing of game 2 changes
    k.ob.plays_on(board(3, frames=[{**three, "number": 3}], now=2))      # "Spiel fortsetzen" back to game 2: it goes
    went = [e["id"] for e in two if e["id"] in k.queued()]               # (without the number two begun games are not told apart: shown)
    assert (went, k.ob.lost(2)) == (([e["id"] for e in two], 0) if number else ([], 2))


def test_f5d_a_goal_whose_ack_was_lost_and_that_the_signed_scoresheet_refused():
    """The relay stored it for the old scoresheet (the ack lost); at the takeover it goes again under its id, the relay answers that at
    the old place, the session asks for its result: refused as Final, so it goes under a new id."""
    k = Clock(True)
    g = k.put("goal.mark", goal(), epoch=2)
    old_place = [1, 2]
    k.final(board(2))
    k.ob.on_host_mode("pregame", pi_game=board(2))
    assert k.queued() == [g["id"]]
    assert k.ob.on_ack(g["id"], *old_place, 5) and k.ob.entry(g["id"])["g"] < k.ob.get("game")      # session.py: pull_due
    k.ob.on_result(g["id"], "rejected", "final")
    assert [e["id"] for e in k.ob.queued()] == [copy_id(g["id"], 1)] and k.ob.lost(2) == 0


def test_f5e_a_correction_refused_while_its_target_waits_follows_the_target_without_the_number():
    k = Clock(False)
    pen = k.store(k.put("penalty.start", PEN, epoch=2), "waiting")
    cor = k.store(k.put("penalty.correct", {"target": pen["id"], "gs": 7, "number": 5}, epoch=2), "rejected", "target")
    k.final(board(2))
    k.ob.on_host_mode("pregame", pi_game=board(2))
    k.ob.on_result(pen["id"], "rejected", "final")
    assert k.queued() == [pen["id"], cor["id"]]
    assert k.ob.queued()[1]["body"]["target"] == k.ob.queued()[0]["id"] and k.ob.lost(2) == 0


# ---- F7 ---------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("leftover", ["the horn", "a period reopened", "a penalty cleared"])
def test_f7_what_only_closes_the_signed_game_raises_no_notice(leftover):
    """Signed before the horn and taken over before "Neues Spiel": the signed game's period end, a reopened period, a cleared penalty."""
    k = Clock(True)
    pen = k.store(k.put("penalty.start", PEN), "applied")
    k.final(board(1))
    k.ob.on_host_mode("pregame", pi_game=board(1))
    e = {"the horn": lambda: k.put("period.end", {"period": 1, "gs": 1200}),
         "a period reopened": lambda: k.put("period.start", {"period": 3, "gs": 2400}),
         "a penalty cleared": lambda: k.put("penalty.end", {"target": pen["id"], "gs": 900})}[leftover]()
    assert k.ob.entry(e["id"])["state"] == "refused" and k.ob.lost(1) == 0


# ---- the second check: C2-F2 to C2-F5 -----------------------------------------------------------------------------------------------
def reopened(number, tk3):
    """Scoresheet 1 (game 1) is signed; game 2 begins, its period start, goal and penalty are refused as Final; the scorekeeper withdraws
    the signature (final, then live): the same scoresheet is open again, or (unseen) the next one is live already."""
    k = Clock(number)
    if tk3:
        k.ob.on_sheet("S1", board(1))
    k.final(board(1))
    two = [k.put("period.start", {"period": 1, "gs": 0}, epoch=2), k.put("goal.mark", goal(), epoch=2), k.put("penalty.start", PEN, epoch=2)]
    k.refuse(*two)
    b = board(2, frames=[{**two[0], "number": 2}])
    k.ob.on_host_mode("live", pi_game=b)
    return k, two, b


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("tk3", [True, False], ids=["tk3", "no-tk3"])
def test_c2_f2_a_reopened_scoresheet_gets_no_more_of_game_2_than_e3a05e07(number, tk3):
    """Final, then live may be scoresheet 1 open again: of game 2 only the period copy goes, as e3a05e07 sent it; the goal and the penalty
    wait and are shown."""
    k, two, b = reopened(number, tk3)
    if tk3:
        k.ob.on_sheet("S1", b)
    assert [e["type"] for e in k.ob.queued()] == ["period.start"] and k.ob.queued()[0]["id"] != two[0]["id"]
    assert k.ob.lost(2) == 2
    assert all(k.ob.entry(e["id"])["state"] == "refused" for e in two[1:])


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_c2_f2_the_game_info_naming_another_scoresheet_sends_what_waited(number):
    """The game info after the mode names another scoresheet: it is the next one, live already; game 2 goes there, in its order."""
    k, two, b = reopened(number, True)
    k.ob.on_sheet("S2", b)
    q = k.ob.queued()
    assert [e["type"] for e in q] == ["period.start", "goal.mark", "penalty.start"]
    assert [e["id"] for e in q[1:]] == [e["id"] for e in two[1:]] and k.ob.lost(2) == 0


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("tk3", [True, False], ids=["tk3", "no-tk3"])
def test_c2_f2_signed_again_game_2_goes_to_the_next_scoresheet_or_is_shown(number, tk3):
    """The reopened scoresheet 1 is signed again and scoresheet 2 takes over: game 2 never was on scoresheet 1. With the game info naming
    scoresheet 1 again its evidence holds and game 2 goes to scoresheet 2; without it, it stays and is shown."""
    k, two, b = reopened(number, tk3)
    if tk3:
        k.ob.on_sheet("S1", b)
    for e in k.ob.queued():                                           # the period copy: the host keeps it waiting, or merges it
        k.store(e, "waiting" if number else "merged")
    on_s1 = [e["copy_of"] if "copy_of" in e else e["id"] for e in k.ob.entries() if e["state"] in ("stored", "waiting", "merged", "applied")]
    assert not {e["id"] for e in two[1:]} & set(on_s1)
    k.final(b)
    for e in k.ob.entries():
        if e["state"] == "waiting":
            k.ob.on_result(e["id"], "rejected", "final")
    k.refuse(*k.ob.queued())
    k.ob.on_host_mode("pregame", pi_game=b)
    if tk3:
        assert {e["id"] for e in two[1:]} <= set(k.queued()) and k.ob.lost(2) == 0
    else:
        assert not {e["id"] for e in two[1:]} & set(k.queued()) and k.ob.lost(2) >= 2


def test_c2_f4_settled_entries_of_older_games_leave_the_outbox():
    """A cup day: what scoresheets took and settled two takeovers ago leaves the file; what any rule still reads stays (the current and
    the previous host game, one entry per game number, everything not settled)."""
    k = Clock(True, acked_game_1=False)
    for g in range(1, 9):
        b = board(g)
        if g > 1:
            k.ob.on_host_mode("pregame", pi_game=board(g, blank=True))
            k.ob.on_host_mode("live", pi_game=b)
        for i in range(30):
            k.store(k.put("goal.mark" if i else "period.start", goal(i) if i else {"period": 1, "gs": 0}, epoch=g, number=g), "applied")
        k.final(b)
    left = k.ob.entries()
    assert len(left) <= 2 * 30 + 8 and {e["number"] if "number" in e else e["jepoch"] for e in left} == set(range(1, 9))
    k.ob.on_host_mode("pregame", pi_game=board(9, blank=True))
    nine = k.put("goal.mark", goal(), epoch=9, number=9)
    assert k.ob.entry(nine["id"])["state"] == "queued" and k.ob.lost(9) == 0 and k.ob.refused(9) == 0


def test_c2_f5_game_2_given_up_for_game_1_at_the_takeover_is_shown():
    """"Spiel fortsetzen" back to game 1 and the next scoresheet takes over then: game 2's goals the signed scoresheet refused neither go nor
    vanish: they count."""
    k = Clock(True)
    k.final(board(1))
    two = [k.put("goal.mark", goal(gs), epoch=2) for gs in (8, 9)]
    k.refuse(*two)
    k.ob.on_host_mode("pregame", pi_game=board(2, now=1, top=2))
    assert k.queued() == [] and k.ob.lost(1) == 2


# ---- C2-F3: the real Session --------------------------------------------------------------------------------------------------------
class StubConn:
    def __init__(self):
        self.sent = []

    async def send(self, text):
        self.sent.append(json.loads(text))

    async def close(self):
        pass


def session(body, **kw):
    from stadionuhr.horelay.session import Session
    from stadionuhr.horelay.timesync import OffsetEstimator

    async def go():
        conn = StubConn()
        s = Session(conn, Outbox(None), OffsetEstimator(), anchor=lambda: None, last_stop=lambda: None, status=lambda **k: None,
                    ending=lambda: False, **kw)
        s.version = 2
        await body(s, conn)
    asyncio.run(go())


def test_c2_f3_the_session_asks_before_an_entry_goes_out():
    """session.py ``sending``: a correction queued before the signature whose goal the signed scoresheet refused never goes out alone."""
    async def body(s, conn):
        ob = s.outbox
        ob.set_game_journal(1, 1)
        ob.on_welcome(1, 0, 2, True)
        ob.on_host_mode("live")
        g = ob.append(new_entry_id(), "goal.mark", goal(), journal=(1, 1))
        fix = ob.append(new_entry_id(), "goal.revoke", {"target": g["id"]}, journal=(1, 2))
        ob.on_host_mode("final")
        ob.on_nack(g["id"], "final")
        assert await s._send_entry(fix["id"]) is True
        assert [m["id"] for m in conn.sent if m.get("t") == "entry"] == [] and fix["id"] not in s.inflight
        assert ob.entry(fix["id"])["state"] == "refused"
    session(body)


def test_c2_f3_a_late_ack_of_an_entry_sent_again_asks_for_the_result():
    """session.py ``ack``: an entry sent again for the next game that the scoresheet before had: the session pulls its result."""
    async def body(s, conn):
        ob = s.outbox
        ob.set_game_journal(1, 1)
        ob.on_welcome(1, 0, 2, True)
        ob.on_host_mode("live", pi_game=board(1))
        g = ob.append(new_entry_id(), "goal.mark", goal(), journal=(1, 1))
        assert ob.sending(g["id"])                                    # on its way when the scoresheet is signed and taken over
        ob.on_host_mode("final", pi_game=board(1))
        ob.on_host_mode("pregame", pi_game=board(2, blank=True))
        s.pull_due = False
        s._handle({"t": "ack", "id": g["id"], "epoch": 1, "seq": 1, "atServerMs": 5})
        assert ob.entry(g["id"])["state"] == "stored" and s.pull_due is True
        fresh = ob.append(new_entry_id(), "goal.mark", goal(9), journal=(2, 2))
        e = ob.entry(fresh["id"])
        s.pull_due = False
        s._handle({"t": "ack", "id": fresh["id"], "epoch": e["epoch"], "seq": e["seq"], "atServerMs": 6})
        assert ob.entry(fresh["id"])["state"] == "stored" and s.pull_due is False
    session(body)


@pytest.mark.parametrize("in_flight", [True, False], ids=["in-flight", "none-in-flight"])
def test_c2_f3_an_entry_on_its_way_at_the_next_game_keeps_its_epoch_closed(in_flight):
    """session.py ``mode``: with an entry on its way the next game opens a new epoch (the relay may store it in the current one); with none
    it reuses the clock's own new epoch."""
    async def body(s, conn):
        ob = s.outbox
        ob.on_welcome(1, 0, 2, False)
        ob.on_host_mode("final")
        assert ob.new_epoch() == 2
        e = ob.append(new_entry_id(), "period.start", {"period": 1, "gs": 0})
        if in_flight:
            s.inflight[e["id"]] = 1.0
        s._handle({"t": "mode", "mode": "pregame"})
        assert ob.get("epoch") == (3 if in_flight else 2) and ob.entry(e["id"])["epoch"] == ob.get("epoch")
    session(body)


# ---- the third check: C3-F1 to C3-F3 (after a possible reopen nothing of game 2 but the period copies goes until it is decided) ----------
def waits_on_s1(number=True, what="goal.mark"):
    """Scoresheet 1 (game 1, named in the game info) took game 2's ``what`` and kept it waiting; it is signed and refuses it as Final;
    final, then live: maybe scoresheet 1 open again (a withdrawn signature), maybe the next one live already."""
    k = Clock(number)
    k.ob.on_sheet("S1", board(1))
    first = k.store(k.put(what, PEN if what == "penalty.start" else goal(), epoch=2), "waiting")
    b = board(2, frames=[{**first, "number": 2}])
    k.final(b)
    k.ob.on_result(first["id"], "rejected", "final")
    k.ob.on_host_mode("live", pi_game=b)
    return k, first, b


FIXES = {"goal.revoke": ("goal.mark", lambda t: ("goal.revoke", {"target": t})),
         "penalty.correct": ("penalty.start", lambda t: ("penalty.correct", {"target": t, "gs": 7, "number": 5})),
         "penalty.end": ("penalty.start", lambda t: ("penalty.end", {"target": t, "gs": 900})),
         "goal ends": ("penalty.start", lambda t: ("goal.mark", goal(9, ends=t)))}


@pytest.mark.parametrize("what", list(FIXES))
@pytest.mark.parametrize("sent", [False, True], ids=["queued-at-the-info", "sent-before-the-info"])
def test_c3_f2_a_correction_of_a_waiting_entry_waits_with_it_and_goes_behind_it(what, sent):
    """The operator takes the goal back (or corrects or ends the penalty, or a goal ends it) before the game info: the correction waits with
    its target whatever the target's state, is shown, and when the game info names the next scoresheet the target goes first, then the
    correction naming the target's new id. Never the correction alone: the host merges an unknown revoke and the goal stands."""
    kind, fix_of = FIXES[what]
    k, first, b = waits_on_s1(True, kind)
    fix = k.put(*fix_of(first["id"]), epoch=2)
    stored = []
    if sent:
        for e in k.ob.queued():
            if k.ob.sending(e["id"]):
                stored.append(k.store(e, "applied"))
    assert all((e.get("copy_of") or e["id"]) != fix["id"] for e in stored + k.ob.queued())
    assert k.ob.entry(fix["id"])["state"] == "refused" and k.ob.entry(fix["id"])["wait"] == k.ob.get("game")
    assert k.ob.lost(2) == {"goal.revoke": 0, "goal ends": 2}.get(what, 1)      # a goal taken back again misses nowhere (``_missing``)
    k.ob.on_sheet("S2", b)
    q = [e for e in k.ob.queued() if e["type"] not in ("period.start", "period.end")]
    assert [e.get("copy_of") or e["id"] for e in q] == [first["id"], fix["id"]]
    assert fix_of(q[0]["id"])[1]["target" if what != "goal ends" else "ends"] in (q[1]["body"].get("target"), q[1]["body"].get("ends"))
    assert k.ob.lost(2) == 0


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
@pytest.mark.parametrize("info", ["S1 again", "S2 named after", "S2 named before"])
def test_c3_f3_a_late_refusal_as_final_after_a_possible_reopen_waits(number, info):
    """Game 2's penalty waits on scoresheet 1; it is signed, the link drops before the results, the signature is withdrawn meanwhile. The
    late result (rejected as Final) must not carry the penalty into what may be scoresheet 1 open again: it waits and is shown, until the
    game info names another scoresheet (then it goes) or the next takeover decides it. Once the game info named the next scoresheet, a late
    refusal goes at once."""
    k = Clock(number)
    k.ob.on_sheet("S1", board(1))
    two = [k.store(k.put("period.start", {"period": 1, "gs": 0}, epoch=2), "waiting"),
           k.store(k.put("penalty.start", PEN, epoch=2), "waiting")]
    b = board(2, frames=[{**e, "number": 2} for e in two])
    k.final(b)
    k.ob.on_welcome(k.ob.get("relay_epoch"), k.ob.get("relay_last"), 2, number)
    k.ob.on_host_mode("live", pi_game=b)
    if info == "S1 again":
        k.ob.on_sheet("S1", b)
    elif info == "S2 named before":
        k.ob.on_sheet("S2", b)
    before = k.queued()
    k.ob.on_result(two[1]["id"], "rejected", "final")
    if info == "S2 named before":
        assert k.queued() == before + [two[1]["id"]] and k.ob.lost(2) == 0
        return
    assert k.queued() == before and two[1]["id"] not in before and k.ob.lost(2) >= 1
    if info == "S2 named after":
        k.ob.on_sheet("S2", b)
        assert two[1]["id"] in k.queued() and k.ob.lost(2) == 0
    else:
        k.refuse(*k.ob.queued())
        k.final(b)
        k.ob.on_host_mode("pregame", pi_game=b)
        k.ob.on_sheet("S2", b)
        assert two[1]["id"] in k.queued() and k.ob.lost(2) == 0


@pytest.mark.parametrize("tk3", [True, False], ids=["tk3", "no-tk3"])
def test_c3_f1_an_acknowledged_entry_waiting_at_the_reopen_is_decided_at_the_next_takeover(tk3):
    """Game 2's goal, stored on scoresheet 1 and refused as Final, waits through the withdrawn signature. Scoresheet 1 is signed again and
    scoresheet 2 takes over: that takeover decides it like anything refused as Final. With the game info scoresheet 1's evidence holds
    and the goal goes to scoresheet 2; without it, it stays and is shown while that host game lasts, whatever is on the board."""
    k = Clock(True)
    if tk3:
        k.ob.on_sheet("S1", board(1))
    g = k.store(k.put("goal.mark", goal(), epoch=2), "waiting")
    b = board(2, frames=[{**g, "number": 2}])
    k.final(b)
    k.ob.on_result(g["id"], "rejected", "final")
    k.ob.on_host_mode("live", pi_game=b)
    if tk3:
        k.ob.on_sheet("S1", b)
    assert k.queued() == [] and k.ob.lost(2) == 1
    k.final(b)
    k.ob.on_host_mode("pregame", pi_game=b)
    if tk3:
        k.ob.on_sheet("S2", b)
        assert k.queued() == [g["id"]] and k.ob.lost(2) == 0 and k.ob.lost(3) == 0
    else:
        assert k.queued() == [] and k.ob.lost(2) == 1 and k.ob.lost(3) == 1
    assert not any("wait" in e for e in k.ob.entries())


# ---- the third check of the rewrite: an entry that waited for a scoresheet -------------------------------------------------------------
def test_451_a_waiting_entry_belongs_to_the_scoresheet_that_goes_live():
    """Game 2's goal waits when another scoresheet takes the link over unseen (only the game info says so); that one goes live and takes
    it. At the next takeover it is the signed one's, so game 3 goes on with the open scoresheet."""
    k = Clock(False)
    k.ob.on_sheet("S1", board(1))
    k.final(board(1))
    k.ob.on_host_mode("preparation", pi_game=board(2, blank=True))
    k.ob.on_sheet("S2", board(2, blank=True))
    g = k.store(k.put("goal.mark", goal(), epoch=2), "waiting")
    k.ob.on_sheet("S3", board(2))
    k.ob.on_host_mode("live", pi_game=board(2))
    k.ob.on_result(g["id"], "applied")
    k.put("period.start", {"period": 1, "gs": 0}, epoch=3)
    k.ob.on_host_mode("preparation", pi_game=board(3))
    k.ob.on_sheet("S4", board(3))
    late = k.put("goal.mark", goal(9), epoch=3)
    assert k.ob.entry(late["id"])["state"] == "queued" and k.ob.lost(3) == 0


def test_451_a_goal_the_next_scoresheet_passes_over_is_counted():
    """Game 2's goal waited on scoresheet 2; scoresheet 3 took the link over (the game info) and calls it superseded: nobody has it."""
    k = Clock(True)
    k.ob.on_sheet("S1", board(1))
    k.final(board(1))
    k.ob.on_host_mode("preparation", pi_game=board(2, blank=True))
    k.ob.on_sheet("S2", board(2, blank=True))
    g = k.store(k.put("goal.mark", goal(), epoch=2), "waiting")
    k.ob.on_sheet("S3", board(2))
    k.ob.on_result(g["id"], "superseded")
    assert k.ob.lost(2) == 1


def test_451_the_late_end_of_a_test_game_is_no_proof_against_the_scoresheets_own_game():
    """Fuzz seed 5007: a test game's goal waited on scoresheet 1; scoresheet 2 took only its period end and so holds the goal of its own
    game 3 as waiting. That goal is not proven to be another scoresheet's: it stays and is counted."""
    k = Clock(True)
    test = k.store(k.put("goal.mark", goal(), epoch=2), "waiting")
    k.final(board(2))
    k.ob.on_result(test["id"], "rejected", "final")
    k.ob.on_host_mode("preparation", pi_game=(*board(2), False))
    k.ob.on_host_mode("live")
    k.store(k.put("period.end", {"period": 1, "gs": 1200}, epoch=2), "applied")
    g = k.store(k.put("goal.mark", goal(), epoch=3), "waiting")
    k.final(board(3))
    k.ob.on_result(g["id"], "rejected", "final")
    k.ob.on_host_mode("preparation", pi_game=board(3))
    assert g["id"] not in k.queued() and k.ob.lost(3) == 1
