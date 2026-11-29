"""The hall light button on the start and the Modus page, the Admin > Licht
texts of the Shelly (static IP, "Testen" only reads, no password hint, no discovery) and the webhook card, checked at
source level like tests/test_pregame_ui.py. The component's poll rule (only while visible, never while webhooks arrive)
runs in node against a small DOM stand-in (tests/hall_button_check.mjs)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "stadionuhr" / "web"
PANEL = WEB / "panel"
CHANGED_JS = ["hall.js", "hall-poll.js", "topbar.js", "volume-button.js", "start.js", "mode.js", "light.js", "admin-light.js", "admin-shelly-hook.js"]
DASHES = (chr(0x2014), chr(0x2013))   # em and en dash, never in these files


def texts(lang):
    return json.loads((WEB / "i18n" / f"{lang}.json").read_text("utf-8"))


def src(name):
    return (PANEL / name).read_text("utf-8")


def test_one_component_for_every_hall_button():
    hall = src("hall.js")
    assert "export function hallButton" in hall
    # the one hall light button lives in the top bar (issue #52); no page header repeats it
    top = src("topbar.js")
    assert re.search(r"import \{[^}]*\bhallButton\b[^}]*\} from '\./hall\.js'", top) and "hallButton({compact: true," in top
    for name in ("start.js", "mode.js"):
        assert "hallButton(" not in src(name), name
    # the Licht page has its own (issue #106): fed by the page's status read (no poll of its own), asks before OFF like the top bar
    assert "hallButton({poll: false, confirmOff: true})" in src("light.js")
    # pregame.js keeps its own button (another lane owns the file) but shares text and switching with the component,
    # and takes the pushed state through one tiny hook (a tap toggles from what the panel shows)
    pre = src("pregame.js")
    assert "hallSet" in pre and "export {" in src("light.js") and "./hall.js" in src("light.js")
    assert "import {pushHall} from './hall.js';" in pre
    # other updates (the scene offer, #20) may run first in the same update(s); the hall push must be in it
    assert re.search(r"update\(s\) \{[^}]*?if \(st\) st\.shelly = pushHall\(hall, st\.shelly, s\.hall_light\);", pre)
    hall = src("hall.js")
    assert "hl.state === 'unknown'" in hall[hall.index("export function pushHall"):]   # never paints over a known state


def test_the_button_is_disabled_with_a_clear_text_when_the_shelly_is_not_set_up():
    hall = src("hall.js")
    assert "light.shelly.unconfigured" in hall and ".disabled" in hall
    assert texts("de")["light.shelly.unconfigured"] == "Shelly nicht eingerichtet"
    assert texts("en")["light.shelly.unconfigured"]


def test_the_component_takes_the_pushed_state_and_polls_only_when_needed():
    hall = src("hall.js")
    assert "hall_light" in hall                       # the state push (engine state) carries the status
    assert "document.hidden" in hall and "isConnected" in hall
    assert ".live" in hall                            # no poll while webhooks arrive
    assert "/api/light/hall'" in hall or '/api/light/hall"' in hall


def test_the_top_bar_renders_the_button_in_its_update():
    s = src("topbar.js")
    assert re.search(r"hall\.update\(s\)", s)
    assert "hall.destroy()" in s                      # the poll ends when the bar is torn down
    assert "icon('hall'" in src("hall.js")            # the stadium ceiling light icon (icons.js)


@pytest.mark.parametrize("name", CHANGED_JS)
def test_every_text_key_exists_in_both_languages(name):
    s = src(name)
    keys = {k for k in re.findall(r"\bt\('([a-zA-Z0-9_.]+)'", s) if not k.endswith(".")}
    de, en = texts("de"), texts("en")
    missing = sorted(k for k in keys if k not in de or k not in en)
    assert not missing, missing


def test_admin_texts_static_ip_testen_reads_only_no_password_hint():
    de, en = texts("de"), texts("en")
    assert "feste IP-Adresse des Shelly" in de["light.shellyHost"] or "feste IP-Adresse des Shelly" in de["light.shellyHint"]
    assert "fixed IP address of the Shelly" in en["light.shellyHost"] or "fixed IP address of the Shelly" in en["light.shellyHint"]
    assert "schaltet" in de["light.shellyTestHint"] and "nicht" in de["light.shellyTestHint"]
    for lang in (de, en):
        shelly = {k: v for k, v in lang.items() if k.startswith(("light.shelly", "light.hook"))}
        joined = " ".join(shelly.values()).lower()
        for word in ("empfohlen", "recommended", "suchen", "search", "discover", "mdns"):
            assert word not in joined, word
    admin = src("admin-light.js")
    assert "discover" not in admin[admin.index("function shellyCard"):admin.index("function mapCard")]
    assert "light.shellyTestHint" in admin


def test_the_webhook_card_shows_the_url_once():
    hook = src("admin-shelly-hook.js")
    assert "/api/light/hall/webhook" in hook and "openDialog" in hook and "method: 'DELETE'" in hook
    assert "localStorage" not in hook and "sessionStorage" not in hook          # the URL is never kept in the browser
    assert "hookCard" in src("admin-light.js")


def test_the_hall_button_has_its_styles_and_touch_size():
    css = (PANEL / "hall.css").read_text("utf-8")
    assert ".hall-btn" in css and "--tap-crit" in css
    assert 'href="/panel/hall.css"' in (WEB / "panel.html").read_text("utf-8")


def test_no_em_or_en_dashes_in_the_changed_files():
    files = [PANEL / n for n in CHANGED_JS] + [PANEL / "hall.css", ROOT / "docs" / "LIGHTS.md",
                                               ROOT / "stadionuhr" / "lights" / "hallhook.py",
                                               ROOT / "tests" / "test_lights_hallhook.py", Path(__file__)]
    for f in files:
        text = f.read_text("utf-8")
        assert not any(d in text for d in DASHES), f.name
    for lang in ("de", "en"):
        for k, v in texts(lang).items():
            if k.startswith(("light.shelly", "light.hook", "light.hall", "hall.")):
                assert not any(d in v for d in DASHES), k


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("name", CHANGED_JS)
def test_changed_scripts_parse(name):
    out = subprocess.run(["node", "--check", str(PANEL / name)], capture_output=True, text=True, timeout=60, check=False)
    assert out.returncode == 0, out.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_component_polls_only_while_visible_and_without_webhooks():
    out = subprocess.run(["node", str(Path(__file__).with_name("hall_button_check.mjs"))], capture_output=True, text=True,
                         timeout=60, check=False)
    assert out.returncode == 0, out.stdout + out.stderr


def test_a_tap_on_an_unknown_state_reads_the_status_and_never_switches_on():
    hall = src("hall.js")
    tap = hall[hall.index("onclick: async () =>"):hall.index("bulb ? icon")]
    assert tap.index("sh.state === 'unknown'") < tap.index("hallSet(")
    assert "'/api/light/hall', undefined" in tap.split("hallSet(")[0]
