"""The real D-Bus backend (sound/bluetooth_dbus.py) against a fake BlueZ on a private dbus-daemon: the same messages
BlueZ answers (ObjectManager, Adapter1 and Device1 properties, Connect, RemoveDevice, MediaPlayer1, AgentManager1), and
the pairing agent called back by "BlueZ". Never the system bus. Skipped where dbus-next or dbus-daemon is missing
(the Pi gets python3-dbus-next from deploy/bluetooth.sh)."""
import asyncio
import shutil
import subprocess
import threading

import pytest

dbus_next = pytest.importorskip("dbus_next")
if shutil.which("dbus-daemon") is None:
    pytest.skip("dbus-daemon missing", allow_module_level=True)

from bt_fakes import FakePactl  # noqa: E402
from dbus_next import (  # noqa: E402
    DBusError,
    Message,
    MessageType,
    PropertyAccess,
    Variant,
)
from dbus_next.aio import MessageBus  # noqa: E402
from dbus_next.service import ServiceInterface, dbus_property, method  # noqa: E402

from stadionuhr.sound.bluetooth import BackendError, Bluetooth  # noqa: E402
from stadionuhr.sound.bluetooth_dbus import AGENT_PATH, DbusBackend  # noqa: E402

PHONE = "AA:BB:CC:DD:EE:01"
DEV = "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_01"
CONF = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:path={sock}</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/></policy></busconfig>"""


class Adapter(ServiceInterface):
    def __init__(self, fake):
        super().__init__("org.bluez.Adapter1")
        self.fake = fake
        self.p = {"Address": "B8:27:EB:00:00:01", "Alias": "raspberrypi", "Powered": False, "Discoverable": False,
                  "Pairable": False, "DiscoverableTimeout": 180, "PairableTimeout": 0}

    @method()
    def RemoveDevice(self, device: "o"):
        if device not in self.fake.devices:
            raise DBusError("org.bluez.Error.DoesNotExist", "Does Not Exist")
        self.fake.removed.append(device)
        del self.fake.devices[device]
        self.fake.bus.unexport(device)                 # BlueZ drops the object (InterfacesRemoved)
        if self.fake.players.pop(device, None) is not None:
            self.fake.bus.unexport(device + "/player0")

    def _set(self, k, v):
        if k in ("Discoverable", "Pairable") and v and not self.p["Powered"]:
            raise DBusError("org.bluez.Error.Failed", "Not Powered")
        self.p[k] = v
        self.fake.sets.append((k, v))

    @dbus_property(access=PropertyAccess.READ)
    def Address(self) -> "s":
        return self.p["Address"]

    @dbus_property()
    def Alias(self) -> "s":
        return self.p["Alias"]

    @Alias.setter
    def Alias(self, v: "s"):
        self._set("Alias", v)

    @dbus_property()
    def Powered(self) -> "b":
        return self.p["Powered"]

    @Powered.setter
    def Powered(self, v: "b"):
        self._set("Powered", v)

    @dbus_property()
    def Discoverable(self) -> "b":
        return self.p["Discoverable"]

    @Discoverable.setter
    def Discoverable(self, v: "b"):
        self._set("Discoverable", v)

    @dbus_property()
    def Pairable(self) -> "b":
        return self.p["Pairable"]

    @Pairable.setter
    def Pairable(self, v: "b"):
        self._set("Pairable", v)

    @dbus_property()
    def DiscoverableTimeout(self) -> "u":
        return self.p["DiscoverableTimeout"]

    @DiscoverableTimeout.setter
    def DiscoverableTimeout(self, v: "u"):
        self._set("DiscoverableTimeout", v)

    @dbus_property()
    def PairableTimeout(self) -> "u":
        return self.p["PairableTimeout"]

    @PairableTimeout.setter
    def PairableTimeout(self, v: "u"):
        self._set("PairableTimeout", v)


class Device(ServiceInterface):
    def __init__(self, fake, address, alias):
        super().__init__("org.bluez.Device1")
        self.fake = fake
        self.p = {"Address": address, "Alias": alias, "Paired": True, "Trusted": False, "Connected": False,
                  "Icon": "phone", "UUIDs": ["0000110a-0000-1000-8000-00805f9b34fb"]}

    @method()
    def Connect(self):
        self.fake.log.append("Connect")
        self.p["Connected"] = True

    @method()
    def Disconnect(self):
        if not self.p["Connected"]:
            raise DBusError("org.bluez.Error.NotConnected", "Not Connected")
        self.fake.log.append("Disconnect")
        self.p["Connected"] = False

    @dbus_property()
    def Trusted(self) -> "b":
        return self.p["Trusted"]

    @Trusted.setter
    def Trusted(self, v: "b"):
        self.p["Trusted"] = v

    @dbus_property(access=PropertyAccess.READ)
    def Address(self) -> "s":
        return self.p["Address"]

    @dbus_property(access=PropertyAccess.READ)
    def Alias(self) -> "s":
        return self.p["Alias"]

    @dbus_property(access=PropertyAccess.READ)
    def Paired(self) -> "b":
        return self.p["Paired"]

    @dbus_property(access=PropertyAccess.READ)
    def Connected(self) -> "b":
        return self.p["Connected"]

    @dbus_property(access=PropertyAccess.READ)
    def Icon(self) -> "s":
        return self.p["Icon"]

    @dbus_property(access=PropertyAccess.READ)
    def UUIDs(self) -> "as":
        return self.p["UUIDs"]


class Player(ServiceInterface):
    def __init__(self, fake):
        super().__init__("org.bluez.MediaPlayer1")
        self.fake = fake
        self.status = "playing"

    @method()
    def Play(self):
        self.fake.log.append("Play")
        self.status = "playing"

    @method()
    def Pause(self):
        self.fake.log.append("Pause")
        self.status = "paused"

    @method()
    def Next(self):
        self.fake.log.append("Next")

    @method()
    def Previous(self):
        self.fake.log.append("Previous")

    @dbus_property(access=PropertyAccess.READ)
    def Status(self) -> "s":
        return self.status

    @dbus_property(access=PropertyAccess.READ)
    def Track(self) -> "a{sv}":
        return {"Title": Variant("s", "Thunderstruck"), "Artist": Variant("s", "AC/DC")}


class AgentManager(ServiceInterface):
    def __init__(self, fake):
        super().__init__("org.bluez.AgentManager1")
        self.fake = fake

    @method()
    def RegisterAgent(self, agent: "o", capability: "s"):
        self.fake.agent = (agent, capability)

    @method()
    def RequestDefaultAgent(self, agent: "o"):
        self.fake.default = agent

    @method()
    def UnregisterAgent(self, agent: "o"):
        self.fake.agent = None


class FakeBluezService:
    """Owns org.bluez on the private bus (its own loop thread). dbus-next itself answers ObjectManager.GetManagedObjects
    at "/" with every exported object and its properties, as BlueZ does."""

    def __init__(self, address):
        self.address = address
        self.adapter = Adapter(self)
        self.devices = {}
        self.players = {}
        self.sets, self.log, self.removed = [], [], []
        self.agent = self.default = self.agent_owner = None
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.run(self._start())

    def run(self, coro, timeout=5):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    async def _start(self):
        self.bus = await MessageBus(bus_address=self.address).connect()

        def watch(msg):
            if msg.member == "RegisterAgent":
                self.agent_owner = msg.sender
        self.bus.add_message_handler(watch)
        self.bus.export("/org/bluez", AgentManager(self))
        self.bus.export("/org/bluez/hci0", self.adapter)
        await self.bus.request_name("org.bluez")

    def add_device(self, path, address, alias, player=False):
        async def go():
            d = Device(self, address, alias)
            self.devices[path] = d
            self.bus.export(path, d)
            if player:
                p = Player(self)
                self.players[path] = p
                self.bus.export(path + "/player0", p)
        self.run(go())

    def ask_agent(self, member, signature, body):
        async def go():
            reply = await self.bus.call(Message(destination=self.agent_owner, path=AGENT_PATH, interface="org.bluez.Agent1",
                                                member=member, signature=signature, body=body))
            return reply.message_type == MessageType.METHOD_RETURN, reply.error_name
        return self.run(go(), 40)

    def restart(self):
        """bluetoothd restarts: the name goes away and comes back; BlueZ forgets every agent."""
        async def go():
            self.agent = self.default = None
            await self.bus.release_name("org.bluez")
            await self.bus.request_name("org.bluez")
        self.run(go())

    def close(self):
        self.loop.call_soon_threadsafe(self.bus.disconnect)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(2)


@pytest.fixture
def bus(tmp_path):
    sock = tmp_path / "bus"
    conf = tmp_path / "bus.conf"
    conf.write_text(CONF.format(sock=sock))
    proc = subprocess.Popen(["dbus-daemon", f"--config-file={conf}", "--nofork", "--print-address"],
                            stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
    address = proc.stdout.readline().decode().strip()
    assert address.startswith("unix:"), address
    fake = FakeBluezService(address)
    try:
        yield address, fake
    finally:
        fake.close()
        proc.kill()
        proc.wait(5)


def test_backend_drives_bluez_over_dbus_and_answers_as_agent(bus, tmp_path):
    address, fake = bus
    fake.add_device(DEV, PHONE, "Jonas iPhone", player=True)
    be = DbusBackend(bus_address=address)
    bt = Bluetooth(tmp_path, be, run=FakePactl(), start_thread=False)
    try:
        bt.start()
        assert fake.agent == (AGENT_PATH, "DisplayYesNo") and fake.default == AGENT_PATH
        assert ("Alias", "Stadion") in fake.sets and fake.adapter.p["Powered"] and not fake.adapter.p["Discoverable"]
        st = bt.status()
        assert st["available"] and st["name"] == "Stadion"
        assert [(d["address"], d["name"]) for d in st["devices"]] == [(PHONE, "Jonas iPhone")]
        # pairing mode, then the agent: BlueZ asks for numeric comparison, the panel accepts
        bt.start_pairing()
        assert fake.adapter.p["Discoverable"] and fake.adapter.p["Pairable"] and fake.adapter.p["DiscoverableTimeout"] == 120
        result = {}
        t = threading.Thread(target=lambda: result.update(r=fake.ask_agent("RequestConfirmation", "ou", [DEV, 4711])))
        t.start()
        for _ in range(400):
            if bt.status()["request"]:
                break
            threading.Event().wait(0.01)
        req = bt.status()["request"]
        assert req["name"] == "Jonas iPhone" and req["passkey"] == "004711" and req["address"] == PHONE
        bt.confirm(req["id"], True)
        t.join(10)
        assert result["r"] == (True, None)
        assert fake.ask_agent("AuthorizeService", "os", [DEV, "0000110d-0000-1000-8000-00805f9b34fb"]) == (True, None)
        assert fake.ask_agent("RequestPinCode", "o", [DEV])[1] == "org.bluez.Error.Rejected"
        bt.tick()                                    # paired and accepted: trusted, pairing mode ends
        assert fake.devices[DEV].p["Trusted"] is True and not fake.adapter.p["Discoverable"]
        # a request after pairing mode is rejected by the agent at once
        assert fake.ask_agent("RequestConfirmation", "ou", [DEV, 1]) == (False, "org.bluez.Error.Rejected")
        # connect, AVRCP, disconnect, remove
        assert bt.connect(PHONE) == {"ok": True, "connected": PHONE}
        assert bt.status()["player"] == {"status": "playing", "title": "Thunderstruck", "artist": "AC/DC"}
        bt.control("playpause")
        bt.control("next")
        bt.disconnect(PHONE)
        assert fake.log == ["Connect", "Pause", "Next", "Disconnect"]
        with pytest.raises(BackendError) as e:
            be.disconnect(PHONE)
        assert e.value.name == "org.bluez.Error.NotConnected"
        bt.remove(PHONE)
        assert fake.removed == [DEV] and bt.status()["devices"] == []
    finally:
        bt.close()
    assert fake.agent is None                        # unregistered on close


def test_a_bluez_restart_registers_the_agent_again(bus, tmp_path):
    address, fake = bus
    bt = Bluetooth(tmp_path, DbusBackend(bus_address=address), run=FakePactl(), start_thread=False)
    try:
        bt.start()
        assert fake.agent == (AGENT_PATH, "DisplayYesNo")
        fake.adapter.p["Alias"] = "raspberrypi"
        fake.restart()
        for _ in range(300):
            if bt._reopen:
                break
            threading.Event().wait(0.01)
        assert bt._reopen, "NameOwnerChanged of org.bluez not seen"
        bt.tick()
        assert fake.agent == (AGENT_PATH, "DisplayYesNo") and fake.default == AGENT_PATH
        assert fake.adapter.p["Alias"] == "Stadion"
    finally:
        bt.close()


def test_a_hung_bluez_call_times_out(bus):
    address, fake = bus
    be = DbusBackend(bus_address=address, call_timeout=0.3)

    class H:
        def changed(self):
            pass

    be.open(H())
    try:
        async def hang():
            await asyncio.sleep(5)
        with pytest.raises(BackendError) as e:
            be._run(hang(), 0.3)
        assert e.value.name == "timeout"
    finally:
        be.close()

