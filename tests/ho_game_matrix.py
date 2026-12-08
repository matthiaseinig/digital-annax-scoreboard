"""The next-game ordering matrix (#217) without a network: the real journal and the real relay service and outbox on
the Pi side, a virtual relay per link that answers by the fake relay's rules (tests/ho_relay_fakes.py ``_entry``: nack,
resend, ack, an id stored before acked again as a duplicate) and a virtual session (welcome, mode frames, entries). The
same runner drives this tree (``HoFields``) and v1.5.1 (``HoRelay`` of b6a8c84, run as ``python ho_game_matrix.py
<cases.json>`` with that tree first on the path; ``--legacy <dir>`` writes the data folder a v1.5.1 device leaves).

A case: ``setup`` "one" (field A only) or "two" (A and B, the host events go to A, B's host stays live); ``events`` the
order of the Pi's steps (``end*`` ends the period, ``new*`` is "Neues Spiel" and its first start) and A's host's modes
after the Pi's game 1 started and A stored it; ``online`` A's network ("on"; "off" from then to the end; "mid" off after
the first step until after the third); ``restart`` the Pi restarts after that many steps (None: never); ``link`` the
session: "sync" (one entry at a time, every answer at once), "window" (the real session's window of 4: what the Pi sent
after a step is still on the way when the next step comes, so entries are in flight across a mode change) or "lossy"
(before every step the relay stores what is on the way and the answers are lost with the link; it comes back at once,
after the host's step: pinned entries, duplicate acks, a next game seen at the welcome); ``start`` "live" (A's host
live, the Pi saw it), "null" (A's host live, the Pi's first welcome carried no mode) or "legacy" (the data folder of
v1.5.1 that sent Pi games 1 and 2 into A's host game: its outbox and journal, read by this tree). At the end every link
is online and flushed."""
from __future__ import annotations

import io
import itertools
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V151 = "b6a8c84"
OFFLINE = "http://127.0.0.1:9"
FIELDS = {"one": "A", "two": "AB"}
WINDOW = 4


def rec(ch):
    return {"link_id": ch * 22, "token": ch * 43, "base": OFFLINE, "paired_at": "2026-12-07T10:00:00+00:00", "gen": "a1"}


def next_game(prev, mode):
    return (prev == "final" and mode != "final") or (prev == "live" and mode in ("preparation", "pregame"))


class Host:
    """A link's relay and host (spec 4.2 in the fake relay's order), with the host's game per stored entry."""

    def __init__(self, mode="live"):
        self.epoch = self.last_seq = 0
        self.rows = []                     # dicts: id, type, body, epoch, seq, game (store order)
        self.mode, self.game = mode, 0
        self.seen = []                     # the modes the Pi learned (welcomes and mode frames), in order
        self.det = []                      # the Pi's journal epoch at each next game it detected
        self.wire = []                     # per detected next game: the ids in flight to the relay at that moment
        self.det_game = []                 # per detected next game: the host game it opened
        self.hide = False                  # the next welcome carries no mode
        self.null_view = None              # the first mode the Pi learned without a stored one, and whether the
                                           # rule makes it a next game (Outbox.on_host_mode)

    def set_mode(self, mode):
        if next_game(self.mode, mode):
            self.game += 1
        self.mode = mode

    def state(self):
        return {"epoch": self.epoch, "last_seq": self.last_seq, "rows": self.rows, "mode": self.mode, "game": self.game}

    @classmethod
    def load(cls, d):
        h = cls(d["mode"])
        h.epoch, h.last_seq, h.rows, h.game = d["epoch"], d["last_seq"], d["rows"], d["game"]
        return h

    def entry(self, e):
        same = [r for r in self.rows if r["id"] == e["id"]]
        if e["epoch"] < self.epoch:
            return ("nack", "epoch-stale")
        if e["epoch"] == self.epoch and e["seq"] <= self.last_seq:
            row = next((r for r in self.rows if (r["epoch"], r["seq"]) == (e["epoch"], e["seq"])), None)
            if row and row["id"] == e["id"] and row["body"] == e["body"]:
                return ("ack", row["epoch"], row["seq"])
            return ("nack", "seq-conflict")
        if self.mode == "final":
            return ("nack", "final")
        if e["epoch"] > self.epoch and e["seq"] != 1:
            return ("resend", e["epoch"], 1)
        if e["epoch"] == self.epoch and e["seq"] > self.last_seq + 1:
            return ("resend", self.epoch, self.last_seq + 1)
        if same:
            r = same[0]
            return ("ack", r["epoch"], r["seq"]) if r["body"] == e["body"] else ("nack", "id-conflict")
        self.rows.append({k: e[k] for k in ("id", "type", "body", "epoch", "seq")} | {"game": self.game})
        self.epoch, self.last_seq = e["epoch"], e["seq"]
        return ("ack", e["epoch"], e["seq"])


class Link:
    """The session of one field. ``v151`` uses v1.5.1's reactions to a welcome and a mode frame (sync only)."""

    def __init__(self, relay, host, v151, multi, journal, kind="sync"):
        self.relay, self.host, self.v151, self.multi, self.journal = relay, host, v151, multi, journal
        self.kind = kind
        self.online = False                # the session is up
        self.net = True                    # the network lets it up
        self.wire, self.back, self.inflight = [], [], set()

    # ---- the Pi's session -------------------------------------------------------------------------------------------
    def _mode(self, mode):
        self.host.seen.append(mode)
        ob = self.relay.outbox
        if self.v151:
            if mode not in (None, "final"):
                ob.requeue_final()
            return False
        if mode is not None and ob.get("host_mode") is None and self.host.null_view is None:
            self.host.null_view = self._no_mode_rule(mode) | {"c": self.journal.epoch, "rows": len(self.host.rows)}
        on_the_way = sorted(self.inflight)
        if self.relay._on_host_mode(mode):
            self.host.det.append(self.journal.epoch)
            self.host.wire.append(on_the_way)
            self.host.det_game.append(self.host.game)
            self.inflight.clear()
            return True
        return False

    def _no_mode_rule(self, mode):
        """Without a stored mode: refusals as Final mean Final (any other mode is the next game); else the mode is only
        stored, whatever the entries say (v1.5.1's behaviour)."""
        es = self.relay.outbox.entries()
        final = any(e["state"] == "refused" and e["code"] == "final" for e in es)
        return {"mode": mode, "detect": final and mode != "final"}

    def connect(self):
        self.online, self.net = True, True
        self.wire, self.back, self.inflight = [], [], set()
        self.relay.outbox.on_welcome(self.host.epoch, self.host.last_seq, 2)
        self._mode(None if self.host.hide else self.host.mode)
        self.host.hide = False
        self.settle()

    def down(self, keep_net=True):
        """The link drops: frames on the way are lost, so are the answers."""
        self.online, self.net = False, keep_net and self.net
        self.wire, self.back, self.inflight = [], [], set()

    def send(self):
        ob = self.relay.outbox
        if not self.v151 and self.multi():
            v2 = frozenset(e["type"] for e in ob.queued() if e["type"] not in ("period.start", "period.end"))
            ob.refuse_types(v2, "multi-field")
        window = 1 if self.kind == "sync" else WINDOW
        for e in ob.queued():
            if len(self.inflight) >= window:
                return
            if e["id"] in self.inflight:
                continue
            cur = ob.entry(e["id"])                       # the sender re-reads each entry right before framing it
            if cur is None or cur["state"] != "queued":
                continue
            self.inflight.add(e["id"])
            self.wire.append(cur)

    def relay_all(self):
        for e in self.wire:
            self.back.append(("entry", e["id"], self.host.entry(e)))
        self.wire = []

    def recv(self):
        ob = self.relay.outbox
        while self.back:
            m = self.back.pop(0)
            if m[0] == "mode":
                self._mode(m[1])
                continue
            eid, a = m[1], m[2]
            if a[0] == "ack":
                ob.on_ack(eid, a[1], a[2], 1)
                self.inflight.discard(eid)
            elif a[0] == "nack":
                ob.on_nack(eid, a[1])
                if a[1] in ("epoch-stale", "seq-conflict"):
                    self.inflight.clear()
                else:
                    self.inflight.discard(eid)
            else:
                ob.on_resend(a[1], a[2])
                self.inflight.clear()

    def settle(self):
        for _ in range(400):
            if not self.online:
                return
            self.send()
            if not self.wire and not self.back:
                return
            self.relay_all()
            self.recv()
        raise AssertionError("the session never settles")

    # ---- the case's steps -------------------------------------------------------------------------------------------
    def lose_answers(self):
        """"lossy": what is on the way is stored, its answers are lost with the link."""
        if self.kind == "lossy" and self.online:
            self.relay_all()
            self.down()

    def before_pi_step(self):
        self.lose_answers()
        if self.kind == "lossy" and self.net and not self.online:
            self.connect()
        if self.kind == "window" and self.online:
            self.relay_all()
            self.recv()

    def after_pi_step(self):
        if self.kind == "sync":
            self.settle()
        elif self.online:
            self.send()                                   # on the way while the next step comes

    def mode(self, mode):
        self.lose_answers()
        self.host.set_mode(mode)
        if self.online:
            self.back.append(("mode", mode))              # the host's mode, then what was in flight reaches the relay
            self.relay_all()
            self.recv()
            if self.kind == "sync":
                self.settle()
            else:
                self.send()
        elif self.kind == "lossy" and self.net:
            self.connect()


class Pi:
    def __init__(self, data, v151):
        from stadionuhr.config import Config
        from stadionuhr.journal import Journal, attach
        from stadionuhr.state import Scoreboard
        self.data, self.v151 = data, v151
        self.b = Scoreboard()
        self.j = Journal(data, wall=lambda: 1_795_543_261.5)
        attach(self.b, self.j)
        self.taken = []
        self.j.listeners.append(self.taken.append)
        self.Config = Config

    def boot(self, fields):
        if self.v151:
            from stadionuhr.horelay.service import HoRelay
            r = HoRelay(self.Config(self.data), self.data, board=self.b, base=OFFLINE)
            r.attach_journal(self.j)
            return {"A": r}, (lambda: False)
        from stadionuhr.horelay.fields import HoFields
        hf = HoFields(self.Config(self.data), self.data, board=self.b, wallclock=None,
                      clock_running=lambda: self.b.clock.running, offer_link_active=lambda: False,
                      relay_kw={"base": OFFLINE})
        hf.attach_journal(self.j)
        return {f: hf.relay(f) for f in fields}, hf.multi

    def unhook(self, relays):
        for r in relays.values():
            if r._on_journal in self.j.listeners:
                self.j.listeners.remove(r._on_journal)

    def step(self, ev):
        b = self.b
        if ev.startswith("end"):
            if b.clock.running:
                b.stop_clock()
            b.end_period()
        elif ev.startswith("new"):
            if b.clock.running:
                b.stop_clock()
            b.reset()
            b.begin_game()
            b.start_clock()


def _journal_rows(journal_dir):
    """The relay entries of every journal file in the data folder, in order (a legacy start's history)."""
    from stadionuhr.journal import relay_entry
    out = []
    for f in sorted(journal_dir.glob("*.jsonl"), key=lambda f: int(f.stem) if f.stem.isdigit() else 0):
        for line in f.read_text().splitlines():
            e = json.loads(line)
            if relay_entry(e) is not None:
                out.append(e)
    return out


def make_legacy(dest):
    """v1.5.1 (this module run with b6a8c84 first on the path): field A's host live stores Pi game 1 (start, end) and,
    after the Pi's "Neues Spiel", Pi game 2's start in one host game. The data folder and the host as JSON."""
    dest = Path(dest)
    pi = Pi(dest, True)
    pi.Config(dest).set("ho_relay", rec("A"))
    host = Host()
    relays, multi = pi.boot("A")
    link = Link(relays["A"], host, True, multi, pi.j)
    link.connect()
    for ev in ("start", "end1", "new"):
        if ev == "start":
            pi.b.begin_game()
            pi.b.start_clock()
        else:
            pi.step(ev)
        link.settle()
    pi.unhook(relays)
    (dest / "host.json").write_text(json.dumps(host.state()))


def v151_tree(tmp: Path) -> Path | None:
    """v1.5.1's stadionuhr package: from git, else from STADIONUHR_V151_TREE (a VM without the history)."""
    dest = tmp / "v151"
    try:
        raw = subprocess.run(["git", "-C", str(ROOT), "archive", V151, "stadionuhr"], capture_output=True,
                             check=True, timeout=60).stdout
        dest.mkdir()
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            t.extractall(dest, filter="data")
        return dest
    except (OSError, subprocess.SubprocessError):
        env = os.environ.get("STADIONUHR_V151_TREE")
        return Path(env) if env and (Path(env) / "stadionuhr").is_dir() else None


def v151_run(tree: Path, *args: str) -> subprocess.Popen:
    """This module under v1.5.1 (its tree first on the path)."""
    env = {**os.environ, "PYTHONPATH": str(tree)}
    return subprocess.Popen([sys.executable, str(ROOT / "tests" / "ho_game_matrix.py"), *args], cwd=tree, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def legacy_folder(tmp: Path) -> Path:
    """The data folder v1.5.1 leaves (``make_legacy``), written by b6a8c84's own code."""
    tree = v151_tree(tmp)
    if tree is None:
        import pytest
        pytest.skip(f"v1.5.1 ({V151}) not reachable: no git history here; set STADIONUHR_V151_TREE to a v1.5.1 tree")
    proc = v151_run(tree, "--legacy", str(tmp / "data"))
    _, err = proc.communicate(timeout=120)
    assert proc.returncode == 0, err.decode()[-2000:]
    return tmp / "data"


def run_case(case, root, legacy=None):
    """One case in a fresh data folder: what each link's host stored, the journal's relay entries, the outbox ids."""
    from stadionuhr.journal import relay_entry
    v151 = case.get("v151", False)
    start, kind = case.get("start", "live"), case.get("link", "sync")
    data = Path(tempfile.mkdtemp(dir=root))
    fields = FIELDS[case["setup"]]
    history = []
    if start == "legacy":
        shutil.copytree(legacy, data, dirs_exist_ok=True)
        history = _journal_rows(data / "journal")
    pi = Pi(data, v151)
    cfg = pi.Config(data)
    hosts = {f: Host() for f in fields}
    for f in fields:
        if not (start == "legacy" and f == "A"):
            cfg.set({"A": "ho_relay", "B": "ho_relay_b"}[f], rec(f))
    legacy_x = None
    if start == "legacy":
        hosts["A"] = Host.load(json.loads((data / "host.json").read_text()))
        got = {r["id"] for r in hosts["A"].rows}
        legacy_x = max(e["epoch"] for e in history if e["id"] in got)      # the latest Pi game v1.5.1 sent
    if len(fields) > 1:
        cfg.set("ho_fields", {"count": len(fields)})
    relays, multi = pi.boot(fields)
    links = {f: Link(relays[f], hosts[f], v151, multi, pi.j, kind) for f in fields}
    if start == "null":
        hosts["A"].hide = True
    if case["online"] == "off" and start == "legacy":
        links["A"].down(keep_net=False)
    else:
        for ln in links.values():
            ln.connect()
    pi.b.begin_game()                                  # legacy: the board again where the journal stands (no entry)
    pi.b.start_clock()
    for ln in links.values():
        ln.settle()
    if case["online"] == "off":
        links["A"].down(keep_net=False)
    for i, ev in enumerate(case["events"], 1):
        if ev in ("final", "pregame", "live"):
            links["A"].mode(ev)
        else:
            for ln in links.values():
                ln.before_pi_step()
            pi.step(ev)
            for ln in links.values():
                ln.after_pi_step()
        if case["online"] == "mid" and i == 1:
            links["A"].down(keep_net=False)
        if case["online"] == "mid" and i == 3:
            links["A"].connect()
        if case["restart"] == i:
            net = {f: ln.net for f, ln in links.items()}
            pi.unhook(relays)
            relays, multi = pi.boot(fields)
            links = {f: Link(relays[f], hosts[f], v151, multi, pi.j, kind) for f in fields}
            for f, ln in links.items():
                if net[f]:
                    ln.connect()
                else:
                    ln.down(keep_net=False)
    for ln in links.values():
        ln.connect()
    journal = [{"id": e["id"], "jepoch": e["epoch"], "type": r["type"], "period": r["body"].get("period")}
               for e, r in ((e, relay_entry(e)) for e in history + pi.taken) if r is not None]
    out = {"journal": journal, "fields": {}, "legacy_x": legacy_x}
    for f, ln in links.items():
        ob = ln.relay.outbox
        seen = hosts[f].seen
        detectable = sum(1 for a, b in itertools.pairwise(seen) if next_game(a, b))
        out["fields"][f] = {"rows": hosts[f].rows, "game": hosts[f].game, "det": hosts[f].det,
                            "wire": hosts[f].wire, "det_game": hosts[f].det_game, "seen": seen,
                            "null_view": hosts[f].null_view,
                            "blind": detectable < hosts[f].game and len(hosts[f].det) < hosts[f].game,
                            "ids": [e["id"] for e in ob.entries()],
                            "copies": {e["id"]: e["copy_of"] for e in ob.entries() if e.get("copy_of")}}
    pi.unhook(relays)
    return out


def interleave(pi_steps, host_steps):
    out = []
    n = len(pi_steps) + len(host_steps)
    for pos in itertools.combinations(range(n), len(host_steps)):
        hs, ps, seq = iter(host_steps), iter(pi_steps), []
        for k in range(n):
            seq.append(next(hs) if k in pos else next(ps))
        out.append(tuple(seq))
    return out


def orders():
    """The steps after the Pi's game 1 started: the Pi's (end1 optional, new, end2) and A's host's, interleaved."""
    return [o for pi_steps in (("end1", "new", "end2"), ("new", "end2"))
            for host_steps in (("final", "pregame"), ("final", "live"), ("pregame",))
            for o in interleave(pi_steps, host_steps)]


def second_rounds():
    """A second next game after the first: the host live again, then Final and pregame (or pregame), the Pi's next game
    and its end interleaved."""
    return [o for host_steps in (("live", "final", "pregame"), ("live", "pregame"))
            for o in interleave(("new3", "end3"), host_steps)]


NETWORK = [(on, r) for on in ("on", "off") for r in (None, 1, 2, 3, 4)] + [("mid", None), ("mid", 2), ("mid", 4)]


def cases(setups=("two", "one")):
    """The base matrix: sync link, host live from the start, one next game (the v1.5.1 comparison runs these)."""
    return [{"setup": s, "events": list(o), "online": on, "restart": r}
            for s in setups for o in orders() for on, r in NETWORK if r is None or r < len(o)]


def more_cases():
    """The windowed and lossy session, two next games in a row, the v1.5.1 data folder and a start without a mode."""
    out = []
    for link in ("window", "lossy"):
        out += [{"setup": s, "events": list(o), "online": on, "restart": r, "link": link}
                for s in ("one", "two") for o in orders() for on, r in (("on", None), ("on", 2), ("mid", None))]
    firsts = [o for o in orders() if o[-1] in ("pregame", "live") and "end1" in o]
    out += [{"setup": "one", "events": list(a + b), "online": on, "restart": r, "link": link}
            for a in firsts for b in second_rounds()
            for on, r, link in (("on", None, "sync"), ("on", None, "lossy"), ("on", 6, "sync"))]
    out += [{"setup": "one", "events": list(o), "online": on, "restart": r, "start": "legacy"}
            for o in orders() for on, r in NETWORK if r is None or r < len(o)]
    out += [{"setup": s, "events": list(o), "online": on, "restart": r, "start": "null"}
            for s in ("one", "two") for o in orders() for on, r in (("on", None), ("on", 2), ("mid", None))]
    out += [{"setup": "one", "events": list(a + b), "online": "on", "restart": None, "start": start}
            for start in ("null", "legacy") for a in firsts for b in second_rounds()]
    return out


if __name__ == "__main__":
    if sys.argv[1] == "--legacy":                              # v1.5.1: its data folder for the legacy start
        make_legacy(sys.argv[2])
    else:                                                      # v1.5.1: run the cases of the file, print the result
        todo = json.loads(Path(sys.argv[1]).read_text())
        with tempfile.TemporaryDirectory() as root:
            print(json.dumps([run_case({**c, "v151": True}, root) for c in todo]))
