"""Spielverlauf API, operator role:

* ``GET /api/history``: ``{head, rows, linked}``: the local journal's rows of the current game and hockey-online's rows
  (stadionuhr/history.py), oldest first;
* ``POST /api/history/{id}/correct`` ``{"gs": <int>}`` or ``{"delta": <seconds>}``, ``"team"``, ``"number"`` (null
  clears it): a ``row.correct`` journal entry for the row; the board is not changed (penalty clocks live on the Strafen
  page);
* ``POST /api/history/{id}/delete``: a ``row.delete`` entry, the row disappears from the list;
* ``POST /api/goal/scorer`` ``{"goal_id" | "index", "team"?, "scorer": <number> | null, "assists": [<number>, ...]}``: the
  scorer (and up to two assists) of a goal by number, a ``goal.scorer`` journal entry (the latest one wins, so it is
  also the edit; ``scorer`` null clears). ``goal_id``: a local goal row's id; ``index``: position among the game's
  current local goals (revoked ones not counted), 0 the first, negative from the end (-1 the latest), ``team`` limits the
  count to that team's goals. Never changes the board score. 404 ``unknown_goal``, 422 for a bad body;
* ``POST /api/goalie`` ``{"team", "action": "empty"|"in", "number"?, "elapsed"?}``: Torhueterwechsel (journal ``goalie.change``).
Only local rows of the current game can be corrected (404 otherwise). The current game is the one on the board: after "Spiel
fortsetzen" its rows from before the resume too, never those of a game in between (``Journal.game_entries``, #445).
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import history
from .auth import Auth
from .journal import game_seconds
from .state import Refused

CORRECTABLE = ("goal.mark", "penalty.start", "timeout", "goalie.change")


class GoalieBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    team: str = Field(pattern=r"^(home|guest)$")
    action: str = Field(pattern=r"^(empty|in)$")
    number: int | None = Field(None, ge=0, le=999)
    elapsed: float | None = Field(None, ge=0, le=3600)  # seconds played in the period at the tap (the sheet's +-1 s)


class ScorerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal_id: str | None = Field(None, min_length=1, max_length=64)
    index: int | None = Field(None, ge=-10000, le=10000)
    team: str | None = Field(None, pattern=r"^(home|guest)$")
    scorer: int | None = Field(..., ge=0, le=999, strict=True)
    assists: list[Annotated[int, Field(ge=0, le=999, strict=True)]] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def _consistent(self):
        if (self.goal_id is None) == (self.index is None):
            raise ValueError("give goal_id or index")
        if self.goal_id is not None and self.team is not None:
            raise ValueError("team only with index")
        if len(set(self.assists)) != len(self.assists) or self.scorer in self.assists:
            raise ValueError("a number once")
        if self.assists and self.scorer is None:
            raise ValueError("assists need a scorer")
        return self


class CorrectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gs: int | None = Field(None, ge=0, le=36000)
    delta: int | None = Field(None, ge=-3600, le=3600)
    team: str | None = Field(None, pattern=r"^(home|guest)$")
    number: int | None = Field(None, ge=0, le=999)


def install(app: FastAPI, *, board, journal, ho, auth: Auth, state, more_names=None) -> None:
    """``more_names(copy)``: {(side, number): name} beside the hockey-online game copy ``copy`` (the relay's rosters of
    that game, #335)."""
    deps = [Depends(auth.require_operator)]

    def view() -> dict:
        with board.lock:
            entries, head, plen = journal.game_entries(), journal.head(), board._regular_length or board.clock.period_length
        game = ho.game()
        extra = more_names(game) if more_names is not None else None
        return {"head": head, "rows": history.build(entries, game, plen, extra), "linked": game is not None}

    def multi_gate(what: str) -> None:
        """Multi-field mode (#217): history edits belong to the Spielbericht. 409 {"code": "multi_field", "message"}."""
        try:
            board.refuse_game_events(what)
        except Refused as e:
            raise HTTPException(409, {"code": e.code, "message": str(e)}) from e

    def row_entry(entry_id: str) -> dict:
        e = next((x for x in journal.game_entries() if x["id"] == entry_id), None)
        if e is None or e["type"] not in CORRECTABLE:
            raise HTTPException(404, {"code": "unknown_row", "message": "Diesen Eintrag gibt es in diesem Spiel nicht."})
        return e

    @app.get("/api/history", dependencies=deps)
    def history_get():
        return view()

    @app.post("/api/history/{entry_id}/correct", dependencies=deps)
    def history_correct(entry_id: str, body: CorrectBody):
        fields = body.model_fields_set
        with board.lock:
            multi_gate("history")
            e = row_entry(entry_id)
            rows = {r["id"]: r for r in history.local_rows(journal.game_entries(), board.clock.period_length)}
            cur = rows.get(entry_id)
            if cur is None:
                raise HTTPException(404, {"code": "unknown_row", "message": "Dieser Eintrag wurde gelöscht."})
            out: dict = {}
            if body.gs is not None or body.delta is not None:
                out["gs"] = max(0, min(36000, body.gs if body.gs is not None else cur["gs"] + body.delta))
            if body.team is not None:
                out["team"] = body.team
            if "number" in fields:
                out["number"] = body.number
            if not out:
                raise HTTPException(422, {"code": "nothing", "message": "Keine Änderung angegeben."})
            journal.append(board, "row.correct", out, target=e["id"])
            board.touch()
        return view()

    def tap_gs(elapsed: float | None) -> int | None:
        """The game second of a tap given as seconds played in the current period (caller holds the lock)."""
        if elapsed is None:
            return None
        now_gs, now_el = game_seconds(board)
        return max(0, int(now_gs - now_el + min(elapsed, board.clock.period_length) + 1e-6))

    @app.post("/api/goalie", dependencies=deps)
    def goalie(body: GoalieBody):
        """Torhueterwechsel: "Tor leer" or a goalie in net, recorded in the journal with the game second
        of the tap (P1: local only; P2 sends it as goalie/change). Refused before the game, in a break, at the period
        end (00:00) and after the game. Answer: the state plus the new entry's id (the panel's 10 s undo deletes it)."""
        with board.lock:
            multi_gate("history")
            if board.pregame_active or board.phase != "game" or board.clock.expired():
                raise HTTPException(409, {"code": "goalie_not_now", "message": "Torhüterwechsel nur während eines "
                                          "Drittels (nicht vor dem Spiel, in der Pause, bei 00:00 oder danach)."})
            board.stop_for_game_event()      # #355: a goalie change stops the running clock (journal: clock.run first)
            entry: dict = {"team": body.team, "action": body.action}
            if body.number is not None:
                entry["number"] = body.number
            else:      # the relay gets the goalie the journal knows (local rows and goalies() keep reading "number")
                known = journal.goalies()[body.team]["number"]
                if known is not None:
                    entry["known_number"] = known
            e = journal.append(board, "goalie.change", entry, gs=tap_gs(body.elapsed))
            board.touch()
        return {**state(), "entry_id": e["id"]}

    @app.post("/api/goal/scorer", dependencies=deps)
    def goal_scorer(body: ScorerBody):
        """Scorer and assists of a goal by number: one journal entry, the board is not touched. The
        goal is looked up among the current local goal rows (a revoked or deleted goal is gone). Answer: ``view()``."""
        with board.lock:
            multi_gate("history")
            plen = board._regular_length or board.clock.period_length
            goals = [r for r in history.local_rows(journal.game_entries(), plen) if r["kind"] == "goal"]
            if body.goal_id is not None:
                target = next((r for r in goals if r["id"] == body.goal_id), None)
            else:
                pool = [r for r in goals if body.team is None or r["side"] == body.team]
                target = pool[body.index] if -len(pool) <= body.index < len(pool) else None
            if target is None:
                raise HTTPException(404, {"code": "unknown_goal", "message": "Dieses Tor gibt es in diesem Spiel nicht "
                                          "(mehr)."})
            journal.append(board, "goal.scorer", {"scorer": body.scorer, "assists": body.assists}, target=target["id"])
            board.touch()
        return view()

    @app.post("/api/history/{entry_id}/delete", dependencies=deps)
    def history_delete(entry_id: str):
        with board.lock:
            multi_gate("history")
            e = row_entry(entry_id)
            journal.append(board, "row.delete", {}, target=e["id"])
            board.touch()
        return view()
