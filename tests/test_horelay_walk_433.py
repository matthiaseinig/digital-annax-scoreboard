"""#433, #441: a random walk over new game, resume, practice, Eisdisco, abort, end, discard, restart, outage and goals, against a
model that knows the true game of every journal entry. The whole server against the strict local fake relay.

What must hold, whatever the order: every entry of a real game arrives exactly once (in its relay epoch and seq order) and no
entry of a practice does; all entries of one game carry one number and no two games share one; a new game's number was
never on the wire before; a clock position is never one of a practice, and once it is quiet the latest anchor names the
game on the board; on every connection the anchor of the game on the board goes out before its first entry.

"signed-sheets" (#451): between the steps the scoresheet is signed and the next one takes the link over, the signed one refuses some of
what the relay had stored, penalties are corrected and ended. After every takeover, once it plays on, all of the game on the board is
at the relay, in order, every correction after the entry it names, unless it is the signed scoresheet's game: nothing that one refused
goes again. Nor where the signed scoresheet keeps a goal, penalty or correction of it: nothing proves it another game's (#483).
Sometimes the signature is withdrawn (#523, D19: final, then live, seen live or only in the welcome after an outage) and a game plays
on: while that reopen lasts nothing but periods of a game the reopened scoresheet does not own and that began before this clock saw it
Final (another game's) reaches it, and everything held back is counted. Owned, from the host's records alone: its own game, and each game
of which it holds a goal, penalty or correction the host decided there (a period, merged or not, proves nothing; #523 AC10).

``STADIONUHR_WALKS=first:count`` runs other seeds (default 0:2 of each kind)."""
import json
import os
import random
import time

import pytest
from ho_relay_fakes import FakeRelay, wait_for
from sound_fakes import make_service
from test_multi_field_wiring import FAST, Site

from stadionuhr.engine import Engine
from stadionuhr.horelay.outbox import copy_id
from stadionuhr.horelay.service import field_entry_id
from stadionuhr.journal import number_of, relay_entry
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

FIRST, COUNT = (int(x) for x in os.environ.get("STADIONUHR_WALKS", "0:2").split(":"))
STEPS = 30


class WalkSite(Site):
    """With the ack timeout of the real clock: nothing in the walk may need it."""

    def _start(self):
        self.engine = Engine(MockTransport(), Scoreboard())
        self.app = create_app(self.engine, self.tmp_path / "captures", data_dir=self.tmp_path / "data",
                              sound=make_service(self.tmp_path / "snd"),
                              ho_relay_kw={"base": self.fake.base, "ws_base": self.fake.ws_base,
                                           **{**FAST, "ping_first_s": 0.5, "ack_timeout_s": 10.0}})
        self.c = self.client()


class Game:
    """One true game."""
    count = 0

    def __init__(self, practice=False):
        Game.count += 1
        self.n, self.practice, self.entries, self.ended, self.born = Game.count, practice, 0, False, time.monotonic()

    def __repr__(self):
        return f"{'practice' if self.practice else 'game'} {self.n}"


class Walk:
    def __init__(self, tmp_path, fields, hosts, seed):
        self.rnd, self.hosts = random.Random(seed), hosts
        self.log: list[str] = []
        self.fake = FakeRelay()
        self.fake.v2 = self.fake.takes_game = True
        self.site = WalkSite(tmp_path, self.fake)
        self.game, self.stored = Game(), None          # on the board, in game.json
        self.by_number: dict[int, Game] = {}           # every game that was saved
        self.written: list[tuple[dict, Game]] = []
        self.shown: list[tuple[float, int | None]] = []       # (since, the number on the board), as the journal says
        self.seen: dict[str, list] = {}                # link -> (time, connect, frame)
        self.offline = False
        self.listen()
        if len(fields) > 1:
            self.site.ok("/api/ho/fields/count", {"count": len(fields)})
        self.links = {f: self.site.pair(f) for f in fields}
        for lid in self.links.values():
            self.watch(lid)
        self.online()
        self.mark = len(self.written)

    # ---- watching ------------------------------------------------------------------------------------------------
    @property
    def j(self):
        return self.site.app.state.journal

    def listen(self):
        def on(e):
            self.written.append((dict(e), self.game))
            self.game.entries += 1
        self.j.listeners.insert(0, on)
        for name in ("new_game", "new_number", "resume", "test_again"):      # the moment the board is another game

            def then(*a, _fn=getattr(self.j, name), **k):
                r = _fn(*a, **k)
                self.now_on_board()
                return r
            setattr(self.j, name, then)

    def watch(self, lid):
        seen = self.seen[lid] = []

        class Wire(list):
            def append(self, x):
                seen.append((time.monotonic(), x[0], json.loads(x[1])))
                super().append(x)
        room = self.fake.room(lid)
        for x in room.wire:                             # the first anchor may be out before the last field is paired
            seen.append((time.monotonic(), x[0], json.loads(x[1])))
        room.wire = Wire()

    def now_on_board(self):
        n = self.j.on_board()
        if not self.shown or self.shown[-1][1] != n:
            self.shown.append((time.monotonic(), n))

    def online(self):
        self.site.online(*self.links)
        for f in self.links:
            wait_for(lambda: self.site.fields.relay(f).status()["clock_sync"] == "ok", what="clock sync")

    # ---- the steps --------------------------------------------------------------------------------------------------
    def post(self, path, body=None):
        r = self.site.c.post(path) if body is None else self.site.c.post(path, json=body)
        self.log.append(f"    {path} {r.status_code}")
        return r.status_code == 200

    def on(self, game):
        """``game`` is on the board from here on (called before the request: its entries belong to it)."""
        self.game = game

    def new_game(self):
        self.on(Game())
        assert self.post("/api/reset")

    def play(self):
        self.post("/api/pregame/begin")
        self.post("/api/period/next") if self.site.engine.board.phase == "intermission" else None
        self.post("/api/clock/start")
        # a save holds the running clock of the last engine tick: a reset before that tick finds a game at 0:00, which is
        # nothing anybody wants back and is not stored (#457). No hand is that quick, the walk is
        b = self.site.engine.board
        wait_for(lambda: not b.clock.running or b.export_state()["clock_elapsed"] > 0, what="the clock's first tick")

    def goal(self):
        if self.site.engine.board.pregame_active and self.rnd.random() < 0.8:
            self.post("/api/pregame/begin")                      # and the goal at once
        self.post("/api/score", {"team": self.rnd.choice(["home", "guest"]), "delta": 1})

    def take_back(self):
        self.post("/api/score", {"team": self.rnd.choice(["home", "guest"]), "delta": -1})

    def stop(self):
        self.post("/api/clock/stop")

    def period_end(self):
        if self.site.engine.board.pregame_active:
            return                                               # the panel has no such key there
        self.post("/api/clock/stop")
        self.post("/api/period/end")

    def untouched(self):
        b = self.site.engine.board
        return b.pregame_active and b.is_pristine() and not b.pregame_touched()

    def practice(self):
        if not self.untouched():
            self.new_game()
        self.on(Game(practice=True))
        assert self.post("/api/practice/start")
        self.play()
        self.goal()

    def practice_end(self):
        if self.j.test:
            self.on(Game())
            assert self.post("/api/ho/test/end")

    def disco(self):
        if self.j.test or self.site.engine.disco:
            return
        before = self.game
        self.on(Game())
        if not self.post("/api/disco", {"active": True, "kind": self.rnd.choice(["disco", "free", "training"])}):
            self.on(before)

    def abort(self):
        before, stored = self.game, self.stored
        running = self.site.engine.board.game_running()
        r = self.site.c.post("/api/game/abort")
        self.log.append(f"    abort {r.status_code}")
        assert (r.status_code == 200) == running
        if running:
            self.on(Game())
            self.stored = None if stored is before else stored      # an aborted game nothing was saved of leaves it (#457)

    def end(self):
        if self.post("/api/game/end"):
            self.game.ended = True

    def offer(self):
        """(the game "Spiel fortsetzen" brings back, it is the one another game replaced, #442)"""
        s = self.site.c.get("/api/game/saved").json()
        if s and s.get("replaced"):
            return self.by_number[json.loads(self.site.engine.replaced_path.read_text())["game_no"]], True
        return self.stored, False

    def resume(self):
        (g, _), before = self.offer(), self.game
        if self.game is g:
            return
        self.on(g if g else before)
        ok = self.post("/api/game/restore")
        assert ok == (g is not None and not g.ended), (g, g and g.ended)
        if not ok:
            self.on(before)

    def discard(self):
        s = self.site.c.get("/api/game/saved").json()
        if s and not s.get("on_board"):
            r = self.site.c.request("DELETE", "/api/game/saved", json={"live": False, "id": s["id"]})
            assert r.status_code == 200, r.text
            if not s.get("replaced"):
                self.stored = None

    def restart(self):
        if self.game.entries or self.game.practice:
            self.game = Game()                        # a fresh board, until the stored game is resumed
        self.site.stop()
        self.shown.append((time.monotonic(), None))   # the fresh board shows no game until something makes it one
        self.site._start()
        self.listen()
        self.now_on_board()
        if not self.offline:
            self.online()

    def outage(self):
        for lid in self.links.values():
            self.fake.offline(lid, not self.offline)
        self.offline = not self.offline
        if not self.offline:
            self.online()

    def host(self):
        for lid in self.links.values():
            for mode in self.rnd.choice([["live"], ["final"], ["final", "pregame"], ["live", "final", "pregame"]]):
                self.fake.host_mode(mode, lid)

    def do(self, act):
        act()
        self.now_on_board()
        self.site.engine.autosave(force=True)
        if self.site.engine.game_kept() and not self.game.practice:
            self.stored = self.by_number[self.j.game] = self.game

    def step(self):
        acts = {self.new_game: 3, self.play: 5, self.goal: 8, self.take_back: 1, self.stop: 2, self.period_end: 2, self.practice: 2,
                self.practice_end: 2, self.disco: 1, self.abort: 1, self.end: 1, self.resume: 5, self.discard: 1,
                self.restart: 2, self.outage: 2}
        if self.hosts:
            acts[self.host] = 2
        act = self.rnd.choices(list(acts), list(acts.values()))[0]
        self.log.append(f"{act.__name__} ({self.game}, stored {self.stored})")
        self.do(act)
        if self.rnd.random() < 0.3:
            self.quiet()

    # ---- what must hold -----------------------------------------------------------------------------------------------
    def quiet(self):
        """The latest anchor is of the game on the board, at its clock."""
        if self.offline or self.game.practice or self.site.engine.board.clock.running:
            return
        saved = self.site.c.get("/api/game/saved").json()
        if not self.game.entries and saved and not saved.get("on_board"):
            return                                                  # the stored game is offered: maybe no anchor yet
        gs = self.site.engine.board.clock.elapsed() + 1200 * (self.site.engine.board.period - 1)

        def named():
            for f, lid in self.links.items():
                if self.site.fields.relay(f).apart():
                    continue                                        # a resumed game of another sheet sends no anchor (#442)
                a = self.fake.room(lid).anchor or {}
                if a.get("game") != self.j.game or a.get("running") or abs(a["gsMs"] - gs * 1000) > 100:
                    return False
            return True
        wait_for(named, what=f"the anchor of game {self.j.game} at {gs}")

    def finish(self):
        if self.offline:
            self.outage()
        if self.site.engine.board.clock.running:
            self.stop()
        self.quiet()
        for lid in self.links.values():
            wait_for(lambda: not self.site.fields.relay(next(f for f, x in self.links.items() if x == lid)).outbox.queued(),
                     timeout=30, what="everything sent")

    def check(self):
        mine = self.written[self.mark:]
        numbers: dict[int, set] = {}
        for e, g in mine:
            if not g.practice:
                numbers.setdefault(number_of(e), set()).add(g)
        assert all(len(gs) == 1 for gs in numbers.values()), f"one number, two games: {numbers}"
        by_game: dict[Game, set] = {}
        for n, gs in numbers.items():
            by_game.setdefault(next(iter(gs)), set()).add(n)
        assert all(len(ns) == 1 for ns in by_game.values()), f"one game, two numbers: {by_game}"
        early = 0
        for f, lid in self.links.items():
            of = {}
            for e, g in mine:
                i = field_entry_id(f, e["id"])
                of[i] = (e, g)
                for k in range(1, 60 if self.hosts else 0):
                    of[copy_id(i, k)] = (e, g)
            rows = self.fake.stored(lid)
            got = [r["id"] for r in rows]
            assert len(set(got)) == len(got)
            for r in rows:
                e, g = of[r["id"]]
                assert not g.practice, (f, r, g)
                assert r["body"]["game"] == next(iter(by_game[g])), (f, r, g)
            if not self.hosts:                                # every entry, once, each game in its order
                types = ("period.start", "period.end") if len(self.links) > 1 else ("period.start", "period.end", "goal.mark")
                want = [field_entry_id(f, e["id"]) for e, g in mine if not g.practice and e["type"] in types]
                got = [i for i in got if of[i][0]["type"] in types]
                assert sorted(got) == sorted(want), f
                if got != want:
                    # 1.9.7's way with a dropped frame: an entry the relay dropped for the rate comes after the ones of a later
                    # journal epoch that were in flight with it; never out of order within its epoch
                    sent = self.fake.room(lid).pi_sent
                    assert any(m["t"] == "nack" and m["code"] == "epoch-stale" for m in sent), (f, got, want)
                    for ep in {e["epoch"] for e, _ in mine}:
                        assert [i for i in got if of[i][0]["epoch"] == ep] == [i for i in want if of[i][0]["epoch"] == ep]
            first: dict[int, float] = {}
            named: dict[int, set] = {}
            for t, conn, m in self.seen[lid]:
                if m["t"] == "anchor":
                    n = m["anchor"]["game"]
                    named.setdefault(conn, set()).add(n)
                elif m["t"] == "entry":
                    n = m["body"]["game"]
                    if n not in named.get(conn, ()):
                        early += 1
                        assert not self.was_on_board(n, t), (f"connect {conn}: entry of game {n} before its anchor", m)
                else:
                    continue
                first.setdefault(n, t)
            for g, (n,) in by_game.items():
                assert first.get(n, g.born) >= g.born - 0.05, f"{g} got number {n}, on the wire before it began"
        return early

    def was_on_board(self, n, t):
        """Number ``n`` was the board's in all of the last 0.2 s before ``t``."""
        return all(x == n for i, (since, x) in enumerate(self.shown)
                   if since <= t and (i + 1 == len(self.shown) or self.shown[i + 1][0] >= t - 0.2)) and bool(self.shown)

    def close(self):
        self.site.stop()
        self.fake.close()


class SignedWalk(Walk):
    """``signed``: the host is Final. ``its``: the true game of the scoresheet, the one of the lowest journal epoch among what the relay
    took since its takeover (journal.py: the first one), never another one whose entries came at that takeover (``along``: queued then)."""
    TARGETS = ("penalty.correct", "penalty.end", "goal.revoke")

    def __init__(self, *a):
        super().__init__(*a)
        self.lid = self.links["A"]
        self.signed, self.since, self.late, self.along = False, 0, [], set()
        self.refused: dict[str, Game] = {}                        # what the signed scoresheet refused of its own game
        self.held: set[Game] = set()                              # the games the signed scoresheet keeps a goal, penalty or correction of
        self.took: set[Game] = set()                              # the games it took entries of (outbox.py ``_signed``)
        self.answered: set[Game] = set()                          # the games it applied or merged anything of
        self.takeovers = self.sent_again = 0
        self.reopen: dict | None = None                           # the signature withdrawn: until the next takeover
        self.withdrawn = False                                    # this scoresheet's signature was withdrawn since its takeover
        self.reopens, self.held_back = 0, set()                  # (the entries seen held back at a check)
        self.final_n = 0                                          # what was written when this clock saw the Final
        self.fake.host_mode("live", self.lid)

    def sheet(self):
        """(id, e, game) of every entry written, by every id it may have."""
        return {i: (e, g) for e, g in self.written for i in (e["id"], *(copy_id(e["id"], k) for k in range(1, 40)))}

    def relayed(self, e):
        return relay_entry(e) is not None

    def settled(self):
        ob = self.site.fields.relay("A").outbox
        wait_for(lambda: not ob.queued(), timeout=30, what="everything sent")

    def penalty(self):
        self.post("/api/penalty/add", {"team": self.rnd.choice(["home", "guest"]), "minutes": 2, "number": self.rnd.randint(1, 99)})

    def correct(self):
        self.post("/api/penalty/edit", {"team": self.rnd.choice(["home", "guest"]), "slot": 0, "number": self.rnd.randint(1, 99),
                                        "set_number": True})

    def clear(self):
        self.post("/api/penalty/clear", {"team": self.rnd.choice(["home", "guest"]), "slot": 0})

    def game_goes_on(self, again=False):
        """The next game on the clock, and mostly an accident in it."""
        if again:
            self.do(self.new_game)
        self.do(self.play)
        acts = [self.goal, self.goal, self.take_back, self.penalty, self.penalty, self.correct, self.clear, self.period_end, self.play,
                self.new_game, self.resume, self.resume, self.restart, self.outage]
        for act in self.rnd.choices(acts, k=self.rnd.randint(2, 7)):
            self.log.append(f"  {act.__name__} ({self.game}, stored {self.stored})")
            self.do(act)

    def sign(self):
        """Mostly the next game has begun, before the signature or after it. Sometimes the signature is withdrawn at once, and then
        another game had begun before it, whose entries the signature mostly refuses: the reopened scoresheet holds nothing of it (#523)."""
        if self.signed or self.offline:
            return
        back = self.rnd.random() < 0.25
        if back or self.rnd.random() < 0.3:
            self.game_goes_on(again=True)
            if self.offline:
                self.outage()
            if back:
                self.do(self.goal)                                # a game on the scoresheet besides its own
        self.sign_now(0.95 if back else 0.5, 0.4 if back else 0)
        if back:
            self.withdraw()
        elif self.rnd.random() < 0.7:
            self.game_goes_on(again=self.rnd.random() < 0.8)

    def sign_now(self, refuse=0.5, merge=0):
        """``merge``: how often the signed scoresheet merges another game's period instead of refusing it (verifier round 3 on #539)."""
        self.settled()
        self.reopen_check()
        self.signed, self.before = True, len(self.written)
        of, rows = self.sheet(), self.fake.stored(self.lid)[self.since:]
        mine = [of[r["id"]] for r in rows if r["id"] in of and of[r["id"]][1] not in self.along]
        self.its = min(mine, key=lambda x: x[0]["epoch"])[1] if mine else None
        self.fake.host_mode("final", self.lid)
        ob = self.site.fields.relay("A").outbox
        wait_for(lambda: ob.get("host_mode") == "final", what="the signature")
        self.final_n = len(self.written)
        self.held = set()
        for r in rows:                                          # another game's, that came too late for the signature
            other = r["id"] in of and of[r["id"]][1] is not self.its and self.its is not None
            if other and r["status"] is None and r["type"] in ("period.start", "period.end") and self.rnd.random() < merge:
                self.fake.host_result(r["id"], "merged", link_id=self.lid)
                wait_for(lambda: ob.entry(r["id"])["state"] == "merged", what="the result")
            elif other and r["status"] != "merged" and self.rnd.random() < refuse:     # (merged at a signature before: final)
                self.fake.host_result(r["id"], "rejected", "final", link_id=self.lid)
                wait_for(lambda: ob.entry(r["id"])["state"] == "rejected", what="the result")
            elif r["id"] in of and r["type"] not in ("period.start", "period.end"):
                self.held.add(of[r["id"]][1])
        self.took, self.answered = set(), set()
        for r in rows:
            x = ob.entry(r["id"]) if r["id"] in of else None
            state = x and x["state"]                            # (none: pruned, merged two host games ago; the outbox sees it no more)
            if state in ("applied", "merged"):
                self.answered.add(of[r["id"]][1])
                if state == "applied" or r["type"] not in ("period.start", "period.end"):
                    self.took.add(of[r["id"]][1])

    def withdraw(self):
        """The scorekeeper withdraws the signature: the signed scoresheet is open again (final, then live: ``reopen``), seen live or only
        in the welcome after an outage. Then mostly a game plays on: the one on the board, or the stored one resumed, mostly where that
        is another game of the signed scoresheet's time."""
        if not self.signed or self.offline:
            return
        self.settled()
        self.reopen_check()
        of, rows = self.sheet(), self.fake.stored(self.lid)
        # owned (independent of the outbox): a goal, penalty or correction the host decided on this scoresheet; never a period
        has = {of[r["id"]][1] for r in rows[self.since:] if r["id"] in of and r["type"] not in ("period.start", "period.end")
               and r["status"] in ("applied", "merged", "waiting", "superseded")}
        before = {g for _, g in self.written[:self.final_n] if not g.practice}
        self.reopen = {"rows": len(rows), "at": len(self.written), "others": before - has - {self.its}, "its": self.its}
        self.log.append(f"    withdrawn: {self.its}, held back: {self.reopen['others']}")
        away = self.rnd.random() < 0.4
        if away:
            self.outage()
        self.fake.host_mode("live", self.lid)
        if away:
            self.outage()
        ob = self.site.fields.relay("A").outbox
        wait_for(lambda: ob.get("host_mode") == "live", what="the withdrawal")
        assert ob.get("reopen") == ob.get("game")
        self.signed, self.withdrawn = False, True
        self.reopens += 1
        if (self.game not in self.reopen["others"] and self.stored in self.reopen["others"] and self.rnd.random() < 0.7
                or self.rnd.random() < 0.2):
            self.do(self.resume)                                  # "Spiel fortsetzen", mostly to a game of the signed one's time
        if self.rnd.random() < 0.9:
            self.game_goes_on()
        if self.rnd.random() < 0.7:
            for act in (self.goal, self.penalty, self.correct):
                self.do(act)

    def reopen_check(self):
        """While the reopen lasts: no goal, penalty, correction or time-out of another game (one the reopened scoresheet holds nothing
        of, begun before this clock saw it Final) reached it after the withdrawal, and what of such a game is not at the relay is counted;
        so is everything the outbox holds back (``back``) and that waits still."""
        if self.reopen is None:
            return
        ob = self.site.fields.relay("A").outbox
        of, rows = self.sheet(), self.fake.stored(self.lid)
        others = self.reopen["others"]
        if self.reopen["its"] is not None:                    # (else nothing says whose the scoresheet is)
            wrong = [(r["type"], of[r["id"]][1]) for r in rows[self.reopen["rows"]:] if r["id"] in of
                     and r["type"] not in ("period.start", "period.end") and of[r["id"]][1] in others]
            assert not wrong, f"another game's on the reopened scoresheet of {self.reopen['its']}: {wrong}"
        with self.site.engine.board.lock:
            number = self.j.game
        at = {of[r["id"]][0]["id"] for r in rows if r["id"] in of}
        frames = {e["id"]: relay_entry(e) for e, _ in self.written if self.relayed(e)}
        back = {f["body"]["target"] for f in frames.values() if f["type"] == "goal.revoke"}
        begins = [i for e, g in self.written[self.reopen["at"]:] if g in others and (i := e["id"]) in frames and i not in at
                  and frames[i]["type"] in ("goal.mark", "penalty.start", "timeout") and i not in back]
        lost = ob.lost(number)
        assert lost >= len(begins), ("held back under the reopen and not counted", begins, lost)
        with ob._lock:
            missing = ob._missing(number)
            ids = {x for e in missing for x in (e["id"], e.get("copy_of")) if x is not None}
            held = [e for e in ob.entries() if "back" in e and e.get("wait") == e["back"]]
            undone = {ob._root(ob._latest(e["body"]["target"])) for e in ob.entries() if e["type"] == "goal.revoke"
                      and ob._latest(e["body"]["target"]) is not None}
            # (what names an entry that reached no scoresheet either goes with it: shown with it, or nothing, a goal taken back)
            nowhere = {ob._root(e) for e in ob.entries() if e["state"] in ("refused", "rejected") or "miss" in e or "wait" in e}
            silent = [e["type"] for e in held if e["id"] not in ids and e["body"].get("target") not in ids
                      and not (e["type"] == "goal.mark" and ob._root(e) in undone)
                      and not ((t := ob._latest(e["body"].get("target") or "")) is not None and ob._root(t) in nowhere)]
        assert not silent, f"held back and not counted: {silent}"
        self.held_back |= {e["id"] for e in held}

    def take_over(self):
        if not self.signed:
            return
        self.log.append(f"    signed: {self.its}")
        if self.offline:
            self.outage()
        self.settled()
        self.reopen_check()
        self.reopen, withdrawn, self.withdrawn = None, self.withdrawn, False
        rows, at = self.fake.stored(self.lid), len(self.written)
        ob, taken = self.site.fields.relay("A").outbox, len(self.fake.stored(self.lid))
        refused = [e["id"] for e in ob.entries() if e["state"] == "refused" and e["code"] == "final"]
        dead = {e["id"] for e in ob.entries() if e["state"] == "rejected"}
        with self.site.engine.board.lock:
            game, number = self.game, self.j.game
        how = self.rnd.choice(["", "offline", "restart"])
        if how == "offline":
            self.outage()
        elif how == "restart":
            self.site.stop()
        self.fake.host_mode("pregame", self.lid)
        if how == "offline":
            self.outage()
        elif how == "restart":
            self.shown.append((time.monotonic(), None))
            self.site._start()
            self.listen()
            self.now_on_board()
            self.online()
            if game.entries or game.practice:
                self.game = Game()
            game, number = self.game, self.j.game             # the fresh board; the stored game may be resumed later
        wait_for(lambda: self.site.fields.relay("A").outbox.get("host_mode") == "pregame", what="the takeover")
        if game.entries and not game.practice:                    # (a goal had stopped the clock, or a break)
            self.do(self.play)
        over = self.site.engine.board.phase == "final"            # nobody plays it on: what it has waits, counted
        self.settled()
        self.signed, self.since = False, taken
        self.takeovers += 1
        of, new = self.sheet(), self.fake.stored(self.lid)
        self.along = {of[r["id"]][1] for r in new[taken:] if r["id"] in of and of[r["id"]][1] is not game}
        for i in refused:
            e, g = of[i]
            if g is self.its:
                self.refused[i] = g
        if (not game.practice and not over and game is not self.its
                and (self.its is not None or not any(g is game for _, g in self.written[:self.before]))):
            got = [r["id"] for r in new if r["id"] not in dead]
            want = [e["id"] for e, g in self.written[self.mark:at] if g is game and self.relayed(e)
                    and (relay_entry(e)["body"].get("target") is None or self.named(e))]
            have = [of[i][0]["id"] for i in got if i in of and of[i][1] is game]
            if self.kept(game) or withdrawn:
                # held back, so shown: each goal, penalty and time-out missing is counted (Outbox._missing), but a goal taken back.
                # After a withdrawn signature, too: each reopen is a host game of its own, and the clock knows of the scoresheet only what
                # it acknowledged since then; where that proves nothing (it may hold nothing of anybody, or only a period copy of the game
                # on the board, which D19 lets go) the game on the board may be the signed one's (Outbox._signed, _provably_not)
                if game not in self.took:
                    frames = {e["id"]: relay_entry(e) for e, _ in self.written if self.relayed(e)}
                    back = {f["body"]["target"] for f in frames.values() if f["type"] == "goal.revoke"}
                    begins = [i for i in want if i not in have and frames[i]["type"] in ("goal.mark", "penalty.start", "timeout")
                              and i not in back]
                    lost = self.site.fields.relay("A").outbox.lost(number)
                    assert lost >= len(begins), (f"held back at the takeover of {game} (number {number}) and not counted", begins, lost)
                want = []
            assert set(want) <= set(have), (f"lost at the takeover of {game} (number {number})", [i for i in want if i not in have])
            after = [of[r["id"]][0]["id"] for r in new[taken:] if r["id"] in of and of[r["id"]][1] is game]
            after = [i for i in after if i in want]
            assert after == [i for i in want if i in after], "out of order"
            self.sent_again += len(after)
        if self.rnd.random() < 0.7:
            self.fake.host_mode("live", self.lid)

    def kept(self, game):
        """The signed scoresheet keeps ``game``: nothing proves it another game's, so what that scoresheet refused of it stays (#483, seed
        73; outbox.py "Proof is one of", Outbox._provably_not). It took entries of it (applied, or merged unless a period: ``took``), or
        it keeps a goal, penalty or correction of it and applied or merged nothing of another game (``weak``: the walk's host applies
        nothing, so only this case happens). Where it applied or merged another game's entries, that proves ``game`` another's and the
        check holds. Not modelled: the product's further case of another game whose only entries there are a late period end; it
        would fail the walk, it hides nothing."""
        return game in self.took or (game in self.held and not self.answered - {game})

    def named(self, e):
        """Its target was written for the relay, too."""
        target = relay_entry(e)["body"]["target"]
        return any(x["id"] == target and self.relayed(x) for x, _ in self.written[self.mark:])

    def host(self):
        """Only as ``sign`` and ``take_over``."""

    def step(self):
        act = self.rnd.choice([None, None, None, self.penalty, self.correct, self.clear, self.sign, self.sign, self.take_over, self.withdraw])
        if act is None:
            super().step()
            return
        self.log.append(f"{act.__name__} ({self.game}, stored {self.stored})")
        self.do(act)

    def check(self):
        of, rows = self.sheet(), self.fake.stored(self.lid)
        for i in self.refused:
            assert i not in {r["id"] for r in rows}, "an entry of the signed game went out again"
        seen = []
        for r in rows:
            target = r["body"].get("target")
            assert target is None or target in seen, f"{r['type']} before the entry it names"
            seen.append(r["id"])
        self.settled()
        self.reopen_check()
        print(f"{self.takeovers} takeovers, {self.sent_again} entries of the game on the board after them, {self.reopens} reopens, "
              f"{len(self.held_back)} entries held back at the checks")
        return super().check()


KINDS = {"one-field": ("A", False), "three-fields": ("ABC", False), "next-sheets": ("A", True),
         "signed-sheets": ("A", True)}


def walk(tmp_path, kind, seed):
    w = (SignedWalk if kind == "signed-sheets" else Walk)(tmp_path, *KINDS[kind], seed)
    try:
        for _ in range(STEPS):
            w.step()
        w.finish()
        early = w.check()
        assert all(not r.violations for r in w.fake.rooms.values())
        refused = [m for lid in w.links.values() for m in w.fake.room(lid).pi_sent
                   if m["t"] == "nack" and m["code"] in ("invalid", "id-conflict")]
        assert not refused
        print(f"walk {kind} {seed}: {len(w.written)} entries, {sum(not g.practice for _, g in w.written)} of real games "
              f"({len({g for _, g in w.written if not g.practice})}), {early} entries of games no longer on the board without an anchor of theirs")
    except BaseException:
        print("\n".join(w.log))
        raise
    finally:
        w.close()


@pytest.mark.parametrize("seed", range(FIRST, FIRST + COUNT))
@pytest.mark.parametrize("kind", KINDS)
def test_433_random_walk(tmp_path, kind, seed):
    walk(tmp_path, kind, seed)


# one seed per variant that failed the resume check, and the seed of the one order failure seen once under load
ONCE_FAILED = [("one-field", 19), ("one-field", 89), ("three-fields", 30), ("next-sheets", 8), ("signed-sheets", 24)]


@pytest.mark.parametrize("kind,seed", ONCE_FAILED)
def test_457_ac1_a_seed_that_failed_the_walk_passes(tmp_path, kind, seed):
    walk(tmp_path, kind, seed)
