"""Strict fakes for the Bluetooth tests: a BlueZ backend that behaves like BlueZ (and refuses what BlueZ refuses) and a
pactl that models PipeWire's sink inputs. No D-Bus, bluetoothctl, systemctl or pactl is ever run."""

import json
import threading
import time

from stadionuhr.sound.bluetooth import ADDR_RE, BackendError
from stadionuhr.updater import Result

PHONE = "AA:BB:CC:DD:EE:01"
PHONE2 = "AA:BB:CC:DD:EE:02"


class FakeBlueZ:
    """One adapter (hci0) and its devices. Strict like BlueZ:

    * every address must be well formed, every device call needs a known device (DoesNotExist otherwise);
    * Discoverable/Pairable need Powered (org.bluez.Error.Failed "Not Powered" like BlueZ 5.66);
    * Connect needs a paired device in range; RemoveDevice forgets the device and its pairing;
    * AVRCP commands need a connected device with a media player; unknown commands fail;
    * pairing only goes through the agent: the agent must answer, a False answer leaves the device unpaired.

    ``slow`` (seconds) delays every call (a hung BlueZ); ``calls`` records every call in order.
    """

    def __init__(self, adapter=True, powered=False):
        self.mu = threading.Lock()
        self.has_adapter = adapter
        self.props = {"alias": "raspberrypi", "powered": powered, "discoverable": False, "pairable": False,
                      "discoverable_timeout": 180, "pairable_timeout": 0}
        self.devs: dict[str, dict] = {}
        self.players: dict[str, dict] = {}
        self.calls: list = []
        self.slow = 0.0
        self.handler = None
        self.opened = 0
        self.closed = 0
        self.fail_open = None
        self.fail = {}                    # call name -> BackendError name, once

    # ---- test helpers -------------------------------------------------------------------
    def add_paired(self, address, name, trusted=True, connected=False, player=None):
        self.devs[address] = {"address": address, "name": name, "paired": True, "trusted": trusted,
                              "connected": connected, "icon": "phone", "in_range": True}
        if player is not None:
            self.players[address] = dict(player)
        if self.handler is not None:
            self.handler.changed()                # BlueZ signals InterfacesAdded

    def phone_pairs(self, address, name, passkey=123456, kind="confirm"):
        """A phone in range asks to pair (numeric comparison): BlueZ asks the default agent and waits for the answer
        (on a thread, like BlueZ waits for the D-Bus reply). Returns the thread; ``result`` holds the answer."""
        assert self.props["pairable"] and self.props["discoverable"], "a phone only finds a discoverable, pairable adapter"
        self.devs.setdefault(address, {"address": address, "name": name, "paired": False, "trusted": False,
                                       "connected": False, "icon": "phone", "in_range": True})
        box = {}

        def go():
            fut = self.handler.agent_request(kind, address, name, passkey if kind == "confirm" else None)
            ok = fut.result(60)
            box["result"] = ok
            if ok:
                with self.mu:
                    self.devs[address]["paired"] = True
                self.handler.changed()
        t = threading.Thread(target=go, daemon=True)
        t.box = box
        t.start()
        return t

    def phone_connects(self, address, player=None):
        """A known phone reconnects by itself (BlueZ asks AuthorizeService for an untrusted one)."""
        d = self.devs[address]
        if not d["trusted"] and not self.handler.authorize_service(address, "0000110d-0000-1000-8000-00805f9b34fb"):
            return False
        d["connected"] = True
        if player is not None:
            self.players[address] = dict(player)
        self.handler.changed()
        return True

    # ---- the backend interface ---------------------------------------------------------------
    def _rec(self, *call):
        self.calls.append(call)
        if self.slow:
            time.sleep(self.slow)
        name = self.fail.pop(call[0], None)
        if name:
            raise BackendError(name, "fake failure")

    def _dev(self, address):
        assert ADDR_RE.match(address), address
        d = self.devs.get(address)
        if d is None:
            raise BackendError("org.bluez.Error.DoesNotExist", "Does Not Exist")
        return d

    def open(self, handler):
        self._rec("open")
        if self.fail_open:
            raise self.fail_open
        self.handler = handler
        self.opened += 1

    def close(self):
        self.closed += 1

    def adapter(self):
        self._rec("adapter")
        if not self.has_adapter:
            return None
        return {"address": "B8:27:EB:00:00:01", **{k: self.props[k] for k in ("alias", "powered", "discoverable", "pairable")}}

    def set_adapter(self, **props):
        self._rec("set_adapter", tuple(sorted(props.items())))
        if not self.has_adapter:
            raise BackendError("org.bluez.Error.NotReady", "no adapter")
        allowed = {"alias", "powered", "discoverable", "pairable", "discoverable_timeout", "pairable_timeout"}
        assert set(props) <= allowed, props
        powered = props.get("powered", self.props["powered"])
        if (props.get("discoverable") or props.get("pairable")) and not powered:
            raise BackendError("org.bluez.Error.Failed", "Not Powered")
        self.props.update(props)
        if not self.props["powered"]:
            self.props["discoverable"] = self.props["pairable"] = False

    def devices(self):
        self._rec("devices")
        with self.mu:
            return [{k: v for k, v in d.items() if k != "in_range"} for d in sorted(self.devs.values(), key=lambda d: d["address"])]

    def set_trusted(self, address, on):
        self._rec("set_trusted", address, on)
        self._dev(address)["trusted"] = bool(on)

    def connect(self, address, timeout):
        self._rec("connect", address)
        assert timeout > 0
        d = self._dev(address)
        if not d["paired"]:
            raise BackendError("org.bluez.Error.Failed", "not paired")
        if not d["in_range"]:
            raise BackendError("org.bluez.Error.Failed", "br-connection-page-timeout")
        if d["connected"]:
            raise BackendError("org.bluez.Error.AlreadyConnected", "Already Connected")
        d["connected"] = True

    def disconnect(self, address):
        self._rec("disconnect", address)
        d = self._dev(address)
        if not d["connected"]:
            raise BackendError("org.bluez.Error.NotConnected", "Not Connected")
        d["connected"] = False

    def remove(self, address):
        self._rec("remove", address)
        self._dev(address)
        del self.devs[address]
        self.players.pop(address, None)

    def player(self, address):
        self._rec("player", address)
        d = self._dev(address)
        if not d["connected"]:
            return None
        p = self.players.get(address)
        return dict(p) if p else None

    def player_cmd(self, address, cmd):
        self._rec("player_cmd", address, cmd)
        d = self._dev(address)
        if not d["connected"] or address not in self.players:
            raise BackendError("org.bluez.Error.NotAvailable", "no media player")
        assert cmd in ("play", "pause", "next", "previous"), cmd
        p = self.players[address]
        if cmd in ("play", "pause"):
            p["status"] = "playing" if cmd == "play" else "paused"
        elif cmd == "next":
            p["title"] = (p.get("title") or "") + " >"


class FakePactl:
    """PipeWire's pulse server for ``pactl``: sink inputs with properties, volume (percent) and mute. Strict: only the
    three commands the app uses, only known indexes, only ``N%`` volumes in 0..100, only 0/1 for mute."""

    def __init__(self):
        self.inputs: dict[int, dict] = {}
        self.calls: list = []
        self.mu = threading.Lock()

    def add_stream(self, idx, bluez=True, address="AA:BB:CC:DD:EE:01"):
        props = ({"node.name": f"bluez_input.{address.replace(':', '_')}.2", "api.bluez5.address": address,
                  "device.api": "bluez5", "media.class": "Stream/Output/Audio"} if bluez else
                 {"application.name": "mpv", "application.process.binary": "mpv", "media.name": "song.mp3"})
        self.inputs[idx] = {"props": props, "pct": 100, "mute": False}

    def __call__(self, args, timeout):
        assert isinstance(args, list) and all(isinstance(a, str) for a in args), args
        assert timeout and timeout > 0
        with self.mu:
            self.calls.append(list(args))
            if args == ["pactl", "--format=json", "list", "sink-inputs"]:
                return Result(0, json.dumps([{"index": i, "properties": v["props"], "mute": v["mute"]}
                                             for i, v in sorted(self.inputs.items())]), "")
            assert args[0] == "pactl" and len(args) == 4 and args[1] in ("set-sink-input-volume", "set-sink-input-mute"), args
            idx = int(args[2])
            if idx not in self.inputs:
                return Result(1, "", "Failure: No such entity")
            if args[1] == "set-sink-input-volume":
                assert args[3].endswith("%") and 0 <= int(args[3][:-1]) <= 100, args
                self.inputs[idx]["pct"] = int(args[3][:-1])
            else:
                assert args[3] in ("0", "1"), args
                self.inputs[idx]["mute"] = args[3] == "1"
            return Result(0, "", "")

    def audible(self, idx):
        v = self.inputs[idx]
        return 0 if v["mute"] else v["pct"]

    def sets(self):
        return [c for c in self.calls if c[1] != "--format=json"]
