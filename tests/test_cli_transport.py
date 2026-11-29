"""CLI options and the serial transport's lazy reader (no hardware: pyserial is replaced by a fake)."""
import sys
import threading
import types

import pytest

from stadionuhr import cli


class FakeSerial:
    def __init__(self, *a, **kw):
        self.written = []

    def read(self, n):
        threading.Event().wait(0.001)
        return b""

    def write(self, data):
        self.written.append(data)

    def flush(self):
        pass

    def close(self):
        pass


@pytest.fixture
def fake_serial(monkeypatch):
    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=FakeSerial))


def readers():
    return [t for t in threading.enumerate() if t.name == "serial-reader" and t.is_alive()]


def test_reader_runs_only_while_passive_or_listening(fake_serial):
    from stadionuhr.transport import SerialTransport

    before = len(readers())
    t = SerialTransport("/dev/fake", tx_enabled=True)
    t.start()
    try:
        assert len(readers()) == before              # send-only: no reader
        t.tx_enabled = False                         # passive (sniffing): reader on
        assert len(readers()) == before + 1
        t.tx_enabled = True
        assert len(readers()) == before
        t.set_listen(True)                           # signal assistant records while sending
        assert len(readers()) == before + 1
        t.set_listen(False)
        assert len(readers()) == before
    finally:
        t.stop()
    assert len(readers()) == before


def test_passive_transport_reads_from_the_start(fake_serial):
    from stadionuhr.transport import SerialTransport

    before = len(readers())
    t = SerialTransport("/dev/fake")
    t.start()
    try:
        assert len(readers()) == before + 1
    finally:
        t.stop()


def test_cli_period_minutes_is_bounded(monkeypatch):
    called = []
    monkeypatch.setattr(cli, "cmd_serve", lambda a: called.append(a))
    with pytest.raises(SystemExit):
        cli.main(["serve", "--mock", "--period-minutes", "120"])
    assert called == []
    cli.main(["serve", "--mock", "--period-minutes", "99"])
    assert called


def serve_capture_path(monkeypatch, tmp_path, *args):
    import uvicorn

    from stadionuhr import engine as engine_mod

    seen = []

    class Spy(engine_mod.Engine):
        def __init__(self, *a, **kw):
            seen.append(kw.get("capture_path"))
            super().__init__(*a, **kw)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(engine_mod, "Engine", Spy)
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: None)
    cli.main(["serve", "--mock", "--data", str(tmp_path / "data"), *args])
    return seen[0]


def test_serve_writes_no_capture_by_default(monkeypatch, tmp_path):
    assert serve_capture_path(monkeypatch, tmp_path) is None
    assert serve_capture_path(monkeypatch, tmp_path, "--no-log") is None      # deploy/stadionuhr.service
    assert str(serve_capture_path(monkeypatch, tmp_path, "--log")).endswith(".jsonl")
    assert serve_capture_path(monkeypatch, tmp_path, "--log", "x.jsonl") == "x.jsonl"
