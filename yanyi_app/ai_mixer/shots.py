"""成片原声句级切片。不按画面 scene 选镜，也不重新配音。"""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Any, Callable

from ..errors import SDKError
from ..local_dub.audio import extract_audio, probe_duration
from ..mixer import engine as mixer_engine
from .sentences import merge_cues

CLIP_GROUP = "clip"
CLIP_LABEL = "成片"
MAX_PARTS = 6
CancelCb = Callable[[], None]


def fingerprint(path: Path) -> str:
    h = hashlib.sha256()
    h.update(str(path.resolve()).encode("utf-8", "replace"))
    try:
        st = path.stat()
        h.update(str(st.st_size).encode())
        h.update(str(int(st.st_mtime)).encode())
    except OSError:
        pass
    return h.hexdigest()[:16]


def _raise_if(cancel: CancelCb | None) -> None:
    if cancel:
        cancel()


def scan_sources(folder: str, modules: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """列出素材夹里的成片。对不上段落名的进「成片」列，不丢弃。"""
    folder_path = Path(str(folder or "").strip())
    if not folder_path.is_dir():
        raise SDKError("素材文件夹无效")
    mods = mixer_engine.normalize_modules(
        modules if modules is not None else mixer_engine.load_prefs().get("modules")
    )
    labels = {row["id"]: row["name"] for row in mods}
    labels[CLIP_GROUP] = CLIP_LABEL
    groups: dict[str, list] = mixer_engine.empty_groups(mods)
    groups[CLIP_GROUP] = []
    skipped = 0
    for path in sorted(folder_path.iterdir()):
        if not path.is_file() or path.suffix.lower() not in mixer_engine.VIDEO_EXTS:
            continue
        group = mixer_engine.classify(path, mods) or CLIP_GROUP
        if group not in groups:
            groups[group] = []
        groups[group].append(mixer_engine.public_clip(group, labels.get(group) or CLIP_LABEL, path))
    return {
        "material_dir": str(folder_path),
        "modules": mods,
        "groups": groups,
        "skipped": skipped,
        "ffmpeg": mixer_engine.ffmpeg_ready(),
    }


def selected_videos(groups: dict[str, list], selected_ids: list[str] | None) -> list[dict[str, Any]]:
    wanted = {str(item) for item in (selected_ids or [])}
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for items in (groups or {}).values():
        for clip in items or []:
            cid = str(clip.get("id") or "")
            if not cid or cid in seen:
                continue
            if wanted and cid not in wanted:
                continue
            seen.add(cid)
            rows.append(dict(clip))
    return rows


def segments_from_cues(
    path: Path,
    cues: list[Any],
    *,
    group: str,
    group_label: str,
    source_ms: int,
) -> list[dict[str, Any]]:
    merged = merge_cues(cues, source_ms=source_ms)
    out: list[dict[str, Any]] = []
    for i, row in enumerate(merged):
        out.append({
            "id": f"{path}|{i}",
            "path": str(path),
            "name": path.name,
            "group": group,
            "group_label": group_label,
            "index": f"{path}|{i}",
            "src_start_ms": int(row["start_ms"]),
            "src_end_ms": int(row["end_ms"]),
            "text": str(row["text"]),
            "duration_ms": int(row["end_ms"]) - int(row["start_ms"]),
            "source_ms": int(source_ms),
        })
    return out


def split_video(
    path: str | Path,
    work: Path,
    *,
    group: str,
    group_label: str,
    cancel: CancelCb | None = None,
    asr_model: str | None = None,
) -> list[dict[str, Any]]:
    src = Path(path)
    if not src.is_file():
        raise SDKError(f"成片不存在：{src.name}")
    source_ms = max(1, int(round(probe_duration(src) * 1000)))
    fp = fingerprint(src)
    model = str(asr_model or "").strip()
    tag = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in (model or "default"))[:48]
    cache = work / "asr_cache" / f"{fp}_{tag}.json"
    if cache.is_file():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            cues = data.get("cues") or []
            cached_model = str(data.get("asr_model") or "")
            if cues and (not model or cached_model == model or (not cached_model and not model)):
                return segments_from_cues(src, cues, group=group, group_label=group_label, source_ms=int(data.get("duration_ms") or source_ms))
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass
    _raise_if(cancel)
    wav = work / "wav" / f"{fp}.wav"
    extract_audio(src, wav)
    _raise_if(cancel)
    from ..local_dub.asr_dashscope import transcribe
    cues = transcribe(wav, model=model or None)
    rows = [{"start_ms": int(round(c.start * 1000)), "end_ms": int(round(c.end * 1000)), "text": c.text} for c in cues]
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"cues": rows, "duration_ms": source_ms, "asr_model": model}, ensure_ascii=False), encoding="utf-8")
    return segments_from_cues(src, rows, group=group, group_label=group_label, source_ms=source_ms)


def _combos_one_file(segs: list[dict[str, Any]], count: int) -> list[list[dict[str, Any]]]:
    if len(segs) < 2:
        return []
    want = max(1, min(99, int(count or 5)))
    k = min(4, len(segs))
    unique: list[list[dict[str, Any]]] = []
    seen: set[tuple] = set()
    for _ in range(want * 40):
        row = random.sample(segs, k)
        key = tuple(item["id"] for item in row)
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
        if len(unique) >= want:
            break
    return unique


def pick_combos(
    segments: list[dict[str, Any]],
    count: int,
    modules: list[dict[str, str]] | None = None,
) -> list[list[dict[str, Any]]]:
    """按段落列各抽一句完整原声；对不上段落时按成片抽句再拼。"""
    by_group: dict[str, list[dict[str, Any]]] = {}
    by_file: dict[str, list[dict[str, Any]]] = {}
    rows: list[dict[str, Any]] = []
    for seg in segments or []:
        item = dict(seg)
        item["index"] = str(item.get("id") or f"{item.get('path')}|{item.get('src_start_ms')}")
        rows.append(item)
    for seg in rows:
        by_group.setdefault(str(seg.get("group") or CLIP_GROUP), []).append(seg)
        by_file.setdefault(str(seg.get("path") or ""), []).append(seg)
    mods = mixer_engine.normalize_modules(modules)
    classified = [by_group[row["id"]] for row in mods if by_group.get(row["id"])]
    clip_items = by_group.get(CLIP_GROUP) or []
    slots: list[list[dict[str, Any]]]
    if len(classified) >= 2:
        slots = classified
    elif len(classified) == 1 and clip_items:
        slots = classified + [clip_items]
    elif len(by_file) >= 2:
        files = [items for path, items in by_file.items() if path and items]
        files.sort(key=len, reverse=True)
        slots = files[:MAX_PARTS]
    elif by_file:
        only = next(iter(by_file.values()))
        return _combos_one_file(only, count)
    else:
        return []
    return mixer_engine._build_combos(count, slots)


def apply_plan(
    segments: list[dict[str, Any]],
    plan: dict[str, Any] | None,
    modules: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """把 qwen-plus 给出的角色写回原声句子。不改切点，不编造句子。"""
    mods = mixer_engine.normalize_modules(modules)
    labels = {row["id"]: row["name"] for row in mods}
    labels[CLIP_GROUP] = CLIP_LABEL
    by_name = {str(row["name"]).strip(): row["id"] for row in mods}
    aliases = {
        "hook": "hook", "钩子": "hook", "开头": "hook",
        "pain": "pain", "痛点": "pain", "问题": "pain",
        "solve": "solve", "方案": "solve", "方法": "solve",
        "proof": "proof", "实证": "proof", "证据": "proof",
        "benefit": "benefit", "利益": "benefit", "效果": "benefit",
        "cta": "cta", "行动": "cta", "下单": "cta",
        "clip": CLIP_GROUP, "成片": CLIP_GROUP, "other": CLIP_GROUP, "其他": CLIP_GROUP,
    }
    by_id = {str(row.get("id") or ""): row for row in segments or []}
    items = list((plan or {}).get("items") or [])
    for item in items:
        if not isinstance(item, dict):
            continue
        row = by_id.get(str(item.get("id") or ""))
        if not row:
            continue
        token = str(item.get("role") or item.get("group") or "").strip()
        mid = token if token in labels else by_name.get(token) or aliases.get(token.casefold()) or aliases.get(token)
        if not mid or mid not in labels:
            continue
        row["group"] = mid
        row["group_label"] = labels[mid]
        row["plan_reason"] = str(item.get("reason") or "")[:120]
    return segments
