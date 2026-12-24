"""Issue #445: the Verlauf after "Spiel fortsetzen" shows the entries of the resumed game, also those from before the resume
(AC1), and no entry of the game in between (AC2); a correction of an entry from before the resume is written for the resumed
game (AC3: Verlauf corrections stay local, docs/API.md; the entry carries the resumed game's number)."""
import pytest
from fastapi.testclient import TestClient

from stadionuhr.engine import Engine
from stadionuhr.journal import Journal, attach, number_of
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

WALL = 1_795_543_261.5


# ---- the journal: Journal.game_entries ------------------------------------------------------------------------------
def clock(data):
    b, j = Scoreboard(), Journal(data, wall=lambda: WALL)
    attach(b, j)
    return b, j


def ids(entries, typ=None):
    return [e["id"] for e in entries if typ is None or e["type"] == typ]


def two_home_goals(b, j):
    b.begin_game()
    b.start_clock()
    b.goal("home")
    b.goal("home")
    return ids(j.entries())


def in_between(b, j):
    """'Neues Spiel' by accident and a guest goal there: the ids of that game."""
    b.reset()
    b.begin_game()
    b.start_clock()
    b.goal("guest")
    return ids(j.entries())


@pytest.mark.parametrize("how", ["neues-spiel", "restart-after-neues-spiel", "twice"])
def test_445_ac1_ac2_the_game_entries_of_a_resumed_game(tmp_path, how):
    b, j = clock(tmp_path)
    before = two_home_goals(b, j)
    saved, first = b.export_state(), j.game
    between = in_between(b, j)
    if how == "restart-after-neues-spiel":
        b, j = clock(tmp_path)                           # a power cut in the game in between
    b.import_state(saved)                                # "Spiel fortsetzen"
    assert j.game == first and j.epoch != first
    b.goal("home")
    after = [x for x in ids(j.entries()) if x not in between]
    if how == "twice":                                   # once more by accident, and back again
        saved = b.export_state()
        between += in_between(b, j)
        b.import_state(saved)
        b.goal("home")
        after = [x for x in ids(j.entries()) if x not in between] + after
    got = j.game_entries()
    assert set(ids(got)) == set(before) | set(after)                      # AC1: before and after the resume
    assert not set(ids(got)) & set(between)                               # AC2: nothing of the game in between
    assert {number_of(e) for e in got} == {first}
    assert ids(got)[:len(before)] == before                               # in action order
    assert len(ids(got, "goal.mark")) == (4 if how == "twice" else 3)


def test_445_a_game_in_its_own_epoch_reads_no_other_file(tmp_path, monkeypatch):
    b, j = clock(tmp_path)
    two_home_goals(b, j)
    in_between(b, j)
    monkeypatch.setattr(Journal, "_read", lambda *a: pytest.fail("an older file was read"))
    assert ids(j.game_entries()) == ids(j.entries())


def test_445_older_files_are_read_once_per_resume(tmp_path, monkeypatch):
    b, j = clock(tmp_path)
    two_home_goals(b, j)
    saved = b.export_state()
    in_between(b, j)
    b.import_state(saved)
    reads = []
    real = Journal._read
    monkeypatch.setattr(Journal, "_read", lambda self, *a: reads.append(a[0]) or real(self, *a))
    j.game_entries()
    n = len(reads)
    assert n >= 1
    b.goal("home")
    assert len(ids(j.game_entries(), "goal.mark")) == 3 and len(reads) == n      # the new goal without a new read


# ---- the Verlauf API ------------------------------------------------------------------------------------------------
@pytest.fixture
def rig(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        yield c, engine, tmp_path


def ok(c, path, body=None):
    r = c.post(path, json=body)
    assert r.status_code == 200, (path, r.text)
    return r.json()


def goal(c, team):
    ok(c, "/api/score", {"team": team, "delta": 1})


def confirmed(c, path):
    """A step that ends the game on the board, confirmed as the panel does it (409 ``game_begun`` names the game)."""
    r = c.post(path, json={})
    if r.status_code == 409:
        r = c.post(path, json={"confirm": r.json()["detail"]["confirm"]})
    assert r.status_code == 200, (path, r.text)


def rows(c, kind=None):
    return [r for r in c.get("/api/history").json()["rows"] if kind is None or r["kind"] == kind]


def resumed(rig):
    """Two home goals, 'Neues Spiel' by accident, a guest goal there, 'Spiel fortsetzen': (ids before, ids in between)."""
    c, engine, data = rig
    ok(c, "/api/pregame/begin", {"override": True})
    ok(c, "/api/clock/start")
    goal(c, "home")
    goal(c, "home")
    ok(c, "/api/clock/stop")
    before = {r["id"] for r in rows(c)}
    engine.autosave(force=True)
    saved = (data / "game.json").read_bytes()
    confirmed(c, "/api/reset")
    ok(c, "/api/pregame/begin", {"override": True})
    ok(c, "/api/clock/start")
    goal(c, "guest")
    ok(c, "/api/clock/stop")
    between = {r["id"] for r in rows(c)}
    key = c.get("/api/state").json()["journal"]
    (data / "game.json").write_bytes(saved)              # the first game is the stored one
    confirmed(c, "/api/game/restore")
    assert c.get("/api/state").json()["journal"] != key  # the panel's Verlauf fetches its rows again (journalKey)
    return before, between


def test_445_ac1_the_verlauf_shows_the_resumed_games_entries_also_from_before(rig):
    c = rig[0]
    before, _ = resumed(rig)
    assert before <= {r["id"] for r in rows(c)}
    goal(c, "home")
    goals = rows(c, "goal")
    assert [g["side"] for g in goals] == ["home"] * 3 and goals[-1]["score"] == "3:0"


def test_445_ac2_the_verlauf_shows_no_entry_of_the_game_in_between(rig):
    c = rig[0]
    before, between = resumed(rig)
    got = {r["id"] for r in rows(c)}
    assert not got & between and got == before


def test_445_ac3_a_correction_from_before_the_resume_is_the_resumed_games(rig):
    c, engine, _ = rig
    resumed(rig)
    j = c.app.state.journal
    first = rows(c, "goal")[0]
    out = ok(c, f"/api/history/{first['id']}/correct", {"delta": 1, "number": 9})
    row = next(r for r in out["rows"] if r["id"] == first["id"])
    assert (row["gs"], row["n"]) == (first["gs"] + 1, 9)
    fix = [e for e in j.entries() if e["type"] == "row.correct"][-1]
    assert fix["target"] == first["id"] and number_of(fix) == j.game != j.epoch
    ok(c, "/api/goal/scorer", {"goal_id": first["id"], "scorer": 12, "assists": [4]})
    assert next(r for r in rows(c) if r["id"] == first["id"])["n"] == 12
    second = rows(c, "goal")[1]
    out = ok(c, f"/api/history/{second['id']}/delete")
    assert second["id"] not in {r["id"] for r in out["rows"]}
    assert all(number_of(e) == j.game for e in j.entries() if e["type"] in ("row.correct", "row.delete", "goal.scorer"))


def again(rig, between=True):
    """The resumed game is saved, 'Neues Spiel' by accident once more (a guest goal there unless not ``between``), and
    'Spiel fortsetzen' again."""
    c, engine, data = rig
    engine.autosave(force=True)
    saved = (data / "game.json").read_bytes()
    confirmed(c, "/api/reset")
    if between:
        ok(c, "/api/pregame/begin", {"override": True})
        ok(c, "/api/clock/start")
        goal(c, "guest")
        ok(c, "/api/clock/stop")
    (data / "game.json").write_bytes(saved)
    confirmed(c, "/api/game/restore")


def test_445_ac1_the_verlauf_open_between_two_resumes_of_the_same_game(rig):
    """The rows read between the two resumes do not stand in for those after the second one (the read-once cache)."""
    c = rig[0]
    before, _ = resumed(rig)
    ok(c, "/api/clock/start")
    goal(c, "home")                                        # in the epoch of the first resume
    ok(c, "/api/clock/stop")
    seen = {r["id"] for r in rows(c, "goal")}              # the Verlauf is open: the older files are read
    assert len(seen) == 3
    again(rig)
    goals = rows(c, "goal")
    assert {g["id"] for g in goals} == seen and [g["side"] for g in goals] == ["home"] * 3


def test_445_the_resumed_games_period_start_is_shown_once(rig):
    """A goal in period 1, 'Neues Spiel' by accident, 'Spiel fortsetzen' at once, the clock starts: the journal writes the
    period's start again in the new epoch (it goes out as before), the Verlauf shows it once."""
    c, engine, data = rig
    ok(c, "/api/pregame/begin", {"override": True})
    ok(c, "/api/clock/start")
    goal(c, "home")
    ok(c, "/api/clock/stop")
    again(rig, between=False)
    ok(c, "/api/clock/start")
    j = c.app.state.journal
    starts = [e for e in j.game_entries() if e["type"] == "period.start"]
    assert [e["period"] for e in starts] == [1] and starts[0]["epoch"] != j.epoch            # the first one
    assert [e["period"] for e in j.entries() if e["type"] == "period.start"] == [1]          # still journaled again: the wire
    marks = [(r["type"], r["period"]) for r in rows(c) if r["kind"] == "period"]
    assert marks == [("game.start", 1), ("period.start", 1)]
