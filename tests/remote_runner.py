"""Run the normal CLI with the remote routes mounted (server.py is not wired yet).

  REMOTE_TOKEN=abc python3 tests/remote_runner.py serve --mock --http-port 8096 --host 127.0.0.1 --data /tmp/x
"""

import os
import sys

import stadionuhr.server as server
from stadionuhr.remote import mount_remote

_create_app = server.create_app


def create_app(engine, *args, **kwargs):
    app = _create_app(engine, *args, **kwargs)
    hub = mount_remote(app, engine, token=os.environ.get("REMOTE_TOKEN"))
    print(f"remote pairing token: {hub.token}", flush=True)
    return app


server.create_app = create_app

if __name__ == "__main__":
    from stadionuhr.cli import main

    sys.exit(main())
