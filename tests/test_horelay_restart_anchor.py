"""After a restart the Pi sends no clock anchor until the operator resumes the stored game ("Spiel fortsetzen") or
starts a new one (staging test 2026-12-08, finding P1). The fresh board after a restart shows gs 0; an anchor of it
made every scoresheet clock jump back to the start of the game until "Spiel fortsetzen" sent the real time. Journal
entries from before the restart still go out from lastSeq+1 at once. End to end: create_app on a data folder against
the strict local fake relay (tests/ho_relay_fakes.py), single and multi-field.

The hold is set only when a game is offered for "Spiel fortsetzen" (Engine.offered). "Neues Spiel", Eisdisco, Freier Lauf,
Training and the practice reset the board but the game stays offered: they keep the hold, "Spiel beginnen" ends it. A
discarded or expired save ends it too."""
import json
import time

import pytest
from ho_relay_fakes import FakeRelay, wait_for
from sound_fakes import make_service
from test_multi_field_wiring import FAST, LOCAL, Site, three_fields
from test_practice_save_229 import pointer_fails

from stadionuhr import server
from stadionuhr.engine import SAVED_MAX_AGE_S, Engine
from stadionuhr.horelay.clockfeed import read_clock
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.wallclock import WallClock

QUIET_S = 0.6       # many sampler rounds (20 ms) and well after the first ping: an anchor would have gone out by now


@pytest.fixture
def fake():
    relay = FakeRelay()
    yield relay
    relay.close()


@pytest.fixture
def site(tmp_path, fake):
    s = Site(tmp_path, fake)
    yield s
    s.stop()
    for f in ("A", "B", "C"):
        t = s.fields.relay(f)._thread
        assert t is None or not t.is_alive(), f"field {f} thread still runs after the shutdown"


class ClockSite(Site):
    """A Site whose system clock is synchronised or not (``sync``): the 4-hour rule of a stored game applies."""

    def __init__(self, tmp_path, fake):
        self.sync = True
        super().__init__(tmp_path, fake)

    def _start(self):
        self.engine = Engine(MockTransport(), Scoreboard(), wallclock=WallClock(synced=lambda: self.sync, ttl=0))
        self.app = create_app(self.engine, self.tmp_path / "captures", data_dir=self.tmp_path / "data",
                              sound=make_service(self.tmp_path / "snd"),
                              ho_relay_kw={"base": self.fake.base, "ws_base": self.fake.ws_base, **FAST})
        self.c = self.client(LOCAL)

    def restart_with_save(self, **changes):
        """Stop, edit game.json (the stored game), start again on the same folder."""
        self.stop()
        p = self.tmp_path / "data" / "game.json"
        p.write_text(json.dumps({**json.loads(p.read_text()), **changes}))
        self._start()


@pytest.fixture
def clock_site(tmp_path, fake):
    s = ClockSite(tmp_path, fake)
    yield s
    s.stop()


def anchors(fake, link) -> list[dict]:
    return [m["anchor"] for m in (json.loads(f) for f in fake.room(link).pi_frames) if m.get("t") == "anchor"]


def synced(site, *fields):
    """Online with a server-offset estimate: from here on an anchor that is allowed goes out at once."""
    for f in fields:
        wait_for(lambda: site.fields.relay(f).status()["clock_sync"] == "ok", what=f"field {f} clock sync")


def mid_period(site) -> int:
    """A game stopped in the middle of period 1: its gs in ms."""
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    length = site.engine.board.clock.period_length
    site.ok("/api/clock", {"seconds": length - 450.0 if site.engine.board.clock.count_down else 450.0})
    gs = read_clock(site.engine.board).gs_ms
    assert 449_000 <= gs <= 451_000, gs
    return gs


def test_single_field_restart_sends_no_anchor_until_the_game_is_resumed(site, fake):
    link = site.pair("A")
    site.online("A")
    gs = mid_period(site)
    wait_for(lambda: anchors(fake, link) and anchors(fake, link)[-1]["gsMs"] == gs, what="mid-period anchor")
    site.restart()                                          # game.json holds the game, the board comes up fresh
    assert site.c.get("/api/game/saved").json() is not None
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == [], "an anchor of the fresh board went out before the resume"
    assert fake.room(link).anchor["gsMs"] == gs             # the scoresheet still has the real time
    site.ok("/api/game/restore")                            # "Spiel fortsetzen"
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="anchor after the resume")
    assert a["gsMs"] == gs and a["running"] is False


def test_multi_field_restart_sends_journal_entries_but_no_anchor_until_resumed(site, fake):
    ids = three_fields(site)
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")
    site.ok("/api/clock/stop")
    for link in ids.values():
        wait_for(lambda: len(fake.stored(link)) == 1, what="period start on every field")
    fake.refuse_ws = True                                   # every field offline, the period ends in the gap
    for link in ids.values():
        fake.drop_pi(link)
    for f in ids:
        wait_for(lambda: site.fields.relay(f).status()["state"] != "online", what=f"field {f} offline")
    site.ok("/api/period/end")
    gs = read_clock(site.engine.board).gs_ms
    assert gs == int(site.engine.board.clock.period_length * 1000)
    site.restart()
    before = {f: len(anchors(fake, link)) for f, link in ids.items()}
    fake.refuse_ws = False
    site.online("A", "B", "C")
    synced(site, "A", "B", "C")
    for link in ids.values():                               # the journal from lastSeq+1, before any resume
        wait_for(lambda: len(fake.stored(link)) == 2, what="period end from the journal after the restart")
        assert [e["type"] for e in fake.stored(link)] == ["period.start", "period.end"]
        assert fake.stored(link)[1]["seq"] == 2
    time.sleep(QUIET_S)
    for f, link in ids.items():
        assert anchors(fake, link)[before[f]:] == [], f"field {f}: an anchor went out before the resume"
    site.ok("/api/game/restore")
    for f, link in ids.items():
        a = wait_for(lambda: anchors(fake, link)[before[f]:] and anchors(fake, link)[before[f]],
                     what=f"field {f} anchor after the resume")
        assert a["gsMs"] == gs and a["running"] is False, f


def test_new_game_after_a_restart_anchors_again(site, fake):
    link = site.pair("A")
    site.online("A")
    mid_period(site)
    site.restart()
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == []
    site.ok("/api/reset")                                   # "Neues Spiel": the old game is still offered (#442)
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == []
    site.ok("/api/pregame/begin")                           # the fresh game is the truth now
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="anchor of the new game")
    assert a["gsMs"] == 0 and a["running"] is False


def test_discarding_the_stored_game_ends_the_hold(site, fake):
    link = site.pair("A")
    site.online("A")
    mid_period(site)
    site.restart()
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == []
    assert site.c.delete("/api/game/saved").status_code == 200      # "Verwerfen": the panel offers nothing any more
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="anchor after the discard")
    assert a["gsMs"] == 0 and a["running"] is False
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")                             # the operator plays the game on the board
    wait_for(lambda: anchors(fake, link)[-1]["running"] is True, what="anchor of the started clock")


def test_pregame_begin_of_a_new_game_ends_the_hold(site, fake):
    link = site.pair("A")
    site.online("A")
    mid_period(site)
    site.restart()
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == []
    site.ok("/api/pregame/begin")                           # "Spiel beginnen" on the fresh board: a new game
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="anchor of the new game")
    assert a["gsMs"] == 0 and a["running"] is False


def enter_mode(site, kind: str) -> None:
    """Eisdisco, Freier Lauf or Training from the start page, then a switch of the kind: each resets the board."""
    site.ok("/api/disco", {"active": True, "kind": kind})
    site.ok("/api/disco", {"active": True, "kind": "free" if kind == "disco" else "disco"})


@pytest.mark.parametrize("kind", ["disco", "free", "training"])
def test_eisdisco_freier_lauf_and_training_keep_the_hold(site, fake, kind):
    link = site.pair("A")
    site.online("A")
    gs = mid_period(site)
    site.restart()
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    enter_mode(site, kind)
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == [], f"{kind}: an anchor went out before the resume"
    site.ok("/api/disco", {"active": False, "kind": kind})   # back to the start page
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == [], f"{kind} left: an anchor went out before the resume"
    s = site.c.get("/api/game/saved").json()
    assert s is not None and s["on_board"] is False, "the stored game is still offered"
    site.ok("/api/game/restore")
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="anchor after the resume")
    assert a["gsMs"] == gs and a["running"] is False


def test_the_practice_keeps_the_hold(site, fake):
    link = site.pair("A")
    site.online("A")
    gs = mid_period(site)
    site.restart()
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    site.ok("/api/practice/start")                          # Uebungsmodus: a fresh pregame on a practice journal
    site.ok("/api/pregame/begin")                           # its "Spiel beginnen" is no new game
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == [], "practice: an anchor went out before the resume"
    s = site.c.get("/api/game/saved").json()
    assert s is not None and s["on_board"] is False and s["clock"] != "00:00", "the stored game is still offered"
    site.ok("/api/ho/test/end")                             # "Testspiel beenden": back to a fresh pregame
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == [], "practice ended: an anchor went out before the resume"
    site.ok("/api/game/restore")
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="anchor after the resume")
    assert a["gsMs"] == gs and a["running"] is False


def test_a_real_game_under_the_label_of_a_practice_that_could_not_end_ends_the_hold(site, fake, monkeypatch):
    """The card takes no journal pointer at the start after a practice, so the practice's label stays (#397). The game begun
    then is a real one, it is saved: its clock goes to hockey-online too."""
    link = site.pair("A")
    site.online("A")
    mid_period(site)
    site.restart()
    site.ok("/api/practice/start")                          # the stored game waits
    with monkeypatch.context() as m:
        pointer_fails(m)
        site.restart()
    assert site.c.get("/api/state").json()["journal"]["test"] == "practice"
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == [], "the stored game is still offered"
    site.ok("/api/pregame/begin")
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="anchor of the real game")
    assert a["gsMs"] == 0 and a["running"] is False
    site.ok("/api/clock/start")
    wait_for(lambda: anchors(fake, link)[-1]["running"] is True, what="anchor of its running clock")


def test_a_practice_clock_start_keeps_the_hold(site, fake):
    link = site.pair("A")
    site.online("A")
    mid_period(site)
    site.restart()
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    site.ok("/api/practice/start")
    site.ok("/api/pregame/begin")
    site.ok("/api/clock/start")                             # a practice clock, not a game clock
    time.sleep(QUIET_S)
    site.ok("/api/clock/stop")                              # a stopped clock would anchor at once
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == [], "practice clock: an anchor went out before the resume"


def test_a_stale_save_sets_no_hold_at_boot(clock_site, fake):
    site = clock_site
    link = site.pair("A")
    site.online("A")
    mid_period(site)
    last = fake.room(link).connects

    def after_restart():          # by connection: the new anchor may be out before restart_with_save() returns (#520)
        msgs = [json.loads(f) for conn, f in list(fake.room(link).wire) if conn > last]
        return [m["anchor"] for m in msgs if m["t"] == "anchor"]
    site.restart_with_save(saved_at=int(time.time() - SAVED_MAX_AGE_S - 60), saved_synced=True)
    site.online("A")
    a = wait_for(after_restart, what="anchor after the restart")[0]
    assert a["gsMs"] == 0 and a["running"] is False         # as on main: the panel offers no stored game
    assert site.c.get("/api/game/saved").json() is None


def test_a_save_that_expires_while_held_ends_the_hold(clock_site, fake, monkeypatch):
    """The morning boot: yesterday's game in game.json, the clock not synchronised yet at the start (the Pi has no
    battery clock). Once it is synchronised, the save is older than 4 h: it expires and the hold ends by itself."""
    monkeypatch.setattr(server, "ANCHOR_HOLD_RECHECK_S", 0.05)
    site = clock_site
    link = site.pair("A")
    site.online("A")
    mid_period(site)
    site.ok("/api/period/end")
    site.sync = False
    site.restart_with_save(saved_at=int(time.time() - 20 * 3600), saved_synced=True)
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == [], "held while the stored game is offered (the clock is not synchronised)"
    site.sync = True                                        # NTP: the save is 20 h old now
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="anchor after the expiry")
    assert a["gsMs"] == 0 and a["running"] is False
    assert site.c.get("/api/game/saved").json() is None


def test_restart_without_a_stored_game_anchors_at_once(site, fake):
    link = site.pair("A")
    site.online("A")
    wait_for(lambda: anchors(fake, link), what="first anchor")
    before = len(anchors(fake, link))                       # taken before the restart: the new anchor may go out at once
    site.restart()
    assert site.c.get("/api/game/saved").json() is None
    site.online("A")
    a = wait_for(lambda: anchors(fake, link)[before:] and anchors(fake, link)[before], what="anchor after the restart")
    assert a["gsMs"] == 0 and a["running"] is False


def test_a_game_clock_start_ends_the_hold(site, fake):
    link = site.pair("A")
    site.online("A")
    mid_period(site)
    site.restart()
    before = len(anchors(fake, link))
    site.online("A")
    synced(site, "A")
    time.sleep(QUIET_S)
    assert anchors(fake, link)[before:] == []
    site.ok("/api/clock/start")                             # the faceoff straight from the fresh board
    time.sleep(QUIET_S)
    site.ok("/api/clock/stop")
    def stopped():
        got = anchors(fake, link)[before:]
        return got and not got[-1]["running"] and got[-1]
    a = wait_for(stopped, what="anchor of the stopped game clock")
    assert 0 < a["gsMs"] < 5000
