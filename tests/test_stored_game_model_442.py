"""#442: a random walk over everything that begins, ends, keeps and brings back a game, with restarts and power cuts, against a small
model of what the operator was promised. The model knows no file: it knows which interrupted games must still be there, which one is
offered, and which game a question must name. A power cut takes the files as they are before a rename or a delete of the step that
runs (the moments where the card changes); the walk goes on from there.

Every game is told by its goals (home = its number, guest 0). A failure prints the seed and the steps. More walks:
STADIONUHR_MODEL_SEEDS=1000-1999 pytest tests/test_stored_game_model_442.py"""
import json
import os
import random
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from ho_fakes import FakeHo
from sound_fakes import make_service

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

STEPS = 45
CARD = ("game.json", "game.replaced.json")          # what can be offered; game.discarded.json: the way back by hand


class Model:
    """``kept``: the interrupted games that are not over, the last one is offered. ``rest``: what else is offered, at no stake (a
    game only the horn ended, an empty save). ``live``: (number, kind) on the board. ``given``: the games the operator answered "new
    game" for: never asked about again, until it is resumed (#442 g3)."""

    def __init__(self):
        self.kept, self.rest, self.live, self.kind, self.saved, self.given = [], None, None, None, None, frozenset()
        self.warmed = False                     # the countdown ran before "Spiel beginnen"

    def copy(self):
        m = Model()
        m.__dict__.update({**self.__dict__, "kept": list(self.kept), "given": frozenset(self.given)})
        return m

    def offer(self):
        return self.kept[-1] if self.kept else self.rest

    def asks(self):
        return self.kept[-1] if self.kept and self.kept[-1] not in self.given else None

    def give(self, number):
        if number is not None:
            self.given = self.given | {number}

    def save(self):
        """The game on the board gets its place: one other game stays beside it."""
        if self.kind in (None, "begun", "practice"):
            return
        if self.saved is None:
            self.kept, self.rest = self.kept[-1:], None
        self.saved = self.kind

    def leaves(self, kind, number):
        if kind == "real":
            self.kept.append(number)
        elif kind == "horn":
            self.rest = number
        self.live = self.kind = self.saved = None

    def replaced(self, waits):
        """Something else takes the board, after the question."""
        kind, number = self.kind, self.live
        if kind in ("real", "horn", "ended"):
            self.save()                         # as it was in that moment
            self.leaves(kind, number)
            if kind == "real" and not waits:    # Eisdisco over a game in progress: asked once more before the next one
                self.give(number)
        else:
            if self.saved:                                      # an empty one leaves nothing behind
                self.rest = None
            self.live = self.kind = self.saved = None

    def stops(self, cut):
        """The service ends. ``cut``: with the last save, else it saves now."""
        if not cut:
            self.save()
        if self.kind == "begun":
            self.saved = None
        kind, number = self.saved, self.live
        self.leaves(kind, number)
        if kind == "warm":
            self.rest = 0


class Walk:
    def __init__(self, tmp, seed, monkeypatch):
        self.rnd, self.tmp, self.n, self.games = random.Random(seed), tmp, 0, 0
        self.m, self.log, self.points, self.cut_at, self.cut_dir = Model(), [], None, None, None
        self.data = tmp / "d0"
        self.data.mkdir()
        monkeypatch.setattr(os, "fsync", lambda fd: None)
        for owner, name in ((os, "replace"), (Path, "replace"), (Path, "unlink")):
            monkeypatch.setattr(owner, name, self.watched(getattr(owner, name)))
        self.up()

    def watched(self, real):
        def f(*a, **kw):
            self.point()
            return real(*a, **kw)
        return f

    def point(self):
        """Just before the card changes: the power may go here."""
        if self.points is None:
            return
        self.points.append(self.files())
        if len(self.points) - 1 == self.cut_at:
            self.cut_here()

    def cut_here(self):
        self.n += 1
        self.cut_dir = self.tmp / f"d{self.n}"
        shutil.copytree(self.data, self.cut_dir)

    def files(self):
        out = {}
        for name in (*CARD, "game.discarded.json"):
            try:
                d = json.loads((self.data / name).read_text("utf-8"))
            except FileNotFoundError:
                continue
            out[name] = d["home"]["score"]
        return out

    def over(self):
        """What ended the game in game.json."""
        d = json.loads((self.data / "game.json").read_text("utf-8"))
        return "untouched" if d["home"]["score"] == 0 else d["final"]["reason"]

    # ---- the service
    def up(self):
        self.e = Engine(MockTransport(), Scoreboard(), auto_send=False, autosave_interval_s=1e9)     # only the saves of the walk
        self.c = TestClient(create_app(self.e, self.data / "captures", data_dir=self.data, sound=make_service(self.tmp / "snd"),
                                       ho_http=FakeHo(), trusted_hosts={"testclient"}))
        self.c.__enter__()

    def down(self):
        self.c.__exit__(None, None, None)

    def post(self, path, body=None, ask=None, code="stored_game"):
        """``ask``: the game the question must name, None: no question may come."""
        r = self.c.post(path, json=body or {})
        if ask is not None:
            assert r.status_code == 409, f"{path}: {ask} was given up without a question"
            d = r.json()["detail"]
            assert (d["code"], d["game"]["home"]) == (code, ask), d
            r = self.c.post(path, json={**(body or {}), "confirm": d["confirm"]})
        assert r.status_code == 200, f"{path}: {r.status_code} {r.text}"

    def saved(self):
        r = self.c.get("/api/game/saved")
        return r.json() if r.status_code == 200 else None

    # ---- the steps
    def begin(self):
        m = self.m
        ask, m.warmed = m.asks(), m.kind == "warm"
        self.post("/api/pregame/begin", ask=ask)
        m.give(ask)
        if m.kind == "warm" and m.saved:
            m.rest = 0                          # its empty save stays until something takes its place
        m.kind = "begun"

    def countdown(self):
        m, ask = self.m, self.m.asks()
        self.post("/api/pregame/start", ask=ask)
        m.give(ask)
        m.kind, m.live = "warm", 0
        if m.saved:
            m.rest = None

    def back(self):
        self.post("/api/pregame/back")
        self.m.kind = "warm" if self.m.warmed else None         # a countdown that was started is still there

    def play(self):
        """Into the game at once: whatever comes first asks, nothing after it."""
        m = self.m
        if m.kind is None and self.rnd.random() < 0.5:
            ask = m.asks()
            self.post("/api/clock/start", ask=ask)
            m.give(ask)
        elif m.kind != "begun":
            self.begin()
        self.games += 1
        if m.saved:
            m.rest = None                       # the empty save is this game's
        self.post("/api/score", {"team": "home", "value": self.games})
        m.live, m.kind = self.games, "real"

    def more(self):
        for path, body in (("/api/clock/start", None), ("/api/score", {"team": "guest", "value": 1}), ("/api/clock/stop", None),
                           ("/api/score", {"team": "guest", "value": 0}), ("/api/clock", {"seconds": 300})):
            self.post(path, body)

    def end(self):
        self.post("/api/game/end")
        self.m.kind = "ended"

    def horn(self):
        self.post("/api/period", {"value": 3})
        self.post("/api/period/end")
        self.m.kind = "horn"

    def save(self):
        self.e.autosave(force=True)
        self.m.save()

    def leave(self):
        m = self.m
        path, body = self.rnd.choice([("/api/reset", {}), ("/api/preset", {"key": "DEB_SENIOR"}), ("/api/disco", {"active": True}),
                                      ("/api/disco", {"active": True, "kind": "free"})])
        ask = {"real": m.live, "horn": m.live, "warm": 0}.get(m.kind)
        self.post(path, body, ask=ask, code="game_begun")
        m.replaced(waits=path == "/api/disco")
        if path == "/api/disco":
            self.post(path, {"active": False})

    def abort(self):
        self.post("/api/game/abort")
        m = self.m
        m.live = m.kind = m.saved = None

    def resume(self):
        m, s = self.m, self.saved()
        self.post("/api/game/restore", {"id": s["id"]})
        kind = "real" if m.kept else "horn"
        m.live = m.kept.pop() if m.kept else m.rest
        m.kind = m.saved = kind
        m.rest, m.given = None, m.given - {m.live}

    def discard(self):
        m, s = self.m, self.saved()
        r = self.c.request("DELETE", "/api/game/saved", json={"id": s["id"], "live": False})
        assert r.status_code == 200, r.text
        if m.kept:
            m.kept.pop()
        else:
            m.rest = None
        if m.kind == "begun":                   # a game begun and not played goes back into the pregame
            m.kind = "warm" if m.warmed else None

    def practice(self):
        self.m.saved = None
        self.post("/api/practice/start")
        self.post("/api/pregame/begin")
        self.post("/api/score", {"team": "home", "value": 99})
        self.e.autosave(force=True)
        self.post("/api/reset", ask=99, code="game_begun")

    def restart(self):
        self.down()
        self.m.stops(cut=False)
        self.up()

    def choose(self):
        m = self.m
        ways = {None: [self.begin, self.countdown, self.play, self.play, self.play, self.practice, self.save],
                "begun": [self.play, self.play, self.save, self.leave, self.back],
                "warm": [self.save, self.save, self.begin, self.play, self.leave],
                "real": [self.more, self.save, self.save, self.save, self.end, self.horn, self.leave, self.leave, self.abort],
                "ended": [self.save, self.leave, self.leave], "horn": [self.save, self.leave, self.leave]}[m.kind]
        if m.kind in (None, "begun") and m.offer():             # (to resume an empty save is no subject here)
            ways = ways + [self.resume, self.resume, self.discard]
        return self.rnd.choice([*ways, self.restart])

    # ---- what must hold
    def check_card(self, before, after):
        """In every moment of the step: an interrupted game that is there before and after it can be offered, one it gives up is in
        one of the files."""
        must = set(before.kept) & {*after.kept, after.live}
        if before.saved == after.saved == "real" and before.live == after.live:
            must.add(before.live)
        for files in self.points:
            there = {files.get(n) for n in CARD}
            assert must <= there, f"{must - there} in no file: {files}"
            assert set(before.kept) <= set(files.values()), f"given up and lost: {files}"

    def check_now(self):
        m = self.m
        hold = self.c.app.state.ho_relay._anchor_hold()
        if m.kind in (None, "begun"):
            s = self.saved()
            assert (s and s["home"]) == m.offer() and not (s and s["on_board"]), f"offered {s and s['home']}, promised {m.offer()}"
            assert (s and bool(s["confirm"])) == (m.offer() and m.asks() is not None and m.kind is None or None if s is None else
                                                  m.kind is None and m.asks() is not None)
        if m.kind is None:
            assert hold == (m.offer() is not None), "the anchor hold"
        elif m.kind != "warm":
            assert not hold, "a game has begun: its clock goes to the sheet"

    def after_cut(self, before, after):
        """The service starts on the files of the cut. Which of the two the moment was, before or after the step, is read off the
        card; a promise made in both holds."""
        self.down()
        self.data = self.cut_dir
        self.up()
        a, b, s = before.copy(), after.copy(), self.saved()
        a.stops(cut=True)
        b.stops(cut=True)
        got = s and s["home"]
        ways = {a.offer(), b.offer()}
        if a.offer() != b.offer():              # between the two: a rename is done, the next one is not
            ways |= {*a.kept[-1:], *b.kept[-1:], *(a.kept[:-1] if not b.kept else []), None if not (a.kept and b.kept) else a.offer()}
        assert got in ways, f"offered {got}, promised {ways}"
        both = set(a.kept) & set(b.kept)
        files = self.files()
        assert both <= {files.get(n) for n in CARD}, (both, files)
        m = self.m = Model()
        stored, kept = files.get("game.json"), files.get("game.replaced.json")
        # the answers the card holds: kept with the save after them, so the cut may have taken one or not
        m.given = frozenset(d["home"]["score"] for d in map(self.e._read_saved, (self.e.autosave_path, self.e.replaced_path))
                            if d is not None and self.e.save_id(d) in self.e._given_ids())
        if got == stored and s and (s["confirm"] or stored in m.given):
            m.kept = [k for k in (kept, stored) if k is not None and k in {*a.kept, *b.kept}]
        elif kept is not None and kept != stored:
            m.kept = [kept]
        m.kept = list(dict.fromkeys(m.kept))
        if stored not in (None, *m.kept) and self.over() in ("untouched", "period_end"):
            m.rest = stored
        assert m.offer() == got

    def step(self):
        way, before = self.choose(), self.m.copy()
        cut = self.rnd.random() < 0.2 and way != self.restart
        self.log.append(way.__name__ + ("!" if cut else ""))
        self.points, self.cut_at = [], self.rnd.randrange(6) if cut else None
        self.cut_dir = None
        way()
        if cut and self.cut_dir is None:
            self.cut_here()                     # the step changes less often: the power goes after it
        self.check_card(before, self.m)
        self.points = None
        self.check_now()
        if cut:
            self.after_cut(before, self.m)
            self.check_now()


def seeds():
    lo, _, hi = os.environ.get("STADIONUHR_MODEL_SEEDS", "1-10").partition("-")
    return range(int(lo), int(hi or lo) + 1)


@pytest.mark.parametrize("seed", seeds())
def test_442_no_interrupted_game_is_ever_given_up_unasked_or_lost(tmp_path, monkeypatch, seed):
    w = Walk(tmp_path, seed, monkeypatch)
    try:
        for _ in range(STEPS):
            w.step()
    except AssertionError as e:
        m = w.m
        pytest.fail(f"seed {seed}, step {len(w.log)}: {e}\n{' '.join(w.log)}\nmodel {m.__dict__}\nfiles {w.files()}", pytrace=False)
    finally:
        w.points = None
        w.down()
