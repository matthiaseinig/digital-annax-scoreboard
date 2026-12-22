"""Idle clock: with no game running the main clock shows the time of day (HH:MM, Europe/Berlin)."""
import time
from datetime import datetime, timezone

from guard_answer import OperatorClient as TestClient

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.wallclock import WallClock, flag_known, flag_synced


class Fake:
    """Fake wall time in UTC (winter: Berlin is UTC+1) and a switchable sync state."""

    def __init__(self, h=18, m=45, s=0, synced=True):
        self.t = datetime(2026, 11, 22, h, m, s, tzinfo=timezone.utc)
        self.synced = synced

    def set(self, h, m, s=0):
        self.t = self.t.replace(hour=h, minute=m, second=s)

    def clock(self):
        return WallClock(now=lambda: self.t, synced=lambda: self.synced, ttl=0)


def wait_for(cond, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not cond():
        time.sleep(0.01)
    return cond()


def make(fake=None, **kw):
    fake = fake or Fake()
    t = MockTransport()
    t.tx_enabled = True
    e = Engine(t, Scoreboard(), auto_send=True, wallclock=fake.clock(), **kw)
    return e, t, fake


def time_sent(t):
    return [f for f in t.sent if f[:1] == b"a"]


def score_sent(t):
    return [f for f in t.sent if f[:1] == b"b"]


def settle(e, t, n):
    assert wait_for(lambda: len(time_sent(t)) >= n), time_sent(t)
    e.close()


# ---- telegram content -------------------------------------------------------------------------------------
def test_time_of_day_telegram_bytes():
    assert protocol.encode_time_of_day(19, 45) == b"a1945?=????001\x03"
    assert protocol.encode_time_of_day(9, 5) == b"a0905?=????001\x03"   # zero padded like a wall clock
    assert protocol.encode_time_of_day(0, 0)[1:5] == b"0000"


def test_blank_score_frame_bytes():
    blank = protocol.encode_score_blank()
    assert blank == b"b????????? \x03"                       # home, guest and period blank ("?" = 0x3F)
    assert blank == protocol.CLEAR[1]                      # the "b" telegram of the original clear (T1)
    assert len(blank) == len(protocol.encode_score(0, 0, 1))
    assert protocol.decode(blank).kind == "score"
    assert blank != protocol.encode_score(0, 0, 1)         # 0:0 shows zeros, blank shows nothing


def test_time_of_day_decodes_with_the_existing_decoder():
    tel = protocol.decode(protocol.encode_time_of_day(19, 45))
    assert tel.kind == "time"
    assert protocol.encode_time_of_day(19, 45)[11:14] == b"001"   # status 1: lamp off


def test_wallclock_converts_to_berlin_with_dst():
    winter = WallClock(now=lambda: datetime(2026, 11, 22, 18, 45, tzinfo=timezone.utc), synced=lambda: True, ttl=0)
    summer = WallClock(now=lambda: datetime(2026, 7, 22, 17, 45, tzinfo=timezone.utc), synced=lambda: True, ttl=0)
    assert winter.hhmm() == (19, 45)
    assert summer.hhmm() == (19, 45)


# ---- idle detection ---------------------------------------------------------------------------------------
def test_pristine_game_sends_the_time_of_day_and_a_dark_score():
    """Owner decision 2026-12-08 (replaces the 0:0 of d4e7f2e): no game, only the time of day; score and period dark."""
    e, t, _ = make()
    e.step()
    settle(e, t, 2)
    assert time_sent(t)[0] == protocol.encode_time_of_day(19, 45)
    assert score_sent(t) == [protocol.encode_score_blank()]
    assert protocol.encode_score(0, 0, 1) not in t.sent
    assert e._pen_frames(True) == tuple(protocol.encode_penalties(n, "", "") for n in ("home", "guest"))
    assert e.state()["idle_clock"] == {"active": True, "time": "19:45", "synced": True, "dark": False}


def test_idle_rule_on_the_board():
    e, _, _ = make()
    b = e.board
    assert e.idle_active()
    b.goal("home")
    assert not e.idle_active()
    b.reset()
    assert e.idle_active()                                  # reset to a new game: idle again
    b.set_period(2)
    assert not e.idle_active()


def test_final_result_is_not_idle_and_reset_after_final_is():
    e, _, _ = make()
    b = e.board
    b.end_game()
    assert b.phase == "final"
    assert not e.idle_active()                              # the result stays on the board
    b.reset()
    assert e.idle_active()


def test_clock_started_leaves_idle():
    e, _, _ = make()
    e.board.start_clock()
    assert not e.idle_active()


def test_penalty_entry_leaves_idle():
    e, _, _ = make()
    e.board.add_penalty("home", 2, 7)
    assert not e.idle_active()


def test_clock_set_to_a_display_value_leaves_idle():
    e, _, _ = make()
    e.board.set_clock_display(300)
    assert not e.idle_active()


# ---- 0:0 while idle, unchanged after --------------------------------------------------------------------
def test_leaving_idle_lights_the_score():
    e, t, _ = make()
    e.step()
    e.board.set_clock_display(1200)
    e.board.start_clock()
    e.step()
    assert wait_for(lambda: len(score_sent(t)) >= 2)
    e.close()
    assert score_sent(t) == [protocol.encode_score_blank(), protocol.encode_score(0, 0, 1)]   # dark, then 0:0 period 1


def test_spiel_beginnen_lights_the_score():
    e, t, _ = make()
    e.step()
    e.board.begin_game()
    e.step()
    assert wait_for(lambda: len(score_sent(t)) >= 2)
    e.close()
    assert score_sent(t) == [protocol.encode_score_blank(), protocol.encode_score(0, 0, 1)]


def test_goal_leaving_idle_sends_that_score():
    e, t, _ = make()
    e.step()
    e.board.goal("home")
    e.step()
    assert wait_for(lambda: len(score_sent(t)) >= 2)
    e.close()
    assert score_sent(t)[-1] == protocol.encode_score(1, 0, 1)


def test_reset_back_to_idle_darkens_the_score_again():
    e, t, _ = make()
    e.board.goal("home")
    e.step()
    e.board.reset()
    e.step()
    assert wait_for(lambda: len(score_sent(t)) >= 2)
    e.close()
    assert score_sent(t) == [protocol.encode_score(1, 0, 1), protocol.encode_score_blank()]


# ---- Tafel leeren keeps the board dark while idle ---------------------------------------------------------
def frames_ab(t):
    return [f for f in t.sent if f[:1] in (b"a", b"b")]


def test_clear_board_stays_dark_across_minute_changes_while_idle():
    e, t, fake = make()
    e.step()
    assert wait_for(lambda: len(frames_ab(t)) >= 3)
    e.clear_board()
    assert wait_for(lambda: t.sent[-2:] == protocol.CLEAR)
    n = len(t.sent)
    fake.set(18, 46)                                        # minute change
    e.step()
    fake.set(18, 47)
    e.step()
    time.sleep(0.2)
    e.close()
    assert t.sent[n:] == []                                 # nothing relights the board
    assert e.state()["idle_clock"]["dark"] is True


def test_game_state_change_relights_after_clear():
    e, t, fake = make()
    e.step()
    e.clear_board()
    fake.set(18, 46)
    e.step()
    e.board.goal("home")                                    # the game state changes: normal frames again
    e.step()
    assert wait_for(lambda: protocol.encode_score(1, 0, 1) in t.sent)
    e.close()
    assert e.state()["idle_clock"]["dark"] is False


def test_refresh_board_un_clears_and_shows_the_time():
    e, t, fake = make()
    e.step()
    e.clear_board()
    fake.set(18, 46)
    e.step()
    e.refresh_board()                                       # TX refresh / reset / mode select
    e.step()
    assert wait_for(lambda: protocol.encode_time_of_day(19, 46) in t.sent)
    assert wait_for(lambda: t.sent[-1] == protocol.encode_score_blank())   # the dark idle score after the clear telegram
    e.close()


def test_clear_board_outside_idle_is_unchanged():
    e, t, _ = make(Fake(synced=False))                      # not idle: today's behaviour
    e.step()
    assert wait_for(lambda: len(frames_ab(t)) >= 2)
    e.clear_board()
    assert wait_for(lambda: t.sent[-2:] == protocol.CLEAR)
    n = len(t.sent)
    e.step()
    time.sleep(0.2)
    e.close()
    assert [f for f in t.sent[n:] if f[:1] in (b"a", b"b") and f not in protocol.CLEAR] == []


# ---- cadence ----------------------------------------------------------------------------------------------
def test_minute_change_cadence_two_telegrams_per_minute():
    e, t, fake = make()
    for _ in range(5):                                      # 5 steps inside the same minute: one change only
        e.step()
    fake.set(18, 45, 59)
    e.step()
    fake.set(18, 46, 0)                                     # minute change: exactly one new frame
    e.step()
    e.step()
    assert wait_for(lambda: len(time_sent(t)) >= 4)
    e.close()
    frames = time_sent(t)
    assert frames[:2] == [protocol.encode_time_of_day(19, 45)] * 2
    assert frames[2:] == [protocol.encode_time_of_day(19, 46)] * 2
    assert len(frames) == 4                                 # 2 telegrams per minute, none in between


def test_hour_rollover_and_midnight():
    e, t, fake = make()
    fake.set(22, 59)                                        # 23:59 Berlin
    e.step()
    fake.set(23, 0)                                         # 00:00 Berlin
    e.step()
    assert wait_for(lambda: len(time_sent(t)) >= 4)
    e.close()
    assert [f[1:5] for f in time_sent(t)[::2]] == [b"2359", b"0000"]


# ---- leaving idle ------------------------------------------------------------------------------------------
def test_game_start_shows_game_time_again():
    e, t, _ = make()
    e.step()
    e.board.set_clock_display(1200)
    e.board.start_clock()
    e.step()
    assert wait_for(lambda: len(time_sent(t)) >= 3)
    e.close()
    assert time_sent(t)[-1] != protocol.encode_time_of_day(19, 45)
    assert not e.state()["idle_clock"]["active"]


def test_score_entry_replaces_the_time_with_game_time():
    e, t, _ = make()
    e.step()
    e.board.goal("home")
    e.step()
    assert wait_for(lambda: len(time_sent(t)) >= 3)
    e.close()
    last = time_sent(t)[-1]
    assert last == protocol.encode_time_stopped(0, 0)       # stopped 00:00, as before this feature


def test_no_horn_and_no_penalty_traffic_while_idle():
    e, t, _ = make()
    for _ in range(3):
        e.step()
    time.sleep(0.2)
    e.close()
    assert protocol.AUTO_HORN not in t.sent
    assert not [f for f in t.sent if f[:1] in (b"e", b"f")]


# ---- setting off / unsynchronised clock --------------------------------------------------------------------
def test_setting_off_shows_zero_and_a_dark_score():
    """"Uhrzeit anzeigen" off: the clock digits read 0:00 as before; no game runs, so the score is dark (2026-12-08)."""
    e, t, _ = make()
    e.idle_clock = False
    e.step()
    settle(e, t, 1)
    assert time_sent(t)[0] == protocol.encode_time_stopped(0, 0)
    assert e.state()["idle_clock"]["active"] is False
    assert score_sent(t) == [protocol.encode_score_blank()]


def test_without_the_time_of_day_the_score_lights_when_the_game_begins():
    for setting_off, synced in ((True, True), (False, False)):
        e, t, _ = make(Fake(synced=synced))
        e.idle_clock = not setting_off
        e.step()
        e.board.begin_game()
        e.step()
        assert wait_for(lambda: len(score_sent(t)) >= 2)
        e.close()
        assert score_sent(t) == [protocol.encode_score_blank(), protocol.encode_score(0, 0, 1)]
        assert time_sent(t)[-1] == protocol.encode_time_stopped(0, 0)


def test_unsynchronised_clock_falls_back_to_zero_with_a_dark_score():
    """No time of day to show: the clock digits read 0:00 as before, score, period and penalties stay dark (owner
    decision 2026-12-08: dark whenever no game runs)."""
    e, t, _ = make(Fake(synced=False))
    assert not e.idle_active() and e.no_game()
    e.step()
    settle(e, t, 1)
    assert score_sent(t) == [protocol.encode_score_blank()]
    assert e._pen_frames(True) == tuple(protocol.encode_penalties(n, "", "") for n in ("home", "guest"))
    assert time_sent(t)[0] == protocol.encode_time_stopped(0, 0)
    assert e.state()["idle_clock"] == {"active": False, "time": None, "synced": False, "dark": False}


def test_sync_recovering_switches_to_the_time():
    e, t, fake = make(Fake(synced=False))
    e.step()
    fake.synced = True
    e.step()
    assert wait_for(lambda: any(f == protocol.encode_time_of_day(19, 45) for f in t.sent))
    e.close()


def test_flag_synced_checks_flag_file_and_year(tmp_path):
    flag = tmp_path / "synchronized"
    ok = datetime(2026, 11, 22, tzinfo=timezone.utc)
    old = datetime(2024, 1, 1, tzinfo=timezone.utc)
    assert not flag_synced(ok, flag)                         # flag absent
    flag.write_text("")
    assert flag_synced(ok, flag)
    assert not flag_synced(old, flag)                        # year < 2025: the Pi has no RTC


def test_sync_result_is_cached_for_the_ttl():
    calls = []
    now = [0.0]
    wc = WallClock(now=lambda: datetime(2026, 11, 22, 18, 45, tzinfo=timezone.utc),
                   synced=lambda: calls.append(1) or True, ttl=30, mono=lambda: now[0])
    for _ in range(100):
        wc.hhmm()
    assert len(calls) == 1
    now[0] = 31
    wc.hhmm()
    assert len(calls) == 2


# ---- server: setting and health hint -----------------------------------------------------------------------
def app(fake=None, data_dir=None):
    fake = fake or Fake()
    e = Engine(MockTransport(), Scoreboard(), auto_send=False, wallclock=fake.clock())
    return e, TestClient(create_app(e, "captures", data_dir=data_dir, trusted_hosts={"testclient"})), fake


def unlock(c):
    c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()


def test_setting_defaults_on_and_persists(tmp_path):
    e, c, _ = app(data_dir=tmp_path)
    with c:
        unlock(c)
        assert c.get("/api/config").json()["idle_clock"] is True
        assert e.idle_clock is True
        assert c.post("/api/config", json={"idle_clock": False}).json()["idle_clock"] is False
        assert e.idle_clock is False
    e2, c2, _ = app(data_dir=tmp_path)                       # restart: persisted with the other settings
    with c2:
        assert e2.idle_clock is False
        unlock(c2)
        assert c2.get("/api/config").json()["idle_clock"] is False


def test_setting_needs_admin():
    _, c, _ = app()
    with c:
        assert c.post("/api/config", json={"idle_clock": False}).status_code == 401


def test_health_reports_clock_sync():
    _, c, fake = app()
    with c:
        unlock(c)
        assert c.get("/api/system/health").json()["clock_synced"] is True
        fake.synced = False
        assert c.get("/api/system/health").json()["clock_synced"] is False


def test_health_clock_synced_is_null_without_a_time_source():
    e = Engine(MockTransport(), Scoreboard(), auto_send=False,
               wallclock=WallClock(now=lambda: datetime(2026, 11, 22, 18, 45, tzinfo=timezone.utc),
                                   synced=lambda: False, known=lambda: False, ttl=0))
    c = TestClient(create_app(e, "captures", trusted_hosts={"testclient"}))
    with c:
        unlock(c)
        h = c.get("/api/system/health").json()
        assert h["clock_synced"] is None                    # unknown is not "not synced"
        assert h["idle_clock"] is True


def test_health_reports_the_idle_setting_for_the_panel_warning():
    _, c, _ = app(Fake(synced=False))
    with c:
        unlock(c)
        assert c.get("/api/system/health").json()["clock_synced"] is False
        assert c.get("/api/system/health").json()["idle_clock"] is True
        c.post("/api/config", json={"idle_clock": False}).raise_for_status()
        assert c.get("/api/system/health").json()["idle_clock"] is False


def test_default_wallclock_reads_the_host_only_through_the_patched_functions():
    wc = WallClock()                                        # conftest: never synced, no time source
    assert wc.synced() is False and wc.sync_state() is None and wc.hhmm() is None


def test_sync_state_tri_state(tmp_path):
    now = lambda: datetime(2026, 11, 22, 18, 45, tzinfo=timezone.utc)
    assert WallClock(now=now, synced=lambda: True, known=lambda: True, ttl=0).sync_state() is True
    assert WallClock(now=now, synced=lambda: False, known=lambda: True, ttl=0).sync_state() is False
    assert WallClock(now=now, synced=lambda: False, known=lambda: False, ttl=0).sync_state() is None
    assert WallClock(now=now, synced=lambda: True, ttl=0).sync_state() is True      # injected source: known


def test_flag_known_is_the_timesyncd_directory(tmp_path):
    assert not flag_known(tmp_path / "timesync" / "synchronized")
    (tmp_path / "timesync").mkdir()
    assert flag_known(tmp_path / "timesync" / "synchronized")


# ---- start page: the horn works without a game ---------------------------------------------------------------
def test_manual_horn_while_pristine_and_idle_reaches_the_wire():
    t = MockTransport()
    t.tx_enabled = True
    e = Engine(t, Scoreboard(), auto_send=True, wallclock=Fake().clock())
    c = TestClient(create_app(e, "captures", trusted_hosts={"testclient"}))
    with c:
        assert e.board.is_pristine() and e.idle_active()
        c.post("/api/horn", json={"pattern": "short"}).raise_for_status()
        assert wait_for(lambda: any(f[:1] == b"f" for f in t.sent))
    assert e.board.is_pristine()                            # the horn is no game change: the clock stays


# ---- Eisdisco mode --------------------------------------------------------------------------------------------
def test_disco_shows_the_time_whatever_the_game_state_and_the_setting():
    e, t, _fake = make()
    e.idle_clock = False
    e.board.home.score = 3
    assert e.idle_hhmm() is None
    e.disco = True
    assert e.idle_hhmm() == (19, 45) and e.state()["disco"] == {"active": True, "kind": "disco"}
    e.step()
    assert wait_for(lambda: time_sent(t) and score_sent(t))
    e.close()
    assert time_sent(t)[-1] == protocol.encode_time_of_day(19, 45)
    assert score_sent(t)[-1] == protocol.encode_score_blank()


def test_disco_needs_a_synchronised_clock_and_sends_no_penalties():
    e, _t, fake = make()
    e.disco = True
    fake.synced = False
    assert e.idle_hhmm() is None
    assert e._pen_frames() == tuple(protocol.encode_penalties(n, "", "") for n in ("home", "guest"))
    e.close()


def test_disco_api_enters_resets_and_leaves(tmp_path):
    fake = Fake()
    eng = Engine(MockTransport(), Scoreboard(), wallclock=fake.clock())
    c = TestClient(create_app(eng, "captures"), client=("127.0.0.1", 5000))
    eng.board.home.score = 2
    s = c.post("/api/disco", json={"active": True}).json()
    assert s["disco"]["active"] is True and s["home"]["score"] == 0 and s["idle_clock"]["active"] is True
    assert c.post("/api/disco", json={}).status_code == 422
    s = c.post("/api/disco", json={"active": False}).json()
    assert s["disco"]["active"] is False and s["idle_clock"]["active"] is True     # back to the idle time of day
    c.post("/api/disco", json={"active": True})
    c.post("/api/preset", json={"key": "DEB_SENIOR"})
    assert eng.disco is False                                                     # a game mode leaves Eisdisco
    c.post("/api/disco", json={"active": True})
    c.post("/api/reset")
    assert eng.disco is False
    viewer = TestClient(create_app(eng, "captures"), client=("192.168.9.9", 5000))
    assert viewer.post("/api/disco", json={"active": True}).status_code == 401


# ---- Freier Lauf: the Eisdisco mechanism with kind "free" (public skating, no music show, no light) ----------------
def test_free_skate_shows_the_time_and_the_snapshot_tells_it_from_eisdisco():
    e, t, _fake = make()
    e.idle_clock = False
    e.board.home.score = 3
    assert e.state()["disco"] == {"active": False, "kind": None}
    e.disco, e.disco_kind = True, "free"
    s = e.state()["disco"]
    assert s == {"active": True, "kind": "free"}                       # the flag stays true: lights and locks key on it
    assert e.idle_hhmm() == (19, 45)
    e.step()
    assert wait_for(lambda: time_sent(t) and score_sent(t))
    e.close()
    assert time_sent(t)[-1] == protocol.encode_time_of_day(19, 45)
    assert score_sent(t)[-1] == protocol.encode_score_blank()
    assert e._pen_frames() == tuple(protocol.encode_penalties(n, "", "") for n in ("home", "guest"))


def test_free_skate_api_enters_switches_and_exits_to_idle():
    fake = Fake()
    eng = Engine(MockTransport(), Scoreboard(), wallclock=fake.clock())
    c = TestClient(create_app(eng, "captures"), client=("127.0.0.1", 5000))
    eng.board.home.score = 2
    s = c.post("/api/disco", json={"active": True, "kind": "free"}).json()
    assert s["disco"] == {"active": True, "kind": "free"} and s["home"]["score"] == 0 and s["idle_clock"]["active"] is True
    assert c.post("/api/disco", json={"active": True, "kind": "nonsense"}).status_code == 422
    assert c.post("/api/disco", json={"active": True}).json()["disco"]["kind"] == "disco"    # default kind: Eisdisco, switched
    assert c.post("/api/disco", json={"active": True, "kind": "free"}).json()["disco"] == {"active": True, "kind": "free"}
    s = c.post("/api/disco", json={"active": False}).json()
    assert s["disco"] == {"active": False, "kind": None} and s["idle_clock"]["active"] is True   # back to idle
    c.post("/api/disco", json={"active": True, "kind": "free"})
    c.post("/api/preset", json={"key": "DEB_SENIOR"})
    assert eng.disco is False and eng.disco_kind == "disco"                                    # a game mode leaves it
    c.post("/api/disco", json={"active": True, "kind": "free"})
    c.post("/api/reset")
    assert eng.disco is False
    assert c.post("/api/disco", json={"active": False}).json()["disco"]["kind"] is None
    c.post("/api/disco", json={"active": True})
    assert eng.disco_kind == "disco"                                                           # kind does not stick over a leave


def test_god_mode_and_an_effect_hand_back_the_dark_idle_score():
    """Owner decision 2026-12-08: what takes the board over (Gott-Modus, an effect; the test mode and the line test end
    with the same refresh_board) gives it back to the dark idle score, never to 0:0."""
    from stadionuhr import godmode
    e, t, _ = make()
    e.step()
    e.god_play_template(godmode.builtin_template("all8"), {"kind": "template", "id": "all8"})
    e.step()
    assert wait_for(lambda: score_sent(t) and score_sent(t)[-1] != protocol.encode_score_blank())
    e.god_stop()
    e.step()
    assert wait_for(lambda: score_sent(t)[-1] == protocol.encode_score_blank())
    e.effects.play("blink")
    e.step()
    e.effects.stop()
    e.step()
    assert wait_for(lambda: score_sent(t)[-1] == protocol.encode_score_blank())
    e.refresh_board()                      # the end of the test mode and of a line test
    e.step()
    assert wait_for(lambda: score_sent(t)[-1] == protocol.encode_score_blank())
    e.close()
    assert protocol.encode_score(0, 0, 1) not in t.sent
