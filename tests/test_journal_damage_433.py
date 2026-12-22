"""#433, damage in the data folder: whatever a byte of the journal, its pointer or the stored game turned into, the server
starts, loses no more than the damaged line, and gives no number and no seq twice (D3). One bound for a number, whatever file it comes
from: above it, it is damage, and at it the numbering goes on (D4)."""
import json
import logging
import shutil

import pytest
from test_game_number_card_433 import Clock

from stadionuhr.engine import Engine
from stadionuhr.journal import GAP, NUMBER_MAX, Journal, number_of
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

BAD = [0, -1, NUMBER_MAX + 1, 2 ** 31, 10 ** 30, 1.5, True, "7", None, [1], {"a": 1}, ""]


def played(root):
    """Two games, the second with a number drawn within the epoch; the stored game is the second."""
    c = Clock(root)
    c.b.reset()
    c.b.begin_game()
    c.b.start_clock()
    c.b.goal("home")
    c.b.stop_clock()
    c.e.autosave(force=True)
    c.boot()
    with c.b.lock:
        c.j.leave()
    c.b.begin_game()
    c.b.start_clock()
    c.b.goal("home")
    c.b.goal("home")
    c.b.stop_clock()
    c.e.autosave(force=True)
    return c


def journal_file(root):
    return max((root / "journal").glob("*.jsonl"), key=lambda f: f.stat().st_size)


def change(f, i, fn):
    lines = f.read_text().splitlines()
    lines[i] = json.dumps(fn(json.loads(lines[i])))
    f.write_text("\n".join(lines) + "\n")


def without(key):
    return lambda e: {("x" + k if k == key else k): v for k, v in e.items()}


def starts(root):
    """The whole server on this card: it starts, the stored game comes back, a new one begins."""
    from guard_answer import OperatorClient as TestClient
    app = create_app(Engine(MockTransport(), Scoreboard()), root / "captures", data_dir=root)
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        assert c.post("/api/game/restore").status_code == 200
        n = app.state.journal.game
        assert c.get("/api/journal").status_code == 200
        assert c.post("/api/reset").status_code == 200
        return n, app.state.journal.game


# ---- D3 ------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("damage", ["line-without-epoch", "start-without-period", "pointer-1e999"])
def test_433_d3_the_server_starts(tmp_path, damage):
    c = played(tmp_path)
    n, top = c.j.game, c.j.top()
    f = journal_file(tmp_path)
    if damage == "line-without-epoch":
        change(f, 0, without("epoch"))                            # of the first game: the epoch is its number too
    elif damage == "start-without-period":
        i = next(i for i, x in enumerate(f.read_text().splitlines()) if '"period.start"' in x)
        change(f, i, without("period"))
    else:
        (tmp_path / "journal" / "current.json").write_text('{"epoch": 1e999, "test": null, "board_mute": false}')
    resumed, new = starts(tmp_path)
    assert resumed == n and new > top


@pytest.mark.parametrize("bad", BAD, ids=lambda v: str(v)[:12])
def test_433_d3_a_line_with_a_damaged_epoch_is_kept(tmp_path, caplog, bad):
    """The name of its file says the epoch: nothing of the game is lost. Said once in the log."""
    c = played(tmp_path)
    want = c.j.since()
    change(journal_file(tmp_path), -1, lambda e: {**e, "epoch": bad})
    with caplog.at_level(logging.WARNING, "stadionuhr.journal"):
        j = Journal(tmp_path)
    assert j.since() == want and len([r for r in caplog.records if "damaged line" in r.message]) == 1


@pytest.mark.parametrize("key", ["id", "type", "gs", "elapsed", "period", "body"])
def test_433_d3_only_the_damaged_line_is_lost_and_its_seq_stays_used(tmp_path, key):
    """The outbox remembers how far it took the seqs: a second entry with the seq of the lost one would never be sent."""
    c = played(tmp_path)
    want, f = c.j.since(), journal_file(tmp_path)
    change(f, -1, lambda e: {**e, key: [1]})
    size = f.stat().st_size
    c.boot()
    assert c.j.since() == want[:-1] and c.j.seq == want[-1]["seq"] and f.stat().st_size == size
    c.b.call_timeout("home")
    again = Journal(tmp_path)
    assert again.since()[-1]["seq"] == want[-1]["seq"] + 1 == again.seq


def test_433_d3_a_start_without_its_period_is_not_written_again(tmp_path):
    c = played(tmp_path)
    for i, e in enumerate(c.j.since()):
        if e["type"] == "period.start":
            change(journal_file(tmp_path), i, without("period"))
    want = c.j.since()
    c.boot()
    assert [e["period"] for e in c.j.since()] == [e["period"] for e in want]
    assert c.e.restore_saved()
    c.b.start_clock()
    assert [e["type"] for e in c.j.since()[len(want):]] == ["clock.run"]


@pytest.mark.parametrize("what", ["journal-file-is-a-folder", "pointer-is-a-folder", "journal-folder-is-a-file", "no-journal-folder",
                                  "no-pointer", "odd-names"])
def test_433_d3_damaged_folders(tmp_path, what):
    c = played(tmp_path)
    n, top, d = c.j.game, c.j.top(), tmp_path / "journal"
    if what == "journal-file-is-a-folder":
        f = journal_file(tmp_path)
        f.unlink()
        f.mkdir()
    elif what == "pointer-is-a-folder":
        (d / "current.json").unlink()
        (d / "current.json").mkdir()
    elif what == "no-pointer":
        (d / "current.json").unlink()
    elif what == "odd-names":
        for name in ("²", "9" * 200, "-5", "1e3", str(2 ** 31)):
            (d / f"{name}.jsonl").write_text("")
    else:
        shutil.rmtree(d)
        if what == "journal-folder-is-a-file":
            d.write_text("")
    resumed, new = starts(tmp_path)
    assert resumed == n and new > top


def test_433_d3_a_damaged_number_in_the_pointer_is_never_guessed(tmp_path):
    """The board without an entry after "Neues Spiel" and a resume: which of its numbers it had is not certain, so a new one."""
    c = played(tmp_path)
    c.b.reset()
    assert c.e.restore_saved()
    c.e.autosave(force=True)
    given, f = c.j.top(), tmp_path / "journal" / "current.json"
    for cur in ({**json.loads(f.read_text()), "game": "x"}, without("game")(json.loads(f.read_text()))):
        f.write_text(json.dumps(cur))
        c.boot()
        with c.b.lock:
            c.j.leave()
        assert c.j.game > given


def flips(data: bytes):
    for i in range(len(data)):
        for bit in (0, 1, 4, 6):
            yield data[:i] + bytes([data[i] ^ (1 << bit)]) + data[i + 1:]


@pytest.mark.parametrize("what", ["pointer", "journal"])
def test_433_d3_any_flipped_bit(tmp_path, what, caplog):
    """The journal starts on every one of them, and the next new game has a number never given; a line costs at most itself."""
    caplog.set_level(logging.CRITICAL)
    live = tmp_path / "live"
    live.mkdir()
    c = played(live)
    top, want = c.j.top(), c.j.since()
    f = journal_file(live) if what == "journal" else live / "journal" / "current.json"
    good = f.read_bytes()
    files = {x: x.read_bytes() for x in (live / "journal").iterdir()}
    for bad in flips(good):
        for x in (live / "journal").iterdir():
            if x not in files:
                x.unlink()
        for x, data in files.items():
            x.write_bytes(data)
        f.write_bytes(bad)
        j = Journal(live)
        if what == "journal":
            assert len(j.since()) >= len(want) - 2, bad           # a flipped end of line takes two lines with it
            assert all(number_of(e) for e in j.since())
            j.goalies()
        j.new_game()
        assert j.game > top, bad


# ---- D4 ------------------------------------------------------------------------------------------------------------------------------
def put_number(root, where, n):
    f = root / "journal" / "current.json"
    if where == "game.json":
        (root / where).write_text(json.dumps({**json.loads((root / where).read_text()), "game_no": n}))
    elif where == "warmup.json":
        (root / where).write_text(json.dumps({**json.loads((root / "game.json").read_text()), "game_no": n}))
    elif where == "file":
        (root / "journal" / f"{n}.jsonl").write_text("")
    elif where == "line":
        change(journal_file(root), -1, lambda e: {**e, "game": n})
    else:
        f.write_text(json.dumps({**json.loads(f.read_text()), where: n}))


SOURCES = ["game.json", "warmup.json", "file", "line", "epoch", "game", "since"]


@pytest.mark.parametrize("where", SOURCES)
@pytest.mark.parametrize("n", [NUMBER_MAX + 1, 2 ** 31, 2 ** 31 + 1])
def test_433_d4_above_the_bound_it_is_damage(tmp_path, where, n):
    c = played(tmp_path)
    top = c.j.top()
    put_number(tmp_path, where, n)
    for _ in range(3):
        c.boot()
        assert c.j.top() < n and c.j.game < n
        c.b.reset()
        assert top < c.j.game <= NUMBER_MAX // 2
        top = c.j.game


@pytest.mark.parametrize("where", SOURCES)
@pytest.mark.parametrize("below", [0, 2])
def test_433_d4_at_the_bound_the_numbering_goes_on(tmp_path, where, below):
    """A damaged number that can just be one: every new game still gets a number the relay takes and never the same one, with
    restarts, resumes and games played in between."""
    c = played(tmp_path)
    given = set(range(1, c.j.top() + 1))
    put_number(tmp_path, where, NUMBER_MAX - below)
    for k in range(8):
        c.boot()
        if k % 2:
            with c.b.lock:
                c.j.leave()
        else:
            c.b.reset()
        c.b.begin_game()
        c.b.goal("home")
        n = c.j.number_on_card()
        assert n == c.j.game == number_of(c.j.since()[-1]) and n not in given and 1 <= n <= NUMBER_MAX, (k, n)
        given.add(n)
        c.e.autosave(force=True)
        c.boot()
        assert c.e.restore_saved() and c.j.game == n               # the stored game still has its own


def test_433_d4_the_top_of_a_backup_has_the_same_bound(tmp_path):
    j = Journal(tmp_path)
    j.take_over(NUMBER_MAX)
    assert GAP < j.game < NUMBER_MAX // 2
    n = j.game
    j.new_game()
    assert j.game == n + 1
