"""The panel page and its assets are revalidated on every load (#103): a cached old app.js next to a new panel.html
would leave the boot placeholder up forever. ``no-cache`` keeps ETag/Last-Modified revalidation (304), so it stays cheap."""
import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport


@pytest.fixture()
def client(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        yield c


@pytest.mark.parametrize("path", ["/panel", "/panel/app.js", "/panel/panel.css", "/i18n/de.json", "/static/panel.html"])
def test_panel_page_and_assets_are_no_cache(client, path):
    r = client.get(path)
    assert r.status_code == 200, path
    assert r.headers["cache-control"] == "no-cache"


def test_assets_answer_304_on_revalidation(client):
    first = client.get("/panel/app.js")
    again = client.get("/panel/app.js", headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304
