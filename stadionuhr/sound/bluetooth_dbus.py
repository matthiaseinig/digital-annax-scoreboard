"""BlueZ over D-Bus with dbus-next (Debian: python3-dbus-next, installed by deploy/bluetooth.sh): the real backend of
``sound/bluetooth.py``. An asyncio loop on its own thread (``sound-bt-dbus``) owns the bus connection; the controller's
calls are handed to it and waited for with a timeout (CALL_TIMEOUT_S, Connect longer), so a hung BlueZ never blocks
anyone for longer than that. The pairing agent (org.bluez.Agent1, capability DisplayYesNo: numeric comparison on the
panel, nothing to type on the phone) lives on the same loop and waits for the panel's answer without blocking it.

No ``from __future__ import annotations`` here: dbus-next reads the D-Bus signatures from the annotations ('o', 'u').
"""

import asyncio
import concurrent.futures
import logging
import threading

from .bluetooth import (
    CALL_TIMEOUT_S,
    CONFIRM_TIMEOUT_S,
    BackendError,
    BackendUnavailable,
)

log = logging.getLogger(__name__)

BLUEZ = "org.bluez"
AGENT_PATH = "/org/stadionuhr/btagent"
CAPABILITY = "DisplayYesNo"
OPEN_TIMEOUT_S = 5.0
_ADAPTER_PROPS = {"alias": ("Alias", "s"), "powered": ("Powered", "b"), "discoverable": ("Discoverable", "b"),
                  "pairable": ("Pairable", "b"), "discoverable_timeout": ("DiscoverableTimeout", "u"),
                  "pairable_timeout": ("PairableTimeout", "u")}
_PLAYER_CMDS = {"play": "Play", "pause": "Pause", "next": "Next", "previous": "Previous"}
A2DP_SOURCE_UUID = "0000110a-0000-1000-8000-00805f9b34fb"   # the phone sends audio (the Pi is the sink)


def addr_of(path: str) -> str:
    """/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF -> AA:BB:CC:DD:EE:FF"""
    tail = str(path).rsplit("/", 1)[-1]
    return tail[4:].replace("_", ":").upper() if tail.startswith("dev_") else ""


def _v(props: dict, key: str, default=None):
    v = props.get(key)
    return default if v is None else getattr(v, "value", v)


class DbusBackend:
    def __init__(self, bus_address: str | None = None, call_timeout: float = CALL_TIMEOUT_S):
        self.bus_address, self.call_timeout = bus_address, call_timeout
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._bus = None
        self._handler = None
        self._adapter_path: str | None = None
        self._objects: dict = {}

    # ---- the loop thread ---------------------------------------------------------------
    def _run(self, coro, timeout: float):
        if self._loop is None:
            raise BackendError("closed", "not open")
        fut = asyncio.run_coroutine_threadsafe(asyncio.wait_for(coro, timeout), self._loop)
        try:
            return fut.result(timeout + 0.5)
        except (asyncio.TimeoutError, concurrent.futures.TimeoutError) as e:
            fut.cancel()
            raise BackendError("timeout", f"no answer within {timeout:.0f} s") from e

    def open(self, handler) -> None:
        try:
            import dbus_next  # noqa: F401
        except ImportError as e:
            raise BackendUnavailable("no_dbus") from e
        self._handler = handler
        if self._loop is None:
            self._loop = asyncio.new_event_loop()
            ready = threading.Event()

            def loop_main() -> None:
                asyncio.set_event_loop(self._loop)
                self._loop.call_soon(ready.set)
                self._loop.run_forever()
            self._thread = threading.Thread(target=loop_main, name="sound-bt-dbus", daemon=True)
            self._thread.start()
            ready.wait(2)
        try:
            self._run(self._aopen(), OPEN_TIMEOUT_S)
        except BackendError as e:
            raise BackendUnavailable("no_bluez" if e.name != "no_bus" else "no_bus") from e

    async def _aopen(self) -> None:
        from dbus_next import BusType, Message
        from dbus_next.aio import MessageBus
        if self._bus is None:
            try:
                bus = MessageBus(bus_address=self.bus_address) if self.bus_address else MessageBus(bus_type=BusType.SYSTEM)
                self._bus = await bus.connect()
            except Exception as e:
                raise BackendError("no_bus", str(e)) from e
            self._bus.export(AGENT_PATH, _make_agent(self))
            self._bus.add_message_handler(self._on_message)
            for rule in ("type='signal',sender='org.bluez',interface='org.freedesktop.DBus.Properties'",
                         "type='signal',sender='org.bluez',interface='org.freedesktop.DBus.ObjectManager'",
                         "type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',"
                         "member='NameOwnerChanged',arg0='org.bluez'"):
                await self._call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                                         interface="org.freedesktop.DBus", member="AddMatch", signature="s", body=[rule]))
        await self._call(Message(destination=BLUEZ, path="/org/bluez", interface="org.bluez.AgentManager1",
                                 member="RegisterAgent", signature="os", body=[AGENT_PATH, CAPABILITY]), ok=("AlreadyExists",))
        await self._call(Message(destination=BLUEZ, path="/org/bluez", interface="org.bluez.AgentManager1",
                                 member="RequestDefaultAgent", signature="o", body=[AGENT_PATH]))

    def _on_message(self, msg) -> None:
        from dbus_next import MessageType
        if msg.message_type != MessageType.SIGNAL:
            return
        h = self._handler
        if h is None:
            return
        if msg.member == "NameOwnerChanged" and msg.body and msg.body[0] == BLUEZ:
            h.backend_restarted()            # bluetoothd restarted (or stopped): it forgot our agent
        elif msg.interface in ("org.freedesktop.DBus.Properties", "org.freedesktop.DBus.ObjectManager"):
            h.changed()

    async def _call(self, msg, ok: tuple = ()):
        from dbus_next import MessageType
        reply = await self._bus.call(msg)
        if reply.message_type == MessageType.ERROR:
            name = reply.error_name or "org.bluez.Error.Failed"
            if any(name.endswith(o) for o in ok):
                return reply
            raise BackendError(name, str(reply.body[0]) if reply.body else "")
        return reply

    def close(self) -> None:
        loop = self._loop
        if loop is None:
            return
        try:
            if self._bus is not None:
                self._run(self._aclose(), 2)
        except BackendError:
            pass
        loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(2)
        self._loop = None

    async def _aclose(self) -> None:
        from dbus_next import Message
        try:
            await self._call(Message(destination=BLUEZ, path="/org/bluez", interface="org.bluez.AgentManager1",
                                     member="UnregisterAgent", signature="o", body=[AGENT_PATH]))
        except BackendError:
            pass
        self._bus.disconnect()
        self._bus = None

    # ---- objects ---------------------------------------------------------------------------
    async def _managed(self) -> dict:
        from dbus_next import Message
        reply = await self._call(Message(destination=BLUEZ, path="/", interface="org.freedesktop.DBus.ObjectManager",
                                         member="GetManagedObjects"))
        objs = reply.body[0] if reply.body else {}
        self._objects = objs
        adapters = sorted(p for p, ifs in objs.items() if "org.bluez.Adapter1" in ifs)
        self._adapter_path = adapters[0] if adapters else None
        return objs

    def adapter(self) -> dict | None:
        objs = self._run(self._managed(), self.call_timeout)
        if self._adapter_path is None:
            return None
        p = objs[self._adapter_path]["org.bluez.Adapter1"]
        return {"address": _v(p, "Address", ""), "alias": _v(p, "Alias", ""), "powered": bool(_v(p, "Powered", False)),
                "discoverable": bool(_v(p, "Discoverable", False)), "pairable": bool(_v(p, "Pairable", False))}

    def devices(self) -> list[dict]:
        """From the objects of the last adapter() call (the controller always calls adapter() first)."""
        out = []
        for path, ifs in self._objects.items():
            d = ifs.get("org.bluez.Device1")
            if d is None or (self._adapter_path and not path.startswith(self._adapter_path + "/")):
                continue
            uuids = [str(u).lower() for u in _v(d, "UUIDs", []) or []]
            out.append({"address": str(_v(d, "Address", addr_of(path))).upper(),
                        "name": str(_v(d, "Alias", "") or _v(d, "Name", "") or ""), "paired": bool(_v(d, "Paired", False)),
                        "trusted": bool(_v(d, "Trusted", False)), "connected": bool(_v(d, "Connected", False)),
                        "icon": str(_v(d, "Icon", "") or ""), "audio": A2DP_SOURCE_UUID in uuids, "path": path})
        out.sort(key=lambda d: d["address"])
        return out

    def _dev_path(self, address: str) -> str:
        for path, ifs in self._objects.items():
            d = ifs.get("org.bluez.Device1")
            if d is not None and str(_v(d, "Address", "")).upper() == address:
                return path
        if self._adapter_path is None:
            raise BackendError("org.bluez.Error.NotReady", "no adapter")
        return f"{self._adapter_path}/dev_{address.replace(':', '_')}"

    def set_adapter(self, **props) -> None:
        from dbus_next import Message, Variant

        async def go() -> None:
            if self._adapter_path is None:
                await self._managed()
            if self._adapter_path is None:
                raise BackendError("org.bluez.Error.NotReady", "no adapter")
            for k, value in props.items():
                name, sig = _ADAPTER_PROPS[k]
                await self._call(Message(destination=BLUEZ, path=self._adapter_path, interface="org.freedesktop.DBus.Properties",
                                         member="Set", signature="ssv", body=["org.bluez.Adapter1", name, Variant(sig, value)]))
        self._run(go(), self.call_timeout)

    def set_trusted(self, address: str, on: bool) -> None:
        from dbus_next import Message, Variant
        path = self._dev_path(address)
        self._run(self._call(Message(destination=BLUEZ, path=path, interface="org.freedesktop.DBus.Properties", member="Set",
                                     signature="ssv", body=["org.bluez.Device1", "Trusted", Variant("b", bool(on))])),
                  self.call_timeout)

    def _device_call(self, address: str, member: str, timeout: float) -> None:
        from dbus_next import Message
        path = self._dev_path(address)
        self._run(self._call(Message(destination=BLUEZ, path=path, interface="org.bluez.Device1", member=member)), timeout)

    def connect(self, address: str, timeout: float) -> None:
        self._device_call(address, "Connect", timeout)

    def disconnect(self, address: str) -> None:
        self._device_call(address, "Disconnect", self.call_timeout)

    def remove(self, address: str) -> None:
        from dbus_next import Message
        path = self._dev_path(address)
        if self._adapter_path is None:
            raise BackendError("org.bluez.Error.NotReady", "no adapter")
        self._run(self._call(Message(destination=BLUEZ, path=self._adapter_path, interface="org.bluez.Adapter1",
                                     member="RemoveDevice", signature="o", body=[path])), self.call_timeout)

    def _player_path(self, address: str) -> str | None:
        dev = self._dev_path(address)
        for path, ifs in sorted(self._objects.items()):
            if "org.bluez.MediaPlayer1" in ifs and path.startswith(dev + "/"):
                return path
        return None

    def player(self, address: str) -> dict | None:
        """AVRCP: from the objects of the last adapter() call (no extra BlueZ call)."""
        path = self._player_path(address)
        if path is None:
            return None
        p = self._objects[path]["org.bluez.MediaPlayer1"]
        track = _v(p, "Track", {}) or {}
        return {"status": str(_v(p, "Status", "") or ""), "title": str(_v(track, "Title", "") or ""),
                "artist": str(_v(track, "Artist", "") or ""), "album": str(_v(track, "Album", "") or "")}

    def player_cmd(self, address: str, cmd: str) -> None:
        from dbus_next import Message
        path = self._player_path(address)
        if path is None:
            raise BackendError("org.bluez.Error.NotAvailable", "no media player")
        self._run(self._call(Message(destination=BLUEZ, path=path, interface="org.bluez.MediaPlayer1",
                                     member=_PLAYER_CMDS[cmd])), self.call_timeout)

    # ---- agent helpers (on the loop) -------------------------------------------------------------
    async def name_of(self, path: str) -> str:
        from dbus_next import Message
        try:
            reply = await asyncio.wait_for(self._call(Message(
                destination=BLUEZ, path=path, interface="org.freedesktop.DBus.Properties", member="Get", signature="ss",
                body=["org.bluez.Device1", "Alias"])), 2)
            return str(getattr(reply.body[0], "value", "") or "")
        except (BackendError, asyncio.TimeoutError):
            return ""

    async def ask(self, kind: str, path: str, passkey=None) -> bool:
        h = self._handler
        if h is None:
            return False
        name = await self.name_of(path)
        fut = h.agent_request(kind, addr_of(path), name, passkey)
        try:
            return bool(await asyncio.wait_for(asyncio.wrap_future(fut), CONFIRM_TIMEOUT_S + 5))
        except asyncio.TimeoutError:
            return False


def _make_agent(backend: DbusBackend):
    from dbus_next import DBusError
    from dbus_next.service import ServiceInterface, method

    def rejected():
        return DBusError("org.bluez.Error.Rejected", "Rejected on the panel")

    class Agent(ServiceInterface):
        def __init__(self):
            super().__init__("org.bluez.Agent1")

        @method()
        def Release(self):
            log.info("bluetooth: agent released by BlueZ")

        @method()
        async def RequestConfirmation(self, device: "o", passkey: "u"):
            if not await backend.ask("confirm", device, passkey):
                raise rejected()

        @method()
        async def RequestAuthorization(self, device: "o"):
            if not await backend.ask("authorize", device):
                raise rejected()

        @method()
        def AuthorizeService(self, device: "o", uuid: "s"):
            h = backend._handler
            if h is None or not h.authorize_service(addr_of(device), uuid):
                raise rejected()

        @method()
        def RequestPinCode(self, device: "o") -> "s":
            raise rejected()             # legacy PIN pairing: never (numeric comparison or just works only)

        @method()
        def RequestPasskey(self, device: "o") -> "u":
            raise rejected()

        @method()
        def DisplayPasskey(self, device: "o", passkey: "u", entered: "q"):
            pass

        @method()
        def DisplayPinCode(self, device: "o", pincode: "s"):
            raise rejected()

        @method()
        def Cancel(self):
            h = backend._handler
            if h is not None:
                h.agent_cancel()

    return Agent()
