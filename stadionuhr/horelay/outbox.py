"""The relay's durable outbox: every entry for hockey-online with its delivery state, the anchor revision, the period
tracker and the journal mark (``journal``: epoch and seq of the last P1 journal entry the relay has taken, written with
that entry), in ``<data>/ho-relay/outbox.json`` (atomic write, mode 0600, survives a restart and a power cut).

Entry states: ``queued`` (lokal: not acknowledged by the relay yet), ``stored`` (gesendet), then the
host's result ``waiting`` (wartet), ``applied`` (übernommen), ``merged`` (zusammengeführt), ``rejected`` (abgelehnt,
with the host's code), ``superseded`` (ersetzt), or ``refused`` (the relay refused it, with its nack code). ``held``
(lokal): a v2 entry while the relay speaks v1 (``relay_v``, from its last welcome); it has no place (seq 0), the
entries the v1 session sends stay gapless without it, and the next v2 welcome queues it again after the relay's last
seq, with its own id (idempotent). That welcome also queues again what a relay refused with ``type``.

The game number on the wire (#419, #433) is ``number_of(entry)``: ``number``, kept only when it is not the journal epoch the
entry was written in (``jepoch``), else that epoch. No move into another relay epoch and no copy changes it, and no body in
this file carries it. X and the old X have theirs too (``game_number``, ``old_number``, in the file only when they are
not the epoch). Only a relay that takes the number (``numbered``, from its welcome) gets decisions by it: two games of one
journal epoch are two games then (the second one is not refused as ``old_jepoch`` and goes into the host's next game), a
game resumed in a later epoch is still the same one (nothing of it is copied), and the entries that only complete a game
for such a relay (``only_numbered``: journal.py ``numbered``) stay. For any other relay everything is as in 1.9.7, which
also reads this file. Until this process has seen a welcome the decision waits for it.

The next game (multi-field spec 2.7): the outbox keeps the host's last reported ``mode`` (``host_mode``), a ``game``
counter (an acknowledged entry keeps the game it went to: ``g``) and X, the Pi game (journal epoch) of the host's
current game (``game_jepoch``): the earliest Pi game among the entries this host game acknowledged (``game_acked``),
else the Pi game current when it began (the link was made, or the last next game); a later Pi game's ack never raises
it. A v1.5.1 file has no X: it is read as the latest Pi game it acknowledged. A hockey-online game never goes back from
``live`` and never leaves ``final``: so leaving ``final`` for any mode, and ``live`` followed by ``preparation`` or
``pregame``, is the host's next game. Without a stored mode (a v1.5.1 file, a welcome without one) entries refused as
``final`` mean the host was Final; otherwise the first mode is only stored and starts no next game (v1.5.1's
behaviour: a running game is not thrown away on a guess). A first mode of ``preparation`` or ``pregame`` is a host
game opened unseen (what was acknowledged before belongs to the game before): it also rebaselines X, with no epoch
change and nothing refused or carried: X is the Pi's current journal epoch, then the earliest Pi game acknowledged
from there on. A first ``live`` (or ``final``) keeps X: the host may still be in the game v1.5.1 filled.

At the next game (the next scoresheet took the link over), in one write, with C the Pi's current journal epoch (``pi_game``, read from
the journal) and N the number of the game on the board: nothing the outbox holds for the old host game is framed again
(``epoch-old``, ``miss``: since which host game nobody sends it); the game counter rises and a new epoch opens.

The rule (#451, #452): the game on the board goes on with the scoresheet that is open. X, the game the signed scoresheet had, is the
earliest it held in any form (acknowledged, ``waiting``, ``superseded``, or waiting and refused at the signature: ``kept``; a refusal
as Final says nothing), else the game on the board when it began. Unless the game on the board is X, everything it writes after the
takeover goes to the open scoresheet, as e3a05e07 sent it, proven or not (under ``reopen`` only its periods: see there). No other game goes
by itself.

What the game on the board wrote before the takeover goes only when that game provably is not the signed one's, and only once it is
in play under the open scoresheet: its clock runs at the takeover (or a shootout), or later the clock starts or it writes anything but
a period end (``plays_on``). A standing clock may be a horn test, a false start or a game over that nobody has a scoresheet for:
sent on, its entries or only its number would make an empty scoresheet that game's. Until then it waits (``wait``) and is counted.
What any other game wrote waits the same way: counted while this host game lasts, sent only when the game is resumed and in
play. A period entry of a game that is not on the board is no loss (a false start raises no count). Proof is one of:

* its number differs from a game the signed scoresheet took entries of (``_signed``; a ``merged`` period proves no game, what a
  scoresheet before it had (``had``) or what a takeover sent along (``along``) is not this one's, and the late end of a game whose
  other entries went elsewhere proves nothing against a game whose goals it holds);
* it began after this clock itself saw the scoresheet Final (``seen``: every number above ``top``, and the game on the board when it
  was blank and not begun, ``fresh``). Where the board held a game the journal had no number for (a restored backup: ``held``) only a
  game of a later journal epoch (a "Neues Spiel" after it) counts.

Anything else stays where it is and is shown (``lost``, ``refused``). Without the number on the wire (a relay that knows journal epochs
only) a game in a journal epoch with two games is never proven, the periods of the game on the board go at once also in a break (no
scoresheet goes with a number there), and the rest is as e3a05e07 decided by the epochs. With more than one field only period entries go,
decided as in e3a05e07 by X alone (spec 2.9.6: a free field sits a round out). What goes (``went``), in the journal's order, into the
new epoch:

* what the relay never stored (refused as ``final`` or ``type``, queued, held) with its own id; a queued goal the relay may hold
  already keeps its id and body (``_sent``), so it never counts twice;
* what it stored and the old host game then refused for good, and any entry whose target got a new id, with a new one
  (``copy_id``: derived from the field's id and the game, so the same after a restart). ``append`` gives later corrections the
  target's new id. A refusal that comes after the next game does the same then (``_late``), only for a game that went; else it is
  shown;
* the ``period.start`` and ``period.end`` entries of the game on the board, read from the journal, as copies with new ids (also what
  the old host game took: the app merges them), as e3a05e07;
* a correction whose target stays with the old host game stays, too.

X stays: its later entries are refused by its journal epoch (``old_jepoch``), as before. So does, with the number, a game that was over
and is not proven (``stay``). Resumed, a game that stays is held apart (``stayed``, HoRelay.resumed); of one held apart nothing is sent, its
entries are here only to be counted (refused as ``apart``). A board that was idle at the takeover (a restart) and then resumes a game:
the open scoresheet is that game's only where the one before had held an earlier game or was Final when it began (``goes_on``); one that
was open and empty then was its own. The game that goes on forgets which scoresheet was named for it before (``sheets``).

While the scoresheet is Final, an entry naming one it refused as Final is refused locally too (``_behind_final``, checked again right before
it goes out: ``sending``): it never reaches the next scoresheet before its target. The game info (tk.v3) names the scoresheet (``on_sheet``): another one within the same host game took the link over
unseen, so what was acknowledged before proves nothing about it (``void``); the same one after a withdrawn signature keeps it. X and
the old X (``game_jepoch``, ``old_jepoch``) are kept as before for the decisions by epoch. A journal epoch below X (the journal was
lost or restored) starts a new Pi game sequence: ``old_jepoch`` is cleared, with a warning, and X is that epoch, so nothing from before
that point is ever carried; at a next game a C below X counts as X. Without a journal (``pi_game`` None, the clock tracker alone) every
buffered entry moves and nothing is copied, as in v1.5.1. No new entry state: an older build reads this file as before.

``final`` followed by ``live`` is a next game that may be the signed scoresheet open again (a withdrawn signature; ``reopen``: that host
game, until the game info names another scoresheet): only the period copies go then, as e3a05e07 sent them; whatever else would go
waits (``wait``: refused as Final, or acknowledged and refused for good, counted in ``lost``), and so does a refusal for good that
comes only now (``_late``) and every correction naming something that waits, whatever its state (``_behind_final``, also right before
it goes out). So does what a game of the signed scoresheet's time writes from then on ("Spiel fortsetzen": begun before this clock
saw that scoresheet Final, ``owns`` ``seen``), but its periods, unless that scoresheet is that game's too (``owns`` ``games``, kept at
the reopen: each game it holds a goal, penalty, time-out or correction of that the host decided there, applied, merged, superseded,
waiting or ``kept``, never a period alone nor one only stored; what the reopen just before owned, withdrawn again with no takeover
between, and then a game begun before the Final seen last, in that reopen too, is of its time; the old X where it holds such an entry
of it in any form, or where nothing else is; their corrections go there): D19, #523,
its goals on the reopened scoresheet would be another game's; wrong goals are worse than missing goals that are shown (``_held_back``,
also after a withdrawal the clock learns only from the welcome after a reconnect). Each such entry is counted (``back``), a correction
too, also once the next takeover kept it. ``owns`` names its reopen (``game``): a reopen 1.9.9 began keeps none and sends as 1.9.9 did,
one 1.9.9 began after a rollback finds a stale one, which says nothing about it, and the ``rhold`` of earlier heads of PR #539 is
dropped unread. ``owns`` ``final``: the scoresheet in force at the Final this build saw under that reopen; a file that is Final without
it, or with another, was run on by an older build, and ``owns`` is dropped (#603). A game begun after that Final ("Neues Spiel") sends as before: without the game info (tk.v3) nothing tells the next
scoresheet from the signed one open again, and the next one is that game's. The game info naming another scoresheet in that host game
sends what waits (``plays_on``; what the game on the board wrote after the takeover goes proven or not, as it would have gone then),
each entry before what names it; while the host is Final it ends only what ``owns`` says is owned (that scoresheet owns only what it answered there; while a game
was held, the hold stays with nothing owned, #604);
otherwise the next takeover decides it like anything refused as Final (``_given_up``): it goes, or it stays and is shown, and nothing
waits past it. The game info comes after the mode: a takeover seen only after an outage is decided with the evidence of before (the
operator checks the next scoresheet's notice).

Growth (a tournament runs two days, MAX_ENTRIES): at each next game ``_prune`` removes what host games before the previous one applied or
merged, of journal epochs before the journal mark, X and the old X, in relay epochs before the relay's; per game number its first
entry stays (the rules read which numbers were played), and an entry goes only together with everything that names it or that it
names. ``lost`` and ``refused`` read the entries once (``_index``).

An entry in flight when the next game is detected can still be stored by the relay after the host opened its next game
(the relay answers it after the ``mode`` frame): the Pi cannot take it back, so the next host game may then hold that
entry next to its copy (a second ``period.start``). Nothing of a Pi game before X can get there that way. Its late ack makes it
``stored`` again (in the host game before), the session asks for the host's result, and ``applied`` takes it off ``lost``.

Sequence numbers (protocol 4.2) are fixed once the relay acknowledged an entry. While an entry is queued its epoch and
seq are tentative: the relay's welcome, a resend or a nack renumbers the queued entries so they continue exactly where
the relay stands, and an entry is never dropped silently.

Every method holds one lock, so the HTTP threads (status, enqueue) and the relay thread can share it.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Callable

from ..config import atomic_write_json
from .protocol import (CROCKFORD, FINAL_STATUSES, MAX_ENTRIES, MAX_INT, MAX_SAFE_INT, MODES, RESULT_STATUSES, V1_TYPES,
                       VERSIONS, entry_version, valid_entry)

log = logging.getLogger(__name__)

FORMAT = 1
ACKED = frozenset({"stored", "waiting", "applied", "merged", "rejected", "superseded"})
GAME_OVER = frozenset({"final", "locked", "no-game"})     # the host's game took nothing more: the next one may
MAX_TRIES = 3          # renumbering into a newer epoch, per entry, before it is refused


def copy_id(entry_id: str, game: int) -> str:
    """The id of a journal entry carried into host game ``game``: ``suj_``, the 10 time characters of ``entry_id`` (the
    field's id of that journal entry: so derived from the field, the journal id and the game) and 16 Crockford
    characters of sha256 over the game and that id (never a field's id: those hash the field letter first)."""
    v = int.from_bytes(hashlib.sha256(f"game{game}/{entry_id}".encode()).digest()[:10], "big")
    return "suj_" + entry_id[4:14] + "".join(CROCKFORD[(v >> (5 * k)) & 31] for k in range(15, -1, -1))


def _fresh() -> dict:
    return {"v": FORMAT, "epoch": 1, "relay_epoch": 0, "relay_last": 0, "rev": 0, "last_stop": None, "tracker": None, "n": 0,
            "welcomed": False, "journal": None, "relay_v": None, "host_mode": None, "game": 0, "game_jepoch": None,
            "old_jepoch": None, "game_acked": False,
            "entries": []}


STATES = ACKED | {"queued", "refused", "held"}


def number_of(e: dict) -> int | None:
    """The number of the game an outbox entry belongs to; None for one without a journal."""
    return e.get("number", e.get("jepoch"))


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_SAFE_INT


def _seen_ok(seen: Any) -> bool:
    return (isinstance(seen, dict) and set(seen) == {"top", "fresh", "epoch", "held"} and _int(seen["top"])
            and (seen["fresh"] is None or _int(seen["fresh"])) and _int(seen["epoch"]) and isinstance(seen["held"], bool))


def _check_types(d: dict) -> None:
    """ValueError for a file whose fields have the wrong type: a hand-edited or damaged outbox is set aside, never trusted."""
    for k in ("epoch", "relay_epoch", "relay_last", "rev", "n", "game"):
        if k in d and not _int(d[k]):
            raise ValueError(f"bad {k}")
    if "epoch" in d and d["epoch"] < 1:
        raise ValueError("bad epoch")
    for k in ("welcomed", "game_acked", "offered"):
        if k in d and not isinstance(d[k], bool):
            raise ValueError(f"bad {k}")
    if d.get("relay_v") is not None and not (_int(d["relay_v"]) and d["relay_v"] in VERSIONS):
        raise ValueError("bad relay_v")
    if d.get("last_stop") is not None and not _int(d["last_stop"]):
        raise ValueError("bad last_stop")
    for k in ("game_jepoch", "old_jepoch", "game_number", "old_number", "reopen", "pend", "named"):
        if d.get(k) is not None and not _int(d[k]):
            raise ValueError(f"bad {k}")
    for k in ("went", "stay", "had", "sent"):
        if not isinstance(d.get(k, []), list) or not all(_int(n) for n in d.get(k, [])):
            raise ValueError(f"bad {k}")
    seen, sheet, o = d.get("seen"), d.get("sheet"), d.get("owns")
    if seen is not None and not _seen_ok(seen):
        raise ValueError("bad seen")
    if o is not None and not (isinstance(o, dict) and set(o) - {"final"} == {"game", "games", "seen"} and _int(o["game"])
                              and isinstance(o.get("final", ""), str)
                              and isinstance(o["games"], list) and all(_int(n) for n in o["games"])
                              and (o["seen"] is None or _seen_ok(o["seen"]))):
        raise ValueError("bad owns")
    if sheet is not None and not (isinstance(sheet, dict) and set(sheet) == {"id", "game", "since"}
                                  and isinstance(sheet["id"], str) and _int(sheet["game"]) and _int(sheet["since"])):
        raise ValueError("bad sheet")
    if d.get("host_mode") is not None and d["host_mode"] not in MODES:
        raise ValueError("bad host_mode")
    t = d.get("tracker")
    if t is not None and not (isinstance(t, dict) and set(t) == {"period", "started", "ended"} and _int(t["period"])
                              and isinstance(t["started"], bool) and isinstance(t["ended"], bool)):
        raise ValueError("bad tracker")
    j = d.get("journal")
    if j is not None and not (isinstance(j, dict) and set(j) == {"epoch", "seq"} and _int(j["epoch"]) and j["epoch"] >= 1
                              and _int(j["seq"])):
        raise ValueError("bad journal")
    for e in d["entries"]:
        if (not isinstance(e, dict) or not isinstance(e.get("id"), str) or not isinstance(e.get("type"), str)
                or not isinstance(e.get("body"), dict) or e.get("state") not in STATES
                or not all(_int(e.get(k)) for k in ("epoch", "seq", "n"))):
            raise ValueError("bad entry")


# (journal epoch, its frames[, the number of the game on the board[, the highest number given, nothing of that game was
# played, the board holds a restored game without a number, that game is in play (False: a break, None: over, or not there)]]): HoRelay._pi_game; a frame may carry ``number``
# and ``only_numbered`` next to the wire keys
PiGame = tuple | Callable[[], tuple | None] | None


class Outbox:
    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self.numbered: bool | None = None       # the relay's last welcome took the game number; None: none seen yet
        self.on_way = False                     # the session: entries went out that the relay has not answered yet
        self._defer, self._dirty = 0, False     # ``beside``: what is saved meanwhile is written at its end
        self._d = self._load()
        self._sent = {e["id"] for e in self._queued()}     # queued ones the relay may have all the same (``sending``)

    # ---- file ---------------------------------------------------------------------------------------------------------
    def _load(self) -> dict:
        if self.path is None or not self.path.exists():
            return _fresh()
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or d.get("v") != FORMAT or not isinstance(d.get("entries"), list):
                raise ValueError("not an outbox")
            _check_types(d)
            d.pop("rhold", None)                         # what earlier heads of PR #539 kept for a reopen: it says nothing (#523)
            o, sheet = d.get("owns"), d.get("sheet")
            if (o is not None and d.get("host_mode") == "final" and o["game"] == d.get("reopen") == d.get("game", 0)
                    and o.get("final") != (sheet["id"] if sheet else "")):
                del d["owns"]                            # a Final only a build without ``owns`` saw ended what it says (#603)
            if "game_jepoch" not in d:
                # a v1.5.1 file may span several Pi games in one host game: the host's game is the latest of them
                acked = [e["jepoch"] for e in d["entries"] if e["state"] in ACKED and _int(e.get("jepoch"))]
                d = {**d, "game_jepoch": max(acked, default=None), "game_acked": bool(acked), "entries": [
                    {**e, "void": True} if acked and e["state"] in ACKED and e.get("jepoch", 0) != max(acked) else e for e in d["entries"]]}
            return {**_fresh(), **d}
        except (OSError, ValueError) as e:
            bad = self.path.with_name(self.path.name + ".corrupt")
            log.error("unreadable relay outbox (%s), moved to %s and starting fresh", type(e).__name__, bad.name)
            with contextlib.suppress(OSError):
                os.replace(self.path, bad)
            return _fresh()

    @contextlib.contextmanager
    def beside(self, outer):
        """A change under ``outer`` (the board lock) that holds no write of this outbox against it (#597): this outbox's lock is
        never waited for while ``outer`` is held (else ``outer`` is let go and the write waited for without it, so no order of
        the two locks is added), and what the block saves is written once, after ``outer`` is free. The caller holds neither."""
        while True:
            outer.acquire()
            if self._lock.acquire(blocking=False):
                break
            outer.release()
            with self._lock:
                pass
        try:
            self._defer += 1
            try:
                yield
            finally:
                self._defer -= 1
                outer.release()
                if not self._defer and self._dirty:
                    self._dirty = False
                    self._write()
        finally:
            self._lock.release()

    def _save(self) -> None:
        if self._defer:
            self._dirty = True
        else:
            self._write()

    def _write(self) -> None:
        if self.path is not None:
            atomic_write_json(self.path, self._d)       # mkstemp: mode 0600

    def reset(self) -> None:
        """A new link: no entries, epoch 1. The anchor revision keeps counting (it only ever increases)."""
        with self._lock:
            rev = self._d.get("rev", 0)
            self._d = {**_fresh(), "rev": rev}
            self._save()

    def delete(self) -> None:
        with self._lock:
            self._d = {**_fresh(), "rev": self._d.get("rev", 0)}
            if self.path is not None:
                with contextlib.suppress(FileNotFoundError):
                    self.path.unlink()

    # ---- helpers ------------------------------------------------------------------------------------------------------
    def _entries(self) -> list[dict]:
        return self._d["entries"]

    def _find(self, entry_id: str | None) -> dict | None:
        return next((e for e in self._entries() if e["id"] == entry_id), None) if entry_id else None

    def _queued(self, epoch: int | None = None) -> list[dict]:
        q = [e for e in self._entries() if e["state"] == "queued" and (epoch is None or e["epoch"] == epoch)]
        return sorted(q, key=lambda e: (e["epoch"], e["n"]))

    def _max_acked(self, epoch: int) -> int:
        return max((e["seq"] for e in self._entries() if e["epoch"] == epoch and e["state"] in ACKED), default=0)

    def _renumber(self, epoch: int, start: int | None = None) -> None:
        """Queued entries of ``epoch`` get consecutive seqs from ``start`` (default: after the last acknowledged).
        A pinned entry (queued at or below the relay's last seq, never acknowledged) keeps its place so the relay can
        answer it (dup ack or seq-conflict); the others continue after the pinned ones and the relay's last seq."""
        queued = self._queued(epoch)
        seq = self._max_acked(epoch) + 1 if start is None else start
        seq = max(seq, max((e["seq"] for e in queued if e.get("pin")), default=0) + 1)
        if epoch == self._d["relay_epoch"]:
            seq = max(seq, self._d["relay_last"] + 1)
        for e in queued:
            if not e.get("pin"):
                e["seq"] = seq
                seq += 1

    def _move(self, entries: list[dict], target: int) -> None:
        """Queued entries into the newer epoch ``target`` (renumbered after its acknowledged ones)."""
        for e in entries:
            e.pop("pin", None)
            e["tries"] = e.get("tries", 0) + 1
            if e["tries"] > MAX_TRIES:
                e["state"], e["code"] = "refused", "epoch-retry"
            else:
                e["epoch"] = target
        self._d["epoch"] = max(self._d["epoch"], target)
        self._renumber(target)

    def _numbers(self) -> tuple[int | None, int | None]:
        """The game numbers of X and of the old X."""
        x, old = self._d.get("game_number"), self._d.get("old_number")
        return x if x is not None else self._d.get("game_jepoch"), old if old is not None else self._d.get("old_jepoch")

    def _set_number(self, key: str, number: int | None, jepoch: int | None) -> None:
        """``game_number`` or ``old_number``, in the file only when it says more than the journal epoch."""
        if number is None or number == jepoch:
            self._d.pop(key, None)
        else:
            self._d[key] = number

    def _second_in_epoch(self, jepoch: int, number: int) -> bool:
        """A game of its own in the journal epoch of the host's previous game (begun after a restart)."""
        return jepoch == self._d.get("old_jepoch") and number != self._numbers()[1]

    def _plain(self) -> None:
        """The relay knows journal epochs only: what was queued before this welcome and needs the number is undone, as
        1.9.7 would have had it."""
        old = self._d.get("old_jepoch")
        self._d["entries"] = [e for e in self._entries() if not (e.get("only_numbered") and e["state"] in ("queued", "held"))]
        for e in self._entries():
            if e["state"] in ("queued", "held") and "number" in e and old is not None and e["jepoch"] <= old:
                self._drop(e)

    def _refuse(self, entries: list[dict], code: str) -> None:
        for e in entries:
            e["state"], e["code"] = "refused", code

    def _drop(self, e: dict, code: str = "epoch-old") -> None:
        """Nothing sends it any more. ``miss``: since which game of the host (``lost``)."""
        e.pop("pin", None)
        e.pop("wait", None)
        e["state"], e["code"], e["seq"], e["miss"] = "refused", code, 0, self._d.get("game", 0)

    def _holds(self, type_: str) -> bool:
        """The relay's last welcome spoke a version below what ``type_`` needs: the entry waits (``held``)."""
        v = self._d.get("relay_v")
        return v is not None and entry_version(type_) > v

    def _hold(self, entries: list[dict]) -> None:
        for e in entries:
            e.pop("pin", None)
            e["state"], e["seq"] = "held", 0

    def _hold_unsendable(self) -> None:
        """Queued entries of a type the relay's version cannot carry wait (``held``, no seq place), so the v1 stream
        stays gapless. A pinned one (at or below the relay's last seq, maybe stored before the link dropped) is not
        held: it is sent again at its place and the relay answers it as a duplicate (a stored entry is checked before
        its type), else with a ``type`` nack."""
        self._hold([e for e in self._queued() if self._holds(e["type"]) and not e.get("pin")])

    def _unhold(self, epoch: int) -> list[dict]:
        """A welcome of a version that carries them: held entries, and those a relay refused as an unknown ``type``,
        are queued again, in the relay epoch the Pi sends in now (a recovery epoch inside one game included; the
        renumbering after the welcome gives them places). Which game an entry belongs to is its journal epoch
        (``jepoch``): one of an earlier game than the newest the outbox has taken is dropped (``epoch-old``), never
        carried into the next game. An entry without a journal epoch counts as the current game."""
        again = [e for e in self._entries() if e["state"] == "held" or (e["state"] == "refused" and e["code"] == "type")]
        again = [e for e in again if not self._holds(e["type"])]
        game = (self._d.get("journal") or {}).get("epoch", 0)
        out = []
        for e in again:
            e.pop("pin", None)
            if e.get("jepoch", game) < game and not self.numbered:       # with its number the host tells the games apart
                self._drop(e)
            else:
                e["state"], e["code"], e["epoch"] = "queued", None, max(e["epoch"], self._d["epoch"], epoch, 1)
                out.append(e)
        return out

    # ---- writing ------------------------------------------------------------------------------------------------------
    def append(self, entry_id: str, type_: str, body: dict, journal: tuple[int, int] | None = None, *,
               number: int | None = None, only_numbered: bool = False, apart: bool = False) -> dict:
        """A new entry in the current epoch, queued. ValueError for a malformed entry, a known id or a full outbox.
        ``journal``: (epoch, seq) of the P1 journal entry it comes from, saved as the journal mark in the same write;
        ``number``: the number of its game (default: that epoch); ``only_numbered``: see the module doc; ``apart``: of a resumed
        game held apart (HoRelay.apart), never sent, only counted (``lost``): refused as ``apart``, in no relay epoch."""
        if not valid_entry(entry_id, type_, body):
            raise ValueError("entry outside the relay allow-list")
        with self._lock:
            if self._find(entry_id) is not None:
                raise ValueError("entry id already in the outbox")
            if len(self._entries()) >= MAX_ENTRIES:
                raise ValueError("outbox full")
            epoch = self._d["epoch"]
            seq = max([self._max_acked(epoch)] + [e["seq"] for e in self._queued(epoch)]) + 1
            self._d["n"] += 1
            e = {"id": entry_id, "type": type_, "body": self._renamed(body), "epoch": epoch, "seq": seq,
                 "state": "queued", "code": None, "at": None, "n": self._d["n"]}
            if journal is not None:
                number = journal[0] if number is None else number
                if not apart:
                    self._journal_regress(journal[0], number)
            if apart:
                self._drop(e, "apart")
                e["epoch"] = 0
            elif ((journal is not None and not self._takes(number, journal[0]))
                    or (self.numbered is not False and self._left_behind(e["body"].get("target")))):
                # the Pi game of the host's previous game, after the host opened its next one, or one that may be it: never sent.
                # Nor what names an entry of it that was refused so (the game resumed in a later epoch): unknown to the scoresheet
                self._drop(e)
            elif self._behind_final(e):
                e["state"], e["code"], e["seq"] = "refused", "final", 0
            elif journal is not None and self._held_back(type_, number, journal[0]):
                self._wait(e, self._d["game"])           # maybe the signed scoresheet open again, and not this game's (#523)
                e["back"] = self._d["game"]              # counted while it waits there, whatever it is (``_missing``)
            elif type_ == "period.end" and self.numbered and number is not None and self._d.get("pend") == number:
                self._wait(e, self._d["game"])           # its game is not in play since the takeover, and an end is no sign that it is
            elif self._holds(type_):
                self._hold([e])               # the relay speaks v1: kept, no place, sent after the next v2 welcome
            self._entries().append(e)
            if journal is not None:
                e["jepoch"] = journal[0]
                if number != journal[0]:
                    e["number"] = number
                if only_numbered:
                    e["only_numbered"] = True
                self._d["journal"] = {"epoch": journal[0], "seq": journal[1]}
            self._save()
            return copy.deepcopy(e)

    def _takes(self, number: int, jepoch: int) -> bool:
        """An entry of Pi game ``number`` written now in journal epoch ``jepoch`` is not the host's previous game's: neither of its
        journal epoch (``old_jepoch``; with the number a second game in it is not) nor a game that stays (``stay``)."""
        old = self._d.get("old_jepoch")
        return not ((old is not None and jepoch <= old and (self.numbered is False or not self._second_in_epoch(jepoch, number)))
                    or (self.numbered is not False and number in self._d.get("stay", ())))

    def _held_back(self, type_: str, number: int, jepoch: int) -> bool:
        """D19 (#523): while the signed scoresheet may be open again (``reopen``), what a game of that scoresheet's time ("Spiel
        fortsetzen") writes waits and is shown, unless that scoresheet is that game's too (``owns`` ``games``, ``_owned``): its goals
        there would be another game's. A game begun after this clock saw it Final (``owns`` ``seen``, "Neues Spiel") is not held:
        without the game info nothing tells the next scoresheet from the signed one open again, and the next one is that game's. Nor
        are its periods: they go as e3a05e07 sent them, as the period copies of that takeover do. Only with what this build kept at
        that very reopen (``owns`` ``game``): a reopen an older build began (1.9.9 keeps none, and leaves an older one behind) sends as
        that build did."""
        d, o = self._d, self._d.get("owns")
        return (d.get("reopen") == d.get("game", 0) and o is not None and o["game"] == d["reopen"] and type_ not in V1_TYPES
                and number not in o["games"] and not self._begun_after(o["seen"], number, jepoch))

    def _owned(self, decided: set[int], holds: set[int], old_number: int | None, last: int, was_open: int | None) -> set[int]:
        """The games a scoresheet that may be the signed one open again is (``owns``, D19, #523): each game it holds a goal, penalty,
        time-out or correction of that the host decided there (applied, merged, superseded, waiting there or ``kept``: ``decided``; a
        period proves nothing, every scoresheet has its first; one only ``stored`` has no answer yet), and what the reopen just before
        owned, where the host game before was a reopen this build began (withdrawn again, no takeover between: the same scoresheet, as
        far as anybody can tell without the game info). The old X too where it holds a goal, penalty, time-out or correction of it in
        any form (``holds``), or where nothing else is."""
        o = self._d.get("owns")
        owned = set(decided) | (set(o["games"]) if was_open == last and o is not None and o["game"] == last else set())
        if old_number is not None and (old_number in holds or not owned):
            owned.add(old_number)
        return owned

    def _holds_one(self, o: dict) -> bool:
        """The reopen ``o`` was kept for holds a game the outbox knows (``_held_back``): not owned, and begun before its Final."""
        return any(n is not None and n not in o["games"] and not self._begun_after(o["seen"], n, 0)
                   for n in map(number_of, self._entries()))

    def _end_reopen(self) -> None:
        for k in ("reopen", "owns"):
            self._d.pop(k, None)

    def stayed(self, number: int | None) -> bool:
        """The last takeover left Pi game ``number`` with a scoresheet before: that one had it, or nothing proves that it had not
        (``stay``). Resumed, it is held apart from the open one (HoRelay.resumed). Not after a possible reopen (``reopen``), nor, for
        a relay without the number, a game that went on in a later journal epoch: another game there."""
        with self._lock:
            d = self._d
            return d.get("reopen") != d.get("game", 0) and (number in d.get("stay", ()) or (
                number == self._numbers()[1] and number in d.get("had", ()) and (self.numbered is not False or d["game_jepoch"] == d["old_jepoch"])))

    def goes_on(self) -> bool:
        """The last takeover gave the open scoresheet to the game last on the board, also when the board was idle then (a restart,
        before "Spiel fortsetzen"): the scoresheet before had an earlier game, or was Final when this one began (``_not_its``). Not
        where the signed one may be open again and the relay cannot tell the games apart."""
        with self._lock:
            x, old = self._numbers()
            return x != old and bool(self._d.get("follows")) and (bool(self.numbered) or self._d.get("reopen") != self._d.get("game", 0))

    def _renamed(self, body: dict) -> dict:
        """``body`` with the new ids of the entries it names that went out again under one."""
        out = copy.deepcopy(body)
        for k in ("target", "ends"):
            e = self._latest(out[k]) if isinstance(out.get(k), str) else None
            if e is not None:
                out[k] = e["id"]
        return out

    def _left_behind(self, entry_id: str | None) -> bool:
        e = self._latest(entry_id) if entry_id else None
        return e is not None and e["state"] == "refused" and e["code"] == "epoch-old"

    def _behind_final(self, e: dict) -> bool:
        """It names an entry the signed scoresheet refused, or one that waits (``wait``, whatever its state: also one a scoresheet
        acknowledged and then refused as Final): it waits with that one. Sent alone it could reach the next scoresheet first, which would
        know nothing of it (a goal taken back would stay)."""
        if e.get("pin"):
            return False
        final = self._d.get("host_mode") == "final"
        named = [self._latest(e["body"][k]) for k in ("target", "ends") if isinstance(e["body"].get(k), str)]
        hit = [x for x in named if x is not None and ("wait" in x or (final and x["state"] == "refused" and x["code"] == "final"))]
        waits = [x["wait"] for x in hit if "wait" in x]
        if waits:
            e["wait"] = waits[0]
        return bool(hit)

    def sending(self, entry_id: str) -> bool:
        """The session asks right before ``entry_id`` goes out. False: it stays here with the entry it names (``_behind_final``)."""
        with self._lock:
            e = self._find(entry_id)
            if e is not None and e["state"] == "queued" and self._behind_final(e):
                self._refuse([e], "final")
                self._renumber(e["epoch"])
                self._save()
                return False
            self._sent.add(entry_id)
            return True

    def _journal_regress(self, jepoch: int, number: int) -> None:
        """A journal epoch below the field's current Pi game (the journal was lost or restored): a new sequence of Pi
        games, never refused for good. X becomes that epoch, so a next game carries only a later Pi game: nothing from
        before this point."""
        cur, old = self._d.get("game_jepoch"), self._d.get("old_jepoch")
        if (cur is not None and jepoch < cur) or (old is not None and jepoch < old):
            log.warning("ho relay: journal epoch %d below the field's game (%s, previous %s): a new Pi game sequence",
                        jepoch, cur, old)
            self._d["old_jepoch"], self._d["game_jepoch"] = None, jepoch
            self._set_number("old_number", None, None)
            self._set_number("game_number", number, jepoch)

    def new_epoch(self) -> int:
        with self._lock:
            self._d["epoch"] = min(MAX_INT, self._d["epoch"] + 1)
            self._save()
            return self._d["epoch"]

    def set_game_journal(self, epoch: int | None, number: int | None = None) -> None:
        """The Pi game (journal epoch and game number) of the host's current game: the journal's when the link is made."""
        with self._lock:
            self._d["game_jepoch"], self._d["game_acked"] = epoch, False
            self._set_number("game_number", number, epoch)
            self._save()

    def refuse_types(self, types: frozenset | tuple, code: str) -> int:
        """Queued and held entries of ``types`` are refused locally with ``code`` (never sent); the queued ones after them
        close the gap. Number of entries refused."""
        with self._lock:
            hit = [e for e in self._entries() if e["state"] in ("queued", "held") and e["type"] in types]
            for e in hit:
                e.pop("pin", None)
                e["state"], e["code"] = "refused", code
            for ep in sorted({e["epoch"] for e in hit}):
                self._renumber(ep)
            if hit:
                self._save()
            return len(hit)

    # ---- relay answers ------------------------------------------------------------------------------------------------
    def _known_max(self, epoch: int) -> int:
        """The highest seq the Pi knows in ``epoch`` (acknowledged or still queued; a refused entry never took a place)."""
        return max((e["seq"] for e in self._entries() if e["epoch"] == epoch and e["state"] != "refused"), default=0)

    def _rebase(self, entries: list[dict], start: int) -> None:
        """Recovery (protocol 4.2): queued entries start a new epoch (``start``), each old epoch in its own new one, from seq 1."""
        olds = sorted({e["epoch"] for e in entries})
        for e in entries:
            e.pop("pin", None)
            e["epoch"] = min(MAX_INT, start + olds.index(e["epoch"]))
        self._d["epoch"] = max(self._d["epoch"], start + max(len(olds) - 1, 0))
        for ep in sorted({e["epoch"] for e in entries}):
            self._renumber(ep, 1)

    def on_welcome(self, epoch: int, last_seq: int, version: int = 1, numbered: bool = False) -> None:
        """The relay's newest stored entry is (epoch, last_seq): the queued entries continue right after it. When the
        relay is ahead of the Pi's journal (it lost or reset it) the Pi starts a new epoch above the relay's.
        ``version``: the protocol the session speaks. Below 2 the queued v2 entries are held; from 2 the held ones (and
        those refused as an unknown ``type``) are queued again, with their own ids, after the relay's last seq.
        ``numbered``: it takes the game number."""
        with self._lock:
            self.numbered = numbered
            if not numbered:
                self._plain()
            self._d["relay_epoch"], self._d["relay_last"] = epoch, last_seq
            self._d["welcomed"] = True               # this link has been seen by the relay: unpair must tell it
            self._d["relay_v"] = version
            own = self._d["epoch"]
            if epoch >= 1 and (own < epoch or (own == epoch and last_seq > self._known_max(epoch))):
                self._d["epoch"] = min(MAX_INT, max(own, epoch + 1))
                self._rebase([e for e in self._queued() if e["epoch"] <= epoch], epoch + 1)
            else:
                for e in self._queued(epoch):
                    if e["seq"] <= last_seq:
                        e["pin"] = True                  # maybe stored before the link dropped (the ack lost): sent
                                                         # again at its place, only the relay's answer says "stored"
                older = [e for e in self._queued() if e["epoch"] < epoch]
                if older:
                    self._move(older, max(own, epoch + 1))
            self._hold_unsendable()
            self._unhold(epoch)                          # never pinned: they continue after the relay's last seq
            if epoch >= 1:
                self._renumber(epoch, max(last_seq, self._max_acked(epoch)) + 1)
            for ep in sorted({e["epoch"] for e in self._queued() if e["epoch"] > epoch}):
                self._renumber(ep)
            self._save()

    def on_ack(self, entry_id: str, epoch: int, seq: int, at_server_ms: int) -> bool:
        """The relay stored the entry at (epoch, seq): that is its place, also when an id stored before at another place
        is acknowledged there (``dup``). The queued entries continue after the places taken."""
        with self._lock:
            e = self._find(entry_id)
            if e is not None and e["state"] == "refused" and (e["code"] == "epoch-old" and "miss" in e or e["code"] == "final" and "wait" in e):
                # on its way at the next game and given up here (or held back there: ``_wait``), but the relay has it: the host's
                # result says what became of it
                g = max(0, e["miss"] - 1) if "miss" in e else e.pop("wait")
                e.update(state="stored", code=None, epoch=epoch, seq=seq, at=at_server_ms, g=g)
                if epoch == self._d["relay_epoch"]:
                    self._d["relay_last"] = max(self._d["relay_last"], seq)
                self._save()
                return True
            if e is None or e["state"] != "queued":
                return False
            old = e["epoch"]
            e["state"], e["epoch"], e["seq"], e["at"] = "stored", epoch, seq, at_server_ms
            e["g"] = self._d.get("game", 0)     # the host game it went to
            if epoch < e.pop("since", 0):       # sent again by a next game, but the relay had it before: the game before it
                e["g"] = max(0, e["g"] - 1)
            if _int(e.get("jepoch")):           # the host game's Pi game: the earliest it acknowledged
                cur = self._d.get("game_jepoch")
                if not (self._d.get("game_acked") and cur is not None and cur <= e["jepoch"]):
                    self._d["game_jepoch"] = e["jepoch"]
                    self._set_number("game_number", number_of(e), e["jepoch"])
                self._d["game_acked"] = True
            if epoch > self._d["relay_epoch"]:
                self._d["relay_epoch"], self._d["relay_last"] = epoch, seq
            elif epoch == self._d["relay_epoch"]:
                self._d["relay_last"] = max(self._d["relay_last"], seq)
            self._d["epoch"] = max(self._d["epoch"], epoch)
            for ep in {old, epoch}:
                self._renumber(ep)
            self._save()
            return True

    def on_resend(self, epoch: int, from_seq: int) -> None:
        """The relay holds ``epoch`` up to ``from_seq - 1``: queued entries before it are stored, the ones from it on go
        out again. A ``from_seq`` the Pi never had (the relay is ahead of its journal) starts a new epoch."""
        with self._lock:
            if from_seq > self._known_max(epoch) + 1:
                target = max(self._d["epoch"], self._d["relay_epoch"], epoch) + 1
                self._d["epoch"] = min(MAX_INT, max(self._d["epoch"], target))
                self._rebase([e for e in self._queued() if e["epoch"] <= epoch], target)
            else:
                for e in self._queued(epoch):
                    if e["seq"] < from_seq:
                        e["pin"] = True        # not acknowledged: sent again at its place, the relay answers it
                game = self._d.get("game", 0)
                for e in self._entries():      # the relay lacks what the Pi believes stored: it is sent again (never
                                               # what an older host game took: that game is over)
                    if (e["epoch"] == epoch and e["seq"] >= from_seq and e["state"] in ("stored", "waiting")
                            and e.get("g", 0) >= game):
                        e["state"], e["at"] = "queued", None
                self._hold_unsendable()        # a v2 entry on a v1 link takes no place: the v1 stream stays gapless
                self._renumber(epoch, from_seq)
                self._d["relay_epoch"] = max(self._d["relay_epoch"], epoch) if from_seq > 1 else self._d["relay_epoch"]
                if epoch == self._d["relay_epoch"]:
                    self._d["relay_last"] = from_seq - 1
            self._save()

    def on_nack(self, entry_id: str | None, code: str) -> None:
        with self._lock:
            e = self._find(entry_id)
            if code in ("ended", "full"):
                self._refuse(self._queued(), code)        # nothing new is ever stored on this link
            elif e is None or e["state"] != "queued":
                return
            elif code in ("epoch-stale", "seq-conflict"):
                # the relay holds a newer epoch, or another entry at this place: continue in a newer epoch
                later = [x for x in self._queued() if (x["epoch"], x["n"]) >= (e["epoch"], e["n"])]
                self._move(later, max(self._d["epoch"], self._d["relay_epoch"] + 1, e["epoch"] + 1))
            else:   # invalid, type, final (the game is Final: may be reopened), anything unknown: this entry only
                self._refuse([e], code)
                self._renumber(e["epoch"])
            self._save()

    def requeue_final(self, v1_only: bool = False) -> int:
        """The game left Final (the host reopened it): entries the relay refused with ``final`` are queued again,
        after the acknowledged ones. Number of entries queued again. ``v1_only``: more than one field is paired, a v2
        entry is refused ``multi-field`` instead (spec 2.1a)."""
        with self._lock:
            n = self._requeue_final(v1_only)
            if n:
                self._save()
            return n

    def _requeue_final(self, v1_only: bool) -> int:
        again = [e for e in self._entries() if e["state"] == "refused" and e["code"] == "final"]
        if v1_only:
            self._refuse([e for e in again if e["type"] not in V1_TYPES], "multi-field")
            again = [e for e in again if e["type"] in V1_TYPES]
        for e in again:
            e.pop("pin", None)
            e["state"], e["code"], e["epoch"] = "queued", None, max(e["epoch"], self._d["relay_epoch"], 1)
        self._hold_unsendable()
        for ep in sorted({e["epoch"] for e in again}):
            self._renumber(ep)
        return len(again)

    def _buffered(self) -> list[dict]:
        """Entries that never reached the host's game: not sent yet (queued, held: pinned and in flight included) or
        refused as ``final`` or as an unknown ``type`` (a later welcome or a reopen would queue those again)."""
        return sorted((e for e in self._entries() if e["state"] in ("queued", "held")
                       or (e["state"] == "refused" and e["code"] in ("final", "type"))), key=lambda e: e["n"])

    def _next_target(self, later: Callable[[dict], bool]) -> int:
        """The next game's epoch: the current one when the Pi's own new game opened it (every entry in it of a later Pi
        game than the old host game's, none acknowledged), the relay holds nothing of it and nothing is on the way to it,
        else the next one."""
        cur = self._d["epoch"]
        reuse = cur > self._d["relay_epoch"] and not self.on_way and all(
            later(e) and e["state"] not in ACKED for e in self._entries() if e["epoch"] == cur)
        return cur if reuse else min(MAX_INT, max(cur, self._d["relay_epoch"]) + 1)

    def _next_game(self, v1_only: bool, pi_game: tuple | None, reopen: bool = False) -> None:
        """The host opened its next game: see the module doc. ``pi_game``: ``PiGame``, None without a journal. ``reopen``: Final, then
        live, which may be the signed scoresheet open again: what goes waits (``_wait``) but the period copies, as e3a05e07."""
        if pi_game is None:
            self._next_game_blind(v1_only)
            return
        c, frames = pi_game[:2]
        now = pi_game[2] if len(pi_game) > 2 and pi_game[2] is not None else c
        x, its = self._d.get("game_jepoch"), self._numbers()[0]
        if x is not None and c < x:
            log.warning("ho relay: journal epoch %d below the host game's Pi game %d at the next game: nothing carried",
                        c, x)
        last, was_open = self._d.get("game", 0), self._d.get("reopen")
        held_games = set() if v1_only else self._held_games()
        held, mine, took, (decided, holds) = self._signed(c, now, held_games)
        if held is not None and not v1_only:
            x, its = held["jepoch"], number_of(held)
        elif its in held_games and self._d.get("old_jepoch") is not None:    # nor X for having been on the board at the reopen
            x, its = self._d.get("old_jepoch"), self._numbers()[1]
        elif x is None or c < x:
            x, its = c, now
        # the game on the board is not X: it goes on with the open scoresheet, periods and what it writes from here on, proven or not
        on = now != its if self.numbered else c > x
        game = min(MAX_INT, last + 1)

        def stale(e: dict) -> bool:                      # it waited for its game to play on, which it did not
            return e.get("wait") == last and was_open != last and number_of(e) != now
        if v1_only:                                      # periods only, and a round a free field sat out (spec 2.9.6): X alone says it
            went = {now} if on else set()
        else:
            # what was written so far goes only of the game on the board and in play. A game that is not (played and over, an idle board, a
            # break) may be nobody's: it waits, counted, until it plays on or is resumed (``plays_on``); one that waited before stays
            waited = {number_of(e) for e in self._entries() if stale(e)}
            games = {now, *(n for e in self._entries() if _int(e.get("jepoch")) and (n := number_of(e)) < now)} - waited
            went = {n for n in games if self._provably_not(n, now, pi_game, mine, took)}
        plays = v1_only or len(pi_game) < 7 or bool(pi_game[6])
        old, old_number = x, its
        if now in went and not on:                       # X was that very game, but the signed scoresheet's it is not
            old, old_number = self._old_before(c, now, frames)
        self._d.update(old_jepoch=old, went=sorted(went))
        target = self._next_target(self._goes if old is None else lambda e: _int(e.get("jepoch")) and e["jepoch"] > old)
        # a signed scoresheet's: not again
        had = {*self._d.get("had", ()), *took, *({number_of(e) for e in (held, None if took else mine) if e is not None})}
        left = {number_of(e) for e in ([] if v1_only else self._buffered()) if _int(e.get("jepoch"))}
        self._d.update(epoch=target, game=game, game_jepoch=c, game_acked=False, had=sorted(had),
                       stay=sorted({*self._d.get("stay", ()), *left} - went - had - {now}), sent=[], follows=self._not_its(now, pi_game, took))
        self._set_number("old_number", old_number, old)
        self._set_number("game_number", now, c)
        owned = self._owned(decided, holds, old_number, last, was_open) if reopen else set()
        prev = self._d.get("owns")
        self._end_reopen()
        self._d.pop("pend", None)
        if reopen:
            self._d["reopen"] = game                     # until the game info names another scoresheet (``on_sheet``, ``_late``)
            # whose games the scoresheet that may be the signed one open again is, and when this clock saw it Final (``_held_back``): for
            # this reopen only (``game``), as an older build keeps neither and leaves this behind at its own next game
            # withdrawn again with no takeover between: the Final seen last (``on_host_mode``), not the first one the same scoresheet's
            # ``seen`` keeps (a game begun in the reopen before is of its time: owned only by what the host decided there)
            again = was_open == last and prev is not None and prev["game"] == last
            seen = prev["seen"] if again else self._d.get("seen")
            self._d["owns"] = {"game": game, "games": sorted(owned), "seen": None if seen is None else dict(seen)}
        if isinstance(self._d.get("sheets"), dict):
            gone = {str(n) for n in went | ({now} if on else set())}     # a scoresheet named for these was not their own (``sheet_of``)
            self._d["sheets"] = {k: v for k, v in self._d["sheets"].items() if k not in gone}
        was = {}
        for e in self._buffered():                       # the old host game's: never framed again
            was[e["id"]] = "queued" if e["state"] == "queued" else "away"
            shown = stale(e)
            self._drop(e)
            if shown or (v1_only and e["type"] in V1_TYPES and number_of(e) != now):
                del e["miss"]                            # shown for one host game; a round this field sat out (spec 2.9.6): no loss
        # in a break its periods go at once to a relay without the number, as e3a05e07; with it they would give a scoresheet that is
        # still empty the number of a game that may be over
        sends = plays or (not self.numbered and pi_game[6] is False)
        for e in self._entries():
            if (number_of(e) != now or not (plays or sends and e["type"] in V1_TYPES)) and self._goes(e) and self._latest(e["id"]) is e and (
                    e["id"] in was or self._given_up(e, last)):
                self._wait(e, game)
        if on or now in went:
            if sends:
                self._send(c, frames, now, was, last, v1_only, reopen or not plays)
            if not plays:
                self._d["pend"] = now
        for e in self._entries():
            if stale(e):
                e.pop("miss", None)
            elif self._given_up(e, last) and number_of(e) not in took and self._latest(e["id"]) is e and (
                    e.get("wait") != game or e["state"] in ACKED):
                e["miss"] = game
            if e.get("wait", game) < game:               # decided by this takeover: gone again, shown, or the signed scoresheet's
                del e["wait"]
        self._renumber(target, 1)

    def _send(self, c: int, frames: list[dict], now: int, was: dict, last: int, v1_only: bool = False, hold: bool = False,
              goes: Callable[[dict], bool] | None = None) -> None:
        """What game ``now``, the one on the board, wrote so far, in the journal's order: its periods as copies, the rest where it is
        proven (``went``, or ``goes``; ``hold``: that waits)."""
        d = self._d
        game, target = d["game"], d["epoch"]
        goes = goes or self._goes
        if not hold:
            d["sent"] = sorted({*d.get("sent", ()), now})
        new: set[str] = set()                            # the journal entries with a new id in this host game
        for e, f in self._line([f for f in frames if f["type"] in V1_TYPES], now, goes):
            if (e or f)["type"] in V1_TYPES:
                self._period_again(e, f, was, c, now, last, game, target)
            elif e is not None and goes(e):
                self._again(e, was.get(e["id"]), last, v1_only, game, target, new, hold)

    def _goes(self, e: dict) -> bool:
        """Of a game that is provably not the signed scoresheet's (``went``); for a relay without the number also of a later epoch."""
        old = self._d.get("old_jepoch")
        return number_of(e) in self._d.get("went", ()) and (bool(self.numbered) or old is None or (_int(e.get("jepoch")) and e["jepoch"] > old))

    def plays_on(self, pi_game: tuple | None) -> None:
        """The game on the board is in play under the open scoresheet (resumed, or the next period runs): what waited of it since the
        takeover goes there. Not while the signed one may be open again (``reopen``). Under the scoreboard lock."""
        with self._lock:
            if pi_game is None or (len(pi_game) > 6 and not pi_game[6]):
                return
            c, frames, now = pi_game[:3]
            d, game = self._d, self._d.get("game", 0)
            waits = [e for e in self._entries() if e.get("wait") == game and number_of(e) == now and self._latest(e["id"]) is e]
            due = waits or d.get("pend") == now or now in d.get("went", ()) and now not in d.get("sent", ())
            if d.get("reopen") == game or not due:
                return
            was = {}
            for e in waits:                              # (its copy, or itself again, is the newest from here on)
                was[e["id"]] = "kept" if e["state"] in ACKED else "away"
                del e["wait"]
                if e["state"] in ACKED:
                    e["miss"] = game
                else:
                    self._drop(e)
            if d.get("pend") == now:
                del d["pend"]
            # what it wrote after the takeover and held back under ``reopen`` goes, proven or not, as it would have gone then (#523)
            self._send(c, frames, now, was, game - 1, goes=lambda e: self._goes(e) or e["id"] in was)
            self._renumber(d["epoch"])
            self._save()

    def waits(self, number: int | None) -> bool:
        """Something of Pi game ``number`` waits for that game to play on (``plays_on``)."""
        with self._lock:
            game = self._d.get("game", 0)
            return number is not None and (self._d.get("pend") == number
                                           or any(e.get("wait") == game and number_of(e) == number for e in self._entries()))

    # ---- which game the signed scoresheet had ----------------------------------------------------------------------------
    def _its(self, c: int) -> list[dict]:
        """What the host's current scoresheet acknowledged, the earliest Pi game first (none of a journal epoch above ``c``: those are
        of a journal that was lost)."""
        sheet, game = self._d.get("sheet"), self._d.get("game", 0)
        since = sheet["since"] if sheet is not None and sheet["game"] == game else game
        return sorted((e for e in self._entries() if e["state"] in ACKED and e.get("g", 0) >= since and not e.get("void")
                       and _int(e.get("jepoch")) and e["jepoch"] <= c), key=lambda e: (e["jepoch"], e["n"]))

    def _held_games(self) -> set[int]:
        """The games the reopen of the host's current game holds back (``_held_back``; not owned, something of them waits) and that are
        proven not to be the reopened scoresheet's (#574): the game info named the signed one again, or that one decided entries of
        another game there. Else it may be the next scoresheet, live already, and they its own (D19: none here, fail closed)."""
        d = self._d
        game, o, sheet = d.get("game", 0), d.get("owns"), d.get("sheet")
        if d.get("reopen") != game:
            return set()
        owned = set(o["games"]) if o is not None and o["game"] == game else set()
        held = {number_of(e) for e in self._entries() if e.get("wait") == game and e["type"] not in V1_TYPES} - owned - {None}
        named = d.get("named") == game and sheet is not None and sheet["since"] < game
        if named or any(e["type"] not in V1_TYPES and e.get("g") == game and not e.get("void") and number_of(e) not in held
                        and (e["state"] in ("applied", "merged", "waiting", "superseded") or "kept" in e) for e in self._entries()):
            return held
        return set()

    def _signed(self, c: int, now: int, held_games: set[int]) -> tuple[dict | None, dict | None, set[int], tuple[set[int], set[int]]]:
        """(the earliest entry the signed scoresheet held, the earliest it acknowledged, the numbers of the games it took entries of, and
        (``_owned``) of those it holds a goal, penalty, time-out or correction of that the host decided there, and in any form).
        Held in any form, also ``waiting`` or ``superseded``: its game is that one (X), unless it only held the game on the board, which
        may be anybody's. Refused as Final it held nothing, but for one that waited in it (``kept``). A ``merged`` period alone does not
        say "took": every scoresheet has its first period. Nor does an entry of a game known to be another scoresheet's."""
        # a held game's periods that went to the reopened scoresheet prove nothing about it (#574): it would be X, refused for good
        its = [e for e in self._its(c) if not (e["type"] in V1_TYPES and number_of(e) in held_games
                                              and e.get("g", 0) >= self._d.get("game", 0))]
        took = {number_of(e) for e in its if e["state"] == "applied" or (e["state"] == "merged" and e["type"] not in V1_TYPES)}
        others = set(self._d.get("had", ())) - took
        its = [e for e in its if number_of(e) not in others and self._holding(e)]
        marks = [e for e in its if e["type"] not in V1_TYPES]
        decided = {number_of(e) for e in marks if e["state"] in ("applied", "merged", "waiting", "superseded") or "kept" in e}
        return (next((e for e in its if self._acked(e) or number_of(e) != now), None), next(filter(self._acked, its), None), took,
                (decided, {number_of(e) for e in marks}))

    @staticmethod
    def _acked(e: dict) -> bool:
        return e["state"] not in ("waiting", "superseded") and "kept" not in e

    def _holding(self, e: dict) -> bool:
        """The scoresheet it went to has it in any form. Only ``waiting`` there says nothing where a takeover sent it along (``along``)."""
        return self._acked(e) and (e["state"] != "rejected" or e["code"] not in GAME_OVER) or not self._acked(e) and "along" not in e

    def _not_its(self, now: int, pi_game: tuple, took: set[int]) -> bool:
        """Game ``now`` can go on with the next scoresheet though nobody saw it on the board at the takeover (an idle board after a
        restart): the scoresheet before had held an earlier game, or was Final when this one began. One that was open and empty then
        is its own; so is one that took entries of a game last seen at the end of a period."""
        c, frames = pi_game[:2]
        others = set(self._d.get("had", ())) - took
        if now in took:
            periods = [f["type"] for f in frames if f.get("number", c) == now and f["type"] in V1_TYPES]
            return len(took) > 1 and bool(periods) and periods[-1] == "period.start"
        return any(number_of(e) not in {now, *others} and self._holding(e) for e in self._its(c)) or self._after_final(now, now, pi_game)

    def _provably_not(self, n: int, now: int, pi_game: tuple, mine: dict | None, took: set[int]) -> bool:
        """Game ``n`` is not the signed scoresheet's (nor one's before it: ``had``). The proof: that one acknowledged another game's
        entries (and took none of ``n``), or ``n`` began after this clock itself saw it Final (or has not begun yet)."""
        c, frames = pi_game[:2]
        if n in took or n in self._d.get("had", ()):
            return False
        if not self.numbered and any(f.get("number", c) != n for f in frames):
            return False                                 # two games in this journal epoch: such a relay cannot tell them apart
        if took or mine is not None:
            others, its = took or {number_of(mine)}, self._its(c)
            here = {e["id"] for e in its}

            def late(m: int) -> bool:                    # only its end came here, what it entered before went elsewhere
                of = [e for e in self._entries() if number_of(e) == m]
                return any(e["id"] not in here for e in of) and all(e["type"] == "period.end" for e in of if e["id"] in here)
            # the late end of another scoresheet's game is no proof against what this one holds of ``n``
            weak = all(map(late, {number_of(e) for e in its if e["state"] in ("applied", "merged")} - {n}))
            if others != {n} and (self.numbered or mine["jepoch"] < c) and not (
                    weak and any(number_of(e) == n and e["type"] not in V1_TYPES and self._holding(e) for e in its)):
                return True
        return self._after_final(n, now, pi_game)

    def _after_final(self, n: int, now: int, pi_game: tuple) -> bool:
        """Game ``n`` began after this clock itself saw the scoresheet Final, or has not begun yet."""
        return self._begun_after(self._d.get("seen"), n, pi_game[0] if n == now else 0) or (n == now and self._unplayed(now, pi_game))

    def _begun_after(self, seen: dict | None, n: int, jepoch: int) -> bool:
        """Game ``n`` began after the Final ``seen`` (``_see_final``). ``jepoch``: its journal epoch where the outbox holds nothing of it."""
        if seen is not None and seen["held"]:            # the board held a game without its number then (a restored backup, #452):
            later = min((e["jepoch"] for e in self._entries() if number_of(e) == n and _int(e.get("jepoch"))),
                        default=jepoch)                  # the next number may be that game's: only a "Neues Spiel" after it is proof
            if later <= seen["epoch"]:
                return False
        return seen is not None and (n > seen["top"] or n == seen["fresh"])

    def _unplayed(self, now: int, pi_game: tuple) -> bool:
        """Nothing of game ``now``, the one on the board, was ever written."""
        c, frames = pi_game[:2]
        return ((len(pi_game) < 5 or bool(pi_game[4])) and not any(f.get("number", c) == now for f in frames)
                and not any(number_of(e) == now for e in self._entries()))

    def _see_final(self, pi_game: tuple | None) -> None:
        """This clock sees the scoresheet Final: every game numbered above ``top``, and ``fresh`` (on the board, not begun yet), begins
        after it."""
        seen = self._final_seen(pi_game)
        if seen is not None:
            self._d["seen"] = seen

    def _final_seen(self, pi_game: tuple | None) -> dict | None:
        """``seen`` for a Final this clock sees now (``_see_final``); None without a journal."""
        if pi_game is None:
            return None
        c, frames = pi_game[:2]
        now = pi_game[2] if len(pi_game) > 2 and pi_game[2] is not None else c
        top = pi_game[3] if len(pi_game) > 3 else max([now, *(f.get("number", c) for f in frames),
                                                       *(n for n in map(number_of, self._entries()) if n is not None)])
        return {"top": top, "fresh": now if self._unplayed(now, pi_game) else None, "epoch": c,
                "held": bool(pi_game[5]) if len(pi_game) > 5 else False}

    def on_sheet(self, sheet: str, pi_game: PiGame = None) -> None:
        """The host's game info names its game (tk.v3, after the mode). Another one without a next game in between: it took the link over
        while this clock was away, so nothing here says what it has. Call it with the journal kept still."""
        with self._lock:
            cur, game = self._d.get("sheet"), self._d.get("game", 0)
            if cur is not None and cur["id"] == sheet:
                if self._d.get("reopen") == game and self._d.get("named") != game:
                    self._d["named"] = game                      # the signed one, open again (``_held_games``, #574)
                    self._save()
                if cur["game"] == game:
                    return
                self._d["sheet"] = {**cur, "game": game}         # the same one, opened again
            else:
                if cur is not None and cur["game"] == game:
                    self._void()
                    self._d.pop("seen", None)
                    board = pi_game() if callable(pi_game) else pi_game
                    if self._d.get("host_mode") == "final":
                        self._see_final(board)
                        # not the scoresheet the reopen began with: what that one owned is not this one's (``owns``, D19, #523).
                        # ``reopen`` stays: what it held back waits for the next takeover, counted, and no Final scoresheet gets it
                        o = self._d.pop("owns", None)
                        if o is not None and o["game"] == self._d.get("reopen") == game and self._holds_one(o):
                            # a game it held stays held: its next entry, in flight as this one is withdrawn, would land there (#604)
                            seen = self._d.get("seen")
                            self._d["owns"] = {"game": game, "games": [], "seen": None if seen is None else dict(seen), "final": sheet}
                    else:                                # not the signed one open again (``reopen``): the next one, live already
                        self._end_reopen()
                        self.plays_on(board)
                self._d["sheet"] = {"id": sheet, "game": game, "since": game}
            if "final" in self._d.get("owns", ()):
                self._d["owns"]["final"] = sheet                 # first named after the Final (``_load``, #603)
            self._save()

    def _void(self) -> None:
        """What was acknowledged so far went to a scoresheet before the one that has the link now: it says nothing about this one."""
        for e in self._entries():
            if e["state"] in ACKED:
                e["void"] = True
                self._passed(e)

    def _passed(self, e: dict) -> None:
        """It waited for a scoresheet that is not open any more, and the open one passed it over: nobody has it (``lost``)."""
        if e["state"] == "superseded" and "void" in e and e.get("g") == self._d.get("game", 0):
            e["miss"] = e["g"]

    def _old_before(self, c: int, now: int, frames: list[dict]) -> tuple[int | None, int | None]:
        """The old X where the host's game acknowledged nothing: the one before the game on the board, never that game itself."""
        others = [f.get("number", c) for f in frames if f.get("number", c) != now]
        if others:
            return c, others[-1]
        x, its = self._d.get("game_jepoch"), self._numbers()[0]
        if x is not None and x < c and its != now:
            return x, its
        old, number = self._d.get("old_jepoch"), self._numbers()[1]
        return (old, number) if old is not None and (old < c or (old == c and number != now)) else (None, None)

    # ---- the games go on in the next host game --------------------------------------------------------------------------
    @staticmethod
    def _root(e: dict) -> str:
        """The journal entry behind an outbox entry: a copy's is the one it was made of."""
        return e.get("copy_of") or e["id"]

    def _latest(self, entry_id: str) -> dict | None:
        """The newest outbox entry of the journal entry ``entry_id`` names (itself or a copy of it)."""
        e = self._find(entry_id)
        if e is None:
            return None
        root = self._root(e)
        return max((x for x in self._entries() if self._root(x) == root), key=lambda x: x["n"])

    def _line(self, frames: list[dict], now: int, goes: Callable[[dict], bool]) -> list[tuple[dict | None, dict | None]]:
        """(outbox entry, journal frame) of everything of the game on the board, in the journal's order: each journal entry once,
        with its newest outbox entry. A frame the outbox never got stands before the next one it has."""
        newest: dict[str, dict] = {}
        place: dict[str, int] = {}
        for e in sorted(self._entries(), key=lambda e: e["n"]):
            if number_of(e) == now and (goes(e) or any(f["id"] == self._root(e) for f in frames)):
                place.setdefault(self._root(e), len(place))
                newest[self._root(e)] = e
        order, known = sorted(place, key=place.__getitem__), {f["id"]: f for f in frames}
        at = len(order)
        for f in reversed(frames):
            if f["id"] in place:
                at = order.index(f["id"])
            else:
                order.insert(at, f["id"])
        return [(newest.get(i), known.get(i)) for i in order]

    def _period_again(self, e: dict | None, f: dict | None, was: dict, c: int, now: int, last: int, game: int, target: int) -> None:
        """A ``period.start`` or ``period.end`` of the game on the board: a copy with an id of its own (as e3a05e07), also of one the
        relay has (the scoresheet takes it once); of an earlier journal epoch only where the old host game did not take it."""
        src = f or e
        if self.numbered:
            if src.get("number", src.get("jepoch", c)) != now:
                return
        elif src.get("only_numbered"):
            return
        if f is None and (e is None or not (e["id"] in was or self._given_up(e, last))):
            return
        self._carry({**src, "id": self._root(e) if e is not None else f["id"]}, c if f is not None else e["jepoch"], game, target)

    @staticmethod
    def _given_up(e: dict, last: int) -> bool:
        """The relay stored it in host game ``last`` and that one refused it for good; or it waited (``wait``): the next takeover decides
        it like anything refused as Final."""
        return "wait" in e or (e.get("g", 0) >= last and (e["state"] == "superseded" or (e["state"] == "rejected" and e["code"] in GAME_OVER)))

    def _again(self, e: dict, was: str | None, last: int, v1_only: bool, game: int, target: int, new: set, hold: bool = False) -> None:
        """A v2 entry of the game on the board. One the relay never stored goes with its own id; one it stored and the old
        host game then refused, or one whose target has a new id, with a new one (a stored id is a duplicate for good). One
        whose target stays with the old host game stays, too. ``hold``: what would go waits (``_wait``)."""
        body = e["body"]
        named = self._find(body.get("target"))
        moved = named is not None and self._root(named) in new
        if was is None and not (moved and e["state"] in ACKED) and not self._given_up(e, last):
            return
        if v1_only:
            if was is not None:
                e["code"] = "multi-field"
            return
        again = self._named(body)
        if again is None:
            return
        if hold:
            self._wait(e, game)
            return
        if was == "queued" and e["type"] == "goal.mark" and e["id"] in self._sent:
            again = body                                 # the relay may have this very goal: under another id it would count twice
        if was == "away" or (was == "queued" and (again == body or e["id"] not in self._sent)):
            self._requeue(e, again, target)
        elif self._carry({**e, "id": self._root(e), "body": again}, e["jepoch"], game, target) is not None:
            new.add(self._root(e))

    def _named(self, body: dict) -> dict | None:
        """``body`` with the ids its entries have in this host game. None: its target stayed with the old one. An end of a
        penalty that stayed there is left out (the goal counts)."""
        out = dict(body)
        for k in ("target", "ends"):
            if out.get(k) is None:
                continue
            e = self._latest(out[k])
            if e is not None and (e["state"] in ("queued", "held", "stored", "waiting") or e.get("wait") == self._d.get("game", 0)):
                out[k] = e["id"]
            elif k == "target":
                return None
            else:
                out[k] = None
        return out

    def _wait(self, e: dict, game: int) -> None:
        """The signed scoresheet may be open again (a withdrawn signature), or the game is not in play: what would go to the open one waits
        (``wait``: the host game it waits in) and is shown. One never stored stays refused as Final, so the next takeover decides it
        again; ``plays_on`` sends it."""
        if e["state"] not in ACKED:
            e.pop("miss", None)
            e["state"], e["code"], e["seq"] = "refused", "final", 0
        e["wait"] = game

    def _requeue(self, e: dict, body: dict, target: int) -> None:
        """Queued again with its own id, after everything before it."""
        for k in ("pin", "tries", "miss", "wait"):
            e.pop(k, None)
        self._d["n"] += 1
        e.update(body=body, epoch=target, seq=0, state="queued", code=None, at=None, n=self._d["n"], since=target, along=True)
        if self._holds(e["type"]):
            self._hold([e])

    def _late(self, e: dict) -> None:
        """An entry an earlier host game's relay place kept until now and the host refuses for good: once more with a new id, and
        after it what names it. Only where its game went on at the next game (``went``); after a possible reopen (``reopen``) it waits."""
        game = self._d.get("game", 0)
        if not _int(e.get("jepoch")) or e.get("g", 0) >= game or self._latest(e["id"]) is not e:
            return
        named = self._latest(e["body"]["target"]) if "target" in e["body"] else None
        if not self.numbered and named is not None and named["state"] in ("stored", "waiting") and named.get("g", 0) < game:
            return                                       # its target is refused next and takes it along
        body, target = self._named(e["body"]), self._d["epoch"]
        ids = {x["id"] for x in self._entries() if self._root(x) == self._root(e)}
        went = number_of(e) in self._d.get("went", ()) and (bool(self.numbered) or number_of(e) == self._numbers()[0])
        if went and body is not None and (self._d.get("reopen") == game or number_of(e) not in self._d.get("sent", ())):
            # final, then live: maybe the signed scoresheet open again; or its game is not in play. It waits (shown), and so does what names
            # it, whatever its state, until the game info names another scoresheet, the game plays on (``plays_on``) or the next takeover
            self._wait(e, game)
            e["miss"] = game
            for d in self._entries():
                if (self._latest(d["id"]) is d and any(d["body"].get(k) in ids for k in ("target", "ends")) and not d.get("pin")
                        and (d["state"] in ACKED or d["state"] in ("queued", "held") or d["code"] == "final")):
                    epoch = d["epoch"]
                    self._wait(d, game)                  # (a pinned one may be stored already: as ``_behind_final``)
                    self._renumber(epoch)
            return
        if (not went or body is None
                or (first := self._carry({**e, "id": self._root(e), "body": body}, e["jepoch"], game, target)) is None):
            e["miss"] = game
            return
        for d in sorted(self._entries(), key=lambda d: d["n"]):
            if d["body"].get("target") not in ids or self._latest(d["id"]) is not d:
                continue
            named = {**d["body"], "target": first["id"]}
            if d["state"] == "held":
                self._requeue(d, named, target)
            elif d["state"] in ACKED or d["state"] == "queued":      # a queued one may be on the way: unknown there, harmless
                # (its copy may have named the old id already: a copy of the copy then)
                again = d["id"] if self._find(copy_id(self._root(d), game)) is not None else self._root(d)
                self._carry({**d, "id": again, "body": named}, d["jepoch"], game, target, self._root(d))
            elif d["code"] == "final":
                d["body"] = named
        self._renumber(target)

    def _carry(self, f: dict, jepoch: int, game: int, target: int, root: str | None = None) -> dict | None:
        """Journal entry ``f`` of Pi game ``jepoch`` into host game ``game`` (epoch ``target``), queued, its own id."""
        new_id = copy_id(f["id"], game)
        if self._find(new_id) is not None or not valid_entry(new_id, f["type"], f["body"]):
            return None
        if len(self._entries()) >= MAX_ENTRIES:
            log.error("ho relay: outbox full, %s not carried into the next game", f["type"])
            return None
        self._d["n"] += 1
        e = {"id": new_id, "type": f["type"], "body": copy.deepcopy(f["body"]), "epoch": target,
             "seq": 0, "state": "queued", "code": None, "at": None, "n": self._d["n"],
             "jepoch": jepoch, "copy_of": root or f["id"], "along": True,
             **({"number": f["number"]} if f.get("number", jepoch) != jepoch else {}),
             **({"only_numbered": True} if f.get("only_numbered") else {})}
        self._entries().append(e)
        if self._holds(e["type"]):
            self._hold([e])
        return e

    # ---- what is missing ---------------------------------------------------------------------------------------------------
    def _missing(self, board: int | None) -> list[dict]:
        """Entries nothing sends any more and somebody misses: of the game on the board, and of every other game since the last
        next game. Not counted: what only closes, corrects or takes back something of a scoresheet that is signed (but not one held back
        under a reopen, ``back``, also once the next takeover kept it: #523), a goal taken back again, a period start of a game that is
        over, and a correction next to the entry it names."""
        game, had = self._d.get("game", 0), self._d.get("had", ())
        latest = self._index()
        dead = [e for e in self._entries() if latest(e["id"]) is e
                and ((e["state"] == "refused" and (e["code"] not in ("final", "type") or "wait" in e)) or ("miss" in e and e["state"] in ACKED))
                and (number_of(e) == board or game in (e.get("miss"), e.get("wait")))]
        if not dead:
            return []
        ids = {i for e in dead for i in (e["id"], self._root(e))}
        undone = {self._root(t) for e in self._entries() if e["type"] == "goal.revoke" and (t := latest(e["body"]["target"])) is not None}
        out = []
        for e in dead:
            n, body = number_of(e), e["body"]
            begins = e["type"] in ("goal.mark", "penalty.start", "timeout") or body.get("action") == "empty"
            if (body.get("target") in ids or (e["type"] == "goal.mark" and self._root(e) in undone)
                    or (not begins and n in had and "back" not in e)
                    or (e["type"] in V1_TYPES and n != board)):
                continue
            out.append(e)
        return out

    def lost(self, board: int | None) -> int:
        """How many entries are missing on the scoresheets for good (``_missing``). ``board``: the number of the game on the board."""
        with self._lock:
            return len(self._missing(board))

    def refused(self, board: int | None) -> int:
        """What the relay or the host refused besides ``lost``; not what only stayed behind with a signed scoresheet, or went again."""
        with self._lock:
            missing, latest = {e["id"] for e in self._missing(board)}, self._index()
            return sum(1 for e in self._entries() if e["state"] in ("rejected", "refused") and e["id"] not in missing
                       and "miss" not in e and "wait" not in e and e["code"] != "epoch-old" and latest(e["id"]) is e)

    def _index(self) -> Callable[[str], dict | None]:
        """``_latest`` in one pass over the entries (the status asks every few seconds: linear, not quadratic)."""
        by_id: dict[str, dict] = {}
        newest: dict[str, dict] = {}
        for e in self._entries():
            by_id[e["id"]] = e
            r = self._root(e)
            if r not in newest or e["n"] > newest[r]["n"]:
                newest[r] = e

        def latest(entry_id: str) -> dict | None:
            e = by_id.get(entry_id)
            return None if e is None else newest[self._root(e)]
        return latest

    def _prune(self) -> None:
        """A tournament runs two days: what is settled and that no rule reads any more leaves the file, so it stays small and the status cheap
        (MAX_ENTRIES). Settled: ``applied`` or ``merged`` by a host game before the previous one (and before the current scoresheet's
        first), of a journal epoch before the journal mark, X and the old X, in a relay epoch before the relay's and the Pi's, not of X's or
        the old X's game, no mark of its own. Kept all the same: per game number its first entry (the rules read which numbers were
        played), and a whole family (an entry and its copies) with everything that names it or that it names, unless all of it goes."""
        d, mark = self._d, self._d.get("journal")
        if mark is None:
            return
        game, sheet = d.get("game", 0), d.get("sheet")
        lo = min(game - 1, sheet["since"] if sheet is not None and sheet["game"] == game else game)
        floor = min(x for x in (mark["epoch"], d.get("game_jepoch"), d.get("old_jepoch")) if x is not None)
        relay, keep = min(d["relay_epoch"], d["epoch"]), set(self._numbers())
        entries = self._entries()
        first: dict[int, dict] = {}
        for e in entries:
            n = number_of(e)
            if n is not None and _int(e.get("jepoch")) and (n not in first or (e["jepoch"], e["n"]) < (first[n]["jepoch"], first[n]["n"])):
                first[n] = e

        def settled(e: dict) -> bool:
            return (e["state"] in ("applied", "merged") and _int(e.get("g")) and e["g"] < lo and _int(e.get("jepoch"))
                    and e["jepoch"] < floor and e["epoch"] < relay and number_of(e) not in keep and first.get(number_of(e)) is not e
                    and not any(k in e for k in ("miss", "wait", "pin")))
        by_id = {e["id"]: e for e in entries}
        goes: dict[str, bool] = {}
        for e in entries:
            goes[self._root(e)] = goes.get(self._root(e), True) and settled(e)
        names = [(self._root(e), [self._root(by_id[i]) for k in ("target", "ends") if (i := e["body"].get(k)) in by_id]) for e in entries]
        changed = True
        while changed:
            changed = False
            for r, named in names:
                if goes[r] and not all(goes[x] for x in named):
                    goes[r], changed = False, True
                elif not goes[r] and any(goes[x] for x in named):
                    for x in named:
                        goes[x] = False
                    changed = True
        d["entries"] = [e for e in entries if not goes[self._root(e)]]

    def _next_game_blind(self, v1_only: bool) -> None:
        """No journal (the clock tracker alone): no Pi game is known, every buffered entry moves (v1.5.1's resend)."""
        target = self._next_target(lambda e: True)
        self._d.update(epoch=target, game=min(MAX_INT, self._d.get("game", 0) + 1), game_acked=False)
        for e in self._buffered():
            e.pop("pin", None)
            e.pop("tries", None)
            self._d["n"] += 1
            e["epoch"], e["n"] = target, self._d["n"]        # in their order, after everything before
            if v1_only and e["type"] not in V1_TYPES:
                e["state"], e["code"], e["seq"] = "refused", "multi-field", 0
            elif self._holds(e["type"]):
                e["state"], e["code"], e["seq"] = "held", None, 0
            else:
                e["state"], e["code"] = "queued", None
        self._renumber(target, 1)

    def on_host_mode(self, mode: object, v1_only: bool = False, pi_game: PiGame = None) -> bool:
        """The host's ``mode`` (the welcome's or a ``mode`` frame), kept across restarts. Leaving ``final`` (for any
        mode) or ``live`` followed by ``preparation`` or ``pregame`` is the host's next game (module doc); a game never
        goes back from ``live`` and never leaves ``final`` at hockey-online. Without a stored mode, entries refused as
        ``final`` mean the host was Final; otherwise the mode is only stored and starts no next game (v1.5.1's
        behaviour); a first ``preparation`` or ``pregame`` also restarts X at the Pi's current game (a host game opened
        unseen). ``v1_only``: more than one field is paired (spec 2.1a). ``pi_game``: the Pi's current game from the
        journal (``_next_game``), or a function returning it (called only at a next game or such a first mode); call it
        with the journal kept still (the scoreboard lock held). A mode already stored is a no-op without a write. True
        when entries changed (the session sends anew)."""
        if mode not in MODES:
            return False
        with self._lock:
            prev = self._d.get("host_mode")
            if prev is None:
                if any(e["state"] == "refused" and e["code"] == "final" for e in self._entries()):
                    prev = "final"
                elif mode in ("preparation", "pregame"):
                    game = pi_game() if callable(pi_game) else pi_game
                    if game is not None:                  # a fresh host game record: only X restarts
                        self._void()
                        self._d["game_jepoch"], self._d["game_acked"] = game[0], False
                        self._set_number("game_number", game[2] if len(game) > 2 else None, game[0])
            nxt = ((prev == "final" and mode != "final")
                   or (prev == "live" and mode in ("preparation", "pregame")))
            if nxt:
                self._next_game(v1_only, pi_game() if callable(pi_game) else pi_game, prev == "final" and mode == "live")
                sheet = self._d.get("sheet")
                if prev == "final" and mode == "live" and sheet is not None and sheet["game"] == self._d["game"] - 1:
                    sheet["game"] += 1                    # the signature was withdrawn, unless another one says its name (on_sheet)
                else:
                    self._d.pop("seen", None)
                self._prune()
            o = self._d.get("owns")
            again = (mode == "final" and self._d.get("host_mode") != "final" and o is not None
                     and o["game"] == self._d.get("reopen") == self._d.get("game", 0))
            if again:
                # this build saw this reopen's Final (``_load``, #603)
                o["final"] = (self._d.get("sheet") or {}).get("id", "")
            if mode == "final" and (self._d.get("seen") is None or again):
                board = pi_game() if callable(pi_game) else pi_game
                if self._d.get("seen") is None:
                    self._see_final(board)
                    if self._d.get("seen") is not None and self._d.get("host_mode") == mode:
                        self._save()
                if again and (seen := self._final_seen(board)) is not None:
                    # signed again under its reopen (D19, #523): a game begun before this Final is of the scoresheet's time, also
                    # one begun in that reopen ("Neues Spiel"), and a withdrawal again holds it unless the scoresheet owns it
                    o["seen"] = seen
            if nxt or self._d.get("host_mode") != mode:
                self._d["host_mode"] = mode
                self._save()
            return nxt

    def on_result(self, entry_id: str, status: str, code: str | None = None) -> bool:
        """The host's result. A final one is never replaced; ``waiting`` may be followed by a final one."""
        if status not in RESULT_STATUSES:
            return False
        with self._lock:
            e = self._find(entry_id)
            if e is None or e["state"] not in ("stored", "waiting"):
                return False
            if e["state"] == "waiting" and status == "rejected" and code in GAME_OVER:
                e["kept"] = True                         # that scoresheet held it (``_signed``)
            if e["state"] == "waiting" and status in ("applied", "merged") and self._d.get("host_mode") == "live":
                e.pop("void", None)                      # it waited until a scoresheet went live: the one that is open now took it
                e["g"] = self._d.get("game", 0)
            e["state"], e["code"] = status, (code if status == "rejected" else None)
            if status == "superseded" or (status == "rejected" and code in GAME_OVER):
                self._late(e)
                self._passed(e)
            elif status in ("applied", "merged"):
                e.pop("miss", None)
            self._save()
            return True

    def pull_points(self) -> list[tuple[int, int]]:
        """(epoch, from seq) of every epoch that has acknowledged entries without a final result."""
        with self._lock:
            out: dict[int, int] = {}
            for e in self._entries():
                if e["state"] in ("stored", "waiting"):
                    out[e["epoch"]] = min(out.get(e["epoch"], e["seq"]), e["seq"])
            return sorted(out.items())

    # ---- anchor, tracker ----------------------------------------------------------------------------------------------
    def next_rev(self, floor: int = 0) -> int:
        """A new anchor revision, higher than every one used before and than ``floor`` (stored before it is used)."""
        with self._lock:
            self._d["rev"] = min(MAX_INT, max(self._d["rev"], floor) + 1)
            self._save()
            return self._d["rev"]

    def set_last_stop(self, server_ms: int | None) -> None:
        with self._lock:
            self._d["last_stop"] = server_ms
            self._save()

    def set_journal_mark(self, epoch: int, seq: int) -> None:
        """The last journal entry the relay knows (the journal's head when the link is made: nothing before it goes out)."""
        with self._lock:
            self._d["journal"] = {"epoch": epoch, "seq": seq}
            self._save()

    def set_tracker(self, state: dict) -> None:
        with self._lock:
            if self._d.get("tracker") != state:
                self._d["tracker"] = copy.deepcopy(state)
                self._save()

    # ---- reading ------------------------------------------------------------------------------------------------------
    def get(self, key: str) -> Any:
        with self._lock:
            return copy.deepcopy(self._d.get(key))

    def game_number(self) -> int | None:
        """The number of the host's current game (X)."""
        with self._lock:
            return self._numbers()[0]

    def holds_game(self, number: int | None) -> bool:
        """The host's current game is (also) the sheet of Pi game ``number``: it is X, or a game the reopened scoresheet owns
        (``owns``, D19; #594), or proven not to be the signed one's at the last
        takeover while the open one acknowledged nothing yet, or the host game holds or will take an
        entry of it (queued or held, or acknowledged into this host game and not refused). Pi games begun without the
        host's next game send into the same host game, each entry with its own number (#433), so the sheet is theirs as
        well; a game none of whose entries went to the host's current game is not (#442: a resumed game goes only to a
        sheet that is its own). An entry the signed scoresheet refused as Final that nothing decided yet (no ``miss``): refused by the
        relay, or stored into this host game and rejected by the host as ``final`` while this clock sees it Final (#483: the same refusal,
        which the next takeover decides the same way, ``_given_up``; not ``locked`` or ``no-game``, which a scoresheet that is still live
        answers too, nor a Final this clock never saw, signed and withdrawn while it was away: that scoresheet is live); or one that waits
        in this host game (``wait``, #451), counts too: the game goes on with this scoresheet when it plays on (``plays_on``) or the
        next takeover decides (``_next_game``); held apart, its later entries would be out of that decision (refused as ``apart``:
        never sent, only shown)."""
        if number is None:
            return False
        with self._lock:
            g = self._d.get("game", 0)
            unseen = self._d.get("unseen") == g     # X and its copies were taken while that game was not on the board
            final = self._d.get("host_mode") == "final"
            if not unseen and self._numbers()[0] == number or number in self._d.get("went", ()) and not self._d.get("game_acked"):
                return True
            o = self._d.get("owns")                 # the reopened scoresheet's own game, whatever was on the board (D41, #594)
            if o is not None and o["game"] == self._d.get("reopen") == g and number in o["games"]:
                return True
            return any(_int(e.get("jepoch")) and number_of(e) == number and not (unseen and "copy_of" in e)
                       and (e["state"] in ("queued", "held") or e["state"] in ACKED and e["state"] != "rejected" and e.get("g") == g
                            or e["state"] == "refused" and e["code"] == "final" and "miss" not in e or e.get("wait") == g
                            or final and e["state"] == "rejected" and e["code"] == "final" and e.get("g") == g and "miss" not in e)
                       for e in self._entries())

    def mark_unseen(self) -> None:
        """X of the host's current game was taken while the journal's game was not on the board (after a restart, before
        "Spiel fortsetzen"): it names no sheet of a game (``holds_game``, #442). Kept until the host's next game."""
        with self._lock:
            if self._d.get("unseen") != self._d.get("game", 0):
                self._d["unseen"] = self._d.get("game", 0)
                self._save()

    def set_link(self, link_id: str, *, offered: bool = False) -> None:
        """The link this outbox was made for (HoRelay._adopt). A restore of a backup moves the link record and not the outbox.
        ``offered``: the link came by a device offer (``adopt_link``): its host holds it from the accept on, so an unpair
        before the relay's welcome ends it there too (#367)."""
        with self._lock:
            self._d["link"] = link_id
            if offered:
                self._d["offered"] = True
            self._save()

    def made_for(self, link_id: object) -> bool:
        """This outbox was made for link ``link_id`` (an outbox of an older version: not known, False)."""
        with self._lock:
            return isinstance(link_id, str) and self._d.get("link") == link_id

    def sheet_of(self, number: int | None) -> str | None:
        """The host game a tk.v3 game-info named while Pi game ``number`` was last on the board (HoRelay.resumed, #442)."""
        with self._lock:
            sheets = self._d.get("sheets")
            got = sheets.get(str(number)) if isinstance(sheets, dict) and number is not None else None
            return got if isinstance(got, str) else None

    def note_sheet(self, number: int | None, game: str | None) -> None:
        """``sheet_of``: the host game ``game`` is in force while Pi game ``number`` is on the board. The last 16 games. Not for a game the
        last takeover left with the scoresheet before (``stayed``), nor while the scoresheet is Final: neither is the game's own."""
        if number is None or game is None or self.stayed(number):
            return
        with self._lock:
            if self._d.get("host_mode") == "final":
                return
            sheets = self._d.get("sheets")
            sheets = {k: v for k, v in sheets.items() if isinstance(v, str)} if isinstance(sheets, dict) else {}
            if sheets.get(str(number)) == game:
                return
            sheets.pop(str(number), None)
            sheets[str(number)] = game
            while len(sheets) > 16:
                sheets.pop(next(iter(sheets)))
            self._d["sheets"] = sheets
            self._save()

    def queued(self) -> list[dict]:
        with self._lock:
            return copy.deepcopy(self._queued())

    def held(self) -> list[dict]:
        with self._lock:
            return copy.deepcopy(sorted((e for e in self._entries() if e["state"] == "held"), key=lambda e: e["n"]))

    def entries(self) -> list[dict]:
        with self._lock:
            return copy.deepcopy(sorted(self._entries(), key=lambda e: e["n"]))

    def entry(self, entry_id: str) -> dict | None:
        with self._lock:
            return copy.deepcopy(self._find(entry_id))

    @staticmethod
    def is_final(state: str) -> bool:
        return state in FINAL_STATUSES or state == "refused"
