"""Keep the Pi's IPv4 address: the Shelly webhook must always reach it.

The admin pins the current DHCP lease ("Diese Adresse behalten") or enters an address; "back to DHCP" undoes it. The
change goes through the root helper ``deploy/netpin-helper`` (sudo, fixed argument positions, never a shell), which
validates again, saves the old settings and starts a systemd timer that restores them after ``ROLLBACK_S`` unless the
change is confirmed. Another device confirms by reaching the server at the new address with a one-time token
(``confirm``), so a mistake never locks the owner out: without that request the old settings come back by themselves,
also after an app crash or a power cut (the helper's boot unit). A confirm from the Pi itself (loopback, or a peer
address that is one of its own) never counts, and the gateway must answer first: the touch panel reaches its own
server whatever the network does, so only a second device proves the new setting works.

``Simulated`` stands in for the helper in ``serve --mock`` and on macOS: same interface and timing, nothing on the
system changes.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import re
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger("stadionuhr.netpin")

HELPER = "/usr/local/lib/stadionuhr/netpin-helper"
ROLLBACK_S = 90
HELPER_TIMEOUT_S = 60
PROBE_TIMEOUT_S = 3              # ping waits 1 s for the answer; the ARP entry is read right after
STUCK_GRACE_S = 30               # after the deadline: the helper's timer is restoring (it holds the helper's lock)
PRIVATE = (ipaddress.IPv4Network("10.0.0.0/8"), ipaddress.IPv4Network("172.16.0.0/12"),
           ipaddress.IPv4Network("192.168.0.0/16"))
_IPV4 = re.compile(r"^(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){3}$")
_IFACE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,14}$")
_NONCE = re.compile(r"^[0-9a-f]{32}$")
MAX_DNS = 3


class NetError(Exception):
    """``code`` is the stable, translatable reason; ``status`` the HTTP status."""

    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


@dataclass(frozen=True)
class Static:
    address: str
    prefix: int
    gateway: str
    dns: tuple[str, ...]


# ---- validation (the helper checks the same again; tests/test_netpin_helper.py keeps both in step) ----------------
def _ipv4(value: object, code: str) -> ipaddress.IPv4Address:
    if not isinstance(value, str) or not _IPV4.fullmatch(value):
        raise NetError(code)
    try:
        return ipaddress.IPv4Address(value)
    except ValueError:
        raise NetError(code) from None


def check_static(address: object, prefix: object, gateway: object, dns: object) -> Static:
    """IPv4 in 10/8, 172.16/12 or 192.168/16 (not the network or broadcast address), prefix 8 to 30, gateway inside
    the subnet, one to three DNS servers (IPv4 unicast, may be public)."""
    addr = _ipv4(address, "bad_address")
    if isinstance(prefix, bool) or not isinstance(prefix, (int, str)) or \
            (isinstance(prefix, str) and not re.fullmatch(r"^[0-9]{1,2}$", prefix)):
        raise NetError("bad_prefix")
    p = int(prefix)
    if not 8 <= p <= 30:
        raise NetError("bad_prefix")
    if not any(addr in n for n in PRIVATE):
        raise NetError("not_private")
    net = ipaddress.IPv4Network(f"{addr}/{p}", strict=False)
    if addr in (net.network_address, net.broadcast_address):
        raise NetError("bad_address")
    gw = _ipv4(gateway, "bad_gateway")
    if gw not in net or gw in (net.network_address, net.broadcast_address):
        raise NetError("gateway_outside")
    if gw == addr:
        raise NetError("bad_gateway")
    if isinstance(dns, str):
        dns = [dns]
    if not isinstance(dns, (list, tuple)) or not 1 <= len(dns) <= MAX_DNS:
        raise NetError("bad_dns")
    servers = []
    for s in dns:
        d = _ipv4(s, "bad_dns")
        if d.is_loopback or d.is_multicast or d.is_unspecified or d.is_link_local or d.is_reserved \
                or d == ipaddress.IPv4Address("255.255.255.255"):
            raise NetError("bad_dns")
        servers.append(str(d))
    return Static(str(addr), p, str(gw), tuple(servers))


def check_iface(name: object) -> str:
    if not isinstance(name, str) or not _IFACE.fullmatch(name):
        raise NetError("no_connection", 409)
    return name


# ---- backends -------------------------------------------------------------------------------------------------------
Runner = Callable[[list[str], float], "tuple[int, str]"]


def default_run(args: list[str], timeout: float) -> tuple[int, str]:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False, shell=False,
                           env={"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
    except subprocess.TimeoutExpired:
        return 124, ""
    except OSError:
        return 127, ""
    return p.returncode, p.stdout


HELPER_ERRORS = {"pending": 409, "not_pending": 410, "no_connection": 409, "nmcli_failed": 502,
                 "activate_failed": 502, "restore_failed": 502, "timer_failed": 503, "lock_failed": 503,
                 "unsupported_current_settings": 409, "bad_backup": 502}
FINAL = ("expired", "failed", "confirmed", "reverted", "reset")
WAITING = ("applying", "applied", "stuck")
_REACHABLE = re.compile(r"\bREACHABLE\b")


def _ip(value: object) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """An address as the peer or the local end of a connection reports it; IPv4-mapped IPv6 as IPv4."""
    if not isinstance(value, str):
        return None
    try:
        a = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return None
    return a.ipv4_mapped if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped else a


class Helper:
    """The root helper through ``sudo -n``: argument lists with fixed positions, never a shell."""
    simulated = False

    def __init__(self, run: Runner = default_run, helper: str = HELPER, sudo: str = "sudo"):
        self.run, self.helper, self.sudo = run, helper, sudo

    def _call(self, *args: str) -> dict:
        rc, out = self.run([self.sudo, "-n", self.helper, *args], HELPER_TIMEOUT_S)
        try:
            data = json.loads(out.strip().splitlines()[-1]) if out.strip() else None
        except ValueError:
            data = None
        if rc == 0 and isinstance(data, dict) and "error" not in data:
            return data
        code = data.get("error") if isinstance(data, dict) and isinstance(data.get("error"), str) else None
        if code is None:      # sudo refused (no sudoers line), helper missing, timeout: nothing from the helper
            raise NetError("helper_missing" if rc in (1, 127) else "helper_failed", 503)
        raise NetError(code, HELPER_ERRORS.get(code, 400 if rc == 2 else 502))

    def status(self) -> dict:
        return self._call("status")

    def apply(self, iface: str, cfg: Static, seconds: int) -> dict:
        return self._call("apply", iface, f"{cfg.address}/{cfg.prefix}", cfg.gateway, ",".join(cfg.dns), str(seconds))

    def dhcp(self, iface: str, seconds: int) -> dict:
        return self._call("dhcp", iface, str(seconds))

    def confirm(self, nonce: str) -> dict:
        return self._call("confirm", nonce)

    def rollback(self, nonce: str) -> dict:
        return self._call("rollback", nonce)

    def reset(self) -> dict:
        return self._call("reset")

    def probe(self, gateway: str) -> bool:
        """Does the gateway answer? One ping as the app user (no sudo); a router that filters ICMP still answered ARP
        when the kernel's entry is REACHABLE right after (an older STALE entry proves nothing)."""
        try:
            gw = str(_ipv4(gateway, "bad_gateway"))
        except NetError:
            return False
        rc, _ = self.run(["ping", "-n", "-q", "-c", "1", "-W", "1", gw], PROBE_TIMEOUT_S)
        if rc == 0:
            return True
        rc, out = self.run(["ip", "-4", "neigh", "show", gw], PROBE_TIMEOUT_S)
        return rc == 0 and bool(_REACHABLE.search(out or ""))


class Simulated:
    """The helper's behaviour in memory (``serve --mock``, macOS): the timer is the clock, nothing else changes."""
    simulated = True

    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock = clock
        self._lock = threading.Lock()
        self.cfg = {"interface": "eth0", "type": "ethernet", "connection": "Wired connection 1", "method": "auto",
                    "address": "192.168.178.42", "prefix": 24, "gateway": "192.168.178.1", "dns": ["192.168.178.1"]}
        self.backup: dict | None = None

    def _expire(self) -> None:
        if self.backup and self.clock() >= self.backup["deadline"]:
            self.cfg, self.backup = self.backup["cfg"], None

    def status(self) -> dict:
        with self._lock:
            self._expire()
            b = self.backup
            pending = {k: b[k] for k in ("nonce", "kind", "address", "deadline")} if b else None
            return {**self.cfg, "dns": list(self.cfg["dns"]), "pending": pending}

    def _change(self, kind: str, iface: str, seconds: int, new: dict, address: str | None) -> dict:
        with self._lock:
            self._expire()
            if self.backup:
                raise NetError("pending", 409)
            if iface != self.cfg["interface"]:
                raise NetError("no_connection", 409)
            nonce = secrets.token_hex(16)
            self.backup = {"nonce": nonce, "kind": kind, "address": address, "deadline": self.clock() + seconds,
                           "cfg": dict(self.cfg)}
            self.cfg = {**self.cfg, **new}
            return {"nonce": nonce}

    def apply(self, iface: str, cfg: Static, seconds: int) -> dict:
        return self._change("static", iface, seconds, {"method": "manual", "address": cfg.address, "prefix": cfg.prefix,
                                                       "gateway": cfg.gateway, "dns": list(cfg.dns)}, cfg.address)

    def dhcp(self, iface: str, seconds: int) -> dict:
        return self._change("dhcp", iface, seconds, {"method": "auto"}, None)

    def confirm(self, nonce: str) -> dict:
        with self._lock:
            self._expire()
            if not self.backup or self.backup["nonce"] != nonce:
                raise NetError("not_pending", 410)
            self.backup = None
            return {"confirmed": True}

    def rollback(self, nonce: str) -> dict:
        with self._lock:
            if not self.backup or self.backup["nonce"] != nonce:
                return {"rolled_back": False}
            self.cfg, self.backup = self.backup["cfg"], None
            return {"rolled_back": True}

    def reset(self) -> dict:
        with self._lock:
            self.cfg, self.backup = {**self.cfg, "method": "auto"}, None
            return {"reset": True, "up": True}

    def probe(self, gateway: str) -> bool:
        return True


# ---- the service ----------------------------------------------------------------------------------------------------
@dataclass
class Pending:
    token: str
    kind: str                       # static | dhcp
    address: str | None             # the new address (static); None for DHCP (unknown in advance)
    deadline: float
    state: str = "applying"         # applying | applied | stuck | failed | confirmed | expired | reverted | reset
    nonce: str | None = None
    error: str | None = None
    meta: dict = field(default_factory=dict)
    id: str = field(default_factory=lambda: secrets.token_hex(4))   # not a secret: the panel matches its change


class NetPin:
    """One change at a time. ``start_*`` validates and reserves the change; the returned job runs the helper (the API
    runs it after the answer is sent: the address change may cut this very connection)."""

    def __init__(self, backend: Helper | Simulated, rollback_s: int = ROLLBACK_S,
                 clock: Callable[[], float] = time.time):
        self.backend, self.rollback_s, self.clock = backend, rollback_s, clock
        self._lock = threading.Lock()
        self.pending: Pending | None = None
        self.last: dict | None = None                       # the latest finished change (status ``last``)
        self._confirmed: tuple[str, dict] | None = None     # token and answer: a second confirm is confirmed again

    @classmethod
    def simulated(cls, **kw) -> "NetPin":
        clock = kw.pop("clock", time.time)
        return cls(Simulated(clock), clock=clock, **kw)

    @classmethod
    def for_platform(cls) -> "NetPin":
        return cls(Helper()) if sys.platform.startswith("linux") else cls.simulated()

    @property
    def is_simulated(self) -> bool:
        return bool(getattr(self.backend, "simulated", False))

    # ---- status ----
    def _view(self, sys_pending: dict | None) -> dict | None:
        p = self.pending
        if p is not None:
            return {"id": p.id, "kind": p.kind, "address": p.address, "state": p.state, "error": p.error,
                    "deadline": p.deadline, "remaining_s": round(max(0.0, p.deadline - self.clock()), 1)}
        if sys_pending:          # a change this process does not know (the app restarted inside the window)
            deadline = sys_pending.get("deadline") if isinstance(sys_pending.get("deadline"), (int, float)) else 0
            state = "stuck" if self.clock() >= deadline + STUCK_GRACE_S else "applied"
            return {"id": None, "kind": sys_pending.get("kind"), "address": sys_pending.get("address"),
                    "state": state, "error": None, "deadline": deadline,
                    "remaining_s": round(max(0.0, deadline - self.clock()), 1)}
        return None

    def status(self) -> dict:
        try:
            st = self.backend.status()
            st["available"], st["error"] = True, None
        except NetError as e:
            st = {"interface": None, "available": False, "error": e.code, "pending": None}
        sys_pending = st.get("pending")
        with self._lock:
            p = self.pending
            if p is not None and p.state in ("applied", "stuck") and self.clock() >= p.deadline:
                if sys_pending and sys_pending.get("nonce") == p.nonce:   # the helper has not restored (yet)
                    if p.state == "applied" and self.clock() >= p.deadline + STUCK_GRACE_S:
                        p.state = "stuck"
                        log.warning("network: the change to %s was not confirmed and the old settings did not come "
                                    "back", p.address or "DHCP")
                else:
                    p.state = "expired"
                    log.warning("network: the change to %s was not confirmed in time and is rolled back",
                                p.address or "DHCP")
            st["pending"] = self._view(sys_pending)
            if p is not None and p.state in FINAL:
                self.last, self.pending = st["pending"], None      # reported once, then kept only as ``last``
            st["last"] = self.last
        st["simulated"] = self.is_simulated
        st["rollback_s"] = self.rollback_s
        return st

    # ---- change ----
    def _reserve(self, kind: str, address: str | None, meta: dict | None = None) -> tuple[Pending, str]:
        st = self.backend.status()
        if st.get("pending"):
            raise NetError("pending", 409)
        iface = check_iface(st.get("interface"))
        with self._lock:
            if self.pending is not None and (self.pending.state == "stuck" or self.pending.state in WAITING
                                             and self.clock() < self.pending.deadline):
                raise NetError("pending", 409)
            p = Pending(token=secrets.token_urlsafe(16), kind=kind, address=address,
                        deadline=self.clock() + self.rollback_s, meta={"before": st, **(meta or {})})
            self.pending, self._confirmed = p, None
        return p, iface

    def current_static(self) -> Static:
        """"Diese Adresse behalten": the address, prefix, gateway and DNS the interface has now."""
        st = self.backend.status()
        if not st.get("interface") or not st.get("address"):
            raise NetError("no_connection", 409)
        return check_static(st.get("address"), st.get("prefix"), st.get("gateway"), st.get("dns") or [st.get("gateway")])

    def start_static(self, cfg: Static) -> tuple[Pending, Callable[[], None]]:
        p, iface = self._reserve("static", cfg.address, {"gateway": cfg.gateway})
        log.warning("network: static address %s/%d, gateway %s, DNS %s requested (rollback in %d s unless confirmed)",
                    cfg.address, cfg.prefix, cfg.gateway, ",".join(cfg.dns), self.rollback_s)
        return p, lambda: self._run(p, lambda: self.backend.apply(iface, cfg, self.rollback_s))

    def start_dhcp(self) -> tuple[Pending, Callable[[], None]]:
        p, iface = self._reserve("dhcp", None)
        log.warning("network: back to DHCP requested (rollback in %d s unless confirmed)", self.rollback_s)
        return p, lambda: self._run(p, lambda: self.backend.dhcp(iface, self.rollback_s))

    def _run(self, p: Pending, call: Callable[[], dict]) -> None:
        try:
            out = call()
        except NetError as e:
            with self._lock:
                p.state, p.error = "failed", e.code
            log.warning("network: the change failed (%s); the old settings stay", e.code)
            return
        nonce = out.get("nonce")
        with self._lock:
            if p.state != "applying":           # "Zurück zu DHCP" came first
                return
            if isinstance(nonce, str) and _NONCE.fullmatch(nonce):
                p.state, p.nonce = "applied", nonce
            else:
                p.state, p.error = "failed", "helper_failed"

    # ---- confirm and revert ----
    def knows_token(self, token: object) -> bool:
        """True for the token of the pending change or of the change just kept (constant-time compare). The confirm
        route lets such a request past its rate limit, so devices flooding wrong tokens never block the real phone."""
        if not isinstance(token, str):
            return False
        with self._lock:
            known = [t for t in ((self.pending.token if self.pending else None),
                                 (self._confirmed[0] if self._confirmed else None)) if t]
        return any(hmac.compare_digest(t.encode(), token.encode()) for t in known)

    def confirm(self, token: object, arrival_host: str | None, peer_host: str | None) -> dict:
        """Keep the change. ``arrival_host``: the local address the request came in on; ``peer_host``: the address
        it came from. Only another device counts (never loopback or one of the Pi's own addresses), a static change
        only when the request reached the new address, and only while the gateway answers. Runs fully under the lock:
        concurrent confirms reach the helper once, and a second confirm of a kept change is confirmed again."""
        with self._lock:
            if isinstance(token, str) and self._confirmed is not None \
                    and hmac.compare_digest(self._confirmed[0].encode(), token.encode()):
                return dict(self._confirmed[1])
            p = self.pending
            if p is None or not isinstance(token, str) or not hmac.compare_digest(p.token.encode(), token.encode()):
                raise NetError("not_pending", 404)
            if p.state == "applying":
                raise NetError("not_applied", 409)
            if p.state == "failed":                     # the real reason, not "too late"
                raise NetError(p.error or "helper_failed", 410)
            if p.state == "expired":
                raise NetError("expired", 410)
            if p.state != "applied":
                raise NetError("not_pending", 410)
            if self.clock() >= p.deadline:
                raise NetError("expired", 410)
            if not self.is_simulated:
                self._check_device(p, arrival_host, peer_host)
            try:
                self.backend.confirm(p.nonce)
            except NetError as e:
                if e.code == "not_pending":
                    p.state = "expired"
                    raise NetError("expired", 410) from None
                raise
            p.state = "confirmed"
            out = {"confirmed": True, "kind": p.kind, "address": p.address}
            self._confirmed = (p.token, out)
        log.warning("network: %s confirmed and kept", f"static address {p.address}" if p.kind == "static" else "DHCP")
        return dict(out)

    def _check_device(self, p: Pending, arrival_host: str | None, peer_host: str | None) -> None:
        """Raise unless the confirm comes from another device, on the new address (static), and the gateway
        answers. Called under the lock."""
        now = self.backend.status()
        before = p.meta.get("before") or {}
        own = {_ip(x) for x in (arrival_host, p.address, before.get("address"), now.get("address"))} - {None}
        peer = _ip(peer_host)
        if peer is None or peer.is_loopback or peer.is_unspecified or peer in own:
            raise NetError("self_confirm", 403)
        if p.kind == "static" and _ip(arrival_host) != _ip(p.address):
            raise NetError("wrong_address", 409)
        gateway = p.meta.get("gateway") if p.kind == "static" else now.get("gateway")
        if not gateway or not self.backend.probe(gateway):
            log.warning("network: confirm refused, the gateway %s does not answer", gateway or "(none)")
            raise NetError("gateway_unreachable", 409)

    def _waiting_nonce(self) -> tuple[str | None, dict]:
        """Called under the lock."""
        st = self.backend.status()
        sys_pending = st.get("pending") or {}
        nonce = (self.pending.nonce if self.pending and self.pending.state in WAITING else None) \
            or sys_pending.get("nonce")
        return nonce, sys_pending

    def revert(self) -> dict:
        """"Rückgängig": restore the old settings now (before the deadline, or when a change is stuck). A backup the
        helper cannot restore ends on DHCP (``fallback``). Runs under the lock of confirm and takes the state from
        the helper's answer: nothing rolled back (a confirm won) leaves a confirmed change confirmed."""
        with self._lock:
            nonce, _ = self._waiting_nonce()
            if not isinstance(nonce, str) or not _NONCE.fullmatch(nonce):
                raise NetError("not_pending", 410)
            out = self.backend.rollback(nonce)
            fallback = out.get("fallback") == "dhcp"
            rolled_back = bool(out.get("rolled_back"))
            if (rolled_back or fallback) and self.pending is not None and self.pending.nonce == nonce:
                self.pending.state = "reverted"
                self.pending.error = "bad_backup" if fallback else None
        if rolled_back or fallback:
            log.warning("network: the pending change was reverted from the admin area%s",
                        " (the old settings were unreadable: DHCP)" if fallback else "")
        else:
            log.warning("network: revert from the admin area changed nothing (the change was already confirmed)")
        return {"rolled_back": rolled_back, **({"fallback": "dhcp"} if fallback else {})}

    def reset(self) -> dict:
        """"Zurück zu DHCP" while a change waits or is stuck: DHCP at once, the pending state is cleared. Runs under
        the lock of confirm; the state follows the helper's answer."""
        with self._lock:
            _, sys_pending = self._waiting_nonce()
            waiting = self.pending is not None and self.pending.state in WAITING
            if not sys_pending and not waiting:
                raise NetError("not_pending", 410)
            out = self.backend.reset()
            done = bool(out.get("reset"))
            if done and self.pending is not None and self.pending.state in WAITING:
                self.pending.state = "reset"
        if done:
            log.warning("network: back to DHCP at once from the admin area (a change was pending or stuck)")
        return {"reset": done, "up": bool(out.get("up"))}

    def pending_view(self, p: Pending, port: int | None, hostname: str | None) -> dict:
        """The answer to a change request: the token and where the panel must send it."""
        suffix = f":{port}" if port and port != 80 else ""
        urls = []
        if not self.is_simulated:
            if p.kind == "static" and p.address:
                urls.append(f"http://{p.address}{suffix}")
            else:                   # the new lease is unknown in advance: the name, and the old lease (often kept)
                old = (p.meta.get("before") or {}).get("address")
                urls += [f"http://{hostname}.local{suffix}"] if hostname else []
                urls += [f"http://{old}{suffix}"] if isinstance(old, str) and _IPV4.fullmatch(old) else []
        return {"id": p.id, "token": p.token, "kind": p.kind, "address": p.address, "deadline": p.deadline,
                "rollback_s": self.rollback_s, "confirm_urls": urls, "same_origin": p.kind == "dhcp" or self.is_simulated}
