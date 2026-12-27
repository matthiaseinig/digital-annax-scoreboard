"""HTTP API of the U11 results of the Celtics Cup (issue #476, stadionuhr/horelay/cup_results.py), part of stadionuhr/api_cup.py.

The scores are the operator's own notes on the panel: nothing of them is on the board, in the journal or in a scoresheet, and the clock
and the horn never wait for them.

* ``GET /api/cup/results``: every U11 slot with its games, scores and what became of each result. Never the network.
* ``POST /api/cup/results/score`` ``{"game", "side", "delta": 1 | -1, "shootout"?: true, "request_id"?}``: one goal more or less on
  the field of ``game`` (#550: the field rows of the Spiel page, later a phone per field). With ``request_id`` (8 to 64 of
  ``A-Za-z0-9_-``, new for every step) it counts once: the same id again answers as now and counts nothing, also after a restart;
  the same id for another step is ``request_reused``. Operators of this panel only (same origin), as every write here.
* ``POST /api/cup/fields/{field}/score`` ``{"side", "delta": 1 | -1, "request_id", "game"?}``: the seam for the scorers of a field
  (#550 AC6): one goal more or less for one side of the game on field ``field`` ("1" to "3", the plan's ``rink``) of the U11 slot on
  the board. ``request_id`` is required and counts once as above; ``game``, when given, must be the game on that field now
  (``other_game``: a step meant for the slot before never lands on the next). 404 ``unknown_field`` for a field without a game in
  the slot, 409 ``no_slot`` without a U11 slot on the board. Answers ``{"field", "game", "home", "away", "phase"}``. Operators of
  this panel only. The same step without HTTP is ``app.state.cup_field_step(field, side, delta, request_id, game=None)`` (raises
  ResultProblem). For the U11 the score of the scorer phones at hockey-online is authoritative (below); these steps are for live
  scores being off, stale or out of reach.
* No route: ``app.state.cup_score_state(game, home, away, rev, host=origin)`` takes the absolute score of a U11 game of the plan as
  hockey-online has it from the scorer phones (owner rule 2026-12-26: for the U11 that score is authoritative; tk-relay-protocol 9.15
  ``GET /api/tk/v1/devices/self/cup-live``, one entry per game with hockey-online's rev). A newer rev replaces the panel's score.
  Answers ``{game, home, away, phase, source, taken}`` with ``taken`` ``applied``, ``stale`` or ``busy`` (CupResults.remote); raises
  ResultProblem ``unknown_game`` or ``bad_score``. The poller that calls it is stadionuhr/horelay/cup_live.py (#554).
* No route: ``app.state.cup_live_wanted()``: whether that poller asks hockey-online now (#554 AC1): the cup tile is on, and a U11 slot
  is on the board or the clock's time is in the window of a U11 day (``LIVE_LEAD_S`` before its first game to ``LIVE_TAIL_S`` after the
  end of its last, by the plan). How often is hockey-online's ``pollS``. Memory only.
* ``POST /api/cup/results/send`` ``{"game", "home", "away", "shootout"?, "teams": {"home", "away"}}``: what the operator confirmed. The
  worker sends it; the answer of this route never says that it arrived (``phase``). Refused while the game runs.
* ``POST /api/cup/results/cancel`` ``{"game"}``: takes back a result that surely did not leave yet.
* ``POST /api/cup/results/code`` ``{"game"}``: the address of the game's QR code with field, teams and time, only for the panel that
  asks (operators), ``Cache-Control: no-store``. It is in no other answer: ``/api/state`` and ``/ws`` are open to the whole network of
  the hall. This one route may wait for hockey-online, on its own thread and with no lock of the clock.

A result is taken only for a game that was played when the operator confirms (``over``): its slot ran on this clock and that run
ended, or its planned end has passed by the clock's time. Earlier it is refused (``not_played``) and nothing is kept to go out later.
A slot counts as played on this clock only once a run of it ended (final, #494): a run replaced by another game, ended by "Spiel
abbrechen" (as #394 AC18: a test, or a game to be played again) or cut off by a restart is none; one that ended before stays.

A refusal is 409 ``{"code"}`` (404 ``unknown_game``), one of ``playing``, ``not_played``, ``changed``, ``already``, ``busy``,
``has_result``, ``no_winner``, ``no_shootout``, ``teams_open``, ``not_enrolled``, ``request_reused``, ``other_game``, ``no_slot``
(404 ``unknown_field``), and for a code also ``codes_off``, ``no_code``, ``offline``,
``old_server``, ``offers_off``, ``device_revoked``, ``unavailable``, ``bad_answer``, ``rate_limited``. The panel has the words.

``state()["cup"]["results"]`` (a U11 slot on the board) is ``[{"id", "home", "away", "phase", "source"}]`` (``source``: ``panel`` or ``ho``,
who set the score last, null before any, #550), ``state()["cup_results"]`` ``{"rev",
"open", "error"}``: ``rev`` changes with every change, ``open`` counts the games that are over on this clock and whose result is not at
hockey-online yet, ``error`` the card refused the last write. Absent without a U11 game."""
from __future__ import annotations

import datetime as dt

from types import SimpleNamespace
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from . import cup
from .horelay.cup_results import SIDES, CupResults, ResultProblem, blank
from .wallclock import TZ

DIVISION = "u11"
GAME_ID = r"^[a-z0-9][a-z0-9-]{0,31}$"
FEED_LAG_S = 120.0             # the public copy may be this much older than an answer of hockey-online
CLOSE_AFTER_S = 120 * 60       # 9.14.2: hockey-online takes a result until this long after the planned end
LIVE_LEAD_S = 30 * 60          # #554: the live scores are read from so long before the first U11 game of a day
LIVE_TAIL_S = 60 * 60          # and until so long after the end of its last (9.15.1: a game is listed up to 30 min after its end)


class Pair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    home: int = Field(ge=0, le=99, strict=True)
    away: int = Field(ge=0, le=99, strict=True)


class Teams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    home: str = Field(pattern=GAME_ID)
    away: str = Field(pattern=GAME_ID)


class Game(BaseModel):
    model_config = ConfigDict(extra="forbid")
    game: str = Field(pattern=GAME_ID)


REQUEST_ID = r"^[A-Za-z0-9_-]{8,64}$"


class ScoreStep(Game):
    side: Literal["home", "away"]
    delta: Literal[-1, 1]
    shootout: bool = False
    request_id: str | None = Field(default=None, pattern=REQUEST_ID, strict=True)


class FieldStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    side: Literal["home", "away"]
    delta: Literal[-1, 1]
    request_id: str = Field(pattern=REQUEST_ID, strict=True)
    game: str | None = Field(default=None, pattern=GAME_ID)


class SendResult(Game):
    home: int = Field(ge=0, le=99, strict=True)
    away: int = Field(ge=0, le=99, strict=True)
    shootout: Pair | None = None
    teams: Teams


def by_shootout(g: dict) -> bool:
    """A level score of this game needs a shootout with a winner: the plan's ``decidedByShootout``, as hockey-online decides it."""
    return g.get("decidedByShootout") is True


def install(app: FastAPI, *, results: CupResults, feed: cup.CupFeed, engine, auth, on_board, team_view, active,
            today) -> SimpleNamespace:
    """``on_board()``: the cup slot on the board; ``active()``: the cup tile is on; ``today()``: (day, "hh:mm") by the clock's time.
    Returns ``opened(slot)``, ``extend(state)`` and for the archive ``counted(slot)`` and ``stamp()``."""
    board = engine.board

    def refuse(code: str, status: int = 409) -> HTTPException:
        return HTTPException(status, {"code": code, "message": code})

    def slot_of(gid: str) -> list[dict] | None:
        g = feed.plan.games.get(gid)
        if g is None or g["division"] != DIVISION:
            return None
        return next((s for s in feed.plan.slots(DIVISION) if any(x["id"] == gid for x in s)), None)

    def board_slot() -> list[dict] | None:
        slot = feed.plan.slot(on_board() or "")
        return slot if slot and slot[0]["division"] == DIVISION else None

    def begun(slot: list[dict]) -> bool:
        """The clock of this slot's game on the board ran, also when it is over."""
        now = board_slot()
        return now is not None and now[0]["id"] == slot[0]["id"] and (board.phase == "final" or not board.is_pristine())

    def stored_running() -> str | None:
        """The slot of a game that a restart or a power cut interrupted and "Spiel fortsetzen" still offers. Reads the card."""
        o = engine.offered() if board.is_pristine() else None
        if o is None or not o.at_stake or o.game.get("phase") == "final":
            return None
        return o.game.get("cup_slot") if isinstance(o.game.get("cup_slot"), str) else None

    def runs(slot: list[dict]) -> bool:
        """The game runs or is stopped before its end: nothing of it is sent. Reads the card at most once: not for the board's loop."""
        return (begun(slot) and board.phase != "final") or stored_running() == slot[0]["id"]

    def blocked(gid: str) -> bool:
        slot = slot_of(gid)
        return slot is not None and runs(slot)

    def ended() -> list[str]:
        """The games of the slot on the board when its run ended (final), never by "Spiel abbrechen". Under the board lock: the abort
        and the reset after it are one hold of it, so its final is never read as an end (#494)."""
        with board.lock:
            slot = board_slot()
            return [g["id"] for g in slot] if slot and board.phase == "final" and board.final_reason != "aborted" else []

    def played() -> list[str]:
        """For the worker's passes. Reads the board lock only for a moment."""
        return ended()

    def ran(slot: list[dict], rec: dict) -> bool:
        """The slot ran on this clock and that run ended. Reads the card at most once."""
        return (rec["played"] or begun(slot)) and not runs(slot)

    def planned_over(g: dict) -> bool:
        return (g["date"], g["end"]) <= today()

    def over(slot: list[dict], g: dict, rec: dict) -> bool:
        """The game was played: a result of it may be confirmed now."""
        return planned_over(g) or ran(slot, rec)

    def late(gid: str) -> bool:
        """120 minutes after the planned end passed, by the clock's time: the end of the retries without the codes' closesAt."""
        g = feed.plan.games.get(gid)
        if g is None:
            return False
        end = dt.datetime.fromisoformat(f"{g['date']}T{g['end']}").replace(tzinfo=TZ)
        return engine.wallclock.now() >= end + dt.timedelta(seconds=CLOSE_AFTER_S)

    results.rules(blocked=blocked, played=played, links_wanted=lambda: active() and board_slot() is not None, late=late)

    def live_wanted() -> bool:
        """#554 AC1: the live scores are read now. Memory only, no lock."""
        if not active():
            return False
        if board_slot() is not None:
            return True
        now = engine.wallclock.now()
        games = [g for s in feed.plan.slots(DIVISION) for g in s if g["date"] == now.date().isoformat()]
        if not games:
            return False
        def at(g: dict, k: str) -> dt.datetime:
            return dt.datetime.fromisoformat(f"{g['date']}T{g[k]}").replace(tzinfo=TZ)
        first, last = min(at(g, "start") for g in games), max(at(g, "end") for g in games)
        return first - dt.timedelta(seconds=LIVE_LEAD_S) <= now <= last + dt.timedelta(seconds=LIVE_TAIL_S)

    app.state.cup_live_wanted = live_wanted

    inner_reset = board.reset

    def reset(*a, **kw):
        """Every new game ("Neues Spiel", a load, Eisdisco, a mode): a run that ended and leaves the board now is played, also when the
        worker's next pass would come after it. Under the board lock: memory only."""
        with board.lock:
            done = ended()
            if done:
                results.mark_played(done)
            return inner_reset(*a, **kw)
    board.reset = reset

    # ---- what is shown -------------------------------------------------------------------------------------------------------
    def official(gid: str) -> dict | None:
        r = feed.plan.result(gid)
        return {"score": r["score"], "shootout": r["shootout"]} if r["status"] == "final" and r["score"] is not None else None

    def teams_of(gid: str, rec: dict) -> dict:
        """The team ids as the operator sees them: of the result that is on its way or stored, else what hockey-online named last, else
        the plan's."""
        fixed = (rec["pending"] or {}).get("body", rec["sent"] or {}).get("teams") or rec["teams"]
        return fixed or {s: feed.plan.team_of(gid, s) for s in SIDES}

    def seen(gid: str, rec: dict) -> tuple[str, dict | None]:
        """The phase with what the public results say: a game of ours not sent that is final there has somebody else's result."""
        phase, public = results.phase_of(rec), official(gid)
        if phase == "open" and public is not None:
            return "other", public
        return phase, (rec["other"] or {}).get("result") if phase == "other" else None

    def game_view(g: dict, rec: dict, slot: list[dict]) -> dict:
        plan, gid = feed.plan, g["id"]
        ids, (phase, other), public = teams_of(gid, rec), seen(gid, rec), official(gid)
        sent = rec["sent"] and {k: rec["sent"][k] for k in ("score", "shootout")}
        return {"id": gid, "no": g["no"], "rink": g.get("rink"), "label": g.get("label"),
                **{s: {"team": team_view(plan, ids[s]), "source": plan.source(gid, s)} for s in SIDES},
                "score": rec["score"], "shootout": rec["shootout"], "by_shootout": by_shootout(g), "source": rec["source"],
                "played": rec["played"] or gid in ended(),            # (an end on the board, before the worker's pass)
                "over": over(slot, g, rec), "phase": phase,
                "sent": sent, "other": other, "public": public if sent and public != sent else None,
                "problem": rec["problem"], "wait": results.wait(gid), "maybe": bool(rec["pending"] and rec["pending"]["maybe"])}

    def tidy(records: dict[str, dict]) -> None:
        """A stored result of somebody else that the organizers took back: the public copy, read well after, shows the game planned."""
        for gid, rec in records.items():
            if (rec["other"] and feed.checked_at is not None and feed.checked_at > rec["other"]["at"] + FEED_LAG_S
                    and feed.plan.result(gid)["status"] == "scheduled"):
                results.forget_other(gid)
                rec["other"] = None

    def view() -> dict:
        records = results.all()
        tidy(records)
        here, out, stored = board_slot(), [], stored_running()
        for slot in feed.plan.slots(DIVISION):
            sid = slot[0]["id"]
            games = [game_view(g, records.get(g["id"]) or results.get(g["id"]), slot) for g in slot]
            out.append({"id": sid, "date": slot[0]["date"], "start": slot[0]["start"], "end": max(g["end"] for g in slot),
                        "on_board": here is not None and here[0]["id"] == sid,
                        "running": (begun(slot) and board.phase != "final") or stored == sid, "games": games})
        return {"slots": out, "error": results.card_error, "enrolled": results.device.enrolled}

    made: dict = {"key": None}                   # the last answer of ``added``: the state is made several times a second

    def added(slot: list[dict] | None, over: bool) -> tuple[dict | None, list | None]:
        """What the state gets: ``cup_results`` and the scores of the slot on the board. Made once per change."""
        key = (results.rev, feed.plan, slot and slot[0]["id"], over)
        if made["key"] != key:
            records, here = results.all(), [g["id"] for g in slot or []]
            # the run on the board that ended counts at once, before the worker's pass marks it played (#494)
            count = sum(1 for gid in {*records, *(here if over else ())}
                        if ((rec := records.get(gid) or results.get(gid))["played"] or (over and gid in here))
                        and gid in feed.plan.games and (over or gid not in here) and seen(gid, rec)[0] in ("open", "sending", "changed"))

            def row(gid: str) -> dict:
                rec = records.get(gid) or results.get(gid)
                phase, other = seen(gid, rec)
                return {"id": gid, **((other or {}).get("score") or rec["score"]), "phase": phase, "source": rec["source"]}
            made.update(key=key, top={"rev": results.rev, "open": count, "error": results.card_error} if slot or records else None,
                        rows=[row(gid) for gid in here])
        return made["top"], made["rows"]

    def extend(s: dict) -> dict:
        """The state with the scores: memory only, no card, no network."""
        slot = board_slot()
        top, rows = added(slot, board.phase == "final" and board.final_reason != "aborted")
        if top is None:
            return s
        return {**s, "cup_results": top, **({"cup": {**s["cup"], "results": rows}} if slot and s.get("cup") else {})}

    # ---- for the archive (cuparchive.py, #508) ------------------------------------------------------------------------------
    def counted(sid: object) -> list[dict] | None:
        """The games of the U11 slot ``sid``: score counted here and what became of its result; ``known``: the card holds something
        of the game. Never an address of a code. Memory only; None for no U11 slot."""
        slot = feed.plan.slot(sid) if isinstance(sid, str) else None
        if not slot or slot[0]["division"] != DIVISION:
            return None
        records, out = results.all(), []
        for g in slot:
            gid = g["id"]
            rec = records.get(gid) or blank()
            ids, phase, code = teams_of(gid, rec), results.phase_of(rec), (rec["problem"] or {}).get("code")
            state = phase if phase in ("sending", "sent", "changed") else "open"
            if phase == "other":
                state, code = "refused", "has_result"
            elif code and code != "gave_up" and phase != "sending":
                state = "refused"
            names = {}
            for s in SIDES:
                team = team_view(feed.plan, ids[s])
                source = (feed.plan.source(gid, s) or {}).get("de", "")
                names[s] = {"name": team["name"], "short": team["short"]} if team else {"name": source, "short": source}
            other = (rec["other"] or {}).get("result")
            out.append({"id": gid, "no": g["no"], "rink": g.get("rink"), **names, "score": rec["score"], "shootout": rec["shootout"],
                        "state": state, "sent": rec["sent"] and {k: rec["sent"][k] for k in ("score", "shootout")},
                        "reason": code, "other": other and {k: other.get(k) for k in ("score", "shootout")}, "known": gid in records})
        return out

    def stamp() -> tuple:
        """Changes when ``counted`` may answer something else."""
        return results.rev, feed.plan

    # ---- routes ----------------------------------------------------------------------------------------------------------------
    operator = [Depends(auth.require_operator)]
    write = [Depends(auth.require_same_origin), *operator]

    def known(gid: str) -> tuple[list[dict], dict]:
        slot = slot_of(gid)
        if slot is None:
            raise refuse("unknown_game", 404)
        return slot, next(g for g in slot if g["id"] == gid)

    def do(fn, *a, **kw) -> dict:
        try:
            fn(*a, **kw)
        except ResultProblem as e:
            raise refuse(e.code) from None
        return view()

    @app.get("/api/cup/results", dependencies=operator)
    def results_get():
        return view()

    @app.post("/api/cup/results/score", dependencies=write)
    def results_score(body: ScoreStep):
        _slot, g = known(body.game)
        rid = body.request_id
        try:
            if rid is not None and results.taken(rid, body.game, body.side, body.delta, shootout=body.shootout):
                return view()                         # the same step again (a lost answer): nothing counts twice
        except ResultProblem as e:
            raise refuse(e.code) from None
        if seen(body.game, results.get(body.game))[0] == "other":
            raise refuse("has_result")
        if body.shootout and not by_shootout(g):
            raise refuse("no_shootout")
        return do(results.change, body.game, body.side, body.delta, shootout=body.shootout, request=rid)

    def field_step(field: str, side: str, delta: int, request_id: str, game: str | None = None) -> dict:
        """One goal more or less for ``side`` of the game on ``field`` of the U11 slot on the board, once per ``request_id`` (#550 AC6).
        Raises ResultProblem. No lock of the board; the card is written before it returns."""
        slot = board_slot()
        if slot is None:
            raise ResultProblem("no_slot")
        g = next((x for x in slot if str(x.get("rink")) == field), None)
        if g is None:
            raise ResultProblem("unknown_field")
        gid = g["id"]
        if game is not None and game != gid:
            raise ResultProblem("other_game")
        if not results.taken(request_id, gid, side, delta):
            if seen(gid, results.get(gid))[0] == "other":
                raise ResultProblem("has_result")
            results.change(gid, side, delta, request=request_id)
        rec = results.get(gid)
        phase, other = seen(gid, rec)
        return {"field": field, "game": gid, **((other or {}).get("score") or rec["score"]), "phase": phase, "source": rec["source"]}

    app.state.cup_field_step = field_step

    def score_state(game: str, home: object, away: object, rev: object, *, host: str | None = None) -> dict:
        """The absolute score of a U11 game of the plan at hockey-online, with its rev (#550 AC6, 9.15). ``host``: the hockey-online
        origin that answered. As a guard of the clock's own (#554, not part of 9.15.2), the last rev applied belongs to that host, this
        cup, the game and the plan's date of the game: a rev of another host or date never holds back a score. 9.15.2 itself: a load
        of the game forgets it (``opened``). No lock of the board."""
        if not isinstance(game, str) or slot_of(game) is None:
            raise ResultProblem("unknown_game")
        g = feed.plan.games.get(game)               # (a plan read meanwhile may have dropped it)
        if g is None:
            raise ResultProblem("unknown_game")
        key = None if host is None else {"host": host, "club": results.club, "slug": results.slug, "date": g["date"]}
        taken = results.remote(game, {"home": home, "away": away}, rev=rev, key=key)
        rec = results.get(game)
        phase, other = seen(game, rec)
        return {"game": game, **((other or {}).get("score") or rec["score"]), "phase": phase, "source": rec["source"], "taken": taken}

    app.state.cup_score_state = score_state

    @app.post("/api/cup/fields/{field}/score", dependencies=write)
    def fields_score(field: str, body: FieldStep):
        try:
            return field_step(field, body.side, body.delta, body.request_id, body.game)
        except ResultProblem as e:
            raise refuse(e.code, 404 if e.code == "unknown_field" else 409) from None

    @app.post("/api/cup/results/send", dependencies=write)
    def results_send(body: SendResult):
        slot, g = known(body.game)
        rec = results.get(body.game)
        if seen(body.game, rec)[0] == "other":
            raise refuse("has_result")
        teams = teams_of(body.game, rec)
        if None in teams.values():
            raise refuse("teams_open")
        if teams != body.teams.model_dump():
            raise refuse("changed")
        if runs(slot):
            raise refuse("playing")
        ended = ran(slot, rec)
        if not (ended or planned_over(g)):
            raise refuse("not_played")                # not played when confirmed: never sent, nothing kept for later
        return do(results.send, body.game, score={"home": body.home, "away": body.away},
                  shootout=body.shootout and body.shootout.model_dump(), teams=teams, knockout=by_shootout(g), ran=ended)

    @app.post("/api/cup/results/cancel", dependencies=write)
    def results_cancel(body: Game):
        known(body.game)
        return do(results.cancel, body.game)

    @app.post("/api/cup/results/code", dependencies=write)
    def results_code(body: Game, response: Response):
        _slot, g = known(body.game)
        response.headers["Cache-Control"] = "no-store"
        try:
            c = results.code(body.game)
        except ResultProblem as e:
            raise refuse(e.code) from None
        v = game_view(g, results.get(body.game), _slot)
        return {"id": g["id"], "no": g["no"], "rink": g.get("rink"), "label": g.get("label"), "home": v["home"], "away": v["away"], **c}

    def opened(slot: object, *, load: bool = False) -> None:
        """A cup slot came to the board (a load, "Spiel fortsetzen", a restart). ``load``: the operator loaded it, the same one again
        too: the last rev of hockey-online of its games is forgotten (9.15.2, #558); "Spiel fortsetzen" and a restart keep it. Under
        the board lock: no card, no network."""
        if isinstance(slot, str) and slot.startswith(DIVISION + "-"):
            if load:
                results.loaded([g["id"] for g in feed.plan.slot(slot) or []])
            results.opened()

    return SimpleNamespace(opened=opened, extend=extend, counted=counted, stamp=stamp)
