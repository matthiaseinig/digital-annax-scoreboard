"""Outbox sequences in phases, each phase in its own build: one build writes the outbox file, another reads it on (#523, D19: an upgrade
from 1.9.9 while ``reopen`` holds, and a rollback to 1.9.9 and back). The outbox alone, the relay's and the host's answers by hand.

``python tests/ho_outbox_phases.py <sequence> <phase> <path> <numbered>`` runs a phase with the tree first on the path (``run``); this
build runs it in the test's process (``here``). Between phases the journal's seqs and the relay's place stay next to the file
(``.meta``); every phase but the first reconnects (a welcome at the relay's place). Only the Outbox API 1.9.9 has."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V199 = "d0ccb5a5"                      # VERSION 1.9.9, the public release (stadionuhr/ as released)
PEN = {"period": 1, "gs": 6, "team": "home", "kind": "2", "number": 4, "queued": False}


def v199_tree(tmp: Path) -> Path | None:
    """1.9.9's stadionuhr package: from git, else from STADIONUHR_V199_TREE (a machine without the history)."""
    dest = tmp / "v199"
    try:
        raw = subprocess.run(["git", "-C", str(ROOT), "archive", V199, "stadionuhr"], capture_output=True, check=True,
                             timeout=60).stdout
        dest.mkdir()
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            t.extractall(dest, filter="data")
        return dest
    except (OSError, subprocess.SubprocessError):
        env = os.environ.get("STADIONUHR_V199_TREE")
        return Path(env) if env and (Path(env) / "stadionuhr").is_dir() else None


def run(tree: Path, seq: str, phase: str, path: Path, numbered: bool) -> dict:
    """The phase under the build in ``tree``."""
    env = {**os.environ, "PYTHONPATH": str(tree)}
    p = subprocess.run([sys.executable, str(Path(__file__).resolve()), seq, phase, str(path), "1" if numbered else "0"], cwd=tree,
                       env=env, capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr.decode()[-3000:]
    return json.loads(p.stdout.decode().strip().splitlines()[-1])


def here(seq: str, phase: str, path: Path, numbered: bool) -> dict:
    """The phase under this build."""
    return SEQUENCES[seq][phase](_Clock(path, numbered, phase))


def board(c, now=None, frames=(), top=None, blank=False, held=False):
    """HoRelay._pi_game."""
    now = c if now is None else now
    return c, list(frames), now, max(c, now) if top is None else top, blank, held


def goal(gs=8):
    return {"period": 1, "gs": gs, "team": "home", "ends": None}


class _Clock:
    def __init__(self, path: Path, numbered: bool, phase: str):
        from stadionuhr.horelay.outbox import Outbox
        self.path, self.ob = Path(path), Outbox(path)
        meta = Path(f"{path}.meta")
        if phase == "1":
            self.seq, self.relay = {}, [1, 0]
            self.ob.set_game_journal(1, 1)
            self.ob.on_welcome(0, 0, 2, numbered)
            self.ob.on_host_mode("live", pi_game=board(1))
        else:
            m = json.loads(meta.read_text())
            self.seq, self.relay = {int(a): b for a, b in m["seq"].items()}, m["relay"]
            self.ob.on_welcome(self.ob.get("relay_epoch"), self.ob.get("relay_last"), 2, numbered)
        self.meta = meta

    def put(self, type_, body, epoch=1, number=None):
        from stadionuhr.horelay.ulid import new_entry_id
        self.seq[epoch] = self.seq.get(epoch, 0) + 1
        return self.ob.append(new_entry_id(), type_, body, journal=(epoch, self.seq[epoch]), number=number)

    def store(self, e, result=None, code=None):
        e = self.ob.entry(e["id"])
        if e["epoch"] > self.relay[0]:
            self.relay = [e["epoch"], 0]
        self.relay[1] += 1
        assert self.ob.on_ack(e["id"], *self.relay, 5)
        if result:
            self.ob.on_result(e["id"], result, code)
        return self.ob.entry(e["id"])

    def done(self, **out) -> dict:
        self.meta.write_text(json.dumps({"seq": self.seq, "relay": self.relay}))
        return {**out, "reopen": self.ob.get("reopen"), "game": self.ob.get("game")}

    def states(self, *ids) -> list:
        return [[(e := self.ob.entry(i))["type"], e["state"], e["code"], "wait" in e] for i in ids]


def _new_game_made(k):
    """Round 1 of the verifier on PR #539: game 1 on scoresheet A, A seen Final, offline; the host takes over to B (live, unseen);
    "Neues Spiel" while offline; the reconnect's welcome says live: final, then live, ``reopen``."""
    k.store(k.put("period.start", {"period": 1, "gs": 0}), "applied")
    k.ob.on_host_mode("final", pi_game=board(1))
    k.ob.on_host_mode("live", pi_game=board(2, blank=True))
    return k.done()


def _new_game_used(k):
    """Game 2's goal and penalty."""
    new = [k.put("goal.mark", goal(11), epoch=2), k.put("penalty.start", PEN, epoch=2)]
    return k.done(states=k.states(*(e["id"] for e in new)), lost=k.ob.lost(2))


def _correction_made(k):
    """Round 1, finding 2: scoresheet A holds a penalty of game 2 (applied), A seen Final, then live: ``reopen``."""
    k.store(k.put("period.start", {"period": 1, "gs": 0}), "applied")
    pen = k.store(k.put("penalty.start", PEN, epoch=2), "applied")
    k.ob.on_host_mode("final", pi_game=board(2, frames=[]))
    k.ob.on_host_mode("live", pi_game=board(2, frames=[]))
    Path(f"{k.path}.pen").write_text(json.dumps(pen["id"]))
    return k.done()


def _correction_used(k):
    """A correction of that penalty, and a goal of game 2."""
    fix = k.put("penalty.correct", {"target": json.loads(Path(f"{k.path}.pen").read_text()), "gs": 12, "number": 5}, epoch=2)
    more = k.put("goal.mark", goal(13), epoch=2)
    return k.done(states=k.states(fix["id"], more["id"]), lost=k.ob.lost(2))


def _rollback_1(k):
    """Scoresheet A holds game 1; games 2 and 3 begin before its Final, A rejects what it got of them as Final; final, then live with game 2
    on the board: reopen 1."""
    k.store(k.put("period.start", {"period": 1, "gs": 0}), "applied")
    two = k.store(k.put("period.start", {"period": 1, "gs": 0}, epoch=2))
    three = k.store(k.put("period.start", {"period": 1, "gs": 0}, epoch=3))
    k.ob.on_host_mode("final", pi_game=board(3, frames=[{**three, "number": 3}]))
    for e in (two, three):
        k.ob.on_result(e["id"], "rejected", "final")
    k.ob.on_host_mode("live", pi_game=board(2, frames=[{**two, "number": 2}]))
    return k.done()


def _rollback_2(k):
    """(1.9.9 after a rollback) game 2 plays on and goes to B, which applies it; game 3 resumed, B signed, final, then live: reopen 2."""
    k.store(k.put("goal.mark", goal(11), epoch=2), "applied")
    k.store(k.put("period.start", {"period": 1, "gs": 0}, epoch=3), "waiting")
    k.ob.on_host_mode("final", pi_game=board(3, frames=[]))
    k.ob.on_host_mode("live", pi_game=board(3, frames=[]))
    return k.done()


def _rollback_3(k):
    """Game 3 plays on: a goal."""
    e = k.put("goal.mark", goal(30), epoch=3)
    return k.done(states=k.states(e["id"]), lost=k.ob.lost(3))


def _resheet_1(k, named="S1"):
    """#603: scoresheet 1 applied a goal of game 1 and of game 2 (on the board), signed, withdrawn: the reopen owns both."""
    if named:
        k.ob.on_sheet(named, board(1))
    k.store(k.put("goal.mark", goal(3)), "applied")
    k.store(k.put("goal.mark", goal(5), epoch=2), "applied")
    k.ob.on_host_mode("final", pi_game=board(2))
    k.ob.on_host_mode("live", pi_game=board(2))
    if named:
        k.ob.on_sheet(named, board(2))
    return k.done(owns=k.ob.get("owns")["games"])


def _resheet_final(sheet):
    """The next Final, and the game info naming ``sheet`` while the host is Final."""
    def phase(k):
        k.ob.on_host_mode("final", pi_game=board(2))
        k.ob.on_sheet(sheet, board(2))
        return k.done()
    return phase


def _resheet_3(k):
    """That scoresheet withdrawn; game 1, resumed, writes a goal."""
    k.ob.on_host_mode("live", pi_game=board(2))
    k.ob.on_sheet(k.ob.get("sheet")["id"], board(2))
    e = k.put("goal.mark", goal(30), epoch=3, number=1)
    return k.done(states=k.states(e["id"]), owns=k.ob.get("owns")["games"], lost=k.ob.lost(1))


def _resheet(sheet, first="S1"):
    return {"1": lambda k: _resheet_1(k, first), "2": _resheet_final(sheet), "3": _resheet_3}


SEQUENCES = {"new-game": {"1": _new_game_made, "2": _new_game_used}, "correction": {"1": _correction_made, "2": _correction_used},
             "rollback": {"1": _rollback_1, "2": _rollback_2, "3": _rollback_3},
             "resheet-s2": _resheet("S2"), "resheet-s1": _resheet("S1"), "resheet-named-late": _resheet("S1", first=None)}


if __name__ == "__main__":
    seq, phase, path, numbered = sys.argv[1:5]
    print(json.dumps(here(seq, phase, Path(path), numbered == "1")))
