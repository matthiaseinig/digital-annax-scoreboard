"""Game presets.

Values follow hockey-online so both systems agree on
period counts and lengths. overtime_minutes: DEB senior and BEV regular season 5 min (league-rules.ts);
classes without a stated overtime (youth, running time) have 0, the operator still can set one. "running" = running time (Bruttospielzeit): the clock is never stopped for
whistles, only at period end or an explicit pause. It changes nothing in the clock logic here, it tells the
operator how to run the game and sets sensible horn defaults.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    periods: int
    period_minutes: float
    intermission_minutes: float = 15
    running_time: bool = False
    timeouts_per_team: int = 1
    timeout_seconds: int = 30
    shift_horn: bool = False          # default for youth running-time games
    shift_interval_s: int = 60
    count_down: bool = False
    overtime_minutes: float = 5       # default overtime length, 0 = none stated (operator sets minutes)
    intermission_warning_s: int = 0   # horn once, 3 s long, this many seconds before the intermission ends; 0 = off (#253)
    horns: dict | None = None         # custom modes only: {"period_end", "intermission_end", "timeout_end"} switches, None = leave as they are

    def to_dict(self) -> dict:
        d = asdict(self)
        if d["horns"] is None:        # the built-in modes and old custom modes have none
            del d["horns"]
        return d


WARN_S = 180      # the warning horn of the intermission: from U13 upward, never for U11 and smaller (#253)

PRESETS: dict[str, Preset] = {p.key: p for p in [
    Preset("DEB_SENIOR", "DEB Standard 3×20", 3, 20, intermission_warning_s=WARN_S),
    Preset("BEV_BAYERNLIGA", "Bayernliga (BEV)", 3, 20, intermission_minutes=18, intermission_warning_s=WARN_S),
    Preset("DEB_U20", "U20", 3, 20, overtime_minutes=0, intermission_warning_s=WARN_S),
    Preset("DEB_U17", "U17", 3, 20, overtime_minutes=0, intermission_warning_s=WARN_S),
    Preset("DEB_U15", "U15", 3, 20, overtime_minutes=0, intermission_warning_s=WARN_S),
    Preset("DEB_U13", "U13", 3, 20, overtime_minutes=0, intermission_warning_s=WARN_S),
    Preset("DEB_U11_D", "U11 Freundschaftsspiel", 3, 18, overtime_minutes=0),
    Preset("DEB_U11_A", "U11 Kleinfeld", 1, 30, running_time=True, timeouts_per_team=0, shift_horn=True, overtime_minutes=0),
    Preset("DEB_U9_A", "U9 (32 min)", 1, 32, running_time=True, timeouts_per_team=0, shift_horn=True, overtime_minutes=0),
    Preset("DEB_U9_B", "U9 (27 min)", 1, 27, running_time=True, timeouts_per_team=0, shift_horn=True, overtime_minutes=0),
    Preset("DEB_U7", "U7", 1, 24, running_time=True, timeouts_per_team=0, shift_horn=True, overtime_minutes=0),
    Preset("U11_TURNIER_GRUPPE", "U11 Turnier Gruppe", 1, 16, running_time=True, timeouts_per_team=0, shift_horn=True,
           shift_interval_s=60, overtime_minutes=0),
    Preset("U11_TURNIER_PLATZ", "U11 Turnier Platzierung", 1, 24, running_time=True, timeouts_per_team=0, shift_horn=True,
           shift_interval_s=60, overtime_minutes=0),
    # Tournament games of one period, counting up. The keys keep their names from 2.0: a stored game, the settings per mode and
    # the way back to 2.0 know them. The U20 has keys of its own because the key alone decides about the youth songs
    # (sound/events.py YOUTH_PRESETS).
    Preset("CUP_1X20_STOP", "Turnier 1×20 Stoppzeit", 1, 20, timeouts_per_team=0, overtime_minutes=0),
    Preset("CUP_1X20_RUN", "Turnier 1×20 durchlaufend", 1, 20, running_time=True, timeouts_per_team=0, overtime_minutes=0),
    Preset("CUP_U20_1X20_STOP", "U20 Turnier 1×20 Stoppzeit", 1, 20, timeouts_per_team=0, overtime_minutes=0),
    Preset("CUP_U20_1X20_RUN", "U20 Turnier 1×20 durchlaufend", 1, 20, running_time=True, timeouts_per_team=0, overtime_minutes=0),
    Preset("FRIENDLY", "Freundschaftsspiel", 3, 20, intermission_warning_s=WARN_S),
    Preset("FRIENDLY_SHORT", "Freundschaftsspiel kurz", 3, 15, intermission_warning_s=WARN_S),
    Preset("HOBBY_2X30", "Hobby 2×30", 2, 30, intermission_minutes=5, intermission_warning_s=WARN_S),
    Preset("TRAINING", "Training (Wechselhupe)", 1, 60, running_time=True, timeouts_per_team=0, shift_horn=True,
           count_down=True, overtime_minutes=0),
]}

DEFAULT_PRESET = "DEB_SENIOR"
TOURNAMENT_1X20 = ("CUP_1X20_STOP", "CUP_1X20_RUN", "CUP_U20_1X20_STOP", "CUP_U20_1X20_RUN")    # new in 1.9.8 (resume.py)
