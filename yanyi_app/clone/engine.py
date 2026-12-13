"""一比一复刻：上传、按说话停顿切开、审核后提交上游。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from ..errors import SDKError
from ..local_dub.audio import ensure_ffmpeg, ensure_ffprobe
from . import prompts, split, store, yike

_LOCK = threading.RLock()
_JOB: dict[str, Any] = {}
_WORKER: threading.Thread | None = None


def ffmpeg_ready() -> bool:
    try:
        ensure_ffmpeg()
        ensure_ffprobe()
        return True
    except Exception:
        return False


def _blank() -> dict[str, Any]:
    return {
        "id": "",
        "status": "",
        "running": False,
        "percent": 0,
        "message": "",
        "error": "",
        "title": "",
        "duration": 0,
        "width": 0,
        "height": 0,
        "ratio": "adaptive",
        "segments": [],
        "products": [],
        "characters": [],
        "user_prompt": prompts.DEFAULT_USER_PROMPT,
        "model": "wan3.0-video",
        "resolution": "1080P",
        "output_seconds": "auto",
        "results": [],
    }


def public_job(job: dict[str, Any] | None) -> dict[str, Any]:
    row = dict(job or {})
    job_id = str(row.get("id") or "")
    status = str(row.get("status") or "")
    running = status in {"queued", "downloading", "probing", "splitting", "submitting", "generating"}

    def _file_url(kind: str, name: str) -> str:
        if not job_id or not name:
            return ""
        return f"/api/clone/jobs/{job_id}/media/{kind}/{name}"

    segments = []
    for item in row.get("segments") or []:
        if not isinstance(item, dict):
            continue
        seg_id = str(item.get("id") or "")
        thumb_name = Path(str(item.get("thumb") or "")).name
        clip_name = Path(str(item.get("path") or "")).name
        result_name = Path(str(item.get("result_path") or "")).name
        segments.append({
            "id": seg_id,
            "index": item.get("index"),
            "start": item.get("start"),
            "end": item.get("end"),
            "duration": item.get("duration"),
            "reason": item.get("reason") or "",
            "reason_text": split.REASON_TEXT.get(str(item.get("reason") or ""), ""),
            "extra_prompt": str(item.get("extra_prompt") or ""),
            "status": str(item.get("status") or ""),
            "message": str(item.get("message") or ""),
            "task_id": str(item.get("task_id") or ""),
            "thumb": _file_url("thumb", thumb_name),
            "url": _file_url("segment", clip_name),
            "result_url": _file_url("result", result_name) if result_name else "",
            "result_remote": str(item.get("result_url") or ""),
        })

    def _assets(kind: str, items: Any) -> list[dict[str, Any]]:
        out = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            name = Path(str(item.get("path") or "")).name
            out.append({
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or name),
                "url": _file_url(kind, name),
            })
        return out

    source_name = Path(str(row.get("source_path") or "")).name
    return {
        "id": job_id,
        "status": status,
        "running": running,
        "percent": int(row.get("percent") or 0),
        "message": str(row.get("message") or ""),
        "error": str(row.get("error") or ""),
        "title": str(row.get("title") or ""),
        "duration": row.get("duration") or 0,
        "width": row.get("width") or 0,
        "height": row.get("height") or 0,
        "fps": row.get("fps") or 0,
        "ratio": str(row.get("ratio") or "adaptive"),
        "split_needed": bool(row.get("split_needed")),
        "source_url": _file_url("source", source_name),
        "segments": segments,
        "products": _assets("product", row.get("products")),
        "characters": _assets("character", row.get("characters")),
        "user_prompt": str(row.get("user_prompt") or prompts.DEFAULT_USER_PROMPT),
        "model": yike.normalize_model(str(row.get("model") or "wan3.0-video")),
        "resolution": yike.normalize_resolution(
            str(row.get("resolution") or "1080P"),
            str(row.get("model") or "wan3.0-video"),
        ),
        "output_seconds": yike.normalize_output_seconds(
            row.get("output_seconds"),
            str(row.get("model") or "wan3.0-video"),
        ),
        "created_at": str(row.get("created_at") or ""),
        "updated_at": str(row.get("updated_at") or ""),
        "locked_preview": prompts.locked_rules(
            product_count=len(row.get("products") or []),
            character_count=len(row.get("characters") or []),
        ),
    }


def current_job() -> dict[str, Any]:
    with _LOCK:
        if _JOB.get("id"):
            return dict(_JOB)
    rows = store.list_jobs()
    return dict(rows[0]) if rows else {}


def job_status() -> dict[str, Any]:
    return public_job(current_job())


def bootstrap() -> dict[str, Any]:
    from ..extract_pool import list_extracted, public_extracted

    settings = store.public_settings()
    jobs = [public_job(row) for row in store.list_jobs()[:16]]
    current = job_status()
    if current.get("id") and all(row.get("id") != current["id"] for row in jobs):
        jobs.insert(0, current)
    extracted = [public_extracted(row) for row in list_extracted()[:16]]
    return {
        "ffmpeg": ffmpeg_ready(),
        "settings": settings,
        "job": current,
        "jobs": jobs,
        "extracted": extracted,
        "prompt": prompts.public_prompt_help(),
    }


def media_file(job_id: str, kind: str, name: str) -> Path:
    safe = Path(str(name or "")).name
    if not safe or ".." in safe:
        raise SDKError("文件不存在")
    folder = store.job_dir(job_id)
    mapping = {
        "source": folder,
        "segment": folder / "segments",
        "thumb": folder / "thumbs",
        "product": folder / "products",
        "character": folder / "characters",
        "result": folder / "results",
    }
    root = mapping.get(str(kind or ""))
    if root is None:
        raise SDKError("文件不存在")
    path = root / safe
    if not path.is_file():
        raise SDKError("文件不存在")
    try:
        path.resolve().relative_to(folder.resolve())
    except ValueError as exc:
        raise SDKError("文件不存在") from exc
    return path


def _set(job: dict[str, Any], **fields: Any) -> None:
    job.update(fields)
    store.upsert_job(job)
    with _LOCK:
        if not _JOB.get("id") or _JOB.get("id") == job.get("id"):
            _JOB.clear()
            _JOB.update(job)


def pick_video() -> str:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.wm_attributes("-topmost", 1)
    except Exception:
        pass
    try:
        chosen = filedialog.askopenfilename(
            title="选择要复刻的视频",
            filetypes=[
                ("视频", "*.mp4 *.mov *.mkv *.avi *.webm *.m4v"),
                ("所有文件", "*.*"),
            ],
        )
        return str(chosen or "")
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def start_upload(upload) -> dict[str, Any]:
    if not ffmpeg_ready():
        raise SDKError("本机没有 ffmpeg，无法识别时长和切开视频")
    job_id = store.new_id("c")
    folder = store.job_dir(job_id)
    saved = store.save_upload(upload, folder=folder, prefix="src", allowed=store.VIDEO_EXTS, limit_mb=600)
    return _begin(job_id, saved, title=saved.get("name") or "参考视频")


def start_path(path: str) -> dict[str, Any]:
    if not ffmpeg_ready():
        raise SDKError("本机没有 ffmpeg，无法识别时长和切开视频")
    src = Path(str(path or "")).expanduser()
    if not src.is_file():
        raise SDKError("视频不存在")
    job_id = store.new_id("c")
    saved = store.copy_local_video(src, store.job_dir(job_id))
    return _begin(job_id, saved, title=src.name)


def start_extracted(item_id: str) -> dict[str, Any]:
    from ..extract_pool import get_extracted

    item = get_extracted(item_id)
    if not item:
        raise SDKError("没有这条提取记录")
    src = Path(str(item.get("path") or ""))
    if not src.is_file():
        raise SDKError("提取的视频已经不在了，请重新提取")
    job = start_path(str(src))
    title = str(item.get("title") or item.get("name") or "").strip()
    if title and job.get("id"):
        found = store.get_job(str(job["id"]))
        if found:
            found["title"] = title[:120]
            store.upsert_job(found)
            return public_job(found)
    return job


def start_douyin(text: str) -> dict[str, Any]:
    from ..douyin import collect_douyin_urls

    if not ffmpeg_ready():
        raise SDKError("本机没有 ffmpeg，无法识别时长和切开视频")
    urls = collect_douyin_urls(text)
    if not urls:
        raise SDKError("没有识别到抖音链接。请粘贴 v.douyin.com 分享口令或完整链接。")
    job_id = store.new_id("c")
    return _begin(
        job_id,
        {"path": "", "name": ""},
        title="抖音视频",
        douyin_url=urls[0],
        message="正在提取抖音视频",
    )


def _begin(job_id: str, saved: dict[str, Any], title: str, **extra: Any) -> dict[str, Any]:
    global _WORKER
    settings = store.load_settings()
    job = {
        "id": job_id,
        "status": "queued",
        "percent": 4,
        "message": str(extra.pop("message", "") or "正在识别时长"),
        "error": "",
        "title": str(title or "参考视频")[:120],
        "source_path": saved.get("path") or "",
        "source_name": saved.get("name") or "",
        "douyin_url": "",
        "duration": 0,
        "width": 0,
        "height": 0,
        "fps": 0,
        "ratio": settings.get("ratio") or "adaptive",
        "split_needed": False,
        "segments": [],
        "products": [],
        "characters": [],
        "user_prompt": prompts.DEFAULT_USER_PROMPT,
        "model": yike.normalize_model(str(settings.get("default_model") or settings.get("yike_model") or "wan3.0-video")),
        "resolution": yike.normalize_resolution(
            str(settings.get("yike_resolution") or "1080P"),
            str(settings.get("default_model") or "wan3.0-video"),
        ),
        "output_seconds": yike.normalize_output_seconds(
            settings.get("yike_duration") or "auto",
            str(settings.get("default_model") or "wan3.0-video"),
        ),
        "created_at": store.now_iso(),
        "updated_at": store.now_iso(),
    }
    job.update({key: value for key, value in extra.items() if value is not None})
    store.upsert_job(job)
    with _LOCK:
        _JOB.clear()
        _JOB.update(job)
    worker = threading.Thread(target=_split_worker, args=(job_id,), daemon=True, name=f"clone-split-{job_id}")
    _WORKER = worker
    worker.start()
    return public_job(job)


def _download_douyin(job: dict[str, Any]) -> Path:
    from ..douyin import download_video
    from ..extract_pool import remember_extracted

    url = str(job.get("douyin_url") or "").strip()
    if not url:
        raise SDKError("没有抖音链接")
    dest = store.job_dir(str(job["id"]))
    _set(job, status="downloading", percent=6, message="正在提取抖音视频")

    def on_progress(percent: int) -> None:
        current = store.get_job(str(job["id"])) or job
        _set(current, status="downloading", percent=min(42, 6 + max(0, int(percent)) * 36 // 100), message="正在提取抖音视频")

    meta: dict[str, Any] = {}
    path = download_video(url, dest, progress_callback=on_progress, meta=meta)
    title = str(meta.get("title") or "").strip() or path.stem
    saved = store.copy_local_video(path, dest) if path.parent.resolve() != dest.resolve() else {
        "id": path.stem,
        "name": path.name,
        "ext": path.suffix.lower(),
        "path": str(path),
        "size": path.stat().st_size,
    }
    src = Path(str(saved.get("path") or path))
    try:
        remember_extracted(path=src, url=url, title=title, duration=float(meta.get("duration") or 0))
    except Exception:
        pass
    current = store.get_job(str(job["id"])) or job
    _set(current, title=title[:120], source_path=str(src), source_name=src.name, percent=44, message="提取完成，正在识别时长")
    return src


def _split_worker(job_id: str) -> None:
    job = store.get_job(job_id)
    if not job:
        return
    try:
        src = Path(str(job.get("source_path") or ""))
        if str(job.get("douyin_url") or "").strip() and not src.is_file():
            src = _download_douyin(job)
            job = store.get_job(job_id) or job
        if not src.is_file():
            raise SDKError("视频文件不存在")
        from_douyin = bool(str(job.get("douyin_url") or "").strip())
        _set(job, status="probing", percent=46 if from_douyin else 8, message="正在识别时长")
        info = split.probe_video(src)
        duration = float(info.get("duration") or 0)
        if duration <= 0:
            raise SDKError("无法读取视频时长")
        _set(
            job,
            duration=duration,
            width=info.get("width") or 0,
            height=info.get("height") or 0,
            fps=info.get("fps") or 0,
            ratio=info.get("ratio") or job.get("ratio") or "adaptive",
            split_needed=split.too_long(duration),
            percent=52 if from_douyin else 18,
            message=f"视频 {split.fmt_seconds(duration)}" + ("，正在按说话停顿切开" if split.too_long(duration) else "，无需切开"),
        )
        job = store.get_job(job_id) or job
        _set(job, status="splitting", percent=58 if from_douyin else 28, message="正在识别语句停顿")
        detected = split.detect_cut_candidates(src, duration)
        plan = split.plan_segments(
            duration,
            detected.get("scenes"),
            detected.get("completes"),
            detected.get("silences"),
            detected.get("quiet"),
            detected.get("breaths"),
        )
        folder = store.job_dir(job_id)
        seg_dir = folder / "segments"
        thumb_dir = folder / "thumbs"
        seg_dir.mkdir(parents=True, exist_ok=True)
        thumb_dir.mkdir(parents=True, exist_ok=True)
        segments: list[dict[str, Any]] = []
        total = max(1, len(plan))
        for item in plan:
            index = int(item.get("index") or 0)
            start = float(item.get("start") or 0)
            length = float(item.get("duration") or 0)
            seg_id = store.new_id("s")
            clip = seg_dir / f"{seg_id}.mp4"
            thumb = thumb_dir / f"{seg_id}.jpg"
            _set(job, percent=(58 if from_douyin else 30) + int((38 if from_douyin else 50) * (index / total)), message=f"正在切开第 {index + 1}/{total} 段")
            split.cut_segment(src, clip, start, length)
            try:
                split.grab_thumb(clip, thumb, min(1.0, max(0.2, length / 2)))
            except Exception:
                thumb = Path()
            segments.append({
                "id": seg_id,
                "index": index,
                "start": start,
                "end": float(item.get("end") or start + length),
                "duration": round(length, 3),
                "reason": item.get("reason") or "",
                "path": str(clip),
                "thumb": str(thumb) if thumb.is_file() else "",
                "extra_prompt": "",
                "status": "review",
                "message": "",
                "task_id": "",
                "result_url": "",
                "result_path": "",
            })
            job = store.get_job(job_id) or job
        _set(
            job,
            status="review",
            percent=100,
            message="分段已完成，请检查分段后上传产品图",
            segments=segments,
            error="",
        )
    except Exception as exc:
        job = store.get_job(job_id) or job
        _set(job, status="failed", percent=100, message="切开失败", error=str(exc)[:240])


def rewind(job_id: str, to: str) -> dict[str, Any]:
    job = store.get_job(job_id)
    if not job:
        raise SDKError("没有这条任务")
    status = str(job.get("status") or "")
    if status in {"queued", "downloading", "probing", "splitting", "submitting", "generating"}:
        raise SDKError("正在处理，等完成后再返回")
    target = str(to or "").strip()
    if target == "review":
        if not job.get("segments"):
            raise SDKError("还没有分段")
        _set(job, status="review", message="请检查分段", error="")
    elif target == "ready":
        if not job.get("segments"):
            raise SDKError("还没有分段")
        segments = []
        for item in job.get("segments") or []:
            row = dict(item)
            row["status"] = "review"
            row["message"] = ""
            row["task_id"] = ""
            segments.append(row)
        _set(job, status="ready", message="请上传产品图并填写提示词", error="", segments=segments)
    else:
        raise SDKError("不能返回到这一步")
    return public_job(store.get_job(job_id))


def retry_failed(job_id: str, *, all_segments: bool = False, segment_id: str = "") -> dict[str, Any]:
    job = store.get_job(job_id)
    if not job:
        raise SDKError("没有这条任务")
    if str(job.get("status") or "") in {"submitting", "generating"}:
        return public_job(job)
    want = str(segment_id or "").strip()
    segments = []
    pending = 0
    for item in job.get("segments") or []:
        row = dict(item)
        status = str(row.get("status") or "")
        sid = str(row.get("id") or "")
        hit = all_segments or (want and sid == want) or (not want and not all_segments and status == "failed")
        if hit:
            row["status"] = "review"
            row["message"] = ""
            row["task_id"] = ""
            pending += 1
        segments.append(row)
    if not pending:
        raise SDKError("没有要重试的分段")
    job["segments"] = segments
    store.upsert_job(job)
    return submit(job_id)


def confirm_segments(job_id: str) -> dict[str, Any]:
    job = store.get_job(job_id)
    if not job:
        raise SDKError("没有这条任务")
    if str(job.get("status") or "") not in {"review", "ready"}:
        raise SDKError("还没有可审核的分段")
    if not job.get("segments"):
        raise SDKError("没有分段")
    _set(job, status="ready", message="请上传产品图并填写提示词")
    return public_job(store.get_job(job_id))


def save_prompt(job_id: str, data: dict[str, Any]) -> dict[str, Any]:
    job = store.get_job(job_id)
    if not job:
        raise SDKError("没有这条任务")
    if "user_prompt" in data:
        job["user_prompt"] = str(data.get("user_prompt") or "").strip()[:8000]
    if data.get("model"):
        job["model"] = yike.normalize_model(str(data.get("model")))
    model = yike.normalize_model(str(job.get("model") or "wan3.0-video"))
    if data.get("resolution"):
        job["resolution"] = yike.normalize_resolution(str(data.get("resolution") or ""), model)
    if "output_seconds" in data:
        job["output_seconds"] = yike.normalize_output_seconds(data.get("output_seconds"), model)
    if data.get("ratio"):
        job["ratio"] = str(data.get("ratio") or "").strip()
    extras = data.get("segment_prompts") if isinstance(data.get("segment_prompts"), dict) else {}
    if extras:
        segments = []
        for item in job.get("segments") or []:
            row = dict(item)
            token = str(row.get("id") or "")
            if token in extras:
                row["extra_prompt"] = str(extras.get(token) or "").strip()[:2000]
            segments.append(row)
        job["segments"] = segments
    store.upsert_job(job)
    return public_job(job)


def add_images(job_id: str, kind: str, uploads) -> dict[str, Any]:
    job = store.get_job(job_id)
    if not job:
        raise SDKError("没有这条任务")
    if kind not in {"product", "character"}:
        raise SDKError("只接受产品图或人物图")
    folder = store.job_dir(job_id) / ("products" if kind == "product" else "characters")
    key = "products" if kind == "product" else "characters"
    limit = 6 if kind == "product" else 3
    rows = list(job.get(key) or [])
    for upload in uploads or []:
        if not getattr(upload, "filename", ""):
            continue
        if len(rows) >= limit:
            raise SDKError("产品图最多 6 张，人物图最多 3 张")
        rows.append(store.save_upload(upload, folder=folder, prefix=kind[:1], allowed=store.IMAGE_EXTS, limit_mb=20))
    job[key] = rows
    if str(job.get("status") or "") == "review" and rows:
        job["status"] = "ready"
    store.upsert_job(job)
    return public_job(job)


def remove_image(job_id: str, kind: str, asset_id: str) -> dict[str, Any]:
    job = store.get_job(job_id)
    if not job:
        raise SDKError("没有这条任务")
    key = "products" if kind == "product" else "characters"
    token = str(asset_id or "").strip()
    kept = []
    for item in job.get(key) or []:
        if str(item.get("id") or "") == token:
            Path(str(item.get("path") or "")).unlink(missing_ok=True)
            continue
        kept.append(item)
    job[key] = kept
    store.upsert_job(job)
    return public_job(job)


def submit(job_id: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    global _WORKER
    job = store.get_job(job_id)
    if not job:
        raise SDKError("没有这条任务")
    if str(job.get("status") or "") in {"submitting", "generating"}:
        return public_job(job)
    if data:
        save_prompt(job_id, data)
        job = store.get_job(job_id) or job
    if not job.get("products"):
        raise SDKError("请先上传至少一张产品图")
    if not job.get("segments"):
        raise SDKError("还没有分段")
    if not str(job.get("user_prompt") or "").strip():
        job["user_prompt"] = prompts.DEFAULT_USER_PROMPT
    store.yike_creds()
    _set(job, status="submitting", percent=6, message="正在提交万镜一刻", error="")
    worker = threading.Thread(target=_generate_worker, args=(job_id,), daemon=True, name=f"clone-gen-{job_id}")
    _WORKER = worker
    worker.start()
    return public_job(store.get_job(job_id))


def _generate_worker(job_id: str) -> None:
    job = store.get_job(job_id)
    if not job:
        return
    try:
        _set(job, status="generating", percent=10, message="正在上传参考素材")
        creds = store.yike_creds()
        product_urls = [yike.publish_file(Path(str(item["path"]))) for item in job.get("products") or []]
        character_urls = [yike.publish_file(Path(str(item["path"]))) for item in job.get("characters") or []]
        image_urls = product_urls + character_urls
        settings = store.load_settings()
        segments = [dict(item) for item in job.get("segments") or []]
        total = max(1, len(segments))
        done = 0
        failed = 0
        for index, item in enumerate(segments):
            job = store.get_job(job_id) or job
            if str(item.get("status") or "") == "done" and Path(str(item.get("result_path") or "")).is_file():
                done += 1
                continue
            _set(job, percent=12 + int(80 * (index / total)), message=f"正在生成片段 {index + 1}/{total}")
            try:
                result_path = _run_segment(
                    job,
                    item,
                    image_urls=image_urls,
                    product_count=len(product_urls),
                    character_count=len(character_urls),
                    creds=creds,
                    settings=settings,
                )
                item["status"] = "done"
                item["message"] = "已完成"
                item["result_path"] = str(result_path)
                done += 1
            except Exception as exc:
                item["status"] = "failed"
                item["message"] = str(exc)[:200]
                failed += 1
            segments[index] = item
            job = store.get_job(job_id) or job
            job["segments"] = segments
            store.upsert_job(job)
        job = store.get_job(job_id) or job
        if failed and not done:
            _set(job, status="failed", percent=100, message="上游生成失败", error=segments[0].get("message") or "失败", segments=segments)
        elif failed:
            _set(job, status="done", percent=100, message=f"完成 {done} 段，失败 {failed} 段", segments=segments)
        else:
            _set(job, status="done", percent=100, message="全部完成", error="", segments=segments)
    except Exception as exc:
        job = store.get_job(job_id) or job
        _set(job, status="failed", percent=100, message="提交失败", error=str(exc)[:240])


def _run_segment(
    job: dict[str, Any],
    item: dict[str, Any],
    *,
    image_urls: list[str],
    product_count: int,
    character_count: int,
    creds: dict[str, str],
    settings: dict[str, Any],
) -> Path:
    clip = Path(str(item.get("path") or ""))
    if not clip.is_file():
        raise SDKError("分段文件不存在")
    segment_seconds = float(item.get("duration") or split.probe_video(clip).get("duration") or 5)
    model = yike.normalize_model(str(job.get("model") or settings.get("default_model") or "wan3.0-video"))
    duration = yike.resolve_output_seconds(
        job.get("output_seconds") or settings.get("yike_duration") or "auto",
        segment_seconds,
        model,
    )
    prompt = prompts.assemble_prompt(
        str(job.get("user_prompt") or ""),
        product_count=product_count,
        character_count=character_count,
        duration=duration,
        extra=str(item.get("extra_prompt") or ""),
    )
    folder = store.job_dir(str(job["id"])) / "results"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{item.get('id')}.mp4"
    ratio = str(job.get("ratio") or settings.get("ratio") or "adaptive")
    resolution = yike.normalize_resolution(
        str(job.get("resolution") or settings.get("yike_resolution") or "1080P"),
        model,
    )
    video_url = yike.publish_file(clip)
    created = yike.create_reference_video(
        prompt,
        image_urls=image_urls,
        video_urls=[video_url],
        duration=duration,
        resolution=resolution,
        ratio=ratio,
        model=model,
        width=int(job.get("width") or 0),
        height=int(job.get("height") or 0),
        creds=creds,
    )
    item["task_id"] = created.get("task_id") or ""
    polled = yike.poll(str(created.get("task_id") or ""), creds=creds)
    item["result_url"] = polled.get("url") or ""
    yike.download(str(polled.get("url") or ""), dest)
    return dest


def open_result(job_id: str) -> dict[str, Any]:
    folder = store.job_dir(job_id) / "results"
    folder.mkdir(parents=True, exist_ok=True)
    import os
    import subprocess
    import sys

    path = str(folder)
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])
    return {"ok": True, "path": path}


def delete_job(job_id: str) -> dict[str, Any]:
    store.delete_job(job_id)
    with _LOCK:
        if _JOB.get("id") == job_id:
            _JOB.clear()
    return {"ok": True, "job": job_status(), "jobs": [public_job(row) for row in store.list_jobs()[:16]]}
