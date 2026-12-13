"""1.4.0 自动化批量译制流水线（PRD 第 13 节 MVP）。

配方 → 投入 → 预检 → 擦除/识别各一次、按语言扇出翻译配音 → 自动质检 → 分流导出 → 完成通知。

设计要点：
- 复用 jobs.JobManager 的队列、持久化、重试、恢复、取消，不另起一套执行器。
  流水线只负责「何时把哪一步放进队列」，以及读取任务结果做质检和导出。
- 推进靠 reconcile()：任务结束时 JobManager 回调 kick()，另有 2 秒一次的兜底轮询；
  重启后从 data/pipeline_batches.json 读回批次，按任务的真实状态继续推进。
- 计费沿用现有规则（不改）：画面清理按清理后成片时长扣、每条语言配音成功后按本条用量扣。
  流水线只读 billing.estimate_dub_cost 做预估和预算判断。
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .config import DATA_DIR, ensure_dirs, load_config, resolve_download_dir
from .errors import SDKError
from .service import VIDEO_SUFFIXES

RECIPES_PATH = DATA_DIR / "pipeline_recipes.json"
BATCHES_PATH = DATA_DIR / "pipeline_batches.json"
PIPELINE_DIR = DATA_DIR / "pipeline"

# ---------------------------------------------------------------- 常量与阈值

SUPPORTED_LANGS = ("id", "ms", "th", "vi")
LANG_NAMES = {"id": "印尼语", "ms": "马来语", "th": "泰语", "vi": "越南语"}
DEFAULT_SITES = {"id": "印尼站", "ms": "马来站", "th": "泰国站", "vi": "越南站"}
DEFAULT_NAMING = "{商品}_{站点}_{语言}"
NAMING_FIELDS = ("商品", "站点", "语言", "语言名", "序号", "日期", "批次")
MAX_LINKS = 20  # 与 extract_pool.start_extract_batch 一致
MAX_ITEMS = 60
# Goodline 去字幕上限 600 秒（goodline_wipe.py）；切片时留 10 秒余量避免关键帧对齐后超限
MAX_WIPE_SECONDS = 600
SPLIT_SECONDS = 590
AUTO_RETRY_LIMIT = 2

# 自动质检阈值：集中在这一处，未经真实视频标定（PRD 13.11）
QC_THRESHOLDS: dict[str, Any] = {
    # 每句实际语速倍率 = TTS 语速 × 对齐整体 atempo × 合成兜底 atempo
    "max_speedup": 1.3,
    # 画面被放慢的比例（合成 video_setpts - 1）
    "max_video_stretch": 0.20,
    # 句级识别置信度下限；上游不返回置信度时该项跳过（会在结果里注明）
    "min_asr_confidence": 0.6,
    "flag_cjk_residual": True,
    "flag_glossary_miss": True,
    "flag_empty_line": True,
}

QC_RULE_LABELS = {
    "speedup": "配音加速过快",
    "stretch": "画面拉长过多",
    "cjk": "译文残留中文",
    "glossary": "术语未使用",
    "asr_conf": "识别置信度低",
    "empty": "空句",
}

RETRYABLE_PATTERNS = (
    "超时", "timeout", "timed out", "网络", "network", "connection", "连接", "ssl",
    "temporarily", "temporary", "429", "502", "503", "504", "rate limit", "限流",
    "reset by peer", "remote end closed", "eof occurred",
)
CREDIT_PATTERNS = ("余额不足",)
RESTART_WIPE_PATTERNS = ("软件重启后任务已停止",)

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_BAD_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

_store_lock = threading.RLock()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- JSON 存储（同 config/ready_assets：原子写、坏文件先备份）


def _backup_corrupt(path: Path) -> None:
    try:
        if path.is_file():
            shutil.copy2(path, path.with_name(f"{path.name}.corrupt.{int(time.time())}.bak"))
    except OSError:
        pass


def _read_list(path: Path) -> list[dict[str, Any]]:
    ensure_dirs()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        _backup_corrupt(path)
        return []
    if not isinstance(data, list):
        _backup_corrupt(path)
        return []
    return [row for row in data if isinstance(row, dict) and row.get("id")]


def _write_list(path: Path, rows: list[dict[str, Any]]) -> None:
    ensure_dirs()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------- 命名规则


def validate_naming(rule: str) -> str:
    text = str(rule or "").strip() or DEFAULT_NAMING
    fields = re.findall(r"\{([^{}]*)\}", text)
    unknown = [f for f in fields if f not in NAMING_FIELDS]
    if unknown:
        raise SDKError(f"命名规则里有不认识的字段：{'、'.join('{' + f + '}' for f in unknown)}。可用：{'、'.join('{' + f + '}' for f in NAMING_FIELDS)}")
    if "{商品}" not in text and "{序号}" not in text:
        raise SDKError("命名规则至少要包含 {商品} 或 {序号}，否则同一站点的成片会重名")
    if len(text) > 120:
        raise SDKError("命名规则太长（最多 120 个字符）")
    return text


def sanitize_filename(name: str, fallback: str = "video") -> str:
    text = _BAD_FILENAME_RE.sub("_", str(name or ""))
    text = re.sub(r"\s+", " ", text).strip(" ._")
    text = re.sub(r"_{2,}", "_", text)
    return (text or fallback)[:120]


def render_export_name(rule: str, ctx: dict[str, Any]) -> str:
    """按命名规则生成文件名（不含扩展名）。未知字段原样保留不会发生（validate_naming 已挡住）。"""
    text = str(rule or DEFAULT_NAMING)

    def sub(match: re.Match) -> str:
        key = match.group(1)
        value = ctx.get(key)
        return sanitize_filename(str(value), fallback="") if value not in (None, "") else ""

    out = re.sub(r"\{([^{}]*)\}", sub, text)
    return sanitize_filename(out)


# ---------------------------------------------------------------- 配方


def _clean_glossary(raw: Any) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if isinstance(raw, str):
        # 文本格式：每行「中文 = 印尼语 | 马来语 | 泰语 | 越南语」不支持，界面以表格提交；这里只兜底「中文=译文」
        raw = [dict(zip(("zh", "all"), [p.strip() for p in line.split("=", 1)])) for line in raw.splitlines() if "=" in line]
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        zh = str(item.get("zh") or "").strip()
        if not zh:
            continue
        row = {"zh": zh[:60]}
        for code in SUPPORTED_LANGS:
            value = str(item.get(code) or item.get("all") or "").strip()
            if value:
                row[code] = value[:80]
        rows.append(row)
    return rows[:200]


def glossary_pairs(recipe: dict[str, Any], lang: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for row in recipe.get("glossary") or []:
        zh = str(row.get("zh") or "").strip()
        tgt = str(row.get(lang) or "").strip()
        if zh and tgt:
            out.append((zh, tgt))
    return out


def normalize_recipe(data: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    base = dict(existing or {})
    name = str(data.get("name", base.get("name")) or "").strip()
    if not name:
        raise SDKError("请给配方起个名字")
    raw_langs = data.get("languages", base.get("languages")) or []
    langs: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw_langs:
        if isinstance(item, str):
            item = {"code": item}
        if not isinstance(item, dict):
            continue
        code = str(item.get("code") or "").strip().lower()
        if code not in SUPPORTED_LANGS or code in seen:
            continue
        seen.add(code)
        gender = str(item.get("voice_gender") or "auto").strip().lower()
        if gender not in {"auto", "female", "male"}:
            gender = "auto"
        langs.append(
            {
                "code": code,
                "voice": str(item.get("voice") or "auto").strip() or "auto",
                "voice_gender": gender,
                "site": sanitize_filename(str(item.get("site") or DEFAULT_SITES[code]), fallback=DEFAULT_SITES[code])[:40],
            }
        )
    if not langs:
        raise SDKError("配方至少要选一种目标语言（印尼语 / 马来语 / 泰语 / 越南语）")
    try:
        budget = float(data.get("budget_rmb", base.get("budget_rmb", 0)) or 0)
    except (TypeError, ValueError):
        raise SDKError("单批预算请输入数字（元）") from None
    if not math.isfinite(budget) or budget <= 0 or budget > 100000:
        raise SDKError("单批预算要在 0 到 100000 元之间")
    bgm = str(data.get("bgm", base.get("bgm")) or "drop").strip().lower()
    if bgm != "drop":
        # 现有合成（render.mux）只保留新配音轨，没有人声/背景音分离，「保留背景音乐」暂不可用
        raise SDKError("「保留原背景音乐」暂不支持【待补】：当前合成只输出新配音轨")
    wipe_raw = data.get("wipe", base.get("wipe")) or {}
    if not isinstance(wipe_raw, dict):
        wipe_raw = {"enabled": bool(wipe_raw)}
    wipe_mode = str(wipe_raw.get("mode") or "sel_area").strip().lower()
    if wipe_mode not in {"sel_area", "all_area"}:
        wipe_mode = "sel_area"
    region = wipe_raw.get("region") if isinstance(wipe_raw.get("region"), dict) else None
    try:
        pos_y = max(0.0, min(1.0, float(data.get("subtitle_pos_y", base.get("subtitle_pos_y", 0.2)))))
    except (TypeError, ValueError):
        pos_y = 0.2
    now = _now()
    return {
        "id": base.get("id") or uuid.uuid4().hex[:10],
        "name": name[:40],
        "languages": langs,
        "glossary": _clean_glossary(data.get("glossary", base.get("glossary"))),
        "bgm": "drop",
        "naming": validate_naming(str(data.get("naming", base.get("naming")) or DEFAULT_NAMING)),
        "budget_rmb": round(budget, 2),
        "wipe": {"enabled": bool(wipe_raw.get("enabled", True)), "mode": wipe_mode, "region": region},
        "add_subtitle": bool(data.get("add_subtitle", base.get("add_subtitle", True))),
        "subtitle_pos_y": round(pos_y, 3),
        "created_at": base.get("created_at") or now,
        "updated_at": now,
    }


def list_recipes() -> list[dict[str, Any]]:
    with _store_lock:
        rows = _read_list(RECIPES_PATH)
    rows.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
    return rows


def get_recipe(recipe_id: str) -> dict[str, Any] | None:
    rid = str(recipe_id or "").strip()
    return next((r for r in list_recipes() if r.get("id") == rid), None)


def save_recipe(data: dict[str, Any], recipe_id: str | None = None) -> dict[str, Any]:
    with _store_lock:
        rows = _read_list(RECIPES_PATH)
        existing = None
        if recipe_id:
            existing = next((r for r in rows if r.get("id") == recipe_id), None)
            if existing is None:
                raise SDKError("配方不存在，可能已被删除")
        recipe = normalize_recipe(data or {}, existing)
        name_clash = [r for r in rows if r.get("name") == recipe["name"] and r.get("id") != recipe["id"]]
        if name_clash:
            raise SDKError(f"已经有叫「{recipe['name']}」的配方了，换个名字")
        rows = [r for r in rows if r.get("id") != recipe["id"]]
        rows.insert(0, recipe)
        _write_list(RECIPES_PATH, rows[:100])
    return recipe


def delete_recipe(recipe_id: str) -> bool:
    with _store_lock:
        rows = _read_list(RECIPES_PATH)
        kept = [r for r in rows if r.get("id") != recipe_id]
        if len(kept) == len(rows):
            return False
        _write_list(RECIPES_PATH, kept)
    return True


# ---------------------------------------------------------------- 预检


def probe_media(path: str | Path) -> dict[str, Any]:
    """ffprobe 读时长、封装格式、是否有音视频流。失败抛 RuntimeError。"""
    from .audio_helpers import NO_WINDOW
    from .local_dub.audio import ensure_ffprobe

    proc = subprocess.run(
        [ensure_ffprobe(), "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=60,
        **NO_WINDOW,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "ffprobe 读取失败").strip()[-300:])
    info = json.loads(proc.stdout or "{}")
    streams = info.get("streams") or []
    fmt = info.get("format") or {}
    try:
        duration = float(fmt.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {
        "duration": duration,
        "format": str(fmt.get("format_name") or ""),
        "video_codec": str((video or {}).get("codec_name") or ""),
        "audio_codec": str((audio or {}).get("codec_name") or ""),
        "has_video": video is not None,
        "has_audio": audio is not None,
        "width": int((video or {}).get("width") or 0),
        "height": int((video or {}).get("height") or 0),
    }


# 预估口径（无转写时只能按时长推，属上限估算，未经真实账单标定）：
#  - 中文口播约 4.5 字/秒；DeepSeek 每 30 句一批，每批提示词约 700 tokens + 原文
#  - 配音字符按翻译提示词的长度上限（时长 × 每秒字数 × 0.9）计
_ZH_CHARS_PER_SEC = 4.5
_PROMPT_TOKENS_PER_BATCH = 700
_SENTENCE_SECONDS = 3.0


def estimate_language_usage(duration: float, lang: str) -> dict[str, int | float]:
    from .local_dub.languages import CHARS_PER_SEC

    dur = max(0.0, float(duration or 0))
    sentences = max(1, int(math.ceil(dur / _SENTENCE_SECONDS)))
    batches = max(1, int(math.ceil(sentences / 30)))
    zh_chars = dur * _ZH_CHARS_PER_SEC
    tts_chars = int(math.ceil(dur * CHARS_PER_SEC.get(lang, 13.0) * 0.9))
    return {
        "asr_seconds": round(dur, 2),
        "prompt_tokens": int(batches * _PROMPT_TOKENS_PER_BATCH + zh_chars * 1.2),
        "completion_tokens": int(tts_chars / 3.0) + sentences * 3,
        "tts_chars": tts_chars,
    }


def estimate_item_cost(duration: float, langs: list[str], *, wipe: bool, config: dict[str, Any] | None) -> dict[str, Any]:
    from .billing import estimate_dub_cost

    wipe_rmb = float(estimate_dub_cost(wipe_seconds=duration, config=config)["wipe_rmb"]) if wipe else 0.0
    per_lang: dict[str, float] = {}
    for code in langs:
        usage = estimate_language_usage(duration, code)
        # 与 jobs._run_local_dub 的扣费口径一致：每条语言任务都按本条 asr 时长 + token + 配音字符计
        per_lang[code] = float(estimate_dub_cost(config=config, **usage)["total_rmb"])
    total = wipe_rmb + sum(per_lang.values())
    return {"wipe_rmb": round(wipe_rmb, 4), "per_lang_rmb": {k: round(v, 4) for k, v in per_lang.items()}, "total_rmb": round(total, 4)}


def precheck(
    sources: list[dict[str, Any]],
    recipe: dict[str, Any],
    *,
    config: dict[str, Any] | None = None,
    probe: Callable[[str], dict[str, Any]] = probe_media,
    balance: float | None = None,
    client_mode: bool | None = None,
) -> dict[str, Any]:
    """逐条检查时长、格式、预估费用；整批检查预算与余额。

    sources: [{path, product?, decision?: "split"|"skip_wipe"|"remove"}]
    返回 ok=False 时不能开批：items[*].blocked 为未处理的拦截，batch_blocks 为整批拦截原因。
    """
    cfg = config if config is not None else load_config()
    if client_mode is None or balance is None:
        from .operator import client_mode as _client_mode, credits_rmb

        client_mode = _client_mode(cfg) if client_mode is None else client_mode
        balance = credits_rmb(cfg) if balance is None else balance
    langs = [l["code"] for l in recipe.get("languages") or []]
    wipe_on = bool((recipe.get("wipe") or {}).get("enabled", True))
    if not sources:
        raise SDKError("请先添加视频或粘贴链接")
    if len(sources) > MAX_ITEMS:
        raise SDKError(f"单批最多 {MAX_ITEMS} 条视频")
    items: list[dict[str, Any]] = []
    total = 0.0
    for index, src in enumerate(sources):
        path = Path(str(src.get("path") or ""))
        decision = str(src.get("decision") or "").strip().lower()
        product = sanitize_filename(str(src.get("product") or path.stem or f"视频{index + 1}"))[:60]
        row: dict[str, Any] = {
            "index": index,
            "path": str(path),
            "name": path.name,
            "product": product,
            "origin": str(src.get("origin") or "file"),
            "decision": decision,
            "duration": 0.0,
            "format": "",
            "blocked": "",
            "options": [],
            "warnings": [],
            "est": {"wipe_rmb": 0.0, "per_lang_rmb": {}, "total_rmb": 0.0},
            "parts": 1,
        }
        items.append(row)
        if decision == "remove":
            row["removed"] = True
            continue
        if not path.is_file():
            row["blocked"] = "文件不存在"
            row["options"] = ["remove"]
            continue
        if path.suffix.lower() not in VIDEO_SUFFIXES:
            row["blocked"] = f"不支持的格式 {path.suffix or '(无扩展名)'}（支持 {' '.join(sorted(VIDEO_SUFFIXES))}）"
            row["options"] = ["remove"]
            continue
        try:
            info = probe(str(path))
        except Exception as exc:
            row["blocked"] = f"读取视频失败：{str(exc)[:120]}"
            row["options"] = ["remove"]
            continue
        row["duration"] = round(float(info.get("duration") or 0), 2)
        row["format"] = "/".join(x for x in (info.get("format"), info.get("video_codec"), info.get("audio_codec")) if x)
        if not info.get("has_video", True):
            row["blocked"] = "没有画面轨"
            row["options"] = ["remove"]
            continue
        if not info.get("has_audio", True):
            row["blocked"] = "没有音轨，无法识别配音"
            row["options"] = ["remove"]
            continue
        if row["duration"] <= 0.5:
            row["blocked"] = "时长读取为 0，文件可能损坏"
            row["options"] = ["remove"]
            continue
        wipe_this = wipe_on and decision != "skip_wipe"
        if wipe_this and row["duration"] > MAX_WIPE_SECONDS:
            if decision == "split":
                row["parts"] = int(math.ceil(row["duration"] / SPLIT_SECONDS))
                row["warnings"].append(f"将切成 {row['parts']} 段（每段 ≤{SPLIT_SECONDS} 秒，按关键帧切，不重新编码）")
            else:
                row["blocked"] = f"时长 {int(row['duration'])} 秒，超过画面清理上限 {MAX_WIPE_SECONDS} 秒"
                row["options"] = ["split", "skip_wipe", "remove"]
                continue
        if decision == "skip_wipe" and wipe_on:
            row["warnings"].append("跳过画面清理：原画面字幕会保留")
        row["est"] = estimate_item_cost(row["duration"], langs, wipe=wipe_this, config=cfg)
        total += float(row["est"]["total_rmb"])
    budget = float(recipe.get("budget_rmb") or 0)
    batch_blocks: list[str] = []
    active = [r for r in items if not r.get("removed")]
    if not active:
        batch_blocks.append("没有可处理的视频")
    if total > budget + 1e-9:
        batch_blocks.append(f"预估 ¥{total:.2f} 超出单批预算 ¥{budget:.2f}")
    if client_mode and total > float(balance or 0) + 1e-9:
        batch_blocks.append(f"预估 ¥{total:.2f} 超出当前余额 ¥{float(balance or 0):.2f}")
    unresolved = [r for r in active if r.get("blocked")]
    return {
        "ok": not batch_blocks and not unresolved,
        "items": items,
        "languages": langs,
        "total_rmb": round(total, 4),
        "total_text": f"¥{total:.2f}",
        "budget_rmb": round(budget, 2),
        "balance_rmb": round(float(balance or 0), 2),
        "client_mode": bool(client_mode),
        "batch_blocks": batch_blocks,
        "unresolved": len(unresolved),
        "estimate_note": "预估按时长推算（识别时长、翻译 token、配音字符上限），以单价表计；与实际扣费会有偏差",
    }


def split_video(path: Path, out_dir: Path, seconds: int = SPLIT_SECONDS) -> list[Path]:
    """按时长切片（-c copy，按关键帧落点，不重新编码，不产生上游费用）。"""
    from .local_dub.audio import ensure_ffmpeg, run

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = sanitize_filename(path.stem)[:60]
    pattern = out_dir / f"{stem}_p%02d{path.suffix.lower() or '.mp4'}"
    run(
        [
            ensure_ffmpeg(), "-y", "-i", str(path), "-map", "0", "-c", "copy",
            "-f", "segment", "-segment_time", str(int(seconds)), "-reset_timestamps", "1",
            str(pattern),
        ],
        timeout=1800,
    )
    parts = sorted(out_dir.glob(f"{stem}_p[0-9][0-9]{path.suffix.lower() or '.mp4'}"))
    if not parts:
        raise SDKError(f"切片失败：{path.name}")
    return parts


# ---------------------------------------------------------------- 自动质检


def _f(value: Any, default: float = 1.0) -> float:
    try:
        out = float(value)
        return out if math.isfinite(out) else default
    except (TypeError, ValueError):
        return default


def run_qc(
    *,
    zh_texts: list[str],
    tgt_texts: list[str],
    rates: list[float] | None = None,
    global_atempo: float = 1.0,
    audio_tempo: float = 1.0,
    video_setpts: float = 1.0,
    confidences: list[float | None] | None = None,
    glossary: list[tuple[str, str]] | None = None,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """逐句质检。返回 {passed, flags:[{index(1 起，None=整条), rule, label, detail}], notes}。"""
    th = dict(QC_THRESHOLDS)
    th.update(thresholds or {})
    flags: list[dict[str, Any]] = []
    notes: list[str] = []

    def flag(index: int | None, rule: str, detail: str, value: Any = None) -> None:
        flags.append({"index": index, "rule": rule, "label": QC_RULE_LABELS[rule], "detail": detail, "value": value})

    n = max(len(zh_texts), len(tgt_texts))
    if len(zh_texts) != len(tgt_texts):
        notes.append(f"中文 {len(zh_texts)} 句、译文 {len(tgt_texts)} 句，行数不一致")
    g_tempo = _f(global_atempo) * _f(audio_tempo)
    if rates is None or len(rates) != len(tgt_texts):
        notes.append("缺少逐句语速记录，加速检查只按整体变速计")
    for i in range(n):
        zh = str(zh_texts[i] if i < len(zh_texts) else "").strip()
        tgt = str(tgt_texts[i] if i < len(tgt_texts) else "").strip()
        idx = i + 1
        if th.get("flag_empty_line", True) and (not zh or not tgt):
            flag(idx, "empty", "中文为空" if not zh else "译文为空")
        rate = _f(rates[i]) if rates is not None and i < len(rates) and len(rates) == len(tgt_texts) else 1.0
        speed = rate * g_tempo
        if speed > float(th["max_speedup"]) + 1e-6:
            flag(idx, "speedup", f"实际语速 {speed:.2f}×（上限 {float(th['max_speedup']):.2f}×）", round(speed, 3))
        if th.get("flag_cjk_residual", True) and tgt:
            residual = "".join(_CJK_RE.findall(tgt))
            if residual:
                flag(idx, "cjk", f"残留「{residual[:12]}」", residual[:12])
        if th.get("flag_glossary_miss", True) and glossary and zh:
            for term_zh, term_tgt in glossary:
                if term_zh and term_zh in zh and term_tgt.casefold() not in tgt.casefold():
                    flag(idx, "glossary", f"{term_zh} → {term_tgt}", term_zh)
        if confidences is not None and i < len(confidences) and confidences[i] is not None:
            conf = _f(confidences[i], 1.0)
            if conf < float(th["min_asr_confidence"]):
                flag(idx, "asr_conf", f"置信度 {conf:.2f}（下限 {float(th['min_asr_confidence']):.2f}）", round(conf, 3))
    if confidences is None:
        notes.append("识别服务未返回句级置信度，置信度检查已跳过")
    stretch = _f(video_setpts) - 1.0
    if stretch > float(th["max_video_stretch"]) + 1e-6:
        flag(None, "stretch", f"画面放慢 {stretch * 100:.0f}%（上限 {float(th['max_video_stretch']) * 100:.0f}%）", round(stretch, 3))
    sentence_flags = sorted({f["index"] for f in flags if f["index"]})
    return {
        "passed": not flags,
        "flags": flags,
        "flagged_sentences": sentence_flags,
        "first_index": sentence_flags[0] if sentence_flags else None,
        "notes": notes,
        "thresholds": th,
    }


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def qc_for_job(video_path: str, lang: str, glossary: list[tuple[str, str]], thresholds: dict[str, Any] | None = None) -> dict[str, Any]:
    """读取该条语言的工作目录产物，跑质检。"""
    from .local_dub.asr_dashscope import asr_confidence_path
    from .local_dub.editor import paths_for
    from .local_dub.pipeline import qc_align_path, qc_rates_path, qc_render_meta_path
    from .local_dub.srt_utils import load_srt

    paths = paths_for(video_path, DATA_DIR / "local_dub", lang)

    def texts(p: Path) -> list[str]:
        try:
            return [c.text or "" for c in load_srt(p.read_text(encoding="utf-8"))]
        except OSError:
            return []

    zh = texts(paths.zh_srt)
    tgt = texts(paths.tgt_srt)
    rates_meta = _read_json(qc_rates_path(paths)) or {}
    align_meta = _read_json(qc_align_path(paths)) or {}
    render_meta = _read_json(qc_render_meta_path(paths)) or {}
    conf_meta = _read_json(asr_confidence_path(paths.zh_srt))
    confidences = None
    if conf_meta and isinstance(conf_meta.get("confidence"), list) and len(conf_meta["confidence"]) == len(zh):
        confidences = conf_meta["confidence"]
    rates = rates_meta.get("rates") if isinstance(rates_meta.get("rates"), list) else None
    result = run_qc(
        zh_texts=zh,
        tgt_texts=tgt,
        rates=rates,
        global_atempo=_f(align_meta.get("global_atempo"), 1.0),
        audio_tempo=_f(render_meta.get("audio_tempo"), 1.0),
        video_setpts=_f(render_meta.get("video_setpts"), 1.0),
        confidences=confidences,
        glossary=glossary,
        thresholds=thresholds,
    )
    if not render_meta:
        result["notes"].append("未找到合成变速记录，画面拉长检查已跳过")
    if not zh or not tgt:
        result["notes"].append("未读到字幕文件")
    return result


# ---------------------------------------------------------------- 批次状态

VARIANT_TERMINAL = {"passed", "review", "failed"}
BOARD_COLUMNS = (
    ("pending", "待开始"),
    ("processing", "处理中"),
    ("review", "待复核"),
    ("passed", "已完成"),
    ("failed", "失败"),
)


def board_column(item: dict[str, Any], variant: dict[str, Any]) -> str:
    status = str(variant.get("status") or "pending")
    if status in {"review", "passed", "failed"}:
        return status
    if status == "processing":
        return "processing"
    item_status = str(item.get("status") or "pending")
    if item_status in {"wiping", "asr", "splitting"} and status == "pending":
        return "processing"
    return "pending"


def summarize(batch: dict[str, Any]) -> dict[str, Any]:
    counts = {key: 0 for key, _ in BOARD_COLUMNS}
    total = 0
    for item in batch.get("items") or []:
        for variant in item.get("variants") or []:
            counts[board_column(item, variant)] += 1
            total += 1
    done = counts["passed"] + counts["review"] + counts["failed"]
    return {
        **counts,
        "total": total,
        "done": done,
        "progress": int(round(100 * done / total)) if total else 0,
        "spent_rmb": round(float(batch.get("spent_rmb") or 0), 4),
        "budget_rmb": round(float(batch.get("budget_rmb") or 0), 2),
    }


def is_retryable(error: str) -> bool:
    text = str(error or "").lower()
    if any(p.lower() in text for p in CREDIT_PATTERNS):
        return False
    return any(p.lower() in text for p in RETRYABLE_PATTERNS)


def is_credit_error(error: str) -> bool:
    return any(p in str(error or "") for p in CREDIT_PATTERNS)


class _CreditPause(Exception):
    """入队时余额不足：整批暂停，等充值后继续。"""


class PipelineManager:
    """批次编排。manager 是 jobs.JobManager（测试里可换成假对象）。"""

    def __init__(self, job_manager: Any, *, autostart: bool = True, qc: Callable[..., dict[str, Any]] = qc_for_job) -> None:
        self._lock = threading.RLock()
        self.jobs = job_manager
        self.qc = qc
        self.batches: list[dict[str, Any]] = _read_list(BATCHES_PATH)
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._restored = True  # 首次 reconcile 视为「重启后」：恢复被重启暂停的配音
        if autostart:
            self.start()

    # ---- 持久化
    def _save(self) -> None:
        with _store_lock:
            _write_list(BATCHES_PATH, self.batches[:200])

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        try:
            self.jobs.add_listener(lambda _jid: self.kick())
        except Exception:
            pass
        self._thread = threading.Thread(target=self._loop, name="pipeline-driver", daemon=True)
        self._thread.start()

    def kick(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while True:
            self._wake.wait(2.0)
            self._wake.clear()
            try:
                self.reconcile()
            except Exception:
                import traceback

                traceback.print_exc()

    # ---- 查询
    def get(self, batch_id: str) -> dict[str, Any] | None:
        with self._lock:
            return next((b for b in self.batches if b.get("id") == batch_id), None)

    def public(self, batch: dict[str, Any]) -> dict[str, Any]:
        out = json.loads(json.dumps(batch, ensure_ascii=False))
        out["summary"] = summarize(batch)
        for item in out.get("items") or []:
            for variant in item.get("variants") or []:
                variant["column"] = board_column(item, variant)
                job = self.jobs.get(variant.get("job_id")) if variant.get("job_id") else None
                if job and variant.get("status") == "processing":
                    variant["percent"] = int(job.get("percent") or 0)
                    variant["message"] = str(job.get("message") or "")
            for key in ("wipe_job_id",):
                job = self.jobs.get(item.get(key)) if item.get(key) else None
                if job and item.get("status") == "wiping":
                    item["percent"] = int(job.get("percent") or 0)
                    item["message"] = str(job.get("message") or "")
        return out

    def list_public(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self.public(b) for b in self.batches]

    def review_queue(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        with self._lock:
            for batch in self.batches:
                for item in batch.get("items") or []:
                    for variant in item.get("variants") or []:
                        if variant.get("status") == "review":
                            rows.append(
                                {
                                    "batch_id": batch["id"],
                                    "batch_name": batch.get("name"),
                                    "item_id": item["id"],
                                    "product": item.get("product"),
                                    "lang": variant.get("lang"),
                                    "site": variant.get("site"),
                                    "job_id": variant.get("job_id"),
                                    "qc": variant.get("qc") or {},
                                }
                            )
        return rows

    # ---- 创建
    def create_batch(
        self,
        recipe: dict[str, Any],
        sources: list[dict[str, Any]],
        *,
        name: str = "",
        config: dict[str, Any] | None = None,
        probe: Callable[[str], dict[str, Any]] = probe_media,
        splitter: Callable[[Path, Path], list[Path]] = split_video,
        balance: float | None = None,
        client_mode: bool | None = None,
    ) -> dict[str, Any]:
        cfg = config if config is not None else load_config()
        check = precheck(sources, recipe, config=cfg, probe=probe, balance=balance, client_mode=client_mode)
        if not check["ok"]:
            reasons = check["batch_blocks"] + [f"{r['name']}：{r['blocked']}" for r in check["items"] if r.get("blocked") and not r.get("removed")]
            raise SDKError("预检未通过：" + "；".join(reasons[:5]))
        batch_id = uuid.uuid4().hex[:10]
        work_root = PIPELINE_DIR / batch_id
        batch_name = sanitize_filename(name or f"{recipe.get('name') or '批次'}_{datetime.now():%m%d-%H%M}")[:60]
        items: list[dict[str, Any]] = []
        seq = 0
        for row in check["items"]:
            if row.get("removed"):
                continue
            paths = [Path(row["path"])]
            durations = [row["duration"]]
            if row.get("decision") == "split" and row.get("parts", 1) > 1:
                paths = splitter(Path(row["path"]), work_root / "split" / f"{row['index']:02d}")
                durations = []
                for part in paths:
                    try:
                        durations.append(float(probe(str(part)).get("duration") or 0))
                    except Exception:
                        durations.append(0.0)
            for part_index, (path, dur) in enumerate(zip(paths, durations), start=1):
                seq += 1
                product = row["product"] if len(paths) == 1 else f"{row['product']}_p{part_index:02d}"
                wipe = bool((recipe.get("wipe") or {}).get("enabled", True)) and row.get("decision") != "skip_wipe"
                est = estimate_item_cost(dur, [l["code"] for l in recipe["languages"]], wipe=wipe, config=cfg)
                items.append(
                    {
                        "id": uuid.uuid4().hex[:10],
                        "seq": seq,
                        "product": product,
                        "source_path": str(path),
                        "name": Path(path).name,
                        "duration": round(dur, 2),
                        "wipe": wipe,
                        "split_of": row["path"] if len(paths) > 1 else "",
                        "status": "pending",
                        "clean_path": "",
                        "wipe_job_id": "",
                        "asr_job_id": "",
                        "error": "",
                        "retries": 0,
                        "est": est,
                        "variants": [
                            {
                                "lang": l["code"],
                                "site": l["site"],
                                "voice": l["voice"],
                                "voice_gender": l["voice_gender"],
                                "job_id": "",
                                "status": "pending",
                                "qc": {},
                                "outputs": [],
                                "cost_rmb": 0.0,
                                "charged": [],
                                "retries": 0,
                                "error": "",
                            }
                            for l in recipe["languages"]
                        ],
                    }
                )
        batch = {
            "id": batch_id,
            "name": batch_name,
            "recipe": recipe,
            "status": "running",
            "pause_reason": "",
            "created_at": _now(),
            "updated_at": _now(),
            "finished_at": "",
            "budget_rmb": float(recipe.get("budget_rmb") or 0),
            "est_total_rmb": check["total_rmb"],
            "spent_rmb": 0.0,
            "inflight": {},
            "work_dir": str(work_root),
            "export_dir": str(resolve_download_dir(cfg.get("download_dir")) / "流水线" / batch_name),
            "items": items,
            "notify_pending": False,
            "notified_at": "",
        }
        with self._lock:
            self.batches.insert(0, batch)
            self._save()
        self.kick()
        return self.public(batch)

    # ---- 推进
    def reconcile(self) -> None:
        with self._lock:
            restored = self._restored
            self._restored = False
            changed = False
            for batch in self.batches:
                if batch.get("status") in {"running", "paused", "review"}:
                    try:
                        changed |= self._reconcile_batch(batch, restored=restored)
                    except _CreditPause:
                        self._pause(batch, "余额不足，请充值后继续")
                        changed = True
                    except Exception:
                        import traceback

                        traceback.print_exc()
            if changed:
                self._save()

    def _job(self, job_id: str) -> dict[str, Any] | None:
        return self.jobs.get(job_id) if job_id else None

    def _pause(self, batch: dict[str, Any], reason: str) -> None:
        if batch.get("status") != "paused":
            batch["status"] = "paused"
            batch["pause_reason"] = reason
            ids = self._batch_job_ids(batch)
            try:
                self.jobs.hold_queued(ids, f"流水线已暂停：{reason}")
            except Exception:
                pass

    @staticmethod
    def _batch_job_ids(batch: dict[str, Any]) -> set[str]:
        ids: set[str] = set()
        for item in batch.get("items") or []:
            for key in ("wipe_job_id", "asr_job_id"):
                if item.get(key):
                    ids.add(item[key])
            for variant in item.get("variants") or []:
                if variant.get("job_id"):
                    ids.add(variant["job_id"])
        return ids

    def _budget_allows(self, batch: dict[str, Any], est: float, cfg: dict[str, Any]) -> bool:
        from .operator import client_mode, credits_rmb

        inflight = sum(float(v or 0) for v in (batch.get("inflight") or {}).values())
        spent = float(batch.get("spent_rmb") or 0)
        if spent + inflight + est > float(batch.get("budget_rmb") or 0) + 1e-6:
            self._pause(batch, f"花费将超过单批预算 ¥{float(batch.get('budget_rmb') or 0):.2f}（已花 ¥{spent:.2f}）")
            return False
        if client_mode(cfg) and credits_rmb(cfg) + 1e-9 < est:
            self._pause(batch, f"余额不足（剩余 ¥{credits_rmb(cfg):.2f}），请充值后继续")
            return False
        return True

    def _charge(self, batch: dict[str, Any], job_id: str, amount: float) -> None:
        batch.setdefault("inflight", {}).pop(job_id, None)
        batch["spent_rmb"] = round(float(batch.get("spent_rmb") or 0) + max(0.0, float(amount or 0)), 4)

    def _common_payload(self, batch: dict[str, Any], item: dict[str, Any], lang: str, stage: str) -> dict[str, Any]:
        recipe = batch["recipe"]
        return {
            "task_name": f"{item['product']} · {LANG_NAMES.get(lang, lang)}" if stage != "wipe" else f"{item['product']} · 画面清理",
            "_pipeline": {
                "batch_id": batch["id"],
                "item_id": item["id"],
                "lang": lang,
                "stage": stage,
                "product": item["product"],
                "work_dir": str(Path(batch["work_dir"]) / "wiped"),
                "staging_dir": str(Path(batch["work_dir"]) / "staging" / lang),
            },
            "add_subtitle": bool(recipe.get("add_subtitle", True)),
            "subtitle_pos_y": float(recipe.get("subtitle_pos_y", 0.2)),
        }

    def _enqueue(self, items: list[tuple[dict[str, Any], None]]) -> list[str]:
        try:
            result = self.jobs.enqueue_translate(items)
        except SDKError as exc:
            if is_credit_error(str(exc)):
                raise _CreditPause(str(exc)) from exc
            raise
        return list(result.get("job_ids") or [])

    def _dub_payload(self, batch: dict[str, Any], item: dict[str, Any], variant: dict[str, Any], stage: str) -> dict[str, Any]:
        payload = self._common_payload(batch, item, variant["lang"], stage)
        payload.update(
            {
                "mode": "local_dub",
                "engine": "local",
                "target_lang": variant["lang"],
                "source_lang": "zh",
                "erase_original_subtitle": False,
                "douyin_wipe": False,
                "voice_gender": variant.get("voice_gender") or "auto",
                "azure_voice": variant.get("voice") or "auto",
                "azure_voice_pack": variant.get("voice") or "auto",
                "file_path": item.get("clean_path") or item["source_path"],
                "glossary": [list(p) for p in glossary_pairs(batch["recipe"], variant["lang"])],
            }
        )
        if stage == "asr":
            payload.update({"dub_mode": "manual", "stop_after": "asr", "continue_dub": False})
        else:
            payload.update({"dub_mode": "auto", "stop_after": ""})
        return payload

    def _start_item(self, batch: dict[str, Any], item: dict[str, Any], cfg: dict[str, Any]) -> bool:
        if item.get("wipe") and not item.get("clean_path"):
            est = float((item.get("est") or {}).get("wipe_rmb") or 0)
            if not self._budget_allows(batch, est, cfg):
                return False
            recipe = batch["recipe"]
            wipe_cfg = recipe.get("wipe") or {}
            payload = self._common_payload(batch, item, "", "wipe")
            payload.update(
                {
                    "mode": "wipe",
                    "file_path": item["source_path"],
                    "erase_original_subtitle": True,
                    "douyin_wipe": False,
                    "wipe_watermark": False,
                    "wipe_mode": wipe_cfg.get("mode") or "sel_area",
                    "wipe_region": wipe_cfg.get("region") or cfg.get("wipe_region") or None,
                    "auto_dub": False,
                }
            )
            ids = self._enqueue([(payload, None)])
            if not ids:
                item["status"] = "failed"
                item["error"] = "画面清理未能入队"
                return True
            item["wipe_job_id"] = ids[0]
            item["status"] = "wiping"
            batch.setdefault("inflight", {})[ids[0]] = est
            return True
        return self._start_asr(batch, item, cfg)

    def _start_asr(self, batch: dict[str, Any], item: dict[str, Any], cfg: dict[str, Any]) -> bool:
        first = item["variants"][0]
        est = float(((item.get("est") or {}).get("per_lang_rmb") or {}).get(first["lang"]) or 0)
        if not self._budget_allows(batch, est, cfg):
            return False
        ids = self._enqueue([(self._dub_payload(batch, item, first, "asr"), None)])
        if not ids:
            item["status"] = "failed"
            item["error"] = "识别任务未能入队"
            return True
        item["asr_job_id"] = ids[0]
        first["job_id"] = ids[0]
        item["status"] = "asr"
        batch.setdefault("inflight", {})[ids[0]] = est
        return True

    def _fan_out(self, batch: dict[str, Any], item: dict[str, Any], cfg: dict[str, Any]) -> bool:
        """识别完成：首语言任务改全自动继续；其余语言各开一条任务（复用同一份中文识别）。"""
        first = item["variants"][0]
        try:
            self.jobs.requeue_pipeline_job(
                first["job_id"],
                {"dub_mode": "auto", "stop_after": "", "continue_dub": True, "skip_translate": False},
                f"识别完成，开始翻译配音（{LANG_NAMES.get(first['lang'], first['lang'])}）",
            )
        except SDKError as exc:
            first["status"] = "failed"
            first["error"] = str(exc)
        else:
            first["status"] = "processing"
        rest = [v for v in item["variants"][1:] if not v.get("job_id")]
        per_lang = (item.get("est") or {}).get("per_lang_rmb") or {}
        for variant in rest:
            est = float(per_lang.get(variant["lang"]) or 0)
            if not self._budget_allows(batch, est, cfg):
                break
            ids = self._enqueue([(self._dub_payload(batch, item, variant, "dub"), None)])
            if ids:
                variant["job_id"] = ids[0]
                variant["status"] = "processing"
                batch.setdefault("inflight", {})[ids[0]] = est
            else:
                variant["status"] = "failed"
                variant["error"] = "配音任务未能入队"
        item["status"] = "dubbing"
        return True

    def _try_retry(self, batch: dict[str, Any], holder: dict[str, Any], job: dict[str, Any]) -> bool:
        error = str(job.get("error") or job.get("message") or "")
        if is_retryable(error) and int(holder.get("retries") or 0) < AUTO_RETRY_LIMIT:
            try:
                self.jobs.retry_job(job["id"])
            except Exception:
                return False
            holder["retries"] = int(holder.get("retries") or 0) + 1
            holder["error"] = f"自动重试 {holder['retries']}/{AUTO_RETRY_LIMIT}：{error[:80]}"
            return True
        return False

    def _export(self, batch: dict[str, Any], item: dict[str, Any], variant: dict[str, Any], files: list[str]) -> list[str]:
        recipe = batch["recipe"]
        site = variant.get("site") or DEFAULT_SITES.get(variant["lang"], variant["lang"])
        ctx = {
            "商品": item.get("product"),
            "站点": site,
            "语言": variant["lang"],
            "语言名": LANG_NAMES.get(variant["lang"], variant["lang"]),
            "序号": f"{int(item.get('seq') or 0):02d}",
            "日期": str(batch.get("created_at") or _now())[:10].replace("-", ""),
            "批次": batch.get("name"),
        }
        base = render_export_name(recipe.get("naming") or DEFAULT_NAMING, ctx)
        dest_dir = Path(batch["export_dir"]) / sanitize_filename(site)
        dest_dir.mkdir(parents=True, exist_ok=True)
        outputs: list[str] = []
        for raw in files or []:
            src = Path(str(raw))
            if not src.is_file():
                continue
            dest = dest_dir / f"{base}{src.suffix.lower()}"
            n = 2
            while dest.exists() and dest.resolve() != src.resolve():
                dest = dest_dir / f"{base}_{n}{src.suffix.lower()}"
                n += 1
            shutil.copy2(src, dest)
            outputs.append(str(dest))
        return outputs

    def _on_variant_success(self, batch: dict[str, Any], item: dict[str, Any], variant: dict[str, Any], job: dict[str, Any], *, approved: bool = False) -> None:
        files = [str(f) for f in (job.get("files") or [])] or list(variant.get("staging_files") or [])
        stamp = self._success_stamp(job) if job.get("files") else ""
        charged = variant.setdefault("charged", [])
        if stamp and stamp not in charged:
            variant["staging_files"] = files
            amount = float((job.get("cost") or {}).get("total_rmb") or 0)
            charged.append(stamp)
            variant["cost_rmb"] = round(float(variant.get("cost_rmb") or 0) + amount, 4)
            self._charge(batch, job["id"], amount)
        if not approved:
            try:
                qc = self.qc(
                    str((job.get("_payload") or {}).get("file_path") or item.get("clean_path") or item["source_path"]),
                    variant["lang"],
                    glossary_pairs(batch["recipe"], variant["lang"]),
                )
            except Exception as exc:
                qc = {"passed": False, "flags": [], "notes": [f"质检读取失败：{exc}"], "first_index": None}
            qc["checked_at"] = _now()
            variant["qc"] = qc
            if not qc.get("passed"):
                variant["status"] = "review"
                n = len(qc.get("flagged_sentences") or [])
                try:
                    self.jobs.mark_for_review(job["id"], f"自动质检：{len(qc.get('flags') or [])} 处需复核" + (f"（{n} 句）" if n else ""))
                except Exception:
                    pass
                return
        try:
            variant["outputs"] = self._export(batch, item, variant, files)
            variant["status"] = "passed"
            variant["error"] = ""
        except Exception as exc:
            variant["status"] = "failed"
            variant["error"] = f"导出失败：{exc}"

    @staticmethod
    def _success_stamp(job: dict[str, Any]) -> str:
        return str((job.get("cost") or {}).get("total_text") or "") + "|" + "|".join(str(f) for f in (job.get("files") or []))

    def _reconcile_batch(self, batch: dict[str, Any], *, restored: bool) -> bool:
        before = json.dumps(batch, sort_keys=True, ensure_ascii=False, default=str)
        cfg = load_config()
        running = batch.get("status") in {"running", "review", "done", "failed"}
        for item in batch.get("items") or []:
            status = item.get("status")
            if status == "pending":
                if batch.get("status") == "running":
                    self._start_item(batch, item, cfg)
                continue
            if status == "wiping":
                job = self._job(item.get("wipe_job_id"))
                phase = str((job or {}).get("phase") or "")
                if not job:
                    item["status"] = "failed"
                    item["error"] = "画面清理任务记录丢失"
                elif phase == "succeed":
                    files = job.get("files") or []
                    item["clean_path"] = str(files[0]) if files else ""
                    self._charge(batch, job["id"], float((job.get("cost") or {}).get("wipe_rmb") or 0))
                    if not item["clean_path"] or not Path(item["clean_path"]).is_file():
                        item["status"] = "failed"
                        item["error"] = "画面清理成片丢失"
                    elif batch.get("status") == "running":
                        self._start_asr(batch, item, cfg)
                    else:
                        item["status"] = "wiped"
                elif phase == "failed":
                    error = str(job.get("error") or "")
                    if any(p in error for p in RESTART_WIPE_PATTERNS):
                        # 重启后的付费清理不自动重跑（沿用防重复扣费规则），整批暂停等用户确认
                        item["error"] = "软件重启中断了画面清理，点「继续」重试（会复用已有清理结果）"
                        self._pause(batch, "软件重启中断了画面清理，确认后继续")
                    elif is_credit_error(error):
                        self._pause(batch, "余额不足，请充值后继续")
                    elif not self._try_retry(batch, item, job):
                        item["status"] = "failed"
                        item["error"] = error or "画面清理失败"
                        batch.setdefault("inflight", {}).pop(job["id"], None)
                elif phase == "cancelled":
                    item["status"] = "failed"
                    item["error"] = "已取消"
                    batch.setdefault("inflight", {}).pop(job["id"], None)
                continue
            if status == "wiped":
                if batch.get("status") == "running":
                    self._start_asr(batch, item, cfg)
                continue
            if status == "asr":
                job = self._job(item.get("asr_job_id"))
                phase = str((job or {}).get("phase") or "")
                first = item["variants"][0]
                if not job:
                    item["status"] = "failed"
                    item["error"] = "识别任务记录丢失"
                elif phase == "awaiting_edit":
                    if batch.get("status") == "running":
                        self._fan_out(batch, item, cfg)
                elif phase == "paused" and batch.get("status") == "running":
                    self._resume_job(job)
                elif phase == "failed":
                    error = str(job.get("error") or "")
                    if is_credit_error(error):
                        self._pause(batch, "余额不足，请充值后继续")
                    elif not self._try_retry(batch, item, job):
                        item["status"] = "failed"
                        item["error"] = error or "识别失败"
                        batch.setdefault("inflight", {}).pop(job["id"], None)
                elif phase == "succeed":
                    # 不应出现（识别阶段会停在 awaiting_edit）；按配音成功处理
                    first["status"] = "processing"
                    item["status"] = "dubbing"
                elif phase == "cancelled":
                    item["status"] = "failed"
                    item["error"] = "已取消"
                continue
            if status in {"dubbing", "done"}:
                # done 也要看：复核条目可能被用户改完重新配音
                self._reconcile_variants(batch, item, cfg, restored=restored)
        # 已失败的源：其下未完成的语言全部失败
        for item in batch.get("items") or []:
            if item.get("status") == "failed":
                for variant in item.get("variants") or []:
                    if variant.get("status") not in VARIANT_TERMINAL:
                        variant["status"] = "failed"
                        variant["error"] = variant.get("error") or item.get("error") or "源视频处理失败"
        self._finish_items(batch)
        self._update_batch_status(batch, running)
        after = json.dumps(batch, sort_keys=True, ensure_ascii=False, default=str)
        if after != before:
            batch["updated_at"] = _now()
            return True
        return False

    def _resume_job(self, job: dict[str, Any]) -> None:
        try:
            if job.get("_held"):
                self.jobs.release_held(job["id"])
            else:
                self.jobs.resume_job(job["id"])
        except Exception:
            pass

    def _reconcile_variants(self, batch: dict[str, Any], item: dict[str, Any], cfg: dict[str, Any], *, restored: bool) -> None:
        per_lang = (item.get("est") or {}).get("per_lang_rmb") or {}
        for variant in item.get("variants") or []:
            if not variant.get("job_id"):
                if variant.get("status") == "pending" and batch.get("status") == "running":
                    est = float(per_lang.get(variant["lang"]) or 0)
                    if self._budget_allows(batch, est, cfg):
                        ids = self._enqueue([(self._dub_payload(batch, item, variant, "dub"), None)])
                        if ids:
                            variant["job_id"] = ids[0]
                            variant["status"] = "processing"
                            batch.setdefault("inflight", {})[ids[0]] = est
                continue
            job = self._job(variant["job_id"])
            if not job:
                if variant.get("status") not in VARIANT_TERMINAL:
                    variant["status"] = "failed"
                    variant["error"] = "配音任务记录丢失"
                continue
            phase = str(job.get("phase") or "")
            vstatus = variant.get("status")
            if vstatus == "review":
                if phase in {"queued", "preparing", "transcribing", "translating", "dubbing", "rendering", "downloading", "extracting"}:
                    variant["status"] = "processing"  # 用户在字幕校对里改完点了「开始配音」
                    variant["error"] = ""
                    variant["redubs"] = int(variant.get("redubs") or 0) + 1
                elif phase == "succeed" and job.get("files") and self._success_stamp(job) not in (variant.get("charged") or []):
                    # 重新配音很快就完成、两次轮询之间没看到排队状态
                    variant["redubs"] = int(variant.get("redubs") or 0) + 1
                    self._on_variant_success(batch, item, variant, job)
                continue
            if vstatus in {"passed", "failed"}:
                continue
            if phase == "succeed":
                self._on_variant_success(batch, item, variant, job)
            elif phase == "failed":
                error = str(job.get("error") or "")
                if is_credit_error(error):
                    variant["status"] = "paused"
                    self._pause(batch, "余额不足，请充值后继续")
                elif not self._try_retry(batch, variant, job):
                    variant["status"] = "failed"
                    variant["error"] = error or "配音失败"
                    batch.setdefault("inflight", {}).pop(job["id"], None)
            elif phase == "cancelled":
                variant["status"] = "failed"
                variant["error"] = "已取消"
                batch.setdefault("inflight", {}).pop(job["id"], None)
            elif phase == "paused":
                if batch.get("status") == "running":
                    self._resume_job(job)
                    variant["status"] = "processing"
            elif phase == "awaiting_edit":
                # 首语言任务在识别后被别处推进前就停在了待编辑：继续
                if batch.get("status") == "running" and variant is item["variants"][0]:
                    try:
                        self.jobs.requeue_pipeline_job(
                            job["id"],
                            {"dub_mode": "auto", "stop_after": "", "continue_dub": True, "skip_translate": False},
                            "继续翻译配音",
                        )
                        variant["status"] = "processing"
                    except Exception:
                        pass
            else:
                variant["status"] = "processing"

    def _finish_items(self, batch: dict[str, Any]) -> None:
        for item in batch.get("items") or []:
            if item.get("status") != "dubbing":
                continue
            if all(v.get("status") in VARIANT_TERMINAL for v in item.get("variants") or []):
                item["status"] = "done"
                if not item.get("cleaned"):
                    try:
                        from .local_dub.cleanup import cleanup_work_dir
                        from .local_dub.editor import paths_for

                        video = item.get("clean_path") or item["source_path"]
                        cleanup_work_dir(paths_for(video, DATA_DIR / "local_dub", item["variants"][0]["lang"]).work_dir, keep_srt=True)
                        item["cleaned"] = True
                    except Exception:
                        pass
            elif item.get("status") == "done":
                pass
        for item in batch.get("items") or []:
            if item.get("status") == "done" and any(v.get("status") not in VARIANT_TERMINAL for v in item.get("variants") or []):
                item["status"] = "dubbing"

    def _update_batch_status(self, batch: dict[str, Any], was_active: bool) -> None:
        # 复核后重新配音会让 done/review 的批次回到 running
        for item in batch.get("items") or []:
            if item.get("status") == "done" and any(v.get("status") == "processing" for v in item.get("variants") or []):
                item["status"] = "dubbing"
        if batch.get("status") == "paused":
            return
        all_variants = [v for item in batch.get("items") or [] for v in item.get("variants") or []]
        unfinished = [v for v in all_variants if v.get("status") not in VARIANT_TERMINAL]
        if unfinished:
            if batch.get("status") in {"review", "done", "failed"}:
                batch["status"] = "running"
            return
        if any(v.get("status") == "review" for v in all_variants):
            new_status = "review"
        elif all_variants and all(v.get("status") == "failed" for v in all_variants):
            new_status = "failed"
        else:
            new_status = "done"
        prev = batch.get("status")
        batch["status"] = new_status
        if prev == "running":
            batch["finished_at"] = _now()
            batch["notify_pending"] = True

    # ---- 用户操作
    def pause(self, batch_id: str) -> dict[str, Any]:
        with self._lock:
            batch = self.get(batch_id)
            if not batch:
                raise SDKError("批次不存在")
            if batch.get("status") != "running":
                raise SDKError("只有处理中的批次可以暂停")
            self._pause(batch, "已手动暂停")
            self._save()
            return self.public(batch)

    def resume(self, batch_id: str, *, budget_rmb: float | None = None) -> dict[str, Any]:
        with self._lock:
            batch = self.get(batch_id)
            if not batch:
                raise SDKError("批次不存在")
            if batch.get("status") != "paused":
                raise SDKError("批次没有暂停")
            if budget_rmb is not None:
                value = float(budget_rmb)
                if not math.isfinite(value) or value <= 0 or value > 100000:
                    raise SDKError("单批预算要在 0 到 100000 元之间")
                batch["budget_rmb"] = round(value, 2)
            batch["status"] = "running"
            batch["pause_reason"] = ""
            for job_id in self._batch_job_ids(batch):
                job = self._job(job_id)
                if not job:
                    continue
                phase = str(job.get("phase") or "")
                if phase == "paused":
                    self._resume_job(job)
                elif phase == "failed":
                    error = str(job.get("error") or "")
                    if is_credit_error(error) or any(p in error for p in RESTART_WIPE_PATTERNS):
                        try:
                            self.jobs.retry_job(job_id)
                        except Exception:
                            pass
            for item in batch.get("items") or []:
                for variant in item.get("variants") or []:
                    if variant.get("status") == "paused":
                        variant["status"] = "processing"
            self._save()
        self.kick()
        return self.public(batch)

    def cancel(self, batch_id: str) -> dict[str, Any]:
        with self._lock:
            batch = self.get(batch_id)
            if not batch:
                raise SDKError("批次不存在")
            for job_id in self._batch_job_ids(batch):
                job = self._job(job_id)
                if job and str(job.get("phase") or "") not in {"succeed", "failed", "cancelled"}:
                    try:
                        self.jobs.cancel_job(job_id)
                    except Exception:
                        pass
            for item in batch.get("items") or []:
                if item.get("status") in {"pending", "wiping", "asr", "wiped"}:
                    item["status"] = "failed"
                    item["error"] = "已取消"
                for variant in item.get("variants") or []:
                    if variant.get("status") not in VARIANT_TERMINAL:
                        variant["status"] = "failed"
                        variant["error"] = "已取消"
            batch["status"] = "running"  # 让状态机统一收尾并发通知
            self._update_batch_status(batch, True)
            batch["inflight"] = {}
            self._save()
            return self.public(batch)

    def _find_variant(self, batch_id: str, item_id: str, lang: str):
        batch = self.get(batch_id)
        if not batch:
            raise SDKError("批次不存在")
        item = next((i for i in batch.get("items") or [] if i.get("id") == item_id), None)
        if not item:
            raise SDKError("条目不存在")
        variant = next((v for v in item.get("variants") or [] if v.get("lang") == lang), None)
        if not variant:
            raise SDKError("该语言不在本批次")
        return batch, item, variant

    def approve(self, batch_id: str, item_id: str, lang: str) -> dict[str, Any]:
        """人工复核后确认通过：不改字幕，直接按命名规则导出。"""
        with self._lock:
            batch, item, variant = self._find_variant(batch_id, item_id, lang)
            if variant.get("status") != "review":
                raise SDKError("只有待复核的条目可以确认通过")
            job = self._job(variant.get("job_id")) or {"id": variant.get("job_id"), "files": []}
            if not job.get("files") and not variant.get("staging_files"):
                raise SDKError("找不到这一条的成片文件")
            self._on_variant_success(batch, item, variant, job, approved=True)
            variant.setdefault("qc", {})["approved_at"] = _now()
            try:
                self.jobs.close_review(job["id"], "人工复核通过，已导出")
            except Exception:
                pass
            self._finish_items(batch)
            self._update_batch_status(batch, True)
            self._save()
            return self.public(batch)

    def retry_variant(self, batch_id: str, item_id: str, lang: str) -> dict[str, Any]:
        with self._lock:
            batch, item, variant = self._find_variant(batch_id, item_id, lang)
            if variant.get("status") != "failed":
                raise SDKError("只有失败的条目可以重试")
            job = self._job(variant.get("job_id"))
            if item.get("status") == "failed":
                # 源视频阶段失败：整条从头（已清理的成片会复用）
                item["status"] = "wiped" if item.get("clean_path") else "pending"
                item["error"] = ""
                if item.get("wipe_job_id") and not item.get("clean_path"):
                    wipe_job = self._job(item["wipe_job_id"])
                    if wipe_job and str(wipe_job.get("phase")) == "failed":
                        self.jobs.retry_job(item["wipe_job_id"])
                        item["status"] = "wiping"
                for v in item.get("variants") or []:
                    if v.get("status") == "failed":
                        v.update({"status": "pending", "job_id": "", "error": "", "retries": 0})
                item["asr_job_id"] = ""
            elif job and str(job.get("phase")) == "failed":
                self.jobs.retry_job(job["id"])
                variant.update({"status": "processing", "error": "", "retries": 0})
            else:
                variant.update({"status": "pending", "job_id": "", "error": "", "retries": 0})
            item_done = item.get("status") == "done"
            if item_done:
                item["status"] = "dubbing"
            if batch.get("status") in {"done", "review", "failed"}:
                batch["status"] = "running"
            self._save()
        self.kick()
        return self.public(batch)

    def qc_for_job_id(self, job_id: str) -> dict[str, Any] | None:
        """字幕校对打开流水线任务时，带上该条的质检结果（用于高亮问题句）。"""
        if not job_id:
            return None
        with self._lock:
            for batch in self.batches:
                for item in batch.get("items") or []:
                    for variant in item.get("variants") or []:
                        if variant.get("job_id") == job_id:
                            return {
                                "batch_id": batch["id"],
                                "item_id": item["id"],
                                "lang": variant.get("lang"),
                                "status": variant.get("status"),
                                "qc": variant.get("qc") or {},
                            }
        return None

    def ack_notifications(self, batch_ids: list[str]) -> int:
        n = 0
        with self._lock:
            for batch in self.batches:
                if batch.get("id") in batch_ids and batch.get("notify_pending"):
                    batch["notify_pending"] = False
                    batch["notified_at"] = _now()
                    n += 1
            if n:
                self._save()
        return n

    def delete(self, batch_id: str) -> bool:
        with self._lock:
            batch = self.get(batch_id)
            if not batch:
                return False
            if batch.get("status") in {"running"}:
                raise SDKError("处理中的批次请先暂停或取消")
            self.batches = [b for b in self.batches if b.get("id") != batch_id]
            self._save()
        return True


_pipeline: PipelineManager | None = None
_pipeline_lock = threading.Lock()


def get_pipeline() -> PipelineManager:
    global _pipeline
    with _pipeline_lock:
        if _pipeline is None:
            import os

            from .jobs import manager

            # YANYI_PIPELINE_DRIVER=0：只读展示（界面测试/截图用），不自动推进批次
            driver = os.environ.get("YANYI_PIPELINE_DRIVER", "1").strip().lower() not in {"0", "false", "off", "no"}
            _pipeline = PipelineManager(manager, autostart=driver)
        return _pipeline
