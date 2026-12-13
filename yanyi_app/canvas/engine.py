"""生图、出视频：Apimart 与 youkou 并存，按所选模型走对应上游。"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..errors import SDKError
from ..maker import gateway
from ..maker.storyboard import nearest_duration, video_duration_spec
from . import store
from . import youkou

_JOBS: dict[str, threading.Thread] = {}
_LOCK = threading.Lock()
MAX_BUSY = 3


def _catalog() -> dict[str, Any]:
    cached = store.load_catalog_cache()
    if cached.get("models"):
        return cached
    try:
        return store.refresh_catalog().get("catalog") or store.load_catalog_cache()
    except Exception:
        return cached


def _youkou_ids() -> set[str]:
    return store.youkou_model_ids(_catalog())


def resolve_provider(kind: str, override: str = "") -> tuple[str, str]:
    token = str(override or "").strip()
    youkou_ids = _youkou_ids()
    apimart = store.load_apimart()
    apimart_models = apimart.get("models") if isinstance(apimart.get("models"), dict) else {}
    if token:
        if token in youkou_ids:
            return "youkou", token
        return "apimart", token
    if str(apimart.get("api_key") or "").strip() and str(apimart_models.get(kind) or "").strip():
        return "apimart", str(apimart_models.get(kind) or "").strip()
    gateway_row = store.load_gateway()
    confirmed = str((gateway_row.get("models") or {}).get(kind) or "").strip()
    if gateway_row.get("confirmed") and confirmed:
        return "youkou", confirmed
    raise SDKError("请先在画布设置里填写 Apimart 或 youkou，并选择模型")


def _youkou_row(kind: str, model_id: str) -> dict[str, Any]:
    return youkou.model_row(_catalog(), model_id)


def _download_youkou(url: str, kind: str, creds: dict[str, str], task_id: str = "") -> dict[str, Any]:
    parsed = urlparse(url or "")
    suffix = Path(parsed.path).suffix.lower()
    if kind == "video" and suffix not in {".mp4", ".webm", ".mov"}:
        suffix = ".mp4"
    if kind == "image" and suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
        suffix = ".png"
    tmp = store.assets_dir() / f"tmp-{store.new_id('t')}{suffix}"
    youkou.download_result(url, tmp, creds=creds, task_id=task_id)
    try:
        return store.save_downloaded(tmp, prefix="g", kind=kind)
    finally:
        tmp.unlink(missing_ok=True)


def _download_apimart(url: str, kind: str) -> dict[str, Any]:
    parsed = urlparse(url or "")
    suffix = Path(parsed.path).suffix.lower()
    if kind == "video" and suffix not in {".mp4", ".webm", ".mov"}:
        suffix = ".mp4"
    if kind == "image" and suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
        suffix = ".png"
    tmp = store.assets_dir() / f"tmp-{store.new_id('t')}{suffix}"
    gateway.download_result(url, tmp)
    try:
        return store.save_downloaded(tmp, prefix="g", kind=kind)
    finally:
        tmp.unlink(missing_ok=True)


def _ensure_capacity() -> None:
    if store.busy_count() >= MAX_BUSY:
        raise SDKError("最多同时 3 个任务，等当前这几条出完")


def _as_paths(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item).strip()]
    return [str(value)]


def _finish_node(job: dict[str, Any], asset_id: str) -> None:
    board_id = str(job.get("board_id") or "")
    node_id = str(job.get("node_id") or "")
    if not board_id or not node_id or not asset_id:
        return
    try:
        store.attach_node_asset(board_id, node_id, asset_id)
    except SDKError:
        return


def _wait_apimart_task(task_id: str, kind: str, timeout: float) -> str:
    deadline = time.time() + timeout
    last_error = "上游任务超时"
    while time.time() < deadline:
        payload = gateway.get_task(task_id)
        status = gateway.normalize_status(payload)
        if status in {"pending", "processing"}:
            time.sleep(4 if kind == "image" else 6)
            continue
        if status == "failed":
            msg = gateway.first_defined(payload, "error", "message")
            if isinstance(msg, dict):
                msg = msg.get("message")
            raise SDKError(str(msg or "上游生成失败"))
        if status != "completed":
            raise SDKError(f"上游状态异常：{status or '空'}")
        urls = gateway.extract_result_urls(payload, kind)
        if not urls:
            raise SDKError("生成完成但没有下载地址")
        return urls[0]
    raise SDKError(last_error)


def _upload_apimart_images(paths: list[str], limit: int = 4) -> list[str]:
    urls: list[str] = []
    for item in paths[:limit]:
        path = Path(item)
        if path.is_file():
            urls.append(gateway.upload_image(path))
    return urls


def _run_youkou_image(job_id: str, ref_paths: list[str]) -> None:
    job = store.get_job(job_id)
    store.patch_job(job_id, status="running", message="正在出图")
    creds = youkou.credentials(store.load_gateway())
    row = _youkou_row("image", str(job.get("model") or ""))
    prompt = str(job.get("prompt") or "").strip()
    youkou.assert_prompt(prompt)
    key = str(job.get("idempotency_key") or "") or youkou.new_idempotency_key()
    store.patch_job(job_id, idempotency_key=key, model=row["id"], message="youkou 出图中")
    edit = bool(ref_paths) and "images/edits" in " ".join(row.get("endpoints") or []).lower()
    result = youkou.create_image(
        row,
        prompt,
        images=ref_paths,
        size=str(job.get("size") or ""),
        n=1,
        creds=creds,
        idempotency_key=key,
        edit=edit,
    )
    task_id = str(result.get("task_id") or "")
    request_id = str(result.get("request_id") or "")
    store.patch_job(job_id, task_id=task_id, request_id=request_id)
    urls = result.get("urls") or []
    if not urls:
        raise SDKError("出图完成但没有下载地址")
    asset = _download_youkou(urls[0], "image", creds, task_id)
    store.patch_job(job_id, status="done", message="已完成", asset_id=asset["id"])
    _finish_node(store.get_job(job_id), asset["id"])


def _run_apimart_image(job_id: str, ref_paths: list[str]) -> None:
    job = store.get_job(job_id)
    store.patch_job(job_id, status="running", message="正在出图")
    gateway.credentials()
    model = str(job.get("model") or "").strip() or resolve_provider("image")[1]
    prompt = str(job.get("prompt") or "").strip()
    size = str(job.get("size") or "1:1")
    if size not in {"1:1", "16:9", "9:16", "21:9"}:
        size = "1:1"
    body: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "size": size,
        "resolution": "1k",
        "n": 1,
    }
    image_urls = _upload_apimart_images(ref_paths)
    if image_urls:
        body["image_urls"] = image_urls
    task_id = gateway.create_image(body)
    store.patch_job(job_id, task_id=task_id, model=model, message="Apimart 出图中")
    url = _wait_apimart_task(task_id, "image", 480)
    asset = _download_apimart(url, "image")
    store.patch_job(job_id, status="done", message="已完成", asset_id=asset["id"])
    _finish_node(store.get_job(job_id), asset["id"])


def _run_youkou_video(job_id: str, ref_paths: list[str]) -> None:
    job = store.get_job(job_id)
    store.patch_job(job_id, status="running", message="正在出视频")
    creds = youkou.credentials(store.load_gateway())
    row = _youkou_row("video", str(job.get("model") or ""))
    prompt = str(job.get("prompt") or "").strip()
    youkou.assert_prompt(prompt)
    key = str(job.get("idempotency_key") or "") or youkou.new_idempotency_key()
    store.patch_job(job_id, idempotency_key=key, model=row["id"], message="youkou 出视频中")
    result = youkou.create_video(
        row,
        prompt,
        images=ref_paths,
        videos=_as_paths(job.get("video_paths")),
        audios=[],
        duration=job.get("duration") or "",
        ratio=str(job.get("size") or ""),
        creds=creds,
        idempotency_key=key,
    )
    task_id = str(result.get("task_id") or "")
    request_id = str(result.get("request_id") or "")
    store.patch_job(job_id, task_id=task_id, request_id=request_id)
    urls = result.get("urls") or []
    url = urls[0] if urls else ""
    asset = _download_youkou(url, "video", creds, task_id)
    store.patch_job(job_id, status="done", message="已完成", asset_id=asset["id"])
    _finish_node(store.get_job(job_id), asset["id"])


def _run_apimart_video(job_id: str, ref_paths: list[str]) -> None:
    job = store.get_job(job_id)
    store.patch_job(job_id, status="running", message="正在出视频")
    gateway.credentials()
    model = str(job.get("model") or "").strip() or resolve_provider("video")[1]
    prompt = str(job.get("prompt") or "").strip()
    spec = video_duration_spec(model)
    try:
        seconds = float(job.get("duration") or 10)
    except (TypeError, ValueError):
        seconds = 10
    duration = nearest_duration(seconds, spec)
    ratio = str(job.get("size") or "16:9")
    if ratio not in {"1:1", "16:9", "9:16"}:
        ratio = "16:9"
    body: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "duration": duration,
        "aspect_ratio": ratio,
        "resolution": "480p" if str(model).lower().startswith("grok-imagine") else "720p",
    }
    image_urls = _upload_apimart_images(ref_paths)
    if image_urls:
        body["image_urls"] = image_urls
    task_id = gateway.create_video(body)
    store.patch_job(job_id, task_id=task_id, model=model, duration=duration, message="Apimart 出视频中")
    url = _wait_apimart_task(task_id, "video", 900)
    asset = _download_apimart(url, "video")
    store.patch_job(job_id, status="done", message="已完成", asset_id=asset["id"])
    _finish_node(store.get_job(job_id), asset["id"])


def _run_image(job_id: str, ref_paths: list[str]) -> None:
    try:
        job = store.get_job(job_id)
        if str(job.get("provider") or "") == "youkou":
            _run_youkou_image(job_id, ref_paths)
        else:
            _run_apimart_image(job_id, ref_paths)
    except Exception as exc:
        store.patch_job(job_id, status="failed", message=str(exc)[:200])
    finally:
        with _LOCK:
            _JOBS.pop(job_id, None)


def _run_video(job_id: str, ref_paths: list[str]) -> None:
    try:
        job = store.get_job(job_id)
        if str(job.get("provider") or "") == "youkou":
            _run_youkou_video(job_id, ref_paths)
        else:
            _run_apimart_video(job_id, ref_paths)
    except Exception as exc:
        store.patch_job(job_id, status="failed", message=str(exc)[:200])
    finally:
        with _LOCK:
            _JOBS.pop(job_id, None)


def _queue(kind: str, job: dict[str, Any], ref_paths: list[str]) -> dict[str, Any]:
    store.upsert_job(job)
    target = _run_image if kind == "image" else _run_video
    thread = threading.Thread(target=target, args=(job["id"], ref_paths), daemon=True)
    with _LOCK:
        _JOBS[job["id"]] = thread
    thread.start()
    return store.public_job(store.get_job(job["id"]))


def start_image(prompt: str, size: str, ref_path: Any = "", extra: dict[str, Any] | None = None) -> dict[str, Any]:
    extra = extra or {}
    text = str(prompt or "").strip()
    if not text:
        raise SDKError("先写提示词")
    provider, model_id = resolve_provider("image", str(extra.get("model") or ""))
    if provider == "youkou":
        text = youkou.assert_prompt(text)
        youkou.credentials(store.load_gateway())
        _youkou_row("image", model_id)
    else:
        gateway.credentials()
        text = text[:4000]
    try:
        count = int(extra.get("count") or 1)
    except (TypeError, ValueError):
        count = 1
    count = max(1, min(4, count))
    refs = _as_paths(ref_path) + _as_paths(extra.get("ref_paths"))
    last: dict[str, Any] | None = None
    for _ in range(count):
        _ensure_capacity()
        stamp = store.now_iso()
        job = {
            "id": store.new_id("i"),
            "kind": "image",
            "provider": provider,
            "prompt": text,
            "size": str(size or extra.get("size") or ""),
            "quality": str(extra.get("quality") or ""),
            "model": model_id,
            "api_mode": "",
            "category": str(extra.get("category") or "")[:40],
            "duration": 0,
            "status": "pending",
            "message": "排队中",
            "asset_id": "",
            "board_id": str(extra.get("board_id") or ""),
            "node_id": str(extra.get("node_id") or ""),
            "idempotency_key": youkou.new_idempotency_key() if provider == "youkou" else "",
            "created_at": stamp,
            "updated_at": stamp,
        }
        last = _queue("image", job, refs)
    return last or {}


def start_video(prompt: str, duration: int, ref_path: Any = "", extra: dict[str, Any] | None = None) -> dict[str, Any]:
    extra = extra or {}
    text = str(prompt or "").strip()
    if not text:
        raise SDKError("先写提示词")
    provider, model_id = resolve_provider("video", str(extra.get("model") or ""))
    if provider == "youkou":
        text = youkou.assert_prompt(text)
        youkou.credentials(store.load_gateway())
        _youkou_row("video", model_id)
    else:
        gateway.credentials()
        text = text[:4000]
    try:
        count = int(extra.get("count") or 1)
    except (TypeError, ValueError):
        count = 1
    count = max(1, min(4, count))
    refs = _as_paths(ref_path) + _as_paths(extra.get("ref_paths"))
    clips = _as_paths(extra.get("video_paths"))
    last: dict[str, Any] | None = None
    for _ in range(count):
        _ensure_capacity()
        stamp = store.now_iso()
        job = {
            "id": store.new_id("v"),
            "kind": "video",
            "provider": provider,
            "prompt": text,
            "size": str(extra.get("size") or extra.get("ratio") or ""),
            "quality": str(extra.get("quality") or ""),
            "model": model_id,
            "api_mode": "",
            "category": str(extra.get("category") or "")[:40],
            "duration": duration if duration not in (None, "") else extra.get("duration") or "",
            "status": "pending",
            "message": "排队中",
            "asset_id": "",
            "board_id": str(extra.get("board_id") or ""),
            "node_id": str(extra.get("node_id") or ""),
            "video_paths": clips,
            "idempotency_key": youkou.new_idempotency_key() if provider == "youkou" else "",
            "created_at": stamp,
            "updated_at": stamp,
        }
        last = _queue("video", job, refs)
    return last or {}


def _pick_dialog(title: str, filetypes: list[tuple[str, str]], multiple: bool = False) -> list[str]:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.wm_attributes("-topmost", 1)
    except Exception:
        pass
    try:
        if multiple:
            chosen = filedialog.askopenfilenames(title=title, filetypes=filetypes)
            return [str(item) for item in (chosen or []) if item]
        chosen = filedialog.askopenfilename(title=title, filetypes=filetypes)
        return [str(chosen)] if chosen else []
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def pick_image() -> str:
    rows = _pick_dialog(
        "选择要放到画布的图片",
        [("图片", "*.jpg *.jpeg *.png *.webp *.gif"), ("所有文件", "*.*")],
    )
    return rows[0] if rows else ""


def pick_files(kind: str, multiple: bool = False) -> list[str]:
    kinds = {
        "image": [("图片", "*.jpg *.jpeg *.png *.webp *.gif"), ("所有文件", "*.*")],
        "video": [("视频", "*.mp4 *.webm *.mov"), ("所有文件", "*.*")],
        "audio": [("音频", "*.mp3 *.wav *.m4a"), ("所有文件", "*.*")],
        "json": [("画布 JSON", "*.json"), ("所有文件", "*.*")],
        "any": [
            ("媒体", "*.jpg *.jpeg *.png *.webp *.gif *.mp4 *.webm *.mov *.mp3 *.wav *.m4a"),
            ("所有文件", "*.*"),
        ],
    }
    titles = {
        "image": "选择图片",
        "video": "选择视频",
        "audio": "选择音频",
        "json": "导入画布",
        "any": "选择文件",
    }
    return _pick_dialog(titles.get(kind, "选择文件"), kinds.get(kind) or kinds["any"], multiple=multiple)
