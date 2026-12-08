"""`serve --mock` for tests/light_check_243_check.mjs (issue #243): the normal mock server plus a tiny control port for
the Daslight simulator (switch the show, read what it received). ``--no-lights`` serves without any Daslight PC.
Usage: python tests/light_check_243_serve.py CONTROL_PORT [--no-lights] <serve arguments>"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from stadionuhr import cli
from stadionuhr.lights import service as service_mod

port = int(sys.argv[1])
no_lights = "--no-lights" in sys.argv
args = [a for a in sys.argv[2:] if a != "--no-lights"]
box = {}
orig = service_mod.LightService.with_simulator.__func__


def patched(cls, settings, sim=None, **kw):
    if no_lights:
        return cls(settings)
    svc = orig(cls, settings, sim, **kw)
    box["sim"] = svc.simulator
    return svc


service_mod.LightService.with_simulator = classmethod(patched)


class Control(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
        sim = box.get("sim")
        if u.path == "/show":
            sim.set_show(q["name"])
        elif u.path == "/project":
            sim.set_project(q["name"])
        out = {"on": sim.on_buttons() if sim else [], "updates": sim.updates if sim else []}
        body = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)


srv = ThreadingHTTPServer(("127.0.0.1", port), Control)
threading.Thread(target=srv.serve_forever, daemon=True).start()
sys.argv = ["stadionuhr", "serve", *args]
cli.main()
