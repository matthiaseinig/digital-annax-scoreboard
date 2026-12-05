"""Reload after an update (#163): the server names its build in the first WebSocket message of every connection, and every page that
has a live connection watches it (build-watch.js). The decisions run under node (tests/build_watch_check.mjs); the real reload with a
server swapped under open pages is tests/build_reload_check.mjs (browser)."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import WEB, create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.web_assets import build_id

TESTS = Path(__file__).parent
PANEL = WEB / "panel"


def test_the_first_message_of_every_connection_names_the_build_the_page_is_served_with(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        page = re.search(r'src="/panel/v/([0-9a-f]{12})/panel/app\.js"', c.get("/panel").text).group(1)
        for _ in range(2):                           # a reconnect gets it again
            with c.websocket_connect("/ws") as ws:
                first = ws.receive_json()
                assert first["type"] == "state" and first["state"]["clock"]          # still the full state, first
                assert first["build"] == page == build_id(WEB)
                assert "build" not in first["state"]
                engine.board.touch()
                nxt = ws.receive_json()
                assert "build" not in nxt            # once per connection, not with every push


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_when_a_page_reloads_and_what_it_waits_for():
    r = subprocess.run(["node", str(TESTS / "build_watch_check.mjs"), str(PANEL)], capture_output=True, text=True, timeout=30,
                       stdin=subprocess.DEVNULL, check=False)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("module", ["app.js", "trainer.js"])
def test_every_page_with_a_live_connection_watches_before_it_connects(module):
    src = (PANEL / module).read_text("utf-8")
    assert "import {watchBuild} from './build-watch.js';" in src
    boot = src[src.index("async function boot()"):]
    assert 0 < boot.index("watchBuild();") < boot.index("connect();")


def test_the_watch_is_the_only_reload_after_an_update():
    """The update card used to reload by itself when the install was done: a second reload of a page that is already new."""
    admin = (PANEL / "admin.js").read_text("utf-8")
    assert "location.reload" not in admin


def test_the_panel_retries_a_failed_module_only_in_kiosk_mode_and_only_a_few_times():
    html = (WEB / "panel.html").read_text("utf-8")
    retry = html[html.index("su.module-tries") - 200:html.index('<script type="module" src="/panel/app.js">')]
    assert "get('kiosk') === '1'" in retry and "MAX = 4" in retry and "location.reload()" in retry
    assert html.index("su.module-tries") < html.index('<script type="module" src="/panel/app.js">')
    assert '<button type="button" onclick="location.reload()">Neu laden</button>' in html      # the hint's button (#103)


def test_the_trainer_page_never_reloads_by_itself_when_a_module_fails():
    html = (WEB / "trainer.html").read_text("utf-8")
    script = html[html.index("<script>"):html.index('<script type="module" src="/panel/trainer.js">')]
    assert "Neu laden" in script and script.count("location.reload()") == 1 and "onclick" in script and "setTimeout" not in script


def test_the_trainer_load_notice_is_german_and_english_by_the_browser_language():
    html = (WEB / "trainer.html").read_text("utf-8")
    script = html[html.index("<script>"):html.index('<script type="module" src="/panel/trainer.js">')]
    assert "navigator.language" in script
    for text in ("Steuerung startet nicht. Neu laden oder kurz warten.", "Neu laden",
                 "Controls did not start. Reload or wait a moment.", "Reload"):
        assert text in script


@pytest.mark.parametrize("module,count", [("mode.js", 2), ("teamedit.js", 1), ("lab.js", 2), ("penalties.js", 1), ("admin-light.js", 2),
                                          ("player.js", 1), ("teamlib.js", 1)])
def test_the_fields_that_save_themselves_on_change_carry_data_autosave(module, count):
    assert (PANEL / module).read_text("utf-8").count("data-autosave") >= count
