"""The signage link service (docs/SIGNAGE.md): the paired screens, and a background worker that switches them by mode.

The StadionUhr sends the mode it is in (signage.mode_name) to every paired screen: at start-up, on every change, again
every ``REFRESH_S`` (10 minutes: a screen that rebooted catches up) and on "jetzt senden". A mode in the release list
(default: ``idle``, the start page) does not control the screens: they get ``DELETE /lan/v1/mode`` instead of a mode.

The scoreboard and the game engine never depend on this: nothing in the engine, the board or an API request of the panel
calls into a screen. One daemon thread polls the mode (a plain read, once a second, only while a screen is paired) and
sends to the screens that are due, each in its own short-lived thread with a 2 s timeout. A dead or slow screen costs
only its own thread; it is shown as a status per screen (a fixed code, never the text of the screen) and tried again
after ``RETRY_S``. A failure is logged once when it starts, without the token.

Storage: config.json section ``signage`` ``{"screens": [{id, name, host, token_id, token, paired_at}], "release": [...]}``.
The token is a secret like the other pairing secrets: the whole section is in backup.SECRET_TOP (a plain backup leaves it
out), config.json is written with mode 0600 (durable.atomic_write_bytes), the public view (``list``) never carries the token.
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
from collections.abc import Callable
from typing import Any

from . import signage
from .signage import Client, SignageError

log = logging.getLogger(__name__)

KEY = "signage"
POLL_S = 1.0
HARD_JOIN_S = 6.0                 # a tick never waits longer than this for a screen's thread
NAME_MAX = 40
PERMANENT = ("rejected", "unmapped")     # no use asking again soon: the pairing or the screen's modeMap must change first


def clean_name(name: Any) -> str:
    n = " ".join(name.split()) if isinstance(name, str) else ""
    if not 1 <= len(n) <= NAME_MAX or any(ord(c) < 32 or ord(c) == 127 for c in n):
        raise SignageError("bad_name")
    return n


class SignageLink:
    def __init__(self, config, mode_fn: Callable[[], str], client: Client | Callable[[str], Client] | None = None, *,
                 refresh_s: float = signage.REFRESH_S, retry_s: float = signage.RETRY_S, poll_s: float = POLL_S,
                 clock: Callable[[], float] = time.monotonic, allow_loopback: bool = False):
        """``client`` is one Client, or (tests) a function from a screen's host to its Client. ``allow_loopback`` is for
        tests with a fake screen on 127.0.0.1; the server never sets it."""
        self.config, self.mode_fn = config, mode_fn
        self.allow_loopback = allow_loopback
        self.client = client or Client()
        self.refresh_s, self.retry_s, self.poll_s, self.clock = refresh_s, retry_s, poll_s, clock
        self._lock = threading.Lock()
        self._rt: dict[str, dict] = {}              # id -> what happened to the screen (memory only)
        self._force: set[str] = set()
        self._force_all = False
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ---- stored records ------------------------------------------------------------------------------------------
    def _section(self) -> dict:
        sec = self.config.get(KEY, {})
        return sec if isinstance(sec, dict) else {}

    def _records(self) -> list[dict]:
        recs = self._section().get("screens", [])
        return [r for r in recs if isinstance(r, dict) and all(isinstance(r.get(k), str) and r[k] for k in ("id", "host", "token"))] \
            if isinstance(recs, list) else []     # a hand-damaged entry (an id that is a list, a host that is a number) is ignored

    def release(self) -> list[str]:
        rel = self._section().get("release")
        if not isinstance(rel, list):
            return list(signage.DEFAULT_RELEASE)
        allowed = (*signage.MODES, signage.IDLE)
        return [x for x in rel if isinstance(x, str) and x in allowed]

    def _client_for(self, host: str) -> Client:
        return self.client(host) if callable(self.client) else self.client

    # ---- the admin's view ----------------------------------------------------------------------------------------
    def list(self) -> list[dict]:
        """Every screen with its status; never the token. state: ``new`` (not sent yet), ``ok`` or ``error`` (with ``code``)."""
        out = []
        with self._lock:
            for r in self._records():
                st = self._rt.get(r["id"], {})
                out.append({"id": r["id"], "name": r.get("name"), "host": r["host"], "url": f"http://{r['host']}:{signage.PORT}",
                            "token_id": r.get("token_id"), "paired_at": r.get("paired_at"),
                            "state": st.get("state", "new"), "code": st.get("code"), "mode": st.get("mode"),
                            "action": st.get("action"), "at": st.get("at")})
        return out

    def pair(self, address: Any, code: Any, name: Any) -> dict:
        """Pair a screen: ``address`` and the one-time ``code`` of its admin page. Returns the public record. Blocking (at
        most the client's timeout): called from a request thread. Raises SignageError with a fixed code."""
        host = signage.parse_address(address, self.allow_loopback)
        if host is None:
            raise SignageError("bad_address")
        code = signage.normalise_code(code)
        if code is None:
            raise SignageError("bad_code")
        name = clean_name(name)
        self._check_room(self._records(), host)
        token, token_id = self._client_for(host).pair(host, code)
        rec = {"id": secrets.token_hex(4), "name": name, "host": host, "token_id": token_id, "token": token,
               "paired_at": int(time.time())}

        def add(sec):
            sec = dict(sec) if isinstance(sec, dict) else {}
            recs = [r for r in sec.get("screens", []) if isinstance(r, dict)] if isinstance(sec.get("screens"), list) else []
            self._check_room(recs, host)
            return {**sec, "screens": [*recs, rec]}
        self.config.update(KEY, add, {})
        with self._lock:
            self._force.add(rec["id"])
        self._wake.set()
        return next(r for r in self.list() if r["id"] == rec["id"])

    @staticmethod
    def _check_room(recs: list[dict], host: str) -> None:
        if any(r.get("host") == host for r in recs):
            raise SignageError("duplicate")
        if len(recs) >= signage.MAX_SCREENS:
            raise SignageError("too_many")

    def unpair(self, screen_id: str) -> bool:
        """Remove the screen and its token from this device and release it (DELETE, best effort, within the 2 s timeout: it
        must not stay on one of our scenes), but only when this clock switched it (a screen this clock never set is not
        touched: it may belong to another clock). A mode change still in flight releases it when it ends. The pairing
        itself is revoked on the screen's admin page."""
        found = []

        def drop(sec):
            sec = dict(sec) if isinstance(sec, dict) else {}
            recs = [r for r in sec.get("screens", []) if isinstance(r, dict)] if isinstance(sec.get("screens"), list) else []
            found.append(any(r.get("id") == screen_id for r in recs))
            return {**sec, "screens": [r for r in recs if r.get("id") != screen_id]}
        rec = next((r for r in self._records() if r["id"] == screen_id), None)
        if rec is None:
            return False
        with self._lock:
            mine = bool(self._rt.get(screen_id, {}).get("mine"))
        self.config.update(KEY, drop, {})
        with self._lock:                             # first forget it: a mode change that is still in flight then releases
            self._rt.pop(screen_id, None)            # the screen itself when it ends (_push), it cannot set it after our DELETE
            self._force.discard(screen_id)
        if mine:
            self._release(rec)
        return bool(found and found[0])

    def send_now(self, screen_id: str | None = None) -> bool:
        """Send the current mode to one screen (or all) at the next moment, without waiting for a change. False for an
        id that is not paired."""
        with self._lock:
            if screen_id is None:
                self._force_all = True
            elif screen_id in {r["id"] for r in self._records()}:
                self._force.add(screen_id)
            else:
                return False
        self._wake.set()
        return True

    # ---- the worker ----------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="signage-link", daemon=True)
            self._thread.start()

    def close(self, timeout: float = 2.0) -> None:
        """Stop the worker, then release the screens that we switched (best effort, within ``signage.SHUTDOWN_S`` in
        total): a screen must not stay on a StadionUhr scene because the StadionUhr went away."""
        self._stop.set()
        self._wake.set()
        t, self._thread = self._thread, None
        if t is not None and t is not threading.current_thread():
            t.join(timeout)
        with self._lock:
            ours = {i for i, st in self._rt.items() if st.get("mine")}
        threads = [threading.Thread(target=self._release, args=(r,), name="signage-release", daemon=True)
                   for r in self._records() if r["id"] in ours]
        for th in threads:
            th.start()
        deadline = time.monotonic() + signage.SHUTDOWN_S
        for th in threads:
            th.join(max(0.0, deadline - time.monotonic()))

    def _release(self, rec: dict) -> None:
        """DELETE the override on one screen; any failure is ignored (the screen's own limit ends it anyway)."""
        try:
            self._client_for(rec["host"]).clear_mode(rec["host"], rec["token"])
        except Exception as e:
            log.info("signage screen %s: not released (%s)", rec["id"], getattr(e, "code", type(e).__name__))

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as e:                   # the worker never dies; the type only, never a message
                log.warning("signage: a round failed (%s)", type(e).__name__)
            self._wake.wait(self.poll_s)
            self._wake.clear()

    def tick(self) -> None:
        """One round: send the current mode to every screen that is due and wait for them (each has its own timeout)."""
        records = self._records()
        if not records:
            with self._lock:
                self._rt.clear()
            return
        try:
            mode = self.mode_fn()
        except Exception as e:
            log.warning("signage: the mode could not be read (%s)", type(e).__name__)
            return
        wanted = ("clear", mode) if mode in self.release() else ("set", mode)
        now = self.clock()
        due = []
        with self._lock:
            force_all, force = self._force_all, set(self._force)
            self._force_all, self._force = False, set()
            for r in records:
                st = self._rt.setdefault(r["id"], {})
                if st.get("busy"):
                    continue
                if force_all or r["id"] in force or self._due(st, wanted, now):
                    st["busy"] = True
                    due.append(r)
        threads = []
        for r in due:
            t = threading.Thread(target=self._push, args=(r, wanted), name="signage-push", daemon=True)
            try:
                t.start()
            except Exception as e:                   # no thread to start (resources): not busy for ever, tried again next round
                with self._lock:
                    self._rt.setdefault(r["id"], {})["busy"] = False
                log.warning("signage screen %s: no thread (%s)", r["id"], type(e).__name__)
            else:
                threads.append(t)
        deadline = time.monotonic() + HARD_JOIN_S
        for t in threads:
            t.join(max(0.0, deadline - time.monotonic()))

    def _due(self, st: dict, wanted: tuple[str, str], now: float) -> bool:
        if st.get("tried") != wanted:
            return True
        if st.get("state") == "error":
            return now - st.get("try_at", now) >= (self.refresh_s if st.get("code") in PERMANENT else self.retry_s)
        return now - st.get("ok_at", now) >= self.refresh_s

    def _push(self, rec: dict, wanted: tuple[str, str]) -> None:
        action, mode = wanted
        code = None
        try:
            client = self._client_for(rec["host"])
            if action == "set":
                with self._lock:
                    if rec["id"] in self._rt:
                        self._rt[rec["id"]]["mine"] = True      # from now on it may be on our scene, even if the answer is lost
                client.put_mode(rec["host"], rec["token"], mode)
            else:
                with self._lock:
                    mine = bool(self._rt.get(rec["id"], {}).get("mine"))
                if mine:                              # nothing to release on a screen this clock never switched
                    client.clear_mode(rec["host"], rec["token"])
        except SignageError as e:
            code = e.code
            if code == "unmapped":                   # the screen has no scene for this mode: back to its own plan
                self._release(rec)
        except Exception as e:                       # never a message: it could carry anything
            log.warning("signage screen %s: unexpected %s", rec["id"], type(e).__name__)
            code = "failed"
        now = self.clock()
        with self._lock:
            st = self._rt.get(rec["id"])
            if st is not None:
                before = (st.get("state"), st.get("code"))
                st.update(busy=False, tried=wanted, try_at=now, state="ok" if code is None else "error", code=code,
                          at=int(time.time()))
                if code is None:
                    st.update(ok_at=now, mode=mode, action=action)
                    if action == "clear":
                        st["mine"] = False
                elif code == "unmapped":
                    st["mine"] = False
                after = (st["state"], st["code"])
        if st is None:                               # unpaired while the call ran
            if action == "set":                      # the PUT may have landed after the removal: release the screen
                self._release(rec)
            return
        if after != before:
            if code is not None:
                log.warning("signage screen %s: %s", rec["id"], code)
            elif before[0] == "error":
                log.info("signage screen %s: reachable again", rec["id"])
