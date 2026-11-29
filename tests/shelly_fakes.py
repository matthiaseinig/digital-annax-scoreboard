"""A strict fake Shelly on 127.0.0.1 (a real local HTTP server, no other network): both generations, the login of each
(Gen1 Basic, Gen2 digest SHA-256 with a server-issued nonce), a delay for the timeout test, a trickle (one byte of the
answer per ``trickle`` seconds) for the deadline test, and another 401 challenge (``challenge``) for the downgrade tests.
Strict like the device: an unknown path, a missing or extra query parameter, a wrong value or a non-GET method is refused (404/400/405), so a
controller that builds a wrong request fails instead of passing."""
from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


class FakeShelly:
    def __init__(self, gen=2, channels=1, password=None, delay=0.0, on=False, realm="shellyplus1-aabbccddeeff",
                 trickle=0.0, challenge=None):
        self.gen, self.channels, self.password, self.delay, self.realm = gen, channels, password, delay, realm
        self.trickle, self.challenge = trickle, challenge
        self.state = [on] * channels
        self.requests: list[dict] = []           # {path, auth: bool, scheme: "Basic" | "Digest" | None, status}
        self.fail_next = 0                        # answer the next n requests with 503
        self.drop_next = 0                        # close the next n connections without an answer
        self.nonce = "5f0c1b2a9d8e7f60"
        self._mu = threading.Lock()
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *a):
                pass

            def do_GET(self):
                fake._handle(self)

            do_POST = do_PUT = do_DELETE = do_HEAD = lambda self: fake._send(self, 405, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)

    def count(self, prefix=""):
        with self._mu:
            return sum(1 for r in self.requests if r["path"].startswith(prefix))

    # ---- the device -------------------------------------------------------------------------------------------------
    def _send(self, h, status, body, headers=None):
        raw = json.dumps(body).encode()
        h.send_response(status)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            h.send_header(k, v)
        h.end_headers()
        if not self.trickle:
            h.wfile.write(raw)
            return
        try:
            for i in range(len(raw)):
                h.wfile.write(raw[i:i + 1])
                h.wfile.flush()
                time.sleep(self.trickle)
        except OSError:          # the client gave up (its deadline): nothing more to send
            h.close_connection = True

    def _log(self, h, status):
        with self._mu:
            got = h.headers.get("Authorization")
            self.requests.append({"path": h.path, "auth": got is not None, "scheme": got.split(" ")[0] if got else None,
                                  "status": status})

    def _auth_ok(self, h) -> bool:
        if not self.password:
            return True
        got = h.headers.get("Authorization", "")
        if self.gen == 1:
            want = "Basic " + base64.b64encode(f"admin:{self.password}".encode()).decode()
            return got == want
        if not got.startswith("Digest "):
            return False
        import re
        p = {k.lower(): v.strip('"') for k, v in re.findall(r'([A-Za-z]+)=("[^"]*"|[^,\s]+)', got[7:])}
        if (p.get("username"), p.get("realm"), p.get("nonce"), p.get("algorithm"), p.get("qop")) != ("admin", self.realm, self.nonce, "SHA-256", "auth"):
            return False
        if p.get("uri") != h.path:
            return False
        sha = lambda s: hashlib.sha256(s.encode()).hexdigest()  # noqa: E731
        ha1, ha2 = sha(f"admin:{self.realm}:{self.password}"), sha(f"GET:{h.path}")
        return p.get("response") == sha(f"{ha1}:{self.nonce}:{p.get('nc')}:{p.get('cnonce')}:auth:{ha2}")

    def _handle(self, h):
        with self._mu:
            drop, self.drop_next = self.drop_next > 0, max(0, self.drop_next - 1)
            fail, self.fail_next = self.fail_next > 0, max(0, self.fail_next - 1)
        if drop:
            self._log(h, 0)
            h.close_connection = True
            h.connection.close()
            return
        if self.delay:
            time.sleep(self.delay)
        if fail:
            self._log(h, 503)
            return self._send(h, 503, {})
        if not self._auth_ok(h):
            self._log(h, 401)
            hdr = {}
            if self.challenge:
                hdr["WWW-Authenticate"] = self.challenge
            elif self.gen == 2:
                hdr["WWW-Authenticate"] = (f'Digest qop="auth", realm="{self.realm}", nonce="{self.nonce}", '
                                           'algorithm=SHA-256')
            else:
                hdr["WWW-Authenticate"] = 'Basic realm="shelly1"'
            return self._send(h, 401, {}, hdr)
        u = urlsplit(h.path)
        q = {k: v for k, v in parse_qs(u.query, keep_blank_values=True, strict_parsing=bool(u.query)).items()}
        status, body = self._route(u.path, q)
        self._log(h, status)
        self._send(h, status, body)

    def _channel(self, q, key):
        v = q.get(key, [None])
        if len(v) != 1 or not (v[0] or "").isdigit() or int(v[0]) >= self.channels:
            return None
        return int(v[0])

    def _route(self, path, q):
        if self.gen == 1:
            parts = path.strip("/").split("/")
            if len(parts) != 2 or parts[0] != "relay" or not parts[1].isdigit() or int(parts[1]) >= self.channels:
                return 404, {}
            ch = int(parts[1])
            if q:
                if set(q) != {"turn"} or q["turn"] not in (["on"], ["off"]):
                    return 400, {}
                self.state[ch] = q["turn"] == ["on"]
            return 200, {"ison": self.state[ch], "has_timer": False, "overpower": False, "source": "http"}
        if path == "/rpc/Switch.GetStatus":
            ch = self._channel(q, "id")
            if set(q) != {"id"} or ch is None:
                return 400, {"code": -105, "message": "Argument 'id', value 'x' not found!"}
            return 200, {"id": ch, "source": "HTTP", "output": self.state[ch], "apower": 0.0}
        if path == "/rpc/Switch.Set":
            ch = self._channel(q, "id")
            if set(q) != {"id", "on"} or ch is None or q["on"] not in (["true"], ["false"]):
                return 400, {"code": -105, "message": "bad argument"}
            was, self.state[ch] = self.state[ch], q["on"] == ["true"]
            return 200, {"was_on": was}
        return 404, {}
