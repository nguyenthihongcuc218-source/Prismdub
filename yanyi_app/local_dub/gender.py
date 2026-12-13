"""轻量男女声检测：零新依赖，只用 numpy + soundfile。

原理：成年男声基频集中在 85~155Hz，女声 165~255Hz。对 16k 单声道
音频分帧做自相关估 F0，有效帧投票 + 频谱质心辅助，短视频单人声够用。
误判时前端可手动强制指定男/女声纠正。
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional


def _read_mono(audio_path: str | Path, target_sr: int = 16000) -> tuple["object", int]:
    import soundfile as sf

    data, sr = sf.read(str(audio_path), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if int(sr) != target_sr:
        import numpy as np

        ratio = float(sr) / float(target_sr)
        idx = (np.arange(int(len(mono) / ratio)) * ratio).astype(int)
        idx = idx[idx < len(mono)]
        mono = mono[idx]
        sr = target_sr
    return mono, int(sr)


def _frame_f0(frame: "object", sr: int) -> float:
    """单帧自相关估基频，失败返回 0。只关心 80~300Hz 人声带。"""
    import numpy as np

    frame = np.asarray(frame, dtype=np.float64)
    frame = frame - frame.mean()
    if np.max(np.abs(frame)) < 1e-4:
        return 0.0
    corr = np.correlate(frame, frame, mode="full")[len(frame) - 1 :]
    if corr[0] <= 0:
        return 0.0
    corr = corr / corr[0]
    lo = max(1, int(sr / 300))
    hi = min(len(corr) - 1, int(sr / 80))
    if hi <= lo:
        return 0.0
    peak = int(np.argmax(corr[lo : hi + 1])) + lo
    if corr[peak] < 0.3:
        return 0.0
    return float(sr) / float(peak)


def _spectral_centroid(frame: "object", sr: int) -> float:
    import numpy as np

    frame = np.asarray(frame, dtype=np.float64)
    windowed = frame * np.hanning(len(frame))
    spec = np.abs(np.fft.rfft(windowed))
    if spec.sum() <= 0:
        return 0.0
    freqs = np.fft.rfftfreq(len(frame), 1.0 / sr)
    return float((freqs * spec).sum() / spec.sum())


def detect_gender(
    audio_path: str | Path,
    cues: Optional[Iterable] = None,
    *,
    sample_seconds: float = 60.0,
) -> dict:
    """返回 {"gender": "male"|"female", "confidence": 0~1, "f0_med": Hz}。

    cues 可选：有字幕时间轴时按人声段加权采样；无则均匀采样全文件。
    全异常兜底 female（保持现有默认女声行为）。
    """
    try:
        import numpy as np

        mono, sr = _read_mono(audio_path)
        total = len(mono) / float(sr)
        if total <= 0:
            raise ValueError("empty audio")

        segments: list[tuple[float, float]] = []
        if cues:
            for cue in cues:
                try:
                    s, e = float(cue.start), float(cue.end)
                except Exception:
                    continue
                if e > s and e > 0 and s < total:
                    segments.append((max(0.0, s), min(total, e)))
        if not segments:
            end = min(total, max(10.0, sample_seconds))
            segments = [(0.0, end)]

        frame_len = int(sr * 0.03)
        hop = int(sr * 0.015)
        f0_list: list[float] = []
        centroid_list: list[float] = []
        budget = int(sample_seconds * sr)
        used = 0
        for s, e in segments:
            if used >= budget:
                break
            start = int(s * sr)
            stop = min(int(e * sr), len(mono))
            pos = start
            while pos + frame_len <= stop and used < budget:
                frame = mono[pos : pos + frame_len]
                f0 = _frame_f0(frame, sr)
                if 80.0 <= f0 <= 300.0:
                    f0_list.append(f0)
                    centroid_list.append(_spectral_centroid(frame, sr))
                pos += hop
                used += hop
            if len(f0_list) >= 400:
                break

        if len(f0_list) < 10:
            # 有效帧不足时: 返回 unknown, 让调用方知道检测失败, 由 UI 决定默认行为
            return {"gender": "unknown", "confidence": 0.0, "f0_med": 0.0}
        f0_med = float(np.median(np.asarray(f0_list)))
        male_ratio = float(np.mean(np.asarray(f0_list) < 160.0))
        female_ratio = float(np.mean(np.asarray(f0_list) >= 165.0))
        centroid_med = float(np.median(np.asarray(centroid_list))) if centroid_list else 0.0

        score_female = 0.0
        score_female += max(0.0, min(1.0, (f0_med - 140.0) / 80.0))
        if centroid_med > 0:
            score_female += max(0.0, min(1.0, (centroid_med - 1500.0) / 2500.0))
            score_female /= 2.0
        score_female = max(0.0, min(1.0, score_female * 0.6 + (1.0 - male_ratio) * 0.4))

        if f0_med < 160.0:
            # 男性区间：男性帧占绝对优势（比例差 > 0.3）才判男，避免把背景音乐干扰误判
            # 其余情况（含男女比例接近 / 男声区但女声帧也不少）→ f0 中值判断
            male_dominance = male_ratio - female_ratio
            if male_dominance > 0.30 and male_ratio > 0.60:
                gender = "male"
                confidence = max(0.55, min(0.90, 0.65 + male_dominance * 0.4))
            else:
                # 男女比例接近或女性帧不少 → 判女，但降低置信度
                gender = "female"
                confidence = max(0.50, min(0.75, 0.55 + female_ratio * 0.25))
        else:
            gender = "female"
            confidence = max(0.55, min(0.95, 0.60 + score_female * 0.35))
        return {"gender": gender, "confidence": round(confidence, 2), "f0_med": round(f0_med, 1)}
    except Exception:
        # 检测全程失败: 返回 unknown, 让调用方明确知道检测不可用, 而非静默默认女声
        return {"gender": "unknown", "confidence": 0.0, "f0_med": 0.0}
