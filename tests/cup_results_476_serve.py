"""A clock server for tests/cup_results_476_check.mjs (#476): the real app on 127.0.0.1:<port> on the second day of the cup (rink time
07:55, HockeyOnline's time 08:03), enrolled at the fake HockeyOnline of 9.14 (tests/ho_cup_offer_fakes.py) and the public plan of
tests/test_cup_394.py, nothing on the network. Prints "READY", then reads one command per line from stdin and answers "OK" (or a line
of JSON):

    OFFLINE / ONLINE        hockey-online unreachable or back
    OLD / NEW               a Worker without the routes of 9.14 (404) or with them
    RINK 08:20              hockey-online's time of day on 29.12.
    DAY 2026-12-31T10:00    the clock's own date and time (rink time), for the start page after the cup (#477)
    QR u11-g2 1 1           a helper enters a result by QR code
    LIVE u11-g2 2 1 5       hockey-online's score of a game with its rev, as the cup-live poller puts it (#550)
    PHONE u11-g2 2 1 5      a scorer phone's score at hockey-online, listed in cup-live from now on (#554; U11_LIVE=1)
    SWITCH ON / OFF         the live score switched on or off at the console (cup-live ``on``)

With ``U11_LIVE=1`` in the environment hockey-online has cup-live (9.15) with ``pollS`` 1; without it the route is 404 (an older
Worker), as for the checks of #476 and #550.
    POSTS                   the result bodies hockey-online received, as JSON
    ADDR                    whether an address of a code is on the card or in the state, as JSON

    python tests/cup_results_476_serve.py <port> <data dir>
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import uvicorn  # noqa: E402
from ho_cup_offer_fakes import RESULTS, FakeCupServer  # noqa: E402
from test_cup_394 import FakeCup, make_service  # noqa: E402
from test_cup_auto_link_394 import BASE, IDS  # noqa: E402

from stadionuhr.engine import Engine  # noqa: E402
from stadionuhr.server import create_app  # noqa: E402
from stadionuhr.state import Scoreboard  # noqa: E402
from stadionuhr.transport import MockTransport  # noqa: E402
from stadionuhr.wallclock import TZ  # noqa: E402


def ms(hhmm: str) -> int:
    return int(dt.datetime.fromisoformat(f"2026-12-29T{hhmm}").replace(tzinfo=TZ).timestamp() * 1000)


def main() -> None:
    port, data = int(sys.argv[1]), Path(sys.argv[2])
    ho = FakeCupServer(time.monotonic, fixtures=IDS)
    ho.results_on = True
    ho.live_on = os.environ.get("U11_LIVE") == "1"
    ho.live_poll_s = ho.live_idle_s = 1
    rink = {"at": "08:03"}
    ho.rink_ms = lambda: ms(rink["at"])
    device_id, token = ho.add_device()
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, data / "cap", data_dir=data / "data", cup_http=FakeCup(), sound=make_service(data / "snd"),
                     ho_device_kw={"base": BASE, "send": ho.send}, ho_results_kw={"tick_s": 0.1})
    app.state.config.set("ho_device", {"device_id": device_id, "token": token, "venue": ["Türkheim"], "label": "Türkheim", "base": BASE,
                                       "enrolled_at": "2026-12-20T10:00:00+00:00"})
    day = {"now": dt.datetime.fromisoformat("2026-12-29T07:55").replace(tzinfo=TZ)}
    engine.wallclock._now = lambda: day["now"]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(300):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=2).read()
            break
        except OSError:
            time.sleep(0.1)
    print("READY", flush=True)
    for line in sys.stdin:
        cmd, *arg = line.split()
        if cmd in ("OFFLINE", "ONLINE"):
            ho.reachable = cmd == "ONLINE"
        elif cmd in ("OLD", "NEW"):
            ho.results_on = cmd == "NEW"
        elif cmd == "RINK":
            rink["at"] = arg[0]
        elif cmd == "DAY":
            day["now"] = dt.datetime.fromisoformat(arg[0]).replace(tzinfo=TZ)
        elif cmd == "QR":
            ho.qr_result(arg[0], int(arg[1]), int(arg[2]))
        elif cmd == "LIVE":
            app.state.cup_score_state(arg[0], int(arg[1]), int(arg[2]), int(arg[3]))
        elif cmd == "PHONE":
            ho.live[arg[0]] = [int(arg[1]), int(arg[2]), int(arg[3])]
        elif cmd == "SWITCH":
            ho.live_switch = arg[0] == "ON"
        elif cmd == "POSTS":
            print(json.dumps([json.loads(r["body"]) for r in ho.requests if r["path"] == RESULTS]), flush=True)
            continue
        elif cmd == "ADDR":
            card = data / "data" / "cup-results.json"
            text = (card.read_text("utf-8") if card.exists() else "") + json.dumps(engine.state())     # the cup's state (api_cup.py)
            print(json.dumps({"address": "ergebnis/" in text}), flush=True)
            continue
        print("OK", flush=True)
    server.should_exit = True
    time.sleep(0.5)


if __name__ == "__main__":
    main()
