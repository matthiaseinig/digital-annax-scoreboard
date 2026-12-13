"""The server's side of the sound process (docs/SOUND.md, "Isolation").

The soundboard (mixer, mpv players, board and library parsing, event rules) runs in its own OS process,
``python -m stadionuhr.sound.daemon``, so nothing it does (a regex, a big JSON, a hung mpv, a slow disk) can hold this
process's GIL or block the asyncio loop that sends the scoreboard telegrams. This module is all the server runs:

* the engine listener appends the full snapshot to a bounded deque and returns (no lock, no I/O, no JSON); a writer
  thread serializes and sends. When the deque is full the oldest snapshot is dropped and the next one carries
  ``resync`` (the sound process then re-baselines instead of guessing).
* ``snapshot()`` returns the last ``sound`` dict the sound process pushed (cached, lock-free), with ``locked`` from
  the server (the pushed value is ignored).
* API calls are request/response with a timeout (default 2 s, then 503 ``busy``). Every request carries a deadline
  shortly before that timeout; the writer and the sound process drop a request whose deadline passed, so a request
  answered 503 never runs later. Results come back as raw JSON bytes that go straight into the HTTP response: the
  server never parses a board or a library listing.
* A watchdog pings the process and restarts it (with backoff) when it dies, stops answering or its worker is stuck;
  the process runs in its own process group, which is killed as a whole (mpv voices included).
* MUSIK STOPP has exactly one owner, this class: ``_locked`` (in memory, authoritative) is saved by a persister thread
  in ``sound-lock.json`` (atomic; a failed write is logged and reported, the lock holds anyway). Since issue #372 no HTTP
  route sets it (410) and a start lifts a saved lock (``_lift_saved_lock``): the machinery stays, only ``request("lock")``
  reaches it. Every lock and unlock
  takes ``_lock_mu``, sets ``_locked``, takes the next sequence number and queues ``lock``/``unlock`` with the desired
  state and that number; the sound process applies only the newest number and never saves or decides the lock. A
  spawn reads the state under the same mutex (``--locked --seq``) and every ``hello`` is answered with the current
  state (state sync), so a process spawned just before a lock still ends locked. Play requests are refused here while
  locked. If a running process does not confirm silence within LOCK_ACK_S (or answers with an error), its whole
  process group is killed and a new, locked process is started, and the phone's Bluetooth stream (played by PipeWire,
  outside the group) is muted.
* ``close()`` never blocks on the socket: it shuts down the sending side (EOF for the process, wakes a stuck writer),
  waits CLOSE_WAIT_S and then kills the process group.

Only the stdlib, ``proto``, ``errors`` and ``..durable`` (stdlib only) are imported here.
"""

from __future__ import annotations

import collections
import itertools
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..durable import atomic_write_bytes
from . import proto
from .bluetooth import silence_bluetooth_streams
from .errors import SoundError

log = logging.getLogger(__name__)

REQUEST_TIMEOUT_S = 2.0       # an API call waits this long, then 503 "busy"
LOCK_ACK_S = 0.35             # MUSIK STOPP: silence confirmed by then, else the process group is killed (the sound
                              # process needs at most 0.15 s for the voices plus 0.1 s to reap killed ones)
PING_EVERY_S = 0.5
PING_TIMEOUT_S = 2.0          # no pong for this long: the process is hung, restart it
STARTUP_TIMEOUT_S = 15.0      # a new process must say hello by then (Python starting from an SD card is slow)
WORKER_STUCK_S = 15.0         # the sound worker inside one step for this long (IPC calls time out after 0.3 s): restart
STATE_QUEUE_MAX = 64          # engine snapshots waiting for the writer; more: drop the oldest, next one carries resync
BACKOFF_S = (0.0, 0.0, 0.5, 1.0, 2.0, 4.0, 8.0)   # delay before the n-th spawn within BACKOFF_WINDOW_S (the first is the start)
BACKOFF_WINDOW_S = 60.0
MAX_HEAD = 256 * 1024         # what the server accepts from the sound process (a snapshot is about 1 KB)
MAX_BLOB = 32 * 1024 * 1024   # a response body (board, library listing)
CLOSE_WAIT_S = 1.0            # close(): the process exits by itself within this (EOF), else its group is killed
CLOSE_BUDGET_S = 2.0          # close() returns within about this, whatever the process does
DEADLINE_MARGIN_S = 0.1       # a request's deadline lies this much before its timeout (the 503): a command never starts
                              # after its deadline (it is dropped); one that started in the last 0.1 s may end after the 503
PERSIST_WAIT_S = 1.0          # lock/unlock wait this long for the lock file to be written (to report a failed save)
LOCK_FILE = "sound-lock.json"
GATED = frozenset({"play", "play_event", "test_tone", "preview", "disco_play", "disco_next", "player_play", "player_next",
                   "player_prev"})     # refused here while MUSIK STOPP holds

BUSY = ("busy", "Der Sound-Dienst antwortet nicht.", 503)
DOWN = ("restarting", "Der Sound-Dienst startet neu.", 503)
LOCKED = ("locked", "MUSIK STOPP ist aktiv.", 423)
PERSIST_WARNING = "Die Einstellung gilt, konnte aber nicht gespeichert werden (Speicher voll oder schreibgeschützt)."

_BT_DEFAULT = {"available": False, "pairing": False, "pair_remaining_s": None, "connected": False, "playing": False,
               "request": None, "busy": False, "error": None, "rev": 0}
_MUSIC_IDLE = {"playing": False, "paused": False, "held": False, "user_paused": False, "tile_id": None, "name": None,
               "pos_ms": None, "dur_ms": None}


def _default_snapshot() -> dict:
    return {"available": False, "locked": False, "music": dict(_MUSIC_IDLE), "effects": [],
            "volume": {"master": 0.8, "music": 1.0}, "error": "starting",
            "bluetooth": dict(_BT_DEFAULT)}


class Reply:
    """A result as raw JSON bytes (straight into the HTTP response); ``json()`` parses it when the server needs it."""

    __slots__ = ("raw",)

    def __init__(self, raw: bytes):
        self.raw = raw

    def json(self) -> Any:
        return json.loads(self.raw) if self.raw else None


class _Pending:
    __slots__ = ("ack", "acked", "blob", "done", "error", "ok")

    def __init__(self) -> None:
        self.ack, self.done = threading.Event(), threading.Event()     # ack: woken by the ack and by any answer
        self.ok, self.acked, self.blob, self.error = False, False, b"", None

    def fail(self, err: tuple) -> None:
        if not self.done.is_set():
            self.error = SoundError(*err)
            self.done.set()
        self.ack.set()


class _Gen:
    """One sound process and its connection."""

    def __init__(self, proc: subprocess.Popen, conn: proto.Conn, n: int):
        self.proc, self.conn, self.n = proc, conn, n
        self.pending: dict[int, _Pending] = {}
        self.dead = False
        self.synced = False                 # the state sync after hello is queued: engine snapshots may go out
        self.ready = threading.Event()
        self.started = time.monotonic()
        self.last_pong = time.monotonic()
        self.busy_s = 0.0


class SoundClient:
    def __init__(self, data_dir: str | Path, *, python: str | None = None, factory: str | None = None,
                 env: dict | None = None, request_timeout: float = REQUEST_TIMEOUT_S, lock_ack_s: float = LOCK_ACK_S,
                 ping_every: float = PING_EVERY_S, ping_timeout: float = PING_TIMEOUT_S,
                 bt_silence: Callable[[], Any] | None | str = "real"):
        self.data_dir = Path(data_dir)
        self.library_root = self.data_dir / "sounds"
        self.python, self.factory, self.extra_env = python or sys.executable, factory, dict(env or {})
        self.request_timeout, self.lock_ack_s = request_timeout, lock_ack_s
        self.ping_every, self.ping_timeout = ping_every, ping_timeout
        self._mu = threading.Lock()                        # pending maps, generation swap (never held across I/O)
        self._lock_mu = threading.Lock()                   # MUSIK STOPP: state, sequence, queueing order, spawn read
                                                           # (order: _lock_mu before _mu; never held across a wait)
        self._locked = False                               # MUSIK STOPP: the one owner (in memory, authoritative); never
                                                           # set at a start (issue #372): a lock saved before is lifted
        self._seq = 0                                      # the sequence number of the last lock/unlock
        self._p_cv = threading.Condition()                 # the lock file: what to write, what was written
        self._p_gen = self._p_written = 0
        self._p_value = self._locked
        self._p_ok = True
        self._p_thread: threading.Thread | None = None
        # "real" is looked up here, not in the signature, so a test can replace silence_bluetooth_streams for every client
        self._bt_silence = silence_bluetooth_streams if bt_silence == "real" else bt_silence
        self._bt_silencer: threading.Thread | None = None
        if self._load_lock():
            self._lift_saved_lock()
        self._ctrl: collections.deque = collections.deque()      # (gen, head, blob, fds) requests and pings
        self._states: collections.deque = collections.deque()    # engine snapshots (the listener only appends)
        self._wake = threading.Event()                     # the writer has something to send
        self._resync = False
        self._snap: dict = _default_snapshot()
        self._gen: _Gen | None = None
        self._gens = itertools.count(1)
        self._ids = itertools.count(1)
        self._closing = False
        self._started = False
        self._kick = threading.Event()                     # wakes the watchdog (restart now)
        self._restarts: collections.deque = collections.deque()
        self._touch: Callable[[], None] | None = None
        self._writer: threading.Thread | None = None
        self._watchdog: threading.Thread | None = None
        self.restarts = 0                                  # for tests and the log

    # ---- lifecycle ---------------------------------------------------------------------------------------------
    def start(self) -> None:
        """Start the writer and the watchdog; the watchdog spawns the process at once. Never blocks on the process."""
        if self._started:
            return
        self._started = True
        self._writer = threading.Thread(target=self._write_loop, name="soundclient-writer", daemon=True)
        self._watchdog = threading.Thread(target=self._watch_loop, name="soundclient-watchdog", daemon=True)
        self._writer.start()
        self._watchdog.start()

    def close(self) -> None:
        """End the process: EOF on the socket (it stops its voices and exits), after CLOSE_WAIT_S its process group is
        killed. Never blocks on the socket (no send, no send lock): returns within about CLOSE_BUDGET_S."""
        end = time.monotonic() + CLOSE_BUDGET_S
        with self._mu:
            self._closing = True
            gen = self._gen             # a process spawned after this is ended by _spawn itself (it sees _closing)
        self._kick.set()
        self._wake.set()
        if gen is not None and not gen.dead:
            gen.conn.shutdown_write()   # EOF for the process; a writer stuck in a full socket fails with EPIPE
            try:
                gen.proc.wait(CLOSE_WAIT_S)
            except subprocess.TimeoutExpired:
                log.warning("sound process did not exit within %.0f s: killed", CLOSE_WAIT_S)
        if gen is not None:
            self._kill(gen, "closing")
        for t in (self._watchdog, self._writer):
            if t is not None and t is not threading.current_thread():
                t.join(max(0.0, min(0.5, end - time.monotonic())))
        late = self._gen
        if late is not None and late is not gen:
            self._kill(late, "closing")
        with self._p_cv:                # the last lock state reaches the file if the disk allows it
            self._p_cv.notify_all()
            self._p_cv.wait_for(lambda: self._p_written >= self._p_gen, max(0.0, end - time.monotonic()))

    @property
    def up(self) -> bool:
        g = self._gen
        return g is not None and not g.dead and g.ready.is_set()

    @property
    def pid(self) -> int | None:
        g = self._gen
        return g.proc.pid if g is not None and not g.dead else None

    # ---- the engine side -----------------------------------------------------------------------------------------
    def attach(self, engine: Any) -> None:
        orig = engine.state

        def with_sound() -> dict:
            s = orig()
            s["sound"] = self.snapshot()
            return s

        engine.state = with_sound
        engine.add_listener(self.on_engine_event)
        self._touch = getattr(engine.board, "touch", None)

    def on_engine_event(self, event: dict) -> None:
        """The engine listener (runs on the asyncio loop): append and return. No lock, no I/O, no serialization."""
        if event.get("type") != "state":
            return
        self._states.append(event["state"])
        if len(self._states) > STATE_QUEUE_MAX:
            try:
                self._states.popleft()
            except IndexError:
                pass
            self._resync = True
        self._wake.set()

    def snapshot(self) -> dict:
        """Lock-free: the last pushed ``sound`` dict, ``locked`` from the server (the one owner), unavailable while the
        process is down."""
        out = {**self._snap, "locked": self._locked}
        if not self.up:
            out["available"] = False
            out["error"] = "starting" if self.restarts == 0 else "restarting"
        return out

    def _changed(self) -> None:
        if self._touch:
            try:
                self._touch()
            except Exception:
                log.exception("sound: engine touch failed")

    # ---- requests --------------------------------------------------------------------------------------------------
    def request(self, op: str, args: dict | None = None, blob: bytes = b"", fds: tuple | list = (),
                timeout: float | None = None) -> Reply:
        """One API call. ``fds`` are duplicated here (the caller keeps its own). Raises SoundError (503 on timeout).
        The request carries a deadline before the timeout: the writer and the sound process drop it after that, so a
        request answered 503 never runs later."""
        if op == "lock":
            return self._lock()
        if op == "unlock":
            return self._unlock(args or {}, timeout)
        if op in GATED and self._locked:
            raise SoundError(*LOCKED)
        wait = timeout or self.request_timeout
        p, gen = self._send_req(op, args, blob, fds, time.monotonic() + wait - min(DEADLINE_MARGIN_S, wait / 4))
        if p is None:
            raise SoundError(*DOWN)
        if not p.done.wait(wait):
            self._forget(gen, p)
            raise SoundError(*BUSY)
        if p.error is not None:
            raise p.error
        return Reply(p.blob)

    def _send_req(self, op: str, args: dict | None, blob: bytes, fds: tuple | list, deadline: float | None,
                  gen: _Gen | None = None) -> tuple[_Pending | None, _Gen | None]:
        """Queue one request for the writer (FIFO: the order of the calls is the order on the wire)."""
        gen = gen or self._gen
        if gen is None or gen.dead:
            return None, gen
        rid, p = next(self._ids), _Pending()
        dup = [os.dup(fd) for fd in fds]
        with self._mu:
            gen.pending[rid] = p
        head = {"t": "req", "id": rid, "op": op, "args": args or {}}
        if deadline is not None:
            head["dl"] = deadline
        self._ctrl.append((gen, head, blob, dup))
        self._wake.set()
        return p, gen

    def _forget(self, gen: _Gen | None, p: _Pending) -> None:
        if gen is None:
            return
        with self._mu:
            for k, v in list(gen.pending.items()):
                if v is p:
                    del gen.pending[k]

    # ---- MUSIK STOPP: the server is the one owner -----------------------------------------------------------------
    def _set_lock(self, locked: bool, args: dict) -> tuple[_Pending | None, _Gen | None, int]:
        """Under the one mutex: the state (memory, authoritative), the next sequence number, the file write and the
        command, queued in this order. Never waits."""
        with self._lock_mu:
            self._locked = locked
            self._seq += 1
            pgen = self._persist(locked)
            p, gen = self._send_req("lock" if locked else "unlock", {**args, "seq": self._seq, "locked": locked},
                                    b"", (), None)
        self._changed()
        return p, gen, pgen

    def _lock(self) -> Reply:
        """MUSIK STOPP: the state first (the panels show it at once, plays are refused here, any new process starts
        locked), then a running process must confirm silence within LOCK_ACK_S; an error answer or no answer kills its
        process group (no process, no sound) and mutes the Bluetooth stream. A process that has not said hello yet is not waited
        for (its hello sync locks it, nothing counts towards the restart backoff)."""
        p, gen, pgen = self._set_lock(True, {})
        if p is not None and gen.ready.is_set():
            self._await_lock(p, gen)
        else:                           # no process, or still starting: nobody can mute the phone's stream right now
            self._silence_bt()
        out = {"ok": True, "locked": True}
        self._persisted(pgen, out)
        return Reply(proto.dumps(out))

    def _unlock(self, args: dict, timeout: float | None) -> Reply:
        """MUSIK START: the state first; the answer says whether the process resumed the held music. A process that
        does not answer in time gets the command anyway (it is never dropped, only superseded by a newer one)."""
        p, gen, pgen = self._set_lock(False, {"resume": bool(args.get("resume", True))})
        resumed = False
        if p is not None and gen.ready.is_set():
            if p.done.wait(timeout or self.request_timeout):
                if p.error is None:
                    try:
                        resumed = bool((json.loads(p.blob) or {}).get("resumed"))
                    except (ValueError, AttributeError):
                        pass
                elif p.error.code not in (BUSY[0], DOWN[0]):     # the process failed to apply it: restart it unlocked
                    self._dead(gen, f"musik start failed: {p.error.code}")
            else:
                self._forget(gen, p)
        out = {"ok": True, "locked": False, "resumed": resumed}
        self._persisted(pgen, out)
        return Reply(proto.dumps(out))

    def _await_lock(self, p: _Pending, gen: _Gen) -> bool:
        """Silence confirmed within LOCK_ACK_S, or the lock was superseded by a newer command (answered "stale")?
        Anything else (an error answer, no answer, the process died) kills the process group and mutes the Bluetooth stream."""
        p.ack.wait(self.lock_ack_s)
        if p.acked or (p.done.is_set() and p.error is None):
            return True
        why = f"failed ({p.error.code})" if p.error is not None else f"not confirmed within {self.lock_ack_s * 1000:.0f} ms"
        log.error("sound: MUSIK STOPP %s, sound process group killed", why)
        if not gen.dead:
            self._kill(gen, "musik stopp " + why)
        self._kick.set()                # the watchdog respawns it, locked (it reads the state under the mutex)
        self._silence_bt()
        return False

    def _silence_bt(self) -> None:
        """The phone's Bluetooth stream is outside the sound process group (PipeWire plays it): mute it on a thread
        (one at a time, never blocking)."""
        if self._bt_silence is None:
            return
        with self._mu:
            if self._bt_silencer is not None and self._bt_silencer.is_alive():
                return
            self._bt_silencer = threading.Thread(target=self._bt_silence, name="soundclient-bt-silence", daemon=True)
            self._bt_silencer.start()

    def _sync(self, gen: _Gen) -> None:
        """After hello: the current state with the current sequence number, before any engine snapshot (the process
        ignores it when it already applied that number). A process spawned just before a lock ends locked."""
        with self._lock_mu:
            locked = self._locked
            p, _ = self._send_req("lock" if locked else "unlock",
                                  {"seq": self._seq, "locked": locked, "resume": False, "sync": True}, b"", (), None, gen)
            gen.synced = True
        gen.ready.set()
        self._wake.set()
        if locked and p is not None:
            threading.Thread(target=self._await_lock, args=(p, gen), name=f"soundclient-sync-{gen.n}",
                             daemon=True).start()

    # ---- the lock file (only here; the sound process never saves the lock) ------------------------------------------
    def _load_lock(self) -> bool:
        """``sound-lock.json``; before the first save the lock that older versions kept in ``sound-settings.json``
        (or ``config.json``) under ``sound``. Unreadable: unlocked, with a log line (as the settings were before). Only read
        at the start, to lift a saved lock (issue #372, ``_lift_saved_lock``): the server never starts locked."""
        for name in (LOCK_FILE, "sound-settings.json", "config.json"):
            try:
                raw = json.loads((self.data_dir / name).read_text("utf-8"))
            except FileNotFoundError:
                continue
            except (OSError, ValueError, RecursionError) as e:
                log.warning("sound: %s not readable (%s), MUSIK STOPP off", name, e)
                return False
            if not isinstance(raw, dict):
                return False
            v = raw.get("locked") if name == LOCK_FILE else (raw.get("sound") or {}).get("locked")
            return v is True
        return False

    def _lift_saved_lock(self) -> None:
        """Issue #372 (owner 2026-12-13): there is no MUSIK STOPP key any more, so a lock saved before this start (by an
        older version, before a restart or an update) would keep every clock silent with no way to lift it. It is lifted
        here, and the lock file says so, so an older version started after this one (a rollback) starts unlocked too. A
        failed write is logged; the lock is off in memory anyway."""
        log.warning("sound: MUSIK STOPP saved before this start lifted (issue #372: the Pause key only pauses)")
        try:
            self._write_lock_file(False)
        except OSError as e:
            log.error("sound: %s not rewritten (%s); MUSIK STOPP is off anyway", LOCK_FILE, e)

    def _write_lock_file(self, locked: bool) -> None:
        """Atomic and durable: a hidden temp file in the same folder, fsync, rename, fsync the folder (issue #275: a
        power cut right after MUSIK STOPP must not bring the old state back). Raises OSError."""
        atomic_write_bytes(self.data_dir / LOCK_FILE, json.dumps({"locked": locked}).encode("utf-8"),
                           prefix="." + LOCK_FILE + ".")

    def _persist(self, locked: bool) -> int:
        """Under _lock_mu: hand the new state to the persister thread (it writes the newest one). Returns the number
        that _persisted waits for."""
        with self._p_cv:
            self._p_gen += 1
            self._p_value = locked
            if self._p_thread is None or not self._p_thread.is_alive():
                self._p_thread = threading.Thread(target=self._persist_loop, name="soundclient-lockfile", daemon=True)
                self._p_thread.start()
            self._p_cv.notify_all()
            return self._p_gen

    def _persist_loop(self) -> None:
        failed = False
        while True:
            with self._p_cv:
                if not self._p_cv.wait_for(lambda: self._p_written < self._p_gen, 30.0):
                    self._p_thread = None           # idle: the next change starts a new one
                    return
                gen, value = self._p_gen, self._p_value
            try:
                self._write_lock_file(value)
                ok = True
                if failed:
                    log.info("sound: MUSIK STOPP state saved again")
                failed = False
            except OSError as e:
                ok = False
                if not failed:
                    log.error("sound: MUSIK STOPP state not saved (%s); it holds in memory", e)
                failed = True
            with self._p_cv:
                self._p_written, self._p_ok = gen, ok
                self._p_cv.notify_all()

    def _persisted(self, pgen: int, out: dict) -> None:
        """Wait at most PERSIST_WAIT_S for the write that carries change ``pgen``; a failed write is reported."""
        with self._p_cv:
            if self._p_cv.wait_for(lambda: self._p_written >= pgen, PERSIST_WAIT_S) and not self._p_ok:
                out.update(persisted=False, warning=PERSIST_WARNING)

    # ---- writer ----------------------------------------------------------------------------------------------------
    def _write_loop(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            if self._closing:
                self._drain_ctrl()
                return
            synced = self._gen                  # read before the requests go out: if it is synced now, its state
            synced = synced if synced is not None and synced.synced else None   # sync is among them (queued first)
            while self._ctrl:
                gen, head, blob, fds = self._ctrl.popleft()
                try:
                    if gen is not self._gen or gen.dead:
                        raise OSError("old process")
                    if head.get("t") == "req":
                        if "dl" in head and time.monotonic() > head["dl"]:
                            self._fail_frame(gen, head, BUSY)      # the caller gave up (or will before an answer)
                            continue
                        if head.get("op") in GATED and self._locked:
                            self._fail_frame(gen, head, LOCKED)    # MUSIK STOPP came after the request
                            continue
                    gen.conn.send(head, blob, fds)
                except Exception as e:
                    self._fail_frame(gen, head)
                    if gen is self._gen and not gen.dead and not isinstance(e, OSError):
                        log.exception("sound: request not sent")
                    elif gen is self._gen and not gen.dead:
                        self._dead(gen, f"write failed: {e}")
                finally:
                    for fd in fds:
                        try:
                            os.close(fd)
                        except OSError:
                            pass
            if self._states:
                try:
                    state = self._states.popleft()
                except IndexError:
                    continue
                gen = self._gen
                if gen is None or gen.dead or gen is not synced:   # nothing before the state sync after hello
                    self._resync = True
                else:
                    resync, self._resync = self._resync, False
                    try:
                        st = {k: v for k, v in state.items() if k != "sound"}
                        gen.conn.send({"t": "state", "state": st, "resync": resync})
                    except OSError as e:
                        self._resync = True
                        self._dead(gen, f"write failed: {e}")
                    except Exception:
                        self._resync = True
                        log.exception("sound: snapshot not sent")
                if self._states or self._ctrl:
                    self._wake.set()

    def _fail_frame(self, gen: _Gen, head: dict, err: tuple = DOWN) -> None:
        rid = head.get("id")
        if head.get("t") == "req" and rid is not None:
            with self._mu:
                p = gen.pending.pop(rid, None)
            if p is not None:
                p.fail(err)

    def _drain_ctrl(self) -> None:
        while self._ctrl:
            gen, head, _blob, fds = self._ctrl.popleft()
            self._fail_frame(gen, head)
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass

    # ---- reader ----------------------------------------------------------------------------------------------------
    def _read_loop(self, gen: _Gen) -> None:
        try:
            while True:
                head, blob, fds = gen.conn.recv()
                for fd in fds:                       # the sound process never sends files
                    os.close(fd)
                t = head.get("t")
                if t == "snap":
                    self._on_snap(gen, head.get("sound"))
                elif t == "res" or t == "ack":
                    with self._mu:
                        p = gen.pending.get(head.get("id")) if t == "ack" else gen.pending.pop(head.get("id"), None)
                    if p is None:
                        continue
                    if t == "ack":
                        p.acked = True
                    elif head.get("ok"):
                        p.ok, p.blob = True, blob
                        p.done.set()
                    else:
                        e = head.get("error") or {}
                        p.error = SoundError(str(e.get("code", "internal")), str(e.get("message", "")),
                                             int(e.get("status", 500)), **(e.get("extra") or {}))
                        p.done.set()
                    p.ack.set()
                elif t == "pong":
                    gen.last_pong = time.monotonic()
                    gen.busy_s = float(head.get("busy_s") or 0.0)
                elif t == "hello":
                    gen.last_pong = time.monotonic()
                    self._sync(gen)
        except (EOFError, OSError, ValueError) as e:
            if not gen.dead and not self._closing:
                self._dead(gen, f"connection lost: {e}")

    def _on_snap(self, gen: _Gen, snap: Any) -> None:
        """The process's ``sound`` dict; its ``locked`` is ignored (snapshot() overlays the server's)."""
        if isinstance(snap, dict) and gen is self._gen:
            self._snap = snap

    # ---- watchdog --------------------------------------------------------------------------------------------------
    def _dead(self, gen: _Gen, why: str) -> None:
        if gen.dead or self._closing:
            return
        log.warning("sound process %s: %s", gen.proc.pid, why)
        self._kill(gen, why)
        self._kick.set()

    def _kill(self, gen: _Gen, why: str) -> None:
        """The whole process group (the sound process and its mpv voices), at once; never waits long."""
        gen.dead = True
        try:
            os.killpg(gen.proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        gen.conn.close()
        with self._mu:
            pending, gen.pending = list(gen.pending.values()), {}
        for p in pending:
            p.fail(DOWN)
        try:
            gen.proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            log.error("sound process %s did not exit after SIGKILL", gen.proc.pid)

    def _watch_loop(self) -> None:
        while not self._closing:
            gen = self._gen
            try:
                if gen is None or gen.dead or gen.proc.poll() is not None:
                    if gen is not None and not gen.dead:
                        self._dead(gen, f"exited with {gen.proc.returncode}")
                    self._respawn()
                else:
                    now = time.monotonic()
                    if not gen.ready.is_set():
                        if now - gen.started > STARTUP_TIMEOUT_S:
                            self._dead(gen, f"no hello within {STARTUP_TIMEOUT_S:.0f} s")
                            continue
                    elif now - gen.last_pong > self.ping_timeout:
                        self._dead(gen, f"no answer for {now - gen.last_pong:.1f} s")
                        continue
                    if gen.busy_s > WORKER_STUCK_S:
                        self._dead(gen, f"worker stuck for {gen.busy_s:.0f} s")
                        continue
                    self._ctrl.append((gen, {"t": "ping"}, b"", []))
                    self._wake.set()
            except Exception:
                log.exception("sound watchdog step failed")
            self._kick.wait(self.ping_every)
            self._kick.clear()

    def _respawn(self) -> None:
        now = time.monotonic()
        while self._restarts and now - self._restarts[0] > BACKOFF_WINDOW_S:
            self._restarts.popleft()
        delay = BACKOFF_S[min(len(self._restarts), len(BACKOFF_S) - 1)]
        end = time.monotonic() + delay
        while not self._closing and time.monotonic() < end:
            time.sleep(min(0.05, max(0.0, end - time.monotonic())))      # close() ends the wait within 50 ms
        if self._closing:
            return
        self._restarts.append(time.monotonic())
        if self._gen is not None:
            self.restarts += 1
        self._spawn()

    def _spawn(self) -> None:
        parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        with self._lock_mu:             # the same mutex as lock/unlock; a change after this reaches it by the hello sync
            locked, seq = self._locked, self._seq
        args = [self.python, "-m", "stadionuhr.sound.daemon", "--fd", str(child.fileno()), "--data", str(self.data_dir),
                "--seq", str(seq)]
        if locked:
            args.append("--locked")
        if self.factory:
            args += ["--factory", self.factory]
        env = {**os.environ, **self.extra_env}
        pkg_root = str(Path(__file__).resolve().parents[2])      # the folder that holds the stadionuhr package
        env["PYTHONPATH"] = os.pathsep.join(p for p in (pkg_root, env.get("PYTHONPATH")) if p)
        try:
            proc = subprocess.Popen(args, pass_fds=(child.fileno(),), start_new_session=True,
                                    stdin=subprocess.DEVNULL, env=env, close_fds=True)
        except OSError:
            parent.close()
            child.close()
            log.exception("sound process not started")
            return
        child.close()
        gen = _Gen(proc, proto.Conn(parent, MAX_HEAD, MAX_BLOB), next(self._gens))
        self._resync = True
        with self._mu:
            closing = self._closing
            if not closing:
                self._gen = gen
        if closing:                     # close() began meanwhile and will not see this process: end it here
            self._kill(gen, "closing")
            return
        threading.Thread(target=self._read_loop, args=(gen,), name=f"soundclient-reader-{gen.n}", daemon=True).start()
        log.info("sound process started (pid %s%s)", proc.pid, ", locked" if locked else "")


class LocalSound:
    """Direct mode: the HTTP layer drives an in-process SoundService (unit tests). Same interface as SoundClient."""

    def __init__(self, service: Any):
        self.service = service
        self.library_root = service.library.root

    def start(self) -> None:
        pass

    def close(self) -> None:
        self.service.close()

    def attach(self, engine: Any) -> None:
        self.service.attach(engine)

    def snapshot(self) -> dict:
        return self.service.snapshot()

    def request(self, op: str, args: dict | None = None, blob: bytes = b"", fds: tuple | list = (),
                timeout: float | None = None) -> Reply:
        dup = [os.dup(fd) for fd in fds]
        return Reply(proto.dumps(self.service.handle(op, args or {}, blob, dup)))


def adapt(sound: Any) -> Any:
    """A SoundClient (or anything with ``request``) as is; an in-process SoundService wrapped in LocalSound."""
    return sound if hasattr(sound, "request") else LocalSound(sound)
