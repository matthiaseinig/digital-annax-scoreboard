"""#433, a restore and the game numbers: after every restore of a backup with a link or a number the next new game is far above
all numbers known, at a random distance (R1); a restore that is refused or rolled back leaves the game its number, also on
the card, and a power cut between the number and the config never gives a number twice (R2).

The whole server against the strict local fake relay; the arithmetic and the refused pointer on the journal alone."""
import errno
import json
import shutil
import time

import pytest
from ho_relay_fakes import wait_for
from test_game_number_card_433 import Clock
from test_horelay_restart_anchor import QUIET_S, mid_period, synced
from test_horelay_resume_number_433 import (  # noqa: F401 - fake and site are fixtures
    SECRETS,
    admin,
    board,
    bundle,
    fake,
    goal,
    link_a,
    put,
    resume,
    site,
    stored_goals,
    wire,
)
from test_multi_field_wiring import Site

from stadionuhr import journal as journal_mod
from stadionuhr.journal import GAP, NUMBER_MAX, SPREAD, Journal


@pytest.fixture
def two(tmp_path, fake):  # noqa: F811
    """Starts a device on a folder of its own."""
    sites = []

    def start(name):
        (tmp_path / name).mkdir(exist_ok=True)
        sites.append(Site(tmp_path / name, fake))
        return sites[-1]
    yield start
    for s in sites:
        s.stop()


def pointer(s):
    cur = json.loads((s.tmp_path / "data" / "journal" / "current.json").read_text())
    return cur.get("game", cur["epoch"]), cur.get("since", 0)


def game_top(data):
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return json.loads(z.read("manifest.json"))["game_top"]


# ---- R1: the next new game after a restore ------------------------------------------------------------------------------------------
def test_433_r1_an_older_backup_on_a_device_that_holds_the_link(two, fake):  # noqa: F811
    """A goes to the spare B with a fresh backup; back to A, whose link was never removed, with a backup of B from before
    B's last two games."""
    a = two("a")
    lid = link_a(a)
    mid_period(a)
    goal(a)
    stored_goals(fake, lid, 1)
    data = bundle(a)
    a.stop()
    b = two("b")
    put(b, data)
    b.online("A")
    synced(b, "A")
    old = bundle(b)
    for k in range(2):
        b.ok("/api/reset")
        mid_period(b)
        goal(b)
        stored_goals(fake, lid, 2 + k)
    b.stop()
    used = {n for _, _, n, _ in wire(fake, lid)} - {None}
    a = two("a")
    a.ok("/api/reset")
    put(a, old)
    a.online("A")
    synced(a, "A")
    a.ok("/api/reset")
    mid_period(a)
    goal(a)
    n = stored_goals(fake, lid, 4)[-1]
    assert n not in used and n > game_top(old) + GAP


def test_433_r1_spares_with_the_same_backup_start_apart(tmp_path):
    starts = set()
    for k in range(6):
        j = Journal(tmp_path / str(k))
        j.take_over(5)
        starts.add(j.game)
        assert 5 + GAP < j.game <= 5 + GAP + SPREAD
        j.new_game()
        starts.add(j.game)
    assert len(starts) == 12


def test_433_r1_the_distance_is_drawn_for_every_restore(tmp_path, monkeypatch):
    drawn = iter([7, 3_000_000, 11])
    monkeypatch.setattr(journal_mod.secrets, "randbelow", lambda n: next(drawn) if n == SPREAD else 1 / 0)
    j = Journal(tmp_path)
    for want in (7, 3_000_000, 11):
        before = j.top()
        j.at_least(0)
        assert j.game == 1                                        # the journal alone: a game that may have begun keeps it
        assert j.top() == before + GAP + 1 + want


def test_433_r1_the_bound_is_far_away():
    """20 restores in a season, all with the widest jump, for 12 seasons; two spares of 500 numbers each meet once in 4000."""
    assert (NUMBER_MAX - 12 * 1000) // (GAP + SPREAD) >= 12 * 20
    assert (500 + 500) / SPREAD < 1 / 4000


@pytest.mark.parametrize("secret", [True, False], ids=["with-link", "number-only"])
def test_433_r1_the_running_game_keeps_its_number_and_the_next_one_is_far_above(site, fake, secret):  # noqa: F811
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    n = board(site).game
    if secret:
        data = bundle(site)
        put(site, data)
    else:
        data = admin(site).get("/api/backup").content
        assert admin(site).post("/api/restore", content=data, headers={"Content-Type": "application/zip"}).status_code == 200
    goal(site)
    assert stored_goals(fake, lid, 2) == [n, n] and pointer(site)[0] == n
    site.engine.autosave(force=True)
    site.restart()                                                # also across a restart
    site.online("A")
    synced(site, "A")
    resume(site)
    goal(site)
    assert stored_goals(fake, lid, 3)[-1] == n
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    assert stored_goals(fake, lid, 4)[-1] > game_top(data) + GAP


def test_433_r1_a_game_begun_on_the_untouched_board_is_a_new_one(site, fake):  # noqa: F811
    """The restore on a board nothing was entered on yet, then the game without another "Neues Spiel"."""
    lid = link_a(site)
    site.ok("/api/reset")
    data = bundle(site)
    put(site, data)
    mid_period(site)
    goal(site)
    assert stored_goals(fake, lid, 1)[0] > game_top(data) + GAP


def test_433_r1_a_practice_stays_a_practice(two, fake):  # noqa: F811
    """A link taken over while a practice is on the board: still nothing of it goes to the scoresheet (#441)."""
    a = two("a")
    lid = link_a(a)
    data = bundle(a)
    a.stop()
    seen = len(wire(fake, lid))
    b = two("b")
    c = admin(b)                                                  # (a new client runs the start of the app, which ends a practice)
    b.ok("/api/practice/start")
    r = c.post("/api/restore", params=SECRETS, content=data, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200 and board(b).practice_on_board
    b.online("A")
    mid_period(b)
    goal(b)
    b.ok("/api/reset")
    mid_period(b)
    goal(b)
    assert len(stored_goals(fake, lid, 1)) == 1
    numbers = {n for _, _, n, _ in wire(fake, lid)[seen:] if n is not None}
    assert numbers == {board(b).game}


# ---- R2: a restore that does not happen ----------------------------------------------------------------------------------------------
def fails_at(site, monkeypatch, where):  # noqa: F811
    """The first config write of the restore is refused, or a step after it fails."""
    target, name = {"config": (site.app.state.config, "_save"), "after": (site.engine.board, "touch")}[where]
    real, n = getattr(target, name), []

    def once(*a, **k):
        n.append(1)
        if len(n) == 1:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(*a, **k)
    monkeypatch.setattr(target, name, once)


@pytest.mark.parametrize("where", ["config", "after"])
def test_433_r2_a_restore_rolled_back_leaves_the_game_its_number(two, fake, monkeypatch, where):  # noqa: F811
    other = two("a")
    link_a(other)
    data = bundle(other)
    other.stop()
    s = two("b")
    lid = link_a(s)
    s.ok("/api/reset")
    mid_period(s)
    goal(s)
    stored_goals(fake, lid, 1)
    s.engine.autosave(force=True)
    n, card = board(s).game, pointer(s)
    with monkeypatch.context() as m:
        fails_at(s, m, where)
        r = admin(s).post("/api/restore", params=SECRETS, content=data, headers={"Content-Type": "application/zip"})
        assert r.status_code == 500 and r.json()["detail"]["rolled_back"] is True
    assert s.app.state.config.get("ho_relay")["link_id"] == lid
    assert board(s).game == n and pointer(s) == card
    s.online("A")
    goal(s)
    assert stored_goals(fake, lid, 2) == [n, n]
    s.restart()
    s.online("A")
    synced(s, "A")
    resume(s)
    goal(s)
    assert stored_goals(fake, lid, 3)[-1] == n
    s.ok("/api/reset")
    assert board(s).game > n


def test_433_r2_a_link_that_stays_after_a_failed_rollback_keeps_the_new_number(two, fake, monkeypatch):  # noqa: F811
    """The new config is in force and the old one is refused: the numbers of before would be another clock's on that link."""
    other = two("a")
    theirs = link_a(other)
    data = bundle(other)
    other.stop()
    s = two("b")
    link_a(s)
    mid_period(s)
    goal(s)
    n = board(s).game
    with monkeypatch.context() as m:
        fails_at(s, m, "after")
        cfg, real, writes = s.app.state.config, s.app.state.config._save, []

        def second():
            writes.append(1)
            if len(writes) == 2:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real()
        m.setattr(cfg, "_save", second)
        r = admin(s).post("/api/restore", params=SECRETS, content=data, headers={"Content-Type": "application/zip"})
        assert "config" in r.json()["detail"]["not_rolled_back"]
    assert s.app.state.config.get("ho_relay")["link_id"] == theirs
    assert board(s).game > n + GAP and pointer(s)[0] == board(s).game


@pytest.mark.parametrize("when", ["before", "after"])
def test_433_r2_a_power_cut_around_the_config(two, fake, tmp_path, monkeypatch, when):  # noqa: F811
    """The card as it is right before and right after the new config: the stored game of this device never goes to the other
    device's link under a number that one may have given. Before: its own link, its own sheet (the outbox holds it under the
    number of before the restore), it goes there under a new number. After: the link is the other device's, whose sheet was
    never this game's: the resumed game stays apart from it (#442), and the next game goes there under a new number."""
    other = two("a")
    theirs = link_a(other)
    for _ in range(3):
        other.ok("/api/reset")
        mid_period(other)
        goal(other)
    stored_goals(fake, theirs, 3)
    data = bundle(other)
    other.stop()
    s = two("b")
    lid = link_a(s)
    s.ok("/api/reset")
    mid_period(s)
    goal(s)
    stored_goals(fake, lid, 1)
    s.engine.autosave(force=True)
    used = {x for link in (lid, theirs) for _, _, x, _ in wire(fake, link)} - {None}
    cfg, real = s.app.state.config, s.app.state.config._save

    def cut():
        if when == "after":
            real()
        if not (tmp_path / "cut").exists():
            shutil.copytree(s.tmp_path / "data", tmp_path / "cut" / "data")
        if when == "before":
            real()
    monkeypatch.setattr(cfg, "_save", cut)
    put(s, data)
    s.stop()
    c = two("cut")
    now = c.app.state.config.get("ho_relay")["link_id"]
    assert now == (lid if when == "before" else theirs)
    c.online("A")
    synced(c, "A")
    resume(c)
    if when == "after":
        assert c.fields.relay("A").status()["apart"] is True, "the other device's sheet is not this game's"
        goal(c)
        time.sleep(QUIET_S)
        assert [x for x in stored_goals_of(fake, now) if x not in used] == []
        c.ok("/api/reset")
        mid_period(c)
    goal(c)
    n = wait_for(lambda: [x for x in stored_goals_of(fake, now) if x not in used], what="the goal")[-1]
    assert n == board(c).game > max(used)
    c.ok("/api/reset")
    assert board(c).game > n


def stored_goals_of(fake, link):  # noqa: F811
    return [e["body"].get("game") for e in fake.stored(link) if e["type"] == "goal.mark"]


def test_433_r2_the_pointer_of_a_taken_back_restore_is_tried_again(tmp_path, monkeypatch):
    """The card refuses the config and then the pointer too: the number is as before at once, on the card as soon as it can."""
    c = Clock(tmp_path)
    c.b.reset()
    c.b.begin_game()
    c.b.goal("home")
    n, f = c.j.game, tmp_path / "journal" / "current.json"
    card = f.read_text()
    monkeypatch.setattr(journal_mod, "RETRY_S", 0.0)
    was = c.j.numbers()
    c.j.take_over(50)
    now = c.j.numbers()
    with monkeypatch.context() as m:
        m.setattr(journal_mod, "atomic_write_json", refuse)
        c.j.put_back(was, now)
        assert c.j.game == n == c.j.number_on_card() and f.read_text() != card
    assert c.j.number_on_card() == n and f.read_text() == card
    c.j.new_game()
    c.j.put_back(was, now)                                        # another game began: nothing goes back
    assert c.j.game > now[1]


def refuse(*_a, **_k):
    raise OSError(errno.ENOSPC, "No space left on device")


def test_433_r2_a_number_the_card_refuses_stops_the_restore(tmp_path, monkeypatch):
    for k, act in enumerate((lambda j: j.take_over(9), lambda j: j.at_least(9, fresh=True))):
        j = Journal(tmp_path / str(k))
        before = j.numbers()
        with monkeypatch.context() as m:
            m.setattr(journal_mod, "atomic_write_json", refuse)
            with pytest.raises(OSError, match="game number"):
                act(j)
        assert j.numbers() == before and Journal(tmp_path / str(k)).game == before[1]
