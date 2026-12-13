"""合成最终视频：原画面 + 新配音 + 烧录译文字幕。

长度匹配策略 (length_mode):
- match_video (推荐/默认): 成片尽量贴齐原视频时长、画面按原速播放。
    配音比视频长时, 把配音加速到等长 (atempo)。
    max_audio_speedup 是配音加速上限 (默认 1.3): 超出上限才用轻微放慢画面兜底,
    保证配音不变"花栗鼠"。绝大多数情况成片 = 原视频时长, 画面原速。
- match_audio: 配音更长时, 把视频整体放慢到等长 (画面动作变慢, 配音完整原速)。
    优点是配音完全自然, 缺点是画面会被拖慢、成片变长。仅在不在乎画面变慢时用。
- shortest: 按两者更短的那个结束 (原行为, 可能截断尾句)。

字幕时间轴 (match_video 且配音被加速时):
- tgt_aligned_srt 的时间是配音原长 (0~a_dur); 配音被 atempo 压缩后, 整体时间需
  除以 audio_tempo 才能贴齐烧字幕后的画面。故 burn 时会写一份 rescale 临时 SRT。
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from .audio import ensure_ffmpeg, probe_duration, run
from .srt_utils import Cue, load_srt, save_srt


def _escape_for_subtitles(path: Path) -> str:
    """ffmpeg 的 subtitles 滤镜对 Windows 路径要特殊转义。"""
    s = str(path.resolve()).replace("\\", "/")
    if len(s) > 1 and s[1] == ":":
        s = s[0] + r"\:" + s[2:]
    # 单引号/分号/逗号会截断 subtitles='...' 参数，必须转义
    s = s.replace("'", r"\'").replace(";", r"\;").replace(",", r"\,")
    return s


def _atempo_chain(ratio: float) -> str:
    """atempo 单次 0.5~2.0, 大倍率需要连乘。"""
    if ratio <= 0:
        ratio = 1.0
    parts = []
    r = ratio
    while r > 2.0:
        parts.append("atempo=2.0")
        r /= 2.0
    while r < 0.5:
        parts.append("atempo=0.5")
        r /= 0.5
    parts.append(f"atempo={r:.4f}")
    return ",".join(parts)


def _resolve_target_duration(
    *,
    v_dur: float,
    a_dur: float,
    final_dur: float,
    mode: str,
    audio_tempo: Optional[float],
) -> float:
    """成片目标时长 (秒), 供背景声拉伸与 apad 对齐。"""
    m = (mode or "match_video").lower()
    if m == "shortest":
        dub_dur = a_dur / audio_tempo if audio_tempo and audio_tempo > 1.001 else a_dur
        return min(v_dur, dub_dur)
    if final_dur > 0:
        return final_dur
    if m == "match_audio":
        return a_dur
    return v_dur


def _rescale_srt(src: Path, dst: Path, scale: float) -> Path:
    """把一份 SRT 的所有时间 × scale, 写到 dst。

    match_video 模式配音被 atempo 压缩后, aligned SRT (配音原长时间轴) 需整体
    ÷ audio_tempo (= × 1/audio_tempo) 才能贴齐烧字幕后的画面。这里 scale 传
    1/audio_tempo。scale<=0.001 视为不缩放, 直接复制。
    """
    if scale <= 0.001:
        import shutil
        shutil.copy2(src, dst)
        return dst
    cues = load_srt(src.read_text(encoding="utf-8"))
    scaled = [
        Cue(index=c.index, start=c.start * scale, end=c.end * scale, text=c.text)
        for c in cues
    ]
    save_srt(dst, scaled)
    return dst


# 硬件编码器: 在没有对应显卡/驱动的电脑上会运行时失败, 需自动降级到 libx264。
_HW_ENCODERS = {"h264_nvenc", "hevc_nvenc", "h264_amf", "hevc_amf", "h264_qsv", "hevc_qsv"}


def _video_codec_args(enc: str, quality: int, video_setpts: bool) -> list[str]:
    """按编码器名返回对应的 ffmpeg 视频编码参数。"""
    enc = (enc or "libx264").lower()
    q = str(int(quality))
    if enc == "libx264":
        return ["-c:v", "libx264", "-preset", "fast", "-crf", q]
    if enc == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "balanced", "-rc", "cqp", "-qp_i", q, "-qp_p", q]
    if enc == "hevc_amf":
        return ["-c:v", "hevc_amf", "-quality", "balanced", "-rc", "cqp", "-qp_i", q, "-qp_p", q]
    if enc == "h264_nvenc":
        args = ["-c:v", "h264_nvenc", "-preset", "p4", "-tune", "ll", "-rc", "vbr", "-cq", q]
        if video_setpts:
            args += ["-fps_mode", "cfr"]
        return args
    if enc == "hevc_nvenc":
        return ["-c:v", "hevc_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", q]
    if enc == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", q]
    # 透传: 用户直接指定编码器, quality 作为 CRF/cq
    return ["-c:v", enc, "-preset", "fast"]


def _find_sublist(seq: list, sub: list) -> int:
    """返回 sub 在 seq 中首次出现的起始下标, 找不到返回 -1。"""
    if not sub:
        return -1
    n, m = len(seq), len(sub)
    for i in range(n - m + 1):
        if seq[i:i + m] == sub:
            return i
    return -1


def mux(
    video: str | Path,
    audio: str | Path,
    out_path: str | Path,
    *,
    burn_srt: Optional[Path] = None,
    subtitle_style: str = "FontName=Arial,FontSize=20,Outline=2,Alignment=2,MarginV=40,WrapStyle=0",
    length_mode: str = "match_video",
    max_video_slowdown: float = 1.3,
    max_audio_speedup: float = 1.3,
    allowed_stretch: float = 1.12,
    encoder: str = "libx264",
    quality: int = 20,
    scale_subs_with_audio: bool = False,
) -> Path:
    """
    encoder:
        - 'libx264'  : CPU 软编 (兼容性最好, 慢)
        - 'h264_amf' : AMD AMF 硬编 (AMD 独显/核显, 最快)
        - 'h264_nvenc': NVIDIA NVENC 硬编 (N 卡)
        - 'h264_qsv' : Intel Quick Sync (Intel 核显)
        - 其它 ffmpeg 支持的都可以直接传
    quality: libx264 走 CRF, 硬编走对应的量化参数 (amf=qp_i/qp_p, nvenc=cq)
    length_mode:
        - 'match_video' (默认/推荐): 成片允许比原视频长 allowed_stretch 倍 (默认1.12)。
            配音在允许范围内不加速, 画面轻微放慢; 超出允许范围才加速配音;
            超出 max_audio_speedup 才进一步放慢画面兜底。
        - 'match_audio': 配音更长时把视频整体放慢到等长 (画面变慢, 配音原速完整)。
        - 'shortest'   : 按两者更短的那个结束 (原行为, 可能截断尾句)
    allowed_stretch: match_video 下允许成片比原视频拉长的倍数 (默认 1.12, 即+12%)。
        例如 80s 视频允许成片到 89.6s, 配音在这个范围内不加速, 语速更自然。
    max_audio_speedup: match_video 下配音整体加速上限 (默认 1.3)。
        配音超出上限的部分改由轻微放慢画面吸收, 保证配音不"花栗鼠"。
        上限内: 成片=原视频时长, 画面原速; 超上限: 成片=配音加速后长度 (略长于原视频)。
    max_video_slowdown: match_audio 下视频放慢的"建议上限"倍数 (默认 1.3), 仅打警告不冻结。
    """
    ffmpeg = ensure_ffmpeg()
    video = Path(video)
    audio = Path(audio)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    v_dur = probe_duration(video)
    a_dur = probe_duration(audio)
    mode = (length_mode or "match_video").lower()

    # 根据长度和模式决定要不要对任一路做变速。
    # match_video (推荐): 成片贴齐原视频时长、画面原速; 配音超出部分先加速配音,
    #   超 max_audio_speedup 才轻微放慢画面兜底, 保证配音不"花栗鼠"。
    # match_audio: 配音原速完整, 视频放慢到配音长度 (画面变慢、成片变长)。
    # shortest: 不处理, 自然截断。
    video_setpts: Optional[float] = None  # >1 放慢, <1 加速 (setpts 因子)
    audio_tempo: Optional[float] = None   # atempo 倍率 (>1 加速配音)
    final_dur: float = -1.0               # 成片目标时长; -1 = 后面按模式定

    if a_dur > v_dur + 0.05:  # 音频更长
        if mode == "match_video":
            # 允许成片比原视频长 allowed_stretch 倍 (默认 1.12)。
            # 配音在允许范围内 → 画面轻微放慢, 配音原速 (语速更自然)。
            # 超出允许范围 → 先加速配音; 超出 max_audio_speedup → 画面兜底放慢。
            max_allowed = v_dur * float(allowed_stretch)
            if a_dur <= max_allowed + 0.1:
                # 配音在允许范围内: 不加速配音, 画面放慢到配音长度
                video_setpts = a_dur / v_dur
                final_dur = a_dur
                print(
                    f"[render] 配音 {a_dur:.1f}s 在允许范围 (视频 {v_dur:.1f}s × "
                    f"{allowed_stretch:.2f} = {max_allowed:.1f}s), "
                    f"画面放慢 {video_setpts:.3f}×, 配音原速"
                )
            else:
                # 配音超出允许范围: 需要加速配音到 max_allowed
                needed = a_dur / max_allowed  # 配音需要压缩到的倍率
                audio_tempo = min(needed, float(max_audio_speedup))
                if needed > audio_tempo + 0.01:
                    # 超出加速上限: 进一步放慢画面兜底
                    video_setpts = (a_dur / audio_tempo) / v_dur
                    print(
                        f"[render] 配音需 {needed:.3f}× 超过上限 {max_audio_speedup}×, "
                        f"配音加速 {audio_tempo:.3f}× + 画面兜底放慢 {video_setpts:.3f}×"
                    )
                else:
                    # 加速后成片 = a_dur/audio_tempo = max_allowed = v_dur×allowed_stretch。
                    # 画面必须同步放慢到同等长度, 否则视频原速(V)比配音(V×1.12)短,
                    # 画面提前结束、字幕尾部对不上 (此前对不上的根因)。
                    video_setpts = (a_dur / audio_tempo) / v_dur
                    print(
                        f"[render] 配音超出允许范围, 加速 {audio_tempo:.3f}× "
                        f"(配音 {a_dur:.1f}s → {a_dur/audio_tempo:.1f}s), "
                        f"画面放慢 {video_setpts:.3f}× 对齐"
                    )
                final_dur = a_dur / audio_tempo
        elif mode == "match_audio":
            ratio_needed = a_dur / v_dur  # 视频需要放慢到的倍数
            video_setpts = ratio_needed
            if ratio_needed > max_video_slowdown + 0.01:
                # 超出建议上限: 不再冻结帧, 继续放慢到底, 只打警告
                print(
                    f"[render] ⚠ 视频放慢 {ratio_needed:.3f}× 超过建议上限 "
                    f"{max_video_slowdown}× (match_audio: 配音原速, 为保证视频完整不冻结帧, "
                    f"仍按 {ratio_needed:.3f}× 放慢画面)"
                )
            final_dur = a_dur
        # shortest 不处理, 自然截断

    elif a_dur < v_dur - 0.05:  # 音频更短 (tight 去气口: 配音无气口, 比视频短很多)
        if mode == "match_video":
            # 去气口模式: 配音紧凑无间隙, 视频加速到配音长度, 画面跟着紧凑
            video_setpts = a_dur / v_dur  # < 1.0 → 视频加速
            final_dur = a_dur
            speedup = v_dur / a_dur if a_dur > 0.01 else 1.0
            print(
                f"[render] 配音 {a_dur:.1f}s < 视频 {v_dur:.1f}s "
                f"(去气口), 视频加速 {speedup:.2f}× 对齐配音"
            )
        # match_audio / shortest: 不处理, 视频原速, 配音提前结束

    # ---- 组装 ffmpeg 命令 ----
    cmd: list[str] = [ffmpeg, "-y", "-i", str(video), "-i", str(audio)]

    video_filters: list[str] = []
    audio_filters: list[str] = []

    # 字幕默认跟画面/原识别时间轴；只有明确跟配音轨走时才按 audio_tempo 缩放。
    burn_target: Optional[Path] = burn_srt
    if (
        scale_subs_with_audio
        and burn_srt is not None
        and audio_tempo
        and abs(audio_tempo - 1.0) > 0.001
    ):
        burn_target = _rescale_srt(
            Path(burn_srt), out.parent / f"{out.stem}.subscaled.srt", 1.0 / audio_tempo
        )

    # 关键顺序: 先 setpts 把视频放慢/兜底, 然后再烧字幕 (让 subtitles 滤镜看到
    # 拉伸后的 PTS, 才能匹配时间轴)。反过来写会导致字幕整体偏移。
    if video_setpts:
        video_filters.append(f"setpts={video_setpts:.4f}*PTS")
    if burn_target is not None:
        esc = _escape_for_subtitles(burn_target)
        video_filters.append(f"subtitles='{esc}':force_style='{subtitle_style}'")

    if audio_tempo and abs(audio_tempo - 1.0) > 0.001:
        audio_filters.append(_atempo_chain(audio_tempo))

    need_reencode = bool(video_filters)

    target_dur = _resolve_target_duration(
        v_dur=v_dur,
        a_dur=a_dur,
        final_dur=final_dur,
        mode=mode,
        audio_tempo=audio_tempo,
    )

    if video_filters:
        cmd += ["-vf", ",".join(video_filters)]
    if audio_filters:
        cmd += ["-af", ",".join(audio_filters)]

    if need_reencode:
        enc = (encoder or "libx264").lower()
        codec_args = _video_codec_args(enc, int(quality), bool(video_setpts))
        cmd += codec_args
    else:
        enc = "copy"
        codec_args = ["-c:v", "copy"]
        cmd += codec_args

    cmd += ["-map", "0:v:0", "-map", "1:a:0"]
    cmd += ["-c:a", "aac", "-b:a", "192k"]

    # 长度控制
    if mode == "shortest":
        cmd += ["-shortest"]
    elif mode == "match_video":
        cmd += ["-t", f"{target_dur:.3f}"]
    elif mode == "match_audio":
        cmd += ["-t", f"{target_dur:.3f}"]

    cmd += [str(out)]
    try:
        run(cmd)
    except Exception as first_exc:
        # 硬件编码器 (NVENC/AMF/QSV) 在没有对应显卡/驱动的电脑上会失败 → 自动降级到 libx264 软编 (CPU)
        if need_reencode and enc in _HW_ENCODERS:
            i = _find_sublist(cmd, codec_args)
            if i >= 0:
                cmd[i:i + len(codec_args)] = _video_codec_args("libx264", int(quality), bool(video_setpts))
                print(f"[render] 硬件编码器 {enc} 不可用 ({first_exc}), 自动降级到 libx264 软编 (CPU)")
                # 软编重试产物可能是上次失败的半截文件，必须先删，否则 -y 续写出坏片
                try:
                    if out.is_file():
                        out.unlink()
                except OSError:
                    pass
                run(cmd)
            else:
                raise
        else:
            raise
    # 成片校验：0 字节/缺失直接失败，不写 meta、不返回坏路径
    try:
        if not out.is_file() or out.stat().st_size == 0:
            raise RuntimeError(f"合成成片失败，产物为空：{out}")
    except OSError as exc:
        raise RuntimeError(f"合成成片失败，无法读取产物：{out}（{exc}）")

    # 写 render meta: 记录成片的变速参数, 供导出外挂 SRT 时缩放时间轴用。
    # aligned.srt 时间轴是配音原长 (0~a_dur); 成片里配音被 audio_tempo 压缩,
    # 外挂 SRT 需整体 ÷audio_tempo (即 ×1/audio_tempo) 才贴合成片。
    # audio_tempo 为 None/1.0 时无需缩放。
    import json
    meta = {
        "audio_tempo": audio_tempo if audio_tempo else 1.0,
        "video_setpts": video_setpts if video_setpts else 1.0,
        "final_dur": final_dur if final_dur > 0 else (a_dur if a_dur > v_dur else v_dur),
        "v_dur": v_dur,
        "a_dur": a_dur,
    }
    meta_path = out.parent / f"{out.stem}.render_meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    return out
