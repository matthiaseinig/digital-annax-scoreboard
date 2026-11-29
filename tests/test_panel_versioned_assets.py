"""Versioned asset URLs (#103, stadionuhr/web_assets.py): /panel and /trainer reference their modules, stylesheets and (through
core.js) translations under /panel/v/<build>/, so a browser that still holds an old app.js under /panel/app.js (main served it
without Cache-Control: heuristically fresh for hours to weeks) never runs it next to a new panel.html."""
import re
from pathlib import Path
from urllib.parse import urljoin

import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import WEB, create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.web_assets import build_id, versioned_html

BUILD = build_id(WEB)


@pytest.fixture()
def client(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        yield c


def test_build_id_is_twelve_hex_and_follows_the_content(tmp_path):
    assert re.fullmatch(r"[0-9a-f]{12}", BUILD)
    (tmp_path / "panel").mkdir()
    (tmp_path / "i18n").mkdir()
    (tmp_path / "panel" / "app.js").write_text("one")
    (tmp_path / "i18n" / "de.json").write_text("{}")
    first = build_id(tmp_path)
    assert build_id(tmp_path) == first                       # stable
    (tmp_path / "panel" / "app.js").write_text("two")
    assert build_id(tmp_path) != first                       # a changed module: a new prefix
    (tmp_path / "panel" / "app.js").write_text("one")
    assert build_id(tmp_path) == first
    (tmp_path / "i18n" / "de.json").write_text('{"a": 1}')
    assert build_id(tmp_path) != first                       # a changed translation too
    (tmp_path / "panel.html").write_text("x")                # outside the mirrored trees: no effect
    (tmp_path / "i18n" / "de.json").write_text("{}")
    assert build_id(tmp_path) == first


def test_versioned_html_rewrites_asset_urls_only():
    html = ('<link rel="stylesheet" href="/panel/panel.css"><script type="module" src="/panel/app.js"></script>'
            '<a href="/panel">x</a><a href="/panel#game">y</a><link rel="manifest" href="/eismeister/manifest.webmanifest">'
            '<img src="/api/logo"><link rel="apple-touch-icon" href="/panel/pwa/apple-touch-icon.png">')
    out = versioned_html(html, "0123456789ab")
    assert 'href="/panel/v/0123456789ab/panel/panel.css"' in out
    assert 'src="/panel/v/0123456789ab/panel/app.js"' in out
    for kept in ('href="/panel">', 'href="/panel#game"', 'href="/eismeister/manifest.webmanifest"', 'src="/api/logo"',
                 'href="/panel/pwa/apple-touch-icon.png"'):
        assert kept in out


@pytest.mark.parametrize("page", ["/panel", "/panel?kiosk=1"])
def test_panel_page_loads_every_module_and_stylesheet_under_the_build(client, page):
    r = client.get(page)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    assert f'src="/panel/v/{BUILD}/panel/app.js"' in r.text
    for css in ("panel.css", "teampicker.css", "hall.css", "ho-ext.css"):
        assert f'href="/panel/v/{BUILD}/panel/{css}"' in r.text
    assert not re.search(r'(?:src|href)="/panel/(?!v/|pwa/)', r.text), "an unversioned asset URL is left in /panel"
    assert 'href="/panel/pwa/apple-touch-icon.png"' in r.text            # icons keep the URL the manifest names


def test_versioned_module_is_the_same_file_and_revalidates(client):
    plain = client.get("/panel/app.js")
    r = client.get(f"/panel/v/{BUILD}/panel/app.js")
    assert r.status_code == 200 and r.content == plain.content
    assert r.headers["cache-control"] == "no-cache"
    assert "javascript" in r.headers["content-type"]
    assert client.get(f"/panel/v/{BUILD}/panel/app.js", headers={"If-None-Match": r.headers["etag"]}).status_code == 304


def test_every_module_import_is_relative_so_it_inherits_the_prefix():
    """An absolute '/panel/x.js' import would load the unversioned (possibly stale) copy next to the versioned ones."""
    # import 'x'; import ... from 'x'; export ... from 'x' (also multi-line)
    static = re.compile(r"""^\s*(?:import\s*|(?:import|export)\b[^'"`;]*?\bfrom\s*)(['"])([^'"]+)\1""", re.M)
    dynamic = re.compile(r"""\bimport\(\s*(['"`])([^'"`]+)\1""")
    bad, seen = [], 0
    for js in sorted((WEB / "panel").rglob("*.js")):
        src = js.read_text("utf-8")
        for m in [*static.finditer(src), *dynamic.finditer(src)]:
            seen += 1
            if not m.group(2).startswith("./"):
                bad.append(f"{js.name}: {m.group(2)}")
    assert seen > 100                                        # the scan does find the imports
    assert not bad, bad
    for css in sorted((WEB / "panel").rglob("*.css")):
        assert not re.search(r"url\(\s*['\"]?/", css.read_text("utf-8")), f"{css.name}: absolute url()"


def test_core_js_translations_resolve_under_the_build(client):
    core = (WEB / "panel" / "core.js").read_text("utf-8")
    assert "new URL(`../i18n/${code}.json`, import.meta.url)" in core
    url = urljoin(f"/panel/v/{BUILD}/panel/core.js", "../i18n/de.json")
    assert url == f"/panel/v/{BUILD}/i18n/de.json"
    r = client.get(url)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    assert r.json() == client.get("/i18n/de.json").json()


@pytest.mark.parametrize("path", [
    f"/panel/v/{BUILD}/panel/..%2F..%2Fserver.py",
    f"/panel/v/{BUILD}/panel/..%2F..%2F..%2Fpyproject.toml",
    f"/panel/v/{BUILD}/i18n/..%2Fpanel.html",
    f"/panel/v/{BUILD}/..%2Fserver.py",
    f"/panel/v/{BUILD}/%2e%2e/%2e%2e/server.py",
    f"/panel/v/{BUILD}/static/panel.html",       # only the panel and i18n trees are mirrored
    f"/panel/v/{BUILD}/panel.html",
    f"/panel/v/{BUILD}/panel/",
    f"/panel/v/{BUILD}/panel/fonts",
    f"/panel/v/{BUILD}/panel/nope.js",
    f"/panel/v/{BUILD}",
    "/panel/v/",
])
def test_traversal_and_unknown_paths_are_404(client, path):
    r = client.get(path)
    assert r.status_code == 404, (path, r.status_code)


@pytest.mark.parametrize("bad_id", ["nothexnothex", "ABCDEF012345", "0123456789a", "0123456789abc", "..", "v"])
def test_malformed_build_id_is_404(client, bad_id):
    assert client.get(f"/panel/v/{bad_id}/panel/app.js").status_code == 404


def test_a_well_formed_other_build_id_gets_the_current_files(client):
    """A page loaded before an update keeps its old prefix; its lazy imports (player.js, mock.js) after the restart get the
    current files (no-cache, so nothing stale is pinned under the old id) instead of a 404 that breaks the music player."""
    other = "000000000000" if BUILD != "000000000000" else "111111111111"
    r = client.get(f"/panel/v/{other}/panel/player.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    assert r.content == client.get("/panel/player.js").content


def test_post_to_a_versioned_path_is_refused(client):
    assert client.post(f"/panel/v/{BUILD}/panel/app.js").status_code in (403, 405)


def test_unversioned_paths_keep_working(client):
    """Old pages (and /static/panel.html) still load /panel/app.js and /i18n/de.json, revalidated."""
    for path in ("/panel/app.js", "/panel/core.js", "/i18n/de.json"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", path


def test_source_pages_keep_plain_urls():
    """The rewrite happens when the page is served; the files on disk keep the plain URLs (tests and /static read them)."""
    for page in ("panel.html", "trainer.html"):
        assert "/panel/v/" not in (WEB / page).read_text("utf-8")
    assert Path(WEB / "panel" / "v").exists() is False      # "v" is reserved for the prefix
