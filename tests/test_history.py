"""Spielverlauf (stadionuhr/history.py, stadionuhr/api_history.py): local rows from the journal, hockey-online's
rows from the game copy, names by number, corrections as journal entries."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import GAME_UUID, PUBLIC_ID, FakeHo, player, report, snapshot


@pytest.fixture
def rig(tmp_path):
    fake = FakeHo()
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=fake)) as c:
        yield c, fake, engine.board


def play(c, board):
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    c.post("/api/clock/start").raise_for_status()
    with board.lock:
        board.clock.set_elapsed(312)
    c.post("/api/clock/stop").raise_for_status()
    c.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
    c.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": 44}).raise_for_status()


def test_local_rows_with_names_by_number_and_hockey_online_rows(rig):
    c, fake, board = rig
    fake.live[PUBLIC_ID] = snapshot(guid=GAME_UUID, phase="running", goals=[
        {"id": "g1", "side": "away", "time": 1500, "period": "2", "scorer": player(4, "Ole", "Bauer", 44), "score": "0:1"}])
    fake.games[GAME_UUID] = report(state="live")
    c.post("/api/ho/game", json={"ref": PUBLIC_ID}).raise_for_status()
    play(c, board)
    r = c.get("/api/history").json()
    assert r["linked"]
    rows = [(x["source"], x["kind"], x["side"], x["clock"], x["n"], x["name"]) for x in r["rows"] if x["kind"] != "period"]
    assert rows == [("local", "goal", "home", "05:12", None, ""), ("local", "penalty", "guest", "05:12", 44, "Ole Bauer"),
                    ("ho", "goal", "guest", "05:00", 44, "Ole Bauer")]
    assert [x["type"] for x in r["rows"][:2]] == ["game.start", "period.start"]
    assert all(x["status"] == "local" for x in r["rows"] if x["source"] == "local")


def test_row_corrections_and_delete_are_journal_entries(rig):
    c, _, board = rig
    play(c, board)
    rows = c.get("/api/history").json()["rows"]
    pen = next(x for x in rows if x["kind"] == "penalty")
    r = c.post(f"/api/history/{pen['id']}/correct", json={"delta": 1}).json()
    pen2 = next(x for x in r["rows"] if x["id"] == pen["id"])
    assert pen2["gs"] == pen["gs"] + 1 and pen2["clock"] == "05:13"
    r = c.post(f"/api/history/{pen['id']}/correct", json={"team": "home", "number": None}).json()
    pen3 = next(x for x in r["rows"] if x["id"] == pen["id"])
    assert pen3["side"] == "home" and pen3["n"] is None
    goal = next(x for x in rows if x["kind"] == "goal")
    r = c.post(f"/api/history/{goal['id']}/delete").json()
    assert all(x["id"] != goal["id"] for x in r["rows"])
    types = [e["type"] for e in c.get("/api/journal").json()["entries"]]
    assert types[-3:] == ["row.correct", "row.correct", "row.delete"]
    assert c.get("/api/state").json()["home"]["score"] == 1                  # the board is never changed by a row edit
    start = next(x for x in rows if x["kind"] == "period")
    assert c.post(f"/api/history/{start['id']}/delete").status_code == 404
    assert c.post("/api/history/suj_nope/correct", json={"delta": 1}).status_code == 404
    assert c.post(f"/api/history/{pen['id']}/correct", json={}).status_code == 422


def test_a_revoked_goal_leaves_the_list(rig):
    c, _, board = rig
    play(c, board)
    c.post("/api/score", json={"team": "home", "delta": -1}).raise_for_status()
    assert [x["kind"] for x in c.get("/api/history").json()["rows"] if x["kind"] == "goal"] == []


def test_panel_modules_are_wired_and_every_text_exists_in_german_and_english():
    import json
    import re
    from pathlib import Path
    web = Path(__file__).parent.parent / "stadionuhr" / "web"
    texts = {lang: json.loads((web / "i18n" / f"{lang}.json").read_text("utf-8")) for lang in ("de", "en")}
    for mod in ("ho.js", "verlauf.js", "goalie.js", "testgame.js", "practice.js"):
        p = web / "panel" / mod
        if not p.exists():
            continue
        src = p.read_text("utf-8")
        keys = set(re.findall(r"\bt\('([a-z][\w.]+)'", src))
        keys |= {f"vl.view.{k}" for k in ("spiel", "verlauf")} if mod == "verlauf.js" else set()
        keys |= {f"vl.filter.{k}" for k in ("all", "goal", "penalty", "goalie", "timeout")} if mod == "verlauf.js" else set()
        keys |= {f"ho.field.{k}" for k in ("short", "crest", "color_home", "color_away")} if mod == "ho.js" else set()
        for lang in ("de", "en"):
            missing = sorted(k for k in keys if k not in texts[lang] and not k.endswith("."))
            assert not missing, (mod, lang, missing)
        assert "—" not in src and "–" not in src
    game, pregame = ((web / "panel" / n).read_text("utf-8") for n in ("game.js", "pregame.js"))
    assert "verlaufView" in game and "setGameView" in game and "viewSwitch" not in game
    assert "hoCard" in pregame and "hoBegin(post)" in pregame


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node is not installed")
def test_the_verlauf_clock_column_shows_the_running_penalty_slots():
    import json
    import subprocess
    from pathlib import Path
    out = subprocess.run(["node", str(Path(__file__).with_name("verlauf_pens_check.mjs"))], capture_output=True, text=True,
                         timeout=60, check=True).stdout
    got = json.loads(out)
    slot = lambda side, i, on, number, time, hold=False: {"side": side, "slot": i, "on": on, "number": number, "time": time,
                                                          "hold": hold}
    assert got["running"] == [
        {"side": "home", "name": "NORD", "slots": [slot("home", 0, True, 7, "1:13"), slot("home", 1, False, None, "")]},
        {"side": "guest", "name": "ECS", "slots": [slot("guest", 0, True, 44, "0:45", True), slot("guest", 1, True, None, "2:00")]}]
    assert [t["name"] for t in got["none"]] == ["NORD", "Gast"]                      # no short name: the team's name
    assert not any(s["on"] for t in got["none"] + got["missing"] for s in t["slots"])
    assert all(len(t["slots"]) == 2 for t in got["none"] + got["missing"] + got["running"])
    src = (Path(__file__).parent.parent / "stadionuhr/web/panel/verlauf.js").read_text("utf-8")
    assert "penaltyEditDialog(" in src and "penaltySlots(s)" in src             # a slot opens its penalty, the column paints them


def test_at_the_same_game_second_a_period_ends_before_the_next_one_starts():
    from stadionuhr import history

    def e(seq, type_, period, gs, body=None):
        return {"id": f"suj_{seq:026d}", "seq": seq, "type": type_, "period": period, "gs": gs, "elapsed": gs - (period - 1) * 1200,
                "body": body or {}}
    entries = [e(1, "period.start", 1, 0), e(2, "goal.mark", 1, 1200, {"team": "home"}), e(3, "period.end", 1, 1200),
               e(4, "period.start", 2, 1200), e(5, "goal.mark", 2, 1200, {"team": "guest"}), e(6, "period.end", 2, 2400),
               e(7, "game.end", 2, 2400)]
    for order in (entries, entries[::-1]):        # whatever order the entries come in: game order out
        rows = history.build(order, None, 1200)
        assert [(r["type"], r["period"]) for r in rows] == [
            ("game.start", 1), ("period.start", 1), ("goal.mark", 1), ("period.end", 1), ("period.start", 2), ("goal.mark", 2),
            ("period.end", 2), ("game.end", 2)]


def test_ac10_game_start_and_period_marks_carry_the_wall_clock_time_of_day():
    """AC10 (#279): the first period start also yields the game start mark (hockey-online: Spielbeginn); the marks carry HH:MM."""
    from stadionuhr import history

    def e(seq, type_, period, gs, wall_ok=True):
        return {"id": f"suj_{seq:026d}", "seq": seq, "type": type_, "period": period, "gs": gs, "elapsed": gs - (period - 1) * 1200,
                "wall": "2026-12-09T18:30:00.000Z", "wall_ok": wall_ok, "body": {}}
    rows = history.build([e(1, "period.start", 1, 0), e(2, "period.end", 1, 1200), e(3, "period.start", 2, 1200), e(4, "game.end", 2, 2400, False)], None, 1200)
    assert [r["type"] for r in rows] == ["game.start", "period.start", "period.end", "period.start", "game.end"]
    assert len({r["id"] for r in rows}) == 5
    want = datetime.fromisoformat("2026-12-09T18:30:00+00:00").astimezone(ZoneInfo("Europe/Berlin")).strftime("%H:%M")
    assert [r["tod"] for r in rows] == [want, want, want, want, None]


def test_hockey_online_overtime_and_shootout_labels_sort_after_the_regular_periods():
    from stadionuhr import history

    def ho(kind, period, gs):
        return {"kind": kind, "id": f"{kind}{gs}{period}", "side": "home", "period": period, "gs": gs, "n": 7}
    copy = {"published": True, "live": {"periods": 3, "period_s": 1200},
            "events": {"live": [ho("goal", "OT", 3600), ho("goal", "SO", 3600), ho("goal", "XYZ", 3600)]}}
    local = [{"id": "suj_%026d" % 1, "seq": 1, "type": "game.end", "period": 4, "gs": 3600, "elapsed": 0, "body": {}},
             {"id": "suj_%026d" % 2, "seq": 2, "type": "period.end", "period": 3, "gs": 3600, "elapsed": 1200, "body": {}}]
    rows = history.build(local, copy, 1200)
    # OT is period 4, SO last, an unknown label after the local rows of that second
    assert [(r["source"], r["period"]) for r in rows] == [
        ("local", 3), ("ho", "OT"), ("local", 4), ("ho", "XYZ"), ("ho", "SO")]


def test_local_goal_rows_carry_the_running_score_and_penalty_rows_their_kind(rig):
    c, _, board = rig
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    for team in ("home", "guest", "home"):
        c.post("/api/score", json={"team": team, "delta": 1}).raise_for_status()
    c.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 7, "double": True}).raise_for_status()
    c.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": 8, "misconduct": True}).raise_for_status()
    rows = c.get("/api/history").json()["rows"]
    assert [x["score"] for x in rows if x["kind"] == "goal"] == ["1:0", "1:1", "2:1"]
    assert [x["pen_kind"] for x in rows if x["kind"] == "penalty"] == ["2+2", "2+10"]


def _goal_scores(c):
    return [(x["side"], x["score"]) for x in c.get("/api/history").json()["rows"] if x["kind"] == "goal"]


def _at(board, c, team, sec, delta=1):
    with board.lock:
        board.clock.set_elapsed(sec)
    c.post("/api/score", json={"team": team, "delta": delta}).raise_for_status()


def test_running_score_follows_undo_delete_reorder_and_team_swap(rig):
    c, _, board = rig
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    _at(board, c, "home", 100)
    _at(board, c, "guest", 200)
    _at(board, c, "home", 300)
    assert _goal_scores(c) == [("home", "1:0"), ("guest", "1:1"), ("home", "2:1")]
    c.post("/api/score", json={"team": "home", "delta": -1}).raise_for_status()          # undo: the board takes the last home goal back
    assert _goal_scores(c) == [("home", "1:0"), ("guest", "1:1")]
    rows = c.get("/api/history").json()["rows"]
    first = next(x for x in rows if x["kind"] == "goal")
    r = c.post(f"/api/history/{first['id']}/correct", json={"delta": 150}).json()["rows"]   # reorder: the home goal now after the guest goal
    assert [(x["side"], x["score"]) for x in r if x["kind"] == "goal"] == [("guest", "0:1"), ("home", "1:1")]
    r = c.post(f"/api/history/{first['id']}/correct", json={"team": "guest"}).json()["rows"]    # team swap
    assert [(x["side"], x["score"]) for x in r if x["kind"] == "goal"] == [("guest", "0:1"), ("guest", "0:2")]
    r = c.post(f"/api/history/{first['id']}/delete").json()["rows"]                              # delete
    assert [(x["side"], x["score"]) for x in r if x["kind"] == "goal"] == [("guest", "0:1")]
    assert c.get("/api/state").json()["home"]["score"] == 1                                       # the board keeps its score: the hint tells


def test_issue_282_minus_after_a_deleted_goal_row_hides_only_the_goal_the_board_took_back(rig):
    """#282: board 2:0, the 2:0 tile deleted in the Verlauf; the board's minus takes that same goal back, so the 1:0 tile stays."""
    c, _, board = rig
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    _at(board, c, "home", 100)
    _at(board, c, "home", 200)
    second = next(x for x in c.get("/api/history").json()["rows"] if x["kind"] == "goal" and x["score"] == "2:0")
    c.post(f"/api/history/{second['id']}/delete").raise_for_status()
    c.post("/api/score", json={"team": "home", "delta": -1}).raise_for_status()
    assert c.get("/api/state").json()["home"]["score"] == 1
    assert _goal_scores(c) == [("home", "1:0")]
