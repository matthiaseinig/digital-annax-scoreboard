"""#622: the parts of the Celtics Cup 2026 are gone, its tournament games stay as general modes. AC1 and the browser side of AC2 are
tests/cup_removal_622_check.mjs; AC7 (the way back to 2.0.x) is the update drill."""
import json
import logging
import time
from importlib import resources

import pytest
from test_abort_game_233 import make
from test_ho_offer import Rig, linked

# AC4: what 2.0.2 played (cup.py for the 1x20 games, presets.py for the U11): periods, minutes, running, time-outs, shift horn
RULES = {"CUP_1X20_STOP": (1, 20, False, 0, False), "CUP_1X20_RUN": (1, 20, True, 0, False),
         "CUP_U20_1X20_STOP": (1, 20, False, 0, False), "CUP_U20_1X20_RUN": (1, 20, True, 0, False),
         "U11_TURNIER_GRUPPE": (1, 16, True, 0, True), "U11_TURNIER_PLATZ": (1, 24, True, 0, True)}


@pytest.fixture
def client(tmp_path):
    engine, _t, c = make(tmp_path)
    with c:
        yield engine, c


def test_622_ac2_the_cup_routes_are_gone(client):
    engine, c = client
    for method, path in (("GET", "/api/cup"), ("GET", "/api/cup/archive"), ("POST", "/api/cup/refresh"), ("POST", "/api/cup/load"),
                         ("POST", "/api/cup/clock"), ("POST", "/api/cup/settings"), ("POST", "/api/cup/connect"),
                         ("POST", "/api/cup/connect-all"), ("POST", "/api/cup/call"), ("POST", "/api/cup/reset"),
                         ("POST", "/api/cup/results/send"), ("POST", "/api/cup/fields/1/score")):
        assert c.request(method, path, json={}).status_code == 404, (method, path)
    assert not [p for p in (r.path for r in c.app.routes if hasattr(r, "path")) if "/cup" in p]


def test_622_ac3_no_cup_request_reaches_hockey_online_and_the_offer_still_links(tmp_path):
    rig = Rig(tmp_path)
    try:
        rig.restart()                                   # a start with an enrolled device: nothing of the cup is read at it
        for key in RULES:
            assert rig.c.post("/api/preset", json={"key": key}).status_code == 200
        rig.c.post("/api/preset", json={"key": "CUP_1X20_RUN"}).raise_for_status()
        linked(rig)                                     # "Mit Spielbericht verbinden": offered, accepted, online at the relay
        time.sleep(0.3)                                 # several poll periods of the offers (0.03 s)
        asked = rig.offers.requests
        assert asked and not [q for q in asked if "cup" in q["path"]], [q["path"] for q in asked]
        assert not rig.offers.cup_call_requests
        assert all("cup" not in json.dumps(q.get("body"), default=str) for q in rig.offers.posts())
    finally:
        rig.close()


def test_622_ac4_the_tournament_modes_are_in_the_mode_list_with_the_rules_of_202(client):
    engine, c = client
    listed = {p["key"]: p for p in c.get("/api/presets").json()}
    for key, (periods, minutes, running, timeouts, shift_horn) in RULES.items():
        p = listed[key]
        assert (p["periods"], p["period_minutes"], p["running_time"], p["timeouts_per_team"], p["shift_horn"]) == \
               (periods, minutes, running, timeouts, shift_horn), key
        assert (p["count_down"], p["overtime_minutes"], p["intermission_warning_s"]) == (False, 0, 0), key
        s = c.post("/api/preset", json={"key": key, "confirm": c.get("/api/state").json().get("game_token")}).json()
        assert (s["preset"], s["clock"]["period_length"], s["clock"]["elapsed"], s["clock"]["count_down"]) == \
               (key, minutes * 60, 0, False), key
    web = resources.files("stadionuhr") / "web" / "i18n"
    for lang in ("de", "en"):
        texts = json.loads((web / f"{lang}.json").read_text("utf-8"))
        names = [texts[f"preset.{k}"] for k in RULES] + [listed[k]["label"] for k in RULES]
        assert not [n for n in names if "cup" in n.lower() or "celtic" in n.lower()], names
        assert len({texts[f"preset.{k}"] for k in RULES}) == len(RULES), "every mode has a name of its own"


def stored_by_202(tmp_path, key, extra):
    """A game saved in ``key``, with the keys 2.0.2 added for a game of the cup, beside the files 2.0.2 kept for the cup."""
    engine, _t, c = make(tmp_path)
    with c:
        c.post("/api/preset", json={"key": key}).raise_for_status()
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/score", json={"team": "home", "value": 3}).raise_for_status()
        c.post("/api/clock", json={"display": "07:30"}).raise_for_status()
        assert engine.autosave(force=True)
    game = tmp_path / "game.json"
    game.write_text(json.dumps({**json.loads(game.read_text("utf-8")), **extra}), "utf-8")
    files = {"cup.json": '{"loaded": {"slot": "u13-g1", "epoch": 1}, "connect_all": true}', "cup-feed.json": "{",
             "cup-results.json": '{"games": {"u11-g1": {"phase": "sending"}}}', "cup-archive/u13-g1-1.json": '{"key": "u13-g1-1"}',
             "ho-relay/cup-offer.json": '{"fixture": "u13-g1", "offerId": "AAAAAAAAAAAAAAAAAAAAAA"}'}
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text, "utf-8")
    return files


@pytest.mark.parametrize("key,extra", [("CUP_1X20_RUN", {"cup_slot": "u13-g1"}), ("CUP_U20_1X20_STOP", {"cup_slot": "u20-g2"}),
                                       ("U11_TURNIER_GRUPPE", {"cup_slot": "u11-g1", "time_only": "yes"})])
def test_622_ac5_a_start_over_the_cup_data_of_202_is_clean_and_the_stored_game_resumes(tmp_path, caplog, key, extra):
    files = stored_by_202(tmp_path, key, extra)
    with caplog.at_level(logging.WARNING):
        engine, _t, c = make(tmp_path)
        with c:
            assert c.get("/api/game/saved").json()["preset"] == key
            r = c.post("/api/game/restore", json={})
            assert r.status_code == 200, r.text
            s = r.json()
            assert (s["preset"], s["home"]["score"], s["clock"]["running"]) == (key, 3, False)
            assert "cup" not in s and "time_only" not in s
    assert not [x.getMessage() for x in caplog.records if x.levelno >= logging.ERROR or "cup" in x.getMessage().lower()]
    assert {n: (tmp_path / n).read_text("utf-8") for n in files} == files, "ignored, never touched: the way back finds them"


def test_622_ac5_a_backup_of_202_with_the_cup_archive_still_restores(client, tmp_path):
    import hashlib
    import io
    import zipfile
    engine, c = client
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    old = zipfile.ZipFile(io.BytesIO(c.get("/api/backup").content))
    members = {n: old.read(n) for n in old.namelist() if n != "manifest.json"}
    members["cup-archive/u13-g1-1.json"] = b'{"key": "u13-g1-1", "status": "played", "entries": []}'
    manifest = json.loads(old.read("manifest.json"))
    manifest["files"] = {n: {"size": len(b), "sha256": hashlib.sha256(b).hexdigest()} for n, b in members.items()}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest))
        for n, b in members.items():
            z.writestr(n, b)
    r = c.post("/api/restore", content=out.getvalue(), headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    assert not (tmp_path / "cup-archive").exists()


def test_622_ac6_the_plan_and_the_cup_images_are_not_shipped(client):
    engine, c = client
    for path in ("/panel/cup/celtics-logo.png", "/panel/cup.js", "/panel/cup.css"):
        assert c.get(path).status_code == 404, path
    package = resources.files("stadionuhr")
    assert not [p.name for p in (package / "data").iterdir() if "cup" in p.name]
    assert not (package / "web" / "panel" / "cup").is_dir()
