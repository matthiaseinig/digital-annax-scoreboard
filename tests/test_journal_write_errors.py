"""Write errors of the local journal (stadionuhr/journal.py): a full card never leaves a torn line in the middle of the
file, a failed append consumes no seq (seq stays gapless on disk), the entry is written with the next successful write,
the state reports the error meanwhile, and a restart cuts only a torn LAST line."""
import builtins
import errno
import json

import stadionuhr.journal as jm
from stadionuhr.journal import Journal, attach
from stadionuhr.state import Scoreboard

_open = builtins.open


class _Failing:
    """A file whose write puts ``part`` of the data on disk and then raises ENOSPC (part 0: nothing reaches the file)."""

    def __init__(self, f, part):
        self.f, self.part = f, part

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()

    def write(self, data):
        n = int(len(data) * self.part)
        if n:
            self.f.write(data[:n])
            self.f.flush()
        raise OSError(errno.ENOSPC, "No space left on device")

    def flush(self):
        pass

    def fileno(self):
        return self.f.fileno()


def full_card(monkeypatch, part):
    def fake_open(p, mode="r", *a, **k):
        f = _open(p, mode, *a, **k)
        return _Failing(f, part) if mode == "ab" else f
    monkeypatch.setattr(jm, "open", fake_open, raising=False)


def disk_seqs(path):
    return [json.loads(line)["seq"] for line in path.read_bytes().splitlines()]


def rig(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5)
    attach(b, j)
    return b, j


def test_partial_write_never_leaves_a_torn_line_and_consumes_no_seq(tmp_path, monkeypatch):
    b, j = rig(tmp_path)
    b.call_timeout("home")                                        # seq 1 on disk
    full_card(monkeypatch, 0.5)
    b.call_timeout("guest")                                       # half a line reaches the card, then ENOSPC
    assert j.seq == 1 and j.head()["pending"] == 1 and j.head()["error"]
    assert disk_seqs(j.path()) == [1]                             # the half line is gone at once
    monkeypatch.undo()
    b.goal("home")                                                # space is back: the pending entry goes first
    assert j.head()["pending"] == 0 and j.head()["error"] is None
    assert disk_seqs(j.path()) == [1, 2, 3]
    assert [e["type"] for e in j.since()] == ["timeout", "timeout", "goal.mark"]
    assert j.since()[1]["body"] == {"team": "guest"}
    j2 = Journal(tmp_path)                                         # restart: nothing lost, seq gapless
    assert [e["seq"] for e in j2.since()] == [1, 2, 3] and j2.seq == 3


def test_full_write_failure_keeps_the_action_and_reports_the_error(tmp_path, monkeypatch):
    b, j = rig(tmp_path)
    b.call_timeout("home")
    full_card(monkeypatch, 0)
    b.goal("guest")
    b.goal("guest")
    assert b.guest.score == 2                                     # the actions happened on the board
    assert j.seq == 1 and j.head()["pending"] == 2
    assert [e["type"] for e in j.entries()] == ["timeout", "goal.mark", "goal.mark"]   # the Verlauf still shows them
    assert disk_seqs(j.path()) == [1]
    j2 = Journal(tmp_path)                                         # a restart while the card is full: seq 1 only
    assert j2.seq == 1
    monkeypatch.undo()
    b.goal("home")
    assert disk_seqs(j.path()) == [1, 2, 3, 4] and j.seq == 4


def test_a_failed_truncate_is_repaired_before_the_next_append(tmp_path, monkeypatch):
    b, j = rig(tmp_path)
    b.call_timeout("home")
    full_card(monkeypatch, 0.5)
    monkeypatch.setattr(jm.os, "truncate", lambda *a: (_ for _ in ()).throw(OSError(errno.EIO, "io")))
    b.call_timeout("guest")
    assert len(j.path().read_bytes().splitlines()) == 2             # the half line is still there for now
    monkeypatch.undo()
    b.goal("home")
    assert disk_seqs(j.path()) == [1, 2, 3]                        # cut back before the next line


def test_restart_cuts_only_a_torn_last_line_and_keeps_later_good_lines(tmp_path):
    b, j = rig(tmp_path)
    b.call_timeout("home")
    b.call_timeout("guest")
    b.goal("home")
    path = j.path()
    lines = path.read_bytes().splitlines(keepends=True)
    # an old build left half of seq 2 in the middle, glued to seq 3 (no newline between them)
    bad = lines[0] + lines[1][: len(lines[1]) // 2] + lines[2]
    path.write_bytes(bad)
    j2 = Journal(tmp_path)
    assert [e["seq"] for e in j2.since()] == [1, 3]               # seq 3 survives the bad line before it
    assert path.read_bytes() == bad                                # nothing after the bad line is cut
    path.write_bytes(bad + b'{"id":"suj_torn","seq"')               # a torn LAST line is cut, the rest stays
    assert [e["seq"] for e in Journal(tmp_path).since()] == [1, 3] and path.read_bytes() == bad


def test_a_new_game_drops_the_pending_entries_of_the_old_one(tmp_path, monkeypatch):
    b, j = rig(tmp_path)
    full_card(monkeypatch, 0)
    b.call_timeout("home")
    monkeypatch.undo()
    b.reset()
    assert j.head()["pending"] == 0 and j.seq == 0
    b.call_timeout("guest")
    assert disk_seqs(j.path()) == [1]


def test_the_state_reports_the_journal_error_and_the_verlauf_shows_waiting_entries(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from stadionuhr.engine import Engine
    from stadionuhr.server import create_app
    from stadionuhr.transport import MockTransport
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        c.post("/api/pregame/begin").raise_for_status()
        full_card(monkeypatch, 0.5)
        s = c.post("/api/timeout", json={"team": "home"}).json()
        assert s["journal_error"] and s["journal"]["pending"] == 1 and s["timeout"]["active"]
        rows = c.get("/api/history").json()["rows"]
        assert [r["kind"] for r in rows if r["source"] == "local"] == ["timeout"]    # shown although not on the card
        monkeypatch.undo()
        s = c.post("/api/timeout/cancel").json()
        assert s["journal_error"] is None and s["journal"]["pending"] == 0


# ---- leaving a test journal: the test file goes only once the pointer says so ---------------------------------------
def pointer_fails(monkeypatch, times):
    """The next ``times`` pointer saves raise ENOSPC (any other atomic write goes through)."""
    left, real = [times], jm.atomic_write_json

    def fake(path, data, *a, **k):
        if str(path).endswith("current.json") and left[0] > 0:
            left[0] -= 1
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(path, data, *a, **k)
    monkeypatch.setattr(jm, "atomic_write_json", fake)
    return left


def test_a_test_journal_is_kept_running_when_the_pointer_cannot_be_saved(tmp_path, monkeypatch):
    b, j = rig(tmp_path)
    j.new_game(test="practice")
    b.call_timeout("home")
    test_file, epoch = j.path(), j.epoch
    assert test_file.exists()
    pointer_fails(monkeypatch, 2)                                      # the save and its one retry fail
    b.reset()
    assert j.test == "practice" and j.epoch == epoch and j.seq == 1 and test_file.exists()
    assert j.head()["error"] and "pointer" in j.head()["error"].lower()
    assert json.loads((tmp_path / "journal" / "current.json").read_text()) == {"epoch": epoch, "test": "practice",
                                                                            "board_mute": False}
    b.call_timeout("guest")                                            # the test keeps writing its own file
    assert disk_seqs(test_file) == [1, 2] and j.head()["error"]        # the error stays until the test really ends
    b.reset()                                                          # the card takes it again: now it ends
    assert j.test is None and not test_file.exists() and j.head()["error"] is None


def test_one_failed_pointer_save_is_retried(tmp_path, monkeypatch):
    b, j = rig(tmp_path)
    j.new_game(test="practice")
    b.call_timeout("home")
    test_file = j.path()
    left = pointer_fails(monkeypatch, 1)
    b.reset()
    assert left == [0] and j.test is None and not test_file.exists() and j.head()["error"] is None
    assert json.loads((tmp_path / "journal" / "current.json").read_text())["test"] is None


def test_ending_a_test_on_a_card_that_takes_no_pointer_answers_journal_error(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from stadionuhr.engine import Engine
    from stadionuhr.server import create_app
    from stadionuhr.transport import MockTransport
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        s = c.post("/api/practice/start").json()
        c.post("/api/pregame/begin").raise_for_status()
        test_file = tmp_path / "ho" / "test" / "journal" / f"{s['journal']['epoch']}.jsonl"
        assert test_file.exists()
        for path in ("/api/ho/test/end", "/api/reset"):
            pointer_fails(monkeypatch, 2)
            r = c.post(path, json={})
            assert r.status_code == 503 and r.json()["detail"]["code"] == "journal_error", (path, r.text)
            s = c.get("/api/state").json()
            assert s["journal"]["test"] == "practice" and s["journal_error"] and test_file.exists()
            monkeypatch.undo()
        s = c.post("/api/ho/test/end").json()
        assert s["journal"]["test"] is None and s["journal_error"] is None and not test_file.exists()


def test_a_test_that_starts_on_a_card_without_pointer_runs_and_says_so(tmp_path, monkeypatch):
    b, j = rig(tmp_path)
    pointer_fails(monkeypatch, 2)
    assert j.new_game(test="practice") is True
    assert j.test == "practice" and j.pointer_error and "pointer" in j.head()["error"].lower()
    monkeypatch.undo()
    assert j.new_game() is True and j.pointer_error is None and j.head()["error"] is None
