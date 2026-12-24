"""#477, owner 2026-12-23: the games of the cup saved on the clock (#394 AC22) stay reachable without the Admin PIN after the cup. From
``cup.HIDE_FROM`` (31.12.) GET /api/cup says ``saved`` while the clock holds any and the tile is not hidden; the start page then shows
the tile that leads to #cup/saved, the list of the games played, read-only (stadionuhr/web/panel/cup.js cupSavedTile, savedPage). The
panel part (the tile, the page, no load) is checked in tests/cup_results_476_check.mjs; here the server side and what the page reaches."""
from fastapi.testclient import TestClient
from test_cup_394 import LOCAL, site  # noqa: F401 - the fixture
from test_cup_archive_394 import admin, games, played, tick

AFTER, BEFORE = "2026-12-31T10:00", "2026-12-30T23:59"


def kept(site):      # noqa: F811
    """A U13 game played on the 28th, in the archive."""
    key = played(site)
    tick(site)
    assert key in games(site)
    return key


def test_ac1_from_new_years_eve_the_start_page_is_told_of_the_saved_games_and_the_panel_reads_them(site):      # noqa: F811
    key = kept(site)
    site.c.post("/api/reset")
    site.at(AFTER)
    v = site.view()
    assert v["show"] is False and v["saved"] is True
    # the panel's own role (no Admin PIN) reads the list, a game, and downloads each game and the whole tournament
    panel = TestClient(site.app, client=LOCAL)
    assert panel.get("/api/session").json()["role"] != "admin"
    assert [g["key"] for g in panel.get("/api/cup/archive").json()["games"]] == [key]
    assert panel.get(f"/api/cup/archive/{key}").status_code == 200
    for path in (f"/api/cup/archive/{key}.csv", f"/api/cup/archive/{key}.json", "/api/cup/archive/all.csv", "/api/cup/archive/all.json"):
        r = panel.get(path)
        assert r.status_code == 200 and "attachment" in r.headers["content-disposition"], path


def test_ac2_reading_the_saved_games_changes_nothing_on_the_board(site):      # noqa: F811
    key = kept(site)
    assert site.c.post("/api/clock/stop").status_code == 200
    site.at(AFTER)
    board = lambda s: (s["phase"], s["preset"], s["clock"], s["home"]["score"], s["guest"]["score"], s.get("cup", {}).get("slot"))  # noqa: E731
    before, epoch = board(site.state()), site.app.state.journal.epoch
    panel = TestClient(site.app, client=LOCAL)
    for path in ("/api/cup", "/api/cup/archive", f"/api/cup/archive/{key}", f"/api/cup/archive/{key}.csv", "/api/cup/archive/all.json"):
        assert panel.get(path).status_code == 200
    assert board(site.state()) == before and site.app.state.journal.epoch == epoch


def test_ac3_deleting_stays_in_admin_only(site):      # noqa: F811
    key = kept(site)
    site.at(AFTER)
    panel = TestClient(site.app, client=LOCAL)
    assert panel.delete(f"/api/cup/archive/{key}").status_code in (401, 403)
    assert key in games(site)
    assert admin(site).delete(f"/api/cup/archive/{key}").status_code == 200
    assert games(site) == {}


def test_ac4_without_saved_games_or_with_the_tile_hidden_nothing_new_shows(site):      # noqa: F811
    site.at(AFTER)
    assert site.view()["saved"] is False and site.view()["show"] is False          # no game on this clock
    site.at("2026-12-28T08:00")
    kept(site)
    site.at(AFTER)
    assert site.view()["saved"] is True
    assert admin(site).post("/api/cup/settings", json={"hidden": True}).status_code == 200
    assert site.view()["saved"] is False and site.view()["show"] is False          # the Admin switch hides it, as the tile


def test_ac5_before_new_years_eve_nothing_changes(site):      # noqa: F811
    kept(site)
    for at in ("2026-12-28T08:00", BEFORE):
        site.at(at)
        v = site.view()
        assert v["show"] is True and v["saved"] is False
