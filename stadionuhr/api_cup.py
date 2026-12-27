"""HTTP API of the Celtics Cup 2026 pages (issue #394, stadionuhr/cup.py).

* ``GET /api/cup``: the four classes with their slots, teams and results as known now. Never touches the network.
* ``POST /api/cup/refresh``: the panel sends it while a cup page is open; reads the two public files, at most once a minute
  in all (cup.CupFeed). Answers as the GET, also when the read failed (``feed.failed``).
* ``POST /api/cup/load`` ``{"slot", "home"?, "away"?, "confirm"?}``: loads a slot through the normal "Neues Spiel"
  path (the hockey-online link stays or ends exactly as there), then its mode and both teams. ``home`` / ``away``: team ids
  picked by the operator for a slot with one game, they win over the automatic entry. A game that has begun on the board and a
  stored one that is offered are asked about by the guard of every route (gameguard.py: 409 ``game_begun``, ``stored_game``).
  The other refusals, asked before those, nothing changed: 409 ``confirm_needed`` with ``game`` (the game that waits with its
  warm-up: teams and planned start) and ``confirm``, the value to send back after the question (another warm-up since asks again);
  409 ``teams_open``; 409 ``test_running``: the panel ends the test or practice game first; 404 ``unknown_slot``; 422 ``bad_team``.
* ``POST /api/cup/clock`` ``{"division", "clock": "stop" | "running"}``: how the next games of U13, U20 or U15 are timed
  (default ``running``); the game on the board keeps its mode. U11 always runs (422 ``fixed_clock``).
* ``POST /api/cup/settings`` ``{"hidden": true}``: the tile on the start page (admin).
* ``POST /api/cup/connect`` ``{"slot": id | null}``: "Mit Spielbericht verbinden" (#549 AC2): the scoresheet of this game (U13, U15,
  U20) is offered to hockey-online while the game is on the board (one chosen ahead: once it comes there), the existing offer path of
  stadionuhr/horelay/cup_offer.py; null takes the choice back. 404 ``unknown_slot``, 422 ``time_only`` (U11). Answers as the state.
* ``POST /api/cup/connect-all`` ``{"on": bool}``: "Turnier mit HockeyOnline verbinden" (#607, owner 2026-12-27: one clock at the cup,
  one "verbinden" per tournament): on, every U13, U15 and U20 game put on the board is offered as if it were chosen by
  ``/api/cup/connect``, with all its rules; off, an open offer of a game not chosen is withdrawn and the choice by game counts again.
  Kept in ``cup.json`` (``connect_all``), off by default and off while the cup tile is off (``hidden``). Answers as the GET, whose
  ``connect_all`` is the switch as it works now.
* ``POST /api/cup/reset`` ``{"slot"}``: a played game is reset (#549 AC7): its saved games are removed (the archive, and its stored game
  goes as "Verwerfen" sends it: no "Spiel fortsetzen" for it), the scores counted for a U11 slot are forgotten, a scoresheet signed for
  it no longer keeps it from being connected; when it was the game loaded last, "Als Nächstes" is worked out from the plan as if it had
  never been loaded (a reset of an earlier game leaves it as it is). The panel asks first. 409 ``on_board`` (its game is on the board: another game or "Neues Spiel" first),
  409 ``busy`` (a U11 result is on its way), 404 ``unknown_slot``. Results at hockey-online stay there.
  ``POST /api/cup/reset-all`` ``{"pin"}``: "Testlauf zurücksetzen", the same for every game of the cup, with the admin PIN (403 wrong,
  429 too many tries) and 409 ``on_board`` while any cup game is on the board. Both answer ``{"cup": GET /api/cup, "archive": list}``.
* ``POST /api/cup/call`` ``{"id", "answer": "declined"}``: "Nein" to a call of the tournament console (AC21); 404 ``unknown_call``.
  While a call waits, ``state()["cup_call"]`` is ``{"id", "slot", "division", "division_name", "nos", "label", "games", "teams",
  "pick", "time_only"}`` (not for the game on the board; ``pick`` the call's teams where they differ from this copy of the plan,
  9.13.3); its "Laden" is ``/api/cup/load`` of ``slot`` (with ``pick``) with every question, and a load of
  that game by any way answers the call. A call never changes the board, the clock or the horn.

While the game on the board is one loaded here, ``state()["cup"]`` is ``{"slot", "next", "division", "division_name", "stage",
"label", "games", "effective_end", "shootout", "epoch"}`` (``next``: the slot after it, so "Nächstes Spiel" names the one it wants);
the key is absent otherwise. It is tied to the journal epoch, so any new game ends it. "Spiel fortsetzen" of a stored cup game
brings it back, whichever game was loaded since: its save names the slot (``cup_slot``).

A restart empties the board, the teams stay in config.json. So the game loaded last stands on the board again then, at its start and
in its mode (``on_start``), with what the operator changed by hand before its faceoff (#418: the period length, the number of periods,
the intermission, the time-outs, the last-minute tenths, the horns and both colours; kept in ``cup.json`` at every save of the engine
while the game is untouched, never in game.json, so it is no game to "Spiel fortsetzen"), also when a stored game is offered:
"Spiel beginnen" asks about that one as everywhere, and whatever the answer, no other mode begins under the cup teams. This ends when
the operator chooses another game (``left``: a mode, a game of the Eisplan, "Spiel fortsetzen" of another game) and with the cup
(``cup.HIDE_FROM``).

A U11 slot is time only (owner 2026-12-21): the mode, the clock and the horn. Nothing of it reaches a scoresheet, also when a link is
on (Journal.time_only, the rule of a practice), and no goal and no penalty is entered for it. The links and the number of fields
are not touched by any load. It stays so also after "Neues Spiel" and other rules in the middle of the game, until a mode is picked
or another game comes to the board.

What is kept is in ``cup.json``; nothing of it is in config.json, a stored game only names its slot, and the team library is only
read.

A game of U13, U15 or U20 connects to its scoresheet when the operator chooses it (``/api/cup/connect``, #549 AC2; putting it on the
board offers nothing, AC1; stadionuhr/horelay/cup_offer.py): whatever puts it on the board (a load, "Spiel fortsetzen", the start after
a restart) tells the offers its fixture, and whatever takes it away (another mode, a game of the Eisplan, a reset of the board) tells
them it is gone. ``state()["cup"]["link"]`` is their status for the panel (``wanted``: the game chosen), with ``warn`` once the game's
clock ran without a scoresheet connected. A game ended by "Spiel abbrechen" counts as not played, so
it is "Als Nächstes" again (a test run thrown away, AC18).

The U11 has no scoresheet: the scores the operator keeps on the panel, the final results the clock sends and the QR codes on demand
(issue #476) are in stadionuhr/api_cup_results.py.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import re
import threading
import zlib
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import clubcolors, crests, cup, cuparchive
from .api_cup_results import install as install_results
from .durable import atomic_write_bytes
from .horelay.cup_offer import Fixture
from .horelay.cup_results import ResultProblem
from .state import Scoreboard
from .wallclock import TZ

log = logging.getLogger(__name__)
TEAM_ID = r"^[a-z0-9][a-z0-9-]{0,31}$"
COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def _aborted(entries: list[dict]) -> bool:
    return any(e["type"] == "game.end" and (e.get("body") or {}).get("reason") == "aborted" for e in entries)


def _played(entries: list[dict]) -> bool:
    """The clock of the game ran, or it ended without it; never one ended by "Spiel abbrechen": a test run, or a game that has to be
    played again (AC18)."""
    types = {e["type"] for e in entries}
    return not _aborted(entries) and not types.isdisjoint(("period.start", "clock.run", "period.end", "game.end"))


class CupLoad(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot: str = Field(pattern=TEAM_ID)
    home: str | None = Field(default=None, pattern=TEAM_ID)
    away: str | None = Field(default=None, pattern=TEAM_ID)
    confirm: str | None = Field(default=None, max_length=200)


class CupClock(BaseModel):
    model_config = ConfigDict(extra="forbid")
    division: Literal["u13", "u20", "u11", "u15"]
    clock: Literal["stop", "running"]


class CupCallAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    answer: Literal["declined"]


class CupSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hidden: bool


class CupConnect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot: str | None = Field(pattern=TEAM_ID)


class CupConnectAll(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool = Field(strict=True)


class CupReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot: str = Field(pattern=TEAM_ID)


class CupResetAll(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pin: str = Field(min_length=1, max_length=32)


SETUP_LIMITS = {"periods": (int, 1, 9), "period_length": (float, 1, 90 * 60), "intermission_s": (float, 0, 60 * 60),
                "timeouts_per_team": (int, 0, 3), "timeout_s": (int, 10, 120)}     # as the routes take them (server.py)
# the horn settings of the panel (server.py HornSettings) with their limits: no other key of the board's horns is read or written
HORN_LIMITS = {"shift_enabled": None, "shift_interval_s": (10, 600), "period_end": None, "intermission_end": None, "timeout_end": None,
               "intermission_warning": None}
SIDES = ("home", "guest")


def _setup_of(board) -> dict:
    """What the operator may change by hand before the faceoff besides the colours (#418). Under the board lock."""
    return {"periods": board.periods, "period_length": board.clock.period_length, "intermission_s": board.intermission_s,
            "timeouts_per_team": board.timeouts_per_team, "timeout_s": board.timeout_s,
            "tenths_last_minute": board.tenths_last_minute, "horns": {k: getattr(board.horns, k) for k in HORN_LIMITS}}


def _put_setup(board, setup: object) -> None:
    """The setup kept by ``_setup_of`` on the fresh board in its mode, past the journal (no entry). A value that is not one (a file
    edited or damaged) is left as the mode has it. Under the board lock."""
    if not isinstance(setup, dict):
        return
    for k, (kind, lo, hi) in SETUP_LIMITS.items():
        v = setup.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and (kind is float or isinstance(v, int)) and lo <= v <= hi:
            if k == "period_length":
                Scoreboard.set_period_length(board, float(v))
            else:
                setattr(board, k, kind(v))
    if isinstance(setup.get("tenths_last_minute"), bool):
        board.tenths_last_minute = setup["tenths_last_minute"]
    horns = setup.get("horns") if isinstance(setup.get("horns"), dict) else {}
    for k, limits in HORN_LIMITS.items():
        v = horns.get(k)
        if (type(v) is bool) if limits is None else (type(v) is int and limits[0] <= v <= limits[1]):
            setattr(board.horns, k, v)


def _refuse(status: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message, **extra})


class _Store:
    """``cup.json``: ``hidden``, ``clocks`` (per class), the slot loaded last (``loaded``: ``{"epoch", "slot", "day", "preset",
    "colors"}``; ``left``: the operator chose another game since; ``played``: its clock ran in an earlier epoch; ``setup``: the
    settings and horns changed by hand before the faceoff, #418)."""

    def __init__(self, path: Path | None):
        self.path, self.data = path, {}
        self._mu = threading.Lock()                  # put: routes and the board's actions write; nothing is asked for under it
        if path is not None and path.exists():
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                self.data = d if isinstance(d, dict) else {}
            except (OSError, ValueError) as e:
                log.warning("cup: settings unreadable (%s)", type(e).__name__)

    def put(self, **kw) -> None:
        with self._mu:
            new = {**self.data, **kw}
            if self.path is not None:
                atomic_write_bytes(self.path, json.dumps(new).encode("utf-8"))
            self.data = new

    def update(self, fn: Callable[[dict], dict | None]) -> None:
        """``fn`` makes the new content from the current one (None: no change), in one hold: no other write comes between."""
        with self._mu:
            new = fn(dict(self.data))
            if new is None:
                return
            if self.path is not None:
                atomic_write_bytes(self.path, json.dumps(new).encode("utf-8"))
            self.data = new

    def clock(self, division: str) -> str:
        if division not in cup.FULL_ICE:
            return "running"
        d = self.data.get("clocks")
        got = d.get(division) if isinstance(d, dict) else None
        return got if got in cup.CLOCKS else cup.DEFAULT_CLOCK

    def loaded(self) -> dict:
        d = self.data.get("loaded")
        return d if isinstance(d, dict) else {}


def install(app: FastAPI, *, engine, auth, data_dir, journal, library, memory, new_game: Callable[..., None],
            removal_lock: threading.Lock, team_update: Callable, write_logo: Callable, clear_logo: Callable,
            state: Callable[[], dict], default_colors: dict, before: Callable, http: Callable | None = None,
            offers=None, results=None, hand_color: Callable[[str], str | None] = lambda side: None,
            mark_hand: Callable[[str], None] = lambda side: None, settle_saved: Callable[[], None] = lambda: None) -> None:
    """``offers``: the cup offers to hockey-online (stadionuhr/horelay/cup_offer.py CupOffers), ``results``: the results of the U11
    (stadionuhr/horelay/cup_results.py CupResults); None for none. ``hand_color(side)``: the colour the operator gave ``side`` by hand
    in this game, ``mark_hand(side)``: the colour on the board is one (server.py, the ESV Türkheim rule of #490). ``settle_saved``: a
    stored game was discarded here, the anchor hold looks again (server.py recheck_anchor_hold, as after "Verwerfen")."""
    board = engine.board
    base = None if data_dir is None else Path(data_dir)
    store = _Store(base and base / "cup.json")
    feed = cup.CupFeed(base and base / "cup-feed.json", http=http)
    load_mu = threading.Lock()                       # one load at a time
    custom = board.preset_lookup
    board.preset_lookup = lambda key: cup.CUP_PRESETS.get(key) or (custom(key) if custom else None)

    # ---- what is shown -----------------------------------------------------------------------------------------------
    def today() -> tuple[str, str]:
        now = engine.wallclock.now()
        return now.date().isoformat(), now.strftime("%H:%M")

    def team_view(plan: cup.Plan, tid: str | None) -> dict | None:
        t = plan.teams.get(tid) if tid else None
        if t is None:
            return None
        logo = t.get("logo")
        return {"id": t["id"], "name": t["name"], "short": cup.short_of(t),
                "logo": logo if logo and (cup.CRESTS / logo).is_file() else None}

    def game_view(plan: cup.Plan, g: dict) -> dict:
        """``id``: the fixture of the cup document ("u13-g1"): it never changes, whatever else of the plan does."""
        return {"id": g["id"], "no": g["no"], "rink": g.get("rink"),
                **{s: {"team": team_view(plan, plan.team_of(g["id"], s)), "source": plan.source(g["id"], s)}
                   for s in ("home", "away")}}

    def mode_of(slot: list[dict]) -> str:
        return cup.preset_of(slot[0]["division"], slot[0]["stage"], store.clock(slot[0]["division"]))

    def counted_of(rec: dict) -> dict:
        """The score of a U11 game in the store (#476, #550): a result stored from elsewhere wins, as on the results page;
        ``source`` (``panel`` or ``ho``) when the store says who counted."""
        other = (rec.get("other") or {}).get("result") or {}
        score = other.get("score") or rec.get("score") or {}
        out = {"home": score.get("home", 0), "away": score.get("away", 0)}
        if rec.get("source") in ("panel", "ho"):
            out["source"] = rec["source"]
        return out

    def slot_view(plan: cup.Plan, slot: list[dict], kept: dict | None = None) -> dict:
        """``kept``: the U11 store's games (CupResults.all()); a U11 game in it carries ``counted`` (the addition from #550)."""
        def game(g: dict) -> dict:
            r = plan.result(g["id"])
            out = {**game_view(plan, g), "stage": g["stage"], "label": g.get("label"),
                   "status": r["status"], "score": r["score"], "shootout": r["shootout"]}
            if kept and g["division"] not in cup.FULL_ICE and isinstance(kept.get(g["id"]), dict):
                out["counted"] = counted_of(kept[g["id"]])
            return out
        key = mode_of(slot)
        return {"id": slot[0]["id"], "date": slot[0]["date"], "start": slot[0]["start"], "end": max(g["end"] for g in slot),
                "preset": key, "minutes": board.find_preset(key).period_minutes, "fields": len(slot),
                "games": [game(g) for g in slot]}

    carried: dict = {"epoch": None}                  # the epoch whose cup game this process put on the board: a restart empties it

    def on_board() -> str | None:
        """The slot whose game is on the board: loaded here, no new game since, and the board carries it in its mode."""
        rec = store.loaded()
        if journal.test or engine.disco or not (carried["epoch"] == journal.epoch == rec.get("epoch")):
            return None
        return rec.get("slot") if board.preset.key == rec.get("preset") else None

    def team_ids() -> dict:
        """The cup team (its id in the plan) of each side of the cup game on the board; {} without one."""
        rec = store.loaded()
        teams = rec.get("teams") if on_board() and isinstance(rec.get("teams"), dict) else {}
        return {s: t for s, t in teams.items() if s in ("home", "guest") and isinstance(t, str)}

    def fixture_of(slot_id: object) -> Fixture | None:
        """The fixture the scoresheet connects by: a slot of U13, U15 or U20 (one game). U11 never connects."""
        slot = feed.plan.slot(slot_id) if isinstance(slot_id, str) else None
        if not slot or len(slot) != 1 or slot[0]["division"] not in cup.FULL_ICE:
            return None
        return Fixture(cup.CLUB, cup.SLUG, slot[0]["id"], slot[0]["division"])

    def tell_offers(slot_id: object) -> None:
        """The game of ``slot_id`` is on the board now (None: no cup game). Offers nothing by itself (#549 AC1). Never raises, never
        the network."""
        if offers is None:
            return
        try:
            offers.load(fixture_of(slot_id))
        except Exception:   # noqa: BLE001 - the clock goes on without the link
            log.exception("cup: the offers were not told")

    def planned_again(fixture_id: str, since: float) -> bool:
        """The public results, read after the wall time ``since``, show the fixture planned again (a test run thrown away)."""
        return (feed.checked_at is not None and feed.checked_at > since
                and feed.plan.result(fixture_id)["status"] == "scheduled")

    def loaded(slot: str, *, teams: dict | None = None) -> None:
        """The game on the board is the one of ``slot``; ``teams``: the cup team of each side (a load). Under the board lock."""
        load = teams is not None
        if teams is None:                            # "Spiel fortsetzen": the teams it was loaded with, when it is the same slot
            rec = store.loaded()
            teams = rec.get("teams") if rec.get("slot") == slot and isinstance(rec.get("teams"), dict) else {}
        store.put(loaded={"epoch": journal.epoch, "slot": slot, "day": today()[0], "preset": board.preset.key,
                          "colors": {s: board.team(s).color for s in ("home", "guest")}, "teams": teams})
        carried["epoch"], journal.time_only = journal.epoch, time_only(slot)
        tell_offers(slot)
        if small is not None:
            small.opened(slot, load=load)            # the codes of the U11 at every slot (#476); a load forgets its revs (#558)
        if offers is not None:                       # a call of the console for this game is done (AC21)
            offers.calls_loaded([g["id"] for g in feed.plan.slot(slot) or []])
        archive.note(archive_context())              # the archive knows it from now on, also if it leaves the board at once (AC22)

    def time_only(slot: object) -> bool:
        return str(slot).startswith("u11-")

    def leave(left: bool = True) -> None:
        """The operator chose another game than the loaded one (or, ``left`` false, its mode again). Never raises: at worst the game
        stands on the board once more after a restart."""
        if left:
            tell_offers(None)
        rec = store.loaded()
        if rec and rec.get("left", False) != left:
            try:
                store.put(loaded={**rec, "left": left})
            except OSError as e:
                log.warning("cup: the loaded game is not marked as left (%s)", type(e).__name__)

    def waiting(slot: str | None) -> bool:
        """``slot``, loaded last, is still the one to play: not on the board any more, and its clock never ran (another mode or "Neues
        Spiel" took its place)."""
        rec = store.loaded()
        return slot is not None and on_board() != slot and not (rec.get("played") or _played(journal.entries_of(rec.get("epoch"))))

    inner_extra = engine.autosave_extra

    def autosave_extra() -> dict:
        """The save of a cup game also names its slot, and one that is time only says so; any other save stays as it was."""
        slot = on_board()
        return {**(inner_extra() if inner_extra else {}), **({"cup_slot": slot} if slot else {}),
                **({"time_only": "yes"} if journal.time_only else {})}
    engine.autosave_extra = autosave_extra

    def resumed(save: dict) -> None:
        """"Spiel fortsetzen" brought the stored game ``save`` back (its teams, crests and mode come with it, gameteams.py): a cup game
        is one again. Under the board lock, once the journal is the resumed game's. Never raises."""
        slot, carried["epoch"], journal.time_only = save.get("cup_slot"), None, save.get("time_only") == "yes"
        if not (isinstance(slot, str) and feed.plan.slot(slot)):
            tell_offers(None)
            leave(board.preset.key not in cup.CUP_PRESETS)       # (a game of its own in the cup mode, after "Neues Spiel")
            return
        try:
            loaded(slot)
        except OSError as e:                         # the card takes nothing: the game goes on, without the keys of the cup
            log.warning("cup: the resumed game is not marked as a cup game (%s)", type(e).__name__)

    def picks(name: str, *, always: bool = False, midgame: bool = False) -> None:
        """A mode picked by the operator is another game; ``always``: also the same mode, for it begins anew. ``midgame``: the game on
        the board goes on under other rules, so what is time only stays that."""
        inner = getattr(board, name)

        def pick(key: str) -> None:
            inner(key)
            other = always or key != store.loaded().get("preset")
            if other and not midgame:
                journal.time_only = False
            leave(other)
        setattr(board, name, pick)
    picks("apply_preset", always=True), picks("change_preset"), picks("change_preset_midgame", midgame=True)

    inner_faceoff = board.set_faceoff

    def set_faceoff(at: float | None) -> None:
        """The one place that says no to the automatic warm-up (#420) for a cup game, of every class (AC13, owner 2026-12-20): it runs
        from the planned start of the Eisplan, 30 to 15 minutes before it and with a horn, and the plan of the cup has no room for it.
        A cup game takes no planned start, so nothing begins by itself. With no cup game on the board the entry of the Eisplan is
        another game, also in the same mode: after a restart its warm-up goes on, the cup game does not take its place."""
        if on_board() is not None:
            inner_faceoff(None)
            return
        inner_faceoff(at)
        journal.time_only = False
        leave()
    board.set_faceoff = set_faceoff

    def on_start() -> None:
        """After a restart, before the lines start: the game loaded last is on the board again. No entry of the journal is written: until
        something happens the board is the idle one, as after every restart. Never raises."""
        try:
            rec = store.loaded()
            if (rec.get("left") or rec.get("reset") or journal.test or engine.disco or today()[0] >= cup.HIDE_FROM
                    or board.find_preset(str(rec.get("preset"))) is None):
                return
            with board.lock:
                if not engine.game_on_board() and not board.sequence_on:
                    Scoreboard.change_preset(board, rec["preset"])       # past the journal's wrapper
                    _put_setup(board, rec.get("setup"))       # what was changed by hand before the faceoff (#418)
                    hands = (rec.get("setup") or {}).get("hand_colors") if isinstance(rec.get("setup"), dict) else None
                    for side in SIDES:               # the only part of a team the board alone holds (a cup team is in no library)
                        color = (rec.get("colors") or {}).get(side)
                        if COLOR.fullmatch(str(color)):
                            board.set_team_color(side, color)
                            if isinstance(hands, dict) and str(hands.get(side)).lower() == color.lower():
                                mark_hand(side)      # a hand colour stays one for this game: the rule of #490 keeps it
                elif rec["preset"] != board.preset.key:
                    return                           # an update brought another game back (resume.py)
                elif rec["epoch"] != journal.epoch:
                    journal.time_only = time_only(rec["slot"])           # that one was begun with "Neues Spiel"
                    return
                if rec["epoch"] != journal.epoch:    # Eisdisco, a practice or "Neues Spiel" since: the game goes on in this epoch
                    played = rec.get("played") or _played(journal.entries_of(rec["epoch"]))
                    store.put(loaded={**rec, "epoch": journal.epoch, "played": played})
                carried["epoch"], journal.time_only = journal.epoch, time_only(rec["slot"])
                tell_offers(rec["slot"])     # the stored offer is polled first (9.12.3)
                if small is not None:
                    small.opened(rec["slot"])
                board.touch()
            engine.refresh_board()
        except Exception:   # noqa: BLE001 - the app must start
            log.exception("cup: the loaded game is not restored")

    inner_autosave = engine.autosave

    def keep_setup() -> None:
        """The cup game on the board is untouched (before its faceoff, nothing for game.json): what was changed by hand on it goes
        with the slot loaded last, so a restart brings it back (#418). Off the board lock for the card; never raises."""
        try:
            with board.lock:
                slot = on_board()
                if slot is None or board.phase != "game" or engine.game_kept():
                    return
                epoch, setup = journal.epoch, _setup_of(board)
                colors = {s: board.team(s).color for s in SIDES}
            hands = {s: hand_color(s) for s in SIDES}            # (reads the config: not under the board lock)
            setup["hand_colors"] = {s: c for s, c in hands.items() if c and c.lower() == colors[s].lower()}

            def put(d: dict) -> dict | None:
                rec = d.get("loaded")
                if (not isinstance(rec, dict) or rec.get("left") or (rec.get("epoch"), rec.get("slot")) != (epoch, slot)
                        or (rec.get("setup"), rec.get("colors")) == (setup, colors)):
                    return None
                return {**d, "loaded": {**rec, "setup": setup, "colors": colors}}
            store.update(put)
        except Exception:   # noqa: BLE001 - the save of the game goes on; at worst a restart brings the mode's own settings
            log.exception("cup: the settings by hand are not kept")

    def autosave(force: bool = False) -> bool:
        wrote = inner_autosave(force)
        if engine.autosave_path:                     # (none: a test's power cut, nothing more is written)
            keep_setup()
        return wrote
    engine.autosave = autosave

    def view() -> dict:
        plan, (day, hhmm), rec = feed.plan, today(), store.loaded()
        hidden = store.data.get("hidden") is True
        kept = results.all() if results is not None else {}          # the counted U11 scores (#476, #550)
        out = []
        for did in cup.DIVISIONS:
            d, slots = plan.divisions[did], plan.slots(did)
            last = rec.get("slot") if rec.get("day") == day and not rec.get("reset") else None
            if waiting(last) and any(s[0]["id"] == last for s in slots):
                up_next = last
            else:
                up_next = plan.next_slot(did, last, day, hhmm)
            out.append({"id": did, "name": d["name"], "date": d["date"], "today": d["date"] == day,
                        "clock": store.clock(did), "clock_fixed": did not in cup.FULL_ICE,
                        "games": sum(map(len, slots)), "next": up_next,
                        "teams": [team_view(plan, t["id"]) for t in plan.doc["teams"] if t["division"] == did],
                        "slots": [slot_view(plan, s, kept if did not in cup.FULL_ICE else None) for s in slots]})
        # after the cup the tile leads to the games played on this clock only, while there are any (#477): read-only, the panel is enough
        saved = not hidden and day >= cup.HIDE_FROM and bool(archive.listing())
        # one page per day (#549 AC4): its classes and its breaks (AC3), in the order of the plan
        dates = sorted({d["date"] for d in out})
        days = [{"date": x, "today": x == day, "divisions": [d["id"] for d in out if d["date"] == x],
                 "breaks": sorted((b for b in plan.doc.get("breaks") or [] if b["date"] == x), key=lambda b: (b["start"], b["end"]))}
                for x in dates]
        return {"name": plan.doc["name"], "today": day, "hidden": hidden, "show": not hidden and day < cup.HIDE_FROM, "saved": saved,
                "on_board": on_board(), "connect_all": connect_all(), "divisions": out, "days": days, "feed": {"checked_at": feed.checked_at, "failed": feed.failed}}

    def eisplan_day(day: dt.date, entries: list[dict]) -> list[dict]:
        """The Eisplan of a day of the cup: its games, one row per slot, in place of what the feed holds for them (the placeholder,
        an entry of a class that plays that day), when it is at the time of a game. Everything else stays; another entry about the
        cup (building up) starts no game. ``cup`` in an entry: the slot for ``POST /api/cup/load``, the only way to the board; so no
        planned start either: it is what runs the automatic warm-up (AC13)."""
        plan = feed.plan
        slots = [s for d in cup.DIVISIONS for s in plan.slots(d) if s[0]["date"] == day.isoformat()]

        def at(hhmm: str) -> str:
            return dt.datetime.combine(day, dt.time.fromisoformat(hhmm), tzinfo=TZ).isoformat()

        def row(slot: list[dict]) -> dict:
            g, name = slot[0], plan.divisions[slot[0]["division"]]["name"]
            nos, label = [x["no"] for x in slot], g.get("label") if len(slot) == 1 else None
            games = [game_view(plan, x) for x in slot]
            home, away = ((games[0][s]["team"] or {}).get("name") if len(slot) == 1 else None for s in ("home", "away"))
            title = f"{name}, {'Spiel' if len(nos) == 1 else 'Spiele'} {', '.join(map(str, nos))}" + (f", {label['de']}" if label else "")
            return {"title": title, "start": at(g["start"]), "end": at(max(x["end"] for x in slot)), "all_day": False,
                    "type": "cup", "mode_kind": "game", "mode": mode_of(slot), "highlight": True, "age_class": name,
                    "home": home, "away": away, "home_text": None, "away_text": None, "teams": [], "faceoff": None,
                    "cup": {"slot": g["id"], "division": g["division"], "division_name": name, "nos": nos, "label": label,
                            "games": games}}
        games = [row(s) for s in slots]
        classes, out = {g["age_class"] for g in games}, []
        for e in entries if games else []:
            ours = "celticscup" in re.sub(r"[\W_]", "", e["title"].casefold())
            same = e["type"] in ("tournament", "game") and (e["age_class"] or "").rstrip("ABCD") in classes
            if not (ours or same) or all(e["end"] <= g["start"] or e["start"] >= g["end"] for g in games):
                out.append({**e, "mode_kind": None, "mode": None, "highlight": False} if ours else e)
        return sorted([*out, *games], key=lambda e: e["start"]) if games else entries

    marked: dict = {}                                # the last answer of cup_state, made once per slot and plan

    def cup_state() -> dict | None:
        slot_id = on_board()
        if slot_id is None:
            return None
        running = board.preset.running_time          # of the game on the board, not of the setting
        key = (slot_id, feed.plan, running, journal.epoch)
        if marked.get("key") != key:
            slot = feed.plan.slot(slot_id)
            g = slot[0] if slot else None
            marked.update(key=key, value=None if g is None else {
                "slot": slot_id, "next": feed.plan.next_slot(g["division"], slot_id, *today()), "epoch": journal.epoch,
                "division": g["division"], "division_name": feed.plan.divisions[g["division"]]["name"],
                "stage": g["stage"], "label": g.get("label"), "nos": [x["no"] for x in slot],
                # which game it is, for hockey-online too: the slug of the tournament and the fixture ids
                "tournament": cup.SLUG, "games": [game_view(feed.plan, x) for x in slot],
                # the clock runs through and stops only for a penalty, an injury and the referees; the operator stops it by hand:
                # the panel says so where a penalty is entered. The U11 never stops
                "penalty_stop": g["division"] in cup.FULL_ICE,
                # with running time the last 2 minutes of the finals of U13, U20 and U15 are effective time: the panel
                # reminds, the clock runs on
                "effective_end": running and g["stage"] == "final" and g["division"] in cup.FULL_ICE,
                # "panel": a tie is decided on the shootout page; "sheet": U11, on the scoresheet (parallel games)
                "shootout": None if g["stage"] not in cup.KNOCKOUT else
                            "panel" if g["division"] in cup.FULL_ICE else "sheet"})
        return marked["value"]

    inner_state = engine.state

    def calls_active() -> bool:
        """The console's calls are read unless the tile is switched off; how often is hockey-online's ``pollS`` (9.13.3: 15 s
        from the day before the cup through its last day, 300 s before, 3600 s otherwise)."""
        return store.data.get("hidden") is not True

    def connect_all() -> bool:
        """The tournament switch (#607) as it works now: stored on, and the cup tile not switched off."""
        return store.data.get("connect_all") is True and calls_active()

    def tell_connect_all() -> None:
        """The offers follow the switch: at the start (before their worker, so a restored game is polled as chosen) and after every
        change of it or of the tile. Never the network; never under ``load_mu`` (the offers' lock is a leaf anyway)."""
        if offers is not None:
            offers.connect_all(connect_all())
    tell_connect_all()

    def call_view() -> dict | None:
        """The call of the console to ask about (AC21): its slot as on the cup page. None without one, for a fixture this plan does
        not know, and for the game on the board (CupOffers answers that one ``loaded``, board_ids)."""
        c = offers.call() if offers is not None else None
        plan = feed.plan
        g = plan.games.get(c["fixture_id"]) if c else None
        slot = next((sl for sl in plan.slots(g["division"]) if any(x["id"] == g["id"] for x in sl)), None) if g else None
        if not slot or on_board() == slot[0]["id"]:
            return None
        only = time_only(slot[0]["id"])
        # 9.13.3: the call's teams win over this copy of the plan (a placement game decided after it was read); they go with the
        # load only where they differ from it, and never for the U11 (time only)
        home, away = team_view(plan, c["home"]), team_view(plan, c["away"])
        known = (not only and len(slot) == 1 and home is not None and away is not None and home["id"] != away["id"]
                 and all(plan.teams[t["id"]].get("division", g["division"]) == g["division"] for t in (home, away)))
        pick = ({"home": home["id"], "away": away["id"]} if known and (plan.team_of(g["id"], "home"), plan.team_of(g["id"], "away"))
                != (home["id"], away["id"]) else None)
        return {"id": c["id"], "slot": slot[0]["id"], "division": g["division"],
                "division_name": plan.divisions[g["division"]]["name"], "nos": [x["no"] for x in slot],
                "label": g.get("label") if len(slot) == 1 else None, "games": [game_view(plan, x) for x in slot],
                "teams": {"home": home, "away": away} if known else None, "pick": pick, "time_only": only}

    def board_ids() -> list[str]:
        """The fixtures of the slot on the board, for the console's calls."""
        slot = feed.plan.slot(on_board() or "")
        return [x["id"] for x in slot] if slot else []
    if offers is not None:
        offers.board_from(board_ids)

    small = None                                     # the results of the U11 (#476)
    if results is not None:
        small = install_results(app, results=results, feed=feed, engine=engine, auth=auth, on_board=on_board, team_view=team_view,
                                active=calls_active, today=today)

    def with_link(c: dict, st: dict) -> dict:
        """The cup state with the status of the automatic link for the panel (U13, U15, U20): ``warn`` once the game's clock ran
        and no scoresheet is connected (AC17)."""
        if offers is None or c["division"] not in cup.FULL_ICE:
            return c
        link = offers.status()
        clock = st.get("clock") or {}
        ran = bool(clock.get("running")) or (clock.get("elapsed") or 0) > 0
        return {**c, "link": {**link, "warn": ran and link["phase"] not in ("connected", "code")}}

    def state_with_cup() -> dict:
        c, st, call = cup_state(), inner_state(), call_view()
        out = {**st, **({"cup": with_link(c, st)} if c else {}), **({"time_only": True} if journal.clock_only else {}),
               **({"cup_call": call} if call else {})}
        return small.extend(out) if small is not None and today()[0] < cup.HIDE_FROM else out
    engine.state = state_with_cup

    # ---- loading ----------------------------------------------------------------------------------------------------------
    def stored_warmup() -> dict | None:
        """The warm-up that waits for the time after a restart (Engine.await_sequence): it is only in its file. Reads the card."""
        got = engine._saved_sequence() if engine.sequence_waits() else None
        return got and {"home": got[0].get("home_name"), "guest": got[0].get("guest_name"), "start": got[1].start}

    def warming_up(stored: dict | None) -> dict | None:
        """The game that waits with its warm-up (#420), planned or running, also by hand: its teams and its planned start (epoch s; None
        by hand). On the board, or in its file (``stored``) while nobody chose anything since the restart. Under the board lock."""
        if board.pregame_active and board.is_pristine() and (board.sequence_on or board.pregame_touched()):
            names = inner_extra() if inner_extra else {}
            return {"home": names.get("home_name"), "guest": names.get("guest_name"),
                    "start": board.sequence.start if board.sequence_on else None}
        return stored if engine.sequence_waits() else None

    def ask_warmup(confirm: str | None, stored: dict | None) -> str | None:
        """409 ``confirm_needed`` for a game that waits with its warm-up, unless ``confirm`` names it. Returns the name of the running
        countdown for the guard, which takes it for a game that has begun: it was asked about here. Under the board lock."""
        w = warming_up(stored)
        if w is None:
            return None
        # the same game is the same question, on the board or still in its file
        token = f"warmup:{zlib.crc32(json.dumps([w['home'], w['guest'], w['start']]).encode()):08x}"
        if token not in (confirm or "").split(","):
            raise _refuse(409, "confirm_needed", "Auf der Uhr wartet ein Spiel mit seiner Aufwärmzeit: erst bestätigen.",
                          game={**w, "start": w["start"] and int(w["start"] * 1000)}, confirm=token)
        return engine.guard.begun(draw=True)

    def tied_knockout(confirm: str | None) -> tuple[str, dict] | None:
        """A tied knockout game of U13, U20 or U15 that has ended without its shootout and would be left now: (token, its summary as
        GET /api/game/saved), None when there is none or ``confirm`` names it (then it is not asked about again). The game on the
        board, or, while the board has nothing begun (a restart, a power cut: the board shows a game at its start again), the stored
        one. A group game, the U11 (its shootout is on the scoresheet), a game the shootout decided and an unfinished shootout (the
        guard's question) ask nothing here. Under the board lock; reads the save, as Engine.offered does."""
        c = cup_state()
        if c is not None and board.phase == "final":
            if not (c["shootout"] == "panel" and board.final_reason != "shootout" and board.shootout_winner is None
                    and board.home.score == board.guest.score):
                return None
            number, game = journal.on_board(), None
        elif board.is_pristine():
            d = engine._read_saved()
            slot = feed.plan.slot(d.get("cup_slot")) if d is not None and isinstance(d.get("cup_slot"), str) else None
            g = slot[0] if slot else None
            if not (g and g["stage"] in cup.KNOCKOUT and g["division"] in cup.FULL_ICE and d.get("phase") == "final"
                    and (d.get("final") or {}).get("reason") != "shootout" and (d.get("shootout") or {}).get("winner") is None
                    and d["home"].get("score") == d["guest"].get("score")):
                return None
            number, game = d.get("game_no"), d
            if number is None or number == journal.on_board():
                return None
        else:
            return None
        token, left = f"shootout:{number}", store.data.get("shootout_left") or []
        if number in left:
            return None
        if token in {t.strip() for t in (confirm or "").split(",")}:      # answered: this game is not asked about again, also from its save
            store.put(shootout_left=[*left, number][-20:])
            return None
        return token, engine.summary_of(game if game is not None else engine.game_payload())
    engine.guard.unsettled = tied_knockout          # "Neues Spiel", a mode, Eisdisco: 409 shootout_open (gameguard.py)

    def ask_shootout(confirm: str | None) -> None:
        """The load's question (``tied_knockout``): 409 ``confirm_needed`` with ``shootout`` true. Under the board lock."""
        q = tied_knockout(confirm)
        if q is not None:
            token, g = q
            raise _refuse(409, "confirm_needed", "Unentschieden ohne Penaltyschießen: erst bestätigen.", shootout=True, confirm=token,
                          game={"home": g.get("home_name"), "guest": g.get("guest_name"), "score": [g["home"], g["guest"]]})

    def sides_of(plan: cup.Plan, slot: list[dict], body: CupLoad) -> dict:
        """The team of each side, with its crest already read. A U11 slot is time only: neutral."""
        if time_only(slot[0]["id"]):
            if body.home or body.away:
                raise _refuse(422, "bad_team", "Bei der U11 stehen keine Teams auf der Uhr.")
            return {"home": None, "guest": None}
        g = slot[0]
        ids = {"home": body.home or plan.team_of(g["id"], "home"), "guest": body.away or plan.team_of(g["id"], "away")}
        if None in ids.values():
            raise _refuse(409, "teams_open", "Die Teams stehen noch nicht fest: bitte beide auswählen.")
        if ids["home"] == ids["guest"] or any(plan.teams.get(t, {}).get("division") != g["division"] for t in ids.values()):
            raise _refuse(422, "bad_team", "Bitte zwei verschiedene Teams dieser Klasse auswählen.")
        out = {}
        for side, tid in ids.items():
            v = team_view(plan, tid)
            data = (cup.CRESTS / v["logo"]).read_bytes() if v["logo"] else None
            out[side] = {**v, "data": data, "color": data and crests.dominant_color(data)}
        # by its short name only when the plan gives one: initials built from the name ("ESVT" of ESV Tupfingen) are no mark
        marks = {s: {**t, "short": cup.given_short(plan.teams[t["id"]])} for s, t in out.items()}
        colors = clubcolors.game_colors(marks, {s: t["color"] for s, t in out.items()}, getattr(app.state.cup, "aliases", None))
        return {s: {**t, "color": colors[s], "crest_color": t["color"] == colors[s]} for s, t in out.items()}

    def put_side(side: str, t: dict | None) -> None:
        """One side of the board. The team library is not written: a cup team is not a club of this device."""
        board.set_team_color(side, t["color"] if t else default_colors[side])
        team_update(side, name=t["name"] if t else "", short=t["short"] if t else "", ho_team_id=None,
                    jersey="custom" if t and library.key_for(t["name"]) else None,
                    color_custom=bool(t) and not t["crest_color"],       # a crest put on later changes no colour of the rule
                    color_auto=bool(t and t["crest_color"]))
        if t and t["data"]:
            write_logo(side, t["data"], "image/png")
        else:
            clear_logo(side)

    def load(body: CupLoad) -> dict:
        plan = feed.plan
        slot = plan.slot(body.slot)
        if slot is None:
            raise _refuse(404, "unknown_slot", "Dieses Spiel gibt es im Spielplan nicht.")
        sides = sides_of(plan, slot, body)
        stored = stored_warmup()                     # reads the card: never under the board lock

        def check() -> str | None:
            """The load's own questions. Returns the name of a game the guard does not ask about: the warm-up asked about here, or a game
            whose time is over ("Nächstes Spiel"; it stays on the card like every replaced one)."""
            if journal.test:
                raise _refuse(409, "test_running", "Ein Testspiel oder eine Übung läuft: erst beenden.")
            ask_shootout(body.confirm)              # also a game in its save only: after a restart (AC8)
            return ask_warmup(body.confirm, stored) or (engine.guard.begun(draw=True) if board.phase == "final" else None)

        def put() -> None:
            """The fresh board gets the game, in the hold of the reset: another device comes before the load or after it."""
            engine._drop_sequence()                  # the stored warm-up goes now, not with the next save (#420)
            board.change_preset(mode_of(slot))
            for side, t in sides.items():
                put_side(side, t)
            loaded(body.slot, teams={s: t["id"] if t else None for s, t in sides.items()})
            board.touch()
        # What may wait is taken first: "Spiel fortsetzen" and "Verwerfen" (server.py), then the guard's: a save, the team library,
        # which everyone takes before the board lock (#416), and the board.
        # the reset and the game written again are one change for the automatic link, however slow the card (AC16)
        with removal_lock, (offers.loading() if offers is not None else contextlib.nullcontext()):
            new_game(engine.guard.replaces(body.confirm, next_game=check), put)      # "Neues Spiel" as everywhere
        memory.restore()
        return state()

    # ---- the archive of the games played (AC22, cuparchive.py) -------------------------------------------------------------
    def archive_context() -> dict | None:
        """The cup game on the board for the archive's thread: read without the board lock (plain attributes)."""
        slot_id, number = on_board(), journal.on_board()
        plan_slot = feed.plan.slot(slot_id) if slot_id else None
        if not plan_slot or number is None:
            return None
        g, names = plan_slot[0], (inner_extra() if inner_extra else {})
        return {"slot": slot_id, "number": number, "epoch": journal.epoch, "meta": {
            "tournament": cup.SLUG, "division": g["division"], "division_name": feed.plan.divisions[g["division"]]["name"],
            "stage": g["stage"], "label": g.get("label"), "nos": [x["no"] for x in plan_slot],
            "games": [game_view(feed.plan, x) for x in plan_slot], "time_only": time_only(slot_id),
            "period_s": board.preset.period_minutes * 60, "periods": board.preset.periods,
            "teams": {s: {"name": names.get(f"{s}_name") or "", "short": names.get(f"{s}_short") or ""} for s in ("home", "guest")}}}

    archive = cuparchive.CupArchive(base and base / cuparchive.FOLDER, journal=journal, context=archive_context, scores=small)
    archive_state = engine.state

    def state_with_archive() -> dict:
        archive.ensure()                             # a thread that ended is started again (it never should)
        return {**archive_state(), **({"cup_archive": {"error": archive.error}} if archive.error else {})}
    engine.state = state_with_archive

    def discarded(save: dict) -> None:
        """"Verwerfen" of the stored game ``save``: a cup game in it is marked so in the archive."""
        if isinstance(save.get("cup_slot"), str):
            archive.discarded(save.get("game_no"))

    app.state.cup = SimpleNamespace(feed=feed, store=store, library=library, on_start=on_start, resumed=resumed, team_ids=team_ids,
                                    on_board=on_board, eisplan_day=eisplan_day, planned_again=planned_again,
                                    calls_active=calls_active, archive=archive, discarded=discarded, close=archive.close)

    # ---- routes -------------------------------------------------------------------------------------------------------------
    operator = [Depends(auth.require_operator)]
    write = [Depends(auth.require_same_origin), *operator]

    @app.get("/api/cup", dependencies=operator)
    def cup_get():
        return view()

    @app.post("/api/cup/refresh", dependencies=write)
    def cup_refresh():
        feed.refresh()
        return view()

    @app.post("/api/cup/clock", dependencies=write)
    def cup_clock(body: CupClock):
        if body.division not in cup.FULL_ICE:
            raise _refuse(422, "fixed_clock", "Die U11 spielt immer durchlaufend.")
        with load_mu:
            clocks = {d: store.clock(d) for d in cup.FULL_ICE}
            store.put(clocks={**clocks, body.division: body.clock})
        return view()

    @app.post("/api/cup/load", dependencies=[*write, Depends(before)])       # a running line test ends first
    def cup_load(body: CupLoad):
        with load_mu:
            return load(body)

    @app.post("/api/cup/call", dependencies=write)
    def cup_call(body: CupCallAnswer):
        """"Nein" to a call of the console (AC21): it is not shown again and the console is told. "Laden" is ``/api/cup/load``."""
        if offers is None or not offers.answer_call(body.id, body.answer):
            raise _refuse(404, "unknown_call", "Diese Anfrage gibt es nicht mehr.")
        return state()

    def archived(key: str) -> dict:
        rec = archive.get(key) if cuparchive.KEY.fullmatch(key) else None
        if rec is None:
            raise _refuse(404, "unknown_game", "Dieses Spiel ist nicht im Archiv.")
        return rec

    def download(data: bytes, name: str, media: str) -> Response:
        return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})

    @app.get("/api/cup/archive", dependencies=operator)
    def archive_list():
        """The games of the cup played on this clock (AC22): without their entries."""
        return {"games": archive.listing(), "error": archive.error}

    @app.get("/api/cup/archive/all.{ext}", dependencies=operator)
    def archive_all(ext: Literal["json", "csv"]):
        recs = [archive.get(r["key"]) for r in archive.listing()]
        recs = [r for r in recs if r is not None]
        if ext == "csv":
            return download(cuparchive.csv_of(recs), f"{cup.SLUG}.csv", "text/csv; charset=utf-8")
        return download(json.dumps({"tournament": cup.SLUG, "games": recs}, ensure_ascii=False, indent=1).encode("utf-8"),
                        f"{cup.SLUG}.json", "application/json")

    @app.get("/api/cup/archive/{key}.{ext}", dependencies=operator)
    def archive_file(key: str, ext: Literal["json", "csv"]):
        rec = archived(key)
        if ext == "csv":
            return download(cuparchive.csv_of([rec]), f"{cup.SLUG}-{key}.csv", "text/csv; charset=utf-8")
        return download(json.dumps(rec, ensure_ascii=False, indent=1).encode("utf-8"), f"{cup.SLUG}-{key}.json", "application/json")

    @app.get("/api/cup/archive/{key}", dependencies=operator)
    def archive_game(key: str):
        """One game with its entries and its rows in order (goals, penalties, time-outs, period marks; corrections applied)."""
        return archived(key)

    @app.delete("/api/cup/archive/{key}", dependencies=[Depends(auth.require_same_origin), Depends(auth.require_admin)])
    def archive_delete(key: str):
        """Only from the admin area. Never one tap: the panel asks first."""
        archived(key)
        archive.delete(key)
        return {"games": archive.listing(), "error": archive.error}

    @app.post("/api/cup/settings", dependencies=[Depends(auth.require_same_origin), Depends(auth.require_admin)])
    def cup_settings(body: CupSettings):
        with load_mu:
            store.put(hidden=body.hidden)
        tell_connect_all()                           # a tile switched off turns the tournament switch off (#607 AC2)
        return view()

    # ---- the scoresheet by hand (#549 AC2) -----------------------------------------------------------------------------------
    @app.post("/api/cup/connect", dependencies=write)
    def cup_connect(body: CupConnect):
        """"Mit Spielbericht verbinden": the offer of the chosen game goes out while it is on the board (cup_offer.py)."""
        f = None
        if body.slot is not None:
            slot = feed.plan.slot(body.slot)
            if slot is None:
                raise _refuse(404, "unknown_slot", "Dieses Spiel gibt es im Spielplan nicht.")
            f = fixture_of(body.slot)
            if f is None:
                raise _refuse(422, "time_only", "Die U11 läuft nur mit der Zeit: kein Spielbericht.")
        if offers is not None:
            offers.connect(f)
        return state()

    @app.post("/api/cup/connect-all", dependencies=write)
    def cup_connect_all(body: CupConnectAll):
        """"Turnier mit HockeyOnline verbinden" (#607): every U13, U15 and U20 game on the board is offered by itself (cup_offer.py)."""
        with load_mu:
            store.put(connect_all=body.on)
        tell_connect_all()
        return view()

    # ---- resetting played games (#549 AC7) ---------------------------------------------------------------------------------
    def reset_games(slots: list[list[dict]], *, everything: bool = False) -> dict:
        """The games of ``slots`` as never played on this clock: their saved games (the archive and "Spiel fortsetzen"), the U11
        scores counted for them, the signed scoresheet that keeps one from being connected, and the mark of the game loaded last (then
        "Als Nächstes" is worked out from the plan again). Under ``load_mu``; the whole of it, from the look at the board on, holds
        ``removal_lock`` (the order of a load): a "Spiel fortsetzen" comes before it (then the game on the board is refused) or after
        it (then nothing of the game is left to resume). Refuses before it changes anything."""
        with removal_lock:
            out = reset_locked(slots, everything=everything)
        settle_saved()                               # nothing offered any more: the anchor hold ends (as after "Verwerfen")
        return out

    def reset_locked(slots: list[list[dict]], *, everything: bool) -> dict:
        """``reset_games`` under ``removal_lock``."""
        ids = {x["id"] for sl in slots for x in sl}
        board_slot = on_board()
        if everything and board_slot is not None:
            raise _refuse(409, "on_board", "Ein Cup-Spiel steht auf der Uhr: erst Neues Spiel.")
        if board_slot is not None and board_slot in {sl[0]["id"] for sl in slots}:
            raise _refuse(409, "on_board", "Dieses Spiel steht auf der Uhr: erst ein anderes Spiel oder Neues Spiel.")
        if results is not None:
            try:
                results.forget(list(results.all()) if everything else [g for g in ids if g in results.all()])
            except ResultProblem as e:
                raise _refuse(409, e.code, "Ein Ergebnis ist gerade unterwegs zu HockeyOnline: bitte gleich noch einmal.") from e
        archive.tick()                               # a game noted on its load and not yet written is written first, then removed
        for r in archive.listing():
            if everything or r["slot"] in {sl[0]["id"] for sl in slots} or set(x.get("id") for x in r.get("games") or []) & ids:
                archive.delete(r["key"])
        if offers is not None:
            offers.forget([Fixture(cup.CLUB, cup.SLUG, sl[0]["id"], sl[0]["division"]) for sl in slots if fixture_of(sl[0]["id"])])
        # "Spiel fortsetzen" of a reset game would bring it back with its score and archive it again: its save goes as "Verwerfen"
        # sends it (the stored or the replaced game), never the save of the game on the board
        reset_ids = {sl[0]["id"] for sl in slots}
        engine.discard_stored_of(lambda d: d.get("cup_slot") in reset_ids, keep=journal.on_board())
        rec = store.loaded()
        if rec.get("slot") in {sl[0]["id"] for sl in slots}:
            store.put(loaded={**rec, "left": True, "reset": True, "played": False})
        return {"cup": view(), "archive": archive.listing()}

    @app.post("/api/cup/reset", dependencies=write)
    def cup_reset(body: CupReset):
        """One played game; the panel asks first."""
        slot = feed.plan.slot(body.slot)
        if slot is None:
            raise _refuse(404, "unknown_slot", "Dieses Spiel gibt es im Spielplan nicht.")
        with load_mu:
            return reset_games([slot])

    @app.post("/api/cup/reset-all", dependencies=write)
    def cup_reset_all(body: CupResetAll, request: Request):
        """"Testlauf zurücksetzen": every game of the cup, with the admin PIN (the panel asks first)."""
        auth.check_pin(request, body.pin)
        with load_mu:                                # (409 on_board while any cup game is on the board: reset_locked)
            return reset_games([sl for d in cup.DIVISIONS for sl in feed.plan.slots(d)], everything=True)
