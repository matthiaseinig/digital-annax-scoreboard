"""Shared pieces of the Eisplan tests: the synthetic feed and a scripted fetcher. No real feed address anywhere."""
import datetime as dt
from pathlib import Path

from stadionuhr.eisplan.fetch import FetchError, Fetched
from stadionuhr.eisplan.parse import TZ

SAMPLE = (Path(__file__).parent / "fixtures" / "eisplan" / "sample.ics").read_bytes()
URL = "https://calendar.example.invalid/ical/synthetic-id/private-SECRETTOKEN123/basic.ics"
NOW = dt.datetime(2026, 11, 23, 12, 0, tzinfo=TZ).timestamp()      # a Monday, winter time


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class Feed:
    """A fetcher that answers from a script: bytes, a FetchError, or an Exception; records the calls."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers or [SAMPLE]), []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, BaseException):
            raise a
        return a if isinstance(a, Fetched) else Fetched(a)


def refused():
    return FetchError("http 403", refused=True)
