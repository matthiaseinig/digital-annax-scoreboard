"""Update policy and resume after an update (docs/UPDATING.md#what-an-update-does).

Owner rules: nothing installs automatically (the timer only checks; an admin starts the install from Mehr, Admin,
System, Update), and after an install the device comes back where it was. The running server writes a resume marker
(data/resume.json) when the admin asks for the install and again right before the update restarts it; the next start
restores it only when it is younger than 15 minutes, written in the same boot and the update really restarted the
service. No test reaches git, systemctl or the network: the updater runs through a strict fake runner, the sound is
a recording fake, the light service never has a Daslight PC.
"""

import ast
import json
import math
import os
import re
import threading
import time
from pathlib import Path

import pytest
from guard_answer import OperatorClient as TestClient

from stadionuhr import __version__, api_system, cli, resume
from stadionuhr import updater as up
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

ROOT = Path(__file__).resolve().parent.parent
OLD = "1" * 40
NEW = "2" * 40
UNIT_STATE = ["systemctl", "show", "--property=ActiveState", "--value", "stadionuhr-update.service"]
START_UNIT = ["systemctl", "start", "--no-block", "stadionuhr-update.service"]
BOOT = "boot-aaaa"
LIGHTS = "lights-settings.json"


class StrictRunner:
    """Queue of expected (args, result); any other call fails. ``on`` runs a hook when a given call is made."""

    def __init__(self):
        self.queue, self.calls, self.hooks = [], [], {}

    def expect(self, args, rc=0, out="", err=""):
        self.queue.append((list(args), rc, out, err))
        return self

    def __call__(self, args, timeout):
        self.calls.append(list(args))
        assert timeout and timeout > 0
        assert self.queue, f"unexpected call {args}"
        want, rc, out, err = self.queue.pop(0)
        assert list(args) == want, f"\n got  {args}\n want {want}"
        hook = self.hooks.get(tuple(args))
        if hook:
            hook()
        return up.Result(rc, out, err)

    def done(self):
        assert not self.queue, f"expected calls not made: {self.queue}"


class FakeSound:
    """Recording stand-in for the sound process: a player snapshot and every request. Never plays anything."""

    def __init__(self, player=None):
        self.player = player or {"source": None, "playlist_id": None, "playing": False, "paused": False}
        self.requests = []
        self.library_root = None

    def start(self):
        pass

    def close(self):
        pass

    def attach(self, engine):
        pass

    def snapshot(self):
        return {"available": True, "locked": False, "error": None, "player": dict(self.player)}

    def request(self, op, args=None, blob=b"", fds=(), timeout=None):
        self.requests.append((op, args))
        raise AssertionError(f"no sound request expected, got {op}")


def git(repo, *a):
    return ["git", "-C", str(repo), *a]


@pytest.fixture
def boot(monkeypatch):
    ids = {"now": BOOT}
    monkeypatch.setattr(resume, "boot_id", lambda: ids["now"])
    return ids


@pytest.fixture
def rig(tmp_path, monkeypatch, boot):
    """make(sound=..., data=...) -> (engine, app, client, runner, updater). One updater per test, strict runner."""
    run = StrictRunner()
    updater = up.Updater(repo=tmp_path / "repo", state_dir=tmp_path / "data" / "update", run=run,
                         clock=time.time, version="0.3.0")
    monkeypatch.setattr(api_system, "Updater", lambda: updater)
    data = tmp_path / "data"

    def make(sound=None, tx=False, auto_send=False):
        transport = MockTransport()
        transport.tx_enabled = tx
        engine = Engine(transport, Scoreboard(), auto_send=auto_send)
        engine.board.begin_game()   # a fresh game is in pregame, which refuses goals, penalties and timeouts
        app = create_app(engine, tmp_path / "cap", data_dir=data, sound=sound or FakeSound(),
                         trusted_hosts={"testclient"})
        return engine, app, TestClient(app)
    return make, run, updater, data


def unlock(c):
    c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()


def seed_check(updater, sha=NEW, ref="v0.4.0"):
    updater.state_dir.mkdir(parents=True, exist_ok=True)
    (updater.state_dir / "check.json").write_text(json.dumps(
        {"checked_at": 5.0, "latest": {"ref": ref, "kind": "tag", "sha": sha, "commit": sha[:7]}, "error": None}))


def write_status(updater, state="running", to=NEW, started=None, reason="starting"):
    updater.state_dir.mkdir(parents=True, exist_ok=True)
    started = time.time() - 30 if started is None else started
    (updater.state_dir / "status.json").write_text(json.dumps(
        {"state": state, "reason": reason, "from": OLD[:7], "to": to[:7], "started_at": int(started),
         "finished_at": None if state == "running" else int(time.time())}))


def expect_install(run, updater):
    run.expect(UNIT_STATE, out="inactive\n")
    run.expect(git(updater.repo, "merge-base", "--is-ancestor", NEW, "HEAD"), rc=1)
    run.expect(git(updater.repo, "rev-parse", "HEAD"), out=OLD + "\n")
    run.expect(START_UNIT)


def set_up_game(c, engine):
    """A game in progress (clock stopped): preset, goals, a penalty, period 2, Freier Lauf is not on."""
    c.post("/api/score", json={"team": "home", "delta": 2}).raise_for_status()
    c.post("/api/score", json={"team": "guest", "delta": 1}).raise_for_status()
    c.post("/api/penalty/add", json={"team": "guest", "number": 17, "minutes": 2}).raise_for_status()
    c.post("/api/clock", json={"display": "12:34"}).raise_for_status()


def marker_doc(engine, *, saved_at=None, boot_id=BOOT, tx=True, auto_send=True, disco=False, kind=None,
               lights_auto=True, music=None, sha=NEW, ref="v0.4.0"):
    now = time.time()
    return {"kind": "update", "version": 1,
            "update": {"ref": ref, "sha": sha, "from_version": "0.3.0", "armed_at": now - 120},
            "saved_at": now - 60 if saved_at is None else saved_at, "boot_id": boot_id,
            "game": engine.board.export_state(), "phase": engine.board.phase,
            "mode": {"disco": disco, "kind": kind},
            "tx": {"enabled": tx, "auto_send": auto_send},
            "lights": {"auto": lights_auto},
            "music": music if music is not None else {"source": "playlist", "playlist_id": "warmup"}}


def game_engine(home=3, guest=1, period=2):
    """An engine whose board holds a game in progress, to build a marker from."""
    e = Engine(MockTransport(), Scoreboard())
    b = e.board
    b.home.score, b.guest.score, b.period = home, guest, period
    b.touch()
    return e


# =============================================================================== nothing installs automatically
def unit(name):
    return (ROOT / "deploy" / "system" / name).read_text()


def directives(text, key):
    return [ln.split("=", 1)[1].strip() for ln in text.splitlines() if ln.startswith(key + "=")]


def test_the_timer_only_runs_the_check_unit_and_the_check_unit_only_checks():
    timer = unit("stadionuhr-update-check.timer")
    # a timer without Unit= starts the service of its own name: stadionuhr-update-check.service
    assert directives(timer, "Unit") in ([], ["stadionuhr-update-check.service"])
    [execs] = [directives(unit("stadionuhr-update-check.service"), "ExecStart")]
    assert len(execs) == 1 and re.fullmatch(r"\S+/stadionuhr update --check", execs[0]), execs
    assert not directives(unit("stadionuhr-update-check.service"), "ExecStartPost")


def test_the_install_unit_is_never_enabled_or_started_by_the_system():
    svc = unit("stadionuhr-update.service")
    assert "[Install]" not in svc                               # nothing pulls it in at boot or from a target
    for other in ("stadionuhr.service", "stadionuhr-update-check.service"):
        text = (ROOT / "deploy" / other).read_text() if other == "stadionuhr.service" else unit(other)
        for key in ("Wants", "Requires", "BindsTo", "OnSuccess", "OnFailure", "Upholds", "PartOf"):
            assert not any("stadionuhr-update.service" in v for v in directives(text, key)), (other, key)
    script = (ROOT / "deploy" / "install-units.sh").read_text()
    for line in script.splitlines():
        if re.search(r"\bsystemctl\b.*\b(enable|start|restart|reload-or-restart)\b", line):
            assert "stadionuhr-update.service" not in line, line
    # the service's boot hook only recovers (roll back an interrupted install), it never installs
    pre = directives((ROOT / "deploy" / "stadionuhr.service").read_text(), "ExecStartPre")
    assert pre and all("--recover-boot" in p for p in pre if "update.sh" in p)


def test_cli_check_never_installs_even_when_an_update_is_available(monkeypatch, capsys):
    class FakeUpdater:
        def check(self):
            return {"available": True, "error": None, "current": {"version": "0.3.0", "commit": OLD[:7]},
                    "latest": {"ref": "v0.4.0", "sha": NEW, "commit": NEW[:7]}}

        def start_install(self, **kw):
            raise AssertionError("update --check must never install")

    monkeypatch.setattr(up, "Updater", FakeUpdater)
    monkeypatch.setattr(up, "clock_running_via_http", lambda *a, **k: pytest.fail("no clock question on --check"))
    with pytest.raises(SystemExit) as e:
        cli.main(["update", "--check"])
    assert e.value.code == 10
    assert "Installieren mit" in capsys.readouterr().out


def calls_of(path: Path, name: str) -> list[ast.Call]:
    tree = ast.parse(path.read_text())
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call)
            and ((isinstance(n.func, ast.Attribute) and n.func.attr == name)
                 or (isinstance(n.func, ast.Name) and n.func.id == name))]


def test_only_the_admin_route_and_the_explicit_cli_command_start_an_install():
    """start_install (writes the target and starts the root unit) has exactly two callers: the admin-only route
    POST /api/system/update/install and "stadionuhr update" without --check (a person at the terminal)."""
    callers = {p.relative_to(ROOT).as_posix(): len(calls_of(p, "start_install"))
               for p in (ROOT / "stadionuhr").rglob("*.py") if calls_of(p, "start_install")}
    assert callers == {"stadionuhr/api_system.py": 1, "stadionuhr/cli.py": 1}, callers
    src = (ROOT / "stadionuhr" / "api_system.py").read_text()
    route = src[src.index('@router.post("/update/install"'):]
    assert route.splitlines()[0].count("dependencies=admin") == 1
    cli_src = (ROOT / "stadionuhr" / "cli.py").read_text()
    body = cli_src[cli_src.index("def cmd_update"):]
    assert body.index("if a.check:") < body.index("sys.exit(10)") < body.index("start_install(")
    # the unit name is started from nowhere else in the package
    starts = [p for p in (ROOT / "stadionuhr").rglob("*.py") if '"start", "--no-block", UNIT' in p.read_text()]
    assert [p.name for p in starts] == ["updater.py"]
    # the panel calls the install endpoint only from the install button's click handler, after a confirmation
    js = {p.name: p.read_text() for p in (ROOT / "stadionuhr" / "web").rglob("*.js")}
    users = [n for n, s in js.items() if "/api/system/update/install" in s]
    assert users == ["admin.js"], users
    admin_js = js["admin.js"]
    click = admin_js.index("installBtn.addEventListener('click'")
    call = admin_js.index("/api/system/update/install")
    assert click < admin_js.index("confirmDialog(", click) < call
    assert admin_js.count("/api/system/update/install") == 1


def test_server_start_with_an_available_update_installs_nothing(rig):
    make, run, updater, data = rig
    seed_check(updater)
    _engine, _app, c = make()
    with c:
        assert c.get("/api/state").status_code == 200
        time.sleep(0.2)
    assert run.calls == []                      # not even a systemctl show: nothing is started
    assert not updater.target_file.exists() and not (data / resume.MARKER).exists()


# =============================================================================== marker on the install request
def test_install_request_writes_the_marker_with_every_field_before_the_unit_starts(rig, tmp_path):
    make, run, updater, data = rig
    seed_check(updater)
    sound = FakeSound({"source": "playlist", "playlist_id": "warmup", "playing": True, "paused": False})
    engine, _app, c = make(sound=sound)
    unlock(c)
    set_up_game(c, engine)
    c.post("/api/disco", json={"active": True, "kind": "free"}).raise_for_status()
    c.post("/api/config", json={"tx_enabled": True}).raise_for_status()
    c.put("/api/light/config", json={"auto": True}).raise_for_status()
    expect_install(run, updater)
    seen = {}
    run.hooks[tuple(START_UNIT)] = lambda: seen.update(m=json.loads((data / resume.MARKER).read_text()))
    before = time.time()
    r = c.post("/api/system/update/install")
    run.done()
    assert r.status_code == 202, r.text
    m = seen["m"]                                    # on disk when the unit was started
    assert m == json.loads((data / resume.MARKER).read_text())
    assert m["kind"] == "update" and m["version"] == 1 and m["boot_id"] == BOOT
    assert before - 1 <= m["saved_at"] <= time.time() + 1
    assert m["update"]["ref"] == "v0.4.0" and m["update"]["sha"] == NEW and m["update"]["from_version"] == __version__
    assert m["game"] == engine.board.export_state() and m["phase"] == engine.board.phase
    assert m["mode"] == {"disco": True, "kind": "free"} and m["practice"] is False
    assert m["tx"] == {"enabled": True, "auto_send": True}
    assert m["lights"] == {"auto": True}
    assert m["music"] == {"source": "playlist", "playlist_id": "warmup"}
    assert not [p for p in data.iterdir() if p.name.startswith(resume.MARKER + ".")]   # atomic: no temp file left


def test_failed_unit_start_removes_the_marker(rig):
    make, run, updater, data = rig
    seed_check(updater)
    _engine, _app, c = make()
    unlock(c)
    run.expect(UNIT_STATE, out="inactive\n")
    run.expect(git(updater.repo, "merge-base", "--is-ancestor", NEW, "HEAD"), rc=1)
    run.expect(git(updater.repo, "rev-parse", "HEAD"), out=OLD + "\n")
    run.expect(START_UNIT, rc=1, err="Access denied")
    assert c.post("/api/system/update/install").status_code == 503
    assert not (data / resume.MARKER).exists()


def test_update_refused_while_the_clock_runs_writes_no_marker(rig):
    make, run, updater, data = rig
    seed_check(updater)
    _engine, _app, c = make()
    unlock(c)
    c.post("/api/clock/start").raise_for_status()
    r = c.post("/api/system/update/install")
    c.post("/api/clock/stop")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "clock_running"
    assert run.calls == [] and not updater.target_file.exists() and not (data / resume.MARKER).exists()


# =============================================================================== marker right before the restart
def test_shutdown_during_the_update_refreshes_the_marker_with_the_latest_state(rig):
    make, run, updater, data = rig
    seed_check(updater)
    _engine, _app, c = make()
    with c:
        unlock(c)
        expect_install(run, updater)
        assert c.post("/api/system/update/install").status_code == 202
        armed = json.loads((data / resume.MARKER).read_text())
        write_status(updater, "running")            # update.sh runs and is about to restart the service
        c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()   # after the request
        time.sleep(0.01)
    m = json.loads((data / resume.MARKER).read_text())
    assert m["game"]["home"]["score"] == 1 and armed["game"]["home"]["score"] == 0
    assert m["saved_at"] >= armed["saved_at"] and m["update"]["sha"] == NEW


def test_shutdown_during_an_update_started_from_the_terminal_writes_the_marker(rig):
    """"stadionuhr update" at the terminal: the server never saw the request, the restart still resumes."""
    make, _run, updater, data = rig
    _engine, _app, c = make()
    with c:
        c.post("/api/score", json={"team": "guest", "delta": 4}).raise_for_status()
        updater.state_dir.mkdir(parents=True, exist_ok=True)
        updater.target_file.write_text(f"{NEW} v0.4.0\n")
        write_status(updater, "running")
    m = json.loads((data / resume.MARKER).read_text())
    assert m["update"]["sha"] == NEW and m["update"]["ref"] == "v0.4.0" and m["game"]["guest"]["score"] == 4


@pytest.mark.parametrize("status", [None, "ok", "failed", "postponed", "rolled_back"])
def test_a_normal_shutdown_writes_no_marker(rig, status):
    make, _run, updater, data = rig
    _engine, _app, c = make()
    if status:
        write_status(updater, status)
        updater.target_file.write_text(f"{NEW} v0.4.0\n")
    with c:
        c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
    assert not (data / resume.MARKER).exists()


def test_a_running_status_from_long_ago_writes_no_marker(rig):
    make, _run, updater, data = rig
    _engine, _app, c = make()
    write_status(updater, "running", started=time.time() - 2 * 3600)
    updater.target_file.write_text(f"{NEW} v0.4.0\n")
    with c:
        pass
    assert not (data / resume.MARKER).exists()


# =============================================================================== restore on the next start
def start_with_marker(rig, doc, *, status="running", head=NEW, sound=None, lights=False, tx=False, config=None):
    """``config``: a config.json written before the start (an old ``tx_on_start`` in it is ignored)."""
    make, run, updater, data = rig
    data.mkdir(parents=True, exist_ok=True)
    if config:
        (data / "config.json").write_text(json.dumps(config))
    (data / resume.MARKER).write_text(json.dumps(doc))
    if status:
        write_status(updater, status)
    if lights is not None:
        (data / LIGHTS).write_text(json.dumps({"auto": lights}))
    if head is not None:
        run.expect(git(updater.repo, "rev-parse", "HEAD"), out=head + "\n")
    engine, app, c = make(sound=sound, tx=tx)
    return engine, app, c, run, updater, data


def test_restore_after_an_update_keeps_eiskunstlauf(rig):
    src = game_engine(home=0, guest=0, period=1)
    doc = marker_doc(src, disco=True, kind="figure", tx=True, auto_send=True, lights_auto=False)
    sound = FakeSound()
    _engine, _app, c, run, updater, _data = start_with_marker(rig, doc, sound=sound)
    with c:
        s = c.get("/api/state").json()
        write_status(updater, "ok")
    run.done()
    assert s["disco"] == {"active": True, "kind": "figure"}
    assert sound.requests == []                                   # the update restore never sets a volume or plays


def test_restore_after_an_update_keeps_training(rig):
    src = game_engine(home=0, guest=0, period=1)
    doc = marker_doc(src, disco=True, kind="training", tx=True, auto_send=True, lights_auto=False)
    sound = FakeSound()
    _engine, _app, c, run, updater, _data = start_with_marker(rig, doc, sound=sound)
    with c:
        s = c.get("/api/state").json()
        write_status(updater, "ok")
    run.done()
    assert s["disco"] == {"active": True, "kind": "training"}


def test_restore_within_15_minutes_brings_everything_back_and_deletes_the_marker(rig):
    src = game_engine(home=3, guest=1, period=2)
    doc = marker_doc(src, disco=True, kind="free", tx=True, auto_send=True, lights_auto=True)
    sound = FakeSound()
    engine, _app, c, run, updater, data = start_with_marker(rig, doc, sound=sound)
    with c:
        s = c.get("/api/state").json()
        assert not (data / resume.MARKER).exists()                # consumed at the start
        write_status(updater, "ok")                               # update.sh: health check passed
    run.done()
    assert s["home"]["score"] == 3 and s["guest"]["score"] == 1 and s["period"] == 2
    assert s["link"]["tx_enabled"] is True and s["link"]["auto_send"] is True
    assert all(line.tx_enabled for line in engine.lines.values())
    assert s["disco"] == {"active": True, "kind": "free"}
    assert json.loads((data / LIGHTS).read_text())["auto"] is True
    assert sound.requests == []                                   # music: selection only, never played
    assert s["resume"]["kind"] == "installed" and s["resume"]["version"] == "v0.4.0"
    assert s["resume"]["music"] == {"source": "playlist", "playlist_id": "warmup"}
    assert not (data / resume.MARKER).exists()                    # a normal shutdown later writes nothing
    assert json.loads((data / "game.json").read_text())["home"]["score"] == 3   # Fortsetzen shows the same game


@pytest.mark.parametrize("real_waits", [False, True])
def test_397_ac2_the_restart_of_an_update_brings_a_practice_back_as_a_practice(rig, real_waits):
    """A finished practice does not block an update. It is never in game.json (#229), only the marker holds it: it comes back
    on its practice journal and is still not saved; a real game that waits stays. The next plain restart ends it."""
    make, run, updater, data = rig
    if real_waits:
        engine, _app, c = make()
        with c:
            set_up_game(c, engine)
    stored = (data / "game.json").read_bytes() if real_waits else None
    seed_check(updater)
    engine, _app, c = make()
    with c:
        c.post("/api/reset").raise_for_status()
        epoch = c.post("/api/practice/start").json()["journal"]["epoch"]
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/score", json={"team": "home", "value": 7}).raise_for_status()
        c.post("/api/game/end").raise_for_status()
        unlock(c)
        expect_install(run, updater)
        assert c.post("/api/system/update/install").status_code == 202
        write_status(updater, "running", started=time.time())      # (not before the request)
    assert json.loads((data / resume.MARKER).read_text())["practice"] is True
    engine, _app, c = make()
    with c:
        s = c.get("/api/state").json()
        assert s["resume"] and s["home"]["score"] == 7 and s["phase"] == "final"
        assert s["journal"]["test"] == "practice" and s["journal"]["epoch"] == epoch
        assert engine.autosave(force=True) is False
        write_status(updater, "ok")
    run.done()
    _engine, _app, c = make()
    with c:
        assert c.get("/api/state").json()["journal"]["test"] is None
    assert ((data / "game.json").read_bytes() if (data / "game.json").exists() else None) == stored


@pytest.mark.parametrize("in_marker", [True, False])
def test_397_a_marker_from_before_a_practice_began_or_ended_is_ignored(rig, in_marker):
    """The server was killed after the marker: it never loads a practice on a real journal, nor a real game on the practice
    journal, where neither the save nor the journal would be right. A plain start, the practice is over."""
    make, _run, updater, data = rig
    _engine, _app, c = make()
    with c:
        c.post("/api/reset").raise_for_status()
        if not in_marker:
            c.post("/api/practice/start").raise_for_status()
    doc = {**marker_doc(game_engine()), "practice": in_marker}
    engine, _app, c, run, updater, data = start_with_marker(rig, doc, status="ok", head=None)
    with c:
        s = c.get("/api/state").json()
        write_status(updater, "ok")
        assert s["resume"] is None and s["home"]["score"] == 0 and s["journal"]["test"] is None
        assert not (data / "game.json").exists() and not (data / resume.MARKER).exists()
    run.done()


# ---- the first update from 1.9.7 (#229): its marker never says whether the board held a practice ------------------------
def played(home, guest, *, ended=True):
    """A game as the board exports it, finished (``ended``) or stopped in the last period."""
    e = game_engine(home=home, guest=guest, period=3)
    b = e.board
    b.begin_game()
    b.set_clock_display(600.0)
    if ended:
        b.end_period()
        assert b.phase == "final"
    return e


def from_197(rig, marker, stored=None, *, pointer="practice"):
    """The data folder 1.9.7 leaves for the update's restart: the marker without ``practice``, the stored game, and a journal
    that says practice, which 1.9.7 kept also after "Spiel fortsetzen". Returns (engine, client, data, stored bytes)."""
    data = rig[3]
    (data / "journal").mkdir(parents=True, exist_ok=True)
    (data / "journal" / "current.json").write_text(json.dumps({"epoch": 4, "test": pointer, "board_mute": False}))
    if stored is not None:
        (data / "game.json").write_text(json.dumps({**stored.board.export_state(), "home_name": "EV Nordstadt",
                                                    "saved_at": int(time.time()) - 60, "saved_synced": True}))
    raw = (data / "game.json").read_bytes() if stored is not None else None
    doc = marker_doc(marker)
    assert "practice" not in doc
    engine, _app, c, _run, _updater, _data = start_with_marker(rig, doc, status="ok", head=None)
    return engine, c, data, raw


def saved_score(data):
    d = json.loads((data / "game.json").read_text())
    return d["home"]["score"], d["guest"]["score"]


def test_229_after_197_a_real_game_begun_on_an_empty_board_under_the_label_is_saved(rig):
    """1.9.7 was updated with the label over an empty board and a real game waiting. The label is gone, the waiting game is
    still offered, and the game begun now is a real one."""
    empty = Engine(MockTransport(), Scoreboard())
    engine, c, data, raw = from_197(rig, empty, stored=played(2, 0, ended=False))
    with c:
        s = c.get("/api/state").json()
        assert s["resume"] and s["pregame"]["active"] and s["journal"]["test"] is None
        assert engine.autosave(force=True) is False and (data / "game.json").read_bytes() == raw
        assert c.get("/api/game/saved").json()["home"] == 2
        c.post("/api/pregame/begin").raise_for_status()
        c.post("/api/score", json={"team": "guest", "value": 9}).raise_for_status()
        engine.autosave(force=True)
        assert saved_score(data) == (0, 9)


def test_229_after_197_a_finished_real_game_under_the_label_goes_on_and_is_saved(rig):
    """1.9.7 resumed the real game on the practice's journal; it was over when the update came. "Undo period end" and play."""
    real = played(2, 3)
    engine, c, data, _raw = from_197(rig, real, stored=real)
    with c:
        s = c.get("/api/state").json()
        assert s["resume"] and s["phase"] == "final" and (s["home"]["score"], s["guest"]["score"]) == (2, 3)
        assert s["journal"]["test"] is None
        c.post("/api/period/undo-end").raise_for_status()
        c.post("/api/score", json={"team": "guest", "value": 4}).raise_for_status()
        engine.autosave(force=True)
        assert saved_score(data) == (2, 4)
        assert c.post("/api/ho/test/end").status_code == 409           # no test any more that could take it off the board


def test_229_after_197_a_game_that_is_not_the_stored_one_never_replaces_it(rig):
    """The marker's game may be a practice, the stored one a real game: nothing says which. The stored one stays byte for
    byte and is offered, the board is fresh and no practice."""
    engine, c, data, raw = from_197(rig, played(7, 0), stored=played(2, 1, ended=False))
    with c:
        s = c.get("/api/state").json()
        assert s["resume"] is None and s["pristine"] and s["journal"]["test"] is None
        engine.autosave(force=True)
        assert (data / "game.json").read_bytes() == raw and c.get("/api/game/saved").json()["home"] == 2
    assert (data / "game.json").read_bytes() == raw                     # also not at the shutdown


def test_229_after_197_a_finished_game_without_a_stored_one_comes_back_and_is_saved(rig):
    engine, c, data, _raw = from_197(rig, played(7, 0))
    with c:
        s = c.get("/api/state").json()
        assert s["resume"] and s["home"]["score"] == 7 and s["journal"]["test"] is None
        engine.autosave(force=True)
        assert saved_score(data) == (7, 0)


def test_229_after_197_a_card_that_takes_no_pointer_does_not_stop_the_saves(rig, monkeypatch):
    from test_practice_save_229 import pointer_fails
    real = played(2, 3)
    with monkeypatch.context() as m:
        pointer_fails(m)
        engine, c, data, _raw = from_197(rig, real, stored=real)
        c.__enter__()
    try:
        c.post("/api/period/undo-end").raise_for_status()
        c.post("/api/score", json={"team": "guest", "value": 4}).raise_for_status()
        engine.autosave(force=True)
        assert saved_score(data) == (2, 4)
    finally:
        c.__exit__(None, None, None)


def test_229_a_marker_without_the_field_on_a_real_journal_still_replaces_an_older_save(rig):
    """No practice anywhere: the update brings the marker's game back, whatever the last autosave held (as in 1.9.7)."""
    _engine, c, data, _raw = from_197(rig, played(5, 4), stored=played(5, 3, ended=False), pointer=None)
    with c:
        assert c.get("/api/state").json()["guest"]["score"] == 4 and saved_score(data) == (5, 4)


def test_tx_is_on_after_a_restore_even_when_the_marker_says_off(rig):
    """design decision: TX is always on, after an update too; the marker's tx block is never applied."""
    src = game_engine(home=2)
    engine, _app, c, _run, _updater, _data = start_with_marker(rig, marker_doc(src, tx=False, auto_send=False))
    with c:
        s = c.get("/api/state").json()
    assert s["resume"]["kind"] == "installed" and s["home"]["score"] == 2        # the game came back
    assert s["link"]["tx_enabled"] is True and s["link"]["auto_send"] is True
    assert all(line.tx_enabled for line in engine.lines.values()) and engine.auto_send is True


def test_a_stored_tx_on_start_false_changes_nothing_after_a_restore(rig):
    src = game_engine(home=2)
    engine, _app, c, _run, _updater, data = start_with_marker(
        rig, marker_doc(src, tx=True, auto_send=True), config={"tx_on_start": False})
    with c:
        s = c.get("/api/state").json()
    assert s["resume"]["kind"] == "installed" and s["home"]["score"] == 2
    assert s["link"]["tx_enabled"] is True and s["link"]["auto_send"] is True
    assert all(line.tx_enabled for line in engine.lines.values()) and engine.auto_send is True


def test_tx_on_sends_the_restored_game_to_the_board_again(rig):
    src = game_engine(home=5)
    engine, _app, c, _run, _updater, _data = start_with_marker(rig, marker_doc(src, tx=False, auto_send=False))
    with c:
        engine.step()
    assert engine.transport.sent, "nothing was sent to the board"


@pytest.mark.parametrize("marker_tx", [True, False])
def test_resume_itself_turns_tx_on_whatever_the_marker_says(marker_tx):
    """Unit level, independent of the server's normal start: the engine starts passive, TX is on after the resume."""
    transport = MockTransport()
    transport.tx_enabled = False
    engine = Engine(transport, Scoreboard(), auto_send=False)
    r = resume.Resume(None, engine)
    notice = r._apply(marker_doc(game_engine(home=4), tx=marker_tx, auto_send=marker_tx))
    assert notice is not None and engine.board.home.score == 4
    assert all(line.tx_enabled for line in engine.lines.values()) and engine.auto_send is True
    assert transport.tx_enabled is True


def test_a_failed_resume_leaves_tx_to_the_normal_start(rig):
    """The marker is ignored (stale): the normal start rules apply, TX is on."""
    src = game_engine()
    doc = marker_doc(src, saved_at=time.time() - 3600, tx=False)
    engine, _app, c, _run, _updater, _data = start_with_marker(rig, doc)
    with c:
        s = c.get("/api/state").json()
    assert s["resume"] is None and s["link"]["tx_enabled"] is True


def test_stale_marker_is_ignored_and_deleted(rig):
    src = game_engine()
    doc = marker_doc(src, saved_at=time.time() - resume.MAX_AGE_S - 30)
    _engine, _app, c, run, _updater, data = start_with_marker(rig, doc, head=None)
    with c:
        s = c.get("/api/state").json()
    assert s["home"]["score"] == 0 and s["link"]["tx_enabled"] is True and s["resume"] is None
    assert not (data / resume.MARKER).exists() and run.calls == []


def test_marker_from_before_a_reboot_is_ignored(rig, boot):
    """A power cut or a reboot within 15 minutes: another boot id, a normal start."""
    src = game_engine()
    doc = marker_doc(src, boot_id="boot-before-power-cut")
    _engine, _app, c, _run, _updater, data = start_with_marker(rig, doc, head=None)
    with c:
        s = c.get("/api/state").json()
    assert s["home"]["score"] == 0 and s["link"]["tx_enabled"] is True and s["resume"] is None
    assert not (data / resume.MARKER).exists()


@pytest.mark.parametrize("status", [None, "postponed", "failed"])
def test_marker_of_an_update_that_never_restarted_is_ignored(rig, status):
    """Postponed (the clock started), failed before the restart, or no status: a later crash or manual restart is
    not an update restart."""
    src = game_engine()
    _engine, _app, c, _run, _updater, data = start_with_marker(rig, marker_doc(src), status=status, head=None)
    with c:
        s = c.get("/api/state").json()
    assert s["home"]["score"] == 0 and s["link"]["tx_enabled"] is True and s["resume"] is None
    assert not (data / resume.MARKER).exists()


def test_marker_for_another_target_is_ignored(rig):
    src = game_engine()
    _engine, _app, c, _run, _updater, data = start_with_marker(rig, marker_doc(src, sha="3" * 40), head=None)
    with c:
        s = c.get("/api/state").json()
    assert s["home"]["score"] == 0 and s["resume"] is None and not (data / resume.MARKER).exists()


def test_normal_start_without_marker_does_not_resume(rig):
    make, run, _updater, data = rig
    src = Engine(MockTransport(), Scoreboard(), autosave_path=data / "game.json")
    src.board.home.score = 5
    src.board.touch()
    assert src.autosave(force=True)
    _engine, _app, c = make()
    with c:
        s = c.get("/api/state").json()
        saved = c.get("/api/game/saved").json()
    assert s["home"]["score"] == 0 and s["link"]["tx_enabled"] is True and s["resume"] is None
    assert saved["home"] == 5                                    # the manual "Fortsetzen" card is still offered
    assert run.calls == []


def test_rollback_also_resumes(rig):
    """The new version did not come up: update.sh restarts the old one while its status still says running. The old
    server finds the marker (the new one never consumed it) and resumes, with the rollback notice."""
    src = game_engine(home=2, guest=2)
    _engine, _app, c, run, _updater, _data = start_with_marker(rig, marker_doc(src, tx=True), head=OLD)
    with c:
        s = c.get("/api/state").json()
    run.done()
    assert s["home"]["score"] == 2 and s["link"]["tx_enabled"] is True
    assert s["resume"]["kind"] == "rolled_back" and s["resume"]["version"] == "v0.4.0"


@pytest.mark.parametrize("state", ["ok", "rolled_back"])
def test_final_status_decides_the_notice_without_asking_git(rig, state):
    src = game_engine()
    _engine, _app, c, run, _updater, _data = start_with_marker(rig, marker_doc(src), status=state, head=None)
    with c:
        s = c.get("/api/state").json()
    assert s["resume"]["kind"] == ("installed" if state == "ok" else "rolled_back") and run.calls == []


def test_new_version_that_resumed_hands_the_state_back_when_it_is_rolled_back(rig):
    """The new version restored (and deleted) the marker but failed its health check: update.sh restarts the old
    version. Right before that restart the new server writes the marker again, so the old one resumes too."""
    src = game_engine(home=4)
    _engine, _app, c, _run, updater, data = start_with_marker(rig, marker_doc(src, tx=True))
    with c:
        assert not (data / resume.MARKER).exists()
        c.post("/api/score", json={"team": "guest", "delta": 1}).raise_for_status()
        write_status(updater, "running")             # still the same update, rollback restart follows
    m = json.loads((data / resume.MARKER).read_text())
    assert m["update"]["sha"] == NEW and m["game"]["home"]["score"] == 4 and m["game"]["guest"]["score"] == 2
    assert m["tx"]["enabled"] is True


def test_notice_can_be_dismissed(rig):
    src = game_engine()
    _engine, _app, c, _run, _updater, _data = start_with_marker(rig, marker_doc(src))
    with c:
        assert c.get("/api/state").json()["resume"] is not None
        assert c.post("/api/system/resume/dismiss").status_code == 200
        assert c.get("/api/state").json()["resume"] is None


def test_unreadable_marker_is_deleted_and_the_start_is_normal(rig):
    make, _run, updater, data = rig
    data.mkdir(parents=True, exist_ok=True)
    (data / resume.MARKER).write_text("{not json")
    write_status(updater, "running")
    _engine, _app, c = make()
    with c:
        s = c.get("/api/state").json()
    assert s["resume"] is None and s["link"]["tx_enabled"] is True and not (data / resume.MARKER).exists()


# =============================================================================== review finding (marker validation)
def untouched(engine, s):
    """Nothing of the marker was applied: default game, no notice, TX as a normal start has it (always on)."""
    assert s["home"]["score"] == 0 and s["period"] == 1 and s["resume"] is None
    assert s["link"]["tx_enabled"] is True and all(line.tx_enabled for line in engine.lines.values())


@pytest.mark.parametrize("here,then", [(BOOT, None), (None, BOOT), (None, None)])
def test_marker_without_a_known_boot_id_is_ignored(rig, boot, here, then):
    """F1: a missing boot id on either side proves nothing, so the marker is not trusted (TX stays off)."""
    boot["now"] = here
    src = game_engine()
    doc = marker_doc(src, boot_id=then, tx=True)
    engine, _app, c, _run, _updater, data = start_with_marker(rig, doc, status="ok", head=None)
    with c:
        untouched(engine, c.get("/api/state").json())
    assert not (data / resume.MARKER).exists()


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), True, False, "123", None, [1]])
def test_marker_with_a_bad_saved_at_is_ignored(rig, bad):
    """F2: NaN, infinity, booleans and strings must not slip past the age check."""
    src = game_engine()
    doc = marker_doc(src, tx=True)
    doc["saved_at"] = bad
    engine, _app, c, _run, _updater, data = start_with_marker(rig, doc, status="ok", head=None)
    with c:
        untouched(engine, c.get("/api/state").json())
    assert not (data / resume.MARKER).exists()


def test_an_error_while_building_the_notice_applies_nothing(rig, monkeypatch):
    """F3: the notice is built before any state is applied; a failure there leaves game, mode and TX untouched."""
    def boom(self, d):
        raise RuntimeError("notice failed")
    monkeypatch.setattr(resume.Resume, "_kind", boom)
    src = game_engine(home=3, period=2)
    doc = marker_doc(src, tx=True, auto_send=True, disco=True, kind="free", lights_auto=True)
    engine, _app, c, _run, _updater, data = start_with_marker(rig, doc, status="ok", head=None)
    with c:
        s = c.get("/api/state").json()
    untouched(engine, s)
    assert s["disco"]["active"] is False and engine.auto_send is True
    assert json.loads((data / LIGHTS).read_text())["auto"] is False
    assert not (data / resume.MARKER).exists()


def test_a_status_from_before_the_install_request_does_not_count(rig):
    """F4: retry after a rollback. The old run's status (rolled_back, same target) is still on disk when the new
    request is armed; a restart before the new run writes its status must not resume."""
    make, run, updater, data = rig
    src = game_engine()
    doc = marker_doc(src, tx=True)
    doc["update"]["armed_at"] = time.time() - 60                        # the retry
    data.mkdir(parents=True, exist_ok=True)
    (data / resume.MARKER).write_text(json.dumps(doc))
    write_status(updater, "rolled_back", started=time.time() - 3600)    # the first attempt, an hour ago
    (data / LIGHTS).write_text(json.dumps({"auto": False}))
    engine, _app, c = make()
    with c:
        untouched(engine, c.get("/api/state").json())
    assert not (data / resume.MARKER).exists() and run.calls == []


def test_a_status_of_the_requested_run_counts_even_with_clock_skew_of_seconds(rig):
    make, run, updater, data = rig
    src = game_engine()
    doc = marker_doc(src, tx=True)
    doc["update"]["armed_at"] = time.time() - 60
    data.mkdir(parents=True, exist_ok=True)
    (data / resume.MARKER).write_text(json.dumps(doc))
    write_status(updater, "ok", started=time.time() - 60 - 4)           # int truncation and a few seconds of skew
    (data / LIGHTS).write_text(json.dumps({"auto": False}))
    _engine, _app, c = make()
    with c:
        s = c.get("/api/state").json()
    assert s["home"]["score"] == 3 and s["resume"]["kind"] == "installed"


def test_a_marker_without_armed_at_skips_the_run_check(rig):
    """A terminal install has no armed_at (the target file names it): the status alone decides, as before."""
    src = game_engine()
    doc = marker_doc(src)
    del doc["update"]["armed_at"]
    _engine, _app, c, _run, _updater, _data = start_with_marker(rig, doc)
    with c:
        assert c.get("/api/state").json()["resume"]["kind"] == "installed"


def test_the_armed_at_is_stored_in_the_marker(rig):
    make, run, updater, data = rig
    engine, _app, c = make()
    seed_check(updater)
    unlock(c)
    expect_install(run, updater)
    with c:
        unlock(c)
        before = time.time()
        c.post("/api/system/update/install").raise_for_status()
    m = json.loads((data / resume.MARKER).read_text())
    assert before - 1 <= m["update"]["armed_at"] <= time.time() + 1


def test_a_fifo_as_marker_does_not_block_the_start(rig, tmp_path):
    """F5: opening a FIFO for reading blocks until a writer shows up; the start must not wait."""
    make, _run, updater, data = rig
    data.mkdir(parents=True, exist_ok=True)
    fifo = data / resume.MARKER
    os.mkfifo(fifo)
    write_status(updater, "ok")
    engine = Engine(MockTransport(), Scoreboard())
    r = resume.Resume(data, engine)
    r.updater = updater
    out = []
    t = threading.Thread(target=lambda: out.append(r.on_start()), daemon=True)
    t.start()
    t.join(5)
    try:
        assert not t.is_alive(), "on_start blocked on the FIFO"
    finally:
        if t.is_alive():                                   # release the blocked reader so no thread is left behind
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
            t.join(5)
    assert out == [None] and not fifo.exists()


def test_a_symlink_as_marker_is_not_followed(rig, tmp_path):
    make, run, updater, data = rig
    src = game_engine()
    real = tmp_path / "elsewhere.json"
    real.write_text(json.dumps(marker_doc(src, tx=True)))
    data.mkdir(parents=True, exist_ok=True)
    (data / resume.MARKER).symlink_to(real)
    write_status(updater, "ok")
    (data / LIGHTS).write_text(json.dumps({"auto": False}))
    engine, _app, c = make()
    with c:
        untouched(engine, c.get("/api/state").json())
    assert not os.path.lexists(data / resume.MARKER)       # the link is removed
    assert real.exists()                                    # its target is not our business
    assert run.calls == []


def test_an_oversized_marker_is_ignored(rig):
    src = game_engine()
    doc = marker_doc(src, tx=True)
    doc["pad"] = "x" * (resume.MAX_MARKER_BYTES + 10)
    engine, _app, c, _run, _updater, data = start_with_marker(rig, doc, status="ok", head=None)
    with c:
        untouched(engine, c.get("/api/state").json())
    assert not (data / resume.MARKER).exists()


def test_a_marker_that_is_a_directory_is_ignored(rig):
    make, _run, updater, data = rig
    data.mkdir(parents=True, exist_ok=True)
    (data / resume.MARKER).mkdir()
    write_status(updater, "ok")
    engine, _app, c = make()
    with c:
        untouched(engine, c.get("/api/state").json())


@pytest.mark.parametrize("break_game", [
    lambda g: g["home"].pop("penalties"),                       # fails after settings, clock and period were read
    lambda g: g["guest"].__setitem__("score", "many"),
    lambda g: g["settings"].__setitem__("periods", None),
    lambda g: g.__setitem__("clock_elapsed", "soon"),
])
def test_a_broken_game_leaves_the_board_untouched(rig, break_game):
    """F6: import_state mutates as it goes; a payload that fails halfway must change nothing (and set no TX)."""
    src = game_engine(home=3, period=2)
    doc = marker_doc(src, tx=True, auto_send=True)
    break_game(doc["game"])
    engine, _app, c, _run, _updater, data = start_with_marker(rig, doc, status="ok", head=None)
    before = engine.board.export_state()
    with c:
        s = c.get("/api/state").json()
        assert engine.board.export_state() == before
    untouched(engine, s)
    assert engine.auto_send is True
    assert not (data / resume.MARKER).exists()


# ---- #432: leftovers of #403 -----------------------------------------------------------------------------------------------
def test_432_ac1_a_marker_older_than_the_stored_game_never_replaces_it(rig):
    """Game A is final, the install is asked for (the marker holds A), game B is played and saved, then the server is killed
    instead of stopped (no shutdown: the marker is not written again). The next start keeps B in game.json and offers it; A
    does not come back over it."""
    make, run, updater, data = rig
    seed_check(updater)
    engine, _app, c = make()
    unlock(c)
    c.post("/api/score", json={"team": "home", "delta": 3}).raise_for_status()
    c.post("/api/game/end").raise_for_status()
    engine.autosave(force=True)
    expect_install(run, updater)
    assert c.post("/api/system/update/install").status_code == 202
    assert json.loads((data / resume.MARKER).read_text())["game"]["home"]["score"] == 3
    write_status(updater, "running", started=time.time())
    c.post("/api/reset").raise_for_status()                      # game B, after the request
    c.post("/api/pregame/begin").raise_for_status()
    c.post("/api/score", json={"team": "guest", "delta": 2}).raise_for_status()
    time.sleep(1.1)                                              # (saves count whole seconds)
    assert engine.autosave(force=True)
    b_bytes = (data / "game.json").read_bytes()
    assert saved_score(data) == (0, 2)
    # killed: no lifespan end, so no shutdown hook and no last autosave
    run.expect(git(updater.repo, "rev-parse", "HEAD"), out=NEW + "\n")
    engine2, _app2, c2 = make()
    with c2:
        s = c2.get("/api/state").json()
        assert (s["home"]["score"], s["guest"]["score"]) != (3, 0)
        assert (data / "game.json").read_bytes() == b_bytes
        g = c2.get("/api/game/saved").json()
        assert (g["home"], g["guest"]) == (0, 2)
        write_status(updater, "ok")                              # the health check is through
    assert saved_score(data) == (0, 2) and not (data / resume.MARKER).exists()


def test_432_ac3_a_real_game_whose_practice_label_could_not_end_comes_back_after_the_next_update(rig, monkeypatch):
    """1.9.7 left the label over a real game; the card takes no journal pointer, so the label cannot end (the game runs as a
    real one on it, #441). The next update's marker says "no practice" while the journal still says practice: the restart puts
    the game back on the board all the same, and it is saved."""
    from test_practice_save_229 import pointer_fails
    real = played(2, 3)
    pointer_fails(monkeypatch)
    engine, c, data, _raw = from_197(rig, real, stored=real)
    make, run, updater, _data = rig
    with c:
        s = c.get("/api/state").json()
        assert s["resume"] and s["journal"]["test"] == "practice"             # the label could not end
        c.post("/api/period/undo-end").raise_for_status()
        c.post("/api/score", json={"team": "guest", "value": 4}).raise_for_status()
        engine.autosave(force=True)
        assert saved_score(data) == (2, 4)
        updater.target_file.write_text(f"{NEW} v0.4.0\n")                  # the next update restarts the service
        write_status(updater, "running", started=time.time())
    m = json.loads((data / resume.MARKER).read_text())
    assert m["practice"] is False and m["game"]["guest"]["score"] == 4
    run.expect(git(updater.repo, "rev-parse", "HEAD"), out=NEW + "\n")
    engine2, _app2, c2 = make()
    with c2:
        s = c2.get("/api/state").json()
        assert s["resume"] and (s["home"]["score"], s["guest"]["score"]) == (2, 4)
        c2.post("/api/score", json={"team": "home", "value": 5}).raise_for_status()
        engine2.autosave(force=True)
        assert saved_score(data) == (5, 4)


def test_432_ac3_a_practice_begun_after_the_marker_of_a_real_game_still_keeps_it_away(rig):
    """The other side of AC3: the marker of a real game with its number, then a practice begun and the server killed. The
    practice's epoch is above the game's number: the real game does not come back on the practice journal."""
    make, run, updater, data = rig
    seed_check(updater)
    engine, _app, c = make()
    unlock(c)
    c.post("/api/score", json={"team": "home", "delta": 2}).raise_for_status()
    c.post("/api/game/end").raise_for_status()
    expect_install(run, updater)
    assert c.post("/api/system/update/install").status_code == 202
    m = json.loads((data / resume.MARKER).read_text())
    assert m["practice"] is False and isinstance(m["game"]["game_no"], int)
    write_status(updater, "running", started=time.time())
    c.post("/api/reset").raise_for_status()
    epoch = c.post("/api/practice/start").json()["journal"]["epoch"]
    assert epoch > m["game"]["game_no"]
    engine2, _app2, c2 = make()                                  # killed: no shutdown hook
    with c2:
        s = c2.get("/api/state").json()
        write_status(updater, "ok")
        assert s["resume"] is None and s["home"]["score"] == 0
    assert not (data / resume.MARKER).exists()
