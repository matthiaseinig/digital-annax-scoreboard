"""Issue #176: the first, highlighted start tile is "BEV Standard" (Bayernliga), DEB seniors stay under Varianten."""
import json
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "stadionuhr" / "web"
START = (WEB / "panel" / "start.js").read_text(encoding="utf-8")


def _i18n(lang):
    return json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))


def test_tile_title_is_celtics_in_both_languages():
    for lang in ("de", "en"):
        assert _i18n(lang)["start.tileBev"] == "Celtics"
        assert "start.tileDeb" not in _i18n(lang)


def test_main_tile_uses_bayernliga_with_deb_fallback():
    assert "const seniorMain = by.BEV_BAYERNLIGA || by.DEB_SENIOR" in START
    assert "t('start.tileBev')" in START and "t('start.tileDeb')" not in START
    assert "lineList(presetLines(start))" in START and "|| seniorMain" in START      # default_preset, else Bayernliga / DEB


def test_varianten_lists_bev_first_then_deb_and_bev_is_grouped():
    assert re.search(r"const GROUPED = new Set\(\[[^\]]*'BEV_BAYERNLIGA'", START)
    assert "new Set([seniorMain, by.DEB_SENIOR, ...builtIn.filter" in START
