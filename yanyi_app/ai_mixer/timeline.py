"""原声片段硬约束：切点必须落在完整句子上，不能切进句中。"""

from __future__ import annotations

from typing import Any


class TimelineError(Exception):
    def __init__(self, code: str, message: str, sentence_id: str = "", hint: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.sentence_id = sentence_id
        self.hint = hint

    def as_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "message": self.message,
            "sentence_id": self.sentence_id,
            "hint": self.hint,
        }


def _ms(value: Any) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return 0


def _windows(windows: list[Any] | None) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for item in windows or []:
        if isinstance(item, dict):
            a, b = _ms(item.get("start_ms") if item.get("start_ms") is not None else item.get("src_start_ms")), _ms(item.get("end_ms") if item.get("end_ms") is not None else item.get("src_end_ms"))
        else:
            a, b = _ms(item[0]), _ms(item[1])
        if b > a:
            out.append((a, b))
    return out


def validate_segment(
    segment: dict[str, Any],
    source_ms: int,
    *,
    allowed_windows: list[Any] | None = None,
    min_ms: int = 200,
) -> list[dict[str, str]]:
    errors: list[TimelineError] = []
    sid = str(segment.get("id") or "")
    start = _ms(segment.get("src_start_ms"))
    end = _ms(segment.get("src_end_ms"))
    text = str(segment.get("text") or "").strip()
    total = _ms(source_ms)
    if not text:
        errors.append(TimelineError("NO_TEXT", "原声句子没有文案", sid, "识别结果不能当空句来切。"))
    if end <= start:
        errors.append(TimelineError("EMPTY_SPEECH", "原声区间无效", sid))
    if start < 0 or (total > 0 and end > total):
        errors.append(TimelineError("OUT_OF_SOURCE", "原声区间超出成片时长", sid, "不能切到片外。"))
    if end - start < int(min_ms):
        errors.append(TimelineError("TOO_SHORT", "原声句子太短", sid, "过短碎块应先合并成完整句。"))
    windows = _windows(allowed_windows)
    if windows:
        if not any(start == a and end == b for a, b in windows):
            errors.append(TimelineError(
                "MID_SENTENCE",
                "不能从一句话中间切开",
                sid,
                "只允许按完整原声句子的起止来切。",
            ))
    return [e.as_dict() for e in errors]


def validate_combo(
    combo: list[dict[str, Any]],
    source_ms_by_path: dict[str, int] | None = None,
    *,
    allowed_by_path: dict[str, list[Any]] | None = None,
) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    if len(combo or []) < 2:
        errors.append(TimelineError("NO_CLIPS", "至少需要两句完整原声才能拼接", hint="请补充原声片段后重试。").as_dict())
        return errors
    sources = source_ms_by_path or {}
    allowed = allowed_by_path or {}
    for item in combo:
        path = str(item.get("path") or item.get("id") or "")
        errors.extend(validate_segment(
            item,
            sources.get(path, _ms(item.get("source_ms") or 0)),
            allowed_windows=allowed.get(path),
        ))
    return errors
