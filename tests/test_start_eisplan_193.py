"""Issue #193: the Start page's Eisplan column, the Eisplan tab and Mehr as an icon. Static checks of the sources (the browser
check is tests/start_eisplan_193_check.mjs); the pure helpers run in tests/eisplan_math_check.mjs (test_eisplan_ui.py)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "stadionuhr" / "web"
PANEL = WEB / "panel"
DASHES = (chr(0x2014), chr(0x2013))
KEYS = ["tab.eisplan", "start.eisTitle", "start.eisStart", "start.eisStartMode", "start.eisTomorrow", "start.eisNone", "start.variantFriendly"]


def texts(lang):
    return json.loads((WEB / "i18n" / f"{lang}.json").read_text("utf-8"))


def test_texts_in_both_languages_without_dashes():
    de, en = texts("de"), texts("en")
    assert set(de) == set(en)
    for k in KEYS:
        assert k in de and k in en, k
    assert "Admin > System > Eisplan" in de["start.eisNone"]
    assert "start.tileFriendly" not in de          # Freundschaftsspiel is no tile any more
    for lang in (de, en):
        assert not [k for k, v in lang.items() if any(d in v for d in DASHES)]


def test_start_eisplan_uses_the_mode_start_path_and_only_start_js_takes_a_game_over():
    src = (PANEL / "start-eisplan.js").read_text("utf-8")
    start = (PANEL / "start.js").read_text("utf-8")
    assert "startPreset: applyPreset, startKind: enterMode" in start      # the tiles' own start, with its confirmation
    assert "/api/eisplan/adopt" not in src and "/api/preset" not in src    # no second path to the board (a take-over is handed in by start.js, #437)
    assert "/api/eisplan?date=" in src
    assert not any(d in src for d in DASHES)
    keys = set(re.findall(r"\bt\('([a-zA-Z0-9_.]+)'", src))
    assert not sorted(k for k in keys if k not in texts("de") and not k.endswith("."))


def test_friendlies_are_variants_of_bev_standard_not_a_tile():
    start = (PANEL / "start.js").read_text("utf-8")
    grouped = re.search(r"const GROUPED = new Set\(\[([^\]]*)\]", start).group(1)
    assert "FRIENDLY" not in grouped                     # so builtIn.filter(!GROUPED) puts them into the Varianten
    assert "t('start.tileFriendly')" not in start
    order = [start.index(x) for x in ("bevTile, youthTile, freeTile(), discoTile(), figureTile(), hobbyTile, trainingTile(), trainingCell")]
    assert order and "tile('.tile-add'" in start[order[0]:]


def test_eisplan_tab_after_licht_and_mehr_is_icon_only():
    html = (WEB / "panel.html").read_text("utf-8")
    tabs = re.findall(r'data-tab="(\w+)"', html)
    assert tabs == ["start", "game", "sound", "light", "eisplan", "mode", "more"]
    app = (PANEL / "app.js").read_text("utf-8")
    assert "eisplan: {page: eisplan, tab: 'eisplan'}" in app and "eisplan: 'calendar'" in app
    assert "more.title = t('tab.more')" in app                           # the accessible label (aria-label) and the tooltip
    css = (PANEL / "panel.css").read_text("utf-8")
    assert re.search(r'\.tab\[data-tab="more"\] > span:not\(\.icon\) \{ display: none; \}', css)


def test_start_page_is_for_operators_only():
    """A viewer gets the board (or the read-only Eismeister page) whatever the hash says, so never the Start page or its Eisplan call."""
    app = (PANEL / "app.js").read_text("utf-8")
    body = app[app.index("function renderPage()"):app.index("syncUpdateBanner();", app.index("function renderPage()"))]
    assert body.index("if (!isOperator())") < body.index("ROUTES[name]") < body.index("r.page.mount")
    assert "boardPage.mount(view, null, {viewer: true})" in body


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("name", ["start.js", "start-eisplan.js", "eisplan.js", "eisplan-math.js", "app.js", "icons.js"])
def test_scripts_parse(name):
    out = subprocess.run(["node", "--check", str(PANEL / name)], capture_output=True, text=True, timeout=60, check=False)
    assert out.returncode == 0, out.stderr
