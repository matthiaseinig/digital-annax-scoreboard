"""A strict fake hockey-online for the tests. Nothing here touches the network.

``FakeHo`` is the transport of stadionuhr/ho/client.py: it answers only the public read routes P1 uses, with the path
and query rules of hockey-online's live API: a public id of 22 characters, a
lower- or upper-case uuid (optional ``divisionId``), schedule queries teamId/from/to only, logos /logos/team/<id>.png. Anything else is 404 (or 400
for a bad query), like the real Worker. ETags are weak hashes of the body; If-None-Match with the current one is 304.
``fail`` scripts the next answers (429 with Retry-After, 503, a timeout). Every request is recorded in ``calls``.
"""
from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import parse_qsl, urlsplit

from stadionuhr.ho.client import HoError, HoResp
from tests.hd_fakes import red_on_white

BASE = "https://my.hockeyonline.app"
PUBLIC_ID = "AbCdEfGhIjKlMnOpQrStUv"
GAME_UUID = "0f8fad5b-d9cb-469f-a165-70867728950e"
_PID = re.compile(r"^/api/live/v1/([A-Za-z0-9_-]{22})$")
_GAME = re.compile(r"^/api/hd/v1/games/([0-9a-fA-F-]{36})$")
_SCHED = re.compile(r"^/api/hd/v1/divisions/([1-9][0-9]{0,8})/schedule$")
_LOGO = re.compile(r"^/logos/team/([1-9][0-9]{0,8})\.png$")


def player(pid, first, last, jersey):
    return {"id": pid, "firstName": first, "lastName": last, "jersey": jersey}


def snapshot(*, phase="pre-game", home=None, away=None, goals=(), penalties=(), goalies=(), guid=None,
             intermission=None, seq=1):
    snap = {"v": 1, "seq": seq, "gameId": "g1", "sentAt": 1, "lagSeconds": 0, "stream": None, "jerseyOnly": False,
            "home": home or {"name": "EV Nordstadt", "short": "NORD", "bg": "#c8102e", "fg": "#ffffff",
                             "colorsChosen": True, "logo": "/logos/team/11.png"},
            "away": away or {"name": "EC Südhafen", "short": "ECS", "bg": "#0b2a5b", "fg": "#ffffff",
                             "colorsChosen": True, "logo": "/logos/team/12.png"},
            "score": {"home": 0, "away": 0}, "phase": phase, "period": None, "periodSeconds": 1200, "periods": 3,
            "clock": {"running": False, "at": 0, "wallMs": 0, "periodEnd": None}, "strength": {"home": 5, "away": 5},
            "runningPenalties": [], "goals": list(goals), "penalties": list(penalties), "goalieChanges": list(goalies)}
    if guid:
        snap["gameGuid"] = guid
    if intermission:
        snap["intermission"] = intermission
    return {"snapshot": snap, "receivedAt": 1, "serverNow": 2, "streamSource": None}


def team_ref(tid, name, short):
    return {"id": tid, "name": name, "shortName": short, "logo": f"/logos/team/{tid}.png"}


def report(*, state="scheduled", kind="report", home=None, away=None, skaters_home=None, goals=(), date="2026-11-23"):
    header = {"id": GAME_UUID, "divisionId": 5, "divisionName": "Bayernliga", "gameName": "3034", "date": date,
              "time": "19:30", "venue": "Eisstadion Nordstadt", "home": home or team_ref(11, "EV Nordstadt", "NOR"),
              "away": away or team_ref(12, "EC Südhafen", "ECS"), "homeScore": None, "awayScore": None, "state": state,
              "status": 0, "extendedStatus": None, "extendedStatusText": None, "overtime": False, "shootout": False,
              "attendance": None, "startedAt": None, "endedAt": None, "liveTime": None, "livePeriod": None,
              "setup": {"periods": 3, "periodSeconds": 1200, "overtimes": 1, "overtimeSeconds": 300, "shootoutShots": 5},
              "referees": [], "linesmen": []}
    if kind == "pregame":
        return {"kind": "pregame", "header": header, "home": {}, "away": {}}
    skaters = skaters_home if skaters_home is not None else [
        {**player(1, "Max", "Huber", 19), "position": "F", "line": 1, "starting": True},
        {**player(2, "Tom", "Lang", 7), "position": "D", "line": 1, "starting": True}]
    return {"kind": "report", "header": header, "periodStats": [], "goals": list(goals), "penalties": [],
            "goalieChanges": [],
            "lineups": {"home": {"skaters": skaters, "goalies": [{**player(3, "Jan", "Müller", 30), "starting": True}]},
                        "away": {"skaters": [{**player(4, "Ole", "Bauer", 44), "position": "F"}],
                                 "goalies": [{**player(5, "Kai", "Weber", 1)}]}},
            "teamStats": {}, "situations": [], "shots": []}


def schedule_rows(*games):
    return {"divisionId": 5, "containsLiveGames": False, "games": list(games)}


def schedule_game(uuid=GAME_UUID, *, time="19:30", state="scheduled"):
    return {"id": uuid, "divisionId": 5, "divisionName": "Bayernliga", "leagueName": "Bayernliga", "gameName": "3034",
            "gameDay": 1, "date": "2026-11-23", "time": time, "startUtc": 1795458600000, "venue": "Eisstadion Nordstadt",
            "home": team_ref(11, "EV Nordstadt", "NOR"), "away": team_ref(12, "EC Südhafen", "ECS"),
            "homeScore": None, "awayScore": None, "state": state, "status": 0, "extendedStatus": None,
            "infoText": None, "overtime": False, "shootout": False, "liveTime": None, "periodScores": []}


class FakeHo:
    def __init__(self):
        self.live: dict[str, object] = {}          # public id -> live answer (absent: 404, not published)
        self.games: dict[str, object] = {}         # uuid -> HockeyData game
        self.schedules: dict[int, object] = {}
        self.logos: dict[int, bytes] = {11: red_on_white(), 12: red_on_white(24, 24)}
        self.calls: list[tuple[str, dict]] = []
        self.fail: list[object] = []                # next answers: an HoResp, or "timeout"

    @staticmethod
    def _etag(body: bytes) -> str:
        return 'W/"' + hashlib.sha256(body).hexdigest()[:16] + '"'

    def _json(self, payload, headers) -> HoResp:
        body = json.dumps(payload).encode()
        tag = self._etag(body)
        if headers.get("If-None-Match") == tag:
            return HoResp(304, tag, None, b"")
        return HoResp(200, tag, None, body)

    def __call__(self, url, headers=None, max_bytes=0):
        headers = headers or {}
        self.calls.append((url, dict(headers)))
        parts = urlsplit(url)
        assert f"{parts.scheme}://{parts.netloc}" == BASE, url          # only the configured host, never another
        if self.fail:
            nxt = self.fail.pop(0)
            if nxt == "timeout":
                raise HoError("offline", "HockeyOnline nicht erreichbar")
            return nxt
        path, query = parts.path, dict(parse_qsl(parts.query, keep_blank_values=True))
        if m := _PID.match(path):
            if query:
                return HoResp(404, None, None, b"")
            return self._json(self.live[m.group(1)], headers) if m.group(1) in self.live else HoResp(404, None, None, b"")
        if m := _GAME.match(path):
            uuid = m.group(1).lower()
            if set(query) - {"divisionId"} or not query.get("divisionId", "1").isdigit():
                return HoResp(400, None, None, b"")
            if uuid not in self.games:
                return HoResp(404, None, None, b"")
            return self._json(self.games[uuid], headers)
        if m := _SCHED.match(path):
            if set(query) - {"teamId", "from", "to"} or any(v == "" for v in query.values()):
                return HoResp(400, None, None, b"")
            div = int(m.group(1))
            return self._json(self.schedules.get(div, schedule_rows()), headers)
        if m := _LOGO.match(path):
            data = self.logos.get(int(m.group(1)))
            if not data:
                return HoResp(404, None, None, b"")
            tag = self._etag(data)                 # the logo route sends an ETag and answers If-None-Match with 304
            return HoResp(304, tag, None, b"") if headers.get("If-None-Match") == tag else HoResp(200, tag, None, data)
        return HoResp(404, None, None, b"")

    def count(self, part: str) -> int:
        return sum(1 for u, _ in self.calls if part in u)
