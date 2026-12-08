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
  withdrawn, the offer link ends by the relay's unpair on its own thread;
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
that link. It is a backup secret like ``ho_relay`` (backup.SECRET_TOP), so a restore moves both together.

Only an enrolled device offers, never in a test or practice game (``allowed``), never while a link exists, and not for ten
minutes after hockey-online said ``offers-off``. Roles are the API's (stadionuhr/horelay/offer_api.py).

Logs carry a code and never a token, an offer id, a link id or a game uuid. The status carries the uuids of the candidates
(public schedule data, the panel picks by uuid), never the device token.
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
from ..ho.match import AUTO, CHOOSE, NONE, PROPOSE, UNSYNCED, LocalTeam, match_game
from .offer_client import OfferClient, OfferError
from .service import RelayError

log = logging.getLogger(__name__)

SECTION = "ho_offer"   # config.json: {"closed": {uuid: {why, at}}, "link": {link_id, uuid, words, teams, via, at}, "read": uuid}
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
TRIGGERS = frozenset({"eisplan", "mode", "pregame", "search"})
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


def _u(uuid: object) -> str:
    return str(uuid or "").lower()


def _words(game: dict) -> dict:
    side = lambda k: (game.get(k) or {}).get("name") or ""    # noqa: E731
    return {"uuid": game.get("uuid"), "home": side("home"), "guest": side("guest"), "time": game.get("time") or "",
            "league": game.get("league") or ""}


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


class HoOffers:
    def __init__(self, device, relay, *, games: Callable[[], list], teams: Callable[[], tuple[LocalTeam, LocalTeam]],
                 synced: Callable[[], bool], allowed: Callable[[], bool] = lambda: True,
                 clubs: Callable[[], dict | None] = lambda: None, link_read: Callable[..., Any] | None = None,
                 unlink_read: Callable[[str], Any] | None = None, on_change: Callable[[], None] | None = None, client: OfferClient | None = None, config=None,
                 poll_s: float = POLL_S, wall: Callable[[], float] = time.time,
                 mono: Callable[[], float] = time.monotonic):
        self.device, self.relay = device, relay
        self.client = client or OfferClient(device)
        self._games, self._teams, self._synced, self._allowed, self._clubs = games, teams, synced, allowed, clubs
        self._link_read, self._unlink_read, self._on_change, self._config = link_read, unlink_read, on_change, config
        self.poll_s, self.wall, self.mono = poll_s, wall, mono
        self._mu = threading.RLock()          # the fields below; never held across a request
        self._act = threading.Lock()          # one action (check, pick, poll, dismiss) at a time
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._watcher: threading.Thread | None = None
        self._gen = 0                         # bumped by a new game or a withdraw: an answer of an older one is dropped
        self._offer: dict | None = None
        self._decision: dict | None = None    # {"kind", "candidates": [Candidate], "trigger"}
        self._refused: dict | None = None
        self._closed: dict[str, dict] = {}    # uuid -> {why: declined|taken|accepted|withdrawn|gone, at}: not by itself again
        self._off_until = 0.0
        self._last_ref: int | None = None
        self._offer_link: dict | None = None  # {link_id, uuid, words, teams, via, at}: the link this module took from an offer
        self._adopting: str | None = None     # link id handed to the relay right now (its record may not exist yet)
        self._ending: str | None = None       # link id of an offer link whose end waits for the relay
        self._deferred: tuple | None = None   # (trigger, reference_ms, manual) of a trigger that waits for that end
        self._read_uuid: str | None = None    # the uuid this module linked the read side to (kept across a restart)
        self._load()

    # ---- the ho_offer record (survives a restart) ---------------------------------------------------------------------
    def _load(self) -> None:
        if self._config is None:
            return
        rec = self._config.get(SECTION)
        if not isinstance(rec, dict):
            return
        now = self.wall()
        closed = rec.get("closed")
        for uuid, v in (closed.items() if isinstance(closed, dict) else ()):
            if (isinstance(uuid, str) and _UUID.fullmatch(uuid) and isinstance(v, dict) and isinstance(v.get("why"), str)
                    and _number(v.get("at")) and now - KEEP_S <= v["at"] <= now + 60):
                self._closed[uuid] = {"why": v["why"][:16], "at": float(v["at"])}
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
                                    "via": "pick" if link.get("via") == "pick" else "auto",
                                    "at": float(link["at"]) if _number(link.get("at")) else now}

    def _prune_closed(self) -> None:
        """Called with ``_mu`` held (or alone): drops uuids older than KEEP_S, keeps the newest MAX_CLOSED."""
        limit = self.wall() - KEEP_S
        keep = sorted(((u, v) for u, v in self._closed.items() if v["at"] >= limit), key=lambda x: x[1]["at"])
        self._closed = dict(keep[-MAX_CLOSED:])

    def _close(self, uuid: object, why: str) -> None:
        """Called with ``_mu`` held."""
        self._closed[_u(uuid)] = {"why": why, "at": self.wall()}
        self._prune_closed()

    def _save(self) -> None:
        """Writes the closed uuids and the offer link (config.set: the file or nothing). Under ``_mu``, so the last write
        holds the latest state. Disk only, never the network."""
        if self._config is None:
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
                               "via": "pick" if link.get("via") == "pick" else "auto", "at": link["at"]}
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
            linked = _shown_words(live["words"]) if live is not None and self.relay.paired else None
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
                   "offer": None, "candidates": [], "refused": None, "linked": linked}
            if offer is not None:
                out["offer"] = {**offer["words"], "via": offer["via"], "accepted": offer["accepted"],
                                "expires_at": offer["expires_iso"]}
            if dec and phase in (PROPOSE, CHOOSE):
                out["candidates"] = [self._cand(c) for c in dec["candidates"][:MAX_CANDIDATES]]
            if ref is not None and phase == "refused":
                out["refused"] = ref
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
    def check(self, trigger: str, reference_ms: int | None = None, *, manual: bool = False) -> dict:
        """Matches the game on the board and, on one strong match, offers it. ``reference_ms``: the Eisplan faceoff or
        start (epoch ms); else now. ``manual``: "Spiel suchen" and "Anderes Spiel": the candidates are listed, nothing is
        offered by itself. Every trigger comes here (the panel never filters): another game than the offered or linked
        one withdraws that offer or ends that link first; while an offer link's end waits for the relay, the trigger
        waits for it (at most END_WAIT_S here, then in the background) and runs once the end went through."""
        if trigger not in TRIGGERS:
            raise OfferError("bad_trigger")
        now_ms = int(self.wall() * 1000)
        ref = reference_ms if isinstance(reference_ms, int) and abs(reference_ms - now_ms) <= REF_SANE_MS else now_ms
        self._prune_link()
        if trigger != "search":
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
            res = self._match(ref)
            with self._mu:
                if gen != self._gen:
                    return self.status()
                self._last_ref = ref
                self._decision = {"kind": res.kind, "candidates": list(res.candidates), "trigger": trigger}
            cand = res.candidate if res.kind == AUTO else None
            if cand is not None and not manual:
                uuid = cand.game.get("uuid")
                with self._mu:
                    closed = _u(uuid) in self._closed
                if closed:                     # declined, taken, accepted, lost or taken back: not by itself again
                    with self._mu:
                        self._decision = None
                else:
                    self._post(uuid, "auto", gen)
        self._changed()
        return self.status()

    def _ready(self) -> bool:
        with self._mu:
            if not self.device.enrolled or self.relay.paired or self.mono() < self._off_until:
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

    def _match(self, ref_ms: int):
        try:
            rows = self._games()
        except HoError as e:
            log.info("ho offer: no schedule (%s)", e.code)
            rows = []
        except Exception as e:   # noqa: BLE001 - a bad schedule is no candidate, never an error for the panel
            log.warning("ho offer: schedule failed (%s)", type(e).__name__)
            rows = []
        home, guest = self._teams()
        return match_game(rows, home, guest, ref_ms, synced=bool(self._synced()), clubs=self._clubs())

    def _team_key(self) -> list[str]:
        """The board's two team names, folded: what tells one game from another when the schedule cannot."""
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
        if subject.get("via") == "pick":
            return same_teams
        res = self._match(ref_ms)
        if res.kind == AUTO and res.candidate is not None:
            return _u(res.candidate.game.get("uuid")) == _u(subject["uuid"])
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

    def _post(self, uuid: str, via: str, gen: int) -> None:
        if not self._ready():                   # the field count may have risen during the schedule fetch
            return
        teams = self._team_key()
        try:
            ans = self.client.post(uuid)
        except OfferError as e:
            self._failed(e, uuid)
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
                               "teams": teams}
                if self._allowed_now():         # stored first, checked after: HoFields.set_count writes first and checks
                    self._decision = None       # after, so one of the two always sees the other
                    self._start_poller()
                else:                           # more fields were set up meanwhile
                    self._offer = None
                    stale = True
        if stale:                               # a new game or more fields while the post was on its way
            self._delete_async(ans["offerId"])
            return
        log.info("ho offer posted (%s)", via)
        self._read_side(uuid, force=via == "pick")

    def _failed(self, e: OfferError, uuid: str | None = None) -> None:
        log.info("ho offer: %s", e.code)
        with self._mu:
            if e.code == "offers_off":
                self._off_until = self.mono() + OFF_S
                self._decision = None
            if e.code in SHOWN and uuid is not None:
                cand = self._decision and next((c for c in self._decision["candidates"] if _u(c.game.get("uuid")) == _u(uuid)), None)
                self._refused = {"code": e.code, **(_words(cand.game) if cand else {})}
                self._decision = None

    def _read_side(self, uuid: str, *, force: bool) -> None:
        """The read side by the matched uuid (the ``POST /api/ho/game`` of the panel), best effort. A game the operator
        linked for reading stays for an auto offer; a pick (also after "Anderes Spiel") and a game this module linked
        before are replaced."""
        if self._link_read is None:
            return
        try:
            if self._link_read(uuid, force=force, mine=self._read_uuid):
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

    def _run(self) -> None:
        while not self._stop.wait(self.poll_s):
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
        # unreachable, no_answer, unavailable, rate_limited: the next poll tries again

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
                self._refused = {"code": state, **{k: v for k, v in offer["words"].items() if k != "uuid"}}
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
            refused = not stale and not self._allowed_now()     # more fields set up since the offer
            if refused:
                self._offer_link = self._adopting = None
            if (stale or refused) and self._offer is not None and self._offer["id"] == offer["id"]:
                self._offer = None
            self._close(offer["uuid"], "accepted")      # the host holds a link for this game: not by itself again
        self._save()
        if refused:                                     # no link on field A any more: it ends at the relay, never dropped
            log.info("ho offer: more fields are set up, the link is not taken and ends at the relay")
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
                      and self._allowed_now())                                        # and still one field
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
        """"Nicht anbieten": an open offer is withdrawn and never offered again by itself; a list of candidates is hidden."""
        with self._act:
            offer = self._take_offer("withdrawn")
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

    def on_new_game(self) -> None:
        """A new game (reset, a new journal): the offer is withdrawn and a link that came from an offer ends; its game stays
        closed, so it is not offered again by itself. Never waits for the network (the caller holds the board lock); the
        DELETE, the unpair and the record's write go out on their own thread. A waiting trigger of the last game is
        dropped (the panel sends the next one)."""
        offer = self._take_offer(None)
        with self._mu:
            link, self._offer_link = self._offer_link, None
            self._deferred = None
            if link is not None:
                self._ending = link["link_id"]
            read = self._read_uuid
        if offer is not None or link is not None:
            def run() -> None:
                if offer is not None:
                    try:
                        self.client.delete(offer["id"])
                    except OfferError as e:
                        log.info("ho offer: withdraw not sent (%s)", e.code)
                if link is not None:
                    self._end_offer_link(link["link_id"])
                self._drop_read(read)
            threading.Thread(target=run, name="ho-offer-new-game", daemon=True).start()
        self._changed()

    def on_restore(self) -> None:
        """A restore set up more fields while an offer is open or field A holds an offer's link: both end as a new game
        would end them (``on_new_game``). Logs no token."""
        if self._allowed_now() or not self.link_or_offer_active():
            return
        log.warning("ho offer: a restore set up more fields, the offer and its link on field A end")
        self.on_new_game()

    def on_code_link(self) -> None:
        """A code pairing went through (``HoRelay.pair``): the open offer is withdrawn (the scorekeeper cannot accept it
        any more); the link by code is never touched. No network here (the DELETE goes out on its own thread)."""
        offer = self._take_offer(None)
        if offer is not None:
            log.info("ho offer: paired by a code, the open offer is withdrawn")
            self._delete_async(offer["id"])
        self._changed()

    def close(self, timeout: float = 2.0) -> None:
        self._stop.set()
        for t in (self._thread, self._watcher):
            if t is not None and t is not threading.current_thread():
                t.join(timeout)
