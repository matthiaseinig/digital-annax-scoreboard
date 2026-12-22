"""#394 AC22, owner 2026-12-21: "also without internet, save all the cup games so that they can be retrieved later if needed".
stadionuhr/cuparchive.py: one file per game played on the clock, written off the board's way, kept across restarts, updates and
backups, read back on the cup page and as CSV and JSON. The passes of the archive's thread are made by hand here (``tick``)."""
import csv
import io
import json
import logging
import threading
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from test_cup_394 import LOCAL, Site, site  # noqa: F401 - the fixture

from stadionuhr import cuparchive
from stadionuhr import journal as journal_mod


def tick(site):      # noqa: F811
    site.app.state.cup.archive.tick()


def ok(site, path, body=None):      # noqa: F811
    r = site.c.post(path, json=body if body is not None else {})
    assert r.status_code == 200, (path, r.text)
    return r.json()


def games(site):      # noqa: F811
    return {g["key"]: g for g in site.c.get("/api/cup/archive").json()["games"]}


def game(site, key):      # noqa: F811
    r = site.c.get(f"/api/cup/archive/{key}")
    assert r.status_code == 200, r.text
    return r.json()


def played(site, slot="u13-g1", **kw):      # noqa: F811
    """A U13 game with a goal each, a penalty with a number and a name, a corrected goal, the clock run and stopped. Returns its key."""
    site.load(slot, **kw)
    ok(site, "/api/pregame/begin")
    ok(site, "/api/clock/start")
    ok(site, "/api/score", {"team": "home", "delta": 1})
    ok(site, "/api/penalty/add", {"team": "guest", "minutes": 2, "number": 17, "name": "Max Mustermann"})
    ok(site, "/api/clock/start")
    ok(site, "/api/score", {"team": "guest", "delta": 1})
    goal = next(r for r in site.c.get("/api/history").json()["rows"] if r["kind"] == "goal" and r["side"] == "guest")
    assert site.c.post(f"/api/history/{goal['id']}/correct", json={"number": 9}).status_code == 200
    return f"{slot}-{site.app.state.journal.on_board()}"


def admin(site):      # noqa: F811
    c = TestClient(site.app, client=LOCAL)
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    return c


# ---- what is kept ------------------------------------------------------------------------------------------------------
def test_ac22_a_cup_game_is_kept_with_teams_score_periods_goals_penalties_corrections_and_times(site, caplog):      # noqa: F811
    caplog.set_level(logging.DEBUG)
    key = played(site)
    ok(site, "/api/score", {"team": "home", "delta": 1})
    ok(site, "/api/period/end")
    tick(site)
    g = game(site, key)
    assert (g["tournament"], g["division"], g["nos"], g["slot"], g["status"]) == ("celticscup2026", "u13", [1], "u13-g1", "finished")
    assert g["teams"]["home"]["name"] == "ESV Türkheim" and g["teams"]["guest"]["name"] == "EV Pfronten"
    assert g["score"] == {"home": 2, "guest": 1} and g["by_period"] == [{"period": 1, "home": 2, "guest": 1}]
    rows = [(r["type"], r["team"], r["number"], r["minutes"]) for r in g["rows"] if r["kind"] in ("goal", "penalty")]
    assert rows == [("goal.mark", "home", None, None), ("penalty.start", "guest", 17, 2), ("goal.mark", "guest", 9, None),
                    ("goal.mark", "home", None, None)]
    assert any(e["type"] == "row.correct" for e in g["entries"]) and g["started_at"] and g["ended_at"] and g["period_s"] == 1200
    # player names are not the clock's to keep, and never in a log
    raw = (site.tmp / "data" / "cup-archive" / f"{key}.json").read_text(encoding="utf-8")
    assert "Mustermann" not in raw and "Mustermann" not in caplog.text


def test_ac22_a_u11_slot_is_kept_as_time_only_with_its_games_on_the_fields(site):      # noqa: F811
    site.load("u11-g1")
    ok(site, "/api/pregame/begin")
    ok(site, "/api/clock/start")
    ok(site, "/api/clock/stop")
    tick(site)
    (g,) = games(site).values()
    assert g["time_only"] is True and g["nos"] == [1, 2, 3] and [str(x["rink"]) for x in g["games"]] == ["1", "2", "3"]
    assert g["status"] == "open" and g["score"] == {"home": 0, "guest": 0}


def test_ac22_a_time_out_is_kept(site):      # noqa: F811
    """The cup's modes have none (cup.TIMEOUTS_PER_TEAM); one given on the panel's settings is kept like any entry."""
    site.load("u13-g1")
    site.engine.board.timeouts_per_team = 1
    ok(site, "/api/pregame/begin")
    ok(site, "/api/timeout", {"team": "guest"})
    tick(site)
    (g,) = games(site).values()
    assert [(r["kind"], r["team"]) for r in game(site, g["key"])["rows"] if r["kind"] == "timeout"] == [("timeout", "guest")]


def test_ac22_the_shootout_is_kept(site):      # noqa: F811
    site.load("u13-g11", home="u13-1", away="u13-2")
    ok(site, "/api/pregame/begin")
    ok(site, "/api/clock/start")
    ok(site, "/api/period/end")
    ok(site, "/api/game/shootout")
    for team, scored in (("home", True), ("guest", False), ("home", False)):
        ok(site, "/api/shootout/attempt", {"team": team, "scored": scored})
    ok(site, "/api/shootout/finish", {"winner": "home"})
    tick(site)
    (g,) = games(site).values()
    assert g["shootout"] == {"home": [True, False], "guest": [False], "winner": "home"} and g["status"] == "finished"


@pytest.mark.parametrize("then", ["next game", "Neues Spiel", "Spiel abbrechen", "Verwerfen"])
def test_ac22_the_status_when_the_game_leaves_the_board(site, then):      # noqa: F811
    key = played(site)
    if then == "next game":
        site.load("u13-g2", confirm=site.load("u13-g2", status=409)["confirm"])
    elif then == "Neues Spiel":
        r = site.c.post("/api/reset", json={})
        site.c.post("/api/reset", json={"confirm": r.json()["detail"]["confirm"]})
    elif then == "Spiel abbrechen":
        ok(site, "/api/game/abort")
    else:
        site.engine.autosave(force=True)
        site.restart()
        assert site.c.delete("/api/game/saved", params={"live": "false"}).status_code in (200, 204)
    tick(site)
    want = {"next game": "interrupted", "Neues Spiel": "interrupted", "Spiel abbrechen": "aborted", "Verwerfen": "discarded"}[then]
    assert games(site)[key]["status"] == want and games(site)[key]["score"] == {"home": 1, "guest": 1}


def test_ac22_saved_during_the_game_and_after_a_power_cut_up_to_the_last_action(site):      # noqa: F811
    key = played(site)
    tick(site)                                                       # the thread's pass in the game
    assert game(site, key)["status"] == "open" and game(site, key)["score"] == {"home": 1, "guest": 1}
    site.engine.autosave(force=True)                                 # the stored game of some seconds ago
    ok(site, "/api/score", {"team": "home", "delta": 1})              # the last second before the cut: no pass of the archive after it
    site.app.state.cup.archive.cut()
    site.cut()
    tick(site)
    g = game(site, key)
    assert g["score"] == {"home": 2, "guest": 1} and g["status"] == "interrupted"
    # "Spiel fortsetzen": the same game goes on in the same file
    assert site.c.post("/api/game/restore").status_code == 200
    ok(site, "/api/clock/start")
    ok(site, "/api/score", {"team": "guest", "delta": 1})
    tick(site)
    g = game(site, key)
    # the archive has every action entered (the board lost the goal after the save with the power)
    assert g["score"] == {"home": 2, "guest": 2} and g["status"] == "open" and g["epochs"] and list(games(site)) == [key]


def test_ac22_kept_across_restarts_updates_and_past_the_journal_and_the_end_of_january(site, monkeypatch):      # noqa: F811
    key = played(site)
    ok(site, "/api/period/end")
    site.restart()
    monkeypatch.setattr(journal_mod, "KEEP_EPOCHS", 3)                # the journal keeps only the last games: the archive keeps all
    for slot in ("u13-g2", "u13-g3", "u13-g4", "u13-g5", "u13-g6"):
        site.load(slot)
        ok(site, "/api/pregame/begin")
        ok(site, "/api/clock/start")
        ok(site, "/api/period/end")
        tick(site)
    epochs = {p.stem for p in (site.tmp / "data" / "journal").glob("*.jsonl")}
    assert str(game(site, key)["epochs"][0]) not in epochs
    site.stop()
    site.start(at="2027-02-01T09:00")
    tick(site)
    g = game(site, key)
    assert g["score"] == {"home": 1, "guest": 1} and g["status"] == "finished" and len(g["entries"]) > 5


def test_ac22_the_backup_holds_the_archive_and_an_older_backup_keeps_it(site):      # noqa: F811
    key = played(site)
    ok(site, "/api/period/end")
    tick(site)
    a = admin(site)
    older = a.get("/api/backup")                                       # also an older one: a game played after it
    assert older.status_code == 200
    key2 = played(site, "u13-g2")
    ok(site, "/api/clock/stop")
    tick(site)
    with zipfile.ZipFile(io.BytesIO(a.get("/api/backup").content)) as z:
        assert {f"cup-archive/{key}.json", f"cup-archive/{key2}.json"} <= set(z.namelist())
        newer = a.get("/api/backup").content
    r = a.post("/api/restore", content=older.content, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    assert {key, key2} <= set(games(site))                             # the game played after the older backup stays
    # a clock without the archive gets it back from the backup; the game on the card is never replaced
    (site.tmp / "data" / "cup-archive" / f"{key2}.json").unlink()
    site.app.state.cup.archive.reload()
    assert a.post("/api/restore", content=newer, headers={"Content-Type": "application/zip"}).status_code == 200
    assert games(site)[key2]["status"] in ("open", "interrupted")


def test_ac22_a_bad_journal_line_or_record_never_stops_the_archive(site, monkeypatch):      # noqa: F811
    """A line the archive cannot use is skipped and counted; a record without its epochs is kept as it is; the thread lives on,
    a failed pass is shown, and a thread that ended anyway is started again."""
    key = played(site)
    j = site.app.state.journal
    number, path = j.on_board(), j.path()
    with path.open("a", encoding="utf-8") as f:                       # a goal without its id, a body that is no object
        for bad in ({"type": "goal.mark", "body": {"team": "home"}}, {"type": "penalty.start", "body": "17"},
                    {"type": "row.correct", "body": [], "target": 3}, {"type": "goal.revoke", "body": None}):      # (no body: fine)
            f.write(json.dumps({**bad, "epoch": j.epoch, "game": number, "seq": 999, "period": 1}) + "\n")
    tick(site)
    g = game(site, key)
    assert g["score"] == {"home": 1, "guest": 1} and g["skipped"] == 3 and g["rows"] and site.state().get("cup_archive") is None
    (site.tmp / "data" / "cup-archive" / "u13-g9-77.json").write_text(json.dumps({"key": "u13-g9-77", "status": "open"}))
    arch = site.app.state.cup.archive
    arch.reload()
    arch._live.add("u13-g9-77")
    tick(site)
    assert game(site, "u13-g9-77")["status"] == "interrupted"
    # the thread: a pass that fails is shown and the next one goes on; a thread that ended is started again
    monkeypatch.setattr(cuparchive, "INTERVAL_S", 0.02)
    real = cuparchive.summary
    monkeypatch.setattr(cuparchive, "summary", lambda *a, **kw: 1 / 0)
    arch._stop.clear()
    arch._thread = None
    arch.start()
    ok(site, "/api/score", {"team": "home", "delta": 1})
    assert _until(lambda: site.state().get("cup_archive") == {"error": "write"})
    assert arch._thread.is_alive()
    monkeypatch.setattr(cuparchive, "summary", real)
    assert _until(lambda: "cup_archive" not in site.state() and game(site, key)["score"] == {"home": 2, "guest": 1})
    arch._stop.set()                                                  # the thread ends (as if something ended it) ...
    arch._thread.join(2)
    arch._stop.clear()                                                # ... while nobody stopped the archive
    assert not arch._thread.is_alive()
    site.state()                                                      # the state is read every 0.2 s: it looks after the thread
    assert _until(lambda: arch._thread.is_alive())


def test_ac22_a_kept_game_is_never_replaced_by_less_from_a_missing_journal(site):      # noqa: F811
    """A record restored from a backup (or kept past the journal) whose journal is not on this card keeps what it holds."""
    entries = [{"id": f"g{i}", "type": "goal.mark", "epoch": 4321, "game": 9, "seq": i, "period": 1, "gs": 60 * i, "elapsed": 60.0 * i,
                "body": {"team": "home" if i < 3 else "guest"}} for i in range(5)]
    rec = {"v": 1, "key": "u13-g7-9", "slot": "u13-g7", "number": 9, "epochs": [4321], "status": "open", "entries": entries,
           "score": {"home": 3, "guest": 2}, "division": "u13", "division_name": "U13", "nos": [7], "periods": 1, "period_s": 1200}
    folder = site.tmp / "data" / "cup-archive"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "u13-g7-9.json").write_text(json.dumps(rec), encoding="utf-8")
    site.restart()
    tick(site)
    g = game(site, "u13-g7-9")
    assert (g["status"], g["score"], len(g["entries"])) == ("interrupted", {"home": 3, "guest": 2}, 5)
    on_card = json.loads((folder / "u13-g7-9.json").read_text(encoding="utf-8"))
    assert (on_card["status"], on_card["score"], len(on_card["entries"])) == ("interrupted", {"home": 3, "guest": 2}, 5)


def _until(fn, s=3.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        if fn():
            return True
        time.sleep(0.02)
    return False


# ---- reading it back ---------------------------------------------------------------------------------------------------
def test_ac22_the_list_per_class_a_game_in_order_and_the_downloads(site):      # noqa: F811
    key = played(site)
    ok(site, "/api/period/end")
    tick(site)
    listed = site.c.get("/api/cup/archive").json()["games"]
    assert [(g["key"], g["division"], g["score"], g["status"]) for g in listed] == [(key, "u13", {"home": 1, "guest": 1}, "finished")]
    assert "entries" not in listed[0]
    rows = game(site, key)["rows"]
    assert [r["kind"] for r in rows] == ["period", "period", "goal", "penalty", "goal", "period"]   # tied: the shootout may follow, no game end yet
    one = site.c.get(f"/api/cup/archive/{key}.csv")
    assert one.status_code == 200 and "attachment" in one.headers["content-disposition"]
    lines = list(csv.reader(io.StringIO(one.content.decode("utf-8-sig")), delimiter=";"))
    assert lines[0] == list(cuparchive.CSV_HEAD) and [x[9] for x in lines[1:]] == [r["type"] for r in rows] + ["final"]
    assert lines[-1][-1] == "1:1" and any(x[11] == "17" and x[13] == "2" for x in lines)
    assert json.loads(site.c.get(f"/api/cup/archive/{key}.json").content)["key"] == key
    whole = json.loads(site.c.get("/api/cup/archive/all.json").content)
    assert whole["tournament"] == "celticscup2026" and [g["key"] for g in whole["games"]] == [key]
    assert site.c.get("/api/cup/archive/all.csv").content.decode("utf-8-sig").count("\r\n") == len(lines)
    assert site.c.get("/api/cup/archive/u13-g1-999999").status_code == 404


def test_ac22_deleting_is_for_the_admin_area_only(site):      # noqa: F811
    key = played(site)
    tick(site)
    assert site.c.delete(f"/api/cup/archive/{key}").status_code in (401, 403)        # an operator
    assert key in games(site)
    a = admin(site)
    ok(site, "/api/period/end")
    assert a.delete(f"/api/cup/archive/{key}", headers={"Origin": "https://example.org"}).status_code == 403
    assert a.delete(f"/api/cup/archive/{key}").status_code == 200 and key not in games(site)


# ---- never on the board's way ------------------------------------------------------------------------------------------
def test_ac22_a_slow_or_failing_card_never_holds_the_board_and_is_shown(site, monkeypatch):      # noqa: F811
    key = played(site)
    arch = site.app.state.cup.archive
    gate, inside = threading.Event(), threading.Event()
    real = cuparchive.atomic_write_bytes

    def slow(*a, **kw):
        inside.set()
        gate.wait(5)
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(cuparchive, "atomic_write_bytes", slow)
    t = threading.Thread(target=arch.tick)
    t.start()
    assert inside.wait(2)
    t0 = time.monotonic()                                             # the archive hangs on the card: the game goes on at once
    for path, body in (("/api/score", {"team": "home", "delta": 1}), ("/api/clock/start", {}), ("/api/clock/stop", {}), ("/api/horn", {"on": True})):
        assert site.c.post(path, json=body).status_code in (200, 422), path
    assert time.monotonic() - t0 < 1.5
    gate.set()
    t.join(2)
    assert site.state()["cup_archive"] == {"error": "full"}                # ENOSPC: the panel says the card is full
    assert site.c.get("/api/cup/archive").json()["error"] == "full"
    monkeypatch.setattr(cuparchive, "atomic_write_bytes", lambda *a, **kw: (_ for _ in ()).throw(PermissionError(13, "denied")))
    ok(site, "/api/score", {"team": "home", "delta": 1})
    tick(site)
    assert site.state()["cup_archive"] == {"error": "write"}               # any other failure
    monkeypatch.setattr(cuparchive, "atomic_write_bytes", real)
    tick(site)
    assert "cup_archive" not in site.state() and game(site, key)["score"] == {"home": 3, "guest": 1}


def test_ac22_the_size_of_a_game_and_its_bound(site, monkeypatch):      # noqa: F811
    key = played(site)
    for i in range(20):                                               # a busy game: 20 more goals and stops, 10 penalties
        ok(site, "/api/clock/start")
        ok(site, "/api/score", {"team": "home" if i % 2 else "guest", "delta": 1})
        if i % 2:
            ok(site, "/api/penalty/add", {"team": "home", "minutes": 2, "number": i})
    ok(site, "/api/period/end")
    tick(site)
    size = (site.tmp / "data" / "cup-archive" / f"{key}.json").stat().st_size
    assert size < 100_000, size                                       # 25 games a day: a few MB
    monkeypatch.setattr(cuparchive, "MAX_ENTRIES", 10)
    site.load("u13-g2", confirm=site.load("u13-g2", status=409)["confirm"]) if site.state()["phase"] != "final" else site.load("u13-g2")
    ok(site, "/api/pregame/begin")
    for _ in range(8):
        ok(site, "/api/clock/start")
        ok(site, "/api/clock/stop")
    tick(site)
    big = next(g for k, g in games(site).items() if k != key)
    assert len(game(site, big["key"])["entries"]) == 10 and game(site, big["key"])["truncated"] is True
    assert site.state()["cup_archive"] == {"error": "truncated"}
