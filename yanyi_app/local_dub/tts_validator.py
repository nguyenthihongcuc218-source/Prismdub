"""TTS 产物检查：空文件 / 过短 / 时长和文本严重不符则重试。"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Tuple


def estimate_speech_duration(text: str, lang: str = "id") -> float:
    """按目标语言字符率估算原速朗读时长（秒）。"""
    if not text or not text.strip():
        return 0.0
    text = text.strip()
    code = (lang or "id").lower().split("-")[0]
    zh_chars = len(re.findall(r"[\u4e00-\u9fff]", text))

    if code in {"zh", "zh-cn", "zh-tw"}:
        return max(0.4, zh_chars / 4.5)

    from .languages import CHARS_PER_SEC

    cps = CHARS_PER_SEC.get(code, 13.0)
    # 越南语/印尼语等拉丁字母（含声调符号）按字符计；夹杂中文时分段相加
    if zh_chars:
        rest = re.sub(r"[\u4e00-\u9fff]", "", text)
        return max(0.4, zh_chars / 4.5 + len(rest) / cps)
    return max(0.4, len(text) / cps)


def get_audio_duration(audio_path: Path) -> float:
    from ..audio_helpers import NO_WINDOW
    from .audio import _which_exe

    ffprobe = _which_exe("ffprobe") or "ffprobe"
    try:
        result = subprocess.run(
            [
                ffprobe, "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(audio_path),
            ],
            capture_output=True, text=True, timeout=10, **NO_WINDOW,
        )
        return float(result.stdout.strip() or 0)
    except Exception:
        return 0.0


def get_speech_duration(audio_path: Path, *, total_duration: float) -> float | None:
    """扣除首尾静音后的语音跨度，保留句内停顿；探测失败返回 None。

    Azure 的短句可能附带较长尾部静音，不能把容器总时长直接当作发音时长。
    只在初步检查疑似超长时调用，避免正常片段多跑一次解码。
    """
    from ..audio_helpers import NO_WINDOW
    from .audio import _which_exe

    ffmpeg = _which_exe("ffmpeg") or "ffmpeg"
    try:
        result = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-nostdin", "-i", str(audio_path),
                "-af", "silencedetect=noise=-50dB:d=0.05", "-f", "null", "-",
            ],
            capture_output=True, text=True, timeout=30, **NO_WINDOW,
        )
        if result.returncode != 0:
            return None
        events = re.findall(r"silence_(start|end):\s*([0-9]+(?:\.[0-9]+)?)", result.stderr)
        intervals = []
        silence_start = None
        for kind, value in events:
            position = min(total_duration, max(0.0, float(value)))
            if kind == "start":
                silence_start = position
            elif silence_start is not None:
                intervals.append((silence_start, position))
                silence_start = None
        if silence_start is not None:
            intervals.append((silence_start, total_duration))

        speech_start, speech_end = 0.0, total_duration
        for start, end in intervals:
            if start <= 0.01:
                speech_start = max(speech_start, end)
            if end >= total_duration - 0.01:
                speech_end = min(speech_end, start)
        return max(0.0, speech_end - speech_start)
    except Exception:
        return None


def check_tts_quality(
    audio_path: Path,
    text: str,
    *,
    lang: str = "id",
    rate: float = 1.0,
    min_ratio: float = 0.35,
    max_ratio: float = 3.5,
) -> Tuple[bool, str]:
    """检查 TTS 输出是否合理。返回 (是否合理, 失败原因)。

    rate: 合成时的 SSML 语速倍率。期望时长按原速估算后再除以 rate。
    """
    if not audio_path.exists():
        return False, "音频文件不存在"
    if audio_path.stat().st_size < 100:
        return False, "音频文件过小 (< 100 字节)"

    actual = get_audio_duration(audio_path)
    if actual < 0.1:
        return False, "配音音频过短"
    if actual < 0.4 and len((text or "").strip()) > 8:
        return False, "配音音频过短，合成可能被截断"

    expected = estimate_speech_duration(text, lang=lang)
    expected = expected / max(0.5, float(rate or 1.0))
    if expected < 0.3:
        return True, ""

    # 纯倍率对短句很敏感：先确认超出的部分是否只是首尾静音。
    # 探测失败仍沿用原判定；去静音后也要检查截断和真正超长，不能直接放行。
    if actual / expected > max_ratio:
        speech_duration = get_speech_duration(audio_path, total_duration=actual)
        if speech_duration is not None:
            actual = speech_duration
            if actual < 0.1:
                return False, "配音音频过短"
            if actual < 0.4 and len((text or "").strip()) > 8:
                return False, "配音音频过短，合成可能被截断"

    ratio = actual / expected
    if ratio < min_ratio:
        return False, "配音音频明显短于字幕，合成可能不完整"
    if ratio > max_ratio:
        return False, "配音音频明显长于字幕，合成可能异常"
    return True, ""
