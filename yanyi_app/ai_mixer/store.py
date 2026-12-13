"""AI 混剪任务落盘。与随机混剪 prefs.json 分离。"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from ..paths import app_dir
from .sentences import SCHEMA_VERSION, TASK_TYPE

_LOCK = threading.RLock()


def root() -> Path:
    path = app_dir() / "data" / "ai_mixer"
    path.mkdir(parents=True, exist_ok=True)
    return path


def jobs_dir() -> Path:
    path = root() / "jobs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def job_dir(job_id: str) -> Path:
    path = jobs_dir() / str(job_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def default_prefs() -> dict[str, Any]:
    return {
        "enabled": True,
        "material_dir": "",
        "output_dir": "",
        "count": 5,
        "asr_model": "qwen-audio-3.0-asr-flash-filetrans",
        "plan_model": "qwen-plus",
    }


def load_prefs() -> dict[str, Any]:
    path = root() / "prefs.json"
    prefs = default_prefs()
    raw: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw = loaded
        except (OSError, json.JSONDecodeError):
            raw = {}
    for key in ("enabled", "material_dir", "output_dir", "asr_model", "plan_model"):
        if key in raw:
            prefs[key] = raw[key]
    try:
        prefs["count"] = max(1, min(99, int(raw.get("count") or prefs["count"] or 5)))
    except (TypeError, ValueError):
        prefs["count"] = 5
    prefs["enabled"] = bool(prefs.get("enabled", True))
    prefs["material_dir"] = str(prefs.get("material_dir") or "")
    prefs["output_dir"] = str(prefs.get("output_dir") or "")
    prefs["asr_model"] = str(prefs.get("asr_model") or "qwen-audio-3.0-asr-flash-filetrans").strip() or "qwen-audio-3.0-asr-flash-filetrans"
    prefs["plan_model"] = "qwen-plus"
    return prefs


def save_prefs(data: dict[str, Any]) -> dict[str, Any]:
    prefs = load_prefs()
    if "enabled" in data:
        prefs["enabled"] = bool(data.get("enabled"))
    for key in ("material_dir", "output_dir", "asr_model"):
        if key in data:
            prefs[key] = str(data.get(key) or "").strip()
    prefs["plan_model"] = "qwen-plus"
    if "count" in data:
        try:
            prefs["count"] = max(1, min(99, int(data.get("count") or 5)))
        except (TypeError, ValueError):
            prefs["count"] = 5
    (root() / "prefs.json").write_text(json.dumps(prefs, ensure_ascii=False, indent=2), encoding="utf-8")
    return prefs


def blank_job() -> dict[str, Any]:
    return {
        "id": "",
        "task_type": TASK_TYPE,
        "schema_version": SCHEMA_VERSION,
        "status": "idle",
        "phase": "idle",
        "running": False,
        "cancel": False,
        "message": "",
        "error": "",
        "created_at": "",
        "updated_at": "",
        "material_dir": "",
        "output_dir": "",
        "output_path": "",
        "count": 5,
        "modules": [],
        "groups": {},
        "videos": [],
        "segments": [],
        "combos": [],
        "items": [],
        "skipped": 0,
        "current": 0,
        "total": 0,
        "done": 0,
        "failed": 0,
        "ffmpeg": False,
        "logs": [],
        "asr_model": "qwen-audio-3.0-asr-flash-filetrans",
        "plan_model": "qwen-plus",
        "plan": {},
    }


def _job_path(job_id: str) -> Path:
    return job_dir(job_id) / "job.json"


def save_job(job: dict[str, Any]) -> dict[str, Any]:
    job = dict(job)
    job["updated_at"] = _now()
    job["task_type"] = TASK_TYPE
    job["schema_version"] = SCHEMA_VERSION
    path = _job_path(str(job.get("id") or ""))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return job


def load_job(job_id: str) -> dict[str, Any] | None:
    path = _job_path(str(job_id or ""))
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if str(data.get("task_type") or "") and str(data.get("task_type")) != TASK_TYPE:
        return None
    return data


def create_job(fields: dict[str, Any]) -> dict[str, Any]:
    job = blank_job()
    job["id"] = uuid.uuid4().hex[:12]
    job["created_at"] = _now()
    job.update({k: v for k, v in fields.items() if k in job})
    job["id"] = job["id"] or uuid.uuid4().hex[:12]
    return save_job(job)


def list_jobs(limit: int = 20) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted(jobs_dir().glob("*/job.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and str(data.get("task_type") or TASK_TYPE) == TASK_TYPE:
            rows.append(data)
        if len(rows) >= limit:
            break
    return rows


def append_log(job: dict[str, Any], text: str) -> None:
    logs = list(job.get("logs") or [])
    logs.append({"at": datetime.now().strftime("%H:%M:%S"), "text": str(text)[:240]})
    job["logs"] = logs[-40:]


def public_job(job: dict[str, Any] | None) -> dict[str, Any]:
    row = json.loads(json.dumps(job or blank_job()))
    row.pop("cancel", None)
    segs = list(row.get("segments") or [])
    row["segment_count"] = len(segs)
    if len(segs) > 80:
        row["segments"] = segs[:80]
    row.pop("combos", None)
    return row
