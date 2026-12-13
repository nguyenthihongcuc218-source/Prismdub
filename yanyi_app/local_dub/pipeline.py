"""配音步骤：抽音频产物路径 + Azure TTS + 对齐拼轨 + 合成成片。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from .align import build_dub_track
from .audio import probe_duration
from .render import mux
from .srt_utils import Cue, load_srt, save_srt


@dataclass
class JobPaths:
    """同一个视频的中间产物路径。"""

    video: Path
    work_dir: Path
    target_lang: str = "id"
    audio_wav: Path = field(init=False)
    zh_srt: Path = field(init=False)
    tgt_srt: Path = field(init=False)
    tgt_aligned_srt: Path = field(init=False)
    dub_dir: Path = field(init=False)
    dub_track: Path = field(init=False)
    out_video: Path = field(init=False)
    render_meta: Path = field(init=False)

    def __post_init__(self):
        stem = self.video.stem
        lang = (self.target_lang or "id").lower()
        self.target_lang = lang
        try:
            abs_video = Path(self.video).resolve()
        except OSError:
            abs_video = Path(self.video)
        suffix = ""
        try:
            if abs_video.is_file():
                st = abs_video.stat()
                import hashlib

                digest = hashlib.md5(
                    f"{abs_video}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8")
                ).hexdigest()[:8]
                suffix = f"_{digest}"
        except Exception:
            suffix = ""
        self.work_dir = Path(self.work_dir) / f"{stem}{suffix}"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.audio_wav = self.work_dir / f"{stem}.wav"
        self.zh_srt = self.work_dir / f"{stem}.zh.srt"
        self.tgt_srt = self.work_dir / f"{stem}.{lang}.srt"
        self.tgt_aligned_srt = self.work_dir / f"{stem}.{lang}.aligned.srt"
        self.dub_dir = self.work_dir / "dub" / lang
        self.dub_dir.mkdir(parents=True, exist_ok=True)
        self.dub_track = self.work_dir / f"{stem}.{lang}.wav"
        self.out_video = self.work_dir / f"{stem}.{lang}.final.mp4"
        self.render_meta = self.work_dir / f"{stem}.{lang}.render_meta.json"


def qc_rates_path(paths: "JobPaths") -> Path:
    return paths.work_dir / f"{paths.video.stem}.{paths.target_lang}.tts_rates.qc.json"


def qc_align_path(paths: "JobPaths") -> Path:
    return paths.work_dir / f"{paths.video.stem}.{paths.target_lang}.align.qc.json"


def qc_render_meta_path(paths: "JobPaths") -> Path:
    """render.mux 写的 meta：<out.stem>.render_meta.json（out = *.final.mp4）。"""
    return paths.out_video.parent / f"{paths.out_video.stem}.render_meta.json"


def step_tts(
    paths: JobPaths,
    srt_text: str,
    *,
    provider_cfg: dict,
    progress_cb=None,
    quality_check: bool = True,
    max_retries: int = 2,
    cancel_cb=None,
) -> List[Path]:
    """逐句 Azure TTS。质量不达标就重试，缺段直接失败。"""
    import shutil
    import time as _time

    from .languages import CHARS_PER_SEC, get as get_lang, tts_cfg
    from .tts_azure import synth as azure_synth
    from .tts_validator import check_tts_quality

    lang_code = (provider_cfg.get("lang_code") or paths.target_lang or "id").lower()
    provider_cfg = tts_cfg(
        lang_code, provider_cfg, fixed_rate=provider_cfg.get("fixed_rate")
    )
    voice = provider_cfg.get("voice", "?")
    print(f"[TTS] {paths.video.name} lang={lang_code} voice={voice}")

    if paths.dub_dir.exists():
        shutil.rmtree(paths.dub_dir, ignore_errors=True)
    paths.dub_dir.mkdir(parents=True, exist_ok=True)
    if paths.dub_track.exists():
        paths.dub_track.unlink(missing_ok=True)

    tgt_cues = load_srt(srt_text)
    save_srt(paths.tgt_srt, tgt_cues)
    if not tgt_cues:
        raise ValueError("译文为空，无法合成配音（翻译可能失败，请重试）")

    cps = CHARS_PER_SEC.get(lang_code, 13.0)
    rate_max = float(provider_cfg.get("rate_max", 1.25))
    fixed_rate = provider_cfg.get("fixed_rate")
    if fixed_rate is not None:
        fixed_rate = max(0.5, min(float(fixed_rate), 2.0))
        print(f"[TTS] 固定语速模式: rate={fixed_rate:.2f}")

    try:
        video_duration = probe_duration(paths.video)
    except Exception:
        video_duration = 0.0
    global_rate = 1.0
    if fixed_rate is None and video_duration > 0.1 and tgt_cues:
        total_est = sum(len(c.text) / cps for c in tgt_cues if (c.text or "").strip())
        if total_est > video_duration:
            global_rate = min(total_est / video_duration, rate_max)
            print(
                f"[TTS] 全局 rate boost: 预估配音 {total_est:.1f}s > 视频 {video_duration:.1f}s, "
                f"所有句 rate={global_rate:.3f}"
            )

    def _estimate_rate(text: str, cue_duration: float, base_rate: float) -> float:
        if fixed_rate is not None:
            return fixed_rate
        if cue_duration < 0.3 or not text.strip():
            return max(base_rate, global_rate)
        est_duration = len(text) / cps
        sentence_rate = base_rate
        if est_duration > cue_duration * 1.15:
            sentence_rate = min(est_duration / cue_duration, rate_max)
        return min(max(sentence_rate, global_rate, base_rate), rate_max)

    def _synth_one(text: str, out: Path, cue: Cue) -> float:
        base_rate = float(provider_cfg.get("rate", 1.0))
        est_rate = _estimate_rate(text, cue.duration, base_rate)
        azure_cfg = get_lang(lang_code).get("azure") or {}
        voice_name = provider_cfg.get("voice") or azure_cfg.get("voice") or ""
        azure_synth(
            text or " ",
            out,
            voice=voice_name,
            rate=est_rate,
            volume=float(provider_cfg.get("volume", 1.0)),
            pitch=int(provider_cfg.get("pitch", 0)),
            key=(provider_cfg.get("azure_key") or None),
            region=(provider_cfg.get("azure_region") or None),
            speak_lang=(provider_cfg.get("speak_lang") or None),
        )
        return est_rate

    clips: List[Path] = []
    rates: List[float] = []
    total = len(tgt_cues)
    for i, cue in enumerate(tgt_cues):
        if cancel_cb:
            cancel_cb()
        out = paths.dub_dir / f"{i:04d}.mp3"
        text = cue.text or " "
        est_rate = 1.0
        attempts = 0
        while attempts <= max_retries:
            try:
                est_rate = _synth_one(text, out, cue)
                if quality_check:
                    ok, reason = check_tts_quality(out, text, lang=lang_code, rate=est_rate)
                    if ok:
                        break
                    attempts += 1
                    if attempts > max_retries:
                        raise RuntimeError(
                            f"第 {i + 1} 句配音失败：{reason}。请点「重试」。"
                        )
                    print(f"[TTS] 第 {i + 1} 句质量检查未通过 ({reason}), 重试 {attempts}/{max_retries}...")
                    _time.sleep(1.0)
                else:
                    break
            except Exception as e:
                attempts += 1
                if attempts > max_retries:
                    raise
                print(f"[TTS] 第 {i + 1} 句失败, 重试 {attempts}/{max_retries}: {e}")
                _time.sleep(2.0)
        clips.append(out)
        rates.append(float(est_rate))
        if progress_cb:
            progress_cb(i + 1, total)

    # 1.4.0：记录每句 TTS 语速倍率，供流水线自动质检（加速是否超阈值）
    try:
        import json as _json

        qc_rates_path(paths).write_text(
            _json.dumps({"lang": lang_code, "global_rate": round(global_rate, 4), "rates": [round(r, 4) for r in rates]}),
            encoding="utf-8",
        )
    except Exception:
        pass

    bad = [str(p) for p in clips if not Path(p).is_file() or Path(p).stat().st_size == 0]
    if bad:
        raise RuntimeError(f"配音产物缺失 {len(bad)} 段，首段：{bad[0]}（请重试该任务）")
    return clips


def step_build_track(
    paths: JobPaths,
    clips: List[Path],
    srt_text: str,
    *,
    align_mode: str,
    stretch_max_ratio: float = 1.15,
    max_total_ratio: float = 1.3,
    max_sentence_atempo: float = 1.25,
    fixed_rate: float | None = None,
    align_atempo_max: float = 1.4,
) -> Path:
    tgt_cues = load_srt(srt_text)
    align_meta: dict = {}
    try:
        total = probe_duration(paths.video)
    except Exception as exc:
        # C01: 与 step_tts 的 try 兜底保持一致 —— 探测失败不应让整条任务崩掉。
        print(f"[Track][警告] 无法探测视频时长，按 0 处理：{exc}")
        total = 0.0
    track, aligned = build_dub_track(
        clips,
        tgt_cues,
        total_duration=total,
        out_path=paths.dub_track,
        mode=align_mode,
        max_ratio=stretch_max_ratio,
        max_total_ratio=max_total_ratio,
        max_sentence_atempo=max_sentence_atempo,
        fixed_rate=fixed_rate,
        max_global_atempo=align_atempo_max,
        meta_out=align_meta,
    )
    try:
        import json as _json

        qc_align_path(paths).write_text(_json.dumps(align_meta), encoding="utf-8")
    except Exception:
        pass
    from .languages import split_cues_for_display

    lc = (paths.target_lang or "id").lower()
    # 对齐字幕只作配音实际落点记录；烧录/导出用原识别时间轴（见 step_render）
    save_srt(paths.tgt_aligned_srt, split_cues_for_display(aligned, lc))
    return track


def step_render(
    paths: JobPaths,
    *,
    burn_subtitles: bool,
    subtitle_style: str,
    length_mode: str = "match_video",
    max_video_slowdown: float = 1.3,
    max_audio_speedup: float = 1.3,
    allowed_stretch: float = 1.12,
    encoder: str = "libx264",
    quality: int = 20,
    lang_code: str | None = None,
) -> Path:
    lc = (lang_code or paths.target_lang or "id").lower()
    from .languages import split_cues_for_display, subtitle_force_style

    style = subtitle_force_style(subtitle_style, lc)
    srt: Path | None = None
    if burn_subtitles and paths.tgt_srt.exists():
        # 烧录跟原 ASR 时间轴：第 N 句越南文出现在第 N 句中文开口的同一段
        cues = load_srt(paths.tgt_srt.read_text(encoding="utf-8"))
        burn_srt = paths.work_dir / f"{paths.video.stem}.{lc}.burn.srt"
        save_srt(burn_srt, split_cues_for_display(cues, lc))
        srt = burn_srt

    return mux(
        paths.video,
        paths.dub_track,
        paths.out_video,
        burn_srt=srt,
        subtitle_style=style,
        length_mode=length_mode,
        max_video_slowdown=max_video_slowdown,
        max_audio_speedup=max_audio_speedup,
        allowed_stretch=allowed_stretch,
        encoder=encoder,
        quality=quality,
        scale_subs_with_audio=False,
    )
