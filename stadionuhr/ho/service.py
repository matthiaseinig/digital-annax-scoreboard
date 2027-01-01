"""The hockey-online link of the current game, its game copy and the read cadence.  Read only: nothing is ever sent to hockey-online but GET requests to public routes.

Link: ``link(ref)`` with a public id (the live snapshot of a published game) or a HockeyData game uuid (league game);
a snapshot that names its league game (``gameGuid``) also reads that game for names and lineups. The first read must
succeed, else the link is refused (nothing changes). The link ends with ``unlink`` or a new game.

Game copy: ``<data>/ho/<key>/game.json`` (test games: ``<data>/ho/test/<key>/game.json``), written atomically only when
its content changed; ``<data>/ho/current.json`` names the linked game, so a restart picks the link and its copy up again.
Copies of other games are deleted 7 days after their last change. Test copies (``<data>/ho/test``) never outlive the test
game: ``end_test`` deletes every one of them (also one whose link was ended with "Trennen") and returns the crests they
added; whether a test game runs is the journal's call (server.py), never this service's.

Cadence (P1, about 700 requests per game): the snapshot every 10 s while the StadionUhr clock runs,
every 30 s otherwise (pregame, stopped, breaks), 60 s while hockey-online answers 404 (not published yet); the HockeyData
game once at link, then every 5 minutes, and at once (at most once a minute) when the snapshot names a player number the
copy does not know; a uuid-only link reads the game every 60 s. Once hockey-online says final and that answer is read,
nothing more is polled. Crests once per game and team, kept under ``ho-team-<teamId>`` and asked again with the ETag at link and at "Aktualisieren" (a changed logo replaces the crest in place; never on a poll); a crest that fails (5xx, timeout, too big) is remembered per team
and logo path and tried again at most every 15 minutes and at "Aktualisieren", the status names the error for a minute.
A refused read (429, 5xx, timeout) backs off (client.py, per kind except a 429); the game on the clock never waits for
hockey-online.

Team library: every changed team of a non-test copy goes through ``libsync.sync_game`` (hockey-online is the second
writer, manual fields are never touched). The sides on the board take the copy's teams only at link and "Aktualisieren"
(``hooks.apply_sides``), never from a background poll, so an operator's edit during the game is never undone.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path

from ..config import atomic_write_json
from . import libsync, parse
from .client import HoClient, HoError

log = logging.getLogger(__name__)

SNAP_RUNNING_S = 10.0
SNAP_IDLE_S = 30.0
SNAP_MISSING_S = 60.0
REPORT_EVERY_S = 300.0
REPORT_ONLY_S = 60.0
REPORT_UNKNOWN_MIN_S = 60.0
KEEP_DAYS = 7
CREST_RETRY_S = 900.0                 # a failing crest is tried again at most this often (and at "Aktualisieren")
CREST_ERROR_SHOW_S = 60.0             # the status names a crest error this long after the failure
CREST_KEYS_MAX = 200                  # ho-team-<id> keys kept (the oldest go first)
TEST_KINDS = ("manual-test", "practice", "demo")


class Hooks:
    """What the service needs from the rest of the clock (server.py wires the real ones; tests pass their own)."""
    library = None                                     # teams.TeamLibrary or None (no library writes)

    def store_crest(self, data: bytes) -> tuple[str | None, bool]:   # (crest library id, newly added)
        return None, False

    def drop_crests(self, ids: list[str]) -> None:     # crests nobody needs any more (the hook checks: unused)
        pass

    def crest_exists(self, cid: str) -> bool:          # the crest library still holds this content id
        return True

    def apply_sides(self, copy: dict, clubs: dict) -> None:
        pass

    def clock_running(self) -> bool:
        return False

    def jerseys(self) -> dict:
        return {}

    def changed(self) -> None:                         # push the state to the panels
        pass


def _now_iso(wall: float) -> str:
    return dt.datetime.fromtimestamp(wall, dt.timezone.utc).isoformat(timespec="seconds")


class HoService:
    def __init__(self, data_dir: str | Path | None, *, client: HoClient | None = None, hooks: Hooks | None = None,
                 clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time):
        self.dir = Path(data_dir) / "ho" if data_dir is not None else None
        self.client = client or HoClient()
        self.hooks = hooks or Hooks()
        self.clock, self.wall = clock, wall
        self._mu = threading.RLock()          # the fields below; never held across a request
        self._io = threading.Lock()           # one read sequence at a time (link, refresh, poll)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.ref: dict | None = None
        self.test: str | None = None
        self.copy: dict | None = None
        self.err: HoError | None = None
        self.last_ok: float | None = None
        self.due: dict[str, float] = {}
        self._report_unknown_at = -1e18
        self.division_of: Callable[[str], int | None] = lambda uuid: None   # api_ho: today's schedules the clock holds
        self._synced: str | None = None       # fingerprint of the teams last written to the library
        self._crest_retry: dict[tuple[str, str], float] = {}   # (side, logo path) of a failed crest -> next try
        self._replaced_pending: set[str] = set()   # replaced crests the hook refused (still in use): offered again later
        self._crest_err: tuple[str, float] | None = None      # (message, shown until)
        self._crest_keys: dict[str, dict] = {}    # "ho-team-<teamId>" -> {"id": crest content id, "etag"}
        self._keys_deferred = False               # link(): the key map is written once the link is applied
        self._keys_dirty = False
        self._load_keys()
        self._load()

    # ---- persistence ---------------------------------------------------------------------------------------------
    def _copy_path(self, ref: dict, test: str | None) -> Path | None:
        if self.dir is None:
            return None
        return (self.dir / "test" if test else self.dir) / parse.ref_key(ref) / "game.json"

    def _load(self) -> None:
        if self.dir is None:
            return
        self._prune()
        try:
            cur = json.loads((self.dir / "current.json").read_text("utf-8"))
            ref = parse.parse_ref(cur["ref"].get("public_id") or cur["ref"].get("uuid"))
            test = cur.get("test") if cur.get("test") in TEST_KINDS else None
            copy = json.loads(self._copy_path(ref, test).read_text("utf-8"))
            if not isinstance(copy, dict) or copy.get("v") != 1:
                raise ValueError("not a game copy")
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("hockey-online link not restored (%s)", e)
            return
        self.ref, self.test, self.copy = ref, test, copy
        self._synced = self._fingerprint(copy)
        now = self.clock()
        self.due = {"snapshot": now} if ref.get("public_id") else {}
        if copy.get("uuid"):
            self.due["report"] = now

    def _load_keys(self) -> None:
        try:
            raw = json.loads((self.dir / "crest-keys.json").read_text("utf-8")) if self.dir is not None else {}
        except (OSError, ValueError):
            return
        for k, v in (raw.items() if isinstance(raw, dict) else []):
            if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("id"), str):
                self._crest_keys[k] = {"id": v["id"], "etag": v["etag"] if isinstance(v.get("etag"), str) else None}

    def _save_keys(self) -> None:
        if self.dir is None:
            return
        with self._mu:
            while len(self._crest_keys) > CREST_KEYS_MAX:
                self._crest_keys.pop(next(iter(self._crest_keys)))
            snap = dict(self._crest_keys)
        if not snap and not (self.dir / "crest-keys.json").exists():
            return                                      # an empty map creates no file
        try:
            atomic_write_json(self.dir / "crest-keys.json", snap)
        except OSError as e:
            log.warning("hockey-online crest keys not saved (%s)", e)

    def _set_key(self, key: str, cid: str | None, etag: str | None = None) -> None:
        with self._mu:
            self._crest_keys.pop(key, None)             # re-inserted last: the oldest key is the one not seen for longest
            if cid:
                self._crest_keys[key] = {"id": cid, "etag": etag}
            if self._keys_deferred:
                self._keys_dirty = True
                return
        self._save_keys()

    def _prune(self) -> None:
        limit = self.wall() - KEEP_DAYS * 86400
        for d in [*self.dir.glob("[pu]_*"), *(self.dir / "test").glob("[pu]_*")] if self.dir.exists() else []:
            try:
                if (d / "game.json").stat().st_mtime < limit:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                continue

    def test_copies(self) -> list[Path]:
        """The folders of test game copies on disk (linked or not)."""
        t = self.dir / "test" if self.dir is not None else None
        return sorted(d for d in t.glob("[pu]_*") if d.is_dir()) if t is not None and t.exists() else []

    def _save(self) -> None:
        """Copy and pointer to disk (best-effort: a full card never stops the game, it is logged)."""
        if self.dir is None or self.ref is None or self.copy is None:
            return
        try:
            atomic_write_json(self._copy_path(self.ref, self.test), self.copy)
            atomic_write_json(self.dir / "current.json", {"ref": self.ref, "test": self.test})
        except OSError as e:
            log.warning("hockey-online game copy not saved (%s)", e)

    # ---- link ----------------------------------------------------------------------------------------------------
    def link(self, ref: dict, *, test: str | None = None, before_apply: Callable[[dict], None] | None = None,
             division: int | None = None) -> dict:
        """Links the game for reading: one read now (HoError when it fails: nothing changes), the copy is written, the
        library updated (not for a test game), the sides take the teams. Returns the status. ``before_apply(copy)`` runs
        once the read worked and before anything is applied (server.py ends a running test game there, so a read that
        fails leaves the test running); when it raises, nothing is applied either."""
        test = test if test in TEST_KINDS else None
        with self._io:
            fresh = {"v": 1, "ref": ref, "test": test, "uuid": ref.get("uuid"), "linked_at": _now_iso(self.wall()),
                     "etags": {}, "teams": {}, "lineups": {"home": [], "guest": []}, "events": {"live": [], "report": []},
                     "crests": {}, "added_crests": [], "division": division}
            self._keys_deferred, self._keys_dirty = True, False
            try:
                copy = self._read_all(fresh, first=True)
                if before_apply is not None:
                    try:
                        before_apply(copy)
                    except BaseException:
                        self._drop_read_crests(copy)    # refused: the crests this read stored go again
                        raise
            finally:
                self._keys_deferred = False
            if self._keys_dirty:                        # applied: the key map goes to disk now, never for a refused read
                self._keys_dirty = False
                self._save_keys()
            with self._mu:
                old_ref, old_test = self.ref, self.test
                self.ref, self.test, self.copy, self.err, self.last_ok = ref, test, copy, None, self.clock()
                self._synced = None
                self._schedule(copy, self.clock())
            if old_ref and (old_ref != ref or old_test != test):
                self._drop_pointer()
            clubs = self._sync_library(copy, aliases=True)    # a user action: the match is confirmed
            self._save()
        self.hooks.apply_sides(copy, clubs)
        self._drop_replaced(copy)
        self._wake.set()
        self.hooks.changed()
        return self.status()

    def _drop_replaced(self, copy: dict) -> None:
        """The crests a changed logo replaced go once library, game copy and sides have taken the new one (the hook only
        removes what nothing uses any more). A crest still in use (the board shows it until the sides switch) stays
        pending and is offered again on every later call, until the library no longer holds it."""
        old = [c for c in (copy.get("replaced_crests") or []) if isinstance(c, str)]
        with self._mu:
            self._replaced_pending |= set(old)
            todo = sorted(self._replaced_pending)
        if todo:
            self.hooks.drop_crests(todo)
            with self._mu:
                self._replaced_pending -= {c for c in todo if not self.hooks.crest_exists(c)}

    def _drop_read_crests(self, copy: dict) -> None:
        """The crests a refused read added, except those another game copy (the linked one or a test copy on disk) still
        names."""
        added = [c for c in (copy.get("added_crests") or []) if isinstance(c, str)]
        if not added:
            return
        used = self.crest_ids()
        for d in self.test_copies():
            try:
                old = json.loads((d / "game.json").read_text("utf-8"))
                used |= {t["crest"] for t in (old.get("teams") or {}).values() if isinstance(t, dict) and t.get("crest")}
            except (OSError, ValueError, AttributeError, KeyError, TypeError):
                continue
        gone = [c for c in added if c not in used]
        if gone:
            with self._mu:
                lost = [k for k, v in self._crest_keys.items() if v["id"] in gone]
            for k in lost:                              # a key never points at a crest this refused read took away
                self._set_key(k, None)
            self.hooks.drop_crests(gone)

    def refresh(self) -> dict:
        """"Aktualisieren": every read now (ETags dropped), library and sides again."""
        with self._io:
            with self._mu:
                if self.copy is None:
                    raise HoError("not_linked", "Kein HockeyOnline-Spiel verbunden")
                copy = {**self.copy, "etags": {}}
                self._crest_retry.clear()       # "Aktualisieren" tries a failed crest at once
            self.client.forgive("crest")
            copy = self._read_all(copy, first=True)
            with self._mu:
                self.copy, self.err, self.last_ok = copy, None, self.clock()
                self._schedule(copy, self.clock())
            clubs = self._sync_library(copy, aliases=True)    # a user action: the match is confirmed
            self._save()
        self.hooks.apply_sides(copy, clubs)
        self._drop_replaced(copy)
        self.hooks.changed()
        return self.status()

    def unlink(self) -> dict:
        with self._mu:
            self.ref, self.test, self.copy, self.err, self.due = None, None, None, None, {}
            self._synced, self._crest_err = None, None
            self._crest_retry.clear()
        self._drop_pointer()
        self._drop_replaced({})                 # crests a poll replaced while the board still showed them
        self.hooks.changed()
        return self.status()

    def test_sides(self) -> set[str]:
        """The sides a hockey-online test game filled (its copy names a team there): the linked test copy and every
        test copy on disk. Read it before ``end_test``, which deletes those records."""
        with self._mu:
            copies = [self.copy] if self.test and self.copy else []
        for d in self.test_copies():
            try:
                copies.append(json.loads((d / "game.json").read_text("utf-8")))
            except (OSError, ValueError):
                continue
        return {side for c in copies if isinstance(c, dict) for side, t in (c.get("teams") or {}).items()
                if side in ("home", "guest") and isinstance(t, dict) and t.get("name")}

    def end_test(self) -> list[str]:
        """"Testspiel beenden": a test link ends and every test game copy on disk is deleted. Returns the
        crest ids those copies added to the crest library (the caller prunes those nothing else uses). A real link and
        real copies are left alone."""
        with self._mu:
            test, copy = self.test, self.copy
        added = list((copy or {}).get("added_crests") or []) if test else []
        if test:
            self.unlink()
        for d in self.test_copies():
            try:
                old = json.loads((d / "game.json").read_text("utf-8"))
                added += [c for c in (old.get("added_crests") or []) if isinstance(c, str)]
            except (OSError, ValueError, AttributeError):
                pass
            shutil.rmtree(d, ignore_errors=True)
        return list(dict.fromkeys(added))

    def _drop_pointer(self) -> None:
        if self.dir is not None:
            (self.dir / "current.json").unlink(missing_ok=True)

    # ---- reading -------------------------------------------------------------------------------------------------
    def _read_all(self, copy: dict, *, first: bool) -> dict:
        ref = copy["ref"]
        if ref.get("public_id"):
            copy = self._read_live(copy, first=first)
        if copy.get("uuid"):
            copy = self._read_report(copy, first=first and not ref.get("public_id"))
        return self._read_crests(copy, recheck=first)

    def _read_live(self, copy: dict, *, first: bool) -> dict:
        status, data, etag = self.client.snapshot(copy["ref"]["public_id"], copy["etags"].get("snapshot"))
        if status == 404:
            if first:
                raise HoError("not_found", "Spiel nicht gefunden oder noch nicht veröffentlicht")
            return {**copy, "published": False}
        if status == 304:
            return copy
        live = parse.read_live(data)
        out = {**copy, "live": {k: v for k, v in live.items() if k not in ("teams", "events")}, "published": True,
               "etags": {**copy["etags"], "snapshot": etag}, "events": {**copy["events"], "live": live["events"]},
               "live_teams": live["teams"]}
        if live["game_guid"] and not out.get("uuid"):
            out["uuid"] = live["game_guid"]
        return self._merge_teams(out)

    def _read_report(self, copy: dict, *, first: bool) -> dict:
        division = ((copy.get("report") or {}).get("division") or copy.get("division")
                    or self.division_of(copy["uuid"]))
        try:
            status, data, etag = self.client.report(copy["uuid"], copy["etags"].get("report"), division)
        except HoError:
            if first:
                raise
            return copy
        if status == 404:
            if first:
                raise HoError("not_found", "Spiel nicht gefunden")
            return copy
        if status == 304:
            return copy
        rep = parse.read_report(data)
        out = {**copy, "report": {k: v for k, v in rep.items() if k not in ("teams", "events", "lineups")},
               "etags": {**copy["etags"], "report": etag}, "events": {**copy["events"], "report": rep["events"]},
               "report_teams": rep["teams"]}
        if rep["has_lineups"]:
            out["lineups"] = rep["lineups"]
        return self._merge_teams(out)

    @staticmethod
    def _merge_teams(copy: dict) -> dict:
        """The game's teams: the HockeyData name and id where known, the scorekeeper's short name, colour and logo."""
        teams = {}
        for side in ("home", "guest"):
            lv = (copy.get("live_teams") or {}).get(side) or {}
            rp = (copy.get("report_teams") or {}).get(side) or {}
            old = (copy.get("teams") or {}).get(side) or {}
            logo = lv.get("logo") or rp.get("logo")
            teams[side] = {"name": rp.get("name") or lv.get("name") or "", "short": lv.get("short") or rp.get("short") or "",
                           "color": lv.get("color"), "logo": logo, "hd_id": rp.get("hd_id") or lv.get("hd_id"),
                           "crest": old.get("crest") if old.get("logo") == logo else None,
                           "crest_status": old.get("crest_status") if old.get("logo") == logo else None}
        return {**copy, "teams": teams}

    def _read_crests(self, copy: dict, *, recheck: bool = False) -> dict:
        """Each team's crest once per game (and again when its logo path changes): PNG only, checked from the bytes. A
        crest that fails is tried again at most every CREST_RETRY_S (per side and logo path), never on every poll.

        A club's own logo (``/logos/team/<id>.png``) is kept under ``ho-team-<id>`` (``_crest_keys``: the content id and
        the ETag of the logo route). Every read of a team without a crest, and, with ``recheck`` (link and "Aktualisieren"),
        every read of every team, asks the route with the ETag: 304 keeps the crest, new bytes store a new content
        id and the key moves to it; the replaced content id goes to ``replaced_crests`` (dropped after the library and
        the sides took the new one). A failing or refused recheck keeps the crest the game has."""
        teams, added = dict(copy["teams"]), list(copy.get("added_crests") or [])
        replaced: list[str] = []
        for side, t in teams.items():
            if not t.get("logo"):
                teams[side] = {**t, "crest": None, "crest_status": "none"}
                continue
            key = parse.crest_key(t["logo"])
            if t.get("crest_status") in ("ok", "none", "refused") and not (recheck and key):
                continue
            had = t.get("crest_status") == "ok" and bool(t.get("crest"))      # a recheck never takes a held crest away
            rk, now = (side, t["logo"]), self.clock()
            with self._mu:
                if now < self._crest_retry.get(rk, -1e18):
                    continue
                known = self._crest_keys.get(key) if key else None
            if known and not self.hooks.crest_exists(known["id"]):
                known = None                                  # the crest was pruned: fetch it in full
            try:
                status, data, etag = self.client.crest_conditional(t["logo"], known["etag"] if known else None)
            except HoError as e:
                if e.blocked:
                    continue                              # the crest route backs off: nothing was asked, try later
                with self._mu:
                    self._crest_retry[rk] = now + max(CREST_RETRY_S, e.retry_after or 0.0)
                    self._crest_err = (f"Wappen nicht geladen: {e.message}", now + CREST_ERROR_SHOW_S)
                if not had:
                    teams[side] = {**t, "crest": None, "crest_status": "error"}
                continue
            with self._mu:
                self._crest_retry.pop(rk, None)
            if status == 304 and known:
                teams[side] = {**t, "crest": known["id"], "crest_status": "ok"}
            elif status == 404:
                if key:
                    self._set_key(key, None)
                teams[side] = {**t, "crest": None, "crest_status": "none"}
            elif status != 200 or not parse.crest_ok(data):
                if not had:
                    teams[side] = {**t, "crest": None, "crest_status": "refused"}
            else:
                cid, new = self.hooks.store_crest(data)
                if not cid:
                    if not had:
                        teams[side] = {**t, "crest": None, "crest_status": "refused"}
                    continue
                teams[side] = {**t, "crest": cid, "crest_status": "ok"}
                if new and cid not in added:
                    added.append(cid)
                if key:
                    self._set_key(key, cid, etag)
                    if known and known["id"] != cid and known["id"] not in replaced:
                        replaced.append(known["id"])
        return {**copy, "teams": teams, "added_crests": added, "replaced_crests": replaced}

    @staticmethod
    def _fingerprint(copy: dict) -> str:
        return json.dumps({s: {k: t.get(k) for k in ("name", "short", "color", "crest", "hd_id")}
                           for s, t in (copy.get("teams") or {}).items()}, sort_keys=True)

    def _sync_library(self, copy: dict, aliases: bool = False) -> dict:
        """The library update (hockey-online, second writer): only for a real game and only when the teams changed.
        ``aliases``: a user action (connect, "Aktualisieren") confirms the match; a background poll never adds one."""
        lib = self.hooks.library
        if lib is None or copy.get("test"):
            return {}
        fp = self._fingerprint(copy)
        clubs = libsync.sync_game(lib, copy.get("teams") or {}, self.hooks.jerseys(), aliases=aliases)
        with self._mu:
            self._synced = fp
        return clubs

    def resync_library(self) -> None:
        """After "HockeyOnline-Wert uebernehmen": the linked game fills the handed-back field at once."""
        with self._mu:
            copy = self.copy
        if copy is not None:
            self._sync_library(copy)

    # ---- cadence -------------------------------------------------------------------------------------------------
    def _final(self, copy: dict) -> bool:
        return bool((copy.get("live") or {}).get("final") or (copy.get("report") or {}).get("final"))

    def _schedule(self, copy: dict, now: float) -> None:
        if self._final(copy):
            self.due = {}
            return
        due = {}
        if copy["ref"].get("public_id"):
            due["snapshot"] = now + (SNAP_MISSING_S if copy.get("published") is False else
                                     SNAP_RUNNING_S if self.hooks.clock_running() else SNAP_IDLE_S)
        if copy.get("uuid"):
            due["report"] = now + (REPORT_EVERY_S if copy["ref"].get("public_id") else REPORT_ONLY_S)
        self.due = due

    def _unknown_player(self, copy: dict) -> bool:
        known = {(s, p.get("n")) for s in ("home", "guest") for p in (copy.get("lineups") or {}).get(s, [])}
        return any(e.get("n") is not None and (e["side"], e["n"]) not in known for e in (copy.get("events") or {}).get("live", []))

    def poll_once(self, now: float | None = None) -> float | None:
        """Does what is due at ``now``; returns the seconds until the next read, None when nothing is due (not linked,
        or the game is final). The background thread calls it; tests call it with their clock."""
        now = self.clock() if now is None else now
        with self._io:
            with self._mu:
                copy, due = self.copy, dict(self.due)
            if copy is None or not due:
                return None
            snap_due = "snapshot" in due and due["snapshot"] <= now
            rep_due = "report" in due and due["report"] <= now
            if not (snap_due or rep_due):
                return max(0.0, min(due.values()) - now)
            new, err = copy, None
            try:
                if snap_due:
                    new = self._read_live(new, first=False)
                    if (new.get("uuid") and self._unknown_player(new) and now - self._report_unknown_at >= REPORT_UNKNOWN_MIN_S):
                        self._report_unknown_at, rep_due = now, True
                if rep_due and new.get("uuid"):
                    new = self._read_report(new, first=False)
                new = self._read_crests(new)
            except HoError as e:
                err = e
            with self._mu:
                if self.copy is not copy:                 # unlinked or relinked meanwhile: this read is dropped
                    return None
                changed = new != copy
                self.copy, self.err = new, err
                if err is None:
                    self.last_ok = now
                nd = dict(self.due)
                if err is not None:
                    wait = max(err.retry_after or 0.0, SNAP_IDLE_S)
                    nd = {k: max(v, now + wait) for k, v in nd.items()}
                    self.due = nd
                else:
                    keep_report = nd.get("report") if not rep_due else None
                    self._schedule(new, now)
                    if keep_report is not None and "report" in self.due:
                        self.due["report"] = keep_report
            if changed:
                if self._fingerprint(new) != self._synced:
                    self._sync_library(new)
                self._save()
            self._drop_replaced(new if changed else {})   # a poll that moved a key: the replaced crest goes if unused
            nxt = min(self.due.values()) - now if self.due else None
        if changed or err is not None:
            self.hooks.changed()
        return nxt

    # ---- thread --------------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="hockey-online", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                nxt = self.poll_once()
            except Exception:                          # the reader must never die
                log.exception("hockey-online read failed")
                nxt = SNAP_IDLE_S
            self._wake.wait(timeout=3600.0 if nxt is None else max(0.5, nxt))
            self._wake.clear()

    def close(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def wake(self) -> None:
        """The clock started or stopped: the next read follows the new cadence."""
        with self._mu:
            if self.copy is not None and "snapshot" in self.due:
                want = self.clock() + (SNAP_RUNNING_S if self.hooks.clock_running() else SNAP_IDLE_S)
                self.due["snapshot"] = min(self.due["snapshot"], want)
        self._wake.set()

    # ---- views ---------------------------------------------------------------------------------------------------
    def crest_ids(self) -> set[str]:
        with self._mu:
            c = self.copy or {}
            return {t["crest"] for t in (c.get("teams") or {}).values() if t.get("crest")}

    def status(self) -> dict:
        """``state.ho`` of the panel: small, no events, no lineups (those: ``game()``)."""
        with self._mu:
            c, err, cerr = self.copy, self.err, self._crest_err
            if c is None:
                return {"linked": False}
            crest_error = cerr[0] if cerr and self.clock() < cerr[1] else None
            live, rep = c.get("live") or {}, c.get("report") or {}
            teams = {}
            for side in ("home", "guest"):
                t = (c.get("teams") or {}).get(side) or {}
                lineup = (c.get("lineups") or {}).get(side) or []
                teams[side] = {"name": t.get("name") or "", "short": t.get("short") or "",
                               "color": t.get("color"), "crest": t.get("crest_status") == "ok",
                               "crest_status": t.get("crest_status"),
                               "players": sum(1 for p in lineup if not p.get("goalie")),
                               "goalies": sum(1 for p in lineup if p.get("goalie"))}
            return {"linked": True, "ref": dict(c["ref"]), "test": c.get("test"),
                    "live": bool(live.get("live") or rep.get("live")), "final": self._final(c),
                    "phase": live.get("phase"), "state": rep.get("state"), "published": c.get("published"),
                    "reachable": err is None or err.code not in ("offline", "busy", "server"),
                    "error": err.code if err else None, "message": err.message if err else None,
                    "stand": _now_iso(self.wall() - (self.clock() - self.last_ok)) if self.last_ok is not None else None,
                    "teams": teams, "has_lineups": bool(rep.get("has_lineups")),
                    "periods": live.get("periods") or rep.get("periods"),
                    "period_s": live.get("period_s") or rep.get("period_s"),
                    "intermission_s": live.get("intermission_s"), "venue": live.get("venue") or rep.get("venue") or "",
                    "time": rep.get("time") or "", "polling": bool(self.due), "crest_error": crest_error}

    def game(self) -> dict | None:
        """The game copy for the panel (lineups and hockey-online's rows), never the ETags."""
        with self._mu:
            if self.copy is None:
                return None
            return {k: v for k, v in self.copy.items() if k not in ("etags", "added_crests", "replaced_crests")}
