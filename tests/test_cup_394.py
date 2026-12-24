"""Celtics Cup 2026 (#394): the bundled plan, the two public files, who plays, and loading a game (stadionuhr/cup.py,
stadionuhr/api_cup.py). No test reaches the network: the transport is a fake, the relay is tests/ho_relay_fakes.py."""
import copy
import datetime as dt
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient
from eisplan_fakes import URL as EISPLAN_URL, Feed
from hd_fakes import png
from ho_relay_fakes import FakeRelay, wait_for
from sound_fakes import board, make_service, tile

from stadionuhr import cup, resume, signage
from stadionuhr.engine import Engine
from stadionuhr.ho.client import HoError, HoHttp, HoResp
from stadionuhr.journal import Journal, attach
from stadionuhr.server import create_app
from stadionuhr.sound.events import youth_game
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.wallclock import TZ

LOCAL, TRAINER = ("127.0.0.1", 5000), ("192.168.9.9", 5000)


class FakeCup:
    """The two public files: a body (dict or bytes), a status, or an HoError to raise. Strict: no other address."""

    def __init__(self):
        self.calls, self.headers, self.status, self.error, self.retry = [], [], 200, None, None
        self.doc = {"doc": public_doc(), "rev": 0, "updatedAt": None, "source": "seed"}
        self.live = {"fixtures": [], "awards": [], "rev": 0, "docRev": 0}

    def __call__(self, url, headers, max_bytes):
        assert url in (cup.DOC_URL, cup.LIVE_URL)
        self.calls.append(url)
        self.headers.append(headers)
        if self.error:
            raise self.error
        body = self.doc if url == cup.DOC_URL else self.live
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        etag = f'"{hash(raw)}"'
        if headers.get("If-None-Match") == etag:
            return HoResp(304, etag, None, b"")
        return HoResp(self.status, etag, self.retry, raw if self.status == 200 else b"")


def public_doc():
    d = cup.bundled()
    for t in d["teams"]:
        t.pop("shortName")
        t["logo"] = "/t/celticscup2026/logos/" + t["logo"]
    return d


class Site:
    def __init__(self, tmp_path, relay=None):
        self.tmp, self.relay, self.http, self.clients = tmp_path, relay, FakeCup(), []
        self.start()

    def start(self, at="2026-12-28T07:55", synced=None):
        self.engine = Engine(MockTransport(), Scoreboard())
        kw = {"base": self.relay.base, "ws_base": self.relay.ws_base, "sample_s": 0.02} if self.relay else None
        self.app = create_app(self.engine, self.tmp / "cap", data_dir=self.tmp / "data", cup_http=self.http,
                              sound=make_service(self.tmp / "snd"), ho_relay_kw=kw)
        self.at(at) if synced is None else self.trust(at, synced)
        self.c = TestClient(self.app, client=LOCAL)
        self.c.__enter__()
        self.board, self.fields = self.engine.board, self.app.state.ho_fields

    def at(self, iso):
        now = dt.datetime.fromisoformat(iso).replace(tzinfo=TZ)
        self.engine.wallclock._now = lambda: now

    def trust(self, iso, synced=True):
        """Both clocks of the device at ``iso``: the time of day and the stamps of the journal, and whether the time is known."""
        self.at(iso)
        wc = self.engine.wallclock
        wc._synced, wc._checked = (lambda: synced), None
        self.app.state.journal.wall = lambda: wc.now().timestamp()

    def stop(self):
        self.c.__exit__(None, None, None)

    def view(self, div=None):
        v = self.c.get("/api/cup").json()
        return next(d for d in v["divisions"] if d["id"] == div) if div else v

    def load(self, slot, status=200, **kw):
        r = self.c.post("/api/cup/load", json={"slot": slot, **kw})
        assert r.status_code == status, r.text
        return r.json() if status == 200 else r.json()["detail"]

    def play(self):
        """A game that runs: begun, a goal, the clock on (a goal stops a stopped-time clock, #355). A U11 slot takes no goal: its clock
        is set to 0:10 instead."""
        goal = ("/api/clock", {"display": "00:10"}) if self.state().get("time_only") else ("/api/score", {"team": "home", "delta": 1})
        for path, body in (("/api/pregame/begin", {}), goal, ("/api/clock/start", None)):
            r = self.c.post(path, json=body)
            assert r.status_code == 200, (path, r.text)

    def pair(self, f):
        _, code = self.relay.create_link()
        r = self.c.post(f"/api/ho/fields/{f}/pair", json={"code": code})
        assert r.status_code == 200, r.text

    def restart(self):
        self.stop(), self.start()

    def cut(self, *args, **kw):
        """The power goes: nothing more is saved, then the next start."""
        self.engine.autosave_path = None
        self.stop(), self.start(*args, **kw)

    def state(self):
        return self.c.get("/api/state").json()

    def linked(self):
        return [f for f in "ABC" if (x := self.fields.relay(f).link()) and not x.get("ending")]


@pytest.fixture
def site(tmp_path):
    s = Site(tmp_path)
    yield s
    s.stop()


@pytest.fixture
def paired(tmp_path):
    relay = FakeRelay()
    s = Site(tmp_path, relay)
    yield s
    s.stop()
    relay.close()


def asked(site, slot, code, **kw):
    """The load is refused with this question and nothing is changed; returns the answer to send back."""
    before = site.board.export_state()
    d = site.load(slot, 409, **kw)
    now = site.board.export_state()
    assert d["code"] == code and (now["preset"], now["home"], now["game_no"]) == (before["preset"], before["home"], before["game_no"]), d
    return d.get("confirm")


def yes(site, slot, code, **kw):
    """The load with one question, answered."""
    return site.load(slot, confirm=asked(site, slot, code, **kw), **kw)


def offered(site):
    """The game the Start page offers: its goals, and whether "Spiel beginnen" asks about it. None: nothing, or it is on the board."""
    g = site.c.get("/api/game/saved")
    g = g.json() if g.status_code == 200 else None
    return g and not g["on_board"] and (g["home"], g["guest"], bool(g["confirm"]))


def teams_of(s):
    return {side: {**{k: s[side][k] for k in ("name", "short", "color")}, "crest": bool(s[side]["logo_url"])} for side in ("home", "guest")}


def final(gid, home, away, **kw):
    return {"fixtureId": gid, "status": "final", "score": {"home": home, "away": away}, "rev": 1, **kw}


# ---- AC1 ---------------------------------------------------------------------------------------------------------------
def test_ac1_tile_until_new_years_eve_and_a_switch(site):
    v = site.view()
    assert v["show"] and [d["id"] for d in v["divisions"]] == ["u13", "u20", "u11", "u15"]
    assert [d["today"] for d in v["divisions"]] == [True, True, False, False]
    assert site.c.post("/api/cup/settings", json={"hidden": True}).status_code == 401      # the admin area is locked
    assert site.c.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    assert site.c.post("/api/cup/settings", json={"hidden": True}).json()["show"] is False
    site.stop(), site.start()
    assert site.view()["hidden"] is True                                                   # kept on the device
    site.app.state.cup.store.put(hidden=False)
    site.at("2026-12-30T23:59")
    assert site.view()["show"] is True
    site.at("2026-12-31T00:00")
    assert site.view()["show"] is False


# ---- AC2 ---------------------------------------------------------------------------------------------------------------
def test_ac2_each_class_lists_its_games_with_time_teams_and_crests(site):
    want = {"u13": (12, 12), "u20": (8, 8), "u15": (11, 11), "u11": (32, 12)}
    for d in site.view()["divisions"]:
        games = [g for s in d["slots"] for g in s["games"]]
        assert (d["games"], len(games), len(d["slots"])) == (want[d["id"]][0], *want[d["id"]])
        assert [(s["date"], s["start"]) for s in d["slots"]] == sorted((s["date"], s["start"]) for s in d["slots"])
        for t in d["teams"]:
            assert t["name"] and 0 < len(t["short"]) <= 5
            assert site.c.get(f"/panel/cup/{t['logo']}").headers["content-type"] == "image/png"
        assert all(g[s]["team"] for g in games if g["stage"] == "group" for s in ("home", "away"))
    slots = site.view("u11")["slots"]
    assert [s["fields"] for s in slots] == [3] * 9 + [1, 2, 2]
    assert [g["rink"] for g in slots[0]["games"]] == ["1", "2", "3"]
    g1 = site.view("u13")["slots"][0]
    assert (g1["start"], g1["games"][0]["home"]["team"]["name"], g1["games"][0]["away"]["team"]["name"]) == (
        "08:00", "ESV Türkheim", "EV Pfronten")


# ---- AC3 ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("clock", ["stop", "running"])
def test_ac3_load_sets_mode_and_both_teams(site, clock):
    if clock == "stop":                                                            # the default is running time (AC11)
        assert site.c.post("/api/cup/clock", json={"division": "u13", "clock": clock}).status_code == 200
    assert site.view("u13")["clock"] == clock
    s = site.load("u13-g1")
    b = site.board
    assert (b.preset.running_time, b.periods, b.clock.period_length) == (clock == "running", 1, 1200)
    assert (b.timeouts_per_team, b.preset.overtime_minutes, b.horns.shift_enabled) == (0, 0, False)
    assert (s["home"]["name"], s["home"]["short"], s["guest"]["name"], s["guest"]["short"]) == (
        "ESV Türkheim", "ESVT", "EV Pfronten", "EVP")
    for side, logo in (("home", "celtics-logo.png"), ("guest", "pfronten.png")):
        assert site.c.get(s[side]["logo_url"]).content == (cup.CRESTS / logo).read_bytes()
    assert s["cup"]["slot"] == "u13-g1" and s["pregame"]["active"]


@pytest.mark.parametrize("slot,minutes,key", [("u11-g1", 16, "U11_TURNIER_GRUPPE"), ("u11-g29", 24, "U11_TURNIER_PLATZ")])
def test_ac3_u11_modes(site, slot, minutes, key):
    site.load(slot)
    b = site.board
    assert (b.preset.key, b.clock.period_length, b.horns.shift_enabled, b.horns.shift_interval_s) == (key, minutes * 60, True, 60)
    assert site.c.post("/api/cup/clock", json={"division": "u11", "clock": "stop"}).status_code == 422


def test_ac3_the_clock_setting_is_kept_and_never_changes_the_game_on_the_board(site):
    site.load("u13-g1")
    site.play()
    r = site.c.post("/api/cup/clock", json={"division": "u13", "clock": "stop"})
    assert r.status_code == 200 and site.board.clock.running and site.board.preset.running_time
    site.stop(), site.start()
    assert [site.view(d)["clock"] for d in cup.DIVISIONS] == ["stop", "running", "running", "running"]


def test_ac3_a_running_game_asks_first(site):
    """The question of every other route (#442). The game that made room stays on the card, as after a mode or "Neues Spiel"."""
    site.load("u13-g1")
    site.play()
    ask = asked(site, "u13-g2", "game_begun")
    assert asked(site, "u13-g2", "game_begun", confirm="game:0") == ask              # the answer to another question
    assert site.board.clock.running and site.board.home.score == 1
    s = site.load("u13-g2", confirm=ask)
    assert (s["home"]["score"], s["home"]["name"], s["clock"]["running"]) == (0, "EHC Nürnberg", False)
    assert offered(site) == (1, 0, False)
    site.play()                                                                     # one question: "Spiel beginnen" asks nothing more


def test_ac3_a_game_started_meanwhile_on_another_device_is_not_lost(site):
    real = site.engine.guard.replaces
    site.engine.guard.replaces = lambda *a, **kw: (site.engine.guard.__dict__.pop("replaces"), site.play(), real(*a, **kw))[2]
    assert site.load("u13-g1", 409)["code"] == "game_begun"
    assert site.board.clock.running and site.board.home.score == 1


@pytest.mark.parametrize("when", ["before the reset", "after the reset"])
def test_ac3_a_load_is_one_step_for_every_other_device(site, when):
    """Another device starts a game while a load changes the board: it comes before the load (which then asks) or after it."""
    other, real, answers = TestClient(site.app, client=LOCAL), site.board.reset, []

    def play():
        for path, body in (("/api/pregame/begin", {}), ("/api/score", {"team": "home", "delta": 1}), ("/api/clock/start", None)):
            answers.append(other.post(path, json=body).status_code)
    t = threading.Thread(target=play, daemon=True)

    def reset():
        site.board.reset = real
        if when == "after the reset":
            real()
        t.start(), t.join(2.0)                                                      # held up by the load, or through before it goes on
        if when == "before the reset":
            real()
    site.board.reset = reset
    site.load("u20-g1")
    t.join(20)
    s = site.state()
    assert answers == [200] * 3 and (s["cup"]["slot"], s["home"]["score"], s["clock"]["running"]) == ("u20-g1", 1, True)


def test_ac3_a_load_takes_the_locks_in_the_order_of_everyone_else(paired):
    """#416: the team library lock and a field's pairing lock are never waited for with the board lock held."""
    paired.pair("A")
    lib, board, wrong = paired.app.state.cup.library, paired.board.lock, []

    class Watched:
        def __init__(self, name, lock):
            self.name, self.lock = name, lock

        def __enter__(self):
            if board._is_owned() and not getattr(self.lock, "_is_owned", lambda: False)():
                wrong.append(self.name)
            return self.lock.__enter__()

        def __exit__(self, *a):
            return self.lock.__exit__(*a)
    lib._lock = Watched("library", lib._lock)
    r = paired.fields.relay("A")
    r._pair_lock = Watched("A", r._pair_lock)
    paired.load("u13-g1")
    assert wrong == [] and paired.linked() == ["A"]


def store_an_ordinary_game(site, key="DEB_U15"):
    """An interrupted game 1:0 that is no cup game; the clock restarted, the Start page offers it."""
    site.c.post("/api/preset", json={"key": key})
    for side, name in (("home", "EV Nordstadt"), ("guest", "EC Südhafen")):
        assert site.c.post(f"/api/team/{side}", json={"name": name}).status_code == 200
    site.play()
    site.restart()
    assert offered(site) == (1, 0, True)


def test_ac3_a_stored_game_is_asked_about_once_and_as_everywhere(site):
    store_an_ordinary_game(site)
    want = site.c.post("/api/pregame/begin", json={}).json()["detail"]
    assert site.load("u13-g1", 409) == want and want["game"]["home_name"] == "EV Nordstadt"      # code, text, token and game
    site.load("u13-g1", confirm=want["confirm"])
    assert offered(site) == (1, 0, False)                                           # still there, without a question
    site.load("u13-g2")
    site.play()
    yes(site, "u13-g3", "game_begun")
    site.restart()
    site.play()


def test_ac3_a_stored_game_given_up_for_a_cup_game_comes_back_as_it_was(site):
    """A mistaken load loses nothing: the game before it is still offered, with its own teams and mode."""
    store_an_ordinary_game(site)
    yes(site, "u11-g1", "stored_game")
    s = site.c.post("/api/game/restore").json()
    assert (s["preset"], s["home"]["name"], s["home"]["score"], "cup" in s) == ("DEB_U15", "EV Nordstadt", 1, False) and "time_only" not in s
    site.restart()
    assert site.board.preset.key == "DEB_SENIOR" and "cup" not in site.state()      # no cup game under its teams


def test_ac3_a_test_game_ends_first_and_never_hides_the_stored_game(site):
    store_an_ordinary_game(site)
    assert site.c.post("/api/practice/start").status_code == 200
    site.play()
    asked(site, "u13-g3", "test_running")
    assert site.state()["journal"]["test"] == "practice"
    assert site.c.post("/api/ho/test/end").status_code == 200
    s = yes(site, "u13-g3", "stored_game")
    assert (s["cup"]["slot"], s["journal"]["test"]) == ("u13-g3", None)


def test_ac3_a_load_ends_another_mode_as_a_mode_does(site):
    assert site.c.post("/api/disco", json={"active": True, "kind": "free"}).status_code == 200
    assert site.load("u13-g2")["disco"]["active"] is False


def test_ac3_the_team_library_is_not_touched(site):
    clubs = site.c.get("/api/teams").json()
    site.load("u13-g1")
    assert site.c.get("/api/teams").json() == clubs


# ---- AC3: a restart between loading and the faceoff ----------------------------------------------------------------------
PICKS = {"home": "u13-2", "away": "u13-3"}


@pytest.mark.parametrize("begun", [False, True])
@pytest.mark.parametrize("slot,kw,key,minutes", [
    ("u13-g1", {}, "CUP_1X20_RUN", 20), ("u20-g1", {}, "CUP_U20_1X20_STOP", 20), ("u13-g12", PICKS, "CUP_1X20_RUN", 20),
    ("u11-g1", {}, "U11_TURNIER_GRUPPE", 16), ("u11-g29", {}, "U11_TURNIER_PLATZ", 24)])
def test_ac3_an_untouched_loaded_game_is_back_after_a_restart(site, slot, kw, key, minutes, begun):
    site.c.post("/api/cup/clock", json={"division": "u20", "clock": "stop"})
    before = site.load(slot, **kw)
    for d in ("u13", "u20"):                                                        # changed after the load: for the next game only
        site.c.post("/api/cup/clock", json={"division": d, "clock": "running" if d == "u20" else "stop"})
    if begun:
        assert site.c.post("/api/pregame/begin", json={}).status_code == 200
    site.restart()
    s, b = site.state(), site.board
    assert (b.preset.key, b.clock.period_length, b.periods, b.timeouts_per_team) == (key, minutes * 60, 1, 0)
    assert s["cup"] == before["cup"] and s["pregame"]["active"]
    for side in ("home", "guest"):
        assert {k: s[side][k] for k in ("name", "short", "color", "logo_url")} == {
            k: before[side][k] for k in ("name", "short", "color", "logo_url")}
    assert site.view()["on_board"] == slot and site.c.get("/api/game/saved").json() is None
    site.play()
    assert site.board.preset.key == key and site.state()["cup"]["slot"] == slot


def test_ac3_a_warm_up_by_hand_is_offered_after_a_restart(site):
    before = site.load("u13-g1")
    then(site, [("/api/pregame", {"mode": "countdown", "minutes": 10}), ("/api/pregame/start", None)])
    site.restart()
    assert site.state()["cup"] == before["cup"] and site.state()["pregame"]["countdown"]["state"] == "ready"
    assert offered(site) == (0, 0, False)                                           # nothing is lost with it: no question
    s = site.c.post("/api/game/restore").json()
    assert (s["cup"]["slot"], s["pregame"]["countdown"]["state"], s["pregame"]["countdown"]["length"]) == ("u13-g1", "paused", 600)


@pytest.mark.parametrize("end", ["/api/game/end", "/api/period/end"])
@pytest.mark.parametrize("slot", ["u13-g1", "u11-g1"])
def test_ac3_after_a_finished_game_the_next_one_is_next_also_after_a_restart(site, slot, end):
    before = site.load(slot)
    site.play()
    assert site.c.post(end).status_code == 200 and site.view()["on_board"] == slot
    site.restart()
    assert site.board.is_pristine() and site.board.preset.key == before["preset"]
    assert teams_of(site.state()) == teams_of(before)
    want = {"u13-g1": "u13-g2", "u11-g1": "u11-g4"}[slot]
    assert site.view(slot[:3])["next"] == want
    assert site.load(want)["cup"]["slot"] == want                                   # a game that is over is not asked about


@pytest.mark.parametrize("goal", [False, True])
def test_ac3_a_power_cut_before_the_first_save_brings_the_cup_game_back(site, goal):
    """The journal knows of a clock start or a goal taken back, game.json of nothing: never the standard mode under the cup teams."""
    before = site.load("u13-g2")
    site.engine.autosave_path = None                                                # the power goes before the first save
    assert site.c.post("/api/pregame/begin", json={}).status_code == 200
    if goal:
        for delta in (1, -1):
            assert site.c.post("/api/score", json={"team": "home", "delta": delta}).status_code == 200
    else:
        assert site.c.post("/api/clock/start").status_code == 200
    number = site.app.state.journal.on_board()
    site.cut()
    s = site.state()
    assert site.c.get("/api/game/saved").json() is None
    assert site.app.state.journal.on_board() > number, "back at 0:00 it is a new game for a linked scoresheet (#433)"
    assert (site.board.preset.key, s["cup"]["slot"], site.view("u13")["next"]) == ("CUP_1X20_RUN", "u13-g2", "u13-g3")
    for side in ("home", "guest"):
        assert {k: s[side][k] for k in ("name", "color", "logo_url")} == {k: before[side][k] for k in ("name", "color", "logo_url")}
    site.play()
    assert site.state()["cup"]["slot"] == "u13-g2" and site.board.home.score == 1


def test_ac3_the_journal_of_an_earlier_game_is_read_also_without_a_card(tmp_path):
    """Which game is still the one to play goes by the entries of earlier epochs."""
    for where, kept in ((tmp_path, ["preset.change"]), (None, [])):
        board = Scoreboard()
        journal = Journal(where)
        attach(board, journal)
        board.change_preset("DEB_U15")
        first = journal.epoch
        board.reset()
        assert journal.epoch > first and [e["type"] for e in journal.entries_of(first)] == kept


BETWEEN = {
    "practice": [("/api/practice/start", None)],
    "practice ended": [("/api/practice/start", None), ("/api/ho/test/end", None)],
    "Eisdisco": [("/api/disco", {"active": True, "kind": "disco"})],
    "Eisdisco ended": [("/api/disco", {"active": True, "kind": "disco"}), ("/api/disco", {"active": False})],
    "Training": [("/api/disco", {"active": True, "kind": "training"})],
    "Neues Spiel": [("/api/reset", {})]}


def then(site, calls):
    if calls[0][0] == "/api/practice/start" and site.engine.game_on_board():        # refused over a game: "Neues Spiel" first
        calls = [*BETWEEN["Neues Spiel"], *calls]
    for path, body in calls:
        r = site.c.post(path, json=body)
        if r.status_code == 409 and r.json()["detail"]["code"] == "game_begun":     # the operator answers the question of the panel
            r = site.c.post(path, json={**(body or {}), "confirm": r.json()["detail"]["confirm"]})
        assert r.status_code == 200, (path, r.text)


@pytest.mark.parametrize("between", BETWEEN)
@pytest.mark.parametrize("slot,key", [("u13-g1", "CUP_1X20_RUN"), ("u11-g1", "U11_TURNIER_GRUPPE")])
def test_ac3_a_loaded_game_nobody_played_is_back_after_a_restart_whatever_came_between(site, slot, key, between):
    before = site.load(slot)
    then(site, BETWEEN[between])
    site.restart()
    for _ in range(2):                                                              # and it stays the loaded game from then on
        s = site.state()
        assert (s["preset"], s["cup"]["slot"], s["pregame"]["active"]) == (key, slot, True), between
        assert s["home"]["name"] == before["home"]["name"] and site.view()["on_board"] == slot
        site.restart()
    site.play()
    assert site.state()["cup"]["slot"] == slot


def crests(site):
    return [site.c.get(f"/api/team/{side}/logo").content if site.state()[side]["logo_url"] else None for side in ("home", "guest")]


@pytest.mark.parametrize("between", [None, *BETWEEN])
@pytest.mark.parametrize("slot", ["u13-g2", "u20-g1", "u11-g1"])
def test_ac3_a_played_cup_game_goes_on_as_the_cup_game_it_was(site, slot, between):
    """Teams, crests, mode and fields, whatever came between it and the restart. Until then its own mode is on the board: whatever
    the answer to the question is, no other mode begins under the cup teams."""
    before = site.load(slot)
    pictures = crests(site)
    then(site, [("/api/pregame/begin", {}), ("/api/clock/start", None), ("/api/clock/stop", None), ("/api/clock", {"display": "07:30"})])
    site.engine.autosave(force=True)
    if between:
        then(site, BETWEEN[between])
    site.restart()
    s = site.state()
    assert (s["preset"], s["cup"]["slot"], s["pregame"]["active"], teams_of(s)) == (before["preset"], slot, True, teams_of(before))
    if between in ("practice", "practice ended", "Neues Spiel"):                    # it was asked about before "Neues Spiel": not again
        assert offered(site) == (0, 0, False)
    else:
        r = site.c.post("/api/pregame/begin", json={})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "stored_game"
    s = site.c.post("/api/game/restore").json()
    assert (s["preset"], s["cup"]["slot"], s["cup"]["next"], s["clock"]["display"]) == (before["preset"], slot, before["cup"]["next"], "07:30")
    assert teams_of(s) == teams_of(before) and crests(site) == pictures
    assert site.c.post("/api/clock/start").status_code == 200


def test_ac3_the_answer_new_game_begins_the_cup_game_in_its_own_mode(site):
    before = site.load("u13-g2")
    site.play()
    site.restart()
    ask = site.c.post("/api/pregame/begin", json={}).json()["detail"]["confirm"]
    s = site.c.post("/api/pregame/begin", json={"confirm": ask}).json()
    assert (s["preset"], s["cup"]["slot"], s["home"]["score"], teams_of(s)) == ("CUP_1X20_RUN", "u13-g2", 0, teams_of(before))
    then(site, [("/api/clock/start", None), ("/api/score", {"team": "guest", "delta": 1})])
    site.engine.autosave(force=True)
    assert site.c.post("/api/game/abort").status_code == 200
    s = site.c.post("/api/game/restore").json()                                     # the interrupted one is still on the card
    assert ((s["home"]["score"], s["guest"]["score"]), s["cup"]["slot"]) == ((1, 0), "u13-g2")


def test_ac3_a_cup_game_loaded_over_a_stored_one_is_back_beside_it(site):
    """Another stored game no longer claims the board: the loaded cup game stands on it, the other one stays offered."""
    store_an_ordinary_game(site)
    before = yes(site, "u13-g2", "stored_game")
    site.restart()
    assert (site.state()["cup"], teams_of(site.state()), offered(site)) == (before["cup"], teams_of(before), (1, 0, False))
    site.play()
    assert site.state()["cup"]["slot"] == "u13-g2"


def test_ac3_an_earlier_cup_game_goes_on_as_the_game_it_was(site):
    """Loaded over by mistake: "Spiel fortsetzen" names its own slot, not the one loaded since."""
    first = site.load("u20-g1")
    site.play()
    yes(site, "u13-g2", "game_begun")
    s = site.c.post("/api/game/restore").json()
    assert (s["cup"]["slot"], s["preset"], s["home"]["score"], teams_of(s)) == ("u20-g1", "CUP_U20_1X20_RUN", 1, teams_of(first))
    assert site.view("u20")["next"] == "u20-g2"
    site.restart()
    assert site.state()["cup"]["slot"] == "u20-g1"


def test_ac3_without_a_restart_neues_spiel_after_a_cup_game_begins_as_everywhere(site):
    site.load("u13-g2")
    for calls in BETWEEN.values():
        then(site, calls)
        if site.engine.disco:
            then(site, [("/api/disco", {"active": False})])
        if site.state()["journal"]["test"]:
            continue
        assert site.c.post("/api/pregame/begin", json={}).status_code == 200
        assert site.board.preset.key == "CUP_1X20_RUN"                              # the board still carries the mode


@pytest.mark.parametrize("pick", [[("/api/preset", {"key": "DEB_SENIOR"})], [("/api/preset", {"key": "DEB_U15", "keep": True})]])
@pytest.mark.parametrize("when", ["before the restart", "after the restart"])
def test_ac3_a_picked_mode_is_another_game_also_the_default_one(site, pick, when):
    site.load("u13-g2")
    if when == "after the restart":
        site.restart()
    then(site, pick)
    assert site.view()["on_board"] is None and "cup" not in site.state()
    key = site.board.preset.key
    site.restart()
    assert site.view()["on_board"] is None and site.board.preset.key == "DEB_SENIOR"
    then(site, [*pick, ("/api/pregame/begin", {}), ("/api/clock/start", None)])
    assert "cup" not in site.state() and site.board.preset.key == key


def test_ac3_other_rules_in_the_middle_of_a_game_are_no_cup_game(site):
    site.load("u13-g2")
    site.play()
    assert site.c.post("/api/clock/stop").status_code == 200
    assert site.c.post("/api/preset", json={"key": "DEB_U13", "midgame": True}).status_code == 200
    assert "cup" not in site.state()
    site.restart()
    s = site.c.post("/api/game/restore").json()
    assert (s["preset"], s["home"]["score"], "cup" in s) == ("DEB_U13", 1, False)


def discard(site):
    saved = site.c.get("/api/game/saved").json()
    r = site.c.request("DELETE", "/api/game/saved", json={"live": saved["on_board"], "id": saved["id"]})
    assert r.status_code == 200 and r.json()["discarded"], r.text


@pytest.mark.parametrize("how", ["abort", "discard"])
def test_ac3_a_cup_game_given_up_is_not_offered_and_begins_in_its_mode(site, how):
    site.load("u13-g2")
    site.play()
    if how == "abort":
        assert site.c.post("/api/game/abort").status_code == 200
        site.restart()
    else:
        site.restart()
        discard(site)
    for _ in range(2):
        assert offered(site) is None and (site.board.home.score, site.board.preset.key) == (0, "CUP_1X20_RUN")
        site.restart()
    assert site.c.post("/api/pregame/begin", json={}).status_code == 200


def test_ac3_a_stored_cup_game_goes_on_out_of_a_practice(site):
    site.load("u13-g2")
    site.play()
    site.c.post("/api/clock/stop")
    site.restart()
    assert site.c.post("/api/practice/start").status_code == 200
    site.play()
    assert site.state()["journal"]["test"] == "practice" and "cup" not in site.state()
    for _ in range(2):
        s = site.c.post("/api/game/restore").json()
        assert (s["cup"]["slot"], s["cup"]["next"], s["home"]["score"], s["journal"]["test"]) == ("u13-g2", "u13-g3", 1, None)
        assert site.view()["on_board"] == "u13-g2"
        site.restart()


def test_ac3_a_game_of_its_own_in_the_cup_mode_is_no_cup_game(site):
    """ "Neues Spiel" keeps the mode of the board: a game played then has the cup mode and its teams, but it is not the slot's."""
    site.load("u13-g2")
    site.c.post("/api/reset")
    site.play()
    site.engine.autosave(force=True)
    assert "cup_slot" not in json.loads((site.tmp / "data" / "game.json").read_text())
    site.restart()
    s = site.c.post("/api/game/restore").json()
    assert (s["preset"], s["home"]["score"]) == ("CUP_1X20_RUN", 1) and "cup" not in s
    site.restart()
    assert site.board.preset.key == "CUP_1X20_RUN"                                  # still never the standard mode under its teams


def test_ac3_the_restart_of_an_update_keeps_the_cup_game(site, monkeypatch):
    """An update brings the board back by itself (stadionuhr/resume.py): it is still the cup game, also for its next save."""
    monkeypatch.setattr(resume.Resume, "_invalid", lambda self, d: None)                       # tests/test_update_resume.py has them
    site.load("u13-g2")
    site.play()
    site.c.post("/api/clock/stop")
    mark = resume.Resume(site.tmp / "data", site.engine)
    game = {**mark.capture(), "update": {"ref": "v9"}, "saved_at": time.time()}
    site.stop()
    mark.path.write_text(json.dumps(game))
    site.start()
    s = site.state()
    assert (s["cup"]["slot"], s["home"]["score"], s["pregame"]["active"]) == ("u13-g2", 1, False)
    site.engine.autosave(force=True)
    assert json.loads((site.tmp / "data" / "game.json").read_text())["cup_slot"] == "u13-g2"


def test_ac1_after_the_cup_no_cup_game_comes_back(site):
    site.trust("2026-12-29T18:00")
    site.load("u15-g1")
    site.cut("2026-12-30T08:00", synced=True)
    assert site.view()["on_board"] == "u15-g1"
    site.cut("2026-12-31T08:00", synced=True)
    assert (site.view()["on_board"], site.board.preset.key) == (None, "DEB_SENIOR")
    assert site.c.post("/api/pregame/begin", json={}).status_code == 200


@pytest.mark.parametrize("slot", ["u13-g1", "u11-g1"])
def test_458_the_signage_screens_get_the_mode_of_a_cup_game(site, slot):
    """As for any game: "game" from "Spiel beginnen" on, the plan of the screens before it and after the next load."""
    seen, name = [], lambda: seen.append(signage.mode_name(site.engine))
    site.load(slot), name()
    then(site, [("/api/pregame", {"mode": "countdown", "minutes": 10}), ("/api/pregame/start", None)]), name()
    then(site, [("/api/pregame/begin", {})]), name()
    then(site, [("/api/clock/start", None), ("/api/period/end", None)]), name()
    site.load(slot), name()
    assert seen == ["idle", "pregame", "game", "game", "idle"]


# ---- the rules of the board are the same in a cup game ---------------------------------------------------------------------
def test_ac3_a_coincidental_pair_keeps_five_against_five_in_a_cup_game(site):
    """#422, as in every game with stopped time (never in a running-time mode)."""
    site.c.post("/api/cup/clock", json={"division": "u13", "clock": "stop"})
    site.load("u13-g1")
    site.c.post("/api/pregame/begin", json={})
    for side in ("home", "guest"):
        assert site.c.post("/api/penalty/add", json={"team": side, "number": 7, "minutes": 2}).status_code == 200
    assert all(site.board.team(x).penalties[0].auto for x in ("home", "guest"))
    assert {k: site.state()["powerplay"][k] for k in ("home_skaters", "guest_skaters")} == {"home_skaters": 5, "guest_skaters": 5}


@pytest.mark.parametrize("slot,clock,normal", [
    ("u13-g1", "stop", "DEB_U13"), ("u13-g1", "running", "DEB_U13"), ("u15-g1", "stop", "DEB_U15"), ("u15-g1", "running", "DEB_U15")])
def test_ac3_u13_and_u15_play_the_youth_songs(site, tmp_path, slot, clock, normal):
    """#425: each class as its normal mode, a youth game: its penalty plays the youth list, by itself and with the key."""
    assert youth_game({"preset": normal})
    assert penalty_songs(site, tmp_path, slot, clock) == ("y1", "y1")


@pytest.mark.parametrize("clock", ["stop", "running"])
def test_ac3_the_u20_plays_the_normal_songs(site, tmp_path, clock):
    """Owner, 2026-12-20: the U20 is no youth game for the songs, as in its normal mode."""
    assert not youth_game({"preset": "DEB_U20"})
    assert penalty_songs(site, tmp_path, "u20-g1", clock) == ("n1", "n1")


def penalty_songs(site, tmp_path, slot, clock):
    """(what a penalty in this cup game plays by itself, what its key plays)."""
    svc = make_service(tmp_path / "songs")
    svc.put_board(board([tile("n1", svc.ids["a"], stop_at_faceoff=False), tile("y1", svc.ids["b"], stop_at_faceoff=False)],
                        [("pn", ["n1"], "cycle"), ("py", ["y1"], "cycle")],
                        {"penalty_guest": {"playlist_id": "pn", "youth_playlist_id": "py", "auto": True}}))
    if clock:
        assert site.c.post("/api/cup/clock", json={"division": slot[:3], "clock": clock}).status_code == 200
    site.load(slot)
    site.c.post("/api/pregame/begin", json={})
    svc.on_state(site.state())
    assert site.c.post("/api/penalty/add", json={"team": "guest", "number": 9, "minutes": 2}).status_code == 200
    svc.on_state(site.state())
    (auto,) = [v.track.tile_id for v in svc.mixer.voices if v.origin == "event:penalty_guest"]
    svc.stop()
    return auto, svc.play_event("penalty_guest")["tile_id"]


# ---- AC4 (owner, 2026-12-21: the U11 is time only; on the wire: tests/test_cup_time_only_394.py) ----------------------------
@pytest.mark.parametrize("slot,minutes", [("u11-g1", 16), ("u11-g28", 16), ("u11-g29", 24)])
def test_ac4_a_u11_slot_is_the_clock_and_the_games_on_the_fields(site, slot, minutes):
    s = site.load(slot)
    games = site.view("u11")["slots"]
    want = next(x for x in games if x["id"] == slot)["games"]
    assert s["time_only"] and s["clock"]["period_length"] == minutes * 60 and s["horns"]["shift_enabled"]
    assert [(g["id"], g["rink"], g["home"], g["away"]) for g in s["cup"]["games"]] == [(g["id"], g["rink"], g["home"], g["away"]) for g in want]
    assert not s["home"]["name"] and not s["guest"]["name"] and s["multi_field"] == {"on": True, "count": 1}
    site.play()
    for path, body in (("/api/score", {"team": "home", "delta": 1}), ("/api/penalty/add", {"team": "guest", "number": 7, "minutes": 2})):
        assert site.c.post(path, json=body).json()["detail"]["code"] == "multi_field"
    assert site.engine.score_dark()                                                 # the board shows the time, never 0:0
    assert site.load("u11-g28", 422, home="u11-1", away="u11-2")["code"] == "bad_team"


def test_ac4_no_load_touches_a_link_or_the_number_of_fields(paired):
    paired.fields.set_count(3)
    for f in "ABC":
        paired.pair(f)
    for slot in ("u11-g1", "u11-g29", "u11-g28", "u13-g1", "u11-g4"):
        paired.load(slot)
        assert (paired.fields.count(), paired.linked()) == (3, ["A", "B", "C"])


def test_ac4_a_u11_slot_stays_time_only_until_another_game_is_chosen(site):
    """Also when it is played again with "Neues Spiel", and with other rules in the middle of it."""
    def only():
        return "time_only" in site.state()
    site.load("u11-g1")
    then(site, [("/api/reset", {})])
    assert only() and "cup" not in site.state()
    site.play()
    then(site, [("/api/clock/stop", None), ("/api/preset", {"key": "U11_TURNIER_PLATZ", "midgame": True})])
    assert only()
    site.engine.autosave(force=True)
    site.restart()
    assert not only()                                                               # other rules: the default mode after a restart
    assert site.c.post("/api/game/restore").json()["time_only"] is True
    then(site, [("/api/preset", {"key": "U11_TURNIER_PLATZ"})])
    assert not only()                                                               # a mode picked: an ordinary U11 game
    site.load("u11-g1")
    assert only() and "time_only" not in site.load("u13-g1")
    site.load("u11-g1"), site.restart()
    assert only()
    then(site, [("/api/practice/start", None)])
    assert not only()                                                               # a practice has goals and penalties
    then(site, [("/api/ho/test/end", None), ("/api/preset", {"key": "DEB_U15", "keep": True})])
    assert not only()


# ---- AC5 ---------------------------------------------------------------------------------------------------------------
def test_ac5_the_game_names_its_next_one_so_a_repeat_cannot_skip(site):
    assert site.load("u13-g1")["cup"]["next"] == "u13-g2"
    site.play()
    site.c.post("/api/game/end")
    want = site.state()["cup"]["next"]
    for _ in range(2):                                                              # a double tap, or a request sent twice
        assert site.load(want)["cup"]["slot"] == "u13-g2"
    assert site.load("u13-g12", **PICKS)["cup"]["next"] is None


def test_ac5_next_game_of_the_class(site):
    assert site.view("u13")["next"] == "u13-g1"
    site.load("u13-g1")
    site.play()
    assert site.c.post("/api/game/end").status_code == 200
    assert site.view("u13")["next"] == "u13-g2"
    site.load("u13-g2")                                                             # a game that is over is not asked about
    site.load("u13-g12", home="u13-1", away="u13-2")
    assert site.view("u13")["next"] is None
    site.stop(), site.start(at="2026-12-28T10:00")
    site.app.state.cup.store.put(loaded={"epoch": 1, "slot": "u13-g9", "day": "2026-12-27"})
    assert site.view("u13")["next"] == "u13-g5"                                     # a rehearsal the day before does not count


@pytest.mark.parametrize("path,body,begun", [
    ("/api/disco", {"active": True, "kind": "disco"}, False), ("/api/disco", {"active": True, "kind": "training"}, True),
    ("/api/reset", {}, False), ("/api/reset", {}, True), ("/api/preset", {"key": "DEB_U15"}, False), ("/api/game/abort", None, True)])
def test_ac5_a_loaded_game_nobody_played_stays_the_next_one(site, path, body, begun):
    site.load("u13-g1")
    site.play()
    site.c.post("/api/game/end")
    site.load("u13-g2")
    if begun:
        assert site.c.post("/api/pregame/begin", json={}).status_code == 200
    assert site.c.post(path, json=body).status_code == 200
    assert site.view("u13")["next"] == "u13-g2"
    site.restart()                                                                  # back on the board, unless another mode was picked
    assert (site.view()["on_board"], site.view("u13")["next"]) in (("u13-g2", "u13-g3"), (None, "u13-g2"))
    site.load("u13-g2")
    site.play()
    site.load("u20-g1", confirm=asked(site, "u20-g1", "game_begun"))
    site.load("u13-g2")
    site.play()
    site.c.post("/api/reset")
    assert site.view("u13")["next"] == "u13-g3"                                     # played: the one after it


def test_ac5_the_link_stays_as_with_neues_spiel(paired):
    paired.pair("A")
    link = paired.fields.relay("A").link()["link_id"]
    paired.load("u13-g1")
    after_load = paired.fields.relay("A").outbox.get("epoch")
    paired.c.post("/api/reset")
    assert paired.fields.relay("A").link()["link_id"] == link and paired.linked() == ["A"]
    paired.load("u13-g2")
    assert paired.fields.relay("A").link()["link_id"] == link
    assert paired.fields.relay("A").outbox.get("epoch") == after_load


def test_ac5_a_link_stays_when_a_running_or_finished_game_is_replaced(paired):
    paired.pair("A")
    link = paired.fields.relay("A").link()["link_id"]
    paired.load("u13-g1")
    paired.play()
    yes(paired, "u13-g2", "game_begun")            # given up after the question
    paired.play()
    paired.c.post("/api/game/end")
    paired.load("u13-g3")                                                           # the next one after the end
    assert paired.linked() == ["A"] and paired.fields.relay("A").link()["link_id"] == link


def test_ac5_a_link_kept_after_the_final_survives_the_next_cup_games(paired):
    """#399: the scoresheet is final and kept "for the next games": neither a load nor the game after it ends the link."""
    paired.pair("A")
    relay = paired.fields.relay("A")
    link = relay.link()["link_id"]
    wait_for(lambda: relay.status()["state"] == "online", what="field A online")
    paired.load("u13-g1")
    paired.play()
    paired.c.post("/api/game/end")
    paired.relay.host_mode("final")
    wait_for(lambda: relay.sheet_final, what="the scoresheet is final")
    for slot in ("u13-g2", "u13-g3"):
        paired.load(slot)
        assert relay.link()["link_id"] == link and not relay.link().get("ending")


# ---- AC6 ---------------------------------------------------------------------------------------------------------------
def test_ac6_no_request_without_a_cup_page_and_at_most_one_a_minute(site):
    site.view(), site.load("u13-g1"), site.c.get("/api/state")
    assert site.http.calls == []
    feed, now = site.app.state.cup.feed, [1000.0]
    feed.clock = lambda: now[0]
    for _ in range(3):
        assert site.c.post("/api/cup/refresh").status_code == 200
    assert site.http.calls == [cup.DOC_URL, cup.LIVE_URL]
    now[0] += 59
    site.c.post("/api/cup/refresh")
    assert len(site.http.calls) == 2
    now[0] += 1
    site.c.post("/api/cup/refresh")
    assert len(site.http.calls) == 4 and all("If-None-Match" in h for h in site.http.headers[2:])


def test_ac6_plan_and_results_are_refreshed_and_kept(tmp_path):
    http, now = FakeCup(), [0.0]
    feed = cup.CupFeed(tmp_path / "f.json", http=http, clock=lambda: now[0])
    http.doc["rev"] = 3
    http.doc["doc"]["schedule"][0]["start"] = "08:05"
    http.live = {"fixtures": [final("u13-g1", 2, 1, playersOfMatch={"home": "Erika Muster"})], "rev": 4}
    assert feed.refresh() and feed.failed is None
    assert (feed.plan.games["u13-g1"]["start"], feed.plan.result("u13-g1")["score"]) == ("08:05", {"home": 2, "away": 1})
    assert cup.short_of(feed.plan.teams["u13-1"]) == "ESVT"
    again = cup.CupFeed(tmp_path / "f.json", http=http)
    assert (again.rev, again.doc, again.live) == (3, feed.doc, feed.live)
    assert "Muster" not in (tmp_path / "f.json").read_text()                        # player names are never kept
    (tmp_path / "f.json").write_text('{"rev": 3, "doc": []}')
    assert cup.CupFeed(tmp_path / "f.json", http=http).doc == cup.bundled()


def edit(path, value):
    def fn(d):
        for k in path[:-1]:
            d = d[k]
        d[path[-1]] = value
    return fn


@pytest.mark.parametrize("bad", [
    edit(["doc", "slug"], "other"), edit(["rev"], -1), edit(["rev"], True), edit(["doc", "teams", 0, "name"], "x" * 49),
    edit(["doc", "teams", 0, "name"], "a\u0000b"), edit(["doc", "teams", 0, "id"], "../x"), edit(["doc", "schedule"], []),
    edit(["doc", "schedule", 0, "start"], "8:00"), edit(["doc", "schedule", 0, "home"], {"team": "u11-t1"}),
    edit(["doc", "schedule", 0, "home"], {"winnerOf": "nope"}), edit(["doc", "divisions"], []), edit(["doc"], None)])
def test_ac6_an_odd_plan_keeps_the_last_good_one(bad):
    http = FakeCup()
    feed = cup.CupFeed(http=http)
    good = copy.deepcopy(feed.doc)
    http.doc["rev"] = 9
    bad(http.doc)
    feed.refresh()
    assert feed.failed == "bad_answer" and feed.doc == good and feed.rev == 0


@pytest.mark.parametrize("live", [b"{", b"[" * 50000, b"[]", {"rev": 1}, {"rev": 1, "fixtures": [{"fixtureId": "u13-g1", "status": "odd"}]},
                                  {"rev": 1, "fixtures": [final("u13-g1", 100, 0)]}, {"rev": 1, "fixtures": [final("u13-g1", "2", 0)]}])
def test_ac6_odd_results_keep_the_last_good_ones(live):
    http, now = FakeCup(), [0.0]
    feed = cup.CupFeed(http=http, clock=lambda: now[0])
    http.live = {"rev": 5, "fixtures": [final("u13-g1", 2, 1)]}
    feed.refresh()
    http.live, now[0] = live, 60.0
    feed.refresh()
    assert feed.failed == "bad_answer" and feed.plan.result("u13-g1")["score"] == {"home": 2, "away": 1}
    http.live, now[0] = {"rev": 4, "fixtures": []}, 120.0                           # an older copy from a cache
    feed.refresh()
    assert feed.plan.result("u13-g1")["status"] == "final"


def test_ac6_offline_refused_and_too_large():
    http, now = FakeCup(), [0.0]
    feed = cup.CupFeed(http=http, clock=lambda: now[0])
    http.error = HoError("offline", "x")
    assert feed.refresh() and feed.failed == "offline" and feed.doc == cup.bundled()
    http.error, http.status, http.retry, now[0] = None, 429, 300.0, 60.0
    feed.refresh()
    now[0] = 359.0
    assert feed.refresh() is False                                                  # Retry-After is kept
    now[0], http.status, http.live = 360.0, 200, b" " * (cup.MAX_LIVE_BYTES + 1)
    assert feed.refresh() and feed.failed == "bad_answer"


def test_ac6_the_transport_is_the_strict_one_for_one_host():
    feed = cup.CupFeed()
    assert isinstance(feed.http, HoHttp) and feed.http.host == "live.hockeyonline.club"
    http = HoHttp(cup.HOST, resolver=lambda *a, **k: [(0, 0, 0, "", ("10.0.0.1", 443))], connect=lambda *a, **k: pytest.fail("sent"))
    for url in (cup.DOC_URL, cup.DOC_URL.replace("https", "http"), "https://example.org/x"):
        with pytest.raises(HoError):
            http(url)


# ---- AC7 ---------------------------------------------------------------------------------------------------------------
def round_robin(div, order, plan, **scores):
    """Results of every group game: the team earlier in ``order`` wins 2:1."""
    out = {}
    for g in plan.games.values():
        if g["division"] == div and g["stage"] == "group":
            h, a = order.index(g["home"]["team"]), order.index(g["away"]["team"])
            s = scores.get(g["id"]) or ((2, 1) if h < a else (1, 2))
            out[g["id"]] = {"status": "final", "score": {"home": s[0], "away": s[1]}, "shootout": None, "home": None, "away": None}
    return out


def test_ac7_teams_appear_only_once_they_are_certain():
    doc = cup.bundled()
    base = cup.Plan(doc)
    order = ["u13-3", "u13-1", "u13-5", "u13-2", "u13-4"]
    res = round_robin("u13", order, base)
    full = cup.Plan(doc, res)
    assert [full.team_of("u13-g12", s) for s in ("home", "away")] == ["u13-3", "u13-1"]
    assert [full.team_of("u13-g11", s) for s in ("home", "away")] == ["u13-5", "u13-2"]
    for open_game in ({**res, "u13-g10": {**res["u13-g10"], "status": "live"}}, {k: v for k, v in res.items() if k != "u13-g1"}):
        assert cup.Plan(doc, open_game).team_of("u13-g12", "home") is None
    level = {k: {**v, "score": {"home": 1, "away": 1}} for k, v in res.items()}     # nothing separates the teams
    assert cup.Plan(doc, level).team_of("u13-g12", "home") is None
    level["u13-g12"] = {"status": "scheduled", "score": None, "shootout": None, "home": "u13-4", "away": "u11-t1"}
    given = cup.Plan(doc, level)
    assert [given.team_of("u13-g12", s) for s in ("home", "away")] == ["u13-4", None]    # the organizer's entry, of this class only


def test_ac7_the_direct_games_count_before_the_goal_difference():
    doc = cup.bundled()
    order = ["u20-a1", "u20-a2", "u20-a3", "u20-b1"]
    # a2 beats a1, a3 beats a2, a1 beats a3: three teams with 6 points. a1 has by far the best difference over all games
    res = round_robin("u20", order, cup.Plan(doc), **{"u20-g5": (3, 1), "u20-g4": (2, 1), "u20-g3": (0, 9)})
    plan = cup.Plan(doc, res)
    # (9:0 against b1), but in the games among the three the differences are a2 +1, a3 0, a1 -1
    assert plan.table("u20", "u20-rr") == ["u20-a2", "u20-a3", "u20-a1", "u20-b1"]


def test_ac7_winner_and_loser_of_the_semifinals():
    doc = cup.bundled()
    base = cup.Plan(doc)
    res = {**round_robin("u15", ["u15-a1", "u15-a2", "u15-b2", "u15-a3", "u15-b1", "u15-b3"], base),
           "u15-g7": {"status": "final", "score": {"home": 1, "away": 1}, "shootout": {"home": 1, "away": 2}, "home": None, "away": None},
           "u15-g8": {"status": "final", "score": {"home": 4, "away": 1}, "shootout": None, "home": None, "away": None}}
    plan = cup.Plan(doc, res)
    assert [plan.team_of("u15-g11", s) for s in ("home", "away")] == ["u15-b1", "u15-a3"]
    assert [plan.team_of("u15-g10", s) for s in ("home", "away")] == ["u15-a1", "u15-a2"]
    res["u15-g7"]["shootout"] = None
    assert cup.Plan(doc, res).team_of("u15-g11", "home") is None


def test_ac7_the_operator_picks_and_can_change_every_entry(site):
    assert site.load("u13-g12", 409)["code"] == "teams_open"
    assert site.load("u13-g12", 409, home="u13-2")["code"] == "teams_open"
    assert site.load("u13-g12", 422, home="u13-2", away="u13-2")["code"] == "bad_team"
    assert site.load("u13-g12", 422, home="u13-2", away="u20-a1")["code"] == "bad_team"
    s = site.load("u13-g12", home="u13-2", away="u13-3")
    assert (s["home"]["name"], s["guest"]["name"]) == ("EHC Klostersee", "EHC Nürnberg")
    plan = site.app.state.cup.feed.plan
    site.app.state.cup.feed.plan = cup.Plan(plan.doc, round_robin("u13", ["u13-1", "u13-2", "u13-3", "u13-4", "u13-5"], plan))
    assert site.load("u13-g12")["home"]["name"] == "ESV Türkheim"
    s = site.load("u13-g12", home="u13-4")                                          # by hand over the automatic entry
    assert (s["home"]["name"], s["guest"]["name"]) == ("ESC River Rats Geretsried", "EHC Klostersee")


# ---- AC8 ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("clock", ["stop", "running"])
def test_ac12_the_reminder_is_for_the_finals_of_u13_u15_and_u20_only(site, clock):
    """Every game of the big rink: the last 2 minutes are effective time in the three finals, in no semifinal or placement game."""
    for d in cup.FULL_ICE:
        site.c.post("/api/cup/clock", json={"division": d, "clock": clock})
    plan, marked, stages = cup.Plan(cup.bundled()), set(), set()
    for d in cup.DIVISIONS:
        ids = [x["id"] for x in plan.doc["teams"] if x["division"] == d]
        for slot in plan.slots(d):
            if d == "u11" and slot[0]["stage"] == "group":
                continue
            c = site.load(slot[0]["id"], **({"home": ids[0], "away": ids[1]} if d != "u11" else {}))["cup"]
            stages.add((d, c["stage"]))
            if c["effective_end"]:
                marked.add((d, c["stage"]))
            assert (c["nos"], c["penalty_stop"]) == ([g["no"] for g in slot], d != "u11")     # which game it is; the clock stops for a penalty
            assert c["shootout"] == (None if c["stage"] == "group" else "sheet" if d == "u11" else "panel")
    assert marked == ({(d, "final") for d in cup.FULL_ICE} if clock == "running" else set())
    assert {("u13", "placement"), ("u20", "placement"), ("u15", "placement"), ("u15", "semifinal"), ("u11", "final")} <= stages
    c = site.load("u11-g1")["cup"]
    assert (c["tournament"], [g["id"] for g in c["games"]]) == ("celticscup2026", ["u11-g1", "u11-g2", "u11-g3"])
    c13 = site.load("u13-g1")["cup"]
    assert (c13["tournament"], [g["id"] for g in c13["games"]], c13["division"]) == ("celticscup2026", ["u13-g1"], "u13")
    assert (c["shootout"], c["nos"], c["penalty_stop"]) == (None, [1, 2, 3], False)


def test_ac8_a_tie_in_a_knockout_game_can_go_to_the_shootout(site):
    site.load("u13-g11", home="u13-1", away="u13-2")
    site.play()
    site.c.post("/api/score", json={"team": "guest", "delta": 1})
    assert site.c.post("/api/period/end").status_code == 200
    s = site.c.get("/api/state").json()
    assert s["tied"] and s["phase"] == "final" and s["cup"]["shootout"] == "panel"
    assert site.c.post("/api/game/shootout").json()["phase"] == "shootout"



@pytest.mark.parametrize("slot, picks", [("u13-g11", {"home": "u13-1", "away": "u13-2"}), ("u20-g8", {"home": "u20-a1", "away": "u20-a2"}),
                                         ("u15-g9", {"home": "u15-a1", "away": "u15-b1"})])
@pytest.mark.parametrize("end", ["period_end", "end_game"])
def test_ac8_a_tied_knockout_game_is_not_left_without_a_question(site, slot, picks, end):
    """"Nächstes Spiel" or another load after a tied knockout game without its shootout asks first, once; a group game that ends tied
    asks nothing, nor does a game the shootout decided."""
    site.load(slot, **picks)
    site.play()
    site.c.post("/api/score", json={"team": "guest", "delta": 1})
    assert site.c.post("/api/period/end" if end == "period_end" else "/api/game/end").status_code == 200
    s = site.state()
    asked = site.load(slot[:3] + "-g1", status=409)
    assert asked["code"] == "confirm_needed" and asked["shootout"] is True and asked["game"]["score"] == [1, 1]
    assert asked["game"]["home"] == s["home"]["name"] and site.state()["cup"]["slot"] == slot      # nothing changed
    assert site.load(slot[:3] + "-g1", confirm=asked["confirm"])["phase"] != "final"
    # a group game, and a knockout game decided by its shootout: no question
    for slot2, kw, shootout in (("u13-g1", {}, False), (slot, picks, True)):
        site.load(slot2, **kw)
        site.play()
        site.c.post("/api/score", json={"team": "guest", "delta": 1})
        site.c.post("/api/period/end")
        if shootout:
            assert site.c.post("/api/game/shootout").status_code == 200
            assert site.c.post("/api/shootout/finish", json={"winner": "home"}).status_code == 200
            assert site.state()["phase"] == "final", site.state()["phase"]
        assert site.load("u13-g2")["cup"]["slot"] == "u13-g2"


def tied(site, slot="u13-g11", picks=None, end="period_end"):
    """A cup game 1:1 at its end; ``end``: the horn (period_end) or "Spiel beenden" (end_game)."""
    site.load(slot, **({"home": "u13-1", "away": "u13-2"} if picks is None else picks))
    site.play()
    site.c.post("/api/score", json={"team": "guest", "delta": 1})
    assert site.c.post("/api/period/end" if end == "period_end" else "/api/game/end").status_code == 200


def reset(site, *said):
    """POST /api/reset with the tokens ``said``: (status, detail or state)."""
    r = site.c.post("/api/reset", json={"confirm": ",".join(said)} if said else {})
    return r.status_code, (r.json()["detail"] if r.status_code == 409 else r.json())


@pytest.mark.parametrize("end", ["period_end", "end_game"])
def test_ac8_neues_spiel_after_a_tied_knockout_game_asks_about_the_shootout(site, end):
    """"Neues Spiel" (and every route that takes the board) asks before a tied knockout game is left without its shootout, also
    after "Spiel beenden"; then only what the guard asks anyway. A group game, a decided one and an unfinished shootout: as before."""
    tied(site, end=end)
    status, d = reset(site)
    assert (status, d["code"], d["game"]["home"], d["game"]["guest"]) == (409, "shootout_open", 1, 1)
    assert site.state()["cup"]["slot"] == "u13-g11" and site.state()["phase"] == "final"           # nothing changed
    status, d2 = reset(site, d["confirm"])
    if end == "period_end":                                                         # the game is still on the board: the guard asks
        assert (status, d2["code"]) == (409, "game_begun")
        status, d2 = reset(site, d["confirm"], d2["confirm"])
    assert status == 200 and d2["phase"] != "final"
    # a tied group game: nothing about a shootout
    tied(site, "u13-g1", {}, end=end)
    status, d = reset(site)
    assert (status, d.get("code")) == ((409, "game_begun") if end == "period_end" else (200, None))
    # an unfinished shootout keeps its own question (the game is still going on)
    tied(site, end="period_end")
    assert site.c.post("/api/game/shootout").status_code == 200
    status, d = reset(site)
    assert (status, d["code"]) == (409, "game_begun")


@pytest.mark.parametrize("how", ["restart", "power cut"])
def test_ac8_after_a_restart_the_tied_knockout_game_still_asks(site, how):
    """The game is in its save only (the board shows the slot at its start again): the cup load and "Neues Spiel" ask from the
    stored game, once; a tied group game asks nothing."""
    tied(site)
    site.engine.autosave(force=True)
    site.restart() if how == "restart" else site.cut()
    asked = site.load("u13-g1", status=409)
    assert (asked["code"], asked["shootout"], asked["game"]["score"]) == ("confirm_needed", True, [1, 1])
    status, d = reset(site)
    assert (status, d["code"], d["confirm"]) == (409, "shootout_open", asked["confirm"])
    assert site.load("u13-g1", confirm=asked["confirm"])["cup"]["slot"] == "u13-g1"
    assert reset(site)[0] == 200                                                    # answered: asked once
    # a group game that ended tied before a restart: no question
    tied(site, "u13-g2", {})
    site.engine.autosave(force=True)
    site.restart()
    assert site.load("u13-g3")["cup"]["slot"] == "u13-g3"


# ---- AC11 to AC14 (owner, 2026-12-20) ----------------------------------------------------------------------------------
@pytest.mark.parametrize("slot", ["u13-g1", "u20-g1", "u15-g1"])
def test_ac11_the_big_rink_runs_through_and_the_operator_can_stop_it(site, slot):
    assert site.view(slot[:3])["clock"] == "running" and not site.view(slot[:3])["clock_fixed"]
    site.load(slot)
    assert site.board.preset.running_time and site.board.timeouts_per_team == 0
    then(site, [("/api/pregame/begin", {}), ("/api/clock/start", None), ("/api/score", {"team": "home", "delta": 1}),
                ("/api/penalty/add", {"team": "guest", "number": 7, "minutes": 2})])
    assert site.board.clock.running                                                 # no event stops it ...
    assert not site.c.post("/api/clock/stop").json()["clock"]["running"]            # ... the operator does, and goes on
    assert site.c.post("/api/clock/start").json()["clock"]["running"]
    site.c.post("/api/cup/clock", json={"division": slot[:3], "clock": "stop"})     # the switch stays
    site.load(slot, confirm=site.load(slot, 409)["confirm"])
    assert not site.board.preset.running_time


@pytest.mark.parametrize("slot", ["u11-g1", "u11-g29", "u13-g1", "u20-g1", "u15-g1"])
def test_ac13_no_warm_up_runs_by_itself_before_a_cup_game(site, slot):
    """The warm-up with its horn (#420) starts from the planned start of the Eisplan (Scoreboard.set_faceoff), which a cup game never
    takes. 20 minutes before the start the warm-up countdown of an ordinary game would run; at 15 minutes its horn sounds."""
    start = dt.datetime.fromisoformat("2026-12-29T15:00").replace(tzinfo=TZ).timestamp()
    horns = []
    real = site.board.horn
    site.board.horn = lambda *a, **kw: (horns.append(a), real(*a, **kw))[1]
    site.trust("2026-12-29T14:40")
    site.load(slot)
    site.board.set_faceoff(start)
    for at in ("2026-12-29T14:40", "2026-12-29T14:45", "2026-12-29T14:46", "2026-12-29T15:00", "2026-12-29T15:01"):
        site.trust(at)
        site.board.tick()
        pg = site.state()["pregame"]
        assert (pg["active"], pg["mode"], pg["countdown"]["state"], pg.get("auto")) == (True, "clock", "ready", None), at
    assert site.board.faceoff_at is None and horns == []
    site.c.post("/api/preset", json={"key": "DEB_U15"})                             # an ordinary game has its planned start
    site.board.set_faceoff(start)
    assert site.board.faceoff_at == start


PLAYERS = {"home": [(7, "Testspieler Heim", "F"), (1, "Torwart Heim", "G")], "guest": [(9, "Testspielerin Gast", "D")]}


def send_players(relay, rev=1):
    relay.host_game_info({"t": "game-info", "rev": rev, "game": "cup-u13-g1", "rosters": 2,
                          **{s: {"name": n, "short": None, "bg": None, "ink": None, "logo": None}
                             for s, n in (("home", "ESV Türkheim"), ("guest", "EHC Nürnberg"))}},
                         [{"t": "roster", "rev": rev, "team": s, "part": 1, "parts": 1,
                           "players": [{"n": n, "name": name, "pos": pos} for n, name, pos in players]} for s, players in PLAYERS.items()])


def test_ac14_the_players_of_a_linked_scoresheet_show_in_a_cup_game_and_are_never_logged(paired, caplog):
    caplog.set_level("DEBUG")
    paired.relay.v2 = paired.relay.v3 = True
    paired.load("u13-g1")
    paired.pair("A")
    wait_for(lambda: paired.fields.relay("A").status()["state"] == "online", what="the link")
    send_players(paired.relay)
    wait_for(lambda: (paired.state()["ho_info"] or {}).get("players") == {"home": 2, "guest": 1}, what="both lineups")
    roster = {s: {(p["n"], p["name"]) for p in paired.c.get(f"/api/roster/{s}").json()["players"]} for s in PLAYERS}
    assert roster == {s: {(n, name) for n, name, _ in players} for s, players in PLAYERS.items()}
    then(paired, [("/api/pregame/begin", {}), ("/api/clock/start", None), ("/api/penalty/add", {"team": "guest", "number": 9, "minutes": 2})])
    pen = next(x for x in paired.c.get("/api/history").json()["rows"] if x["kind"] == "penalty")
    s = paired.state()
    assert (pen["n"], pen["name"], s["cup"]["slot"], s["preset"]) == (9, "Testspielerin Gast", "u13-g1", "CUP_1X20_RUN")
    names = [name for players in PLAYERS.values() for _, name, _ in players]
    kept = "".join(f.read_text() for f in (paired.tmp / "data").glob("cup*.json"))
    assert not [n for n in names if n in caplog.text or n in json.dumps(s, ensure_ascii=False) or n in kept]


def test_ac14_player_names_of_the_public_copy_are_not_taken(site, caplog):
    caplog.set_level("DEBUG")
    name = "Testspielerin Öffentlich"
    site.http.doc["doc"]["teams"][0]["players"] = [{"n": 9, "name": name}]
    site.http.live.update(rev=1, awards=[{"player": name}], fixtures=[final("u13-g1", 2, 1, scorers=[name])])
    v = site.c.post("/api/cup/refresh", json={}).json()
    s = site.load("u13-g2")
    kept = "".join(f.read_text() for f in (site.tmp / "data").rglob("*.json"))
    for where in (json.dumps([v, s], ensure_ascii=False), kept, json.dumps(json.loads((site.tmp / "data" / "cup-feed.json").read_text()), ensure_ascii=False), caplog.text):
        assert name not in where
    assert site.c.get("/api/roster/home").json()["players"] == []                   # without a link: no names, the game works
    site.play()


# ---- AC19 --------------------------------------------------------------------------------------------------------------
BLUE, YELLOW, WHITE = "#1d5bd6", "#f2c100", "#eef4f9"


def colors(site):
    return tuple(site.state()[side]["color"] for side in ("home", "guest"))


def test_ac19_tuerkheim_is_blue_at_home_and_yellow_away_and_the_opponent_yields(site):
    """Every game with ESV Türkheim, also a final with picked teams or by the results, a new crest, a restart and "Spiel fortsetzen"."""
    red, yellow = "#cf2115", "#d6c60a"                                              # the crests of EV Pfronten and EVM Moosburg
    for slot, picks, want in (
            ("u13-g1", {}, (BLUE, red)), ("u15-g3", {}, ("#7e2a25", YELLOW)), ("u20-g5", {}, (WHITE, YELLOW)),      # Moosburg is yellow too
            ("u20-g8", {"home": "u20-a2", "away": "u20-a1"}, (WHITE, YELLOW)), ("u20-g8", {"home": "u20-a1", "away": "u20-a2"}, (BLUE, yellow)),
            ("u15-g11", {"home": "u15-b3", "away": "u15-a1"}, (WHITE, YELLOW)),     # a crest without a colour
            ("u13-g4", {}, (red, WHITE))):                                          # without ESV Türkheim, two reds: the guest yields
        site.load(slot, **picks)
        assert colors(site) == want, slot
    plan = site.app.state.cup.feed.plan
    site.app.state.cup.feed.plan = cup.Plan(plan.doc, round_robin("u13", ["u13-2", "u13-1", "u13-3", "u13-4", "u13-5"], plan))
    s = site.load("u13-g12")
    assert (s["guest"]["name"], s["guest"]["color"]) == ("ESV Türkheim", YELLOW)
    crest = (cup.CRESTS / "celtics-logo.png").read_bytes()
    assert site.c.post("/api/team/guest/logo", files={"file": ("a.png", crest, "image/png")}).status_code == 200
    assert colors(site)[1] == YELLOW
    then(site, [("/api/pregame/begin", {}), ("/api/clock/start", None), ("/api/clock/stop", None), ("/api/clock", {"display": "07:30"})])
    site.engine.autosave(force=True)
    site.restart()
    assert colors(site)[1] == YELLOW
    assert site.c.post("/api/game/restore").json()["guest"]["color"] == YELLOW



def test_ac19_tuerkheim_is_known_by_its_teams_short_name_crest_and_aliases():
    """The rule does not hang on one spelling of the name: a team of the seed, the short name, the crest, a library alias."""
    from stadionuhr.clubcolors import game_colors
    from stadionuhr.eisplan.aliases import AliasTable
    library = AliasTable(extra=lambda: {"ESV Türkheim": {"abbr": "ESVT", "aliases": ["Celtics Türkheim"]}, "Celtics Kaufbeuren": ["KF Celtics"]})
    pfronten, red, green = {"name": "EV Pfronten", "id": "u13-5", "short": "EVP", "logo": "pfronten.png"}, "#cf2115", "#1f9d3a"
    for team in ({"name": "Celtics", "id": "u15-a1"}, {"name": "Celtics", "short": "ESVT"}, {"name": "Celtics", "logo": "celtics-logo.png"},
                 {"name": "Celtics Türkheim"}, "Tuerkheim", "ESV Türkheim"):
        assert game_colors({"home": team, "guest": pfronten}, {"home": green, "guest": red}, library) == {"home": BLUE, "guest": red}, team
        assert game_colors({"home": pfronten, "guest": team}, {"home": red, "guest": green}, library) == {"home": red, "guest": YELLOW}, team
    for team in ({"name": "Celtics"}, {"name": "KF Celtics", "short": "KFC"}, "EV Pfronten"):     # none of the marks: the crest's colour
        assert game_colors({"home": team, "guest": pfronten}, {"home": green, "guest": red}, library)["home"] == green, team


def test_ac19_a_refreshed_plan_with_another_spelling_keeps_the_colours(site):
    plan = site.app.state.cup.feed.plan
    doc = copy.deepcopy(plan.doc)
    for t in doc["teams"]:
        if t["name"] == "ESV Türkheim":
            t["name"] = "Celtics Türkheim e.V."
    site.app.state.cup.feed.plan = cup.Plan(doc, plan.results)
    s = site.load("u13-g1")
    assert (s["home"]["name"], s["home"]["color"]) == ("Celtics Türkheim e.V.", BLUE)
    s = site.load("u15-g3")
    assert (s["guest"]["name"], s["guest"]["color"]) == ("Celtics Türkheim e.V.", YELLOW)

@pytest.mark.parametrize("name", ["ESV Traunstein", "ESV Tegernsee", "ESV Turkestan"])
def test_ac19_initials_built_for_a_name_never_make_a_club_tuerkheim(site, name):
    """A refreshed plan without a short name: the board shows initials ("ESVT"), the colour rule never takes them for Türkheim's,
    also after a restart (the plan read again from the card). A short name the document gives, or an alias, still counts."""
    red, before = "#cf2115", site.load("u13-g4")
    assert colors(site) == (red, WHITE)                                             # Pfronten at home: two reds, the guest yields
    for t in site.http.doc["doc"]["teams"]:
        if t["id"] == "u13-5":
            t["name"] = name
            t.pop("shortName", None)
    site.http.doc["rev"] += 1
    assert site.c.post("/api/cup/refresh", json={}).status_code == 200
    s = site.load("u13-g4")
    assert (s["home"]["name"], s["home"]["short"]) == (name, "ESVT") and colors(site) == (red, WHITE), before["home"]
    site.restart()
    site.load("u13-g4")
    assert colors(site) == (red, WHITE)


def test_ac19_initials_on_the_board_do_not_count_when_the_scoresheet_sends_the_other_side(paired):
    for t in paired.http.doc["doc"]["teams"]:
        if t["id"] == "u13-5":
            t["name"] = "ESV Traunstein"
            t.pop("shortName", None)
    paired.http.doc["rev"] += 1
    assert paired.c.post("/api/cup/refresh", json={}).status_code == 200
    [hooks] = [f.__self__.hooks for f in paired.app.state.ho_relay.game_info_listeners]
    paired.load("u13-g4")
    assert paired.state()["home"]["short"] == "ESVT"
    hooks.apply_team("guest", "EHC Nürnberg", "EHCN", "#c00000")
    assert colors(paired)[0] != BLUE


def test_ac19_the_scoresheet_does_not_change_the_colours_of_tuerkheim(paired):
    [hooks] = [f.__self__.hooks for f in paired.app.state.ho_relay.game_info_listeners]
    paired.load("u20-g3")
    hooks.apply_team("home", "ECDC Memmingen", "ECDCM", "#f0c000"), hooks.apply_team("guest", "ESV Türkheim", "ESVT", "#c9bc30")
    assert colors(paired) == (WHITE, YELLOW)
    paired.c.post("/api/preset", json={"key": "DEB_U15"})                           # any other game: the same rule since #462
    hooks.apply_team("guest", "ESV Türkheim", "ESVT", "#c9bc30")
    assert colors(paired)[1] == YELLOW



def sheet_info(relay, rev, game, home, guest):
    """The scoresheet's game info as staging sent it first (hockey-online short names, no crests)."""
    relay.host_game_info({"t": "game-info", "rev": rev, "game": game, "rosters": 0,
                          **{s: {"name": n, "short": sh, "bg": bg, "ink": None, "logo": None} for s, (n, sh, bg) in (("home", home), ("guest", guest))}}, [])


def test_ac15_the_scoresheet_link_keeps_the_names_crests_and_colours_of_the_cup_game(paired):
    """Staging 2026-12-22: the first game info of the linked sheet set "ET"/"EP" and cleared both crests. In a cup game the clock's own
    names, short names, crests and Türkheim's colours stay (the other club takes the sheet's game colour, as before); an ordinary game
    takes the sheet's teams as before."""
    paired.relay.v2 = paired.relay.v3 = True
    paired.load("u13-g1")
    before, pictures = teams_of(paired.state()), crests(paired)
    assert all(pictures) and before["home"]["name"] == "ESV Türkheim"
    paired.pair("A")
    wait_for(lambda: paired.fields.relay("A").status()["state"] == "online", what="the link")
    [store] = [f.__self__ for f in paired.app.state.ho_relay.game_info_listeners]
    sheet_info(paired.relay, 1, "cup-u13-g1", ("ESV Türkheim", "ET", "#c9bc30"), ("EV Pfronten", "EP", "#c00000"))
    wait_for(lambda: all(store._d["applied"].values()), what="the game info applied")
    now = teams_of(paired.state())
    assert now["guest"].pop("color") == "#c00000" and before["guest"].pop("color")  # the other club's game colour of the sheet, as before
    assert now == before and crests(paired) == pictures
    paired.c.post("/api/preset", json={"key": "DEB_U15"})                           # any other game: the sheet's teams, as before
    sheet_info(paired.relay, 1, "ordinary-1", ("EV Pfronten", "EP", "#c00000"), ("ESV Türkheim", "ET", "#c9bc30"))
    wait_for(lambda: paired.state()["guest"]["short"] == "ET", what="the ordinary game takes the sheet's teams")
    s = paired.state()                                                              # Türkheim away is yellow there too (#462)
    assert (s["home"]["short"], s["guest"]["color"], crests(paired)) == ("EP", YELLOW, [None, None])


def test_ac15_the_scoresheet_fills_only_what_the_cup_game_lacks(paired):
    for t in paired.http.doc["doc"]["teams"]:
        if t["id"] == "u13-5":
            t.pop("logo", None)
    paired.http.doc["rev"] += 1
    assert paired.c.post("/api/cup/refresh", json={}).status_code == 200
    [hooks] = [f.__self__.hooks for f in paired.app.state.ho_relay.game_info_listeners]
    paired.load("u13-g1")
    own = crests(paired)
    assert own[0] and own[1] is None
    sheet = (cup.CRESTS / "celtics-logo.png").read_bytes()
    cid = hooks.store_crest(sheet)
    hooks.apply_crest("home", cid), hooks.apply_crest("guest", cid)              # the clock's crest stays, the missing one is filled
    hooks.clear_crest("home")
    assert crests(paired) == [own[0], sheet]


def test_ac2_504_a_sheet_crest_in_a_cup_game_never_changes_the_colours(paired):
    """The scoresheet of an ordinary game gave EV Pfronten no colour (its crest's colour would count there); then the cup game of the
    same two clubs is on the board: a crest the sheet sends for its side without one fills the crest, the colours stay (#394, #504)."""
    for t in paired.http.doc["doc"]["teams"]:
        if t["id"] == "u13-5":
            t.pop("logo", None)
    paired.http.doc["rev"] += 1
    assert paired.c.post("/api/cup/refresh", json={}).status_code == 200
    [hooks] = [f.__self__.hooks for f in paired.app.state.ho_relay.game_info_listeners]
    green = "#1f9d3a"
    assert paired.c.post("/api/team/guest", json={"name": "EV Pfronten", "color": green}).status_code == 200   # its library colour
    hooks.apply_team("home", "ESV Türkheim", "ET", None), hooks.apply_team("guest", "EV Pfronten", "EP", None)
    paired.load("u13-g1")
    before, own = colors(paired), crests(paired)
    assert paired.state()["guest"]["name"] == "EV Pfronten" and own[0] and own[1] is None and before[1] != green
    hooks.apply_team("guest", "EV Pfronten", "EP", None)                            # the cup game's sheet, without a colour
    assert colors(paired) == before
    logo = png(20, 20, lambda x, y: (31, 157, 58, 255), pad=300)
    hooks.apply_crest("home", hooks.store_crest(logo)), hooks.apply_crest("guest", hooks.store_crest(logo))
    assert crests(paired) == [own[0], logo] and colors(paired) == before

# ---- AC20 --------------------------------------------------------------------------------------------------------------
def ics(*events):
    rows = "".join(f"BEGIN:VEVENT\r\nUID:{i}@test\r\nDTSTART;TZID=Europe/Berlin:202612{day}T{start}00\r\nDTEND;TZID=Europe/Berlin:202612{day}T{end}00\r\n"
                   f"SUMMARY:{title}\r\nEND:VEVENT\r\n" for i, (day, start, end, title) in enumerate(events))
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//DE\r\n{rows}END:VCALENDAR\r\n".encode()


def test_ac20_the_eisplan_shows_the_games_of_the_cup_on_its_two_days(site):
    def day(d):
        return site.c.get("/api/eisplan", params={"date": f"2026-12-{d}"}).json()

    def slots(d):
        return [(s["start"], s["id"]) for div in site.view()["divisions"] if div["date"] == f"2026-12-{d}" for s in div["slots"]]

    def games(d):
        return [(e["start"][11:16], e["cup"]["slot"]) for e in day(d)["entries"] if e.get("cup")]
    # no feed address, no internet: every slot of the cup page is one row, in the order of the time
    site.http.error = HoError("offline", "")
    assert day(28)["configured"] is False and day(27)["entries"] == day(30)["entries"] == []
    for d, n in ((28, 20), (29, 23)):
        assert games(d) == sorted(slots(d)) and len(day(d)["entries"]) == n
    e = day(28)["entries"][0]
    assert {k: e[k] for k in ("title", "start", "end", "type", "age_class", "home", "away", "faceoff")} == {
        "title": "U13, Spiel 1", "start": "2026-12-28T08:00:00+01:00", "end": "2026-12-28T08:20:00+01:00", "type": "cup",
        "age_class": "U13", "home": "ESV Türkheim", "away": "EV Pfronten", "faceoff": None}
    u11 = day(29)["entries"][0]
    assert (u11["title"], u11["home"], [g["id"] for g in u11["cup"]["games"]]) == ("U11, Spiele 1, 2, 3", None, ["u11-g1", "u11-g2", "u11-g3"])
    # with a feed, fresh or stale: its other entries stay, the placeholder and the cup's own classes are not there a second time
    feed = site.app.state.eisplan
    now = dt.datetime(2026, 12, 28, 7, tzinfo=TZ).timestamp()
    feed.clock, feed.fetcher = (lambda: now), Feed(ics(
        (28, "0600", "0700", "Aufbau Celtics Cup"), (28, "0730", "2100", "Celtics Cup"), (28, "1500", "2100", "U20 Turnier"),
        (28, "1200", "1300", "Eisdisco"), (28, "2115", "2230", "Spieltermin Hobby Cup"), (29, "2030", "2200", "Eisdisco"), (30, "1700", "1800", "U13 Training")))
    feed.set_url(EISPLAN_URL)
    assert feed.refresh()
    for later in (0, 3 * 86400):
        now += later
        assert day(28)["stale"] is bool(later) and (games(28), games(29)) == (sorted(slots(28)), sorted(slots(29)))
        assert [(e["title"], e["mode"]) for e in day(28)["entries"] if not e.get("cup")] == [
            ("Aufbau Celtics Cup", None), ("Eisdisco", None), ("Spieltermin Hobby Cup", "HOBBY_2X30")]
        assert [e["title"] for e in day(29)["entries"] if not e.get("cup")] == ["Eisdisco"]
        assert [e["title"] for e in day(30)["entries"]] == ["U13 Training"]
    # the finals get their teams with the results
    final_row = [e for e in day(28)["entries"] if e.get("cup", {}).get("slot") == "u13-g12"][0]
    assert (final_row["title"], final_row["home"], final_row["cup"]["games"][0]["home"]["source"]["de"]) == ("U13, Spiel 12, Finale", None, "1. der Tabelle")
    plan = site.app.state.cup.feed.plan
    site.app.state.cup.feed.plan = cup.Plan(plan.doc, round_robin("u13", ["u13-1", "u13-2", "u13-3", "u13-4", "u13-5"], plan))
    assert [e["home"] for e in day(28)["entries"] if e.get("cup", {}).get("slot") == "u13-g12"] == ["ESV Türkheim"]
    # the way of an ordinary entry to the board (a mode, a planned start with its warm-up) is closed for a game of the cup
    r = site.c.post("/api/eisplan/adopt", json={"date": "2026-12-28", "start": e["start"], "title": e["title"]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "cup_game"
    assert site.board.preset.key != "HOBBY_2X30" and site.board.faceoff_at is None
    # what is time only is not offered to a scoresheet, whatever asks (the pregame page, the 10 s tick, a tap)
    # (a game of U13, U15 or U20 connects by its fixture, AC15: the league offers stay quiet, their post would withdraw it)
    offers = site.app.state.ho_offers.a
    site.load("u13-g1")
    assert not offers._allowed_now() and site.app.state.cup_offers.loaded()
    site.load("u11-g1")
    assert not offers._allowed_now() and not site.app.state.cup_offers.loaded()
    site.load("u13-g2")
    assert site.c.post("/api/preset", json={"key": "DEB_U13"}).status_code == 200     # another game: the league offers again
    assert offers._allowed_now() and not site.app.state.cup_offers.loaded()


# ---- AC10 --------------------------------------------------------------------------------------------------------------
def test_ac10_nothing_changes_without_the_cup_pages(site, tmp_path):
    assert "cup" not in site.c.get("/api/state").json()
    assert not [p["key"] for p in site.c.get("/api/presets").json() if p["key"].startswith("CUP_")]
    site.c.post("/api/preset", json={"key": "DEB_U13"})
    assert "cup" not in site.c.get("/api/state").json() and site.http.calls == []
    assert not list((site.tmp / "data").glob("cup*"))
    site.load("u13-g1")
    site.c.post("/api/reset")                                                       # "Neues Spiel" ends the cup game
    assert "cup" not in site.c.get("/api/state").json()


def test_ac10_a_cup_game_survives_a_restart_and_stays_out_of_the_config(site):
    site.load("u13-g1")
    site.play()
    site.c.post("/api/clock/stop")
    site.stop(), site.start()
    s = site.c.post("/api/game/restore").json()
    assert (s["home"]["score"], s["cup"]["slot"], site.board.preset.key) == (1, "u13-g1", "CUP_1X20_RUN")
    assert "cup" not in json.loads((site.tmp / "data" / "config.json").read_text())


def test_cup_routes_are_not_for_strangers(site):
    c = TestClient(site.app, client=TRAINER)
    assert c.get("/api/cup").status_code in (401, 403)
    assert c.post("/api/cup/load", json={"slot": "u13-g1"}).status_code in (401, 403)
    assert site.c.post("/api/cup/load", json={"slot": "u13-g1"}, headers={"Origin": "https://example.org"}).status_code == 403
