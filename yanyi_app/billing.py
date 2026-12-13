"""上游成本估算（人民币）。单价可在运营设置里改。"""
from __future__ import annotations

from typing import Any


# 默认牌价（可被 config.billing_rates 覆盖），方便运营按实际账单微调
DEFAULT_RATES = {
    # 阿里百炼录音文件识别（qwen-audio / fun-asr）：按音频时长
    "asr_rmb_per_minute": 0.048,
    # DeepSeek Chat：按百万 tokens
    "deepseek_in_rmb_per_mtok": 2.0,
    "deepseek_out_rmb_per_mtok": 8.0,
    # Azure Neural TTS：按字符（含标点空格），16 USD/百万字符 ≈ 0.000115 元/字（汇率 7.2）
    "azure_rmb_per_kchar": 0.115,
    # 去水印：按视频分钟（Goodline 按秒扣额度，这里只做金额展示）
    "wipe_rmb_per_minute": 0.15,
}


def rates_from_config(config: dict[str, Any] | None) -> dict[str, float]:
    out = dict(DEFAULT_RATES)
    raw = (config or {}).get("billing_rates") or {}
    if isinstance(raw, dict):
        for key, default in DEFAULT_RATES.items():
            try:
                if raw.get(key) is not None:
                    out[key] = float(raw[key])
            except (TypeError, ValueError):
                out[key] = default
    return out


def estimate_dub_cost(
    *,
    asr_seconds: float = 0.0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    tts_chars: int = 0,
    wipe_seconds: float = 0.0,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    r = rates_from_config(config)
    asr_rmb = max(0.0, float(asr_seconds)) / 60.0 * r["asr_rmb_per_minute"]
    tr_rmb = (
        max(0, int(prompt_tokens)) / 1_000_000.0 * r["deepseek_in_rmb_per_mtok"]
        + max(0, int(completion_tokens)) / 1_000_000.0 * r["deepseek_out_rmb_per_mtok"]
    )
    tts_rmb = max(0, int(tts_chars)) / 1000.0 * r["azure_rmb_per_kchar"]
    wipe_rmb = max(0.0, float(wipe_seconds)) / 60.0 * r["wipe_rmb_per_minute"]
    total = asr_rmb + tr_rmb + tts_rmb + wipe_rmb
    return {
        "asr_seconds": round(float(asr_seconds), 2),
        "asr_rmb": round(asr_rmb, 4),
        "prompt_tokens": int(prompt_tokens),
        "completion_tokens": int(completion_tokens),
        "translate_rmb": round(tr_rmb, 4),
        "tts_chars": int(tts_chars),
        "tts_rmb": round(tts_rmb, 4),
        "wipe_seconds": round(float(wipe_seconds), 2),
        "wipe_rmb": round(wipe_rmb, 4),
        "total_rmb": round(total, 4),
        "total_text": f"¥{total:.2f}",
    }


def format_rmb(value: float) -> str:
    return f"¥{float(value or 0):.2f}"
