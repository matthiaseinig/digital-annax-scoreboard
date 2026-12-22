"""#419: every entry and every clock anchor names the game it belongs to (``game``: the journal's epoch), once the relay's
welcome said ``"game": true`` (hockey-online #2014, protocol 4.2b), so the scoresheet no longer guesses that "Neues Spiel"
was pressed. The relay refuses unknown keys: one that did not say so gets the frames of 1.9.7, byte for byte.

The relay is the strict local fake (ho_relay_fakes.py): with ``takes_game`` it takes the number, without it every frame that
carries one is refused. What is true comes from the journal itself, never from the outbox."""
import hashlib
import json
import threading
import time
from types import SimpleNamespace

import ho_frames
import pytest
from ho_relay_fakes import FakeRelay, wait_for
from test_horelay_fields import FAST, Game, pair_fields
from test_horelay_relay import run_session, welcome_msg
from test_horelay_restart_anchor import mid_period, synced
from test_multi_field_wiring import Site

from stadionuhr.config import Config
from stadionuhr.horelay import protocol as p
from stadionuhr.horelay.clockfeed import read_clock
from stadionuhr.horelay.fields import HoFields
from stadionuhr.horelay.outbox import copy_id
from stadionuhr.horelay.service import field_entry_id
from stadionuhr.horelay.ulid import new_entry_id

QUIET_S = 0.4                          # many samples (20 ms): a frame that is due has gone out by now


@pytest.fixture
def fake():
    relay = FakeRelay()
    relay.v2 = relay.takes_game = True
    yield relay
    assert all(not r.violations for r in relay.rooms.values())
    relay.close()


@pytest.fixture
def game(tmp_path):
    return Game(tmp_path)


@pytest.fixture
def boot(tmp_path, fake, game):
    """The relay side of the clock on the data folder; called again: a restart (the last one ends first)."""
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
    yield start
    end()


def sent(fake, link, t):
    return [m for m in (json.loads(f) for f in fake.room(link).pi_frames) if m["t"] == t]


def anchors(fake, link):
    return [m["anchor"] for m in sent(fake, link, "anchor")]


def refusals(fake, link):
    return [m for m in fake.room(link).pi_sent if m["t"] == "nack" and m["code"] == "invalid"
            or m["t"] == "error" and m["code"] in ("invalid", "bad-frame")]


def truth(epoch_of: dict, field: str = "A") -> dict:
    """Entry id on the wire -> the epoch the journal wrote it with: the field's own id, and the ids of its copies."""
    own = {field_entry_id(field, i): e for i, e in epoch_of.items()}
    return own | {copy_id(i, g): e for i, e in own.items() for g in range(1, 6)}


@pytest.fixture
def written(game):
    """{journal id: epoch} of everything written from here on."""
    out = {}
    game.j.listeners.append(lambda e: out.update({e["id"]: e["epoch"]}))
    return out


def start_period(g):
    if g.b.pregame_active:
        g.b.begin_game()
    if g.b.phase == "intermission":
        g.b.next_period()
    g.b.start_clock()


def end_period(g):
    if g.b.clock.running:
        g.b.stop_clock()
    g.b.end_period()


def online(hf, *fields):
    for f in fields:
        wait_for(lambda: hf.relay(f).status()["state"] == "online", what=f"{f} online")
        wait_for(lambda: hf.relay(f).status()["clock_sync"] == "ok", what=f"{f} clock sync")


def stored(fake, link, n):
    wait_for(lambda: len(fake.stored(link)) >= n, what=f"{n} entries stored")
    rows = fake.stored(link)
    assert len(rows) == n
    return rows


def numbers(rows):
    return [r["body"].get("game") for r in rows]


# ---- AC1: every entry carries the number of the game it was written in ----------------------------------------------------
def test_419_ac1_every_entry_type_carries_the_number(fake, boot, game, written):
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    b = game.b
    b.reset()                                                         # the second game of the day
    start_period(game)
    b.add_penalty("guest", 2, number=17)
    b.edit_penalty("guest", 0, number=18, set_number=True)
    b.clear_penalty("guest", 0)
    b.goal("home")
    b.goal("home", -1)
    b.call_timeout("home")
    with b.lock:
        game.j.append(b, "goalie.change", {"team": "guest", "action": "empty", "number": None})
    end_period(game)
    rows = stored(fake, lid, 9)
    assert {r["type"] for r in rows} == set(p.ENTRY_TYPES)
    assert numbers(rows) == [game.j.epoch] * 9 == [2] * 9
    assert all(list(r["body"])[-1] == "game" for r in rows) and not refusals(fake, lid)


def test_419_ac1_a_backlog_over_two_games_carries_the_number_of_each(fake, boot, game, written):
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    start_period(game)
    stored(fake, lid, 1)
    fake.offline(lid)
    game.b.goal("home")
    end_period(game)
    for _ in range(2):                                                # two games nobody saw
        game.b.reset()
        start_period(game)
        game.b.goal("guest")
        end_period(game)
    fake.offline(lid, False)
    rows = stored(fake, lid, 9)
    assert numbers(rows) == [truth(written)[r["id"]] for r in rows]   # in whatever order the relay's rate let them in
    assert sorted(numbers(rows)) == [1, 1, 1, 2, 2, 2, 3, 3, 3] and not refusals(fake, lid)


def test_419_ac1_an_entry_dropped_for_the_rate_keeps_its_number_in_the_higher_epoch(fake, boot, game, written):
    """The app decides by the number alone: the relay drops a goal for the rate, "Neues Spiel", the new game's start gets in
    first, the goal is sent again in an epoch above it. It is still the old game's goal."""
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    room = fake.room(lid)
    start_period(game)
    stored(fake, lid, 1)
    with game.b.lock:
        game.b.goal("home")
        goal = game.last("goal.mark")["id"]
        room.rate_ids.add(goal)
    wait_for(lambda: {"t": "error", "code": "rate", "id": goal} in room.pi_sent, what="the goal dropped for the rate")
    game.b.stop_clock()
    game.b.reset()
    start_period(game)
    stored(fake, lid, 2)
    room.rate_ids.clear()
    rows = stored(fake, lid, 3)
    assert [(r["type"], r["epoch"], r["body"]["game"]) for r in rows] == [
        ("period.start", 1, 1), ("period.start", 2, 2), ("goal.mark", 3, 1)]
    frames = [m for m in sent(fake, lid, "entry") if m["id"] == goal]
    assert {m["epoch"] for m in frames} >= {1, 3} and {m["body"]["game"] for m in frames} == {1}


def test_419_ac1_the_copies_for_the_next_scoresheet_carry_the_number_of_their_game(fake, boot, game, written):
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    fake.host_mode("live", lid)
    start_period(game)
    end_period(game)
    stored(fake, lid, 2)
    game.b.reset()
    start_period(game)
    stored(fake, lid, 3)
    fake.host_mode("final", lid)
    fake.host_mode("pregame", lid)                                    # the next scoresheet takes the kept link over
    rows = stored(fake, lid, 4)
    copy = hf.relay("A").outbox.entry(rows[3]["id"])
    assert copy["copy_of"] == rows[2]["id"] and rows[3]["body"] == rows[2]["body"]
    assert numbers(rows) == [1, 1, 2, 2] == [truth(written)[r["id"]] for r in rows]


def test_419_ac1_an_entry_stored_without_the_number_is_the_same_entry_with_it(fake, boot, game):
    """The ack was lost, the relay learned the number meanwhile: sent again with it, acknowledged as a duplicate."""
    fake.takes_game = False
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    room = fake.room(lid)
    room.mute_acks = True
    start_period(game)
    stored(fake, lid, 1)
    room.mute_acks, fake.takes_game = False, True
    fake.drop_pi(lid)
    wait_for(lambda: hf.relay("A").status()["pending"] == 0, what="the duplicate ack")
    again = [m["body"] for m in sent(fake, lid, "entry")]
    assert "game" not in again[0] and again[-1] == {**again[0], "game": 1}
    assert len(fake.stored(lid)) == 1 and hf.relay("A").outbox.entries()[0]["state"] == "stored"


@pytest.mark.parametrize("number", [0, -1, 2 ** 31 + 1, None, True, "7", 1.0])
def test_419_ac1_a_number_the_relay_would_refuse_is_left_out(number):
    """An entry without a journal entry behind it (no epoch is known), or an epoch out of the field's range: the frame goes out
    without the number, never with a wrong or a guessed one."""
    body = {"period": 1, "gs": 0}
    bare = p.entry_frame("suj_" + "0" * 26, 1, 1, "period.start", body)
    assert p.entry_frame("suj_" + "0" * 26, 1, 1, "period.start", body, number) == bare
    assert p.anchor_frame(1, False, 0, 5, None, number) == p.anchor_frame(1, False, 0, 5, None)
    for good in (1, 2 ** 31):
        assert json.loads(p.entry_frame("suj_" + "0" * 26, 1, 1, "period.start", body, good))["body"]["game"] == good
    assert body == {"period": 1, "gs": 0}                              # the outbox's body is never changed


# ---- AC2: every anchor carries the number, read with the clock ------------------------------------------------------------
class OneHold:
    """The board's lock; the moment a holder lets go of it for the first time, "Neues Spiel" is pressed."""

    def __init__(self, press):
        self.real, self.press, self.depth = threading.RLock(), press, 0

    def __enter__(self):
        self.real.acquire()
        self.depth += 1

    def __exit__(self, *_exc):
        self.depth -= 1
        if self.depth == 0 and self.press is not None:
            press, self.press = self.press, None
            press()
        self.real.release()

    def acquire(self, *_a, **_k):
        self.__enter__()
        return True

    def release(self):
        self.__exit__()


def test_419_ac2_the_clock_and_the_number_are_read_under_one_hold(game):
    game.b.begin_game()
    game.b.clock.set_elapsed(754)
    game.b.lock = OneHold(game.b.reset)
    s = read_clock(game.b, journal=game.j)
    assert (s.game, s.gs_ms) == (1, 754_000)                           # not the old clock with the new number
    s = read_clock(game.b, journal=game.j)
    assert (s.game, s.gs_ms) == (2, 0)


def _unstarted(tmp_path, game):
    cfg = Config(tmp_path / "data")
    cfg.set("ho_relay", {"link_id": "A" * 22, "token": "A" * 43, "base": "http://127.0.0.1:9", "gen": "a1"})
    r = HoFields(cfg, tmp_path / "data", board=game.b, wallclock=None, clock_running=lambda: False,
                 relay_kw={"base": "http://127.0.0.1:9"}).relay("A")
    r.attach_journal(game.j)
    return r


def test_419_ac5_an_older_relay_keeps_the_reading_of_197_when_only_the_number_rises(tmp_path, game):
    """A clock that runs on over the change of the number: no event for 1.9.7, so its anchor stays the very same reading."""
    r = _unstarted(tmp_path, game)
    game.b.begin_game()
    game.b.clock.set_elapsed(754)
    game.b.clock.start()
    r._sample_once()
    older, newer = SimpleNamespace(takes_game=False), SimpleNamespace(takes_game=True)
    before = r._anchor_for(older)
    with game.b.lock:
        game.j.new_game()
    r._sample_once()
    assert r._anchor_for(older) is before and before.running
    assert (r._anchor_for(newer).game, r._anchor_for(newer).running) == (2, True)


def test_419_ac2_an_anchor_keeps_the_number_its_clock_was_read_with(tmp_path, game):
    """"Neues Spiel" between the read of the clock and the frame: the old clock goes out as the old game's."""
    r = _unstarted(tmp_path, game)
    session = SimpleNamespace(takes_game=True)
    game.b.begin_game()
    game.b.clock.set_elapsed(754)
    r._sample_once()
    game.b.reset()
    a = r._anchor_for(session)
    assert (a.game, a.gs_ms) == (1, 754_000)
    r._sample_once()
    a = r._anchor_for(session)
    assert (a.game, a.gs_ms) == (2, 0)


def test_419_ac2_every_anchor_carries_the_number_of_the_game_its_clock_is_of(fake, boot, game):
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    online(hf, "A")
    for n in (1, 2, 3):
        if n > 1:
            game.b.reset()
        wait_for(lambda: anchors(fake, lid)[-1:] and anchors(fake, lid)[-1]["game"] == n, what=f"an anchor of game {n}")
        game.b.begin_game()
        game.b.start_clock()
        wait_for(lambda: anchors(fake, lid)[-1]["running"], what="the running clock")
        game.b.stop_clock()
        game.b.clock.set_elapsed(100 * n)
        wait_for(lambda: anchors(fake, lid)[-1]["gsMs"] == 100_000 * n, what="the set clock")
    got = anchors(fake, lid)
    assert all(list(a)[-1] == "game" for a in got) and [a["game"] for a in got] == sorted(a["game"] for a in got)
    assert {a["gsMs"]: a["game"] for a in got if a["gsMs"] >= 100_000} == {100_000: 1, 200_000: 2, 300_000: 3}
    assert not refusals(fake, lid)


def test_419_ac2_after_an_outage_the_first_anchor_is_the_new_games(fake, boot, game):
    """"Neues Spiel" while offline, the clock at 0:00 before and after: the reconnect's anchor names the new game."""
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    online(hf, "A")
    wait_for(lambda: anchors(fake, lid), what="the first anchor")
    fake.offline(lid)
    before = len(anchors(fake, lid))
    game.b.reset()
    time.sleep(QUIET_S)
    fake.offline(lid, False)
    wait_for(lambda: len(anchors(fake, lid)) > before, what="the anchor after the reconnect")
    time.sleep(QUIET_S)
    assert [(a["game"], a["gsMs"]) for a in anchors(fake, lid)[before:]] == [(2, 0)]


# ---- AC3: "Neues Spiel" sends an anchor, also at 0:00 ---------------------------------------------------------------------
def test_419_ac3_a_new_game_at_zero_sends_one_anchor_each_time(fake, boot, game):
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    online(hf, "A")
    wait_for(lambda: anchors(fake, lid), what="the first anchor")
    for n in (2, 3):
        game.b.reset()
        wait_for(lambda: anchors(fake, lid)[-1]["game"] == n, timeout=3, what=f"an anchor of game {n}")
    time.sleep(QUIET_S)
    assert [(a["game"], a["gsMs"], a["running"]) for a in anchors(fake, lid)] == [(1, 0, False), (2, 0, False), (3, 0, False)]


def test_419_ac3_a_relay_without_the_number_gets_no_such_anchor(fake, boot, game):
    fake.takes_game = False
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    online(hf, "A")
    wait_for(lambda: anchors(fake, lid), what="the first anchor")
    game.b.reset()
    time.sleep(QUIET_S)
    (a,) = anchors(fake, lid)
    assert "game" not in a


# ---- AC4: "Spiel fortsetzen", a restart, several fields --------------------------------------------------------------------
@pytest.fixture
def site(tmp_path, fake):
    s = Site(tmp_path, fake)
    yield s
    s.stop()


def test_419_ac4_a_restart_and_spiel_fortsetzen_keep_the_number(site, fake):
    """The whole server: the second game of the day, a restart in the middle, what was written offline, "Spiel fortsetzen"."""
    lid = site.pair("A")
    site.online("A")
    site.ok("/api/reset")
    number = site.app.state.journal.epoch
    gs = mid_period(site)
    wait_for(lambda: anchors(fake, lid) and anchors(fake, lid)[-1]["gsMs"] == gs, what="the anchor before the restart")
    fake.offline(lid)
    site.ok("/api/period/end")
    site.restart()
    assert site.app.state.journal.epoch == number
    before = len(anchors(fake, lid))
    fake.offline(lid, False)
    synced(site, "A")
    rows = stored(fake, lid, 2)                                       # the backlog goes out before the resume
    time.sleep(QUIET_S)
    assert len(anchors(fake, lid)) == before                          # the fresh board is no game: no anchor of it
    site.ok("/api/game/restore")
    wait_for(lambda: len(anchors(fake, lid)) > before, what="the anchor after the resume")
    assert {a["game"] for a in anchors(fake, lid)[before:]} == {number} == {anchors(fake, lid)[before - 1]["game"]}
    assert numbers(rows) == [number, number] and not refusals(fake, lid)


def test_419_ac4_every_field_sends_the_same_number(fake, boot, game, written):
    """Three fields, field B offline over the next game, a restart: one number a game, on every link."""
    hf = boot()
    ids = pair_fields(fake, hf, "ABC")
    online(hf, *"ABC")
    start_period(game)
    end_period(game)
    for f in "ABC":
        stored(fake, ids[f], 2)
    fake.offline(ids["B"])
    game.b.reset()
    start_period(game)
    for f in "AC":
        stored(fake, ids[f], 3)
    hf = boot()
    fake.offline(ids["B"], False)
    end_period(game)
    online(hf, *"ABC")
    for f in "ABC":
        rows = stored(fake, ids[f], 4)
        assert numbers(rows) == [1, 1, 2, 2] == [truth(written, f)[r["id"]] for r in rows], f
        wait_for(lambda: [anchors(fake, ids[f])[-1][k] for k in ("gsMs", "game")] == [1_200_000, 2],
                 what=f"field {f} at the period end of game 2")
        assert not refusals(fake, ids[f]), f


# ---- AC5: a relay without the field gets the frames of 1.9.7 ---------------------------------------------------------------
@pytest.fixture(scope="module")
def v197(tmp_path_factory):
    tree = ho_frames.tree_of(tmp_path_factory.mktemp("v197"))
    if tree is None:
        pytest.skip("v1.9.7 not reachable: no git history here; set STADIONUHR_V197_TREE to a v1.9.7 tree")
    return tree


@pytest.fixture(scope="module")
def recorded(v197, tmp_path_factory):
    """The recorded day (ho_frames.py) of both trees against the relay without the number, then this tree's against one with it."""
    tmp = tmp_path_factory.mktemp("frames")
    (tmp / "old.json").write_text(json.dumps(ho_frames.CASES))
    (tmp / "new.json").write_text(json.dumps([{**c, "takes_game": True} for c in ho_frames.CASES]))
    runs = [(tree, tmp / f"{i}.out", tmp / "old.json") for i, tree in enumerate((v197, ho_frames.ROOT))]
    procs = [(ho_frames.start(tree, out, str(cases)), out) for tree, out, cases in runs]
    old, new = (ho_frames.finish(proc, out) for proc, out in procs)
    out = tmp / "2.out"
    return old, new, ho_frames.finish(ho_frames.start(ho_frames.ROOT, out, str(tmp / "new.json")), out)


CASE_IDS = [f"v{c['version']}-{c['fields']}" for c in ho_frames.CASES]


@pytest.mark.parametrize("i", range(len(CASE_IDS)), ids=CASE_IDS)
def test_419_ac5_the_frames_of_a_whole_day_are_those_of_197(recorded, i):
    old, new, _ = recorded
    for f in ho_frames.CASES[i]["fields"]:
        a, b = old[i]["frames"][f], new[i]["frames"][f]
        assert len(a) > 50 and a == b, f
        assert not new[i]["refused"][f]
    assert [e for _t, e in new[i]["epochs"]] == [1, 2, 3, 4, 5]        # the day has its new games


@pytest.mark.parametrize("i", range(len(CASE_IDS)), ids=CASE_IDS)
def test_419_the_same_day_with_the_number_on_every_frame(recorded, i):
    """Done means: new game, at 0:00 too, a restart, a backlog over two games, a kept link, a rate drop, several fields."""
    day = recorded[2][i]
    epochs = day["epochs"]

    def epoch_at(t):
        return max([e for since, e in epochs if since <= t], default=1)
    for f in ho_frames.CASES[i]["fields"]:
        right = truth({e["id"]: e["epoch"] for e in day["written"]}, f)
        assert not day["refused"][f]
        frames = [json.loads(x) for x in day["frames"][f]]
        entries = [m for m in frames if m["t"] == "entry"]
        assert entries and all(m["body"]["game"] == right[m["id"]] for m in entries)
        assert {r["body"]["game"] for r in day["stored"][f]} >= {1, 2, 4, 5}
        shown = [m["anchor"] for m in frames if m["t"] == "anchor"]
        for a in shown:                                               # it names a moment up to 0.3 s before the sample
            t = (a["atServerMs"] - 123_456) / 1000 - ho_frames.WALL0
            assert a["game"] in (epoch_at(t), epoch_at(t + 0.3)), a
        assert [a["game"] for a in shown] == sorted(a["game"] for a in shown) and {a["game"] for a in shown} == {1, 2, 3, 4, 5}
        # nothing else changed: the same entries at the same places in the end, but for the number, and that a period the signed
        # scoresheet refused goes with its own id there and as a copy here (#451)
        own = {copy_id(x, n): x for x in right for n in range(1, 6)}
        bare = [{**r, "body": {k: v for k, v in r["body"].items() if k != "game"}} for r in day["stored"][f]]
        assert sorted((own.get(r["id"], r["id"]), r["type"], json.dumps(r["body"])) for r in bare) == sorted(
            (own.get(r["id"], r["id"]), r["type"], json.dumps(r["body"])) for r in recorded[1][i]["stored"][f])


def test_419_ac5_a_reconnect_to_an_older_relay_drops_the_number_again(fake, boot, game):
    """Told in one welcome, not in the next: every connection starts without it; what was written before the switch too."""
    hf = boot()
    lid = pair_fields(fake, hf, "A")["A"]
    online(hf, "A")
    start_period(game)
    assert numbers(stored(fake, lid, 1)) == [1]
    for takes in (False, True, False):
        fake.offline(lid)
        game.b.goal("home")
        game.b.goal("guest")
        fake.takes_game = takes
        e0, a0, n = len(sent(fake, lid, "entry")), len(anchors(fake, lid)), len(fake.stored(lid))
        fake.offline(lid, False)
        rows = stored(fake, lid, n + 2)[n:]
        wait_for(lambda: len(anchors(fake, lid)) > a0, what="an anchor")
        game.b.goal("home")
        stored(fake, lid, n + 3)
        assert numbers(rows) == [1 if takes else None] * 2
        assert {"game" in m["body"] for m in sent(fake, lid, "entry")[e0:]} == {takes}
        assert {"game" in a for a in anchors(fake, lid)[a0:]} == {takes}
    assert not refusals(fake, lid)


@pytest.mark.parametrize("word,body", [(True, {"period": 1, "gs": 0, "game": 7})] + [
    (w, {"period": 1, "gs": 0}) for w in (False, None, 1, "true", {}, [True])], ids=repr)
def test_419_ac5_only_true_in_the_welcome_turns_the_number_on(word, body):
    async def drive(s, conn):
        s.outbox.append(new_entry_id(), "period.start", {"period": 1, "gs": 0}, journal=(7, 1))
        s._handle(p.parse_server(json.dumps({**welcome_msg(epoch=0), "game": word})))
        await s._send_entries()
        assert [json.loads(f)["body"] for f in conn.sent] == [body]
    run_session(drive)


# ---- an outbox written by 1.9.7 (the update on the day) ---------------------------------------------------------------------
@pytest.mark.parametrize("takes", [False, True], ids=["older relay", "relay with the number"])
def test_419_ac5_an_outbox_written_by_197(v197, fake, boot, game, tmp_path, takes):
    """1.9.7 left a backlog of two games (its own code wrote the folder); this version sends it: without the number to an
    older relay, with the right one to the new one. The outbox file keeps its shape, 1.9.7 reads it after a step back."""
    lid, _code = fake.create_link()
    token = "T" * 43
    fake.room(lid).pi_hash = hashlib.sha256(token.encode()).hexdigest()
    out = tmp_path / "backlog.json"
    ho_frames.finish(ho_frames.start(v197, out, "--backlog", str(tmp_path / "data"), lid, token, fake.base), out)
    left = json.loads((tmp_path / "data" / "ho-relay" / "outbox.json").read_text())
    assert [(e["state"], e["jepoch"]) for e in left["entries"]] == [("queued", 1)] * 3 + [("queued", 2)] * 2
    fake.takes_game = takes
    fresh = Game(tmp_path)                                            # the board and the journal of the folder
    game.b, game.j = fresh.b, fresh.j
    assert game.j.epoch == 2
    hf = boot()
    rows = stored(fake, lid, 5)
    assert numbers(rows) == ([1, 1, 1, 2, 2] if takes else [None] * 5) and not refusals(fake, lid)
    hf.close(3.0)
    now = json.loads((tmp_path / "data" / "ho-relay" / "outbox.json").read_text())
    assert set(now) == set(left) and all("game" not in e["body"] for e in now["entries"])
