"""The device routes of hockey-online's offers (tk-relay-protocol section 9.4, 9.6, 9.9; worker/src/tk/offers.ts; issue #196).

* ``POST /api/tk/v1/offers`` ``{v:1, gameUuid, field?}``: 201 ``{offerId, gameUuid, field?, state:"open", expiresAt}``; 409
  ``not-at-venue``, ``not-in-window``, ``not-verifiable``; 429 ``rate-limited`` and ``device-quota``; 401 ``unauthorized``
  (the device is revoked or unknown); 404 ``offers-off`` (the ``TK_OFFERS`` switch is off). ``field`` (D156, protocol
  9.11.1, #322) goes only with more than one field set up; a host without D156 answers 400 ``schema`` to it, raised here as
  ``field_unsupported`` (the fields then use the code path for a while, offer.py). An answer's ``field``, when there is
  one, must be the one sent.
* ``GET /api/tk/v1/offers/<offerId>``: 200 ``{state, link?}`` with ``state`` one of open, accepted, declined, taken, expired,
  withdrawn; ``link`` is ``{linkId, piToken, wsPath, serverNow}`` and comes once (the first collect, 9.6). 404 ``not-found``
  (not this device's offer) and 409 ``offer-gone`` (collected before, or the link is gone) both end the offer here.
* ``DELETE /api/tk/v1/offers/<offerId>``: 204 (404 ``not-found`` is as good: it is gone).
* The tournament form of the post (protocol 9.12.1, hockey-online #2072; StadionUhr #394): ``{v:1, cup:{club, slug, fixtureId}}``,
  each ``^[a-z0-9-]{1,40}$``: 201 ``{offerId, gameUuid, state:"open", expiresAt}``; 400 (``schema``: also a Worker older than
  #2072, raised as ``old_server``); 409 ``unknown-fixture`` and ``division-excluded``; the rest as for a game. Polled, collected
  and withdrawn with ``get`` and ``delete`` like any offer (stadionuhr/horelay/cup_offer.py).

* ``GET /api/tk/v1/devices/self/calls`` (hockey-online section 9.12 "Calls", #382; pending on the host): 200
  ``{"calls":[{"gameUuid","field":null|"A"|"B"|"C","seenAt":<epoch ms>}],"pollS":<20..300>}``, at most 5 calls, each seen by a
  scorekeeper in HockeyOnline within the last 10 minutes at this device's venue. 404 (offers or relay off, or an older host
  without the route), 401 and 403 are no calls (``calls_off``, the caller backs off 10 minutes). Unknown keys are ignored; a
  bad shape is no calls. One malformed number (``seenAt``, ``pollS``) makes the whole answer no calls, and a row that is
  bad in another way is dropped and marks the answer ``partial`` (#402): what is left is never "exactly one call".

* Calls of the tournament console (tk-relay-protocol 9.13, hockey-online #2084, StadionUhr #394 AC21): their own route,
  ``GET /api/tk/v1/devices/self/cup-calls`` -> ``{calls: [{callId, cup: {club, slug, fixtureId}, division, no, home, away,
  calledAt, expiresAt}], pollS, serverNow}``, newest first. Read strictly (9.13.3): not an object, ``calls`` not an array, or
  ``pollS`` / ``serverNow`` not an integer is no calls; ``pollS`` outside 10 to 3600 is 60; a call with a missing or malformed
  key, a ``cup`` with another key, or ``expiresAt <= serverNow`` is dropped, the others stay. 404 (offers off, or a Worker
  older than #2084) is ``calls_off``. ``POST .../cup-calls/<callId>`` ``{v:1, answer: "loaded"|"declined"}`` answers one: 204
  done; 409 ``call-gone``, 404 and 400 end it too (``call_gone``); 429, 503 and no answer are tried again.

* Results of the small field (tk-relay-protocol 9.14, hockey-online #2187, StadionUhr #476), the U11 of the cup:
  ``GET /api/tk/v1/devices/self/cup-result-links`` -> ``{v:1, on, links: [{cup, division, no, rink, date, start, end, url, opensAt,
  closesAt, final}], refreshS, serverNow}``: every game of today with the address behind its QR code. ``url`` holds the code: never
  logged, never stored, in no error. The list of a whole day (32 games) is about 10 KB, so this answer alone may be as long as
  ``LINKS_MAX`` bytes. ``POST .../cup-results`` ``{v:1, cup, teams, score, shootout?, replaces?}`` -> 200 ``{saved: "new"|"same",
  result, rev, serverNow}``. A 200 that does not name exactly the result that was sent is ``bad_answer``: never a success. The
  refusals are the codes of ``RESULT_REFUSALS`` with what helps the clock in ``data``; 404 is ``offers_off`` or ``old_server``.

* The live score of the small field (tk-relay-protocol 9.15, hockey-online #2437, StadionUhr #554): ``GET
  /api/tk/v1/devices/self/cup-live`` -> ``{v:1, on, games: [{cup, home, away, rev}], pollS, serverNow}``, read only. Read strictly
  (9.15.3): ``v`` not 1, ``on`` not a boolean, ``games`` not an array, ``pollS`` not a whole number from 1 to 3600 or ``serverNow`` not
  one is ``bad_answer`` (no answer); a ``pollS`` below 5 is read as 5 (``LIVE_POLL_FLOOR_S``, the clock's own floor); a game with a
  score outside 0 to 99, a ``rev`` that is not a whole number from 0 or a ``cup`` without its three keys is dropped, the others stay. 404 is ``offers_off`` or ``old_server``, and so is a 405 (a GET refused:
  nothing to ask there); 401 ``device_revoked``, 429 ``rate_limited`` with ``Retry-After``, anything else ``unavailable``. The
  answer names the origin it came from (``host``): the clock's own guard keeps the last rev applied per origin (cup_live.py).

``Authorization: Bearer <deviceToken>``, no Origin header (the Pi is not a browser). The token goes to the base the device
was enrolled with only (``HoDevice.credentials``). Nothing here logs a token, an offer id or a game uuid; an error carries a
fixed code and never the request. The transport is the device's (``HoDevice.send``), so a test points both at one fake.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re

from .device import ANSWER_MAX, TIMEOUT_S, HoDevice, _error_of, _not_sent, _retry_after

log = logging.getLogger(__name__)

OFFERS_PATH = "/api/tk/v1/offers"
CALLS_PATH = "/api/tk/v1/devices/self/calls"
MAX_CALLS = 5
POLL_MIN_S, POLL_MAX_S, POLL_DEFAULT_S = 20, 300, 60
MAX_NUMBER = 2 ** 53      # a larger number is malformed (JavaScript's safe integers)
OFFER_ID_RE = re.compile(r"[A-Za-z0-9_-]{22}")
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
STATES = frozenset({"open", "accepted", "declined", "taken", "expired", "withdrawn"})
FIELDS = ("A", "B", "C")
_REFUSALS = {"not-at-venue": "not_at_venue", "not-in-window": "not_in_window", "not-verifiable": "not_verifiable"}
CUP_KEY_RE = re.compile(r"[a-z0-9-]{1,40}")
CUP_CALLS_PATH = "/api/tk/v1/devices/self/cup-calls"
CUP_CALL_ID_RE = re.compile(r"[A-Za-z0-9_-]{22}")
CUP_CALL_ANSWERS = ("loaded", "declined")
MAX_CUP_CALLS = 3
CUP_POLL_MIN_S, CUP_POLL_MAX_S, CUP_POLL_DEFAULT_S = 10, 3600, 60
CUP_LINKS_PATH = "/api/tk/v1/devices/self/cup-result-links"
CUP_RESULTS_PATH = "/api/tk/v1/devices/self/cup-results"
LINKS_MAX = 128 * 1024
MAX_LINKS = 300
LINKS_REFRESH_MIN_S, LINKS_REFRESH_MAX_S, LINKS_REFRESH_DEFAULT_S = 60, 3600, 900
RESULT_URL_RE = re.compile(r"https://[!-~]{1,240}")
RESULT_REFUSALS = {"has-result": "has_result", "has-sheet": "has_sheet", "too-early": "too_early", "too-late": "too_late",
                   "teams-open": "teams_open", "teams-changed": "teams_changed", "unknown-fixture": "unknown_fixture",
                   "division-excluded": "division_excluded"}
_DAY_RE, _TIME_RE = re.compile(r"\d{4}-\d\d-\d\d"), re.compile(r"([01]\d|2[0-3]):[0-5]\d")
_CUP_REFUSALS = {"unknown-fixture": "unknown_fixture", "division-excluded": "division_excluded"}
CUP_LIVE_PATH = "/api/tk/v1/devices/self/cup-live"
LIVE_MAX = 16 * 1024                 # an answer of 9.15 with every game of a round and the one before is about 1 KB
MAX_LIVE_GAMES = 32
LIVE_POLL_MIN_S, LIVE_POLL_MAX_S = 1, 3600   # what 9.15.1 allows; outside it the answer is none
LIVE_POLL_FLOOR_S = 5                # the clock's own floor: a pollS below it is read as it (not in 9.15; a guard of the budget)


class OfferError(Exception):
    def __init__(self, code: str, status: int = 0, retry_after: float | None = None, data: dict | None = None):
        super().__init__(code)
        self.code, self.status, self.retry_after, self.data = code, status, retry_after, data or {}


def _json(raw: bytes, limit: int = ANSWER_MAX) -> object:
    if len(raw) > limit:
        return None
    with contextlib.suppress(ValueError):
        return json.loads(raw)
    return None


def _sane(v: object) -> bool:
    """A number hockey-online can have meant: no bool, not NaN or infinite, no larger than ``MAX_NUMBER``. Compared, never
    converted: an integer of 400 digits raises OverflowError in ``float`` and ``math.isfinite``."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and -MAX_NUMBER <= v <= MAX_NUMBER


def _whole(v: object) -> bool:
    """An integer of 9.13.3: no bool, no fraction, at most 2^53 either way."""
    return isinstance(v, int) and not isinstance(v, bool) and -(2 ** 53) <= v <= 2 ** 53


def _cup_call(c: object, server_now: int) -> dict | None:
    """One call of 9.13.3, or None to drop it. Unknown keys are ignored; ``cup`` has exactly its three keys."""
    if not isinstance(c, dict):
        return None
    cid, cup, div, no = c.get("callId"), c.get("cup"), c.get("division"), c.get("no")
    if not (isinstance(cid, str) and CUP_CALL_ID_RE.fullmatch(cid)):
        return None
    if not (isinstance(cup, dict) and set(cup) == {"club", "slug", "fixtureId"}
            and all(isinstance(v, str) and CUP_KEY_RE.fullmatch(v) for v in cup.values())):
        return None
    if not all(isinstance(v, str) and CUP_KEY_RE.fullmatch(v) for v in (div, c.get("home"), c.get("away"))):
        return None
    if not (_whole(no) and _whole(c.get("calledAt")) and _whole(c.get("expiresAt")) and c["expiresAt"] > server_now):
        return None
    return {"id": cid, "club": cup["club"], "slug": cup["slug"], "fixture_id": cup["fixtureId"], "division": div, "no": no,
            "home": c["home"], "away": c["away"], "left_s": (c["expiresAt"] - server_now) / 1000.0}


def _pair(v: object) -> dict | None:
    """A score of 9.14: two whole numbers from 0 to 99."""
    if not isinstance(v, dict) or not all(_whole(v.get(k)) and 0 <= v[k] <= 99 for k in ("home", "away")):
        return None
    return {"home": v["home"], "away": v["away"]}


def result_of(v: object) -> dict | None:
    """``{score, shootout}`` of a stored result (9.14.2), ``shootout`` None without one; None when it is not a result."""
    score = _pair(v.get("score")) if isinstance(v, dict) else None
    shootout = _pair(v["shootout"]) if score and v.get("shootout") is not None else None
    if score is None or (v.get("shootout") is not None and shootout is None):
        return None
    return {"score": score, "shootout": shootout}


def _result_link(c: object) -> dict | None:
    """One game of 9.14.1, or None to drop it. Unknown keys are ignored; ``cup`` has exactly its three keys."""
    if not isinstance(c, dict):
        return None
    key = c.get("cup")
    if not (isinstance(key, dict) and set(key) == {"club", "slug", "fixtureId"}
            and all(isinstance(v, str) and CUP_KEY_RE.fullmatch(v) for v in key.values())):
        return None
    if not (isinstance(c.get("url"), str) and RESULT_URL_RE.fullmatch(c["url"]) and isinstance(c.get("final"), bool)
            and isinstance(c.get("date"), str) and _DAY_RE.fullmatch(c["date"])
            and all(isinstance(c.get(k), str) and _TIME_RE.fullmatch(c[k]) for k in ("start", "end"))
            and _whole(c.get("opensAt")) and _whole(c.get("closesAt"))):
        return None
    return {"club": key["club"], "slug": key["slug"], "fixture_id": key["fixtureId"], "date": c["date"], "start": c["start"],
            "end": c["end"], "url": c["url"], "opens_at": c["opensAt"], "closes_at": c["closesAt"], "final": c["final"]}


def _live_game(c: object) -> dict | None:
    """One game of 9.15.1, or None to drop it. Unknown keys are ignored, also in ``cup``; its three keys must be there."""
    if not isinstance(c, dict):
        return None
    key = c.get("cup")
    if not (isinstance(key, dict)
            and all(isinstance(key.get(k), str) and CUP_KEY_RE.fullmatch(key[k]) for k in ("club", "slug", "fixtureId"))):
        return None
    if not (all(_whole(c.get(k)) and 0 <= c[k] <= 99 for k in ("home", "away")) and _whole(c.get("rev")) and c["rev"] >= 0):
        return None
    return {"club": key["club"], "slug": key["slug"], "fixture_id": key["fixtureId"], "home": c["home"], "away": c["away"],
            "rev": c["rev"]}


class OfferClient:
    def __init__(self, device: HoDevice):
        self.device = device

    def _call(self, method: str, path: str, body: bytes | None = None, limit: int | None = None,
              cred: tuple[str, str] | None = None):
        cred = cred if cred is not None else self.device.credentials()
        if cred is None:
            raise OfferError("not_enrolled")
        base, token = cred
        try:
            return self.device.send(method, base + path, body, {"Authorization": f"Bearer {token}"}, TIMEOUT_S,
                                    **({} if limit is None else {"limit": limit}))
        except Exception as e:   # noqa: BLE001 - one answer per kind, never the request (it carries the token)
            log.warning("ho offer %s: %s", method, type(e).__name__)
            raise OfferError("unreachable" if _not_sent(e) else "no_answer") from None

    @staticmethod
    def _common(r, err: str | None) -> OfferError:
        if r.status == 404 and err == "offers-off":
            return OfferError("offers_off", 404)
        if r.status == 401:
            return OfferError("device_revoked", 401)
        if r.status == 429:
            return OfferError("device_quota" if err == "device-quota" else "rate_limited", 429, _retry_after(r))
        log.warning("ho offer refused: HTTP %s %s", r.status, err or "")
        return OfferError("unavailable", r.status)

    def post(self, game_uuid: str, field: str | None = None) -> dict:
        """One open offer for a game: ``{offerId, expiresAt}``. Without ``field`` at most one is open (the server withdraws
        the old one); with ``field`` one per field and one per game (D156)."""
        if not UUID_RE.fullmatch(game_uuid):
            raise OfferError("bad_uuid")
        if field is not None and field not in FIELDS:
            raise OfferError("bad_field")
        body = {"v": 1, "gameUuid": game_uuid, **({"field": field} if field is not None else {})}
        r = self._call("POST", OFFERS_PATH, json.dumps(body).encode())
        err = _error_of(r)
        if r.status == 409 and err in _REFUSALS:
            raise OfferError(_REFUSALS[err], 409)
        if r.status == 400 and err == "schema" and field is not None:
            log.info("ho offer: hockey-online takes no field yet")
            raise OfferError("field_unsupported", 400)
        if r.status != 201:
            raise self._common(r, err)
        data = _json(r.body)
        ok = (isinstance(data, dict) and isinstance(data.get("offerId"), str) and OFFER_ID_RE.fullmatch(data["offerId"])
              and data.get("state") == "open" and isinstance(data.get("expiresAt"), str)
              and isinstance(data.get("gameUuid"), str) and data["gameUuid"].lower() == game_uuid.lower()
              and data.get("field") in (field, None))
        if not ok:
            log.warning("ho offer: unexpected answer")
            raise OfferError("bad_answer", 201)
        return {"offerId": data["offerId"], "expiresAt": data["expiresAt"]}

    def post_cup(self, club: str, slug: str, fixture_id: str) -> dict:
        """One open offer for a tournament fixture (9.12.1): ``{offerId, gameUuid, expiresAt}``. The server withdraws the
        device's earlier open offer of any game. Any 400 is ``old_server``: no fixture offers there, the code stays."""
        if not all(isinstance(v, str) and CUP_KEY_RE.fullmatch(v) for v in (club, slug, fixture_id)):
            raise OfferError("bad_fixture")
        body = {"v": 1, "cup": {"club": club, "slug": slug, "fixtureId": fixture_id}}
        r = self._call("POST", OFFERS_PATH, json.dumps(body).encode())
        err = _error_of(r)
        if r.status == 400:
            raise OfferError("old_server", 400)
        if r.status == 409 and err in _CUP_REFUSALS:
            raise OfferError(_CUP_REFUSALS[err], 409)
        if r.status != 201:
            raise self._common(r, err)
        data = _json(r.body)
        ok = (isinstance(data, dict) and isinstance(data.get("offerId"), str) and OFFER_ID_RE.fullmatch(data["offerId"])
              and data.get("state") == "open" and isinstance(data.get("expiresAt"), str)
              and isinstance(data.get("gameUuid"), str) and UUID_RE.fullmatch(data["gameUuid"]))
        if not ok:
            log.warning("ho offer: unexpected answer")
            raise OfferError("bad_answer", 201)
        return {"offerId": data["offerId"], "gameUuid": data["gameUuid"].lower(), "expiresAt": data["expiresAt"]}

    def get(self, offer_id: str) -> dict:
        """``{state, link?}`` (the link only for the one collect). 404 and 409 ``offer-gone`` raise ``gone``."""
        if not OFFER_ID_RE.fullmatch(offer_id):
            raise OfferError("bad_id")
        r = self._call("GET", f"{OFFERS_PATH}/{offer_id}")
        err = _error_of(r)
        if r.status == 200:
            data = _json(r.body)
            if isinstance(data, dict) and data.get("state") in STATES:
                link = data.get("link")
                return {"state": data["state"], "link": link if isinstance(link, dict) else None}
            log.warning("ho offer: unexpected answer")
            raise OfferError("bad_answer", 200)
        if (r.status == 404 and err == "not-found") or (r.status == 409 and err == "offer-gone"):
            raise OfferError("gone", r.status)
        raise self._common(r, err)

    def delete(self, offer_id: str) -> None:
        """Withdraws the offer (a terminal one stays as it is)."""
        if not OFFER_ID_RE.fullmatch(offer_id):
            raise OfferError("bad_id")
        r = self._call("DELETE", f"{OFFERS_PATH}/{offer_id}")
        err = _error_of(r)
        if r.status == 204 or (r.status == 404 and err == "not-found"):
            return
        raise self._common(r, err)

    def calls(self) -> dict:
        """The games a scorekeeper has open in HockeyOnline at this venue: ``{calls: [{uuid, field, seen_at}], poll_s}``.
        ``calls_off`` for 404, 401 and 403 (no calls, back off); 429 ``rate_limited``; a bad body is no calls, and so is
        one with a malformed number. ``partial: True`` (only then there): a row could not be read and was dropped."""
        r = self._call("GET", CALLS_PATH)
        if r.status in (404, 401, 403):
            raise OfferError("calls_off", r.status)
        if r.status != 200:
            raise self._common(r, _error_of(r))
        data = _json(r.body)
        raw = data.get("calls") if isinstance(data, dict) else None
        rows = raw if isinstance(raw, list) else []
        poll = data.get("pollS") if isinstance(data, dict) else None
        if ((poll is not None and not _sane(poll))
                or any(isinstance(c, dict) and not (_sane(c.get("seenAt")) and c["seenAt"] >= 0) for c in rows)):
            log.warning("ho calls: malformed number in the answer, no calls")
            return {"calls": [], "poll_s": POLL_DEFAULT_S}
        out: list[dict] = []
        partial = False
        for c in rows:
            uuid, field = (c.get("gameUuid"), c.get("field")) if isinstance(c, dict) else (None, None)
            if not isinstance(uuid, str) or not UUID_RE.fullmatch(uuid) or field not in (None, *FIELDS):
                partial = True
                continue
            if any(o["uuid"] == uuid.lower() for o in out):
                continue
            out.append({"uuid": uuid.lower(), "field": field, "seen_at": int(c["seenAt"])})
        poll_s = min(max(poll, POLL_MIN_S), POLL_MAX_S) if isinstance(poll, int) else POLL_DEFAULT_S
        return {"calls": out[:MAX_CALLS], "poll_s": poll_s, **({"partial": True} if partial else {})}

    def cup_calls(self) -> dict:
        """The console's open calls for this clock (9.13.3): ``{calls: [{id, club, slug, fixture_id, division, no, home, away,
        left_s}], poll_s}``, newest first; ``left_s`` is ``expiresAt - serverNow`` in seconds (never the clock's own time).
        ``poll_s`` is None for an answer read as no calls. ``calls_off`` for 404, ``device_revoked`` for 401, 429
        ``rate_limited``; anything else ``unavailable``."""
        r = self._call("GET", CUP_CALLS_PATH)
        if r.status == 404:
            raise OfferError("calls_off", 404)
        if r.status != 200:
            raise self._common(r, _error_of(r))
        data = _json(r.body)
        raw = data.get("calls") if isinstance(data, dict) else None
        poll, now = (data.get("pollS"), data.get("serverNow")) if isinstance(data, dict) else (None, None)
        if not (isinstance(raw, list) and _whole(poll) and _whole(now)):
            log.warning("ho cup calls: the answer is not one, no calls")
            return {"calls": [], "poll_s": None}
        out: list[dict] = []
        for c in raw:
            row = _cup_call(c, now)
            if row is not None and not any(o["id"] == row["id"] for o in out):
                out.append(row)
        if len(out) < len(raw):
            log.info("ho cup calls: %d dropped", len(raw) - len(out))
        poll_s = poll if CUP_POLL_MIN_S <= poll <= CUP_POLL_MAX_S else CUP_POLL_DEFAULT_S
        return {"calls": out[:MAX_CUP_CALLS], "poll_s": poll_s}

    def answer_cup_call(self, call_id: str, answer: str) -> None:
        """Tells the console the call was loaded or declined (9.13.4). 204 (also for the same answer again) is done; 409
        ``call-gone``, 404 and 400 raise ``call_gone`` (the question goes, nothing to repeat); 429, 503 and no answer raise
        what the caller tries again."""
        if not CUP_CALL_ID_RE.fullmatch(call_id) or answer not in CUP_CALL_ANSWERS:
            raise OfferError("bad_id")
        r = self._call("POST", f"{CUP_CALLS_PATH}/{call_id}", json.dumps({"v": 1, "answer": answer}).encode())
        if r.status in (200, 204):
            return
        err = _error_of(r)
        if r.status in (400, 409) or (r.status == 404 and err != "offers-off"):
            raise OfferError("call_gone", r.status)
        raise self._common(r, err)

    # ---- results of the small field (9.14) --------------------------------------------------------------------------------
    def cup_result_links(self) -> dict:
        """The addresses of today's result codes (9.14.1): ``{on, links: [{club, slug, fixture_id, date, start, end, url, opens_at,
        closes_at, final}], refresh_s, server_now}``. ``offers_off`` and ``old_server`` for 404 (ask again after 600 s),
        ``device_revoked``, ``rate_limited``, ``unavailable``, ``bad_answer`` for an answer that is not one."""
        r = self._call("GET", CUP_LINKS_PATH, limit=LINKS_MAX)
        if r.status != 200:
            raise self._result_refusal(r)
        data = _json(r.body, LINKS_MAX)
        raw = data.get("links") if isinstance(data, dict) else None
        if not (isinstance(raw, list) and len(raw) <= MAX_LINKS and data.get("v") == 1 and isinstance(data.get("on"), bool)
                and _whole(data.get("serverNow"))):
            log.warning("ho cup codes: the answer is not one")
            raise OfferError("bad_answer", 200)
        links = [x for x in map(_result_link, raw) if x is not None]
        if len(links) < len(raw):
            log.warning("ho cup codes: %d dropped", len(raw) - len(links))
        s = data.get("refreshS")
        ok = _whole(s) and LINKS_REFRESH_MIN_S <= s <= LINKS_REFRESH_MAX_S
        return {"on": data["on"], "links": links if data["on"] else [], "refresh_s": s if ok else LINKS_REFRESH_DEFAULT_S,
                "server_now": data["serverNow"]}

    # ---- the live score of the small field (9.15) ---------------------------------------------------------------------------
    def cup_live(self) -> dict:
        """The scores of the scorer phones (9.15.1): ``{on, games: [{club, slug, fixture_id, home, away, rev}], poll_s, server_now,
        host}``, ``games`` empty while ``on`` is false, ``host`` the hockey-online origin that answered. Raises OfferError
        ``offers_off`` / ``old_server`` (404, 405), ``device_revoked``, ``rate_limited``, ``unavailable``, ``bad_answer`` (no answer,
        9.15.3), ``no_answer`` / ``unreachable``, ``not_enrolled``."""
        cred = self.device.credentials()
        r = self._call("GET", CUP_LIVE_PATH, limit=LIVE_MAX, cred=cred)
        err = _error_of(r)
        if r.status == 404 and err == "offers-off":
            raise OfferError("offers_off", 404)
        if r.status in (404, 405):
            raise OfferError("old_server", r.status)
        if r.status != 200:
            raise self._common(r, err)
        data = _json(r.body, LIVE_MAX)
        raw = data.get("games") if isinstance(data, dict) else None
        poll = data.get("pollS") if isinstance(data, dict) else None
        if not (isinstance(raw, list) and type(data.get("v")) is int and data["v"] == 1 and isinstance(data.get("on"), bool)
                and _whole(poll) and LIVE_POLL_MIN_S <= poll <= LIVE_POLL_MAX_S and _whole(data.get("serverNow"))):
            log.warning("ho cup live: the answer is not one")
            raise OfferError("bad_answer", 200)
        games = [x for x in map(_live_game, raw[:MAX_LIVE_GAMES]) if x is not None]
        if len(games) < len(raw):
            log.info("ho cup live: %d dropped", len(raw) - len(games))
        return {"on": data["on"], "games": games if data["on"] else [], "poll_s": max(LIVE_POLL_FLOOR_S, poll),
                "server_now": data["serverNow"], "host": cred[0]}

    def post_cup_result(self, body: dict) -> dict:
        """One final result (9.14.2), ``body`` as it goes out: ``{saved: "new"|"same", rev}``. Raises for everything else; the
        codes that mean "not stored" are definite, ``no_answer``, ``unavailable`` and ``bad_answer`` say nothing about it."""
        r = self._call("POST", CUP_RESULTS_PATH, json.dumps(body).encode())
        if r.status != 200:
            raise self._result_refusal(r)
        data = _json(r.body)
        sent = {"score": body["score"], "shootout": body.get("shootout")}
        if not (isinstance(data, dict) and data.get("saved") in ("new", "same") and _whole(data.get("rev")) and data["rev"] > 0
                and result_of(data.get("result")) == sent):
            log.warning("ho cup result: the answer does not name the result that was sent")
            raise OfferError("bad_answer", 200)
        return {"saved": data["saved"], "rev": data["rev"]}

    @staticmethod
    def _result_refusal(r) -> OfferError:
        err = _error_of(r)
        if r.status == 409 and err in RESULT_REFUSALS:
            data: dict = _json(r.body) or {}         # type: ignore[assignment]  # (an object: _error_of read it)
            more: dict = {}
            if err == "has-result":                  # ``gone``: a correction of a game that has no result any more
                more = {"result": result_of(data.get("result")), "gone": "result" in data and data["result"] is None}
            elif err == "too-early" and _whole(data.get("opensAt")) and _whole(data.get("serverNow")):
                more = {"opens_at": data["opensAt"], "opens_in_s": max(0.0, (data["opensAt"] - data["serverNow"]) / 1000.0)}
            elif err == "teams-changed":
                more = {k: data[k] if isinstance(data.get(k), str) and CUP_KEY_RE.fullmatch(data[k]) else None
                        for k in ("home", "away")}
            return OfferError(RESULT_REFUSALS[err], 409, data=more)
        if r.status == 404 and err != "offers-off":
            return OfferError("old_server", 404)
        if r.status == 403 and err == "not-at-venue":
            return OfferError("not_at_venue", 403)
        if r.status in (400, 403, 405, 409, 413, 415):
            log.warning("ho cup result refused: HTTP %s %s", r.status, err or "")
            return OfferError("refused", r.status)
        return OfferClient._common(r, err)
