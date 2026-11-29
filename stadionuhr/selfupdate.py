"""Release numbers and the release source of the self-update (issue #76).

* The installed release is the version file ``stadionuhr/VERSION`` (``1.1``), written by ``scripts/release.py`` in
  the release commit, read by ``stadionuhr/__init__.py`` as ``__version__``.
* Release numbers are ``vX.Y``: the first is ``v1.1``, each release bumps the minor number, ``--major`` gives
  ``v(X+1).0`` (``next_release``).
* The newest release comes from the GitHub releases API (``/repos/<owner>/<repo>/releases/latest``, no token: the
  repository is public). Which repository: the GitHub URL in the root-owned ``/etc/stadionuhr/update.conf`` (the
  remote root installs from, so check and install always talk about the same repository), else the environment
  variable ``STADIONUHR_RELEASE_REPO`` (``owner/repo``), else ``DEFAULT_REPO``.

This module only reads: it never writes the target, starts a unit or runs git. The install path and its security
boundary are unchanged (``stadionuhr/updater.py``, ``deploy/update.sh``): root re-checks the tag against the remote
in its own config before anything is installed, so a forged answer here can at worst offer an update that root
then refuses (``not_published``).

Every HTTP request goes through an injectable ``fetch(url, headers, timeout) -> HttpResult`` that never raises;
the tests replace it and never reach the network (tests/conftest.py blocks ``default_fetch``).
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

DEFAULT_REPO = "matthiaseinig/digital-annax-scoreboard"
REPO_ENV = "STADIONUHR_RELEASE_REPO"
ROOT_CONF = Path("/etc/stadionuhr/update.conf")
VERSION_FILE = Path(__file__).resolve().parent / "VERSION"
API_BASE = "https://api.github.com"
API_TIMEOUT_S = 15
MAX_BODY = 1_000_000
NOTES_MAX = 4000
UNKNOWN_VERSION = "0+unknown"

# Every pattern ends in \Z, not $: "$" also matches before a final newline ("v1.2\n"). Number parts have 1 to 4
# digits: int() of a longer one is slow, and above 4300 digits it raises (a tag "v" plus 5000 digits).
SLUG_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}\Z")
GITHUB_URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?\Z")
# A tag the installer accepts. deploy/update.sh checks a looser pattern as root (v plus digits and dots, any length);
# every tag this accepts passes that one, so the root check is the last line of defence, not a second policy.
RELEASE_REF_RE = re.compile(r"^v\d{1,4}(?:\.\d{1,4}){1,3}\Z")
# A tag that counts for the numbering: vX.Y (a vX.Y.Z counts with its first two numbers).
NUMBERED_TAG_RE = re.compile(r"^v(\d{1,4})\.(\d{1,4})(?:\.\d{1,4}){0,2}\Z")
VERSION_RE = re.compile(r"^v?(\d{1,4}(?:\.\d{1,4}){0,3})\Z")
VERSION_FILE_RE = re.compile(r"^\d{1,4}(?:\.\d{1,4}){1,3}\Z")
SHA_RE = re.compile(r"^[0-9a-f]{40}\Z")
FIRST_RELEASE = (1, 1)


# ---- version numbers ----------------------------------------------------------------------------------------------
def parse_version(text: object) -> tuple[int, ...] | None:
    """``"v1.2"``, ``"1.2"`` or ``"0.3.0"`` -> ``(1, 2)`` / ``(0, 3)``, trailing zeros dropped so 1.1 == 1.1.0.
    Anything else (``"main"``, ``"0+unknown"``, None) -> None."""
    if not isinstance(text, str):
        return None
    m = VERSION_RE.match(text.strip())
    if not m:
        return None
    parts = [int(x) for x in m.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def compare_versions(a: object, b: object) -> int | None:
    """-1, 0 or 1 like ``a <=> b``; None when either is not a version number."""
    pa, pb = parse_version(a), parse_version(b)
    if pa is None or pb is None:
        return None
    return (pa > pb) - (pa < pb)


def next_release(tags: list[str] | tuple[str, ...], major: bool = False) -> str:
    """The next release tag after the existing ``tags``: ``v1.1`` when there is none (or only older ones), else the
    minor number of the highest ``vX.Y`` plus one, or ``v(X+1).0`` with ``major``."""
    nums = [(int(m.group(1)), int(m.group(2))) for t in tags if (m := NUMBERED_TAG_RE.match(t.strip()))]
    if not nums:
        return "v%d.%d" % FIRST_RELEASE
    x, y = max(nums)
    nxt = (x + 1, 0) if major else (x, y + 1)
    nxt = max(nxt, FIRST_RELEASE)
    return f"v{nxt[0]}.{nxt[1]}"


def latest_numbered_tag(tags: list[str] | tuple[str, ...]) -> str | None:
    """The highest numbered tag (the previous release), or None."""
    best: tuple[tuple[int, ...], str] | None = None
    for t in tags:
        t = t.strip()
        if NUMBERED_TAG_RE.match(t):
            key = tuple(int(x) for x in t[1:].split("."))
            if best is None or key > best[0]:
                best = (key, t)
    return best[1] if best else None


def read_version_file(path: Path | str = VERSION_FILE) -> str:
    """The installed release number from the version file, ``UNKNOWN_VERSION`` when it is missing or not a number."""
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return UNKNOWN_VERSION
    return text if VERSION_FILE_RE.match(text) else UNKNOWN_VERSION


# ---- which repository -----------------------------------------------------------------------------------------------
def slug_from_url(url: object) -> str | None:
    """``https://github.com/owner/repo(.git)`` -> ``owner/repo``; any other URL (a mirror, a local path) -> None."""
    if not isinstance(url, str):
        return None
    m = GITHUB_URL_RE.match(url.strip())
    if not m or not SLUG_RE.match(m.group(1)):
        return None
    return m.group(1)


def conf_remote_url(path: Path | str = ROOT_CONF) -> str | None:
    """REMOTE_URL from the root-owned update config (world-readable, written by deploy/install-units.sh)."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        k, _, v = line.partition("=")
        if k.strip() == "REMOTE_URL" and v.strip():
            return v.strip()
    return None


def release_repo(conf: Path | str = ROOT_CONF, env: Mapping[str, str] | None = None) -> tuple[str | None, str]:
    """(``owner/repo`` or None, where it came from: ``conf``, ``env``, ``default`` or ``conf_not_github``).

    A config that names a non-GitHub remote wins too (None): root installs from there, so asking GitHub about another
    repository would only offer versions root refuses. The caller then falls back to ``git ls-remote``."""
    env = os.environ if env is None else env
    url = conf_remote_url(conf)
    if url is not None:
        slug = slug_from_url(url)
        return (slug, "conf") if slug else (None, "conf_not_github")
    override = (env.get(REPO_ENV) or "").strip()
    if override and SLUG_RE.match(override):
        return override, "env"
    return DEFAULT_REPO, "default"


# ---- GitHub releases API --------------------------------------------------------------------------------------------
@dataclass
class HttpResult:
    status: int            # 0: no answer (network, timeout)
    body: bytes = b""
    error: str | None = None


Fetch = Callable[[str, Mapping[str, str], float], HttpResult]


def http_get(url: str, headers: Mapping[str, str], timeout: float) -> HttpResult:
    """GET ``url`` (only the GitHub API). Never raises; no token, no cookies."""
    if not url.startswith(API_BASE + "/"):
        return HttpResult(0, b"", "refused url")
    req = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 - fixed https host
            body = r.read(MAX_BODY + 1)
            if len(body) > MAX_BODY:
                return HttpResult(0, b"", "answer too large")
            return HttpResult(int(r.status), body)
    except urllib.error.HTTPError as e:
        return HttpResult(int(e.code), b"", f"http {e.code}")
    except (urllib.error.URLError, OSError, ValueError) as e:   # socket.timeout is an OSError
        return HttpResult(0, b"", str(e) or type(e).__name__)


# The fetch the updater uses by default (tests/conftest.py replaces this name, ``http_get`` stays reachable).
default_fetch: Fetch = http_get


def _headers(accept: str) -> dict[str, str]:
    return {"Accept": accept, "User-Agent": "StadionUhr-updater", "X-GitHub-Api-Version": "2022-11-28"}


class ReleaseUnavailable(Exception):
    """No usable release from the API. ``code``: no_release (404), rate_limited, network, bad_answer."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _status_code(res: HttpResult) -> str:
    if res.status == 0:
        return "network"
    if res.status == 404:
        return "no_release"
    if res.status in (403, 429):
        return "rate_limited"
    return "bad_answer"


def parse_release(data: object) -> dict:
    """The fields the Admin page shows, validated. Raises ReleaseUnavailable("bad_answer")."""
    if not isinstance(data, dict):
        raise ReleaseUnavailable("bad_answer")
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not RELEASE_REF_RE.match(tag) or data.get("draft") or data.get("prerelease"):
        raise ReleaseUnavailable("bad_answer")
    url = data.get("html_url")
    name = data.get("name")
    published = data.get("published_at")
    body = data.get("body")
    return {
        "ref": tag,
        "name": name.strip()[:120] if isinstance(name, str) and name.strip() else tag,
        "url": url if isinstance(url, str) and url.startswith("https://github.com/") and len(url) < 500 else None,
        "published_at": published[:40] if isinstance(published, str) else None,
        "notes": body[:NOTES_MAX] if isinstance(body, str) else "",
    }


def latest_release(slug: str, fetch: Fetch, timeout: float = API_TIMEOUT_S) -> dict:
    """The newest published release of ``slug`` with the commit its tag points to:
    ``{ref, kind: "release", sha, commit, name, url, published_at, notes}``. Raises ReleaseUnavailable."""
    if not SLUG_RE.match(slug):
        raise ReleaseUnavailable("bad_answer")
    res = fetch(f"{API_BASE}/repos/{slug}/releases/latest", _headers("application/vnd.github+json"), timeout)
    if res.status != 200:
        raise ReleaseUnavailable(_status_code(res))
    try:
        info = parse_release(json.loads(res.body.decode("utf-8")))
    except (ValueError, UnicodeDecodeError, RecursionError) as e:   # deeply nested JSON: RecursionError
        raise ReleaseUnavailable("bad_answer") from e
    # The tag is validated (vX.Y...), so it is safe in the path. The sha media type answers the commit an
    # annotated tag points to, as 40 hex characters.
    res = fetch(f"{API_BASE}/repos/{slug}/commits/{info['ref']}", _headers("application/vnd.github.sha"), timeout)
    if res.status != 200:
        raise ReleaseUnavailable(_status_code(res))
    sha = res.body.decode("ascii", errors="replace").strip()
    if not SHA_RE.match(sha):
        raise ReleaseUnavailable("bad_answer")
    return {"ref": info["ref"], "kind": "release", "sha": sha, "commit": sha[:7], "name": info["name"],
            "url": info["url"], "published_at": info["published_at"], "notes": info["notes"]}
