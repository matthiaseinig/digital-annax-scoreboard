"""Audio output: the Player interface and the mpv implementation.

One mpv process per voice (a started track), controlled over its JSON IPC socket. The mixer decides everything
(fades, ducking, which voice plays); a player only starts, pauses, sets the volume of and stops voices and reports
where they are. Tests use a strict fake (tests/sound_fakes.py), never a real mpv.

MUSIK STOPP (``silence``/``kill``) may be called from other threads while the sound worker talks to a voice: every
voice has its own IPC connection and its own lock, so a hung voice never delays another, and ``kill`` needs no lock
at all (SIGKILL, then a bounded wait).
"""

from __future__ import annotations

import abc
import json
import logging
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

TONE = "tone:440"          # source name of the test tone (a sine, played through the same path as every sound)
TONE_SECONDS = 3


@dataclass
class PlayerPos:
    pos_ms: int | None = None      # absolute position in the file
    dur_ms: int | None = None      # length of the file, None while unknown
    ended: bool = False


class PlayerError(Exception):
    pass


class Player(abc.ABC):
    @abc.abstractmethod
    def available(self) -> bool: ...

    @abc.abstractmethod
    def start(self, voice_id: str, source: str, *, start_ms: int, end_ms: int | None, loop: bool, volume: float,
              device: str | None) -> None:
        """Start playing. ``source`` is a file path or TONE. Raises PlayerError."""

    @abc.abstractmethod
    def set_volume(self, voice_id: str, volume: float) -> None: ...

    @abc.abstractmethod
    def pause(self, voice_id: str, paused: bool) -> None: ...

    @abc.abstractmethod
    def poll(self, voice_id: str) -> PlayerPos: ...

    @abc.abstractmethod
    def stop(self, voice_id: str) -> None: ...

    @abc.abstractmethod
    def voice_ids(self) -> list[str]:
        """Every voice that may still make a sound (thread safe)."""

    @abc.abstractmethod
    def silence(self, voice_id: str, timeout: float) -> bool:
        """MUSIK STOPP for one voice: volume 0 and pause, confirmed by the player within ``timeout``. Returns whether
        it was confirmed. Thread safe; may be called while another thread talks to the same voice."""

    @abc.abstractmethod
    def kill(self, voice_id: str) -> None:
        """Make the voice silent for sure, now (SIGKILL), without waiting for any lock; poll reports it ended."""

    def close(self) -> None:
        pass


class _Ipc:
    """JSON IPC of one mpv process: one request at a time, events are skipped."""

    def __init__(self, path: str, connect: Callable[[str], Any] | None = None):
        self.path, self._connect, self._sock, self._buf = path, connect or self._unix, None, b""

    @staticmethod
    def _unix(path: str):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.3)
        s.connect(path)
        return s

    def ok(self, *command: Any, timeout: float) -> bool:
        """One command with its own deadline; True only for an mpv "success" answer."""
        if timeout <= 0:
            return False
        try:
            if self._sock is None:
                self._sock, self._buf = self._connect(self.path), b""
            self._sock.settimeout(min(timeout, 0.3))
            try:
                self._sock.sendall(json.dumps({"command": list(command)}).encode() + b"\n")
                while True:
                    while b"\n" not in self._buf:
                        chunk = self._sock.recv(4096)
                        if not chunk:
                            raise OSError("mpv closed the socket")
                        self._buf += chunk
                    line, self._buf = self._buf.split(b"\n", 1)
                    msg = json.loads(line)
                    if "error" in msg:
                        return msg["error"] == "success"
            finally:
                if self._sock is not None:
                    self._sock.settimeout(0.3)
        except (OSError, ValueError):
            self.close()
            return False

    def request(self, *command: Any) -> Any:
        if self._sock is None:
            self._sock, self._buf = self._connect(self.path), b""
        try:
            self._sock.sendall(json.dumps({"command": list(command)}).encode() + b"\n")
            while True:
                while b"\n" not in self._buf:
                    chunk = self._sock.recv(4096)
                    if not chunk:
                        raise OSError("mpv closed the socket")
                    self._buf += chunk
                line, self._buf = self._buf.split(b"\n", 1)
                msg = json.loads(line)
                if "error" in msg:
                    return msg.get("data") if msg["error"] == "success" else None
        except (OSError, ValueError):
            self.close()
            raise

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        self._sock = None


def resolve_binary(name: str, extra_dirs: tuple[str, ...] = ("/opt/homebrew/bin", "/usr/local/bin")) -> str | None:
    """PATH first, then the usual Homebrew folders (a launcher started from the macOS Dock has a short PATH)."""
    found = shutil.which(name)
    if found or os.sep in name:
        return found
    for d in extra_dirs:
        cand = os.path.join(d, name)
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


class MpvPlayer(Player):
    POLL_EVERY_S = 0.1
    LOCK_WAIT_S = 0.5          # the worker waits this long for a voice that MUSIK STOPP is talking to, then skips
    KILL_WAIT_S = 0.1          # after SIGKILL: reap the process, but never wait longer (silent once the signal is sent)

    def __init__(self, binary: str = "mpv", popen: Callable[..., Any] | None = None,
                 connect: Callable[[str], Any] | None = None, clock: Callable[[], float] = time.monotonic):
        self.binary, self._popen, self._connect, self._clock = binary, popen or subprocess.Popen, connect, clock
        self._dir: str | None = None
        self._voices: dict[str, dict] = {}
        self._mu = threading.Lock()        # the voices dict only (never held across IPC or a wait)

    def available(self) -> bool:
        found = resolve_binary(self.binary)
        if found:
            self.binary = found
        return found is not None

    def _sockdir(self) -> str:
        if self._dir is None:
            self._dir = tempfile.mkdtemp(prefix="stadionuhr-mpv-")   # mode 0700
        return self._dir

    def argv(self, voice_id: str, source: str, *, start_ms: int, end_ms: int | None, loop: bool, volume: float,
             device: str | None) -> list[str]:
        a = [self.binary, "--no-video", "--no-terminal", "--really-quiet", "--idle=no", "--audio-display=no",
             "--no-config", "--no-ytdl", f"--input-ipc-server={os.path.join(self._sockdir(), voice_id + '.sock')}",
             f"--volume={round(volume * 100)}", "--volume-max=100"]
        if device:
            a.append(f"--audio-device={device}")
        if source == TONE:
            return a + [f"--length={TONE_SECONDS}", "av://lavfi:sine=frequency=440:sample_rate=48000"]
        if start_ms > 0:
            a.append(f"--start={start_ms / 1000:.3f}")
        if end_ms is not None:
            a.append(f"--end={end_ms / 1000:.3f}")
        if loop:
            a.append("--loop-file=inf")
        return a + ["--", source]

    def start(self, voice_id, source, *, start_ms, end_ms, loop, volume, device):
        args = self.argv(voice_id, source, start_ms=start_ms, end_ms=end_ms, loop=loop, volume=volume, device=device)
        try:
            proc = self._popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            raise PlayerError(str(e)) from e
        sock = os.path.join(self._sockdir(), voice_id + ".sock")
        with self._mu:
            self._voices[voice_id] = {"proc": proc, "ipc": _Ipc(sock, self._connect), "at": -1e9, "pos": PlayerPos(),
                                      "lock": threading.Lock(), "killed": False}

    def _get(self, voice_id: str) -> dict | None:
        with self._mu:
            return self._voices.get(voice_id)

    def _ipc(self, voice_id: str, *command: Any) -> Any:
        v = self._get(voice_id)
        if v is None or v["killed"] or not v["lock"].acquire(timeout=self.LOCK_WAIT_S):
            return None
        try:
            return v["ipc"].request(*command)
        except (OSError, ValueError):
            return None   # socket not up yet or process gone: poll reports the end
        finally:
            v["lock"].release()

    def set_volume(self, voice_id, volume):
        self._ipc(voice_id, "set_property", "volume", round(max(0.0, min(1.0, volume)) * 100, 1))

    def pause(self, voice_id, paused):
        self._ipc(voice_id, "set_property", "pause", bool(paused))

    def poll(self, voice_id):
        v = self._get(voice_id)
        if v is None:
            return PlayerPos(ended=True)
        if v["killed"] or v["proc"].poll() is not None:
            return PlayerPos(ended=True)
        now = self._clock()
        if now - v["at"] >= self.POLL_EVERY_S:
            v["at"] = now
            pos, dur = self._ipc(voice_id, "get_property", "time-pos"), self._ipc(voice_id, "get_property", "duration")
            if isinstance(pos, (int, float)):
                v["pos"] = PlayerPos(round(pos * 1000), round(dur * 1000) if isinstance(dur, (int, float)) else None)
        return v["pos"]

    def stop(self, voice_id):
        with self._mu:
            v = self._voices.pop(voice_id, None)
        if v is None:
            return
        self._quit(v)

    @classmethod
    def _quit(cls, v: dict) -> None:
        proc = v["proc"]
        if proc.poll() is None:
            if not v["killed"] and v["lock"].acquire(timeout=cls.LOCK_WAIT_S):
                try:
                    v["ipc"].request("quit")
                except (OSError, ValueError):
                    pass
                finally:
                    v["lock"].release()
            try:
                proc.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                cls._sigkill(proc)
        v["ipc"].close()

    @classmethod
    def _sigkill(cls, proc: Any) -> None:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=cls.KILL_WAIT_S)      # a process stuck in the kernel must not hang the caller
        except subprocess.TimeoutExpired:
            log.warning("sound: mpv %s did not exit after SIGKILL within %.1f s", getattr(proc, "pid", "?"),
                        cls.KILL_WAIT_S)

    def voice_ids(self) -> list[str]:
        with self._mu:
            return [k for k, v in self._voices.items() if not v["killed"]]

    def silence(self, voice_id, timeout):
        deadline = time.monotonic() + timeout
        v = self._get(voice_id)
        if v is None or v["killed"]:
            return True
        if not v["lock"].acquire(timeout=max(0.0, timeout)):
            return False                         # the worker is stuck in an IPC call to this voice
        try:
            return (v["ipc"].ok("set_property", "volume", 0, timeout=deadline - time.monotonic())
                    and v["ipc"].ok("set_property", "pause", True, timeout=deadline - time.monotonic()))
        finally:
            v["lock"].release()

    def kill(self, voice_id):
        v = self._get(voice_id)
        if v is None:
            return
        v["killed"] = True
        self._sigkill(v["proc"])

    def close(self) -> None:
        with self._mu:
            ids = list(self._voices)
        for vid in ids:
            self.stop(vid)
        if self._dir:
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = None
