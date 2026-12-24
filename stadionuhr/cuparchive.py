"""The archive of the games of the Celtics Cup (issue #394 AC22, owner 2026-12-21: "also without internet, save all the cup games so
that they can be retrieved later if needed").

What the clock keeps anyway: the journal (journal.py) holds every action of a game, fsynced before the action returns, but only for
the last ``KEEP_EPOCHS`` epochs (every "Neues Spiel", mode, practice and cup load is one), so two days of the cup and the weeks after
them would push the games out. The archive copies them: one file per game, ``<data>/cup-archive/<slot>-<number>.json`` (the slot of the
cup and the journal's game number, #433, which no other game of the clock has), made once the journal holds an entry of that game (its
load, a faceoff, a goal, a penalty): the slot that stands on the board again after a restart makes none until something happens there
(#479). A record has

* ``v``, ``key``, ``tournament`` (the slug), ``slot``, ``division``, ``division_name``, ``stage``, ``label``, ``nos`` (the numbers
  of the games in the class), ``games`` (the fixtures with field and teams), ``time_only`` (a U11 slot), ``number``, ``epochs``;
* ``teams`` ``{home, guest}`` with ``name`` and ``short`` as they were on the board; ``period_s``;
* ``status``: ``open`` (on the board), ``finished``, ``aborted`` ("Spiel abbrechen"), ``interrupted`` (another game took the board
  before its end: it can still be continued), ``discarded`` ("Verwerfen" of its stored state);
* ``score`` ``{home, guest}``, ``by_period`` ``[{period, home, guest}]`` (``periods_exact`` false after "Spielstand setzen"),
  ``shootout`` ``{home: [bool], guest: [bool], winner}`` or null, ``started_at``, ``ended_at`` (the clock's time; ``times_ok`` false:
  it was not synchronised), ``saved_at`` (ISO 8601); ``periods`` and ``period_s`` of its mode;
* ``entries``: the journal entries of the game in order (goals, penalties with the number as entered, corrections, time-outs, the
  clock), without player names (a name only comes from a scoresheet, it is not the clock's to keep), at most ``MAX_ENTRIES``;
* ``u11`` (#508, only a U11 slot with something counted): per game ``{id, no, rink, home, away, score, shootout, state, sent,
  reason, other}``: the score the operator counted on the panel (api_cup_results.py), ``state`` ``open`` (not sent), ``sending``,
  ``sent``, ``changed`` (sent, another score since) or ``refused``, ``sent`` what HockeyOnline has of this clock, ``reason`` the
  code of the refusal (or ``gave_up``), ``other`` somebody else's result. It follows the counter also after the slot left the board.
  Never the address of a code.

Writing is never on the way of the board, the clock or the horn: one daemon thread looks once a second whether the game on the board or
its journal file changed (a ``stat``), and then reads the file and writes the game's archive file atomically. A power cut loses at most
that second, and nothing that is in the journal: at the next start every game that was still open is read again from its journal
files. A failed write (a full card) is kept in ``error`` (``state()["cup_archive"]``, the panel shows it) and tried again; the game
goes on. Nothing is deleted by itself, ever (at least until 2027-01-31, the owner's term): only ``delete`` (the admin area).

Size: a 20-minute game of U13 with 10 goals, 10 penalties and 60 clock stops is about 40 KB; a cup day of 25 games about 1 MB.
``MAX_ENTRIES`` (5000 lines, about 2 MB) caps one game, ``MAX_GAMES`` the archive (500 games, worst case about 1 GB, in practice the
two days are under 3 MB).
"""
from __future__ import annotations

import csv
import errno
import io
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from . import history
from .durable import atomic_write_bytes
from .journal import number_of

log = logging.getLogger(__name__)

FOLDER = "cup-archive"
KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,40}-[0-9]{1,10}")
MAX_ENTRIES = 5000
MAX_GAMES = 500
INTERVAL_S = 1.0
STATUSES = ("open", "finished", "aborted", "interrupted", "discarded")
_KEEP = ("id", "seq", "type", "period", "elapsed", "gs", "wall", "wall_ok", "target", "game")


def _now_iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


_NUM = (int, float)


def _usable(e: object) -> bool:
    """Whether the archive can read the entry: a body that is an object (or none), and what a row of the Spielverlauf needs for a
    row's type (history.py). A line that is not is skipped and counted (``skipped``), never a reason to stop."""
    if not isinstance(e, dict) or not isinstance(e.get("type"), str) or not isinstance(e.get("body") or {}, dict) \
            or e.get("body") in ([], "", 0, False):
        return False
    if e["type"] in history.ROW_TYPES or e["type"] == "period.reopen":
        return (isinstance(e.get("id"), str) and isinstance(e.get("period"), (int, str)) and isinstance(e.get("gs"), _NUM)
                and isinstance(e.get("elapsed"), _NUM) and isinstance(e.get("seq"), int))
    return True


def _clean(e: dict) -> dict:
    """An entry as it is kept: no player name, nothing the archive does not need."""
    out = {k: e[k] for k in _KEEP if k in e}
    body = e.get("body")
    if isinstance(body, dict):
        out["body"] = {k: v for k, v in body.items() if k != "name"}
    return out


def read_lines(path: Path) -> list[dict]:
    """The good lines of a journal file, read only: a torn last line (power cut) and a damaged line are skipped. Never writes (the
    journal mends its own files)."""
    try:
        data = path.read_bytes()
    except OSError:
        return []
    out = []
    for line in data.splitlines(keepends=True):
        if not line.endswith(b"\n"):
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and isinstance(e.get("type"), str) and isinstance(e.get("epoch"), int):
            out.append(e)
    return out


def summary(entries: list[dict], periods: int = 1) -> dict:
    """Status of the game by its entries (``finished``, ``aborted`` or None), score, score per period, shootout, start and end.
    ``periods``: of its mode; the end of the last one ends the game also when it is tied (a shootout may follow, then its end).
    The times are the clock's (``wall``); ``times_ok`` false: its time of day was not synchronised."""
    goals: dict[str, dict] = {}
    sets: list[tuple[str, int, int]] = []
    shoot: dict = {"home": [], "guest": []}
    winner, ended, reason, started, ended_at, shot, times_ok = None, False, None, None, None, False, True
    for e in entries:
        if not _usable(e):
            continue
        t, b = e["type"], e.get("body") or {}
        if t == "goal.mark" and b.get("team") in ("home", "guest"):
            goals[e["id"]] = {"team": b["team"], "period": e.get("period")}
        elif t == "goal.revoke":
            target = e.get("target") if e.get("target") in goals else next(
                (k for k in reversed(goals) if goals[k]["team"] == b.get("team")), None)
            goals.pop(target, None)
        elif t == "score.set" and b.get("team") in ("home", "guest") and isinstance(b.get("value"), int):
            sets.append((b["team"], b["value"], len(goals)))
        elif t == "period.start" and started is None:
            started, times_ok = e.get("wall"), bool(e.get("wall_ok"))
        elif t == "shootout.start":
            shot, ended, ended_at = True, False, None
        elif t == "overtime.start":
            ended, ended_at = False, None
        elif t == "period.end" and isinstance(b.get("period"), int) and b["period"] >= periods:
            ended, reason, ended_at = True, None, e.get("wall")
        elif t == "shootout.attempt" and b.get("team") in shoot:
            shoot[b["team"]].append(bool(b.get("scored")))
        elif t == "shootout.undo":
            last = max(("home", "guest"), key=lambda s: len(shoot[s]))
            if shoot[last]:
                shoot[last].pop()
        elif t == "shootout.finish":
            winner, ended, ended_at = b.get("winner"), True, e.get("wall")
        elif t == "game.end":
            ended, reason, ended_at = True, b.get("reason"), e.get("wall")
        elif t == "period.reopen":
            ended, reason, ended_at = False, None, None
    by: dict[int, dict] = {}
    for g in goals.values():
        p = g["period"] if isinstance(g["period"], int) else 0
        by.setdefault(p, {"period": p, "home": 0, "guest": 0})[g["team"]] += 1
    score = {s: sum(p[s] for p in by.values()) for s in ("home", "guest")}
    exact = True
    for team, value, _ in sets:                      # "Spielstand setzen": the score is the set one, the periods no longer add up
        score[team], exact = value, False
    return {"status": ("aborted" if reason == "aborted" else "finished") if ended else None, "score": score,
            "by_period": [by[k] for k in sorted(by)], "periods_exact": exact,
            "shootout": {**shoot, "winner": winner} if shot or winner else None, "started_at": started, "ended_at": ended_at,
            "times_ok": times_ok}


class CupArchive:
    """``context()``: the cup game on the board, or None (api_cup.py): ``{slot, number, epoch, meta}``; called from the archive's
    thread, it must not take the board lock. ``journal``: for the files of the epochs (``path``). ``scores``: the U11 results
    (``counted(slot)``, ``stamp()``, api_cup_results.py), or None."""

    def __init__(self, root: Path | None, *, journal, context: Callable[[], dict | None], clock: Callable[[], float] = time.time,
                 scores=None):
        self.root, self.journal, self.context, self.clock, self.scores = root, journal, context, clock, scores
        self._scored: dict[str, tuple] = {}          # U11 key -> the ``stamp`` of the scores it holds
        self.error: str | None = None
        self._mu = threading.Lock()                  # one pass at a time (the thread, a test, a route that deletes)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._start_mu = threading.Lock()
        self._failing: set[str] = set()              # keys whose last pass failed: logged once, not every second
        self._seen: dict[str, tuple] = {}            # key -> what the last write was made of
        self._live: set[str] = set()                 # keys to read again: on the board, or open before a restart
        self._cut = False
        self._noted: list[dict] = []                 # games put on the board since the last pass (``note``): none is missed
        self._unbegun: dict[str, tuple] = {}         # slot -> the journal file as last read without an entry of its game (#479)
        self.games: dict[str, dict] = {}
        if root is not None:
            for p in sorted(root.glob("*.json")) if root.is_dir() else []:
                rec = self._load(p)
                if rec is not None:
                    self.games[rec["key"]] = rec
                    if rec["status"] == "open":
                        self._live.add(rec["key"])   # a power cut or a restart in the game: read it again from the journal

    @staticmethod
    def _load(p: Path) -> dict | None:
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log.warning("cup archive: %s unreadable (%s)", p.name, type(e).__name__)
            return None
        ok = isinstance(rec, dict) and isinstance(rec.get("key"), str) and KEY.fullmatch(rec["key"]) and rec.get("status") in STATUSES
        return rec if ok and p.stem == rec["key"] else None

    # ---- the thread ---------------------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self.root is None or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="cup-archive", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(INTERVAL_S):
            try:
                self.tick()
            except Exception:   # never the end of the thread: the next pass tries again
                log.exception("cup archive: a pass failed")
                self.error = "write"

    def ensure(self) -> None:
        """Starts the thread again if it ended all the same (it never should). Cheap: the state calls it every 0.2 s."""
        t = self._thread
        if t is None or t.is_alive() or self._stop.is_set():
            return
        with self._start_mu:
            if self._thread is t:
                log.warning("cup archive: the thread had ended, started again")
                self._thread = None
                self.start()

    def close(self, timeout: float = 2.0) -> None:
        """At shutdown: one last pass (unless ``cut``, a test's power cut), then the thread ends."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        if not self._cut:
            self.tick()

    def cut(self) -> None:
        """A test's power cut: the thread stops now, nothing more is written."""
        self._cut = True
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2.0)

    # ---- one pass -----------------------------------------------------------------------------------------------------------
    def tick(self) -> None:
        if self.root is None or self._cut:
            return
        with self._mu:
            try:
                cur = self.context()
            except Exception:   # the archive never stops anything
                log.exception("cup archive: the game on the board is not known")
                cur = None
            noted, self._noted = self._noted, []
            for c in noted:
                self._track(c)
            on = self._track(cur) if cur is not None else None
            for key in sorted(self._live):
                rec = self.games.get(key)
                if rec is None:
                    self._live.discard(key)
                    continue
                try:
                    self._save(rec, on == key)
                except Exception:   # a record or a line the archive cannot read: the others are kept all the same
                    if key not in self._failing:
                        log.exception("cup archive: game %s not saved", key)
                    self._failing.add(key)
                    self.error = "write"
                    continue
                self._failing.discard(key)
                if on != key:
                    self._live.discard(key)
            self._score()
            if self._failing:                        # one game that cannot be saved is shown, also after another one was
                self.error = "write"

    def _score(self) -> None:
        """The counted scores of the U11 into the records of their slots (#508), also of slots that left the board. A game the
        results no longer know (a lost card, a record from a backup) keeps what the record holds."""
        if self.scores is None:
            return
        stamp = self.scores.stamp()                  # before the reading: a change in between is read in the next pass
        for key, rec in self.games.items():
            if not rec.get("time_only") or self._scored.get(key) == stamp:
                continue
            try:
                now = self.scores.counted(rec.get("slot"))
                if now is not None and any(g["known"] for g in now):
                    kept = {g.get("id"): g for g in rec.get("u11") or []}
                    games = [kept[g["id"]] if not g["known"] and g["id"] in kept else {k: v for k, v in g.items() if k != "known"}
                             for g in now]
                    if not any(map(_counted, games)):
                        games = None
                    if games != rec.get("u11"):
                        rec.pop("u11", None) if games is None else rec.update(u11=games)
                        if not self._write(rec):
                            self._seen.pop(key, None)
                            self._live.add(key)      # written again by the next pass
                            continue
            except Exception:   # one record the archive cannot read: the others get their scores all the same
                log.exception("cup archive: the scores of %s are not saved", key)
            self._scored[key] = stamp

    def note(self, cur: dict | None) -> None:
        """A cup game was put on the board (a load, "Spiel fortsetzen"): kept for the next pass, so a game that leaves the board within
        the second is not missed. Called under the board lock: a list append, no lock, no file."""
        if cur is not None:
            self._noted.append(cur)

    def _begun(self, cur: dict) -> bool:
        """The journal holds an entry of the game ``cur``: a load, a faceoff, a goal, a penalty. The slot that stands on the board
        again after a restart has none until something happens (#479). Reads the epoch's file only when it changed."""
        f = self.journal.path(cur["epoch"], None)
        stamp = (cur["epoch"], cur["number"], self._stat(f))
        if self._unbegun.get(cur["slot"]) == stamp:
            return False
        if f is not None and any(number_of(e) == cur["number"] for e in read_lines(f)):
            self._unbegun.pop(cur["slot"], None)
            return True
        self._unbegun[cur["slot"]] = stamp
        return False

    def _track(self, cur: dict) -> str | None:
        """The record of the game ``cur``, made when new and once its journal holds an entry of it; its key, or None when there is none
        (yet) or the archive is full."""
        key = f"{cur['slot']}-{cur['number']}"
        rec = self.games.get(key)
        if rec is None and not self._begun(cur):
            return None
        if rec is None and len(self.games) >= MAX_GAMES:
            self.error = "full"
            return None
        if rec is None:
            rec = self.games[key] = {"v": 1, "key": key, "slot": cur["slot"], "number": cur["number"], "epochs": [],
                                     "status": "open", "entries": []}
        rec.update(cur["meta"])
        if cur["epoch"] not in rec["epochs"]:
            rec["epochs"].append(cur["epoch"])
        self._live.add(key)
        return key

    def _save(self, rec: dict, on_board: bool) -> None:
        epochs = [ep for ep in rec.get("epochs") or [] if isinstance(ep, int) and not isinstance(ep, bool)] \
            if isinstance(rec.get("epochs"), list) else []
        files = [self.journal.path(ep, None) for ep in epochs]
        stamp = tuple(self._stat(f) for f in files) + (on_board, rec["status"])
        if self._seen.get(rec["key"]) == stamp:
            return
        entries, skipped = [], 0
        for e in (e for f in files if f is not None for e in read_lines(f) if number_of(e) == rec.get("number")):
            if _usable(e):                           # as written: a body that is no object is a bad line, not an empty one
                entries.append(_clean(e))
            else:
                skipped += 1
        kept = rec.get("entries") if isinstance(rec.get("entries"), list) else []
        if len(entries) < len(kept):
            # the journal of the game is not (or no longer) on this card: a record from a backup, or kept past the journal. What it
            # holds stays, entries and score; only an open game is open no more
            status = rec["status"] if rec["status"] != "open" else "open" if on_board else "interrupted"
            rec.update(status=status, saved_at=_now_iso(self.clock()))
            truncated = bool(rec.get("truncated"))
        else:
            truncated = len(entries) > MAX_ENTRIES
            periods = rec.get("periods") if isinstance(rec.get("periods"), int) and rec["periods"] > 0 else 1
            s = summary(entries, periods)
            status = s["status"] or ("open" if on_board else "discarded" if rec["status"] == "discarded" else "interrupted")
            rec.update({k: v for k, v in s.items() if k != "status"}, status=status, entries=entries[:MAX_ENTRIES],
                       truncated=truncated, skipped=skipped, saved_at=_now_iso(self.clock()))
        if not self._write(rec):
            return
        self._seen[rec["key"]] = stamp
        self.error = "truncated" if truncated else None

    def _write(self, rec: dict) -> bool:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(self.root / f"{rec['key']}.json", json.dumps(rec, ensure_ascii=False).encode("utf-8"))
        except OSError as e:
            self.error = "full" if e.errno == errno.ENOSPC else "write"
            log.warning("cup archive: game %s not saved (%s)", rec["key"], type(e).__name__)
            return False
        return True

    @staticmethod
    def _stat(f: Path | None) -> tuple:
        try:
            st = f.stat()
        except (OSError, AttributeError):
            return (None,)
        return (st.st_size, st.st_mtime_ns)

    def reload(self) -> None:
        """The folder changed under the archive (a restore added games, a failed one took them back): the games on the card count.
        A game that is being written stays."""
        with self._mu:
            found = {}
            for p in sorted(self.root.glob("*.json")) if self.root is not None and self.root.is_dir() else []:
                rec = self._load(p)
                if rec is not None:
                    found[rec["key"]] = rec
            for key in list(self.games):
                if key not in found and key not in self._live:
                    del self.games[key]
            for key, rec in found.items():
                self.games.setdefault(key, rec)

    # ---- what the routes do ---------------------------------------------------------------------------------------------
    def discarded(self, number: object) -> None:
        """"Verwerfen" of a stored game: a cup game of that number is marked so (it never comes back)."""
        with self._mu:
            for rec in self.games.values():
                if rec.get("number") == number and rec["status"] in ("open", "interrupted"):
                    rec["status"] = "discarded"
                    self._live.add(rec["key"])

    def listing(self) -> list[dict]:
        keys = ("key", "slot", "division", "division_name", "stage", "label", "nos", "games", "time_only", "teams", "status", "score",
                "shootout", "started_at", "ended_at", "saved_at")
        with self._mu:
            rows = [{**{k: r.get(k) for k in keys}, **({"u11": r["u11"]} if r.get("u11") else {})} for r in self.games.values()]
        return sorted(rows, key=lambda r: (r["started_at"] or r["saved_at"] or "", r["key"]))

    def get(self, key: str) -> dict | None:
        with self._mu:
            rec = self.games.get(key)
            return None if rec is None else {**rec, "rows": rows_of(rec)}

    def delete(self, key: str) -> bool:
        with self._mu:
            if key not in self.games or self.root is None:
                return False
            (self.root / f"{key}.json").unlink(missing_ok=True)
            del self.games[key]
            self._live.discard(key)
            self._seen.pop(key, None)
            self._scored.pop(key, None)
            return True


# ---- reading it back -------------------------------------------------------------------------------------------------------
KINDS = {"goal": "Tor", "penalty": "Strafe", "timeout": "Auszeit", "goalie": "Torhüter", "period": "Drittel", "end": "Spielende"}


def _counted(g: dict) -> bool:
    """Something was counted or sent for this U11 game: a slot without any of it stays "time only" (#508 AC3)."""
    return bool(any((g.get("score") or {}).values()) or g.get("sent") or g.get("reason") or g.get("state", "open") != "open")


def rows_of(rec: dict) -> list[dict]:
    """The goals, penalties, time-outs and period marks of the game in order, corrections applied (history.py, the Spielverlauf)."""
    out = []
    entries = [e for e in rec.get("entries") or [] if _usable(e)] if isinstance(rec.get("entries"), list) else []
    try:
        built = history.build(entries, None, float(rec.get("period_s") or 1200))
    except Exception:   # a record from elsewhere (a backup) that history cannot read: its rows stay empty, the rest is shown
        log.exception("cup archive: the rows of %s cannot be read", rec.get("key"))
        built = []
    for r in built:
        out.append({"period": r["period"], "clock": r["clock"], "tod": r.get("tod"), "kind": r["kind"], "type": r["type"],
                    "team": r["side"], "number": r["n"], "assists": [a["n"] for a in r["assists"]], "minutes": r["minutes"],
                    "penalty": r["pen_kind"], "score": r.get("score"), "reason": r.get("reason")})
    return out


CSV_HEAD = ("game", "class", "numbers", "home", "guest", "status", "period", "clock", "time", "event", "team", "number", "assists",
            "minutes", "score")
CSV_U11 = ("field", "sent", "sent_score", "reason")      # more columns, only in a file that holds counted U11 scores (#508)


def _score_text(r: object) -> str:
    """"3:2", with a shootout "2:2 (1:0)"; "" for none."""
    if not isinstance(r, dict) or not isinstance(r.get("score"), dict):
        return ""
    pair = lambda p: f"{p.get('home', 0)}:{p.get('away', 0)}"
    return pair(r["score"]) + (f" ({pair(r['shootout'])})" if isinstance(r.get("shootout"), dict) else "")


def _num(v: object) -> str:
    return "" if not isinstance(v, (int, float)) or not v else str(int(v)) if float(v).is_integer() else str(v)


def csv_of(recs: list[dict]) -> bytes:
    """The rows of the games, one line each, for typing into a scoresheet or a spreadsheet; ``;``, UTF-8 with a BOM (Excel)."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    pad = ("",) * len(CSV_U11) if any(rec.get("u11") for rec in recs) else ()
    w.writerow((*CSV_HEAD, *CSV_U11) if pad else CSV_HEAD)
    for rec in recs:
        teams = rec.get("teams") or {}
        head = (rec["key"], rec.get("division_name") or "", ",".join(map(str, rec.get("nos") or [])),
                (teams.get("home") or {}).get("name") or "", (teams.get("guest") or {}).get("name") or "", rec["status"])
        for r in rows_of(rec):
            w.writerow((*head, r["period"], r["clock"], r["tod"] or "", r["type"], r["team"] or "", "" if r["number"] is None else r["number"],
                        ",".join(map(str, r["assists"])), _num(r["minutes"]), r["score"] or "", *pad))
        u11 = rec.get("u11") or []
        for g in u11:
            w.writerow((head[0], head[1], g.get("no"), (g.get("home") or {}).get("name") or "", (g.get("away") or {}).get("name") or "",
                        head[5], "", "", "", "u11.result", "", "", "", "", _score_text(g), g.get("rink") or "", g.get("state") or "",
                        _score_text(g.get("sent")), g.get("reason") or ""))
        # the board of a U11 slot counts nothing: with counted games no 0:0 beside them
        board = "" if u11 else f"{(rec.get('score') or {}).get('home', 0)}:{(rec.get('score') or {}).get('guest', 0)}"
        w.writerow((*head, "", "", rec.get("ended_at") or "", "final", "", "", "", "", board, *pad))
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
