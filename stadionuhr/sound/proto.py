"""Wire format between the server and the sound process (docs/SOUND.md, "Isolation").

One frame: a 12-byte header ``!III`` (length of the JSON head, length of the binary blob, number of file
descriptors), the JSON head (UTF-8), then the blob. File descriptors (uploads) travel as SCM_RIGHTS with the first
bytes of their frame, so the reader hands them to the frame whose header announces them.

Both sides read with caps: a frame larger than the caps is a protocol error and ends the connection (the server then
restarts the sound process). Only the stdlib is imported here: the server side must stay small.
"""

from __future__ import annotations

import array
import collections
import json
import os
import socket
import struct
import threading
from typing import Any

HEADER = struct.Struct("!III")
MAX_FDS = 64                       # per frame (an upload request carries at most 50 files)
ANCILLARY = socket.CMSG_SPACE(MAX_FDS * array.array("i").itemsize)


class ProtocolError(OSError):
    pass


def dumps(obj: Any) -> bytes:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


class Conn:
    """A framed, thread-safe-for-writing connection over a Unix stream socket. One thread reads (``recv``)."""

    def __init__(self, sock: socket.socket, max_head: int, max_blob: int):
        self.sock, self.max_head, self.max_blob = sock, max_head, max_blob
        self._send_mu = threading.Lock()
        self._buf = bytearray()
        self._fds: collections.deque[int] = collections.deque()
        self.closed = False

    # ---- writing ---------------------------------------------------------------------------------------------
    def send(self, head: dict, blob: bytes = b"", fds: tuple[int, ...] | list[int] = ()) -> None:
        """Blocking write of one frame (callers use a writer thread). Raises OSError when the peer is gone."""
        hb = dumps(head)
        if len(fds) > MAX_FDS:
            raise ProtocolError("too many file descriptors")
        data = HEADER.pack(len(hb), len(blob), len(fds)) + hb
        with self._send_mu:
            if fds:
                n = self.sock.sendmsg([data], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))])
                if n < len(data):
                    self.sock.sendall(memoryview(data)[n:])
            else:
                self.sock.sendall(data)
            if blob:
                self.sock.sendall(blob)

    # ---- reading ---------------------------------------------------------------------------------------------
    def _fill(self, n: int) -> None:
        while len(self._buf) < n:
            data, anc, _flags, _addr = self.sock.recvmsg(1 << 16, ANCILLARY)
            for level, kind, payload in anc:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    fds = array.array("i")
                    fds.frombytes(payload[:len(payload) - len(payload) % fds.itemsize])
                    self._fds.extend(fds)
            if not data:
                raise EOFError("peer closed the connection")
            self._buf += data

    def _take(self, n: int) -> bytes:
        self._fill(n)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def recv(self) -> tuple[dict, bytes, list[int]]:
        """The next frame: (head, blob, fds). The caller owns (closes) the fds. Raises EOFError or ProtocolError."""
        hlen, blen, nfds = HEADER.unpack(self._take(HEADER.size))
        if hlen > self.max_head or blen > self.max_blob or nfds > MAX_FDS:
            raise ProtocolError(f"frame too large ({hlen}, {blen}, {nfds})")
        head = json.loads(self._take(hlen))
        blob = self._take(blen) if blen else b""
        if len(self._fds) < nfds:
            raise ProtocolError("file descriptors missing")
        fds = [self._fds.popleft() for _ in range(nfds)]
        if not isinstance(head, dict):
            for fd in fds:
                os.close(fd)
            raise ProtocolError("frame head is not an object")
        return head, blob, fds

    def shutdown_write(self) -> None:
        """End of stream for the peer (it reads EOF after the frames already sent). Never blocks, takes no lock, and
        wakes a writer of this side that is stuck in a full socket (its send fails with EPIPE)."""
        try:
            self.sock.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def close(self) -> None:
        """Wakes a blocked reader or writer (shutdown), then closes. Stray received fds are closed too."""
        self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        while self._fds:
            try:
                os.close(self._fds.popleft())
            except OSError:
                pass
