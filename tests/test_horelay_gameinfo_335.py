"""Issue #335: team names, colours, crests and player names from hockey-online over the relay (protocol tk.v3, the
proposal in docs/HO-RELAY-GAMEINFO.md for hockey-online #1943), and the clock direction the other way.

AC1 the frame contract (the shared vectors) and older relays unchanged; AC2 team heads; AC3 player names next to the
number; AC4 a later frame updates without a reconnect and the last data stays until the next game; AC5 crests only from
the hockey-online origin, PNG checked on the bytes, size limit, cache for the offline case."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from ho_fakes import BASE, FakeHo
from ho_relay_fakes import FakeRelay, wait_for

from stadionuhr.config import Config
from stadionuhr.engine import Engine
from stadionuhr.horelay import HoRelay, protocol
from stadionuhr.journal import Journal, attach
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from tests.hd_fakes import red_on_white

VECTORS = json.loads((Path(__file__).parent.parent / "docs" / "ho-relay-gameinfo-vectors.json").read_text())
FAST = {"sample_s": 0.02, "backoff": (0.05, 0.1, 0.2), "ping_first_s": 0.05, "ping_every_s": 30.0, "ack_timeout_s": 2.0}
GAME = "6f1c2a3e-4b5d-4e6f-8a7b-9c0d1e2f3a4b"


def team(name, short=None, bg=None, ink=None, logo=None):
    return {"name": name, "short": short, "bg": bg, "ink": ink, "logo": logo}


def info(rev, home, guest, rosters=0, game=GAME):
    return {"t": "game-info", "rev": rev, "game": game, "home": home, "guest": guest, "rosters": rosters}


def roster(rev, side, players, part=1, parts=1):
    return {"t": "roster", "rev": rev, "team": side, "part": part, "parts": parts,
            "players": [{"n": n, "name": name, "pos": pos} for n, name, pos in players]}


HOME = team("EV Füssen", "EVF", "#c8102e", "#ffffff", "/logos/team/11.png")
GUEST = team("ESV Türkheim", "ESVT", "#08255a", "#ffffff", None)
HOME_ROSTER = [(1, "Max Keller", "G"), (17, "Lukas Brandl", "F"), (4, "Jonas Weiß", "D")]
GUEST_ROSTER = [(30, "Tim Huber", "G"), (9, "Felix Maier", None)]


# ---- AC1: the contract ------------------------------------------------------------------------------------------------
def test_ac1_every_vector_is_read_as_the_proposal_says():
    from stadionuhr.horelay import gameinfo
    for v in VECTORS["valid"]:
        f = v["frame"]
        if f["t"] == "clock-info":
            assert json.loads(gameinfo.clock_info_frame(f["rev"], {"dir": f["dir"], "periodS": f["periodS"]})) == f, v["name"]
        else:
            got = gameinfo.parse_frame(f)
            assert got is not None, v["name"]
            assert protocol.parse_server(json.dumps(f)) is not None, v["name"]       # the session takes it
            for s, name in (v.get("clean") or {}).items():
                assert got["teams"][s]["name"] == name, v["name"]
    for v in VECTORS["invalid"]:
        f = v["frame"]
        if f["t"] == "clock-info":
            with pytest.raises(ValueError):
                gameinfo.clock_info_frame(f["rev"], {"dir": f["dir"], "periodS": f["periodS"]})
        else:
            assert gameinfo.parse_frame(f) is None, v["reason"]
            assert protocol.parse_server(json.dumps(f)) is None, v["reason"]


def test_ac1_the_documented_frames_fit_the_relay_frame_limit():
    from stadionuhr.horelay import gameinfo
    big = roster(1, "home", [(n, "Ö" * 57 + f" {n:02d}", "F") for n in range(40)])     # 60 characters, 117 bytes each
    assert gameinfo.parse_frame(big) is not None
    assert len(json.dumps(big, ensure_ascii=False).encode()) > 4096            # the host must split such a lineup ...
    assert protocol.parse_server(json.dumps(big)) is None                       # ... the Pi never takes an oversized frame


@pytest.fixture
def fake():
    relay = FakeRelay()
    yield relay
    relay.close()


def linked(fake, tmp_path, *, v2=True, v3=True):
    fake.v2, fake.v3 = v2, v3
    b = Scoreboard()
    j = Journal(tmp_path / "data", wall=lambda: 1_795_543_261.5, wall_ok=lambda: False)
    attach(b, j)
    b.begin_game()
    r = HoRelay(Config(tmp_path / "data"), tmp_path / "data", board=b, base=fake.base, ws_base=fake.ws_base, **FAST)
    r.attach_journal(j)
    got = []
    r.game_info_listeners.append(got.append)
    r.start()
    link_id, code = fake.create_link()
    r.pair(code)
    wait_for(lambda: r.status()["state"] == "online", what="online")
    return b, r, link_id, got


def test_ac1_the_pi_offers_v3_first_and_an_older_relay_works_as_before(fake, tmp_path):
    b, r, link_id, got = linked(fake, tmp_path, v2=True, v3=False)
    try:
        assert fake.handshakes[-1]["headers"]["Sec-WebSocket-Protocol"] == "tk.v3, tk.v2, tk.v1"
        room = fake.room(link_id)
        assert room.version == 2
        fake.host_game_info(info(1, HOME, GUEST))                # a v3 host on this relay: nothing reaches a v2 Pi
        b.start_clock()
        b.goal("home")
        wait_for(lambda: "goal.mark" in [e["type"] for e in fake.stored()], what="the goal stored on v2")
        assert not [f for f in room.pi_frames if '"clock-info"' in f]   # never sent on v2 (the relay would refuse it)
        assert got == [] and room.clock_info is None
        assert not [m for m in room.pi_sent if m["t"] in ("nack", "error")]
    finally:
        r.close(3.0)


def test_ac1_clock_info_goes_out_on_v3_and_again_when_the_direction_changes(fake, tmp_path):
    b, r, link_id, _got = linked(fake, tmp_path)
    try:
        room = fake.room(link_id)
        assert room.version == 3
        wait_for(lambda: room.clock_info is not None, what="clock-info after the welcome")
        first = room.clock_info
        assert first["dir"] == ("down" if b.clock.count_down else "up")
        assert first["periodS"] == int(b.clock.period_length)
        with b.lock:
            b.clock.count_down = not b.clock.count_down
        wait_for(lambda: room.clock_info["rev"] > first["rev"], what="a new clock-info")
        assert room.clock_info["dir"] != first["dir"]
        assert not [m for m in room.pi_sent if m["t"] in ("nack", "error")]
    finally:
        r.close(3.0)


def test_ac1_game_info_reaches_the_listener_on_v3_with_the_replay_after_a_reconnect(fake, tmp_path):
    _b, r, link_id, got = linked(fake, tmp_path)
    try:
        fake.host_game_info(info(5, HOME, GUEST, 1), [roster(5, "home", HOME_ROSTER)])
        wait_for(lambda: [m["t"] for m in got] == ["game-info", "roster"], what="both frames")
        fake.drop_pi(link_id)
        wait_for(lambda: fake.room(link_id).connects == 2 and len(got) == 4, what="replayed after the welcome")
    finally:
        r.close(3.0)


# ---- the clock with the relay and the store (AC2 to AC5) --------------------------------------------------------------
@pytest.fixture
def rig(tmp_path):
    fake = FakeRelay()
    fake.v2 = fake.v3 = True
    ho = FakeHo()
    board = Scoreboard()
    made = []

    def boot():
        app = create_app(Engine(MockTransport(), board), tmp_path / "captures", data_dir=tmp_path / "data",
                         ho_http=ho, ho_relay_kw={"base": fake.base, "ws_base": fake.ws_base, **FAST})
        c = TestClient(app, client=("127.0.0.1", 5000))
        c.__enter__()
        made.append(c)
        return app, c
    yield fake, ho, board, boot
    for c in made:
        c.__exit__(None, None, None)
    fake.close()


def pair(fake, c):
    link_id, code = fake.create_link()
    assert c.post("/api/ho/relay/pair", json={"code": code}).status_code == 200
    wait_for(lambda: c.get("/api/ho/relay/status").json()["state"] == "online", what="online")
    return link_id


def side(c, s):
    return c.get("/api/state").json()[s]


def test_ac2_team_heads_take_names_colours_and_the_crest(rig):
    fake, ho, board, boot = rig
    _app, c = boot()
    pair(fake, c)
    fake.host_game_info(info(1, HOME, GUEST))
    wait_for(lambda: side(c, "guest")["name"] == "ESV Türkheim" and side(c, "home")["logo_url"], what="heads applied")
    h, g = side(c, "home"), side(c, "guest")
    assert (h["name"], h["short"], h["color"].lower()) == ("EV Füssen", "EVF", "#c8102e")
    assert (g["name"], g["short"], g["color"].lower()) == ("ESV Türkheim", "ESVT", "#f2c100")   # yellow away, not the sheet's (#462)
    assert c.get(h["logo_url"]).content == ho.logos[11]
    assert c.get("/api/state").json()["ho_info"]["teams"]["home"]["name"] == "EV Füssen"


def test_ac2_a_short_name_is_cut_for_the_board_and_a_missing_colour_keeps_the_board_colour(rig):
    fake, _ho, board, boot = rig
    _app, c = boot()
    before = side(c, "guest")["color"]
    pair(fake, c)
    fake.host_game_info(info(1, team("Heimverein", "HEIMVEREIN"), team("Gäste")))
    wait_for(lambda: side(c, "guest")["name"] == "Gäste", what="heads applied")
    assert side(c, "home")["short"] == "HEIMV" and side(c, "guest")["color"] == before


def test_ac3_player_names_next_to_the_number_in_verlauf_penalty_and_goal(rig):
    fake, _ho, board, boot = rig
    _app, c = boot()
    pair(fake, c)
    fake.host_game_info(info(1, HOME, GUEST, 2), [roster(1, "home", HOME_ROSTER), roster(1, "guest", GUEST_ROSTER)])
    wait_for(lambda: (c.get("/api/state").json()["ho_info"] or {}).get("players") == {"home": 3, "guest": 2}, what="rosters")
    players = c.get("/api/roster/home").json()["players"]
    assert {(p["n"], p["name"], p["goalie"]) for p in players} == {(1, "Max Keller", True), (17, "Lukas Brandl", False),
                                                                    (4, "Jonas Weiß", False)}
    with board.lock:
        board.begin_game()
        board.start_clock()
        board.add_penalty("home", 2, number=17)
        board.goal("guest")
    goal = next(r for r in c.get("/api/history").json()["rows"] if r["kind"] == "goal")
    assert c.post("/api/goal/scorer", json={"goal_id": goal["id"], "scorer": 9, "assists": [30]}).status_code == 200
    rows = c.get("/api/history").json()["rows"]
    pen = next(r for r in rows if r["kind"] == "penalty")
    goal = next(r for r in rows if r["kind"] == "goal")
    assert (pen["n"], pen["name"]) == (17, "Lukas Brandl")
    assert (goal["n"], goal["name"]) == (9, "Felix Maier")
    assert goal["assists"] == [{"n": 30, "name": "Tim Huber"}]


def test_ac3_a_lineup_split_over_parts_counts_only_when_complete(rig):
    fake, _ho, _board, boot = rig
    _app, c = boot()
    pair(fake, c)
    fake.host_game_info(info(1, HOME, GUEST, 2), [roster(1, "home", HOME_ROSTER[:2], 1, 2),
                                                   roster(1, "home", HOME_ROSTER[2:], 2, 2)])
    wait_for(lambda: (c.get("/api/state").json()["ho_info"] or {}).get("players", {}).get("home") == 3, what="both parts")
    fake.host_game_info(info(2, HOME, GUEST, 2), [roster(2, "home", [(5, "Nur Einer", None)], 1, 2)])
    wait_for(lambda: c.get("/api/state").json()["ho_info"]["rev"] == 2, what="rev 2")
    assert len(c.get("/api/roster/home").json()["players"]) == 3     # half a lineup never replaces a whole one


def test_ac4_a_later_frame_updates_without_reconnect_and_an_operator_edit_survives_a_roster_change(rig):
    fake, _ho, _board, boot = rig
    _app, c = boot()
    link_id = pair(fake, c)
    fake.host_game_info(info(1, HOME, GUEST, 1), [roster(1, "home", HOME_ROSTER)])
    wait_for(lambda: side(c, "home")["name"] == "EV Füssen", what="rev 1")
    fake.host_game_info(info(2, HOME, team("EV Gelbstadt II", "EVG2", "#ffd700"), 1), [roster(2, "home", HOME_ROSTER)])
    wait_for(lambda: side(c, "guest")["name"] == "EV Gelbstadt II", what="rev 2 on the panel")
    assert side(c, "guest")["color"].lower() == "#ffd700"
    assert fake.room(link_id).connects == 1
    assert c.post("/api/team/home", json={"name": "Mein Name"}).status_code == 200      # the operator's own edit
    fake.host_game_info(info(3, HOME, team("EV Gelbstadt II", "EVG2", "#ffd700"), 1),
                        [roster(3, "home", HOME_ROSTER + [(88, "Neu Zugang", "F")])])
    wait_for(lambda: c.get("/api/state").json()["ho_info"]["players"]["home"] == 4, what="rev 3 roster")
    assert side(c, "home")["name"] == "Mein Name"                    # the team data did not change: the edit stays


def test_ac4_the_last_data_stays_after_the_link_ends_and_across_a_restart_until_the_next_game(rig):
    fake, _ho, board, boot = rig
    app, c = boot()
    pair(fake, c)
    fake.host_game_info(info(1, HOME, GUEST, 1), [roster(1, "home", HOME_ROSTER)])
    wait_for(lambda: (c.get("/api/state").json()["ho_info"] or {}).get("players", {}).get("home") == 3, what="roster")
    fake.end_by_host()
    wait_for(lambda: c.get("/api/ho/relay/status").json()["state"] in ("ended", "unpaired"), what="link over")
    assert len(c.get("/api/roster/home").json()["players"]) == 3
    assert side(c, "home")["name"] == "EV Füssen"
    c.__exit__(None, None, None)
    _app2, c2 = boot()                                               # a restart: the card keeps the last data
    assert len(c2.get("/api/roster/home").json()["players"]) == 3
    assert c2.get("/api/state").json()["ho_info"]["teams"]["guest"]["name"] == "ESV Türkheim"
    assert c2.post("/api/reset").status_code == 200                  # the next game, no link on
    assert c2.get("/api/roster/home").json()["players"] == []
    assert c2.get("/api/state").json()["ho_info"] is None


# ---- AC5: crests ------------------------------------------------------------------------------------------------------
def test_ac5_the_crest_comes_only_from_the_hockey_online_origin_and_once(rig):
    fake, ho, _board, boot = rig
    _app, c = boot()
    pair(fake, c)
    fake.host_game_info(info(1, HOME, GUEST))
    wait_for(lambda: side(c, "home")["logo_url"], what="crest")
    fake.host_game_info(info(2, {**HOME, "short": "FÜS"}, GUEST))
    wait_for(lambda: side(c, "home")["short"] == "FÜS", what="rev 2")
    logo_calls = [u for u, _h in ho.calls if "/logos/" in u]
    assert logo_calls == [BASE + "/logos/team/11.png"]               # the origin of hockey-online, fetched once


class Hooks:
    """GameInfo hooks of a test: a scripted logo fetch and an in-memory crest library."""

    def __init__(self, answers):
        self.answers, self.fetched, self.crests, self.applied, self.crest_on = list(answers), [], {}, [], {}

    def enabled(self):
        return True

    def fetch_logo(self, path):
        self.fetched.append(path)
        a = self.answers.pop(0) if self.answers else None
        if isinstance(a, Exception):
            raise a
        return a

    def store_crest(self, data):
        import hashlib
        cid = hashlib.sha256(data).hexdigest()[:16]
        self.crests[cid] = data
        return cid

    def crest_exists(self, cid):
        return cid in self.crests

    def apply_team(self, s, name, short, bg):
        self.applied.append((s, name, short, bg))

    def apply_crest(self, s, cid):
        self.crest_on[s] = cid

    def clear_crest(self, s):
        self.crest_on.pop(s, None)

    def changed(self):
        pass


@pytest.mark.parametrize("payload,why", [
    (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>' + b" " * 300, "svg"),
    (b"<!doctype html><html><body>" + b"x" * 400 + b"</body></html>", "html"),
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 300, "truncated png"),
    (red_on_white()[:-12] + b"\x00" * (1024 * 1024) + red_on_white()[-12:], "over 1 MB"),
])
def test_ac5_anything_but_a_checked_png_is_never_a_crest(tmp_path, payload, why):
    from stadionuhr.horelay.gameinfo import GameInfo
    hooks = Hooks([payload])
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(1, HOME, GUEST))
    gi.apply_now()
    assert hooks.fetched == ["/logos/team/11.png"], why
    assert hooks.crests == {} and hooks.crest_on == {}, why
    assert hooks.applied[0][:2] == ("home", "EV Füssen")             # names and colours still go on


def test_ac5_the_cached_crest_serves_offline_after_a_restart(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    png = red_on_white()
    hooks = Hooks([png])
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(1, HOME, GUEST))
    gi.apply_now()
    cid = hooks.crest_on["home"]
    assert hooks.crests[cid] == png and cid in gi.crest_ids()
    offline = Hooks([OSError("offline")])
    offline.crests = dict(hooks.crests)
    gi2 = GameInfo(tmp_path / "gi.json", offline, threaded=False)     # restart; the next game uses the same crest
    gi2.on_frame(info(1, HOME, GUEST, game="next-game"))
    gi2.apply_now()
    assert offline.fetched == [] and offline.crest_on == {"home": cid}


def test_ac5_a_failed_fetch_is_not_repeated_on_every_frame(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    hooks = Hooks([OSError("offline"), OSError("offline")])
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    for rev in (1, 2, 3):
        gi.on_frame(info(rev, {**HOME, "short": f"E{rev}"}, GUEST))
        gi.apply_now()
    assert hooks.fetched == ["/logos/team/11.png"]
    assert [a[2] for a in hooks.applied if a[0] == "home"] == ["E1", "E2", "E3"]


def test_ac4_an_older_revision_of_the_same_game_changes_nothing_and_another_game_replaces_everything(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    hooks = Hooks([red_on_white()])
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(5, HOME, GUEST, 1))
    gi.on_frame(roster(5, "home", HOME_ROSTER))
    gi.on_frame(info(4, team("Alt"), GUEST))                         # late and older: ignored
    gi.on_frame(info(5, team("Gleich alt"), GUEST))                  # the same rev again: ignored
    gi.apply_now()
    assert gi.summary()["teams"]["home"]["name"] == "EV Füssen" and gi.names()[("home", 17)] == "Lukas Brandl"
    gi.on_frame(info(1, team("Neu"), GUEST, game="other-game"))      # another game: any rev, the old roster goes
    gi.apply_now()
    assert gi.summary()["teams"]["home"]["name"] == "Neu" and gi.names() == {}
    assert [a[1] for a in hooks.applied if a[0] == "home"] == ["EV Füssen", "Neu"]


# ---- verifier findings on PR #344 (adopted from the verifier's probes) --------------------------------------------------
@pytest.mark.parametrize("logo", [
    "//evil.example/logos/team/1.png", "/logos/team/../../x.png", "/logos/team/1.png?x=1", "/logos/team/%2e%2e.png",
    "/logos/team/1.png#a", "/logos/team/0.png", "@evil/logos/team/1.png", "/logos/team/1.PNG", "\\\\evil\\x.png",
    "/logos/up/1/" + "A" * 64 + ".png", "/logos/team/1.png/../2.png", " /logos/team/1.png", "/logos/team/1.png\n",
])
def test_ac5_a_logo_path_is_matched_in_full(logo):
    from stadionuhr.horelay.gameinfo import parse_game_info
    assert parse_game_info(info(1, {**HOME, "logo": logo}, GUEST)) is None, logo


@pytest.mark.parametrize("raw,clean", [("\u202eneF VE", "neF VE"), ("EV\u2028Fuessen", "EV Fuessen"), ("\ufeffEV", "EV"),
                                       ("EV\u200b", "EV"), ("  EV  ", "EV"), ("EV\ue000", "EV"), ("E\u0007V", "EV")])
def test_ac2_names_are_cleaned_like_the_p1_reader_cleans_them(raw, clean):
    from stadionuhr.horelay.gameinfo import parse_game_info, parse_roster
    assert parse_game_info(info(1, {**HOME, "name": raw}, GUEST))["teams"]["home"]["name"] == clean
    assert parse_roster(roster(1, "home", [(7, raw, None)]))["players"][0]["name"] == clean
    assert parse_game_info(info(1, {**HOME, "name": "\u200b\u202e "}, GUEST)) is None       # nothing visible left
    assert parse_roster(roster(1, "home", [(7, "\u202e", None)])) is None


def test_ac2_a_crest_of_game_1_never_stays_on_another_team_of_game_2(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    hooks = Hooks([red_on_white()])
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(1, HOME, GUEST, game="g1"))
    gi.apply_now()
    assert "home" in hooks.crest_on
    gi.on_frame(info(1, team("Ganz Anderer Verein", "GAV"), GUEST, game="g2"))
    gi.apply_now()
    assert ("home", "Ganz Anderer Verein", "GAV", None) in hooks.applied
    assert hooks.crest_on.get("home") is None


def test_ac4_a_game_switch_during_a_crest_download_applies_nothing_of_the_old_game(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    png, box = red_on_white(), {}

    class Slow(Hooks):
        def fetch_logo(self, path):
            self.fetched.append(path)
            box["gi"].on_frame(info(1, team("Neu"), team("Neu Gast"), game="g2"))   # game 2 arrives mid download
            return png
    hooks = Slow([])
    gi = box["gi"] = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(1, HOME, GUEST, game="g1"))
    gi.apply_now()
    gi.apply_now()
    assert hooks.applied[-2:] == [("home", "Neu", "", None), ("guest", "Neu Gast", "", None)]
    assert ("guest", "ESV Türkheim", "ESVT", "#08255a") not in hooks.applied          # the old guest head never goes on
    assert hooks.crest_on == {}


def test_ac4_a_lineup_dropped_on_hockey_online_is_dropped_on_the_clock(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    gi = GameInfo(tmp_path / "gi.json", Hooks([]), threaded=False)
    gi.on_frame(info(1, HOME, GUEST, 2))
    gi.on_frame(roster(1, "home", HOME_ROSTER))
    gi.on_frame(roster(1, "guest", GUEST_ROSTER))
    assert gi.summary()["players"] == {"home": 3, "guest": 2}
    gi.on_frame(info(2, HOME, GUEST, 1))            # the guest has no lineup any more: no frame for it (spec 3.2)
    assert gi.summary()["players"]["guest"] == 2    # not before every announced frame came
    gi.on_frame(roster(2, "home", HOME_ROSTER))
    assert gi.summary()["players"] == {"home": 3, "guest": 0}


@pytest.mark.parametrize("paired,v3,kept", [(True, False, False), (False, False, False), (False, True, False),
                                            (True, True, True)])
def test_ac4_a_new_game_keeps_the_data_only_on_a_v3_link(tmp_path, paired, v3, kept):
    from stadionuhr.horelay.gameinfo import GameInfo
    gi = GameInfo(tmp_path / "gi.json", Hooks([]), threaded=False)
    gi.on_frame(info(1, HOME, GUEST, 1, game="g1"))
    gi.on_frame(roster(1, "home", HOME_ROSTER))
    gi.on_new_game(paired=paired, v3=v3)
    assert bool(gi.names()) is kept and (gi.summary() is not None) is kept


def test_ac4_a_new_game_on_a_v2_link_drops_the_data_in_the_app(rig):
    fake, _ho, _board, boot = rig
    _app, c = boot()
    pair(fake, c)
    fake.host_game_info(info(1, HOME, GUEST, 1), [roster(1, "home", HOME_ROSTER)])
    wait_for(lambda: (c.get("/api/state").json()["ho_info"] or {}).get("players", {}).get("home") == 3, what="roster")
    fake.v3 = False                                   # the switch went off: the next welcome speaks v2
    fake.drop_pi()
    wait_for(lambda: fake.room().connects == 2 and fake.room().version == 2, what="a v2 session")
    wait_for(lambda: c.get("/api/ho/relay/status").json()["state"] == "online", what="online on v2")
    assert c.post("/api/reset").status_code == 200
    assert c.get("/api/state").json()["ho_info"] is None and c.get("/api/roster/home").json()["players"] == []


def test_ac4_the_store_survives_a_restart_without_applying_again_and_reads_strictly(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    hooks = Hooks([red_on_white()])
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(3, HOME, GUEST, 1))
    gi.on_frame(roster(3, "home", HOME_ROSTER))
    gi.apply_now()
    gi2 = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    assert gi2.summary() == gi.summary() and gi2.names() == gi.names() and gi2.crest_ids() == gi.crest_ids()
    n = len(hooks.applied)
    gi2.apply_now()
    assert len(hooks.applied) == n                    # an operator's edit since is never undone by a restart
    p = tmp_path / "bad.json"
    p.write_text(json.dumps({"v": 1, "info": {"rev": 1, "game": "g1", "rosters": 0, "teams": {"home": HOME, "guest": GUEST}},
                             "players": {"home": [{"n": 1, "name": "\u202eX", "pos": None}]},
                             "applied": {"home": "x"}, "applied_logo": {"home": "../x"},
                             "logos": {"/logos/team/1.png": {"cid": "../../etc/passwd", "at": 0}}}))
    bad = GameInfo(p, Hooks([]), threaded=False)
    assert bad.crest_ids() == set() and bad.names() == {("home", 1): "X"}
    assert bad._d["applied"]["home"] is None and bad._d["applied_logo"]["home"] is None


def test_ac1_unknown_keys_are_ignored_and_the_server_never_sends_clock_info():
    big = json.dumps(roster(1, "home", [(i, "x" * 60, "F") for i in range(40)]))
    assert len(big.encode()) <= 4096 and protocol.parse_server(big) is not None    # 40 ASCII names of 60 fit one frame
    assert protocol.parse_server(json.dumps({"t": "clock-info", "rev": 1, "dir": "up", "periodS": 900})) is None
    assert protocol.parse_server(json.dumps({**info(1, HOME, GUEST), "venue": "x"})) is not None
    assert protocol.parse_server(json.dumps({**roster(1, "home", HOME_ROSTER), "note": "x"})) is not None


def test_ac1_rev_and_counts_must_be_integers_in_range():
    from stadionuhr.horelay.gameinfo import parse_game_info
    assert parse_game_info({**info(1, HOME, GUEST), "rev": True}) is None
    assert parse_game_info({**info(1, HOME, GUEST), "rev": 1.0}) is None
    assert parse_game_info({**info(1, HOME, GUEST), "rosters": 17}) is None


def test_ac1_a_v2_session_ignores_game_info_even_when_a_relay_sends_it(fake, tmp_path):
    _b, r, link_id, got = linked(fake, tmp_path, v2=True, v3=False)
    try:
        fake.send_pi(info(1, HOME, GUEST, 1), link_id)               # a relay that breaks the rule of section 2
        fake.send_pi(roster(1, "home", HOME_ROSTER), link_id)
        fake.host_mode("pregame", link_id)                            # frames are handled in order: this one comes last
        wait_for(lambda: r.status()["mode"] == "pregame", what="the frames after them handled")
        assert got == []
    finally:
        r.close(3.0)


def test_ac2_game_2_without_a_logo_shows_no_crest_of_game_1(rig):
    fake, _ho, _board, boot = rig
    _app, c = boot()
    pair(fake, c)
    fake.host_game_info(info(1, HOME, GUEST, game="g1"))
    wait_for(lambda: side(c, "home")["logo_url"], what="crest")
    fake.host_game_info(info(1, team("Anderer Verein", "AV"), GUEST, game="g2"))
    wait_for(lambda: side(c, "home")["name"] == "Anderer Verein", what="g2 heads")
    wait_for(lambda: not side(c, "home")["logo_url"], what="g1 crest gone")


def test_ac3_names_of_game_y_never_appear_for_a_p1_linked_game_x(rig):
    from ho_fakes import PUBLIC_ID, snapshot
    fake, ho, _board, boot = rig
    _app, c = boot()
    pair(fake, c)
    fake.host_game_info(info(1, HOME, GUEST, 1, game="game-y"), [roster(1, "home", HOME_ROSTER)])
    wait_for(lambda: (c.get("/api/state").json()["ho_info"] or {}).get("players", {}).get("home") == 3, what="roster")
    fake.end_by_host()
    wait_for(lambda: c.get("/api/ho/relay/status").json()["state"] in ("ended", "unpaired"), what="link over")
    ho.live[PUBLIC_ID] = snapshot()                   # game X: EV Nordstadt vs EC Suedhafen, no lineups
    assert c.post("/api/ho/game", json={"ref": PUBLIC_ID}).status_code == 200
    assert c.get("/api/roster/home").json()["players"] == []
    assert c.get("/api/state").json()["ho_info"] is None


def test_ac3_the_relay_data_of_the_p1_linked_game_itself_is_used(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    gi = GameInfo(tmp_path / "gi.json", Hooks([]), threaded=False)
    gi.on_frame(info(1, HOME, GUEST, 1, game=GAME.upper()))
    gi.on_frame(roster(1, "home", HOME_ROSTER))
    same = {"ref": {"uuid": GAME}, "uuid": GAME}
    other = {"ref": {"public_id": "AbCdEfGhIjKlMnOpQrStUv"}, "uuid": None}
    assert len(gi.players("home", same)) == 3 and gi.names(same)
    assert gi.players("home", other) == [] and gi.names(other) == {}
    gi.on_other_game(same)
    assert gi.summary() is not None
    gi.on_other_game(other)
    assert gi.summary() is None


# ---- verifier round 2 on PR #344 (adopted) ----------------------------------------------------------------------------
class CHooks(Hooks):
    def __init__(self, answers):
        super().__init__(answers)
        self.cleared = []

    def clear_crest(self, s):
        self.cleared.append(s)
        self.crest_on.pop(s, None)


@pytest.mark.parametrize("raw,want", [("‮neF VE", "neF VE"), ("EV Fuessen", "EV Fuessen"), ("﻿EV", "EV"),
                                      ("EV​", "EV"), ("  EV  ", "EV"), ("EV", "EV"), ("​‮", None),
                                      ("A\u0000B", "AB"), ("x" * 48 + "​" * 10, "x" * 48), ("x" * 49, None)])
def test_ac2_name_cleaning_and_length_after_cleaning(raw, want):
    from stadionuhr.horelay.gameinfo import parse_game_info
    f = parse_game_info(info(1, {**HOME, "name": raw}, GUEST))
    assert (f["teams"]["home"]["name"] if f else None) == want


def test_ac1_unknown_keys_are_not_stored(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo, parse_game_info
    m = {**info(1, {**HOME, "x": "<script>"}, GUEST), "venue": "y"}
    gi = GameInfo(tmp_path / "gi.json", Hooks([]), threaded=False)
    gi.on_frame(m)
    saved = (tmp_path / "gi.json").read_text()
    assert gi.summary() is not None and "venue" not in saved and "<script>" not in saved
    t = dict(HOME)
    del t["ink"]
    assert parse_game_info(info(1, t, GUEST)) is None                 # a known key missing is still refused


def test_ac4_roster_settling_counts_only_frames_of_the_current_revision(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    gi = GameInfo(tmp_path / "gi.json", Hooks([]), threaded=False)
    gi.on_frame(info(1, HOME, GUEST, 2))
    gi.on_frame(roster(1, "home", HOME_ROSTER))
    gi.on_frame(roster(1, "guest", GUEST_ROSTER))
    gi.on_frame(info(2, HOME, GUEST, 3))
    gi.on_frame(roster(1, "home", HOME_ROSTER))                        # late frame of rev 1: not counted
    gi.on_frame(roster(2, "home", HOME_ROSTER[:1], 1, 2))
    gi.on_frame(roster(2, "home", HOME_ROSTER[:1], 1, 2))              # the same part twice counts once
    assert gi.summary()["players"] == {"home": 3, "guest": 2}
    gi2 = GameInfo(tmp_path / "gi.json", Hooks([]), threaded=False)    # a restart, then the relay's replay
    gi2.on_frame(info(1, HOME, GUEST, 2))
    gi2.on_frame(roster(1, "home", HOME_ROSTER))
    assert gi2.summary()["players"] == {"home": 3, "guest": 2}


def test_ac5_a_revision_that_only_drops_the_logo_clears_the_crest(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    hooks = CHooks([red_on_white()])
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(1, HOME, GUEST))
    gi.apply_now()
    assert "home" in hooks.crest_on
    n = len(hooks.applied)
    gi.on_frame(info(2, {**HOME, "logo": None}, GUEST))
    gi.apply_now()
    assert "home" not in hooks.crest_on
    assert len(hooks.applied) == n                                    # name, short and colour unchanged: not applied again


def test_ac5_a_rename_after_a_no_logo_apply_clears_an_operator_crest_set_in_between(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    hooks = CHooks([])
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(1, team("A"), team("B")))
    gi.apply_now()
    hooks.crest_on["home"] = "operator"
    gi.on_frame(info(2, team("Ganz anderer"), team("B")))
    gi.apply_now()
    assert hooks.crest_on.get("home") is None


def test_ac5_a_rename_with_the_same_logo_puts_the_crest_back_over_an_operator_crest(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    hooks = CHooks([red_on_white()])
    gi = GameInfo(tmp_path / "gi.json", hooks, threaded=False)
    gi.on_frame(info(1, HOME, GUEST))
    gi.apply_now()
    ho_crest = hooks.crest_on["home"]
    hooks.crest_on["home"] = "operator"
    gi.on_frame(info(2, {**HOME, "name": "EV Füssen 1b"}, GUEST))
    gi.apply_now()
    assert hooks.crest_on["home"] == ho_crest and hooks.fetched == ["/logos/team/11.png"]   # from the cache


def test_ac3_game_matching_uuid_without_case_public_and_game_id_exactly(tmp_path):
    from stadionuhr.horelay.gameinfo import GameInfo
    gi = GameInfo(tmp_path / "gi.json", Hooks([]), threaded=False)
    gi.on_frame(info(1, HOME, GUEST, 1, game="0F8FAD5B-D9CB-469F-A165-70867728950E"))
    assert gi.matches({"ref": {"uuid": "0f8fad5b-d9cb-469f-a165-70867728950e"}})
    assert gi.matches({"ref": {"public_id": "x"}, "uuid": "0f8fad5b-d9cb-469f-a165-70867728950e"})
    assert gi.matches({"ref": {"public_id": "x"}, "live": {"game_guid": "0f8fad5b-d9cb-469f-a165-70867728950e"}})
    assert not gi.matches({"ref": {"public_id": "AbCdEfGhIjKlMnOpQrStUv"}})
    assert not gi.matches({"ref": {}}) and gi.matches({})
    gi.on_frame(info(1, HOME, GUEST, 1, game="AbCdEfGhIjKlMnOpQrStUv"))
    assert gi.matches({"ref": {"public_id": "AbCdEfGhIjKlMnOpQrStUv"}})
    assert not gi.matches({"ref": {"public_id": "abcdefghijklmnopqrstuv"}})   # public ids are case-sensitive
    gi.on_frame(info(1, HOME, GUEST, 1, game="g1"))
    assert gi.matches({"ref": {"public_id": "AbCdEfGhIjKlMnOpQrStUv"}, "live": {"game_id": "g1"}})
    assert not gi.matches({"ref": {"public_id": "AbCdEfGhIjKlMnOpQrStUv"}, "live": {"game_id": "G1"}})


def test_ac3_a_p1_link_of_the_same_game_by_its_public_id_keeps_the_relay_data(rig):
    from ho_fakes import PUBLIC_ID, snapshot
    fake, ho, _board, boot = rig
    _app, c = boot()
    pair(fake, c)
    snap = snapshot()
    fake.host_game_info(info(1, HOME, GUEST, 1, game=PUBLIC_ID), [roster(1, "home", HOME_ROSTER)])
    wait_for(lambda: (c.get("/api/state").json()["ho_info"] or {}).get("players", {}).get("home") == 3, what="roster")
    ho.live[PUBLIC_ID] = snap
    assert c.post("/api/ho/game", json={"ref": PUBLIC_ID}).status_code == 200
    assert c.get("/api/state").json()["ho_info"] is not None


def test_ac3_a_p1_link_of_the_same_game_by_its_game_id_keeps_the_relay_data(rig):
    from ho_fakes import PUBLIC_ID, snapshot
    fake, ho, _board, boot = rig
    _app, c = boot()
    pair(fake, c)
    snap = snapshot()
    local_id = snap["snapshot"]["gameId"]
    fake.host_game_info(info(1, HOME, GUEST, 1, game=local_id), [roster(1, "home", HOME_ROSTER)])
    wait_for(lambda: (c.get("/api/state").json()["ho_info"] or {}).get("players", {}).get("home") == 3, what="roster")
    ho.live[PUBLIC_ID] = snap
    assert c.post("/api/ho/game", json={"ref": PUBLIC_ID}).status_code == 200
    assert c.get("/api/state").json()["ho_info"] is not None
    assert len(c.get("/api/roster/home").json()["players"]) == 3
