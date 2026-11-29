"""aiortc side: owns the peer connections and bridges data channels to ``commands.Session``.

Data channel only (no audio or video). Works as answerer (browser offers, the normal case) and as offerer
(``create_offer``), see docs/REMOTE-WEBRTC.md for why both exist.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from dataclasses import dataclass, field

from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription

from ..engine import Engine
from .commands import Dispatcher, Session

log = logging.getLogger("stadionuhr.remote")

CHANNEL_LABEL = "su"


class TooManyPeers(Exception):
    pass


@dataclass
class Peer:
    id: str
    pc: RTCPeerConnection
    session: Session | None = None
    channel: object | None = None
    timer: asyncio.Task | None = field(default=None, repr=False)


class RemoteHub:
    """``ice_servers``: STUN/TURN URLs. Default none: host candidates only, which is all a LAN needs and avoids
    aiortc's default of contacting stun.l.google.com (a DNS lookup and timeout on an offline Pi)."""

    def __init__(self, engine: Engine, token: str | None = None, ice_servers: tuple[str, ...] = (),
                 max_peers: int = 4, auth_timeout_s: float = 10.0):
        self.engine = engine
        self.token = token or secrets.token_urlsafe(16)
        self.ice_servers = ice_servers
        self.max_peers = max_peers
        self.auth_timeout_s = auth_timeout_s
        self.dispatcher = Dispatcher(engine)
        self.peers: dict[str, Peer] = {}
        self._listening = False

    # ---- peers ---------------------------------------------------------
    def _new_peer(self) -> Peer:
        if len(self.peers) >= self.max_peers:
            raise TooManyPeers(f"at most {self.max_peers} remote peers")
        cfg = RTCConfiguration(iceServers=[RTCIceServer(urls=u) for u in self.ice_servers])
        peer = Peer(secrets.token_hex(4), RTCPeerConnection(cfg))
        self.peers[peer.id] = peer

        @peer.pc.on("connectionstatechange")
        async def _state() -> None:
            if peer.pc.connectionState in ("failed", "closed"):
                await self._drop(peer)

        @peer.pc.on("datachannel")
        def _channel(channel) -> None:
            self._bind(peer, channel)

        peer.timer = asyncio.create_task(self._auth_deadline(peer))
        self._listen(True)
        return peer

    def _bind(self, peer: Peer, channel) -> None:
        peer.channel = channel

        def send(text: str) -> None:
            if channel.readyState == "open":
                channel.send(text)

        def close() -> None:
            asyncio.get_running_loop().call_soon(lambda: asyncio.ensure_future(self._drop(peer)))

        peer.session = Session(self.engine, self.dispatcher, self.token, send, close)

        @channel.on("message")
        def _message(raw) -> None:
            peer.session.on_message(raw)

        @channel.on("close")
        def _closed() -> None:
            asyncio.ensure_future(self._drop(peer))

    async def _auth_deadline(self, peer: Peer) -> None:
        await asyncio.sleep(self.auth_timeout_s)
        if peer.session is None or not peer.session.authed:
            log.info("remote peer %s dropped: no auth in %.0f s", peer.id, self.auth_timeout_s)
            await self._drop(peer)

    async def _drop(self, peer: Peer) -> None:
        if self.peers.pop(peer.id, None) is None:
            return
        if peer.timer and peer.timer is not asyncio.current_task():
            peer.timer.cancel()
        if not self.peers:
            self._listen(False)  # before the await: a cancelled drop must not leave the listener behind
        with contextlib.suppress(Exception):
            await peer.pc.close()

    def _listen(self, on: bool) -> None:
        if on and not self._listening:
            self.engine.add_listener(self._on_event)
            self._listening = True
        elif not on and self._listening:
            self.engine.remove_listener(self._on_event)
            self._listening = False

    def _on_event(self, event: dict) -> None:
        for peer in list(self.peers.values()):
            if peer.session:
                peer.session.on_event(event)

    # ---- signaling entry points ---------------------------------------
    async def handle_offer(self, sdp: str, type_: str = "offer") -> dict:
        """Answerer: browser offer in, answer out (non-trickle, candidates are inside the SDP)."""
        peer = self._new_peer()
        try:
            await peer.pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type=type_))
            await peer.pc.setLocalDescription(await peer.pc.createAnswer())
        except Exception:
            await self._drop(peer)
            raise
        d = peer.pc.localDescription
        return {"sdp": d.sdp, "type": d.type, "peer": peer.id}

    async def create_offer(self) -> dict:
        """Offerer: the Pi opens the channel, the browser answers. Finish with ``accept_answer``."""
        peer = self._new_peer()
        self._bind(peer, peer.pc.createDataChannel(CHANNEL_LABEL, ordered=True))
        await peer.pc.setLocalDescription(await peer.pc.createOffer())
        d = peer.pc.localDescription
        return {"sdp": d.sdp, "type": d.type, "peer": peer.id}

    async def accept_answer(self, peer_id: str, sdp: str) -> None:
        peer = self.peers.get(peer_id)
        if peer is None:
            raise KeyError(peer_id)
        await peer.pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="answer"))

    async def close(self) -> None:
        for peer in list(self.peers.values()):
            await self._drop(peer)
