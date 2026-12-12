"""A clock server for tests/ho_relay_info_335_check.mjs (#335): the real app on 127.0.0.1:<port> with the fake relay
speaking tk.v3 and the fake hockey-online (crests), nothing on the network. Once up it pairs, the virtual host sends a
game info with both rosters, and the script prints "READY". On a line "UPDATE" on stdin the host sends revision 2 (the
guest renamed and recoloured).

    python tests/ho_relay_info_serve.py <port> <data dir>
"""
from __future__ import annotations

import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import uvicorn  # noqa: E402
from ho_fakes import FakeHo  # noqa: E402
from ho_relay_fakes import FakeRelay, wait_for  # noqa: E402

from stadionuhr.engine import Engine  # noqa: E402
from stadionuhr.server import create_app  # noqa: E402
from stadionuhr.state import Scoreboard  # noqa: E402
from stadionuhr.transport import MockTransport  # noqa: E402

GAME = "6f1c2a3e-4b5d-4e6f-8a7b-9c0d1e2f3a4b"


def team(name, short, bg, logo=None):
    return {"name": name, "short": short, "bg": bg, "ink": "#ffffff", "logo": logo}


def roster(rev, side, players):
    return {"t": "roster", "rev": rev, "team": side, "part": 1, "parts": 1,
            "players": [{"n": n, "name": name, "pos": pos} for n, name, pos in players]}


ROSTERS = {"home": [(1, "Max Keller", "G"), (17, "Lukas Brandl", "F"), (4, "Jonas Weiß", "D")],
           "guest": [(30, "Tim Huber", "G"), (9, "Felix Maier", "F")]}


def main() -> None:
    port, data = int(sys.argv[1]), Path(sys.argv[2])
    fake = FakeRelay()
    fake.v2 = fake.v3 = True
    app = create_app(Engine(MockTransport(), Scoreboard()), data / "cap", data_dir=data, ho_http=FakeHo(),
                     ho_relay_kw={"base": fake.base, "ws_base": fake.ws_base, "sample_s": 0.05, "ping_first_s": 0.05,
                                  "backoff": (0.1, 0.2)})
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def call(method, path, body=None):
        req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read() or b"null")
    wait_for(lambda: _up(call), timeout=20, what="server up")
    _link, code = fake.create_link()
    call("POST", "/api/ho/relay/pair", {"code": code})
    wait_for(lambda: call("GET", "/api/ho/relay/status")["state"] == "online", what="online")
    home = team("EV Füssen", "EVF", "#c8102e", "/logos/team/11.png")
    fake.host_game_info({"t": "game-info", "rev": 1, "game": GAME, "home": home,
                         "guest": team("ESV Türkheim", "ESVT", "#f2c500", "/logos/team/12.png"), "rosters": 2},
                        [roster(1, s, ROSTERS[s]) for s in ("home", "guest")])
    print("READY", flush=True)
    for line in sys.stdin:
        if line.strip() == "UPDATE":
            fake.host_game_info({"t": "game-info", "rev": 2, "game": GAME, "home": home,
                                 "guest": team("ESV Türkheim II", "ESV2", "#08255a", "/logos/team/12.png"), "rosters": 2},
                                [roster(2, s, ROSTERS[s]) for s in ("home", "guest")])
            print("UPDATED", flush=True)
    server.should_exit = True
    time.sleep(0.5)
    fake.close()


def _up(call) -> bool:
    try:
        call("GET", "/api/state")
        return True
    except OSError:
        return False


if __name__ == "__main__":
    main()
