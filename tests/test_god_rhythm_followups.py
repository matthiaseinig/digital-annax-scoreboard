"""Follow-ups from the second verification of horn rhythms: late last on-step, combining-mark names, manual blast."""
import threading
import time

import pytest
from test_god_rhythm import god_engine, hold_line_on_score, horn_sends, rhythm

from stadionuhr import godmode, protocol


def test_a_late_last_on_step_is_taken_back_after_the_rhythm_ended_by_itself(monkeypatch):
    """Busy line; the only on-step is queued; a state() read settles the player after its end; then the step."""
    e, xp, _, mono = god_engine(monkeypatch)
    release, real_send = hold_line_on_score(xp)
    try:
        e._tx["xp"].submit([protocol.encode_score_digits(1, 1, 1, 1, 1)])
        time.sleep(0.05)
        t0 = mono.t
        e.god_rhythm_play(rhythm([(200, 60)]), 120)
        e.step()                         # submits the on-step, queued behind the busy line
        assert e._rhythm_job is not None and not e._rhythm_job["done"].is_set()
        mono.t += 0.19                   # just before take-back threshold (end - 0.02 = 0.18)? 0.19 > 0.18
        mono.t -= 0.02                   # now 0.17: no take-back
        e.step()
        mono.t += 0.15                   # 0.32 > total 0.26
        e.state()                        # any HTTP /api/state read settles the player
        e.step()
        release.set()
        time.sleep(0.4)
        sends = horn_sends(xp)
        assert not sends, f"late on-step sounded after the rhythm ended: {len(sends)}"
    finally:
        release.set(); xp.send = real_send; e.close()


@pytest.mark.parametrize("name", ["͏", "️", "឵", "᠎", "​", " ㅤ ", "⠀", "\U000e0041"])
def test_names_of_only_combining_or_format_marks_are_refused(name):
    try:
        godmode._check_name(name)
        ok = True
    except godmode.GodError:
        ok = False
    assert not ok, f"invisible name accepted: {name!r}"



def test_a_rhythm_waits_for_a_manual_blast_on_the_wire_and_the_pause(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    gate, entered = threading.Event(), threading.Event()
    real = xp.send
    def slow(data):
        if data[:1] == b"f" and not gate.is_set():
            entered.set(); gate.wait(5)
        return real(data)
    xp.send = slow
    try:
        with e.board.lock:
            e.board.horn("short", "manual")
        e.step()
        assert entered.wait(2)            # blast 1 is on the wire
        e.god_rhythm_play(rhythm([(600, 100)] * 2), 120)
        for _ in range(20):
            e.step(); mono.t += 0.01
        assert e._rhythm_job is None, "on-step handed out while the manual blast is on the wire"
        gate.set()
        time.sleep(0.1)
        t_end = mono.t
        for _ in range(60):
            e.step(); mono.t += 0.01
            if e._rhythm_job is not None:
                e._rhythm_job["done"].wait(2)
        sends = horn_sends(xp)
        assert len(sends) >= 2
        assert sends[1][0] >= t_end + e.HORN_PAUSE_S - 1e-6
    finally:
        gate.set(); xp.send = real; e.close()
