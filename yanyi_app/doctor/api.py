"""账号医生接口：贴链接或选视频，看拆解。"""

from __future__ import annotations

from flask import Flask, jsonify, request, send_file

from ..errors import SDKError
from ..service import human_error
from . import engine


def _ok(data):
    return jsonify(data)


def _fail(exc: Exception, status: int = 400):
    return jsonify({"error": human_error(exc) if not isinstance(exc, SDKError) else str(exc)}), status


def register_routes(app: Flask) -> None:
    @app.get("/api/doctor/bootstrap")
    def doctor_bootstrap():
        try:
            return _ok(engine.bootstrap())
        except Exception as exc:
            return _fail(exc, 500)

    @app.get("/api/doctor/status")
    def doctor_status():
        return _ok(engine.job_status())

    @app.get("/api/doctor/jobs/<job_id>")
    def doctor_job(job_id: str):
        try:
            return _ok(engine.get_public_job(job_id))
        except Exception as exc:
            return _fail(exc, 404)

    @app.get("/api/doctor/jobs/<job_id>/frames/<name>")
    def doctor_frame(job_id: str, name: str):
        try:
            path = engine.frame_file(job_id, name)
            return send_file(path, conditional=True)
        except Exception as exc:
            return _fail(exc, 404)

    @app.post("/api/doctor/pick-video")
    def doctor_pick_video():
        try:
            path = engine.pick_video()
            if not path:
                return _ok({"cancelled": True, "path": "", "name": ""})
            from pathlib import Path
            return _ok({"cancelled": False, "path": path, "name": Path(path).name})
        except Exception as exc:
            return _fail(exc)

    @app.get("/api/doctor/settings")
    def doctor_get_settings():
        from . import store
        return _ok(store.public_settings())

    @app.post("/api/doctor/settings")
    def doctor_save_settings():
        from . import store
        data = request.get_json(silent=True) or {}
        try:
            saved = store.save_settings(data)
            return _ok(store.public_settings(saved))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/doctor/start")
    def doctor_start():
        upload = request.files.get("video")
        try:
            if upload and getattr(upload, "filename", ""):
                return _ok(engine.start_upload(upload))
            data = request.get_json(silent=True) or {}
            return _ok(engine.start(
                text=str(data.get("text") or ""),
                path=str(data.get("path") or ""),
            ))
        except Exception as exc:
            return _fail(exc)
