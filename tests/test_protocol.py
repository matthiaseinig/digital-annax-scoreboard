from pathlib import Path

import pytest

from stadionuhr import legacy, protocol
from stadionuhr.capture import dedupe, read_hexdump
from stadionuhr.state import GameClock, penalty_display

CAPTURE = Path(__file__).parent.parent / "captures" / "2026-11-19_daten2.md"


def test_legacy_digit_roundtrip():
    for d in range(10):
        assert legacy.decode_digit(legacy.encode_digit(d)) == d
    assert legacy.encode_digit(None) == 0x81
    assert legacy.decode_digit(0x81) is None


def test_legacy_known_digit_bytes():
    assert legacy.encode_digit(0) == 0x9F
    assert legacy.encode_digit(1) == 0x9D
    assert legacy.encode_digit(9) == 0x8D


def test_legacy_score_encoding_matches_capture():
    assert legacy.encode_score(1, 0).hex(" ") == "a7 81 9d 81 9f 81 97 81 81 bf f9"
    assert legacy.encode_score(10, 9).hex(" ") == "a7 9d 9f 81 8d 81 97 81 81 bf f9"


def test_legacy_every_captured_score_telegram_roundtrips():
    seen = 0
    for r in read_hexdump(CAPTURE):
        tel = legacy.decode(r.data)
        if tel.kind == "score":
            seen += 1
            assert legacy.encode_score(tel.fields["home"], tel.fields["guest"]) == tel.raw
    assert seen > 10


def test_legacy_capture_score_sequence():
    scores = [legacy.decode(r.data).fields for r in dedupe(read_hexdump(CAPTURE))
              if r.data and r.data[0] == legacy.SCORE_HEADER]
    pairs = [(s["home"], s["guest"]) for s in scores]
    assert pairs[:2] == [(1, 0), (2, 0)]
    assert (9, 9) in pairs and pairs[-1] == (10, 9)


def test_legacy_stop_telegram_carries_tenths():
    tel = legacy.decode(bytes.fromhex("4f 60 96 d6 85 81 81 81 97 81 9f 9f 9b f9 00"))
    assert tel.fields["status"] == "stopped"
    assert tel.fields["tenths"] == 4


def test_legacy_running_telegram_status():
    tel = legacy.decode(bytes.fromhex("4f 60 96 96 16 85 81 81 81 81 9f 9f 9d f9 00"))
    assert tel.fields["status"] == "running"


def test_parse_hex_variants():
    assert protocol.parse_hex("0xa7,0x81 9d") == b"\xa7\x81\x9d"
    with pytest.raises(protocol.ProtocolError):
        protocol.parse_hex("zz")


def test_legacy_nibble_sweep_bytes():
    assert legacy.encode_nibble(0xF) == 0x81
    assert legacy.encode_nibble(0xA) == 0x8B


def test_clock_up_and_down():
    c = GameClock(1200, count_down=False)
    c.start(now=0)
    assert c.display_seconds(now=65.5) == pytest.approx(65.5)
    c.stop(now=65.5)
    c.count_down = True
    c.set_display(300)
    assert c.display_seconds() == 300
    c.start(now=100)
    assert c.display_seconds(now=110) == pytest.approx(290)


def test_penalty_display():
    # as the XD 280 shows it: seconds from 60 down, minutes rounded up above
    assert penalty_display(300) == "5"
    assert penalty_display(120) == "2"
    assert penalty_display(90) == "2"
    assert penalty_display(60.5) == "2"
    assert penalty_display(60) == "60"
    assert penalty_display(59.2) == "60"
    assert penalty_display(58.9) == "59"
    assert penalty_display(12.1) == "13"
    assert penalty_display(0.3) == "1"
    assert penalty_display(0) == ""


# ---- ASCII protocol, captured 2026-11-21 with correct polarity -------------------------------------------------

TIME_535 = bytes.fromhex("61 3f 35 33 35 3f 3d 3f 3f 3f 3f 30 30 31 03")
SCORE_0_1 = bytes.fromhex("62 3f 3f 30 3f 31 3f 31 3f 3f 20 03")
SCORE_0_2 = bytes.fromhex("62 3f 3f 30 3f 32 3f 31 3f 3f 20 03")
SCORE_1_2 = bytes.fromhex("62 3f 3f 31 3f 32 3f 31 3f 3f 20 03")


def test_ascii_digits():
    assert protocol.encode_digit(0) == ord("0") and protocol.encode_digit(None) == ord("?")
    assert protocol.decode_digit(ord("7")) == 7 and protocol.decode_digit(ord("?")) is None


def test_time_telegram_matches_capture():
    assert protocol.encode_time(5 * 60 + 35) == TIME_535
    t = protocol.decode(TIME_535)
    assert t.kind == "time" and t.fields["seconds"] == 335 and t.fields["status"] == "running"
    assert protocol.encode_time(19 * 60 + 59)[1:5] == b"1959"
    assert protocol.encode_time(9)[1:5] == b"?009"


def test_score_telegrams_match_capture():
    assert protocol.encode_score(0, 1, 1) == SCORE_0_1
    assert protocol.encode_score(0, 2, 1) == SCORE_0_2
    assert protocol.encode_score(1, 2, 1) == SCORE_1_2
    f = protocol.decode(SCORE_1_2).fields
    assert (f["home"], f["guest"], f["period"]) == (1, 2, 1)
    for home, raw in [(6, "b??6?101?? "), (10, "b?10?101?? "), (12, "b?12?101?? ")]:
        assert protocol.encode_score(home, 10, 1) == raw.encode() + b"\x03"
        f = protocol.decode(raw.encode() + b"\x03").fields
        assert (f["home"], f["guest"]) == (home, 10)
    assert protocol.encode_time(13 * 60 + 9) == b"a1309?=????001\x03"


def test_legacy_frames_still_decode():
    assert protocol.decode(bytes.fromhex("a7 81 9d 81 9f 81 97 81 81 bf f9")).kind == "legacy-score"


def test_legacy_inverse_matches_ascii():
    # aligned bytes of the inverted capture map to the true ASCII characters
    inv = lambda r: (~r >> 1) & 0x7F
    assert bytes(inv(b) for b in bytes.fromhex("81 9d 81 9f 81 97 81 81 bf f9")) == b"?1?0?4?? \x03"


def test_horn_telegram():
    burst = bytes.fromhex("66 03") * 18      # as captured, ~2 ms apart
    t = protocol.decode(burst)
    assert t.kind == "horn" and t.fields["count"] == 18
    assert protocol.encode_horn(1.0) == b"f\x03" * 480


def test_period_in_score_telegram():
    for period, raw in [(2, "62 3f 31 32 3f 31 30 32 3f 3f 20 03"), (3, "62 3f 31 32 3f 31 30 33 3f 3f 20 03")]:
        assert protocol.encode_score(12, 10, period) == bytes.fromhex(raw)
        assert protocol.decode(bytes.fromhex(raw)).fields["period"] == period


def test_period_end_sequence_matches_capture():
    want = ["65 03", "61 32 30 30 30 3d 3f 3f 3f 30 3f 30 30 32 03", "61 b0 b0 b0 b0 3d 3f 3f 3f 31 3f 30 30 32 03"]
    assert [x.hex(" ") for x in protocol.encode_period_end(1200)] == want
    assert protocol.decode(bytes.fromhex(want[1])).fields["status"] == "stopped"
    assert protocol.decode(bytes.fromhex(want[0])).kind == "auto_horn"


def test_stop_telegram_carries_tenths_and_lamp_status():
    assert protocol.encode_time_stopped(45, 7) == bytes.fromhex("61 3f 30 34 35 3d 3f 3f 3f 37 3f 30 30 32 03")
    assert protocol.encode_time_stopped(47, 6) == b"a?047=???6?002\x03"
    assert protocol.encode_time_stopped(48, 8) == b"a?048=???8?002\x03"
    assert protocol.decode(b"a?045=???7?002\x03").fields["status"] == "stopped"
    assert protocol.decode(b"a?045?=????001\x03").fields["status"] == "running"


def test_timeout_home_telegram_matches_capture():
    assert protocol.encode_timeout(26, True, False) == bytes.fromhex("61 3f 30 32 36 3d 3f 38 3f 3f 3f 31 30 32 03")
    assert protocol.encode_timeout(23, True, False) == b"a?023=?8???102\x03"
    assert protocol.encode_timeout(4, True, True) == bytes.fromhex("61 3f 30 30 34 3d 3f 38 38 3f 3f 31 31 32 03")
    f = protocol.decode(b"a?025=?8???102\x03").fields
    assert f["timeouts_taken"] == ["home"] and f["status"] == "stopped" and f["seconds"] == 25
    assert protocol.decode(b"a?004=?88??112\x03").fields["timeouts_taken"] == ["home", "guest"]


def test_timeout_end_telegram_matches_capture():
    assert protocol.encode_time_stopped(48, 8, home_timeout=True) == bytes.fromhex("61 3f 30 34 38 3d 3f 38 3f 38 3f 31 30 32 03")
    assert protocol.encode_time_stopped(48, 8, home_timeout=True, guest_timeout=True) == \
        bytes.fromhex("61 3f 30 34 38 3d 3f 38 38 38 3f 31 31 32 03")
    assert protocol.decode(b"e\x03").kind == "auto_horn"


def test_running_telegram_with_timeout_markers_and_clear():
    assert protocol.encode_time(70, home_timeout=True, guest_timeout=True) == \
        bytes.fromhex("61 3f 31 31 30 3f 3d 38 38 3f 3f 31 31 31 03")
    assert protocol.encode_clear() == [bytes.fromhex("61 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 20 20 20 03"),
                                       bytes.fromhex("62 3f 3f 3f 3f 3f 3f 3f 3f 3f 20 03")]


def test_score_has_no_hundreds():
    assert protocol.encode_score(99, 99, 3) == b"b?99?993?? \x03"
    with pytest.raises(protocol.ProtocolError):
        protocol.encode_score(100, 0, 1)


def test_xd_penalty_telegrams_match_capture():
    assert protocol.encode_penalties("home", "37", "5") == bytes.fromhex("67 3f 3f 3f 3f 33 37 3f 3f 3f 35 03")
    assert protocol.encode_penalties("home", "2", "") == bytes.fromhex("67 3f 3f 3f 3f 3f 32 3f 3f 3f 3f 03")
    assert protocol.encode_penalties("guest", "", "") == bytes.fromhex("68 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 03")
    f = protocol.decode(bytes.fromhex("67 3f 3f 3f 3f 33 36 3f 3f 3f 35 03")).fields
    assert f["team"] == "home" and f["rows"] == ["36", "5"]


def test_xd_expired_row_and_minutes():
    assert protocol.encode_penalties("home", "0", "4") == bytes.fromhex("67 3f 3f 3f 3f 3f 30 3f 3f 3f 34 03")


def test_xd_ten_minute_lamp():
    assert protocol.encode_penalties("home", "", "", ten_min=True) == bytes.fromhex("67 3d 3f 3f 3f 3f 3f 3f 3f 3f 3f 03")
    assert protocol.decode(bytes.fromhex("67 3d 3f 3f 3f 3f 3f 3f 3f 3f 3f 03")).fields["ten_min"] == [True, False]
    # two 10-min penalties per team, guest 2 min (56 s left) and 5 min, as captured
    assert protocol.encode_penalties("home", "", "", True, True) == bytes.fromhex("67 3d 3d 3f 3f 3f 3f 3f 3f 3f 3f 03")
    assert protocol.encode_penalties("guest", "56", "5", True, True) == bytes.fromhex("68 3d 3d 3f 3f 35 36 3f 3f 3f 35 03")


def test_xd_four_penalties_as_captured():
    assert protocol.encode_penalties("guest", "58", "60") == bytes.fromhex("68 3f 3f 3f 3f 35 38 3f 3f 36 30 03")
    assert protocol.encode_penalties("home", "54", "55") == bytes.fromhex("67 3f 3f 3f 3f 35 34 3f 3f 35 35 03")


def test_last_minute_layout_seconds_tenths_hundredths():
    # #259: D1 D2 seconds (leading blank), D3 tenth, D4 hundredth, running layout status 001
    assert protocol.encode_time_last_minute(59.99) == b"a5999?=????001\x03"      # board: 59:99
    assert protocol.encode_time_last_minute(10.0)[1:5] == b"1000"                 # board: 10:00
    assert protocol.encode_time_last_minute(9.47) == b"a?947?=????001\x03"       # board:  9:47
    assert protocol.encode_time_last_minute(0.05)[1:5] == b"?005"                 # board:  0:05
    assert protocol.encode_time_last_minute(0.0)[1:5] == b"?000"                  # board:  0:00
    assert protocol.encode_time_last_minute(-0.3)[1:5] == b"?000"                 # never below zero


def test_last_minute_rounds_down_never_up():
    assert protocol.encode_time_last_minute(9.479999)[1:5] == b"?947"
    assert protocol.encode_time_last_minute(10.0 - 1e-4)[1:5] == b"?999"          # below 10 s: 9.99, never 10.00
    assert protocol.encode_time_last_minute(0.0099)[1:5] == b"?000"               # 0.00 only below one hundredth
    assert protocol.encode_time_last_minute(0.01)[1:5] == b"?001"
    assert protocol.encode_time_last_minute(59.999)[1:5] == b"5999"
    for h in range(0, 6000, 7):                                                   # float noise never drops a hundredth
        secs, frac = divmod(h, 100)
        want = protocol.encode_two_digits(secs) + f"{frac:02d}".encode()
        assert protocol.encode_time_last_minute(h / 100)[1:5] == want, h


def test_last_minute_rounds_down_strictly_at_the_edges():
    # a tolerance must never round up: just below 60 s is 59:99, never 60:00 or 59:00
    assert protocol.encode_time_last_minute(60 - 1e-9)[1:5] == b"5999"
    assert protocol.encode_time_last_minute(59.999999999)[1:5] == b"5999"
    assert protocol.encode_time_last_minute(10 - 1e-12)[1:5] == b"?999"
    assert protocol.encode_time_last_minute(0.01 - 1e-12)[1:5] == b"?000"
    assert protocol.encode_time_last_minute(1e-12)[1:5] == b"?000"
    assert protocol.encode_time_last_minute(9.4699999)[1:5] == b"?946"
    assert protocol.last_minute_hundredths(60.0) == 5999 and protocol.last_minute_hundredths(float("inf")) == 5999
    assert protocol.last_minute_hundredths(float("nan")) == 0
    for h in range(1, 6000):                                  # just below every hundredth: the one before it
        assert protocol.last_minute_hundredths(h / 100 - 1e-9) == h - 1, h


def test_last_minute_with_timeout_markers():
    assert protocol.encode_time_last_minute(9.47, True, True) == b"a?947?=88??111\x03"


def test_last_minute_stop_telegram_shows_the_stop_moment():
    assert protocol.encode_time_stopped(9.47, last_minute=True) == b"a?947=???4?002\x03"
    assert protocol.encode_time_stopped(41.38, 9, last_minute=True) == b"a4138=???3?002\x03"   # digit9 follows the value
    assert protocol.encode_time_stopped(0.05, last_minute=True)[1:5] == b"?005"
    assert protocol.encode_time_stopped(9.47, last_minute=True, home_timeout=True) == b"a?947=?8?4?102\x03"
    f = protocol.decode(protocol.encode_time_stopped(9.47, last_minute=True)).fields
    assert f["status"] == "stopped"


def test_encoder_matches_the_frames_sent_successfully():
    # early test script (MAX485 receiver era) 2026-11-21, keys 1 and 5: shown correctly on the board
    assert protocol.encode_score(12, 10, 1) == bytes.fromhex("62 3f 31 32 3f 31 30 31 3f 3f 20 03")
    assert protocol.encode_penalties("home", "", "2") == bytes.fromhex("67 3f 3f 3f 3f 3f 3f 3f 3f 3f 32 03")
    assert protocol.encode_penalties("home", "", "") == bytes.fromhex("67 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 03")


def _encode_timeout_reference(remaining, home_timeout, guest_timeout):
    """The former stand-alone implementation, kept to prove the wrapper is byte-identical."""
    out = bytearray(b"a?000=?????002\x03")
    m, sec = divmod(max(0, int(remaining)), 60)
    out[1:3] = protocol.encode_two_digits(m)
    out[3:5] = protocol.encode_two_digits(sec, blank_leading=False)
    out[7] = protocol.encode_digit(8) if home_timeout else protocol.BLANK
    out[8] = protocol.encode_digit(8) if guest_timeout else protocol.BLANK
    out[11] = ord("1") if home_timeout else ord("0")
    out[12] = ord("1") if guest_timeout else ord("0")
    return bytes(out)


def test_encode_timeout_is_byte_identical_for_all_values():
    for remaining in [x / 2 for x in range(2 * 5999 + 2)]:
        for home in (False, True):
            for guest in (False, True):
                assert protocol.encode_timeout(remaining, home, guest) == \
                    _encode_timeout_reference(remaining, home, guest), (remaining, home, guest)


def test_329_blank_clock_digits_keeps_lamp_and_markers():
    on = protocol.encode_time_stopped(9.47, last_minute=True, home_timeout=True)
    assert on == b"a?947=?8?4?102\x03"
    assert protocol.blank_clock_digits(on) == b"a????=?8???102\x03"   # "?" = dark digit, as in T1 clear
    assert protocol.blank_clock_digits(protocol.encode_time_stopped(41.38, last_minute=True)) == b"a????=?????002\x03"
