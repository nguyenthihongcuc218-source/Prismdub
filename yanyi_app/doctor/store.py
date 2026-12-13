"""账号医生任务落盘。"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from ..paths import app_dir

LOCK = threading.RLock()
KEEP = 30


def doctor_dir() -> Path:
    path = app_dir() / "data" / "doctor"
    path.mkdir(parents=True, exist_ok=True)
    return path


def jobs_path() -> Path:
    return doctor_dir() / "jobs.json"


def job_dir(job_id: str) -> Path:
    path = doctor_dir() / "jobs" / str(job_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def frames_dir(job_id: str) -> Path:
    path = job_dir(job_id) / "frames"
    path.mkdir(parents=True, exist_ok=True)
    return path


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _read_jobs() -> list[dict[str, Any]]:
    path = jobs_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [row for row in data if isinstance(row, dict) and row.get("id")] if isinstance(data, list) else []


def _write_jobs(rows: list[dict[str, Any]]) -> None:
    tmp = jobs_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(rows[:KEEP], ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(jobs_path())


def list_jobs() -> list[dict[str, Any]]:
    with LOCK:
        return [dict(row) for row in _read_jobs()]


def get_job(job_id: str) -> dict[str, Any] | None:
    job_id = str(job_id or "").strip()
    if not job_id:
        return None
    for row in list_jobs():
        if row.get("id") == job_id:
            return row
    return None


def upsert_job(job: dict[str, Any]) -> dict[str, Any]:
    row = dict(job)
    row["updated_at"] = now_iso()
    with LOCK:
        items = [item for item in _read_jobs() if item.get("id") != row.get("id")]
        items.insert(0, row)
        _write_jobs(items)
    return dict(row)


DEFAULT_SETTINGS: dict[str, Any] = {
    "api_key": "",
    "base_url": "https://api.apimart.ai",
    "model": "gemini-3.7-flash",
    "tikhub_key": "",
}


def settings_path() -> Path:
    return doctor_dir() / "settings.json"


def load_settings() -> dict[str, Any]:
    with LOCK:
        settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        path = settings_path()
        if not path.is_file():
            return settings
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return settings
        if not isinstance(raw, dict):
            return settings
        if raw.get("api_key") or raw.get("apiKey"):
            settings["api_key"] = str(raw.get("api_key") or raw.get("apiKey") or "").strip()
        if raw.get("base_url") or raw.get("baseUrl"):
            settings["base_url"] = str(raw.get("base_url") or raw.get("baseUrl") or settings["base_url"]).rstrip("/")
        if raw.get("model"):
            settings["model"] = str(raw.get("model") or settings["model"]).strip() or settings["model"]
        if raw.get("tikhub_key") or raw.get("tikhubKey"):
            settings["tikhub_key"] = str(raw.get("tikhub_key") or raw.get("tikhubKey") or "").strip()
        return settings


def save_settings(data: dict[str, Any]) -> dict[str, Any]:
    with LOCK:
        current = load_settings()
        if "api_key" in data:
            current["api_key"] = str(data.get("api_key") or "").strip()
        if "base_url" in data:
            current["base_url"] = str(data.get("base_url") or current["base_url"]).strip().rstrip("/") or current["base_url"]
        if "model" in data:
            current["model"] = str(data.get("model") or current["model"]).strip() or current["model"]
        if "tikhub_key" in data:
            current["tikhub_key"] = str(data.get("tikhub_key") or "").strip()
        tmp = settings_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(settings_path())
        return current


def public_settings(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    row = dict(settings or load_settings())
    key = str(row.get("api_key") or "")
    tikhub = str(row.get("tikhub_key") or "")
    row["has_key"] = bool(key)
    row["api_key_mask"] = (key[:4] + "…" + key[-4:]) if len(key) > 10 else ("已保存" if key else "")
    row["has_tikhub"] = bool(tikhub)
    row["tikhub_key_mask"] = (tikhub[:4] + "…" + tikhub[-4:]) if len(tikhub) > 10 else ("已保存" if tikhub else "")
    row.pop("api_key", None)
    row.pop("tikhub_key", None)
    return row
