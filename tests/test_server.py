import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from guard_answer import OperatorClient as TestClient

from stadionuhr import protocol
from stadionuhr.engine import Engine
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard, penalty_display
from stadionuhr.transport import MockTransport, Transport


def make(transport=None, auto_send=True, data_dir=None):
    transport = transport or MockTransport()
    engine = Engine(transport, Scoreboard(), auto_send=auto_send)
    engine.board.begin_game()   # a fresh game is in pregame, which refuses goals, penalties and timeouts
    return engine, TestClient(create_app(engine, "captures", data_dir=data_dir, trusted_hosts={"testclient"}))


def unlock(client):
    client.post("/api/admin/unlock", json={"pin": "0000"}).raise_for_status()


def test_score_change_sends_telegram():
    engine, client = make()
    with client:
        client.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
        deadline = time.time() + 2
        while time.time() < deadline and not any(f[:3] == bytes.fromhex("62 3f 3f 31") for f in engine.transport.sent):
            time.sleep(0.05)
        assert bytes.fromhex("62 3f 3f 31 3f 30 3f 31 3f 3f 20 03") in engine.transport.sent


def test_clock_set_and_toggle():
    _, client = make()
    with client:
        s = client.post("/api/clock", json={"display": "12:34"}).json()
        assert s["clock"]["display"] == "12:34"
        s = client.post("/api/clock/toggle").json()
        assert s["clock"]["running"] is True


def test_penalty_state():
    _, client = make()
    with client:
        s = client.post("/api/penalty", json={"team": "guest", "slot": 0, "number": 44, "minutes": 2}).json()
        assert s["guest"]["penalties"][0]["number"] == 44
        assert s["guest"]["penalties"][0]["display"] == "2"


def test_tx_disabled_is_refused(tmp_path):
    class Passive(Transport):
        tx_enabled = False

        def send(self, data):
            raise PermissionError("TX disabled")

    _, client = make(Passive(), auto_send=False, data_dir=tmp_path)
    with client:
        unlock(client)
        client.post("/api/config", json={"tx_enabled": False}).raise_for_status()      # TX is on at start: switch it off
        r = client.post("/api/send/raw", json={"hex": "a7 81 9d"})
        assert r.status_code == 409
        assert client.post("/api/effects/play", json={"name": "blink"}).status_code == 409


def test_capture_listing_and_decode():
    _, client = make()
    with client:
        unlock(client)
        assert "2026-11-19_daten2.md" in client.get("/api/captures").json()
        rows = client.get("/api/captures/2026-11-19_daten2.md").json()
        assert any(r.get("kind") == "legacy-score" for r in rows)
        assert client.get("/api/captures/..%2Fpyproject.toml").status_code == 404


def test_effect_limits():
    engine, client = make()
    with client:
        unlock(client)
        assert client.post("/api/effects/play", json={"name": "blink", "speed": 5}).status_code == 422
        client.post("/api/effects/play", json={"name": "blink", "max_duration_s": 1}).raise_for_status()
        time.sleep(1.6)
        assert engine.effects.current is None
        assert len(engine.transport.sent) <= 6


def test_second_line_records_and_sends(tmp_path):
    xp, xd = MockTransport(), MockTransport()
    engine = Engine(xp, Scoreboard(), extra_lines={"xd": xd})
    client = TestClient(create_app(engine, "captures", data_dir=tmp_path, trusted_hosts={"testclient"}))
    with client:
        unlock(client)
        client.post("/api/send/raw", json={"hex": "01 02", "line": "xd"}).raise_for_status()
        assert b"\x01\x02" in xd.sent and b"\x01\x02" not in xp.sent        # the board frames go to both lines
        assert engine.recent[-1]["line"] == "xd"
        assert client.post("/api/send/raw", json={"hex": "01", "line": "zz"}).status_code == 400


def test_preset_and_timeout_api():
    _, client = make()
    with client:
        s = client.post("/api/preset", json={"key": "DEB_U9_A"}).json()
        assert s["periods"] == 1 and s["clock"]["period_length"] == 32 * 60 and s["horns"]["shift_enabled"]
        assert client.post("/api/timeout", json={"team": "home"}).status_code == 409  # U9: no timeouts
        client.post("/api/preset", json={"key": "DEB_SENIOR"}).raise_for_status()
        client.post("/api/pregame/begin")   # a preset starts a new game: pregame has no timeouts
        s = client.post("/api/timeout", json={"team": "home"}).json()
        assert s["timeout"]["active"] and s["timeout"]["team"] == "home"


def test_horn_goes_to_the_board_when_sending():
    engine, client = make()
    with client:
        client.post("/api/horn", json={"pattern": "short"}).raise_for_status()
        deadline = time.time() + 2
        while time.time() < deadline and not any(f.startswith(b"f\x03f\x03") for f in engine.transport.sent):
            time.sleep(0.05)
        assert any(f.startswith(b"f\x03f\x03") for f in engine.transport.sent)


def test_period_change_sends_score_telegram_with_period():
    engine, client = make()
    with client:
        client.post("/api/period", json={"value": 2}).raise_for_status()
        want = bytes.fromhex("62 3f 3f 30 3f 30 3f 32 3f 3f 20 03")
        deadline = time.time() + 2
        while time.time() < deadline and want not in engine.transport.sent:
            time.sleep(0.05)
        assert want in engine.transport.sent


def test_period_end_sends_end_sequence():
    engine, client = make()
    with client:
        # the captured XP 280 sequence (20:00 stopped); the last-minute display (#259, on by default) shows 0:00 instead
        client.post("/api/settings", json={"tenths_last_minute": False}).raise_for_status()
        client.post("/api/clock", json={"display": "19:59"}).raise_for_status()
        client.post("/api/clock/start").raise_for_status()
        stop = bytes.fromhex("61 32 30 30 30 3d 3f 3f 3f 30 3f 30 30 32 03")
        deadline = time.time() + 4
        while time.time() < deadline and stop not in engine.transport.sent:
            time.sleep(0.05)
        sent = engine.transport.sent
        assert stop in sent and bytes.fromhex("65 03") in sent
        assert sent.index(bytes.fromhex("65 03")) < sent.index(stop)


def test_reset_sends_stopped_time_then_score_like_the_xp280():
    engine, client = make()
    with client:
        client.post("/api/score", json={"team": "home", "value": 12}).raise_for_status()
        client.post("/api/clock", json={"display": "05:00"}).raise_for_status()
        time.sleep(0.4)
        engine.transport.sent.clear()
        client.post("/api/reset").raise_for_status()
        t = bytes.fromhex("61 3f 30 30 30 3d 3f 3f 3f 30 3f 30 30 32 03")   # a?000=???0?002
        b = bytes.fromhex("62 3f 3f 3f 3f 3f 3f 3f 3f 3f 20 03")            # b????????? : no game, score dark (2026-12-08)
        deadline = time.time() + 2
        while time.time() < deadline and not (t in engine.transport.sent and b in engine.transport.sent):
            time.sleep(0.05)
        sent = engine.transport.sent
        assert t in sent and b in sent and sent.index(t) < sent.index(b)


def test_home_timeout_sends_countdown_telegrams():
    engine, client = make()
    with client:
        client.post("/api/timeout", json={"team": "home"}).raise_for_status()
        deadline = time.time() + 2
        frames = lambda: [f for f in engine.transport.sent if f.endswith(b"102\x03") and f[7:8] == b"8"]
        while time.time() < deadline and not frames():
            time.sleep(0.05)
        assert frames() and frames()[0] in (b"a?030=?8???102\x03", b"a?029=?8???102\x03")


def test_board_clear_sends_blank_telegrams():
    engine, client = make()
    with client:
        client.post("/api/board/clear").raise_for_status()
        deadline = time.time() + 2
        while time.time() < deadline and b"b????????? \x03" not in engine.transport.sent:
            time.sleep(0.05)
        assert b"a??????????   \x03" in engine.transport.sent and b"b????????? \x03" in engine.transport.sent


def test_intermission_countdown_goes_to_the_board():
    engine, client = make()
    with client:
        client.post("/api/settings", json={"intermission_minutes": 15}).raise_for_status()
        client.post("/api/clock", json={"display": "19:59"}).raise_for_status()
        client.post("/api/clock/start").raise_for_status()
        want = (b"a1500?=????001\x03", b"a1459?=????001\x03")
        deadline = time.time() + 4
        while time.time() < deadline and not any(w in engine.transport.sent for w in want):
            time.sleep(0.05)
        sent = engine.transport.sent
        assert any(w in sent for w in want)
        assert sent.index(b"e\x03") < min(sent.index(w) for w in want if w in sent)


def test_selecting_a_game_mode_initializes_the_board_even_without_changes():
    engine, client = make()
    with client:
        time.sleep(0.4)
        engine.transport.sent.clear()
        client.post("/api/preset", json={"key": "DEB_SENIOR"}).raise_for_status()
        t = bytes.fromhex("61 3f 30 30 30 3d 3f 3f 3f 30 3f 30 30 32 03")   # a?000=???0?002
        b = bytes.fromhex("62 3f 3f 3f 3f 3f 3f 3f 3f 3f 20 03")            # b????????? : no game, score dark (2026-12-08)
        deadline = time.time() + 2
        while time.time() < deadline and not (t in engine.transport.sent and b in engine.transport.sent):
            time.sleep(0.05)
        sent = engine.transport.sent
        assert t in sent and b in sent and sent.index(t) < sent.index(b)


def test_penalties_go_to_the_xd_line():
    xp, xd = MockTransport(), MockTransport()
    engine = Engine(xp, Scoreboard(), auto_send=True, extra_lines={"xd": xd})
    client = TestClient(create_app(engine, "captures", trusted_hosts={"testclient"}))
    with client:
        client.post("/api/pregame/begin")
        client.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": 7}).raise_for_status()
        want = bytes.fromhex("67 3f 3f 3f 3f 3f 32 3f 3f 3f 3f 03")
        deadline = time.time() + 2
        while time.time() < deadline and want not in xd.sent:
            time.sleep(0.05)
        assert want in xd.sent and bytes.fromhex("68 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 03") in xd.sent
        assert not any(f[:1] in (b"g", b"h") for f in xp.sent)


def test_two_misconducts_light_both_lamps_on_the_xd_line():
    xp, xd = MockTransport(), MockTransport()
    engine = Engine(xp, Scoreboard(), auto_send=True, extra_lines={"xd": xd})
    client = TestClient(create_app(engine, "captures", trusted_hosts={"testclient"}))
    with client:
        client.post("/api/pregame/begin")
        for _ in range(2):
            client.post("/api/penalty/add", json={"team": "home", "minutes": 10}).raise_for_status()
        want = protocol.encode_penalties("home", "", "", True, True)         # both lamps, the rows stay free (#249: lamp only)
        deadline = time.time() + 2
        while time.time() < deadline and want not in xd.sent:
            time.sleep(0.05)
        assert want in xd.sent


def test_period_end_sequence_is_sent_once_during_the_intermission():
    engine, client = make()
    with client:
        client.post("/api/settings", json={"intermission_minutes": 15}).raise_for_status()
        client.post("/api/clock", json={"display": "19:59"}).raise_for_status()
        client.post("/api/clock/start").raise_for_status()
        time.sleep(2.5)
        assert engine.transport.sent.count(b"e\x03") == 1


def test_last_minute_of_a_countdown_with_hundredths():
    # #259: the whole last minute as seconds, tenths and hundredths ("59:47"), paced at the configured interval
    engine, client = make()
    with client:
        client.post("/api/settings", json={"tenths_last_minute": True}).raise_for_status()
        client.post("/api/clock", json={"count_down": True}).raise_for_status()
        client.post("/api/clock", json={"display": "01:01"}).raise_for_status()
        client.post("/api/clock/start").raise_for_status()
        time.sleep(1.8)
        s = client.get("/api/state").json()
        assert s["clock"]["tenths_active"] and re.fullmatch(r"59\.\d\d", s["clock"]["display"])
        last = [f for f in engine.transport.sent if f[:1] == b"a" and f[1:3] == b"59" and f[13:14] == b"1"]
        assert len(last) >= 8                        # about every 55 ms for 0.8 s
        assert len(set(last)) == len(last)           # never the same telegram twice
        assert len({f[4:5] for f in last}) >= 4      # the hundredths vary (55 ms, not a multiple of 10 ms)
        client.post("/api/clock/stop").raise_for_status()
        time.sleep(0.3)
        stop = [f for f in engine.transport.sent if f.endswith(b"002\x03")][-1]
        assert stop[1:3] in (b"59", b"58") and stop[9:10] == stop[3:4]   # SS:th of the stop moment, [9] its tenth
        assert stop == [f for f in engine.transport.sent if f[:1] == b"a"][-1]   # nothing paced after the stop


def test_last_minute_interval_config():
    engine, client = make()
    with client:
        assert client.get("/api/config").json()["last_minute_interval_ms"] == 55
        assert client.get("/api/state").json()["clock"]["tenths_last_minute"] is True   # on by default (#259)
        assert engine.last_minute_interval_s == 0.055
        assert client.post("/api/config", json={"last_minute_interval_ms": 70}).status_code == 401   # admin only
        unlock(client)
        assert client.post("/api/config", json={"last_minute_interval_ms": 49}).status_code == 422
        assert client.post("/api/config", json={"last_minute_interval_ms": 101}).status_code == 422
        assert client.post("/api/config", json={"last_minute_interval_ms": 70}).json()["last_minute_interval_ms"] == 70
        assert engine.last_minute_interval_s == 0.07


def test_clock_period_length_is_bounded():
    _, client = make()
    with client:
        r = client.post("/api/clock", json={"period_length": 7000, "display": "100:00"})
        assert r.status_code == 422
        assert client.post("/api/clock", json={"period_length": 99 * 60 + 59}).status_code == 200


def test_switching_tx_back_on_refreshes_the_board():
    engine, client = make()
    with client:
        unlock(client)
        time.sleep(0.4)
        client.post("/api/config", json={"tx_enabled": False}).raise_for_status()
        time.sleep(0.2)
        engine.transport.sent.clear()
        client.post("/api/config", json={"tx_enabled": True}).raise_for_status()
        t = bytes.fromhex("61 3f 30 30 30 3d 3f 3f 3f 30 3f 30 30 32 03")   # a?000=???0?002
        b = bytes.fromhex("62 3f 3f 30 3f 30 3f 31 3f 3f 20 03")            # b??0?0?1??
        deadline = time.time() + 2
        while time.time() < deadline and not (t in engine.transport.sent and b in engine.transport.sent):
            time.sleep(0.05)
        assert t in engine.transport.sent and b in engine.transport.sent


def test_send_score_returns_the_frame_with_the_period():
    _, client = make(auto_send=False)
    with client:
        unlock(client)
        client.post("/api/period", json={"value": 2}).raise_for_status()
        r = client.post("/api/send/score").json()
        assert r["sent"] == "62 3f 3f 30 3f 30 3f 32 3f 3f 20 03"


class ClosableTransport(Transport):
    """Raises when written to after stop(), like a closed serial port."""
    tx_enabled = True

    def __init__(self):
        super().__init__()
        self.closed = False
        self.sent = []

    def stop(self):
        self.closed = True

    def send(self, data):
        if self.closed:
            raise OSError("port closed")
        self.sent.append(data)


def tx_threads():
    import threading
    return [t for t in threading.enumerate() if t.name.startswith("tx-") and t.is_alive()]


def test_lifespans_leave_no_tx_threads_and_no_send_errors_at_shutdown(caplog):
    before = len(tx_threads())
    for _ in range(3):
        line = ClosableTransport()
        engine, client = make(line)
        with client:
            client.post("/api/score", json={"team": "home", "delta": 1}).raise_for_status()
            client.post("/api/horn", json={"pattern": "end"}).raise_for_status()   # later blasts are still pending
            deadline = time.time() + 2
            while time.time() < deadline and not line.sent:
                time.sleep(0.02)
        assert line.closed
    assert len(tx_threads()) == before
    assert not [r for r in caplog.records if "send failed" in r.getMessage()]


def test_misconduct_rows_api_and_waiting_lamp():
    engine, client = make()
    with client:
        minor_only = protocol.encode_penalties("guest", penalty_display(120), penalty_display(0), False, False)   # the minor and no lamp
        s = client.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": 17, "misconduct": True}).json()   # 2+10
        row = s["guest"]["misconduct_rows"][0]
        assert row["waiting"] and not row["lamp"] and s["guest"]["ten_min"] is False
        assert engine._pen_frames()[1] == minor_only                       # lamp off while waiting: same frame as without it
        lamp_off = engine._pen_frames()[1]
        client.post("/api/penalty/clear", json={"team": "guest", "slot": 0}).raise_for_status()   # minor ends, 10 starts
        off = penalty_display(0)
        assert engine._pen_frames()[1] == protocol.encode_penalties("guest", off, off, True, False)     # the 10's lamp only, the row is free (#249)
        assert engine._pen_frames()[1] != minor_only
        client.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": 17}).raise_for_status()
        lamp_off = engine._pen_frames()[1]
        s = client.post("/api/misconduct/edit", json={"team": "guest", "row": 1, "remaining": "9:30", "number": 8, "set_number": True}).json()
        assert s["guest"]["misconduct_rows"][1]["remaining"] == 570 and s["guest"]["misconduct_rows"][1]["number"] == 8
        assert engine._pen_frames()[1] != lamp_off                         # lamp 2 on for the row-2 misconduct
        s = client.post("/api/misconduct/clear", json={"team": "guest", "row": 1}).json()
        assert s["guest"]["misconduct_rows"][1]["remaining"] == 0
        assert client.post("/api/misconduct/edit", json={"team": "guest", "row": 2}).status_code == 422


def test_penalty_and_misconduct_edit_with_a_non_numeric_remaining_is_422_not_500():
    _, client = make()
    with client:
        client.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": 3}).raise_for_status()
        client.post("/api/penalty/add", json={"team": "guest", "minutes": 10, "number": 4}).raise_for_status()
        for bad in ("abc", "1:xx", "a:b", "1:2:3"):
            assert client.post("/api/penalty/edit", json={"team": "guest", "slot": 0, "remaining": bad}).status_code == 422, bad
            assert client.post("/api/misconduct/edit", json={"team": "guest", "row": 0, "remaining": bad}).status_code == 422, bad
        assert client.post("/api/penalty/edit", json={"team": "guest", "slot": 0, "remaining": "1:30"}).status_code == 200
        assert client.post("/api/misconduct/edit", json={"team": "guest", "row": 0, "remaining": "90"}).status_code == 200


def test_manual_ten_min_switch_lights_lamp_1_when_row_2_only_holds_a_waiting_misconduct():
    engine, client = make()
    with client:
        board = engine.board
        board.add_penalty("guest", 2, 17, misconduct=True)              # its 10 waits for the 2, beside it (#203)
        board.add_penalty("guest", 10, 5)                               # 5's 10 runs
        row5 = next(i for i, m in enumerate(board.guest.mis_meta) if m["number"] == 5)
        board.clear_misconduct("guest", row5)                           # one lamp empty, the other waiting
        assert board.guest.misconducts[row5] == 0 and board.guest.mis_waiting(1 - row5)
        before = engine._pen_frames()[1]
        board.guest.ten_min_manual = True
        after = engine._pen_frames()[1]
        assert after != before
        off = penalty_display(120)
        assert after == protocol.encode_penalties("guest", off, penalty_display(0), True, False)


# ---- 2+10 through the real penalty dialog (owner finding: minor and misconduct counted at the same time) ----------
DIALOGS = Path(__file__).parent.parent / "stadionuhr" / "web" / "panel" / "dialogs.js"
DIALOG_CHECK = Path(__file__).parent / "penalty_dialog_check.mjs"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def dialog(team, number, kind):
    """What the real penaltyDialog (dialogs.js) does when the player number is typed on its keypad and a kind is tapped,
    run through node with a stubbed core.js (tests/penalty_dialog_check.mjs): {calls, toasts, closed}."""
    args = ["node", str(DIALOG_CHECK), str(DIALOGS), team, number, kind]
    return json.loads(subprocess.run(args, capture_output=True, text=True, timeout=30, check=True).stdout)


def post_all(client, calls):
    s = None
    for c in calls:
        r = client.post(c["url"], json=c["body"])
        r.raise_for_status()
        s = r.json()
    return s


@needs_node
def test_two_plus_ten_from_the_dialog_is_one_call_and_the_ten_waits_for_the_minor():
    d = dialog("guest", "17", "2+10")
    assert [c["body"] for c in d["calls"]] == [{"team": "guest", "minutes": 2, "number": 17, "double": False,
                                               "misconduct": True}]
    _, client = make()
    with client:
        s = post_all(client, d["calls"])
        g = s["guest"]
        assert g["penalties"][0]["number"] == 17 and g["penalties"][0]["remaining"] == 120
        row = g["misconduct_rows"][0]
        assert (row["number"], row["remaining"], row["waiting"], row["lamp"], g["ten_min"]) == (17, 600, True, False, False)
        s = client.post("/api/penalty/clear", json={"team": "guest", "slot": 0}).json()     # minor served
        row = s["guest"]["misconduct_rows"][0]
        assert not row["waiting"] and row["lamp"] and s["guest"]["ten_min"]


def test_two_plus_ten_in_one_call_chains_even_without_a_number():
    _, client = make()
    with client:
        s = client.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": None, "double": False,
                                                  "misconduct": True}).json()
        row = s["home"]["misconduct_rows"][0]
        assert row["waiting"] and not row["lamp"] and not s["home"]["ten_min"]
        s = client.post("/api/penalty/add", json={"team": "home", "minutes": 2, "number": None}).json()
        assert s["home"]["misconduct_rows"][0]["waiting"]          # another unnumbered minor: still only the linked one
        s = client.post("/api/penalty/clear", json={"team": "home", "slot": 0}).json()
        assert not s["home"]["misconduct_rows"][0]["waiting"] and s["home"]["ten_min"]
        assert client.post("/api/penalty/add", json={"team": "home", "minutes": 10, "misconduct": True}).status_code == 400


@needs_node
@pytest.mark.parametrize("kind", ["2+10", "10"])
def test_dialog_refuses_a_misconduct_without_a_player_number(kind):
    d = dialog("guest", "", kind)
    assert d["calls"] == [] and not d["closed"]
    assert [x["msg"] for x in d["toasts"]] == ["pen.numberRequired"]


@needs_node
def test_minor_then_ten_entered_separately_in_the_same_game_second_are_one_call():
    calls = dialog("guest", "17", "2")["calls"] + dialog("guest", "17", "10")["calls"]
    assert [c["body"]["minutes"] for c in calls] == [2, 10]
    _, client = make()
    with client:
        s = post_all(client, calls)
        assert s["guest"]["misconduct_rows"][0]["waiting"] and not s["guest"]["ten_min"]      # hockey-online sameCall: one call


def test_minor_and_numberless_ten_in_two_calls_cannot_chain_which_is_why_the_dialog_needs_the_number():
    _, client = make()
    with client:
        client.post("/api/penalty/add", json={"team": "guest", "minutes": 2, "number": None}).raise_for_status()
        s = client.post("/api/penalty/add", json={"team": "guest", "minutes": 10, "number": None}).json()
        assert not s["guest"]["misconduct_rows"][0]["waiting"] and s["guest"]["ten_min"]
