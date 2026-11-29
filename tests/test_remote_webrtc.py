"""Two aiortc peers in one process: Pi hub (answerer or offerer) against a test client."""

import asyncio
import json

import pytest

pytest.importorskip("aiortc")

from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription  # noqa: E402

from stadionuhr.engine import Engine  # noqa: E402
from stadionuhr.remote.peer import RemoteHub  # noqa: E402
from stadionuhr.remote.signaling import InMemoryRelay, RelaySignaling  # noqa: E402
from stadionuhr.state import Scoreboard  # noqa: E402
from stadionuhr.transport import MockTransport  # noqa: E402

TOKEN = "tok-123"


class Client:
    def __init__(self):
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.open = asyncio.Event()
        self.channel = None

    def wire(self, channel):
        self.channel = channel
        channel.on("message", lambda raw: self.inbox.put_nowait(json.loads(raw)))
        channel.on("close", lambda: self.inbox.put_nowait({"type": "closed"}))
        if channel.readyState == "open":
            self.open.set()
        else:
            channel.on("open", self.open.set)

    async def make_offer(self):
        self.wire(self.pc.createDataChannel("su"))
        await self.pc.setLocalDescription(await self.pc.createOffer())
        return self.pc.localDescription

    async def accept(self, d):
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=d["sdp"], type=d["type"]))

    async def next(self, kind, timeout=10):
        async def pull():
            while True:
                m = await self.inbox.get()
                if m["type"] == kind:
                    return m
        return await asyncio.wait_for(pull(), timeout)

    def send(self, obj):
        self.channel.send(json.dumps(obj))


def new_engine():
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    return engine


async def with_running_engine(engine, fn):
    task = asyncio.create_task(engine.run())
    try:
        await fn()
    finally:
        task.cancel()


def test_answerer_state_and_stop_command():
    engine = new_engine()
    hub = RemoteHub(engine, TOKEN)

    async def scenario():
        client = Client()
        offer = await client.make_offer()
        await client.accept(await hub.handle_offer(offer.sdp, offer.type))
        await asyncio.wait_for(client.open.wait(), 10)
        client.send({"type": "auth", "token": TOKEN})
        assert (await client.next("auth"))["ok"] is True
        state = (await client.next("state"))["state"]
        assert state["clock"]["running"] is False
        client.send({"type": "cmd", "id": "a", "cmd": "start", "args": {}})
        assert (await client.next("ack"))["ok"] is True
        client.send({"type": "cmd", "id": "b", "cmd": "stop", "args": {"at_game_time": "11:11"}})
        ack = await client.next("ack")
        assert ack == {"type": "ack", "id": "b", "ok": True}
        assert engine.board.clock.running is False
        # a change made elsewhere is pushed without being asked for
        engine.board.goal("home")
        while True:
            st = (await client.next("state"))["state"]
            if st["home"]["score"] == 1:
                break
        assert st["clock"]["display"] == "11:11"
        await client.pc.close()
        await hub.close()

    asyncio.run(with_running_engine(engine, scenario))
    assert not hub.peers and not engine._listeners


def test_wrong_token_closes_channel_and_changes_nothing():
    engine = new_engine()
    hub = RemoteHub(engine, TOKEN)

    async def scenario():
        client = Client()
        offer = await client.make_offer()
        await client.accept(await hub.handle_offer(offer.sdp, offer.type))
        await asyncio.wait_for(client.open.wait(), 10)
        client.send({"type": "cmd", "id": "x", "cmd": "start", "args": {}})
        assert (await client.next("auth"))["ok"] is False
        await asyncio.wait_for(client.next("closed"), 10)
        assert engine.board.clock.running is False
        await client.pc.close()
        await hub.close()

    asyncio.run(with_running_engine(engine, scenario))


def test_silent_peer_is_dropped_after_auth_deadline():
    engine = new_engine()
    hub = RemoteHub(engine, TOKEN, auth_timeout_s=0.5)

    async def scenario():
        client = Client()
        offer = await client.make_offer()
        await client.accept(await hub.handle_offer(offer.sdp, offer.type))
        await asyncio.wait_for(client.open.wait(), 10)
        await asyncio.sleep(1.0)
        assert not hub.peers
        await client.pc.close()

    asyncio.run(scenario())


def test_pi_as_offerer():
    engine = new_engine()
    hub = RemoteHub(engine, TOKEN)

    async def scenario():
        client = Client()
        client.pc.on("datachannel", client.wire)
        offer = await hub.create_offer()
        await client.accept(offer)
        await client.pc.setLocalDescription(await client.pc.createAnswer())
        await hub.accept_answer(offer["peer"], client.pc.localDescription.sdp)
        await asyncio.wait_for(client.open.wait(), 10)
        client.send({"type": "auth", "token": TOKEN})
        assert (await client.next("auth"))["ok"] is True
        client.send({"type": "ping", "t": 1})
        assert (await client.next("pong"))["t"] == 1
        await client.pc.close()
        await hub.close()

    asyncio.run(scenario())


def test_peer_limit():
    from stadionuhr.remote.peer import TooManyPeers

    engine = new_engine()
    hub = RemoteHub(engine, TOKEN, max_peers=1)

    async def scenario():
        c1, c2 = Client(), Client()
        o1, o2 = await c1.make_offer(), await c2.make_offer()
        await hub.handle_offer(o1.sdp, o1.type)
        with pytest.raises(TooManyPeers):
            await hub.handle_offer(o2.sdp, o2.type)
        await c1.pc.close()
        await c2.pc.close()
        await hub.close()

    asyncio.run(scenario())


def test_relay_signaling_in_memory():
    engine = new_engine()
    hub = RemoteHub(engine, TOKEN)
    relay = InMemoryRelay()

    async def scenario():
        sig = RelaySignaling(hub, relay.pi)
        await sig.start()
        client = Client()
        offer = await client.make_offer()
        answer = await relay.request_answer(offer.sdp)
        assert answer["type"] == "answer"
        await client.accept({"sdp": answer["sdp"], "type": "answer"})
        await asyncio.wait_for(client.open.wait(), 10)
        client.send({"type": "auth", "token": TOKEN})
        assert (await client.next("auth"))["ok"] is True
        await client.pc.close()
        await sig.stop()
        await hub.close()
        assert relay.pi.connected is False

    asyncio.run(with_running_engine(engine, scenario))


def test_http_signaling_route_validates_input():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from stadionuhr.remote import mount_remote

    app = FastAPI()
    hub = mount_remote(app, new_engine())
    with TestClient(app) as c:
        assert c.post("/api/remote/offer", json={"type": "answer", "sdp": "x"}).status_code == 422
        assert c.post("/api/remote/offer", json={}).status_code == 422
    assert not hub.peers
