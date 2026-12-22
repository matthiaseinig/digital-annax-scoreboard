"""#423: the clock dict of the state carries the time left to the millisecond, so the panel can count the hundredths of the last
minute between two state messages without the 0.1 s rounding of ``elapsed``."""
from stadionuhr.state import Scoreboard


def clock_at(b, elapsed):
    b.clock.set_elapsed(elapsed)
    return b.snapshot(now=0.0)["clock"]


def test_423_remaining_is_the_time_left_to_the_millisecond_and_agrees_with_the_display():
    b = Scoreboard()
    left = b.clock.period_length
    c = clock_at(b, left - 9.4699)                     # 9.4699 s left: the board shows 9.46, never 9.47
    assert c["remaining"] == 9.469 and c["display"] == "9.46" and c["tenths_active"] is True
    assert int(c["remaining"] * 100 + 1e-6) == 946
    c = clock_at(b, left - 59.999)
    assert c["remaining"] == 59.999 and c["display"] == "59.99"
    c = clock_at(b, left - 0.0004)
    assert c["remaining"] == 0.0 and c["display"] == "0.00"


def test_423_remaining_is_whole_minutes_outside_the_last_minute_and_never_below_zero():
    b = Scoreboard()
    left = b.clock.period_length
    c = clock_at(b, 0.0)
    assert c["remaining"] == left and c["tenths_active"] is False
    c = clock_at(b, left)                              # the period is over
    assert c["remaining"] == 0.0
