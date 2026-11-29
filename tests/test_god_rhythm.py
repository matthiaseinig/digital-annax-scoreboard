"""Gott-Modus horn rhythms (docs/SPEC.md 4.10): model and bounds, samples, exact on/off timeline on the XP line,
stop, god-mode-only guard, TX gate, per-play limits and the pause between two plays, admin-only API.

The horn is the manual "f" stream (docs/PROTOCOL.md): sound while "f" telegrams arrive, silence when none do.
"""
import json
import threading
import time

import pytest
from test_godmode import make_client, make_engine, unlock

from stadionuhr import godmode, protocol

F = b"f\x03"
EPS = 1e-6


def rhythm_obj(steps=((200, 100),), repeat=1, name="Test"):
    return {"name": name, "steps": [list(s) for s in steps], "repeat": repeat}


def rhythm(steps=((200, 100),), repeat=1, name="Test"):
    return godmode.parse_rhythm(rhythm_obj(steps, repeat, name))


# ---- model and bounds ----------------------------------------------------------------------------------------
def test_limits_are_the_agreed_ones():
    assert (godmode.ON_MIN_MS, godmode.ON_MAX_MS, godmode.OFF_MIN_MS, godmode.OFF_MAX_MS) == (80, 1500, 60, 2000)
    assert (godmode.MAX_STEPS, godmode.MAX_TOTAL_S, godmode.REPEAT_MAX) == (64, 20.0, 4)
    assert (godmode.BPM_MIN, godmode.BPM_MAX, godmode.RHYTHM_COOLDOWN_S) == (60, 180, 3.0)


def test_boundary_values_are_accepted():
    r = rhythm([(80, 60), (1500, 2000)], repeat=4)
    assert r.repeat == 4 and r.steps == ((80, 60), (1500, 2000))
    assert len(rhythm([(80, 60)] * 64).steps) == 64
    assert godmode.parse_rhythm(rhythm_obj([(200, 100)]) | {"repeat": 1}).repeat == 1
    assert godmode.parse_rhythm({"name": "x", "steps": [[200, 100]]}).repeat == 1   # repeat is optional


@pytest.mark.parametrize("step", [(79, 100), (1501, 100), (200, 59), (200, 2001), (0, 100), (-80, 100),
                                  (200.5, 100), (200, 100.0), ("200", 100), (True, 100), (200, None), (200,),
                                  (200, 100, 5)])
def test_a_step_outside_the_bounds_or_of_the_wrong_type_is_refused(step):
    with pytest.raises(godmode.GodError):
        godmode.parse_rhythm({"name": "x", "steps": [list(step)]})


def test_step_count_total_length_repeat_and_shape_are_bounded():
    with pytest.raises(godmode.GodError):
        rhythm([(80, 60)] * 65)
    with pytest.raises(godmode.GodError):
        rhythm([])
    with pytest.raises(godmode.GodError):
        rhythm([(1500, 2000)] * 6)                      # 21 s
    rhythm([(1500, 2000)] * 5, repeat=1)               # 17.5 s: fine
    with pytest.raises(godmode.GodError):
        rhythm([(1500, 2000)] * 2, repeat=4)            # 14 s once, 28 s played
    for repeat in (0, 5, -1, 1.5, "2", True):
        with pytest.raises(godmode.GodError):
            godmode.parse_rhythm({"name": "x", "steps": [[200, 100]], "repeat": repeat})
    for bad in ({"steps": [[200, 100]]}, {"name": "x"}, {"name": "x", "steps": [[200, 100]], "bpm": 100},
                {"name": "", "steps": [[200, 100]]}, {"name": "x" * 41, "steps": [[200, 100]]},
                {"name": "a\nb", "steps": [[200, 100]]}, {"name": "x", "steps": {"a": 1}}, [1], "x"):
        with pytest.raises(godmode.GodError):
            godmode.parse_rhythm(bad)


def flat(tl):
    return [x for pair in tl for x in pair]


def test_tempo_scales_the_timeline_at_play_time():
    r = rhythm([(200, 100), (400, 300)])
    assert r.timeline(120) == [(0.2, 0.1), (0.4, 0.3)]
    assert flat(r.timeline(60)) == pytest.approx([0.4, 0.2, 0.8, 0.6])      # half speed
    assert flat(r.timeline(180)) == pytest.approx([x * 2 / 3 for x in (0.2, 0.1, 0.4, 0.3)])
    for bad in (59, 181, 0, -5, "120", None, True, float("nan")):
        with pytest.raises(godmode.GodError):
            r.timeline(bad)


def test_tempo_never_pushes_a_step_past_the_safety_limits():
    r = rhythm([(1000, 100), (80, 60)])
    t60 = r.timeline(60)
    assert t60[0][0] == 1.5                       # 2.0 s clamped to the 1.5 s cap
    t180 = rhythm([(80, 60), (100, 70)]).timeline(180)
    assert all(on >= 0.08 - EPS and off >= 0.06 - EPS for on, off in t180)
    with pytest.raises(godmode.GodError):         # 12 s at 120 BPM, 24 s at 60 BPM: refused, not played short
        rhythm([(1000, 1000)] * 6).timeline(60)
    rhythm([(1000, 1000)] * 6).timeline(120)


# ---- samples ---------------------------------------------------------------------------------------------------
SAMPLE_IDS = ["letsgo", "stomp", "riff7", "hey", "ole", "charge", "drumroll", "countdown", "sos", "heartbeat"]
SAMPLE_NAMES = ["Let's go", "Stampf-Stampf-Klatsch", "Riff 7", "Hey-Ruf", "Olé", "Angriff", "Trommelwirbel",
                "Countdown", "SOS", "Herzschlag"]


def test_ten_samples_with_neutral_german_names():
    assert list(godmode.SAMPLES) == SAMPLE_IDS
    assert [godmode.sample(k).name for k in SAMPLE_IDS] == SAMPLE_NAMES


@pytest.mark.parametrize("key", SAMPLE_IDS)
def test_every_sample_is_valid_and_fits_every_limit_at_base_tempo(key):
    r = godmode.sample(key)
    assert godmode.parse_rhythm(r.to_dict()) == r                       # round trip through the validator
    tl = r.timeline(120)
    assert tl and sum(on + off for on, off in tl) <= 20.0
    assert all(0.08 <= on <= 1.5 and 0.06 <= off <= 2.0 for on, off in tl)
    assert r.name not in {"", None} and "\n" not in r.name


def test_sample_shapes_match_their_descriptions():
    def one(key):                               # the first pass, as ms
        r = godmode.sample(key)
        return [(on, off) for on, off in r.steps]

    lets = one("letsgo")
    assert [on for on, _ in lets[:2]] == [lets[0][0]] * 2 and len(lets) == 5      # 2 short, then 3 fast
    assert all(lets[i][0] < lets[0][0] for i in (2, 3, 4))
    stomp = one("stomp")
    assert len(stomp) == 3 and stomp[0][0] == stomp[1][0] and stomp[2][0] > stomp[0][0]
    assert [on for on, _ in one("riff7")].__len__() == 7
    hey = one("hey")
    assert len(hey) == 4 and hey[0][0] >= 3 * hey[1][0] and len({on for on, _ in hey[1:]}) == 1
    charge = one("charge")
    offs = [off for _, off in charge[:-1]]
    assert offs == sorted(offs, reverse=True) and offs[0] > 2 * offs[-1]            # accelerating
    assert charge[-1][0] >= 5 * charge[0][0]                                        # ends in a blast
    drum = one("drumroll")
    assert drum[-1][0] >= 1000 and all(on <= 100 for on, _ in drum[:-1]) and len(drum) >= 15
    cd = one("countdown")
    assert len(cd) == 7 and cd[-1][0] >= 1000
    sos = one("sos")
    assert [on > 300 for on, _ in sos] == [False] * 3 + [True] * 3 + [False] * 3   # ... --- ...
    assert len(one("heartbeat")) >= 2


# ---- engine playback on a strict fake transport with a fake clock -----------------------------------------------
def god_engine(monkeypatch, **kw):
    e, xp, xd, mono = make_engine(monkeypatch, **kw)
    e.god_play_template(godmode.builtin_template("dark"), {"kind": "template", "id": "dark"})
    return e, xp, xd, mono


def settle(e):
    job = getattr(e, "_rhythm_job", None)
    if job is not None:
        assert job["done"].wait(2.0), "rhythm job stuck"


def run(e, mono, seconds, tick=0.01):
    """Advance the fake clock in whole ticks, stepping the engine each tick."""
    for _ in range(round(seconds / tick)):
        e.step()                      # a step at the current instant, then time moves on
        settle(e)
        mono.t += tick


def horn_sends(xp):
    return [(t, d) for t, d in xp.sent if d[:1] == b"f"]


def windows(timeline, t0):
    """On windows (start, end) in absolute fake time for a (on_s, off_s) timeline played from t0."""
    out, t = [], t0
    for on, off in timeline:
        out.append((t, t + on))
        t += on + off
    return out, t


@pytest.mark.parametrize("key", SAMPLE_IDS)
def test_sample_sends_f_only_during_on_steps_and_nothing_between(monkeypatch, key):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        r = godmode.sample(key)
        tl = r.timeline(120)
        t0 = mono.t
        e.god_rhythm_play(r, 120)
        wins, end = windows(tl, t0)
        run(e, mono, end - t0 + 0.05)
        sends = horn_sends(xp)
        assert len(sends) == len(wins)
        for (t, data), (start, stop) in zip(sends, wins):
            assert abs(t - start) < 0.0051                       # sent at the step's start (own tick), never earlier
            assert data == protocol.encode_horn(stop - start)    # exactly the on length of "f" telegrams
            assert set(data) == {0x66, 0x03}
        assert not [d for _, d in xp.sent if d[:1] == b"e"]      # never the automatic horn
        assert e.rhythm.active is False
    finally:
        e.close()


def test_off_steps_carry_no_horn_telegram(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        e.god_rhythm_play(rhythm([(200, 500), (200, 500)]), 120)
        t0 = mono.t
        run(e, mono, 1.5)
        gaps = [t for t, _ in horn_sends(xp)]
        assert gaps == pytest.approx([t0 + 0.0, t0 + 0.7], abs=0.0051)
        assert [d for _, d in xp.sent if d[:1] == b"f"] == [protocol.encode_horn(0.2)] * 2
    finally:
        e.close()


def test_repeat_plays_the_steps_again_and_tempo_is_applied(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        t0 = mono.t
        e.god_rhythm_play(rhythm([(200, 100), (300, 400)], repeat=2), 60)
        run(e, mono, 4.0)
        starts = [t - t0 for t, _ in horn_sends(xp)]
        assert starts == pytest.approx([0.0, 0.6, 2.0, 2.6], abs=0.0051)   # half speed, two passes
        assert [d for _, d in horn_sends(xp)] == [protocol.encode_horn(x) for x in (0.4, 0.6, 0.4, 0.6)]
    finally:
        e.close()


def test_a_late_step_is_shortened_not_stretched_and_a_missed_one_is_skipped(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        t0 = mono.t
        e.god_rhythm_play(rhythm([(200, 100), (200, 100), (200, 100)]), 120)
        mono.t = t0 + 0.05
        e.step()
        settle(e)
        mono.t = t0 + 0.65            # the engine stalled: the second step (0.3..0.5) is over, the third is 50 ms in
        e.step()
        settle(e)
        sends = horn_sends(xp)
        assert [d for _, d in sends] == [protocol.encode_horn(0.15), protocol.encode_horn(0.15)]   # ends stay on grid
        mono.t = t0 + 2.0
        e.step()
        assert e.rhythm.active is False
    finally:
        e.close()


def test_stop_ends_the_sound_within_one_step(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        e.god_rhythm_play(rhythm([(300, 100)] * 6), 120)
        run(e, mono, 0.45)                      # inside the second on-step (0.4..0.7)
        before = len(horn_sends(xp))
        assert before == 2 and e.god_rhythm_stop() is True
        run(e, mono, 3.0)
        assert len(horn_sends(xp)) == before     # no later step is ever submitted
        assert e.rhythm.active is False and e.god_rhythm_stop() is False
        assert e.state()["god"]["rhythm"]["active"] is False
    finally:
        e.close()


def test_stop_before_a_due_step_is_stepped_sends_nothing_more(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        e.god_rhythm_play(rhythm([(200, 100)] * 3), 120)
        run(e, mono, 0.05)
        assert len(horn_sends(xp)) == 1
        mono.t += 0.3                              # the second step is due but the engine did not run yet
        e.god_rhythm_stop()
        e.step()
        settle(e)
        assert len(horn_sends(xp)) == 1
    finally:
        e.close()


def test_stop_cancels_a_blast_still_waiting_in_the_queue(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    release = threading.Event()
    real_send = xp.send

    def held(data):
        if data[:1] == b"b" and not release.is_set():
            release.wait(3.0)
        return real_send(data)

    try:
        e.god_rhythm_play(rhythm([(200, 100)]), 120)
        xp.send = held
        e._tx["xp"].submit([protocol.encode_score_digits(1, 1, 1, 1, 1)])   # occupies the line
        time.sleep(0.05)
        mono.t += 0.01
        e.step()                                       # the blast is submitted behind the held frame
        job = e._rhythm_job
        assert job is not None and not job["done"].is_set()
        e.god_rhythm_stop()
        assert job["cancelled"] is True               # taken out of the queue: it never reaches the line
        release.set()
        time.sleep(0.1)
        assert not horn_sends(xp)
    finally:
        release.set()
        xp.send = real_send
        e.close()


# ---- god mode only, game clock, TX gate -------------------------------------------------------------------------
def test_refused_outside_god_mode(monkeypatch):
    e, xp, _, mono = make_engine(monkeypatch)
    try:
        with pytest.raises(godmode.GodRefused) as err:
            e.god_rhythm_play(godmode.sample("hey"), 120)
        assert err.value.code == "not_god"
        run(e, mono, 0.5)
        assert not horn_sends(xp) and e.rhythm.active is False
    finally:
        e.close()


def test_refused_with_the_game_clock_running(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        with e.board.lock:
            e.board.start_clock()
        with pytest.raises(godmode.GodRefused) as err:
            e.god_rhythm_play(godmode.sample("hey"), 120)
        assert err.value.code == "clock"
        run(e, mono, 0.5)
        assert not horn_sends(xp)
    finally:
        e.close()


def test_leaving_god_mode_stops_the_rhythm_at_once(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        e.god_rhythm_play(rhythm([(200, 100)] * 6), 120)
        run(e, mono, 0.05)
        n = len(horn_sends(xp))
        e.god_stop()
        assert e.rhythm.active is False
        run(e, mono, 2.0)
        assert len(horn_sends(xp)) == n
    finally:
        e.close()


def test_god_mode_ended_behind_the_engines_back_still_stops_the_rhythm(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        e.god_rhythm_play(rhythm([(200, 100)] * 6), 120)
        run(e, mono, 0.05)
        n = len(horn_sends(xp))
        e.god.stop()                               # as a new game or a preset does
        run(e, mono, 2.0)
        assert len(horn_sends(xp)) == n and e.rhythm.active is False
    finally:
        e.close()


def test_the_game_clock_starting_in_god_mode_stops_the_rhythm(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        e.god_rhythm_play(rhythm([(200, 100)] * 6), 120)
        run(e, mono, 0.05)
        n = len(horn_sends(xp))
        with e.board.lock:
            e.board.start_clock()
        run(e, mono, 2.0)
        assert len(horn_sends(xp)) == n and e.rhythm.active is False
    finally:
        e.close()


def test_tx_off_sends_nothing_but_the_preview_moves(monkeypatch):
    e, xp, xd, mono = god_engine(monkeypatch, tx=False)
    try:
        e.god_rhythm_play(rhythm([(200, 100)] * 4), 120)
        run(e, mono, 0.35)
        st = e.state()["god"]["rhythm"]
        assert st["active"] is True and st["step"] >= 1          # the timeline advances for the panel
        run(e, mono, 2.0)
        assert e.state()["god"]["rhythm"]["active"] is False
        assert xp.sent == [] and xp.violations == [] and xd.sent == [] and xd.violations == []
    finally:
        e.close()


def test_switching_tx_off_in_the_middle_stops_the_sound_for_the_rest(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        e.god_rhythm_play(rhythm([(200, 100)] * 6), 120)
        run(e, mono, 0.35)
        n = len(horn_sends(xp))
        xp.tx_enabled = False
        run(e, mono, 3.0)
        assert len(horn_sends(xp)) == n and xp.violations == []
    finally:
        e.close()


def test_engine_without_auto_send_sends_nothing(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        e.auto_send = False
        e.god_rhythm_play(rhythm([(200, 100)] * 3), 120)
        run(e, mono, 1.5)
        assert not horn_sends(xp)
    finally:
        e.close()


def test_the_manual_horn_key_is_ignored_while_a_rhythm_sounds(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        e.god_rhythm_play(rhythm([(200, 600)]), 120)
        run(e, mono, 0.05)
        with e.board.lock:
            e.board.horn("short", "manual")
        run(e, mono, 1.5)
        assert [d for _, d in horn_sends(xp)] == [protocol.encode_horn(0.2)]
    finally:
        e.close()


# ---- per-play limits and the pause between plays ----------------------------------------------------------------
def test_the_player_checks_the_limits_again_whatever_the_caller_built(monkeypatch):
    e, _xp, _, _mono = god_engine(monkeypatch)
    try:
        for steps, repeat in ((((2000, 100),), 1), (((1500, 2000),) * 6, 1), (((1500, 100),) * 20, 1), (((200, 100),), 9)):
            raw = godmode.Rhythm("raw", steps, repeat)             # built without parse_rhythm
            with pytest.raises(godmode.GodError):
                e.god_rhythm_play(raw, 120)
        assert e.rhythm.active is False
    finally:
        e.close()


@pytest.mark.parametrize("bpm", [60, 90, 120, 150, 180])
def test_no_on_step_exceeds_1_5_s_and_no_play_exceeds_20_s_at_any_tempo(monkeypatch, bpm):
    for key in SAMPLE_IDS:
        r = godmode.sample(key)
        try:
            tl = r.timeline(bpm)
        except godmode.GodError:
            continue
        assert max(on for on, _ in tl) <= 1.5 + EPS
        assert sum(on + off for on, off in tl) <= 20.0 + EPS
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        e.god_rhythm_play(rhythm([(1500, 100)] * 4), bpm)
        run(e, mono, 20.0, tick=0.05)
        assert all(len(d) <= len(protocol.encode_horn(1.5)) for _, d in horn_sends(xp))
    finally:
        e.close()


def test_three_second_pause_before_another_rhythm_can_start(monkeypatch):
    e, _xp, _, mono = god_engine(monkeypatch)
    try:
        r = rhythm([(200, 100)])
        e.god_rhythm_play(r, 120)
        with pytest.raises(godmode.GodRefused) as busy:
            e.god_rhythm_play(r, 120)
        assert busy.value.code == "busy"
        run(e, mono, 0.35)                               # play ended at 0.3 s
        assert e.rhythm.active is False
        with pytest.raises(godmode.GodRefused) as cool:
            e.god_rhythm_play(r, 120)
        assert cool.value.code == "cooldown" and "3" in str(cool.value)
        mono.t += 2.6                                    # 2.65 s after the end: still refused
        with pytest.raises(godmode.GodRefused):
            e.god_rhythm_play(r, 120)
        mono.t += 0.4                                    # 3.05 s after the end
        e.god_rhythm_play(r, 120)                        # more than 3 s after the end
        assert e.rhythm.active is True
    finally:
        e.close()


def test_the_pause_also_follows_a_stop(monkeypatch):
    e, _xp, _, mono = god_engine(monkeypatch)
    try:
        r = rhythm([(300, 100)] * 4)
        e.god_rhythm_play(r, 120)
        run(e, mono, 0.1)
        e.god_rhythm_stop()
        with pytest.raises(godmode.GodRefused) as cool:
            e.god_rhythm_play(r, 120)
        assert cool.value.code == "cooldown"
        mono.t += 3.05
        e.god_rhythm_play(r, 120)
    finally:
        e.close()


def test_state_reports_progress_and_the_pause(monkeypatch):
    e, _xp, _, mono = god_engine(monkeypatch)
    try:
        e.god_rhythm_play(rhythm([(200, 100)] * 4, name="Vier"), 100, {"kind": "sample", "id": "x"})
        run(e, mono, 0.4)
        st = e.state()["god"]["rhythm"]
        assert st["active"] and st["name"] == "Vier" and st["bpm"] == 100 and st["step"] == 1
        assert st["total_s"] == pytest.approx(4 * 0.3 * 1.2) and 0 < st["elapsed_s"] < st["total_s"]
        run(e, mono, 2.0)
        st = e.state()["god"]["rhythm"]
        assert st["active"] is False and 0 < st["cooldown_s"] <= 3.0
    finally:
        e.close()


# ---- store ---------------------------------------------------------------------------------------------------
def test_store_saves_validates_and_survives_a_restart(tmp_path):
    store = godmode.RhythmStore(tmp_path)
    saved = store.save(rhythm([(200, 100), (400, 300)], repeat=2, name="Eigener"))
    assert saved["id"].startswith("r") and saved["name"] == "Eigener" and saved["repeat"] == 2
    again = godmode.RhythmStore(tmp_path)
    assert [x["name"] for x in again.list()] == ["Eigener"]
    assert godmode.parse_rhythm(again.get(saved["id"])) == rhythm([(200, 100), (400, 300)], repeat=2, name="Eigener")
    store.save(rhythm([(100, 100)], name="eigener"))                         # same name, any case: replaced
    assert len(store.list()) == 1
    assert store.delete(saved["id"]) is True and store.delete(saved["id"]) is False


def test_store_is_bounded_in_count_and_size_and_skips_bad_entries(tmp_path):
    store = godmode.RhythmStore(tmp_path)
    for i in range(godmode.MAX_RHYTHMS):
        store.save(rhythm([(100, 100)], name=f"R{i}"))
    with pytest.raises(godmode.GodError):
        store.save(rhythm([(100, 100)], name="one too many"))
    path = tmp_path / godmode.RHYTHM_STORE_FILE
    assert path.stat().st_size <= godmode.STORE_MAX_BYTES
    path.write_text(json.dumps({"version": 1, "rhythms": [
        {"id": "r1", "name": "ok", "steps": [[200, 100]], "repeat": 1},
        {"id": "r2", "name": "bad", "steps": [[5, 100]], "repeat": 1},
        {"id": "x3", "name": "badid", "steps": [[200, 100]], "repeat": 1}]}))
    assert [x["name"] for x in godmode.RhythmStore(tmp_path).list()] == ["ok"]
    path.write_text("{not json")
    assert godmode.RhythmStore(tmp_path).list() == []
    path.write_text(" " * (godmode.STORE_MAX_BYTES + 1))
    assert godmode.RhythmStore(tmp_path).list() == []


# ---- API ---------------------------------------------------------------------------------------------------
RHYTHM_ROUTES = [("post", "/api/god/rhythms", {"name": "x", "steps": [[200, 100]], "repeat": 1}),
                 ("delete", "/api/god/rhythms/r1", None),
                 ("post", "/api/god/rhythm/play", {"rhythm_id": "hey", "bpm": 120}),
                 ("post", "/api/god/rhythm/stop", {}), ("get", "/api/god", None)]


def test_rhythm_api_is_admin_only():
    e, xp, c = make_client()
    with c:
        for method, path, body in RHYTHM_ROUTES:
            r = c.request(method.upper(), path, json=body)
            assert r.status_code == 401, (path, r.status_code)
        assert not horn_sends(xp) and e.rhythm.active is False


def test_overview_lists_samples_user_rhythms_and_the_limits():
    _e, _, c = make_client()
    with c:
        unlock(c)
        info = c.get("/api/god").json()
        assert [r["id"] for r in info["rhythms"] if r["builtin"]] == SAMPLE_IDS
        assert info["rhythm_limits"] == {"on_ms": [80, 1500], "off_ms": [60, 2000], "max_steps": 64, "max_total_s": 20.0,
                                         "repeat": [1, 4], "bpm": [60, 180], "bpm_base": 120, "cooldown_s": 3.0,
                                         "max_rhythms": godmode.MAX_RHYTHMS}
        hey = next(r for r in info["rhythms"] if r["id"] == "hey")
        assert hey["name"] == "Hey-Ruf" and hey["steps"] and hey["repeat"] >= 1 and hey["builtin"] is True


def test_play_stop_and_refusals_over_the_api():
    _e, _xp, c = make_client()
    with c:
        unlock(c)
        r = c.post("/api/god/rhythm/play", json={"rhythm_id": "hey", "bpm": 120})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "not_god"      # god mode first
        c.post("/api/god/play", json={"template_id": "dark"}).raise_for_status()
        assert c.post("/api/god/rhythm/play", json={"rhythm_id": "nope", "bpm": 120}).status_code == 404
        for bpm in (59, 181):
            assert c.post("/api/god/rhythm/play", json={"rhythm_id": "hey", "bpm": bpm}).status_code == 422
        assert c.post("/api/god/rhythm/play", json={"rhythm_id": "hey", "rhythm": rhythm_obj()}).status_code == 422
        assert c.post("/api/god/rhythm/play", json={"bpm": 120}).status_code == 422
        s = c.post("/api/god/rhythm/play", json={"rhythm_id": "hey", "bpm": 150}).json()
        assert s["god"]["rhythm"]["active"] is True and s["god"]["rhythm"]["bpm"] == 150
        again = c.post("/api/god/rhythm/play", json={"rhythm_id": "hey", "bpm": 120})
        assert again.status_code == 409 and again.json()["detail"]["code"] == "busy"
        assert c.post("/api/god/rhythm/stop", json={}).json()["god"]["rhythm"]["active"] is False
        cool = c.post("/api/god/rhythm/play", json={"rhythm_id": "hey", "bpm": 120})
        assert cool.status_code == 409 and cool.json()["detail"]["code"] == "cooldown"
        c.post("/api/god/stop", json={}).raise_for_status()
        assert c.post("/api/god/rhythm/play", json={"rhythm_id": "hey", "bpm": 120}).status_code == 409


def test_inline_rhythm_play_validates_and_saved_rhythm_plays_by_id():
    e, _, c = make_client()
    with c:
        unlock(c)
        c.post("/api/god/play", json={"template_id": "dark"}).raise_for_status()
        bad = c.post("/api/god/rhythm/play", json={"rhythm": rhythm_obj([(79, 100)]), "bpm": 120})
        assert bad.status_code == 422 and e.rhythm.active is False
        saved = c.post("/api/god/rhythms", json=rhythm_obj([(200, 100), (300, 200)], 2, "Mein Takt"))
        assert saved.status_code == 200 and saved.json()["name"] == "Mein Takt"
        rid = saved.json()["id"]
        assert any(r["id"] == rid and not r["builtin"] for r in c.get("/api/god").json()["rhythms"])
        s = c.post("/api/god/rhythm/play", json={"rhythm_id": rid, "bpm": 120}).json()
        assert s["god"]["rhythm"]["active"] and s["god"]["rhythm"]["name"] == "Mein Takt"
        c.post("/api/god/rhythm/stop", json={})
        assert c.delete(f"/api/god/rhythms/{rid}").status_code == 200
        assert c.delete(f"/api/god/rhythms/{rid}").status_code == 404


@pytest.mark.parametrize("body", [{"name": "x", "steps": [[79, 100]], "repeat": 1},
                                  {"name": "x", "steps": [[200, 100]] * 65, "repeat": 1},
                                  {"name": "x", "steps": [[1500, 2000]] * 2, "repeat": 4},
                                  {"name": "x", "steps": [[200, 100]], "repeat": 5},
                                  {"name": "", "steps": [[200, 100]]}, {"name": "x", "steps": [[200, 100]], "x": 1}])
def test_saving_an_invalid_rhythm_is_refused(body):
    _e, _, c = make_client()
    with c:
        unlock(c)
        assert c.post("/api/god/rhythms", json=body).status_code == 422
        assert not [r for r in c.get("/api/god").json()["rhythms"] if not r["builtin"]]


def test_a_builtin_sample_cannot_be_deleted():
    _e, _, c = make_client()
    with c:
        unlock(c)
        r = c.delete("/api/god/rhythms/hey")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "builtin"


# ---- review fixes ----------------------------------------------------------
@pytest.mark.parametrize("content", [
    json.dumps({"rhythms": 5}), json.dumps({"rhythms": {"a": 1}}), "[" * 60000, '{"rhythms": ' + "[" * 60000,
    "null", json.dumps([1, 2]), json.dumps({"rhythms": None}), json.dumps({"rhythms": [5, None, "x", [1]]}),
], ids=["rhythms-int", "rhythms-dict", "deep-array", "deep-rhythms", "null", "list", "rhythms-null", "bad-entries"])
def test_malformed_rhythm_file_never_stops_the_server(tmp_path, caplog, content):
    from test_godmode import StrictBoard

    from stadionuhr.engine import Engine
    from stadionuhr.server import create_app
    from stadionuhr.state import Scoreboard

    (tmp_path / godmode.RHYTHM_STORE_FILE).write_text(content)
    e = Engine(StrictBoard(), Scoreboard(), auto_send=True)
    try:
        with caplog.at_level("WARNING", logger=godmode.log.name):
            create_app(e, "captures", data_dir=tmp_path, trusted_hosts={"testclient"})   # must not raise
        assert godmode.RhythmStore(tmp_path).list() == []
        assert [r for r in caplog.records if r.name == godmode.log.name]      # logged
    finally:
        e.close()


def test_a_rhythm_file_with_some_bad_entries_loads_the_good_ones(tmp_path):
    (tmp_path / godmode.RHYTHM_STORE_FILE).write_text(json.dumps({"rhythms": [
        5, None, [1], {"id": "r1", "name": "ok", "steps": [[200, 100]]}, {"id": "r2", "name": "x", "steps": 7}]}))
    assert [x["name"] for x in godmode.RhythmStore(tmp_path).list()] == ["ok"]


def hold_line_on_score(xp):
    """The XP line stays busy with one score frame until the returned event is set."""
    release = threading.Event()
    real_send = xp.send

    def held(data):
        if data[:1] == b"b" and not release.is_set():
            release.wait(5.0)
        return real_send(data)
    xp.send = held
    return release, real_send


@pytest.mark.parametrize("how", ["rhythm_stop", "god_stop"])
def test_a_busy_line_never_builds_a_backlog_of_on_steps_that_sound_after_the_stop(monkeypatch, how):
    e, xp, _, mono = god_engine(monkeypatch)
    release, real_send = hold_line_on_score(xp)
    try:
        e._tx["xp"].submit([protocol.encode_score_digits(1, 1, 1, 1, 1)])   # occupies the line
        time.sleep(0.05)
        e.god_rhythm_play(rhythm([(100, 60)] * 4), 120)                    # 0.64 s, a fast on-step every 160 ms
        for _ in range(60):                                                  # 0.6 s of steps, the line still busy
            e.step()
            mono.t += 0.01
        if how == "rhythm_stop":
            e.god_rhythm_stop()
        else:
            e.god_stop()
            with e.board.lock:
                e.board.start_clock()
        assert e.rhythm.active is False
        release.set()
        time.sleep(0.3)
        assert not horn_sends(xp)                    # nothing queued during the busy line sounds after the stop
    finally:
        release.set()
        xp.send = real_send
        e.close()


def test_stop_and_clock_start_between_due_and_submit_leave_no_horn(monkeypatch):
    """The review's interleaving: the step got an on-step from due(), then god_stop and a clock start ran in
    another thread, then the step submitted. With one lock over check, due, submit and stop, the stop waits and
    takes the queued on-step back."""
    e, xp, _, mono = god_engine(monkeypatch)
    release, real_send = hold_line_on_score(xp)
    box = {"thread": None}
    try:
        e._tx["xp"].submit([protocol.encode_score_digits(1, 1, 1, 1, 1)])   # the on-step stays queued
        time.sleep(0.05)
        e.god_rhythm_play(rhythm([(300, 100)] * 3), 120)
        orig = e.rhythm.due

        def due(now):
            got = orig(now)
            if box["thread"] is None:
                def stop_and_start():
                    e.god_stop()
                    with e.board.lock:
                        e.board.start_clock()
                box["thread"] = threading.Thread(target=stop_and_start)
                box["thread"].start()
                box["thread"].join(0.3)        # a correct step holds the lock here, so this thread cannot finish
            return got
        monkeypatch.setattr(e.rhythm, "due", due)
        mono.t += 0.01
        e.step()
        box["thread"].join(5)
        assert not box["thread"].is_alive()
        assert e.board.clock.running and e.god.active is False and e.rhythm.active is False
        release.set()
        time.sleep(0.3)
        for _ in range(10):
            mono.t += 0.05
            e.step()
        time.sleep(0.1)
        assert not horn_sends(xp)                     # no horn after the stop, never while the clock runs
    finally:
        release.set()
        xp.send = real_send
        e.close()


def test_god_stop_racing_a_rhythm_start_never_leaves_a_rhythm_outside_god_mode(monkeypatch):
    e, _xp, _, _mono = god_engine(monkeypatch)
    box = {"thread": None}
    orig = e.rhythm.start

    def start(*args, **kwargs):            # every check passed, the player is about to start
        if box["thread"] is None:
            box["thread"] = threading.Thread(target=e.god_stop)
            box["thread"].start()
            box["thread"].join(0.3)            # a correct start holds the board lock from the check to the start
        return orig(*args, **kwargs)
    monkeypatch.setattr(e.rhythm, "start", start)
    try:
        try:
            e.god_rhythm_play(rhythm([(300, 100)] * 3), 120)
        except godmode.GodRefused:
            pass
        box["thread"].join(5)
        assert e.god.active is False and e.rhythm.active is False
    finally:
        e.close()


def test_a_manual_horn_chain_queued_before_a_rhythm_is_cleared_and_the_pause_holds(monkeypatch):
    e, xp, _, mono = god_engine(monkeypatch)
    try:
        t0 = mono.t
        with e.board.lock:
            e.board.horn("end", "manual")                # three blasts, 0.35 s apart
        e.step()
        deadline = time.monotonic() + 2
        while not horn_sends(xp) and time.monotonic() < deadline:
            time.sleep(0.005)
        assert [d for _, d in horn_sends(xp)] == [protocol.encode_horn(0.9)]     # blast 1 left at t0
        e.god_rhythm_play(rhythm([(600, 100)]), 120)    # the rest of the chain is still waiting in the queue
        run(e, mono, 1.0)
        time.sleep(1.2)                                   # long enough for blasts 2 and 3 if they were still queued
        sends = horn_sends(xp)
        assert len(sends) == 2, [len(d) for _, d in sends]
        t, data = sends[1]
        assert t >= t0 + e.HORN_PAUSE_S - 1e-6            # the on-step waits for the pause after blast 1 ...
        assert t < t0 + e.HORN_PAUSE_S + 0.02
        assert data == protocol.encode_horn(t0 + 0.6 - t)   # ... and ends on the rhythm's grid
    finally:
        e.close()


def test_a_held_horn_and_a_rhythm_are_mutually_exclusive(monkeypatch):
    """Simplest rule (docs/SPEC.md 4.10): whichever sounds first wins; a press during a rhythm is refused with
    "rhythm", a rhythm while the horn is held is refused with "horn"."""
    e, _xp, _, mono = god_engine(monkeypatch)
    try:
        e.god_rhythm_play(rhythm([(200, 100)] * 3), 120)
        assert e.horn_press("h1") == "rhythm"
        assert e.horn_hold("h2") is False
        assert e.horn_leases.wanted() is False
        run(e, mono, 0.05)
        assert e.god_rhythm_stop() is True
        mono.t += godmode.RHYTHM_COOLDOWN_S + 0.1
        assert e.horn_press("h3") is None                 # no rhythm: the press holds
        with pytest.raises(godmode.GodRefused) as err:
            e.god_rhythm_play(rhythm([(200, 100)]), 120)
        assert err.value.code == "horn"
        assert e.rhythm.active is False
        e.horn_release("h3")
    finally:
        e.close()


def test_hold_route_reports_the_rhythm_refusal():
    e, _xp, c = make_client()
    with c:
        unlock(c)
        assert c.post("/api/god/play", json={"template_id": "all8"}).status_code == 200
        assert c.post("/api/god/rhythm/play", json={"rhythm_id": "hey", "bpm": 120}).status_code == 200
        r = c.post("/api/horn/hold", json={"id": "abc12345", "on": True})
        assert r.status_code == 200 and r.json() == {"id": "abc12345", "active": False, "reason": "rhythm"}
        c.post("/api/god/rhythm/stop", json={})
    e.close()
