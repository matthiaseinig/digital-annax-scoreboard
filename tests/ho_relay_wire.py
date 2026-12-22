"""hockey-online's strict entry parser, ported key for key (app/src/tk/protocol.ts parseEntryBody and parseEntryInput at
hockey-online PR #1845, tk.v2 slice 1; docs/architecture/tk-relay-protocol.md 4.2a). The tests feed the Pi's encoded
frames through it: a body the relay would refuse (a key too many or too few, a value out of range) fails here.
``game``: the relay takes the StadionUhr's game number (4.2b, hockey-online PR #2020); one without it refuses the key."""
import re

TK_ENTRY_ID = re.compile(r"^suj_[0-9A-HJKMNP-TV-Z]{26}$")
WALL_CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_GS, MAX_PERIOD, MAX_NUMBER, MAX_INT = 36_000, 9, 99, 2 ** 31
V1_TYPES = ("period.start", "period.end")
V2_TYPES = ("goal.mark", "goal.revoke", "penalty.start", "penalty.correct", "penalty.end", "timeout", "goalie.change")
TEAMS = ("home", "guest")
KINDS = ("2", "2+2", "2+10", "5", "10")
TIMED = ("period", "gs")


def int_in(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def only_keys(o, required, optional=()):
    return all(k in o for k in required) and all(k in required or k in optional for k in o)


def is_number_or_null(v):
    return v is None or int_in(v, 0, MAX_NUMBER)


def is_target(v):
    return isinstance(v, str) and TK_ENTRY_ID.fullmatch(v) is not None


def period_part(body):
    if not int_in(body.get("period"), 1, MAX_PERIOD) or not int_in(body.get("gs"), 0, MAX_GS):
        return None
    wc = body.get("wallClock")
    if "wallClock" in body and (not isinstance(wc, str) or not WALL_CLOCK.fullmatch(wc)):
        return None
    return {k: body[k] for k in ("period", "gs", "wallClock") if k in body}


def without_game(value):
    """A body or an anchor without the game number (withoutGame): how the relay compares entries and what a Pi gets."""
    return {k: v for k, v in value.items() if k != "game"}


def parse_entry_body(type_, body, game=False):
    """The body with exactly the keys of its type (``game``: and the game number, an integer 1 to 2^31), or None."""
    if not isinstance(body, dict):
        return None
    if game and "game" in body:
        own = parse_entry_body(type_, without_game(body)) if int_in(body["game"], 1, MAX_INT) else None
        return {**own, "game": body["game"]} if own else None
    if type_ in V1_TYPES:
        return period_part(body) if only_keys(body, TIMED, ("wallClock",)) else None
    if type_ == "goal.mark":
        if not only_keys(body, (*TIMED, "team", "ends"), ("wallClock",)):
            return None
        head = period_part(body)
        ok = head and body["team"] in TEAMS and (body["ends"] is None or is_target(body["ends"]))
        return {**head, "team": body["team"], "ends": body["ends"]} if ok else None
    if type_ == "goal.revoke":
        return {"target": body["target"]} if only_keys(body, ("target",)) and is_target(body["target"]) else None
    if type_ == "penalty.start":
        if not only_keys(body, (*TIMED, "team", "kind", "number", "queued"), ("wallClock",)):
            return None
        head = period_part(body)
        if not head or body["team"] not in TEAMS or body["kind"] not in KINDS:
            return None
        if not is_number_or_null(body["number"]) or not isinstance(body["queued"], bool):
            return None
        return {**head, "team": body["team"], "kind": body["kind"], "number": body["number"], "queued": body["queued"]}
    if type_ == "penalty.correct":
        if not only_keys(body, ("target", "gs"), ("number", "rowEnds")) or not is_target(body["target"]):
            return None
        if "number" not in body and "rowEnds" not in body:
            return None
        if not int_in(body["gs"], 0, MAX_GS):
            return None
        if "number" in body and not int_in(body["number"], 0, MAX_NUMBER):
            return None
        if "rowEnds" in body:
            r = body["rowEnds"]
            if not isinstance(r, list) or not 1 <= len(r) <= 2 or not all(int_in(x, 0, MAX_GS) for x in r):
                return None
            if r[0] < body["gs"] or (len(r) == 2 and r[0] > r[1]):
                return None
        return dict(body)
    if type_ == "penalty.end":
        ok = only_keys(body, ("target", "gs")) and is_target(body["target"]) and int_in(body["gs"], 0, MAX_GS)
        return dict(body) if ok else None
    if type_ == "timeout":
        if not only_keys(body, (*TIMED, "team"), ("wallClock",)):
            return None
        head = period_part(body)
        return {**head, "team": body["team"]} if head and body["team"] in TEAMS else None
    if type_ == "goalie.change":
        if not only_keys(body, (*TIMED, "team", "action", "number"), ("wallClock",)):
            return None
        head = period_part(body)
        ok = head and body["team"] in TEAMS and body["action"] in ("empty", "in") and is_number_or_null(body["number"])
        return {**head, "team": body["team"], "action": body["action"], "number": body["number"]} if ok else None
    return None


def parse_entry_input(o, version=1, game=False):
    """(True, entry) or (False, "invalid" | "type"), as the relay answers an entry frame on a socket of ``version``."""
    if not only_keys(o, ("t", "id", "epoch", "seq", "type", "body")):
        return False, "invalid"
    if not isinstance(o["id"], str) or not TK_ENTRY_ID.fullmatch(o["id"]) or not int_in(o["epoch"], 1, MAX_INT) \
            or not int_in(o["seq"], 1, MAX_INT):
        return False, "invalid"
    if o["type"] not in (*V1_TYPES, *V2_TYPES) or (o["type"] in V2_TYPES and version < 2):
        return False, "type"
    body = parse_entry_body(o["type"], o["body"], game)
    return (True, {**{k: o[k] for k in ("id", "epoch", "seq", "type")}, "body": body}) if body else (False, "invalid")
