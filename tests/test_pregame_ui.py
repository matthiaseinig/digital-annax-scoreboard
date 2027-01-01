"""The pregame setup hub (web/panel/pregame.js, docs/DESIGN-PANEL.md 3.2a), checked at source level: German and English texts
stay in step, every text key the new screens use exists, and "Spiel beginnen" is the only green button of the page
(owner feedback 2026-11-23: too many green start buttons). The rendered check (70 px touch targets, one green button in the
real layout, no scrolling) is `node tests/touch_audit.mjs --only pregame`."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "stadionuhr" / "web"
PANEL = WEB / "panel"
NEW_JS = ["pregame.js", "admin-light.js", "game.js", "light.js", "player.js", "mock-sound.js", "teamedit.js", "gamemode.js", "teamcolor.js", "admin.js"]


def texts(lang):
    return json.loads((WEB / "i18n" / f"{lang}.json").read_text("utf-8"))


def test_german_and_english_texts_have_the_same_keys():
    de, en = texts("de"), texts("en")
    assert set(de) == set(en), sorted(set(de) ^ set(en))[:10]
    assert all(isinstance(v, str) and v.strip() for v in de.values()) and all(isinstance(v, str) and v.strip() for v in en.values())


@pytest.mark.parametrize("name", ["pregame.js", "admin-light.js", "light.js", "teamedit.js", "gamemode.js", "game.js", "admin.js"])
def test_every_text_key_used_by_the_screen_exists(name):
    src = (PANEL / name).read_text("utf-8")
    keys = set(re.findall(r"\bt\('([a-zA-Z0-9_.]+)'", src))
    assert keys, name
    de = texts("de")
    dynamic = {k for k in keys if k.endswith(".")}     # 't('pre.mode.' + k)' style prefixes are checked below
    missing = sorted(k for k in keys - dynamic if k not in de)
    assert not missing, missing
    if name == "pregame.js":
        assert {"pre.mode.clock", "pre.mode.countdown"} <= set(de)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("name", NEW_JS)
def test_changed_scripts_parse(name):
    out = subprocess.run(["node", "--check", str(PANEL / name)], capture_output=True, text=True, timeout=60, check=False)
    assert out.returncode == 0, out.stderr


def green_compounds():
    """For every CSS selector that paints a background with the start green or the ok green: the class set of its
    subject (the last compound selector). A button is green only if it carries all classes of one such set, so a
    shared class like btn-blue in a context rule (.g-actions .g-timeout.btn-blue) does not count by itself."""
    css = (PANEL / "panel.css").read_text("utf-8")
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if re.search(r"background[^;]*var\(--(start-green|ok)\)", body):
            for one in sel.split(","):
                subject = re.split(r"[\s>+~]+", one.strip())[-1]
                classes = frozenset(re.findall(r"\.([A-Za-z0-9_-]+)", subject))
                if classes:
                    out.append(classes)
    return out


def green_classes():
    """Class names that make a button green on their own (a one-class subject)."""
    return {next(iter(c)) for c in green_compounds() if len(c) == 1}


def test_spiel_beginnen_is_the_only_green_button_of_the_pregame_page():
    src = (PANEL / "pregame.js").read_text("utf-8")
    buttons = [set(spec.strip(".").split(".")) for spec in re.findall(r"h\('button((?:\.[\w-]+)+)'", src)]
    assert any("pg-begin" in b for b in buttons)
    greens = green_classes()
    compounds = green_compounds()
    assert "pg-begin" in greens and {"startstop", "running"} in compounds   # the detector sees the real green rules
    green_buttons = [b for b in buttons if any(c <= b for c in compounds)]
    # the music's play key is green by the owner's rule "play always green, pause or stop always red" (#168); it is red as .is-pause
    marks = sorted({k for b in green_buttons for k in b & {"pg-begin", "pg-play"}})
    assert marks == ["pg-begin", "pg-play"] and all(b & {"pg-begin", "pg-play"} for b in green_buttons), green_buttons
    css = (PANEL / "panel.css").read_text("utf-8")
    assert re.search(r"\.pg-play\.is-pause:not\(:disabled\)[^{]*\{[^}]*background: var\(--goal-red\)", css)
    # the music transport of the page is never the green play button of the Musik tab (.tp-play)
    assert "tp-play" not in src and "btn-primary" not in src
    # the begin button has no play icon and carries the hint text underneath
    begin = re.search(r"const begin = h\('button[^\n]*", src).group(0)
    assert "icon(" not in begin and "pre.begin" in begin
    de = texts("de")
    assert de["pre.begin"] == "Spiel beginnen" and "von Hand" in de["pre.begin.hint"]


@pytest.mark.skipif(shutil.which("node") is None or not Path("/opt/node22/lib/node_modules/playwright").exists(), reason="playwright not installed")
def test_the_light_poll_stops_when_the_spiel_page_is_left():
    """Review finding: the pregame light poll kept running after leaving the page and stacked once per visit."""
    out = subprocess.run(["node", str(Path(__file__).with_name("pregame_poll_check.mjs"))], capture_output=True, text=True, timeout=120, check=False)
    assert out.returncode == 0, out.stdout + out.stderr


def test_team_edit_and_game_mode_screens_are_wired_up():
    """teamedit.js (team dialog, jersey, clash bar) and gamemode.js (back to pregame / change mode) are reachable from the
    panel and styled; the Inbetriebnahme page and its TX switch are gone (TX is always on)."""
    css = (PANEL / "panel.css").read_text("utf-8")
    for cls in ("dialog-tedit", "tedit-jerseys", "tedit-jersey", "clash-bar", "g-gamemode"):
        assert f".{cls}" in css, cls
    game, admin, app = ((PANEL / n).read_text("utf-8") for n in ("game.js", "admin.js", "app.js"))
    assert "teamEditDialog" in game and "gameModeButton" in game
    assert "commissionPage" not in app and "commissionPage" not in admin and "admin/commission" not in app + admin
    assert "tx_on_start" not in admin + app, "the TX start switch is gone: TX is always on"
    mode = (PANEL / "gamemode.js").read_text("utf-8")
    assert "/api/pregame/back" in mode and "midgame: true" in mode and "confirmDialog" in mode


def test_the_panel_uses_the_servers_pristine_flag_and_translates_refusals():
    """Review F4/F5: the pristine check is the server's, refusal codes have texts in German and English."""
    start, mode, edit = ((PANEL / n).read_text("utf-8") for n in ("start.js", "gamemode.js", "teamedit.js"))
    body = start[start.index("export function isPristine"):start.index("export async function loadPresets")]
    assert "s.pristine" in body
    assert "s.pristine" in mode or "isPristine" in mode
    de, en = texts("de"), texts("en")
    for code in ("clock_running", "game_over", "periods", "not_pristine"):
        assert f"gmode.err.{code}" in de and f"gmode.err.{code}" in en
        assert "'gmode.err.'" in mode
    for code in ("team_no_name", "jersey_color_conflict", "no_away_color", "not_in_library", "alias_taken",
                 "unknown_club", "library_unavailable"):
        assert f"tedit.err.{code}" in de and f"tedit.err.{code}" in en
    assert "'tedit.err.'" in edit
