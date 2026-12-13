"""画布接口：画布库、节点连线、生图、出视频、提示词库、本机素材。"""

from __future__ import annotations

from pathlib import Path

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


def _form_or_json(name: str, default: str = "") -> str:
    if request.form.get(name) not in (None, ""):
        return str(request.form.get(name) or "")
    payload = _json()
    value = payload.get(name)
    return str(value if value is not None else default)


def _snapshot(board_id: str = "", *, lite: bool = False) -> dict:
    boards = store.list_boards()
    token = str(board_id or "").strip()
    current = None
    if token:
        try:
            current = store.get_board(token)
        except SDKError:
            current = None
    if current is None:
        current = boards[0]
    settings = store.gateway_settings()
    payload = {
        "settings": settings,
        "stats": store.stats(),
        "boards": [store.public_board_meta(row) for row in boards],
        "board": store.public_board(current),
        "images": [store.public_job(row) for row in store.list_jobs("image")[:80]],
        "videos": [store.public_job(row) for row in store.list_jobs("video")[:80]],
    }
    if not lite:
        payload["prompts"] = store.list_prompts()
        payload["assets"] = store.list_library()
        payload["categories"] = store.list_categories()
    return payload


def _save_uploads(prefix: str, names: tuple[str, ...] = ("file", "files", "image")) -> list[str]:
    paths: list[str] = []
    uploads = []
    for name in names:
        uploads.extend(request.files.getlist(name) or [])
    seen = set()
    for upload in uploads:
        key = id(upload)
        if key in seen or not getattr(upload, "filename", ""):
            continue
        seen.add(key)
        saved = store.save_upload(upload, prefix=prefix)
        path = str(saved.get("path") or "")
        if path:
            paths.append(path)
    return paths


def _extra_from_request() -> dict:
    extra = {
        "quality": _form_or_json("quality", "auto"),
        "model": _form_or_json("model"),
        "api_mode": _form_or_json("api_mode", "images"),
        "category": _form_or_json("category"),
        "count": _form_or_json("count", "1"),
        "size": _form_or_json("size"),
        "board_id": _form_or_json("board_id"),
        "node_id": _form_or_json("node_id"),
    }
    asset_ids = [token.strip() for token in _form_or_json("asset_ids").split(",") if token.strip()]
    extra["ref_paths"] = []
    for asset_id in asset_ids:
        try:
            extra["ref_paths"].append(str(store.asset_path(asset_id)))
        except SDKError:
            continue
    return extra


def register_routes(app: Flask) -> None:
    @app.get("/api/canvas/host")
    def canvas_host():
        from .. import canvas_host as host

        try:
            if str(request.args.get("start") or "") in {"1", "true", "yes"}:
                return _ok(host.ensure_started())
            return _ok(host.status())
        except Exception as exc:
            return _fail(exc, 500)

    @app.get("/api/canvas/bootstrap")
    def canvas_bootstrap():
        try:
            board_id = str(request.args.get("board") or "").strip()
            return _ok(_snapshot(board_id))
        except Exception as exc:
            return _fail(exc, 500)

    @app.get("/api/canvas/status")
    def canvas_status():
        try:
            board_id = str(request.args.get("board") or "").strip()
            return _ok(_snapshot(board_id, lite=True))
        except Exception as exc:
            return _fail(exc, 500)

    @app.post("/api/canvas/key")
    def canvas_save_key():
        data = _json()
        try:
            from ..operator import assert_can_edit_keys

            assert_can_edit_keys()
            provider = str(data.get("provider") or "").strip().lower()
            if provider in {"apimart", "api-mart", "maker"}:
                settings = store.save_apimart_key(
                    str(data.get("api_key") or ""),
                    str(data.get("base_url") or ""),
                )
                payload = _snapshot()
                payload["settings"] = settings
                return _ok(payload)
            settings = store.save_gateway_key(
                str(data.get("api_key") or ""),
                str(data.get("base_url") or ""),
            )
            catalog_error = ""
            try:
                settings = store.refresh_catalog()
            except Exception as exc:
                catalog_error = str(exc)
            payload = _snapshot()
            payload["settings"] = settings
            if catalog_error:
                payload["catalog_error"] = catalog_error
            return _ok(payload)
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/apimart")
    def canvas_save_apimart():
        data = _json()
        try:
            from ..operator import assert_can_edit_keys

            assert_can_edit_keys()
            key = str(data.get("api_key") or "").strip()
            url = str(data.get("base_url") or "").strip()
            if key or (url and str(store.load_apimart().get("api_key") or "").strip()):
                store.save_apimart_key(key, url)
            models = data.get("models") if isinstance(data.get("models"), dict) else {}
            if any(str(models.get(name) or "").strip() for name in ("image", "video", "text")):
                store.save_apimart_models(models)
            payload = _snapshot()
            payload["settings"] = store.public_gateway()
            return _ok(payload)
        except Exception as exc:
            return _fail(exc)

    @app.get("/api/canvas/catalog")
    def canvas_get_catalog():
        try:
            payload = _snapshot(lite=True)
            payload["settings"] = store.public_gateway()
            return _ok(payload)
        except Exception as exc:
            return _fail(exc, 500)

    @app.post("/api/canvas/catalog")
    def canvas_refresh_catalog():
        try:
            settings = store.refresh_catalog()
            payload = _snapshot(lite=True)
            payload["settings"] = settings
            return _ok(payload)
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/models")
    def canvas_save_models():
        data = _json()
        try:
            provider = str(data.get("provider") or "").strip().lower()
            models = data.get("models") if isinstance(data.get("models"), dict) else data
            if provider in {"apimart", "api-mart", "maker"}:
                settings = store.save_apimart_models(models if isinstance(models, dict) else {})
            else:
                settings = store.save_gateway_models(models if isinstance(models, dict) else {})
            payload = _snapshot(lite=True)
            payload["settings"] = settings
            return _ok(payload)
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/boards")
    def canvas_create_board():
        data = _json()
        try:
            board = store.create_board(str(data.get("name") or ""))
            payload = _snapshot(str(board.get("id") or ""))
            return _ok(payload)
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/boards/delete-all")
    def canvas_delete_all_boards():
        try:
            store.delete_all_boards()
            return _ok(_snapshot())
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/boards/import")
    def canvas_import_board():
        data = _json()
        payload = data.get("board") if isinstance(data.get("board"), dict) else data
        try:
            board = store.import_board(payload if isinstance(payload, dict) else {})
            return _ok(_snapshot(str(board.get("id") or "")))
        except Exception as exc:
            return _fail(exc)

    @app.get("/api/canvas/boards/<board_id>/export")
    def canvas_export_board(board_id: str):
        try:
            return _ok(store.export_board(board_id))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/boards/<board_id>/rename")
    def canvas_rename_board(board_id: str):
        data = _json()
        try:
            store.rename_board(board_id, str(data.get("name") or ""))
            return _ok(_snapshot(board_id))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/boards/<board_id>/delete")
    def canvas_delete_board(board_id: str):
        try:
            store.delete_board(board_id)
            return _ok(_snapshot())
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/boards/<board_id>/save")
    def canvas_save_board(board_id: str):
        try:
            store.save_board_layout(board_id, _json())
            return _ok(_snapshot(board_id, lite=True))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/boards/<board_id>/nodes")
    def canvas_add_node(board_id: str):
        try:
            store.add_node(board_id, _json())
            return _ok(_snapshot(board_id))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/upload")
    def canvas_upload():
        upload = request.files.get("file")
        if not upload or not getattr(upload, "filename", ""):
            return _fail(SDKError("先选文件"))
        try:
            saved = store.save_upload(upload, prefix="u")
            return _ok({
                "id": saved["id"],
                "url": store.asset_url(saved["id"]),
                "ext": saved.get("ext") or "",
            })
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/images")
    def canvas_create_image():
        prompt = _form_or_json("prompt")
        size = _form_or_json("size")
        try:
            extra = _extra_from_request()
            extra["ref_paths"] = extra.get("ref_paths") or []
            extra["ref_paths"].extend(_save_uploads("r"))
            job = engine.start_image(prompt, size, extra["ref_paths"], extra)
            payload = _snapshot(str(extra.get("board_id") or ""), lite=True)
            payload["job"] = job
            return _ok(payload)
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/videos")
    def canvas_create_video():
        prompt = _form_or_json("prompt")
        duration_raw = _form_or_json("duration")
        try:
            extra = _extra_from_request()
            extra["ref_paths"] = extra.get("ref_paths") or []
            extra["ref_paths"].extend(_save_uploads("r", ("file", "files", "image", "images")))
            extra["video_paths"] = _save_uploads("v", ("video", "videos", "clips"))
            extra["ratio"] = extra.get("size") or _form_or_json("ratio")
            job = engine.start_video(prompt, duration_raw, extra["ref_paths"], extra)
            payload = _snapshot(str(extra.get("board_id") or ""), lite=True)
            payload["job"] = job
            return _ok(payload)
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/jobs/<job_id>/delete")
    def canvas_delete_job(job_id: str):
        try:
            store.delete_job(job_id)
            return _ok(_snapshot(lite=True))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/jobs/delete")
    def canvas_delete_jobs():
        data = _json()
        ids = data.get("ids") if isinstance(data.get("ids"), list) else []
        try:
            store.delete_jobs([str(item) for item in ids])
            return _ok(_snapshot(lite=True))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/prompts")
    def canvas_add_prompt():
        data = _json()
        try:
            row = store.add_prompt(str(data.get("title") or ""), str(data.get("body") or data.get("prompt") or ""))
            payload = _snapshot()
            payload["prompt"] = row
            return _ok(payload)
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/prompts/<prompt_id>/delete")
    def canvas_delete_prompt(prompt_id: str):
        try:
            store.delete_prompt(prompt_id)
            return _ok(_snapshot())
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/categories")
    def canvas_add_category():
        data = _json()
        try:
            row = store.add_category(str(data.get("name") or ""))
            payload = _snapshot()
            payload["category"] = row
            return _ok(payload)
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/pick-image")
    def canvas_pick_image():
        try:
            path = engine.pick_image()
            if not path:
                return _ok({"cancelled": True})
            src = Path(path)
            saved = store.save_asset_bytes(src.read_bytes(), src.suffix or ".png", prefix="u")
            return _ok({"cancelled": False, "id": saved["id"], "url": store.asset_url(saved["id"]), "kind": "image"})
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/canvas/pick")
    def canvas_pick():
        data = _json()
        kind = str(data.get("kind") or "any")
        multiple = bool(data.get("multiple"))
        try:
            paths = engine.pick_files(kind, multiple=multiple)
            if not paths:
                return _ok({"cancelled": True, "items": []})
            items = []
            for path in paths:
                src = Path(path)
                saved = store.save_asset_bytes(src.read_bytes(), src.suffix or ".png", prefix="u")
                ext = str(saved.get("ext") or src.suffix).lower()
                item_kind = "image" if ext in store.IMAGE_EXTS else "video" if ext in store.VIDEO_EXTS else "audio"
                items.append({
                    "id": saved["id"],
                    "url": store.asset_url(saved["id"]),
                    "kind": item_kind,
                    "ext": ext,
                })
            return _ok({"cancelled": False, "items": items, **(items[0] if items else {})})
        except Exception as exc:
            return _fail(exc)

    @app.get("/api/canvas/assets/<asset_id>")
    def canvas_asset(asset_id: str):
        try:
            path = store.asset_path(asset_id)
            as_download = str(request.args.get("download") or "") in {"1", "true", "yes"}
            return send_file(path, conditional=True, as_attachment=as_download, download_name=path.name)
        except Exception as exc:
            return _fail(exc, 404)
