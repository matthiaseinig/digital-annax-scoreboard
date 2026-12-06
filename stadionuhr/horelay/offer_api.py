"""HTTP API of the offers to hockey-online (issue #196; stadionuhr/horelay/offer.py), operator login only:

* ``GET /api/ho/offer``: the status (also ``state.ho_offer``): ``{enrolled, phase, decision, offer, candidates, refused,
  linked}``. ``phase``: off (not enrolled, or hockey-online has offers off), idle, propose, choose, offered, waiting
  (accepted, the link follows), linked, refused. An API token may read it.
* ``POST /api/ho/offer/check`` ``{"trigger": "eisplan|mode|pregame|search", "reference_ms": <epoch ms, optional>}``: match
  the game on the board and, on one strong match, offer it; ``reference_ms`` is the Eisplan faceoff or start.
* ``POST /api/ho/offer/pick`` ``{"uuid"}``: offer one of the candidates of the status (409 ``not_candidate`` otherwise).
* ``POST /api/ho/offer/another``: "Anderes Spiel", withdraw and list the candidates. ``POST /api/ho/offer/dismiss``:
  "Nicht anbieten", withdraw; the game is not offered by itself again.

The POSTs take the panel's or a paired operator device's login (a viewer 401, a trainer 403, an API token 403) and the same
origin, like the relay's pair. They answer the status. Failures: ``{"detail": {"code", "message"}}`` with fixed German text.
"""
from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from ..auth import Auth
from .offer import TRIGGERS, HoOffers
from .offer_client import OfferError

_MESSAGES = {"bad_trigger": "Unbekannter Auslöser.", "not_candidate": "Dieses Spiel steht nicht zur Auswahl.",
             "busy": "Es wird gerade angeboten oder ist nicht möglich."}


class CheckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trigger: str = Field(max_length=16)
    reference_ms: int | None = Field(None, ge=0, le=10**13)


class PickBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    uuid: str = Field(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def install(app: FastAPI, offers: HoOffers, auth: Auth) -> None:
    def require_operator_login(request: Request) -> None:
        if auth.require_operator(request).token_id is not None:
            raise HTTPException(403, "needs the operator login, not an API token")

    write = [Depends(auth.require_same_origin), Depends(require_operator_login)]

    def problem(e: OfferError) -> HTTPException:
        status = 409 if e.code in ("not_candidate", "busy") else 422
        return HTTPException(status, {"code": e.code, "message": _MESSAGES.get(e.code, "Nicht möglich.")})

    @app.get("/api/ho/offer", dependencies=[Depends(auth.require_operator)])
    def status():
        return offers.status()

    @app.post("/api/ho/offer/check", dependencies=write)
    async def check(body: CheckBody):
        if body.trigger not in TRIGGERS:
            raise problem(OfferError("bad_trigger"))
        return await run_in_threadpool(offers.check, body.trigger, body.reference_ms, manual=body.trigger == "search")

    @app.post("/api/ho/offer/pick", dependencies=write)
    async def pick(body: PickBody):
        try:
            return await run_in_threadpool(offers.pick, body.uuid.lower())
        except OfferError as e:
            raise problem(e) from None

    @app.post("/api/ho/offer/another", dependencies=write)
    async def another():
        return await run_in_threadpool(offers.another)

    @app.post("/api/ho/offer/dismiss", dependencies=write)
    async def dismiss():
        return await run_in_threadpool(offers.dismiss)
