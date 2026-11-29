"""Versioned asset URLs of the panel and trainer pages (#103).

Before #103 the panel modules were served without ``Cache-Control``, so Chromium keeps them heuristically fresh (10 % of their
age since Last-Modified: hours to weeks). An update then loads the new panel.html with the old cached app.js and modules, and
neither a reload nor a browser restart helps. The pages are therefore served with their asset URLs rewritten under a per-build
prefix that mirrors the web dir:

    /panel/app.js      ->  /panel/v/<build>/panel/app.js
    (core.js: ../i18n/de.json resolves to /panel/v/<build>/i18n/de.json)

Every module import is relative, so every module, stylesheet and translation of a new build has a URL no cache has seen. The
prefix lives inside the ``/panel/`` mount, so the trainer allowlist ("GET /panel/*") covers it without a new rule.

The build id is a hash of the files under ``panel/`` and ``i18n/``, taken once at startup. It does not prove the content of a
later request (files can change under a running server: a deploy that copies before it restarts, a developer's edit), so the
versioned files keep ``no-cache`` (ETag revalidation, a 304 on the LAN) rather than a long ``max-age``, and any well-formed id is
served the current files: a page loaded before an update still gets its lazy imports (player.js, mock.js) after the restart.
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

TREES = ("panel", "i18n")                       # the web dir subtrees mirrored under /panel/v/<build>/
BUILD_RE = re.compile(r"[0-9a-f]{12}")
PREFIX = "/panel/v/"
# the home-screen icons (/panel/pwa/) keep their plain URL: the web app manifests name them so, and an icon is no code
_ASSET_ATTR = re.compile(r'(\s(?:href|src)=")/(panel|i18n)/(?!pwa/)')


def build_id(web_dir: str | Path) -> str:
    """12 hex chars over the relative path and content of every file in the mirrored trees (sorted: stable across machines)."""
    web_dir = Path(web_dir)
    digest = hashlib.sha256()
    for tree in TREES:
        root = web_dir / tree
        if not root.is_dir():
            continue
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            digest.update(path.relative_to(web_dir).as_posix().encode("utf-8") + b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()[:12]


def versioned_html(text: str, build: str) -> str:
    """``href="/panel/x"`` and ``src="/panel/x"`` (and /i18n/) of a page under the build prefix; links like ``href="/panel"``
    (no slash after it) and the icons under /panel/pwa/ stay."""
    return _ASSET_ATTR.sub(lambda m: f'{m.group(1)}{PREFIX}{build}/{m.group(2)}/', text)


class RevalidatedFiles(StaticFiles):
    """Static files that the browser revalidates on every load (``no-cache``: ETag/Last-Modified answer 304, cheap), so an
    update never leaves a cached old app.js next to a new panel.html (#103)."""

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


class PanelFiles(RevalidatedFiles):
    """The ``/panel/`` mount: the panel files, and under ``v/<build>/panel/`` and ``v/<build>/i18n/`` the same panel and i18n
    files (module docstring). Anything else under ``v/`` is 404; each tree keeps StaticFiles' own traversal check."""

    def __init__(self, *, web_dir: str | Path) -> None:
        web_dir = Path(web_dir)
        super().__init__(directory=web_dir / "panel")
        self.trees = {t: RevalidatedFiles(directory=web_dir / t, check_dir=False) for t in TREES}

    async def get_response(self, path: str, scope):
        parts = path.split(os.sep, 3)
        if parts[0] != "v":
            return await super().get_response(path, scope)
        if len(parts) == 4 and BUILD_RE.fullmatch(parts[1]) and parts[2] in self.trees and parts[3]:
            return await self.trees[parts[2]].get_response(parts[3], scope)
        raise HTTPException(status_code=404)
