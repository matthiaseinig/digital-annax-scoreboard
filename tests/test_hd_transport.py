"""The hockeydata transport on a real loopback socket (#247): complete answers with ``Connection: close`` are read in
full, and the operator sees a specific German message for offline, timeout and HTTP status, never errno text.
No request leaves the machine: the server is on 127.0.0.1 behind the public-IP check, DNS is a fake table."""
import errno
import json
import socket
import socketserver
import threading

import pytest

from stadionuhr import crests, hdindex
from stadionuhr.hdindex import HdError, HdHttp, HdIndex, HdTimeout

KEY = "test-key-not-real"
PUBLIC_IP = "93.184.216.34"
BAYERNLIGA = next(d["id"] for d in HdIndex(key="").search_leagues("bayernliga"))
STANDINGS = {"statusId": 1, "data": {"rows": [
    {"teamId": 101, "teamLongname": "EV Füssen", "teamShortname": "EVF"},
    {"teamId": 102, "teamLongname": "ESC Dorfen", "teamShortname": "ESC"}]}}


class _Answer(socketserver.BaseRequestHandler):
    """Answers every request with ``server.body`` in the framing ``server.mode``: "close" (Content-Length and
    Connection: close, what api.hockeydata.net sends), "keepalive" (Content-Length only), "chunked" (chunked and
    Connection: close), "eof" (no length, the body ends when the socket closes). Records the request heads."""

    def handle(self):
        head = self.request.recv(65536)
        self.server.heads.append(head)
        body, mode = self.server.body, self.server.mode
        lines = [b"HTTP/1.1 200 OK", b"Content-Type: application/json"]
        if mode == "chunked":
            lines += [b"Transfer-Encoding: chunked", b"Connection: close"]
            half = len(body) // 2
            payload = b"".join(b"%x\r\n%s\r\n" % (len(p), p) for p in (body[:half], body[half:]) if p) + b"0\r\n\r\n"
        else:
            if mode != "eof":
                lines.append(b"Content-Length: %d" % len(body))
            if mode in ("close", "eof"):
                lines.append(b"Connection: close")
            payload = body
        try:
            self.request.sendall(b"\r\n".join(lines) + b"\r\n\r\n" + payload)
        except OSError:
            pass


@pytest.fixture
def server():
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Answer)
    srv.daemon_threads, srv.heads, srv.mode = True, [], "close"
    srv.body = json.dumps(STANDINGS).encode()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _resolver(host, port, type=0):           # noqa: A002 (the keyword of socket.getaddrinfo)
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, port))]


def loopback_http(srv) -> HdHttp:
    port = srv.server_address[1]

    def connect(scheme, host, ip, _port, path, timeout_left, **kw):      # loopback only, behind the public-IP check
        assert ip == PUBLIC_IP
        return crests.real_connect("http", host, "127.0.0.1", port, path, timeout_left, **kw)
    return HdHttp({"api.hockeydata.net", "my.hockeyonline.app"}, resolver=_resolver, connect=connect)


# ---- #247: "Verbindung fehlgeschlagen: [Errno 9] Bad file descriptor" ---------------------------------------------

@pytest.mark.parametrize("mode", ["close", "keepalive", "chunked", "eof"])
def test_a_complete_answer_is_read_in_full_whatever_the_framing(server, mode):
    """With "Connection: close" http.client closes the socket as soon as the last body byte is read; the next read
    must report the end of the body, not touch the closed socket (EBADF)."""
    server.mode = mode
    r = loopback_http(server)("https://api.hockeydata.net/data/ebel/Standings?x=1", {"Accept": "application/json"})
    assert r.status == 200 and json.loads(r.body) == STANDINGS


@pytest.mark.parametrize("size", [10, 16384, 16385, 100_000])
def test_bodies_around_the_read_size_are_complete(server, size):
    server.body = b"x" * size
    assert loopback_http(server)("https://api.hockeydata.net/x").body == server.body


def test_opening_two_leagues_after_each_other_works_on_a_real_socket(server):
    """The rink case: the league list (offline catalogue) shows, opening a league loads its teams; then another."""
    ix = HdIndex(key=KEY, http=loopback_http(server))
    first = ix.league(BAYERNLIGA)
    other = next(d["id"] for d in ix.search_leagues("") if d["id"] != BAYERNLIGA)
    second = ix.league(other)
    assert [t["name"] for t in first["teams"]] == ["ESC Dorfen", "EV Füssen"]
    assert second["teams"] == first["teams"] and len(server.heads) == 2


def test_the_request_carries_referer_and_key_parameter_but_nothing_logs_the_key(server, caplog):
    caplog.set_level("DEBUG")
    HdIndex(key=KEY, http=loopback_http(server)).league(BAYERNLIGA)
    head = server.heads[0].decode()
    assert "\r\nReferer: " + hdindex.HD_REFERER + "\r\n" in head
    assert "apiKey=" + KEY in head.split("\r\n", 1)[0]
    assert KEY not in caplog.text


def test_a_crest_download_with_connection_close_is_complete(server):
    server.body = b"\x89PNG\r\n\x1a\n" + b"p" * 500
    port = server.server_address[1]

    def connect(scheme, host, ip, _port, path, left, **kw):
        return crests.real_connect("http", host, "127.0.0.1", port, path, left, **kw)
    out = crests.fetch_image("http://a.example/x.png", resolver=_resolver, connect=connect)
    assert out == server.body


# ---- German, specific messages: offline, timeout, HTTP status; never errno text ------------------------------------

def _fail_resolver(exc):
    def resolve(*_a, **_k):
        raise exc
    return resolve


def _fail_connect(exc):
    def connect(*_a, **_k):
        raise exc
    return connect


def _ok_connect(*_a, **_k):
    raise AssertionError("not reached")


@pytest.mark.parametrize("exc", [socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided"),
                                 socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")])
def test_no_dns_is_reported_as_no_internet(exc):
    http = HdHttp({"api.hockeydata.net"}, resolver=_fail_resolver(exc), connect=_ok_connect)
    with pytest.raises(HdError) as e:
        http("https://api.hockeydata.net/x")
    assert e.value.status == 503
    assert e.value.message == hdindex.MSG_OFFLINE.format(server="hockeydata")


@pytest.mark.parametrize("exc", [ConnectionRefusedError(errno.ECONNREFUSED, "refused"),
                                 OSError(errno.ENETUNREACH, "Network is unreachable"),
                                 OSError(errno.EHOSTUNREACH, "No route to host")])
def test_no_route_is_reported_as_no_internet(exc):
    http = HdHttp({"my.hockeyonline.app"}, resolver=_resolver, connect=_fail_connect(exc))
    with pytest.raises(HdError) as e:
        http("https://my.hockeyonline.app/x")
    assert e.value.message == hdindex.MSG_OFFLINE.format(server="hockey-online") and e.value.status == 503


def test_a_timeout_names_the_server_and_the_limit():
    http = HdHttp({"api.hockeydata.net"}, resolver=_resolver, connect=_fail_connect(TimeoutError("timed out")))
    with pytest.raises(HdTimeout) as e:
        http("https://api.hockeydata.net/x")
    assert e.value.message == hdindex.MSG_TIMEOUT.format(server="hockeydata", seconds=int(hdindex.REQUEST_TIMEOUT))


@pytest.mark.parametrize("exc", [OSError(errno.EBADF, "Bad file descriptor"),
                                 ConnectionResetError(errno.ECONNRESET, "Connection reset by peer"),
                                 OSError(errno.EPIPE, "Broken pipe")])
def test_other_transport_errors_carry_no_errno_text(exc):
    http = HdHttp({"api.hockeydata.net"}, resolver=_resolver, connect=_fail_connect(exc))
    with pytest.raises(HdError) as e:
        http("https://api.hockeydata.net/x")
    assert e.value.message == hdindex.MSG_BROKEN.format(server="hockeydata")
    assert "Errno" not in e.value.message and "descriptor" not in e.value.message


def test_an_http_status_is_named_in_german():
    class Net:
        def __call__(self, url, headers=None, max_bytes=0):
            return hdindex.Resp(418, None, b"")
    with pytest.raises(HdError) as e:
        HdIndex(key=KEY, http=Net()).league(BAYERNLIGA)
    assert e.value.message == "hockeydata antwortet mit HTTP-Status 418"


def test_offline_keeps_the_cached_index_working(tmp_path, server):
    path = tmp_path / "hd-teams.json"
    HdIndex(path, key=KEY, http=loopback_http(server)).league(BAYERNLIGA)
    offline = HdHttp({"api.hockeydata.net"}, resolver=_fail_resolver(socket.gaierror(socket.EAI_AGAIN, "x")),
                     connect=_ok_connect)
    ix = HdIndex(path, key=KEY, http=offline)
    assert ix.league(BAYERNLIGA)["cached"] is True
    assert [t["name"] for t in ix.search("füssen")] == ["EV Füssen"]
    with pytest.raises(HdError) as e:
        ix.league(BAYERNLIGA, refresh=True)
    assert e.value.message == hdindex.MSG_OFFLINE.format(server="hockeydata")


# ---- #247: the keyless hockey-online route answers {"data": ..., "meta": ...} (its gateway.ts since the start) -------

HO_STANDINGS = {"data": {"divisionId": 21852, "official": True, "rows": [
    {"rank": 1, "team": {"id": 20414, "name": "ESV Türkheim", "shortName": "TÜR", "logo": "/logos/team/20414.png"}},
    {"rank": 2, "team": {"id": 55262, "name": "EV Pfronten", "shortName": "PFR", "logo": "/logos/team/55262.png"}}]},
    "meta": {"source": "hockeydata"}}
HO_SCHEDULE = {"data": {"divisionId": 21852, "containsLiveGames": False, "games": [
    {"id": "2cf2755c-3d51-4747-b4d7-0a46771359f3", "home": {"id": 55262, "name": "EV Pfronten", "shortName": "PFR"},
     "away": {"id": 20414, "name": "ESV Türkheim", "shortName": "TÜR"}}]}, "meta": {}}


class _Routes:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, url, headers=None, max_bytes=0):
        self.calls.append(url)
        for part, body in self.routes.items():
            if part in url:
                return hdindex.Resp(200, None, json.dumps(body).encode())
        return hdindex.Resp(404, None, b"")


@pytest.mark.parametrize("routes", [{"/standings": HO_STANDINGS},
                                    {"/standings": {"data": {"rows": []}}, "/schedule": HO_SCHEDULE}])
def test_the_keyless_route_reads_the_data_envelope(routes):
    net = _Routes(routes)
    r = HdIndex(key="", http=net, ho_base="https://ho.example").league(BAYERNLIGA)
    assert [(t["id"], t["name"], t["short"]) for t in r["teams"]] == [(20414, "ESV Türkheim", "TÜR"),
                                                                       (55262, "EV Pfronten", "PFR")]
    assert all("api.hockeydata.net" not in u for u in net.calls)
