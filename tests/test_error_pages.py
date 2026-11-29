"""No dead ends (issue #67): the pages a person lands on outside the panel (an expired or wrong pairing link, the emergency link, the
Eismeister link, "net-keep") offer a "Zur Startseite" link to /panel and keep their status codes."""
import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

PC = ("192.168.1.80", 4000)
HOME = 'href="/panel"'


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(Engine(MockTransport(), Scoreboard()), "captures", data_dir=tmp_path), client=PC)


@pytest.mark.parametrize("path,status", [
    ("/o/not-a-code", 404),        # the emergency link
    ("/e/not-a-token", 404),       # the permanent Eismeister link
    ("/t/not-a-token", 410),       # the trainer QR, expired or used
    ("/t/app/not-a-token", 410),   # the trainer's app link
    ("/r/not-a-token", 410),       # the operator QR, expired or used (was a JSON answer)
])
def test_a_dead_pairing_link_is_a_page_with_a_way_home(client, path, status):
    r = client.get(path, follow_redirects=False)
    assert r.status_code == status, r.text
    assert r.headers["content-type"].startswith("text/html")
    assert HOME in r.text and "Zur Startseite" in r.text
    assert "not-a-" not in r.text                                                       # the token is never echoed


def test_net_keep_has_a_way_home(client):
    r = client.get("/net-keep")
    assert r.status_code == 200 and HOME in r.text and "Zur Startseite" in r.text
