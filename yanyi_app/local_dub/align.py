"""按 SRT 时间轴把多段配音拼成整轨。

四种对齐策略:
- natural  (推荐): 完全不变速, 按 TTS 自己的语速播放。
                   时间轴只决定"这句从哪里开始读"; 如果比时间轴短就补静音,
                   比时间轴长就顺延, 最终长度由总配音决定。
                   效果: 配音节奏统一自然, 不语速过快; 画面由 render 放慢到配音长度。
- tight    (去气口): 句尾结束下一句立即开始, 删掉句间停顿气口。
                     配音轨紧凑无静音, 字幕时间轴自动跟着紧凑, 完美对齐。
                     效果: 成片更短更紧凑, 画面由 render 放慢到配音长度。
- stretch  (兼容): 局部变速对齐时间轴, 但限制最大变速比(max_ratio)。
                   超过限制的句子保持原速, 允许溢出。
                   效果: 大部分段落严格对齐画面, 个别句子可能节奏不一致。
- pad      (严格): 不变速, 空位补静音, 长句直接截断。
                   效果: 严格对齐时间轴, 但可能打断句子。

设计原则 (2026-06-18 修订):
- 配音允许加速: TTS rate + natural 模式全局 atempo (上限 1.4) + render 兜底 atempo (上限 1.5),
  三层协作让配音≈视频长度, 成片尽量=原视频时长、画面原速。
- fixed_rate 控制 TTS 合成语速; align 的 atempo 是对齐压缩, 即使 fixed_rate 模式也生效。
- 每句完整说完, 不截断 (用户硬约束)。
- 不冻结尾帧, 保证产出从头到尾连贯、可看的完整视频 (用户硬约束)。
- render.py match_video: 配音超 align+render 双层加速上限才轻微放慢画面兜底。
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import List

from .audio import ensure_ffmpeg, probe_duration, run
from .languages import all_codes
from .srt_utils import Cue


def _align_work_dir(out: Path) -> Path:
    """每种语言独立对齐缓存, 避免多语言并行拼轨时互相覆盖临时 wav。"""
    stem = out.stem
    if "." in stem:
        suffix = stem.rsplit(".", 1)[-1].lower()
        if suffix in all_codes():
            return out.parent / f"_align_tmp_{suffix}"
    return out.parent / "_align_tmp"


def _atempo_filter(ratio: float) -> str:
    """ffmpeg atempo 单次只支持 0.5~2.0, 大倍率需要连乘。"""
    if ratio <= 0:
        ratio = 1.0
    parts: List[str] = []
    r = ratio
    while r > 2.0:
        parts.append("atempo=2.0")
        r /= 2.0
    while r < 0.5:
        parts.append("atempo=0.5")
        r /= 0.5
    parts.append(f"atempo={r:.4f}")
    return ",".join(parts)


def _normalize_clip(
    ffmpeg: str,
    src: Path,
    dst: Path,
    *,
    tempo: float = 1.0,
    trim_seconds: float | None = None,
    trim_silence: bool = False,
) -> None:
    """把一段配音转成统一格式(mono 44.1kHz), 可选变速和裁剪。

    trim_silence: 去除首尾静音 (tight 去气口模式用), 保留 30ms 避免词粘连。
    """
    args = [ffmpeg, "-y", "-i", str(src)]
    filters: List[str] = []
    if trim_silence:
        # silenceremove: 去首尾静音, 各保留 30ms 过渡
        filters.append(
            "silenceremove=start_periods=1:start_silence=0.03:start_threshold=-40dB"
            ":stop_periods=-1:stop_silence=0.03:stop_threshold=-40dB"
        )
    if tempo and abs(tempo - 1.0) > 0.001:
        filters.append(_atempo_filter(tempo))
    if filters:
        args += ["-af", ",".join(filters)]
    args += ["-ac", "1", "-ar", "44100"]
    if trim_seconds is not None:
        args += ["-t", f"{trim_seconds:.3f}"]
    args += [str(dst)]
    run(args)


def _apply_global_atempo(
    ffmpeg: str,
    clips: List[Path],
    work_dir: Path,
    atempo: float,
) -> List[Path]:
    """对所有 clip 统一施加一个 atempo, 返回新 clip 列表 (原文件不动)。

    atempo=1.0 直接返回原列表。用于 natural 模式的全局轻度匀加速,
    保证每句不截断、不语速过快的前提下把总长压到上限内。
    """
    if abs(atempo - 1.0) <= 0.001:
        return clips
    out_dir = work_dir / "_global_atempo"
    out_dir.mkdir(exist_ok=True)
    new_clips: List[Path] = []
    for i, clip in enumerate(clips):
        dst = out_dir / f"g{i:04d}.wav"
        _normalize_clip(ffmpeg, clip, dst, tempo=atempo)
        new_clips.append(dst)
    return new_clips


def build_dub_track(
    clips: List[Path],
    cues: List[Cue],
    total_duration: float,
    out_path: str | Path,
    *,
    mode: str = "natural",
    max_ratio: float = 1.15,
    max_total_ratio: float = 1.3,
    max_sentence_atempo: float = 1.25,
    fixed_rate: float | None = None,
    max_global_atempo: float = 1.4,
    meta_out: dict | None = None,
) -> tuple[Path, List[Cue]]:
    """把多段配音拼成完整音轨, 同时返回"实际时间轴"的 cues。

    返回: (音轨文件路径, 对齐后的 cue 列表 — text 和原 cue 一致, 时间是实际播放时间)

    mode: 'natural' | 'stretch' | 'pad'
    max_ratio: stretch 模式下单句最大变速倍率
    fixed_rate: 用户固定语速 (GUI 滑块)。非 None 时跳过 atempo 兜底 —
        用户已指定语速, 配音就是那个速度, 不再二次加速。
    """
    if len(clips) != len(cues):
        raise RuntimeError(f"配音数量与字幕行数不一致（clips={len(clips)}, cues={len(cues)}）")
    ffmpeg = ensure_ffmpeg()
    mode = (mode or "natural").lower()
    tight = (mode == "tight")  # 紧凑模式: 去气口, 句尾结束下一句立即开始

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    work = _align_work_dir(out)
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)

    fixed_clips: List[Path] = []
    start_times: List[float] = []  # 每段实际开始时间

    # natural/tight 模式: 仅在非固定语速时施加全局 atempo 压缩。
    # fixed_rate 模式下用户已自己设定语速, 不二次加速 — 用户设多少就是多少。
    global_atempo = 1.0
    if mode in ("natural", "tight") and fixed_rate is None and total_duration > 0.1:
        try:
            total_dub = sum(probe_duration(c) for c in clips)
        except Exception:
            total_dub = 0.0
        if total_dub > total_duration + 0.5:
            cap = max(1.0, float(max_global_atempo or 1.4))
            global_atempo = min(total_dub / total_duration, cap)
            if global_atempo > 1.001:
                print(f"[align] natural 全局 atempo={global_atempo:.3f} "
                      f"(配音 {total_dub:.1f}s > 视频 {total_duration:.1f}s)")

    if meta_out is not None:
        # 1.4.0：把对齐阶段的整体变速倍率交给流水线质检
        meta_out["global_atempo"] = round(float(global_atempo), 4)
        meta_out["mode"] = mode
    cursor = 0.0  # natural 模式下的推进游标
    MIN_GAP = 0.12  # 句间最小间隔：上一句结束到下一句开始至少 120ms，
    # 否则 TTS 单字碎音会粘成一片，听感就是"不连贯/抢话"。
    for i, (clip, cue) in enumerate(zip(clips, cues)):
        try:
            dur = probe_duration(clip)
        except Exception as e:
            print(f"[align] 配音时长探测失败 [{i}] {clip.name}: {e}, 用静音替代")
            dur = 0.0
        target = cue.duration
        fixed = work / f"fix_{i:04d}.wav"

        if dur <= 0.01:
            # 异常短音频, 用 target 长度的静音替代
            t = max(target, 0.05)
            run([ffmpeg, "-y", "-f", "lavfi", "-i",
                 f"anullsrc=r=44100:cl=mono:d={t:.3f}", "-ac", "1", str(fixed)])
            fixed_clips.append(fixed)
            if mode in ("natural", "tight"):
                if tight:
                    start = cursor  # 紧凑: 紧接上一句
                else:
                    start = max(cue.start, cursor)
                cursor = start + t
            else:
                start = cue.start
            start_times.append(start)
            continue

        # ---- 模式分发 ----
        if mode in ("natural", "tight"):
            # 原速或全局 atempo 压缩 (上限 1.25, 让配音接近视频长度)
            # tight 模式额外去除每句配音首尾静音, 消除句间气口
            _normalize_clip(ffmpeg, clip, fixed, tempo=global_atempo, trim_silence=tight)
            real_dur = probe_duration(fixed)
            if tight:
                # 紧凑去气口: 紧接上一句结尾, 不等字幕时间（仍保留最小间隔防粘连）
                start = cursor + (MIN_GAP if i else 0.0)
            else:
                # natural: 不早于字幕时间, 也不早于前一句结束+最小间隔
                start = max(cue.start, cursor + (MIN_GAP if i else 0.0))
            cursor = start + real_dur

        elif mode == "stretch":
            if dur > target and target > 0.05:
                ratio = min(dur / target, max_ratio)
                _normalize_clip(ffmpeg, clip, fixed, tempo=ratio)
            else:
                _normalize_clip(ffmpeg, clip, fixed)
            start = cue.start

        elif mode == "pad":
            # 严格按 target 长度, 长了截断, 短了补静音
            if dur > target and target > 0.05:
                _normalize_clip(ffmpeg, clip, fixed, trim_seconds=target)
            elif dur < target:
                pad = target - dur
                run([ffmpeg, "-y", "-i", str(clip), "-af",
                     f"apad=pad_dur={pad:.3f}", "-ac", "1", "-ar", "44100",
                     "-t", f"{target:.3f}", str(fixed)])
            else:
                _normalize_clip(ffmpeg, clip, fixed)
            start = cue.start
        else:
            raise ValueError(f"未知对齐模式: {mode}")

        fixed_clips.append(fixed)
        start_times.append(start)

    # natural/tight 模式下总长由实际配音决定
    if mode in ("natural", "tight"):
        try:
            last_dur = probe_duration(fixed_clips[-1]) if fixed_clips else 0.0
        except Exception:
            last_dur = 0.0
        last_end = start_times[-1] + last_dur if fixed_clips else 0.0
        # tight 模式：总长不能短于视频长，否则视频会被截断；
        # 也不能短于配音长+尾部静音，否则配音尾段消失
        MIN_TAIL = 0.3  # tight 模式尾部保留 300ms 静音作为呼吸缓冲
        total = max(total_duration, last_end + MIN_TAIL)
    else:
        total = total_duration

    # 用 adelay + amix 摆放每段
    filter_parts: List[str] = []
    inputs: List[str] = []
    for i, (clip, start) in enumerate(zip(fixed_clips, start_times)):
        inputs.extend(["-i", str(clip)])
        delay_ms = max(0, int(start * 1000))
        filter_parts.append(f"[{i}:a]adelay={delay_ms}|{delay_ms},apad[a{i}]")
    mix_inputs = "".join(f"[a{i}]" for i in range(len(fixed_clips)))
    filter_complex = (
        ";".join(filter_parts)
        + f";{mix_inputs}amix=inputs={len(fixed_clips)}:normalize=0[mix]"
    )

    run([
        ffmpeg, "-y", *inputs,
        "-filter_complex", filter_complex,
        "-map", "[mix]",
        "-ac", "2", "-ar", "44100",
        "-t", f"{total:.3f}",
        str(out),
    ])

    # 生成"实际时间轴"的 cues: 根据每段实际起始和实际时长
    aligned: List[Cue] = []
    for i, (cue, start, fixed) in enumerate(zip(cues, start_times, fixed_clips), start=1):
        try:
            real_dur = probe_duration(fixed)
        except Exception:
            real_dur = cue.duration
        aligned.append(Cue(index=i, start=start, end=start + real_dur, text=cue.text))

    return out, aligned
