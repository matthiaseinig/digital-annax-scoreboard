"""Line test for the scoreboard link (issue #185): fixed reference telegrams on the XP and XD lines, without SSH.

The XP telegram is the one of the reference script by Christian Fischbach (fishbach), every 2 s; the XD telegram is a
real penalty pair from our encoder (home 2:00 standing, guest dark); with both lines the XD pair follows the XP one 1 s later. While the test runs the normal sending is paused (the TX queues' gate and
``Engine._sending`` look at ``engine.line_test_on``); it resumes, with a full refresh, when the test ends: Stop, the
panel stopped asking (page left), 5 minutes, a game appearing on the board, or a server restart (the state lives in
memory only, so a new process never starts paused). Horn telegrams are never sent: the frames are the two constants
below and nothing else.

``XP_FRAME`` is what ``protocol.encode_score(12, 10, 1)`` produces. The reference script's XD bytes
(``XD_REFERENCE_FRAME``) are not valid (0x41 is no digit byte, the picture is unknown), so the panel does not send them;
tools/line_test.py does with ``--reference``. That script carries the same constants for a shell without the app.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from . import protocol

log = logging.getLogger(__name__)

XP_FRAME = bytes.fromhex("62 3f 31 32 3f 31 30 31 3f 3f 20 03")   # score 12 : 10, period 1 (the reference script's)
# XD: a real penalty telegram of our own encoder: home, row 1 = "2" (a 2:00 minor), row 2 empty, no 10 Min lamp; guest
# dark. Standing: the same bytes every period, nothing counts down. The wire has no player number (the open bytes
# [3..4] and [7..8] stay blank), so the board shows the time only.
XD_FRAMES = (protocol.encode_penalties("home", "2", ""), protocol.encode_penalties("guest", "", ""))
XD_REFERENCE_FRAME = bytes.fromhex("62 3f 3f 41 3f 31 30 31 3f 3f 20 03")   # the reference script's XD bytes (not valid; tools/line_test.py --reference)
FRAMES = {"xp": (XP_FRAME,), "xd": XD_FRAMES}
PAIR_GAP_S = 0.014   # g and h of one XD update, as the engine sends them
CHOICES = {"xp": ["xp"], "xd": ["xd"], "both": ["xp", "xd"]}
PERIOD_S = 2.0       # every line gets its telegram this often
OFFSET_S = 1.0       # both lines: the XD telegram follows the XP one this late
MAX_S = 300.0        # the test ends by itself after 5 minutes
IDLE_S = 12.0        # ... and when the panel has not asked for this long (page left, tab closed)
WATCH_S = 0.25       # how often the sender looks for a reason to end (a game, TX off ...) while it waits

TEXT = {
    "bad_line": "Unbekannte Leitung (xp, xd oder both).",
    "no_line": "Diese Leitung ist nicht eingerichtet (XD: Dienst mit --xd-port starten).",
    "running": "Der Leitungstest läuft schon.",
    "game_on_board": "Ein Spiel steht auf der Tafel. Den Leitungstest erst ohne Spiel starten, vor dem Spiel erst „Zurücksetzen“.",
    "clock_running": "Die Spieluhr läuft. Den Leitungstest erst ohne Spiel starten.",
    "board_muted": "Tafel nicht ansteuern ist an: die Tafel bekommt nichts.",
    "tx_off": "An die Tafel senden ist aus. Erst einschalten.",
    "shutdown": "Der Pi fährt gerade herunter.",
    "error": "Der Leitungstest ließ sich nicht starten.",
}

# Refusal and end reason while the test mode is on (issue #223, testmode.py). Kept apart from TEXT, whose codes the panel
# translates (linetest.err.*): the panel shows the test mode banner instead.
TEST_MODE_TEXT = "Testmodus aktiv: senden nur auf der Testseite"


TRAINER_TEXT = "Der Leitungstest läuft. Erst am Panel beenden (Admin, System), dann den Modus starten."


class LineTestRefused(Exception):
    def __init__(self, code: str):
        super().__init__(TEST_MODE_TEXT if code == "test_mode" else TEXT.get(code, code))
        self.code = code
        self.status = 400 if code == "bad_line" else 409


class LineTest:
    def __init__(self, engine: Any, period_s: float = PERIOD_S, offset_s: float = OFFSET_S, max_s: float = MAX_S,
                 idle_s: float = IDLE_S):
        self.engine = engine
        self.period_s, self.offset_s, self.max_s, self.idle_s = period_s, offset_s, max_s, idle_s
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._which: str | None = None
        self._started = 0.0
        self._seen = 0.0
        self._reason = "stopped"
        self._sent = {"xp": 0, "xd": 0}
        self.last_stop: str | None = None
        self.error: str | None = None

    @property
    def active(self) -> bool:
        return self._thread is not None

    # ---- checks -------------------------------------------------------
    def refusal(self, which: str | None = None) -> str | None:
        """The code of what keeps a test from starting (or running) now, else None."""
        e = self.engine
        if e.shutdown:
            return "shutdown"
        if getattr(e, "test_mode_on", False):    # test mode (issue #223): only the test page sends
            return "test_mode"
        if e.board.clock.running:
            return "clock_running"
        if e.game_on_board():
            return "game_on_board"
        if e.board_mute:
            return "board_muted"
        names = CHOICES.get(which or "xp", [])
        if any(n in e.lines and not e.lines[n].tx_enabled for n in names):
            return "tx_off"
        return None

    # ---- control ------------------------------------------------------
    def start(self, which: str) -> dict:
        if which not in CHOICES:
            raise LineTestRefused("bad_line")
        if any(n not in self.engine.lines for n in CHOICES[which]):
            raise LineTestRefused("no_line")
        with self._lock:
            if self.active:
                raise LineTestRefused("running")
            code = self.refusal(which)
            if code:
                raise LineTestRefused(code)
            now = time.monotonic()
            self._which, self._started, self._seen = which, now, now
            self._sent = {"xp": 0, "xd": 0}
            self.last_stop = self.error = None
            self._reason = "stopped"
            self._stop.clear()
            self.engine.line_test_on = True          # the normal sending is held back from here on
            self._thread = threading.Thread(target=self._run, args=(which,), name="line-test", daemon=True)
            try:
                self._thread.start()
            except Exception as exc:  # noqa: BLE001 - no thread: the pause must not stay on
                self._thread = None
                self.engine.line_test_on = False
                self.error = f"thread: {exc}"
                raise LineTestRefused("error") from exc
        return self.status()

    def stop(self, reason: str = "stopped") -> dict:
        """End the test and wait for the thread: nothing is written once this returned. Never raises."""
        try:
            with self._lock:
                thread = self._thread
                if thread is not None:
                    self._reason = reason
                    self._stop.set()
            if thread is not None and thread is not threading.current_thread():
                thread.join(5.0)
        except Exception:  # noqa: BLE001 - a stop is the way out; it must not fail
            log.exception("line test: stop failed")
            self.engine.line_test_on = False
        return self.status()

    def end_for_game(self) -> None:
        """A game action (score, clock, horn, penalty, preset ...) is about to be applied: end the test first and
        synchronously, so normal sending is back before the action reaches the engine (server.py: the operator router's end_line_test dependency)."""
        if self.active:
            self.stop("game")

    def touch(self) -> None:
        """The panel is still looking at the test."""
        self._seen = time.monotonic()

    def status(self) -> dict:
        now = time.monotonic()
        running = self.active
        return {"running": running, "line": self._which if running else None,
                "elapsed_s": round(now - self._started, 1) if running else 0.0,
                "remaining_s": round(max(0.0, self.max_s - (now - self._started)), 1) if running else 0.0,
                "sent": dict(self._sent), "last_stop": self.last_stop, "error": self.error,
                "lines": sorted(self.engine.lines), "blocked": None if running else self.refusal(),
                "period_s": self.period_s, "offset_s": self.offset_s, "max_s": self.max_s}

    # ---- sender thread ------------------------------------------------
    def _plan(self, which: str) -> list[tuple[str, float]]:
        names = CHOICES[which]
        return [(n, self.offset_s * i) for i, n in enumerate(names)]

    def _watch(self) -> str | None:
        e = self.engine
        if time.monotonic() - self._seen > self.idle_s:
            return "page_left"
        if e.shutdown:
            return "shutdown"
        if getattr(e, "test_mode_on", False):
            return "test_mode"
        if e.board.clock.running or e.game_on_board() or e.disco or e.god.active:   # Eisdisco, Freier Lauf, Gott-Modus: board use
            return "game"
        if e.board_mute:
            return "board_muted"
        if any(n in e.lines and not e.lines[n].tx_enabled for n in CHOICES.get(self._which or "", [])):
            return "tx_off"
        return None

    def _wait_until(self, due: float, end: float) -> str | None:
        """Sleep to ``due`` (a monotonic instant). A reason when the test must end first."""
        while True:
            now = time.monotonic()
            if self._stop.wait(min(WATCH_S, max(0.0, min(due, end) - now))):
                return self._reason
            now = time.monotonic()
            if now >= end:
                return "timeout"
            why = self._watch()
            if why:
                return why
            if now >= due:
                return None

    def _run(self, which: str) -> None:
        reason = "stopped"
        try:
            end = self._started + self.max_s
            plan = self._plan(which)
            n = 0
            while True:
                for name, off in plan:
                    why = self._wait_until(self._started + n * self.period_s + off, end)
                    if why:
                        reason = why
                        return
                    try:
                        for i, frame in enumerate(FRAMES[name]):
                            if i:
                                time.sleep(PAIR_GAP_S)   # a pair is always completed: the board never gets half an update
                            self.engine.lines[name].send(frame)
                    except Exception as exc:  # noqa: BLE001 - a dead port ends the test and says so
                        self.error = f"{name}: {exc}"
                        reason = "error"
                        return
                    self._sent[name] += 1
                n += 1
        except Exception as exc:  # noqa: BLE001 - anything unexpected is an error, never a normal stop
            log.exception("line test failed")
            self.error = f"{type(exc).__name__}: {exc}"
            reason = "error"
        finally:
            with self._lock:
                self._thread = None
                self.engine.line_test_on = False
                self.last_stop = reason
            try:
                self.engine.refresh_board()      # the board gets its game state back on the next step
            except Exception:  # noqa: BLE001
                log.exception("line test: refresh after the test failed")


# Routes of the operator router that do not touch the board: a request to them never ends a line test.
# Board routes this does NOT cover, and why they are still safe during a test:
# - hockey-online (/api/ho) game changes and anything else that changes the game without this dependency: the sender
#   thread sees a game on the board, a running clock, Eisdisco or Gott-Modus within WATCH_S and ends the test (backstop);
# - explicit telegram sends (lab, commands, effects, replay): Engine.refuse_if_muted raises TxBlocked while a test runs,
#   so they are refused, never held back and never sent late.
# /api/eisplan/adopt puts a game on the board and does end the test (see ends_test).
GAME_EXEMPT = ("/api/system/", "/api/admin/", "/api/session", "/api/config", "/api/display", "/api/light", "/api/sound",
               "/api/music", "/api/hd/", "/api/eisplan", "/api/eismeister", "/api/remote", "/api/trainer", "/api/history")


def ends_test(method: str, path: str) -> bool:
    """True for a write request to a route that can change the board."""
    if method in ("GET", "HEAD", "OPTIONS"):
        return False
    return path == "/api/eisplan/adopt" or not path.startswith(GAME_EXEMPT)
