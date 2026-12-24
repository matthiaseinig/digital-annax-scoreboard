"""A cup day for the relay tests (#451, #452): the real server (create_app) against the strict local fake relay, and scoresheets that
decide what an entry is as hockey-online does (its PR #2020). A scoresheet in which nothing happened goes with the number of the clock's
position; entries of another number wait there; of a game a signed scoresheet had they are superseded up to its place; without the number
it takes everything stored after its place. Every goal is known by the game really played, so the oracle is the scoresheet's own:
scoresheet k holds the goals of game k, whatever the clock believes."""
import pathlib
import shutil
import tempfile
import time

from ho_relay_fakes import FakeRelay, wait_for
from test_horelay_gameinfo_335 import info, team
from test_horelay_restart_anchor import ClockSite

FINAL = ("applied", "merged", "rejected", "superseded")


class Sheet:
    def __init__(self, k: int, place: tuple, taken: dict):
        self.k, self.id, self.place, self.taken = k, f"{k:08x}-0000-4000-8000-000000000000", place, dict(taken)
        self.no, self.rows, self.signed, self.hand, self.merged = None, [], False, False, set()    # ``hand``: kept by hand

    def goes_with(self, number: int | None) -> None:
        """Nothing happened in it yet: the game the clock shows is its game."""
        if not self.rows and not self.hand and number is not None and number not in self.taken:
            self.no = number

    def result(self, key: tuple, row: dict) -> str:
        n = row["body"].get("game")
        if n is None:
            return "superseded" if key <= self.place else self.apply(row)
        if n in self.taken and key <= self.taken[n]:
            return "superseded"
        return self.apply(row) if n == self.no else "waiting"

    def apply(self, row: dict) -> str:
        what = row["type"], row["body"].get("period")
        again = row["type"].startswith("period") and what in self.merged
        self.merged.add(what)
        self.rows.append(row)
        return "merged" if again else "applied"


class Day:
    def __init__(self, number: bool = True, v3: bool = True, fields: str = "A"):
        self.fake = FakeRelay()
        self.fake.v2, self.fake.v3, self.fake.takes_game = True, v3, number
        self.fake._take = lambda room: True                                  # no rate limit
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="cupday"))
        self.site, self.v3, self.rev, self.game = ClockSite(self.tmp, self.fake), v3, 0, 0
        self.links, self.open_, self.sheets = {}, {}, {}
        self.taken, self.mode, self.off, self.goals = {f: {} for f in fields}, {}, set(), {}
        if len(fields) > 1:
            self.site.ok("/api/ho/fields/count", {"count": len(fields)})

    def close(self) -> None:
        self.site.stop()
        self.fake.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def relay(self, f: str = "A"):
        return self.site.fields.relay(f)

    def room(self, f: str = "A"):
        return self.fake.room(self.links[f])

    # ---- the scoresheets
    def pair(self, f: str = "A") -> None:
        self.links[f] = self.site.pair(f)
        self.site.online(f)
        self.name(f)

    def name(self, f: str) -> None:
        """The game info (tk.v3): which scoresheet holds the link."""
        if self.v3 and f in self.open_:
            self.rev += 1
            k = self.open_[f].k
            self.fake.host_game_info(info(self.rev, team(f"H{k}{f}", "H", "#c8102e", "#ffffff"),
                                          team(f"G{k}{f}", "G", "#08255a", "#ffffff"), game=self.open_[f].id), link_id=self.links[f])

    def to(self, mode: str, f: str = "A") -> None:
        self.mode[f] = mode
        self.fake.host_mode(mode, self.links[f])
        if f not in self.off:
            wait_for(lambda: self.relay(f).outbox.get("host_mode") == mode, what=f"mode {mode}")

    def open(self, k: int, f: str = "A") -> None:
        r = self.room(f) if f in self.links else None
        self.open_[f] = self.sheets[k, f] = Sheet(k, (r.epoch, r.last_seq) if r else (0, 0), self.taken[f])
        if r:
            self.to("preparation", f)
            self.name(f)
            self.pump(f)

    def sign(self, f: str = "A") -> None:
        """Signed: what still waits there is refused as Final."""
        self.pump(f)
        sheet, r = self.open_[f], self.room(f)
        sheet.signed = True
        if sheet.no is not None:
            self.taken[f][sheet.no] = (r.epoch, r.last_seq)
        self.to("final", f)
        for row in list(r.entries.values()):
            if row["status"] == "waiting":
                self.fake.host_result(row["id"], "rejected", "final", self.links[f])

    def pump(self, f: str = "A") -> None:
        """The scoresheet takes what is stored for it."""
        sheet = self.open_.get(f)
        if sheet is None or sheet.signed or f not in self.links:
            return
        r = self.room(f)
        sheet.goes_with(r.anchor.get("game") if r.anchor else None)
        for key, row in sorted(r.entries.items()):
            if row["status"] not in FINAL:
                got = sheet.result(key, row)
                if got != row["status"]:
                    self.fake.host_result(row["id"], got, None, self.links[f])

    def drop(self, f: str = "A") -> None:
        self.off.add(f)
        self.fake.offline(self.links[f])
        wait_for(lambda: self.relay(f).status()["state"] != "online")

    def up(self, f: str = "A") -> None:
        self.off.discard(f)
        self.fake.offline(self.links[f], False)
        self.site.online(f)
        wait_for(lambda: self.relay(f).outbox.get("host_mode") == self.mode[f], what="the mode after the outage")

    # ---- the clock
    def number(self) -> int | None:
        return self.site.app.state.journal.on_board()

    def settle(self) -> None:
        end, calm = time.monotonic() + 3, 0
        while calm < 6 and time.monotonic() < end:
            for f in self.links:
                self.pump(f)
            busy = any(e["state"] == "queued" for f in self.links if f not in self.off for e in self.relay(f).outbox.entries())
            calm = 0 if busy else calm + 1
            time.sleep(0.03)

    def new_game(self) -> None:
        self.site.ok("/api/reset")

    def begin(self, game: int) -> None:
        self.game = game
        self.goals.setdefault(game, [])
        self.site.ok("/api/pregame/begin")
        self.site.ok("/api/clock/start")
        time.sleep(0.04)

    def goal(self) -> None:
        def ids() -> list[str]:
            return [e["id"] for e in self.site.app.state.journal.since(0) if e["type"] in ("goal.mark", "goal", "goal.add", "score")]
        before = set(ids())
        self.site.ok("/api/score", {"team": "home", "delta": 1})
        self.goals[self.game] += [i for i in ids() if i not in before]

    def end(self) -> None:
        self.site.c.post("/api/clock/stop", json={})
        self.site.ok("/api/period/end")
        self.site.engine.autosave(force=True)

    def restart(self, resume: bool = True) -> None:
        self.site.engine.autosave(force=True)
        self.site.restart()
        for f in self.links:
            if f not in self.off:
                self.site.online(f)
                wait_for(lambda f=f: self.relay(f).status()["clock_sync"] == "ok")
        if resume:
            self.resume()

    def resume(self) -> None:
        """"Spiel fortsetzen". While a game is on the board GET /api/game/saved names that game's own save and the panel shows
        no card, so no id goes with the request then; the save is made due first, or the autosave's timing decides what it
        names (#484)."""
        self.site.engine.autosave(force=True)
        s = self.site.c.get("/api/game/saved").json()
        self.site.ok("/api/game/restore", {} if s["on_board"] else {"id": s["id"]})

    # ---- the oracle
    def missing(self, k: int, f: str = "A") -> list[int]:
        """Which goals of game k (0: its first) are not on scoresheet k. No goal of another game is there, none twice."""
        self.settle()
        made_of = {e["id"]: e.get("copy_of") for e in self.relay(f).outbox.entries()}
        have = [made_of.get(r["id"]) or r["id"] for r in self.sheets[k, f].rows if r["type"] == "goal.mark"]
        assert len(have) == len(set(have)), "a goal counts twice"
        assert set(have) <= set(self.goals[k]), "a goal of another game"
        return [i for i, g in enumerate(self.goals[k]) if g not in have]

    def has_the_clock(self, f: str = "A") -> bool:
        """The scoresheet follows the clock on the board: not held apart, and starting and stopping it sends its position."""
        def anchors() -> int:
            return sum('"anchor"' in m for m in self.room(f).pi_frames)
        if self.relay(f).status()["apart"]:
            return False
        self.site.c.post("/api/clock/start", json={})
        time.sleep(0.3)
        before = anchors()
        self.site.c.post("/api/clock/stop", json={})
        end = time.monotonic() + 5                       # (a loaded machine takes its time: a wait, not a fixed pause)
        while anchors() == before and time.monotonic() < end:
            time.sleep(0.02)
        self.site.c.post("/api/clock/start", json={})
        return anchors() > before
