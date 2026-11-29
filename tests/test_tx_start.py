"""The "silent Pi" trap: sending to the board is on after every start, for everyone (Design decision: the
TX switch is removed entirely). The runtime switch "An die Tafel senden" (Admin, System) still turns it off until the
next start."""
import json
import logging
import sys
import time
import types

import pytest
from fastapi.testclient import TestClient

from stadionuhr import cli, config as config_mod
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import Transport

SCORE_HOME_1 = bytes.fromhex("62 3f 3f 31 3f 30 3f 31 3f 3f 20 03")   # the score telegram after a home goal


class StrictTransport(Transport):
    """Records a write only while tx_enabled, like the real one; a write with TX off is an error."""

    def __init__(self, tx_enabled=False):
        super().__init__()
        self.tx_enabled = tx_enabled
        self.sent: list[bytes] = []

    def send(self, data):
        if not self.tx_enabled:
            raise PermissionError("TX disabled")
        self.sent.append(data)


def make(tmp_path, *, tx=False, auto_send=False, config=None):
    if config:
        (tmp_path / "config.json").write_text(json.dumps(config))
    xp, xd = StrictTransport(tx), StrictTransport(tx)
    engine = Engine(xp, Scoreboard(), auto_send=auto_send, extra_lines={"xd": xd})
    engine.board.begin_game()   # a fresh game is in pregame, which refuses goals, penalties and timeouts
    app = create_app(engine, tmp_path / "cap", data_dir=tmp_path, trusted_hosts={"testclient"}, sound=None)
    return engine, xp, xd, TestClient(app)


def unlock(client):
    client.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()


def wait_for(pred, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end and not pred():
        time.sleep(0.05)
    return pred()


def goal(client):
    client.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()


def test_runtime_switch_on_turns_auto_send_on_and_the_board_is_driven(tmp_path):
    engine, xp, _, client = make(tmp_path, tx=False, auto_send=False)
    with client:
        unlock(client)
        client.post("/api/config", json={"tx_enabled": False}).raise_for_status()
        xp.sent.clear()
        goal(client)
        time.sleep(0.5)
        assert xp.sent == []                       # switched off at runtime: nothing leaves
        client.post("/api/config", json={"tx_enabled": True}).raise_for_status()
        assert engine.auto_send is True
        assert wait_for(lambda: SCORE_HOME_1 in xp.sent)


def test_runtime_switch_off_stops_sending(tmp_path):
    engine, xp, _, client = make(tmp_path, tx=True, auto_send=True)
    with client:
        unlock(client)
        client.post("/api/config", json={"tx_enabled": False}).raise_for_status()
        time.sleep(0.3)
        xp.sent.clear()
        goal(client)
        time.sleep(0.5)
        assert xp.sent == [] and engine.transport.tx_enabled is False


def test_tx_is_on_at_every_start_for_all_lines_and_sends(tmp_path):
    engine, xp, xd, client = make(tmp_path, tx=False, auto_send=False)
    assert xp.tx_enabled and xd.tx_enabled and engine.auto_send is True
    with client:
        goal(client)
        assert wait_for(lambda: SCORE_HOME_1 in xp.sent)


def test_a_stored_tx_on_start_false_is_ignored_and_dropped_from_the_next_config_write(tmp_path):
    """The switch is gone: an older config.json that says false still starts with TX on, and the
    key is not written back by the next config write."""
    engine, xp, xd, client = make(tmp_path, config={"tx_on_start": False, "language": "en"})
    assert xp.tx_enabled and xd.tx_enabled and engine.auto_send is True
    assert not hasattr(config_mod.Config(tmp_path), "tx_on_start")
    with client:
        unlock(client)
        client.post("/api/config", json={"screensaver_minutes": 5}).raise_for_status()
    saved = json.loads((tmp_path / "config.json").read_text())
    assert "tx_on_start" not in saved and saved["language"] == "en" and saved["screensaver_minutes"] == 5


def test_the_config_has_no_tx_on_start_setting_any_more(tmp_path):
    _, _, _, client = make(tmp_path)
    with client:
        unlock(client)
        assert "tx_on_start" not in client.get("/api/config").json()
        assert client.post("/api/config", json={"tx_on_start": False}).status_code == 422
        assert client.get("/api/config").json()["tx_enabled"] is True


@pytest.fixture
def fake_serial(monkeypatch):
    class FakeSerial:
        def __init__(self, *a, **kw): ...
        def read(self, n): time.sleep(0.001); return b""
        def write(self, d): ...
        def flush(self): ...
        def close(self): ...
    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=FakeSerial))
    monkeypatch.setattr("uvicorn.run", lambda *a, **kw: None)


def serve(tmp_path, *extra):
    cli.main(["serve", "--port", "/dev/x0", "--data", str(tmp_path), "--no-log", *extra])


def test_start_never_warns_about_a_silent_board_and_ignores_a_stored_false(tmp_path, fake_serial, caplog):
    """TX is always on at start, so the old "board is not driven" warning is gone, also for an old config with false."""
    (tmp_path / "config.json").write_text(json.dumps({"tx_on_start": False}))
    for extra in ((), ("--enable-tx",)):
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="stadionuhr"):
            serve(tmp_path, *extra)
        assert "An die Tafel senden" not in caplog.text
    assert not hasattr(cli, "warn_if_passive")


def test_mock_start_does_not_warn(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr("uvicorn.run", lambda *a, **kw: None)
    with caplog.at_level(logging.WARNING, logger="stadionuhr"):
        cli.main(["serve", "--mock", "--data", str(tmp_path), "--no-log"])
    assert "An die Tafel senden" not in caplog.text


def test_enable_tx_alone_turns_auto_send_on(tmp_path, fake_serial, monkeypatch):
    seen = []
    import stadionuhr.engine as eng
    orig = eng.Engine.__init__

    def spy(self, *a, **kw):
        orig(self, *a, **kw)
        seen.append(self.auto_send)
    monkeypatch.setattr(eng.Engine, "__init__", spy)
    serve(tmp_path, "--enable-tx")
    assert seen == [True]
