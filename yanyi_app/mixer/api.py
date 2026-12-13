"""混剪接口：选文件夹、扫描、开跑、看进度。"""

from __future__ import annotations

import os
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request

from ..errors import SDKError
from ..service import human_error
from . import engine


def _ok(data):
    return jsonify(data)


def _fail(exc: Exception, status: int = 400):
    return jsonify({"error": human_error(exc) if not isinstance(exc, SDKError) else str(exc)}), status


def register_routes(app: Flask) -> None:
    @app.get("/api/mixer/bootstrap")
    def mixer_bootstrap():
        try:
            prefs = engine.load_prefs()
            payload = {"prefs": prefs, "job": engine.job_status(), "modules": prefs.get("modules") or []}
            folder = prefs.get("material_dir") or ""
            if folder and Path(folder).is_dir():
                payload.update(engine.scan(folder, prefs.get("modules")))
            else:
                payload.update({
                    "groups": engine.empty_groups(prefs.get("modules") or []),
                    "skipped": 0,
                    "material_dir": folder,
                    "ffmpeg": engine.ffmpeg_ready(),
                })
            return _ok(payload)
        except Exception as exc:
            return _fail(exc, 500)

    @app.post("/api/mixer/pick-folder")
    def mixer_pick_folder():
        data = request.get_json(silent=True) or {}
        which = str(data.get("which") or "material")
        prefs = engine.load_prefs()
        title = "选择输出文件夹" if which == "output" else "选择素材文件夹"
        initial = prefs.get("output_dir") if which == "output" else prefs.get("material_dir")
        path = str(data.get("path") or "").strip()
        try:
            if not path:
                path = engine.pick_directory(title, initial or "")
            if not path:
                return _ok({"cancelled": True, "path": ""})
            if which == "output":
                engine.save_prefs({"output_dir": path})
                return _ok({"cancelled": False, "path": path, "which": which})
            if data.get("modules") is not None:
                engine.save_prefs({"modules": data.get("modules")})
            scanned = engine.scan(path)
            scanned["cancelled"] = False
            scanned["path"] = path
            scanned["which"] = which
            return _ok(scanned)
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/mixer/scan")
    def mixer_scan():
        data = request.get_json(silent=True) or {}
        try:
            if data.get("modules") is not None:
                engine.save_prefs({"modules": data.get("modules")})
            return _ok(engine.scan(
                str(data.get("dir") or data.get("material_dir") or ""),
                data.get("modules"),
            ))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/mixer/modules")
    def mixer_save_modules():
        data = request.get_json(silent=True) or {}
        try:
            prefs = engine.save_prefs({"modules": data.get("modules")})
            payload = {"prefs": prefs, "modules": prefs.get("modules") or []}
            folder = prefs.get("material_dir") or ""
            if folder and Path(folder).is_dir():
                payload.update(engine.scan(folder, prefs.get("modules")))
            else:
                payload.update({
                    "groups": engine.empty_groups(prefs.get("modules") or []),
                    "skipped": 0,
                    "material_dir": folder,
                    "ffmpeg": engine.ffmpeg_ready(),
                })
            return _ok(payload)
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/mixer/start")
    def mixer_start():
        data = request.get_json(silent=True) or {}
        try:
            return _ok(engine.start_mix(
                str(data.get("material_dir") or ""),
                str(data.get("output_dir") or ""),
                int(data.get("count") or 5),
                list(data.get("selected") or []),
                data.get("modules"),
            ))
        except Exception as exc:
            return _fail(exc)

    @app.get("/api/mixer/status")
    def mixer_status():
        return _ok(engine.job_status())

    @app.post("/api/mixer/cancel")
    def mixer_cancel():
        engine.cancel_job()
        return _ok(engine.job_status())

    @app.post("/api/mixer/reset")
    def mixer_reset():
        try:
            return _ok(engine.clear_results())
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/mixer/open")
    def mixer_open():
        data = request.get_json(silent=True) or {}
        path = Path(str(data.get("dir") or engine.load_prefs().get("output_dir") or ""))
        if not path:
            return _fail(SDKError("还没有输出文件夹"))
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except Exception:
            webbrowser.open(path.as_uri())
        return _ok({"ok": True, "path": str(path)})
