"""Gott-Modus API (docs/SPEC.md 4.10), admin only: templates (built-in and saved), animations, play, stop.

``create_god_router(engine, config, auth)`` returns the router; every route depends on ``auth.require_admin``.
Refusals come back as 409 with ``{"detail": {"code", "message"}}`` (codes: clock, timeout, intermission, disco,
builtin, not_god, busy, cooldown) so the panel can translate them.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import godmode


class TemplateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=godmode.NAME_MAX)
    digits: dict[str, Any] = Field(default_factory=dict, max_length=len(godmode.DIGIT_KEYS))
    lamps: dict[str, Any] = Field(default_factory=dict, max_length=len(godmode.LAMP_KEYS))


class FrameBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digits: dict[str, Any] = Field(default_factory=dict, max_length=len(godmode.DIGIT_KEYS))
    lamps: dict[str, Any] = Field(default_factory=dict, max_length=len(godmode.LAMP_KEYS))


class PlayBody(BaseModel):
    """Exactly one of: a template id (built-in or saved), a template given inline (Senden), an animation id."""
    model_config = ConfigDict(extra="forbid")
    template_id: str | None = Field(None, max_length=32)
    template: FrameBody | None = None
    animation_id: str | None = Field(None, max_length=32)


class RhythmBody(BaseModel):
    """A horn rhythm: steps are [on_ms, off_ms]; the bounds are checked by godmode.parse_rhythm."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=godmode.NAME_MAX)
    steps: list[Any] = Field(max_length=godmode.MAX_STEPS)
    repeat: Any = 1


class RhythmPlayBody(BaseModel):
    """Exactly one of: a rhythm id (sample or saved) or a rhythm given inline; ``bpm`` 60..180 (120 = as written)."""
    model_config = ConfigDict(extra="forbid")
    rhythm_id: str | None = Field(None, max_length=32)
    rhythm: RhythmBody | None = None
    bpm: Any = godmode.BPM_BASE


def _frame_or_422(obj: dict) -> godmode.Frame:
    try:
        return godmode.parse_frame(obj)
    except godmode.GodError as e:
        raise HTTPException(422, str(e)) from e


def create_god_router(engine, config, auth, before=None) -> APIRouter:
    """``before``: a dependency that runs after the admin check (server.py: ends a running line test first, #185)."""
    router = APIRouter(prefix="/api/god", dependencies=[Depends(auth.require_admin), *([Depends(before)] if before else [])])
    store = godmode.TemplateStore(config.data_dir)
    router.store = store   # tests
    rstore = godmode.RhythmStore(config.data_dir)
    router.rhythm_store = rstore   # tests

    def builtin_view(key: str) -> dict:
        src = godmode.builtin_source(key, engine.wallclock)
        return {"id": key, "name": None, "builtin": True, "live": key == "now",
                "frame": src.frame_at(0.0).to_dict()}

    def user_view(t: dict) -> dict:
        return {"id": t["id"], "name": t["name"], "builtin": False, "live": False, "frame": t["frame"]}

    def play(source, meta: dict) -> dict:
        try:
            engine.god_play(source, meta)
        except godmode.GodRefused as e:
            raise HTTPException(409, {"code": e.code, "message": str(e)}) from e
        return engine.state()

    def rhythm_view(rid: str, r: godmode.Rhythm, builtin: bool) -> dict:
        return {"id": rid, "builtin": builtin, **r.to_dict()}

    def rhythm_or_422(obj: dict) -> godmode.Rhythm:
        try:
            return godmode.parse_rhythm(obj)
        except godmode.GodError as e:
            raise HTTPException(422, str(e)) from e

    @router.get("")
    def overview():
        return {**engine.god.state(), "rhythm": engine.rhythm.state(time.monotonic()),
                "rhythms": [rhythm_view(k, godmode.sample(k), True) for k in godmode.SAMPLES]
                           + [rhythm_view(x["id"], godmode.parse_rhythm(x), False) for x in rstore.list()],
                "rhythm_limits": {"on_ms": [godmode.ON_MIN_MS, godmode.ON_MAX_MS],
                                  "off_ms": [godmode.OFF_MIN_MS, godmode.OFF_MAX_MS], "max_steps": godmode.MAX_STEPS,
                                  "max_total_s": godmode.MAX_TOTAL_S, "repeat": [1, godmode.REPEAT_MAX],
                                  "bpm": [godmode.BPM_MIN, godmode.BPM_MAX], "bpm_base": godmode.BPM_BASE,
                                  "cooldown_s": godmode.RHYTHM_COOLDOWN_S, "max_rhythms": godmode.MAX_RHYTHMS},
                "positions": list(godmode.DIGIT_KEYS), "lamps": list(godmode.LAMP_KEYS),
                "reading_order": list(godmode.READING_ORDER), "min_frame_s": godmode.MIN_FRAME_S,
                "max_templates": godmode.MAX_TEMPLATES, "name_max": godmode.NAME_MAX,
                "templates": [user_view(t) for t in store.list()] + [builtin_view(k) for k in godmode.BUILTIN_TEMPLATES],
                "animations": [godmode.animation(k).info() for k in godmode.ANIMATIONS]}

    @router.get("/templates/{tid}")
    def get_template(tid: str):
        if tid in godmode.BUILTIN_TEMPLATES:
            return builtin_view(tid)
        t = store.get(tid)
        if t is None:
            raise HTTPException(404, f"unknown template {tid}")
        return user_view(t)

    @router.get("/animations/{aid}")
    def get_animation(aid: str):
        """All frames, for the panel preview (works while TX is off)."""
        if aid not in godmode.ANIMATIONS:
            raise HTTPException(404, f"unknown animation {aid}")
        a = godmode.animation(aid)
        return {**a.info(), "frames": [f.to_dict() for f in a.frames]}

    @router.post("/templates")
    def save_template(body: TemplateBody):
        frame = _frame_or_422({"digits": body.digits, "lamps": body.lamps})
        try:
            return user_view(store.save(body.name, frame))
        except godmode.GodError as e:
            raise HTTPException(422, str(e)) from e

    @router.delete("/templates/{tid}")
    def delete_template(tid: str):
        if tid in godmode.BUILTIN_TEMPLATES:
            raise HTTPException(409, {"code": "builtin", "message": "built-in templates cannot be deleted"})
        if not store.delete(tid):
            raise HTTPException(404, f"unknown template {tid}")
        return {"deleted": tid}

    @router.post("/play")
    def play_route(body: PlayBody):
        given = [x for x in (body.template_id, body.template, body.animation_id) if x is not None]
        if len(given) != 1:
            raise HTTPException(422, "give exactly one of template_id, template, animation_id")
        if body.template is not None:
            frame = _frame_or_422(body.template.model_dump())
            return play(godmode.Still(frame), {"kind": "live", "id": None, "name": None})
        if body.animation_id is not None:
            if body.animation_id not in godmode.ANIMATIONS:
                raise HTTPException(404, f"unknown animation {body.animation_id}")
            return play(godmode.animation(body.animation_id), {"kind": "animation", "id": body.animation_id,
                                                               "name": None})
        tid = body.template_id
        if tid in godmode.BUILTIN_TEMPLATES:
            return play(godmode.builtin_source(tid, engine.wallclock), {"kind": "template", "id": tid, "name": None})
        t = store.get(tid)
        if t is None:
            raise HTTPException(404, f"unknown template {tid}")
        return play(godmode.Still(godmode.parse_frame(t["frame"])), {"kind": "template", "id": tid, "name": t["name"]})

    @router.post("/rhythms")
    def save_rhythm(body: RhythmBody):
        r = rhythm_or_422(body.model_dump())
        try:
            x = rstore.save(r)
        except godmode.GodError as e:
            raise HTTPException(422, str(e)) from e
        return rhythm_view(x["id"], r, False)

    @router.delete("/rhythms/{rid}")
    def delete_rhythm(rid: str):
        if rid in godmode.SAMPLES:
            raise HTTPException(409, {"code": "builtin", "message": "built-in rhythms cannot be deleted"})
        if not rstore.delete(rid):
            raise HTTPException(404, f"unknown rhythm {rid}")
        return {"deleted": rid}

    @router.post("/rhythm/play")
    def rhythm_play(body: RhythmPlayBody):
        if (body.rhythm_id is None) == (body.rhythm is None):
            raise HTTPException(422, "give exactly one of rhythm_id, rhythm")
        if body.rhythm is not None:
            r, meta = rhythm_or_422(body.rhythm.model_dump()), {"kind": "live", "id": None, "name": body.rhythm.name}
        elif body.rhythm_id in godmode.SAMPLES:
            r = godmode.sample(body.rhythm_id)
            meta = {"kind": "sample", "id": body.rhythm_id, "name": r.name}
        else:
            x = rstore.get(body.rhythm_id)
            if x is None:
                raise HTTPException(404, f"unknown rhythm {body.rhythm_id}")
            r, meta = godmode.parse_rhythm(x), {"kind": "saved", "id": x["id"], "name": x["name"]}
        try:
            engine.god_rhythm_play(r, body.bpm, meta)
        except godmode.GodRefused as e:
            raise HTTPException(409, {"code": e.code, "message": str(e)}) from e
        except godmode.GodError as e:
            raise HTTPException(422, str(e)) from e
        return engine.state()

    @router.post("/rhythm/stop")
    def rhythm_stop():
        engine.god_rhythm_stop()
        return engine.state()

    @router.post("/stop")
    def stop():
        engine.god_stop()
        return engine.state()

    return router
