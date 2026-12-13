"""账号医生：拉视频、抽帧、交给识图模型拆结构。"""

from __future__ import annotations

import base64
import json
import re
import threading
from pathlib import Path
from typing import Any

from ..douyin import collect_douyin_urls, download_video
from ..errors import SDKError
from ..http_util import stream_download
from ..local_dub.audio import ensure_ffmpeg, ensure_ffprobe, probe_duration, run
from ..maker import gateway
from . import prompts, store, tikhub

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".webm", ".flv", ".ts"}
MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}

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


def has_key() -> bool:
    return bool(str(store.load_settings().get("api_key") or "").strip())


def doctor_creds() -> dict[str, str]:
    settings = store.load_settings()
    key = str(settings.get("api_key") or "").strip()
    if not key:
        raise SDKError("请在视频分析设置中配置 Apimart 密钥")
    return {
        "api_key": key,
        "base_url": str(settings.get("base_url") or "https://api.apimart.ai").rstrip("/"),
        "models": {},
    }


def _blank_report() -> dict[str, Any]:
    return {
        "one_liner": "",
        "kind": "",
        "hook": {"visual": "", "text": "", "voice": "", "story": "", "score": 0},
        "beats": [],
        "sell": None,
        "audience": "",
        "learn": [],
        "skip": [],
        "next": [],
    }


def public_job(job: dict[str, Any] | None) -> dict[str, Any]:
    row = dict(job or {})
    job_id = str(row.get("id") or "")
    frames = []
    for item in row.get("frames") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        if not name:
            continue
        frames.append({
            "name": name,
            "t": item.get("t"),
            "url": f"/api/doctor/jobs/{job_id}/frames/{name}" if job_id else "",
        })
    return {
        "id": job_id,
        "status": str(row.get("status") or ""),
        "running": str(row.get("status") or "") in {"queued", "running"},
        "percent": int(row.get("percent") or 0),
        "message": str(row.get("message") or ""),
        "title": str(row.get("title") or ""),
        "source": str(row.get("source") or ""),
        "kind": str((row.get("report") or {}).get("kind") or ""),
        "duration": row.get("duration") or 0,
        "author": str(row.get("author") or ""),
        "stats": row.get("stats") if isinstance(row.get("stats"), dict) else {},
        "comments": row.get("comments") if isinstance(row.get("comments"), list) else [],
        "error": str(row.get("error") or ""),
        "created_at": str(row.get("created_at") or ""),
        "updated_at": str(row.get("updated_at") or ""),
        "frames": frames,
        "report": row.get("report") if isinstance(row.get("report"), dict) else _blank_report(),
    }


def current_job() -> dict[str, Any]:
    with _LOCK:
        if _JOB.get("id"):
            return dict(_JOB)
    rows = store.list_jobs()
    return dict(rows[0]) if rows else {}


def job_status() -> dict[str, Any]:
    return public_job(current_job())


def get_public_job(job_id: str) -> dict[str, Any]:
    with _LOCK:
        if _JOB.get("id") == job_id:
            return public_job(_JOB)
    found = store.get_job(job_id)
    if not found:
        raise SDKError("没有这条记录")
    return public_job(found)


def bootstrap() -> dict[str, Any]:
    settings = store.public_settings()
    jobs = [public_job(row) for row in store.list_jobs()[:12]]
    current = job_status()
    if current.get("id") and all(row.get("id") != current["id"] for row in jobs):
        jobs.insert(0, current)
    return {
        "has_key": bool(settings.get("has_key")),
        "has_tikhub": bool(settings.get("has_tikhub")),
        "ffmpeg": ffmpeg_ready(),
        "settings": settings,
        "job": current,
        "jobs": jobs,
    }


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
            title="选择要分析的视频",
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


def frame_file(job_id: str, name: str) -> Path:
    safe = Path(str(name or "")).name
    if not re.fullmatch(r"[\w.\-]+", safe) or not safe.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        raise SDKError("画面不存在")
    path = store.frames_dir(job_id) / safe
    if not path.is_file():
        raise SDKError("画面不存在")
    return path


def _set(job: dict[str, Any], **fields: Any) -> None:
    with _LOCK:
        job.update(fields)
        if job is _JOB or job.get("id") == _JOB.get("id"):
            _JOB.update(job)


def _stamp(duration: float) -> list[float]:
    length = duration if duration and duration > 0.4 else 8.0
    if length < 8:
        raw = [max(0.08, length * p) for p in (0.05, 0.32, 0.62, 0.9)]
    else:
        raw = [
            0.35,
            length * 0.14,
            length * 0.32,
            length * 0.52,
            length * 0.72,
            min(length - 0.12, length * 0.92),
        ]
    out: list[float] = []
    for value in raw:
        t = round(max(0.05, min(length - 0.05, value)), 2)
        if all(abs(t - prev) > 0.2 for prev in out):
            out.append(t)
    return out or [0.2]


def _grab_frames(video: Path, dest: Path, duration: float) -> list[dict[str, Any]]:
    dest.mkdir(parents=True, exist_ok=True)
    ffmpeg = ensure_ffmpeg()
    frames: list[dict[str, Any]] = []
    for index, t in enumerate(_stamp(duration), start=1):
        name = f"f{index}_{int(t * 10):03d}.jpg"
        out = dest / name
        try:
            run([
                ffmpeg, "-y", "-ss", f"{t:.2f}", "-i", str(video),
                "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "4",
                str(out),
            ], timeout=45)
        except Exception:
            continue
        if out.is_file() and out.stat().st_size > 1200:
            frames.append({"name": name, "t": t, "path": str(out)})
    if not frames:
        raise SDKError("抽不出画面，请换一条视频")
    return frames


def _image_parts(frames: list[dict[str, Any]]) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    for item in frames[:6]:
        path = Path(str(item.get("path") or ""))
        if not path.is_file() or path.stat().st_size > 1_800_000:
            continue
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        kind = MIME.get(path.suffix.lower(), "image/jpeg")
        parts.append({"type": "image_url", "image_url": {"url": f"data:{kind};base64,{data}"}})
    return parts


def _parse_json(text: str) -> dict[str, Any]:
    blob = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", blob, re.I)
    if fence:
        blob = fence.group(1).strip()
    start = blob.find("{")
    end = blob.rfind("}")
    if start < 0 or end <= start:
        raise SDKError("分析结果不是有效结构，请再试一次")
    try:
        data = json.loads(blob[start:end + 1])
    except json.JSONDecodeError as exc:
        raise SDKError("分析结果不是有效结构，请再试一次") from exc
    if not isinstance(data, dict):
        raise SDKError("分析结果不是有效结构，请再试一次")
    return data


def _lines(value: Any, limit: int) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()[:240]][:limit]
    rows = value if isinstance(value, list) else []
    out: list[str] = []
    for item in rows:
        text = str(item or "").strip()
        if text:
            out.append(text[:240])
        if len(out) >= limit:
            break
    return out


def _normalize_report(raw: dict[str, Any]) -> dict[str, Any]:
    hook_raw = raw.get("hook") if isinstance(raw.get("hook"), dict) else {}
    try:
        score = int(hook_raw.get("score") or 0)
    except (TypeError, ValueError):
        score = 0
    beats = []
    for item in raw.get("beats") if isinstance(raw.get("beats"), list) else []:
        if not isinstance(item, dict):
            continue
        note = str(item.get("note") or "").strip()
        name = str(item.get("name") or "").strip()
        if not (note or name):
            continue
        beats.append({
            "t": str(item.get("t") or "").strip()[:24],
            "name": name[:16] or "段落",
            "note": note[:280],
        })
        if len(beats) >= 8:
            break
    sell = None
    sell_raw = raw.get("sell")
    if isinstance(sell_raw, dict):
        packed = {
            "pain": str(sell_raw.get("pain") or "").strip()[:200],
            "offer": str(sell_raw.get("offer") or "").strip()[:200],
            "proof": str(sell_raw.get("proof") or "").strip()[:200],
            "benefit": str(sell_raw.get("benefit") or "").strip()[:200],
            "cta": str(sell_raw.get("cta") or "").strip()[:200],
        }
        if any(packed.values()):
            sell = packed
    kind = str(raw.get("kind") or "").strip()[:8]
    return {
        "one_liner": str(raw.get("one_liner") or "").strip()[:160],
        "kind": kind,
        "hook": {
            "visual": str(hook_raw.get("visual") or "").strip()[:280],
            "text": str(hook_raw.get("text") or "").strip()[:280],
            "voice": str(hook_raw.get("voice") or "").strip()[:280],
            "story": str(hook_raw.get("story") or "").strip()[:280],
            "score": max(0, min(5, score)),
        },
        "beats": beats,
        "sell": sell,
        "audience": str(raw.get("audience") or "").strip()[:280],
        "learn": _lines(raw.get("learn"), 4),
        "skip": _lines(raw.get("skip"), 3),
        "next": _lines(raw.get("next"), 3),
    }


def _fmt_count(n: int) -> str:
    if n >= 10000:
        return f"{n / 10000:.1f}万".replace(".0万", "万")
    return str(n)


def _analyze(frames: list[dict[str, Any]], *, title: str, duration: float, source: str, info: dict[str, Any] | None, comments: list[dict[str, str]]) -> dict[str, Any]:
    settings = store.load_settings()
    model = str(settings.get("model") or "gemini-3.7-flash")
    images = _image_parts(frames)
    if not images:
        raise SDKError("画面太小，无法分析")
    info = info or {}
    lines = [
        f"标题：{title}" if title else "标题：（无）",
        f"时长：约 {duration:.1f} 秒" if duration else "时长：未知",
        f"作者：{info.get('author')}" if info.get("author") else "",
        f"来源：{source}" if source else "",
    ]
    if info.get("aweme_id"):
        stats = []
        if info.get("play"):
            stats.append(f"播放 {_fmt_count(int(info.get('play') or 0))}")
        if info.get("like"):
            stats.append(f"点赞 {_fmt_count(int(info.get('like') or 0))}")
        if info.get("comment"):
            stats.append(f"评论 {_fmt_count(int(info.get('comment') or 0))}")
        if info.get("share"):
            stats.append(f"分享 {_fmt_count(int(info.get('share') or 0))}")
        if stats:
            lines.append("TikHub 数据：" + "，".join(stats))
    if comments:
        lines.append("热评：")
        for row in comments[:10]:
            who = row.get("user") or "观众"
            lines.append(f"- {who}：{row.get('text')}")
    else:
        lines.append("没有热评。")
    lines.append("下面按时间顺序附上抽帧。请按系统要求只输出 JSON。")
    for item in frames:
        lines.append(f"- {item.get('name')} 约 {item.get('t')} 秒")
    user = [{"type": "text", "text": "\n".join(line for line in lines if line)}, *images]
    try:
        text = gateway.chat(
            model,
            [
                {"role": "system", "content": prompts.SYSTEM},
                {"role": "user", "content": user},
            ],
            temperature=0.3,
            max_tokens=2800,
            timeout=180.0,
            creds=doctor_creds(),
        )
    except gateway.GatewayError as exc:
        msg = str(exc)
        if getattr(exc, "code", "") == "API_KEY_MISSING" or "请先在账号医生" in msg or "请先在素材成片" in msg:
            raise SDKError("请在视频分析设置中配置 Apimart 密钥") from exc
        low = msg.lower()
        if any(token in low for token in ("vision", "image", "multimodal", "识图", "不支持图片", "does not support")):
            raise SDKError("当前模型不支持图像输入，请在视频分析设置中更换模型。") from exc
        raise SDKError(msg) from exc
    return _normalize_report(_parse_json(text))


def _save_remote_video(urls: list[str], dest: Path, on_progress) -> Path:
    last: BaseException | None = None
    for url in urls:
        if not url:
            continue
        try:
            written = stream_download(url, dest, on_progress=on_progress, timeout=180.0)
            if written >= 40_000:
                return dest
            last = SDKError("下载到的文件太小，不像视频")
        except Exception as exc:
            last = exc
            continue
    raise SDKError(str(last) if last else "视频下载失败") from last


def _resolve_source(text: str, path: str) -> tuple[str, str, str]:
    local = Path(str(path or "").strip())
    if str(path or "").strip():
        if not local.is_file():
            raise SDKError("找不到这个视频文件")
        if local.suffix.lower() not in VIDEO_EXTS:
            raise SDKError("只支持常见视频格式")
        return "local", str(local), local.stem
    urls = collect_douyin_urls(text)
    if not urls:
        raise SDKError("请粘贴抖音分享口令，或选择本机视频。一次分析一条。")
    return "douyin", urls[0], ""


def _run(job: dict[str, Any], text: str, path: str) -> None:
    try:
        kind, source_ref, fallback_title = _resolve_source(text, path)
        _set(job, status="running", percent=8, message="正在准备视频")
        video: Path
        title = fallback_title
        info: dict[str, Any] = {}
        comments: list[dict[str, str]] = []
        if kind == "douyin":
            dest = store.job_dir(job["id"])
            _set(job, message="正在向 TikHub 拉详情", source=source_ref, percent=12)
            info = tikhub.fetch_video(source_ref)
            title = str(info.get("title") or title or "").strip()
            _set(
                job,
                title=title,
                author=str(info.get("author") or ""),
                stats={
                    "play": int(info.get("play") or 0),
                    "like": int(info.get("like") or 0),
                    "comment": int(info.get("comment") or 0),
                    "share": int(info.get("share") or 0),
                },
                duration=float(info.get("duration") or 0),
                percent=22,
                message="正在读取评论",
            )
            comments = tikhub.fetch_comments(str(info.get("aweme_id") or ""))
            _set(job, comments=comments, percent=28, message="正在下载无水印视频")

            def on_progress(percent: int) -> None:
                _set(job, percent=min(50, 28 + max(0, int(percent)) // 5), message="正在下载无水印视频")

            play_urls = list(info.get("play_urls") or [])
            hq = tikhub.fetch_play_url(str(info.get("aweme_id") or ""))
            if hq:
                play_urls = [hq, *[url for url in play_urls if url != hq]]
            if not play_urls:
                video = download_video(source_ref, dest, progress_callback=on_progress, meta={})
            else:
                video = _save_remote_video(play_urls, dest / f"tikhub_{job['id']}.mp4", on_progress)
        else:
            video = Path(source_ref)
            _set(job, source=video.name, percent=20, message="正在读取本机视频")
        if not video.is_file():
            raise SDKError("视频文件不存在")
        try:
            duration = probe_duration(video)
        except Exception:
            duration = float(job.get("duration") or 0)
        _set(
            job,
            title=title or video.stem,
            duration=round(duration, 2),
            percent=52,
            message="正在提取关键帧",
        )
        frames = _grab_frames(video, store.frames_dir(job["id"]), duration)
        _set(job, frames=frames, percent=62, message="正在分析结构")
        report = _analyze(
            frames,
            title=title or video.stem,
            duration=duration,
            source=str(job.get("source") or ""),
            info=info,
            comments=comments,
        )
        _set(
            job,
            report=report,
            status="done",
            percent=100,
            message="分析完成",
            error="",
        )
    except Exception as exc:
        err = str(exc) or "分析失败"
        if len(err) > 360:
            err = err[:360] + "…"
        _set(
            job,
            status="failed",
            percent=100,
            message="分析失败",
            error=err,
        )
    finally:
        store.upsert_job({k: v for k, v in job.items() if k != "cancel"})


def start(*, text: str = "", path: str = "") -> dict[str, Any]:
    global _WORKER
    kind, _, _ = _resolve_source(text, path)
    if kind == "douyin" and not tikhub.has_tikhub():
        raise SDKError("链接导入需要 TikHub 密钥，请在视频分析设置中配置")
    if not has_key():
        raise SDKError("画面分析需要 Apimart 密钥，请在视频分析设置中配置")
    if not ffmpeg_ready():
        raise SDKError("未找到 ffmpeg，无法提取视频画面")
    with _LOCK:
        if str(_JOB.get("status") or "") in {"queued", "running"}:
            raise SDKError("分析处理中，请稍候")
        job = {
            "id": store.new_id(),
            "status": "queued",
            "percent": 1,
            "message": "排队中",
            "title": "",
            "source": "",
            "author": "",
            "stats": {},
            "comments": [],
            "duration": 0,
            "frames": [],
            "report": _blank_report(),
            "error": "",
            "created_at": store.now_iso(),
            "updated_at": store.now_iso(),
        }
        _JOB.clear()
        _JOB.update(job)
    worker = threading.Thread(target=_run, args=(job, text or "", path or ""), daemon=True)
    _WORKER = worker
    worker.start()
    return public_job(job)



def start_upload(upload: Any) -> dict[str, Any]:
    name = str(getattr(upload, "filename", "") or "")
    suffix = Path(name).suffix.lower() or ".mp4"
    if suffix not in VIDEO_EXTS:
        raise SDKError("只支持常见视频格式")
    inbox = store.doctor_dir() / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    dest = inbox / f"{store.new_id()}{suffix}"
    upload.save(dest)
    if dest.stat().st_size < 20_000:
        dest.unlink(missing_ok=True)
        raise SDKError("文件不是有效视频")
    if dest.stat().st_size > 400 * 1024 * 1024:
        dest.unlink(missing_ok=True)
        raise SDKError("视频不能超过 400MB")
    return start(path=str(dest))
