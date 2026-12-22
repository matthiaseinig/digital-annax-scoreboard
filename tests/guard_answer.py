"""An operator who means it (#442): the server asks before a game is replaced (409 with ``confirm``, stadionuhr/gameguard.py), and
this client gives the answer the panel gives after the question. For tests whose subject is what happens then. The question
itself is tested with ``answers`` off, or the plain TestClient: test_stored_game_442.py, test_guarded_routes_442.py."""
import json

from fastapi.testclient import TestClient


class OperatorClient(TestClient):
    answers = True

    def request(self, method, url, **kw):
        r = super().request(method, url, **kw)
        if not self.answers or r.status_code != 409 or not r.headers.get("content-type", "").startswith("application/json"):
            return r
        detail = r.json().get("detail")
        if not isinstance(detail, dict) or not detail.get("confirm"):
            return r
        body = kw.pop("json", None) or json.loads(kw.pop("content", None) or "{}")
        return super().request(method, url, json={**body, "confirm": detail["confirm"]}, **kw)
