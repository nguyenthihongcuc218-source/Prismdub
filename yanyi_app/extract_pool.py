"""抖音提取后的本地素材池，勾选后导入去水印。"""

from __future__ import annotations

import json
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import DATA_DIR, DOWNLOAD_DIR, ensure_dirs
from .douyin import collect_douyin_urls, download_video
from .errors import SDKError

EXTRACT_DIR = DOWNLOAD_DIR / "extracted"
EXTRACT_PATH = DATA_DIR / "extracted.json"
_lock = threading.Lock()
_batches: dict[str, dict[str, Any]] = {}


def ensure_extract_dir() -> Path:
    ensure_dirs()
    EXTRACT_DIR.mkdir(parents=True, exist_ok=True)
    return EXTRACT_DIR


def _load() -> list[dict[str, Any]]:
    ensure_extract_dir()
    if not EXTRACT_PATH.exists():
        return []
    try:
        data = json.loads(EXTRACT_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict) and item.get("id")]


def _save(items: list[dict[str, Any]]) -> None:
    ensure_extract_dir()
    tmp = EXTRACT_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(items[:200], ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(EXTRACT_PATH)


def list_extracted() -> list[dict[str, Any]]:
    with _lock:
        items = _load()
        keep: list[dict[str, Any]] = []
        changed = False
        for item in items:
            path = Path(str(item.get("path") or ""))
            if path.is_file():
                item.pop("missing", None)
                item["size"] = path.stat().st_size
                keep.append(item)
            else:
                changed = True
        if changed:
            _save(keep)
        return [dict(item) for item in keep]


def get_extracted(item_id: str) -> dict[str, Any] | None:
    item_id = str(item_id or "").strip()
    if not item_id:
        return None
    for item in list_extracted():
        if item.get("id") == item_id:
            return item
    return None


def _safe_export_name(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_ ." else "_" for ch in (name or "").strip())
    cleaned = cleaned.strip(" ._") or "douyin"
    return cleaned[:80]


def _unique_export_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for index in range(2, 1000):
        candidate = path.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
    return path.with_name(f"{stem}_{uuid.uuid4().hex[:6]}{suffix}")


def _export_filename(item: dict[str, Any], src: Path) -> str:
    suffix = src.suffix or ".mp4"
    title = str(item.get("title") or "").strip()
    if title:
        return f"{_safe_export_name(title)}{suffix}"
    raw = str(item.get("name") or "").strip() or src.name
    stem = Path(raw).stem or src.stem
    return f"{_safe_export_name(stem)}{suffix}"


def export_extracted(ids: list[str] | tuple[str, ...], dest_dir: Path) -> dict[str, Any]:
    """Copy extracted videos into the user download folder with readable names."""
    tokens: list[str] = []
    seen: set[str] = set()
    for raw in ids or []:
        token = str(raw or "").strip()
        if not token or token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    if not tokens:
        raise SDKError("先勾选要下载的视频")

    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    saved: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for item_id in tokens:
        item = get_extracted(item_id)
        if not item:
            errors.append({"id": item_id, "error": "提取记录不存在"})
            continue
        src = Path(str(item.get("path") or ""))
        if not src.is_file():
            errors.append({"id": item_id, "error": "视频文件丢失"})
            continue
        target = dest / _export_filename(item, src)
        try:
            src_key = src.resolve()
            if target.exists() and target.resolve() == src_key:
                saved.append({"id": item_id, "path": str(src_key), "name": src.name, "copied": False})
                continue
            target = _unique_export_path(target)
            if target.resolve() == src_key:
                saved.append({"id": item_id, "path": str(src_key), "name": src.name, "copied": False})
                continue
            shutil.copy2(src, target)
            saved.append({"id": item_id, "path": str(target.resolve()), "name": target.name, "copied": True})
        except OSError as exc:
            errors.append({"id": item_id, "error": f"保存失败：{exc}"})
    if not saved:
        raise SDKError(errors[0]["error"] if errors else "保存失败")
    return {"saved": saved, "errors": errors, "dir": str(dest.resolve())}


def _add_record(record: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        items = _load()
        items.insert(0, record)
        _save(items)
    return dict(record)


def remember_extracted(
    *,
    path: Path,
    url: str = "",
    title: str = "",
    duration: float = 0,
    item_id: str = "",
) -> dict[str, Any]:
    src = Path(path)
    if not src.is_file():
        raise SDKError("视频文件不存在")
    record = {
        "id": str(item_id or "").strip() or uuid.uuid4().hex[:12],
        "url": str(url or "").strip(),
        "name": src.name,
        "title": str(title or "").strip() or src.stem,
        "path": str(src.resolve()),
        "size": src.stat().st_size,
        "thumbnail": "",
        "duration": duration or 0,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "status": "done",
    }
    return _add_record(record)


def public_extracted(item: dict[str, Any] | None) -> dict[str, Any]:
    row = dict(item or {})
    return {
        "id": str(row.get("id") or ""),
        "title": str(row.get("title") or row.get("name") or "抖音视频"),
        "name": str(row.get("name") or ""),
        "duration": row.get("duration") or 0,
        "size": row.get("size") or 0,
        "created_at": str(row.get("created_at") or ""),
    }


def start_extract_batch(text: str) -> dict[str, Any]:
    urls = collect_douyin_urls(text)
    if not urls:
        raise SDKError("没有识别到抖音链接。请粘贴 v.douyin.com 分享口令或完整链接。")
    urls = urls[:20]
    batch_id = uuid.uuid4().hex[:10]
    items = [
        {
            "id": uuid.uuid4().hex[:12],
            "url": url,
            "status": "queued",
            "percent": 0,
            "name": "",
            "title": "",
            "error": "",
            "path": "",
            "size": 0,
        }
        for url in urls
    ]
    with _lock:
        _batches[batch_id] = {"id": batch_id, "items": items, "done": False}
    threading.Thread(target=_run_batch, args=(batch_id,), daemon=True).start()
    return {"batch_id": batch_id, "count": len(items)}


def get_extract_batch(batch_id: str) -> dict[str, Any] | None:
    with _lock:
        batch = _batches.get(str(batch_id or "").strip())
        if not batch:
            return None
        return {
            "id": batch["id"],
            "done": bool(batch.get("done")),
            "items": [dict(item) for item in batch.get("items") or []],
        }


def _run_batch(batch_id: str) -> None:
    with _lock:
        batch = _batches.get(batch_id)
        items = list(batch.get("items") or []) if batch else []
    dest = ensure_extract_dir()
    for item in items:
        with _lock:
            item["status"] = "downloading"
            item["percent"] = 1

        def on_progress(percent: int, current=item) -> None:
            with _lock:
                current["percent"] = max(1, min(99, int(percent)))

        meta: dict[str, Any] = {}
        try:
            path = download_video(item["url"], dest, progress_callback=on_progress, meta=meta)
            title = str(meta.get("title") or "").strip() or path.stem
            record = {
                "id": item["id"],
                "url": item["url"],
                "name": path.name,
                "title": title,
                "path": str(path.resolve()),
                "size": path.stat().st_size if path.is_file() else 0,
                "thumbnail": str(meta.get("thumbnail") or ""),
                "duration": meta.get("duration") or 0,
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "status": "done",
            }
            _add_record(record)
            with _lock:
                item.update({
                    "status": "done",
                    "percent": 100,
                    "name": record["name"],
                    "title": title,
                    "path": record["path"],
                    "size": record["size"],
                    "error": "",
                })
        except Exception as exc:
            with _lock:
                item["status"] = "error"
                item["percent"] = 0
                item["error"] = str(exc)
    with _lock:
        if batch_id in _batches:
            _batches[batch_id]["done"] = True
