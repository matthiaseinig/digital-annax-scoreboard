"""The trainer role (issue #29): a phone paired with a one-time QR from the panel runs music and the hall light only.

The boundary is tested from every side: the cookie (route walk, default deny), the API token, the WebSocket, the remote
command channel, a revoked device, an expired and a replayed QR, and the gate while a game runs."""
import json
import re

import pytest
from fastapi.testclient import TestClient
from shelly_fakes import FakeShelly
from sound_fakes import make_service
from starlette.requests import Request

from stadionuhr import modememory
from stadionuhr.auth import OP_COOKIE
from stadionuhr.engine import Engine
from stadionuhr.lights import shelly as sh
from stadionuhr.lights.service import LightService
from stadionuhr.lights.settings import LightSettings
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.trainer import TRAINER_ALLOW, route_key
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
PHONE = ("192.168.1.60", 4000)
OTHER = ("192.168.1.61", 4001)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(modememory, "VOLUME_SETTLE_S", 0.05)
    fake = FakeShelly(gen=2)
    settings = LightSettings(tmp_path / "data")
    settings.update({"shelly": {"host": "127.0.0.1", "gen": fake.gen}})
    lights = LightService(settings, shelly=sh.ShellyController(settings, port=fake.port))
    svc = make_service(tmp_path / "snd")
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", sound=svc, lights=lights)
    op = TestClient(app, client=LOCAL)
    yield app, op, engine, svc, fake
    lights.close()
    fake.close()


def qr(op) -> str:
    r = op.post("/api/trainer/pairing")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["qr"].startswith("<svg") and "/t/" in body["url"]
    return body["url"].rsplit("/t/", 1)[1]


def pair_trainer(app, op, client=PHONE) -> TestClient:
    c = TestClient(app, client=client)
    r = c.get(f"/t/{qr(op)}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/trainer"
    assert c.cookies.get(OP_COOKIE)
    return c


def admin(app) -> TestClient:
    c = TestClient(app, client=LOCAL)
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    return c


# ---- pairing -----------------------------------------------------------------------------------------------------
def test_an_operator_pairs_a_trainer_phone_with_a_one_time_qr(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    s = phone.get("/api/session").json()
    assert s["role"] == "trainer" and s["paired"] is True
    devs = admin(app).get("/api/remote").json()["devices"]
    assert [(d["role"], d["name"].startswith("Trainer")) for d in devs] == [("trainer", True)]
    cfg = json.loads((app.state.config.data_dir / "config.json").read_text())
    stored = cfg["devices"][0]
    assert stored["role"] == "trainer" and re.fullmatch(r"[0-9a-f]{64}", stored["token_hash"])
    assert phone.cookies.get(OP_COOKIE) not in json.dumps(cfg)                    # only the hash is kept


def test_only_an_operator_without_a_token_may_show_the_trainer_qr(rig):
    app, op, *_ = rig
    assert TestClient(app, client=OTHER).post("/api/trainer/pairing").status_code == 401          # viewer
    phone = pair_trainer(app, op)
    assert phone.post("/api/trainer/pairing").status_code == 403                                  # a trainer
    tok = admin(app).post("/api/admin/tokens", json={"name": "script"}).json()["token"]
    r = TestClient(app, client=OTHER).post("/api/trainer/pairing", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 403                                                                   # an API token
    # a paired operator phone may (no admin PIN needed)
    token = admin(app).get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    op_phone = TestClient(app, client=OTHER)
    assert op_phone.get(f"/r/{token}", follow_redirects=False).status_code == 303
    assert op_phone.post("/api/trainer/pairing").status_code == 200
    r = op.post("/api/trainer/pairing", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403                                                                   # cross-site refused


def test_an_expired_or_replayed_qr_is_refused(rig):
    app, op, *_ = rig
    auth = app.state.auth
    token = qr(op)
    first = TestClient(app, client=PHONE)
    assert first.get(f"/t/{token}", follow_redirects=False).status_code == 303
    again = TestClient(app, client=OTHER)
    r = again.get(f"/t/{token}", follow_redirects=False)                                         # replay
    assert r.status_code == 410 and OP_COOKIE not in r.cookies
    assert again.get("/api/session").json()["role"] == "viewer"
    old = qr(op)
    real = auth.clock
    auth.clock = lambda: real() + 601                                                            # 10 minutes passed
    try:
        assert TestClient(app, client=OTHER).get(f"/t/{old}", follow_redirects=False).status_code == 410
    finally:
        auth.clock = real
    assert len(app.state.config.devices()) == 1


def test_trainer_and_operator_codes_never_cross(rig):
    app, op, *_ = rig
    op_token = admin(app).get("/api/remote").json()["url"].rsplit("/r/", 1)[1]
    assert TestClient(app, client=OTHER).get(f"/t/{op_token}", follow_redirects=False).status_code == 410
    tr_token = qr(op)
    assert TestClient(app, client=OTHER).get(f"/r/{tr_token}", follow_redirects=False).status_code == 410


def test_qr_tokens_stay_bounded(rig):
    app, op, *_ = rig
    from stadionuhr import auth as auth_mod
    tokens = [qr(op) for _ in range(auth_mod.TRAINER_PAIRING_MAX + 3)]
    assert len(app.state.auth._trainer_pairing) == auth_mod.TRAINER_PAIRING_MAX
    assert TestClient(app, client=OTHER).get(f"/t/{tokens[0]}", follow_redirects=False).status_code == 410   # dropped
    assert TestClient(app, client=OTHER).get(f"/t/{tokens[-1]}", follow_redirects=False).status_code == 303


def test_a_revoked_trainer_is_a_viewer_again(rig):
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    assert phone.get("/api/sound/status").status_code == 200
    adm = admin(app)
    dev = adm.get("/api/remote").json()["devices"][0]
    assert adm.post("/api/remote/revoke", json={"id": dev["id"]}).json()["revoked"] == 1
    assert phone.get("/api/session").json()["role"] == "viewer"
    assert phone.get("/api/sound/status").status_code == 401
    assert phone.post("/api/light/hall", json={"on": True}).status_code == 401
    assert phone.post("/api/disco", json={"active": True, "kind": "training"}).status_code == 401
    assert fake.state == [False]                                             # the relay stayed off


# ---- default deny: the route walk --------------------------------------------------------------------------------
def all_routes(app):
    from fastapi.routing import APIRoute
    out = []
    for r in app.routes:
        if isinstance(r, APIRoute):
            out += [(m, r.path) for m in r.methods - {"HEAD"}]
        elif hasattr(r, "effective_route_contexts"):
            out += [(m, c.path or c.original_route.path) for c in r.effective_route_contexts()
                    if isinstance(c.original_route, APIRoute) for m in c.original_route.methods - {"HEAD"}]
    return sorted(set(out))


def fill(path):
    return re.sub(r"\{(\w+)(:\w+)?\}", lambda m: {"side": "home", "event": "goal_home", "address": "AA:BB:CC:DD:EE:FF"}
                  .get(m.group(1), "x1"), path)


def test_every_route_not_on_the_allow_list_is_403_for_a_trainer(rig):
    """Walks the whole route table: anything a trainer cookie may not reach answers 403 before it runs, whatever its own
    dependency says (public routes included). A route added later is denied until it is put on the list."""
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    routes = all_routes(app)
    assert len(routes) > 150
    keys = {f"{m} {p}" for m, p in routes}
    mounts = {f"GET {r.path}/*" for r in app.routes if r.__class__.__name__ == "Mount"}
    assert TRAINER_ALLOW - keys - mounts - {"WS /ws"} == set()                   # no stale entry on the list
    before = json.dumps(engine.state(), sort_keys=True, default=str)
    denied = 0
    for method, path in routes:
        if f"{method} {path}" in TRAINER_ALLOW:
            continue
        r = phone.request(method, fill(path), follow_redirects=False)
        assert r.status_code == 403, (method, path, r.status_code)
        assert r.json()["detail"]["code"] == "trainer_forbidden", (method, path)
        denied += 1
    assert denied > 150
    assert json.dumps(engine.state(), sort_keys=True, default=str) == before   # nothing ran
    # unknown paths and a static mount that is not on the list are denied too
    assert phone.get("/api/does-not-exist").status_code == 403
    assert phone.get("/static/index.html").status_code == 403
    assert phone.get("/panel/core.js").status_code == 200 and phone.get("/i18n/de.json").status_code == 200


def test_trainer_page_loads_its_assets_under_the_build_prefix(rig):
    """#103: trainer.html references its modules and stylesheets under /panel/v/<build>/ (inside the allowed /panel/ mount: no
    new allowlist entry), and the phone may load them and the translations core.js resolves there."""
    from stadionuhr.server import WEB
    from stadionuhr.web_assets import build_id
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    build = build_id(WEB)
    page = phone.get("/trainer")
    assert page.status_code == 200 and page.headers["cache-control"] == "no-cache"
    assert page.headers["x-frame-options"] == "DENY"
    assert f'src="/panel/v/{build}/panel/trainer.js"' in page.text
    assert f'href="/panel/v/{build}/panel/trainer.css"' in page.text
    assert not re.search(r'(?:src|href)="/panel/(?!v/|pwa/)', page.text)
    for path in (f"/panel/v/{build}/panel/trainer.js", f"/panel/v/{build}/panel/core.js", f"/panel/v/{build}/i18n/de.json"):
        assert phone.get(path).status_code == 200, path
    assert route_key(app.router.routes, {"type": "http", "method": "GET", "path": f"/panel/v/{build}/panel/app.js", "root_path": "",
                                         "headers": [], "query_string": b""}) == "GET /panel/*"


def test_route_key_names_templates_and_mounts(rig):
    app, *_ = rig
    scope = {"type": "http", "method": "PUT", "path": "/api/sound/playlists/pl12345678", "root_path": "", "headers": [],
             "query_string": b""}
    assert route_key(app.router.routes, scope) == "PUT /api/sound/playlists/{pid}"
    assert route_key(app.router.routes, {**scope, "method": "GET", "path": "/panel/app.js"}) == "GET /panel/*"
    assert route_key(app.router.routes, {**scope, "method": "GET", "path": "/nope"}) is None


def test_require_operator_refuses_a_trainer_even_without_the_guard(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    cookie = phone.cookies.get(OP_COOKIE)
    scope = {"type": "http", "method": "POST", "path": "/api/score", "headers": [(b"cookie", f"{OP_COOKIE}={cookie}".encode())],
             "client": PHONE, "query_string": b""}
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        app.state.auth.require_operator(Request(scope))
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        app.state.auth.require_admin(Request(scope))
    assert e.value.status_code == 401


def test_a_trainer_never_becomes_admin(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    assert phone.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 403
    sid = admin(app).cookies.get("su_admin")
    phone.cookies.set("su_admin", sid)                                     # a stolen admin session cookie does not lift it
    assert phone.get("/api/session").json()["role"] == "trainer"
    assert phone.get("/api/remote").status_code == 403


# ---- what a trainer may do -----------------------------------------------------------------------------------------
def test_a_trainer_runs_training_freier_lauf_and_eiskunstlauf_but_not_eisdisco(rig):
    app, op, engine, *_ = rig
    phone = pair_trainer(app, op)
    s = phone.post("/api/disco", json={"active": True, "kind": "training"}).json()
    assert s["disco"] == {"active": True, "kind": "training"}
    assert phone.post("/api/disco", json={"active": True, "kind": "free"}).json()["disco"]["kind"] == "free"
    assert phone.post("/api/disco", json={"active": True, "kind": "figure"}).json()["disco"]["kind"] == "figure"
    r = phone.post("/api/disco", json={"active": True, "kind": "disco"})
    assert r.status_code == 403 and engine.disco_kind == "figure"
    assert phone.post("/api/disco", json={"active": False}).json()["disco"]["active"] is False
    assert phone.post("/api/disco", json={"active": False}).status_code == 200                 # nothing runs: no-op


def test_a_trainer_cannot_end_eisdisco_or_touch_a_game(rig):
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    op.post("/api/disco", json={"active": True, "kind": "disco"}).raise_for_status()
    for path, body in (("/api/disco", {"active": False}), ("/api/disco", {"active": True, "kind": "training"}),
                       ("/api/sound/volume", {"master": 0.5}), ("/api/sound/player/play", {}),
                       ("/api/light/hall", {"on": True}), ("/api/sound/stop", {"layer": "music"})):
        r = phone.post(path, json=body)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "trainer_busy", (path, r.text)
    assert engine.disco and engine.disco_kind == "disco" and fake.state == [False]
    op.post("/api/disco", json={"active": False}).raise_for_status()
    op.post("/api/preset", json={"key": "FRIENDLY"}).raise_for_status()
    engine.board.goal("home", 1)                                           # the game is no longer untouched
    assert not engine.board.is_pristine()
    r = phone.post("/api/disco", json={"active": True, "kind": "training"})
    assert r.status_code == 409 and not engine.disco and engine.board.home.score == 1
    assert phone.post("/api/light/hall", json={"on": False}).status_code == 409
    assert phone.get("/api/sound/status").status_code == 200                # reading stays possible
    assert phone.get("/api/light/hall").status_code == 200


def test_music_transport_volume_and_playlists(rig):
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    svc.update_playlist("training", add_sound_ids=[svc.ids["a"], svc.ids["b"]])
    phone.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    svc.on_state(phone.get("/api/state").json())
    assert phone.post("/api/sound/player/play", json={"playlist_id": "training"}).status_code == 200
    assert phone.post("/api/sound/player/next").status_code == 200
    assert phone.post("/api/sound/player/prev").status_code == 200
    assert phone.post("/api/sound/player/pause").status_code == 200
    assert phone.post("/api/sound/volume", json={"master": 0.42, "mode": "training"}).status_code == 200
    assert svc.snapshot()["volume"]["master"] == 0.42
    assert phone.post("/api/sound/volume", json={"master": 0.5, "mode": "FRIENDLY"}).status_code == 403
    assert phone.post("/api/sound/stop", json={"layer": "music"}).status_code == 200
    assert phone.post("/api/sound/stop", json={"layer": "all"}).status_code == 403
    assert phone.post("/api/sound/stop").status_code == 403                                  # the default is "all"
    usb = {"usb": {"volume": "/media/x", "paths": ["a.mp3"]}}
    assert phone.post("/api/sound/player/play", json=usb).status_code == 403
    for forbidden in ("/api/sound/play", "/api/sound/play_event", "/api/sound/disco/play", "/api/sound/test_tone"):
        assert phone.post(forbidden, json={}).status_code == 403, forbidden


def test_a_failed_play_never_changes_the_source_or_the_running_music(rig):
    """Issue #73: Training starts with an empty list preselected. Play on it (or on an unknown id) was refused only after the
    player's source had been replaced, so the next play of that list resumed the OLD track and never started the list."""
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    svc.update_playlist("training", add_sound_ids=[svc.ids["a"], svc.ids["b"]])
    phone.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    svc.on_state(phone.get("/api/state").json())
    assert phone.post("/api/sound/player/play", json={"playlist_id": "training"}).status_code == 200
    started = len(svc.fake_player.started())
    mine = phone.post("/api/sound/playlists", json={"name": "Aufwärmen"}).json()["id"]
    empty = phone.post("/api/sound/player/play", json={"playlist_id": mine})
    assert empty.status_code == 409 and empty.json()["detail"]["code"] == "nothing_to_play"
    assert phone.post("/api/sound/player/play", json={"playlist_id": "nope"}).status_code == 404
    assert phone.post("/api/sound/player/play", json={"playlist_id": "freierlauf"}).status_code == 409   # an empty mode list
    assert svc.snapshot()["player"]["playlist_id"] == "training" and len(svc.fake_player.started()) == started
    phone.put(f"/api/sound/playlists/{mine}", json={"add_sound_ids": [svc.ids["c"]]}).raise_for_status()
    ok = phone.post("/api/sound/player/play", json={"playlist_id": mine})
    assert ok.status_code == 200 and ok.json()["tile_id"].startswith(mine)
    assert svc.snapshot()["player"]["playlist_id"] == mine and len(svc.fake_player.started()) == started + 1


def test_play_without_a_playlist_on_an_empty_mode_list_leaves_the_source(rig):
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    phone.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    svc.on_state(phone.get("/api/state").json())
    r = phone.post("/api/sound/player/play", json={"playlist_id": None})        # the Training list, empty here
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nothing_to_play"
    assert svc.snapshot()["player"]["playlist_id"] is None and svc.fake_player.started() == []


def test_next_and_prev_without_a_source_on_an_empty_list_leave_no_source(rig):
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    phone.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    svc.on_state(phone.get("/api/state").json())
    for step in ("next", "prev"):
        r = phone.post(f"/api/sound/player/{step}")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "nothing_to_play"
    assert svc.snapshot()["player"]["playlist_id"] is None and svc.fake_player.started() == []


def test_next_without_a_source_starts_the_picked_list(rig):
    """The default list (Training) is empty but the trainer picked a playable one: Next/Prev start the picked list."""
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    phone.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    svc.on_state(phone.get("/api/state").json())
    mine = phone.post("/api/sound/playlists", json={"name": "Aufwärmen"}).json()["id"]
    phone.put(f"/api/sound/playlists/{mine}", json={"add_sound_ids": [svc.ids["a"]]}).raise_for_status()
    assert phone.post("/api/sound/player/next", json={"playlist_id": "freierlauf"}).status_code == 409   # empty: nothing changes
    assert phone.post("/api/sound/player/next", json={"playlist_id": "nope"}).status_code == 404
    assert svc.snapshot()["player"]["playlist_id"] is None and svc.fake_player.started() == []
    r = phone.post("/api/sound/player/next", json={"playlist_id": mine})
    assert r.status_code == 200 and r.json()["tile_id"].startswith(mine)
    assert svc.snapshot()["player"]["playlist_id"] == mine
    other = phone.post("/api/sound/playlists", json={"name": "Zweite"}).json()["id"]
    phone.put(f"/api/sound/playlists/{other}", json={"add_sound_ids": [svc.ids["b"]]}).raise_for_status()
    assert phone.post("/api/sound/player/prev", json={"playlist_id": other}).status_code == 200
    assert svc.snapshot()["player"]["playlist_id"] == mine                      # a running source is never switched by Next/Prev


def test_the_hall_light_but_no_other_light(rig):
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    assert phone.post("/api/light/hall", json={"on": True}).json()["state"] == "on" and fake.state == [True]
    assert phone.get("/api/light/hall").status_code == 200
    assert phone.post("/api/light/hall", json={"on": False}).json()["state"] == "off" and fake.state == [False]
    for method, path in (("POST", "/api/light/press"), ("POST", "/api/light/off"), ("GET", "/api/light/status"),
                         ("GET", "/api/light/buttons"), ("PUT", "/api/light/config"), ("POST", "/api/light/hall/test")):
        assert phone.request(method, path, json={}).status_code == 403, path


def test_musik_stopp_wins_over_a_trainer(rig):
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    svc.update_playlist("training", add_sound_ids=[svc.ids["a"]])
    phone.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    svc.on_state(phone.get("/api/state").json())
    svc.lock_music()                    # internal since issue #372: no route sets it (the operator's answers 410)
    assert op.post("/api/sound/lock").status_code == 410
    assert phone.post("/api/sound/unlock", json={"resume": True}).status_code == 403
    assert phone.post("/api/sound/lock").status_code == 403
    assert phone.post("/api/sound/player/play", json={"playlist_id": "training"}).status_code == 423
    assert svc.snapshot()["locked"] is True and svc.fake_player.started() == []
    phone.post("/api/disco", json={"active": False}).raise_for_status()
    phone.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    assert svc.snapshot()["locked"] is True                                  # a mode start never releases it


def test_own_playlists_only(rig):
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    other = pair_trainer(app, op, client=OTHER)
    mine = phone.post("/api/sound/playlists", json={"name": "Aufwärmen"}).json()["id"]
    assert phone.get("/api/session").json()["own_playlists"] == [mine]
    assert "own_playlists" not in other.get("/api/session").json() or other.get("/api/session").json()["own_playlists"] == []
    assert "own_playlists" not in op.get("/api/session").json()
    theirs = op.post("/api/sound/playlists", json={"name": "Spieltag"}).json()["id"]
    upd = {"add_sound_ids": [svc.ids["a"]]}
    assert phone.put(f"/api/sound/playlists/{mine}", json=upd).status_code == 200
    assert phone.put(f"/api/sound/playlists/{theirs}", json=upd).status_code == 403
    assert phone.delete(f"/api/sound/playlists/{theirs}").status_code == 403
    for own_list in ("training", "eisdisco", "freierlauf"):
        assert phone.put(f"/api/sound/playlists/{own_list}", json=upd).status_code == 403, own_list
    assert other.put(f"/api/sound/playlists/{mine}", json=upd).status_code == 403            # another trainer phone
    assert op.put(f"/api/sound/playlists/{mine}", json={"name": "Warm-up"}).status_code == 200   # operators edit any
    ids = [p["id"] for p in phone.get("/api/sound/playlists").json()]
    assert {mine, theirs, "training"} <= set(ids)                                           # every list to pick from
    # any existing list plays, own or not
    phone.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    svc.update_playlist(theirs, add_sound_ids=[svc.ids["b"]])
    svc.on_state(phone.get("/api/state").json())
    assert phone.post("/api/sound/player/play", json={"playlist_id": theirs}).status_code == 200
    phone.post("/api/sound/player/pause")
    # deleting its own list (also while a game runs: own lists touch no game) forgets the ownership
    phone.post("/api/disco", json={"active": False}).raise_for_status()
    engine.board.goal("home", 1)
    assert phone.delete(f"/api/sound/playlists/{mine}").status_code == 200
    dev_id = next(d["id"] for d in app.state.config.devices() if d.get("role") == "trainer")
    assert app.state.config.trainer_playlists(dev_id) == []
    assert mine not in [p["id"] for p in op.get("/api/sound/playlists").json()]


def test_a_trainer_may_not_delete_a_list_an_operator_bound_to_an_event(rig):
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    mine = phone.post("/api/sound/playlists", json={"name": "Tor"}).json()["id"]
    phone.put(f"/api/sound/playlists/{mine}", json={"add_sound_ids": [svc.ids["a"]]}).raise_for_status()
    op.put("/api/sound/events/goal_home", json={"playlist_id": mine}).raise_for_status()
    r = phone.delete(f"/api/sound/playlists/{mine}")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "in_use"
    before = next(p for p in op.get("/api/sound/playlists").json() if p["id"] == mine)
    for body in ({"add_sound_ids": [svc.ids["b"]]}, {"tile_ids": []}, {"name": "Torhymne"}, {"shuffle": True}):
        r = phone.put(f"/api/sound/playlists/{mine}", json=body)                 # the game sound is not the trainer's
        assert r.status_code == 409 and r.json()["detail"]["code"] == "in_use", body
    assert next(p for p in op.get("/api/sound/playlists").json() if p["id"] == mine) == before
    assert op.put(f"/api/sound/playlists/{mine}", json={"name": "Torhymne"}).status_code == 200   # operators still may
    op.put("/api/sound/events/goal_home", json={"playlist_id": None}).raise_for_status()           # unbound again:
    assert phone.put(f"/api/sound/playlists/{mine}", json={"name": "Tor 2"}).status_code == 200    # the trainer's again


def test_own_playlists_are_bounded(rig, monkeypatch):
    app, op, *_ = rig
    from stadionuhr import api_sound, config
    monkeypatch.setattr(config, "TRAINER_MAX_PLAYLISTS", 2)
    monkeypatch.setattr(api_sound, "TRAINER_MAX_PLAYLISTS", 2)
    phone = pair_trainer(app, op)
    for i in range(2):
        assert phone.post("/api/sound/playlists", json={"name": f"L{i}"}).status_code == 200
    n = len(op.get("/api/sound/playlists").json())
    assert phone.post("/api/sound/playlists", json={"name": "L3"}).status_code == 409
    assert len(op.get("/api/sound/playlists").json()) == n                     # nothing left behind


def trainer_id(app, n: int = 0) -> str:
    return [d["id"] for d in app.state.config.devices() if d.get("role") == "trainer"][n]


def test_stale_ownership_neither_counts_nor_shows(rig):
    """Owned ids the board no longer has (an operator deleted them, a board restore dropped them) are forgotten: the
    trainer may create again and /api/session shows none of them."""
    from stadionuhr.config import TRAINER_MAX_PLAYLISTS
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    ids = [phone.post("/api/sound/playlists", json={"name": f"T{i}"}).json()["id"] for i in range(TRAINER_MAX_PLAYLISTS)]
    r = phone.post("/api/sound/playlists", json={"name": "one more"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "too_many"
    for pid in ids:                                                        # the operator cleans up
        assert op.delete(f"/api/sound/playlists/{pid}").status_code == 200
    assert phone.get("/api/session").json()["own_playlists"] == []
    assert app.state.config.trainer_playlists(trainer_id(app)) == []      # forgotten at the operator's delete
    fresh = phone.post("/api/sound/playlists", json={"name": "new"})
    assert fresh.status_code == 200, fresh.text
    assert phone.get("/api/session").json()["own_playlists"] == [fresh.json()["id"]]
    # gone behind the API's back (the sound process restored an older board): hidden at once, forgotten on delete
    svc.delete_playlist(fresh.json()["id"])
    assert phone.get("/api/session").json()["own_playlists"] == []
    r = phone.delete(f"/api/sound/playlists/{fresh.json()['id']}")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_found"
    assert app.state.config.trainer_playlists(trainer_id(app)) == []
    # stale ids are dropped before the limit is counted, so a full set of stale ids never blocks a create
    stale = [phone.post("/api/sound/playlists", json={"name": f"S{i}"}).json()["id"] for i in range(TRAINER_MAX_PLAYLISTS)]
    for pid in stale:
        svc.delete_playlist(pid)
    assert len(app.state.config.trainer_playlists(trainer_id(app))) == TRAINER_MAX_PLAYLISTS
    r = phone.post("/api/sound/playlists", json={"name": "after restore"})
    assert r.status_code == 200, r.text
    assert app.state.config.trainer_playlists(trainer_id(app)) == [r.json()["id"]]


def test_a_board_replaced_by_the_admin_drops_trainer_ownership(rig):
    app, op, engine, svc, fake = rig
    adm = admin(app)
    before = adm.get("/api/sound/board").content
    phone = pair_trainer(app, op)
    mine = phone.post("/api/sound/playlists", json={"name": "Mine"}).json()["id"]
    assert app.state.config.trainer_playlists(trainer_id(app)) == [mine]
    r = adm.put("/api/sound/board", content=before, headers={"Content-Type": "application/json"})
    assert r.status_code == 200, r.text
    assert app.state.config.trainer_playlists(trainer_id(app)) == []
    assert phone.get("/api/session").json()["own_playlists"] == []


def test_trainer_lists_never_use_up_the_board_for_the_operators(rig):
    """Trainers together own at most TRAINER_MAX_PLAYLISTS_TOTAL lists and never leave fewer than
    TRAINER_OPERATOR_RESERVE free board slots; the operators can always still create."""
    from stadionuhr.config import TRAINER_MAX_PLAYLISTS, TRAINER_MAX_PLAYLISTS_TOTAL, TRAINER_OPERATOR_RESERVE
    from stadionuhr.sound.board import MAX_PLAYLISTS
    app, op, engine, svc, fake = rig
    phones = [pair_trainer(app, op, client=(f"192.168.1.{70 + n}", 4000))
              for n in range(TRAINER_MAX_PLAYLISTS_TOTAL // TRAINER_MAX_PLAYLISTS + 1)]
    made = 0
    for n, phone in enumerate(phones[:-1]):
        for i in range(TRAINER_MAX_PLAYLISTS):
            r = phone.post("/api/sound/playlists", json={"name": f"T{n}-{i}"})
            assert r.status_code == 200, (n, i, r.text)
            made += 1
    assert made == TRAINER_MAX_PLAYLISTS_TOTAL
    n = len(op.get("/api/sound/playlists").json())
    r = phones[-1].post("/api/sound/playlists", json={"name": "one too many"})     # a fresh phone: the total is reached
    assert r.status_code == 409 and r.json()["detail"]["code"] == "too_many"
    assert len(op.get("/api/sound/playlists").json()) == n                            # nothing left behind
    assert op.post("/api/sound/playlists", json={"name": "Op"}).status_code == 200
    # the operator reserve: one trainer list is refused once it would leave fewer than the reserve free
    assert phones[0].delete(f"/api/sound/playlists/{app.state.config.trainer_playlists(trainer_id(app))[0]}").status_code == 200
    while len(op.get("/api/sound/playlists").json()) < MAX_PLAYLISTS - TRAINER_OPERATOR_RESERVE:
        op.post("/api/sound/playlists", json={"name": "Op"}).raise_for_status()
    r = phones[-1].post("/api/sound/playlists", json={"name": "no room"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "too_many"
    while len(op.get("/api/sound/playlists").json()) < MAX_PLAYLISTS:                   # the operators fill the rest
        op.post("/api/sound/playlists", json={"name": "Op"}).raise_for_status()


def test_a_test_game_or_gott_modus_gates_the_trainer_also_while_training_runs(rig, monkeypatch):
    app, op, engine, svc, fake = rig
    phone = pair_trainer(app, op)
    phone.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    assert phone.post("/api/light/hall", json={"on": True}).status_code == 200
    journal = app.state.journal
    assert journal.new_game(test="manual-test")                   # a HockeyOnline test link while Training runs
    for path, body in (("/api/light/hall", {"on": False}), ("/api/sound/volume", {"master": 0.4}),
                       ("/api/disco", {"active": False})):
        r = phone.post(path, json=body)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "trainer_busy", (path, r.text)
        assert "Testspiel" in r.json()["detail"]["message"]
    assert engine.disco and engine.disco_kind == "training"
    journal.test = None
    assert phone.post("/api/light/hall", json={"on": False}).status_code == 200
    monkeypatch.setattr(type(engine.god), "active", property(lambda self: True))     # Gott-Modus while Training runs
    r = phone.post("/api/light/hall", json={"on": True})
    assert r.status_code == 409 and "Gott-Modus" in r.json()["detail"]["message"], r.text


def test_mode_memory_only_for_the_trainer_kinds(rig):
    app, op, engine, *_ = rig
    phone = pair_trainer(app, op)
    phone.post("/api/disco", json={"active": True, "kind": "training"}).raise_for_status()
    assert phone.put("/api/mode-memory", json={"playlist": "training"}).json()["mode"] == "training"
    assert phone.get("/api/mode-memory").json()["playlist"] == "training"
    assert phone.put("/api/mode-memory", json={"scene": "Show"}).status_code == 403
    assert phone.put("/api/mode-memory", json={"playlist": "x", "mode": "FRIENDLY"}).status_code == 403
    assert phone.put("/api/mode-memory", json={"playlist": "x", "mode": "disco"}).status_code == 403


# ---- the other channels ---------------------------------------------------------------------------------------------
def test_the_websocket_pushes_state_but_never_holds_the_horn_for_a_trainer(rig):
    app, op, engine, *_ = rig
    phone = pair_trainer(app, op)
    with phone.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "state"
        ws.send_text(json.dumps({"type": "horn_hold", "id": "t1", "on": True}))
        msgs = []
        while len(msgs) < 40 and not any(m.get("type") == "horn_hold_ended" for m in msgs):
            msgs.append(ws.receive_json())
        ended = [m for m in msgs if m.get("type") == "horn_hold_ended"]
        assert ended and ended[0]["reason"] == "operator"
    assert engine.horn_leases.wanted() is False


def test_an_api_token_is_not_a_trainer_cookie_and_back(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    cookie = phone.cookies.get(OP_COOKIE)
    r = TestClient(app, client=OTHER).get("/api/sound/status", headers={"Authorization": f"Bearer {cookie}"})
    assert r.status_code == 401                                              # the device token is no API token
    r = TestClient(app, client=OTHER).get("/api/sound/status", headers={"Authorization": f"Bearer su_{cookie}"})
    assert r.status_code == 401


def test_the_remote_command_channel_does_not_take_a_trainer_device(rig):
    """The WebRTC remote (stadionuhr/remote) authenticates with its own hub token, never a paired-device cookie, and it is
    not mounted by create_app: a trainer phone has no way into its commands (start, goal, penalty ...)."""
    app, op, engine, *_ = rig
    phone = pair_trainer(app, op)
    assert "/api/remote/offer" not in {getattr(r, "path", None) for r in app.routes}
    from stadionuhr.remote.commands import Dispatcher, Session
    sent, closed = [], []
    sess = Session(engine, Dispatcher(engine), "hub-secret", sent.append, lambda: closed.append(True))
    sess.on_message(json.dumps({"type": "auth", "token": phone.cookies.get(OP_COOKIE)}))
    assert json.loads(sent[0]) == {"type": "auth", "ok": False, "error": "auth required"} and closed
    assert phone.post("/api/remote/offer", json={"sdp": "x"}).status_code == 403


def test_a_trainer_phone_can_still_be_paired_as_operator(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    code = admin(app).post("/api/override", json={}).json()["code"]
    assert phone.get(f"/o/{code}", follow_redirects=False).status_code == 303
    assert phone.get("/api/session").json()["role"] == "operator"


def test_pages_send_a_trainer_to_its_own_page(rig):
    app, op, *_ = rig
    phone = pair_trainer(app, op)
    for path in ("/", "/panel"):
        r = phone.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/trainer", path
    r = phone.get("/trainer")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert op.get("/panel", follow_redirects=False).status_code == 200                    # the panel stays the panel


def test_the_trainer_code_is_masked_in_the_access_log_and_never_cached_or_referred(rig):
    import logging

    import uvicorn

    from stadionuhr.auth import redact_override
    app, op, *_ = rig
    token = qr(op)
    for path in (f"/t/{token}", f"/T/{token}", f"/%74/{token}", f"/t/{token}?x=1", f"/t//{token}", f"//t//{token}",
                 f"/t///{token}", f"/t/%2F{token}", f"/r/{token}", f"/R/{token}", f"/%72/{token}", f"/r//{token}"):
        out = redact_override(f'192.168.1.60:4000 - "GET {path} HTTP/1.1" 303')
        assert token not in out and "***" in out, path
    assert "/api/state" in redact_override("GET /api/state HTTP/1.1")
    uvicorn.Config(app, log_level="info")                            # uvicorn configures its loggers here (filter stays)
    seen = []

    class Grab(logging.Handler):
        def emit(self, record):
            seen.append(self.format(record))
    access = logging.getLogger("uvicorn.access")
    h = Grab()
    access.addHandler(h)
    op_token = admin(app).get("/api/remote").json()["url"].rsplit("/r/", 1)[1]      # the operator pairing QR
    try:
        for path in (f"/t/{token}", f"/t//{token}", f"/r/{op_token}", f"/r//{op_token}"):
            access.info('%s - "%s %s HTTP/%s" %d', "192.168.1.60:4000", "GET", path, "1.1", 303)
    finally:
        access.removeHandler(h)
    assert len(seen) == 4 and not any(t in line for line in seen for t in (token, op_token)), seen
    assert ["/t/***" in seen[0], "/t//***" in seen[1], "/r/***" in seen[2], "/r//***" in seen[3]] == [True] * 4, seen
    ok = TestClient(app, client=PHONE).get(f"/t/{token}", follow_redirects=False)
    gone = TestClient(app, client=OTHER).get(f"/t/{token}", follow_redirects=False)
    for r in (ok, gone):
        assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer", r.status_code
    assert (ok.status_code, gone.status_code) == (303, 410)


def test_AC6_447_a_trainer_copy_belongs_to_that_trainer_and_counts_against_its_limit(rig, monkeypatch):
    app, op, engine, svc, fake = rig
    from stadionuhr import api_sound, config
    monkeypatch.setattr(config, "TRAINER_MAX_PLAYLISTS", 2)
    monkeypatch.setattr(api_sound, "TRAINER_MAX_PLAYLISTS", 2)
    phone = pair_trainer(app, op)
    theirs = op.post("/api/sound/playlists", json={"name": "Spieltag"}).json()["id"]
    op.put(f"/api/sound/playlists/{theirs}", json={"add_sound_ids": [svc.ids["a"]]}).raise_for_status()
    op.put("/api/sound/events/goal_home", json={"playlist_id": theirs}).raise_for_status()
    r = phone.post(f"/api/sound/playlists/{theirs}/clone")
    assert r.status_code == 200, r.text
    mine = r.json()["id"]
    assert phone.get("/api/session").json()["own_playlists"] == [mine] and r.json()["bound"] == []
    assert phone.put(f"/api/sound/playlists/{mine}", json={"name": "Warm-up"}).status_code == 200       # editable
    assert phone.put(f"/api/sound/playlists/{theirs}", json={"name": "x"}).status_code in (403, 409)    # the source is not
    assert phone.post(f"/api/sound/playlists/{mine}/clone").status_code == 200
    n = len(op.get("/api/sound/playlists").json())
    assert phone.post(f"/api/sound/playlists/{mine}/clone").status_code == 409                           # 2 own lists at most
    assert len(op.get("/api/sound/playlists").json()) == n
