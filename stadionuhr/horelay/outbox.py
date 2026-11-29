"""The relay's durable outbox: every entry for hockey-online with its delivery state, the anchor revision, the period
tracker and the journal mark (``journal``: epoch and seq of the last P1 journal entry the relay has taken, written with
that entry), in ``<data>/ho-relay/outbox.json`` (atomic write, mode 0600, survives a restart and a power cut).

Entry states: ``queued`` (lokal: not acknowledged by the relay yet), ``stored`` (gesendet), then the
host's result ``waiting`` (wartet), ``applied`` (übernommen), ``merged`` (zusammengeführt), ``rejected`` (abgelehnt,
with the host's code), ``superseded`` (ersetzt), or ``refused`` (the relay refused it, with its nack code). ``held``
(lokal): a v2 entry while the relay speaks v1 (``relay_v``, from its last welcome); it has no place (seq 0), the
entries the v1 session sends stay gapless without it, and the next v2 welcome queues it again after the relay's last
seq, with its own id (idempotent). That welcome also queues again what a relay refused with ``type``.

Sequence numbers (protocol 4.2) are fixed once the relay acknowledged an entry. While an entry is queued its epoch and
seq are tentative: the relay's welcome, a resend or a nack renumbers the queued entries so they continue exactly where
the relay stands, and an entry is never dropped silently.

Every method holds one lock, so the HTTP threads (status, enqueue) and the relay thread can share it.
"""

from __future__ import annotations

import contextlib
import copy
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from ..config import atomic_write_json
from .protocol import (FINAL_STATUSES, MAX_ENTRIES, MAX_INT, MAX_SAFE_INT, RESULT_STATUSES, VERSIONS, entry_version,
                       valid_entry)

log = logging.getLogger(__name__)

FORMAT = 1
ACKED = frozenset({"stored", "waiting", "applied", "merged", "rejected", "superseded"})
MAX_TRIES = 3          # renumbering into a newer epoch, per entry, before it is refused


def _fresh() -> dict:
    return {"v": FORMAT, "epoch": 1, "relay_epoch": 0, "relay_last": 0, "rev": 0, "last_stop": None, "tracker": None, "n": 0,
            "welcomed": False, "journal": None, "relay_v": None, "entries": []}


STATES = ACKED | {"queued", "refused", "held"}


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_SAFE_INT


def _check_types(d: dict) -> None:
    """ValueError for a file whose fields have the wrong type: a hand-edited or damaged outbox is set aside, never trusted."""
    for k in ("epoch", "relay_epoch", "relay_last", "rev", "n"):
        if k in d and not _int(d[k]):
            raise ValueError(f"bad {k}")
    if "epoch" in d and d["epoch"] < 1:
        raise ValueError("bad epoch")
    if "welcomed" in d and not isinstance(d["welcomed"], bool):
        raise ValueError("bad welcomed")
    if d.get("relay_v") is not None and not (_int(d["relay_v"]) and d["relay_v"] in VERSIONS):
        raise ValueError("bad relay_v")
    if d.get("last_stop") is not None and not _int(d["last_stop"]):
        raise ValueError("bad last_stop")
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
            if self._holds(type_):
                self._hold([e])               # the relay speaks v1: kept, no place, sent after the next v2 welcome
            self._entries().append(e)
            if journal is not None:
                e["jepoch"] = journal[0]
                self._d["journal"] = {"epoch": journal[0], "seq": journal[1]}
            self._save()
            return copy.deepcopy(e)

    def new_epoch(self) -> int:
        with self._lock:
            self._d["epoch"] = min(MAX_INT, self._d["epoch"] + 1)
            self._save()
            return self._d["epoch"]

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
                for e in self._entries():      # the relay lacks what the Pi believes stored: it is sent again
                    if e["epoch"] == epoch and e["seq"] >= from_seq and e["state"] in ("stored", "waiting"):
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

    def requeue_final(self) -> int:
        """The game left Final (the host reopened it): entries the relay refused with ``final`` are queued again,
        after the acknowledged ones. Number of entries queued again."""
        with self._lock:
            again = [e for e in self._entries() if e["state"] == "refused" and e["code"] == "final"]
            for e in again:
                e.pop("pin", None)
                e["state"], e["code"], e["epoch"] = "queued", None, max(e["epoch"], self._d["relay_epoch"], 1)
            self._hold_unsendable()
            for ep in sorted({e["epoch"] for e in again}):
                self._renumber(ep)
            if again:
                self._save()
            return len(again)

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
