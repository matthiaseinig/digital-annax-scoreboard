"""Remote timekeeper relay, protocols tk.v1 and tk.v2, as the Pi sees it (the relay protocol of hockey-online; slice P2a,
and the v2 events of StadionUhr #63 / hockey-online #1844).

The Pi offers ``tk.v3``, ``tk.v2`` then ``tk.v1``; the relay's welcome says which one the session speaks (``v`` 1 to 3).
All share one envelope; v2 only adds entry types (``V2_TYPES``): goals, penalties, timeouts and goalkeeper changes; v3
(proposal, docs/HO-RELAY-GAMEINFO.md) adds the host's ``game-info`` and ``roster`` and the Pi's ``clock-info``. A v2 entry
goes out only on a v2 session; on a v1 session the outbox holds it (docs/API.md, "hockey-online relay link").

The game number (#419, hockey-online #2014, protocol 4.2b): a relay whose welcome says ``"game": true`` (on v1, v2 and v3)
takes ``game`` in every entry body and anchor: the journal epoch of the game it belongs to. Any other relay refuses the
key, so the number is put on when the frame is made (``entry_frame``, ``anchor_frame``) and never stored in a body.

Pure functions and constants only: the shapes the Pi sends and the server messages it accepts. Anything the relay sends
that does not match is ignored (``parse_server`` returns None), never trusted half way.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .gameinfo import parse_frame as parse_info_frame

PROTOCOL = "tk.v1"
PROTOCOL_V2 = "tk.v2"
PROTOCOL_V3 = "tk.v3"                  # v2 plus game info, rosters and clock info (docs/HO-RELAY-GAMEINFO.md, #335)
SUBPROTOCOLS = (PROTOCOL_V3, PROTOCOL_V2, PROTOCOL)  # offered in this order: the relay picks the newest it speaks
VERSIONS = (1, 2, 3)
INFO_VERSION = 3                       # the first version with game-info, roster and clock-info
MAX_FRAME_BYTES = 4096                 # incoming frames at the relay; the Pi never sends more
MAX_SERVER_FRAME = 4096                # every frame the relay sends to the Pi is at most this long (spec 4)
MAX_RESULTS = 25                       # a ``results`` answer carries at most this many (pull again from the last seq + 1)
MAX_INT = 2 ** 31
MAX_GS = 36_000                        # game seconds an entry may name
MAX_GS_MS = MAX_GS * 1000              # an anchor's gsMs
MAX_PERIOD = 9
MAX_SAFE_INT = 2 ** 53 - 1
ANCHOR_MAX_AGE_MS = 2000               # the relay accepts an anchor's atServerMs within [now - 2000, now]
MAX_ENTRIES = 5000

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
ENTRY_ID_RE = re.compile(r"suj_[0-9A-HJKMNP-TV-Z]{26}")
LINK_ID_RE = re.compile(r"[A-Za-z0-9_-]{22}")
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")
CODE_RE = re.compile(r"[0-9A-HJKMNP-TV-Z]{8}")
# dropped from a typed code: white space, any hyphen, dash or minus (a phone keyboard offers many), the soft hyphen and
# zero-width characters (device.py ZERO_WIDTH); the on-screen keyboard's font made a Unicode dash look like "-" (#381)
CODE_DROP = re.compile("[\\s\\-\u00ad\u180e\u200b-\u200d\u2010-\u2015\u2043\u2060\u2212\ufe58\ufe63\ufeff\uff0d]+")
WALL_CLOCK_RE = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
RESULT_CODE_RE = re.compile(r"[a-z0-9.-]{1,40}")

V1_TYPES = ("period.start", "period.end")
V2_TYPES = ("goal.mark", "goal.revoke", "penalty.start", "penalty.correct", "penalty.end", "timeout", "goalie.change")
ENTRY_TYPES = V1_TYPES + V2_TYPES
PENALTY_KINDS = ("2", "2+2", "2+10", "5", "10")
TEAMS = ("home", "guest")
GOALIE_ACTIONS = ("empty", "in")
MAX_NUMBER = 99                        # a jersey number on the wire (hockey-online refuses above 99)
RESULT_STATUSES = ("applied", "merged", "waiting", "rejected", "superseded")
FINAL_STATUSES = frozenset({"applied", "merged", "rejected", "superseded"})
MODES = ("preparation", "pregame", "live", "final")

BACKOFF_S = (1.0, 2.0, 5.0, 10.0, 30.0)   # reconnect after a close other than 4000, 4001, 4029, 4401, 4404
CLOSE_ENDED = 4000
CLOSE_REPLACED = 4001                  # another socket with this token took over: stand down, never reconnect
CLOSE_RATE = 4008
CLOSE_BUDGET = 4029                    # the relay ended the link (its daily budget): the link is gone
CLOSE_BAD_TOKEN = 4401
CLOSE_GONE = 4404
FINAL_CLOSES = frozenset({CLOSE_ENDED, CLOSE_REPLACED, CLOSE_BUDGET, CLOSE_BAD_TOKEN, CLOSE_GONE})


def normalize_code(text: object) -> str | None:
    """A typed pairing code as the relay looks it up (upper case, no spaces, hyphens, Unicode dashes or zero-width
    characters, O as 0, I and L as 1), or None when it is malformed. Same rule as hockey-online's normalizeCode."""
    if not isinstance(text, str) or len(text) > 64:
        return None
    code = CODE_DROP.sub("", text).upper().replace("O", "0").replace("I", "1").replace("L", "1")
    return code if CODE_RE.fullmatch(code) else None


def format_code(code: str) -> str:
    return f"{code[:4]}-{code[4:]}"


def _int_in(v: object, lo: int, hi: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def period_body(period: int, gs: int, wall_clock: str | None = None) -> dict:
    """The body of a period.start or period.end entry (the P2a allow-list); ValueError when out of range."""
    if not _int_in(period, 1, MAX_PERIOD):
        raise ValueError(f"period must be 1..{MAX_PERIOD}")
    if not _int_in(gs, 0, MAX_GS):
        raise ValueError(f"gs must be 0..{MAX_GS}")
    body: dict[str, Any] = {"period": period, "gs": gs}
    if wall_clock is not None:
        if not isinstance(wall_clock, str) or not WALL_CLOCK_RE.fullmatch(wall_clock):
            raise ValueError("wallClock must be HH:mm")
        body["wallClock"] = wall_clock
    return body


def entry_version(type_: str) -> int:
    """The protocol version an entry type needs: 2 for the v2 events, 1 for period start and end."""
    return 2 if type_ in V2_TYPES else 1


def _id(v: object) -> bool:
    return isinstance(v, str) and ENTRY_ID_RE.fullmatch(v) is not None


def _number(v: object) -> bool:
    """A player number or null (unknown)."""
    return v is None or _int_in(v, 0, MAX_NUMBER)


# per v2 type: (required keys beyond the timed ones, optional keys, timed: period, gs and wallClock? come first)
_V2_SHAPES: dict[str, tuple[frozenset, frozenset, bool]] = {
    "goal.mark": (frozenset({"team", "ends"}), frozenset(), True),
    "goal.revoke": (frozenset({"target"}), frozenset(), False),
    "penalty.start": (frozenset({"team", "kind", "number", "queued"}), frozenset(), True),
    "penalty.correct": (frozenset({"target", "gs"}), frozenset({"number", "rowEnds"}), False),
    "penalty.end": (frozenset({"target", "gs"}), frozenset(), False),
    "timeout": (frozenset({"team"}), frozenset(), True),
    "goalie.change": (frozenset({"team", "action", "number"}), frozenset(), True),
}


def _row_ends(v: object, gs: int) -> bool:
    """1 or 2 game seconds (0..MAX_GS), not decreasing, the first not before the correction's ``gs``."""
    return (isinstance(v, list) and 1 <= len(v) <= 2 and all(_int_in(x, 0, MAX_GS) for x in v)
            and v[0] >= gs and (len(v) == 1 or v[0] <= v[1]))


def _valid_v2(type_: str, b: dict) -> bool:
    need, opt, timed = _V2_SHAPES[type_]
    if timed:
        need, opt = need | {"period", "gs"}, opt | {"wallClock"}
    if not need <= set(b) <= need | opt:
        return False
    if timed:
        try:
            period_body(b["period"], b["gs"], b.get("wallClock"))
        except ValueError:
            return False
    if "team" in b and b["team"] not in TEAMS:
        return False
    if "target" in b and not _id(b["target"]):
        return False
    if type_ == "goal.mark":
        return b["ends"] is None or _id(b["ends"])
    if type_ == "penalty.start":
        return b["kind"] in PENALTY_KINDS and _number(b["number"]) and isinstance(b["queued"], bool)
    if type_ == "penalty.correct":
        if not {"number", "rowEnds"} & set(b):
            return False                     # a correction that changes nothing is never sent
        return (_int_in(b["gs"], 0, MAX_GS) and ("number" not in b or _int_in(b["number"], 0, MAX_NUMBER))
                and ("rowEnds" not in b or _row_ends(b["rowEnds"], b["gs"])))
    if type_ == "penalty.end":
        return _int_in(b["gs"], 0, MAX_GS)
    if type_ == "goalie.change":
        return b["action"] in GOALIE_ACTIONS and _number(b["number"])
    return True


def valid_entry(entry_id: object, type_: object, body: object) -> bool:
    """Whether an entry passes the relay's and the host's allow-list check (id, type, body; no other keys). It checks
    the shape only; whether the session may carry the type is ``entry_version`` against the welcome's ``v``."""
    if not _id(entry_id) or type_ not in ENTRY_TYPES or not isinstance(body, dict):
        return False
    if type_ in V2_TYPES:
        return _valid_v2(type_, body)
    if not {"period", "gs"} <= set(body) <= {"period", "gs", "wallClock"}:
        return False
    try:
        period_body(body["period"], body["gs"], body.get("wallClock"))
    except ValueError:
        return False
    return True


def dumps(msg: dict) -> str:
    return json.dumps(msg, separators=(",", ":"), ensure_ascii=False)


def _with_game(value: dict, game: object) -> dict:
    """``value`` with the game number as its last key; without it when there is none the relay would take (1 to 2^31)."""
    return {**value, "game": game} if _int_in(game, 1, MAX_INT) else value


def entry_frame(entry_id: str, epoch: int, seq: int, type_: str, body: dict, game: int | None = None) -> str:
    """``game``: the number of the game the entry was written in, only for a relay that takes it."""
    return dumps({"t": "entry", "id": entry_id, "epoch": epoch, "seq": seq, "type": type_,
                  "body": _with_game(body, game)})


def anchor_frame(rev: int, running: bool, gs_ms: int, at_server_ms: int, last_stop: int | None,
                 game: int | None = None) -> str:
    """``game``: the number of the game this clock is of, only for a relay that takes it."""
    return dumps({"t": "anchor", "anchor": _with_game({"rev": rev, "running": running, "gsMs": gs_ms,
                                                       "atServerMs": at_server_ms, "lastStop": last_stop}, game)})


# ---- server messages ------------------------------------------------------------------------------------------------

def _anchor(v: object) -> dict | None:
    if not isinstance(v, dict) or not {"rev", "running", "gsMs", "atServerMs", "lastStop"} <= set(v):
        return None
    if not _int_in(v["rev"], 1, MAX_INT) or not isinstance(v["running"], bool):
        return None
    if not _int_in(v["gsMs"], 0, MAX_GS_MS) or not _int_in(v["atServerMs"], 0, MAX_SAFE_INT):
        return None
    if v["lastStop"] is not None and not _int_in(v["lastStop"], 0, MAX_SAFE_INT):
        return None
    return v


def _opt_code(v: dict) -> bool:
    return "code" not in v or (isinstance(v["code"], str) and RESULT_CODE_RE.fullmatch(v["code"]) is not None)


def _result_item(v: object) -> bool:
    return (isinstance(v, dict) and {"id", "seq", "status"} <= set(v) <= {"id", "seq", "status", "code"}
            and isinstance(v["id"], str) and ENTRY_ID_RE.fullmatch(v["id"]) is not None
            and _int_in(v["seq"], 1, MAX_INT) and v["status"] in RESULT_STATUSES and _opt_code(v))


def _check(m: dict) -> bool:   # noqa: C901 - one flat table of shapes reads better than a dispatch dict of lambdas
    """The required fields of each message, checked strictly. Fields the Pi does not know are ignored."""
    t = m.get("t")
    keys = set(m)
    if t == "welcome":
        return ({"t", "v", "role", "linkId", "serverNow", "peer", "epoch", "lastSeq", "anchor", "mode"} <= keys
                and _int_in(m["v"], min(VERSIONS), max(VERSIONS)) and m["role"] == "pi" and _int_in(m["serverNow"], 0, MAX_SAFE_INT)
                and isinstance(m["peer"], bool) and _int_in(m["epoch"], 0, MAX_INT) and _int_in(m["lastSeq"], 0, MAX_INT)
                and (m["anchor"] is None or _anchor(m["anchor"]) is not None)
                and (m["mode"] is None or m["mode"] in MODES)
                and isinstance(m["linkId"], str) and LINK_ID_RE.fullmatch(m["linkId"]) is not None)
    if t == "peer":
        return "connected" in keys and isinstance(m["connected"], bool)
    if t == "ack":
        return ({"t", "id", "epoch", "seq", "status", "atServerMs"} <= keys     # every ack names the entry's place
                and isinstance(m["id"], str) and ENTRY_ID_RE.fullmatch(m["id"]) is not None
                and _int_in(m["epoch"], 1, MAX_INT) and _int_in(m["seq"], 1, MAX_INT) and m["status"] == "stored"
                and _int_in(m["atServerMs"], 0, MAX_SAFE_INT) and m.get("dup", True) is True)
    if t == "nack":
        return ({"t", "id", "seq", "code"} <= keys and isinstance(m["code"], str)
                and (m["id"] is None or (isinstance(m["id"], str) and ENTRY_ID_RE.fullmatch(m["id"]) is not None))
                and (m["seq"] is None or _int_in(m["seq"], 1, MAX_INT))
                and ("rev" not in m or _int_in(m["rev"], 1, MAX_INT))
                and (m["code"] != "anchor-time" or "rev" in m))     # the nack names the refused anchor
    if t == "resend":
        return {"t", "epoch", "from"} <= keys and _int_in(m["epoch"], 1, MAX_INT) and _int_in(m["from"], 1, MAX_INT)
    if t == "anchor-ack":
        return "rev" in keys and _int_in(m["rev"], 1, MAX_INT)
    if t == "result":
        return ({"t", "id", "epoch", "seq", "status"} <= keys
                and isinstance(m["id"], str) and ENTRY_ID_RE.fullmatch(m["id"]) is not None
                and _int_in(m["epoch"], 1, MAX_INT) and _int_in(m["seq"], 1, MAX_INT)
                and m["status"] in RESULT_STATUSES and _opt_code(m))
    if t == "results":
        return ({"t", "epoch", "results"} <= keys and _int_in(m["epoch"], 1, MAX_INT)
                and isinstance(m["results"], list) and len(m["results"]) <= MAX_RESULTS
                and all(_result_item(r) for r in m["results"]))
    if t == "mode":
        return "mode" in keys and m["mode"] in MODES
    if t == "pong":
        return {"c", "s"} <= keys and _int_in(m["c"], 0, MAX_SAFE_INT) and _int_in(m["s"], 0, MAX_SAFE_INT)
    if t == "ended":
        return "by" in keys and m["by"] in ("host", "pi", "relay")
    if t in ("game-info", "roster"):     # tk.v3 (gameinfo.py): read strictly, a frame that does not fit is dropped whole
        return parse_info_frame(m) is not None
    if t == "error":     # ``rate`` names the dropped entry or result in ``id`` when it carried one
        return ("code" in keys and isinstance(m["code"], str)
                and ("id" not in m or (isinstance(m["id"], str) and ENTRY_ID_RE.fullmatch(m["id"]) is not None)))
    return False


def parse_server(text: object) -> dict | None:
    """One frame from the relay as a dict, or None when it is not one of the shapes above."""
    if not isinstance(text, str) or len(text.encode("utf-8", "replace")) > MAX_SERVER_FRAME:
        return None
    try:
        m = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return m if isinstance(m, dict) and _check(m) else None
