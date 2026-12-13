"""AI 混剪接口。路径全部在 /api/ai-mixer，不改 /api/mixer。"""

from __future__ import annotations

import os
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request, send_file

from ..errors import SDKError
from ..mixer import engine as mixer_engine
from ..service import human_error
from . import engine, store
from .sentences import SCHEMA_VERSION, TASK_TYPE


def _ok(data):
    return jsonify(data)


def _fail(exc: Exception, status: int = 400):
    return jsonify({"error": human_error(exc) if not isinstance(exc, SDKError) else str(exc)}), status


def register_routes(app: Flask) -> None:
    @app.get("/api/ai-mixer/bootstrap")
    def ai_mixer_bootstrap():
        try:
            prefs = store.load_prefs()
            payload = {
                "prefs": prefs,
                "job": engine.current(),
                "jobs": [store.public_job(row) for row in store.list_jobs(12)],
                "ready": engine.check_ready(),
                "task_type": TASK_TYPE,
                "schema_version": SCHEMA_VERSION,
            }
            folder = prefs.get("material_dir") or ""
            if folder and Path(folder).is_dir():
                payload.update(engine.scan(folder))
            else:
                payload.update({
                    "groups": {},
                    "skipped": 0,
                    "material_dir": folder,
                    "modules": mixer_engine.normalize_modules(mixer_engine.load_prefs().get("modules")),
                    "ffmpeg": bool(payload["ready"].get("ffmpeg")),
                })
            return _ok(payload)
        except Exception as exc:
            return _fail(exc, 500)

    @app.post("/api/ai-mixer/prefs")
    def ai_mixer_prefs():
        data = request.get_json(silent=True) or {}
        try:
            return _ok({"prefs": store.save_prefs(data), "ready": engine.check_ready()})
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/ai-mixer/pick-folder")
    def ai_mixer_pick_folder():
        data = request.get_json(silent=True) or {}
        which = str(data.get("which") or "material")
        prefs = store.load_prefs()
        title = "选择输出文件夹" if which == "output" else "选择成片文件夹"
        initial = prefs.get("output_dir") if which == "output" else prefs.get("material_dir")
        path = str(data.get("path") or "").strip()
        try:
            if not path:
                path = mixer_engine.pick_directory(title, initial or "")
            if not path:
                return _ok({"cancelled": True, "path": ""})
            if which == "output":
                prefs = store.save_prefs({"output_dir": path})
                return _ok({"cancelled": False, "path": path, "which": which, "prefs": prefs})
            scanned = engine.scan(path, data.get("modules"))
            scanned["cancelled"] = False
            scanned["path"] = path
            scanned["which"] = which
            scanned["prefs"] = store.load_prefs()
            return _ok(scanned)
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/ai-mixer/scan")
    def ai_mixer_scan():
        data = request.get_json(silent=True) or {}
        try:
            return _ok(engine.scan(
                str(data.get("dir") or data.get("material_dir") or ""),
                data.get("modules"),
            ))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/ai-mixer/start")
    def ai_mixer_start():
        data = request.get_json(silent=True) or {}
        try:
            return _ok(engine.start_mix(
                str(data.get("material_dir") or ""),
                str(data.get("output_dir") or ""),
                int(data.get("count") or 5),
                list(data.get("selected") or []),
                data.get("modules"),
                str(data.get("asr_model") or ""),
                str(data.get("plan_model") or ""),
            ))
        except Exception as exc:
            return _fail(exc)

    @app.get("/api/ai-mixer/status")
    def ai_mixer_status():
        return _ok(engine.current())

    @app.post("/api/ai-mixer/cancel")
    def ai_mixer_cancel():
        try:
            return _ok(engine.cancel())
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/ai-mixer/reset")
    def ai_mixer_reset():
        try:
            return _ok(engine.clear_results())
        except Exception as exc:
            return _fail(exc)

    @app.get("/api/ai-mixer/jobs/<job_id>/media")
    def ai_mixer_media(job_id: str):
        job = store.load_job(job_id) or {}
        path = Path(str(job.get("output_path") or ""))
        if not path.is_file():
            item = next((row for row in (job.get("items") or []) if row.get("ok") and row.get("path")), None)
            path = Path(str((item or {}).get("path") or ""))
        if not path.is_file():
            return _fail(SDKError("还没有成片"), 404)
        return send_file(path, mimetype="video/mp4", conditional=True, max_age=0)

    @app.post("/api/ai-mixer/open")
    def ai_mixer_open():
        data = request.get_json(silent=True) or {}
        job = engine.current()
        path = Path(str(data.get("dir") or job.get("output_dir") or store.load_prefs().get("output_dir") or ""))
        if not path:
            return _fail(SDKError("还没有输出文件夹"))
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except Exception:
            webbrowser.open(path.as_uri())
        return _ok({"ok": True, "path": str(path)})
