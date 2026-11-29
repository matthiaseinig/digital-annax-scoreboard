"""Crest library and crest-from-URL (no real network: resolver and connector are fakes)."""
import io
import socket

import pytest
from fastapi.testclient import TestClient

from stadionuhr import crests
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 64
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><circle r="4"/></svg>'


class Resp:
    def __init__(self, status=200, body=b"", headers=None):
        self.status, self.body, self.headers, self.pos, self.closed = status, body, headers or {}, 0, False

    def getheader(self, k):
        return self.headers.get(k)

    def read(self, n):
        c = self.body[self.pos:self.pos + n]
        self.pos += len(c)
        return c

    def close(self):
        self.closed = True


def resolver(table):
    def r(host, port, type=0):
        if host not in table:
            raise socket.gaierror("nope")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in table[host]]
    return r


class Net:
    """Fake connector: pages is {(host, path): Resp}; records every call."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def __call__(self, scheme, host, ip, port, path, left):
        self.calls.append((scheme, host, ip, port, path))
        return self.pages[(host, path)]


PUB = {"a.example": ["93.184.216.34"], "b.example": ["93.184.216.35"], "evil.example": ["10.0.0.5"],
       "mixed.example": ["93.184.216.34", "127.0.0.1"], "v6.example": ["::1"], "ll.example": ["169.254.169.254"]}


def fetch(url, pages=None, **kw):
    net = Net(pages or {})
    return crests.fetch_image(url, resolver=resolver(PUB), connect=net, **kw), net


def test_fetch_ok_sends_nothing_but_the_request_to_the_checked_ip():
    data, net = fetch("https://a.example/c.png?x=1", {("a.example", "/c.png?x=1"): Resp(body=PNG)})
    assert data == PNG
    assert net.calls == [("https", "a.example", "93.184.216.34", 443, "/c.png?x=1")]


@pytest.mark.parametrize("url", ["ftp://a.example/x", "file:///etc/passwd", "gopher://a.example", "javascript:alert(1)", "//a.example/x"])
def test_only_http_and_https(url):
    with pytest.raises(crests.FetchError) as e:
        fetch(url)
    assert e.value.status == 400


@pytest.mark.parametrize("url", ["http://127.0.0.1/x", "http://10.1.2.3/x", "http://192.168.1.1/x", "http://169.254.169.254/x",
                                 "http://[::1]/x", "http://224.0.0.1/x", "http://0.0.0.0/x", "http://[::ffff:127.0.0.1]/x",
                                 "http://evil.example/x", "http://mixed.example/x", "http://v6.example/x", "http://ll.example/x"])
def test_private_loopback_linklocal_multicast_refused(url):
    net = Net({})
    with pytest.raises(crests.FetchError) as e:
        crests.fetch_image(url, resolver=lambda h, p, type=0: resolver({**PUB, "127.0.0.1": ["127.0.0.1"], "10.1.2.3": ["10.1.2.3"],
            "192.168.1.1": ["192.168.1.1"], "169.254.169.254": ["169.254.169.254"], "::1": ["::1"], "224.0.0.1": ["224.0.0.1"],
            "0.0.0.0": ["0.0.0.0"], "::ffff:127.0.0.1": ["::ffff:127.0.0.1"]})(h, p, type), connect=net)
    assert e.value.status == 400 and net.calls == []


def test_credentials_in_url_refused():
    with pytest.raises(crests.FetchError):
        fetch("http://user:pw@a.example/x")


def test_redirect_to_private_is_refused_after_the_hop():
    pages = {("a.example", "/x"): Resp(302, headers={"Location": "http://evil.example/y"})}
    with pytest.raises(crests.FetchError) as e:
        fetch("http://a.example/x", pages)
    assert e.value.status == 400


def test_redirects_followed_up_to_three():
    pages = {("a.example", "/1"): Resp(301, headers={"Location": "/2"}),
             ("a.example", "/2"): Resp(302, headers={"Location": "http://b.example/3"}),
             ("b.example", "/3"): Resp(307, headers={"Location": "/4"}),
             ("b.example", "/4"): Resp(body=PNG)}
    data, net = fetch("http://a.example/1", pages)
    assert data == PNG and len(net.calls) == 4


def test_four_redirects_refused():
    pages = {("a.example", f"/{i}"): Resp(302, headers={"Location": f"/{i + 1}"}) for i in range(6)}
    with pytest.raises(crests.FetchError) as e:
        fetch("http://a.example/0", pages)
    assert "Weiterleitung" in e.value.message


def test_size_cap_while_streaming_without_content_length():
    pages = {("a.example", "/big"): Resp(body=PNG + b"0" * crests.MAX_BYTES)}
    with pytest.raises(crests.FetchError) as e:
        fetch("http://a.example/big", pages)
    assert e.value.status == 413


def test_size_cap_by_content_length():
    r = Resp(body=b"", headers={"Content-Length": str(crests.MAX_BYTES + 1)})
    with pytest.raises(crests.FetchError) as e:
        fetch("http://a.example/big", {("a.example", "/big"): r})
    assert e.value.status == 413 and r.closed


def test_total_timeout():
    t = iter([0, 0, 1, 99, 99, 99])
    with pytest.raises(crests.FetchError) as e:
        fetch("http://a.example/x", {("a.example", "/x"): Resp(body=PNG)}, clock=lambda: next(t))
    assert e.value.status == 504


def test_unknown_host_and_error_status():
    with pytest.raises(crests.FetchError) as e:
        fetch("http://nowhere.example/x")
    assert e.value.status == 400
    with pytest.raises(crests.FetchError) as e:
        fetch("http://a.example/x", {("a.example", "/x"): Resp(404)})
    assert e.value.status == 502


def test_svg_safety():
    assert crests.svg_is_safe(SVG)
    for bad in (b"<svg><script>alert(1)</script></svg>", b'<svg onload="x()"></svg>', b"<svg><foreignObject/></svg>",
                b'<svg><a href="http://x/y"/></svg>', b'<svg><image xlink:href="http://x/y.png"/></svg>',
                b'<svg><a href="javascript:alert(1)"/></svg>'):
        assert not crests.svg_is_safe(bad), bad
    assert crests.svg_is_safe(b'<svg><use href="#a"/><image href="data:image/png;base64,AAAA"/></svg>')


# ---- API -----------------------------------------------------------------------------------------------

def make(tmp_path, fetcher=None):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    client = TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, crest_fetch=fetcher))
    return client


def test_upload_is_kept_in_library_and_can_be_reused(tmp_path):
    with make(tmp_path) as c:
        s = c.post("/api/team/home/logo", files={"file": ("a.png", PNG, "image/png")}).json()
        assert s["home"]["logo_url"]
        lib = c.get("/api/crests").json()
        assert len(lib) == 1 and lib[0]["type"] == "image/png"
        # guest takes the same crest from the library
        s = c.post("/api/team/guest/logo/library", json={"id": lib[0]["id"]}).json()
        assert s["guest"]["logo_url"]
        r = c.get(lib[0]["url"])
        assert r.status_code == 200 and r.content == PNG
        assert r.headers["x-content-type-options"] == "nosniff" and "default-src 'none'" in r.headers["content-security-policy"]
        # removing the team crest keeps the library
        c.delete("/api/team/home/logo")
        assert len(c.get("/api/crests").json()) == 1


def test_library_survives_restart_and_rejects_bad_ids(tmp_path):
    with make(tmp_path) as c:
        c.post("/api/team/home/logo", files={"file": ("a.png", PNG, "image/png")})
    with make(tmp_path) as c:
        assert len(c.get("/api/crests").json()) == 1
        assert c.get("/api/crests/..%2Fconfig/image").status_code == 404
        assert c.post("/api/team/home/logo/library", json={"id": "../config"}).status_code == 404


def test_delete_needs_admin(tmp_path):
    with make(tmp_path) as c:
        c.post("/api/team/home/logo", files={"file": ("a.png", PNG, "image/png")})
        cid = c.get("/api/crests").json()[0]["id"]
        assert c.delete(f"/api/crests/{cid}").status_code == 401
        c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()
        assert c.delete(f"/api/crests/{cid}").status_code == 200
        assert c.get("/api/crests").json() == []
        assert c.delete(f"/api/crests/{cid}").status_code == 404


def test_from_url_stores_and_lists(tmp_path):
    with make(tmp_path, lambda url: SVG) as c:
        s = c.post("/api/team/guest/logo/url", json={"url": "https://a.example/c.svg"}).json()
        assert s["guest"]["logo_url"]
        assert c.get("/api/crests").json()[0]["type"] == "image/svg+xml"


def test_from_url_errors_are_4xx_with_message(tmp_path):
    def boom(url):
        raise crests.FetchError(400, "Adresse nicht erlaubt (nur öffentliche Server)")
    with make(tmp_path, boom) as c:
        r = c.post("/api/team/guest/logo/url", json={"url": "http://10.0.0.1/x.png"})
        assert r.status_code == 400 and "nicht erlaubt" in r.json()["detail"]
    with make(tmp_path, lambda url: b"<html>no</html>") as c:
        assert c.post("/api/team/guest/logo/url", json={"url": "https://a.example/x"}).status_code == 415
    with make(tmp_path, lambda url: b"<svg><script>1</script></svg>") as c:
        r = c.post("/api/team/guest/logo/url", json={"url": "https://a.example/x"})
        assert r.status_code == 415 and c.get("/api/crests").json() == []
    with make(tmp_path, lambda url: PNG + b"0" * crests.MAX_BYTES) as c:
        assert c.post("/api/team/guest/logo/url", json={"url": "https://a.example/x"}).status_code == 413


def test_real_fetcher_refuses_loopback_without_network(tmp_path):
    with make(tmp_path) as c:   # default fetcher: refuses before any connection is made
        r = c.post("/api/team/home/logo/url", json={"url": "http://127.0.0.1:1/x.png"})
        assert r.status_code == 400


# ---- review fixes: hard total deadline while reading, svg tricks, library ceiling ------------------------------

import socketserver
import threading
import time

from stadionuhr import crests as crests_mod


class _Drip(socketserver.BaseRequestHandler):
    """Loopback server that answers slowly: ``mode`` is "headers" (drips the status line) or "body" (drips the body)."""

    def handle(self):
        self.request.recv(4096)
        try:
            if self.server.mode == "headers":
                for ch in b"HTTP/1.0 200 OK\r\nContent-Type: image/png\r\n\r\n":
                    self.request.sendall(bytes([ch]))
                    time.sleep(0.15)
            else:
                self.request.sendall(b"HTTP/1.0 200 OK\r\nContent-Type: image/png\r\n\r\n")
                for _ in range(200):
                    self.request.sendall(b"x")
                    time.sleep(0.15)
        except OSError:
            pass


@pytest.mark.parametrize("mode", ["headers", "body"])
def test_total_timeout_holds_against_a_slow_drip_server(monkeypatch, mode):
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Drip)
    srv.daemon_threads, srv.mode = True, mode
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    monkeypatch.setattr(crests_mod, "TOTAL_TIMEOUT", 0.6)

    def connect(scheme, host, ip, _port, path, left):          # loopback only: the public-IP check is bypassed by the resolver
        return crests_mod.real_connect("http", host, "127.0.0.1", port, path, left)

    t0 = time.monotonic()
    try:
        with pytest.raises(crests_mod.FetchError) as e:
            crests_mod.fetch_image("http://a.example/x.png", resolver=resolver(PUB), connect=connect)
        elapsed = time.monotonic() - t0               # measured before the server shutdown (which can take a poll interval)
    finally:
        srv.shutdown()
        srv.server_close()
    assert e.value.status == 504
    assert elapsed < 1.5


@pytest.mark.parametrize("bad", [
    b"<svg xmlns:s='http://www.w3.org/2000/svg'><s:script>alert(1)</s:script></svg>",
    b'<svg><set attributeName="href" to="jav&#x61;script:alert(1)"/></svg>',
    b'<svg><a href="jav&#97;script:alert(1)"/></svg>',
    b'<svg><animate attributeName="xlink:href" values="#a"/></svg>',
    b'<svg xmlns:x="http://www.w3.org/2000/svg"><circle x:onclick="a()"/></svg>',
])
def test_svg_safety_prefixed_elements_and_entity_encoded_values(bad):
    assert not crests_mod.svg_is_safe(bad)


def test_unsafe_svg_upload_may_be_a_team_logo_but_is_not_added_to_the_library(tmp_path):
    bad = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    with make(tmp_path) as c:
        assert c.post("/api/team/home/logo", files={"file": ("x.svg", bad, "image/svg+xml")}).status_code == 200
        assert c.get("/api/crests").json() == []
        assert c.post("/api/team/guest/logo", files={"file": ("x.svg", SVG, "image/svg+xml")}).status_code == 200
        assert len(c.get("/api/crests").json()) == 1


@pytest.mark.parametrize("with_dir", [True, False])
def test_library_is_capped_at_50_and_never_drops_a_crest_that_is_a_team_logo(tmp_path, with_dir):
    def png(i):
        return b"\x89PNG\r\n\x1a\n" + str(i).encode().ljust(32, b"x")
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path if with_dir else None,
                               trusted_hosts={"testclient"})) as c:
        c.post("/api/team/home/logo", files={"file": ("a.png", png(0), "image/png")})     # the oldest, but home's crest
        first = c.get("/api/crests").json()[0]["id"]
        for i in range(1, 60):
            c.post("/api/team/guest/logo", files={"file": ("a.png", png(i), "image/png")})
            time.sleep(0.002 if with_dir else 0)
        lib = c.get("/api/crests").json()
        assert len(lib) == 50
        assert first in [x["id"] for x in lib]                                           # still set as home's logo
        assert png(59) == c.get(lib[0]["url"]).content                                   # newest first, newest kept


@pytest.mark.parametrize("bad", [
    '<?xml version="1.0" encoding="UTF-16"?><svg><circle/></svg>'.encode("utf-16"),
    b'<?xml version="1.0" encoding="UTF-16"?><svg><circle/></svg>',
    b'<?xml version="1.0" encoding="iso-8859-1"?><svg><circle/></svg>',
    b"\xff\xfe<\x00s\x00v\x00g\x00>\x00",
])
def test_svg_with_a_non_utf8_declaration_or_bom_is_refused(bad):
    assert not crests_mod.svg_is_safe(bad)


@pytest.mark.parametrize("ok", [
    b'<?xml version="1.0" encoding="UTF-8"?><svg><circle/></svg>',
    b"\xef\xbb\xbf<?xml version='1.0' encoding='us-ascii'?><svg><circle/></svg>",
    b'<?xml version="1.0"?><svg><circle/></svg>',
])
def test_svg_with_a_utf8_or_ascii_declaration_is_accepted(ok):
    assert crests_mod.svg_is_safe(ok)


# ---- final round: a body shorter than its Content-Length is never a complete image ---------------------------------

class _Short(socketserver.BaseRequestHandler):
    """Declares 407 bytes, sends 203 and closes."""

    def handle(self):
        self.request.recv(4096)
        try:
            self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: image/png\r\nContent-Length: 407\r\n"
                                 b"Connection: close\r\n\r\n" + b"x" * 203)
        except OSError:
            pass


def short_server():
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Short)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_a_body_shorter_than_the_declared_content_length_is_an_error_on_a_real_socket():
    srv = short_server()
    port = srv.server_address[1]

    def connect(scheme, host, ip, _port, path, left):
        return crests_mod.real_connect("http", host, "127.0.0.1", port, path, left)
    try:
        with pytest.raises(crests_mod.FetchError) as e:
            crests_mod.fetch_image("http://a.example/x.png", resolver=resolver(PUB), connect=connect)
    finally:
        srv.shutdown()
        srv.server_close()
    assert e.value.status == 502
