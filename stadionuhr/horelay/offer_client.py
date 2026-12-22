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
_CUP_REFUSALS = {"unknown-fixture": "unknown_fixture", "division-excluded": "division_excluded"}


class OfferError(Exception):
    def __init__(self, code: str, status: int = 0, retry_after: float | None = None):
        super().__init__(code)
        self.code, self.status, self.retry_after = code, status, retry_after


def _json(raw: bytes) -> object:
    if len(raw) > ANSWER_MAX:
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


class OfferClient:
    def __init__(self, device: HoDevice):
        self.device = device

    def _call(self, method: str, path: str, body: bytes | None = None):
        cred = self.device.credentials()
        if cred is None:
            raise OfferError("not_enrolled")
        base, token = cred
        try:
            return self.device.send(method, base + path, body, {"Authorization": f"Bearer {token}"}, TIMEOUT_S)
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
