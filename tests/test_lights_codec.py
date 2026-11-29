"""Daslight Touch protocol codecs (stadionuhr/lights/touch.py): golden bytes from the rink captures of 2026-10-18.

The vectors live in tests/fixtures/daslight/ (frames.json: hex payloads only; show-erste-neu.json: the show.json body
Daslight sent, byte for byte). Ported from hockey-online's Daslight analyser.
"""
import json
from pathlib import Path

import pytest

from stadionuhr.lights import touch

FIX = Path(__file__).parent / "fixtures" / "daslight"
FRAMES = json.loads((FIX / "frames.json").read_text("utf-8"))
SHOW_BYTES = (FIX / "show-erste-neu.json").read_bytes()


def unhex(s: str) -> bytes:
    return bytes.fromhex(s.replace(" ", ""))


def s1_show_bytes() -> bytes:
    """S1 differs from S4 in one control only: Intro was "on" (7623 bytes instead of 7624)."""
    text = SHOW_BYTES.decode("utf-8")
    i = text.index('"label": "Intro"')
    j = text.index('"state": "off"', i)
    out = (text[:j] + '"state": "on"' + text[j + len('"state": "off"'):]).encode("utf-8")
    assert len(out) == 7623
    return out


def test_probe_is_the_app_probe_byte_for_byte():
    assert touch.build_probe() == unhex(FRAMES["app_probe"]["hex"])
    assert touch.build_probe(opcode=0xC8) == unhex(FRAMES["analyser_probe"]["hex"])


def test_reply_parses_name_port_opcode():
    r = touch.parse_discovery(unhex(FRAMES["reply"]["hex"]))
    assert r == {"kind": "reply", "opcode": 0x00C9, "name": "DAYSLIGHT1", "tcp_port": 2431, "length": 58}


def test_probe_classification_and_other_nicolaudie_probes():
    p = touch.parse_discovery(unhex(FRAMES["app_probe"]["hex"]))
    assert p["kind"] == "probe" and p["version"] == 18 and p["accepted"] is True
    old = touch.parse_discovery(touch.build_probe(version=17))
    assert old["accepted"] is False
    siudi = touch.parse_discovery(bytes.fromhex("5369756469 5f3742 0000 15000000".replace(" ", "")))
    assert siudi == {"kind": "other", "product": "Siudi_7B", "opcode": 0, "version": 21, "length": 14}
    assert touch.parse_discovery(b"Dasl") is None
    assert touch.parse_discovery(b"\x00" * 20) is None


def test_discovery_reply_builder_round_trips_and_matches_the_capture_layout():
    built = touch.build_reply("DAYSLIGHT1", 2431)
    cap = unhex(FRAMES["reply"]["hex"])
    assert len(built) == 58
    # identical except the uninitialised u16 at offset 30 (doc 36, 5.1)
    assert built[:30] == cap[:30] and built[32:] == cap[32:]
    assert touch.parse_discovery(built)["name"] == "DAYSLIGHT1"


def test_show_request_frame_is_byte_exact():
    assert touch.build_request("show.json") == unhex(FRAMES["show_request"]["hex"])
    with pytest.raises(ValueError):
        touch.build_request("x" * 33)


def test_response_header_s1_and_s4_byte_exact():
    s1 = touch.build_response("show.json", s1_show_bytes())
    assert len(s1) == FRAMES["show_response_s1"]["length"] == 7671
    assert s1[:96] == unhex(FRAMES["show_response_s1"]["hex_prefix"])
    s4 = touch.build_response("show.json", SHOW_BYTES)
    segs = FRAMES["show_response_s4"]["segments"]
    assert len(s4) == sum(s["length"] for s in segs) == 48 + 7624
    off = 0
    for s in segs:                       # every captured TCP segment starts where the rebuilt stream says it does
        assert s4[off:off + 96] == unhex(s["hex_prefix"]), off
        off += s["length"]


def test_assembler_reassembles_the_captured_segments():
    stream = touch.build_response("show.json", SHOW_BYTES)
    asm = touch.FrameAssembler()
    files = []
    off = 0
    for s in FRAMES["show_response_s4"]["segments"]:
        files += [e for e in asm.push(stream[off:off + s["length"]]) if e["type"] == "file"]
        off += s["length"]
    assert len(files) == 1 and files[0]["name"] == "show.json" and files[0]["data"] == SHOW_BYTES
    assert asm.pending() == 0


def test_assembler_chunks_garbage_and_byte_by_byte():
    data = json.dumps({"controls": [{"uuid": "u", "state": "on"}]}).encode()
    stream = b"\x01\x02junk" + touch.build_response("show.json", SHOW_BYTES, chunk=700) \
        + touch.build_response("update.json", data)
    asm = touch.FrameAssembler()
    events = []
    for i in range(len(stream)):
        events += asm.push(stream[i:i + 1])
    files = [e for e in events if e["type"] == "file"]
    assert [f["name"] for f in files] == ["show.json", "update.json"]
    assert files[0]["data"] == SHOW_BYTES and files[0]["chunks"] == 11 and files[1]["data"] == data
    assert asm.stats["resyncs"] >= 1 and asm.stats["skipped"] == 6


def test_empty_file_is_one_frame():
    frame = touch.build_response("update.json", b"")
    assert len(frame) == 48
    assert [e["data"] for e in touch.FrameAssembler().push(frame) if e["type"] == "file"] == [b""]


def test_show_index_of_the_rink_show():
    show = touch.parse_json(SHOW_BYTES)
    assert show["projectName"] == "20261010_erste_neu"
    btns = touch.buttons(show)
    assert [b["label"] for b in btns] == ["Intro", "Valhalla Callin", "Warrios Call", "Warriors Call", "Tor Links",
                                          "Torjubel", "Tor Rechts"]          # page order, then row, then column
    tor = next(b for b in btns if b["label"] == "Torjubel")
    assert tor == {"uuid": "c0ca0eb2-ecee-4e6d-88dc-92c62948e995", "label": "Torjubel", "page": "Seite 2 (2)",
                   "mode": "toggle", "on": False, "x": 1, "y": 2, "w": 1, "h": 1}
    on = touch.buttons(touch.parse_json(s1_show_bytes()))
    assert next(b for b in on if b["label"] == "Intro")["on"] is True


def test_is_on_accepts_every_style():
    assert [touch.is_on(v) for v in ("on", "ON ", "true", "1", True, 1, 0.5)] == [True] * 7
    assert [touch.is_on(v) for v in ("off", "false", "0", False, 0, None, "")] == [False] * 7


def test_button_update_mirrors_the_show_value_style():
    show = touch.parse_json(SHOW_BYTES)
    ctl = touch.index_controls(show)["c0ca0eb2-ecee-4e6d-88dc-92c62948e995"]
    body = touch.build_button_update(ctl, True)
    assert body == b'{"controls":[{"uuid":"c0ca0eb2-ecee-4e6d-88dc-92c62948e995","state":"on"}]}'
    assert b"\n" not in body and b" " not in body
    assert touch.build_button_update({"uuid": "a", "type": "button", "state": False}, True) == \
        b'{"controls":[{"uuid":"a","state":true}]}'
    assert touch.build_button_update({"uuid": "a", "type": "button", "stateBoolean": True}, False) == \
        b'{"controls":[{"uuid":"a","stateBoolean":false}]}'
    with pytest.raises(ValueError):
        touch.build_button_update({"uuid": "a", "type": "vslider", "value": 0.5}, True)
    frame = touch.build_request("update.json", body)
    assert frame[:10] == b"Daslight\x1f\x00" and frame[10:21] == b"update.json" and frame[48:] == body
    assert int.from_bytes(frame[44:46], "little") == len(body)


def test_apply_update_changes_the_index():
    show = touch.parse_json(SHOW_BYTES)
    idx = touch.index_controls(show)
    ch = touch.apply_update(idx, {"controls": [{"uuid": "ce53a294-d461-437d-9596-e42ea738c316", "state": "on"},
                                               {"uuid": "nope", "state": "on"}, "junk"]})
    assert [c["known"] for c in ch] == [True, False]
    assert touch.is_on(idx["ce53a294-d461-437d-9596-e42ea738c316"]["state"])


def test_parse_json_lenient():
    assert touch.parse_json(b'{"a":1}\x00\x00\n') == {"a": 1}
    with pytest.raises(ValueError):
        touch.parse_json(b"\x00\x00")
