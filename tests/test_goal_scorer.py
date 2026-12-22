"""Goal scorers by number (POST /api/goal/scorer, stadionuhr/api_history.py, stadionuhr/history.py):
a journal entry per scorer or edit, names from the lineup in the Verlauf, never a change of the board score."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.ho_fakes import GAME_UUID, PUBLIC_ID, FakeHo, report, snapshot


@pytest.fixture
def rig(tmp_path):
    fake = FakeHo()
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, ho_http=fake)) as c:
        yield c, fake, engine.board, tmp_path


def begin(c, board, at=312):
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    c.post("/api/clock/start").raise_for_status()
    with board.lock:
        board.clock.set_elapsed(at)
    c.post("/api/clock/stop").raise_for_status()


def goals(c):
    return [r for r in c.get("/api/history").json()["rows"] if r["kind"] == "goal" and r["source"] == "local"]


def score(c, team="home"):
    c.post("/api/score", json={"team": team, "delta": 1}).raise_for_status()


def scorer(c, **body):
    return c.post("/api/goal/scorer", json=body)


def test_scorer_and_assists_by_number_with_names_from_the_lineup(rig):
    c, fake, board, _ = rig
    fake.live[PUBLIC_ID] = snapshot(guid=GAME_UUID, phase="running")
    fake.games[GAME_UUID] = report(state="live")
    c.post("/api/ho/game", json={"ref": PUBLIC_ID}).raise_for_status()
    begin(c, board)
    score(c)
    gid = goals(c)[0]["id"]
    r = scorer(c, goal_id=gid, scorer=19, assists=[7, 99])
    assert r.status_code == 200, r.text
    row = goals(c)[0]
    assert row["n"] == 19 and row["name"] == "Max Huber" and row["clock"] == "05:12" and row["id"] == gid
    assert row["assists"] == [{"n": 7, "name": "Tom Lang"}, {"n": 99, "name": ""}]
    assert c.get("/api/state").json()["home"]["score"] == 1                 # never touches the board score


def test_the_entry_is_a_journal_line_that_targets_the_goal(rig):
    c, _, board, tmp = rig
    begin(c, board)
    score(c)
    gid = goals(c)[0]["id"]
    scorer(c, goal_id=gid, scorer=9, assists=[]).raise_for_status()
    lines = [json.loads(x) for f in (tmp / "journal").glob("*.jsonl") for x in f.read_text("utf-8").splitlines()]
    e = [x for x in lines if x["type"] == "goal.scorer"]
    assert len(e) == 1 and e[0]["target"] == gid and e[0]["body"] == {"scorer": 9, "assists": []}
    assert e[0]["id"].startswith("suj_") and e[0]["seq"] == lines[-1]["seq"]


def test_edit_replaces_and_null_clears(rig):
    c, _, board, _ = rig
    begin(c, board)
    score(c)
    gid = goals(c)[0]["id"]
    scorer(c, goal_id=gid, scorer=9, assists=[4]).raise_for_status()
    scorer(c, goal_id=gid, scorer=10, assists=[]).raise_for_status()
    row = goals(c)[0]
    assert (row["n"], row["assists"]) == (10, [])
    scorer(c, goal_id=gid, scorer=None, assists=[]).raise_for_status()
    row = goals(c)[0]
    assert row["n"] is None and row["assists"] == []


def test_later_row_correction_and_scorer_entry_win_in_order(rig):
    c, _, board, _ = rig
    begin(c, board)
    score(c)
    gid = goals(c)[0]["id"]
    scorer(c, goal_id=gid, scorer=9, assists=[]).raise_for_status()
    c.post(f"/api/history/{gid}/correct", json={"number": 12}).raise_for_status()
    assert goals(c)[0]["n"] == 12
    scorer(c, goal_id=gid, scorer=13, assists=[]).raise_for_status()
    assert goals(c)[0]["n"] == 13


def test_index_counts_the_games_goals_and_negative_from_the_end_with_a_team_filter(rig):
    c, _, board, _ = rig
    begin(c, board)
    score(c, "home")
    score(c, "guest")
    score(c, "home")
    assert scorer(c, index=0, scorer=1, assists=[]).status_code == 200
    assert scorer(c, index=-1, team="guest", scorer=2, assists=[]).status_code == 200
    assert scorer(c, index=-1, scorer=3, assists=[]).status_code == 200
    assert scorer(c, index=-1, team="home", scorer=4, assists=[]).status_code == 200
    assert [r["n"] for r in goals(c)] == [1, 2, 4]


@pytest.mark.parametrize("sel", [{"index": 5}, {"index": -4}, {"goal_id": "suj_NOPE"}])
def test_unknown_goal_is_404(rig, sel):
    c, _, board, _ = rig
    begin(c, board)
    for _ in range(3):
        score(c)
    r = scorer(c, scorer=1, assists=[], **sel)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "unknown_goal"


def test_a_revoked_goal_and_other_rows_cannot_be_targeted(rig):
    c, _, board, _ = rig
    begin(c, board)
    score(c)
    gid = goals(c)[0]["id"]
    c.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": 44}).raise_for_status()
    pen = [r for r in c.get("/api/history").json()["rows"] if r["kind"] == "penalty"][0]["id"]
    assert scorer(c, goal_id=pen, scorer=1, assists=[]).status_code == 404
    c.post("/api/score", json={"team": "home", "delta": -1}).raise_for_status()
    assert scorer(c, goal_id=gid, scorer=1, assists=[]).status_code == 404
    assert scorer(c, index=-1, scorer=1, assists=[]).status_code == 404


def test_the_goal_answer_carries_the_new_goals_id(rig):
    c, _, board, _ = rig
    begin(c, board)
    a = c.post("/api/score", json={"team": "home", "delta": 1}).json()
    b = c.post("/api/score", json={"team": "guest", "delta": 1}).json()
    rows = goals(c)
    assert [a["goal_id"], b["goal_id"]] == [r["id"] for r in rows]       # each answer names its own goal, not "the latest"
    assert scorer(c, goal_id=a["goal_id"], scorer=7, assists=[]).status_code == 200
    r = c.post("/api/score", json={"team": "home", "delta": -1}).json()
    assert "goal_id" not in r                                            # only an added goal has one
    assert scorer(c, goal_id=a["goal_id"], scorer=8, assists=[]).status_code == 404    # revoked: gone


def test_no_goal_before_the_game(rig):
    c, *_ = rig
    assert scorer(c, index=-1, scorer=1, assists=[]).status_code == 404


@pytest.mark.parametrize("body", [
    {"scorer": 1, "assists": []},                                   # neither goal_id nor index
    {"goal_id": "suj_X", "index": 0, "scorer": 1, "assists": []},   # both
    {"index": 0, "scorer": 1000, "assists": []},
    {"index": 0, "scorer": -1, "assists": []},
    {"index": 0, "scorer": 1, "assists": [2, 3, 4]},
    {"index": 0, "scorer": 1, "assists": [2, 2]},
    {"index": 0, "scorer": 1, "assists": [1]},                      # the scorer is no assist
    {"index": 0, "scorer": None, "assists": [2]},                   # assists need a scorer
    {"index": 0, "scorer": 1, "assists": [1000]},
    {"index": 0, "scorer": "9", "assists": []},
    {"index": 0, "scorer": 1, "assists": [], "extra": 1},
    {"index": 0, "team": "away", "scorer": 1, "assists": []},
    {"index": 100000, "scorer": 1, "assists": []},
])
def test_bad_bodies_are_422_and_write_nothing(rig, body):
    c, _, board, _ = rig
    begin(c, board)
    score(c)
    head = c.get("/api/history").json()["head"]
    assert c.post("/api/goal/scorer", json=body).status_code == 422
    assert c.get("/api/history").json()["head"] == head


def test_role_viewer_is_refused(rig):
    c, *_ = rig
    other = TestClient(c.app, client=("192.168.9.9", 5000))
    assert other.post("/api/goal/scorer", json={"index": 0, "scorer": 1, "assists": []}).status_code == 401


def test_a_goal_after_the_game_can_still_get_its_scorer(rig):
    c, _, board, _ = rig
    begin(c, board)
    score(c)
    c.post("/api/period/end").raise_for_status()
    assert scorer(c, index=-1, scorer=7, assists=[]).status_code == 200


def test_panel_texts_and_wiring():
    import re
    web = Path(__file__).parent.parent / "stadionuhr" / "web"
    texts = {lang: json.loads((web / "i18n" / f"{lang}.json").read_text("utf-8")) for lang in ("de", "en")}
    src = (web / "panel" / "scorer.js").read_text("utf-8")
    keys = set(re.findall(r"\bt\('([a-z][\w.]+)'", src))
    for lang in ("de", "en"):
        assert not sorted(k for k in keys if k not in texts[lang]), lang
    assert "\u2014" not in src and "\u2013" not in src
    assert "scorer.js" in (web / "panel" / "verlauf.js").read_text("utf-8")        # the entry is opened from a goal row (issue #421: no entry after "+")
    assert "index: -1" not in src and "goal_id: row.id" in src          # the entry targets the goal row it was opened from
    assert "/api/goal/scorer" in src and "ho-ext.css" in (web / "panel.html").read_text("utf-8")


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node is not installed")
def test_the_number_pad_and_request_body():
    import subprocess
    out = json.loads(subprocess.run(["node", str(Path(__file__).with_name("scorer_check.mjs"))], capture_output=True,
                                    text=True, timeout=60, check=True).stdout)
    assert (out["typed"], out["back"]) == ("194", "19")                              # at most 3 digits, back removes one
    assert out["bodyDup"] == {"scorer": 19, "assists": [7]}                         # a duplicate assist is dropped
    assert out["bodyAssistIsScorer"] == {"scorer": 7, "assists": []}
    assert out["noScorer"] == {"scorer": None, "assists": []} and out["zero"]["scorer"] == 0
    assert out["letters"] == {"scorer": "", "a1": "", "a2": ""} and out["clearIgnored"] == {"scorer": "19", "a1": "7", "a2": "7"}   # no "clear" action any more


def test_concurrent_goal_presses_each_get_their_own_goal_id(rig):
    import threading
    c, fake, board, _ = rig
    c.post("/api/pregame/begin", json={"override": True}).raise_for_status()
    c.post("/api/clock/start").raise_for_status()
    ids, errs = [], []

    def press():
        try:
            r = c.post("/api/score", json={"team": "home", "delta": 1})
            r.raise_for_status()
            ids.append(r.json()["goal_id"])
        except Exception as e:                      # noqa: BLE001
            errs.append(e)

    threads = [threading.Thread(target=press) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errs and len(ids) == 4 and len(set(ids)) == 4
