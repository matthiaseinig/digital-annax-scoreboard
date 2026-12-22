"""HTTP API of the soundboard (contract in docs/SOUND.md). Operator: play, stop, volume, read. Admin: the rest.
A trainer phone (issue #29, trainer.py): status, music stop, volume, the player (playlists, no USB), playlists (create; edit
and delete only its own), the library to pick from and upload into; never tiles, events or settings. MUSIK STOPP is gone (issue #372): 410.

Failures answer HTTP status with ``{"detail": {"code": "<code>", "message": "<German text>"}}`` like api_system.py
(plus ``usages`` for in_use).

The soundboard runs in its own process (sound/client.py); every route here is a thin request to it. Small bodies are
validated here (pydantic). Board JSON is never parsed in the server: the body is streamed with a hard byte cap (413
while reading) and handed over as raw bytes. Uploads are parsed here (size capped while reading, upload.py) and the
files are handed over as open file descriptors, so nothing is copied. Results come back as raw JSON and go straight
into the response.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi import Path as FastPath
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool

from .auth import Auth, Identity
from .config import TRAINER_MAX_PLAYLISTS, TRAINER_MAX_PLAYLISTS_TOTAL, TRAINER_OPERATOR_RESERVE
from .trainer import TRAINER_KINDS
from .sound.board import MAX_PLAYLIST_TILES, MAX_PLAYLISTS, MAX_SYNC_RECORD_BYTES
from .sound.errors import SoundError
from .upload import read_form

MAX_BOARD_BYTES = 2 * 1024 * 1024        # sound/board.py has the same cap (checked again in the sound process)
MAX_ZIP_BYTES = 300 * 1024 * 1024        # sound/library.py has the same cap

MAX_UPLOAD_BYTES = 256 * 1024 * 1024     # one request of loose files (each at most 50 MB, see library.py)
MAX_UPLOAD_FILES = 50
FORM_OVERHEAD = 64 * 1024                # multipart boundaries and part headers
COVER_MIME = {"jpg": "image/jpeg", "png": "image/png"}
MIME = {"mp3": "audio/mpeg", "ogg": "audio/ogg", "wav": "audio/wav", "m4a": "audio/mp4", "flac": "audio/flac"}
TOO_MANY_OWN = {"code": "too_many", "message": "Zu viele eigene Playlists."}
LOCK_REMOVED = {"code": "removed", "message": "MUSIK STOPP gibt es nicht mehr: Die Pause-Taste pausiert nur, der nächste "
                "Uhrstopp startet die Unterbrechungsmusik."}
NO_ROOM = {"code": "too_many", "message": "Kein Platz mehr für Trainer-Playlists: bitte am Panel aufräumen."}
UPLOAD_TIMEOUT_S = 300.0                 # the sound process checks and stores every file (50 MB each, SD card)
BOARD_TIMEOUT_S = 10.0
SETTINGS_TIMEOUT_S = 5.0
DEVICES_TIMEOUT_S = 6.0                  # pactl, 5 s timeout in the sound process
BT_TIMEOUT_S = 3.0                       # a Bluetooth action answers within 1.5 s (else "pending", sound/bluetooth.py)
BT_ADDR = r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlayBody(Strict):
    tile_id: str = Field(max_length=64)


class EventBody(Strict):
    event: str = Field(max_length=32)


class StopBody(Strict):
    layer: str = Field("all", pattern="^(music|effects|all)$")


class VolumeBody(Strict):
    master: float | None = Field(None, ge=0, le=1)
    music: float | None = Field(None, ge=0, le=1)
    # The mode the slider was moved in (the panel's state at that moment; "" = no mode, the start page). The master volume
    # is remembered under it, so a late request never lands in the memory of the mode that runs by then (modememory.py).
    mode: str | None = Field(None, pattern=r"^[A-Za-z0-9_]{0,64}$")


class DiscoBody(Strict):
    sound_ids: list[str] = Field(max_length=MAX_PLAYLIST_TILES)
    shuffle: bool | None = None
    repeat: bool | None = None


class PlaylistCreate(Strict):
    name: str = Field(min_length=1, max_length=60)


class PlaylistUpdate(Strict):
    name: str | None = Field(None, min_length=1, max_length=60)
    tile_ids: list[str] | None = Field(None, max_length=MAX_PLAYLIST_TILES)
    add_sound_ids: list[str] | None = Field(None, max_length=MAX_PLAYLIST_TILES)
    shuffle: bool | None = None
    repeat: bool | None = None


class UsbQueue(Strict):
    volume: str = Field(max_length=300)
    paths: list[Annotated[str, Field(max_length=8192)]] = Field(min_length=1, max_length=500)
    shuffle: bool = False
    repeat: bool = True

    @model_validator(mode="after")
    def _bounded(self):
        # The sound daemon drops any request frame over 1 MiB by restarting (daemon.py), so the whole queue is capped
        # here, before it reaches the process: a queue whose JSON form exceeds 256 KiB is refused with 422 (JSON, so
        # escaped control characters count at their escaped size). The per-path rules (NUL, UTF-8, 1024 bytes,
        # 255-byte names, answered 400) stay in library.py.
        if len(json.dumps(self.paths)) > 256 * 1024:
            raise ValueError("queue too large")
        return self


class PlayerPlay(Strict):
    playlist_id: str | None = Field(None, max_length=64)
    usb: UsbQueue | None = None
    tile_id: str | None = Field(None, max_length=64)        # with playlist_id: start this song of the list now (a tap on a row)
    sound_id: str | None = Field(None, min_length=1, max_length=64, pattern=r"^[0-9a-f]+$")   # alone: play this library song once, outside every playlist (the Musik search)

    @model_validator(mode="after")
    def _alone(self):
        if self.sound_id is not None and (self.playlist_id is not None or self.usb is not None or self.tile_id is not None):
            raise ValueError("sound_id stands alone")
        return self


class PlayerSkip(Strict):
    playlist_id: str | None = Field(None, max_length=64)    # only used when the player has no source yet


class EventSet(Strict):
    playlist_id: str | None = Field(max_length=64)
    auto: bool | None = None
    lead_id: str | None = Field(None, max_length=64)     # an effect tile played before the song; null clears it
    combo: str | None = Field(None, max_length=16)        # after | together
    gap_ms: int | None = Field(None, ge=0, le=2000)
    youth_playlist_id: str | None = Field(None, max_length=64)    # the list a youth game plays instead (issue #425); null clears it


class RestoreBody(Strict):
    name: str = Field(max_length=80)


class RenameBody(Strict):
    name: str = Field(min_length=1, max_length=200)


class PreviewBody(Strict):
    tile_id: str = Field(max_length=64)


class UsbImportBody(Strict):
    volume: str = Field(max_length=300)
    paths: list[str] = Field(max_length=500)


class SettingsBody(Strict):
    output_device: str | None = Field(None, max_length=200, pattern=r"^[A-Za-z0-9_./:@,=+-]*$")
    duck_level: float | None = Field(None, ge=0, le=1)
    stoppage_delay_s: float | None = Field(None, ge=0, le=30)


BtAddr = Annotated[str, FastPath(pattern=BT_ADDR)]


class BtPairing(Strict):
    on: bool = True


class BtConfirm(Strict):
    id: str = Field(min_length=1, max_length=32, pattern=r"^[0-9a-f]+$")
    accept: bool


def board_playlist_ids(sound: Any) -> set[str]:
    """The ids of every playlist the sound process offers now (the mode lists included). Raises SoundError."""
    return {p["id"] for p in sound.request("playlists").json() if isinstance(p, dict) and isinstance(p.get("id"), str)}


def create_sound_router(sound: Any, auth: Auth, on_volume: Any = None, mode_now: Any = None,
                        mode_known: Any = None) -> APIRouter:
    """``sound``: a SoundClient (the sound process) or a LocalSound (in-process, tests); see sound/client.py."""
    op = Depends(auth.require_operator)
    admin = Depends(auth.require_admin)
    music = Depends(auth.require_music)                 # operator, admin, or a trainer phone while it may act
    r = APIRouter(prefix="/api/sound")

    def trainer_refused(message: str) -> HTTPException:
        return HTTPException(403, detail={"code": "trainer_forbidden", "message": message})

    # Trainer ownership (config.py trainer_playlists) follows the board: an owned id that is no longer on it (an operator
    # deleted the list, a board restore or import dropped it) is forgotten, so it neither counts against the limits nor
    # shows in /api/session. ``own_mu`` serialises every check-and-change of ownership with the board read it relies on,
    # so a list a trainer just created is never forgotten by a reconcile that read the board a moment before.
    own_mu = threading.Lock()

    def reconcile_owned() -> set[str]:
        """Forget owned ids the board no longer has; returns the board's ids. Call with ``own_mu`` held."""
        try:
            ids = board_playlist_ids(sound)
        except SoundError as e:
            raise http_error(e) from e
        auth.config.forget_trainer_playlists(lambda pid: pid in ids)
        return ids

    def forget_owned(pid: str) -> None:
        auth.config.forget_trainer_playlists(lambda x: x != pid)

    def own_playlist_only(ident: Identity, pid: str) -> None:
        """A trainer edits and deletes only the playlists it created (config.py trainer_playlists), and never one an
        operator bound to a game event (goal song, period music ...): that list is game sound now, 409 ``in_use``. An
        owned id the board no longer has is forgotten here (404 ``not_found``)."""
        if not ident.trainer:
            return
        if pid not in auth.config.trainer_playlists(ident.device_id or ""):
            raise trainer_refused("Nur eigene Playlists lassen sich ändern.")
        mine = next((p for p in ask("playlists").json() if p.get("id") == pid), None)
        if mine is None:
            with own_mu:
                forget_owned(pid)
            raise HTTPException(404, detail={"code": "not_found", "message": "Playlist nicht gefunden."})
        if mine.get("bound"):
            raise HTTPException(409, detail={"code": "in_use", "message": "Diese Playlist gehört zu einem "
                                             "Spielereignis: nur am Panel ändern."})

    def http_error(e: SoundError) -> HTTPException:
        return HTTPException(e.status, detail={"code": e.code, "message": e.message, **e.extra})

    def ask(name: str, args: dict | None = None, blob: bytes = b"", fds: tuple | list = (),
            timeout: float | None = None):
        try:
            return sound.request(name, args, blob, fds, timeout)
        except SoundError as e:
            raise http_error(e) from e

    def call(name: str, args: dict | None = None, blob: bytes = b"", fds: tuple | list = (),
             timeout: float | None = None) -> Response:
        return Response(ask(name, args, blob, fds, timeout).raw, media_type="application/json")

    def drop_none(model: BaseModel) -> dict:
        return {k: v for k, v in model.model_dump().items() if v is not None}

    async def read_capped(request: Request, cap: int) -> bytes:
        """The body, refused with 413 as soon as it passes ``cap`` (Content-Length first, then counted while reading)."""
        length = request.headers.get("content-length")
        if length is not None and length.isdigit() and int(length) > cap:
            raise HTTPException(413, detail={"code": "too_large", "message": "Datei zu groß."})
        buf = bytearray()
        async for chunk in request.stream():
            buf += chunk
            if len(buf) > cap:
                raise HTTPException(413, detail={"code": "too_large", "message": "Datei zu groß."})
        return bytes(buf)

    # ---- operator ------------------------------------------------------------------------
    @r.get("/status", dependencies=[music])
    def status():
        return sound.snapshot()

    @r.post("/play", dependencies=[op])
    def play(body: PlayBody):
        return call("play", {"tile_id": body.tile_id})

    @r.post("/play_event", dependencies=[op])
    def play_event(body: EventBody):
        return call("play_event", {"event": body.event})

    @r.post("/stop")
    def stop(body: StopBody | None = None, ident: Identity = music):
        layer = (body or StopBody()).layer
        if ident.trainer and layer != "music":
            raise trainer_refused("Das Trainer-Handy stoppt nur die Musik.")
        return call("stop", {"layer": layer})

    # MUSIK STOPP / MUSIK START are gone (issue #372, owner 2026-12-13): the Pause key only pauses. The two routes stay so an
    # old client learns why (410 ``removed``) instead of a bare 404; they change nothing (no lock, the music plays on).
    @r.post("/lock", dependencies=[op])
    def lock():
        raise HTTPException(410, detail=LOCK_REMOVED)

    @r.post("/unlock", dependencies=[op])
    def unlock():
        raise HTTPException(410, detail=LOCK_REMOVED)

    @r.post("/volume")
    def volume(body: VolumeBody, ident: Identity = music):
        if body.mode and mode_known is not None and not mode_known(body.mode):
            raise HTTPException(422, f"unknown mode {body.mode}")        # only Eisdisco kinds and existing presets
        if ident.trainer and body.mode and body.mode not in TRAINER_KINDS:
            raise trainer_refused("Nur Training, Freier Lauf oder Eiskunstlauf.")
        key = (body.mode or None) if body.mode is not None else (mode_now() if mode_now is not None else None)
        out = call("volume", {k: v for k, v in drop_none(body).items() if k != "mode"})    # the mode is read before the call
        if on_volume is not None and body.master is not None:
            on_volume(body.master, key)      # that mode remembers its master volume (stadionuhr/modememory.py)
        return out

    # Eisdisco (the page of the same name): its own playlist, edited and played by the operator. The playlist edit
    # touches only the Eisdisco playlist and its tiles; uploads, USB import and the rest of the board stay admin only.
    @r.get("/disco", dependencies=[op])
    def get_disco():
        return call("disco")

    @r.put("/disco", dependencies=[op])
    def put_disco(body: DiscoBody):
        return call("put_disco", drop_none(body))

    @r.post("/disco/play", dependencies=[op])
    def disco_play():
        return call("disco_play")

    @r.post("/disco/pause", dependencies=[op])
    def disco_pause():
        return call("disco_pause")

    @r.post("/disco/next", dependencies=[op])
    def disco_next():
        return call("disco_next")

    # Playlists (docs/SOUND.md "Playlists"): every operator may create, rename, edit and delete any playlist; every
    # write keeps the previous board in <data>/backups (restore: admin). Event bindings: the game settings page.
    @r.get("/playlists", dependencies=[music])
    def playlists():
        return call("playlists")

    # A trainer's own playlists (issue #29) stay editable while a game runs: they touch no game event (a trainer may not
    # delete a list an operator bound to one) and play nothing.
    ungated = Depends(auth.require_music_ungated)

    def trainer_create_check(ident: Identity) -> None:
        """Room for one more list of this trainer phone (``own_mu`` held), else 409 ``too_many``. Stale ownership is
        dropped first; then at most TRAINER_MAX_PLAYLISTS per phone, TRAINER_MAX_PLAYLISTS_TOTAL for all trainer phones
        together, and never fewer than TRAINER_OPERATOR_RESERVE free board slots left for the operators afterwards."""
        ids = reconcile_owned()
        if len(auth.config.trainer_playlists(ident.device_id or "")) >= TRAINER_MAX_PLAYLISTS:
            raise HTTPException(409, detail=TOO_MANY_OWN)
        if auth.config.trainer_playlists_total() >= TRAINER_MAX_PLAYLISTS_TOTAL:
            raise HTTPException(409, detail=NO_ROOM)
        if MAX_PLAYLISTS - (len(ids) + 1) < TRAINER_OPERATOR_RESERVE:     # the mode lists count too (conservative)
            raise HTTPException(409, detail=NO_ROOM)

    @r.post("/playlists")
    def playlist_create(body: PlaylistCreate, ident: Identity = ungated):
        if not ident.trainer:
            return call("playlist_create", {"name": body.name})
        with own_mu:
            trainer_create_check(ident)
            res = ask("playlist_create", {"name": body.name})
            pid = res.json().get("id")
            if not isinstance(pid, str) or not auth.config.own_playlist(ident.device_id or "", pid):
                if isinstance(pid, str):
                    ask("playlist_delete", {"id": pid})      # never an unowned list left behind by a trainer
                raise HTTPException(409, detail=TOO_MANY_OWN)
        return Response(res.raw, media_type="application/json")

    @r.post("/playlists/{pid}/clone")
    def playlist_clone(pid: str, ident: Identity = ungated):
        """Issue #447: a copy of a list, made by the sound process in one board write. Same rights as creating one."""
        pid = pid[:64]
        if not ident.trainer:
            return call("playlist_clone", {"id": pid})
        with own_mu:
            trainer_create_check(ident)
            res = ask("playlist_clone", {"id": pid})
            new = res.json().get("id")
            if not isinstance(new, str) or not auth.config.own_playlist(ident.device_id or "", new):
                if isinstance(new, str):
                    ask("playlist_delete", {"id": new})      # never an unowned list left behind by a trainer
                raise HTTPException(409, detail=TOO_MANY_OWN)
        return Response(res.raw, media_type="application/json")

    @r.put("/playlists/{pid}")
    def playlist_update(pid: str, body: PlaylistUpdate, ident: Identity = ungated):
        own_playlist_only(ident, pid[:64])
        return call("playlist_update", {"id": pid[:64], **drop_none(body)})

    @r.delete("/playlists/{pid}")
    def playlist_delete(pid: str, ident: Identity = ungated):
        pid = pid[:64]
        own_playlist_only(ident, pid)                  # own, and not bound to a game event (same rule as PUT)
        try:
            out = call("playlist_delete", {"id": pid})
        except HTTPException as e:
            if e.status_code == 404:                   # already gone: nobody owns it any more
                with own_mu:
                    forget_owned(pid)
            raise
        with own_mu:
            forget_owned(pid)                          # whoever deleted it (a trainer or an operator)
        return out

    @r.put("/events/{event}", dependencies=[op])
    def event_set(event: str, body: EventSet):
        args = {"event": event[:32], "playlist_id": body.playlist_id, "auto": body.auto, "combo": body.combo, "gap_ms": body.gap_ms}
        if "lead_id" in body.model_fields_set:
            args["lead_id"] = body.lead_id
        if "youth_playlist_id" in body.model_fields_set:
            args["youth_playlist_id"] = body.youth_playlist_id
        return call("event_set", args)

    # The music player (Musik tab, Eisdisco page): a playlist or a USB stick queue. Pause is always allowed and only pauses
    # (issue #372).
    @r.post("/player/play")
    def player_play(body: PlayerPlay | None = None, ident: Identity = music):
        if ident.trainer and body is not None and body.usb is not None:
            raise trainer_refused("USB-Sticks nur am Panel.")
        args = drop_none(body) if body else {}
        if body and body.usb:
            args["usb"] = body.usb.model_dump()
        return call("player_play", args)

    @r.post("/player/pause", dependencies=[music])
    def player_pause():
        return call("player_pause")

    @r.post("/player/next", dependencies=[music])
    def player_next(body: PlayerSkip | None = None):
        return call("player_next", drop_none(body) if body else {})

    @r.post("/player/prev", dependencies=[music])
    def player_prev(body: PlayerSkip | None = None):
        return call("player_prev", drop_none(body) if body else {})

    @r.get("/external", dependencies=[op])
    def external():
        return call("external")

    @r.post("/external/{action}", dependencies=[op])
    def external_control(action: str):
        return call("external_control", {"action": action[:16]})

    # Bluetooth (docs/SOUND.md "Bluetooth"): operators pair, connect, disconnect and remove (the panel asks before a
    # removal; owner: removal allowed from the display). Names and addresses only here, never in the public snapshot.
    @r.get("/bluetooth", dependencies=[op])
    def bluetooth():
        return call("bluetooth", timeout=BT_TIMEOUT_S)

    @r.post("/bluetooth/pairing", dependencies=[op])
    def bluetooth_pairing(body: BtPairing | None = None):
        return call("bluetooth_pairing", {"on": True if body is None else body.on}, timeout=BT_TIMEOUT_S)

    @r.post("/bluetooth/confirm", dependencies=[op])
    def bluetooth_confirm(body: BtConfirm):
        return call("bluetooth_confirm", {"id": body.id, "accept": body.accept}, timeout=BT_TIMEOUT_S)

    @r.post("/bluetooth/devices/{address}/connect", dependencies=[op])
    def bluetooth_connect(address: BtAddr):
        return call("bluetooth_connect", {"address": address.upper()}, timeout=BT_TIMEOUT_S)

    @r.post("/bluetooth/devices/{address}/disconnect", dependencies=[op])
    def bluetooth_disconnect(address: BtAddr):
        return call("bluetooth_disconnect", {"address": address.upper()}, timeout=BT_TIMEOUT_S)

    @r.delete("/bluetooth/devices/{address}", dependencies=[op])
    def bluetooth_remove(address: BtAddr):
        return call("bluetooth_remove", {"address": address.upper()}, timeout=BT_TIMEOUT_S)

    # One-time notices for the admin Sound page (an old board bound a game event to the Eisdisco list; cleared)
    @r.get("/notices", dependencies=[admin])
    def notices():
        return call("notices")

    @r.post("/notices/dismiss", dependencies=[admin])
    def notices_dismiss():
        return call("notices_dismiss")

    @r.get("/backups", dependencies=[admin])
    def backups():
        return call("backups")

    @r.post("/backups/restore", dependencies=[admin])
    def backup_restore(body: RestoreBody):
        out = call("backup_restore", {"name": body.name}, timeout=BOARD_TIMEOUT_S)
        after_board_replaced()
        return out

    def after_board_replaced() -> None:
        """A whole board came in (restore, PUT, import): trainer ownership of lists it does not have is dropped. A failed
        read is not an error of the restore; the next trainer create and /api/session reconcile again."""
        with own_mu:
            try:
                reconcile_owned()
            except HTTPException:
                pass

    @r.get("/board", dependencies=[op])
    def get_board():
        return call("board")

    @r.get("/library", dependencies=[music])
    def library():
        return call("library")

    @r.get("/library/{sound_id}/file", dependencies=[op])
    def library_file(sound_id: str):
        info = ask("library_file", {"id": sound_id}).json()
        root = Path(sound.library_root).resolve()
        p = Path(info["path"]).resolve()
        if p.parent != root or not p.is_file():            # the sound process names a file; only the library is served
            raise HTTPException(404, detail={"code": "not_found", "message": "Sound nicht gefunden."})
        return FileResponse(p, media_type=MIME.get(info["ext"], "application/octet-stream"))

    @r.get("/library/{sound_id}/cover", dependencies=[music])
    def library_cover(sound_id: str, request: Request):
        info = ask("library_cover", {"id": sound_id}).json()
        root = Path(sound.library_root).resolve()
        p = Path(info["path"]).resolve()
        if p.parent != root or not p.is_file():            # only a file of the library is served
            raise HTTPException(404, detail={"code": "not_found", "message": "Kein Titelbild."})
        headers = {"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"}
        if info.get("v"):                                   # the version names the picture: a re-derived cover has a new one
            headers["ETag"] = f'"{info["v"]}"'
            seen = {x.strip().removeprefix("W/") for x in request.headers.get("if-none-match", "").split(",")}
            if headers["ETag"] in seen:
                return Response(status_code=304, headers=headers)
        return FileResponse(p, media_type=COVER_MIME.get(info["ext"], "application/octet-stream"), headers=headers)

    # ---- admin: library ---------------------------------------------------------------------
    # Uploads: no File() parameter, so FastAPI reads no body before the role dependency has run (upload.py).
    @r.post("/library/upload", dependencies=[music])
    async def upload(request: Request):
        form = await read_form(request, MAX_UPLOAD_BYTES, MAX_UPLOAD_FILES)
        try:
            files = [f for f in form.getlist("files") if not isinstance(f, str)]
            if not files:
                raise HTTPException(422, detail={"code": "no_files", "message": "Keine Dateien."})
            # fileno() moves a small in-memory upload to a temp file; the sound process reads the same open file
            fds = await run_in_threadpool(lambda: [f.file.fileno() for f in files])
            names = [f.filename or "sound" for f in files]
            return await run_in_threadpool(call, "upload", {"names": names}, b"", fds, UPLOAD_TIMEOUT_S)
        finally:
            await form.close()

    @r.post("/library/zip", dependencies=[op])
    async def upload_zip(request: Request):
        form = await read_form(request, MAX_ZIP_BYTES + FORM_OVERHEAD, 1)
        try:
            f = form.get("file")
            if f is None or isinstance(f, str):
                raise HTTPException(422, detail={"code": "no_files", "message": "Keine Datei."})
            fd = await run_in_threadpool(f.file.fileno)
            return await run_in_threadpool(call, "upload_zip", {"name": f.filename or "sounds.zip"}, b"", [fd],
                                           UPLOAD_TIMEOUT_S)
        finally:
            await form.close()

    # Super admin API (docs/API.md): play a library sound directly. Sounds play through tiles (fade, bed, layer), so
    # this plays the first tile that uses the sound, music tiles first; 409 no_tile when none does.
    @r.post("/library/{sound_id}/play", dependencies=[op])
    def library_play(sound_id: str):
        tiles = [t for t in ask("board").json().get("tiles", []) if t.get("sound_id") == sound_id[:64]]
        if not tiles:
            raise HTTPException(409, detail={"code": "no_tile", "message": "Kein Feld spielt diesen Sound. Erst einer "
                                                                           "Playlist oder einem Feld zuordnen."})
        tiles.sort(key=lambda t: t.get("kind") == "effect")
        return call("play", {"tile_id": tiles[0]["id"]})

    @r.patch("/library/{sound_id}", dependencies=[op])
    def rename(sound_id: str, body: RenameBody):
        return call("rename", {"id": sound_id, "name": body.name})

    @r.delete("/library/{sound_id}", dependencies=[admin])
    def delete(sound_id: str):
        return call("delete", {"id": sound_id})

    @r.get("/usb", dependencies=[op])
    def usb():
        return call("usb")

    @r.get("/usb/files", dependencies=[op])
    def usb_files(volume: str):
        return call("usb_files", {"volume": volume})

    @r.post("/usb/import", dependencies=[op])
    def usb_import(body: UsbImportBody):
        return call("usb_import", {"volume": body.volume, "paths": body.paths}, timeout=UPLOAD_TIMEOUT_S)

    # ---- admin: board, settings -------------------------------------------------------------------
    @r.put("/board", dependencies=[admin])
    async def put_board(request: Request):
        raw = await read_capped(request, MAX_BOARD_BYTES)
        out = await run_in_threadpool(call, "put_board", None, raw, (), BOARD_TIMEOUT_S)
        await run_in_threadpool(after_board_replaced)
        return out

    @r.get("/sync-record", dependencies=[admin])
    def get_sync_record():
        return call("sync_record")

    @r.put("/sync-record", dependencies=[admin])
    async def put_sync_record(request: Request):
        raw = await read_capped(request, MAX_SYNC_RECORD_BYTES)
        return await run_in_threadpool(call, "put_sync_record", None, raw, (), BOARD_TIMEOUT_S)

    @r.post("/board/import", dependencies=[admin])
    async def import_board(request: Request):
        raw = await read_capped(request, MAX_BOARD_BYTES + 4096)
        out = await run_in_threadpool(call, "import_board", None, raw, (), BOARD_TIMEOUT_S)
        await run_in_threadpool(after_board_replaced)
        return out

    @r.get("/settings", dependencies=[admin])
    def get_settings():
        return call("settings")

    @r.put("/settings", dependencies=[admin])
    def put_settings(body: SettingsBody):
        return call("put_settings", drop_none(body), timeout=SETTINGS_TIMEOUT_S)

    @r.get("/devices", dependencies=[admin])
    def devices():
        return call("devices", timeout=DEVICES_TIMEOUT_S)

    @r.post("/test_tone", dependencies=[op])
    def test_tone():
        return call("test_tone")

    # Vorhören über den Pi (tile editor): admin, refused while the game clock runs, half level, stoppable
    @r.post("/preview", dependencies=[admin])
    def preview(body: PreviewBody):
        return call("preview", {"tile_id": body.tile_id})

    @r.post("/preview/stop", dependencies=[admin])
    def preview_stop():
        return call("preview_stop")

    return r


def install(app: FastAPI, sound: Any, auth: Auth, on_volume: Any = None, mode_now: Any = None, mode_known: Any = None) -> None:
    """The router; called by create_app with a SoundClient or LocalSound. ``on_volume(master, mode)`` is told every master
    volume set; ``mode_now()`` is the running mode (None while none runs) for a request that names no mode."""
    app.include_router(create_sound_router(sound, auth, on_volume, mode_now, mode_known))
