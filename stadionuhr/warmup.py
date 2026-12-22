"""The time before a game from the Eisplan (docs/SPEC.md 4.11, issue #420), as pure functions of a plan and the wall clock.

A plan is three instants (epoch seconds): the warm-up countdown opens (30 minutes before the planned start), it ends with the
horn (15 minutes before), and the planned start itself. What the board and the panel show follows from the plan and the time
of day alone: nothing counts here, so a restart, midnight, a stall or a corrected system clock needs no case of its own.

Phases: ``before`` (the board shows the time of day), ``warmup`` (the board counts down to the horn), ``start`` (the panel
counts down to the planned start; the board shows the time of day and, from START_SHOWN_S before it on, the game's starting time), ``over`` (the planned start has passed: the panel
stays on 0:00, the board as before) until the game begins or never did (``expired``). Without a trusted time of day there is no phase (None) and nothing happens by itself.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace

OPENS_BEFORE_S = 30 * 60       # the warm-up countdown starts this long before the planned start
HORN_BEFORE_S = 15 * 60        # ... and ends, with the horn, this long before it
HORN_LATE_S = 2.0              # a horn more than this late (a stall) is dropped: a late horn is worse than none
START_SHOWN_S = 60             # from so long before the planned start on the board shows the game's starting time (engine.py)
NEVER_BEGAN_S = 60 * 60        # so long after the planned start a game that has not begun is none any more (expired)
LAST_INSTANT = 4e9             # (the year 2096) a later instant in a save is damage
RUNNING = ("warmup", "start")  # a countdown runs


@dataclass(frozen=True)
class Plan:
    opens: float
    horn: float
    start: float
    entry_horn: float | None = None     # the horn as the entry planned it, once a new time moved it (None: not moved)


def plan(start: float) -> Plan:
    return Plan(start - OPENS_BEFORE_S, start - HORN_BEFORE_S, float(start))


def phase(p: Plan, now: float | None) -> str | None:
    if now is None:
        return None
    if now >= p.start:
        return "over"
    if now >= p.horn:
        return "start"
    return "warmup" if now >= p.opens else "before"


def expired(p: Plan, now: float | None) -> bool:
    """The game never began: it blocks nothing any more, the board is as without a game and no restart brings it back."""
    return now is not None and now - p.start >= NEVER_BEGAN_S


def left(p: Plan, now: float | None) -> float:
    """Seconds left of the countdown that runs; 0 while none does."""
    ph = phase(p, now)
    return p.horn - now if ph == "warmup" else p.start - now if ph == "start" else 0.0


def length(p: Plan, ph: str | None) -> float:
    """The whole countdown of the phase: the warm-up, or the time from the horn to the start."""
    return p.horn - p.opens if ph in ("before", "warmup") else p.start - p.horn


def retimed(p: Plan, now: float, seconds: float) -> Plan:
    """A new time typed into the countdown: it goes on from ``seconds``. In the warm-up the horn and the planned start move by
    the same amount (a longer time than 15 minutes keeps the warm-up open); after the horn only the planned start moves, so
    the warm-up never comes back and no second horn sounds. The plan is returned as it is while no countdown was reached."""
    ph = phase(p, now)
    if ph == "warmup":
        horn = now + seconds
        return Plan(min(p.opens, now), horn, p.start + horn - p.horn, p.horn if p.entry_horn is None else p.entry_horn)
    if ph in ("start", "over"):
        return replace(p, start=now + seconds)
    return p


def horn_due(seen: str | None, p: Plan, now: float | None, sounded: Collection[float]) -> bool:
    """The horn at the end of the warm-up: only when the step before still saw the warm-up (so never after a restart or a
    late adoption), not late, and once per instant (``sounded``), also when the system clock is set back."""
    return (seen == "warmup" and phase(p, now) == "start" and now - p.horn <= HORN_LATE_S and p.horn not in sounded)


def sounded(p: Plan) -> tuple[float, ...]:
    """The horn of ``p`` sounded: the instants that need none any more. Also the one its entry planned: taken over again, the
    same entry does not sound a second one."""
    return (p.horn,) if p.entry_horn is None else (p.entry_horn, p.horn)


def to_dict(p: Plan | None) -> dict | None:
    if p is None:
        return None
    return {"opens": p.opens, "horn": p.horn, "start": p.start, **({} if p.entry_horn is None else {"entry_horn": p.entry_horn})}


def instant(x: object) -> bool:
    """An instant from a save that a date can hold (a bool, NaN or a number out of range is none)."""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and 0 < x < LAST_INSTANT


def from_dict(d: object) -> Plan | None:
    """From a save; anything but three ordered, finite instants is no plan."""
    if not isinstance(d, Mapping):
        return None
    v = [d.get(k) for k in ("opens", "horn", "start")]
    if not all(map(instant, v)) or not v[0] <= v[1] <= v[2]:
        return None
    e = d.get("entry_horn")
    return Plan(*map(float, v), float(e) if instant(e) else None)
