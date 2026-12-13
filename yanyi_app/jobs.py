from __future__ import annotations

import contextlib
import json
import os
import shutil
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .errors import SDKError
from .service import format_duration, human_error

from .config import DATA_DIR, load_config, resolve_download_dir
from .douyin import download_video, is_douyin_url, normalize_share_line
from .ready_assets import (
    READY_DIR,
    add_ready_asset,
    check_pool_writable,
    ensure_ready_dirs,
    mark_ready_asset,
)
from .wipe import wipe_ready, wipe_video
from .goodline_wipe import mark_wipe_batch_idle


class JobCancelled(Exception):
    """用户取消了排队或正在处理的任务。"""


def _lane_dub_mode(value: Any) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in {"auto", "manual"} else ""


ACTIVE_PHASES = {
    "preparing",
    "extracting",
    "wiping",
    "transcribing",
    "translating",
    "dubbing",
    "rendering",
    "downloading",
}
# 旧 jobs.json 里残留的云端阶段名（uploading/creating/polling/kind=wait 等）：
# 恢复时直接丢弃，不再排队，避免重启后卡死在已下线的云端路径。
# downloading 仍是本机「保存成片」阶段，不能当历史云端任务丢掉。
LEGACY_PHASES = {"uploading", "creating", "polling"}
# 本机队列并发上限
MAX_CONCURRENT = 4
WORK_DIR = DATA_DIR / "uploads"
JOBS_PATH = DATA_DIR / "jobs.json"



def _item_label(source: str) -> str:
    if source.startswith("http://") or source.startswith("https://"):
        parsed = urlparse(source)
        host = parsed.netloc or "链接"
        name = Path(parsed.path).name
        return f"{host} / {name}" if name else host
    return Path(source).name or source


def _safe_filename(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_ ." else "_" for ch in (name or "").strip())
    cleaned = cleaned.strip(" ._") or "douyin"
    return cleaned[:80]


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for index in range(2, 1000):
        candidate = path.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
    return path.with_name(f"{stem}_{uuid.uuid4().hex[:6]}{suffix}")


class JobManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.jobs: dict[str, dict[str, Any]] = {}
        self.queue: list[str] = []
        self.active: set[str] = set()
        self._cancel: dict[str, threading.Event] = {}
        self._last_progress_save = 0.0
        self._listeners: list = []
        self._restore()
        try:
            from .local_dub.cleanup import cleanup_finished_local_dub

            cleanup_finished_local_dub(DATA_DIR / "local_dub", keep_days=7)
        except Exception:
            pass

    # ---------- 持久化：退出/崩溃后可恢复去水印与本地配音 ----------
    _PERSIST_PHASES = ACTIVE_PHASES | {"queued", "downloading", "paused", "awaiting_edit"}

    # 重启后 local_dub 一律暂停、等手动恢复（方便先换识别模型再跑）。
    # 去水印（wipe）仍按旧逻辑置失败防重扣费，见 _restored_needs_wipe。

    def _persistable(self, job: dict[str, Any]) -> dict[str, Any] | None:
        phase = str(job.get("phase") or "")
        payload = job.get("_payload") if isinstance(job.get("_payload"), dict) else {}
        keep_failed = phase == "failed" and (
            str(job.get("_wipe_done_path") or (payload or {}).get("_wipe_done_path") or "").strip()
            or str((payload or {}).get("_goodline_task_id") or job.get("task_id") or "").strip()
            or str((payload or {}).get("_goodline_result_url") or "").strip()
        )
        if phase not in self._PERSIST_PHASES and not keep_failed:
            return None
        row = {
            "id": job.get("id"),
            "kind": job.get("kind"),
            "mode": job.get("mode"),
            "phase": phase,
            "percent": job.get("percent") or 0,
            "task_id": job.get("task_id"),
            "task_name": job.get("task_name"),
            "label": job.get("label"),
            "ready_asset_id": job.get("ready_asset_id"),
            "source_lang": job.get("source_lang"),
            "target_lang": job.get("target_lang"),
            "created_at": job.get("created_at"),
            "wipe_provider": job.get("wipe_provider"),
            "_download": job.get("_download", True),
            "_payload": job.get("_payload"),
            "_upload_path": job.get("_upload_path"),
            "_wipe_done_path": job.get("_wipe_done_path"),
            "work_dir": job.get("work_dir"),
            "dub_mode": job.get("dub_mode"),
            "cost": job.get("cost"),
            "usage": job.get("usage"),
            "editor_stage": job.get("editor_stage"),
            "_held": job.get("_held"),
        }
        return row

    def _save_state(self) -> None:
        with self._lock:
            self._persist_unlocked()

    def _persist_unlocked(self) -> None:
        rows = [row for job in self.jobs.values() if (row := self._persistable(job))]
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = JOBS_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(JOBS_PATH)
        except OSError:
            pass

    def _restore(self) -> None:
        if not JOBS_PATH.exists():
            return
        try:
            rows = json.loads(JOBS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(rows, list):
            return
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            # 已下线的云端路径：kind=wait / 旧阶段 / 非 wipe+local_dub 任务一律丢弃
            if str(row.get("kind") or "") == "wait":
                continue
            phase = str(row.get("phase") or "")
            if phase in LEGACY_PHASES:
                continue
            payload = row.get("_payload") or {}
            mode = str((payload if isinstance(payload, dict) else {}).get("mode") or row.get("mode") or "").strip().lower()
            if mode not in {"wipe", "extract_wipe", "local_dub"}:
                continue
            job = dict(row)
            job["_payload"] = dict(payload) if isinstance(payload, dict) else {}
            job["mode"] = "wipe" if mode == "extract_wipe" else mode
            job.setdefault("error", "")
            job.setdefault("logs", [])
            job.setdefault("files", [])
            # 崩溃前已扣费擦除出的成片路径并入 payload，重试时直接复用不再扣费
            wipe_done = str(job.get("_wipe_done_path") or "").strip()
            payload = job.get("_payload")
            if wipe_done and isinstance(payload, dict) and Path(wipe_done).is_file():
                payload = dict(payload)
                payload["_wipe_done_path"] = wipe_done
                job["_payload"] = payload
            if str(job.get("phase") or "") == "awaiting_edit":
                job.setdefault("error", "")
                job.setdefault("message", "等待编辑字幕")
                job["phase"] = "awaiting_edit"
                self.jobs[job["id"]] = job
                continue
            if self._restored_needs_wipe(job):
                # 去水印重跑会重复扣费，恢复时直接置失败（可手动重试复用成片）
                job["phase"] = "failed"
                if job.get("_payload", {}).get("_wipe_done_path"):
                    job["error"] = "软件重启后任务已停止。重试将复用清理结果，不重复扣费"
                else:
                    job["error"] = "软件重启后任务已停止，避免画面清理重复扣费。可手动重试"
                job["message"] = job["error"]
                self.jobs[job["id"]] = job
                continue
            # local_dub 未完成：暂停等手动恢复（可先换识别模型再恢复）
            job["phase"] = "paused"
            job["percent"] = int(job.get("percent") or 0)
            job["error"] = ""
            job["message"] = "已暂停，可调整识别模型后恢复"
            self.jobs[job["id"]] = job
        if self.queue:
            self._dispatch()

    @staticmethod
    def _restored_needs_wipe(job: dict[str, Any]) -> bool:
        """判断恢复的任务一旦重跑是否会再次发起付费的去水印。"""
        payload = job.get("_payload") or {}
        if not isinstance(payload, dict):
            payload = {}
        mode = str(payload.get("mode") or job.get("mode") or "wipe").strip().lower()
        if mode in {"wipe", "extract_wipe"}:
            return True
        url = str(payload.get("url") or "").strip()
        if url:
            # 链接任务走抖音提取/去水印通道
            if bool(payload.get("douyin_wipe", True)) and is_douyin_url(normalize_share_line(url)):
                return True
        else:
            # 本地文件的擦字幕走本地擦除通道（Goodline），重跑会重复扣费
            if bool(payload.get("erase_original_subtitle")):
                return True
        return False

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            jobs = [self._public(job) for job in self.jobs.values()]
            queued = list(self.queue)
            active = set(self.active)
        jobs.sort(key=lambda item: (0 if item["id"] in active else 1 if item["id"] in queued else 2, item.get("created_at") or ""))
        visible: list[dict[str, Any]] = []
        finished: list[dict[str, Any]] = []
        for item in jobs:
            if item.get("phase") in ACTIVE_PHASES or item.get("phase") in {"queued", "paused", "awaiting_edit", "downloading"}:
                visible.append(item)
            else:
                finished.append(item)
        visible.extend(finished[-8:])
        return {
            "max_concurrent": MAX_CONCURRENT,
            "active": sum(1 for item in jobs if item.get("phase") in ACTIVE_PHASES),
            "queued": sum(1 for item in jobs if item.get("phase") == "queued"),
            "paused": sum(1 for item in jobs if item.get("phase") == "paused"),
            "awaiting_edit": sum(1 for item in jobs if item.get("phase") == "awaiting_edit"),
            "succeed": sum(1 for item in jobs if item.get("phase") == "succeed"),
            "failed": sum(1 for item in jobs if item.get("phase") == "failed"),
            "total": len(jobs),
            "jobs": visible,
        }

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._public(job) for job in self.jobs.values()]

    def claimed_uploads(self) -> set[str]:
        """返回已被队列接管的上传文件路径（内部 _upload_path，不过滤）。"""
        with self._lock:
            out: set[str] = set()
            for job in self.jobs.values():
                path = str(job.get("_upload_path") or "").strip()
                if path:
                    out.add(path)
            return out

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self.jobs.get(job_id)
            return dict(job) if job else None

    def discard_job(self, job_id: str) -> dict[str, Any]:
        """删掉未在跑的任务（待编辑 / 暂停 / 失败 / 排队）。正在处理的不能删。"""
        job_id = str(job_id or "").strip()
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return self.snapshot()
            phase = str(job.get("phase") or "")
            if job_id in self.active or phase in ACTIVE_PHASES:
                raise SDKError("任务处理中，停止后可删除")
            self.queue = [jid for jid in self.queue if jid != job_id]
            self.jobs.pop(job_id, None)
            self._persist_unlocked()
        return self.snapshot()

    def _public(self, job: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in job.items() if not str(key).startswith("_")}

    def _update(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return
            previous_phase = job.get("phase")
            job.update(fields)
            if fields.get("message"):
                logs = list(job.get("logs") or [])
                if not logs or logs[-1].get("text") != fields["message"]:
                    logs.append({"at": datetime.now().strftime("%H:%M:%S"), "text": fields["message"]})
                job["logs"] = logs[-40:]
            # Frequent progress callbacks must not serialize the whole queue on
            # every frame. Phase changes and recoverable metadata stay durable.
            now = time.monotonic()
            progress_only = set(fields) <= {"phase", "percent", "message"}
            if not progress_only or job.get("phase") != previous_phase or now - self._last_progress_save >= 1.0:
                self._persist_unlocked()
                self._last_progress_save = now

    def _fingerprints(self, payload: dict[str, Any], upload_path: Path | None = None) -> list[str]:
        pipe = payload.get("_pipeline") if isinstance(payload, dict) else None
        if isinstance(pipe, dict) and pipe.get("batch_id"):
            # 1.4.0 流水线：同一源视频按语言扇出多条任务，不能被「同名同源」去重吞掉
            return [
                "pipeline:{}:{}:{}:{}".format(
                    pipe.get("batch_id"), pipe.get("item_id"), pipe.get("lang") or "", pipe.get("stage") or ""
                )
            ]
        mode = str(payload.get("mode") or "wipe").strip().lower()
        if mode == "extract_wipe":
            mode = "wipe"
        source = str(payload.get("file_path") or payload.get("url") or "").strip()
        if not source and upload_path is not None:
            source = str(upload_path)
        task_name = str(payload.get("task_name") or _item_label(source)).strip()
        asset_id = str(payload.get("ready_asset_id") or "").strip()
        fingerprints: list[str] = []
        if asset_id:
            fingerprints.append(f"asset:{asset_id}")
        src_key = ""
        if source.startswith(("http://", "https://")):
            src_key = source.strip().lower()
        elif source:
            try:
                st = Path(source).stat()
                src_key = f"{Path(source).name.lower()}#{st.st_size}#{int(st.st_mtime)}"
            except OSError:
                src_key = f"{Path(source).name.lower()}#{task_name.lower()}"
                if upload_path is not None:
                    src_key += f"#{upload_path}"
        if task_name and src_key:
            fingerprints.append(f"{mode}:name+src:{task_name.lower()}|{src_key}")
        elif task_name:
            fingerprints.append(f"{mode}:name:{task_name.lower()}")
        if src_key:
            fingerprints.append(f"{mode}:src:{src_key}")
        elif source:
            src_name = Path(source).name.lower()
            if src_name:
                fingerprints.append(f"{mode}:src:{src_name}")
        return fingerprints

    def _busy_keys(self) -> set[str]:
        busy = ACTIVE_PHASES | {"queued", "awaiting_edit", "paused", "downloading"}
        keys: set[str] = set()
        with self._lock:
            jobs = list(self.jobs.values())
        for job in jobs:
            if job.get("phase") not in busy:
                continue
            payload = job.get("_payload") if isinstance(job.get("_payload"), dict) else {}
            upload = str(job.get("_upload_path") or "").strip()
            path = Path(upload) if upload else None
            for key in self._fingerprints(payload or {}, path):
                keys.add(key)
        return keys

    def has_active_asset_job(self, asset_id: str) -> bool:
        needle = str(asset_id or "").strip()
        if not needle:
            return False
        return f"asset:{needle}" in self._busy_keys()

    def resume_job(self, job_id: str) -> dict[str, Any]:
        """Resume a paused job after restart using the latest global settings.

        仅允许 paused/failed 的 local_dub 任务；恢复时用最新全局识别模型，
        下游按 work_dir 的 asr_model_tag 决定复用还是强制重识别。
        """
        job_id = str(job_id or "").strip()
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                raise SDKError("任务不存在，可能是数据被清理，请重新提交配音")
            if str(job.get("mode") or "") != "local_dub":
                raise SDKError("画面清理任务可重试，配音任务可恢复")
            if str(job.get("phase") or "") not in {"paused", "failed"}:
                raise SDKError("该任务不在可恢复状态")
            if job_id in self.active or job_id in self.queue:
                raise SDKError("该任务已在队列中")
            payload = dict(job.get("_payload") or {})
            file_path = str(payload.get("file_path") or "").strip()
            source = Path(file_path) if file_path else None
            if source is None or not source.is_file():
                raise SDKError("视频文件不存在，请重新导入素材后配音")
            job["phase"] = "queued"
            job["percent"] = 0
            job["error"] = ""
            job["message"] = "已恢复，等待处理"
            job["task_id"] = None
            self._cancel.pop(job_id, None)
            self.queue.append(job_id)
            self._persist_unlocked()
        self._dispatch()
        return self.snapshot()

    def _cancel_flag(self, job_id: str) -> threading.Event:
        with self._lock:
            flags = getattr(self, "_cancel", None)
            if flags is None:
                self._cancel = {}
                flags = self._cancel
            ev = flags.get(job_id)
            if ev is None:
                ev = threading.Event()
                flags[job_id] = ev
            return ev

    def _is_cancelled(self, job_id: str) -> bool:
        with self._lock:
            ev = getattr(self, "_cancel", {}).get(job_id)
            return bool(ev and ev.is_set())

    def _raise_if_cancelled(self, job_id: str) -> None:
        if self._is_cancelled(job_id):
            raise JobCancelled("已取消")

    def _mark_cancelled(self, job_id: str) -> None:
        asset_id = str((self.get(job_id) or {}).get("ready_asset_id") or "").strip()
        self._update(job_id, phase="cancelled", error="", message="已取消")
        if asset_id:
            try:
                mark_ready_asset(asset_id, status="ready", error="", dub_job_id="")
            except Exception:
                pass
        with self._lock:
            getattr(self, "_cancel", {}).pop(job_id, None)

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        """取消排队、暂停、待编辑或正在处理的主流程任务。"""
        job_id = str(job_id or "").strip()
        immediate = False
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                raise SDKError("任务不存在")
            phase = str(job.get("phase") or "")
            if phase == "succeed":
                raise SDKError("任务已经完成")
            if phase == "cancelled":
                pass
            elif phase == "failed":
                raise SDKError("失败任务请删除或重试")
            else:
                self._cancel_flag(job_id).set()
                running = job_id in self.active or phase in ACTIVE_PHASES or phase == "downloading"
                self.queue = [jid for jid in self.queue if jid != job_id]
                if not running:
                    immediate = True
        if immediate:
            self._mark_cancelled(job_id)
        elif str((self.get(job_id) or {}).get("phase") or "") not in {"cancelled", "succeed", "failed"}:
            self._update(job_id, message="正在取消，当前步骤结束后停止")
        return self.snapshot()

    def retry_job(self, job_id: str) -> dict[str, Any]:
        """Re-queue a failed job using the original payload and local file."""
        job_id = str(job_id or "").strip()
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                raise SDKError("任务不存在，请重新导入视频并提交画面清理")
            if str(job.get("phase") or "") != "failed":
                raise SDKError("只能重试失败的任务")
            if job_id in self.active or job_id in self.queue:
                raise SDKError("该任务已在队列中")
            payload = dict(job.get("_payload") or {})
            upload = str(job.get("_upload_path") or "").strip()
            file_path = str(payload.get("file_path") or upload or "").strip()
            has_url = bool(str(payload.get("url") or "").strip())
            source = Path(file_path) if file_path else None
            if not has_url and (source is None or not source.is_file()):
                raise SDKError("原始视频不存在，请在「画面清理」中重新导入")
            job["phase"] = "queued"
            job["percent"] = 0
            job["error"] = ""
            job["message"] = "重新排队，等待重试"
            if not str(payload.get("_goodline_task_id") or "").strip() and not str(payload.get("_goodline_result_url") or "").strip():
                job["task_id"] = None
            self._cancel.pop(job_id, None)
            self.queue.append(job_id)
            self._persist_unlocked()
        self._dispatch()
        return self.snapshot()

    def enqueue_translate(self, items: list[tuple[dict[str, Any], Path | None]]) -> dict[str, Any]:
        from .operator import require_credits

        require_credits()
        created: list[str] = []
        skipped: list[str] = []
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            seen = self._busy_keys()
            for payload, upload_path in items:
                job_id = uuid.uuid4().hex[:12]
                source = str(payload.get("file_path") or payload.get("url") or "")
                mode = str(payload.get("mode") or "wipe").strip().lower()
                if mode == "extract_wipe":
                    mode = "wipe"
                if mode not in {"wipe", "local_dub"}:
                    # 云端 translate 已下线：直接跳过并报错，避免静默丢单
                    raise SDKError("云端配音通道已下线：仅支持画面清理或本地配音。")
                task_name = str(payload.get("task_name") or _item_label(source)).strip()
                asset_id = str(payload.get("ready_asset_id") or "").strip()
                fingerprints = self._fingerprints(payload, upload_path)
                if any(key in seen for key in fingerprints):
                    skipped.append(task_name or job_id)
                    # 去重跳过的任务不会注册进任何 job，仅清理本次临时上传
                    if upload_path is not None:
                        try:
                            Path(upload_path).unlink(missing_ok=True)
                        except OSError:
                            pass
                    continue
                job = {
                    "id": job_id,
                    "kind": "translate",
                    "mode": mode,
                    "phase": "queued",
                    "percent": 0,
                    "message": "等待处理",
                    "task_id": None,
                    "error": "",
                    "logs": [],
                    "files": [],
                    "source_lang": payload.get("source_lang"),
                    "target_lang": payload.get("target_lang"),
                    "task_name": task_name or _item_label(source),
                    "label": _item_label(source),
                    "ready_asset_id": asset_id or None,
                    "wipe_provider": str(payload.get("wipe_provider") or "").strip() or None,
                    "dub_mode": _lane_dub_mode(payload.get("dub_mode")) or None,
                    "created_at": now,
                    "_payload": payload,
                    "_upload_path": str(upload_path) if upload_path else "",
                }
                self.jobs[job_id] = job
                self.queue.append(job_id)
                created.append(job_id)
                for key in fingerprints:
                    seen.add(key)
            self._save_state()
        self._dispatch()
        snapshot = self.snapshot()
        snapshot["enqueued"] = len(created)
        snapshot["skipped"] = len(skipped)
        snapshot["skipped_names"] = skipped[:8]
        snapshot["job_ids"] = created
        return snapshot

    def _dispatch(self) -> None:
        to_start: list[str] = []
        skipped: list[str] = []
        with self._lock:
            while len(self.active) < MAX_CONCURRENT and self.queue:
                job_id = self.queue.pop(0)
                if job_id not in self.jobs:
                    continue
                ev = self._cancel.get(job_id)
                if ev is not None and ev.is_set():
                    skipped.append(job_id)
                    continue
                self.active.add(job_id)
                self.jobs[job_id]["phase"] = "preparing"
                self.jobs[job_id]["message"] = "准备处理…"
                to_start.append(job_id)
        for job_id in skipped:
            self._mark_cancelled(job_id)
        for job_id in to_start:
            threading.Thread(target=self._run_item, args=(job_id,), daemon=True).start()

    def _run_item(self, job_id: str) -> None:
        try:
            if self._is_cancelled(job_id):
                self._mark_cancelled(job_id)
                return
            job = self.get(job_id) or {}
            if str(job.get("mode") or "") == "local_dub":
                self._run_local_dub(job_id, dict(job.get("_payload") or {}))
            else:
                raw_path = job.get("_upload_path") or ""
                path = Path(raw_path) if raw_path else None
                self._run_wipe(job_id, dict(job.get("_payload") or {}), path)
        except JobCancelled:
            self._mark_cancelled(job_id)
        except Exception as exc:
            self._fail(job_id, exc)
        finally:
            with self._lock:
                self.active.discard(job_id)
                self._cancel.pop(job_id, None)
            self._maybe_announce_wipe_batch(job_id)
            self._notify_listeners(job_id)
            self._dispatch()

    # ---------- 1.4.0 流水线钩子 ----------
    def add_listener(self, fn) -> None:
        """任务线程结束（成功/失败/待编辑/取消）后回调 fn(job_id)，流水线用它推进下一步。"""
        listeners = getattr(self, "_listeners", None)
        if listeners is None:
            self._listeners = listeners = []
        if fn not in listeners:
            listeners.append(fn)

    def _notify_listeners(self, job_id: str) -> None:
        for fn in list(getattr(self, "_listeners", None) or []):
            try:
                fn(job_id)
            except Exception:
                with contextlib.suppress(Exception):
                    traceback.print_exc()

    def hold_queued(self, job_ids: list[str] | set[str], message: str) -> int:
        """把仍在排队（未开始）的指定任务挂起为 paused，不再占用队列（预算/余额暂停用）。"""
        wanted = {str(j) for j in job_ids or []}
        held = 0
        with self._lock:
            kept: list[str] = []
            for jid in self.queue:
                job = self.jobs.get(jid)
                if jid in wanted and job and str(job.get("phase") or "") == "queued":
                    job["phase"] = "paused"
                    job["message"] = message
                    job["_held"] = True
                    held += 1
                else:
                    kept.append(jid)
            self.queue = kept
            if held:
                self._persist_unlocked()
        return held

    def release_held(self, job_id: str) -> bool:
        """把 hold_queued 挂起的任务放回队列（不改 payload，不重复扣费）。"""
        with self._lock:
            job = self.jobs.get(job_id)
            if not job or str(job.get("phase") or "") != "paused" or job_id in self.queue or job_id in self.active:
                return False
            if not job.get("_held"):
                return False
            job.pop("_held", None)
            job["phase"] = "queued"
            job["message"] = "已继续，等待处理"
            self._cancel.pop(job_id, None)
            self.queue.append(job_id)
            self._persist_unlocked()
        self._dispatch()
        return True

    def requeue_pipeline_job(self, job_id: str, payload_updates: dict[str, Any], message: str) -> None:
        """流水线：识别完成（awaiting_edit）的首语言任务改为全自动继续翻译配音。"""
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                raise SDKError("任务不存在")
            if job_id in self.active or job_id in self.queue:
                return
            if str(job.get("phase") or "") not in {"awaiting_edit", "paused", "failed"}:
                raise SDKError("任务不在可继续状态")
            payload = dict(job.get("_payload") or {})
            payload.update(payload_updates or {})
            job["_payload"] = payload
            job["phase"] = "queued"
            job["percent"] = int(job.get("percent") or 0)
            job["error"] = ""
            job["message"] = message
            if "dub_mode" in (payload_updates or {}):
                job["dub_mode"] = payload_updates["dub_mode"]
            self._cancel.pop(job_id, None)
            self.queue.append(job_id)
            self._persist_unlocked()
        self._dispatch()

    def close_review(self, job_id: str, message: str) -> None:
        """流水线：复核人工确认通过 → 任务回到已完成。"""
        with self._lock:
            job = self.jobs.get(job_id)
            if not job or job_id in self.active or job_id in self.queue:
                return
            if str(job.get("phase") or "") != "awaiting_edit":
                return
            job["phase"] = "succeed"
            job["percent"] = 100
            job["message"] = message
            self._persist_unlocked()

    def mark_for_review(self, job_id: str, message: str) -> None:
        """流水线：成片质检未通过 → 置为待编辑（译文阶段），可直接在字幕校对里改后重配。"""
        with self._lock:
            job = self.jobs.get(job_id)
            if not job or job_id in self.active or job_id in self.queue:
                return
            payload = dict(job.get("_payload") or {})
            payload["dub_mode"] = "manual"
            job["_payload"] = payload
            job["phase"] = "awaiting_edit"
            job["editor_stage"] = "translate"
            job["dub_mode"] = "manual"
            job["message"] = message
            self._persist_unlocked()

    def _maybe_announce_wipe_batch(self, job_id: str) -> None:
        job = self.get(job_id) or {}
        if str(job.get("mode") or "") != "wipe":
            return
        remaining = 0
        with self._lock:
            for other_id, item in self.jobs.items():
                if other_id == job_id:
                    continue
                if str(item.get("mode") or "") != "wipe":
                    continue
                if item.get("phase") in ACTIVE_PHASES or item.get("phase") == "queued":
                    remaining += 1
        if remaining == 0:
            mark_wipe_batch_idle()

    def _prepare_source(
        self,
        job_id: str,
        body: dict[str, Any],
        upload_path: Path | None,
    ) -> tuple[dict[str, Any], Path | None, list[Path]]:
        """提取/去水印预处理；wipe 模式写完素材池后直接结束。"""
        cleanup: list[Path] = []
        if upload_path:
            cleanup.append(upload_path)

        mode = str(body.pop("mode", "wipe") or "wipe").strip().lower()
        if mode == "extract_wipe":
            mode = "wipe"
        douyin_wipe = bool(body.pop("douyin_wipe", True))
        wipe_watermark = bool(body.pop("wipe_watermark", False))
        wipe_mode = str(body.pop("wipe_mode", "") or "").strip().lower()
        wipe_region = body.pop("wipe_region", None)
        if not isinstance(wipe_region, dict):
            wipe_region = None
        erase_original = bool(body.get("erase_original_subtitle"))

        url = str(body.get("url") or "").strip()
        if url:
            url = normalize_share_line(url)
            body["url"] = url

        needs_extract = bool(url) and (mode == "wipe" or (douyin_wipe and is_douyin_url(url)))
        needs_subtitle_wipe = bool(erase_original)
        needs_watermark_wipe = wipe_watermark and (mode == "wipe" or needs_extract)
        if mode != "wipe" and not needs_extract and not needs_subtitle_wipe:
            raise SDKError("云端配音通道已下线：该任务仅支持画面清理或本地配音模式。")

        if not wipe_ready():
            raise SDKError("画面清理服务未就绪：请填写腾讯云 COS，或 Goodline 密钥")

        work_dir = WORK_DIR
        work_dir.mkdir(parents=True, exist_ok=True)
        working = upload_path
        if working is None:
            file_path = str(body.get("file_path") or "").strip()
            if file_path:
                candidate = Path(file_path)
                if candidate.is_file():
                    working = candidate

        if needs_extract:
            self._raise_if_cancelled(job_id)
            self._update(job_id, phase="extracting", percent=3, message="正在导入链接视频…")

            def on_extract(percent: int) -> None:
                self._update(
                    job_id,
                    phase="extracting",
                    percent=max(3, min(35, percent // 3)),
                    message=f"导入视频 {percent}%",
                )

            raw = download_video(url, work_dir, progress_callback=on_extract)
            cleanup.append(raw)
            working = raw
            self._raise_if_cancelled(job_id)

        # 去字幕与去水印合并为一次擦除，避免重复扣费
        wants_removal = needs_subtitle_wipe or needs_watermark_wipe or (needs_extract and douyin_wipe)
        if working and wants_removal:
            self._raise_if_cancelled(job_id)
        if working and wants_removal:
            # 已存在上次擦除好的成片（失败重试场景）时直接复用，不再重复扣费
            prior = str(body.pop("_wipe_done_path", "") or "").strip()
            if prior and Path(prior).is_file():
                working = Path(prior)
                # 任务成功后即可清理；失败时 finally 会按 _wipe_done_path 保护它供重试复用
                cleanup.append(working)
                body["erase_original_subtitle"] = False
                self._update(job_id, _wipe_done_path=str(working))
            else:
                use_region = wipe_region if wipe_mode != "all_area" else None
                removal_method = "sel_area" if use_region else "all_area"
                cleaned = self._wipe_file(
                    job_id,
                    working,
                    work_dir,
                    kind="subtitle" if needs_subtitle_wipe else "watermark",
                    method=removal_method,
                    region=use_region,
                    start_percent=40 if needs_extract else 6,
                )
                if cleaned != working:
                    cleanup.append(cleaned)
                working = cleaned
                # 记录已扣费成片路径：任务失败时保留它，重试时免再扣费
                self._update(job_id, _wipe_done_path=str(working))
                body["erase_original_subtitle"] = False

        if mode == "wipe" and isinstance(body.get("_pipeline"), dict):
            if not working or not Path(working).is_file():
                raise SDKError("没有可处理的视频文件")
            self._finish_pipeline_wipe(job_id, body, Path(working))
            body["_extract_done"] = True
            return body, None, cleanup

        if mode == "wipe":
            if not working or not Path(working).is_file():
                raise SDKError("没有可处理的视频文件")
            try:
                asset = self._finish_wipe_asset(job_id, body, Path(working), source=url or str(upload_path or ""))
            except Exception:
                # 素材池写入失败时成片必须保留，不能被 finally 清理逻辑删除
                working_resolved = str(Path(working).resolve())
                cleanup = [p for p in cleanup if str(Path(p).resolve()) != working_resolved]
                raise
            body["_extract_done"] = True
            body["_ready_asset_id"] = asset.get("id")
            return body, None, cleanup

        if working:
            body.pop("url", None)
            body["file_path"] = str(working)
            return body, working, cleanup
        return body, upload_path, cleanup

    def _finish_wipe_asset(
        self,
        job_id: str,
        body: dict[str, Any],
        working: Path,
        *,
        source: str,
    ) -> dict[str, Any]:
        ensure_ready_dirs()
        # 先确认素材池可写，避免擦好的成片复制完成后因素材池损坏被清理逻辑删掉
        try:
            check_pool_writable()
        except Exception as exc:
            raise SDKError(f"素材池暂不可写，本次擦除结果保留在：{working}") from exc
        base = _safe_filename(str(body.get("task_name") or working.stem or "video"))
        final_path = _unique_path(READY_DIR / f"{base}_ready{working.suffix or '.mp4'}")
        shutil.copy2(working, final_path)
        try:
            job = self.get(job_id) or {}
            orig = job.get("_payload") if isinstance(job.get("_payload"), dict) else {}
            dub_mode = _lane_dub_mode(body.get("dub_mode")) or _lane_dub_mode(orig.get("dub_mode"))
            asset = add_ready_asset(
                final_path,
                name=str(body.get("task_name") or base),
                source=source,
                job_id=job_id,
                job_created_at=str(job.get("created_at") or ""),
                dub_mode=dub_mode,
            )
        except Exception:
            with contextlib.suppress(OSError):
                final_path.unlink()
            raise SDKError(f"素材池写入失败，本次擦除结果保留在：{working}") from None
        config = load_config()
        wipe_cost = {}
        try:
            from .billing import estimate_dub_cost
            from .local_dub.audio import probe_duration
            from .operator import client_mode, deduct_credits

            dur = probe_duration(final_path)
            wipe_cost = estimate_dub_cost(wipe_seconds=dur, config=config)
            left = deduct_credits(float(wipe_cost.get("wipe_rmb") or 0))
            follow = str(body.get("dub_mode") or "").strip().lower()
            if bool(body.get("auto_dub")) and follow == "manual":
                msg = f"画面清理完成，已进入字幕校对：{final_path.name}"
            elif bool(body.get("auto_dub")):
                msg = f"画面清理完成，已进入自动配音：{final_path.name}"
            else:
                msg = f"画面清理完成，已加入配音列表：{final_path.name}"
            if wipe_cost.get("wipe_rmb"):
                msg += f" · 本条约 {wipe_cost.get('total_text')}"
            if client_mode(config):
                msg += f" · 剩余余额 ¥{left:.2f}"
        except Exception:
            msg = f"画面清理完成，已加入配音列表：{final_path.name}"
        self._update(
            job_id,
            phase="succeed",
            percent=100,
            message=msg,
            files=[str(final_path)],
            ready_asset_id=asset.get("id"),
            cost=wipe_cost,
            dub_mode=dub_mode or None,
        )

        # 去完自动跟进：全自动配音一路跑完；全程编辑只识别到中文后停下等核对
        if bool(body.get("auto_dub", False)) and not self._is_cancelled(job_id):
            try:
                if dub_mode not in {"auto", "manual"}:
                    dub_mode = "auto"
                target_lang = str(config.get("dub_target_lang") or config.get("target_lang") or "vi").strip()
                dub_payload = {
                    "mode": "local_dub",
                    "engine": "local",
                    "target_lang": target_lang,
                    "source_lang": str(config.get("dub_source_lang") or "zh").strip(),
                    "add_subtitle": bool(config.get("dub_add_subtitle", True)),
                    "subtitle_pos_y": float(config.get("subtitle_pos_y", 0.2)),
                    "voice_gender": str(config.get("local_dub_voice_gender") or "auto").strip().lower(),
                    "azure_voice": str(config.get("azure_voice") or config.get("azure_voice_pack") or "auto").strip(),
                    "azure_voice_pack": str(config.get("azure_voice") or config.get("azure_voice_pack") or "auto").strip(),
                    "dub_mode": dub_mode,
                    "file_path": str(final_path),
                    "task_name": str(body.get("task_name") or base),
                    "ready_asset_id": str(asset.get("id")),
                }
                if dub_mode == "manual":
                    dub_payload["stop_after"] = "asr"
                    dub_payload["continue_dub"] = False
                mark_ready_asset(
                    str(asset.get("id")),
                    status="submitted",
                    submitted_at=datetime.now().isoformat(timespec="seconds"),
                    dub_mode=dub_mode,
                )
                q = self.enqueue_translate([(dub_payload, None)])
                for jid in q.get("job_ids") or []:
                    mark_ready_asset(str(asset.get("id")), dub_job_id=jid, dub_mode=dub_mode)
            except Exception as exc:
                print(f"[AutoDub] 自动加入配音队列失败: {exc}")

        return asset

    def _finish_pipeline_wipe(self, job_id: str, body: dict[str, Any], working: Path) -> Path:
        """1.4.0 流水线的画面清理收尾：成片放进批次目录（不进配音素材池）。

        计费与 _finish_wipe_asset 完全一致：按清理后成片时长估算 wipe_rmb 并 deduct_credits。
        """
        pipe = dict(body.get("_pipeline") or {})
        dest_dir = Path(str(pipe.get("work_dir") or (DATA_DIR / "pipeline" / "wiped")))
        dest_dir.mkdir(parents=True, exist_ok=True)
        base = _safe_filename(str(pipe.get("product") or body.get("task_name") or working.stem or "video"))
        final_path = _unique_path(dest_dir / f"{base}_clean{working.suffix or '.mp4'}")
        shutil.copy2(working, final_path)
        config = load_config()
        wipe_cost: dict[str, Any] = {}
        msg = f"画面清理完成：{final_path.name}"
        try:
            from .billing import estimate_dub_cost
            from .local_dub.audio import probe_duration
            from .operator import client_mode, deduct_credits

            dur = probe_duration(final_path)
            wipe_cost = estimate_dub_cost(wipe_seconds=dur, config=config)
            left = deduct_credits(float(wipe_cost.get("wipe_rmb") or 0))
            if wipe_cost.get("wipe_rmb"):
                msg += f" · 本条约 {wipe_cost.get('total_text')}"
            if client_mode(config):
                msg += f" · 剩余余额 ¥{left:.2f}"
        except Exception:
            pass
        self._update(
            job_id,
            phase="succeed",
            percent=100,
            message=msg,
            files=[str(final_path)],
            cost=wipe_cost,
        )
        return final_path

    def _wipe_file(
        self,
        job_id: str,
        source: Path,
        dest_dir: Path,
        *,
        kind: str,
        method: str = "all_area",
        region: dict[str, float] | None = None,
        start_percent: int,
    ) -> Path:
        preferred = str((self.get(job_id) or {}).get("wipe_provider") or "").strip() or None
        job = self.get(job_id) or {}
        payload = job.get("_payload") if isinstance(job.get("_payload"), dict) else {}
        resume_task_id = str((payload or {}).get("_goodline_task_id") or job.get("task_id") or "").strip()
        resume_result_url = str((payload or {}).get("_goodline_result_url") or "").strip()
        labels = {
            "uploading": "上传源视频（直连失败会自动改走代理/其它通道）",
            "creating": "提交字幕清理" if kind == "subtitle" else "提交画面清理",
            "queued": "排队中",
            "processing": "画面清理中",
            "downloading": "下载成片",
            "done": "处理完成",
        }
        mode_label = "框选" if method == "sel_area" else "全屏"
        title = f"正在{mode_label}清理字幕…" if kind == "subtitle" else f"正在{mode_label}清理画面…"
        self._update(job_id, phase="wiping", percent=start_percent, message=title)
        span = max(1, 96 - start_percent)

        def on_wipe(stage: str, percent: int) -> None:
            value = start_percent + int(span * max(0, min(100, percent)) / 100)
            label = labels.get(stage, stage)
            text = label if stage == "queued" else f"{label} {percent}%"
            self._update(job_id, phase="wiping", percent=max(start_percent, min(96, value)), message=text)

        def on_cloud_task(task_id: str, result_url: str = "") -> None:
            with self._lock:
                row = self.jobs.get(job_id)
                if not row:
                    return
                row["task_id"] = task_id
                body = dict(row.get("_payload") or {})
                body["_goodline_task_id"] = task_id
                if result_url:
                    body["_goodline_result_url"] = result_url
                row["_payload"] = body
                self._persist_unlocked()

        return wipe_video(
            source,
            dest_dir=dest_dir,
            kind=kind,
            method=method,
            region=region,
            progress_callback=on_wipe,
            provider=preferred,
            resume_task_id=resume_task_id or None,
            resume_result_url=resume_result_url or None,
            on_cloud_task=on_cloud_task,
        )

    def _run_wipe(self, job_id: str, payload: dict[str, Any], upload_path: Path | None) -> None:
        cleanup: list[Path] = []
        try:
            from .operator import require_credits

            self._raise_if_cancelled(job_id)
            require_credits()
            body = dict(payload)
            body, _local_path, cleanup = self._prepare_source(job_id, body, upload_path)
            if body.pop("_extract_done", False):
                if self._is_cancelled(job_id) and str((self.get(job_id) or {}).get("phase") or "") != "succeed":
                    self._mark_cancelled(job_id)
                return
            # _prepare_source 在 wipe 模式下总是写完素材池返回；走到这里说明模式非法
            raise SDKError("云端配音通道已下线：该任务仅支持画面清理或本地配音模式。")
        except JobCancelled:
            self._mark_cancelled(job_id)
        except Exception as exc:
            self._fail(job_id, exc)
        finally:
            ready_root = str(READY_DIR.resolve())
            keep_original = False
            original_resolved = ""
            wipe_done_resolved = ""
            with self._lock:
                job = self.jobs.get(job_id) or {}
                keep_original = str(job.get("phase") or "") == "failed"
                original = str(job.get("_upload_path") or "").strip()
                if original:
                    try:
                        original_resolved = str(Path(original).resolve())
                    except OSError:
                        original_resolved = original
                # 已扣费擦除成片：失败时保留，重试时直接复用避免再次扣费
                wipe_done = str(job.get("_wipe_done_path") or "").strip()
                if wipe_done and Path(wipe_done).is_file():
                    try:
                        wipe_done_resolved = str(Path(wipe_done).resolve())
                    except OSError:
                        wipe_done_resolved = wipe_done
                    if keep_original and job.get("_payload") is not None:
                        payload_obj = dict(job["_payload"])
                        payload_obj["_wipe_done_path"] = wipe_done
                        job["_payload"] = payload_obj
            for path in cleanup:
                try:
                    target = Path(path)
                    resolved = str(target.resolve())
                    # 永不删除配音素材池里的成片
                    if resolved == ready_root or resolved.startswith(ready_root + os.sep):
                        continue
                    # 失败任务保留原始上传，方便点「重试」
                    if keep_original and original_resolved and resolved == original_resolved:
                        continue
                    # 失败任务保留已扣费的擦除成片，供重试复用
                    if keep_original and wipe_done_resolved and resolved == wipe_done_resolved:
                        continue
                    if target.is_file():
                        target.unlink()
                except OSError:
                    pass

    def _run_local_dub(self, job_id: str, payload: dict[str, Any]) -> None:
        """配音：阿里百炼 ASR → DeepSeek 翻译 → Azure TTS → 对齐合成。

        中间产物在 data/local_dub/<视频名>/。
        进程被杀/断电后重启可续跑：run_local_dub 会按 work_dir 复用已完成阶段。
        """
        config = load_config()
        try:
            from .billing import estimate_dub_cost
            from .operator import client_mode, deduct_credits, require_credits

            require_credits(config)
            video = Path(str(payload.get("file_path") or ""))
            if not video.is_file():
                raise SDKError("视频文件不存在，请重新导入素材后配音")
            missing_hint = "配音线路未就绪，请联系服务商。" if client_mode(config) else ""
            deepseek_key = str(config.get("deepseek_api_key") or "").strip() or os.environ.get(
                "DEEPSEEK_API_KEY", ""
            ).strip()
            if not deepseek_key:
                raise SDKError(missing_hint or "配音需要 DeepSeek API Key（翻译用），请到「设置 · 配音线路」里填写。")
            dashscope_key = str(config.get("dashscope_api_key") or "").strip() or os.environ.get(
                "DASHSCOPE_API_KEY", ""
            ).strip()
            if not dashscope_key:
                raise SDKError(missing_hint or "配音需要 DashScope API Key（阿里 ASR 用），请到「设置 · 配音线路」里填写。")
            azure_key = str(config.get("azure_speech_key") or "").strip() or os.environ.get(
                "AZURE_SPEECH_KEY", ""
            ).strip()
            azure_region = str(config.get("azure_speech_region") or "").strip() or os.environ.get(
                "AZURE_SPEECH_REGION", ""
            ).strip()
            if not azure_key or not azure_region:
                raise SDKError(missing_hint or "配音需要 Azure Speech Key 与 Region，请到「设置 · 配音线路」里填写。")
            target_lang = str(payload.get("target_lang") or "vi").strip().lower()
            source_lang = str(payload.get("source_lang") or "zh").strip().lower()
            add_subtitle = bool(payload.get("add_subtitle", True))
            voice_gender = str(payload.get("voice_gender") or config.get("local_dub_voice_gender") or "auto").strip().lower()
            azure_voice = str(
                payload.get("azure_voice")
                or payload.get("azure_voice_pack")
                or config.get("azure_voice")
                or config.get("azure_voice_pack")
                or "auto"
            ).strip()
            try:
                subtitle_pos_y = max(0.0, min(1.0, float(payload.get("subtitle_pos_y", 0.2))))
            except (TypeError, ValueError):
                subtitle_pos_y = 0.2
            dub_mode = _lane_dub_mode(payload.get("dub_mode")) or "auto"
            stop_after = str(payload.get("stop_after") or "").strip().lower()
            if dub_mode == "manual" and not payload.get("continue_dub"):
                if stop_after not in {"asr", "translate"}:
                    stop_after = "asr"

            from .local_dub import run_local_dub

            def on_progress(phase: str, percent: int, message: str) -> None:
                self._update(job_id, phase=phase, percent=percent, message=message)

            self._raise_if_cancelled(job_id)
            result = run_local_dub(
                video,
                work_root=DATA_DIR / "local_dub",
                target_lang=target_lang,
                source_lang=source_lang,
                add_subtitle=add_subtitle,
                deepseek_api_key=deepseek_key,
                dashscope_api_key=dashscope_key,
                azure_speech_key=azure_key,
                azure_speech_region=azure_region,
                subtitle_pos_y=subtitle_pos_y,
                voice_gender=voice_gender,
                azure_voice=azure_voice,
                azure_voice_pack=azure_voice,
                force=bool(payload.get("force_redub", False)),
                stop_after=stop_after,
                skip_translate=bool(payload.get("skip_translate", False)),
                force_translate=bool(payload.get("force_translate", False)),
                glossary=payload.get("glossary") or None,
                progress=on_progress,
                cancel=lambda: self._raise_if_cancelled(job_id),
            )
            usage = self._merge_usage(job_id, result.get("usage") or {})
            cost = estimate_dub_cost(config=config, **{k: usage.get(k, 0) for k in (
                "asr_seconds", "prompt_tokens", "completion_tokens", "tts_chars"
            )})
            work_dir = str(result.get("work_dir") or "")
            if result.get("status") == "awaiting_edit":
                stage = str(result.get("stage") or "asr")
                if stage == "translate":
                    msg = f"译文已出（{result.get('cue_count') or 0} 句），可再改后再配音"
                    percent = 55
                else:
                    msg = f"中文已识别（{result.get('cue_count') or 0} 句），请核对后再翻译"
                    percent = 42
                asset_id = str((self.get(job_id) or {}).get("ready_asset_id") or "").strip()
                if asset_id:
                    mark_ready_asset(asset_id, status="awaiting_edit", dub_job_id=job_id)
                self._update(
                    job_id,
                    phase="awaiting_edit",
                    percent=percent,
                    message=msg,
                    work_dir=work_dir,
                    dub_mode=dub_mode,
                    editor_stage=stage,
                    usage=usage,
                    cost=cost,
                    source_lang=source_lang,
                    target_lang=target_lang,
                )
                return

            src_video = Path(result.get("video") or "")
            if not src_video.is_file() or src_video.stat().st_size == 0:
                raise SDKError("配音视频生成失败，可重试")

            self._update(job_id, phase="downloading", percent=97, message="正在保存成片…")
            pipe = payload.get("_pipeline") if isinstance(payload.get("_pipeline"), dict) else None
            output_dir = resolve_download_dir(config.get("download_dir"))
            if pipe and str(pipe.get("staging_dir") or "").strip():
                # 1.4.0 流水线：先放批次暂存目录，质检通过后再按命名规则导出到站点文件夹
                output_dir = Path(str(pipe["staging_dir"]))
            output_dir.mkdir(parents=True, exist_ok=True)
            base = _safe_filename(str(payload.get("task_name") or video.stem))
            files: list[str] = []
            src_video = Path(result["video"])
            final_video = _unique_path(output_dir / f"{base}.{target_lang}{src_video.suffix or '.mp4'}")
            shutil.copy2(src_video, final_video)
            if not final_video.is_file() or final_video.stat().st_size == 0:
                raise SDKError("成片保存失败，可重试")
            files.append(str(final_video))
            srt = result.get("srt")
            if srt and Path(srt).is_file():
                srt_dir = output_dir / "srt"
                srt_dir.mkdir(parents=True, exist_ok=True)
                final_srt = _unique_path(srt_dir / f"{base}.{target_lang}.srt")
                shutil.copy2(srt, final_srt)
                files.append(str(final_srt))

            try:
                from .local_dub.cleanup import cleanup_work_dir

                # 流水线同一源视频的其它语言可能还在用 work_dir 里的音频，由流水线在整条结束后统一清理
                if work_dir and not pipe:
                    cleanup_work_dir(work_dir, keep_srt=True)
            except Exception:
                pass

            left = deduct_credits(float(cost.get("total_rmb") or 0))
            cost_text = cost.get("total_text") or ""
            asset_id = str((self.get(job_id) or {}).get("ready_asset_id") or "").strip()
            if asset_id:
                mark_ready_asset(
                    asset_id,
                    status="dubbed",
                    dub_engine="local",
                    dubbed_at=datetime.now().isoformat(timespec="seconds"),
                    files=files,
                    cost=cost,
                    error="",
                    missing=False,
                    source_lang=source_lang,
                    target_lang=target_lang,
                )
            done_msg = f"配音完成，本条约 {cost_text}" if cost_text else f"本地配音完成，已保存 {len(files)} 个文件"
            if client_mode(config):
                done_msg += f" · 剩余余额 ¥{left:.2f}"
            self._update(
                job_id,
                phase="succeed",
                percent=100,
                message=done_msg,
                files=files,
                source_lang=source_lang,
                target_lang=target_lang,
                work_dir=work_dir,
                dub_mode=dub_mode,
                usage=usage,
                cost=cost,
            )
        except JobCancelled:
            self._mark_cancelled(job_id)
        except Exception as exc:
            self._fail(job_id, exc)

    def _merge_usage(self, job_id: str, incoming: dict[str, Any] | None) -> dict[str, Any]:
        prev = dict((self.get(job_id) or {}).get("usage") or {})
        cur = dict(incoming or {})
        return {
            "asr_seconds": float(cur.get("asr_seconds") or prev.get("asr_seconds") or 0),
            "prompt_tokens": int(prev.get("prompt_tokens") or 0) + int(cur.get("prompt_tokens") or 0),
            "completion_tokens": int(prev.get("completion_tokens") or 0) + int(cur.get("completion_tokens") or 0),
            "tts_chars": int(cur.get("tts_chars") or prev.get("tts_chars") or 0),
            "cue_count": int(cur.get("cue_count") or prev.get("cue_count") or 0),
        }

    def _job_paths(self, job: dict[str, Any]):
        from .local_dub.editor import paths_for

        payload = dict(job.get("_payload") or {})
        video = str(payload.get("file_path") or "").strip()
        if not video:
            raise SDKError("视频文件不存在，无法打开字幕")
        lang = str(payload.get("target_lang") or job.get("target_lang") or "vi")
        return paths_for(video, DATA_DIR / "local_dub", lang)

    def get_editor(self, job_id: str) -> dict[str, Any]:
        job = self.get(job_id)
        if not job:
            raise SDKError("任务不存在")
        if str(job.get("mode") or "") != "local_dub":
            raise SDKError("只有配音任务可以编辑字幕")
        paths = self._job_paths(job)
        from .local_dub.editor import load_rows

        rows = load_rows(paths)
        if not rows:
            raise SDKError("识别尚未完成，完成后可编辑字幕")
        if str(job.get("editor_stage") or "") == "asr":
            for row in rows:
                row["vi"] = ""
        return {
            "job_id": job_id,
            "phase": job.get("phase"),
            "editor_stage": job.get("editor_stage") or "",
            "task_name": job.get("task_name") or job.get("label") or "",
            "target_lang": job.get("target_lang") or (job.get("_payload") or {}).get("target_lang") or "vi",
            "cost": job.get("cost") or {},
            "rows": rows,
        }

    def save_editor(self, job_id: str, rows: list[dict[str, Any]], *, which: str = "both") -> dict[str, Any]:
        job = self.get(job_id)
        if not job:
            raise SDKError("任务不存在")
        if str(job.get("phase") or "") not in {"awaiting_edit", "paused", "failed"}:
            raise SDKError("识别处理中，完成后可编辑字幕")
        paths = self._job_paths(job)
        from .local_dub.editor import invalidate_tts, save_rows

        saved = save_rows(paths, rows, which=which)
        invalidate_tts(paths)
        self._update(job_id, message=f"已保存 {len(saved)} 句字幕")
        return {"ok": True, "rows": saved, "count": len(saved)}

    def continue_editor(self, job_id: str, action: str) -> dict[str, Any]:
        """action=translate 保存中文后翻译；action=dub 用当前译文配音。"""
        action = str(action or "").strip().lower()
        if action not in {"translate", "dub"}:
            raise SDKError("只能翻译或配音")
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                raise SDKError("任务不存在")
            if str(job.get("mode") or "") != "local_dub":
                raise SDKError("只有配音任务可以继续")
            if str(job.get("phase") or "") not in {"awaiting_edit", "paused", "failed"}:
                raise SDKError("识别处理中，完成后可继续")
            if job_id in self.active or job_id in self.queue:
                raise SDKError("该任务已在队列中")
            payload = dict(job.get("_payload") or {})
            payload["dub_mode"] = "manual"
            payload["force_redub"] = False
            paths = self._job_paths(job)
            from .local_dub.editor import load_rows

            current_rows = load_rows(paths)
            if action == "translate":
                if any(not str(row.get("zh") or "").strip() for row in current_rows):
                    raise SDKError("有空的中文行，请先补全再翻译")
            else:
                if any(not str(row.get("vi") or "").strip() for row in current_rows):
                    raise SDKError("译文不完整，请翻译字幕并补全译文后配音。")
            if action == "translate":
                payload["stop_after"] = "translate"
                payload["force_translate"] = True
                payload["skip_translate"] = False
                payload["continue_dub"] = False
                message = "中文已确认，正在翻译…"
            else:
                payload["stop_after"] = ""
                payload["force_translate"] = False
                payload["skip_translate"] = True
                payload["continue_dub"] = True
                message = "译文已确认，正在配音…"
            job["_payload"] = payload
            job["phase"] = "queued"
            job["error"] = ""
            job["message"] = message
            self._cancel.pop(job_id, None)
            self.queue.append(job_id)
            self._save_state()
        self._dispatch()
        return self.snapshot()

    def _pause_queued_local_dub(self, except_id: str) -> int:
        """一条配音失败后，把其余还在排队的配音全部暂停，避免继续烧额度。"""
        paused = 0
        with self._lock:
            kept: list[str] = []
            for jid in self.queue:
                job = self.jobs.get(jid)
                if (
                    job
                    and jid != except_id
                    and str(job.get("mode") or "") == "local_dub"
                    and str(job.get("phase") or "") == "queued"
                    and not isinstance((job.get("_payload") or {}).get("_pipeline"), dict)
                ):
                    job["phase"] = "paused"
                    job["message"] = "因其他任务失败已暂停，确认后点「恢复」继续"
                    paused += 1
                else:
                    kept.append(jid)
            self.queue = kept
        if paused:
            self._save_state()
        return paused

    def _fail(self, job_id: str, exc: Exception) -> None:
        try:
            message = human_error(exc)
        except Exception:
            message = str(exc) or "任务失败"
        paused_n = 0
        try:
            failed_job = self.get(job_id) or {}
            mode = str(failed_job.get("mode") or "")
            is_pipeline = isinstance((failed_job.get("_payload") or {}).get("_pipeline"), dict)
            # 1.4.0：流水线任务单条失败不影响整批（流水线自己做自动重试与分流）
            if mode == "local_dub" and not is_pipeline:
                paused_n = self._pause_queued_local_dub(job_id)
            if paused_n:
                message = f"{message}（其余 {paused_n} 条配音已暂停）"
            with self._lock:
                percent = int((self.jobs.get(job_id) or {}).get("percent") or 0)
            self._update(job_id, phase="failed", percent=percent, error=message, message=message)
        except Exception:
            pass
        try:
            asset_id = str((self.get(job_id) or {}).get("ready_asset_id") or "").strip()
            if asset_id:
                mark_ready_asset(asset_id, status="failed", error=message)
        except Exception:
            pass
        if not isinstance(exc, SDKError):
            with contextlib.suppress(Exception):
                traceback.print_exc()


manager = JobManager()
