"""Gott-Modus (hidden admin mode): free digits on the board, templates, animations, safety (docs/SPEC.md 4.10).

Golden bytes follow docs/PROTOCOL.md: time "a" (running layout lamp off / stop layout lamp on), score "b", XD "g"/"h".
"""
import itertools
import json
import threading
import time

import pytest
from guard_answer import OperatorClient as TestClient

from stadionuhr import engine as engine_mod
from stadionuhr import godmode, protocol
from stadionuhr.engine import Engine, Offer
from stadionuhr.remote.commands import CommandError, Dispatcher
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import Transport
from stadionuhr.wallclock import WallClock

ETX = b"\x03"
DIGITS = set(b"0123456789?")


class StrictBoard(Transport):
    """As strict as the real line plus board: refuses any send while TX is off (SerialTransport raises), and checks
    every telegram the way the board reads it (ETX, length per header, digit positions only 0..9 or "?")."""

    loops_back = False

    def __init__(self, tx=True, clock=time.monotonic):
        super().__init__()
        self._tx = tx
        self.clock = clock
        self.sent: list[tuple[float, bytes]] = []
        self.violations: list[bytes] = []
        self.lock = threading.Lock()

    @property
    def tx_enabled(self):
        return self._tx

    @tx_enabled.setter
    def tx_enabled(self, on):
        self._tx = on

    def send(self, data):
        if not self._tx:
            self.violations.append(data)     # the TX thread swallows the error: the test checks this list
            raise AssertionError(f"sent while TX is off: {data!r}")
        assert data.endswith(ETX), data
        head = data[:1]
        if data in protocol.encode_clear():      # T1 "Tafel leeren": captured telegrams with blank digits
            pass
        elif head == b"a":
            assert len(data) == 15 and all(c in DIGITS for c in data[1:5]), data
            assert data[11:14] in (b"001", b"002"), data
        elif head == b"b":
            assert len(data) == 12 and all(c in DIGITS for c in data[1:8]), data
        elif head in (b"g", b"h"):
            assert len(data) == 12 and all(c in DIGITS for c in data[5:7] + data[9:11]), data
            assert all(c in b"=?" for c in data[1:3]), data
        elif data not in (b"e\x03",) and set(data) != {0x66, 0x03}:
            raise AssertionError(f"unexpected telegram {data!r}")
        with self.lock:
            self.sent.append((self.clock(), data))

    def frames(self, head=None):
        with self.lock:
            return [d for _, d in self.sent if head is None or d[:1] == head]


def frame(digits=None, lamps=None):
    return godmode.parse_frame({"digits": digits or {}, "lamps": lamps or {}})


# ---- protocol encoders (free digits) ------------------------------------------------------------------------
def test_free_time_telegram_lamp_off_is_the_running_layout():
    assert protocol.encode_time_digits([1, 2, 3, 4]) == b"a1234?=????001\x03"
    assert protocol.encode_time_digits([None, 5, 3, 5]) == protocol.encode_time(335)   # same bytes as the clock


def test_free_time_telegram_lamp_on_is_the_stop_layout_with_blank_tenths():
    assert protocol.encode_time_digits([8, 8, 8, 8], lamp=True) == b"a8888=?????002\x03"
    # identical to the captured timeout layout without markers (a?026=?8???102 with the home marker)
    assert protocol.encode_time_digits([None, 0, 2, 6], lamp=True) == protocol.encode_timeout(26, False, False)


def test_free_score_and_penalty_telegrams():
    assert protocol.encode_score_digits(8, 8, 8, 8, 8) == b"b?88?888?? \x03"
    assert protocol.encode_score_digits(None, 1, 1, None, 1) == protocol.encode_score(1, 1, 1)
    assert protocol.encode_score_digits(1, 2, 1, 0, 1) == protocol.encode_score(12, 10, 1)
    assert protocol.encode_penalty_digits("home", (8, 8), (8, 8), True, True) == b"g==??88??88\x03"
    assert protocol.encode_penalty_digits("guest", (5, 6), (None, 5), True, True) == protocol.encode_penalties(
        "guest", "56", "5", True, True)
    with pytest.raises(protocol.ProtocolError):
        protocol.encode_time_digits([1, 2, 3])
    with pytest.raises(protocol.ProtocolError):
        protocol.encode_score_digits(10, 0, 0, 0, 0)


# ---- template validation --------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [10, -1, "5", True, 1.5, "?", [1]])
def test_digit_values_are_only_0_to_9_or_blank(bad):
    with pytest.raises(godmode.GodError):
        frame({"m10": bad})


def test_unknown_positions_and_lamps_are_refused():
    with pytest.raises(godmode.GodError):
        frame({"hundreds": 1})
    with pytest.raises(godmode.GodError):
        frame(lamps={"horn": True})
    with pytest.raises(godmode.GodError):
        frame(lamps={"clock": 1})
    with pytest.raises(godmode.GodError):
        godmode.parse_frame({"digits": {}, "extra": 1})
    with pytest.raises(godmode.GodError):
        godmode.parse_frame([1, 2])


def test_missing_positions_are_blank_and_lamps_off():
    f = frame({"s1": 7})
    d = f.to_dict()
    assert d["digits"]["s1"] == 7 and d["digits"]["m10"] is None and set(d["digits"]) == set(godmode.DIGIT_KEYS)
    assert d["lamps"] == {k: False for k in godmode.LAMP_KEYS}
    assert godmode.parse_frame(d) == f   # round trip


def test_store_bounds_name_count_and_file_size(tmp_path):
    store = godmode.TemplateStore(tmp_path)
    with pytest.raises(godmode.GodError):
        store.save("", frame())
    with pytest.raises(godmode.GodError):
        store.save("x" * (godmode.NAME_MAX + 1), frame())
    with pytest.raises(godmode.GodError):
        store.save("bad\nname", frame())
    for i in range(godmode.MAX_TEMPLATES):
        store.save(f"T{i}", frame({"s1": i % 10}))
    with pytest.raises(godmode.GodError):
        store.save("one too many", frame())
    store.save("T3", frame({"s1": 9}))          # replacing by name is not a new template
    assert len(store.list()) == godmode.MAX_TEMPLATES
    assert (tmp_path / godmode.STORE_FILE).stat().st_size <= godmode.STORE_MAX_BYTES
    again = godmode.TemplateStore(tmp_path)    # persisted, re-validated on load
    assert [t["name"] for t in again.list()] == [t["name"] for t in store.list()]
    assert again.get(store.find("T3")["id"])["frame"]["digits"]["s1"] == 9


def test_store_survives_a_corrupt_or_oversized_file(tmp_path):
    p = tmp_path / godmode.STORE_FILE
    p.write_text(json.dumps({"version": 1, "templates": [
        {"id": "u1", "name": "ok", "frame": {"digits": {"s1": 1}, "lamps": {}}},
        {"id": "u2", "name": "bad", "frame": {"digits": {"s1": "A"}, "lamps": {}}}]}))
    assert [t["name"] for t in godmode.TemplateStore(tmp_path).list()] == ["ok"]
    p.write_text("{not json")
    assert godmode.TemplateStore(tmp_path).list() == []
    p.write_text(" " * (godmode.STORE_MAX_BYTES + 1))
    assert godmode.TemplateStore(tmp_path).list() == []


# ---- predefined templates: golden bytes -----------------------------------------------------------------------
def tel(f):
    return godmode.encode_frame(f)


def test_builtin_all_eight_golden_bytes():
    t = godmode.builtin_template("all8")
    assert tel(t) == {"xp": [b"a8888=?????002\x03", b"b?88?888?? \x03"],
                      "xd": [b"g==??88??88\x03", b"h==??88??88\x03"]}


def test_builtin_all_zero_and_dark_golden_bytes():
    assert tel(godmode.builtin_template("all0")) == {"xp": [b"a0000?=????001\x03", b"b?00?000?? \x03"],
                                                    "xd": [b"g????00??00\x03", b"h????00??00\x03"]}
    assert tel(godmode.builtin_template("dark")) == {"xp": [b"a?????=????001\x03", b"b????????? \x03"],
                                                    "xd": [b"g??????????\x03", b"h??????????\x03"]}


def test_builtin_sweep_year_and_symmetric_golden_bytes():
    # reading order (docs/SPEC.md 2.1 layout): clock, penalty row 1 home and guest, row 2 home, score home, period,
    # score guest, row 2 guest
    assert tel(godmode.builtin_template("sweep")) == {"xp": [b"a1234?=????001\x03", b"b?12?453?? \x03"],
                                                     "xd": [b"g????56??90\x03", b"h????78??67\x03"]}
    assert tel(godmode.builtin_template("year")) == {"xp": [b"a2026?=????001\x03", b"b????????? \x03"],
                                                    "xd": [b"g??????????\x03", b"h??????????\x03"]}
    sym = godmode.builtin_template("mirror")
    assert tel(sym) == {"xp": [b"a3443?=????001\x03", b"b?12?215?? \x03"],
                        "xd": [b"g????67??89\x03", b"h????76??98\x03"]}
    frame_ = godmode.builtin_template("frame")
    assert tel(frame_)["xp"] == [b"a0880=?????002\x03", b"b?80?080?? \x03"]


def test_builtin_current_time_follows_the_wall_clock():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    now = {"t": datetime(2026, 11, 22, 19, 45, tzinfo=ZoneInfo("Europe/Berlin"))}
    wc = WallClock(now=lambda: now["t"], synced=lambda: True)
    src = godmode.builtin_source("now", wallclock=wc)
    assert tel(src.frame_at(0.0))["xp"][0] == protocol.encode_time_of_day(19, 45)
    now["t"] = datetime(2026, 11, 22, 7, 5, tzinfo=ZoneInfo("Europe/Berlin"))
    assert tel(src.frame_at(100.0))["xp"][0] == b"a0705?=????001\x03"
    unsynced = godmode.builtin_source("now", wallclock=WallClock(now=lambda: now["t"], synced=lambda: False))
    assert tel(unsynced.frame_at(0.0))["xp"][0] == b"a?????=????001\x03"   # never a wrong time of day


def test_every_builtin_encodes_to_valid_telegrams():
    board = StrictBoard()
    for key in godmode.BUILTIN_TEMPLATES:
        for frames in tel(godmode.builtin_source(key).frame_at(0.0)).values():
            for f in frames:
                board.send(f)
    for key in godmode.ANIMATIONS:
        a = godmode.animation(key)
        assert a.frame_s >= godmode.MIN_FRAME_S and 2 <= len(a.frames) <= godmode.MAX_FRAMES
        for fr in a.frames:
            for frames in tel(fr).values():
                for f in frames:
                    board.send(f)


# ---- predefined animations ------------------------------------------------------------------------------------
def lit(f):
    return [k for k, v in zip(godmode.DIGIT_KEYS, f.digits) if v is not None]


def test_running_eight_visits_every_position_once_in_reading_order():
    a = godmode.animation("run8")
    assert a.loop and len(a.frames) == len(godmode.DIGIT_KEYS)
    assert [lit(f) for f in a.frames] == [[k] for k in godmode.READING_ORDER]
    assert all(v in (8, None) for f in a.frames for v in f.digits)


def test_wave_rises_with_a_phase_offset():
    a = godmode.animation("wave")
    order = godmode.READING_ORDER
    for n, f in enumerate(a.frames):
        d = f.to_dict()["digits"]
        assert [d[k] for k in order] == [(n + i) % 10 for i in range(len(order))]
    assert len(a.frames) == 10 and a.loop


def test_rollover_counts_all_digits_down():
    a = godmode.animation("rollover")
    assert [set(f.digits) for f in a.frames] == [{d} for d in range(9, -1, -1)]


def test_slot_machine_flickers_and_settles_on_all_eight_without_looping():
    a = godmode.animation("slot")
    assert not a.loop
    assert set(a.frames[-1].digits) == {8}
    assert a.frames == godmode.animation("slot").frames          # generated, deterministic
    assert len({f.digits for f in a.frames}) > len(a.frames) // 2   # it really flickers
    # once a position shows its final 8 it stays
    for i in range(len(godmode.DIGIT_KEYS)):
        col = [f.digits[i] for f in a.frames]
        first = next(n for n in range(len(col)) if all(v == 8 for v in col[n:]))
        assert first < len(col)


def test_blink_and_chase():
    b = godmode.animation("blink")
    assert [set(f.digits) for f in b.frames] == [{8}, {None}] and b.frames[0].lamps == (True,) * len(godmode.LAMP_KEYS)
    c = godmode.animation("chase")
    border = godmode.BORDER_ORDER
    assert sorted(border) == sorted(godmode.DIGIT_KEYS) and len(c.frames) == len(border)
    for n, f in enumerate(c.frames):
        assert set(lit(f)) == {border[(n + j) % len(border)] for j in range(godmode.CHASE_LENGTH)}


def test_penalty_animations_use_penalty_rows_and_ten_min_lamps():
    pen = set(godmode.PEN_KEYS)
    a = godmode.animation("penblink")
    assert set(lit(a.frames[0])) == pen and set(lit(a.frames[1])) == set()
    assert a.frames[0].lamp("home_ten1") and a.frames[0].lamp("guest_ten2") and not a.frames[0].lamp("clock")
    assert not any(a.frames[1].lamps)

    p = godmode.animation("pingpong")
    assert set(lit(p.frames[0])) == set(godmode.HOME_KEYS) and set(lit(p.frames[1])) == set(godmode.GUEST_KEYS)
    assert p.frames[0].lamp("home_ten2") and not p.frames[0].lamp("guest_ten1") and p.frames[1].lamp("guest_ten1")

    f = godmode.animation("fillsides")
    counts = [len(lit(x)) for x in f.frames]
    assert counts[0] == 0 and counts == sorted(counts) and counts[-1] == len(godmode.DIGIT_KEYS)
    assert set(lit(f.frames[1])) == set(godmode.STACK_LAYERS[0]) and all(f.frames[-1].lamps)

    c = godmode.animation("lampchase")
    assert len(c.frames) == len(godmode.LAMP_RING)
    for fr, (lamp, keys) in zip(c.frames, godmode.LAMP_RING):
        assert fr.lamps.count(True) == 1 and fr.lamp(lamp) and set(lit(fr)) == set(keys)
    assert {l for fr in c.frames for l in godmode.LAMP_KEYS if fr.lamp(l)} == set(godmode.LAMP_KEYS)


def test_penalty_animation_frames_reach_the_xd_telegrams():
    for key in ("penblink", "pingpong", "fillsides", "lampchase"):
        for fr in godmode.animation(key).frames:
            assert len(godmode.encode_frame(fr)["xd"]) == 2


def test_animation_frame_index_holds_the_last_frame_when_not_looping():
    a = godmode.animation("slot")
    assert a.frame_at(0.0) == a.frames[0]
    assert a.frame_at(a.frame_s * 1.5) == a.frames[1]
    assert a.frame_at(1e6) == a.frames[-1]
    r = godmode.animation("run8")
    assert r.frame_at(r.frame_s * len(r.frames)) == r.frames[0]


def test_animation_frame_duration_is_never_below_the_rate_limit():
    assert godmode.MIN_FRAME_S == 0.1                       # at most 10 frames per second
    a = godmode.Animation("x", [frame(), frame()], 0.05, True)
    assert a.frame_s == 0.1                                  # a faster frame is clamped to the floor
    assert godmode.Animation("x", [frame(), frame()], 0.1, True).frame_s == 0.1
    with pytest.raises(godmode.GodError):
        godmode.Animation("x", [frame(), frame()], 10.5, True)


def test_fast_builtins_use_the_10_fps_floor():
    assert godmode.animation("run8").frame_s == 0.1
    assert godmode.animation("chase").frame_s == 0.1
    assert godmode.animation("slot").frame_s == 0.1
    assert godmode.animation("wave").frame_s == 0.15
    assert all(godmode.animation(k).frame_s >= 0.1 for k in godmode.ANIMATIONS)


# ---- engine: god mode ---------------------------------------------------------------------------------------
class Mono:
    """Stands in for engine.time / state.time: monotonic advances only when told to."""

    def __init__(self, t=1000.0):
        self.t = t

    def monotonic(self):
        return self.t

    sleep = staticmethod(time.sleep)
    time = staticmethod(time.time)


def make_engine(monkeypatch=None, tx=True, xd=True):
    mono = Mono()
    if monkeypatch is not None:
        from stadionuhr import state as state_mod
        monkeypatch.setattr(engine_mod, "time", mono)
        monkeypatch.setattr(state_mod, "time", mono)
        monkeypatch.setattr(godmode, "time", mono)
    xp = StrictBoard(tx, clock=mono.monotonic)
    lines = {"xd": StrictBoard(tx, clock=mono.monotonic)} if xd else None
    e = Engine(xp, Scoreboard(), auto_send=True, extra_lines=lines)
    return e, xp, (lines or {}).get("xd"), mono


def drain(e, xp, xd=None, n=0, timeout=2.0):
    """Wait until the TX queues have sent at least ``n`` XP frames and are idle."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if all(not q._jobs for q in e._tx.values()) and len(xp.frames()) >= n:
            time.sleep(0.02)
            if all(not q._jobs for q in e._tx.values()):
                return
        time.sleep(0.01)


def test_template_is_sent_on_both_lines_once(monkeypatch):
    e, xp, xd, mono = make_engine(monkeypatch)
    try:
        e.god_play_template(godmode.builtin_template("all8"), {"kind": "template", "id": "all8"})
        for _ in range(10):
            mono.t += 0.05
            e.step()
        drain(e, xp)
        assert xp.frames() == [b"a8888=?????002\x03", b"b?88?888?? \x03"]
        assert xd.frames() == [b"g==??88??88\x03", b"h==??88??88\x03"]
    finally:
        e.close()


def test_animation_frames_at_the_chosen_rate_and_stop_on_exit(monkeypatch):
    e, xp, xd, mono = make_engine(monkeypatch)
    try:
        e.step()                             # the normal game telegrams are on the board before god mode
        drain(e, xp)
        # no game (fresh board, no time of day): 0:00 and the dark score (owner decision 2026-12-08)
        assert xp.frames() == [protocol.encode_time_stopped(0, 0), protocol.encode_score_blank()]
        xp.sent.clear()
        xd.sent.clear()
        mono.t += 0.05
        a = godmode.animation("run8")
        e.god_play_animation(a, {"kind": "animation", "id": "run8"})
        t0 = mono.t
        steps = 0
        while mono.t - t0 < 2.0 - 1e-9:     # 2 s of engine steps every 50 ms
            e.step()
            drain(e, xp)
            mono.t += 0.05
            steps += 1
        times = sorted({t for t, _ in xp.sent + xd.sent})            # the instants at which telegrams went out
        gaps = [b - a_ for a_, b in itertools.pairwise(times)]
        assert len(times) == round(2.0 / a.frame_s)                # one burst per frame: 20 in 2 s
        assert len(xp.sent) + len(xd.sent) <= 4 * len(times)       # at most the four telegrams of a frame
        assert min(gaps) >= godmode.MIN_FRAME_S - 1e-9               # never faster than 10 frames per second
        assert a.frame_s == pytest.approx(0.1)
        e.god_stop()
        n = len(xp.sent)
        mono.t += 0.05
        e.step()
        drain(e, xp)
        after = [d for _, d in xp.sent[n:]]
        # leaving restores the normal telegrams of the (untouched) game: stop telegram 0:00, score 0:0 period 1
        assert after == [protocol.encode_time_stopped(0, 0), protocol.encode_score_blank()]   # back to no game: dark score (2026-12-08)
        for _ in range(10):
            mono.t += 0.05
            e.step()
        drain(e, xp)
        assert [d for _, d in xp.sent[n:]] == after                # the animation is gone
        assert e.state()["god"]["active"] is False
    finally:
        e.close()


def test_god_step_never_blocks_on_a_slow_line(monkeypatch):
    class Slow(StrictBoard):
        def send(self, data):
            time.sleep(0.3)
            super().send(data)
    xp = Slow()
    e = Engine(xp, Scoreboard(), auto_send=True)
    try:
        e.god_play_animation(godmode.animation("wave"), {"kind": "animation", "id": "wave"})
        t0 = time.monotonic()
        for _ in range(5):
            e.step()
        assert time.monotonic() - t0 < 0.1
    finally:
        e.close()


def test_tx_off_sends_nothing_but_the_preview_moves(monkeypatch):
    e, xp, xd, mono = make_engine(monkeypatch, tx=False)
    try:
        e.god_play_animation(godmode.animation("run8"), {"kind": "animation", "id": "run8"})
        seen = set()
        for _ in range(20):
            e.step()
            seen.add(tuple(e.state()["god"]["frame"]["digits"].items()))
            mono.t += 0.05
        drain(e, xp)
        assert xp.frames() == [] and xd.frames() == [] and xp.violations == [] and xd.violations == []
        assert len(seen) == 10                       # 1 s of steps at 10 frames per second
    finally:
        e.close()


def test_xd_line_with_tx_off_gets_nothing(monkeypatch):
    e, xp, xd, mono = make_engine(monkeypatch)
    xd.tx_enabled = False
    try:
        e.god_play_template(godmode.builtin_template("all8"), {"kind": "template", "id": "all8"})
        for _ in range(5):
            mono.t += 0.05
            e.step()
        drain(e, xp)
        assert len(xp.frames()) == 2 and xd.frames() == [] and xd.violations == []
    finally:
        e.close()


def test_tx_gate_also_holds_with_auto_send_off(monkeypatch):
    e, xp, xd, mono = make_engine(monkeypatch)
    e.auto_send = False
    try:
        e.god_play_template(godmode.builtin_template("all8"), {"kind": "template", "id": "all8"})
        for _ in range(5):
            mono.t += 0.05
            e.step()
        drain(e, xp)
        assert xp.frames() == [] and xd.frames() == []
    finally:
        e.close()


@pytest.mark.parametrize("busy", ["clock", "timeout", "intermission", "disco"])
def test_god_mode_is_refused_while_the_game_clock_or_a_countdown_runs(busy):
    e, _, _, _ = make_engine()
    b = e.board
    try:
        if busy == "clock":
            b.start_clock()
        elif busy == "timeout":
            b.call_timeout("home")
        elif busy == "intermission":
            b.start_intermission(60)
        else:
            e.disco = True
        with pytest.raises(godmode.GodRefused):
            e.god_play_template(godmode.builtin_template("all8"), {"kind": "template", "id": "all8"})
        assert e.god.active is False
    finally:
        e.close()


def test_entering_does_not_reset_the_game_and_horns_stay_off_the_board(monkeypatch):
    e, xp, _, mono = make_engine(monkeypatch)
    b = e.board
    try:
        b.goal("home")
        b.set_clock_display(600)
        e.god_play_template(godmode.builtin_template("dark"), {"kind": "template", "id": "dark"})
        with b.lock:
            b.horn("short", "timeout_end")
        mono.t += 0.05
        e.step()
        drain(e, xp)
        assert b"e\x03" not in xp.frames()
        assert b.home.score == 1 and b.clock.display_seconds() == 600
    finally:
        e.close()


# ---- server: admin API, refusals, leaving ---------------------------------------------------------------------
def make_client(tx=True):
    xp = StrictBoard(tx)
    e = Engine(xp, Scoreboard(), auto_send=True, extra_lines={"xd": StrictBoard(tx)})
    return e, xp, TestClient(create_app(e, "captures", trusted_hosts={"testclient"}))


def unlock(c):
    c.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()


GOD_ROUTES = [("get", "/api/god", None), ("get", "/api/god/templates/all8", None),
              ("post", "/api/god/templates", {"name": "x", "digits": {}, "lamps": {}}),
              ("delete", "/api/god/templates/u1", None), ("post", "/api/god/play", {"template_id": "all8"}),
              ("post", "/api/god/stop", {})]


def test_god_api_is_admin_only():
    e, _, c = make_client()
    with c:
        for method, path, body in GOD_ROUTES:
            r = c.request(method.upper(), path, json=body)
            assert r.status_code == 401, (path, r.status_code)
        assert e.god.active is False


def test_play_template_stop_and_clock_start_refused_in_god_mode():
    e, _, c = make_client()
    with c:
        unlock(c)
        info = c.get("/api/god").json()
        assert info["active"] is False and {t["id"] for t in info["templates"]} >= set(godmode.BUILTIN_TEMPLATES)
        assert {a["id"] for a in info["animations"]} == set(godmode.ANIMATIONS) and info["min_frame_s"] == 0.1
        s = c.post("/api/god/play", json={"template_id": "all8"}).json()
        assert s["god"]["active"] is True and s["god"]["playing"]["id"] == "all8"
        for path in ("/api/clock/start", "/api/clock/toggle"):
            r = c.post(path)
            assert r.status_code == 409 and "Gott-Modus" in r.json()["detail"], path
        assert c.post("/api/timeout", json={"team": "home"}).status_code == 409
        assert c.post("/api/intermission", json={}).status_code == 409
        assert e.board.clock.running is False and not e.board.timeout.active
        assert c.post("/api/god/stop", json={}).json()["god"]["active"] is False
        assert c.post("/api/clock/start").status_code == 200


def test_remote_start_command_is_refused_in_god_mode():
    e, _, _ = make_client()
    e.god_play_template(godmode.builtin_template("all0"), {"kind": "template", "id": "all0"})
    with pytest.raises(CommandError):
        Dispatcher(e).run("start", {})
    assert e.board.clock.running is False


def test_play_is_refused_while_the_clock_runs():
    e, _, c = make_client()
    with c:
        unlock(c)
        c.post("/api/clock/start").raise_for_status()
        r = c.post("/api/god/play", json={"animation_id": "run8"})
        assert r.status_code == 409 and e.god.active is False


@pytest.mark.parametrize("leave", ["reset", "preset", "disco", "free", "restore"])
def test_new_game_preset_and_disco_leave_god_mode(leave):
    e, _, c = make_client()
    with c:
        unlock(c)
        c.post("/api/god/play", json={"animation_id": "blink"}).raise_for_status()
        if leave == "reset":
            r = c.post("/api/reset")
        elif leave == "preset":
            r = c.post("/api/preset", json={"key": c.get("/api/presets").json()[0]["key"]})
        elif leave == "restore":
            assert c.post("/api/game/restore").status_code == 404   # no saved game: nothing changes
            assert e.god.active is True
            e.offered = lambda *a, **kw: Offer({}, "x", at_stake=True, replaced=False)
            e.load_offered = lambda o: True
            r = c.post("/api/game/restore")
        else:
            r = c.post("/api/disco", json={"active": True, "kind": leave})
        r.raise_for_status()
        assert e.god.active is False and r.json()["god"]["active"] is False


def test_saved_templates_round_trip_and_builtins_are_read_only(tmp_path):
    xp = StrictBoard(False)
    e = Engine(xp, Scoreboard(), auto_send=True)
    c = TestClient(create_app(e, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}, sound=None))
    with c:
        unlock(c)
        c.post("/api/config", json={"tx_enabled": False}).raise_for_status()     # TX is on at start: switch it off
        with xp.lock:
            xp.sent.clear()
        r = c.post("/api/god/templates", json={"name": "Hallo", "digits": {"h10": 1, "h1": 2}, "lamps": {"clock": True}})
        assert r.status_code == 200, r.text
        tid = r.json()["id"]
        assert c.get(f"/api/god/templates/{tid}").json()["frame"]["digits"]["h1"] == 2
        assert any(t["id"] == tid and not t["builtin"] for t in c.get("/api/god").json()["templates"])
        assert c.post("/api/god/templates", json={"name": "Böse", "digits": {"h1": 12}}).status_code == 422
        assert c.post("/api/god/templates", json={"name": "Böse", "digits": {"zz": 1}}).status_code == 422
        assert c.post("/api/god/templates", json={"name": "y" * 500, "digits": {}}).status_code == 422
        assert c.delete("/api/god/templates/all8").status_code == 409
        s = c.post("/api/god/play", json={"template_id": tid}).json()
        assert s["god"]["frame"]["digits"]["h10"] == 1 and s["god"]["frame"]["lamps"]["clock"] is True
        s = c.post("/api/god/play", json={"template": {"digits": {"s1": 4}, "lamps": {}}}).json()   # Senden (live)
        assert s["god"]["frame"]["digits"]["s1"] == 4 and s["god"]["playing"]["kind"] == "live"
        assert c.post("/api/god/play", json={"template_id": "nope"}).status_code == 404
        assert c.post("/api/god/play", json={}).status_code == 422
        assert c.delete(f"/api/god/templates/{tid}").status_code == 200
        assert c.get(f"/api/god/templates/{tid}").status_code == 404
        assert json.loads((tmp_path / godmode.STORE_FILE).read_text())["templates"] == []
        assert xp.frames() == []   # TX off: nothing reached the line


def test_server_restart_comes_back_in_normal_mode():
    _, _, c = make_client()
    with c:
        unlock(c)
        c.post("/api/god/play", json={"template_id": "all8"}).raise_for_status()
    e2 = Engine(StrictBoard(), Scoreboard(), auto_send=True)
    assert e2.god.active is False and e2.state()["god"]["active"] is False


def test_god_frame_comes_back_after_an_effect(monkeypatch):
    e, xp, _, mono = make_engine(monkeypatch)
    try:
        e.god_play_template(godmode.builtin_template("all0"), {"kind": "template", "id": "all0"})
        e.step()
        drain(e, xp)
        e.effects.current = "blink"          # an effect owns the line (Experimentell) ...
        mono.t += 0.05
        e.step()
        e.effects.current = None             # ... and ends: the god frame goes out again
        n = len(xp.frames())
        mono.t += 0.05
        e.step()
        drain(e, xp)
        assert xp.frames()[n:] == godmode.encode_frame(godmode.builtin_template("all0"))["xp"]
    finally:
        e.close()


# ---- review fixes ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("content", [
    json.dumps({"version": 1, "templates": 5}), "null", json.dumps({"templates": None}), json.dumps([1, 2]),
    json.dumps({"templates": [5, None, "x", [1]]}), "[" * 60000, '{"templates": ' + "[" * 60000,
], ids=["templates-int", "null", "templates-null", "list", "bad-entries", "deep-array", "deep-templates"])
def test_malformed_template_file_never_stops_the_server(tmp_path, caplog, content):
    (tmp_path / godmode.STORE_FILE).write_text(content)
    e = Engine(StrictBoard(), Scoreboard(), auto_send=True)
    with caplog.at_level("WARNING", logger=godmode.log.name):
        create_app(e, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})   # must not raise
    assert godmode.TemplateStore(tmp_path).list() == []
    assert [r for r in caplog.records if r.name == godmode.log.name]      # logged


def one_shot_god_play_after_active_read(monkeypatch, e):
    """The first read of ``engine.god.active`` is followed by a god_play from another thread, as if that request had
    arrived right between the check and the start. Returns the dict holding that thread."""
    cls = type(e.god)
    orig = cls.active.fget
    box = {"armed": True, "thread": None}

    def active(self):
        value = orig(self)
        if box["armed"]:
            box["armed"] = False

            def play():
                try:
                    e.god_play_template(godmode.builtin_template("all0"), {"kind": "template", "id": "all0"})
                except godmode.GodRefused:
                    pass
            box["thread"] = threading.Thread(target=play)
            box["thread"].start()
            box["thread"].join(0.3)     # a correct start holds the board lock here, so this thread cannot finish
        return value
    monkeypatch.setattr(cls, "active", property(active))
    return box


@pytest.mark.parametrize("start", ["clock", "intermission", "timeout", "remote"])
def test_start_and_god_play_are_mutually_exclusive(monkeypatch, start):
    e, _, c = make_client()
    e.board.begin_game()                                  # pregame has no timeouts
    box = one_shot_god_play_after_active_read(monkeypatch, e)
    with c:
        if start == "remote":
            Dispatcher(e).run("start", {})
        else:
            path, body = {"clock": ("/api/clock/start", None), "intermission": ("/api/intermission", {}),
                          "timeout": ("/api/timeout", {"team": "home"})}[start]
            assert c.post(path, json=body).status_code == 200
        box["thread"].join(5)
        assert not box["thread"].is_alive()
        started = e.board.clock.running or e.board.timeout.active or e.board.intermission.active
        assert started and e.god.active is False        # the start won, god_play was refused: never both
    e.close()


def test_a_frame_rate_floor_holds_for_inline_plays(monkeypatch):
    e, xp, _, mono = make_engine(monkeypatch)
    try:
        last = None
        for i in range(20):                                   # 20 different inline templates in 1 s
            mono.t += 0.05
            last = frame({"m10": i // 10, "m1": i % 10})
            e.god_play(godmode.Still(last), {"kind": "live", "id": None, "name": None})
            e.step()
            drain(e, xp)
        assert len(xp.frames(b"a")) <= round(1 / godmode.MIN_FRAME_S)
        for _ in range(int(godmode.MIN_FRAME_S / 0.05) + 1):  # the latest one wins at the next allowed slot
            mono.t += 0.05
            e.step()
            drain(e, xp)
        assert xp.frames(b"a")[-1] == godmode.encode_frame(last)["xp"][0]
    finally:
        e.close()


@pytest.mark.parametrize("name", ["‮evil", "bad\x85name", "zero​width", "​", "   ", "a b", "\x00"])
def test_template_names_are_printable_with_a_visible_character(tmp_path, name):
    store = godmode.TemplateStore(tmp_path)
    with pytest.raises(godmode.GodError):
        store.save(name, frame())
    assert store.save("  Tor  ", frame())["name"] == "Tor"


def test_god_frame_is_resent_after_clear_board(monkeypatch):
    e, xp, _, mono = make_engine(monkeypatch)
    try:
        e.god_play_template(godmode.builtin_template("all8"), {"kind": "template", "id": "all8"})
        e.step()
        drain(e, xp)
        n = len(xp.frames())
        e.clear_board()                      # T1: the board is blank now ...
        mono.t += 0.05
        e.step()                             # ... and the god frame (what the preview shows) goes out again
        drain(e, xp)
        assert xp.frames()[n:] == protocol.encode_clear() + godmode.encode_frame(
            godmode.builtin_template("all8"))["xp"]
    finally:
        e.close()


def test_god_stop_between_frame_and_step_sends_no_god_frame_and_resets_the_held_frame(monkeypatch):
    e, xp, _, mono = make_engine(monkeypatch)
    try:
        e.step()
        drain(e, xp)
        e.god_play_template(godmode.builtin_template("all8"), {"kind": "template", "id": "all8"})
        mono.t += 0.05
        e.step()
        drain(e, xp)
        n = len(xp.frames())
        e._held_frame, e._time_kind = b"held", "stopped"
        step, seen = e._god_step, {}

        def stop_first(*args, **kwargs):     # the operator leaves god mode right after the step read its frame
            e.god_stop()
            seen["held"] = (e._held_frame, e._time_kind)
            return step(*args, **kwargs)
        monkeypatch.setattr(e, "_god_step", stop_first)
        mono.t += 0.05
        e.step()
        drain(e, xp)
        assert seen["held"] == (None, None)
        assert xp.frames()[n:] == []         # no god frame after the exit
        monkeypatch.setattr(e, "_god_step", step)
        mono.t += 0.05
        e.step()
        drain(e, xp)
        assert xp.frames()[n:] == [protocol.encode_time_stopped(0, 0), protocol.encode_score_blank()]   # back to no game
    finally:
        e.close()


# ---- review fixes ----------------------------------------------------------
def test_the_frame_floor_holds_across_a_source_change_after_an_animation_frame(monkeypatch):
    """An animation frame went out at t0 + 0.1; a new source played at t0 + 0.15 waits for t0 + 0.2. The floor is
    measured from the last god frame sent by any source, also for frames after a delayed first frame."""
    e, xp, xd, mono = make_engine(monkeypatch)
    try:
        e.god_play_animation(godmode.animation("run8"), {"kind": "animation", "id": "run8"})
        t0 = mono.t
        for _ in range(3):                    # t0, t0 + 0.05, t0 + 0.1: frames 1 and 2 go out
            e.step()
            drain(e, xp)
            mono.t += 0.05
        e.god_play_animation(godmode.animation("run8"), {"kind": "animation", "id": "run8"})   # at t0 + 0.15
        for _ in range(8):
            e.step()
            drain(e, xp)
            mono.t += 0.05
        times = sorted({round(t, 6) for t, _ in xp.sent + xd.sent})
        gaps = [b - a for a, b in itertools.pairwise(times)]
        assert times[:2] == pytest.approx([t0, t0 + 0.1])
        assert min(gaps) >= godmode.MIN_FRAME_S - 1e-6, gaps
    finally:
        e.close()


BLANK_NAMES = ["\u3164", "\u2800\u2800", "\u115f", "\u1160", "\uffa0", " \u3164 ", "\u3164\u2800\u115f\u1160\uffa0",
               "\u00a0", "\u3000", "\u200b\u3164", "\u2060"]


@pytest.mark.parametrize("name", BLANK_NAMES)
def test_names_need_a_visible_character(tmp_path, name):
    with pytest.raises(godmode.GodError):
        godmode.TemplateStore(tmp_path).save(name, frame())
    with pytest.raises(godmode.GodError):
        godmode.parse_rhythm({"name": name, "steps": [[200, 100]]})


def test_a_name_with_one_visible_character_among_blank_ones_is_fine(tmp_path):
    assert godmode.TemplateStore(tmp_path).save("A\u3164", frame())["name"] == "A\u3164"
    assert godmode.parse_rhythm({"name": "\u2800x", "steps": [[200, 100]]}).name == "\u2800x"
