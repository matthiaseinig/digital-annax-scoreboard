"""HTTP API, WebSocket and web UI."""

from __future__ import annotations

import asyncio
import contextlib
import copy
import datetime as dt
import hashlib
import io
import json
import logging
import os
import re
import socket
import threading
import time
import unicodedata
from pathlib import Path
from typing import Annotated, Callable, Literal

import segno
from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator
from starlette.concurrency import run_in_threadpool

from . import crests, hdindex, hdkey, modememory, protocol, teams
from . import signage as signage_mod
from . import signage_link as signage_link_mod
from .ho import parse as ho_parse
from .ho import venue as hovenue
from .display_power import DisplayPower
from .display_rotation import ALLOWED as ALLOWED_ROTATIONS, DisplayRotation, check_rotation
from .auth import ADMIN_COOKIE, OP_COOKIE, OVERRIDE_PAIR_WINDOW_S, Auth, Identity, device_name, install_log_redaction, lan_ip
from .capture import read_any
from . import eismeister_link
from .web_assets import PanelFiles, RevalidatedFiles, build_id, versioned_html
from .config import Config, last_minute_interval_s
from .engine import BoardTimeRefused, Engine, Offer
from .gameguard import GameGuard, confirmation
from .gameteams import GameTeams
from . import linetest
from .linetest import ends_test
from .presets import DEFAULT_PRESET, PRESETS, Preset
from .resume import Resume
from .clubcolors import HOME_CLUB_COLORS, home_club_colors, is_home_team
from .state import DEFAULT_TEAM_COLORS, Refused
from .testmode import TEXT as TEST_MODE_TEXT, TestMode, TestModeActive
from .wallclock import WallClock

WEB = Path(__file__).parent / "web"
INVISIBLE_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})     # control, format (bidi, zero width), line and paragraph separators


class ClockSet(BaseModel):
    seconds: float | None = Field(None, ge=0)
    display: str | None = Field(None, description="mm:ss")
    count_down: bool | None = None
    period_length: float | None = Field(None, gt=0, le=99 * 60 + 59)   # the board shows at most 99:59
    confirm: str | None = Field(None, max_length=200)      # the guard's question was answered (gameguard.py, #442)


class UndoEnd(BaseModel):
    """#378 "Uhr korrigieren": the corrected time in the same step, as the clock shows it (like ClockSet)."""
    seconds: float | None = Field(None, ge=0)
    display: str | None = Field(None, description="mm:ss")


class ScoreChange(BaseModel):
    team: str
    delta: int | None = None
    value: int | None = Field(None, ge=0, le=99)  # two digits on the board


class PeriodSet(BaseModel):
    value: int = Field(ge=0, le=9)  # small single digit between the scores
    confirm: str | None = Field(None, max_length=200)      # the guard's question was answered (gameguard.py, #442)


class PenaltyAdd(BaseModel):
    team: str
    minutes: float = Field(2, gt=0, le=10)
    number: int | None = Field(None, ge=0, le=99)
    double: bool = Field(False, description="2+2: both minors in one row, the second starts when the first ends")
    name: str = Field("", max_length=40, description="optional player name, never sent to the board")
    misconduct: bool = Field(False, description="2+10 in one action: also a 10-min misconduct for the same player that "
                                                "starts when this penalty is served (chained even without a number)")
    slot: StrictInt | None = Field(None, ge=0, le=1, description="put the minor on exactly this (free) penalty clock, 0 or 1 "
                                                           "(a tap on an empty row); 409 when it is taken; not for a 10")


class PenaltySet(BaseModel):
    team: str
    slot: int = Field(ge=0, le=1)
    number: int | None = Field(None, ge=0, le=99)
    minutes: float = Field(2, ge=0, le=10)


PID_DESC = ("the penalty's stable id from the snapshot (``queued_penalties[].pid``, #121): names a waiting penalty "
            "(the reserve row), which has no slot; give it instead of ``slot``")


class PenaltyEdit(BaseModel):
    team: str
    slot: int | None = Field(None, ge=0, le=1, description="the slot (0, 1); or give ``pid``")
    pid: list[int] | None = Field(None, min_length=2, max_length=2, description=PID_DESC)
    remaining: str | float | None = Field(None, description="mm:ss or seconds, 0 clears the slot")
    adjust: float | None = Field(None, ge=-600, le=600, description="seconds to add or subtract")
    number: int | None = Field(None, ge=0, le=99)
    set_number: bool = False
    hold: bool | None = None
    name: str | None = Field(None, max_length=40, description="player name, empty string clears it")


class MisconductEdit(BaseModel):
    team: str
    row: int = Field(ge=0, le=1, description="0 = lamp 1 (row 1), 1 = lamp 2 (row 2)")
    remaining: str | float | None = Field(None, description="mm:ss or seconds, 0 clears the row")
    adjust: float | None = Field(None, ge=-600, le=600)
    number: int | None = Field(None, ge=0, le=99)
    set_number: bool = False
    name: str | None = Field(None, max_length=40)


class MisconductClear(BaseModel):
    team: str
    row: int = Field(ge=0, le=1)


class OvertimeStart(BaseModel):
    minutes: float | None = Field(None, gt=0, le=30, description="default: the preset's overtime, else 5")
    sudden_death: bool = True
    confirm: str | None = Field(None, max_length=200)      # the guard's question was answered (gameguard.py, #442)


class ShootoutAttempt(BaseModel):
    team: str
    scored: bool


class ShootoutFinish(BaseModel):
    winner: str


class AutoRelease(BaseModel):
    on: bool


class PenaltyClear(BaseModel):
    team: str
    slot: int | None = Field(None, ge=0, le=1, description="none (and no pid): the running penalty with the least time")
    pid: list[int] | None = Field(None, min_length=2, max_length=2, description=PID_DESC)


class TeamOnly(BaseModel):
    team: str


class TenMin(BaseModel):
    team: str
    on: bool


class LogoUrl(BaseModel):
    url: str = Field(min_length=8, max_length=500)


class CrestUrl(BaseModel):
    url: str = Field(min_length=8, max_length=500)


class CrestPick(BaseModel):
    id: str


class TeamBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(None, max_length=teams.NAME_MAX)       # empty or null = back to the default label (Heim, Gast)
    short: str | None = Field(None, max_length=teams.SHORT_MAX)
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")     # "#rrggbb"; omitted or null = unchanged
    ho_team_id: str | None = Field(None, max_length=64)  # set once hockey-online links the team (docs/REMOTE-WEBRTC.md)
    # which jersey the team plays in this game: the club's home or away colour from the library, or a colour only for this
    # game ("custom"). A ``color`` without ``jersey`` is a colour of this side only: on a club from the library it is the
    # one-game colour ("custom"), the library is never changed by it.
    jersey: Literal["home", "away", "custom"] | None = None
    # no library field here (422 when sent): club data changes only by PATCH /api/teams/{club_id} (TeamLibEdit)


class TeamLibEdit(BaseModel):
    """The explicit library edit of one club by its id ("In der Bibliothek speichern", "Farbe als ... speichern"):
    only the fields sent change. ``color_home`` / ``color_away`` are the club's jersey colours. null is refused."""
    model_config = ConfigDict(extra="forbid")
    short: str | None = Field(None, max_length=teams.SHORT_MAX)
    abbr: str | None = Field(None, max_length=teams.ABBR_MAX)                  # hockeydata abbreviation (Türkheim = TUR)
    aliases: list[Annotated[str, Field(max_length=teams.ALIAS_MAX)]] | None = Field(None, max_length=teams.ALIASES_MAX)
    color_home: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    color_away: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")


class TokenNew(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=40, pattern=r"\S")


class TeamPick(BaseModel):
    id: str


class DiscardBody(BaseModel):
    """"Verwerfen" (DELETE /api/game/saved, #233): what the question showed. ``id``: the ``id`` of GET /api/game/saved;
    ``live``: its ``on_board`` (the question said the game on the board goes). A request without a body states
    ``live: false`` and no id."""
    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(default=None, max_length=64)
    live: bool = False


class BeginBody(BaseModel):
    """"Spiel beginnen"; ``override``: begin although hockey-online is not Live ("Trotzdem beginnen")."""
    model_config = ConfigDict(extra="forbid")
    override: bool = False
    confirm: str | None = Field(None, max_length=200)      # the guard's question was answered (gameguard.py, #442)


class RestoreBody(BaseModel):
    """"Spiel fortsetzen"; ``id``: the ``id`` of GET /api/game/saved the operator saw (409 ``changed`` when it is another)."""
    id: str | None = Field(None, max_length=64)
    confirm: str | None = Field(None, max_length=200)      # the guard's question was answered (gameguard.py, #442)


class MuteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


class TeamNew(BaseModel):
    """A club typed in by hand (picker: "Eigenen Verein anlegen"); it goes into the library, without a crest."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=teams.NAME_MAX)
    short: str = Field("", max_length=teams.SHORT_MAX)
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")      # sent only when the user picked one (custom)
    color_custom: bool = False      # ignored (an older panel sends it): a sent colour is the user's choice, nothing else
    side: str | None = Field(None, pattern=r"^(home|guest)$")      # a NEW club without a colour starts with this default


class DiscoSet(BaseModel):
    active: bool
    kind: Literal["disco", "free", "figure", "training"] = "disco"      # Eisdisco, Freier Lauf, Eiskunstlauf or Training (the
    # same mechanism); ignored when leaving
    confirm: str | None = Field(None, max_length=200)      # the guard's question was answered (gameguard.py, #442)


class ModeMemorySet(BaseModel):
    """The playlist the operator picked, or the light scene they switched on, for the running mode (the volume is noted by
    /api/sound/volume)."""
    model_config = ConfigDict(extra="forbid")
    playlist: str | None = Field(None, pattern=modememory.PLAYLIST_PATTERN)
    scene: str | None = Field(None, pattern=modememory.SCENE_PATTERN)     # the light scene last switched on (offered, never pressed)
    mode: str | None = Field(None, pattern=r"^[A-Za-z0-9_]{0,64}$")      # the mode the panel is in ("" none); else the running one

    @model_validator(mode="after")
    def _one(self):
        if (self.playlist is None) == (self.scene is None):
            raise ValueError("exactly one of playlist and scene")
        return self


class PresetSet(BaseModel):
    key: str
    keep: bool = False      # pregame only: change the mode of the pristine game without resetting it (409 otherwise)
    midgame: bool = False   # after "Spiel beginnen": new rules for the rest of the game, score and events stay (the confirmation)
    confirm: str | None = Field(None, max_length=200)      # the guard's question was answered (gameguard.py, #442)


class EisplanAdopt(BaseModel):
    """One Eisplan entry of a day: found by its start and title (the feed gives no stable id)."""
    model_config = ConfigDict(extra="forbid")
    date: str = Field(max_length=10)
    start: str = Field(max_length=40)
    title: str = Field(max_length=400)
    confirm: str | None = Field(None, max_length=200)      # the guard's question was answered (gameguard.py, #442)


class PrestartSet(BaseModel):
    """Before the first start of the game clock: the time of day (``time`` true) or the game time on the board."""
    model_config = ConfigDict(extra="forbid")
    time: StrictBool


class PregameSet(BaseModel):
    """Pregame display (docs/SPEC.md 4.11): "clock" (time of day) or "countdown" (warm-up), and its time in seconds (0:01 to
    60:00, #420). ``minutes`` is the old field of clients before it: one of the two."""
    model_config = ConfigDict(extra="forbid")
    mode: Literal["clock", "countdown"] | None = None
    minutes: StrictInt | None = Field(None, ge=1, le=60)
    seconds: StrictInt | None = Field(None, ge=1, le=3600)

    @model_validator(mode="after")
    def one_time(self) -> PregameSet:
        if self.minutes is not None and self.seconds is not None:
            raise ValueError("minutes or seconds, not both")
        return self


class GameSettings(BaseModel):
    periods: int | None = Field(None, ge=1, le=9)
    period_minutes: float | None = Field(None, gt=0, le=90)
    intermission_minutes: float | None = Field(None, ge=0, le=60)
    timeouts_per_team: int | None = Field(None, ge=0, le=3)
    timeout_seconds: int | None = Field(None, ge=10, le=120)
    tenths_last_minute: bool | None = None
    keep_played: bool = False       # the training's duration dialog: the time already played stays (#110)


class HornSettings(BaseModel):
    shift_enabled: bool | None = None
    shift_interval_s: int | None = Field(None, ge=10, le=600)
    period_end: bool | None = None
    intermission_end: bool | None = None
    timeout_end: bool | None = None
    intermission_warning: bool | None = None     # the warning horn before the intermission ends (#253)


class HornManual(BaseModel):
    pattern: str = Field("long", pattern="^(short|end|long)$")


HOLD_ID = r"^[A-Za-z0-9_-]{1,64}$"


class HoldOwner:
    """A WebSocket connection as the owner of its horn leases. ``closed`` (under ``lock``) once the connection ended:
    a lease message still being handled in the threadpool then changes nothing."""
    __slots__ = ("closed", "lock")

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.closed = False


class HornHoldMsg(BaseModel):
    """Held horn (HUPE button): ``on`` true starts or renews the lease ``id``, false releases it (docs/SPEC.md 4.5)."""
    id: str = Field(pattern=HOLD_ID)
    on: StrictBool = True


class Intermission(BaseModel):
    minutes: float | None = Field(None, ge=0, le=60)
    confirm: str | None = Field(None, max_length=200)      # the guard's question was answered (gameguard.py, #442)


class RawSend(BaseModel):
    hex: str
    repeat: int = Field(1, ge=1, le=10)
    line: str = "xp"


class EffectPlay(BaseModel):
    name: str
    loops: int = Field(0, ge=0, le=100)
    speed: float = Field(1.0, gt=0, le=1.0)
    max_duration_s: float = Field(30, ge=1, le=60)


class Mark(BaseModel):
    label: str = Field(min_length=1, max_length=200)


class Replay(BaseModel):
    file: str
    index: int = Field(ge=0)


class PinBody(BaseModel):
    pin: str = Field(min_length=1, max_length=32)


class LockBody(BaseModel):
    admin_ref: str | None = Field(default=None, max_length=64)      # the admin session that is meant (session_info)


class NewPin(BaseModel):
    current: str = Field(min_length=1, max_length=32)      # the PIN in force: an unattended unlocked panel is not enough
    new: str = Field(pattern=r"^\d{4,8}$")
    repeat: str | None = Field(None, max_length=32)        # the panel asks twice; when sent, it must match ``new``


class RevokeBody(BaseModel):
    id: str | None = None


class RenameBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=40)


class OverrideBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revoke_devices: bool = False      # also revoke every device paired with an earlier emergency sheet


OVERRIDE_PAGE = """<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><meta name="color-scheme" content="light dark"><title>StadionUhr</title>
<style>
body{{font:18px/1.5 system-ui,sans-serif;max-width:32rem;margin:0 auto;padding:max(1.5rem,env(safe-area-inset-top)) max(1rem,env(safe-area-inset-right)) max(1.5rem,env(safe-area-inset-bottom)) max(1rem,env(safe-area-inset-left));overflow-wrap:anywhere}}
h1{{font-size:1.6rem;line-height:1.2}}
a.home{{display:flex;align-items:center;justify-content:center;min-height:56px;padding:0 1rem;border-radius:12px;background:#1d5bd6;color:#fff;font-weight:700;text-decoration:none}}
</style>
</head><body><h1>{title}</h1><p>{text}</p><p lang="en">{en}</p><p><a class="home" href="/panel">Zur Startseite</a></p></body></html>"""


class ConfigSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Literal["de", "en"] | None = None
    default_preset: str | None = None
    public_url: str | None = Field(None, max_length=200)
    tx_enabled: bool | None = None
    screensaver_minutes: int | None = Field(None, ge=0, le=120)   # 0 = off
    display_off_minutes: StrictInt | None = Field(None, ge=0, le=240)   # panel display off after this long in the screensaver, 0 = never
    display_rotation: Annotated[StrictInt, AfterValidator(check_rotation)] | None = None   # panel picture turned 0, 90, 180 or 270 degrees (exactly those ints)
    idle_clock: bool | None = None   # time of day on the board while no game runs (default on)
    postgame_clock_delay_s: StrictInt | None = Field(None, ge=0, le=600)   # postgame: final time first, then time of day
    last_minute_interval_ms: StrictInt | None = Field(None, ge=50, le=100)   # last minute of a countdown: send interval (#259)


class DisplaySet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: StrictBool


class CustomHorns(BaseModel):
    """The three automatic horn switches a custom mode keeps (the shift horn is shift_horn / shift_interval_s)."""
    model_config = ConfigDict(extra="forbid")
    period_end: StrictBool = True
    intermission_end: StrictBool = True
    timeout_end: StrictBool = True


class CustomPreset(BaseModel):
    """Same fields and limits as presets.Preset plus the GameSettings limits. ``key`` only to replace one."""
    model_config = ConfigDict(extra="forbid")
    key: str | None = None
    label: str = Field(min_length=1, max_length=40)
    periods: int = Field(ge=1, le=9)
    period_minutes: float = Field(gt=0, le=90)
    intermission_minutes: float = Field(15, ge=0, le=60)
    running_time: bool = False
    timeouts_per_team: int = Field(1, ge=0, le=3)
    timeout_seconds: int = Field(30, ge=10, le=120)
    shift_horn: bool = False
    shift_interval_s: int = Field(60, ge=10, le=600)
    count_down: bool = False
    overtime_minutes: float = Field(5, ge=0, le=30)
    intermission_warning_s: int = Field(0, ge=0, le=600, strict=True)      # 0 = no warning horn before the intermission ends (#253)
    horns: CustomHorns | None = None        # optional: a mode saved before has none and keeps today's defaults


def parse_mmss(text: str) -> float:
    try:
        m, s = text.strip().split(":")
        return int(m) * 60 + float(s)
    except ValueError as e:
        raise HTTPException(400, f"expected mm:ss, got {text!r}") from e


_CREST_MU = threading.Lock()      # crest_keep and crest_prune (read-modify-write of the library) run one at a time


def remaining_arg(value):
    """A penalty or misconduct time as seconds, from a number, "mm:ss" or "seconds"; anything else is a 422."""
    if not isinstance(value, str):
        return value
    try:
        return parse_mmss(value) if ":" in value else float(value)
    except (ValueError, HTTPException) as e:
        raise HTTPException(422, f"remaining must be seconds or mm:ss, got {value!r}") from e


ROTATION_RETRY_S = 5.0        # a rotation that could not be applied (no compositor yet) is retried this often ...
ROTATION_RETRY_MAX_S = 300.0  # ... for this long after it was set or the server started
ENTRANCE_GRACE_S = 3.0   # the Einlauf song may not show in the snapshot for a moment after it was started
SEQUENCE_RECHECK_S = 2.0      # a stored warm-up waits for the synchronised clock after a restart (#420): asked this often
ANCHOR_HOLD_RECHECK_S = 30.0  # while the anchor hold is on: this often, has the stored game expired (AnchorHold)


class _RestoreHold(threading.Event):
    """The restore hold (backup.py sets it while a restore applies, server.py refuses clock starts meanwhile). Its clear
    ends every restore: then ``after`` runs (the fields re-read the restored count and links, #217). Never under a lock."""

    def __init__(self, after: Callable[[], object]):
        super().__init__()
        self._after = after

    def clear(self) -> None:
        super().clear()
        try:
            self._after()
        except Exception:   # noqa: BLE001 - a refresh never fails the restore; the next fields read refreshes again
            logging.getLogger(__name__).exception("refresh after the restore")


class AnchorHold:
    """No clock anchor to hockey-online while a game waits for "Spiel fortsetzen" (Engine.offered; staging test 2026-12-08, P1,
    and #442): the fresh board shows gs 0, and its anchor sent every scoresheet clock back to the start of the game. ``hold``
    at startup (the lifespan, after the update resume, before the relay threads) and before every reset of the board that
    leaves a game offered (gameguard.py: "Neues Spiel", a mode, the abort of a mistaken game). It ends on the first of: the
    resume, "Spiel beginnen" of a new game, a game clock start, or nothing is offered any more (discarded, expired).
    Eisdisco, Freier Lauf, Training and the practice do not end it: the game stays offered. Then ``after`` runs (every field
    samples the clock at once). Journal entries are not held. ``held`` is a plain attribute read: the relay threads ask it,
    also under the scoreboard lock.

    One anchor may go while the hold is on (#526, owner decision D20): the real game's own, sampled right before the hold, that
    the relay had not taken (refused, dropped). The hold a game's leaving put on names that game (``hold(leaving)``: a token of
    this hold's generation and the game's journal number), and only the route that replaced it confirms the token, once the save
    made that game the offered one (``confirm``, gameguard.py ``replaces``). A hold that names no game, a token of another hold,
    another offered game, a release and "Verwerfen" of the offered game (``revoke``) leave nothing confirmed: nothing kept goes
    (horelay/service.py ``_kept``). ``state`` gives the relays (on, generation, confirmed token) in one read. The generation
    moves at every change of ``held``. Its own lock is held for plain field changes only (never while calling out): a leaf under
    the scoreboard lock."""

    def __init__(self, after: Callable[[], object], kept: Callable[[], object] = lambda: None):
        self._on = False
        self._after = after
        self._kept_wake = kept          # the senders look again: the confirmed game's anchor may go now
        self._lock = threading.Lock()
        self._gen = 0
        self._token: tuple[int, int] | None = None      # (generation, journal number) of the game whose leaving put it on
        self._kept: tuple[int, int] | None = None       # that token, confirmed: its game is the offered one

    def held(self) -> bool:
        return self._on

    def state(self) -> tuple[bool, int, tuple[int, int] | None]:
        """(held, generation, the confirmed token or None), as one read. Never blocks for long (a leaf lock)."""
        with self._lock:
            return self._on, self._gen, self._kept

    def hold(self, leaving: int | None = None) -> tuple[int, int] | None:
        """A game is offered and the board shows another one. Never blocks. ``leaving``: the journal number of the game that leaves
        the board in this step (gameguard.py ``_leaves``, under the scoreboard lock). Returns the token of the hold this call put
        on for that game; None when it was on already or no game leaves (startup, "Zurück ins Pregame")."""
        with self._lock:
            if self._on:
                return None
            self._on = True
            self._gen += 1
            self._token = None if leaving is None else (self._gen, leaving)
            token = self._token
        logging.getLogger(__name__).info("stored game not resumed yet: no clock anchor to hockey-online until it is "
                                         "resumed or a new game starts")
        return token

    def confirm(self, token: tuple[int, int], offered: object) -> None:
        """The route whose reset put the hold on with ``token`` has written the save of the game that left; ``offered``: the journal
        number of the game offered now. Its anchor may go when that is this token's game, in this very hold."""
        with self._lock:
            if self._token != token or offered != token[1]:
                return
            self._kept = token
        try:
            self._kept_wake()
        except Exception:   # noqa: BLE001 - a missed wake-up only delays the anchor to the next sender kick
            logging.getLogger(__name__).exception("anchor hold confirm")

    def revoke(self) -> None:
        """The offered game is being discarded ("Verwerfen"): nothing of it goes for the rest of this hold."""
        with self._lock:
            self._token = self._kept = None

    def release(self) -> None:
        """Never blocks (the relays are only woken): called under the scoreboard lock."""
        with self._lock:
            if not self._on:
                return
            self._on = False
            self._gen += 1
            self._token = self._kept = None
        try:
            self._after()
        except Exception:   # noqa: BLE001 - a missed wake-up only delays the anchor to the next sample
            logging.getLogger(__name__).exception("anchor hold release")


DISCARD_CHANGED = {   # "Verwerfen" refused (#233): the board or the stored game is not what the question showed. The
    # answer carries the reason; the panel shows its own text (start.discardChanged.<reason>), API clients get this one
    "live": "Inzwischen läuft ein Spiel. Bitte neu laden.",
    "gone": "Das Spiel ist inzwischen nicht mehr auf der Tafel. Bitte neu laden.",
    "saved": "Das gespeicherte Spiel hat sich inzwischen geändert. Bitte neu laden.",
    "unsaved": "Auf der Tafel ist nicht das gespeicherte Spiel (oder es hat sich seither geändert). Bitte neu laden.",
}


def discard_changed(reason: str) -> HTTPException:
    return HTTPException(409, {"code": "changed", "reason": reason, "message": DISCARD_CHANGED[reason]})


ABORT_WARNINGS = {   # the answer of "Spiel abbrechen" when the clear did not go through everywhere (#233); the panel shows them
    # (journal_error in its own language, i18n abort.journalError, the same text). "Testspiel beenden" clears the board, also
    # of a real game begun meanwhile (#229): the advice must hold whenever it is read
    "journal_error": {"code": "journal_error", "message": "Das Spiel ist entfernt. Die Speicherkarte nimmt gerade nichts an, "
                      "das Testspiel-Band bleibt stehen. \"Testspiel beenden\" nur tippen, wenn kein Spiel auf der Tafel ist."},
    "step": {"code": "abort_incomplete", "message": "Das Spiel ist entfernt, aber nicht alles wurde zurückgesetzt (Details im "
             "Protokoll). Im Zweifel \"Neues Spiel\" wählen."},
}


def test_mode_refused() -> HTTPException:
    """A normal sending route while the test mode is on (issue #223)."""
    return HTTPException(409, {"code": "test_mode", "message": TEST_MODE_TEXT["test_mode"]})


def create_app(engine: Engine, captures_dir: str | Path = "captures", pin: str | None = None,
               data_dir: str | Path | None = None,
               extra_routers: list[Callable[[Engine, Config, Auth], APIRouter]] | None = None,
               trusted_hosts: set[str] | frozenset[str] | None = None, sound=None,
               crest_fetch: Callable[[str], bytes] | None = None, hd_http: Callable | None = None,
               hd_key: str | None = None, lights=None, ho_relay_kw: dict | None = None,
               ho_device_kw: dict | None = None, ho_offer_kw: dict | None = None,
               ho_http: Callable | None = None, network=None, display: DisplayPower | None = None,
               rotation: DisplayRotation | None = None) -> FastAPI:
    """``pin``: initial admin PIN, used only if the config has none yet (default 0000).
    ``data_dir``: config.json and game.json live here. None keeps config in memory and disables autosave.
    ``trusted_hosts``: client hosts treated as the panel itself (default 127.0.0.1 and ::1).
    ``extra_routers``: factories called with (engine, config, auth), the routers are included.
    ``crest_fetch``: downloads a crest from a URL (default: crests.fetch_image, the strict one; tests pass a fake).
    ``hd_http``/``hd_key``: transport and key of the hockeydata team source (stadionuhr/hdindex.py; tests pass a fake).
    ``hd_key`` replaces the environment and built-in key; a key set in Admin still wins (stadionuhr/hdkey.py).
    ``sound``: a SoundClient (the separate sound process) or, in tests, an in-process SoundService; by default a
    SoundClient is made when there is a data folder (docs/SOUND.md, "Isolation"). Its process starts with the lifespan.
    ``lights``: a LightService (docs/LIGHTS.md); by default one is made when there is a data folder. It touches the
    network only once a Daslight PC is set up; its worker thread starts with the lifespan.
    ``ho_relay_kw``: keyword arguments of the hockey-online relay link (stadionuhr/horelay, HoRelay: base, timings; tests
    point it at a fake relay). It shares this config and board, touches the network and runs its thread only while
    paired.
    ``ho_device_kw``: keyword arguments of the hockey-online device enrollment (stadionuhr/horelay/device.py, HoDevice:
    base, send, limits; tests point it at a fake). It touches the network only on an enroll or a revoke.
    ``ho_offer_kw``: keyword arguments of the offers to hockey-online (stadionuhr/horelay/offer.py, HoOffers: poll_s, wall,
    mono; tests shorten the 10 s poll). They go through the enrolled device's transport (``ho_device_kw``).
    ``ho_http``: transport of the hockey-online reads (stadionuhr/ho/client.py; tests pass tests/ho_fakes.FakeHo).
    ``network``: a NetPin for the static IP address (stadionuhr/netpin.py); default: the root helper on Linux, a
    simulation elsewhere (``serve --mock`` passes the simulation).
    ``display``: panel display power (stadionuhr/display_power.py); the display is switched on at every start.
    ``rotation``: panel picture rotation (stadionuhr/display_rotation.py); applied at every start and on a config change."""
    captures_dir = Path(captures_dir)
    asset_build = build_id(WEB)       # the /panel/v/<build>/ prefix of the page assets, taken once at startup (web_assets.py, #103)
    display = display or DisplayPower()
    rotation = rotation or DisplayRotation()
    board = engine.board
    config = Config(data_dir, initial_pin=pin)
    auth = Auth(config, trusted_hosts)
    board.preset_lookup = config.get_custom_preset
    if engine.wallclock is None:
        engine.wallclock = WallClock()
    engine.idle_clock = bool(config.get("idle_clock", True))
    try:
        engine.postgame_delay_s = float(min(600, max(0, int(config.get("postgame_clock_delay_s", 60)))))
    except (TypeError, ValueError):
        engine.postgame_delay_s = 60.0
    engine.last_minute_interval_s = last_minute_interval_s(config.get("last_minute_interval_ms"))
    for line in engine.lines.values():   # TX is always on at start for everyone: same as --enable-tx --auto-send
        line.tx_enabled = True
    engine.auto_send = True
    # Test mode (issue #223): a device that was in it stays in it and silent. The gate closes here, before the lines open
    # and before the engine loop runs, so not one byte leaves before an explicit test send.
    test_mode = TestMode(engine, config)
    engine.test_mode = test_mode
    test_mode.load()
    if data_dir is not None and engine.autosave_path is None:
        engine.autosave_path = Path(data_dir) / "game.json"
    if sound is None and data_dir is not None:
        from .sound.client import SoundClient
        sound = SoundClient(data_dir)
    if sound is not None:
        from .sound.client import adapt
        sound = adapt(sound)
    if lights is None and data_dir is not None:
        from .lights.service import LightService
        from .lights.settings import LightSettings
        lights = LightService(LightSettings(data_dir))
    if getattr(lights, "shelly", None) is not None:
        lights.shelly.bind(config)    # the Shelly password lives in config.json ("shelly_pass", a backup secret)
    from .eisplan.service import EisplanService
    # the team library (defined further down, read on every lookup) feeds its aliases into the Eisplan matching; they win
    # over the built-in table (stadionuhr/eisplan/aliases.py)
    eisplan_service = EisplanService(config, data_dir, alias_extra=lambda: {     # the saved entries, never a wait (#428)
        e["name"]: {"abbr": e["abbr"], "aliases": e["aliases"]} for e in library.view().all()})
    # Multi-field mode (#217, stadionuhr/horelay/fields.py): one relay link per field. Field A is the single link of
    # before (section ho_relay, ho-relay/outbox.json), so with one field (the default) nothing changes. Both predicates
    # are plain attribute reads: multi() asks clock_running under board.lock (engine tick, gated routes).
    from .horelay.fields import HoFields

    def game_left() -> None:
        """Nothing stored can come back to the board by itself any more (the anchor hold ended, or the wait of a stored warm-up
        for the clock). Unless it is on the board, the board is another game from here on: a number of its own, before the
        next anchor (#433)."""
        with board.lock:
            if not engine.sequence_waits():
                journal.leave()
        ho_fields.resample()

    # set in the lifespan (a stored game not resumed yet); a confirmed game's kept anchor wakes the senders (#526)
    anchor_hold = AnchorHold(game_left, kept=lambda: ho_fields.wake_senders())
    ho_fields = HoFields(config, data_dir, board=board, wallclock=engine.wallclock,
                         clock_running=lambda: board.clock.running,
                         relay_kw=ho_relay_kw, anchor_hold=anchor_hold.held, hold_state=anchor_hold.state)
    ho_relay = ho_fields.relay("A")     # the link of before: /api/ho/relay/*, the offers, the backup's ho_relay
    # tk.v3 game info of field A (#335, stadionuhr/horelay/gameinfo.py): team heads, crests and player names from the
    # host; its hooks are wired with the crest library below
    from .horelay.gameinfo import GameInfo
    relay_info = GameInfo(None if data_dir is None else Path(data_dir) / "ho-relay" / "gameinfo.json")
    ho_relay.game_info_listeners.append(relay_info.on_frame)
    ho_relay.on_done.append(relay_info.clear)   # the link of a game that is over ended: its teams never reach the next game
    board.game_events_locked = ho_fields.multi        # goals, penalties, timeouts: 409 multi_field (state.py)
    engine.multi_field_count = ho_fields.count          # state()["multi_field"]["count"]; engine.score_dark stays the
                                                        # board predicate, so keys, board and state() agree
    async def end_line_test(request: Request) -> None:
        """A game action of an operator or admin ends a running line test before it is applied (#185). Runs after the
        role check (a refused request, a viewer, a trainer, an unmatched path never gets here) and ahead of the handler.
        Async: a thread hop only while a test runs."""
        if engine.line_test.active and ends_test(request.method, request.url.path):
            await run_in_threadpool(engine.line_test.end_for_game)

    def trainer_refused_by_line_test() -> None:
        if engine.line_test_on:
            raise HTTPException(409, {"code": "trainer_busy", "message": linetest.TRAINER_TEXT})

    op = APIRouter(dependencies=[Depends(auth.require_operator), Depends(end_line_test)])
    lab = APIRouter(dependencies=[Depends(auth.require_admin)])
    # After an update the device comes back where it was (stadionuhr/resume.py, docs/UPDATING.md#what-an-update-does)
    resume = Resume(data_dir, engine, lights=lights, sound=sound)
    resume.release_held()          # a tournament game set aside for the way back to a version without these modes (#475)
    memory = modememory.ModeMemory(config, engine, sound)    # per-mode memory of playlist and volume (issue #20)
    signage_link = signage_link_mod.SignageLink(config, lambda: signage_mod.mode_name(engine))   # the signage screens (docs/SIGNAGE.md)
    # While a restore applies (backup.py) the game clock stays stopped. The restore sets the hold under board.lock
    # after checking that the clock is not running; every start (panel routes, remote commands) checks it under the
    # same lock, so a start either happens before the check (the restore is refused) or is refused itself.
    def after_restore() -> None:
        ho_fields.status()                  # the fields re-read count and links
        if ho_offers is not None:
            ho_offers.on_restore()          # a field that is not set up any more withdraws its offer (#322)
    restore_hold = _RestoreHold(after_restore)      # cleared after a restore
    _start_clock = board.start_clock

    def release_hold_for_a_game() -> None:
        """A game clock starts or a new game begins on the board: its clock is the truth, the anchor hold ends. Not for
        Eisdisco, Freier Lauf or Training (engine.disco) nor a practice on the board: they reset the board, the stored
        game stays offered for "Spiel fortsetzen". A practice's journal that could not end (the card took no pointer) does
        not count: the game on the board is a real one then. Plain attribute reads, never blocks (under board.lock)."""
        if not engine.disco and not journal.practice_on_board:
            anchor_hold.release()

    def end_practice_mute() -> bool:
        """A real game is resumed or begins ("Spiel fortsetzen", "Spiel beginnen", its first clock start): a practice's
        "Tafel nicht ansteuern" ends (owner decision D21, #518), also when it came over a restart or the abort of the practice,
        whatever pointer the card took (Journal.practice_mute). A game's own mute stays, and so does the practice's while the
        practice is on the board. True when the board is lit again: the caller refreshes it after the hold. Under board.lock."""
        if engine.disco or journal.practice_on_board or not journal.practice_mute:
            return False
        journal.set_board_mute(False)
        engine.board_mute = journal.board_mute
        return True

    def start_clock_unless_restoring() -> None:
        with board.lock:
            if restore_hold.is_set():
                raise PermissionError("A restore is running: the game clock cannot start until it is done.")
            _start_clock()
            release_hold_for_a_game()       # the operator plays the game on the board: its clock is the truth
            end_practice_mute()             # (the engine's next step sends the board the game)
    board.start_clock = start_clock_unless_restoring
    # the local journal of every state action in game seconds (stadionuhr/journal.py); after the wrapper above, so a
    # start refused by the restore hold writes nothing
    from .journal import LINK_TEST, Journal
    from .journal import attach as attach_journal
    journal = Journal(data_dir, wall_ok=lambda: bool(engine.wallclock.synced()))
    resume.journal = journal                      # a real game on a practice journal that could not end (#432)
    with board.lock:
        for number in engine.saved_numbers():
            journal.stored(number)                 # a number the card took with the game and not with the journal

    ho_offers = None                               # the offers to hockey-online, made below (stadionuhr/horelay/offer.py)

    reset_failed: list[str] | None = None       # set by remove_game around its reset (#515): the hooks that failed

    def reset_hook(name: str, fn: Callable[[], object]) -> None:
        """One hook of the journal's new game. In the reset of a removal (``reset_failed`` set, under the board lock) a hook
        that raises is logged and named, and the hooks after it still run (#515); in every other reset it raises as before."""
        if reset_failed is None:
            fn()
            return
        try:
            fn()
        except Exception:   # noqa: BLE001 - the removal finishes its clear; the hook is named in its warnings
            logging.getLogger(__name__).exception("remove game: reset hook %s failed", name)
            reset_failed.append(name)

    def journal_new_game() -> None:
        # a new game ends "Tafel nicht ansteuern"; the reset of a removal keeps it in the new epoch (Journal.keeping_mute),
        # so the engine never lets it go, not even for a moment (#450: the engine step reads it outside the board lock,
        # the TX queues' gate without it), and the card has it from the new epoch's first pointer save on (#503)
        engine.board_mute = journal.board_mute

        def sheet_teams_again() -> None:
            if ho_relay.left_apart():
                relay_info.reapply()               # after a resumed game held apart: the sheet's teams again (#442)
        # the last game's hockey-online data is over, unless a v3 link holds it (its host sends the next game's)
        reset_hook("relay_info", lambda: relay_info.on_new_game(paired=ho_relay.paired, v3=ho_relay.speaks_info()))
        reset_hook("relay_reapply", sheet_teams_again)
        if ho_offers is not None:
            reset_hook("ho_offers", ho_offers.on_new_game)     # an open offer is withdrawn (never waits for the network)
    attach_journal(board, journal, on_new_game=journal_new_game)
    guard = engine.guard = GameGuard(engine, journal)     # its team library lock: below
    guard.on_offer, guard.on_game = anchor_hold.hold, release_hold_for_a_game
    guard.settle = lambda: recheck_anchor_hold()
    guard.on_kept = anchor_hold.confirm        # the game that left is the offered one: its kept anchor may go (#526)
    ho_fields.attach_journal(journal)      # period start and end go to hockey-online while paired (stadionuhr/horelay)
    app_journal = journal

    # ---- panel rotation: apply, retry while the compositor is not up yet ------------------------------------
    rot_lock = threading.RLock()        # config.set and rotation.set of this key happen together
    rot_stop = threading.Event()
    rot_state: dict = {"applied": False, "thread": None, "shown": 0, "deadline": 0.0}

    def saved_rotation() -> int:
        v = config.get("display_rotation", 0)
        if isinstance(v, int) and not isinstance(v, bool) and v in ALLOWED_ROTATIONS:
            return v
        logging.getLogger(__name__).warning("saved display_rotation %r is not 0, 90, 180 or 270: using 0", v)
        return 0

    def _set_rotation_locked() -> bool:
        value = saved_rotation()
        ok = bool(rotation.set(value))
        rot_state["applied"] = ok
        if ok:
            rot_state["shown"] = value
        return ok

    def _rotation_needs_retry() -> bool:
        # a turned picture to apply, or one that may still be on screen after a failed switch back to 0
        return saved_rotation() != 0 or rot_state.get("shown", 0) != 0

    def apply_rotation() -> bool:
        with rot_lock:
            ok = _set_rotation_locked()
        if not ok:
            ensure_rotation_retry()
        return ok

    def _rotation_retry() -> None:
        try:
            while not rot_stop.wait(ROTATION_RETRY_S):
                with rot_lock:             # the decision to stop is taken under the lock, so a new save never races it
                    if time.monotonic() > rot_state["deadline"] or not _rotation_needs_retry() or _set_rotation_locked():
                        rot_state["thread"] = None
                        return
        except Exception:  # noqa: BLE001 - a broken rotation must not disable later retries
            logging.getLogger(__name__).exception("rotation retry stopped")
        finally:
            with rot_lock:
                if rot_state["thread"] is threading.current_thread():
                    rot_state["thread"] = None

    def ensure_rotation_retry() -> None:
        """A rotation that could not be applied (labwc not up yet, restarted) is tried again every few seconds, for a
        few minutes after the latest failed attempt. One retry thread at a time."""
        if rot_stop.is_set():
            return
        with rot_lock:
            if not _rotation_needs_retry():
                return
            rot_state["deadline"] = time.monotonic() + ROTATION_RETRY_MAX_S   # every failed save gets the full window
            if rot_state["thread"] is not None:
                return
            t = threading.Thread(target=_rotation_retry, name="rotation-retry", daemon=True)
            rot_state["thread"] = t
            t.start()

    def saved_game_offer() -> tuple[bool, dict | None]:
        """GET /api/game/saved: (expired, summary). While a game is on the board its own save (the start page shows no card,
        ``on_board``; "Verwerfen" must state ``live: true``), else the offered game (Engine.offered), None without one.
        What is older than 4 h is discarded here (Engine.discard_saved_if_stale). ``confirm``: what "Spiel beginnen" will ask
        about; a panel that asks anyway names it at once."""
        expired = engine.discard_saved_if_stale()
        live = engine.game_kept()
        s, confirm = (engine.saved_summary(), None) if live and not journal.practice_on_board else guard.question()
        if s is not None:
            s.update(on_board=live, confirm=confirm)
        return expired and s is None, s

    def resume_offered() -> bool:
        """A game is offered and not on the board: the anchor hold at startup."""
        try:
            engine.discard_saved_if_stale()
            return engine.offered() is not None and (journal.practice_on_board or not engine.game_kept())
        except Exception:   # noqa: BLE001 - a save the panel cannot offer is no game to wait for
            logging.getLogger(__name__).exception("stored game check")
            return False

    def recheck_anchor_hold() -> None:
        """While held: nothing is offered any more (discarded, expired), the hold ends. A game on the board (a practice that ran
        its clock, a countdown) does not end it: only a new game, a resume or a game clock start does. Takes the save lock (file
        reads): never under board.lock."""
        if not anchor_hold.held():
            return
        try:
            engine.discard_saved_if_stale()
            offered = engine.offered()
        except Exception:   # noqa: BLE001 - checked again on the next round
            logging.getLogger(__name__).exception("anchor hold check")
            return
        if offered is None:
            anchor_hold.release()

    def hold_again() -> None:
        """The board is back before "Spiel beginnen", which had ended the hold: it is on again while a game is offered. Under the
        board lock."""
        if board.pregame_active and board.is_pristine() and engine.offered() is not None:
            anchor_hold.hold()

    async def watch_anchor_hold() -> None:
        """An offered game expires (4 h, once the clock is synchronised: the morning boot) without anyone asking for it:
        looked at every ANCHOR_HOLD_RECHECK_S while the hold is on."""
        while True:
            await asyncio.sleep(ANCHOR_HOLD_RECHECK_S)
            if anchor_hold.held():
                await asyncio.to_thread(recheck_anchor_hold)

    def resume_sequence() -> bool:
        """A game from the Eisplan whose time before the game ran by itself goes on after a restart without a tap (#420);
        everything else still waits for "Spiel fortsetzen". Never raises: the server must start."""
        try:
            with removal_lock:
                if not engine.resume_sequence():
                    return False
        except Exception:   # noqa: BLE001
            logging.getLogger(__name__).exception("the warm-up before the planned start could not go on")
            return False
        # (a stored real game stays offered, and while it is the anchor hold stays on)
        logging.getLogger(__name__).info("restart: the time before the planned start goes on")
        return True

    def operator_choices() -> tuple:
        """What ends the wait of a stored warm-up for the clock (Engine.await_sequence): a new journal epoch ("Neues Spiel", a
        mode, a practice), Eisdisco, the teams and their colours, the game mode, an entry of the Eisplan, the pregame keys. A
        linked HockeyOnline that changed a team meanwhile ends it too: going on would put the old team back."""
        return journal.epoch, engine.disco, board.pregame_choices, config.get("teams", {}), board.export_state()

    def await_sequence() -> bool:
        """Never raises, as ``resume_sequence``: a damaged save must not keep the server from starting."""
        try:
            return engine.await_sequence(operator_choices)
        except Exception:   # noqa: BLE001
            logging.getLogger(__name__).exception("the stored warm-up cannot wait for the clock")
            return False

    async def watch_sequence() -> None:
        """The Pi starts without a battery clock: a stored warm-up goes on as soon as the time is synchronised, unless the
        operator chose anything meanwhile."""
        while await asyncio.to_thread(engine.sequence_waits):
            if engine.wallclock.synced():
                await asyncio.to_thread(resume_sequence)
                break
            await asyncio.sleep(SEQUENCE_RECHECK_S)
        if not anchor_hold.held():
            await asyncio.to_thread(game_left)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        await asyncio.to_thread(display.set, True)   # a restart while the panel display was off: it comes back on
        await asyncio.to_thread(apply_rotation)     # the saved rotation at every start; retried while labwc is not up
        resumed = resume.on_start()    # before the lines and the engine loop: the first telegrams already show it
        if resumed is None or not resume.practice:
            end_practice_at_start()    # no practice came back with the restart: it is over (#397, #229)
        waits = resumed is None and not resume_sequence() and await_sequence()   # no synchronised clock yet
        if resume_offered():
            anchor_hold.hold()     # before the relay threads: no anchor of the fresh board (AnchorHold)
        elif not waits:
            with board.lock:
                journal.leave()    # nothing to resume: the fresh board is a new game, not the one from before (#433)
        for line in engine.lines.values():
            line.start()
        if sound is not None:
            sound.start()          # threads only: the sound process is spawned by its watchdog, never awaited here
        if lights is not None:
            lights.start()         # one worker thread, socket timeouts only (docs/LIGHTS.md, "Isolation")
        eisplan_service.start()    # one daemon thread, fetches only once a feed address is set (stadionuhr/eisplan)
        ho_service.start()         # one daemon thread, reads only while a hockey-online game is linked (stadionuhr/ho)
        signage_link.start()       # one daemon thread, short timeouts, idle while no screen is paired (stadionuhr/signage_link)
        task = asyncio.create_task(engine.run())
        ho_fields.start()          # one thread per field, only while paired (stadionuhr/horelay)
        if ho_offers is not None:
            ho_offers.start()      # the 10 s discovery of the venue's game (#322): local, the schedule's cache only
        hold_watch = asyncio.create_task(watch_anchor_hold())
        sequence_watch = asyncio.create_task(watch_sequence()) if waits else None
        yield
        rot_stop.set()
        task.cancel()
        for watch in (hold_watch, sequence_watch):
            if watch is not None:
                watch.cancel()
        await asyncio.to_thread(ho_fields.close, 2.0)
        relay_info.close()
        if ho_offers is not None:
            await asyncio.to_thread(ho_offers.close, 2.0)
        resume.on_shutdown()       # the update's restart: the marker with the latest state (otherwise nothing)
        engine.autosave(force=True)
        resume.hold_for_rollback()   # after the last save: the way back to a version without the tournament modes (#475)
        await asyncio.to_thread(eisplan_service.close, 2.0)     # after the state is saved, never on the event loop
        await asyncio.to_thread(ho_service.close, 2.0)
        await asyncio.to_thread(signage_link.close, 2.0)
        if lights is not None:
            lights.close()
        if sound is not None:
            sound.close()
        engine.effects.stop()
        engine.close()   # TX threads first, then the lines they write to
        for line in engine.lines.values():
            line.stop()

    # /docs, /redoc and /openapi.json are admin only (a bearer token or the PIN-unlocked admin area), see below
    app = FastAPI(title="StadionUhr", version="0.3.0", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.config, app.state.auth = config, auth
    app.state.mode_memory = memory
    app.state.signage = signage_link
    app.state.resume_sequence = resume_sequence     # tests
    from .apiguard import ApiGuard
    from .apiguard import install_log_redaction as install_token_log_mask
    install_token_log_mask()
    app.add_middleware(ApiGuard, auth=auth)
    from . import trainer as trainer_mod
    app.add_middleware(trainer_mod.TrainerGuard, auth=auth, router=app.router)   # default deny for trainer phones (#29)

    def trainer_gate() -> str | None:
        """Why a trainer phone may not act now (None: it may): only while Training, Freier Lauf or Eiskunstlauf runs, or
        nothing holds the board (an untouched fresh game, as on the start page). Never during a game, Eisdisco,
        Gott-Modus or a test game: those belong to the panel. Gott-Modus and a test game are checked first: they gate the
        trainer also while one of its own modes runs (a HockeyOnline test link during Training)."""
        if engine.god.active:
            return "Gott-Modus läuft: Musik und Licht nur am Panel."
        if journal.test:
            return "Ein Testspiel läuft: Musik und Licht nur am Panel."
        if engine.disco:
            return None if engine.disco_kind in trainer_mod.TRAINER_KINDS else "Eisdisco läuft: Musik und Licht nur am Panel."
        if not (board.pregame_active and board.is_pristine()):
            return "Ein Spiel ist auf der Tafel: Musik und Licht nur am Panel."
        if board.pregame_touched():
            return "Auf der Tafel steht die Zeit vor einem Spiel: Musik und Licht erst nach „Zurücksetzen“ am Panel."
        return None
    auth.trainer_gate = trainer_gate

    @app.exception_handler(teams.LibraryUnavailable)
    async def team_library_unavailable(_request: Request, err: teams.LibraryUnavailable):
        """teams.json cannot be written (a directory in its place, no space, no permission): nothing changed."""
        return JSONResponse(status_code=503, content={"detail": {
            "code": "library_unavailable", "message": "The team library cannot be saved on the clock right now."}})

    def team_or_400(name: str):
        try:
            return board.team(name)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    def tx_guard(fn, *args, **kw):
        try:
            return fn(*args, **kw)
        except TestModeActive as e:            # test mode (issue #223): only the test page sends
            raise test_mode_refused() from e
        except (PermissionError, TimeoutError) as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/", include_in_schema=False)
    def index(request: Request):
        if auth.resolve(request).trainer:
            return RedirectResponse("/trainer", status_code=303)        # a trainer phone has its own page (#29)
        if (WEB / "panel.html").exists():
            return RedirectResponse("/panel", status_code=307)
        return FileResponse(WEB / "index.html")

    @app.get("/classic", include_in_schema=False)
    def classic():
        return FileResponse(WEB / "index.html")

    @app.get("/api/state")
    def state():
        return engine.state()

    @app.get("/api/presets")
    def presets():
        return [p.to_dict() for p in PRESETS.values()]

    @op.post("/api/preset")
    def preset(body: PresetSet):
        if board.find_preset(body.key) is None:
            raise HTTPException(404, f"unknown preset {body.key}")
        if body.midgame:
            # confirmed in the panel: score, penalties and events stay, the new rules apply to the rest of the game; 409 while
            # the clock runs ("Uhr anhalten") or after the game
            if engine.disco:
                raise HTTPException(409, "Eisdisco or Freier Lauf is on: pick the mode from the start page.")
            refuse_409_coded(board.change_preset_midgame, body.key)
            engine.refresh_board()
            return state()
        if body.keep:
            # "Spielmodus wählen" in the pregame setup sheet: the mode changes, the game is not reset (teams, colours, the
            # warm-up countdown, the lights master switch stay). Only before "Spiel beginnen" and while nothing happened.
            if engine.disco:
                raise HTTPException(409, "Eisdisco or Freier Lauf is on: pick the mode from the start page.")
            refuse_409(board.change_preset, body.key)
            engine.refresh_board()
            memory.restore()     # a mode picked in the pregame starts like one picked on the start page
            return state()
        sides = ho_service.test_sides()
        with guard.replaces(body.confirm):                       # a game that began on the board: 409 game_begun (#442)
            engine.disco, engine.disco_kind = False, "disco"     # picking a game mode leaves Eisdisco and Freier Lauf
            engine.god_stop()                                    # ... and Gott-Modus
            test_over = end_test_step(sides)                     # ... and a test game (the panel asked first)
            board.apply_preset(body.key)
        test_over()
        one_game_colours_end()
        engine.refresh_board()   # like selecting the sport mode on the XP 280: 0:00 stopped, then the score
        if lights is not None:
            lights.new_game()    # the board was reset: light automation is opt-in per game (docs/LIGHTS.md)
        memory.restore()         # the mode's last volume; the playlist is preselected by the panel, nothing plays
        return state()

    def disco_apply(body: DiscoSet, sides: set[str] = frozenset()) -> tuple[bool, Callable[[], None]]:
        """The switch of ``POST /api/disco``, under the library and the board lock: whether a mode (re)starts (its remembered
        volume is to be restored), and the rest of the end of a test game (end_test_step, ``sides``), to call after the locks."""
        test_over: Callable[[], None] = lambda: None
        if not body.active:
            if not engine.disco:
                return False, test_over
            test_over = end_test_step(sides)
            board.reset()
            engine.disco, engine.disco_kind = False, "disco"
            one_game_colours_end()           # leaving Eisdisco is a fresh game: a one-game colour ends
        elif engine.disco:
            engine.disco_kind = body.kind
            return True, test_over
        else:
            engine.god_stop()                # Eisdisco / Freier Lauf leaves Gott-Modus
            test_over = end_test_step(sides)         # ... and a test game (the panel asked first)
            board.reset()
            engine.disco, engine.disco_kind = True, body.kind
        engine.refresh_board()
        return body.active, test_over

    def trainer_disco(body: DiscoSet) -> None:
        """A trainer phone (issue #29): only Training, Freier Lauf and Eiskunstlauf; started only from an untouched board
        (trainer_gate), switched or stopped only while one of them runs. Called under board.lock."""
        if body.active and body.kind not in trainer_mod.TRAINER_KINDS:
            raise HTTPException(403, {"code": "trainer_forbidden", "message": "Dieser Modus nur am Panel."})
        if body.active:
            trainer_refused_by_line_test()
        if not body.active and not engine.disco:
            return
        why = trainer_gate()
        if why:
            raise HTTPException(409, {"code": "trainer_busy", "message": why})

    @app.post("/api/trainer/training", dependencies=[Depends(auth.require_same_origin)])
    def trainer_training(ident: Identity = Depends(auth.require_music_ungated)):
        """"Training starten" on the trainer's phone (issue #75): only a trainer phone, only an idle board (no mode, no
        game or Eisdisco, nothing touched, not Gott-Modus or a test game): else 409 ``trainer_busy`` with the reason."""
        if not ident.trainer:
            raise HTTPException(403, {"code": "trainer_only", "message": "Nur für ein gekoppeltes Trainer-Handy."})
        trainer_refused_by_line_test()
        with board.lock:
            why = trainer_gate() if not engine.disco else "Es läuft schon ein Modus."
            if why:
                raise HTTPException(409, {"code": "trainer_busy", "message": why})
            disco_apply(DiscoSet(active=True, kind="training"))
        memory.restore()
        return state()

    @app.post("/api/disco")
    def disco(body: DiscoSet, request: Request, ident: Identity = Depends(auth.require_music_ungated)):
        """Eisdisco mode (docs/SPEC.md 4.9): a fresh game, the board shows the time of day until the operator leaves.
        Leaving returns to the idle state (a fresh game, time of day when the idle clock is on). Asking for the state
        that already holds changes nothing (a leave outside Eisdisco never resets a running game). Freier Lauf is the
        same mode with kind "free" (public skating: time of day, own playlist, no light); switching between the two
        kinds keeps the fresh game and only changes the kind. A trainer phone: trainer_disco."""
        if not ident.trainer:
            engine.line_test.end_for_game()   # after the role check, ahead of the change (#185)
        if ident.trainer:
            # the check and the switch in one hold (the gate rules out a test game and Gott-Modus); the team library first:
            # leaving a mode ends the one-game colours, which read it (#416)
            with library.lock, board.lock:
                trainer_disco(body)
                started, test_over = disco_apply(body)
        else:
            sides = ho_service.test_sides()
            # a game that began on the board: 409 game_begun (#442), and it stays stored; leaving a mode takes no game away
            with guard.replaces(body.confirm, waits=True, begun=body.active):
                started, test_over = disco_apply(body, sides)
        test_over()
        if started:
            memory.restore()     # the mode's last volume (a switch between the kinds too); nothing plays
        return state()

    def mode_known(key: str) -> bool:
        """A mode the memory can belong to: Eisdisco, Freier Lauf, Eiskunstlauf, Training or a preset (built in or custom)."""
        return key in modememory.KINDS or board.find_preset(key) is not None

    @app.get("/api/mode-memory", dependencies=[Depends(auth.require_music)])
    def mode_memory():
        """What the running mode remembers: ``{mode, playlist, volume}`` (None for what was never set)."""
        return memory.get()

    @app.put("/api/mode-memory")
    def mode_memory_set(body: ModeMemorySet, ident: Identity = Depends(auth.require_music)):
        """The operator picked a playlist (or switched on a light scene) in the running mode; the playlist is preselected and
        the scene offered the next time the mode starts. A trainer: only a playlist, only for its own kinds."""
        if body.mode and not mode_known(body.mode):
            raise HTTPException(422, f"unknown mode {body.mode}")
        key = (body.mode or None) if body.mode is not None else modememory.active_key(engine)
        if ident.trainer and (body.scene is not None or (key is not None and key not in trainer_mod.TRAINER_KINDS)):
            raise HTTPException(403, {"code": "trainer_forbidden", "message": "Nur die Playlist von Training, Freier Lauf "
                                                                               "oder Eiskunstlauf."})
        return memory.get() if key is None else memory.remember(playlist=body.playlist, scene=body.scene, key=key)

    @op.post("/api/settings")
    def settings(body: GameSettings):
        with board.lock:
            if board.phase == "final" and (
                    (body.periods is not None and body.periods != board.periods)
                    or (body.period_minutes is not None and body.period_minutes * 60
                        != (board.clock.period_length if board._regular_length is None else board._regular_length))):
                raise HTTPException(409, "The game is over: the number or length of periods cannot be changed. "
                                         "Start a new game first.")
            if body.periods is not None:
                board.periods = body.periods
            if body.period_minutes is not None:
                board.set_period_length(body.period_minutes * 60, keep_played=body.keep_played and board.preset.key == "TRAINING")
            if body.intermission_minutes is not None:
                board.intermission_s = body.intermission_minutes * 60
            if body.timeouts_per_team is not None:
                board.timeouts_per_team = body.timeouts_per_team
            if body.timeout_seconds is not None:
                board.timeout_s = body.timeout_seconds
            if body.tenths_last_minute is not None:
                board.tenths_last_minute = body.tenths_last_minute
            board.touch()
        return state()

    @op.post("/api/horns")
    def horns(body: HornSettings):
        with board.lock:
            for k, v in body.model_dump(exclude_none=True).items():
                setattr(board.horns, k, v)
            board.touch()
        return state()

    @op.post("/api/horn")
    def horn(body: HornManual):
        if engine.test_mode_on:                # test mode (issue #223): no horn, not even on the devices
            raise test_mode_refused()
        with board.lock:
            board.horn(body.pattern, "manual")
        return {"horn": body.pattern}

    @op.post("/api/horn/hold")
    def horn_hold(body: HornHoldMsg):
        """The lease over HTTP (remote, API, panel without a WebSocket). Only the lease changes here: the engine
        step and its TX thread send, so this never waits for the serial line. No disconnect release over HTTP:
        a holder that goes away is stopped by the lease time."""
        if body.on:
            reason = engine.horn_press(body.id)
            if reason == "test_mode":
                raise test_mode_refused()
            return {"id": body.id, "active": True} if reason is None else {"id": body.id, "active": False,
                                                                             "reason": reason}
        engine.horn_release(body.id)
        return {"id": body.id, "active": False}

    GOD_NO_CLOCK = "Gott-Modus is on: the game clock cannot start. Leave Gott-Modus first (Admin, Beenden)."

    def disco_no_clock() -> str:
        if engine.god.active:
            return GOD_NO_CLOCK
        if engine.disco_kind == "free":
            return "Freier Lauf is on: the game clock cannot start. Leave Freier Lauf first (Freien Lauf beenden)."
        if engine.disco_kind == "figure":
            return "Eiskunstlauf is on: the game clock cannot start. Leave Eiskunstlauf first (Eiskunstlauf beenden)."
        if engine.disco_kind == "training":
            return "Training is on: the game clock cannot start. Leave Training first (Training beenden)."
        return "Eisdisco is on: the game clock cannot start. Leave Eisdisco first (Eisdisco beenden)."

    @op.post("/api/clock/start")
    def clock_start(confirm: str | None = Depends(confirmation)):
        with guard.begins(confirm, when=lambda: not (engine.disco or engine.god.active)):   # one hold of the board lock: the god check and the start in one hold: god_play checks and sets under this lock too
            if engine.disco or engine.god.active:
                raise HTTPException(409, disco_no_clock())
            if board.phase == "final":
                raise HTTPException(409, "The game is over. After a period end by the clock use \"Undo period end\" "
                                         "first (then correct the time), after a sudden-death goal take that goal back.")
            tx_guard(board.start_clock)        # 409 while a restore applies
        return state()

    @op.post("/api/clock/stop")
    def clock_stop():
        board.stop_clock()
        return state()

    @op.post("/api/clock/toggle")
    def clock_toggle(confirm: str | None = Depends(confirmation)):
        with guard.begins(confirm, when=lambda: not (engine.disco or engine.god.active)):
            if not board.clock.running and (engine.disco or engine.god.active):
                raise HTTPException(409, disco_no_clock())
            board.stop_clock() if board.clock.running else tx_guard(board.start_clock)
        return state()

    @op.post("/api/clock")
    def clock_set(body: ClockSet):
        with guard.begins(body.confirm, when=lambda: body.display is not None or body.seconds is not None):
            if body.period_length is not None:
                board.set_period_length(body.period_length)   # overtime guard
            if body.count_down is not None and body.count_down != board.clock.count_down:
                shown = board.clock.display_seconds()
                board.clock.count_down = body.count_down
                board.set_clock_display(board.clock.period_length - shown)
            if body.display is not None:
                board.set_clock_display(parse_mmss(body.display))
            elif body.seconds is not None:
                board.set_clock_display(body.seconds)
            board.touch()
        return state()

    @op.post("/api/period/next")
    def period_next(confirm: str | None = Depends(confirmation)):
        with guard.begins(confirm):
            or_409(board.next_period)
        return state()

    @op.post("/api/period/end")
    def period_end(confirm: str | None = Depends(confirmation)):
        with guard.begins(confirm):
            board.end_period()
        return state()

    def or_409(fn, *args) -> None:
        """Runs ``fn``; its ValueError is a 409. No answer is built, so it may run with the board locked."""
        try:
            fn(*args)
        except ValueError as e:
            raise HTTPException(409, str(e)) from e

    def refuse_409(fn, *args):
        """``or_409`` and then the state as the answer: never with the board locked (``state`` reads the team library)."""
        or_409(fn, *args)
        return state()

    def refuse_409_coded(fn, *args):
        """Like ``refuse_409``, the answer is {"code", "message"} so the panel can show its own text."""
        try:
            fn(*args)
        except ValueError as e:
            raise HTTPException(409, {"code": getattr(e, "code", "refused"), "message": str(e)}) from e
        return state()

    @op.post("/api/period/undo-end")
    def period_undo_end(body: UndoEnd | None = None):
        """Reopen a period that ended by the clock or by "end period": the final after a period end (final_reason
        "period_end" only) or the break after a middle period's end (#378). With ``display`` or ``seconds`` the clock is
        corrected in the same step and under the same hold of the board lock (no broadcast, relay sample or sound event
        sees the reopened period at its old end); a bad time is a 400 before anything changes."""
        seconds = None
        if body is not None:
            seconds = parse_mmss(body.display) if body.display is not None else body.seconds
        with board.lock:
            or_409(board.undo_period_end, seconds)
        engine.refresh_board()   # the period end left the digits dark: show the stopped clock again
        return state()

    @op.post("/api/game/overtime")
    def game_overtime(body: OvertimeStart):
        with guard.begins(body.confirm):
            or_409(board.start_overtime, body.minutes, body.sudden_death)
        return state()

    @op.post("/api/game/shootout")
    def game_shootout(confirm: str | None = Depends(confirmation)):
        with guard.begins(confirm), gated("shootout"):
            or_409(board.start_shootout)
        return state()

    @op.post("/api/game/end")
    def game_end(confirm: str | None = Depends(confirmation)):
        with guard.begins(confirm):
            board.end_game()
        return state()

    # "Spiel abbrechen", "Verwerfen" and "Spiel fortsetzen" one at a time (#233): taken first (outermost), only by them;
    # the board lock and the save lock come after it, the save lock never inside the board lock
    removal_lock = threading.Lock()

    def remove_game(*, abort_required: bool, check: Callable[[], None] | None = None) -> tuple[list[dict], bool]:
        """Remove the game on the board completely (#233): "Spiel abbrechen" and "Verwerfen" of the stored game that is
        the one on the board. A running game (past the faceoff, not final) is aborted first (final_reason "aborted"), so
        the journal writes its period end and game.end, the relay outbox takes the period end and the history keeps them
        in the game's own journal epoch; ``abort_required`` (the abort route): 409 when no game runs, nothing changes.
        Then the clear of "Neues Spiel" and the stored game is discarded (engine.discard_saved): no "Spiel fortsetzen".
        Only a practice leaves the stored game alone (#229): it is never saved, so that one is a real game.
        Abort and board reset happen under one hold of the board lock: no engine step, broadcast or relay sample sees the
        aborted final. The files and sides of a test game go after it (end_test_files: lock order). "Tafel nicht
        ansteuern" stays as it was (an operator who muted the board does not expect it to light up). Once the removal is
        under way the clear always finishes: a step that fails (a test game whose journal cannot end, 503 journal_error
        elsewhere) is logged and comes back as a warning {code, message}. ``check`` runs first in the same hold of the board
        lock and refuses by raising (nothing has changed then). Returns the warnings and whether a stored game was
        discarded. Callers hold ``removal_lock``."""
        nonlocal reset_failed
        warnings: list[dict] = []
        test_sides = ho_service.test_sides()
        with board.lock:
            if check is not None:
                check()
            if abort_required or board.game_running():
                try:
                    board.abort_game()
                except ValueError as e:
                    raise HTTPException(409, str(e)) from e
            muted = engine.board_mute
            practice = journal.practice_on_board      # never saved: the stored game is another, real one (#229)
            engine.disco, engine.disco_kind = False, "disco"
            try:
                engine.god_stop()
            except Exception:   # noqa: BLE001 - the game is being removed: the clear goes on
                logging.getLogger(__name__).exception("remove game: god mode did not stop")
                warnings.append(ABORT_WARNINGS["step"])
            test, number = journal.test, journal.on_board()
            # the new epoch is muted in its one pointer save, and so is the engine (journal_new_game), also when a hook of
            # the reset raises after it (#503); set and cleared in this hold of the board lock: no other new game sees it
            reset_failed = []                # a hook of the reset that raises is named, the clear goes on (#515)
            try:
                with journal.keeping_mute(muted):
                    board.reset()            # ends the journal of a test game too
                hooks_failed = reset_failed
            finally:
                reset_failed = None
            if hooks_failed:
                warnings.append(ABORT_WARNINGS["step"])
            test_ended = bool(test) and not journal.test
            if journal.test:                 # the card takes no pointer: the test keeps its journal, files and link
                logging.getLogger(__name__).warning("remove game: the test game's journal could not end")
                warnings.append(ABORT_WARNINGS["journal_error"])
        if test_ended and not end_test_files(test_sides, careful=True):
            warnings.append(ABORT_WARNINGS["step"])
        if new_game_after(careful=True):
            warnings.append(ABORT_WARNINGS["step"])
        # after the reset: an autosave still writing the old game finishes first (save lock)
        discarded = False if practice else engine.discard_saved(number)
        recheck_anchor_hold()           # the game it had replaced may be offered now: then the hold stays (AnchorHold)
        return list({w["code"]: w for w in warnings}.values()), discarded

    @op.post("/api/game/abort", dependencies=[Depends(auth.require_same_origin)])
    def game_abort():
        """"Spiel abbrechen" (#207, #233): the running game ends at once as final_reason "aborted" (409 when none runs or
        it is over), then it is removed completely (remove_game). The answer is the state of the fresh game (200); a step
        of the clear that failed is named in ``warnings`` [{code, message}]."""
        with removal_lock:      # a concurrent "Verwerfen" of the same game then finds no game any more (409)
            warnings, _ = remove_game(abort_required=True)
        out = state()
        if warnings:
            out["warnings"] = warnings
        return out

    # ---- pregame and postgame (docs/SPEC.md 4.11) -------------------------
    @op.post("/api/pregame")
    def pregame_set(body: PregameSet):
        return refuse_409(board.set_pregame, body.mode, body.minutes, body.seconds)

    @op.post("/api/pregame/start")
    def pregame_start(confirm: str | None = Depends(confirmation)):
        with guard.begins(confirm, when=lambda: board.pregame_active and not engine.disco):
            if engine.disco:
                raise HTTPException(409, disco_no_clock())
            or_409(board.pregame_start)
        return state()

    @op.post("/api/pregame/pause")
    def pregame_pause(confirm: str | None = Depends(confirmation)):
        # only the pause of the warm-up that runs by itself (#420) makes the countdown the operator's, and so a game to store
        with guard.begins(confirm, when=board.pregame_touched):
            or_409(board.pregame_pause)
        return state()

    @op.post("/api/pregame/reset")
    def pregame_reset():
        return refuse_409(board.pregame_reset)

    @op.post("/api/pregame/back")
    def pregame_back():
        """"Zurück ins Pregame" after an accidental "Spiel beginnen": only while the game is pristine (409 otherwise)."""
        def back() -> None:
            with board.lock:
                board.back_to_pregame()
                hold_again()
        refuse_409_coded(back)
        engine.refresh_board()
        return state()

    discarded_epoch = 0      # the journal epoch of the last "Verwerfen" (state ``pregame.discarded``, #575)

    @op.post("/api/pregame/discard", dependencies=[Depends(auth.require_same_origin)])
    def pregame_discard():
        """"Verwerfen" of the prepared game on the Start page (#564): "Neues Spiel", plus both teams cleared and the
        game mode back to the clock's default. Only in the pregame of an untouched game (409 ``not_pristine``, checked in
        the same hold as the reset): a game that has begun is never discarded this way, also not one that ran and was put back
        to an untouched board and into the pregame ("Zurück ins Pregame"): its journal says it began (``Journal.began``). A
        started warm-up countdown is part of the preparation, so the save it left goes too, also the one of the preparation a
        restart took off the board (the fresh board then has no number of its own yet); the save of any other game stays, and
        so does every save with something in it."""
        number = None

        @contextlib.contextmanager
        def untouched_pregame():
            nonlocal number, discarded_epoch
            with engine.saving(), board.lock:
                on_board = journal.on_board()
                if (engine.disco or not (board.pregame_active and board.is_pristine())
                        or (on_board is not None and journal.began())):
                    raise HTTPException(409, {"code": "not_pristine", "message": "Das Spiel hat schon begonnen."})
                if not journal.practice_on_board:
                    # after a restart: the game the restart took off the board, unless it was played
                    number = on_board if on_board is not None else None if journal.began() else journal.game
                yield
                # still the hold of the reset (#576): a mode picked on another device comes after the default one
                discarded_epoch = journal.epoch      # the panels' bars of the discarded preparation go (#575)
                default = config.get("default_preset")
                board.change_preset(default if default and board.find_preset(default) else DEFAULT_PRESET)

        with removal_lock:
            new_game_reset(untouched_pregame())
            if number is not None:
                engine.discard_saved(number, empty_only=True)
            clear_ho_test_sides()
            engine.refresh_board()
        recheck_anchor_hold()
        return state()

    @op.post("/api/prestart")
    def prestart_set(body: PrestartSet):
        """After "Spiel beginnen", before the first start of the game clock: the board shows the time of day (the
        default) or the game time. 409 once the game clock has run."""
        return refuse_409(board.set_prestart_time, body.time)

    @op.post("/api/pregame/begin")
    def pregame_begin(body: BeginBody | None = None):
        """"Spiel beginnen": leave the pregame, the board shows the game's starting time; the clock is not started.
        Linked to hockey-online: while hockey-online is not Live (or cannot be read) the answer is 409
        ``ho_not_live`` / ``ho_offline`` and nothing changes, unless ``override`` is true ("Trotzdem beginnen")."""
        ho = ho_service.status()
        with guard.begins(body.confirm if body else None, when=lambda: board.pregame_active):
            begins = board.pregame_active
            if begins and ho.get("linked") and not ho.get("live") and not (body and body.override):
                if not ho.get("reachable"):
                    raise HTTPException(409, {"code": "ho_offline", "message": "Ohne Verbindung zu HockeyOnline beginnen?"})
                raise HTTPException(409, {"code": "ho_not_live", "message": "Der Punktrichter hat noch nicht auf Live "
                                          "geschaltet. Trotzdem beginnen?"})
            board.begin_game()
            lit = False
            if begins:
                release_hold_for_a_game()   # a new game begins (not a practice): its clock is the truth
                lit = end_practice_mute()
        if lit:
            engine.refresh_board()
        return state()

    # The Einlauf (docs/SPEC.md 4.11, "Einlauf"): the Einlauf song, then hall light off (the Shelly), the Einlauf light scene.
    # Its state is only "running" for the panel's button: ``pregame.entrance`` in the snapshot, off again when the song
    # ended, the operator stopped it or the pregame is over. Cost: one Shelly request (at most 2 s), one light press and
    # one sound call per tap, nothing in the background (the song's end is read from the snapshot that is published anyway).
    entrance = {"on": False, "tile": None, "at": 0.0, "starting": False, "cancel": False}
    entrance_mu = threading.Lock()      # guards ``entrance``; never held across a light or sound call

    def entrance_conf() -> dict:
        from .lights.settings import DEFAULT_ENTRANCE
        return lights.settings.get()["entrance"] if lights is not None else dict(DEFAULT_ENTRANCE)

    def entrance_song(conf: dict) -> dict:
        """Start the Einlauf song: {ok, message?, tile?}. Never raises: the lights run whatever the song does."""
        from .sound.entrance import find_tile
        from .sound.errors import SoundError
        if sound is None:
            return {"ok": False, "code": "unavailable", "message": "Kein Sound-System: der Einlauf-Song wird nicht gespielt."}
        try:
            tile = find_tile(sound.request("board").json(), sound.request("library").json(), conf["song"])
            if tile is None:
                return {"ok": False, "code": "not_found",
                        "message": f"Einlauf-Song \u201e{conf['song']}\u201c nicht gefunden: erst einem Soundboard-Feld zuordnen oder im Admin einen anderen Song wählen."}
            sound.request("play", {"tile_id": tile["id"]})
        except SoundError as e:
            return {"ok": False, "code": e.code, "message": e.message}
        return {"ok": True, "tile": tile["id"], "name": tile.get("label")}

    def entrance_lights(**args) -> dict:
        """The Daslight part: {ok, ...}; Daslight not connected is silent (ok False, code offline, no message)."""
        from .lights.service import LightError
        if lights is None:
            return {"ok": False, "code": "offline"}
        try:
            return {"ok": True, **lights.call("entrance", **args)}
        except LightError as e:
            return {"ok": False, "code": e.code, **({} if e.code == "offline" else {"message": e.message})}

    def entrance_hall(conf: dict) -> dict:
        """The hall light off (the Shelly): {ok, code, message?}. Not set up or switched off in the admin: skipped silently
        (the reason is only in ``entrance_result``); an unreachable relay never stops the song or the scene. Runs in this
        request's thread (this route is a plain ``def``), with the Shelly's own 2 s timeout."""
        from .lights.shelly import ShellyError
        if lights is None or not conf["hall_off"]:
            return {"ok": False, "code": "skipped"}
        try:
            lights.shelly.set(False)
        except ShellyError as e:
            return {"ok": False, "code": e.code, **({} if e.code == "unconfigured" else {"message": e.message})}
        return {"ok": True, "code": "off"}

    def entrance_stop_parts(tile: str | None, scene: str) -> None:
        """Silence the Einlauf song (only while it is the one that plays: never a song the operator started since) and
        switch the Einlauf scene off."""
        if sound is not None and tile and (sound.snapshot().get("music") or {}).get("tile_id") == tile:
            from .sound.errors import SoundError
            with contextlib.suppress(SoundError):
                sound.request("stop", {"layer": "music"})
        entrance_lights(scene=scene, stop=True)

    @op.post("/api/pregame/entrance")
    def pregame_entrance():
        """"Einlauf starten": only in the pregame (409 otherwise). The result of the song and the lights comes with the
        state as ``entrance_result``; a missing song or MUSIK STOPP does not stop the lights. While it runs (or starts) a
        second call is a no-op that returns the state (a double tap never restarts the song). It counts as running only
        when the song or the lights did something; otherwise the reasons come back in ``entrance_result``."""
        if not board.pregame_active:
            raise HTTPException(409, "No pregame: the Einlauf is only possible before the first faceoff of a new game.")
        with entrance_mu:
            if entrance["on"] or entrance["starting"]:
                return state()
            entrance.update(starting=True, cancel=False)
        conf = entrance_conf()
        try:
            song = entrance_song(conf)      # the music first: neither the Shelly nor Daslight may delay it
            result = {"hall": entrance_hall(conf), "lights": entrance_lights(scene=conf["scene"]), "song": song}
        except BaseException:
            with entrance_mu:
                entrance["starting"] = False
            raise
        ran = bool(result["song"].get("ok") or result["lights"].get("ok") or result["hall"].get("ok"))
        with entrance_mu:
            cancelled = entrance["cancel"]
            entrance.update(starting=False, cancel=False, on=ran and not cancelled, tile=result["song"].get("tile"), at=time.monotonic())
        if ran and cancelled:       # "Einlauf stoppen" came in while it was starting: undo what the start did
            entrance_stop_parts(result["song"].get("tile"), conf["scene"])
            entrance["tile"] = None
        board.touch()
        return {**state(), "entrance_result": result}

    @op.post("/api/pregame/entrance/stop")
    def pregame_entrance_stop():
        """"Einlauf stoppen": the song stops (only while it is the Einlauf song that plays) and the Einlauf scene goes off;
        the hall light stays as it is. Does not wait for a start that is still in flight (that start undoes itself).
        409 outside the pregame."""
        if not board.pregame_active:
            raise HTTPException(409, "No pregame: the Einlauf is only possible before the first faceoff of a new game.")
        with entrance_mu:
            tile, was_on, starting = entrance["tile"], entrance["on"], entrance["starting"]
            if starting:
                entrance["cancel"] = True
            entrance.update(on=False, tile=None)
        if not starting:
            entrance_stop_parts(tile, entrance_conf()["scene"])
        board.touch()
        return state()

    @op.post("/api/postgame/clock")
    def postgame_clock():
        """"Uhrzeit auf der Tafel": the time of day on the board now instead of after the delay."""
        return refuse_409(board.show_postgame_clock)

    @op.post("/api/shootout/attempt")
    def shootout_attempt(body: ShootoutAttempt):
        team_or_400(body.team)
        with gated("shootout"):
            or_409(board.attempt, body.team, body.scored)
        return state()

    @op.post("/api/shootout/undo")
    def shootout_undo():
        with gated("shootout"):
            or_409(board.undo_attempt)
        return state()

    @op.post("/api/shootout/finish")
    def shootout_finish(body: ShootoutFinish):
        team_or_400(body.winner)
        with gated("shootout"):
            or_409(board.finish_shootout, body.winner)
        return state()

    @op.post("/api/intermission")
    def intermission(body: Intermission):
        with guard.begins(body.confirm):   # check and start in one hold (see clock_start)
            if engine.god.active:
                raise HTTPException(409, "Gott-Modus is on: no intermission countdown. Leave Gott-Modus first.")
            or_409(board.start_intermission, None if body.minutes is None else body.minutes * 60)
        return state()

    @op.post("/api/period")
    def period(body: PeriodSet):
        with guard.begins(body.confirm):
            or_409(board.set_period, body.value)
        return state()

    def multi_gate(what: str) -> None:
        """Multi-field mode (#217): game events are entered on the Spielbericht. 409 {"code": "multi_field", "message"}."""
        try:
            board.refuse_game_events(what)
        except Refused as e:
            raise HTTPException(409, {"code": e.code, "message": str(e)}) from e

    @contextlib.contextmanager
    def gated(what: str):
        """The multi_field check and the mutation in one hold of the board lock (the gate cannot turn on in between).
        The answer is built after the hold: ``state()`` reads the team library, and the lock order is the team library
        first, then the board (a team save holds the library while it goes for the board, #416)."""
        with board.lock:
            multi_gate(what)
            yield

    def no_pregame(what: str) -> None:
        """Before the first faceoff there is no goal, penalty or timeout (docs/SPEC.md 4.11): the pregame screen has no
        such keys, and a stray call must not leave hidden state behind."""
        try:
            board.refuse_in_pregame(what)
        except ValueError as e:
            raise HTTPException(409, str(e)) from e

    @op.post("/api/score")
    def score(body: ScoreChange):
        team_or_400(body.team)
        with gated("goal"):
            no_pregame("goal")
            gid, game = None, None
            if body.value is not None:
                board.set_score(body.team, body.value)
            elif body.delta is not None:
                with board.lock:           # the goal and its id in one hold: concurrent presses each get their own goal_id
                    board.goal(body.team, body.delta)
                    if body.delta > 0:     # the added goal's id: the scorer pad targets exactly this goal
                        from .history import local_rows
                        mine = [r for r in local_rows(journal.entries(), board._regular_length or board.clock.period_length)
                                if r["kind"] == "goal" and r["side"] == body.team]
                        gid = mine[-1]["id"] if mine else None
                        game = (journal.epoch, journal.on_board())
            else:
                raise HTTPException(400, "give delta or value")
        out = state()      # after the hold, like every answer (see gated)
        if gid and (journal.epoch, journal.on_board()) != game:
            gid = None     # another game came to the board before the answer was read (#432): its id is not this state's
        return {**out, "goal_id": gid} if gid else out

    @op.post("/api/penalty/add")
    def penalty_add(body: PenaltyAdd):
        team_or_400(body.team)
        with gated("penalty"):
            no_pregame("penalty")
            try:
                board.add_penalty(body.team, body.minutes, body.number, double=body.double, name=body.name.strip(),
                                  misconduct=body.misconduct, slot=body.slot)
            except ValueError as e:
                raise HTTPException(409 if str(e).startswith("slot") and "taken" in str(e) else 400, str(e)) from e
        return state()

    def one_target(slot: int | None, pid: list[int] | None, required: bool) -> tuple | None:
        """The pid as the board takes it; 400 for both a slot and a pid (or for neither, when one is required)."""
        if slot is not None and pid is not None:
            raise HTTPException(400, "give slot or pid, not both")
        if required and slot is None and pid is None:
            raise HTTPException(400, "give slot or pid")
        return tuple(pid) if pid is not None else None

    @op.post("/api/penalty/clear")
    def penalty_clear(body: PenaltyClear):
        team_or_400(body.team)
        with gated("penalty"):
            pid = one_target(body.slot, body.pid, required=False)
            if pid is None:
                board.clear_penalty(body.team, body.slot)
            else:
                try:
                    board.clear_penalty(body.team, pid=pid)
                except ValueError as e:      # it has ended or moved on meanwhile (another panel, the clock)
                    raise HTTPException(409, str(e)) from e
        return state()

    @op.post("/api/penalty/edit")
    def penalty_edit(body: PenaltyEdit):
        team_or_400(body.team)
        with gated("penalty"):
            no_pregame("penalty")      # nor one typed into a free row: it would store this board as a game (#442)
            pid = one_target(body.slot, body.pid, required=True)
            remaining = remaining_arg(body.remaining)
            if remaining is not None and not 0 <= remaining <= 1200:
                raise HTTPException(400, "remaining must be between 0 and 20:00")
            extra = {} if pid is None else {"pid": pid}      # a slot edit calls the board exactly as before (#121)
            try:
                board.edit_penalty(body.team, body.slot, remaining=remaining, number=body.number,
                                   hold=body.hold, adjust=body.adjust, set_number=body.set_number,
                                   name=None if body.name is None else body.name.strip(), **extra)
            except ValueError as e:
                raise HTTPException(409, str(e)) from e
        return state()

    @op.post("/api/misconduct/edit")
    def misconduct_edit(body: MisconductEdit):
        team_or_400(body.team)
        with gated("penalty"):
            no_pregame("penalty")      # nor one typed into a free row: it would store this board as a game (#442)
            remaining = remaining_arg(body.remaining)
            if remaining is not None and not 0 <= remaining <= 1200:
                raise HTTPException(400, "remaining must be between 0 and 20:00")
            board.edit_misconduct(body.team, body.row, remaining=remaining, number=body.number, adjust=body.adjust,
                                  set_number=body.set_number, name=None if body.name is None else body.name.strip())
        return state()

    @op.post("/api/misconduct/clear")
    def misconduct_clear(body: MisconductClear):
        team_or_400(body.team)
        with gated("penalty"):
            board.clear_misconduct(body.team, body.row)
        return state()

    @op.post("/api/penalty/undo-release")
    def penalty_undo_release():
        with gated("penalty"):
            try:
                board.undo_release()
            except ValueError as e:
                raise HTTPException(409, str(e)) from e
        return state()

    @op.post("/api/penalty/auto-release")
    def penalty_auto_release(body: AutoRelease):
        with board.lock:
            board.auto_release = body.on
            board.touch()
        return state()

    @op.post("/api/penalty")
    def penalty(body: PenaltySet):
        team_or_400(body.team)
        with gated("penalty"):
            no_pregame("penalty")
            board.set_penalty(body.team, body.slot, body.minutes, body.number)
        return state()

    @op.post("/api/timeout")
    def timeout(body: TeamOnly):
        team_or_400(body.team)
        with gated("timeout"):
            no_pregame("timeout")
            with board.lock:   # check and start in one hold (see clock_start)
                if engine.god.active:
                    raise HTTPException(409, "Gott-Modus is on: no timeout countdown. Leave Gott-Modus first.")
                try:
                    board.call_timeout(body.team)
                except ValueError as e:
                    raise HTTPException(409, str(e)) from e
        return state()

    @op.post("/api/timeout/cancel")
    def timeout_cancel():
        # no multi_field gate: ending a running timeout is no game event and the operator needs the way out (#217)
        with board.lock:
            team = board.timeout_team
            board.timeout.cancel()
            board.timeout_team = None
            board.touch()
            journal.append(board, "timeout.cancel", {"team": team})
        return state()

    @op.post("/api/timeout/undo")
    def timeout_undo(body: TeamOnly):
        """Issue #370: the team's last timeout taken back (the panel's long press on the Auszeit key, no question): a
        running one ends like a cancel, the count stands as before, the journal's ``timeout.undo`` names the timeout
        (the Verlauf drops it). Gated like /api/timeout; 409 when the team has none to take back. Not sent to
        hockey-online (tk.v2 has no retract for a timeout, docs/API.md)."""
        team_or_400(body.team)
        with gated("timeout"):
            try:
                board.undo_timeout(body.team)
            except ValueError as e:
                raise HTTPException(409, str(e)) from e
        return state()

    @op.post("/api/tenmin")
    def tenmin(body: TenMin):
        with board.lock:
            team_or_400(body.team)
            multi_gate("ten-minute lamp")
            no_pregame("ten-minute lamp")
            board.set_ten_min_lamp(body.team, body.on)
            journal.append(board, "misconduct.lamp", {"team": body.team, "on": body.on})
        return state()

    @op.post("/api/board/time")
    def board_time():
        """"Uhrzeit auf der Tafel" after "Tafel leeren" (#258): only while no game is in progress (idle, after a final), 409 {"code": "game_on" | "idle_clock_off" | "clock_not_synced"} otherwise; 409 while "Tafel nicht ansteuern" or the test mode is on."""
        if not engine.transport.tx_enabled:
            raise HTTPException(409, "TX disabled")
        def show() -> None:
            try:
                engine.show_time()
            except BoardTimeRefused as e:    # before tx_guard turns every PermissionError into a plain 409
                raise HTTPException(409, {"code": e.code, "message": str(e)}) from e
        tx_guard(show)
        return {"shown": True}

    @op.post("/api/board/clear")
    def board_clear():
        if not engine.transport.tx_enabled:
            raise HTTPException(409, "TX disabled")
        tx_guard(engine.clear_board)          # 409 while "Tafel nicht ansteuern" is on
        return {"cleared": True}

    def new_game_reset(hold: contextlib.AbstractContextManager | None = None) -> None:
        """"Neues Spiel" (/api/reset): the board back to a fresh game in its idle state (time of day when the idle clock is
        on), out of every mode and test game, a new journal epoch. ``hold``: the guard's check and its locks (#442)."""
        sides = ho_service.test_sides()
        with hold if hold is not None else contextlib.nullcontext():
            engine.disco, engine.disco_kind = False, "disco"
            engine.god_stop()
            test_over = end_test_step(sides)   # a test game ends with its files (the panel asked "Testspiel beenden?" first)
            board.reset()
        # "Neues Spiel" ended "Tafel nicht ansteuern" with the new epoch of the reset in the hold (journal_new_game): no unmute
        # here, it would end a mute another device set since (#572)
        test_over()
        new_game_after()

    def new_game_after(*, careful: bool = False) -> list[str]:
        """The steps of a new game after ``board.reset`` (shared by "Neues Spiel" and the abort). ``careful`` (the abort,
        #233): a step that fails is logged and the steps after it still run; the names of the failed ones come back.
        Otherwise the first failure raises, as before."""
        # The warm-up stored for the game before (#579) goes first, before the answer. Not inside the reset's hold: that hold has the
        # board lock, and no step under it waits for the card (unlink and fsync); an autosave in between removes it too.
        steps = [("warmup", engine.forget_sequence),
                 ("anchor_hold", recheck_anchor_hold),   # the fresh board's clock goes out unless a game is offered
                 ("ho_unlink", ho_service.unlink),       # the hockey-online game link ends
                 ("colours", one_game_colours_end),
                 ("refresh", engine.refresh_board)]
        if lights is not None:
            steps.append(("lights", lights.new_game))    # light automation is opt-in per game (docs/LIGHTS.md)
        failed: list[str] = []
        for name, fn in steps:
            if not careful:
                fn()
                continue
            try:
                fn()
            except Exception:   # noqa: BLE001 - the abort finishes its clear; the step is named in the answer
                logging.getLogger(__name__).exception("abort: new game step %s failed", name)
                failed.append(name)
        return failed

    @op.post("/api/reset")
    def reset(confirm: str | None = Depends(confirmation)):
        new_game_reset(guard.replaces(confirm))
        return state()

    # ---- frame lab ----------------------------------------------------
    @app.get("/api/frames")
    def frames(limit: int = 100):
        return list(engine.recent)[-limit:]

    @app.post("/api/decode")
    def decode(body: RawSend):
        try:
            return protocol.decode(protocol.parse_hex(body.hex)).to_dict()
        except protocol.ProtocolError as e:
            raise HTTPException(400, str(e)) from e

    @lab.post("/api/send/raw")
    def send_raw(body: RawSend):
        try:
            data = protocol.parse_hex(body.hex)
        except protocol.ProtocolError as e:
            raise HTTPException(400, str(e)) from e
        if body.line not in engine.lines:
            raise HTTPException(400, f"no line {body.line!r} configured")
        tx_guard(engine.send, data, body.repeat, line=body.line)
        return {"sent": data.hex(" "), "repeat": body.repeat, "line": body.line}

    @lab.post("/api/send/score")
    def send_score():
        return {"sent": tx_guard(engine.send_score, wait=True).hex(" ")}

    @lab.get("/api/effects")
    def effects_list():
        from .effects import EFFECTS
        return {"available": sorted(EFFECTS), "current": engine.effects.current}

    @lab.post("/api/effects/play")
    def effects_play(body: EffectPlay):
        if not engine.transport.tx_enabled:
            raise HTTPException(409, "TX disabled")
        tx_guard(engine.refuse_if_muted)        # 409 while "Tafel nicht ansteuern" is on
        multi_gate("effect")                    # 409 multi_field: the board belongs to the match report
        try:
            engine.effects.play(body.name, body.loops, body.speed, body.max_duration_s)
        except KeyError as e:
            raise HTTPException(404, f"unknown effect {body.name}") from e
        return {"playing": body.name}

    @lab.post("/api/effects/stop")
    def effects_stop():
        engine.effects.stop()
        return {"playing": None}

    @lab.post("/api/mark")
    def mark(body: Mark):
        return engine.mark(body.label)

    @lab.get("/api/captures")
    def captures():
        if not captures_dir.exists():
            return []
        return sorted(p.name for p in captures_dir.iterdir() if p.suffix in (".md", ".jsonl", ".txt"))

    @lab.get("/api/captures/{name}")
    def capture(name: str):
        path = (captures_dir / name).resolve()
        if path.parent != captures_dir.resolve() or not path.exists():
            raise HTTPException(404, "capture not found")
        out, prev = [], None
        for i, r in enumerate(read_any(path)):
            if r.mark is not None:
                out.append({"i": i, "t": r.t, "mark": r.mark})
            elif (r.line, r.data) != prev:
                out.append({"i": i, "t": r.t, "line": r.line, **protocol.decode(r.data).to_dict()})
            prev = (r.line, r.data)
        return out

    @lab.post("/api/replay")
    def replay(body: Replay):
        path = (captures_dir / body.file).resolve()
        if path.parent != captures_dir.resolve() or not path.exists():
            raise HTTPException(404, "capture not found")
        records = read_any(path)
        if body.index >= len(records) or records[body.index].data is None:
            raise HTTPException(400, "no frame at that index")
        rec = records[body.index]
        if rec.line not in engine.lines:
            raise HTTPException(400, f"capture is from line {rec.line!r}, which is not configured")
        data = protocol.strip_idle(rec.data)
        tx_guard(engine.send, data, line=rec.line)
        return {"sent": data.hex(" "), "line": rec.line}

    # ---- platform: session, admin, remote pairing, config, custom presets, autosave ----
    def admin_ref(sid: str | None) -> str | None:
        """Names an admin session, never opens one (#580): the panel locks only a session it opened for a code."""
        return hashlib.sha256(sid.encode()).hexdigest()[:16] if sid else None

    def session_info(ident: Identity) -> dict:
        out = {"role": ident.role, "admin_until": ident.admin_until, "language": config.language,
               "pin_is_default": config.pin_is_default, "paired": ident.paired,
               "admin_ref": admin_ref(ident.admin_sid)}
        if ident.trainer:            # the playlists this trainer phone created (it edits and deletes only these, #29)
            out["own_playlists"] = own_playlists(ident.device_id or "")
        return out

    def own_playlists(device_id: str) -> list[str]:
        """The trainer's owned ids that are still on the board (an operator may have deleted one, a restore dropped it).
        Read only; api_sound.py forgets stale ids when a trainer creates or deletes. Without an answer from the sound
        process there is nothing to edit anyway: empty."""
        owned = config.trainer_playlists(device_id)
        if not owned or sound is None:
            return []
        from .api_sound import board_playlist_ids
        from .sound.errors import SoundError
        try:
            ids = board_playlist_ids(sound)
        except SoundError:
            return []
        except (ValueError, TypeError, KeyError, AttributeError):   # a garbled reply never breaks the session
            logging.getLogger(__name__).warning("own playlists: unexpected answer from the sound process")
            return []
        return [pid for pid in owned if pid in ids]

    @app.get("/api/session")
    def get_session(request: Request):
        return session_info(auth.resolve(request))

    @app.post("/api/admin/unlock", dependencies=[Depends(auth.require_operator)])
    def admin_unlock(body: PinBody, request: Request, response: Response):
        if auth.resolve(request).token_id is not None:  # a token never opens an admin session (and its credentials)
            raise HTTPException(403, "the admin area is unlocked with the PIN on the panel, not with an API token")
        sid = auth.unlock(request, body.pin)
        response.set_cookie(ADMIN_COOKIE, sid, httponly=True, samesite="lax", path="/")
        ident = auth.resolve(request)
        return session_info(Identity("admin", auth.admin_until(sid), ident.device_id, sid))

    @app.post("/api/admin/lock")
    def admin_lock(request: Request, response: Response, body: LockBody | None = None):
        meant = body.admin_ref if body else None
        current = auth.resolve(request).admin_sid
        if meant and current and admin_ref(current) != meant:
            raise HTTPException(409, {"code": "other_session", "message": "Another admin session."})
        auth.lock(request.cookies.get(ADMIN_COOKIE))
        if not meant:       # a meant lock keeps the cookie: a newer unlock's may have replaced it on the way (auth.unlock keeps
            # the sessions before it until they expire, up to 10 min)
            response.delete_cookie(ADMIN_COOKIE, path="/")
        ident = auth.resolve(request)
        role = ident.role if ident.role in ("viewer", "trainer") else "operator"
        return session_info(Identity(role, None, ident.device_id))

    # ---- security credentials: the PIN, API tokens, paired devices and the pairing link need the PIN-unlocked admin
    #      area (require_admin_session); an API token operates and configures the rink but gets 403 here ----
    @app.post("/api/admin/pin", dependencies=[Depends(auth.require_same_origin)])
    def admin_pin(body: NewPin, request: Request, ident: Identity = Depends(auth.require_admin_session)):
        if body.repeat is not None and body.repeat != body.new:
            raise HTTPException(422, "the new PIN and its repetition differ")
        auth.change_pin(request, ident.admin_sid, body.current, body.new)
        return session_info(ident)

    def server_port(request: Request) -> int | None:
        return (request.scope.get("server") or (None, 8080))[1]

    # ---- API tokens (super admin API, docs/API.md): created in the admin area with the PIN, shown once ----
    @app.get("/api/admin/tokens", dependencies=[Depends(auth.require_admin)])
    def tokens_list():
        return auth.tokens.list()

    @app.post("/api/admin/tokens", dependencies=[Depends(auth.require_admin_session)])
    def tokens_create(body: TokenNew):
        from .tokens import TokenError
        try:
            rec, token = auth.tokens.create(body.name)
        except TokenError as e:
            raise HTTPException(409, str(e)) from e
        return {**rec, "token": token}

    @app.delete("/api/admin/tokens/{token_id}", dependencies=[Depends(auth.require_admin_session)])
    def tokens_revoke(token_id: str):
        if not auth.tokens.revoke(token_id[:16]):
            raise HTTPException(404, "unknown token")
        return {"revoked": token_id[:16], "tokens": auth.tokens.list()}

    def pairing_base(request: Request) -> str:
        """The address a phone reaches the clock under: public_url, else the LAN IP and port."""
        base = config.get("public_url")
        if not base:
            port = server_port(request)
            host = lan_ip() or request.url.hostname or "localhost"
            base = f"http://{host}:{port}" if port else f"http://{host}"
        return base

    def pairing_url(request: Request) -> tuple[str, float]:
        token, expires = auth.current_pairing_token()
        return f"{pairing_base(request).rstrip('/')}/r/{token}", expires

    trainer_mod.install(app, auth, WEB, pairing_base, asset_build=asset_build)   # trainer QR, /t/<token>, /trainer (issue #29)
    eismeister_link.install(app, auth, pairing_base)       # permanent Eismeister link, /e/<token> (issue #66)

    @app.get("/api/remote/qr.svg", dependencies=[Depends(auth.require_admin_session)])
    def remote_qr(request: Request):
        url, _ = pairing_url(request)
        buf = io.BytesIO()
        segno.make(url, error="m").save(buf, kind="svg", scale=8, border=2)
        return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    @app.get("/api/remote", dependencies=[Depends(auth.require_admin_session)])
    def remote_info(request: Request):
        url, expires = pairing_url(request)
        return {"url": url, "expires_at": expires, "devices": config.devices()}

    @app.post("/api/remote/revoke", dependencies=[Depends(auth.require_admin_session)])
    def remote_revoke(body: RevokeBody | None = None):
        n = config.revoke_devices(body.id if body else None)
        return {"revoked": n, "devices": config.devices()}

    @app.post("/api/remote/rename", dependencies=[Depends(auth.require_same_origin), Depends(auth.require_admin)])
    def remote_rename(body: RenameBody):
        name = " ".join(body.name.split())          # no control characters or runs of white space
        if (not name or any(ord(c) < 32 or ord(c) == 127 or unicodedata.category(c) in INVISIBLE_CATEGORIES
                            for c in body.name)
                or not any(unicodedata.category(c)[0] not in "CZ" for c in name)):
            raise HTTPException(422, "name must be 1 to 40 visible characters")
        if config.rename_device(body.id, name) is None:
            raise HTTPException(404, "unknown device")
        return {"devices": config.devices()}

    # ---- emergency override (Notfall-Zugang, docs/SPEC.md 5.2) ----
    # The printed sheet carries /o/<code>: a reusable code that pairs any device as operator. Admin creates it; the
    # plain code is returned once (with the QR codes for the sheet) and only its salted hash is kept.
    install_log_redaction()         # uvicorn's access log would otherwise write /o/<code> to the journal

    def override_bases(request: Request) -> list[str]:
        """Base URLs for the sheet: public_url if set, else the mDNS name (<hostname>.local) and the current LAN IP."""
        public = config.get("public_url")
        if public:
            return [public.rstrip("/")]
        port = server_port(request)
        suffix = f":{port}" if port and port != 80 else ""
        bases = []
        name = socket.gethostname().split(".")[0]
        if name and name != "localhost":
            bases.append(f"http://{name}.local{suffix}")
        ip = lan_ip()
        if ip:
            bases.append(f"http://{ip}{suffix}")
        return bases or [f"http://{request.url.hostname or 'localhost'}{suffix}"]

    def override_view(request: Request, **extra) -> dict:
        info = config.override_info()
        return {"configured": info is not None, "created_at": info["created_at"] if info else None,
                "devices": config.devices(via="override"), "bases": override_bases(request), **extra}

    @app.get("/api/override", dependencies=[Depends(auth.require_admin)])
    def override_get(request: Request):
        return override_view(request)

    @app.post("/api/override", dependencies=[Depends(auth.require_same_origin), Depends(auth.require_admin_session)])
    def override_create(request: Request, body: OverrideBody | None = None):
        """Create or regenerate. The only response that ever carries the plain code (not cached)."""
        revoked = config.revoke_devices(via="override") if body and body.revoke_devices else 0
        _, code = config.create_override()
        urls = [f"{b}/o/{code}" for b in override_bases(request)]
        qr = []
        for u in urls:
            buf = io.BytesIO()
            segno.make(u, error="m").save(buf, kind="svg", border=4, xmldecl=False, omitsize=True)   # viewBox: scales
            qr.append(buf.getvalue().decode())
        data = override_view(request, code=code, urls=urls, qr=qr, revoked=revoked)
        return Response(json.dumps(data), media_type="application/json",
                        headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

    @app.post("/api/override/disable", dependencies=[Depends(auth.require_same_origin), Depends(auth.require_admin_session)])
    def override_disable(request: Request, body: OverrideBody | None = None):
        revoked = config.revoke_devices(via="override") if body and body.revoke_devices else 0
        config.clear_override()
        return override_view(request, revoked=revoked)

    def override_page(status: int, title: str, text: str, en: str, headers: dict | None = None) -> HTMLResponse:
        return HTMLResponse(OVERRIDE_PAGE.format(title=title, text=text, en=en), status_code=status,
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", **(headers or {})})

    @app.get("/o/{code}", include_in_schema=False)
    def override_pair(code: str, request: Request):
        try:
            ok = auth.check_override(request, code)
        except HTTPException as e:
            if e.status_code != 429:
                raise
            return override_page(429, "Zu viele Versuche", "Bitte eine Minute warten und den QR-Code erneut scannen.",
                                 "Too many attempts. Wait a minute and scan again.", {"Retry-After": str(60)})
        if not ok:
            return override_page(404, "Link ungültig",
                                 "Dieser Notfall-Link gilt nicht (mehr). Bitte das aktuelle Notfall-Blatt verwenden "
                                 "oder einen Admin fragen.",
                                 "This emergency link is not valid. Use the current emergency sheet or ask an admin.")
        resp = RedirectResponse("/panel", status_code=303)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if auth.resolve(request).role not in ("viewer", "trainer"):    # already operator (paired cookie or the panel)
            return resp
        if not auth.allow_override_pairing(request):
            return override_page(429, "Zu viele Geräte", "Von diesem Gerät wurden zu viele Notfall-Zugänge eingerichtet. "
                                 "Bitte zehn Minuten warten.", "Too many emergency pairings from this address. "
                                 "Wait ten minutes.", {"Retry-After": str(OVERRIDE_PAIR_WINDOW_S)})
        _, device_token = config.add_override_device("Notfall: " + device_name(request.headers.get("user-agent", "")))
        resp.set_cookie(OP_COOKIE, device_token, httponly=True, samesite="lax", path="/",
                        max_age=10 * 365 * 24 * 3600)
        return resp

    @app.get("/r/{token}", include_in_schema=False)
    def pair(token: str, request: Request):
        if not auth.consume_pairing_token(token):
            return override_page(410, "Link abgelaufen", "Dieser Kopplungs-Link gilt nicht mehr (abgelaufen oder schon benutzt). "
                                 "Bitte am Panel einen neuen QR-Code zeigen lassen.",
                                 "This pairing link has expired or was already used. Ask for a new QR code on the panel.")
        _, device_token = config.add_device(device_name(request.headers.get("user-agent", "")))
        resp = RedirectResponse("/panel", status_code=303)
        resp.set_cookie(OP_COOKIE, device_token, httponly=True, samesite="lax", path="/",
                        max_age=10 * 365 * 24 * 3600)
        return resp

    def config_view() -> dict:
        from . import __version__
        return {"language": config.language, "default_preset": config.get("default_preset"),
                "public_url": config.get("public_url"), "ip": lan_ip(), "version": __version__,
                "tx_enabled": engine.transport.tx_enabled,
                "screensaver_minutes": config.get("screensaver_minutes", 10),
                "display_off_minutes": config.get("display_off_minutes", 30),
                "display_rotation": config.get("display_rotation", 0),
                "idle_clock": engine.idle_clock,
                "postgame_clock_delay_s": int(engine.postgame_delay_s),
                "last_minute_interval_ms": round(engine.last_minute_interval_s * 1000),
                "logo": logo_path() is not None or bool(memory_logo)}

    @app.get("/api/config", dependencies=[Depends(auth.require_operator)])
    def get_config():
        return config_view()

    @app.post("/api/config")
    def set_config(body: ConfigSet, request: Request, ident: Identity = Depends(auth.require_operator)):
        changes = body.model_dump(exclude_none=True)
        if set(changes) - {"language"} and ident.role != "admin":
            raise HTTPException(401, "admin required")  # operators may switch the language only
        if "default_preset" in changes and board.find_preset(changes["default_preset"]) is None:
            raise HTTPException(404, f"unknown preset {changes['default_preset']}")
        url = changes.pop("public_url").strip() if "public_url" in changes else None
        if url is not None and url and not url.startswith(("http://", "https://")):
            raise HTTPException(400, "public_url must start with http:// or https://")
        if url is not None and (url or None) != config.get("public_url"):
            # the host of the pairing link: a security credential, changed only from the PIN-unlocked admin area
            auth.require_admin_session(request)
        if url is not None:
            config.set("public_url", url) if url else config.delete("public_url")
        if "tx_enabled" in changes:
            # Runtime switch, not persisted (TX is on at every start). On also turns auto send on, so the
            # switch alone drives the board; off leaves auto_send alone, nothing is sent without TX.
            on = changes.pop("tx_enabled")
            if on:
                engine.auto_send = True
            for line in engine.lines.values():
                line.tx_enabled = on
            if on:
                engine.refresh_board()   # the board may have been driven by something else meanwhile
            engine.board.touch()
        warnings: list[str] = []
        if "display_rotation" in changes:
            with rot_lock:      # the save and the apply of two requests never interleave; this runs in the thread pool
                config.set("display_rotation", changes.pop("display_rotation"))
                if not apply_rotation():     # always applied, also when the value is the same (a re-press)
                    warnings.append("display_rotation_not_applied")   # saved; the retry loop applies it later
        for k, v in changes.items():
            config.set(k, v)
        if "idle_clock" in changes:
            engine.idle_clock = changes["idle_clock"]
            engine.board.touch()
        if "postgame_clock_delay_s" in changes:
            engine.postgame_delay_s = float(changes["postgame_clock_delay_s"])
            engine.board.touch()
        if "last_minute_interval_ms" in changes:
            engine.last_minute_interval_s = last_minute_interval_s(changes["last_minute_interval_ms"])
        view = config_view()
        if warnings:
            view["warnings"] = warnings
        return view

    @app.post("/api/display", dependencies=[Depends(auth.require_same_origin)])
    def set_display(body: DisplaySet, request: Request, ident: Identity = Depends(auth.require_operator)):
        """Switch the local panel display. Only from the kiosk itself (a trusted host) or the PIN-unlocked admin area:
        never a paired phone, never an API token. Idempotent; ``supported: false`` on a machine without a display."""
        host = request.client.host if request.client else None
        if host not in auth.trusted_hosts and not (ident.role == "admin" and ident.token_id is None):
            raise HTTPException(403, "only the panel itself or the admin area may switch the display")
        answer = display.set(body.on)
        if body.on and answer["supported"] and answer["ok"] and saved_rotation() != 0:
            apply_rotation()      # the session is there: a rotation that did not take (labwc restarted) is put back
        if answer["supported"] and not answer["ok"]:
            raise HTTPException(502, "display_failed")
        return answer

    @app.post("/api/display/rotation", dependencies=[Depends(auth.require_same_origin)])
    def apply_display_rotation(request: Request, ident: Identity = Depends(auth.require_operator)):
        """Apply the saved rotation now. Called by the kiosk launcher (deploy/kiosk.sh) before Chromium starts, so the
        session applies it itself. Same rule as ``POST /api/display``: the panel itself or the PIN-unlocked admin area."""
        host = request.client.host if request.client else None
        if host not in auth.trusted_hosts and not (ident.role == "admin" and ident.token_id is None):
            raise HTTPException(403, "only the panel itself or the admin area may turn the display")
        return {"display_rotation": saved_rotation(), "applied": apply_rotation()}

    def custom_dict(p: Preset) -> dict:
        return {**p.to_dict(), "custom": True}

    def new_custom_key(label: str) -> str:
        slug = re.sub(r"[^A-Z0-9]+", "_", label.upper()).strip("_")[:24] or "MODE"
        key, n = f"CUSTOM_{slug}", 2
        taken = {p.key for p in config.custom_presets()}
        while key in taken:
            key, n = f"CUSTOM_{slug}_{n}", n + 1
        return key

    @app.get("/api/presets/custom", dependencies=[Depends(auth.require_operator)])
    def custom_list():
        return [custom_dict(p) for p in config.custom_presets()]

    @app.get("/api/presets/custom/{key}", dependencies=[Depends(auth.require_operator)])
    def custom_get(key: str):
        p = config.get_custom_preset(key)
        if p is None:
            raise HTTPException(404, f"unknown custom preset {key}")
        return custom_dict(p)

    @app.post("/api/presets/custom", dependencies=[Depends(auth.require_operator)])
    def custom_save(body: CustomPreset):
        """Create a custom preset, or replace one when ``key`` names an existing custom preset."""
        fields = body.model_dump(exclude={"key"})        # horns: a plain dict (or None)
        if body.key is None:
            key = new_custom_key(body.label)
        elif config.get_custom_preset(body.key) is None:
            raise HTTPException(404, f"unknown custom preset {body.key}")
        else:
            key = body.key
        p = Preset(key=key, **fields)
        config.save_custom_preset(p)
        return custom_dict(p)

    @app.delete("/api/presets/custom/{key}", dependencies=[Depends(auth.require_operator)])
    def custom_delete(key: str):
        if not config.delete_custom_preset(key):
            raise HTTPException(404, f"unknown custom preset {key}")
        if config.get("default_preset") == key:
            config.delete("default_preset")
        return {"deleted": key}

    def saved_team_names() -> dict:
        """The team names go into the autosave (extra keys), so the bar shows the saved game's teams."""
        out = {}
        for side in ("home", "guest"):
            c = team_cfg(side)
            out[f"{side}_name"] = c.get("name") or None
            out[f"{side}_short"] = c.get("short") or None
        return out

    def autosave_extra() -> dict:
        """The teams (gameteams.py), and whether it is a HockeyOnline test game: that one is never kept as a replaced game (#442)."""
        test = journal.test == LINK_TEST and journal.game == journal.epoch       # else a real game on a test's stuck journal
        return {**saved_team_names(), "teams": game_teams.of_board(), **({"test": LINK_TEST} if test else {})}

    engine.practice_on_board = lambda: journal.practice_on_board      # a practice never overwrites the stored game (#229)

    @app.get("/api/game/saved", dependencies=[Depends(auth.require_operator)])
    def game_saved():
        expired, s = saved_game_offer()     # more than 4 h without activity, clock synchronised (engine.py)
        recheck_anchor_hold()           # nothing to resume any more: normal anchoring (AnchorHold)
        if expired:
            raise HTTPException(404, "saved game expired")
        if s is not None:
            for k, v in saved_team_names().items():     # an older save has no names: the current ones (config.json)
                s.setdefault(k, v)
        return s

    def discard_check(body: DiscardBody | None) -> Callable[[], Offer | None]:
        """The check of "Verwerfen" (#233), run under the board lock in the same hold as the change: the board and the
        stored game must still be what the question showed. Returns a function that raises 409 ``changed`` (or 404 when
        nothing is stored and the request named no game) and otherwise returns the offered game (Engine.Offer), or None for the
        one that is live on the board."""
        want_live = bool(body and body.live)
        want_id = body.id if body else None

        def check() -> Offer | None:
            live = engine.game_kept()
            o = None if live else engine.offered()
            s = engine.saved_summary() if live else o and {"id": o.id}
            if live and not want_live:
                raise discard_changed("live")
            if want_live and not live:
                raise discard_changed("gone")
            if s is None and want_id is None and not want_live:
                raise HTTPException(404, "no saved game")
            if s is None or ((want_id is not None or want_live) and s["id"] != want_id):
                raise discard_changed("saved")
            if live and not engine.saved_is_on_board():
                raise discard_changed("unsaved")   # an old id must never remove a newer or unsaved game on the board
            return o
        return check

    def discard_to_idle(check: Callable[[], Offer | None]) -> bool:
        """"Verwerfen" while no game is live (#233, owner: only the time of day remains): the stored game is discarded
        and the board gets its idle telegrams again, so nothing of the discarded game stays on it (after a restart the
        board may still show it). Never a board reset (no new journal epoch, a test game and its link stay as they are):
        a fresh game that was begun but not started goes back into the pregame as "Zurück ins Pregame" does
        (/api/pregame/back); the pregame itself (its mode, a prepared warm-up countdown, hockey-online offers) is not
        touched. A begun game that cannot go back is refused (409, nothing changed). Check and discard are one hold of the save
        lock, so no game that begins meanwhile is in that file. Returns whether the file was discarded."""
        with engine.saving():
            with board.lock:
                o = check()
                if o is None:               # went live since: the next look at it says so
                    raise discard_changed("live")
                anchor_hold.revoke()        # nothing of the discarded game goes during the hold (#526)
                if not board.pregame_active:
                    try:
                        board.back_to_pregame()
                    except ValueError as e:     # not untouched any more: the check above rules this out
                        raise discard_changed("live") from e
                engine.refresh_board()
            discarded = engine.discard_offered_locked(o)
            with board.lock:
                hold_again()                # the game the discarded one had replaced is offered now
        recheck_anchor_hold()               # nothing to resume any more, normal anchoring (AnchorHold)
        return discarded

    @app.delete("/api/game/saved", dependencies=[Depends(auth.require_operator), Depends(auth.require_same_origin)])
    def game_saved_discard(body: DiscardBody | None = None):
        """"Verwerfen" of the stored game (#233). The request states what the question showed (DiscardBody); the board
        and the stored game are checked against it under the board lock, in the same hold as the change, and "Spiel
        abbrechen", "Verwerfen" and "Spiel fortsetzen" run one at a time (removal_lock): a game that went live since
        (another device resumed or started one), a stored game that changed, a game on the board that is not the stored
        one, or a game another removal already took is answered with 409 ``changed`` and a ``reason`` and nothing
        changes. ``live: true`` and the stored game itself is on the board (Engine.saved_is_on_board): it is removed like
        "Spiel abbrechen" (remove_game: a running game is aborted first, then the clear of "Neues Spiel"). ``live:
        false`` and no game on the board: the file is discarded and the board shows only the time of day
        (discard_to_idle). ``cleared``: a game on the board was
        removed; ``discarded``: the file was moved; ``warnings`` as for the abort."""
        check = discard_check(body)
        with removal_lock:
            try:
                with board.lock:
                    live = check() is None      # refused here: nothing changed, not even a running line test
                if live:
                    engine.line_test.end_for_game()    # the board changes: a running line test ends first (#185)
                    warnings, discarded = remove_game(abort_required=False, check=check)
                    out = {"discarded": discarded, "cleared": True}
                    if warnings:
                        out["warnings"] = warnings
                    return out
                return {"discarded": discard_to_idle(check), "cleared": False}
            except HTTPException as e:
                if e.status_code == 404:
                    recheck_anchor_hold()
                raise

    @app.post("/api/game/restore", dependencies=[Depends(auth.require_operator)])
    def game_restore(body: RestoreBody | None = None):
        """"Spiel fortsetzen": the game GET /api/game/saved offers, ``id`` names it (409 ``changed`` when it is another one now).
        The game another one replaced last (#442) comes back the same way, under its own number. Never over a game that has
        begun on the board (409 ``game_begun`` without ``confirm``): a tap on a panel that still shows the card."""
        engine.line_test.end_for_game()
        confirm = body.confirm if body else None

        def never_over_a_game() -> None:
            if not journal.practice_on_board and engine.game_kept():
                guard.refuse_begun(confirm)
        with removal_lock:          # never between the check of "Verwerfen" and its discard (#233)
            engine.discard_saved_if_stale()
            test_sides, practice_ended, lit = ho_service.test_sides(), False, False
            with engine.saving():           # one hold: no save of a game begun meanwhile comes between the look and the files
                with board.lock:
                    never_over_a_game()         # another device may have begun one
                    o = engine.offered()
                    if o is not None and body and body.id not in (None, o.id):
                        raise discard_changed("saved")
                    resumed = o is not None and engine.load_offered(o)
                    if resumed:
                        journal.practice_on_board = False       # the stored game is a real one, whatever the journal says (#229)
                        if journal.test == "practice":
                            number, begun = journal.game, journal.begun
                            own = journal.own_mute      # the operator's own mute stays, the practice's ends (#541)
                            with journal.keeping_mute(own):
                                practice_ended = end_test_journal()
                            if practice_ended:
                                journal.resume(number, begun)       # the new journal is the resumed game's, not a new game's
                            if not practice_ended:  # the card takes no pointer: the game goes on and is saved (journal_error)
                                logging.getLogger(__name__).warning("resume: the practice's journal could not end")
                        lit = end_practice_mute()       # also a practice's journal that could not end (D21)
                        ho_fields.resumed(o.game.get("game_no"))     # its entries go only to a sheet of its own (#442)
                if resumed:
                    engine.take_place_locked(o)
            if not resumed:
                recheck_anchor_hold()           # expired or gone: nothing to resume any more (AnchorHold)
                raise HTTPException(404, "no saved game")
            anchor_hold.release()       # after the import: the first anchor is the resumed game's
            engine.disco, engine.disco_kind = False, "disco"
            engine.god_stop()
            if practice_ended:
                # the practice's mute ended with its journal, in the hold above (or stays the operator's own, #541): no unmute
                # here, it would end a mute another device set since (#569)
                end_test_files(test_sides, careful=True)
            if practice_ended or lit:
                engine.refresh_board()
        return state()

    # ---- club logo for the screensaver ----------------------------------
    LOGO_TYPES = {"image/png": "png", "image/svg+xml": "svg"}
    LOGO_MAX = 2 * 1024 * 1024
    # SVG can carry scripts: never let the logo run as a document
    LOGO_HEADERS = {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff",
                    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:"}
    memory_logo: dict = {}

    def logo_path() -> Path | None:
        if data_dir is None:
            return None
        for ext in LOGO_TYPES.values():
            p = Path(data_dir) / f"logo.{ext}"
            if p.exists():
                return p
        return None

    @app.get("/api/logo", include_in_schema=False)
    def get_logo():
        p = logo_path()
        if p is not None:
            return FileResponse(p, headers=LOGO_HEADERS,
                                media_type="image/svg+xml" if p.suffix == ".svg" else "image/png")
        if memory_logo:
            return Response(memory_logo["data"], media_type=memory_logo["type"], headers=LOGO_HEADERS)
        default = WEB / "panel" / "default-logo.png"   # neutral default logo shipped with the app; the club logo is uploaded in Admin
        if default.exists():
            return FileResponse(default, media_type="image/png", headers={**LOGO_HEADERS, "X-Logo-Default": "1"})
        raise HTTPException(404, "no logo")

    def sniff_logo(data: bytes, declared: str | None) -> str:
        """Content type by content, not by the claim: PNG signature or an SVG root element."""
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        head = data[:2048].lstrip().lower()
        if b"<svg" in head and (head.startswith(b"<svg") or head.startswith(b"<?xml") or head.startswith(b"<!--")
                                or head.startswith(b"<!doctype svg")):
            return "image/svg+xml"
        raise HTTPException(415, "PNG or SVG only")

    def store_logo(data: bytes, ctype: str) -> None:
        if len(data) > LOGO_MAX:
            raise HTTPException(413, "max 2 MB")
        ext = LOGO_TYPES[ctype]
        if data_dir is None:
            memory_logo.update(data=data, type=ctype)
        else:
            old = logo_path()
            if old is not None:
                old.unlink()
            Path(data_dir).mkdir(parents=True, exist_ok=True)
            (Path(data_dir) / f"logo.{ext}").write_bytes(data)

    @lab.post("/api/logo")
    async def put_logo(file: UploadFile = File(...)):
        data = await file.read(LOGO_MAX + 1)
        store_logo(data, sniff_logo(data, file.content_type))
        return {"logo": True}

    @lab.post("/api/logo/url")
    def logo_from_url(body: LogoUrl):
        """Download the logo once (the Pi needs internet for this), then it is stored locally."""
        import urllib.request
        url = body.url.strip()
        if not url.startswith(("http://", "https://")):
            raise HTTPException(400, "URL must start with http:// or https://")
        req = urllib.request.Request(url, headers={"User-Agent": "StadionUhr"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:   # noqa: S310 - admin-only, scheme checked
                data = r.read(LOGO_MAX + 1)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, f"download failed: {e}") from e
        store_logo(data, sniff_logo(data, None))
        return {"logo": True}

    @lab.delete("/api/logo")
    def delete_logo():
        p = logo_path()
        if p is not None:
            p.unlink()
        memory_logo.clear()
        return {"logo": False}

    # ---- team names and crests (local until a hockey-online connection fills them) -----------------
    TEAM_LOGO_MAX = 1024 * 1024
    team_memory: dict = {}

    def team_side(side: str) -> str:
        if side not in ("home", "guest"):
            raise HTTPException(404, "unknown team")
        return side

    def team_cfg(side: str) -> dict:
        return config.get("teams", {}).get(side, {})

    def team_logo_path(side: str) -> Path | None:
        if data_dir is None:
            return None
        for ext in LOGO_TYPES.values():
            p = Path(data_dir) / f"team-{side}.{ext}"
            if p.exists():
                return p
        return None

    def team_update(side: str, **kw) -> None:
        config.update("teams", lambda d: {**d, side: {**d.get(side, {}), **kw}}, {})

    # ---- team library: every team used in a game is kept on the clock (stadionuhr/teams.py) ----------
    def team_key_of(side: str) -> str | None:
        c = team_cfg(side)
        return library.key_for(c["name"]) if c.get("name") else None

    # Lock order: the team library, then the board. With the board locked nothing may take the library lock unless it is held
    # already: a team save that waits for the board would hang both (#416). ``state()`` (add_team_info, is_home_side) reads the
    # library's saved entries (TeamLibrary.view) without that lock, so it never waits for a save that writes the card (#428).
    library = teams.TeamLibrary(None if data_dir is None else Path(data_dir) / "teams.json",
                                in_use=lambda: {k for k in map(team_key_of, ("home", "guest")) if k})
    guard.library_lock = library.lock

    def jersey_of(side: str, e: dict | None) -> str | None:
        """The jersey of ``side`` now: what the team config says, else (an older game) the library colour the board shows."""
        j = team_cfg(side).get("jersey")
        if j in ("home", "away", "custom"):
            return j
        col = board.team(side).color.lower()
        if e and col == e["color"].lower():
            return "home"
        if e and e["color_away"] and col == e["color_away"].lower():
            return "away"
        return None

    def team_problem(status: int, code: str, message: str) -> HTTPException:
        """A refused team change: {"code", "message"}, the panel shows its own text for the code (tedit.err.*)."""
        return HTTPException(status, {"code": code, "message": message})

    # ---- ESV Türkheim: blue at home, yellow away, in every game (#462, the rule of clubcolors.py) ------------------------------
    # A colour the operator picks by hand (a colour or a jersey of the board edit) wins over the rule for that game only: side ->
    # (colour, team name, journal epoch). In memory: after a restart the rule holds again at the next load of a team.
    hand_marks: dict[str, tuple[str, str, int]] = {}

    home_memo: dict = {}                 # (name, library revision) -> bool: the state asks on every publish

    def is_home_side(side: str, lib: teams.TeamView | None = None) -> bool:
        """ESV Türkheim, any of its teams, is on ``side`` (clubcolors.is_home_team with the team library's club of the name).
        Reads the library's saved entries (``lib``, else its view now) without its lock (#428)."""
        name = team_cfg(side).get("name") or ""
        if not name:
            return False
        lib = lib or library.view()
        key = (name, lib.revision)
        home = home_memo.get(key)
        if home is None:
            if len(home_memo) > 16:
                home_memo.clear()
            home = home_memo[key] = is_home_team(name, eisplan_service.aliases, lib.get(lib.key_for(name)))
        return home

    def hand_color(side: str) -> str | None:
        m = hand_marks.get(side)
        return m[0] if m and m[1] == (team_cfg(side).get("name") or "") and m[2] == journal.epoch else None

    def mark_hand(side: str) -> None:
        hand_marks[side] = (board.team(side).color, team_cfg(side).get("name") or "", journal.epoch)

    def jersey_color(side: str, e: dict, jersey: str) -> str | None:
        """The colour of the club's ``jersey`` on ``side``: ESV Türkheim's home jersey is blue, its away jersey yellow, whatever
        its library entry says (#462 AC5); the library is not written."""
        if is_home_side(side):
            return HOME_CLUB_COLORS["home" if jersey == "home" else "guest"]
        return e["color"] if jersey == "home" else e["color_away"]

    def club_color_of(side: str, name: str) -> str | None:
        """The clock's own colour of the club ``name`` on ``side``: its library jersey by side (the away jersey on the guest side when
        it has one), None when the library does not know it. Under the library lock."""
        e = library.get(library.key_for(name) or "") if name else None
        if e is None:
            return None
        return e["color_away"] if side == "guest" and e["color_away"] else e["color"]

    # side -> (colour, team name) the rule last gave the other club: once ESV Türkheim leaves the scoresheet, the relay gives that
    # club its own colour again while it still wears this one (#504)
    rule_marks: dict[str, tuple[str, str]] = {}

    def ruled_color(side: str) -> bool:
        """``side`` wears the colour the rule gave it as the other club, and still has that team."""
        m = rule_marks.get(side)
        return bool(m) and m == (board.team(side).color.lower(), team_cfg(side).get("name") or "")

    def home_club_rule(loaded: tuple[str, ...] = (), wanted: dict | None = None) -> bool:
        """After a team came to a side: ESV Türkheim blue as the home team, yellow as the away team, and the other side white when
        its colour looks too similar (#462 AC1 to AC3); a game without it changes nothing. ``loaded``: the sides the operator gave a
        team, their hand colour ends. ``wanted``: the colour a side would wear by itself where the load gives one (the scoresheet's,
        else hockeydata's, AC-opp), else the board's. A side with a hand colour keeps it (AC4). True when ESV Türkheim is on a side."""
        for side in loaded:
            hand_marks.pop(side, None)
        sides = ("home", "guest")
        with library.lock:
            own = [s for s in sides if is_home_side(s)]
            if not own:
                return False
            keep = {s for s in sides if hand_color(s)}
            cur = {s: hand_color(s) or (wanted or {}).get(s) or board.team(s).color for s in sides}
            if len(own) == 2:                         # two of its teams: each wears its own jersey
                cur = {s: cur[s] if s in keep else HOME_CLUB_COLORS[s] for s in sides}
            colors = home_club_colors(own[0], cur, keep)
            for s, color in colors.items():
                if s in own and s not in keep:
                    board.set_team_color(s, color)
                    team_update(s, jersey="home" if s == "home" else "away", color_custom=True, color_auto=False)
                else:
                    if color.lower() != cur[s].lower():     # not the colour it would wear by itself (a hand colour always is)
                        rule_marks[s] = (color.lower(), team_cfg(s).get("name") or "")
                    if color.lower() != board.team(s).color.lower():
                        other_club_color(s, color)   # the other club: its colour of this game
            return True

    def other_club_color(side: str, color: str) -> None:
        """A one-game colour on the club of ``side`` (jersey "custom" on a library club). Under the library lock."""
        board.set_team_color(side, color)
        team_update(side, jersey="custom" if library.key_for(team_cfg(side).get("name") or "") else None,
                    color_custom=True, color_auto=False)

    def apply_jersey(side: str, jersey: str) -> None:
        """Puts the club's home or away colour on ``side`` (409 when the team has no library entry or no such colour)."""
        e = library.get(team_key_of(side)) if team_cfg(side).get("name") else None
        if e is None:
            raise team_problem(409, "team_no_name", "This team is not in the team library: give it a name first.")
        color = jersey_color(side, e, jersey)
        if not color:
            raise team_problem(409, "no_away_color", "This club has no away jersey colour.")
        board.set_team_color(side, color)
        own = jersey == "home" and not is_home_side(side)
        team_update(side, jersey=jersey, color_custom=e["color_custom"] if own else True,
                    color_auto=e["color_auto"] if own else False)

    def one_game_colours_end() -> None:
        """A new game: a colour "only for this game" (jersey custom) goes back to the club's home jersey. Club jerseys
        (home, away) stay; an unnamed team keeps its colour, it only loses the one-game mark."""
        for side in ("home", "guest"):
            if team_cfg(side).get("jersey") != "custom":
                continue
            if library.get(team_key_of(side)) if team_cfg(side).get("name") else None:
                apply_jersey(side, "home")
            else:
                team_update(side, jersey=None)
        hand_marks.clear()                           # a hand colour was for that game only (#462 AC4)
        home_club_rule()

    def add_team_info(s: dict) -> dict:
        # the library as last saved, without its lock: the engine loop publishes this state on the event loop and never
        # waits for a team save that writes the card (#428)
        lib = library.view()
        for side in ("home", "guest"):
            c = team_cfg(side)
            if isinstance(s.get(side), dict):
                s[side]["name"] = c.get("name") or None
                s[side]["short"] = c.get("short") or None
                s[side]["logo_url"] = f"/api/team/{side}/logo?v={c['logo_v']}" if c.get("logo_v") else None
                s[side]["color_auto"] = bool(c.get("color_auto")) and not c.get("color_custom")   # colour taken from the crest
                e = lib.get(lib.key_for(c["name"])) if c.get("name") else None
                s[side]["jersey"] = jersey_of(side, e)
                s[side]["jerseys"] = ({"home": HOME_CLUB_COLORS["home"], "away": HOME_CLUB_COLORS["guest"]} if is_home_side(side, lib)
                                      else {"home": e["color"], "away": e["color_away"]}) if e else None    # #462 AC5
                s[side]["club_id"] = e["id"] if e else None
                s[side]["abbr"] = e["abbr"] if e else ""
                s[side]["aliases"] = e["aliases"] if e else []
                s[side]["manual"] = e["manual"] if e else []        # club fields changed by hand (teams.py)
                s[side]["from_ho"] = e["ho"] if e else []           # club fields whose value came from hockey-online
        if isinstance(s.get("home"), dict) and isinstance(s.get("guest"), dict):
            s["color_clash"] = teams.colors_clash(s["home"]["color"], s["guest"]["color"])
        return s

    orig_state = engine.state
    engine.state = lambda: add_team_info(orig_state())

    def club_crest_sync(side: str, *, crest_removed: bool = False) -> None:
        """The crest on the side goes to its club's entry (the crest is not one of the club fields a board edit leaves
        alone): a crest set on the board, or none when the user removed it in this action (``crest_removed``). Nothing
        else of the entry changes and no entry is created; a side without a club in the library is left out."""
        logo = current_logo(side)
        cid = crest_keep(*logo) if logo else None      # outside the library lock: crest_keep reads the library
        with library.lock:
            e = library.get(team_key_of(side)) if team_cfg(side).get("name") else None
            if e is None:
                return
            if cid:                                   # the user's crest: "manuell geaendert" (hockey-online keeps off)
                library.update(e["id"], crest=cid, manual_add=("crest",))
            elif crest_removed:
                library.update(e["id"], crest=None, manual_add=("crest",))

    def crest_sync_best_effort(side: str, *, crest_removed: bool = False) -> bool:
        """``club_crest_sync`` for the crest routes: the side's crest change is the user's action and stands when the
        library cannot be written (answer 200 with ``library_synced: false``, logged once). True when it synced."""
        try:
            club_crest_sync(side, crest_removed=crest_removed)
            return True
        except OSError as err:
            if not fill_warned:
                fill_warned.append(True)
                logging.getLogger(__name__).warning("team library crest sync skipped, the library is not writable (%s)", err)
            return False

    def load_club_crest(side: str, e: dict) -> None:
        """The club's crest on the side (none when the club has none or it was pruned)."""
        crest = None
        if e["crest"]:
            try:
                crest = crest_read(e["crest"])
            except HTTPException:        # pruned meanwhile: the club still applies, without its crest
                crest = None
        if crest:
            write_team_logo(side, *crest)
        else:
            clear_team_logo(side)

    def team_set_checks(body: TeamBody, name: str, club: dict | None, new_club: bool) -> None:
        """Every refusal of ``team_set`` before anything changes."""
        if body.jersey in ("home", "away") and body.color is not None:
            raise team_problem(422, "jersey_color_conflict", "A colour cannot be sent with the home or away jersey: the "
                               "club's colour is used. Edit the colour without a jersey, or use the jersey \"custom\".")
        if body.jersey in ("home", "away") and not name:
            raise team_problem(409, "team_no_name", "This team is not in the team library: give it a name first.")
        if body.jersey in ("home", "away") and club is None and not new_club and journal.test:
            raise team_problem(409, "board_only", "Team nur für dieses Spiel gesetzt: ein Testspiel schreibt nicht in die "
                               "Teamliste.")
        if body.jersey in ("home", "away") and club is None and not new_club:
            raise team_problem(409, "not_in_library", "This team is not in the team library (deleted meanwhile): pick it "
                               "from the list first.")
        if body.jersey == "away" and (new_club or not club["color_away"]) and not is_home_team(name, eisplan_service.aliases, club):
            raise team_problem(409, "no_away_color", "This club has no away jersey colour.")

    def alias_taken(err: teams.AliasTaken) -> HTTPException:
        return team_problem(409, "alias_taken", str(err))

    recency_warned: list[bool] = []

    def touch_recency(key: str) -> dict | None:
        """Best-effort recency (``used_at``) of a known club that is only loaded, not edited: when the library cannot be
        written the club still loads, the recency update is skipped and logged once. None when the club is gone."""
        try:
            return library.touch(key)
        except OSError as err:
            if not recency_warned:
                recency_warned.append(True)
                logging.getLogger(__name__).warning("team library recency skipped, the library is not writable (%s)", err)
            return library.get(key)

    fill_warned: list = []                   # the hockeydata id/crest fill of a known club is logged once when unwritable

    def club_exists(err: teams.ClubExists) -> HTTPException:
        return HTTPException(409, {"code": "exists", "id": err.id, "message": str(err)})

    @op.post("/api/team/{side}")
    def team_set(side: str, body: TeamBody):
        """A board edit of one side: name, short name, colour, jersey. It never writes a club field of the team library
        (club data: PATCH /api/teams/{club_id}); the only library writes are a new club for a name that is no club yet,
        the recency of a club loaded by its name, and the hockeydata link:
        - a new name of a known club (full name, abbreviation or alias, folded: teams.py ``_find``) loads that club onto
          the side: its short name, crest and hockeydata id, and its colour of the jersey worn (home when the jersey is
          unknown or a one-game colour, or when the club has no away colour);
        - a new name of no known club creates a new entry: name, short name (typed with it, else none), home colour = the
          colour sent with the name, else the side's colour when it wears its home jersey without a one-game colour, else
          the side default; no away colour. No other entry changes;
        - a short name, a colour (on a club: the one-game colour) and a jersey change the side only.
        The answer is the state; ``<side>.club_id`` names the club on the side (the id a library edit names). Check and
        writes hold the library lock, so no other library write lands between the match and the write."""
        side = team_side(side)
        with library.lock:
            return team_set_locked(side, body)

    def team_set_locked(side: str, body: TeamBody) -> dict:
        fields = body.model_fields_set
        c0 = team_cfg(side)
        old_name, old_short = c0.get("name") or "", c0.get("short") or ""
        name = " ".join((body.name or "").split())[:teams.NAME_MAX] if "name" in fields else old_name
        typed_short = " ".join((body.short or "").split())[:teams.SHORT_MAX] if "short" in fields else old_short
        short_changed = "short" in fields and typed_short != old_short
        old_e = library.get(team_key_of(side)) if old_name else None
        worn_before = jersey_of(side, old_e)
        renamed = "name" in fields and name != old_name
        club = library.get(library.key_for(name)) if name else None
        other_club = renamed and club is not None and (old_e is None or club["id"] != old_e["id"])
        new_club = renamed and bool(name) and club is None
        team_set_checks(body, name, club, new_club)

        # the library writes come first: when one fails (503 library_unavailable, 422) the side has not changed
        kw: dict = {}
        load_jersey = None
        if new_club:
            if body.color is not None and body.jersey != "custom":
                home, custom, auto = body.color, True, False
            elif worn_before in ("home", None) and not is_home_side(side):
                home, custom, auto = board.team(side).color, bool(c0.get("color_custom")), bool(c0.get("color_auto"))
            else:                                    # an away or one-game colour, or ESV Türkheim's, is never the new club's home colour
                home, custom, auto = DEFAULT_TEAM_COLORS[side], False, False
            new_short = typed_short if short_changed or not old_name else ""     # the old club's short name stays behind
            try:
                club = library.create(name, short=new_short, color=home, color_away=None, color_custom=custom,
                                      color_auto=auto, ho_team_id=body.ho_team_id or None,
                                      manual=["short"] if new_short else [])
            except teams.ClubExists as err:          # cannot happen under the lock (key_for found none); never a merge
                raise club_exists(err) from err
            except ValueError as err:
                raise HTTPException(422, str(err)) from err
            kw.update(name=name, short=new_short, jersey="home", color_custom=custom, color_auto=auto, ho_team_id=None)
        elif other_club:
            touch_recency(club["id"])                # recency only, no field of the entry changes
            load_jersey = body.jersey if body.jersey in ("home", "away") else (
                "away" if worn_before == "away" and club["color_away"] else "home")
            kw.update(name=name if teams.fold(name) == teams.fold(club["name"]) else club["name"],
                      short=typed_short if short_changed else club["short"], ho_team_id=club["ho_team_id"])
        elif renamed and club is not None:           # the same club: another spelling, its abbreviation or an alias
            kw["name"] = name if teams.fold(name) == teams.fold(club["name"]) else club["name"]
            if short_changed:
                kw["short"] = typed_short
        elif renamed:                                # name cleared: the jersey mark stays (a later name reads it)
            kw.update(name="", short=typed_short if short_changed else "", ho_team_id=None)
        elif short_changed:
            kw["short"] = typed_short
        if body.ho_team_id and not new_club and club is not None and club["ho_team_id"] != body.ho_team_id:
            try:                                     # the hockeydata link is no club field of the rule; best-effort
                library.update(club["id"], ho_team_id=body.ho_team_id)
            except OSError as err:
                if not fill_warned:
                    fill_warned.append(True)
                    logging.getLogger(__name__).warning(
                        "team library fill skipped, the library is not writable (%s)", err)
        if "ho_team_id" in fields:
            kw["ho_team_id"] = body.ho_team_id or None
        if new_club:
            board.set_team_color(side, home)
        if kw:
            team_update(side, **kw)
        if other_club:
            load_club_crest(side, club)
            apply_jersey(side, load_jersey)
        elif body.jersey in ("home", "away"):
            apply_jersey(side, body.jersey)
        if body.color is not None:
            board.set_team_color(side, body.color)
            on_club = club is not None and not (new_club and body.jersey != "custom")
            team_update(side, color_custom=True, color_auto=False,      # the user chose it: no crest overwrites it
                        jersey="custom" if on_club or body.jersey == "custom" else ("home" if new_club else None))
        elif body.jersey == "custom":
            team_update(side, jersey="custom")
        if body.color is not None or body.jersey in ("home", "away", "custom"):
            mark_hand(side)                          # the operator's colour for this game (#462 AC4)
        if renamed or body.color is not None or body.jersey is not None:
            home_club_rule(() if body.color is not None or body.jersey is not None else (side,))
        board.touch()
        return state()

    @op.post("/api/eisplan/adopt")
    def eisplan_adopt(body: EisplanAdopt):
        """The mode's remembered volume is restored after the library and board locks are released (the sound process may
        take up to 2 s); the rest is ``eisplan_apply``."""
        started: list[bool] = []
        answer = eisplan_apply(body, started)
        if started:
            memory.restore()
            answer = state()
        return answer

    def eisplan_apply(body: EisplanAdopt, started: list[bool]) -> dict:
        """"Übernehmen" of an Eisplan entry (issue #19): the suggested mode (the rules of a game mode kept, or Freier Lauf /
        Eisdisco) and both teams in ONE step. Only in the pregame of an untouched game. Check and apply hold the library
        and the board lock; all or nothing: when a step fails the board, the team settings, the crests and the clubs
        created by this call are put back (409 ``apply_failed``) and no journal entry of it is written. Refusals are 409/404 with a code: ``disco_on``,
        ``not_pregame``, ``touched``, ``entry_gone``, ``nothing``, ``same``, ``unknown_preset``, ``test_running`` (a test or
        practice game runs, every kind: the panel ends it with "Testspiel beenden" first). The answer is the state."""
        try:
            day = dt.date.fromisoformat(body.date)
        except ValueError:
            raise team_problem(422, "bad_date", "Datum im Format JJJJ-MM-TT angeben") from None
        entry = next((e for e in eisplan_service.day(day)["entries"]
                      if e["start"] == body.start and e["title"] == body.title), None)
        if entry is None:
            raise team_problem(404, "entry_gone", "Der Termin ist nicht mehr im Eisplan.")
        kind, key = entry["mode_kind"], entry["mode"] if entry["mode_kind"] == "game" else None
        wanted = ({"home": entry["home"], "guest": entry["away"]} if entry["home"] and entry["away"] else {})
        if not (key or kind in modememory.KINDS or wanted):
            raise team_problem(409, "nothing", "Dieser Termin schlägt nichts vor.")
        # a game on the board is refused below; the stored game stays, unless the panel asked and the request names it (#442)
        with guard.replaces(body.confirm, begun=False):
            if journal.test:                     # every kind, also Freier Lauf / Eisdisco: the panel ends the test first
                raise team_problem(409, "test_running", "Ein Testspiel oder eine Übung läuft: erst beenden.")
            if engine.disco:
                if kind in modememory.KINDS:
                    disco_apply(DiscoSet(active=True, kind=kind))       # no test runs (above); switches the kind or changes nothing
                    started.append(True)
                    return state()
                raise team_problem(409, "disco_on", "Eisdisco, Freier Lauf, Eiskunstlauf oder Training läuft: erst beenden.")
            if not board.pregame_active:
                raise team_problem(409, "not_pregame", "Nur vor dem Spiel möglich.")
            if (not board.is_pristine() or board.pregame_cd.state() != "ready"
                    or (kind in modememory.KINDS and board.pregame_touched())):      # the automatic warm-up runs: only a game may follow it
                raise team_problem(409, "touched", "Das Spiel ist schon angefasst (Aufwärmzeit gestartet oder Spielstand). "
                                   "Vor dem Spiel erst „Zurücksetzen“.")
            if key and board.find_preset(key) is None:
                raise team_problem(409, "unknown_preset", f"Der Spielmodus {key} ist auf dieser Uhr nicht vorhanden.")
            changes = {side: n for side, n in wanted.items() if (team_cfg(side).get("name") or "") != n}
            if key and board.preset.key == key:
                key = None
            # the planned start of this game: the time before it then runs by itself (#420). Taking an entry again takes over a
            # changed start, also while the warm-up runs, and switches a stopped sequence on again
            fo = dt.datetime.fromisoformat(entry["faceoff"]).timestamp() if entry.get("faceoff") else None
            planned = kind == "game" or bool(wanted)
            replan = planned and (fo != board.faceoff_at or (board.sequence_possible(fo) and not board.sequence_on))
            if not (key or changes or replan or kind in modememory.KINDS):
                raise team_problem(409, "same", "Modus und Teams stehen schon so.")
            fresh = {teams.fold(n) for n in changes.values() if library.key_for(n) is None}
            # library.all() is a small in-memory list (at most library.max clubs), not a database query
            if len(library.all()) + len(fresh) > library.max:  # nosemgrep  (a new club would prune another one)
                raise team_problem(409, "library_full", "Die Teambibliothek ist voll: erst einen Verein löschen.")
            snap = {"board": board.export_state(), "teams": copy.deepcopy(config.get("teams", {})),
                    "logos": {side: current_logo(side) for side in ("home", "guest")},
                    "clubs": {c["id"] for c in library.all()},
                    "recency": {c["id"]: c["used_at"] for c in library.all()}}
            try:
                with journal.transaction():      # the journal gets the entries only when every step went through
                    if kind in modememory.KINDS:
                        disco_apply(DiscoSet(active=True, kind=kind))
                        started.append(True)
                        return state()
                    if key:
                        board.change_preset(key)
                    for side, name in changes.items():
                        team_set_locked(side, TeamBody(name=name))
                    if planned:         # also the panel's prestart switch
                        board.set_faceoff(fo)
                engine.refresh_board()
                answer = state()
                if key:
                    started.append(True)         # a game mode was set: it starts like one picked in the setup sheet
            except Exception as err:
                eisplan_rollback(snap)
                if isinstance(err, HTTPException) and not isinstance(err.detail, dict):
                    detail = str(err.detail)
                elif isinstance(err, HTTPException):
                    detail = err.detail.get("message", "")
                else:
                    detail = f"{type(err).__name__}"
                logging.getLogger(__name__).warning("eisplan adopt rolled back: %s", detail)
                raise team_problem(409, "apply_failed", f"Nichts wurde geändert: {detail}") from err
            # committed: the user confirmed the match, the title's spellings become aliases (a failure here is only logged)
            for side, text in (("home", entry.get("home_text")), ("guest", entry.get("away_text"))):
                if side in wanted and text and (cid := team_key_of(side)):
                    teams.confirm_alias(library, cid, text)
            return answer

    def eisplan_rollback(snap: dict) -> None:
        """Put back what ``eisplan_adopt`` may have changed (call with both locks held)."""
        for fn in (
                lambda: board.import_state(snap["board"]),
                lambda: [write_team_logo(side, *logo) if logo else clear_team_logo(side)
                         for side, logo in snap["logos"].items()],
                lambda: config.update("teams", lambda _d: snap["teams"], {}),
                lambda: [library.delete(c["id"]) for c in library.all() if c["id"] not in snap["clubs"]],
                lambda: library.restore_recency(snap["recency"]),
                engine.refresh_board):
            try:
                fn()
            except Exception:       # keep putting back what can be put back
                logging.getLogger(__name__).exception("eisplan adopt rollback step failed")

    def team_view(e: dict) -> dict:
        return {**e, "crest_url": f"/api/crests/{e['crest']}/image" if e["crest"] and crest_exists(e["crest"]) else None}

    @op.patch("/api/teams/{club_id}")
    def team_library_edit(club_id: str, body: TeamLibEdit):
        """The explicit library edit of exactly the club ``club_id`` ("In der Bibliothek speichern", "Farbe als Heim-/
        Auswärtstrikot speichern"): short name, abbreviation, aliases, home and away colour, only the fields sent. It
        never looks at a side to find the club and never writes another entry. Everything is checked before anything is
        written (404 unknown_club, 409 alias_taken, 422 bad values); check and write hold the library lock. A side that
        has this club refreshes its display from the entry: the short name when it was sent, the colour of the jersey it
        wears when that colour was sent (a one-game colour stays). Answer: {"team": entry, "state": state}."""
        fields = body.model_fields_set
        nulls = sorted(f for f in fields if getattr(body, f) is None)
        if nulls:
            raise HTTPException(422, f"null is not a value here: {', '.join(nulls)} (leave a field out to keep it)")
        upd: dict = {}
        if "short" in fields:
            upd["short"] = " ".join(body.short.split())
        # the fields edited here are "manuell geaendert": hockey-online never overwrites them;
        # a colour saved explicitly always is, a short name only when it changed (the save sends it with the aliases)
        manual_colours = tuple(f for f in ("color_home", "color_away") if f in fields)
        if "abbr" in fields:
            upd["abbr"] = " ".join(body.abbr.split())
        if "aliases" in fields:
            upd["aliases"] = list(body.aliases)
        if "color_home" in fields:
            upd.update(color=body.color_home, color_custom=True, color_auto=False)    # the user chose it
        if "color_away" in fields:
            upd["color_away"] = body.color_away
        with library.lock:
            old = library.get(club_id)
            if old is None:
                raise team_problem(404, "unknown_club", "This club is not in the team library (deleted meanwhile).")
            worn = {side: jersey_of(side, old) for side in ("home", "guest") if team_key_of(side) == club_id}
            e = old
            if set(upd):
                upd["id_guessed"] = False            # the user saved the club: a hockeydata id guessed before is confirmed
            upd["manual_add"] = manual_colours + (("short",) if "short" in upd and upd["short"] != old["short"] else ())
            if set(upd) - {"manual_add"}:
                try:
                    e = library.update(club_id, **upd)
                except teams.AliasTaken as err:
                    raise alias_taken(err) from err
                except ValueError as err:
                    raise HTTPException(422, str(err)) from err
            for side, jersey in worn.items():
                if "short" in fields:
                    team_update(side, short=e["short"])
                if (jersey == "home" and "color_home" in fields) or (jersey == "away" and "color_away" in fields):
                    apply_jersey(side, jersey)
        if worn:
            board.touch()
        return {"team": team_view(e), "state": state()}

    @op.post("/api/teams/clash/switch")
    def team_clash_switch():
        """"Trikot wechseln": when the two jerseys look alike, the guest changes to its other jersey if that helps, else the
        home team. 409 when no change of jersey resolves it (no second jersey on either club). The library stays."""
        if not teams.colors_clash(board.home.color, board.guest.color):
            return state()
        for side, other in (("guest", "home"), ("home", "guest")):
            e = library.get(team_key_of(side)) if team_cfg(side).get("name") else None
            if e is None or is_home_side(side):      # ESV Türkheim keeps blue or yellow: the other club changes (#462 AC3)
                continue
            now = jersey_of(side, e)
            want = "away" if now in (None, "home", "custom") else "home"
            color = jersey_color(side, e, want)
            if color and not teams.colors_clash(color, board.team(other).color):
                apply_jersey(side, want)
                board.touch()
                return state()
        raise HTTPException(409, "No jersey change helps: the clubs have no other jersey that looks different.")

    @op.get("/api/teams")
    def team_list(q: str = ""):
        out = library.search(q[:40])
        for e in out:
            e["crest_url"] = f"/api/crests/{e['crest']}/image" if e["crest"] and crest_exists(e["crest"]) else None
        return out

    @op.post("/api/team/{side}/library")
    def team_from_library(side: str, body: TeamPick):
        side = team_side(side)
        with library.lock:      # exactly the picked entry, by its id: no re-match by name, nothing cleared
            e = touch_recency(body.id) if library.get(body.id) else None      # recency is best-effort
            if e is None:
                raise HTTPException(404, "unknown team")
        crest = None
        if e["crest"]:
            try:
                crest = crest_read(e["crest"])
            except HTTPException:        # pruned meanwhile: the team still applies, without its crest
                crest = None
        board.set_team_color(side, e["color"])
        team_update(side, name=e["name"], short=e["short"], ho_team_id=e["ho_team_id"], jersey="home",
                    color_custom=e["color_custom"], color_auto=e["color_auto"])
        if crest:
            write_team_logo(side, *crest)
        else:
            clear_team_logo(side)
        home_club_rule((side,))
        board.touch()
        return state()

    # ---- team picker: local library and hockeydata teams in one list (stadionuhr/hdindex.py) ----------
    # the key by precedence on every use: Admin (config.json hd_key), else STADIONUHR_HD_KEY, else built in (hdkey.py)
    hd = hdindex.HdIndex(None if data_dir is None else Path(data_dir) / "hd-teams.json",
                         logo_dir=None if data_dir is None else Path(data_dir) / "hd-logos", http=hd_http,
                         key_source=lambda: hdkey.resolve(config, hd_key).key)
    app.state.hd = hd
    from .api_hdkey import install as install_hdkey
    install_hdkey(app, config, auth, hd, override=hd_key)
    from .api_signage import install as install_signage
    install_signage(app, auth, signage_link)

    def hd_call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except hdindex.HdError as e:
            headers = {"Retry-After": str(int(e.retry_after) + 1)} if e.retry_after else None
            raise HTTPException(e.status, e.message, headers=headers) from e

    def hd_logo_url(tid: int) -> str:
        return f"/api/hd/logo/{tid}.png"

    @op.get("/api/teams/search")
    def team_search(q: str = ""):
        """Local library first (most recent first), then cached hockeydata teams that are not in the library yet.
        Every row has ``source`` "local" or "hd"; no request leaves the clock."""
        q = q[:40]
        out = []
        for e in library.search(q):
            out.append({"source": "local", "id": e["id"], "name": e["name"], "short": e["short"], "color": e["color"],
                        "crest_url": f"/api/crests/{e['crest']}/image" if e["crest"] and crest_exists(e["crest"]) else None,
                        "leagues": []})
        have = {e["id"] for e in out}
        for t in hd.search(q):
            held = library.get(library.key_for(t["name"]))
            if held and held["id"] in have:          # the same team (exact names) is listed as local already
                continue
            out.append({"source": "hd", "id": str(t["id"]), "name": t["name"], "short": t["short"], "color": None,
                        "crest_url": hd_logo_url(t["id"]), "leagues": t["leagues"]})
        return out

    @op.post("/api/teams")
    def team_create(body: TeamNew):
        """A club typed in by hand: a NEW entry in the library only; the client then applies it with /library. A name
        that already identifies a club (full name, abbreviation or alias, folded) is 409 ``exists`` with that club's
        ``id``, and nothing changes (club data changes only by PATCH /api/teams/{club_id}). The panel sends ``color`` only
        when the user picked one (custom); without it the club gets the side's default colour."""
        kw: dict = {"color": body.color, "color_custom": True} if body.color else (
            {"color": DEFAULT_TEAM_COLORS[body.side]} if body.side else {})
        if (body.short or "").strip():
            kw["manual"] = ["short"]                 # typed by the user
        try:
            e = library.create(body.name, short=body.short, **kw)
        except teams.ClubExists as err:
            raise club_exists(err) from err
        except ValueError as err:
            raise HTTPException(422, str(err)) from err
        return team_view(e)

    @op.get("/api/hd/leagues")
    def hd_leagues(q: str = ""):
        return hd.search_leagues(q[:40])

    def league_view(r: dict) -> dict:
        for t in r["teams"]:
            held = library.get(library.key_for(t["name"]))
            t["logo_url"] = hd_logo_url(t["id"])
            t["in_library"] = held is not None
        return r

    @op.get("/api/hd/leagues/{did}")
    def hd_league(did: int):
        """Teams of one league: cached when it was opened before, else exactly one fetch."""
        return league_view(hd_call(hd.league, did))

    @op.post("/api/hd/leagues/{did}/refresh")
    def hd_league_refresh(did: int):
        """"Liste aktualisieren": fetches the league again (the only way a cached league is refetched)."""
        return league_view(hd_call(hd.league, did, refresh=True))

    @op.get("/api/hd/logo/{tid}.png")
    def hd_logo(tid: int):
        data = hd_call(hd.logo, tid)
        if data is None:
            raise HTTPException(404, "no logo")
        return Response(data, media_type="image/png", headers={**LOGO_HEADERS, "Cache-Control": "private, max-age=86400"})

    @op.post("/api/team/{side}/hd/{tid}")
    def team_from_hd(side: str, tid: int):
        """Takes a cached hockeydata team:
        - a club of the library that is this team (full name, abbreviation or alias, hockeydata id, or the hockeydata
          short name as its abbreviation or alias: teams.py ``find_hd``) is loaded onto the side as it is; only its empty
          fields are filled: the hockeydata id, and the crest (the logo, downloaded once) when it has none. Short name,
          colours and abbreviation never change; the pick is a confirmed match, so hockeydata's long name (never the short
          name) is appended as an alias of a club found by id, name, abbreviation or alias, not by the short name
          (teams.confirm_alias: never moved from another club). In a test or practice game the pick sets the board only:
          no club is created, nothing is filled, no alias is added;
        - no such club: a new entry from the hockeydata data (long and short name, id, logo as crest, colour from the
          crest, else the side default)."""
        side = team_side(side)
        t = hd.team(tid)
        if t is None:
            raise HTTPException(404, "unknown team")

        def crest_from_logo() -> tuple[str | None, bytes | None]:
            try:
                logo = hd.logo(tid)
            except hdindex.HdError:
                logo = None                              # offline or busy: the team applies without a crest
            return (crest_keep(logo, "image/png") if logo else None), logo

        def has_crest(e: dict) -> bool:
            return bool(e["crest"] and crest_exists(e["crest"]))

        def hd_color(logo: bytes | None) -> str | None:
            """The colour hockeydata gives the team: its logo's (cached after the first fetch). Worn only facing ESV Türkheim
            (home_club_rule, #462 AC-opp); there it comes before the club's colour of the clock."""
            if logo is None:
                try:
                    logo = hd.logo(tid)
                except hdindex.HdError:
                    return None
            return crests.dominant_color(logo) if logo else None

        if journal.test:       # owner rule: a test or practice game never writes the library; the pick sets the board only
            with library.lock:
                held = library.find_hd(t["name"], t["short"], str(tid))
            try:
                logo = hd.logo(tid) if held is None or not has_crest(held) else None
            except hdindex.HdError:
                logo = None
            picked = crests.dominant_color(logo) if logo and held is None else None
            e = held or {"name": t["name"], "short": t["short"], "color": picked or DEFAULT_TEAM_COLORS[side],
                         "color_custom": False, "color_auto": bool(picked), "ho_team_id": str(tid), "crest": None}
            board.set_team_color(side, e["color"])
            team_update(side, name=e["name"], short=e["short"], ho_team_id=e["ho_team_id"] or str(tid), jersey="home",
                        color_custom=e["color_custom"], color_auto=e["color_auto"])
            if logo:
                write_team_logo(side, logo, "image/png")
            else:
                load_club_crest(side, e)
            home_club_rule((side,), {side: hd_color(logo)} if is_home_side("guest" if side == "home" else "home") else None)
            board.touch()
            return state()

        # the logo is fetched and stored as a crest before the library lock is taken (crest_keep reads the library);
        # the match and the write then run in one hold of the lock
        held = library.find_hd(t["name"], t["short"], str(tid))
        cid, logo = crest_from_logo() if held is None or not has_crest(held) else (None, None)
        with library.lock:
            held = library.find_hd(t["name"], t["short"], str(tid))
            # decided before the id is filled below: a club found only by the short name is a guess
            sure = (library.find_hd(t["name"], "", "" if held["id_guessed"] else str(tid))
                    if held is not None else None)         # an id that a guess filled confirms nothing
            if held is not None:
                upd: dict = {}
                if not held["ho_team_id"]:
                    upd["ho_team_id"] = str(tid)
                    upd["id_guessed"] = sure is None
                if cid and not has_crest(held):
                    upd["crest"] = cid
                e = None
                if upd:
                    try:
                        e = library.update(held["id"], **upd)
                    except OSError as err:               # filling the id or crest is best-effort like recency
                        if not fill_warned:
                            fill_warned.append(True)
                            logging.getLogger(__name__).warning(
                                "team library fill skipped, the library is not writable (%s)", err)
                if e is None:
                    e = touch_recency(held["id"]) or held
                # the pick is the confirmation: hockeydata's long name is an alias, but only of a club found by the
                # hockeydata id, name, abbreviation or alias (the short-name fallback of find_hd is a guess) and never its short name
                if sure is not None and sure["id"] == held["id"]:
                    teams.confirm_alias(library, held["id"], t["name"])
                    e = library.get(held["id"]) or e
            else:
                picked = crests.dominant_color(logo) if logo else None
                try:
                    e = library.create(t["name"], short=t["short"], color=picked or DEFAULT_TEAM_COLORS[side],
                                       crest=cid or teams.UNSET, ho_team_id=str(tid), color_custom=False,
                                       color_auto=bool(picked))
                except teams.ClubExists as err:          # cannot happen under the lock (find_hd found none)
                    raise club_exists(err) from err
        board.set_team_color(side, e["color"])
        team_update(side, name=e["name"], short=e["short"], ho_team_id=e["ho_team_id"], jersey="home",
                    color_custom=e["color_custom"], color_auto=e["color_auto"])
        load_club_crest(side, e)
        home_club_rule((side,), {side: hd_color(logo)} if is_home_side("guest" if side == "home" else "home") else None)
        board.touch()
        return state()

    @lab.delete("/api/teams/{tid}")
    def team_delete(tid: str):
        with library.lock:
            if not library.delete(tid):
                raise HTTPException(404, "unknown team")
        return {"deleted": tid}

    @app.get("/api/team/{side}/logo", include_in_schema=False)
    def team_logo(side: str):
        side = team_side(side)
        p = team_logo_path(side)
        if p is not None:
            return FileResponse(p, headers=LOGO_HEADERS, media_type="image/svg+xml" if p.suffix == ".svg" else "image/png")
        if side in team_memory:
            return Response(team_memory[side]["data"], media_type=team_memory[side]["type"], headers=LOGO_HEADERS)
        raise HTTPException(404, "no crest")

    # ---- crest library: every crest that was ever set is kept; operators pick, admins delete ------------
    crest_memory: dict = {}          # id -> {"data", "type"} when there is no data folder
    CREST_ID = re.compile(r"^[0-9a-f]{16}$")
    fetch_crest = crest_fetch or crests.fetch_image

    def crest_dir() -> Path | None:
        return None if data_dir is None else Path(data_dir) / "crests"

    def crest_file(cid: str) -> Path | None:
        d = crest_dir()
        if d is None or not CREST_ID.match(cid):
            return None
        for ext in LOGO_TYPES.values():
            p = d / f"{cid}.{ext}"
            if p.exists():
                return p
        return None

    def crest_checked(data: bytes, declared: str | None = None) -> str:
        if len(data) > TEAM_LOGO_MAX:
            raise HTTPException(413, "Bild zu groß (max. 1 MB)")
        ctype = sniff_logo(data, declared)
        if ctype == "image/svg+xml" and not crests.svg_is_safe(data):
            raise HTTPException(415, "SVG enthält nicht erlaubte Inhalte (Skripte, Verweise)")
        return ctype

    CREST_LIBRARY_MAX = 50           # ceiling of the library (and of crest_memory); the oldest unused crest goes first

    def crest_prune(keep: str) -> None:
        d = crest_dir()
        entries = []                 # (age key, id, remover)
        if d is not None and d.exists():
            for p in d.iterdir():
                if p.suffix[1:] in LOGO_TYPES.values() and CREST_ID.match(p.stem):
                    try:
                        entries.append((p.stat().st_mtime, p.stem, p.unlink))
                    except FileNotFoundError:          # deleted meanwhile
                        pass
        for cid, c in crest_memory.items():
            entries.append((c["at"], cid, lambda cid=cid: crest_memory.pop(cid, None)))
        excess = len(entries) - CREST_LIBRARY_MAX
        if excess <= 0:
            return
        protected = crest_in_use() | {keep}
        for _, cid, remove in sorted(entries, key=lambda e: e[0]):
            if excess <= 0:
                break
            if cid not in protected:
                try:
                    remove()
                except FileNotFoundError:
                    pass
                excess -= 1

    def crest_keep(data: bytes, ctype: str) -> str | None:
        """Adds the crest to the library; returns None for an unsafe SVG (an upload may still be a team crest,
        but the library only holds what the URL path would also accept)."""
        import hashlib
        if ctype == "image/svg+xml" and not crests.svg_is_safe(data):
            return None
        cid = hashlib.sha256(data).hexdigest()[:16]
        d = crest_dir()
        with _CREST_MU:
            if d is None:
                crest_memory[cid] = {"data": data, "type": ctype, "at": time.time()}
            elif (p := crest_file(cid)) is None:
                d.mkdir(parents=True, exist_ok=True)
                (d / f"{cid}.{LOGO_TYPES[ctype]}").write_bytes(data)
            else:
                try:
                    os.utime(p)      # used again: it is the youngest now
                except FileNotFoundError:
                    pass
            crest_prune(cid)
        return cid

    def crest_read(cid: str) -> tuple[bytes, str]:
        p = crest_file(cid)
        if p is not None:
            return p.read_bytes(), "image/svg+xml" if p.suffix == ".svg" else "image/png"
        if cid in crest_memory:
            return crest_memory[cid]["data"], crest_memory[cid]["type"]
        raise HTTPException(404, "unknown crest")

    def write_team_logo(side: str, data: bytes, ctype: str) -> None:
        if data_dir is None:
            team_memory[side] = {"data": data, "type": ctype}
        else:
            old = team_logo_path(side)
            if old is not None:
                old.unlink()
            Path(data_dir).mkdir(parents=True, exist_ok=True)
            (Path(data_dir) / f"team-{side}.{LOGO_TYPES[ctype]}").write_bytes(data)
        team_update(side, logo_v=int(time.time() * 1000))

    def clear_team_logo(side: str) -> None:
        p = team_logo_path(side)
        if p is not None:
            p.unlink()
        team_memory.pop(side, None)
        team_update(side, logo_v=0)

    def crest_color(side: str, data: bytes, ctype: str) -> None:
        """A new crest sets the team colour from the crest, unless the user chose a colour. A PNG without a usable
        colour falls back to the side default; an SVG leaves the colour alone (no rasteriser on the clock)."""
        if team_cfg(side).get("color_custom") or is_home_side(side):    # never a crest colour for ESV Türkheim (#462)
            return
        if ctype != "image/png":
            team_update(side, color_auto=False)
            return
        picked = crests.dominant_color(data)
        color = picked or DEFAULT_TEAM_COLORS[side]
        kw: dict = {"color_auto": bool(picked)}
        if color.lower() != board.team(side).color.lower():
            # on a club from the library the crest colour is a one-game colour (saved only by "In der Bibliothek
            # speichern"); on a side without a club it is the side's own colour
            kw["jersey"] = "custom" if team_cfg(side).get("name") and library.get(team_key_of(side)) else None
        board.set_team_color(side, color)
        team_update(side, **kw)

    def set_team_crest(side: str, data: bytes, ctype: str) -> dict:
        crest_keep(data, ctype)
        write_team_logo(side, data, ctype)
        crest_color(side, data, ctype)
        home_club_rule()                             # a crest colour that looks like ESV Türkheim's makes the other club change
        synced = crest_sync_best_effort(side)
        board.touch()
        return state() if synced else {**state(), "library_synced": False}

    def current_logo(side: str) -> tuple[bytes, str] | None:
        """The crest of the team in the game: (bytes, type), or None."""
        p = team_logo_path(side)
        if p is not None:
            return p.read_bytes(), "image/svg+xml" if p.suffix == ".svg" else "image/png"
        if side in team_memory:
            return team_memory[side]["data"], team_memory[side]["type"]
        return None

    def crest_exists(cid: str) -> bool:
        return crest_file(cid) is not None or cid in crest_memory

    def crest_in_use() -> set[str]:
        """Crest ids that must not be pruned: the crests of both teams in the game and of every library team."""
        import hashlib
        used = set(library.crest_ids()) | ho_service.crest_ids() | relay_info.crest_ids()
        for side in ("home", "guest"):
            logo = current_logo(side)
            if logo:
                used.add(hashlib.sha256(logo[0]).hexdigest()[:16])
        return used

    app.state.crest_in_use = crest_in_use

    # ---- hockey-online, P1 read only (stadionuhr/ho) -------------------------
    from .ho.client import HoClient
    from .ho.libsync import slot_of
    from .ho.service import Hooks as HoHooks
    from .ho.service import HoService

    def ho_apply_sides(copy: dict, clubs: dict) -> None:
        """At link and "Aktualisieren": each side takes the game's team (the club entry where the library has it), the
        game colour hockey-online gives (a one-game colour unless it is the club's colour of the jersey worn) and the
        game's crest (else the club's; a club crest set by hand comes first). Then the rule of ESV Türkheim (#462): facing it the
        other club wears the scoresheet's colour, else the colour of its hockeydata crest, else the clock's (AC-opp)."""
        wanted: dict = {}
        for side in ("home", "guest"):
            t = (copy.get("teams") or {}).get(side) or {}
            if not t.get("name"):
                continue
            e = clubs.get(side)
            hand = e if e else (library.find_hd(t["name"], t.get("short") or "", t.get("hd_id") or "") if copy.get("test") else None)
            slot = slot_of(side, team_cfg(side).get("jersey"))
            club_color = (e["color"] if slot == "home" else e["color_away"]) if e else None
            hd_crest = t.get("crest") if t.get("hd_id") and t.get("crest") and crest_exists(t["crest"]) else None
            wanted[side] = t.get("color") or (crests.dominant_color(crest_read(hd_crest)[0]) if hd_crest else None)
            color = t.get("color") or club_color or board.team(side).color
            jersey = (slot if club_color and color.lower() == club_color.lower() else "custom") if e else None
            crest = None
            mine = bool(hand) and "crest" in hand["manual"]       # a crest the user set by hand stays on the board too
            for cid in ((hand["crest"], t.get("crest")) if mine else (t.get("crest"), e and e["crest"])):   # (a test game: the club is only read)
                if cid and crest_exists(cid):
                    crest = crest_read(cid)
                    break
            board.set_team_color(side, color)
            team_update(side, name=e["name"] if e else t["name"],
                        short=e["short"] if e else t.get("short", "")[:teams.SHORT_MAX],
                        ho_team_id=(e["ho_team_id"] if e else t.get("hd_id")) or None, jersey=jersey,
                        color_custom=bool(t.get("color")), color_auto=False)
            if crest:
                write_team_logo(side, *crest)
            else:
                clear_team_logo(side)
        home_club_rule((), wanted)
        board.touch()

    class ServerHoHooks(HoHooks):
        def store_crest(self, data: bytes):
            import hashlib
            new = not crest_exists(hashlib.sha256(data).hexdigest()[:16])
            cid = crest_keep(data, "image/png")
            return cid, bool(cid) and new

        def drop_crests(self, ids: list[str]) -> None:
            prune_test_crests(ids)

        def crest_exists(self, cid: str) -> bool:
            return crest_exists(cid)

        def apply_sides(self, copy: dict, clubs: dict) -> None:
            ho_apply_sides(copy, clubs)

        def clock_running(self) -> bool:
            return board.clock.running

        def jerseys(self) -> dict:
            return {side: team_cfg(side).get("jersey") for side in ("home", "guest")}

        def changed(self) -> None:
            with board.lock:                 # called from the reader thread
                board.touch()

    ho_hooks = ServerHoHooks()
    ho_hooks.library = library
    ho_service = HoService(data_dir, client=HoClient(http=ho_http), hooks=ho_hooks)

    # ---- hockey-online relay, tk.v3 game info (#335): the hooks of stadionuhr/horelay/gameinfo.py -----------
    class RelayInfoHooks:
        """Crests come through a client of their own (the allowlisted hockey-online host, https, no redirects, 1 MB;
        its back-off never holds the P1 reads back); the board takes team data only from field A with one field."""
        logos = HoClient(http=ho_http)

        def enabled(self) -> bool:
            # never over a resumed game whose sheet is another game's (#442, HoRelay.resumed)
            return not ho_fields.multi() and not ho_relay.apart()

        def fetch_logo(self, path: str) -> bytes | None:
            return self.logos.crest(path)

        def store_crest(self, data: bytes) -> str | None:
            return crest_keep(data, "image/png")

        def crest_exists(self, cid: str) -> bool:
            return crest_exists(cid)

        def __init__(self) -> None:
            # side -> what the scoresheet gave the team on it: {"name", "bg" (its colour), "crest" (its crest's colour)}. It counts
            # while the side has that team, across frames and revisions: the relay applies only the sides a revision changed, home
            # before guest, with roster frames anywhere in between, and the rule always sees both sides (#504). In memory only.
            self.sheet: dict[str, dict] = {}

        def sheet_color(self, side: str) -> str | None:
            """The colour the club on ``side`` wears by itself on the relay: the sheet's, else its crest's, else the clock's colour of
            the club (#462 AC-opp); None when the sheet did not give the side its team. Under the library lock."""
            r = self.sheet.get(side)
            if r is None or r["name"] != (team_cfg(side).get("name") or ""):
                return None
            return r["bg"] or r["crest"] or club_color_of(side, r["name"])

        def sheet_rule(self) -> None:
            """ESV Türkheim blue at home, yellow away (#462) with what the sheet gave both sides. Without it on the board, a club that
            still wears the colour the rule gave it facing ESV Türkheim wears its own again, unless picked by hand (#504). Under the
            library and board lock."""
            wanted = {s: self.sheet_color(s) for s in ("home", "guest")}
            if home_club_rule((), wanted):
                return
            for s, color in wanted.items():
                if ruled_color(s) and not hand_color(s):
                    del rule_marks[s]
                    other_club_color(s, color or club_color_of(s, team_cfg(s).get("name") or "") or DEFAULT_TEAM_COLORS[s])

        def apply_team(self, side: str, name: str, short: str, bg: str | None) -> bool:
            with library.lock, board.lock:       # this order: key_for reads the team library (#416)
                if not self.enabled():           # asked again under the board lock a resume holds (#589): nothing over a resumed game
                    return False
                if bg:
                    board.set_team_color(side, bg)
                kw: dict = {"ho_team_id": None} if team_cfg(side).get("name") != name else {}   # another team
                if bg:      # hockey-online's game colour: a one-game colour on a library club (like a P1 link)
                    kw.update(jersey="custom" if library.key_for(name) else None, color_custom=True, color_auto=False)
                team_update(side, name=name, short=short, **kw)
                # its crest's colour follows in apply_crest (gameinfo.py applies the crest again after every change of the team)
                self.sheet[side] = {"name": name, "bg": bg, "crest": None}
                self.sheet_rule()
                board.touch()
            return True

        def apply_crest(self, side: str, cid: str) -> bool:
            data, ctype = crest_read(cid)
            with library.lock, board.lock:       # this order: the rule reads the team library (#416)
                if not self.enabled():           # the download took time: a resumed game may be held apart since (#589)
                    return False
                write_team_logo(side, data, ctype)
                if side in self.sheet:
                    self.sheet[side]["crest"] = crests.dominant_color(data)     # after the sheet's colour, before the clock's
                    self.sheet_rule()
                board.touch()
            return True

        def clear_crest(self, side: str) -> bool:
            with board.lock:
                if not self.enabled():
                    return False
                clear_team_logo(side)
                if side in self.sheet:
                    self.sheet[side]["crest"] = None
                board.touch()
            return True

        def changed(self) -> None:
            with board.lock:
                board.touch()

    relay_info.hooks = RelayInfoHooks()

    def crest_or_none(cid: str) -> tuple[bytes, str] | None:
        try:
            return crest_read(cid)
        except HTTPException:
            return None

    game_teams = GameTeams(engine.autosave_path.with_name("game-teams") if engine.autosave_path else None,
                           cfg=team_cfg, update=team_update, logo=current_logo, write_logo=write_team_logo,
                           clear_logo=clear_team_logo, crest=crest_or_none)
    engine.autosave_extra, engine.on_save, engine.on_resumed = autosave_extra, game_teams.keep, game_teams.resumed

    @op.post("/api/team/{side}/logo")
    async def team_logo_put(side: str, file: UploadFile = File(...)):
        side = team_side(side)
        data = await file.read(TEAM_LOGO_MAX + 1)
        ctype = sniff_logo(data, file.content_type)      # an upload keeps the old rules (strict serving headers hold SVG scripts back)
        if len(data) > TEAM_LOGO_MAX:
            raise HTTPException(413, "max 1 MB")
        return set_team_crest(side, data, ctype)

    @op.post("/api/team/{side}/logo/url")
    def team_logo_url(side: str, body: CrestUrl):
        side = team_side(side)
        try:
            data = fetch_crest(body.url)
        except crests.FetchError as e:
            raise HTTPException(e.status, e.message) from e
        return set_team_crest(side, data, crest_checked(data))

    @op.post("/api/team/{side}/logo/library")
    def team_logo_library(side: str, body: CrestPick):
        side = team_side(side)
        data, ctype = crest_read(body.id)
        return set_team_crest(side, data, ctype)

    @op.get("/api/crests")
    def crest_list():
        out = []
        d = crest_dir()
        if d is not None and d.exists():
            def mtime(x: Path) -> float:
                try:
                    return x.stat().st_mtime
                except FileNotFoundError:        # deleted or pruned meanwhile
                    return 0.0
            for p in sorted((x for x in d.iterdir() if x.suffix[1:] in LOGO_TYPES.values() and CREST_ID.match(x.stem)),
                            key=mtime, reverse=True):
                out.append({"id": p.stem, "type": "image/svg+xml" if p.suffix == ".svg" else "image/png"})
        for cid, c in sorted(crest_memory.items(), key=lambda kv: kv[1]["at"], reverse=True):
            out.append({"id": cid, "type": c["type"]})
        for c in out:
            c["url"] = f"/api/crests/{c['id']}/image"
        return out

    @app.get("/api/crests/{cid}/image", include_in_schema=False)
    def crest_image(cid: str):
        data, ctype = crest_read(cid)
        return Response(data, media_type=ctype, headers=LOGO_HEADERS)

    @lab.delete("/api/crests/{cid}")
    def crest_delete(cid: str):
        p = crest_file(cid)
        if p is None and cid not in crest_memory:
            raise HTTPException(404, "unknown crest")
        if p is not None:
            p.unlink()
        crest_memory.pop(cid, None)
        return {"deleted": cid}

    @op.delete("/api/team/{side}/logo")
    def team_logo_delete(side: str):
        side = team_side(side)
        clear_team_logo(side)
        team_update(side, color_auto=False)
        synced = crest_sync_best_effort(side, crest_removed=True)     # the user removed the crest: the entry loses it too
        board.touch()
        return state() if synced else {**state(), "library_synced": False}

    @app.get("/panel", include_in_schema=False)
    def panel(request: Request):
        if auth.resolve(request).trainer:
            return RedirectResponse("/trainer", status_code=303)        # a trainer phone has its own page (#29)
        page = WEB / "panel.html"
        if not page.exists():
            raise HTTPException(404, "panel not installed")
        # no-cache, and the asset URLs under this build's prefix (web_assets.py): an update never runs a cached old app.js (#103)
        return HTMLResponse(versioned_html(page.read_text("utf-8"), asset_build), headers={"Cache-Control": "no-cache"})

    # ---- live updates -------------------------------------------------
    def ws_message(socket: WebSocket, owner: HoldOwner, raw: str, push: Callable[[dict], None]) -> None:
        """One client message. Only {"type": "horn_hold", "id", "on"} (the held horn lease, operator only); anything
        else is ignored. Leases of this connection end when it closes. Runs in the threadpool, never on the event
        loop: the role check may write the config (touch_device); ``push`` must be thread safe."""
        if len(raw) > 512:
            return
        try:
            msg = json.loads(raw)
            if not isinstance(msg, dict) or msg.get("type") != "horn_hold":
                return
            body = HornHoldMsg.model_validate(msg)
        except ValueError:                        # not JSON, or a bad lease message (ValidationError is one)
            return
        socket.state.identity = None             # resolve again: a revoked device loses the horn at its next renewal
        if auth.resolve(socket).role in ("viewer", "trainer"):   # type: ignore[arg-type]  # a WebSocket is an HTTPConnection
            push({"type": "horn_hold_ended", "id": body.id, "reason": "operator"})
            return
        if body.on:
            engine.line_test.end_for_game()       # a held horn ends a running line test before it is pressed (#185)
        with owner.lock:
            if owner.closed:                      # the connection ended meanwhile: its leases are released
                return
            if not body.on:
                engine.horn_release(body.id)
                return
            reason = engine.horn_press(body.id, owner)
        if reason is not None:
            push({"type": "horn_hold_ended", "id": body.id, "reason": reason})

    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        await socket.accept()
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        owner = HoldOwner()                       # this connection, as the owner of its horn leases

        def push(event: dict) -> None:
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(event)

        async def sender() -> None:
            # the first message also names this server's build: a page loaded from another one reloads (build-watch.js, #163)
            await socket.send_json({"type": "state", "state": engine.state(), "build": asset_build})
            while True:
                await socket.send_json(await queue.get())

        loop = asyncio.get_running_loop()

        def push_from_thread(event: dict) -> None:
            with contextlib.suppress(RuntimeError):   # the loop is gone (shutdown): nobody listens any more
                loop.call_soon_threadsafe(push, event)

        async def reader() -> None:
            while True:
                msg = await socket.receive()
                if msg["type"] == "websocket.disconnect":
                    return
                if msg.get("text"):              # one at a time, in order, off the event loop (disk I/O in auth)
                    await run_in_threadpool(ws_message, socket, owner, msg["text"], push_from_thread)

        engine.add_listener(push)
        tasks = [asyncio.create_task(sender()), asyncio.create_task(reader())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            engine.remove_listener(push)
            with owner.lock:                      # a message still in the threadpool (cancelled reader) opens nothing
                owner.closed = True
            engine.horn_release_owner(owner)      # a holder that went away never keeps the horn on
            for t in tasks:
                t.cancel()
            for t in tasks:
                with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
                    await t

    # ---- super admin: the whole picture in one read, the API reference (admin only) -----------------
    @app.get("/api/admin/state", dependencies=[Depends(auth.require_admin)])
    def admin_state():
        out = {"state": engine.state(), "config": config_view(),
               "custom_presets": [custom_dict(p) for p in config.custom_presets()],
               "presets": [p.to_dict() for p in PRESETS.values()],
               "devices": config.devices(), "tokens": auth.tokens.list(),
               "sound": sound.snapshot() if sound is not None else None,
               "lights": None}
        if lights is not None:
            out["lights"] = {"status": lights.status(), "config": lights.settings.get()}
        return out

    def openapi_spec() -> dict:
        if app.openapi_schema is None:
            from fastapi.openapi.utils import get_openapi
            spec = get_openapi(title=app.title, version=app.version, routes=app.routes,
                               description="StadionUhr API. Super admin: `Authorization: Bearer su_...` (docs/API.md).")
            spec.setdefault("components", {})["securitySchemes"] = {"bearerAuth": {"type": "http", "scheme": "bearer"}}
            spec["security"] = [{"bearerAuth": []}]
            app.openapi_schema = spec
        return app.openapi_schema

    @app.get("/openapi.json", include_in_schema=False, dependencies=[Depends(auth.require_admin)])
    def openapi_json():
        return openapi_spec()

    @app.get("/docs", include_in_schema=False, dependencies=[Depends(auth.require_admin)])
    def swagger_docs():
        from fastapi.openapi.docs import get_swagger_ui_html
        return get_swagger_ui_html(openapi_url="/openapi.json", title="StadionUhr API")

    @app.get("/redoc", include_in_schema=False, dependencies=[Depends(auth.require_admin)])
    def redoc_docs():
        from fastapi.openapi.docs import get_redoc_html
        return get_redoc_html(openapi_url="/openapi.json", title="StadionUhr API")

    app.include_router(op)
    app.include_router(lab)
    from .api_system import create_system_router
    app.include_router(create_system_router(engine, config, auth, resume=resume))
    from .api_god import create_god_router
    app.include_router(create_god_router(engine, config, auth, before=end_line_test))
    from .api_testmode import create_test_router
    app.include_router(create_test_router(test_mode, auth))
    if sound is not None:
        from .api_sound import install as install_sound
        sound.attach(engine)
        install_sound(app, sound, auth, on_volume=memory.note_volume, mode_now=lambda: modememory.active_key(engine),
                      mode_known=mode_known)
    if lights is not None:
        from .api_light import install as install_light
        lights.attach(engine)
        install_light(app, lights, auth)
    from .api_eisplan import install as install_eisplan
    install_eisplan(app, eisplan_service, auth)
    app.state.eisplan = eisplan_service
    from .api_ho import install as install_ho

    def test_journal(kind: str) -> bool:
        """The journal of a test game lives with the test files. False when a test or practice journal runs that could
        not end (the card takes no pointer): the journal and everything else stay as they were."""
        with board.lock:
            if journal.test == kind:
                journal.practice_on_board = kind == "practice"    # (a reset before it on a practice journal that stayed)
                journal.test_again()
                return True
            if not journal.new_game(test=kind):      # a practice journal that was running is deleted
                return False
            journal_new_game()
            return True

    def refuse_unless_pristine_pregame() -> None:
        """A test link or a practice starts only from the untouched pregame of a fresh game (also of a test or practice
        game that was not begun): never over a game that runs (409 ``game_running``)."""
        with board.lock:
            if not (board.pregame_active and board.is_pristine()):
                raise HTTPException(409, {"code": "game_running", "message": "Ein Spiel läuft: Testspiel und Übung nur "
                                          "vor dem Spiel (erst \u201eNeues Spiel\u201c)."})
            if board.pregame_touched():
                raise HTTPException(409, {"code": "game_running", "message": "Auf der Tafel steht die Zeit vor einem Spiel: "
                                          "Testspiel und Übung erst nach „Zurücksetzen“."})

    def ho_before_link(test: bool) -> None:
        if test:
            refuse_unless_pristine_pregame()         # before any read

    def ho_read_done(test: bool, copy: dict) -> None:
        """The game's first read worked (nothing is applied yet): a real game never runs on a test journal, so a running
        test or practice game ends now. The crests the real game just read stay, also when the test added them. A test
        link checks again (the clock may have started during the read)."""
        if test:
            with board.lock:                         # one hold: no game begins between the check and the test's journal (#442)
                refuse_unless_pristine_pregame()
                begun = test_journal("manual-test")
            if not begun:                            # before the link is applied
                raise HTTPException(503, {"code": "journal_error", "message": "Die Speicherkarte nimmt gerade nichts an: "
                                          "die laufende Übung bleibt, es wurde nichts verbunden. Bitte gleich noch "
                                          "einmal versuchen."})
            relay_info.on_other_game(copy)           # the relay's data of another game is over (#335)
            return
        keep = {t.get("crest") for t in (copy.get("teams") or {}).values() if isinstance(t, dict) and t.get("crest")}
        end_test_game(reset=True, keep_crests=keep)
        relay_info.on_other_game(copy)
    todays = hovenue.TodayGames(ho_service.client)         # one schedule cache for the connect sheet and the offers
    install_ho(app, ho_service, auth, state=state, library=library,
               before_link=ho_before_link, on_read=ho_read_done, config=config, todays=todays,
               relay_roster=relay_info.players)
    # "Tafel nicht ansteuern": game-scoped (kept with the game's journal across a restart, a new game ends it), never
    # the TX setting (TX is always on); engine.board_mute holds back every telegram and horn frame
    engine.board_mute = journal.board_mute

    def set_board_mute(on: bool) -> None:
        with board.lock:
            was = engine.board_mute
            journal.set_board_mute(on)
            engine.board_mute = journal.board_mute
        if was and not on:
            engine.refresh_board()           # the board shows the game again at once

    @op.post("/api/ho/board-mute")
    def ho_board_mute(body: MuteBody):
        """"Tafel nicht ansteuern" for this game: the panel and the Anzeige view keep running, the board gets nothing,
        not even its horn (the devices with "Hupe hier abspielen" still sound it). TX stays on. Ends with the game
        ("Neues Spiel", a new mode, "Testspiel beenden"; a practice's also with a real game resumed or begun, #518): the full
        list is in docs/ARCHITECTURE.md."""
        set_board_mute(body.on)
        board.touch()
        return state()

    def clear_ho_test_sides(sides=("home", "guest")) -> None:
        for side in sides:
            team_update(side, name="", short="", ho_team_id=None, jersey=None, color_custom=False, color_auto=False)
            clear_team_logo(side)
            board.set_team_color(side, DEFAULT_TEAM_COLORS[side])

    def prune_test_crests(added: list[str], keep: set[str] = frozenset()) -> None:
        used = crest_in_use() | set(keep)
        for cid in added:
            if cid not in used and (f := crest_file(cid)) is not None:
                f.unlink(missing_ok=True)

    def end_test_journal() -> bool:
        """The first step of every end of a test or practice game, under the board lock: the journal's next epoch is real.
        False when the card takes no pointer: nothing has changed and the test keeps running."""
        journal.new_game()
        journal_new_game()
        return not journal.test

    def end_test_files(test_sides: set[str], keep_crests: set[str] = frozenset(), *, careful: bool = False) -> bool:
        """The second step, after the board lock is released (it takes the team library and deletes files; the lock order is
        the library first, then the board): the test game copies, the sides they named (``test_sides``, read before the
        first step) and the crests only they added. ``careful``: a failure is logged and the steps after it still run;
        False comes back then. Otherwise the first failure raises."""
        added: list[str] = []
        failed = False
        for step in (lambda: added.extend(ho_service.end_test()),
                     lambda: clear_ho_test_sides(sorted(test_sides)),
                     lambda: prune_test_crests(added, keep_crests)):
            try:
                step()
            except Exception:   # noqa: BLE001 - the game on the board comes first, a leftover is removed at the next start
                if not careful:
                    raise
                logging.getLogger(__name__).exception("end of a test game: a step failed")
                failed = True
        return not failed

    def end_test_game(*, reset: bool, keep_crests: set[str] = frozenset(), keep_mute: bool = False) -> bool:
        """Ends the running test or practice game. Whether one runs is the journal's call alone
        (``journal.test``): without one nothing is touched and False comes back, so a real game, its journal and its
        link are never changed here. Deletes the test journal (the journal's next epoch is real), every test game copy
        and the crests only those copies added; clears the sides a hockey-online test named; ends the board mute (not with
        ``keep_mute``: the restart of a muted practice keeps it, #518). The team library is never touched. ``reset``: also back into the pregame of a fresh game (callers that reset
        anyway pass False). ``keep_crests``: crests that stay although the test added them (a real game read them).
        Only the sides the test's own record filled are cleared, decided before anything is deleted or applied. When the
        card takes no journal pointer the test keeps running, its files and link stay and 503 ``journal_error`` comes
        back (end_test_journal runs first: nothing else, the board included, has changed then). A practice leaves the board
        in the same hold as the journal, whatever ``reset`` says, and a file step that fails is only logged then: no
        failure leaves it on the board without its label, where the next game would not be saved (#229).
        Never call it with the board lock held while a test may run: end_test_files takes the team library (lock order).
        The callers that hold it (a trainer's mode, the Eisplan) have refused a test game in the same hold."""
        with board.lock:
            if not journal.test:
                return False
        test_sides = ho_service.test_sides()
        with board.lock:
            if not journal.test:              # another device ended it meanwhile: the game on the board may be a real one
                return False
            rest = end_test_step(test_sides, reset=reset, keep_crests=keep_crests, keep_mute=keep_mute)
        rest()
        return True

    def end_test_step(test_sides: set[str], *, reset: bool = False, keep_crests: set[str] = frozenset(),
                      keep_mute: bool = False) -> Callable[[], None]:
        """The part of ``end_test_game`` in the hold of the board lock; the rest (the files, a board refresh) comes back, to be
        called after it. The mute ends in the hold, with the journal's new epoch, and the rest never touches it (#569).
        ``test_sides``: ho_service.test_sides(), read before the hold. Nothing happens without a test game. ``keep_mute``:
        a muted board stays muted, in the one pointer save of every new epoch (Journal.keeping_mute, #518)."""
        with board.lock:                      # the journal switch first: a card that takes no pointer changes nothing
            if not journal.test:
                return lambda: None
            practice = journal.practice_on_board
            muted = keep_mute and journal.board_mute
            with journal.keeping_mute(True) if muted else contextlib.nullcontext():
                if not end_test_journal():
                    raise HTTPException(503, {"code": "journal_error", "message": "Die Speicherkarte nimmt gerade nichts "
                                              "an: das Testspiel läuft weiter, es wurde nichts geändert. Bitte gleich noch "
                                              "einmal versuchen."})
                if reset:
                    engine.god_stop()
                if reset or practice:
                    guard.leaving = "practice" if practice else "test"
                    try:
                        board.reset()         # the reset wrapper starts one more (real) epoch
                    finally:
                        guard.leaving = None

        def rest() -> None:
            # the mute ended with the journal's new epoch in the hold above (journal_new_game), or stays (``muted``): no unmute
            # here, it would end a mute another device set since (#569)
            end_test_files(test_sides, keep_crests, careful=practice)
            engine.refresh_board()
        return rest

    def reconcile_test_state() -> None:
        """At start: the journal and the hockey-online link agree on "test" (the journal decides). A test copy without
        a test journal (a crash between link and journal, or leftovers) is removed with its crests; a real link on a
        test journal ends."""
        with board.lock:
            kind = journal.test
        linked_test = bool(ho_service.test)
        if kind is None and (linked_test or ho_service.test_copies()):
            added = ho_service.end_test()
            if linked_test:
                clear_ho_test_sides()
            prune_test_crests(added)
        elif kind and ho_service.ref is not None and not ho_service.test:
            ho_service.unlink()
    reconcile_test_state()

    def end_practice_at_start() -> None:
        """A practice is never saved (#229), so after a restart its board is empty: it ends here (#397), else a real game
        begun on the fresh board would run as a practice, unsaved. Not when an update's resume brought the practice back
        (the caller; a marker of 1.9.7 does not say "practice", its game stays on the board as a real one), and never a
        hockey-online test game. The stored game is not touched. "Tafel nicht ansteuern" stays as it was, the same as
        after the restart of a game (#518): the new epoch is muted in the pointer save that starts it, so no power cut
        lights the board, and the next new game ends it. Never raises: on a card that takes no writes the practice's
        journal stays (journal_error), but the board is no practice any more, so a game begun there is saved as soon as
        the card takes it."""
        with board.lock:
            if journal.test != "practice":
                return
            journal.practice_on_board = False
        try:
            end_test_game(reset=False, keep_mute=True)
        except Exception:   # noqa: BLE001 - the server must start
            logging.getLogger(__name__).warning("start: the practice's journal could not end", exc_info=True)
            with board.lock:
                if journal.test == "practice":
                    journal.new_number()      # what begins on the board is a real game: it is sent, the practice is not (#441)

    @op.post("/api/practice/start")
    def practice_start():
        """Mehr > Uebungsmodus "ohne HockeyOnline ueben": a fresh game in pregame whose journal is a test
        journal ("practice"); it never becomes a real game and ends with "Testspiel beenden" (or with any new game).
        A test game that runs ends first (the panel asked). Only from an untouched pregame (409 ``game_running``)."""
        refuse_unless_pristine_pregame()
        engine.disco, engine.disco_kind = False, "disco"
        end_test_game(reset=False)
        ho_service.unlink()
        with board.lock:      # one hold: nothing starts on the fresh board before it is a practice (#229)
            refuse_unless_pristine_pregame()      # nor since the check above (#442)
            board.reset()
            test_journal("practice")
        engine.refresh_board()
        return state()

    @op.post("/api/ho/test/end")
    def ho_test_end():
        """"Testspiel beenden": deletes the test journal and the test game copies, prunes the crests
        only the test added, leaves the team library as it is, resets into pregame (a new real epoch), ends the link
        and the board mute. A side a hockey-online test game named is cleared. 409 when the journal says no test game
        runs: a real game is never touched."""
        if not end_test_game(reset=True):
            raise HTTPException(409, {"code": "no_test", "message": "Es läuft kein Testspiel."})
        return state()
    app.state.ho = ho_service
    _state_before_ho = engine.state

    def goalies() -> dict:
        """The goalkeeper state of the game on the board, read under the board lock like every reader of
        ``game_entries`` (after "Spiel fortsetzen" it reads the older epochs once and caches them, #495)."""
        with board.lock:
            return journal.goalies()
    engine.state = lambda: {**_state_before_ho(), "ho": ho_service.status(), "journal": journal.head(),
                            "goalies": goalies(), "board_mute": journal.board_mute,
                            "game_token": guard.begun(),         # names the game a panel shows, for ``confirm`` (gameguard.py)
                            "journal_error": journal.error or journal.pointer_error,   # entries wait for the card
                                                                                           # (journal.head()["pending"])
                            "ho_info": relay_info.summary()}       # tk.v3 game info of the relay (#335), no names
    app.state.journal = app_journal

    from .api_history import install as install_history
    install_history(app, board=board, journal=journal, ho=ho_service, auth=auth, state=state,
                    more_names=relay_info.names)

    @app.get("/api/journal", dependencies=[Depends(auth.require_operator)])
    def journal_list(after: int = 0):
        """The journal of the current game (stadionuhr/journal.py): ``{head, entries}`` with seq > ``after``."""
        with board.lock:
            return {"head": journal.head(), "entries": journal.since(max(0, after))}
    from .horelay.api import install as install_ho_relay
    install_ho_relay(app, ho_relay, auth)          # /api/ho/relay/*: field A
    app.state.ho_relay = ho_relay
    from .horelay.fields_api import install as install_ho_fields
    install_ho_fields(app, ho_fields, auth)        # /api/ho/fields: count, pair and unpair per field (#217)
    app.state.ho_fields = ho_fields
    from .horelay.device import HoDevice
    from .horelay.device_api import install as install_ho_device
    ho_device = HoDevice(config, **(ho_device_kw or {}))
    install_ho_device(app, ho_device, auth)        # Admin > System, "HockeyOnline-Gerät" (issue #194)
    app.state.ho_device = ho_device
    from .ho.match import match_game
    from .horelay.offer import local_team
    from .horelay.offer_fields import HoOfferFields
    from .horelay.offer_api import install as install_ho_offers

    def offer_games(max_age: float = hovenue.CACHE_S) -> list:
        """Today's games at the venue: the Spielort setting's names and the venue strings the device was enrolled with
        (hockey-online checks the game against those, #322). ``max_age``: the discovery's cadence (offer_fields.py)."""
        cfg = hovenue.read(config)
        wanted = hovenue.names(cfg["venue"]) + [n for v in ho_device.status()["venue"] for n in hovenue.names(v)]
        return todays.games(list(dict.fromkeys(wanted)), [x["id"] for x in cfg["leagues"]], max_age=max_age)["games"]

    def board_fresh() -> bool:
        """The pregame, or no period played yet: the only time HockeyOnline's teams may reach the board by an offer."""
        return board.pregame_active or board.is_pristine()

    def default_names() -> bool:
        """The board still shows the default team names (none typed, or "Heim"/"Gast", "Home"/"Guest")."""
        return all(" ".join(str(team_cfg(side).get("name") or "").split()).casefold() in ("", *names)
                   for side, names in (("home", ("heim", "home")), ("guest", ("gast", "guest"))))

    def read_link_stale() -> bool:
        """The read side holds a game that is over: final, or of a past day (its date, Berlin), so the board must not keep
        its teams (#382). A game of a coming day is being prepared and is not stale (#402). A date counts only while the
        clock is synchronised. A test link never counts."""
        st = ho_service.status()
        if not st.get("linked") or st.get("test"):
            return False
        if st.get("final"):
            return True
        day = str(((ho_service.game() or {}).get("report") or {}).get("date") or "")
        return (re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) is not None and bool(engine.wallclock.synced())
                and day < hovenue.today_berlin())

    def read_uuid() -> str:
        """The uuid of the game the read side is on ("" without one, also while a public id's uuid is not known)."""
        return str((ho_service.game() or {}).get("uuid") or (ho_service.ref or {}).get("uuid") or "").lower()

    def read_link_other(uuid: str) -> bool:
        """The read side is on another game than ``uuid`` and that game is not over (#402 AC3)."""
        return ho_service.ref is not None and read_uuid() != uuid.lower() and not read_link_stale()

    def relay_link_game() -> str | None:
        """The uuid of the game field A's link is for, as far as this clock can know (#402 AC4): the game the tk.v3 host
        names, else the one the read side is on (not a stale one, nor one of a coming day)."""
        info = relay_info.summary() if ho_relay.speaks_info() else None
        if info is not None:
            if ho_parse.UUID.fullmatch(info["game"]):
                return info["game"].lower()
            return (read_uuid() or None) if relay_info.matches(ho_service.game()) and ho_service.ref else None
        if ho_service.ref is None or ho_service.test or read_link_stale():
            return None
        day = str(((ho_service.game() or {}).get("report") or {}).get("date") or "")
        return (read_uuid() or None) if not day or day <= hovenue.today_berlin() else None

    def link_names() -> bool:
        """Every side shows its default name or the one the linked game put there (hockey-online's, or the library club's
        it was matched with): nobody typed another one."""
        linked = (ho_service.game() or {}).get("teams") or {}
        for side, names in (("home", ("heim", "home")), ("guest", ("gast", "guest"))):
            t = linked.get(side) or {}
            club = library.find_hd(t["name"], t.get("short") or "", t.get("hd_id") or "") if t.get("name") else None
            ours = {" ".join(str(n or "").split()).casefold() for n in ("", *names, t.get("name"), (club or {}).get("name"))}
            if " ".join(str(team_cfg(side).get("name") or "").split()).casefold() not in ours:
                return False
        return True

    def board_mark() -> tuple:
        """What must not change between the decision to link a game and its teams reaching the board (#402 AC2): the read
        link, the team names, the game (a reset, a test game), the clock, the scores and the penalties."""
        with board.lock:
            sides = [(t.score, len(t.queue), t.active_penalties(), t.misconduct_remaining > 0) for t in (board.home, board.guest)]
            return (ho_service.ref, [team_cfg(s).get("name") for s in ("home", "guest")], journal.epoch, journal.test,
                    board.period, board.phase, board.clock.running, board.clock.elapsed(), sides)

    def sides_swapped(copy: dict) -> bool:
        """The read game has the board's two teams the other way round: linking it would swap the typed names."""
        t = copy.get("teams") or {}
        row = {"uuid": "", "state": "live", "start_utc": None, "home": t.get("home") or {}, "guest": t.get("guest") or {}}
        found = match_game([row], *(local_team(team_cfg(s), library) for s in ("home", "guest")), 0, synced=True).candidates
        return bool(found) and found[0].swapped

    class BoardMoved(Exception):
        """The board changed while the offered game was read (or has its teams swapped): nothing of it is applied."""

    def offer_read_link(uuid: str, *, force: bool = False, mine: str | None = None, background: bool = False) -> bool:
        """The read side by the offered uuid (what POST /api/ho/game does). A game linked already stays, unless the
        operator picked this one (``force``: a pick, also after "Anderes Spiel"), the linked one is the uuid the offers
        linked before (``mine``) or the linked game is final or of a past day (``read_link_stale``, #382, #402). True when
        the read side is on ``uuid`` now. Linking applies HockeyOnline's teams to the board, so (#322, main loop decision 2;
        the promise of stadionuhr/ho/service.py): never once a period was played, and for an offer nobody tapped
        (``background``: the 10 s tick, the venue's game, a call) only over the default names or the ones a stale link put
        there, never over names someone typed; a trigger's strong match links only with the sides as typed. The read takes up to 10 s on the network: the board is checked again right
        before the game is applied, and when anything of ``board_mark`` changed meanwhile nothing is applied."""
        mark = board_mark()
        cur = mark[0]
        stale = cur is not None and read_link_stale()      # a read link of a finished or an older game is replaced (#382)
        if not board_fresh() or (background and not default_names() and not (stale and link_names())):
            return False
        if cur is not None:
            now = str(cur.get("uuid") or "").lower()
            if now == uuid.lower():
                return True
            if not (force or stale or (mine and now == mine.lower())):
                return False

        def still_the_same(copy: dict) -> None:
            with board.lock:
                moved = not board_fresh() or board_mark() != mark
            if moved or not (force or background) and sides_swapped(copy):
                raise BoardMoved
            ho_read_done(False, copy)
        ho_before_link(False)
        try:
            ho_service.link(ho_parse.parse_ref(uuid), before_apply=still_the_same)
        except BoardMoved:
            logging.getLogger(__name__).info("ho offer: the board changed while the game was read, nothing applied")
            return False
        return True

    # the calls' reports are read by a client of their own: its back-off never holds back the linked game's (#402 AC7)
    call_client = HoClient(http=ho_http)

    def call_words(uuid: str) -> dict | None:
        """The team names of a game by uuid for the calls' status text (one read of HockeyOnline's report, public)."""
        from .ho.client import HoError
        try:
            status, data, _etag = call_client.report(uuid, division=todays.division_of(uuid))
            if status != 200:
                return None
            rep = ho_parse.read_report(data)
        except HoError:
            return None
        return {"home": rep["teams"]["home"]["name"], "guest": rep["teams"]["guest"]["name"], "date": rep["date"],
                "time": rep["time"], "venue": rep["venue"], "live": rep["live"], "final": rep["final"]}

    def offer_read_unlink(uuid: str) -> bool:
        """The offers' game is over: the read link they made goes, only while the read side is still on that uuid (a game
        the operator linked by hand, or a test link, stays)."""
        cur = ho_service.ref
        if cur is None or ho_service.test or str(cur.get("uuid") or "").lower() != uuid.lower():
            return False
        ho_service.unlink()
        return True

    def offer_changed() -> None:
        with board.lock:
            board.touch()

    # one HoOffers per field (#322, hockey-online D156): field A is the offer of before; a code on a field withdraws that
    # field's offer (offer_fields.py hooks every relay's on_pair); the discovery ticks every 10 s from the lifespan
    ho_offers = HoOfferFields(ho_device, ho_fields, games=offer_games, synced=lambda: bool(engine.wallclock.synced()),
                              teams=lambda: (local_team(team_cfg("home"), library), local_team(team_cfg("guest"), library)),
                              allowed=lambda: not journal.test and not engine.disco,
                              clubs=lambda: eisplan_service.aliases.index(), link_read=offer_read_link,
                              unlink_read=offer_read_unlink, on_change=offer_changed, config=config,
                              board_fresh=board_fresh, call_words=call_words, read_other=read_link_other,
                              link_game=relay_link_game, **(ho_offer_kw or {}))
    install_ho_offers(app, ho_offers, auth)        # the pregame card and the game view's dialog (issues #196, #322)
    app.state.ho_offers = ho_offers
    ho_fields.on_count.append(ho_offers.on_count)       # a field that falls away withdraws its offer
    _state_before_offers = engine.state
    engine.state = lambda: {**_state_before_offers(), "ho_offer": ho_offers.status()}
    from .api_netpin import install as install_netpin
    from .netpin import NetPin
    install_netpin(app, network or NetPin.for_platform(), auth, clock_running=lambda: board.clock.running)
    _state_before_entrance = engine.state

    def state_with_entrance() -> dict:
        s = _state_before_entrance()
        pg = s.get("pregame")
        if entrance["on"] and entrance["tile"] and sound is not None and time.monotonic() - entrance["at"] > ENTRANCE_GRACE_S:
            playing = (s.get("sound") or {}).get("music") or {}
            if not (playing.get("playing") and playing.get("tile_id") == entrance["tile"]):
                entrance["on"] = False      # the song ended (a lights-only Einlauf stays until "Einlauf stoppen")
        if not (pg and pg.get("active")):
            entrance["on"] = False
        if pg is not None:
            pg["entrance"] = bool(entrance["on"])
            pg["discarded"] = discarded_epoch
        return s

    engine.state = state_with_entrance
    for factory in extra_routers or []:
        app.include_router(factory(engine, config, auth))
    from .backup import install as install_backup
    install_backup(app, engine=engine, config=config, auth=auth, data_dir=data_dir, sound=sound, lights=lights,
                   teams=library, restore_hold=restore_hold, apply_rotation=apply_rotation, journal=journal)
    if (WEB / "panel").is_dir():
        app.mount("/panel/", PanelFiles(web_dir=WEB), name="panel-assets")   # also /panel/v/<build>/{panel,i18n}/ (#103)
    if (WEB / "i18n").is_dir():
        app.mount("/i18n", RevalidatedFiles(directory=WEB / "i18n"), name="i18n")
    app.mount("/static", RevalidatedFiles(directory=WEB), name="static")
    return app
