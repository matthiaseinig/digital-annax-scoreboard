"""#442 AC4: every route that changes something on the board is in one of the two lists below. GUARDED goes through the guard
(stadionuhr/gameguard.py) and is called here in the moment it must ask; EXEMPT says why a route needs no question, and is called
here with a stored game offered and with a game running, which both must stay. A new route in neither list fails the test.

Found are: routes of the app, of included routers and of mounted apps, whose function or dependency holds on to the board or the
engine, also in a partial, through a name of its module, through ``request.app.state``, through a default value, or through an
object of non-library code (a holder whose bound method, or a lambda over it, is the route). GET routes are called instead: none may
change the board or a stored game. The remote commands have a list of their own (test_442_f5_... in test_stored_game_offer_442.py).

What this cannot see:
- a route that reaches the board through an object of another package, an import inside the function, or work it hands to a thread
  or a queue that already runs;
- what an exempt route does with another body, or in another moment, than the one it is called with here; a body ``None`` says that
  it is not called here at all (it needs a network fake, a file or the hardware; its own tests do);
- what begins without a route: the automatic warm-up (test_warmup_439.py), the resume after an update (test_update_resume.py).
Under all of that is the net: the save of another game never takes the place of the stored one before that is moved aside
(test_442_ac3_the_net_under_the_guard_...)."""
import functools
import types

import pytest
from fastapi import APIRouter, Depends, FastAPI, Request
from guard_answer import OperatorClient
from test_lock_order_416 import PHONE, board_routes, walk
from test_practice_save_229 import ok
from test_stored_game_442 import ask, board_of, offer, play, read, score, start, stored  # noqa: F401  (a fixture)

from stadionuhr.wallclock import WallClock

WHAT_TO_DO = """
No entry for these routes that can reach the board. Does the route put a game, a mode, a countdown or a practice on the board, or
start the clock?
 - yes: run the change inside ``guard.replaces(confirm)`` (it takes the board away from a game) or ``guard.begins(confirm)`` (the
   game on the board becomes the one to store), take ``confirm`` from the request, and add the route to GUARDED.
 - no, or it refuses such a board itself: add it to EXEMPT with the reason."""

PRESET, DISCO = {"key": "HOBBY_2X30"}, {"active": True, "kind": "free"}
# route -> (the code it must answer, a body); "stored_game": a stored game is offered; "game_begun": a game is on the board
GUARDED = {
    "POST /api/pregame/start": ("stored_game", {}),
    "POST /api/pregame/pause": ("stored_game", None),            # in the automatic warm-up: test_442_ac1_pause_in_the_...
    "POST /api/pregame/begin": ("stored_game", {}),
    "POST /api/clock/start": ("stored_game", {}),
    "POST /api/clock/toggle": ("stored_game", {}),
    "POST /api/clock": ("stored_game", {"display": "10:00"}),
    "POST /api/period": ("stored_game", {"value": 2}),
    "POST /api/period/next": ("stored_game", {}),
    "POST /api/period/end": ("stored_game", {}),
    "POST /api/intermission": ("stored_game", {"minutes": 5}),
    "POST /api/game/overtime": ("stored_game", {}),
    "POST /api/game/shootout": ("stored_game", {}),
    "POST /api/game/end": ("stored_game", {}),
    "POST /api/cup/load": ("stored_game", {"slot": "u13-g1"}),   # asks for both: test_442_ac4_the_cup_asks_...
    "POST /api/preset": ("game_begun", PRESET),
    "POST /api/reset": ("game_begun", {}),
    "POST /api/disco": ("game_begun", DISCO),
    "POST /api/game/restore": ("game_begun", {}),
    "POST /api/eisplan/adopt": ("game_begun", None),             # its own refusals, and a named stored game: below
}
T = {"team": "home"}
# the reason -> {route: a body to call it with, None: not called here}
EXEMPT = {
    "an action of the game that runs; before \"Spiel beginnen\" the board refuses it": {
        "POST /api/score": {**T, "delta": 1}, "POST /api/penalty": {**T, "slot": 0, "minutes": 2, "number": 4},
        "POST /api/penalty/add": {**T, "minutes": 2}, "POST /api/penalty/clear": T, "POST /api/penalty/edit": {**T, "slot": 0, "remaining": "1:00"},
        "POST /api/penalty/undo-release": T, "POST /api/penalty/auto-release": {"on": True},
        "POST /api/misconduct/edit": {**T, "row": 0, "remaining": "5:00"}, "POST /api/misconduct/clear": {**T, "row": 0},
        "POST /api/tenmin": {**T, "on": True}, "POST /api/timeout": T, "POST /api/timeout/cancel": {}, "POST /api/timeout/undo": T,
        "POST /api/goalie": {**T, "action": "empty"}, "POST /api/goal/scorer": {**T, "index": -1, "scorer": 12},
        "POST /api/history/{entry_id}/correct": None, "POST /api/history/{entry_id}/delete": None,
        "POST /api/shootout/attempt": {**T, "scored": True}, "POST /api/shootout/undo": {}, "POST /api/shootout/finish": {"winner": "home"},
        "POST /api/period/undo-end": {}, "POST /api/postgame/clock": {}, "POST /api/mark": None},
    "a stop takes no game away": {"POST /api/clock/stop": {}},
    "a setting: the board stays untouched, the game goes on": {
        "POST /api/settings": {"periods": 2}, "POST /api/horns": {"period_end": True}, "POST /api/prestart": {"time": True},
        "POST /api/pregame": {"mode": "countdown", "seconds": 300}, "POST /api/pregame/reset": {}, "POST /api/pregame/back": {},
        "POST /api/ho/board-mute": {"on": False}, "POST /api/config": {"idle_clock": True}, "PUT /api/mode-memory": None},
    "the operator removes exactly this game, after a question of its own (#207, #233)": {
        "POST /api/game/abort": None, "DELETE /api/game/saved": None},
    "only from an untouched board (409 game_running, trainer_busy); a practice and a mode leave the stored game where it is": {
        "POST /api/practice/start": {}, "POST /api/trainer/training": {}},
    "a linked game changes names and colours, and ends a test game only": {
        "POST /api/ho/game": None, "DELETE /api/ho/game": None, "POST /api/ho/refresh": None, "POST /api/ho/test/end": {},
        "POST /api/ho/offer/again": None, "POST /api/ho/offer/another": None, "POST /api/ho/offer/check": None,
        "POST /api/ho/offer/connect": None, "POST /api/ho/offer/dismiss": None, "POST /api/ho/offer/pick": None,
        "POST /api/ho/fields/count": {"count": 2}, "POST /api/ho/fields/{field}/pair": None, "POST /api/ho/fields/{field}/unpair": None,
        "POST /api/ho/relay/pair": None, "POST /api/ho/relay/unpair": None},
    "the signage screens only read the mode, they never change the board": {
        "POST /api/signage/screens": None, "DELETE /api/signage/screens/{screen_id}": None, "POST /api/signage/send": None},
    "the plan of the Celtics Cup and its settings, the game on the board stays as it is (#394)": {
        "POST /api/cup/refresh": None, "POST /api/cup/clock": {"division": "u13", "clock": "stop"}, "POST /api/cup/settings": {"hidden": False}},
    "\"Nein\" to a call of the tournament console: a question only, its \"Laden\" is /api/cup/load with its questions (#394 AC21)": {
        "POST /api/cup/call": None},
    "the operator's notes and results of the U11 (#476): nothing of them is on the board": {
        "POST /api/cup/results/score": {"game": "u11-g1", "side": "home", "delta": 1}, "POST /api/cup/results/send": None,
        "POST /api/cup/results/cancel": {"game": "u11-g1"}, "POST /api/cup/results/code": None,
        "POST /api/cup/fields/{field}/score": None},          # one field of the U11 slot on the board (#550): test_lock_order_416.py
    "a kept cup game is removed from the archive (#394 AC22); the board, its journal and the stored game are not touched": {
        "DELETE /api/cup/archive/{key}": None},
    "the scoresheet link of a cup game is chosen by hand (#549 AC2): only the offer to hockey-online changes, never the board": {
        "POST /api/cup/connect": {"slot": "u13-g2"}},
    "a played cup game is reset (#549 AC7): its kept games and results go, and a stored game only when it is that cup game's; the "
    "board and any other stored game stay, the game on the board is refused (409 on_board)": {
        "POST /api/cup/reset": {"slot": "u13-g5"}, "POST /api/cup/reset-all": None},
    "names, crests and colours": {
        "POST /api/team/{side}": None, "POST /api/team/{side}/hd/{tid}": None, "POST /api/team/{side}/library": None,
        "POST /api/team/{side}/logo": None, "POST /api/team/{side}/logo/library": None, "POST /api/team/{side}/logo/url": None,
        "DELETE /api/team/{side}/logo": None, "PATCH /api/teams/{club_id}": None, "POST /api/teams/clash/switch": None,
        "POST /api/teams/{club_id}/field-from-ho": None, "POST /api/teams": None, "POST /api/hd/leagues/{did}/refresh": None},
    "only what the board shows or sounds, not the game": {
        "POST /api/board/clear": {}, "POST /api/board/time": {}, "POST /api/horn": {"pattern": "short"},
        "POST /api/horn/hold": {"id": "a", "on": False}, "POST /api/effects/play": None, "POST /api/effects/stop": {},
        "POST /api/god/templates": None, "DELETE /api/god/templates/{tid}": None, "POST /api/god/rhythms": None, "DELETE /api/god/rhythms/{rid}": None,
        "POST /api/god/play": None, "POST /api/god/rhythm/play": None, "POST /api/god/rhythm/stop": None, "POST /api/god/stop": None,
        "POST /api/pregame/entrance": {}, "POST /api/pregame/entrance/stop": {}, "POST /api/replay": None, "POST /api/send/raw": None,
        "POST /api/send/score": None, "POST /api/sound/volume": None, "POST /api/test/enter": None, "POST /api/test/leave": None,
        "POST /api/test/send": None, "POST /api/test/settings": None, "POST /api/test/stop": None,
        "POST /api/system/line-test/start": None, "POST /api/system/line-test/stop": None},
    "the device: a running game is stored first and refuses an update or a restore; a backup holds no game": {
        "POST /api/restore": None, "POST /api/system/restart": None, "POST /api/system/shutdown": None,
        "POST /api/system/resume/dismiss": None, "POST /api/system/update/check": None, "POST /api/system/update/install": None,
        "POST /api/system/net/dhcp": None, "POST /api/system/net/static": None, "POST /api/system/net/reset": None},
    "only the horn while it is held": {"- /ws": None},
}
# what a running game needs before such a call does anything (the scores stay 3 or 4 for the home team)
TIE = [("/api/score", {"team": "guest", "value": 3}), ("/api/period", {"value": 3}), ("/api/period/end", {}), ("/api/game/shootout", {})]
BEFORE = {
    "POST /api/goal/scorer": [("/api/score", {**T, "delta": 1})],
    "POST /api/penalty/undo-release": [("/api/penalty/add", {**T, "minutes": 2}), ("/api/score", {"team": "guest", "delta": 1})],
    "POST /api/period/undo-end": [("/api/period/end", {})], "POST /api/postgame/clock": [("/api/game/end", {})],
    "POST /api/timeout/undo": [("/api/timeout", T)], "POST /api/shootout/attempt": TIE, "POST /api/shootout/finish": TIE,
    "POST /api/shootout/undo": [*TIE, ("/api/shootout/attempt", {**T, "scored": True})]}
# refused, and that is the point: with only a stored game there is no game to act on, in a running one there is no pregame
NO_GAME = {f"POST /api/{x}" for x in (
    "goal/scorer", "goalie", "ho/test/end", "misconduct/edit", "penalty", "penalty/add", "penalty/edit", "penalty/undo-release",
    "period/undo-end", "postgame/clock", "score", "shootout/attempt", "shootout/finish", "shootout/undo", "tenmin", "timeout",
    "timeout/undo")}
NO_PREGAME = {f"POST /api/{x}" for x in (
    "board/time", "ho/test/end", "practice/start", "pregame", "pregame/back", "pregame/entrance", "pregame/entrance/stop",
    "pregame/reset", "prestart", "trainer/training")}
REASON = {route: (why, body) for why, routes in EXEMPT.items() for route, body in routes.items()}


def changing(app) -> set[str]:
    return {r for r in board_routes(app, deep=True) if not r.startswith("GET ")}


def check(app) -> None:
    routes = changing(app)
    unknown = sorted(routes - set(GUARDED) - set(REASON))
    assert not unknown, "\n".join(unknown) + WHAT_TO_DO
    assert not sorted((set(GUARDED) | set(REASON)) - routes), "these routes are gone"


def test_442_ac4_every_route_is_guarded_or_says_why_not(tmp_path):
    _engine, c = start(tmp_path)
    check(c.app)
    assert not set(GUARDED) & set(REASON)


def test_442_ac4_a_new_route_without_the_guard_is_found(tmp_path):
    """The check itself: an unguarded route must fail and say what to do."""
    engine, c = start(tmp_path)

    @c.app.post("/api/cup/next")
    def cup_next():
        engine.board.reset()
    assert {r for r in changing(c.app)} - set(GUARDED) - set(REASON) == {"POST /api/cup/next"}
    with pytest.raises(AssertionError, match=r"POST /api/cup/next\n(.|\n)*guard.replaces"):
        check(c.app)
    assert any(getattr(r, "path", "") == "/api/cup/next" for r in walk(c.app.routes))


@pytest.mark.parametrize("route", [r for r, (code, body) in GUARDED.items() if code == "stored_game" and body is not None])
def test_442_ac4_a_guarded_route_asks_for_the_stored_game(stored, route):  # noqa: F811
    engine, c, no, _ = stored
    ask(c, route.split()[1], GUARDED[route][1])
    engine.autosave(force=True)
    assert read(engine)["game_no"] == no


@pytest.mark.parametrize("route", [r for r, (code, body) in GUARDED.items() if code == "game_begun" and body is not None])
def test_442_ac4_a_guarded_route_asks_for_the_game_on_the_board(tmp_path, route):
    engine, c = start(tmp_path)
    with c:
        play(c, engine, 3)
        ask(c, route.split()[1], GUARDED[route][1], code="game_begun")


def test_442_ac4_the_cup_asks_for_the_game_on_the_board_and_then_for_the_stored_one(stored):  # noqa: F811
    """A Celtics Cup load (#394) is the operator's next game: both questions come at once, each a single time."""
    engine, c, no, _ = stored
    c.answers = False
    first = c.post("/api/cup/load", json={"slot": "u13-g1"}).json()["detail"]
    assert first["code"] == "stored_game" and first == c.post("/api/pregame/begin", json={}).json()["detail"]
    ok(c, "/api/cup/load", {"slot": "u13-g1", "confirm": first["confirm"]})
    for path, body in (("/api/pregame/begin", {}), ("/api/score", {**T, "delta": 1}), ("/api/clock/start", {})):
        ok(c, path, body)
    second = c.post("/api/cup/load", json={"slot": "u13-g2"}).json()["detail"]
    # the same question as any route: the clock runs, so the summary's save id and time may move on by an engine step in between
    def moving(d):
        return {**d, "game": {k: v for k, v in d["game"].items() if k not in ("id", "clock")}}
    assert second["code"] == "game_begun" and moving(second) == moving(c.post("/api/preset", json=PRESET).json()["detail"])
    ok(c, "/api/cup/load", {"slot": "u13-g2", "confirm": second["confirm"]})
    ok(c, "/api/pregame/begin", {})


# ---- the ways to write a route that the list must find ---------------------------------------------------------------------
def by_router(app, e):
    r = APIRouter(prefix="/api")
    r.post("/new")(lambda: e.board.reset())
    app.include_router(r)


def by_mount(app, e):
    sub = FastAPI()
    sub.post("/api/new")(lambda: e.board.reset())
    app.mount("/sub", sub)


def by_dependency(app, e):
    def clear():
        e.board.reset()
    app.post("/api/new", dependencies=[Depends(clear)])(lambda: {})


def by_module(app, e):
    m = types.ModuleType("plugin")
    m.engine = e
    exec("def new():\n    engine.board.reset()", m.__dict__)
    app.post("/api/new")(m.new)


def by_request(app, e):
    app.state.engine = e

    def new(request: Request):
        request.app.state.engine.board.reset()
    app.post("/api/new")(new)


class Holder:
    """An object of a plugin that holds on to the engine."""
    def __init__(self, e):
        self.e = e

    def new(self):
        self.e.board.reset()


def by_lambda_over_a_holder(app, e):
    h = Holder(e)
    app.post("/api/new")(lambda: h.new())


WAYS = {"router": by_router, "mounted app": by_mount, "dependency": by_dependency, "module": by_module, "request": by_request,
        "partial": lambda app, e: app.post("/api/new")(functools.partial(lambda b: b.reset(), e.board)),
        "method": lambda app, e: app.post("/api/new")(e.refresh_board),
        "bound method of a holder": lambda app, e: app.post("/api/new")(Holder(e).new),
        "lambda over a holder": by_lambda_over_a_holder,
        "board as a default": lambda app, e: app.post("/api/new")(lambda b=e.board: b.reset()),
        "board as a keyword default": lambda app, e: app.post("/api/new")(lambda *, b=e.board: b.reset())}


@pytest.mark.parametrize("way", WAYS)
def test_442_f10_a_new_route_is_found_however_it_is_written(tmp_path, way):
    engine, c = start(tmp_path)
    WAYS[way](c.app, engine)
    assert changing(c.app) - set(GUARDED) - set(REASON) == {"POST /api/new"}


# ---- the exempt routes do what their reason says -----------------------------------------------------------------------------
CALLED = sorted(r for r, (_, body) in REASON.items() if body is not None)


def call(engine, c, route):
    engine.wallclock = WallClock(synced=lambda: True, ttl=0)
    ok(c, "/api/admin/unlock", {"pin": "0000"})
    if route == "POST /api/trainer/training":
        token = ok(c, "/api/trainer/pairing")["url"].rsplit("/t/", 1)[1]
        c = OperatorClient(c.app, client=PHONE)
        c.answers = False
        assert c.get(f"/t/{token}", follow_redirects=False).status_code == 303
    return c.post(route.split()[1], json=REASON[route][1])


@pytest.mark.parametrize("route", CALLED)
def test_442_ac4_an_exempt_route_leaves_the_stored_game_where_it_is(stored, route):  # noqa: F811
    engine, c, no, _ = stored
    r = call(engine, c, route)
    assert r.status_code == 200 if route not in NO_GAME else r.status_code in (404, 409), f"{r.status_code} {r.text[:200]}"
    engine.autosave(force=True)
    assert (score(read(engine)), read(engine)["game_no"], offer(c)) == ((2, 1), no, (2, 1, False)), r.text[:200]


@pytest.mark.parametrize("route", CALLED)
def test_442_ac4_an_exempt_route_leaves_the_running_game_on_the_board(tmp_path, route):
    engine, c = start(tmp_path)
    with c:
        no = play(c, engine, 3)
        for step in BEFORE.get(route, []):
            ok(c, *step)
        r = call(engine, c, route)
        assert r.status_code == 200 if route not in NO_PREGAME else r.status_code == 409, f"{r.status_code} {r.text[:200]}"
        assert engine.board.home.score in (3, 4) and engine.board.export_state()["game_no"] == no
        assert not engine.board.pregame_active and not engine.disco


NOT_HERE = ("/api/hd/", "/api/teams/search", "/api/ho/")      # they ask other servers
PART = {"{tid}": "now", "{aid}": "blink"}


@pytest.mark.parametrize("running", [False, True])
def test_442_f10_no_get_route_changes_the_board_or_a_stored_game(stored, running):  # noqa: F811
    engine, c, no, data = stored
    ok(c, "/api/admin/unlock", {"pin": "0000"})
    if running:
        ok(c, "/api/game/restore")
        engine.autosave(force=True)
    files = {p: p.read_bytes() for p in data.glob("*.json") if p.name.startswith("game")}
    before, seen = board_of(c), 0
    for route in sorted(r for r in board_routes(c.app, deep=True) if r.startswith("GET ")):
        path = functools.reduce(lambda p, k: p.replace(k, PART[k]), PART, route.split()[1])
        if path.startswith(NOT_HERE):
            continue
        r = c.get(path)
        seen += r.status_code == 200
        assert r.status_code < 500 and board_of(c) == before, route
        assert {p: p.read_bytes() for p in data.glob("*.json") if p.name.startswith("game")} == files, route
    assert seen >= 15
