"""A strict in-process fake of hockey-online's tournament fixture offers (tk-relay-protocol 9.12, hockey-online #2072) and a
stand-in for the clock's relay, for tests/test_cup_auto_link_394.py and tests/test_cup_auto_day_394.py. No network, no thread.

``FakeCupServer.send`` has the signature of ``HoDevice.send`` (method, url, body, headers, timeout) -> HttpAnswer, so the real
OfferClient talks to it. Time is the test's (``now``), so the 60 second rule, the 2 hours, the 10 minutes of an uncollected link
and the limiter run on it. What it does, after 9.12:

* ``POST /api/tk/v1/offers`` ``{"v":1,"cup":{club,slug,fixtureId}}``: exactly these keys, each ``^[a-z0-9-]{1,40}$``; an older
  Worker (``old = True``, hockey-online production 1a446256) answers 400 ``schema`` to any cup body. Unknown tournament or fixture
  409 ``unknown-fixture``; a division that does not connect (u11) 409 ``division-excluded``. 201 ``{offerId, gameUuid, state,
  expiresAt}``: the device's earlier open offer of any game is ``withdrawn`` and a link this device still has for the fixture ends.
* ``GET /api/tk/v1/offers/<id>``: renews the offer (it counts for 60 s after its last poll); ``accepted`` with ``link`` once, then
  ``accepted`` until the link was collected, then 409 ``offer-gone``; ``expired`` after 2 hours or 10 minutes without the collect.
* ``DELETE /api/tk/v1/offers/<id>``: 204 whatever the state; a link of the offer ends as an end of its host.
* Every offer route: 401 for an unknown or revoked token, 404 ``offers-off`` with the switch off, 429 ``rate-limited``
  (``Retry-After: 60``) past 20 requests in 60 s per address, 429 ``device-quota`` past 100 posts in 24 hours.
* The scoresheet: ``ask(fixture)`` is ``POST /games/cup/link``: a link when exactly one offer counts, else ``waiting`` with the
  reason; ``final(fixture)`` marks the fixture final; ``discard(fixture)`` plans it again and ends its link as its host.

The calls of the tournament console (9.13, hockey-online #2084): with ``calls_on`` False (a Worker older than #2084, production
today) ``/api/tk/v1/devices/self/cup-calls`` is 404 ``not-found``; the league route ``/devices/self/calls`` is always 404.
``start(fixture)`` is "Spiel starten" in the console: a call for every enrolled clock whose venue is the rink's (``RINK``), one
per clock (a newer one replaces the older), 15 minutes; a final fixture, one with open teams (``open``) or an unknown one is
refused. ``GET .../cup-calls`` gives ``{"calls": [{callId, cup, division, no, home, away, calledAt, expiresAt}], "pollS",
"serverNow"}`` (``calls_poll_s``, ``calls_body`` replaces the next answer); ``POST .../cup-calls/<callId>`` ``{"v":1,"answer"}``
204 (the same answer again too), 409 ``call-gone`` (expired, replaced, answered otherwise), 404 not a call of this clock;
``answers`` keeps what came.

The results of the small field (9.14, hockey-online #2187; stadionuhr #476), after worker/src/tk/cupResult.ts and
tournament/result-report.ts: with ``results_on`` False (a Worker older than #2187, production today) both routes are 404
``not-found``. The instants are the test's ``rink_ms()`` (epoch ms). ``GET .../cup-result-links``: every U11 game of today (rink time)
in the order of the plan with a code of its own; ``codes_on`` False is ``on`` false without links, ``rotate()`` changes every code,
``no_secret`` is 503. ``POST .../cup-results``: exactly the keys of 9.14.2 or 400 ``schema``; the order of the refusals is the
server's: this very result already 200 ``same``; with ``replaces`` anything but the device's own result at that rev (below 20) 409
``has-result``, then the window; without it ``has-result``, ``has-sheet``, ``too-early`` (5 minutes before the planned end),
``too-late`` (120 minutes after it), ``teams-open``; ``teams-changed``; a shootout exactly for a level game decided by one
(``decidedByShootout``), else 400.
``rows`` holds what is stored ``{fixture: {rev, score, shootout, teams, by}}``; ``console_result`` and ``qr_result`` write as the
organizers and a helper do, ``console_plans`` takes a result back; ``delay_min`` moves the plan; ``teams_now`` sets the teams.

The live score of the small field (9.15, hockey-online #2437; stadionuhr #554), after worker/src/tk/cupLive.ts: with ``live_on`` False
(a Worker older than #2437) ``GET .../cup-live`` is 404 ``not-found``. Any other method is 405 ``method`` with ``Allow: GET``; an
Origin header 403, a body 400 ``schema``, then 401, 404 ``offers-off``, and 429 ``rate-limited`` (``Retry-After: 60``) past 20 polls
in 60 s per address, a limiter of its own (``tk:live:<client>``). ``live`` holds the games in the list now, ``{fixture: [home, away,
rev]}`` (the test is the phones and the server's clock); ``live_switch`` False is ``on`` false without games, and so is a device of
another rink. ``pollS`` is ``live_poll_s`` while a game is listed, else ``live_idle_s``; ``live_body`` is the next answer as it is
(the test vector).

``fail_next = (status, body, headers)`` answers the next offer request so; ``lose_next = True`` processes it and loses the answer.
"""
from __future__ import annotations

import collections
import hashlib
import json
import re
import secrets
import urllib.error
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from stadionuhr.horelay.service import ANSWER_MAX, HttpAnswer, RelayError

KEY = re.compile(r"^[a-z0-9-]{1,40}$")
OFFER_ID = re.compile(r"^[A-Za-z0-9_-]{22}$")
TTL_S, COUNT_S, COLLECT_S = 2 * 3600.0, 60.0, 600.0
RATE_N, RATE_S, QUOTA_N, QUOTA_S = 20, 60.0, 100, 86400.0
CONNECTS = ("u13", "u15", "u20")
PATH = "/api/tk/v1/offers"
CUP_CALLS = "/api/tk/v1/devices/self/cup-calls"
RESULT_LINKS = "/api/tk/v1/devices/self/cup-result-links"
RESULTS = "/api/tk/v1/devices/self/cup-results"
CUP_LIVE = "/api/tk/v1/devices/self/cup-live"
RESULT_END_REV = 20
RINK = "Türkheim - Sieben-Schwaben Stadion"
CALL_TTL_S = 15 * 60.0


def fixture_uuid(club: str, slug: str, fixture_id: str) -> str:
    """9.12.2, written out again here so the clock's own function is checked against an independent copy."""
    h = hashlib.sha256(f"hockeyonline-tk-cup-v1:{club}/{slug}/{fixture_id}".encode()).digest()
    b = bytearray(b"cup-" + h[:12])
    b[6] = (b[6] & 0x0F) | 0x80
    b[8] = (b[8] & 0x3F) | 0x80
    x = b.hex()
    return f"{x[:8]}-{x[8:12]}-{x[12:16]}-{x[16:20]}-{x[20:]}"


class LostAnswer(OSError):
    """The request reached the server and its answer was lost on the way."""


class FakeCupServer:
    def __init__(self, now, *, club: str = "esvt", slug: str = "celticscup2026", fixtures=()):
        self.now = now
        self.old = False
        self.offers_on = True
        self.reachable = True
        self.fail_next: tuple | None = None
        self.lose_next = self.drop_next = False
        self.tournament = (club, slug)
        self.fixtures = set(fixtures)
        self.finals: set[str] = set()
        self.devices: dict[str, dict] = {}         # sha256(token) -> {id, revoked}
        self.offers: dict[str, dict] = {}
        self.links: dict[str, dict] = {}           # link id -> {fixture, device, open, collected}
        self.requests: list[dict] = []             # every request that reached the server: {method, path, body, at, device}
        self.relays: dict[str, object] = {}        # device id -> the clock's FakeClockRelay (told when a link ends)
        self._hits: collections.deque = collections.deque()
        self._posts: dict[str, collections.deque] = {}
        self.calls_on = False
        self.open: set[str] = set()                # fixtures whose teams are still open
        self.calls: dict[str, dict] = {}           # device id -> {callId, fixture, at, state, answer}
        self.calls_body: dict | None = None        # the next cup-calls answer as it is (the test vector)
        self.answers: list[dict] = []              # {callId, fixture, answer, device}
        self.replaced: dict[str, list] = {}        # device id -> its earlier calls
        self.calls_poll_s = 15
        from stadionuhr import cup as _cup        # the console knows the plan: division, number and teams of a call
        self.schedule = {g["id"]: g for g in _cup.bundled()["schedule"]}
        self.call_ttl_s = CALL_TTL_S
        self.plan_of = lambda results: _cup.Plan(_cup.bundled(), results)
        self.results_on = False
        self.rink_ms = lambda: int((1_800_000_000 + self.now()) * 1000)
        self.codes_on, self.no_secret, self.generation, self.delay_min = True, False, 0, 0
        self.rows: dict[str, dict] = {}            # fixture -> {rev, score, shootout, teams, by}; score None: planned again
        self.sheets: set[str] = set()              # fixtures a scoresheet holds
        self.teams_now: dict[str, tuple] = {}      # fixture -> (home, away) where the organizers changed them
        self.links_body: dict | None = None        # the next links answer as it is
        self.taken: list[dict] = []                # every result that was written: {fixture, score, shootout, rev, by}
        self.live_on, self.live_switch = False, True
        self.live: dict[str, list] = {}            # fixture -> [home, away, rev]: the small-field games in the list now (9.15.1)
        self.live_poll_s, self.live_idle_s = 7, 60
        self.live_body: dict | None = None         # the next cup-live answer as it is
        self._live_hits: collections.deque = collections.deque()

    # ---- set-up ------------------------------------------------------------------------------------------------------
    def add_device(self, venue: str = RINK) -> tuple[str, str]:
        token, dev_id = secrets.token_urlsafe(32), secrets.token_urlsafe(16)
        self.devices[hashlib.sha256(token.encode()).hexdigest()] = {"id": dev_id, "revoked": False, "venue": venue}
        return dev_id, token

    def revoke(self, token: str) -> None:
        self.devices[hashlib.sha256(token.encode()).hexdigest()]["revoked"] = True

    # ---- the transport -------------------------------------------------------------------------------------------------
    def send(self, method: str, url: str, body: bytes | None, headers: dict, timeout: float, limit: int = ANSWER_MAX) -> HttpAnswer:
        if not self.reachable:
            raise urllib.error.URLError(ConnectionRefusedError("offline"))      # as urllib raises it: never sent
        path = "/" + url.split("/", 3)[3]
        if self.drop_next:                          # the connection broke before the request was out
            self.drop_next = False
            raise urllib.error.URLError("reset")
        out = self._handle(method, path, body or b"", headers)
        lose, self.lose_next = self.lose_next, False
        if lose:
            raise LostAnswer("answer lost")
        status, obj, extra = out
        raw = b"" if obj is None else json.dumps(obj).encode()
        return HttpAnswer(status, {k.lower(): v for k, v in extra.items()}, raw[:limit + 1])      # cut as urllib's read does

    def _handle(self, method, path, body, headers):
        dev = self._device(headers)
        self.requests.append({"method": method, "path": path, "body": body, "at": self.now(),
                              "device": dev["id"] if dev else None})
        fail, self.fail_next = self.fail_next, None
        if fail is not None:
            return fail if len(fail) == 3 else (*fail, {})
        if path == CUP_LIVE and self.live_on:
            return self._live(dev, method, body, headers)
        if path in (RESULT_LINKS, RESULTS) and self.results_on:
            return self._results(dev, method, path, body, headers)
        if path.startswith(CUP_CALLS) and self.calls_on:
            return self._calls(dev, method, path, body)
        if not path.startswith(PATH):
            return 404, {"error": "not-found"}, {}
        if headers.get("Origin") is not None:
            return 403, {"error": "origin"}, {}
        if dev is None:
            return 401, {"error": "unauthorized"}, {}
        if not self.offers_on:
            return 404, {"error": "offers-off"}, {}
        now = self.now()
        while self._hits and self._hits[0] <= now - RATE_S:
            self._hits.popleft()
        if len(self._hits) >= RATE_N:
            return 429, {"error": "rate-limited"}, {"Retry-After": "60"}
        self._hits.append(now)
        rest = path[len(PATH):]
        if rest == "":
            return self._post(dev, body) if method == "POST" else (405, {"error": "method"}, {})
        oid = rest[1:]
        offer = self.offers.get(oid) if OFFER_ID.match(oid) else None
        if offer is None or offer["device"] != dev["id"]:
            return 404, {"error": "not-found"}, {}
        if method == "GET":
            return self._get(offer)
        if method == "DELETE":
            if offer["state"] == "open":
                offer["state"] = "withdrawn"
            lid = offer.get("link_id")
            if lid and self.links[lid]["open"]:
                self.end_link(lid, "host")
            return 204, None, {}
        return 405, {"error": "method"}, {}

    def _limited(self):
        now = self.now()
        while self._hits and self._hits[0] <= now - RATE_S:
            self._hits.popleft()
        if len(self._hits) >= RATE_N:
            return True
        self._hits.append(now)
        return False

    def _live(self, dev, method, body, headers):
        """9.15: the live score of the small field, read only."""
        if method != "GET":
            return 405, {"error": "method"}, {"Allow": "GET"}
        if headers.get("Origin") is not None:
            return 403, {"error": "origin"}, {}
        if body:
            return 400, {"error": "schema"}, {}
        if dev is None:
            return 401, {"error": "unauthorized"}, {}
        if not self.offers_on:
            return 404, {"error": "offers-off"}, {}
        now = self.now()
        while self._live_hits and self._live_hits[0] <= now - RATE_S:
            self._live_hits.popleft()
        if len(self._live_hits) >= RATE_N:
            return 429, {"error": "rate-limited"}, {"Retry-After": "60"}
        self._live_hits.append(now)
        given, self.live_body = self.live_body, None
        if given is not None:
            return 200, given, {}
        on = self.live_switch and dev["venue"] == RINK
        club, slug = self.tournament
        games = [{"cup": {"club": club, "slug": slug, "fixtureId": fid}, "home": h, "away": a, "rev": rev}
                 for fid, (h, a, rev) in self.live.items()] if on else []
        return 200, {"v": 1, "on": on, "games": games, "pollS": self.live_poll_s if games else self.live_idle_s,
                     "serverNow": self.rink_ms()}, {}

    def lives(self) -> list[dict]:
        """The polls of cup-live that reached the server."""
        return [r for r in self.requests if r["path"] == CUP_LIVE]

    def _calls(self, dev, method, path, body):
        if dev is None:
            return 401, {"error": "unauthorized"}, {}
        if not self.offers_on:
            return 404, {"error": "offers-off"}, {}
        if self._limited():
            return 429, {"error": "rate-limited"}, {"Retry-After": "60"}
        now = self.now()
        call = self.calls.get(dev["id"])
        if call and call["state"] == "open" and now - call["at"] > self.call_ttl_s:
            call["state"] = "expired"
        rest = path[len(CUP_CALLS):]
        if rest == "" and method == "GET":
            given, self.calls_body = self.calls_body, None
            if given is not None:
                return 200, given, {}
            rows = []
            if call and call["state"] == "open":
                g = self.schedule.get(call["fixture"], {})
                rows.append({"callId": call["callId"], "cup": {"club": self.tournament[0], "slug": self.tournament[1],
                                                               "fixtureId": call["fixture"]},
                             "division": call["fixture"].split("-")[0], "no": g.get("no", 1),
                             "home": call.get("home") or (g.get("home") or {}).get("team") or "tbd-1",
                             "away": call.get("away") or (g.get("away") or {}).get("team") or "tbd-2",
                             "calledAt": int(call["at"] * 1000), "expiresAt": int((call["at"] + self.call_ttl_s) * 1000)})
            return 200, {"calls": rows, "pollS": self.calls_poll_s, "serverNow": int(now * 1000)}, {}
        if method == "POST" and rest.startswith("/"):
            try:
                ans = json.loads(body)
            except ValueError:
                return 400, {"error": "schema"}, {}
            if not isinstance(ans, dict) or set(ans) != {"v", "answer"} or ans["v"] != 1 or ans["answer"] not in ("loaded", "declined"):
                return 400, {"error": "schema"}, {}
            mine = next((c for c in [call, *self.replaced.get(dev["id"], [])] if c and c["callId"] == rest[1:]), None)
            if mine is None:
                return 404, {"error": "not-found"}, {}
            if mine["state"] == ans["answer"]:
                return 204, None, {}
            if mine["state"] != "open":
                return 409, {"error": "call-gone"}, {}
            mine["state"] = ans["answer"]
            self.answers.append({"callId": mine["callId"], "fixture": mine["fixture"], "answer": ans["answer"], "device": dev["id"]})
            return 204, None, {}
        return 405, {"error": "method"}, {}

    # ---- results of the small field (9.14) -----------------------------------------------------------------------------
    def _instant(self, day: str, hhmm: str) -> int:
        at = datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=ZoneInfo("Europe/Berlin"))
        return int((at.timestamp() + self.delay_min * 60) * 1000)

    def window(self, fid: str) -> tuple[int, int]:
        end = self._instant(self.schedule[fid]["date"], self.schedule[fid]["end"])
        return end - 5 * 60_000, end + 120 * 60_000

    def code_url(self, fid: str) -> str:
        code = hashlib.sha256(f"code:{self.generation}:{fid}".encode()).hexdigest()[:10].upper()
        return f"https://esvt.hockeyonline.club/celticscup2026/ergebnis/{fid}#{code}"

    def rotate(self) -> None:
        self.generation += 1

    def _teams(self, fid: str) -> tuple:
        row = self.rows.get(fid)
        if row and row["score"] is not None:
            return row["teams"]                    # the teams of a placement game that has a result stay (#2164)
        if fid in self.teams_now:
            return self.teams_now[fid]
        plan = self.plan_of({k: {"status": "final", "score": r["score"], "shootout": r["shootout"], "home": None, "away": None}
                             for k, r in self.rows.items() if r["score"] is not None})
        return plan.team_of(fid, "home"), plan.team_of(fid, "away")

    def _write(self, fid: str, score: dict, shootout: dict | None, by: str) -> int:
        old = self.rows.get(fid)
        rev = (old["rev"] if old else 0) + 1
        self.rows[fid] = {"rev": rev, "score": score, "shootout": shootout, "teams": self._teams(fid), "by": by}
        self.taken.append({"fixture": fid, "score": score, "shootout": shootout, "rev": rev, "by": by})
        return rev

    def console_result(self, fid: str, home: int, away: int) -> None:
        self._write(fid, {"home": home, "away": away}, None, "console")

    def qr_result(self, fid: str, home: int, away: int) -> None:
        self._write(fid, {"home": home, "away": away}, None, "qr")

    def console_plans(self, fid: str) -> None:
        self.rows[fid].update(rev=self.rows[fid]["rev"] + 1, score=None, shootout=None, by="console")

    def _results(self, dev, method, path, raw, headers):
        if headers.get("Origin") is not None:
            return 403, {"error": "origin"}, {}
        if not self.offers_on:
            return 404, {"error": "offers-off"}, {}
        if method != ("GET" if path == RESULT_LINKS else "POST"):
            return 405, {"error": "method"}, {}
        if dev is None:
            return 401, {"error": "unauthorized"}, {}
        if self._limited():
            return 429, {"error": "rate-limited"}, {"Retry-After": "60"}
        now, here = self.rink_ms(), dev["venue"] == RINK
        if path == RESULT_LINKS:
            if self.no_secret:
                return 503, {"error": "unavailable"}, {}
            given, self.links_body = self.links_body, None
            if given is not None:
                return 200, given, {}
            on, today = here and self.codes_on, datetime.fromtimestamp(now / 1000, ZoneInfo("Europe/Berlin")).date().isoformat()
            rows = []
            for g in self.schedule.values() if on else ():
                if g["division"] == "u11" and g["date"] == today:
                    shift = [datetime.fromtimestamp(self._instant(g["date"], g[k]) / 1000, ZoneInfo("Europe/Berlin")).strftime("%H:%M")
                             for k in ("start", "end")]
                    opens, closes = self.window(g["id"])
                    rows.append({"cup": {"club": self.tournament[0], "slug": self.tournament[1], "fixtureId": g["id"]},
                                 "division": "u11", "no": g["no"], "rink": g.get("rink"), "date": g["date"], "start": shift[0],
                                 "end": shift[1], "url": self.code_url(g["id"]), "opensAt": opens, "closesAt": closes,
                                 "final": (self.rows.get(g["id"]) or {}).get("score") is not None})
            return 200, {"v": 1, "on": on, "links": rows, "refreshS": 900, "serverNow": now}, {}
        body = self._result_body(raw)
        if body is None:
            return 400, {"error": "schema"}, {}
        if not here:
            return 403, {"error": "not-at-venue"}, {}
        fid, score, shootout = body["cup"]["fixtureId"], body["score"], body.get("shootout")
        if (body["cup"]["club"], body["cup"]["slug"]) != self.tournament or fid not in self.schedule:
            return 409, {"error": "unknown-fixture"}, {}
        if self.schedule[fid]["division"] != "u11":
            return 409, {"error": "division-excluded"}, {}

        def no(error: str, **more):
            return 409, {"error": error, **more, "serverNow": now}, {}
        row, (opens, closes), by = self.rows.get(fid), self.window(fid), f"clock.{dev['id']}"
        final = row is not None and row["score"] is not None
        stored = {"score": row["score"], **({"shootout": row["shootout"]} if row["shootout"] else {})} if final else None
        teams, same_teams = self._teams(fid), self._teams(fid) == (body["teams"]["home"], body["teams"]["away"])
        if final and same_teams and (row["score"], row["shootout"]) == (score, shootout):
            return 200, {"saved": "same", "result": stored, "rev": row["rev"], "serverNow": now}, {}
        window = no("too-early", opensAt=opens) if now < opens else no("too-late") if now >= closes else None
        if "replaces" in body:
            if not final and fid in self.sheets:
                return no("has-sheet")
            if not (final and row["rev"] == body["replaces"] and row["rev"] < RESULT_END_REV and row["by"] == by and same_teams):
                return no("has-result", result=stored)
            if window:
                return window
        elif final:
            return no("has-result", result=stored)
        elif fid in self.sheets:
            return no("has-sheet")
        elif window:
            return window
        elif None in teams:
            return no("teams-open")
        if not same_teams:
            return no("teams-changed", home=teams[0], away=teams[1])
        level = score["home"] == score["away"]
        placement = self.schedule[fid].get("decidedByShootout") is True     # result-report.ts: fixture.decidedByShootout
        if (shootout is not None) != (placement and level) or (shootout and shootout["home"] == shootout["away"]):
            return 400, {"error": "schema"}, {}
        rev = self._write(fid, score, shootout, by)
        return 200, {"saved": "new", "result": {"score": score, **({"shootout": shootout} if shootout else {})}, "rev": rev,
                     "serverNow": now}, {}

    @staticmethod
    def _result_body(raw):
        """The body of 9.14.2 with exactly its keys, None for anything else."""
        try:
            b = json.loads(raw)
        except ValueError:
            return None

        def pair(v):
            return (isinstance(v, dict) and set(v) == {"home", "away"}
                    and all(type(v[k]) is int and 0 <= v[k] <= 99 for k in v))
        keys = {"v", "cup", "teams", "score"}
        if not isinstance(b, dict) or not keys <= set(b) <= keys | {"shootout", "replaces"} or b["v"] != 1:
            return None
        for key, inner in (("cup", {"club", "slug", "fixtureId"}), ("teams", {"home", "away"})):
            if not (isinstance(b[key], dict) and set(b[key]) == inner and all(isinstance(v, str) and KEY.match(v) for v in b[key].values())):
                return None
        if not pair(b["score"]) or ("shootout" in b and not pair(b["shootout"])):
            return None
        if "replaces" in b and not (type(b["replaces"]) is int and b["replaces"] > 0):
            return None
        return b

    def start(self, fid: str, home: str | None = None, away: str | None = None) -> bool:
        """"Spiel starten" in the console (9.13.1): a call to every enrolled clock of the rink; False when refused."""
        if fid in self.finals or fid in self.open or fid not in self.fixtures:
            return False
        for d in self.devices.values():
            if not d["revoked"] and d["venue"] == RINK:
                old = self.calls.get(d["id"])
                if old is not None:
                    if old["state"] == "open":
                        old["state"] = "replaced"
                    self.replaced.setdefault(d["id"], []).append(old)
                self.calls[d["id"]] = {"callId": secrets.token_urlsafe(16)[:22], "fixture": fid, "at": self.now(),
                                       "state": "open", "home": home, "away": away}
        return True

    def _device(self, headers):
        m = re.fullmatch(r"Bearer (\S+)", headers.get("Authorization", ""))
        dev = self.devices.get(hashlib.sha256(m.group(1).encode()).hexdigest()) if m else None
        return None if dev is None or dev["revoked"] else dev

    def _post(self, dev, raw):
        try:
            body = json.loads(raw)
        except ValueError:
            return 400, {"error": "schema"}, {}
        cup = body.get("cup") if isinstance(body, dict) else None
        if (self.old or not isinstance(body, dict) or set(body) != {"v", "cup"} or body["v"] != 1 or not isinstance(cup, dict)
                or set(cup) != {"club", "slug", "fixtureId"}
                or not all(isinstance(v, str) and KEY.match(v) for v in cup.values())):
            return 400, {"error": "schema"}, {}
        now = self.now()
        q = self._posts.setdefault(dev["id"], collections.deque())
        while q and q[0] <= now - QUOTA_S:
            q.popleft()
        if len(q) >= QUOTA_N:
            return 429, {"error": "device-quota"}, {}
        q.append(now)
        fid = cup["fixtureId"]
        if (cup["club"], cup["slug"]) != self.tournament or fid not in self.fixtures:
            return 409, {"error": "unknown-fixture"}, {}
        if fid.split("-")[0] not in CONNECTS:
            return 409, {"error": "division-excluded"}, {}
        for o in self.offers.values():
            if o["device"] == dev["id"] and o["state"] == "open":
                o["state"] = "withdrawn"
        for lid, ln in list(self.links.items()):          # a clock that offers has lost its link for the fixture
            if ln["open"] and ln["device"] == dev["id"] and ln["fixture"] == fid:
                self.end_link(lid, "host")
        oid = secrets.token_urlsafe(16)[:22]
        self.offers[oid] = {"id": oid, "device": dev["id"], "fixture": fid, "state": "open", "posted": now, "polled": now,
                            "link_id": None, "accepted_at": None}
        exp = datetime.fromtimestamp(1_800_000_000 + now + TTL_S, timezone.utc).isoformat().replace("+00:00", "Z")
        return 201, {"offerId": oid, "gameUuid": fixture_uuid(*self.tournament, fid), "state": "open", "expiresAt": exp}, {}

    def _get(self, offer):
        now = self.now()
        offer["polled"] = now
        if offer["state"] == "open" and now - offer["posted"] > TTL_S:
            offer["state"] = "expired"
        if offer["state"] == "accepted":
            ln = self.links[offer["link_id"]]
            if not ln["collected"] and now - offer["accepted_at"] > COLLECT_S:
                offer["state"] = "expired"
                self.links[offer["link_id"]]["open"] = False
                return 200, {"state": "expired"}, {}
            if ln["collected"] or not ln["open"]:
                return 409, {"error": "offer-gone"}, {}
            ln["collected"] = True
            return 200, {"state": "accepted", "link": {"linkId": offer["link_id"], "piToken": ln["token"],
                                                       "wsPath": f"/api/tk/v1/links/{offer['link_id']}/ws",
                                                       "serverNow": int(now * 1000)}}, {}
        return 200, {"state": offer["state"]}, {}

    # ---- the scoresheet ----------------------------------------------------------------------------------------------
    def counting(self, fid: str) -> list[dict]:
        now = self.now()
        live = {d["id"] for d in self.devices.values() if not d["revoked"]}
        return [o for o in self.offers.values() if o["fixture"] == fid and o["state"] == "open" and o["device"] in live
                and now - o["polled"] <= COUNT_S and now - o["posted"] <= TTL_S]

    def ask(self, fid: str) -> dict:
        """The scoresheet of ``fid`` asks for its link (9.12.4)."""
        for lid, ln in self.links.items():
            if ln["open"] and ln["fixture"] == fid:
                return {"state": "linked", "linkId": lid}
        if fid in self.finals:
            return {"state": "waiting", "reason": "final"}
        offers = self.counting(fid)
        if not offers:
            return {"state": "waiting", "reason": "no-offer"}
        if len(offers) > 1:
            return {"state": "waiting", "reason": "several-offers"}
        o = offers[0]
        lid = secrets.token_urlsafe(16)[:22]
        self.links[lid] = {"fixture": fid, "device": o["device"], "open": True, "collected": False,
                           "token": secrets.token_urlsafe(32)[:43]}
        o.update(state="accepted", link_id=lid, accepted_at=self.now())
        return {"state": "linked", "linkId": lid}

    def link_of(self, fid: str) -> str | None:
        return next((lid for lid, ln in self.links.items() if ln["open"] and ln["fixture"] == fid), None)

    def end_link(self, lid: str, by: str) -> None:
        ln = self.links[lid]
        if not ln["open"]:
            return
        ln["open"] = False
        relay = self.relays.get(ln["device"])
        if relay is not None:
            relay.told_end(lid, by)

    def final(self, fid: str) -> None:
        self.finals.add(fid)
        lid = self.link_of(fid)
        if lid:
            relay = self.relays.get(self.links[lid]["device"])
            if relay is not None:
                relay.told_mode(lid, "final")

    def discard(self, fid: str) -> None:
        """A test run thrown away (hockey-online #2073): the fixture is planned again and the link ends as its host."""
        self.finals.discard(fid)
        lid = self.link_of(fid)
        if lid:
            self.end_link(lid, "host")

    def window_max(self, device: str | None = None, span: float = RATE_S) -> int:
        """The most offer requests in any ``span`` seconds (of one device, or of the address)."""
        at = [r["at"] for r in self.requests if device is None or r["device"] == device]
        return max((sum(1 for b in at if a <= b < a + span) for a in at), default=0)


class _Outbox:
    def __init__(self):
        self.host_mode = None
        self.rows: list[dict] = []

    def get(self, key):
        return self.host_mode if key == "host_mode" else None

    def entries(self) -> list[dict]:
        return [dict(r) for r in self.rows]


class FakeClockRelay:
    """What CupOffers uses of HoRelay (stadionuhr/horelay/service.py): the link record, ``occupied``, the outbox's ``host_mode``
    and entries, ``last_end``, ``adopt_link``, ``end_stray``, ``unpair`` and ``on_pair``. ``online`` False: an end waits."""

    def __init__(self, server: FakeCupServer | None = None, device: str | None = None):
        self.server, self.device = server, device
        if server is not None and device is not None:
            server.relays[device] = self
        self.rec: dict | None = None
        self.outbox = _Outbox()
        self.ended: dict | None = None
        self.online = True
        self.parked = False
        self.on_pair: list = []
        self.adopted: list[str] = []
        self.strays: list[str] = []
        self.sent: list[tuple[str, dict]] = []    # (link id, entry) of what went out on a link

    # ---- HoRelay's interface -----------------------------------------------------------------------------------------
    def link(self) -> dict | None:
        return dict(self.rec) if self.rec else None

    @property
    def paired(self) -> bool:
        return self.rec is not None

    @property
    def occupied(self) -> bool:
        return self.rec is not None and not self.parked

    def last_end(self) -> dict | None:
        return dict(self.ended) if self.ended else None

    def adopt_link(self, answer, base=None, *, still=None):
        if self.rec is not None and not self.parked:
            raise RelayError("already_paired", "paired", 409)
        lid = answer["linkId"]
        ending = still is not None and not still()
        self.rec, self.parked = {"link_id": lid, "token": answer["piToken"], **({"ending": True} if ending else {})}, False
        self.outbox, self.ended = _Outbox(), None
        self.adopted.append(lid)
        if ending:
            self._try_end()
        return {}

    def end_stray(self, answer, base=None) -> bool:
        self.strays.append(answer["linkId"])
        if self.server is not None:
            self.server.end_link(answer["linkId"], "pi")
        return True

    def unpair(self, wait_s: float = 5.0) -> dict:
        if self.rec is not None:
            self.rec["ending"] = True
            self._try_end()
        return {}

    # ---- the test's side ---------------------------------------------------------------------------------------------
    def _try_end(self) -> None:
        if self.rec is None or not self.rec.get("ending") or not self.online:
            return
        lid = self.rec["link_id"]
        if self.server is not None:
            self.server.links.get(lid, {})["open"] = False
        self.rec, self.ended = None, {"reason": "ended-pi"}

    def go_online(self) -> None:
        self.online = True
        self._try_end()

    def told_end(self, lid: str, by: str) -> None:
        if self.rec is not None and self.rec["link_id"] == lid:
            self.rec, self.ended = None, {"reason": f"ended-{by}"}

    def told_mode(self, lid: str, mode: str) -> None:
        if self.rec is not None and self.rec["link_id"] == lid:
            self.outbox.host_mode = mode

    def pair_code(self) -> None:
        self.rec, self.parked = {"link_id": secrets.token_urlsafe(16)[:22], "token": "t" * 43}, False
        self.outbox, self.ended = _Outbox(), None
        for fn in self.on_pair:
            fn()

    def entry(self, state: str = "queued", **body) -> dict:
        row = {"id": f"suj_{len(self.outbox.rows):022d}", "state": state, "body": body}
        self.outbox.rows.append(row)
        return row

    def settle(self) -> None:
        for r in self.outbox.rows:
            if r["state"] in ("queued", "held", "stored", "waiting"):
                r["state"] = "applied"
                self.sent.append((self.rec["link_id"] if self.rec else "", r))
