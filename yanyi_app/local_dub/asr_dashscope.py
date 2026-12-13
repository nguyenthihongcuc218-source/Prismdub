"""阿里百炼 DashScope 语音识别，输出带时间轴的 SRT cues。

默认使用百炼当前推荐的非实时旗舰：qwen-audio-3.0-asr-flash-filetrans。
提交失败时依次回退 fun-asr、paraformer-v2，保证旧账号也能转写。

流程：本地 wav → 腾讯云 COS 公网 URL → Transcription.async_call
→ 轮询 SUCCEEDED → 下载 transcription_url → sentences 转 Cue。
"""
from __future__ import annotations

import json
import os
import time
from http import HTTPStatus
from pathlib import Path
from typing import Callable, List, Optional

from .logger import get_logger
from .srt_utils import Cue, save_srt

_log = get_logger("asr_dashscope")

# 百炼录音文件转写：官方首选 → 次选 → 旧模型兜底
ASR_MODELS = (
    "qwen-audio-3.0-asr-flash-filetrans",
    "fun-asr",
    "paraformer-v2",
)
ASR_MODEL = ASR_MODELS[0]
ASR_MODEL_TAG = f"dashscope-{ASR_MODEL}"

# 轮询配置：先立刻查一次（短音频经常几秒就完成），之后再间隔等待
_POLL_INTERVAL = 5.0
_POLL_TIMEOUT = 3600.0
_SUCCEEDED = "SUCCEEDED"
_FAILED = "FAILED"


def _resolve_api_key(api_key: str | None = None) -> str:
    key = (api_key or "").strip()
    if key:
        return key
    try:
        from ..config import load_config

        key = str((load_config() or {}).get("dashscope_api_key") or "").strip()
    except Exception:
        key = ""
    if key:
        return key
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not key:
        raise RuntimeError("请先在「设置 · 配音线路」里填写 DashScope API Key（阿里 ASR 用）")
    return key


def _public_audio_url(audio_path: str | Path) -> tuple[str, str]:
    """把本地音频传到腾讯云 COS，返回 (公网URL, cos_key)。cos_key 供转写完成后清理。"""
    from ..cos_upload import upload_to_cos

    url, cos_key = upload_to_cos(Path(audio_path), purpose="asr_audio")
    if not url or not str(url).startswith("http"):
        raise RuntimeError("COS 上传音频失败，未拿到可访问的公网 URL")
    return url, cos_key


def _parse_sentences(result_json: dict) -> List[Cue]:
    """DashScope 转写结果 JSON → Cue 列表。兼容 transcripts[].sentences[] 与顶层 sentences[] 两种结构。"""
    sentences: list[dict] = []
    transcripts = result_json.get("transcripts") or []
    if isinstance(transcripts, list):
        for t in transcripts:
            if isinstance(t, dict):
                sentences.extend(t.get("sentences") or [])
    if not sentences and isinstance(result_json.get("sentences"), list):
        sentences = result_json["sentences"]
    cues: List[Cue] = []
    idx = 0
    for sent in sentences:
        if not isinstance(sent, dict):
            continue
        text = str(sent.get("text") or "").strip()
        if not text:
            continue
        try:
            start = float(sent.get("begin_time", 0) or 0) / 1000.0
            end = float(sent.get("end_time", 0) or 0) / 1000.0
        except (TypeError, ValueError):
            continue
        if end <= start:
            continue
        idx += 1
        cue = Cue(index=idx, start=start, end=end, text=text)
        # 1.4.0：上游若返回句级置信度就记下来，供流水线质检；不返回则为 None（质检跳过该项）
        conf = None
        for key in ("confidence", "sentence_confidence", "score"):
            if sent.get(key) is not None:
                try:
                    conf = float(sent.get(key))
                except (TypeError, ValueError):
                    conf = None
                break
        cue.confidence = conf  # type: ignore[attr-defined]
        cues.append(cue)
    return cues


def asr_confidence_path(zh_srt: str | Path) -> Path:
    p = Path(zh_srt)
    return p.with_name(p.name[: -len(".srt")] + ".asr_conf.qc.json" if p.name.endswith(".srt") else p.name + ".asr_conf.qc.json")


def save_confidence_sidecar(zh_srt: str | Path, cues: List[Cue]) -> None:
    """有任意一句带置信度时写 sidecar；否则删除旧 sidecar，避免质检读到过期数据。"""
    import json

    path = asr_confidence_path(zh_srt)
    values = [getattr(c, "confidence", None) for c in cues]
    try:
        if any(v is not None for v in values):
            path.write_text(json.dumps({"confidence": values}), encoding="utf-8")
        elif path.is_file():
            path.unlink()
    except OSError:
        pass


def _output_get(output, key: str, default=None):
    """兼容 DashScope output 为 dict / 对象 两种形态。"""
    if output is None:
        return default
    if isinstance(output, dict) or hasattr(output, "get"):
        try:
            val = output.get(key)
            if val is not None:
                return val
        except Exception:
            pass
    return getattr(output, key, default)


def _download_result_json(url: str) -> dict:
    import urllib.request

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=60) as resp:
        raw = resp.read().decode("utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise RuntimeError("阿里 ASR 结果 JSON 格式异常（顶层非对象）")
    return data


def transcribe(
    audio_path: str | Path,
    *,
    language_hints: Optional[List[str]] = None,
    api_key: str | None = None,
    save_to: str | Path | None = None,
    progress_callback: Optional[Callable[[int, float, float], None]] = None,
    model: str | None = None,
) -> List[Cue]:
    """阿里云录音文件识别：audio_path(本地 wav) → Cue 列表。

    progress_callback: 可选回调 (seg_count, total_duration_seconds, current_time_seconds)。
    云端排队期间 seg_count 传 -1（调用方可据此显示"云端转写中"而非卡死）。
    """
    try:
        from dashscope.audio.asr import Transcription
    except ImportError as exc:
        raise RuntimeError(f"缺少 dashscope 依赖，请执行 pip install dashscope（{exc}）") from exc

    key = _resolve_api_key(api_key)
    audio_path = Path(audio_path)
    if not audio_path.is_file():
        raise RuntimeError(f"音频文件不存在：{audio_path}")

    from .audio import probe_duration

    try:
        total_duration = float(probe_duration(audio_path))
    except Exception:
        total_duration = 0.0

    file_url, cos_key = _public_audio_url(audio_path)
    print("[asr-ali] 音频已上传 COS，提交 DashScope 转写…")

    def _cleanup_cos() -> None:
        try:
            from ..cos_upload import delete_from_cos

            delete_from_cos(cos_key)
        except Exception as exc:
            print(f"[asr-ali] COS 临时音频清理失败（不影响主流程）: {exc}")

    try:
        task = None
        used_model = ASR_MODEL
        last_submit_err = None
        preferred = str(model or "").strip()
        chain = list(ASR_MODELS)
        if preferred:
            chain = [preferred] + [item for item in ASR_MODELS if item != preferred]
        for model in chain:
            try:
                task = Transcription.async_call(
                    model=model,
                    file_urls=[file_url],
                    language_hints=list(language_hints or ["zh"]),
                    api_key=key,
                )
            except Exception as exc:
                last_submit_err = exc
                _log.warning(f"提交 {model} 失败，尝试下一档：{exc}")
                continue
            status_code = getattr(task, "status_code", HTTPStatus.OK)
            if status_code not in (HTTPStatus.OK, 200, None):
                msg = getattr(task, "message", "") or getattr(task, "code", "") or status_code
                last_submit_err = RuntimeError(str(msg))
                _log.warning(f"提交 {model} 返回 {msg}，尝试下一档")
                continue
            task_id = _output_get(getattr(task, "output", None), "task_id")
            if not task_id:
                last_submit_err = RuntimeError("未返回 task_id")
                continue
            used_model = model
            break
        else:
            raise RuntimeError(f"阿里 ASR 提交转写任务失败：{last_submit_err or '未知错误'}")

        status_code = getattr(task, "status_code", HTTPStatus.OK)
        if status_code not in (HTTPStatus.OK, 200, None):
            msg = getattr(task, "message", "") or getattr(task, "code", "") or status_code
            raise RuntimeError(f"阿里 ASR 提交转写任务失败：{msg}")

        task_id = _output_get(getattr(task, "output", None), "task_id")
        if not task_id:
            raise RuntimeError("阿里 ASR 提交转写任务失败：未返回 task_id")

        _log.info(f"转写任务已提交 model={used_model} task_id={task_id}")
        if progress_callback is not None:
            try:
                progress_callback(-1, total_duration, 0.0)
            except Exception:
                pass

        deadline = time.time() + _POLL_TIMEOUT
        status = ""
        last_output = None
        first_poll = True
        while time.time() < deadline:
            if not first_poll:
                time.sleep(_POLL_INTERVAL)
            first_poll = False
            try:
                resp = Transcription.fetch(task=task_id, api_key=key)
            except Exception as exc:
                _log.warning(f"轮询转写状态失败，重试：{exc}")
                continue
            if getattr(resp, "status_code", HTTPStatus.OK) != HTTPStatus.OK:
                _log.warning(f"轮询返回非 200（{getattr(resp, 'status_code', '?')}），继续等待")
                continue
            last_output = resp.output
            status = str(_output_get(last_output, "task_status") or "").upper()
            if progress_callback is not None:
                try:
                    progress_callback(-1, total_duration, 0.0)
                except Exception:
                    pass
            if status in (_SUCCEEDED, _FAILED):
                break
        else:
            raise RuntimeError(f"阿里 ASR 转写超时（>{int(_POLL_TIMEOUT / 60)}分钟），task_id={task_id}")

        if status == _FAILED or last_output is None:
            message = str(_output_get(last_output, "message") or "")
            raise RuntimeError(f"阿里 ASR 转写失败（task_id={task_id}）: {message or '未知错误'}")

        results = _output_get(last_output, "results")
        if not results:
            raise RuntimeError(f"阿里 ASR 转写成功但无结果（task_id={task_id}）")
        first = results[0] if isinstance(results, list) else results
        transcription_url = str(_output_get(first, "transcription_url") or "")
        subtask = str(_output_get(first, "subtask_status") or "").upper()
        if subtask and subtask != _SUCCEEDED:
            raise RuntimeError(f"阿里 ASR 子任务失败：{subtask}（task_id={task_id}）")
        if not transcription_url:
            raise RuntimeError(f"阿里 ASR 未返回 transcription_url（task_id={task_id}）")

        print("[asr-ali] 转写完成，下载结果…")
        result_json = _download_result_json(transcription_url)
        cues = _parse_sentences(result_json)
        if not cues:
            raise RuntimeError("阿里 ASR 未识别到任何语音（视频可能没有人声）")
        if progress_callback is not None:
            try:
                progress_callback(len(cues), total_duration, total_duration)
            except Exception:
                pass
        if save_to:
            save_srt(save_to, cues)
            save_confidence_sidecar(save_to, cues)
        _log.info(f"识别结束：共 {len(cues)} 句")
        return cues
    finally:
        _cleanup_cos()
