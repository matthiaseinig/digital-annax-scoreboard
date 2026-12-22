"""#420, the findings of the independent check of PR #439: what the automatic time before a game must never do.

1. A stored real game stays stored and offered, and no clock anchor goes out, while only the automatic time before another
   game is on the board.
2. After a power cut any choice of the operator ends the wait for the stored warm-up.
3. A game that never began blocks nothing any more 60 minutes after its planned start.
4. One horn per entry, also over a restart.
5. The game clock started during the horn ends it."""
import json
import time
from datetime import datetime, timedelta

import pytest
from eisplan_fakes import URL
from ho_relay_fakes import wait_for
from test_horelay_restart_anchor import QUIET_S, anchors, clock_site, fake, mid_period, synced  # noqa: F401  (fixtures)
from test_testmode import TimedLine
from test_warmup_420 import DARK, LIT, LONG_HORN, START_UP, TITLE, WEB, T, adopted, mono, rink, tod  # noqa: F401  (fixtures)

from stadionuhr import linetest, server, updater, warmup
from stadionuhr.eisplan.fetch import Fetched
from stadionuhr.eisplan.parse import TZ
from stadionuhr.engine import Engine
from stadionuhr.protocol import BYTE_S, HORN, encode_horn
from stadionuhr.state import Scoreboard
from stadionuhr.wallclock import WallClock


def game_file(r):
    p = r.data / "data" / "game.json"
    return p.read_bytes() if p.exists() else None


def offered(r):
    """What the start page offers for "Spiel fortsetzen" (its card shows only with ``on_board`` false)."""
    s = r.client.get("/api/game/saved").json()
    return s and (s["home"], s["guest"], s["on_board"])


def real_game(r):
    """A real game (2:1, the clock ran), then the service starts again and offers it. Returns the stored file."""
    r.post("/api/pregame/begin")
    r.post("/api/clock/start")
    r.run(65)
    r.post("/api/clock/stop")
    for team in ("home", "home", "guest"):
        r.post("/api/score", {"team": team, "delta": 1})
    r.run(3)
    r.restart()
    assert offered(r) == (2, 1, False)
    return game_file(r)


# ---- 1: the stored real game ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kill", [True, False])
def test_439_f1_the_automatic_time_never_touches_a_stored_game(rink, kill):  # noqa: F811
    """From the take-over at T-40 over the warm-up and the horn to T+10 min, with a restart in every phase."""
    r = rink(50)
    stored = real_game(r)
    r.to(T - timedelta(minutes=40))
    adopted(r)
    for at, phase in ((-35, "before"), (-25, "warmup"), (-10, "start"), (10, "over")):
        r.to(T + timedelta(minutes=at), dt=1)
        assert r.pg["auto"]["phase"] == phase
        assert (game_file(r), offered(r)) == (stored, (2, 1, False)), phase
        r.restart(took=4, kill=kill)
        assert r.pg["auto"]["phase"] == phase, "the warm-up of the new game goes on by itself"
        assert (game_file(r), offered(r)) == (stored, (2, 1, False)), f"restart in {phase}"
    assert r.horns() == [LONG_HORN]
    s = r.post("/api/game/restore")                                         # "Spiel fortsetzen" still works
    assert (s["home"]["score"], s["guest"]["score"], s["pregame"]["auto"]) == (2, 1, None)
    r.run(3)
    r.restart()
    assert r.pg["auto"] is None and offered(r) == (2, 1, False), "the resumed game is the stored one, the warm-up is over"


@pytest.mark.parametrize("how", [("/api/pregame", {"mode": "clock"}), ("/api/pregame/reset", None),
                                 ("/api/pregame/begin", None), ("/api/reset", None),
                                 ("/api/disco", {"active": True, "kind": "free"})])
@pytest.mark.parametrize("before", [40, 20])
def test_439_f1_leaving_the_automatic_time_keeps_the_stored_game(rink, before, how):  # noqa: F811
    r = rink(50)
    stored = real_game(r)
    r.to(T - timedelta(minutes=before))
    adopted(r)
    r.run(3)
    r.post(*how)
    r.run(3)
    assert (game_file(r), offered(r)) == (stored, (2, 1, False))
    r.restart()
    assert r.pg["auto"] is None and (game_file(r), offered(r)) == (stored, (2, 1, False))


@pytest.mark.parametrize("how", ["countdown", "pause", "game"])
def test_439_f1_a_countdown_by_hand_and_the_game_take_the_place_of_the_stored_game(rink, how):  # noqa: F811
    """The operator plays the new game, so that is the one to store. A countdown alone is no game: after a restart the
    interrupted one is offered again (#442)."""
    r = rink(50)
    real_game(r)
    r.to(T - timedelta(minutes=20))
    adopted(r)
    r.run(3)
    r.post("/api/pregame/pause")                                            # takes the countdown over by hand
    if how == "countdown":
        r.post("/api/pregame/start")
    if how == "game":
        r.post("/api/clock/start")
    r.run(3)
    assert offered(r) == (0, 0, True)
    r.restart()
    assert offered(r) == ((0, 0, False) if how == "game" else (2, 1, False)) and r.pg["auto"] is None


def test_439_f1_discarding_the_stored_game_leaves_the_automatic_time(rink):  # noqa: F811
    r = rink(50)
    real_game(r)
    r.to(T - timedelta(minutes=20))
    adopted(r)
    r.run(3)
    sid = r.client.get("/api/game/saved").json()["id"]
    a = r.client.request("DELETE", "/api/game/saved", json={"id": sid, "live": False})
    assert (a.status_code, a.json()["discarded"], a.json()["cleared"]) == (200, True, False)
    assert r.pg["auto"]["phase"] == "warmup" and offered(r) is None
    r.restart()
    assert r.pg["auto"]["phase"] == "warmup" and offered(r) is None


def plan_in(site, minutes):
    """The Eisplan has a game whose planned start is in ``minutes``; the operator takes it over."""
    at = (datetime.now(TZ) + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
    title = f"Spieltermin: Senioren ESVT - Musterstadt Spielbeginn: {at:%H:%M}"
    ics = ("BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//synthetic//439//EN\nBEGIN:VEVENT\nUID:t@example.invalid\n"
           f"DTSTART;TZID=Europe/Berlin:{at:%Y%m%dT%H%M}00\nDTEND;TZID=Europe/Berlin:{at + timedelta(hours=1):%Y%m%dT%H%M}00\n"
           f"SUMMARY:{title}\nEND:VEVENT\nEND:VCALENDAR\n").encode()
    site.app.state.eisplan.fetcher = lambda url, **kw: Fetched(ics)
    site.ok("/api/admin/unlock", {"pin": "0000"})
    site.ok("/api/eisplan/config", {"url": URL})
    assert site.app.state.eisplan.refresh() is True
    day = at.strftime("%Y-%m-%d")
    e = next(x for x in site.c.get("/api/eisplan", params={"date": day}).json()["entries"] if x["title"] == title)
    site.ok("/api/eisplan/adopt", {"date": day, "start": e["start"], "title": title})


@pytest.mark.parametrize("how", ["restart", "clock"])
@pytest.mark.parametrize("minutes", [50, 20])
def test_439_f1_no_anchor_of_the_new_game_reaches_the_sheet(clock_site, fake, monkeypatch, minutes, how):  # noqa: F811
    monkeypatch.setattr(server, "ANCHOR_HOLD_RECHECK_S", 0.1)
    site = clock_site
    link = site.pair("A")
    site.online("A")
    gs = mid_period(site)
    wait_for(lambda: anchors(fake, link) and anchors(fake, link)[-1]["gsMs"] == gs, what="mid-period anchor")
    site.restart()
    site.online("A")
    synced(site, "A")
    before = len(anchors(fake, link))
    plan_in(site, minutes)
    time.sleep(2.5)                                                         # longer than the autosave waits
    if how == "restart":
        site.restart()
        site.online("A")
        synced(site, "A")
    else:
        site.ok("/api/pregame", {"mode": "clock"})
        time.sleep(2.5)
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == [], "the sheet would jump back to the start of the game"
    assert site.c.get("/api/game/saved").json()["on_board"] is False
    site.ok("/api/game/restore")
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="anchor after the resume")
    assert a["gsMs"] == gs


# ---- 2: after a power cut, the clock not synchronised yet ----------------------------------------------------------------
OTHER = "Spieltermin: Senioren ESVT - Beispielheim Spielbeginn: 20:00"


def power_cut(rink):  # noqa: F811
    """Game A ran its warm-up; the power came back, the time of day is not right yet."""
    r = rink(25, TITLE, OTHER)
    adopted(r)
    r.run(3)
    r.synced = False
    r.restart(took=60)
    assert r.pg["auto"] is None and r.e.sequence_waits()
    return r


CHOICES = {
    "entry": lambda r: adopted(r, OTHER),
    "same entry": adopted,
    "mode": lambda r: r.post("/api/preset", {"key": "DEB_U13", "keep": True}),
    "same mode": lambda r: r.post("/api/preset", {"key": r.b.preset.key, "keep": True}),
    "new game": lambda r: r.post("/api/preset", {"key": "DEB_U13"}),
    "team": lambda r: r.client.post("/api/team/guest", json={"name": "Beispielheim"}).raise_for_status(),
    "time": lambda r: r.post("/api/pregame", {"seconds": 300}),
    "time of day": lambda r: r.post("/api/pregame", {"mode": "clock"}),
    "clock reset": lambda r: r.post("/api/pregame/reset"),
    "game clock": lambda r: r.post("/api/clock", {"seconds": 60}),
    "reset": lambda r: r.post("/api/reset"),
    "begin": lambda r: r.post("/api/pregame/begin"),
    "practice and back": lambda r: (r.post("/api/practice/start"), r.post("/api/reset")),
}


@pytest.mark.parametrize("what", list(CHOICES))
def test_439_f2_a_choice_since_the_start_ends_the_wait(rink, what):  # noqa: F811
    r = power_cut(rink)
    CHOICES[what](r)
    r.e.step()

    def board():
        s = r.client.get("/api/state").json()
        return s["preset"], s["home"], s["guest"], s["phase"], s["prestart"]["faceoff_at"], s["pregame"], s["clock"]
    before = board()
    assert not r.e.sequence_waits()
    r.synced = True
    assert r.app.state.resume_sequence() is False
    r.e.step()
    assert board() == before and before[5]["auto"] is None
    r.run(3)
    r.restart()                                                             # and it does not come back later either
    assert r.pg["auto"] is None


def test_439_f2_without_a_choice_the_warm_up_goes_on(rink):  # noqa: F811
    r = power_cut(rink)
    r.run(5)
    assert r.e.sequence_waits() and (r.data / "data" / "warmup.json").exists()
    r.synced = True
    assert r.app.state.resume_sequence() is True
    assert r.pg["auto"]["phase"] == "warmup" and not r.e.sequence_waits()


def test_439_f2_the_server_goes_on_by_itself_once_the_clock_is_right(rink, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "SEQUENCE_RECHECK_S", 0.05)
    r = power_cut(rink)
    time.sleep(0.2)
    assert r.pg["auto"] is None
    r.synced = True
    wait_for(lambda: r.pg["auto"], what="the warm-up")
    assert r.pg["auto"]["phase"] == "warmup"


def test_439_f2_the_stored_game_stays_offered_while_the_warm_up_waits(rink):  # noqa: F811
    r = rink(50)
    stored = real_game(r)
    r.to(T - timedelta(minutes=25))
    adopted(r)
    r.run(3)
    r.synced = False
    r.restart()
    assert r.e.sequence_waits() and (game_file(r), offered(r)) == (stored, (2, 1, False))
    s = r.post("/api/game/restore")                                         # resuming it is a choice too
    r.synced = True
    assert s["home"]["score"] == 2 and r.app.state.resume_sequence() is False
    assert r.client.get("/api/state").json()["home"]["score"] == 2


# ---- 3: a game that never began ---------------------------------------------------------------------------------------
LIMIT = timedelta(seconds=3600)


def blocked(r):
    """Refused because of the game on the board: (an update, a trainer phone)."""
    return r.client.get("/api/state").json()["update_blocked"], r.app.state.auth.trainer_gate() is not None


def test_439_f3_a_game_that_never_began_stops_blocking_60_minutes_after_its_planned_start(rink):  # noqa: F811
    assert warmup.NEVER_BEGAN_S == LIMIT.total_seconds()
    r = rink(20, TITLE, "Eisdisco")
    adopted(r)
    r.run(3)
    r.to(T + LIMIT - timedelta(seconds=1), dt=1)
    assert (r.pg["auto"]["phase"], r.shown(), blocked(r)) == ("over", (START_UP, LIT), (True, True))
    assert r.adopt("Eisdisco").json()["detail"]["code"] == "touched"
    r.run(1)
    assert (r.pg["auto"], r.pg["mode"], blocked(r)) == (None, "clock", (False, False))
    assert r.shown() == (tod(r.wall), DARK), "as without a game: the time of day, score and period dark"
    assert r.horns() == [LONG_HORN]
    s = r.client.get("/api/state").json()
    assert s["pregame"]["active"] and s["guest"]["name"] == "Musterstadt", "the prepared game is still there to begin"
    r.run(3)
    assert not (r.data / "data" / "warmup.json").exists()
    assert r.client.post("/api/practice/start").status_code == 200


def test_439_f3_a_moved_start_moves_the_limit(rink):  # noqa: F811
    r = rink(0.5)                                                           # 30 s before the planned start
    adopted(r)
    r.post("/api/pregame", {"seconds": 1800})                               # the game begins half an hour late
    r.to(T + timedelta(minutes=89), dt=1)
    assert r.pg["auto"]["phase"] == "over" and blocked(r) == (True, True)
    r.run(31, dt=1)
    assert r.pg["auto"] is None and blocked(r) == (False, False)


@pytest.mark.parametrize("synced", [True, False])
@pytest.mark.parametrize(("early", "back"), [(1, True), (0, False)])
def test_439_f3_a_restart_brings_it_back_only_until_then(rink, synced, early, back):  # noqa: F811
    r = rink(20)
    adopted(r)
    r.run(3)
    r.synced = synced
    r.restart(took=(T + LIMIT - r.wall).total_seconds() - early)
    if not synced:                                                          # after a power cut: once the clock is right
        assert r.pg["auto"] is None
        r.synced = True
        assert r.app.state.resume_sequence() is back
    assert (r.pg["auto"] is not None) is back
    assert blocked(r) == (back, back)


def test_439_f3_a_game_that_began_is_never_touched_by_the_limit(rink):  # noqa: F811
    r = rink(1)
    adopted(r)
    r.run(70)
    r.post("/api/clock/start")
    r.run(10)
    r.post("/api/clock/stop")
    r.to(T + LIMIT + timedelta(minutes=5), dt=5)
    s = r.client.get("/api/state").json()
    assert s["update_blocked"] and not s["pregame"]["active"] and s["clock"]["elapsed"] >= 9


def test_439_f3_the_refusals_before_a_game_say_the_way_out(rink):  # noqa: F811
    out = "\u201eZur\u00fccksetzen\u201c"
    r = rink(20, TITLE, "Eisdisco")
    adopted(r)
    r.run(1)
    practice = r.client.post("/api/practice/start").json()["detail"]
    other = r.adopt("Eisdisco").json()["detail"]
    assert (practice["code"], other["code"]) == ("game_running", "touched")
    texts = [practice["message"], other["message"], r.app.state.auth.trainer_gate(), updater.REFUSAL_TEXT["game_on_board"],
             linetest.TEXT["game_on_board"]]
    de, en = (json.loads((WEB / "i18n" / f"{x}.json").read_text("utf-8")) for x in ("de", "en"))
    keys = ("update.gameOnBoard", "update.refuse.game_on_board", "eplan.err.touched", "linetest.err.game_on_board")
    assert [t for t in texts + [de[k] for k in keys] if out not in t] == []
    assert [k for k in keys if "\u201cReset\u201d" not in en[k]] == []
    r.post("/api/pregame/reset")                                            # ... and it is one
    assert blocked(r) == (False, False)
    r.post("/api/pregame/begin")
    r.post("/api/score", {"team": "home", "delta": 1})
    assert out not in r.app.state.auth.trainer_gate(), "a game that runs is not reset for a phone"


# ---- 4: one horn per entry ---------------------------------------------------------------------------------------------
def test_439_f4_a_clock_set_back_after_a_restart_sounds_no_second_horn(rink):  # noqa: F811
    r = rink(15.5)
    adopted(r)
    r.run(40)
    assert r.horns() == [LONG_HORN]
    r.restart(took=2)
    r.jump(-30)
    assert r.pg["auto"]["phase"] == "warmup"
    r.run(60)
    assert r.pg["auto"]["phase"] == "start" and r.horns() == [LONG_HORN]


@pytest.mark.parametrize("restart", [False, True])
def test_439_f4_the_same_entry_again_sounds_no_second_horn(rink, restart):  # noqa: F811
    """The operator shortens the warm-up, the horn sounds, then the entry is taken over again: its own warm-up shows again."""
    r = rink(20, TITLE, OTHER)
    adopted(r)
    r.post("/api/pregame", {"seconds": 20})
    r.post("/api/pregame", {"seconds": 10})                                 # (moved twice: still the same entry)
    r.run(12)
    assert r.horns() == [LONG_HORN]
    if restart:
        r.run(3)
        r.restart()
    s = adopted(r)
    assert s["pregame"]["auto"]["phase"] == "warmup" and s["prestart"]["faceoff_at"] == int(T.timestamp() * 1000)
    r.run(5 * 60)
    assert r.pg["auto"]["phase"] == "start" and r.horns() == [LONG_HORN]
    adopted(r, OTHER)                                                       # another game has its own horn
    r.to(T + timedelta(minutes=16), dt=1)
    assert r.horns() == [LONG_HORN, LONG_HORN]


def test_439_f4_a_new_time_after_the_horn_is_a_new_warm_up(rink):  # noqa: F811
    """Set back into the warm-up, the operator types a new time: that countdown ends with its horn."""
    r = rink(15.5)
    adopted(r)
    r.run(40)
    r.jump(-30)
    r.post("/api/pregame", {"seconds": 60})
    r.run(61)
    assert r.horns() == [LONG_HORN, LONG_HORN]


def test_439_f4_the_saved_file_goes_both_ways(rink):  # noqa: F811
    """A save without the new keys (v1.9.7, an earlier build) loads, junk in them is no horn, and the old keys stay as they were."""
    r = rink(15.5)
    adopted(r)
    r.run(40)
    d = r.b.export_state()
    assert d["pregame"]["horned"] == [(T - timedelta(minutes=15)).timestamp()]
    assert {"active", "mode", "length", "remaining", "done"} <= set(d["pregame"]) and d["version"] == 1
    for junk in (None, 5, "x", [True, "1", None, float("nan")], {"a": 1}):
        b = Scoreboard()
        b.import_state({**d, "pregame": {**d["pregame"], "horned": junk}})
        assert b.sequence == r.b.sequence and b.export_state()["pregame"]["horned"] == []
    old = {k: v for k, v in d["pregame"].items() if k not in ("horned", "auto")}
    b = Scoreboard()
    b.import_state({**d, "pregame": old})
    assert b.pregame_active and b.sequence is None


# ---- 5: the game clock started during the horn ----------------------------------------------------------------------------
def horn_on_the_wire():
    """The real engine and sender on a line that takes as long as the wire (TimedLine): the automatic horn has begun."""
    now = [T.timestamp() - 900 - 1]
    line = TimedLine()
    e = Engine(line, Scoreboard(), auto_send=True,
               wallclock=WallClock(now=lambda: datetime.fromtimestamp(now[0], TZ), synced=lambda: True, ttl=0))
    e.board.set_faceoff(T.timestamp())
    e.step()
    now[0] += 1
    e.step()
    wait_for(lambda: any(d[:1] == HORN[:1] for d in line.started), what="the horn on the line")
    return e, line


def test_439_f5_the_game_clock_started_during_the_horn_shows_at_once():
    e, line = horn_on_the_wire()
    try:
        time.sleep(0.3)
        e.board.start_clock()
        t0 = time.monotonic()
        e.step()
        wait_for(lambda: any(d[:1] == b"a" and t > t0 for t, _, d in line.writes), what="the running clock")
        first = next(t for t, _, d in line.writes if d[:1] == b"a" and t > t0)
        assert first - t0 < 0.2, "the rest of the 2 s horn held the clock back"
        assert line.horn_bytes() * BYTE_S < 0.8
        assert all(len(d) % len(HORN) == 0 for *_, d in line.writes if d[:1] == HORN[:1]), "only whole telegrams"
        time.sleep(0.3)
        n = line.horn_bytes()
        e.board.horn("short", "manual")                                     # the manual horn works right after it
        e.step()
        wait_for(lambda: line.horn_bytes() > n, what="a manual horn")
    finally:
        e.close()


def test_439_f5_only_the_automatic_horn_ends_not_one_by_hand():
    e, line = horn_on_the_wire()
    try:
        wait_for(lambda: not e._horn_busy, what="the end of the automatic horn")
        n = line.horn_bytes()
        assert n == len(LONG_HORN)
        e.board.horn("short", "manual")
        e.step()
        wait_for(lambda: line.horn_bytes() > n, what="a manual horn")
        e.board.start_clock()
        e.step()
        wait_for(lambda: not e._horn_busy, what="the end of the manual horn")
        assert line.horn_bytes() - n == len(encode_horn(0.9))
    finally:
        e.close()


def test_439_f5_a_horn_that_still_waits_for_the_line_never_sounds():
    line = TimedLine()
    e = Engine(line, Scoreboard(), auto_send=True)
    try:
        e._submit("xp", [encode_horn(0.5)])                                 # the line is busy
        e._warmup_horn()
        e.board.start_clock()
        e.step()
        wait_for(lambda: any(d[:1] == b"a" for *_, d in line.writes), what="the running clock")
        time.sleep(0.2)
        assert line.horn_bytes() == len(encode_horn(0.5)) and not e._horn_busy
    finally:
        e.close()


# ---- the second independent check ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("what", ["null", "[]", "0", '"x"', "huge", "late"])
def test_439_a_damaged_stored_warm_up_never_keeps_the_server_from_starting(rink, what):  # noqa: F811
    r = power_cut(rink)
    f = r.data / "data" / "warmup.json"
    if what in ("huge", "late"):
        d = json.loads(f.read_text("utf-8"))
        x = 10 ** 400 if what == "huge" else 1e306
        d["pregame"]["auto"].update(opens=x, horn=x, start=x)
        f.write_text(json.dumps(d), "utf-8")
    else:
        f.write_text(what, "utf-8")
    for synced in (False, True):
        r.synced = synced
        r.restart()
        assert r.pg["auto"] is None and not r.e.sequence_waits()


def test_439_a_colour_picked_while_the_warm_up_waits_stays(rink):  # noqa: F811
    r = power_cut(rink)
    r.client.post("/api/team/home", json={"color": "#FF0000", "jersey": "custom"}).raise_for_status()
    r.synced = True
    assert r.app.state.resume_sequence() is False
    assert r.client.get("/api/state").json()["home"]["color"].upper() == "#FF0000"


def test_439_f5_spiel_beginnen_during_the_horn_ends_it_too():
    e, line = horn_on_the_wire()
    try:
        time.sleep(0.3)
        e.board.begin_game()
        e.step()
        wait_for(lambda: not e._horn_busy, what="the end of the horn")
        assert line.horn_bytes() * BYTE_S < 0.8
    finally:
        e.close()
