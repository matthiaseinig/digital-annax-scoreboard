"""#416: a goal or a penalty entered while another device saves a team never hangs the server. The order of the two locks is
the team library first, then the board, everywhere: saving a team holds the library and goes for the board, so nobody may wait
for the library with the board locked.

- AC1, AC2: the two threads step by step, on the real routes. The team save stands at the board, with the library in its hand,
  until the other request asks for the library (or is done without it).
- AC3: every route that can reach the board is called with named teams in one-game colours, where the answer and the end of a
  game read the library; tests/lock_order.py writes down who asks for it in the wrong order. A new route without a call here
  fails the test. The same watch runs in every other test (conftest.py), for the branches and threads this one does not reach."""
import contextvars
import functools
import sys
import sysconfig
import threading
import time
import types

import pytest
from eisplan_fakes import SAMPLE, URL, Clock, Feed
from guard_answer import OperatorClient as TestClient
from hd_fakes import Net, envelope, red_on_white
from hd_fakes import STANDINGS as HD_STANDINGS
from ho_fakes import PUBLIC_ID, FakeHo, snapshot
from sound_fakes import make_service
from starlette.routing import Mount

from stadionuhr import teams
from stadionuhr.engine import Engine
from stadionuhr.ho.client import HoError
from stadionuhr.hdindex import Resp
from stadionuhr.server import create_app
from stadionuhr.state import Scoreboard
from stadionuhr.transport import MockTransport
from stadionuhr.wallclock import WallClock

LIMIT = 5.0                    # s: so long a thread waits for the other one before it counts as stuck
LOCAL, PHONE = ("127.0.0.1", 5000), ("192.168.1.60", 4000)
HOME, GUEST = "EV Nordstadt", "EC Südhafen"


def offline(_url, _headers, _max_bytes):
    """The two public Celtics Cup files: no test asks the network."""
    raise HoError("offline", "no network in a test")


class Site:
    """One server on an empty data folder, an admin at the panel and a paired trainer phone."""

    def __init__(self, tmp_path, monkeypatch):
        monkeypatch.setattr("stadionuhr.eisplan.service.fetch", Feed(SAMPLE))
        monkeypatch.setattr("stadionuhr.eisplan.service._now", Clock())
        made, real = [], teams.TeamLibrary.__init__

        def init(library, *a, **k):
            real(library, *a, **k)
            made.append(library)
        monkeypatch.setattr(teams.TeamLibrary, "__init__", init)
        ho = FakeHo()
        ho.live[PUBLIC_ID] = snapshot()
        self.engine = Engine(MockTransport(), Scoreboard(), auto_send=False, autosave_interval_s=0.0,
                             wallclock=WallClock(synced=lambda: True, ttl=0))
        self.board = self.engine.board
        self.app = create_app(self.engine, tmp_path / "captures", data_dir=tmp_path / "data", sound=make_service(tmp_path / "snd"),
                              cup_http=offline, ho_http=ho, crest_fetch=lambda _url: red_on_white(), hd_key="k",
                              hd_http=Net({"/Standings?": envelope(HD_STANDINGS), ".png": Resp(200, None, red_on_white())}))
        self.library = made[-1]
        self.c = TestClient(self.app, client=LOCAL)

    def __enter__(self):
        self.c.__enter__()
        self.ok("POST", "/api/admin/unlock", {"pin": "0000"})
        self.named()
        return self

    def __exit__(self, *exc):
        self.c.__exit__(*exc)

    def ask(self, method, path, body=None, **kw):
        return self.c.request(method, path, **({"json": body} if body is not None else {}), **kw)

    def ok(self, method, path, body=None, **kw):
        r = self.ask(method, path, body, **kw)
        assert r.status_code == 200, f"{method} {path}: {r.status_code} {r.text[:300]}"
        return r.json() if "json" in r.headers.get("content-type", "") else r

    def post(self, path, body=None):
        return self.ok("POST", path, body if body is not None else {})

    def named(self):
        """Both teams in a colour only for this game: the state reads their clubs, and the end of the game does too."""
        for side, name, color in (("home", HOME, "#123456"), ("guest", GUEST, "#654321")):
            self.post(f"/api/team/{side}", {"name": name})
            self.post(f"/api/team/{side}", {"color": color, "jersey": "custom"})

    def trainer(self) -> TestClient:
        phone = TestClient(self.app, client=PHONE)
        token = self.post("/api/trainer/pairing")["url"].rsplit("/t/", 1)[1]
        assert phone.get(f"/t/{token}", follow_redirects=False).status_code == 303
        return phone


@pytest.fixture
def site(tmp_path, monkeypatch):
    with Site(tmp_path, monkeypatch) as s:
        yield s


# ---- AC1, AC2: two threads, step by step ----------------------------------------------------------------------------------
SAVED = "#00ff00"
other_device = contextvars.ContextVar("other_device", default=False)     # goes with a request into the thread of its route


def while_a_team_is_saved(s, monkeypatch, call) -> dict:
    """One device saves a team (POST /api/team/home with the colour SAVED), another one does ``call`` at the same time. The
    save holds the library and stands at the board until ``call`` asks for the library or is done; only then it goes for the
    board. A board that stays locked ends the save with an error after LIMIT, so a wrong order fails here instead of hanging
    the test. Returns ``answer`` (of the call), ``save`` (its status), ``board`` (the save got it) and ``score`` (the home
    score the save found there)."""
    at_the_board, go_on, seen = threading.Event(), threading.Event(), {}
    real = s.board.set_team_color

    def set_team_color(side, color):
        if color == SAVED:
            at_the_board.set()
            go_on.wait(LIMIT)
            seen["board"] = s.board.lock.acquire(timeout=LIMIT)
            if not seen["board"]:
                raise RuntimeError("the board stays locked")
            seen["score"] = s.board.home.score
            s.board.lock.release()
        return real(side, color)

    def wanted():
        if other_device.get():
            go_on.set()
    # the engine loop publishes the state on the event loop: waiting for the library there, it would hold up the other request
    # for as long as this save is made to wait
    monkeypatch.setattr(s.engine, "_publish_state", lambda: None)
    monkeypatch.setattr(s.board, "set_team_color", set_team_color)
    monkeypatch.setattr(s.library._lock, "before", wanted)

    def save():
        try:
            seen["save"] = s.ask("POST", "/api/team/home", {"color": SAVED}).status_code
        except RuntimeError as e:
            seen["save"] = str(e)

    def other():
        assert at_the_board.wait(LIMIT)
        other_device.set(True)
        try:
            seen["answer"] = call()
        finally:
            go_on.set()
    threads = [threading.Thread(target=f, daemon=True) for f in (save, other)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(4 * LIMIT)
    assert not any(t.is_alive() for t in threads), "a thread is stuck"
    return seen


TAPS = {
    "goal": ("/api/score", {"team": "home", "delta": 1}),
    "score": ("/api/score", {"team": "home", "value": 1}),
    "penalty": ("/api/penalty/add", {"team": "home", "number": 17, "minutes": 2}),
}


@pytest.mark.parametrize("tap", TAPS)
def test_416_ac1_a_goal_and_a_penalty_tapped_while_a_team_is_saved_both_answer(site, monkeypatch, tap):
    game(site)
    path, body = TAPS[tap]
    seen = while_a_team_is_saved(site, monkeypatch, lambda: site.ask("POST", path, body))
    assert seen["board"], f"{path} holds the board while it waits for the team library"
    assert seen["save"] == 200 and seen["answer"].status_code == 200
    s = seen["answer"].json()
    if tap == "penalty":
        assert [p["number"] for p in s["home"]["penalties"] if p and p["number"]] == [17]
    else:
        assert s["home"]["score"] == 1 and bool(s.get("goal_id")) is (tap == "goal")
        assert seen["score"] == 1, "the goal is on the board at once, only its answer waits for the save"
    assert s["home"]["name"] == HOME and s["home"]["club_id"]


def test_416_ac2_the_relays_team_data_while_a_team_is_saved(site, monkeypatch):
    """hockey-online's game info puts a team on the board (stadionuhr/horelay/gameinfo.py calls the hook on its own thread)."""
    game(site)
    [info] = [f.__self__ for f in site.app.state.ho_relay.game_info_listeners]
    seen = while_a_team_is_saved(site, monkeypatch, lambda: info.hooks.apply_team("guest", GUEST, "ECS", "#0000aa"))
    assert seen["board"], "apply_team holds the board while it waits for the team library"
    assert seen["save"] == 200
    guest = site.ok("GET", "/api/state")["guest"]
    assert (guest["name"], guest["short"], guest["color"], guest["jersey"]) == (GUEST, "ECS", "#0000aa", "custom")


@pytest.mark.parametrize("kind", ["training", "free", "figure"])
def test_416_ac2_a_trainer_phone_leaves_a_mode_while_a_team_is_saved(site, monkeypatch, kind):
    pregame(site)
    phone = site.trainer()
    assert phone.post("/api/disco", json={"active": True, "kind": kind}).status_code == 200
    site.named()
    seen = while_a_team_is_saved(site, monkeypatch, lambda: phone.post("/api/disco", json={"active": False}))
    assert seen["board"], "leaving the mode holds the board while it waits for the team library"
    assert seen["save"] == 200 and seen["answer"].status_code == 200
    s = site.ok("GET", "/api/state")
    assert s["disco"]["active"] is False and s["guest"]["jersey"] == "home"       # the one-game colour ended with the mode


class StandsAt:
    """A context manager that calls ``moment`` right after ``inner`` was entered."""

    def __init__(self, inner, moment):
        self.inner, self.moment = inner, moment

    def __enter__(self):
        out = self.inner.__enter__()
        self.moment()
        return out

    def __exit__(self, *exc):
        return self.inner.__exit__(*exc)


def test_416_a_cup_game_loads_while_a_team_is_saved_and_a_goal_is_entered(site, monkeypatch):
    """Three devices (#394): while a load is about to take the library and the board, a team save has the library and stands at the
    board, and a goal comes in. All three answer; the cup game is on the board."""
    game(site)
    site.c.answers = False
    ask = site.ask("POST", "/api/cup/load", {"slot": "u13-g1"})
    assert ask.status_code == 409 and ask.json()["detail"]["code"] == "game_begun"
    body = {"slot": "u13-g1", "confirm": ask.json()["detail"]["confirm"]}
    at_the_board, go_on, seen, threads = threading.Event(), threading.Event(), {}, []
    real, saving = site.board.set_team_color, site.engine.saving

    def set_team_color(side, color):
        if color == SAVED:
            at_the_board.set()
            go_on.wait(LIMIT)                                     # until the load asks for the library
            seen["board"] = site.board.lock.acquire(timeout=LIMIT)
            if not seen["board"]:
                raise RuntimeError("the board stays locked")
            site.board.lock.release()
        return real(side, color)

    def run(name, path, payload):
        def call():
            other_device.set(name == "load")
            try:
                seen[name] = site.ask("POST", path, payload).status_code
            except RuntimeError as e:
                seen[name] = str(e)
            finally:
                if name == "load":
                    go_on.set()
        t = threading.Thread(target=call, name=name, daemon=True)
        threads.append(t)
        t.start()

    def the_others():
        """The save has the library; the goal is on its way. Then the load goes on."""
        go_on.clear()                                             # (the load has asked for the library before)
        run("save", "/api/team/home", {"color": SAVED})
        assert at_the_board.wait(LIMIT)
        run("goal", "/api/score", {"team": "home", "delta": 1})
        while site.board.home.score == 0 and threads[-1].is_alive():
            time.sleep(0.005)                                     # the goal is on the board at once, only its answer waits
    monkeypatch.setattr(site.engine, "_publish_state", lambda: None)      # see while_a_team_is_saved
    monkeypatch.setattr(site.board, "set_team_color", set_team_color)
    monkeypatch.setattr(site.library._lock, "before", lambda: go_on.set() if other_device.get() else None)

    def the_load_begins():
        return StandsAt(saving(), the_others) if other_device.get() and not threads[1:] else saving()
    monkeypatch.setattr(site.engine, "saving", the_load_begins)
    run("load", "/api/cup/load", body)
    for t in threads:                              # (the load starts the other two, they are in the list when it is done)
        t.join(4 * LIMIT)
    assert not [t.name for t in threads if t.is_alive()], "a thread is stuck"
    assert seen["board"], "the load holds the board while it waits for the team library"
    assert (seen["save"], seen["goal"], seen["load"]) == (200, 200, 200)
    s = site.ok("GET", "/api/state")
    assert (s["cup"]["slot"], s["home"]["score"]) == ("u13-g1", 0)           # the goal went to the old game


# ---- the moments a route is called in ----------------------------------------------------------------------------------
def pregame(s):
    if s.board.lock.acquire(timeout=LIMIT):       # (a board that stays locked fails here instead of hanging the test)
        s.board.lock.release()
    s.post("/api/god/stop")
    s.post("/api/system/line-test/stop")
    s.post("/api/reset")
    s.named()


def game(s):
    pregame(s)
    s.post("/api/pregame/begin", {"override": True})
    s.post("/api/clock/start")
    s.post("/api/clock/stop")


def scored(s):
    game(s)
    s.goal = s.post("/api/score", {"team": "home", "delta": 1})["goal_id"]


def penalized(s):
    game(s)
    s.post("/api/penalty/add", {"team": "home", "number": 7, "minutes": 2, "misconduct": True})
    s.post("/api/penalty/add", {"team": "home", "number": 9, "minutes": 10})


def released(s):
    """A goal against two penalties ended one of them."""
    game(s)
    s.post("/api/penalty/add", {"team": "home", "number": 7, "minutes": 2})
    s.post("/api/score", {"team": "guest", "delta": 1})


def timeout(s):
    game(s)
    s.post("/api/timeout", {"team": "home"})


def final(s):
    scored(s)
    s.post("/api/period", {"value": s.board.periods})
    s.post("/api/period/end")
    assert s.board.phase == "final"


def tied(s):
    game(s)
    s.post("/api/period", {"value": s.board.periods})
    s.post("/api/period/end")


def shootout(s):
    tied(s)
    s.post("/api/game/shootout")


def attempted(s):
    shootout(s)
    s.post("/api/shootout/attempt", {"team": "home", "scored": True})


def stored(s):
    """A game of before waits for "Spiel fortsetzen", the board is fresh."""
    scored(s)
    s.engine.autosave(force=True)
    s.post("/api/reset")
    s.named()


def practice(s):
    pregame(s)
    s.post("/api/practice/start")
    s.named()


def disco(s):
    pregame(s)
    s.post("/api/disco", {"active": True, "kind": "free"})
    s.named()


def god(s):
    pregame(s)
    s.post("/api/god/play", {"animation_id": s.ok("GET", "/api/god")["animations"][0]["id"]})


def muted(s):
    pregame(s)
    s.post("/api/ho/board-mute", {"on": True})


def linked(s):
    pregame(s)
    s.post("/api/ho/game", {"ref": PUBLIC_ID})


def test_mode(s):
    pregame(s)
    s.post("/api/test/enter")


test_mode.__test__ = False


# ---- AC3: one call or more for every route that can reach the board -------------------------------------------------------
def _eisplan(s):
    pregame(s)
    s.post("/api/eisplan/config", {"url": URL})
    assert s.app.state.eisplan.refresh() is True
    day = "2026-11-28"
    e = next(e for e in s.ok("GET", "/api/eisplan", params={"date": day})["entries"] if e["type"] == "game")
    s.post("/api/eisplan/adopt", {"date": day, "start": e["start"], "title": e["title"]})


def _history(what, body):
    def call(s):
        scored(s)
        s.post(f"/api/history/{s.goal}/{what}", body)
    return call


def _scorer(s):
    scored(s)
    s.post("/api/goal/scorer", {"goal_id": s.goal, "scorer": 12})


def _club(s):
    return s.ok("GET", "/api/state")["home"]["club_id"]


def _upload(s):
    s.ok("POST", "/api/team/home/logo", files={"file": ("logo.png", red_on_white(), "image/png")})


def _crest_pick(s):
    _upload(s)
    s.post("/api/team/guest/logo/library", {"id": s.ok("GET", "/api/crests")[0]["id"]})


def _hd(s):
    pregame(s)
    s.ok("GET", "/api/hd/leagues/21354")
    s.post("/api/team/home/hd/11")


def _discard(s):
    stored(s)
    s.ok("DELETE", "/api/game/saved", {"id": s.ok("GET", "/api/game/saved")["id"], "live": False})


def _discard_live(s):
    scored(s)
    s.engine.autosave(force=True)
    s.ok("DELETE", "/api/game/saved", {"id": s.ok("GET", "/api/game/saved")["id"], "live": True})


def _ws(s):
    pregame(s)
    with s.c.websocket_connect("/ws") as ws:
        assert ws.receive_json()


def _trainer(kind, active):
    def call(s):
        pregame(s)
        phone = s.trainer()
        if not active:
            assert phone.post("/api/disco", json={"active": True, "kind": kind}).status_code == 200
            s.named()
        r = phone.post("/api/disco", json={"active": active, "kind": kind})
        assert r.status_code == 200, r.text
    return call


def _trainer_training(s):
    pregame(s)
    r = s.trainer().post("/api/trainer/training", json={})
    assert r.status_code == 200, r.text


def _field_from_ho(s):
    linked(s)
    s.post(f"/api/teams/{_club(s)}/field-from-ho", {"field": "short"})


def _clash(s):
    """Both in the same home colour, the guest's club has another one."""
    pregame(s)
    for side, club in (("home", _club(s)), ("guest", s.ok("GET", "/api/state")["guest"]["club_id"])):
        s.ok("PATCH", f"/api/teams/{club}", {"color_home": "#aa0000", "color_away": "#00aa00"})
        s.post(f"/api/team/{side}", {"jersey": "home"})
    assert s.post("/api/teams/clash/switch")["guest"]["jersey"] == "away"


def _cup(slot, when, **kw):
    """Loads a cup game in the moment ``when``; what it would end is confirmed."""
    def call(s):
        when(s)
        body = {"slot": slot, **kw}
        r = s.ask("POST", "/api/cup/load", body)
        if r.status_code == 409 and r.json()["detail"]["code"] == "test_running":
            s.post("/api/ho/test/end")
            r = s.ask("POST", "/api/cup/load", body)
        if r.status_code == 409:
            r = s.ask("POST", "/api/cup/load", {**body, "confirm": r.json()["detail"]["confirm"]})
        assert r.status_code == 200 and r.json()["cup"]["slot"] == slot, r.text[:300]
    return call


def cup_game(s):
    _cup("u13-g1", pregame)(s)


def _cup_call(when):
    """"Nein" to a call of the tournament console (#394 AC21): one the clock holds (this site has no hockey-online), and one gone."""
    def call(s):
        when(s)
        offers = s.app.state.cup_offers
        cid = f"c2084example{len(offers._call_done):010d}"
        offers._call_rows = [{"id": cid, "club": "esvt", "slug": "celticscup2026", "fixture_id": "u13-g3",
                              "division": "u13", "no": 3, "home": "u13-2", "away": "u13-1", "until": offers.mono() + 600}]
        offers._calls_ok = offers.mono()
        to("POST", "/api/cup/call", {"id": cid, "answer": "declined"}, lambda _s: None)(s)
        to("POST", "/api/cup/call", {"id": cid, "answer": "declined"}, lambda _s: None, status=404)(s)
    return call


def u11_game(s):
    _cup("u11-g1", pregame)(s)
    s.post("/api/pregame/begin")
    s.post("/api/clock/start")


def _u11(what, status, **body):
    """The scores and the results of the U11 (#476) with its game running; this site is not enrolled at hockey-online."""
    return to("POST", f"/api/cup/results/{what}", {"game": "u11-g1", **body}, u11_game, status=status)


def _cup_undone(s):
    """What takes a cup game back: "Spiel abbrechen", the end taken back, "Neues Spiel", "Spiel fortsetzen", a practice before it."""
    for path in ("/api/game/abort", "/api/reset"):
        cup_game(s)
        s.post("/api/pregame/begin")
        s.post("/api/clock/start")
        s.post("/api/period/end")
        s.post("/api/period/undo-end")
        s.engine.autosave(force=True)
        s.post(path)
    s.post("/api/practice/start")
    assert s.post("/api/game/restore")["cup"]["slot"] == "u13-g1"


def _archive(method, tail="", when=None):
    """A route of the kept cup games (#394 AC22): a cup game with a goal, kept by a pass of the archive made here, then the call;
    ``when`` the moment of the call (the game still on the board by default). ``tail`` follows the game's key."""
    def call(s):
        cup_game(s)
        s.post("/api/pregame/begin")
        s.post("/api/score", {**T, "delta": 1})
        key = f"u13-g1-{s.app.state.journal.on_board()}"
        s.app.state.cup.archive.tick()
        if when is not None:
            when(s)
        s.ok(method, "/api/cup/archive" + ("" if tail is None else f"/{key}{tail}"))
    return call


def _cup_reset(when):
    """#549 AC7: a cup game played with a goal and kept by a pass of the archive, then reset in the moment ``when``."""
    def call(s):
        cup_game(s)
        s.post("/api/pregame/begin")
        s.post("/api/score", {**T, "delta": 1})
        s.app.state.cup.archive.tick()
        when(s)
        s.post("/api/cup/reset", {"slot": "u13-g1"})
    return call


def _restore(s):
    pregame(s)
    backup = s.ok("GET", "/api/backup").content
    r = s.c.post("/api/restore", files={"file": ("backup.zip", backup, "application/zip")}, data={"confirm": "true"})
    assert r.status_code != 500, r.text


def to(method, path, body=None, when=pregame, status=200):
    """One call in the moment ``when``. ``status``: the answer, when it is no 200."""
    def call(s):
        when(s)
        r = s.ask(method, path, body if body is not None or method != "POST" else {})
        assert r.status_code == status, f"{method} {path}: {r.status_code} {r.text[:300]}"
    return call


def every(method, path, *bodies, when=pregame):
    return [to(method, path, b, when) for b in bodies]


T = {"team": "home"}
CALLS: dict[str, list] = {
    "GET /api/state": [to("GET", "/api/state", when=game)],
    "GET /api/admin/state": [to("GET", "/api/admin/state", when=game)],
    "GET /api/config": [to("GET", "/api/config")],
    "POST /api/config": every("POST", "/api/config", {"language": "de"}, {"idle_clock": True}, {"tx_enabled": True},
                              {"postgame_clock_delay_s": 60}, {"last_minute_interval_ms": 100}),
    "GET /api/journal": [to("GET", "/api/journal", when=scored)],
    "GET /api/frames": [to("GET", "/api/frames")],
    "GET /api/effects": [to("GET", "/api/effects")],
    "GET /api/game/saved": [to("GET", "/api/game/saved", when=w) for w in (pregame, stored)],
    "- /ws": [_ws],
    # the game
    "POST /api/score": every("POST", "/api/score", {**T, "delta": 1}, {**T, "delta": -1}, {**T, "value": 3}, when=scored),
    "POST /api/penalty/add": every("POST", "/api/penalty/add", {**T, "number": 7, "minutes": 2}, {**T, "number": 9, "minutes": 10},
                                   {**T, "minutes": 2, "double": True}, when=game),
    "POST /api/penalty": [to("POST", "/api/penalty", {**T, "slot": 0, "minutes": 2, "number": 4}, game)],
    "POST /api/penalty/clear": every("POST", "/api/penalty/clear", T, {**T, "slot": 0}, when=penalized),
    "POST /api/penalty/edit": [to("POST", "/api/penalty/edit", {**T, "slot": 0, "remaining": "1:00"}, penalized)],
    "POST /api/penalty/undo-release": [to("POST", "/api/penalty/undo-release", when=released)],
    "POST /api/penalty/auto-release": [to("POST", "/api/penalty/auto-release", {"on": True}, game)],
    "POST /api/misconduct/edit": [to("POST", "/api/misconduct/edit", {**T, "row": 0, "number": 3, "set_number": True}, penalized)],
    "POST /api/misconduct/clear": [to("POST", "/api/misconduct/clear", {**T, "row": 0}, penalized)],
    "POST /api/tenmin": [to("POST", "/api/tenmin", {**T, "on": True}, game)],
    "POST /api/timeout": [to("POST", "/api/timeout", T, game)],
    "POST /api/timeout/cancel": [to("POST", "/api/timeout/cancel", when=timeout)],
    "POST /api/timeout/undo": [to("POST", "/api/timeout/undo", T, timeout)],
    "POST /api/goalie": [to("POST", "/api/goalie", {**T, "action": "empty"}, game)],
    "POST /api/goal/scorer": [_scorer],
    "GET /api/history": [to("GET", "/api/history", when=scored)],
    "POST /api/history/{entry_id}/correct": [_history("correct", {"delta": -1})],
    "POST /api/history/{entry_id}/delete": [_history("delete", {})],
    "POST /api/clock": every("POST", "/api/clock", {"display": "10:00"}, {"seconds": 30}, when=game),
    "POST /api/clock/start": [to("POST", "/api/clock/start", when=game)],
    "POST /api/clock/stop": [to("POST", "/api/clock/stop", when=game)],
    "POST /api/clock/toggle": [to("POST", "/api/clock/toggle", when=game)],
    "POST /api/period": [to("POST", "/api/period", {"value": 2}, game)],
    "POST /api/period/next": [to("POST", "/api/period/next", when=game)],
    "POST /api/period/end": [to("POST", "/api/period/end", when=game)],
    "POST /api/period/undo-end": every("POST", "/api/period/undo-end", {}, {"seconds": 30}, when=final),
    "POST /api/intermission": [to("POST", "/api/intermission", {"minutes": 5}, game)],
    "POST /api/game/overtime": [to("POST", "/api/game/overtime", when=tied)],
    "POST /api/game/shootout": [to("POST", "/api/game/shootout", when=tied)],
    "POST /api/shootout/attempt": [to("POST", "/api/shootout/attempt", {**T, "scored": True}, shootout)],
    "POST /api/shootout/undo": [to("POST", "/api/shootout/undo", when=attempted)],
    "POST /api/shootout/finish": [to("POST", "/api/shootout/finish", {"winner": "home"}, attempted)],
    "POST /api/settings": [to("POST", "/api/settings", {"periods": 3, "period_minutes": 20}, game)],
    "POST /api/horns": [to("POST", "/api/horns", {"period_end": True}, game)],
    "POST /api/horn": [to("POST", "/api/horn", {"pattern": "short"}, game)],
    "POST /api/horn/hold": [to("POST", "/api/horn/hold", {"id": "a", "on": on}, game) for on in (True, False)],
    # begin and end of a game
    "POST /api/pregame": every("POST", "/api/pregame", {"mode": "countdown", "minutes": 5}, {"mode": "clock"}),
    "POST /api/pregame/start": [to("POST", "/api/pregame/start")],
    "POST /api/pregame/pause": [to("POST", "/api/pregame/pause")],
    "POST /api/pregame/reset": [to("POST", "/api/pregame/reset")],
    "POST /api/pregame/begin": [to("POST", "/api/pregame/begin")],
    "POST /api/pregame/back": [lambda s: (pregame(s), s.post("/api/pregame/begin"), s.post("/api/pregame/back"))],
    "POST /api/pregame/entrance": [to("POST", "/api/pregame/entrance")],
    "POST /api/pregame/entrance/stop": [to("POST", "/api/pregame/entrance/stop")],
    "POST /api/prestart": [lambda s: (pregame(s), s.post("/api/pregame/begin"), s.post("/api/prestart", {"time": True}))],
    "POST /api/postgame/clock": [to("POST", "/api/postgame/clock", when=lambda s: (shootout(s), s.post("/api/game/end")))],
    "POST /api/game/end": [to("POST", "/api/game/end", when=w) for w in (game, practice)],
    "POST /api/game/abort": [to("POST", "/api/game/abort", when=game),
                             lambda s: (practice(s), s.post("/api/pregame/begin"), s.post("/api/clock/start"), s.post("/api/game/abort"))],
    "POST /api/game/restore": [to("POST", "/api/game/restore", when=stored),
                               lambda s: (stored(s), s.post("/api/practice/start"), s.named(), s.post("/api/game/restore"))],
    "DELETE /api/game/saved": [_discard, _discard_live],
    "POST /api/reset": [to("POST", "/api/reset", when=w) for w in (game, final, practice, disco, god, linked)],
    "POST /api/practice/start": [to("POST", "/api/practice/start", when=w) for w in (pregame, practice, linked)],
    "POST /api/ho/test/end": [to("POST", "/api/ho/test/end", when=practice)],
    "POST /api/ho/board-mute": [to("POST", "/api/ho/board-mute", {"on": on}, muted) for on in (True, False)],
    "POST /api/preset": [to("POST", "/api/preset", {"key": "DEB_SENIOR"}, w) for w in (pregame, game, practice, disco)]
                        + [to("POST", "/api/preset", {"key": "DEB_U20", "keep": True}),
                           to("POST", "/api/preset", {"key": "DEB_U20", "midgame": True}, game)],
    "POST /api/disco": [to("POST", "/api/disco", {"active": True, "kind": "free"}, w) for w in (pregame, game, practice, disco)]
                       + [to("POST", "/api/disco", {"active": False}, disco)]
                       + [_trainer(kind, active) for kind in ("training", "free", "figure") for active in (True, False)],
    "POST /api/trainer/training": [_trainer_training],
    "GET /api/mode-memory": [to("GET", "/api/mode-memory", when=disco)],
    "PUT /api/mode-memory": [to("PUT", "/api/mode-memory", {"playlist": "p1"}, disco)],
    "POST /api/eisplan/adopt": [_eisplan],
    # the Celtics Cup pages
    "GET /api/cup": [to("GET", "/api/cup", when=w) for w in (pregame, cup_game)],
    "POST /api/cup/refresh": [to("POST", "/api/cup/refresh", when=w) for w in (pregame, cup_game)],
    "POST /api/cup/load": [_cup(slot, w) for slot, w in (("u13-g1", pregame), ("u13-g2", game), ("u13-g3", final), ("u13-g4", practice),
                                                         ("u13-g5", disco), ("u13-g6", god), ("u13-g7", stored), ("u13-g8", linked),
                                                         ("u11-g1", pregame), ("u13-g2", cup_game))]
                          + [_cup_undone],
    "POST /api/cup/clock": [to("POST", "/api/cup/clock", {"division": "u13", "clock": c}, cup_game) for c in ("running", "stop")],
    "POST /api/cup/settings": [to("POST", "/api/cup/settings", {"hidden": h}) for h in (True, False)],
    "POST /api/cup/call": [_cup_call(w) for w in (pregame, cup_game)],
    "POST /api/cup/connect": [to("POST", "/api/cup/connect", {"slot": slot}, w) for slot, w in (("u13-g1", cup_game), ("u13-g2", pregame),
                                                                                                 (None, cup_game))],
    "POST /api/cup/connect-all": [to("POST", "/api/cup/connect-all", {"on": on}, w) for on, w in ((True, cup_game), (True, pregame),
                                                                                                 (False, cup_game))],
    "POST /api/cup/reset": [_cup_reset(w) for w in (pregame, game)]
                           + [to("POST", "/api/cup/reset", {"slot": "u13-g1"}, cup_game, status=409)],
    "POST /api/cup/reset-all": [to("POST", "/api/cup/reset-all", {"pin": "0000"}, w) for w in (pregame, game)]
                               + [to("POST", "/api/cup/reset-all", {"pin": "0000"}, cup_game, status=409)],
    "GET /api/cup/results": [to("GET", "/api/cup/results", when=w) for w in (pregame, u11_game)],
    "POST /api/cup/results/score": [_u11("score", 200, side="home", delta=1)],
    "POST /api/cup/results/send": [_u11("send", 409, home=0, away=0, teams={"home": "u11-t1", "away": "u11-t2"})],
    "POST /api/cup/results/cancel": [_u11("cancel", 200)],
    "POST /api/cup/results/code": [_u11("code", 409)],
    "POST /api/cup/fields/{field}/score": [to("POST", "/api/cup/fields/1/score", {"side": "home", "delta": 1, "request_id": "lock-f1-0001"}, u11_game),
                                           to("POST", "/api/cup/fields/1/score", {"side": "home", "delta": 1, "request_id": "lock-f1-0002"},
                                              cup_game, status=409)],        # (#550) a U13 game on the board: no U11 slot
    "GET /api/cup/archive": [_archive("GET", None)],
    "GET /api/cup/archive/{key}": [_archive("GET"), _archive("GET", when=game)],
    "GET /api/cup/archive/{key}.{ext}": [_archive("GET", f".{ext}") for ext in ("json", "csv")],
    "GET /api/cup/archive/all.{ext}": [lambda s, ext=ext: (_archive("GET", None)(s), s.ok("GET", f"/api/cup/archive/all.{ext}")) for ext in ("json", "csv")],
    "DELETE /api/cup/archive/{key}": [_archive("DELETE"), _archive("DELETE", when=game)],
    # teams and crests
    "POST /api/team/{side}": every("POST", "/api/team/home", {"name": "EV Nordstadt 2"}, {"name": GUEST}, {"name": ""}, {"short": "EVN"},
                                   {"color": "#101010"}, {"jersey": "home"}, {"jersey": "custom"}, when=game),
    "POST /api/team/{side}/library": [lambda s: (game(s), s.post("/api/team/guest/library", {"id": _club(s)}))],
    "PATCH /api/teams/{club_id}": [lambda s: (game(s), s.ok("PATCH", f"/api/teams/{_club(s)}", {"short": "EVN", "color_home": "#202020"}))],
    "POST /api/teams/{club_id}/field-from-ho": [_field_from_ho],
    "POST /api/teams/clash/switch": [_clash],
    "POST /api/team/{side}/hd/{tid}": [_hd, lambda s: (practice(s), s.ok("GET", "/api/hd/leagues/21354"), s.post("/api/team/home/hd/11"))],
    "POST /api/team/{side}/logo": [_upload],
    "POST /api/team/{side}/logo/url": [to("POST", "/api/team/home/logo/url", {"url": "https://example.org/crest.png"})],
    "POST /api/team/{side}/logo/library": [_crest_pick],
    "DELETE /api/team/{side}/logo": [lambda s: (_upload(s), s.ok("DELETE", "/api/team/home/logo"))],
    # HockeyOnline
    "POST /api/ho/game": [to("POST", "/api/ho/game", {"ref": PUBLIC_ID, "test": test}, w) for test in (False, True) for w in (pregame, practice)],
    "DELETE /api/ho/game": [to("DELETE", "/api/ho/game", when=linked)],
    "POST /api/ho/refresh": [to("POST", "/api/ho/refresh", when=linked)],
    "GET /api/ho/fields": [to("GET", "/api/ho/fields")],
    "POST /api/ho/fields/count": [to("POST", "/api/ho/fields/count", {"count": n}) for n in (2, 1)],
    "GET /api/ho/relay/status": [to("GET", "/api/ho/relay/status")],
    "GET /api/ho/offer": [to("GET", "/api/ho/offer")],
    # Gott-Modus, the test page, the line test, the board
    "GET /api/god": [to("GET", "/api/god", when=god)],
    "GET /api/god/templates/{tid}": [to("GET", "/api/god/templates/now")],
    "POST /api/god/play": [god],
    "POST /api/god/rhythm/play": [lambda s: (god(s), s.post("/api/god/rhythm/play", {"rhythm_id": s.ok("GET", "/api/god")["rhythms"][0]["id"]}))],
    "POST /api/god/rhythm/stop": [to("POST", "/api/god/rhythm/stop")],
    "POST /api/god/stop": [to("POST", "/api/god/stop", when=god)],
    "GET /api/test": [to("GET", "/api/test")],
    "POST /api/test/enter": [test_mode, to("POST", "/api/test/leave", {"confirm": True})],
    "POST /api/test/settings": [lambda s: (test_mode(s), s.post("/api/test/settings", {"line": "xp"}), s.post("/api/test/leave", {"confirm": True}))],
    "POST /api/test/send": [lambda s: (test_mode(s), s.post("/api/test/send", {"kind": "hex", "hex": "01"}), s.post("/api/test/leave", {"confirm": True}))],
    "POST /api/test/stop": [lambda s: (test_mode(s), s.post("/api/test/stop"), s.post("/api/test/leave", {"confirm": True}))],
    "POST /api/test/leave": [lambda s: (test_mode(s), s.post("/api/test/leave", {"confirm": True}))],
    "GET /api/system/line-test": [to("GET", "/api/system/line-test")],
    "POST /api/system/line-test/start": [lambda s: (pregame(s), s.post("/api/system/line-test/start", {"line": "xp"}), s.post("/api/pregame/begin"))],
    "POST /api/system/line-test/stop": [to("POST", "/api/system/line-test/stop")],
    "POST /api/board/clear": [to("POST", "/api/board/clear")],
    "POST /api/board/time": [to("POST", "/api/board/time")],
    "POST /api/effects/play": [lambda s: (pregame(s), s.post("/api/effects/play", {"name": s.ok("GET", "/api/effects")["available"][0], "max_duration_s": 1}))],
    "POST /api/effects/stop": [to("POST", "/api/effects/stop")],
    "POST /api/mark": [to("POST", "/api/mark", {"label": "x"})],
    "POST /api/send/raw": [to("POST", "/api/send/raw", {"hex": "01 02"})],
    "POST /api/send/score": [to("POST", "/api/send/score", when=game)],
    # the system
    "GET /api/system/health": [to("GET", "/api/system/health")],
    "GET /api/system/shutdown": [to("GET", "/api/system/shutdown", when=game)],
    "POST /api/system/shutdown": [to("POST", "/api/system/shutdown", {"confirm": True}, game, 409)],      # a game is on the board
    "POST /api/system/restart": [to("POST", "/api/system/restart", {"confirm": True}, game, 409)],
    "GET /api/system/update": [to("GET", "/api/system/update", when=game)],
    "POST /api/system/resume/dismiss": [to("POST", "/api/system/resume/dismiss")],
    "POST /api/sound/volume": [to("POST", "/api/sound/volume", {"master": 0.4}, disco)],
    "GET /api/backup": [to("GET", "/api/backup", when=game)],
    "POST /api/restore": [_restore],
}
# Needs a fake of its own, so it is called in the tests named here, under the same watch (conftest.py).
ELSEWHERE = {
    "POST /api/replay": "test_engine.py", "POST /api/system/update/check": "test_selfupdate.py", "POST /api/system/update/install": "test_update_resume.py",
    "POST /api/ho/relay/pair": "test_horelay_api.py", "POST /api/ho/relay/unpair": "test_horelay_api.py",
    "POST /api/ho/fields/{field}/pair": "test_multi_field_wiring.py", "POST /api/ho/fields/{field}/unpair": "test_horelay_fields.py",
    "POST /api/signage/screens": "test_signage.py", "DELETE /api/signage/screens/{screen_id}": "test_signage.py",
    "POST /api/signage/send": "test_signage.py", "GET /api/signage": "test_signage.py",
    **{f"POST /api/ho/offer/{x}": "test_ho_offer.py" for x in ("check", "pick", "another", "dismiss", "again", "connect")},
}


def walk(routes):
    """Every route of the app, also in the included routers (nested in newer FastAPI versions) and in mounted apps."""
    for r in routes:
        sub = getattr(r, "original_router", None) or (getattr(r, "app", None) if isinstance(r, Mount) else None)
        if sub is not None and not hasattr(sub, "routes"):
            continue                    # the static files
        if sub is not None:
            yield from walk(sub.routes)
        elif getattr(r, "endpoint", None) is not None:
            yield r


# asks nothing of the board by itself: the logins, the settings file; the sound and light services have locks of their own
CLOSED = ("Auth", "Config", "LightService", "SoundClient", "SoundService", "LocalSound")


def contents(cell) -> list:
    try:
        return [cell.cell_contents]
    except ValueError:          # never filled
        return []


def names_in(code) -> set[str]:
    return set(code.co_names).union(*(names_in(k) for k in code.co_consts if isinstance(k, types.CodeType)))


def reaches_the_board(endpoint, deep=False) -> bool:
    """The board or the engine can be reached from the route's function: through what it and the functions and objects it uses
    hold on to; ``deep``: also through a name of its module, or through ``request.app.state`` (nobody can tell: it counts), through
    the default values of a function, and through the attributes of an object of any code that is not an installed library (a
    holder class of a plugin or a test, whose bound method or a lambda over it is the route)."""
    seen, todo = set(), [endpoint]
    while todo:
        x = todo.pop()
        if id(x) in seen:
            continue
        seen.add(id(x))
        if isinstance(x, (Scoreboard, Engine)):
            return True
        if isinstance(x, types.MethodType):
            todo += [x.__func__, x.__self__]
        elif isinstance(x, types.FunctionType):
            todo += [v for c in x.__closure__ or () for v in contents(c)]
            todo.append(getattr(x, "__wrapped__", None))
            if deep:
                todo += [*(x.__defaults__ or ()), *(x.__kwdefaults__ or {}).values()]
            names = names_in(x.__code__) if deep else set()
            if {"app", "state"} <= names:
                return True
            todo += [v for n in names if not isinstance(v := x.__globals__.get(n), (types.ModuleType, type, dict, list, tuple))]
        elif isinstance(x, functools.partial):
            todo += [x.func, *x.args, *x.keywords.values()]
        elif isinstance(x, dict):
            todo += x.values()
        elif isinstance(x, (list, tuple)):
            todo += x
        elif type(x).__name__ not in CLOSED and (type(x).__module__.startswith("stadionuhr.") or deep and not of_a_library(type(x))):
            todo += getattr(x, "__dict__", {}).values()
    return False


LIBRARIES = tuple({sysconfig.get_paths()[k] for k in ("stdlib", "platstdlib", "purelib", "platlib")})


def of_a_library(cls) -> bool:
    """The class comes from the standard library, an installed package or the interpreter itself: its objects are not walked."""
    f = getattr(sys.modules.get(cls.__module__), "__file__", None)
    return f is None or f.startswith(LIBRARIES)


def runs(route):
    """The route's function and those of its dependencies."""
    yield route.endpoint
    todo = [getattr(route, "dependant", None)]
    while todo:
        d = todo.pop()
        for sub in d.dependencies if d is not None else ():
            yield sub.call
            todo.append(sub)


def board_routes(app, deep=False) -> set[str]:
    """``deep``: also what only a dependency of the route reaches (and see reaches_the_board). It names a few routes too many."""
    return {f"{m} {r.path}" for r in walk(app.routes) if any(reaches_the_board(f, deep) for f in (runs(r) if deep else [r.endpoint]))
            for m in set(getattr(r, "methods", None) or {"-"}) - {"HEAD"}}


def test_416_ac3_every_route_that_can_reach_the_board_is_called_here(site):
    wanted = board_routes(site.app)
    assert {"POST /api/score", "POST /api/disco", "GET /api/state", "- /ws", "POST /api/god/play"} <= wanted
    assert not sorted(wanted - set(CALLS) - set(ELSEWHERE)), "add a call to CALLS for these routes"
    everything = {f"{m} {r.path}" for r in walk(site.app.routes) for m in getattr(r, "methods", None) or {"-"}}
    assert not sorted((set(CALLS) | set(ELSEWHERE)) - everything), "these routes are gone"


@pytest.mark.parametrize("route", CALLS)
def test_416_ac3_no_route_asks_for_the_library_with_the_board_locked(site, team_lock_order, route):
    for call in CALLS[route]:
        call(site)
    seen = sorted(set(team_lock_order))
    team_lock_order.clear()              # said here, not once more by the fixture
    assert not seen, "\n".join(seen)
