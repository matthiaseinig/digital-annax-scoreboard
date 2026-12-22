"""#433 on the card: a power cut or a refused write at every single step of new game, restart, resume, practice and goals never
loses the stored game's number and never lets a number be given to two games; data goes back to v1.9.7 and comes again; and the
outbox's decisions by the number (two games in one journal epoch, one game in two)."""
import errno
import json
import os
import shutil
import subprocess
import sys

import pytest
from test_horelay_game_number_419 import v197  # noqa: F401 - the fixture

from stadionuhr import engine as engine_mod
from stadionuhr import journal as journal_mod
from stadionuhr.engine import Engine
from stadionuhr.horelay.outbox import Outbox, number_of
from stadionuhr.horelay.ulid import new_entry_id
from stadionuhr.journal import Journal, attach
from stadionuhr.journal import number_of as line_number
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


class Clock:
    """The parts of the server that own the number: board, journal, autosave. ``truth``: the game of every entry."""

    def __init__(self, root, truth=None):
        self.root = root
        self.truth = truth if truth is not None else {}
        self.boot()

    def boot(self):
        self.b = Scoreboard()
        self.e = Engine(MockTransport(), self.b)
        self.e.autosave_path = self.root / "game.json"
        self.j = Journal(self.root)
        with self.b.lock:
            for n in self.e.saved_numbers():
                self.j.stored(n)                                   # as create_app
        attach(self.b, self.j)
        self.e.practice_on_board = lambda: self.j.practice_on_board

    def to_the_relay(self):
        """The numbers that may be at hockey-online now: of the clock position, and of every entry on the card."""
        n = None if self.j.local else self.j.number_on_card()
        return {n} - {None} | {line_number(e) for e in self.j.mem if not self.j.local_entry(e)}

    def saved_score(self):
        d = self.e._read_saved()
        return None if d is None else d["home"]["score"]


def goals(c, n):
    c.b.begin_game()
    for _ in range(n):
        c.b.goal("home")
    c.e.autosave(force=True)


def story(c, at):
    """Games told apart by their score; ``at(score of the game on the board)`` between the steps."""
    c.b.reset()
    at(None)
    goals(c, 3)
    at(3)
    c.b.reset()                                   # by accident
    at(None)
    assert c.e.restore_saved()
    at(3)
    c.b.goal("guest")
    c.e.autosave(force=True)
    at(3)
    c.b.reset()
    with c.b.lock:
        c.j.new_game(test="practice")
    c.b.begin_game()
    c.b.goal("guest")
    at(None)
    c.b.reset()
    at(None)
    goals(c, 5)
    at(5)
    c.boot()                                      # a restart, and another game begun without "Neues Spiel"
    at(None)
    with c.b.lock:
        c.j.leave()
    at(None)
    goals(c, 7)
    at(7)
    c.b.reset()
    goals(c, 9)
    at(9)


def after(root, used, number_of_score):
    """A start on this card: the stored game has its number, a new game one that was never used."""
    c = Clock(root)
    score = c.saved_score()
    if score is not None and score in number_of_score:
        assert c.e.restore_saved()
        assert c.j.game == number_of_score[score], f"the game with {score} goals"
        c.b.goal("guest")
        assert line_number(c.j.entries()[-1]) == number_of_score[score]
    c.b.reset()
    assert c.j.game not in used, f"{c.j.game} again, used: {sorted(used)}"
    c.boot()
    with c.b.lock:
        c.j.leave()
    c.b.begin_game()
    assert c.j.game not in used


def writes(monkeypatch, hook):
    """``hook(name)`` before every write of the journal, its pointer, a reserved number and game.json; it may raise."""
    for mod in (journal_mod, engine_mod):
        real = mod.atomic_write_json

        def json_write(path, *a, _real=real, **k):
            hook(os.path.basename(path))
            return _real(path, *a, **k)
        monkeypatch.setattr(mod, "atomic_write_json", json_write)
    line, keep = Journal._write, Journal._keep

    def write_line(self, e):
        hook("line")
        return line(self, e)

    def reserve(self, n):
        if n > self._card:
            try:
                hook("reserve")
            except OSError:
                return False
        return keep(self, n)
    monkeypatch.setattr(Journal, "_write", write_line)
    monkeypatch.setattr(Journal, "_keep", reserve)


def test_433_a_power_cut_at_every_write(tmp_path, monkeypatch):
    """The card as it was before every write (and at the end): whatever the relay may have then, no number is given again."""
    root = tmp_path / "live"
    root.mkdir()
    cuts, used, numbers, names = [], set(), {}, []
    c = Clock(root)

    def cut(name):
        if getattr(c, "j", None) is not None:
            used.update({line_number(e) for e in c.j.mem if not c.j.local_entry(e)})
        to = tmp_path / f"cut{len(cuts)}"
        shutil.copytree(root, to)
        cuts.append((to, set(used)))
        names.append(name)

    def at(score):
        used.update(c.to_the_relay())
        if score is not None:
            assert numbers.setdefault(score, c.j.game) == c.j.game
    with monkeypatch.context() as m:
        writes(m, cut)
        story(c, at)
        cut("end")
    assert len(set(numbers.values())) == 4 and {"line", "reserve", "current.json", "game.json"} <= set(names)
    for to, known in cuts:
        after(to, known, numbers)


def steps(tmp_path, monkeypatch):
    n = []
    root = tmp_path / "count"
    root.mkdir()
    with monkeypatch.context() as m:
        writes(m, n.append)
        story(Clock(root), lambda _s: None)
    return len(n)


@pytest.mark.parametrize("lasting", [1, 3], ids=["once", "three-times"])
def test_433_a_refused_write_at_every_step(tmp_path, monkeypatch, lasting):
    """The k-th write (and the two after it) fails, the games go on: no two games share a number, each keeps its own."""
    for k in range(steps(tmp_path, monkeypatch)):
        root = tmp_path / f"k{k}"
        root.mkdir()
        count, used, owner = [0], set(), {}
        with monkeypatch.context() as m:
            def refuse(_name):
                count[0] += 1
                if k < count[0] <= k + lasting:
                    raise OSError(errno.ENOSPC, "No space left on device")
            c = Clock(root)
            writes(m, refuse)
            numbers = {}

            def at(score):
                used.update(c.to_the_relay())
                if score is not None:
                    assert numbers.setdefault(score, c.j.game) == c.j.game, (k, score)
                    assert owner.setdefault(c.j.game, score) == score, (k, score)
            try:
                story(c, at)
            except AssertionError as e:
                if "restore_saved" in str(e):              # the first game was not saved at all: nothing to resume
                    continue
                raise
        after(root, used, numbers)


def test_433_no_clock_position_under_a_number_the_card_does_not_keep(tmp_path, monkeypatch):
    """A power cut would give that number to another game: the anchor waits until the card takes it, and tries again."""
    c = Clock(tmp_path)
    c.b.reset()
    goals(c, 1)
    monkeypatch.setattr(journal_mod, "RETRY_S", 0.0)
    with monkeypatch.context() as m:
        def refuse(_name):
            raise OSError(errno.ENOSPC, "No space left on device")
        writes(m, refuse)
        c.b.reset()
        assert c.j.number_on_card() is None
    assert c.j.number_on_card() == c.j.game
    n = c.j.game
    again = Clock(tmp_path)                                      # the power cut
    again.b.reset()
    assert again.j.game > n


def test_433_a_save_of_197_gets_its_number_with_the_next_autosave(tmp_path):
    """Resumed after something else began: its old number is not known, the new one is written to game.json at once."""
    c = Clock(tmp_path)
    c.b.reset()
    goals(c, 2)
    f = tmp_path / "game.json"
    f.write_text(json.dumps({k: v for k, v in json.loads(f.read_text()).items() if k != "game_no"}))
    c.b.reset()
    c.boot()
    assert c.e.restore_saved()
    c.e.autosave(force=True)
    assert json.loads(f.read_text())["game_no"] == c.j.game


def test_433_the_first_game_of_a_new_clock_is_number_one(tmp_path):
    assert Clock(tmp_path).j.game == 1
    (tmp_path / "journal" / "current.json").unlink()             # never begun: no file, nothing can have used a number
    assert Clock(tmp_path).j.game == 1


def test_433_a_correction_has_the_number_of_the_entry_it_corrects(tmp_path):
    """Two games in one epoch (a restart between them): a late correction of the first one is not the second one's."""
    c = Clock(tmp_path)
    c.b.reset()
    goals(c, 1)
    first, goal = c.j.game, c.j.entries()[-1]["id"]
    c.boot()
    with c.b.lock:
        c.j.leave()
        c.b.begin_game()
        c.b.goal("guest")
        late = c.j.append(c.b, "goal.revoke", {}, target=goal)
    assert line_number(late) == first < line_number(c.j.entries()[-2]) == c.j.game


def test_433_the_card_keeps_one_empty_file_at_most(tmp_path):
    c = Clock(tmp_path)
    for _ in range(5):
        c.b.begin_game()
        c.b.goal("home")
        c.boot()
        with c.b.lock:
            c.j.leave()
    files = {f.name: f.stat().st_size for f in (tmp_path / "journal").glob("*.jsonl")}
    assert [n for n, size in files.items() if size == 0] == [f"{c.j.game}.jsonl"] and len(files) == 2


# ---- back to v1.9.7 and again ------------------------------------------------------------------------------------------------
BACK = """
import json, sys
from pathlib import Path
from stadionuhr.engine import Engine
from stadionuhr.horelay.outbox import Outbox
from stadionuhr.journal import Journal, attach
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
root = Path(sys.argv[1])
b = Scoreboard(); e = Engine(MockTransport(), b); e.autosave_path = root / "game.json"
j = Journal(root); attach(b, j)
assert e.restore_saved() and b.home.score == int(sys.argv[2])
o = Outbox(root / "ho-relay" / "outbox.json")
states = [x["state"] for x in o.entries()]
before = j.epoch
b.goal("home")
b.reset(); b.begin_game(); b.goal("home"); e.autosave(force=True)
print(json.dumps({"before": before, "epoch": j.epoch, "states": states, "corrupt": (root / "ho-relay" / "outbox.json.corrupt").exists()}))
"""


def test_433_back_to_197_and_again(tmp_path, v197):     # noqa: F811
    """The card of a resumed game and of a number drawn within an epoch, read by the released 1.9.7, played on there, and
    read again: 1.9.7 gives no epoch this version gave as a number, and the other way round."""
    c = Clock(tmp_path)
    out = Outbox(tmp_path / "ho-relay" / "outbox.json")
    c.b.reset()
    goals(c, 2)
    c.b.reset()
    c.b.reset()
    assert c.e.restore_saved()
    c.b.goal("home")
    c.e.autosave(force=True)
    for e in c.j.since():
        if e["type"] == "goal.mark":
            out.append(e["id"], "goal.mark", {"period": 1, "gs": 0, "team": "home", "ends": None},
                       journal=(e["epoch"], e["seq"]), number=line_number(e))
    assert "number" in out.entries()[-1]
    c.boot()
    with c.b.lock:
        c.j.leave()                                             # a number inside the epoch, kept by an empty file
    given = {c.j.game, *range(1, c.j.game)}
    r = subprocess.run([sys.executable, "-c", BACK, str(tmp_path), "3"], cwd=v197, capture_output=True, text=True, timeout=60,
                       env={**os.environ, "PYTHONPATH": str(v197)}, check=False)
    assert r.returncode == 0, r.stderr[-2000:]
    old = json.loads(r.stdout.splitlines()[-1])
    assert old["states"] == ["queued"] and not old["corrupt"]
    assert old["epoch"] not in given
    c = Clock(tmp_path)
    assert c.j.epoch == old["epoch"] and c.e.restore_saved()
    assert c.j.game == old["epoch"]                             # the game 1.9.7 began: its epoch is its number
    c.b.reset()
    assert c.j.game > old["epoch"]


# ---- the outbox ----------------------------------------------------------------------------------------------------------------------
def frame(type_="period.start", number=1, **kw):
    return {"t": "entry", "id": new_entry_id(), "epoch": 1, "seq": 1, "type": type_, "body": {"period": 1, "gs": 0},
            "number": number, **kw}


def put(o, jepoch, seq, number, type_="period.start", **kw):
    return o.append(new_entry_id(), type_, {"period": 1, "gs": 0}, journal=(jepoch, seq), number=number, **kw)


def final(o):
    o.on_host_mode("live")
    o.on_host_mode("final")


@pytest.mark.parametrize("numbered", [True, False], ids=["number", "no-number"])
def test_433_next_sheet_with_a_second_game_in_the_same_epoch(numbered):
    """Game 2 ended, restart, game 3 begun in epoch 2: the host's next scoresheet is game 3's."""
    o = Outbox(None)
    o.set_game_journal(2, 2)
    o.on_welcome(0, 0, 2, numbered)
    e = put(o, 2, 1, 2)
    o.on_ack(e["id"], e["epoch"], e["seq"], 0)
    final(o)
    starts = [frame(number=2), frame(number=3, only_numbered=True)]
    assert o.on_host_mode("pregame", False, (2, starts, 3))
    assert [x.get("copy_of") for x in o.queued()] == ([starts[1]["id"]] if numbered else [])
    late = put(o, 2, 9, 3, "period.end")
    assert late["state"] == ("queued" if numbered else "refused")       # 1.9.7: the epoch of the sheet before
    assert put(o, 2, 10, 2, "period.end")["state"] == "refused"         # the ended game's: in both


@pytest.mark.parametrize("numbered", [True, False], ids=["number", "no-number"])
def test_433_next_sheet_while_the_same_game_goes_on_in_a_later_epoch(numbered):
    """Game 1, "Neues Spiel" by accident, resumed: it has been on the sheet before, nothing of it is copied (1.9.7 copies)."""
    o = Outbox(None)
    o.set_game_journal(1, 1)
    o.on_welcome(0, 0, 2, numbered)
    e = put(o, 1, 1, 1)
    o.on_ack(e["id"], e["epoch"], e["seq"], 0)
    final(o)
    assert o.on_host_mode("pregame", False, (2, [frame(number=1)], 1))
    assert len(o.queued()) == (0 if numbered else 1)
    assert number_of(put(o, 2, 2, 1, "period.end")) == 1


def test_433_next_sheet_of_a_relay_without_the_number_gets_one_start_of_a_period():
    """Epoch 2 holds two starts of period 1, the second one only for a relay that takes the number (1.9.7 wrote one)."""
    for numbered in (True, False):
        o = Outbox(None)
        o.set_game_journal(1, 1)
        o.on_welcome(0, 0, 2, numbered)
        e = put(o, 1, 1, 1)
        o.on_ack(e["id"], e["epoch"], e["seq"], 0)
        final(o)
        starts = [frame(number=2), frame(number=3, only_numbered=True)]
        assert o.on_host_mode("pregame", False, (2, starts, 3))
        assert [x.get("copy_of") for x in o.queued()] == [starts[1 if numbered else 0]["id"]]


def test_433_what_was_queued_offline_waits_for_the_welcome(tmp_path):
    """Entries a restarted clock queued before it knows the relay: a relay without the number gets what 1.9.7 sends. (The sheet took an
    entry of game 2: game 2 may be the signed one's, so it stays the old X. Unplayed, it would go to the next sheet, #451, #452.)"""
    for numbered in (True, False):
        o = Outbox(tmp_path / f"{numbered}.json")
        o.set_game_journal(2, 2)
        o.on_welcome(0, 0, 2, numbered)
        e = put(o, 2, 1, 2)
        o.on_ack(e["id"], e["epoch"], e["seq"], 0)
        final(o)
        o.on_host_mode("pregame", False, (2, [], 2))
        o = Outbox(tmp_path / f"{numbered}.json")                           # the restart
        a = put(o, 2, 5, 3, only_numbered=True)
        b = put(o, 2, 6, 3, "period.end")
        c = put(o, 3, 1, 3, "period.end")
        o.on_welcome(0, 0, 2, numbered)
        queued = [e["id"] for e in o.queued()]
        assert queued == ([a["id"], b["id"], c["id"]] if numbered else [c["id"]])
        assert [e["seq"] for e in o.queued()] == list(range(1, len(queued) + 1))
