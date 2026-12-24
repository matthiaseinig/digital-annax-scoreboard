"""The game events of the journal as hockey-online's relay takes them (StadionUhr #63, slice 1; hockey-online #1844).

Two halves, both pure apart from reading the board under its lock (the board itself, stadionuhr/state.py, is not
changed: a penalty row is told apart by its stable ``Penalty.pid``, kept in ``PenaltyRows``):

* ``relay_fields``: when the journal writes a goal or a penalty action, the fields the relay needs that the action's
  arguments do not carry: a penalty's ``kind`` and whether it ``queued``; for a live edit or a clear the ``target`` (the
  ``suj_`` id of the row's ``penalty.start``), whether it ``ended`` and its row ends (``row_ends``); for a goal the
  ``ends`` (the ``penalty.start`` the goal released on the Pi, by the board's own release rule, else None); for a
  revoke the ``target`` (the ``goal.mark`` of the goal act the board took back, none when it took back nothing). The local journal keeps the action's
  own arguments next to them (a player name too).
* ``relay_entry``: the wire frame of a journal entry, or None for one the relay does not take. Only the listed fields
  go out, so a player name never reaches the wire. tk.v1 carries ``period.start`` and ``period.end``; tk.v2 adds the
  types of ``V2_WIRE`` (docs/API.md, "hockey-online relay link"). A natural expiry is not sent, and a goal's release
  travels in ``goal.mark.ends``, never as a ``penalty.end``.
"""
from __future__ import annotations

from datetime import datetime

# local journal type -> wire type (a penalty correction that ended the row is a penalty.end, see relay_entry)
V1_WIRE = {"period.start": "period.start", "period.end": "period.end"}
V2_WIRE = {"goal.mark": "goal.mark", "goal.revoke": "goal.revoke", "penalty.start": "penalty.start",
           "penalty.correct": "penalty.correct", "penalty.clear": "penalty.end", "timeout": "timeout",
           "goalie.change": "goalie.change"}
MAX_GS = 36_000
MAX_NUMBER = 99
EPS = 1e-6


def penalty_kind(minutes: object, double: object = False, misconduct: object = False) -> str | None:
    """The wire kind of one "Strafe" action: 2, 2+2, 2+10, 5 or 10 (5+SD is a panel-only mark: it goes as 5), None for
    a time the relay has no kind for (the API also takes other minutes)."""
    if not isinstance(minutes, (int, float)) or isinstance(minutes, bool):
        return None
    kinds = {(2.0, False, False): "2", (2.0, True, False): "2+2", (2.0, False, True): "2+10",
             (5.0, False, False): "5", (10.0, False, False): "10"}
    return kinds.get((float(minutes), bool(double), bool(misconduct)))


def game_time(board) -> float:
    """Game seconds of the board now as a float (journal.game_seconds without the cut to whole seconds)."""
    elapsed = board.clock.elapsed()
    reg = board._regular_length or board.clock.period_length
    if board.overtime_active or board.period > board.periods:
        base = board.periods * reg + max(0, board.period - board.periods - 1) * board.clock.period_length
    else:
        base = (board.period - 1) * board.clock.period_length
    return base + elapsed


class PenaltyRows:
    """Which ``suj_`` id of a ``penalty.start`` each penalty of the board belongs to, keyed by the board's stable
    ``Penalty.pid`` (#71): the same penalty keeps it through a queue move, a 2+2 second minor, a clock set (the replay
    copies the objects) and an undone release. A row is never forgotten because the board does not show it: a clock
    set back hides a penalty that started later and restores it under the same pid. Rows are dropped only on a new game
    (``reset``), a board import (``reset``) and a new period (``prune``: what is no longer on the board cannot come
    back, a clock set never reaches behind the period's checkpoint). The board gives new pids on an import, so the rows
    travel with the stored game (journal.py ``ROWS_KEY``, #465) and come back through ``restore`` when the journal still
    holds their ``penalty.start`` of that game; any other row has no id, and its edits, clears and goal releases are not
    sent."""

    def __init__(self) -> None:
        self._ids: dict[tuple, str] = {}
        self._goals: dict[int, str] = {}          # the board's action id of a goal -> the id of its goal.mark entry

    def reset(self) -> None:
        self._ids.clear()
        self._goals.clear()

    def goal_entry(self, aid: object) -> str | None:
        return self._goals.get(aid)

    def get(self, pid: object) -> str | None:
        return self._ids.get(pid) if pid is not None else None

    def restore(self, pid: tuple, entry_id: str) -> None:
        """A penalty that came back with the game (journal.py ``attach``, #465) is the row of ``entry_id`` again."""
        self._ids[pid] = entry_id

    def prune(self, board) -> None:
        live = {p.pid for side in ("home", "guest") for p in _objects(board, side) if p.pid is not None}
        self._ids = {k: v for k, v in self._ids.items() if k in live}

    def learn(self, typ: str, entry: dict, before: dict, board) -> None:
        """After the journal wrote ``entry``: a new ``penalty.start`` names the pids the action added; a slot filled
        by hand (``new``) names the pid the board gave it; a new period drops the rows no longer on the board."""
        body = entry.get("body") or {}
        if typ == "penalty.start":
            known = before["pens"].get(body.get("team"), {}).get("pids", set())
            for obj in _objects(board, body.get("team")):
                if obj.pid is not None and obj.pid not in known:
                    self._ids[obj.pid] = entry["id"]
        elif typ == "penalty.correct" and body.get("new") and body.get("kind"):
            slots, slot = _slots(board, body.get("team")), body.get("slot")
            if isinstance(slot, int) and 0 <= slot < len(slots) and slots[slot].pid is not None:
                self._ids[slots[slot].pid] = entry["id"]
        elif typ == "goal.mark":
            known = before["pens"].get(body.get("team"), {}).get("goals", set())
            for aid in _goal_acts(board, body.get("team")) - known:
                self._goals[aid] = entry["id"]
        elif typ == "period.start":
            self.prune(board)


def _slots(board, team: object) -> list:
    t = getattr(board, team, None) if team in ("home", "guest") else None
    return list(t.penalties) if t is not None else []


def _queue(board, team: object) -> list:
    t = getattr(board, team, None) if team in ("home", "guest") else None
    return [p for p in t.queue if not p.ten] if t is not None else []   # a waiting 10 is no penalty row for the relay (#203)


def _objects(board, team: object) -> list:
    return [*_slots(board, team), *_queue(board, team)]


def _goal_acts(board, team: object) -> set:
    """The action ids of the goals of ``team`` the board still holds (stadionuhr/state.py: what a take-back removes)."""
    return {a.aid for a in getattr(board, "_pen_actions", []) if a.op == "goal" and a.kw.get("team") == team}


def penalty_rows(board) -> dict:
    """Per team the penalty slots as (pid, remaining, number, follow) (pid None on a free slot), the waiting penalties
    (``queue``, same tuples) and ``pids`` of every running or queued penalty: the before and after of one action."""
    out = {}
    for side in ("home", "guest"):
        slots = _slots(board, side)
        out[side] = {"slots": [(p.pid if p.remaining > 0 else None, p.remaining, p.number, p.follow) for p in slots],
                     "queue": [(p.pid, p.remaining, p.number, p.follow) for p in _queue(board, side)
                               if p.remaining > 0 and p.pid is not None],
                     "pids": {p.pid for p in _objects(board, side) if p.remaining > 0 and p.pid is not None},
                     "goals": _goal_acts(board, side)}
    return out


def _by_pid(objs: list, pid: object):
    return next((p for p in objs if p.pid is not None and p.pid == pid and p.remaining > 0), None)


def _pid_arg(args: dict) -> tuple | None:
    """The ``pid`` an edit or a clear named its penalty by (#121; the journal keeps it as a list), else None."""
    v = args.get("pid")
    return tuple(v) if isinstance(v, (list, tuple)) else None


def _named_row(pens: dict, pid: tuple) -> tuple | None:
    """The (pid, remaining, number, follow) before the action of the running or waiting penalty with ``pid``."""
    return next((r for r in [*pens.get("slots", []), *pens.get("queue", [])] if r[0] is not None and r[0] == pid), None)


def _cleared_row(rows: list, slot: object) -> tuple | None:
    """The row clear_penalty ends: the slot given, else the running one with the least time (the board's own rule,
    thousandths of a second, the first slot on a tie)."""
    if isinstance(slot, int) and not isinstance(slot, bool):
        r = rows[slot] if 0 <= slot < len(rows) else None
        return r if r is not None and r[1] > 0 else None
    active = [r for r in rows if r[1] > 0]
    return min(active, key=lambda r: round(r[1] * 1000)) if active else None


def _edit_fields(before: dict, args: dict, board, rows: PenaltyRows) -> tuple[dict, str | None]:
    """A live edit of one penalty slot (edit_penalty): its target, whether the edit ended the penalty (time 0 or
    below), its row ends in game seconds (``row_ends``: the end of the running minor, and of the one that follows it on a 2+2) and whether the number changed. Cutting the first minor of a 2+2 moves the
    end of the whole penalty earlier: that is a new end, not an end. A free slot filled by hand gets a new pid from the
    board: that is a new penalty, not an edit of the one that ended (it starts now)."""
    team, slot = args.get("team"), args.get("slot")
    before_slots = before["pens"].get(team, {}).get("slots", [])
    now_slots = _slots(board, team)
    named = _pid_arg(args)
    if named is not None:                 # named by its pid (#121): a waiting penalty, or a running one found by id
        row = _named_row(before["pens"].get(team, {}), named)
        return _changed(row, now_slots, _queue(board, team), board, rows) if row is not None else ({}, None)
    if not (isinstance(slot, int) and not isinstance(slot, bool) and 0 <= slot < len(before_slots)):
        return {}, None
    pid = before_slots[slot][0]
    cur = now_slots[slot]
    if pid is None:
        if cur.remaining > 0 and cur.pid is not None:
            kind = penalty_kind(cur.length / 60, False, False) if cur.length % 60 == 0 else None
            return {"new": True, "kind": kind, "queued": False,
                    **({"number": cur.number} if cur.number is not None else {})}, None
        return {}, None
    return _changed(before_slots[slot], now_slots, _queue(board, team), board, rows)


def _changed(row: tuple, now_slots: list, now_queue: list, board, rows: PenaltyRows) -> tuple[dict, str | None]:
    """What a live edit changed on the penalty ``row`` (its (pid, remaining, number, follow) before the edit). Row ends
    only for a penalty in a slot after the edit: a waiting one has no end the board shows (it starts when a slot frees,
    hockey-online queues it itself), so a time edit of a waiting penalty carries none (#121)."""
    pid, remaining, number, follow = row
    target = rows.get(pid)
    if target is None:
        return {}, None                           # an untracked row (before the link, or after a restore)
    obj = _by_pid(now_slots, pid)
    waiting = _by_pid(now_queue, pid) if obj is None else None
    out: dict = {"ended": obj is None and waiting is None}
    if obj is not None and (abs(obj.remaining - remaining) > EPS or abs(obj.follow - follow) > EPS):
        g = game_time(board)                      # the row ends the board shows now, stored once with the entry
        ends = [g + obj.remaining, g + obj.remaining + obj.follow] if obj.follow > EPS else [g + obj.remaining]
        out["row_ends"] = [max(0, min(MAX_GS, round(x))) for x in ends]
    cur = obj or waiting
    if cur is not None and cur.number != number:
        out["number_changed"] = True
    return out, target


def relay_fields(typ: str, body: dict, before: dict, args: dict, board, rows: PenaltyRows, journal=None) -> tuple[dict, str | None]:
    """(body, target) of one entry the journal is about to write for an action that just happened on ``board``.
    ``before``: the journal's probe before the action (with ``pens``). Entries of other types pass unchanged."""
    if typ == "penalty.start":
        known = before["pens"].get(args.get("team"), {}).get("pids", set())
        queued = any(p.pid is not None and p.pid not in known for p in _queue(board, args.get("team")))
        kind = penalty_kind(args.get("minutes"), args.get("double", False), args.get("misconduct", False))
        return {**body, "kind": kind, "queued": queued}, None
    if typ == "penalty.correct":
        extra, target = _edit_fields(before, args, board, rows)
        return {**body, **extra}, target
    if typ == "penalty.clear":
        pens, named = before["pens"].get(args.get("team"), {}), _pid_arg(args)
        row = _named_row(pens, named) if named is not None else _cleared_row(pens.get("slots", []), args.get("slot"))
        return dict(body), rows.get(row[0]) if row is not None else None
    if typ == "goal.mark":
        rel = getattr(board, "last_release", None)
        ends = rows.get(rel["penalty"].pid) if rel else None
        return ({**body, "ends": ends} if ends else dict(body)), None
    if typ == "goal.revoke":
        # the goal the board took back (the last one entered, by action id), which is not always the Verlauf's last
        # goal (a deleted row, a swapped team); nothing removed (an earlier period, a typed score) sends no revoke
        gone = before["pens"].get(body.get("team"), {}).get("goals", set()) - _goal_acts(board, body.get("team"))
        return dict(body), rows.goal_entry(max(gone)) if gone else None
    if typ == "timeout.undo":
        return dict(body), _last_timeout(journal, body.get("team"))
    return body, None


def _last_timeout(journal, team: object) -> str | None:
    """Issue #370: the ``timeout`` entry a ``timeout.undo`` takes back: the team's latest one that no earlier undo took
    back (a timeout row deleted in the Verlauf still counts: the undo pairs with the timeouts taken, not with the rows on
    screen). None when this game's journal has none (a restored game). The game's entries (``game_entries``): after "Spiel
    fortsetzen" also its timeouts and undos from before the resume, never a timeout of a game in between (#495)."""
    if journal is None:
        return None
    entries = journal.game_entries()
    taken_back = {e.get("target") for e in entries if e["type"] == "timeout.undo"}
    for e in reversed(entries):
        if e["type"] == "timeout" and (e.get("body") or {}).get("team") == team and e["id"] not in taken_back:
            return e["id"]
    return None


# ---- the wire -------------------------------------------------------------------------------------------------------
def _timed(e: dict, period: object = None) -> dict:
    body = {"period": e["period"] if period is None else period, "gs": max(0, min(MAX_GS, int(e["gs"])))}
    if e.get("wall_ok"):
        t = datetime.fromisoformat(e["wall"].replace("Z", "+00:00")).astimezone()
        body["wallClock"] = t.strftime("%H:%M")
    return body


def _jersey(v: object) -> int | None:
    """A player number as the relay takes it (0..99), else None (the Pi's panel and goalie sheet also take up to 999)."""
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_NUMBER else None


def _v2_body(e: dict) -> tuple[str, dict] | None:
    t, b, target = e["type"], e.get("body") or {}, e.get("target")
    team = b.get("team")
    if t == "goal.mark":
        return t, {**_timed(e), "team": team, "ends": b.get("ends")}
    if t == "goal.revoke":
        return (t, {"target": target}) if target else None
    if t == "penalty.start":
        if b.get("kind") is None:
            return None
        return t, {**_timed(e), "team": team, "kind": b["kind"], "number": _jersey(b.get("number")),
                   "queued": bool(b.get("queued"))}
    if t == "penalty.correct" and b.get("new"):          # a slot filled by hand: the penalty starts now
        if b.get("kind") is None:
            return None
        return "penalty.start", {**_timed(e), "team": team, "kind": b["kind"], "number": _jersey(b.get("number")),
                                 "queued": False}
    if t in ("penalty.correct", "penalty.clear"):
        if not target:
            return None
        if t == "penalty.clear" or b.get("ended"):
            return "penalty.end", {"target": target, "gs": max(0, min(MAX_GS, int(e["gs"])))}
        out = {"target": target, "gs": max(0, min(MAX_GS, int(e["gs"])))}
        if b.get("number_changed") and _jersey(b.get("number")) is not None:
            out["number"] = b["number"]
        if b.get("row_ends"):
            out["rowEnds"] = list(b["row_ends"])
        return ("penalty.correct", out) if len(out) > 2 else None
    if t == "timeout":
        return t, {**_timed(e), "team": team}
    if t == "goalie.change":
        number = None if b.get("action") == "empty" else _jersey(b.get("number", b.get("known_number")))
        return t, {**_timed(e), "team": team, "action": b.get("action"), "number": number}
    return None


def relay_entry(e: dict) -> dict | None:
    """The wire frame of a journal entry, None for one the relay does not take (or cannot: a correction without its
    penalty.start, a penalty time without a kind). ``wallClock`` only while the Pi's clock is synchronised."""
    from .horelay.protocol import valid_entry
    t = e["type"]
    if t in V1_WIRE:
        wire, body = t, _timed(e, (e.get("body") or {}).get("period", e["period"]))
    elif t in V2_WIRE:
        got = _v2_body(e)
        if got is None:
            return None
        wire, body = got
    else:
        return None
    if not valid_entry(e["id"], wire, body):
        return None
    return {"t": "entry", "id": e["id"], "epoch": e["epoch"], "seq": e["seq"], "type": wire, "body": body}
