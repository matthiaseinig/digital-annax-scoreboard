"""Update from GitHub: find the newest version, remember it, start the installer unit.

The version source is the newest published GitHub release of the configured repository (``selfupdate.py``: the
releases API, no token). Without a usable release (no release yet, a private repository, the API not reachable, a
non-GitHub remote) it is the newest ``v<major>.<minor>[.<patch>...]`` tag on the remote, else ``origin/main``, asked
with one ``git ls-remote`` (plus one local ``merge-base``). Nothing is downloaded. It runs from a systemd
timer (``stadionuhr-update-check.timer``: 90 s after boot, then every 6 h) and on demand from the admin page or
``stadionuhr update --check``. There is no push channel from GitHub to a Pi in a sports hall, and a tighter loop
would only cost battery of the hall router and noise in the remote's logs, so the clock is the only trigger.
Nothing is ever installed automatically.

The install itself runs in ``stadionuhr-update.service`` (root, oneshot, ``deploy/update.sh``), so the server can
restart itself. This module only writes the target file and starts that unit.

Every external command goes through an injectable runner ``run(args, timeout) -> Result``, so tests assert the
exact argument lists and never touch git, systemctl or the network.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import __version__, selfupdate

REPO_ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = REPO_ROOT / "data" / "update"
UNIT = "stadionuhr-update.service"
REMOTE = "origin"
GIT_TIMEOUT_S = 30
LOCAL_TIMEOUT_S = 10
# \Z, not $ ("v1.2\n" is no tag); number parts 1 to 4 digits (int() of a 5000-digit part raises).
TAG_RE = re.compile(r"^v(\d{1,4}(?:\.\d{1,4}){1,3})\Z")
SHA_RE = re.compile(r"^[0-9a-f]{40}\Z")
RUNNING_STATES = frozenset({"activating", "active", "deactivating", "reloading"})
LOG_TAIL_LINES = 60

ERROR_TEXT = {
    "auth": "Repository nicht erreichbar oder Anmeldung verlangt. Update nicht möglich.",
    "network": "Keine Internetverbindung zu GitHub.",
    "timeout": "GitHub antwortet nicht (Zeitüberschreitung).",
    "git": "Git ist fehlgeschlagen.",
    "no_git": "Git ist nicht installiert oder dies ist kein Git-Ordner.",
}
REFUSAL_TEXT = {
    "clock_running": "Die Spieluhr läuft. Update erst nach dem Spiel starten.",
    "no_update": "Kein Update verfügbar. Zuerst prüfen.",
    "game_on_board": "Ein Spiel ist auf der Tafel. Update erst nach dem Spielende.",
    "already_running": "Ein Update läuft bereits.",
    "start_failed": "Der Update-Dienst konnte nicht gestartet werden.",
    "server_unreachable": "Der StadionUhr-Dienst antwortet nicht, ob die Spieluhr läuft. Update nicht gestartet "
                          "(erzwingen mit: stadionuhr update --force).",
}


@dataclass
class Result:
    returncode: int
    stdout: str = ""
    stderr: str = ""


Runner = Callable[[list[str], float], Result]


class UpdateRefused(Exception):
    def __init__(self, code: str):
        super().__init__(REFUSAL_TEXT.get(code, code))
        self.code = code


def default_run(args: list[str], timeout: float) -> Result:
    """Run a command without a shell and without any credential prompt. Never raises."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="/bin/true", LC_ALL="C")
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env, check=False)
    except subprocess.TimeoutExpired:
        return Result(124, "", "timeout")
    except FileNotFoundError:
        return Result(127, "", "not found")
    except OSError as e:
        return Result(126, "", str(e))
    return Result(p.returncode, p.stdout, p.stderr)


def classify_git_error(res: Result) -> str:
    err = (res.stderr or "").lower()
    if res.returncode == 124:
        return "timeout"
    if res.returncode == 127:
        return "no_git"
    if any(s in err for s in ("terminal prompts disabled", "authentication failed", "could not read username",
                              "repository not found", "returned error: 401", "returned error: 403",
                              "returned error: 404", "invalid username or password")):
        return "auth"
    if any(s in err for s in ("could not resolve host", "network is unreachable", "failed to connect",
                              "connection timed out", "connection refused", "unable to access", "temporary failure")):
        return "network"
    if "not a git repository" in err:
        return "no_git"
    return "git"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, RecursionError):   # RecursionError: deeply nested JSON
        return {}


def parse_latest(tags_out: str, main_out: str = "") -> dict | None:
    """Newest ``v*`` tag from ``ls-remote --tags`` output, else origin/main from ``ls-remote`` output."""
    best: tuple[tuple[int, ...], str, str] | None = None
    shas: dict[str, str] = {}
    for line in tags_out.splitlines():
        sha, _, ref = line.partition("\t")
        if not SHA_RE.match(sha) or not ref.startswith("refs/tags/"):
            continue
        name = ref[len("refs/tags/"):]
        peeled = name.endswith("^{}")
        name = name.removesuffix("^{}")
        if not TAG_RE.match(name):
            continue
        if peeled or name not in shas:   # the peeled line is the commit of an annotated tag
            shas[name] = sha
    for name, sha in shas.items():
        key = tuple(int(x) for x in TAG_RE.match(name).group(1).split("."))
        if best is None or key > best[0]:
            best = (key, name, sha)
    if best:
        return {"ref": best[1], "kind": "tag", "sha": best[2], "commit": best[2][:7]}
    for line in main_out.splitlines():
        sha, _, ref = line.partition("\t")
        if SHA_RE.match(sha) and ref == "refs/heads/main":
            return {"ref": "main", "kind": "branch", "sha": sha, "commit": sha[:7]}
    return None


class Updater:
    def __init__(self, repo: Path | str = REPO_ROOT, state_dir: Path | str | None = None, run: Runner = default_run,
                 clock: Callable[[], float] = time.time, version: str = __version__,
                 fetch: selfupdate.Fetch | None = None,
                 release_repo: Callable[[], tuple[str | None, str]] = selfupdate.release_repo):
        """``fetch``: HTTP GET for the releases API (None: ``selfupdate.default_fetch``, looked up at call time so
        the test guard in tests/conftest.py applies). ``release_repo``: which GitHub repository to ask."""
        self.repo = Path(repo)
        self.state_dir = Path(state_dir) if state_dir is not None else self.repo / "data" / "update"
        self.run = run
        self.clock = clock
        self.version = version
        self.fetch = fetch
        self.release_repo = release_repo
        self._current: tuple[float, str | None] = (0.0, None)

    # ---- files -----------------------------------------------------------
    @property
    def check_file(self) -> Path:
        return self.state_dir / "check.json"

    @property
    def target_file(self) -> Path:
        return self.state_dir / "target"

    @property
    def status_file(self) -> Path:
        return self.state_dir / "status.json"

    @property
    def log_file(self) -> Path:
        return self.state_dir / "update.log"

    # ---- current version -------------------------------------------------
    def _git(self, *args: str, timeout: float = LOCAL_TIMEOUT_S) -> Result:
        return self.run(["git", "-C", str(self.repo), *args], timeout)

    def head(self) -> str | None:
        """Full sha of the running checkout, cached for a minute (the process restarts after an update)."""
        now = self.clock()
        if self._current[1] is not None and now - self._current[0] < 60:
            return self._current[1]
        res = self._git("rev-parse", "HEAD")
        sha = res.stdout.strip() if res.returncode == 0 and SHA_RE.match(res.stdout.strip()) else None
        self._current = (now, sha)
        return sha

    def current(self) -> dict:
        sha = self.head()
        return {"version": self.version, "commit": sha[:7] if sha else None}

    # ---- check -----------------------------------------------------------
    def _contains(self, sha: str) -> bool:
        """True if HEAD already has the commit (equal or ahead). An unknown object counts as not contained."""
        return self._git("merge-base", "--is-ancestor", sha, "HEAD").returncode == 0

    def _release(self) -> tuple[dict | None, str | None, str | None]:
        """(latest release or None, repository asked, why there is none). Never raises."""
        slug, _origin = self.release_repo()
        if not slug:
            return None, None, "no_github_repo"
        fetch = self.fetch or selfupdate.default_fetch
        try:
            return selfupdate.latest_release(slug, fetch), slug, None
        except selfupdate.ReleaseUnavailable as e:
            return None, slug, e.code

    def check(self) -> dict:
        """Ask GitHub for the newest release (else the remote's tags), remember the answer in check.json and return
        the snapshot."""
        latest, slug, why = self._release()
        record: dict = {"checked_at": self.clock(), "latest": latest, "error": None, "source": "release",
                        "repo": slug, "release_error": why}
        if latest is None:
            record["source"] = "git"
            self._check_git(record)
        try:
            _atomic_write(self.check_file, json.dumps(record))
        except OSError:
            pass   # a read-only data folder must not break the check itself
        return self._snapshot(record)

    def _check_git(self, record: dict) -> None:
        """The newest v* tag on the remote, else origin/main (the source before releases existed)."""
        tags = self._git("ls-remote", "--tags", REMOTE, "refs/tags/v*", timeout=GIT_TIMEOUT_S)
        if tags.returncode != 0:
            record["error"] = classify_git_error(tags)
        else:
            main_out = ""
            if parse_latest(tags.stdout) is None:
                main = self._git("ls-remote", REMOTE, "refs/heads/main", timeout=GIT_TIMEOUT_S)
                if main.returncode != 0:
                    record["error"] = classify_git_error(main)
                main_out = main.stdout if main.returncode == 0 else ""
            latest = parse_latest(tags.stdout, main_out)
            if record["error"] is None and latest is None:
                record["error"] = "git"
            record["latest"] = latest

    def snapshot(self) -> dict:
        """The stored answer, no network. ``available`` is recomputed when the checkout moved since the check."""
        return self._snapshot(_read_json(self.check_file))

    def _snapshot(self, record: dict) -> dict:
        latest = record.get("latest") if isinstance(record.get("latest"), dict) else None
        available = bool(latest) and not self._contains(str(latest.get("sha", "")))
        if available and selfupdate.compare_versions(self.version, latest.get("ref")) == 1:
            available = False   # never offer an older release than the installed one (a downgrade)
        return {"available": available, "current": self.current(), "latest": latest,
                "checked_at": record.get("checked_at"), "error": record.get("error"),
                "source": record.get("source"), "repo": record.get("repo")}

    # ---- install ---------------------------------------------------------
    def unit_state(self) -> str:
        res = self.run(["systemctl", "show", "--property=ActiveState", "--value", UNIT], LOCAL_TIMEOUT_S)
        return res.stdout.strip() if res.returncode == 0 else "unknown"

    def install_running(self) -> bool:
        return self.unit_state() in RUNNING_STATES

    def start_install(self, clock_running: bool, prepare: Callable[[dict], None] | None = None,
                      game_on_board: bool = False) -> dict:
        """Refuse while the game clock runs or a game is on the board, then hand the stored target to the installer
        unit. ``prepare(latest)`` runs after every refusal and before the unit starts (the server writes its resume
        marker there)."""
        if clock_running:
            raise UpdateRefused("clock_running")
        if game_on_board:
            raise UpdateRefused("game_on_board")
        if self.install_running():
            raise UpdateRefused("already_running")
        snap = self.snapshot()
        latest = snap["latest"]
        if not snap["available"] or not latest or not SHA_RE.match(str(latest.get("sha", ""))):
            raise UpdateRefused("no_update")
        _atomic_write(self.target_file, f"{latest['sha']} {latest['ref']}\n")
        if prepare is not None:
            prepare(latest)
        res = self.run(["systemctl", "start", "--no-block", UNIT], LOCAL_TIMEOUT_S)
        if res.returncode != 0:
            raise UpdateRefused("start_failed")
        return {"started": True, "target": latest}

    def status(self) -> dict:
        """Result of the last install (status.json written by update.sh) plus the log tail."""
        st = _read_json(self.status_file)
        try:
            lines = self.log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-LOG_TAIL_LINES:]
        except OSError:
            lines = []
        return {"result": st or None, "log": lines, "installing": self.install_running()}


def clock_running_via_http(port: int = 8080, timeout: float = 2.0) -> bool | None:
    """Ask the local server whether the game clock runs. ``None``: the server did not answer (or answered something
    that is not a state), so nobody can say. Callers fail closed on ``None`` (see ``stadionuhr update --force``)."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/api/state", timeout=timeout) as r:   # noqa: S310 - loopback
            clock = json.load(r).get("clock")
            if not isinstance(clock, dict) or not isinstance(clock.get("running"), bool):
                return None
            return clock["running"]
    except (OSError, ValueError, AttributeError):
        return None


def board_via_http(port: int = 8080, timeout: float = 2.0) -> dict | None:
    """Ask the local server about the board: ``{"clock_running": bool, "game_on_board": bool}`` from GET /api/state.
    ``game_on_board`` here is the server's ``update_blocked`` (a finished game does not block an update), or for an older
    server the old ``game_on_board`` field.
    ``None``: no answer, or an answer without both facts, so nobody can say. Callers fail closed on ``None``."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/api/state", timeout=timeout) as r:   # noqa: S310 - loopback
            st = json.load(r)
    except (OSError, ValueError, RecursionError):
        return None
    clock = st.get("clock") if isinstance(st, dict) else None
    on_board = None
    if isinstance(st, dict):
        on_board = st.get("update_blocked")
        if not isinstance(on_board, bool):
            on_board = st.get("game_on_board")   # an older server (v1.5) has only this field: the stricter answer
    if not isinstance(clock, dict) or not isinstance(clock.get("running"), bool) or not isinstance(on_board, bool):
        return None
    return {"clock_running": clock["running"], "game_on_board": on_board}
