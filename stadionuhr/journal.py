"""The local journal: one append-only line per state action of the game, in game seconds. Works without hockey-online; it is the source of the Spielverlauf and, in P2, of what the relay receives.

Entry (JSON Lines, ``<data>/journal/<epoch>.jsonl``; a test game: ``<data>/ho/test/journal/<epoch>.jsonl``)::

    {"id": "suj_01JDZ3W6Q8K5M2R7T9V4X1Y3B6", "epoch": 3, "seq": 17, "type": "penalty.start", "period": 2,
     "elapsed": 754.6, "gs": 1954, "wall": "2026-11-23T19:42:10.123Z", "wall_ok": true, "by": "pi",
     "body": {"team": "guest", "minutes": 2, "number": 17, "kind": "2", "queued": false}}

* ``id``: ``suj_`` plus a ULID (26 characters of Crockford base32, monotonic within one millisecond), never ``#`` and
  never ``su_`` (API tokens): it becomes the hockey-online event id in P2, so a resend is idempotent end to end.
* ``epoch``: the generation of the journal, one per game: a new game ("Neues Spiel", a mode chosen at the start) starts
  the next epoch at ``seq`` 1. ``seq`` is gapless within the epoch (the relay's resend rule).
* ``gs``: absolute game seconds as hockey-online counts them, counting up over all periods; overtime counts on from
  ``periods x regular length``. ``elapsed``: seconds played in the period. ``wall_ok`` is false while the Pi's clock is
  not synchronised (wallclock.py); then no wall clock goes to hockey-online.
* Corrections name the corrected entry in ``target`` (the Spielverlauf's row sheet).

Writing: under the Scoreboard lock (the caller holds it), so the order of the lines is the order of the actions; each
line is flushed and fsynced before the action returns (the folder of a new journal file once, after its first line).
``seq`` is given when the line is on the card, so it is gapless on disk: a write that fails (full card) consumes no seq, the file is cut back to the last good line at once (and again
before the next append when that cut failed too), the entry waits in ``pending`` (the Verlauf shows it, ``head()``
reports the error) and is written first by the next successful append. The action itself always happens on the board.
A torn last line (power cut) is dropped at the next start; a bad line in the middle (left by an older build) is skipped
and every good line after it is kept. ``transaction()`` holds the entries of a multi-step action (Eisplan "Übernehmen")
and writes them only when it succeeds; a rollback drops them. ``attach`` wraps the Scoreboard's public actions: an action
that raises or changes nothing writes no line; an action called from inside another (start_clock -> next_period) is part
of the outer one. The journal is the one source of period events (the relay sends them): ``period.end`` for
every end of a live period, whatever action ended it, and ``period.start`` for the first clock start of each period
(``_period_ended``, ``_entries``). A penalty (``penalty.start``) also carries its wire ``kind`` and whether it ``queued``; a live edit
(``penalty.correct``) and a clear (``penalty.clear``) the ``target`` (that ``penalty.start``), ``ended`` and
``row_ends``; ``goal.mark`` the ``ends`` (the ``penalty.start`` the goal released, or null); ``goal.revoke`` the
``target`` (the goal the board took back); stadionuhr/journal_events.py derives them. Test journals (``test``) never outlive their game: leaving one deletes its file (only once the pointer
that names the next game is on the card; else the test keeps running and ``pointer_error`` says why), and ``_prune``
removes any other leftover under ``ho/test/journal``.
"""
from __future__ import annotations

import contextlib
import inspect
import json
import logging
import os
import secrets
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from .config import atomic_write_json
from .durable import fsync_dir
from .journal_events import PenaltyRows, penalty_rows, relay_entry, relay_fields

__all__ = ["Journal", "Ulid", "attach", "game_seconds", "relay_entry"]

log = logging.getLogger(__name__)

_B32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
KEEP_EPOCHS = 60


class Ulid:
    """ULIDs, strictly increasing from one generator (a second id in the same millisecond is the previous plus one)."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock, self._last = clock, (0, 0)
        self._mu = threading.Lock()

    def __call__(self) -> str:
        with self._mu:
            ms = int(self.clock() * 1000)
            if ms <= self._last[0]:
                ms, rnd = self._last[0], (self._last[1] + 1) & ((1 << 80) - 1)
            else:
                rnd = secrets.randbits(80)
            self._last = (ms, rnd)
        n = (ms << 80) | rnd
        return "".join(_B32[(n >> (5 * i)) & 31] for i in range(25, -1, -1))


def _period_base(board) -> float:
    """Game seconds before the current period: periods x regular length, overtime after that."""
    reg = board._regular_length or board.clock.period_length
    if board.overtime_active or board.period > board.periods:
        return board.periods * reg + max(0, board.period - board.periods - 1) * board.clock.period_length
    return (board.period - 1) * board.clock.period_length


def game_seconds(board) -> tuple[int, float]:
    """(gs, elapsed) of the board now: whole game seconds over all periods, overtime after periods x regular length."""
    elapsed = board.clock.elapsed()
    return int(_period_base(board) + elapsed + 1e-6), round(elapsed, 1)


def period_end_at(board) -> dict:
    """``{"period", "gs", "elapsed"}`` of the nominal end of the current period (hockey-online's period grid): an early
    end skips the rest of the period, its penalties run on to it (#206)."""
    length = board.clock.period_length
    return {"period": board.period, "gs": int(_period_base(board) + length + 1e-6), "elapsed": round(length, 1)}


class Journal:
    def __init__(self, data_dir: str | Path | None, *, wall: Callable[[], float] = time.time,
                 wall_ok: Callable[[], bool] = lambda: False):
        self.root = Path(data_dir) if data_dir is not None else None
        self.wall, self.wall_ok = wall, wall_ok
        self.ulid = Ulid(wall)
        self.epoch, self.seq, self.test = 1, 0, None
        self.board_mute = False               # "Tafel nicht ansteuern" of this game (kept across a restart)
        self.started: list[int] = []          # periods whose start is journaled in this epoch
        self.mem: list[dict] = []             # the entries of this epoch on the card (also without a data folder)
        self.pending: list[dict] = []         # entries not on the card yet (write failed, or held by a transaction)
        self.error: str | None = None         # the last write error while entries are pending
        self.pointer_error: str | None = None # a test journal could not end: its pointer was not saved (test runs on)
        self.listeners: list[Callable[[dict], None]] = []
        self._hold: list[list[str]] = []      # open transactions: the ids each one added
        self._good: tuple[Path, int] | None = None   # (file, size up to the last good line)
        self._new: Path | None = None         # a journal file this process created whose folder is not fsynced yet (#294)
        self._load()

    # ---- files ---------------------------------------------------------------------------------------------------
    def _dir(self, test: str | None = None) -> Path | None:
        if self.root is None:
            return None
        return self.root / "ho" / "test" / "journal" if test else self.root / "journal"

    def path(self, epoch: int | None = None, test: str | None | bool = False) -> Path | None:
        d = self._dir(self.test if test is False else test)
        return None if d is None else d / f"{self.epoch if epoch is None else epoch}.jsonl"

    def _pointer(self) -> Path | None:
        return None if self.root is None else self.root / "journal" / "current.json"

    def _load(self) -> None:
        p = self._pointer()
        if p is None or not p.exists():
            self._save_pointer()
            return
        try:
            cur = json.loads(p.read_text("utf-8"))
            self.epoch = int(cur["epoch"])
            self.test = cur.get("test") or None
            self.board_mute = bool(cur.get("board_mute"))
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("journal pointer unreadable (%s): a new epoch starts", e)
            self.epoch = self._max_epoch() + 1
            self.test = None
        self.mem = self._read(self.path())
        self.seq = self.mem[-1]["seq"] if self.mem else 0
        self.started = sorted({e["period"] for e in self.mem if e["type"] == "period.start"})
        self._prune()

    def _max_epoch(self) -> int:
        best = 0
        for d in (self._dir(None), self._dir("x")):
            for f in d.glob("*.jsonl") if d and d.exists() else []:
                if f.stem.isdigit():
                    best = max(best, int(f.stem))
        return best

    @staticmethod
    def _parse(line: bytes) -> dict | None:
        """One line as an entry; a line that starts with a torn entry and ends with a whole one gives the whole one."""
        for start in (0, line.rfind(b'{"id":')):
            if start < 0:
                continue
            try:
                e = json.loads(line[start:])
            except ValueError:
                continue
            if isinstance(e, dict) and isinstance(e.get("seq"), int) and isinstance(e.get("type"), str):
                return e
        return None

    @classmethod
    def _read(cls, path: Path | None) -> list[dict]:
        """The entries of a file. Only a torn LAST line (no newline, or not an entry) is cut off the file; a bad line in
        the middle is skipped and the good lines after it stay."""
        if path is None or not path.exists():
            return []
        data = path.read_bytes()
        lines = data.splitlines(keepends=True)
        out, good = [], len(data)
        for i, line in enumerate(lines):
            e = cls._parse(line) if line.endswith(b"\n") else None
            if e is None:
                if i == len(lines) - 1:
                    good = len(data) - len(line)
                else:
                    log.warning("journal %s: bad line %d skipped", path, i + 1)
                continue
            out.append(e)
        if good != len(data):
            log.warning("journal %s: torn last line dropped (%d bytes)", path, len(data) - good)
            try:
                os.truncate(path, good)
            except OSError as err:
                log.warning("journal %s: torn last line not cut (%s)", path, err)
        return out

    def _save_pointer(self) -> str | None:
        """None when the pointer is on the card (or there is no data folder), else the error."""
        p = self._pointer()
        if p is not None:
            try:
                atomic_write_json(p, {"epoch": self.epoch, "test": self.test, "board_mute": self.board_mute})
            except OSError as e:
                log.warning("journal pointer not saved (%s)", e)
                return f"{type(e).__name__}: {e.strerror or e}"
        return None

    # ---- epochs --------------------------------------------------------------------------------------------------
    def new_game(self, *, test: str | None = None) -> bool:
        """A new game: the next epoch, seq from 1 (``test``: the journal lives with the test game's files). Entries of
        the old game that never reached the card are dropped; the journal of a test game that ends is deleted, but only
        once the pointer that says so is on the card (one retry). When it is not, the test game keeps running on its own
        file (nothing changes), ``pointer_error`` says why and False comes back; True otherwise (a test that starts on a card
        without pointer runs anyway, ``pointer_error`` says so)."""
        old = (self.epoch, self.seq, self.started, self.mem, self.test, self.pending, self.error, self.board_mute,
               [list(ids) for ids in self._hold])
        ended, old_test = self.test, self.path() if self.test else None
        self.epoch = max(self.epoch, self._max_epoch()) + 1
        self.seq, self.started, self.mem, self.test = 0, [], [], test
        self.pending, self.error, self.board_mute = [], None, False
        for ids in self._hold:
            ids.clear()
        err = self._save_pointer() and self._save_pointer()
        if err and ended:
            (self.epoch, self.seq, self.started, self.mem, self.test, self.pending, self.error, self.board_mute,
             holds) = old
            for ids, kept in zip(self._hold, holds):
                ids[:] = kept
            self.pointer_error = f"pointer: {err}"
            log.warning("journal: the %s game could not end, its pointer was not saved (%s): it keeps running",
                        ended, err)
            return False
        if old[5]:
            log.warning("journal: %d entries of epoch %d were never written", len(old[5]), old[0])
        self.pointer_error = f"pointer: {err}" if err and test else None   # a test that starts: a restart would not know
        if old_test is not None:
            old_test.unlink(missing_ok=True)
        self._prune()
        return True

    def set_board_mute(self, on: bool) -> None:
        if self.board_mute != bool(on):
            self.board_mute = bool(on)
            self._save_pointer()

    def _prune(self) -> None:
        d = self._dir(None)
        files = sorted((f for f in d.glob("*.jsonl") if f.stem.isdigit()), key=lambda f: int(f.stem)) if d and d.exists() else []
        for f in files[:max(0, len(files) - KEEP_EPOCHS)]:
            f.unlink(missing_ok=True)
        td = self._dir("test")                # a test journal is never kept past its game
        keep = self.path() if self.test else None
        for f in td.glob("*.jsonl") if td and td.exists() else []:
            if f != keep:
                f.unlink(missing_ok=True)

    # ---- writing -------------------------------------------------------------------------------------------------
    def append(self, board, type_: str, body: dict | None = None, *, target: str | None = None,
               gs: int | None = None, at: dict | None = None) -> dict:
        """One entry for an action that just happened on ``board`` (the caller holds ``board.lock``). ``gs``: the game
        second the action belongs to when it is not now (the Torhueterwechsel sheet takes the second of the tap).
        ``at``: ``{"period", "gs", "elapsed"}`` of a moment before the action (the end of a period the action left)."""
        period = board.period
        if at is not None:
            period, gs, elapsed = at["period"], at["gs"], at["elapsed"]
        else:
            now_gs, elapsed = game_seconds(board)
            if gs is not None and gs != now_gs:
                elapsed = round(max(0.0, min(board.clock.period_length, elapsed + gs - now_gs)), 1)
            else:
                gs = now_gs
        now = self.wall()
        e = {"id": "suj_" + self.ulid(), "epoch": self.epoch, "seq": self.seq + 1, "type": type_, "period": period,
             "elapsed": elapsed, "gs": gs,
             "wall": datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
             "wall_ok": bool(self.wall_ok()), "by": "pi", "body": body or {}}
        if target:
            e["target"] = target
        del e["seq"]                          # given when the line is on the card
        if type_ == "period.start" and period not in self.started:
            self.started.append(period)
        self.pending.append(e)
        if self._hold:
            self._hold[-1].append(e["id"])
        else:
            self._flush()
        return e

    def _flush(self) -> None:
        """Writes the pending entries in order, each with the next seq; stops at the first failure (nothing consumed)."""
        while self.pending:
            e = {**self.pending[0], "seq": self.seq + 1}
            try:
                self._write(e)
            except OSError as err:              # a full card never stops the game: the entry waits for the next write
                if self.error is None:
                    log.warning("journal entry not written (%s): %d waiting", err, len(self.pending))
                self.error = f"{type(err).__name__}: {err.strerror or err}"
                return
            self.pending.pop(0)
            self.seq += 1
            self.mem.append(e)
            for fn in list(self.listeners):
                try:
                    fn(e)
                except Exception:               # a listener never breaks an action
                    log.exception("journal listener failed")
        if self.error is not None:
            log.warning("journal writes again")
        self.error = None

    def _write(self, e: dict) -> None:
        p = self.path()
        if p is None:
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        if self._good is None or self._good[0] != p:
            data = p.read_bytes() if p.exists() else b""
            self._good = (p, data.rfind(b"\n") + 1)        # up to the last whole line
        good = self._good[1]
        if p.exists() and p.stat().st_size != good:
            os.truncate(p, good)                # a line left torn by a failed write (whose own cut failed)
        line = json.dumps(e, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        if not p.exists():
            self._new = p                       # its name lives in the folder: fsynced once its first line is on the card
        try:
            with open(p, "ab") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            with contextlib.suppress(OSError):
                if p.stat().st_size != good:
                    os.truncate(p, good)        # never a torn line in the middle of the file
            raise
        self._good = (p, good + len(line))
        if self._new == p:
            fsync_dir(p.parent)                 # once per new file (#294); a failure is logged, never raised
            self._new = None

    @contextlib.contextmanager
    def transaction(self):
        """The entries of the block are written only when it ends without an exception; on an exception they are
        dropped (the caller rolls the board back). Call it with ``board.lock`` held for the whole block."""
        ids: list[str] = []
        self._hold.append(ids)
        try:
            yield
        except BaseException:
            gone = set(ids)
            self.pending = [e for e in self.pending if e["id"] not in gone]
            raise
        finally:
            self._hold.pop()
        if not self._hold:
            self._flush()

    # ---- reading -------------------------------------------------------------------------------------------------
    def since(self, after_seq: int = 0) -> list[dict]:
        """Entries of this epoch on the card with seq > after_seq (the outbox of P2 resends from here: gapless)."""
        return [dict(e) for e in self.mem if e["seq"] > after_seq]

    def entries(self) -> list[dict]:
        """Every entry of this epoch in action order, also those not on the card yet (``seq`` None): the Verlauf."""
        return [dict(e) for e in self.mem] + [{**e, "seq": None} for e in self.pending]

    def get(self, entry_id: str) -> dict | None:
        return next((e for e in self.entries() if e["id"] == entry_id), None)

    def mark(self) -> tuple[int, int]:
        """(epoch, seq) after every entry of this epoch, written or still waiting for the card: the entries that wait get
        the next seqs in order (outside a transaction, which the caller rules out by holding ``board.lock``)."""
        return self.epoch, self.seq + len(self.pending)

    def head(self) -> dict:
        return {"epoch": self.epoch, "seq": self.seq, "test": self.test, "pending": len(self.pending),
                "error": self.error or self.pointer_error}

    def goalies(self) -> dict:
        """Per team the goalkeeper state from the goalie.change entries (row deletions applied): ``{"empty": bool,
        "number": the goalie in net or the last one before the net was emptied}``."""
        out = {s: {"empty": False, "number": None} for s in ("home", "guest")}
        entries = self.entries()
        gone = {e.get("target") for e in entries if e["type"] == "row.delete"}
        for e in entries:
            b = e.get("body") or {}
            if e["type"] != "goalie.change" or e["id"] in gone or b.get("team") not in out:
                continue
            g = out[b["team"]]
            if b.get("action") == "empty":
                g["empty"] = True
            else:
                g["empty"], g["number"] = False, b.get("number", g["number"])
        return out


# ---- attaching to the Scoreboard -------------------------------------------------------------------------------------
def _probe(board) -> dict:
    gs, elapsed = game_seconds(board)
    return {"version": board.version, "phase": board.phase, "period": board.period, "running": board.clock.running,
            "elapsed": board.clock.elapsed(), "pregame": board.pregame_active, "resumes": board.intermission_resumes,
            "at": {"period": board.period, "gs": gs, "elapsed": elapsed}, "end": period_end_at(board),
            "final": board.phase == "final" and not board.decision_pending, "pens": penalty_rows(board)}


def _args(fn, a, kw) -> dict:
    try:
        bound = inspect.signature(fn).bind(*a, **kw)
    except TypeError:
        return {}
    out = {}
    for k, v in bound.arguments.items():
        if k in ("now", "self"):
            continue
        if k == "pid":                  # a penalty named by its stable id (#121): a list in the line, absent when not used
            if isinstance(v, (tuple, list)) and all(isinstance(x, int) and not isinstance(x, bool) for x in v):
                out[k] = list(v)
            continue
        if v is None or isinstance(v, (bool, int, float, str)):
            out[k] = v
    return out


# action -> journal type; actions with their own rule are handled in _entries
SIMPLE = {
    "begin_game": "pregame.begin", "back_to_pregame": "pregame.back", "undo_period_end": "period.reopen",
    "set_clock_display": "clock.set", "set_period": "period.set", "set_score": "score.set",
    "add_penalty": "penalty.start", "edit_penalty": "penalty.correct", "clear_penalty": "penalty.clear",
    "set_penalty": "penalty.set", "edit_misconduct": "misconduct.correct", "clear_misconduct": "misconduct.clear",
    "undo_release": "penalty.unrelease", "call_timeout": "timeout", "undo_timeout": "timeout.undo", "start_intermission": "intermission.start",
    "start_overtime": "overtime.start", "start_shootout": "shootout.start", "attempt": "shootout.attempt",
    "undo_attempt": "shootout.undo", "finish_shootout": "shootout.finish", "end_game": "game.end",
    "change_preset": "preset.change", "change_preset_midgame": "preset.change", "next_period": "period.next",
}
SPECIAL = ("start_clock", "stop_clock", "end_period", "goal", "abort_game", "stop_for_game_event")
# actions that stop the running game clock as part of a game event (#355): their stop is a ``clock.run`` as the Start/Stop
# key writes it, first, at the same game time as the event's own entry
EVENT_STOPS = ("goal", "add_penalty", "call_timeout", "stop_for_game_event")


def _live(p: dict) -> bool:
    """A period is on: phase "game" after the first faceoff, or a break in the middle of it (Start resumes it)."""
    return (p["phase"] == "game" and not p["pregame"]) or (p["phase"] == "intermission" and p["resumes"])


def _period_ended(name: str, before: dict, after: dict) -> bool:
    """The action ended the period that was on (the one source of ``period.end``): the board left a
    live period (``_live``) for its break, the final (clock, "Drittel beenden", a sudden-death goal, "Spiel beenden") or,
    by "Naechstes Drittel", the next period. Going into a break in the middle of a period, or back out of it, ends
    nothing, nor does a "set period" correction. Exactly once per end: a period that is not live cannot end; a reopened
    one ("Drittelende rueckgaengig", a sudden-death goal taken back) is live again and ends again."""
    if not _live(before):
        return False
    if after["period"] != before["period"]:
        return name == "next_period"
    if after["phase"] == "intermission":
        return not after["resumes"]
    return after["phase"] in ("final", "shootout")


def _entries(name: str, before: dict, after: dict, args: dict, journal: Journal) -> list[tuple[str, dict, dict | None]]:
    """(type, body, at) of the entries of one action, in order; ``at`` None is now (after the action)."""
    out: list[tuple[str, dict, dict | None]] = []
    ended = _period_ended(name, before, after)
    if ended:
        # the period's nominal end (#206): now (the board stands at it), or when the action moved on to the next period
        # ("Naechstes Drittel" from a live period), the end of the period it left, the same entry as "Drittel beenden"
        at = before["end"] if after["period"] != before["period"] else None
        out.append(("period.end", {"period": before["period"]}, at))
    if name == "start_clock":
        if not before["running"] and after["running"]:
            if after["period"] not in journal.started:     # the first start of this period, wherever its clock stood
                out.append(("period.start", {"period": after["period"]}, None))
            out.append(("clock.run", {"running": True}, None))
    elif name == "stop_clock":
        if before["running"] and not after["running"]:
            out.append(("clock.run", {"running": False}, None))
    elif name == "end_period":
        pass                                                # its period.end is the one above (once per end)
    elif name == "start_intermission" and after["phase"] != "intermission":
        pass                                                # the request ended the game (last period): no intermission
    elif name == "next_period" and after["period"] == before["period"]:
        pass                                                # the request ended the last period's game: no next period
    elif name == "abort_game":
        pass                                                # its game.end (with the reason) is the one below
    elif name == "end_game" and before["final"]:
        pass                                                # "Spiel beenden" after a decided final (#331): its game.end
                                                            # was written at the period end, once per game
    elif name == "goal":
        out.insert(0, ("goal.mark" if args.get("delta", 1) > 0 else "goal.revoke", {"team": args.get("team")}, None))
    elif name == "stop_for_game_event":
        pass                                                # only its clock.run below
    else:
        out.append((SIMPLE[name], args, None))
    if name in EVENT_STOPS and before["running"] and not after["running"] and not ended:
        # the event stopped the clock (#355); a sudden-death goal ends the period instead (its period.end: a clock end
        # writes no clock.run either)
        out.insert(0, ("clock.run", {"running": False}, None))
    if name not in ("end_game",) and after["final"] and not before["final"]:
        out.append(("game.end", {"reason": "aborted"} if name == "abort_game" else {}, None))
    return out


def attach(board, journal: Journal, *, on_new_game: Callable[[], None] | None = None) -> None:
    """Wraps the Scoreboard's actions so each one that changed the game writes its entries. ``reset`` (and a mode chosen
    at the start, which resets) starts a new epoch. Call it after any other wrapper of the same methods (server.py
    wraps start_clock for the restore hold), so an action refused there writes nothing."""
    depth = threading.local()
    rows = PenaltyRows()

    def wrap(name: str) -> None:
        orig = getattr(board, name)

        def wrapped(*a, **kw):
            with board.lock:
                d = getattr(depth, "n", 0)
                before = _probe(board) if d == 0 else None
                depth.n = d + 1
                try:
                    result = orig(*a, **kw)
                finally:
                    depth.n = d
                if before is not None and board.version != before["version"]:
                    args = _args(orig, a, kw)
                    for typ, body, at in _entries(name, before, _probe(board), args, journal):
                        body, target = relay_fields(typ, body, before, args, board, rows, journal)
                        rows.learn(typ, journal.append(board, typ, body, target=target, at=at), before, board)
                return result
        setattr(board, name, wrapped)

    for name in (*SIMPLE, *SPECIAL):
        if hasattr(board, name):
            wrap(name)

    orig_import = board.import_state

    def import_state(*a, **kw):
        with board.lock:
            r = orig_import(*a, **kw)
            if any(e["type"] == "penalty.start" for e in journal.entries()):
                log.warning("board state imported: the penalty rows of earlier penalties are not tracked any more "
                            "(their edits and ends are not sent to hockey-online)")
            rows.reset()
            return r
    board.import_state = import_state

    orig_reset = board.reset

    def reset(*a, **kw):
        with board.lock:
            r = orig_reset(*a, **kw)
            journal.new_game()
            rows.reset()
            if on_new_game is not None:
                on_new_game()
            return r
    board.reset = reset
