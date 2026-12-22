"""A strict fake signage screen on 127.0.0.1 (a real local HTTP server, no other network): the LAN API of the hockey-signage
Pi (docs/SIGNAGE.md). Pairing with a single-use code, a Bearer token on state and mode, a known list of mode names (an
unknown one is 400 "Unbekannter Modus."), a delay for the timeout test, a redirect switch and a failure counter.
Strict like the device: an unknown path, a wrong method or a missing or wrong token is refused, so a client that builds a
wrong request fails instead of passing."""
from __future__ import annotations

import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CODE = "ABCD2345"                       # synthetic pairing code (the agent's alphabet: no 0, 1, I, L, O)
MODES = ("game", "pregame", "eisdisco", "freier-lauf", "eiskunstlauf", "training")


class FakeScreen:
    def __init__(self, code=CODE, modes=MODES, delay=0.0, redirect=False, trickle=0.0):
        self.code, self.modes, self.delay, self.redirect = code, set(modes), delay, redirect
        self.put_delay = 0.0                      # an extra wait before a PUT /lan/v1/mode is applied (a mode change in flight)
        self.trickle = trickle                    # seconds between the bytes of an endless answer (0: normal answers)
        self.pair_status: int | None = None       # answer every pairing with this status (409: too many pairings)
        self.tokens: dict[str, str] = {}          # token -> token id
        self.mode: str | None = None              # the StadionUhr override now (None: cleared)
        self.minutes: int | None = None           # how long the override lasts (None: until cleared)
        self.requests: list[dict] = []            # {method, path, auth: bool, body, token}
        self.fail_next = 0                        # answer the next n requests with 503
        self.status_next: int | None = None       # answer the next request with this status and no data
        self.garbage_pair = False                 # a pairing answer that is not the contract's
        self._mu = threading.Lock()
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *a):
                pass

            def do_POST(self):
                fake._handle(self)

            do_PUT = do_DELETE = do_GET = do_POST

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)

    def calls(self, method=None, path=None):
        with self._mu:
            return [r for r in self.requests
                    if (method is None or r["method"] == method) and (path is None or r["path"] == path)]

    # ---- the device -------------------------------------------------------------------------------------------------
    def _send(self, h, status, body=None, headers=None):
        raw = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
        h.send_response(status)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            h.send_header(k, v)
        h.end_headers()
        h.wfile.write(raw)

    def _handle(self, h):
        n = int(h.headers.get("Content-Length") or 0)
        raw = h.rfile.read(n) if n else b""
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = "bad"
        auth = h.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else None
        with self._mu:
            self.requests.append({"method": h.command, "path": h.path, "auth": bool(auth), "body": body, "token": token,
                                  "host": h.headers.get("Host")})
        if self.delay:
            time.sleep(self.delay)
        if self.trickle:
            h.send_response(200)
            h.send_header("Content-Length", "100000")
            h.end_headers()
            try:
                for _ in range(1000):
                    h.wfile.write(b" ")
                    h.wfile.flush()
                    time.sleep(self.trickle)
            except OSError:
                pass
            return
        if self.redirect:
            return self._send(h, 302, None, {"Location": "/lan/v1/state"})
        if self.fail_next > 0:
            self.fail_next -= 1
            return self._send(h, 503, {"error": "Dienst nicht verfügbar."})
        if self.status_next is not None:
            status, self.status_next = self.status_next, None
            return self._send(h, status, {"error": "Fehler."})
        if h.path == "/lan/v1/pair":
            return self._pair(h, body)
        if h.path not in ("/lan/v1/mode", "/lan/v1/state"):
            return self._send(h, 404, {"error": "Nicht gefunden."})
        if token not in self.tokens:
            return self._send(h, 401, {"error": "Nicht angemeldet."})
        if h.path == "/lan/v1/state" and h.command == "GET":
            return self._send(h, 200, {"scene": "x", "reason": "playlist", "scenes": [], "modes": sorted(self.modes)})
        if h.path == "/lan/v1/mode" and h.command == "PUT":
            if not isinstance(body, dict) or set(body) - {"mode", "minutes"} or not isinstance(body.get("mode"), str):
                return self._send(h, 400, {"error": "Ungültige Eingabe."})
            minutes = body.get("minutes")
            if minutes is not None and not (isinstance(minutes, int) and not isinstance(minutes, bool) and 1 <= minutes <= 1440):
                return self._send(h, 400, {"error": "Ungültige Eingabe."})
            if body["mode"] not in self.modes:
                return self._send(h, 400, {"error": "Unbekannter Modus."})
            if self.put_delay:
                time.sleep(self.put_delay)
            self.mode, self.minutes = body["mode"], minutes
            return self._send(h, 200, {"ok": True})
        if h.path == "/lan/v1/mode" and h.command == "DELETE":
            self.mode = None
            return self._send(h, 200, {"ok": True})
        return self._send(h, 405, {"error": "Methode nicht erlaubt."})

    def _pair(self, h, body):
        if h.command != "POST":
            return self._send(h, 405, {"error": "Methode nicht erlaubt."})
        if not isinstance(body, dict) or set(body) != {"code", "name"} or not isinstance(body["name"], str):
            return self._send(h, 400, {"error": "Ungültige Eingabe."})
        if self.pair_status is not None:
            return self._send(h, self.pair_status, {"error": "Zu viele Kopplungen."})
        if self.garbage_pair:
            return self._send(h, 200, {"nope": 1})
        if self.code is None or body["code"] != self.code:
            return self._send(h, 403, {"error": "Code ungültig oder abgelaufen."})
        self.code = None                                  # single use
        token, token_id = secrets.token_urlsafe(32), secrets.token_hex(4)
        self.tokens[token] = token_id
        return self._send(h, 200, {"token": token, "tokenId": token_id})
