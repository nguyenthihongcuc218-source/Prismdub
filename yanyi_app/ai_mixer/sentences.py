"""原声句界：用 ASR 完整句子，短碎块才合并。禁止从一句话中间切开。"""

from __future__ import annotations

import re
from typing import Any

TASK_TYPE = "ai_montage"
SCHEMA_VERSION = 2
MIN_CUE_MS = 400

_WS = re.compile(r"\s+")
_SENT_END = re.compile(r"(?:[。！？!?；;…]+|(?<!\d)\.)[\"'”’）)\]]*$")


def normalize_text(text: str) -> str:
    return _WS.sub("", str(text or "").strip())


def _ms(value: Any, *, seconds: bool = False) -> int:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0
    if seconds:
        return int(round(num * 1000))
    return int(round(num))


def _as_cue(item: Any) -> dict[str, Any] | None:
    if item is None:
        return None
    if hasattr(item, "start"):
        start = _ms(getattr(item, "start", 0), seconds=True)
        end = _ms(getattr(item, "end", 0), seconds=True)
        text = str(getattr(item, "text", "") or "").strip()
    else:
        row = item if isinstance(item, dict) else {}
        if row.get("start_ms") is not None or row.get("end_ms") is not None:
            start = _ms(row.get("start_ms"))
            end = _ms(row.get("end_ms"))
        else:
            start = _ms(row.get("start"), seconds=True)
            end = _ms(row.get("end"), seconds=True)
        text = str(row.get("text") or "").strip()
    if not text or end <= start:
        return None
    return {"start_ms": start, "end_ms": end, "text": text}


def merge_cues(
    cues: list[Any],
    *,
    source_ms: int | None = None,
    min_ms: int = MIN_CUE_MS,
) -> list[dict[str, Any]]:
    """把过短或未说完的 ASR 碎块并成完整原声句子。不会把一句完整话拆开。"""
    limit = _ms(source_ms) if source_ms is not None else None
    raw: list[dict[str, Any]] = []
    for item in cues or []:
        cue = _as_cue(item)
        if not cue:
            continue
        start = max(0, cue["start_ms"])
        end = cue["end_ms"]
        if limit is not None:
            end = min(end, limit)
        if end <= start:
            continue
        raw.append({"start_ms": start, "end_ms": end, "text": cue["text"]})
    merged: list[dict[str, Any]] = []
    buf: dict[str, Any] | None = None
    for row in raw:
        if buf is None:
            buf = dict(row)
            continue
        dur = buf["end_ms"] - buf["start_ms"]
        gap = row["start_ms"] - buf["end_ms"]
        complete = bool(_SENT_END.search(str(buf.get("text") or "").strip()))
        if dur < int(min_ms) or (not complete and gap <= 280):
            buf["end_ms"] = row["end_ms"]
            buf["text"] = f"{buf['text']}{row['text']}".strip()
            continue
        merged.append(buf)
        buf = dict(row)
    if buf:
        if merged and (buf["end_ms"] - buf["start_ms"]) < int(min_ms):
            merged[-1]["end_ms"] = buf["end_ms"]
            merged[-1]["text"] = f"{merged[-1]['text']}{buf['text']}".strip()
        else:
            merged.append(buf)
    return merged
