"""Read and write capture files.

Two formats are supported:

* The hexdump text format from the first session (``captures/*.md``):
  ``20:45:07.840 00000000  4f 60 96 ...    |O`...|``
* JSON Lines written by ``stadionuhr sniff`` / the server:
  ``{"t": 1763667907.84, "dir": "rx", "hex": "4f 60 ..."}`` and
  ``{"t": ..., "mark": "Heim +1"}`` for operator annotations.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

_HEXDUMP = re.compile(r"^(\d\d:\d\d:\d\d\.\d+)\s+[0-9a-f]{4,8}:?\s+([0-9a-f ]+?)\s+\|", re.I)


@dataclass
class Record:
    t: float | str
    data: bytes | None = None
    direction: str = "rx"
    mark: str | None = None
    line: str = "xp"


def read_hexdump(path: str | Path) -> list[Record]:
    out = []
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        m = _HEXDUMP.match(line.strip())
        if m:
            out.append(Record(m.group(1), bytes.fromhex(m.group(2).replace(" ", ""))))
    return out


def read_jsonl(path: str | Path) -> list[Record]:
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        if "mark" in obj:
            out.append(Record(obj["t"], mark=obj["mark"]))
        else:
            out.append(Record(obj["t"], bytes.fromhex(obj["hex"]), obj.get("dir", "rx"), line=obj.get("line", "xp")))
    return out


def read_any(path: str | Path) -> list[Record]:
    p = Path(path)
    return read_jsonl(p) if p.suffix in (".jsonl", ".json") else read_hexdump(p)


class JsonlWriter:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a", encoding="utf-8", buffering=1)

    def frame(self, data: bytes, direction: str = "rx", t: float | None = None, line: str = "xp") -> None:
        rec = {"t": t or time.time(), "line": line, "dir": direction, "hex": data.hex(" ")}
        self._fh.write(json.dumps(rec) + "\n")

    def mark(self, label: str, t: float | None = None) -> None:
        self._fh.write(json.dumps({"t": t or time.time(), "mark": label}) + "\n")

    def close(self) -> None:
        self._fh.close()


def dedupe(records: Iterable[Record]) -> Iterator[Record]:
    """Collapse consecutive identical frames (the controller sends each time telegram twice)."""
    prev = None
    for r in records:
        if r.mark is not None:
            prev = None
            yield r
            continue
        key = (r.line, r.data)
        if key != prev:
            yield r
        prev = key
