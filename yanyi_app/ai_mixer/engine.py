"""AI 混剪：成片原声按完整句子切开再拼。不改随机拼接的 _JOB。"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from ..errors import SDKError
from ..local_dub.audio import ensure_ffmpeg, ensure_ffprobe
from ..local_dub.asr_dashscope import ASR_MODEL, ASR_MODELS
from ..mixer import engine as mixer_engine
from . import render, shots, store
from .sentences import SCHEMA_VERSION, TASK_TYPE
from .timeline import validate_combo

PLAN_MODEL = "qwen-plus"
ASR_MODEL_LABELS = {
    "qwen-audio-3.0-asr-flash-filetrans": "通义听悟旗舰",
    "fun-asr": "Fun-ASR",
    "paraformer-v2": "Paraformer",
}

_LOCK = threading.RLock()
_CURRENT: dict[str, Any] = {}
_WORKER: threading.Thread | None = None


class Cancelled(Exception):
    pass


def _ffmpeg_ready() -> bool:
    try:
        ensure_ffmpeg()
        ensure_ffprobe()
        return True
    except Exception:
        return False


def _has_dashscope() -> bool:
    import os
    from ..config import load_config

    cfg = load_config()
    return bool(str(cfg.get("dashscope_api_key") or "").strip() or os.environ.get("DASHSCOPE_API_KEY", "").strip())


def _dashscope_key() -> str:
    from ..config import load_config

    key = str((load_config() or {}).get("dashscope_api_key") or "").strip() or os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not key:
        raise SDKError("请在「设置 · 配音线路」配置 DashScope API Key")
    return key


def asr_model_choices() -> list[dict[str, str]]:
    return [{"id": mid, "name": ASR_MODEL_LABELS.get(mid) or mid} for mid in ASR_MODELS]


def plan_model_choices() -> list[dict[str, str]]:
    return [{"id": PLAN_MODEL, "name": "通义千问 Plus"}]


def normalize_asr_model(value: str | None) -> str:
    text = str(value or "").strip()
    return text if text in ASR_MODELS else ASR_MODEL


def normalize_plan_model(_value: str | None = None) -> str:
    return PLAN_MODEL


def parse_plan_reply(text: str) -> dict[str, Any]:
    raw = str(text or "").strip()
    if not raw:
        raise SDKError("未返回有效的剪辑方案")
    blob = raw
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        blob = raw[start:end + 1]
    try:
        data = json.loads(blob)
    except json.JSONDecodeError as exc:
        raise SDKError("剪辑方案数据无效") from exc
    if not isinstance(data, dict):
        raise SDKError("剪辑方案格式无效")
    items = data.get("items") or data.get("sentences") or []
    if not isinstance(items, list) or not items:
        raise SDKError("原声句子归类失败，无法生成剪辑方案")
    cleaned: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or "").strip()
        if not sid:
            continue
        cleaned.append({
            "id": sid,
            "role": str(item.get("role") or item.get("group") or "").strip(),
            "reason": str(item.get("reason") or "")[:120],
        })
    if not cleaned:
        raise SDKError("qwen-plus 没有引用任何原声句子")
    return {
        "theme": str(data.get("theme") or "")[:80],
        "items": cleaned,
        "model": PLAN_MODEL,
    }


def _call_qwen_plus(prompt: str, *, model: str = PLAN_MODEL) -> str:
    from openai import OpenAI

    client = OpenAI(api_key=_dashscope_key(), base_url="https://dashscope.aliyuncs.com/compatible-mode/v1")
    resp = client.chat.completions.create(
        model=normalize_plan_model(model),
        temperature=0.2,
        messages=[
            {
                "role": "system",
                "content": (
                    "你给短视频原声混剪做文案理解。只根据已切开的完整原声句子归类，"
                    "不要改写文案，不要发明句子ID，不要建议重新配音。"
                    "只返回 JSON。"
                ),
            },
            {"role": "user", "content": prompt},
        ],
    )
    choice = (resp.choices or [None])[0]
    content = ""
    if choice is not None:
        content = str(getattr(choice.message, "content", None) or "")
    return content


def understand_copy(
    segments: list[dict[str, Any]],
    modules: list[dict[str, str]] | None = None,
    *,
    model: str = PLAN_MODEL,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    mods = mixer_engine.normalize_modules(modules)
    roles = "、".join(f"{row['id']}={row['name']}" for row in mods)
    payload = [
        {"id": str(row.get("id") or ""), "text": str(row.get("text") or "")[:80]}
        for row in segments
        if str(row.get("id") or "") and str(row.get("text") or "").strip()
    ]
    if len(payload) < 2:
        raise SDKError("完整原声句子不足，无法生成剪辑方案")
    prompt = (
        "下面是成片原声里已经按完整句子切开的文案。请理解每句在带货短视频里的作用，"
        f"把 role 填成这些段落之一：{roles}。对不上就用 clip。\n"
        "只返回 JSON，格式："
        '{"theme":"一句话主题","items":[{"id":"句子id","role":"hook","reason":"不超过20字"}]}\n'
        "规则：id 必须来自输入；不要合并或拆开句子；不要输出其它文字。\n"
        f"句子：{json.dumps(payload, ensure_ascii=False)}"
    )
    plan = parse_plan_reply(_call_qwen_plus(prompt, model=model))
    labeled = shots.apply_plan(segments, plan, mods)
    return labeled, plan


def check_ready() -> dict[str, Any]:
    prefs = store.load_prefs()
    return {
        "enabled": bool(prefs.get("enabled", True)),
        "ffmpeg": _ffmpeg_ready(),
        "dashscope": _has_dashscope(),
        "task_type": TASK_TYPE,
        "schema_version": SCHEMA_VERSION,
        "rule": "按原声完整句子切开再拼，不重新配音",
        "asr_model": normalize_asr_model(str(prefs.get("asr_model") or "")),
        "plan_model": PLAN_MODEL,
        "asr_models": asr_model_choices(),
        "plan_models": plan_model_choices(),
    }


def current() -> dict[str, Any]:
    with _LOCK:
        if _CURRENT.get("id"):
            live = store.load_job(str(_CURRENT.get("id"))) or _CURRENT
            return store.public_job(live)
        rows = store.list_jobs(1)
        return store.public_job(rows[0] if rows else store.blank_job())


def _set_current(job: dict[str, Any]) -> None:
    with _LOCK:
        _CURRENT.clear()
        _CURRENT.update(job)


def _require(job_id: str) -> dict[str, Any]:
    job = store.load_job(job_id)
    if not job:
        raise SDKError("任务不存在")
    if str(job.get("task_type") or "") != TASK_TYPE:
        raise SDKError("该任务不属于文案剪辑")
    return job


def _cancel_check(job_id: str) -> None:
    job = store.load_job(job_id) or {}
    if job.get("cancel"):
        raise Cancelled()


def _save(job: dict[str, Any], **fields: Any) -> dict[str, Any]:
    job.update(fields)
    saved = store.save_job(job)
    _set_current(saved)
    return saved


def scan(material_dir: str, modules: list[dict[str, str]] | None = None) -> dict[str, Any]:
    scanned = shots.scan_sources(material_dir, modules)
    store.save_prefs({"material_dir": scanned["material_dir"]})
    ready = check_ready()
    scanned["ffmpeg"] = ready["ffmpeg"]
    scanned["dashscope"] = ready["dashscope"]
    scanned["ready"] = ready
    return scanned


def clear_results() -> dict[str, Any]:
    job = current()
    job_id = str(job.get("id") or "")
    if not job_id:
        return job
    live = _require(job_id)
    if live.get("running"):
        raise SDKError("剪辑处理中，完成后可返回")
    return store.public_job(_save(
        live,
        items=[],
        done=0,
        failed=0,
        current=0,
        total=0,
        message="",
        error="",
        status="idle",
        phase="idle",
        output_path="",
    ))


def _worker(job_id: str) -> None:
    job = _require(job_id)
    work = store.job_dir(job_id)
    try:
        _cancel_check(job_id)
        videos = list(job.get("videos") or [])
        if not videos:
            raise SDKError("请先选择成片")
        segments: list[dict[str, Any]] = []
        skipped = 0
        for index, video in enumerate(videos, start=1):
            _cancel_check(job_id)
            name = str(video.get("name") or Path(str(video.get("id") or "")).name)
            _save(
                job,
                phase="transcribing",
                current=index,
                total=len(videos),
                message=f"正在识别原声 {index}/{len(videos)}：{name}",
            )
            try:
                segs = shots.split_video(
                    str(video.get("id") or video.get("path") or ""),
                    work,
                    group=str(video.get("group") or shots.CLIP_GROUP),
                    group_label=str(video.get("group_label") or shots.CLIP_LABEL),
                    cancel=lambda: _cancel_check(job_id),
                    asr_model=str(job.get("asr_model") or ""),
                )
            except Cancelled:
                raise
            except Exception as exc:
                skipped += 1
                store.append_log(job, f"{name} 识别失败：{str(exc)[:160]}")
                job = _require(job_id)
                continue
            segments.extend(segs)
            job = _require(job_id)
        segments = [s for s in segments if int(s.get("duration_ms") or 0) >= 200]
        job = _require(job_id)
        _save(job, segments=segments, skipped=skipped)
        if len(segments) < 2:
            raise SDKError("识别到的完整原声句子不足两句，无法剪辑")
        _cancel_check(job_id)
        _save(job, phase="planning", message="正在编排文案…")
        try:
            segments, plan = understand_copy(
                segments,
                list(job.get("modules") or []),
                model=str(job.get("plan_model") or PLAN_MODEL),
            )
        except Cancelled:
            raise
        except SDKError:
            raise
        except Exception as exc:
            raise SDKError(f"文案分析失败：{str(exc)[:180]}") from exc
        job = _require(job_id)
        _save(job, segments=segments, plan=plan, message=str(plan.get("theme") or "剪辑方案已确认"))
        combos = shots.pick_combos(segments, int(job.get("count") or 5), list(job.get("modules") or []))
        if not combos:
            raise SDKError("可用片段不足，无法生成组合，请补充成片")
        sources = {str(item.get("path")): int(item.get("source_ms") or 0) for item in segments}
        allowed: dict[str, list] = {}
        for item in segments:
            allowed.setdefault(str(item.get("path") or ""), []).append(item)
        for combo in combos:
            errors = validate_combo(combo, sources, allowed_by_path=allowed)
            if errors:
                raise SDKError(errors[0].get("message") or "原声切句未通过校验")
        out_dir = Path(str(job.get("output_dir") or "").strip())
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        items: list[dict[str, Any]] = []
        done = failed = 0
        last_ok = ""
        for index, combo in enumerate(combos, start=1):
            _cancel_check(job_id)
            label = "+".join(str(item.get("group_label") or "句") for item in combo)
            name = mixer_engine._safe_name(f"{stamp}_第{index:02d}条_{label}") + ".mp4"
            dest = out_dir / name
            job = _require(job_id)
            _save(
                job,
                phase="mixing",
                current=index,
                total=len(combos),
                message=f"正在拼接 {index}/{len(combos)}",
                items=items,
                done=done,
                failed=failed,
            )
            try:
                render.export_combo(combo, dest, work / f"combo_{index:02d}", cancel=lambda: _cancel_check(job_id))
                ok = dest.is_file()
            except Cancelled:
                raise
            except Exception as exc:
                ok = False
                store.append_log(job, str(exc)[:200])
                dest.unlink(missing_ok=True)
            if ok:
                done += 1
                last_ok = str(dest)
            else:
                failed += 1
            items.append({"name": name, "ok": ok, "path": str(dest) if ok else ""})
            job = _require(job_id)
        if done <= 0:
            raise SDKError("所有视频拼接失败，请检查素材后重试")
        store.append_log(job, f"完成 {done} 条")
        _save(
            job,
            running=False,
            status="done",
            phase="done",
            items=items,
            done=done,
            failed=failed,
            skipped=skipped,
            segments=segments,
            output_path=last_ok,
            output_dir=str(out_dir),
            message=f"完成 {done} 条" + (f"，失败 {failed} 条" if failed else ""),
            error="",
        )
    except Cancelled:
        job = store.load_job(job_id) or job
        _save(job, running=False, cancel=False, status="cancelled", phase="cancelled", message="已取消")
    except Exception as exc:
        job = store.load_job(job_id) or job
        store.append_log(job, str(exc)[:200])
        _save(
            job,
            running=False,
            status="failed",
            phase="failed",
            error=str(exc)[:300],
            message=str(exc)[:200],
        )


def start_mix(
    material_dir: str,
    output_dir: str,
    count: int,
    selected_ids: list[str] | None = None,
    modules: list | None = None,
    asr_model: str | None = None,
    plan_model: str | None = None,
) -> dict[str, Any]:
    global _WORKER
    with _LOCK:
        if _WORKER and _WORKER.is_alive():
            raise SDKError("剪辑处理中，请稍候")
    ready = check_ready()
    if not ready.get("enabled", True):
        raise SDKError("文案剪辑已关闭，可使用批量拼接")
    if not ready.get("ffmpeg"):
        raise SDKError("未找到 ffmpeg，无法剪辑视频")
    if not ready.get("dashscope"):
        raise SDKError("文案剪辑需要 DashScope API Key，请在「设置 · 配音线路」配置")
    asr = normalize_asr_model(asr_model or store.load_prefs().get("asr_model"))
    plan_id = normalize_plan_model(plan_model)
    scanned = scan(material_dir, modules)
    videos = shots.selected_videos(scanned.get("groups") or {}, selected_ids)
    if not videos:
        videos = shots.selected_videos(scanned.get("groups") or {}, None)
    if not videos:
        raise SDKError("所选文件夹中没有视频")
    out = Path(str(output_dir or "").strip())
    if not out:
        raise SDKError("请先选择输出文件夹")
    out.mkdir(parents=True, exist_ok=True)
    n = max(1, min(99, int(count or 5)))
    store.save_prefs({
        "material_dir": scanned["material_dir"],
        "output_dir": str(out),
        "count": n,
        "asr_model": asr,
        "plan_model": plan_id,
    })
    job = store.create_job({
        "status": "running",
        "phase": "transcribing",
        "running": True,
        "cancel": False,
        "message": "开始识别原声句子",
        "error": "",
        "material_dir": scanned["material_dir"],
        "output_dir": str(out),
        "count": n,
        "modules": scanned.get("modules") or [],
        "groups": scanned.get("groups") or {},
        "videos": videos,
        "ffmpeg": ready["ffmpeg"],
        "total": len(videos),
        "current": 0,
        "asr_model": asr,
        "plan_model": plan_id,
    })
    _set_current(job)
    _WORKER = threading.Thread(target=_worker, args=(job["id"],), daemon=True)
    _WORKER.start()
    return store.public_job(job)


def cancel() -> dict[str, Any]:
    job = current()
    job_id = str(job.get("id") or "")
    if not job_id:
        return job
    live = _require(job_id)
    _save(live, cancel=True, message="正在取消")
    return current()
