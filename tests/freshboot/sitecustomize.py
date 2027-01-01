"""Make this host look freshly booted (5 s uptime) to a test run: ``PYTHONPATH=tests/freshboot python -m pytest ...``.

Game events and deadlines use ``time.monotonic`` (the host uptime). The offset is one for the whole process tree, as on a
real boot: the sound process compares a request's deadline, set by the server, with its own ``time.monotonic``
(sound/daemon.py). A shim that shifts only the pytest process makes every such request look expired, and the routes that
ask the sound process (GET /api/backup) answer 503 (#598). Python imports this file in every process that has the folder
on PYTHONPATH."""
import os
import time

_monotonic, _monotonic_ns = time.monotonic, time.monotonic_ns
_offset_ns = int(os.environ.setdefault("STADIONUHR_TEST_BOOT_OFFSET_NS", str(_monotonic_ns() - 5_000_000_000)))
time.monotonic = lambda: _monotonic() - _offset_ns / 1e9
time.monotonic_ns = lambda: _monotonic_ns() - _offset_ns
