"""Testspiel and Uebungsmodus: test link with its own journal, "Tafel nicht ansteuern", "Testspiel beenden"
removes exactly the test files and crests, practice without hockey-online."""
import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import PUBLIC_ID, FakeHo, snapshot


@pytest.fixture
def rig(tmp_path):
    fake = FakeHo()
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=fake)) as c:
        yield c, fake, engine, tmp_path


def crest_files(tmp):
    return sorted(p.name for p in (tmp / "crests").glob("*")) if (tmp / "crests").exists() else []


def test_a_test_game_ends_without_a_trace(rig):
    c, fake, _engine, tmp = rig
    c.post("/api/team/home/logo", files={"file": ("a.png", b"\x89PNG\r\n\x1a\n" + b"y" * 64, "image/png")}).raise_for_status()
    before = crest_files(tmp)
    fake.live[PUBLIC_ID] = snapshot()
    s = c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).json()
    assert s["ho"]["test"] == "manual-test" and s["journal"]["test"] == "manual-test"
    assert len(crest_files(tmp)) == len(before) + 2
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    c.post("/api/clock/start").raise_for_status()
    journal_file = tmp / "ho" / "test" / "journal" / f"{s['journal']['epoch']}.jsonl"
    assert journal_file.exists() and not (tmp / "journal" / f"{s['journal']['epoch']}.jsonl").exists()
    c.post("/api/clock/stop").raise_for_status()
    s = c.post("/api/ho/test/end").json()
    assert s["ho"] == {"linked": False} and s["journal"]["test"] is None and s["pregame"]["active"]
    assert s["home"]["name"] is None and s["guest"]["name"] is None
    assert not journal_file.exists() and not (tmp / "ho" / "test" / f"p_{PUBLIC_ID}").exists()
    assert c.get("/api/teams").json() == []                            # the library was never touched
    assert crest_files(tmp) == before                                  # only the test's crests are gone
    assert c.post("/api/ho/test/end").status_code == 409


def test_board_mute_is_game_scoped(rig):
    c, _fake, engine, _ = rig
    assert c.post("/api/ho/board-mute", json={"on": True}).json()["board_mute"] is True
    assert engine.board_mute is True and engine.auto_send is True                                 # never the TX switch
    assert all(line.tx_enabled for line in engine.lines.values())
    s = c.post("/api/reset").json()
    assert s["board_mute"] is False and engine.board_mute is False


def test_practice_without_hockey_online(rig):
    c, _fake, _engine, tmp = rig
    s = c.post("/api/practice/start").json()
    assert s["journal"]["test"] == "practice" and s["pregame"]["active"] and s["ho"] == {"linked": False}
    c.post("/api/pregame/begin").raise_for_status()
    c.post("/api/clock/start").raise_for_status()
    epoch = s["journal"]["epoch"]
    assert (tmp / "ho" / "test" / "journal" / f"{epoch}.jsonl").exists()
    s = c.post("/api/ho/test/end").json()
    assert s["journal"]["test"] is None and s["journal"]["epoch"] > epoch
    assert not (tmp / "ho" / "test" / "journal" / f"{epoch}.jsonl").exists()


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node is not installed")
def test_practice_steps_are_checked_against_the_journal():
    import json
    import subprocess
    from pathlib import Path
    here = Path(__file__).parent
    out = subprocess.run(["node", str(here / "practice_check.mjs"), str(here.parent / "stadionuhr/web/panel/testgame.js")],
                         capture_output=True, text=True, timeout=60, check=True).stdout
    got = json.loads(out)
    assert got == {"full": 9, "wrongNumber": 3, "pregame": 1, "skipped": 4}     # step 10 is the button itself


# ---- "Tafel nicht ansteuern" ----------------------------------------------------------------------------------------
def _frames_while(engine, fn, steps=12):
    import time
    t = engine.transport
    for _ in range(4):
        engine.step()
        time.sleep(0.02)
    time.sleep(0.2)
    base = len(t.sent)
    fn()
    for _ in range(steps):
        engine.step()
        time.sleep(0.03)
    time.sleep(0.3)
    return t.sent[base:]


def test_board_mute_holds_back_telegrams_and_board_horn_and_survives_tx_on(rig):
    c, _fake, engine, _ = rig
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    c.post("/api/ho/board-mute", json={"on": True}).raise_for_status()
    assert engine.auto_send is True and engine.board_mute is True       # TX stays on, only the mute holds back
    c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
    c.post("/api/config", json={"tx_enabled": True}).raise_for_status()  # the TX switch never undoes the mute
    s = c.get("/api/state").json()
    assert s["board_mute"] is True and s["link"]["tx_enabled"] is True and engine.board_mute is True

    def act():
        c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
        c.post("/api/horn", json={"pattern": "short"})
    assert _frames_while(engine, act) == []                              # no score, no horn frame reaches the board
    back = _frames_while(engine, lambda: c.post("/api/ho/board-mute", json={"on": False}).raise_for_status())
    assert any(f.startswith(b"b") for f in back)                         # the board shows the game again at once


def test_board_mute_survives_a_restart_and_ends_with_the_game(tmp_path):
    fake = FakeHo()
    fake.live[PUBLIC_ID] = snapshot()           # a hockey-online test game: a practice ends with a restart (#397)
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=fake)) as c:
        c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).raise_for_status()
        c.post("/api/ho/board-mute", json={"on": True}).raise_for_status()
    engine2 = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine2, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=fake)) as c:
        s = c.get("/api/state").json()
        assert s["board_mute"] is True and engine2.board_mute is True and s["journal"]["test"] == "manual-test"
        s = c.post("/api/ho/test/end").json()
        assert s["board_mute"] is False and engine2.board_mute is False


def test_the_mute_hint_says_the_board_horn_is_silent_too():
    import json
    from pathlib import Path
    root = Path(__file__).parent.parent / "stadionuhr/web/i18n"
    de = json.loads((root / "de.json").read_text("utf-8"))["test.muteHint"]
    en = json.loads((root / "en.json").read_text("utf-8"))["test.muteHint"]
    assert "auch keine Hupe" in de and "Hupe hier abspielen" in de
    assert "not even its horn" in en and "Play the horn here" in en


# ---- one source of truth: the journal says "test"; nothing outlives a test game -------------------------------------
def leftover_files(tmp):
    t = tmp / "ho" / "test"
    return sorted(str(p.relative_to(t)) for p in t.rglob("*") if p.is_file()) if t.exists() else []


def test_linking_a_real_game_during_practice_ends_the_practice_first(rig):
    c, fake, _engine, tmp = rig
    s = c.post("/api/practice/start").json()
    c.post("/api/pregame/begin").raise_for_status()
    practice_file = tmp / "ho" / "test" / "journal" / f"{s['journal']['epoch']}.jsonl"
    assert practice_file.exists()
    fake.live[PUBLIC_ID] = snapshot()
    s = c.post("/api/ho/game", json={"ref": PUBLIC_ID}).json()
    assert s["ho"]["linked"] and s["ho"]["test"] is None and s["journal"]["test"] is None
    assert not practice_file.exists() and leftover_files(tmp) == []
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    real_file = tmp / "journal" / f"{s['journal']['epoch']}.jsonl"
    assert real_file.exists()                                            # the real game writes the real journal
    assert c.post("/api/ho/test/end").status_code == 409                 # and "Testspiel beenden" cannot touch it
    assert real_file.exists()


@pytest.mark.parametrize("call", [("/api/reset", {}), ("/api/preset", {"key": "FRIENDLY"}),
                                  ("/api/disco", {"active": True, "kind": "free"})])
def test_a_new_game_or_mode_during_practice_cleans_up_the_practice(rig, call):
    c, _fake, _engine, tmp = rig
    c.post("/api/practice/start").raise_for_status()
    c.post("/api/pregame/begin").raise_for_status()
    assert leftover_files(tmp)
    s = c.post(call[0], json=call[1]).json()
    assert s["journal"]["test"] is None and leftover_files(tmp) == []


def test_new_game_during_a_hockey_online_test_removes_its_copy_crests_and_sides(rig):
    c, fake, _engine, tmp = rig
    fake.live[PUBLIC_ID] = snapshot()
    c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).raise_for_status()
    assert len(crest_files(tmp)) == 2 and leftover_files(tmp)
    s = c.post("/api/reset").json()
    assert s["journal"]["test"] is None and s["ho"] == {"linked": False}
    assert leftover_files(tmp) == [] and crest_files(tmp) == []
    assert s["home"]["name"] is None and s["guest"]["name"] is None


def test_unlinking_a_test_keeps_it_a_test_until_it_is_ended(rig):
    c, fake, _engine, tmp = rig
    fake.live[PUBLIC_ID] = snapshot()
    c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).raise_for_status()
    s = c.request("DELETE", "/api/ho/game").json()
    assert s["ho"] == {"linked": False} and s["journal"]["test"] == "manual-test"   # still clearly a test
    s = c.post("/api/ho/test/end").json()
    assert s["journal"]["test"] is None and leftover_files(tmp) == [] and crest_files(tmp) == []


def test_linking_a_test_during_practice_switches_and_drops_the_practice_journal(rig):
    c, fake, _engine, tmp = rig
    s = c.post("/api/practice/start").json()
    c.post("/api/pregame/begin").raise_for_status()
    c.post("/api/pregame/back").raise_for_status()                      # a test link needs the untouched pregame
    old = tmp / "ho" / "test" / "journal" / f"{s['journal']['epoch']}.jsonl"
    assert old.exists()
    fake.live[PUBLIC_ID] = snapshot()
    s = c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).json()
    assert s["journal"]["test"] == "manual-test" and s["ho"]["test"] == "manual-test" and not old.exists()


def _app(tmp_path, fake):
    return TestClient(create_app(Engine(MockTransport(), Scoreboard(), auto_send=False), "captures", data_dir=tmp_path,
                                 trusted_hosts={"testclient"}, ho_http=fake))


def test_a_restart_cleans_up_test_leftovers_but_keeps_a_running_test(tmp_path):
    fake = FakeHo()
    fake.live[PUBLIC_ID] = snapshot()
    with _app(tmp_path, fake) as c:
        s = c.post("/api/ho/game", json={"ref": PUBLIC_ID, "test": True}).json()
        c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    stray_journal = tmp_path / "ho" / "test" / "journal" / "999.jsonl"
    stray_journal.write_text("{}\n")
    stray_copy = tmp_path / "ho" / "test" / "p_ZZZZZZZZZZZZZZZZZZZZZZ" / "game.json"
    stray_copy.parent.mkdir(parents=True)
    stray_copy.write_text('{"v": 1, "added_crests": []}')
    with _app(tmp_path, fake) as c:                                       # the test still runs: its files stay
        s2 = c.get("/api/state").json()
        assert s2["journal"]["test"] == "manual-test" and s2["ho"]["test"] == "manual-test"
        assert (tmp_path / "ho" / "test" / "journal" / f"{s['journal']['epoch']}.jsonl").exists()
        assert not stray_journal.exists()                                # another test journal never stays
    # a crash left the journal real while the hockey-online link still says test: the test link ends at start
    pointer = tmp_path / "journal" / "current.json"
    import json
    cur = json.loads(pointer.read_text())
    pointer.write_text(json.dumps({**cur, "test": None}))
    with _app(tmp_path, fake) as c:
        s3 = c.get("/api/state").json()
        assert s3["ho"] == {"linked": False} and s3["journal"]["test"] is None
        assert leftover_files(tmp_path) == [] and crest_files(tmp_path) == []


def test_a_real_link_never_runs_on_a_test_journal_after_a_restart(tmp_path):
    fake = FakeHo()
    fake.live[PUBLIC_ID] = snapshot()
    with _app(tmp_path, fake) as c:
        c.post("/api/ho/game", json={"ref": PUBLIC_ID}).raise_for_status()
    import json
    pointer = tmp_path / "journal" / "current.json"
    pointer.write_text(json.dumps({**json.loads(pointer.read_text()), "test": "practice"}))
    with _app(tmp_path, fake) as c:
        s = c.get("/api/state").json()
        assert not (s["journal"]["test"] and s["ho"].get("linked") and not s["ho"].get("test"))


def test_panel_asks_before_a_new_game_or_mode_ends_a_test():
    from pathlib import Path
    panel = Path(__file__).parent.parent / "stadionuhr/web/panel"
    src = (panel / "testgame.js").read_text("utf-8")
    assert "export async function confirmEndTest" in src and "s?.journal?.test || null" in src
    for name, calls in (("start.js", 1), ("mode.js", 1), ("eismeister.js", 1), ("ho.js", 1),
                        ("testgame.js", 1)):
        assert (panel / name).read_text("utf-8").count("confirmEndTest(") >= calls, name
    # start.js: one question for its three ways to a new game (a mode, Eisdisco and the like, an own mode), and its definition
    assert (panel / "start.js").read_text("utf-8").count("askReset(") == 4



def _playwright_node_path():
    """NODE_PATH under which node finds playwright (the environment's, a global install or an npx cache), or None."""
    import glob
    import os
    import shutil
    import subprocess
    if shutil.which("node") is None:
        return None
    cands = [os.environ.get("NODE_PATH", "")] + sorted(glob.glob(os.path.expanduser("~/.npm/_npx/*/node_modules")), reverse=True)
    for np in cands:
        r = subprocess.run(["node", "-e", "process.exit(require('fs').existsSync(require('playwright').chromium.executablePath()) ? 0 : 1)"], capture_output=True, check=False,
                           env={**os.environ, "NODE_PATH": np}, timeout=30)
        if r.returncode == 0:
            return np
    return None


def _run_audit(script, np, *args, timeout, env=None):
    """Run a node audit of tests/ in a process group of its own. At the timeout the whole group ends: node and the mock server
    it started (SIGTERM, later SIGKILL; the server's sound process ends when the server does), not only node (#519)."""
    import os
    import signal
    import subprocess
    import sys
    from pathlib import Path
    here = Path(__file__).parent
    p = subprocess.Popen(["node", str(here / script), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         cwd=here.parent, start_new_session=True,
                         env={**os.environ, "NODE_PATH": np, "PYTHON": sys.executable, **(env or {})})
    try:
        out, err = p.communicate(timeout=timeout)
    except BaseException:                      # the time limit, or the test run is interrupted
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(p.pid, sig)
                p.communicate(timeout=15)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                continue
        raise
    return subprocess.CompletedProcess(p.args, p.returncode, out, err)


def test_519_ac2_a_timed_out_audit_leaves_no_mock_server_and_no_sound_process(tmp_path):
    import subprocess
    import threading
    import time
    np = _playwright_node_path()
    if np is None:
        pytest.skip("node with playwright is not installed")

    def left():                                # processes whose command line names the audit's data folder (in tmp_path)
        ps = subprocess.run(["ps", "-A", "-ww", "-o", "args="], capture_output=True, text=True, check=True).stdout
        return [line for line in ps.splitlines() if str(tmp_path) in line]

    seen, done = set(), threading.Event()

    def watch():
        while not done.wait(0.2):
            seen.update(m for line in left() for m in ("serve --mock", "stadionuhr.sound.daemon") if m in line)

    t = threading.Thread(target=watch)
    t.start()
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            _run_audit("layout_audit.mjs", np, timeout=20, env={"TMPDIR": str(tmp_path)})
    finally:
        done.set()
        t.join()
    assert seen == {"serve --mock", "stadionuhr.sound.daemon"}, "the audit's processes never ran"
    end = time.monotonic() + 10
    while left() and time.monotonic() < end:
        time.sleep(0.2)
    assert left() == []


def test_band_and_uebung_never_cover_a_control_and_pregame_fits_800x480():
    """tests/overlay_audit.mjs: at 1280x800 and 800x480 every tab, the band's and the Uebung's buttons, "Licht aus",
    "Spiel beginnen", the setup row and the Spiel and Verlauf controls are reachable and nothing lies on top of them."""
    np = _playwright_node_path()
    if np is None:
        pytest.skip("node with playwright is not installed")
    r = _run_audit("overlay_audit.mjs", np, timeout=240)
    assert r.returncode == 0, r.stdout + r.stderr


def _layout_part(part):
    np = _playwright_node_path()
    if np is None:
        pytest.skip("node with playwright is not installed")
    r = _run_audit("layout_audit.mjs", np, "--part", part, timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr


def test_561_ac1_eisplan_team_names_are_at_least_16_px_on_phones():
    """tests/layout_audit.mjs --part names: the Start column and the next day of the Eisplan view at 360, 390 and 430 px."""
    _layout_part("names")


@pytest.mark.parametrize("part", [pytest.param("phone", id="phone-581_ac1"), pytest.param("desk", id="desk-581_ac2"), "topbar",
                                  pytest.param("mobile", id="mobile-582_ac1"), "chips"])
def test_pregame_start_spiel_and_eismeister_geometry_at_every_size(part):
    """tests/layout_audit.mjs: at 1280x800 and 800x480 "Spiel beginnen" and the setup row stay in the window and never cover
    each other (with the Eisplan card, the colour clash bar and the countdown), the Start tiles do not overlap, "Alle Strafen",
    "Auszeit" and "Strafe" are reachable, and on phones (360, 390, 430 px) the Eismeister controls do not overlap; 8 px between
    controls and the touch sizes everywhere. One test per part of the audit, each inside its own limit (#519 AC1); the browser's
    date is fixed, so every day shows the same Eisplan (#561 AC2)."""
    _layout_part(part)


def test_429_ac2_abort_key_is_reachable_at_every_size():
    """tests/abort_game_207_check.mjs: "Spiel abbrechen" at 1280x800 and 800x480 without scrolling, on a 390x844 phone after
    scrolling to it (#429), and what it does."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    np = _playwright_node_path()
    if np is None:
        pytest.skip("node with playwright is not installed")
    here = Path(__file__).parent
    r = subprocess.run(["node", str(here / "abort_game_207_check.mjs")], capture_output=True, text=True, timeout=600, check=False,
                       cwd=here.parent, env={**os.environ, "NODE_PATH": np, "PYTHON": sys.executable})
    assert r.returncode == 0, r.stdout + r.stderr
