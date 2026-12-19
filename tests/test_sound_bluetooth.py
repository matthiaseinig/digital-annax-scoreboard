"""Bluetooth audio (docs/SOUND.md "Bluetooth"): pairing mode and confirmation, known devices, connect/disconnect/remove,
the phone's stream as the music layer (MUSIK STOPP, clock, local music, master volume, ducking), AVRCP, the external
source contract, no blocking of the sound worker, and the API roles. Strict fakes only (tests/bt_fakes.py)."""
import json
import threading
import time

import pytest
from bt_fakes import PHONE, PHONE2, FakeBlueZ, FakePactl
from fastapi.testclient import TestClient
from sound_fakes import FakeClock, board, make_service, tile

from stadionuhr.sound.bluetooth import (
    CONFIRM_TIMEOUT_S,
    PAIR_WINDOW_S,
    BackendUnavailable,
    Bluetooth,
    StreamLevel,
    silence_bluetooth_streams,
)
from stadionuhr.sound.errors import SoundError

PLAYING = {"status": "playing", "title": "Hells Bells", "artist": "AC/DC"}


class Wall:
    def __init__(self):
        self.t = 1_763_800_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def rig(tmp_path):
    clock, wall, bz, pa = FakeClock(), Wall(), FakeBlueZ(), FakePactl()
    bt = Bluetooth(tmp_path, bz, run=pa, clock=clock, wall=wall, start_thread=False)
    bt.start()
    return bt, bz, pa, clock, wall, tmp_path


def adapter_sets(bz):
    return [c[1] for c in bz.calls if c[0] == "set_adapter"]


# ---- no Bluetooth on this system ------------------------------------------------------------------------------------
def test_without_a_backend_bluetooth_is_off_and_refuses_actions(tmp_path):
    bt = Bluetooth(tmp_path, None, run=FakePactl(), start_thread=False)
    bt.start()
    st = bt.status()
    assert st["available"] is False and st["reason"] == "not_installed" and st["devices"] == []
    for fn in (bt.start_pairing, lambda: bt.connect(PHONE), lambda: bt.remove(PHONE)):
        with pytest.raises(SoundError) as e:
            fn()
        assert e.value.status == 409 and e.value.code == "not_installed"


def test_missing_dbus_next_or_bluez_is_reported_not_raised(tmp_path):
    bz = FakeBlueZ()
    bz.fail_open = BackendUnavailable("no_dbus")
    bt = Bluetooth(tmp_path, bz, run=FakePactl(), clock=FakeClock(), start_thread=False)
    bt.start()
    assert bt.status()["reason"] == "no_dbus" and bt.available() is False


def test_start_prepares_the_adapter_name_powered_and_never_leaves_pairing_on(rig):
    bt, bz, *_ = rig
    assert adapter_sets(bz)[0] == (("alias", "Stadion"), ("discoverable", False), ("discoverable_timeout", PAIR_WINDOW_S),
                                   ("pairable", False), ("pairable_timeout", PAIR_WINDOW_S), ("powered", True))
    st = bt.status()
    assert st["available"] and st["powered"] and st["name"] == "Stadion" and st["pairing"] is False


# ---- pairing mode -----------------------------------------------------------------------------------------------------
def test_pairing_mode_on_for_two_minutes_then_off_by_itself(rig):
    bt, bz, pa, clock, *_ = rig
    r = bt.start_pairing()
    assert r == {"ok": True, "pairing": True, "pair_remaining_s": PAIR_WINDOW_S}
    assert bz.props["discoverable"] and bz.props["pairable"] and bz.props["discoverable_timeout"] == 120
    assert bt.public()["pairing"] is True and bt.public()["pair_remaining_s"] == 120
    clock.t += PAIR_WINDOW_S - 1
    bt.tick()
    assert bt.public()["pairing"] and bt.public()["pair_remaining_s"] == 1 and bz.props["discoverable"]
    clock.t += 1
    bt.tick()
    assert bt.public()["pairing"] is False and not bz.props["discoverable"] and not bz.props["pairable"]
    assert pa.calls == []                                          # no phone connected: no pactl at all


def test_pairing_mode_stopped_early(rig):
    bt, bz, *_ = rig
    bt.start_pairing()
    assert bt.stop_pairing() == {"ok": True, "pairing": False}
    assert not bz.props["discoverable"] and not bz.props["pairable"] and bt.status()["pairing"] is False


def test_pairing_without_adapter_is_refused(tmp_path):
    bt = Bluetooth(tmp_path, FakeBlueZ(adapter=False), run=FakePactl(), clock=FakeClock(), start_thread=False)
    bt.start()
    with pytest.raises(SoundError) as e:
        bt.start_pairing()
    assert e.value.code == "no_adapter" and bt.status()["reason"] == "no_adapter"


def test_a_pairing_request_outside_pairing_mode_is_rejected_at_once(rig):
    bt, bz, *_ = rig
    fut = bt.agent_request("confirm", PHONE, "Eve", 111111)
    assert fut.done() and fut.result() is False and bt.status()["request"] is None


# ---- confirmation on the panel -------------------------------------------------------------------------------------
def test_confirm_accept_pairs_trusts_and_lists_the_phone_and_ends_pairing_mode(rig):
    bt, bz, pa, clock, wall, tmp = rig
    bt.start_pairing()
    t = bz.phone_pairs(PHONE, "Jonas iPhone", passkey=4711)
    for _ in range(200):
        if bt.status()["request"]:
            break
        time.sleep(0.005)
    req = bt.status()["request"]
    assert req["kind"] == "confirm" and req["name"] == "Jonas iPhone" and req["address"] == PHONE
    assert req["passkey"] == "004711"                             # the six digits the phone shows
    assert bt.public()["request"] == req["id"] and "Jonas" not in json.dumps(bt.public())
    assert bt.confirm(req["id"], True) == {"ok": True, "accepted": True}
    t.join(2)
    assert t.box["result"] is True
    bt.tick()
    assert ("set_trusted", PHONE, True) in bz.calls and bz.devs[PHONE]["trusted"]
    assert bt.public()["pairing"] is False and not bz.props["discoverable"]       # one phone per pairing mode
    devs = bt.status()["devices"]
    assert [(d["address"], d["name"], d["trusted"], d["last_connected"]) for d in devs] == [(PHONE, "Jonas iPhone", True, None)]


def test_confirm_reject_leaves_the_phone_unpaired_and_unlisted(rig):
    bt, bz, *_ = rig
    bt.start_pairing()
    t = bz.phone_pairs(PHONE, "Fremd")
    for _ in range(200):
        if bt.status()["request"]:
            break
        time.sleep(0.005)
    bt.confirm(bt.status()["request"]["id"], False)
    t.join(2)
    bt.tick()
    assert t.box["result"] is False and not bz.devs[PHONE]["paired"]
    assert bt.status()["devices"] == [] and ("set_trusted", PHONE, True) not in bz.calls
    assert bt.public()["pairing"] is True                        # still open for the right phone


def test_an_unanswered_request_is_rejected_after_the_timeout_and_a_stale_answer_is_refused(rig):
    bt, bz, pa, clock, *_ = rig
    bt.start_pairing()
    fut = bt.agent_request("confirm", PHONE, "Phone", 1)
    rid = bt.status()["request"]["id"]
    assert bt.agent_request("confirm", PHONE2, "Other", 2).result() is False       # one request at a time
    clock.t += CONFIRM_TIMEOUT_S
    bt.tick()
    assert fut.result() is False and bt.status()["request"] is None
    with pytest.raises(SoundError) as e:
        bt.confirm(rid, True)
    assert e.value.status == 409 and e.value.code == "stale"


def test_just_works_asks_the_panel_too_and_bluez_cancel_clears_the_dialog(rig):
    bt, bz, *_ = rig
    bt.start_pairing()
    fut = bt.agent_request("authorize", PHONE, "Android", None)
    assert bt.status()["request"]["kind"] == "authorize" and bt.status()["request"]["passkey"] is None
    bt.agent_cancel()
    assert fut.result() is False and bt.status()["request"] is None


def test_an_untrusted_device_may_not_use_audio_but_a_trusted_one_may(rig):
    bt, bz, *_ = rig
    bz.add_paired(PHONE, "Known", trusted=True)
    bz.add_paired(PHONE2, "Old", trusted=False)
    bt.tick()
    assert bt.authorize_service(PHONE) is True and bt.authorize_service(PHONE2) is False
    assert bt.authorize_service("nonsense") is False


# ---- known devices -----------------------------------------------------------------------------------------------------
def test_known_devices_with_last_connected_survive_a_restart(rig):
    bt, bz, pa, clock, wall, tmp = rig
    bz.add_paired(PHONE, "Jonas iPhone")
    bz.add_paired(PHONE2, "DJ Android")
    bt.tick()
    assert {d["address"]: d["last_connected"] for d in bt.status()["devices"]} == {PHONE: None, PHONE2: None}
    assert bz.phone_connects(PHONE2)
    bt.tick()
    first = round(wall.t)
    wall.t += 3600
    bz.devs[PHONE2]["connected"] = False
    bz.phone_connects(PHONE)
    clock.t += 1
    bt.tick()
    devs = bt.status()["devices"]
    assert [(d["address"], d["connected"], d["last_connected"]) for d in devs] == [
        (PHONE, True, first + 3600), (PHONE2, False, first)]                # connected first, then most recent
    assert bt.status()["connected"] == {"address": PHONE, "name": "Jonas iPhone"}
    saved = json.loads((tmp / "bluetooth.json").read_text())["devices"]
    assert saved[PHONE2] == {"name": "DJ Android", "last_connected": first}
    again = Bluetooth(tmp, bz, run=pa, clock=clock, wall=wall, start_thread=False)
    again.start()
    assert [(d["address"], d["last_connected"]) for d in again.status()["devices"]] == [(PHONE, first + 3600), (PHONE2, first)]


def test_a_known_phone_reconnects_without_pairing_again(rig):
    bt, bz, *_ = rig
    bz.add_paired(PHONE, "Known", trusted=True)
    bt.tick()
    assert bz.phone_connects(PHONE) is True
    bt.tick()
    assert bt.public()["connected"] is True and bt.status()["request"] is None


# ---- connect, disconnect, remove -----------------------------------------------------------------------------------
def test_connect_from_the_pi_disconnects_the_other_phone_first(rig):
    bt, bz, *_ = rig
    bz.add_paired(PHONE, "A")
    bz.add_paired(PHONE2, "B", connected=True)
    bt.tick()
    assert bt.connect(PHONE.lower()) == {"ok": True, "connected": PHONE}
    assert [c for c in bz.calls if c[0] in ("connect", "disconnect")] == [("disconnect", PHONE2), ("connect", PHONE)]
    assert bt.status()["connected"]["address"] == PHONE and bt.public()["busy"] is False
    assert bt.disconnect(PHONE) == {"ok": True, "connected": None}
    assert ("disconnect", PHONE) in bz.calls and bt.status()["connected"] is None


def test_connect_errors_are_reported_and_unknown_or_bad_addresses_refused(rig):
    bt, bz, *_ = rig
    bz.add_paired(PHONE, "Away")
    bz.devs[PHONE]["in_range"] = False
    bt.tick()
    with pytest.raises(SoundError) as e:
        bt.connect(PHONE)
    assert e.value.status == 502 and e.value.code == "bluez_failed" and bt.status()["error"] == "bluez_failed"
    with pytest.raises(SoundError) as e:
        bt.connect(PHONE2)
    assert e.value.status == 404
    with pytest.raises(SoundError) as e:
        bt.connect("AA:BB:CC:DD:EE")
    assert e.value.status == 400
    assert not any(c[0] == "connect" and c[1] == PHONE2 for c in bz.calls)


def test_remove_unpairs_and_forgets_the_phone(rig):
    bt, bz, pa, clock, wall, tmp = rig
    bz.add_paired(PHONE, "Gone soon", connected=True)
    bz.add_paired(PHONE2, "Stays")
    bt.tick()
    assert json.loads((tmp / "bluetooth.json").read_text())["devices"].keys() == {PHONE, PHONE2}
    assert bt.remove(PHONE) == {"ok": True, "removed": PHONE}
    assert ("remove", PHONE) in bz.calls and PHONE not in bz.devs
    assert [d["address"] for d in bt.status()["devices"]] == [PHONE2]
    assert set(json.loads((tmp / "bluetooth.json").read_text())["devices"]) == {PHONE2}
    with pytest.raises(SoundError) as e:                          # forgotten: no reconnect from the panel
        bt.connect(PHONE)
    assert e.value.status == 404
    with pytest.raises(SoundError) as e:
        bt.remove(PHONE)
    assert e.value.status == 404


# ---- the phone's stream as the music layer ---------------------------------------------------------------------------
def bt_service(tmp_path, player=PLAYING):
    bz, pa, wall = FakeBlueZ(), FakePactl(), Wall()
    holder = {}

    def make(clock):
        holder["bt"] = Bluetooth(tmp_path, bz, run=pa, clock=clock, wall=wall, start_thread=False)
        return holder["bt"]
    svc = make_service(tmp_path, bluetooth=make)
    svc.put_board(board([tile("song", svc.ids["a"]), tile("song2", svc.ids["b"]),
                         tile("duck", svc.ids["c"], kind="effect", music_bed="duck"),
                         tile("pause", svc.ids["d"], kind="effect", music_bed="pause")], [("pl", ["song", "song2"], "cycle")]))
    bt = holder["bt"]
    bt.start()
    bz.add_paired(PHONE, "DJ", connected=True, player=dict(player) if player else None)
    pa.add_stream(41)
    pa.add_stream(7, bluez=False)                                  # an mpv voice: never touched by Bluetooth
    bt.tick()
    return svc, bt, bz, pa


def settle(svc, bt, seconds=2.0):
    for _ in range(int(seconds / 0.1)):
        svc.fake_clock.t += 0.1
        svc.tick()
        bt.level_tick()


def test_master_and_music_volume_apply_to_the_phones_stream(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path)
    settle(svc, bt)
    assert pa.audible(41) == 80                                    # master 0.8 x music 1.0
    svc.set_volume(master=0.5)
    settle(svc, bt)
    assert pa.audible(41) == 50
    svc.set_volume(music=0.5)
    settle(svc, bt)
    assert pa.audible(41) == 25
    assert pa.inputs[7]["pct"] == 100 and not pa.inputs[7]["mute"]


def test_musik_stopp_mutes_the_phone_at_once_and_pauses_it_musik_start_resumes(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path)
    settle(svc, bt)
    assert pa.audible(41) == 80
    svc.lock_music()
    assert pa.audible(41) == 0 and pa.inputs[41]["mute"] is True   # at once, no ramp, before any tick
    assert ("player_cmd", PHONE, "pause") in bz.calls and bz.players[PHONE]["status"] == "paused"
    settle(svc, bt)
    assert pa.audible(41) == 0
    bz.players[PHONE]["status"] = "playing"                        # the phone plays on by itself: still silent
    pa.add_stream(42)                                              # and a new stream (next track) is muted too
    settle(svc, bt)
    assert pa.audible(41) == 0 and pa.audible(42) == 0
    bz.players[PHONE]["status"] = "paused"
    bt.tick()
    svc.unlock_music()
    assert ("player_cmd", PHONE, "play") in bz.calls
    settle(svc, bt)
    assert pa.audible(41) == 80


def faceoff_game(svc, bt, **over):
    """A game under way with the clock stopped; the phone plays at full level."""
    from stadionuhr.state import Scoreboard
    b = Scoreboard(preset="DEB_SENIOR")
    b.clock.set_elapsed(300)
    svc.on_state(b.snapshot())
    settle(svc, bt)
    return b


def test_392_the_phones_stream_goes_to_zero_in_one_step_at_the_faceoff_without_a_lock(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path)
    b = faceoff_game(svc, bt)
    assert pa.audible(41) == 80
    b.start_clock()
    svc.on_state(b.snapshot())
    assert pa.audible(41) == 0 and pa.inputs[41]["mute"] is True   # before any tick: no ramp
    assert svc.locked is False and svc.snapshot()["locked"] is False
    assert not any(c == ("player_cmd", PHONE, "pause") for c in bz.calls)    # the phone is not paused: no MUSIK STOPP


def test_392_the_phone_ramps_back_up_at_the_next_stoppage_as_before(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path)
    b = faceoff_game(svc, bt)
    b.start_clock()
    svc.on_state(b.snapshot())
    settle(svc, bt, 0.5)
    assert pa.audible(41) == 0
    b.stop_clock()
    svc.on_state(b.snapshot())
    settle(svc, bt, 0.5)
    assert 0 < pa.audible(41) < 80                                 # a ramp (1.5 s), not a jump
    settle(svc, bt, 2.0)
    assert pa.audible(41) == 80


def test_392_in_eisdisco_the_phone_still_ramps_down_at_the_clock_start(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path)
    b = faceoff_game(svc, bt)
    b.start_clock()
    snap = b.snapshot()
    snap["disco"] = {"active": True, "kind": "disco"}
    svc.on_state(snap)
    settle(svc, bt, 0.3)
    assert 0 < pa.audible(41) < 80                                 # unchanged: the 1.5 s ramp
    settle(svc, bt, 2.0)
    assert pa.audible(41) == 0


def test_musik_start_without_resume_does_not_restart_the_phone(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path)
    svc.lock_music()
    svc.unlock_music(resume=False)
    assert ("player_cmd", PHONE, "play") not in bz.calls


def test_running_clock_and_local_music_silence_the_phone_and_starting_the_player_pauses_it(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path)
    settle(svc, bt)
    svc.on_state({"clock": {"running": True}, "period": 1, "home": {"score": 0, "penalties": []},
                  "guest": {"score": 0, "penalties": []}})
    settle(svc, bt)
    assert pa.audible(41) == 0
    svc.on_state({"clock": {"running": False}, "period": 1, "home": {"score": 0, "penalties": []},
                  "guest": {"score": 0, "penalties": []}})
    settle(svc, bt)
    assert pa.audible(41) == 80
    svc.player_play("pl")                                          # local music: one source, the phone pauses
    assert ("player_cmd", PHONE, "pause") in bz.calls
    settle(svc, bt)
    assert pa.audible(41) == 0
    svc.stop("music")
    settle(svc, bt, 3)
    assert pa.audible(41) == 80                                    # back when the local music is gone


def test_effects_duck_or_pause_the_phone_like_other_music(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path)
    settle(svc, bt)
    svc.play_tile("duck")
    settle(svc, bt, 1.0)
    assert pa.audible(41) == 20                                    # duck level 0.25 x master 0.8
    svc.stop("effects")
    settle(svc, bt, 3)
    svc.play_tile("pause")
    settle(svc, bt, 1.5)
    assert pa.audible(41) == 0                                     # ramped down within FADE_S


def test_external_contract_and_avrcp_controls(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path)
    e = svc.external()
    assert e["source"] == "bluetooth" and e["available"]["bluetooth"] is True and e["controls"] is True
    assert e["now_playing"] == {"title": "Hells Bells", "artist": "AC/DC"} and e["playing"] is True
    assert svc.external_control("playpause") == {"ok": True, "command": "pause"}
    assert svc.external_control("playpause") == {"ok": True, "command": "play"}
    svc.external_control("next")
    svc.external_control("prev")
    assert [c[2] for c in bz.calls if c[0] == "player_cmd"] == ["pause", "play", "next", "previous"]
    svc.lock_music()
    with pytest.raises(SoundError) as ex:                          # under MUSIK STOPP nothing starts
        svc.external_control("next")
    assert ex.value.status == 423
    bt.tick()
    with pytest.raises(SoundError) as ex:
        svc.external_control("playpause")
    assert ex.value.status == 423
    with pytest.raises(SoundError) as ex:
        svc.external_control("eject")
    assert ex.value.status == 400


def test_a_phone_without_avrcp_player_has_no_controls(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path, player=None)
    e = svc.external()
    assert e["source"] == "bluetooth" and e["controls"] is False and e["now_playing"] is None
    with pytest.raises(SoundError) as ex:
        svc.external_control("playpause")
    assert ex.value.status == 501


def test_the_public_snapshot_carries_no_names_or_addresses(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path)
    snap = json.dumps(svc.snapshot())
    assert '"bluetooth"' in snap and PHONE not in snap and "DJ" not in snap and "Hells" not in snap
    assert svc.snapshot()["bluetooth"]["connected"] is True and svc.snapshot()["bluetooth"]["playing"] is True


def test_server_fallback_mutes_only_bluez_streams():
    pa = FakePactl()
    pa.add_stream(3)
    pa.add_stream(9, bluez=False)
    assert silence_bluetooth_streams(pa) == 1
    assert pa.inputs[3]["mute"] is True and pa.inputs[9]["mute"] is False


# ---- no blocking -------------------------------------------------------------------------------------------------------
def test_a_slow_bluez_never_delays_the_sound_worker_or_musik_stopp(tmp_path):
    """BlueZ answers each call after 1.5 s: tiles, events and MUSIK STOPP stay instant; API calls answer 'pending'."""
    import io

    from sound_fakes import FakePlayer, StrictRunner, wav_bytes

    from stadionuhr.config import Config
    from stadionuhr.sound.library import Library
    from stadionuhr.sound.service import SoundService

    bz, pa = FakeBlueZ(), FakePactl()
    bz.add_paired(PHONE, "DJ", connected=True, player=dict(PLAYING))
    pa.add_stream(41)
    bt = Bluetooth(tmp_path, bz, run=pa)
    lib = Library(tmp_path / "sounds", disk_free=lambda p: 10**10, probe=lambda p, e: 10_000)
    sid = lib.add_stream("a.wav", io.BytesIO(wav_bytes()))["id"]
    player = FakePlayer(time.monotonic)
    svc = SoundService(tmp_path, Config(tmp_path), player=player, run=StrictRunner(), library=lib, bluetooth=bt)
    try:
        svc.put_board(board([tile("song", sid)]))
        svc.startup()
        deadline = time.monotonic() + 3
        while not bt.public().get("connected") and time.monotonic() < deadline:
            time.sleep(0.01)
        assert bt.public()["connected"], "the Bluetooth thread did not poll"
        bz.slow = 1.5
        bt.changed()                                               # the Bluetooth thread is now inside slow calls
        time.sleep(0.05)
        t0 = time.monotonic()
        svc.play_tile("song")
        svc.on_state({"clock": {"running": False}, "period": 1, "home": {"score": 0, "penalties": []},
                      "guest": {"score": 0, "penalties": []}})
        assert time.monotonic() - t0 < 0.5 and player.started()
        t0 = time.monotonic()
        svc.lock_music()
        assert time.monotonic() - t0 < 0.5
        deadline = time.monotonic() + 1.0                          # the level thread mutes, whatever BlueZ does
        while pa.audible(41) != 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pa.audible(41) == 0 and time.monotonic() - t0 < 1.0
        t0 = time.monotonic()
        r = svc.handle("bluetooth_pairing", {"on": True})
        assert r == {"ok": True, "pending": True} and time.monotonic() - t0 < 1.8
    finally:
        bz.slow = 0
        svc.close()
    assert not any(t.name in ("sound-bluetooth", "sound-bt-level") and t.is_alive() for t in threading.enumerate())


# ---- API --------------------------------------------------------------------------------------------------------------
LOCAL = ("127.0.0.1", 5000)
OTHER = ("192.168.9.9", 5000)


@pytest.fixture
def api(tmp_path):
    from stadionuhr.engine import Engine
    from stadionuhr.server import create_app
    from stadionuhr.state import Scoreboard
    from stadionuhr.transport import MockTransport
    svc, bt, bz, pa = bt_service(tmp_path)
    bz.add_paired(PHONE2, "Zweites Handy")
    bt.tick()
    engine = Engine(MockTransport(), Scoreboard())
    app = create_app(engine, "captures", sound=svc)
    return (lambda host=LOCAL: TestClient(app, client=host)), svc, bt, bz


BT_ROUTES = [("get", "/api/sound/bluetooth"), ("post", "/api/sound/bluetooth/pairing"), ("post", "/api/sound/bluetooth/confirm"),
             ("post", f"/api/sound/bluetooth/devices/{PHONE2}/connect"),
             ("post", f"/api/sound/bluetooth/devices/{PHONE}/disconnect"), ("delete", f"/api/sound/bluetooth/devices/{PHONE2}"),
             ("get", "/api/sound/external"), ("post", "/api/sound/external/playpause")]


def test_viewers_get_401_and_see_no_phone_in_the_state(api):
    client, svc, bt, bz = api
    viewer = client(OTHER)
    for method, path in BT_ROUTES:
        assert getattr(viewer, method)(path).status_code == 401, path
    state = viewer.get("/api/state")
    assert state.status_code == 200
    text = state.text
    assert PHONE not in text and PHONE2 not in text and "Zweites" not in text and '"bluetooth"' in text
    assert bz.calls[-1][0] != "connect" and ("remove", PHONE2) not in bz.calls


def test_operator_pairs_connects_disconnects_and_removes(api):
    client, svc, bt, bz = api
    op = client()
    st = op.get("/api/sound/bluetooth").json()
    assert st["connected"]["address"] == PHONE and [d["address"] for d in st["devices"]] == [PHONE, PHONE2]
    e = op.get("/api/sound/external").json()
    assert e["source"] == "bluetooth" and e["now_playing"]["title"] == "Hells Bells"
    assert op.post("/api/sound/external/playpause").json()["command"] == "pause"
    assert op.post("/api/sound/bluetooth/pairing", json={"on": True}).json()["pairing"] is True
    assert op.post("/api/sound/bluetooth/pairing", json={"on": False}).json()["pairing"] is False
    assert op.post(f"/api/sound/bluetooth/devices/{PHONE2.lower()}/connect").json() == {"ok": True, "connected": PHONE2}
    assert op.post(f"/api/sound/bluetooth/devices/{PHONE2}/disconnect").json()["connected"] is None
    assert op.delete(f"/api/sound/bluetooth/devices/{PHONE2}").json() == {"ok": True, "removed": PHONE2}
    assert op.post("/api/sound/bluetooth/devices/zz/connect").status_code == 422
    r = op.post("/api/sound/bluetooth/confirm", json={"id": "abc123", "accept": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "stale"
    assert [c for c in bz.calls if c[0] in ("connect", "disconnect", "remove")] == [
        ("disconnect", PHONE), ("connect", PHONE2), ("disconnect", PHONE2), ("remove", PHONE2)]


# ---- deploy/bluetooth.sh ---------------------------------------------------------------------------------------------
def test_deploy_script_sets_main_conf_idempotently_and_never_touches_the_uart(tmp_path):
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    sh = root / "deploy" / "bluetooth.sh"
    text = sh.read_text()
    assert "disable-bt" not in text.replace("(no disable-bt)", "") and "miniuart-bt" not in text and "config.txt" not in \
        text.replace("/boot/firmware/config.txt: Bluetooth stays", "")
    conf = tmp_path / "main.conf"
    conf.write_text("[General]\n# Name = BlueZ\n#Class = 0x000100\nDiscoverableTimeout = 0\n\n[Policy]\n#AutoEnable=true\n")
    for _ in range(2):
        p = subprocess.run(["bash", str(sh), "--edit-main-conf", str(conf)], capture_output=True, text=True, timeout=30)
        assert p.returncode == 0, p.stderr
    out = conf.read_text()
    assert out.count("Name = Stadion") == 1 and "Class = 0x240414" in out and "DiscoverableTimeout = 120" in out
    assert "DiscoverableTimeout = 0" not in out and "# Name = BlueZ" in out and out.count("AutoEnable = true") == 1
    assert out.index("AutoEnable = true") > out.index("[Policy]") > out.index("PairableTimeout = 120")
    p = subprocess.run(["bash", str(sh), "--print-config"], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0 and '"[ a2dp_sink ]"' in p.stdout and '"bluez5.media-source-role"] = "playback"' in p.stdout


def test_a_restarted_bluez_gets_the_agent_and_settings_again_and_pairing_mode_ends(rig):
    bt, bz, pa, clock, *_ = rig
    bt.start_pairing()
    fut = bt.agent_request("confirm", PHONE, "Phone", 1)
    assert bz.opened == 1
    bz.props.update(alias="raspberrypi", discoverable=False, pairable=True)     # bluetoothd's defaults after a restart
    bt.backend_restarted()
    bt.tick()
    assert bz.opened == 2 and fut.result() is False and bt.status()["request"] is None
    assert bz.props["alias"] == "Stadion" and bz.props["pairable"] is False and bt.public()["pairing"] is False


# ---- MUSIK STOPP: every layer of the mute on its own (each one alone would hide a broken other) ---------------------------
def test_the_level_reads_the_lock_right_before_pactl_so_an_old_target_never_raises_the_stream():
    from stadionuhr.sound.bluetooth import StreamLevel
    pa, clock, locked = FakePactl(), FakeClock(), {"on": False}
    pa.add_stream(5)
    lv = StreamLevel(pa, clock, lambda: locked["on"])
    lv.apply(0.8, immediate=True)
    assert pa.audible(5) == 80
    locked["on"] = True                       # MUSIK STOPP after the worker computed 0.8
    clock.t += 0.2
    lv.apply(0.8)
    assert pa.audible(5) == 0 and pa.inputs[5]["mute"] is True


def test_the_worker_target_is_zero_under_musik_stopp(tmp_path):
    svc, bt, bz, pa = bt_service(tmp_path)
    assert svc._bt_target() == pytest.approx(0.8)
    svc.locked = True
    assert svc._bt_target() == 0.0


def test_musik_stopp_mutes_the_phone_even_while_the_sound_worker_is_stuck(tmp_path):
    """The worker hangs (a voice's IPC): MUSIK STOPP still silences the phone, on the level thread, within 0.5 s."""
    from sound_fakes import FakePlayer, StrictRunner

    from stadionuhr.config import Config
    from stadionuhr.sound.service import SoundService

    bz, pa = FakeBlueZ(), FakePactl()
    bz.add_paired(PHONE, "DJ", connected=True, player=dict(PLAYING))
    pa.add_stream(41)
    bt = Bluetooth(tmp_path, bz, run=pa)
    svc = SoundService(tmp_path, Config(tmp_path), player=FakePlayer(time.monotonic), run=StrictRunner(), bluetooth=bt)
    try:
        svc.startup()
        deadline = time.monotonic() + 3
        while pa.audible(41) != 80 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pa.audible(41) == 80
        with svc._work:                        # the worker cannot take a step now
            t0 = time.monotonic()
            svc.lock_music()
            while pa.audible(41) != 0 and time.monotonic() - t0 < 0.5:
                time.sleep(0.01)
            assert pa.audible(41) == 0, "the phone was not muted without the worker"
    finally:
        svc.close()


def test_without_bluetooth_or_a_phone_musik_stopp_and_volume_cost_no_pactl_and_no_thread(tmp_path):
    from stadionuhr.config import Config
    from stadionuhr.sound.service import SoundService
    from sound_fakes import FakePlayer, StrictRunner
    runner = StrictRunner()                                   # any pactl call would fail the test
    svc = SoundService(tmp_path, Config(tmp_path), player=FakePlayer(time.monotonic), run=runner)
    bz, pa = FakeBlueZ(), FakePactl()
    bt = Bluetooth(tmp_path / "b", bz, run=pa, clock=FakeClock(), start_thread=False)
    try:
        svc.lock_music()
        svc.set_volume(master=0.3)
        svc.unlock_music()
        bt.start()
        bt.set_target(0.3)
        bt.lock()
        assert runner.calls == [] and pa.calls == []
        assert not any(t.name == "sound-bt-level" for t in threading.enumerate())
    finally:
        svc.close()


# ---- review finding -----------------------------------------------------------------------------------
def connected_rig(tmp_path, target):
    clock, bz, pa = FakeClock(), FakeBlueZ(), FakePactl()
    bt = Bluetooth(tmp_path, bz, run=pa, clock=clock, start_thread=False)
    bt.start()
    bz.add_paired(PHONE, "DJ", connected=True)
    pa.add_stream(41)
    bt.set_target(target)
    bt.tick()
    for _ in range(20):
        clock.t += 0.2
        bt.level_tick()
    return bt, bz, pa, clock


def test_a_new_stream_is_set_at_once_to_the_current_target_not_faded_from_a_stale_level(tmp_path):
    clock, bz, pa = FakeClock(), FakeBlueZ(), FakePactl()
    bt = Bluetooth(tmp_path, bz, run=pa, clock=clock, start_thread=False)
    bt.start()
    bt.set_target(0.0)                                         # the clock runs when the phone connects
    bz.add_paired(PHONE, "DJ", connected=True)
    pa.add_stream(41)
    bt.tick()
    first = [c for c in pa.calls if c[1] != "--format=json"][:2]
    assert pa.audible(41) == 0 and first[0][3] == "0%" and first[1][3] == "1"     # the very first set is already silent
    # a stale level never survives a disconnect: ramped up to 80 %, phone gone, back with a target of 30 %
    bt.set_target(0.8)
    for _ in range(20):
        clock.t += 0.2
        bt.level_tick()
    assert pa.audible(41) == 80
    bz.devs[PHONE]["connected"] = False
    bt.changed()
    bt.tick()
    del pa.inputs[41]
    bt.set_target(0.3)
    bz.devs[PHONE]["connected"] = True
    pa.add_stream(42)
    bt.changed()
    bt.tick()
    assert pa.audible(42) == 30 and bt.level.level == pytest.approx(0.3)


def test_an_outside_volume_change_is_corrected_within_recheck(tmp_path):
    bt, bz, pa, clock = connected_rig(tmp_path, 0.4)
    assert pa.audible(41) == 40
    pa.inputs[41]["pct"] = 100                                 # the phone's volume buttons (AVRCP absolute volume)
    pa.inputs[41]["mute"] = False
    for _ in range(15):                                        # 3 s of level ticks: RECHECK_S is 2 s
        clock.t += 0.2
        bt.level_tick()
    assert pa.audible(41) == 40


def test_the_lock_is_read_again_after_the_list_before_every_set_call():
    clock, pa, locked, n = FakeClock(), FakePactl(), {"on": False}, {"list": 0}
    pa.add_stream(5)

    def run(args, t):
        r = pa(args, t)
        if args[1] == "--format=json":
            n["list"] += 1
            if n["list"] == 2:
                locked["on"] = True                            # MUSIK STOPP while the second pactl list runs
        return r
    lv = StreamLevel(run, clock, lambda: locked["on"])
    lv.apply(0.0, immediate=True)
    assert pa.audible(5) == 0
    clock.t += 5
    lv.apply(0.8, immediate=True)
    assert pa.audible(5) == 0 and pa.inputs[5]["mute"] is True
    assert all(c[3] in ("0%", "1") for c in pa.sets()[-2:]), pa.sets()


def test_the_lock_flipping_between_the_volume_and_the_mute_call_leaves_the_stream_silent():
    clock, pa, locked = FakeClock(), FakePactl(), {"on": False}
    pa.add_stream(5)

    def run(args, t):
        r = pa(args, t)
        if args[1] == "set-sink-input-volume":
            locked["on"] = True                                # MUSIK STOPP right after the volume call
        return r
    lv = StreamLevel(run, clock, lambda: locked["on"])
    lv.apply(0.8, immediate=True)
    assert pa.audible(5) == 0


def test_a_fade_ramps_even_when_the_level_thread_slept_before_the_first_step(tmp_path):
    bt, bz, pa, clock = connected_rig(tmp_path, 0.0)
    assert pa.audible(41) == 0
    clock.t += 1.9                                             # the level thread slept RECHECK_S since its last step
    bt.set_target(0.8)                                         # the clock stops: kick, one step at once
    assert 0 < pa.audible(41) <= 20, "the first step must be one step of the ramp, not a jump"
    for _ in range(3):
        clock.t += 0.2
        bt.level_tick()
    assert 20 < pa.audible(41) < 80


def _phone_playing_on_threads(tmp_path, locked):
    bz, pa = FakeBlueZ(), FakePactl()
    bz.add_paired(PHONE, "DJ", connected=True, player=dict(PLAYING))
    pa.add_stream(41)
    bt = Bluetooth(tmp_path, bz, run=pa, locked=lambda: locked["on"])
    bt.start()
    deadline = time.monotonic() + 3
    while not bt.public().get("playing") and time.monotonic() < deadline:
        time.sleep(0.01)
    assert bt.public()["playing"]
    return bt, bz


def test_musik_stopp_then_start_while_the_bluetooth_thread_is_busy_never_leaves_the_phone_paused(tmp_path):
    locked = {"on": False}
    bt, bz = _phone_playing_on_threads(tmp_path, locked)
    try:
        bz.slow = 0.5
        bt.changed()
        time.sleep(0.05)                                       # the Bluetooth thread is inside slow calls
        locked["on"] = True
        bt.lock()
        locked["on"] = False
        bt.unlock(True)                                        # MUSIK START before the queued pause ran
        time.sleep(2.5)
        assert bz.players[PHONE]["status"] == "playing"
        assert ("player_cmd", PHONE, "pause") not in bz.calls      # the queued pause was dropped, not sent and undone
        assert bt._resume is False
    finally:
        bz.slow = 0
        bt.close()


def test_musik_start_while_the_pause_call_is_in_flight_plays_again(tmp_path):
    locked = {"on": False}
    bt, bz = _phone_playing_on_threads(tmp_path, locked)
    try:
        bz.slow = 0.6
        locked["on"] = True
        bt.lock()
        deadline = time.monotonic() + 3
        while ("player_cmd", PHONE, "pause") not in bz.calls and time.monotonic() < deadline:
            time.sleep(0.005)
        assert ("player_cmd", PHONE, "pause") in bz.calls      # inside the slow pause now
        locked["on"] = False
        bt.unlock(True)
        deadline = time.monotonic() + 4
        while ("player_cmd", PHONE, "play") not in bz.calls and time.monotonic() < deadline:
            time.sleep(0.01)
        bz.slow = 0
        deadline = time.monotonic() + 3
        while bz.players[PHONE]["status"] != "playing" and time.monotonic() < deadline:
            time.sleep(0.01)
        assert bz.players[PHONE]["status"] == "playing" and bt._resume is False
    finally:
        bz.slow = 0
        bt.close()


def test_musik_stopp_then_start_without_resume_leaves_the_phone_paused_and_nothing_stale(tmp_path):
    locked = {"on": False}
    bt, bz = _phone_playing_on_threads(tmp_path, locked)
    try:
        locked["on"] = True
        bt.lock()
        deadline = time.monotonic() + 3
        while bz.players[PHONE]["status"] != "paused" and time.monotonic() < deadline:
            time.sleep(0.01)
        locked["on"] = False
        bt.unlock(False)
        time.sleep(0.2)
        assert ("player_cmd", PHONE, "play") not in bz.calls and bt._resume is False
    finally:
        bt.close()


def _failed_musik_stopp_client(tmp_path, silenced, name):
    from pathlib import Path

    from sound_fakes import wait_for

    from stadionuhr.sound.client import SoundClient
    tests = str(Path(__file__).resolve().parent)
    (tmp_path / "fake-setup.json").write_text("{}")
    c = SoundClient(tmp_path, factory="sound_fakes:build_proc", env={"PYTHONPATH": tests}, ping_every=0.2, ping_timeout=1.0,
                    bt_silence=lambda: silenced.append(name))
    return c, wait_for


def test_a_failed_musik_stopp_mutes_the_bluetooth_stream_with_the_fallback(tmp_path):
    silenced: list = []
    c, wait_for = _failed_musik_stopp_client(tmp_path, silenced, "silenced")
    try:
        c.start()
        assert wait_for(lambda: c.up, 20)
        (tmp_path / "t-lock-error").write_text("")             # the sound process answers MUSIK STOPP with an error
        assert c.request("lock").json()["locked"] is True
        assert wait_for(lambda: silenced == ["silenced"], 3)
    finally:
        c.close()


def test_musik_stopp_without_a_ready_sound_process_mutes_the_bluetooth_stream_with_the_fallback(tmp_path):
    silenced: list = []
    c, wait_for = _failed_musik_stopp_client(tmp_path, silenced, "silenced")
    try:
        assert c.request("lock").json()["locked"] is True      # never started: nobody can mute the phone's stream
        assert wait_for(lambda: silenced == ["silenced"], 3)
    finally:
        c.close()


def test_a_pairing_request_after_the_window_ran_out_is_rejected_even_before_the_next_tick(rig):
    bt, bz, pa, clock, *_ = rig
    bt.start_pairing()
    clock.t += PAIR_WINDOW_S + 15                              # the Bluetooth thread sits in a 20 s Connect: no tick ran
    fut = bt.agent_request("confirm", PHONE, "Late", 1)
    assert fut.done() and fut.result() is False and bt.status()["request"] is None


def test_confirm_after_the_window_ran_out_is_refused_and_authorizes_nothing(rig):
    bt, bz, pa, clock, *_ = rig
    bt.start_pairing()
    fut = bt.agent_request("confirm", PHONE, "Phone", 1)
    rid = bt.status()["request"]["id"]
    clock.t += PAIR_WINDOW_S + 1
    with pytest.raises(SoundError) as e:
        bt.confirm(rid, True)
    assert e.value.status == 409 and fut.result() is False
    assert bt.authorize_service(PHONE) is False and bt._accepted == set()


def test_ending_pairing_mode_forgets_what_was_accepted_in_it(rig):
    bt, bz, pa, clock, *_ = rig
    bt.start_pairing()
    bt.agent_request("confirm", PHONE, "Phone", 1)
    bt.confirm(bt.status()["request"]["id"], True)
    assert bt.authorize_service(PHONE) is True
    bt.stop_pairing()                                          # the phone never paired on its side
    clock.t += 3600
    bt.tick()
    assert bt.authorize_service(PHONE) is False


def test_confirm_does_not_accept_a_request_that_the_bluetooth_thread_just_timed_out(rig):
    bt, bz, pa, clock, *_ = rig
    bt.start_pairing()
    fut = bt.agent_request("confirm", PHONE, "Phone", 1)
    rid = bt.status()["request"]["id"]
    clock.t += CONFIRM_TIMEOUT_S + 1
    bt.tick()                                                  # timed out: the request is gone
    with pytest.raises(SoundError):
        bt.confirm(rid, True)
    assert fut.result() is False and bt._accepted == set()


def test_more_than_max_known_paired_devices_are_all_listed_and_the_store_is_not_rewritten_on_every_poll(tmp_path, monkeypatch):
    import stadionuhr.sound.bluetooth as m
    writes: list = []
    real = m.atomic_write_json
    monkeypatch.setattr(m, "atomic_write_json", lambda p, d: (writes.append(d), real(p, d)))
    clock, bz, pa = FakeClock(), FakeBlueZ(), FakePactl()
    n = m.MAX_KNOWN + 1
    for i in range(n):
        bz.add_paired(f"AA:BB:CC:DD:{i // 256:02X}:{i % 256:02X}", f"P{i}")
    bt = Bluetooth(tmp_path, bz, run=pa, clock=clock, start_thread=False)
    bt.start()
    assert len(bt.status()["devices"]) == n                    # a paired phone is never hidden by the history limit
    after_start = len(writes)
    for _ in range(10):
        clock.t += 10.0
        bt.tick()
    assert len(writes) == after_start and len(bt.status()["devices"]) == n


def test_unpaired_history_is_trimmed_but_never_a_paired_device(tmp_path):
    import stadionuhr.sound.bluetooth as m
    clock, bz = FakeClock(), FakeBlueZ()
    bz.has_adapter = False                                     # BlueZ unreachable: the list is only history
    bt = Bluetooth(tmp_path, bz, run=FakePactl(), clock=clock, start_thread=False)
    bt._known = {f"AA:BB:CC:DD:00:{i:02X}": {"name": f"H{i}", "last_connected": i} for i in range(m.MAX_KNOWN + 10)}
    bt._devices = [{"address": "AA:BB:CC:DD:00:00", "name": "Old", "paired": True, "connected": False}]
    bt._save()
    saved = json.loads((tmp_path / "bluetooth.json").read_text())["devices"]
    assert len(saved) == m.MAX_KNOWN and "AA:BB:CC:DD:00:00" in saved    # the paired one has the oldest timestamp


def test_the_known_list_is_saved_only_when_it_changed(tmp_path, monkeypatch):
    import stadionuhr.sound.bluetooth as m
    writes: list = []
    real = m.atomic_write_json
    monkeypatch.setattr(m, "atomic_write_json", lambda p, d: (writes.append(1), real(p, d)))
    bt = Bluetooth(tmp_path, FakeBlueZ(), run=FakePactl(), clock=FakeClock(), start_thread=False)
    bt._save()
    bt._save()
    assert writes == []                                        # empty and unchanged: no file
    bt._known["AA:BB:CC:DD:EE:01"] = {"name": "X", "last_connected": 5}
    bt._save()
    bt._save()
    assert writes == [1]


def test_status_reads_a_consistent_snapshot_while_the_bluetooth_thread_changes_the_list(tmp_path):
    import sys
    clock, bz, pa = FakeClock(), FakeBlueZ(), FakePactl()
    for i in range(30):
        bz.add_paired(f"AA:BB:CC:DD:00:{i:02X}", f"P{i}")
    bt = Bluetooth(tmp_path, bz, run=pa, clock=clock, start_thread=False)
    bt.start()
    errors, stop = [], threading.Event()

    def poller():
        i = 0
        while not stop.is_set():
            addr = f"AA:BB:CC:EE:00:{i % 40:02X}"
            if addr in bz.devs:
                del bz.devs[addr]
            else:
                bz.add_paired(addr, "Tmp")
            clock.t += 10
            bt.tick()
            i += 1
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    t = threading.Thread(target=poller, daemon=True)
    try:
        t.start()
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            try:
                bt.status()
            except Exception as e:                             # "dictionary changed size during iteration"
                errors.append(e)
                break
    finally:
        stop.set()
        t.join(5)
        sys.setswitchinterval(old)
    assert errors == []


@pytest.mark.parametrize("raw", ["[" * 100000 + "]" * 100000, '{"devices": null}', "nul", '{"devices": [1, 2]}'])
def test_a_broken_store_never_stops_the_start(tmp_path, raw):
    (tmp_path / "bluetooth.json").write_text(raw)
    bt = Bluetooth(tmp_path, FakeBlueZ(), run=FakePactl(), clock=FakeClock(), start_thread=False)
    assert bt._known == {}


def test_the_panel_watches_for_pairing_requests_on_every_page():
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "stadionuhr" / "web" / "panel"
    app = (web / "app.js").read_text("utf-8")
    assert "watchPairing" in app and "from './bluetooth.js'" in app
    assert "watchPairing();" not in (web / "bluetooth.js").read_text("utf-8").split("export function bluetoothBox")[1]
