"""Wi-Fi setup through NetworkManager (``nmcli``), for the admin page.

Rules: argument lists only, never a shell. SSID, user name and password are untrusted input, so they are
validated and passed as single arguments. Every call has a timeout. Passwords are never logged and never
returned (nmcli error text is mapped to a short code, it is not passed on). The polkit rule that lets the
service user manage NetworkManager is installed by deploy/install-units.sh.

Every call goes through an injectable runner ``run(args, timeout) -> Result``, so tests assert the exact
argument lists and never touch the real network.

Known limit (needs a test on a real Pi): the Wi-Fi password is one argument of a short ``nmcli connection add``
call, so a local user can see it in ``ps`` for that moment. nmcli's ``passwd-file``/``--ask`` paths could avoid that,
but how they store system-owned secrets has not been verified without NetworkManager here.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import re
import subprocess
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger("stadionuhr.wifi")

NMCLI = "nmcli"
QUICK_S = 8
SCAN_S = 25
CONNECT_WAIT_S = 30
CONNECT_S = 40
WIFI_TYPE = "802-11-wireless"


@dataclass
class Result:
    returncode: int
    stdout: str = ""
    stderr: str = ""


Runner = Callable[[list[str], float], Result]


class WifiError(Exception):
    """``code`` is the stable, translatable reason. ``status`` is the HTTP status the API answers with."""

    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


def default_run(args: list[str], timeout: float) -> Result:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False,
                           env={"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
    except subprocess.TimeoutExpired:
        return Result(124, "", "timeout")
    except FileNotFoundError:
        return Result(127, "", "not found")
    except OSError:
        return Result(126, "", "os error")
    return Result(p.returncode, p.stdout, p.stderr)


# ---- input validation -----------------------------------------------------------------------------
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")


def check_ssid(ssid: object) -> str:
    if not isinstance(ssid, str) or not ssid or _CONTROL.search(ssid) or len(ssid.encode("utf-8")) > 32:
        raise WifiError("bad_ssid")
    return ssid


def check_personal_password(pw: object) -> str:
    if not isinstance(pw, str) or _CONTROL.search(pw):
        raise WifiError("bad_password")
    if not (8 <= len(pw) <= 63 or _HEX64.match(pw)):   # WPA passphrase 8 to 63 characters or 64 hex digits
        raise WifiError("bad_password")
    return pw


CA_DIRS = ("/etc/ssl/certs/", "/usr/local/share/ca-certificates/", "/etc/stadionuhr/certs/")
_DOMAIN = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}[A-Za-z0-9])?)*$")
_CA_PATH = re.compile(r"^/[A-Za-z0-9._/-]+$")


def check_ca_cert(ca: object) -> str | None:
    """``None`` (not given), ``"system"`` (the system CA store) or an absolute path in one of ``CA_DIRS``."""
    if ca is None or ca == "":
        return None
    if ca == "system":
        return "system"
    if not isinstance(ca, str) or not _CA_PATH.match(ca) or "/../" in ca + "/" or "/./" in ca + "/" \
            or not ca.startswith(CA_DIRS):
        raise WifiError("bad_ca_cert")
    return ca


def check_domain(domain: object) -> str | None:
    if domain is None or domain == "":
        return None
    if not isinstance(domain, str) or not _DOMAIN.match(domain):
        raise WifiError("bad_domain")
    return domain


def check_enterprise(username: object, pw: object) -> tuple[str, str]:
    if not isinstance(username, str) or not username or len(username) > 128 or _CONTROL.search(username):
        raise WifiError("bad_username")
    if not isinstance(pw, str) or not pw or len(pw) > 128 or _CONTROL.search(pw):
        raise WifiError("bad_password")
    return username, pw


# ---- parsing ----------------------------------------------------------------------------------------
def split_terse(line: str) -> list[str]:
    """Split one ``nmcli -t`` line at unescaped colons; ``\\:`` and ``\\\\`` are unescaped."""
    out, cur, i = [], [], 0
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line):
            cur.append(line[i + 1])
            i += 2
            continue
        if c == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return out


def security_kind(sec: str) -> str:
    """open | personal | enterprise from the SECURITY column."""
    s = sec.strip()
    if not s or s == "--":
        return "open"
    if "802.1X" in s:
        return "enterprise"
    return "personal"


def _device_blocks(text: str) -> list[dict[str, list[str]]]:
    """``nmcli -t -f ... device show`` prints KEY:value lines, a new GENERAL.DEVICE starts a device."""
    devices: list[dict[str, list[str]]] = []
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key = re.sub(r"\[\d+\]$", "", key)
        if key == "GENERAL.DEVICE":
            devices.append({})
        if devices:
            devices[-1].setdefault(key, []).append(value.replace("\\:", ":"))
    return devices


class Wifi:
    def __init__(self, run: Runner = default_run):
        self.run = run

    def _nmcli(self, *args: str, timeout: float = QUICK_S) -> Result:
        return self.run([NMCLI, *args], timeout)

    def _must(self, *args: str, timeout: float = QUICK_S) -> str:
        res = self._nmcli(*args, timeout=timeout)
        if res.returncode == 127:
            raise WifiError("nmcli_missing", 503)
        if res.returncode == 124:
            raise WifiError("timeout", 504)
        if res.returncode != 0:
            raise WifiError("nmcli_failed", 502)
        return res.stdout

    # ---- status ----------------------------------------------------------
    def radio(self) -> bool:
        return self._must("radio", "wifi").strip() == "enabled"

    def wifi_device(self) -> str | None:
        for d in self._devices():
            if d.get("GENERAL.TYPE", [""])[0] == "wifi":
                return d["GENERAL.DEVICE"][0]
        return None

    def _devices(self) -> list[dict[str, list[str]]]:
        out = self._must("-t", "-f",
                         "GENERAL.DEVICE,GENERAL.TYPE,GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS,IP6.ADDRESS",
                         "device", "show")
        return _device_blocks(out)

    def status(self, client_ip: str | None = None) -> dict:
        """Radio, connection, SSID, signal, addresses. ``client_network``: where the asking client sits, one of
        ``local`` (this machine), ``wired``, ``wifi`` or ``unknown`` (another subnet, a router in between, an
        address that cannot be placed). ``client_via_wifi``: wifi or unknown, so switching the radio off or changing
        the network may cut the client off and needs a confirmation."""
        radio = self.radio()
        eth: list[str] = []
        wlan: list[str] = []
        nets: dict[str, list[str]] = {"wired": [], "wifi": []}
        devs: dict[str, str] = {}
        wlan_dev = None
        for d in self._devices():
            typ = d.get("GENERAL.TYPE", [""])[0]
            name = d["GENERAL.DEVICE"][0]
            addrs = [a for a in d.get("IP4.ADDRESS", []) if a]
            addrs6 = [a for a in d.get("IP6.ADDRESS", []) if a]
            if typ == "ethernet":
                eth += [a.split("/")[0] for a in addrs]
                nets["wired"] += addrs + addrs6
                devs[name] = "wired"
            elif typ == "wifi":
                wlan_dev = name
                wlan += addrs
                nets["wifi"] += addrs + addrs6
                devs[name] = "wifi"
        ssid, signal, security = None, None, None
        if radio and wlan_dev:
            out = self._must("-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                             "ifname", wlan_dev, "--rescan", "no")
            for line in out.splitlines():
                f = split_terse(line)
                if len(f) >= 4 and f[0] == "yes":
                    ssid, signal, security = f[1], int(f[2]) if f[2].isdigit() else None, f[3]
                    break
        return {
            "available": wlan_dev is not None,
            "radio": radio,
            "connected": ssid is not None,
            "ssid": ssid,
            "signal": signal,
            "security": security,
            "eth_ip": eth,
            "wlan_ip": [a.split("/")[0] for a in wlan],
            **_client_fields(client_network(client_ip, nets, devs)),
        }

    # ---- scan and saved networks ----------------------------------------
    def saved(self) -> list[dict]:
        out = self._must("-t", "-f", "NAME,UUID,TYPE", "connection", "show")
        res = []
        for line in out.splitlines():
            f = split_terse(line)
            if len(f) >= 3 and f[2] == WIFI_TYPE:
                res.append({"name": f[0], "uuid": f[1]})
        return res

    def scan(self) -> list[dict]:
        dev = self.wifi_device()
        if dev is None:
            raise WifiError("no_wifi_device", 404)
        base = ["-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", dev]
        res = self._nmcli(*base, "--rescan", "yes", timeout=SCAN_S)
        if res.returncode != 0:   # NetworkManager refuses a rescan right after another one: use the cache
            res = self._nmcli(*base, "--rescan", "no", timeout=QUICK_S)
        if res.returncode == 124:
            raise WifiError("timeout", 504)
        if res.returncode != 0:
            raise WifiError("nmcli_failed", 502)
        saved_names = {s["name"] for s in self.saved()}
        best: dict[str, dict] = {}
        for line in res.stdout.splitlines():
            f = split_terse(line)
            if len(f) < 4 or not f[1]:   # hidden networks have no name
                continue
            sig = int(f[2]) if f[2].isdigit() else 0
            net = {"ssid": f[1], "signal": sig, "security": f[3] or "--", "kind": security_kind(f[3]),
                   "in_use": f[0] == "yes", "saved": f[1] in saved_names}
            old = best.get(f[1])
            if old is None or (net["in_use"], sig) > (old["in_use"], old["signal"]):
                best[f[1]] = net
        return sorted(best.values(), key=lambda n: (not n["in_use"], -n["signal"], n["ssid"].lower()))

    # ---- connect, forget, radio -----------------------------------------
    def _uuids_named(self, name: str, saved: list[dict] | None = None) -> list[str]:
        return [s["uuid"] for s in (saved if saved is not None else self.saved()) if s["name"] == name]

    def _delete_uuids(self, uuids: list[str]) -> None:
        for u in uuids:
            self._nmcli("connection", "delete", "uuid", u)

    def _security_of(self, dev: str, ssid: str) -> str:
        """SECURITY column of the network from the scan cache ('' when not in range or hidden)."""
        res = self._nmcli("-t", "-f", "SSID,SECURITY", "device", "wifi", "list", "ifname", dev, "--rescan", "no")
        if res.returncode != 0:
            return ""
        for line in res.stdout.splitlines():
            f = split_terse(line)
            if len(f) >= 2 and f[0] == ssid:
                return f[1]
        return ""

    def connect(self, ssid: object, password: object = None, username: object = None, hidden: bool = False,
                enterprise: bool = False, ca_cert: object = None, domain_suffix: object = None) -> dict:
        """Join a network. Open: no password. Personal (WPA2/WPA3): password. Enterprise (PEAP/MSCHAPv2): user name
        and password, optionally the CA (``"system"`` or a certificate file) and the server's domain suffix.

        The new settings go into a temporary profile first. Only when it is up are older profiles of the same name
        deleted and the new one renamed to the SSID. On failure the temporary profile is deleted and the previously
        active profile is brought back: a typo in the password never costs the working network.
        Returns ``{"warning": code}`` or ``{}``."""
        ssid = check_ssid(ssid)
        warning = None
        if enterprise:
            user, pw = check_enterprise(username, password)
            ca, domain = check_ca_cert(ca_cert), check_domain(domain_suffix)
            if not (ca and domain):
                warning = "server_cert_not_verified"
        elif password:
            pw = check_personal_password(password)
        else:
            pw = None
        devices = self._devices()
        dev = next((d["GENERAL.DEVICE"][0] for d in devices if d.get("GENERAL.TYPE", [""])[0] == "wifi"), None)
        if dev is None:
            raise WifiError("no_wifi_device", 404)
        active = next((d.get("GENERAL.CONNECTION", [""])[0] for d in devices if d["GENERAL.DEVICE"][0] == dev), "")
        tmp = temp_name(ssid)
        saved = self.saved()
        prev_uuid = next(iter(self._uuids_named(active, saved)), None) if active else None
        self._delete_uuids(self._uuids_named(tmp, saved))   # left over from a crash
        args = ["connection", "add", "type", "wifi", "con-name", tmp, "ifname", dev, "ssid", ssid,
                "wifi.hidden", "yes" if hidden else "no"]
        if enterprise:
            args += ["wifi-sec.key-mgmt", "wpa-eap", "802-1x.eap", "peap", "802-1x.phase2-auth", "mschapv2",
                     "802-1x.identity", user, "802-1x.password", pw]
            if ca == "system":
                args += ["802-1x.system-ca-certs", "yes"]
            elif ca:
                args += ["802-1x.ca-cert", ca]
            if domain:
                args += ["802-1x.domain-suffix-match", domain]
        elif pw:
            sec = "" if hidden else self._security_of(dev, ssid)
            sae_only = "WPA3" in sec and "WPA2" not in sec and "WPA1" not in sec
            args += ["wifi-sec.key-mgmt", "sae" if sae_only else "wpa-psk", "wifi-sec.psk", pw]
        res = self._nmcli(*args, timeout=QUICK_S)
        if res.returncode == 0:
            res = self._nmcli("-w", str(CONNECT_WAIT_S), "connection", "up", "id", tmp, "ifname", dev,
                              timeout=CONNECT_S)
        if res.returncode != 0:
            code = _connect_error(res)
            log.warning("wifi connect to %r failed: %s", ssid, code)
            self._delete_uuids(self._uuids_named(tmp))   # never the old profile
            if prev_uuid:
                self._nmcli("-w", str(CONNECT_WAIT_S), "connection", "up", "uuid", prev_uuid, "ifname", dev,
                            timeout=CONNECT_S)
            raise WifiError(code, 504 if code == "timeout" else 502 if code == "nmcli_missing" else 400)
        saved = self.saved()
        new_uuids = self._uuids_named(tmp, saved)
        self._delete_uuids([u for u in self._uuids_named(ssid, saved) if u not in new_uuids])
        if new_uuids:
            self._nmcli("connection", "modify", "uuid", new_uuids[0], "connection.id", ssid)
        log.info("wifi connected to %r%s", ssid, f" ({warning})" if warning else "")
        return {"warning": warning} if warning else {}

    def connect_saved(self, name: object) -> None:
        """Join a saved network with its stored secrets (no password needed)."""
        if not isinstance(name, str) or not name or _CONTROL.search(name):
            raise WifiError("bad_ssid")
        dev = self.wifi_device()
        if dev is None:
            raise WifiError("no_wifi_device", 404)
        uuids = [s["uuid"] for s in self.saved() if s["name"] == name]
        if not uuids:
            raise WifiError("not_saved", 404)
        res = self._nmcli("-w", str(CONNECT_WAIT_S), "connection", "up", "uuid", uuids[0], "ifname", dev, timeout=CONNECT_S)
        if res.returncode != 0:
            code = _connect_error(res)
            log.warning("wifi connect to saved %r failed: %s", name, code)
            raise WifiError(code, 504 if code == "timeout" else 502 if code == "nmcli_missing" else 400)
        log.info("wifi connected to saved %r", name)

    def forget(self, name: object) -> None:
        if not isinstance(name, str) or not name or _CONTROL.search(name):
            raise WifiError("bad_ssid")
        uuids = [s["uuid"] for s in self.saved() if s["name"] == name]
        if not uuids:
            raise WifiError("not_saved", 404)
        for u in uuids:
            self._must("connection", "delete", "uuid", u)

    def set_radio(self, on: bool) -> None:
        self._must("radio", "wifi", "on" if on else "off")


def _connect_error(res: Result) -> str:
    err = (res.stderr or "").lower()
    if res.returncode == 124:
        return "timeout"
    if res.returncode == 127:
        return "nmcli_missing"
    if "no network with ssid" in err or ("not found" in err and "ssid" in err):
        return "not_found"
    if "secrets were required" in err or "802-1x" in err or "wrong password" in err or "authentication" in err:
        return "auth_failed"
    if "timeout" in err or "timed out" in err:
        return "timeout"
    return "connect_failed"


def temp_name(ssid: str) -> str:
    """Name of the temporary profile for a new connection: fixed per SSID, so a leftover from a crash is found."""
    return "stadionuhr-new-" + hashlib.sha256(ssid.encode("utf-8")).hexdigest()[:10]


def client_network(ip: str | None, nets: dict[str, list[str]], devs: dict[str, str]) -> str:
    """local | wired | wifi | unknown for a client address as the HTTP server sees it.

    Handles IPv4, IPv4-mapped IPv6 (``::ffff:a.b.c.d``), IPv6 and link-local IPv6 with a zone (``fe80::1%wlan0``:
    the zone names the interface). ``nets`` maps wired/wifi to the interfaces' CIDRs, ``devs`` interface -> kind."""
    if not ip:
        return "unknown"
    host, _, zone = ip.partition("%")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return "unknown"
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if addr.is_loopback:
        return "local"
    if zone:
        return devs.get(zone, "unknown")
    if addr.is_link_local and isinstance(addr, ipaddress.IPv6Address):
        return "unknown"   # fe80::/64 exists on every interface: without a zone it cannot be placed
    for kind in ("wifi", "wired"):
        for c in nets.get(kind, []):
            try:
                iface = ipaddress.ip_interface(c)
            except ValueError:
                continue
            if addr == iface.ip:
                return "local"
            if addr.version == iface.version and addr in iface.network:
                return kind
    return "unknown"


def _client_fields(net: str) -> dict:
    return {"client_network": net, "client_via_wifi": net in ("wifi", "unknown")}
