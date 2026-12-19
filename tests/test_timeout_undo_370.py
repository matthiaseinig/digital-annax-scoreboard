"""Issue #370: a mistaken timeout is taken back by holding the team's Auszeit key for 2.5 s (the panel; no question asked).

POST /api/timeout/undo {team} (operator, gated like /api/timeout): the team's last timeout is taken back. A running one ends
(the clock stop it caused stays, #355), the team's count stands as before, the journal writes ``timeout.undo`` with the
``timeout`` entry as its target, and the Verlauf no longer shows that timeout. The sound sees a cancel: after the end the
stoppage music starts after the usual delay (#339), MUSIK STOPP wins. hockey-online's relay protocol (tk.v2) has no
retract for a timeout, so nothing goes out (docs/API.md). Works right after "Spiel beginnen", before the first faceoff,
and the game goes back to untouched (no restart needed).

The board runs at the test's own time (tests/clock_fakes.py, #363)."""
import pytest
from clock_fakes import board_time
from fastapi.testclient import TestClient
from sound_fakes import board, make_service, tile

from stadionuhr.engine import Engine
from stadionuhr.journal import Journal, attach, relay_entry
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

DELAY_MS = 3000          # the default stoppage delay (service.STOPPAGE_DELAY_DEFAULT_S)


def app(tmp_path, per_team=2):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    c = TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}))
    c.__enter__()
    c.post("/api/pregame/begin").raise_for_status()
    engine.board.timeouts_per_team = per_team
    return engine, c


def timeout_rows(c):
    return [(r["side"], r["id"]) for r in c.get("/api/history").json()["rows"] if r["kind"] == "timeout"]


def journal(c):
    return c.get("/api/journal").json()["entries"]


# ---- AC1: the running timeout ends, the count stands as before, no question --------------------------------------------
def test_ac1_undo_ends_the_running_timeout_and_gives_the_timeout_back(tmp_path, monkeypatch):
    board_time(monkeypatch, 5.0)
    engine, c = app(tmp_path)
    try:
        b = engine.board
        b.clock.set_elapsed(300)
        c.post("/api/clock/start").raise_for_status()
        c.post("/api/timeout", json={"team": "home"}).raise_for_status()
        assert b.timeout.active and b.home.timeouts_used == 1 and not b.clock.running
        stopped_at = b.clock.elapsed()                   # the clock ran for a moment
        r = c.post("/api/timeout/undo", json={"team": "home"})
        assert r.status_code == 200
        s = r.json()
        assert s["timeout"]["active"] is False and s["timeout"]["team"] is None
        assert s["home"]["timeouts_used"] == 0 and s["guest"]["timeouts_used"] == 0
        assert not b.clock.running                       # the clock stop of the timeout stays (#355)
        assert b.clock.elapsed() == stopped_at
        c.post("/api/timeout", json={"team": "home"}).raise_for_status()      # the timeout can be taken again
        assert b.timeout.active and b.home.timeouts_used == 1
    finally:
        c.__exit__(None, None, None)


def test_ac1_undo_of_a_timeout_that_is_over_gives_only_the_count_back(tmp_path):
    engine, c = app(tmp_path)
    try:
        b = engine.board
        c.post("/api/timeout", json={"team": "guest"}).raise_for_status()
        c.post("/api/timeout/cancel").raise_for_status()
        c.post("/api/timeout", json={"team": "home"}).raise_for_status()       # the other team's timeout runs
        s = c.post("/api/timeout/undo", json={"team": "guest"}).json()
        assert s["guest"]["timeouts_used"] == 0 and s["home"]["timeouts_used"] == 1
        assert s["timeout"]["active"] is True and s["timeout"]["team"] == "home"   # not the guest's: it runs on
        assert b.timeout.active
    finally:
        c.__exit__(None, None, None)


def test_ac1_nothing_to_take_back_bad_team_and_the_multi_field_gate(tmp_path):
    engine, c = app(tmp_path)
    try:
        r = c.post("/api/timeout/undo", json={"team": "home"})
        assert r.status_code == 409
        assert c.post("/api/timeout/undo", json={"team": "nobody"}).status_code == 400
        assert c.post("/api/timeout/undo", json={}).status_code == 422
        assert [e["type"] for e in journal(c)] == ["pregame.begin"]         # a refusal writes nothing
        c.post("/api/timeout", json={"team": "home"}).raise_for_status()
        engine.board.game_events_locked = lambda: True                       # several fields: the Spielbericht has it (#217)
        r = c.post("/api/timeout/undo", json={"team": "home"})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "multi_field"
        assert engine.board.home.timeouts_used == 1
    finally:
        c.__exit__(None, None, None)


# ---- AC3: journal and Verlauf ---------------------------------------------------------------------------------------
def test_ac3_the_journal_names_the_timeout_and_the_verlauf_drops_only_that_one(tmp_path):
    engine, c = app(tmp_path)
    try:
        c.post("/api/timeout", json={"team": "home"}).raise_for_status()
        c.post("/api/timeout/cancel").raise_for_status()
        c.post("/api/timeout", json={"team": "guest"}).raise_for_status()
        c.post("/api/timeout/cancel").raise_for_status()
        c.post("/api/timeout", json={"team": "home"}).raise_for_status()
        rows = timeout_rows(c)
        assert [s for s, _ in rows] == ["home", "guest", "home"]
        first_home, guest, second_home = (i for _, i in rows)
        c.post("/api/timeout/undo", json={"team": "home"}).raise_for_status()
        e = journal(c)[-1]
        assert e["type"] == "timeout.undo" and e["body"] == {"team": "home"} and e["target"] == second_home
        assert timeout_rows(c) == [("home", first_home), ("guest", guest)]
        c.post("/api/timeout/undo", json={"team": "home"}).raise_for_status()   # the one before it, next
        assert journal(c)[-1]["target"] == first_home
        assert timeout_rows(c) == [("guest", guest)]
        assert engine.board.home.timeouts_used == 0 and engine.board.guest.timeouts_used == 1
    finally:
        c.__exit__(None, None, None)


def test_ac3_a_timeout_row_deleted_in_the_verlauf_is_still_the_one_taken_back(tmp_path):
    _engine, c = app(tmp_path)
    try:
        c.post("/api/timeout", json={"team": "home"}).raise_for_status()
        c.post("/api/timeout/cancel").raise_for_status()
        c.post("/api/timeout", json={"team": "home"}).raise_for_status()
        first, second = (i for _, i in timeout_rows(c))
        c.post(f"/api/history/{second}/delete").raise_for_status()
        c.post("/api/timeout/undo", json={"team": "home"}).raise_for_status()
        assert journal(c)[-1]["target"] == second                 # pairs with the last timeout taken, not a row on screen
        assert timeout_rows(c) == [("home", first)]
    finally:
        c.__exit__(None, None, None)


def sound_rig(tmp_path, monkeypatch):
    bt = board_time(monkeypatch, 5.0)
    svc = make_service(tmp_path)
    ids = svc.ids
    events = {"stoppage": {"playlist_id": "pb", "auto": True},
              "timeout_home": {"playlist_id": "pj", "auto": True}}
    svc.put_board(board([tile("bg", ids["c"], kind="song", loop=True), tile("jingle", ids["d"], kind="song")],
                        [("pb", ["bg"], "cycle"), ("pj", ["jingle"], "cycle")], events))
    b = Scoreboard(preset="DEB_SENIOR")
    b.timeouts_per_team = 2
    b.clock.set_elapsed(300)                 # the game is under way
    return svc, b, bt


def music(svc):
    return [(v.origin, v.track.tile_id) for v in svc.mixer.voices if v.layer == "music" and v.fade is None and not v.held]


def advance(svc, ms, step=50):
    for _ in range(ms // step):
        svc.fake_player.advance(step)
        svc.tick()


@pytest.mark.parametrize("ended_by", ["cancel", "undo"])
def test_ac3_sound_and_clock_after_an_undo_are_those_of_a_cancel(tmp_path, monkeypatch, ended_by):
    svc, b, _bt = sound_rig(tmp_path, monkeypatch)
    svc.on_state(b.snapshot())
    b.start_clock()
    svc.on_state(b.snapshot())
    b.call_timeout("home")
    svc.on_state(b.snapshot())
    advance(svc, 1000)
    assert music(svc) == [("event:timeout_home", "jingle")] and svc.snapshot()["timeout_hold"] is True
    if ended_by == "undo":
        b.undo_timeout("home")
    else:                                    # POST /api/timeout/cancel
        b.timeout.cancel()
        b.timeout_team = None
        b.touch()
    svc.on_state(b.snapshot())
    assert not b.timeout.active and not b.clock.running           # the clock stays stopped (#355)
    assert svc.snapshot()["timeout_hold"] is False
    assert svc._external_target() == (1.0, False)                  # #345: external music is back with the normal interruption
    advance(svc, DELAY_MS - 500)
    assert music(svc) == []                                        # the stoppage delay, as after any whistle
    advance(svc, 600)
    assert music(svc) == [("event:stoppage", "bg")]                # #339: the stoppage music comes back


def test_ac3_musik_stopp_wins_after_an_undo(tmp_path, monkeypatch):
    svc, b, _bt = sound_rig(tmp_path, monkeypatch)
    svc.on_state(b.snapshot())
    b.call_timeout("home")
    svc.on_state(b.snapshot())
    svc.lock_music()                                               # MUSIK STOPP in the timeout
    b.undo_timeout("home")
    svc.on_state(b.snapshot())
    advance(svc, DELAY_MS + 500)
    assert music(svc) == [] and svc.snapshot()["locked"] is True


# ---- AC4: the relay ------------------------------------------------------------------------------------------------
def test_ac4_an_undo_sends_nothing_to_hockey_online(tmp_path):
    b = Scoreboard()
    j = Journal(tmp_path, wall=lambda: 1_795_543_261.5, wall_ok=lambda: True)
    attach(b, j)
    b.begin_game()
    b.timeouts_per_team = 1
    b.call_timeout("guest")
    b.undo_timeout("guest")
    tmo, undo = (e for e in j.since() if e["type"] in ("timeout", "timeout.undo"))
    assert relay_entry(tmo)["type"] == "timeout"                    # the timeout itself went (or goes) out as before
    assert undo["type"] == "timeout.undo" and undo["target"] == tmo["id"]
    assert relay_entry(undo) is None                                # tk.v2 has no retract for a timeout


def test_ac4_a_v2_link_keeps_the_timeout_and_gets_no_frame_for_the_undo(tmp_path):
    from ho_relay_fakes import FakeRelay, wait_for

    from stadionuhr.config import Config
    from stadionuhr.horelay import HoRelay

    fake = FakeRelay()
    fake.v2 = True
    b = Scoreboard()
    j = Journal(tmp_path / "data", wall=lambda: 1_795_543_261.5, wall_ok=lambda: False)
    attach(b, j)
    b.begin_game()
    b.timeouts_per_team = 1
    r = HoRelay(Config(tmp_path / "data"), tmp_path / "data", board=b, base=fake.base, ws_base=fake.ws_base,
                sample_s=0.02, backoff=(0.05, 0.1, 0.2), ping_first_s=0.05, ping_every_s=30.0, ack_timeout_s=2.0)
    try:
        r.attach_journal(j)
        r.start()
        link_id, code = fake.create_link()
        r.pair(code)
        wait_for(lambda: r.status()["state"] == "online", what="online")
        b.call_timeout("home")
        b.undo_timeout("home")
        b.start_clock()                                           # a later entry still goes out after the undo
        wait_for(lambda: [e["type"] for e in fake.stored()] == ["timeout", "period.start"], what="stored")
        assert not [m for m in fake.room(link_id).pi_sent if m["t"] == "nack"]
        assert [e["seq"] for e in fake.stored()] == [1, 2]       # no gap where the undo is
    finally:
        r.close(3.0)
        fake.close()


# ---- AC5: before the first faceoff, no restart -----------------------------------------------------------------------
def test_ac5_a_timeout_before_the_first_faceoff_is_taken_back_and_the_game_is_untouched_again(tmp_path):
    engine, c = app(tmp_path, per_team=1)
    try:
        assert c.get("/api/state").json()["pristine"] is True
        c.post("/api/timeout", json={"team": "guest"}).raise_for_status()
        assert c.get("/api/state").json()["pristine"] is False
        s = c.post("/api/timeout/undo", json={"team": "guest"}).json()
        assert s["pristine"] is True and s["guest"]["timeouts_used"] == 0 and not s["timeout"]["active"]
        c.post("/api/pregame/back").raise_for_status()               # "Zurück ins Pregame" works again: no new game needed
        assert engine.board.pregame_active
        assert timeout_rows(c) == []
    finally:
        c.__exit__(None, None, None)


def test_ac5_works_in_a_practice_test_game(tmp_path):
    engine = Engine(MockTransport(), Scoreboard(), auto_send=False)
    with TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})) as c:
        c.post("/api/practice/start").raise_for_status()          # "ohne HockeyOnline ueben": a test journal
        assert c.get("/api/state").json()["journal"]["test"] == "practice"
        c.post("/api/pregame/begin").raise_for_status()
        engine.board.timeouts_per_team = 1
        c.post("/api/timeout", json={"team": "home"}).raise_for_status()
        s = c.post("/api/timeout/undo", json={"team": "home"}).json()
        assert s["home"]["timeouts_used"] == 0 and not s["timeout"]["active"] and s["pristine"] is True
        assert timeout_rows(c) == []
        assert journal(c)[-1]["type"] == "timeout.undo"
