"""Signaling: how an SDP offer reaches the Pi and the answer gets back.

* ``http_router``: POST /api/remote/offer on the Pi itself (LAN tests from localhost or an http page).
* ``RelayTransport`` / ``RelaySignaling``: the Pi dials out to a cloud relay (hockey-online, not built yet) and
  answers offers that the relay forwards. ``InMemoryRelay`` is the test double.
  Relay frames (JSON objects): browser to Pi ``{"type":"offer","session":id,"sdp":...}``,
  Pi to browser ``{"type":"answer","session":id,"sdp":...}`` or ``{"type":"error","session":id,"error":...}``.
"""

from __future__ import annotations

import abc
import asyncio
import contextlib
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .peer import RemoteHub, TooManyPeers

log = logging.getLogger("stadionuhr.remote")


class OfferBody(BaseModel):
    sdp: str = Field(max_length=32000)
    type: Literal["offer"] = "offer"


def http_router(hub: RemoteHub) -> APIRouter:
    """Unauthenticated by design: the pairing token is checked on the data channel, and ``max_peers`` plus the
    auth deadline bound what an unpaired caller can hold."""
    router = APIRouter()

    @router.post("/api/remote/offer")
    async def offer(body: OfferBody):
        try:
            return await hub.handle_offer(body.sdp, body.type)
        except TooManyPeers as e:
            raise HTTPException(429, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, f"bad offer: {e}") from e

    return router


class RelayTransport(abc.ABC):
    """Outbound connection from the Pi to the relay (for example a WebSocket to hockey-online). Stub interface."""

    @abc.abstractmethod
    async def connect(self) -> None: ...

    @abc.abstractmethod
    async def recv(self) -> dict | None:
        """Next frame from the relay, None when closed."""

    @abc.abstractmethod
    async def send(self, frame: dict) -> None: ...

    @abc.abstractmethod
    async def close(self) -> None: ...


class RelaySignaling:
    def __init__(self, hub: RemoteHub, transport: RelayTransport):
        self.hub, self.transport = hub, transport
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        await self.transport.connect()
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        await self.transport.close()

    async def _run(self) -> None:
        while (frame := await self.transport.recv()) is not None:
            if frame.get("type") != "offer" or not isinstance(frame.get("sdp"), str):
                continue
            session = frame.get("session")
            try:
                a = await self.hub.handle_offer(frame["sdp"])
                await self.transport.send({"type": "answer", "session": session, "sdp": a["sdp"]})
            except Exception as e:  # noqa: BLE001
                log.warning("relay offer %s refused: %s", session, e)
                await self.transport.send({"type": "error", "session": session, "error": str(e)})


class InMemoryRelay:
    """Fake relay for tests: ``pi`` is the Pi's RelayTransport, ``request_answer`` plays the browser side."""

    def __init__(self) -> None:
        self._to_pi: asyncio.Queue = asyncio.Queue()
        self._answers: dict[str, asyncio.Future] = {}
        self._n = 0
        self.pi = self._PiSide(self)

    class _PiSide(RelayTransport):
        def __init__(self, relay: "InMemoryRelay"):
            self.relay, self.connected = relay, False

        async def connect(self) -> None:
            self.connected = True

        async def recv(self) -> dict | None:
            return await self.relay._to_pi.get()

        async def send(self, frame: dict) -> None:
            fut = self.relay._answers.get(frame.get("session"))
            if fut and not fut.done():
                fut.set_result(frame)

        async def close(self) -> None:
            self.connected = False
            self.relay._to_pi.put_nowait(None)

    async def request_answer(self, sdp: str, timeout: float = 10.0) -> dict:
        self._n += 1
        sid = f"s{self._n}"
        fut = self._answers[sid] = asyncio.get_running_loop().create_future()
        await self._to_pi.put({"type": "offer", "session": sid, "sdp": sdp})
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._answers.pop(sid, None)
