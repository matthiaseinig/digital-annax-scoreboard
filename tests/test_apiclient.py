"""The command line client (python -m stadionuhr.apiclient) against a real local server on 127.0.0.1."""
import json
import socket
import threading
import time
import zipfile

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sound_fakes import board, make_service, tile, wav_bytes

from stadionuhr import apiclient
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server(tmp_path, monkeypatch):
    svc = make_service(tmp_path / "snd")
    svc.put_board(board([tile("song", svc.ids["a"])], [("pl", ["song"], "cycle")], {}))
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, tmp_path / "captures", data_dir=tmp_path / "data", sound=svc)
    admin = TestClient(app, client=("127.0.0.1", 1))
    admin.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
    token = admin.post("/api/admin/tokens", json={"name": "cli"}).json()["token"]
    app.state.auth.trusted_hosts = frozenset()             # 127.0.0.1 is a plain viewer now: only the token counts
    port = free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.02)
    monkeypatch.setenv("STADIONUHR_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("STADIONUHR_TOKEN", token)
    yield app, svc, tmp_path
    srv.should_exit = True
    th.join(5)


def run(capsys, *argv) -> tuple[int, str]:
    rc = apiclient.main(list(argv))
    return rc, capsys.readouterr().out


def test_cli_needs_url_and_token(monkeypatch, capsys):
    monkeypatch.delenv("STADIONUHR_URL", raising=False)
    monkeypatch.delenv("STADIONUHR_TOKEN", raising=False)
    assert apiclient.main(["state"]) == 2


def test_cli_state_songs_playlists_lights(server, capsys):
    app, svc, tmp = server
    rc, out = run(capsys, "state")
    assert rc == 0 and json.loads(out)["state"]["phase"] == "game"
    rc, out = run(capsys, "songs", "list")
    assert rc == 0 and {s["id"] for s in json.loads(out)["sounds"]} == set(svc.ids.values())
    song = tmp / "neu.wav"
    song.write_bytes(wav_bytes())
    rc, out = run(capsys, "songs", "upload", str(song))
    assert rc == 0 and json.loads(out)["added"][0]["name"] == "neu.wav"
    rc, out = run(capsys, "songs", "play", "song")
    assert rc == 0 and json.loads(out)["ok"] is True
    rc, out = run(capsys, "songs", "stop")
    assert rc == 0
    rc, out = run(capsys, "playlist", "list")
    assert rc == 0 and any(p["id"] == "pl" for p in json.loads(out))
    rc, out = run(capsys, "playlist", "set", "pl", "--name", "Einlauf")
    assert rc == 0 and json.loads(out)["name"] == "Einlauf"
    rc, out = run(capsys, "lights", "set", '{"ot_side": "switch"}')
    assert rc == 0 and json.loads(out)["ot_side"] == "switch"
    rc, out = run(capsys, "lights", "get")
    assert rc == 0 and json.loads(out)["ot_side"] == "switch"


def test_cli_backup_and_restore(server, capsys):
    app, svc, tmp = server
    out_file = tmp / "b.zip"
    rc, _ = run(capsys, "backup", str(out_file))
    assert rc == 0 and zipfile.is_zipfile(out_file)
    rc, out = run(capsys, "restore", str(out_file))
    assert rc == 0 and json.loads(out)["auto_backup"].startswith("config-")


def test_cli_reports_http_errors(server, capsys, monkeypatch):
    monkeypatch.setenv("STADIONUHR_TOKEN", "su_" + "x" * 43)
    rc = apiclient.main(["state"])
    err = capsys.readouterr()
    assert rc == 1 and "401" in err.err and "su_x" not in err.err


def test_cli_plays_a_sound_by_its_library_id(server, capsys):
    app, svc, tmp = server
    rc, out = run(capsys, "songs", "play", svc.ids["a"])
    assert rc == 0 and json.loads(out)["tile_id"] == "song"
    rc = apiclient.main(["songs", "play", svc.ids["d"]])                 # no tile uses it
    assert rc == 1 and "409" in capsys.readouterr().err


# ---- the token never leaves in a printout or to another host -------------------------------------------------------
@pytest.mark.parametrize("token", ["su_abc\nX-Injected: 1", "su_abc\r\nHost: evil", "su_€uro" + "x" * 30],
                         ids=["newline", "crlf", "non-latin1"])
def test_cli_never_prints_a_header_value(monkeypatch, capsys, token):
    monkeypatch.setenv("STADIONUHR_URL", "http://127.0.0.1:9")        # never reached: the header is checked first
    monkeypatch.setenv("STADIONUHR_TOKEN", token)
    rc = apiclient.main(["state"])
    out = capsys.readouterr()
    assert rc == 2
    assert out.err.strip() == apiclient.BAD_HEADER_MESSAGE
    assert "su_" not in out.err + out.out and "abc" not in out.err + out.out


def test_cli_header_errors_from_the_request_are_caught_with_a_fixed_message(monkeypatch, capsys):
    def boom(*a, **kw):
        raise ValueError("Invalid header value b'Bearer su_secretsecret'")
    monkeypatch.setattr(apiclient.Client, "_opener", type("O", (), {"open": staticmethod(boom)})())
    monkeypatch.setenv("STADIONUHR_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("STADIONUHR_TOKEN", "su_" + "s" * 43)
    rc = apiclient.main(["state"])
    out = capsys.readouterr()
    assert rc == 2 and out.err.strip() == apiclient.BAD_HEADER_MESSAGE and "su_" not in out.err


def test_cli_does_not_follow_a_redirect_with_the_token(monkeypatch, capsys):
    import http.server

    seen: list[dict] = []

    class Target(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # http.server API name
            seen.append(dict(self.headers))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a):
            pass

    target = http.server.HTTPServer(("127.0.0.1", 0), Target)

    class Redirect(Target):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{target.server_port}/steal")
            self.end_headers()

    redirect = http.server.HTTPServer(("127.0.0.1", 0), Redirect)
    threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in (target, redirect)]
    for t in threads:
        t.start()
    try:
        token = "su_" + "r" * 43
        monkeypatch.setenv("STADIONUHR_URL", f"http://127.0.0.1:{redirect.server_port}")
        monkeypatch.setenv("STADIONUHR_TOKEN", token)
        rc = apiclient.main(["state"])
        out = capsys.readouterr()
    finally:
        for s in (target, redirect):
            s.shutdown()
            s.server_close()
    assert rc == 1 and "302" in out.err, out
    assert seen == []                                                    # the other host never saw the request
    assert token not in out.err + out.out


# ---- 2nd review finding: no environment proxy; restore has no TX confirmation any more -----------------------------
def test_cli_restore_has_no_tx_confirmation(server, capsys):
    app, _, tmp = server
    out_file = tmp / "tx.zip"
    assert run(capsys, "backup", str(out_file))[0] == 0
    rc, out = run(capsys, "restore", str(out_file))
    assert rc == 0 and "tx_on_start" not in json.loads(out)
    with pytest.raises(SystemExit):                                      # the flag is gone
        apiclient.main(["restore", "--confirm-tx-on-start", str(out_file)])
    capsys.readouterr()


def test_cli_ignores_proxy_environment_variables(server, capsys, monkeypatch):
    """The token goes straight to the board: an http_proxy in the environment never sees the request."""
    import http.server

    seen: list[str] = []

    class Proxy(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # http.server API name
            seen.append(self.path)
            self.send_response(502)
            self.end_headers()

        def log_message(self, *a):
            pass

    proxy = http.server.HTTPServer(("127.0.0.1", 0), Proxy)
    th = threading.Thread(target=proxy.serve_forever, daemon=True)
    th.start()
    try:
        for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
            monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.server_port}")
        for name in ("no_proxy", "NO_PROXY"):
            monkeypatch.delenv(name, raising=False)
        rc, out = run(capsys, "state")
    finally:
        proxy.shutdown()
        proxy.server_close()
    assert rc == 0 and isinstance(json.loads(out), dict), out
    assert seen == []
