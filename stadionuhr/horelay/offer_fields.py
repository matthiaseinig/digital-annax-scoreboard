"""The offers of every field, and the 10 s discovery (StadionUhr#322; hockey-online D156, tk-relay-protocol 9.11, #1939).

One ``HoOffers`` per field (stadionuhr/horelay/offer.py), A, B and C after ``HoFields.names``. Field A is the offer of
before: the ``ho_offer`` record, the read side, the panel's triggers. B and C keep nothing on the card; the closed games
and the "offers off" timers are device-wide (``OfferShared``).

* **One field** (the default): everything goes to field A as before; no ``field`` in any request, so hockey-online
  without D156 keeps working unchanged.
* **More fields:** every post names its field (``{"v":1,"gameUuid":...,"field":"B"}``). The board's teams name no field's
  game, so nothing is offered by itself (owner decision 2 of D156: an automatic offer per field needs the field's own
  venue string, which this change does not add); the dialog lists the games at the venue and the operator connects one
  per field with one tap. A game offered or linked on one field is no candidate for another; a tap that moves a game to
  another field withdraws it on the first. A field that holds a link (code or offer), an open offer or an ending link
  is not free. "Neues Spiel" withdraws the open offers and ends no link (links follow their scoresheets, 9.11.7). A
  host without D156 answers 400 ``schema``: no field offers for ten minutes, the code path stays (``field_unsupported``).
* **Field count:** changes with offers and offer links (the 409 ``offer_link`` of HoFields is gone). A field that falls
  away withdraws its open offer (its link ends by HoFields).
* **Discovery** (AC6): ``discover`` every ``DISCOVER_S`` (10 s) on its own thread, local: the cached schedule rows. The
  schedule's cache may be ``FAST_AGE_S`` (60 s, the gateway's edge TTL with live games) old only while a field is free
  and a game at the venue is expected (``schedule_age``: not final and starting within 90 minutes, or live or started
  within the last 4 hours); otherwise the 15 minutes of stadionuhr/ho/venue.py. "Mit Hockey Online verbinden" reads it
  once more at once (a conditional request), at most once every ``CONNECT_READ_S`` (30 s; taps in between use the cache).
* **Request budget** (verifier of PR #346, decision 6): the open offers' polls are spread over the fields
  (``poll_interval``: one offer every 10 s, two every 16 s each, three every 24 s each, so at most 7.5 polls a minute), and a
  429 on a poll holds that field's next poll back for its Retry-After. The batched poll of protocol 9.11.4 is #347.

The status (``state.ho_offer``, ``GET /api/ho/offer``) is field A's of before plus ``multi``; with more fields also
``fields`` (one row per field that is set up: ``{field, phase, offer, refused, linked}``), ``candidates`` (the shared list)
and ``free`` (the fields a tap may connect).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from ..ho.match import CHOOSE, LIVE_BACK_MS, PROPOSE, WINDOW_MS
from ..ho.venue import CACHE_S
from .offer import MAX_CANDIDATES, HoOffers, OfferShared, _u
from .offer_client import OfferError

log = logging.getLogger(__name__)

DISCOVER_S = 10.0          # the tick: a game at the venue is offered or shown within 10 s (#322 AC6)
FAST_AGE_S = 60.0          # the schedule's age while a game is expected and a field is free
CONNECT_READ_S = 30.0      # "Mit Hockey Online verbinden" forces a schedule read at most this often


def poll_interval(open_offers: int, base: float = 10.0) -> float:
    """Seconds between two polls of one field's open offer: ``base`` with one offer, ``0.8 * base`` per offer with more
    (two: 16 s, three: 24 s at the protocol's 10 s), so the device's polls stay at 7.5 a minute or fewer."""
    n = max(1, int(open_offers))
    return base if n == 1 else 0.8 * base * n


def schedule_age(rows: list, now_ms: int, *, free: bool) -> float:
    """How old the cached schedule may be for the next tick: FAST_AGE_S while a field is free and a game at the venue is
    expected (not final, starting within 90 minutes from now, or live, or started within the last 4 hours), else CACHE_S."""
    if not free:
        return CACHE_S
    for g in rows or ():
        if not isinstance(g, dict) or g.get("state") == "final":
            continue
        start = g.get("start_utc")
        if g.get("state") == "live":
            return FAST_AGE_S
        if isinstance(start, (int, float)) and -LIVE_BACK_MS <= start - now_ms <= WINDOW_MS:
            return FAST_AGE_S
    return CACHE_S


class HoOfferFields:
    def __init__(self, device, fields, *, games: Callable[..., list], teams, synced: Callable[[], bool],
                 allowed: Callable[[], bool] = lambda: True, clubs: Callable[[], Any] = lambda: None,
                 link_read=None, unlink_read=None, on_change: Callable[[], None] | None = None, config=None,
                 client=None, poll_s: float | None = None, tick_s: float = DISCOVER_S,
                 board_fresh: Callable[[], bool] = lambda: True,
                 wall: Callable[[], float] = time.time, mono: Callable[[], float] = time.monotonic):
        """``fields``: the HoFields. ``allowed``: no test or practice game, no Eisdisco (per field: and the field is set up).
        ``tick_s``: the discovery tick (0: none, the caller ticks)."""
        self.device, self.fields = device, fields
        self._games, self._on_change = games, on_change
        self.tick_s, self.wall, self.mono = tick_s, wall, mono
        self._shared = OfferShared()
        self._multi_dec: dict | None = None      # with more fields: {"candidates", "manual", "at"}
        self._last_rows: list = []
        self._last_forced = -CONNECT_READ_S       # mono of the last forced schedule read ("Mit Hockey Online verbinden")
        base = 10.0 if poll_s is None else float(poll_s)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        kw: dict[str, Any] = {"wall": wall, "mono": mono}
        if poll_s is not None:
            kw["poll_s"] = poll_s
        if client is not None:
            kw["client"] = client
        self.by_field: dict[str, HoOffers] = {}
        for f in fields.names:
            first = f == fields.names[0]
            self.by_field[f] = HoOffers(
                device, fields.relay(f), games=self._rows, teams=teams, synced=synced,
                allowed=(lambda f=f: bool(allowed()) and f in self.fields.active()), clubs=clubs,
                link_read=link_read if first else None, unlink_read=unlink_read if first else None,
                on_change=on_change, config=config if first else None, field=f, send_field=self.multi,
                shared=self._shared, board_fresh=board_fresh,
                poll_every=lambda base=base: poll_interval(self._open_count(), base), **kw)
            fields.relay(f).on_pair.append(self.by_field[f].on_code_link)    # a code on a field withdraws its offer
        self.a = self.by_field[fields.names[0]]
        self.client = self.a.client

    # ---- the rows, with the cadence -----------------------------------------------------------------------------------
    def _rows(self, max_age: float | None = None) -> list:
        rows = self._games() if max_age is None else self._games(max_age=max_age)
        self._last_rows = list(rows) if isinstance(rows, list) else []
        return rows

    def multi(self) -> bool:
        return self.fields.multi_setting()

    def _open_count(self) -> int:
        """Offers being polled now (open, or accepted and not collected): every field's poll is spread over them."""
        return sum(1 for o in self.by_field.values() if o._offer is not None)

    def _forced_age(self) -> float | None:
        """0 (one conditional read) when the last forced read is at least CONNECT_READ_S old, else the cache."""
        now = self.mono()
        if now - self._last_forced >= CONNECT_READ_S:
            self._last_forced = now
            return 0.0
        return None

    def _free(self) -> list[str]:
        """The fields a tap may connect now: set up, enrolled, no link, no open offer, nothing ending."""
        out = []
        for f in self.fields.active():
            o = self.by_field[f]
            if (o._offer is None and o._ending is None and o._adopting is None and o._deferred is None
                    and o._ready()):
                out.append(f)
        return out

    # ---- status -------------------------------------------------------------------------------------------------------
    def status(self) -> dict:
        st = self.a.status()
        st["multi"] = multi = self.multi()
        if not multi:
            return st
        rows = []
        busy: set[str] = set()
        for f in self.fields.active():
            o = self.by_field[f]
            s = o.status()
            rows.append({"field": f, "phase": s["phase"] if s["phase"] in ("offered", "waiting", "linked", "refused") else
                         "idle", "offer": s["offer"], "refused": s["refused"], "linked": s["linked"]})
            busy |= self._uuids(o)
        free = self._free()
        dec = self._multi_dec
        cands = []
        if dec is not None and free:
            cands = [c for c in dec["candidates"] if _u(c["uuid"]) not in busy][:MAX_CANDIDATES]
        st.update({"fields": rows, "free": free, "candidates": cands, "offer": None, "refused": None, "linked": None,
                   "decision": (PROPOSE if len(cands) == 1 else CHOOSE) if cands else None,
                   "phase": ("propose" if len(cands) == 1 else "choose") if cands else
                   ("off" if st["phase"] == "off" else "idle")})
        st["venue"] = str((cands[0].get("venue") if cands else "") or next(
            (r["offer"].get("venue") for r in rows if r["offer"] and r["offer"].get("venue")), ""))
        return st

    @staticmethod
    def _uuids(o: HoOffers) -> set[str]:
        """The games a field holds: its open offer's and its offer link's."""
        out = set()
        if o._offer is not None:
            out.add(_u(o._offer["uuid"]))
        if o._offer_link is not None:
            out.add(_u(o._offer_link["uuid"]))
        return out

    def _changed(self) -> None:
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:    # noqa: BLE001
                log.warning("ho offer: state push failed")

    # ---- triggers and taps --------------------------------------------------------------------------------------------
    def check(self, trigger: str, reference_ms: int | None = None, *, manual: bool = False) -> dict:
        if not self.multi():
            self.a.check(trigger, reference_ms, manual=manual)
            return self.status()
        self._multi_discover(manual=manual or trigger == "search", ref_ms=reference_ms)
        self._changed()
        return self.status()

    def connect(self) -> dict:
        """"Mit Hockey Online verbinden" (Modus menu, #322 AC3): the schedule is read again and the clear game offered
        (one field), or the games listed (more fields). Touches neither the clock nor the board."""
        age = self._forced_age()
        if not self.multi():
            self.a.check("connect", force_read=age is not None)
            return self.status()
        self._multi_discover(manual=True, max_age=age)
        self._changed()
        return self.status()

    def _field(self, field: str | None) -> HoOffers:
        if field is None:
            return self.a
        if field not in self.fields.active():
            raise OfferError("field_off")
        return self.by_field[field]

    def pick(self, uuid: str, field: str | None = None) -> dict:
        if not self.multi():
            if field not in (None, self.a.field):
                raise OfferError("field_off")
            self.a.pick(uuid)
            return self.status()
        if field is None:
            raise OfferError("field_needed")
        target = self._field(field)
        dec = self._multi_dec
        cand = next((c for c in (dec["objects"] if dec else []) if _u(c.game.get("uuid")) == _u(uuid)), None)
        if cand is None:
            raise OfferError("not_candidate")
        for f, o in self.by_field.items():               # a game linked on another field is that field's (9.11.7)
            link = o._offer_link
            if f != field and link is not None and _u(link["uuid"]) == _u(uuid):
                raise OfferError("other_field")
        for f, o in self.by_field.items():               # the operator moves the game: its offer on another field goes
            if f != field and o._offer is not None and _u(o._offer["uuid"]) == _u(uuid):
                taken = o._take_offer(None, only=o._offer["id"])      # not closed: the game is offered on ``field``
                if taken is not None:
                    o._delete_async(taken["id"])
        with target._mu:
            target._decision = {"kind": PROPOSE, "candidates": [cand], "trigger": "pick", "at": self.mono()}
            target._refused = None
        try:
            target.pick(uuid)
        finally:
            with target._mu:
                if target._offer is None:
                    target._decision = None
        return self.status()

    def dismiss(self, field: str | None = None) -> dict:
        """"Abbrechen": with a field, that field's offer or refusal only; without, the dialog's list (more fields) or
        field A's offer, list or refusal (one field)."""
        if not self.multi() or field is not None:
            self._field(field).dismiss()
            return self.status()
        dec, self._multi_dec = self._multi_dec, None
        if dec is not None:
            with self._shared.mu:
                for c in dec["objects"][:MAX_CANDIDATES]:
                    self.a._close(c.game.get("uuid"), "dismissed")
            self.a._save()
        self._changed()
        return self.status()

    def again(self, field: str | None = None) -> dict:
        self._field(field).again()
        return self.status()

    def another(self) -> dict:
        if not self.multi():
            self.a.another()
            return self.status()
        return self.check("search", manual=True)

    # ---- discovery ----------------------------------------------------------------------------------------------------
    def discover(self) -> None:
        """One tick (AC6). One field: field A's ``discover``. More fields: the shared list for the dialog."""
        try:
            free = bool(self._free())
            age = schedule_age(self._last_rows, int(self.wall() * 1000), free=free)
            if not self.multi():
                changed = self.a.discover(max_age=age)
            else:
                changed = False
                for f in self.fields.active():           # an offer that ran out is posted again while its field is free
                    changed = self.by_field[f].retry_expired(age) or changed
                free = bool(self._free())
                changed = (self._multi_discover(manual=False, max_age=age) if free else self._clear_tick_list()) or changed
        except Exception as e:   # noqa: BLE001 - the tick never stops
            log.warning("ho offer: discovery failed (%s)", type(e).__name__)
            return
        if changed:
            self._changed()

    def _clear_tick_list(self) -> bool:
        dec = self._multi_dec
        if dec is not None and not dec["manual"]:
            self._multi_dec = None
            return True
        return False

    def _multi_discover(self, *, manual: bool, max_age: float | None = None, ref_ms: int | None = None) -> bool:
        """The games at the venue for the free fields; the tick lists no closed game and keeps a list the operator asked
        for ``MANUAL_HOLD_S``. Never offers by itself (no per-field venue string, D156 owner decision 2)."""
        from .offer import MANUAL_HOLD_S
        dec = self._multi_dec
        if not manual and dec is not None and dec["manual"] and self.mono() - dec["at"] < MANUAL_HOLD_S:
            return False
        a = self.a
        if not (self.device.enrolled and a._allowed_now()) or self.mono() < self._shared.off_until:
            self._multi_dec = None
            return dec is not None
        now_ms = int(self.wall() * 1000)
        ref = ref_ms if isinstance(ref_ms, int) and abs(ref_ms - now_ms) <= 24 * 3600 * 1000 else now_ms
        res = a._match(ref, max_age)
        with self._shared.mu:
            closed = set(self._shared.closed)
        objs = [c for c in res.candidates if manual or _u(c.game.get("uuid")) not in closed]
        new = {"candidates": [a._cand(c) for c in objs], "objects": objs, "manual": manual, "at": self.mono()} \
            if objs else None
        before = [c["uuid"] for c in dec["candidates"]] if dec else None
        self._multi_dec = new
        return before != ([c["uuid"] for c in new["candidates"]] if new else None)

    # ---- the game and the field count ---------------------------------------------------------------------------------
    def on_new_game(self) -> None:
        """A new game on the Pi: one field as before (field A); more fields: every open offer goes, no link ends."""
        multi = self.multi()
        self._multi_dec = None
        for f, o in self.by_field.items():
            if multi:
                o.on_new_game(keep_links=True)
            elif f == self.a.field:
                o.on_new_game()

    def on_count(self) -> None:
        """After a count change or a restore: a field that is not set up withdraws its offer."""
        active = set(self.fields.active())
        for f, o in self.by_field.items():
            if f not in active and (o._offer is not None or o._expired is not None):
                o.on_field_gone()
        self._multi_dec = None
        self._changed()

    on_restore = on_count

    def link_or_offer_active(self) -> bool:
        return any(o.link_or_offer_active() for o in self.by_field.values())

    # ---- lifecycle ----------------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self.tick_s and self.tick_s > 0 and (self._thread is None or not self._thread.is_alive()):
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="ho-offer-discover", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self.tick_s):
            self.discover()

    def close(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout)
        for o in self.by_field.values():
            o.close(timeout)
