"""HTTP API of the offers to hockey-online (issue #196; stadionuhr/horelay/offer.py), operator login only:

* ``GET /api/ho/offer``: the status (also ``state.ho_offer``): ``{enrolled, phase, decision, offer, candidates, refused,
  linked}``. ``phase``: off (not enrolled, or hockey-online has offers off), idle, propose, choose, offered, waiting
  (accepted, the link follows), linked, refused. An API token may read it.
* ``POST /api/ho/offer/check`` ``{"trigger": "eisplan|mode|pregame|search", "reference_ms": <epoch ms, optional>}``: match
  the game on the board and, on one strong match, offer it; ``reference_ms`` is the Eisplan faceoff or start.
* ``POST /api/ho/offer/pick`` ``{"uuid"}``: offer one of the candidates of the status (409 ``not_candidate`` otherwise).
* ``POST /api/ho/offer/another``: "Anderes Spiel", withdraw and list the candidates. ``POST /api/ho/offer/dismiss``
  ``{"field"?}``: "Nicht anbieten" / "Abbrechen": withdraw the open offer, or close the dialog's games; not offered or
  listed by themselves again.
* #322: ``POST /api/ho/offer/connect``: "Mit Hockey Online verbinden" (Modus menu): read the schedule again and offer the
  clear game (a closed one too) or list the games; never touches the clock. ``POST /api/ho/offer/again`` ``{"field"?}``:
  "Erneut anbieten" after the scorekeeper declined. With more than one field set up, ``pick`` takes ``{"uuid", "field"}``
  (409 ``field_needed`` without it, 409 ``field_off`` for a field that is not set up) and the status has ``fields``,
  ``free`` and the shared ``candidates`` (stadionuhr/horelay/offer_fields.py).

The POSTs take the panel's or a paired operator device's login (a viewer 401, a trainer 403, an API token 403) and the same
origin, like the relay's pair. They answer the status. Failures: ``{"detail": {"code", "message"}}`` with fixed German text.
"""
from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from ..auth import Auth
from .offer import TRIGGERS
from .offer_client import OfferError
from .offer_fields import HoOfferFields

_MESSAGES = {"bad_trigger": "Unbekannter Auslöser.", "not_candidate": "Dieses Spiel steht nicht zur Auswahl.",
             "busy": "Es wird gerade angeboten oder ist nicht möglich.",
             "field_needed": "Bitte das Feld wählen.", "field_off": "Dieses Feld ist nicht eingestellt.",
             "other_field": "Dieses Spiel ist auf einem anderen Feld verbunden."}
_FIELD = r"^[ABC]$"


class CheckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trigger: str = Field(max_length=16)
    reference_ms: int | None = Field(None, ge=0, le=10**13)


class PickBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    uuid: str = Field(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
    field: str | None = Field(None, pattern=_FIELD)


class FieldBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str | None = Field(None, pattern=_FIELD)


def install(app: FastAPI, offers: HoOfferFields, auth: Auth) -> None:
    def require_operator_login(request: Request) -> None:
        if auth.require_operator(request).token_id is not None:
            raise HTTPException(403, "needs the operator login, not an API token")

    write = [Depends(auth.require_same_origin), Depends(require_operator_login)]

    def problem(e: OfferError) -> HTTPException:
        status = 409 if e.code in ("not_candidate", "busy", "field_needed", "field_off", "other_field") else 422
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
            return await run_in_threadpool(offers.pick, body.uuid.lower(), body.field)
        except OfferError as e:
            raise problem(e) from None

    @app.post("/api/ho/offer/another", dependencies=write)
    async def another():
        return await run_in_threadpool(offers.another)

    @app.post("/api/ho/offer/dismiss", dependencies=write)
    async def dismiss(body: FieldBody | None = None):
        try:
            return await run_in_threadpool(offers.dismiss, body.field if body else None)
        except OfferError as e:
            raise problem(e) from None

    @app.post("/api/ho/offer/again", dependencies=write)
    async def again(body: FieldBody | None = None):
        try:
            return await run_in_threadpool(offers.again, body.field if body else None)
        except OfferError as e:
            raise problem(e) from None

    @app.post("/api/ho/offer/connect", dependencies=write)
    async def connect():
        return await run_in_threadpool(offers.connect)
