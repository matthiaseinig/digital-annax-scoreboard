"""The last good window of events as one JSON file (``eisplan-cache.json`` in the data folder), so a restart without
network still shows the plan. The cache holds parsed events (titles), never the feed URL; it is not part of a backup.
Times are written with their offset and read back as Europe/Berlin (parse.Event.from_json)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from ..config import atomic_write_json
from .parse import Event

log = logging.getLogger(__name__)
FILE = "eisplan-cache.json"


@dataclass
class Snapshot:
    events: list[Event] = field(default_factory=list)
    fetched_at: float | None = None       # unix time of the last successful download
    window_from: str | None = None        # ISO dates of the covered window
    window_to: str | None = None
    source: str | None = None             # short hash of the feed URL the data came from
    skipped: int = 0                      # malformed series left out of the last download (parse.Parsed)
    truncated: bool = False               # the parse deadline cut the last download short (parse.Parsed)


class Cache:
    def __init__(self, data_dir: str | Path | None):
        self.path = Path(data_dir) / FILE if data_dir is not None else None

    def load(self) -> Snapshot:
        if self.path is None or not self.path.exists():
            return Snapshot()
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return Snapshot([Event.from_json(e) for e in d["events"]], d.get("fetched_at"), d.get("window_from"),
                            d.get("window_to"), d.get("source"), int(d.get("skipped") or 0), bool(d.get("truncated", False)))
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("eisplan cache unreadable (%s), ignored", type(e).__name__)
            return Snapshot()

    def save(self, snap: Snapshot) -> None:
        if self.path is None:
            return
        try:
            atomic_write_json(self.path, {
                "events": [e.to_json() for e in snap.events], "fetched_at": snap.fetched_at,
                "window_from": snap.window_from, "window_to": snap.window_to, "source": snap.source,
                "skipped": snap.skipped, "truncated": snap.truncated})
        except OSError as e:
            log.warning("eisplan cache not written (%s)", type(e).__name__)

    def clear(self) -> None:
        if self.path is not None:
            try:
                self.path.unlink()
            except OSError:
                pass
