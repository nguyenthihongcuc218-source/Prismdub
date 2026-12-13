"""通用服务工具：错误文案、视频后缀、时长格式化。

云端配音通道已删除，本模块不再提供任何云端调用。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .errors import SDKError

VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}

ProgressCallback = Callable[[str], None]


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    total = int(round(float(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:d}:{secs:02d}"


_ALWAYS_RULES = (
    ("疑似吞字", "配音合成异常：某句音频明显偏短，已停止以免产出有问题的成片。请点「重试」；其余排队任务已暂停。"),
    ("疑似异常", "配音合成异常：某句音频时长不对。请点「重试」。"),
    ("配音音频过短", "配音合成异常：某句音频过短。请点「重试」。"),
    ("配音音频明显短于字幕", "配音合成异常：某句音频明显短于字幕。请点「重试」。"),
    ("配音音频明显长于字幕", "配音合成异常：某句音频明显长于字幕。请点「重试」。"),
    ("没有识别到任何语音", "没有识别到人声，无法配音。请确认视频里有说话声。"),
    ("InvalidSubscriptionKey", "配音密钥无效或区域不对。请联系服务商检查。"),
)

_FALLBACK_RULES = (
    ("unauthorized", "上游接口拒绝访问，密钥可能失效。请联系服务商。"),
    ("authentication", "上游接口鉴权失败。请联系服务商检查密钥。"),
    ("quota", "上游额度不足。请联系服务商充值。"),
    ("insufficient", "上游额度不足。请联系服务商充值。"),
    ("timed out", "上游处理超时，请稍后点「重试」。"),
    ("timeout", "上游处理超时，请稍后点「重试」。"),
    ("ffmpeg", "本机缺少 ffmpeg，无法合成视频。请联系服务商重新安装。"),
    ("No module named", "配音依赖未装全。请联系服务商重新安装。"),
    ("qcloud", "对象存储上传失败，语音识别无法开始。请联系服务商检查存储配置。"),
    ("dashscope", "语音识别失败，请稍后点「重试」。"),
    ("deepseek", "翻译失败，请稍后点「重试」。"),
    ("speechsdk", "配音合成失败，请稍后点「重试」。"),
)


def human_error(exc: Exception) -> str:
    from .http_util import friendly_connect_error

    raw = str(exc) or "任务失败"
    if "10061" in raw or "积极拒绝" in raw:
        return friendly_connect_error(exc)
    lowered = raw.lower()
    for needle, text in _ALWAYS_RULES:
        if needle.lower() in lowered:
            return text or raw
    if isinstance(exc, SDKError):
        return raw
    for needle, text in _FALLBACK_RULES:
        if needle.lower() in lowered:
            return text or raw
    if len(raw) > 180:
        raw = raw[:177] + "…"
    return f"处理失败：{raw}"
