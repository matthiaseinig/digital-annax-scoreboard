"""HTTP API for the signal assistant and own commands (DESIGN-PANEL.md section 8).

``create_lab_router(engine, data_dir, require_admin)`` returns an APIRouter whose every route depends on
``require_admin``. The recorder and the command store are exposed as ``router.recorder`` and
``router.commands`` for integration. Lab events ``{"type": "lab", ...}`` are published through
``engine._publish`` so they reach the websocket like every other engine event.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from .commands import CommandStore
from .recorder import BadRequest, Conflict, NotFound, Recorder, build_readme
from .testmode import TestModeActive
from .upload import read_form

PHOTO_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_PHOTO_BYTES = 8 * 1024 * 1024

class NewSession(BaseModel):
    plan_id: str                 # a plan id, or "blank" for a new device (then device is required)
    line: str | None = None
    device: str | None = None
    baud: int | None = None


class Observation(BaseModel):
    choice: str | None = None
    text: str = ""


class CustomStep(BaseModel):
    title: str
    instruction: str = ""


class RenameStep(BaseModel):
    title: str
    instruction: str | None = None


class CommandBody(BaseModel):
    id: str | None = None
    name: str
    line: str = "xp"
    frames: list[str]
    spacing_ms: int = 50
    function: str | None = None


class FromStep(BaseModel):
    sid: str
    step: str
    name: str


def _http(e: Exception) -> HTTPException:
    if isinstance(e, NotFound):
        return HTTPException(404, str(e.args[0]) if e.args else "not found")
    if isinstance(e, Conflict):
        return HTTPException(409, str(e))
    if isinstance(e, TestModeActive):    # test mode (issue #223): only the test page sends
        return HTTPException(409, {"code": e.code, "message": str(e)})
    if isinstance(e, PermissionError):
        return HTTPException(409, str(e))
    if isinstance(e, (BadRequest, KeyError, ValueError)):
        return HTTPException(400, str(e.args[0]) if isinstance(e, KeyError) else str(e))
    raise e


def create_lab_router(engine: Any, data_dir: str | Path, require_admin: Callable[..., Any]) -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_admin)])
    recorder = Recorder(data_dir, engine, publish=getattr(engine, "_publish", None))
    commands = CommandStore(data_dir, engine)
    router.recorder = recorder  # type: ignore[attr-defined]
    router.commands = commands  # type: ignore[attr-defined]

    def guard(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except (NotFound, Conflict, BadRequest, PermissionError, KeyError, ValueError) as e:
            raise _http(e) from e

    # ---- signal assistant
    @router.get("/api/lab/plans")
    def plans() -> list[dict]:
        return list(recorder.plans.values())

    @router.post("/api/lab/sessions")
    def create_session(body: NewSession) -> dict:
        return guard(lambda: recorder.create(body.plan_id, body.line, body.device, body.baud))

    @router.get("/api/lab/rx")
    def rx() -> dict:
        return recorder.rx_stats()

    @router.get("/api/lab/sessions")
    def list_sessions() -> list[dict]:
        return recorder.list()

    @router.get("/api/lab/sessions/{sid}")
    def get_session(sid: str) -> dict:
        return guard(lambda: recorder.get(sid))

    @router.post("/api/lab/sessions/{sid}/steps/{step}/start")
    def start(sid: str, step: str) -> dict:
        return guard(lambda: recorder.start(sid, step))

    @router.post("/api/lab/sessions/{sid}/steps/{step}/stop")
    def stop(sid: str, step: str) -> dict:
        return guard(lambda: recorder.stop(sid, step))

    @router.post("/api/lab/sessions/{sid}/steps/{step}/observe")
    def observe(sid: str, step: str, body: Observation) -> dict:
        return guard(lambda: recorder.observe(sid, step, body.choice, body.text))

    @router.post("/api/lab/sessions/{sid}/steps/{step}/skip")
    def skip(sid: str, step: str) -> dict:
        return guard(lambda: recorder.skip(sid, step))

    # No File() parameter: FastAPI would parse (and spool) the body before the admin dependency runs (upload.py).
    @router.post("/api/lab/sessions/{sid}/steps/{step}/photo")
    async def photo(sid: str, step: str, request: Request) -> dict:
        form = await read_form(request, MAX_PHOTO_BYTES + 64 * 1024, 1)
        try:
            file = form.get("file")
            if file is None or isinstance(file, str):
                raise HTTPException(422, "field 'file' missing")
            ext = PHOTO_TYPES.get((file.content_type or "").lower())
            if ext is None:
                raise HTTPException(415, "only image/jpeg, image/png and image/webp are accepted")
            data = await file.read(MAX_PHOTO_BYTES + 1)
            if len(data) > MAX_PHOTO_BYTES:
                raise HTTPException(413, "photo larger than 8 MB")
            if not data:
                raise HTTPException(400, "empty file")
        finally:
            await form.close()
        return await run_in_threadpool(lambda: guard(lambda: recorder.add_photo(sid, step, data, ext)))

    @router.post("/api/lab/sessions/{sid}/custom-step")
    def custom_step(sid: str, body: CustomStep) -> dict:
        return guard(lambda: recorder.custom_step(sid, body.title, body.instruction))

    @router.post("/api/lab/sessions/{sid}/steps/{step}/rename")
    def rename_step(sid: str, step: str, body: RenameStep) -> dict:
        return guard(lambda: recorder.rename_step(sid, step, body.title, body.instruction))

    @router.get("/api/lab/sessions/{sid}/export.zip")
    def export(sid: str) -> Response:
        session = guard(lambda: recorder.get(sid))
        frames = recorder.all_frames(sid)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("README.md", build_readme(session, recorder.plans.get(session["plan_id"]), frames))
            z.writestr("session.json", json.dumps(session, ensure_ascii=False, indent=1))
            z.writestr("frames.jsonl", "".join(json.dumps(f) + "\n" for f in frames))
            for st in session["steps"].values():
                for name in st["photos"]:
                    p = Path(data_dir) / "sessions" / sid / "photos" / name
                    if p.is_file():
                        z.write(p, f"photos/{name}")
        return Response(buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="stadionuhr-lab-{sid}.zip"'})

    # ---- own commands
    @router.get("/api/commands")
    def list_commands() -> list[dict]:
        return commands.list()

    @router.post("/api/commands")
    def save_command(body: CommandBody) -> dict:
        return guard(lambda: commands.upsert(body.model_dump()))

    @router.post("/api/commands/from-step")
    def command_from_step(body: FromStep) -> dict:
        return guard(lambda: commands.from_step(recorder, body.sid, body.step, body.name))

    @router.delete("/api/commands/{cid}")
    def delete_command(cid: str) -> dict:
        guard(lambda: commands.delete(cid))
        return {"ok": True}

    @router.post("/api/commands/{cid}/send")
    def send_command(cid: str) -> dict:
        return {"ok": True, "sent": guard(lambda: commands.send(cid))}

    return router
