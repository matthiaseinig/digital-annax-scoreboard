"""A strict local fake of hockey-online's device routes over real HTTP on 127.0.0.1 (port 0), after hockey-online's
worker/src/tk/devices.ts and deviceSql.ts (tk-relay-protocol 9.3, 9.4 and 9.9, PR #1882). No real network.

* ``POST /api/tk/v1/devices/enroll`` ``{v:1, enrollCode, label?}``: an Origin header 403 ``origin``; not JSON 415
  ``media``; over 1 KB 413 ``too-large``; another key or a label that is not 1 to 60 characters 400 ``schema``; the code
  normalised (upper case, no spaces or ``-``, O as 0, I and L as 1) and not 16 Crockford characters 400 ``bad-code``; a
  wrong, used, expired or revoked code 404 ``not-found`` (one answer). 201 ``{deviceId, deviceToken, venue, label}``:
  ``venue`` the array of the owner's venue names, ``label`` the owner's (a label the device sends is ignored).
* ``DELETE /api/tk/v1/devices/self``: an Origin header 403; ``Authorization: Bearer`` not 43 base64url characters, an
  unknown or a revoked token 401 ``unauthorized``; else 204.
* Another device path 404 ``not-found``, a wrong method 405 ``method``.
* ``offers = False``: 404 ``offers-off`` on every device path, before anything else.
* ``fail_next = (status, body, headers)``: the next request gets that answer (429, 500).
* ``drop_next = True``: the next request is processed, then the connection is closed without an answer (a lost 201).

Everything the fake received is kept in ``requests`` (method, path, headers, body) so a test can check what went out.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CODE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{16}$")
TOKEN = re.compile(r"^[A-Za-z0-9_-]{43}$")
CROCK = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


class FakeDevices:
    def __init__(self):
        self.offers = True
        self.fail_next: tuple[int, bytes, dict] | None = None
        self.drop_next = False
        self.codes: dict[str, dict] = {}         # code -> {venue, label, expires, used}
        self.devices: dict[str, dict] = {}       # sha256(token) -> {id, venue, label, revoked}
        self.requests: list[dict] = []
        self.enroll_bodies: list[dict] = []
        self._lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):            # quiet
                pass

            def _answer(self, status: int, body: dict | None = None, headers: dict | None = None):
                raw = b"" if body is None else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Cache-Control", "no-store")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                if body is not None:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self, method: str):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                with fake._lock:
                    fake.requests.append({"method": method, "path": self.path, "headers": dict(self.headers),
                                          "body": body})
                    fail, fake.fail_next = fake.fail_next, None
                if fail is not None:
                    status, raw, headers = fail
                    self.send_response(status)
                    for k, v in headers.items():
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                if not self.path.startswith("/api/tk/v1/devices"):
                    return self._answer(404, {"error": "not-found"})
                if not fake.offers:
                    return self._answer(404, {"error": "offers-off"})
                routes = {"/api/tk/v1/devices/enroll": "POST", "/api/tk/v1/devices/self": "DELETE"}
                if self.path not in routes:
                    return self._answer(404, {"error": "not-found"})
                if routes[self.path] != method:
                    return self._answer(405, {"error": "method"}, {"Allow": routes[self.path]})
                if self.headers.get("Origin") is not None:
                    return self._answer(403, {"error": "origin"})
                if method == "POST":
                    out = fake._enroll(self.headers.get("Content-Type", ""), body)
                else:
                    out = fake._revoke(self.headers.get("Authorization", ""))
                with fake._lock:
                    drop, fake.drop_next = fake.drop_next, False
                if drop:                       # processed, but the answer is lost
                    self.close_connection = True
                    self.connection.close()
                    return
                return self._answer(*out)

            def do_POST(self):
                self._handle("POST")

            def do_DELETE(self):
                self._handle("DELETE")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    # ---- owner script ---------------------------------------------------------------------------------------------
    def issue_code(self, venues=("Eisstadion Türkheim",), label="Türkheim Hauptuhr", ttl_s=86400.0) -> str:
        code = "".join(secrets.choice(CROCK) for _ in range(16))
        with self._lock:
            self.codes[code] = {"venues": list(venues), "label": label, "expires": time.time() + ttl_s, "used": False,
                                "device": None}
        return code

    def expire(self, code: str) -> None:
        with self._lock:
            self.codes[code]["expires"] = time.time() - 1

    def revoke_by_owner(self, token: str) -> None:
        with self._lock:
            self.devices[hashlib.sha256(token.encode()).hexdigest()]["revoked"] = True

    def device_of(self, token: str) -> dict | None:
        with self._lock:
            return self.devices.get(hashlib.sha256(token.encode()).hexdigest())

    # ---- routes -----------------------------------------------------------------------------------------------------
    def _enroll(self, ctype: str, raw: bytes):
        if ctype.split(";")[0].strip().lower() != "application/json":
            return 415, {"error": "media"}
        if len(raw) > 1024:
            return 413, {"error": "too-large"}
        try:
            body = json.loads(raw)
        except ValueError:
            return 400, {"error": "schema"}
        if not isinstance(body, dict) or body.get("v") != 1 or set(body) - {"v", "enrollCode", "label"}:
            return 400, {"error": "schema"}
        if "label" in body and not (isinstance(body["label"], str) and 0 < len(" ".join(body["label"].split())) <= 60):
            return 400, {"error": "schema"}
        code = body.get("enrollCode")
        code = (re.sub(r"[\s-]", "", code.upper()).replace("O", "0").replace("I", "1").replace("L", "1")
                if isinstance(code, str) else "")
        if not CODE.match(code):
            return 400, {"error": "bad-code"}
        with self._lock:
            self.enroll_bodies.append(body)
            rec = self.codes.get(code)
            if rec is None or rec["used"] or rec["expires"] < time.time():
                return 404, {"error": "not-found"}
            rec["used"] = True
            token = secrets.token_urlsafe(32)
            dev_id = secrets.token_urlsafe(16)                    # 22 base64url characters
            rec["device"] = dev_id
            self.devices[hashlib.sha256(token.encode()).hexdigest()] = {"id": dev_id, "venues": rec["venues"],
                                                                         "label": rec["label"], "revoked": False}
        return 201, {"deviceId": dev_id, "deviceToken": token, "venue": rec["venues"], "label": rec["label"]}

    def _revoke(self, auth: str):
        m = re.fullmatch(r"Bearer (\S+)", auth)
        if not m or not TOKEN.match(m.group(1)):
            return 401, {"error": "unauthorized"}
        with self._lock:
            dev = self.devices.get(hashlib.sha256(m.group(1).encode()).hexdigest())
            if dev is None or dev["revoked"]:
                return 401, {"error": "unauthorized"}
            dev["revoked"] = True
        return 204, None
