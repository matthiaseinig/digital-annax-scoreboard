"""Wiring: ``mount_remote(app, engine)``."""

from __future__ import annotations

import contextlib

from fastapi import FastAPI

from ..engine import Engine
from .peer import RemoteHub
from .signaling import http_router


def mount_remote(app: FastAPI, engine: Engine, token: str | None = None, **hub_options) -> RemoteHub:
    """Add the HTTP signaling route and close all peers on shutdown. Returns the hub; ``hub.token`` is the pairing
    token (random unless given). Also stored on ``app.state.remote_hub``. Requires aiortc."""
    hub = RemoteHub(engine, token, **hub_options)
    app.state.remote_hub = hub
    app.include_router(http_router(hub))

    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(a):
        async with inner(a):
            yield
            await hub.close()

    app.router.lifespan_context = lifespan
    return hub
