"""HTTP API of the hockey-online relay link: roles, same origin, bodies never quoted, token never returned, backup
secrets, no network when unpaired (the relay is a local fake, tests/ho_relay_fakes.py)."""
import io
import json
import time
import zipfile

import pytest
from ho_relay_fakes import FakeRelay, wait_for
from fastapi.testclient import TestClient
from sound_fakes import make_service

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)


@pytest.fixture
def rig(tmp_path):
    fake = FakeRelay()
    app = create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "captures", data_dir=tmp_path / "data",
                     sound=make_service(tmp_path / "snd"),
                     ho_relay_kw={"base": fake.base, "ws_base": fake.ws_base, "sample_s": 0.02, "ping_first_s": 0.05,
                                  "backoff": (0.05, 0.1)})
    clients = []

    def client(host=LOCAL, admin=False):
        c = TestClient(app, client=host)
        c.__enter__()
        clients.append(c)
        if admin:
            assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        return c
    yield client, app, fake
    for c in clients:
        c.__exit__(None, None, None)
    fake.close()


def test_roles_and_same_origin(rig):
    client, app, fake = rig
    viewer, op = client(OTHER), client()
    for method, path in [("get", "/api/ho/relay/status"), ("post", "/api/ho/relay/pair"), ("post", "/api/ho/relay/unpair")]:
        assert getattr(viewer, method)(path).status_code == 401, path
    st = op.get("/api/ho/relay/status")
    assert st.status_code == 200 and st.json()["state"] == "unpaired" and st.json()["paired"] is False
    r = op.post("/api/ho/relay/pair", json={"code": "7KQ2-M9XD"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and fake.redeems == []
    assert app.state.ho_relay._thread is None                  # not paired: no thread, no network
    assert fake.handshakes == []


@pytest.mark.parametrize("raw,ctype", [(b'"7KQ2-M9XD"', "application/json"), (b'{"code": "7KQ2-M9XD", "x": 1}', "application/json"),
                                       (b"code=7KQ2-M9XD", "application/x-www-form-urlencoded"), (b"{", "application/json"),
                                       (b'{"code": "' + b"A" * 2000 + b'"}', "application/json")])
def test_bad_bodies_never_quote_the_code(rig, raw, ctype):
    client, _, fake = rig
    r = client().post("/api/ho/relay/pair", content=raw, headers={"Content-Type": ctype})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_body"
    assert "7KQ2" not in r.text and "AAAA" not in r.text and fake.redeems == []


def test_pair_status_unpair_and_errors(rig):
    client, app, fake = rig
    op = client()
    r = op.post("/api/ho/relay/pair", json={"code": "7KQ2-M9XD"})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "code_unknown"
    r = op.post("/api/ho/relay/pair", json={"code": "nope"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_code"
    link_id, code = fake.create_link()
    r = op.post("/api/ho/relay/pair", json={"code": code.lower()})
    assert r.status_code == 200, r.text
    token = app.state.config.get("ho_relay")["token"]
    assert token not in r.text
    wait_for(lambda: op.get("/api/ho/relay/status").json()["state"] == "online")
    st = op.get("/api/ho/relay/status")
    assert token not in st.text and st.json()["link"] == link_id[:4]
    assert token not in op.get("/api/config").text
    admin = client(admin=True)
    assert token not in admin.get("/api/admin/state").text
    r = op.post("/api/ho/relay/pair", json={"code": code})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "already_paired"
    r = op.post("/api/ho/relay/unpair")
    assert r.status_code == 200 and r.json()["end_confirmed"] is True and r.json()["state"] == "ended"
    assert app.state.config.get("ho_relay") is None


def test_token_is_a_backup_secret(rig):
    client, app, fake = rig
    op, admin = client(), client(admin=True)
    _, code = fake.create_link()
    assert op.post("/api/ho/relay/pair", json={"code": code}).status_code == 200
    token = app.state.config.get("ho_relay")["token"]

    def config_of(resp):
        assert resp.status_code == 200, resp.text
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            return json.loads(z.read("config.json"))
    plain = config_of(admin.get("/api/backup"))
    assert "ho_relay" not in plain and token not in json.dumps(plain)
    full = config_of(admin.get("/api/backup", params={"secrets": 1, "confirm": "export-secrets"}))
    assert full["ho_relay"]["token"] == token
    bundle = admin.get("/api/backup", params={"secrets": 1, "confirm": "export-secrets"}).content
    r = admin.post("/api/restore", params={"secrets": 1, "confirm": "export-secrets"}, content=bundle,
                   headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text                       # a bundle with the link passes the restore check
    assert app.state.config.get("ho_relay")["token"] == token


def test_panel_status_line_strings_and_mount():
    import re
    import shutil
    import subprocess
    from pathlib import Path

    web = Path(__file__).parent.parent / "stadionuhr" / "web"
    js = (web / "panel" / "horelay.js").read_text("utf-8")
    used = set(re.findall(r"t\('(horelay\.[A-Za-z.]+?)'", js))
    # Dynamic keys ('horelay.state.' + x, 'horelay.card.' + connKey) are scanned as bare prefixes ending in '.'; a prefix
    # is only skipped because the full key set it can produce is checked here (states of the relay, connKey of fieldRow).
    dynamic = {
        "horelay.state.": ("connecting", "online", "offline", "ending", "ended", "wrong_link"),
        "horelay.card.": ("connecting", "offline", "ending", "wrong_link", "off"),
    }
    prefixes = {k for k in used if k.endswith(".")}
    assert prefixes <= set(dynamic), sorted(prefixes - set(dynamic))
    used -= prefixes
    used |= {p + s for p, ss in dynamic.items() for s in ss}
    for lang in ("de", "en"):
        d = json.loads((web / "i18n" / f"{lang}.json").read_text("utf-8"))
        assert used <= set(d), (lang, sorted(used - set(d)))
    assert "mountRelayStatus()" in (web / "panel" / "app.js").read_text("utf-8")
    node = shutil.which("node")
    if node:
        r = subprocess.run([node, "--check", str(web / "panel" / "horelay.js")], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


# ---- operator login only, the P1 journal feeds the relay ----------------------------------------------------------------
def test_pair_and_unpair_refuse_an_api_token_but_the_status_reads(rig):
    client, app, fake = rig
    tok = client(admin=True).post("/api/admin/tokens", json={"name": "laptop"}).json()["token"]
    other, h = client(OTHER), {"Authorization": f"Bearer {tok}"}
    _, code = fake.create_link()
    r = other.post("/api/ho/relay/pair", json={"code": code}, headers=h)
    assert r.status_code == 403 and fake.redeems == [] and app.state.config.get("ho_relay") is None
    assert other.post("/api/ho/relay/unpair", headers=h).status_code == 403
    assert other.get("/api/ho/relay/status", headers=h).status_code == 200
    assert client().post("/api/ho/relay/pair", json={"code": code}).status_code == 200      # the panel itself


def play_period(op):
    assert op.post("/api/pregame/begin").status_code == 200
    assert op.post("/api/clock/start").status_code == 200
    assert op.post("/api/clock/stop").status_code == 200
    assert op.post("/api/period/end").status_code == 200


def journal_ids(op, *types):
    return [e["id"] for e in op.get("/api/journal").json()["entries"] if e["type"] in types]


def test_journal_entries_go_to_the_relay_with_the_journals_ids_once(rig):
    client, app, fake = rig
    op = client()
    _, code = fake.create_link()
    assert op.post("/api/ho/relay/pair", json={"code": code}).status_code == 200
    wait_for(lambda: op.get("/api/ho/relay/status").json()["state"] == "online")
    play_period(op)
    wait_for(lambda: len(fake.stored()) >= 2, what="period start and end at the relay")
    time.sleep(0.4)                                                    # a second copy from the clock tracker would show
    stored = fake.stored()
    assert [e["type"] for e in stored] == ["period.start", "period.end"]
    assert [e["id"] for e in stored] == journal_ids(op, "period.start", "period.end")
    assert all(e["id"].startswith("suj_") for e in stored)
    wait_for(lambda: op.get("/api/ho/relay/status").json()["pending"] == 0)


def test_unpaired_relay_takes_nothing_from_the_journal(rig):
    client, app, fake = rig
    op = client()
    play_period(op)
    assert app.state.ho_relay.outbox.entries() == [] and fake.handshakes == [] and fake.redeems == []


def test_a_test_game_may_use_the_relay(rig):
    client, app, fake = rig
    op = client()
    _, code = fake.create_link()
    assert op.post("/api/ho/relay/pair", json={"code": code}).status_code == 200
    wait_for(lambda: op.get("/api/ho/relay/status").json()["state"] == "online")
    with app.state.ho_relay.board.lock:
        assert app.state.journal.new_game(test="manual-test")
    play_period(op)
    wait_for(lambda: len(fake.stored()) >= 2, what="a test game's entries at the relay")
    assert app.state.journal.test == "manual-test"
    assert [e["id"] for e in fake.stored()] == journal_ids(op, "period.start", "period.end")


def test_the_card_strings_exist_in_both_languages():
    import re
    from pathlib import Path
    web = Path(__file__).parent.parent / "stadionuhr" / "web"
    used = set(re.findall(r"t\('(horelay\.[A-Za-z.]+?)'", (web / "panel" / "ho-relay-card.js").read_text("utf-8")))
    assert {"horelay.card.title", "horelay.card.pair", "horelay.card.unpair", "horelay.pending"} <= used
    for lang in ("de", "en"):
        d = json.loads((web / "i18n" / f"{lang}.json").read_text("utf-8"))
        assert used <= set(d), (lang, sorted(used - set(d)))
        assert all("\u2014" not in d[k] for k in used)
