"""#259: the last minute of a countdown with seconds, tenths and hundredths, paced on the XP line.

Most tests run the engine on a fake clock: ``SimQueue`` stands in for the TX queues (jobs leave in submission order
among those due, each telegram takes its 9600 baud wire time, a callable frame is built when it leaves) and the step
runs every 50 ms of fake time, as run() does. The last test uses the real TX threads and real time.
"""
import threading
import time

import pytest

from stadionuhr import engine as engine_mod
from stadionuhr import protocol
from stadionuhr import state as state_mod
from stadionuhr.config import last_minute_interval_s
from stadionuhr.engine import Engine
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport, Transport

STEP_S = 0.05


class FakeTime:
    """The ``time`` module of state and engine: monotonic() is the fake clock, time() and sleep() are real."""

    def __init__(self, start=1000.0):
        self.t = start

    def monotonic(self):
        return self.t

    sleep = staticmethod(time.sleep)
    time = staticmethod(time.time)


class SimQueue:
    """TxQueue on the fake clock. ``log``: (start, end, frame) of every telegram on this line."""

    def __init__(self, ft):
        self.ft, self.jobs, self.log = ft, [], []
        self.free_at = ft.t          # the line is busy until then
        self.blocked = lambda: False
        self.on_sent = lambda frame: None

    def submit(self, frames, spacing_s=0.0, delay_s=0.0, on_fail=None, on_done=None):
        job = {"frames": list(frames), "spacing": spacing_s, "due": self.ft.t + delay_s, "done": threading.Event(),
               "error": None, "on_fail": on_fail, "on_done": on_done, "cancelled": False, "queued": self.ft.t}
        self.jobs.append(job)
        return job

    def cancel(self, job):
        if job not in self.jobs:
            return False
        self.jobs.remove(job)
        job["cancelled"], job["error"] = True, RuntimeError("cancelled")
        job["done"].set()
        if job["on_done"]:
            job["on_done"](job)
        return True

    def stop(self, timeout_s=None):
        pass

    def wait_idle(self, timeout_s):
        return True

    def busy_until(self, t_end):
        """Let the line work from now until ``t_end`` (a telegram started before it may end after it: the line stays
        busy into the next step). Every line has its own time (the lines run side by side); the fake clock follows the
        line while it works and is back at ``t_end`` afterwards."""
        self.ft.t = max(self.ft.t, self.free_at)
        while True:
            due = [j for j in self.jobs if j["due"] <= self.ft.t]
            if not due:
                nxt = min((j["due"] for j in self.jobs), default=None)
                if nxt is None or nxt >= t_end:
                    break
                self.ft.t = nxt
                continue
            job = due[0]
            self.jobs.remove(job)
            for i, frame in enumerate(job["frames"]):
                if i:
                    self.ft.t += job["spacing"]
                if callable(frame):
                    frame = frame()
                    if frame is None:
                        continue
                if self.blocked():
                    job["error"] = RuntimeError("blocked")
                    break
                start = self.ft.t
                self.ft.t += len(frame) * protocol.BYTE_S
                self.log.append((start, self.ft.t, frame))
                self.on_sent(frame)
            job["done"].set()
            if job["on_done"]:
                job["on_done"](job)
        self.free_at = max(self.ft.t, self.free_at)
        self.ft.t = t_end


@pytest.fixture
def sim(monkeypatch):
    ft = FakeTime()
    monkeypatch.setattr(state_mod, "time", ft)
    monkeypatch.setattr(engine_mod, "time", ft)
    b = Scoreboard()
    e = Engine(MockTransport(), b, auto_send=True, extra_lines={"xd": MockTransport()})
    queues = {name: SimQueue(ft) for name in ("xp", "xd")}
    for name, q in queues.items():
        q.on_sent = lambda frame, name=name: e._sent(frame, name)
    e._tx = queues
    b.tenths_last_minute = True
    b.clock.count_down = True
    yield ft, b, e, queues
    e.close()


def run(ft, e, queues, seconds, every=None):
    """Steps every 50 ms of fake time for ``seconds``; ``every(t)`` runs before each step."""
    end = ft.t + seconds
    while ft.t < end - 1e-9:
        if every is not None:
            every(ft.t)
        e.step()
        now, nxt = ft.t, ft.t + STEP_S
        for q in queues.values():
            ft.t = now
            q.busy_until(nxt)
        ft.t = nxt


def a_frames(q):
    return [(s, f) for s, _, f in q.log if f[:1] == b"a"]


def last_minute_value(frame):
    """Hundredths shown by a last-minute running telegram, None for any other telegram."""
    if frame[13:14] != b"1" or frame[5:6] != b"?":
        return None
    d = frame[1:5]
    if d[1:2] == b"?" or d[2:3] == b"?" or d[3:4] == b"?":
        return None
    secs = int(d[0:2].replace(b"?", b"0"))
    return secs * 100 + int(d[2:4])


def start_at(ft, b, remaining):
    b.set_clock_display(remaining)
    b.start_clock()
    return ft.t + remaining          # fake instant the period ends


# ---- protocol and helpers ------------------------------------------------------------------------------------------

def test_interval_config_is_clamped_with_a_default():
    assert last_minute_interval_s(None) == 0.055
    assert last_minute_interval_s("junk") == 0.055
    assert last_minute_interval_s(True) == 0.055
    assert last_minute_interval_s(70) == 0.07
    assert last_minute_interval_s(10) == 0.05 and last_minute_interval_s(500) == 0.1


def test_panel_display_matches_the_board():
    assert state_mod.fmt_last_minute(9.47) == "9.47"
    assert state_mod.fmt_last_minute(59.999) == "59.99"
    assert state_mod.fmt_last_minute(0.05) == "0.05"
    assert state_mod.fmt_last_minute(0.009) == "0.00"


# ---- pacing ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ms", [50, 55, 70, 100])
def test_paced_at_the_configured_interval_with_true_values(sim, ms):
    ft, b, e, q = sim
    e.last_minute_interval_s = ms / 1000
    t_end = start_at(ft, b, 12.0)
    run(ft, e, q, 3.0)
    frames = a_frames(q["xp"])
    vals = [(s, last_minute_value(f)) for s, f in frames]
    assert vals and all(v is not None for _, v in vals), frames[:3]
    starts = [s for s, _ in vals]
    gaps = [y - x for x, y in zip(starts, starts[1:])]
    assert min(gaps) >= ms / 1000 - 1e-6                      # hard floor between two time telegrams
    assert max(gaps) <= ms / 1000 + 1e-6                      # a free line: exactly the interval
    for s, v in vals:                                         # true remaining at the send instant, rounded down
        rem = t_end - s
        assert v / 100 <= rem + 1e-9 and rem - v / 100 < 0.01 + 1e-9, (s, v, rem)
    assert len(set(f for _, f in frames)) == len(frames)      # identical telegrams are never sent


def test_interval_below_the_floor_is_clamped(sim):
    ft, b, e, q = sim
    e.last_minute_interval_s = 0.01                           # a bad value never floods the board
    start_at(ft, b, 5.0)
    run(ft, e, q, 1.0)
    starts = [s for s, _ in a_frames(q["xp"])]
    assert min(y - x for x, y in zip(starts, starts[1:])) >= Engine.LAST_MINUTE_MIN_S - 1e-6


def test_55_ms_shows_varying_hundredths(sim):
    ft, b, e, q = sim
    start_at(ft, b, 30.0)
    run(ft, e, q, 2.0)
    digits = {f[4:5] for _, f in a_frames(q["xp"])}
    assert len(digits) >= 8                                   # with 50 ms it would only be 0 and 5


def test_last_minute_starts_below_one_minute_and_not_before(sim):
    ft, b, e, q = sim
    start_at(ft, b, 61.0)
    run(ft, e, q, 1.5)
    frames = a_frames(q["xp"])
    i = next(i for i, (_, f) in enumerate(frames) if f[1:3] == b"59")
    assert i >= 1 and all(f[1:5] == b"?101" for _, f in frames[:i])   # 1:01 as whole seconds, then straight to 59:99
    assert frames[i][1][1:5] == b"5999"
    assert all(last_minute_value(f) is not None and f[1:2] != b"?" for _, f in frames[i:])
    starts = [s for s, _ in frames]
    ends = [s + len(f) * protocol.BYTE_S for s, f in frames]
    assert starts[i] - ends[i - 1] >= e.last_minute_interval_s - 1e-6   # the floor also after a whole-second telegram


# ---- other telegrams are never starved -------------------------------------------------------------------------------

def test_score_penalties_and_horn_are_not_starved(sim):
    ft, b, e, q = sim
    t_end = start_at(ft, b, 20.0)
    b.add_penalty("home", 1, 17)                          # 1:00: the XD row shows seconds, a change per second
    b.start_clock()                                       # the faceoff after the penalty (#355 stops the clock)
    goals = []

    def events(t):
        k = round((t - (t_end - 20.0)) / STEP_S)
        if k % 4 == 1:                                        # a score change every 200 ms
            b.set_score("home", (b.home.score + 1) % 100)
            goals.append(t)
        if k == 30:
            with b.lock:
                b.horn("short", "manual")

    run(ft, e, q, 4.0, events)
    xp = q["xp"].log
    scores = [s for s, _, f in xp if f[:1] == b"b"][1:]       # the first one: the score at the first step
    assert len(scores) == len(goals)
    horn = [(s, e_) for s, e_, f in xp if f[:1] == b"f"]
    assert horn, "the manual horn went out"
    strict = 0
    for g, s in zip(goals, scores):       # never starved: out within two paced intervals of its step, or of the end of a
        held = [he for hs, he in horn if hs - 15 * protocol.BYTE_S <= g < he]   # horn blast it was queued behind
        assert s - (held[0] if held else g) <= 2 * e.last_minute_interval_s, (g, s)
        strict += s - g <= 15 * protocol.BYTE_S + 1e-6
    assert strict >= len(goals) - 6       # nearly always within one time telegram of its step
    pens = [s for s, _, f in q["xd"].log if f[:1] in (b"g", b"h")]
    assert len(pens) >= 2 * 3                                 # g and h every second on the XD line
    after = [(s, f) for s, f in a_frames(q["xp"]) if s >= horn[-1][1]]
    first_s, first_f = after[0]
    assert first_s - horn[-1][1] < 1e-6                       # the clock follows the blast at once
    rem = t_end - first_s                                     # ... with the true value, no stale backlog
    assert last_minute_value(first_f) / 100 <= rem + 1e-9 and rem - last_minute_value(first_f) / 100 < 0.01
    starts = [s for s, _ in a_frames(q["xp"])]
    assert min(y - x for x, y in zip(starts, starts[1:])) >= e.last_minute_interval_s - 1e-6
    gap_over_horn = [y - x for x, y in zip(starts, starts[1:]) if x < horn[0][0] < y]
    assert gap_over_horn and gap_over_horn[0] >= horn[-1][1] - horn[0][0]   # nothing piled up during the blast


# ---- stop, resume, period end, gating --------------------------------------------------------------------------------

def test_stop_and_resume_inside_the_last_minute(sim):
    ft, b, e, q = sim
    t_end = start_at(ft, b, 9.9)
    run(ft, e, q, 0.43)
    ft.t += 0.007                                             # stop between two steps
    stop_at = ft.t
    left = t_end - stop_at
    b.stop_clock()
    run(ft, e, q, 0.5)
    frames = a_frames(q["xp"])
    stop = [(s, f) for s, f in frames if f.endswith(b"002\x03")]
    want = protocol.last_minute_hundredths(left)
    secs, frac = divmod(want, 100)
    assert len(stop) == 1 and stop[0][1] == f"a?{secs}{frac:02d}=???{frac // 10}?002\x03".encode()   # SS:th, [9] tenth
    assert frames[-1] == stop[0]                              # nothing paced after the stop
    assert all(s <= stop_at for s, f in frames if last_minute_value(f) is not None)
    b.start_clock()
    t_end = ft.t + left
    run(ft, e, q, 0.3)
    resumed = [(s, last_minute_value(f)) for s, f in a_frames(q["xp"]) if s > stop[0][0]]
    assert resumed and all(v is not None for _, v in resumed)
    assert resumed[0][1] <= want and want - resumed[0][1] <= 10   # goes on from the stop moment
    assert resumed[0][0] - stop[0][0] >= e.last_minute_interval_s   # the floor after the stop telegram too
    assert all(v / 100 <= t_end - s + 1e-9 for s, v in resumed)


def test_end_of_period_shows_0_00_never_early_then_the_end_sequence(sim):
    ft, b, e, q = sim
    t_end = start_at(ft, b, 1.0)
    run(ft, e, q, 1.5)
    xp = q["xp"].log
    i = next(i for i, (_, _, f) in enumerate(xp) if f == b"e\x03")
    lm = [(s, last_minute_value(f)) for s, _, f in xp[:i] if f[:1] == b"a" and last_minute_value(f) is not None]
    assert lm and lm[-1][1] == 0
    assert all(v / 100 <= max(0.0, t_end - s) + 1e-9 for s, v in lm)   # never above the true remaining time
    assert all(t_end - s < 0.01 + 1e-9 for s, v in lm if v == 0)   # 0.00 only in the last hundredth or after
    seq = [f for _, _, f in xp[i:i + 3]]
    assert seq[1][1:5] == b"?000" and seq[1].endswith(b"002\x03") and seq[2][1:5] == b"\xb0" * 4
    assert all(s <= xp[i][0] for s, _ in lm)                  # nothing paced after the end sequence
    assert not b.clock.running


def test_test_mode_and_mute_stop_the_pacing(sim):
    ft, b, e, q = sim
    start_at(ft, b, 30.0)
    run(ft, e, q, 0.5)
    n = len(a_frames(q["xp"]))
    e.test_mode_on = True
    run(ft, e, q, 0.5)
    assert len(a_frames(q["xp"])) == n
    e.test_mode_on = False
    run(ft, e, q, 0.3)
    assert len(a_frames(q["xp"])) > n


def test_switch_off_keeps_whole_seconds_in_both_directions(sim):
    ft, b, e, q = sim
    b.tenths_last_minute = False
    b.clock.count_down = False
    b.set_clock_display(b.clock.period_length - 5)
    b.start_clock()
    run(ft, e, q, 2.0)
    assert all(f[1:5].startswith(b"195") for _, f in a_frames(q["xp"]))   # 19:55.. whole seconds
    assert len(a_frames(q["xp"])) <= 6                        # once, then twice per new second
    q["xp"].log.clear()
    b.stop_clock()
    b.clock.count_down = True
    b.set_clock_display(30)
    b.start_clock()
    run(ft, e, q, 2.0)
    running = [f for _, f in a_frames(q["xp"]) if f.endswith(b"001\x03")]
    assert {f[1:5] for f in running} <= {b"?030", b"?029", b"?028"} and len(running) <= 6


# ---- counting up: the last minute shows the time left (owner decision, #259) ------------------------------------------

def count_up(b, elapsed):
    b.clock.count_down = False
    b.set_clock_display(elapsed)
    b.start_clock()
    return b.clock.period_length - elapsed                    # remaining at the start


def test_count_up_switches_from_18_59_to_59_99(sim):
    ft, b, e, q = sim
    t_end = ft.t + count_up(b, 1139.9)                        # 18:59.90 elapsed of 20:00
    run(ft, e, q, 1.0)
    frames = a_frames(q["xp"])
    i = next(i for i, (_, f) in enumerate(frames) if f[1:3] == b"59")
    assert frames[0][1][1:5] == b"1859"
    assert all(f[1:5] == b"1859" for _, f in frames[:i])     # whole seconds up to 18:59
    assert frames[i][1][1:5] == b"5999"                       # then at 19:00 the time left: 59:99
    assert frames[i][0] - frames[0][0] - 0.1 < 0.011          # within a hundredth of 19:00.00
    for s, f in frames[i:]:
        v = last_minute_value(f)
        assert v is not None and v / 100 <= t_end - s + 1e-9 and t_end - s - v / 100 < 0.01 + 1e-9
    starts = [s for s, _ in frames[i:]]
    assert min(y - x for x, y in zip(starts, starts[1:])) >= e.last_minute_interval_s - 1e-6
    snap = b.snapshot()
    assert snap["clock"]["tenths_active"] and not snap["clock"]["count_down"]
    assert snap["clock"]["display"].startswith("59.")           # the panel mirrors the board (labelled "Restzeit")


def test_count_up_period_end_shows_0_00_then_the_end_sequence(sim):
    ft, b, e, q = sim
    t_end = ft.t + count_up(b, 1199.0)
    run(ft, e, q, 1.5)
    xp = q["xp"].log
    i = next(i for i, (_, _, f) in enumerate(xp) if f == b"e\x03")
    lm = [(s, last_minute_value(f)) for s, _, f in xp[:i] if f[:1] == b"a" and last_minute_value(f) is not None]
    assert lm and all(v / 100 <= max(0.0, t_end - s) + 1e-9 for s, v in lm)
    assert all(t_end - s < 0.01 + 1e-9 for s, v in lm if v == 0)   # 0.00 never early
    seq = [f for _, _, f in xp[i:i + 3]]
    assert seq[1] == b"a?000=???0?002\x03" and seq[2][1:5] == b"\xb0" * 4   # 0:00, not 20:00
    assert b.snapshot()["clock"]["display"] == "00:00"          # the panel too: 0:00, not 20:00


def test_count_up_stop_and_resume_in_the_last_minute(sim):
    ft, b, e, q = sim
    t_end = ft.t + count_up(b, 1170.0)                        # 30 s left
    run(ft, e, q, 0.4)
    ft.t += 0.013
    left = t_end - ft.t
    b.stop_clock()
    run(ft, e, q, 0.3)
    stop = [f for _, f in a_frames(q["xp"]) if f.endswith(b"002\x03")]
    h = protocol.last_minute_hundredths(left)
    assert stop == [f"a{h // 100}{h % 100:02d}=???{h % 100 // 10}?002\x03".encode()]   # SS:th of the time left
    b.start_clock()
    t_end = ft.t + left
    run(ft, e, q, 0.3)
    after = [(s, last_minute_value(f)) for s, f in a_frames(q["xp"]) if f.endswith(b"001\x03") and s > ft.t - 0.3]
    assert after and after[0][1] <= h and all(v / 100 <= t_end - s + 1e-9 for s, v in after)


def test_count_up_overtime_with_a_length(sim):
    ft, b, e, q = sim
    b.clock.count_down = False
    b.periods = 1
    b.set_clock_display(1199.96)                              # (less than one step left: it ends at the first one)
    b.start_clock()
    run(ft, e, q, 4.0)                                        # the period and the game end, with the three blasts (#424)
    assert b.phase == "final"
    b.start_overtime(minutes=5)
    assert not b.clock.count_down and b.clock.period_length == 300
    assert not b.tenths_active()                              # a fresh overtime: 5:00 left, normal display
    q["xp"].log.clear()
    t_end = ft.t + count_up(b, 260.0)                         # 4:20 played, 40 s left
    run(ft, e, q, 0.5)
    vals = [(s, last_minute_value(f)) for s, f in a_frames(q["xp"])]
    assert vals and vals[0][1] in (4000, 3999) and all(v is not None for _, v in vals)
    assert all(v / 100 <= t_end - s + 1e-9 for s, v in vals)


# ---- the switch: on by default ---------------------------------------------------------------------------------------

def test_switch_is_on_for_new_games_presets_and_old_saves():
    b = Scoreboard()
    assert b.tenths_last_minute is True
    b.tenths_last_minute = False
    b.apply_preset("FRIENDLY")                                # a new game / mode: on again
    assert b.tenths_last_minute is True
    b.tenths_last_minute = False
    saved = b.export_state()
    assert saved["settings"]["tenths_last_minute"] is False
    b2 = Scoreboard()
    b2.import_state(saved)
    assert b2.tenths_last_minute is False                     # a saved game keeps the operator's choice
    del saved["settings"]["tenths_last_minute"]
    b3 = Scoreboard()
    b3.tenths_last_minute = False
    b3.import_state(saved)
    assert b3.tenths_last_minute is True                      # a save from before #259 takes the default: on


# ---- the real TX threads -------------------------------------------------------------------------------------------

class WireTransport(Transport):
    """Like the serial line: one telegram at a time, each for its wire time at 9600 baud."""
    tx_enabled = True

    def __init__(self):
        super().__init__()
        self.log: list[tuple[float, bytes]] = []
        self._lock = threading.Lock()

    def send(self, data):
        with self._lock:
            t0 = time.monotonic()
            time.sleep(len(data) * protocol.BYTE_S)
            self.log.append((t0, data))


def test_real_tx_thread_keeps_the_floor_and_lets_the_score_through():
    t, b = WireTransport(), Scoreboard()
    b.tenths_last_minute, b.clock.count_down = True, True
    e = Engine(t, b, auto_send=True)
    try:
        b.set_clock_display(20.0)
        b.start_clock()
        end = time.monotonic() + 1.2
        n = 0
        while time.monotonic() < end:
            if n % 5 == 2:
                b.set_score("guest", n % 100)
            e.step()
            n += 1
            time.sleep(STEP_S)
        b.stop_clock()
        e.step()
        time.sleep(0.2)
    finally:
        e.close()
    a = [(s, f) for s, f in t.log if f[:1] == b"a"]
    paced = [s for s, f in a if f.endswith(b"001\x03")]
    gaps = [y - x for x, y in zip(paced, paced[1:])]
    assert len(paced) >= 12 and min(gaps) >= 0.055 - 0.003, gaps   # the floor is taken right before the write
    assert sum(f[:1] == b"b" for _, f in t.log) >= 4
    assert a[-1][1].endswith(b"002\x03")                      # the stop telegram is the last time telegram


# ---- the three guards of the paced sender, each on its own (verifier mutants M1, M2, M3) ------------------------------

@pytest.fixture
def paced(sim):
    """A running last minute with the chain on, and the paced sender's frame builder called directly."""
    ft, b, e, q = sim
    start_at(ft, b, 30.0)
    e._lastmin_on = True
    return ft, b, e


def test_m1_the_floor_is_checked_when_the_telegram_is_built(paced):
    ft, b, e = paced
    assert e._lastmin_frame({}) is not None                   # the first one
    ft.t += e.last_minute_interval_s - 0.005
    assert e._lastmin_frame({}) is None                       # a job that comes too early builds nothing
    ft.t += 0.005
    assert e._lastmin_frame({}) is not None


def test_m2_the_floor_also_counts_from_any_other_time_telegram(paced):
    ft, b, e = paced
    box = {}
    frame = e._lastmin_frame(box)
    e._sent(frame, "xp")                                      # the paced telegram itself does not move the floor
    assert e._time_sent_end == -float("inf")
    ft.t += 0.04
    e._sent(protocol.encode_time(30), "xp")                   # another time telegram ends now
    ft.t += 0.03                                              # 70 ms after the paced one, 30 ms after the other
    assert e._lastmin_frame({}) is None
    ft.t += e.last_minute_interval_s - 0.03
    assert e._lastmin_frame({}) is not None
    before = e._time_sent_end
    ft.t += 0.01
    e._sent(b"b??0?0?1?? \x03", "xp")                         # a score telegram is no time telegram
    assert e._time_sent_end == before


def test_m3_only_a_last_minute_telegram_is_built(paced):
    ft, b, e = paced
    assert e._lastmin_frame({}) is not None
    ft.t += 1.0
    b.stop_clock()                                            # stopped before the step noticed: still "on"
    assert e._lastmin_on and e._lastmin_frame({}) is None     # never a stop (or any other) telegram from the chain
    b.set_clock_display(90.0)
    b.start_clock()                                           # above the last minute again
    ft.t += 1.0
    assert e._lastmin_frame({}) is None


# ---- real threads: random stops, starts, clock sets and goals (bounded) -------------------------------------------

def _stress(seed, count_down, duration=2.0):
    import random
    rnd = random.Random(seed)
    t, b = WireTransport(), Scoreboard()
    b.clock.count_down = count_down
    e = Engine(t, b, auto_send=True)
    built = []
    orig = e._lastmin_frame

    def tracked(box):
        f = orig(box)
        if f is not None:
            built.append(f)
        return f

    e._lastmin_frame = tracked
    events = []
    done = threading.Event()

    def stepper():
        while not done.is_set():
            e.step()
            time.sleep(STEP_S)

    b.set_clock_display(40.0 if count_down else b.clock.period_length - 40.0)
    b.start_clock()
    events.append((time.monotonic(), "start"))
    th = threading.Thread(target=stepper, daemon=True)
    th.start()
    try:
        end = time.monotonic() + duration
        while time.monotonic() < end:
            time.sleep(rnd.uniform(0.003, 0.12))
            r = rnd.random()
            with b.lock:
                if r < 0.35:
                    if b.clock.running:
                        b.stop_clock()
                        events.append((time.monotonic(), "stop"))
                    else:
                        b.start_clock()
                        events.append((time.monotonic(), "start"))
                elif r < 0.45:
                    v = rnd.choice([30.0, 59.95, 60.02, 61.0, 90.0])
                    b.set_clock_display(v if count_down else b.clock.period_length - v)
                elif r < 0.6:
                    b.set_score("home", rnd.randint(0, 9))
        with b.lock:
            b.stop_clock()
            events.append((time.monotonic(), "stop"))
        time.sleep(0.25)
    finally:
        done.set()
        th.join()
        e.close()
    return t, built, events


@pytest.mark.parametrize("count_down", [True, False])
def test_real_threads_random_operations_keep_every_rule(count_down):
    t, built, events = _stress(259, count_down)
    ids = {id(f) for f in built}
    a = [(s, f) for s, f in t.log if f[:1] == b"a"]
    ends = {id(f): s + len(f) * protocol.BYTE_S for s, f in a}
    paced = [(s, f) for s, f in a if id(f) in ids]
    assert len(paced) >= 5
    assert a[-1][1].endswith(b"002\x03")                      # the board ends on the stop telegram
    gaps = [y[0] - x[0] for x, y in zip(paced, paced[1:])]
    assert min(gaps) >= 0.055 - 0.0005, sorted(gaps)[:3]
    for prev, cur in zip(a, a[1:]):                           # after any other time telegram as well
        if id(cur[1]) in ids and id(prev[1]) not in ids:
            assert cur[0] - ends[id(prev[1])] >= 0.055 - 0.0005, (prev, cur)
    stops = [m for m, w in events if w == "stop"]
    starts = [m for m, w in events if w == "start"]
    for sm in stops:                                          # a stopped clock never ends on a running telegram
        nxt = min([x for x in starts if x > sm], default=float("inf"))
        win = [f for s, f in a if sm < s < nxt]
        if win and nxt - sm > 0.12:
            assert win[-1].endswith(b"002\x03"), (nxt - sm, win[-1])


# ---- #329: a stopped clock in the last minute blinks its digits -----------------------------------------------------
# Blank digits are "?" (0x3F), the code the original controller sends for a dark digit (the leading blank in every
# time telegram, and T1 "clear": a??????????, captures/2026-11-21_ascii_korrekte_polaritaet.md). No native blink is
# captured, so the engine alternates the stop telegram with a copy whose clock digits and [9] are blank, 0.5 s each.

def _blank(frame):
    """``frame`` with the four clock digits and [9] blank, everything else (lamp, timeout markers) as is."""
    return frame[:1] + b"????" + frame[5:9] + b"?" + frame[10:]


def stop_after(ft, b, e, q, start, run_s):
    """Start at ``start`` left, run ``run_s``, stop between two steps; returns (stop instant, time left at the stop)."""
    t_end = start_at(ft, b, start)
    run(ft, e, q, run_s)
    ft.t += 0.007
    b.stop_clock()
    return ft.t, t_end - ft.t


@pytest.mark.parametrize("count_down", [True, False])
def test_329_stop_in_the_last_minute_blinks_time_and_blank_every_half_second(sim, count_down):
    ft, b, e, q = sim
    if count_down:
        stop_at, left = stop_after(ft, b, e, q, 34.5, 0.23)
    else:
        t_end = ft.t + count_up(b, b.clock.period_length - 34.5)
        run(ft, e, q, 0.23)
        ft.t += 0.007
        b.stop_clock()
        stop_at, left = ft.t, t_end - ft.t
    run(ft, e, q, 3.0)
    after = [(s, f) for s, f in a_frames(q["xp"]) if s >= stop_at]
    h = protocol.last_minute_hundredths(left)
    on = f"a{h // 100}{h % 100:02d}=???{h % 100 // 10}?002\x03".encode()
    assert after[0][1] == on                                  # the stop telegram first, as before #329
    assert [f for _, f in after] == [on if i % 2 == 0 else _blank(on) for i in range(len(after))]   # time, blank, ...
    assert len(after) >= 6                                    # 3 s: about six half seconds
    gaps = [y - x for (x, _), (y, _) in zip(after, after[1:])]
    assert all(abs(g - 0.5) <= 1e-6 for g in gaps), gaps      # 0.5 s on, 0.5 s off (on the 50 ms step grid)
    assert all(f.endswith(b"002\x03") for _, f in after)      # the red stop lamp stays on in both phases


def test_329_start_ends_the_blink_at_once_and_resumes_the_hundredths(sim):
    ft, b, e, q = sim
    stop_at, left = stop_after(ft, b, e, q, 34.5, 0.23)
    run(ft, e, q, 0.7)                                        # the board is in the blank phase now
    blinks = [(s, f) for s, f in a_frames(q["xp"]) if s >= stop_at]
    assert blinks[-1][1][1:5] == b"????"
    blink_end = blinks[-1][0] + len(blinks[-1][1]) * protocol.BYTE_S
    want = protocol.last_minute_hundredths(left)
    b.start_clock()
    start = ft.t
    t_end = start + left
    run(ft, e, q, 1.5)
    resumed = [(s, f) for s, f in a_frames(q["xp"]) if s > blinks[-1][0]]
    assert resumed and all(last_minute_value(f) is not None for _, f in resumed)   # no blank, no stop telegram
    assert resumed[0][0] - start <= STEP_S + e._lastmin_interval() + 1e-6          # at once
    assert resumed[0][0] - blink_end >= e._lastmin_interval() - 1e-6              # the floor after a blink telegram
    v0 = last_minute_value(resumed[0][1])
    assert v0 <= want and want - v0 <= 10                     # goes on from the stop moment
    assert all(last_minute_value(f) / 100 <= t_end - s + 1e-9 for s, f in resumed)
    starts = [s for s, _ in resumed]
    assert min(y - x for x, y in zip(starts, starts[1:])) >= e._lastmin_interval() - 1e-6


def test_329_stop_above_one_minute_stays_static(sim):
    ft, b, e, q = sim
    stop_at, _ = stop_after(ft, b, e, q, 90.0, 0.23)
    run(ft, e, q, 3.0)
    after = [f for s, f in a_frames(q["xp"]) if s >= stop_at]
    assert after == [protocol.encode_time_stopped(90, 7)]     # one stop telegram (1:30 counting down, tenth 7), static


@pytest.mark.parametrize("final", [False, True])
def test_329_period_end_at_0_00_stays_static(sim, final):
    ft, b, e, q = sim
    b.intermission_s = 0                                      # no break countdown: the board keeps the 0:00
    if final:
        b.periods = 1                                         # the game ends: the final time stays
    start_at(ft, b, 1.0)
    run(ft, e, q, 4.0)
    xp = q["xp"].log
    i = next(i for i, (_, _, f) in enumerate(xp) if f == b"a?000=???0?002\x03")
    horn = [(k, f[:1]) for k, (_, _, f) in enumerate(xp) if f[:1] in (b"e", b"f")]
    # one blast: the board's "e" right before the sequence; the end of the game: three "f" blasts behind it (#424)
    assert [c for _, c in horn] == ([b"f"] * 3 if final else [b"e"]) and (horn[0][0] == i + 2 if final else horn[0][0] == i - 1)
    after = [f for _, _, f in xp[i:] if f[:1] == b"a"]
    assert after and after[0] == b"a?000=???0?002\x03"
    assert all(f[1:5] != b"????" for f in after)              # 0.00 at the end never blinks
    assert len(after) == 2                                    # the captured end sequence only: stop and dark repeat


def test_329_undo_of_a_period_end_keeps_0_00_static(sim):
    ft, b, e, q = sim
    b.intermission_s, b.periods = 0, 1
    start_at(ft, b, 1.0)
    run(ft, e, q, 1.5)
    assert b.phase == "final"
    b.undo_period_end()                                       # phase "game" again, the clock stopped at 0.00
    mark = ft.t
    run(ft, e, q, 2.0)
    after = [f for s, f in a_frames(q["xp"]) if s >= mark]
    assert all(f[1:5] != b"????" for f in after)              # 0.00 never blinks, also in a live period


def test_329_a_sudden_death_goal_in_the_last_minute_keeps_the_final_time_static(sim):
    ft, b, e, q = sim
    b.periods = 1
    start_at(ft, b, 0.5)
    run(ft, e, q, 1.0)                                        # the period and the game end tied
    b.start_overtime(minutes=5)
    start_at(ft, b, 40.0)
    run(ft, e, q, 0.3)
    b.set_score("home", b.home.score + 1)                     # sudden death: the game is over at 39.7 left
    assert b.phase == "final" and not b.clock.running
    mark = ft.t
    run(ft, e, q, 2.0)
    after = [f for s, f in a_frames(q["xp"]) if s >= mark]
    assert after and all(f[1:5] != b"????" for f in after)    # the final time stands still


def test_329_score_penalties_and_lamps_stay_steady_while_the_clock_blinks(sim):
    ft, b, e, q = sim
    b.set_clock_display(34.5)                                 # first: a penalty is locked to the game time
    b.add_penalty("home", 2, 17)
    b.home.timeouts_used = 1                                  # the "timeout taken" marker is a lamp too
    run(ft, e, q, 0.1)
    stop_at, _ = stop_after(ft, b, e, q, 34.5, 0.23)
    run(ft, e, q, 3.0)
    after = [f for s, f in a_frames(q["xp"]) if s >= stop_at]
    assert len(after) >= 6 and {f[1:5] == b"????" for f in after} == {True, False}   # it blinks
    assert {f[5:9] + f[10:] for f in after} == {b"=?8?" + b"?102\x03"}             # marker and stop lamp steady
    scores = [f for s, _, f in q["xp"].log if f[:1] == b"b" and s >= stop_at]
    assert scores == []                                       # the score is not touched by the blink
    pens = [f for s, _, f in q["xd"].log if s >= stop_at]
    assert pens and len(set(pens)) == 2                       # g and h, the same picture all the time
    assert all(f[5:7] == b"?2" for f in pens if f[:1] == b"g")
