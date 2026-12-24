"""The StadionUhr as an enrolled hockey-online device (tk-relay-protocol section 9.3, D151; issue #194).

The owner registers each StadionUhr once by script; the script prints a one-time enrollment code (16 characters, valid
24 hours, single use). The code is entered once in Admin > System ("HockeyOnline-Gerät"); the Pi redeems it with
``POST /api/tk/v1/devices/enroll`` ``{v:1, enrollCode}`` and gets ``201 {deviceId, deviceToken, venue, label}``
(``venue`` the array of the device's venue names, ``label`` the owner's label from the script: hockey-online ignores a
label the device sends, so the Pi sends none). The rules are hockey-online's (tk-relay-protocol 9.9, worker/src/tk/
devices.ts and deviceSql.ts): code 16 Crockford characters normalised as the pairing code, token 43 base64url
characters, device id 22, label 1 to 60 characters, 1 to 4 distinct venue names of 1 to 100 characters, no control or
format characters.
"Gerät abmelden" revokes the device at hockey-online (``DELETE /api/tk/v1/devices/self`` with
``Authorization: Bearer <deviceToken>``, 204) and drops the token here. The device token is what a later slice (#196)
posts offers with; nothing here posts offers.

Storage: config.json section ``ho_device`` ``{device_id, token, venue: [str], label, base, enrolled_at}``, written like
the relay's pi token (stadionuhr/horelay/service.py): config.json is written mode 0600 (``atomic_write_json`` through
``mkstemp``), the section is a backup secret (backup.SECRET_TOP), the token is never logged and never returned by any
route. The code never leaves this module except in the one enroll request, and is never logged.

Base: the hockey-online origin of the relay (``STADIONUHR_HO_BASE`` overrides the default, ``check_base``). The record
keeps the base it was enrolled with; a revoke sends the token only to that base when it is the configured one or an
allowed https origin (``allowed_base``): a config.json restored from a bundle never sends the token to another host.

Refusals (``DeviceError``, fixed German texts, never the code or the token):

* ``bad_code`` 422: not 16 characters of the code alphabet (also hockey-online's 400 ``bad-code``);
* ``code_unknown`` 404: hockey-online's one answer 404 ``not-found`` for a wrong, used, expired or revoked code;
* ``maybe_used`` 503: the request may have reached hockey-online but no answer came back (timeout, connection reset):
  a lost 201 cannot be repeated (the code is single use), so the text asks for a new code if the next try says unknown;
* ``offers_off`` 503: hockey-online answers 404 ``offers-off`` (the ``TK_OFFERS`` switch is off);
* ``rate_limited`` 429: hockey-online's 429, or the local limit of enroll attempts (``ENROLL_LIMITS``);
* ``unreachable`` 503 (no connection: the request never left), ``unavailable`` 503 (hockey-online's 503, and its
  403 ``origin``, 415, 413 and 400 ``schema``, which mean a bug on this side), ``bad_answer`` 502 (a 201 that does
  not fit: the code is used up, a new one is needed);
* ``already_enrolled`` 409; ``base_not_allowed`` 503 (a revoke whose stored base is not allowed);
* ``write_failed`` 500: config.json could not be written (an enroll then needs a new code).

A revoke clears the token locally when hockey-online confirms it (204) and also on 401 ``unauthorized`` (unknown or
already revoked: final for the device, a lost 204 repeated is a 401), answered as ``revoked: "already"`` without an
error. Any other failure keeps the token (the device is still enrolled there); ``local_only`` then drops it here without
asking hockey-online (the owner's script can still revoke it).
"""

from __future__ import annotations

import collections
import contextlib
import json
import logging
import math
import re
import threading
import unicodedata
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import urlsplit

from ..hdindex import ho_base
from .protocol import TOKEN_RE
from .service import ANSWER_MAX, HttpAnswer, _loopback, allowed_base, check_base

log = logging.getLogger(__name__)

SECTION = "ho_device"
ENROLL_PATH = "/api/tk/v1/devices/enroll"
SELF_PATH = "/api/tk/v1/devices/self"
TIMEOUT_S = 10.0
CODE_LEN = 16
CODE_RE = re.compile(r"[0-9A-HJKMNP-TV-Z]{16}")      # the alphabet of the pairing code (protocol.CODE_RE), 16 long
DEVICE_ID_RE = re.compile(r"[A-Za-z0-9_-]{22}")         # hockey-online deviceSql.ts TK_DEVICE_ID
LABEL_MAX = 60                                          # TK_DEVICE_LABEL_MAX
VENUE_MAX = 100                                         # TK_DEVICE_VENUE_MAX
VENUES_MAX = 4                                          # TK_DEVICE_VENUES_MAX
# JavaScript's \s (what hockey-online's normalizeEnrollCode and deviceText use), not Python's: no \x1c-\x1f or \x85
JS_SPACE = "\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
JS_SPACE_RUN = re.compile(f"[{JS_SPACE}]+")
# removed from a typed code before anything else: invisible characters a paste or a phone keyboard can bring along
ZERO_WIDTH = re.compile("[\u00ad\u180e\u200b-\u200d\u2060\ufeff]")
CODE_DROP = re.compile(f"[{JS_SPACE}-]")
# local attempts that reach hockey-online: at most 5 a minute and 20 an hour (hockey-online has its own budgets too)
ENROLL_LIMITS = ((5, 60.0), (20, 3600.0))

Sender = Callable[[str, str, "bytes | None", "dict[str, str]", float], HttpAnswer]


class DeviceError(Exception):
    def __init__(self, code: str, message: str, status: int, retry_after: float | None = None):
        super().__init__(code)
        self.code, self.message, self.status, self.retry_after = code, message, status, retry_after


def default_send(method: str, url: str, body: bytes | None, headers: dict[str, str], timeout: float,
                 limit: int = ANSWER_MAX) -> HttpAnswer:
    """One HTTP request without an Origin header (the Pi is not a browser). At most ``limit`` bytes of the answer (and one, which
    says that it was longer) are read: only the list of the result codes (offer_client.py) is longer than ANSWER_MAX. Proxies are skipped for a loopback host (tests, a local relay)."""
    hdrs = {"Accept": "application/json", "User-Agent": "StadionUhr", **headers}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
    handlers = [urllib.request.ProxyHandler({})] if _loopback(urlsplit(url).hostname) else []
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as r:
            return HttpAnswer(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(limit + 1))
    except urllib.error.HTTPError as e:
        with contextlib.closing(e):
            return HttpAnswer(e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read(limit + 1))


def normalize_code(text: object) -> str | None:
    """A typed enrollment code as hockey-online looks it up (``normalizeEnrollCode``: upper case, whitespace as
    JavaScript's \\s and ``-`` removed, O as 0, I and L as 1), or None when it is malformed. Zero-width characters
    (a byte order mark, a soft hyphen, a zero-width space or joiner) are removed first."""
    if not isinstance(text, str) or len(text) > 64:
        return None
    code = CODE_DROP.sub("", ZERO_WIDTH.sub("", text).upper()).replace("O", "0").replace("I", "1").replace("L", "1")
    return code if CODE_RE.fullmatch(code) else None


def device_text(value: object, max_len: int) -> str | None:
    """A label or a venue name as hockey-online's ``deviceText``: NFC, whitespace runs as one space, trimmed, 1 to
    ``max_len`` characters, no control, format, unassigned, private-use or surrogate code point (Unicode category C)."""
    if not isinstance(value, str):
        return None
    text = JS_SPACE_RUN.sub(" ", unicodedata.normalize("NFC", value)).strip(" ")
    if not text or len(text) > max_len or any(unicodedata.category(ch).startswith("C") for ch in text):
        return None
    return text


def _venues(v: object) -> list[str] | None:
    """The venue names of the answer: an array of 1 to VENUES_MAX distinct names (hockey-online ``deviceVenues``)."""
    if not isinstance(v, list) or not 1 <= len(v) <= VENUES_MAX:
        return None
    out = [device_text(x, VENUE_MAX) for x in v]
    if any(x is None for x in out) or len(set(out)) != len(out):
        return None
    return out          # type: ignore[return-value]


def _not_sent(e: BaseException) -> bool:
    """True when the request surely never reached hockey-online: urllib wraps a failure of the connect or the send in
    URLError (DNS, refused, TLS handshake, no route); a timeout or a reset while waiting for the answer is raised as is,
    and then the request may have been processed."""
    return isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _error_of(r: HttpAnswer) -> str | None:
    """The ``error`` code of a hockey-online JSON answer, or None (no JSON, another shape: a proxy, a captive portal)."""
    if len(r.body) > ANSWER_MAX:
        return None
    try:
        data = json.loads(r.body)
    except ValueError:
        return None
    err = data.get("error") if isinstance(data, dict) else None
    return err if isinstance(err, str) and 0 < len(err) <= 40 else None


def _retry_after(r: HttpAnswer) -> float | None:
    with contextlib.suppress(TypeError, ValueError):
        v = float(r.headers.get("retry-after", ""))
        if 0 < v < 86400:
            return v
    return None


class HoDevice:
    def __init__(self, config, *, base: str | None = None, send: Sender = default_send,
                 mono: Callable[[], float] = time.monotonic, limits: tuple[tuple[int, float], ...] = ENROLL_LIMITS):
        self.config = config
        self.base = check_base(base or ho_base())
        self.send, self.mono, self.limits = send, mono, tuple(limits)
        self._lock = threading.Lock()            # one enroll or revoke at a time
        self._attempts: collections.deque[float] = collections.deque()

    # ---- the record (config section, secret) --------------------------------------------------------------------
    def record(self) -> dict | None:
        rec = self.config.get(SECTION)
        if not isinstance(rec, dict):
            return None
        if not (isinstance(rec.get("token"), str) and TOKEN_RE.fullmatch(rec["token"])
                and isinstance(rec.get("device_id"), str) and DEVICE_ID_RE.fullmatch(rec["device_id"])):
            return None
        return rec

    @property
    def enrolled(self) -> bool:
        return self.record() is not None

    def token(self) -> str | None:
        """The device token for the offer routes (#196). Never for a route answer or a log line."""
        rec = self.record()
        return rec["token"] if rec else None

    def credentials(self) -> tuple[str, str] | None:
        """``(base, token)`` for the offer routes (#196): the token and the base it was enrolled with (the configured one
        or an allowed https origin, ``_target``), or None when not enrolled or the stored base is not allowed. The caller
        sends the token to that base only and never logs it."""
        rec = self.record()
        base = self._target(rec) if rec else None
        return (base, rec["token"]) if rec and base else None

    def status(self) -> dict:
        rec = self.record()
        if rec is None:
            return {"enrolled": False, "label": None, "venue": [], "enrolled_at": None}
        venue = rec.get("venue")
        return {"enrolled": True, "label": rec.get("label") if isinstance(rec.get("label"), str) else None,
                "venue": [v for v in venue if isinstance(v, str)] if isinstance(venue, list) else [],
                "enrolled_at": rec.get("enrolled_at") if isinstance(rec.get("enrolled_at"), str) else None}

    # ---- enroll ---------------------------------------------------------------------------------------------------
    def _take_attempt(self) -> None:
        """The local limit of enroll attempts that reach hockey-online (guessing costs time on the Pi too)."""
        now = self.mono()
        longest = max(w for _, w in self.limits)
        while self._attempts and now - self._attempts[0] >= longest:
            self._attempts.popleft()
        for n, window in self.limits:
            inside = [t for t in self._attempts if now - t < window]
            if len(inside) >= n:
                raise DeviceError("rate_limited", "Zu viele Versuche. Bitte später noch einmal.", 429,
                                  max(1.0, math.ceil(window - (now - inside[0]))))
        self._attempts.append(now)

    def enroll(self, code: object) -> dict:
        normalized = normalize_code(code)
        if normalized is None:
            raise DeviceError("bad_code", "Der Anmeldecode hat 16 Zeichen (Buchstaben und Ziffern).", 422)
        with self._lock:
            if self.enrolled:
                raise DeviceError("already_enrolled", "Die Stadionuhr ist schon angemeldet. Erst abmelden.", 409)
            self._take_attempt()
            answer = self._post_enroll(json.dumps({"v": 1, "enrollCode": normalized}).encode())
            try:
                self.config.set(SECTION, {"device_id": answer["deviceId"], "token": answer["deviceToken"],
                                          "venue": answer["venue"], "label": answer["label"], "base": self.base,
                                          "enrolled_at": _now_iso()})
            except OSError as e:     # the code is used up at hockey-online: a new one is needed
                log.error("ho device enrolled but not saved (%s)", type(e).__name__)
                raise DeviceError("write_failed", "Angemeldet, aber nicht gespeichert (Speicherkarte). Neuen Code "
                                                  "beim Betreiber holen.", 500) from None
            log.info("ho device enrolled")
        return self.status()

    def _post_enroll(self, body: bytes) -> dict:
        try:
            r = self.send("POST", self.base + ENROLL_PATH, body, {}, TIMEOUT_S)
        except Exception as e:   # noqa: BLE001 - one answer per kind, no details of the request
            log.warning("ho device enroll: %s", type(e).__name__)
            if _not_sent(e):
                raise DeviceError("unreachable", "HockeyOnline ist nicht erreichbar. Netzwerk prüfen.", 503) from None
            raise DeviceError("maybe_used", "Keine Antwort von HockeyOnline. Code verbraucht? Neuen Code beim "
                                            "Betreiber anfordern.", 503) from None
        err = _error_of(r)
        if r.status == 201:
            return self._check_answer(r)
        if r.status == 404 and err == "offers-off":
            raise DeviceError("offers_off", "HockeyOnline nimmt gerade keine Geräte an.", 503)
        if r.status == 404 and err == "not-found":
            raise DeviceError("code_unknown", "Code unbekannt, schon benutzt oder abgelaufen. Neuen Code beim "
                                              "Betreiber holen.", 404)
        if r.status == 400 and err == "bad-code":
            raise DeviceError("bad_code", "Der Anmeldecode hat 16 Zeichen (Buchstaben und Ziffern).", 422)
        if r.status == 429:
            raise DeviceError("rate_limited", "Zu viele Versuche. Bitte später noch einmal.", 429, _retry_after(r))
        log.warning("ho device enroll refused: HTTP %s %s", r.status, err or "")
        raise DeviceError("unavailable", "HockeyOnline hat die Anmeldung abgelehnt. Später noch einmal.", 503)

    @staticmethod
    def _check_answer(r: HttpAnswer) -> dict:
        data = None
        if len(r.body) <= ANSWER_MAX:
            with contextlib.suppress(ValueError):
                data = json.loads(r.body)
        if not isinstance(data, dict):
            data = {}
        venue = _venues(data.get("venue"))
        label = device_text(data.get("label"), LABEL_MAX)
        ok = (isinstance(data.get("deviceId"), str) and DEVICE_ID_RE.fullmatch(data["deviceId"])
              and isinstance(data.get("deviceToken"), str) and TOKEN_RE.fullmatch(data["deviceToken"])
              and venue is not None and label is not None)
        if not ok:              # a 201 used the code up: it cannot be repeated
            log.warning("ho device enroll: unexpected answer")
            raise DeviceError("bad_answer", "HockeyOnline hat unerwartet geantwortet. Code verbraucht? Neuen Code beim "
                                            "Betreiber anfordern.", 502)
        return {"deviceId": data["deviceId"], "deviceToken": data["deviceToken"], "venue": venue, "label": label}

    # ---- revoke ---------------------------------------------------------------------------------------------------
    def _target(self, rec: dict) -> str | None:
        """Where the token may go: the base it was enrolled with, if that is the configured one or an allowed origin."""
        stored = rec.get("base")
        if stored is None or stored == self.base:
            return self.base
        return allowed_base(stored)

    def revoke(self, local_only: bool = False) -> dict:
        """"Gerät abmelden". Answers the status plus ``revoked`` ("server": hockey-online confirmed it, "already":
        hockey-online answered 401, the token was unknown or revoked there already, "local": dropped here only,
        None: was not enrolled)."""
        with self._lock:
            rec = self.record()
            if rec is None:
                self.config.delete(SECTION)          # a malformed leftover goes too
                return {**self.status(), "revoked": None}
            if local_only:
                self._drop("local")
                return {**self.status(), "revoked": "local"}
            base = self._target(rec)
            if base is None:
                raise DeviceError("base_not_allowed", "Die gespeicherte HockeyOnline-Adresse ist nicht erlaubt.", 503)
            try:
                r = self.send("DELETE", base + SELF_PATH, None, {"Authorization": f"Bearer {rec['token']}"},
                              TIMEOUT_S)
            except Exception as e:   # noqa: BLE001 - one answer, never the request (it carries the token)
                log.warning("ho device revoke: %s", type(e).__name__)
                raise DeviceError("unreachable", "HockeyOnline ist nicht erreichbar. Netzwerk prüfen.", 503) from None
            err = _error_of(r)
            if r.status == 204:
                self._drop("revoked")
                return {**self.status(), "revoked": "server"}
            if r.status == 401 and err == "unauthorized":   # final for the device (9.9): unknown or revoked already
                self._drop("already revoked at hockey-online")
                return {**self.status(), "revoked": "already"}
            if r.status == 404 and err == "offers-off":
                raise DeviceError("offers_off", "HockeyOnline nimmt gerade keine Geräte an.", 503)
            if r.status == 429:
                raise DeviceError("rate_limited", "Zu viele Versuche. Bitte später noch einmal.", 429,
                                  _retry_after(r))
            log.warning("ho device revoke refused: HTTP %s %s", r.status, err or "")
            raise DeviceError("unavailable", "HockeyOnline hat die Abmeldung abgelehnt. Später noch einmal.", 503)

    def _drop(self, why: str) -> None:
        try:
            self.config.delete(SECTION)
        except OSError as e:
            log.error("ho device token not removed (%s)", type(e).__name__)
            raise DeviceError("write_failed", "Nicht gespeichert (Speicherkarte).", 500) from None
        log.info("ho device token removed (%s)", why)
