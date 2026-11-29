"""The sound process: ``python -m stadionuhr.sound.daemon --fd N --data DIR [--locked] [--seq N] [--factory mod:fn]``.

Started by the server (sound/client.py) in its own session and process group, with one end of a Unix socket pair as
``--fd``. Runs the whole SoundService (worker, mixer, mpv players, Bluetooth, board and library, event rules) and answers
the framed requests of sound/proto.py:

* the reader (main thread) never runs a request itself: engine snapshots go straight to the EventDetector
  (``on_state``), pings are answered at once. MUSIK STOPP / MUSIK START go to ONE lock thread; the operator commands
  (play, play_event, stop, volume, test_tone, status) to ONE operator thread; everything else (uploads, board,
  settings, Bluetooth admin, USB) to a small admin pool. A slow admin request never delays an operator command, and
  nothing delays MUSIK STOPP.
* MUSIK STOPP is not decided here: the server owns it. Every lock/unlock carries the desired state and a sequence
  number; only a number newer than the last applied one is applied (an older one, or one already superseded by a newer
  queued one, is answered ``stale``). The reader sets the lock flag the moment a newer lock arrives, so automatic events
  stop at once; the lock thread then silences and acknowledges ("silent"). The lock is never saved here.
* every request carries the server's deadline: one that is still queued when it passes is dropped (the server has
  answered 503 by then), also inside the service (it is never started later).
* a pusher thread sends the ``sound`` snapshot whenever it changed (at most every PUSH_MIN_S).
* the end of the connection (server gone or closing) or any fatal error: the process's own children (mpv voices) get
  SIGTERM, after CHILD_GRACE_S SIGKILL, then the service closes (bounded) and the process exits. No mpv outlives it,
  also without systemd.

``--locked``/``--seq``: the server's state when it spawned this process (the hello sync brings any later change).
``--factory``: tests build the service with fake players.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import importlib
import logging
import os
import queue
import shutil
import signal
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any

from . import proto
from .errors import SoundError

log = logging.getLogger("stadionuhr.sound.daemon")

PUSH_MIN_S = 0.1              # snapshot pushes at most this often (positions move every 50 ms while music plays)
POOL_SIZE = 4                 # admin requests
OPERATOR_OPS = frozenset({"play", "play_event", "stop", "volume", "test_tone", "status", "disco_play", "disco_pause", "disco_next",
                          "player_play", "player_pause", "player_next", "player_prev"})
LOCK_OPS = frozenset({"lock", "unlock"})
CHILD_GRACE_S = 0.3           # exit: children get SIGTERM, after this SIGKILL
CLOSE_BUDGET_S = 0.6          # exit: the service's close may take this long (the server kills the group after 1 s)
MAX_HEAD = 1024 * 1024        # requests and snapshots from the server
MAX_BLOB = 4 * 1024 * 1024    # a board upload (capped at 2 MB by the server)


def remove_old_spotify_data(data_dir: Path) -> None:
    """Spotify Connect is gone: delete its cached login (data/spotify, written by the old librespot setup)."""
    old = Path(data_dir) / "spotify"
    if old.is_dir() and not old.is_symlink():
        shutil.rmtree(old, ignore_errors=True)
        log.info("removed the old Spotify Connect data folder")


def default_factory(data_dir: Path) -> Any:
    """Production: the real players and Bluetooth (BlueZ over D-Bus; off by itself when dbus-next or BlueZ is
    missing, sound/bluetooth.py). Tests build the service with --factory and fakes, never with this."""
    from .bluetooth import Bluetooth
    from .bluetooth_dbus import DbusBackend
    from .service import SoundService
    from .settings import SoundSettings
    remove_old_spotify_data(data_dir)
    return SoundService(data_dir, SoundSettings(data_dir), bluetooth=Bluetooth(data_dir, DbusBackend()))


def _load_factory(spec: str | None):
    if not spec:
        return default_factory
    mod, _, fn = spec.partition(":")
    return getattr(importlib.import_module(mod), fn)


def _group_children() -> list[int] | None:
    """The live members of this process's group except itself (None: /proc not readable)."""
    me, pg = os.getpid(), os.getpgid(0)
    out = []
    try:
        names = os.listdir("/proc")
    except OSError:
        return None
    for d in names:
        if not d.isdigit() or int(d) == me:
            continue
        try:
            with open(f"/proc/{d}/stat") as f:
                fields = f.read().rsplit(")", 1)[-1].split()
            if int(fields[2]) == pg and fields[0] != "Z":
                out.append(int(d))
        except (OSError, ValueError, IndexError):
            pass
    return out


def _reap_zombies() -> None:
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid == 0:
            return


def kill_children(grace: float = CHILD_GRACE_S) -> int:
    """Every other member of this process's group (mpv voices, a systemctl in flight): SIGTERM, after ``grace`` SIGKILL.
    Only when this process leads its group (the server starts it with its own session), never someone else's group.
    Returns how many got SIGKILL."""
    if os.getpgid(0) != os.getpid():
        return 0
    signal.signal(signal.SIGTERM, signal.SIG_IGN)       # the group signal must not end this process first
    try:
        os.killpg(0, signal.SIGTERM)
    except OSError:
        pass
    end = time.monotonic() + grace
    while True:
        _reap_zombies()
        left = _group_children()
        if left is None:                                 # no /proc: the whole group, this process included
            time.sleep(grace)
            os.killpg(0, signal.SIGKILL)
            return 0
        if not left or time.monotonic() >= end:
            break
        time.sleep(0.02)
    for pid in left:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    _reap_zombies()
    return len(left)


class Daemon:
    def __init__(self, conn: proto.Conn, svc: Any, locked: bool = False, seq: int = 0):
        self.conn, self.svc = conn, svc
        self.pool = concurrent.futures.ThreadPoolExecutor(POOL_SIZE, thread_name_prefix="sound-admin")
        self._ops: queue.SimpleQueue = queue.SimpleQueue()      # operator commands, one thread
        self._ctl: queue.SimpleQueue = queue.SimpleQueue()      # lock/unlock, one thread
        self._seq_mu = threading.Lock()
        self.applied_seq = self.newest_seq = seq
        self._push = threading.Event()
        self._closing = False
        svc.adopt_lock(locked)          # the server's state; never saved here

    # ---- replies -------------------------------------------------------------------------------------------------
    def _send(self, head: dict, blob: bytes = b"") -> None:
        try:
            self.conn.send(head, blob)
        except OSError:
            pass                       # the server is gone: the reader sees EOF and ends the process

    def _answer(self, rid: Any, fn) -> None:
        try:
            result = fn()
            self._send({"t": "res", "id": rid, "ok": True}, proto.dumps(result))
        except SoundError as e:
            self._send({"t": "res", "id": rid, "ok": False,
                        "error": {"code": e.code, "message": e.message, "status": e.status, "extra": e.extra}})
        except Exception:
            log.exception("sound request failed")
            self._send({"t": "res", "id": rid, "ok": False,
                        "error": {"code": "internal", "message": "Interner Fehler im Sound-Dienst.", "status": 500}})

    # ---- threads -------------------------------------------------------------------------------------------------
    def _wake_pusher(self) -> None:
        self._push.set()

    def _push_loop(self) -> None:
        last = None
        while not self._closing:
            self._push.wait(5.0)
            self._push.clear()
            try:
                snap = self.svc.snapshot()
                if snap != last:
                    self.conn.send({"t": "snap", "sound": snap})
                    last = snap
            except OSError:
                return
            except Exception:
                log.exception("sound: snapshot not pushed")
            time.sleep(PUSH_MIN_S)

    @staticmethod
    def _close_fds(fds) -> None:
        for fd in fds:
            try:
                os.close(fd)
            except OSError:
                pass

    def _run_req(self, rid: Any, op: str, args: dict, blob: bytes, fds: list, deadline: float | None) -> None:
        """One request on its thread; dropped when the server's deadline passed while it waited (answered 503)."""
        if deadline is not None and time.monotonic() > deadline:
            self._close_fds(fds)
            self._send({"t": "res", "id": rid, "ok": False,
                        "error": {"code": "busy", "message": "Der Sound-Dienst antwortet nicht.", "status": 503}})
            return
        self._answer(rid, lambda: self.svc.handle(op, args, blob, fds, deadline=deadline))

    def _op_loop(self) -> None:
        while True:
            item = self._ops.get()
            if item is None:
                return
            self._run_req(*item)

    def _ctl_loop(self) -> None:
        """MUSIK STOPP / START, one at a time, in the order the server sent them; only the newest number is applied."""
        while True:
            item = self._ctl.get()
            if item is None:
                return
            rid, seq, locked, resume = item
            with self._seq_mu:
                stale = seq <= self.applied_seq or seq < self.newest_seq
                if not stale:
                    self.applied_seq = seq
            if stale:
                self._send({"t": "res", "id": rid, "ok": True}, proto.dumps({"ok": True, "stale": True,
                                                                             "locked": bool(self.svc.locked)}))
            elif locked:
                self._answer(rid, lambda r=rid: self.svc.lock_music(on_silent=lambda: self._send({"t": "ack", "id": r})))
            else:
                self._answer(rid, lambda r=resume: self.svc.unlock_music(r))

    def _on_lock_cmd(self, rid: Any, op: str, args: dict) -> None:
        """The reader: a newer lock sets the flag at once (automatic events stop now), the lock thread does the rest."""
        try:
            seq = int(args.get("seq"))
            locked = args.get("locked", op == "lock")
            if not isinstance(locked, bool) or locked != (op == "lock"):
                raise ValueError("locked")
        except (TypeError, ValueError):
            self._send({"t": "res", "id": rid, "ok": False,
                        "error": {"code": "bad_args", "message": "Ungültige Sperre.", "status": 400}})
            return
        with self._seq_mu:
            if seq > self.newest_seq:
                self.newest_seq = seq
                if locked:
                    self.svc.locked = True
        self._ctl.put((rid, seq, locked, bool(args.get("resume", True))))

    # ---- the reader ----------------------------------------------------------------------------------------------
    def run(self) -> None:
        self.svc.on_publish = self._wake_pusher
        threading.Thread(target=self._push_loop, name="sound-pusher", daemon=True).start()
        threading.Thread(target=self._ctl_loop, name="sound-lock", daemon=True).start()
        threading.Thread(target=self._op_loop, name="sound-operator", daemon=True).start()
        try:
            self.svc.startup()
        except Exception:
            log.exception("sound: startup step failed")
        self._send({"t": "hello", "pid": os.getpid()})
        self._push.set()
        try:
            while True:
                head, blob, fds = self.conn.recv()
                t = head.get("t")
                if t == "state":
                    for fd in fds:
                        os.close(fd)
                    st = head.get("state")
                    if isinstance(st, dict):
                        try:
                            self.svc.on_state(st, resync=bool(head.get("resync")))
                        except Exception:
                            log.exception("sound: snapshot not handled")
                elif t == "ping":
                    self._send({"t": "pong", "busy_s": round(self.svc.worker_busy_s(), 2)})
                elif t == "req":
                    rid, op, args = head.get("id"), str(head.get("op", "")), head.get("args") or {}
                    dl = head.get("dl")
                    dl = float(dl) if isinstance(dl, (int, float)) and not isinstance(dl, bool) else None
                    if not isinstance(args, dict):
                        args = {}
                    if op in LOCK_OPS:
                        self._close_fds(fds)
                        self._on_lock_cmd(rid, op, args)
                    elif op in OPERATOR_OPS:
                        self._ops.put((rid, op, args, blob, fds, dl))
                    else:
                        self.pool.submit(self._run_req, rid, op, args, blob, fds, dl)
                elif t == "close":
                    break
                else:
                    self._close_fds(fds)
        except (EOFError, OSError, ValueError) as e:
            if not isinstance(e, EOFError):
                log.warning("sound: connection to the server lost: %s", e)
        except BaseException:
            log.exception("sound: reader failed")
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """The voices first (no mpv outlives this process, also without systemd), then the service, bounded."""
        self._closing = True
        self._push.set()
        self._ops.put(None)
        self._ctl.put(None)
        killed = kill_children()
        if killed:
            log.warning("sound: %d child process(es) did not end on SIGTERM: killed", killed)
        t = threading.Thread(target=self.svc.close, name="sound-close", daemon=True)
        t.start()
        t.join(CLOSE_BUDGET_S)
        self.conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="stadionuhr.sound.daemon")
    ap.add_argument("--fd", type=int, required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--locked", action="store_true")
    ap.add_argument("--seq", type=int, default=0)
    ap.add_argument("--factory")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(levelname)s sound[%(process)d] %(name)s: %(message)s")
    code = 0
    try:
        sock = socket.socket(fileno=a.fd)
        conn = proto.Conn(sock, MAX_HEAD, MAX_BLOB)
        svc = _load_factory(a.factory)(Path(a.data))
        Daemon(conn, svc, locked=a.locked, seq=a.seq).run()
    except BaseException:
        log.exception("sound: fatal error")
        code = 1
        try:
            kill_children()
        except (OSError, ValueError) as e:
            log.warning("sound: children not ended: %s", e)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)                    # pool threads may still sit in systemctl: do not wait for them


if __name__ == "__main__":
    sys.exit(main())
