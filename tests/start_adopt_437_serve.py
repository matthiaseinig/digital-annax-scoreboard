"""The mock server for tests/start_adopt_437_check.mjs and tests/stored_game_442_check.mjs: ``serve --mock`` with a synchronised wall clock that
stands at 20:00 (Berlin, today) and an Eisplan of fictional entries: two games and a public skating session today, one game tomorrow.
The process's ``time.time()`` stands at the same moment, as on the device, where both are the system clock: a save is stamped by
``time.time()`` and aged by the wall clock (4 h limit), so a real time of day far from 20:00 would make every save look old.

    python tests/start_adopt_437_serve.py PORT DATA_DIR"""
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from stadionuhr import cli, wallclock
from stadionuhr.eisplan import service
from stadionuhr.eisplan.fetch import Fetched

TODAY = [("Spieltermin: Senioren ESVT - Musterstadt Spielbeginn: 23:55", "0005", "2359"),
         ("Spieltermin: Senioren ESVT - Beispielburg Spielbeginn: 23:45", "0006", "2359"),
         ("Publikumslauf", "0010", "2359")]
TOMORROW = [("Spieltermin: Senioren ESVT - Testdorf Spielbeginn: 18:00", "1700", "2000")]


def ics() -> bytes:
    day = datetime.now(wallclock.TZ)
    events = ""
    for i, (title, a, b) in enumerate(TODAY + TOMORROW):
        d = (day + timedelta(days=1 if i >= len(TODAY) else 0)).strftime("%Y%m%d")
        events += (f"BEGIN:VEVENT\nUID:b{i}@example.invalid\nDTSTART;TZID=Europe/Berlin:{d}T{a}00\n"
                   f"DTEND;TZID=Europe/Berlin:{d}T{b}00\nSUMMARY:{title}\nEND:VEVENT\n")
    return f"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//synthetic//browser check//EN\n{events}END:VCALENDAR\n".encode()


def main() -> None:
    port, data = sys.argv[1], Path(sys.argv[2])
    start = datetime.now(wallclock.TZ).replace(hour=20, minute=0, second=0, microsecond=0)
    t0 = time.monotonic()

    def now(_self) -> datetime:
        return start + timedelta(seconds=time.monotonic() - t0)
    wallclock.WallClock.now = now
    time.time = lambda: now(None).timestamp()
    wallclock.WallClock.synced = wallclock.WallClock.sync_state = lambda _self: True
    service.fetch = lambda *a, **kw: Fetched(ics())
    cli.main(["serve", "--mock", "--host", "127.0.0.1", "--http-port", port, "--data", str(data), "--captures", str(data / "cap")])


if __name__ == "__main__":
    main()
