"""panel.css must have balanced braces: an unclosed @media print block once put every later rule (Eismeister page,
team dialog, Eisplan card) into print only, so none of it showed on screen."""
import pathlib
import re

CSS = pathlib.Path(__file__).resolve().parent.parent / "stadionuhr" / "web" / "panel" / "panel.css"


def test_panel_css_braces_are_balanced_and_never_negative():
    text = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S)
    depth = 0
    for n, line in enumerate(text.splitlines(), 1):
        for ch in line:
            depth += (ch == "{") - (ch == "}")
            assert depth >= 0, f"extra closing brace at line {n}"
    assert depth == 0, f"{depth} unclosed block(s) in panel.css"


def test_the_print_block_is_closed_before_the_eismeister_rules():
    text = CSS.read_text(encoding="utf-8")
    start = text.index("@media print {")
    eis = text.index(".page-eis {")
    block = re.sub(r"/\*.*?\*/", "", text[start:eis], flags=re.S)
    assert block.count("{") == block.count("}"), "the @media print block must end before the Eismeister rules"
