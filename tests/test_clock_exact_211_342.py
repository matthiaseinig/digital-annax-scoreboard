"""Exact clock times. #342: a time set with hundredths reads exactly so on the board and the panel. #211: the question
before "Drittel beenden" says that a penalty ends at the buzzer, also when the clock stopped at x.95 to x.99 s, and a save
from before #205 (no period of entry in its penalties) keeps the order of the waiting 10s over a save and reload."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

HERE = Path(__file__).parent


# ---- #342 -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("count_down", [True, False], ids=["down", "up"])
@pytest.mark.parametrize("length", [1200, 900, 2700, 300, 60])
def test_342_ac1_a_time_set_with_hundredths_reads_exactly_so(count_down, length):
    """Every hundredth of the last minute, in both counting directions (counting up the board shows the time left)."""
    b = Scoreboard(period_length=length, count_down=count_down)
    b.begin_game()
    b.set_prestart_time(False)
    b.tenths_last_minute = True
    e = Engine(MockTransport(), b, auto_send=False)
    wrong = []
    for h in range(1, 6000):
        left = h / 100
        b.set_clock_display(left if count_down else round(length - left, 2))
        want = protocol.encode_time_stopped(left, None, False, False, False, last_minute=True)
        shown, frame = b.snapshot()["clock"]["display"], e._time_frame()[0]
        if shown != f"{h // 100}.{h % 100:02d}" or frame != want:
            wrong.append((left, shown, frame))
    assert not wrong, f"{len(wrong)} of 5999, first {wrong[:3]}"
    e.close()


def test_342_ac2_0_34_27_reads_34_27():
    b = Scoreboard(period_length=1200, count_down=True)
    b.begin_game()
    b.tenths_last_minute = True
    b.set_clock_display(34.27)
    assert b.snapshot()["clock"]["display"] == "34.27"
    for whole in (1200, 600, 60, 1):                # whole seconds stay what they were, a full clock is untouched
        b.set_clock_display(whole)
        assert b.clock.display_seconds() == whole and b.clock.shown() == whole


# ---- #211, the question before "Drittel beenden" --------------------------------------------------------------------
def stopped_at(elapsed, entered):
    """A 2:00 entered with the clock at ``entered``; then the clock runs and is stopped at ``elapsed``."""
    b = Scoreboard(period_length=1200, count_down=True)
    b.begin_game()
    b.clock.set_elapsed(entered)
    b._last_elapsed = float(entered)
    b.add_penalty("home", 2, 7)
    b.clock.start(now=0.0)
    b.tick(now=elapsed - entered)
    b.clock.stop(now=elapsed - entered)
    return b


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_211_ac1_the_early_end_warns_right_at_every_hundredth():
    """The panel's answer on the real snapshot is what the early end does on the board, at every hundredth of a second: a
    2:00 entered at 18:00 elapsed ends at the buzzer, one entered a second later carries its last second."""
    cases = [(entered, h / 100) for entered in (1080, 1081) for h in range(117000, 117200)]
    snaps, ends = [], []
    for entered, elapsed in cases:
        b = stopped_at(elapsed, entered)
        snaps.append(b.snapshot())
        b.end_period()
        ends.append(not b.home.penalties[0].active)
    assert ends == [entered == 1080 for entered, _ in cases]
    out = subprocess.run(["node", str(HERE / "buzzer_skip_211_check.mjs"), str(HERE.parent / "stadionuhr/web/panel/penalties.js")],
                         input=json.dumps(snaps), capture_output=True, text=True, timeout=60, check=True).stdout
    wrong = [c for c, warns, end in zip(cases, json.loads(out), ends, strict=True) if warns != end]
    assert not wrong, f"{len(wrong)} of {len(cases)} wrong: {wrong[:6]}"


# ---- #211, the save from before #205 --------------------------------------------------------------------------------
def tens(b):
    """The numbers of the 10s: per lamp, then the reserve list in order."""
    t = b.home
    return ([t.mis_meta[i]["number"] if t.misconducts[i] > 0 else None for i in range(2)],
            [(q.number, t.ten_blocked(q)) for q in t.queue if q.ten])


def test_211_ac2_an_old_save_keeps_the_order_of_waiting_10s_over_a_save_and_reload():
    b = Scoreboard(period_length=1200, count_down=True)
    b.begin_game()
    b.add_penalty("home", 2, 4)
    b.add_penalty("home", 10, 7)
    b.add_penalty("home", 2, 5, misconduct=True)
    b.add_penalty("home", 10, 4)                    # the 10s of #4 (on a lamp) and #5 (in the reserve) wait for their 2
    before = tens(b)
    d = json.loads(json.dumps(b.export_state()))
    for x in [*d["home"]["mis_meta"], *d["home"]["penalties"], *d["home"]["queue"]]:
        for k in ("period", "at", "t0", "t0_period", "stop"):       # not in a save from before #205
            x.pop(k, None)
    old = Scoreboard()
    old.import_state(d)
    assert tens(old) == before
    old.set_clock_display(1140)
    old.add_penalty("home", 10, 6)                  # takes the lamp, so both waiting 10s are in the reserve list
    lamps, reserve = tens(old)
    assert sorted(lamps) == [6, 7] and sorted(reserve) == [(4, True), (5, True)]
    again = Scoreboard()
    again.import_state(json.loads(json.dumps(old.export_state())))
    assert tens(again) == (lamps, reserve)
