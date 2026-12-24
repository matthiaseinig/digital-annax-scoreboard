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
  is not free; one whose link is parked is (``HoRelay.parked``, #399: one tap replaces it, nothing does by itself).
  "Neues Spiel" withdraws the open offers and ends no link (links follow their scoresheets, 9.11.7). A host without D156 answers 400 ``schema``: no field offers for ten minutes, the code path stays (``field_unsupported``).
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

* **Calls** (#382, hockey-online 9.12; stadionuhr/horelay/offer_calls.py): a scorekeeper who opens a game of this venue in
  HockeyOnline "calls" it for this device; the tick polls ``GET /api/tk/v1/devices/self/calls`` (``pollS``, no poll while
  a link or an open offer holds every field). Exactly one call, one field set up, the field free and the board fresh (the
  pregame or no period played): the offer is posted at once (via ``call``, "Angeboten: A gegen B, 10:30"). Otherwise the
  calls wait in the status (``calls``) for one tap, never by themselves; with more fields one pick per field. A closed
  game is not offered again by itself. Independent of the venue schedule and of the board's teams.
* **In doubt, one tap** (#402): the one call also waits when the read side is on another game that is neither final nor of
  a past day (``read_other``), when it names another field than this clock's one, while a "Spiel suchen" list is open, when
  its age cannot be judged (no time sync), and when it was or may have been played on this clock (below). A call seen more
  than ten minutes ago is ignored. A refused call does not hold back the board's own game.
* **Played games** (#402 AC4): a code names no game. While a code link is on, the game the clock is on (``link_game``: what
  the tk.v3 host names, else the read side's game) is closed as ``played``. When nothing names it, the closest guess
  is closed (the open offer's game, else the one the clock would have offered by itself), ``UNNAMED`` notes the link, and
  the calls of the first answer after the link are closed as ``played`` as well: the scorekeeper had them open by then.
  All of these are still offered by one tap.

The status (``state.ho_offer``, ``GET /api/ho/offer``) is field A's of before plus ``multi``; with more fields also
``fields`` (one row per field that is set up: ``{field, phase, offer, refused, linked}``), ``candidates`` (the shared list)
and ``free`` (the fields a tap may connect). ``calls`` (always, usually empty): the games HockeyOnline waits for, each
``{uuid, home, guest, time, league, venue, field, seen_at}`` (``field``: the field the call names, else null).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from ..ho.match import AUTO, CHOOSE, LIVE_BACK_MS, PROPOSE, WINDOW_MS, Candidate, match_game, venue_pick
from ..ho.venue import CACHE_S
from .offer import (MANUAL_HOLD_S, MAX_CANDIDATES, PLAYED, UNNAMED, UNNAMED_NEW, UNNAMED_SEEN, HoOffers, OfferShared, _u,
                    _words)
from .offer_calls import HoCalls, start_ms
from .offer_client import OfferError

log = logging.getLogger(__name__)

DISCOVER_S = 10.0          # the tick: a game at the venue is offered or shown within 10 s (#322 AC6)
FAST_AGE_S = 60.0          # the schedule's age while a game is expected and a field is free
CONNECT_READ_S = 30.0      # "Mit Hockey Online verbinden" forces a schedule read at most this often
NOTE_SAVE_S = 300.0        # the time of a code link whose game nobody named goes to the card at most this often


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
                 call_words: Callable[[str], dict | None] | None = None,
                 read_other: Callable[[str], bool] = lambda _uuid: False,
                 link_game: Callable[[], str | None] = lambda: None,
                 wall: Callable[[], float] = time.time, mono: Callable[[], float] = time.monotonic):
        """``fields``: the HoFields. ``allowed``: no test or practice game, no Eisdisco (per field: and the field is set up).
        ``tick_s``: the discovery tick (0: none, the caller ticks). ``call_words(uuid)``: the team names of a game by uuid
        (the HockeyOnline read client), for the calls' status text. ``read_other(uuid)``: the read side is on another game
        than ``uuid`` and that game is not stale. ``link_game()``: the uuid of the game field A's link is for, as far as
        anything on this clock names it (the tk.v3 host, the read side), else None."""
        self.device, self.fields = device, fields
        self._games, self._on_change = games, on_change
        self._teams, self._synced, self._clubs = teams, synced, clubs
        self._read_other, self._link_game = read_other, link_game
        self._code: dict[str, dict] = {}          # field -> what is noted of its code link (``_note_code_link``)
        self._shown_calls: list[str] = []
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
            fields.relay(f).on_pair.append(lambda f=f: self._on_code_link(f))    # a code on a field withdraws its offer
        self.a = self.by_field[fields.names[0]]
        self.client = self.a.client
        self.calls = HoCalls(self.client, call_words, mono=mono)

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
        """The fields a tap may connect now: set up, enrolled, no link (or a parked one, #399), no open offer, nothing
        ending."""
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
        st["calls"] = [{**_words(c.game), "field": f, "seen_at": row["seen_at"]} for f, row, c in self._visible_calls()]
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
            with self.a._mu:
                dec = self.a._decision
                listed = any(_u(c.game.get("uuid")) == _u(uuid) for c in (dec["candidates"] if dec else []))
            call = None if listed else next((c for _f, r, c in self._visible_calls() if r["uuid"] == _u(uuid)), None)
            if call is None:
                self.a.pick(uuid)
                return self.status()
            with self.a._mu:                                    # a call is picked like a listed game (#382)
                prev, self.a._decision = self.a._decision, {"kind": PROPOSE, "candidates": [call], "trigger": "pick",
                                                            "at": self.mono()}
            try:
                self.a.pick(uuid)
            finally:
                with self.a._mu:
                    if self.a._offer is None:
                        self.a._decision = prev
            return self.status()
        if field is None:
            raise OfferError("field_needed")
        target = self._field(field)
        dec = self._multi_dec
        cand = next((c for c in (dec["objects"] if dec else []) if _u(c.game.get("uuid")) == _u(uuid)), None)
        if cand is None:
            cand = next((c for _f, r, c in self._visible_calls() if r["uuid"] == _u(uuid)), None)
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
            if not self.multi():
                self._close_calls()
            return self.status()
        self._close_calls()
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

    # ---- the game of a code link (#402 AC4) ---------------------------------------------------------------------------
    def _on_code_link(self, f: str) -> None:
        o = self.by_field[f]
        offer = o._offer
        self.calls.clear()                  # an answer from before the link is no news after it
        try:
            self._note_code_link(f, guess=_u(offer["uuid"]) if offer is not None else self._own_game())
        except Exception as e:   # noqa: BLE001 - a note never breaks a pairing
            log.warning("ho offer: code link not noted (%s)", type(e).__name__)
        o.on_code_link()

    def _own_game(self) -> str | None:
        """The game this clock would offer by itself now, from the schedule rows it holds (no network)."""
        if self.multi() or not self._last_rows:
            return None
        home, guest = self._teams()
        res = match_game(self._last_rows, home, guest, int(self.wall() * 1000), synced=self.a._synced_now(),
                         clubs=self._clubs())
        cand = res.candidate if res.kind == AUTO else venue_pick(res.candidates, self.a._venues(), fresh=self.a._fresh())
        return _u(cand.game.get("uuid")) if cand is not None else None

    def _note_code_link(self, f: str, guess: str | None = None) -> None:
        """Notes the game of field ``f``'s code link as played (at the pairing, then on every tick while it is on). Not for
        a link of an offer (its game is closed as accepted) nor one that is ending, nor once its scoresheet is final (a
        parked link, #399: the board and the read side may be on the next game by then). A kept link that the next
        scoresheet took over is noted anew. A game that is closed already keeps its reason. Once the game is named, the
        guess and the ``UNNAMED`` note go. A clock that is not enrolled offers nothing and notes nothing (#413 AC2)."""
        if not self.device.enrolled:
            return
        o, relay = self.by_field[f], self.fields.relay(f)
        rec = relay.link()
        if rec is None or rec.get("ending") or relay.sheet_final:
            return
        lid, sheet = rec["link_id"], (rec["link_id"], relay.outbox.get("game"))
        own = o._offer_link
        if lid in (o._adopting, o._ending) or (own is not None and own["link_id"] == lid):
            return
        game = _u(self._link_game()) if f == self.a.field and not self.multi() else ""
        a, closed, save = self.a, self._shared.closed, False
        with self._shared.mu:
            note = self._code.get(f)
            if note is None or note["sheet"] != sheet:
                note = self._code[f] = {"sheet": sheet, "named": False, "unnamed": False, "before": None, "guess": None,
                                        "saved": 0.0}
            if game:
                if note["unnamed"]:
                    if note["guess"] not in (None, game):
                        closed.pop(note["guess"], None)
                    if note["before"] is None:
                        closed.pop(UNNAMED, None)
                    else:
                        closed[UNNAMED] = note["before"]
                    note.update(unnamed=False, guess=None)
                    save = True
                note["named"] = True
                if game not in closed:
                    a._close(game, PLAYED)
                    save = True
            elif not note["named"]:
                if not note["unnamed"]:
                    note.update(unnamed=True, before=closed.get(UNNAMED))
                    if guess and guess not in closed:
                        note["guess"] = guess
                        a._close(guess, PLAYED)
                    save = True
                a._close(UNNAMED, UNNAMED_NEW)           # its time: the last moment the link was on
                save = save or self.mono() - note["saved"] >= NOTE_SAVE_S
            if save:
                note["saved"] = self.mono()
                a._save()

    def _note_first_calls(self) -> None:
        """The first calls answer after a code link nobody named: the games in it were open by then, one is likely its.
        Not while a (parked) link is on: nothing is offered by itself then anyway, and the link is not over."""
        if any(self.fields.relay(f).paired for f in self.fields.active()):
            return
        with self._shared.mu:
            note = self._shared.unnamed(self.wall())
            if note is None or note["why"] != UNNAMED_NEW:
                return
            for row in self.calls.fresh_rows():
                if row["uuid"] not in self._shared.closed:
                    self.a._close(row["uuid"], PLAYED)
            self._shared.closed[UNNAMED] = {**note, "why": UNNAMED_SEEN}
            self.a._save()

    # ---- discovery ----------------------------------------------------------------------------------------------------
    def discover(self) -> None:
        """One tick (AC6). One field: field A's ``discover``. More fields: the shared list for the dialog."""
        try:
            for f in self.fields.active():
                self._note_code_link(f)
        except Exception as e:   # noqa: BLE001 - the tick goes on
            log.warning("ho offer: code link not noted (%s)", type(e).__name__)
        try:
            changed_calls = self._calls_tick_safe()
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
        if changed or changed_calls:
            self._changed()

    def _calls_tick_safe(self) -> bool:
        """The calls tick never takes venue and Eisplan discovery down with it: a failure is logged and counts as no change."""
        try:
            return self._calls_tick()
        except Exception as e:   # noqa: BLE001 - the calls are a convenience, the rest of the tick goes on
            log.warning("ho offer: calls tick failed (%s)", type(e).__name__)
            return False

    # ---- calls (#382) -------------------------------------------------------------------------------------------------
    def _rows_now(self) -> list[tuple[dict, bool]]:
        """The calls that are not too old, each with "surely fresh" (False: its age cannot be judged)."""
        now, synced = self.wall() * 1000, self.a._synced_now()
        judged = ((row, self.calls.judged(row, now, synced)) for row in self.calls.fresh_rows())
        return [(row, fresh is True) for row, fresh in judged if fresh is not False]

    def _visible_calls(self) -> list[tuple[str | None, dict, Candidate]]:
        """The calls a tap may offer now: ``(field, row, candidate)``. Not too old, not closed (a played game is shown), not
        held by a field, not a final game; a field that is not free takes none. With more fields one (the newest) per
        field a call names; a call that names no field goes to any free one (``field`` None). Local only: no network."""
        rows = [row for row, _fresh in self._rows_now()]
        if not rows:
            return []
        free = self._free()
        if not free:
            return []
        with self._shared.mu:
            closed = self._shared.hidden()
        held: set[str] = set()
        for o in self.by_field.values():
            held |= self._uuids(o)
        multi = self.multi()
        seen: set[str] = set()
        out = []
        for row in sorted(rows, key=lambda r: -r["seen_at"]):
            u = row["uuid"]
            if u in closed or u in held:
                continue
            f = row["field"] if multi and row["field"] in self.fields.active() else None
            if f is not None:
                if f in seen or f not in free:
                    continue
                seen.add(f)
            cand = self.calls.candidate(row)
            if cand is not None:
                out.append((f, row, cand))
        return out

    def _close_calls(self) -> None:
        """"Abbrechen": the calls on show are closed (not offered by themselves, not shown again)."""
        vis = self._visible_calls()
        if not vis:
            return
        with self._shared.mu:
            for _f, row, _c in vis:
                self.a._close(row["uuid"], "dismissed")
        self.a._save()

    def _calls_tick(self) -> bool:
        """Poll the calls when due (only while a field is free), read the names, post the one clear call. True when the
        status changed. Runs on the discovery tick, never sleeps."""
        if not self.device.enrolled or not self._free():
            return self.calls.clear()
        before = self.calls.last_ok
        changed = self.calls.poll()
        if self.calls.last_ok != before:
            self._note_first_calls()
        changed = self.calls.prefetch() or changed
        shown = [row["uuid"] for _f, row, _c in self._visible_calls()]      # a call that got too old goes without a poll
        changed, self._shown_calls = changed or shown != self._shown_calls, shown
        return self._calls_auto() or changed

    def _calls_auto(self) -> bool:
        """Exactly one call, one field set up, the field free, the board fresh and no doubt that it is this clock's next
        game (``_call_in_doubt``): the offer goes out at once (via ``call``). Anything else waits for one tap (the status'
        ``calls``). True when it posted."""
        rows = self._rows_now()
        if (len(rows) != 1 or not rows[0][1] or self.calls.partial or self.multi()
                or self.a.relay.paired):                # (a parked link: one tap, never by itself, #399)
            return False
        vis = self._visible_calls()
        a = self.a
        if len(vis) != 1 or not a._fresh() or self._call_in_doubt(vis[0][1]) or not a._act.acquire(blocking=False):
            return False
        _f, row, cand = vis[0]
        uuid = row["uuid"]
        try:
            with a._mu:
                prev = a._decision
                if a._offer is not None or a._retry.get(uuid, 0.0) > self.mono() or self._list_open(prev):
                    return False
                gen = a._gen
                a._refused = None
                a._decision = {"kind": PROPOSE, "candidates": [cand], "trigger": "call", "at": self.mono()}
            a._post(uuid, "call", gen, background=True)
            with a._mu:
                posted = a._offer is not None
                if not posted and a._decision is not None and a._decision.get("trigger") == "call":
                    a._decision = None
            return True
        finally:
            a._act.release()

    def _list_open(self, dec: dict | None) -> bool:
        """The operator's own list ("Spiel suchen", "Mit Hockey Online verbinden") is on show: the tick leaves it alone for
        ``MANUAL_HOLD_S``, like ``HoOffers.discover``."""
        return (dec is not None and bool(dec["candidates"]) and dec.get("trigger") in ("search", "connect")
                and self.mono() - dec.get("at", 0.0) < MANUAL_HOLD_S)

    def _call_in_doubt(self, row: dict) -> bool:
        """This one call may be the wrong game: it names another field than the one set up, it was (or may have been) played
        on this clock, or the read side is on another game that is not over."""
        if row["field"] not in (None, self.a.field):
            return True
        words = self.calls.words(row["uuid"])
        with self._shared.mu:
            if row["uuid"] in self._shared.closed:
                return True
        if self._shared.maybe_played(start_ms(words), bool((words or {}).get("live")), self.wall()):
            return True
        try:
            return bool(self._read_other(row["uuid"]))
        except Exception:        # noqa: BLE001 - not known: one tap
            return True

    def _clear_tick_list(self) -> bool:
        dec = self._multi_dec
        if dec is not None and not dec["manual"]:
            self._multi_dec = None
            return True
        return False

    def _multi_discover(self, *, manual: bool, max_age: float | None = None, ref_ms: int | None = None) -> bool:
        """The games at the venue for the free fields; the tick lists no closed game and keeps a list the operator asked
        for ``MANUAL_HOLD_S``. Never offers by itself (no per-field venue string, D156 owner decision 2)."""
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
            closed = self._shared.hidden()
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
