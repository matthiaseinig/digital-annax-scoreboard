"""Issue #236: Daslight found, but no Touch buttons. The show.json variants Daslight 5 can send, the diagnosis on the
device, the capture download, the role mapping across shows, and the simulator's Eisdisco and empty shows.

Variants kept (docs/LIGHTS.md, "show.json variants"): remote JSON version 3 (``uid`` and ``stateBoolean``, the other
branch of ``QDasJsonControl::writeShow`` in the Daslight 5 binary), the type in other letter case, and large answers in
several chunks and TCP segments. Nested controls are not a Daslight format (``generateShowFile`` loops pages, then
their controls); they only have to show up in the diagnosis instead of as an empty list. No network beyond 127.0.0.1.
"""
import base64
import copy
import json
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sound_fakes import make_service

from stadionuhr.engine import Engine
from stadionuhr.lights import touch
from stadionuhr.lights.driver import CONFIRMED, DriverError, TouchDriver
from stadionuhr.lights.service import LightService
from stadionuhr.lights.settings import LightSettings
from stadionuhr.lights.sim import (
    SHOWS,
    DaslightSimulator,
    as_version3,
    qt_json,
    sample_show,
)
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

FIX = Path(__file__).parent / "fixtures" / "daslight"
CAPTURED = json.loads((FIX / "show-erste-neu.json").read_bytes())
TORJUBEL = "c0ca0eb2-ecee-4e6d-88dc-92c62948e995"
LOCAL = ("127.0.0.1", 5000)


def drv(sim: DaslightSimulator, **kw) -> TouchDriver:
    kw.setdefault("timeout_s", 1.0)
    kw.setdefault("probe_wait_s", 0.5)
    kw.setdefault("read_timeout_s", 2.0)
    return TouchDriver("127.0.0.1", sim.discovery_port, sim.tcp_port, **kw)


# ---- codec: the variants --------------------------------------------------------------------------------------------

def test_version3_show_keeps_every_button():
    v2, v3 = touch.buttons(CAPTURED), touch.buttons(as_version3(CAPTURED))
    assert len(v2) == 7 and v3 == v2                     # same uuids, labels, states and grid
    assert touch.summarize(as_version3(CAPTURED))["json_version"] == 3
    assert touch.summarize(CAPTURED)["json_version"] == 2


def test_version3_press_sends_uuid_and_stateBoolean_in_the_show_style():
    control = touch.index_controls(as_version3(CAPTURED))[TORJUBEL]
    assert "uid" in control and "uuid" not in control
    body = json.loads(touch.build_button_update(control, True))
    # Daslight reads update.json by "uuid" in every version (QDasJsonControl::updateApp)
    assert body == {"controls": [{"uuid": TORJUBEL, "stateBoolean": "on"}]}
    changes = touch.apply_update(touch.index_controls(as_version3(CAPTURED)), body)
    assert changes == [{"uuid": TORJUBEL, "known": True, "after": {"stateBoolean": "on"}}]


@pytest.mark.parametrize("kind", ["Button", "BUTTON", " button "])
def test_button_type_in_any_letter_case(kind):
    show = copy.deepcopy(CAPTURED)
    for c in show["pages"][0]["controls"]:
        c["type"] = kind
    assert len(touch.buttons(show)) == 7
    assert json.loads(touch.build_button_update(touch.index_controls(show)[TORJUBEL], True))["controls"][0]["state"] == "on"


def test_other_control_types_are_counted_but_not_buttons():
    show = copy.deepcopy(CAPTURED)
    show["pages"][0]["controls"].append({"uuid": str(uuid.uuid4()), "type": "vslider", "label": "Fader", "value": 0.5})
    show["pages"][0]["controls"].append({"uuid": str(uuid.uuid4()), "type": "static", "label": "Text"})
    s = touch.summarize(show)
    assert s["by_type"] == {"button": 7, "static": 1, "vslider": 1} and s["buttons"] == 7 and s["problem"] is None


def _show(*controls, pages=True):
    return {"projectName": "P", "pages": [{"label": "Seite 1", "uuid": "p1", "controls": list(controls)}] if pages else []}


@pytest.mark.parametrize("show,problem", [
    (_show(pages=False), "no_pages"),
    ({"projectName": "P"}, "no_pages"),
    (_show(), "empty"),
    (_show({"uuid": "f", "type": "vslider", "label": "Fader"}), "no_buttons"),
    (_show({"id": "x", "type": "button", "label": "A"}), "format"),          # a control without uuid or uid
    ({"projectName": "P", "pages": [{"label": "S", "uuid": "p",                # nested: not a Daslight format, seen
                                     "groups": [{"controls": [{"uuid": "a", "type": "button", "label": "A"}]}]}]},
     "format"),
])
def test_summary_names_why_there_is_no_button(show, problem):
    s = touch.summarize(show)
    assert s["buttons"] == 0 and s["problem"] == problem


def test_summary_of_the_rink_show_and_the_eisdisco_show():
    rink = touch.summarize(CAPTURED)
    assert rink == {"project": "20261010_erste_neu", "pages": 1, "page_labels": ["Seite 2 (2)"], "controls": 7,
                    "by_type": {"button": 7}, "buttons": 7, "json_version": 2, "unreadable": 0, "outside": 0,
                    "duplicates": [], "problem": None}
    disco = touch.summarize(sample_show("eisdisco"))
    assert disco["project"] == "Eisdisco" and disco["buttons"] == 2 and disco["duplicates"] == ["Schaltfläche"]
    assert disco["problem"] is None


def test_large_show_in_several_chunks_reassembles_byte_by_byte():
    show = copy.deepcopy(CAPTURED)
    show["fixtures"] = [{"label": f"par {i:04d} " + "x" * 60, "patch": {"universe": 1, "channel": i}} for i in range(1200)]
    data = qt_json(show)
    assert len(data) > 2 * touch.MAX_CHUNK
    wire = touch.build_response("show.json", data)
    asm, files = touch.FrameAssembler(), []
    for i in range(0, len(wire), 997):
        files += [e for e in asm.push(wire[i:i + 997]) if e["type"] == "file"]
    assert len(files) == 1 and files[0]["data"] == data
    assert files[0]["chunks"] == -(-len(data) // touch.MAX_CHUNK) >= 3
    assert len(touch.buttons(touch.parse_json(files[0]["data"]))) == 7


def endless(name: str, size: int, chunk: int = touch.MAX_CHUNK) -> bytes:
    """``size`` bytes of a file that never ends: every frame says "more" (a peer that never stops)."""
    out = bytearray()
    for off in range(0, size, chunk):
        n = min(chunk, size - off)
        out += touch._header(touch.OP_RESPONSE, name, n, more=True) + b"x" * n
    return bytes(out)


def test_assembler_caps_a_file_that_never_ends_and_drops_what_it_held():
    asm = touch.FrameAssembler(max_file=1000)
    asm.push(endless("show.json", 600, chunk=600))
    assert asm.sizes == {"show.json": 600} and asm.partial
    with pytest.raises(touch.FrameTooLarge, match="show.json.*1000 Bytes"):
        asm.push(endless("show.json", 600, chunk=600))
    assert asm.pending() == 0 and asm.partial == {} and asm.sizes == {}
    data = b"y" * 1000                                     # exactly the cap is fine, and the assembler goes on
    files = [e for e in asm.push(touch.build_response("show.json", data, chunk=400)) if e["type"] == "file"]
    assert [f["data"] for f in files] == [data] and asm.sizes == {}


def test_assembler_cap_is_a_running_total_across_names():
    asm = touch.FrameAssembler(max_file=1000, max_pending=100)
    for i in range(3):                                     # three names, 900 bytes in all: kept
        asm.push(endless(f"f{i}.json", 300, chunk=300))
    assert asm.total == 900 and len(asm.partial) == 3
    with pytest.raises(touch.FrameTooLarge, match="1000 Bytes"):
        asm.push(endless("f3.json", 300, chunk=300))       # each name under the cap, the total over it
    assert asm.total == 0 and asm.partial == {} and asm.pending() == 0


def test_assembler_refuses_many_names_each_under_the_cap():
    asm = touch.FrameAssembler()
    with pytest.raises(touch.FrameTooLarge, match="offene Dateien"):
        asm.push(b"".join(endless(f"n{i:03d}", 100, chunk=100) for i in range(200)))
    assert asm.partial == {} and asm.total == 0 and asm.pending() == 0


def test_assembler_counts_the_unparsed_buffer():
    asm = touch.FrameAssembler(max_file=1000)
    asm.push(endless("show.json", 600, chunk=600))
    half = touch._header(touch.OP_RESPONSE, "show.json", 900, more=True) + b"z" * 500   # frame still incomplete
    with pytest.raises(touch.FrameTooLarge):
        asm.push(half)
    assert asm.pending() == 0 and asm.partial == {}


def test_assembler_drops_names_it_does_not_expect():
    asm = touch.FrameAssembler(names=touch.EXPECTED_FILES)
    stream = b"".join(endless(f"junk{i}", 50_000) for i in range(200))   # 10 MB under 200 names
    stream += touch.build_response("show.json", b"{}")
    events = asm.push(stream)
    assert [e["name"] for e in events if e["type"] == "file"] == ["show.json"]
    assert asm.partial == {} and asm.total == 0 and asm.stats["dropped"] == 200 * 50_000


def test_assembler_default_cap_is_4_mib():
    assert touch.MAX_FILE == 4 * 1024 * 1024 and touch.FrameAssembler().max_file == touch.MAX_FILE
    asm = touch.FrameAssembler()
    with pytest.raises(touch.FrameTooLarge):
        asm.push(endless("show.json", touch.MAX_FILE + touch.MAX_CHUNK))
    assert asm.pending() == 0 and asm.partial == {}


# ---- driver and simulator ------------------------------------------------------------------------------------------

def test_driver_reads_a_large_show_sent_in_full_chunks_and_small_tcp_segments():
    show = copy.deepcopy(sample_show())
    show["fixtures"] = [{"label": f"par {i:04d} " + "y" * 60, "patch": {"universe": 1, "channel": i}} for i in range(1000)]
    with DaslightSimulator(show, chunk=touch.MAX_CHUNK, segment=4096) as sim:
        d = drv(sim, read_timeout_s=5.0)
        d.connect()
        assert len(d.buttons()) == 7 and d.last_show_chunks >= 2 and len(d.last_show) > touch.MAX_CHUNK
        d.close()


def test_driver_against_a_version3_daslight_lists_and_presses():
    with DaslightSimulator(json_version=3) as sim:
        d = drv(sim)
        d.connect()
        assert [b["label"] for b in d.buttons()] == [b["label"] for b in touch.buttons(CAPTURED)]
        assert b'"uid"' in d.last_show and b'"uuid": "c0ca' not in d.last_show
        assert d.diagnosis()["json_version"] == 3
        assert d.press_and_confirm(TORJUBEL, True, confirm_s=0.05) == CONFIRMED
        assert sim.on_buttons() == ["Torjubel"]
        assert sim.updates[-1] == {"controls": [{"uuid": TORJUBEL, "stateBoolean": "on"}]}
        d.close()


def test_version3_simulator_ignores_a_state_key_like_daslight():
    with DaslightSimulator(json_version=3) as sim:
        d = drv(sim)
        d.connect()
        d._send(touch.build_request("update.json", json.dumps({"controls": [{"uuid": TORJUBEL, "state": "on"}]}).encode()))
        d.refresh()
        assert sim.on_buttons() == []
        d.close()


def test_simulator_serves_the_eisdisco_and_the_empty_show_and_switches():
    assert set(SHOWS) == {"rink", "eisdisco", "empty"}
    with DaslightSimulator(sample_show("eisdisco")) as sim:
        d = drv(sim)
        d.connect()
        assert d.project == "Eisdisco" and [b["label"] for b in d.buttons()] == ["Schaltfläche", "Schaltfläche"]
        sim.set_show("empty")
        d.refresh()
        assert d.buttons() == [] and d.diagnosis()["problem"] == "empty"
        sim.set_show("rink")
        d.refresh()
        assert len(d.buttons()) == 7
        d.close()


def test_simulator_cli_takes_a_show_name(monkeypatch):
    from stadionuhr.lights import sim as simmod
    seen = {}

    class Stop(Exception):
        pass

    class Fake:
        def __init__(self, show, *a, **kw):
            seen["show"], seen["kw"] = show, kw
            self.discovery_port = self.tcp_port = 0

        def close(self):
            pass
    monkeypatch.setattr(simmod, "DaslightSimulator", Fake)
    monkeypatch.setattr(simmod.time, "sleep", lambda s: (_ for _ in ()).throw(KeyboardInterrupt))
    simmod.main(["--show", "eisdisco", "--json-version", "3"])
    assert seen["show"]["projectName"] == "Eisdisco" and seen["kw"]["json_version"] == 3


def test_driver_goes_offline_with_a_german_message_when_daslight_never_ends_its_answer():
    with DaslightSimulator() as sim:
        def flood(conn, name, body):
            if name == "show.json":
                sim._send(conn, endless("show.json", touch.MAX_FILE + 2 * touch.MAX_CHUNK))
        sim._handle = flood
        d = drv(sim, read_timeout_s=10.0)
        with pytest.raises(DriverError) as e:
            d.connect()
        assert e.value.code == "offline" and "zu große Antwort" in str(e.value) and "Daslight neu starten" in str(e.value)
        assert not d.connected and d.asm.pending() == 0 and d.asm.partial == {}


def test_driver_keeps_nothing_of_files_it_did_not_ask_for():
    with DaslightSimulator() as sim:
        real = sim._handle

        def noisy(conn, name, body):
            if name == "show.json":
                for i in range(100):                       # 6.5 MB under other names before the answer
                    sim._send(conn, endless(f"other{i}.json", touch.MAX_CHUNK))
            real(conn, name, body)
        sim._handle = noisy
        d = drv(sim, read_timeout_s=10.0)
        d.connect()
        assert len(d.buttons()) == 7 and d.asm.partial == {} and d.asm.stats["dropped"] == 100 * touch.MAX_CHUNK
        d.close()


def test_driver_keeps_the_diagnosis_until_the_show_changes(monkeypatch):
    calls = []
    real = touch.summarize
    monkeypatch.setattr(touch, "summarize", lambda show: calls.append(1) or real(show))
    with DaslightSimulator() as sim:
        d = drv(sim)
        d.connect()
        first = d.diagnosis()
        d.refresh()
        d.refresh()
        assert d.diagnosis() is first and len(calls) == 1          # same bytes: not read again
        sim.set_show("eisdisco")
        d.refresh()
        second = d.diagnosis()
        assert second is not first and second["project"] == "Eisdisco" and len(calls) == 2
        d.close()


# ---- service and API: diagnosis, capture, mapping across shows ------------------------------------------------------

@pytest.fixture
def rig(tmp_path):
    sims = []

    def make(sim=None):
        sim = sim or DaslightSimulator()
        sims.append(sim)
        lights = LightService.with_simulator(LightSettings(tmp_path / "data"), sim=sim)
        engine = Engine(MockTransport(), Scoreboard())
        app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", lights=lights,
                         sound=make_service(tmp_path / "snd"))
        op = TestClient(app, client=LOCAL)
        op.__enter__()
        admin = TestClient(app, client=LOCAL)
        admin.__enter__()
        assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        sims.append((lights, op, admin))
        return sim, lights, op, admin
    yield make
    for x in sims:
        if isinstance(x, tuple):
            x[1].__exit__(None, None, None)
            x[2].__exit__(None, None, None)
            x[0].close()


def wait_for(c, pred, timeout=8.0):
    deadline = time.monotonic() + timeout
    while True:
        s = c.get("/api/light/status").json()
        if pred(s):
            return s
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out: {s}")
        time.sleep(0.05)


def test_status_carries_the_diagnosis_of_the_live_show(rig):
    _sim, _lights, op, _admin = rig()
    s = wait_for(op, lambda s: s["connection"] == "online")
    d = s["diag"]
    assert d["project"] == "20261010_erste_neu" and d["buttons"] == 7 and d["pages"] == 1
    assert d["by_type"] == {"button": 7} and d["problem"] is None and d["read_at"].endswith("Z")
    assert s["name"] == "SIMULATOR"


def test_empty_show_is_online_with_problem_and_no_buttons(rig):
    _sim, _lights, op, _admin = rig(DaslightSimulator(sample_show("empty")))
    s = wait_for(op, lambda s: s["connection"] == "online")
    assert s["buttons"] == [] and s["diag"]["problem"] == "empty" and s["diag"]["project"] == "Neue Show"


def test_version3_daslight_shows_its_buttons_in_the_status(rig):
    _sim, _lights, op, _admin = rig(DaslightSimulator(json_version=3))
    s = wait_for(op, lambda s: s["connection"] == "online")
    assert len(s["buttons"]) == 7 and s["diag"]["json_version"] == 3
    assert s["roles"]["celebration"]["found"] is True


def test_offline_status_keeps_the_reason(rig):
    sim, _lights, op, _admin = rig()
    wait_for(op, lambda s: s["connection"] == "online")
    sim.set_fault("stall")
    s = wait_for(op, lambda s: s["connection"] == "offline", timeout=12)
    assert s["error"] and "show.json" in s["error"] and s["diag"] is None


def test_capture_download_is_admin_only_and_holds_the_raw_answers(rig):
    sim, _lights, op, admin = rig()
    wait_for(op, lambda s: s["connection"] == "online")
    assert op.get("/api/light/capture").status_code == 401
    assert admin.post("/api/light/discover").status_code == 200
    r = admin.get("/api/light/capture")
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith('attachment; filename="daslight-mitschnitt-')
    cap = r.json()
    assert cap["kind"] == "stadionuhr-daslight-capture" and cap["connection"] == "online" and cap["simulator"] is True
    assert cap["show_json"]["text"].encode("utf-8") == qt_json(sim.show)          # byte for byte as sent
    assert cap["show_json"]["bytes"] == len(qt_json(sim.show)) and cap["show_json"]["chunks"] >= 1
    assert cap["probe_reply"]["parsed"]["name"] == "SIMULATOR" and len(bytes.fromhex(cap["probe_reply"]["hex"])) == 58
    assert cap["discovery"]["replies"][0]["parsed"]["kind"] == "reply"
    assert cap["diagnosis"]["buttons"] == 7
    text = r.text.lower()
    for secret in ("password", "shelly", "pin", "token", "secret"):
        assert secret not in text, secret


def test_capture_keeps_an_unreadable_show_and_the_reason(rig):
    sim, _lights, op, admin = rig()
    wait_for(op, lambda s: s["connection"] == "online")

    def broken(conn, name, body):
        if name == "show.json":
            sim._send(conn, touch.build_response("show.json", b"\x00\x00 not json"))
    sim._handle = broken
    wait_for(op, lambda s: s["connection"] == "offline", timeout=12)
    cap = admin.get("/api/light/capture").json()
    assert cap["show_json"]["text"] == "\x00\x00 not json" and cap["show_json"]["base64"] is None   # UTF-8: once
    assert cap["diagnosis"]["problem"] == "unreadable" and "unlesbar" in cap["error"]


def test_capture_serves_base64_only_for_bytes_that_are_not_utf8(rig):
    sim, _lights, op, admin = rig()
    wait_for(op, lambda s: s["connection"] == "online")
    cap = admin.get("/api/light/capture").json()
    assert cap["show_json"]["text"] and cap["show_json"]["base64"] is None

    def latin1(conn, name, body):
        if name == "show.json":
            sim._send(conn, touch.build_response("show.json", b'{"projectName": "Eisdisco \xe4"}'))
    sim._handle = latin1                                   # readable (decoded with replacement), not UTF-8
    wait_for(op, lambda s: (s["project"] or "").startswith("Eisdisco"), timeout=12)
    cap = admin.get("/api/light/capture").json()
    raw = b'{"projectName": "Eisdisco \xe4"}'
    assert cap["show_json"]["text"] is None and base64.b64decode(cap["show_json"]["base64"]) == raw


def test_capture_keeps_no_show_above_the_assembler_cap(rig):
    _sim, lights, _op, admin = rig()

    class Big:
        last_reply = None
        last_show = b"x" * (touch.MAX_FILE + 1)
    lights._cap_show = None
    lights._keep_capture(Big())
    assert lights._cap_show is None and admin.get("/api/light/capture").json()["show_json"] is None


def test_service_reuses_the_diagnosis_until_the_show_changes(rig, monkeypatch):
    calls = []
    real = touch.summarize
    monkeypatch.setattr(touch, "summarize", lambda show: calls.append(1) or real(show))
    sim, lights, op, _admin = rig()
    wait_for(op, lambda s: s["connection"] == "online")
    polled = lights.driver.last_show_at
    wait_for(op, lambda s: lights.driver.last_show_at != polled)   # at least one more poll of the same show
    assert len(calls) == 1
    for _ in range(50):                                              # between two polls: the very same dict
        at = lights.driver.last_show_at
        a, b = lights._diagnosis(), lights._diagnosis()
        if lights.driver.last_show_at == at:
            assert a is b and a["buttons"] == 7
            break
    else:
        raise AssertionError("no quiet moment between polls")
    sim.set_show("eisdisco")
    s = wait_for(op, lambda s: s["diag"] and s["diag"]["project"] == "Eisdisco")
    assert s["diag"]["duplicates"] == ["Schaltfläche"] and len(calls) == 2


def test_role_mapping_survives_switching_to_the_eisdisco_show_and_back(rig):
    sim, _lights, op, admin = rig()
    wait_for(op, lambda s: s["connection"] == "online")
    r = admin.put("/api/light/config", json={"mapping": {"celebration": {"uuid": TORJUBEL, "label": "Torjubel"}}})
    assert r.status_code == 200
    sim.set_show("eisdisco")                       # the ice disco show is loaded in Daslight
    s = wait_for(op, lambda s: s["diag"] and s["diag"]["project"] == "Eisdisco")
    assert s["roles"]["celebration"]["found"] is False and s["diag"]["duplicates"] == ["Schaltfläche"]
    assert op.get("/api/light/config").json()["mapping"]["celebration"] == {"uuid": TORJUBEL, "label": "Torjubel"}
    sim.set_show("rink")                            # back to the game show: the stored uuid finds it again
    s = wait_for(op, lambda s: s["diag"] and s["diag"]["project"] == "20261010_erste_neu")
    assert s["roles"]["celebration"] == {**s["roles"]["celebration"], "uuid": TORJUBEL, "found": True, "picked": True}


def test_role_mapping_falls_back_to_the_label_when_the_show_has_new_uuids(rig):
    show = sample_show()
    for c in show["pages"][0]["controls"]:
        c["uuid"] = str(uuid.uuid4())              # the show saved again as a new file
    _sim, _lights, op, admin = rig(DaslightSimulator(show))
    wait_for(op, lambda s: s["connection"] == "online")
    admin.put("/api/light/config", json={"mapping": {"celebration": {"uuid": TORJUBEL, "label": "Torjubel"}}})
    s = wait_for(op, lambda s: s["roles"]["celebration"]["found"])
    assert s["roles"]["celebration"]["uuid"] != TORJUBEL and s["roles"]["celebration"]["label"] == "Torjubel"
