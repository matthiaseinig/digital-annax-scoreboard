"""Command line entry point.

    python -m stadionuhr serve   --port /dev/serial0          # web UI + API, passive (--log: telegram capture)
    python -m stadionuhr serve   --mock                       # development without hardware
    python -m stadionuhr sniff   --port /dev/serial0          # log telegrams to captures/
    python -m stadionuhr analyze captures/2026-11-19_daten2.md
    python -m stadionuhr update  [--check]                    # new version from GitHub
    python -m stadionuhr send    --port /dev/serial0 --enable-tx "a7 81 9d 81 9f 81 97 81 81 bf f9"
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
import time

from . import protocol
from .capture import JsonlWriter, dedupe, read_any


def _default_capture() -> str:
    return f"captures/{dt.datetime.now():%Y-%m-%d_%H%M%S}.jsonl"


def _period_minutes(text: str) -> float:
    """The board shows at most 99:59."""
    v = float(text)
    if not 0 < v * 60 <= 99 * 60 + 59:
        raise argparse.ArgumentTypeError(f"period minutes must be above 0 and at most 99:59, got {text}")
    return v


def cmd_serve(a: argparse.Namespace) -> None:
    import uvicorn

    from .engine import Engine
    from .server import create_app
    from .state import Scoreboard
    from .transport import MockTransport, SerialTransport

    if a.mock:
        transport, extra = MockTransport(), {"xd": MockTransport()}
    else:
        transport = SerialTransport(a.port, a.baud, tx_enabled=a.enable_tx, de_pin=a.de_pin)
        extra = open_xd_line(a.xd_port, lambda: SerialTransport(a.xd_port, a.baud, tx_enabled=a.enable_tx,
                                                                de_pin=a.xd_de_pin))
    from .config import Config
    from .presets import DEFAULT_PRESET

    config = Config(a.data, initial_pin=a.pin)
    board = Scoreboard(preset=a.preset or config.get("default_preset") or DEFAULT_PRESET,
                       preset_lookup=config.get_custom_preset)
    if a.period_minutes:
        board.clock.period_length = a.period_minutes * 60
    if a.count_down:
        board.clock.count_down = True
    engine = Engine(transport, board, capture_path=None if a.no_log else a.log,
                    auto_send=a.auto_send or a.enable_tx or a.mock, extra_lines=extra)   # --enable-tx alone drives the board
    from .api_lab import create_lab_router

    def lab(engine_, config_, auth_):
        return create_lab_router(engine_, a.data, auth_.require_admin)

    lights = None
    if a.mock:   # the Daslight PC is a loopback simulator with the rink's Touch page (docs/LIGHTS.md)
        from .lights.service import LightService
        from .lights.settings import LightSettings
        lights = LightService.with_simulator(LightSettings(a.data))
    network = None
    if a.mock:   # the static IP address is simulated: nothing on the system changes (stadionuhr/netpin.py)
        from .netpin import NetPin
        network = NetPin.simulated()
    app = create_app(engine, a.captures, pin=a.pin, data_dir=a.data, extra_routers=[lab], lights=lights,
                     network=network)
    # no reverse proxy sits in front: a client must never choose its own address through X-Forwarded-For (uvicorn
    # would trust it from loopback, i.e. from the touch panel), request.client.host stays the real peer
    # (self_confirm and the confirm rate limit of api_netpin.py depend on it)
    uvicorn.run(app, host=a.host, port=a.http_port, log_level="info", proxy_headers=False)


def cmd_sniff(a: argparse.Namespace) -> None:
    from .transport import SerialTransport

    out = a.out or _default_capture()
    writer = JsonlWriter(out)
    lines = {"xp": SerialTransport(a.port, a.baud)}
    if a.xd_port:
        lines["xd"] = SerialTransport(a.xd_port, a.baud)

    def on_frame(data: bytes, ts: float, name: str) -> None:
        writer.frame(data, "rx", ts, name)
        tel = protocol.decode(data)
        print(f"{dt.datetime.fromtimestamp(ts):%H:%M:%S.%f}"[:-3], name, tel.raw.hex(" "), tel.kind, tel.fields)

    for name, t in lines.items():
        t.on_frame(lambda d, ts, name=name: on_frame(d, ts, name))
        t.start()
    ports = ", ".join(f"{n}={t.port_name}" for n, t in lines.items())
    print(f"sniffing {ports} @ {a.baud}, writing {out}. Type a note + Enter to add a mark, Ctrl-C to stop.")
    try:
        for line in sys.stdin:
            if line.strip():
                writer.mark(line.strip())
                print(f"-- mark: {line.strip()}")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for t in lines.values():
            t.stop()
        writer.close()


def cmd_analyze(a: argparse.Namespace) -> None:
    records = list(dedupe(read_any(a.file)))
    for r in records:
        if r.mark is not None:
            print(f"{r.t}  ---- {r.mark}")
            continue
        tel = protocol.decode(r.data)
        print(f"{r.t}  {r.line}  {tel.raw.hex(' '):<46} {tel.kind:<6} {tel.fields}")


def cmd_send(a: argparse.Namespace) -> None:
    from .transport import SerialTransport

    data = protocol.parse_hex(a.hex)
    t = SerialTransport(a.port, a.baud, tx_enabled=a.enable_tx, de_pin=a.de_pin)
    try:
        for i in range(a.repeat):
            if i:
                time.sleep(0.05)
            t.send(data)
        print("sent", data.hex(" "))
    finally:
        t.stop()


def cmd_update(a: argparse.Namespace) -> None:
    """Check for a newer version and install it through stadionuhr-update.service. Exit 0: up to date or
    started, 10: update available (--check), 1: error or refused."""
    from .updater import ERROR_TEXT, Updater, UpdateRefused, board_via_http

    u = Updater()
    snap = u.check()
    cur = snap["current"]
    print(f"Installiert: {cur['version']} ({cur['commit'] or '?'})")
    if snap["error"]:
        print(ERROR_TEXT.get(snap["error"], snap["error"]))
        sys.exit(1)
    latest = snap["latest"]
    print(f"Neueste Version: {latest['ref']} ({latest['commit']})")
    if not snap["available"]:
        print("Aktuell, kein Update nötig.")
        return
    if a.check:
        print("Update verfügbar. Installieren mit: stadionuhr update")
        sys.exit(10)
    try:
        board = board_via_http(a.http_port)
        if board is None:   # fail closed: an unreachable server could still be mid-game after a hiccup
            if not a.force:
                raise UpdateRefused("server_unreachable")
            print("Server antwortet nicht, Update wird erzwungen (--force).")
            board = {"clock_running": False, "game_on_board": False}
        # a game in progress is always refused, also with --force (issue #76): update after the game ends (a finished game does not block)
        u.start_install(clock_running=board["clock_running"], game_on_board=board["game_on_board"])
    except UpdateRefused as e:
        print(e)
        sys.exit(1)
    print("Update gestartet. Der Dienst startet gleich neu. Verlauf: journalctl -u stadionuhr-update -f")
    deadline = time.time() + a.wait
    while time.time() < deadline:
        time.sleep(2)
        st = u.status()
        res = st["result"] or {}
        if not st["installing"] and res.get("state") in ("ok", "rolled_back", "failed", "postponed"):
            print({"ok": "Update installiert.", "rolled_back": "Update fehlgeschlagen, alte Version wiederhergestellt.",
                   "failed": "Update und Wiederherstellung fehlgeschlagen.",
                   "postponed": "Update verschoben: " + ("ein Spiel ist auf der Tafel."
                                                         if res.get("reason") == "game_on_board"
                                                         else "die Spieluhr läuft.")
                                + " Nach dem Spiel erneut starten."}[res["state"]])
            print("\n".join(st["log"][-15:]))
            sys.exit(0 if res["state"] == "ok" else 1)
    print("Das Update läuft noch. Ergebnis im Admin-Bereich unter System.")


def open_xd_line(port, factory) -> dict:
    """The XD 280 (penalty) line, or no line at all: a missing or busy port (no ``dtoverlay=uart3``, adapter
    unplugged) logs one warning and the service runs with the XP line only, instead of failing at every start."""
    if not port:
        return {}
    try:
        return {"xd": factory()}
    except (OSError, ValueError) as e:          # serial.SerialException is an OSError subclass
        logging.getLogger("stadionuhr").warning("XD line %s not available, penalties are not sent: %s", port, e)
        return {}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="stadionuhr")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    def serial_args(sp, xd=True):
        sp.add_argument("--port", default="/dev/serial0", help="XP 280 cable (clock and score)")
        if xd:
            sp.add_argument("--xd-port", help="XD 280 cable (penalties), e.g. /dev/ttyUSB0")
        sp.add_argument("--baud", type=int, default=9600)
        sp.add_argument("--de-pin", type=int, help="optional GPIO for a driver-enable pin on the XP line (typical: 17)")
        if xd:
            sp.add_argument("--xd-de-pin", type=int, help="optional driver-enable GPIO on the XD line (not needed for USB adapters)")

    s = sub.add_parser("serve", help="web UI and API")
    serial_args(s)
    s.add_argument("--mock", action="store_true",
                   help="no hardware, loop back sent frames; Daslight is a simulator on 127.0.0.1")
    s.add_argument("--enable-tx", action="store_true",
                   help="allow transmitting. Only with the original controller unplugged.")
    s.add_argument("--auto-send", action="store_true", help="kept for compatibility: turning TX on now also turns automatic sending on")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--http-port", type=int, default=8080)
    s.add_argument("--preset", help="game preset, see /api/presets (default: config default_preset or DEB_SENIOR)")
    s.add_argument("--period-minutes", type=_period_minutes, help="override the preset period length (max 99:59)")
    s.add_argument("--pin", help="initial admin PIN, used only if the config has none yet (default 0000)")
    s.add_argument("--data", default="data", help="data folder: config.json, game.json (default ./data)")
    s.add_argument("--count-down", action="store_true")
    s.add_argument("--captures", default="captures")
    s.add_argument("--log", nargs="?", const=_default_capture(), default=None, metavar="FILE",
                   help="write every telegram to a JSONL capture (default file captures/<date>.jsonl). Off by default: "
                        "no SD card writes and no unbounded file in game operation")
    s.add_argument("--no-log", action="store_true", help="no capture (the default; kept for existing service files)")
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("sniff", help="log telegrams from the line")
    serial_args(s)
    s.add_argument("--out")
    s.set_defaults(fn=cmd_sniff)

    s = sub.add_parser("analyze", help="decode a capture file")
    s.add_argument("file")
    s.set_defaults(fn=cmd_analyze)

    s = sub.add_parser("send", help="send one raw telegram")
    serial_args(s, xd=False)
    s.add_argument("hex")
    s.add_argument("--repeat", type=int, default=1)
    s.add_argument("--enable-tx", action="store_true")
    s.set_defaults(fn=cmd_send)

    s = sub.add_parser("update", help="check GitHub for a new version and install it")
    s.add_argument("--check", action="store_true", help="only check, install nothing (exit 10 if an update is available)")
    s.add_argument("--http-port", type=int, default=8080, help="port of the running server (to refuse while the clock runs)")
    s.add_argument("--wait", type=int, default=120, help="seconds to wait for the result")
    s.add_argument("--force", action="store_true",
                   help="install even when the server does not answer whether the clock runs or a game is on the "
                        "board (the CLI then assumes both off; a game the server reports is always refused; "
                        "the root installer asks the server again and postpones if it still does not answer)")
    s.set_defaults(fn=cmd_update)

    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO)
    a.fn(a)
