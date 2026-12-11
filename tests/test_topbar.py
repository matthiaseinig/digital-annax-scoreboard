"""The top bar (issue #52): controls only for operators and admins (no /api/light/hall poll for a viewer), the volume mode tag per
route, the hall poll's visibility rule, HUPE never below --tap-crit, the phone status row. Node harness: tests/topbar_check.mjs."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

TESTS = Path(__file__).parent
PANEL = TESTS.parent / "stadionuhr" / "web" / "panel"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_viewer_gets_no_controls_and_the_mode_tag_follows_the_route():
    r = subprocess.run(["node", str(TESTS / "topbar_check.mjs"), str(PANEL)], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, check=False)
    assert r.returncode == 0, r.stdout + r.stderr


def test_app_syncs_the_top_bar_with_the_role():
    app = (PANEL / "app.js").read_text("utf-8")
    assert "topbar.sync(isOperator(), state, " in app                 # on every render, so a role change adds or removes the controls
    assert "mountTopbar" not in app


def test_hall_poll_needs_a_visible_button():
    hall = (PANEL / "hall.js").read_text("utf-8")
    assert "checkVisibility" in hall and "offsetParent" in hall and "document.hidden" in hall   # display:none keeps isConnected true


def test_horn_is_as_big_as_the_other_bar_buttons_and_the_phone_keeps_the_status_row():
    css = (PANEL / "panel.css").read_text("utf-8")
    # owner decision 2026-11-27 (issue #105): HUPE has the bar's one button size (--tb-btn). #163: 60 px, so 8 px of air stay above and
    # below in the 78 px bar; --tap-min on a small screen. #299: the same height, HUPE twice as wide
    assert "#tabbar { --tb-btn: 60px; }" in css
    assert "#tabbar { --tb-btn: var(--tap-min); }" in css
    assert re.search(r"--tabbar: 78px;", css)                          # the bar did not grow: no page loses height
    assert re.search(r"#tabbar \.vol-btn[^{]*#tabbar \.shutdown-btn \{ width: var\(--tb-btn\)", css)
    assert re.search(r"#tabbar \.g-horn-top \{ width: calc\(var\(--tb-btn\) \* 2\)", css)   # #299: HUPE alone is twice as wide, as tall as the rest
    assert not re.search(r"\.tab-status \{ display: none; \}", css)    # the phone portrait rule no longer hides it


def test_top_bar_play_button_is_the_musik_tabs_one_function_not_a_copy():
    top = (PANEL / "topbar.js").read_text("utf-8")
    player = (PANEL / "player.js").read_text("utf-8")
    assert re.search(r"import \{[^}]*\bplayerToggle\b[^}]*\} from './player\.js'", top)
    assert re.search(r"import \{[^}]*\bplayerButton\b[^}]*\} from './player\.js'", top)
    assert "/api/sound" not in top and "soundCall" not in top and "playPauseAction" not in top     # no copy of the call
    assert "onclick: () => playerToggle({own})" in player           # the Musik tab's main button uses it too, with its own selection
    assert player.count("/api/sound/player/play'") == 3             # the one play call of playerToggle, the USB queue and a tap on a row (#179)
    assert player.count("playerButton(s, {own})") == 2              # both paint paths of the player (playlist/USB and the phone)
    assert "playerToggle({page: getRoute()})" in top and "playerButton(s, {page: getRoute()})" in top   # the route decides off the tab


def test_a_pages_player_is_released_when_the_page_is_left():
    """The top bar reads the selection of the player of the current route (Musik tab, Eismeister page, Eisdisco pages) only while that
    player is on the page (isConnected); the page's destroy drops the module's reference (no detached player kept alive)."""
    player = (PANEL / "player.js").read_text("utf-8")
    sound = (PANEL / "sound.js").read_text("utf-8")
    eis = (PANEL / "eismeister.js").read_text("utf-8")
    disco = (PANEL / "disco.js").read_text("utf-8")
    assert "p.el.isConnected" in player and "mountedFor(page)" in player and "page === 'sound'" not in player
    assert re.search(r"function destroy\(\) \{\s*if \(mounted\.get\(route\) !== own\) return;\s*mounted\.delete\(route\);", player)
    assert re.search(r"musicPlayer\(\{tag: musikKeyOf, route: 'sound'[,}]", sound)
    assert re.search(r"destroy\(\) \{[^}]*\bplayer\.destroy\(\);", sound)         # the page's destroy also ends its volume key
    assert "route: 'eismeister'" in eis and "destroy: player.destroy" in eis
    assert "musicPlayer({route: kind," in disco and "destroy: player.destroy" in disco
    assert "let active" not in player                                # the old never-cleared last-built player


def test_top_bar_key_follows_admin_unlocked_not_its_expiry():
    app = (PANEL / "app.js").read_text("utf-8")
    assert "session.admin_until ?" in app and "${session.admin_until}" not in app    # admin_until moves on every admin write
