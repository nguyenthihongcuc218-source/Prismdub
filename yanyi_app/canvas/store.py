"""本机 JSON：画布、生图/视频历史、本地素材。Apimart 与 youkou 两家上游并存。"""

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
VIDEO_EXTS = {".mp4", ".webm", ".mov"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a"}
NODE_KINDS = {"text", "image", "video", "audio", "panorama", "director", "config"}
MAX_ROWS = 80
MAX_NODES = 80
SEED_PROMPTS = [
    {"id": "seed-still", "title": "产品静物", "body": "一张干净的产品静物照，柔和窗光，浅色背景，主体居中，没有文字和水印。"},
    {"id": "seed-portrait", "title": "人物特写", "body": "真人特写，自然肤色，眼神看镜头，浅景深，室内暖光，没有文字。"},
    {"id": "seed-cover", "title": "竖版封面", "body": "9:16 短视频封面，主体清晰，留出上方标题空位，电影感光影。"},
    {"id": "seed-scene", "title": "场景空镜", "body": "安静的生活场景空镜，真实空间，自然光，适合做视频开头。"},
    {"id": "seed-macro", "title": "材质微距", "body": "产品材质微距，能看清纹理和做工，柔光，浅色背景。"},
    {"id": "seed-motion", "title": "镜头推进", "body": "镜头缓慢推进主体，动作自然，光线稳定，适合 10 秒短视频。"},
]


def canvas_dir() -> Path:
    path = app_dir() / "data" / "canvas"
    path.mkdir(parents=True, exist_ok=True)
    return path


def assets_dir() -> Path:
    path = canvas_dir() / "assets"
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


def _list_file(name: str) -> Path:
    return canvas_dir() / name


def _load_list(name: str) -> list[dict[str, Any]]:
    rows = _read_json(_list_file(name), [])
    return rows if isinstance(rows, list) else []


def _save_list(name: str, rows: list[dict[str, Any]], limit: int = MAX_ROWS) -> None:
    _write_json(_list_file(name), rows[:limit])


DEFAULT_GATEWAY: dict[str, Any] = {
    "api_key": "",
    "base_url": "https://youkou.cc/v1",
    "models": {"image": "", "video": "", "text": ""},
    "confirmed": False,
}

APIMART_DEFAULT_URL = "https://api.apimart.ai"
APIMART_IMAGE_MODELS = ["gpt-image-2", "gpt-image-1.5", "flux-2-pro", "gemini-3-pro-image"]
APIMART_VIDEO_MODELS = ["grok-imagine-1.5-video-ext", "kling-v2.6", "veo-3.1"]
APIMART_TEXT_MODELS = ["gemini-3.7-flash"]
APIMART_DEFAULT_MODELS = {
    "image": "gpt-image-2",
    "video": "grok-imagine-1.5-video-ext",
    "text": "gemini-3.7-flash",
}


def gateway_file() -> Path:
    return canvas_dir() / "gateway.json"


def catalog_file() -> Path:
    return canvas_dir() / "catalog.json"


def load_gateway() -> dict[str, Any]:
    with LOCK:
        raw = _read_json(gateway_file(), {})
        settings = json.loads(json.dumps(DEFAULT_GATEWAY))
        if isinstance(raw, dict):
            if raw.get("api_key") or raw.get("apiKey"):
                settings["api_key"] = str(raw.get("api_key") or raw.get("apiKey") or "").strip()
            if raw.get("base_url") or raw.get("baseUrl"):
                settings["base_url"] = str(raw.get("base_url") or raw.get("baseUrl") or settings["base_url"]).strip().rstrip("/")
            models = raw.get("models") if isinstance(raw.get("models"), dict) else {}
            settings["models"] = {
                "image": str(models.get("image") or "").strip(),
                "video": str(models.get("video") or "").strip(),
                "text": str(models.get("text") or "").strip(),
            }
            settings["confirmed"] = bool(raw.get("confirmed"))
        return settings


def save_gateway(data: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        current = load_gateway()
        if "api_key" in data:
            current["api_key"] = str(data.get("api_key") or "").strip()
        if "base_url" in data:
            current["base_url"] = str(data.get("base_url") or current["base_url"]).strip().rstrip("/")
        models = data.get("models") if isinstance(data.get("models"), dict) else {}
        merged = dict(current.get("models") or {})
        for name in ("image", "video", "text"):
            if name in models:
                merged[name] = str(models.get(name) or "").strip()
        current["models"] = merged
        if "confirmed" in data:
            current["confirmed"] = bool(data.get("confirmed"))
        _write_json(gateway_file(), current)
        return current


def _mask_key(key: str, env_fallback: str = "") -> tuple[bool, str]:
    token = str(key or "").strip()
    env_key = str(env_fallback or "").strip()
    if token:
        mask = (token[:4] + "…" + token[-4:]) if len(token) > 10 else "已保存"
        return True, mask
    if env_key:
        return True, "NEW_API_KEY"
    return False, ""


def load_apimart() -> dict[str, Any]:
    from ..maker.store import load_settings

    settings = load_settings()
    models = settings.get("models") if isinstance(settings.get("models"), dict) else {}
    return {
        "api_key": str(settings.get("api_key") or "").strip(),
        "base_url": str(settings.get("base_url") or APIMART_DEFAULT_URL).strip().rstrip("/"),
        "models": {
            "image": str(models.get("image") or APIMART_DEFAULT_MODELS["image"]).strip(),
            "video": str(models.get("video") or APIMART_DEFAULT_MODELS["video"]).strip(),
            "text": str(models.get("copy") or models.get("script") or APIMART_DEFAULT_MODELS["text"]).strip(),
        },
    }


def public_apimart() -> dict[str, Any]:
    row = load_apimart()
    has_key, mask = _mask_key(str(row.get("api_key") or ""))
    models = dict(row.get("models") or {})
    image_models = list(dict.fromkeys([*(APIMART_IMAGE_MODELS), str(models.get("image") or "")]))
    video_models = list(dict.fromkeys([*(APIMART_VIDEO_MODELS), str(models.get("video") or "")]))
    text_models = list(dict.fromkeys([*(APIMART_TEXT_MODELS), str(models.get("text") or "")]))
    return {
        "has_key": has_key,
        "api_key_mask": mask,
        "base_url": row.get("base_url") or APIMART_DEFAULT_URL,
        "models": models,
        "image_models": [item for item in image_models if item],
        "video_models": [item for item in video_models if item],
        "text_models": [item for item in text_models if item],
    }


def save_apimart_key(api_key: str, base_url: str = "") -> dict[str, Any]:
    from ..maker.store import public_settings, save_settings

    key = str(api_key or "").strip()
    url = str(base_url or "").strip()
    payload: dict[str, Any] = {}
    if key:
        payload["api_key"] = key
    if url:
        payload["base_url"] = url
    if not payload:
        raise SDKError("先填 API Key")
    if not key and not str(load_apimart().get("api_key") or "").strip():
        raise SDKError("先填 API Key")
    public_settings(save_settings(payload))
    _write_bridge()
    return public_gateway()


def save_apimart_models(models: dict[str, Any]) -> dict[str, Any]:
    from ..maker.store import public_settings, save_settings

    picked = {
        "image": str((models or {}).get("image") or "").strip(),
        "video": str((models or {}).get("video") or "").strip(),
        "text": str((models or {}).get("text") or "").strip(),
    }
    if not any(picked.values()):
        raise SDKError("请先选择 Apimart 模型")
    payload: dict[str, Any] = {"models": {}}
    if picked["image"]:
        payload["models"]["image"] = picked["image"]
    if picked["video"]:
        payload["models"]["video"] = picked["video"]
    if picked["text"]:
        payload["models"]["copy"] = picked["text"]
        payload["models"]["script"] = picked["text"]
    public_settings(save_settings(payload))
    _write_bridge()
    return public_gateway()


def youkou_model_ids(catalog: dict[str, Any] | None = None) -> set[str]:
    table = catalog if isinstance(catalog, dict) else load_catalog_cache()
    ids: set[str] = set()
    gateway = load_gateway()
    models = gateway.get("models") if isinstance(gateway.get("models"), dict) else {}
    for kind in ("image", "video", "text"):
        token = str(models.get(kind) or "").strip()
        if token:
            ids.add(token)
    for row in table.get("models") or []:
        if not isinstance(row, dict):
            continue
        token = str(row.get("id") or "").strip()
        if token and row.get("available"):
            ids.add(token)
    return ids


def public_gateway(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    row = dict(settings or load_gateway())
    key = str(row.get("api_key") or "")
    env_key = str(os.environ.get("NEW_API_KEY") or "").strip()
    has_youkou, youkou_mask = _mask_key(key, env_key)
    row["has_youkou"] = has_youkou
    row["api_key_mask"] = youkou_mask
    row.pop("api_key", None)
    catalog = load_catalog_cache()
    row["catalog"] = catalog
    apimart = public_apimart()
    row["apimart"] = apimart
    row["has_apimart"] = bool(apimart.get("has_key"))
    row["has_key"] = bool(has_youkou or apimart.get("has_key"))
    row["youkou"] = {
        "has_key": has_youkou,
        "api_key_mask": youkou_mask,
        "base_url": row.get("base_url") or DEFAULT_GATEWAY["base_url"],
        "models": row.get("models") or {"image": "", "video": "", "text": ""},
        "confirmed": bool(row.get("confirmed")),
    }
    return row


def load_catalog_cache() -> dict[str, Any]:
    raw = _read_json(catalog_file(), {})
    return raw if isinstance(raw, dict) else {}


def save_catalog_cache(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload if isinstance(payload, dict) else {}
    _write_json(catalog_file(), data)
    return data


def gateway_settings() -> dict[str, Any]:
    return public_gateway()


def _write_bridge() -> None:
    try:
        from .. import canvas_host as host
        host.write_bridge()
    except Exception:
        pass


def save_gateway_key(api_key: str, base_url: str = "") -> dict[str, Any]:
    key = str(api_key or "").strip()
    url = str(base_url or "").strip()
    payload: dict[str, Any] = {}
    if key:
        payload["api_key"] = key
    if url:
        payload["base_url"] = url
    if not payload:
        raise SDKError("先填 API Key")
    if not key and not str(load_gateway().get("api_key") or "").strip() and not str(os.environ.get("NEW_API_KEY") or "").strip():
        raise SDKError("先填 API Key")
    saved = save_gateway(payload)
    _write_bridge()
    return public_gateway(saved)


def save_gateway_models(models: dict[str, Any]) -> dict[str, Any]:
    from . import youkou

    catalog = load_catalog_cache()
    picked = {
        "image": str((models or {}).get("image") or "").strip(),
        "video": str((models or {}).get("video") or "").strip(),
        "text": str((models or {}).get("text") or "").strip(),
    }
    if not any(picked.values()):
        raise SDKError("请先从目录里选择要对接的模型")
    for kind, model_id in picked.items():
        if not model_id:
            continue
        row = youkou.model_row(catalog, model_id)
        kinds = row.get("kinds") or []
        expected = "image" if kind == "image" else "video" if kind == "video" else "text"
        if expected not in kinds and row.get("kind") != expected:
            raise SDKError(f"{model_id} 的目录 endpoint 不支持{expected}")
    saved = save_gateway({"models": picked, "confirmed": True})
    _write_bridge()
    return public_gateway(saved)


def refresh_catalog() -> dict[str, Any]:
    from . import youkou

    table = youkou.fetch_directory(load_gateway())
    save_catalog_cache(table)
    current = load_gateway()
    models = dict(current.get("models") or {})
    changed = False
    for kind, model_id in list(models.items()):
        token = str(model_id or "").strip()
        if not token:
            continue
        try:
            youkou.model_row(table, token)
        except youkou.YoukouError:
            models[kind] = ""
            changed = True
    if changed:
        save_gateway({"models": models, "confirmed": bool(any(models.values()))})
        _write_bridge()
    return public_gateway()


def save_asset_bytes(data: bytes, ext: str, *, prefix: str = "c") -> dict[str, Any]:
    suffix = ext.lower()
    if suffix == ".jpeg":
        suffix = ".jpg"
    allowed = IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS
    if suffix not in allowed:
        raise SDKError("只支持图片、MP4 视频或常见音频")
    if len(data) > 40 * 1024 * 1024:
        raise SDKError("文件不能超过 40MB")
    asset_id = new_id(prefix)
    dest = assets_dir() / f"{asset_id}{suffix}"
    dest.write_bytes(data)
    return {
        "id": asset_id,
        "ext": suffix,
        "path": str(dest),
        "size": dest.stat().st_size,
    }


def save_upload(upload, *, prefix: str = "c") -> dict[str, Any]:
    filename = str(getattr(upload, "filename", "") or "file.png")
    ext = Path(filename).suffix.lower() or ".png"
    data = upload.read()
    if not data:
        raise SDKError("文件是空的")
    return save_asset_bytes(data, ext, prefix=prefix)


def save_downloaded(src: Path, *, prefix: str, kind: str) -> dict[str, Any]:
    ext = src.suffix.lower()
    if kind == "video" and ext not in VIDEO_EXTS:
        ext = ".mp4"
    if kind == "image" and ext not in IMAGE_EXTS:
        ext = ".png"
    return save_asset_bytes(src.read_bytes(), ext, prefix=prefix)


def asset_path(asset_id: str) -> Path:
    token = str(asset_id or "").strip()
    if not token or "/" in token or "\\" in token or ".." in token:
        raise SDKError("资源无效")
    matches = list(assets_dir().glob(f"{token}.*"))
    if not matches:
        raise SDKError("找不到这个文件")
    return matches[0]


def delete_asset_file(asset_id: str) -> None:
    try:
        path = asset_path(asset_id)
    except SDKError:
        return
    path.unlink(missing_ok=True)


def asset_url(asset_id: str) -> str:
    token = str(asset_id or "").strip()
    return f"/api/canvas/assets/{token}" if token else ""


def list_boards() -> list[dict[str, Any]]:
    with LOCK:
        rows = _load_list("boards.json")
        if rows:
            return rows
        board = _blank_board("画布 1")
        _save_list("boards.json", [board])
        return [board]


def _blank_board(name: str) -> dict[str, Any]:
    stamp = now_iso()
    return {
        "id": new_id("b"),
        "name": name,
        "pan_x": 48,
        "pan_y": 48,
        "zoom": 1,
        "nodes": [],
        "edges": [],
        "created_at": stamp,
        "updated_at": stamp,
    }


def get_board(board_id: str) -> dict[str, Any]:
    token = str(board_id or "").strip()
    for row in list_boards():
        if str(row.get("id")) == token:
            return json.loads(json.dumps(row))
    raise SDKError("没有这块画布")


def upsert_board(board: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        rows = list_boards()
        board["updated_at"] = now_iso()
        found = False
        for index, row in enumerate(rows):
            if str(row.get("id")) == str(board.get("id")):
                rows[index] = board
                found = True
                break
        if not found:
            rows.insert(0, board)
        _save_list("boards.json", rows, limit=40)
        return json.loads(json.dumps(board))


def create_board(name: str = "") -> dict[str, Any]:
    rows = list_boards()
    label = str(name or "").strip() or f"画布 {len(rows) + 1}"
    board = _blank_board(label)
    return upsert_board(board)


def delete_board(board_id: str) -> None:
    token = str(board_id or "").strip()
    with LOCK:
        rows = [row for row in list_boards() if str(row.get("id")) != token]
        if not rows:
            rows = [_blank_board("画布 1")]
        _save_list("boards.json", rows, limit=40)


def rename_board(board_id: str, name: str) -> dict[str, Any]:
    board = get_board(board_id)
    label = str(name or "").strip()
    if not label:
        raise SDKError("先写画布名称")
    board["name"] = label[:40]
    return upsert_board(board)


NODE_SIZE = {
    "text": (280, 120),
    "image": (280, 240),
    "video": (320, 200),
    "audio": (280, 96),
    "panorama": (420, 180),
    "director": (300, 220),
    "config": (280, 180),
}


def _clean_meta(raw: Any) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    try:
        count = int(data.get("count") or 1)
    except (TypeError, ValueError):
        count = 1
    return {
        "prompt": str(data.get("prompt") or "")[:4000],
        "model": str(data.get("model") or "")[:80],
        "size": str(data.get("size") or "")[:20],
        "quality": str(data.get("quality") or "")[:20],
        "camera": str(data.get("camera") or "")[:80],
        "lens": str(data.get("lens") or "")[:80],
        "aperture": str(data.get("aperture") or "")[:20],
        "count": max(1, min(4, count)),
        "mode": str(data.get("mode") or "")[:20],
    }


def _clean_node(item: dict[str, Any], *, new: bool = False) -> dict[str, Any] | None:
    kind = str(item.get("kind") or "")
    if kind not in NODE_KINDS:
        return None
    width, height = NODE_SIZE.get(kind, (240, 80))
    return {
        "id": new_id("n") if new else str(item.get("id") or new_id("n")),
        "kind": kind,
        "title": str(item.get("title") or "")[:40],
        "x": float(item.get("x") or 0),
        "y": float(item.get("y") or 0),
        "w": max(80, float(item.get("w") or width)),
        "h": max(48, float(item.get("h") or height)),
        "text": str(item.get("text") or "")[:4000],
        "asset_id": str(item.get("asset_id") or ""),
        "meta": _clean_meta(item.get("meta")),
    }


def _clean_edges(rows: Any, node_ids: set[str]) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    items = rows if isinstance(rows, list) else []
    for item in items[:200]:
        if not isinstance(item, dict):
            continue
        src = str(item.get("from") or item.get("source") or "").strip()
        dst = str(item.get("to") or item.get("target") or "").strip()
        if src not in node_ids or dst not in node_ids or src == dst:
            continue
        pair = (src, dst)
        if pair in seen:
            continue
        seen.add(pair)
        cleaned.append({
            "id": str(item.get("id") or new_id("e")),
            "from": src,
            "to": dst,
        })
    return cleaned


def save_board_layout(board_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    board = get_board(board_id)
    if "pan_x" in payload:
        board["pan_x"] = float(payload.get("pan_x") or 0)
    if "pan_y" in payload:
        board["pan_y"] = float(payload.get("pan_y") or 0)
    if "zoom" in payload:
        zoom = float(payload.get("zoom") or 1)
        board["zoom"] = max(0.2, min(2.5, zoom))
    if "nodes" in payload:
        nodes = payload.get("nodes") if isinstance(payload.get("nodes"), list) else []
        cleaned = []
        for item in nodes[:MAX_NODES]:
            if not isinstance(item, dict):
                continue
            node = _clean_node(item)
            if node:
                cleaned.append(node)
        board["nodes"] = cleaned
    node_ids = {str(item.get("id")) for item in board.get("nodes") or []}
    if "edges" in payload or "nodes" in payload:
        edges = payload.get("edges") if "edges" in payload else board.get("edges") or []
        board["edges"] = _clean_edges(edges, node_ids)
    return upsert_board(board)


def add_node(board_id: str, node: dict[str, Any]) -> dict[str, Any]:
    board = get_board(board_id)
    nodes = list(board.get("nodes") or [])
    if len(nodes) >= MAX_NODES:
        raise SDKError("这块画布卡片太多了，先删几张")
    item = _clean_node(node, new=True)
    if not item:
        raise SDKError("不支持这种节点")
    width, height = NODE_SIZE.get(item["kind"], (240, 80))
    if not node.get("w"):
        item["w"] = width
    if not node.get("h"):
        item["h"] = height
    if not item["x"] and not item["y"]:
        item["x"] = 80 + (len(nodes) % 4) * 36
        item["y"] = 80 + (len(nodes) % 4) * 28
    nodes.append(item)
    board["nodes"] = nodes
    return upsert_board(board)


def attach_node_asset(board_id: str, node_id: str, asset_id: str) -> dict[str, Any]:
    board = get_board(board_id)
    token = str(node_id or "").strip()
    found = False
    for node in board.get("nodes") or []:
        if str(node.get("id")) == token:
            node["asset_id"] = str(asset_id or "")
            found = True
            break
    if not found:
        raise SDKError("没有这个节点")
    return upsert_board(board)


def public_node(node: dict[str, Any]) -> dict[str, Any]:
    asset_id = str(node.get("asset_id") or "")
    return {
        "id": node.get("id"),
        "kind": node.get("kind"),
        "title": node.get("title") or "",
        "x": node.get("x") or 0,
        "y": node.get("y") or 0,
        "w": node.get("w") or 240,
        "h": node.get("h") or 80,
        "text": node.get("text") or "",
        "asset_id": asset_id,
        "url": asset_url(asset_id),
        "meta": _clean_meta(node.get("meta")),
    }


def public_board(board: dict[str, Any]) -> dict[str, Any]:
    nodes = [public_node(item) for item in board.get("nodes") or []]
    ids = {str(item.get("id")) for item in nodes}
    return {
        "id": board.get("id"),
        "name": board.get("name") or "画布",
        "pan_x": board.get("pan_x") or 0,
        "pan_y": board.get("pan_y") or 0,
        "zoom": board.get("zoom") or 1,
        "nodes": nodes,
        "edges": _clean_edges(board.get("edges") or [], ids),
        "created_at": board.get("created_at") or "",
        "updated_at": board.get("updated_at") or "",
    }


def public_board_meta(board: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": board.get("id"),
        "name": board.get("name") or "画布",
        "updated_at": board.get("updated_at") or "",
        "nodes": len(board.get("nodes") or []),
        "edges": len(board.get("edges") or []),
        "created_at": board.get("created_at") or "",
    }


def delete_all_boards() -> dict[str, Any]:
    with LOCK:
        board = _blank_board("画布 1")
        _save_list("boards.json", [board], limit=40)
        return json.loads(json.dumps(board))


def import_board(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise SDKError("画布文件无效")
    name = str(payload.get("name") or payload.get("title") or "导入画布").strip()[:40] or "导入画布"
    board = _blank_board(name)
    cleaned = []
    for item in (payload.get("nodes") or [])[:MAX_NODES]:
        if not isinstance(item, dict):
            continue
        node = _clean_node(item)
        if node:
            cleaned.append(node)
    board["nodes"] = cleaned
    ids = {str(item.get("id")) for item in cleaned}
    board["edges"] = _clean_edges(payload.get("edges") or [], ids)
    if "pan_x" in payload:
        board["pan_x"] = float(payload.get("pan_x") or 0)
    if "pan_y" in payload:
        board["pan_y"] = float(payload.get("pan_y") or 0)
    if "zoom" in payload:
        board["zoom"] = max(0.2, min(2.5, float(payload.get("zoom") or 1)))
    return upsert_board(board)


def export_board(board_id: str) -> dict[str, Any]:
    return public_board(get_board(board_id))


def _prompt_row(item: dict[str, Any]) -> dict[str, str]:
    return {
        "id": str(item.get("id") or new_id("p")),
        "title": str(item.get("title") or "未命名")[:40],
        "body": str(item.get("body") or item.get("prompt") or "")[:4000],
        "created_at": str(item.get("created_at") or now_iso()),
    }


def list_prompts() -> list[dict[str, str]]:
    with LOCK:
        rows = [_prompt_row(item) for item in _load_list("prompts.json") if isinstance(item, dict)]
        if rows:
            return rows
        seeded = [_prompt_row({**item, "created_at": now_iso()}) for item in SEED_PROMPTS]
        _save_list("prompts.json", seeded)
        return seeded


def add_prompt(title: str, body: str) -> dict[str, str]:
    text = str(body or "").strip()
    if not text:
        raise SDKError("先写提示词")
    row = _prompt_row({
        "id": new_id("p"),
        "title": str(title or "").strip() or text[:18],
        "body": text,
        "created_at": now_iso(),
    })
    with LOCK:
        rows = list_prompts()
        rows.insert(0, row)
        _save_list("prompts.json", rows, limit=200)
        return row


def delete_prompt(prompt_id: str) -> None:
    token = str(prompt_id or "").strip()
    with LOCK:
        rows = [row for row in list_prompts() if str(row.get("id")) != token]
        _save_list("prompts.json", rows, limit=200)


def list_categories() -> list[dict[str, str]]:
    with LOCK:
        rows = _load_list("categories.json")
        cleaned = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            cleaned.append({
                "id": str(item.get("id") or new_id("c")),
                "name": name[:20],
            })
        if cleaned:
            return cleaned
        seeded = [
            {"id": "cat-cover", "name": "封面"},
            {"id": "cat-product", "name": "产品"},
            {"id": "cat-scene", "name": "场景"},
        ]
        _save_list("categories.json", seeded)
        return seeded


def add_category(name: str) -> dict[str, str]:
    label = str(name or "").strip()[:20]
    if not label:
        raise SDKError("先写分类名")
    row = {"id": new_id("c"), "name": label}
    with LOCK:
        rows = list_categories()
        rows.append(row)
        _save_list("categories.json", rows, limit=40)
        return row


def delete_category(category_id: str) -> None:
    token = str(category_id or "").strip()
    with LOCK:
        rows = [row for row in list_categories() if str(row.get("id")) != token]
        _save_list("categories.json", rows, limit=40)


def list_library() -> list[dict[str, Any]]:
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for kind in ("image", "video"):
        for job in list_jobs(kind):
            asset_id = str(job.get("asset_id") or "")
            if not asset_id:
                continue
            seen.add(asset_id)
            rows.append({
                "id": asset_id,
                "kind": kind,
                "url": asset_url(asset_id),
                "prompt": job.get("prompt") or "",
                "created_at": job.get("created_at") or "",
            })
    for path in sorted(assets_dir().iterdir(), key=lambda item: item.stat().st_mtime, reverse=True):
        if not path.is_file() or path.name.startswith("tmp-"):
            continue
        asset_id = path.stem
        if asset_id in seen:
            continue
        ext = path.suffix.lower()
        kind = "image" if ext in IMAGE_EXTS else "video" if ext in VIDEO_EXTS else "audio" if ext in AUDIO_EXTS else ""
        if not kind:
            continue
        rows.append({
            "id": asset_id,
            "kind": kind,
            "url": asset_url(asset_id),
            "prompt": path.name,
            "created_at": "",
        })
    return rows[:120]


def list_jobs(kind: str) -> list[dict[str, Any]]:
    name = "images.json" if kind == "image" else "videos.json"
    with LOCK:
        return _load_list(name)


def get_job(job_id: str) -> dict[str, Any]:
    token = str(job_id or "").strip()
    for kind in ("image", "video"):
        for row in list_jobs(kind):
            if str(row.get("id")) == token:
                return json.loads(json.dumps(row))
    raise SDKError("没有这条记录")


def upsert_job(job: dict[str, Any]) -> dict[str, Any]:
    kind = "image" if job.get("kind") == "image" else "video"
    name = "images.json" if kind == "image" else "videos.json"
    with LOCK:
        rows = _load_list(name)
        job["updated_at"] = now_iso()
        found = False
        for index, row in enumerate(rows):
            if str(row.get("id")) == str(job.get("id")):
                rows[index] = job
                found = True
                break
        if not found:
            rows.insert(0, job)
        _save_list(name, rows)
        return json.loads(json.dumps(job))


def patch_job(job_id: str, **fields: Any) -> dict[str, Any]:
    job = get_job(job_id)
    job.update(fields)
    return upsert_job(job)


def delete_job(job_id: str) -> None:
    token = str(job_id or "").strip()
    job = get_job(token)
    asset_id = str(job.get("asset_id") or "").strip()
    node_id = str(job.get("node_id") or "").strip()
    board_id = str(job.get("board_id") or "").strip()
    kind = "image" if job.get("kind") == "image" else "video"
    name = "images.json" if kind == "image" else "videos.json"
    with LOCK:
        rows = [row for row in _load_list(name) if str(row.get("id")) != token]
        _save_list(name, rows)
        if asset_id or node_id:
            boards = list_boards()
            changed = False
            for board in boards:
                if board_id and str(board.get("id") or "") != board_id:
                    continue
                nodes = []
                dropped = False
                for node in board.get("nodes") or []:
                    node_asset = str(node.get("asset_id") or "").strip()
                    this_id = str(node.get("id") or "").strip()
                    if asset_id and node_asset == asset_id:
                        dropped = True
                        continue
                    if not asset_id and node_id and this_id == node_id:
                        dropped = True
                        continue
                    nodes.append(node)
                if dropped:
                    board["nodes"] = nodes
                    board["updated_at"] = now_iso()
                    changed = True
            if changed:
                _save_list("boards.json", boards, limit=40)
    if asset_id:
        delete_asset_file(asset_id)


def delete_jobs(job_ids: list[str]) -> None:
    for token in job_ids:
        try:
            delete_job(str(token or "").strip())
        except SDKError:
            continue


def public_job(job: dict[str, Any]) -> dict[str, Any]:
    asset_id = str(job.get("asset_id") or "")
    return {
        "id": job.get("id"),
        "kind": job.get("kind") or "image",
        "prompt": job.get("prompt") or "",
        "size": job.get("size") or "",
        "quality": job.get("quality") or "",
        "model": job.get("model") or "",
        "api_mode": job.get("api_mode") or "",
        "category": job.get("category") or "",
        "duration": job.get("duration") if job.get("duration") not in (None, "") else "",
        "status": job.get("status") or "idle",
        "message": job.get("message") or "",
        "asset_id": asset_id,
        "url": asset_url(asset_id),
        "task_id": job.get("task_id") or "",
        "request_id": job.get("request_id") or "",
        "board_id": job.get("board_id") or "",
        "node_id": job.get("node_id") or "",
        "created_at": job.get("created_at") or "",
        "updated_at": job.get("updated_at") or "",
    }


def busy_count() -> int:
    n = 0
    for kind in ("image", "video"):
        for row in list_jobs(kind):
            if str(row.get("status") or "") in {"pending", "running"}:
                n += 1
    return n


def stats() -> dict[str, int]:
    images = list_jobs("image")
    videos = list_jobs("video")
    return {
        "boards": len(list_boards()),
        "images": sum(1 for row in images if row.get("asset_id")),
        "videos": sum(1 for row in videos if row.get("asset_id")),
        "busy": busy_count(),
    }
