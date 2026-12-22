"""#451, #452: a random walk over scoresheets that are signed and taken over, the outbox alone against a model of the relay's room and
of the scoresheet behind it, in memory: thousands of evenings in a minute.

Each round the next game begins before the signature, between it and the takeover, or after it; or two games begin before the takeover; or a whole
game is played while the clock is offline and its scoresheet is signed by hand (the takeover before that seen or not); or a
spare clock takes over (the link, the journal's numbers, no outbox). Every frame has its own latency, the link drops and loses answers, the
power goes between the journal and the outbox, the relay drops frames for the rate, leftovers of a signed game come late.

What must hold:
* nothing of a game whose scoresheet is signed is stored for a later one (but a frame that was on its way at the takeover, and of a
  game on the board that no scoresheet had anything of when the next one opened: its periods and what it writes after that; to a
  scoresheet after that one only with its number, which keeps it waiting there);
* no goal, penalty, correction is on a scoresheet twice;
* every entry of a scoresheet's game is on it, or the clock showed ``lost`` while it was open; what of a game nobody has a scoresheet
  for any more (signed by hand) is shown after the next takeover;
* ``lost`` is 0 where nobody misses anything.

``STADIONUHR_NEXT_SHEETS=first:count`` runs other seeds (default 0:120 of each)."""
import json
import os
import random
from collections import deque
from pathlib import Path

import pytest

from stadionuhr.horelay import outbox as mod
from stadionuhr.horelay.outbox import Outbox, number_of
from stadionuhr.horelay.ulid import new_entry_id

FIRST, COUNT = (int(x) for x in os.environ.get("STADIONUHR_NEXT_SHEETS", "0:120").split(":"))
GAMES = 6
BEGINS = ("goal.mark", "penalty.start", "timeout")


class Evening:
    def __init__(self, seed, number, path: Path, calm=False):
        self.r, self.number, self.path, self.calm = random.Random(seed), number, path, calm
        self.log, self.shown, self.kept = [], {}, {"shown": 0, "entries": 0, "rounds": {}}
        # the clock
        self.journal, self.epoch, self.seq = [], 1, 0
        self.pens, self.goals = [], []
        self.load()
        self.ob.set_game_journal(1, 1)
        self.ob.set_journal_mark(1, 0)
        # the relay
        self.at, self.rows, self.mode = (0, 0), {}, "live"
        self.conn, self.up, self.down, self.inflight, self.pull = False, deque(), deque(), set(), False
        # the scoresheets: the open one, the game each has, what each took, its place in the link
        self.sheet, self.game_of, self.taken, self.place = 1, {1: 1}, {1: []}, (0, 0)
        self.late: set[str] = set()                       # on the way at a takeover, or sent before the clock heard of it
        self.heard = True
        self.signed = False
        self.over: set[int] = set()                       # games whose scoresheet is signed
        # a game on the board at a takeover that no scoresheet had anything of: (the open one, the entries before the takeover)
        self.unknown: dict[int, tuple[int, set]] = {}
        self.homeless: set[int] = set()                   # games that have none, or one signed by hand
        self.sheet_ids = self.r.random() < 0.5            # tk.v3: the game info names the scoresheet

    # ---- the clock -----------------------------------------------------------------------------------------------------
    def load(self):
        self.ob = Outbox(self.path)

    def board(self):
        g = self.epoch
        mine = [e for e in self.journal if e["epoch"] == g]
        return g, [{"id": e["id"], "type": e["type"], "body": e["body"], "number": g, "only_numbered": False} for e in mine], g, g, not mine

    def take(self, e):
        """HoRelay._take."""
        b = e["body"]
        if "target" in b and self.ob.entry(b["target"]) is None:
            return
        if b.get("ends") and self.ob.entry(b["ends"]) is None:
            b = {**b, "ends": None}
        mark = self.ob.get("journal")
        if (mark and mark["epoch"] == e["epoch"] and e["seq"] <= mark["seq"]) or self.ob.entry(e["id"]):
            return
        if mark and mark["epoch"] != e["epoch"]:
            self.ob.new_epoch()
        self.ob.append(e["id"], e["type"], b, journal=(e["epoch"], e["seq"]), number=e["epoch"])

    def write(self, type_, body):
        self.seq += 1
        e = {"id": new_entry_id(), "type": type_, "body": body, "epoch": self.epoch, "seq": self.seq, "signed": self.epoch in self.over}
        self.journal.append(e)
        self.log.append(f"write g{self.epoch} {type_} {e['id'][-4:]} -> {str(body.get('target') or body.get('ends'))[-4:]}")
        if not self.calm and self.r.random() < 0.04:
            self.restart()                                # the power went before the outbox had it
        else:
            self.take(e)
        return e

    def restart(self):
        self.log.append("RESTART")
        self.drop()
        self.load()
        mark = self.ob.get("journal")
        for e in self.journal:
            if e["epoch"] == self.epoch and (mark is None or mark["epoch"] != self.epoch or e["seq"] > mark["seq"]):
                self.take(e)

    def spare(self):
        """Another clock with a backup of now: the link and the journal's numbers, no outbox."""
        self.log.append("SPARE")
        self.drop()
        self.path.unlink()
        self.load()
        self.ob.set_journal_mark(self.epoch, self.seq)
        self.pens, self.goals = [], []

    def new_game(self):
        self.epoch, self.seq, self.pens, self.goals = self.epoch + 1, 0, [], []
        self.log.append(f"NEW GAME {self.epoch}")

    def entry(self):
        k, gs = self.r.choice(["goal", "goal", "penalty", "penalty", "correct", "end", "revoke", "period", "timeout"]), self.seq
        if not self.seq:
            self.write("period.start", {"period": 1, "gs": 0})
        elif k == "goal":
            ends = self.pens.pop(0)["id"] if self.pens and self.r.random() < 0.4 else None
            self.goals.append(self.write("goal.mark", {"period": 1, "gs": gs, "team": "home", "ends": ends}))
        elif k == "penalty":
            self.pens.append(self.write("penalty.start", {"period": 1, "gs": gs, "team": "home", "kind": "2", "number": 4, "queued": False}))
        elif k == "correct" and self.pens:
            self.write("penalty.correct", {"target": self.r.choice(self.pens)["id"], "gs": gs, "number": self.r.randint(1, 98)})
        elif k == "end" and self.pens:
            self.write("penalty.end", {"target": self.pens.pop()["id"], "gs": gs})
        elif k == "revoke" and self.goals:
            self.write("goal.revoke", {"target": self.goals.pop()["id"]})
        elif k == "period":
            self.write(self.r.choice(["period.end", "period.start"]), {"period": 1 + gs % 9, "gs": gs})
        elif k == "timeout":
            self.write("timeout", {"period": 1, "gs": gs, "team": "home"})

    def leftover(self):
        """The signed game's: the horn, a penalty cleared."""
        if self.seq:
            self.write("period.end", {"period": 1, "gs": self.seq})
        if self.pens:
            self.write("penalty.end", {"target": self.pens.pop()["id"], "gs": self.seq})

    # ---- the wire --------------------------------------------------------------------------------------------------------
    def drop(self):
        while self.up and self.r.random() < 0.6:
            self.relay(self.up.popleft(), heard=False)
        self.up.clear()
        self.down.clear()
        self.inflight.clear()
        self.conn = False

    def connect(self):
        self.conn = True
        self.down.append(("welcome", *self.at, self.mode))
        if self.sheet_ids:
            self.down.append(("sheet", f"S{self.sheet}"))

    def pump(self):
        """Session._send_entries."""
        if not self.conn or (self.down and self.down[0][0] == "welcome"):
            return
        for e in self.ob.queued():
            if len(self.inflight) >= 4:
                break
            if e["id"] not in self.inflight and self.ob.sending(e["id"]):
                e = self.ob.entry(e["id"])
                self.inflight.add(e["id"])
                self.late |= set() if self.heard else {e["id"]}
                self.up.append((e["id"], e["epoch"], e["seq"], e["type"], e["body"], number_of(e)))
        if self.pull:
            self.pull = False
            self.up.append(("pull", self.ob.pull_points()))

    def relay(self, m, heard=True):
        """room.ts ``entry``."""
        def out(*x):
            if heard and self.conn:
                self.down.append(x)
        if m[0] == "pull":
            for epoch, since in m[1]:
                for key, row in sorted(self.rows.items()):
                    if key[0] == epoch and key[1] >= since and row["result"]:
                        out("result", row["id"], *row["result"])
            return
        i, epoch, seq, type_, body, number = m
        if not self.calm and self.r.random() < 0.03:
            return out("rate", i)

        def same(row):
            return row["id"] == i and row["type"] == type_ and row["body"] == body
        if epoch < self.at[0]:
            return out("nack", i, "epoch-stale")
        if (epoch, seq) <= self.at:
            row = self.rows.get((epoch, seq))
            return out("ack", i, epoch, seq) if row and same(row) else out("nack", i, "seq-conflict")
        if self.mode == "final":
            return out("nack", i, "final")
        if seq != (self.at[1] + 1 if epoch == self.at[0] else 1):
            return out("resend", epoch, self.at[1] + 1 if epoch == self.at[0] else 1)
        for key, row in self.rows.items():
            if row["id"] == i:
                return out("ack", i, *key) if same(row) else out("nack", i, "id-conflict")
        self.at = (epoch, seq)
        self.rows[self.at] = {"id": i, "type": type_, "body": body, "number": number, "result": None}
        self.log.append(f"   stored {i[-4:]} {type_} g{number} at {epoch}/{seq} on sheet {self.sheet}")
        sheet, before = self.unknown.get(number, (0, set()))
        plays_on = sheet and (sheet == self.sheet or self.number) and (type_.startswith("period") or i not in before)
        assert number not in self.over or i in self.late or plays_on, f"{type_} of game {number} on sheet {self.sheet} of game {self.game_of[self.sheet]}"
        out("ack", i, epoch, seq)
        self.host(self.at)

    def host(self, key):
        """host-connection.ts: what the open scoresheet makes of a stored entry."""
        row = self.rows[key]
        if row["result"] and row["result"][0] != "waiting":
            return
        if not self.number and key <= self.place:
            return self.result(key, "superseded")
        if row["number"] != self.game_of[self.sheet]:
            return self.result(key, "waiting")
        self.taken[self.sheet].append(row)
        self.result(key, "applied")

    def result(self, key, status, code=None):
        row = self.rows[key]
        if row["result"] != (status, code):
            row["result"] = (status, code)
            if self.conn:
                self.down.append(("result", row["id"], status, code))

    def hear(self):
        """Session._handle."""
        t, *m = self.down.popleft()
        self.log.append(f"      {t} {' '.join(str(x)[-12:] for x in m)}")
        if t in ("welcome", "mode") and m[-1] == self.mode:
            self.heard = True
        if t == "welcome":
            self.ob.on_welcome(*m[:2], 2, self.number)
            self.inflight.clear()
            self.pull = True
            self.ob.on_host_mode(m[2], False, self.board)
        elif t == "ack":
            if self.ob.on_ack(*m, 5) and self.ob.entry(m[0])["g"] < self.ob.get("game"):
                self.pull = True
            self.inflight.discard(m[0])
        elif t == "nack":
            assert m[1] != "id-conflict"
            self.ob.on_nack(*m)
            self.inflight.clear() if m[1] in ("epoch-stale", "seq-conflict") else self.inflight.discard(m[0])
        elif t == "resend":
            self.ob.on_resend(*m)
            self.inflight.clear()
        elif t == "rate":
            self.inflight.discard(m[0])
        elif t == "result":
            self.ob.on_result(*m)
        elif t == "sheet":
            self.ob.on_sheet(m[0], self.board)
        elif t == "mode":
            self.ob.on_way = bool(self.inflight)
            if self.ob.on_host_mode(m[0], False, self.board):
                self.inflight.clear()
        self.shown[self.sheet] = max(self.shown.get(self.sheet, 0), self.ob.lost(self.epoch))

    def tick(self):
        x = self.r.random()
        if not self.conn:
            if x < 0.3:
                self.connect()
        elif x < 0.03 and not self.calm:
            self.restart() if x < 0.01 else self.drop()
        elif x < 0.4:
            self.pump()
        elif x < 0.7 and self.up:
            self.relay(self.up.popleft())
        elif self.down:
            self.hear()

    def go_on(self, most=25, play=True):
        for _ in range(self.r.randint(0, most)):
            self.entry() if play and self.r.random() < 0.3 else self.tick()

    def settle(self):
        for _ in range(4000):
            if not self.conn:
                self.connect()
            self.pump()
            if self.up:
                self.relay(self.up.popleft())
            while self.down:
                self.hear()
            if not self.ob.queued() and not self.up and not self.pull:
                self.shown[self.sheet] = max(self.shown.get(self.sheet, 0), self.ob.lost(self.epoch))
                return
        raise AssertionError("never settles")

    # ---- the scoresheets -----------------------------------------------------------------------------------------------
    def set_mode(self, mode):
        self.mode = mode
        if self.conn:
            self.down.append(("mode", mode))

    def sign(self):
        self.log.append(f"SIGN sheet {self.sheet} (game {self.game_of[self.sheet]})")
        self.set_mode("final")
        self.over.add(self.game_of[self.sheet])
        for key, row in sorted(self.rows.items()):
            if row["result"] and row["result"][0] == "waiting" and self.r.random() < 0.35:
                self.result(key, "rejected", "final")

    def take_over(self, game):
        self.sheet += 1
        self.game_of[self.sheet], self.taken[self.sheet], self.place = game, [], self.at
        self.late |= {m[0] for m in self.up}
        self.heard = False
        if not any(row["number"] == self.epoch for row in self.rows.values()):
            self.unknown[self.epoch] = (self.sheet, {e["id"] for e in self.ob.entries()})
        self.log.append(f"TAKEOVER sheet {self.sheet} (game {game}) at {self.place}")
        self.set_mode("pregame")
        if self.conn and self.sheet_ids:
            self.down.append(("sheet", f"S{self.sheet}"))
        for key in sorted(self.rows):
            self.host(key)

    def on_it(self, sheet):
        """The journal entries that count on ``sheet``: a correction of something it does not have changes nothing."""
        entries = {e["id"]: e for e in self.ob.entries()}
        had, out = set(), []
        for row in self.taken[sheet]:
            if row["body"].get("target") is None or row["body"]["target"] in had:
                had.add(row["id"])
                out.append((entries.get(row["id"]) or {}).get("copy_of") or row["id"])
        types = {e["id"]: e["type"] for e in self.journal}
        twice = [types[i] for i in set(out) if out.count(i) > 1 and not types[i].startswith("period")]
        assert not twice, f"twice on sheet {sheet}: {twice}"
        return set(out)

    def missing(self, sheet, game):
        have = self.on_it(sheet) if sheet else set()
        out = [e for e in self.journal if e["epoch"] == game and not e["signed"] and not e.get("before") and e["id"] not in have]
        gone = {e["body"]["target"] for e in self.journal if e["type"] == "goal.revoke"}
        ids = {e["id"] for e in out}
        return [e for e in out if not (e["id"] in gone and e["type"] == "goal.mark") and e["body"].get("target") not in ids
                and (game == self.epoch or not e["type"].startswith("period"))]   # (of a game that is gone only what was scored: a false start)

    def judge(self, sheet):
        miss = self.missing(sheet, self.game_of[sheet])
        types = [e["type"] for e in miss]
        if miss:
            assert self.shown.get(sheet), f"sheet {sheet} lacks {types} and nobody is told"
            self.kept["shown"] += 1
            self.homeless.add(self.game_of[sheet])
        return miss

    def evening(self):
        self.entry()
        self.settle()
        for k in range(2, GAMES + 1):
            self.set_mode("live")
            self.go_on(12)
            self.settle()
            how = self.r.choice(["early", "between", "between", "after", "two", "by hand", "by hand unseen", "spare"])
            self.kept["rounds"][how] = self.kept["rounds"].get(how, 0) + 1
            self.log.append(f"---- {how}")
            self.judge(self.sheet)
            getattr(self, "round_" + how.replace(" ", "_"))()
            self.settle()
            self.settle()
            if not self.judge(self.sheet):
                false = [(number_of(e), e["type"], e["code"]) for e in self.ob._missing(self.epoch) if number_of(e) not in self.homeless]
                assert not false, (how, "false alarm", false)
        self.drop()
        self.settle()
        self.judge(self.sheet)
        self.kept["entries"] = len(self.journal)

    def round_early(self):
        self.new_game()
        self.entry()
        self.go_on()
        self.sign()
        self.go_on()
        self.take_over(self.epoch)
        self.go_on()

    def round_between(self):
        self.sign()
        if self.r.random() < 0.4:
            self.leftover()
        self.go_on(play=False)
        self.new_game()
        self.go_on()
        self.settle() if self.r.random() < 0.5 else None
        self.take_over(self.epoch)
        self.go_on()

    def round_after(self):
        self.sign()
        self.go_on(play=False)
        self.take_over(self.epoch + 1)
        self.settle()
        if self.r.random() < 0.4:
            self.leftover()
        self.go_on(play=False)
        self.new_game()
        self.go_on()

    def round_two(self):
        """The next game is over before its scoresheet comes, and one more has begun."""
        self.sign()
        self.settle()
        self.new_game()
        first = self.epoch
        for _ in range(4):
            self.entry()
        self.go_on()
        self.new_game()
        self.go_on()
        self.settle()
        self.homeless.add(self.epoch if self.number else first)
        self.take_over(first if self.number else self.epoch)
        self.go_on()
        self.settle()
        if not self.number:
            assert self.shown[self.sheet] or not self.missing(None, first), "the game without a scoresheet is not shown"
            self.over.add(first)
        elif self.r.random() < 0.6:
            self.judge(self.sheet)
            self.set_mode("live")                         # (a scoresheet with entries is live before anybody signs it)
            self.settle()
            self.sign()                                   # the first one's scoresheet late, and then the one of the game on the board
            self.go_on()
            self.homeless.discard(self.epoch)
            self.take_over(self.epoch)
            self.go_on()

    def told(self, hand):
        """What of a game signed by hand is on no scoresheet is shown. (Not its periods: they may have gone to the open one.)"""
        miss = [e["type"] for e in self.missing(None, hand) if not e["type"].startswith("period")]
        assert self.shown.get(self.sheet) or not miss, f"signed by hand and not shown: {miss}"

    def by_hand(self, seen):
        self.sign()
        if seen:
            self.settle()
            self.take_over(self.epoch + 1)
            self.settle()
            self.drop()
        else:
            self.settle()                                 # the signature, not the takeover after it
            self.drop()
            self.take_over(self.epoch + 1)
        self.new_game()
        if self.sheet_ids or seen:                        # (else nothing tells this clock about the sheet it did not see: docs/ARCHITECTURE.md)
            for _ in range(self.r.randint(2, 8)):
                self.entry()
        hand = self.epoch
        self.homeless.add(hand)
        again = self.r.random() < 0.3
        if again:
            self.new_game()                               # still offline: the game after it is on the board
        self.sign()
        self.settle()
        if not again and self.r.random() < 0.5:
            self.new_game()
            self.go_on()
            self.settle()
        elif not again:
            self.take_over(self.epoch + 1)
            self.settle()
            self.told(hand)
            self.new_game()
            self.go_on()
            return
        self.take_over(self.epoch)
        self.settle()
        self.told(hand)
        self.go_on()

    def round_by_hand(self):
        self.by_hand(True)

    def round_by_hand_unseen(self):
        self.by_hand(False)

    def round_spare(self):
        """Late in the game or after the signature, then "Neues Spiel" before or after it."""
        late = self.r.random() < 0.5
        if late:
            self.settle()
            self.spare()
            self.settle()
            self.go_on(6, play=self.r.random() < 0.3)
            self.settle()
        begin = self.r.random()
        if begin < 0.3 and late:
            self.new_game()                               # set up before the signature, played after it
        self.sign()
        if not late:
            self.spare()
        self.settle()
        if not (begin < 0.3 and late):
            self.new_game()
        self.entry()
        self.go_on()
        self.settle()
        self.take_over(self.epoch)
        self.go_on()


@pytest.mark.parametrize("calm", [True, False], ids=["calm", "drops"])
@pytest.mark.parametrize("number", [True, False], ids=["number", "no-number"])
def test_451_random_evenings(tmp_path, monkeypatch, number, calm):
    monkeypatch.setattr(mod, "atomic_write_json", lambda p, d: Path(p).write_text(json.dumps(d)))
    failed, shown, rounds = {}, 0, {}
    for seed in range(FIRST, FIRST + COUNT):
        e = Evening(seed, number, tmp_path / f"{seed}.json", calm)
        try:
            e.evening()
        except AssertionError as err:
            failed[seed] = (str(err).split("\n")[0], e.log)
        shown += e.kept["shown"]
        for how, n in e.kept["rounds"].items():
            rounds[how] = rounds.get(how, 0) + n
        e.path.unlink(missing_ok=True)
    print(f"{COUNT} evenings, {sum(rounds.values())} takeovers {rounds}, {shown} scoresheets with something missing (all shown)")
    if failed:
        seed = min(failed, key=lambda s: len(failed[s][1]))
        print("\n".join(failed[seed][1]))
        pytest.fail(f"{len(failed)} of {COUNT}: " + "; ".join(f"{s}: {m}" for s, (m, _) in list(failed.items())[:12]), pytrace=False)
