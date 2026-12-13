"""一比一复刻：本机任务、密钥、素材。"""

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
KEEP = 40
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}

DEFAULT_SETTINGS: dict[str, Any] = {
    "yike_key": "",
    "yike_endpoint": "https://yike.cn-shanghai.aliyuncs.com",
    "yike_model": "wan3.0-video",
    "default_model": "wan3.0-video",
    "yike_resolution": "1080P",
    "yike_duration": "auto",
    "ratio": "adaptive",
}

LEGACY_MODEL = {
    "wan": "wan3.0-video",
    "h3": "happyhorse-1.1",
    "aliyun:wan-3.0": "wan3.0-video",
}


def clone_dir() -> Path:
    path = app_dir() / "data" / "clone"
    path.mkdir(parents=True, exist_ok=True)
    return path


def jobs_dir() -> Path:
    path = clone_dir() / "jobs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def job_dir(job_id: str) -> Path:
    path = jobs_dir() / str(job_id)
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


def settings_path() -> Path:
    return clone_dir() / "settings.json"


def jobs_path() -> Path:
    return clone_dir() / "jobs.json"


def _migrate_settings(raw: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    model = str(settings.get("default_model") or "").strip()
    if model in LEGACY_MODEL:
        settings["default_model"] = LEGACY_MODEL[model]
    if not str(settings.get("yike_model") or "").strip():
        settings["yike_model"] = str(settings.get("default_model") or "wan3.0-video")
    if str(settings.get("yike_model") or "").strip() in LEGACY_MODEL:
        settings["yike_model"] = LEGACY_MODEL[str(settings.get("yike_model"))]
    if not str(settings.get("yike_resolution") or "").strip():
        fallback = str(raw.get("wan_resolution") or raw.get("h3_resolution") or "1080P").strip()
        if fallback in {"768P", "2K"}:
            fallback = "1080P" if fallback == "2K" else "720P"
        settings["yike_resolution"] = fallback or "1080P"
    return settings


def load_settings() -> dict[str, Any]:
    with LOCK:
        raw = _read_json(settings_path(), {})
        settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        if isinstance(raw, dict):
            for key in DEFAULT_SETTINGS:
                if raw.get(key) not in (None, ""):
                    settings[key] = str(raw.get(key) or "").strip()
            settings = _migrate_settings(raw, settings)
        return settings


def save_settings(data: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        disk = _read_json(settings_path(), {})
        if not isinstance(disk, dict):
            disk = {}
        current = load_settings()
        for key in DEFAULT_SETTINGS:
            if key in data and data.get(key) is not None:
                text = str(data.get(key) or "").strip()
                if key.endswith("_key") and not text:
                    continue
                current[key] = text or current[key]
        if current.get("default_model") in LEGACY_MODEL:
            current["default_model"] = LEGACY_MODEL[str(current.get("default_model"))]
        if current.get("yike_model") in LEGACY_MODEL:
            current["yike_model"] = LEGACY_MODEL[str(current.get("yike_model"))]
        disk.update(current)
        _write_json(settings_path(), disk)
        return current


def _mask(key: str) -> str:
    token = str(key or "").strip()
    if len(token) > 10:
        return token[:4] + "…" + token[-4:]
    return "已保存" if token else ""


def yike_creds() -> dict[str, str]:
    settings = load_settings()
    key = str(settings.get("yike_key") or "").strip() or str(os.environ.get("YIKE_API_KEY") or "").strip()
    if not key:
        raise SDKError("请在视频复刻设置中配置万镜一刻 API Key")
    from .yike import normalize_endpoint

    return {
        "api_key": key,
        "endpoint": normalize_endpoint(str(settings.get("yike_endpoint") or "")),
    }


def optional_youkou_creds() -> dict[str, str] | None:
    raw = _read_json(settings_path(), {})
    if not isinstance(raw, dict):
        raw = {}
    key = str(raw.get("youkou_key") or "").strip() or str(os.environ.get("NEW_API_KEY") or "").strip()
    base = str(raw.get("youkou_base") or "").strip()
    if not key:
        try:
            from ..canvas.store import load_gateway

            row = load_gateway()
            key = str(row.get("api_key") or "").strip()
            if not base:
                base = str(row.get("base_url") or "").strip()
        except Exception:
            key = ""
    if not key:
        return None
    try:
        from ..canvas.youkou import normalize_base_url

        return {"api_key": key, "base_url": normalize_base_url(base or "https://youkou.cc/v1")}
    except Exception:
        return None


def public_settings(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    row = dict(settings or load_settings())
    yike_key = str(row.get("yike_key") or "").strip() or str(os.environ.get("YIKE_API_KEY") or "").strip()
    row.pop("yike_key", None)
    row["has_yike"] = bool(yike_key)
    row["yike_key_mask"] = _mask(yike_key)
    from .yike import MODELS, normalize_endpoint, normalize_model, normalize_output_seconds, normalize_resolution, public_credit_rates

    row["yike_endpoint"] = normalize_endpoint(str(row.get("yike_endpoint") or ""))
    row["default_model"] = normalize_model(str(row.get("default_model") or row.get("yike_model") or ""))
    row["yike_model"] = normalize_model(str(row.get("yike_model") or row.get("default_model") or ""))
    row["yike_duration"] = normalize_output_seconds(row.get("yike_duration") or "auto", row["yike_model"])
    row["yike_resolution"] = normalize_resolution(str(row.get("yike_resolution") or "1080P"), row["yike_model"])
    row["models"] = [{"id": key, "label": value["label"]} for key, value in MODELS.items()]
    row["credit_rates"] = public_credit_rates()
    return row


def list_jobs() -> list[dict[str, Any]]:
    with LOCK:
        rows = _read_json(jobs_path(), [])
        return [dict(row) for row in rows if isinstance(row, dict) and row.get("id")] if isinstance(rows, list) else []


def get_job(job_id: str) -> dict[str, Any] | None:
    token = str(job_id or "").strip()
    if not token:
        return None
    for row in list_jobs():
        if row.get("id") == token:
            return row
    return None


def upsert_job(job: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        rows = _read_json(jobs_path(), [])
        if not isinstance(rows, list):
            rows = []
        token = str(job.get("id") or "").strip()
        if not token:
            raise SDKError("任务无效")
        job["updated_at"] = now_iso()
        found = False
        next_rows: list[dict[str, Any]] = []
        for row in rows:
            if isinstance(row, dict) and row.get("id") == token:
                next_rows.append(job)
                found = True
            elif isinstance(row, dict):
                next_rows.append(row)
        if not found:
            next_rows.insert(0, job)
        _write_json(jobs_path(), next_rows[:KEEP])
        return job


def patch_job(job_id: str, **fields: Any) -> dict[str, Any]:
    job = get_job(job_id)
    if not job:
        raise SDKError("没有这条任务")
    job.update(fields)
    return upsert_job(job)


def delete_job(job_id: str) -> None:
    token = str(job_id or "").strip()
    with LOCK:
        rows = [row for row in list_jobs() if row.get("id") != token]
        _write_json(jobs_path(), rows)
    folder = jobs_dir() / token
    if folder.is_dir():
        import shutil

        shutil.rmtree(folder, ignore_errors=True)


def save_upload(upload, *, folder: Path, prefix: str, allowed: set[str], limit_mb: int) -> dict[str, Any]:
    filename = str(getattr(upload, "filename", "") or "file")
    ext = Path(filename).suffix.lower()
    if ext == ".jpeg":
        ext = ".jpg"
    if ext not in allowed:
        raise SDKError("文件格式不支持")
    folder.mkdir(parents=True, exist_ok=True)
    asset_id = new_id(prefix)
    dest = folder / f"{asset_id}{ext}"
    upload.save(dest)
    size = dest.stat().st_size
    if size > limit_mb * 1024 * 1024:
        dest.unlink(missing_ok=True)
        raise SDKError(f"文件不能超过 {limit_mb}MB")
    return {
        "id": asset_id,
        "name": Path(filename).name,
        "ext": ext,
        "path": str(dest),
        "size": size,
    }


def copy_local_video(src: Path, folder: Path) -> dict[str, Any]:
    import shutil

    ext = src.suffix.lower()
    if ext not in VIDEO_EXTS:
        raise SDKError("只支持常见视频格式")
    if not src.is_file():
        raise SDKError("视频不存在")
    if src.stat().st_size > 600 * 1024 * 1024:
        raise SDKError("视频不能超过 600MB")
    folder.mkdir(parents=True, exist_ok=True)
    asset_id = new_id("src")
    dest = folder / f"{asset_id}{ext if ext == '.mp4' else '.mp4'}"
    if ext == ".mp4":
        shutil.copy2(src, dest)
    else:
        dest = folder / f"{asset_id}{ext}"
        shutil.copy2(src, dest)
    return {
        "id": asset_id,
        "name": src.name,
        "ext": dest.suffix.lower(),
        "path": str(dest),
        "size": dest.stat().st_size,
    }
