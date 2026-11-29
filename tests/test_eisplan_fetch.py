"""The download against real local TLS servers: the overall deadline holds while a server trickles, and loopback,
private and link-local targets are refused (also after a redirect). No address outside this machine is contacted."""
import shutil
import socket
import ssl
import subprocess
import threading
import time

import pytest

from stadionuhr.eisplan import fetch as fetch_mod
from stadionuhr.eisplan.fetch import NOT_ALLOWED, FetchError, fetch

CAL = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"


@pytest.fixture(scope="module")
def tls(tmp_path_factory):
    if shutil.which("openssl") is None:
        pytest.skip("openssl is needed for the local TLS server")
    d = tmp_path_factory.mktemp("eisplan-tls")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=DNS:localhost", "-keyout", str(d / "key.pem"), "-out",
                    str(d / "cert.pem")], check=True, capture_output=True, timeout=60)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(d / "cert.pem", d / "key.pem")
    return server, ssl.create_default_context(cafile=str(d / "cert.pem"))


class Server:
    """A TLS server on 127.0.0.1 that answers every request with ``script(conn, server)``."""

    def __init__(self, ctx, script):
        self.ctx, self.script, self.stop, self.accepted, self.workers = ctx, script, threading.Event(), 0, []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f"https://localhost:{self.port}/feed.ics"

    def _run(self):
        while not self.stop.is_set():
            try:
                raw, _ = self.sock.accept()
            except (TimeoutError, OSError):
                continue
            self.accepted += 1
            t = threading.Thread(target=self._serve, args=(raw,), daemon=True)
            self.workers.append(t)
            t.start()

    def _serve(self, raw):
        try:
            raw.settimeout(5)
            conn = self.ctx.wrap_socket(raw, server_side=True)
            buf = b""
            while b"\r\n\r\n" not in buf:
                part = conn.recv(4096)
                if not part:
                    return
                buf += part
            self.script(conn, self)
        except (OSError, ssl.SSLError):
            pass
        finally:
            raw.close()

    def trickle(self, conn, data, every=0.05):
        for i in range(len(data)):
            if self.stop.is_set():
                return
            conn.sendall(data[i:i + 1])
            time.sleep(every)

    def close(self):
        self.stop.set()
        self.sock.close()
        self.thread.join(2)
        for t in self.workers:
            t.join(2)
        assert not [t for t in [self.thread, *self.workers] if t.is_alive()]


@pytest.fixture
def serve(tls):
    servers = []

    def make(script):
        s = Server(tls[0], script)
        servers.append(s)
        return s
    yield make, tls[1]
    for s in servers:
        s.close()


def ok(conn, server):
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(CAL) + CAL)


def test_download_from_a_local_server_when_allowed(serve):
    make, ctx = serve
    s = make(ok)
    assert fetch(s.url, allow_private=True, context=ctx).data == CAL


def test_deadline_holds_while_the_body_trickles(serve):
    make, ctx = serve

    def slow_body(conn, server):
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n")
        server.trickle(conn, b"x" * 100000)          # one byte every 50 ms: every recv is within the timeout
    s = make(slow_body)
    t0 = time.monotonic()
    with pytest.raises(FetchError, match="took too long"):
        fetch(s.url, timeout=2, deadline_s=1, allow_private=True, context=ctx)
    assert time.monotonic() - t0 < 3


def test_deadline_holds_while_the_headers_trickle(serve):
    make, ctx = serve

    def slow_headers(conn, server):
        server.trickle(conn, b"HTTP/1.1 200 OK\r\nX-Slow: " + b"y" * 10000)
    s = make(slow_headers)
    t0 = time.monotonic()
    with pytest.raises(FetchError, match="took too long"):
        fetch(s.url, timeout=2, deadline_s=1, allow_private=True, context=ctx)
    assert time.monotonic() - t0 < 3


def test_loopback_target_is_refused_before_connecting(serve):
    make, ctx = serve
    s = make(ok)
    with pytest.raises(FetchError) as e:
        fetch(s.url, context=ctx)
    assert e.value.reason == NOT_ALLOWED and s.accepted == 0


def test_redirect_to_a_private_target_is_refused(serve, monkeypatch):
    make, ctx = serve
    allowed = {"n": 1}                                # the first connection (the feed host) passes, the next does not

    def public_once(addr):
        allowed["n"] -= 1
        return allowed["n"] >= 0
    monkeypatch.setattr(fetch_mod, "public_address", lambda a: public_once(a) if a == "127.0.0.1" else False)
    monkeypatch.setattr(fetch_mod.socket, "getaddrinfo", lambda host, port, *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))])
    target = make(ok)

    def redirect(conn, server):
        conn.sendall(b"HTTP/1.1 302 Found\r\nLocation: %s\r\nContent-Length: 0\r\n\r\n" % target.url.encode())
    first = make(redirect)
    with pytest.raises(FetchError) as e:
        fetch(first.url, context=ctx)
    assert e.value.reason == NOT_ALLOWED and first.accepted == 1 and target.accepted == 0


def test_redirect_to_an_ip_literal_is_refused(serve):
    make, ctx = serve

    def redirect(conn, server):
        location = b"https://127.0.0.1:%d/x" % server.port
        conn.sendall(b"HTTP/1.1 302 Found\r\nLocation: %s\r\nContent-Length: 0\r\n\r\n" % location)
    s = make(redirect)
    with pytest.raises(FetchError) as e:
        fetch(s.url, allow_private=True, context=ctx)
    assert e.value.reason == NOT_ALLOWED and s.accepted == 1


@pytest.mark.parametrize("addrs", [["127.0.0.1"], ["10.0.0.5"], ["192.168.1.2"], ["169.254.169.254"], ["::1"],
                                   ["fe80::1"], ["fd00::1"], ["::ffff:127.0.0.1"], ["142.250.1.1", "10.0.0.5"],
                                   ["0.0.0.0"], ["100.64.0.1"]])
def test_resolved_private_addresses_are_refused(monkeypatch, addrs):
    def resolve(host, port, *a, **k):
        return [(socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port))
                for a in addrs]
    monkeypatch.setattr(fetch_mod.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(fetch_mod.socket, "socket", lambda *a, **k: pytest.fail("must not connect"))
    with pytest.raises(FetchError) as e:
        fetch("https://calendar.example.invalid/ical/x/private-SECRETTOKEN/basic.ics")
    assert e.value.reason == NOT_ALLOWED


def test_public_addresses_pass_the_check():
    for a in ("142.250.185.110", "2a00:1450:4001:82a::200e", "8.8.8.8"):
        assert fetch_mod.public_address(a), a


# ---- address forms, control characters, DNS within the deadline ---------------------------------------------------
@pytest.mark.parametrize("addr", ["64:ff9b::7f00:1", "64:ff9b::a00:5", "64:ff9b::c0a8:102", "64:ff9b::a9fe:a9fe",
                                  "::127.0.0.1", "::10.0.0.5", "::8.8.8.8", "2002:7f00:1::1", "2002:808:808::1",
                                  "2001:0:4136:e378:8000:63bf:3fff:fdd2", "2001::1", "64:ff9b:1::808:808",
                                  "::ffff:10.0.0.5", "::ffff:169.254.169.254", "::", "::1", "::ffff:0:7f00:1", "::ffff:0:a00:1",
                                  "::ffff:0:808:808"])
def test_ipv6_forms_that_embed_or_tunnel_ipv4_are_refused(addr):
    assert not fetch_mod.public_address(addr), addr


def test_nat64_of_a_public_ipv4_is_allowed():
    assert fetch_mod.public_address("64:ff9b::808:808") and fetch_mod.public_address("::ffff:8.8.8.8")


@pytest.mark.parametrize("bad", ["https://x.example/a\x00b", "https://x.example\x00.evil/a", "https://x.example/\x7f",
                                 "https://x.example/a\x1bb", "https://x.example/a\x01", "https://x.exa\x0bmple/a"])
def test_control_characters_in_the_address_are_refused(bad):
    assert not fetch_mod.valid_url(bad)
    with pytest.raises(FetchError, match="https address"):
        fetch(bad)


def test_a_slow_dns_lookup_ends_with_the_deadline(monkeypatch):
    release = threading.Event()

    def slow(host, port, *a, **k):
        release.wait(10)
        raise OSError("gave up")
    monkeypatch.setattr(fetch_mod.socket, "getaddrinfo", slow)
    try:
        t0 = time.monotonic()
        with pytest.raises(FetchError) as e:
            fetch("https://calendar.example.invalid/ical/x/private-SECRETTOKEN/basic.ics", deadline_s=0.5)
        assert e.value.reason == fetch_mod.TOO_LONG and time.monotonic() - t0 < 1.5
    finally:
        release.set()
    deadline = time.monotonic() + 5
    while [t for t in threading.enumerate() if t.name == "eisplan-dns"] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not [t for t in threading.enumerate() if t.name == "eisplan-dns"]


def test_at_most_two_lookups_run_at_once(monkeypatch):
    release, started = threading.Event(), []

    def slow(host, port, *a, **k):
        started.append(host)
        release.wait(10)
        raise OSError("gave up")
    monkeypatch.setattr(fetch_mod.socket, "getaddrinfo", slow)
    url = "https://calendar.example.invalid/ical/x/private-SECRETTOKEN/basic.ics"
    try:
        for _ in range(4):
            with pytest.raises(FetchError) as e:
                fetch(url, deadline_s=0.3)
            assert e.value.reason == fetch_mod.TOO_LONG
        assert len(started) == 2                      # the abandoned lookups hold their slots until they return
    finally:
        release.set()
    deadline = time.monotonic() + 5
    while [t for t in threading.enumerate() if t.name == "eisplan-dns"] and time.monotonic() < deadline:
        time.sleep(0.01)
    monkeypatch.setattr(fetch_mod.socket, "getaddrinfo", lambda *a, **k: [])
    with pytest.raises(FetchError) as e:              # the slots are free again
        fetch(url, deadline_s=2)
    assert e.value.reason == NOT_ALLOWED
