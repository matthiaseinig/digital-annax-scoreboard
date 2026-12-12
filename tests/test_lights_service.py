"""LightService on a fake clock, against the loopback simulator through the real TouchDriver (no lenient fake).

The worker thread is not started: each test feeds snapshots through the engine listener and calls ``step()``.
Covers the goal timelines, faceoff cut, cap, offline drop (never replayed late), late drop, reconnect cleanup of only
the Pi's own buttons, ownership hand-over to the operator, the master switch, Eisdisco and presets, and isolation
(the listener never touches the network).
"""
import copy
import time

import pytest

from stadionuhr.lights.driver import DriverError, TouchDriver
from stadionuhr.lights.service import (
    BACKOFF_FAST_S,
    BACKOFF_SLOW_S,
    MAX_LATE_S,
    LightError,
    LightService,
)
from stadionuhr.lights.settings import LightSettings
from stadionuhr.lights.sim import DaslightSimulator
from stadionuhr.state import Scoreboard

TORJUBEL = "c0ca0eb2-ecee-4e6d-88dc-92c62948e995"
LINKS = "ce53a294-d461-437d-9596-e42ea738c316"
RECHTS = "d2eaae77-16ab-4fe4-9939-8960c1f56ed1"
INTRO = "83272091-073b-4384-9b4c-a1f22b395c17"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


_ENGINE = Scoreboard().snapshot(0.0)        # the real engine's snapshot shape (2 penalty rows per team, never [])


def snap(home=0, guest=0, running=False, elapsed=300.0, period=1, phase="game", preset="DEB_SENIOR", periods=3,
         overtime=False, disco=False):
    """A snapshot with exactly the engine's shape (Scoreboard.snapshot plus the ``disco`` key Engine.state adds); only
    the fields the light rules read are set. The earlier hand-made dict had ``"penalties": []``, which the engine never
    publishes, and hid a dead new-game detection."""
    s = copy.deepcopy(_ENGINE)
    s["home"]["score"], s["guest"]["score"] = home, guest
    s["clock"].update(running=running, elapsed=elapsed, seconds=elapsed,
                      display=f"{int(elapsed) // 60:02d}:{int(elapsed) % 60:02d}", period_length=1200)
    s.update(phase=phase, period=period, periods=periods, preset=preset)
    s["overtime"]["active"] = overtime
    s["disco"] = {"active": disco}
    s["pregame"]["active"] = False              # a game under way (a fresh board is in pregame: docs/SPEC.md 4.10)
    return s


def test_snap_has_the_engine_shape():
    real = Scoreboard().snapshot(0.0)
    fake = snap()
    assert set(fake) == set(real) | {"disco"}
    for team in ("home", "guest"):
        assert fake[team]["penalties"] == real[team]["penalties"] and len(fake[team]["penalties"]) == 2
        assert set(fake[team]) == set(real[team])
    assert set(fake["clock"]) == set(real["clock"])


class Rig:
    def __init__(self, tmp_path, sim=None, **settings):
        self.sim = sim or DaslightSimulator()
        self.clk = Clock()
        self.settings = LightSettings(tmp_path)
        # every game preset starts with the automatic light off (#110): the rig's default game mode is switched on explicitly
        self.settings.update({"pc": {"host": "127.0.0.1"}, "auto": True, "presets": {"DEB_SENIOR": True}, **settings})
        self.svc = self.make()
        self.svc.step()                          # connects
        assert self.svc.connection == "online"
        self.feed(snap())                        # the detector's baseline

    def make(self):
        sim, clk = self.sim, self.clk
        return LightService(self.settings, clock=clk, driver_factory=lambda h: TouchDriver(
            h, sim.discovery_port, sim.tcp_port, timeout_s=1.0, probe_wait_s=0.3, read_timeout_s=1.0, clock=clk))

    def feed(self, state, step=True):
        self.svc.on_engine_event({"type": "state", "state": state})
        if step:
            self.svc.step()

    def at(self, dt):
        self.clk.t += dt
        self.svc.step()

    def sync(self):
        """Frames on one TCP stream are handled in order: a show.json request behind the presses returns only after
        the simulator applied them (no sleeping, no race)."""
        if self.svc.driver is not None and self.svc.driver.connected:
            self.svc.driver.refresh()

    def on(self):
        self.sync()
        return self.sim.on_buttons()

    def close(self):
        self.svc.close()
        self.sim.close()


@pytest.fixture
def rig(tmp_path):
    rigs = []

    def make(**kw):
        r = Rig(tmp_path, **kw)
        rigs.append(r)
        return r
    yield make
    for r in rigs:
        r.close()


def test_home_goal_p1_celebration_then_right_goal_until_faceoff(rig):
    r = rig()
    r.feed(snap(home=1))
    assert r.on() == ["Torjubel"]
    r.at(7.9)
    assert r.on() == ["Torjubel"]
    r.at(0.1)
    assert r.on() == ["Tor Rechts"]
    assert r.svc.status()["sequence"]["stage"] == "light"
    r.clk.t += 20
    r.feed(snap(home=1, running=True))          # faceoff
    assert r.on() == []
    assert r.svc.owned == set()
    r.sync()
    assert [u["controls"][0] for u in r.sim.updates] == [
        {"uuid": TORJUBEL, "state": "on"}, {"uuid": TORJUBEL, "state": "off"},
        {"uuid": RECHTS, "state": "on"}, {"uuid": RECHTS, "state": "off"}]


def test_goal_light_cap_and_switched_off(rig):
    r = rig()
    r.feed(snap(home=1, period=2))
    r.at(8)
    assert r.on() == ["Tor Links"]               # period 2: home attacks LEFT
    r.at(59.9)
    assert r.on() == ["Tor Links"]
    r.at(0.1)
    assert r.on() == [] and r.svc.owned == set()


def test_guest_goals_all_periods_and_overtime(rig):
    r = rig()
    want = {1: "Tor Links", 2: "Tor Rechts", 3: "Tor Links", 4: "Tor Links"}
    for score, (period, label) in enumerate(want.items(), start=1):
        r.feed(snap(guest=score - 1, period=period, elapsed=10.0), step=False)   # new period baseline
        r.feed(snap(guest=score, period=period, elapsed=10.0, overtime=period == 4))
        assert r.on() == [label], period
        r.clk.t += 5
        r.feed(snap(guest=score, period=period, elapsed=10.0, running=True, overtime=period == 4))
        assert r.on() == [], period
        r.feed(snap(guest=score, period=period, elapsed=12.0, overtime=period == 4))


def test_side_flip_and_overtime_switch_setting(rig):
    r = rig(home_starts_left=False)
    r.feed(snap(guest=1))
    assert r.on() == ["Tor Rechts"]
    r.svc.settings.update({"home_starts_left": True, "ot_side": "switch"})
    r.clk.t += 1
    r.feed(snap(guest=1, running=True))
    r.feed(snap(guest=1, period=4, elapsed=10.0), step=False)
    r.feed(snap(guest=2, period=4, elapsed=10.0, overtime=True))
    assert r.on() == ["Tor Rechts"]              # OT switched: home defends RIGHT, guest scores there


def test_goal_taken_back_switches_its_light_off(rig):
    r = rig()
    r.feed(snap(home=1))
    assert r.on() == ["Torjubel"]
    r.clk.t += 1
    r.feed(snap(home=0))                        # a mis-tap corrected with "-"
    assert r.on() == [] and r.svc.rules.active() is None
    r.feed(snap(home=0, guest=1))
    assert r.on() == ["Tor Links"]
    r.feed(snap(home=1, guest=1))
    assert r.on() == ["Torjubel"]
    r.feed(snap(home=1, guest=0))               # the other team's goal taken back does not end this one
    assert r.on() == ["Torjubel"]


def test_guest_goal_light_can_be_switched_off(rig):
    r = rig(guest_goal_light=False)
    r.feed(snap(guest=1))
    assert r.on() == []


def test_offline_goal_is_dropped_and_never_replayed(rig):
    r = rig()
    r.sim.set_fault("refuse")
    r.sim.drop_clients()
    r.at(3.1)                                    # the poll finds the session gone
    assert r.svc.connection == "offline"
    st = r.svc.status()
    assert st["warning"] == "offline" and st["configured"]
    r.feed(snap(home=1))
    assert r.svc.dropped == 1 and r.svc.dropped_last == "goal_home"
    r.sim.set_fault("refuse", False)
    r.at(BACKOFF_FAST_S)
    assert r.svc.connection == "online"
    r.at(10)
    assert r.on() == [] and not any(u["controls"][0]["uuid"] == TORJUBEL for u in r.sim.updates)   # on() synced


def test_backoff_fast_then_slow(rig):
    r = rig()
    r.sim.set_fault("refuse")
    r.sim.drop_clients()
    r.at(3.1)
    first = r.svc._next_connect - r.clk.t
    assert first == pytest.approx(BACKOFF_FAST_S)
    r.clk.t += 61
    r.svc.step()
    assert r.svc._next_connect - r.clk.t == pytest.approx(BACKOFF_SLOW_S)


def test_late_snapshot_is_dropped(rig):
    r = rig()
    r.feed(snap(home=1), step=False)
    r.at(MAX_LATE_S + 0.5)                       # the worker was busy: the goal is too late to light
    assert r.on() == [] and r.svc.dropped == 1


def test_reconnect_switches_off_only_the_pis_buttons(rig):
    r = rig()
    r.feed(snap(home=1))
    r.sim.set_state(INTRO, True)                 # the operator on the phone
    assert sorted(r.on()) == ["Intro", "Torjubel"]
    r.sim.set_fault("refuse")
    r.sim.drop_clients()
    r.at(3.1)
    assert r.svc.connection == "offline" and r.svc.rules.active() is None
    r.sim.set_fault("refuse", False)
    r.at(BACKOFF_FAST_S)
    assert r.svc.connection == "online"
    assert r.on() == ["Intro"] and r.svc.owned == set()
    r.at(10)
    assert r.on() == ["Intro"]                   # the celebration's goal light is not replayed either


def test_restart_switches_off_a_button_left_on(rig, tmp_path):
    r = rig()
    r.feed(snap(home=1))
    assert r.on() == ["Torjubel"]
    r.svc.close()                                # the Pi restarts mid-celebration (simulator keeps running)
    r.svc = r.make()
    assert r.svc.owned == {TORJUBEL}
    r.svc.step()
    assert r.svc.connection == "online" and r.on() == []
    assert LightSettings(tmp_path).owned() == []


def test_operator_switching_off_takes_ownership_away(rig):
    r = rig()
    r.feed(snap(home=1))
    r.at(1)                                      # confirm poll: seen on
    r.sim.set_state(TORJUBEL, False)
    r.at(3.1)                                    # the poll sees it off
    assert TORJUBEL not in r.svc.owned
    r.sim.set_state(TORJUBEL, True)              # and on again by the operator
    n = len(r.sim.updates)
    r.at(5)                                      # the celebration ends: the Pi must not switch the operator's off
    assert "Torjubel" in r.on()
    r.sync()
    assert all(u["controls"][0]["uuid"] != TORJUBEL for u in r.sim.updates[n:])


def test_master_switch_disco_and_preset_block_rules(rig):
    r = rig(auto=False)
    r.feed(snap(home=1))
    assert r.on() == [] and r.svc.dropped == 0 and r.svc.status()["block"] == "off"
    r.svc.settings.update({"auto": True})
    r.feed(snap(home=2, disco=True))
    assert r.on() == [] and r.svc.status()["block"] == "disco"
    r.feed(snap(home=3, preset="DEB_U11_A"), step=False)
    r.feed(snap(home=3, preset="DEB_U11_A"))
    r.feed(snap(home=4, preset="DEB_U11_A"))
    assert r.on() == [] and r.svc.status()["block"] == "preset"


def test_master_switch_off_ends_a_running_sequence(rig):
    r = rig()
    r.feed(snap(guest=1))
    assert r.on() == ["Tor Links"]
    before = r.settings.get()
    after = r.settings.update({"auto": False})
    r.svc.settings_changed(before, after)
    r.svc.step()
    assert r.on() == []


def test_manual_press_toggle_confirm_and_all_off(rig):
    r = rig()
    s = r.settings.get()
    fut = r.svc._op_press(r.clk.t, s, INTRO)     # toggle: off -> on
    assert not fut.done()
    r.at(0.8)
    assert fut.result(0) == {"uuid": INTRO, "on": True, "result": "confirmed"}
    fut = r.svc._op_role(r.clk.t, s, "cue_warriors_mh", on=True)
    r.at(0.8)
    assert fut.result(0)["result"] == "confirmed"
    r.sim.set_state(RECHTS, True)                # the operator's own scene stays on
    assert r.svc._op_all_off(r.clk.t, s) == {"switched_off": 2}
    assert r.on() == ["Tor Rechts"]


def test_unconfirmed_press_is_reported(rig):
    r = rig()
    r.sim.set_fault("ignore_presses")
    fut = r.svc._op_press(r.clk.t, r.settings.get(), INTRO, True)
    r.at(0.8)
    assert fut.result(0)["result"] == "unconfirmed" and r.svc.unconfirmed == 1


def test_test_press_switches_back_after_hold(rig):
    r = rig()
    fut = r.svc._op_role(r.clk.t, r.settings.get(), "goal_left", test=True)
    r.at(0.8)
    assert fut.result(0)["result"] == "confirmed" and r.on() == ["Tor Links"]
    r.at(2.3)
    assert r.on() == []


def test_unmapped_role_and_label_rematch(rig):
    r = rig(mapping={"celebration": {"uuid": "gone-uuid", "label": "Torjubel"}})
    assert r.svc.resolve_role("celebration") == TORJUBEL          # uuid gone: matched again by label
    r.svc.settings.update({"mapping": {"celebration": {"uuid": None, "label": "Gibt es nicht"}}})
    assert r.svc.resolve_role("celebration") is None
    with pytest.raises(LightError) as e:
        r.svc._op_role(r.clk.t, r.settings.get(), "celebration", on=True)
    assert e.value.code == "unmapped"
    r.feed(snap(home=1))
    assert r.on() == []


def test_offline_press_is_refused(rig):
    r = rig()
    r.sim.set_fault("refuse")
    r.sim.drop_clients()
    r.at(3.1)
    with pytest.raises(LightError) as e:
        r.svc._op_press(r.clk.t, r.settings.get(), INTRO, True)
    assert e.value.code == "offline" and e.value.status == 503


def test_listener_only_enqueues(tmp_path):
    """The engine listener does no I/O: with the simulator stalled, a burst of snapshots returns at once, and an
    overflow makes the detector resync instead of guessing."""
    with DaslightSimulator() as sim:
        sim.set_fault("stall")
        settings = LightSettings(tmp_path)
        settings.update({"pc": {"host": "127.0.0.1"}, "auto": True})
        svc = LightService(settings, driver_factory=lambda h: TouchDriver(h, sim.discovery_port, sim.tcp_port))
        states = [snap(home=i) for i in range(500)]     # built first: only the listener is timed
        t0 = time.perf_counter()
        for st in states:
            svc.on_engine_event({"type": "state", "state": st})
        assert time.perf_counter() - t0 < 0.1
        assert len(svc._states) <= 64 and svc._resync
        svc.on_engine_event({"type": "frame"})
        svc.close()


def test_engine_state_carries_the_small_status(tmp_path):
    class FakeEngine:
        def __init__(self):
            self.listeners = []

        def state(self):
            return {"clock": {}}

        def add_listener(self, fn):
            self.listeners.append(fn)

    e = FakeEngine()
    svc = LightService(LightSettings(tmp_path))
    svc.attach(e)
    assert e.state()["lights"] == {"configured": False, "connection": "unconfigured", "auto": False, "block": "off",
                                   "owned": 0, "warning": None, "game_light": False}
    assert e.listeners == [svc.on_engine_event]


# ---- review finding: operator's buttons, never late, blocks, rate limit -------------------------

def _pressed(r, uuid, since=0):
    r.sync()
    return [u["controls"][0]["state"] for u in r.sim.updates[since:] if u["controls"][0]["uuid"] == uuid]


def test_goal_light_the_operator_lit_is_neither_pressed_nor_owned(rig):
    """Finding 1: the operator ran "Tor Rechts" from the laptop; a home goal must not adopt it (and switch it off at
    the faceoff)."""
    r = rig()
    r.sim.set_state(RECHTS, True)
    r.at(3.1)                                    # the poll sees the operator's scene
    r.feed(snap(home=1))
    r.at(8)                                      # celebration over: the goal light would be Tor Rechts
    assert RECHTS not in r.svc.owned
    r.clk.t += 5
    r.feed(snap(home=1, running=True))           # faceoff
    assert "Tor Rechts" in r.on() and _pressed(r, RECHTS) == []


def test_celebration_the_operator_runs_is_not_adopted(rig):
    r = rig()
    r.sim.set_state(TORJUBEL, True)
    r.at(3.1)
    r.feed(snap(home=1))
    assert TORJUBEL not in r.svc.owned
    r.at(8)                                      # end of the hold: the operator's Torjubel stays on
    assert "Torjubel" in r.on() and _pressed(r, TORJUBEL) == []


def test_manual_on_press_of_a_lit_button_is_not_owned(rig):
    """Finding 1 via POST /api/light/press {on: true}: then "Licht aus" must leave the operator's scene on."""
    r = rig()
    r.sim.set_state(INTRO, True)
    r.at(3.1)
    fut = r.svc._op_press(r.clk.t, r.settings.get(), INTRO, True)
    r.at(0.8)
    assert fut.result(0)["result"] == "confirmed" and INTRO not in r.svc.owned
    assert r.svc._op_all_off(r.clk.t, r.settings.get()) == {"switched_off": 0}
    assert r.on() == ["Intro"]


def test_goal_light_is_not_lit_over_the_operators_opposite_goal_light(rig):
    """Finding 1, bank: Tor Links and Tor Rechts share a bank, lighting one switches the other off in Daslight."""
    r = rig()
    r.sim.set_state(RECHTS, True)
    r.at(3.1)
    r.feed(snap(guest=1))                        # P1 guest goal: Tor Links would replace the operator's Tor Rechts
    assert _pressed(r, LINKS) == [] and r.svc.owned == set()


def test_second_goal_relights_the_pis_own_light(rig):
    r = rig()
    r.feed(snap(guest=1))
    r.at(1)
    r.feed(snap(guest=2))                        # the Pi's own Tor Links: off then on again, still the Pi's
    assert _pressed(r, LINKS) == ["on", "off", "on"] and r.svc.owned == {LINKS}


def test_goal_enqueued_while_offline_is_not_pressed_after_a_reconnect(rig):
    """Finding 2: the goal arrived while Daslight was offline; "Neu verbinden" in the same step must not light it."""
    r = rig()
    r.sim.set_fault("refuse")
    r.sim.drop_clients()
    r.at(3.1)
    assert r.svc.connection == "offline"
    r.feed(snap(home=1), step=False)
    r.sim.set_fault("refuse", False)
    r.clk.t += 0.5                               # well inside MAX_LATE_S: only the offline rule can drop it
    r.svc._cmds.put(("reconnect", {}, None))
    r.svc.step()
    assert r.svc.connection == "online"
    assert _pressed(r, TORJUBEL) == [] and r.svc.dropped == 1


def test_goal_behind_a_slow_command_in_the_same_step_is_dropped(rig):
    """Finding 2: lateness is judged on the clock right before the press, not once per step."""
    r = rig()
    drv = r.svc.driver
    orig = drv.press

    def slow_press(uuid, on):
        orig(uuid, on)
        r.clk.t += 5.0                           # a send that blocked for its socket timeout
    drv.press = slow_press
    r.feed(snap(home=1), step=False)
    r.svc._cmds.put(("press", {"uuid": INTRO, "on": True}, None))
    r.svc.step()
    assert _pressed(r, TORJUBEL) == [] and r.svc.dropped == 1


def test_goal_behind_a_reconnect_in_the_same_step_is_dropped(rig):
    """Finding 2 as proven: goal queued, then "Neu verbinden" takes 5 s; the light must not come 5 s late."""
    r = rig()
    orig = r.svc.driver_factory

    def slow_factory(host):
        r.clk.t += 5.0
        return orig(host)
    r.svc.driver_factory = slow_factory
    r.feed(snap(home=1), step=False)
    r.svc._cmds.put(("reconnect", {}, None))
    r.svc.step()
    assert r.svc.connection == "online"
    assert _pressed(r, TORJUBEL) == [] and r.svc.dropped == 1


def test_post_celebration_light_is_dropped_when_the_worker_was_late(rig):
    r = rig()
    r.feed(snap(home=1))
    r.at(8 + MAX_LATE_S + 0.5)                   # the worker stalled past the end of the hold
    assert r.on() == [] and _pressed(r, RECHTS) == [] and r.svc.dropped == 1
    assert r.svc.rules.active() is None


@pytest.mark.parametrize("blocked", [{"disco": True}, {"phase": "shootout"}])
def test_block_started_during_the_celebration_stops_the_goal_light(rig, blocked):
    """Finding 3: Eisdisco or the shootout started within the hold: no goal light after the Torjubel."""
    r = rig()
    r.feed(snap(home=1))
    r.clk.t += 2
    r.feed(snap(home=1, **blocked))
    r.at(6)
    assert r.on() == [] and _pressed(r, RECHTS) == [] and r.svc.rules.active() is None


def test_preset_switched_off_during_the_celebration_stops_the_goal_light(rig):
    r = rig()
    r.feed(snap(home=1))
    r.clk.t += 2
    r.svc.settings.update({"presets": {"DEB_SENIOR": False}})
    r.at(6)
    assert r.on() == [] and _pressed(r, RECHTS) == []


def test_off_press_of_a_pi_button_is_not_refused_by_the_rate_limit(rig):
    """Finding 5: a refused off-press was never retried, the Pi's scene stayed on."""
    r = rig()
    r.feed(snap(home=1))
    assert r.on() == ["Torjubel"]
    r.svc._presses.extend([r.clk.t] * 9)        # ten presses in this second
    r.feed(snap(home=1, running=True))           # faceoff in the same second
    assert r.on() == [] and r.svc.owned == set()


# ---- design decision: light automation is opt-in per game ----------------------------------------------
# A new game is the server's explicit call (``new_game()`` from "Neues Spiel" and a preset pick), never inferred from
# the board: a corrected clock, a corrected goal, a restart or a restore look the same on the board.

def board_snap(board, t):
    """The real engine snapshot of ``board`` (plus the ``disco`` key Engine.state adds)."""
    return {**board.snapshot(t), "disco": {"active": False}}


def test_fresh_install_master_is_off(tmp_path):
    assert LightSettings(tmp_path).get()["auto"] is False
    assert LightService(LightSettings(tmp_path)).status()["auto"] is False


def test_new_game_switches_the_master_off_and_ends_the_pis_light(rig):
    r = rig()
    r.feed(snap(guest=1))
    assert r.on() == ["Tor Links"]
    r.sim.set_state(INTRO, True)                 # the operator's own scene
    r.clk.t += 1
    r.svc.new_game()                             # "Neues Spiel"
    assert r.settings.get()["auto"] is False     # at once, before the worker runs
    r.svc.step()
    assert r.svc.status()["block"] == "off" and r.svc.rules.active() is None
    assert r.on() == ["Intro"] and r.svc.owned == set()
    r.clk.t += 1
    r.feed(snap(elapsed=0.0, running=True))      # faceoff of the new game
    r.feed(snap(home=1, elapsed=30.0))
    assert r.on() == ["Intro"]


def test_new_game_leaves_a_scene_started_from_the_licht_page_on(rig):
    """Only the goal sequence ends: an Einlauf scene the Pi started on the operator's tap keeps running."""
    r = rig()
    fut = r.svc._op_press(r.clk.t, r.settings.get(), INTRO, True)
    r.at(0.8)
    assert fut.result(0)["result"] == "confirmed" and r.svc.owned == {INTRO}
    r.svc.new_game()
    r.svc.step()
    assert r.on() == ["Intro"] and r.settings.get()["auto"] is False


def test_new_game_while_offline_switches_the_master_off_and_presses_nothing(rig):
    r = rig()
    r.sim.set_fault("refuse")
    r.sim.drop_clients()
    r.at(3.1)
    assert r.svc.connection == "offline"
    n = len(r.sim.updates)
    r.svc.new_game()
    r.svc.step()
    assert r.settings.get()["auto"] is False and r.sim.updates[n:] == []


def test_master_switched_on_for_the_new_game_survives_the_faceoff(rig):
    r = rig()
    r.svc.new_game()
    r.svc.step()
    assert r.settings.get()["auto"] is False
    r.settings.update({"auto": True})            # the operator opts in for this game, before the faceoff
    r.clk.t += 1
    r.feed(snap(running=True, elapsed=0.0))
    r.feed(snap(running=False, elapsed=40.0))
    r.feed(snap(home=1, elapsed=40.0))
    assert r.settings.get()["auto"] is True and r.on() == ["Torjubel"]


def test_master_on_survives_a_period_change(rig):
    r = rig()
    r.feed(snap(elapsed=1200.0), step=False)
    r.feed(snap(phase="intermission", elapsed=1200.0))
    r.feed(snap(period=2, elapsed=0.0))
    r.feed(snap(period=2, elapsed=0.0, running=True))
    r.feed(snap(period=2, elapsed=5.0, guest=1))
    assert r.settings.get()["auto"] is True and r.on() == ["Tor Rechts"]


def test_master_on_survives_a_restart_on_a_fresh_board(rig):
    """A service restart leaves the persisted master as it was, even when the first snapshot is a fresh board (the
    saved game is restored by the operator afterwards)."""
    r = rig()
    r.svc.close()
    r.svc = r.make()
    r.svc.step()
    r.feed(board_snap(Scoreboard(), time.monotonic()))
    assert r.settings.get()["auto"] is True
    r.feed(snap(home=2, elapsed=600.0))          # the restored game
    r.feed(snap(home=3, elapsed=600.0))
    assert r.settings.get()["auto"] is True and r.on() == ["Torjubel"]


def test_false_start_corrected_to_zero_keeps_the_master_on(rig):
    """Faceoff, then the clock is set back to 0:00 at 0:0 in period 1 (a false start): the board looks fresh, the
    game is the same."""
    r = rig()
    b = Scoreboard()
    r.feed(board_snap(b, time.monotonic()))
    b.start_clock()
    r.clk.t += 1
    r.feed(board_snap(b, time.monotonic() + 4.0))
    b.stop_clock()
    b.set_clock_display(0)
    fresh = board_snap(b, time.monotonic())
    assert fresh["clock"]["elapsed"] == 0 and not fresh["clock"]["running"] and fresh["period"] == 1
    r.feed(fresh)
    assert r.settings.get()["auto"] is True
    b.start_clock()
    r.clk.t += 1
    r.feed(board_snap(b, time.monotonic() + 10.0))
    b.goal("home", 1)
    r.feed(board_snap(b, time.monotonic() + 20.0))
    assert r.on() == ["Torjubel"]


def test_goal_corrected_to_zero_before_the_faceoff_keeps_the_master_on(rig):
    r = rig()
    b = Scoreboard()
    r.feed(board_snap(b, time.monotonic()))
    b.goal("guest", 1)                           # a mis-tap before the faceoff
    r.feed(board_snap(b, time.monotonic()))
    assert r.on() == []                          # pregame (docs/SPEC.md 4.10): no goal light before the faceoff
    r.clk.t += 1
    b.set_score("guest", 0)                      # corrected: the board is a fresh game again
    r.feed(board_snap(b, time.monotonic()))
    assert r.settings.get()["auto"] is True
    r.clk.t += 1
    b.begin_game()                               # "Spiel beginnen": the automation applies from here
    r.feed(board_snap(b, time.monotonic()))
    b.goal("guest", 1)
    r.feed(board_snap(b, time.monotonic()))
    assert r.on() == ["Tor Links"]


def test_eisdisco_is_not_a_new_game(rig):
    r = rig()
    r.feed(snap(disco=True))
    r.feed(snap(disco=False))
    assert r.settings.get()["auto"] is True


# ---- review finding 2: the 3 s poll window, reconnect during the hold ---------------------------------------------

def _to_one_second_before_the_hold_ends(r):
    r.feed(snap(home=1))                         # Torjubel for 8 s, then Tor Rechts (P1 home)
    assert r.on() == ["Torjubel"]
    r.at(0.8)                                    # confirm poll
    r.at(3.0)
    r.at(3.0)                                    # 6.8 s: the last regular poll before the end of the hold
    r.clk.t += 0.2                               # 7.0 s: no step, no poll until the hold ends at 8.0 s


def test_operator_lights_the_goal_light_one_second_before_the_hold_ends(rig):
    """The operator lit Tor Rechts after the last poll: the Pi re-reads the show right before its press, so it
    neither presses Tor Rechts nor takes it over (and does not switch it off at the faceoff)."""
    r = rig()
    _to_one_second_before_the_hold_ends(r)
    r.sim.set_state(RECHTS, True)
    n = len(r.sim.updates)
    r.at(1.0)                                    # the hold ends
    assert RECHTS not in r.svc.owned and _pressed(r, RECHTS, n) == []
    r.clk.t += 5
    r.feed(snap(home=1, running=True))           # faceoff
    assert r.on() == ["Tor Rechts"] and _pressed(r, RECHTS, n) == []


def test_operator_lights_the_other_goal_light_one_second_before_the_hold_ends(rig):
    """Bank: Tor Links lit by the operator after the last poll; lighting Tor Rechts would switch it off."""
    r = rig()
    _to_one_second_before_the_hold_ends(r)
    r.sim.set_state(LINKS, True)
    n = len(r.sim.updates)
    r.at(1.0)
    assert _pressed(r, RECHTS, n) == [] and r.on() == ["Tor Links"] and r.svc.owned == set()


def test_pre_press_reread_failing_means_offline_and_no_press(rig):
    r = rig()
    _to_one_second_before_the_hold_ends(r)
    drv = r.svc.driver
    n = len(r.sim.updates)
    orig = drv.refresh

    def broken_refresh():
        drv.refresh = orig
        raise DriverError("offline", "show.json kam nicht")
    drv.refresh = broken_refresh
    r.at(1.0)
    assert r.svc.connection == "offline" and r.svc.rules.active() is None
    assert _pressed(r, RECHTS, n) == [] and RECHTS not in r.svc.owned


def test_new_game_during_the_pre_press_reread_presses_nothing(rig):
    """"Neues Spiel" (master off) lands while the worker re-reads the show before its press: the block is checked
    again after the re-read, so the goal light is not pressed (it used to flash on, then off)."""
    r = rig()
    _to_one_second_before_the_hold_ends(r)
    drv = r.svc.driver
    n = len(r.sim.updates)
    orig = drv.refresh

    def refresh_then_new_game():
        drv.refresh = orig
        out = orig()
        r.svc.new_game()                          # request thread, mid re-read
        return out
    drv.refresh = refresh_then_new_game
    r.at(1.0)
    assert _pressed(r, RECHTS, n) == [] and RECHTS not in r.svc.owned


def test_reconnect_during_the_hold_lights_no_goal_light_later(rig):
    """"Neu verbinden" during the Torjubel: the sequence ends like on the offline path; no goal light after the hold,
    and the Pi's Torjubel is switched off by the reconnect cleanup."""
    r = rig()
    r.feed(snap(home=1))
    assert r.on() == ["Torjubel"]
    r.clk.t += 2
    r.svc._cmds.put(("reconnect", {}, None))
    r.svc.step()
    assert r.svc.connection == "online" and r.svc.rules.active() is None
    r.at(6.5)
    r.at(60)
    assert r.on() == [] and _pressed(r, RECHTS) == [] and r.svc.owned == set()


def test_offline_with_master_on_presses_nothing_and_never_replays(rig):
    r = rig()
    r.sim.set_fault("refuse")
    r.sim.drop_clients()
    r.at(3.1)
    n = len(r.sim.updates)
    r.feed(snap(home=1))
    r.feed(snap(home=1, guest=1))
    st = r.svc.status()
    assert st["connection"] == "offline" and st["warning"] == "offline" and st["sequence"] is None
    r.sim.set_fault("refuse", False)
    r.at(BACKOFF_FAST_S)
    assert r.svc.connection == "online"
    r.at(8)
    r.at(60)
    r.sync()
    assert r.sim.updates[n:] == [] and r.on() == []


# ---- the penalty bench light is manual (#107): automation housekeeping never touches it, "Licht aus" does -----------
def _bench_rig(rig):
    r = rig(mapping={"bench_home": {"uuid": INTRO, "label": "Intro"}})     # any show button stands in for the bench
    fut = r.svc._op_role(r.clk.t, r.settings.get(), "bench_home", on=True)
    r.at(0.8)
    assert fut.result(0)["result"] == "confirmed"
    return r


def test_bench_light_survives_the_reconnect_cleanup(rig):
    r = _bench_rig(rig)
    assert INTRO not in r.svc.owned and INTRO in r.svc.manual
    r.sim.set_fault("refuse")
    r.sim.drop_clients()
    r.at(3.1)
    assert r.svc.connection == "offline"
    r.sim.set_fault("refuse", False)
    r.at(BACKOFF_FAST_S)
    assert r.svc.connection == "online"
    assert r.on() == ["Intro"]                   # the bench light stays on
    r.at(10)
    assert r.on() == ["Intro"]


def test_bench_light_does_not_count_toward_max_owned(rig):
    r = _bench_rig(rig)
    r.svc.owned.update({LINKS, RECHTS})          # two Pi scenes on: with the bench light that would be the cap
    r.feed(snap(home=1))
    assert TORJUBEL in r.svc.owned and "Torjubel" in r.on()


def test_all_off_switches_the_bench_light_off(rig):
    r = _bench_rig(rig)
    assert r.svc._op_all_off(r.clk.t, r.settings.get()) == {"switched_off": 1}
    assert r.on() == [] and not r.svc.manual


def _played(home, guest, phase="game"):
    """A game under way in the last period (no longer the untouched board), or over by "Spiel beenden"."""
    s = snap(home=home, guest=guest, period=3, phase=phase)
    s["pristine"] = False
    s["final_reason"] = "end_game" if phase == "final" else None
    return s


def _final(home, guest):
    return _played(home, guest, "final")


def test_ac1_349_a_home_win_runs_the_torjubel_for_5_s_then_off_and_a_loss_runs_nothing(rig):
    r = rig()
    r.feed(_played(2, 1))                       # the score before the end (a jump from the baseline: no goal light)
    assert r.on() == []
    r.feed(_final(2, 1))                        # "Spiel beenden": a home win
    assert r.on() == ["Torjubel"]
    r.at(4.9)
    assert r.on() == ["Torjubel"]
    r.at(0.1)
    assert r.on() == []                         # off after 5 s, no goal light: the game is over
    r.at(60)
    assert r.on() == [] and r.svc.owned == set()
    r.feed(_final(2, 1))
    r.feed(_played(2, 1))                       # "Drittelende rückgängig" shape and a second end: nothing again
    r.feed(_final(2, 1))
    assert r.on() == []
    r2 = rig()
    r2.feed(_played(1, 2))
    r2.feed(_final(1, 2))                       # a home loss
    assert r2.on() == []
