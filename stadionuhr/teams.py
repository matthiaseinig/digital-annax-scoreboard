"""Team library on the clock: every team that was used in a game is kept with name, short name, colour and crest,
so setting home or guest is one tap (<data>/teams.json, written atomically).

Club identity: the folded full name (case, umlauts, spacing ignored, ``fold``), else an exact
folded match on the club's hockeydata abbreviation or one of its aliases. The short name is display only, never an
identity key: two clubs may share one, and a new long name is a new club, never a rename. The match is exact on the
folded text, never fuzzy, and never across club types: "EV Nordstadt" is not "EHC Nordstadt" by an alias, a short name or an id,
and a town alone names neither while both are known (``other_club``, ``town_alone``, #595). ``ho_team_id`` (the
hockeydata team id, latest seen) is an attribute, not the match: ids change per season and division.
The API id of an entry is a random 12 hex character id stored in the entry, stable across reloads and never reused after
a delete. Loading never merges or deletes: entries of an older teams.json (hash ids, numbered duplicates) all stay and get
an id once (saved at once); of several entries of one club, the most recently used one is the match.
The crest is only a reference to the crest library id (<data>/crests); the library survives a pruned crest.

Who writes: ``create`` (a NEW club: POST /api/teams, a hockeydata pick of no known club, a new name on the board; a name
that identifies a club already is ClubExists, never a merge) and ``update`` by id (the explicit library edit PATCH
/api/teams/{club_id}, the empty hockeydata id or crest filled by a hockeydata pick, the crest of the club in the game).
A board edit of a side (name of a known club, short name, jersey, colour) never changes a club field: server.py team_set.
A caller that checks and then writes holds ``lock`` around both. A write that cannot reach the file raises
LibraryUnavailable (an OSError; the entries stay as they were), the routes answer 503 ``library_unavailable``.

Two jerseys: ``color`` is the home jersey, ``color_away`` the away jersey (older files have none: the first load gives it a
contrasting default, saved at once; a club first named on the board has none until it is saved explicitly). The hockeydata
abbreviation ``abbr`` (Türkheim = "TUR") and ``aliases`` (other spellings the Eisplan and other sources use) identify the
club for those sources: ``find_club`` finds it by an exact abbreviation or alias (case, whitespace and umlauts ignored),
``add_alias`` is what a source calls after a confirmed match. Older files have neither (empty).

Two writers of club fields: the user (the explicit edits above) and
hockey-online (``update_from_ho``, stadionuhr/ho/libsync.py). Per club, ``manual`` lists the fields the user changed by
hand (``MANUAL_FIELDS``: short name, crest, home colour, away colour; the home colour flag is ``color_custom``, kept in step)
and ``ho`` the fields whose value came from hockey-online. hockey-online fills and updates only fields that are not in
``manual``; ``clear_manual`` ("HockeyOnline-Wert uebernehmen") hands a field back. The name is the identity and is never
changed by either writer.

An unreadable teams.json (no JSON, bad UTF-8, not {"teams": [...]}) is copied byte for byte to
``teams.json.corrupt-<UTC time>`` before anything else; the library starts empty and the original is only overwritten
(by the next save) once that copy exists.

Ceiling: MAX_TEAMS entries, the least recently used goes first, never a team currently in use (``in_use`` returns the
ids of the teams in the game). Order of the entries is recency: a use moves the entry to the front.
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
import unicodedata
import uuid
from collections import OrderedDict
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from .config import atomic_write_json
from .durable import atomic_write_bytes
from .state import DEFAULT_TEAM_COLORS, valid_color

log = logging.getLogger(__name__)

MAX_TEAMS = 200
NAME_MAX = 48
SHORT_MAX = 5
ABBR_MAX = 8
ALIAS_MAX = 48
ALIASES_MAX = 20
CLASH_DISTANCE = 100.0              # two jerseys closer than this (redmean RGB distance, 0 to 765) look alike
_CREST_ID = re.compile(r"^[0-9a-f]{16}$")
_TEAM_ID = re.compile(r"^[0-9a-f]{12}$")
USED_AT_MAX = 1e11                  # a used_at beyond this (year 5138) or below 0, or not finite, is read as 0
UNSET: object = object()            # a field the caller did not send: an existing entry keeps its value
MANUAL_FIELDS = ("short", "crest", "color_home", "color_away")      # club fields with a "manuell geaendert" flag
_ENTRY_FIELD = {"short": "short", "crest": "crest", "color": "color_home", "color_away": "color_away"}


def clean_fields(raw: object) -> list[str]:
    """A stored list of club field names (``manual``, ``ho``): known names only, in MANUAL_FIELDS order."""
    have = set(raw) if isinstance(raw, list) else set()
    return [f for f in MANUAL_FIELDS if f in have]


def fold(s: str) -> str:
    """Lower case, umlauts and accents dropped, ß = ss, and ae/oe/ue (the way umlauts are typed) = a/o/u, so that
    "Köln", "koln" and "Koeln" all fold alike."""
    s = unicodedata.normalize("NFD", (s or "").replace("ß", "ss").replace("ẞ", "ss"))
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    return " ".join(s.replace("ae", "a").replace("oe", "o").replace("ue", "u").split())


# The word a German club name starts with that says what kind of club it is ("EV Nordstadt", "EHC Nordstadt"): two names with
# different ones are two clubs, also in one town, whatever an alias, a short name or a hockeydata id says (#595 AC2). Only the
# first word counts ("ESVK", "AEV" and "Augsburger EV" carry none). "SG" (Spielgemeinschaft)
# is no club type but a joint team, which may well be called by one of its clubs ("EV Nordstadt").
CLUB_TYPES = frozenset({"ev", "ehc", "esv", "erc", "ec", "esc", "sc", "sv", "tsv", "tus", "dec", "ecdc", "ehv", "hc", "eg",
                        "eac", "esg", "tsg", "vfl", "vfb", "etc", "ehf", "ersc", "tev", "sev", "ssv", "psv", "ecc"})
# capital words in front of a town that say nothing about the kind of club: the joint-team markers, "BAD" and "ST"
NOT_A_TYPE = frozenset({"sg", "spg", "jsg", "sgm", "bad", "st"})


_DOTTED = re.compile(r"\b([^\W\d_])\.\s*(?=[^\W\d_]\b)")        # "E.H.C." reads as "EHC"
_NUMBERED = re.compile(r"^\s*\d+(?:\.\s*|\s+)(?=[^\W\d_])")          # "1. EV Nordstadt": the number is not the type


def club_type(text: str) -> tuple[str, str]:
    """(club type, the rest) of a club name, folded, punctuation dropped: ("ev", "nordstadt") for "EV Nordstadt"; ("",
    "nordstadt") for a name without one (a town alone). A leading number and the dots of an abbreviation do not count (#606).
    A type is one of CLUB_TYPES, or an unlisted abbreviation of 2 to 5 capital letters before a word ("ERV Nordstadt")."""
    plain = _NUMBERED.sub("", _DOTTED.sub(r"\1", unicodedata.normalize("NFC", text or "")))
    words = re.sub(r"[^\w/]+", " ", plain).split()
    if len(words) > 1:
        first = fold(words[0])
        unlisted = (words[0].isalpha() and words[0].isupper() and 2 <= len(words[0]) <= 5 and first not in NOT_A_TYPE
                    and words[1][0].isalpha())                  # "ESVK 2" is a second team, not a type and a town
        if first in CLUB_TYPES or unlisted:
            return first, fold(" ".join(words[1:]))
    return "", fold(" ".join(words))


def _own_initials(prefix: str, kind: str, town: str) -> bool:
    """The unlisted ``prefix`` is a club's own type ``kind`` with initials of its ``town``: "evn" of "EV Nordstadt" (#606)."""
    initials = "".join(w[0] for w in re.split(r"[ /]+", town) if w[:1].isalpha())
    return prefix not in CLUB_TYPES and prefix.startswith(kind) and initials.startswith(prefix[len(kind):])


def other_club(a: str, b: str, abbr: str = "") -> bool:
    """Both names carry a club type and the types differ: "EV Nordstadt" is never "EHC Nordstadt" (#595 AC2). An unlisted prefix
    that is the other name's own type and town initials ("EVN Damen" beside "EV Nordstadt"), or ``abbr``, the abbreviation of the
    club ``b``, is that club's (#606); a listed type is never excused, also not as an abbreviation."""
    (ta, ra), (tb, rb) = club_type(a), club_type(b)
    if not (ta and tb) or ta == tb or (abbr and ta not in CLUB_TYPES and ta == fold(abbr)):
        return False
    return not (_own_initials(ta, tb, rb) or _own_initials(tb, ta, ra))


def town_types(names) -> dict[str, set[str]]:
    """The club types known per town (the rest of a name with a type): {"nordstadt": {"ev", "ehc"}}."""
    out: dict[str, set[str]] = {}
    for kind, rest in map(club_type, names):
        if kind:
            out.setdefault(rest, set()).add(kind)
    return out


def town_alone(text: str, towns: dict[str, set[str]]) -> bool:
    """``text`` carries no club type and is the town of two clubs with different types (``towns``, from ``town_types``: "Nordstadt"
    while "EV Nordstadt" and "EHC Nordstadt" are known): the town alone names neither of them (#595 AC2)."""
    kind, rest = club_type(text)
    return not kind and len(towns.get(rest, ())) > 1


def rank(q: str, name: str, short: str = "") -> int | None:
    """Match quality of the folded query ``q`` against a team: -1 it is the short name, 0 name or short name starts with
    it, 1 a word of the name starts with it, 2 it is contained; None when it does not match. Shared by the library and
    the hockeydata cache."""
    name, short = fold(name), fold(short)
    if short and short == q:
        return -1
    if name.startswith(q) or (short and short.startswith(q)):
        return 0
    if any(w.startswith(q) for w in name.split()):
        return 1
    if q in name or (short and q in short):
        return 2
    return None


def color_distance(a: str, b: str) -> float:
    """Perceptual-ish distance of two #rrggbb colours (redmean weighting): 0 equal, about 765 black against white."""
    (r1, g1, b1), (r2, g2, b2) = ([int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in (a, b))
    rm = (r1 + r2) / 2
    return (((2 + rm / 256) * (r1 - r2) ** 2) + 4 * (g1 - g2) ** 2 + ((2 + (255 - rm) / 256) * (b1 - b2) ** 2)) ** 0.5


def colors_clash(a: str, b: str) -> bool:
    """The two jerseys are too similar to tell apart from the stands."""
    return color_distance(a, b) < CLASH_DISTANCE


def contrasting(color: str) -> str:
    """A default away jersey for ``color``: white against a dark home jersey, dark blue against a light one."""
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return "#0b2a5b" if (0.299 * r + 0.587 * g + 0.114 * b) > 140 else "#eef4f9"


def clean_aliases(raw: object, abbr: str = "") -> list[str]:
    """Aliases as stored: trimmed, no empty ones, no repeat (folded), at most ALIASES_MAX of ALIAS_MAX characters."""
    out: list[str] = []
    seen = {fold(abbr)} if abbr else set()
    for a in raw if isinstance(raw, list) else []:
        a = " ".join(str(a or "").split())[:ALIAS_MAX]
        if a and fold(a) not in seen and len(out) < ALIASES_MAX:
            seen.add(fold(a))
            out.append(a)
    return out


def _write_backup_copy(path: Path) -> Path:
    """A copy of ``path`` before its first rewrite by a newer version: ``<name>.bak``, or ``<name>.<time>.bak`` when that
    exists already (an older copy is never overwritten). OSError when the copy cannot be written."""
    data = path.read_bytes()
    target = path.with_name(path.name + ".bak")
    if target.exists():
        if target.read_bytes() == data:        # this very content is kept already (a restart before the rewrite)
            return target
        target = path.with_name(f"{path.name}.{int(time.time())}.bak")
    atomic_write_bytes(target, data)
    return target


def _write_corrupt_copy(path: Path, data: bytes) -> Path:
    """The raw bytes of an unreadable ``path`` as ``<name>.corrupt-<UTC time>`` (``-2``, ``-3`` ... when that name is taken
    by other content). A copy with these very bytes that exists already is reused (a restart before the next save).
    OSError when the copy cannot be written."""
    for old in sorted(path.parent.glob(path.name + ".corrupt-*")):
        try:
            if old.is_file() and not old.name.endswith(".tmp") and old.read_bytes() == data:
                return old
        except OSError:
            continue
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target, n = path.with_name(f"{path.name}.corrupt-{stamp}"), 1
    while target.exists():
        n += 1
        target = path.with_name(f"{path.name}.corrupt-{stamp}-{n}")
    atomic_write_bytes(target, data)
    return target


def _clean_used_at(used: object) -> float:
    """The time of the last use as stored: a finite number from 0 to USED_AT_MAX, else 0 (NaN, Infinity, a huge or a
    negative number, a bool, a text): one odd entry never makes the file unreadable or a listing fail (JSON has no NaN)."""
    if isinstance(used, bool) or not isinstance(used, (int, float)):
        return 0.0
    try:
        f = float(used)
    except OverflowError:
        return 0.0
    return f if math.isfinite(f) and 0.0 <= f <= USED_AT_MAX else 0.0


class LibraryUnavailable(OSError):
    """teams.json cannot be written (a directory in its place, no space, no permission): nothing changed. The routes
    answer 503 ``library_unavailable``."""
    code = "library_unavailable"


class ClubExists(Exception):
    """A new club was asked for, but the name already identifies a club (its full name, abbreviation or an alias,
    folded: ``_find``). Nothing changed; ``id`` is that club. The route answers 409 ``exists``."""
    code = "exists"

    def __init__(self, club: dict):
        super().__init__(f"\"{club['name']}\" is in the team library already.")
        self.id, self.club = club["id"], club


class AliasTaken(ValueError):
    """An abbreviation or alias that already names another club (its full name, abbreviation or an alias, folded):
    one text must identify one club (``_find``). The route answers 409 ``alias_taken``."""
    code = "alias_taken"

    def __init__(self, text: str, other: str):
        super().__init__(f"\"{text}\" already names the club {other}: an abbreviation or alias names one club only.")
        self.text, self.other = text, other


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _find_in(entries: OrderedDict[str, dict], name: str) -> str | None:
    """The id of the entry of the club called ``name`` in ``entries``: the folded full name, else an exact folded abbreviation
    or alias (the most recently used when several match), or None. The short name is never a key. An abbreviation or alias never
    finds a club whose name carries another club type than ``name`` ("EV Nordstadt" is not "EHC Nordstadt"), and a town alone
    finds none by them while two clubs of the town with different types are known (#595 AC2)."""
    q = fold(name)
    if not q:
        return None
    found = None
    for eid, e in entries.items():           # oldest use first: the last match is the most recent
        if fold(e["name"]) == q:
            found = eid
    if found is None and not town_alone(name, town_types(e["name"] for e in entries.values())):
        for eid, e in entries.items():
            if other_club(name, e["name"], e["abbr"]):      # an alias never makes "EV <town>" the club "EHC <town>" (#595)
                continue
            if (e["abbr"] and fold(e["abbr"]) == q) or any(fold(a) == q for a in e["aliases"]):
                found = eid
    return found


class TeamView:
    """The library as of its last save or load, read without the library lock (#428): the state the engine loop publishes
    reads it (server.py add_team_info), so a team save that holds the lock while it writes the card never holds up the
    loop. Never changes once made (a save makes a new one; the entries themselves are only ever replaced, never changed in
    place); a reader gets copies. Under the library lock it is what the library holds: every change is saved or rolled back
    before the lock is let go."""

    def __init__(self, entries: OrderedDict[str, dict], revision: int):
        self._e, self.revision = entries, revision

    def get(self, key: str | None) -> dict | None:
        e = self._e.get(key) if key else None
        return dict(e) if e else None

    def key_for(self, name: str) -> str | None:
        """The id of the club called ``name`` (``TeamLibrary.key_for``), or None."""
        return _find_in(self._e, name)

    def all(self) -> list[dict]:
        """Oldest use first (``TeamLibrary.all``)."""
        return [dict(e) for e in self._e.values()]


class TeamLibrary:
    def __init__(self, path: Path | None = None, *, clock: Callable[[], float] = time.time,
                 in_use: Callable[[], set[str]] = lambda: set(), max_entries: int = MAX_TEAMS):
        self.path, self.clock, self.in_use, self.max = Path(path) if path else None, clock, in_use, max_entries
        self._lock = threading.RLock()      # every read and write of the entries; ``lock`` for a check-then-write
        self._e: OrderedDict[str, dict] = OrderedDict()      # oldest use first
        self._copy_pending = False      # the file on disk is unreadable and not copied yet: it must not be overwritten
        self.revision = 0               # counts the writes: a reader may keep what it derived from the entries until it changes
        self._view = TeamView(OrderedDict(), 0)
        self._load()
        self._publish()

    # ---- file ------------------------------------------------------------------------------------
    @staticmethod
    def _clean(raw: object) -> dict | None:
        """One entry from user or file data; None when it is unusable."""
        if not isinstance(raw, dict):
            return None
        name = " ".join(str(raw.get("name") or "").split())[:NAME_MAX]
        if not name:
            return None
        try:
            color = valid_color(raw.get("color"))
        except ValueError:
            return None
        crest = raw.get("crest")
        ho = raw.get("ho_team_id")
        manual = clean_fields(raw.get("manual"))
        custom = raw.get("color_custom") is True or "color_home" in manual      # the user chose the colour
        if custom and "color_home" not in manual:
            manual = clean_fields([*manual, "color_home"])
        used = raw.get("used_at")
        short = " ".join(str(raw.get("short") or "").split())[:SHORT_MAX]
        abbr = " ".join(str(raw.get("abbr") or "").split())[:ABBR_MAX]
        try:
            away = valid_color(raw["color_away"]) if raw.get("color_away") is not None else None
        except ValueError:
            away = None
        return {"name": name, "short": short, "color": color, "color_away": away, "abbr": abbr,
                "aliases": clean_aliases(raw.get("aliases"), abbr),
                "crest": crest if isinstance(crest, str) and _CREST_ID.match(crest) else None,
                "ho_team_id": str(ho)[:64] if ho else None,
                "id_guessed": raw.get("id_guessed") is True and bool(ho),
                "color_custom": custom, "color_auto": raw.get("color_auto") is True and not custom,
                "manual": manual, "ho": [f for f in clean_fields(raw.get("ho")) if f not in manual],
                "used_at": _clean_used_at(used)}

    def _keep_unreadable(self, data: bytes | None, why: object) -> None:
        """The file cannot be used: its bytes are copied aside first (``_write_corrupt_copy``). Until that copy exists
        no save overwrites the file (``_save`` tries the copy again and refuses with OSError)."""
        self._copy_pending = True
        try:
            if data is None:
                data = self.path.read_bytes()
            copy = _write_corrupt_copy(self.path, data)
        except OSError as err:
            log.error("unreadable team library %s (%s), starting empty; cannot copy it aside (%s), so it is not "
                      "overwritten", self.path, why, err)
            return
        self._copy_pending = False
        log.error("unreadable team library %s (%s), starting empty; the original is kept as %s", self.path, why, copy.name)

    def _decode(self, data: bytes) -> tuple[OrderedDict, bool, list[str]]:
        """The entries of the file's bytes (oldest use first), whether the file must be rewritten once, and short labels
        of the unusable entries. Raises on anything unreadable (``_load`` treats every exception as an unreadable file)."""
        doc = json.loads(data.decode("utf-8"))
        if not isinstance(doc, dict) or not isinstance(doc.get("teams"), list):
            raise ValueError('not a {"teams": [...]} object')
        cleaned = [(self._clean(raw), raw) for raw in doc["teams"]]
        rows = [(e, raw) for e, raw in cleaned if e]
        unusable = [repr(raw.get("name") if isinstance(raw, dict) else raw)[:40] for e, raw in cleaned if not e]
        # never merge or drop. An entry keeps its saved id when that is a valid, unused random id; every other (older
        # hash ids, a repeated id) gets a new one, and the file is rewritten once with them
        out: OrderedDict[str, dict] = OrderedDict()
        assigned = False
        for e, raw in sorted(rows, key=lambda r: r[0]["used_at"]):
            sid = raw.get("id")
            if not (isinstance(sid, str) and _TEAM_ID.match(sid)) or sid in out:
                sid, assigned = new_id(), True
                while sid in out:
                    sid = new_id()
            if e["color_away"] is None and "color_away" not in raw:      # an older file: the away jersey gets a default
                e["color_away"], assigned = contrasting(e["color"]), True
            assigned = assigned or "abbr" not in raw or "aliases" not in raw      # the new fields appear in the file once
            out[sid] = {**e, "id": sid}
        return out, assigned, unusable

    def _load(self) -> None:
        self._copy_pending = False
        if self.path is None or not self.path.exists():
            return
        try:
            data = self.path.read_bytes()
        except OSError as e:
            self._keep_unreadable(None, e)
            return
        # any error while the file is decoded or cleaned (bad UTF-8 or JSON, OverflowError from a huge number,
        # RecursionError from deep nesting, anything else) means it is unreadable: copied aside, the library starts empty
        try:
            loaded, assigned, unusable = self._decode(data)
        except Exception as e:      # noqa: BLE001 - never crash startup over the file's content
            self._keep_unreadable(data, f"{type(e).__name__}: {str(e)[:200]}")
            return
        if unusable:        # no name or no valid colour: left out of the list, kept in the copy below
            log.warning("team library %s: %d unusable entries left out (no name or no #rrggbb colour): %s", self.path,
                        len(unusable), ", ".join(unusable)[:300])
        self._e.update(loaded)
        if assigned or unusable:
            # the first rewrite by this version: the original file is copied first, and stays as it is if that fails
            try:
                copy = _write_backup_copy(self.path)
                log.warning("team library %s: original kept as %s before the first rewrite", self.path, copy.name)
            except OSError as err:
                log.error("cannot copy team library %s (%s), the file is not rewritten", self.path, err)
                return
        if assigned:
            try:
                self._save()
            except OSError as err:
                log.error("cannot save team library %s (%s)", self.path, err)

    def reload(self) -> None:
        """Read the file again (after a restore wrote it, backup.py)."""
        with self._lock:
            self._e.clear()
            self._load()
            self.revision += 1          # the entries changed without a save
            self._publish()

    def _find(self, name: str) -> str | None:
        """The id of the entry of the club called ``name`` (``_find_in``), or None."""
        return _find_in(self._e, name)

    def key_for(self, name: str) -> str | None:
        """The id of the club called ``name`` (see ``_find``), or None."""
        with self._lock:
            return self._find(name)

    @property
    def lock(self) -> threading.RLock:
        """The library lock (re-entrant): a caller that checks the library and then writes it holds it around both, so
        no other write lands in between. Never held while waiting for anything else that may take it (crests)."""
        return self._lock

    def view(self) -> TeamView:
        """The entries as of the last save or load, without waiting for the lock (TeamView, #428)."""
        return self._view

    def _publish(self) -> None:
        self._view = TeamView(OrderedDict(self._e), self.revision)

    def _save(self) -> None:
        """Writes the file. LibraryUnavailable (an OSError) when it cannot be written; the caller restores its entries."""
        self.revision += 1              # every change of the entries is saved (also a rollback follows a save)
        if self.path is None:
            self._publish()
            return
        try:
            if self._copy_pending:          # the unreadable original must be copied aside before it is overwritten
                if self.path.exists():
                    copy = _write_corrupt_copy(self.path, self.path.read_bytes())      # OSError: nothing is written
                    log.warning("team library %s: unreadable original kept as %s", self.path, copy.name)
                self._copy_pending = False
            atomic_write_json(self.path, {"version": 1, "teams": list(self._e.values())})
            self._publish()             # only what is on the card: a write that fails is rolled back, the view stays
        except LibraryUnavailable:
            raise
        except OSError as err:
            log.error("cannot write team library %s (%s)", self.path, err)
            raise LibraryUnavailable(f"the team library cannot be written: {err}") from err

    # ---- use -------------------------------------------------------------------------------------
    def remember(self, name: str, *, short: str | object = UNSET, color: str | object = UNSET, crest: str | None | object = UNSET,
                 ho_team_id: str | None | object = UNSET, color_custom: bool = False, color_auto: bool = False,
                 color_away: str | None | object = UNSET, abbr: str | object = UNSET,
                 aliases: list[str] | object = UNSET, manual: list[str] | tuple = (), ho: list[str] | tuple = ()) -> dict:
        """Adds the club or updates its entry (club identity: ``_find``), and makes it the most recently used. ValueError
        on bad input. A field that is not passed (``short``, ``color``, ``crest``, ``ho_team_id``, ...) keeps the value of
        the existing entry; a colour the user chose (``color_custom``) is never replaced by a call that does not set it
        itself. A club found by its abbreviation or an alias keeps its name (``name`` is not a spelling of it)."""
        if color_away is not UNSET and color_away is not None:
            valid_color(color_away)                         # ValueError: a bad away colour never wipes the stored one
        entry = self._clean({"name": name, "short": "" if short is UNSET else short, "color": DEFAULT_TEAM_COLORS["home"] if color is UNSET else color,
                             "crest": None if crest is UNSET else crest, "ho_team_id": None if ho_team_id is UNSET else ho_team_id,
                             "color_custom": color_custom, "color_auto": color_auto,
                             "color_away": None if color_away is UNSET else color_away,
                             "abbr": "" if abbr is UNSET else abbr, "aliases": [] if aliases is UNSET else aliases,
                             "manual": list(manual), "ho": list(ho)})
        if entry is None:
            raise ValueError("a team needs a name and a #rrggbb colour")
        if crest is not UNSET and crest is not None and entry["crest"] is None:
            raise ValueError("bad crest id")
        with self._lock:
            entry["used_at"] = self.clock()
            old = dict(self._e)
            kept_id = self._find(entry["name"])
            entry["id"] = kept_id or self._new_free_id()
            kept = self._e.get(entry["id"])
            if kept is None and color_away is UNSET:
                entry["color_away"] = contrasting(entry["color"])
            if kept is not None:                            # what was not sent stays as it was
                if fold(kept["name"]) != fold(entry["name"]):       # found by abbreviation or alias: no rename
                    entry["name"] = kept["name"]
                if short is UNSET:
                    entry["short"] = kept["short"]
                if crest is UNSET:
                    entry["crest"] = kept["crest"]
                if ho_team_id is UNSET:
                    entry["ho_team_id"] = kept["ho_team_id"]
                    entry["id_guessed"] = kept["id_guessed"]
                if color_away is UNSET:
                    entry["color_away"] = kept["color_away"]
                if abbr is UNSET:
                    entry["abbr"] = kept["abbr"]
                if aliases is UNSET:
                    entry["aliases"] = kept["aliases"]
                entry["aliases"] = clean_aliases(entry["aliases"], entry["abbr"])
                if color is UNSET or (kept["color_custom"] and not entry["color_custom"]):
                    entry["color"], entry["color_custom"], entry["color_auto"] = (
                        kept["color"], kept["color_custom"], kept["color_auto"])
                entry["manual"] = clean_fields([*kept["manual"], *entry["manual"]])
                if entry["color_custom"] and "color_home" not in entry["manual"]:
                    entry["manual"] = clean_fields([*entry["manual"], "color_home"])
                entry["ho"] = [f for f in clean_fields([*kept["ho"], *entry["ho"]]) if f not in entry["manual"]]
            self._e.pop(entry["id"], None)
            self._e[entry["id"]] = entry
            self._prune(entry["id"])
            try:
                self._save()
            except BaseException:
                self._e = OrderedDict(old)
                raise
            return dict(entry)

    def create(self, name: str, **kw) -> dict:
        """A new club: like ``remember`` with the same fields, but ClubExists (nothing changes) when ``name`` already
        identifies a club (``_find``). The check and the write hold the lock together, so a club is never merged."""
        with self._lock:
            kid = self._find(" ".join(str(name or "").split())[:NAME_MAX])
            if kid is not None:
                raise ClubExists(dict(self._e[kid]))
            return self.remember(name, **kw)

    def _new_free_id(self) -> str:
        eid = new_id()
        while eid in self._e:
            eid = new_id()
        return eid

    def touch(self, key: str) -> dict | None:
        """Makes exactly this entry the most recently used; nothing else changes. None when it does not exist."""
        with self._lock:
            kept = self._e.get(key)
            if kept is None:
                return None
            old = dict(self._e)
            kept = self._e[key] = {**kept, "used_at": self.clock()}
            self._e.move_to_end(key)
            try:
                self._save()
            except BaseException:
                self._e = OrderedDict(old)
                raise
            return dict(kept)

    def restore_recency(self, times: dict[str, float]) -> None:
        """Puts back the ``used_at`` (and with it the order, oldest use first) of the clubs in ``times`` that still exist;
        nothing else changes. For a rollback of a change that touched recency."""
        with self._lock:
            old = OrderedDict(self._e)
            for key, used in times.items():
                if key in self._e:
                    self._e[key] = {**self._e[key], "used_at": used}
            self._e = OrderedDict(sorted(self._e.items(), key=lambda kv: kv[1]["used_at"]))
            try:
                self._save()
            except BaseException:
                self._e = old
                raise

    def update(self, key: str, *, short: str | object = UNSET, color: str | object = UNSET,
               color_custom: bool | object = UNSET, color_auto: bool | object = UNSET,
               color_away: str | None | object = UNSET, abbr: str | object = UNSET, aliases: list[str] | object = UNSET,
               crest: str | None | object = UNSET, ho_team_id: str | None | object = UNSET,
               manual_add: tuple | list | set = (), manual_clear: tuple | list | set = (),
               ho_add: tuple | list | set = (), id_guessed: bool | object = UNSET) -> dict | None:
        """An explicit edit of exactly this entry (by id): only the fields passed change, the name never does, and the
        entry becomes the most recently used. None when it does not exist; ValueError on bad input (nothing changes).
        ``manual_add`` marks club fields as changed by hand, ``manual_clear`` hands them back to hockey-online, ``ho_add``
        records fields whose new value came from hockey-online (``update_from_ho``). A club field set here without
        ``ho_add`` is no longer marked as coming from hockey-online. ``id_guessed``: the hockeydata id was filled by the
        short-name guess (a source never adds an alias for a club found by it); False once the user confirmed the club."""
        with self._lock:
            kept = self._e.get(key)
            if kept is None:
                return None
            raw = {**kept}
            sent = {_ENTRY_FIELD[k] for k, v in (("short", short), ("crest", crest), ("color", color),
                                                 ("color_away", color_away)) if v is not UNSET}
            manual = (set(kept["manual"]) | set(manual_add)) - set(manual_clear)
            if color_custom is False:
                manual.discard("color_home")
            if "color_home" in manual_clear:
                color_custom = False
            raw["manual"] = clean_fields(list(manual))
            raw["ho"] = clean_fields(list((set(kept["ho"]) - (sent - set(ho_add))) | set(ho_add)))
            for k, v in (("short", short), ("color", color), ("color_custom", color_custom), ("color_auto", color_auto),
                         ("color_away", color_away), ("abbr", abbr), ("aliases", aliases), ("crest", crest),
                         ("ho_team_id", ho_team_id)):
                if v is not UNSET:
                    raw[k] = v
            if id_guessed is not UNSET:
                raw["id_guessed"] = id_guessed is True
            elif ho_team_id is not UNSET:
                raw["id_guessed"] = False                    # a new id set by hand or by a pick that is no guess
            if color is not UNSET:
                valid_color(color)
            if color_away is not UNSET and color_away is not None:
                valid_color(color_away)
            if crest is not UNSET and crest is not None and not (isinstance(crest, str) and _CREST_ID.match(crest)):
                raise ValueError("bad crest id")
            if raw.get("color_custom") is True:
                raw["color_auto"] = False
            entry = self._clean(raw)
            if entry is None:
                raise ValueError("a team needs a name and a #rrggbb colour")
            if abbr is not UNSET or aliases is not UNSET:
                self._refuse_taken(key, entry["abbr"], entry["aliases"])
            entry.update(id=key, used_at=self.clock())
            old = dict(self._e)
            self._e[key] = entry
            self._e.move_to_end(key)
            try:
                self._save()
            except BaseException:
                self._e = OrderedDict(old)
                raise
            return dict(entry)

    def update_from_ho(self, key: str, *, short: str | object = UNSET, crest: str | object = UNSET,
                       color: str | object = UNSET, color_away: str | object = UNSET,
                       ho_team_id: str | object = UNSET, guessed: bool = False) -> tuple[dict | None, list[str]]:
        """hockey-online, the second writer: fills and updates the club
        fields of exactly this entry that the user never changed by hand (not in ``manual``); a field in ``manual`` is
        left as it is. Values are checked like the PATCH edit (ValueError, nothing changes). A short name longer than
        SHORT_MAX is not taken (the game copy keeps it in full). Returns (entry, the club fields that changed); (None, [])
        when the entry does not exist. ``guessed``: the club was found by the short-name fallback, so an id filled now is
        marked ``id_guessed``. Check and write hold the lock."""
        with self._lock:
            kept = self._e.get(key)
            if kept is None:
                return None, []
            locked = set(kept["manual"])
            upd: dict = {}
            if isinstance(short, str):
                s2 = " ".join(short.split())
                if "short" not in locked and s2 and len(s2) <= SHORT_MAX and s2 != kept["short"]:
                    upd["short"] = s2
            if isinstance(crest, str) and "crest" not in locked and crest != kept["crest"]:
                upd["crest"] = crest
            if isinstance(color, str) and "color_home" not in locked and valid_color(color) != kept["color"]:
                upd.update(color=valid_color(color), color_auto=False)
            if isinstance(color_away, str) and "color_away" not in locked and valid_color(color_away) != kept["color_away"]:
                upd["color_away"] = valid_color(color_away)
            fields = sorted({_ENTRY_FIELD[k] for k in upd if k in _ENTRY_FIELD})
            if isinstance(ho_team_id, str) and ho_team_id and ho_team_id != kept["ho_team_id"]:
                upd["ho_team_id"] = ho_team_id          # an attribute, not a protected field
                upd["id_guessed"] = guessed
            if not upd:
                return dict(kept), []
            return self.update(key, **upd, ho_add=fields), fields

    def clear_manual(self, key: str, field: str) -> dict | None:
        """"HockeyOnline-Wert uebernehmen": the field is no longer marked as changed by hand, so the next hockey-online
        refresh fills it. The value stays until then. ValueError for an unknown field, None for an unknown entry."""
        if field not in MANUAL_FIELDS:
            raise ValueError(f"unknown field {field!r}")
        with self._lock:
            if key not in self._e:
                return None
            return self.update(key, manual_clear=(field,))

    def _refuse_taken(self, key: str | None, abbr: str, aliases: list[str]) -> None:
        """AliasTaken when an abbreviation or alias (cleaned) that is new to the club ``key`` (not its abbreviation or one
        of its aliases already) is the full name, abbreviation or an alias of another club (folded). Texts the club had
        before stay allowed, so an older file with a shared alias never blocks a save of the short name."""
        kept = self._e.get(key) if key else None
        own = {fold(x) for x in (kept["abbr"], *kept["aliases"]) if x} if kept else set()
        for text in (x for x in (abbr, *aliases) if x and fold(x) not in own):
            q = fold(text)
            for eid, e in self._e.items():
                if eid != key and q in {fold(x) for x in (e["name"], e["abbr"], *e["aliases"]) if x}:
                    raise AliasTaken(text, e["name"])

    def check_free(self, key: str | None, *, abbr: str | object = UNSET, aliases: list[str] | object = UNSET) -> None:
        """The check of ``update`` before anything changes: AliasTaken when the abbreviation or an alias would name
        another club too (``key`` None: a club that has no entry yet)."""
        a = "" if abbr is UNSET else " ".join(str(abbr or "").split())[:ABBR_MAX]
        with self._lock:
            kept = self._e.get(key) if key else None
            if abbr is UNSET and kept:
                a = kept["abbr"]
            al = clean_aliases([] if aliases is UNSET else aliases, a)
            self._refuse_taken(key, a if abbr is not UNSET else "", al)

    def find_hd(self, name: str, short: str, ho_team_id: str) -> dict | None:
        """The club a hockeydata team is (picker), in the order of SPEC.md: the club linked to this hockeydata id, else its
        full name, abbreviation or alias (``_find``), else a club WITHOUT a hockeydata id whose abbreviation or alias is
        the hockeydata short name (folded; the most recently used wins each step). A club linked to another hockeydata id
        is never found by the short name (short names repeat: "ESV" is Kempten and Kaufbeuren). A club whose name carries another
        club type than ``name`` is found by none of these (#595: "EV Nordstadt" is never "EHC Nordstadt", not by an alias, the
        town as the short name or an id it got by a wrong match). None when no club matches."""
        with self._lock:
            kid = None
            if ho_team_id:
                for eid, e in self._e.items():
                    # an id that a club of another type got (a wrong match of earlier) never makes it this team (#595)
                    if e["ho_team_id"] == ho_team_id and not other_club(name, e["name"], e["abbr"]):
                        kid = eid
            if kid is None:
                kid = self._find(name)
            q = fold(short)
            if kid is None and q:
                for eid, e in self._e.items():
                    if e["ho_team_id"] or other_club(name, e["name"], e["abbr"]):
                        continue
                    if (e["abbr"] and fold(e["abbr"]) == q) or any(fold(a) == q for a in e["aliases"]):
                        kid = eid
            return dict(self._e[kid]) if kid else None

    def _prune(self, keep: str) -> None:
        excess = len(self._e) - self.max
        if excess <= 0:
            return
        protected = set(self.in_use()) | {keep}
        for key in list(self._e):
            if excess <= 0:
                break
            if key not in protected:
                del self._e[key]
                excess -= 1

    def get(self, key: str) -> dict | None:
        with self._lock:
            e = self._e.get(key)
            return dict(e) if e else None

    def all(self) -> list[dict]:
        """Oldest use first (the file order)."""
        with self._lock:
            return [dict(e) for e in self._e.values()]

    def delete(self, key: str) -> bool:
        with self._lock:
            if key not in self._e:
                return False
            old = dict(self._e)
            del self._e[key]
            try:
                self._save()
            except BaseException:
                self._e = OrderedDict(old)
                raise
            return True

    def find_club(self, text: str) -> dict | None:
        """The club whose abbreviation or one of whose aliases is ``text`` (exact on the folded text: case, spaces and
        umlauts ignored; never fuzzy, never the name). The most recently used wins when several share one. None if none."""
        q = fold(text)
        if not q:
            return None
        with self._lock:
            found = None
            for e in self._e.values():           # oldest use first: the last match is the most recent
                if (e["abbr"] and fold(e["abbr"]) == q) or any(fold(a) == q for a in e["aliases"]):
                    found = e
            return dict(found) if found else None

    def add_alias(self, club: str | dict, text: str) -> dict | None:
        """Adds ``text`` as an alias of ``club`` (its id or its entry), the call of a source after a confirmed match.
        Nothing changes (the entry is returned) for an empty text, one longer than ALIAS_MAX (skipped, never cut), the abbreviation, the name or short name, an alias
        that exists, or a full list. None when the club does not exist. AliasTaken (nothing changes) when the text is
        the name, abbreviation or an alias of another club: a caller skips the alias and logs it. Does not change the
        order of use."""
        cid = club.get("id") if isinstance(club, dict) else club
        text = " ".join(str(text or "").split())
        with self._lock:
            e = self._e.get(cid)
            if e is None:
                return None
            known = {fold(x) for x in (e["abbr"], e["name"], e["short"], *e["aliases"]) if x}
            if not text or len(text) > ALIAS_MAX or fold(text) in known or len(e["aliases"]) >= ALIASES_MAX:
                return dict(e)
            self._refuse_taken(cid, "", [text])
            old = dict(self._e)
            e = self._e[cid] = {**e, "aliases": [*e["aliases"], text]}
            try:
                self._save()
            except BaseException:
                self._e = OrderedDict(old)
                raise
            return dict(e)

    def crest_ids(self) -> set[str]:
        with self._lock:
            return {e["crest"] for e in self._e.values() if e["crest"]}

    def search(self, q: str = "") -> list[dict]:
        """Most recently used first. With a query: name or short name starting with it, then a word of the name
        starting with it, then containing it (umlaut- and case-insensitive); recency decides within a group."""
        q = fold(q)
        with self._lock:
            rows = [dict(e) for e in reversed(self._e.values())]
        if not q:
            return rows
        out: list[tuple[int, int, dict]] = []
        for i, e in enumerate(rows):
            r = rank(q, e["name"], e["short"])
            if r is not None:
                out.append((r, i, e))
        return [e for _, _, e in sorted(out, key=lambda r: r[:2])]


def confirm_alias(library: TeamLibrary, club: str | dict, *texts: str) -> None:
    """The call of every source after the USER confirmed a match (Eisplan "Uebernehmen", a hockey-online link, a
    hockeydata pick): each spelling becomes an alias of the club through ``add_alias`` (a no-op for the abbreviation, the
    name, an alias that exists, a full list; appended after the manual aliases, order of use untouched). An alias that
    names another club (AliasTaken) or a library that cannot be written is skipped and logged: a spelling is a nicety
    and never fails the action it follows. Never call it for a guess or for a test game."""
    for text in texts:
        try:
            library.add_alias(club, text)
        except AliasTaken as err:
            log.info("alias \"%s\" not added, %s", text, err)
        except OSError as err:
            log.warning("alias \"%s\" not added, the team library is not writable (%s)", text, err)
