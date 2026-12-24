"""A strict local fake of hockey-online's device offer routes over real HTTP on 127.0.0.1 (port 0), after hockey-online's
worker/src/tk/offers.ts and tk-relay-protocol sections 9.4 to 9.9 (PR #1883). No real network.

* ``POST /api/tk/v1/offers`` ``{v:1, gameUuid}``: Origin header 403 ``origin``; a bad bearer 401; another key or a bad uuid
  400 ``schema``; the game is verified once (``games``: uuid -> {venue, start_ms, state}) after 9.4a: unknown 409
  ``not-verifiable``, venue not the device's 409 ``not-at-venue``, outside 90 minutes before the start until final (and
  a scheduled game 4 hours past its start) 409 ``not-in-window``; 201 ``{offerId, gameUuid, state:"open", expiresAt}``
  (the device's older open offer becomes ``withdrawn``).
* ``GET /api/tk/v1/offers/<id>``: 200 ``{state}`` and, for an accepted offer the first time, ``link`` (the link of
  ``relay.create_link`` when a FakeRelay is given, with a pi token its sockets accept); a repeat within 30 s answers
  ``{state: "accepted"}``, later 409 ``offer-gone``. Another device's or an unknown offer 404 ``not-found``.
* ``DELETE /api/tk/v1/offers/<id>``: 204; an open offer becomes ``withdrawn``.
* ``fields = True`` (hockey-online D156, protocol 9.11, #1939; off by default: today's host answers 400 ``schema`` to a body
  with ``field``): ``field`` ("A", "B", "C") is taken, every answer names it (null for none), one open offer per device and
  field (none counts as A) and one per device and game.
* ``GET /api/tk/v1/devices/self/calls`` (hockey-online 9.12 "Calls", #382; off by default like a host without the route: 404
  ``not-found``): with ``calls_on = True`` 200 ``{calls, pollS}`` from ``calls`` (rows ``{gameUuid, field, seenAt}``, set with
  ``set_calls``) and ``poll_s``; Origin 403, a bad bearer 401, ``offers = False`` 404 ``offers-off``. ``calls_fail_next =
  (status, body)`` answers the next one so. These requests are kept in ``call_requests``, never in ``requests`` and they
  never use ``fail_next``, so the offer tests count the offer routes only.
* ``offers = False``: 404 ``offers-off`` before anything else. ``fail_next = (status, body, headers)``: the next request
  gets that answer. ``hold_link = True``: an accepted offer answers ``{state: "accepted"}`` without the link (not collected)
  until it is set back. ``drop_next = True``: the next request is processed and its answer is lost.
Host side for the tests: ``accept``, ``decline``, ``expire``, ``age_collect``. Everything received is kept in ``requests``.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
import unicodedata
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = re.compile(r"^[A-Za-z0-9_-]{43}$")
OFFER_ID = re.compile(r"^[A-Za-z0-9_-]{22}$")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
STUCK_S = 30.0
TTL_S = 2 * 3600.0
CALLS_PATH = "/api/tk/v1/devices/self/calls"


def fold(text: str) -> str:
    t = unicodedata.normalize("NFKD", text)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower().replace("ß", "ss")
    return " ".join(re.sub(r"[\W_]+", " ", t).split())


class FakeOffers:
    def __init__(self, relay=None):
        self.relay = relay
        self.offers_on = True
        self.fields = False                      # D156: field in the offer (today's host: False)
        self.fail_next: tuple[int, bytes, dict] | None = None
        self.drop_next = False
        self.hold_link = False                   # accepted, the link follows
        self.devices: dict[str, dict] = {}       # sha256(token) -> {id, venues, revoked}
        self.games: dict[str, dict] = {}         # uuid -> {venue, start_ms, state}
        self.offers: dict[str, dict] = {}        # offer id -> row
        self.requests: list[dict] = []
        self.calls_on = False                    # the route exists (today's host: 404 ``not-found``)
        self.calls: list[dict] = []
        self.poll_s = 20
        self.calls_fail_next: tuple[int, dict] | None = None
        self.call_requests: list[dict] = []
        self.cup_call_requests: list[dict] = []  # the console's calls of a cup (9.13, #394 AC21): a host without them, 404
        self.pi_tokens: list[str] = []           # every pi token it issued
        self._lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self, status, body=None, headers=None):
                raw = b"" if body is None else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Cache-Control", "no-store")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                if body is not None:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self, method):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                if self.path.split("?")[0].startswith("/api/tk/v1/devices/self/cup-calls"):
                    with fake._lock:
                        fake.cup_call_requests.append({"method": method, "path": self.path})
                    return self._answer(404, {"error": "not-found"})
                if self.path.split("?")[0] == CALLS_PATH:
                    with fake._lock:
                        fake.call_requests.append({"method": method, "path": self.path, "headers": dict(self.headers)})
                    return self._answer(*fake._calls_route(method, self.headers))
                with fake._lock:
                    fake.requests.append({"method": method, "path": self.path, "headers": dict(self.headers),
                                          "body": body})
                    fail, fake.fail_next = fake.fail_next, None
                if fail is not None:
                    status, raw, headers = fail
                    self.send_response(status)
                    for k, v in headers.items():
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                if not fake.offers_on:
                    return self._answer(404, {"error": "offers-off"})
                out = fake._route(method, self.path, self.headers, body)
                with fake._lock:
                    drop, fake.drop_next = fake.drop_next, False
                if drop:
                    self.close_connection = True
                    self.connection.close()
                    return
                return self._answer(*out)

            def do_POST(self):
                self._handle("POST")

            def do_GET(self):
                self._handle("GET")

            def do_DELETE(self):
                self._handle("DELETE")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    # ---- owner and host side for the tests ---------------------------------------------------------------------------
    def add_device(self, venues=("Eisstadion Türkheim",)) -> tuple[str, str]:
        """(deviceId, deviceToken) of a provisioned device (the enrollment is tests/ho_device_fakes.py's business)."""
        token, dev_id = secrets.token_urlsafe(32), secrets.token_urlsafe(16)
        with self._lock:
            self.devices[hashlib.sha256(token.encode()).hexdigest()] = {"id": dev_id, "venues": list(venues),
                                                                       "revoked": False}
        return dev_id, token

    def revoke(self, token: str) -> None:
        with self._lock:
            self.devices[hashlib.sha256(token.encode()).hexdigest()]["revoked"] = True

    def add_game(self, uuid: str, *, venue="Eisstadion Türkheim", start_ms: int, state="scheduled") -> None:
        self.games[uuid] = {"venue": venue, "start_ms": start_ms, "state": state}

    def set_calls(self, *uuids, field=None, seen_ms: int | None = None) -> None:
        """The games a scorekeeper has open (``field``: one value for all, or a list as long as ``uuids``)."""
        fields = field if isinstance(field, list) else [field] * len(uuids)
        seen = int(time.time() * 1000) - 1000 if seen_ms is None else seen_ms
        with self._lock:
            self.calls = [{"gameUuid": u, "field": f, "seenAt": seen} for u, f in zip(uuids, fields)]

    def _calls_route(self, method, headers):
        if method != "GET":
            return 405, {"error": "method"}, {"Allow": "GET"}
        if headers.get("Origin") is not None:
            return 403, {"error": "origin"}
        if self._device(headers) is None:
            return 401, {"error": "unauthorized"}
        with self._lock:
            fail, self.calls_fail_next = self.calls_fail_next, None
        if fail is not None:
            return fail[0], fail[1]
        if not self.calls_on:
            return 404, {"error": "not-found"}
        if not self.offers_on:
            return 404, {"error": "offers-off"}
        with self._lock:
            return 200, {"calls": list(self.calls), "pollS": self.poll_s}

    def open_offers(self) -> list[dict]:
        with self._lock:
            return [o for o in self.offers.values() if o["state"] == "open"]

    def last(self) -> dict:
        with self._lock:
            return list(self.offers.values())[-1]

    def accept(self, offer_id: str | None = None) -> str:
        """The scorekeeper's accept: the link is made, the other open offers of the game are taken. Returns the link id."""
        with self._lock:
            offer = self.offers[offer_id] if offer_id else [o for o in self.offers.values() if o["state"] == "open"][-1]
            assert offer["state"] == "open"
            if self.relay is not None:
                link_id, _code = self.relay.create_link()
            else:
                link_id = secrets.token_urlsafe(16)[:22]
            offer.update(state="accepted", link_id=link_id, accepted_at=time.time(), collected_at=None)
            for o in self.offers.values():
                if o is not offer and o["uuid"] == offer["uuid"] and o["state"] == "open":
                    o["state"] = "taken"
            return link_id

    def decline(self, offer_id: str | None = None) -> None:
        with self._lock:
            offer = self.offers[offer_id] if offer_id else [o for o in self.offers.values() if o["state"] == "open"][-1]
            offer["state"] = "declined"

    def expire(self, offer_id: str | None = None) -> None:
        with self._lock:
            offer = self.offers[offer_id] if offer_id else list(self.offers.values())[-1]
            offer["expires"] = time.time() - 1

    def age_collect(self, seconds: float = STUCK_S + 1) -> None:
        with self._lock:
            for o in self.offers.values():
                if o.get("collected_at"):
                    o["collected_at"] -= seconds

    def posts(self) -> list[dict]:
        return [r for r in self.requests if r["method"] == "POST"]

    # ---- routes ---------------------------------------------------------------------------------------------------------
    def _device(self, headers):
        m = re.fullmatch(r"Bearer (\S+)", headers.get("Authorization", ""))
        if not m or not TOKEN.match(m.group(1)):
            return None
        with self._lock:
            dev = self.devices.get(hashlib.sha256(m.group(1).encode()).hexdigest())
        return None if dev is None or dev["revoked"] else dev

    def _route(self, method, path, headers, body):
        if not path.startswith("/api/tk/v1/offers"):
            return 404, {"error": "not-found"}
        if headers.get("Origin") is not None:
            return 403, {"error": "origin"}
        dev = self._device(headers)
        if dev is None:
            return 401, {"error": "unauthorized"}
        rest = path[len("/api/tk/v1/offers"):]
        if rest == "":
            if method != "POST":
                return 405, {"error": "method"}, {"Allow": "POST"}
            return self._post(dev, headers, body)
        m = re.fullmatch(r"/([^/]+)", rest)
        if not m or not OFFER_ID.match(m.group(1)):
            return 404, {"error": "not-found"}
        with self._lock:
            offer = self.offers.get(m.group(1))
            if offer is None or offer["device"] != dev["id"]:
                return 404, {"error": "not-found"}
            if method == "GET":
                return self._get(offer)
            if method == "DELETE":
                if offer["state"] == "open":
                    offer["state"] = "withdrawn"
                return 204, None
        return 405, {"error": "method"}, {"Allow": "GET, DELETE"}

    def _post(self, dev, headers, raw):
        if (headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return 415, {"error": "media"}
        if len(raw) > 1024:
            return 413, {"error": "too-large"}
        try:
            body = json.loads(raw)
        except ValueError:
            return 400, {"error": "schema"}
        keys = {"v", "gameUuid", "field"} if self.fields else {"v", "gameUuid"}
        if (not isinstance(body, dict) or body.get("v") != 1 or set(body) - keys
                or not isinstance(body.get("gameUuid"), str) or not UUID.match(body["gameUuid"].lower())
                or ("field" in body and body["field"] not in ("A", "B", "C"))):
            return 400, {"error": "schema"}
        field = body.get("field")
        uuid = body["gameUuid"].lower()
        game = self.games.get(uuid)
        now = time.time()
        if game is None or game["state"] == "unknown":
            return 409, {"error": "not-verifiable"}
        if fold(game["venue"]) not in {fold(v) for v in dev["venues"]}:
            return 409, {"error": "not-at-venue"}
        start = game["start_ms"] / 1000
        if (now < start - 90 * 60 or game["state"] == "final"
                or (game["state"] == "scheduled" and now > start + 4 * 3600)):
            return 409, {"error": "not-in-window"}
        offer_id = secrets.token_urlsafe(16)[:22]
        with self._lock:
            for o in self.offers.values():
                if o["device"] == dev["id"] and o["state"] == "open" and (
                        not self.fields or (o.get("field") or "A") == (field or "A") or o["uuid"] == uuid):
                    o["state"] = "withdrawn"
            self.offers[offer_id] = {"id": offer_id, "device": dev["id"], "uuid": uuid, "state": "open",
                                     "expires": now + TTL_S, "link_id": None, "collected_at": None, "field": field}
        exp = datetime.fromtimestamp(now + TTL_S, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        out = {"offerId": offer_id, "gameUuid": uuid, "state": "open", "expiresAt": exp}
        return 201, ({**out, "field": field} if self.fields else out)

    def _get(self, offer):
        now = time.time()
        if offer["state"] == "open" and offer["expires"] <= now:
            offer["state"] = "expired"
        extra = {"field": offer.get("field")} if self.fields else {}
        if offer["state"] != "accepted" or (self.hold_link and offer["collected_at"] is None):
            return 200, {"state": offer["state"], **extra}
        if offer["collected_at"] is not None:
            if now - offer["collected_at"] < STUCK_S:
                return 200, {"state": "accepted", **extra}
            return 409, {"error": "offer-gone"}
        offer["collected_at"] = now
        pi_token = secrets.token_urlsafe(32)[:43]
        self.pi_tokens.append(pi_token)
        if self.relay is not None:
            self.relay.rooms[offer["link_id"]].pi_hash = hashlib.sha256(pi_token.encode()).hexdigest()
        link_id = offer["link_id"]
        return 200, {"state": "accepted", **extra, "link": {"linkId": link_id, "piToken": pi_token,
                                                    "wsPath": f"/api/tk/v1/links/{link_id}/ws",
                                                    "serverNow": int(now * 1000)}}
