"""Message protocol of the remote data channel: JSON text frames, protocol version 1.

Client to Pi (first message must be ``auth``):
  {"type":"auth","token":"..."}                        -> {"type":"auth","ok":true,"proto":1}, then a state push
  {"type":"cmd","id":"7","cmd":"stop","args":{...}}    -> {"type":"ack","id":"7","ok":true} or ok:false with "error"
  {"type":"ping","t":123.4}                            -> {"type":"pong","t":123.4}
Pi to client: {"type":"state","state":{...}} (same snapshot as the /ws WebSocket) on change.

The dispatcher calls the same Scoreboard methods the HTTP endpoints call and does not touch server.py.
"""

from __future__ import annotations

import hmac
import json
import time
from typing import Any, Callable

from fastapi import HTTPException

from ..engine import Engine
from ..gameguard import AtStake
from ..state import Refused

PROTO = 1
MAX_MESSAGE_BYTES = 4096
POSITION_EVERY_S = 1.0     # a sound position that moved, and nothing else, goes out at most this often


class CommandError(Exception):
    """A refused command; the text goes back in the ack (``code`` too, when the refusal has one)."""

    code: str | None = None
    confirm: str | None = None      # the guard's question (gameguard.py): args {"confirm": ...} of the repeated command


def parse_mmss(value: Any) -> float:
    """mm:ss text or a number of seconds."""
    if isinstance(value, bool):
        raise CommandError("expected mm:ss or seconds")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            if ":" in value:
                m, s = value.strip().split(":")
                return int(m) * 60 + float(s)
            return float(value)
        except ValueError:
            pass
    raise CommandError(f"expected mm:ss or seconds, got {value!r}")


def _num(args: dict, key: str, lo: float, hi: float, default: Any = None, integer: bool = False) -> Any:
    v = args.get(key, default)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise CommandError(f"{key} must be a number")
    if not lo <= v <= hi:
        raise CommandError(f"{key} must be between {lo:g} and {hi:g}")
    if integer and v != int(v):
        raise CommandError(f"{key} must be a whole number")
    return int(v) if integer else v


GAME_EVENT_COMMANDS = frozenset({"goal", "penalty_add", "penalty_edit", "penalty_clear"})   # gated in multi-field mode


class Dispatcher:
    def __init__(self, engine: Engine):
        self.engine = engine
        self.board = engine.board
        self._table: dict[str, Callable[[dict], None]] = {
            "start": self._start, "stop": self._stop, "set_clock": self._set_clock, "goal": self._goal,
            "penalty_add": self._penalty_add, "penalty_edit": self._penalty_edit,
            "penalty_clear": self._penalty_clear,
        }

    def team(self, args: dict) -> str:
        name = args.get("team")
        try:
            self.board.team(name)
        except (ValueError, TypeError, KeyError) as e:
            raise CommandError(f"unknown team {name!r}") from e
        return name

    def run(self, cmd: Any, args: Any) -> None:
        fn = self._table.get(cmd) if isinstance(cmd, str) else None
        if fn is None:
            raise CommandError(f"unknown command {cmd!r}")
        if not isinstance(args, dict):
            raise CommandError("args must be an object")
        try:
            if self.engine.guard is not None and (cmd in ("start", "set_clock") or (cmd == "stop" and args.get("at_game_time") is not None)):
                confirm, e = args.get("confirm"), self.engine       # the game on the board becomes the one to store (#442)
                with e.guard.begins(confirm if isinstance(confirm, str) else None,
                                    when=lambda: cmd != "start" or not (e.disco or e.god.active)):
                    fn(args)
            elif cmd in GAME_EVENT_COMMANDS:   # the multi_field check and the mutation in one hold of the board lock (#217)
                with self.board.lock:
                    fn(args)
            else:
                fn(args)
        except CommandError:
            raise
        except AtStake as e:    # a stored game is still offered (#442): the 409 of the endpoints
            err = CommandError(e.detail["message"])
            err.code, err.confirm = e.code, e.confirm
            raise err from e
        except HTTPException as e:  # any other refusal of the guard's path: an ack with its text (and code), never no ack
            detail = e.detail if isinstance(e.detail, dict) else {"message": str(e.detail)}
            err = CommandError(str(detail.get("message") or "refused"))
            err.code = detail.get("code") if isinstance(detail.get("code"), str) else None
            raise err from e
        except Refused as e:    # multi-field mode (#217): the same code the 409 answers carry
            err = CommandError(str(e))
            err.code = e.code
            raise err from e
        except (ValueError, IndexError, PermissionError) as e:  # board refusals, same cases the endpoints map to 4xx
            raise CommandError(str(e)) from e

    def _start(self, args: dict) -> None:
        with self.board.lock:   # check and start in one hold: god_play checks and sets under this lock too
            if self.engine.god.active:
                raise CommandError("Gott-Modus is on: the game clock cannot start")
            if self.engine.disco:
                name = {"free": "Freier Lauf", "figure": "Eiskunstlauf", "training": "Training"}.get(self.engine.disco_kind, "Eisdisco")
                raise CommandError(f"{name} is on: the game clock cannot start")
            self.board.start_clock()

    def _stop(self, args: dict) -> None:
        """``at_game_time`` (mm:ss or seconds on the displayed clock): stop and show that time. Penalties are not
        rolled back, as with POST /api/clock (manual set never moves penalties)."""
        at = args.get("at_game_time")
        shown = parse_mmss(at) if at is not None else None
        with self.board.lock:
            self.board.stop_clock()
            if shown is not None:
                if not 0 <= shown <= self.board.clock.period_length:
                    raise CommandError("at_game_time outside the period")
                self.board.set_clock_display(shown)

    def _set_clock(self, args: dict) -> None:
        if "display" not in args and "seconds" not in args:
            raise CommandError("give display or seconds")
        shown = parse_mmss(args["display"] if "display" in args else args["seconds"])
        if shown < 0:
            raise CommandError("clock must not be negative")
        self.board.set_clock_display(shown)

    def _goal(self, args: dict) -> None:
        team = self.team(args)
        self.board.refuse_game_events("goal")
        self.board.refuse_in_pregame("goal")
        value = _num(args, "value", 0, 99, integer=True)
        delta = _num(args, "delta", -99, 99, integer=True)
        if value is not None:
            self.board.set_score(team, value)
        elif delta is not None:
            self.board.goal(team, delta)
        else:
            raise CommandError("give delta or value")

    def _penalty_add(self, args: dict) -> None:
        team = self.team(args)
        self.board.refuse_game_events("penalty")
        self.board.refuse_in_pregame("penalty")
        minutes = _num(args, "minutes", 0.01, 10, default=2)
        number = _num(args, "number", 0, 99, integer=True)
        name = args.get("name", "")
        if not isinstance(name, str) or len(name) > 40:
            raise CommandError("name must be text up to 40 characters")
        self.board.add_penalty(team, minutes, number, double=bool(args.get("double", False)), name=name.strip())

    @staticmethod
    def _target(args: dict, required: bool) -> tuple[int | None, tuple | None]:
        """(slot, pid) of the penalty a command names, as /api/penalty/edit and /clear take them (#128): ``slot`` 0..1 or
        ``pid`` [a, b] (the state's ``queued_penalties[].pid``), not both; neither only when not ``required``."""
        slot = _num(args, "slot", 0, 1, integer=True)
        pid = args.get("pid")
        if pid is not None:
            if (not isinstance(pid, (list, tuple)) or len(pid) != 2
                    or any(isinstance(x, bool) or not isinstance(x, int) for x in pid)):
                raise CommandError("pid must be [a, b] as in the state")
            pid = tuple(pid)
        if slot is not None and pid is not None:
            raise CommandError("give slot or pid, not both")
        if required and slot is None and pid is None:
            raise CommandError("give slot or pid")
        return slot, pid

    def _penalty_clear(self, args: dict) -> None:
        """End a penalty: the one in ``slot``, the running or waiting one with ``pid``, else the one with the least
        time (as POST /api/penalty/clear)."""
        team = self.team(args)
        self.board.refuse_game_events("penalty")
        slot, pid = self._target(args, required=False)
        if pid is None:
            self.board.clear_penalty(team, slot)
        else:
            self.board.clear_penalty(team, pid=pid)     # a vanished pid is a ValueError: the refusing ack

    def _penalty_edit(self, args: dict) -> None:
        team = self.team(args)
        self.board.refuse_game_events("penalty")
        self.board.refuse_in_pregame("penalty")      # as POST /api/penalty/edit: it would touch a board no game has begun on (#442)
        slot, pid = self._target(args, required=True)
        remaining = args.get("remaining")
        if remaining is not None:
            remaining = parse_mmss(remaining)
            if not 0 <= remaining <= 1200:
                raise CommandError("remaining must be between 0 and 20:00")
        name = args.get("name")
        if name is not None and (not isinstance(name, str) or len(name) > 40):
            raise CommandError("name must be text up to 40 characters")
        extra = {} if pid is None else {"pid": pid}      # a slot edit calls the board exactly as before
        self.board.edit_penalty(team, slot, remaining=remaining, number=_num(args, "number", 0, 99, integer=True),
                                hold=args.get("hold"), adjust=_num(args, "adjust", -600, 600),
                                set_number=bool(args.get("set_number", False)),
                                name=None if name is None else name.strip(), **extra)


def _without_positions(state: dict) -> str:
    """The state as text without the sound positions, which move on every publish while music plays."""
    snd = state.get("sound")
    if not isinstance(snd, dict):
        return json.dumps(state, separators=(",", ":"))
    music = snd.get("music")
    fx = snd.get("effects")
    snd = {**snd, "music": {k: v for k, v in music.items() if k != "pos_ms"} if isinstance(music, dict) else music,
           "effects": [{k: v for k, v in e.items() if k != "pos_ms"} if isinstance(e, dict) else e for e in fx]
           if isinstance(fx, list) else fx}
    return json.dumps({**state, "sound": snd}, separators=(",", ":"))


class Session:
    """One data channel: auth gate, command handling, state push. Transport-agnostic (``send`` takes a str)."""

    def __init__(self, engine: Engine, dispatcher: Dispatcher, token: str, send: Callable[[str], None],
                 close: Callable[[], None], clock: Callable[[], float] = time.monotonic):
        self.engine, self.dispatcher, self._token = engine, dispatcher, token
        self._send, self._close, self._clock = send, close, clock
        self.authed = False
        self._last_state: str | None = None
        self._last_key: str | None = None
        self._sent_at = -1e9

    def _reply(self, obj: dict) -> None:
        self._send(json.dumps(obj, separators=(",", ":")))

    def push_state(self, state: dict | None = None, force: bool = False) -> None:
        if not self.authed:
            return
        state = state if state is not None else self.engine.state()
        text = json.dumps({"type": "state", "state": state}, separators=(",", ":"))
        if text == self._last_state and not force:   # "on change": the engine republishes every 200 ms
            return
        key = _without_positions(state)
        now = self._clock()
        if force or key != self._last_key or now - self._sent_at >= POSITION_EVERY_S:
            self._last_state, self._last_key, self._sent_at = text, key, now
            self._send(text)

    def on_event(self, event: dict) -> None:
        if event.get("type") == "state":
            self.push_state(event.get("state"))
        elif event.get("type") == "horn" and self.authed:
            self._reply(event)

    def on_message(self, raw: Any) -> None:
        if not isinstance(raw, str) or len(raw) > MAX_MESSAGE_BYTES:
            return self._reject("bad frame")
        try:
            msg = json.loads(raw)
        except ValueError:
            return self._reject("bad json")
        if not isinstance(msg, dict):
            return self._reject("bad message")
        kind = msg.get("type")
        if not self.authed:
            token = msg.get("token")
            if kind != "auth" or not isinstance(token, str) or not hmac.compare_digest(token.encode(), self._token.encode()):
                return self._reject("auth required")
            self.authed = True
            self._reply({"type": "auth", "ok": True, "proto": PROTO})
            return self.push_state(force=True)
        if kind == "ping":
            self._reply({"type": "pong", "t": msg.get("t")})
        elif kind == "cmd":
            ack: dict = {"type": "ack", "id": msg.get("id")}
            try:
                self.dispatcher.run(msg.get("cmd"), msg.get("args", {}))
                ack["ok"] = True
            except CommandError as e:
                ack.update(ok=False, error=str(e))
                if e.code:
                    ack["code"] = e.code
                if e.confirm:
                    ack["confirm"] = e.confirm
            self._reply(ack)
            self.push_state()
        else:
            self._reply({"type": "error", "error": f"unknown type {kind!r}"})

    def _reject(self, why: str) -> None:
        """Before auth: one refusal, then close. After auth: report and keep the channel."""
        if self.authed:
            self._reply({"type": "error", "error": why})
        else:
            self._reply({"type": "auth", "ok": False, "error": why})
            self._close()
