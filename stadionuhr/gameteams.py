"""The teams of a stored game (#442): they go into its save and come back with "Spiel fortsetzen".

Names, short names, the jersey worn and the crest are settings of the clock (config.json, team-<side>.png), not of the board, so
another game in between puts its own there: an entry of the Eisplan, a team picked by hand, a loaded cup game. Each save holds
them in ``teams``; the colour is part of the board's own state. The crest is kept as a file of its own beside the saves
(game-teams/<id>.png, named by its content, written once), because the crest library may never have had it or may drop it.

The saved card wins, also over a linked scoresheet: that may hold another game by the time of the resume (the relay then keeps
the resumed game away from it, horelay/service.py ``HoRelay.resumed``). Nothing here reads or writes the team library, and no
board lock is held while the card is written."""
from __future__ import annotations

import hashlib
import logging
import re
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterable
from pathlib import Path

from .durable import atomic_write_bytes
from .teams import NAME_MAX, SHORT_MAX

log = logging.getLogger(__name__)

SIDES = ("home", "guest")
MARKS = ("name", "short", "jersey", "color_custom", "color_auto", "ho_team_id")
TYPES = {"image/png": "png", "image/svg+xml": "svg"}
CREST_ID = re.compile(r"[0-9a-f]{16}")
Crest = tuple[bytes, str]               # the picture and its content type


def crest_id(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def _marks(d: dict) -> dict:
    """The team settings in ``d`` (a save, or what a sheet set), each one only when it is what it should be."""
    def text(v: object, n: int) -> str | None:
        return v[:n] if isinstance(v, str) else "" if v is None else None
    out = {"name": text(d.get("name"), NAME_MAX), "short": text(d.get("short"), SHORT_MAX),
           "jersey": d.get("jersey") if d.get("jersey") in ("home", "away", "custom") else None,
           "color_custom": d.get("color_custom") is True, "color_auto": d.get("color_auto") is True,
           "ho_team_id": d["ho_team_id"][:64] if isinstance(d.get("ho_team_id"), str) and d["ho_team_id"] else None}
    return {k: v for k, v in out.items() if k in d and not (k in ("name", "short") and v is None)}


class GameTeams:
    def __init__(self, folder: Path | None, *, cfg: Callable[[str], dict], update: Callable[..., None],
                 logo: Callable[[str], Crest | None], write_logo: Callable[[str, bytes, str], None],
                 clear_logo: Callable[[str], None], crest: Callable[[str], Crest | None]):
        self.folder, self.cfg, self.update, self.logo = folder, cfg, update, logo
        self.write_logo, self.clear_logo, self.crest = write_logo, clear_logo, crest
        self._mu = threading.Lock()                             # innermost: nothing is called out of it but file reads
        self._seen: dict[str, tuple[object, str | None]] = {}   # side -> (logo_v, crest id)
        self._pics: OrderedDict[str, Crest] = OrderedDict()     # the last crests seen, until a save has written them

    # ---- into the save
    def _crest_now(self, side: str) -> str | None:
        v = self.cfg(side).get("logo_v")
        if not v:
            return None
        with self._mu:
            seen = self._seen.get(side)
            if seen is not None and seen[0] == v and (seen[1] is None or seen[1] in self._pics):
                return seen[1]
            pic = self.logo(side)
            cid = crest_id(pic[0]) if pic else None
            self._seen[side] = (v, cid)
            if pic:
                self._pics[cid] = pic
                self._pics.move_to_end(cid)
                while len(self._pics) > 4:
                    self._pics.popitem(last=False)
            return cid

    def of_board(self) -> dict:
        """``teams`` of the save: both sides as they are now."""
        out = {}
        for side in SIDES:
            c = self.cfg(side)
            out[side] = {**{k: c.get(k) for k in MARKS}, "crest": self._crest_now(side)}
        return out

    @staticmethod
    def _crests(save: dict | None) -> set[str]:
        teams = (save or {}).get("teams")
        sides = [teams.get(s) for s in SIDES] if isinstance(teams, dict) else []
        return {t["crest"] for t in sides if isinstance(t, dict) and isinstance(t.get("crest"), str)}

    def _file(self, cid: str) -> Path | None:
        return next((p for p in (self.folder / f"{cid}.{e}" for e in TYPES.values()) if p.exists()), None) if self.folder else None

    def keep(self, save: dict, others: Callable[[], Iterable[dict | None]]) -> None:
        """Before ``save`` is written: its crests get their files. ``others``: the saves that stay; the pictures of neither go."""
        if not self.folder:
            return
        with self._mu:
            new = {c: self._pics[c] for c in self._crests(save) if c in self._pics and self._file(c) is None}
        for cid, (data, ctype) in new.items():
            atomic_write_bytes(self.folder / f"{cid}.{TYPES[ctype]}", data)
        if new:
            used = self._crests(save).union(*(self._crests(d) for d in others()))
            for p in self.folder.iterdir():
                if CREST_ID.fullmatch(p.stem) and p.stem not in used:
                    p.unlink(missing_ok=True)

    # ---- back on the board
    def _picture(self, cid: str) -> Crest | None:
        p = self._file(cid) if CREST_ID.fullmatch(cid) else None
        if p is not None:
            data = p.read_bytes()
            if crest_id(data) == cid:           # else the power went while it was written
                return data, next(t for t, e in TYPES.items() if p.suffix == f".{e}")
        return self._pics.get(cid) or self.crest(cid)

    def resumed(self, save: dict) -> None:
        """The game of ``save`` is on the board again: its teams too. A part the save does not have stays as it is (a save of
        v1.9.7 has the names only). Never raises: the game goes on, whatever the card says."""
        teams = save.get("teams") if isinstance(save.get("teams"), dict) else {}
        for side in SIDES:
            t = teams.get(side) if isinstance(teams.get(side), dict) else None
            if t is None and f"{side}_name" in save:
                t = {"name": save.get(f"{side}_name"), "short": save.get(f"{side}_short")}
                if (t["name"] or "") != (self.cfg(side).get("name") or ""):
                    t.update(jersey=None, ho_team_id=None)          # these named the other club
            try:
                if t is not None:
                    self._put(side, t)
            except Exception:   # noqa: BLE001 - the game itself is back
                log.exception("the team of the resumed game could not be put back (%s)", side)

    def _put(self, side: str, t: dict) -> None:
        marks, c = _marks(t), self.cfg(side)
        if any((c.get(k) or None) != (v or None) for k, v in marks.items()):
            self.update(side, **marks)
        if "crest" not in t or t["crest"] == self._crest_now(side):
            return
        pic = self._picture(t["crest"]) if isinstance(t["crest"], str) else None
        if pic:
            self.write_logo(side, *pic)
        else:                                   # it had none, or its picture is gone: never the crest of another team
            self.clear_logo(side)
