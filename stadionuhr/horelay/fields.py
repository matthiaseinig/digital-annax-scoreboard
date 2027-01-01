"""Multi-field mode (issue #217; hockey-online docs/architecture/tk-multi-field.md): one StadionUhr, up to three
hockey-online links at once, one per field, each with its own journal of entries, acks, reconnects and epochs.

``HoFields`` coordinates one ``HoRelay`` per field:

* field ``A`` is the existing link: config section ``ho_relay``, ``ho-relay/outbox.json``, the journal's own entry ids.
  A v1.5.1 device loads its config.json and outbox.json unchanged as field A with a field count of 1;
* fields ``B`` and ``C``: sections ``ho_relay_b`` and ``ho_relay_c`` (0600 like every config write, backup secrets),
  ``ho-relay/outbox-B.json`` and ``outbox-C.json``, entry ids of their own (service.field_entry_id);
* the field count lives in config.json section ``ho_fields`` (``{"count": n}``, missing means 1). It changes only while
  the clock is stopped; a field that falls away is unpaired (``{"t":"end"}``), also one found at startup. Offers and offer
  links do not hold the count (#322, D156: offers are per field; ``on_count`` tells the offers, a field that falls away
  withdraws its offer). Back at one field, once the links of B and C are over, ``ho_relay_b``, ``ho_relay_c`` and ``ho_fields`` leave config.json, so a
  device downgraded to v1.5.1 makes and restores its backups as before;
* the gate ``multi()``: more than one field that is set up is paired (an ending link does not count). While it is on,
  only period start and end (and the anchors) go out on any link (spec 2.1a); when it turns on, the v2 entries still
  waiting are refused locally (``multi-field``). It turns on at once and off only while the clock is stopped, so a
  running game never switches the game-event keys back on half way. ``multi()`` never blocks: it is read under the scoreboard lock.
* ``multi_setting()``: more than one field is set up. Then the Pi's "Neues Spiel" opens no relay epoch: each field's
  scorekeeper opens the next game at its own time (Outbox.on_host_mode).

Every field gets every clock event; an unpaired field gets nothing and catches nothing up when paired later.
"""

from __future__ import annotations

import functools
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .protocol import V2_TYPES
from .service import HoRelay, RelayError

log = logging.getLogger(__name__)

FIELDS = ("A", "B", "C")
SECTIONS = {"A": "ho_relay", "B": "ho_relay_b", "C": "ho_relay_c"}
OUTBOXES = {"A": "outbox.json", "B": "outbox-B.json", "C": "outbox-C.json"}
COUNT_KEY = "ho_fields"
MULTI_CODE = "multi_field"
MULTI_TEXT = "Bei mehreren Feldern am Spielbericht erfassen"
OPEN_STATES = frozenset({"queued", "held", "stored", "waiting"})   # "offene Einträge": no final result yet


class HoFields:
    def __init__(self, config, data_dir: str | Path | None, *, board, wallclock, clock_running: Callable[[], bool],
                 offer_link_active: Callable[[], bool] | None = None, relay_kw: dict | None = None, max_fields: int = 3,
                 anchor_hold: Callable[[], bool] | None = None, hold_state: Callable[[], tuple] | None = None):
        """``clock_running`` must not block (an attribute read): ``multi()`` asks it under the scoreboard lock.
        ``offer_link_active`` is no longer asked (#322: offers are per field); kept for callers of before. ``relay_kw``: keyword arguments of every HoRelay (base, timings; tests). ``anchor_hold``:
        while it says True no field samples the clock or sends an anchor (after a restart, server.py AnchorHold). ``hold_state``:
        AnchorHold.state, for the one anchor of the real game that may still go during the hold (#526)."""
        if not 1 <= max_fields <= len(FIELDS):
            raise ValueError(f"max_fields must be 1..{len(FIELDS)}")
        self.config = config
        self.max = max_fields
        self.names: tuple[str, ...] = FIELDS[:max_fields]
        self._clock_running = clock_running
        self.on_count: list[Callable[[], None]] = []     # after a count change (the offers of a field that went)
        self._gate: tuple[bool, bool] = (False, False)   # (on, off wanted once the clock stops): one atomic read
        self._gate_mu = threading.Lock()
        self._pair_mu = threading.Lock()                 # one pair or count change at a time (a link on one field)
        self._count = self._read_count()
        kw = dict(relay_kw or {})
        self._relays: dict[str, HoRelay] = {}
        for f in self.names:
            r = HoRelay(config, data_dir, board=board, wallclock=wallclock, field=f, section=SECTIONS[f],
                        outbox=OUTBOXES[f], multi=self.multi, shared_games=self.multi_setting,
                        link_taken=functools.partial(self._taken, f), anchor_hold=anchor_hold,
                        hold_state=hold_state, **kw)
            r.on_change.append(self._refresh)
            self._relays[f] = r
        self._end_inactive()
        self._refresh()

    # ---- fields -----------------------------------------------------------------------------------------------------
    def relay(self, f: str) -> HoRelay:
        """The link of field ``f``; "A" is the existing single link. KeyError for a field this Pi does not have."""
        return self._relays[f]

    def _field(self, f: object) -> HoRelay:
        if not isinstance(f, str) or f not in self._relays:
            raise RelayError("bad_field", "Unbekanntes Feld.", 404)
        return self._relays[f]

    def active(self) -> tuple[str, ...]:
        """The fields that are set up (the first ``count()``)."""
        return self.names[:self._count]

    def _read_count(self) -> int:
        rec = self.config.get(COUNT_KEY)
        n = rec.get("count") if isinstance(rec, dict) else None
        if not isinstance(n, int) or isinstance(n, bool) or n < 1:
            return 1
        return min(n, self.max)

    def count(self) -> int:
        return self._count

    def multi_setting(self) -> bool:
        """More than one field is set up (lock-free: read under the scoreboard lock)."""
        return self._count > 1

    def _taken(self, f: str, link_id: str) -> bool:
        """Another field holds the link ``link_id``."""
        return any(g != f and (r.link() or {}).get("link_id") == link_id for g, r in self._relays.items())

    # ---- the gate ---------------------------------------------------------------------------------------------------
    def multi(self) -> bool:
        """More than one field paired: only time, horn and music at the Pi. Never blocks (no lock waited for)."""
        on, want_off = self._gate
        if on and want_off and not self._clock_running() and self._gate_mu.acquire(blocking=False):
            try:
                if self._gate == (True, True):
                    self._gate = (False, False)
            finally:
                self._gate_mu.release()
        return self._gate[0]

    def _end_inactive(self) -> None:
        """The links of fields that are not set up (a count lowered, a restore) are ended."""
        for f in self.names[self._read_count():]:
            r = self._relays[f]
            rec = r.link()
            if rec is not None and not rec.get("ending"):
                log.info("ho fields: field %s is not set up, its link ends", f)
                try:
                    r.unpair(0.0)
                except OSError as e:   # the card refused the write: the next refresh tries again
                    log.error("ho fields: field %s not unpaired (%s)", f, type(e).__name__)

    def _tidy(self) -> None:
        """One field and no link left on B or C: their sections and the count leave config.json (v1.5.1 knows none).
        Never while a count change or a pairing runs (it would race the count's write): the next refresh does it."""
        if not self._pair_mu.acquire(blocking=False):
            return
        try:
            if self._read_count() != 1 or any(self._relays[f].link() is not None for f in self.names[1:]):
                return
            for key in [SECTIONS[f] for f in FIELDS[1:]] + [COUNT_KEY]:
                if self.config.get(key) is not None:
                    try:
                        self.config.delete(key)
                    except OSError as e:
                        log.error("ho fields: %s not removed (%s)", key, type(e).__name__)
        finally:
            self._pair_mu.release()

    def _refresh(self) -> None:
        """Count and gate from the link records (after a pair, an unpair, a link that ended, a restore). Only the fields
        that are set up count."""
        self._count = self._read_count()
        self._tidy()
        linked = 0
        for f in self.active():
            rec = self._relays[f].link()
            if rec is not None and not rec.get("ending"):
                linked += 1
        with self._gate_mu:
            on = self._gate[0]
            if linked > 1:
                self._gate = (True, False)
            elif on:
                self._gate = (True, True) if self._clock_running() else (False, False)
        if linked > 1 and not on:
            log.info("ho fields: more than one field paired, only period start and end go out")
            for r in self._relays.values():
                r.outbox.refuse_types(V2_TYPES, "multi-field")

    def state(self) -> dict:
        """The part of the app state (``"multi_field"``)."""
        return {"on": self.multi(), "count": self._count}

    # ---- count, pairing ---------------------------------------------------------------------------------------------
    def set_count(self, n: object) -> dict:
        """"Anzahl Felder". RelayError 422 ``bad_count``; 409 ``clock_running`` (only with the clock stopped). Fields that
        fall away are unpaired (the end goes to the relay as soon as it is reachable) and their offers withdrawn
        (``on_count``)."""
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= self.max:
            raise RelayError("bad_count", f"Anzahl Felder: 1 bis {self.max}.", 422)
        with self._pair_mu:
            self._count = self._read_count()
            if n != self._count:
                if self._clock_running():
                    raise RelayError("clock_running", "Die Anzahl Felder lässt sich nur bei gestoppter Uhr ändern.",
                                     409)
                self.config.set(COUNT_KEY, {"count": n})
                changed, self._count = True, n          # written first: an offer stored meanwhile sees its field go
                log.info("ho fields: %d field(s)", n)
                self._end_inactive()
            else:
                changed = False
        self._refresh()
        if changed:
            for cb in list(self.on_count):
                try:
                    cb()
                except Exception as e:   # noqa: BLE001 - the count is set; an offer that stays ends with its field's poll
                    log.warning("ho fields: count listener failed (%s)", type(e).__name__)
        return self.status()

    def pair(self, f: object, code: object) -> dict:
        """Pairs field ``f`` with the scorekeeper's code (HoRelay.pair). 409 ``field_off`` for a field that is not set
        up, ``link_in_use`` when the relay hands out a link another field holds."""
        r = self._field(f)
        with self._pair_mu:                 # the count may not change between the check and the pairing
            if f not in self.active():
                raise RelayError("field_off", f"Feld {f} ist nicht eingestellt. Erst die Anzahl Felder erhöhen.", 409)
            return r.pair(code)

    def unpair(self, f: object, wait_s: float = 5.0) -> dict:
        return self._field(f).unpair(wait_s)

    # ---- lifecycle --------------------------------------------------------------------------------------------------
    def attach_journal(self, journal) -> None:
        for r in self._relays.values():
            r.attach_journal(journal)

    def start(self) -> None:
        for r in self._relays.values():
            r.start()

    def resumed(self, before: int | None = None) -> None:
        """"Spiel fortsetzen" brought a stored game back: each field looks whether its sheet is that game's (HoRelay.resumed;
        ``before``: the number in the save). Under the scoreboard lock."""
        for r in self._relays.values():
            r.resumed(before)

    def resample(self) -> None:
        """Every field samples the clock at once (the anchor hold ended). Never blocks."""
        for r in self._relays.values():
            r.resample()

    def wake_senders(self) -> None:
        """Every field's sender looks at its anchor again (the hold's game was confirmed, #526). Never blocks."""
        for r in self._relays.values():
            r.wake_sender()

    def close(self, timeout: float = 3.0) -> None:
        """Stops every field's thread, all at once (one timeout in all)."""
        for r in self._relays.values():
            r.close(0.0)
        deadline = time.monotonic() + timeout
        for r in self._relays.values():
            t = r._thread
            if t is not None:
                t.join(max(0.0, deadline - time.monotonic()))

    # ---- status -----------------------------------------------------------------------------------------------------
    def _row(self, f: str) -> dict[str, Any]:
        r = self._relays[f]
        st = r.status()
        entries = st["entries"]
        mode = st["mode"] if st["mode"] is not None else (r.outbox.get("host_mode") if st["paired"] else None)
        last = entries[-1] if entries else None
        # "Feld frei" (spec 2.9.6): the host answered the latest clock event with waiting (pregame) or a final nack
        free = bool(st["paired"] and last is not None
                    and (last["state"] == "waiting" or (last["state"] == "refused" and last["code"] == "final")))
        return {"field": f, "paired": st["paired"], "state": st["state"], "since": st["since"], "peer_mode": mode,
                "open_entries": sum(1 for e in entries if e["state"] in OPEN_STATES), "free": free,
                "lost": st["lost"]}

    def status(self) -> dict:
        """``GET /api/ho/fields``: the fields that are set up and any other that still holds a link (its end is under
        way). Never a token. A link that came for a field that is not set up (a restore) is ended here."""
        self._end_inactive()
        self._refresh()
        shown = [f for f in self.names if f in self.active() or self._relays[f].link() is not None]
        return {"count": self._count, "max": self.max, "multi": self.multi(),
                "fields": [self._row(f) for f in shown]}
