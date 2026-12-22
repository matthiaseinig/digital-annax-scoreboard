"""The question before a game is replaced (#442), in one place for every route and every device.

Two things are at stake on the clock: the stored game the Start page still offers ("Spiel fortsetzen", game.json) and the game
that has begun on the board. A request that would take one of them away is answered 409 until it names it::

    {"code": "stored_game" | "game_begun", "message": "...", "confirm": "stored:0f3a...", "game": {...}}

``game`` is the game at stake as GET /api/game/saved describes one; ``confirm`` goes back in the repeated request. It names that
very game (the content of the stored one, the number of the one on the board), so a panel that shows an old state cannot
confirm away another game than the one the operator saw.

* ``begins``: an action of the game on the board that makes it the one to store (a countdown by hand, "Spiel beginnen", the
  clock, the period). Asks for the offered game (``Engine.offered``, the one place that says which one that is). A game that has
  its place on the card already passes at once, without a look at any file: nothing holds the timekeeper up.
* ``replaces``: a mode, "Neues Spiel", Eisdisco and the like. Asks for the game that has begun on the board. The offered game
  stays in its file there, so it is not asked about; a request may name it all the same (a panel that asked already), then
  "Spiel beginnen" asks nothing. A route that puts the operator's next game there asks about the offered game as well, at once
  (``next_game``: POST /api/cup/load, api_cup.py).

A stored game is asked about once. The answer "new game" holds for good (``Engine.give_up``, kept on the card): the game stays
offered without a question, as "Spiel fortsetzen" or "Vorheriges Spiel fortsetzen", until it is resumed, discarded or 4 h old.
One exception: Eisdisco over a game in progress is no answer for it, the next game asks once more (``replaces``, ``waits``).
Nothing asks in a practice: it is never stored. In Eisdisco, Freier Lauf, Eiskunstlauf and Training an action that begins a
game over a waiting stored game asks the same question as anywhere else (the clock's start is refused there by itself), so
the stored game never leaves the card unasked and the way to a game is never blocked.

Check and change happen in one hold. Lock order: the save lock (``replaces``), the team library, the board, the offers.

What is given up stays. A game taken off the board is stored as it was in that moment and offered for "Spiel fortsetzen". The
first save of the next game moves it aside (``Engine._make_room_locked``): it is the replaced game from then on
(``Engine.replaced_path``), and it is offered again when that next game is gone or over. This net needs no question, so also
a way to a new game that forgot to ask loses nothing.
"""
from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator

from fastapi import HTTPException, Request

from .engine import FINISHED, Offer

TEXT = {
    "stored_game": "Ein unterbrochenes Spiel ist gespeichert und kann noch fortgesetzt werden ({game}). Ein neues Spiel nimmt "
                   "seinen Platz ein. Zum Bestätigen die Anfrage mit \u201econfirm\u201c aus dieser Antwort wiederholen.",
    "game_begun": "Auf der Tafel steht schon ein Spiel ({game}). Diese Anfrage beendet es. Zum Bestätigen die Anfrage mit "
                  "\u201econfirm\u201c aus dieser Antwort wiederholen.",
    "shootout_open": "Ein K.-o.-Spiel endete unentschieden ohne Penaltyschießen ({game}). Diese Anfrage lässt es unentschieden. Zum "
                     "Bestätigen die Anfrage mit \u201econfirm\u201c aus dieser Antwort wiederholen.",
}


class AtStake(HTTPException):
    """The 409 of the guard; the remote commands read ``code`` and ``confirm`` from it (remote/commands.py)."""

    def __init__(self, code: str, token: str, game: dict):
        teams = [game.get("home_name") or "Heim", game.get("guest_name") or "Gast"]
        line = f"{teams[0]} {game['home']}:{game['guest']} {teams[1]}, {game['period']}. Abschnitt, {game['clock']}"
        self.code, self.confirm = code, token
        super().__init__(409, {"code": code, "message": TEXT[code].format(game=line), "confirm": token, "game": game})


async def confirmation(request: Request) -> str | None:
    """``confirm`` of a route that had no body before: any other body, or none, is no confirmation and no error."""
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    got = body.get("confirm") if isinstance(body, dict) else None
    return got if isinstance(got, str) else None


def _named(confirm: str | None) -> set[str]:
    return {t.strip() for t in (confirm or "").split(",") if t.strip()}


class GameGuard:
    """Made after the journal is attached to the board: it watches ``board.reset``, the one way every game leaves the board."""

    def __init__(self, engine, journal):
        self.engine, self.board, self.journal = engine, engine.board, journal
        self.library_lock: contextlib.AbstractContextManager = contextlib.nullcontext()      # server.py sets the team library's
        # the anchor hold (server.py): a game is offered from now on; a real game began; look again whether one is offered
        self.on_offer: Callable[[], None] = lambda: None
        self.on_game: Callable[[], None] = lambda: None
        self.settle: Callable[[], None] = lambda: None
        self.leaving: str | None = None      # "test" or "practice" while one is taken off the board: its journal is over already
        # a game that must not be left without a question of its own (api_cup.py: a tied knockout game of the Celtics Cup without its
        # shootout, #394): (confirm, game) for 409 ``shootout_open``, None when there is none or ``confirm`` names it. Under the
        # board lock; it may read the save, as Engine.offered does
        self.unsettled: Callable[[str | None], tuple[str, dict] | None] = lambda confirm: None
        reset, apply_preset = self.board.reset, self.board.apply_preset

        def watched(*a, **kw):
            with self.board.lock:
                self._leaves()
                return reset(*a, **kw)

        def mode(key: str, *a, **kw):
            # a mode puts its fresh clock in before its reset: the game that leaves is looked at before that
            with self.board.lock:
                if self.board.find_preset(key) is not None:
                    self._leaves()
                return apply_preset(key, *a, **kw)
        self.board.reset, self.board.apply_preset = watched, mode

    def _leaves(self) -> None:
        """Before the board is reset, under its lock: what is offered after that is asked about again, and no clock position of
        the fresh board goes to its sheet (the hold is on before there is one)."""
        e, b = self.engine, self.board
        if not e.autosave_path:
            return
        practice = self.leaving == "practice" or self.journal.practice_on_board
        real = not practice and self.leaving is None and not b.is_pristine()
        if (real and e.standing(b) != FINISHED) or e.offered(without=self.journal.on_board()) is not None:
            self.on_offer()

    def begun(self, *, draw: bool = False) -> str | None:
        """Names the game that has begun on the board, None when there is none: an untouched board, a mode that is no game, a game
        ended by "Spiel beenden". The panel's own question goes by the same rule (start.js: isPristine, gameEnded). ``draw``:
        a board that has no number yet gets one (as its first save does)."""
        e, b = self.engine, self.board
        with b.lock:
            if e.disco or not e.game_on_board() or (b.phase == "final" and b.final_reason == "end_game"):
                return None
            if draw:
                self.journal.leave()
            n = self.journal.on_board()
            return None if n is None else f"game:{n}"

    def refuse_begun(self, confirm: str | None) -> None:
        """409 ``game_begun`` unless ``confirm`` names the game that has begun on the board. Under the board lock."""
        with self.board.lock:
            token = self.begun(draw=True)
            if token is not None and token not in _named(confirm):
                raise AtStake("game_begun", token, self.engine.summary_of(self.engine.game_payload()))

    def stored(self) -> Offer | None:
        """The offered game that the next game would take the place of and the operator has not given up yet."""
        o = self.engine.offered()
        return None if o is None or not o.at_stake else o

    def _not_begun(self) -> bool:
        """Only then may a question come: nothing has happened on the board, and it is no game that has its place on the card and
        is untouched again (a goal that was taken back). That game was asked about when it began."""
        b = self.board
        return b.is_pristine() and (b.pregame_active or not self.engine.board_is_stored(self.journal.on_board()))

    def _may_ask(self) -> bool:
        """``_not_begun``, and the board holds no practice (it is never stored, #229). Eisdisco and its kinds ask like any other
        board: an action of the game there begins one. ``begins``, ``question`` and so the card ask in the same moments."""
        return not self.journal.practice_on_board and self._not_begun()

    def question(self) -> tuple[dict | None, str | None]:
        """For a route or a page that asks in a dialog of its own: the offered game as GET /api/game/saved describes one, and the
        ``confirm`` value that names it. (None, None): nothing is offered. (game, None): "Spiel beginnen" asks nothing about it
        (nothing is at stake in it, the operator gave it up already, the game on the board has its place, or the board holds a
        practice, where nothing asks). Never answers 409
        and changes nothing; a value that is old by the time it is sent is asked about again."""
        e = self.engine
        with self.board.lock:
            o = e.offered()
            if o is None:
                return None, None
            asks = o.at_stake and self._may_ask()
            return e.offered_summary(o), f"stored:{o.id}" if asks else None

    @contextlib.contextmanager
    def begins(self, confirm: str | None = None, when: Callable[[], bool] = lambda: True) -> Iterator[None]:
        """Around an action of the game on the board, in one hold of the board lock. ``when``: whether this request is such an
        action at all, looked at in that hold."""
        with self.board.lock:
            given, e = None, self.engine
            practice = self.journal.practice_on_board           # never stored (#229)
            if when() and self._may_ask():
                o = self.stored()
                if o is not None:
                    given = o.id
                    if f"stored:{given}" not in _named(confirm):
                        raise AtStake("stored_game", f"stored:{given}", e.summary_of(o.game))
            yield
            if given is not None:
                e.give_up(given)
            self.begun(draw=True)           # the state names it from now on, not only from its first save on: one question
            if not practice and not e.disco and not self.board.is_pristine():
                self.on_game()

    @contextlib.contextmanager
    def replaces(self, confirm: str | None = None, *, waits: bool = False, begun: bool = True,
                 next_game: Callable[[], str | None] | None = None) -> Iterator[None]:
        """Around a change that puts something else on the board. ``waits``: it is no game (Eisdisco), so a game in progress it
        interrupts is asked about once more before the next game (staging case B: Eisdisco in the game, a restart); one the
        horn ended (a tie in a mode with an overtime) is not, the question before the Eisdisco was its one question. Either
        stays on the card. ``begun`` false: the route refuses a board with a game on it by itself. ``next_game``: the change puts
        the next game on the board, so the offered game is asked about now and "Spiel beginnen" asks nothing; the function makes
        the route's own checks first, in the hold, and may name the game on the board when one of its questions was about it."""
        e, j, named = self.engine, self.journal, _named(confirm)
        with e.saving():
            game, over = None, False
            with self.library_lock, self.board.lock:
                if next_game is None:                # (a route of the next game asks that in its own words: next_game)
                    q = self.unsettled(confirm)
                    if q is not None:
                        raise AtStake("shootout_open", *q)
                if next_game is not None:
                    confirm = ",".join(filter(None, (confirm, next_game())))
                if begun:
                    self.refuse_begun(confirm)
                    # also a game that is over (as it ended) and one that is untouched again: its save goes
                    if (e.game_kept() or e.board_is_stored(j.on_board())) and not j.practice_on_board:
                        game, over = e.game_payload(), self.board.phase == "final"
                if next_game is not None:
                    o = e.offered(without=j.on_board())
                    if o is not None and o.at_stake and f"stored:{o.id}" not in named:
                        raise AtStake("stored_game", f"stored:{o.id}", e.summary_of(o.game))
                o = self.stored() if any(t.startswith("stored:") for t in named) else None
                yield
                if o is not None and f"stored:{o.id}" in named:
                    e.give_up(o.id)
                self.begun(draw=True)
            if game is not None:
                e.keep_stored(game)
                o = e.offered()
                if o is not None and o.id == e.save_id(game) and (over or not waits):   # the question named it ("game_begun")
                    e.give_up(o.id)
            e.keep_given()
        self.settle()
