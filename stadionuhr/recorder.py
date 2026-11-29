"""Signal assistant: guided recording sessions and test plans.

A session lives under ``<data_dir>/sessions/<sid>/``:

* ``session.json``  plan id, line, created, per-step state; blank sessions ("Neues Gerät", plan id ``blank``)
                    also carry ``device`` and ``baud``
* ``frames.jsonl``  every frame received on the session's line while the session is attached,
                    tagged with the step that was recording (or null)
* ``photos/``       observation photos, ``<step>-<n>.<ext>``

Frames are only written to attached sessions: a session is attached when it is created or when a step
starts in it, never merely by being loaded from disk. Only one step records at a time across the recorder.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

PLANS_DIR = Path(__file__).parent / "testplans"
SID_RE = re.compile(r"^[0-9a-f]{12}$")
STATUSES = ("pending", "recording", "done", "skipped")
TEXT_KEYS = ("de", "en")
BLANK_PLAN_ID = "blank"          # a session without plan: the user names device and line and adds steps freely
RX_WINDOW_S = 5.0                # receive indicator: bytes and frames in the last 5 s
RX_SILENT_S = 10.0               # receive indicator: hint when nothing arrived for this long
README_MAX_FRAMES = 30           # distinct frames listed per step in the export README


class RecorderError(Exception):
    """Base for errors the API maps to HTTP codes."""


class NotFound(RecorderError, KeyError):
    pass


class Conflict(RecorderError):
    pass


class BadRequest(RecorderError, ValueError):
    pass


# ---- plans ------------------------------------------------------------
def _check_text(obj: Any, where: str) -> None:
    if not isinstance(obj, dict) or any(not isinstance(obj.get(k), str) or not obj[k].strip() for k in TEXT_KEYS):
        raise ValueError(f"{where}: needs non-empty de and en texts")


def validate_plan(plan: dict) -> None:
    for key in ("id", "controller", "line", "groups"):
        if key not in plan:
            raise ValueError(f"plan missing {key!r}")
    _check_text(plan.get("title"), f"plan {plan['id']} title")
    seen: set[str] = set()
    for g in plan["groups"]:
        _check_text(g.get("title"), f"group {g.get('id')} title")
        for s in g.get("steps", []):
            sid = s.get("id")
            if not sid or sid in seen:
                raise ValueError(f"plan {plan['id']}: duplicate or missing step id {sid!r}")
            seen.add(sid)
            for k in ("title", "instruction", "observe"):
                _check_text(s.get(k), f"step {sid} {k}")
            if not 3 <= len(s.get("choices", [])) <= 6:
                raise ValueError(f"step {sid}: needs 3 to 6 choices")
            for c in s["choices"]:
                _check_text(c, f"step {sid} choice")
    if not seen:
        raise ValueError(f"plan {plan['id']} has no steps")
    # Flags: ``decoded`` = finished reference (read-only, no new sessions), ``template`` = generic plan for new
    # devices, ``legacy`` = kept so old sessions resolve, hidden from the chooser.
    for flag in ("decoded", "template", "legacy"):
        if not isinstance(plan.get(flag, False), bool):
            raise ValueError(f"plan {plan['id']}: {flag} must be true or false")
    for tel in (plan.get("reference") or {}).get("telegrams", []):
        _check_text(tel.get("title"), f"plan {plan['id']} reference title")
        try:
            bytes.fromhex(tel["hex"])
        except (KeyError, ValueError, TypeError) as e:
            raise ValueError(f"plan {plan['id']}: reference telegram needs a hex string") from e


def load_plans(directory: str | Path | None = None) -> dict[str, dict]:
    plans: dict[str, dict] = {}
    for p in sorted(Path(directory or PLANS_DIR).glob("*.json")):
        plan = json.loads(p.read_text(encoding="utf-8"))
        validate_plan(plan)
        plans[plan["id"]] = plan
    return plans


def plan_step_ids(plan: dict) -> list[str]:
    return [s["id"] for g in plan["groups"] for s in g["steps"]]


def frame_ascii(data: bytes | str) -> str:
    """Printable ASCII view of a frame (hex string or bytes); every other byte, ETX included, is a dot."""
    raw = bytes.fromhex(data) if isinstance(data, str) else data
    return "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in raw)


def _one_line(text: Any) -> str:
    return " ".join(str(text or "").split())


def build_readme(session: dict, plan: dict | None, frames: list[dict]) -> str:
    """README.md for an export ZIP: device, line, baud, steps with frames as hex and ascii, observations.

    Written so a recording can be read (and attached to a GitHub issue) without the app.
    """
    blank = session["plan_id"] == BLANK_PLAN_ID
    controller = (plan or {}).get("controller")
    device = session.get("device") or (controller if controller and controller != "generic" else None) or "(ohne Namen)"
    created = datetime.fromtimestamp(session["created"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    by_step: dict[str | None, list[dict]] = {}
    for fr in frames:
        by_step.setdefault(fr.get("step"), []).append(fr)
    plan_title = "Neues Gerät (freie Schritte)" if blank else ((plan or {}).get("title") or {}).get("de", session["plan_id"])
    texts: dict[str, dict] = {}
    order: list[str] = []
    for g in (plan or {}).get("groups", []):
        for st in g["steps"]:
            texts[st["id"]] = {"title": st["title"]["de"], "instruction": st["instruction"]["de"],
                               "observe": st["observe"]["de"], "group": g["title"]["de"]}
            order.append(st["id"])
    order += [k for k in session["steps"] if k not in texts]
    out = [f"# StadionUhr Signal-Assistent: {_one_line(device)}", "",
           f"- Gerät: {_one_line(device)}",
           f"- Leitung: {session['line']}",
           f"- Baudrate: {session.get('baud') or 9600} (8N1)",
           f"- Plan: {plan_title}" + (" (entschlüsselte Referenz)" if (plan or {}).get("decoded") else ""),
           f"- Aufgenommen: {created}",
           f"- Sitzung: {session['id']}",
           f"- Telegramme gesamt: {len(frames)}", "",
           "Jedes Telegramm steht als Hex und als ASCII (nicht druckbare Bytes, auch ETX 0x03, als Punkt).", ""]
    for sid_ in order:
        st = session["steps"].get(sid_)
        if st is None:
            continue
        info = texts.get(sid_, {})
        title = info.get("title") or st.get("title") or sid_
        out += [f"## {_one_line(title)} ({sid_})", ""]
        if info.get("instruction") or st.get("instruction"):
            out += [f"Anleitung: {_one_line(info.get('instruction') or st.get('instruction'))}", ""]
        obs = st.get("observation") or {}
        out.append(f"- Status: {st['status']}")
        if info.get("observe") and not st.get("custom"):
            out.append(f"- Frage: {_one_line(info['observe'])}")
        if obs.get("choice"):
            choice = obs["choice"]
            out.append(f"- Antwort: {_one_line(choice if isinstance(choice, str) else choice.get('de', choice))}")
        out.append(f"- Beobachtung: {_one_line(obs.get('text')) or '(keine)'}")
        if st["photos"]:
            out.append("- Fotos: " + ", ".join(f"photos/{n}" for n in st["photos"]))
        out.append(f"- Telegramme: {len(by_step.get(sid_, []))}")
        out.append("")
        rows: dict[str, int] = {}
        for fr in by_step.get(sid_, []):
            rows[fr["hex"]] = rows.get(fr["hex"], 0) + 1
        if rows:
            out.append("~~~~")
            for hx, n in list(rows.items())[:README_MAX_FRAMES]:
                out.append(f"{n:>4}x  {hx}  |{frame_ascii(hx)}|")
            if len(rows) > README_MAX_FRAMES:
                out.append(f"... und {len(rows) - README_MAX_FRAMES} weitere verschiedene Telegramme (siehe frames.jsonl)")
            out += ["~~~~", ""]
    between = by_step.get(None, [])
    if between:
        out += ["## Zwischen den Schritten", "", f"{len(between)} Telegramme, siehe frames.jsonl (step ist null).", ""]
    out += ["## Dateien", "",
            "- `session.json`: Sitzung mit Schritten, Status, Zeiten (Unix-Sekunden, UTC), Beobachtungen und Foto-Namen.",
            "- `frames.jsonl`: ein JSON-Objekt pro Zeile: t (Unix-Sekunden), line, dir (rx), hex, kind und fields "
            "(von stadionuhr.protocol dekodiert), step (Schritt-ID oder null).",
            "- `photos/`: Fotos, benannt `<Schritt-ID>-<Nummer>.<jpg|png|webp>`.", "",
            "Weitergabe: ZIP an ein GitHub-Issue von StadionUhr hängen oder den Betreuern schicken. "
            "Mehr dazu in docs/SIGNAL-ASSISTANT.md.", ""]
    return "\n".join(out)


# ---- recorder ---------------------------------------------------------
class Recorder:
    def __init__(self, data_dir: str | Path, engine: Any = None, publish: Callable[[dict], Any] | None = None,
                 plans: dict[str, dict] | None = None, clock: Callable[[], float] = time.time):
        self.clock = clock
        self._started = clock()
        self._rx: dict[str, deque] = {}          # line -> (arrival, bytes) of the last RX_WINDOW_S
        self._rx_last: dict[str, dict] = {}      # line -> last frame {at, t, hex}
        self.root = Path(data_dir) / "sessions"
        self.root.mkdir(parents=True, exist_ok=True)
        self.plans = plans if plans is not None else load_plans()
        self.engine = engine
        self.publish = publish
        self._lock = threading.RLock()
        self._sessions: dict[str, dict] = {}
        self._attached: set[str] = set()
        self._recording: tuple[str, str] | None = None  # (sid, step)
        self._load()
        if engine is not None:
            engine.add_listener(self._on_event)

    def close(self) -> None:
        if self.engine is not None:
            self.engine.remove_listener(self._on_event)

    # ---- persistence
    def _dir(self, sid: str) -> Path:
        return self.root / sid

    def _load(self) -> None:
        for d in sorted(self.root.iterdir()):
            f = d / "session.json"
            if SID_RE.match(d.name) and f.is_file():
                try:
                    s = json.loads(f.read_text(encoding="utf-8"))
                except ValueError:
                    continue
                for st in s.get("steps", {}).values():
                    if st["status"] == "recording":  # interrupted by a restart
                        st["status"] = "done"
                        st["stopped"] = st.get("stopped") or time.time()
                self._sessions[s["id"]] = s

    def _save(self, s: dict) -> None:
        d = self._dir(s["id"])
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "session.json.tmp"
        tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, d / "session.json")

    # ---- lookup
    def _get(self, sid: str) -> dict:
        s = self._sessions.get(sid)
        if s is None:
            raise NotFound(f"unknown session {sid}")
        return s

    def _step(self, s: dict, step: str) -> dict:
        st = s["steps"].get(step)
        if st is None:
            raise NotFound(f"unknown step {step}")
        return st

    # ---- sessions
    def line_baud(self, line: str) -> int:
        """Baud rate of a configured line, 9600 when the transport does not tell."""
        t = (getattr(self.engine, "lines", None) or {}).get(line)
        baud = getattr(t, "baud", None) or getattr(getattr(t, "_ser", None), "baudrate", None)
        return int(baud) if isinstance(baud, (int, float)) and baud > 0 else 9600

    def create(self, plan_id: str, line: str | None = None, device: str | None = None,
               baud: int | None = None) -> dict:
        """New session. ``plan_id`` ``blank`` makes a "Neues Gerät" session: device name and line are required."""
        device = _one_line(device)[:80]
        if plan_id == BLANK_PLAN_ID:
            plan = None
            if not device:
                raise BadRequest("device name required")
            line = line or "xp"
            if self.engine is None and line not in ("xp", "xd"):
                raise BadRequest(f"no line {line!r} configured")
        else:
            plan = self.plans.get(plan_id)
            if plan is None:
                raise NotFound(f"unknown plan {plan_id}")
            if plan.get("decoded"):
                raise BadRequest(f"plan {plan_id} is a decoded reference (read-only)")
            line = line or plan["line"]
            if not plan.get("line_selectable") and line != plan["line"]:
                raise BadRequest(f"plan {plan_id} is fixed to line {plan['line']!r}")
        if self.engine is not None and line not in self.engine.lines:
            raise BadRequest(f"no line {line!r} configured")
        if baud is not None and not 300 <= baud <= 1_000_000:
            raise BadRequest("baud must be between 300 and 1000000")
        sid = uuid.uuid4().hex[:12]
        steps = {sid_: self._new_step(sid_) for sid_ in (plan_step_ids(plan) if plan else [])}
        s = {"id": sid, "plan_id": plan_id, "line": line, "created": time.time(), "steps": steps}
        if plan_id == BLANK_PLAN_ID or device or baud:
            s["device"] = device or None
            s["baud"] = baud or self.line_baud(line)
        with self._lock:
            self._sessions[sid] = s
            self._attached.add(sid)
            (self._dir(sid)).mkdir(parents=True, exist_ok=True)
            (self._dir(sid) / "frames.jsonl").touch()
            self._save(s)
            return json.loads(json.dumps(s))

    @staticmethod
    def _new_step(step_id: str, **extra: Any) -> dict:
        return {"id": step_id, "status": "pending", "started": None, "stopped": None, "frame_count": 0,
                "observation": {"choice": None, "text": ""}, "photos": [], **extra}

    def list(self) -> list[dict]:
        with self._lock:
            out = []
            for s in sorted(self._sessions.values(), key=lambda x: x["created"], reverse=True):
                counts = {k: 0 for k in STATUSES}
                for st in s["steps"].values():
                    counts[st["status"]] += 1
                out.append({"id": s["id"], "plan_id": s["plan_id"], "line": s["line"], "created": s["created"],
                            "device": s.get("device"), "baud": s.get("baud"),
                            "steps_total": len(s["steps"]), "status_counts": counts})
            return out

    def get(self, sid: str) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._get(sid)))

    # ---- steps
    def start(self, sid: str, step: str) -> dict:
        with self._lock:
            s = self._get(sid)
            st = self._step(s, step)
            if self._recording:
                self._stop_locked(*self._recording)
            # a repeat discards the earlier attempt of this step
            if st["frame_count"] or st["status"] != "pending":
                self._drop_frames(sid, step)
            st.update(status="recording", started=time.time(), stopped=None, frame_count=0)
            self._attached.add(sid)
            self._recording = (sid, step)
            self._save(s)
            return dict(st)

    def stop(self, sid: str, step: str) -> dict:
        with self._lock:
            s = self._get(sid)
            st = self._step(s, step)
            if self._recording != (sid, step):
                raise Conflict(f"step {step} is not recording")
            self._stop_locked(sid, step)
            frames = self.step_frames(sid, step)
            return {"frames": frames, "count": len(frames), "step": dict(st)}

    def _stop_locked(self, sid: str, step: str) -> None:
        s = self._sessions[sid]
        st = s["steps"][step]
        st.update(status="done", stopped=time.time())
        self._recording = None
        self._save(s)

    def skip(self, sid: str, step: str) -> dict:
        with self._lock:
            s = self._get(sid)
            st = self._step(s, step)
            if self._recording == (sid, step):
                self._recording = None
            st["status"] = "skipped"
            if st["stopped"] is None:
                st["stopped"] = time.time()
            self._save(s)
            return dict(st)

    def observe(self, sid: str, step: str, choice: str | None, text: str = "") -> dict:
        with self._lock:
            s = self._get(sid)
            st = self._step(s, step)
            st["observation"] = {"choice": choice, "text": text or ""}
            self._save(s)
            return dict(st)

    def custom_step(self, sid: str, title: str, instruction: str = "") -> dict:
        title = _one_line(title)
        if not title:
            raise BadRequest("title required")
        extra = {"instruction": instruction.strip()} if (instruction or "").strip() else {}
        with self._lock:
            s = self._get(sid)
            n = 1
            while f"custom-{n}" in s["steps"]:
                n += 1
            st = self._new_step(f"custom-{n}", custom=True, title=title, **extra)
            s["steps"][st["id"]] = st
            self._save(s)
            return dict(st)

    def rename_step(self, sid: str, step: str, title: str, instruction: str | None = None) -> dict:
        """Rename a custom step (what the user presses) and optionally set its description."""
        title = _one_line(title)
        if not title:
            raise BadRequest("title required")
        with self._lock:
            s = self._get(sid)
            st = self._step(s, step)
            if not st.get("custom"):
                raise BadRequest(f"step {step} is part of a plan and cannot be renamed")
            st["title"] = title
            if instruction is not None:
                st["instruction"] = instruction.strip()
            self._save(s)
            return dict(st)

    def add_photo(self, sid: str, step: str, data: bytes, ext: str) -> dict:
        with self._lock:
            s = self._get(sid)
            st = self._step(s, step)
            d = self._dir(sid) / "photos"
            d.mkdir(parents=True, exist_ok=True)
            n = len(st["photos"]) + 1
            while (d / f"{step}-{n}.{ext}").exists():
                n += 1
            name = f"{step}-{n}.{ext}"
            (d / name).write_bytes(data)
            st["photos"].append(name)
            self._save(s)
            return {"name": name, "step": dict(st)}

    # ---- frames
    def _drop_frames(self, sid: str, step: str) -> None:
        f = self._dir(sid) / "frames.jsonl"
        if not f.exists():
            return
        keep = [ln for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()
                and json.loads(ln).get("step") != step]
        f.write_text("".join(ln + "\n" for ln in keep), encoding="utf-8")

    def all_frames(self, sid: str) -> list[dict]:
        with self._lock:
            self._get(sid)
            f = self._dir(sid) / "frames.jsonl"
            if not f.exists():
                return []
            return [json.loads(ln) for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()]

    def step_frames(self, sid: str, step: str) -> list[dict]:
        return [fr for fr in self.all_frames(sid) if fr.get("step") == step]

    def _on_event(self, event: dict) -> None:
        if event.get("type") != "frame":
            return
        fr = event["frame"]
        if fr.get("dir") != "rx":
            return
        lab: dict | None = None
        with self._lock:
            now = self.clock()
            self._rx.setdefault(fr.get("line") or "xp", deque()).append((now, len(bytes.fromhex(fr["hex"]))))
            self._rx_last[fr.get("line") or "xp"] = {"at": now, "t": fr["t"], "hex": fr["hex"]}
            for sid in list(self._attached):
                s = self._sessions.get(sid)
                if s is None or s["line"] != fr.get("line"):
                    continue
                tag_here = None
                if self._recording and self._recording[0] == sid:
                    tag_here = self._recording[1]
                rec = {"t": fr["t"], "line": fr["line"], "dir": fr["dir"], "hex": fr["hex"],
                       "kind": fr.get("kind"), "fields": fr.get("fields", {}), "step": tag_here}
                with (self._dir(sid) / "frames.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec) + "\n")
                if tag_here:
                    st = s["steps"][tag_here]
                    st["frame_count"] += 1
                    self._save(s)
                    lab = {"type": "lab", "sid": sid, "step": tag_here, "count": st["frame_count"]}
        if lab and self.publish:
            self.publish(lab)

    # ---- receive indicator
    def rx_stats(self) -> dict:
        """Per line: bytes and frames of the last RX_WINDOW_S seconds, the last frame, seconds of silence.

        ``no_signal`` turns true after RX_SILENT_S without any frame (counted from the recorder start when
        nothing was ever received), so the panel can tell the user to check wiring.
        """
        with self._lock:
            now = self.clock()
            lines = list(getattr(self.engine, "lines", None) or sorted(self._rx))
            out: dict[str, dict] = {}
            for line in lines:
                q = self._rx.setdefault(line, deque())
                while q and now - q[0][0] > RX_WINDOW_S:
                    q.popleft()
                last = self._rx_last.get(line)
                silent = now - (last["at"] if last else self._started)
                out[line] = {"frames": len(q), "bytes": sum(n for _, n in q),
                             "last": {"t": last["t"], "hex": last["hex"], "ascii": frame_ascii(last["hex"]),
                                      "age_s": round(now - last["at"], 1)} if last else None,
                             "silent_s": round(silent, 1), "no_signal": silent >= RX_SILENT_S}
            return {"window_s": RX_WINDOW_S, "silent_after_s": RX_SILENT_S, "lines": out}
