"""Goal light rules for this rink, pure (no I/O, no clock of its own): docs/LIGHTS.md, "Rules".

Owner rule (2026-11-22). The two goal lights are the Touch buttons "Tor Links" (Wertach) and "Tor Rechts" (Waldstr.),
same bank, so at most one runs.

* The home team defends LEFT in period 1, RIGHT in period 2, LEFT in period 3: the start side in odd periods, the
  other side in even ones. Overtime is played like the last regular period (period 3), or on the other side when
  ``ot_side`` is "switch". ``home_starts_left`` False ("Heim spielt im 1. Drittel rechts") flips every period.
* A home goal is scored on the goal the home team attacks (RIGHT in P1/P3/OT, LEFT in P2); a guest goal on the
  other one.
* Home goal: "Torjubel" (role ``celebration``) for ``celebration_s``, then the goal light of the scored goal until
  the next faceoff (``clock_start``), at most ``goal_light_cap_s``, then off. Guest goal: the goal light only (when
  ``guest_goal_light``). A new goal replaces a running sequence; a faceoff ends it.
* Home win (issue #349, the game end of ``sound/events.py``, once per game): "Torjubel" for ``WIN_CELEBRATION_S``, then
  off (no goal light: no faceoff follows). Only with ``home_celebration``, like a home goal; the same blocks apply. A
  Torjubel that already runs (a sudden-death or shootout goal in the same snapshot) stays on and ends with the win's.

``GoalRules`` returns actions ``("on"|"off", role)``; the service maps roles to Touch buttons and decides what may be
sent (ownership, late drop). Ported from hockey-online's Daslight analyser with the owner's
side convention.
"""

from __future__ import annotations

import copy
from typing import Any

from ..sound.events import outcome

LEFT, RIGHT = "left", "right"
CELEBRATION = "celebration"
GOAL_ROLE = {LEFT: "goal_left", RIGHT: "goal_right"}
GOAL_PARTNER = {"goal_left": "goal_right", "goal_right": "goal_left"}   # same Daslight bank: one on switches the other off
# ``light_center`` is display-only: the centre light over the faceoff circle on the Licht page's rink; no rule presses it.
# ``bench_home`` (Strafbank Heim) is manual only too: the home penalty bench light, switched by a tap on the Licht page's rink (#107).
# The hall light is no Daslight role any more: it is a Shelly relay behind the wall switch of
# the speaker booth, see shelly.py. A stored ``hall_light`` mapping of an older version is dropped when the settings load.
ROLES = ("celebration", "goal_left", "goal_right", "cue_intro", "cue_valhalla", "cue_warriors_par", "cue_warriors_mh",
         "light_center", "bench_home")
CUE_ROLES = ("cue_intro", "cue_valhalla", "cue_warriors_par", "cue_warriors_mh")
# Labels on the rink's Touch page (show 20261010_erste_neu); a role without a picked button is matched by label.
DEFAULT_LABELS = {"celebration": "Torjubel", "goal_left": "Tor Links", "goal_right": "Tor Rechts",
                  "cue_intro": "Intro", "cue_valhalla": "Valhalla Callin", "cue_warriors_par": "Warrios Call",
                  "cue_warriors_mh": "Warriors Call", "light_center": "Mitte",
                  "bench_home": "Strafbank Heim"}
# The show each mode expects on the Daslight PC (issue #243), per mode "game" or "disco"; an admin setting ``expected_show``.
EXPECTED_SHOW_DEFAULTS = {"game": "20261010_erste_neu", "disco": "Eisdisco"}
# Roles the light check of a game looks for (the Torjubel, both goal lights, the centre light, the bench light).
GAME_CHECK_ROLES = ("celebration", "goal_left", "goal_right", "light_center", "bench_home")
# Game modes that use the light unless the admin switched them off (settings ``presets``): the Celtics senior games.
LIGHT_PRESETS = ("DEB_SENIOR", "BEV_BAYERNLIGA", "FRIENDLY", "FRIENDLY_SHORT")
TIME_LIMITS = {"celebration_s": (1.0, 60.0), "goal_light_cap_s": (5.0, 300.0)}
DEFAULT_TIMES = {"celebration_s": 8.0, "goal_light_cap_s": 60.0}
WIN_CELEBRATION_S = 5.0      # the Torjubel of a home win (owner 2026-12-12, issue #349)
# Owner 2026-11-27 (#110) had every game preset off by default; since #243 the Celtics senior modes (LIGHT_PRESETS) use the
# light by default, every other mode only when the admin switched it on (settings "presets"), see preset_enabled.

Action = tuple[str, str]


def default_settings() -> dict:
    return {"auto": False, "home_starts_left": True, "ot_side": "last", "home_celebration": True,
            "home_goal_light": True, "guest_goal_light": True, "times": dict(DEFAULT_TIMES), "presets": {},
            "expected_show": dict(EXPECTED_SHOW_DEFAULTS)}


def clean_times(times: dict) -> dict:
    out = dict(DEFAULT_TIMES)
    for k, (lo, hi) in TIME_LIMITS.items():
        v = times.get(k) if isinstance(times, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = float(min(hi, max(lo, v)))
    return out


def clean_expected_show(raw: Any) -> dict:
    out = dict(EXPECTED_SHOW_DEFAULTS)
    if isinstance(raw, dict):
        for k in out:
            v = raw.get(k)
            if isinstance(v, str) and v.strip():
                out[k] = v.strip()[:80]
    return out


def show_key(name: str) -> str:
    """A show name as compared: case-insensitive, without a trailing "*" (Daslight marks unsaved changes) and without
    the ".dvc" suffix, in either order."""
    s = name.strip().rstrip("*").strip().casefold()
    if s.endswith(".dvc"):
        s = s[:-4].strip()
    return s.rstrip("*").strip()


def show_matches(loaded: str | None, expected: str | None) -> bool | None:
    """Is the loaded show the expected one? None when it cannot be told (Daslight reports no show name, or none is expected)."""
    if not isinstance(loaded, str) or not loaded.strip() or not isinstance(expected, str) or not expected.strip():
        return None
    return show_key(loaded) == show_key(expected)


def other(side: str) -> str:
    return RIGHT if side == LEFT else LEFT


def home_defends(period: int, periods: int, home_starts_left: bool = True, ot_side: str = "last",
                 overtime: bool = False) -> str:
    start = LEFT if home_starts_left else RIGHT
    regular = max(1, int(periods or 1))
    p = int(period or 1)
    if overtime or p > regular:
        last = start if regular % 2 == 1 else other(start)
        return other(last) if ot_side == "switch" else last
    return start if p % 2 == 1 else other(start)


def scored_side(team: str, period: int, periods: int, home_starts_left: bool = True, ot_side: str = "last",
                overtime: bool = False) -> str:
    """The goal a goal of ``team`` goes into: the one the other team defends."""
    home = home_defends(period, periods, home_starts_left, ot_side, overtime)
    if team == "home":
        return other(home)
    if team == "guest":
        return home
    raise ValueError(f"unknown team {team!r}")


def _overtime(state: dict) -> bool:
    ot = state.get("overtime")
    return bool(isinstance(ot, dict) and ot.get("active"))


def side_for(team: str, state: dict, settings: dict) -> str:
    return scored_side(team, state.get("period") or 1, state.get("periods") or 3,
                       bool(settings.get("home_starts_left", True)), settings.get("ot_side", "last"), _overtime(state))


def side_view(state: dict, settings: dict) -> dict:
    """What the Licht page draws: the period, whether it is overtime, the goal each team scores on."""
    period, periods = state.get("period") or 1, state.get("periods") or 3
    ot = _overtime(state) or period > periods
    return {"period": period, "periods": periods, "overtime": ot,
            "home_defends": home_defends(period, periods, bool(settings.get("home_starts_left", True)),
                                         settings.get("ot_side", "last"), ot),
            "home_scores": side_for("home", state, settings), "guest_scores": side_for("guest", state, settings)}


def preset_enabled(settings: dict, preset: str | None) -> bool:
    """Does a game of this preset use the light? The admin's per-mode switch (settings ``presets``) wins; without one the
    senior game modes (Celtics: Senioren, Bayernliga, the friendlies) do and everything else (youth, Hobby, Training,
    custom modes) does not (issue #243). The light check before "Spiel beginnen" asks the same."""
    chosen = (settings.get("presets") or {}).get(preset or "")
    if isinstance(chosen, bool):
        return chosen
    return (preset or "") in LIGHT_PRESETS


def auto_block(settings: dict, state: dict) -> str | None:
    """Why automatic light is off for this snapshot: "off" (master switch), "disco" (Eisdisco, free skating),
    "pregame" (before the first faceoff), "postgame" (after the game, once the board shows the postgame display),
    "shootout", "preset" (disabled for this game preset), or None (rules apply).

    Postgame blocks only from ``postgame.board`` on (the final time has been visible for the postgame delay): a goal in
    the last seconds that the operator enters just after the end horn still gets its light, like a sudden-death goal."""
    if not settings.get("auto"):
        return "off"
    disco = state.get("disco")
    if isinstance(disco, dict) and disco.get("active"):
        return "disco"
    pre, post = state.get("pregame"), state.get("postgame")
    if isinstance(pre, dict) and pre.get("active"):
        return "pregame"
    if state.get("phase") == "final" and isinstance(post, dict) and post.get("board"):
        return "postgame"
    so = state.get("shootout")
    if state.get("phase") == "shootout" or (isinstance(so, dict) and so.get("active")):
        return "shootout"
    if not preset_enabled(settings, state.get("preset")):
        return "preset"
    return None


class GoalRules:
    """The running goal sequence: ``{"team", "side", "stage": "celebration"|"light", "until", "light_on"}``."""

    def __init__(self) -> None:
        self.seq: dict[str, Any] | None = None
        self._cap = DEFAULT_TIMES["goal_light_cap_s"]
        self._light = True

    def active(self) -> dict | None:
        return copy.deepcopy(self.seq)

    def next_due(self) -> float | None:
        return self.seq["until"] if self.seq else None

    def cancel(self) -> list[Action]:
        """Everything the sequence switched on, off (faceoff, Licht aus, a new goal, master switch off)."""
        seq, self.seq = self.seq, None
        if not seq:
            return []
        if seq["stage"] == "celebration":
            return [("off", CELEBRATION)]
        return [("off", GOAL_ROLE[seq["side"]])]

    def on_event(self, event: str, state: dict, settings: dict, now: float) -> list[Action]:
        if event == "clock_start":
            return self.cancel()
        if event == "game_end":
            return self._win(state, settings, now)
        if event not in ("goal_home", "goal_guest"):
            return []
        team = event[5:]
        times = clean_times(settings.get("times") or {})
        side = side_for(team, state, settings)
        out = self.cancel()
        self._cap = times["goal_light_cap_s"]
        if team == "home":
            self._light = bool(settings.get("home_goal_light", True))
            if settings.get("home_celebration", True):
                self.seq = {"team": team, "side": side, "stage": "celebration", "until": now + times["celebration_s"]}
                return [*out, ("on", CELEBRATION)]
            if not self._light:
                return out
        elif not settings.get("guest_goal_light", True):
            return out
        self.seq = {"team": team, "side": side, "stage": "light", "until": now + self._cap}
        return [*out, ("on", GOAL_ROLE[side])]

    def _win(self, state: dict, settings: dict, now: float) -> list[Action]:
        if outcome(state) != "win" or not settings.get("home_celebration", True):
            return []
        self._light = False                         # the game is over: no goal light after the Torjubel
        seq = self.seq
        if seq and seq["stage"] == "celebration":   # already on (a sudden-death or shootout goal): it ends with the win's
            self.seq = {**seq, "until": now + WIN_CELEBRATION_S}
            return []
        out = self.cancel()
        self.seq = {"team": "home", "side": side_for("home", state, settings), "stage": "celebration",
                    "until": now + WIN_CELEBRATION_S}
        return [*out, ("on", CELEBRATION)]

    def tick(self, now: float) -> list[Action]:
        seq = self.seq
        if not seq or now < seq["until"]:
            return []
        if seq["stage"] == "celebration":
            out: list[Action] = [("off", CELEBRATION)]
            if self._light:
                self.seq = {**seq, "stage": "light", "until": now + self._cap}
                out.append(("on", GOAL_ROLE[seq["side"]]))
            else:
                self.seq = None
            return out
        self.seq = None
        return [("off", GOAL_ROLE[seq["side"]])]
