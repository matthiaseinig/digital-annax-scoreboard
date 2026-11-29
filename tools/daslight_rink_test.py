#!/usr/bin/env python3
"""First test in the hall: find the Daslight PC, list its Touch buttons, press one, confirm, switch it back.

Read-only by default: it discovers, connects like the phone app, downloads show.json and shows what a press WOULD
send. Only with --press does it switch the button: on (or to the other state), re-read show.json to confirm, hold,
then back to the state it found, and confirm again. Explained in docs/LIGHTS.md, "Rink test".

    python3 tools/daslight_rink_test.py                         # discover on every local network, list buttons
    python3 tools/daslight_rink_test.py --host 192.168.1.20   # one PC
    python3 tools/daslight_rink_test.py --host 192.168.1.20 --button Torjubel           # dry run for one button
    python3 tools/daslight_rink_test.py --host 192.168.1.20 --button Torjubel --press   # really press it
    python3 tools/daslight_rink_test.py --host 192.168.1.20 --watch 120                 # print every change

Exit codes: 0 done, 2 nothing found or the button is unknown, 3 a press was not confirmed, 4 refused.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stadionuhr.lights import touch
from stadionuhr.lights.driver import (
    CONFIRMED,
    DriverError,
    TouchDriver,
    discover,
    local_broadcasts,
)


def say(msg: str = "") -> None:
    print(msg, flush=True)


def pick_button(btns: list[dict], key: str) -> dict | None:
    hits = [b for b in btns if b["uuid"] == key] or [b for b in btns if b["label"] == key] \
        or [b for b in btns if b["label"].lower() == key.lower()]
    return hits[0] if len(hits) == 1 else None


def run(a: argparse.Namespace) -> int:
    targets = [a.host] if a.host else [*local_broadcasts(), "255.255.255.255"]
    say(f"1. Discovery: probe to UDP {a.discovery_port} at {', '.join(targets)}")
    found = discover(targets, port=a.discovery_port, wait_s=a.wait)
    for f in found:
        say(f"   reply from {f['ip']}: name {f['name']!r}, TCP {f['tcp_port']}")
    host = a.host
    if not host:
        if len(found) != 1:
            say("   " + ("no Daslight answered" if not found else "several answered: pick one with --host"))
            return 2
        host = found[0]["ip"]
    elif not found:
        say("   no reply (Daslight may still open TCP for us: trying anyway)")

    d = TouchDriver(host, a.discovery_port, a.tcp_port)
    say(f"2. Session: TCP {host}:{a.tcp_port}, show.json")
    try:
        d.connect()
    except DriverError as e:
        say(f"   failed: {e.message}")
        return 2
    try:
        btns = d.buttons()
        say(f"   show {d.project!r}, {len(btns)} Touch buttons:")
        for b in btns:
            say(f"   {'ON ' if b['on'] else 'off'}  {b['label']:<24} {b['uuid']}  ({b['page']}, {b['mode']})")
        code = 0
        if a.button:
            code = press_test(a, d, btns)
        if a.watch:
            watch(d, a.watch)
        return code
    finally:
        d.close()


def press_test(a: argparse.Namespace, d: TouchDriver, btns: list[dict]) -> int:
    b = pick_button(btns, a.button)
    if b is None:
        say(f"3. Button {a.button!r}: not in the show (or not unique)")
        return 2
    was = b["on"]
    want = not was
    body = touch.build_button_update(d.index[b["uuid"]], want)
    say(f"3. Button {b['label']!r} is {'ON' if was else 'off'}; a press sends update.json {body.decode()}")
    if not a.press:
        say("   dry run: nothing sent (add --press to switch it)")
        return 0
    if was and not a.allow_on:
        say("   refused: it is ON (someone runs this scene); --allow-on switches it off and back on")
        return 4
    t0 = time.monotonic()
    r1 = d.press_and_confirm(b["uuid"], want, confirm_s=a.confirm)
    say(f"   pressed {'on' if want else 'off'}: {r1} after {time.monotonic() - t0:.2f} s (pushes seen: {d.pushes})")
    time.sleep(a.hold)
    r2 = d.press_and_confirm(b["uuid"], was, confirm_s=a.confirm)
    say(f"   back {'on' if was else 'off'}: {r2}")
    return 0 if r1 == CONFIRMED and r2 == CONFIRMED else 3


def watch(d: TouchDriver, seconds: float) -> None:
    say(f"4. Watching for {seconds:g} s (show.json every second, pushes applied on arrival)")
    last = {b["uuid"]: b["on"] for b in d.buttons()}
    labels = {b["uuid"]: b["label"] for b in d.buttons()}
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(1.0)
        try:
            d.refresh()
        except DriverError as e:
            say(f"   lost: {e.message}")
            return
        now = {b["uuid"]: b["on"] for b in d.buttons()}
        for u, on in now.items():
            if last.get(u) != on:
                say(f"   {time.strftime('%H:%M:%S')} {labels.get(u, u)}: {'ON' if on else 'off'}")
        last = now
    say(f"   pushes from Daslight during the session: {d.pushes}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--host", help="IPv4 address of the Daslight PC (default: discover)")
    ap.add_argument("--button", help="label or uuid of a Touch button to test")
    ap.add_argument("--press", action="store_true", help="really press it (default: dry run)")
    ap.add_argument("--allow-on", action="store_true", help="also test a button that is ON (switch off, then on)")
    ap.add_argument("--hold", type=float, default=3.0, help="seconds between the press and the switch back")
    ap.add_argument("--confirm", type=float, default=0.8, help="seconds before show.json is re-read to confirm")
    ap.add_argument("--watch", type=float, default=0.0, help="then print every button change for this many seconds")
    ap.add_argument("--wait", type=float, default=1.5, help="seconds to wait for discovery replies")
    ap.add_argument("--discovery-port", type=int, default=touch.DISCOVERY_PORT)
    ap.add_argument("--tcp-port", type=int, default=touch.TCP_PORT)
    return run(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
