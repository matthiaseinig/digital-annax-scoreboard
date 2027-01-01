"""#433: "Spiel fortsetzen" brings back the number (``game``, #419) the game had, also after an accidental "Neues Spiel",
Eisdisco, Freier Lauf, Training or a practice; what was entered in between keeps its own number; the next new game gets one
never given before. Also: a board that comes up with nothing to resume is a new game (F1), a backup carries the highest
number (F2), a refused journal pointer never mixes two games (F4), and on every connection the anchor of the game on the
board goes out before its first entry.

The whole server (create_app on a data folder) against the strict local fake relay (ho_relay_fakes.py)."""
import errno
import json
import time

import ho_frames
import pytest
from fastapi.testclient import TestClient
from ho_relay_fakes import FakeRelay, wait_for
from test_horelay_game_number_419 import v197  # noqa: F401 - the fixture
from test_horelay_restart_anchor import mid_period, synced
from test_multi_field_wiring import FAST, Site

from stadionuhr import journal as journal_mod
from stadionuhr.journal import GAP, Journal, attach, number_of
from stadionuhr.state import Scoreboard

QUIET_S = 0.5


@pytest.fixture
def fake():
    relay = FakeRelay()
    relay.v2 = relay.takes_game = True
    yield relay
    assert all(not r.violations for r in relay.rooms.values())
    relay.close()


@pytest.fixture
def site(tmp_path, fake):
    s = Site(tmp_path, fake)
    yield s
    s.stop()


# ---- what the relay saw ------------------------------------------------------------------------------------------------
def wire(fake, link):
    """(connect number, kind, number, frame) of every anchor and entry, in the order they came."""
    out = []
    for conn, f in list(fake.room(link).wire):
        m = json.loads(f)
        if m["t"] == "anchor":
            out.append((conn, "anchor", m["anchor"].get("game"), m["anchor"]))
        elif m["t"] == "entry":
            out.append((conn, "entry", m["body"].get("game"), m))
    return out


def in_order(fake, link, boards):
    """The rule agreed with hockey-online: on every connection the anchor of a game goes out before its first entry.
    ``boards``: the numbers that were on the board during each connection (connect number -> set), None: every number."""
    named: dict[int, set] = {}
    for conn, kind, n, m in wire(fake, link):
        if kind == "anchor":
            named.setdefault(conn, set()).add(n)
        elif boards is None or n in boards.get(conn, ()):
            assert n in named.get(conn, ()), f"connect {conn}: entry {m['type']} of game {n} before any anchor of it"


def rows(fake, link):
    """(type, number) of what the relay stored, in its order."""
    return [(e["type"], e["body"].get("game")) for e in fake.stored(link)]


def goals(fake, link):
    return [n for t, n in rows(fake, link) if t == "goal.mark"]


def rising(fake, link):
    places = [(e["epoch"], e["seq"]) for e in fake.stored(link)]
    assert places == sorted(set(places))
    ids = [e["id"] for e in fake.stored(link)]
    assert len(ids) == len(set(ids))


def anchor_now(fake, link, number):
    """The latest anchor names this game."""
    wait_for(lambda: (fake.room(link).anchor or {}).get("game") == number, what=f"an anchor of game {number}")


def goal(site, team="home"):
    site.ok("/api/score", {"team": team, "delta": 1})


def stored_goals(fake, link, n):
    wait_for(lambda: len(goals(fake, link)) >= n, what=f"{n} goals")
    return goals(fake, link)


def board(site):
    return site.app.state.journal


def link_a(site):
    lid = site.pair("A")
    site.online("A")
    synced(site, "A")
    return lid


def resume(site):
    site.engine.autosave()                        # nothing on the board: nothing written
    r = site.c.post("/api/game/restore")
    assert r.status_code == 200, r.text


# ---- AC: the number comes back --------------------------------------------------------------------------------------------
def into_new_game(site):
    site.ok("/api/reset")


def into_disco(site):
    site.ok("/api/disco", {"active": True, "kind": "disco"})


def into_free_skate(site):
    site.ok("/api/disco", {"active": True, "kind": "free"})


def into_training(site):
    site.ok("/api/disco", {"active": True, "kind": "training"})


def into_practice(site):
    site.ok("/api/reset")
    site.ok("/api/practice/start")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    goal(site, "guest")
    site.ok("/api/clock/stop")


@pytest.mark.parametrize("away", [into_new_game, into_disco, into_free_skate, into_training, into_practice],
                         ids=["new-game", "disco", "free-skate", "training", "practice"])
def test_433_the_resumed_game_has_its_number_again(site, fake, away):
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    first = board(site).game
    assert stored_goals(fake, lid, 1) == [first]
    site.engine.autosave(force=True)
    away(site)
    resume(site)
    assert board(site).game == first
    goal(site)
    assert stored_goals(fake, lid, 2) == [first, first]
    anchor_now(fake, lid, first)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    fresh = stored_goals(fake, lid, 3)[-1]
    used = {n for _, _, n, _ in wire(fake, lid)} - {fresh}
    assert fresh > max(used | {first})
    rising(fake, lid)
    in_order(fake, lid, None)


def test_433_entries_in_between_keep_their_own_number(site, fake):
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    first = board(site).game
    site.engine.autosave(force=True)
    stored_goals(fake, lid, 1)
    saved = (site.tmp_path / "data" / "game.json").read_bytes()
    site.ok("/api/reset")
    mid_period(site)
    goal(site, "guest")
    between = board(site).game
    assert stored_goals(fake, lid, 2) == [first, between] and between > first
    site.engine.autosave(force=True)     # no save of the game in between is pending: the loop would write it over ours (#520)
    (site.tmp_path / "data" / "game.json").write_bytes(saved)       # the first game is still the stored one
    r = site.c.post("/api/game/restore")
    assert r.status_code == 200
    goal(site)
    assert stored_goals(fake, lid, 3) == [first, between, first]
    # a goal of the game in between taken back now is still that game's entry
    anchor_now(fake, lid, first)
    in_order(fake, lid, None)
    rising(fake, lid)


def test_433_also_across_a_restart_after_the_accident(site, fake):
    """New game by accident, power cut, "Spiel fortsetzen"; and a second restart in the resumed game."""
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    first = board(site).game
    site.engine.autosave(force=True)
    stored_goals(fake, lid, 1)
    site.ok("/api/reset")
    for n in (2, 3):
        site.restart()
        site.online("A")
        synced(site, "A")
        resume(site)
        assert board(site).game == first
        goal(site)
        assert stored_goals(fake, lid, n) == [first] * n
        anchor_now(fake, lid, first)
    site.ok("/api/reset")
    assert board(site).game > first + 1                   # not the number the accident took
    in_order(fake, lid, None)


@pytest.mark.parametrize("takes", [True, False], ids=["number", "no-number"])
def test_433_a_period_begun_in_the_game_in_between_does_not_hide_the_start(site, fake, takes):
    """The resumed game waited for its first faceoff, the game in between had period 1: its start goes out all the same, only
    to a relay that can tell whose it is (1.9.7 wrote none)."""
    fake.takes_game = takes
    lid = link_a(site)
    site.ok("/api/reset")
    site.ok("/api/pregame/begin")
    goal(site)
    first = board(site).game
    stored_goals(fake, lid, 1)
    site.engine.autosave(force=True)
    saved = (site.tmp_path / "data" / "game.json").read_bytes()
    site.ok("/api/reset")
    mid_period(site)
    between = board(site).game
    site.engine.autosave(force=True)     # no save of the game in between is pending: the loop would write it over ours (#520)
    (site.tmp_path / "data" / "game.json").write_bytes(saved)
    assert site.c.post("/api/game/restore").status_code == 200
    site.ok("/api/clock/start")
    goal(site)
    stored_goals(fake, lid, 2)
    starts = [n for t, n in rows(fake, lid) if t == "period.start"]
    assert starts == ([between, first] if takes else [None])


# ---- F1: nothing to resume is a new game ------------------------------------------------------------------------------------
def next_game_is_complete(site, fake, lid, old, before):
    """A game begun with "Spiel beginnen" alone: a number of its own, and its period start."""
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    goal(site)
    wait_for(lambda: ("goal.mark", board(site).game) in rows(fake, lid)[before:], what="the goal of the next game")
    new = board(site).game
    assert new > old
    assert [t for t, n in rows(fake, lid)[before:] if n == new][:2] == ["period.start", "goal.mark"]
    assert all(n == new for _, n in rows(fake, lid)[before:])
    in_order(fake, lid, None)


def test_433_f1_a_restart_after_the_end_of_the_game(site, fake):
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    old = board(site).game
    site.ok("/api/game/end")
    site.engine.autosave(force=True)
    wait_for(lambda: [t for t, _ in rows(fake, lid)][-1:] == ["period.end"], what="the end")
    last, before = fake.room(lid).connects, len(rows(fake, lid))

    def after_restart():          # by connection: the fresh board's anchor may be out before restart() returns (#484)
        return [n for conn, k, n, _ in wire(fake, lid) if conn > last and k == "anchor"]
    site.restart()
    site.online("A")
    synced(site, "A")
    wait_for(after_restart, what="the anchor of the fresh board")
    assert set(after_restart()) == {board(site).game}
    assert board(site).game > old
    next_game_is_complete(site, fake, lid, old, before)


def test_433_f1_after_verwerfen(site, fake):
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    old = board(site).game
    stored_goals(fake, lid, 1)
    site.restart()
    seen = len(wire(fake, lid))
    before = len(rows(fake, lid))
    site.online("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    assert wire(fake, lid)[seen:] == []                   # the stored game is offered: no position of the blank board
    sid = site.c.get("/api/game/saved").json()["id"]
    r = site.c.request("DELETE", "/api/game/saved", json={"live": False, "id": sid})
    assert r.status_code == 200, r.text
    wait_for(lambda: len(wire(fake, lid)) > seen, what="the anchor of the fresh board")
    assert {n for _, _, n, _ in wire(fake, lid)[seen:]} == {board(site).game}
    next_game_is_complete(site, fake, lid, old, before)


def test_433_f1_after_verwerfen_of_a_game_without_an_entry(site, fake):
    """Only the warm-up had run, so the journal knows nothing of that game; its number is in the stored game."""
    lid = link_a(site)
    site.ok("/api/reset")
    site.ok("/api/pregame/start")
    old = board(site).game
    anchor_now(fake, lid, old)
    site.engine.autosave(force=True)
    site.restart()
    sid = site.c.get("/api/game/saved").json()["id"]
    r = site.c.request("DELETE", "/api/game/saved", json={"live": False, "id": sid})
    assert r.status_code == 200, r.text
    assert board(site).game > old


def test_433_f1_a_game_begun_while_the_stored_one_is_offered(site, fake):
    """No "Verwerfen", no "Neues Spiel": the operator just begins. Nothing goes out under the stored game's number."""
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    old = board(site).game
    stored_goals(fake, lid, 1)
    site.restart()
    seen, before = len(wire(fake, lid)), len(rows(fake, lid))
    site.online("A")
    synced(site, "A")
    next_game_is_complete(site, fake, lid, old, before)
    assert old not in {n for _, _, n, _ in wire(fake, lid)[seen:]}


def never_times_out(monkeypatch):
    """From the next restart on an entry waits far longer for its anchor than ``wait_for`` does, so "it did not wait for the
    ack timeout" holds or fails whatever the load is: no wall-clock bound (#520)."""
    monkeypatch.setitem(FAST, "ack_timeout_s", 120.0)


def test_433_f1_the_anchor_of_a_game_begun_then_goes_at_once(site, fake, monkeypatch):
    never_times_out(monkeypatch)
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    old = board(site).game
    stored_goals(fake, lid, 1)
    site.restart()
    site.online("A")
    synced(site, "A")
    time.sleep(2.0)                                        # the pings after the welcome are over: the relay's bucket is full
    site.ok("/api/pregame/begin")
    goal(site, "guest")
    assert stored_goals(fake, lid, 2)[-1] == board(site).game > old       # did not wait for the timeout
    in_order(fake, lid, None)


def test_433_f1_a_goal_in_a_mode_that_keeps_the_stored_game_offered(site, fake, monkeypatch):
    """Eisdisco and its kinds do not end the wait for "Spiel fortsetzen". A goal there is another game's: its anchor, then it."""
    never_times_out(monkeypatch)
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    old = board(site).game
    stored_goals(fake, lid, 1)
    site.restart()
    site.online("A")
    synced(site, "A")
    time.sleep(2.0)
    site.ok("/api/disco", {"active": True, "kind": "free"})
    seen = len(wire(fake, lid))
    time.sleep(QUIET_S)
    assert wire(fake, lid)[seen:] == []
    site.ok("/api/pregame/begin")
    goal(site)
    assert stored_goals(fake, lid, 2)[-1] == board(site).game > old       # did not wait for the timeout
    in_order(fake, lid, None)


def test_433_f1_the_fresh_board_before_any_game_is_one_game(site, fake):
    """No new number per restart: a board nobody used stays the game it is."""
    link_a(site)
    n = board(site).game
    for _ in range(2):
        site.restart()
        assert board(site).game == n
    site.ok("/api/reset")
    mid_period(site)
    site.ok("/api/game/end")
    site.restart()
    n = board(site).game
    for _ in range(3):
        site.restart()
        assert board(site).game == n


# ---- F2: backup and restore ---------------------------------------------------------------------------------------------------
SECRETS = {"secrets": 1, "confirm": "export-secrets"}


def admin(site) -> TestClient:
    c = site.client()
    assert c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    return c


def bundle(site) -> bytes:
    r = admin(site).get("/api/backup", params=SECRETS)
    assert r.status_code == 200
    return r.content


def put(site, data: bytes):
    r = admin(site).post("/api/restore", params=SECRETS, content=data, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text


def without_number(data: bytes) -> bytes:
    """The backup as 1.9.7 writes it."""
    import io
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(out, "w") as w:
        for n in z.namelist():
            raw = z.read(n)
            if n == "manifest.json":
                raw = json.dumps({k: v for k, v in json.loads(raw).items() if k != "game_top"}).encode()
            w.writestr(n, raw)
    return out.getvalue()


@pytest.mark.parametrize("old_backup", [False, True], ids=["backup", "backup-of-1.9.7"])
def test_433_f2_a_spare_device_never_gives_a_number_again(tmp_path, fake, old_backup):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a = Site(tmp_path / "a", fake)
    b = None
    try:
        lid = link_a(a)
        for _ in range(4):
            a.ok("/api/reset")
        mid_period(a)
        goal(a)
        stored_goals(fake, lid, 1)
        data = bundle(a)
        a.ok("/api/reset")                                # played on after the backup
        mid_period(a)
        goal(a)
        stored_goals(fake, lid, 2)
        a.stop()
        used = {n for _, _, n, _ in wire(fake, lid)}
        b = Site(tmp_path / "b", fake)
        put(b, without_number(data) if old_backup else data)
        b.online("A")
        synced(b, "A")
        seen = len(wire(fake, lid))
        mid_period(b)
        goal(b)
        stored_goals(fake, lid, 3)
        one = board(b).game
        b.engine.autosave(force=True)
        b.restart()
        b.online("A")
        synced(b, "A")
        resume(b)                                         # its own game, after a restart: the same number
        goal(b)
        assert stored_goals(fake, lid, 4)[-2:] == [one, one]
        b.ok("/api/reset")
        mid_period(b)
        goal(b)
        two = stored_goals(fake, lid, 5)[-1]
        later = {n for _, _, n, _ in wire(fake, lid)[seen:]}
        assert two > one and not used & later
        assert min(later) > max(used)
        in_order(fake, lid, None)
    finally:
        a.stop()
        if b is not None:
            b.stop()


def test_433_f2_the_first_device_takes_over_again(tmp_path, fake):
    """Both devices in turn, each with the other's backup: no number twice."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    sites = [Site(tmp_path / "a", fake), Site(tmp_path / "b", fake)]
    try:
        lid = link_a(sites[0])
        seen: set = set()
        at = 0
        for turn in range(4):
            me, other = sites[turn % 2], sites[1 - turn % 2]
            if turn:
                data = bundle(other)
                other.app.state.config.delete("ho_relay")       # the device is taken off the link
                put(me, data)
                me.online("A")
                synced(me, "A")
            at = len(wire(fake, lid))
            me.ok("/api/reset")
            mid_period(me)
            goal(me)
            stored_goals(fake, lid, turn + 1)
            mine = {n for _, _, n, _ in wire(fake, lid)[at:] if n is not None} - {None}
            assert board(me).game not in seen
            seen |= mine
    finally:
        for s in sites:
            s.stop()


def test_433_f2_a_restore_on_the_same_device_changes_nothing(site, fake):
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    data, n = bundle(site), board(site).game
    put(site, data)
    goal(site)
    assert stored_goals(fake, lid, 2) == [n, n]


# ---- F4: the card refuses the pointer --------------------------------------------------------------------------------------------
def no_pointer(monkeypatch):
    """The card takes everything but journal/current.json. Returns the switch back."""
    real = journal_mod.atomic_write_json

    def bad(path, *a, **k):
        if str(path).endswith("current.json"):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(path, *a, **k)
    monkeypatch.setattr(journal_mod, "atomic_write_json", bad)
    return lambda: monkeypatch.setattr(journal_mod, "atomic_write_json", real)


def test_433_f4_a_game_whose_pointer_was_refused_keeps_its_number_after_a_power_cut(site, fake, monkeypatch):
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    a = board(site).game
    back = no_pointer(monkeypatch)
    site.ok("/api/reset")
    back()
    mid_period(site)
    goal(site)
    b = board(site).game
    assert stored_goals(fake, lid, 2) == [a, b] and b > a
    site.engine.autosave(force=True)
    site.restart()
    site.online("A")
    synced(site, "A")
    resume(site)
    goal(site)
    assert stored_goals(fake, lid, 3) == [a, b, b]
    anchor_now(fake, lid, b)
    site.ok("/api/reset")
    assert board(site).game > b
    in_order(fake, lid, None)


def test_433_f4_resumed_out_of_a_practice_that_cannot_end(site, fake, monkeypatch):
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    a = board(site).game
    stored_goals(fake, lid, 1)
    site.engine.autosave(force=True)
    into_practice(site)
    back = no_pointer(monkeypatch)
    resume(site)
    assert board(site).game == a and board(site).test == "practice"
    goal(site)
    assert stored_goals(fake, lid, 2) == [a, a]
    back()
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    assert stored_goals(fake, lid, 3)[-1] > a
    in_order(fake, lid, None)


# ---- the order: the anchor of a game before its first entry --------------------------------------------------------------------
def test_433_order_new_game_and_goal_at_once(site, fake):
    lid = link_a(site)
    for n in range(1, 4):
        site.ok("/api/reset")
        site.ok("/api/pregame/begin")
        goal(site)                                        # the sampler has not seen the new game yet
        stored_goals(fake, lid, n)
    assert goals(fake, lid) == sorted(set(goals(fake, lid)))
    in_order(fake, lid, None)


def test_433_order_resume_and_goal_at_once(site, fake):
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    first = board(site).game
    site.engine.autosave(force=True)
    stored_goals(fake, lid, 1)
    site.ok("/api/reset")
    site.ok("/api/pregame/begin")                         # while the first game is only offered no anchor goes (#442)
    anchor_now(fake, lid, first + 1)
    resume(site)
    goal(site)
    stored_goals(fake, lid, 2)
    w = [(k, n) for _, k, n, _ in wire(fake, lid)]
    last = max(i for i, x in enumerate(w) if x == ("entry", first))
    assert max(i for i, x in enumerate(w) if x == ("anchor", first)) < last
    assert ("anchor", first) in w[w.index(("anchor", first + 1)):last]       # named again before its goal
    anchor_now(fake, lid, first)


def test_433_order_restart(site, fake):
    """Restart, resume and goal at once: on the new connection the anchor comes first."""
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    stored_goals(fake, lid, 1)
    n = board(site).game
    site.restart()
    resume(site)
    goal(site)
    assert stored_goals(fake, lid, 2) == [n, n]
    in_order(fake, lid, None)


def test_433_order_reconnect_with_a_backlog_over_two_games(site, fake):
    """The entries of the earlier game may go at any time; the game on the board is named first."""
    lid = link_a(site)
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    stored_goals(fake, lid, 1)
    fake.offline(lid)
    wait_for(lambda: site.fields.relay("A").status()["state"] != "online", what="offline")
    goal(site)
    one = board(site).game
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    two = board(site).game
    fake.offline(lid, False)
    assert stored_goals(fake, lid, 3) == [one, one, two]
    last = fake.room(lid).connects
    in_order(fake, lid, {last: {two}})
    rising(fake, lid)
    anchor_now(fake, lid, two)


def test_433_order_three_fields(site, fake):
    ids = {}
    site.ok("/api/ho/fields/count", {"count": 3})
    for f in "ABC":
        ids[f] = site.pair(f)
    site.online(*"ABC")
    synced(site, *"ABC")
    numbers = []
    for n in range(1, 4):
        site.ok("/api/reset")
        site.ok("/api/pregame/begin")
        site.ok("/api/clock/start")                        # at once: one start per field
        site.ok("/api/clock/stop")
        numbers.append(board(site).game)
        for lid in ids.values():
            wait_for(lambda: len(rows(fake, lid)) == n, what="the start")
    for lid in ids.values():
        assert rows(fake, lid) == [("period.start", x) for x in numbers]
        in_order(fake, lid, None)
        anchor_now(fake, lid, numbers[-1])


def test_433_order_an_anchor_that_never_gets_through_does_not_lose_the_goal(site, fake):
    """The exception: the relay takes no anchor. The goal goes after the ack timeout all the same."""
    lid = link_a(site)
    fake.room(lid).refuse_anchors = 10 ** 6
    site.ok("/api/reset")
    site.ok("/api/pregame/begin")
    goal(site)
    assert stored_goals(fake, lid, 1) == [board(site).game]


# ---- a relay without the number: the frames of 1.9.7 ----------------------------------------------------------------------------
EVENINGS = [{"version": v, "fields": f, "story": "evening"} for v, f in ((1, "A"), (2, "A"), (3, "A"), (3, "ABC"))]


def released_since_197(old: list[str], new: list[str]) -> list[str]:
    """The frames of 1.9.7 with the one change since (#465): a goal that releases a penalty restored with the game names that
    penalty's start in ``ends`` (1.9.7 sent null), a start sent before on the same link. Any other difference stays one."""
    starts, out = set(), []
    for a, b in zip(old, new):
        fa, fb = json.loads(a), json.loads(b)
        if (a != b and fa.get("type") == fb.get("type") == "goal.mark" and fa.get("id") == fb.get("id")
                and fa["body"].get("ends") is None and fb["body"].get("ends") in starts
                and {**fb["body"], "ends": None} == fa["body"] and {**fb, "body": None} == {**fa, "body": None}):
            out.append(b)
        else:
            out.append(a)
        if fb.get("type") == "penalty.start":
            starts.add(fb.get("id"))
    return out + old[len(new):]


def test_433_the_frames_to_a_relay_without_the_number_are_those_of_197(v197, tmp_path):     # noqa: F811
    """An accidental new game, resumes, entries in between, an outage, the next scoresheets, a game begun after a restart in
    the epoch of the one before: byte for byte, but for the release of a restored penalty (#465)."""
    old, new = ho_frames.both(v197, tmp_path, EVENINGS)
    for case, a, b in zip(EVENINGS, old, new):
        for f in case["fields"]:
            assert len(a["frames"][f]) > 50 and released_since_197(a["frames"][f], b["frames"][f]) == b["frames"][f], (case, f)


# ---- the journal alone ---------------------------------------------------------------------------------------------------------------
def rig(root):
    b, j = Scoreboard(), Journal(root)
    attach(b, j)
    return b, j


def test_433_a_number_is_never_given_again_after_resume_and_power_cuts(tmp_path):
    """Also when the number was drawn inside an epoch (the fresh board after a restart) and nothing was entered with it."""
    b, j = rig(tmp_path)
    b.begin_game()
    b.goal("home")
    given = {j.game}
    for _ in range(5):
        b, j = rig(tmp_path)
        with b.lock:
            j.leave()
        b.goal("home")
        assert j.game not in given
        given.add(j.game)
    b.reset()
    assert j.game not in given


def test_433_a_save_of_197_keeps_the_number_of_the_journal(tmp_path):
    """game.json without a number: right after the restart it is the journal's own game, number = epoch as in #419."""
    b, j = rig(tmp_path)
    b.reset()
    b.begin_game()
    b.goal("home")
    save = {k: v for k, v in b.export_state().items() if k != "game_no"}
    n = j.game
    b, j = rig(tmp_path)
    b.import_state(save)
    b.goal("home")
    assert [number_of(e) for e in j.since()] == [n] * 3 and all("game" not in e for e in j.since())


def test_433_the_highest_number_survives_a_lost_pointer(tmp_path):
    b, j = rig(tmp_path)
    for _ in range(3):
        b.reset()
        b.goal("home")
    top = j.game
    (tmp_path / "journal" / "current.json").write_text("{")
    _, j = rig(tmp_path)
    assert j.game > top
    (tmp_path / "journal" / "current.json").unlink()
    _, j = rig(tmp_path)
    assert j.game > top + GAP


def test_433_the_rollback_of_the_eisplan_is_no_resume(tmp_path):
    """export_state and import_state of the untouched fresh board after a restart: still not the game from before."""
    b, j = rig(tmp_path)
    b.begin_game()
    b.goal("home")
    n = j.game
    b, j = rig(tmp_path)
    b.import_state(b.export_state())
    b.goal("home")
    assert j.game > n
