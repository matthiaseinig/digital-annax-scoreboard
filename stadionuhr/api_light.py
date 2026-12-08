"""HTTP API of the light control (docs/LIGHTS.md, "API"). Same roles as the rest:

* operator: status, the live show's buttons, press, Licht aus, reconnect, and the config keys ``auto`` (Licht
  automatisch) and ``home_starts_left`` (the side flip);
* admin: discovery, test presses, the capture download (``GET /api/light/capture``), and every other config key
  (the Daslight PC, the role mapping, hold times, the overtime side, the goal light switches, per-preset enable, the
  scene buttons of the Licht page, the Shelly of the hall light);
* the hall light (a Shelly relay, lights/shelly.py): operator switches it (``POST /api/light/hall``, also a trainer phone
  while it may act, trainer.py), admin tests it.
  Its status comes with ``/api/light/status`` (``shelly``). The password is write-only: the config answer only says
  ``password_set``. While one is set, host and generation change only from the PIN-unlocked admin area (403
  ``shelly_needs_session`` for an API token: it must not point the relay, and the password, at another device); a new
  host drops the password unless the same request brings a new one, and always the webhook secret (a new webhook
  address is needed). Password, webhook secret and settings are written together.
* the Shelly's webhook (lights/hallhook.py): ``GET|POST /api/light/hall/hook/<secret>`` needs no login but counts only
  from the Shelly's stored IP with the secret, never with a forwarding header, rate limited; it makes a fresh read of
  the relay and the state push carries it (``hall_light``). Admin makes the URL (``POST /api/light/hall/webhook``,
  shown once; again: a new secret) and removes it (``DELETE``), both only from the PIN-unlocked admin area, never with
  an API token (like the secrets in a backup). ``GET /api/light/hall`` (operator) is the hall light's
  status alone, for the buttons outside the Licht page.

Failures answer ``{"detail": {"code": "<code>", "message": "<German text>"}}`` like api_sound.py. Every press runs on
the light worker (lights/service.py); a request waits for Daslight's confirmation at most a few seconds.
"""

from __future__ import annotations

import json
import socket
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    ValidationError,
)
from starlette.concurrency import run_in_threadpool

from .auth import Auth, Identity
from .lights import rules
from .lights.driver import valid_host
from .lights.hallhook import PATH as HOOK_PATH
from .lights.hallhook import host_ip
from .lights.service import LightError, LightService
from .lights.settings import ADMIN_KEYS
from .lights.shelly import (
    KEEP,
    ShellyError,
    clean_shelly,
    guard_move,
    normalise_host,
    valid_password,
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PcBody(Strict):
    host: str | None = Field(None, max_length=15)
    name: str | None = Field(None, max_length=32)


class TimesBody(Strict):
    # strict: a JSON number only ("9" and true are refused; StrictFloat takes an integer like 9)
    celebration_s: StrictFloat | None = Field(None, ge=rules.TIME_LIMITS["celebration_s"][0],
                                              le=rules.TIME_LIMITS["celebration_s"][1])
    goal_light_cap_s: StrictFloat | None = Field(None, ge=rules.TIME_LIMITS["goal_light_cap_s"][0],
                                                 le=rules.TIME_LIMITS["goal_light_cap_s"][1])


class MapEntry(Strict):
    uuid: str | None = Field(None, max_length=64)
    label: str = Field(min_length=1, max_length=80)


class SceneEntry(Strict):
    uuid: str | None = Field(None, max_length=64)
    label: str = Field(min_length=1, max_length=40)
    match: str | None = Field(None, max_length=80)


class EntranceEntry(Strict):
    song: str | None = Field(None, max_length=80, pattern=r"\S")      # never empty: a blank name would play nothing
    scene: str | None = Field(None, max_length=80, pattern=r"\S")
    hall_off: StrictBool | None = None


class ShellyBody(Strict):
    host: str | None = Field(None, max_length=253)           # "" clears; an IPv4 address or a host name, never a URL
    gen: StrictInt | None = Field(None, ge=1, le=2)
    channel: StrictInt | None = Field(None, ge=0, le=3)
    password: str | None = Field(None, max_length=64)        # write-only; "" clears


class ExpectedShowBody(Strict):
    game: str | None = Field(None, max_length=80)
    disco: str | None = Field(None, max_length=80)


class ConfigBody(Strict):
    auto: StrictBool | None = None
    home_starts_left: StrictBool | None = None
    ot_side: Literal["last", "switch"] | None = None
    home_celebration: StrictBool | None = None
    home_goal_light: StrictBool | None = None
    guest_goal_light: StrictBool | None = None
    pc: PcBody | None = None
    times: TimesBody | None = None
    mapping: dict[str, MapEntry | None] | None = Field(None, max_length=16)
    presets: dict[str, StrictBool] | None = Field(None, max_length=100)
    scenes: list[SceneEntry] | None = Field(None, max_length=12)
    entrance: EntranceEntry | None = None
    shelly: ShellyBody | None = None
    expected_show: ExpectedShowBody | None = None


class PressBody(Strict):
    uuid: str | None = Field(None, max_length=64)
    role: str | None = Field(None, max_length=32)
    on: bool | None = None          # None: toggle


class RoleBody(Strict):
    role: str = Field(max_length=32)


class HallBody(Strict):
    on: StrictBool


def _fail(code: str, message: str, status: int) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


MAX_CONFIG_BYTES = 64 * 1024


async def config_body(request: Request) -> ConfigBody:
    """The body of ``PUT /api/light/config``, validated here and not by FastAPI: its 422 would echo the refused value
    (``input``), and this body can carry the Shelly password. Same shape as FastAPI's answer (``detail`` a list of
    ``{type, loc, msg}``), never the input, the context or a link."""
    raw = await request.body()
    if len(raw) > MAX_CONFIG_BYTES:
        raise HTTPException(413, "body too large")
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise HTTPException(422, [{"type": "json_invalid", "loc": ["body"], "msg": "JSON decode error"}]) from None
    try:
        return ConfigBody.model_validate(data)
    except ValidationError as e:
        errors = [{"type": x["type"], "loc": ["body", *x["loc"]], "msg": x["msg"]}
                  for x in e.errors(include_url=False, include_context=False, include_input=False)]
        raise HTTPException(422, jsonable_encoder(errors)) from None


def install(app: FastAPI, lights: LightService, auth: Auth) -> None:
    async def run(op: str, **args):
        try:
            return await run_in_threadpool(lights.call, op, **args)
        except LightError as e:
            raise _fail(e.code, e.message, e.status) from e

    def config_view(settings: dict) -> dict:
        return {**settings, "shelly": {**settings["shelly"], "password_set": lights.shelly.has_password()},
                "hall_hook": {"set": lights.hall_hook.configured(), "live": lights.shelly.hook_live(),
                              "age_s": lights.shelly.hook_age()}}

    def hall_status() -> dict:
        # cached and read in this request's thread (shelly.py), never by the light worker; while webhooks arrive the
        # relay is not polled (shelly.HOOK_TTL_S)
        return {**lights.shelly.status(), "live": lights.shelly.hook_live()}

    @app.get("/api/light/status", dependencies=[Depends(auth.require_operator)])
    def status():
        return {**lights.status(), "shelly": hall_status()}

    @app.get("/api/light/hall", dependencies=[Depends(auth.require_music)])     # also a trainer phone (#29)
    def hall_get():
        """The hall light alone (the buttons of the start and Modus page poll it while no webhook arrives)."""
        return hall_status()

    @app.api_route(HOOK_PATH + "{secret}", methods=["GET", "POST"], status_code=202, include_in_schema=False)
    def hall_hook(secret: str, request: Request):
        """The Shelly's webhook: no login (a Shelly cannot send one), so the address, the secret and the rate limit
        decide (lights/hallhook.py). Never reads the body: the relay is read again in the background. A plain ``def``
        (thread pool): the config store's lock may wait behind a file write, never on the event loop."""
        verdict = lights.hall_hook.check(request.client.host if request.client else None, secret, request.headers)
        if verdict in ("ok", "late"):
            lights.hall_hook.accept(late=verdict == "late")     # also over the limit: the last state is always read
        if verdict in ("limited", "late"):
            raise _fail("hook_limited", "Zu viele Anfragen", 429)
        if verdict != "ok":
            raise _fail("hook_refused", "Nicht erlaubt", 403)
        return {"ok": True}

    @app.post("/api/light/hall/webhook", dependencies=[Depends(auth.require_admin_session)])
    def hall_webhook_new(request: Request):
        """A new webhook secret (the old URL stops working); the full URL to paste into the Shelly comes back once."""
        host = lights.settings.get()["shelly"]["host"]
        if not host:
            raise _fail("shelly_unconfigured", "Shelly nicht eingerichtet", 409)
        try:
            secret = lights.hall_hook.rotate()
        except OSError as e:
            raise _fail("write_failed", f"Einstellungen nicht gespeichert: {e}", 500) from e
        path = HOOK_PATH + secret
        # The URL is only shown to the PIN-session admin to paste into the Shelly; the server never requests it, so no
        # SSRF. Its host is this clock's own address (route to the Shelly), the request host only as a display fallback.
        return {"url": f"http://{own_address(host, request)}{path}",  # nosemgrep
                "path": path, "usable": host_ip(host) is not None}

    @app.delete("/api/light/hall/webhook", dependencies=[Depends(auth.require_admin_session)])
    def hall_webhook_clear():
        try:
            lights.hall_hook.clear()
        except OSError as e:
            raise _fail("write_failed", f"Einstellungen nicht gespeichert: {e}", 500) from e
        return {"ok": True}

    @app.post("/api/light/hall", dependencies=[Depends(auth.require_music)])    # also a trainer phone (#29)
    async def hall(body: HallBody):
        try:
            return await run_in_threadpool(lights.shelly.set, body.on)
        except ShellyError as e:
            raise _fail("shelly_" + e.code, e.message, e.status) from e

    @app.post("/api/light/hall/test", dependencies=[Depends(auth.require_admin)])
    async def hall_test():
        """Reads the relay now (reachable, login, generation and channel right); switches nothing."""
        st = await run_in_threadpool(lights.shelly.status, True)
        if not st["configured"]:
            raise _fail("shelly_unconfigured", "Shelly nicht eingerichtet", 409)
        return {**st, "ok": st["state"] in ("on", "off")}

    @app.get("/api/light/buttons", dependencies=[Depends(auth.require_operator)])
    def show_buttons():
        s = lights.status()
        return {"connection": s["connection"], "project": s["project"], "buttons": s["buttons"]}

    @app.post("/api/light/discover", dependencies=[Depends(auth.require_admin)])
    async def discover():
        return {"found": await run_in_threadpool(lights.discover)}

    @app.get("/api/light/capture", dependencies=[Depends(auth.require_admin)])
    def capture():
        """The capture download (issue #236): Daslight's last raw answers (discovery replies, the session's probe reply,
        show.json byte for byte) and the diagnosis, as a file to send on. Admin only; no secrets in it."""
        data = lights.capture()
        stamp = (data.get("created") or "").replace("-", "").replace(":", "").replace("T", "-").rstrip("Z")
        name = f"daslight-mitschnitt-{stamp or 'jetzt'}.json"
        return JSONResponse(data, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                           "Cache-Control": "no-store"})

    @app.post("/api/light/press", dependencies=[Depends(auth.require_operator)])
    async def press(body: PressBody):
        if (body.uuid is None) == (body.role is None):
            raise _fail("bad_request", "Entweder eine Schaltfläche oder eine Rolle angeben", 422)
        if body.role is not None:
            if body.role not in rules.ROLES:
                raise _fail("unknown_role", "Unbekannte Rolle", 422)
            return await run("role", role=body.role, on=body.on)
        return await run("press", uuid=body.uuid, on=body.on)

    @app.post("/api/light/test", dependencies=[Depends(auth.require_admin)])
    async def test_press(body: RoleBody):
        if body.role not in rules.ROLES:
            raise _fail("unknown_role", "Unbekannte Rolle", 422)
        return await run("role", role=body.role, test=True)

    @app.post("/api/light/off", dependencies=[Depends(auth.require_operator)])
    async def all_off():
        return await run("all_off")

    @app.post("/api/light/reconnect", dependencies=[Depends(auth.require_operator)])
    async def reconnect():
        return await run("reconnect")

    @app.get("/api/light/config", dependencies=[Depends(auth.require_operator)])
    def get_config():
        return {**config_view(lights.settings.get()), "roles": list(rules.ROLES), "default_labels": rules.DEFAULT_LABELS,
                "time_limits": rules.TIME_LIMITS, "light_presets": list(rules.LIGHT_PRESETS), "simulator": lights.simulator is not None}

    @app.put("/api/light/config", openapi_extra={"requestBody": {"required": True, "content": {
        "application/json": {"schema": {"type": "object", "description": "ConfigBody (api_light.py)"}}}}})
    def put_config(ident: Identity = Depends(auth.require_operator),  # noqa: B008 - FastAPI style
                   body: ConfigBody = Depends(config_body)):  # noqa: B008
        patch = body.model_dump(exclude_unset=True)
        nulls = sorted(k for k, v in patch.items() if v is None)
        if nulls:   # null is never "unset": it would wipe the key (or crash), so nothing is changed
            raise _fail("bad_value", f"Wert fehlt: {', '.join(nulls)}", 400)
        if set(patch) & ADMIN_KEYS and ident.role != "admin":
            raise HTTPException(401, "admin required")
        pc = patch.get("pc")
        if pc and pc.get("host") not in (None, "") and not valid_host(pc["host"]):
            raise _fail("bad_host", "Keine gültige IPv4-Adresse im lokalen Netz", 422)
        if pc and pc.get("host") == "":
            pc["host"] = None
        for role in patch.get("mapping") or {}:
            if role not in rules.ROLES:
                raise _fail("unknown_role", f"Unbekannte Rolle {role}", 422)
        if "entrance" in patch:
            patch["entrance"] = {k: v for k, v in patch["entrance"].items() if v is not None}
        password = None
        if "shelly" in patch:
            sh = {k: v for k, v in patch["shelly"].items() if v is not None}
            if sh.get("host") == "":
                sh["host"] = None
            elif "host" in sh:
                sh["host"] = normalise_host(sh["host"])     # 0x0a000001 is stored as 10.0.0.1
                if sh["host"] is None:
                    raise _fail("bad_host", "Keine gültige IPv4-Adresse im lokalen Netz oder kein gültiger Hostname "
                                            "(ohne http://, Port oder Pfad)", 422)
            if "password" in sh:
                password = sh.pop("password")
                if password != "" and not valid_password(password):
                    raise _fail("bad_password", "Passwort: 1 bis 64 druckbare ASCII-Zeichen (keine Umlaute)", 422)
            patch["shelly"] = sh
        if "expected_show" in patch:
            patch["expected_show"] = {k: v.strip() for k, v in patch["expected_show"].items() if v is not None and v.strip()}
        if "times" in patch:
            patch["times"] = {k: v for k, v in patch["times"].items() if v is not None}
        if "shelly" not in patch:
            before = lights.settings.get()
            after = write(patch)
        else:
            session = ident.token_id is None and ident.admin_sid is not None
            try:
                with lights.shelly.exclusive():     # check and write with no Shelly request (or other change) between
                    before = lights.settings.get()
                    move = guard_move(before["shelly"], clean_shelly({**before["shelly"], **patch["shelly"]}),
                                      lights.shelly.has_password(), session)
                    if move == "refuse":
                        raise _fail("shelly_needs_session", "Solange ein Shelly-Passwort gesetzt ist, Adresse und "
                                                            "Generation nur im Admin-Bereich mit PIN ändern", 403)
                    if move == "clear" and password is None:
                        password = ""               # the password belongs to the old relay
                    secret = KEEP if password is None else (password or None)
                    new_host = clean_shelly({**before["shelly"], **patch["shelly"]}).get("host")
                    try:
                        after = lights.shelly.commit(lambda: lights.settings.update(patch), secret,
                                                     drop_hook=before["shelly"].get("host") != new_host)
                    except OSError as e:
                        raise _fail("write_failed", f"Einstellungen nicht gespeichert: {e}", 500) from e
            except ShellyError as e:
                raise _fail("shelly_" + e.code, e.message, e.status) from e
        lights.settings_changed(before, after)
        return config_view(after)

    def own_address(shelly_host: str, request: Request) -> str:
        """``ip[:port]`` of this clock as the Shelly reaches it: the address the route to the Shelly leaves from (a UDP
        connect sends nothing), the port this request came in on. A Shelly set up by name: the request's own host."""
        server = request.scope.get("server") or (None, None)
        port = server[1] or request.url.port or 80
        ip = None
        target = host_ip(shelly_host)
        if target is not None:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.connect((target, 80))
                    ip = s.getsockname()[0]
            except OSError:
                ip = None
        ip = ip or request.url.hostname or "127.0.0.1"
        return ip if port == 80 else f"{ip}:{port}"

    def write(patch: dict) -> dict:
        try:
            return lights.settings.update(patch)
        except OSError as e:
            raise _fail("write_failed", f"Einstellungen nicht gespeichert: {e}", 500) from e
