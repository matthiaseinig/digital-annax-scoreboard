"""ICS parsing: recurrence, exceptions, overrides, time zones, DST, folding, cancelled events."""
import datetime as dt
import time

import pytest
from eisplan_fakes import SAMPLE

from stadionuhr.eisplan.parse import TZ, FeedError, parse


def day(y, m, d):
    return dt.datetime(y, m, d, tzinfo=TZ)


@pytest.fixture(scope="module")
def events():
    return parse(SAMPLE, day(2026, 10, 15), day(2027, 1, 1))


def titled(events, title):
    return [e for e in events if e.title == title]


def test_weekly_recurrence_with_exdate_and_override(events):
    starts = [e.start.strftime("%m-%d %H:%M") for e in events if e.title.startswith("U13 Training")]
    assert "11-17 17:00" in starts and "12-08 17:00" in starts            # the plain weekly slots
    assert "12-01 17:00" not in starts                                     # EXDATE
    assert "11-24 17:00" not in starts and "11-24 18:30" in starts         # RECURRENCE-ID moved to 18:30
    assert titled(events, "U13 Training (verlegt)")[0].end.strftime("%H:%M") == "19:45"


def test_time_forms_all_become_berlin(events):
    assert titled(events, "Spieltermin: U11 ESVT - Buchloe Spielbeginn: 10:30")[0].start.hour == 9     # UTC 08:00Z + 1
    assert titled(events, "Eislaufschule Gruppe Blau")[0].start.hour == 17                            # London 16:00 + 1
    pub = titled(events, "Publikumslauf")[0]                                                           # floating
    assert (pub.start.hour, pub.start.utcoffset()) == (14, dt.timedelta(hours=1))
    all_day = titled(events, "Schlittschuhnacht")[0]
    assert all_day.all_day and all_day.start == day(2026, 12, 6) and all_day.end == day(2026, 12, 7)


def test_dst_change_keeps_local_wall_time(events):
    early = {e.start.date().isoformat(): e.start for e in titled(events, "Fruehtraining")}
    assert early["2026-10-24"].hour == 8 and early["2026-10-24"].utcoffset() == dt.timedelta(hours=2)
    assert early["2026-10-31"].hour == 8 and early["2026-10-31"].utcoffset() == dt.timedelta(hours=1)
    summer, winter = titled(events, "Nachtlauf Sommerzeit")[0], titled(events, "Nachtlauf Winterzeit")[0]
    assert summer.start.isoformat() == "2026-10-25T00:30:00+02:00"      # 22:30Z on the 24th
    assert winter.start.isoformat() == "2026-10-26T00:30:00+01:00"      # 23:30Z on the 25th


def test_cancelled_dropped_and_folded_title_unfolded(events):
    assert not [e for e in events if e.start.date() == dt.date(2026, 11, 26) and e.start.hour == 17]
    long = [e for e in events if e.title.startswith("Torwarttraining")][0]
    assert "gefaltet wird damit der Parser" in long.title and "\n" not in long.title


def test_escaped_commas_and_missing_end(events):
    assert titled(events, "Spieltermin: U11 Turnier (ESVT,EVBW,Buchloe,Ulm) Spielbeginn: 09:30")
    assert titled(events, "Ohne Ende")[0].end == titled(events, "Ohne Ende")[0].start


def test_window_limits_and_sorting(events):
    small = parse(SAMPLE, day(2026, 11, 28), day(2026, 11, 29))
    assert [e.title.split(":")[0] for e in small] == ["Spieltermin", "Spieltermin"]
    assert small == sorted(small, key=lambda e: (e.start, e.title))
    assert all(e.start < day(2026, 11, 29) and e.end > day(2026, 11, 28) for e in small)


def test_not_a_calendar_never_quotes_the_content():
    with pytest.raises(FeedError) as e:
        parse(b"<html>automated queries SECRETTOKEN</html>", day(2026, 1, 1), day(2026, 2, 1))
    assert "SECRETTOKEN" not in str(e.value)


def test_event_json_roundtrip(events):
    from stadionuhr.eisplan.parse import Event
    for ev in events[:5]:
        assert Event.from_json(ev.to_json()) == ev


# ---- one malformed event never fails the feed; hard limits ----------------------------------------------------------
def with_events(*vevents: str) -> bytes:
    """SAMPLE plus the given VEVENT bodies (lines separated by \\n)."""
    body = "".join("BEGIN:VEVENT\r\n" + v.strip().replace("\n", "\r\n") + "\r\nEND:VEVENT\r\n" for v in vevents)
    return SAMPLE.replace(b"END:VCALENDAR", body.encode() + b"END:VCALENDAR")


BROKEN = {
    "no DTSTART": "UID:bad@x\nSUMMARY:Kaputt",
    "bad UNTIL": "UID:bad@x\nDTSTART:20261102T080000\nRRULE:FREQ=WEEKLY;UNTIL=garbage\nSUMMARY:Kaputt",
    "bad EXDATE": "UID:bad@x\nDTSTART:20261102T080000\nRRULE:FREQ=WEEKLY\nEXDATE:notadate\nSUMMARY:Kaputt",
    "bad DTSTART": "UID:bad@x\nDTSTART:2026XX01T090000\nSUMMARY:Kaputt",
    "bad FREQ": "UID:bad@x\nDTSTART:20261102T080000\nRRULE:FREQ=NOPE\nSUMMARY:Kaputt",
    "bad override": "UID:weekly@example.invalid\nRECURRENCE-ID:notadate\nDTSTART:20261117T170000\nSUMMARY:Kaputt",
}


@pytest.mark.parametrize("name", sorted(BROKEN))
def test_one_malformed_event_is_skipped_not_fatal(name, events):
    from stadionuhr.eisplan.parse import parse_feed
    got = parse_feed(with_events(BROKEN[name]), day(2026, 10, 15), day(2027, 1, 1))
    assert got.skipped == 1 and not [e for e in got.events if e.title == "Kaputt"]
    others = [e for e in events if not e.title.startswith("U13 Training")] if name == "bad override" else events
    assert [e for e in got.events if e in others] == others          # every other event is still there


def test_sub_daily_and_ancient_series_are_skipped_before_expansion():
    from stadionuhr.eisplan.parse import parse_feed
    data = with_events("UID:s@x\nDTSTART:20261102T080000Z\nRRULE:FREQ=SECONDLY\nSUMMARY:Sekunden",
                       "UID:m@x\nDTSTART:20261102T080000Z\nRRULE:FREQ=DAILY;BYMINUTE=0,1,2,3\nSUMMARY:Minuten",
                       "UID:a@x\nDTSTART:00010101T080000Z\nRRULE:FREQ=DAILY\nSUMMARY:Uralt")
    got = parse_feed(data, day(2026, 10, 15), day(2027, 1, 1))
    assert got.skipped == 3 and not [e for e in got.events if e.title in ("Sekunden", "Minuten", "Uralt")]


def test_too_many_events_in_the_window_is_a_feed_error():
    from stadionuhr.eisplan.parse import parse_feed
    data = with_events("UID:d@x\nDTSTART:20261102T080000Z\nDTEND:20261102T081000Z\nRRULE:FREQ=DAILY\nSUMMARY:Taeglich")
    assert len(parse_feed(data, day(2026, 11, 1), day(2027, 1, 1), max_events=200).events) < 200
    with pytest.raises(FeedError, match="too many events"):
        parse_feed(data, day(2026, 11, 1), day(2027, 1, 1), max_events=40)
    many = with_events(*[f"UID:e{i}@x\nDTSTART:20261201T{i % 24:02d}0000Z\nSUMMARY:E{i}" for i in range(120)])
    with pytest.raises(FeedError, match="too many events"):
        parse_feed(many, day(2026, 11, 1), day(2027, 1, 1), max_events=100)


def test_parse_time_limit_is_a_feed_error():
    from stadionuhr.eisplan.parse import parse_feed
    with pytest.raises(FeedError, match="took too long"):
        parse_feed(SAMPLE, day(2026, 10, 15), day(2027, 1, 1), deadline_s=-1)


def test_suffixed_classes_come_through(events):
    assert titled(events, "Spieltermin: U11B ESVT - Buchloe 1b Spielbeginn: 10:15")[0].start.hour == 10
    assert titled(events, "U9A Training")


def test_cached_events_come_back_in_berlin_time_also_across_dst(events):
    from stadionuhr.eisplan.parse import Event
    for ev in titled(events, "Nachtlauf Sommerzeit") + titled(events, "Fruehtraining")[:2]:
        back = Event.from_json(ev.to_json())
        assert back.start.tzinfo is TZ and back.end.tzinfo is TZ and back == ev
        # a wall time three hours later on the DST night must get the winter offset (a fixed offset would keep +02:00)
    night = Event.from_json(titled(events, "Nachtlauf Sommerzeit")[0].to_json())
    assert night.start.replace(hour=3, minute=30).isoformat() == "2026-10-25T03:30:00+01:00"


# ---- rules that never end or never match are refused before expansion (F: INTERVAL=0 hang) -------------------------
@pytest.fixture
def bounded():
    """Fails the test instead of hanging the run: an alarm in the main thread interrupts a runaway expansion."""
    import signal

    def fire(signum, frame):
        raise AssertionError("the parse did not return in time")
    old = signal.signal(signal.SIGALRM, fire)
    signal.setitimer(signal.ITIMER_REAL, 5)
    yield
    signal.setitimer(signal.ITIMER_REAL, 0)
    signal.signal(signal.SIGALRM, old)


REFUSED_RULES = [f"FREQ={f};INTERVAL=0" for f in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")] + [
    "FREQ=WEEKLY;INTERVAL=1001", "FREQ=DAILY;INTERVAL=-1", "FREQ=DAILY;COUNT=10001", "FREQ=DAILY;COUNT=0",
    "FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30", "FREQ=DAILY;BYMONTH=2;BYMONTHDAY=31", "FREQ=DAILY;BYMONTH=4;BYMONTHDAY=31",
    "FREQ=MONTHLY;BYMONTH=4,6,9,11;BYMONTHDAY=31,-31", "FREQ=DAILY;BYMONTHDAY=32", "FREQ=DAILY;BYMONTHDAY=0",
    "FREQ=DAILY;BYYEARDAY=1;BYMONTH=6", "FREQ=DAILY;BYYEARDAY=367", "FREQ=YEARLY;BYWEEKNO=54",
    "FREQ=MONTHLY;BYDAY=MO;BYSETPOS=400", "FREQ=MONTHLY;BYDAY=MO;BYSETPOS=0", "FREQ=DAILY;BYMONTH=13"]


@pytest.mark.parametrize("rule", REFUSED_RULES)
def test_rules_that_never_end_or_never_match_are_skipped_fast(rule, bounded):
    from stadionuhr.eisplan.parse import parse_feed
    data = with_events(f"UID:r@x\nDTSTART:20261102T080000Z\nRRULE:{rule}\nSUMMARY:Regel")
    t0 = time.monotonic()
    got = parse_feed(data, day(2026, 10, 15), day(2027, 1, 1))
    assert got.skipped == 1 and not [e for e in got.events if e.title == "Regel"]
    assert time.monotonic() - t0 < 1.5


@pytest.mark.parametrize("rule, expected", [
    ("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=29", ["2028-02-29"]),          # leap day: every 4 years
    ("FREQ=MONTHLY;BYMONTHDAY=31;BYMONTH=1,4", ["2027-01-31"]),       # Jan 31 exists
    ("FREQ=MONTHLY;BYMONTHDAY=-1", ["2026-12-31", "2027-01-31", "2027-02-28"]),
    ("FREQ=WEEKLY;INTERVAL=1000", ["2026-12-17"]),
    ("FREQ=DAILY;COUNT=10000", ["2026-12-17", "2027-02-28"]),
    ("FREQ=YEARLY;BYYEARDAY=-1;BYMONTH=12", ["2026-12-31", "2027-12-31"])])
def test_unusual_but_valid_rules_are_kept(rule, expected, bounded):
    from stadionuhr.eisplan.parse import parse_feed
    data = with_events(f"UID:r@x\nDTSTART:20261217T080000Z\nRRULE:{rule}\nSUMMARY:Regel")
    got = parse_feed(data, day(2026, 12, 17), day(2028, 3, 2))
    found = {e.start.date().isoformat() for e in got.events if e.title == "Regel"}
    assert got.skipped == 0 and set(expected) <= found, (rule, sorted(found)[:5])


def test_too_many_rdate_or_exdate_entries_skip_the_series():
    from stadionuhr.eisplan.parse import parse_feed
    dates = ",".join(f"2026{m:02d}{d:02d}T080000Z" for m in range(1, 13) for d in range(1, 29))     # 336 per line
    many = "\n".join(f"RDATE:{dates}" for _ in range(3))                                              # 1008
    ok = "\n".join(f"EXDATE:{dates}" for _ in range(2))                                               # 672
    data = with_events(f"UID:rd@x\nDTSTART:20261102T080000Z\n{many}\nSUMMARY:Viele",
                       f"UID:ex@x\nDTSTART:20261102T080000Z\nRRULE:FREQ=DAILY;COUNT=60\n{ok}\nSUMMARY:Genug")
    got = parse_feed(data, day(2026, 10, 15), day(2027, 1, 1))
    assert got.skipped == 1 and not [e for e in got.events if e.title == "Viele"]
    assert [e for e in got.events if e.title == "Genug"]


def test_too_many_series_is_a_feed_error(monkeypatch):
    from stadionuhr.eisplan import parse as parse_mod
    monkeypatch.setattr(parse_mod, "MAX_SERIES", 50)
    many = with_events(*[f"UID:s{i}@x\nDTSTART:20261201T080000Z\nSUMMARY:S{i}" for i in range(60)])
    with pytest.raises(FeedError, match="too many events in the feed"):
        parse_mod.parse_feed(many, day(2026, 11, 1), day(2027, 1, 1))


def test_a_broken_override_drops_only_itself(events, bounded):
    from stadionuhr.eisplan.parse import parse_feed
    broken = ("UID:weekly@example.invalid\nRECURRENCE-ID:notadate\nDTSTART:20261208T190000\nSUMMARY:Kaputt",
              "UID:weekly@example.invalid\nRECURRENCE-ID;TZID=Europe/Berlin:20261215T170000\nDTSTART:2026XX15T190000"
              "\nSUMMARY:Kaputt",
              "UID:weekly@example.invalid\nRECURRENCE-ID;TZID=Europe/Berlin:20261222T170000\nDTSTART:20261222T190000"
              "\nRRULE:FREQ=DAILY;INTERVAL=0\nSUMMARY:Kaputt")
    got = parse_feed(with_events(*broken), day(2026, 10, 15), day(2027, 1, 1))
    assert got.skipped == 3 and not [e for e in got.events if e.title == "Kaputt"]
    assert got.events == events                     # the master series, its EXDATE and its good override all stay


def test_a_broken_master_still_drops_its_series_once(bounded):
    from stadionuhr.eisplan.parse import parse_feed
    data = with_events("UID:m@x\nDTSTART:20261102T080000Z\nRRULE:FREQ=DAILY;INTERVAL=0\nSUMMARY:Serie",
                       "UID:m@x\nRECURRENCE-ID:20261103T080000Z\nDTSTART:20261103T090000Z\nSUMMARY:Serie verlegt")
    got = parse_feed(data, day(2026, 10, 15), day(2027, 1, 1))
    assert got.skipped == 1 and not [e for e in got.events if e.title.startswith("Serie")]


def test_a_guard_that_fires_skips_only_that_series():
    from stadionuhr.eisplan.parse import parse_feed
    calls = []

    class Guard:
        def __enter__(self):
            calls.append(1)
            if len(calls) == 1:
                raise TimeoutError("series too slow")

        def __exit__(self, *a):
            return False
    got = parse_feed(SAMPLE, day(2026, 10, 15), day(2027, 1, 1), guard=Guard)
    full = parse_feed(SAMPLE, day(2026, 10, 15), day(2027, 1, 1))
    assert got.skipped == full.skipped + 1 and 0 < len(got.events) < len(full.events)


# ---- review round: broken overrides must never escape the per-series handling -----------------------------------
MASTER = "UID:m@x\nDTSTART:20261130T080000Z\nRRULE:FREQ=DAILY;COUNT=3\nSUMMARY:Serie"


@pytest.mark.parametrize("extra", ["EXDATE:zz", "RDATE:zz"])
@pytest.mark.parametrize("with_master", [True, False])
def test_broken_override_dates_never_escape(extra, with_master, bounded):
    from stadionuhr.eisplan.parse import parse_feed
    good = "UID:g@x\nDTSTART:20261201T100000Z\nSUMMARY:Gut"
    override = f"UID:m@x\nRECURRENCE-ID:20261129T080000Z\nDTSTART:20261129T090000Z\n{extra}\nSUMMARY:Serie verlegt"
    vevents = [good, MASTER, override] if with_master else [good, override]
    got = parse_feed(with_events(*vevents), day(2026, 10, 15), day(2027, 1, 1))
    assert [e for e in got.events if e.title == "Gut"] and not [e for e in got.events if e.title == "Serie verlegt"]
    assert bool([e for e in got.events if e.title == "Serie"]) == with_master
    assert got.skipped == 1


def test_a_deadline_with_one_series_parsed_returns_a_truncated_result():
    from stadionuhr.eisplan.parse import parse_feed
    import time as _t

    calls = []

    class SlowGuard:                    # the second series is entered after the deadline
        def __enter__(self):
            calls.append(1)
            if len(calls) == 2:
                _t.sleep(0.3)

        def __exit__(self, *a):
            return False
    data = with_events("UID:a@x\nDTSTART:20261201T100000Z\nSUMMARY:A", "UID:b@x\nDTSTART:20261202T100000Z\nSUMMARY:B")
    got = parse_feed(data, day(2026, 10, 15), day(2027, 1, 1), deadline_s=0.2, guard=SlowGuard)
    assert got.truncated and got.events
    assert not parse_feed(SAMPLE, day(2026, 10, 15), day(2027, 1, 1)).truncated
