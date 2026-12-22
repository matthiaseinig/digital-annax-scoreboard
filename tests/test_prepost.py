"""Pregame and postgame (docs/SPEC.md 4.10), with the real Scoreboard and Engine on strict fake lines.

Pregame: a fresh game until the first game clock start or "Spiel beginnen". The board shows the time of day (score
blank, the idle clock) or a warm-up countdown on the main clock that sounds the automatic horn "e" once at 0:00 and then
shows the game's starting time. The countdown never touches game time, periods, penalties or timeouts.
Postgame: phase "final". The final time stays for the postgame delay, then the clock digits show the time of day, the
final score stays and the penalty rows go blank. A new game, a preset, a reset or Eisdisco leaves it.
"""
import time
import time as _time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from stadionuhr import engine as engine_mod
from stadionuhr import protocol
from stadionuhr import state as state_mod
from stadionuhr.engine import Engine
from stadionuhr.lights.rules import auto_block, default_settings
from stadionuhr.server import create_app
from stadionuhr.sound.events import EventDetector
from stadionuhr.state import Scoreboard
from stadionuhr.transport import Transport
from stadionuhr.wallclock import WallClock

KNOWN = {"time", "score", "penalties", "auto_horn", "horn"}
TOD = protocol.encode_time_of_day(19, 45)          # 18:45 UTC in November = 19:45 in Berlin
AUTO_HORN = protocol.AUTO_HORN


class StrictLine(Transport):
    """A line as strict as the real one: nothing while TX is off, and only complete telegrams the protocol knows
    (ETX at the end, a known kind). A violation is kept (the sender thread would swallow the raise) and raised."""

    def __init__(self) -> None:
        super().__init__()
        self.tx_enabled = True
        self.sent: list[bytes] = []
        self.bad: list[bytes] = []

    def send(self, data: bytes) -> None:
        ok = self.tx_enabled and data.endswith(b"\x03") and protocol.decode(data).kind in KNOWN
        if not ok:
            self.bad.append(data)
            raise ValueError(f"refused frame {data!r}")
        self.sent.append(data)


class FakeMono:
    """Monotonic time of state and engine, moved by hand (wall time and sleeps stay real for the TX threads)."""

    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def monotonic(self) -> float:
        return self.t

    time = staticmethod(_time.time)
    sleep = staticmethod(_time.sleep)


class Wall:
    def __init__(self, synced: bool = True) -> None:
        self.t = datetime(2026, 11, 22, 18, 45, 0, tzinfo=timezone.utc)
        self.synced = synced

    def clock(self) -> WallClock:
        return WallClock(now=lambda: self.t, synced=lambda: self.synced, ttl=0)


@pytest.fixture
def mono(monkeypatch):
    m = FakeMono()
    monkeypatch.setattr(state_mod, "time", m)
    monkeypatch.setattr(engine_mod, "time", m)
    return m


def make(board=None, synced=True, xd=True, **kw):
    xp, xdl = StrictLine(), StrictLine()
    wall = Wall(synced)
    e = Engine(xp, board or Scoreboard(), auto_send=True, wallclock=wall.clock(),
               extra_lines={"xd": xdl} if xd else None, **kw)
    return e, xp, xdl, wall


def settle(*lines, quiet=0.15, timeout=20.0):
    """Wait until the TX threads went quiet (every queued frame is on the line)."""
    deadline = time.monotonic() + timeout
    last, since = None, time.monotonic()
    while True:
        assert time.monotonic() < deadline, "the lines did not go quiet"
        n = tuple(len(x.sent) for x in lines)
        if n != last:
            last, since = n, time.monotonic()
        elif time.monotonic() - since >= quiet:
            break
        time.sleep(0.01)
    for x in lines:
        assert not x.bad, x.bad


def times(line):
    return [f for f in line.sent if f[:1] == b"a"]


def scores(line):
    return [f for f in line.sent if f[:1] == b"b"]


def secs(frame):
    return protocol.decode(frame).fields["seconds"]


def status(frame):
    return protocol.decode(frame).fields["status"]


def run(e, mono, seconds, dt=0.25):
    """Step the engine across ``seconds`` of monotonic time."""
    end = mono.t + seconds
    while mono.t < end - 1e-9:
        mono.t = min(end, mono.t + dt)
        e.step()


# ---- pregame: the flag ------------------------------------------------------------------------------------
def test_fresh_game_preset_and_reset_are_pregame_in_clock_mode():
    b = Scoreboard()
    assert b.pregame_active and b.pregame_mode == "clock"
    b.set_pregame(mode="countdown")
    b.begin_game()
    assert not b.pregame_active
    b.reset()
    assert b.pregame_active and b.pregame_mode == "clock"      # a new game starts with the time of day again
    b.begin_game()
    b.apply_preset("DEB_U20")
    assert b.pregame_active
    snap = b.snapshot()["pregame"]
    assert snap["active"] and snap["mode"] == "clock" and snap["minutes"] == 20
    assert snap["countdown"] == {"state": "ready", "kind": "warmup", "remaining": 1200.0, "length": 1200.0, "display": "20:00"}


def test_first_game_clock_start_ends_pregame():
    b = Scoreboard()
    b.start_clock()
    assert not b.pregame_active
    b.stop_clock()
    assert not b.pregame_active                                # stopping again does not bring it back


def test_leaving_period_one_or_phase_game_ends_pregame():
    for act in (lambda b: b.end_game(), lambda b: b.set_period(2), lambda b: b.start_intermission(60),
                lambda b: b.end_period()):
        b = Scoreboard()
        act(b)
        assert not b.pregame_active


def test_pregame_controls_are_refused_once_the_game_began():
    b = Scoreboard()
    b.begin_game()
    for fn in (b.pregame_start, b.pregame_pause, b.pregame_reset, lambda: b.set_pregame(mode="countdown")):
        with pytest.raises(ValueError, match="pregame"):
            fn()
    b.begin_game()                                             # a repeat changes nothing, no error


def test_minutes_are_1_to_60_and_not_changed_while_running(mono):
    b = Scoreboard()
    for bad in (0, 61):
        with pytest.raises(ValueError):
            b.set_pregame(minutes=bad)
    b.set_pregame(minutes=5)
    assert b.pregame_cd.length == 300
    b.pregame_start()
    with pytest.raises(ValueError, match="Pause"):
        b.set_pregame(minutes=10)


# ---- pregame: the board -----------------------------------------------------------------------------------
def test_pregame_clock_mode_shows_the_time_of_day_and_a_dark_score(mono):
    """Owner decision 2026-12-08 (replaces the 0:0 of d4e7f2e): the pregame time of day shows only the time; the score
    digits and the period are dark until the game begins."""
    e, xp, xd, _ = make()
    e.step()
    settle(xp, xd)
    assert times(xp) == [TOD, TOD]
    assert scores(xp) == [protocol.encode_score_blank()]
    assert e.state()["pregame"]["active"] and e.state()["idle_clock"]["active"]


def test_begin_game_shows_the_time_of_day_and_the_score(mono):
    """Owner decision 2026-12-19: after "Spiel beginnen" the clock digits keep the time of day until the first start of the
    game clock (the score and the period are lit); the operator may switch to the game's starting time."""
    for count_down, start in ((False, 0), (True, 1200)):
        b = Scoreboard(count_down=count_down)
        e, xp, xd, _ = make(b)
        e.step()
        b.begin_game()
        e.step()
        settle(xp, xd)
        assert times(xp)[-1] == TOD
        assert scores(xp)[-1] == protocol.encode_score(0, 0, 1)
        st = e.state()
        assert not st["idle_clock"]["active"] and st["prestart"]["active"] and st["prestart"]["shown"] == "19:45"
        b.set_prestart_time(False)                 # "Spielzeit zeigen"
        e.step()
        settle(xp, xd)
        assert times(xp)[-1] == protocol.encode_time_stopped(start, 0)
        assert e.state()["prestart"]["shown"] is None
        e.close()


@pytest.mark.parametrize(("count_down", "start"), [(False, 0), (True, 1200)])
def test_countdown_runs_down_on_the_board_horn_once_then_the_starting_time(mono, count_down, start):
    b = Scoreboard(count_down=count_down)
    e, xp, xd, _ = make(b)
    b.set_pregame(mode="countdown", minutes=1)
    e.step()
    settle(xp, xd)
    assert times(xp)[-1] == protocol.encode_time_stopped(60, 0)    # ready: 1:00 standing, red lamp
    assert scores(xp)[-1] == protocol.encode_score(0, 0, 1)        # the score is live during the warm-up
    b.pregame_start()
    run(e, mono, 30)
    settle(xp, xd)
    running = [f for f in times(xp) if status(f) == "running"]
    assert running[0] == protocol.encode_time(60)
    assert [secs(f) for f in running] == sorted((secs(f) for f in running), reverse=True)
    assert secs(running[-1]) == 30
    assert AUTO_HORN not in xp.sent
    run(e, mono, 31)                                               # through 0:00
    run(e, mono, 120)                                              # and long after it
    settle(xp, xd)
    assert xp.sent.count(AUTO_HORN) == 1
    final_start = protocol.encode_time_stopped(start, 0)
    assert times(xp)[-1] == final_start
    assert xp.sent.index(AUTO_HORN) < len(xp.sent) - xp.sent[::-1].index(final_start) - 1   # "e" before the start
    assert secs([f for f in times(xp) if status(f) == "running"][-1]) == 1                  # last running second 0:01
    assert [ev for ev in b.drain_events()] == []                    # the engine drained the one horn event
    st = e.state()["pregame"]
    assert st["active"] and st["countdown"]["state"] == "done"      # still pregame: ready for the faceoff
    e.close()


def test_countdown_pause_shows_a_stop_telegram_and_resume_runs_on(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.pregame_start()
    run(e, mono, 10.4)
    b.pregame_pause()
    e.step()
    settle(xp, xd)
    assert times(xp)[-1] == protocol.encode_time_stopped(1190, 6)  # 19:49.6 left: 19:50 shown, tenth 6, lamp on
    run(e, mono, 30)                                                # paused: nothing moves
    assert b.pregame_cd.remaining() == pytest.approx(1189.6)
    b.pregame_start()
    run(e, mono, 1)
    settle(xp, xd)
    assert status(times(xp)[-1]) == "running" and secs(times(xp)[-1]) == 1189


def test_reset_puts_the_countdown_back_to_its_minutes(mono):
    b = Scoreboard()
    b.set_pregame(minutes=10)
    b.pregame_start()
    mono.t += 700
    b.tick()
    assert b.pregame_cd.state() == "done"
    with pytest.raises(ValueError, match="Reset"):
        b.pregame_start()
    b.pregame_reset()
    assert b.pregame_cd.state() == "ready" and b.pregame_cd.remaining() == 600


def test_countdown_never_changes_game_state(mono):
    """Warm-up penalty entered before the faceoff, then a whole countdown: game time, period, penalties, timeouts and
    the phase are exactly as before."""
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.add_penalty("home", 2, 12)
    b.goal("guest")
    before = {k: v for k, v in b.export_state().items() if k != "pregame"}
    snap_before = b.snapshot()
    b.set_pregame(minutes=1)
    b.pregame_start()
    run(e, mono, 75)
    settle(xp, xd)
    after = {k: v for k, v in b.export_state().items() if k != "pregame"}
    assert after == before
    snap = b.snapshot()
    for k in ("clock", "period", "phase", "timeout", "intermission", "home", "guest"):
        assert snap[k] == snap_before[k], k
    assert xp.sent.count(AUTO_HORN) == 1
    e.close()


def test_first_game_clock_start_stops_the_countdown_without_a_horn(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.set_pregame(minutes=1)
    b.pregame_start()
    run(e, mono, 20)
    b.start_clock()
    run(e, mono, 60)                                                # far past where the countdown would have ended
    settle(xp, xd)
    assert not b.pregame_active and not b.pregame_cd.running
    assert AUTO_HORN not in xp.sent
    assert status(times(xp)[-1]) == "running" and secs(times(xp)[-1]) == 60   # the game clock, counting up
    e.close()


def test_switching_to_clock_mode_pauses_the_countdown(mono):
    """The board no longer shows it, so it must not run on (and sound) unseen."""
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.set_pregame(minutes=1)
    b.pregame_start()
    run(e, mono, 10)
    b.set_pregame(mode="clock")
    run(e, mono, 120)
    settle(xp, xd)
    assert AUTO_HORN not in xp.sent
    assert b.pregame_cd.state() == "paused" and times(xp)[-1] == TOD
    e.close()


def test_eisdisco_suppresses_the_countdown_horn(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.set_pregame(minutes=1)
    b.pregame_start()
    e.disco = True
    run(e, mono, 70)
    settle(xp, xd)
    assert AUTO_HORN not in xp.sent
    e.close()


# ---- unsynced clock and the idle setting --------------------------------------------------------------------
def test_unsynced_clock_pregame_shows_the_starting_time_like_the_idle_clock(mono):
    e, xp, xd, _ = make(synced=False)
    e.step()
    settle(xp, xd)
    assert times(xp) == [protocol.encode_time_stopped(0, 0)]
    assert scores(xp) == [protocol.encode_score_blank()]            # no game: dark score (owner decision 2026-12-08)
    e.close()


def test_unsynced_clock_postgame_keeps_the_final_time_and_blanks_the_penalties(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b, synced=False)
    b.start_clock()
    run(e, mono, 5)
    b.goal("home")
    b.add_penalty("guest", 2, 4)
    b.start_clock()                                               # the faceoff (#355: the goal stopped the clock)
    run(e, mono, 1)
    b.end_game()
    run(e, mono, 61)
    settle(xp, xd)
    assert all(f[1:5] != TOD[1:5] for f in times(xp))
    assert times(xp)[-1] == protocol.encode_time_stopped(6, 0)    # the final time stays
    assert xd.sent[-2:] == [protocol.encode_penalties("home", "", ""), protocol.encode_penalties("guest", "", "")]
    assert scores(xp)[-1] == protocol.encode_score(1, 0, 1)
    e.close()


def test_idle_setting_off_shows_no_time_of_day_before_or_after_the_game(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    e.idle_clock = False
    e.step()
    b.end_game()
    run(e, mono, 61)
    settle(xp, xd)
    assert TOD not in xp.sent
    e.close()


# ---- postgame -------------------------------------------------------------------------------------------------
def test_postgame_final_time_first_then_time_of_day_with_the_final_score(mono):
    b = Scoreboard()
    b.tenths_last_minute = False   # the captured XP 280 behaviour (#259: the last-minute display is switched off)
    e, xp, xd, _ = make(b)
    b.set_clock_display(1199)
    b.goal("home", 3)
    b.goal("guest", 2)
    b.add_penalty("home", 2, 7)
    b.set_period(3)
    b.start_clock()
    run(e, mono, 2)                                                 # the clock runs out: the end of the game, three blasts (#424), final
    assert b.phase == "final"
    run(e, mono, 30)
    settle(xp, xd)
    final_seq = protocol.encode_period_end(1200, horn=False)        # the three blasts are an "f" stream behind it, no "e"
    assert xp.sent[-len(final_seq):] == final_seq or all(f in xp.sent for f in final_seq)
    assert TOD not in xp.sent                                       # the final time stays for the delay
    pens_before = xd.sent[-2:]
    assert pens_before[0] != protocol.encode_penalties("home", "", "")
    st = e.state()["postgame"]
    assert st["active"] and not st["board"] and 25 <= st["clock_in"] <= 30
    run(e, mono, 31)
    settle(xp, xd)
    assert times(xp)[-2:] == [TOD, TOD]
    assert scores(xp)[-1] == protocol.encode_score(3, 2, 3)         # the score telegram is unchanged
    assert xp.sent.count(AUTO_HORN) == 0
    assert xd.sent[-2:] == [protocol.encode_penalties("home", "", ""), protocol.encode_penalties("guest", "", "")]
    st = e.state()["postgame"]
    assert st["board"] and st["time"] == "19:45" and st["clock_in"] == 0
    wall_minute = TOD
    run(e, mono, 30)
    settle(xp, xd)
    assert times(xp)[-1] == wall_minute and times(xp).count(TOD) == 2   # 2 telegrams per minute, nothing between
    e.close()


def test_postgame_after_end_game_and_with_no_delay(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b, )
    e.postgame_delay_s = 0
    b.goal("guest")
    b.end_game()
    e.step()
    settle(xp, xd)
    assert times(xp)[-2:] == [TOD, TOD]
    assert scores(xp)[-1] == protocol.encode_score(0, 1, 1)
    e.close()


def test_uhrzeit_auf_der_tafel_skips_the_delay(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.end_game()
    e.step()
    settle(xp, xd)
    assert TOD not in xp.sent
    b.show_postgame_clock()
    e.step()
    settle(xp, xd)
    assert times(xp)[-2:] == [TOD, TOD]
    e.close()
    with pytest.raises(ValueError):
        Scoreboard().show_postgame_clock()                          # not before the game ended


def test_new_game_leaves_postgame(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.goal("home")
    b.end_game()
    b.show_postgame_clock()
    e.step()
    b.reset()
    assert b.phase == "game" and b.pregame_active and not b.postgame_clock_forced
    e.step()
    settle(xp, xd)
    assert scores(xp)[-1] == protocol.encode_score_blank() and times(xp)[-1] == TOD     # pregame: only the time of day
    b.end_game()
    e.step()
    assert not e.state()["postgame"]["board"]                        # a new final starts with its own delay
    e.close()


def test_undo_period_end_leaves_postgame(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.set_period(3)
    b.goal("home")                                                  # a win: a tie would keep the game display
    b.end_period()
    b.show_postgame_clock()
    b.undo_period_end()
    assert b.phase == "game" and not b.postgame_clock_forced and not e.postgame_board()
    e.close()


# ---- restart --------------------------------------------------------------------------------------------------
def test_pregame_countdown_survives_a_restart_paused(mono, tmp_path):
    path = tmp_path / "game.json"
    b = Scoreboard()
    e, xp, xd, _ = make(b, autosave_path=path, autosave_interval_s=0)
    b.set_pregame(minutes=20)
    b.pregame_start()
    mono.t += 100.25
    e.step()
    assert path.exists()                                             # a started countdown is worth saving
    e.close()
    b2 = Scoreboard()
    e2, xp2, xd2, _ = make(b2, autosave_path=path)
    assert e2.restore_saved()
    pg = b2.snapshot()["pregame"]
    assert pg["active"] and pg["mode"] == "countdown"
    assert pg["countdown"]["state"] == "paused" and pg["countdown"]["remaining"] == pytest.approx(1099.8, abs=0.1)
    e2.step()
    settle(xp2, xd2)
    assert times(xp2)[-1] == protocol.encode_time_stopped(1100, 7)  # back standing at 18:20, like the game clock
    e2.close()


def test_untouched_pregame_is_not_saved_and_an_old_save_is_no_pregame(mono, tmp_path):
    path = tmp_path / "game.json"
    b = Scoreboard()
    e, *_ = make(b, autosave_path=path, autosave_interval_s=0)
    b.set_pregame(mode="countdown")
    e.step()
    assert not path.exists()
    b.goal("home")
    e.step()
    d = b.export_state()
    del d["pregame"]                                                 # a save from before the pregame
    b2 = Scoreboard()
    b2.import_state(d)
    assert not b2.pregame_active
    e.close()


def test_old_save_of_an_untouched_game_comes_back_as_pregame_clock():
    """A resume.json written by main (no "pregame" key) for an untouched game: main showed the idle clock."""
    d = Scoreboard().export_state()
    d.pop("pregame")
    b = Scoreboard()
    b.import_state(d)
    assert b.pregame_active and b.pregame_mode == "clock"
    e, *_ = make(b)
    assert e.idle_hhmm() is not None
    e.close()


def test_postgame_after_a_restore_shows_the_time_of_day_at_once(mono):
    b = Scoreboard()
    b.goal("home")
    b.end_game()
    b2 = Scoreboard()
    b2.import_state(b.export_state())
    e, xp, xd, _ = make(b2)
    e.step()
    settle(xp, xd)
    assert e.postgame_board() and times(xp)[-2:] == [TOD, TOD]
    e.close()


# ---- music and light ------------------------------------------------------------------------------------------
def test_no_sound_event_from_the_countdown_or_the_postgame_switch(mono):
    """The countdown is not the game clock: no clock_start, period_start, stoppage; the postgame switch plays nothing."""
    b = Scoreboard()
    e, xp, xd, _ = make(b, xd=False)
    det = EventDetector()
    det.feed(e.state())
    b.set_pregame(minutes=1)
    b.pregame_start()
    seen = []
    for _ in range(70):
        mono.t += 1
        e.step()
        st = e.state()
        seen += det.feed(st)
        assert not EventDetector.in_play(st)
    b.begin_game()
    seen += det.feed(e.state())
    assert seen == []
    b.end_game()
    seen += det.feed(e.state())
    mono.t += 61
    e.step()
    st = e.state()
    assert st["postgame"]["board"]
    seen += det.feed(st)
    assert seen == ["game_end"] and not EventDetector.in_play(st)
    e.close()


def test_light_automation_is_blocked_in_pregame_and_postgame(mono):
    on = {**default_settings(), "auto": True, "presets": {"DEB_SENIOR": True}}
    b = Scoreboard()
    e, *_ = make(b, xd=False)
    assert auto_block(on, e.state()) == "pregame"
    b.begin_game()
    assert auto_block(on, e.state()) is None
    b.goal("home")
    b.end_game()
    assert auto_block(on, e.state()) is None        # a last-second goal entered after the end horn still lights
    mono.t += 61
    assert auto_block(on, e.state()) == "postgame"
    e.close()


# ---- API ------------------------------------------------------------------------------------------------------
@pytest.fixture
def api(monkeypatch):
    m = FakeMono()
    monkeypatch.setattr(state_mod, "time", m)
    monkeypatch.setattr(engine_mod, "time", m)
    xp = StrictLine()
    e = Engine(xp, Scoreboard(), auto_send=True, wallclock=Wall().clock())
    with TestClient(create_app(e, pin="1234", trusted_hosts={"testclient"})) as c:
        c.mono, c.engine = m, e
        yield c


def test_api_pregame_flow(api):
    c = api
    s = c.post("/api/pregame", json={"mode": "countdown", "minutes": 15}).json()
    assert s["pregame"]["mode"] == "countdown" and s["pregame"]["countdown"]["display"] == "15:00"
    assert c.post("/api/pregame", json={"minutes": 0}).status_code == 422
    assert c.post("/api/pregame", json={"mode": "dark"}).status_code == 422
    s = c.post("/api/pregame/start").json()
    assert s["pregame"]["countdown"]["state"] == "running"
    assert c.post("/api/pregame", json={"minutes": 10}).status_code == 409
    assert c.post("/api/pregame/pause").json()["pregame"]["countdown"]["state"] == "paused"
    assert c.post("/api/pregame/reset").json()["pregame"]["countdown"]["state"] == "ready"
    s = c.post("/api/pregame/begin").json()
    assert not s["pregame"]["active"] and not s["clock"]["running"]
    assert c.post("/api/pregame/start").status_code == 409
    assert c.post("/api/pregame/begin").status_code == 200


def test_api_clock_start_ends_pregame_and_new_game_restores_it(api):
    c = api
    c.post("/api/pregame/start")
    s = c.post("/api/clock/start").json()
    assert not s["pregame"]["active"] and s["clock"]["running"]
    s = c.post("/api/game/end").json()
    assert s["postgame"]["active"] and not s["postgame"]["board"]
    s = c.post("/api/postgame/clock").json()
    assert s["postgame"]["board"] and s["postgame"]["time"] == "19:45"
    for path, body in (("/api/reset", {}), ("/api/preset", {"key": "DEB_U20"})):
        c.post("/api/game/end")
        s = c.post(path, json=body).json()
        assert s["pregame"]["active"] and not s["postgame"]["active"], path
    c.post("/api/game/end")
    s = c.post("/api/disco", json={"active": True}).json()
    assert s["disco"]["active"] and not s["postgame"]["active"]
    assert c.post("/api/pregame/start").status_code == 409            # Eisdisco: no countdown
    s = c.post("/api/disco", json={"active": False}).json()
    assert s["pregame"]["active"] and s["phase"] == "game"
    assert c.post("/api/postgame/clock").status_code == 409


def test_api_postgame_delay_is_an_admin_setting(api):
    c = api
    assert c.get("/api/config").json()["postgame_clock_delay_s"] == 60
    assert c.post("/api/admin/unlock", json={"pin": "1234"}).status_code == 200
    assert c.post("/api/config", json={"postgame_clock_delay_s": 601}).status_code == 422
    assert c.post("/api/config", json={"postgame_clock_delay_s": 5}).json()["postgame_clock_delay_s"] == 5
    assert c.engine.postgame_delay_s == 5
    s = c.post("/api/game/end").json()
    assert s["postgame"]["clock_in"] == 5
    c.mono.t += 5
    assert c.get("/api/state").json()["postgame"]["board"]


# ---- owner decisions and review finding (2026-11-23) ----------------------------------------------------
def tied_final(b, e, mono, penalty=False):
    """A tied last period that ends by the clock (the overtime and shootout offer)."""
    b.set_period(3)
    b.goal("home", 2)
    b.goal("guest", 2)
    b.set_clock_display(1199)
    b.start_clock()
    if penalty:
        b.add_penalty("home", 2, 7)
        b.start_clock()                                # the faceoff (#355: the penalty stopped the clock)
    run(e, mono, 2)
    assert b.phase == "final" and b.final_reason == "period_end"


def test_tied_period_end_stays_on_the_game_display_until_decided(mono):
    """Design decision: a tie with overtime or shootout pending is no automatic postgame, however long it stands."""
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    tied_final(b, e, mono)
    run(e, mono, 600)
    settle(xp, xd)
    assert TOD not in xp.sent
    st = e.state()["postgame"]
    assert st["active"] and st["pending"] and not st["board"] and st["time"] is None and st["clock_in"] == 0
    assert scores(xp)[-1] == protocol.encode_score(2, 2, 3)
    with pytest.raises(ValueError, match="overtime"):
        b.show_postgame_clock()                                     # "Uhrzeit auf der Tafel" is not offered either
    e.close()


def test_tied_final_keeps_penalty_rows_and_a_decision_starts_the_postgame_delay(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    tied_final(b, e, mono, penalty=True)
    run(e, mono, 120)
    settle(xp, xd)
    assert xd.sent[-2] != protocol.encode_penalties("home", "", "")   # the rows stay on the board
    b.start_shootout()
    b.finish_shootout("home")
    assert not e.state()["postgame"]["pending"]
    run(e, mono, 30)
    assert not e.state()["postgame"]["board"]
    run(e, mono, 31)
    assert e.state()["postgame"]["board"]
    e.close()


def test_a_tie_ended_explicitly_is_postgame_as_before(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.goal("home")
    b.goal("guest")
    b.end_game()                                                    # "Spiel beenden": the operator decided
    run(e, mono, 61)
    assert e.state()["postgame"]["board"] and not e.state()["postgame"]["pending"]
    e.close()


def test_spiel_beginnen_only_ends_the_pregame_and_never_starts_the_clock(mono):
    """Design decision: the clock is started manually as usual."""
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.set_pregame(mode="countdown", minutes=1)
    b.pregame_start()
    run(e, mono, 5)
    b.begin_game()
    run(e, mono, 120)
    settle(xp, xd)
    assert not b.pregame_active and not b.clock.running and b.clock.elapsed() == 0
    assert times(xp)[-1] == TOD                                         # the time of day until the first start
    e.close()


def test_api_spiel_beginnen_does_not_start_the_clock(api):
    c = api
    c.post("/api/pregame/begin")
    c.mono.t += 30
    s = c.get("/api/state").json()
    assert not s["pregame"]["active"] and not s["clock"]["running"]
    assert c.post("/api/clock/start").json()["clock"]["running"]


def test_pause_exactly_at_zero_still_horns_once_and_ends_cleanly(mono):
    """Review (a): a pause that lands on 0:00 before the step saw it must not leave a countdown that can neither
    continue nor end."""
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.set_pregame(minutes=1)
    b.pregame_start()
    mono.t += 60                                                    # exactly 0:00, no tick yet
    b.pregame_pause()
    e.step()
    settle(xp, xd)
    assert b.pregame_cd.state() == "done" and xp.sent.count(AUTO_HORN) == 1
    b.pregame_reset()
    assert b.pregame_cd.state() == "ready" and b.pregame_cd.remaining() == 60
    e.close()


def test_countdown_object_paused_at_zero_is_done_not_stuck(mono):
    cd = state_mod.PregameCountdown(60)
    cd.start()
    mono.t += 61
    cd.pause()
    assert cd.state() == "done" and not cd.running
    cd.reset()
    assert cd.state() == "ready"


def test_spiel_beginnen_at_exactly_zero_ends_the_countdown_without_a_horn(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.set_pregame(minutes=1)
    b.pregame_start()
    mono.t += 60
    b.begin_game()
    run(e, mono, 5)
    settle(xp, xd)
    assert b.pregame_cd.state() == "done" and AUTO_HORN not in xp.sent
    e.close()


def test_pregame_refuses_goal_penalty_and_timeout_with_a_message(api):
    """Owner: no goal, penalty or timeout in pregame (defence in depth: the pregame screen has no such keys)."""
    c = api
    for mode in ("clock", "countdown"):
        c.post("/api/pregame", json={"mode": mode})
        for path, body in (("/api/score", {"team": "home", "delta": 1}), ("/api/score", {"team": "home", "value": 2}),
                           ("/api/penalty/add", {"team": "home", "minutes": 2, "number": 7}),
                           ("/api/penalty", {"team": "home", "slot": 0, "minutes": 2, "number": 7}),
                           ("/api/timeout", {"team": "home"})):
            r = c.post(path, json=body)
            assert r.status_code == 409, (mode, path, r.text)
            assert "Pregame" in r.json()["detail"] and "Spiel beginnen" in r.json()["detail"]
        c.post("/api/pregame/start") if mode == "countdown" else None
    s = c.get("/api/state").json()
    assert s["home"]["score"] == 0 and s["home"]["timeouts_used"] == 0 and not s["timeout"]["active"]
    assert not s["home"]["penalties"] or all(not p.get("active") for p in s["home"]["penalties"])
    c.post("/api/pregame/begin")
    assert c.post("/api/score", json={"team": "home", "delta": 1}).status_code == 200
    assert c.post("/api/timeout", json={"team": "home"}).status_code == 200


def test_countdown_horn_yields_to_a_manual_horn(mono):
    """A manual blast sounds or is queued: the pregame "e" is not stacked on it."""
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.set_pregame(minutes=1)
    b.pregame_start()
    mono.t += 59.9
    e.step()
    e._horn_busy = True                      # a manual blast is queued or on the wire
    mono.t += 0.2
    e.step()
    settle(xp, xd)
    assert b.pregame_cd.state() == "done" and AUTO_HORN not in xp.sent
    e.close()


def test_pregame_refuses_tenmin_with_a_message(api):
    c = api
    r = c.post("/api/tenmin", json={"team": "home", "on": True})
    assert r.status_code == 409 and "Pregame" in r.json()["detail"]
    assert not c.get("/api/state").json()["home"]["ten_min"]
    c.post("/api/pregame/begin")
    assert c.post("/api/tenmin", json={"team": "home", "on": True}).status_code == 200


def test_countdown_horn_yields_to_a_held_horn(mono):
    """The pregame horn goes through the horn arbitration: a held horn already sounds, the "e" is not stacked on it."""
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.set_pregame(minutes=1)
    b.pregame_start()
    mono.t += 59.9
    e.step()
    assert e.horn_press("h1") is None
    mono.t += 0.2
    e.step()
    settle(xp, xd)
    assert b.pregame_cd.state() == "done" and AUTO_HORN not in xp.sent
    e.close()


def test_countdown_horn_yields_to_a_god_mode_rhythm(mono):
    from stadionuhr import godmode
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.set_pregame(minutes=1)
    b.pregame_start()
    mono.t += 59.9
    e.step()
    e.rhythm.start(godmode.SAMPLES["stomp"](), 120, {}, mono.t)
    assert e.rhythm.active
    mono.t += 0.2
    e.step()
    settle(xp, xd)
    assert AUTO_HORN not in xp.sent
    e.close()


def test_pregame_screen_hides_the_strength_chip_and_keeps_the_light_keys():
    """No power play before the game: the "5:5" chip is hidden in pregame (panel source check, no browser here)."""
    from pathlib import Path
    js = (Path(state_mod.__file__).parent / "web/panel/game.js").read_text()
    assert "pp.el.hidden = pp.el.hidden || pg" in js
    assert "lq.update(s)" in js and "lq.el" in js                  # the light quick keys stay in the clock card


# ---- prestart: after "Spiel beginnen", before the first start of the game clock (owner decision 2026-12-19) ---------
def test_first_start_shows_the_game_time_and_ends_the_prestart(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.begin_game()
    e.step()
    b.start_clock()
    run(e, mono, 2)
    settle(xp, xd)
    assert not b.prestart_active and e.state()["prestart"]["shown"] is None
    assert protocol.decode(times(xp)[-1]).kind == "time" and times(xp)[-1] != TOD
    with pytest.raises(ValueError):
        b.set_prestart_time(True)                  # the game clock has run: no time of day any more
    e.close()


def test_prestart_switch_back_to_the_time_of_day_and_a_reset_restores_the_default(mono):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.begin_game()
    b.set_prestart_time(False)
    e.step()
    settle(xp, xd)
    assert times(xp)[-1] == protocol.encode_time_stopped(0, 0)
    b.set_prestart_time(True)
    e.step()
    settle(xp, xd)
    assert times(xp)[-1] == TOD
    b.set_prestart_time(False)
    b.reset()
    assert b.prestart_time and b.faceoff_at is None
    e.close()


def test_prestart_without_the_idle_setting_or_a_synced_clock_shows_the_starting_time(mono):
    for kw, synced in (({"idle_clock": False}, True), ({}, False)):
        b = Scoreboard()
        e, xp, xd, _ = make(b, synced=synced)
        if kw:
            e.idle_clock = False
        b.begin_game()
        e.step()
        settle(xp, xd)
        assert times(xp)[-1] == protocol.encode_time_stopped(0, 0)
        e.close()


def test_prestart_switch_shows_from_a_minute_before_the_eisplan_faceoff(mono, monkeypatch):
    b = Scoreboard()
    e, xp, xd, _ = make(b)
    b.begin_game()
    now = 1_800_000_000.0
    monkeypatch.setattr(engine_mod.time, "time", lambda: now)
    assert e.state()["prestart"]["switch"] is False          # no faceoff known: only in Uhr stellen
    b.set_faceoff(now + 61)
    assert e.state()["prestart"]["switch"] is False
    b.set_faceoff(now + 60)
    st = e.state()
    assert st["prestart"]["switch"] is True and st["prestart"]["faceoff_at"] == int((now + 60) * 1000)
    e.close()


def test_prestart_survives_a_restart():
    b = Scoreboard()
    b.begin_game()
    b.set_prestart_time(False)
    b.set_faceoff(1_800_000_000.0)
    c = Scoreboard()
    c.import_state(b.export_state())
    assert c.prestart_active and c.prestart_time is False and c.faceoff_at == 1_800_000_000.0
    d = Scoreboard()
    old = b.export_state()
    old.pop("prestart")                            # a save from before: the time of day, no faceoff
    d.import_state(old)
    assert d.prestart_time is True and d.faceoff_at is None


def test_api_prestart(api):
    c = api
    assert c.post("/api/prestart", json={"time": False}).status_code == 200   # in the pregame: the choice for later
    s = c.post("/api/pregame/begin").json()
    assert s["prestart"]["active"] and s["prestart"]["time"] is False
    s = c.post("/api/prestart", json={"time": True}).json()
    assert s["prestart"]["time"] is True and s["prestart"]["shown"] == "19:45"
    assert c.post("/api/prestart", json={"time": "yes"}).status_code == 422
    c.post("/api/clock/start")
    assert c.post("/api/prestart", json={"time": True}).status_code == 409
