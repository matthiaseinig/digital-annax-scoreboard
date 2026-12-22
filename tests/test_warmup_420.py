"""#420: the time before a game from the Eisplan runs by itself. Warm-up on the board from T-30 to T-15 min, one 2 s horn, then
the time of day on the board, from T-1 min on the game's starting time, while the panel counts down to the planned start T and
stays on 0:00.

The real server (create_app with its lifespan: adoption, autosave, restart) and the real engine on strict fake lines; the wall
clock and the monotonic clock are moved by hand and the engine loop is off, every step is the test's. The monotonic clock
starts at 5 s, as on a Pi that just booted."""
import asyncio
import json
import re
import shutil
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from eisplan_fakes import URL, Clock, Feed, refused
from guard_answer import OperatorClient as TestClient
from test_prepost import AUTO_HORN, FakeMono, StrictLine, scores, secs, settle, status, times

from stadionuhr import engine as engine_mod
from stadionuhr import godmode, protocol
from stadionuhr import state as state_mod
from stadionuhr import warmup
from stadionuhr.eisplan.fetch import Fetched
from stadionuhr.eisplan.parse import TZ
from stadionuhr.engine import Engine
from stadionuhr.lights.rules import auto_block, default_settings
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.wallclock import WallClock

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "stadionuhr" / "web"
DAY = "2026-11-28"
T = datetime(2026, 11, 28, 19, 30, tzinfo=TZ)
LONG_HORN = protocol.encode_horn(2.0)
START_UP = protocol.encode_time_stopped(0, 0)              # the game's starting time of a preset that counts up
DARK = protocol.encode_score_blank()
LIT = protocol.encode_score(0, 0, 1)
TITLE = "Spieltermin: Senioren ESVT - Musterstadt Spielbeginn: 19:30"
LATER = "Spieltermin: Senioren ESVT - Musterstadt Spielbeginn: 20:00"
NO_START = "Spieltermin: Senioren ESVT - Musterstadt"


def tod(t):
    return protocol.encode_time_of_day(t.hour, t.minute)


def horns(line):
    """Every horn on the wire: "e" or an "f" stream."""
    return [f for f in line.sent if f == AUTO_HORN or f[:2] == b"f\x03"]


class Rink:
    """One venue: the wall clock, the monotonic clock and the data folder stay, the server may restart."""

    def __init__(self, data, at, mono):
        self.data, self.wall, self.mono = data, at, mono
        self.synced, self.lines, self.client = True, [], None
        self.start()

    def start(self):
        self.xp, self.xd = StrictLine(), StrictLine()
        self.lines.append(self.xp)
        self.e = Engine(self.xp, Scoreboard(), auto_send=True, extra_lines={"xd": self.xd},
                        wallclock=WallClock(now=lambda: self.wall, synced=lambda: self.synced, ttl=0))
        self.b = self.e.board
        self.app = create_app(self.e, self.data / "captures", data_dir=self.data / "data")
        self.client = TestClient(self.app, client=("127.0.0.1", 5000))
        self.client.__enter__()
        self.e.step()
        return self

    def stop(self, kill=False):
        """``kill``: the process is gone, nothing is saved at the end."""
        self.settle()
        if kill:
            self.e.autosave_path = None
        self.client.__exit__(None, None, None)
        self.client = None

    def restart(self, took=0.0, kill=True):
        self.stop(kill)
        self.mono.t += took
        self.wall += timedelta(seconds=took)
        return self.start()

    def feed(self, *titles, start="18:45", end="21:45", day=DAY):
        hhmm = [x.replace(":", "") + "00" for x in (start, end)]
        d0 = day.replace("-", "")
        d1 = d0 if end > start else (datetime.fromisoformat(day) + timedelta(days=1)).strftime("%Y%m%d")
        ics = "".join(f"BEGIN:VEVENT\nUID:t{i}@example.invalid\nDTSTART;TZID=Europe/Berlin:{d0}T{hhmm[0]}\n"
                      f"DTEND;TZID=Europe/Berlin:{d1}T{hhmm[1]}\nSUMMARY:{x}\nEND:VEVENT\n" for i, x in enumerate(titles))
        ics = ("BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//synthetic//warm-up test//EN\n" + ics + "END:VCALENDAR\n").encode()
        self.app.state.eisplan.fetcher = lambda url, **kw: Fetched(ics)
        assert self.client.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
        assert self.client.post("/api/eisplan/config", json={"url": URL}).status_code == 200
        assert self.app.state.eisplan.refresh() is True

    def adopt(self, title=TITLE, day=DAY):
        e = next(x for x in self.client.get("/api/eisplan", params={"date": day}).json()["entries"] if x["title"] == title)
        return self.client.post("/api/eisplan/adopt", json={"date": day, "start": e["start"], "title": title})

    def post(self, path, body=None, code=200):
        r = self.client.post(path, json=body or {})
        assert r.status_code == code, r.text
        return r.json()

    def run(self, seconds, dt=0.5):
        left = seconds
        while left > 1e-9:
            d = min(dt, left)
            left -= d
            self.mono.t += d
            self.wall += timedelta(seconds=d)
            self.e.step()

    def to(self, t, dt=0.5):
        self.run((t - self.wall).total_seconds(), dt)

    def jump(self, seconds):
        """NTP sets the system clock: the wall clock moves, the monotonic clock does not."""
        self.wall += timedelta(seconds=seconds)
        self.e.step()

    def settle(self):
        settle(self.xp, self.xd, quiet=0.05)

    @property
    def pg(self):
        return self.client.get("/api/state").json()["pregame"]

    def shown(self):
        """(time telegram, score telegram) on the board now."""
        self.settle()
        return times(self.xp)[-1], scores(self.xp)[-1]

    def horns(self):
        self.settle()
        return [f for line in self.lines for f in horns(line)]


@pytest.fixture
def mono(monkeypatch):
    m = FakeMono(5.0)
    monkeypatch.setattr(state_mod, "time", m)
    monkeypatch.setattr(engine_mod, "time", m)

    class NoWait:                                  # the sender threads: real time, but no pause between two telegrams
        monotonic, time = staticmethod(time.monotonic), staticmethod(time.time)

        @staticmethod
        def sleep(_s):
            pass
    monkeypatch.setattr("stadionuhr.transport.time", NoWait)

    async def no_loop(self):
        await asyncio.Event().wait()
    monkeypatch.setattr(Engine, "run", no_loop)
    monkeypatch.setattr("stadionuhr.eisplan.service.fetch", Feed(refused()))        # after a restart: no network, the cached plan
    monkeypatch.setattr("stadionuhr.eisplan.service._now", Clock(datetime(2026, 11, 28, 9, 0, tzinfo=TZ).timestamp()))
    return m


@pytest.fixture
def rink(tmp_path, mono):
    made = []

    def make(before_min, *titles, **kw):
        r = Rink(tmp_path, T - timedelta(minutes=before_min), mono)
        made.append(r)
        r.feed(*(titles or (TITLE,)), **kw)
        return r
    yield make
    for r in made:
        if r.client is not None:
            r.stop()


def adopted(r, title=TITLE):
    a = r.adopt(title)
    assert a.status_code == 200, a.text
    r.e.step()
    return a.json()


# ---- the whole sequence ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("restarts", [False, True])
@pytest.mark.parametrize("count_down", [False, True])
def test_420_the_sequence_from_40_minutes_before_to_10_minutes_after(rink, restarts, count_down):
    """Done-means of #420: T-40 to T+10 min with a restart of the service in every phase; the board telegrams and the state
    are exactly the sequence of the issue, with one horn."""
    r = rink(40)
    adopted(r)
    if count_down:
        r.post("/api/clock", {"count_down": True})
    start = protocol.encode_time_stopped(1200 if count_down else 0, 0)

    def again():
        if restarts:
            r.run(3)                               # the autosave comes at most 2 s after a change
            r.restart(took=4)
    # before: the time of day, score and period dark
    assert r.shown() == (tod(r.wall), DARK)
    assert (r.pg["mode"], r.pg["auto"]["phase"], r.pg["countdown"]["state"]) == ("clock", "before", "ready")
    again()
    r.to(T - timedelta(minutes=30, seconds=1))
    assert r.shown() == (tod(r.wall), DARK)
    n = len(r.xp.sent)
    # the warm-up: from 15:00, once per second, score lit
    r.to(T - timedelta(minutes=25))
    assert r.shown() == (protocol.encode_time(600), LIT)
    got = [secs(f) for f in times(r.xp) if r.xp.sent.index(f) >= n - 1 and status(f) == "running"]
    assert sorted(set(got), reverse=True) == list(range(900, 599, -1))
    assert (r.pg["mode"], r.pg["auto"]["phase"], r.pg["countdown"]["kind"], r.pg["countdown"]["display"]) == (
        "countdown", "warmup", "warmup", "10:00")
    again()
    assert r.pg["auto"]["phase"] == "warmup"
    r.to(T - timedelta(minutes=15, seconds=1))
    assert r.shown() == (protocol.encode_time(1), LIT) and r.horns() == []
    # the horn, and the time of day in front of it on the line
    r.run(1)
    assert r.horns() == [LONG_HORN]
    assert r.xp.sent[-3:] == [tod(r.wall), tod(r.wall), LONG_HORN]
    assert (r.pg["auto"]["phase"], r.pg["countdown"]["kind"], r.pg["countdown"]["display"]) == ("start", "start", "15:00")
    again()
    r.to(T - timedelta(minutes=5))
    assert r.shown() == (tod(r.wall), LIT)
    assert (r.pg["countdown"]["state"], r.pg["countdown"]["display"]) == ("running", "05:00")
    # the planned start and after it: the panel stays on 0:00, no horn, the game clock stands
    r.to(T + timedelta(seconds=1))
    assert (r.pg["auto"]["phase"], r.pg["countdown"]["state"], r.pg["countdown"]["display"]) == ("over", "done", "00:00")
    again()
    r.to(T + timedelta(minutes=10))
    assert r.shown() == (start, LIT)
    s = r.client.get("/api/state").json()
    assert s["pregame"]["active"] and s["pregame"]["countdown"]["display"] == "00:00"
    assert s["clock"]["running"] is False and s["clock"]["elapsed"] == 0 and s["phase"] == "game"
    if not restarts:                               # (a fresh line gets the standing board again after a restart)
        after = r.xp.sent[r.xp.sent.index(LONG_HORN) + 1:]
        assert after == [f for m in range(14, 1, -1) for f in [tod(T - timedelta(minutes=m))] * 2] + [start]
    assert r.horns() == [LONG_HORN], "one horn in total, over every restart"


# ---- AC1, AC2: the warm-up ------------------------------------------------------------------------------------------
def test_420_ac1_the_warm_up_follows_the_wall_clock_not_the_tap(rink):
    r = rink(22.5)
    s = adopted(r)
    assert s["prestart"]["faceoff_at"] == int(T.timestamp() * 1000)          # "Spielbeginn", not the ice slot (18:45)
    assert (s["pregame"]["countdown"]["display"], s["pregame"]["auto"]["phase"]) == ("07:30", "warmup")
    assert r.shown() == (protocol.encode_time(450), LIT)
    r.jump(60)                                                              # NTP moves the clock: the countdown follows it
    assert r.pg["countdown"]["display"] == "06:30"
    r.jump(-60)
    assert r.pg["countdown"]["display"] == "07:30"


def test_420_ac2_adopted_early_the_board_shows_the_time_of_day_and_switches_by_itself(rink):
    r = rink(45)
    adopted(r)
    assert r.shown() == (tod(r.wall), DARK)
    r.to(T - timedelta(minutes=30))
    assert r.shown() == (protocol.encode_time(900), LIT)
    assert r.horns() == []


def test_420_ac2_adopted_after_the_planned_start_nothing_starts_by_itself(rink):
    r = rink(-1)
    s = adopted(r)
    assert s["pregame"]["auto"] is None and s["pregame"]["mode"] == "clock"
    assert s["prestart"]["faceoff_at"] == int(T.timestamp() * 1000)
    assert r.shown() == (tod(r.wall), DARK)
    r.run(60)
    assert r.shown() == (tod(r.wall), DARK) and r.horns() == []


def test_420_ac2_no_synchronised_clock_nothing_automatic(rink):
    r = rink(20)
    r.synced = False
    s = adopted(r)
    assert s["pregame"]["auto"] is None and s["pregame"]["countdown"]["state"] == "ready"
    r.run(600)
    assert r.horns() == []
    r.synced = True                                                         # adopted again once the clock is right
    assert adopted(r)["pregame"]["auto"]["phase"] == "start"
    r.synced = False                                                        # the clock is lost: no countdown, no horn
    r.run(1)
    assert r.pg["auto"]["phase"] is None and r.pg["mode"] == "clock" and r.pg["countdown"]["state"] == "ready"


def test_420_midnight(rink):
    """The ice slot begins at 23:30, the game at 00:15: the planned start is on the next day."""
    title = "Spieltermin: Senioren ESVT - Musterstadt Spielbeginn: 00:15"
    r = rink(-230, title, start="23:30", end="01:30")                       # 23:20
    s = adopted(r, title)
    begin = datetime(2026, 11, 29, 0, 15, tzinfo=TZ)
    assert s["prestart"]["faceoff_at"] == int(begin.timestamp() * 1000)
    r.to(begin - timedelta(minutes=14, seconds=59))
    assert r.horns() == [LONG_HORN]
    r.to(begin + timedelta(seconds=5))
    assert r.pg["auto"]["phase"] == "over" and r.horns() == [LONG_HORN]


# ---- AC3: the horn --------------------------------------------------------------------------------------------------
def test_420_ac3_the_horn_is_two_seconds_of_horn_telegrams():
    assert len(LONG_HORN) * protocol.BYTE_S == pytest.approx(2.0, abs=0.003)
    assert protocol.decode(LONG_HORN).fields["duration_ms"] == 2000
    for src in (WEB / "panel" / "core.js", WEB / "index.html"):             # the devices that play the horn too
        assert "warmup: 2" in src.read_text("utf-8"), src


def test_420_ac3_no_late_horn_after_a_stall_a_restart_or_a_late_adoption(rink):
    r = rink(16)
    adopted(r)
    r.run(55)
    r.run(8, dt=8)                                                          # a stall across the horn, 3 s late
    r.run(5)
    assert r.pg["auto"]["phase"] == "start" and r.horns() == []
    r.post("/api/reset")
    r.wall = T - timedelta(minutes=15) + timedelta(seconds=0.5)
    adopted(r)                                                              # half a second late
    r.run(5)
    assert r.horns() == []


def test_420_ac3_a_restart_across_the_horn_never_sounds_it(rink):
    r = rink(16)
    adopted(r)
    r.run(59.5)
    r.restart(took=1)                                                       # back half a second after the horn
    r.run(5)
    assert r.pg["auto"]["phase"] == "start" and r.horns() == []


def test_420_ac3_a_clock_set_back_after_the_horn_sounds_no_second_one(rink):
    r = rink(15.5)
    adopted(r)
    r.run(40)
    assert r.horns() == [LONG_HORN]
    r.jump(-20)
    assert r.pg["auto"]["phase"] == "warmup"
    r.run(60)
    assert r.pg["auto"]["phase"] == "start" and r.horns() == [LONG_HORN]


@pytest.mark.parametrize("what", ["held", "rhythm", "god", "disco", "mute", "test_mode"])
def test_420_ac3_the_rules_of_the_automatic_horns_apply(rink, what):
    r = rink(15.1)
    adopted(r)
    r.run(5)
    blank = godmode.Still(godmode.Frame((None,) * len(godmode.DIGIT_KEYS), (False,) * len(godmode.LAMP_KEYS)))
    if what in ("god", "rhythm"):
        r.e.god_play(blank, {})
    if what == "rhythm":
        r.e.god_rhythm_play(godmode.sample("hey"))
    if what == "disco":
        r.post("/api/disco", {"active": True, "kind": "disco"})
    elif what == "mute":
        r.e.board_mute = True
    else:
        r.e.test_mode_on = what == "test_mode"
    for _ in range(8):                             # across the horn, the key held all the time
        if what == "held":
            assert r.e.horn_hold("h1")
        r.run(0.5)
    assert LONG_HORN not in r.horns()
    r.e.test_mode_on = r.e.board_mute = False


def test_420_ac3_a_public_session_is_not_adopted_over_the_running_warm_up(rink):
    """The automatic warm-up counts as a game on the board, as one started by hand: only another game may follow it."""
    r = rink(25, TITLE, "Eisdisco")
    adopted(r)
    a = r.adopt("Eisdisco")
    assert (a.status_code, a.json()["detail"]["code"]) == (409, "touched")
    assert r.pg["auto"]["phase"] == "warmup" and not r.e.disco


# ---- AC4, AC5: to the planned start -----------------------------------------------------------------------------------
def test_420_ac5_spiel_beginnen_and_the_game_clock_end_the_countdown(rink):
    r = rink(1)
    adopted(r)
    assert r.shown()[0] == START_UP
    s = r.post("/api/pregame/begin")
    assert s["pregame"]["active"] is False and s["pregame"]["auto"] is None and s["clock"]["running"] is False
    s = r.post("/api/pregame/back")                                         # an accidental "Spiel beginnen": it goes on
    assert s["pregame"]["auto"]["phase"] == "start"
    r.run(120)
    assert r.client.get("/api/state").json()["clock"]["running"] is False
    s = r.post("/api/clock/start")
    assert s["clock"]["running"] and not s["pregame"]["active"] and s["pregame"]["auto"] is None
    r.run(2)
    assert status(r.shown()[0]) == "running" and r.horns() == []


# ---- the board in the second countdown (owner, 2026-12-20): the time of day, from a minute before the start the starting time
def start_of(r, count_down):
    if count_down:
        r.post("/api/clock", {"count_down": True})
    return protocol.encode_time_stopped(1200 if count_down else 0, 0)


@pytest.mark.parametrize("count_down", [False, True])
def test_420_second_countdown_the_time_of_day_until_one_minute_before_the_start(rink, count_down):
    assert warmup.START_SHOWN_S == 60
    r = rink(15.5)
    adopted(r)
    start = start_of(r, count_down)
    r.to(T - timedelta(minutes=14, seconds=30))
    assert r.shown() == (tod(r.wall), LIT) and r.pg["countdown"]["kind"] == "start"
    n = len(r.xp.sent)
    r.to(T - timedelta(seconds=60.5))
    assert r.shown() == (tod(T - timedelta(minutes=2)), LIT)
    r.run(0.5)
    assert r.shown() == (start, LIT)
    r.to(T + timedelta(minutes=10))
    assert r.shown() == (start, LIT)
    # twice at every minute change, the starting time once, and then nothing more, not even the minute changes
    minutes = [T - timedelta(minutes=m) for m in range(14, 1, -1)]
    assert r.xp.sent[n:] == [f for m in minutes for f in (tod(m), tod(m))] + [start]


@pytest.mark.parametrize(("before", "early"), [(5 * 60, True), (64, True), (30, False)])
def test_420_second_countdown_a_restart_shows_the_same(rink, before, early):
    r = rink(15.5)
    adopted(r)
    r.to(T - timedelta(seconds=before))
    r.restart(took=3)
    assert r.shown() == (tod(r.wall) if early else START_UP, LIT)
    r.to(T - timedelta(seconds=20))
    assert r.shown() == (START_UP, LIT)


@pytest.mark.parametrize("count_down", [False, True])
def test_420_second_countdown_spiel_beginnen_shows_the_starting_time(rink, count_down):
    r = rink(5)
    adopted(r)
    start = start_of(r, count_down)
    r.run(1)
    assert r.shown()[0] == tod(r.wall)
    r.post("/api/pregame/begin")
    r.run(0.5)
    assert r.shown() == (start, LIT)
    n = len(r.xp.sent)
    r.post("/api/pregame/back")                                             # by accident: the rule of the countdown again
    r.run(0.5)
    assert r.shown() == (tod(r.wall), LIT) and len(r.xp.sent) > n
    r.post("/api/pregame/begin")
    r.to(T + timedelta(minutes=10))
    assert r.shown() == (start, LIT)
    s = r.post("/api/prestart", {"time": True})                             # the operator can still show the time of day
    r.run(0.5)
    assert s["prestart"]["shown"] and r.shown() == (tod(r.wall), LIT)


def test_420_second_countdown_begun_after_the_planned_start_the_board_does_not_go_back(rink):
    r = rink(0.5)
    adopted(r)
    r.to(T + timedelta(minutes=2))
    r.post("/api/pregame/begin")
    r.run(60)
    assert r.shown() == (START_UP, LIT)


def test_420_second_countdown_begun_before_it_the_prestart_rule_stays(rink):
    """Before the horn "Spiel beginnen" shows the time of day until the faceoff, as without the Eisplan (2026-12-19)."""
    r = rink(20)
    adopted(r)
    r.post("/api/pregame/begin")
    r.run(1)
    assert r.shown() == (tod(r.wall), LIT)


def test_420_second_countdown_a_step_of_the_clock_over_the_last_minute(rink):
    r = rink(2)
    adopted(r)
    r.run(1)
    assert r.shown()[0] == tod(r.wall)
    r.jump(70)
    assert r.shown()[0] == START_UP
    r.jump(-70)
    assert r.shown()[0] == tod(r.wall)
    r.jump(150)                                                             # ... and over the planned start
    assert r.shown()[0] == START_UP and r.pg["auto"]["phase"] == "over" and r.horns() == []


def test_420_second_countdown_a_time_typed_by_hand_follows_the_same_rule(rink):
    r = rink(10)
    adopted(r)
    for seconds, start in ((60, True), (61, False), (45, True), (600, False)):
        r.post("/api/pregame", {"seconds": seconds})
        r.e.step()
        assert r.shown()[0] == (START_UP if start else tod(r.wall)), seconds
    r.run(601)
    assert r.pg["auto"]["phase"] == "over" and r.shown()[0] == START_UP
    r.post("/api/pregame", {"seconds": 120})
    r.e.step()
    assert r.shown()[0] == tod(r.wall)


def test_420_second_countdown_without_the_time_of_day_on_the_board(rink):
    """The setting "Uhrzeit auf der Tafel" is off: the starting time, as everywhere else."""
    r = rink(10)
    adopted(r)
    r.e.idle_clock = False
    r.run(1)
    assert r.shown()[0] == START_UP


def test_420_second_countdown_the_state_says_what_the_board_shows(rink):
    r = rink(20)
    s = adopted(r)
    assert s["pregame"]["auto"]["shows_start_at"] == int(T.timestamp() * 1000) - 60_000
    assert r.pg["auto"]["board"] == "05:00"
    r.to(T - timedelta(minutes=12))
    assert (r.pg["auto"]["board"], r.pg["countdown"]["display"]) == ("19:18", "12:00")
    r.to(T - timedelta(seconds=50))
    assert (r.pg["auto"]["board"], r.pg["countdown"]["display"]) == ("00:00", "00:50")


# ---- AC6: restart ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kill", [True, False])
@pytest.mark.parametrize(("before", "phase", "display"), [(29, "warmup", "13:50"), (10, "start", "09:50")])
def test_420_ac6_a_restart_resumes_the_right_countdown(rink, kill, before, phase, display):
    r = rink(before)
    adopted(r)
    r.run(3)
    r.restart(took=7, kill=kill)
    s = r.client.get("/api/state").json()
    assert (s["pregame"]["auto"]["phase"], s["pregame"]["countdown"]["display"]) == (phase, display)
    assert s["preset"] == "DEB_SENIOR" and s["guest"]["name"] == "Musterstadt" and s["pristine"]
    assert r.shown() == (protocol.encode_time(830) if phase == "warmup" else tod(r.wall), LIT)
    assert r.client.get("/api/game/saved").json() is None, "no card that offers to resume the game on the board"


def test_420_ac6_after_a_power_cut_it_waits_for_the_time(rink):
    """The Pi has no battery clock: nothing comes back before the time of day is right, then it does by itself."""
    r = rink(25)
    adopted(r)
    r.run(3)
    r.synced = False
    r.restart(took=60)
    assert r.pg["auto"] is None
    r.synced = True
    assert r.app.state.resume_sequence() is True
    r.e.step()
    assert r.pg["auto"]["phase"] == "warmup"


def test_420_ac6_a_game_the_operator_left_never_comes_back(rink):
    """Another mode, "Neues Spiel", Eisdisco or "Spiel beginnen" ended the sequence: a restart does not bring it back."""
    for path, body in (("/api/preset", {"key": "DEB_U13"}), ("/api/reset", None),
                       ("/api/disco", {"active": True, "kind": "free"}), ("/api/practice/start", None),
                       ("/api/pregame/begin", None)):
        r = rink(40)
        adopted(r)
        r.run(3)
        assert json.loads((r.data / "data" / "warmup.json").read_text())["pregame"]["auto"]
        r.post(path, body)
        r.run(3)
        r.restart()
        assert r.pg["auto"] is None, path
        assert not any((r.data / "data" / f).exists() for f in ("game.json", "warmup.json")), path
        r.stop()


def test_420_ac6_a_stopped_game_waits_and_an_old_one_is_dropped(rink):
    r = rink(40)
    adopted(r)
    r.run(3)
    r.restart(took=40 * 60 + 5 * 3600)                                      # the next start is hours after the game
    assert r.pg["auto"] is None and r.shown() == (tod(r.wall), DARK)


# ---- AC7: as today --------------------------------------------------------------------------------------------------
def test_420_ac7_without_a_planned_start_the_manual_countdown_with_its_horn(rink):
    r = rink(20, NO_START)
    s = adopted(r, NO_START)
    assert s["pregame"]["auto"] is None and s["prestart"]["faceoff_at"] is None
    r.run(60)
    assert r.shown() == (tod(r.wall), DARK)
    r.post("/api/pregame", {"minutes": 1})                                  # an old client still says minutes
    r.post("/api/pregame/start")
    r.run(61)
    assert r.horns() == [AUTO_HORN] and r.pg["countdown"]["state"] == "done"
    assert r.shown()[0] == START_UP


# ---- AC8: the time ----------------------------------------------------------------------------------------------------
def test_420_ac8_the_countdown_takes_seconds_standing_and_running(rink):
    r = rink(60)
    s = r.post("/api/pregame", {"mode": "countdown", "seconds": 95})
    assert (s["pregame"]["countdown"]["display"], s["pregame"]["countdown"]["state"], s["pregame"]["minutes"]) == ("01:35", "ready", 2)
    r.post("/api/pregame/start")
    r.run(5)
    s = r.post("/api/pregame", {"seconds": 3600})                           # it runs on from the new time
    assert (s["pregame"]["countdown"]["display"], s["pregame"]["countdown"]["state"]) == ("60:00", "running")
    r.run(5)
    assert r.pg["countdown"]["display"] == "59:55"
    r.post("/api/pregame/pause")
    s = r.post("/api/pregame", {"seconds": 1})
    assert s["pregame"]["countdown"]["display"] == "00:01"
    for bad in ({"seconds": 0}, {"seconds": 3601}, {"seconds": 1.5}, {"seconds": "60"}, {"seconds": 60, "minutes": 1}):
        r.post("/api/pregame", bad, 422)
    r.post("/api/pregame/start")
    r.run(2)
    assert r.horns() == [AUTO_HORN]
    r.run(3)
    r.restart()                                                             # a time under a minute survives a save
    assert json.loads((r.data / "data" / "game.json").read_text())["pregame"]["length"] == 1


# ---- AC9: the operator changes it ---------------------------------------------------------------------------------------
def test_420_ac9_a_new_time_in_the_warm_up_moves_the_horn_and_the_planned_start(rink):
    r = rink(20)
    adopted(r)                                                              # 5:00 left
    s = r.post("/api/pregame", {"seconds": 12 * 60})
    assert s["pregame"]["countdown"]["display"] == "12:00"
    assert s["prestart"]["faceoff_at"] == int((T + timedelta(minutes=7)).timestamp() * 1000)
    s = r.post("/api/pregame", {"seconds": 20 * 60})                        # longer than 15 minutes: the warm-up stays open
    assert (s["pregame"]["auto"]["phase"], s["pregame"]["countdown"]["display"]) == ("warmup", "20:00")
    r.run(20 * 60 - 1)
    assert r.horns() == []
    r.run(2)
    assert r.horns() == [LONG_HORN] and r.pg["countdown"]["display"] == "14:59"


def test_420_ac9_a_new_time_after_the_horn_moves_only_the_planned_start(rink):
    r = rink(15.1)
    adopted(r)
    r.run(10)
    assert r.horns() == [LONG_HORN]
    s = r.post("/api/pregame", {"seconds": 25 * 60})
    assert (s["pregame"]["auto"]["phase"], s["pregame"]["countdown"]["display"]) == ("start", "25:00")
    moved = s["prestart"]["faceoff_at"]
    assert moved == int((r.wall + timedelta(minutes=25)).timestamp() * 1000)
    r.run(3)
    r.restart(took=5)                                                       # the moved start survives the restart
    assert r.pg["auto"]["start_at"] == moved and r.pg["countdown"]["display"] == "24:52"
    r.run(25 * 60)
    assert r.pg["auto"]["phase"] == "over" and r.horns() == [LONG_HORN] and r.shown()[0] == START_UP
    s = r.post("/api/pregame", {"seconds": 120})                            # on 0:00 the game still begins late
    assert (s["pregame"]["auto"]["phase"], s["pregame"]["countdown"]["display"]) == ("start", "02:00")


@pytest.mark.parametrize("how", ["pause", "reset", "clock"])
@pytest.mark.parametrize("before", [40, 20, 5])
def test_420_ac9_pause_reset_and_time_of_day_stop_the_sequence(rink, how, before):
    r = rink(before)
    adopted(r)
    r.run(3)
    s = (r.post("/api/pregame", {"mode": "clock"}) if how == "clock" else r.post("/api/pregame/" + how))
    pg = s["pregame"]
    assert pg["auto"] is None and s["prestart"]["faceoff_at"] == int(T.timestamp() * 1000)     # the panel says it is off
    if before == 40 or how == "clock":
        assert (pg["mode"], pg["countdown"]["state"]) == ("clock", "ready")
    elif how == "reset":
        assert (pg["mode"], pg["countdown"]["state"], pg["countdown"]["display"]) == ("countdown", "ready", "20:00")
    else:
        assert (pg["mode"], pg["countdown"]["state"]) == ("countdown", "paused")
        assert pg["countdown"]["display"] == "04:57"
    r.run((before + 1) * 60, dt=1)
    assert r.horns() == []
    if how == "pause" and before != 40:                                     # it goes on as the manual countdown, with its horn
        r.post("/api/pregame/start")
        r.run(5 * 60)
        assert r.horns() == [AUTO_HORN]
        assert r.post("/api/pregame/reset")["pregame"]["countdown"]["display"] == "20:00"        # the operator's own length


def test_420_ac9_a_paused_countdown_keeps_its_time_over_a_restart(rink):
    """Also when it is longer than the operator's own length."""
    r = rink(40)
    r.post("/api/pregame", {"seconds": 300})
    adopted(r)
    r.to(T - timedelta(minutes=22))
    r.post("/api/pregame/pause")
    r.run(3)
    r.restart()
    r.post("/api/game/restore")
    cd = r.pg["countdown"]
    assert (cd["state"], cd["display"]) == ("paused", "07:00")
    assert r.post("/api/pregame/reset")["pregame"]["countdown"]["display"] == "05:00"


def test_420_ac9_taking_the_entry_again_switches_the_sequence_on_again(rink):
    r = rink(40)
    adopted(r)
    r_same = r.adopt()
    assert r_same.status_code == 409 and r_same.json()["detail"]["code"] == "same"
    r.post("/api/pregame", {"mode": "clock"})
    assert adopted(r)["pregame"]["auto"]["phase"] == "before"


def test_420_a_changed_entry_is_taken_over_again_also_while_the_warm_up_runs(rink):
    r = rink(20, TITLE, LATER, NO_START)
    adopted(r)
    r.run(5)
    s = adopted(r, LATER)
    assert s["prestart"]["faceoff_at"] == int((T + timedelta(minutes=30)).timestamp() * 1000)
    assert s["pregame"]["auto"]["phase"] == "before"
    s = adopted(r, NO_START)                                                # no planned start any more
    assert s["pregame"]["auto"] is None and s["prestart"]["faceoff_at"] is None
    r.run(60)
    assert r.horns() == []


def test_420_a_countdown_by_hand_before_the_warm_up_replaces_it(rink):
    r = rink(40)
    adopted(r)
    s = r.post("/api/pregame", {"mode": "countdown"})
    assert s["pregame"]["auto"] is None and s["pregame"]["countdown"]["state"] == "ready"
    adopted(r)
    s = r.post("/api/pregame/start")
    assert s["pregame"]["auto"] is None and s["pregame"]["countdown"]["state"] == "running"


# ---- the other modes --------------------------------------------------------------------------------------------------
def test_420_the_warm_up_is_a_game_on_the_board_and_the_wait_before_it_is_not(rink):
    """As with the manual countdown: an update, a practice or a trainer phone never takes the board away under a countdown."""
    r = rink(31)
    adopted(r)
    assert not r.e.game_on_board() and not r.e.game_blocks_update()
    r.run(120)
    assert r.e.game_on_board() and r.e.game_blocks_update()
    assert r.client.post("/api/practice/start").json()["detail"]["code"] == "game_running"


def test_420_light_and_music_rules_look_at_the_pregame_as_before(rink):
    r = rink(20)
    adopted(r)
    s = r.client.get("/api/state").json()
    assert auto_block({**default_settings(), "auto": True}, s) == "pregame"
    r.to(T + timedelta(minutes=1), dt=1)
    assert auto_block({**default_settings(), "auto": True}, r.client.get("/api/state").json()) == "pregame"


def test_420_several_fields_the_time_runs_and_the_score_stays_dark(rink):
    r = rink(20)
    adopted(r)
    r.b.game_events_locked = lambda: True
    r.run(1)
    assert r.shown() == (protocol.encode_time(299), DARK)
    r.run(5 * 60)
    assert r.horns() == [LONG_HORN] and r.shown() == (tod(r.wall), DARK)


def test_420_god_mode_hides_it_and_gives_the_board_back_in_the_right_phase(rink):
    r = rink(16)
    adopted(r)
    r.e.god_play(godmode.Still(godmode.Frame((None,) * len(godmode.DIGIT_KEYS), (False,) * len(godmode.LAMP_KEYS))), {})
    r.run(120)
    r.e.god_stop()
    r.run(1)
    assert r.shown() == (tod(r.wall), LIT) and r.horns() == []


# ---- the pure functions -------------------------------------------------------------------------------------------------
def test_420_plan_phases_and_saves():
    p = warmup.plan(10_000)
    assert p == warmup.Plan(8200, 9100, 10_000)
    assert [warmup.phase(p, t) for t in (8199.9, 8200, 9099.9, 9100, 9999.9, 10_000, None)] == [
        "before", "warmup", "warmup", "start", "start", "over", None]
    assert [warmup.left(p, t) for t in (0, 8200, 9100, 10_000, 20_000)] == [0, 900, 900, 0, 0]
    assert warmup.from_dict(json.loads(json.dumps(warmup.to_dict(p)))) == p
    for bad in (None, [], {}, {"opens": 1, "horn": 2}, {"opens": 3, "horn": 2, "start": 4}, {"opens": True, "horn": 2, "start": 3},
                {"opens": 1, "horn": float("nan"), "start": 3}, {"opens": "1", "horn": 2, "start": 3}, {"opens": 0, "horn": 2, "start": 3}):
        assert warmup.from_dict(bad) is None, bad
    assert warmup.retimed(p, 8000, 60) == p                                 # no countdown yet: nothing to set


# ---- AC10, AC11: the panel and the documents ----------------------------------------------------------------------------
def test_420_ac11_texts_in_both_languages_and_the_documents():
    de, en = (json.loads((WEB / "i18n" / f"{x}.json").read_text("utf-8")) for x in ("de", "en"))
    src = "".join((WEB / "panel" / x).read_text("utf-8") for x in ("pregame.js", "dialogs.js", "warmup-math.js"))
    keys = {k for k in re.findall(r"'(pre\.[A-Za-z.]+)'", src) if not k.endswith(".")}
    assert {"pre.warmup", "pre.toStart"} <= keys
    for lang in (de, en):
        assert not sorted(k for k in keys if k not in lang)
    assert "pre.minutes" not in de and "pre.minutes" not in en              # the stepper is gone
    for doc in ("API.md", "API.de.md", "SPEC.md"):
        text = (ROOT / "docs" / doc).read_text("utf-8")
        assert "/api/pregame" in text and "seconds" in text and "#420" in text, doc


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_420_ac8_ac10_the_panel_lines():
    out = subprocess.run(["node", str(Path(__file__).with_name("warmup_420_math_check.mjs"))], capture_output=True, text=True,
                         timeout=60, check=False)
    assert out.returncode == 0, out.stdout + out.stderr
