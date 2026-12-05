"""Admin > Sounds (issue #183): every translation key the page uses exists in German and English, the two files have the same keys,
no em or en dashes, and the page's files stay small. The browser behaviour is tests/admin_sounds_183_check.mjs."""
import json
import re
from pathlib import Path

PANEL = Path(__file__).resolve().parent.parent / "stadionuhr" / "web"
DE = json.loads((PANEL / "i18n" / "de.json").read_text("utf-8"))
EN = json.loads((PANEL / "i18n" / "en.json").read_text("utf-8"))
FILES = sorted((PANEL / "panel").glob("admin-sound*.js"))


def test_both_languages_have_the_same_keys():
    assert set(DE) == set(EN)


def test_no_em_or_en_dashes_in_the_translations():
    bad = [k for d in (DE, EN) for k, v in d.items() if "—" in v or "–" in v]
    assert not bad, bad


def test_every_static_key_of_the_sounds_page_exists():
    used = set()
    for f in FILES:
        used |= set(re.findall(r"\bt\('([A-Za-z0-9_.]+)'", f.read_text("utf-8")))
    missing = sorted(k for k in used if not k.endswith(".") and (k not in DE or k not in EN))     # "sound.ev." + name is built at run time
    assert not missing, missing


def test_dynamic_event_keys_exist():
    for ev in ["goal_home", "goal_guest", "penalty_home", "penalty_guest", "timeout_home", "timeout_guest", "period_start", "period_end",
               "game_end", "intermission", "stoppage"]:
        for key in (f"sound.ev.{ev}", f"sound.evSay.{ev}"):
            assert key in DE and key in EN, key
        assert "{what}" in DE[f"sound.evSay.{ev}"] and "{what}" in EN[f"sound.evSay.{ev}"]


def test_the_sounds_page_files_stay_small():
    assert FILES
    for f in FILES:
        assert len(f.read_text("utf-8").splitlines()) < 400, f.name


def test_update_card_moved_to_system():
    src = (PANEL / "panel" / "admin.js").read_text("utf-8")
    system = src[src.index("export const systemPage"):src.index("// ---- WLAN and update")]
    network = src[src.index("export const networkPage"):]
    assert "updateCard()" in system and "updateCard()" not in network
