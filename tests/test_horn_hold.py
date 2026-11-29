"""Manual horn held by the operator: press starts the "f" stream on the XP line, release stops it.

The panel holds a lease (hold id), renews it about every 250 ms and releases it on pointerup/keyup. The engine stops
the horn when no renewal came within the lease time, on release, on WebSocket disconnect of the holder and after the
hard cap of continuous sound; a short tap still sounds the minimum blast. Lease timing runs on an injected clock.
"""
import asyncio
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stadionuhr import protocol
from stadionuhr.engine import Engine, HornLeases
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport, Transport

HORN = protocol.HORN
TELEGRAM_STARTS = set(b"abefgh")   # the telegrams the controller may send on its lines


class StrictLine(Transport):
    """Like SerialTransport: refuses to send while TX is off, holds the line for the wire time of every byte, and
    accepts only whole telegrams (a known header, ETX at the end). Records (bytes, start, end) per frame."""

    def __init__(self, tx=True):
        super().__init__()
        self.tx = tx
        self.log: list[tuple[bytes, float, float]] = []
        self._lock = threading.Lock()

    @property
    def tx_enabled(self):
        return self.tx

    def send(self, data):
        if not self.tx:
            raise PermissionError("TX disabled")
        assert data and data[0] in TELEGRAM_STARTS and data.endswith(b"\x03"), data[:20]
        if data[:1] == b"f":
            assert data == HORN * (len(data) // 2), "a horn frame is nothing but back-to-back f ETX"
        with self._lock:
            t0 = time.monotonic()
            time.sleep(len(data) * protocol.BYTE_S)
            self.log.append((data, t0, time.monotonic()))

    def horn(self):
        return [(s, e) for d, s, e in self.log if d[:1] == b"f"]

    def horn_s(self):
        return sum(len(d) for d, *_ in self.log if d[:1] == b"f") * protocol.BYTE_S


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def wait_for(cond, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not cond():
        time.sleep(0.005)
    return cond()


def rig(**kw):
    """Engine on a strict XP line (plus a strict XD line that must never see a horn), lease clock faked."""
    xp, xd = StrictLine(), StrictLine()
    e = Engine(xp, Scoreboard(), auto_send=True, extra_lines={"xd": xd})
    clock = FakeClock()
    e.horn_leases = HornLeases(clock=clock, **kw)
    events: list[dict] = []
    e.add_listener(events.append)
    return e, xp, xd, clock, events


def keep(e, clock, ids, s, owner=None):
    """Hold ``ids`` for ``s`` fake seconds, renewed every 250 ms as the panel does."""
    for _ in range(round(s / 0.25)):
        clock.advance(0.25)
        for hid in ids:
            assert e.horn_hold(hid, owner) is True, hid


def holds(events):
    return [ev["on"] for ev in events if ev.get("type") == "horn_hold"]


def settle(e, xp, s=0.12):
    """Run steps in real time (the stream chains itself; steps start it and publish its state)."""
    end = time.monotonic() + s
    while time.monotonic() < end:
        e.step()
        time.sleep(0.02)


# ---- the stream on the wire --------------------------------------------------------------------------------
def test_hold_streams_continuous_horn_telegrams_on_the_xp_line():
    e, xp, xd, _clock, events = rig()
    settle(e, xp, 0.1)                                # the first time and score telegrams are out
    xp.log.clear()
    assert e.horn_hold("a") is True
    t0 = time.monotonic()
    end = t0 + 0.5
    while time.monotonic() < end:                     # the panel renews every 250 ms; here at every step
        e.horn_hold("a")
        e.step()
        time.sleep(0.02)
    horn = xp.horn()
    assert horn, "no horn telegrams on the XP line"
    gaps = [round(horn[i + 1][0] - horn[i][1], 4) for i in range(len(horn) - 1)]
    assert all(g < 0.01 for g in gaps), gaps          # back to back: the line never goes quiet while held
    assert xp.horn_s() > 0.35                         # it kept sounding the whole time (less the start latency)
    assert all(e_ - s <= Engine.HOLD_CHUNK_S + 0.02 for s, e_ in horn)   # small chunks: a release cuts in fast
    assert xd.horn() == []
    assert holds(events)[:1] == [True]
    assert e.state()["horn_hold"]["on"] is True
    e.horn_release("a")
    e.close()


def test_release_stops_the_stream_within_one_step():
    e, xp, _, clock, events = rig()
    e.horn_hold("a")
    settle(e, xp, 0.2)
    keep(e, clock, ["a"], 1.0)                         # past the minimum blast
    settle(e, xp, 0.1)
    assert xp.horn()
    released = time.monotonic()
    e.horn_release("a")
    e.step()
    settle(e, xp, 0.3)
    after = [(s, e_) for s, e_ in xp.horn() if s >= released]
    assert len(after) <= 1, after                      # at most the chunk already handed to the line
    last_end = xp.horn()[-1][1]
    assert last_end - released <= Engine.HOLD_CHUNK_S + 0.05 + 0.02   # one chunk plus one step
    assert holds(events)[-1] is False
    assert e.state()["horn_hold"]["on"] is False
    e.close()


def test_missing_renewals_stop_the_horn_after_the_lease_timeout():
    e, xp, _, clock, events = rig()
    e.horn_hold("a")
    settle(e, xp, 0.1)
    clock.advance(HornLeases.LEASE_S - 0.05)           # renewal late, but the lease is still alive
    e.step()
    assert e.horn_leases.wanted() is True
    clock.advance(0.1)                                 # no renewal within the lease time
    e.step()
    assert e.horn_leases.wanted() is False
    n = len(xp.horn())
    settle(e, xp, 0.25)
    assert len(xp.horn()) <= n + 1                     # the chunk on the wire ends, nothing follows
    assert holds(events) == [True, False]
    assert e.horn_hold("a") is False                   # a late renewal never restarts an expired lease
    e.step()
    assert e.horn_leases.wanted() is False
    e.close()


def test_hard_cap_of_continuous_sound():
    e, _xp, _, clock, events = rig()
    assert e.horn_hold("a")
    t = 0.0
    while t < HornLeases.CAP_S - 0.25:                 # renewed every 250 ms
        clock.advance(0.25)
        t += 0.25
        assert e.horn_hold("a") is True
        e.step()
        assert e.horn_leases.wanted() is True, t
    clock.advance(0.3)                                 # 10.05 s of continuous sound
    e.horn_hold("a")
    e.step()
    assert e.horn_leases.wanted() is False
    assert holds(events) == [True, False]
    clock.advance(0.25)
    assert e.horn_hold("a") is False                   # the operator still holds: no restart with the same id
    e.step()
    assert e.horn_leases.wanted() is False
    clock.advance(HornLeases.COOLDOWN_S)               # after the cool-down
    assert e.horn_hold("b") is True                    # a new press sounds again
    e.step()
    assert e.horn_leases.wanted() is True
    e.close()


def cap(leases, clock, hid="a"):
    """Hold ``hid`` (renewed every 250 ms) until the cap ends it. Returns the fake time the horn stopped."""
    assert leases.hold(hid) is True
    for _ in range(100):                               # bounded: the cap comes after 40 renewals
        clock.advance(0.25)
        leases.hold(hid)
        if not leases.wanted():
            return clock()
    raise AssertionError("the cap never ended the hold")


def test_a_capped_id_that_keeps_being_renewed_never_sounds_again():
    """review finding 1: the panel (HTTP fallback, or an object resting on HUPE) keeps renewing a capped id. The
    spent entry must not age out (it did after 120 s and the horn sounded another 10 s every ~130 s)."""
    clock = FakeClock()
    leases = HornLeases(clock=clock)
    cap(leases, clock)
    for i in range(1200):                              # 300 s of renewals every 250 ms
        clock.advance(0.25)
        assert leases.hold("a") is False, f"the capped id sounded again after {(i + 1) * 0.25:g} s"
        assert leases.wanted() is False


def test_after_the_cap_a_cooldown_refuses_every_press():
    """review finding 2 (owner default): after the cap no lease can sound for COOLDOWN_S; such presses are refused
    with reason "cooldown" and their ids are spent."""
    clock = FakeClock()
    leases = HornLeases(clock=clock)
    assert HornLeases.COOLDOWN_S == 2.0
    stopped = cap(leases, clock)
    clock.advance(0.1)
    assert leases.press("b") == "cooldown"
    assert leases.wanted() is False
    clock.t = stopped + HornLeases.COOLDOWN_S - 0.01
    assert leases.press("c") == "cooldown"
    assert leases.wanted() is False
    clock.t = stopped + HornLeases.COOLDOWN_S
    assert leases.press("b") == "ended"                # refused during the cool-down: spent for good
    assert leases.press("d") is None                   # a fresh press after the cool-down sounds
    assert leases.wanted() is True


def test_a_scripted_client_cannot_keep_the_horn_on():
    """A new id every 250 ms (never a renewal): the horn pauses COOLDOWN_S after every CAP_S."""
    clock = FakeClock()
    leases = HornLeases(clock=clock)
    on = 0
    for n in range(240 * 4):                           # 240 s, a fresh press every 250 ms
        leases.hold(f"s{n}")
        on += leases.wanted()
        clock.advance(0.25)
    duty = on / (240 * 4)
    assert duty <= HornLeases.CAP_S / (HornLeases.CAP_S + HornLeases.COOLDOWN_S) + 0.02, duty


def test_a_release_that_overtakes_its_press_spends_the_id():
    """review finding 3: an HTTP release that arrives before its press; the late press must not open an orphan
    lease (it sounded 0.7 s)."""
    clock = FakeClock()
    leases = HornLeases(clock=clock)
    leases.release("late")
    assert leases.press("late") == "ended"
    assert leases.wanted() is False
    assert leases.hold("other") is True                # any other press still works


def test_spent_ids_are_bounded_and_a_renewed_id_is_kept():
    """review finding 6: at most SPENT_MAX ids are remembered (least recently touched go first); an id that keeps
    being renewed is touched on every refusal, so the bound never forgets it."""
    clock = FakeClock()
    leases = HornLeases(clock=clock)
    assert HornLeases.SPENT_MAX == 4096
    leases.hold("held")
    leases.release("held")
    for i in range(5 * HornLeases.SPENT_MAX):          # a flood of releases of unknown ids
        leases.release(f"u{i}")
        if i % 500 == 0:
            clock.advance(0.25)
            assert leases.hold("held") is False        # still renewed: refused and touched
        assert len(leases._spent) <= HornLeases.SPENT_MAX
    assert leases.hold("held") is False
    assert "u0" not in leases._spent                    # the least recently touched ids went first
    assert leases.press(f"u{5 * HornLeases.SPENT_MAX - 1}") == "ended"


def test_a_spent_id_stays_spent_after_300_s_of_silence():
    """review finding 2: spent ids aged out after 120 s, so a renewal arriving later (a panel resuming, a replayed
    request) reopened a lease. Spent ids now leave only by the size bound."""
    clock = FakeClock()
    leases = HornLeases(clock=clock)
    leases.hold("released")
    leases.release("released")
    leases.hold("expired")
    clock.advance(1.0)
    assert leases.wanted() is False                    # "expired" ended (no renewal within LEASE_S)
    clock.advance(300.0)                               # nothing at all happens for 300 s
    assert leases.wanted() is False
    assert leases.press("released") == "ended"
    assert leases.press("expired") == "ended"
    assert leases.wanted() is False


def test_a_busy_refusal_spends_the_id():
    clock = FakeClock()
    leases = HornLeases(clock=clock)
    for i in range(HornLeases.MAX_LEASES):
        assert leases.press(f"h{i}") is None
    assert leases.press("x") == "busy"
    leases.release("h0")                               # room again, but "x" was refused: spent for good
    assert leases.press("x") == "ended"
    assert leases.press("y") is None


def sample(leases, clock, s, hid=None):
    """``s`` fake seconds in 50 ms steps (the engine step), ``hid`` renewed every 250 ms. wanted() per step."""
    on = []
    for tick in range(1, round(s / 0.05) + 1):
        clock.advance(0.05)
        if hid is not None and tick % 5 == 0:
            leases.press(hid)
        on.append(leases.wanted())
    return on


def runs_of_sound(on):
    """[(first index, length)] of the stretches where the horn sounded."""
    out, start = [], None
    for i, v in enumerate([*on, False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i - start))
            start = None
    return out


def test_release_and_an_immediate_new_press_continue_the_same_blast():
    """review finding 2: every release reset the continuous-sound counter, so a client that released and pressed
    again (new id) every 9 s kept the horn on for ever. Without QUIET_S of silence it is the same blast: capped at
    CAP_S, then the cool-down."""
    clock = FakeClock()
    leases = HornLeases(clock=clock)
    n, hid = 0, "c0"
    assert leases.press(hid) is None
    on = []
    for tick in range(1, 60 * 20 + 1):                 # 60 s, the engine samples wanted() every 50 ms
        clock.advance(0.05)
        if tick % 180 == 0:                            # every 9 s: release and a new press at once
            leases.release(hid)
            n += 1
            hid = f"c{n}"
            leases.press(hid)
        elif tick % 5 == 0:                            # renewals every 250 ms
            leases.press(hid)
        on.append(leases.wanted())
    runs = runs_of_sound(on)
    assert runs[0][0] == 0
    # the cap fires at the first engine step 10 s after the blast started (one 50 ms step of sampling, float drift)
    assert runs[0][1] * 0.05 < HornLeases.CAP_S + 0.05 + 1e-6, runs
    cool = round(HornLeases.COOLDOWN_S / 0.05)
    assert len(runs) > 1                               # later blasts come (fresh presses after the cool-down)
    for start, length in runs:
        assert length * 0.05 < HornLeases.CAP_S + 0.05 + 1e-6, runs
        assert not any(on[start + length:start + length + cool]), runs   # each blast is followed by the cool-down


def test_a_second_operator_taking_over_within_the_quiet_time_continues_the_blast():
    clock = FakeClock()
    leases = HornLeases(clock=clock)
    assert HornLeases.QUIET_S == 0.5
    assert leases.press("a") is None
    assert all(sample(leases, clock, 9.0, "a"))
    leases.release("a")
    assert not any(sample(leases, clock, 0.4))         # 0.4 s of silence
    assert leases.press("b") is None
    on = sample(leases, clock, 2.0, "b")
    assert on.index(False) * 0.05 <= 0.6 + 1e-9, on    # capped 10 s after a's press
    assert leases.press("c") == "cooldown"


def test_a_press_after_enough_silence_starts_a_fresh_blast():
    clock = FakeClock()
    leases = HornLeases(clock=clock)
    assert leases.press("a") is None
    assert all(sample(leases, clock, 9.0, "a"))
    leases.release("a")
    assert not any(sample(leases, clock, 0.6))         # 0.6 s of silence: the blast is over
    assert leases.press("b") is None
    assert all(sample(leases, clock, 9.5, "b"))        # a fresh blast: no cap 10 s after a's press
    on = sample(leases, clock, 1.0, "b")
    assert False in on                                 # capped 10 s after b's press


def test_a_press_after_silence_nobody_observed_still_starts_a_fresh_blast():
    """The engine did not step during the silence (stalled loop): the silence counts from the last time the horn
    was seen sounding, so the new press is a fresh blast and is not capped at once."""
    clock = FakeClock()
    leases = HornLeases(clock=clock)
    assert leases.press("a") is None
    assert all(sample(leases, clock, 3.0, "a"))
    leases.release("a")
    clock.advance(60.0)                                # no wanted() during 60 s of silence
    assert leases.press("n2") is None
    assert all(sample(leases, clock, 9.0, "n2"))       # sounds, no instant cap or cool-down


def test_cap_counts_continuous_sound_across_two_leases():
    e, *_, clock, _ = rig()
    e.horn_hold("a")
    for _ in range(20):                                # 5 s on a
        clock.advance(0.25)
        e.horn_hold("a")
    e.horn_hold("b")
    e.horn_release("a")
    for _ in range(19):                                # b takes over without a pause: still the same blast
        clock.advance(0.25)
        e.horn_hold("b")
        assert e.horn_leases.wanted() is True
    clock.advance(0.3)
    e.horn_hold("b")
    assert e.horn_leases.wanted() is False
    e.close()


def test_two_leases_horn_sounds_while_any_is_alive():
    e, _xp, _, clock, events = rig()
    e.horn_hold("a")
    e.horn_hold("b")
    keep(e, clock, ["a", "b"], 1.0)
    e.horn_release("a")
    e.step()
    assert e.horn_leases.wanted() is True              # b still holds
    clock.advance(0.5)
    e.horn_hold("b")
    clock.advance(0.5)                                 # a would have expired anyway, b renewed
    e.horn_hold("b")
    e.step()
    assert e.horn_leases.wanted() is True
    e.horn_release("b")
    e.step()
    assert e.horn_leases.wanted() is False
    assert holds(events) == [True, False]
    e.close()


def test_release_is_idempotent_and_unknown_ids_are_harmless():
    e, *_, clock, _events = rig()
    e.horn_release("never-held")
    e.horn_hold("a")
    keep(e, clock, ["a"], 1.0)
    e.horn_release("a")
    e.horn_release("a")
    e.step()
    assert e.horn_leases.wanted() is False
    assert e.horn_hold("a") is False                   # released ids stay spent (a stale renewal after release)
    e.close()


def test_disconnect_of_the_holder_stops_the_horn():
    e, *_, clock, _ = rig()
    me, other = object(), object()
    e.horn_hold("a", owner=me)
    e.horn_hold("b", owner=other)
    keep(e, clock, ["a", "b"], 1.0)                    # a renewal without owner keeps the lease's owner
    assert e.horn_release_owner(me) == 1
    assert e.horn_leases.wanted() is True              # the other operator still holds
    assert e.horn_release_owner(other) == 1
    assert e.horn_leases.wanted() is False
    e.close()


def test_short_tap_gives_the_minimum_blast():
    e, *_, clock, events = rig()
    e.horn_hold("a")
    e.horn_release("a")                                # released at once
    e.step()
    assert e.horn_leases.wanted() is True
    clock.advance(HornLeases.MIN_S - 0.05)
    e.step()
    assert e.horn_leases.wanted() is True
    clock.advance(0.06)
    e.step()
    assert e.horn_leases.wanted() is False
    assert holds(events) == [True, False]
    e.close()


class WireClockLine(StrictLine):
    """A strict line that moves the injected lease clock by the wire time of every frame, so the blast length depends on
    the bytes sent and never on how fast this (loaded) machine runs the threads."""

    def __init__(self, clock):
        super().__init__()
        self.clock = clock

    def send(self, data):
        super().send(data)
        self.clock.advance(len(data) * protocol.BYTE_S)


def test_short_tap_minimum_blast_on_the_wire():
    clock = FakeClock()
    xp = WireClockLine(clock)
    e = Engine(xp, Scoreboard(), auto_send=True)
    e.horn_leases = HornLeases(clock=clock)
    e.horn_hold("a")
    e.horn_release("a")
    settle(e, xp, 0.6)
    assert HornLeases.MIN_S - 0.02 <= xp.horn_s() <= HornLeases.MIN_S + Engine.HOLD_CHUNK_S + 0.02, xp.horn_s()
    e.close()


def test_hold_with_tx_off_sends_nothing_but_still_publishes():
    xp = StrictLine(tx=False)
    e = Engine(xp, Scoreboard(), auto_send=False)
    events: list[dict] = []
    e.add_listener(events.append)
    e.horn_hold("a")
    settle(e, xp, 0.1)
    assert xp.log == []
    assert holds(events) == [True]                     # the devices still play it
    e.horn_release("a")
    e.close()


def test_time_telegrams_still_go_out_while_the_horn_is_held():
    e, xp, _, _clock, _ = rig()
    e.board.set_clock_display(300)
    e.horn_hold("a")
    settle(e, xp, 0.1)
    xp.log.clear()
    e.board.set_clock_display(299)                     # the clock moves while the horn sounds
    for _ in range(5):
        e.horn_hold("a")
        e.step()
        time.sleep(0.03)
    assert wait_for(lambda: any(d[:1] == b"a" for d, *_ in xp.log), 1)
    assert xp.horn()                                   # and the horn goes on around it
    e.horn_release("a")
    e.close()


# ---- the routes ---------------------------------------------------------------------------------------------
class SlowLine(MockTransport):
    """A line that takes 0.5 s per frame: a request must never wait for it."""

    def send(self, data):
        time.sleep(0.5)
        super().send(data)


def make(transport=None, trusted=("testclient",)):
    engine = Engine(transport or MockTransport(), Scoreboard(), auto_send=True)
    return engine, TestClient(create_app(engine, "captures", trusted_hosts=set(trusted)))


def horn_frames(t):
    return [d for d in t.sent if d[:1] == b"f"]


def test_post_hold_and_release_drive_the_board():
    engine, client = make()
    with client:
        r = client.post("/api/horn/hold", json={"id": "p1", "on": True})
        assert r.status_code == 200 and r.json()["active"] is True
        assert wait_for(lambda: horn_frames(engine.transport), 2)
        r = client.post("/api/horn/hold", json={"id": "p1", "on": False})
        assert r.status_code == 200 and r.json()["active"] is False
        assert client.post("/api/horn/hold", json={"id": "p1", "on": False}).status_code == 200   # idempotent
        assert wait_for(lambda: not engine.horn_leases.wanted(), 2)
        r = client.post("/api/horn/hold", json={"id": "p1", "on": True})
        assert r.json()["active"] is False                # spent: no restart from a stale renewal


def test_post_hold_reports_why_a_press_was_refused():
    _, client = make()
    with client:
        assert client.post("/api/horn/hold", json={"id": "r1", "on": False}).json()["active"] is False
        r = client.post("/api/horn/hold", json={"id": "r1", "on": True}).json()
        assert r == {"id": "r1", "active": False, "reason": "ended"}   # released before its press: spent
        r = client.post("/api/horn/hold", json={"id": "r2", "on": True}).json()
        assert r == {"id": "r2", "active": True}
        client.post("/api/horn/hold", json={"id": "r2", "on": False})


def test_websocket_role_check_runs_off_the_event_loop():
    """review finding 5: auth.resolve may write config (touch_device, once a minute); it must not run on the
    event loop. A slow resolve must not hold up the event loop either."""
    engine, client = make()
    auth = client.app.state.auth
    real = auth.resolve
    where = []

    def spy(request):
        try:
            asyncio.get_running_loop()
            where.append("loop")
        except RuntimeError:
            where.append("thread")
        time.sleep(0.3)                                    # a slow fsync in touch_device
        return real(request)

    auth.resolve = spy
    with client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        engine.board.touch()
        ws.send_text(json.dumps({"type": "horn_hold", "id": "o1", "on": True}))
        t0 = time.monotonic()
        state_seen = False
        for _ in range(40):                                # bounded; the engine publishes on each change
            m = ws.receive_json()
            if m.get("type") == "horn_hold" and m.get("on"):
                state_seen = True
                break
        assert where == ["thread"], where
        assert state_seen
        ws.send_text(json.dumps({"type": "horn_hold", "id": "o1", "on": False}))
        assert wait_for(lambda: not engine.horn_leases._leases, 2)
        assert time.monotonic() - t0 < 2


def test_a_lease_message_in_flight_when_the_socket_closes_opens_nothing():
    """The role check runs in the threadpool, so a lease message can still be in flight when the connection ends
    (the handler is cancelled): it must not open a lease after the disconnect release."""
    engine, client = make()
    auth = client.app.state.auth
    real = auth.resolve
    entered = threading.Event()
    presses = []

    def slow(request):
        entered.set()
        time.sleep(0.3)
        return real(request)

    auth.resolve = slow
    real_press = engine.horn_leases.press
    engine.horn_leases.press = lambda hid, owner=None: presses.append(hid) or real_press(hid, owner)
    with client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_text(json.dumps({"type": "horn_hold", "id": "f1", "on": True}))
            assert entered.wait(2)
        time.sleep(0.5)                                    # the message in the threadpool has finished
        assert presses == []
        assert not engine.horn_leases._leases


def test_hold_routes_need_an_operator():
    engine, client = make(trusted=())
    with client:
        assert client.post("/api/horn/hold", json={"id": "v1", "on": True}).status_code == 401
        assert client.post("/api/horn", json={"pattern": "short"}).status_code == 401
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()                              # the initial state
            ws.send_text(json.dumps({"type": "horn_hold", "id": "v2", "on": True}))
            msgs = []
            while len(msgs) < 40 and not any(m.get("type") == "horn_hold_ended" for m in msgs):
                msgs.append(ws.receive_json())              # states every 200 ms keep it bounded
            ended = [m for m in msgs if m.get("type") == "horn_hold_ended"]
            assert ended and ended[0]["id"] == "v2" and ended[0]["reason"] == "operator", msgs
        assert engine.horn_leases.wanted() is False
        assert horn_frames(engine.transport) == []


def test_bad_hold_bodies_are_refused():
    _, client = make()
    with client:
        assert client.post("/api/horn/hold", json={"id": "", "on": True}).status_code == 422
        assert client.post("/api/horn/hold", json={"id": "x" * 65, "on": True}).status_code == 422
        assert client.post("/api/horn/hold", json={"id": "a b", "on": True}).status_code == 422


def test_websocket_hold_and_disconnect_stop_the_horn():
    engine, client = make()
    with client:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_text(json.dumps({"type": "horn_hold", "id": "w1", "on": True}))
            assert wait_for(lambda: horn_frames(engine.transport), 2)
            ws.send_text("not json")                       # ignored, the socket stays up
            ws.send_text(json.dumps({"type": "horn_hold", "id": "w1", "on": True}))
            assert wait_for(lambda: engine.horn_leases.wanted(), 1)
        # the socket closed while the horn was held (no release): it stops at once, not after the lease time
        assert wait_for(lambda: not engine.horn_leases._leases, HornLeases.LEASE_S / 2)
        n = len(horn_frames(engine.transport))
        time.sleep(0.6)                                    # past the minimum blast
        assert engine.horn_leases.wanted() is False
        assert len(horn_frames(engine.transport)) <= n + 15


def test_websocket_release_message():
    engine, client = make()
    with client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_text(json.dumps({"type": "horn_hold", "id": "w2", "on": True}))
        assert wait_for(lambda: engine.horn_leases.wanted(), 1)
        ws.send_text(json.dumps({"type": "horn_hold", "id": "w2", "on": False}))
        assert wait_for(lambda: not engine.horn_leases._leases, HornLeases.LEASE_S / 2)


def test_a_hold_request_never_waits_for_the_serial_line():
    _engine, client = make(SlowLine())
    with client:
        client.post("/api/horn/hold", json={"id": "s1", "on": True}).raise_for_status()
        time.sleep(0.15)                                   # the stream is on the slow line now
        t0 = time.monotonic()
        client.post("/api/horn/hold", json={"id": "s1", "on": True}).raise_for_status()
        client.post("/api/horn/hold", json={"id": "s1", "on": False}).raise_for_status()
        assert time.monotonic() - t0 < 0.3


def test_pattern_horn_still_works():
    engine, client = make()
    with client:
        client.post("/api/horn", json={"pattern": "short"}).raise_for_status()
        assert wait_for(lambda: horn_frames(engine.transport), 2)


# ---- the panel's lease controller (no DOM) --------------------------------------------------------------------
CHECK = Path(__file__).parent / "horn_hold_check.mjs"
MODULE = Path(__file__).parent.parent / "stadionuhr" / "web" / "panel" / "horn-hold.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_panel_horn_hold_controller():
    r = subprocess.run(["node", str(CHECK), str(MODULE)], capture_output=True, text=True, timeout=30,
                       stdin=subprocess.DEVNULL, check=False)
    assert r.returncode == 0, r.stdout + r.stderr


def test_lease_timing_is_the_agreed_contract():
    """Design decision: renew 250 ms (panel), lease 0.7 s, minimum blast 0.3 s, cap 10 s."""
    assert (HornLeases.LEASE_S, HornLeases.MIN_S, HornLeases.CAP_S) == (0.7, 0.3, 10.0)
    assert Engine.HOLD_CHUNK_S <= 0.05                 # a release stops within one engine step (50 ms)
