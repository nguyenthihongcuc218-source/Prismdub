"""手动模式字幕编辑：读写中文 / 译文 SRT。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from ..errors import SDKError
from .pipeline import JobPaths
from .srt_utils import Cue, format_ts, load_srt, parse_ts, save_srt


def paths_for(video: str | Path, work_root: str | Path, target_lang: str) -> JobPaths:
    return JobPaths(video=Path(video), work_dir=Path(work_root), target_lang=target_lang or "vi")


def parse_editor_ts(raw: Any) -> float:
    text = str(raw or "").strip()
    if not text:
        return 0.0
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        return max(0.0, parse_ts(text.replace(".", ",", 1) if text.count(":") >= 2 and "," not in text else text))
    except Exception as exc:
        raise SDKError(f"时间格式无法识别：{text}") from exc


def cues_to_rows(zh_cues: Iterable[Cue], vi_cues: Iterable[Cue] | None = None) -> list[dict[str, Any]]:
    zh_list = list(zh_cues or [])
    vi_list = list(vi_cues or [])
    rows: list[dict[str, Any]] = []
    for i, cue in enumerate(zh_list):
        vi_text = vi_list[i].text if i < len(vi_list) else ""
        rows.append(
            {
                "index": i + 1,
                "start": round(float(cue.start), 3),
                "end": round(float(cue.end), 3),
                "start_text": format_ts(cue.start),
                "end_text": format_ts(cue.end),
                "zh": cue.text or "",
                "vi": vi_text or "",
            }
        )
    return rows


def _normalized_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for i, row in enumerate(rows or []):
        if not isinstance(row, dict):
            continue
        start_raw = row.get("start_text") if row.get("start_text") not in (None, "") else row.get("start")
        end_raw = row.get("end_text") if row.get("end_text") not in (None, "") else row.get("end")
        start = parse_editor_ts(start_raw)
        end = parse_editor_ts(end_raw)
        if end <= start:
            raise SDKError(f"第 {i + 1} 句结束时间必须大于开始时间")
        items.append(
            {
                "start": start,
                "end": end,
                "zh": str(row.get("zh") or "").strip(),
                "vi": str(row.get("vi") or "").strip(),
            }
        )
    if not items:
        raise SDKError("字幕不能为空")
    items.sort(key=lambda item: (item["start"], item["end"]))
    return items


def rows_to_cues(rows: list[dict[str, Any]], field: str) -> list[Cue]:
    cues: list[Cue] = []
    for i, row in enumerate(_normalized_rows(rows)):
        cues.append(Cue(index=i + 1, start=row["start"], end=row["end"], text=str(row.get(field) or "")))
    return cues


def load_rows(paths: JobPaths) -> list[dict[str, Any]]:
    zh: list[Cue] = []
    vi: list[Cue] = []
    if paths.zh_srt.is_file():
        try:
            zh = [c for c in load_srt(paths.zh_srt.read_text(encoding="utf-8"))]
        except OSError:
            zh = []
    if paths.tgt_srt.is_file():
        try:
            vi = [c for c in load_srt(paths.tgt_srt.read_text(encoding="utf-8"))]
        except OSError:
            vi = []
    return cues_to_rows(zh, vi)


def save_rows(paths: JobPaths, rows: list[dict[str, Any]], *, which: str = "both") -> list[dict[str, Any]]:
    items = _normalized_rows(rows)
    zh_cues = [Cue(index=i + 1, start=row["start"], end=row["end"], text=row["zh"]) for i, row in enumerate(items)]
    vi_cues = [Cue(index=i + 1, start=row["start"], end=row["end"], text=row["vi"]) for i, row in enumerate(items)]
    if which in {"zh", "both"}:
        save_srt(paths.zh_srt, zh_cues)
    if which in {"vi", "both"}:
        if any((c.text or "").strip() for c in vi_cues):
            save_srt(paths.tgt_srt, vi_cues)
        elif paths.tgt_srt.is_file():
            try:
                paths.tgt_srt.unlink()
            except OSError:
                pass
    return load_rows(paths)


def invalidate_tts(paths: JobPaths) -> None:
    """中文或译文改过之后，旧配音片段作废。"""
    for stale in (paths.dub_track, paths.out_video, paths.tgt_aligned_srt, paths.render_meta):
        try:
            if stale.is_file():
                stale.unlink()
        except OSError:
            pass
    try:
        for clip in paths.dub_dir.glob("*.mp3"):
            try:
                clip.unlink()
            except OSError:
                pass
    except OSError:
        pass
