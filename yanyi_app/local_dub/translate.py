"""用 DeepSeek 翻译字幕（一行对一行，保留时间轴）。"""
from __future__ import annotations

import os
import re
import threading
from typing import List

from openai import OpenAI

from .logger import get_logger
from .srt_utils import Cue

_log = get_logger("translate")
_usage_local = threading.local()


def _client(api_key: str | None = None) -> OpenAI:
    api_key = (api_key or "").strip() or os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("请先在设置里填写 DeepSeek API Key（本地配音翻译用）")
    _log.info(f"创建 DeepSeek 客户端, key_len={len(api_key)} 已配置")
    return OpenAI(api_key=api_key, base_url="https://api.deepseek.com")


def _chunks(items: List[str], n: int) -> List[List[str]]:
    return [items[i : i + n] for i in range(0, len(items), n)]


def _parse_numbered(reply: str, expected: int) -> List[str]:
    """从 LLM 回复里抽取『1. xxx』『2. xxx』... 共 expected 行。"""
    lines = [ln for ln in reply.splitlines() if ln.strip()]
    out: List[str] = []
    for ln in lines:
        m = re.match(r"\s*(\d+)[\.\)、:：]\s*(.+)$", ln)
        if m:
            idx = int(m.group(1))
            if 1 <= idx <= expected:
                text = m.group(2).strip()
                # 安全赋值：确保列表长度足够再写入指定位置，避免 IndexError
                pos = idx - 1
                if pos >= len(out):
                    out.extend([""] * (pos - len(out) + 1))
                out[pos] = text
    # 如果没能匹配到编号（模型把编号省了），按行对应
    if not out:
        out = [ln.strip() for ln in lines]
    # 截/补齐长度
    if len(out) < expected:
        out.extend([""] * (expected - len(out)))
    return out[:expected]


def translate_texts(
    texts: List[str],
    *,
    model: str = "deepseek-chat",
    target_language: str = "Indonesian",
    style_prompt: str = "",
    batch_size: int = 30,
    durations: List[float] | None = None,
    lang_code: str = "id",
    api_key: str | None = None,
    glossary: List[tuple] | None = None,
) -> List[str]:
    if not texts:
        return []
    acc = {"prompt_tokens": 0, "completion_tokens": 0}
    _usage_local.data = acc

    from .languages import CHARS_PER_SEC

    results: List[str] = [""] * len(texts)

    client = _client(api_key)

    system = style_prompt or (
        f"You are a professional subtitle translator. "
        f"Translate each line into {target_language}, keep one-to-one line mapping, "
        f"no extra explanation."
    )

    # 语速系数 (字符/秒), 用于约束译文长度
    cps = CHARS_PER_SEC.get(lang_code, 13.0)

    new_results: List[str] = []
    for batch_idx, batch in enumerate(_chunks(texts, batch_size)):
        # 计算本批每句的字符上限 (按时长反推)
        char_limits: List[int] = []
        for i in range(len(batch)):
            global_i = batch_idx * batch_size + i
            if durations and global_i < len(durations):
                d = max(durations[global_i], 0.5)
            else:
                d = 3.0  # 无时长信息时按 3 秒估算
            # 安全系数 0.9 留余量, 避免配音溢出
            char_limits.append(max(8, int(d * cps * 0.9)))

        numbered = "\n".join(
            f"{i + 1}. {t}" for i, t in enumerate(batch)
        )
        # 每行的字符上限提示
        limit_hints = ", ".join(
            f"第{i+1}行≤{char_limits[i]}字" for i in range(len(batch))
        )
        user = (
            f"下面是 {len(batch)} 行中文字幕，请**严格逐行**翻译成 {target_language}。\n"
            f"规则：\n"
            f"- 输入有几行，输出就必须有几行，数量必须完全一致\n"
            f"- 每行独立翻译，即使上下文语义相关也不要合并\n"
            f"- 即使某一行语义不完整，也要单独翻译那一行的内容\n"
            f"- 译文必须全部使用{target_language}，允许使用印尼通用的国际词（OK/App/TV/USB/WiFi等），"
            f"但产品名保留原文（中文拼音或英文原名）\n"
            f"- 不可改变中文原意，必须完整传达原文的意思和情绪\n"
            f"- 符合当地口语化表述，用当地人日常说话的方式\n"
            f"- 格式：每行只输出『编号. 译文』\n"
            f"- 重要：为让配音能自然说完，每行译文字符数需控制在以下范围内"
            f"（含空格和标点）：{limit_hints}\n"
            f"  若原文意思用精简表达即可传达，请优先用更短的译法，"
            f"但不可丢失原意。\n"
            f"{glossary_prompt(glossary, batch)}\n"
            f"{numbered}"
        )
        _log.info(f"[批次 {batch_idx+1}] 调用 API: model={model}, 输入 {len(batch)} 行")
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=0.3,
                stream=False,
            )
        except Exception as e:
            _log.error(f"[批次 {batch_idx+1}] API 调用失败: {type(e).__name__}: {e}")
            raise
        try:
            usage = getattr(resp, "usage", None)
            if usage is not None:
                acc = getattr(_usage_local, "data", None)
                if not isinstance(acc, dict):
                    acc = {"prompt_tokens": 0, "completion_tokens": 0}
                    _usage_local.data = acc
                acc["prompt_tokens"] += int(getattr(usage, "prompt_tokens", 0) or 0)
                acc["completion_tokens"] += int(getattr(usage, "completion_tokens", 0) or 0)
        except Exception:
            pass
        reply = resp.choices[0].message.content or ""
        _log.info(
            f"[批次 {batch_idx+1}] API 返回: {len(reply)} 字符, "
            f"finish_reason={resp.choices[0].finish_reason}, "
            f"reply前200字: {reply[:200]!r}"
        )
        if not reply.strip():
            _log.warning(f"[批次 {batch_idx+1}] API 返回空回复!")
        parsed = _parse_numbered(reply, len(batch))
        empty_parsed = sum(1 for p in parsed if not p.strip())
        if empty_parsed:
            _log.warning(
                f"[批次 {batch_idx+1}] 解析后有 {empty_parsed}/{len(parsed)} 行为空"
            )
        new_results.extend(parsed)

    # 写回结果
    for k in range(len(new_results)):
        results[k] = new_results[k] if k < len(new_results) else ""
    total_empty = sum(1 for r in results if not r.strip())
    _log.info(
        f"翻译结束: 输入 {len(texts)} 行, 输出 {len(results)} 行, "
        f"空译文 {total_empty} 行"
    )
    return results


def glossary_prompt(glossary: List[tuple] | None, batch: List[str] | None = None) -> str:
    """1.4.0：把术语表注入翻译提示词。只列出本批原文里出现过的词条，避免提示词过长。

    glossary: [(中文, 译文), ...]；batch 为空时列出全部词条。
    """
    pairs: List[tuple] = []
    for item in glossary or []:
        try:
            zh, tgt = str(item[0] or "").strip(), str(item[1] or "").strip()
        except (TypeError, IndexError):
            continue
        if not zh or not tgt:
            continue
        if batch is not None and not any(zh in (line or "") for line in batch):
            continue
        pairs.append((zh, tgt))
    if not pairs:
        return ""
    lines = "\n".join(f"  {zh} → {tgt}" for zh, tgt in pairs)
    return (
        "- 术语表（强制）：原文出现左侧词语时，译文必须原样使用右侧译法，不得改写、音译或省略：\n"
        f"{lines}\n"
    )


def translate_cues(
    cues: List[Cue],
    *,
    model: str = "deepseek-chat",
    target_language: str = "Indonesian",
    style_prompt: str = "",
    lang_code: str = "id",
    existing_texts: List[str] | None = None,
    api_key: str | None = None,
    glossary: List[tuple] | None = None,
) -> List[Cue]:
    """翻译 cue 列表。

    existing_texts: 可选, 已有的译文列表 (与 cues 等长)。
        若某句的 existing_texts[i] 非空, 跳过翻译直接保留, 避免覆盖手动修改的译文。
    """
    # 把每句 cue 的时长传给翻译, 用于约束译文长度
    durations = [c.duration for c in cues]

    if existing_texts:
        # 截断或补齐 existing_texts 到和 cues 等长
        if len(existing_texts) > len(cues):
            existing_texts = existing_texts[:len(cues)]
        elif len(existing_texts) < len(cues):
            existing_texts = list(existing_texts) + [""] * (len(cues) - len(existing_texts))

    if existing_texts and len(existing_texts) == len(cues):
        # 分离: 需要翻译的 vs 已有译文保留的
        to_translate_idx: List[int] = []
        to_translate_texts: List[str] = []
        to_translate_durations: List[float] = []
        results = list(existing_texts)  # 先用已有译文填充
        for i, c in enumerate(cues):
            if not (existing_texts[i] or "").strip():
                to_translate_idx.append(i)
                to_translate_texts.append(c.text)
                to_translate_durations.append(durations[i])
        if not to_translate_texts:
            return [Cue(index=i + 1, start=c.start, end=c.end,
                        text=results[i] or "") for i, c in enumerate(cues)]
        # 只翻译空译文的部分
        translated = translate_texts(
            to_translate_texts,
            model=model,
            target_language=target_language,
            style_prompt=style_prompt,
            durations=to_translate_durations,
            lang_code=lang_code,
            api_key=api_key,
            glossary=glossary,
        )
        for k, idx in enumerate(to_translate_idx):
            results[idx] = translated[k] if k < len(translated) else ""
    else:
        translated = translate_texts(
            [c.text for c in cues],
            model=model,
            target_language=target_language,
            style_prompt=style_prompt,
            durations=durations,
            lang_code=lang_code,
            api_key=api_key,
            glossary=glossary,
        )
        results = translated

    out: List[Cue] = []
    for i, c in enumerate(cues):
        out.append(
            Cue(
                index=i + 1,
                start=c.start,
                end=c.end,
                text=results[i] if i < len(results) else "",
            )
        )
    return out


def reset_translate_usage() -> None:
    _usage_local.data = {"prompt_tokens": 0, "completion_tokens": 0}


def get_translate_usage() -> dict:
    usage = getattr(_usage_local, "data", None) or {}
    return {
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
    }
