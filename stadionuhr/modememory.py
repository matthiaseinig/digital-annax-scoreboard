"""Per-mode memory of the last settings (issue #20, docs/SPEC.md 4.9): every mode remembers the playlist the operator
picked and the master volume, and gets them back when the mode starts again.

Stored in config.json as the section ``mode_memory`` (so a backup carries it, backup.py): ``{mode: {"playlist", "volume", "scene"}}``.
The mode is ``disco`` / ``free`` / ``figure`` / ``training`` while Eisdisco, Freier Lauf, Eiskunstlauf or Training runs, else the key of the game
mode (a preset key). A restore only preselects: it sets the master volume and tells the panel which playlist to show. It
never plays, unlocks or stops anything, so MUSIK STOPP stays as it is and the operator presses play.

The light scene (the label of the scene button the operator last switched on) is remembered and only offered: the panel
shows one tap "Licht wie letztes Mal" on the mode's page, the server never presses it (light automation is opt-in per game,
docs/LIGHTS.md).
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

log = logging.getLogger(__name__)

KINDS = ("disco", "free", "figure", "training")      # the modes that run as Eisdisco mechanism (engine.disco_kind)
KEY_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")
KEY_PATTERN = KEY_RE.pattern
MAX_MODES = 64                           # the built-in modes plus saved custom modes; the oldest-added beyond this are not kept
PLAYLIST_MAX = 64
PLAYLIST_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"          # real list ids: "eisdisco", "pl1a2b3c4d" (sound/service.py)
SCENE_MAX = 40                                       # the length of a scene label (api_light.py SceneEntry)
SCENE_PATTERN = r"^[^\x00-\x1f\x7f]{1,40}$"           # a label, no control characters
VOLUME_SETTLE_S = 2.0                    # a volume drag writes the config once, after the hand rests
RESTORE_TIMEOUT_S = 2.0                  # the sound process answers a volume change at once; never wait longer on a mode start


def mode_key(engine) -> str:
    """The mode that runs now: the Eisdisco kind, else the game mode's key."""
    if engine.disco:
        return engine.disco_kind if engine.disco_kind in KINDS else "disco"
    return engine.board.preset.key


def active_key(engine) -> str | None:
    """The mode that runs now, or None while nothing runs (a game not begun, no Eisdisco kind: the start page). A caller that
    knows better (the panel knows its page) names the mode itself; this is the answer for one that does not."""
    if engine.disco or not engine.board.is_pristine():
        return mode_key(engine)
    return None


class ModeMemory:
    def __init__(self, config, engine, sound=None):
        self.config, self.engine, self.sound = config, engine, sound
        self._lock = threading.Lock()
        self._pending: tuple[str, float] | None = None      # (mode, volume) not written yet
        self._timer: threading.Timer | None = None

    def get(self, key: str | None = None) -> dict:
        """``{"mode", "playlist", "volume", "scene"}`` of ``key`` (default: the running mode); None for what was never set."""
        key = key or mode_key(self.engine)
        rec = (self.config.get("mode_memory", {}) or {}).get(key)
        rec = rec if isinstance(rec, dict) else {}
        return {"mode": key, "playlist": rec.get("playlist"), "volume": rec.get("volume"), "scene": rec.get("scene")}

    def remember(self, playlist: str | None = None, volume: float | None = None, key: str | None = None,
                 scene: str | None = None) -> dict:
        """Store what the operator just set for the running mode (or ``key``); fields left None stay as they were."""
        key = key or mode_key(self.engine)
        if not KEY_RE.fullmatch(key):
            return self.get(key)

        def put(cur: Any) -> dict:
            cur = cur if isinstance(cur, dict) else {}
            rec = dict(cur.get(key) or {})
            if playlist is not None:
                rec["playlist"] = playlist
            if volume is not None:
                rec["volume"] = round(float(volume), 3)
            if scene is not None:
                rec["scene"] = scene
            out = {**cur, key: rec}
            while len(out) > MAX_MODES:               # the first-added entry goes (dict order), never the one just written
                out.pop(next(k for k in out if k != key))
            return out
        self.config.update("mode_memory", put, {})
        return self.get(key)

    def note_volume(self, volume: float, key: str | None) -> None:
        """The master volume was set in mode ``key`` (the slider's own tag, else the mode read before the call; None while
        no mode runs: not saved). Written once the slider rests (``VOLUME_SETTLE_S``), under that mode; a mode change
        writes it at once (``flush``)."""
        if key is None or not KEY_RE.fullmatch(key):
            return
        with self._lock:
            self._pending = (key, float(volume))
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(VOLUME_SETTLE_S, self.flush)
            self._timer.daemon = True
            self._timer.start()

    def flush(self) -> None:
        with self._lock:
            pending, self._pending = self._pending, None
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
        if pending is not None:
            try:
                self.remember(volume=pending[1], key=pending[0])
            except OSError as e:
                log.warning("mode memory: volume of %s not saved (%s)", pending[0], type(e).__name__)

    def restore(self, key: str | None = None) -> dict:
        """A mode starts: put the remembered master volume back. Only the volume is applied here; the playlist and the light
        scene are read by the panel (``get``) and merely offered. No music starts, MUSIK STOPP is not touched. While music
        plays (the old mode's, a warm-up) the volume is left alone: it must not jump under the listeners. Returns ``get(key)``."""
        self.flush()                                  # what the old mode last set is saved before the new one is read
        mem = self.get(key)
        vol = mem["volume"]
        if self.sound is not None and isinstance(vol, (int, float)) and not isinstance(vol, bool) and 0 <= vol <= 1:
            try:
                # "unless playing" is decided inside the sound process against the live player (the cached snapshot lags)
                self.sound.request("volume", {"master": float(vol), "unless_playing": True}, b"", (), RESTORE_TIMEOUT_S)
            except Exception as e:                    # a hung or absent sound process never blocks a mode start
                log.warning("mode memory: volume of %s not restored (%s)", mem["mode"], type(e).__name__)
        return mem
