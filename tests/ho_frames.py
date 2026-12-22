"""Every byte the StadionUhr sends to the relay over a whole game, in virtual time (#419): the real journal, scoreboard, relay
service, outbox and session on one event loop whose clock jumps from timer to timer, against the room of
ho_relay_fakes.py over an in-memory socket. Time, ids and tokens are the same in every run, so two trees that send the
same frames write the same file: ``python ho_frames.py <out.json> <cases.json>`` with the tree to record first on the path
(this one, or v1.9.7 from ``tree_of``). ``<out.json> --backlog <data> <link> <token> <base>``: the data folder of a clock that was
offline over two games (``backlog``).

A case: ``version`` 1 to 3 (the relay's newest protocol), ``fields`` "A" or "ABC", ``takes_game`` (the relay takes the game
number). The day: a game with goals, penalties, a correction, a time-out, a goalkeeper change, a goal taken back, a clock that is
set, a period that runs out and two that are ended, a lost frame, a refused anchor, an entry dropped for the rate, a
link that drops with a backlog and a restart of the clock; the kept link's next scoresheet; "Neues Spiel" pressed twice at
0:00; an outage over two games; "Stadionuhr trennen".

``story`` "evening" (#433): "Neues Spiel" by accident and "Spiel fortsetzen", with entries in between, also during an outage and
before the kept link's next scoresheet; a restart after the end of a game and the next one begun on the fresh board.
"practice" (#441): a practice between two games, with a reconnect and the host's next scoresheet in the middle of it."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import random
import secrets
import selectors
import subprocess
import sys
import tarfile
import tempfile
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
V197 = "fa3f94c"                       # stadionuhr/ as released in 1.9.7
WALL0 = 1_795_543_261.5                # the wall clock at monotonic 0
LAG_S = 0.02                           # one way to the relay
CASES = [{"version": v, "fields": f} for f in ("A", "ABC") for v in (1, 2, 3)]


def tree_of(tmp: Path) -> Path | None:
    """v1.9.7's stadionuhr package: from git, else from STADIONUHR_V197_TREE (a machine without the history)."""
    dest = tmp / "v197"
    try:
        raw = subprocess.run(["git", "-C", str(ROOT), "archive", V197, "stadionuhr"], capture_output=True, check=True,
                             timeout=60).stdout
        dest.mkdir()
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            t.extractall(dest, filter="data")
        return dest
    except (OSError, subprocess.SubprocessError):
        env = os.environ.get("STADIONUHR_V197_TREE")
        return Path(env) if env and (Path(env) / "stadionuhr").is_dir() else None


def start(tree: Path, out: Path, *args: str) -> subprocess.Popen:
    """This module under ``tree``."""
    env = {**os.environ, "PYTHONPATH": str(tree), "TZ": "UTC", "PYTHONHASHSEED": "0"}
    return subprocess.Popen([sys.executable, str(ROOT / "tests" / "ho_frames.py"), str(out), *args], cwd=tree, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def finish(proc: subprocess.Popen, out: Path):
    _, err = proc.communicate(timeout=300)
    assert proc.returncode == 0, err.decode()[-3000:]
    return json.loads(out.read_text())


def both(v197: Path, tmp: Path, cases: list[dict]) -> tuple[list[dict], list[dict]]:
    """``cases`` recorded with v1.9.7 and with this tree."""
    (tmp / "cases.json").write_text(json.dumps(cases))
    runs = [(start(tree, tmp / f"{i}.out", str(tmp / "cases.json")), tmp / f"{i}.out") for i, tree in enumerate((v197, ROOT))]
    old, new = (finish(proc, out) for proc, out in runs)
    return old, new


# ---- the virtual machine --------------------------------------------------------------------------------------------------
class Clock:
    now = 5.0                          # a clock that has just booted


def install() -> None:
    """Before stadionuhr is imported (defaults bind ``time.monotonic``): virtual time and seeded randomness."""
    rnd = random.Random(419)
    time.monotonic = lambda: Clock.now
    time.time = lambda: WALL0 + Clock.now
    secrets.randbits = rnd.getrandbits
    secrets.choice = rnd.choice
    secrets.token_hex = lambda n=16: rnd.randbytes(n).hex()
    secrets.token_urlsafe = lambda n=32: "".join(rnd.choices("ABCDEFGHJKMNPQRSTVWXYZabcdefgh0123456789-_", k=n * 4 // 3 + 1))


class Jump(selectors.DefaultSelector):
    """Nothing to read: the clock jumps to the loop's next timer."""

    def select(self, timeout=None):
        ready = super().select(0)
        if ready or timeout == 0:
            return ready
        if timeout is None:
            raise RuntimeError("nothing is scheduled any more")
        Clock.now += max(timeout, 1e-6)
        return []


class End:
    """One end of an in-memory socket, as the Pi's session and the fake relay's room use it. Frames arrive in the order they
    were sent (``way``: timers of one instant have none)."""

    def __init__(self):
        self.q: asyncio.Queue = asyncio.Queue()
        self.way: deque = deque()              # on the way to this end
        self.peer: End = self
        self.close_code: int | None = None

    async def send(self, text: str) -> None:
        if self.close_code is not None:
            raise ConnectionError("closed")
        self.peer.way.append(text)
        asyncio.get_running_loop().call_later(LAG_S, self.peer._arrive)

    async def close(self, code: int = 1000, _reason: str = "") -> None:
        if self.close_code is None:
            self._over(code)
            asyncio.get_running_loop().call_later(LAG_S, self.peer._over, code)

    def _arrive(self) -> None:
        self.q.put_nowait(self.way.popleft())

    def _over(self, code: int) -> None:
        if self.close_code is None:
            self.close_code = code
            self.q.put_nowait(None)

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        m = await self.q.get()
        if m is None:
            raise StopAsyncIteration
        return m


def virtual_relay(version: int, takes_game: bool):
    from ho_relay_fakes import FakeRelay

    class VirtualRelay(FakeRelay):
        def __init__(self):
            self._fresh(123_456)
            self.version, self.takes_game, self.tasks = version, takes_game, []

        def post(self, _url, body, _timeout):
            from stadionuhr.horelay.service import HttpAnswer
            lid = self.codes.pop(json.loads(body)["code"])
            token = secrets.token_urlsafe(32)[:43]
            self.rooms[lid].pi_hash = hashlib.sha256(token.encode()).hexdigest()
            return HttpAnswer(200, {}, json.dumps({"linkId": lid, "piToken": token, "wsPath": f"/api/tk/v1/links/{lid}/ws",
                                                   "serverNow": self.now_ms()}).encode())

        async def connect(self, url, token):
            await asyncio.sleep(LAG_S)
            path = url.split("127.0.0.1:9", 1)[1]
            if path.split("/")[5] in self.refuse_links:
                raise ConnectionError("offline")
            pi, room = End(), End()
            pi.peer, room.peer = room, pi
            room.request = SimpleNamespace(path=path, headers={"Authorization": f"Bearer {token}"})
            room.subprotocol = f"tk.v{self.version}"
            self.tasks.append(asyncio.get_running_loop().create_task(self._ws_handler(room)))
            return pi

        async def net(self, lid, up):
            if up:
                self.refuse_links.discard(lid)
                return
            self.refuse_links.add(lid)
            if self.rooms[lid].pi_socket is not None:
                await self.rooms[lid].pi_socket.close(1011)
    return VirtualRelay()


class Site:
    def __init__(self, data: Path, case: dict):
        from stadionuhr.journal import Journal, attach, relay_entry
        from stadionuhr.state import Scoreboard
        self.data, self.case = data, case
        self.relay = virtual_relay(case["version"], case.get("takes_game", False))
        self.written: list[dict] = []                      # every journal entry the relay takes: id, epoch

        def board():
            self.b = Scoreboard()
            self.j = Journal(data, wall_ok=lambda: True)
            attach(self.b, self.j)
            self.j.listeners.append(lambda e: self.written.append({"id": e["id"], "epoch": e["epoch"], "type": e["type"]})
                                    if relay_entry(e) is not None else None)
        self.board = board
        board()
        self.epochs = [[Clock.now, self.j.epoch]]          # when the journal's epoch changed
        self.practices: list[list] = []                    # [epoch, from, to] of every practice
        self.mains: list = []
        self.links: dict[str, str] = {}
        self.boot()

    def boot(self):
        from stadionuhr.config import Config
        from stadionuhr.horelay.fields import HoFields
        self.hf = HoFields(Config(self.data), self.data, board=self.b, wallclock=None,
                           clock_running=lambda: self.b.clock.running,
                           relay_kw={"base": "http://127.0.0.1:9", "http_post": self.relay.post,
                                     "ws_connect": self.relay.connect})
        self.hf.attach_journal(self.j)
        self.run()

    def run(self):
        """What HoRelay's thread does, on this loop."""
        loop = asyncio.get_running_loop()
        self.mains = [loop.create_task(self.hf.relay(f)._main()) for f in self.case["fields"] if self.hf.relay(f).paired]

    async def restart(self, fresh_board: bool = False):
        for f in self.case["fields"]:
            r = self.hf.relay(f)
            if r._on_journal in self.j.listeners:
                self.j.listeners.remove(r._on_journal)
            r._stop.set()
        await asyncio.gather(*self.mains, return_exceptions=True)
        if fresh_board:                        # the whole server, nothing to resume
            self.board()
            if hasattr(self.j, "leave"):
                self.j.leave()
        self.boot()

    def new_game(self):
        self.b.reset()
        self.epochs.append([Clock.now, self.j.epoch])

    def room(self, f="A"):
        return self.relay.rooms[self.links[f]]

    async def mode(self, mode):
        for f in self.case["fields"]:
            await self.relay._mode(self.room(f), mode)

    async def net(self, up):
        for f in self.case["fields"]:
            await self.relay.net(self.links[f], up)


async def linked(s: Site) -> tuple[dict, asyncio.Task]:
    """The fields paired, the board ticking."""
    async def tick():
        while True:
            await asyncio.sleep(0.05)
            s.b.tick(time.monotonic())
            s.b.drain_events()
    ticker = asyncio.get_running_loop().create_task(tick())
    s.hf.set_count(len(s.case["fields"]))
    for f in s.case["fields"]:
        lid, code = s.relay.create_link()
        s.links[f] = lid
        s.hf.pair(f, code)
    s.run()
    rooms = {f: s.room(f) for f in s.case["fields"]}
    await asyncio.sleep(8)
    await s.mode("pregame")
    await s.mode("live")
    return rooms, ticker


async def over(s: Site, rooms: dict, ticker: asyncio.Task) -> None:
    """The links ended, and what there is to compare."""
    for f in s.case["fields"]:
        s.hf.relay(f).unpair(0.0)
    await asyncio.sleep(3)
    ticker.cancel()
    s.frames = {f: r.pi_frames for f, r in rooms.items()}
    s.stored = {f: [{"id": v["id"], "type": v["type"], "body": v["body"], "epoch": k[0], "seq": k[1]}
                    for k, v in r.entries.items()] for f, r in rooms.items()}
    s.refused = {f: [m for m in r.pi_sent if m["t"] == "nack" and m["code"] == "invalid"
                     or m["t"] == "error" and m["code"] != "rate"] for f, r in rooms.items()}
    s.copies = {f: {e["id"]: e["copy_of"] for e in s.hf.relay(f).outbox.entries() if e.get("copy_of")} for f in rooms}


def play(s: Site) -> None:
    if s.b.pregame_active:
        s.b.begin_game()
    if s.b.phase == "intermission":
        s.b.next_period()
    if not s.b.clock.running:
        s.b.start_clock()


def halt(s: Site) -> None:
    if s.b.clock.running:
        s.b.stop_clock()


async def evening(s: Site) -> None:
    wait = asyncio.sleep
    rooms, ticker = await linked(s)
    play(s)
    await wait(20)
    s.b.goal("home")
    s.b.add_penalty("guest", 2, number=17)
    await wait(2)
    save = s.b.export_state()
    s.new_game()                                            # by accident, and played on it
    play(s)
    await wait(4)
    s.b.goal("guest")
    await wait(2)
    s.b.import_state(save)
    await wait(1)
    play(s)
    s.b.goal("home")
    await wait(5)
    halt(s)
    s.b.end_period()
    await wait(2)
    play(s)
    await wait(3)
    await s.net(False)
    s.b.goal("home")
    save = s.b.export_state()
    await wait(1)
    s.new_game()
    play(s)
    s.b.goal("guest")
    await wait(1)
    s.b.import_state(save)
    play(s)
    s.b.goal("home")
    await wait(1)
    await s.net(True)
    await wait(20)
    await s.mode("final")                                    # the next scoresheet, the clock still on the resumed game
    halt(s)
    s.b.end_period()
    await wait(3)
    await s.mode("pregame")
    await wait(3)
    play(s)
    s.b.goal("guest")
    await wait(5)
    s.new_game()
    await wait(2)
    play(s)
    s.b.goal("home")
    await wait(3)
    halt(s)
    s.b.end_game()
    await wait(3)
    await s.restart(fresh_board=True)                        # the next game without "Neues Spiel", in the same epoch
    await wait(8)
    play(s)
    await wait(3)
    s.b.goal("guest")
    await wait(3)
    await s.mode("live")
    await s.mode("final")
    await s.mode("pregame")
    await wait(3)
    s.b.goal("guest")
    halt(s)
    s.b.end_period()
    await wait(8)
    s.new_game()
    play(s)
    await wait(8)
    await over(s, rooms, ticker)


async def practice(s: Site) -> None:
    wait = asyncio.sleep
    rooms, ticker = await linked(s)
    play(s)
    await wait(9)
    s.b.goal("home")
    halt(s)
    await wait(3)
    for _ in range(2):
        s.new_game()
        since = Clock.now
        with s.b.lock:
            s.j.new_game(test="practice")
        play(s)
        await wait(4)
        s.b.goal("guest")
        s.b.add_penalty("home", 2)
        await s.net(False)
        await wait(3)
        await s.net(True)
        await wait(6)
        await s.mode("final")
        await s.mode("pregame")
        await s.mode("live")
        await wait(2)
        halt(s)
        s.b.end_period()
        await wait(3)
        s.practices.append([s.j.epoch, since, Clock.now])
        s.new_game()
        await wait(3)
        play(s)
        await wait(4)
        s.b.goal("home")
        halt(s)
        await wait(4)
    await over(s, rooms, ticker)


async def day(s: Site) -> None:
    wait, b = asyncio.sleep, s.b
    rooms, ticker = await linked(s)

    def jump(seconds):                                      # "Uhr stellen" on the stopped clock
        b.set_clock_display(b.clock.period_length - seconds if b.clock.count_down else seconds)

    # game 1
    b.begin_game()
    b.start_clock()
    await wait(31.4)
    b.goal("home")
    b.add_penalty("guest", 2, number=17)
    await wait(3)
    b.edit_penalty("guest", 0, number=18, set_number=True)
    if not b.clock.running:
        b.start_clock()
    await wait(10)
    b.goal("home")
    s.room().drop_next = {"entry"}                          # a frame lost on the way: the ack timeout repairs it
    b.goal("home", -1)
    await wait(12)
    b.call_timeout("home")
    if not b.clock.running:
        b.start_clock()
    s.room().refuse_anchors = 1
    await wait(2)
    with b.lock:
        s.j.append(b, "goalie.change", {"team": "guest", "action": "empty", "number": None})
    b.stop_clock()
    await wait(1)
    jump(1190)
    await wait(1)
    b.start_clock()
    await wait(15)                                          # the period runs out
    b.next_period()
    b.start_clock()
    await wait(20)
    await s.net(False)                                      # an outage: a backlog of more than the window of 4
    for _ in range(3):
        b.add_penalty("home", 2)
        b.goal("guest")
        await wait(2)
    b.stop_clock()
    b.end_period()
    await wait(5)
    await s.net(True)
    await wait(15)
    b.next_period()
    b.start_clock()
    await wait(7)
    await s.restart()
    await wait(9)
    b.stop_clock()
    b.end_period()
    await wait(3)
    # the next scoresheet takes the link over, the clock pressed "Neues Spiel" before it
    await s.mode("final")
    s.new_game()
    await wait(2)
    b.begin_game()
    b.start_clock()
    await wait(5)
    await s.mode("pregame")
    await s.mode("live")
    await wait(10)
    # an entry the relay keeps dropping for the rate, then the next game; "Neues Spiel" again at 0:00
    b.goal("guest")
    last = [e for e in s.written if e["type"] in ("goal.mark", "period.start")][-1]["id"]
    s.room().rate_ids.add(last)
    b.add_penalty("guest", 5, number=4)
    if b.clock.running:
        b.stop_clock()
    await wait(4)
    s.new_game()
    await wait(4)
    s.new_game()
    await wait(4)
    b.begin_game()
    b.start_clock()
    await wait(4)
    s.room().rate_ids.clear()
    await wait(10)
    # an outage over two games
    await s.net(False)
    b.goal("home")
    if b.clock.running:
        b.stop_clock()
    b.end_period()
    await wait(3)
    s.new_game()
    b.begin_game()
    b.start_clock()
    await wait(6)
    b.goal("guest")
    await wait(1)
    await s.net(True)
    await wait(25)
    if b.clock.running:
        b.stop_clock()
    b.end_period()
    await wait(8)
    await over(s, rooms, ticker)


def backlog(data: Path, link_id: str, token: str, base: str) -> dict:
    """What a clock offline over two games leaves on its card: the start, a goal and the end of one, the start and a goal of the
    next, nothing sent. In real time; the folder is read by another version."""
    from stadionuhr.config import Config
    from stadionuhr.horelay.fields import HoFields
    from stadionuhr.journal import Journal, attach
    from stadionuhr.state import Scoreboard
    b, j = Scoreboard(), Journal(data)
    attach(b, j)
    config = Config(data)
    config.set("ho_relay", {"link_id": link_id, "token": token, "base": base, "paired_at": "2026-12-20T10:00:00+00:00",
                            "gen": "a1"})
    hf = HoFields(config, data, board=b, wallclock=None, clock_running=lambda: b.clock.running, relay_kw={"base": base})
    hf.relay("A").outbox.set_journal_mark(*j.mark())
    hf.attach_journal(j)
    for n in (1, 2):
        b.begin_game()
        b.start_clock()
        b.goal("home")
        if n == 1:
            if b.clock.running:
                b.stop_clock()
            b.end_period()
            b.reset()
    return {"epoch": j.epoch}


def record(case: dict) -> dict:
    """One case on a fresh data folder: per field every frame the Pi sent, what the relay stored and refused, and what is
    true: the journal's entries with their epoch, and when the epoch changed."""
    Clock.now = 5.0

    async def main(root):
        s = Site(Path(root), case)
        await {"evening": evening, "practice": practice}.get(case.get("story"), day)(s)
        return {"practices": s.practices, "frames": s.frames, "stored": s.stored, "refused": s.refused, "copies": s.copies, "written": s.written,
                "epochs": s.epochs}
    loop = asyncio.SelectorEventLoop(Jump())
    with tempfile.TemporaryDirectory() as root:
        try:
            return loop.run_until_complete(main(root))
        finally:
            for t in asyncio.all_tasks(loop):
                t.cancel()
            loop.run_until_complete(asyncio.sleep(0))
            loop.close()


if __name__ == "__main__":
    if sys.argv[2] == "--backlog":
        result = backlog(Path(sys.argv[3]), *sys.argv[4:])
    else:
        install()
        result = [record(c) for c in json.loads(Path(sys.argv[2]).read_text())]
    import stadionuhr
    assert Path(stadionuhr.__file__).parent.parent.samefile(os.environ["PYTHONPATH"]), "another tree than the one asked for"
    Path(sys.argv[1]).write_text(json.dumps(result))
