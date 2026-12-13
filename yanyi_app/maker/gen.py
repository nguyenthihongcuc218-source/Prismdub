"""按分镜出图、再图生视频。后台线程跑，前端轮询 film。"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..errors import SDKError
from . import gateway, store
from .storyboard import nearest_duration, video_duration_spec

_JOBS: dict[str, threading.Thread] = {}
_JOB_LOCK = threading.Lock()


def _model(kind: str) -> str:
    models = store.load_settings().get("models") or {}
    defaults = {"copy": "gemini-3.7-flash", "image": "gpt-image-2", "video": "grok-imagine-1.5-video-ext"}
    return str(models.get(kind) or defaults.get(kind) or "")


def _product_urls(product: dict[str, Any], limit: int = 4) -> list[str]:
    urls = []
    for photo in (product.get("photos") or [])[:limit]:
        path = Path(str(photo.get("path") or ""))
        if not path.is_file():
            continue
        try:
            urls.append(gateway.upload_image(path))
        except Exception:
            continue
    return urls


def _wait_task(task_id: str, kind: str, timeout: float) -> str:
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


def _save_media(url: str, dest: Path) -> str:
    parsed = urlparse(url)
    suffix = Path(parsed.path).suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".webm", ".mov"}:
        suffix = ".mp4" if dest.suffix == ".mp4" else ".png"
    dest = dest.with_suffix(suffix)
    gateway.download_result(url, dest)
    asset_id = dest.stem
    # 让 store.asset_path 能在 films 目录找到
    return asset_id


def _anatomy(prompt: str) -> str:
    text = str(prompt or "")
    if "no extra hands" not in text.lower():
        text += " Exactly one person with exactly two arms and two hands; no extra limbs."
    return text


def generate_shot_image(film: dict[str, Any], shot: dict[str, Any], product_urls: list[str]) -> str:
    model = _model("image")
    use_product = bool(shot.get("use_product"))
    prompt = _anatomy(str(shot.get("img") or ""))
    if use_product and product_urls:
        prompt += (
            f" The first {len(product_urls)} reference image(s) are official product photos. "
            "Match the provided product reference images exactly. Preserve original printed text and logos."
        )
    elif "absolutely no words" not in prompt.lower():
        prompt += " The image must contain absolutely no words, letters, numbers, captions, logos or watermarks."
    body: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "size": "9:16",
        "resolution": "1k",
        "n": 1,
    }
    if use_product and product_urls:
        body["image_urls"] = product_urls
    task_id = gateway.create_image(body)
    url = _wait_task(task_id, "image", 480)
    dest = store.films_dir() / str(film["id"]) / f"{shot['id']}-img.png"
    return _save_media(url, dest)


def generate_shot_video(film: dict[str, Any], shot: dict[str, Any], image_path: Path) -> str:
    model = _model("video")
    spec = video_duration_spec(model)
    duration = nearest_duration(int(shot.get("dur") or 8), spec)
    prompt = str(shot.get("vid") or "")
    prompt += f" Total clip duration: {duration} seconds. Pace all actions to fill {duration} seconds."
    image_url = gateway.upload_image(image_path)
    body: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "duration": duration,
        "aspect_ratio": "9:16",
        "resolution": "480p" if str(model).lower().startswith("grok-imagine") else "720p",
        "image_urls": [image_url],
    }
    task_id = gateway.create_video(body)
    url = _wait_task(task_id, "video", 900)
    dest = store.films_dir() / str(film["id"]) / f"{shot['id']}-vid.mp4"
    return _save_media(url, dest)


def _run_film(film_id: str, *, retry_failed: bool = False) -> None:
    try:
        film = store.get_film(film_id)
        product = store.get_product(str(film.get("product_id") or ""))
        store.patch_film(film_id, busy="generate", status="imaging", message="上传产品图")
        product_urls = _product_urls(product)
        shots = list(store.get_film(film_id).get("shots") or [])
        total = len(shots)
        for index, shot in enumerate(shots, start=1):
            shot_id = str(shot.get("id"))
            current = next((item for item in store.get_film(film_id).get("shots") or [] if str(item.get("id")) == shot_id), shot)
            has_img = bool(current.get("image_asset_id")) and current.get("image_status") != "failed"
            if retry_failed and current.get("image_status") == "failed":
                has_img = False
            if not has_img:
                store.patch_shot(film_id, shot_id, image_status="running", image_error="", video_status="", video_error="")
                store.patch_film(film_id, status="imaging", message=f"生成图像 {index}/{total}")
                try:
                    live = next(item for item in store.get_film(film_id)["shots"] if str(item.get("id")) == shot_id)
                    image_id = generate_shot_image(store.get_film(film_id), live, product_urls)
                    store.patch_shot(film_id, shot_id, image_asset_id=image_id, image_status="done", image_error="")
                except Exception as exc:
                    store.patch_shot(film_id, shot_id, image_status="failed", image_error=str(exc))
                    continue
            current = next((item for item in store.get_film(film_id).get("shots") or [] if str(item.get("id")) == shot_id), {})
            image_id = str(current.get("image_asset_id") or "")
            if not image_id:
                continue
            has_vid = bool(current.get("video_asset_id")) and current.get("video_status") != "failed"
            if retry_failed and current.get("video_status") == "failed":
                has_vid = False
            if has_vid:
                continue
            image_path = store.asset_path(image_id)
            store.patch_shot(film_id, shot_id, video_status="running", video_error="")
            store.patch_film(film_id, status="videos", message=f"生成视频 {index}/{total}")
            try:
                video_id = generate_shot_video(store.get_film(film_id), current, image_path)
                store.patch_shot(film_id, shot_id, video_asset_id=video_id, video_status="done", video_error="")
            except Exception as exc:
                store.patch_shot(film_id, shot_id, video_status="failed", video_error=str(exc))
        film = store.get_film(film_id)
        failed = sum(1 for shot in film.get("shots") or [] if shot.get("image_status") == "failed" or shot.get("video_status") == "failed")
        done = sum(1 for shot in film.get("shots") or [] if shot.get("video_asset_id"))
        if done and not failed:
            store.patch_film(film_id, busy="", status="done", message=f"已生成 {done} 个镜头")
        elif done:
            store.patch_film(film_id, busy="", status="partial", message=f"完成 {done} 镜，失败 {failed} 镜可重试")
        else:
            store.patch_film(film_id, busy="", status="error", message="视频生成失败，请重试")
    except Exception as exc:
        store.patch_film(film_id, busy="", status="error", message=str(exc)[:200])
    finally:
        with _JOB_LOCK:
            _JOBS.pop(film_id, None)


def start_generate(film_id: str, *, retry_failed: bool = False) -> dict[str, Any]:
    film = store.get_film(film_id)
    if not film.get("shots"):
        raise SDKError("请先编排分镜")
    if film.get("busy"):
        raise SDKError("视频生成中，请稍候")
    store.patch_film(film_id, busy="generate", status="imaging", message="开始生成视频")
    thread = threading.Thread(target=_run_film, args=(film_id,), kwargs={"retry_failed": retry_failed}, daemon=True)
    with _JOB_LOCK:
        _JOBS[film_id] = thread
    thread.start()
    return store.public_film(store.get_film(film_id))
