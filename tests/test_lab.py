import io
import json
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from stadionuhr import protocol
from stadionuhr.api_lab import create_lab_router
from stadionuhr.engine import Engine
from stadionuhr.recorder import Recorder, load_plans, validate_plan
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport, Transport

SCORE = protocol.encode_score(1, 0)
TIME = bytes.fromhex("4f 60 96 85 81 81 81 81 9f 9f 9d f9")


class Passive(Transport):
    tx_enabled = False

    def send(self, data):
        raise PermissionError("TX disabled")


def make(tmp_path, transport=None, extra=None):
    engine = Engine(transport or MockTransport(), Scoreboard(), extra_lines=extra)
    app = FastAPI()
    router = create_lab_router(engine, tmp_path, lambda: None)
    app.include_router(router)
    return engine, router, TestClient(app)


def feed(engine, data, line="xp"):
    engine.lines[line]._emit(data, 1000.0)


# ---- plans
def test_plans_load_and_schema():
    plans = load_plans()
    assert set(plans) == {"annax-xp280", "annax-xd280", "generic", "unknown-controller"}
    for p in plans.values():
        validate_plan(p)
        ids = [s["id"] for g in p["groups"] for s in g["steps"]]
        assert len(ids) == len(set(ids))
    assert plans["annax-xp280"]["line"] == "xp" and plans["annax-xd280"]["line"] == "xd"
    assert plans["generic"]["line_selectable"] is True
    assert [s["id"] for s in plans["generic"]["groups"][0]["steps"]] == [
        "idle", "clock-start", "clock-stop", "goal-home", "goal-guest", "horn", "penalty"]


def test_schema_rejects_missing_language():
    p = load_plans()["generic"]
    del p["groups"][0]["steps"][0]["instruction"]["en"]
    with pytest.raises(ValueError):
        validate_plan(p)


def test_schema_rejects_duplicate_ids():
    p = load_plans()["generic"]
    p["groups"][0]["steps"][1]["id"] = p["groups"][0]["steps"][0]["id"]
    with pytest.raises(ValueError):
        validate_plan(p)


# ---- session lifecycle
def test_lifecycle_and_persistence(tmp_path):
    engine, router, client = make(tmp_path)
    plans = client.get("/api/lab/plans").json()
    assert len(plans) == 4
    s = client.post("/api/lab/sessions", json={"plan_id": "generic", "line": "xp"}).json()
    sid = s["id"]
    base = f"/api/lab/sessions/{sid}/steps"
    feed(engine, SCORE)  # before any step: stored with null tag
    assert client.post(f"{base}/goal-home/start").json()["status"] == "recording"
    feed(engine, SCORE)
    feed(engine, TIME)
    # starting another step stops the previous one
    client.post(f"{base}/goal-guest/start").raise_for_status()
    got = client.get(f"/api/lab/sessions/{sid}").json()
    assert got["steps"]["goal-home"]["status"] == "done"
    assert got["steps"]["goal-home"]["frame_count"] == 2
    assert got["steps"]["goal-guest"]["status"] == "recording"
    feed(engine, SCORE)
    r = client.post(f"{base}/goal-guest/stop").json()
    assert r["count"] == 1 and r["frames"][0]["kind"] == "score" and r["frames"][0]["step"] == "goal-guest"
    assert client.post(f"{base}/goal-guest/stop").status_code == 409
    assert client.post(f"{base}/nope/start").status_code == 404
    o = client.post(f"{base}/goal-home/observe", json={"choice": "Spielstand geändert", "text": "1:0"}).json()
    assert o["observation"]["text"] == "1:0"
    client.post(f"{base}/horn/skip").raise_for_status()
    cs = client.post(f"/api/lab/sessions/{sid}/custom-step", json={"title": "Eigene Taste"}).json()
    assert cs["id"] == "custom-1" and cs["status"] == "pending"
    assert client.post(f"/api/lab/sessions/{sid}/custom-step", json={"title": " "}).status_code == 400
    # frames.jsonl: tags, and a frame on another line is ignored
    lines = [json.loads(x) for x in (tmp_path / "sessions" / sid / "frames.jsonl").read_text().splitlines()]
    assert [x["step"] for x in lines] == [None, "goal-home", "goal-home", "goal-guest"]
    assert all(x["line"] == "xp" for x in lines)
    # persistence reload
    again = Recorder(tmp_path)
    s2 = again.get(sid)
    assert s2["steps"]["goal-home"]["observation"]["choice"] == "Spielstand geändert"
    assert s2["steps"]["horn"]["status"] == "skipped"
    assert s2["steps"]["custom-1"]["title"] == "Eigene Taste"
    assert len(again.step_frames(sid, "goal-home")) == 2
    assert [x["id"] for x in client.get("/api/lab/sessions").json()] == [sid]


def test_wrong_line_frames_ignored_and_lab_events(tmp_path):
    xd = MockTransport()
    engine, router, client = make(tmp_path, extra={"xd": xd})
    events = []
    router.recorder.publish = events.append
    sid = client.post("/api/lab/sessions", json={"plan_id": "generic", "line": "xd"}).json()["id"]
    client.post(f"/api/lab/sessions/{sid}/steps/idle/start").raise_for_status()
    feed(engine, SCORE, "xp")
    assert events == []
    feed(engine, SCORE, "xd")
    assert events == [{"type": "lab", "sid": sid, "step": "idle", "count": 1}]


def test_session_validation(tmp_path):
    _, _, client = make(tmp_path)
    assert client.post("/api/lab/sessions", json={"plan_id": "zzz"}).status_code == 404
    assert client.post("/api/lab/sessions", json={"plan_id": "annax-xp280", "line": "xd"}).status_code == 400
    assert client.post("/api/lab/sessions", json={"plan_id": "generic", "line": "xd"}).status_code == 400
    assert client.get("/api/lab/sessions/abcdef123456").status_code == 404


def test_repeat_discards_earlier_attempt(tmp_path):
    engine, router, client = make(tmp_path)
    sid = client.post("/api/lab/sessions", json={"plan_id": "generic"}).json()["id"]
    base = f"/api/lab/sessions/{sid}/steps/goal-home"
    client.post(f"{base}/start")
    feed(engine, SCORE)
    client.post(f"{base}/stop")
    client.post(f"{base}/start")
    assert client.get(f"/api/lab/sessions/{sid}").json()["steps"]["goal-home"]["frame_count"] == 0
    assert router.recorder.step_frames(sid, "goal-home") == []


def test_admin_dependency_is_enforced(tmp_path):
    from fastapi import Depends, HTTPException

    def deny():
        raise HTTPException(401, "no")

    engine = Engine(MockTransport(), Scoreboard())
    app = FastAPI()
    app.include_router(create_lab_router(engine, tmp_path, deny))
    c = TestClient(app)
    assert c.get("/api/lab/plans").status_code == 401
    assert c.get("/api/commands").status_code == 401


# ---- export and photos
def test_photo_and_export(tmp_path):
    engine, _, client = make(tmp_path)
    sid = client.post("/api/lab/sessions", json={"plan_id": "generic"}).json()["id"]
    base = f"/api/lab/sessions/{sid}/steps/goal-home"
    client.post(f"{base}/start")
    feed(engine, SCORE)
    client.post(f"{base}/stop")
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    r = client.post(f"{base}/photo", files={"file": ("a.png", png, "image/png")})
    assert r.status_code == 200 and r.json()["name"] == "goal-home-1.png"
    r = client.post(f"{base}/photo", files={"file": ("b.jpg", b"jpegdata", "image/jpeg")})
    assert r.json()["name"] == "goal-home-2.jpg"
    assert client.post(f"{base}/photo", files={"file": ("c.gif", b"x", "image/gif")}).status_code == 415
    big = b"x" * (8 * 1024 * 1024 + 1)
    assert client.post(f"{base}/photo", files={"file": ("d.png", big, "image/png")}).status_code == 413
    assert client.post(f"/api/lab/sessions/{sid}/steps/nope/photo",
                       files={"file": ("a.png", png, "image/png")}).status_code == 404
    z = client.get(f"/api/lab/sessions/{sid}/export.zip")
    assert z.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(z.content))
    assert sorted(zf.namelist()) == ["README.md", "frames.jsonl", "photos/goal-home-1.png",
                                     "photos/goal-home-2.jpg", "session.json"]
    assert zf.read("photos/goal-home-1.png") == png
    assert json.loads(zf.read("session.json"))["id"] == sid
    assert json.loads(zf.read("frames.jsonl").decode().splitlines()[0])["step"] == "goal-home"
    assert b"frames.jsonl" in zf.read("README.md")


# ---- commands
def test_commands_crud(tmp_path):
    _, _, client = make(tmp_path)
    c = client.post("/api/commands", json={"name": "Hupe", "frames": ["A7 81 9D", "0xa7,81"],
                                           "function": "horn"}).json()
    assert c["frames"] == ["a7 81 9d", "a7 81"] and c["spacing_ms"] == 50 and c["line"] == "xp"
    c2 = client.post("/api/commands", json={"id": c["id"], "name": "Hupe 2", "frames": ["a7"],
                                            "spacing_ms": 100, "function": "horn"}).json()
    assert c2["id"] == c["id"]
    assert [x["name"] for x in client.get("/api/commands").json()] == ["Hupe 2"]
    # mapping a function to another command moves it
    d = client.post("/api/commands", json={"name": "Hupe 3", "frames": ["a7"], "function": "horn"}).json()
    funcs = {x["id"]: x["function"] for x in client.get("/api/commands").json()}
    assert funcs[c["id"]] is None and funcs[d["id"]] == "horn"
    assert client.post("/api/commands", json={"name": "x", "frames": ["a7"], "function": "fly"}).status_code == 400
    assert client.post("/api/commands", json={"name": "", "frames": ["a7"]}).status_code == 400
    assert client.post("/api/commands", json={"name": "x", "frames": ["zz"]}).status_code == 400
    assert client.post("/api/commands", json={"name": "x", "frames": []}).status_code == 400
    assert client.post("/api/commands", json={"name": "x", "frames": ["a7"], "line": "xd"}).status_code == 400
    assert client.delete(f"/api/commands/{c['id']}").status_code == 200
    assert client.delete(f"/api/commands/{c['id']}").status_code == 404
    # persisted
    from stadionuhr.commands import CommandStore
    assert [x["id"] for x in CommandStore(tmp_path).list()] == [d["id"]]


def test_from_step_dedupes_and_strips_idle(tmp_path):
    engine, _, client = make(tmp_path)
    sid = client.post("/api/lab/sessions", json={"plan_id": "generic"}).json()["id"]
    client.post(f"/api/lab/sessions/{sid}/steps/clock-start/start")
    for d in (TIME, TIME + b"\x00", TIME, SCORE, SCORE + b"\x00\x00", TIME):
        feed(engine, d)
    client.post(f"/api/lab/sessions/{sid}/steps/clock-start/stop")
    c = client.post("/api/commands/from-step", json={"sid": sid, "step": "clock-start", "name": "Start"}).json()
    assert c["frames"] == [TIME.hex(" "), SCORE.hex(" "), TIME.hex(" ")]
    assert c["line"] == "xp" and c["function"] is None
    client.post(f"/api/lab/sessions/{sid}/steps/horn/skip")
    assert client.post("/api/commands/from-step",
                       json={"sid": sid, "step": "horn", "name": "x"}).status_code == 400


def test_send_spaced_frames(tmp_path):
    mock = MockTransport()
    engine, _, client = make(tmp_path, mock)
    c = client.post("/api/commands", json={"name": "Two", "frames": ["a7 81", "4f 60"], "spacing_ms": 0}).json()
    r = client.post(f"/api/commands/{c['id']}/send")
    assert r.status_code == 200 and r.json()["sent"] == 2
    assert mock.sent == [bytes.fromhex("a781"), bytes.fromhex("4f60")]
    assert client.post("/api/commands/nope/send").status_code == 404


def test_send_with_tx_disabled_is_409(tmp_path):
    _, _, client = make(tmp_path, Passive())
    c = client.post("/api/commands", json={"name": "Hupe", "frames": ["a7 81"]}).json()
    r = client.post(f"/api/commands/{c['id']}/send")
    assert r.status_code == 409


# ---- plan flags
def test_plan_flags():
    plans = load_plans()
    assert plans["annax-xp280"]["decoded"] and plans["annax-xd280"]["decoded"]
    assert plans["unknown-controller"]["template"] and plans["unknown-controller"]["line_selectable"]
    assert plans["generic"]["legacy"]
    assert not any(plans[k].get("decoded") for k in ("unknown-controller", "generic"))
    ids = [s["id"] for g in plans["unknown-controller"]["groups"] for s in g["steps"]]
    for need in ("idle", "clear", "reset", "digit-1", "digit-2", "digit-3", "digit-4", "horn", "clock-start", "clock-stop"):
        assert need in ids
    for k in ("annax-xp280", "annax-xd280"):
        tels = plans[k]["reference"]["telegrams"]
        assert tels and all(bytes.fromhex(t["hex"]) for t in tels)
    # reference telegrams really are what docs/PROTOCOL.md says
    xp = {t["hex"] for t in plans["annax-xp280"]["reference"]["telegrams"]}
    assert "6a" not in xp and (b"a?535?=????001" + b"\x03").hex() in xp and "6603" in xp
    bad = load_plans()["unknown-controller"]
    bad["decoded"] = "yes"
    with pytest.raises(ValueError):
        validate_plan(bad)
    bad = load_plans()["annax-xp280"]
    bad["reference"]["telegrams"][0]["hex"] = "zz"
    with pytest.raises(ValueError):
        validate_plan(bad)


def test_decoded_plans_are_read_only(tmp_path):
    _, _, client = make(tmp_path, extra={"xd": MockTransport()})
    for pid in ("annax-xp280", "annax-xd280"):
        r = client.post("/api/lab/sessions", json={"plan_id": pid})
        assert r.status_code == 400 and "decoded" in r.json()["detail"]
    assert client.post("/api/lab/sessions", json={"plan_id": "unknown-controller", "line": "xd"}).status_code == 200


def test_old_session_without_device_still_loads(tmp_path):
    sid = "0123456789ab"
    d = tmp_path / "sessions" / sid
    d.mkdir(parents=True)
    old = {"id": sid, "plan_id": "annax-xp280", "line": "xp", "created": 1700000000.0,
           "steps": {"clock-start": {"id": "clock-start", "status": "done", "started": 1.0, "stopped": 2.0,
                                     "frame_count": 1, "observation": {"choice": None, "text": ""}, "photos": []}}}
    (d / "session.json").write_text(json.dumps(old))
    (d / "frames.jsonl").write_text(json.dumps({"t": 1.0, "line": "xp", "dir": "rx", "hex": "6103", "step": "clock-start"}) + "\n")
    _, _, client = make(tmp_path)
    assert client.get(f"/api/lab/sessions/{sid}").json()["steps"]["clock-start"]["status"] == "done"
    row = client.get("/api/lab/sessions").json()[0]
    assert row["device"] is None and row["baud"] is None
    zf = zipfile.ZipFile(io.BytesIO(client.get(f"/api/lab/sessions/{sid}/export.zip").content))
    md = zf.read("README.md").decode()
    assert "ANNAX XP 280" in md and "entschlüsselte Referenz" in md and "Baudrate: 9600" in md and "|a.|" in md


# ---- blank session ("Neues Gerät")
def test_blank_session_flow_and_readme(tmp_path):
    engine, router, client = make(tmp_path, extra={"xd": MockTransport()})
    assert client.post("/api/lab/sessions", json={"plan_id": "blank", "line": "xp"}).status_code == 400  # no name
    assert client.post("/api/lab/sessions", json={"plan_id": "blank", "device": "X", "line": "zz"}).status_code == 400
    assert client.post("/api/lab/sessions", json={"plan_id": "blank", "device": "X", "baud": 5}).status_code == 400
    s = client.post("/api/lab/sessions", json={"plan_id": "blank", "device": "  Muster\nTronic 5 ", "line": "xd",
                                               "baud": 19200}).json()
    sid = s["id"]
    assert s["plan_id"] == "blank" and s["device"] == "Muster Tronic 5" and s["baud"] == 19200 and s["steps"] == {}
    base = f"/api/lab/sessions/{sid}"
    c1 = client.post(f"{base}/custom-step", json={"title": "Taste 30 s", "instruction": "linke Taste drücken"}).json()
    c2 = client.post(f"{base}/custom-step", json={"title": "Taste 35 s"}).json()
    assert (c1["id"], c2["id"]) == ("custom-1", "custom-2") and c1["instruction"] == "linke Taste drücken"
    r = client.post(f"{base}/steps/custom-2/rename", json={"title": "Taste 35 Sekunden", "instruction": "rechts"})
    assert r.json()["title"] == "Taste 35 Sekunden" and r.json()["instruction"] == "rechts"
    assert client.post(f"{base}/steps/custom-2/rename", json={"title": " "}).status_code == 400
    client.post(f"{base}/steps/custom-1/start").raise_for_status()
    feed(engine, b"g\x3d?\x03", "xd")
    feed(engine, b"g\x3d?\x03", "xd")
    feed(engine, b"h??\x03", "xd")
    feed(engine, b"zz", "xp")  # other line: not recorded
    client.post(f"{base}/steps/custom-1/stop").raise_for_status()
    client.post(f"{base}/steps/custom-1/observe", json={"choice": None, "text": "Tafel zeigt 30\nSekunden"})
    client.post(f"{base}/steps/custom-1/photo", files={"file": ("a.png", b"\x89PNG0", "image/png")})
    row = client.get("/api/lab/sessions").json()[0]
    assert row["device"] == "Muster Tronic 5" and row["steps_total"] == 2
    zf = zipfile.ZipFile(io.BytesIO(client.get(f"{base}/export.zip").content))
    md = zf.read("README.md").decode()
    assert "# StadionUhr Signal-Assistent: Muster Tronic 5" in md
    assert "- Leitung: xd" in md and "- Baudrate: 19200 (8N1)" in md and "Neues Gerät (freie Schritte)" in md
    assert "## Taste 30 s (custom-1)" in md and "Anleitung: linke Taste drücken" in md
    assert "- Beobachtung: Tafel zeigt 30 Sekunden" in md and "photos/custom-1-1.png" in md
    assert "   2x  " + b"g=?\x03".hex(" ") + "  |g=?.|" in md
    assert "   1x  " + b"h??\x03".hex(" ") + "  |h??.|" in md
    assert "## Taste 35 Sekunden (custom-2)" in md and "- Status: pending" in md
    # old data stays valid JSON for tools that read it
    assert json.loads(zf.read("session.json"))["device"] == "Muster Tronic 5"
    # a plan step cannot be renamed
    g = client.post("/api/lab/sessions", json={"plan_id": "unknown-controller"}).json()["id"]
    assert client.post(f"/api/lab/sessions/{g}/steps/idle/rename", json={"title": "x"}).status_code == 400


def test_readme_lists_plan_steps_with_texts_and_caps_frames(tmp_path):
    engine, _, client = make(tmp_path)
    sid = client.post("/api/lab/sessions", json={"plan_id": "unknown-controller"}).json()["id"]
    base = f"/api/lab/sessions/{sid}/steps/digit-1"
    client.post(f"{base}/start")
    for i in range(40):
        feed(engine, b"a" + str(i).encode() + b"\x03")
    client.post(f"{base}/stop")
    md = zipfile.ZipFile(io.BytesIO(client.get(f"/api/lab/sessions/{sid}/export.zip").content)).read("README.md").decode()
    assert "- Gerät: unknown" in md or "(ohne Namen)" in md
    assert "## Uhr Ziffer 1 (digit-1)" in md and "Anleitung: Uhr so einstellen" in md
    assert "- Frage: Welche Stelle zeigt die 1?" in md and "- Telegramme: 40" in md
    assert "... und 10 weitere verschiedene Telegramme" in md


# ---- receive indicator
def test_rx_stats_window_last_frame_and_silence(tmp_path):
    now = [1000.0]
    engine = Engine(MockTransport(), Scoreboard(), extra_lines={"xd": MockTransport()})
    rec = Recorder(tmp_path, engine, clock=lambda: now[0])
    st = rec.rx_stats()
    assert set(st["lines"]) == {"xp", "xd"} and st["window_s"] == 5.0
    assert st["lines"]["xp"] == {"frames": 0, "bytes": 0, "last": None, "silent_s": 0.0, "no_signal": False}
    now[0] = 1010.0
    st = rec.rx_stats()["lines"]
    assert st["xp"]["no_signal"] and st["xp"]["silent_s"] == 10.0  # nothing ever arrived
    engine.lines["xp"]._emit(b"a?535?=????001\x03", 1010.0)
    now[0] = 1011.0
    engine.lines["xp"]._emit(b"f\x03", 1011.0)
    now[0] = 1012.0
    xp = rec.rx_stats()["lines"]["xp"]
    assert xp["frames"] == 2 and xp["bytes"] == 17 and not xp["no_signal"]
    assert xp["last"]["hex"] == "66 03" and xp["last"]["ascii"] == "f." and xp["last"]["age_s"] == 1.0
    assert rec.rx_stats()["lines"]["xd"]["frames"] == 0
    now[0] = 1015.5  # first frame left the 5 s window
    xp = rec.rx_stats()["lines"]["xp"]
    assert xp["frames"] == 1 and xp["bytes"] == 2
    now[0] = 1030.0
    xp = rec.rx_stats()["lines"]["xp"]
    assert xp["frames"] == 0 and xp["no_signal"] and xp["silent_s"] == 19.0 and xp["last"]["hex"] == "66 03"


def test_rx_endpoint_needs_no_session(tmp_path):
    engine, _, client = make(tmp_path)
    feed(engine, SCORE)
    r = client.get("/api/lab/rx").json()
    assert r["lines"]["xp"]["frames"] == 1 and r["lines"]["xp"]["last"]["hex"] == SCORE.hex(" ")
    assert r["silent_after_s"] == 10.0


def test_photo_upload_checks_the_role_before_reading_the_body(tmp_path, monkeypatch):
    from fastapi import HTTPException
    from starlette.formparsers import MultiPartParser
    parsed = []
    real = MultiPartParser.parse

    async def spy(self):
        parsed.append(True)
        return await real(self)

    monkeypatch.setattr(MultiPartParser, "parse", spy)

    def deny():
        raise HTTPException(401, "admin required")

    engine, _, _ = make(tmp_path)
    app = FastAPI()
    app.include_router(create_lab_router(engine, tmp_path, deny))
    r = TestClient(app).post("/api/lab/sessions/x/steps/y/photo",
                             files={"file": ("a.png", b"\x89PNG" + b"\x00" * (20 * 1024 * 1024), "image/png")})
    assert r.status_code == 401 and parsed == []
