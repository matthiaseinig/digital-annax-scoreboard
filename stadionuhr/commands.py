"""Own commands: learned telegram sequences that can be replayed, optionally mapped to a game function."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import protocol
from .recorder import BadRequest, NotFound, Recorder

FUNCTIONS = ("horn", "horn_long", "clock_start", "clock_stop", "period_next",
             "score_home_plus", "score_guest_plus", "custom")
DEFAULT_SPACING_MS = 50
MAX_SPACING_MS = 5000


def _normalize_frames(frames: Any) -> list[str]:
    if not isinstance(frames, list) or not frames:
        raise BadRequest("frames must be a non-empty list of hex strings")
    out = []
    for f in frames:
        try:
            raw = protocol.parse_hex(str(f))
        except protocol.ProtocolError as e:
            raise BadRequest(str(e)) from e
        if not raw:
            raise BadRequest("empty frame")
        out.append(raw.hex(" "))
    return out


class CommandStore:
    def __init__(self, data_dir: str | Path, engine: Any = None):
        self.path = Path(data_dir) / "commands.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = engine
        self._lock = threading.RLock()
        self._items: list[dict] = []
        if self.path.exists():
            try:
                self._items = json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError:
                self._items = []

    def _save(self) -> None:
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._items, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def list(self) -> list[dict]:
        with self._lock:
            return json.loads(json.dumps(self._items))

    def get(self, cid: str) -> dict:
        with self._lock:
            for c in self._items:
                if c["id"] == cid:
                    return dict(c)
        raise NotFound(f"unknown command {cid}")

    def upsert(self, body: dict) -> dict:
        name = str(body.get("name") or "").strip()
        if not name:
            raise BadRequest("name required")
        line = body.get("line") or "xp"
        if self.engine is not None and line not in self.engine.lines:
            raise BadRequest(f"no line {line!r} configured")
        spacing = body.get("spacing_ms", DEFAULT_SPACING_MS)
        if not isinstance(spacing, int) or isinstance(spacing, bool) or not 0 <= spacing <= MAX_SPACING_MS:
            raise BadRequest(f"spacing_ms must be 0 to {MAX_SPACING_MS}")
        function = body.get("function")
        if function is not None and function not in FUNCTIONS:
            raise BadRequest(f"function must be null or one of {', '.join(FUNCTIONS)}")
        cmd = {"id": body.get("id") or uuid.uuid4().hex[:8], "name": name, "line": line,
               "frames": _normalize_frames(body.get("frames")), "spacing_ms": spacing, "function": function}
        with self._lock:
            for i, c in enumerate(self._items):
                if c["id"] == cmd["id"]:
                    self._items[i] = cmd
                    break
            else:
                self._items.append(cmd)
            if function and function != "custom":  # one command per function
                for c in self._items:
                    if c["id"] != cmd["id"] and c.get("function") == function:
                        c["function"] = None
            self._save()
        return dict(cmd)

    def delete(self, cid: str) -> None:
        with self._lock:
            n = len(self._items)
            self._items = [c for c in self._items if c["id"] != cid]
            if len(self._items) == n:
                raise NotFound(f"unknown command {cid}")
            self._save()

    def from_step(self, recorder: Recorder, sid: str, step: str, name: str) -> dict:
        session = recorder.get(sid)
        frames: list[str] = []
        prev = None
        for fr in recorder.step_frames(sid, step):
            if fr.get("dir") != "rx":
                continue
            raw = protocol.strip_idle(bytes.fromhex(fr["hex"].replace(" ", "")))
            if not raw or raw == prev:
                continue
            prev = raw
            frames.append(raw.hex(" "))
        if not frames:
            raise BadRequest("the step has no recorded frames")
        return self.upsert({"name": name, "line": session["line"], "frames": frames,
                            "spacing_ms": DEFAULT_SPACING_MS, "function": None})

    def send(self, cid: str) -> int:
        """Send every frame with the command's spacing. Raises PermissionError when TX is off."""
        cmd = self.get(cid)
        if self.engine is None:
            raise RuntimeError("no engine")
        for i, h in enumerate(cmd["frames"]):
            if i:
                time.sleep(cmd["spacing_ms"] / 1000.0)
            self.engine.send(bytes.fromhex(h.replace(" ", "")), line=cmd["line"])
        return len(cmd["frames"])
