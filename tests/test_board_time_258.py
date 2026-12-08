"""#258 "Uhrzeit auf der Tafel" after "Tafel leeren" (POST /api/board/time): only while no game is in progress (idle, the
postgame time of day after a final); 409 {"code": "game_on"} during a game; 409 in the test mode, with
"Tafel nicht ansteuern"; operator only (a viewer is refused). The score, period and penalties stay dark."""
import pytest
from fastapi.testclient import TestClient

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

from test_idle_clock import Fake, wait_for

TIME_1945 = protocol.encode_time_of_day(19, 45)       # Fake(18, 45) is UTC, Berlin is UTC+1 in winter


PEN_BLANK = [protocol.encode_penalties(n, "", "") for n in ("home", "guest")]


class Rig:
    def __init__(self, tmp_path, client=None, wall=None):
        self.t, self.xd = MockTransport(), MockTransport()
        self.t.tx_enabled = self.xd.tx_enabled = True
        self.fake = wall or Fake()
        self.e = Engine(self.t, Scoreboard(), auto_send=True, extra_lines={"xd": self.xd}, wallclock=self.fake.clock())
        app = create_app(self.e, "captures", trusted_hosts={"testclient"}, data_dir=tmp_path)
        self.c = TestClient(app) if client is None else TestClient(app, client=client)

    def clear(self):
        """Step once, blank the board (the route of "Tafel leeren" calls the same engine method) and wait for it."""
        self.e.step()
        self.e.clear_board()
        assert wait_for(lambda: self.t.sent[-2:] == protocol.CLEAR)
        assert self.e.state()["idle_clock"]["dark"] is True
        self.t.sent.clear()
        self.xd.sent.clear()

    def post(self):
        return self.c.post("/api/board/time")


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    r.e.close()


def refused(r, code="game_on"):
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == code


def last(frames, kind):
    return [f for f in frames if f[:1] == kind][-1:]


# ---- allowed: no game in progress ----------------------------------------------------------------------------
def test_idle_tap_shows_the_time_with_score_period_and_penalties_dark(rig):
    rig.clear()
    r = rig.post()
    assert r.status_code == 200 and r.json() == {"shown": True}
    rig.e.step()
    assert wait_for(lambda: TIME_1945 in rig.t.sent and last(rig.t.sent, b"b") and len(rig.xd.sent) >= 2)
    assert last(rig.t.sent, b"b") == [protocol.encode_score_blank()]       # idle rule (#233): the score stays dark
    assert protocol.encode_score(0, 0, 1) not in rig.t.sent
    assert rig.xd.sent[-2:] == PEN_BLANK or all(f in PEN_BLANK for f in rig.xd.sent)      # XD lamps g/h blank
    assert rig.e.state()["idle_clock"]["dark"] is False


def test_idle_without_a_clear_is_a_harmless_refresh(rig):
    rig.e.step()
    assert rig.post().status_code == 200


def test_after_a_final_the_tap_relights_the_final_score_and_the_time(rig):
    b = rig.e.board
    b.begin_game()
    b.start_clock()
    b.goal("home")
    b.clock.set_elapsed(300)
    b.end_game()
    b.show_postgame_clock()
    rig.clear()
    assert rig.post().status_code == 200
    rig.e.step()
    assert wait_for(lambda: TIME_1945 in rig.t.sent and protocol.encode_score(1, 0, 1) in rig.t.sent)
    assert wait_for(lambda: len(rig.xd.sent) >= 2)
    assert all(f in PEN_BLANK for f in rig.xd.sent)                         # the penalty rows are blank after the game


def test_tap_then_start_the_clock_shows_the_game_not_the_time(rig):
    rig.clear()
    assert rig.post().status_code == 200
    rig.e.board.begin_game()
    rig.e.board.start_clock()                                               # the first start ends the idle state
    rig.t.sent.clear()
    rig.e.step()
    assert wait_for(lambda: last(rig.t.sent, b"a"))
    assert TIME_1945 not in rig.t.sent
    assert protocol.encode_score(0, 0, 1) in rig.t.sent
    refused(rig.post())


# ---- refused: a game is in progress -----------------------------------------------------------------------------
def test_refused_while_the_clock_runs(rig):
    rig.e.board.begin_game()
    rig.e.board.start_clock()
    r = rig.post()
    refused(r)
    assert "Spiel" in r.json()["detail"]["message"]


def test_refused_when_stopped_in_the_middle_of_a_game(rig):
    b = rig.e.board
    b.begin_game()
    b.start_clock()
    b.clock.set_elapsed(120)
    b.stop_clock()
    refused(rig.post())


def test_refused_in_an_intermission(rig):
    b = rig.e.board
    b.begin_game()
    b.start_clock()
    b.clock.set_elapsed(300)
    b.start_intermission(60)
    assert b.intermission.active
    refused(rig.post())


def test_refused_in_a_timeout(rig):
    b = rig.e.board
    b.begin_game()
    b.start_clock()
    b.stop_clock()
    b.call_timeout("home")
    assert b.timeout.active
    refused(rig.post())


def test_refused_in_a_shootout(rig):
    b = rig.e.board
    b.begin_game()
    b.start_clock()
    b.phase = "shootout"
    refused(rig.post())


def test_refused_after_the_final_while_its_result_still_shows(rig):
    rig.e.board.begin_game()
    rig.e.board.end_game()                           # the final time is visible for postgame_delay_s
    refused(rig.post())


def test_refused_after_begin_game_even_without_a_started_clock(rig):
    rig.e.board.begin_game()                         # "Spiel beginnen": the board shows the game's starting time
    refused(rig.post())


# ---- refused: no time of day available (distinct codes) ------------------------------------------------------------
def test_refused_with_the_idle_clock_off(rig):
    rig.e.idle_clock = False
    refused(rig.post(), "idle_clock_off")


def test_refused_when_the_system_clock_is_not_synchronised(tmp_path):
    r = Rig(tmp_path, wall=Fake(synced=False))
    try:
        refused(r.post(), "clock_not_synced")
    finally:
        r.e.close()


# ---- refused: the board does not take it ----------------------------------------------------------------------
def test_refused_while_the_board_is_muted(rig):
    rig.e.board_mute = True
    r = rig.post()
    assert r.status_code == 409 and "Tafel nicht ansteuern" in r.json()["detail"]


def test_refused_in_the_test_mode(rig):
    rig.e.test_mode_on = True                        # what the test mode sets while it is on (testmode.py)
    refused(rig.post(), "test_mode")


# ---- roles ------------------------------------------------------------------------------------------------------
def test_a_viewer_is_refused_and_nothing_is_sent(tmp_path):
    r = Rig(tmp_path, client=("192.168.1.99", 4000))
    try:
        assert r.post().status_code in (401, 403)
        assert r.t.sent == [] and r.xd.sent == []
    finally:
        r.e.close()
