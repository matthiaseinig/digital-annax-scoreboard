"""Journal entry ids: ``suj_`` plus a ULID (26 Crockford base32 characters: 48 bit milliseconds, 80 bit random).

TODO(#16, P1 journal): the local journal of an earlier change (stadionuhr/journal.py) owns entry ids; once it lands, the relay
takes its ids (HoRelay.enqueue(entry_id=...)) and this helper goes.
"""

from __future__ import annotations

import os
import time
from typing import Callable

from .protocol import CROCKFORD


def new_entry_id(now_ms: int | None = None, randbytes: Callable[[int], bytes] = os.urandom) -> str:
    ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if not 0 <= ms < 2 ** 48:
        raise ValueError("ULID time out of range")
    value = (ms << 80) | int.from_bytes(randbytes(10), "big")
    chars = []
    for _ in range(26):
        chars.append(CROCKFORD[value & 31])
        value >>= 5
    return "suj_" + "".join(reversed(chars))
