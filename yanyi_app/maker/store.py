"""本机 JSON 存储：产品、成片任务、网关设置。与砚译 config.json 分开。"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from ..errors import SDKError
from ..paths import app_dir

LOCK = threading.RLock()
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
SEED_CANDIDATES = (
    Path(r"E:\视频工作台\video-workbench\resources\seed-data\settings.json"),
    Path(os.environ.get("APPDATA") or "") / "video-workbench" / "settings.json",
)

DEFAULT_SETTINGS: dict[str, Any] = {
    "api_key": "",
    "base_url": "https://api.apimart.ai",
    "models": {
        "copy": "gemini-3.7-flash",
        "script": "gemini-3.7-flash",
        "image": "gpt-image-2",
        "video": "grok-imagine-1.5-video-ext",
    },
    "language": "中文",
    "visual_style": "真人实拍",
}


def maker_dir() -> Path:
    path = app_dir() / "data" / "maker"
    path.mkdir(parents=True, exist_ok=True)
    return path


def assets_dir() -> Path:
    path = maker_dir() / "assets"
    path.mkdir(parents=True, exist_ok=True)
    return path


def films_dir() -> Path:
    path = maker_dir() / "films"
    path.mkdir(parents=True, exist_ok=True)
    return path


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def new_id(prefix: str = "") -> str:
    token = uuid.uuid4().hex[:12]
    return f"{prefix}{token}" if prefix else token


def _read_json(path: Path, fallback: Any) -> Any:
    if not path.is_file():
        return fallback
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _maybe_import_seed(settings: dict[str, Any]) -> dict[str, Any]:
    if str(settings.get("api_key") or "").strip():
        return settings
    for path in SEED_CANDIDATES:
        if not path.is_file():
            continue
        raw = _read_json(path, {})
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("apiKey") or raw.get("api_key") or "").strip()
        if not key:
            continue
        settings["api_key"] = key
        settings["base_url"] = str(raw.get("baseUrl") or raw.get("base_url") or settings["base_url"]).rstrip("/")
        models = raw.get("models") if isinstance(raw.get("models"), dict) else {}
        merged = dict(settings["models"])
        for name in ("copy", "script", "image", "video"):
            value = str(models.get(name) or "").strip()
            if value:
                merged[name] = value
        settings["models"] = merged
        break
    return settings


def load_settings() -> dict[str, Any]:
    with LOCK:
        path = maker_dir() / "settings.json"
        raw = _read_json(path, {})
        settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        if isinstance(raw, dict):
            if raw.get("api_key") or raw.get("apiKey"):
                settings["api_key"] = str(raw.get("api_key") or raw.get("apiKey") or "").strip()
            if raw.get("base_url") or raw.get("baseUrl"):
                settings["base_url"] = str(raw.get("base_url") or raw.get("baseUrl") or settings["base_url"]).rstrip("/")
            models = raw.get("models") if isinstance(raw.get("models"), dict) else {}
            settings["models"].update({k: str(v).strip() for k, v in models.items() if str(v).strip()})
            if raw.get("language"):
                settings["language"] = str(raw["language"]).strip() or "中文"
            if raw.get("visual_style"):
                settings["visual_style"] = str(raw["visual_style"]).strip() or "真人实拍"
        settings = _maybe_import_seed(settings)
        if not path.is_file() or (
            isinstance(raw, dict)
            and not str(raw.get("api_key") or raw.get("apiKey") or "").strip()
            and settings.get("api_key")
        ):
            _write_json(path, settings)
        return settings


def save_settings(data: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        current = json.loads(json.dumps(DEFAULT_SETTINGS))
        existing = _read_json(maker_dir() / "settings.json", {})
        if isinstance(existing, dict) and existing:
            current.update({k: existing[k] for k in existing if k in current or k in {"api_key", "base_url", "models", "language", "visual_style"}})
            if isinstance(existing.get("models"), dict):
                current["models"] = {**current["models"], **existing["models"]}
            current["api_key"] = str(existing.get("api_key") or existing.get("apiKey") or current.get("api_key") or "")
            current["base_url"] = str(existing.get("base_url") or existing.get("baseUrl") or current["base_url"])
        if "api_key" in data:
            current["api_key"] = str(data.get("api_key") or "").strip()
        if "base_url" in data:
            current["base_url"] = str(data.get("base_url") or current["base_url"]).strip().rstrip("/")
        models = data.get("models") if isinstance(data.get("models"), dict) else {}
        for name in ("copy", "script", "image", "video"):
            value = str(models.get(name) or "").strip()
            if value:
                current["models"][name] = value
        if "language" in data:
            current["language"] = str(data.get("language") or "中文").strip() or "中文"
        if "visual_style" in data:
            current["visual_style"] = str(data.get("visual_style") or "真人实拍").strip() or "真人实拍"
        _write_json(maker_dir() / "settings.json", current)
        try:
            from .. import canvas_host
            canvas_host.write_bridge()
        except Exception:
            pass
        return current


def public_settings(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    row = dict(settings or load_settings())
    key = str(row.get("api_key") or "")
    row["has_key"] = bool(key)
    row["api_key_mask"] = (key[:4] + "…" + key[-4:]) if len(key) > 10 else ("已保存" if key else "")
    row.pop("api_key", None)
    return row


def _products_path() -> Path:
    return maker_dir() / "products.json"


def _films_path() -> Path:
    return maker_dir() / "films.json"


def list_products() -> list[dict[str, Any]]:
    with LOCK:
        rows = _read_json(_products_path(), [])
        return rows if isinstance(rows, list) else []


def save_products(rows: list[dict[str, Any]]) -> None:
    _write_json(_products_path(), rows)


def get_product(product_id: str) -> dict[str, Any]:
    for row in list_products():
        if str(row.get("id")) == str(product_id):
            return row
    raise SDKError("没有这个产品")


def upsert_product(product: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        rows = list_products()
        found = False
        for index, row in enumerate(rows):
            if str(row.get("id")) == str(product.get("id")):
                rows[index] = product
                found = True
                break
        if not found:
            rows.insert(0, product)
        save_products(rows)
        return product


def delete_product(product_id: str) -> None:
    with LOCK:
        rows = [row for row in list_products() if str(row.get("id")) != str(product_id)]
        save_products(rows)


def save_asset_file(upload, *, prefix: str = "p") -> dict[str, Any]:
    filename = str(getattr(upload, "filename", "") or "image.jpg")
    ext = Path(filename).suffix.lower()
    if ext == ".jpeg":
        ext = ".jpg"
    if ext not in IMAGE_EXTS:
        raise SDKError("只支持 JPG、PNG、WebP 图片")
    asset_id = new_id(prefix)
    dest = assets_dir() / f"{asset_id}{ext}"
    upload.save(dest)
    if dest.stat().st_size > 20 * 1024 * 1024:
        dest.unlink(missing_ok=True)
        raise SDKError("单张图片不能超过 20MB")
    return {
        "id": asset_id,
        "name": Path(filename).name,
        "ext": ext,
        "path": str(dest),
        "size": dest.stat().st_size,
    }


def asset_path(asset_id: str) -> Path:
    token = str(asset_id or "").strip()
    if not token or "/" in token or "\\" in token or ".." in token:
        raise SDKError("资源无效")
    matches = list(assets_dir().glob(f"{token}.*"))
    if matches:
        return matches[0]
    for path in films_dir().glob("*/*"):
        if path.is_file() and path.stem == token:
            return path
    raise SDKError("找不到这张图")


def list_films() -> list[dict[str, Any]]:
    with LOCK:
        rows = _read_json(_films_path(), [])
        return rows if isinstance(rows, list) else []


def save_films(rows: list[dict[str, Any]]) -> None:
    # 新记录 insert(0)，必须保留头部，不能 rows[-80:] 把最新一条裁掉
    _write_json(_films_path(), rows[:80])


def get_film(film_id: str) -> dict[str, Any]:
    for row in list_films():
        if str(row.get("id")) == str(film_id):
            return json.loads(json.dumps(row))
    raise SDKError("没有这个成片任务")


def upsert_film(film: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        rows = list_films()
        found = False
        film["updated_at"] = now_iso()
        for index, row in enumerate(rows):
            if str(row.get("id")) == str(film.get("id")):
                rows[index] = film
                found = True
                break
        if not found:
            rows.insert(0, film)
        save_films(rows)
        return json.loads(json.dumps(film))


def patch_film(film_id: str, **fields: Any) -> dict[str, Any]:
    with LOCK:
        film = get_film(film_id)
        film.update(fields)
        return upsert_film(film)


def patch_shot(film_id: str, shot_id: str, **fields: Any) -> dict[str, Any]:
    with LOCK:
        film = get_film(film_id)
        shots = list(film.get("shots") or [])
        found = False
        for index, shot in enumerate(shots):
            if str(shot.get("id")) == str(shot_id):
                shot.update(fields)
                shots[index] = shot
                found = True
                break
        if not found:
            raise SDKError("没有这一镜")
        film["shots"] = shots
        return upsert_film(film)


def current_film_for_product(product_id: str) -> dict[str, Any] | None:
    rows = [row for row in list_films() if str(row.get("product_id")) == str(product_id)]
    if not rows:
        return None
    open_rows = [row for row in rows if str(row.get("status") or "") != "done"]
    return json.loads(json.dumps((open_rows or rows)[0]))


def public_product(product: dict[str, Any]) -> dict[str, Any]:
    photos = []
    for photo in product.get("photos") or []:
        asset_id = str(photo.get("id") or "")
        photos.append({
            "id": asset_id,
            "name": photo.get("name") or "",
            "url": f"/api/maker/assets/{asset_id}" if asset_id else "",
        })
    return {
        "id": product.get("id"),
        "name": product.get("name") or "未命名产品",
        "notes": product.get("notes") or "",
        "photos": photos,
        "created_at": product.get("created_at") or "",
        "updated_at": product.get("updated_at") or "",
    }


def public_film(film: dict[str, Any]) -> dict[str, Any]:
    shots = []
    for shot in film.get("shots") or []:
        image_id = str(shot.get("image_asset_id") or "")
        video_id = str(shot.get("video_asset_id") or "")
        shots.append({
            "id": shot.get("id"),
            "idx": shot.get("idx"),
            "shot": shot.get("shot") or "A-ROLL",
            "dur": shot.get("dur") or 8,
            "lines": shot.get("lines") or "",
            "overlay": shot.get("overlay") or "",
            "note": shot.get("note") or "",
            "use_product": bool(shot.get("use_product")),
            "image_status": shot.get("image_status") or "",
            "video_status": shot.get("video_status") or "",
            "image_error": shot.get("image_error") or "",
            "video_error": shot.get("video_error") or "",
            "image_url": f"/api/maker/assets/{image_id}" if image_id else "",
            "video_url": f"/api/maker/assets/{video_id}" if video_id else "",
        })
    drafts = []
    for draft in film.get("drafts") or []:
        drafts.append({
            "id": draft.get("id"),
            "title": draft.get("title") or "文案",
            "script": draft.get("script") or "",
            "selected": bool(draft.get("selected")),
        })
    return {
        "id": film.get("id"),
        "product_id": film.get("product_id"),
        "status": film.get("status") or "idle",
        "busy": film.get("busy") or "",
        "message": film.get("message") or "",
        "language": film.get("language") or "中文",
        "visual_style": film.get("visual_style") or "真人实拍",
        "drafts": drafts,
        "shots": shots,
        "created_at": film.get("created_at") or "",
        "updated_at": film.get("updated_at") or "",
    }
