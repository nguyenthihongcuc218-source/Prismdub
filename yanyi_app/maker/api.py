"""Flask 路由：产品库、做片、设置。"""

from __future__ import annotations

import os
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request, send_file

from ..errors import SDKError
from ..service import human_error
from . import copy as copy_mod
from . import gen as gen_mod
from . import store
from . import storyboard as board_mod


def _ok(data):
    return jsonify(data)


def _fail(exc: Exception, status: int = 400):
    return jsonify({"error": human_error(exc) if not isinstance(exc, SDKError) else str(exc)}), status


def _json() -> dict:
    return request.get_json(silent=True) or {}


def register_routes(app: Flask) -> None:
    @app.get("/api/maker/bootstrap")
    def maker_bootstrap():
        try:
            products = [store.public_product(row) for row in store.list_products()]
            films = [store.public_film(row) for row in store.list_films()[:20]]
            return _ok({
                "settings": store.public_settings(),
                "products": products,
                "films": films,
                "stats": {
                    "products": len(products),
                    "films": len(store.list_films()),
                    "done": sum(1 for row in store.list_films() if row.get("status") == "done"),
                },
            })
        except Exception as exc:
            return _fail(exc, 500)

    @app.get("/api/maker/settings")
    def maker_get_settings():
        return _ok(store.public_settings())

    @app.post("/api/maker/settings")
    def maker_save_settings():
        data = _json()
        try:
            saved = store.save_settings(data)
            return _ok(store.public_settings(saved))
        except Exception as exc:
            return _fail(exc)

    @app.get("/api/maker/products")
    def maker_list_products():
        return _ok({"items": [store.public_product(row) for row in store.list_products()]})

    @app.post("/api/maker/products")
    def maker_create_product():
        name = str(request.form.get("name") or _json().get("name") or "").strip()
        notes = str(request.form.get("notes") or _json().get("notes") or "").strip()
        if not name:
            return _fail(SDKError("先写产品名称"))
        files = request.files.getlist("photos") or request.files.getlist("photos[]")
        photos = []
        try:
            for upload in files:
                if not getattr(upload, "filename", ""):
                    continue
                photos.append(store.save_asset_file(upload))
            if not photos:
                return _fail(SDKError("至少上传一张产品图"))
            product = {
                "id": store.new_id("p"),
                "name": name[:80],
                "notes": notes[:8000],
                "photos": photos,
                "created_at": store.now_iso(),
                "updated_at": store.now_iso(),
            }
            store.upsert_product(product)
            return _ok(store.public_product(product))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/maker/notes")
    def maker_preview_notes():
        name = str(request.form.get("name") or "").strip()
        notes = str(request.form.get("notes") or "").strip()
        files = request.files.getlist("photos") or request.files.getlist("photos[]")
        try:
            return _ok(copy_mod.write_notes_from_uploads(name=name, notes=notes, uploads=files))
        except Exception as err:
            return _fail(err)

    @app.post("/api/maker/products/<product_id>/notes")
    def maker_write_notes(product_id: str):
        try:
            return _ok(copy_mod.write_notes(product_id))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/maker/products/<product_id>/delete")
    def maker_delete_product(product_id: str):
        try:
            store.delete_product(product_id)
            return _ok({"ok": True})
        except Exception as exc:
            return _fail(exc)

    @app.get("/api/maker/assets/<asset_id>")
    def maker_asset(asset_id: str):
        try:
            path = store.asset_path(asset_id)
            return send_file(path, conditional=True)
        except Exception as exc:
            return _fail(exc, 404)

    @app.post("/api/maker/films")
    def maker_create_film():
        data = _json()
        product_id = str(data.get("product_id") or "").strip()
        try:
            store.get_product(product_id)
            settings = store.load_settings()
            language = str(data.get("language") or settings.get("language") or "中文").strip()
            style = str(data.get("visual_style") or settings.get("visual_style") or "真人实拍").strip()
            existing = store.current_film_for_product(product_id)
            if existing and existing.get("status") != "done":
                if not existing.get("drafts"):
                    existing["language"] = language
                    existing["visual_style"] = style
                    store.upsert_film(existing)
                return _ok(store.public_film(existing))
            if existing and existing.get("status") == "done" and not data.get("fresh"):
                return _ok(store.public_film(existing))
            film = {
                "id": store.new_id("f"),
                "product_id": product_id,
                "status": "idle",
                "busy": "",
                "message": "",
                "language": language or "中文",
                "visual_style": style or "真人实拍",
                "drafts": [],
                "shots": [],
                "created_at": store.now_iso(),
                "updated_at": store.now_iso(),
            }
            store.upsert_film(film)
            return _ok(store.public_film(film))
        except Exception as exc:
            return _fail(exc)

    @app.get("/api/maker/films/<film_id>")
    def maker_get_film(film_id: str):
        try:
            return _ok(store.public_film(store.get_film(film_id)))
        except Exception as exc:
            return _fail(exc, 404)

    @app.post("/api/maker/films/<film_id>/drafts")
    def maker_write_drafts(film_id: str):
        try:
            return _ok(copy_mod.start_drafts(film_id))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/maker/films/<film_id>/pick")
    def maker_pick_draft(film_id: str):
        data = _json()
        try:
            film = copy_mod.pick_draft(film_id, str(data.get("draft_id") or ""))
            return _ok(store.public_film(film))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/maker/films/<film_id>/storyboard")
    def maker_storyboard(film_id: str):
        try:
            return _ok(board_mod.start_analyze(film_id))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/maker/films/<film_id>/generate")
    def maker_generate(film_id: str):
        data = _json()
        try:
            return _ok(gen_mod.start_generate(film_id, retry_failed=bool(data.get("retry_failed"))))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/maker/films/<film_id>/rewind")
    def maker_rewind(film_id: str):
        try:
            return _ok(copy_mod.rewind_film(film_id, str(_json().get("to") or "")))
        except Exception as exc:
            return _fail(exc)

    @app.post("/api/maker/films/<film_id>/open")
    def maker_open_film(film_id: str):
        try:
            film = store.get_film(film_id)
            path = store.films_dir() / str(film.get("id"))
            path.mkdir(parents=True, exist_ok=True)
            try:
                os.startfile(path)  # type: ignore[attr-defined]
            except Exception:
                webbrowser.open(path.as_uri())
            return _ok({"ok": True, "path": str(path)})
        except Exception as suc:
            return _fail(suc)

    @app.post("/api/maker/open-folder")
    def maker_open_folder():
        path = store.films_dir()
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except Exception:
            webbrowser.open(Path(path).as_uri())
        return _ok({"ok": True})
