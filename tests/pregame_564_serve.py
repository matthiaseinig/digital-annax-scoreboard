"""The mock server for tests/pregame_564_check.mjs: start_adopt_437_serve.py (synchronised clock at 20:00, a loaded Eisplan, so the
pregame page carries its Eisplan card as at the rink) with fictional teams only.

The panel is 127.0.0.1, the only address trusted as the panel itself here. The same port also listens on ::1, which this server does
not trust: the check's "phone" comes from there, a client that is a viewer until it scans the pairing code (#564 round 1).

    python tests/pregame_564_serve.py PORT DATA_DIR"""
import socket

import uvicorn

import start_adopt_437_serve as base
from stadionuhr import auth

base.TODAY = [("Spieltermin: Senioren Beispielheim - Musterstadt Spielbeginn: 23:55", "0005", "2359")]
base.TOMORROW = []
auth.LOCAL_HOSTS = frozenset({"127.0.0.1"})      # read when the app is made: ::1 is another device here


def listen(family: int, host: str, port: int) -> socket.socket:
    s = socket.socket(family, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if family == socket.AF_INET6:
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    s.bind((host, port))
    return s


def run(app, host: str, port: int, **kw) -> None:
    """``uvicorn.run`` as cli.py calls it, on both loopback addresses (never on a network address)."""
    socks = [listen(socket.AF_INET, "127.0.0.1", int(port)), listen(socket.AF_INET6, "::1", int(port))]
    uvicorn.Server(uvicorn.Config(app, host=host, port=int(port), **kw)).run(sockets=socks)


uvicorn.run = run

if __name__ == "__main__":
    base.main()
