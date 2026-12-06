"""HTTP API for update and Wi-Fi (admin page cards, banner for operators).

    GET  /api/system/update                operator   {available, current, latest, checked_at, error, error_text,
                                                       source, repo, game_on_board}; latest of a GitHub release also
                                                       has name, url, published_at, notes
    POST /api/system/update/check          admin      ask GitHub now, same answer shape
    POST /api/system/update/install        admin      start stadionuhr-update.service: PIN-unlocked admin session only
                                           session    (no API token), same origin; refused while the clock runs or a
                                                       game is on the board (409 clock_running / game_on_board)
    GET  /api/system/update/status         admin      {result, log, installing} of the last install
    POST /api/system/resume/dismiss        operator   hide the notice after an update ("Zustand wiederhergestellt")
    GET  /api/system/wifi                  admin      status: radio, SSID, signal, addresses
    GET  /api/system/wifi/networks         admin      scan list and saved networks
    POST /api/system/wifi/connect          admin      {ssid, password?, username?, hidden?, enterprise?, ca_cert?,
                                                       domain_suffix?, confirm?} or {ssid, use_saved: true, confirm?}
    POST /api/system/wifi/forget           admin      {name}
    POST /api/system/wifi/radio            admin      {on, confirm?}
    GET  /api/system/shutdown              operator   {allowed, state, game_on_board, clock_running}; ``allowed`` is true only
                                                       for the panel itself (trusted host) or the PIN-unlocked admin session
    POST /api/system/shutdown              panel or   {confirm: true, force?: true}: save the game, then power the Pi off
                                           admin      (polkit: org.freedesktop.login1.power-off only). Never a trainer, a
                                           session    paired remote without the PIN, an API token or another site; refused
                                                       409 clock_running / game_on_board unless ``force`` is true
    POST /api/system/restart               like        the same body, checks, refusals and save, then restart the Pi
                                           shutdown    (polkit: org.freedesktop.login1.reboot). A route of its own, not a
                                                       field of the shutdown: a server that does not know it answers 404
    GET  /api/system/line-test             admin      line test status {running, line, elapsed_s, remaining_s, sent, last_stop,
                                                       error, lines, blocked, period_s, offset_s, max_s}; counts as "the page
                                                       is still open" while a test runs (no poll for 12 s ends it)
    POST /api/system/line-test/start       admin,     {line: "xp" | "xd" | "both"}: pause the normal sending and send the
                                           same origin fixed telegrams every 2 s (XP score 12 : 10, XD a home penalty) (stadionuhr/linetest.py, #185);
                                                       409 game_on_board / clock_running / board_muted / tx_off / running,
                                                       409 no_line for a line that is not set up
    POST /api/system/line-test/stop        admin,     end the test, normal sending resumes (also after 5 minutes, a page left
                                           same origin or a game on the board)
    GET  /api/system/health                admin      {cpu_temp_c, throttled: {raw, now{}, since_boot{}}, load: [1, 5, 15],
                                                       memory: {total_mb, available_mb}, disk: {total_mb, free_mb},
                                                       uptime_s, clock_synced, idle_clock}; every field null when its source is
                                                       missing (clock_synced: true / false when timesyncd reports it, null
                                                       with no time source; idle_clock: the operator setting, bool)
                                                       and setup: {outdated, items: [{name kiosk|splash, installed, required,
                                                       outdated, command}]}, the kiosk and splash setup against the release
                                                       (stadionuhr/setupcheck.py, issue #168; parts not installed here are left out)

Switching the radio off, or joining another network, can cut off the client that asks. Unless ``confirm`` is true,
both answer 409 when the client is on Wi-Fi or cannot be placed (another subnet): ``client_via_wifi`` /
``client_unknown`` for the radio, ``connect_drops_client`` for a connect. A connect answers ``{"ok": true,
"warning": "server_cert_not_verified"}`` for WPA-Enterprise without CA and domain suffix.

Failures answer ``{"detail": "<code>", "message": "<German text>"}`` so the panel can translate the code.
Passwords are accepted in the request body only and never echoed.
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .auth import Auth
from .config import Config
from . import setupcheck
from .engine import Engine
from .health import Health
from .linetest import LineTestRefused
from .resume import Resume
from .updater import ERROR_TEXT, REFUSAL_TEXT, UpdateRefused, Updater
from .wifi import Wifi, WifiError, client_network


log = logging.getLogger(__name__)

POWEROFF_CMD = ["systemctl", "poweroff"]    # polkit allows exactly org.freedesktop.login1.power-off for the service user
REBOOT_CMD = ["systemctl", "reboot"]        # ... and exactly org.freedesktop.login1.reboot (issue #163)
POWEROFF_DELAY_S = 3.0                      # the answer and the panel's "shutting down" screen go out first
POWEROFF_TIMEOUT_S = 20
LOGSYNC_CMD = ["systemctl", "start", "stadionuhr-logsync.service"]   # polkit allows starting exactly this unit
LOGSYNC_TIMEOUT_S = 10

SHUTDOWN_TEXT = {
    "clock_running": "Die Spieluhr läuft. Zum Herunterfahren bestätigen.",
    "game_on_board": "Ein Spiel steht auf der Tafel. Zum Herunterfahren bestätigen.",
    "shutting_down": "Der Pi wird gerade heruntergefahren. Kein Update.",
    "update_running": "Ein Update läuft. Erst nach dem Update herunterfahren.",
    "not_confirmed": "Herunterfahren nicht bestätigt.",
    "not_allowed": "Herunterfahren ist nur am Bedienpanel selbst oder im PIN-geschützten Adminbereich erlaubt.",
}
RESTART_TEXT = {
    "clock_running": "Die Spieluhr läuft. Zum Neustart bestätigen.",
    "game_on_board": "Ein Spiel steht auf der Tafel. Zum Neustart bestätigen.",
    "shutting_down": "Der Pi startet gerade neu. Kein Update.",
    "update_running": "Ein Update läuft. Erst nach dem Update neu starten.",
    "not_confirmed": "Neustart nicht bestätigt.",
    "not_allowed": "Ein Neustart ist nur am Bedienpanel selbst oder im PIN-geschützten Adminbereich erlaubt.",
}
POWER_TEXT = {"poweroff": SHUTDOWN_TEXT, "restart": RESTART_TEXT}


def run_logsync() -> bool:
    """Write the RAM journal to the card now (the 2-minute timer would lose the last lines). Never blocks the shutdown:
    False on any failure, the caller goes on."""
    try:
        res = subprocess.run(LOGSYNC_CMD, capture_output=True, text=True, timeout=LOGSYNC_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("log sync before shutdown did not run: %s", e)
        return False
    if res.returncode != 0:
        log.warning("log sync before shutdown failed (%s): %s", res.returncode, (res.stderr or "").strip()[:200])
    return res.returncode == 0


def _run_power(cmd: list[str]) -> bool:
    """Ask logind (``systemctl poweroff`` or ``reboot``, no sudo). False when it did not start (missing systemctl, polkit)."""
    what = cmd[-1]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=POWEROFF_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        log.error("%s did not run: %s", what, e)
        return False
    if res.returncode != 0:
        log.error("%s refused (%s): %s", what, res.returncode, (res.stderr or "").strip()[:200])
    return res.returncode == 0


def run_poweroff() -> bool:
    return _run_power(POWEROFF_CMD)


def run_reboot() -> bool:
    return _run_power(REBOOT_CMD)


async def read_body(request: Request) -> dict:
    """The wifi bodies are read as plain dicts and validated in wifi.py. A pydantic 422 would echo the offending
    input, and with it the password, back to the client."""
    try:
        data = await request.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise _fail(400, "bad_request", "Ungültige Anfrage.")
    return data


WIFI_TEXT = {
    "bad_ssid": "Ungültiger Netzwerkname.",
    "bad_password": "Ungültiges Passwort (WLAN: 8 bis 63 Zeichen).",
    "bad_username": "Ungültiger Benutzername.",
    "nmcli_missing": "NetworkManager ist nicht installiert.",
    "nmcli_failed": "NetworkManager hat den Befehl abgelehnt.",
    "no_wifi_device": "Kein WLAN-Adapter gefunden.",
    "not_found": "Netzwerk nicht gefunden.",
    "not_saved": "Netzwerk ist nicht gespeichert.",
    "auth_failed": "Anmeldung fehlgeschlagen. Passwort oder Benutzername prüfen.",
    "connect_failed": "Verbindung fehlgeschlagen.",
    "timeout": "Zeitüberschreitung.",
    "bad_ca_cert": "Ungültiges CA-Zertifikat (\"system\" oder eine Datei unter /etc/ssl/certs/).",
    "bad_domain": "Ungültiger Domain-Name des Servers.",
    "client_via_wifi": "Dieses Gerät ist über WLAN verbunden. Zum Ausschalten bestätigen.",
    "client_unknown": "Es ist nicht erkennbar, wie dieses Gerät verbunden ist. Vielleicht über WLAN: zum Ausschalten "
                      "bestätigen.",
    "connect_drops_client": "Dieses Gerät ist vielleicht über WLAN verbunden. Der Netzwerkwechsel kann die Verbindung "
                            "trennen. Zum Fortfahren bestätigen.",
}


def _fail(status: int, code: str, text: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": text})


def create_system_router(engine: Engine, config: Config, auth: Auth, updater: Updater | None = None,
                         wifi: Wifi | None = None, health: Health | None = None,
                         resume: Resume | None = None, poweroff=None, reboot=None, setup=None) -> APIRouter:
    """``resume``: the server's resume marker (stadionuhr/resume.py); armed on the install request, it reads the
    update's status through this router's updater. ``poweroff``, ``reboot``: the functions that power the machine off and
    restart it (tests). ``setup``: the kiosk and splash setup check (stadionuhr/setupcheck.py; tests)."""
    updater = updater or Updater()
    if resume is not None:
        resume.updater = updater
    wifi = wifi or Wifi()
    health = health or Health(config.data_dir)
    setup = setup or (lambda: setupcheck.check(updater.repo, config.data_dir))   # kiosk and splash setup against the release (issue #168)
    router = APIRouter(prefix="/api/system")
    router.updater, router.wifi, router.health = updater, wifi, health   # for integration and tests
    op = [Depends(auth.require_operator)]
    admin = [Depends(auth.require_admin)]
    # Installing hands a version to root: only the PIN-unlocked admin area (the panel itself after the PIN, or a
    # browser with the admin session), never an API token, never a request from another site.
    admin_session = [Depends(auth.require_same_origin), Depends(auth.require_admin_session)]

    # state: idle | saving | powering_off | failed; action: what runs (or failed last), "poweroff" | "restart"
    power = {"state": "idle", "action": None, "lock": threading.Lock(), "thread": None}
    router.power = power
    do_power = {"poweroff": poweroff or (lambda: run_poweroff()), "restart": reboot or (lambda: run_reboot())}

    def may_shut_down(request: Request) -> bool:
        """The panel itself (a trusted host, the operator role) or the PIN-unlocked admin session. Not a trainer, not a
        paired remote without the PIN, not an API token."""
        ident = auth.resolve(request)
        if ident.token_id is not None or ident.role not in ("operator", "admin"):
            return False
        if ident.admin_sid is not None:
            return True
        host = request.client.host if request.client else None
        return host in auth.trusted_hosts and ident.device_id is None

    def shutdown_sequence(action: str) -> None:
        """Save everything, give the answer time to arrive, then power off or restart. Runs in its own thread."""
        try:
            engine.autosave(force=True)
            os.sync()                      # the journal fsyncs every line; this flushes whatever else is dirty
        except Exception:
            log.exception("save before shutdown failed")
        try:
            run_logsync()
        except Exception:
            log.exception("log sync before shutdown failed")
        power["state"] = "powering_off"
        engine.set_shutdown("powering_off", action)
        time.sleep(POWEROFF_DELAY_S)
        if not do_power[action]():
            power["state"] = "failed"
            engine.set_shutdown("failed", action)  # the panels' screens go away again and say why (explicit: a reconnect is not a failure)

    def wifi_call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except WifiError as e:
            raise _fail(e.status, e.code, WIFI_TEXT.get(e.code, e.code)) from e

    def update_view(snap: dict) -> dict:
        err = snap.get("error")
        return {**snap, "error_text": ERROR_TEXT.get(err, err) if err else None,
                "game_on_board": engine.game_blocks_update()}   # the update gate: a finished game does not block

    @router.get("/update", dependencies=op)
    def update_state():
        return update_view(updater.snapshot())

    @router.post("/update/check", dependencies=admin)
    def update_check():
        return update_view(updater.check())

    @router.post("/update/install", dependencies=admin_session, status_code=202)
    def update_install():
        if power["state"] in ("saving", "powering_off"):
            raise _fail(409, "shutting_down", POWER_TEXT[power["action"]]["shutting_down"])
        try:
            return updater.start_install(clock_running=engine.board.clock.running,
                                         game_on_board=engine.game_blocks_update(),
                                         prepare=resume.arm if resume is not None else None)
        except UpdateRefused as e:
            if e.code == "start_failed" and resume is not None:
                resume.disarm()
            raise _fail(409 if e.code != "start_failed" else 503, e.code, REFUSAL_TEXT[e.code]) from e

    @router.get("/update/status", dependencies=admin)
    def update_status(request: Request):
        st = updater.status()
        if st.get("installing"):
            auth.keep_admin_alive(request)     # a running install keeps the admin session (and so the progress view) alive
        return st

    @router.post("/resume/dismiss", dependencies=op)
    def resume_dismiss():
        engine.set_notice(None)
        return {"ok": True}

    @router.get("/shutdown", dependencies=op)
    def shutdown_state(request: Request):
        return {"allowed": may_shut_down(request), "state": power["state"],
                "game_on_board": engine.game_on_board(), "clock_running": bool(engine.board.clock.running)}

    async def power_request(request: Request, action: str) -> dict:
        """The one way to the power-off and the restart: the same role, confirm, game and update checks and the same save."""
        text = POWER_TEXT[action]
        ident = auth.resolve(request)
        if ident.role == "viewer":
            raise HTTPException(401, "operator required")
        if not may_shut_down(request):
            raise _fail(403, "not_allowed", text["not_allowed"])
        body = await read_body(request)
        if body.get("confirm") is not True:
            raise _fail(400, "not_confirmed", text["not_confirmed"])
        if body.get("force") is not True:
            for code, on in (("clock_running", engine.board.clock.running), ("game_on_board", engine.game_on_board())):
                if on:
                    raise _fail(409, code, text[code])
        update_busy = await run_in_threadpool(updater.install_running)   # systemctl: not on the event loop, not under the lock
        with power["lock"]:
            if power["state"] in ("saving", "powering_off"):           # a second tap: the first one is on its way
                return {"started": True, "state": power["state"], "action": power["action"]}
            if update_busy:                                            # never overridden by force
                raise _fail(409, "update_running", text["update_running"])
            power["action"], power["state"] = action, "saving"
            engine.set_shutdown("saving", action)
            t = threading.Thread(target=shutdown_sequence, args=(action,), name="shutdown", daemon=True)
            power["thread"] = t
            t.start()
        return {"started": True, "state": "saving", "action": action}

    @router.post("/shutdown", dependencies=[Depends(auth.require_same_origin)], status_code=202)
    async def shutdown(request: Request):
        return await power_request(request, "poweroff")

    @router.post("/restart", dependencies=[Depends(auth.require_same_origin)], status_code=202)
    async def restart(request: Request):
        return await power_request(request, "restart")

    @router.get("/line-test", dependencies=admin)
    def line_test_status():
        if engine.line_test.active:
            engine.line_test.touch()
        return engine.line_test.status()

    @router.post("/line-test/start", dependencies=[*admin, Depends(auth.require_same_origin)])
    async def line_test_start(request: Request):
        body = await read_body(request)
        try:
            return await run_in_threadpool(engine.line_test.start, str(body.get("line", "")))
        except LineTestRefused as e:
            raise _fail(e.status, e.code, str(e)) from e

    @router.post("/line-test/stop", dependencies=[*admin, Depends(auth.require_same_origin)])
    async def line_test_stop():
        return await run_in_threadpool(engine.line_test.stop)

    @router.get("/health", dependencies=admin)
    def health_state():
        wc = engine.wallclock
        return {**health.snapshot(), "clock_synced": wc.sync_state() if wc is not None else None,
                "idle_clock": engine.idle_clock, "setup": setup()}

    @router.get("/wifi", dependencies=admin)
    def wifi_status(request: Request):
        host = request.client.host if request.client else None
        return wifi_call(wifi.status, host)

    @router.get("/wifi/networks", dependencies=admin)
    def wifi_networks():
        return {"networks": wifi_call(wifi.scan), "saved": wifi_call(wifi.saved)}

    def client_host(request: Request) -> str | None:
        return request.client.host if request.client else None

    async def client_status(request: Request) -> dict | None:
        """Wi-Fi status with the client's network, or None for a client on this machine (no nmcli calls)."""
        host = client_host(request)
        if client_network(host, {}, {}) == "local":
            return None
        return await run_in_threadpool(wifi_call, wifi.status, host)

    @router.post("/wifi/connect", dependencies=admin)
    async def wifi_connect(request: Request):
        body = await read_body(request)
        if body.get("confirm") is not True:
            st = await client_status(request)
            if st and st["client_via_wifi"] and st["connected"]:
                raise _fail(409, "connect_drops_client", WIFI_TEXT["connect_drops_client"])
        if body.get("use_saved") is True:
            await run_in_threadpool(wifi_call, wifi.connect_saved, body.get("ssid"))
            return {"ok": True}
        out = await run_in_threadpool(wifi_call, wifi.connect, body.get("ssid"), body.get("password"),
                                      body.get("username"), body.get("hidden") is True, body.get("enterprise") is True,
                                      body.get("ca_cert"), body.get("domain_suffix"))
        return {"ok": True, **(out or {})}

    @router.post("/wifi/forget", dependencies=admin)
    async def wifi_forget(request: Request):
        body = await read_body(request)
        await run_in_threadpool(wifi_call, wifi.forget, body.get("name"))
        return {"ok": True}

    @router.post("/wifi/radio", dependencies=admin)
    async def wifi_radio(request: Request):
        body = await read_body(request)
        on, confirm = body.get("on"), body.get("confirm") is True
        if not isinstance(on, bool):
            raise _fail(400, "bad_request", "Feld \"on\" fehlt.")
        if not on and not confirm:
            st = await client_status(request)
            if st and st["client_via_wifi"]:
                code = "client_via_wifi" if st["client_network"] == "wifi" else "client_unknown"
                raise _fail(409, code, WIFI_TEXT[code])
        await run_in_threadpool(wifi_call, wifi.set_radio, on)
        return {"ok": True}

    return router
