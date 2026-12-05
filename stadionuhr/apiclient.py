"""Command line client for the StadionUhr super admin API (docs/API.md). Standard library only.

    export STADIONUHR_URL=http://192.168.1.20:8080
    export STADIONUHR_TOKEN=su_...                 # created in Admin > API-Zugriff, shown once
    python -m stadionuhr.apiclient state           # or: stadionuhr-api state

Every command prints the JSON answer on stdout (exit code 0). An HTTP error prints ``HTTP <status>: <detail>`` on
stderr (exit code 1); a missing URL or token exits with 2. The token is sent in the Authorization header only and is
never printed: a token or URL that cannot go into a request exits with 2 and a fixed message (never the value).
Redirects are not followed (a 3xx is an HTTP error), so the Authorization header never reaches another host, and
proxy environment variables (``http_proxy``, ``all_proxy`` ...) are ignored: the request goes straight to
STADIONUHR_URL, the token never passes a proxy (the clock is on the local network; plain http would show it to one).
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import secrets
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

TIMEOUT_S = 330          # an upload may take the sound process up to 300 s
SOUND_ID = re.compile(r"^[0-9a-f]{32}$")
HEADER_SAFE = re.compile(r"[\x21-\x7e]+")        # visible ASCII: a token never needs more
BAD_HEADER_MESSAGE = ("STADIONUHR_TOKEN or STADIONUHR_URL cannot be used in a request "
                      "(characters that are not allowed in a header or URL)")


class ApiError(Exception):
    def __init__(self, status: int, detail: Any):
        super().__init__(f"HTTP {status}: {detail}")
        self.status, self.detail = status, detail


class HeaderError(Exception):
    """The request could not be built (a header or URL value is not allowed). Never carries the value."""

    def __init__(self):
        super().__init__(BAD_HEADER_MESSAGE)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is answered as an HTTP error: the Authorization header must never follow it to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def build_opener() -> urllib.request.OpenerDirector:
    """No redirects, no proxy (an empty ProxyHandler: the environment is never read)."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


class Client:
    _opener: urllib.request.OpenerDirector | None = None      # tests may put a fake here; else build_opener()

    def __init__(self, base: str, token: str, timeout: float = TIMEOUT_S):
        self.base = base.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _open(self, method: str, path: str, data=None, headers: dict | None = None, params: dict | None = None):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"Authorization": f"Bearer {self.token}", "Accept": "application/json",
                                              **(headers or {})})
        try:
            return (self._opener or build_opener()).open(req, timeout=self.timeout)  # noqa: S310 - the owner's own URL
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                detail = json.loads(raw).get("detail", raw.decode("utf-8", "replace"))
            except (ValueError, AttributeError):
                detail = raw.decode("utf-8", "replace")[:500]
            raise ApiError(e.code, detail) from None
        except ValueError:                 # http.client: invalid header value (it quotes the value), bad URL
            raise HeaderError() from None

    def call(self, method: str, path: str, body: Any = None, params: dict | None = None) -> Any:
        data, headers = None, {}
        if body is not None:
            data, headers = json.dumps(body).encode(), {"Content-Type": "application/json"}
        with self._open(method, path, data, headers, params) as r:
            raw = r.read()
        return json.loads(raw) if raw else None

    def upload(self, path: str, field: str, files: list[Path], names: list[str] | None = None) -> Any:
        """``names``: the file name each part carries (default: the file's own name)."""
        boundary = "----stadionuhr" + secrets.token_hex(12)
        parts = []
        for i, f in enumerate(files):
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            name = (names[i] if names else f.name).replace('"', "'").replace("\r", "").replace("\n", "")
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
                         f"Content-Type: {ctype}\r\n\r\n".encode() + f.read_bytes() + b"\r\n")
        body = b"".join(parts) + f"--{boundary}--\r\n".encode()
        with self._open("POST", path, body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}) as r:
            return json.loads(r.read())

    def download(self, path: str, out: Path, params: dict | None = None) -> int:
        with self._open("GET", path, params=params, headers={"Accept": "application/zip"}) as r, open(out, "wb") as f:
            shutil.copyfileobj(r, f, 256 * 1024)
        return out.stat().st_size

    def send_file(self, path: str, src: Path, params: dict | None = None) -> Any:
        with open(src, "rb") as f:
            headers = {"Content-Type": "application/zip", "Content-Length": str(src.stat().st_size)}
            with self._open("POST", path, f, headers, params) as r:
                return json.loads(r.read())


def _bool(v: str | None) -> bool | None:
    return None if v is None else v.lower() in ("1", "true", "yes", "on", "ja")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="stadionuhr-api", description="StadionUhr super admin API client. "
                                "Environment: STADIONUHR_URL (e.g. http://192.168.1.20:8080), STADIONUHR_TOKEN (su_...).")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("state", help="everything in one read: game, config, presets, sound, lights, tokens")

    songs = sub.add_parser("songs", help="the sound library").add_subparsers(dest="sub", required=True)
    songs.add_parser("list")
    up = songs.add_parser("upload")
    up.add_argument("files", nargs="+", type=Path)
    pl = songs.add_parser("play", help="a tile id, or a sound id (plays the first tile that uses it)")
    pl.add_argument("id")
    st = songs.add_parser("stop")
    st.add_argument("--layer", choices=("music", "effects", "all"), default="all")
    de = songs.add_parser("delete")
    de.add_argument("id")
    rn = songs.add_parser("rename")
    rn.add_argument("id")
    rn.add_argument("name")

    pls = sub.add_parser("playlist", help="playlists").add_subparsers(dest="sub", required=True)
    pls.add_parser("list")
    cr = pls.add_parser("create")
    cr.add_argument("name")
    ps = pls.add_parser("set", help="change a playlist")
    ps.add_argument("id")
    ps.add_argument("--name")
    ps.add_argument("--tiles", help="comma separated tile ids, replaces the list")
    ps.add_argument("--add-sounds", help="comma separated sound ids, appended (tiles are made for them)")
    ps.add_argument("--shuffle", choices=("on", "off"))
    ps.add_argument("--repeat", choices=("on", "off"))
    pd = pls.add_parser("delete")
    pd.add_argument("id")
    pp = pls.add_parser("play")
    pp.add_argument("id")

    ev = sub.add_parser("event", help="bind a game event to a playlist").add_subparsers(dest="sub", required=True)
    es = ev.add_parser("set")
    es.add_argument("event", help="e.g. goal_home, goal_guest, period_end")
    es.add_argument("playlist", help="playlist id, or none")
    es.add_argument("--auto", choices=("on", "off"))

    li = sub.add_parser("lights", help="light settings").add_subparsers(dest="sub", required=True)
    li.add_parser("get")
    ls = li.add_parser("set")
    ls.add_argument("json", help='a partial settings object, e.g. \'{"auto": true}\'')

    pr = sub.add_parser("presets", help="game modes").add_subparsers(dest="sub", required=True)
    pr.add_parser("list")
    pss = pr.add_parser("save", help="create or replace a custom mode")
    pss.add_argument("json")
    prd = pr.add_parser("delete")
    prd.add_argument("key")

    bk = sub.add_parser("backup", help="download the configuration as a ZIP")
    bk.add_argument("file", type=Path, nargs="?")
    bk.add_argument("--media", action="store_true", help="include the audio files")
    rs = sub.add_parser("restore", help="restore a backup ZIP (refused while the game clock runs)")
    rs.add_argument("file", type=Path)

    mu = sub.add_parser("music", help="the owner's music").add_subparsers(dest="sub", required=True)
    ms = mu.add_parser("sync", help="songs, playlists, start points and events from one settings file; only what is new "
                       "or changed is sent (see docs/API.md)")
    ms.add_argument("settings", type=Path, help="the settings file (musik.json); song paths are relative to the folder above it")
    ms.add_argument("--dry-run", action="store_true", help="print the plan and change nothing")

    ca = sub.add_parser("call", help="any endpoint: call GET /api/sound/status, call POST /api/score '{...}'")
    ca.add_argument("method")
    ca.add_argument("path")
    ca.add_argument("json", nargs="?")
    return p


def dispatch(c: Client, a: argparse.Namespace) -> Any:
    if a.cmd == "state":
        return c.call("GET", "/api/admin/state")
    if a.cmd == "songs":
        if a.sub == "list":
            return c.call("GET", "/api/sound/library")
        if a.sub == "upload":
            return c.upload("/api/sound/library/upload", "files", a.files)
        if a.sub == "play":
            if SOUND_ID.match(a.id):
                return c.call("POST", f"/api/sound/library/{a.id}/play")
            return c.call("POST", "/api/sound/play", {"tile_id": a.id})
        if a.sub == "stop":
            return c.call("POST", "/api/sound/stop", {"layer": a.layer})
        if a.sub == "delete":
            return c.call("DELETE", f"/api/sound/library/{urllib.parse.quote(a.id)}")
        if a.sub == "rename":
            return c.call("PATCH", f"/api/sound/library/{urllib.parse.quote(a.id)}", {"name": a.name})
    if a.cmd == "playlist":
        if a.sub == "list":
            return c.call("GET", "/api/sound/playlists")
        if a.sub == "create":
            return c.call("POST", "/api/sound/playlists", {"name": a.name})
        if a.sub == "set":
            body = {"name": a.name, "shuffle": _bool(a.shuffle), "repeat": _bool(a.repeat),
                    "tile_ids": a.tiles.split(",") if a.tiles is not None else None,
                    "add_sound_ids": a.add_sounds.split(",") if a.add_sounds else None}
            return c.call("PUT", f"/api/sound/playlists/{urllib.parse.quote(a.id)}",
                          {k: v for k, v in body.items() if v is not None})
        if a.sub == "delete":
            return c.call("DELETE", f"/api/sound/playlists/{urllib.parse.quote(a.id)}")
        if a.sub == "play":
            return c.call("POST", "/api/sound/player/play", {"playlist_id": a.id})
    if a.cmd == "event":
        body: dict = {"playlist_id": None if a.playlist.lower() == "none" else a.playlist}
        if a.auto:
            body["auto"] = _bool(a.auto)
        return c.call("PUT", f"/api/sound/events/{urllib.parse.quote(a.event)}", body)
    if a.cmd == "lights":
        if a.sub == "get":
            return c.call("GET", "/api/light/config")
        return c.call("PUT", "/api/light/config", json.loads(a.json))
    if a.cmd == "presets":
        if a.sub == "list":
            return {"presets": c.call("GET", "/api/presets"), "custom": c.call("GET", "/api/presets/custom")}
        if a.sub == "save":
            return c.call("POST", "/api/presets/custom", json.loads(a.json))
        return c.call("DELETE", f"/api/presets/custom/{urllib.parse.quote(a.key)}")
    if a.cmd == "backup":
        out = a.file or Path(f"stadionuhr-backup{'-media' if a.media else ''}.zip")
        size = c.download("/api/backup", out, {"media": "1"} if a.media else None)
        return {"file": str(out), "bytes": size}
    if a.cmd == "restore":
        return c.send_file("/api/restore", a.file, None)
    if a.cmd == "call":
        if not a.path.startswith("/"):
            raise SystemExit("path must start with /")
        return c.call(a.method.upper(), a.path, json.loads(a.json) if a.json else None)
    raise SystemExit(f"unknown command {a.cmd}")


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    settings = None
    if a.cmd == "music":                  # the file is checked first: a mistake in it needs no device and no token
        from . import musicsync
        try:
            settings = musicsync.load_settings(a.settings)
        except musicsync.SettingsError as e:
            print(f"{a.settings}: {len(e.problems)} problem(s), nothing was sent:", file=sys.stderr)
            for line in e.problems:
                print(f"  - {line}", file=sys.stderr)
            return 2
    base, token = os.environ.get("STADIONUHR_URL", "").strip(), os.environ.get("STADIONUHR_TOKEN", "").strip()
    if not base or not token:
        print("set STADIONUHR_URL (e.g. http://192.168.1.20:8080) and STADIONUHR_TOKEN (su_...)", file=sys.stderr)
        return 2
    if not HEADER_SAFE.fullmatch(token):
        print(BAD_HEADER_MESSAGE, file=sys.stderr)
        return 2
    try:
        if settings is not None:
            return musicsync.run(Client(base, token), settings, a.dry_run)
        out = dispatch(Client(base, token), a)
    except HeaderError:
        print(BAD_HEADER_MESSAGE, file=sys.stderr)
        return 2
    except ApiError as e:
        detail = e.detail if isinstance(e.detail, str) else json.dumps(e.detail, ensure_ascii=False)
        print(f"HTTP {e.status}: {detail}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as e:
        print(f"connection failed: {getattr(e, 'reason', e)}", file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"bad JSON argument: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
