"""The mock server for tests/warmup_420_browser_check.mjs: ``serve --mock`` with a synchronised wall clock that the check moves and an
Eisplan with fictional games. The file ``clock-offset`` in the data folder holds the seconds the wall clock is ahead of the real one.

    python tests/warmup_420_serve.py PORT DATA_DIR"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from stadionuhr import cli, wallclock  # noqa: E402
from stadionuhr.eisplan import service  # noqa: E402
from stadionuhr.eisplan.fetch import Fetched  # noqa: E402

GAMES = [("Spieltermin: Senioren ESVT - Musterstadt Spielbeginn: 23:55", "22:45")]


def ics() -> bytes:
    day = datetime.now(wallclock.TZ).strftime("%Y%m%d")
    events = "".join(f"BEGIN:VEVENT\nUID:b{i}@example.invalid\nDTSTART;TZID=Europe/Berlin:{day}T{at.replace(':', '')}00\n"
                     f"DTEND;TZID=Europe/Berlin:{day}T235900\nSUMMARY:{title}\nEND:VEVENT\n" for i, (title, at) in enumerate(GAMES))
    return f"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//synthetic//browser check//EN\n{events}END:VCALENDAR\n".encode()


def main() -> None:
    port, data = sys.argv[1], Path(sys.argv[2])
    offset = data / "clock-offset"

    def now(_self) -> datetime:
        return datetime.now(wallclock.TZ) + timedelta(seconds=float(offset.read_text()) if offset.exists() else 0)
    wallclock.WallClock.now = now
    wallclock.WallClock.synced = wallclock.WallClock.sync_state = lambda _self: True
    service.fetch = lambda *a, **kw: Fetched(ics())
    cli.main(["serve", "--mock", "--host", "127.0.0.1", "--http-port", port, "--data", str(data), "--captures", str(data / "cap")])


if __name__ == "__main__":
    main()
