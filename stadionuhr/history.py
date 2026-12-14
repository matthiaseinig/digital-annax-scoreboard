"""The Spielverlauf rows: the local journal's entries of the current game plus
hockey-online's rows from the game copy, in hockey-online's timeline layout (period, time played in the period, team,
number and name). Pure: entries and copy in, rows out.

Local rows are goals, penalties, timeouts, goalkeeper changes and the period marks; their status in P1 is ``local``
("nur lokal"). A correction from the row sheet is a journal entry of its own (``row.correct`` with ``target``, ``gs``,
``team``, ``number``; ``row.delete``) and is applied here, so the journal stays append-only; the board is not changed by
it. ``goal.scorer`` (``target`` the goal, body ``scorer`` and ``assists``, numbers) sets or, with ``scorer`` null, clears a
goal's scorer and assists; the latest entry wins, in order with ``row.correct``'s ``number``; the board score is never
touched. ``goal.revoke`` hides the team's latest goal. hockey-online rows (status ``ho``) come from the live snapshot when the
game is published, else from the HockeyData report. Names are looked up by number in the copy's lineups at build time,
never stored in the journal.
"""
from __future__ import annotations

from datetime import datetime

from .wallclock import TZ

ROW_TYPES = {"goal.mark": "goal", "penalty.start": "penalty", "timeout": "timeout", "goalie.change": "goalie",
             "period.start": "period", "period.end": "period", "game.end": "end"}


def mmss(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60:02d}:{s % 60:02d}"


def _period_num(p: object) -> int | None:
    if isinstance(p, int):
        return p
    if isinstance(p, str) and p.isdigit():
        return int(p)
    return None


_OT = ("OT", "VL", "ZV")                # overtime labels (English, German "Verlaengerung")
_SO = ("SO", "PS", "ES", "GWS")         # shootout labels: after everything else of the game


def _sort_period(r: dict, regular: int) -> int:
    """Period order of a row: its number; a hockey-online overtime label is the period after the regular ones, a
    shootout label comes last; any other label comes after the local rows at the same game second."""
    n = _period_num(r.get("period"))
    if n is not None:
        return n
    label = r.get("period")
    if r.get("source") != "ho" or not isinstance(label, str):
        return 0                        # a local row always has a number; 0 only guards a malformed one
    head = label.strip().upper().rstrip("0123456789")
    if head in _OT:
        return regular + (int(label.strip()[len(head):] or 1))
    if head in _SO:
        return 99
    return 98


def _names(copy: dict | None) -> dict:
    out = {}
    for side in ("home", "guest"):
        for p in ((copy or {}).get("lineups") or {}).get(side, []):
            if p.get("n") is not None and p.get("name"):
                out[(side, p["n"])] = p["name"]
    return out


def _tod(e: dict) -> str | None:
    """The wall clock time of day (HH:MM, the board's Europe/Berlin) of an entry, the time hockey-online shows on its start and end marks;
    None when the board's clock was not set (``wall_ok`` false)."""
    if not e.get("wall_ok") or not e.get("wall"):
        return None
    try:
        return datetime.fromisoformat(str(e["wall"]).replace("Z", "+00:00")).astimezone(TZ).strftime("%H:%M")
    except ValueError:
        return None


def local_rows(entries: list[dict], period_s: float) -> list[dict]:
    rows: dict[str, dict] = {}
    order: list[str] = []
    game_started = False
    for e in entries:
        t, b = e["type"], e.get("body") or {}
        if t in ROW_TYPES:
            kind = ROW_TYPES[t]
            row = {"id": e["id"], "source": "local", "kind": kind, "type": t, "side": b.get("team"),
                   "period": e["period"], "gs": e["gs"], "elapsed": e["elapsed"], "n": b.get("number"),
                   "minutes": b.get("minutes"), "pen_kind": b.get("kind"), "action": b.get("action"), "reason": b.get("reason"), "assists": [], "status": "local",
                   "seq": e["seq"], "tod": _tod(e)}
            rows[e["id"]] = row
            order.append(e["id"])
            if t == "period.start" and e["period"] == 1 and not game_started:      # the first period's start is also the game's start (hockey-online: "Spielbeginn")
                game_started = True
                gid = e["id"] + ".game"
                rows[gid] = {**row, "id": gid, "type": "game.start"}
                order.append(gid)
        elif t == "goal.revoke" and e.get("target") in rows:
            rows[e["target"]]["deleted"] = True              # the goal the board took back, even when its row was already deleted (#282)
        elif t == "goal.revoke":                                   # no target, or one this list never had: the team's latest goal, as before
            for rid in reversed(order):
                r = rows.get(rid)
                if r and r["kind"] == "goal" and r["side"] == b.get("team") and not r.get("deleted"):
                    r["deleted"] = True
                    break
        elif t == "row.correct" and e.get("target") in rows:
            r = rows[e["target"]]
            if isinstance(b.get("gs"), int):
                delta = b["gs"] - r["gs"]
                r["gs"], r["elapsed"] = b["gs"], max(0.0, min(period_s, r["elapsed"] + delta))
            if b.get("team") in ("home", "guest"):
                r["side"] = b["team"]
            if "number" in b:
                r["n"] = b["number"]
        elif t == "goal.scorer" and e.get("target") in rows and rows[e["target"]]["kind"] == "goal":
            r = rows[e["target"]]
            r["n"] = b.get("scorer")
            r["assists"] = [{"n": n} for n in (b.get("assists") or []) if isinstance(n, int)] if r["n"] is not None else []
        elif t == "period.reopen":
            # "Drittelende rückgängig" / "Uhr korrigieren" (#378): that period's end (and the game end written with it) did
            # not happen; the period's real end comes later as an entry of its own
            ends = []
            for rid in reversed(order):
                r = rows.get(rid)
                if r and not r.get("deleted") and r["type"] == "game.end":
                    ends.append(r)
                elif r and not r.get("deleted") and r["type"] == "period.end" and r["period"] == e["period"]:
                    for x in (*ends, r):
                        x["deleted"] = True
                    break
        elif t in ("row.delete", "timeout.undo") and e.get("target") in rows:
            rows[e["target"]]["deleted"] = True              # timeout.undo: the timeout taken back on the panel (#370)
    out = [rows[i] for i in order if not rows[i].get("deleted")]
    empty = {"home": False, "guest": False}        # a goalie "in" after the team's "empty" is "Zurück ins Tor", else a plain change (#301)
    for r in out:
        if r["kind"] == "goalie" and r["side"] in empty:
            r["back"] = r["action"] != "empty" and empty[r["side"]]
            empty[r["side"]] = r["action"] == "empty"
    return out


def ho_rows(copy: dict | None, period_s: float) -> list[dict]:
    if not copy:
        return []
    ev = copy.get("events") or {}
    src = ev.get("live") if copy.get("published") else None
    if not src:
        src = ev.get("report") or ev.get("live") or []
    plen = ((copy.get("live") or {}).get("period_s") or (copy.get("report") or {}).get("period_s") or period_s)
    out = []
    for i, e in enumerate(src):
        p = _period_num(e.get("period"))
        elapsed = e["gs"] - (p - 1) * plen if p else e["gs"] % plen
        out.append({"id": f"ho_{e.get('kind')}_{e.get('id') or i}", "source": "ho", "kind": e.get("kind"), "type": None,
                    "side": e.get("side"), "period": p or e.get("period"), "gs": e["gs"], "elapsed": max(0, elapsed),
                    "n": e.get("n"), "name": e.get("name") or "", "minutes": (e.get("seconds") or 0) / 60 or None,
                    "pen_kind": None, "action": e.get("action"), "offence": e.get("offence"), "score": e.get("score"),
                    "assists": e.get("assists") or [], "status": "ho"})
    return out


def build(entries: list[dict], copy: dict | None, period_s: float, more_names: dict | None = None) -> list[dict]:
    """All rows, game order (oldest first); the panel shows newest first by default. ``more_names``: {(side, number):
    name} of another source (the relay's rosters, #335); the copy's lineups win where both name a number."""
    names = {**(more_names or {}), **_names(copy)}
    rows = local_rows(entries, period_s) + ho_rows(copy, period_s)
    for r in rows:
        r["clock"] = mmss(r["elapsed"])
        if r["source"] == "local":
            r["name"] = names.get((r["side"], r["n"]), "") if r["n"] is not None else ""
            r["assists"] = [{"n": a["n"], "name": names.get((r["side"], a["n"]), "")} for a in r["assists"]]
    # at the same game second: period by period, and in a period its start, the events, its end, the game end (period
    # 1 ends at 1200 before period 2 starts at 1200)
    edge = {"game.start": -1, "period.start": 0, "period.end": 2, "game.end": 3}
    regular = ((copy or {}).get("live") or {}).get("periods") or ((copy or {}).get("report") or {}).get("periods") or 3
    rows.sort(key=lambda r: (r["gs"], _sort_period(r, regular), edge.get(r.get("type"), 1),
                             r["seq"] if r.get("seq") is not None else float("inf")))   # not on the card yet: last
    score = {"home": 0, "guest": 0}          # the running score of the local goals (the journal stores none), in game order
    for r in rows:
        if r["source"] == "local" and r["kind"] == "goal" and r["side"] in score:
            score[r["side"]] += 1
            r["score"] = f"{score['home']}:{score['guest']}"
    return rows
