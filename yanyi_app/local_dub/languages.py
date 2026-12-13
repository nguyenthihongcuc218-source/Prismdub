"""目标语言预设：翻译风格 + Azure Neural 音色。"""
from __future__ import annotations

import re
from typing import Dict, List, Optional


_STYLE_TEMPLATE = (
    "你是一名短视频本地化译员。把下面的中文字幕翻译成地道、口语化的{language_zh}，"
    "面向{market}观众。要求：\n"
    "1. 口语、简短、带节奏，不要书面化；\n"
    "2. 严格保留每一行的原意与情绪，不可改变中文的意思，不可增删信息；\n"
    "3. 只能使用{language_zh}，禁止掺杂任何其他语言（包括英语、中文），"
    "产品名/品牌名也尽量用当地通用说法；\n"
    "4. 符合当地口语化表述，用当地人日常说话的方式；\n"
    "5. 严格一行对一行，不要合并不要拆分；\n"
    "6. 不要加任何额外解释，只输出译文行。\n"
)

# 字符/秒，用于约束译文长度和预估 Azure TTS rate
CHARS_PER_SEC: Dict[str, float] = {
    "id": 16.0,
    "ms": 15.0,
    "th": 18.0,
    "vi": 12.0,
}

TTS_RATE_MAX: Dict[str, float] = {
    "id": 1.05,
    "ms": 1.05,
    "th": 1.2,
    "vi": 1.2,
}

TTS_ALIGN_ATEMPO_MAX: Dict[str, float] = {
    "id": 1.1,
    "ms": 1.1,
    "th": 1.25,
    "vi": 1.25,
}

# 烧录字幕：ASS 默认 PlayRes 384x288，一行太长会在画面上叠成一块
SPEAK_LOCALE: Dict[str, str] = {
    "id": "id-ID",
    "ms": "ms-MY",
    "th": "th-TH",
    "vi": "vi-VN",
}
VOICE_PREVIEW_TEXT: Dict[str, str] = {
    "id": "Halo, ini contoh suara bacaan.",
    "ms": "Hai, ini contoh suara bacaan.",
    "th": "สวัสดี นี่คือเสียงตัวอย่าง",
    "vi": "Xin chào, đây là giọng đọc thử.",
}
SUB_CHARS_PER_LINE: Dict[str, int] = {
    "id": 36,
    "ms": 36,
    "th": 18,
    "vi": 32,
}
SUB_MAX_LINES = 2

# Azure 多语种音色（westus 实测可列出；用 SSML <lang> 读越南语等）
# (short_name, 短名, gender)
_AZURE_MULTILINGUAL: list[tuple[str, str, str]] = [
    ("en-US-AvaMultilingualNeural", "Ava", "female"),
    ("en-US-EmmaMultilingualNeural", "Emma", "female"),
    ("en-US-AmandaMultilingualNeural", "Amanda", "female"),
    ("en-US-JennyMultilingualNeural", "Jenny", "female"),
    ("en-US-PhoebeMultilingualNeural", "Phoebe", "female"),
    ("en-US-SerenaMultilingualNeural", "Serena", "female"),
    ("en-US-NancyMultilingualNeural", "Nancy", "female"),
    ("en-US-CoraMultilingualNeural", "Cora", "female"),
    ("en-US-EvelynMultilingualNeural", "Evelyn", "female"),
    ("en-US-LolaMultilingualNeural", "Lola", "female"),
    ("en-GB-AdaMultilingualNeural", "Ada", "female"),
    ("de-DE-SeraphinaMultilingualNeural", "Seraphina", "female"),
    ("fr-FR-VivienneMultilingualNeural", "Vivienne", "female"),
    ("it-IT-IsabellaMultilingualNeural", "Isabella", "female"),
    ("es-ES-ArabellaMultilingualNeural", "Arabella", "female"),
    ("es-ES-IsidoraMultilingualNeural", "Isidora", "female"),
    ("es-ES-XimenaMultilingualNeural", "Ximena", "female"),
    ("es-MX-DaliaMultilingualNeural", "Dalia", "female"),
    ("pt-BR-ThalitaMultilingualNeural", "Thalita", "female"),
    ("zh-CN-XiaoxiaoMultilingualNeural", "晓晓", "female"),
    ("zh-CN-XiaochenMultilingualNeural", "晓辰", "female"),
    ("zh-CN-XiaoyuMultilingualNeural", "晓宇", "female"),
    ("zh-CN-XiaoyouMultilingualNeural", "晓悠", "female"),
    ("zh-CN-XiaoshuangMultilingualNeural", "晓双", "female"),
    ("en-US-AndrewMultilingualNeural", "Andrew", "male"),
    ("en-US-BrianMultilingualNeural", "Brian", "male"),
    ("en-US-AdamMultilingualNeural", "Adam", "male"),
    ("en-US-SteffanMultilingualNeural", "Steffan", "male"),
    ("en-US-RyanMultilingualNeural", "Ryan", "male"),
    ("en-US-DavisMultilingualNeural", "Davis", "male"),
    ("en-US-ChristopherMultilingualNeural", "Christopher", "male"),
    ("en-US-BrandonMultilingualNeural", "Brandon", "male"),
    ("en-US-DerekMultilingualNeural", "Derek", "male"),
    ("en-US-DustinMultilingualNeural", "Dustin", "male"),
    ("en-US-LewisMultilingualNeural", "Lewis", "male"),
    ("en-US-SamuelMultilingualNeural", "Samuel", "male"),
    ("en-GB-OllieMultilingualNeural", "Ollie", "male"),
    ("en-AU-WilliamMultilingualNeural", "William", "male"),
    ("de-DE-FlorianMultilingualNeural", "Florian", "male"),
    ("fr-FR-RemyMultilingualNeural", "Remy", "male"),
    ("fr-FR-LucienMultilingualNeural", "Lucien", "male"),
    ("it-IT-AlessioMultilingualNeural", "Alessio", "male"),
    ("it-IT-GiuseppeMultilingualNeural", "Giuseppe", "male"),
    ("it-IT-MarcelloMultilingualNeural", "Marcello", "male"),
    ("es-ES-TristanMultilingualNeural", "Tristan", "male"),
    ("es-MX-JorgeMultilingualNeural", "Jorge", "male"),
    ("pt-BR-MacerioMultilingualNeural", "Macerio", "male"),
    ("ja-JP-MasaruMultilingualNeural", "Masaru", "male"),
    ("ko-KR-HyunsuMultilingualNeural", "Hyunsu", "male"),
    ("zh-CN-YunxiaoMultilingualNeural", "云霄", "male"),
    ("zh-CN-YunfanMultilingualNeural", "云帆", "male"),
    ("zh-CN-YunyiMultilingualNeural", "云逸", "male"),
]


LANGUAGES: Dict[str, Dict] = {
    "id": {
        "code": "id",
        "display": "印尼语",
        "english": "Indonesian",
        "sample_text": "Halo, ini contoh subtitle.",
        "style_prompt": _STYLE_TEMPLATE.format(
            language_zh="印尼语", market="印尼 TikTok / Shopee"
        ),
        "azure": {
            "voice": "id-ID-GadisNeural",
            "male_voice": "id-ID-ArdiNeural",
            "rate": 0.85,
        },
        "subtitle": {},
    },
    "ms": {
        "code": "ms",
        "display": "马来语",
        "english": "Malay",
        "sample_text": "Hai, ini contoh sari kata.",
        "style_prompt": _STYLE_TEMPLATE.format(
            language_zh="马来语", market="马来西亚 TikTok / Shopee"
        ),
        "azure": {
            "voice": "ms-MY-YasminNeural",
            "male_voice": "ms-MY-OsmanNeural",
            "rate": 0.85,
        },
        "subtitle": {},
    },
    "th": {
        "code": "th",
        "display": "泰语",
        "english": "Thai",
        "sample_text": "สวัสดี นี่คือตัวอย่างคำบรรยาย",
        "style_prompt": _STYLE_TEMPLATE.format(
            language_zh="泰语", market="泰国 TikTok / Shopee"
        ),
        "azure": {
            "voice": "th-TH-PremwadeeNeural",
            "male_voice": "th-TH-NiwatNeural",
        },
        "subtitle": {
            "font": "Tahoma",
            "wrap_style": 2,
            "margin_l": 40,
            "margin_r": 40,
            "max_chars_per_line": 18,
        },
    },
    "vi": {
        "code": "vi",
        "display": "越南语",
        "english": "Vietnamese",
        "sample_text": "Xin chào, đây là phụ đề mẫu.",
        "style_prompt": _STYLE_TEMPLATE.format(
            language_zh="越南语", market="越南 TikTok / Shopee"
        ),
        "azure": {
            "voice": "vi-VN-HoaiMyNeural",
            "male_voice": "vi-VN-NamMinhNeural",
        },
        "subtitle": {},
    },
}


def tts_cfg(
    lang_code: str,
    global_cfg: Optional[dict] = None,
    *,
    fixed_rate: Optional[float] = None,
) -> dict:
    code = (lang_code or "id").lower()
    lang = get(code)
    cfg = dict(global_cfg or {})
    azure = lang.get("azure") or {}
    cfg["lang_code"] = code
    cfg["voice"] = (dict(global_cfg or {}).get("voice") or azure.get("voice") or "")
    cfg["rate"] = float(azure.get("rate", cfg.get("rate", 1.0)))
    cfg["rate_max"] = float(azure.get("rate_max", TTS_RATE_MAX.get(code, 1.25)))
    cfg["align_atempo_max"] = float(
        azure.get("align_atempo_max", TTS_ALIGN_ATEMPO_MAX.get(code, 1.25))
    )
    if fixed_rate is not None:
        cfg["fixed_rate"] = fixed_rate
    return cfg


def _patch_force_style(style: str, key: str, value: str) -> str:
    if re.search(rf"(^|,){key}=", style):
        return re.sub(rf"{key}=[^,]*", f"{key}={value}", style)
    sep = "," if style and not style.endswith(",") else ""
    return f"{style}{sep}{key}={value}"


def subtitle_force_style(base_style: str, lang_code: str) -> str:
    sub = get(lang_code).get("subtitle") or {}
    style = base_style or ""
    if sub.get("font"):
        style = _patch_force_style(style, "FontName", sub["font"])
    if sub.get("wrap_style") is not None:
        style = _patch_force_style(style, "WrapStyle", str(int(sub["wrap_style"])))
    if sub.get("margin_l") is not None:
        style = _patch_force_style(style, "MarginL", str(int(sub["margin_l"])))
    if sub.get("margin_r") is not None:
        style = _patch_force_style(style, "MarginR", str(int(sub["margin_r"])))
    return style


def _line_limit(lang_code: str) -> int:
    code = (lang_code or "id").lower()
    sub = get(code).get("subtitle") or {}
    return int(sub.get("max_chars_per_line") or SUB_CHARS_PER_LINE.get(code, 36))


def _break_chunks(text: str, max_chars: int) -> list[str]:
    raw = re.sub(r"\s+", " ", (text or "").replace("\\N", " ").replace("\n", " ")).strip()
    if not raw:
        return []
    if max_chars <= 0 or len(raw) <= max_chars:
        return [raw]
    seps = set("。！？!?.,，、;； ")
    chunks: list[str] = []
    rest = raw
    while rest:
        if len(rest) <= max_chars:
            chunks.append(rest)
            break
        window = rest[:max_chars]
        cut = 0
        for i in range(len(window) - 1, max(max_chars // 3, 0), -1):
            if window[i] in seps:
                cut = i + 1
                break
        if cut <= 0:
            cut = max_chars
        piece = rest[:cut].strip()
        if piece:
            chunks.append(piece)
        rest = rest[cut:].strip()
    return chunks


def wrap_subtitle_text(text: str, lang_code: str) -> str:
    """单屏最多两行，避免长句在画面上叠成一块。"""
    max_chars = _line_limit(lang_code)
    lines = _break_chunks(text, max_chars)
    if not lines:
        return (text or "").strip()
    return "\\N".join(lines[:SUB_MAX_LINES])


def split_cues_for_display(cues: list, lang_code: str) -> list:
    """长句拆成每屏最多两行，时间严格落在原 cue 的 [start, end] 内，不挤占下一句。"""
    from .srt_utils import Cue

    max_chars = _line_limit(lang_code)
    out: list = []
    for cue in cues:
        raw = re.sub(r"\s+", " ", (cue.text or "").replace("\\N", " ").replace("\n", " ")).strip()
        lines = _break_chunks(raw, max_chars)
        if not lines:
            continue
        pages = [lines[i : i + SUB_MAX_LINES] for i in range(0, len(lines), SUB_MAX_LINES)]
        weights = [max(1, len("".join(p))) for p in pages]
        total_w = float(sum(weights))
        start = float(cue.start)
        end = max(float(cue.end), start + 0.2)
        span = end - start
        acc = 0.0
        t = start
        for i, page in enumerate(pages):
            acc += weights[i]
            t1 = end if i == len(pages) - 1 else start + span * (acc / total_w)
            if t1 < t + 0.05:
                t1 = min(end, t + 0.05)
            out.append(Cue(index=len(out) + 1, start=t, end=min(end, t1), text="\\N".join(page)))
            t = min(end, t1)
    for i, c in enumerate(out, start=1):
        c.index = i
    return out


def get(code: str) -> Dict:
    return LANGUAGES.get((code or "id").lower(), LANGUAGES["id"])


def azure_voices_for(lang_code: str, gender: str | None = None) -> List[dict]:
    """当前语种可用的 Azure 音色：官方 Neural + 多语种。"""
    code = (lang_code or "vi").lower()
    gwant = str(gender or "").strip().lower()
    if gwant not in {"female", "male"}:
        gwant = ""
    out: List[dict] = []
    azure = get(code).get("azure") or {}
    female_id = str(azure.get("voice") or "")
    male_id = str(azure.get("male_voice") or "")
    if female_id:
        short = female_id.split("-")[-1].replace("Neural", "")
        out.append({"id": female_id, "name": f"{short}（女 · 官方）", "gender": "female", "native": True})
    if male_id:
        short = male_id.split("-")[-1].replace("Neural", "")
        out.append({"id": male_id, "name": f"{short}（男 · 官方）", "gender": "male", "native": True})
    for vid, short, g in _AZURE_MULTILINGUAL:
        out.append(
            {
                "id": vid,
                "name": f"{short}（{'女' if g == 'female' else '男'} · 多语种）",
                "gender": g,
                "native": False,
            }
        )
    if gwant:
        out = [v for v in out if v["gender"] == gwant]
    return out


def list_azure_voice_options(lang_code: str = "vi") -> List[dict]:
    """给前端下拉：自动 + 全部音色。"""
    items = [{"id": "auto", "name": "自动挑选（每个视频换一条，按男女过滤）", "gender": "any"}]
    items.extend(azure_voices_for(lang_code))
    return items


def pick_azure_voice(
    lang_code: str,
    gender: str,
    choice: str = "auto",
    seed: str = "",
) -> str:
    """选定一条 Azure 音色。choice=auto 时按 seed 稳定轮换，同一视频重跑仍是同一条。"""
    raw = str(choice or "auto").strip()
    # 兼容旧配置 multilingual / native
    pack = ""
    if raw in {"multilingual", "native"}:
        pack = raw
        raw = "auto"
    g = "male" if str(gender or "").strip().lower() == "male" else "female"
    pool = azure_voices_for(lang_code, g)
    if pack == "native":
        pool = [v for v in pool if v.get("native")]
    elif pack == "multilingual":
        pool = [v for v in pool if not v.get("native")]
    ids = [v["id"] for v in pool]
    all_ids = {v["id"] for v in azure_voices_for(lang_code)}
    if raw not in {"", "auto"} and raw in all_ids:
        return raw
    if raw not in {"", "auto"}:
        return raw
    if not ids:
        ids = [v["id"] for v in azure_voices_for(lang_code)]
    if not ids:
        return "en-US-AvaMultilingualNeural"
    import hashlib

    digest = hashlib.md5(f"{seed}|{lang_code}|{g}".encode("utf-8")).hexdigest()
    return ids[int(digest[:8], 16) % len(ids)]


def voice_for_gender(
    lang_code: str,
    gender: str,
    provider: str = "azure",
    pack: str = "auto",
    seed: str = "",
) -> str:
    """兼容旧调用：按性别从音色池挑选。"""
    return pick_azure_voice(lang_code, gender, choice=pack or "auto", seed=seed)


def speak_locale(lang_code: str) -> str:
    return SPEAK_LOCALE.get((lang_code or "id").lower(), "vi-VN")


def all_codes() -> List[str]:
    return list(LANGUAGES.keys())


def display_choices() -> List[str]:
    return [f"{v['display']} ({v['code']})" for v in LANGUAGES.values()]


def code_from_choice(choice: str) -> str:
    if not choice:
        return "id"
    s = str(choice).strip()
    if "(" in s and s.rstrip().endswith(")"):
        inner = s[s.rfind("(") + 1 : -1].strip().lower()
        if inner in LANGUAGES:
            return inner
    for code, v in LANGUAGES.items():
        if s == v["display"] or s.lower() == v["english"].lower() or s.lower() == code:
            return code
    return "id"


def choice_from_code(code: str) -> str:
    v = get(code)
    return f"{v['display']} ({v['code']})"
