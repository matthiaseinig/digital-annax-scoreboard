"""Effects on the score digits, the XD 280 penalty digits and the 10-min lamps (#232)."""
import time

import pytest

from stadionuhr import effects, protocol
from stadionuhr.engine import Engine
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport

NEW = ("board_blink", "pingpong", "celebrate", "countdown", "rows_wave")


def decode_pen(data):
    """(row1 digits, row2 digits, lamp1, lamp2) of a g/h telegram."""
    return (tuple(protocol.decode_digit(b) for b in data[5:7]), tuple(protocol.decode_digit(b) for b in data[9:11]),
            data[1] == ord("="), data[2] == ord("="))


def pens(outs):
    return [o for o in outs if o[0] == "xd"]


@pytest.mark.parametrize("name", NEW + ("blink",))
def test_effect_pictures_carry_score_and_both_penalty_telegrams(name):
    for outs, hold in effects.EFFECTS[name]():
        assert [line for line, _ in outs] == ["xp", "xd", "xd"] and hold > 0
        assert {d[0] for _, d in pens(outs)} == {protocol.HOME_PEN_HEADER, protocol.GUEST_PEN_HEADER}


def test_board_blink_frames():
    on, off = effects.board_blink()
    for _, data in pens(on[0]):
        assert decode_pen(data) == ((8, 8), (8, 8), True, True)
    for _, data in pens(off[0]):
        assert decode_pen(data) == ((None, None), (None, None), False, False)
    assert on[0][0] == ("xp", effects.encode_score_nibbles([8] * 4))
    assert off[0][0] == ("xp", effects.encode_score_nibbles([effects.BLANK] * 4))


def test_blink_now_uses_the_penalty_digits_without_lamps():
    on, _ = effects.blink()
    assert all(decode_pen(d) == ((8, 8), (8, 8), False, False) for _, d in pens(on[0]))


def test_pingpong_alternates_the_sides():
    a, b = effects.pingpong()
    home = {d[0]: decode_pen(d) for _, d in pens(a[0])}
    guest = {d[0]: decode_pen(d) for _, d in pens(b[0])}
    assert home[protocol.HOME_PEN_HEADER] == ((8, 8), (8, 8), True, True)
    assert home[protocol.GUEST_PEN_HEADER] == ((None, None), (None, None), False, False)
    assert guest[protocol.GUEST_PEN_HEADER] == ((8, 8), (8, 8), True, True)
    assert guest[protocol.HOME_PEN_HEADER][3] is False
    assert a[0][0][1] == protocol.encode_score_nibbles([8, 8, 15, 15])
    assert b[0][0][1] == protocol.encode_score_nibbles([15, 15, 8, 8])


def test_celebrate_ends_full_and_uses_lamps_and_penalties():
    steps = effects.celebrate()
    assert steps[0][0][0][1] == protocol.encode_score_nibbles([8] * 4)
    assert any(decode_pen(d)[2] for s in steps for _, d in pens(s[0]))
    last = steps[-1][0]
    assert all(decode_pen(d) == ((8, 8), (8, 8), True, True) for _, d in pens(last))
    # the digits grow in from the outside: the penalty tens and the guest penalty units come first
    grow = steps[-5][0]
    assert decode_pen(pens(grow)[0][1])[0] == (8, None) and decode_pen(pens(grow)[1][1])[0] == (None, 8)


def test_countdown_counts_score_and_penalties_down_together():
    steps = effects.countdown()
    for n, d in enumerate(range(9, -1, -1)):
        outs = steps[n][0]
        assert outs[0][1] == protocol.encode_score_nibbles([d] * 4)
        assert all(decode_pen(x)[:2] == ((d, d), (d, d)) for _, x in pens(outs))


def test_rows_wave_runs_over_every_column_and_row():
    blank = protocol.encode_score_nibbles([effects.BLANK] * 4)
    for outs, _ in effects.rows_wave():
        lit_pen = sum(1 for _, x in pens(outs) for v in decode_pen(x)[0] + decode_pen(x)[1] if v == 8)
        lit_score = outs[0][1] != blank
        assert (lit_pen, lit_score) in ((2, False), (0, True))   # one column: both penalty rows, or a score digit
    assert len(effects.rows_wave()) == 14 and len({tuple(o) for o, _ in effects.rows_wave()}) == 8


class Rec:
    def __init__(self):
        self.sent = []

    def __call__(self, data, line="xp"):
        self.sent.append((line, data))


def test_player_sends_pictures_skips_unchanged_and_calls_on_end():
    rec, ended = Rec(), []
    p = effects.EffectPlayer(rec, lambda: ended.append(1))
    p.play("board_blink", loops=1)
    p._thread.join(5)
    assert len(rec.sent) == 6 and [l for l, _ in rec.sent[:3]] == ["xp", "xd", "xd"]
    assert ended == [1] and p.current is None
    # an unchanged picture is not repeated: a one-picture effect sends its three telegrams once
    effects.EFFECTS["_still"] = lambda: [(effects.picture(effects.ALL_ON), 0.3)] * 3
    try:
        rec.sent.clear()
        p.play("_still", loops=1)
        p._thread.join(5)
        assert len(rec.sent) == 3
    finally:
        del effects.EFFECTS["_still"]


def test_hold_scales_with_the_telegrams_sent_and_never_below_min_hold():
    rec = Rec()
    p = effects.EffectPlayer(rec)
    t0 = time.monotonic()
    p.play("board_blink", loops=1, max_duration_s=30)
    p._thread.join(5)
    assert time.monotonic() - t0 >= 2 * 3 * effects.MIN_HOLD_S - 0.05


def test_player_stops_on_request_and_honours_the_duration_cap():
    rec, ended = Rec(), []
    p = effects.EffectPlayer(rec, lambda: ended.append(1))
    p.play("countdown", max_duration_s=1)
    p._thread.join(5)
    assert p.current is None and len(rec.sent) <= 9 and ended
    p.play("countdown")
    time.sleep(0.1)
    p.stop()
    assert p.current is None and not p._thread.is_alive()
    assert effects.MAX_DURATION_S == 60.0


def make_engine():
    xp, xd = MockTransport(), MockTransport()
    return Engine(xp, Scoreboard(), extra_lines={"xd": xd}, auto_send=True), xp, xd


@pytest.mark.parametrize("name", NEW)
def test_engine_plays_on_both_lines_and_resends_score_and_penalties_after_stop(name):
    e, xp, xd = make_engine()
    e.board.home.score = 3
    e.step()                                        # the normal game frames are out
    time.sleep(0.3)
    n_xp, n_xd = len(xp.sent), len(xd.sent)
    e.effects.play(name, max_duration_s=30)
    time.sleep(0.4)
    assert len(xp.sent) > n_xp and len(xd.sent) >= n_xd + 2   # the effect used the XD line too
    during = (len(xp.sent), len(xd.sent))
    e.step()                                        # no automatic telegram while it plays
    time.sleep(0.3)
    assert (len(xp.sent), len(xd.sent)) == during
    e.effects.stop()
    assert e.effects.current is None
    base = (len(xp.sent), len(xd.sent))
    e.step()                                        # the very next step resends score and penalties
    time.sleep(0.3)
    assert len(xp.sent) == base[0] + 1 and len(xd.sent) == base[1] + 2


def test_engine_effect_without_xd_line_only_sends_the_score():
    xp = MockTransport()
    e = Engine(xp, Scoreboard())
    e.effects.play("pingpong", loops=1, max_duration_s=30)
    e.effects._thread.join(5)
    assert e.effects.error is None and len(xp.sent) == 2


def test_engine_effect_ended_resends_after_a_natural_end():
    e, xp, xd = make_engine()
    e.step()
    time.sleep(0.3)
    e.effects.play("board_blink", loops=1, max_duration_s=30)
    e.effects._thread.join(5)
    base = (len(xp.sent), len(xd.sent))
    e.step()
    time.sleep(0.3)
    assert len(xp.sent) == base[0] + 1 and len(xd.sent) == base[1] + 2


def test_effect_on_a_cleared_board_leaves_it_dark_again():
    from test_idle_clock import Fake
    fake, xp, xd = Fake(), MockTransport(), MockTransport()
    xp.tx_enabled = xd.tx_enabled = True
    e = Engine(xp, Scoreboard(), extra_lines={"xd": xd}, auto_send=True, wallclock=fake.clock())
    e.step()
    time.sleep(0.3)
    e.clear_board()
    e.step()
    time.sleep(0.3)
    assert e.state()["idle_clock"]["dark"] is True
    e.effects.play("board_blink", max_duration_s=30)
    time.sleep(0.4)
    e.effects.stop()
    e.step()
    time.sleep(0.3)
    clear = protocol.encode_clear()
    assert xp.sent[-len(clear):] == clear
    assert xd.sent[-2:] == [protocol.encode_penalties(n, "", "") for n in ("home", "guest")]
    e.close()


def test_dedupe_is_cleared_each_cycle_and_the_last_hold_is_capped():
    rec = Rec()
    p = effects.EffectPlayer(rec)
    effects.EFFECTS["_still"] = lambda: [(effects.picture(effects.ALL_ON), 0.3)]
    try:
        p.play("_still", loops=2, max_duration_s=30)
        p._thread.join(5)
        assert len(rec.sent) == 6                      # the same picture is fully resent in the second cycle
        t0 = time.monotonic()
        p.play("_still", max_duration_s=1)
        p._thread.join(5)
        assert time.monotonic() - t0 < 1.3             # the 3-telegram hold of 0.75 s does not overrun the cap
    finally:
        del effects.EFFECTS["_still"]
