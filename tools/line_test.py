#!/usr/bin/env python3
"""Line test for the scoreboard link: fixed reference telegrams on the XP and XD ports, from a shell.

Based on a test script by Christian Fischbach (fishbach).

Sends every 2 s the score 12 : 10, period 1 on the XP port and, 1 s after it, a penalty pair on the XD port (home
penalty 2:00 standing, guest dark), until Ctrl+C. Nothing else: no horn, no clock. The XD telegram is a valid one from the
app's own encoder; with --reference it sends the original XD bytes of the reference script instead, for comparison. It is the same test as the panel's "Leitungstest"
(Admin > System), for a shell without a browser; docs/CONNECTING.md ("Garbage on the scoreboard or an unexpected
horn") says what the scoreboard must show and what to do when it does not.

    sudo systemctl stop stadionuhr            # the service must not hold the ports
    python3 tools/line_test.py                # both lines: /dev/serial0 (XP) and /dev/ttyAMA3 (XD)
    python3 tools/line_test.py --xp-only      # only the XP line
    python3 tools/line_test.py --xd-only      # only the XD line
    python3 tools/line_test.py --reference    # XD: the reference script's original bytes (not valid, for comparison)
    sudo systemctl start stadionuhr           # afterwards

Needs pyserial (the app's virtual environment has it: `.venv/bin/python tools/line_test.py`). The service stays
the owner of the ports: the script refuses to start while the service is active (or still activating) or another program has a port open.

Exit codes: 0 done (Ctrl+C or --count reached), 2 usage or a port that cannot be opened, 3 the service holds the ports.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

XP_FRAME = bytes.fromhex("62 3f 31 32 3f 31 30 31 3f 3f 20 03")   # score 12 : 10, period 1
# XD: what protocol.encode_penalties makes for home "2" (a 2:00 minor, the board shows the minutes) and guest dark.
# Standing: the same bytes every round. The wire has no player number.
XD_FRAMES = (bytes.fromhex("67 3f 3f 3f 3f 3f 32 3f 3f 3f 3f 03"), bytes.fromhex("68 3f 3f 3f 3f 3f 3f 3f 3f 3f 3f 03"))
XD_REFERENCE_FRAME = bytes.fromhex("62 3f 3f 41 3f 31 30 31 3f 3f 20 03")   # the reference script's XD bytes
PAIR_GAP_S = 0.014   # g and h of one XD update
PERIOD_S = 2.0     # every line gets its telegram this often
OFFSET_S = 1.0     # both lines: the XD telegram follows the XP one this late
SERVICE = "stadionuhr"
STOP_CMD = f"sudo systemctl stop {SERVICE}"
START_CMD = f"sudo systemctl start {SERVICE}"


BUSY_STATES = ("active", "activating", "reloading", "deactivating")   # the unit holds, or is about to hold, the ports


def service_active(run=subprocess.run) -> bool:
    """True when the stadionuhr unit is active or only activating (or reloading, deactivating): it holds the serial
    ports then. False without systemctl."""
    if run is subprocess.run and shutil.which("systemctl") is None:
        return False
    try:
        r = run(["systemctl", "show", "-p", "ActiveState", "--value", SERVICE], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and str(r.stdout).strip() in BUSY_STATES


def port_holders(port: str, proc: str = "/proc") -> list[tuple[int, str]]:
    """(pid, name) of every other process that has the port open (a scan of /proc/<pid>/fd, Linux). The app's own
    SerialTransport does not open its port exclusively, so an exclusive open here would not notice it; this scan does,
    whatever program it is. Processes of other users may be unreadable (run with sudo to see them)."""
    try:
        target = os.path.realpath(port)
        pids = [d for d in os.listdir(proc) if d.isdigit()]
    except OSError:
        return []
    found = []
    for pid in pids:
        if int(pid) == os.getpid():
            continue
        try:
            fds = os.listdir(f"{proc}/{pid}/fd")
        except OSError:
            continue
        for fd in fds:
            try:
                if os.path.realpath(os.readlink(f"{proc}/{pid}/fd/{fd}")) == target:
                    try:
                        name = Path(f"{proc}/{pid}/comm").read_text().strip()
                    except OSError:
                        name = "?"
                    found.append((int(pid), name))
                    break
            except OSError:
                continue
    return found


@contextlib.contextmanager
def sigint_blocked():
    """SIGINT stays pending while a pair goes out (pthread_sigmask); the handler runs when the pair is done."""
    if not hasattr(signal, "pthread_sigmask"):
        yield
        return
    old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, old)


def parse(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Line test: reference telegrams on the XP and XD ports (Ctrl+C stops).")
    p.add_argument("--xp-port", default="/dev/serial0", help="XP port (default /dev/serial0)")
    p.add_argument("--xd-port", default="/dev/ttyAMA3", help="XD port (default /dev/ttyAMA3)")
    p.add_argument("--baud", type=int, default=9600)
    only = p.add_mutually_exclusive_group()
    only.add_argument("--xp-only", action="store_true", help="only the XP line")
    only.add_argument("--xd-only", action="store_true", help="only the XD line")
    p.add_argument("--reference", action="store_true", help="XD: send the reference script's original bytes instead")
    p.add_argument("--period", type=float, default=PERIOD_S, help=argparse.SUPPRESS)
    p.add_argument("--offset", type=float, default=OFFSET_S, help=argparse.SUPPRESS)
    p.add_argument("--count", type=int, default=0, help="stop after this many rounds (default: until Ctrl+C)")
    return p.parse_args(argv)


def plan(a: argparse.Namespace) -> list[tuple[str, str, tuple[bytes, ...], float]]:
    """(label, port, telegrams, offset in the round) of every line that takes part."""
    lines = []
    if not a.xd_only:
        lines.append(("XP", a.xp_port, (XP_FRAME,)))
    if not a.xp_only:
        lines.append(("XD", a.xd_port, (XD_REFERENCE_FRAME,) if a.reference else XD_FRAMES))
    return [(label, port, frame, a.offset * i) for i, (label, port, frame) in enumerate(lines)]


def main(argv=None, run=subprocess.run, out=sys.stdout, err=sys.stderr) -> int:
    a = parse(argv)
    if service_active(run):
        print(f"The {SERVICE} service is running and holds the serial ports. Stop it first:\n\n    {STOP_CMD}\n\n"
              f"and start it again afterwards:\n\n    {START_CMD}", file=err)
        return 3
    try:
        import serial
    except ImportError:
        print("pyserial is missing. Use the app's environment: .venv/bin/python tools/line_test.py", file=err)
        return 2
    lines = plan(a)
    for label, port, _, _ in lines:
        holders = port_holders(port)
        if holders:
            who = ", ".join(f"{name} (pid {pid})" for pid, name in holders)
            print(f"{label}: {port} is open in another program: {who}. Stop it first"
                  f" (the service: {STOP_CMD}).", file=err)
            return 3
    opened = []
    stop = threading.Event()
    old_handler = None
    try:
        old_handler = signal.signal(signal.SIGINT, lambda *_: stop.set())   # Ctrl+C ends the round, never half a pair
    except ValueError:      # not the main thread
        pass
    try:
        for label, port, frame, off in lines:
            try:
                opened.append((label, serial.Serial(port, a.baud, bytesize=8, parity="N", stopbits=1, exclusive=True), frame, off))
            except (OSError, serial.SerialException) as e:
                print(f"{label}: cannot open {port}: {e}. Another program may hold it ({STOP_CMD} if it is the service).",
                      file=err)
                return 2
        names = " and ".join(f"{l} on {p}" for l, p, _, _ in lines)
        print(f"Line test: {names}, 9600 8N1 (Ctrl+C stops). Every {a.period:g} s"
              + (f", XD {a.offset:g} s after XP" if len(lines) == 2 else "") + ".", file=out, flush=True)
        t0 = time.monotonic()
        n = 0
        try:
            while not stop.is_set() and (not a.count or n < a.count):
                for label, ser, frame, off in opened:
                    if stop.wait(max(0.0, t0 + n * a.period + off - time.monotonic())):
                        break
                    with sigint_blocked():               # Ctrl+C waits until the pair is complete
                        for i, one in enumerate(frame):
                            if i:
                                time.sleep(PAIR_GAP_S)
                            ser.write(one)
                            ser.flush()
                            print(f"{time.strftime('%H:%M:%S')} {label} {one.hex(' ')}", file=out, flush=True)
                n += 1
        finally:
            if stop.is_set():
                print("\nStopped.", file=out)
        print(f"Done. Start the service again: {START_CMD}", file=out)
        return 0
    finally:
        if old_handler is not None:
            signal.signal(signal.SIGINT, old_handler)
        for _, ser, _, _ in opened:
            ser.close()


if __name__ == "__main__":
    sys.exit(main())
