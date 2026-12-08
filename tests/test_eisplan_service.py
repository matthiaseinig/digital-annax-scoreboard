"""Fetch limits, refresh rule, cache fallback, backoff and the secret feed address."""
import datetime as dt
import io
import json
import logging
import urllib.error

import pytest
from eisplan_fakes import NOW, SAMPLE, URL, Clock, Feed, refused

from stadionuhr.config import Config
from stadionuhr.eisplan import fetch as fetch_mod
from stadionuhr.eisplan.fetch import FetchError, Fetched, redact, valid_url
from stadionuhr.eisplan.parse import TZ
from stadionuhr.eisplan.service import BACKOFF_MAX_S, REFRESH_S, EisplanService

D = dt.date(2026, 11, 28)


def make(tmp_path, *answers, clock=None, url=URL):
    cfg = Config(tmp_path)
    if url:
        cfg.set("eisplan", {"url": url})
    else:
        cfg.delete("eisplan")
    feed, clock = Feed(*answers), clock or Clock()
    return EisplanService(cfg, tmp_path, fetcher=feed, clock=clock), feed, clock


# ---- fetch ---------------------------------------------------------------------------------------------------------
def test_only_https_addresses():
    assert valid_url(URL)
    for bad in ("http://x.example/a.ics", "ftp://x.example/a", "file:///etc/passwd", "https://", "", None, 5,
                "https://x.example/a b", "https://x.example/" + "a" * 600,
                # IP literals in every spelling (F8): the feed is a public calendar host
                "https://127.0.0.1/a.ics", "https://[::1]/a", "https://10.1.2.3/x", "https://8.8.8.8/x",
                "https://169.254.169.254/latest", "https://2130706433/x", "https://0x7f000001/x", "https://0x7f.1/x",
                "https://[fe80::1%25en0]/x", "https://x.example:99999/a"):
        assert not valid_url(bad), bad
    with pytest.raises(FetchError):
        fetch_mod.fetch("http://x.example/a.ics")


class FakeResp(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(body)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def fake_opener(monkeypatch, result):
    class Opener:
        def open(self, req, timeout=None):
            self.timeout, self.req = timeout, req
            if isinstance(result, BaseException):
                raise result
            return result
    op = Opener()
    monkeypatch.setattr(fetch_mod.urllib.request, "build_opener", lambda *a: op)
    return op


def test_fetch_ok_unconditional_and_limits(monkeypatch):
    op = fake_opener(monkeypatch, FakeResp(b"BEGIN:VCALENDAR", {"ETag": "W/9", "Last-Modified": "x"}))
    got = fetch_mod.fetch(URL, timeout=7)
    assert got == Fetched(b"BEGIN:VCALENDAR") and op.timeout == 7
    assert op.req.get_header("If-none-match") is None and op.req.get_header("If-modified-since") is None
    fake_opener(monkeypatch, FakeResp(b"x" * 200))
    with pytest.raises(FetchError, match="too large"):
        fetch_mod.fetch(URL, max_bytes=100)
    fake_opener(monkeypatch, FakeResp(b"x", {"Content-Length": "999"}))
    with pytest.raises(FetchError, match="too large"):
        fetch_mod.fetch(URL, max_bytes=100)
    fake_opener(monkeypatch, FakeResp(b"x" * 100_000))
    with pytest.raises(FetchError, match="too long"):
        fetch_mod.fetch(URL, deadline_s=-1)


def test_fetch_errors_are_short_and_without_the_address(monkeypatch):
    for exc, text, ref in [
            (urllib.error.HTTPError(URL, 403, f"forbidden {URL}", {}, None), "http 403", True),
            (urllib.error.HTTPError(URL, 500, "x", {}, None), "http 500", False),
            (TimeoutError(f"timed out {URL}"), "timeout", False),
            (urllib.error.URLError(ConnectionRefusedError(URL)), "ConnectionRefusedError", False)]:
        fake_opener(monkeypatch, exc)
        with pytest.raises(FetchError) as e:
            fetch_mod.fetch(URL)
        assert text in e.value.reason and e.value.refused is ref
        assert "SECRETTOKEN" not in e.value.reason and "SECRETTOKEN" not in repr(e.value)
    fake_opener(monkeypatch, urllib.error.HTTPError(URL, 304, "nm", {}, None))
    with pytest.raises(FetchError, match="http 304"):              # never asked for: not a "nothing changed"
        fetch_mod.fetch(URL)


def test_redirect_to_http_is_refused():
    h = fetch_mod._HttpsOnly()
    with pytest.raises(FetchError, match="non-https"):
        h.redirect_request(None, None, 302, "Found", {}, "http://evil.example/x")


def test_redact():
    assert "SECRETTOKEN" not in redact(f"failed for {URL} and /ical/synthetic-id/private-SECRETTOKEN123/basic.ics", URL)
    assert redact("plain", None) == "plain"


# ---- refresh, queries, cache -------------------------------------------------------------------------------------
def test_refresh_fills_the_day_view(tmp_path):
    svc, feed, _ = make(tmp_path)
    assert svc.refresh() is True
    d = svc.day(D)
    assert d["covered"] and not d["stale"]
    assert [e["start"][11:16] for e in d["entries"]] == ["09:00", "12:00"]
    first = d["entries"][0]
    assert first["type"] == "game" and first["mode"] == "DEB_U11_A" and first["faceoff"] == "2026-11-28T10:30:00+01:00"
    assert (first["home"], first["away"]) == ("ESV Türkheim", "EV Buchloe")
    assert svc.day(dt.date(2030, 1, 1))["covered"] is False and svc.day(dt.date(2030, 1, 1))["entries"] == []
    # all-day and multi-day overlap; the moved slot shows on the 24th only at 18:30
    assert svc.day(dt.date(2026, 12, 6))["entries"][0]["type"] == "party"
    assert [e["start"][11:16] for e in svc.day(dt.date(2026, 11, 24))["entries"]] == ["18:30"]
    assert svc.day(dt.date(2026, 12, 1))["entries"] == []                    # EXDATE
    st = svc.status()
    assert st["configured"] and st["error"] is None and st["events"] > 5 and st["window_from"] == "2026-11-22"


def test_start_fetches_at_once_then_every_six_hours(tmp_path):
    svc, feed, clock = make(tmp_path)
    assert svc._due()                          # the display just started
    svc.refresh()
    assert not svc._due()
    clock.t += REFRESH_S - 1
    assert not svc._due()
    clock.t += 2
    assert svc._due()                          # at least 4 times a day
    assert 4 * REFRESH_S <= 86400


def test_failure_keeps_last_good_data_and_backs_off(tmp_path):
    svc, feed, clock = make(tmp_path, SAMPLE, FetchError("timeout"))
    svc.refresh()
    clock.t += REFRESH_S + 1
    assert svc.refresh() is False
    assert svc.status()["error"] == "timeout" and len(svc.day(D)["entries"]) == 2     # still the last good plan
    assert not svc._due()                                                              # backing off 15 minutes
    clock.t += 15 * 60 + 1
    assert svc._due()
    for _ in range(8):                                                                 # doubling, capped at 4 hours
        svc.refresh()
    assert svc._next_try - clock.t == BACKOFF_MAX_S


def test_refusal_waits_hours_not_minutes(tmp_path):
    svc, _, clock = make(tmp_path, refused())
    svc.refresh()
    assert svc._next_try - clock.t == BACKOFF_MAX_S and svc.status()["error"] == "http 403"


def test_html_refusal_page_is_an_error_not_an_empty_plan(tmp_path):
    svc, _, _ = make(tmp_path, SAMPLE, b"<html>Sorry, automated queries</html>")
    svc.refresh()
    svc.refresh()
    assert "not a calendar" in svc.status()["error"] and len(svc.day(D)["entries"]) == 2


def test_unexpected_exception_text_is_never_kept(tmp_path):
    svc, _, _ = make(tmp_path, RuntimeError(f"boom {URL}"))
    assert svc.refresh() is False
    assert svc.status()["error"] == "unexpected error (RuntimeError)"


def test_cache_survives_a_restart_without_network(tmp_path):
    svc, _, _ = make(tmp_path)
    svc.refresh()
    again, feed, _ = make(tmp_path, FetchError("network error (gaierror)"))          # restart, no network
    assert len(again.day(D)["entries"]) == 2 and again.status()["last_fetch"]
    assert again._due() and again.refresh() is False
    assert len(again.day(D)["entries"]) == 2                                          # the plan is still shown
    assert URL not in (tmp_path / "eisplan-cache.json").read_text() and "SECRETTOKEN" not in (
        tmp_path / "eisplan-cache.json").read_text()


def test_cache_of_another_feed_or_damaged_is_ignored(tmp_path):
    svc, _, _ = make(tmp_path)
    svc.refresh()
    other, _, _ = make(tmp_path, url="https://other.example.invalid/x/private-OTHER/basic.ics")
    assert other.day(D)["entries"] == []
    (tmp_path / "eisplan-cache.json").write_text("{ not json")
    assert make(tmp_path)[0].day(D)["entries"] == []


def test_every_download_is_unconditional_and_recomputes_the_window(tmp_path):
    svc, feed, clock = make(tmp_path)
    svc.refresh()
    clock.t = NOW + 2 * 86400                         # two days later the window has moved
    assert svc.refresh() is True
    assert [kw for _, kw in feed.calls] == [{}, {}]  # no validators: the whole window comes from every download
    assert svc.status()["window_from"] == "2026-11-24" and len(svc.day(D)["entries"]) == 2


EMPTY = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"


def test_an_empty_window_is_a_success_not_an_error_loop(tmp_path):
    svc, feed, clock = make(tmp_path, EMPTY)
    assert svc.refresh() is True
    clock.t += REFRESH_S + 1
    assert svc.refresh() is True and svc.status()["error"] is None and svc.status()["events"] == 0
    assert svc._next_try == 0.0 and not svc._due()


def test_malformed_events_are_counted_not_fatal(tmp_path):
    broken = SAMPLE.replace(b"END:VCALENDAR", b"BEGIN:VEVENT\r\nUID:bad@x\r\nSUMMARY:Kaputt\r\nEND:VEVENT\r\n"
                                              b"END:VCALENDAR")
    svc, _, _ = make(tmp_path, broken)
    assert svc.refresh() is True
    assert svc.status()["skipped"] == 1 and svc.status()["error"] is None and len(svc.day(D)["entries"]) == 2


def test_window_moves_with_the_day(tmp_path):
    svc, _, clock = make(tmp_path)
    clock.t = NOW + 3 * 86400                 # the display runs on Thursday: yesterday is Wednesday
    svc.refresh()
    assert svc.status()["window_from"] == "2026-11-25"
    assert svc.day(dt.date(2026, 11, 24))["covered"] is False


def test_manual_refresh_is_rate_limited_and_wakes_only(tmp_path):
    svc, feed, clock = make(tmp_path)
    assert svc.request_refresh() is True and feed.calls == []                          # never fetches in the caller
    svc.refresh()
    assert svc.request_refresh() is False                                              # one minute between attempts
    clock.t += 61
    assert svc.request_refresh() is True and svc._due()


def test_thread_fetches_in_the_background_and_stops(tmp_path):
    import threading
    import time
    svc, feed, _ = make(tmp_path)
    svc.start()
    deadline = time.monotonic() + 5
    while not feed.calls and time.monotonic() < deadline:
        time.sleep(0.02)
    svc.close()
    assert feed.calls and not [t for t in threading.enumerate() if t.name == "eisplan"]


def test_nothing_runs_without_an_address(tmp_path):
    svc, feed, _ = make(tmp_path, url=None)
    assert not svc._due() and svc.refresh() is False and feed.calls == []
    assert svc.status()["configured"] is False and svc.status()["host"] is None


def test_set_url_with_the_same_address_changes_nothing(tmp_path):
    svc, feed, clock = make(tmp_path, SAMPLE, FetchError("timeout"))
    svc.refresh()
    clock.t += REFRESH_S + 1
    svc.refresh()                                                     # one failure: backing off
    before = (svc.status(), svc._next_try, svc._failures)
    cache = (tmp_path / "eisplan-cache.json").read_bytes()
    assert svc.set_url(URL) is False
    assert (svc.status(), svc._next_try, svc._failures) == before and not svc._due()
    assert (tmp_path / "eisplan-cache.json").read_bytes() == cache and len(svc.day(D)["entries"]) == 2
    assert len(feed.calls) == 2


def test_new_addresses_from_config_saves_are_rate_limited(tmp_path):
    svc, feed, clock = make(tmp_path)
    svc.refresh()
    other = "https://other.example.invalid/x/private-OTHER/basic.ics"
    for _ in range(3):                                                # an admin saving back and forth
        assert svc.set_url(other) is True and not svc._due()
        assert svc.set_url(URL) is True and not svc._due()
        clock.t += 5
    assert svc.day(D)["entries"] == [] and svc.request_refresh() is False
    clock.t += 60
    assert svc._due() and svc.refresh() is True and len(svc.day(D)["entries"]) == 2
    assert len(feed.calls) == 2


def test_set_url_validates_stores_and_drops_old_data(tmp_path):
    svc, feed, _ = make(tmp_path)
    svc.refresh()
    with pytest.raises(ValueError):
        svc.set_url("http://insecure.example/a.ics")
    svc.set_url("https://new.example.invalid/feed.ics")
    assert svc.day(D)["entries"] == [] and svc.status()["host"] == "new.example.invalid"
    assert not (tmp_path / "eisplan-cache.json").exists() and svc.status()["events"] == 0
    svc.set_url(None)
    assert svc.config.get("eisplan") is None and not svc.status()["configured"]


def test_logs_never_contain_the_address_or_titles(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    svc, _, clock = make(tmp_path, SAMPLE, FetchError("http 500"))
    svc.refresh()
    clock.t += REFRESH_S + 1
    svc.refresh()
    text = caplog.text
    assert "eisplan refresh:" in text and "events" in text
    assert "SECRETTOKEN" not in text and "calendar.example.invalid" not in text and "Buchloe" not in text


# ---- the memory state always belongs to the configured address (F9) ----------------------------------------------
def test_a_restore_that_changes_the_address_hides_the_old_plan(tmp_path):
    svc, feed, clock = make(tmp_path, SAMPLE, FetchError("http 500"))
    svc.refresh()
    clock.t += REFRESH_S + 1
    svc.refresh()                                                     # an error and a back-off of the old feed
    svc.config.set("eisplan", {"url": "https://other.example.invalid/x/private-OTHER/basic.ics"})   # a restore
    assert svc.day(D)["entries"] == [] and svc.day(D)["covered"] is False
    st = svc.status()
    assert st["events"] == 0 and st["error"] is None and st["last_fetch"] is None
    assert st["host"] == "other.example.invalid"
    assert not svc._due()                                             # one minute after the last download ...
    clock.t += 61
    assert svc._due()                                                 # ... the new feed is fetched


def test_a_restore_that_removes_the_address_hides_the_plan(tmp_path):
    svc, _, _ = make(tmp_path)
    svc.refresh()
    svc.config.delete("eisplan")
    assert svc.day(D)["entries"] == [] and svc.status()["events"] == 0 and not svc.status()["configured"]
    svc.config.set("eisplan", {"url": URL})                           # back again: the old data is gone, not revived
    assert svc.day(D)["entries"] == []


def test_suffixed_classes_through_the_service(tmp_path):
    svc, _, _ = make(tmp_path)
    svc.refresh()
    first, second = svc.day(dt.date(2026, 12, 12))["entries"]
    assert (first["age_class"], first["mode"], first["home"], first["away"]) == ("U11B", "DEB_U11_A", "ESV Türkheim",
                                                                                  "EV Buchloe")
    assert (second["age_class"], second["home"], second["away"]) == ("U11C", "ESV Türkheim", "EV Bad Wörishofen")
    assert svc.day(dt.date(2026, 12, 13))["entries"][0]["age_class"] == "U9A"


# ---- DST: the cache gives Berlin time back (F11) --------------------------------------------------------------------
DST_NIGHT = SAMPLE.replace(b"END:VCALENDAR", b"BEGIN:VEVENT\r\nUID:dst@x\r\n"
                           b"DTSTART;TZID=Europe/Berlin:20261025T004500\r\nDTEND;TZID=Europe/Berlin:20261025T050000\r\n"
                           b"SUMMARY:Spieltermin: U20 ESVT - Ulm Spielbeginn: 03:30\r\nEND:VEVENT\r\nEND:VCALENDAR")


def test_faceoff_on_the_dst_night_after_a_restart_from_the_cache(tmp_path):
    clock = Clock(dt.datetime(2026, 10, 24, 12, 0, tzinfo=TZ).timestamp())
    svc, _, _ = make(tmp_path, DST_NIGHT, clock=clock)
    svc.refresh()
    live = next(e for e in svc.day(dt.date(2026, 10, 25))["entries"] if e["faceoff"])["faceoff"]
    again, _, _ = make(tmp_path, FetchError("timeout"), clock=clock)              # restart without network: the cache
    cached = next(e for e in again.day(dt.date(2026, 10, 25))["entries"] if e["faceoff"])
    assert live == cached["faceoff"] == "2026-10-25T03:30:00+01:00" and cached["start"] == "2026-10-25T00:45:00+02:00"


# ---- shutdown (F12) -------------------------------------------------------------------------------------------------
def test_close_returns_within_its_timeout_while_a_download_hangs(tmp_path):
    import threading
    import time
    gate = threading.Event()

    def hanging(url, **kw):
        gate.wait(10)
        raise FetchError("timeout")
    cfg = Config(tmp_path)
    cfg.set("eisplan", {"url": URL})
    svc = EisplanService(cfg, tmp_path, fetcher=hanging, clock=Clock())
    svc.start()
    time.sleep(0.1)
    t0 = time.monotonic()
    svc.close(timeout=0.2)
    assert time.monotonic() - t0 < 1
    gate.set()
    svc._thread.join(5)
    assert not svc._thread.is_alive()


# ---- the parse runs in a child process that is killed on a hang -----------------------
HANG = "import sys\nsys.path.insert(0, sys.argv[1])\nimport time\ntime.sleep(120)\n"


def test_a_hanging_parse_keeps_the_last_good_plan_and_backs_off(tmp_path):
    from stadionuhr.eisplan.isolate import FAILED, ParseRunner
    svc, _, clock = make(tmp_path)
    assert svc.refresh() is True and len(svc.day(D)["entries"]) == 2
    svc.parser = ParseRunner(wall_s=1.0, child_code=HANG)
    clock.t += REFRESH_S + 1
    import time
    t0 = time.monotonic()
    assert svc.refresh() is False and time.monotonic() - t0 < 3
    st = svc.status()
    assert st["error"] == FAILED and st["last_fetch"] is not None and len(svc.day(D)["entries"]) == 2
    assert svc._next_try - clock.t == 15 * 60 and not svc.parser._procs
    assert json.loads((tmp_path / "eisplan-cache.json").read_text())["events"]          # the cache was not touched


def test_interval_zero_in_the_feed_through_the_service(tmp_path):
    rule = (b"BEGIN:VEVENT\r\nUID:z@x\r\nDTSTART:20261102T080000Z\r\nRRULE:FREQ=WEEKLY;INTERVAL=0\r\nSUMMARY:Z\r\n"
            b"END:VEVENT\r\n")
    svc, _, _ = make(tmp_path, SAMPLE.replace(b"END:VCALENDAR", rule + b"END:VCALENDAR"))
    assert svc.refresh() is True and svc.status()["skipped"] == 1 and len(svc.day(D)["entries"]) == 2


def test_close_terminates_a_running_child_parser(tmp_path):
    import os
    import threading
    import time
    from stadionuhr.eisplan.isolate import ParseRunner
    svc, _, _ = make(tmp_path)
    svc.parser = ParseRunner(wall_s=60, child_code=HANG)
    svc.start()
    deadline = time.monotonic() + 5
    while not svc.parser._procs and time.monotonic() < deadline:
        time.sleep(0.01)
    pid = svc.parser.last_pid
    assert pid and svc.parser._procs
    t0 = time.monotonic()
    svc.close(timeout=2.0)
    assert time.monotonic() - t0 < 2.5 and not svc.parser._procs
    assert not [t for t in threading.enumerate() if t.name == "eisplan"]
    with pytest.raises(ChildProcessError):
        os.waitpid(pid, os.WNOHANG)                                   # killed and reaped, no zombie left


def test_an_old_feed_is_never_written_to_the_cache_after_an_address_change(tmp_path):
    import threading
    svc, _, _ = make(tmp_path)
    other = URL.replace("SECRETTOKEN123", "OTHERTOKEN456")
    real_save, changer = svc.cache.save, []

    def save(snap):                     # the address changes while the refresh is about to write its result
        t = threading.Thread(target=svc.set_url, args=(other,))
        changer.append(t)
        t.start()
        t.join(0.3)
        real_save(snap)
    svc.cache.save = save
    svc.refresh()
    changer[0].join(5)
    assert not changer[0].is_alive()
    path = tmp_path / "eisplan-cache.json"
    assert not path.exists() or "Spieltermin" not in path.read_text()
    assert svc.day(D)["entries"] == [] and svc.url == other


@pytest.mark.parametrize("default", [None, "BEV_BAYERNLIGA", "FRIENDLY", "DEB_U13"])
def test_a_senioren_slot_is_deb_senioren_whatever_the_tile_default_253(tmp_path, default):
    from stadionuhr.eisplan.parse import Event
    svc, _, _ = make(tmp_path)
    if default:
        svc.config.set("default_preset", default)
    start = dt.datetime(2026, 11, 28, 18, 0, tzinfo=TZ)
    e = Event("Spieltermin: Senioren ESVT - Lindau", start, start + dt.timedelta(hours=2))
    assert svc._entry(e)["mode"] == "DEB_SENIOR"
