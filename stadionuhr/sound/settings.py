"""The sound process keeps its settings in its own file, ``sound-settings.json`` (docs/SOUND.md, "Isolation").

The server process writes ``config.json`` (PIN, devices, presets) from its own in-memory copy; a second process
writing the same file would lose one side's changes. So the sound process owns a separate file with the same shape as
the old ``config.json`` key (``{"sound": {...}}``). On first start it takes over what ``config.json`` held under
``sound`` (read only; config.json is never written from here). Same interface as Config.get/update.
"""

from __future__ import annotations

import copy
import json
import logging
import threading
from pathlib import Path
from typing import Any, Callable

from ..config import atomic_write_json

log = logging.getLogger(__name__)

FILE = "sound-settings.json"


class SoundSettings:
    def __init__(self, data_dir: str | Path):
        self.dir = Path(data_dir)
        self.path = self.dir / FILE
        self._mu = threading.Lock()          # the in-memory dict only (never held across a file write)
        self._write_mu = threading.Lock()    # one file write at a time
        self._gen = self._written = 0
        self._data: dict = {}
        raw = self._read(self.path)
        if raw is None:
            legacy = self._read(self.dir / "config.json")
            sound = legacy.get("sound") if isinstance(legacy, dict) else None
            raw = {"sound": sound} if isinstance(sound, dict) else {}
        self._data = raw if isinstance(raw, dict) else {}

    @staticmethod
    def _read(path: Path) -> Any:
        try:
            return json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, RecursionError) as e:
            log.warning("sound: %s not readable (%s), defaults used", path.name, e)
            return {}

    def get(self, key: str, default: Any = None) -> Any:
        with self._mu:
            return copy.deepcopy(self._data.get(key, default))

    def update(self, key: str, fn: Callable[[Any], Any], default: Any = None) -> Any:
        """Apply ``fn`` and write the file (fsync, rename). The new value holds in memory at once, also for readers
        while a slow write runs, and even if the write fails (the caller reports the OSError)."""
        with self._mu:
            value = fn(copy.deepcopy(self._data.get(key, default)))
            self._data[key] = value
            self._gen += 1
            gen = self._gen
        with self._write_mu:
            with self._mu:
                if self._written >= gen:      # a later write already carried this change
                    return copy.deepcopy(value)
                snapshot, at = copy.deepcopy(self._data), self._gen
            atomic_write_json(self.path, snapshot)
            self._written = at
        return copy.deepcopy(value)
