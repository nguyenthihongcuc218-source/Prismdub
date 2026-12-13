"""配音素材池：去水印成片或直接上传的视频，供翻译配音选用。"""

from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .config import DATA_DIR, DOWNLOAD_DIR, ensure_dirs
from .errors import SDKError
from .service import VIDEO_SUFFIXES

READY_DIR = DOWNLOAD_DIR / "ready"
READY_PATH = DATA_DIR / "ready_assets.json"
READY_META_PATH = DATA_DIR / "ready_pool_meta.json"
LIBRARY_KEEP_DAYS = 3
_lock = threading.Lock()


def ensure_ready_dirs() -> None:
    ensure_dirs()
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    READY_DIR.mkdir(parents=True, exist_ok=True)


def check_pool_writable() -> None:
    """素材池不可读/写时抛异常，供调用方在做重活之前提前发现。"""
    with _lock:
        items = _load()
        _save(items)


def _backup_corrupt(path: Path) -> None:
    try:
        backup = path.with_name(f"{path.name}.corrupt.{int(time.time())}.bak")
        if path.is_file():
            shutil.copy2(path, backup)
    except OSError:
        pass


def _load() -> list[dict[str, Any]]:
    ensure_ready_dirs()
    if not READY_PATH.exists():
        return []
    try:
        data = json.loads(READY_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        _backup_corrupt(READY_PATH)
        raise SDKError("素材池索引已损坏，已备份原文件，未覆盖。请检查 data/ready_assets.json") from exc
    except OSError as exc:
        raise SDKError(f"无法读取素材池：{exc}") from exc
    if not isinstance(data, list):
        _backup_corrupt(READY_PATH)
        raise SDKError("素材池索引格式无效，已备份原文件，未覆盖。")
    return [item for item in data if isinstance(item, dict) and item.get("id")]


def _save(items: list[dict[str, Any]]) -> None:
    ensure_ready_dirs()
    tmp = READY_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(items[:300], ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(READY_PATH)


def pool_epoch() -> str:
    ensure_ready_dirs()
    if not READY_META_PATH.exists():
        return ""
    try:
        data = json.loads(READY_META_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("epoch") or "").strip()


def archive_ready_pool() -> int:
    """Hide the current dub list so a new wipe batch starts clean. Files stay on disk."""
    now = datetime.now().isoformat(timespec="seconds")
    changed = 0
    with _lock:
        items = _load()
        for item in items:
            if item.get("archived"):
                continue
            item["archived"] = True
            item["archived_at"] = now
            changed += 1
        if changed:
            _save(items)
        ensure_ready_dirs()
        READY_META_PATH.write_text(
            json.dumps({"epoch": now}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return changed


def _unlink_quiet(raw: str | Path | None) -> None:
    text = str(raw or "").strip()
    if not text:
        return
    try:
        Path(text).unlink(missing_ok=True)
    except OSError:
        pass


def _library_timestamp(item: dict[str, Any]) -> datetime | None:
    for key in ("dubbed_at", "created_at"):
        raw = str(item.get(key) or "").strip()
        if not raw:
            continue
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            continue
    return None


def purge_expired_library_assets(*, keep_days: int = LIBRARY_KEEP_DAYS) -> int:
    """Remove dubbed library rows older than keep_days and delete their output files."""
    cutoff = datetime.now() - timedelta(days=max(1, int(keep_days)))
    removed_files: list[str] = []
    removed = 0
    with _lock:
        items = _load()
        keep: list[dict[str, Any]] = []
        for item in items:
            if str(item.get("status") or "") != "dubbed":
                keep.append(item)
                continue
            ts = _library_timestamp(item)
            if ts is None or ts >= cutoff:
                keep.append(item)
                continue
            removed_files.extend(str(path) for path in (item.get("files") or []) if path)
            removed += 1
        if removed:
            _save(keep)
    for raw in removed_files:
        _unlink_quiet(raw)
    return removed


def _existing_video_path(item: dict[str, Any]) -> Path | None:
    """Prefer dubbed outputs in files[], then the wipe-ready source path."""
    for raw in list(item.get("files") or []) + [item.get("path")]:
        path = Path(str(raw or ""))
        if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES:
            return path
    return None


def list_ready_assets(*, include_submitted: bool = True, include_archived: bool = False) -> list[dict[str, Any]]:
    """List ready assets. Missing files stay in the catalog (marked), never auto-deleted."""
    with _lock:
        items = _load()
        changed = False
        for item in items:
            video = _existing_video_path(item)
            if video:
                if item.get("missing"):
                    item.pop("missing", None)
                    changed = True
                size = video.stat().st_size
                if item.get("size") != size:
                    item["size"] = size
                    changed = True
            else:
                if not item.get("missing"):
                    item["missing"] = True
                    changed = True
        if changed:
            _save(items)
        result = [dict(item) for item in items]
    if not include_archived:
        result = [item for item in result if not item.get("archived")]
    if not include_submitted:
        result = [item for item in result if str(item.get("status") or "ready") != "submitted"]
    return result


PENDING_DUB_STATUSES = {"ready", "failed"}
BUSY_DUB_STATUSES = {"submitted", "dubbing"}
# 与 jobs.ACTIVE_PHASES 对齐（另加 queued/strip 兼容）：阶段缺失会导致
# reclaim_stale_submitted 把正在配音的 submitted 打回 ready 造成重复提交。
# paused 明确排除在外：暂停期 submitted 必须打回 ready，等用户手动恢复。
ACTIVE_JOB_PHASES = {
    "queued",
    "preparing",
    "extracting",
    "wiping",
    "transcribing",
    "translating",
    "dubbing",
    "rendering",
    # 兼容历史 jobs.json 里的旧阶段名（uploading/creating/polling/downloading 等），
    # 避免重启后把旧任务误判为僵尸而错误回收
    "uploading",
    "creating",
    "polling",
    "downloading",
    "synthesizing",
    "muxing",
}


def list_pending_ready_assets() -> list[dict[str, Any]]:
    """Assets that still need dubbing and whose files still exist."""
    return [
        item
        for item in list_ready_assets(include_submitted=True, include_archived=False)
        if str(item.get("status") or "ready") in PENDING_DUB_STATUSES
        and not item.get("missing")
        and not item.get("archived")
    ]


def reclaim_stale_submitted(
    jobs: list[dict[str, Any]] | None = None,
    succeed_names: set[str] | None = None,
) -> int:
    """Unstick submitted rows whose in-memory job is gone (app restart / crash)."""
    by_id = {str(job.get("id") or ""): job for job in (jobs or []) if job.get("id")}
    names = {str(name).strip() for name in (succeed_names or set()) if str(name).strip()}
    changed = 0
    with _lock:
        items = _load()
        for item in items:
            if item.get("archived"):
                continue
            if str(item.get("status") or "") != "submitted":
                continue
            job = by_id.get(str(item.get("dub_job_id") or "").strip())
            phase = str((job or {}).get("phase") or "")
            if phase in ACTIVE_JOB_PHASES or phase == "awaiting_edit":
                continue
            if phase == "succeed":
                item["status"] = "dubbed"
                changed += 1
                continue
            if phase == "failed":
                item["status"] = "failed"
                item["error"] = job.get("error") or item.get("error") or "配音失败"
                changed += 1
                continue
            name = str(item.get("name") or "").strip()
            if name and name in names:
                item["status"] = "dubbed"
            else:
                item["status"] = "ready"
                item["error"] = item.get("error") or "上次提交在退出后中断，已恢复为待配音"
            changed += 1
        if changed:
            _save(items)
    return changed


def get_ready_asset(asset_id: str) -> dict[str, Any] | None:
    asset_id = str(asset_id or "").strip()
    if not asset_id:
        return None
    for item in list_ready_assets(include_archived=True):
        if item.get("id") == asset_id:
            return item
    return None


def _safe_stem(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_ ." else "_" for ch in (name or "").strip())
    cleaned = cleaned.strip(" ._") or "video"
    return cleaned[:80]


def _unique_dest(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for index in range(2, 1000):
        candidate = path.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
    return path.with_name(f"{stem}_{uuid.uuid4().hex[:6]}{suffix}")


def pick_videos() -> list[str]:
    """本机文件框，多选视频。取消则返回空列表。"""
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        raise SDKError("无法打开文件选择框，请改用页面上传") from exc

    root = tk.Tk()
    root.withdraw()
    try:
        root.wm_attributes("-topmost", 1)
    except Exception:
        pass
    try:
        chosen = filedialog.askopenfilenames(
            title="选择要配音的视频（可多选，不必先去水印）",
            filetypes=[("视频", "*.mp4 *.mov *.mkv *.avi *.webm *.m4v"), ("所有文件", "*.*")],
        )
        return [str(item) for item in chosen if item]
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def import_videos(
    paths: list[Path | str],
    *,
    dub_mode: str = "",
    source: str = "upload",
) -> list[dict[str, Any]]:
    """把本地视频拷进素材池，不走去水印、不扣去水印费用。"""
    files: list[Path] = []
    for raw in paths or []:
        path = Path(raw)
        if not path.is_file():
            raise SDKError(f"视频文件不存在：{path.name or raw}")
        if path.suffix.lower() not in VIDEO_SUFFIXES:
            raise SDKError(f"不支持的文件类型：{path.name}（仅支持 {sorted(VIDEO_SUFFIXES)}）")
        files.append(path)
    if not files:
        raise SDKError("请选择要配音的视频")
    ensure_ready_dirs()
    check_pool_writable()
    mode = str(dub_mode or "").strip().lower()
    if mode not in {"auto", "manual"}:
        mode = ""
    origin = str(source or "upload").strip() or "upload"
    added: list[dict[str, Any]] = []
    for path in files:
        dest = _unique_dest(READY_DIR / f"{_safe_stem(path.stem)}_ready{path.suffix.lower() or '.mp4'}")
        shutil.copy2(path, dest)
        added.append(
            add_ready_asset(
                dest,
                name=path.stem,
                source=origin,
                dub_mode=mode,
            )
        )
    return added


def add_ready_asset(
    path: Path,
    *,
    name: str = "",
    source: str = "",
    job_id: str = "",
    job_created_at: str = "",
    dub_mode: str = "",
) -> dict[str, Any]:
    ensure_ready_dirs()
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    mode = str(dub_mode or "").strip().lower()
    record = {
        "id": uuid.uuid4().hex[:12],
        "name": (name or path.stem).strip() or path.name,
        "path": str(path.resolve()),
        "source": source or "",
        "job_id": job_id or "",
        "size": path.stat().st_size,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "status": "ready",
        "archived": False,
    }
    if mode in {"auto", "manual"}:
        record["dub_mode"] = mode
    with _lock:
        epoch = pool_epoch()
        created = str(job_created_at or "").strip()
        if epoch and created and created < epoch:
            record["archived"] = True
            record["archived_at"] = datetime.now().isoformat(timespec="seconds")
        items = _load()
        items.insert(0, record)
        _save(items)
    return record


def mark_ready_asset(asset_id: str, **fields: Any) -> dict[str, Any] | None:
    asset_id = str(asset_id or "").strip()
    if "dub_mode" in fields:
        mode = str(fields.get("dub_mode") or "").strip().lower()
        if mode in {"auto", "manual"}:
            fields["dub_mode"] = mode
        else:
            fields.pop("dub_mode", None)
    with _lock:
        items = _load()
        for item in items:
            if item.get("id") == asset_id:
                item.update(fields)
                _save(items)
                return dict(item)
    return None


def remove_ready_asset(asset_id: str, *, delete_file: bool = False) -> bool:
    asset_id = str(asset_id or "").strip()
    removed: dict[str, Any] | None = None
    with _lock:
        items = _load()
        keep: list[dict[str, Any]] = []
        for item in items:
            if item.get("id") == asset_id:
                removed = item
            else:
                keep.append(item)
        if removed is None:
            return False
        _save(keep)
    # 默认只从素材池摘掉记录，磁盘上的成片一律保留，除非用户明确要求删文件
    if delete_file and removed:
        _unlink_quiet(removed.get("path"))
        for raw in removed.get("files") or []:
            _unlink_quiet(raw)
    return True
