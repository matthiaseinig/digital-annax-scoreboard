"""Game events seen from the scoreboard snapshots (the dict the engine publishes), so state.py stays untouched.

``EventDetector.feed(state)`` compares a snapshot with the one before and returns the events in the order the rules
should handle them. The first snapshot is only remembered (a restart in the middle of a game plays nothing).

Penalties: an event comes only from a newly added penalty, never from one that comes back. The count of penalties in
force (running slots, the queue, the 10-minute rows) must rise, and what rose must not be explained by a restored
penalty: a slot penalty that has already run (remaining clearly below its length) and was not in a slot before, or the
penalty that ``undo_release`` puts back (``last_release`` of that team goes from set to unset).

Jumps (docs/SOUND.md, "Sprünge"): restoring the autosave, importing a game, a reset or a preset change can make scores
and penalties jump. The snapshot carries no game id or restore counter, so a jump is recognised by its shape, with the
clock stopped: something was added (a goal or a penalty) together with something no single operator action changes at
the same time (a team's score up by more than one, both scores up, a score going down, the elapsed time moved while the
clock stood, a period change that is not "next period", another preset). A period change into an intermission or the
final without any goal or penalty (a restored intermission) counts as a jump too. On a jump only the fades
(``clock_start``, ``intermission_end``) are kept; nothing is played.

The game end (issue #349): ``game_end`` comes once per game, when the game is over for good: phase final for any reason
but an abort, and not a tie still waiting for its decision (a tied period end: overtime, a shootout or "Spiel beenden"
follow). A decided period end is the game end (a later "Spiel beenden" changes only the reason). Once it came, a
restore or an import (a jump) or a restart of the process (its first snapshot already final) never brings it back. An
explicit reopen of the ended game (issue #378: "Uhr korrigieren" / "Drittelende rückgängig", or the sudden-death goal
taken back; the snapshot's ``reopens`` rises) arms it again: the reopen itself plays nothing, the next real end plays it
once with the outcome it has then. A new game (the untouched board, or the pregame) clears it too. ``outcome(state)`` tells the consumers (sound, light) the result: "win", "loss" or "tie" seen from the home team.

Every snapshot is fed, in order, as the engine published it (the sound process detects on arrival, so how late the
sound worker gets to it changes nothing). When the server had to drop snapshots on the way (``resync``), the detector
does not guess what happened in the gap: it takes the snapshot as the new baseline and keeps only the fades.
"""

from __future__ import annotations

import logging
from collections import Counter

PERIOD_START_MAX_ELAPSED = 0.5     # the clock starts at (almost) 0:00 elapsed: the first start of a period
FRESH_TOL_S = 1.0                  # a slot penalty that has run less than this looks freshly added
ELAPSED_JUMP_S = 1.0               # elapsed time moved this much while the clock stood: set by hand or a restore
KEEP_ON_JUMP = ("clock_start", "intermission_end")

# Issue #425: the built-in modes of the youth classes (Nachwuchs). The snapshot carries only the mode's key, so this is
# the one place that decides "youth game". A custom mode (``CUSTOM_*``), a Freundschaftsspiel, Hobby, Training and
# every senior mode are not youth: none of them states an age class. U20 plays the normal lists (owner, 2026-12-20).
# The Celtics Cup (stadionuhr/cup.py, #394) follows its classes: CUP_1X20_* are U13 and U15, CUP_U20_1X20_* the U20; its U11 plays U11_TURNIER_*.
# tests/test_sound_youth_lists_425.py classifies every preset, so a new mode cannot be added without a decision.
YOUTH_PRESETS = frozenset({"DEB_U17", "DEB_U15", "DEB_U13", "DEB_U11_D", "DEB_U11_A", "DEB_U9_A", "DEB_U9_B",
                           "DEB_U7", "U11_TURNIER_GRUPPE", "U11_TURNIER_PLATZ", "CUP_1X20_STOP", "CUP_1X20_RUN"})

log = logging.getLogger(__name__)


def youth_game(state: dict | None) -> bool:
    """Is the game in this snapshot a youth game (its mode is one of ``YOUTH_PRESETS``)? No snapshot yet: no."""
    return isinstance(state, dict) and state.get("preset") in YOUTH_PRESETS


def _slots(team: dict) -> list[dict]:
    return [p for p in team.get("penalties", []) if isinstance(p, dict) and (p.get("remaining") or 0) > 0]


def _fp(p: dict) -> tuple:
    return p.get("number"), p.get("length"), p.get("name")


def _total(team: dict) -> int:
    """Penalties in force or waiting: running slots (a 2+2 is one), the queue, the 10-minute rows."""
    return (len(_slots(team)) + (team.get("queued", 0) or 0)
            + sum(1 for m in team.get("misconducts", []) if isinstance(m, (int, float)) and m > 0))


def _view(s: dict) -> dict:
    home, guest = s.get("home", {}), s.get("guest", {})
    clock, tmo, inter = s.get("clock", {}), s.get("timeout", {}), s.get("intermission", {})
    lr = s.get("last_release")
    return {
        "score": (home.get("score", 0), guest.get("score", 0)),
        "pens": (_total(home), _total(guest)),
        "slots": (_slots(home), _slots(guest)),
        "release": lr.get("team") if isinstance(lr, dict) else None,
        "timeout": (bool(tmo.get("active")), tmo.get("team")),
        "running": bool(clock.get("running")), "elapsed": clock.get("elapsed", 0.0) or 0.0,
        "length": clock.get("period_length", 0.0) or 0.0,
        "phase": s.get("phase"), "final_reason": s.get("final_reason"), "period": s.get("period"),
        "preset": s.get("preset"),
        "inter": s.get("phase") == "intermission" and bool(inter.get("active")),
        "resumes": s.get("phase") == "intermission" and bool(inter.get("resumes")),
        "over": game_over(s),
        "fresh": bool(s.get("pristine")) or bool((s.get("pregame") or {}).get("active")),
        "reopens": s.get("reopens") if isinstance(s.get("reopens"), int) else 0,
    }


def game_over(s: dict) -> bool:
    """The game is over for good (issue #349): final for any reason but an abort, and no tie that still waits for its
    decision (the server's ``postgame.pending``; without it: a tied period end with no shootout winner)."""
    if s.get("phase") != "final" or s.get("final_reason") == "aborted":
        return False
    post = s.get("postgame")
    if isinstance(post, dict) and "pending" in post:
        return not post["pending"]
    home, guest = (s.get("home") or {}).get("score", 0), (s.get("guest") or {}).get("score", 0)
    return not (s.get("final_reason") == "period_end" and home == guest
                and not (s.get("shootout") or {}).get("winner"))


def outcome(s: dict) -> str:
    """The result seen from the home team: "win", "loss" or "tie" (a shootout's winner has its goal in the score)."""
    home, guest = (s.get("home") or {}).get("score", 0) or 0, (s.get("guest") or {}).get("score", 0) or 0
    return "win" if home > guest else "loss" if home < guest else "tie"


def _new_penalties(prev: dict, cur: dict, i: int, team: str) -> int:
    added = cur["pens"][i] - prev["pens"][i]
    if added <= 0:
        return 0
    before = Counter(_fp(p) for p in prev["slots"][i])
    restored = 0
    for p in cur["slots"][i]:
        fp = _fp(p)
        if before[fp] > 0:
            before[fp] -= 1
        elif (p.get("remaining") or 0) < (p.get("length") or 0) - FRESH_TOL_S:
            restored += 1                 # has run already and was not in a slot: back from undo_release
    if prev["release"] == team and cur["release"] is None:
        restored = max(restored, 1)       # undo_release, even for a penalty released before it ran
    return max(0, added - restored)


def is_jump(prev: dict, cur: dict) -> bool:
    if cur["running"]:
        return False                      # a restore, reset or preset change always leaves the clock stopped
    up = [cur["score"][i] - prev["score"][i] for i in (0, 1)]
    added = any(d > 0 for d in up) or any(cur["pens"][i] > prev["pens"][i] for i in (0, 1))
    period_jump = cur["period"] != prev["period"] and not (cur["period"] == (prev["period"] or 0) + 1
                                                          and cur["phase"] == "game")
    if not added:
        return period_jump and cur["phase"] in ("intermission", "final")
    return (cur["preset"] != prev["preset"] or any(d > 1 for d in up) or all(d > 0 for d in up) or any(d < 0 for d in up)
            or period_jump or (not prev["running"] and abs(cur["elapsed"] - prev["elapsed"]) > ELAPSED_JUMP_S))


class EventDetector:
    def __init__(self) -> None:
        self.prev: dict | None = None
        self.jumps = 0
        self.ended = False          # this game's end came already (issue #349): never again until a new game

    def feed(self, state: dict, resync: bool = False) -> list[str]:
        cur, prev, self.prev = _view(state), self.prev, _view(state)
        if cur["fresh"]:
            self.ended = False
        if prev is None:
            self.ended = self.ended or cur["over"]       # a restart in the postgame: its end has been
            return []
        out: list[str] = []
        for i, team in enumerate(("home", "guest")):
            if cur["score"][i] > prev["score"][i]:
                out.append(f"goal_{team}")
        for i, team in enumerate(("home", "guest")):
            if _new_penalties(prev, cur, i, team):
                out.append(f"penalty_{team}")
        if cur["timeout"][0] and not prev["timeout"][0] and cur["timeout"][1] in ("home", "guest"):
            out.append(f"timeout_{cur['timeout'][1]}")
        if cur["running"] and not prev["running"]:
            out.append("clock_start")
            # the first start of a period: from 0:00, or Start pressed in the intermission (next period and the
            # clock running in one snapshot, while the elapsed time before was still the old period's)
            if cur["phase"] == "game" and (prev["elapsed"] < PERIOD_START_MAX_ELAPSED
                                           or cur["period"] == (prev["period"] or 0) + 1):
                out.append("period_start")
        if prev["inter"] and not cur["inter"]:
            out.append("intermission_end")
        if prev["phase"] == "game" and cur["phase"] == "intermission":
            if not cur["resumes"]:         # a manual intermission inside a period is no period end
                out.append("period_end")
        elif prev["phase"] != "final" and cur["phase"] == "final" and cur["final_reason"] == "period_end":
            out.append("period_end")
        if cur["reopens"] > prev["reopens"] and not cur["over"]:
            self.ended = False                      # the ended game was reopened (#378): the next end is the real one
        if cur["over"] and not self.ended:          # an aborted game (#207) is never over in this sense: no end sound
            self.ended = True                       # also on a jump or a resync below: the restored end never plays
            out.append("game_end")
        if cur["inter"] and not prev["inter"]:
            out.append("intermission_start")
        if prev["running"] and not cur["running"]:
            out.append("clock_stop")
        if resync:
            kept = [e for e in out if e in KEEP_ON_JUMP]
            if len(kept) < len(out):
                log.info("sound: snapshots were lost on the way: %d events not played", len(out) - len(kept))
            return kept
        if is_jump(prev, cur):
            self.jumps += 1
            kept = [e for e in out if e in KEEP_ON_JUMP]
            if len(kept) < len(out):
                log.info("sound: the game state jumped (restore, import, reset or preset): %d events not played",
                         len(out) - len(kept))
            out = kept
        return out

    @staticmethod
    def in_play(state: dict) -> bool:
        """The clock is stopped inside a period that is under way: the stoppage."""
        v = _view(state)
        return (v["phase"] == "game" and not v["running"] and not v["timeout"][0]
                and 0 < v["elapsed"] < max(0.0, v["length"] - 0.5))
