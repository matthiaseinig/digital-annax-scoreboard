"""A clock server for tests/signage_code_460_check.mjs (#460 AC2): the real app on 127.0.0.1:<port> with a fake signage
screen on 127.0.0.1 (tests/signage_fakes.py), nothing else on the network. Prints "READY"; on a line "DUMP" it prints the
pairing codes the screen received as JSON.

    python tests/signage_code_460_serve.py <port> <data dir>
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
from signage_fakes import FakeScreen  # noqa: E402

from stadionuhr.engine import Engine  # noqa: E402
from stadionuhr.server import create_app  # noqa: E402
from stadionuhr.signage import Client  # noqa: E402
from stadionuhr.state import Scoreboard  # noqa: E402
from stadionuhr.transport import MockTransport  # noqa: E402


def main() -> None:
    port, data = int(sys.argv[1]), Path(sys.argv[2])
    screen = FakeScreen()
    app = create_app(Engine(MockTransport(), Scoreboard()), data / "cap", data_dir=data)
    app.state.signage.client = Client(port=screen.port, allow_loopback=True, resolver=lambda h: ["127.0.0.1"])
    app.state.signage.allow_loopback = True
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(200):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=2).read()
            break
        except OSError:
            time.sleep(0.1)
    print("READY", flush=True)
    for line in sys.stdin:
        if line.strip() == "DUMP":
            print("CODES " + json.dumps([r["body"]["code"] for r in screen.calls("POST", "/lan/v1/pair")]), flush=True)
    server.should_exit = True
    time.sleep(0.5)
    screen.close()


if __name__ == "__main__":
    main()
