"""ICS bytes to plain events in Europe/Berlin for a date window.

icalendar parses the feed, recurring_ical_events expands RRULE, RDATE, EXDATE and RECURRENCE-ID overrides. UTC (Z),
TZID (Berlin and other zones, with or without VTIMEZONE), floating and all-day times are all converted to Europe/Berlin;
a floating time is taken as Berlin local time. Cancelled events are dropped.

One broken event never fails the feed: the events are expanded per series (one UID with its RECURRENCE-ID overrides),
each on its own small calendar. A series that is malformed (no or broken DTSTART, broken RRULE, EXDATE or RDATE) or
would expand without bound or never match (sub-daily rules, a start before 1900, INTERVAL outside 1 to 1000, COUNT
above 10000, a BYMONTHDAY or BYYEARDAY that none of its BYMONTH can hold, BYSETPOS out of range, more than 1000 RDATE or
EXDATE entries) is left out and counted in ``Parsed.skipped``. A broken RECURRENCE-ID override drops only itself (the
series keeps its regular occurrence), also counted. Occurrences are pulled lazily; more than ``MAX_EVENTS`` in the
window or more than ``MAX_SERIES`` series is a FeedError (the last good plan stays). When ``PARSE_DEADLINE_S`` seconds
of work are used up, the events of the series read so far are returned with ``Parsed.truncated`` set; only when not
even one series was read is it a FeedError.

These checks are the second line. The service runs the whole parse in a child process with a hard kill and a memory
limit (isolate.py, child.py); there ``guard`` also cuts off any single series that takes too long (a rule that never
matches makes the expansion loop without yielding, so the per-occurrence checks below never run).
"""

from __future__ import annotations

import calendar
import contextlib
import datetime as dt
import time
from dataclasses import dataclass, field
from typing import Callable, ContextManager
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events

TZ = ZoneInfo("Europe/Berlin")
DEFAULT_DURATION = dt.timedelta(hours=1)
TITLE_MAX = 200
MAX_EVENTS = 5000              # occurrences in the window; the rink's plan has a few hundred
PARSE_DEADLINE_S = 20.0
MIN_YEAR = 1900                # a series starting earlier would be walked from there on every refresh
SUB_DAILY = frozenset({"SECONDLY", "MINUTELY", "HOURLY"})
DENSE_PARTS = ("BYSECOND", "BYMINUTE", "BYHOUR")
RECURRENCE_PROPS = frozenset({"DTSTART", "DTEND", "DURATION", "RRULE", "RDATE", "EXDATE", "RECURRENCE-ID"})
MAX_INTERVAL = 1000
MAX_COUNT = 10000
MAX_DATES = 1000               # RDATE and EXDATE entries of one series, each
MAX_SERIES = 10000
MONTH_DAYS = {m: (29 if m == 2 else calendar.monthrange(2001, m)[1]) for m in range(1, 13)}   # Feb 29 exists


class FeedError(Exception):
    """The download is not a usable calendar. The message never contains the feed URL."""


class DeadlineExceeded(FeedError):
    """The parse deadline hit (``parse_feed`` turns it into a truncated result once a series has been read)."""


@dataclass(frozen=True)
class Event:
    title: str
    start: dt.datetime          # Europe/Berlin; midnight for all-day events
    end: dt.datetime
    all_day: bool = False

    def to_json(self) -> dict:
        return {"title": self.title, "start": self.start.isoformat(), "end": self.end.isoformat(), "all_day": self.all_day}

    @staticmethod
    def from_json(d: dict) -> "Event":
        # the JSON holds a fixed offset (+01:00): back to Europe/Berlin, so a wall time on the same day (the faceoff)
        # gets the right offset also on a DST night
        return Event(str(d["title"]), _berlin(d["start"]), _berlin(d["end"]), bool(d.get("all_day", False)))


@dataclass(frozen=True)
class Parsed:
    events: list[Event] = field(default_factory=list)
    skipped: int = 0            # series left out because they were malformed or unbounded
    truncated: bool = False     # the parse deadline hit: only the series read so far are in ``events``


def _berlin(text: str) -> dt.datetime:
    value = dt.datetime.fromisoformat(text)
    if value.tzinfo is None:
        raise ValueError("naive time in the cache")
    return value.astimezone(TZ)


def _local(value: dt.date | dt.datetime) -> tuple[dt.datetime, bool]:
    if isinstance(value, dt.datetime):
        return (value.replace(tzinfo=TZ) if value.tzinfo is None else value.astimezone(TZ)), False
    return dt.datetime.combine(value, dt.time(), tzinfo=TZ), True


def _event(comp) -> Event | None:
    if str(comp.get("STATUS", "")).upper() == "CANCELLED":
        return None
    title = " ".join(str(comp.get("SUMMARY", "")).split())[:TITLE_MAX]
    start, all_day = _local(comp.start)
    end_raw = comp.end
    if end_raw is None:
        end = start + (dt.timedelta(days=1) if all_day else DEFAULT_DURATION)
    else:
        end, _ = _local(end_raw)
    if end < start:
        end = start
    return Event(title, start, end, all_day)


def parse(data: bytes, start: dt.datetime, end: dt.datetime) -> list[Event]:
    """Events overlapping [start, end) (aware datetimes), sorted by start. Raises FeedError for a non-calendar."""
    return parse_feed(data, start, end).events


def parse_feed(data: bytes, start: dt.datetime, end: dt.datetime, max_events: int = MAX_EVENTS,
               deadline_s: float = PARSE_DEADLINE_S,
               guard: Callable[[], ContextManager[None]] = contextlib.nullcontext) -> Parsed:
    """Like ``parse``, plus the number of series left out. FeedError: not a calendar, too many events, too slow.
    ``guard()`` wraps the expansion of each series; an exception it raises skips that series only (child.py)."""
    until = time.monotonic() + deadline_s
    try:
        cal = icalendar.Calendar.from_ical(data)
    except Exception as e:      # the parser's messages can quote feed content: only the type is reported
        raise FeedError(f"not a calendar ({type(e).__name__})") from None
    if getattr(cal, "name", None) != "VCALENDAR":
        raise FeedError("not a calendar")
    zones = [c for c in cal.subcomponents if c.name == "VTIMEZONE"]
    series = _series(cal)
    if len(series) > MAX_SERIES:
        raise FeedError("too many events in the feed")
    out: list[Event] = []
    skipped = read = 0
    truncated = False
    for comps in series:
        try:
            _in_time(until)
            comps, dropped = _usable(comps)
            skipped += dropped
            if not comps:
                continue
            with guard():
                found = _expand(cal, zones, comps, start, end, until, max_events - len(out))
        except DeadlineExceeded:
            if not read:
                raise
            truncated = True            # the events of the series read so far are kept
            break
        except FeedError:
            raise
        except Exception:       # this series only; never its text
            skipped += 1
            continue
        read += 1
        out.extend(found)
    return Parsed(sorted(out, key=lambda e: (e.start, e.title)), skipped, truncated)


def _is_override(comp) -> bool:
    return "RECURRENCE-ID" in comp or any(name == "RECURRENCE-ID" for name, *_ in getattr(comp, "errors", ()))


def _usable(comps: list) -> tuple[list, int]:
    """The components of one series that may be expanded, and how many were left out. A broken master (or too many
    RDATE/EXDATE entries in the series) leaves the whole series out (one count); a broken override only itself. No
    exception of a single component escapes: whatever a property access raises counts as broken."""
    masters = [c for c in comps if not _is_override(c)]
    overrides = [c for c in comps if _is_override(c)]
    counts = {name: 0 for name in ("RDATE", "EXDATE")}
    for comp in masters:
        if not _sane(comp) or not _count_dates(comp, counts):
            return [], 1
    good = [c for c in overrides if _sane(c) and _override_ok(c) and _count_dates(c, counts)]
    if any(total > MAX_DATES for total in counts.values()):
        return [], 1
    return masters + good, len(overrides) - len(good)


def _override_ok(comp) -> bool:
    try:
        return comp["RECURRENCE-ID"].dt.year >= MIN_YEAR
    except Exception:
        return False


def _count_dates(comp, counts: dict[str, int]) -> bool:
    """Add the RDATE and EXDATE entries of ``comp`` to ``counts``; False when the component cannot be read."""
    try:
        for name in counts:
            values = comp.get(name)
            for value in (values if isinstance(values, list) else [values] if values is not None else []):
                counts[name] += len(getattr(value, "dts", ()) or ())
        return True
    except Exception:           # icalendar 7 raises BrokenCalendarProperty from property access
        return False


def _in_time(until: float) -> None:
    if time.monotonic() > until:
        raise DeadlineExceeded("the feed took too long to read")


def _series(cal) -> list[list]:
    """The VEVENTs grouped by UID (a recurring event and its overrides belong together), in feed order."""
    groups: dict[object, list] = {}
    for comp in cal.subcomponents:
        if comp.name != "VEVENT":
            continue
        uid = comp.get("UID")
        groups.setdefault(str(uid) if uid is not None else id(comp), []).append(comp)
    return list(groups.values())


def _rules(comp) -> list:
    rules = comp.get("RRULE")
    if rules is None:
        return []
    return rules if isinstance(rules, list) else [rules]


def _sane(comp) -> bool:
    """Checked before any expansion: a start, no broken recurrence property, no rule that expands without bound."""
    try:
        if "DTSTART" not in comp:
            return False
        if any(name in RECURRENCE_PROPS for name, *_ in getattr(comp, "errors", ())):
            return False
        if comp["DTSTART"].dt.year < MIN_YEAR:
            return False
        return all(_rule_ok(rule) for rule in _rules(comp))
    except Exception:
        return False


def _ints(rule, part: str) -> list[int]:
    """The values of a rule part as ints (ValueError for anything else, e.g. a leap month ``5L``)."""
    values = rule.get(part)
    if values is None:
        return []
    return [int(str(v)) for v in (values if isinstance(values, list) else [values])]


def _rule_ok(rule) -> bool:
    """A rule that ends its expansion loop: daily or slower, a sane step and count, and filters that can match."""
    freq = rule.get("FREQ")
    freq = str(freq[0] if isinstance(freq, list) else freq).upper()
    if freq in SUB_DAILY or any(part in rule for part in DENSE_PARTS):
        return False
    interval, count = _ints(rule, "INTERVAL") or [1], _ints(rule, "COUNT")
    if len(interval) != 1 or not 1 <= interval[0] <= MAX_INTERVAL:
        return False
    if count and (len(count) != 1 or not 1 <= count[0] <= MAX_COUNT):
        return False
    months, mdays, ydays = _ints(rule, "BYMONTH"), _ints(rule, "BYMONTHDAY"), _ints(rule, "BYYEARDAY")
    if any(not 1 <= m <= 12 for m in months) or any(d == 0 or abs(d) > 31 for d in mdays):
        return False
    if any(d == 0 or abs(d) > 366 for d in ydays):
        return False
    if any(w == 0 or abs(w) > 53 for w in _ints(rule, "BYWEEKNO")):
        return False
    if any(p == 0 or abs(p) > 366 for p in _ints(rule, "BYSETPOS")):
        return False
    allowed = months or list(range(1, 13))
    if mdays and not any(abs(d) <= MONTH_DAYS[m] for d in mdays for m in allowed):
        return False                    # Feb 30, Apr 31, ...: the loop would run to the year 9999
    if ydays and months and not any(_yearday_month(d, leap) in months for d in ydays for leap in (False, True)):
        return False
    return True


def _yearday_month(day: int, leap: bool) -> int | None:
    """The month of BYYEARDAY ``day`` (negative counts from the end) in a leap or common year."""
    length = 366 if leap else 365
    n = day if day > 0 else length + day + 1
    if not 1 <= n <= length:
        return None
    return (dt.date(2000 if leap else 2001, 1, 1) + dt.timedelta(days=n - 1)).month


def _expand(cal, zones: list, comps: list, start: dt.datetime, end: dt.datetime, until: float,
            room: int) -> list[Event]:
    """One series on its own calendar (the feed's calendar properties and time zones), occurrences pulled lazily."""
    mini = icalendar.Calendar()
    for key, value in cal.items():
        mini[key] = value
    for comp in (*zones, *comps):
        mini.add_component(comp)
    found: list[Event] = []
    for series in recurring_ical_events.of(mini).series:
        for occurrence in series.between(start, end):
            _in_time(until)
            ev = _event(occurrence.as_component(False))
            if ev is None:
                continue
            found.append(ev)
            if len(found) > room:
                raise FeedError("too many events in the window")
    return found
