"""微软 Azure 语音服务在线 TTS（官方 azure-cognitiveservices-speech SDK，需 Key）。

覆盖语种与 Edge 同源（Neural 音色）：
- ms-MY-OsmanNeural（男）、ms-MY-YasminNeural（女）
- th-TH-NiwatNeural（男）、th-TH-PremwadeeNeural（女）
- vi-VN-NamMinhNeural（男）、vi-VN-HoaiMyNeural（女）
- id-ID-ArdiNeural（男）、id-ID-GadisNeural（女）

语速用 SSML <prosody rate="N%">；音量用 <prosody volume="N%">。
pitch 参数沿用旧接口的 Hz 偏移，内部近似换成半音。
文档：https://learn.microsoft.com/azure/ai-services/speech-service/
"""
from __future__ import annotations

import os
import xml.sax.saxutils as _sax
from pathlib import Path


def _resolve_key_region(
    key: str | None = None, region: str | None = None
) -> tuple[str, str]:
    key = (key or "").strip()
    region = (region or "").strip()
    if not key or not region:
        try:
            from ..config import load_config

            cfg = load_config() or {}
            key = key or str(cfg.get("azure_speech_key") or "").strip()
            region = region or str(cfg.get("azure_speech_region") or "").strip()
        except Exception:
            pass
    key = key or os.environ.get("AZURE_SPEECH_KEY", "").strip()
    region = region or os.environ.get("AZURE_SPEECH_REGION", "").strip()
    if not key or not region:
        raise RuntimeError("请先在「设置 · 配音线路」里填写 Azure Speech Key 与 Region（配音用）")
    return key, region


def _voice_locale(voice: str) -> str:
    parts = [p for p in str(voice or "").split("-") if p]
    if len(parts) >= 2:
        return f"{parts[0]}-{parts[1]}"
    return "en-US"


def _build_ssml(
    text: str,
    *,
    voice: str,
    rate: float,
    volume: float,
    pitch_st: float,
    speak_lang: str | None = None,
) -> str:
    """拼 SSML。rate/volume 为倍率（1.0=原样），pitch_st 为半音偏移。

    speak_lang: 多语种音色要读的目标语言（如 vi-VN）；与 voice 前缀不同时包 <lang>。
    """
    rate_pct = int(round((float(rate) - 1.0) * 100))
    vol_pct = int(round((min(float(volume), 1.0) - 1.0) * 100))
    pitch = float(pitch_st)
    escaped = _sax.escape(text or " ")
    locale = _sax.escape(_voice_locale(voice))
    target = _sax.escape((speak_lang or locale).replace("_", "-"))
    body = escaped
    if target and target.lower() != locale.lower():
        body = f"<lang xml:lang='{target}'>{escaped}</lang>"
    return (
        f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='{locale}'>"
        f"<voice name='{_sax.escape(str(voice))}'>"
        f"<prosody rate='{rate_pct:+d}%' volume='{vol_pct:+d}%' pitch='{pitch:+.1f}st'>"
        f"{body}"
        f"</prosody></voice></speak>"
    )


def synth(
    text: str,
    out_path: str | Path,
    *,
    voice: str = "id-ID-GadisNeural",
    rate: float = 1.0,
    volume: float = 1.0,
    pitch: int = 0,
    key: str | None = None,
    region: str | None = None,
    speak_lang: str | None = None,
    timeout: int = 120,
) -> Path:
    """同步合成一句语音到 mp3 文件。

    Args:
        rate:   语速倍率，1.0=原速，1.2=快 20%（SSML prosody rate）
        volume: 音量倍率，1.0=原量（Azure 不支持放大，只做衰减）
        pitch:  旧语义为 Hz 偏移（-50~+50）；此处近似换算为半音传入
        timeout: 单句超时秒数
    """
    try:
        import azure.cognitiveservices.speech as speechsdk
    except ImportError as exc:
        raise RuntimeError(
            f"缺少 azure-cognitiveservices-speech 依赖，请执行 pip install azure-cognitiveservices-speech（{exc}）"
        ) from exc

    sub_key, sub_region = _resolve_key_region(key, region)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    import uuid as _uuid

    tmp = out.with_name(f"{out.name}.tmp.{_uuid.uuid4().hex[:8]}")

    # 旧 pitch（Hz）→ 半音近似换算：±50Hz ≈ ±6st
    pitch_st = max(-12.0, min(12.0, float(pitch or 0) * 0.12))
    ssml = _build_ssml(
        text, voice=voice, rate=rate, volume=volume, pitch_st=pitch_st, speak_lang=speak_lang
    )

    speech_config = speechsdk.SpeechConfig(subscription=sub_key, region=sub_region)
    # 24kHz 比 16kHz 更接近 Edge 在线听感，避免被当成“没接上 Azure”
    speech_config.set_speech_synthesis_output_format(
        speechsdk.SpeechSynthesisOutputFormat.Audio24Khz160KBitRateMonoMp3
    )
    audio_config = speechsdk.audio.AudioOutputConfig(filename=str(tmp))
    synthesizer = None
    try:
        synthesizer = speechsdk.SpeechSynthesizer(
            speech_config=speech_config, audio_config=audio_config
        )
        future = synthesizer.speak_ssml_async(ssml)
        try:
            # azure-cognitiveservices-speech 的 future.get() 参数名是 timeout=，不是位置参数
            result = future.result(timeout=timeout)
        except AttributeError:
            # fallback: 某些旧版本 SDK 的 future 没有 result() 方法
            result = future.get()
        except TypeError:
            # 某些版本用 positional timeout 参数
            result = future.get(timeout)
        if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
            details = ""
            try:
                cd = result.cancellation_details
                details = f"{getattr(cd, 'reason', '')}: {getattr(cd, 'error_details', '')}".strip(": ")
            except Exception:
                details = str(result.reason)
            raise RuntimeError(f"Azure TTS 合成失败（voice={voice}）：{details or result.reason}")
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise
    finally:
        synthesizer = None

    try:
        tmp.replace(out)
    except OSError as exc:
        raise RuntimeError(f"Azure TTS 产物落盘失败：{exc}") from exc
    if not out.is_file() or out.stat().st_size == 0:
        raise RuntimeError("Azure TTS 产物为空（合成失败，请重试）")
    return out
