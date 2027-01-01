"""Resume after an update: the device comes back where it was (docs/UPDATING.md#what-an-update-does).

The marker ``resume.json`` in the data folder holds the game (the autosave format, ``Scoreboard.export_state``), whether it
is a practice (never in game.json, so only this marker brings one back, #397; 1.9.7 and older do not say it: the
game is then no practice, see ``_apply``), the mode (Eisdisco or Freier Lauf), TX and automatic sending (for the record: see below), the light master switch ("Licht automatisch"), the music
player's source (selection only, music never starts by itself), the update (ref, sha, version before) and when and
in which boot it was written.

Who writes it, and when: only the server (the service user), never root.

* ``arm``: when an admin asks for the install (POST /api/system/update/install), after the refusals (clock running,
  no update, an install already running) and before the update unit starts. Covers a server that is killed instead
  of stopped.
* ``on_shutdown``: the lifespan's end. ``update.sh`` restarts the service (install, rollback, recovery after a unit
  timeout) while its status.json still says ``running``; so a shutdown while an update of this target is running is
  the moment right before the update's restart, and the marker is written again with the latest state. An install
  started at the terminal ("stadionuhr update") is found through the target file. Any other shutdown writes nothing.

The next start (``on_start``) restores it only if all of this holds, else it is ignored; it is deleted either way:

* younger than ``MAX_AGE_S`` (15 minutes) and not from the future;
* written in this boot (``/proc/sys/kernel/random/boot_id``): an update restarts the service, it never reboots, so
  another boot id means a power cut or a reboot, which keeps today's passive start (manual "Fortsetzen"); an unknown
  boot id (on either side) proves nothing and counts as another boot;
* status.json of the update says the update reached its restart: ``running`` (health check or rollback pending) or
  ``ok``/``rolled_back``, for the same target and, when the marker knows when the install was requested
  (``armed_at``), of a run that started after that request (a status left by an earlier attempt, for example before
  a retry after a rollback, does not count). ``postponed`` or ``failed`` means the update never restarted the
  service, so a later crash or manual restart is not an update restart.

Two more rules of the restore (#432): a marker of a real game is valid on a practice journal that could not end (the card took no
pointer; every start reads the journal as a practice again, nothing began since: ``_real_on_open_practice``), and a marker never
takes the place of a game that game.json got after it (the server was killed instead of stopped, so the shutdown did not write the
marker again: ``Engine.saved_after``).

The marker is read as a regular file only (no symlink, no FIFO, at most ``MAX_MARKER_BYTES``), and it is applied as
a whole or not at all: every field is checked and the notice is built before the first piece of state changes, and
the game is trial-loaded into a scratch board first.

Sending to the board after the restart is exactly like a normal start, and not what the marker saved: TX is always on, so the clock transmits again (TX and automatic sending on). The
marker's ``tx`` block is written but never applied.

The way back by hand to a release without the tournament modes of one period (1.9.7 and older, docs/UPDATING.md): at its
shutdown this version sees the older checkout and sets a stored game in one of them aside (``hold_for_rollback``, ``ROLLBACK``); its next start puts it back
(``release_held``, #475).

Root reads nothing of this: update.sh is unchanged, the security model of section 9 stays as it is.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import stat
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import __version__, modememory
from .config import atomic_write_json
from .durable import fsync_dir
from .presets import TOURNAMENT_1X20
from .state import Scoreboard

log = logging.getLogger(__name__)

MARKER = "resume.json"
MAX_AGE_S = 15 * 60
# A shutdown counts as the update's restart only while its status says running and it started within this window:
# TimeoutStartSec=40min of stadionuhr-update.service plus slack. An older "running" is a leftover, not an update.
INSTALL_WINDOW_S = 45 * 60
RESTART_STATES = frozenset({"running", "ok", "rolled_back"})
NOTICE_S = 10 * 60          # the panel's notice goes away by itself after 10 minutes (or when dismissed)
MAX_MARKER_BYTES = 1024 * 1024      # a game is a few kilobytes; anything bigger is not our marker
ARMED_SKEW_S = 5            # status.json times are whole seconds from update.sh, written by another process
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
ROLLBACK = "game.rollback.json"     # a stored tournament game, set aside for a version without these modes (#475)
VERSION_FILE = Path(__file__).resolve().parent / "VERSION"      # of the checkout on the card: what starts after a restart
TOURNAMENT_SINCE = (1, 9, 8)        # the first version with the tournament modes of one period (presets.TOURNAMENT_1X20)


def boot_id() -> str | None:
    try:
        return BOOT_ID.read_text(encoding="ascii").strip() or None
    except OSError:
        return None


def _read_json(path: Path) -> dict | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _read_marker(path: Path) -> dict | None:
    """The marker as a dict, or None. Never follows a symlink, never blocks on a FIFO, only a regular file of at most
    MAX_MARKER_BYTES (the data folder is writable by the service user only, but this is read at every start)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_MARKER_BYTES:
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            raw = f.read(MAX_MARKER_BYTES + 1)
        if len(raw) > MAX_MARKER_BYTES:
            return None
        d = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    return d if isinstance(d, dict) else None


def version_on_card() -> tuple[int, ...] | None:
    """The version of the checkout on the card (``VERSION_FILE``, read now: the way back checks the old version out before the
    restart), or None when it cannot be read."""
    try:
        text = VERSION_FILE.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return tuple(int(x) for x in text.split(".")) if re.fullmatch(r"\d{1,4}(?:\.\d{1,4}){1,3}", text) else None


def _number(v: object) -> bool:
    """A finite int or float; a bool is not a time, NaN and infinity are not either."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class Resume:
    """One per server. ``updater`` is set by the system router (status.json, target file, current commit)."""

    def __init__(self, data_dir: str | Path | None, engine: Any, lights: Any = None, sound: Any = None,
                 clock: Callable[[], float] = time.time):
        self.path = Path(data_dir) / MARKER if data_dir is not None else None
        self.engine, self.lights, self.sound, self.clock = engine, lights, sound, clock
        self.updater: Any = None
        self.journal: Any = None            # set by the server (journal.py): the epoch and kind of the journal at the start
        self.armed: dict | None = None      # the update an admin started from this server
        self.resumed: dict | None = None    # the update this server resumed from (a rollback restart hands it back)
        self.practice = False               # the marker that was restored says: the game is a practice

    # ---- what is saved -------------------------------------------------------------------------------------------
    def capture(self) -> dict:
        e = self.engine
        game = e.board.export_state()
        lights = None
        if self.lights is not None:
            try:
                lights = {"auto": bool(self.lights.settings.get().get("auto"))}
            except Exception:   # the marker must still be written
                log.exception("resume: light settings not readable")
        music = None
        if self.sound is not None:
            try:
                p = (self.sound.snapshot() or {}).get("player") or {}
                music = {"source": p.get("source"), "playlist_id": p.get("playlist_id")}
            except Exception:   # the marker must still be written
                log.exception("resume: sound snapshot not readable")
        return {"game": game, "phase": game.get("phase"), "practice": bool(e.practice_on_board()),
                "mode": {"disco": bool(e.disco), "kind": e.disco_kind if e.disco else None},
                "tx": {"enabled": bool(e.transport.tx_enabled), "auto_send": bool(e.auto_send)},
                "lights": lights, "music": music}

    def _write(self, update: dict) -> None:
        atomic_write_json(self.path, {"kind": "update", "version": 1, "update": update, "saved_at": self.clock(),
                                      "boot_id": boot_id(), **self.capture()})

    def _delete(self) -> None:
        if self.path is not None:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            except OSError as e:
                log.warning("resume: %s not deleted (%s)", self.path, e)

    # ---- install request -----------------------------------------------------------------------------------------
    def arm(self, latest: dict) -> None:
        """The admin's install request, before the unit starts. A write error is logged, the install goes on (the
        shutdown hook tries again)."""
        if self.path is None:
            return
        self.armed = {"ref": latest.get("ref"), "sha": latest.get("sha"), "from_version": __version__,
                      "armed_at": self.clock()}
        try:
            self._write(self.armed)
        except OSError as e:
            log.warning("resume: marker not written (%s)", e)

    def disarm(self) -> None:
        """The unit did not start: nothing will restart the service."""
        self.armed = None
        self._delete()

    # ---- the update's status (status.json and target, written by update.sh and the updater as the service user) --
    def _status(self) -> dict | None:
        return _read_json(self.updater.status_file) if self.updater is not None else None

    def _target(self) -> dict | None:
        try:
            sha, ref = self.updater.target_file.read_text(encoding="utf-8").split()[:2]
        except (AttributeError, OSError, ValueError):
            return None
        return {"ref": ref, "sha": sha, "from_version": __version__}

    @staticmethod
    def _same_target(status: dict, update: dict) -> bool:
        sha = update.get("sha")
        return isinstance(sha, str) and len(sha) >= 7 and status.get("to") == sha[:7]

    # ---- right before the update restarts the service ------------------------------------------------------------
    def on_shutdown(self) -> bool:
        """Write the marker if this shutdown is the update's restart. Never raises (it runs in the lifespan's end)."""
        if self.path is None:
            return False
        try:
            st = self._status()
            if not st or st.get("state") != "running":
                return False
            started = st.get("started_at")
            if not isinstance(started, (int, float)) or not 0 <= self.clock() - started <= INSTALL_WINDOW_S:
                return False
            update = next((u for u in (self.armed, self.resumed, self._target()) if u and self._same_target(st, u)),
                          None)
            if update is None:
                return False
            self._write(update)
            log.info("resume: marker written for the update to %s", update.get("ref"))
            return True
        except Exception:   # shutdown must go on
            log.exception("resume: marker not written at shutdown")
            return False

    # ---- the way back to a version without the tournament modes of one period (#475) ---------------------------------
    def hold_for_rollback(self) -> bool:
        """At the shutdown, after the last save: when the version that starts next has no tournament modes of one period (the
        way back to 1.9.7, docs/UPDATING.md, checks it out before the restart), a stored game in one of them leaves game.json
        for ``ROLLBACK``. 1.9.7 would offer it and resume it as "DEB Standard 3×20", with the time of that game as the time
        left in a period. ``release_held`` of 1.9.9 or later puts it back. An unknown version on the card changes nothing, nor
        does an earlier held game that is still there (it is never overwritten). Never raises (it runs in the lifespan's
        end)."""
        e = self.engine
        if self.path is None or getattr(e, "autosave_path", None) is None:
            return False
        try:
            ver = version_on_card()
            if ver is None or ver >= TOURNAMENT_SINCE:
                return False
            game, held = Path(e.autosave_path), self.path.with_name(ROLLBACK)
            with e.saving():
                d = _read_marker(game)          # (a regular file of a sane size only)
                if d is None or d.get("preset") not in TOURNAMENT_1X20:
                    return False
                if os.path.lexists(held):
                    log.warning("resume: the tournament game stays in %s for version %s: %s is taken", game.name,
                                ".".join(map(str, ver)), held.name)
                    return False
                os.replace(game, held)
                fsync_dir(held.parent)
            log.warning("resume: version %s on the card has no tournament modes: the stored game (%s) is set aside in %s until "
                        "1.9.9 or later starts", ".".join(map(str, ver)), d.get("preset"), held.name)
            return True
        except Exception:   # shutdown must go on
            log.exception("resume: the stored tournament game was not set aside")
            return False

    def release_held(self) -> str | None:
        """At the start, before anything reads the stored game: a game set aside by ``hold_for_rollback`` goes back to
        game.json, or, when the older version stored a game of its own meanwhile, to the replaced game (offered once
        game.json holds no unfinished game; a stale one there is no place taken, ``Engine.replaced_free_locked``). With both
        taken it stays where it is, nothing is overwritten. Returns the file it went to. Never raises."""
        e = self.engine
        if self.path is None or getattr(e, "autosave_path", None) is None:
            return None
        held = self.path.with_name(ROLLBACK)
        try:
            if not stat.S_ISREG(os.lstat(held).st_mode):
                log.warning("resume: %s is not a file, left alone", held.name)
                return None
        except FileNotFoundError:
            return None
        try:
            with e.saving():
                for dst, free in ((Path(e.autosave_path), lambda: not os.path.lexists(e.autosave_path)),
                                  (Path(e.replaced_path), e.replaced_free_locked)):
                    if free():
                        os.replace(held, dst)
                        fsync_dir(dst.parent)
                        log.info("resume: the tournament game set aside for the way back is in %s again", dst.name)
                        return dst.name
            log.warning("resume: the tournament game stays in %s: the stored and the replaced game are taken", held.name)
        except Exception:   # the start must go on
            log.exception("resume: the tournament game set aside was not put back")
        return None

    # ---- next start --------------------------------------------------------------------------------------------
    def _invalid(self, d: dict) -> str | None:
        if d.get("kind") != "update" or d.get("version") != 1:
            return "not an update marker"
        update, game = d.get("update"), d.get("game")
        if not isinstance(update, dict) or not isinstance(game, dict):
            return "incomplete"
        saved = d.get("saved_at")
        if not _number(saved):
            return "no time"
        age = self.clock() - saved
        if age > MAX_AGE_S:
            return f"older than {MAX_AGE_S // 60} minutes"
        if age < -60:
            return "from the future"
        if (isinstance(d.get("practice"), bool) and d["practice"] != bool(self.engine.practice_on_board())
                and not self._real_on_open_practice(d)):
            return "a practice began or ended since"        # a practice comes back only on its own journal, a real game never (#397)
        here, then = boot_id(), d.get("boot_id")
        if here is None or then is None or here != then:
            return "written before a reboot or power cut, or the boot is unknown"
        st = self._status()
        if not st or st.get("state") not in RESTART_STATES:
            return f"the update did not restart the service ({(st or {}).get('state')})"
        if not self._same_target(st, update):
            return "another update"
        armed = update.get("armed_at")
        if _number(armed):
            started = st.get("started_at")
            if not _number(started) or started < armed - ARMED_SKEW_S:
                return "the status is of an earlier run"
        return None

    def _real_on_open_practice(self, d: dict) -> bool:
        """The marker's game is a real one that ran on a practice journal that could not end (the card took no pointer, #441,
        #432): every start reads that journal as a practice again, but nothing began since. Its number was drawn after the
        practice's epoch (a new number is above every epoch the card knows, journal.py); a practice begun after the marker
        has an epoch above the game's number."""
        j, no = self.journal, d["game"].get("game_no")
        return (d.get("practice") is False and j is not None and j.test == "practice" and _number(no) and _number(j.epoch)
                and no > j.epoch)

    def _kind(self, d: dict) -> str:
        st = self._status() or {}
        if st.get("state") == "ok":
            return "installed"
        if st.get("state") == "rolled_back":
            return "rolled_back"
        head = self.updater.head() if self.updater is not None else None   # running: health check or rollback
        if head is None:
            return "restored"
        return "installed" if head == d["update"].get("sha") else "rolled_back"

    def on_start(self) -> dict | None:
        """Restore a valid marker (game, mode, TX on, light master; music selection only) and delete it. Returns the
        notice for the panel, or None. Never raises."""
        if self.path is None or not os.path.lexists(self.path):
            return None
        try:
            d = _read_marker(self.path)
            why = "unreadable" if d is None else self._invalid(d)
            if why:
                log.info("resume: marker ignored (%s)", why)
                return None
            return self._apply(d)
        except Exception:   # a broken marker must never stop the start
            log.exception("resume: marker not restored")
            return None
        finally:
            self._delete()

    def _apply(self, d: dict) -> dict | None:
        """All or nothing: check every field, build the notice and trial-load the game first; only then change state.

        A marker of 1.9.7 or older does not say whether the game is a practice. With a journal that says practice that is
        open: 1.9.7 kept the label also after "Spiel fortsetzen". The label would keep a real game from being saved (#229),
        so ``practice`` is False then and the caller ends the practice. Only a game that is not the stored one is not
        restored: it may be a practice, and saving it would replace a real game, which stays offered instead (1.9.7
        saved every game at its shutdown, so normally the two are the same)."""
        e = self.engine
        mode = d.get("mode") if isinstance(d.get("mode"), dict) else {}
        disco = mode.get("disco") is True
        disco_kind = mode.get("kind") if disco and mode.get("kind") in modememory.KINDS else "disco"
        lights = d.get("lights") if isinstance(d.get("lights"), dict) else {}
        lights_auto = lights["auto"] if self.lights is not None and isinstance(lights.get("auto"), bool) else None
        music = d.get("music") if isinstance(d.get("music"), dict) else None
        notice = {"id": int(d["saved_at"] * 1000), "kind": self._kind(d), "version": d["update"].get("ref"),
                  "music": music}
        scratch = Scoreboard()                  # import_state changes the board as it goes: try the game on a copy
        scratch.preset_lookup = e.board.preset_lookup
        try:
            scratch.import_state(d["game"])
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as err:
            log.warning("resume: game not restorable (%r), nothing applied", err)
            return None
        if (not isinstance(d.get("practice"), bool) and e.practice_on_board() and e.saved_is_another(d["game"])
                and not (scratch.is_pristine() and not scratch.pregame_touched())):
            log.info("resume: marker ignored (it does not say whether its game is a practice, another game is stored)")
            return None
        if e.saved_after(d["game"], d["saved_at"]):
            # the server was killed after the marker (no shutdown wrote it again) and another game was saved since (#432)
            log.info("resume: marker ignored (game.json holds a game saved after it)")
            return None
        if not e.restore_state(d["game"]):
            return None
        self.practice = d.get("practice") is True
        e.disco = disco
        e.disco_kind = disco_kind
        for line in e.lines.values():   # TX is always on: same as a normal start (server.py create_app), never from the marker
            line.tx_enabled = True
        e.auto_send = True
        e.refresh_board()          # like the TX switch (server.py): the board gets the restored game on the next step
        if lights_auto is not None:
            before = self.lights.settings.get()
            if bool(before.get("auto")) != lights_auto:
                try:
                    after = self.lights.settings.update({"auto": lights_auto})
                    self.lights.settings_changed(before, after)
                except OSError as err:
                    log.warning("resume: light master not restored (%s)", err)
        self.resumed = d["update"]
        e.set_notice(notice, NOTICE_S)
        e.board.touch()
        log.info("resume: state after the update to %s restored (%s)", notice["version"], notice["kind"])
        return notice
