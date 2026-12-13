"""一比一复刻接口。"""

from __future__ import annotations

from flask import Flask, jsonify, request, send_file

from ..errors import SDKError
from ..service import human_error
from . import engine, store


def _ok(data):
    return jsonify(data)


def _fail(exc: Exception, status: int = 400):
    return jsonify({"error": human_error(exc) if not isinstance(exc, SDKError) else str(exc)}), status


def _json() -> dict:
    return request.get_json(silent=True) or {}


def register_routes(app: Flask) -> None:
    @app.get("/api/clone/bootstrap")
    def clone_bootstrap():
        try:
            return _ok(engine.bootstrap())
        except Exception as exc:
            return _fail(exc, 500)

    @app.get("/api/clone/status")
    def clone_status():
        return _ok(engine.job_status())

    @app.get("/api/clone/jobs/<job_id>")
    def clone_job(job_id: str):
        try:
            job = store.get_job(job_id)
            if not job:
                raise SDKError("没有这条任务")
            return _ok(engine.public_job(job))
        except Exception as exc:
            return _fail(exc, 404)

    @app.get("/api/clone/jobs/<job_id>/media/<kind>/<name>")
    def clone_media(job_id: str, kind: str, name: str):
        try:
            path = engine.media_file(job_id, kind, name)
            return send_file(path, conditional=True)
        except Exception as exc:
            return _fail(exc, 404)

    @app.get("/api/clone/settings")
    def clone_get_settings():
        return _ok(store.public_settings())

    @app.post("/api/clone/settings")
    def clone_save_settings():
        data = _json()
        try:
            saved = store.save_settings(data)
            return _ok(store.public_settings(saved))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/clone/pick-video")
    def clone_pick_video():
        try:
            path = engine.pick_video()
            if not path:
                return _ok({"cancelled": True, "path": "", "name": ""})
            from pathlib import Path

            return _ok({"cancelled": False, "path": path, "name": Path(path).name})
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/clone/start")
    def clone_start():
        upload = request.files.get("video")
        try:
            if upload and getattr(upload, "filename", ""):
                return _ok(engine.start_upload(upload))
            data = _json()
            extracted_id = str(data.get("extracted_id") or data.get("extract_id") or "").strip()
            if extracted_id:
                return _ok(engine.start_extracted(extracted_id))
            text = str(data.get("text") or data.get("url") or "").strip()
            if text:
                return _ok(engine.start_douyin(text))
            path = str(data.get("path") or "").strip()
            if not path:
                raise SDKError("请先粘贴抖音口令，或选择视频")
            return _ok(engine.start_path(path))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/clone/jobs/<job_id>/confirm")
    def clone_confirm(job_id: str):
        try:
            return _ok(engine.confirm_segments(job_id))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/clone/jobs/<job_id>/prompt")
    def clone_prompt(job_id: str):
        try:
            return _ok(engine.save_prompt(job_id, _json()))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/clone/jobs/<job_id>/images")
    def clone_images(job_id: str):
        kind = str(request.form.get("kind") or _json().get("kind") or "product").strip()
        files = request.files.getlist("files") or request.files.getlist("files[]") or request.files.getlist("photos")
        try:
            return _ok(engine.add_images(job_id, kind, files))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/clone/jobs/<job_id>/images/<kind>/<asset_id>/delete")
    def clone_image_delete(job_id: str, kind: str, asset_id: str):
        try:
            return _ok(engine.remove_image(job_id, kind, asset_id))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/clone/jobs/<job_id>/submit")
    def clone_submit(job_id: str):
        try:
            return _ok(engine.submit(job_id, _json()))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/clone/jobs/<job_id>/rewind")
    def clone_rewind(job_id: str):
        try:
            return _ok(engine.rewind(job_id, str(_json().get("to") or "")))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/clone/jobs/<job_id>/retry")
    def clone_retry(job_id: str):
        data = _json()
        try:
            return _ok(engine.retry_failed(
                job_id,
                all_segments=bool(data.get("all")),
                segment_id=str(data.get("segment_id") or ""),
            ))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/clone/jobs/<job_id>/open")
    def clone_open(job_id: str):
        try:
            return _ok(engine.open_result(job_id))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/clone/jobs/<job_id>/delete")
    def clone_delete(job_id: str):
        try:
            return _ok(engine.delete_job(job_id))
        except Exception as exc:
            return _fail(exc)
