"""The two layers on top of a Player: music (one song at a time, a new one fades the last out) and effects (play over
the music). The mixer owns every gain: tile gain, master and music volume, fade in/out, ducking and pausing by effects.

``tick()`` is called about every 50 ms while a voice exists (SoundService runs the thread); tests call it with a fake
clock. Nothing here logs per tick.
"""

from __future__ import annotations

import itertools
import logging
from dataclasses import dataclass, field
from typing import Callable

from .player import Player, PlayerPos

log = logging.getLogger(__name__)

DEFAULT_SWITCH_FADE_MS = 800     # a song that is replaced by a new one, when its tile has no fade out of its own
MAX_STOP_FADE_MS = 400           # MUSIK STOPP is silent well within 0.5 s
MAX_EFFECTS = 4                  # concurrent effect voices (looping ones count); a new one fades the oldest out quickly
EFFECT_CAP_FADE_MS = 150
DUCK_ATTACK_S = 0.15
DUCK_RELEASE_S = 0.6


@dataclass
class Track:
    tile_id: str
    name: str
    source: str
    start_ms: int = 0
    end_ms: int | None = None
    fade_in_ms: int = 0
    fade_out_ms: int = 0
    gain: float = 1.0
    loop: bool = False
    kind: str = "song"             # song | effect
    music_bed: str = "pause"       # pause | duck | none: what an effect does to the music
    stop_at_faceoff: bool = False
    artist: str = ""              # read-only, for the display (the tag of the file; empty when untagged)
    sound_id: str = ""            # the library sound (the status names it so the panels can show its cover); "" for USB and tones
    cover: str = ""               # the version of the library sound's stored cover ("" without one): GET /api/sound/library/<id>/cover?v=<it>


@dataclass
class Voice:
    id: str
    track: Track
    layer: str                     # music | effects
    origin: str                    # manual | event:<name> | tone
    t0: float
    fade: tuple[float, float] | None = None     # (start, ms) of a fade out that was asked for
    deadline: float | None = None               # a stop request: gone by then, whatever the fade says
    last_vol: float = -1.0
    paused: bool = False           # paused by an effect's music bed
    held: bool = False             # MUSIK STOPP: faded to silence, then paused with track and position kept
    hold_at: float = 0.0
    hold_ms: float = 0.0
    resume_at: float | None = None     # MUSIK START: fade-in after the hold
    resume_ms: float = 0.0
    fade_in_hold: float | None = None  # the fade-in level when the fade out began: frozen, so a fade out only ever goes down
    fade_in_ms: int = 0                # a crossfade: this song comes in over the length the one it replaces goes out
    pos: PlayerPos = field(default_factory=PlayerPos)


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, v))


class Mixer:
    def __init__(self, player: Player, clock: Callable[[], float], on_end: Callable[[Voice], None] | None = None):
        self.player, self.clock, self.on_end = player, clock, on_end
        self.master, self.music_volume, self.duck_level = 0.8, 1.0, 0.25
        self.device: str | None = None
        self.voices: list[Voice] = []
        self.max_effects = MAX_EFFECTS
        self._ids = itertools.count(1)
        self._duck = 1.0
        self._duck_at: float | None = None
        self.user_paused = False       # the operator's pause (Eisdisco): the music layer stands until play or a new song

    # ---- starting and stopping -------------------------------------------
    def play(self, track: Track, origin: str = "manual", crossfade: bool = False) -> Voice:
        """``crossfade`` (manual next/previous): the new song comes in over the same length the song it replaces goes
        out (that song's own fade out, else DEFAULT_SWITCH_FADE_MS); nothing audible to replace: a plain start."""
        layer = "music" if track.kind == "song" else "effects"
        now = self.clock()
        fade_in = 0
        if layer == "music":
            self.user_paused = False
            for old in [v for v in self.voices if v.layer == "music"]:
                if crossfade and old.fade is not None:
                    self._end(old, natural=False)       # a double press: what still fades out is gone at once, at most two voices sound
                    continue
                ms = old.track.fade_out_ms or DEFAULT_SWITCH_FADE_MS
                self.fade_out(old, ms)
                if crossfade and old in self.voices:
                    fade_in = max(fade_in, ms)
        else:
            active = [v for v in self.voices if v.layer == "effects" and v.fade is None]
            over = len(active) - max(1, self.max_effects) + 1
            if over > 0:
                ids = {v.id for v in active[:over]}
                self.stop_where(lambda v: v.id in ids, EFFECT_CAP_FADE_MS)
        voice = Voice(f"v{next(self._ids)}", track, layer, origin, now, fade_in_ms=fade_in)
        self.player.start(voice.id, track.source, start_ms=track.start_ms, end_ms=track.end_ms, loop=track.loop,
                          volume=self._gain(voice, now), device=self.device)
        voice.last_vol = self._gain(voice, now)
        self.voices.append(voice)
        self._bed(now)
        return voice

    def fade_out(self, voice: Voice, ms: int) -> None:
        if voice not in self.voices or (voice.fade is not None and ms > 0):
            return
        if ms <= 0 or voice.paused:
            self._end(voice, natural=False)
        else:
            now = self.clock()
            fade_in = max(voice.track.fade_in_ms, voice.fade_in_ms)
            voice.fade_in_hold = _clamp((now - voice.t0) * 1000 / fade_in) if fade_in > 0 else 1.0
            voice.fade = (now, float(ms))

    def fade_where(self, pred: Callable[[Voice], bool], default_ms: int) -> int:
        n = 0
        for v in [v for v in self.voices if pred(v)]:
            self.fade_out(v, v.track.fade_out_ms or default_ms)
            n += 1
        return n

    def stop_layer(self, layer: str | None, fade_ms: int = 300) -> int:
        """layer None: both. The fade is capped (MAX_STOP_FADE_MS): a stop is a stop."""
        return self.stop_where(lambda v: layer in (None, "all", v.layer), fade_ms)

    def stop_where(self, pred: Callable[[Voice], bool], fade_ms: int = 300) -> int:
        """Gone within ``fade_ms`` (capped at MAX_STOP_FADE_MS), whatever the tile's own fade out says."""
        fade_ms = min(fade_ms, MAX_STOP_FADE_MS)
        now = self.clock()
        sel = [v for v in self.voices if pred(v)]
        for v in sel:
            v.deadline = min(v.deadline or 1e18, now + fade_ms / 1000)
            if v.fade is None:
                self.fade_out(v, fade_ms)
        return len(sel)

    def hold_music(self, fade_ms: int = 300) -> int:
        """MUSIK STOPP for the music layer: fade to silence within MAX_STOP_FADE_MS, then pause; the song stays where it was.
        A song that is already fading out (replaced by a newer one) is simply stopped."""
        fade_ms = max(0, min(fade_ms, MAX_STOP_FADE_MS))
        now, n = self.clock(), 0
        for v in [v for v in self.voices if v.layer == "music"]:
            if v.fade is None and not v.held:
                v.held, v.hold_at, v.hold_ms, v.resume_at = True, now, float(fade_ms), None
                n += 1
                if fade_ms == 0:          # MUSIK STOPP silenced the player already: the mixer follows at once
                    v.last_vol = 0.0
                    self.player.set_volume(v.id, 0.0)
                    if not v.paused:
                        v.paused = True
                        self.player.pause(v.id, True)
            elif v.fade is not None:
                v.deadline = min(v.deadline or 1e18, now + fade_ms / 1000)
        return n

    def resume_held(self, fade_in_ms: int = 1000) -> int:
        """MUSIK START: the held songs go on from where they stopped, fading in."""
        now, n = self.clock(), 0
        for v in self.voices:
            if v.held:
                v.held, v.resume_at, v.resume_ms = False, now, float(max(0, fade_in_ms))
                n += 1
        return n

    def set_user_pause(self, on: bool) -> bool:
        """Pause or resume the music layer for the operator (not MUSIK STOPP, which wins). False when no song plays."""
        if not any(v.layer == "music" and v.fade is None and not v.held for v in self.voices):
            self.user_paused = False
            return False
        self.user_paused = on
        self._bed(self.clock())
        return True

    def drop_held(self) -> int:
        n = 0
        for v in [v for v in self.voices if v.held]:
            self._end(v, natural=False)
            n += 1
        return n

    def _hold_done(self, v: Voice, now: float) -> bool:
        return v.held and now - v.hold_at >= v.hold_ms / 1000

    def stop_all(self, fade_ms: int = 300) -> int:
        return self.stop_layer(None, fade_ms)

    def _end(self, voice: Voice, natural: bool) -> None:
        if voice in self.voices:
            self.voices.remove(voice)
        self.player.stop(voice.id)
        if natural and self.on_end:
            self.on_end(voice)

    # ---- the clock -------------------------------------------------------
    def _bed(self, now: float) -> None:
        """Effects pause or duck the music; the music comes back when the effect has ended."""
        active = [v for v in self.voices if v.layer == "effects" and v.fade is None]
        pause = any(v.track.music_bed == "pause" for v in active)
        duck = any(v.track.music_bed == "duck" for v in active)
        for v in self.voices:
            want = pause or self._hold_done(v, now) or self.user_paused
            if v.layer == "music" and v.paused != want:
                v.paused = want
                self.player.pause(v.id, want)
        target = self.duck_level if duck else 1.0
        dt = 0.0 if self._duck_at is None else max(0.0, now - self._duck_at)
        self._duck_at = now
        if target < self._duck:
            self._duck = max(target, self._duck - dt / DUCK_ATTACK_S * (1 - self.duck_level))
        elif target > self._duck:
            self._duck = min(target, self._duck + dt / DUCK_RELEASE_S * (1 - self.duck_level))

    def _gain(self, voice: Voice, now: float) -> float:
        t = voice.track
        g = t.gain * self.master
        if voice.layer == "music":
            g *= self.music_volume * self._duck
        fade_in = max(t.fade_in_ms, voice.fade_in_ms)
        if voice.fade_in_hold is not None:
            g *= voice.fade_in_hold
        elif fade_in > 0:
            g *= _clamp((now - voice.t0) * 1000 / fade_in)
        if voice.held:
            g *= _clamp(1 - (now - voice.hold_at) * 1000 / voice.hold_ms) if voice.hold_ms > 0 else 0.0
        elif voice.resume_at is not None:
            r = _clamp((now - voice.resume_at) * 1000 / voice.resume_ms) if voice.resume_ms > 0 else 1.0
            g *= r
            if r >= 1.0:
                voice.resume_at = None
        if voice.fade is not None:
            g *= _clamp(1 - (now - voice.fade[0]) * 1000 / voice.fade[1])
        elif t.fade_out_ms > 0 and not t.loop and voice.pos.pos_ms is not None:
            dur = t.end_ms if t.end_ms is not None else voice.pos.dur_ms
            if dur is not None:
                g *= _clamp((dur - voice.pos.pos_ms) / t.fade_out_ms)
        return _clamp(g)

    def tick(self) -> None:
        now = self.clock()
        for v in list(self.voices):
            v.pos = self.player.poll(v.id)
            if v.pos.ended:
                self._end(v, natural=v.fade is None)
                continue
            if v.fade is not None and (now - v.fade[0] >= v.fade[1] / 1000 or (v.deadline and now >= v.deadline)):
                self._end(v, natural=False)
        self._bed(now)
        for v in self.voices:
            g = self._gain(v, now)
            if abs(g - v.last_vol) >= 0.005 or (g != v.last_vol and g in (0.0, 1.0)):
                v.last_vol = g
                self.player.set_volume(v.id, g)

    def busy(self) -> bool:
        """Whether the ticker has work: a song that is held (silent and paused) needs none."""
        now = self.clock()
        return any(not self._hold_done(v, now) for v in self.voices) or self._duck < 1.0

    # ---- state -----------------------------------------------------------
    def _view(self, v: Voice) -> dict:
        t = v.track
        pos = None if v.pos.pos_ms is None else max(0, v.pos.pos_ms - t.start_ms)
        end = t.end_ms if t.end_ms is not None else v.pos.dur_ms
        out = {"tile_id": t.tile_id, "name": t.name, "artist": t.artist, "sound_id": t.sound_id, "cover": t.cover, "pos_ms": pos, "dur_ms": None if end is None else max(0, end - t.start_ms)}
        if v.origin == "preview":
            out["preview"] = True
        return out

    def snapshot(self) -> dict:
        music = [v for v in self.voices if v.layer == "music" and v.fade is None]
        # paused: the song stands (the operator's pause, or an effect with bed "pause"); user_paused: only the
        # operator's pause (the transport button follows this one: an effect never flips it)
        if music and music[-1].held:      # MUSIK STOPP: not playing, but the track and position are kept for MUSIK START
            m = {"playing": False, "paused": True, "held": True, "user_paused": False, **self._view(music[-1])}
        elif music:
            m = {"playing": True, "paused": music[-1].paused, "held": False, "user_paused": self.user_paused,
                 **self._view(music[-1])}
        else:
            m = {"playing": False, "paused": False, "held": False, "user_paused": False, "tile_id": None, "name": None, "artist": "", "sound_id": "", "cover": "",
                 "pos_ms": None, "dur_ms": None}
        return {"music": m, "effects": [self._view(v) for v in self.voices if v.layer == "effects"],
                "volume": {"master": round(self.master, 3), "music": round(self.music_volume, 3)}}

    def close(self) -> None:
        for v in list(self.voices):
            self._end(v, natural=False)
        self.player.close()
