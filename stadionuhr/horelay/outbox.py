"""The relay's durable outbox: every entry for hockey-online with its delivery state, the anchor revision, the period
tracker and the journal mark (``journal``: epoch and seq of the last P1 journal entry the relay has taken, written with
that entry), in ``<data>/ho-relay/outbox.json`` (atomic write, mode 0600, survives a restart and a power cut).

Entry states: ``queued`` (lokal: not acknowledged by the relay yet), ``stored`` (gesendet), then the
host's result ``waiting`` (wartet), ``applied`` (übernommen), ``merged`` (zusammengeführt), ``rejected`` (abgelehnt,
with the host's code), ``superseded`` (ersetzt), or ``refused`` (the relay refused it, with its nack code). ``held``
(lokal): a v2 entry while the relay speaks v1 (``relay_v``, from its last welcome); it has no place (seq 0), the
entries the v1 session sends stay gapless without it, and the next v2 welcome queues it again after the relay's last
seq, with its own id (idempotent). That welcome also queues again what a relay refused with ``type``.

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

At the next game, in one write, with C the Pi's current journal epoch (``pi_game``, read from the journal): nothing the
outbox holds for the old host game is ever framed again (queued, held, pinned, in flight, refused as ``final`` or
``type``: refused ``epoch-old``; an acknowledged one is never sent again, not even on a ``resend``); the game counter
rises and a new epoch opens. When C is later than X, the ``period.start`` and ``period.end`` entries of Pi game C go
into it, read from the journal (never from the outbox, never a v2 type), in the journal's order, with ids of their own
(``copy_id``: derived from the field's id and the game, so the same after a restart; an id never goes to two epochs).
The Pi games between X and C are dropped. When C is X the new epoch starts empty. Then X is C, and the old X stays known
(``old_jepoch``): an entry of it, or of an earlier Pi game, that comes after the next game began (the Pi still ends the
round of the other fields) is refused ``epoch-old`` at once. The new epoch is the current one when the Pi's own new game
opened it and the relay holds nothing of it (a single field: v1.5.1's place), else the next one. A journal epoch below X
(the journal was lost or restored) starts a new Pi game sequence: ``old_jepoch`` is cleared, with a warning, and X is
that epoch, so nothing from before that point is ever carried; at a next game a C below X counts as X. Without a journal
(``pi_game`` None, the clock tracker alone) every buffered entry moves and nothing is copied, as in v1.5.1. No new entry
state: a v1.5.1 build reads this file as before.

An entry in flight when the next game is detected can still be stored by the relay after the host opened its next game
(the relay answers it after the ``mode`` frame): the Pi cannot take it back, so the next host game may then hold that
entry next to its copy (a second ``period.start``). Nothing of a Pi game before X can get there that way.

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


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_SAFE_INT


def _check_types(d: dict) -> None:
    """ValueError for a file whose fields have the wrong type: a hand-edited or damaged outbox is set aside, never trusted."""
    for k in ("epoch", "relay_epoch", "relay_last", "rev", "n", "game"):
        if k in d and not _int(d[k]):
            raise ValueError(f"bad {k}")
    if "epoch" in d and d["epoch"] < 1:
        raise ValueError("bad epoch")
    for k in ("welcomed", "game_acked"):
        if k in d and not isinstance(d[k], bool):
            raise ValueError(f"bad {k}")
    if d.get("relay_v") is not None and not (_int(d["relay_v"]) and d["relay_v"] in VERSIONS):
        raise ValueError("bad relay_v")
    if d.get("last_stop") is not None and not _int(d["last_stop"]):
        raise ValueError("bad last_stop")
    for k in ("game_jepoch", "old_jepoch"):
        if d.get(k) is not None and not _int(d[k]):
            raise ValueError(f"bad {k}")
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


PiGame = tuple[int, list[dict]] | Callable[[], tuple[int, list[dict]] | None] | None


class Outbox:
    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self._d = self._load()

    # ---- file ---------------------------------------------------------------------------------------------------------
    def _load(self) -> dict:
        if self.path is None or not self.path.exists():
            return _fresh()
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or d.get("v") != FORMAT or not isinstance(d.get("entries"), list):
                raise ValueError("not an outbox")
            _check_types(d)
            if "game_jepoch" not in d:
                # a v1.5.1 file may span several Pi games in one host game: the host's game is the latest of them
                acked = [e["jepoch"] for e in d["entries"] if e["state"] in ACKED and _int(e.get("jepoch"))]
                d = {**d, "game_jepoch": max(acked, default=None), "game_acked": bool(acked)}
            return {**_fresh(), **d}
        except (OSError, ValueError) as e:
            bad = self.path.with_name(self.path.name + ".corrupt")
            log.error("unreadable relay outbox (%s), moved to %s and starting fresh", type(e).__name__, bad.name)
            with contextlib.suppress(OSError):
                os.replace(self.path, bad)
            return _fresh()

    def _save(self) -> None:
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

    def _refuse(self, entries: list[dict], code: str) -> None:
        for e in entries:
            e["state"], e["code"] = "refused", code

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
            if e.get("jepoch", game) < game:
                e["state"], e["code"], e["seq"] = "refused", "epoch-old", 0
            else:
                e["state"], e["code"], e["epoch"] = "queued", None, max(e["epoch"], self._d["epoch"], epoch, 1)
                out.append(e)
        return out

    # ---- writing ------------------------------------------------------------------------------------------------------
    def append(self, entry_id: str, type_: str, body: dict, journal: tuple[int, int] | None = None) -> dict:
        """A new entry in the current epoch, queued. ValueError for a malformed entry, a known id or a full outbox.
        ``journal``: (epoch, seq) of the P1 journal entry it comes from, saved as the journal mark in the same write."""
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
            e = {"id": entry_id, "type": type_, "body": copy.deepcopy(body), "epoch": epoch, "seq": seq,
                 "state": "queued", "code": None, "at": None, "n": self._d["n"]}
            if journal is not None:
                self._journal_regress(journal[0])
            old = self._d.get("old_jepoch")
            if journal is not None and old is not None and journal[0] <= old:
                # the Pi game of the host's previous game, after the host opened its next one: never sent
                e["state"], e["code"], e["seq"] = "refused", "epoch-old", 0
            elif self._holds(type_):
                self._hold([e])               # the relay speaks v1: kept, no place, sent after the next v2 welcome
            self._entries().append(e)
            if journal is not None:
                e["jepoch"] = journal[0]
                self._d["journal"] = {"epoch": journal[0], "seq": journal[1]}
            self._save()
            return copy.deepcopy(e)

    def _journal_regress(self, jepoch: int) -> None:
        """A journal epoch below the field's current Pi game (the journal was lost or restored): a new sequence of Pi
        games, never refused for good. X becomes that epoch, so a next game carries only a later Pi game: nothing from
        before this point."""
        cur, old = self._d.get("game_jepoch"), self._d.get("old_jepoch")
        if (cur is not None and jepoch < cur) or (old is not None and jepoch < old):
            log.warning("ho relay: journal epoch %d below the field's game (%s, previous %s): a new Pi game sequence",
                        jepoch, cur, old)
            self._d["old_jepoch"], self._d["game_jepoch"] = None, jepoch

    def new_epoch(self) -> int:
        with self._lock:
            self._d["epoch"] = min(MAX_INT, self._d["epoch"] + 1)
            self._save()
            return self._d["epoch"]

    def set_game_journal(self, epoch: int | None) -> None:
        """The Pi game (journal epoch) of the host's current game: the journal's epoch when the link is made."""
        with self._lock:
            self._d["game_jepoch"], self._d["game_acked"] = epoch, False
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

    def on_welcome(self, epoch: int, last_seq: int, version: int = 1) -> None:
        """The relay's newest stored entry is (epoch, last_seq): the queued entries continue right after it. When the
        relay is ahead of the Pi's journal (it lost or reset it) the Pi starts a new epoch above the relay's.
        ``version``: the protocol the session speaks. Below 2 the queued v2 entries are held; from 2 the held ones (and
        those refused as an unknown ``type``) are queued again, with their own ids, after the relay's last seq."""
        with self._lock:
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
            if e is None or e["state"] != "queued":
                return False
            old = e["epoch"]
            e["state"], e["epoch"], e["seq"], e["at"] = "stored", epoch, seq, at_server_ms
            e["g"] = self._d.get("game", 0)     # the host game it went to
            if _int(e.get("jepoch")):           # the host game's Pi game: the earliest it acknowledged
                cur = self._d.get("game_jepoch")
                acked = self._d.get("game_acked") and cur is not None
                self._d["game_jepoch"] = min(cur, e["jepoch"]) if acked else e["jepoch"]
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
        game than the old host game's, none acknowledged) and the relay holds nothing of it, else the next one."""
        cur = self._d["epoch"]
        reuse = cur > self._d["relay_epoch"] and all(later(e) and e["state"] not in ACKED
                                                     for e in self._entries() if e["epoch"] == cur)
        return cur if reuse else min(MAX_INT, max(cur, self._d["relay_epoch"]) + 1)

    def _next_game(self, v1_only: bool, pi_game: tuple[int, list[dict]] | None) -> None:
        """The host opened its next game: see the module doc. ``pi_game``: (C, the ``period.start`` and ``period.end``
        frames of journal epoch C with this field's ids, in the journal's order), None without a journal."""
        if pi_game is None:
            self._next_game_blind(v1_only)
            return
        c, frames = pi_game
        x = self._d.get("game_jepoch")
        if x is not None and c < x:
            log.warning("ho relay: journal epoch %d below the host game's Pi game %d at the next game: nothing carried",
                        c, x)
        x = c if x is None or c < x else x
        target = self._next_target(lambda e: _int(e.get("jepoch")) and e["jepoch"] > x)
        for e in self._buffered():                       # the old host game's: never framed again
            e.pop("pin", None)
            e["state"], e["code"], e["seq"] = "refused", "epoch-old", 0
        game = min(MAX_INT, self._d.get("game", 0) + 1)
        self._d.update(epoch=target, game=game, old_jepoch=x, game_jepoch=c, game_acked=False)
        if c > x:
            for f in frames:
                if f["type"] in V1_TYPES:
                    self._carry(f, c, game, target)
        self._renumber(target, 1)

    def _carry(self, f: dict, jepoch: int, game: int, target: int) -> None:
        """Journal entry ``f`` of Pi game ``jepoch`` into host game ``game`` (epoch ``target``), queued, its own id."""
        new_id = copy_id(f["id"], game)
        if self._find(new_id) is not None or not valid_entry(new_id, f["type"], f["body"]):
            return
        if len(self._entries()) >= MAX_ENTRIES:
            log.error("ho relay: outbox full, %s not carried into the next game", f["type"])
            return
        self._d["n"] += 1
        self._entries().append({"id": new_id, "type": f["type"], "body": copy.deepcopy(f["body"]), "epoch": target,
                                "seq": 0, "state": "queued", "code": None, "at": None, "n": self._d["n"],
                                "jepoch": jepoch, "copy_of": f["id"]})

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
                        self._d["game_jepoch"], self._d["game_acked"] = game[0], False
            nxt = ((prev == "final" and mode != "final")
                   or (prev == "live" and mode in ("preparation", "pregame")))
            if nxt:
                self._next_game(v1_only, pi_game() if callable(pi_game) else pi_game)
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
            e["state"], e["code"] = status, (code if status == "rejected" else None)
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
