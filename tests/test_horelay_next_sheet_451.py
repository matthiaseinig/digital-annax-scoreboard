"""#451, #452: what a signed scoresheet refused of the game on the board goes to the next one.

Game 2 runs on the clock while game 1 is still being signed: the relay refuses its entries ("final"). When the next scoresheet
takes the link over they go again: one the relay never stored with its own id, one it stored and the scoresheet then refused
(``superseded``, ``rejected`` "final") with a new id, and every correction or revoke names the id its target has now. Nothing
of the signed game and nothing of a practice. A clock the signed scoresheet got nothing from (a spare with a restored backup, a code
typed late) does not take the game on its board for the signed one.

The relay is the strict local fake (ho_relay_fakes.py), the scoresheet behind it ``Sheet``: hockey-online's own rules for what
it takes (app/src/tk/host-connection.ts and host-v2.ts at 3f0ac62ab)."""
import json
import time
from types import SimpleNamespace

import pytest
from ho_relay_fakes import FakeRelay, wait_for
from test_horelay_fields import Game, pair_fields
from test_horelay_game_number_419 import FAST, end_period, online, sent, start_period

from stadionuhr.config import Config
from stadionuhr.horelay import protocol as p
from stadionuhr.horelay.fields import HoFields
from stadionuhr.horelay.outbox import Outbox, copy_id
from stadionuhr.horelay.service import HoRelay, field_entry_id
from stadionuhr.horelay.ulid import new_entry_id

QUIET_S = 0.4
TARGETS = ("penalty.correct", "penalty.end", "goal.revoke")


class Sheet:
    """The scoresheet that took the link over: what it makes of the entries the relay hands it, in (epoch, seq) order."""

    def __init__(self, fake, link, number=None):
        self.fake, self.link, self.number = fake, link, number
        room = fake.room(link)
        self.place = (room.epoch, room.last_seq)          # its first welcome: what is stored up to here came before it

    def taken(self) -> list[dict]:
        """The entries that come into it. An entry from before the takeover only when the number says it waits for this one."""
        rows = self.fake.stored(self.link)
        out = [r for r in rows if (r["epoch"], r["seq"]) > self.place or (
            r["status"] == "waiting" and self.number is not None and r["body"].get("game") == self.number)]
        return [r for r in out if self.number is None or r["body"].get("game") == self.number]

    def check(self) -> list[str]:
        """The types it took. Every correction names something that is in it already; nothing twice."""
        ids: list[str] = []
        for r in self.taken():
            if r["type"] in TARGETS:
                assert r["body"]["target"] in ids, f"{r['type']} of an unknown target (rejected)"
            assert r["id"] not in ids
            ids.append(r["id"])
        return [r["type"] for r in self.taken()]


@pytest.fixture(params=[True, False], ids=["number", "no-number"])
def fake(request):
    relay = FakeRelay()
    relay.v2, relay.takes_game = True, request.param
    yield relay
    assert all(not r.violations for r in relay.rooms.values())
    relay.close()


@pytest.fixture
def game(tmp_path):
    return Game(tmp_path)


@pytest.fixture
def boot(tmp_path, fake, game):
    """The relay side of the clock on the data folder; called again: a restart."""
    made = []

    def end():
        for hf in made:
            hf.close(3.0)
            for f in hf.names:
                r = hf.relay(f)
                assert r._thread is None or not r._thread.is_alive()
                if r._on_journal in game.j.listeners:
                    game.j.listeners.remove(r._on_journal)
        made.clear()

    def start():
        end()
        hf = HoFields(Config(tmp_path / "data"), tmp_path / "data", board=game.b, wallclock=None,
                      clock_running=lambda: game.b.clock.running,
                      relay_kw={"base": fake.base, "ws_base": fake.ws_base, **FAST})
        hf.attach_journal(game.j)
        hf.start()
        made.append(hf)
        return hf
    start.end = end
    yield start
    end()


def numbered(fake):
    return fake.takes_game


def settled(hf, f="A"):
    """Nothing on the way, nothing queued."""
    ob = hf.relay(f).outbox
    wait_for(lambda: not ob.queued(), what=f"field {f}: everything answered")


def signed_game_1(fake, hf, game, f="A", lid=None):
    """Game 1 on the clock and on the scoresheet, then signed."""
    lid = lid or pair_fields(fake, hf, f)[f]
    fake.host_mode("live", lid)
    online(hf, f)
    start_period(game)
    game.b.goal("home")
    end_period(game)
    settled(hf, f)
    for r in fake.stored(lid):
        fake.host_result(r["id"], "applied", link_id=lid)
    fake.host_mode("final", lid)
    return lid


def play_on(hf, game, f="A", mode="pregame"):
    """The next scoresheet has the link and the clock, which a goal or a penalty stopped, runs again: game 2 is in play there."""
    wait_for(lambda: hf.relay(f).outbox.get("host_mode") == mode, what="the takeover")
    game.b.start_clock()


def play_game_2(game):
    """Every type of entry: their journal ids, in order. Then the next period runs."""
    out = []
    game.b.reset()
    game.j.listeners.append(lambda e: out.append(e))
    b = game.b
    start_period(game)
    b.add_penalty("guest", 2, number=17)
    b.edit_penalty("guest", 0, number=18, set_number=True)
    b.goal("home")                                                   # ends the penalty
    b.add_penalty("home", 2, number=4)
    b.clear_penalty("home", 0)
    b.goal("guest")
    b.goal("guest", -1)
    b.call_timeout("home")
    with b.lock:
        game.j.append(b, "goalie.change", {"team": "guest", "action": "empty", "number": None})
    end_period(game)
    start_period(game)
    from stadionuhr.journal import relay_entry
    return [e["id"] for e in out if relay_entry(e) is not None]


def refused_final(hf, ids, f="A"):
    ob = hf.relay(f).outbox
    wait_for(lambda: all((ob.entry(i) or {}).get("code") == "final" for i in ids), what="refused by the signed scoresheet")


def next_sheet(fake, hf, game, lid, f="A", mode="pregame"):
    s = Sheet(fake, lid, game.j.game if numbered(fake) else None)
    fake.host_mode(mode, lid)
    return s


def its_ids(fake, hf, ids, f="A"):
    """The ids the next scoresheet must get for the refused ``ids``: their own; the periods' copies, as e3a05e07 and 1.9.7 send them."""
    ob = hf.relay(f).outbox
    v1 = {i for i in ids if ob.entry(i)["type"] in p.V1_TYPES}
    return [copy_id(i, ob.get("game")) if i in v1 else i for i in ids]


# ---- #451 AC1 ------------------------------------------------------------------------------------------------------------------
def test_451_ac1_every_refused_entry_of_the_game_on_the_board_arrives_on_the_next_sheet(fake, boot, game):
    hf = boot()
    lid = signed_game_1(fake, hf, game)
    ids = play_game_2(game)
    assert {hf.relay("A").outbox.entry(i)["type"] for i in ids} == set(p.ENTRY_TYPES)
    refused_final(hf, ids)
    s = next_sheet(fake, hf, game, lid)
    wait_for(lambda: len(s.taken()) >= len(ids), what="game 2 on the next scoresheet")
    settled(hf)
    time.sleep(QUIET_S)
    assert [r["id"] for r in s.taken()] == its_ids(fake, hf, ids)
    s.check()
    assert [r["epoch"] for r in s.taken()] == [2] * len(ids) and [r["seq"] for r in s.taken()] == list(range(1, len(ids) + 1))
    end_period(game)
    wait_for(lambda: len(s.taken()) == len(ids) + 1, what="the game goes on")
    assert s.check()[-1] == "period.end"


def test_451_ac1_the_anchor_of_the_game_goes_out_before_its_entries(fake, boot, game):
    """Also when the link was away between the signature and the takeover."""
    hf = boot()
    lid = signed_game_1(fake, hf, game)
    refused_final(hf, play_game_2(game))
    fake.offline(lid)
    conn = fake.room(lid).connects
    s = next_sheet(fake, hf, game, lid)
    fake.offline(lid, False)
    wait_for(lambda: len(s.taken()) >= 11, what="game 2 on the next scoresheet")
    mine = [json.loads(f) for c, f in fake.room(lid).wire if c > conn]
    if numbered(fake):
        kinds = [m["t"] for m in mine if m["t"] in ("anchor", "entry")]
        assert kinds[0] == "anchor"


def test_451_ac1_a_chain_split_by_the_signature(fake, boot, game):
    """The penalty and the goal were stored while the old scoresheet was still open and waits there, the signature refuses the
    correction and the goal taken back, the end comes after the takeover."""
    hf = boot()
    lid = signed_game_1(fake, hf, game)
    ob = hf.relay("A").outbox
    fake.room(lid).final, game2 = False, []
    game.b.reset()
    start_period(game)
    game.b.add_penalty("guest", 2, number=17)
    game.b.goal("guest")
    settled(hf)
    pen, goal = game.last("penalty.start")["id"], game.last("goal.mark")["id"]
    for i in (pen, goal):
        fake.host_result(i, "waiting", link_id=lid)
    fake.room(lid).final = True
    game.b.edit_penalty("guest", 0, number=18, set_number=True)
    game.b.goal("guest", -1)
    late = [game.last(t)["id"] for t in ("penalty.correct", "goal.revoke")]
    refused_final(hf, late)
    s = next_sheet(fake, hf, game, lid)
    play_on(hf, game)
    if numbered(fake):                              # the relay kept both for this scoresheet
        wait_for(lambda: {*late} <= {r["id"] for r in s.taken()}, what="the corrections")
        assert s.check()[-2:] == ["penalty.correct", "goal.revoke"]
    else:                                           # a scoresheet without numbers: what came before it is the old game's
        for i in (pen, goal):
            fake.host_result(i, "superseded", link_id=lid)
    n = len(s.taken())
    game.b.clear_penalty("guest", 0)
    wait_for(lambda: len(s.taken()) > n, what="the end of the penalty")
    settled(hf)
    time.sleep(QUIET_S)
    if not numbered(fake):
        return the_chain(fake, s, ob, pen, goal)
    assert s.check()[-1] == "penalty.end" and not game2


def the_chain(fake, s, ob, pen, goal):
    """With new ids: each target once, and after it what names it."""
    rows = [r for r in s.taken() if r["type"] not in p.V1_TYPES]
    ids = {o: next(e["id"] for e in ob.entries() if e.get("copy_of") == o) for o in (pen, goal)}
    assert [r["id"] for r in rows if r["type"] in ("penalty.start", "goal.mark")] == [ids[pen], ids[goal]]
    pos = {r["id"]: k for k, r in enumerate(rows)}
    for t, target in (("penalty.correct", pen), ("penalty.end", pen), ("goal.revoke", goal)):
        good = [r for r in rows if r["type"] == t and r["body"]["target"] == ids[target]]
        assert len(good) == 1 and pos[good[0]["id"]] > pos[ids[target]], t
        # one that was on the way already names the old id: unknown there, it changes nothing
        assert all(r["body"]["target"] in (target, ids[target]) for r in rows if r["type"] == t)


def test_451_ac1_stored_and_then_refused_goes_under_a_new_id(fake, boot, game):
    """The relay stored them just before the scoresheet's "final" reached it, the scoresheet refused them: the same id would be
    acknowledged as a duplicate and never reach the next one."""
    hf = boot()
    lid = signed_game_1(fake, hf, game)
    ob = hf.relay("A").outbox
    fake.room(lid).final = False
    game.b.reset()
    start_period(game)
    game.b.add_penalty("guest", 2, number=17)
    game.b.edit_penalty("guest", 0, number=18, set_number=True)
    game.b.goal("guest")
    settled(hf)
    old = [r["id"] for r in fake.stored(lid)][3:]
    for i in old:
        fake.host_result(i, "rejected", "final", link_id=lid)
    wait_for(lambda: all(ob.entry(i)["state"] == "rejected" for i in old), what="the results")
    fake.room(lid).final = True
    game.b.clear_penalty("guest", 0)
    end = game.last("penalty.clear")["id"]
    refused_final(hf, [end])
    s = next_sheet(fake, hf, game, lid)
    play_on(hf, game)
    wait_for(lambda: len(s.taken()) >= 5, what="game 2 on the next scoresheet")
    settled(hf)
    game.b.goal("guest", -1)
    wait_for(lambda: len(s.taken()) >= 6, what="the goal taken back")
    assert [r["id"] for r in s.taken()] == [copy_id(i, 1) for i in old] + [end, game.last("goal.revoke")["id"]]
    assert s.check() == ["period.start", "penalty.start", "penalty.correct", "goal.mark", "penalty.end", "goal.revoke"]


# ---- #451 AC2 ------------------------------------------------------------------------------------------------------------------
def test_451_ac2_nothing_of_the_signed_game_nor_of_a_practice(fake, boot, game):
    hf = boot()
    lid = signed_game_1(fake, hf, game)
    ob = hf.relay("A").outbox
    game.b.goal("guest")                                             # the signed game, after the signature
    late = game.last("goal.mark")["id"]
    refused_final(hf, [late])
    game.b.reset()
    with game.b.lock:
        game.j.new_game(test="practice")
    start_period(game)
    game.b.goal("home")
    game.b.reset()
    ids = play_game_2(game)
    refused_final(hf, ids)
    s = next_sheet(fake, hf, game, lid)
    wait_for(lambda: len(s.taken()) >= len(ids), what="game 2 on the next scoresheet")
    settled(hf)
    time.sleep(QUIET_S)
    assert [r["id"] for r in s.taken()] == its_ids(fake, hf, ids)
    assert (ob.entry(late)["state"], ob.entry(late)["code"]) == ("refused", "epoch-old")


def test_451_ac2_the_signed_game_still_on_the_board_at_the_takeover(fake, boot, game):
    """Its late entries stay refused, before the takeover and after it, also when the game was resumed in a later epoch; the
    operator sees them."""
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    fake.host_mode("live", lid)
    start_period(game)
    game.b.goal("home")
    save = game.b.export_state()
    settled(hf)
    for r in fake.stored(lid):
        fake.host_result(r["id"], "applied", link_id=lid)
    if numbered(fake):                                              # (no other relay can tell that one)
        game.b.reset()                                              # by accident
        game.b.import_state(save)                                   # game 1 again, in the epoch of the accident
        assert (game.j.game, game.j.epoch) == (1, 2)
    fake.host_mode("final", lid)
    game.b.goal("home")
    before = game.last("goal.mark")["id"]
    refused_final(hf, [before])
    s = next_sheet(fake, hf, game, lid)
    ob = hf.relay("A").outbox
    wait_for(lambda: ob.get("host_mode") == "pregame", what="the takeover")
    game.b.goal("guest")
    after = game.last("goal.mark")["id"]
    time.sleep(QUIET_S)
    assert ob.entry(before)["code"] == "epoch-old" and before not in {r["id"] for r in fake.stored(lid)}
    if numbered(fake):                     # as before: it goes under the signed game's number, the app asks the scorekeeper
        wait_for(s.taken, what="the late goal")
        assert [(r["id"], r["body"]["game"]) for r in s.taken()] == [(after, 1)]
    else:
        assert s.taken() == [] and ob.entry(after)["code"] == "epoch-old"
    assert hf.relay("A").status()["lost"] == (1 if numbered(fake) else 2)


@pytest.fixture
def only_number(fake):
    if not numbered(fake):
        pytest.skip("only the number tells these games apart")


def test_451_ac2_the_number_goes_back_around_the_signature(only_number, fake, boot, game):
    """"Neues Spiel" by accident in game 2, and "Spiel fortsetzen" before the takeover: game 2 whole, from both epochs."""
    hf = boot()
    lid = signed_game_1(fake, hf, game)
    ids = play_game_2(game)
    save = game.b.export_state()
    two = game.j.game
    game.b.reset()
    start_period(game)
    game.b.goal("home")                                             # of the accident
    wrong = [game.last(t)["id"] for t in ("period.start", "goal.mark")]
    game.b.import_state(save)
    assert game.j.game == two and game.j.epoch != two
    game.b.start_clock()
    ids.append(game.last("period.start")["id"])                     # (the running period begins again in the new epoch)
    refused_final(hf, ids + wrong)
    s = next_sheet(fake, hf, game, lid)
    wait_for(lambda: len(s.taken()) >= len(ids), what="game 2 on the next scoresheet")
    settled(hf)
    time.sleep(QUIET_S)
    assert [r["id"] for r in s.taken()] == its_ids(fake, hf, ids)
    assert not {r["id"] for r in fake.stored(lid)} & set(wrong)


def test_451_ac2_the_number_goes_back_after_the_takeover(only_number, fake, boot, game):
    """The accident is on the board when the next scoresheet comes: for the clock game 2 may have had no scoresheet, so it waits and is
    counted. Resumed and in play it goes there whole, and what comes after it goes behind it."""
    hf = boot()
    lid = signed_game_1(fake, hf, game)
    ids = play_game_2(game)
    save = game.b.export_state()
    game.b.reset()
    refused_final(hf, ids)
    number = json.loads(json.dumps(save))["game_no"]
    s = Sheet(fake, lid, number)
    fake.host_mode("pregame", lid)
    ob = hf.relay("A").outbox
    wait_for(lambda: ob.get("host_mode") == "pregame", what="the takeover")
    time.sleep(QUIET_S)
    assert s.taken() == [] and hf.relay("A").status()["lost"] > 0
    hf = boot()                                                     # and a restart in between
    game.b.import_state(save)
    hf.relay("A").resumed()
    game.b.start_clock()
    again = game.last("period.start")["id"]                         # written after the takeover: its own id
    wait_for(lambda: len(s.taken()) >= len(ids) + 1, what="game 2 on the next scoresheet")
    settled(hf)
    time.sleep(QUIET_S)
    assert [r["id"] for r in s.taken()] == [*its_ids(fake, hf, ids), again] and hf.relay("A").status()["lost"] == 0
    s.check()


# ---- #451 AC3 ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["restart", "offline", "restart-offline"])
def test_451_ac3_a_restart_or_a_lost_link_between_the_signature_and_the_takeover(fake, boot, game, how):
    hf = boot()
    lid = signed_game_1(fake, hf, game)
    ids = play_game_2(game)
    refused_final(hf, ids)
    if how == "offline":
        fake.offline(lid)
    else:
        boot.end()
        if how == "restart":
            hf = boot()
            online(hf, "A")
    s = next_sheet(fake, hf, game, lid)
    if how == "offline":
        fake.offline(lid, False)
    elif how == "restart-offline":
        hf = boot()
    wait_for(lambda: len(s.taken()) >= len(ids), what="game 2 on the next scoresheet")
    settled(hf)
    time.sleep(QUIET_S)
    assert [r["id"] for r in s.taken()] == its_ids(fake, hf, ids)


def test_451_ac3_the_link_drops_again_and_again_while_they_go_out(fake, boot, game):
    """The relay stores an entry and its answer is lost with the link, a restart in between: nothing twice, nothing missing,
    also with the new ids."""
    hf = boot()
    lid = signed_game_1(fake, hf, game)
    room = fake.room(lid)
    room.final = False
    game.b.reset()
    start_period(game)
    game.b.add_penalty("guest", 2, number=17)
    settled(hf)
    stored = [r["id"] for r in fake.stored(lid)][3:]
    for i in stored:
        fake.host_result(i, "rejected", "final", link_id=lid)
    wait_for(lambda: hf.relay("A").outbox.entry(stored[-1])["state"] == "rejected", what="the results")
    room.final = True
    game.b.edit_penalty("guest", 0, number=18, set_number=True)
    for _ in range(3):
        game.b.goal("home")
    end_period(game)
    start_period(game)
    ids = [e["id"] for e in hf.relay("A").outbox.entries()][5:]
    refused_final(hf, ids)
    room.mute_acks = True
    s = next_sheet(fake, hf, game, lid)
    for k in range(4):
        n = len(s.taken())
        wait_for(lambda: len(s.taken()) > n or len(s.taken()) == 8, what="one more stored")
        if k == 1:
            hf = boot()
        else:
            fake.drop_pi(lid)
    room.mute_acks = False
    fake.drop_pi(lid)
    wait_for(lambda: len(s.taken()) >= 8, what="game 2 on the next scoresheet")
    settled(hf)
    time.sleep(QUIET_S)
    want = [copy_id(i, 1) for i in stored] + its_ids(fake, hf, ids)
    assert [r["id"] for r in s.taken()] == want
    s.check()


def test_451_ac3_a_power_cut_at_every_write_of_the_takeover(tmp_path):
    """The outbox alone: the card as it was before and after each write from the signature to the last answer. Started from any of
    them, the next scoresheet gets the same entries with the same ids."""
    def run(path, cut=None):
        saves = []
        ob = Outbox(path)
        orig = ob._save
        ob._save = lambda: (orig(), saves.append(path.read_bytes()))[0]
        return ob, saves
    rows = [("period.start", {"period": 1, "gs": 0}), ("goal.mark", {"period": 1, "gs": 5, "team": "home", "ends": None}),
            ("penalty.start", {"period": 1, "gs": 6, "team": "home", "kind": "2", "number": 4, "queued": False})]
    frames = [{"id": new_entry_id(), "type": t, "body": b, "number": 2} for t, b in rows]
    frames.append({"id": new_entry_id(), "type": "penalty.correct", "number": 2,
                   "body": {"target": frames[2]["id"], "gs": 7, "number": 5}})
    board = (2, frames, 2)
    path = tmp_path / "o.json"
    ob, saves = run(path)
    ob.set_game_journal(1, 1)
    ob.on_welcome(0, 0, 2, True)
    ob.on_host_mode("live", pi_game=(1, [], 1))
    ob.append(new_entry_id(), "period.start", {"period": 1, "gs": 0}, journal=(1, 1))
    ob.on_ack(ob.entries()[0]["id"], 1, 1, 5)
    for k, f in enumerate(frames):
        ob.append(f["id"], f["type"], f["body"], journal=(2, k + 1))
        if f["type"] == "penalty.start":
            ob.on_ack(f["id"], 1, 2, 5)
            ob.on_result(f["id"], "rejected", "final")
        if k == 2:
            ob.on_host_mode("final", pi_game=board)
    for e in ob.queued():
        ob.on_nack(e["id"], "final")
    del saves[:-1]
    last = {}

    def deliver(box, got, place):
        """The relay from its state on: what it stored stays stored."""
        box.on_welcome(*place, 2, True)
        box.on_host_mode("pregame", pi_game=board)
        for e in box.queued():
            if e["id"] not in got:
                got[e["id"]] = (e["epoch"], e["seq"], e["body"])
            box.on_ack(e["id"], *got[e["id"]][:2], 9)
        return got
    whole = deliver(ob, last, (1, 2))
    assert len(whole) == 4
    (tmp_path / "c").mkdir()
    for k, card in enumerate(saves):
        acked = sum(e.get("g") == 1 for e in json.loads(card)["entries"])
        for already in range(acked, 5):                             # ... and that many entries the relay had stored by then
            p2 = tmp_path / "c" / f"{k}-{already}.json"
            p2.write_bytes(card)
            got = dict(list(whole.items())[:already])
            place = (2, already) if already else (1, 2)
            deliver(Outbox(p2), got, place)
            order = sorted(got, key=lambda i: got[i][:2])           # (an epoch later when the relay is ahead of the card)
            assert {i: got[i][2] for i in order} == {i: e[2] for i, e in whole.items()} and order == list(whole), (k, already)
    pen, cor = list(whole.values())[2:]
    assert cor[2]["target"] == list(whole)[2] != frames[2]["id"]


# ---- #451 AC4 ------------------------------------------------------------------------------------------------------------------
def test_451_ac4_a_relay_without_the_number_gets_what_a_game_begun_after_the_takeover_sends(boot, fake, game, tmp_path):
    """Why the repair is safe there: the next scoresheet cannot tell it from the same game played after it took the link over. The
    frames are the same but for the ids (the periods are 1.9.7's copies) and the epoch's number ("Neues Spiel" may beat the takeover)."""
    if numbered(fake):
        pytest.skip("AC4 is about the relay without the number")
    hf = boot()
    lid = signed_game_1(fake, hf, game)
    refused_final(hf, play_game_2(game))
    s = next_sheet(fake, hf, game, lid)
    wait_for(lambda: len(s.taken()) == 12, what="game 2 on the next scoresheet")
    settled(hf)
    early = s.taken()
    s = None
    hf.relay("A").unpair(3.0)
    game.b.reset()
    lid = signed_game_1(fake, hf, game)
    s = next_sheet(fake, hf, game, lid)
    play_game_2(game)
    wait_for(lambda: len(s.taken()) == 12, what="game 2, begun after the takeover")

    def bare(rows):
        at = {r["id"]: k for k, r in enumerate(rows)}
        return [(r["type"], r["epoch"] - rows[0]["epoch"], r["seq"], {k: at[v] if k == "target" or (k == "ends" and v) else v for k, v in r["body"].items()
                                                   if k not in ("gs", "wallClock")}) for r in rows]
    assert bare(early) == bare(s.taken())


# ---- #451 AC5 ------------------------------------------------------------------------------------------------------------------
def test_451_ac5_three_fields_each_keeps_its_own(fake, boot, game):
    """A's scoresheet is signed and the next one comes, B's is signed and stays so, C's plays on."""
    hf = boot()
    links = pair_fields(fake, hf, "ABC")
    online(hf, *"ABC")
    for lid in links.values():
        fake.host_mode("live", lid)
    start_period(game)
    end_period(game)
    for f in "ABC":
        settled(hf, f)
    fake.host_mode("final", links["A"])
    fake.host_mode("final", links["B"])
    game.b.reset()
    start_period(game)
    end_period(game)
    ids = [e["id"] for e in game.j.entries() if e["type"] in p.V1_TYPES]
    mine = {f: [field_entry_id(f, i) for i in ids] for f in "ABC"}
    refused_final(hf, mine["A"], "A")
    refused_final(hf, mine["B"], "B")
    settled(hf, "C")
    s = next_sheet(fake, hf, game, links["A"])
    wait_for(lambda: len(s.taken()) >= 2, what="game 2 on A's next scoresheet")
    time.sleep(QUIET_S)
    assert [r["id"] for r in s.taken()] == its_ids(fake, hf, mine["A"])
    assert len(fake.stored(links["B"])) == 2 and all(hf.relay("B").outbox.entry(i)["code"] == "final" for i in mine["B"])
    assert [r["id"] for r in fake.stored(links["C"])][2:] == mine["C"]


# ---- #452 ------------------------------------------------------------------------------------------------------------------------
def spare(fake, hf, tmp_path, link_mode, final=False):
    """A link that came with a restored backup: the record alone, no outbox of it."""
    lid, _ = fake.create_link()
    room = fake.room(lid)
    import hashlib
    token = "T" * 43
    room.pi_hash = hashlib.sha256(token.encode()).hexdigest()
    fake._call(fake._mode(room, link_mode))
    Config(tmp_path / "data").set("ho_relay", {"link_id": lid, "token": token, "base": fake.base, "gen": "a1",
                                               "paired_at": "2026-12-20T10:00:00+00:00"})
    return lid


@pytest.mark.parametrize("begun", ["after the takeover", "after the signature"])
@pytest.mark.parametrize("connects", ["late in game 1", "after the signature"])
def test_452_ac1_a_spare_clock_that_connects_late_sends_game_2(fake, boot, game, tmp_path, connects, begun):
    hf = None
    if connects == "after the signature":
        lid = spare(fake, hf, tmp_path, "final")
    else:
        lid = spare(fake, hf, tmp_path, "live")
    hf = boot()
    online(hf, "A")
    ob = hf.relay("A").outbox
    if connects == "late in game 1":
        wait_for(lambda: ob.get("host_mode") == "live", what="the first mode")
        fake.host_mode("final", lid)
    wait_for(lambda: ob.get("host_mode") == "final", what="the signature")
    n = 2
    if begun == "after the signature":
        start_period(game)
        game.b.goal("home")
        refused_final(hf, [game.last(t)["id"] for t in ("period.start", "goal.mark")])
        s = next_sheet(fake, hf, game, lid)
        play_on(hf, game)
    else:
        s = next_sheet(fake, hf, game, lid)
        wait_for(lambda: ob.get("host_mode") == "pregame", what="the takeover")
        start_period(game)
        game.b.goal("home")
    wait_for(lambda: len(s.taken()) >= n, what="game 2 on the next scoresheet")
    end_period(game)
    wait_for(lambda: len(s.taken()) >= n + 1, what="its period end")
    assert s.check() == ["period.start", "goal.mark", "period.end"]
    assert hf.relay("A").status()["lost"] == 0


def test_452_ac1_a_code_typed_late_on_a_clock_without_a_game(fake, boot, game):
    """The same with a pairing: the signed scoresheet got nothing from this clock, the board was never used."""
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    fake.host_mode("live", lid)
    fake.host_mode("final", lid)
    ob = hf.relay("A").outbox
    wait_for(lambda: ob.get("host_mode") == "final", what="the signature")
    s = next_sheet(fake, hf, game, lid)
    wait_for(lambda: ob.get("host_mode") == "pregame", what="the takeover")
    start_period(game)
    game.b.goal("home")
    wait_for(lambda: len(s.taken()) >= 2, what="game 2 on the next scoresheet")
    assert s.check() == ["period.start", "goal.mark"]


def test_452_ac1_game_2_begun_on_the_spare_clock_before_the_signature(only_number, fake, boot, game, tmp_path):
    """The open scoresheet of game 1 holds game 2's start for the next one ("waiting"). The signed scoresheet acknowledged nothing of
    this clock and game 2 began before its Final: no proof that game 2 is not its game. Its start goes on by the host (its number), the
    goals stay here and are shown, also the one after the takeover."""
    lid = spare(fake, None, tmp_path, "live")
    hf = boot()
    online(hf, "A")
    start_period(game)
    settled(hf)
    first = game.last("period.start")["id"]
    fake.host_result(first, "waiting", link_id=lid)
    fake.host_mode("final", lid)
    game.b.goal("home")
    refused_final(hf, [game.last("goal.mark")["id"]])
    s = next_sheet(fake, hf, game, lid)
    wait_for(lambda: hf.relay("A").outbox.get("game") == 1, what="the takeover")
    game.b.goal("guest")
    wait_for(lambda: hf.relay("A").status()["lost"] == 2, what="both goals shown")
    time.sleep(QUIET_S)
    assert [r["type"] for r in fake.stored(lid)] == ["period.start"]


def test_452_ac1_a_game_played_before_the_link_is_not_the_next_ones(fake, boot, game, tmp_path):
    """Game 1 was on this clock without a link, the backup came at its end: nothing of it goes to the next scoresheet."""
    start_period(game)
    end_period(game)
    lid = spare(fake, None, tmp_path, "live")
    hf = boot()
    online(hf, "A")
    fake.host_mode("final", lid)
    ob = hf.relay("A").outbox
    wait_for(lambda: ob.get("host_mode") == "final", what="the signature")
    s = next_sheet(fake, hf, game, lid)
    wait_for(lambda: ob.get("host_mode") == "pregame", what="the takeover")
    time.sleep(QUIET_S)
    assert s.taken() == []
    game.b.reset()
    start_period(game)
    wait_for(lambda: len(fake.stored(lid)) == 1, what="game 2")


def lost_rig(tmp_path, game):
    cfg = Config(tmp_path / "data")
    cfg.set("ho_relay", {"link_id": "A" * 22, "token": "A" * 43, "base": "http://127.0.0.1:9", "gen": "a1"})
    hf = HoFields(cfg, tmp_path / "data", board=game.b, wallclock=None, clock_running=lambda: False,
                  relay_kw={"base": "http://127.0.0.1:9"})
    hf.attach_journal(game.j)
    return hf


@pytest.mark.parametrize("code,lost", [("invalid", 1), ("id-conflict", 1), ("a-new-code", 1), ("full", 1), ("final", 0), ("type", 0)])
def test_452_ac2_the_status_counts_what_is_refused_for_good(tmp_path, game, code, lost):
    """Not what may still go: ``final`` waits for the next scoresheet, ``type`` for a relay that takes it. Only the game on the board."""
    hf = lost_rig(tmp_path, game)
    r: HoRelay = hf.relay("A")
    r.outbox.on_welcome(0, 0, 2, True)
    start_period(game)
    r.outbox.on_nack(game.last("period.start")["id"], code)
    assert r.status()["lost"] == lost and hf.status()["fields"][0]["lost"] == lost
    game.b.reset()
    assert r.status()["lost"] == 0


def test_452_ac2_the_chip_names_them():
    """horelay.js and fields-math.js in node: tests/relay_lost_452_check.mjs."""
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if node is None:
        pytest.skip("no node on this machine")
    r = subprocess.run([node, str(Path(__file__).with_name("relay_lost_452_check.mjs"))], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_452_ac2_the_mark_is_never_cut():
    """The chip in a headless browser at three sizes, two languages, 1 and 3 digits, one field and three:
    tests/relay_notice_452_check.mjs (needs playwright: NODE_PATH)."""
    import os
    import shutil
    import subprocess
    import sys
    from pathlib import Path
    node = shutil.which("node")
    nm = os.environ.get("NODE_PATH", "")
    if node is None or not (Path(nm) / "playwright").exists():
        pytest.skip("no node with playwright on this machine (NODE_PATH)")
    r = subprocess.run([node, str(Path(__file__).with_name("relay_notice_452_check.mjs"))], capture_output=True, text=True, timeout=600,
                       env={**os.environ, "PYTHON": sys.executable})
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]


# ---- the outbox alone -------------------------------------------------------------------------------------------------------------
def unit(number=True):
    ob = Outbox(None)
    ob.set_game_journal(1, 1)
    ob.on_welcome(0, 0, 2, number)
    ob.on_host_mode("live", pi_game=(1, [], 1))
    one = ob.append(new_entry_id(), "period.start", {"period": 1, "gs": 0}, journal=(1, 1))
    ob.on_ack(one["id"], 1, 1, 5)
    return ob


def test_451_a_scoresheet_that_took_an_entry_of_the_game_keeps_the_game():
    """The old scoresheet took game 2's penalty: game 2 may be its game, so nothing of it goes to the next one; what it refused is shown."""
    ob = unit()
    pen = ob.append(new_entry_id(), "penalty.start", {"period": 1, "gs": 6, "team": "home", "kind": "2", "number": 4, "queued": False},
                    journal=(2, 1))
    ob.on_ack(pen["id"], 1, 2, 5)
    ob.on_result(pen["id"], "applied")
    ob.on_host_mode("final")
    cor = ob.append(new_entry_id(), "penalty.correct", {"target": pen["id"], "gs": 7, "number": 5}, journal=(2, 2))
    goal = ob.append(new_entry_id(), "goal.mark", {"period": 1, "gs": 8, "team": "home", "ends": None}, journal=(2, 3))
    for e in (cor, goal):
        ob.on_nack(e["id"], "final")
    ob.on_host_mode("pregame", pi_game=(2, [], 2))
    assert ob.queued() == [] and ob.entry(cor["id"])["code"] == ob.entry(goal["id"])["code"] == "epoch-old"
    assert ob.lost(2) == 1                                          # the goal; the correction of a penalty the old scoresheet has, not


def test_451_a_resent_id_the_relay_had_stored_all_the_same():
    """The ack was lost and the signature came: the relay answers the resend at the old place, the others close up behind it. When the
    next scoresheet then refuses that old place, it goes under a new id, once."""
    ob = unit()
    goals = [ob.append(new_entry_id(), "goal.mark", {"period": 1, "gs": k, "team": "home", "ends": None}, journal=(2, k)) for k in (1, 2, 3)]
    ob.on_host_mode("final")
    ob.on_nack(goals[2]["id"], "final")
    ob.on_host_mode("pregame", pi_game=(2, [], 2))
    assert [(e["id"], e["epoch"], e["seq"]) for e in ob.queued()] == [(g["id"], 2, k + 1) for k, g in enumerate(goals)]
    ob.on_ack(goals[0]["id"], 1, 2, 5)                              # dup, at its old place
    assert [(e["id"], e["epoch"], e["seq"]) for e in ob.queued()] == [(g["id"], 2, k + 1) for k, g in enumerate(goals[1:])]
    for _ in range(2):
        ob.on_result(goals[0]["id"], "superseded")
    assert [(e["id"], e["seq"]) for e in ob.queued()] == [(goals[1]["id"], 1), (goals[2]["id"], 2), (copy_id(goals[0]["id"], 1), 3)]
    new = ob.queued()[-1]
    ob.on_ack(new["id"], 2, 3, 5)
    ob.on_result(new["id"], "superseded")                           # the scorekeeper said it does not belong: not again
    assert len(ob.queued()) == 2


def test_451_entries_held_on_a_v1_link_go_with_the_game():
    ob = unit()
    ob.on_welcome(1, 1, 1, True)
    goal = ob.append(new_entry_id(), "goal.mark", {"period": 1, "gs": 8, "team": "home", "ends": None}, journal=(2, 1))
    assert goal["state"] == "held"
    ob.on_host_mode("final")
    ob.on_host_mode("pregame", pi_game=(2, [], 2))
    assert ob.entry(goal["id"])["state"] == "held" and ob.queued() == []
    ob.on_welcome(1, 1, 2, True)
    assert [(e["id"], e["epoch"], e["seq"]) for e in ob.queued()] == [(goal["id"], 2, 1)]


def test_451_a_full_outbox_still_sends_what_was_refused(monkeypatch):
    from stadionuhr.horelay import outbox as mod
    ob = unit()
    ob.on_host_mode("final")
    goal = ob.append(new_entry_id(), "goal.mark", {"period": 1, "gs": 8, "team": "home", "ends": None}, journal=(2, 1))
    ob.on_nack(goal["id"], "final")
    monkeypatch.setattr(mod, "MAX_ENTRIES", 2)
    ob.on_host_mode("pregame", pi_game=(2, [], 2))
    assert [e["id"] for e in ob.queued()] == [goal["id"]]


def test_451_the_second_next_sheet_gets_only_its_own():
    """Two scoresheets on: what the first one refused went to the second and not to the third."""
    ob = unit()
    for n in (2, 3):
        ob.on_host_mode("final")
        goal = ob.append(new_entry_id(), "goal.mark", {"period": 1, "gs": 8, "team": "home", "ends": None}, journal=(n, 1))
        ob.on_nack(goal["id"], "final")
        ob.on_host_mode("pregame", pi_game=(n, [], n))
        assert [e["id"] for e in ob.queued()] == [goal["id"]]
        ob.on_ack(goal["id"], n, 1, 5)
        ob.on_result(goal["id"], "applied")
        ob.on_host_mode("live")
    assert SimpleNamespace(**{k: ob.get(k) for k in ("game", "epoch")}) == SimpleNamespace(game=2, epoch=3)


def test_451_the_fake_relay_refuses_as_the_room_does(fake):
    """What the rule above rests on (worker/src/tk/room.ts ``entry`` at hockey-online 3f0ac62ab): a ``final`` stores nothing; a
    stored id is a duplicate at its old place, in any epoch; an old place is refused."""
    lid, _ = fake.create_link()
    room, out = fake.room(lid), []

    class Pi:
        async def send(self, text):
            out.append(json.loads(text))
    room.pi_socket = Pi()

    def put(id_, epoch, seq, gs=0, **extra):
        out.clear()
        fake._call(fake._message(room, room.pi_socket, json.dumps({"t": "entry", "id": id_, "epoch": epoch, "seq": seq, "type": "period.start",
                                                                  "body": {"period": 1, "gs": gs}, **extra})))
        return {k: v for k, v in out[-1].items() if k in ("t", "code", "epoch", "seq", "dup", "from")}
    a, b = new_entry_id(), new_entry_id()
    assert put(a, 1, 1)["t"] == "ack"
    room.final = True
    assert put(b, 1, 2) == {"t": "nack", "code": "final", "seq": 2} and len(room.entries) == 1
    assert put(a, 1, 1) == {"t": "ack", "epoch": 1, "seq": 1, "dup": True}
    assert put(a, 2, 1)["code"] == "final"                           # at a new place the signature comes first
    room.final = False
    room.tokens = 5.0
    assert put(a, 2, 1) == {"t": "ack", "epoch": 1, "seq": 1, "dup": True}
    assert put(b, 2, 2) == {"t": "resend", "epoch": 2, "from": 1}
    room.tokens = 5.0
    assert put(b, 2, 1, atServerMs=5)["code"] == "invalid"
    assert put(b, 2, 1)["t"] == "ack"
    assert put(new_entry_id(), 1, 2)["code"] == "epoch-stale"
    room.tokens = 5.0
    assert put(new_entry_id(), 2, 1)["code"] == "seq-conflict"
    assert put(a, 2, 2, gs=7)["code"] == "id-conflict"
    room.pi_socket = None


@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_451_a_correction_of_what_the_signed_game_refused_is_not_sent(number):
    """A penalty entered after the signature of its own game stays here. The game resumed later, its end does not go out alone."""
    ob = unit(number)
    ob.on_host_mode("final")
    pen = ob.append(new_entry_id(), "penalty.start", {"period": 1, "gs": 6, "team": "home", "kind": "2", "number": 4, "queued": False},
                    journal=(1, 2))
    ob.on_nack(pen["id"], "final")
    ob.on_host_mode("pregame", pi_game=(1, [], 1))
    end = ob.append(new_entry_id(), "penalty.end", {"target": pen["id"], "gs": 9}, journal=(3, 1), number=1)
    assert end["state"] == ("refused" if number else "queued")                  # (as 1.9.7: the app refuses it)


@pytest.mark.parametrize("late", [False, True], ids=["before the takeover", "after it"])
def test_451_a_period_the_old_sheet_refused_goes_again_also_from_an_earlier_epoch(late):
    """Game 2's start was stored before the signature and then refused, game 2 goes on in a later journal epoch after an accident."""
    ob = unit()
    start = ob.append(new_entry_id(), "period.start", {"period": 1, "gs": 0}, journal=(2, 1))
    ob.on_ack(start["id"], 1, 2, 5)
    ob.on_host_mode("final")
    if not late:
        ob.on_result(start["id"], "rejected", "final")
    goal = ob.append(new_entry_id(), "goal.mark", {"period": 1, "gs": 8, "team": "home", "ends": None}, journal=(4, 1), number=2)
    ob.on_nack(goal["id"], "final")
    ob.on_host_mode("pregame", pi_game=(4, [], 2))
    if late:
        ob.on_result(start["id"], "superseded")
    assert sorted(e["id"] for e in ob.queued()) == sorted([copy_id(start["id"], 1), goal["id"]])


def test_451_the_game_that_comes_back_goes_first_and_without_a_gap():
    """Game 3 was on the board at the takeover by accident: game 2 waits, counted. In play again it goes with its number, in its order,
    and its next entry after it."""
    ob = unit()
    ob.on_host_mode("final")
    two = [ob.append(new_entry_id(), "goal.mark", {"period": 1, "gs": k, "team": "home", "ends": None}, journal=(2, k)) for k in (1, 2)]
    for e in two:
        ob.on_nack(e["id"], "final")
    ob.on_host_mode("pregame", pi_game=(3, [], 3))
    assert ob.queued() == [] and ob.lost(2) == ob.lost(3) == 2
    ob.plays_on((4, [], 2))
    assert [e["id"] for e in ob.queued()] == [e["id"] for e in two] and ob.lost(2) == ob.lost(3) == 0
    three = ob.append(new_entry_id(), "goal.mark", {"period": 1, "gs": 3, "team": "home", "ends": None}, journal=(4, 1), number=2)
    assert [(e["id"], e["seq"]) for e in ob.queued()] == [(e["id"], k + 1) for k, e in enumerate([*two, three])]
