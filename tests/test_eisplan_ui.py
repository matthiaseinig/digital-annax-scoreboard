"""Eisplan UI (issue #19): the pregame card (web/panel/eisplan.js), the admin section (admin-eisplan.js) and the server
wiring behind them. Static source checks like test_pregame_ui.py, the pure helpers through node, and API-level flows."""
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path

import pytest
from eisplan_fakes import SAMPLE, URL, Clock, Feed
from fastapi.testclient import TestClient
from sound_fakes import make_service

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

WEB = Path(__file__).resolve().parents[1] / "stadionuhr" / "web"
PANEL = WEB / "panel"
LOCAL = ("127.0.0.1", 5000)
DASHES = (chr(0x2014), chr(0x2013))
NEW_JS = ["eisplan.js", "eisplan-math.js", "admin-eisplan.js", "pregame.js", "admin.js", "start.js"]


def texts(lang):
    return json.loads((WEB / "i18n" / f"{lang}.json").read_text("utf-8"))


def ics(*events):
    body = "".join(f"BEGIN:VEVENT\nUID:t{i}@example.invalid\nDTSTART;TZID=Europe/Berlin:{s}\nDTEND;TZID=Europe/Berlin:{e}\nSUMMARY:{title}\nEND:VEVENT\n"
                   for i, (s, e, title) in enumerate(events))
    return ("BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//synthetic//ui test//EN\n" + body + "END:VCALENDAR\n").encode()


# ---- static UI ------------------------------------------------------------------------------------------------------
def test_texts_exist_in_both_languages_without_dashes():
    de, en = texts("de"), texts("en")
    assert set(de) == set(en)
    keys = {k for k in de if k.startswith("eplan.")}
    assert {"eplan.title", "eplan.type.game", "eplan.type.tournament", "eplan.type.training", "eplan.type.free", "eplan.type.disco",
            "eplan.type.other", "eplan.admin.title"} <= keys
    for lang in (de, en):
        assert not [k for k, v in lang.items() if any(d in v for d in DASHES)]


@pytest.mark.parametrize("name", ["eisplan.js", "admin-eisplan.js"])
def test_every_text_key_used_exists_and_no_dashes(name):
    src = (PANEL / name).read_text("utf-8")
    keys = set(re.findall(r"\bt\('([a-zA-Z0-9_.]+)'", src))
    assert keys, name
    de = texts("de")
    assert not sorted(k for k in keys if not k.endswith(".") and k not in de)
    assert not any(d in src for d in DASHES)


def test_math_module_keys_exist():
    src = (PANEL / "eisplan-math.js").read_text("utf-8")
    de = texts("de")
    assert not sorted(k for k in set(re.findall(r"'(eplan\.[a-zA-Z0-9_.]+)'", src)) if k not in de and not k.endswith("."))
    assert {"eplan.type.free", "eplan.type.disco", "eplan.type.other"} <= set(de)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("name", NEW_JS)
def test_scripts_parse(name):
    out = subprocess.run(["node", "--check", str(PANEL / name)], capture_output=True, text=True, timeout=60, check=False)
    assert out.returncode == 0, out.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_pure_helpers():
    out = subprocess.run(["node", str(Path(__file__).with_name("eisplan_math_check.mjs"))], capture_output=True, text=True, timeout=60, check=False)
    assert out.returncode == 0, out.stdout + out.stderr


def test_pregame_hook_is_small_and_the_card_never_adds_a_green_button():
    pre = (PANEL / "pregame.js").read_text("utf-8")
    assert "eisplan.js" in pre and "eisplanCard" in pre
    src = (PANEL / "eisplan.js").read_text("utf-8")
    assert "btn-blue" not in src and "pg-begin" not in src          # "Spiel beginnen" stays the only green button
    assert "/api/eisplan?date=" in src and "/api/eisplan/adopt" in src
    assert "/api/preset" not in src and "/api/team/" not in src      # one server call, never a client-side multi-call prefill
    assert "confirm" in src.lower()                                  # the change list is confirmed first
    assert "isPristine" in src                                       # never during a running game


def test_card_hides_without_a_feed_and_retries_a_failed_load_after_30_seconds():
    src = (PANEL / "eisplan.js").read_text("utf-8")
    assert "RETRY_MS = 30 * 1000" in src and "data.configured === false" in src
    assert re.search(r"\.pg-eis\[hidden\]\s*\{\s*display:\s*none", (PANEL / "panel.css").read_text("utf-8"))


def test_an_empty_replace_in_admin_is_a_hint_and_never_a_removal():
    src = (PANEL / "admin-eisplan.js").read_text("utf-8")
    assert "eplan.admin.enterUrl" in src
    assert src.count("send('')") == 1                     # only "Entfernen" (behind its confirmation) removes
    assert "send(input.value" not in src
    for lang in ("de", "en"):
        assert "eplan.admin.enterUrl" in texts(lang)


def test_the_card_never_reaches_the_board_or_the_fan_display():
    for name in ("board.js", "clockface.js", "fitname.js"):
        assert "eisplan" not in (PANEL / name).read_text("utf-8").lower(), name
    for path in WEB.glob("*.js"):
        assert "api/eisplan" not in path.read_text("utf-8"), path


def test_admin_section_is_write_only_and_wired():
    src = (PANEL / "admin-eisplan.js").read_text("utf-8")
    assert "/api/eisplan/config" in src and "/api/eisplan/status" in src and "/api/eisplan/refresh" in src
    assert "{url}" in src
    admin = (PANEL / "admin.js").read_text("utf-8")
    assert "eisplanCard" in admin and "admin-eisplan.js" in admin
    # the address is never filled back into a field or logged
    assert not re.search(r"input\.value\s*=(?!\s*'')", src) and "console." not in src


# ---- server wiring ----------------------------------------------------------------------------------------------------
@pytest.fixture
def rig(tmp_path, monkeypatch):
    feed = Feed(SAMPLE)
    monkeypatch.setattr("stadionuhr.eisplan.service.fetch", feed)
    monkeypatch.setattr("stadionuhr.eisplan.service._now", Clock())
    app = create_app(Engine(MockTransport(), Scoreboard()), tmp_path / "captures", data_dir=tmp_path / "data",
                     sound=make_service(tmp_path / "snd"))
    clients = []

    def client(admin=False):
        c = TestClient(app, client=LOCAL)
        c.__enter__()
        clients.append(c)
        if admin:
            assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        return c
    yield client, app, feed
    for c in clients:
        c.__exit__(None, None, None)


def load(client, app, admin_client, ics_bytes=None):
    if ics_bytes is not None:
        app.state.eisplan.fetcher = lambda url, **kw: __import__("stadionuhr.eisplan.fetch", fromlist=["Fetched"]).Fetched(ics_bytes)
    assert admin_client.post("/api/eisplan/config", json={"url": URL}).status_code == 200
    assert app.state.eisplan.refresh() is True


def game_entry(op, date="2026-11-28"):
    return next(e for e in op.get("/api/eisplan", params={"date": date}).json()["entries"] if e["type"] == "game")


def adopt_body(e, date="2026-11-28"):
    return {"date": date, "start": e["start"], "title": e["title"]}


def test_adopt_applies_the_mode_and_both_teams_in_one_call(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    assert (e["mode"], e["home"], e["away"]) == ("DEB_U11_A", "ESV Türkheim", "EV Buchloe")
    assert op.get("/api/state").json()["pristine"] is True
    r = op.post("/api/eisplan/adopt", json=adopt_body(e))
    assert r.status_code == 200, r.text
    s = r.json()
    assert (s["preset"], s["home"]["name"], s["guest"]["name"]) == ("DEB_U11_A", "ESV Türkheim", "EV Buchloe")
    assert s["pregame"]["active"] is True and s["pristine"] is True
    # the entry's faceoff is the game's (the prestart switch of the game view shows from a minute before it)
    assert e["faceoff"], e
    want = int(__import__("datetime").datetime.fromisoformat(e["faceoff"]).timestamp() * 1000)
    assert s["prestart"]["faceoff_at"] == want and s["prestart"]["active"] is False
    names = {c["name"] for c in op.get("/api/teams").json()}
    assert {"ESV Türkheim", "EV Buchloe"} <= names                    # a new name creates the club in the library
    # a changed guest and the same entry again: the known club is loaded, nothing is duplicated
    assert code(op.post("/api/eisplan/adopt", json=adopt_body(e))) == "same"          # everything already holds
    op.post("/api/team/guest", json={"name": "Anderer EC"})
    assert op.post("/api/eisplan/adopt", json=adopt_body(e)).status_code == 200
    assert len(op.get("/api/teams").json()) == len(names) + 1


def code(r):
    return r.json()["detail"]["code"]


def test_adopt_is_refused_with_a_code_and_changes_nothing_when_the_game_is_not_pristine(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    before = op.get("/api/state").json()
    assert op.post("/api/pregame/begin").status_code == 200
    r = op.post("/api/eisplan/adopt", json=adopt_body(e))
    assert (r.status_code, code(r)) == (409, "not_pregame")
    op.post("/api/pregame/back")
    op.post("/api/pregame/start")                                      # the warm-up countdown runs: touched
    r = op.post("/api/eisplan/adopt", json=adopt_body(e))
    assert (r.status_code, code(r)) == (409, "touched")
    s = op.get("/api/state").json()
    assert (s["preset"], s["home"]["name"], s["guest"]["name"]) == (before["preset"], before["home"]["name"], before["guest"]["name"])
    assert op.get("/api/teams").json() == []


def test_adopt_refuses_unknown_entries_and_entries_that_suggest_nothing(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    r = op.post("/api/eisplan/adopt", json={**adopt_body(e), "title": "gibt es nicht"})
    assert (r.status_code, code(r)) == (404, "entry_gone")
    assert op.post("/api/eisplan/adopt", json={**adopt_body(e), "date": "28.11.2026"}).status_code == 422
    train = next(x for x in op.get("/api/eisplan", params={"date": "2026-12-05"}).json()["entries"] if x["title"] == "Ohne Ende")      # no mode
    assert train["mode_kind"] is None
    r = op.post("/api/eisplan/adopt", json=adopt_body(train, "2026-12-05"))
    assert (r.status_code, code(r)) == (409, "nothing")


def test_adopt_that_fails_halfway_leaves_everything_as_it_was(rig, monkeypatch):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    assert op.post("/api/team/home", json={"name": "Alt Heim"}).status_code == 200
    before = op.get("/api/state").json()
    clubs = op.get("/api/teams").json()
    from stadionuhr import teams as teams_mod
    real, calls = teams_mod.TeamLibrary.create, []

    def flaky(self, name, **kw):
        calls.append(name)
        if len(calls) == 2:                                           # the guest team fails after mode and home went through
            raise ValueError("boom")
        return real(self, name, **kw)
    monkeypatch.setattr(teams_mod.TeamLibrary, "create", flaky)
    r = op.post("/api/eisplan/adopt", json=adopt_body(e))
    assert (r.status_code, code(r)) == (409, "apply_failed") and len(calls) == 2
    s = op.get("/api/state").json()
    assert (s["preset"], s["home"]["name"], s["guest"]["name"]) == (before["preset"], "Alt Heim", before["guest"]["name"])
    assert s["home"]["color"] == before["home"]["color"] and s["pristine"] is True
    assert op.get("/api/teams").json() == clubs                       # the club created for the home side is gone again
    monkeypatch.setattr(teams_mod.TeamLibrary, "create", real)
    assert op.post("/api/eisplan/adopt", json=adopt_body(e)).status_code == 200


def test_adopt_starts_eiskunstlauf_for_a_skating_school_slot(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = next(x for x in op.get("/api/eisplan", params={"date": "2026-11-25"}).json()["entries"] if x["mode_kind"] == "figure")
    assert e["title"].startswith("Eislaufschule") and e["highlight"] is True
    s = op.post("/api/eisplan/adopt", json=adopt_body(e, "2026-11-25")).json()
    assert s["disco"] == {"active": True, "kind": "figure"}


def test_adopt_starts_training_for_a_training_slot(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = next(x for x in op.get("/api/eisplan", params={"date": "2026-11-24"}).json()["entries"] if x["title"].startswith("U13 Training"))
    assert e["mode_kind"] == "training" and e["highlight"] is True
    s = op.post("/api/eisplan/adopt", json=adopt_body(e, "2026-11-24")).json()
    assert s["disco"] == {"active": True, "kind": "training"}


def _free_in_thread(lock) -> bool:
    got = []
    t = threading.Thread(target=lambda: got.append(lock.acquire(timeout=0.5)) or (got[0] and lock.release()))
    t.start()
    t.join()
    return got[0]


@pytest.mark.parametrize("which", ["game", "figure"])
def test_adopt_restores_the_modes_volume_after_the_locks_are_released(rig, which):
    """A game mode set by "Übernehmen" restores the mode's volume like the setup sheet (it used to be left out), and the
    restore talks to the sound process only after board and library locks are released (it may wait up to 2 s)."""
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    if which == "game":
        e, date, key = game_entry(op), "2026-11-28", "DEB_U11_A"
    else:
        e = next(x for x in op.get("/api/eisplan", params={"date": "2026-11-25"}).json()["entries"] if x["mode_kind"] == "figure")
        date, key = "2026-11-25", "figure"
    mem = app.state.mode_memory
    mem.remember(volume=0.35, key=key)
    seen = []
    real = mem.sound.request

    def spy(op_name, *a, **k):
        if op_name == "volume":
            seen.append(_free_in_thread(mem.engine.board.lock))
        return real(op_name, *a, **k)
    mem.sound.request = spy
    r = op.post("/api/eisplan/adopt", json=adopt_body(e, date))
    assert r.status_code == 200, r.text
    assert seen == [True]                                             # restored once, outside the locks
    assert mem.sound.snapshot()["volume"]["master"] == 0.35


def test_adopt_starts_free_skating_and_disco_the_existing_way(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    free = next(x for x in op.get("/api/eisplan", params={"date": "2026-11-29"}).json()["entries"] if x["mode_kind"] == "free")
    s = op.post("/api/eisplan/adopt", json=adopt_body(free, "2026-11-29")).json()
    assert s["disco"]["active"] is True and s["disco"]["kind"] == "free"
    game = game_entry(op)
    r = op.post("/api/eisplan/adopt", json=adopt_body(game))
    assert (r.status_code, code(r)) == (409, "disco_on")             # leave the mode first, never silently


def test_adopt_needs_an_operator(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    anon = TestClient(app, client=("192.168.9.9", 5000))
    assert anon.post("/api/eisplan/adopt", json=adopt_body(e)).status_code in (401, 403)


def test_library_aliases_reach_the_eisplan_matching(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    day = ("20261128T090000", "20261128T110000")
    load(client, app, admin, ics((*day, "Spieltermin: U11 ESVT - Fantasia Spielbeginn: 10:30")))
    assert game_entry(op)["away"] != "EHC Eigenbau"
    club = op.post("/api/teams", json={"name": "EHC Eigenbau"}).json()
    r = op.patch(f"/api/teams/{club['id']}", json={"aliases": ["Fantasia"]})
    assert r.status_code == 200, r.text
    assert game_entry(op)["away"] == "EHC Eigenbau"                  # no restart, the next day query sees the alias


def test_library_aliases_win_over_the_built_in_table(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin, ics(("20261128T090000", "20261128T110000", "Spieltermin: U11 ESVT - Buchloe Spielbeginn: 10:30")))
    assert game_entry(op)["away"] == "EV Buchloe"
    club = op.post("/api/teams", json={"name": "Buchloe Allstars"}).json()
    assert op.patch(f"/api/teams/{club['id']}", json={"aliases": ["Buchloe"]}).status_code == 200
    assert game_entry(op)["away"] == "Buchloe Allstars"


def test_a_broken_library_never_breaks_the_day(rig, monkeypatch):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    monkeypatch.setattr(app.state.eisplan.aliases, "extra", lambda: 1 / 0)
    assert game_entry(op)["away"] == "EV Buchloe"


def test_admin_flow_set_replace_remove_shows_only_state_and_host(rig):
    client, app, feed = rig
    viewer_admin, op = client(admin=True), client()
    assert op.get("/api/eisplan/status").json()["url"] is None
    r = viewer_admin.post("/api/eisplan/config", json={"url": URL})
    st = r.json()
    assert st["configured"] and st["url"] == "set" and st["host"] == "calendar.example.invalid"
    assert "SECRETTOKEN" not in r.text and "SECRETTOKEN" not in op.get("/api/eisplan/status").text
    other = "https://other.example.invalid/ical/x/private-OTHERTOKEN/basic.ics"
    r = viewer_admin.post("/api/eisplan/config", json={"url": other})
    assert r.json()["host"] == "other.example.invalid" and "OTHERTOKEN" not in r.text
    assert viewer_admin.post("/api/eisplan/config", json={"url": ""}).json()["configured"] is False
    assert op.post("/api/eisplan/config", json={"url": URL}).status_code == 401      # no PIN session, no change


def test_adopt_rollback_puts_back_the_recency_of_the_clubs_it_touched(rig, monkeypatch):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    for n in ("EV Buchloe", "Alt Heim", "Anderer EC"):                  # Buchloe is the oldest club
        assert op.post("/api/team/guest", json={"name": n}).status_code == 200
    before = op.get("/api/teams").json()
    from stadionuhr import teams as teams_mod
    real = teams_mod.TeamLibrary.create

    def boom(self, name, **kw):
        raise ValueError("boom")
    monkeypatch.setattr(teams_mod.TeamLibrary, "create", boom)
    r = op.post("/api/eisplan/adopt", json=adopt_body(e))                  # loads Buchloe (touch), then the home club fails
    assert (r.status_code, code(r)) == (409, "apply_failed")
    monkeypatch.setattr(teams_mod.TeamLibrary, "create", real)
    assert op.get("/api/teams").json() == before                          # same entries, same used_at, same order


@pytest.fixture
def small_library(monkeypatch):
    from stadionuhr import teams as teams_mod
    monkeypatch.setitem(teams_mod.TeamLibrary.__init__.__kwdefaults__, "max_entries", 3)      # before the rig makes the app


def test_adopt_at_the_library_limit_refuses_before_any_change(small_library, rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    for n in ("Club A", "Club B", "Club C"):
        op.post("/api/team/guest", json={"name": n})
    op.post("/api/team/guest", json={"name": "Club C"})
    before, clubs = op.get("/api/state").json(), op.get("/api/teams").json()
    assert len(clubs) == 3
    r = op.post("/api/eisplan/adopt", json=adopt_body(e))
    assert (r.status_code, code(r)) == (409, "library_full")
    s = op.get("/api/state").json()
    assert (s["preset"], s["home"]["name"], s["guest"]["name"]) == (before["preset"], before["home"]["name"], before["guest"]["name"])
    assert op.get("/api/teams").json() == clubs                              # nothing pruned


def test_adopt_switching_the_disco_kind_stops_the_music_in_the_panel():
    src = (PANEL / "eisplan.js").read_text("utf-8")
    body = src[src.index("async function adopt("):src.index("function entryRow")]
    assert "/api/sound/stop" in body and "layer: 'music'" in body and "was !== entry.mode_kind" in body


def test_adopt_rollback_leaves_no_journal_entry_and_success_writes_them(rig, monkeypatch):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    journal = app.state.journal
    head = dict(journal.head())
    from stadionuhr import teams as teams_mod
    real, calls = teams_mod.TeamLibrary.create, []

    def flaky(self, name, **kw):
        calls.append(name)
        if len(calls) == 2:                                           # the mode change already went through
            raise ValueError("boom")
        return real(self, name, **kw)
    monkeypatch.setattr(teams_mod.TeamLibrary, "create", flaky)
    r = op.post("/api/eisplan/adopt", json=adopt_body(e))
    assert (r.status_code, code(r)) == (409, "apply_failed")
    assert journal.entries() == [] and journal.head()["seq"] == head["seq"] and journal.head()["pending"] == 0
    path = journal.path()
    assert not path.exists() or path.read_bytes() == b""             # nothing of the rolled-back adopt on the card
    monkeypatch.setattr(teams_mod.TeamLibrary, "create", real)
    assert op.post("/api/eisplan/adopt", json=adopt_body(e)).status_code == 200
    assert [x["type"] for x in journal.since()] == ["preset.change"] and journal.since()[0]["seq"] == 1


@pytest.mark.parametrize("which", ["game", "free"])
def test_adopt_is_refused_while_a_test_or_practice_game_runs(rig, which):
    """Every adopt kind (a game mode with teams, Freier Lauf, Eisdisco) is refused with 409 test_running while the journal
    says a test runs, and nothing changes; after "Testspiel beenden" the same adopt goes through."""
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    date = "2026-11-28" if which == "game" else "2026-11-29"
    e = next(x for x in op.get("/api/eisplan", params={"date": date}).json()["entries"]
             if (x["type"] == "game" if which == "game" else x["mode_kind"] == "free"))
    s = op.post("/api/practice/start").json()
    assert s["journal"]["test"] == "practice" and s["pregame"]["active"] and s["pristine"]
    r = op.post("/api/eisplan/adopt", json=adopt_body(e, date))
    assert (r.status_code, code(r)) == (409, "test_running")
    after = op.get("/api/state").json()
    assert after["journal"] == s["journal"] and after["preset"] == s["preset"] and not after["disco"]["active"]
    assert (after["home"]["name"], after["guest"]["name"]) == (s["home"]["name"], s["guest"]["name"])
    assert op.get("/api/teams").json() == []
    assert op.post("/api/ho/test/end").status_code == 200
    assert op.post("/api/eisplan/adopt", json=adopt_body(e, date)).status_code == 200


def test_the_card_ends_a_test_through_the_end_path_and_then_adopts_again():
    src = (PANEL / "eisplan.js").read_text("utf-8")
    assert "confirmEndTest" in src and "'test_running'" in src and "'/api/ho/test/end'" in src
    i_end = src.index("'/api/ho/test/end'")
    assert src.index("'test_running'") < i_end
    assert src.count("'/api/eisplan/adopt'") == 1 and "adoptCall()" in src[i_end:]   # the same call again after the end


# ---- aliases of a confirmed match --------------------------------
def club_aliases(op):
    return {c["name"]: c["aliases"] for c in op.get("/api/teams").json()}


def test_adopt_adds_the_spellings_of_the_title_as_aliases_of_the_clubs(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    assert op.post("/api/eisplan/adopt", json=adopt_body(e)).status_code == 200
    al = club_aliases(op)
    assert al["ESV Türkheim"] == ["ESVT"] and al["EV Buchloe"] == ["Buchloe"]
    # the same entry again changes nothing (no repeat), a refused adopt writes no alias
    op.post("/api/team/guest", json={"name": "Anderer EC"})
    assert op.post("/api/eisplan/adopt", json=adopt_body(e)).status_code == 200
    assert club_aliases(op)["EV Buchloe"] == ["Buchloe"] and club_aliases(op)["ESV Türkheim"] == ["ESVT"]


def test_adopt_never_moves_an_alias_another_club_owns_and_keeps_manual_aliases(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    other = op.post("/api/teams", json={"name": "Buchloer Elche"}).json()
    op.patch(f"/api/teams/{other['id']}", json={"aliases": ["Buchloe"]}).raise_for_status()
    home = op.post("/api/teams", json={"name": "ESV Türkheim"}).json()
    op.patch(f"/api/teams/{home['id']}", json={"aliases": ["Hand", "TUR1"]}).raise_for_status()
    r = op.post("/api/eisplan/adopt", json=adopt_body(e))
    assert r.status_code == 200, r.text                              # a taken alias never fails the adopt
    al = club_aliases(op)
    assert al["Buchloer Elche"] == ["Buchloe"] and al["ESV Türkheim"] == ["Hand", "TUR1", "ESVT"]


def test_a_refused_adopt_writes_no_alias(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    op.post("/api/team/home", json={"name": "ESV Türkheim"})
    assert op.post("/api/pregame/begin").status_code == 200
    assert op.post("/api/eisplan/adopt", json=adopt_body(e)).status_code == 409
    assert all(a == [] for a in club_aliases(op).values())


def test_a_long_unknown_team_is_cut_at_the_name_limit_and_adopts(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    long = "Fantasiesportverein Hinterwaldhausen Eishockey Abteilun"
    assert len(long) == 55
    load(client, app, admin, ics(("20261128T090000", "20261128T110000", f"Spieltermin: U11 ESVT - {long} Spielbeginn: 10:30")))
    e = game_entry(op)
    assert len(e["away"]) == 48
    r = op.post("/api/eisplan/adopt", json=adopt_body(e))
    assert r.status_code == 200, r.text
    assert r.json()["guest"]["name"] == e["away"]
    assert club_aliases(op)[e["away"]] == []                          # the 55 character spelling is skipped, not cut


def test_a_failed_adopt_leaves_no_alias(rig, monkeypatch):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    load(client, app, admin)
    e = game_entry(op)
    for name in ("ESV Türkheim", "EV Buchloe"):
        op.post("/api/teams", json={"name": name}).raise_for_status()
    monkeypatch.setattr(Engine, "refresh_board", lambda self: (_ for _ in ()).throw(RuntimeError("boom")))
    assert code(op.post("/api/eisplan/adopt", json=adopt_body(e))) == "apply_failed"
    assert all(a == [] for a in club_aliases(op).values())


def test_a_name_cut_at_the_limit_ends_without_a_blank_and_a_repeat_adopt_is_same(rig):
    client, app, _ = rig
    admin, op = client(admin=True), client()
    long = "Fantasiesportverein Hinterwaldhausen Eishockeyy Abteilung"       # a blank right at the cut
    assert long[47] == " "
    load(client, app, admin, ics(("20261128T090000", "20261128T110000", f"Spieltermin: U11 ESVT - {long} Spielbeginn: 10:30")))
    e = game_entry(op)
    assert e["away"] == e["away"].strip() and len(e["away"]) < 48
    assert op.post("/api/eisplan/adopt", json=adopt_body(e)).status_code == 200
    assert code(op.post("/api/eisplan/adopt", json=adopt_body(e))) == "same"


def test_no_eplan_text_says_uebernehmen():
    import json
    for lang in ("de", "en"):
        texts = json.loads((PANEL.parent / "i18n" / f"{lang}.json").read_text("utf-8"))
        bad = [k for k, v in texts.items() if k.startswith("eplan.") and ("bernehm" in v or "dopt" in v)]
        assert bad == [], (lang, bad)
