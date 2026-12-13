"""云端配音编排:

    抽音频 → 阿里百炼 ASR 识别 → DeepSeek 翻译 → Azure TTS 配音
    → 按时间轴对齐拼轨 → ffmpeg 合成成片（烧录字幕）
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Callable

from .audio import extract_audio, probe_duration
from .asr_dashscope import ASR_MODEL_TAG
from .languages import LANGUAGES, get as get_lang, list_azure_voice_options, pick_azure_voice, speak_locale
from .pipeline import JobPaths, step_build_track, step_render, step_tts
from .srt_utils import dump_srt, save_srt

# 阶段进度回调: (phase, percent, message)
ProgressCb = Callable[[str, int, str], None]

DEFAULT_SUBTITLE_STYLE = (
    "FontName=Microsoft YaHei,FontSize=10,PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H00000000,BorderStyle=1,Outline=1.2,Shadow=0.0,"
    "Alignment=2,MarginV=36,MarginL=24,MarginR=24,Bold=-1,Italic=0,"
    "Spacing=0.0,WrapStyle=2"
)


def subtitle_style_with_pos(base_style: str, pos_y: float) -> str:
    """把字幕垂直位置 (0=贴底 → 1=贴顶, 与界面 subtitle_pos_y 同义) 转成
    ASS force_style 的 Alignment/MarginV。

    SRT 经 ffmpeg subtitles 烧录时 libass 默认 PlayRes 384x288,
    所以垂直边距按 288 个单位换算:
      下 1/3 → Alignment=2 (底部居中), MarginV=y*288
      中 1/3 → Alignment=5 (垂直居中), MarginV=0
      上 1/3 → Alignment=8 (顶部居中), MarginV=(1-y)*288
    """
    from .languages import _patch_force_style

    y = max(0.0, min(1.0, float(pos_y)))
    m = int(round(y * 288))
    if m <= 96:
        align, margin = 2, m
    elif m >= 192:
        align, margin = 8, 288 - m
    else:
        align, margin = 5, 0
    style = _patch_force_style(base_style or "", "Alignment", str(align))
    return _patch_force_style(style, "MarginV", str(margin))


def supported_target_langs() -> list[dict[str, str]]:
    """配音支持的目标语言（Azure 有原生 Neural 音色的东南亚语种）。"""
    return [
        {"code": code, "name": f"{cfg['display']} ({code})"}
        for code, cfg in LANGUAGES.items()
    ]


def local_dub_status(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """自检: 依赖 / ffmpeg / 阿里 ASR · DeepSeek · Azure Key, 供界面显示与提交前校验。"""
    from ..config import load_config

    cfg = config if config is not None else load_config()
    missing: list[str] = []
    for mod, pip_name in (
        ("dashscope", "dashscope"),
        ("azure.cognitiveservices.speech", "azure-cognitiveservices-speech"),
        ("openai", "openai"),
        ("qcloud_cos", "cos-python-sdk-v5"),
    ):
        try:
            __import__(mod)
        except Exception:
            missing.append(pip_name)

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        try:
            from .audio import _which_exe

            ffmpeg = _which_exe("ffmpeg") or ""
        except Exception:
            ffmpeg = ""

    has_deepseek = bool(str(cfg.get("deepseek_api_key") or "").strip()) or bool(
        os.environ.get("DEEPSEEK_API_KEY", "").strip()
    )
    has_dashscope = bool(str(cfg.get("dashscope_api_key") or "").strip()) or bool(
        os.environ.get("DASHSCOPE_API_KEY", "").strip()
    )
    has_azure = (
        bool(str(cfg.get("azure_speech_key") or "").strip())
        or bool(os.environ.get("AZURE_SPEECH_KEY", "").strip())
    ) and (
        bool(str(cfg.get("azure_speech_region") or "").strip())
        or bool(os.environ.get("AZURE_SPEECH_REGION", "").strip())
    )
    has_cos = bool(
        str(cfg.get("cos_secret_id") or "").strip()
        and str(cfg.get("cos_secret_key") or "").strip()
        and str(cfg.get("cos_bucket") or "").strip()
    )
    return {
        "ready": not missing and bool(ffmpeg) and has_deepseek and has_dashscope and has_azure and has_cos,
        "missing": missing,
        "ffmpeg": bool(ffmpeg),
        "has_deepseek_key": has_deepseek,
        "has_dashscope_key": has_dashscope,
        "has_azure_key": has_azure,
        "has_cos": has_cos,
        "pipeline": "ali-asr/deepseek/azure-tts",
        "target_langs": supported_target_langs(),
        "voices": list_azure_voice_options(str(cfg.get("dub_target_lang") or "vi")),
        "voices_by_lang": {code: list_azure_voice_options(code) for code in LANGUAGES},
    }


def run_local_dub(
    video: str | Path,
    *,
    work_root: str | Path,
    target_lang: str,
    source_lang: str = "zh",
    add_subtitle: bool = True,
    deepseek_api_key: str = "",
    dashscope_api_key: str = "",
    azure_speech_key: str = "",
    azure_speech_region: str = "",
    encoder: str = "h264_nvenc",
    quality: int = 22,
    subtitle_pos_y: float = 0.2,
    voice_gender: str = "auto",
    azure_voice_pack: str = "auto",
    azure_voice: str = "auto",
    force: bool = False,
    stop_after: str = "",
    skip_translate: bool = False,
    force_translate: bool = False,
    glossary: list | None = None,
    progress: ProgressCb | None = None,
    cancel: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """跑完整配音流程（阿里 ASR → DeepSeek → Azure TTS），返回成片/字幕等工作产物路径。

    subtitle_pos_y: 字幕垂直位置, 0=贴底 → 1=贴顶 (默认 0.2, 距底部 20%)。
    voice_gender: 'auto' 自动判男/女 | 'female' 强制女声 | 'male' 强制男声
    force: True=删掉本视频 work_dir 下全部中间产物，从识别开始重跑
    stop_after: '' 全程 | 'asr' 识别完停下 | 'translate' 翻译完停下（手动模式）
    glossary: 1.4.0 流水线术语表 [(中文, 译文), ...]；词条变化时旧译文作废重译。
    """
    video = Path(video)
    if not video.is_file():
        raise RuntimeError(f"视频文件不存在：{video}")

    lang_code = (target_lang or "vi").lower()
    if lang_code not in LANGUAGES:
        names = "、".join(f"{v['display']}({k})" for k, v in LANGUAGES.items())
        raise RuntimeError(f"本地配音暂只支持：{names}")
    lang = get_lang(lang_code)

    def report(phase: str, percent: int, message: str) -> None:
        if cancel:
            cancel()
        if progress:
            progress(phase, max(0, min(99, int(percent))), message)

    def checkpoint() -> None:
        if cancel:
            cancel()

    paths = JobPaths(video=video, work_dir=Path(work_root), target_lang=lang_code)

    # force 重跑（全部重新配音）：清掉本视频 work_dir 下全部中间产物，
    # 音频也重抽，保证新模型/新音色/新字幕位置全部生效。
    if force:
        report("preparing", 2, "强制重跑，正在清理旧中间产物…")
        for stale in paths.work_dir.glob("*"):
            try:
                if stale.is_file() or stale.is_symlink():
                    stale.unlink()
                elif stale.is_dir():
                    import shutil as _shutil

                    _shutil.rmtree(stale, ignore_errors=True)
            except OSError:
                pass
        try:
            asr_tag_path = paths.work_dir / ".asr_model"
            asr_tag_path.write_text(ASR_MODEL_TAG, encoding="utf-8")
        except OSError:
            pass

    # 识别引擎标记：换线路后旧 Whisper 字幕作废，避免复用错识别。
    asr_tag_path = paths.work_dir / ".asr_model"
    asr_tag = ASR_MODEL_TAG
    try:
        prev_model = asr_tag_path.read_text(encoding="utf-8").strip()
    except OSError:
        prev_model = ""
    if prev_model != asr_tag:
        if prev_model:
            report("transcribing", 6, "识别线路已切换为阿里云旗舰转写，旧识别作废重跑…")
        for stale in (
            paths.zh_srt,
            paths.tgt_srt,
            paths.tgt_aligned_srt,
            paths.dub_track,
            paths.out_video,
            paths.render_meta,
        ):
            try:
                if stale.is_file():
                    stale.unlink()
            except OSError:
                pass
        try:
            for clip in paths.dub_dir.glob("*.mp3"):
                try:
                    if clip.is_file():
                        clip.unlink()
                except OSError:
                    pass
        except OSError:
            pass
        try:
            asr_tag_path.write_text(asr_tag, encoding="utf-8")
        except OSError:
            pass

    # 断点续跑：各阶段产物齐了就跳过（重启/崩溃后自动续跑，不从头烧钱烧时间）
    have_audio = paths.audio_wav.is_file() and paths.audio_wav.stat().st_size > 0
    have_zh = paths.zh_srt.is_file() and paths.zh_srt.stat().st_size > 0
    have_tgt = paths.tgt_srt.is_file() and paths.tgt_srt.stat().st_size > 0
    have_track = paths.dub_track.is_file() and paths.dub_track.stat().st_size > 0
    have_final = paths.out_video.is_file() and paths.out_video.stat().st_size > 0

    # 1) 抽音频
    if have_audio:
        report("extracting", 6, "音频已就绪，跳过分离…")
    else:
        report("extracting", 4, "正在分离音频…")
        extract_audio(paths.video, paths.audio_wav)
    checkpoint()

    # 2) 阿里云 ASR 识别

    def on_asr(seg_count: int, total_dur: float, cur: float) -> None:
        if seg_count is not None and seg_count < 0:
            report("transcribing", 12, "阿里云转写排队/识别中（通常几分钟内完成）…")
            return
        if total_dur > 0:
            pct = 8 + int(32 * min(1.0, cur / total_dur))
        else:
            pct = 8 + min(30, seg_count)
        report("transcribing", pct, f"正在识别语音… 已识别 {seg_count} 句")

    from .asr_dashscope import transcribe
    from .languages import TTS_ALIGN_ATEMPO_MAX
    from .srt_utils import Cue as _Cue, load_srt as _load_srt

    asr_lang = (source_lang or "zh").strip().lower()
    cues: list[_Cue] = []
    if have_zh:
        try:
            cues = [c for c in _load_srt(paths.zh_srt.read_text(encoding="utf-8")) if (c.text or "").strip()]
        except Exception:
            cues = []
    if cues:
        report("transcribing", 40, f"识别已完成，复用 {len(cues)} 句…")
    else:
        report("transcribing", 8, "正在上传音频并提交阿里云识别…")
        cues = transcribe(
            paths.audio_wav,
            language_hints=[] if asr_lang in {"", "auto"} else [asr_lang],
            api_key=dashscope_api_key or None,
            save_to=paths.zh_srt,
            progress_callback=on_asr,
        )
        have_tgt = False
        have_track = False
        have_final = False
    if not cues:
        raise RuntimeError("没有识别到任何语音，无法配音（视频可能没有人声）")
    checkpoint()

    halt = str(stop_after or "").strip().lower()

    def _usage(tgt: list[_Cue] | None = None) -> dict[str, Any]:
        from .translate import get_translate_usage

        dur = 0.0
        try:
            dur = probe_duration(paths.audio_wav) if paths.audio_wav.is_file() else probe_duration(video)
        except Exception:
            dur = 0.0
        tokens = get_translate_usage()
        return {
            "asr_seconds": round(float(dur or 0), 2),
            "prompt_tokens": int(tokens.get("prompt_tokens") or 0),
            "completion_tokens": int(tokens.get("completion_tokens") or 0),
            "tts_chars": sum(len((c.text or "").strip()) for c in (tgt or [])),
            "cue_count": len(cues),
        }

    if halt == "asr":
        # 识别阶段只保留中文。旧译文必须清掉，否则编辑框会直接带上上次的越南语。
        for stale in (paths.tgt_srt, paths.tgt_aligned_srt, paths.dub_track, paths.out_video, paths.render_meta):
            try:
                if stale.is_file():
                    stale.unlink()
            except OSError:
                pass
        report("transcribing", 42, f"中文识别完成，共 {len(cues)} 句，等待核对…")
        return {
            "status": "awaiting_edit",
            "stage": "asr",
            "src_srt": Path(paths.zh_srt),
            "work_dir": Path(paths.work_dir),
            "cue_count": len(cues),
            "duration": _usage().get("asr_seconds") or 0,
            "usage": _usage(),
        }

    # 3) DeepSeek 翻译（译文已存在且行数对齐则复用，省 API 费用）
    if force_translate:
        have_tgt = False
        try:
            if paths.tgt_srt.is_file():
                paths.tgt_srt.unlink()
        except OSError:
            pass
        have_track = False
        have_final = False

    # 1.4.0：术语表变了，旧译文不能复用（否则术语不生效）
    import hashlib as _hashlib
    import json as _json

    gloss_pairs = [
        (str(g[0]).strip(), str(g[1]).strip())
        for g in (glossary or [])
        if isinstance(g, (list, tuple)) and len(g) >= 2 and str(g[0]).strip() and str(g[1]).strip()
    ]
    gloss_tag = _hashlib.md5(_json.dumps(gloss_pairs, ensure_ascii=False).encode("utf-8")).hexdigest()[:12] if gloss_pairs else ""
    gloss_tag_path = paths.work_dir / f".glossary_{lang_code}"
    try:
        prev_gloss = gloss_tag_path.read_text(encoding="utf-8").strip()
    except OSError:
        prev_gloss = ""
    if prev_gloss != gloss_tag and have_tgt and not skip_translate:
        have_tgt = False
        have_track = False
        have_final = False

    tgt_cues: list[_Cue] = []
    if have_tgt:
        try:
            loaded = [c for c in _load_srt(paths.tgt_srt.read_text(encoding="utf-8")) if (c.text or "").strip()]
            if len(loaded) == len(cues):
                tgt_cues = loaded
        except Exception:
            tgt_cues = []
    if tgt_cues:
        report("translating", 49, f"翻译已完成，复用 {len(tgt_cues)} 句…")
    elif skip_translate:
        raise RuntimeError("还没有译文，请先确认中文并翻译")
    else:
        report("translating", 44, f"正在翻译成{lang['display']}（DeepSeek）…")
        from .translate import reset_translate_usage, translate_cues

        reset_translate_usage()
        tgt_cues = translate_cues(
            cues,
            model="deepseek-chat",
            target_language=lang["english"],
            style_prompt=lang["style_prompt"],
            lang_code=lang_code,
            api_key=deepseek_api_key or None,
            glossary=gloss_pairs or None,
        )
        save_srt(paths.tgt_srt, tgt_cues)
        try:
            if gloss_tag:
                gloss_tag_path.write_text(gloss_tag, encoding="utf-8")
            elif gloss_tag_path.is_file():
                gloss_tag_path.unlink()
        except OSError:
            pass
        have_track = False
        have_final = False
    checkpoint()

    if halt == "translate":
        report("translating", 55, f"译文已出，共 {len(tgt_cues)} 句，可再改后再配音…")
        return {
            "status": "awaiting_edit",
            "stage": "translate",
            "src_srt": Path(paths.zh_srt),
            "srt": Path(paths.tgt_srt),
            "work_dir": Path(paths.work_dir),
            "cue_count": len(tgt_cues),
            "duration": _usage(tgt_cues).get("asr_seconds") or 0,
            "usage": _usage(tgt_cues),
        }

    # 4) TTS 配音（clips + 音轨都齐才复用；换声线后作废旧产物）
    gender_choice = str(voice_gender or "auto").strip().lower()
    if gender_choice not in {"auto", "female", "male"}:
        gender_choice = "auto"
    if gender_choice == "auto":
        from .gender import detect_gender

        detected = detect_gender(paths.audio_wav, cues=cues)
        detected_gender = str(detected.get("gender") or "female")
        conf = float(detected.get("confidence") or 0)
        f0 = detected.get("f0_med") or 0
        if detected_gender == "unknown" or conf < 0.6:
            gender_choice = "female"
            report("dubbing", 51, "自动检测音色把握不大，默认女声（可在参数里强制指定）")
        else:
            gender_choice = detected_gender
            label = "男声" if gender_choice == "male" else "女声"
            report("dubbing", 51, f"已检测为{label}（置信度 {conf:.2f}，基频 {f0}Hz）")
    voice_choice = str(azure_voice or azure_voice_pack or "auto").strip()
    azure_voice_id = pick_azure_voice(
        lang_code,
        gender_choice,
        choice=voice_choice,
        seed=str(Path(video).resolve()) + "|" + video.stem,
    )
    azure_voice = azure_voice_id
    tts_tag = f"azure-24k|{azure_voice_id}"
    tts_tag_path = paths.work_dir / ".tts_engine"
    try:
        prev_tts = tts_tag_path.read_text(encoding="utf-8").strip()
    except OSError:
        prev_tts = ""
    if prev_tts != tts_tag:
        have_track = False
        have_final = False
        if prev_tts:
            report("dubbing", 50, "配音声线已更换，旧配音作废重合成…")

    have_clips = False
    if have_track:
        try:
            expected = {f"{i:04d}.mp3" for i in range(len(tgt_cues))}
            present = {p.name for p in paths.dub_dir.glob("*.mp3") if p.is_file() and p.stat().st_size > 0}
            have_clips = bool(expected) and expected <= present
        except OSError:
            have_clips = False
    clips: list[Path] = []
    if have_clips and have_track:
        report("dubbing", 85, f"配音已完成，复用 {len(tgt_cues)} 段…")
        clips = [paths.dub_dir / f"{i:04d}.mp3" for i in range(len(tgt_cues))]
    else:
        report("dubbing", 50, f"正在合成配音（Azure · {azure_voice_id}）…")
        total = len(tgt_cues)

        def on_tts(done: int, _total: int) -> None:
            n = _total or total
            pct = 50 + int(35 * min(1.0, done / max(n, 1)))
            report("dubbing", pct, f"正在合成配音… {done}/{n}")

        clips = step_tts(
            paths,
            dump_srt(tgt_cues),
            provider_cfg={
                "lang_code": lang_code,
                "azure_key": azure_speech_key or None,
                "azure_region": azure_speech_region or None,
                "voice": azure_voice_id,
                "speak_lang": speak_locale(lang_code),
            },
            quality_check=True,
            progress_cb=on_tts,
            cancel_cb=cancel,
        )
        try:
            tts_tag_path.write_text(tts_tag, encoding="utf-8")
        except OSError:
            pass
        have_track = False
        have_final = False

    # 5) 对齐拼轨（字幕折行规则变了也要重出对齐字幕和成片）
    sub_tag = "src-timeline-v1"
    sub_tag_path = paths.work_dir / ".sub_layout"
    try:
        prev_sub = sub_tag_path.read_text(encoding="utf-8").strip()
    except OSError:
        prev_sub = ""
    if prev_sub != sub_tag:
        have_final = False

    if (
        have_track
        and prev_sub == sub_tag
        and paths.tgt_aligned_srt.is_file()
        and paths.tgt_aligned_srt.stat().st_size > 0
    ):
        report("rendering", 90, "时间轴已对齐，跳过拼轨…")
        clips = [paths.dub_dir / f"{i:04d}.mp3" for i in range(len(tgt_cues))]
    else:
        report("rendering", 87, "正在对齐配音时间轴…")
        step_build_track(
            paths,
            clips,
            dump_srt(tgt_cues),
            align_mode="natural",
            align_atempo_max=float(TTS_ALIGN_ATEMPO_MAX.get(lang_code, 1.25)),
        )
        try:
            sub_tag_path.write_text(sub_tag, encoding="utf-8")
        except OSError:
            pass
        have_final = False

    # 6) 合成成片
    if have_final:
        report("rendering", 98, "成片已存在，直接复用…")
        out = paths.out_video
    else:
        report("rendering", 92, "正在合成视频…")
        out = step_render(
            paths,
            burn_subtitles=bool(add_subtitle),
            subtitle_style=subtitle_style_with_pos(DEFAULT_SUBTITLE_STYLE, subtitle_pos_y),
            length_mode="match_video",
            encoder=encoder,
            quality=quality,
            lang_code=lang_code,
        )

    usage = _usage(tgt_cues)
    return {
        "status": "succeed",
        "video": Path(out),
        "srt": Path(paths.tgt_srt) if paths.tgt_srt.exists() else Path(paths.tgt_aligned_srt),
        "src_srt": Path(paths.zh_srt),
        "work_dir": Path(paths.work_dir),
        "duration": usage.get("asr_seconds") or probe_duration(video),
        "usage": usage,
    }
