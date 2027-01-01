"""HTTP API of the hockey-online link, P1 read only. Operator routes:

* ``GET /api/ho``: the link status (``state.ho`` too) and the game copy (teams, lineups, hockey-online's rows);
* ``POST /api/ho/game`` ``{"ref": "<public id, uuid or link>", "test": false}``: link the game for reading (one read now;
  404 ``not_found``, 502/503 when hockey-online cannot be read: nothing changes, a running test or practice game keeps
  running); the sides take its teams. A real game ends a running test only after its read worked;
* ``DELETE /api/ho/game``: end the link (the game copy stays for 7 days);
* ``POST /api/ho/refresh``: "Aktualisieren", every read again, library and sides;
* ``GET /api/ho/games``: today's games at the venue setting ("Spielort", stadionuhr/ho/venue.py) across the watched
  leagues, cached per day (one conditional request per league per 15 minutes), with an ETag (304 on If-None-Match), for
  the connect sheet's "Heute in <Ort>"; ``GET /api/ho/venue`` the setting, ``POST /api/ho/venue`` ``{"venue", "leagues":
  [{"id", "label"}]}`` sets it (PIN-unlocked admin area, same origin);
* ``GET /api/ho/schedule?division=<id>&team=<id>``: today's games of a league (one request) for "Spiel aus Liste";
* ``GET /api/roster/{side}``: the side's lineup from the game copy (empty without a link);
* ``POST /api/teams/{club_id}/field-from-ho`` ``{"field": "short|crest|color_home|color_away"}``: "HockeyOnline-Wert
  uebernehmen", the field is no longer "manuell geaendert"; a linked game fills it at once.

Failures answer ``{"detail": {"code", "message"}}`` (German message) like api_eisplan.py.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from .auth import Auth
from .eisplan.parse import TZ
from .ho import parse
from .ho import venue as hovenue
from .ho.client import HoError
from .ho.service import HoService

_STATUS = {"not_found": 404, "league_gone": 404, "not_linked": 409, "busy": 503, "offline": 503, "server": 502, "bad_answer": 502,
           "not_allowed": 502}


class LinkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str = Field(min_length=1, max_length=300)
    test: bool = False


class LeagueBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int = Field(ge=1, le=999_999_999)
    label: str = Field("", max_length=80)


class VenueBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    venue: str = Field("", max_length=hovenue.VENUE_MAX)
    leagues: list[LeagueBody] = Field(default_factory=list, max_length=hovenue.MAX_LEAGUES)


class FieldBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str = Field(pattern=r"^(short|crest|color_home|color_away)$")


def ho_problem(err: HoError) -> HTTPException:
    headers = {"Retry-After": str(int(err.retry_after) + 1)} if err.retry_after else None
    return HTTPException(_STATUS.get(err.code, 502), {"code": err.code, "message": err.message}, headers=headers)


def install(app: FastAPI, svc: HoService, auth: Auth, *, state, library=None, on_test_link=None,
            before_link=None, on_read=None, config=None, todays=None, relay_roster=None) -> None:
    """``before_link(test)``: before any read (may refuse with an HTTPException); ``on_read(test, copy)``: once the read
    worked and before the link is applied (a real game ends a running test game there; may refuse too)."""
    deps = [Depends(auth.require_operator)]

    @app.get("/api/ho", dependencies=deps)
    def ho_get():
        return {"status": svc.status(), "game": svc.game()}

    @app.post("/api/ho/game", dependencies=deps)
    async def ho_link(body: LinkBody):
        try:
            ref = parse.parse_ref(body.ref)
        except ValueError as e:
            raise HTTPException(422, {"code": "bad_ref", "message": "Kein HockeyOnline-Spiel erkannt: Code, Link oder "
                                      "Spiel-ID eingeben."}) from e
        if before_link is not None:
            await run_in_threadpool(before_link, body.test)
        after_read = (lambda copy: on_read(body.test, copy)) if on_read is not None else None
        try:            # hockey-online is read first: a read that fails changes nothing (a running test keeps running)
            await run_in_threadpool(svc.link, ref, test="manual-test" if body.test else None, before_apply=after_read,
                                    division=parse.ref_division(body.ref))
        except HoError as e:
            raise ho_problem(e) from e
        if body.test and on_test_link is not None:
            on_test_link("manual-test")          # the journal of a test game lives with the test files
        return state()

    @app.delete("/api/ho/game", dependencies=deps)
    def ho_unlink():
        svc.unlink()
        return state()

    @app.post("/api/ho/refresh", dependencies=deps)
    async def ho_refresh():
        try:
            await run_in_threadpool(svc.refresh)
        except HoError as e:
            raise ho_problem(e) from e
        return state()

    todays = todays or hovenue.TodayGames(svc.client)
    svc.division_of = todays.division_of

    @app.get("/api/ho/venue", dependencies=deps)
    def venue_get():
        return hovenue.read(config)

    @app.post("/api/ho/venue", dependencies=[Depends(auth.require_same_origin), Depends(auth.require_admin_session)])
    async def venue_set(body: VenueBody):
        try:
            return await run_in_threadpool(hovenue.write, config, body.venue, [x.model_dump() for x in body.leagues])
        except OSError as e:
            raise HTTPException(500, {"code": "write_failed",
                                      "message": f"Einstellung nicht gespeichert ({type(e).__name__})"}) from None

    @app.get("/api/ho/games", dependencies=deps)
    async def ho_games(request: Request):
        cfg = hovenue.read(config)
        try:
            found = await run_in_threadpool(todays.games, hovenue.names(cfg["venue"]), [x["id"] for x in cfg["leagues"]])
        except HoError as e:
            raise ho_problem(e) from e
        body = {**found, "venue": cfg["venue"], "leagues": cfg["leagues"]}
        tag = 'W/"' + hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:20] + '"'
        if request.headers.get("if-none-match") == tag:
            return Response(status_code=304, headers={"ETag": tag})
        return Response(json.dumps(body, ensure_ascii=False), media_type="application/json", headers={"ETag": tag})

    @app.get("/api/ho/schedule", dependencies=deps)
    async def ho_schedule(division: int = Query(ge=1, le=999_999_999), team: int | None = Query(None, ge=1, le=999_999_999)):
        today = dt.datetime.now(TZ).date().isoformat()
        try:
            status, data, _ = await run_in_threadpool(svc.client.schedule, division, team=team, day_from=today,
                                                      day_to=today)
            games = parse.read_schedule(data) if status == 200 else []
        except HoError as e:
            raise ho_problem(e) from e
        return {"date": today, "games": games}

    @app.get("/api/roster/{side}", dependencies=deps)
    def roster(side: str):
        if side not in ("home", "guest"):
            raise HTTPException(404, "unknown team")
        game = svc.game() or {}
        players = (game.get("lineups") or {}).get(side, [])
        if not players and relay_roster is not None:
            players = relay_roster(side, game or None)   # the relay's lineup (#335) of this game, if the copy has none
        return {"side": side, "players": players, "linked": bool(game)}

    @app.post("/api/teams/{club_id}/field-from-ho", dependencies=deps)
    def field_from_ho(club_id: str, body: FieldBody):
        if library is None:
            raise HTTPException(404, {"code": "unknown_club", "message": "Kein Verein."})
        e = library.clear_manual(club_id, body.field)
        if e is None:
            raise HTTPException(404, {"code": "unknown_club",
                                      "message": "Dieser Verein ist nicht in der Bibliothek (inzwischen gelöscht)."})
        svc.resync_library()
        return {"team": library.get(club_id), "state": state()}
