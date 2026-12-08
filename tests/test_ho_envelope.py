"""hockey-online answer shapes on the device (#247 follow-up). Fakes and loopback only, no live network.

hockey-online's /api/hd/v1 gateway answers every success as {"data": <value>, "meta": {...}} (hockeyonline
worker/src/hd/gateway.ts, answer()); /api/live/v1/<publicId> answers {snapshot, receivedAt, serverNow, streamSource}
without an envelope (worker/src/live/live.ts). The readers accept the envelope and the bare value."""
import socket
import socketserver
import threading

import pytest
from ho_fakes import BASE, GAME_UUID, FakeHo, report, schedule_game, schedule_rows

from stadionuhr import crests
from stadionuhr.ho import parse
from stadionuhr.ho.client import HoClient, HoError, HoHttp


def wrapped(value):
    return {"data": value, "meta": {"source": "hockeydata", "fetchedAt": 0, "stale": False, "maxAge": 60, "live": False}}


@pytest.mark.parametrize("shape", [wrapped, lambda v: v], ids=["envelope", "bare"])
def test_schedule_reads_both_shapes(shape):
    games = parse.read_schedule(shape(schedule_rows(schedule_game())))
    assert [g["uuid"] for g in games] == [GAME_UUID] and games[0]["venue"] == "Eisstadion Nordstadt"


@pytest.mark.parametrize("kind", ["report", "pregame"])
@pytest.mark.parametrize("shape", [wrapped, lambda v: v], ids=["envelope", "bare"])
def test_game_report_reads_both_shapes(shape, kind):
    r = parse.read_report(shape(report(kind=kind)))
    assert r["teams"]["home"]["name"] == "EV Nordstadt" and r["has_lineups"] is (kind == "report")


@pytest.mark.parametrize("bad", [{"data": None, "meta": {}}, {"data": [], "meta": {}}, {"data": {"games": "x"}},
                                 {"meta": {}}, None, []])
def test_an_envelope_without_the_value_is_still_a_bad_answer(bad):
    with pytest.raises(HoError):
        parse.read_schedule(bad)
    with pytest.raises(HoError):
        parse.read_report(bad)


def test_the_client_routes_with_the_gateway_envelope_end_to_end():
    fake = FakeHo()
    fake.schedules[5] = wrapped(schedule_rows(schedule_game()))
    fake.games[GAME_UUID] = wrapped(report())
    client = HoClient(BASE, http=fake)
    status, data, _ = client.schedule(5)
    assert status == 200 and [g["uuid"] for g in parse.read_schedule(data)] == [GAME_UUID]
    status, data, _ = client.report(GAME_UUID)
    assert status == 200 and parse.read_report(data)["teams"]["guest"]["name"] == "EC Südhafen"


# ---- the EBADF fix (crests._DeadlineResponse) also covers HoHttp, which uses crests.real_connect ----------------------

class _Close(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.recv(65536)
        body = self.server.body
        try:
            self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                                 b"Connection: close\r\n\r\n" % len(body) + body)
        except OSError:
            pass


def test_hohttp_reads_a_complete_answer_with_connection_close():
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Close)
    srv.daemon_threads, srv.body = True, b'{"data":{"games":[]},"meta":{}}'
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def resolver(host, p, type=0):            # noqa: A002 (the keyword of socket.getaddrinfo)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", p))]

    def connect(scheme, host, ip, _port, path, timeout_left, **kw):      # loopback only, behind the public-IP check
        return crests.real_connect("http", host, "127.0.0.1", port, path, timeout_left, **kw)
    try:
        r = HoHttp("my.hockeyonline.app", resolver=resolver, connect=connect)("https://my.hockeyonline.app/api/hd/v1/x")
    finally:
        srv.shutdown()
        srv.server_close()
    assert r.status == 200 and r.body == srv.body
