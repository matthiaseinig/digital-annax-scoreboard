"""The parse runs in a child process with a hard wall-clock kill and (on Linux) a memory limit: whatever the feed holds,
the server process never hangs and never grows. Misbehaving children are injected with ``child_code``."""
import datetime as dt
import os
import threading
import time

import pytest
from eisplan_fakes import SAMPLE

from stadionuhr.eisplan import child as child_mod
from stadionuhr.eisplan import isolate as isolate_mod
from stadionuhr.eisplan.isolate import CRASHED, FAILED, ParseRunner
from stadionuhr.eisplan.parse import TZ, FeedError, parse_feed

START, END = dt.datetime(2026, 10, 15, tzinfo=TZ), dt.datetime(2027, 1, 1, tzinfo=TZ)
LIMITS = "import sys\nfrom stadionuhr.eisplan.child import limit\nlimit(float(sys.argv[2]), int(sys.argv[3]))\n"
BOOT = "import sys\nsys.path.insert(0, sys.argv[1])\n"


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:                        # a zombie still answers kill(0): it is gone once it is reaped
        return os.waitpid(pid, os.WNOHANG) == (0, 0)
    except ChildProcessError:
        return False


def with_rule(rule):
    v = f"BEGIN:VEVENT\r\nUID:r@x\r\nDTSTART:20261102T080000Z\r\nRRULE:{rule}\r\nSUMMARY:Regel\r\nEND:VEVENT\r\n"
    return SAMPLE.replace(b"END:VCALENDAR", v.encode() + b"END:VCALENDAR")


def test_the_child_gives_the_same_answer_as_the_parser():
    got = ParseRunner().parse(SAMPLE, START, END)
    assert got == parse_feed(SAMPLE, START, END)
    assert all(e.start.tzinfo is TZ for e in got.events)


def test_feed_errors_from_the_child_keep_their_short_text():
    with pytest.raises(FeedError) as e:
        ParseRunner().parse(b"<html>automated queries SECRETTOKEN</html>", START, END)
    assert "not a calendar" in str(e.value) and "SECRETTOKEN" not in str(e.value)


@pytest.mark.parametrize("rule", ["FREQ=WEEKLY;INTERVAL=0", "FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30"])
def test_runaway_rules_through_the_child_are_skipped(rule):
    t0 = time.monotonic()
    got = ParseRunner().parse(with_rule(rule), START, END)
    assert got.skipped == 1 and time.monotonic() - t0 < 10


def test_a_never_matching_rule_the_checks_miss_is_cut_off_per_series():
    # BYYEARDAY 1 is never the 15th of a month: the expansion loops to the year 9999 without yielding
    t0 = time.monotonic()
    got = ParseRunner(series_s=0.3).parse(with_rule("FREQ=DAILY;BYYEARDAY=1;BYMONTHDAY=15"), START, END)
    assert got.skipped == 1 and not [e for e in got.events if e.title == "Regel"]
    assert len(got.events) == len(parse_feed(SAMPLE, START, END).events)
    assert time.monotonic() - t0 < 1.8


def test_a_child_that_sleeps_forever_is_killed_within_the_limit():
    runner = ParseRunner(wall_s=1.0, child_code=BOOT + LIMITS + "import time\ntime.sleep(120)\n")
    t0 = time.monotonic()
    with pytest.raises(FeedError) as e:
        runner.parse(SAMPLE, START, END)
    assert str(e.value) == FAILED and time.monotonic() - t0 < 3
    assert not runner._procs and not alive(runner.last_pid)


def test_a_child_that_allocates_forever_is_stopped():
    # on Linux the address-space limit ends it with a MemoryError, elsewhere the wall-clock kill (10 MB per 50 ms)
    hog = "import time\nhog = []\nwhile True:\n    hog.append(bytearray(10 << 20))\n    time.sleep(0.05)\n"
    code = BOOT + LIMITS + hog
    runner = ParseRunner(wall_s=1.5, mem_bytes=128 << 20, child_code=code)
    t0 = time.monotonic()
    with pytest.raises(FeedError) as e:
        runner.parse(SAMPLE, START, END)
    assert str(e.value) in (FAILED, CRASHED) and time.monotonic() - t0 < 4 and not alive(runner.last_pid)


@pytest.mark.parametrize("code", ["sys.stdout.write('not json')",
                                  "sys.stdout.write('{\"ok\": true, \"events\": [{\"title\": 1}], \"skipped\": 0}')",
                                  "sys.stdout.write('{\"ok\": true, \"events\": [], \"skipped\": -1}')",
                                  "sys.stdout.write('{\"ok\": false, \"error\": \"line\\\\nbreak https://x/SECRET\"}')"])
def test_a_broken_answer_is_the_fixed_error(code):
    with pytest.raises(FeedError) as e:
        ParseRunner(child_code=BOOT + "import sys\nsys.stdin.buffer.read()\n" + code + "\n").parse(SAMPLE, START, END)
    assert str(e.value) == FAILED


def test_the_child_gets_the_bytes_only(monkeypatch):
    monkeypatch.setenv("EISPLAN_TEST_SECRET", "https://calendar.example.invalid/private-SECRETTOKEN/basic.ics")
    code = BOOT + ("import json, os, sys\ndata = sys.stdin.buffer.read()\n"
                   "leak = ('EISPLAN_TEST_SECRET' in os.environ) + 2 * any('SECRET' in a for a in sys.argv)\n"
                   "leak += 4 * (data != b'BEGIN:VCALENDAR')\n"
                   "extra = set(os.environ) - {'LC_CTYPE', '__CF_USER_TEXT_ENCODING'}\n"   # set by Python / macOS
                   "sys.stdout.write(json.dumps({'ok': True, 'events': [], 'skipped': leak + 8 * len(extra)}))\n")
    assert ParseRunner(child_code=code).parse(b"BEGIN:VCALENDAR", START, END).skipped == 0


def test_close_kills_a_running_child_and_refuses_new_ones():
    runner = ParseRunner(wall_s=60, child_code=BOOT + "import time\ntime.sleep(120)\n")
    errors = []

    def work():
        try:
            runner.parse(SAMPLE, START, END)
        except FeedError as e:
            errors.append(str(e))
    t = threading.Thread(target=work)
    t.start()
    deadline = time.monotonic() + 5
    while not runner._procs and time.monotonic() < deadline:
        time.sleep(0.01)
    pid = runner.last_pid
    t0 = time.monotonic()
    runner.close()
    t.join(5)
    assert not t.is_alive() and time.monotonic() - t0 < 2 and errors == [FAILED] and not alive(pid)
    with pytest.raises(FeedError):
        runner.parse(SAMPLE, START, END)


def test_limits_set_cpu_and_core_everywhere_and_memory_on_linux(monkeypatch):
    calls = {}
    monkeypatch.setattr(child_mod.resource, "setrlimit", lambda which, v: calls.__setitem__(which, v))
    monkeypatch.setattr(child_mod.resource, "getrlimit", lambda which: (child_mod.resource.RLIM_INFINITY,) * 2)
    monkeypatch.setattr(child_mod.sys, "platform", "linux")
    child_mod.limit(30.0, 256 << 20)
    r = child_mod.resource
    assert calls[r.RLIMIT_AS] == (256 << 20, 256 << 20) and calls[r.RLIMIT_CORE] == (0, 0)
    assert calls[r.RLIMIT_CPU][0] == 31
    calls.clear()
    monkeypatch.setattr(child_mod.sys, "platform", "darwin")
    child_mod.limit(30.0, 256 << 20)
    assert r.RLIMIT_AS not in calls and r.RLIMIT_CPU in calls


@pytest.mark.parametrize("code", ["sys.exit(3)", "import os\nos.kill(os.getpid(), 9)",
                                  "raise RuntimeError('SECRETTOKEN')"])
def test_a_child_that_crashes_or_exits_non_zero_has_its_own_fixed_text(code):
    with pytest.raises(FeedError) as e:
        ParseRunner(child_code=BOOT + "import sys\nsys.stdin.buffer.read()\n" + code + "\n").parse(SAMPLE, START, END)
    assert str(e.value) == CRASHED == "the feed reader failed to start" and CRASHED != FAILED


def test_output_above_the_cap_kills_the_child_at_once(monkeypatch):
    monkeypatch.setattr(isolate_mod, "OUTPUT_MAX", 1000)
    code = BOOT + ("import sys, time\nsys.stdin.buffer.read()\nsys.stdout.buffer.write(b'x' * 5000)\n"
                   "sys.stdout.buffer.flush()\ntime.sleep(120)\n")
    runner = ParseRunner(wall_s=20, child_code=code)
    t0 = time.monotonic()
    with pytest.raises(FeedError) as e:
        runner.parse(SAMPLE, START, END)
    assert str(e.value) == FAILED and time.monotonic() - t0 < 5 and not alive(runner.last_pid)


def test_an_endless_output_is_cut_at_the_cap(monkeypatch):
    monkeypatch.setattr(isolate_mod, "OUTPUT_MAX", 100_000)
    code = BOOT + "import sys\nsys.stdin.buffer.read()\nwhile True:\n    sys.stdout.buffer.write(b'x' * 65536)\n"
    runner = ParseRunner(wall_s=20, child_code=code)
    t0 = time.monotonic()
    with pytest.raises(FeedError) as e:
        runner.parse(SAMPLE, START, END)
    assert str(e.value) == FAILED and time.monotonic() - t0 < 5 and not alive(runner.last_pid)


def test_a_truncated_flag_comes_through_the_child():
    code = BOOT + ("import json, sys\nsys.stdin.buffer.read()\n"
                   "sys.stdout.write(json.dumps({'ok': True, 'events': [], 'skipped': 0, 'truncated': True}))\n")
    assert ParseRunner(child_code=code).parse(SAMPLE, START, END).truncated is True
