"""#441: no entry and no clock position of a practice ("Uebungsmodus") reaches a linked scoresheet, with one field and with
several; a HockeyOnline test game keeps using the link; after the practice the link goes on with the real game."""
import json
import time

import ho_frames
import pytest
from ho_relay_fakes import FakeRelay, wait_for
from test_horelay_game_number_419 import truth, v197  # noqa: F401 - the fixture
from test_horelay_restart_anchor import mid_period, synced
from test_horelay_resume_number_433 import board, goal, in_order, no_pointer, resume, rising, rows, wire
from test_multi_field_wiring import Site

QUIET_S = 1.5          # longer than the pings after a welcome keep the frames waiting (the relay's bucket)


@pytest.fixture(params=[True, False], ids=["number", "no-number"])
def fake(request):
    relay = FakeRelay()
    relay.v2 = relay.v3 = True
    relay.takes_game = request.param
    yield relay
    assert all(not r.violations for r in relay.rooms.values())
    relay.close()


@pytest.fixture
def site(tmp_path, fake):
    s = Site(tmp_path, fake)
    yield s
    s.stop()


def linked(site, fields):
    if len(fields) > 1:
        site.ok("/api/ho/fields/count", {"count": len(fields)})
    ids = {f: site.pair(f) for f in fields}
    site.online(*fields)
    synced(site, *fields)
    return ids


def about_the_game(fake, lid):
    """Everything but pings and pulls."""
    return [m for m in map(json.loads, list(fake.room(lid).pi_frames)) if m["t"] not in ("ping", "pull")]


def practise(site, *, fields):
    site.ok("/api/practice/start")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    if len(fields) == 1:
        goal(site)
        site.ok("/api/penalty/add", {"team": "guest", "minutes": 2})
    site.ok("/api/clock/stop")
    site.ok("/api/period/end")


@pytest.mark.parametrize("fields", ["A", "ABC"], ids=["one-field", "three-fields"])
@pytest.mark.parametrize("state", [None, "pregame", "live", "final"], ids=["no-sheet", "pregame", "live", "final"])
def test_441_ac1_nothing_of_a_practice_goes_out(site, fake, fields, state):
    ids = linked(site, fields)
    site.ok("/api/reset")
    if state:
        for lid in ids.values():
            fake.host_mode("live" if state == "final" else state, lid)
            if state == "final":
                fake.host_mode("final", lid)
    time.sleep(QUIET_S)
    before = {f: len(about_the_game(fake, lid)) for f, lid in ids.items()}
    practise(site, fields=fields)
    time.sleep(QUIET_S)
    for f, lid in ids.items():
        assert about_the_game(fake, lid)[before[f]:] == [], f
    if fields == "A":                                 # also not on a new connection in the middle of it
        fake.drop_pi(ids["A"])
        wait_for(lambda: fake.room(ids["A"]).connects == 2, what="the reconnect")
        synced(site, "A")
        time.sleep(QUIET_S)
        assert about_the_game(fake, ids["A"])[before["A"]:] == []
        assert site.c.post("/api/ho/test/end").status_code == 200
        wait_for(lambda: len(about_the_game(fake, ids["A"])) > before["A"], what="the anchor of the fresh board")
        assert all(m["t"] in ("anchor", "clock-info") for m in about_the_game(fake, ids["A"])[before["A"]:])
        assert {m["anchor"]["gsMs"] for m in about_the_game(fake, ids["A"])[before["A"]:] if m["t"] == "anchor"} == {0}


def test_441_ac1_the_host_opens_its_next_sheet_during_the_practice(site, fake):
    """The next scoresheet takes over the running Pi game's period start and end: not a practice's."""
    lid = linked(site, "A")["A"]
    site.ok("/api/reset")
    mid_period(site)
    fake.host_mode("live", lid)
    fake.host_mode("final", lid)
    site.ok("/api/reset")
    practise(site, fields="A")
    n = len(rows(fake, lid))
    fake.host_mode("pregame", lid)
    time.sleep(QUIET_S)
    assert len(rows(fake, lid)) == n


def test_441_ac1_nothing_after_a_restart_in_the_practice(site, fake):
    lid = linked(site, "A")["A"]
    site.ok("/api/reset")
    time.sleep(QUIET_S)
    fake.offline(lid)
    practise(site, fields="A")
    site.stop()
    fake.offline(lid, False)
    n = len(rows(fake, lid))
    site.restart()
    site.online("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    assert len(rows(fake, lid)) == n
    assert all(a["gsMs"] == 0 for _, k, _, a in wire(fake, lid) if k == "anchor")


def test_441_ac1_a_real_game_on_the_practice_journal_that_could_not_end(site, fake, monkeypatch):
    """The card takes no pointer, so the practice's journal stays. The stored game resumed on it is sent, the practice is not,
    also not after a restart, where the fresh board is a real game too; the practice after it stays on the clock."""
    lid = linked(site, "A")["A"]
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    wait_for(lambda: len(rows(fake, lid)) == 2, what="start and goal")
    site.engine.autosave(force=True)
    site.ok("/api/reset")
    practise(site, fields="A")
    back = no_pointer(monkeypatch)
    resume(site)
    assert board(site).test == "practice"
    goal(site)
    wait_for(lambda: len(rows(fake, lid)) == 3, what="the resumed game's goal")
    site.engine.autosave(force=True)
    fake.offline(lid)
    goal(site)
    site.stop()
    fake.offline(lid, False)
    site.restart()
    assert board(site).test == "practice"
    site.online("A")
    synced(site, "A")
    wait_for(lambda: len(rows(fake, lid)) == 4, what="the goal from before the restart")
    assert [t for t, _ in rows(fake, lid)] == ["period.start"] + ["goal.mark"] * 3
    if fake.takes_game:
        assert len({n for _, n in rows(fake, lid)}) == 1
    back()
    site.ok("/api/reset")
    assert board(site).test is None
    time.sleep(2 * QUIET_S)                                # the fresh board's own anchor waits behind the pings
    before = len(about_the_game(fake, lid))
    practise(site, fields="A")
    time.sleep(QUIET_S)
    assert about_the_game(fake, lid)[before:] == []


def test_441_ac1_the_game_begun_after_spiel_abbrechen_of_a_practice_that_could_not_end(site, fake, monkeypatch):
    """The card takes no pointer: the board is cleared and the practice's journal stays. The next game on it is a real one."""
    lid = linked(site, "A")["A"]
    site.ok("/api/reset")
    site.ok("/api/practice/start")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    goal(site)
    practice = board(site).game
    no_pointer(monkeypatch)
    site.ok("/api/game/abort")
    assert board(site).test == "practice"
    mid_period(site)
    goal(site, "guest")
    wait_for(lambda: len(rows(fake, lid)) == 2, what="the real game's start and goal")
    time.sleep(QUIET_S)
    assert rows(fake, lid) == [(t, board(site).game if fake.takes_game else None) for t in ("period.start", "goal.mark")]
    assert board(site).game > practice


@pytest.mark.parametrize("entries", [0, 3], ids=["untouched", "played"])
def test_441_ac1_the_game_begun_after_a_restart_in_a_practice_that_cannot_end(site, fake, monkeypatch, entries):
    lid = linked(site, "A")["A"]
    site.ok("/api/reset")
    site.ok("/api/practice/start")
    if entries:
        mid_period(site)
        goal(site)
    no_pointer(monkeypatch)
    site.restart()
    assert board(site).test == "practice"
    site.online("A")
    synced(site, "A")
    mid_period(site)
    goal(site, "guest")
    wait_for(lambda: len(rows(fake, lid)) == 2, what="the real game's start and goal")
    time.sleep(QUIET_S)
    assert rows(fake, lid) == [(t, board(site).game if fake.takes_game else None) for t in ("period.start", "goal.mark")]


def test_441_ac2_a_hockeyonline_test_game_uses_the_link(site, fake):
    lid = linked(site, "A")["A"]
    with site.engine.board.lock:
        site.engine.board.reset()
        board(site).new_game(test="manual-test")
    mid_period(site)
    goal(site)
    wait_for(lambda: [t for t, _ in rows(fake, lid)] == ["period.start", "goal.mark"], what="the test game's entries")
    assert {n for _, n in rows(fake, lid)} == {board(site).game if fake.takes_game else None}
    wait_for(lambda: (fake.room(lid).anchor or {}).get("gsMs") == 300_000
             or (fake.room(lid).anchor or {}).get("gsMs", 0) > 0, what="its clock")


@pytest.mark.parametrize("how", ["resume", "new"])
def test_441_ac3_the_link_goes_on_with_the_real_game(site, fake, how):
    lid = linked(site, "A")["A"]
    site.ok("/api/reset")
    mid_period(site)
    goal(site)
    real = board(site).game
    site.engine.autosave(force=True)
    wait_for(lambda: len(rows(fake, lid)) == 2, what="start and goal")
    site.ok("/api/reset")
    practise(site, fields="A")
    if how == "resume":
        resume(site)
        goal(site)
        more = ["goal.mark"]
    else:
        site.ok("/api/reset")
        mid_period(site)
        goal(site)
        more = ["period.start", "goal.mark"]
    wait_for(lambda: len(rows(fake, lid)) == 2 + len(more), what="the real game goes on")
    time.sleep(QUIET_S)
    assert [t for t, _ in rows(fake, lid)] == ["period.start", "goal.mark", *more]
    rising(fake, lid)
    by_epoch: dict = {}
    for e in fake.stored(lid):
        by_epoch.setdefault(e["epoch"], []).append(e["seq"])
    assert all(s == list(range(1, len(s) + 1)) for s in by_epoch.values())       # no gap
    assert not [m for m in fake.room(lid).pi_sent if m["t"] in ("resend", "nack")]
    if fake.takes_game:
        last = rows(fake, lid)[-1][1]
        assert last == real if how == "resume" else last > real
        in_order(fake, lid, None)


def test_441_only_the_practice_is_missing_from_the_frames_of_197(v197, tmp_path):     # noqa: F811
    """A relay without the number: the same entries, bodies and places as 1.9.7, without the practice's; no anchor of it."""
    cases = [{"version": v, "fields": f, "story": "practice"} for v, f in ((1, "A"), (2, "A"), (3, "ABC"))]
    old, new = ho_frames.both(v197, tmp_path, cases)
    for case, a, b in zip(cases, old, new):
        assert len(a["practices"]) == 2
        for f in case["fields"]:
            of = truth({e["id"]: e["epoch"] for e in a["written"]}, f)
            gone = {e for e, _, _ in a["practices"]}
            want = [r for r in a["stored"][f] if of[r["id"]] not in gone]
            assert len(want) < len(a["stored"][f]) and len(want) >= 3
            got = b["stored"][f]
            if case["fields"] == "A":                                     # one epoch per game, each from seq 1 (its number may be
                assert [r["seq"] for r in got] == [r["seq"] for r in want]         # lower: the host's next sheet in the
                assert len({r["epoch"] for r in got}) == len({r["epoch"] for r in want})      # practice finds no entry of it)
            assert [(r["id"], r["type"], r["body"]) for r in got] == [(r["id"], r["type"], r["body"]) for r in want]

            def times(run):
                rows = [m["anchor"] for m in map(json.loads, run["frames"][f]) if m["t"] == "anchor"]
                return [((r["atServerMs"] - 123_456) / 1000 - ho_frames.WALL0, r["gsMs"], r["running"]) for r in rows]
            assert any(since < t < to for t, _, _ in times(a) for _, since, to in a["practices"])
            # (an anchor of the fresh board may still be due when a practice begins)
            assert all(gs == 0 and not run for t, gs, run in times(b) for _, since, to in b["practices"] if since < t < to)
            assert times(a)[-1] == times(b)[-1]
            assert not b["refused"][f]
