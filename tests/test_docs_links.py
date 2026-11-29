"""Docs guard: every relative link and image in the tracked Markdown files resolves, with no network.

* Every ``[text](path)``, ``![alt](path)`` and ``[ref]: path`` in a tracked ``*.md`` file that is not an absolute URL must
  point at a file or folder that exists. A ``#fragment`` on a link to a Markdown file must name a heading of that file
  (GitHub's anchor rules); a ``#fragment`` alone is checked against the file itself.
* Code fences and inline code are ignored (examples there are not links).
* Every ``docs/*.md`` is linked from ``docs/README.md``, so a new document cannot be forgotten in the index.
* The links and images of the HTML guides in ``docs/guides/`` resolve too.
* The docs are bilingual: every document in ``TWINS`` has an English ``X.md`` and a German ``X.de.md`` with the same
  heading structure and the language switch on line 1 (the guides: ``X.html`` and ``X.de.html``).
* No em dash and no en dash in the docs, in either language.

External links (``http://``, ``https://``, ``mailto:``) are never fetched.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".claude"}

INLINE = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*(<[^>]+>|[^)\s]+)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
REFDEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(<[^>]+>|\S+)")
HTML_SRC = re.compile(r"<(?:img|a)\b[^>]*?\b(?:src|href)=[\"']([^\"']+)[\"']", re.IGNORECASE)
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
EXTERNAL = re.compile(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|//)")


def tracked_markdown() -> list[Path]:
    """The tracked ``*.md`` files (git), or every ``*.md`` below the root when git is not available."""
    try:
        out = subprocess.run(["git", "ls-files", "-z", "--", "*.md"], cwd=ROOT, capture_output=True, check=True).stdout
        files = [ROOT / p for p in out.decode("utf-8").split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        files = [p for p in ROOT.rglob("*.md") if not SKIP_DIRS & set(p.relative_to(ROOT).parts)]
    return sorted(p for p in files if p.is_file())


def text_without_code(text: str) -> list[tuple[int, str]]:
    """(line number, line) of the prose lines: fenced code removed, inline code spans blanked."""
    out, fence = [], None
    for n, line in enumerate(text.splitlines(), 1):
        m = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        out.append((n, re.sub(r"`[^`]*`", "``", line)))
    return out


def slug(heading: str) -> str:
    """GitHub's anchor of a heading: inline markup dropped, lower case, punctuation removed, spaces to hyphens."""
    h = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)        # links and images keep their text
    h = re.sub(r"[`*_~]", "", h) if "`" in h or "*" in h else h
    h = h.strip().lower()
    h = re.sub(r"[^\w\- ]", "", h)                                 # \w keeps letters, digits, underscore (unicode aware)
    return h.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    seen: dict[str, int] = {}
    out: set[str] = set()
    for _, line in text_without_code(path.read_text("utf-8")):
        m = HEADING.match(line)
        if not m:
            continue
        s = slug(m.group(2))
        n = seen.get(s, 0)
        seen[s] = n + 1
        out.add(s if n == 0 else f"{s}-{n}")
    return out


def links(path: Path) -> list[tuple[int, str]]:
    out = []
    for n, line in text_without_code(path.read_text("utf-8")):
        found = [m.group(1) for m in INLINE.finditer(line)] + HTML_SRC.findall(line)
        m = REFDEF.match(line)
        if m:
            found.append(m.group(1))
        out.extend((n, t.strip("<>")) for t in found)
    return out


def check(path: Path, target: str, cache: dict[Path, set[str]]) -> str | None:
    """None when the link is fine, else the reason it is not."""
    if not target or EXTERNAL.match(target):
        return None
    ref, _, frag = target.partition("#")
    ref = unquote(ref.partition("?")[0])
    dest = path if not ref else (ROOT / ref.lstrip("/") if ref.startswith("/") else path.parent / ref)
    try:
        dest = dest.resolve()
        dest.relative_to(ROOT)
    except ValueError:
        return "points outside the repository"
    if not dest.exists():
        return "target does not exist"
    if frag and dest.is_file() and dest.suffix == ".md":
        if dest not in cache:
            cache[dest] = anchors(dest)
        if unquote(frag).lower() not in cache[dest]:
            return f"no heading for #{frag} in {dest.relative_to(ROOT)}"
    return None


def test_relative_links_and_images_resolve():
    cache: dict[Path, set[str]] = {}
    bad = []
    files = tracked_markdown()
    assert files, "no tracked Markdown files found"
    for path in files:
        for line, target in links(path):
            why = check(path, target, cache)
            if why:
                bad.append(f"{path.relative_to(ROOT)}:{line}: ({target}) {why}")
    assert not bad, "broken links:\n" + "\n".join(bad)


def test_every_doc_is_in_the_docs_index():
    index = ROOT / "docs" / "README.md"
    assert index.is_file(), "docs/README.md (the index) is missing"
    linked = set()
    for _, target in links(index):
        if not EXTERNAL.match(target):
            linked.add((index.parent / unquote(target.partition("#")[0])).resolve())
    missing = [p.name for p in sorted((ROOT / "docs").glob("*.md")) if p != index and p.resolve() not in linked]
    assert not missing, f"docs/README.md does not list: {', '.join(missing)}"


@pytest.mark.parametrize("target,ok", [
    ("https://example.com/x", True), ("mailto:a@b.c", True), ("#nowhere-at-all-xyz", False),
    ("README.md", True), ("no/such/file.md", False), ("docs/README.md#documentation-index", True),
    ("docs/README.md#no-such-heading", False),
])
def test_checker_itself(target, ok):
    """The checker flags what it should: a missing file, a missing heading, and leaves external links alone."""
    assert (check(ROOT / "README.md", target, {}) is None) is ok


def test_slug_rules():
    assert slug("Quick install") == "quick-install"
    assert slug("Credits (fishbach)") == "credits-fishbach"
    assert slug("`install.sh`, `kiosk.sh`") == "installsh-kiosksh"
    assert slug("1. Flash the SD card") == "1-flash-the-sd-card"


# ---- bilingual docs, guides, dashes -----------------------------------------------------------------------------------

DOCS = ROOT / "docs"
GUIDES = ("zeitnehmer", "punktrichter")
TWINS = ("README", "INSTALL", "UPDATING", "CONNECTING", "SCREENS", "API", "SOUND", "LIGHTS", "SIGNAL-ASSISTANT",
         "NOTFALL", "ARCHITECTURE", "TEST-AM-PI", "TESTPLAN")
DASHES = ("\u2014", "\u2013")   # em dash, en dash


def heading_levels(path: Path) -> list[int]:
    return [len(m.group(1)) for _, line in text_without_code(path.read_text("utf-8")) if (m := HEADING.match(line))]


@pytest.mark.parametrize("name", TWINS)
def test_markdown_twin_has_same_structure_and_switch(name):
    en, de = DOCS / f"{name}.md", DOCS / f"{name}.de.md"
    assert en.is_file() and de.is_file(), f"{name}: needs both {en.name} and {de.name}"
    assert en.read_text("utf-8").splitlines()[0] == f"English | [Deutsch]({name}.de.md)"
    assert de.read_text("utf-8").splitlines()[0] == f"[English]({name}.md) | Deutsch"
    assert heading_levels(en) == heading_levels(de), f"{name}: the German and English headings differ in number or level"


@pytest.mark.parametrize("name", GUIDES)
def test_guide_twin_has_switch(name):
    en = (DOCS / "guides" / f"{name}.html").read_text("utf-8")
    de = (DOCS / "guides" / f"{name}.de.html").read_text("utf-8")
    assert f'href="{name}.de.html"' in en and 'lang="en"' in en
    assert f'href="{name}.html"' in de and 'lang="de"' in de


def test_guide_links_resolve():
    bad = []
    for path in sorted((DOCS / "guides").glob("*.html")):
        for target in HTML_SRC.findall(path.read_text("utf-8")):
            why = check(path, target, {})
            if why:
                bad.append(f"{path.relative_to(ROOT)}: ({target}) {why}")
    assert not bad, "broken guide links:\n" + "\n".join(bad)


def test_no_em_or_en_dashes_in_docs():
    files = [*DOCS.glob("*.md"), *(DOCS / "guides").glob("*.html"), *DOCS.glob("*.svg"), ROOT / "CONTRIBUTING.md"]
    bad = [f"{p.relative_to(ROOT)}:{n}" for p in sorted(files) for n, line in enumerate(p.read_text("utf-8").splitlines(), 1)
           if any(d in line for d in DASHES)]
    assert not bad, "em or en dash found at:\n" + "\n".join(bad)
