from __future__ import annotations

import json
import math
import os
import threading
from pathlib import Path
from typing import Any


from .paths import app_dir

APP_ROOT = app_dir()
DATA_DIR = APP_ROOT / "data"
DOWNLOAD_DIR = APP_ROOT / "downloads"
CONFIG_PATH = DATA_DIR / "config.json"

TASK_HISTORY_LIMIT = 500
_config_lock = threading.RLock()

# 余额（人民币元）上限与单次充值上限：防止误填/脏数据把账面撑爆
MAX_CREDITS_RMB = 1000000.0
MAX_CREDIT_CHARGE_RMB = 100000.0

# 密钥字段与来源环境变量的映射：save_config 用它识别"值来自 env 而非用户输入"
_ENV_KEY_OF = {
    "goodline_api_key": "GOODLINE_API_KEY",
    "deepseek_api_key": "DEEPSEEK_API_KEY",
    "dashscope_api_key": "DASHSCOPE_API_KEY",
    "azure_speech_key": "AZURE_SPEECH_KEY",
    "azure_speech_region": "AZURE_SPEECH_REGION",
}


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)


def resolve_download_dir(value: str | None = None) -> Path:
    """解析下载目录；相对路径基于程序目录，项目整体移动后仍可用。"""
    if value is None:
        value = _read_disk().get("download_dir")
    raw = str(value or "").strip()
    if not raw or raw == ".":
        # 缺省/历史值 "." 统一回退到 downloads 目录，避免成品散落在程序根目录
        return DOWNLOAD_DIR
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = APP_ROOT / path
    return path


def _default_config() -> dict[str, Any]:
    return {
        "download_dir": "downloads",
        "erase_original_subtitle": True,
        "subtitle_pos_y": 0.2,
        "douyin_wipe": True,
        "goodline_api_key": "",
        "wipe_provider": "auto",
        "dub_source_lang": "zh",
        "dub_target_lang": "vi",
        "dub_add_subtitle": True,
        "deepseek_api_key": "",
        "dashscope_api_key": "",
        "azure_speech_key": "",
        "azure_speech_region": "",
        "local_dub_voice_gender": "auto",
        "azure_voice_pack": "auto",
        "azure_voice": "auto",
        "cos_secret_id": "",
        "cos_secret_key": "",
        "cos_bucket": "",
        "cos_region": "",
        "client_mode": False,
        "operator_pin_hash": "",
        "credits_rmb": 0.0,
        "dub_mode": "auto",
        "billing_rates": {},
    }


def _read_disk() -> dict[str, Any]:
    ensure_dirs()
    data = _default_config()
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except json.JSONDecodeError:
            # 配置损坏：备份原文件再回默认，避免下次保存覆盖丢全部设置
            try:
                import time

                backup = CONFIG_PATH.with_name(f"config.json.corrupt.{int(time.time())}.bak")
                CONFIG_PATH.replace(backup)
            except OSError:
                pass
        except OSError:
            pass
    return data


def _apply_env(data: dict[str, Any]) -> dict[str, Any]:
    env_goodline = (
        os.environ.get("GOODLINE_API_KEY")
        or os.environ.get("GOLDEN_API_KEY")
        or os.environ.get("SIMPLEMOKEY_API_KEY")
        or ""
    ).strip()
    if env_goodline and not str(data.get("goodline_api_key") or "").strip():
        data["goodline_api_key"] = env_goodline
    env_deepseek = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if env_deepseek and not str(data.get("deepseek_api_key") or "").strip():
        data["deepseek_api_key"] = env_deepseek
    env_dashscope = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if env_dashscope and not str(data.get("dashscope_api_key") or "").strip():
        data["dashscope_api_key"] = env_dashscope
    env_azure_key = os.environ.get("AZURE_SPEECH_KEY", "").strip()
    if env_azure_key and not str(data.get("azure_speech_key") or "").strip():
        data["azure_speech_key"] = env_azure_key
    env_azure_region = os.environ.get("AZURE_SPEECH_REGION", "").strip()
    if env_azure_region and not str(data.get("azure_speech_region") or "").strip():
        data["azure_speech_region"] = env_azure_region
    return data


def load_config() -> dict[str, Any]:
    with _config_lock:
        return _apply_env(_read_disk())


def save_config(config: dict[str, Any], persist_fields: set[str] | None = None) -> None:
    """Persist config.

    persist_fields: 本次请求明确要写入磁盘的密钥字段。load_config 会把环境变量
    合并进返回值；若用户并未改这些字段，落盘前仍以磁盘值为准，避免 env 密钥被
    静默写进 config.json。用户刚在设置页提交的字段必须列入 persist_fields，
    否则会被误判成环境注入并还原成旧值。
    """
    keep_secrets = {str(name) for name in (persist_fields or set())}
    with _config_lock:
        payload = dict(config)
        disk = _read_disk()
        for field in (
            "goodline_api_key",
            "deepseek_api_key",
            "dashscope_api_key",
            "azure_speech_key",
            "azure_speech_region",
        ):
            if field in keep_secrets:
                continue
            payload_key = str(payload.get(field) or "").strip()
            disk_key = str(disk.get(field) or "").strip()
            if payload_key and payload_key != disk_key:
                env_value = str(
                    os.environ.get(_ENV_KEY_OF.get(field, "")) or ""
                ).strip()
                if payload_key == env_value:
                    payload[field] = disk_key
        raw_dir = str(payload.get("download_dir") or "").strip()
        if raw_dir:
            try:
                resolved = Path(raw_dir).expanduser()
                if not resolved.is_absolute():
                    # 与 resolve_download_dir 保持一致：相对路径基于程序目录而非 CWD
                    resolved = (APP_ROOT / resolved).resolve()
                else:
                    resolved = resolved.resolve()
                if resolved.is_relative_to(APP_ROOT):
                    payload["download_dir"] = str(resolved.relative_to(APP_ROOT))
                else:
                    payload["download_dir"] = str(resolved)
            except OSError:
                payload["download_dir"] = raw_dir
        _write_disk(payload)
        return _apply_env(dict(payload))


def _to_cents(value: Any) -> int:
    """把「元」换算成整数「分」；脏数据（nan/inf/字符串等）按 0 处理。"""
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(amount):
        return 0
    return int(round(amount * 100))


def adjust_credits_rmb(delta: float) -> float:
    """在配置锁内原子增减余额（元）。

    账面一律换算成整数「分」再运算：余额数量级一大，float 的 ulp 就超过 0.0001，
    round(left, 4) 会失效并静默吞掉小额扣费，整数运算可彻底消除这种累加漂移。
    """
    step = float(delta)
    if not math.isfinite(step):
        raise ValueError("金额不是有效数字")
    # 扣费向上取整到分：单条成本可以很小（1 秒去水印约 ¥0.0025），四舍五入会把成本抹成 0
    step_cents = -math.ceil(abs(step) * 100) if step < 0 else int(round(step * 100))
    with _config_lock:
        data = _read_disk()
        cents = _to_cents(data.get("credits_rmb")) + step_cents
        cents = max(0, min(cents, _to_cents(MAX_CREDITS_RMB)))
        data["credits_rmb"] = cents / 100.0
        _write_disk(data)
        return data["credits_rmb"]


def _write_disk(payload: dict[str, Any]) -> None:
    """原子写入配置文件，避免写入中断留下截断的 JSON。"""
    ensure_dirs()
    # 已下线通道残留字段：写入时直接丢弃（只保留去水印+本地配音所需）
    for legacy in (
        "api_key",
        "tasks",
        "source_lang",
        "target_lang",
        "add_subtitle",
        "auto_dub",
        "remove_logo",
        "remove_background_audio",
        "lip_sync",
        "poll_interval_seconds",
        "dub_engine",
        "dub_lip_sync",
        "dub_remove_background_audio",
        "dub_remove_logo",
        "dub_auto_download",
        "wuhen_api_key",
        "tts_ref_wav",
        "wipe_watermark",
        # 注意：goodline_key_cleared 是 wipe_env 的显式清空标记，必须持久化，
        # 否则清空密钥后 .env 里的旧值会回填，导致“清不掉”。不要加回此处。
        # 旧 ASR/TTS 引擎残留字段（新线路：阿里 ASR + DeepSeek + Azure TTS）
        "local_dub_whisper_model",
        "local_dub_models_dir",
        "local_dub_tts_provider",
        "local_dub_tts_voice",
    ):
        payload.pop(legacy, None)
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CONFIG_PATH)


def upsert_task(config: dict[str, Any] | None, record: dict[str, Any]) -> dict[str, Any]:
    """已下线（云端任务历史）：保留空实现兼容旧调用。"""
    with _config_lock:
        fresh = _apply_env(_read_disk())
        fresh.pop("tasks", None)
        fresh.pop("api_key", None)
        return fresh


def remove_task(task_id: int | str) -> bool:
    """已下线（云端任务历史）：始终返回 False。"""
    return False


def clear_tasks() -> int:
    """已下线（云端任务历史）：返回 0。"""
    return 0
