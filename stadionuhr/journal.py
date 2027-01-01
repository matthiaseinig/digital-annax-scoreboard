"""The local journal: one append-only line per state action of the game, in game seconds. Works without hockey-online; it is the source of the Spielverlauf and, in P2, of what the relay receives.

Entry (JSON Lines, ``<data>/journal/<epoch>.jsonl``; a test game: ``<data>/ho/test/journal/<epoch>.jsonl``)::

    {"id": "suj_01JDZ3W6Q8K5M2R7T9V4X1Y3B6", "epoch": 3, "seq": 17, "type": "penalty.start", "period": 2,
     "elapsed": 754.6, "gs": 1954, "wall": "2026-11-23T19:42:10.123Z", "wall_ok": true, "by": "pi",
     "body": {"team": "guest", "minutes": 2, "number": 17, "kind": "2", "queued": false}}

* ``id``: ``suj_`` plus a ULID (26 characters of Crockford base32, monotonic within one millisecond), never ``#`` and
  never ``su_`` (API tokens): it becomes the hockey-online event id in P2, so a resend is idempotent end to end.
* ``epoch``: the generation of the journal: every reset of the board ("Neues Spiel", a mode, a practice) starts the next
  epoch at ``seq`` 1. ``seq`` is gapless within the epoch (the relay's resend rule). It only ever rises.
* ``game``: the number of the game the entry belongs to (``number_of``), written only when it is not the epoch (#433). It is what
  hockey-online tells the games apart by (#419). See "The game number" below.
* ``local``: true for an entry written by 2.0 in a game that was time only: it never goes to hockey-online.
* ``gs``: absolute game seconds as hockey-online counts them, counting up over all periods; overtime counts on from
  ``periods x regular length``. ``elapsed``: seconds played in the period. ``wall_ok`` is false while the Pi's clock is
  not synchronised (wallclock.py); then no wall clock goes to hockey-online.
* Corrections name the corrected entry in ``target`` (the Spielverlauf's row sheet).

Writing: under the Scoreboard lock (the caller holds it), so the order of the lines is the order of the actions; each
line is flushed and fsynced before the action returns (the folder of a new journal file once, after its first line).
``seq`` is given when the line is on the card, so it is gapless on disk: a write that fails (full card) consumes no seq, the file is cut back to the last good line at once (and again
before the next append when that cut failed too), the entry waits in ``pending`` (the Verlauf shows it, ``head()``
reports the error) and is written first by the next successful append. The action itself always happens on the board.
A torn last line (power cut) is dropped at the next start; a damaged line is mended where the rest of the file says what it was
(``_mend``), else skipped, and every good line after it is kept. ``transaction()`` holds the entries of a multi-step action (Eisplan "Übernehmen")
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

The game number (#433), ``Journal.game``: a value of its own next to the epoch, because the epoch names files and orders
entries and so can never go back, and the number must.

* A new game takes its epoch as its number. ``export_state`` of an attached board carries it (``game_no``), so game.json and the
  marker of an update hold it, read in one hold with the game; ``import_state`` ("Spiel fortsetzen", also after an
  accidental "Neues Spiel" or a mode) goes back to it: the epoch stays, the entries from then on carry the old number.
* After a restart the board is fresh and the journal's game is not on it (``_away``). The first thing that makes the board another
  game than that one (an entry, a save, the end of the wait for "Spiel fortsetzen" or of a stored warm-up for the clock, #420)
  draws a new number, in the same epoch.
* No number is given twice: a new one is above every epoch and number the card knows. One that is not an epoch of the
  pointer is kept by an (empty) journal file of its name, which 1.9.7 steps over too. Until the card has taken it no clock
  position carries it (``number_on_card``); an entry is on the card before it goes anywhere.
* After every restore of a backup with a link or a number the next new game is far above all numbers known, at a random distance
  (``_jump``): another clock may have given more on that link since the backup, or may hold the same backup. ``since``: a link
  this clock did not hold counts in another clock's numbers: the game on the board is a new one too, and a save from before
  has no number any more (``take_over``). With the link it holds the game on the board keeps its number (``at_least``). The
  numbers are on the card before the config is, so a power cut between the two never leaves a link with numbers of another
  clock; a config that is refused or rolled back puts them back (``put_back``).
* One bound for every number read (``NUMBER_MAX``, ``is_number``): above it is damage and ignored.
* On the journal of a local test (a practice) the practice's own number is the epoch. Nothing with it leaves the clock (``local``,
  #441). A real game that has to run on such a journal (the card took no pointer) has another number, so it is sent.
* Two games can share an epoch (the one before a restart and the one begun on the fresh board). The ``period.start`` of a
  period the epoch has had already is marked ``numbered``: it completes the game for a relay that takes the number, and a
  relay that knows the epochs only never gets it (1.9.7 wrote none).
"""
from __future__ import annotations

import contextlib
import inspect
import json
import logging
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path

from .config import atomic_write_json
from .durable import fsync_dir
from .journal_events import PenaltyRows, penalty_rows, relay_entry, relay_fields

__all__ = ["GAME_KEY", "Journal", "Ulid", "attach", "game_seconds", "number_of", "relay_entry"]

log = logging.getLogger(__name__)

_B32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
KEEP_EPOCHS = 60
GAME_KEY = "game_no"          # the game number in a stored game (export_state of an attached board)
ROWS_KEY = "relay_rows"       # per team the penalty.start of each penalty row (#465): see attach
LINK_TEST = "manual-test"     # a HockeyOnline test game: it may use the link. Every other kind of test stays on the clock
NUMBER_MAX = 2 ** 30          # the one bound of every number and epoch read or given; above it is damage (the relay takes 2 ** 31)
GAP, SPREAD = 1000, 2 ** 22   # numbers left out where the clock cannot know which ones were given: see _jump
RETRY_S = 1.0                 # a number the card did not take: tried again this often
# the entries of a game that only prepare it (#564): "Spiel beginnen", "Zurück ins Pregame", a mode chosen. Any other entry of a game
# says it was played (its clock ran, a goal, a penalty, a correction), also when the board was put back to 0:0 at 00:00 since
PREPARATION = frozenset({"pregame.begin", "pregame.back", "preset.change"})


def number_of(entry: dict) -> int:
    """The number of the game a journal entry belongs to; a line without one (1.9.7, and every game never resumed): its epoch."""
    n = entry.get("game")
    return n if is_number(n) else entry["epoch"]


def is_number(n: object) -> bool:
    """A game number (or an epoch) that can be one. Anything else is damage, wherever it was read."""
    return isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= NUMBER_MAX


def _jump() -> int:
    """How far above every known number this clock goes on when another one may have given more: GAP (more games than any backup
    is old) and a random distance, so two spares with the same backup do not meet. Two clocks that each give 500 numbers
    in a season share one with a chance of (500 + 500) / 2 ** 22, 1 in 4000; NUMBER_MAX is 255 of the widest jumps away,
    about 510 on average: more than 12 seasons with 20 restores each, 25 on average."""
    return GAP + 1 + secrets.randbelow(SPREAD)


def _finite(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e9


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
        self.game = 1                         # the number of the game on the board (module doc); set it through the methods only
        self._since = 0                       # numbers up to here are another clock's (take_over)
        self._top = 0                         # the highest number given in this process
        self._card = 0                        # ... and the highest one the card keeps from being given again
        self._away = False                    # after a restart: the board does not show the game ``game`` names
        self._stale = False                   # the card still has the pointer of a restore that was taken back (put_back)
        self._retry_at = float("-inf")
        self._practice = False                # see practice_on_board
        self.board_mute = False               # "Tafel nicht ansteuern" of this game (kept across a restart)
        self._keep_mute = False               # the next new game keeps the mute (keeping_mute)
        self._practice_mute = False           # the mute came from a practice into this epoch (practice_mute)
        self._own_mute = False                # the operator muted this game by hand, off a practice (practice_mute)
        self.started: list[int] = []          # periods whose start is journaled in this epoch
        self.begun: set[int] = set()          # periods of the game on the board that have their start
        self.mem: list[dict] = []             # the entries of this epoch on the card (also without a data folder)
        self.pending: list[dict] = []         # entries not on the card yet (write failed, or held by a transaction)
        self.error: str | None = None         # the last write error while entries are pending
        self.pointer_error: str | None = None # a test journal could not end: its pointer was not saved (test runs on)
        self.listeners: list[Callable[[dict], None]] = []
        self._hold: list[list[str]] = []      # open transactions: the ids each one added
        self._good: tuple[Path, int] | None = None   # (file, size up to the last good line)
        self._new: Path | None = None         # a journal file this process created whose folder is not fsynced yet (#294)
        self._before: tuple[tuple, list[dict]] | None = None   # (game, epoch, test), its entries in older files (#445)
        self._load()

    @property
    def practice_on_board(self) -> bool:
        """The game on the board is a practice: it is never saved (#229, Engine.practice_on_board). Only while the journal
        says so too: when in doubt a game is saved. False on a practice journal that could not end (the card took no
        pointer) once the board holds another game: after a reset (``attach``), the resume of the stored game or a
        restart (server.py, #397). Set under the Scoreboard lock only."""
        return self._practice and self.test == "practice"

    @practice_on_board.setter
    def practice_on_board(self, on: bool) -> None:
        self._practice = bool(on)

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
        """What is on the card. No damage there stops the start: a pointer or a journal file that cannot be read starts a new
        epoch, far above every number the card still shows."""
        p = self._pointer()
        if p is None:
            return
        if not os.path.exists(p) and not self._max_epoch():
            self._save_pointer()              # a new clock
            return
        cur: object = None
        try:
            cur = json.loads(p.read_text("utf-8"))
            test = cur.get("test") or None
            if not is_number(cur["epoch"]) or test not in (None, LINK_TEST, "practice"):
                raise ValueError("no epoch or no kind of test")
            self.epoch, self.test = cur["epoch"], test
            self.mem, self.seq = self._read(self.path(), self.epoch)
            self.board_mute = bool(cur.get("board_mute"))
            self._practice_mute = cur.get("practice_mute") is True
            self._own_mute = cur.get("own_mute") is True
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
            log.warning("journal pointer or file unreadable (%s): a new epoch starts", e)
            cur = cur if isinstance(cur, dict) else {}
            self._top = max([self._top, *(cur[k] for k in ("epoch", "game", "since") if is_number(cur.get(k)))])
            self.epoch, self.test, self.mem, self.seq = 1, None, [], 0
            self.epoch = self._next(_jump())  # an epoch without entries left no file: step over it
            cur = {"since": cur.get("since")}
        self.practice_on_board = self.test == "practice"
        self._load_number(cur)
        if "epoch" not in cur:
            self._save_pointer()
        self.started = sorted({e["period"] for e in self.mem if e["type"] == "period.start"})
        self._prune()

    def _load_number(self, cur: dict) -> None:
        """The number of the journal's game from the pointer, else from the last line (a pointer 1.9.7 wrote, or a test
        journal's), else the epoch."""
        since, game = cur.get("since"), cur.get("game")
        self._since = since if is_number(since) else 0
        self.game = game if is_number(game) else number_of(self.mem[-1]) if self.mem else self.epoch
        # a game never begun goes on as the fresh board, unless the pointer is damaged there: its number is not certain then
        keys = {"epoch", "test", "board_mute", "practice_mute", "own_mute", "game", "since"}
        lost = (game is not None and not is_number(game)) or not set(cur) <= keys
        self._away = lost or any(number_of(e) == self.game for e in self.mem)
        self._top = max([self.epoch, self.game, self._since, self._top, *map(number_of, self.mem)])
        self._card = max(cur.get("epoch", 0), self._max_epoch())
        self._keep(self._top)

    @staticmethod
    def _names(d: Path | None) -> list[Path]:
        try:
            return [d / n for n in os.listdir(d) if n.endswith(".jsonl")] if d is not None else []
        except OSError:                       # no such folder (yet), or not readable
            return []

    def _files(self) -> list[tuple[int, Path]]:
        """Every journal file, also of a test and the empty ones that only keep a number, with its number."""
        fs = [f for d in (self._dir(None), self._dir("x")) for f in self._names(d) if f.stem.isascii() and f.stem.isdigit()]
        return [(int(f.stem), f) for f in fs if is_number(int(f.stem))]

    def _max_epoch(self) -> int:
        return max((n for n, _ in self._files()), default=0)

    @staticmethod
    def _parse(line: bytes) -> dict | None:
        """One line as an entry; a line that starts with a torn entry and ends with a whole one gives the whole one."""
        for start in (0, line.rfind(b'{"id":')):
            if start < 0:
                continue
            try:
                e = json.loads(line[start:])
            except (ValueError, RecursionError):
                continue
            if isinstance(e, dict) and isinstance(e.get("type"), str):
                return e
        return None

    @staticmethod
    def _mend(e: dict, epoch: int) -> dict | None:
        """The entry of a damaged line as far as it is certain: the name of the file says the epoch (``epoch``, also for the
        file of an older one, #481), the body of a period's start and end its period. None when a field that everything needs
        is gone. The same entry when nothing is wrong."""
        body = e.get("body") or {}
        if not isinstance(body, dict):
            return None
        fix: dict = {}
        if not is_number(e.get("epoch")) or e["epoch"] != epoch:
            fix["epoch"] = epoch
        if not is_number(e.get("period")) and e["type"] in ("period.start", "period.end"):
            fix["period"] = body.get("period")
        if e.get("wall_ok"):
            try:
                datetime.fromisoformat(e["wall"].replace("Z", "+00:00")).astimezone()
            except (ValueError, KeyError, AttributeError, TypeError, OverflowError, OSError):
                fix["wall_ok"] = False
        e = {**e, **fix} if fix else e
        ok = isinstance(e.get("id"), str) and is_number(e.get("period")) and _finite(e.get("gs")) and _finite(e.get("elapsed"))
        return e if ok else None

    def _read(self, path: Path, epoch: int) -> tuple[list[dict], int]:
        """The entries of the file of ``epoch`` and the last seq given in it. Only a torn LAST line (no newline) is cut off the file. A
        damaged line is mended or skipped, and stays in the file; its seq is never given again (the relay's outbox remembers
        how far it took them). The good lines after it stay."""
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            return [], 0
        lines = data.splitlines(keepends=True)
        out, good, seq = [], len(data), 0
        for i, line in enumerate(lines):
            if not line.endswith(b"\n"):
                if i == len(lines) - 1:
                    good = len(data) - len(line)
                else:
                    log.warning("journal %s: bad line %d skipped", path, i + 1)
                continue
            raw = self._parse(line)
            if raw is None:
                seq += 1
                log.warning("journal %s: bad line %d skipped", path, i + 1)
                continue
            e = self._mend(raw if is_number(raw.get("seq")) else {**raw, "seq": seq + 1}, epoch)      # gapless: the next one
            seq = max(seq, raw["seq"] if is_number(raw.get("seq")) else seq + 1)
            if e is not raw:
                log.warning("journal %s: damaged line %d %s", path, i + 1, "skipped" if e is None else "mended")
            if e is not None:
                out.append(e)
            elif is_number(raw.get("game")):
                self._top = max(self._top, raw["game"])
        if good != len(data):
            log.warning("journal %s: torn last line dropped (%d bytes)", path, len(data) - good)
            try:
                os.truncate(path, good)
            except OSError as err:
                log.warning("journal %s: torn last line not cut (%s)", path, err)
        return out, seq

    def _save_pointer(self) -> str | None:
        """None when the pointer is on the card (or there is no data folder), else the error."""
        p = self._pointer()
        if p is not None:
            cur = {"epoch": self.epoch, "test": self.test, "board_mute": self.board_mute}
            if self.board_mute and self._practice_mute:
                cur["practice_mute"] = True   # only then: every other pointer is the one of 2.0.1 (#518)
            elif self.board_mute and self._own_mute and self.test == "practice":
                cur["own_mute"] = True        # only on a practice's journal that could not end: else it reads as one (#518)
            if self.game != self.epoch:
                cur["game"] = self.game
            if self._since:
                cur["since"] = self._since
            try:
                atomic_write_json(p, cur)
                self._card, self._stale = max(self._card, self.epoch), False
            except OSError as e:
                log.warning("journal pointer not saved (%s)", e)
                return f"{type(e).__name__}: {e.strerror or e}"
        return None

    # ---- the game number (under the Scoreboard lock, like every change here) --------------------------------------
    def top(self) -> int:
        """The highest number that may have been given: a new one is above it."""
        return max(self.epoch, self.game, self._since, self._top, self._card, self._max_epoch())

    def _next(self, gap: int = 1) -> int:
        """A number never given, ``gap`` above the highest one that may have been. Only damage brings them to NUMBER_MAX
        (``_jump``): from then on every one is drawn, so the numbering never ends (one of a thousand given ones again: 1 in
        500 000)."""
        n = self.top() + gap
        if n > NUMBER_MAX:
            log.warning("journal: a damaged game number is at the end of the numbers: the next one is drawn")
            half = NUMBER_MAX // 2
            known = {self.epoch, self.game, self._top, *(x for x, _ in self._files()), *map(number_of, self.mem)}
            self._since = self._since if self._since <= half else 0      # every later number is above it
            n = self._since
            while n == self._since or n in known:
                n = self._since + 1 + secrets.randbelow(half)
        return n

    def _keep(self, n: int) -> bool:
        """Number ``n`` is never given again, also after a power cut: the pointer's epoch, else a journal file of its name."""
        if self.root is None or n <= self._card:
            return True
        f, before = self._dir(None) / f"{n}.jsonl", self._dir(None) / f"{self._card}.jsonl"
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            with open(f, "ab") as fd:
                os.fsync(fd.fileno())
        except OSError as e:
            log.warning("journal: the card does not take the game number %d (%s)", n, e)
            return False
        fsync_dir(f.parent)
        if self._card > self.epoch:           # only the highest one is kept: at most one empty file, never a pile
            with contextlib.suppress(OSError):
                if before.stat().st_size == 0:
                    before.unlink()
        self._card = n
        return True

    def _set_game(self, n: int) -> None:
        self.game, self._away = n, False
        self._top = max(self._top, n)
        self._keep(n)
        if self.test is None:                 # a test journal's pointer is as it was: its lines say the number
            self._save_pointer()

    def new_number(self) -> None:
        """The board holds another game than the journal's, and the epoch goes on: a number never given."""
        self.begun = set()
        self._set_game(self._next())

    def leave(self) -> None:
        """The game from before the restart does not come back to the board (a no-op when it did, or when there was none)."""
        if self._away:
            self.new_number()

    def stored(self, n: object) -> None:
        """At the start: the number in the stored game. The card may have taken it and not the pointer."""
        if is_number(n) and n > self._since:
            self._top = max(self._top, n)
            self._keep(n)
            # (above a game never begun: the journal was lost, and with it which numbers were given)
            self._away = self._away or n == self.game or (n > self.game and not self.mem)

    def resume(self, n: object, begun: set[int] = frozenset()) -> None:
        """The stored game ``n`` is on the board again, with the periods ``begun``. Without a number (stored by 1.9.7) it is
        the journal's own game right after a restart; once something else began its number is not known any more and it
        gets a new one."""
        if is_number(n) and n > self._since:
            if n == self.game:
                self._away = False
            else:
                self._set_game(n)
        elif self._away and not self._since:
            self._away = False
        else:
            self.new_number()
        self.begun = set(begun) | {e["period"] for e in self.entries()
                                   if e["type"] == "period.start" and number_of(e) == self.game}

    def at_least(self, floor: int, *, fresh: bool = False) -> None:
        """A backup was restored, ``floor`` the highest number it knows (0: none), and the link stays: another clock may have
        given more on it, so the next new game is far above all of them. The game on the board keeps its number; a
        ``fresh`` board nothing was entered on is the next new game. OSError when the card does not take it."""
        was = self.numbers()
        self._top = max(self._top, floor)
        n = self._top = self._next(_jump())
        if fresh and self.test is None and not self._away and not any(number_of(e) == self.game for e in self.entries()):
            self.game, self.begun = n, set()
        self._on_card(n, was)

    def take_over(self, floor: int) -> None:
        """A link of another clock comes with its backup, ``floor`` as in ``at_least``. From here on this clock counts above all
        that one may have given since: also the game on the board is a new one for hockey-online (but a practice stays what
        it is, #441), and a save from before has no number any more. OSError when the card does not take it."""
        was = self.numbers()
        self._top = max(self._top, floor)
        n = self._top = self._next(_jump())
        self._since = n - 1
        if not self.local:
            self.game, self._away = n, False
        self._on_card(n, was)

    def _on_card(self, n: int, was: tuple) -> None:
        if not self._keep(n) or (self.numbers() != was and self._save_pointer()):
            _, self.game, self._since, self._away = was
            raise OSError("the game number could not be saved")

    def numbers(self) -> tuple[int, int, int, bool]:
        """For ``put_back``: what a restore changes."""
        return self.epoch, self.game, self._since, self._away

    def put_back(self, was: tuple, now: tuple) -> None:
        """The config of a restore was refused or rolled back: the numbers are as before it (``was``), unless another game began
        since (``now``: right after ``at_least`` or ``take_over``). The numbers left out stay so. A pointer the card refuses
        now is tried again (``number_on_card``); a restart before that gives a new number, never one twice."""
        if was != now and self.numbers() == now:
            _, self.game, self._since, self._away = was
            self._stale = self._save_pointer() is not None

    @property
    def played(self) -> bool:
        """The game on the board has an entry."""
        return not self._away and any(number_of(e) == self.game for e in self.mem)

    def began(self) -> bool:
        """The game ``game`` was played (#564): it has an entry that is not only its preparation (``PREPARATION``), in this epoch
        or in an older one it came back from. Also asked for the game a restart took off the board (``on_board`` None): its
        number is still ``game`` then. Under the Scoreboard lock (``game_entries``)."""
        return any(e["type"] not in PREPARATION for e in self.game_entries())

    def on_board(self) -> int | None:
        """The number of the game on the board; None for the fresh board after a restart, which is no game yet."""
        return None if self._away else self.game

    def number_on_card(self) -> int | None:
        """``on_board`` for the wire: also None until the card keeps the number from being given again."""
        if self._stale and time.monotonic() >= self._retry_at:
            self._retry_at = time.monotonic() + RETRY_S
            self._save_pointer()
        if self._away:
            return None
        if self.game > self._card:
            now = time.monotonic()
            if now < self._retry_at:
                return None
            if not self._keep(self.game):
                self._retry_at = now + RETRY_S
                return None
        return self.game

    @property
    def local(self) -> bool:
        """A practice (or any test that is not HockeyOnline's) is on the board: nothing of it goes to a scoresheet."""
        return self.test not in (None, LINK_TEST) and self.game == self.epoch

    def local_entry(self, e: dict) -> bool:
        """The entry, one of this epoch, was written in a local test or a game that is time only. Told from the line alone, so also
        after a restart."""
        return e.get("local") is True or (self.test not in (None, LINK_TEST) and number_of(e) == self.epoch)

    def test_again(self) -> None:
        """Another test of the kind whose journal could not end: it runs on that journal, under the journal's own number."""
        self.game, self._away, self.begun = self.epoch, False, set()

    # ---- epochs --------------------------------------------------------------------------------------------------
    def new_game(self, *, test: str | None = None) -> bool:
        """A new game: the next epoch, seq from 1 (``test``: the journal lives with the test game's files). Entries of
        the old game that never reached the card are dropped; the journal of a test game that ends is deleted, but only
        once the pointer that says so is on the card (one retry). When it is not, the test game keeps running on its own
        file (nothing changes), ``pointer_error`` says why and False comes back; True otherwise (a test that starts on a card
        without pointer runs anyway, ``pointer_error`` says so). A file the card does not delete changes nothing: it goes
        with the next new game or at the next start (``_prune``)."""
        old = (self.epoch, self.seq, self.started, self.mem, self.test, self.pending, self.error, self.board_mute,
               self._practice_mute, self._own_mute, [list(ids) for ids in self._hold])
        number = self.game, self._away, self.begun
        ended, old_test = self.test, self.path() if self.test else None
        self.epoch = self.game = self._next()
        self._away, self.begun = False, set()
        self.seq, self.started, self.mem, self.test = 0, [], [], test
        # a kept mute stays a practice's when it was one: in the practice's journal, or carried from it before; the
        # operator's own stays the operator's (#518)
        self._practice_mute = self._keep_mute and not self._own_mute and (ended == "practice" or self._practice_mute)
        self._own_mute = self._keep_mute and self._own_mute
        self.pending, self.error, self.board_mute = [], None, self._keep_mute
        for ids in self._hold:
            ids.clear()
        err = self._save_pointer() and self._save_pointer()
        if err and ended:
            (self.epoch, self.seq, self.started, self.mem, self.test, self.pending, self.error, self.board_mute,
             self._practice_mute, self._own_mute, holds) = old
            self.game, self._away, self.begun = number
            for ids, kept in zip(self._hold, holds):
                ids[:] = kept
            self.pointer_error = f"pointer: {err}"
            log.warning("journal: the %s game could not end, its pointer was not saved (%s): it keeps running",
                        ended, err)
            return False
        self._top = self.game
        self._keep(self.game)                 # a pointer the card did not take: the number is kept all the same
        if old[5]:
            log.warning("journal: %d entries of epoch %d were never written", len(old[5]), old[0])
        if test:
            self.practice_on_board = test == "practice"
        self.pointer_error = f"pointer: {err}" if err and test else None   # a test that starts: a restart would not know
        if old_test is not None:
            self._remove(old_test)
        self._prune()
        return True

    @contextlib.contextmanager
    def keeping_mute(self, on: bool) -> Iterator[None]:
        """A new game inside keeps "Tafel nicht ansteuern" when ``on`` (#503: the removal of a muted game, server.py
        remove_game): its epoch is muted in the one pointer save that starts it, so no power cut finds the new epoch on
        the card unmuted. Every other new game ends the mute. Under the Scoreboard lock, held through the block."""
        self._keep_mute = bool(on)
        try:
            yield
        finally:
            self._keep_mute = False

    @property
    def practice_mute(self) -> bool:
        """"Tafel nicht ansteuern" is a practice's: set in a practice whose journal is still the one on the card, or carried
        from it into the epoch after it (its abort, the restart that ended it, #518). A real game resumed or begun ends it
        (server.py end_practice_mute, owner decision D21); a game's own mute stays. In the pointer as ``practice_mute``.
        Never the operator's own: set by hand while no practice is on the board, also on a practice's journal that could
        not end (the card refused its end once). That wins over both, in the pointer as ``own_mute`` while that journal is
        the one on the card."""
        return self.board_mute and not self._own_mute and (self._practice_mute or self.test == "practice")

    @property
    def own_mute(self) -> bool:
        """"Tafel nicht ansteuern" is the operator's own (``practice_mute``): a new game inside ``keeping_mute`` carries it as
        that. "Spiel fortsetzen" over a practice's journal that could not end keeps it so (#541)."""
        return self.board_mute and self._own_mute

    def set_board_mute(self, on: bool) -> None:
        """The operator's switch, or the end of the mute: a mute set here is never a carried one (``practice_mute``), and it
        is the operator's own when no practice is on the board."""
        on = bool(on)
        own = on and not self.practice_on_board
        if (self.board_mute, self._practice_mute, self._own_mute) != (on, False, own):
            self.board_mute, self._practice_mute, self._own_mute = on, False, own
            self._save_pointer()

    @staticmethod
    def _remove(f: Path) -> None:
        """Delete a file nothing uses any more. A failure is only logged: it never stops the change that made it so."""
        try:
            f.unlink(missing_ok=True)
        except OSError as e:
            log.warning("journal: the old file %s could not be deleted (%s)", f, e)

    def _prune(self) -> None:
        d, keep = self._dir(None), self.path()
        files = sorted((x for x in self._files() if x[1].parent == d), key=lambda x: x[0])
        for _, f in files[:max(0, len(files) - KEEP_EPOCHS)]:
            if f != keep:
                self._remove(f)
        for f in self._names(self._dir("test")):        # a test journal is never kept past its game
            if f != keep:
                self._remove(f)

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
        of = self.get(target) if target else None        # a correction belongs to the game of the entry it corrects
        if of is None:
            self.leave()
        number = self.game if of is None else number_of(of)
        now = self.wall()
        e = {"id": "suj_" + self.ulid(), "epoch": self.epoch, "seq": self.seq + 1, "type": type_, "period": period,
             "elapsed": elapsed, "gs": gs,
             "wall": datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
             "wall_ok": bool(self.wall_ok()), "by": "pi", "body": body or {}}
        if target:
            e["target"] = target
        if number != self.epoch:
            e["game"] = number
        del e["seq"]                          # given when the line is on the card
        if type_ == "period.start":
            self.begun.add(period)
            if period not in self.started:
                self.started.append(period)
            elif any(x["type"] == "period.start" and x["period"] == period and not self.local_entry(x) for x in self.entries()):
                e["numbered"] = True          # (a practice's start went nowhere, #441: the real game's is the first one)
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

    def entries_of(self, epoch: object) -> list[dict]:
        """The entries of one real game, this one or an earlier one that is still kept; empty when it is not."""
        if epoch == self.epoch:
            return self.entries()
        p = self.path(epoch, None) if isinstance(epoch, int) else None
        return [] if p is None else self._read(p, epoch)[0]

    def get(self, entry_id: str) -> dict | None:
        return next((e for e in self.entries() if e["id"] == entry_id), None)

    def game_entries(self) -> list[dict]:
        """Every entry of the game ``game`` in action order (#445): the Verlauf. After "Spiel fortsetzen" that is the game's
        entries in older epochs (a game in between began a new one) and those of this epoch that carry its number; an entry of
        another game in this epoch (the one in between) is not. A game in its own epoch reads no other file: no older epoch
        holds its number (no number is given twice). The start of a period the game had in an older epoch, written again in
        this one (it goes out for a relay that takes the number, see ``numbered``), is shown once: the first."""
        now = [e for e in self.entries() if number_of(e) == self.game]
        if self.game == self.epoch:
            return now
        out, begun = [], set()
        for e in [dict(e) for e in self._older()] + now:
            if e["type"] == "period.start":
                if e["period"] in begun:
                    continue
                begun.add(e["period"])
            out.append(e)
        return out

    def _older(self) -> list[dict]:
        """The entries of ``game`` in the kept files of older epochs, oldest first. Those files are never written again, so
        they are read once per resume (the cache holds while game, epoch and test stay); a file that cannot name the number
        on any line is not parsed."""
        key = (self.game, self.epoch, self.test)
        if self._before is not None and self._before[0] == key:
            return self._before[1]
        d, here, out = self._dir(None), self.path(), []
        named = re.compile(rb'"game"\s*:\s*%d(?![0-9])' % self.game)
        for n, f in sorted(x for x in self._files() if x[1].parent == d and x[1] != here):
            if n != self.game:
                try:
                    if not named.search(f.read_bytes()):
                        continue
                except OSError:
                    continue
            out += [e for e in self._read(f, n)[0] if number_of(e) == self.game]
        self._before = (key, out)
        return out

    def mark(self) -> tuple[int, int]:
        """(epoch, seq) after every entry of this epoch, written or still waiting for the card: the entries that wait get
        the next seqs in order (outside a transaction, which the caller rules out by holding ``board.lock``)."""
        return self.epoch, self.seq + len(self.pending)

    def head(self) -> dict:
        """``game``: the number of the game the Verlauf shows (``game_entries``); it changes on "Spiel fortsetzen" (#445)."""
        return {"epoch": self.epoch, "seq": self.seq, "game": self.game, "test": self.test, "pending": len(self.pending),
                "error": self.error or self.pointer_error}

    def goalies(self) -> dict:
        """Per team the goalkeeper state from the goalie.change entries (row deletions applied): ``{"empty": bool,
        "number": the goalie in net or the last one before the net was emptied}``. The entries of the game on the board
        (``game_entries``): after "Spiel fortsetzen" also its goalie changes from before the resume, none of a game in
        between (#495). The caller holds ``board.lock``."""
        out = {s: {"empty": False, "number": None} for s in ("home", "guest")}
        entries = self.game_entries()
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
            # the first start of this period, wherever its clock stood: in this epoch, or in this game
            if after["period"] not in journal.started or after["period"] not in journal.begun:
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


def _begun(board) -> set[int]:
    """The periods of the game on the board that have started."""
    now = not board.pregame_active and (board.phase != "game" or board.clock.running or board.clock.elapsed() > 0)
    return set(range(1, board.period + (1 if now else 0)))


def _row_objects(board, side: str) -> tuple[list, list]:
    """The penalty slots and the waiting penalties (no 10s) of ``side``, in the board's order: the order a save keeps."""
    t = getattr(board, side)
    return list(t.penalties), [q for q in t.queue if not q.ten]


def _saved_row(v: object) -> tuple[str, int] | None:
    """One row of ``ROWS_KEY``: [the suj_ id of its penalty.start, the journal epoch it was written in]; else None."""
    if isinstance(v, (list, tuple)) and len(v) == 2 and isinstance(v[0], str) and v[0].startswith("suj_") and is_number(v[1]):
        return v[0], v[1]
    return None


def attach(board, journal: Journal, *, on_new_game: Callable[[], None] | None = None) -> None:
    """Wraps the Scoreboard's actions so each one that changed the game writes its entries. ``reset`` (and a mode chosen
    at the start, which resets) starts a new epoch. Call it after any other wrapper of the same methods (server.py
    wraps start_clock for the restore hold), so an action refused there writes nothing.

    The penalty rows (#465): ``export_state`` stores per team, for each slot and each waiting penalty in the board's order, the
    ``penalty.start`` it belongs to and that entry's journal epoch (``ROWS_KEY``). The board gives every penalty a new pid on an
    import, so ``import_state`` gives the rows back by that order, each only when the journal still holds that ``penalty.start``
    (or a slot filled by hand) of the same team in the game now on the board: else that row has no id (another clock's or
    another game's save, an older save), and a goal that releases it says ``ends: null``, never another penalty's id. A row
    that did not come back is still stored again as it came, so a stored game read back is the same game."""
    depth = threading.local()
    rows = PenaltyRows()
    carried: dict[tuple, tuple[str, int]] = {}    # pid -> the saved row of a penalty that came back with the game
    where: dict[str, int] = {}                    # suj_ id of a row that came back -> its journal epoch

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

    with board.lock:
        if not board.is_pristine():         # a game that is on the board already is the journal's
            journal.resume(None, _begun(board))

    def starts_of(epoch: int, cache: dict) -> dict[str, dict]:
        if epoch not in cache:
            cache[epoch] = {e["id"]: e for e in journal.entries_of(epoch)
                            if e["type"] == "penalty.start" or (e["type"] == "penalty.correct" and (e.get("body") or {}).get("new"))}
        return cache[epoch]

    def restore_rows(saved: object) -> None:
        """The rows of the stored game back on the board's new pids (see the doc above). Under the board lock."""
        rows.reset()
        carried.clear()
        where.clear()
        game, cache, lost = journal.on_board(), {}, 0
        for side in ("home", "guest"):
            got = saved.get(side) if isinstance(saved, dict) else None
            for key, objs in zip(("slots", "queue"), _row_objects(board, side)):
                recs = got.get(key) if isinstance(got, dict) else None
                for rec, p in zip(recs if isinstance(recs, list) else [], objs):
                    row = _saved_row(rec)
                    if row is None or p.pid is None or p.remaining <= 0:
                        continue
                    carried[p.pid] = row
                    e = starts_of(row[1], cache).get(row[0]) if game is not None else None
                    n = number_of(e) if e is not None else None      # an older epoch's file keeps its epoch (#481)
                    if n == game and (e.get("body") or {}).get("team") == side:
                        rows.restore(p.pid, row[0])
                        where[row[0]] = row[1]
                    else:
                        lost += 1
        if lost:
            log.warning("board state imported: %d penalty rows are not this game's in the journal (their edits and ends are not "
                        "sent to hockey-online)", lost)

    orig_import = board.import_state

    def import_state(*a, **kw):
        with board.lock:
            r = orig_import(*a, **kw)
            d = a[0] if a else kw.get("d")
            n = d.get(GAME_KEY) if isinstance(d, dict) else None
            if n is not None or GAME_KEY not in d:  # None: the fresh board as it was (a rollback of the Eisplan), no game
                journal.resume(n, _begun(board))    # "Spiel fortsetzen": the game's own number
            saved = d.get(ROWS_KEY) if isinstance(d, dict) else None
            if saved is None and any(p.remaining > 0 for s in ("home", "guest") for objs in _row_objects(board, s) for p in objs):
                log.warning("board state imported without its penalty rows (an older save): the edits and ends of its "
                            "penalties are not sent to hockey-online")
            restore_rows(saved)
            return r
    board.import_state = import_state

    def saved_rows() -> dict | None:
        out, any_row = {}, False
        for side in ("home", "guest"):
            out[side] = {}
            for key, objs in zip(("slots", "queue"), _row_objects(board, side)):
                recs: list = []
                for p in objs:
                    sid = rows.get(p.pid) if p.remaining > 0 else None
                    row = [sid, where.get(sid, journal.epoch)] if sid is not None else (
                        list(carried[p.pid]) if p.remaining > 0 and p.pid in carried else None)
                    any_row = any_row or row is not None
                    recs.append(row)
                out[side][key] = recs
        return out if any_row else None

    orig_export = board.export_state

    def export_state(*a, **kw):
        with board.lock:
            if not board.is_pristine() or board.pregame_touched() or board.sequence_on:
                journal.leave()                 # a game worth saving that is not the one from before the restart
            d = {**orig_export(*a, **kw), GAME_KEY: journal.on_board()}
            got = saved_rows()
            if got is not None:
                d[ROWS_KEY] = got
            return d
    board.export_state = export_state

    orig_reset = board.reset

    def reset(*a, **kw):
        with board.lock:
            r = orig_reset(*a, **kw)
            journal.practice_on_board = False   # a fresh board is no practice, also when the practice's journal cannot end
            if not journal.new_game():          # a test journal that cannot end: the new game runs on it, under its own number
                journal.new_number()
            rows.reset()
            carried.clear()
            where.clear()
            if on_new_game is not None:
                on_new_game()
            return r
    board.reset = reset
