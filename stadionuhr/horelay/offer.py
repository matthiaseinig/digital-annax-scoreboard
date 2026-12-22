"""The StadionUhr offers itself to the matched hockey-online game (issue #196, tk-relay-protocol section 9, D151).

Flow: a trigger (``check``: Eisplan adopt or a Start tap in the Eisplan column, a mode tile switching to a game mode, the
pregame page opening) matches the game on the board to today's games at the venue (``ho/match.py``). Decision kinds:

* ``auto``: one strong match: ``POST /offers`` at once ("Angeboten: A gegen B, 19:30"), the read side is linked by that
  uuid (the ``POST /api/ho/game`` of the panel);
* ``propose`` / ``choose``: the candidates wait in the status for one tap (``pick``), never offered by themselves;
* ``none`` / ``unsynced``: nothing new; the code path (stadionuhr/horelay/service.py ``pair``) stays.

While an offer is open it is polled every ``POLL_S`` (10 s, protocol 9.7; at most the server's TTL). When the scorekeeper
accepts, the collect answer (once) is handed to ``HoRelay.adopt_link``, the tail of ``pair(code)``. Declined, taken and
accepted uuids, and one whose link was lost (409 ``offer-gone``), are never offered again by themselves (``closed``); a pick
by the operator may choose them again. A lost collect answer, a 409 ``offer-gone`` or an offer that ran out ends quietly: no
error, the code path stays available.

A new game never inherits an offer or a link an offer made (code-made links are never touched):

* a reset or a new journal (``on_new_game``, under the board lock, never waits for the network): the open offer is
  withdrawn, the offer link ends by the relay's unpair on its own thread. Only until its scoresheet is final: from
  then on the link follows its scoresheets like one made by a code (#399, ``HoRelay.outlived_its_game``) and only this
  module's mark goes;
* every trigger reaches the Pi (the panel never filters by phase); an Eisplan adopt, a Start tap or a mode tile whose game is
  not the offered or linked one (``_other_game``: the board's teams changed, or for an auto offer the match names another
  uuid) withdraws the open offer first or ends the offer link, then the new game is matched;
* a collect races a new game: the generation is checked again under the board lock (``adopt_link(still=...)``); a link that
  came for a game that is over is written as ending, so the relay ends it for the host too (never a token dropped unseen);
* while the end of an offer link waits for the relay (offline), the next trigger waits and runs once the end went through;
* a code pairing withdraws the open offer (``on_code_link``); a link collected but not taken (already paired, the card)
  is ended at the relay (``HoRelay.end_stray``), never dropped;
* when this module's offer or link ends for another game, the read link it made for that game goes too (``unlink_read``;
  one the operator made stays).

The offer link and the closed uuids survive a restart in the config section ``ho_offer`` (``SECTION``; never inside the
``ho_relay`` record): at most ``MAX_CLOSED`` uuids, none older than ``KEEP_S`` (2 days); the link only while the relay holds
that link. It is a backup secret like ``ho_relay`` (backup.SECRET_TOP), so a restore moves both together. Only a synchronised
clock forgets a uuid by its age (#402 AC6): one closed before the time sync is stored with ``at`` 0 (time unknown) and one
with a time in the future is kept, and both count their two days from the first look with a synchronised clock.

A game that was played on this clock over a code link is closed as ``played`` (#402 AC4, offer_fields.py): never offered by
itself again, but still listed for one tap. ``UNNAMED`` stands for a code link whose game nobody named: until
``UNNAMED_S`` after it, a game that is live or had started by then may be that game and waits for one tap too.

Only an enrolled device offers, never in a test or practice game (``allowed``), never while a link holds the field
(``HoRelay.occupied``), and not for ten minutes after hockey-online said ``offers-off``. Over a parked link (#399: the
scoresheet is final and gone, maybe kept for the next one) nothing is offered by itself: the games are listed, the
operator's tap offers one, and the scorekeeper's accept replaces the parked link. An offer still open when the next
scoresheet takes the parked link over is withdrawn. Roles are the API's (stadionuhr/horelay/offer_api.py).

Logs carry a code and never a token, an offer id, a link id or a game uuid. The status carries the uuids of the candidates
(public schedule data, the panel picks by uuid), never the device token.

#322 (hockey-online D156, protocol 9.11; the fields are coordinated by stadionuhr/horelay/offer_fields.py):

* one ``HoOffers`` per field (``field``); field A holds the ``ho_offer`` record, the closed games and the "offers off"
  timers are device-wide (``OfferShared``). With more than one field set up (``send_field``) every post names its field;
  a host without D156 answers 400 ``schema`` and the fields offer nothing for ``OFF_S`` (``field_unsupported``);
* ``discover`` is the 10 s tick: no trigger, no network but the schedule's cache. It offers a clear game by itself (the
  board's teams, or the venue's one game: ``venue_pick``, owner 2026-12-12), else lists the games for the panel's dialog.
  A closed game is never listed or offered by the tick; a refused post waits ``RETRY_S`` (a lost connection
  ``NET_RETRY_S``) before the tick posts that game again; an offer that ran out is posted again while the field is free;
* "Abbrechen" on a list closes its games (``dismissed``), "Erneut anbieten" (``again``) posts a declined game as a pick,
  "Mit Hockey Online verbinden" (trigger ``connect``) reads the schedule again and offers the clear game, a closed one too.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from ..ho.client import HoError
from ..ho.match import AUTO, CHOOSE, NONE, PROPOSE, UNSYNCED, LocalTeam, match_game, venue_pick
from .offer_client import OfferClient, OfferError
from .service import RelayError

log = logging.getLogger(__name__)

SECTION = "ho_offer"   # config.json: {"closed": {uuid: {why, at}}, "link": {link_id, uuid, words, teams, via, at}, "read": uuid}
# link.via: how the offer of the link came about (a tap of the operator, a call of the scorekeeper in HockeyOnline, else by
# itself). The one list: the record is written and read with it, and the backup takes exactly these (backup.py, #412)
LINK_VIAS = ("auto", "pick", "call")
POLL_S = 10.0                       # protocol 9.7: nothing faster
OFFER_TTL_S = 2 * 3600.0            # an open offer lives at most 2 hours
ACCEPTED_TTL_S = 10 * 60.0          # an accepted but uncollected one 10 minutes
OFF_S = 600.0                       # no offers for this long after offers-off
KEEP_S = 2 * 86400.0                # a closed uuid is remembered this long (also across a restart)
MAX_CLOSED = 32                     # and at most this many (the newest stay)
END_WAIT_S = 3.0                    # a trigger waits this long for the end of an offer link before it waits in the background
WATCH_S = 0.25                      # how often a waiting trigger looks for the end
MAX_CANDIDATES = 8
REF_SANE_MS = 24 * 3600 * 1000      # a reference time further from now than this is ignored
TRIGGERS = frozenset({"eisplan", "mode", "pregame", "search"})       # the panel's (POST /api/ho/offer/check)
RETRY_S = 300.0                     # a game hockey-online refused is not posted again by the tick before this
NET_RETRY_S = 60.0                  # nor one whose post did not get through
MANUAL_HOLD_S = 120.0               # a list the operator asked for is not replaced by the tick before this
HOLD = frozenset({"declined", "taken", "device_revoked"})   # refusals that wait for the operator (the tick leaves them)
PLAYED = "played"                   # why of a game played over a code link: one tap offers it, nothing else does
UNNAMED = "00000000-0000-0000-0000-000000000000"     # the closed entry of a code link whose game this clock does not know
UNNAMED_NEW, UNNAMED_SEEN = "code_link", "code_seen"  # its why: before and after the first calls answer without that link
UNNAMED_S = 12 * 3600.0             # and how long it counts (a game still live this long after is another one)
# refusals of hockey-online that the operator sees; the rest (offline, offers off, rate limit) ends quietly
SHOWN = frozenset({"not_at_venue", "not_in_window", "not_verifiable", "device_quota", "device_revoked", "declined",
                   "taken"})
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_LINK_ID = re.compile(r"[A-Za-z0-9_-]{22}")
_WORD_CAPS = {"home": 120, "guest": 120, "time": 16, "league": 120}


def local_team(cfg: dict, library) -> LocalTeam:
    """The matcher's view of one side of the board: the team's name and ids, the library club's aliases and abbreviation."""
    cfg = cfg if isinstance(cfg, dict) else {}
    name = " ".join(str(cfg.get("name") or "").split())
    key = library.key_for(name) if name and library is not None else None
    club = (library.get(key) if key else None) or {}
    ho_id = cfg.get("ho_team_id") or club.get("ho_team_id") or None
    guessed = bool(club.get("id_guessed")) and bool(ho_id) and str(ho_id) == str(club.get("ho_team_id") or "")
    aliases = tuple(a for a in (club.get("abbr"), *(club.get("aliases") or ())) if isinstance(a, str) and a)
    return LocalTeam(name=name, ho_team_id=str(ho_id) if ho_id else None, aliases=aliases,
                     short=str(cfg.get("short") or club.get("short") or ""), id_guessed=guessed)


def _link_via(link: dict) -> str:
    """``via`` of a link record: one of ``LINK_VIAS``; the venue's only game (``venue``) and anything unknown are ``auto``."""
    return link["via"] if link.get("via") in LINK_VIAS else "auto"


def _u(uuid: object) -> str:
    return str(uuid or "").lower()


def _words(game: dict) -> dict:
    side = lambda k: (game.get(k) or {}).get("name") or ""    # noqa: E731
    return {"uuid": game.get("uuid"), "home": side("home"), "guest": side("guest"), "time": game.get("time") or "",
            "league": game.get("league") or "", "venue": str(game.get("venue") or "")[:120]}   # venue: shown, never stored


def _shown_words(words: dict) -> dict:
    """The words of a game without its uuid, cut to the stored lengths (status ``linked``, the ``ho_offer`` record)."""
    return {k: str(words.get(k) or "")[:cap] for k, cap in _WORD_CAPS.items()}


def _expiry(iso: object, fallback: float) -> float:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return fallback


def _number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 1e12


class OfferShared:
    """What the fields' offers share (#322): one lock, the closed games (device-wide: a game declined on B is not offered
    by itself on C), the "offers off" timers, and the writer of the closed games (field A's record)."""

    def __init__(self) -> None:
        self.mu = threading.RLock()
        self.closed: dict[str, dict] = {}
        self.off_until = 0.0                  # hockey-online said offers-off: no offers at all
        self.field_off_until = 0.0            # hockey-online takes no field yet: no offers that name a field
        self.save: Callable[[], None] | None = None

    def hidden(self) -> set[str]:
        """The closed games that are not even listed by the tick (a played one is: it waits for one tap). Under ``mu``."""
        return {u for u, v in self.closed.items() if v["why"] != PLAYED}

    def unnamed(self, now: float) -> dict | None:
        """The entry of a code link whose game nobody named, while it counts. Under ``mu``."""
        m = self.closed.get(UNNAMED)
        return m if m is not None and (m["at"] <= 0 or now - m["at"] <= UNNAMED_S) else None

    def maybe_played(self, start_ms: float | None, live: bool, now: float) -> bool:
        """Can this be the game of a code link nobody named? It is live, had started by the end of that link, or its
        start is not known."""
        with self.mu:
            m = self.unnamed(now)
            return m is not None and (live or start_ms is None or start_ms <= (m["at"] if m["at"] > 0 else now) * 1000)


class HoOffers:
    def __init__(self, device, relay, *, games: Callable[..., list], teams: Callable[[], tuple[LocalTeam, LocalTeam]],
                 synced: Callable[[], bool], allowed: Callable[[], bool] = lambda: True,
                 clubs: Callable[[], dict | None] = lambda: None, link_read: Callable[..., Any] | None = None,
                 unlink_read: Callable[[str], Any] | None = None, on_change: Callable[[], None] | None = None, client: OfferClient | None = None, config=None,
                 poll_s: float = POLL_S, wall: Callable[[], float] = time.time,
                 mono: Callable[[], float] = time.monotonic, field: str = "A",
                 send_field: Callable[[], bool] = lambda: False, shared: OfferShared | None = None,
                 board_fresh: Callable[[], bool] = lambda: True, poll_every: Callable[[], float] | None = None):
        """``field``: the field this one offers for; ``send_field``: more than one field is set up (the post names the
        field, the board's teams name no game, no read side). ``shared``: the device-wide part (field A makes it).
        ``board_fresh``: the board is in the pregame or no period was played (venue rule, read side). ``poll_every``: the
        seconds between two polls of the open offer (offer_fields.py spreads the fields' polls; default ``poll_s``)."""
        self.device, self.relay = device, relay
        self.client = client or OfferClient(device)
        self._games, self._teams, self._synced, self._allowed, self._clubs = games, teams, synced, allowed, clubs
        self._link_read, self._unlink_read, self._on_change, self._config = link_read, unlink_read, on_change, config
        self.poll_s, self.wall, self.mono = poll_s, wall, mono
        self.field, self._send_field, self._board_fresh, self._poll_every = field, send_field, board_fresh, poll_every
        self._poll_after = 0.0                # a 429 on a poll: no poll before this (Retry-After)
        self._sh = shared if shared is not None else OfferShared()
        if config is not None:
            self._sh.save = self._save
        # the fields below; never held across a request (one lock for every field). The last lock of the order team library,
        # board, offers (#416, #431): nothing under it may ask for the library or the board
        self._mu = self._sh.mu
        self._act = threading.Lock()          # one action (check, pick, poll, dismiss) at a time
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._watcher: threading.Thread | None = None
        self._gen = 0                         # bumped by a new game or a withdraw: an answer of an older one is dropped
        self._offer: dict | None = None
        self._decision: dict | None = None    # {"kind", "candidates": [Candidate], "trigger"}
        self._refused: dict | None = None
        self._refused_at = 0.0
        self._refused_call = False            # the refusal is of a call nobody tapped: the tick goes on (#402 AC5)
        self._retry: dict[str, float] = {}   # uuid -> mono: the tick does not post it again before
        self._expired: dict | None = None     # {uuid, via}: an offer that ran out, posted again while the field is free
        self._last_ref: int | None = None
        self._offer_link: dict | None = None  # {link_id, uuid, words, teams, via, at}: the link this module took from an offer
        self._adopting: str | None = None     # link id handed to the relay right now (its record may not exist yet)
        self._ending: str | None = None       # link id of an offer link whose end waits for the relay
        self._deferred: tuple | None = None   # (trigger, reference_ms, manual) of a trigger that waits for that end
        self._read_uuid: str | None = None    # the uuid this module linked the read side to (kept across a restart)
        self._load()

    @property
    def _closed(self) -> dict[str, dict]:
        """uuid -> {why: declined|taken|accepted|withdrawn|gone|dismissed|played, at}: not by itself again (device-wide).
        ``at`` 0: closed before the time sync."""
        return self._sh.closed

    @property
    def _off_until(self) -> float:
        return self._sh.off_until

    @_off_until.setter
    def _off_until(self, v: float) -> None:
        self._sh.off_until = v

    def _multi(self) -> bool:
        try:
            return bool(self._send_field())
        except Exception:       # noqa: BLE001 - a failing predicate counts as one field
            return False

    # ---- the ho_offer record (survives a restart) ---------------------------------------------------------------------
    def _load(self) -> None:
        if self._config is None:
            return
        rec = self._config.get(SECTION)
        if not isinstance(rec, dict):
            return
        closed = rec.get("closed")
        for uuid, v in (closed.items() if isinstance(closed, dict) else ()):
            if (isinstance(uuid, str) and _UUID.fullmatch(uuid) and isinstance(v, dict) and isinstance(v.get("why"), str)
                    and _number(v.get("at"))):                 # its age: _prune_closed, with a synchronised clock only
                self._closed[uuid] = {"why": v["why"][:16], "at": max(0.0, float(v["at"]))}
        self._prune_closed()
        read = rec.get("read")
        if isinstance(read, str) and _UUID.fullmatch(read):
            self._read_uuid = read
        link, cur = rec.get("link"), self.relay.link()
        if (isinstance(link, dict) and isinstance(link.get("link_id"), str) and _LINK_ID.fullmatch(link["link_id"])
                and isinstance(link.get("uuid"), str) and _UUID.fullmatch(link["uuid"])
                and cur is not None and cur.get("link_id") == link["link_id"]):
            if cur.get("ending"):
                self._ending = link["link_id"]
            else:
                teams = link.get("teams")
                self._offer_link = {"link_id": link["link_id"], "uuid": link["uuid"],
                                    "words": _shown_words(link.get("words") if isinstance(link.get("words"), dict) else {}),
                                    "teams": [str(t)[:200] for t in teams][:2] if isinstance(teams, list) else None,
                                    "via": _link_via(link),
                                    "at": float(link["at"]) if _number(link.get("at")) else self.wall()}

    def _synced_now(self) -> bool:
        """The wall clock is synchronised (a failing predicate counts as not)."""
        try:
            return bool(self._synced())
        except Exception:       # noqa: BLE001
            return False

    def _prune_closed(self) -> None:
        """Called with ``_mu`` held (or alone): drops uuids older than KEEP_S, keeps the newest MAX_CLOSED. Without a
        synchronised clock no age means anything and none is dropped by it; with one, an entry of unknown time (``at`` 0)
        or from the future (closed while the clock was wrong) starts its two days now."""
        items = list(self._closed.items())
        if self._synced_now():
            now = self.wall()
            items = [(u, v if 0 < v["at"] <= now + 60 else {**v, "at": now}) for u, v in items]
            items = [(u, v) for u, v in items if v["at"] >= now - KEEP_S]
        items.sort(key=lambda x: x[1]["at"] or float("inf"))
        self._closed.clear()                  # in place: every field holds the same dict
        self._closed.update(items[-MAX_CLOSED:])

    def _close(self, uuid: object, why: str) -> None:
        """Called with ``_mu`` held."""
        self._closed[_u(uuid)] = {"why": why, "at": self.wall() if self._synced_now() else 0.0}
        self._prune_closed()

    def _save(self) -> None:
        """Writes the closed uuids and the offer link (config.set: the file or nothing). Under ``_mu``, so the last write
        holds the latest state. Disk only, never the network."""
        if self._config is None:             # fields B and C keep nothing; their closed games are field A's record
            if self._sh.save is not None:
                self._sh.save()
            return
        with self._mu:
            self._prune_closed()
            rec: dict = {"closed": {u: dict(v) for u, v in self._closed.items()}}
            if self._read_uuid is not None:
                rec["read"] = self._read_uuid
            link = self._offer_link
            if link is not None and link.get("link_id"):
                rec["link"] = {"link_id": link["link_id"], "uuid": link["uuid"], "words": _shown_words(link["words"]),
                               "teams": [str(t)[:200] for t in (link.get("teams") or [])][:2],
                               "via": _link_via(link), "at": link["at"]}
            try:
                self._config.set(SECTION, rec)
            except OSError as e:     # the card refuses the write: this process still acts on what it holds
                log.error("ho offer record not saved (%s)", type(e).__name__)

    # ---- status (no network) ------------------------------------------------------------------------------------------
    def _live_link(self) -> dict | None:
        """The offer link while the relay holds it and it is not ending (or it is being handed over right now)."""
        with self._mu:
            link, adopting = self._offer_link, self._adopting
        if link is None:
            return None
        cur = self.relay.link()
        if cur is not None and cur.get("link_id") == link["link_id"] and not cur.get("ending"):
            return link
        return link if adopting == link["link_id"] and cur is None else None

    def status(self) -> dict:
        enrolled = self.device.enrolled
        live = self._live_link()
        with self._mu:
            offer, dec, ref = self._offer, self._decision, self._refused
            linked = _shown_words(live["words"]) if live is not None and self.relay.occupied else None
            if not enrolled:
                phase = "off"
            elif offer is not None:
                phase = "waiting" if offer["accepted"] else "offered"
            elif linked is not None:
                phase = "linked"
            elif ref is not None:
                phase = "refused"
            elif dec and dec["candidates"]:
                phase = PROPOSE if len(dec["candidates"]) == 1 else CHOOSE
            else:
                phase = "idle"
            if phase == "idle" and self.mono() < self._off_until:
                phase = "off"
            out = {"enrolled": enrolled, "phase": phase, "decision": dec["kind"] if dec else None,
                   "offer": None, "candidates": [], "refused": None, "linked": linked,
                   "field": self.field if self._multi() else None, "venue": ""}
            if offer is not None:
                out["offer"] = {**offer["words"], "via": offer["via"], "accepted": offer["accepted"],
                                "expires_at": offer["expires_iso"]}
            if dec and phase in (PROPOSE, CHOOSE):
                out["candidates"] = [self._cand(c) for c in dec["candidates"][:MAX_CANDIDATES]]
            if ref is not None and phase == "refused":
                out["refused"] = ref
            # the dialog's "im <Stadion>": the venue of the game it is about (the schedule's text)
            first = (out["offer"] or (out["candidates"][0] if out["candidates"] else None) or out["refused"] or {})
            out["venue"] = str(first.get("venue") or "")
            return out

    def _cand(self, c) -> dict:
        g = c.game
        return {**_words(g), "venue": g.get("venue") or "", "strong": c.strong, "swapped": c.swapped,
                "in_window": c.in_window, "live": g.get("state") == "live", "closed": _u(g.get("uuid")) in self._closed}

    def _changed(self) -> None:
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:    # noqa: BLE001 - a push of the state never breaks an offer
                log.warning("ho offer: state push failed")

    # ---- triggers -----------------------------------------------------------------------------------------------------
    def check(self, trigger: str, reference_ms: int | None = None, *, manual: bool = False,
              force_read: bool = True) -> dict:
        """Matches the game on the board and, on one strong match, offers it. ``reference_ms``: the Eisplan faceoff or
        start (epoch ms); else now. ``manual``: "Spiel suchen" and "Anderes Spiel": the candidates are listed, nothing is
        offered by itself. Every trigger comes here (the panel never filters): another game than the offered or linked
        one withdraws that offer or ends that link first; while an offer link's end waits for the relay, the trigger
        waits for it (at most END_WAIT_S here, then in the background) and runs once the end went through."""
        if trigger not in TRIGGERS and trigger != "connect":
            raise OfferError("bad_trigger")
        now_ms = int(self.wall() * 1000)
        ref = reference_ms if isinstance(reference_ms, int) and abs(reference_ms - now_ms) <= REF_SANE_MS else now_ms
        self._prune_link()
        if trigger not in ("search", "connect") and not self._multi():   # with more fields the board names no game
            self._other_game(trigger, ref)
        if not self._end_gone(END_WAIT_S):
            log.info("ho offer: the last offer link is still ending, the trigger waits")
            with self._mu:
                self._deferred = (trigger, reference_ms, manual)
                self._watch()
            self._changed()
            return self.status()
        with self._act:
            if not self._ready():
                return self.status()
            with self._mu:
                if self._offer is not None:      # the same game (_other_game kept it): nothing new
                    return self.status()
                gen = self._gen
                self._refused = None
            self._decide(trigger, ref, gen, manual=manual, max_age=0.0 if trigger == "connect" and force_read else None)
        self._changed()
        return self.status()

    def _decide(self, trigger: str, ref: int, gen: int, *, manual: bool, max_age: float | None = None) -> None:
        """Called with ``_act`` held: match, keep the decision for the panel, offer the clear game. Clear: one strong
        match of the board's teams (``auto``), else with one field the venue's one game (``venue``). A closed game is
        neither offered by itself (``connect``, the operator's tap, offers it as a pick) nor listed but for "Spiel
        suchen" and ``connect``; the tick does not post a game again before its retry time. A game played over a code link,
        and one that may be (``OfferShared.maybe_played``), is listed and waits for one tap."""
        res = self._match(ref, max_age)
        now = self.mono()
        with self._mu:
            if gen != self._gen:
                return
            self._last_ref = ref
            closed, hidden = set(self._closed), self._sh.hidden()
            cands = list(res.candidates)
            if trigger not in ("search", "connect"):    # a closed game is listed only when the operator asks
                cands = [c for c in cands if _u(c.game.get("uuid")) not in hidden]
            self._decision = {"kind": res.kind, "candidates": cands, "trigger": trigger, "at": now} if cands or \
                trigger != "tick" else None
        if manual or self._multi():                     # with more fields the board's teams name no field's game
            return
        cand, via = (res.candidate, "auto") if res.kind == AUTO else (None, None)
        if cand is None:
            cand, via = venue_pick(res.candidates, self._venues(), closed, fresh=self._fresh()), "venue"
        if cand is None:
            return
        uuid = cand.game.get("uuid")
        if _u(uuid) in closed:                          # declined, taken, accepted, lost or taken back: never by itself,
            with self._mu:                              # nor by "Mit Hockey Online verbinden" (a tap in the list may)
                if trigger not in ("tick", "connect") and res.kind == AUTO and _u(uuid) in hidden:
                    self._decision = None
            return
        if trigger != "connect" and self._sh.maybe_played(cand.game.get("start_utc"), cand.game.get("state") == "live",
                                                          self.wall()):
            return                                      # it stays in the list: one tap
        if trigger == "tick" and self._retry.get(_u(uuid), 0.0) > now:
            return
        if trigger != "connect" and self.relay.paired:  # a parked link: replaced by the operator's tap only (#399)
            return
        if trigger == "connect":
            via = "pick"                                # the operator asked for it
        self._post(uuid, via, gen, background=trigger == "tick")

    def _fresh(self) -> bool:
        """The board is in the pregame or no period was played (a failing predicate counts as a game under way)."""
        try:
            return bool(self._board_fresh())
        except Exception:        # noqa: BLE001
            return False

    def _venues(self) -> list[str]:
        """The venue strings the device was enrolled with (hockey-online checks the game's venue against them)."""
        try:
            v = self.device.status().get("venue")
        except Exception:        # noqa: BLE001 - a device without them has no venue game
            return []
        return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []

    def discover(self, max_age: float | None = None) -> bool:
        """The 10 s tick (#322 AC6): no trigger, the schedule's cache only (``max_age``: offer_fields.schedule_age). Runs
        only while this field is free: enrolled, allowed, no link, no open offer, no link ending, no trigger waiting. A
        refusal that waits for the operator stays; another is shown ``RETRY_S`` and then cleared. The refusal of a call
        nobody tapped is shown like these, but the board's own clear game is still offered (#402 AC5). A list the operator
        asked for stays ``MANUAL_HOLD_S``. True when the status changed (the caller pushes the state)."""
        self._prune_link()
        with self._mu:
            busy = (self._offer is not None or self._ending is not None or self._deferred is not None
                    or self._adopting is not None)
        if busy:
            return False
        before = self.status()
        if not self._ready():                   # not free: a list of before (no list the operator asked for) goes
            with self._mu:
                if self._decision is not None and self._decision.get("trigger") not in ("search", "connect"):
                    self._decision = None
            return self.status() != before
        now = self.mono()
        with self._mu:
            ref = self._refused
            held = ref is not None and (ref.get("code") in HOLD or now - self._refused_at < RETRY_S)
            if held and (not self._refused_call or ref.get("code") == "device_revoked"):
                return False
            if not held:
                self._refused = None
            dec = self._decision
            if dec is not None and dec.get("trigger") in ("search", "connect") and now - dec.get("at", 0.0) < MANUAL_HOLD_S:
                return False
        if not self._act.acquire(blocking=False):          # a trigger or a tap is at work: it decides
            return False
        try:
            with self._mu:
                if self._offer is not None:
                    return False
                gen = self._gen
                again, self._expired = self._expired, None
            if again is not None and self._repost(again, gen, max_age):
                pass
            else:
                self._decide("tick", int(self.wall() * 1000), gen, manual=False, max_age=max_age)
                with self._mu:
                    if held and self._refused is ref and self._offer is None:
                        self._decision = None           # the card is about the call: "Abbrechen" closes no game under it
        finally:
            self._act.release()
        after = self.status()
        return after != before

    def retry_expired(self, max_age: float | None = None) -> bool:
        """With more fields the tick does not run ``discover`` (the coordinator lists the games): this posts an offer that
        ran out again while the field is free (protocol 9.11.6). True when it posted."""
        with self._mu:
            if self._expired is None or self._offer is not None:
                return False
        if not self._ready() or not self._act.acquire(blocking=False):
            return False
        try:
            with self._mu:
                if self._offer is not None or self._expired is None:
                    return False
                gen, again, self._expired = self._gen, self._expired, None
            return self._repost(again, gen, max_age)
        finally:
            self._act.release()

    def _repost(self, expired: dict, gen: int, max_age: float | None) -> bool:
        """An offer that ran out while its game is still a candidate and not closed is posted again (protocol 9.11.6)."""
        res = self._match(int(self.wall() * 1000), max_age)
        cand = next((c for c in res.candidates if _u(c.game.get("uuid")) == expired["uuid"]), None)
        with self._mu:
            if cand is None or expired["uuid"] in self._closed or self.relay.paired:     # (a parked link: never by itself)
                return False
            self._decision = {"kind": PROPOSE, "candidates": [cand], "trigger": "tick", "at": self.mono()}
        log.info("ho offer: the offer ran out, it is posted again")
        self._post(cand.game["uuid"], expired["via"], gen, background=True)
        return True

    def again(self) -> dict:
        """"Erneut anbieten": the game the scorekeeper declined is posted again as a pick (a new offer id)."""
        with self._mu:
            ref = self._refused
            uuid = _u(ref.get("uuid")) if ref else ""
        if not _UUID.fullmatch(uuid):
            raise OfferError("not_candidate")
        with self._act:
            with self._mu:
                busy, gen = self._offer is not None, self._gen
            if busy or not self._ready():
                raise OfferError("busy")
            res = self._match(int(self.wall() * 1000))
            cand = next((c for c in res.candidates if _u(c.game.get("uuid")) == uuid), None)
            if cand is None:
                raise OfferError("not_candidate")
            with self._mu:
                self._refused = None
                self._decision = {"kind": PROPOSE, "candidates": [cand], "trigger": "again", "at": self.mono()}
            self._post(cand.game["uuid"], "pick", gen)
        self._changed()
        return self.status()

    def _ready(self) -> bool:
        with self._mu:
            if not self.device.enrolled or self.relay.occupied or self.mono() < self._off_until:
                return False
            if self.mono() < self._sh.field_off_until and self._multi():
                return False
        return self._allowed_now()

    def _allowed_now(self) -> bool:
        """``allowed`` (no test or practice game, one field): a failing predicate counts as not allowed."""
        try:
            return bool(self._allowed())
        except Exception:       # noqa: BLE001
            return False

    def link_or_offer_active(self) -> bool:
        """An offer is open, a link of an offer is taken right now, or one is held. Lock-free (attribute reads, asked under
        the fields' pairing lock). The order follows the life of an offer (``_offer``, then ``_adopting``, then
        ``_offer_link``; ``_offer`` is cleared last), so no read in between misses all three."""
        return self._offer is not None or self._adopting is not None or self._offer_link is not None

    def _match(self, ref_ms: int, max_age: float | None = None):
        try:
            rows = self._games() if max_age is None else self._games(max_age=max_age)
        except HoError as e:
            log.info("ho offer: no schedule (%s)", e.code)
            rows = []
        except Exception as e:   # noqa: BLE001 - a bad schedule is no candidate, never an error for the panel
            log.warning("ho offer: schedule failed (%s)", type(e).__name__)
            rows = []
        home, guest = self._teams()
        return match_game(rows, home, guest, ref_ms, synced=bool(self._synced()), clubs=self._clubs())

    def _team_key(self) -> list[str]:
        """The board's two team names, folded: what tells one game from another when the schedule cannot. Asks for the team
        library: never with ``_mu`` held (#431)."""
        try:
            home, guest = self._teams()
        except Exception:        # noqa: BLE001
            return ["", ""]
        return [" ".join(t.name.split()).casefold()[:200] for t in (home, guest)]

    def _same_game(self, subject: dict, ref_ms: int) -> bool:
        """Is the game on the board still the offered or linked one? Unchanged teams on a game the operator picked are
        (the tap overrules the match). Else the match decides when it names one game; otherwise (none, a choice, no
        schedule, no clock sync) the board's teams decide: unchanged teams are the same game."""
        teams = subject.get("teams")
        same_teams = teams is None or self._team_key() == list(teams)
        if subject.get("via") in ("pick", "call"):     # a call is the scorekeeper's own tap in HockeyOnline (#382)
            return same_teams
        res = self._match(ref_ms)
        if res.kind == AUTO and res.candidate is not None:
            return _u(res.candidate.game.get("uuid")) == _u(subject["uuid"])
        if not same_teams and subject.get("id") and not self._multi():   # an open offer (never a link) of the venue's
            v = venue_pick(res.candidates, self._venues(), fresh=self._fresh())   # one game stays: it would be posted again
            if v is not None:                                             # at once (owner 2026-12-12, #322)
                return _u(v.game.get("uuid")) == _u(subject["uuid"])
        return same_teams

    def _other_game(self, trigger: str, ref_ms: int) -> None:
        """Another game than the offered one (any trigger) or than the linked one (an Eisplan adopt, a Start tap, a mode
        tile): the offer is withdrawn (DELETE, before anything new is offered) or the offer link ends."""
        with self._mu:
            offer = dict(self._offer) if self._offer is not None else None
        link = self._live_link() if offer is None and trigger in ("eisplan", "mode") else None
        subject = offer or link
        if subject is None or self._same_game(subject, ref_ms):
            return
        with self._mu:
            read = self._read_uuid
        if offer is not None:
            log.info("ho offer: another game on the board, the offer is withdrawn")
            taken = self._take_offer(None, only=offer["id"])
            if taken is not None:
                try:
                    self.client.delete(taken["id"])
                except OfferError as e:
                    log.info("ho offer: withdraw not sent (%s)", e.code)
        elif link is not None:
            if self.relay.outlived_its_game(link["link_id"]):
                with self._mu:
                    self._offer_link = None                  # it follows its scoresheets now (#399)
            else:
                self._end_offer_link(link["link_id"])
        self._drop_read(read)

    def pick(self, uuid: str) -> dict:
        """The operator picked a candidate of the status: offer it (a closed one too: the tap is the decision)."""
        with self._act:
            with self._mu:
                dec, gen = self._decision, self._gen
                cand = next((c for c in (dec["candidates"] if dec else []) if _u(c.game.get("uuid")) == _u(uuid)), None)
                busy = self._offer is not None
            if cand is None:
                raise OfferError("not_candidate")
            if busy or not self._ready():
                raise OfferError("busy")
            with self._mu:
                self._refused = None
            self._post(cand.game["uuid"], "pick", gen)
        self._changed()
        return self.status()

    def _post(self, uuid: str, via: str, gen: int, *, background: bool = False) -> None:
        """``background``: the 10 s tick made the decision (no operator, no trigger): the read side may take the game only
        over the board's default names (``link_read``)."""
        if not self._ready():                   # the field may have gone during the schedule fetch
            return
        teams = self._team_key()
        field = self.field if self._multi() else None      # D156: the field goes only with more than one field
        try:
            ans = self.client.post(uuid) if field is None else self.client.post(uuid, field)
        except OfferError as e:
            self._failed(e, uuid, call=via == "call")
            return
        now = self.wall()
        stale = False
        with self._mu:
            if gen != self._gen:
                stale = True
            else:
                cand = self._decision and next((c for c in self._decision["candidates"] if _u(c.game.get("uuid")) == _u(uuid)), None)
                exp = _expiry(ans["expiresAt"], now + OFFER_TTL_S)
                self._offer = {"id": ans["offerId"], "uuid": uuid, "via": via, "accepted": False, "since": self.mono(),
                               "expires": min(exp, now + OFFER_TTL_S), "expires_iso": ans["expiresAt"],
                               "words": _words(cand.game) if cand else {"uuid": uuid}, "accepted_at": None,
                               "teams": teams, "field": field}
                self._retry.pop(_u(uuid), None)
                self._refused = None            # the card of a call that was refused before
                if self._allowed_now():         # stored first, checked after: a field that went meanwhile withdraws it
                    self._decision = None
                    self._start_poller()
                else:                           # the field is not set up any more (or a test game began)
                    self._offer = None
                    stale = True
        if stale:                               # a new game or the field went while the post was on its way
            self._delete_async(ans["offerId"])
            return
        log.info("ho offer posted (%s%s)", via, f", field {field}" if field else "")
        if field is None:                       # with more fields the board shows no one game: no read side
            self._read_side(uuid, force=via == "pick", background=background or via in ("venue", "call"))
            if via == "call":                   # the read side may have changed the board's teams: they are this game's
                teams = self._team_key()        # reads the team library: never with ``_mu`` held (#431)
                with self._mu:
                    if self._offer is not None and self._offer["uuid"] == uuid:
                        self._offer["teams"] = teams

    def _failed(self, e: OfferError, uuid: str | None = None, *, call: bool = False) -> None:
        """``call``: the post was a call's that nobody tapped (its refusal does not hold the tick back)."""
        log.info("ho offer: %s", e.code)
        with self._mu:
            now = self.mono()
            if e.code == "offers_off":
                self._off_until = now + OFF_S
                self._decision = None
            if e.code == "field_unsupported":   # hockey-online before D156: the fields use the code path for a while
                self._sh.field_off_until = now + OFF_S
            if uuid is not None:                # the tick does not post this game again at once
                wait = RETRY_S if e.code in SHOWN or e.code == "field_unsupported" else NET_RETRY_S
                if e.retry_after:
                    wait = max(wait, min(float(e.retry_after), RETRY_S))
                self._retry[_u(uuid)] = now + wait
            if e.code in SHOWN and uuid is not None:
                cand = self._decision and next((c for c in self._decision["candidates"] if _u(c.game.get("uuid")) == _u(uuid)), None)
                self._refused = {"code": e.code, **(_words(cand.game) if cand else {"uuid": _u(uuid)})}
                self._refused_at, self._refused_call = now, call
                self._decision = None

    def _read_side(self, uuid: str, *, force: bool, background: bool = False) -> None:
        """The read side by the matched uuid (the ``POST /api/ho/game`` of the panel), best effort. A game the operator
        linked for reading stays for an auto offer, except a link whose game is final or of a past day (stale): an
        automatic offer on a fresh board replaces it; a game of a coming day stays (#402). A pick (also after "Anderes
        Spiel") and a game this module linked before are replaced. ``background`` (the tick, a venue offer, a call): the
        caller links only while the board is fresh and shows its default names or the ones the stale link put there, so a
        background offer never changes names someone typed (#322, decision 2). Nothing is applied when the board changed
        while the game was read."""
        if self._link_read is None:
            return
        try:
            if self._link_read(uuid, force=force, mine=self._read_uuid, background=background):
                with self._mu:
                    self._read_uuid = _u(uuid)
                self._save()
        except Exception as e:   # noqa: BLE001 - a game that cannot be read now never undoes the offer
            log.info("ho offer: read link not made (%s)", type(e).__name__)

    def _drop_read(self, uuid: str | None) -> None:
        """The game of this module's offer or link is over: the read link this module made for it goes too (only while
        the read side still is on that uuid; a game the operator linked by hand stays). Never under the board lock."""
        if uuid is None:
            return
        if self._unlink_read is not None:
            try:
                self._unlink_read(uuid)
            except Exception as e:   # noqa: BLE001 - the read side is best effort
                log.info("ho offer: read link not removed (%s)", type(e).__name__)
        with self._mu:
            if self._read_uuid == uuid:
                self._read_uuid = None
        self._save()

    # ---- polling and the collect ---------------------------------------------------------------------------------------
    def _start_poller(self) -> None:
        """Called with ``_mu`` held."""
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="ho-offer", daemon=True)
            self._thread.start()

    def _poll_wait(self) -> float:
        """Seconds until the next poll: ``poll_every`` (spread over the fields' open offers), at least ``poll_s``, and
        never before a Retry-After of a 429."""
        try:
            every = float(self._poll_every()) if self._poll_every is not None else self.poll_s
        except Exception:        # noqa: BLE001
            every = self.poll_s
        return max(every, self.poll_s, self._poll_after - self.mono())

    def _run(self) -> None:
        while not self._stop.wait(self._poll_wait()):
            with self._mu:
                if self._offer is None:
                    self._thread = None
                    return
            self.poll_once()
            with self._mu:
                if self._offer is None:
                    self._thread = None
                    return

    def poll_once(self) -> None:
        with self._act:
            self._poll()
        self._changed()

    def _poll(self) -> None:
        with self._mu:
            offer, gen = (dict(self._offer) if self._offer else None), self._gen
        if offer is None:
            return
        cur = self.relay.link()
        if cur is not None and not self.relay.sheet_final and (
                self.relay.sheet_live or self.relay.outlived_its_game(cur["link_id"])):
            # the next scoresheet took the parked link over (#399): the field is taken
            taken = self._take_offer(None, only=offer["id"])
            if taken is not None:
                self._delete_async(taken["id"])
            return
        limit = offer["accepted_at"] + ACCEPTED_TTL_S if offer["accepted"] else offer["expires"] + 30
        if self.wall() > limit:
            self._end(gen, quiet="expired")
            return
        try:
            ans = self.client.get(offer["id"])
        except OfferError as e:
            self._poll_failed(e, gen, offer)
            return
        self._settle(ans, gen, offer)

    def _poll_failed(self, e: OfferError, gen: int, offer: dict) -> None:
        if e.code == "gone":
            if e.status == 409:          # offer-gone: it was collected (an answer that got lost): the host holds a link
                with self._mu:
                    if gen == self._gen:
                        self._close(offer["uuid"], "gone")
                self._save()
            self._end(gen, quiet="gone")
        elif e.code in ("offers_off", "device_revoked", "bad_answer"):
            self._end(gen, quiet=e.code)
            self._failed(e)
            if e.code == "device_revoked":
                with self._mu:
                    self._refused = {"code": e.code, **{k: v for k, v in offer["words"].items() if k != "uuid"}}
                    self._refused_at, self._refused_call = self.mono(), False
        elif e.code == "rate_limited":   # Retry-After holds the next poll back (the protocol's limiter)
            self._poll_after = self.mono() + min(max(float(e.retry_after or 0.0), 0.0), OFFER_TTL_S)
        # unreachable, no_answer, unavailable: the next poll tries again

    def _settle(self, ans: dict, gen: int, offer: dict) -> None:
        state = ans["state"]
        if state == "open":
            return
        if state == "accepted":
            if ans["link"] is not None:
                self._collect(ans["link"], gen, offer)
            else:                                       # accepted, the link follows (or the 30 s rule ends it)
                with self._mu:
                    if gen == self._gen and self._offer is not None and not self._offer["accepted"]:
                        self._offer["accepted"], self._offer["accepted_at"] = True, self.wall()
            return
        if state in ("declined", "taken"):
            with self._mu:
                if gen != self._gen:
                    return
                self._close(offer["uuid"], state)
                self._refused = {"code": state, **offer["words"], "uuid": _u(offer["uuid"])}   # "Erneut anbieten"
                self._refused_at, self._refused_call = self.mono(), offer["via"] == "call"
                self._offer = None
            self._save()
            return
        self._end(gen, quiet=state)                     # expired or withdrawn: quietly over

    def _collect(self, link: dict, gen: int, offer: dict) -> None:
        """The one collect answer goes to the relay. The offer link is marked (and saved) before the relay writes its
        record, so a new game from then on ends it; ``still`` checks the generation again under the board lock, and a
        link that came for a game that is over is written as ending: the relay ends it for the host too."""
        lid = link.get("linkId") if isinstance(link, dict) and isinstance(link.get("linkId"), str) else None
        entry = {"link_id": lid, "uuid": _u(offer["uuid"]), "words": _shown_words(offer["words"]),
                 "teams": offer.get("teams"), "via": offer.get("via"), "at": self.wall()}
        decided: list[bool] = []
        with self._mu:
            stale = gen != self._gen
            if not stale:
                self._offer_link = entry
            self._adopting = lid                        # marked first, checked after (see _post)
            refused = not stale and not self._allowed_now()     # the field went since the offer (or a test game)
            if refused:
                self._offer_link = self._adopting = None
            if (stale or refused) and self._offer is not None and self._offer["id"] == offer["id"]:
                self._offer = None
            self._close(offer["uuid"], "accepted")      # the host holds a link for this game: not by itself again
        self._save()
        if refused:                                     # not taken: it ends at the relay, never dropped
            log.info("ho offer: field %s may not take the link now, it ends at the relay", self.field)
            creds = self.device.credentials()
            try:
                self.relay.end_stray(link, creds[0] if creds else None)
            except Exception as e:   # noqa: BLE001
                log.warning("ho offer: link not taken not ended (%s)", type(e).__name__)
            self._changed()
            return

        def still() -> bool:                            # under the board lock: no reset can come in between
            with self._mu:
                ok = (not stale and gen == self._gen and self._offer_link is entry   # no new game, no other game
                      and self._allowed_now())                                        # and the field still set up
                if not ok:
                    self._ending = lid
                decided.append(ok)
                return ok

        creds = self.device.credentials()
        try:
            self.relay.adopt_link(link, creds[0] if creds else None, still=still)
        except Exception as e:                          # noqa: BLE001 - already paired, a bad answer, the card: code path stays
            log.info("ho offer: link not taken (%s)", getattr(e, "code", type(e).__name__))
            try:                                        # the host holds this link: it is ended at the relay, never dropped
                self.relay.end_stray(link, creds[0] if creds else None)
            except Exception as e2:   # noqa: BLE001
                log.warning("ho offer: link not taken not ended (%s)", type(e2).__name__)
            with self._mu:
                if self._offer_link is entry:
                    self._offer_link = None
                if self._ending == lid:
                    self._ending = None
                self._adopting = None
            self._save()
            if not stale:
                self._end(gen, quiet=getattr(e, "code", "error") if isinstance(e, RelayError) else "error")
            return
        with self._mu:
            self._adopting = None
            if decided and decided[0] and gen == self._gen:
                self._offer = None
        if decided and decided[0]:
            log.info("ho offer collected, link handed to the relay")
        else:
            log.info("ho offer: the link came for a game that is over, the relay ends it")

    def _end(self, gen: int, *, quiet: str) -> None:
        log.info("ho offer ended (%s)", quiet)
        with self._mu:
            if gen == self._gen:
                if quiet == "expired" and self._offer is not None:     # posted again while the field is free (9.11.6)
                    self._expired = {"uuid": _u(self._offer["uuid"]), "via": self._offer["via"]}
                self._offer = None

    # ---- the end of an offer link --------------------------------------------------------------------------------------
    def _prune_link(self) -> None:
        """The offer link is over by itself (the host or the relay ended it, a forget): its mark goes."""
        with self._mu:
            link, adopting = self._offer_link, self._adopting
        if link is None or adopting == link["link_id"]:
            return
        cur = self.relay.link()
        if cur is None or cur.get("link_id") != link["link_id"]:
            with self._mu:
                if self._offer_link is link:
                    self._offer_link = None
            self._save()

    def _end_offer_link(self, lid: str) -> None:
        """Ends the offer link by the relay's unpair (the end goes to hockey-online like a manual "Stadionuhr trennen";
        offline it waits for the connection). Does not wait for the end. A link made by a code is never touched."""
        with self._mu:
            if self._offer_link is not None and self._offer_link["link_id"] == lid:
                self._offer_link = None
            self._ending = lid
        self._save()
        cur = self.relay.link()
        if cur is not None and cur.get("link_id") == lid and not cur.get("ending"):
            log.info("ho offer: new game, the offer link ends")
            try:
                self.relay.unpair(0.0)
            except Exception as e:   # noqa: BLE001 - the card refused the write: the next trigger tries again
                log.error("ho offer: the offer link end not started (%s)", type(e).__name__)

    def _end_gone(self, wait_s: float) -> bool:
        """True when no offer link is ending (any more); waits up to ``wait_s`` for one that is."""
        deadline = time.monotonic() + wait_s
        while True:
            with self._mu:
                lid, adopting = self._ending, self._adopting
            if lid is None:
                return True
            cur = self.relay.link()
            if cur is None or cur.get("link_id") != lid:
                if adopting == lid:                     # its ending record is about to be written
                    pass
                else:
                    with self._mu:
                        if self._ending == lid:
                            self._ending = None
                    return True
            elif not cur.get("ending"):                 # its end was never started (a failed write): start it now
                self._end_offer_link(lid)
            if time.monotonic() >= deadline or self._stop.is_set():
                return False
            time.sleep(0.05)

    def _watch(self) -> None:
        """Called with ``_mu`` held: a waiting trigger runs once the offer link's end went through."""
        if self._watcher is None or not self._watcher.is_alive():
            self._watcher = threading.Thread(target=self._watch_run, name="ho-offer-end", daemon=True)
            self._watcher.start()

    def _watch_run(self) -> None:
        while not self._stop.wait(WATCH_S):
            with self._mu:
                if self._deferred is None:
                    self._watcher = None
                    return
            if not self._end_gone(0.0):
                continue
            with self._mu:
                waiting, self._deferred = self._deferred, None
                self._watcher = None
            if waiting is not None:
                log.info("ho offer: the last offer link ended, the waiting trigger runs")
                try:
                    self.check(waiting[0], waiting[1], manual=waiting[2])
                except Exception as e:   # noqa: BLE001 - a background trigger never breaks the app
                    log.warning("ho offer: waiting trigger failed (%s)", type(e).__name__)
            return

    # ---- withdraw -----------------------------------------------------------------------------------------------------
    def _take_offer(self, close: str | None, only: str | None = None) -> dict | None:
        with self._mu:
            if only is not None and (self._offer is None or self._offer["id"] != only):
                return None
            offer, self._offer = self._offer, None
            self._gen += 1
            self._decision = None
            self._refused = None
            if offer is not None and close:
                self._close(offer["uuid"], close)
        if offer is not None and close:
            self._save()
        return offer

    def _delete_async(self, offer_id: str) -> None:
        def run() -> None:
            try:
                self.client.delete(offer_id)
            except OfferError as e:
                log.info("ho offer: withdraw not sent (%s)", e.code)
        threading.Thread(target=run, name="ho-offer-delete", daemon=True).start()

    def dismiss(self) -> dict:
        """"Nicht anbieten" / "Abbrechen": an open offer is withdrawn and never offered again by itself; the games of a
        list (the dialog's) are closed (``dismissed``: neither listed by the tick nor offered by themselves; "Mit Hockey
        Online verbinden" brings them back); a refusal is cleared. Nothing is sent for a list."""
        with self._act:
            with self._mu:
                dec = self._decision if self._offer is None else None
                shown = [_u(c.game.get("uuid")) for c in (dec["candidates"][:MAX_CANDIDATES] if dec else [])]
            offer = self._take_offer("withdrawn")
            if offer is None and shown:
                with self._mu:
                    for u in shown:
                        if _UUID.fullmatch(u):
                            self._close(u, "dismissed")
                self._save()
            if offer is not None:
                try:
                    self.client.delete(offer["id"])
                except OfferError as e:
                    log.info("ho offer: withdraw not sent (%s)", e.code)
        self._changed()
        return self.status()

    def another(self) -> dict:
        """"Anderes Spiel": withdraws the open offer and lists the candidates for one tap."""
        self.dismiss()
        return self.check("search", self._last_ref, manual=True)

    def on_new_game(self, *, keep_links: bool = False) -> None:
        """A new game (reset, a new journal): the offer is withdrawn and a link that came from an offer ends; its game stays
        closed, so it is not offered again by itself. Never waits for the network (the caller holds the board lock); the
        DELETE, the unpair and the record's write go out on their own thread. A waiting trigger of the last game is
        dropped (the panel sends the next one). ``keep_links`` (more than one field, 9.11.7): only the offer goes, every
        link follows its scoresheet."""
        offer = self._take_offer(None)
        with self._mu:
            link = None if keep_links else self._offer_link
            if not keep_links:
                self._offer_link = None
            self._deferred = None
            self._expired = None
            kept = link is not None and self.relay.outlived_its_game(link["link_id"])
            if link is not None and not kept:
                self._ending = link["link_id"]
            read = None if keep_links else self._read_uuid
        if offer is not None or link is not None:
            def run() -> None:
                if offer is not None:
                    try:
                        self.client.delete(offer["id"])
                    except OfferError as e:
                        log.info("ho offer: withdraw not sent (%s)", e.code)
                if link is not None and not kept:
                    self._end_offer_link(link["link_id"])
                elif kept:
                    self._save()                         # only the mark goes
                self._drop_read(read)
            threading.Thread(target=run, name="ho-offer-new-game", daemon=True).start()
        self._changed()

    def on_field_gone(self) -> None:
        """This field is not set up any more (a count lowered, a restore): its open offer is withdrawn (no network here);
        its link ends by HoFields (``_end_inactive``), the mark goes with it."""
        offer = self._take_offer(None)
        with self._mu:
            self._expired = None
            self._deferred = None
        if offer is not None:
            log.info("ho offer: field %s is not set up any more, its offer is withdrawn", self.field)
            self._delete_async(offer["id"])
        self._changed()

    def on_code_link(self) -> None:
        """A code pairing went through (``HoRelay.pair``): the open offer is withdrawn (the scorekeeper cannot accept it
        any more); the link by code is never touched. No network here (the DELETE goes out on its own thread)."""
        offer = self._take_offer(None)
        with self._mu:
            self._expired = None
        if offer is not None:
            log.info("ho offer: paired by a code, the open offer is withdrawn")
            self._delete_async(offer["id"])
        self._changed()

    def close(self, timeout: float = 2.0) -> None:
        self._stop.set()
        for t in (self._thread, self._watcher):
            if t is not None and t is not threading.current_thread():
                t.join(timeout)
