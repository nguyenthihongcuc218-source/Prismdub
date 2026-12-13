"""一比一复刻的硬性约束：产品外观锁死，人物和衣服必须换。"""

from __future__ import annotations

from typing import Any

DEFAULT_USER_PROMPT = (
    "一比一复刻视频1的镜头运动、构图、景别、节奏和场面调度。"
    "把产品换成我们的产品，人物和衣服都要换掉，不要出现原视频里的人。"
)


def locked_rules(*, product_count: int, character_count: int) -> str:
    products = max(0, int(product_count or 0))
    characters = max(0, int(character_count or 0))
    product_ref = "图1"
    if products > 1:
        product_ref = f"图1到图{products}"
    lines = [
        "【硬性约束，必须全部遵守，不可改写、不可弱化】",
        "1. 一比一复刻「视频1」：镜头运动、构图、景别、运镜路径、节奏、场面调度、光影氛围、动作节拍必须对齐参考视频。不要发明新镜头，不要加快或放慢节奏，不要改场景结构。",
    ]
    if products:
        lines.append(
            f"2. 视频里出现的产品必须是{product_ref}中的我们的产品。"
            "外形、比例、颜色、材质、logo、包装必须与产品参考图完全一致。"
            "禁止变形、禁止换色、禁止改比例、禁止换成别的产品、禁止简化细节。"
        )
    else:
        lines.append("2. 必须使用用户提供的产品，禁止改变产品外观、颜色和比例。")
    lines.append(
        "3. 人物必须更换：不得复用视频1中原人物的脸、发型、体型和身份。"
        "服装必须更换：不得复用原视频的衣服款式、颜色和图案。"
    )
    if characters:
        first = products + 1
        last = products + characters
        who = f"图{first}" if characters == 1 else f"图{first}到图{last}"
        lines.append(
            f"4. 新人物外貌必须严格参考{who}。"
            "若参考图能看清衣服，可跟随参考图的衣服；但仍不得穿回视频1原人物的衣服。"
        )
    else:
        lines.append("4. 未提供人物参考图时，生成全新的人物和全新的衣服，与原视频人物明显不同。")
    lines.append("5. 不要出现字幕、水印、logo 贴片，除非产品本身带有标识。")
    return "\n".join(lines)


def cite_media(*, product_count: int, character_count: int, duration: float) -> str:
    products = max(0, int(product_count or 0))
    characters = max(0, int(character_count or 0))
    bits = ["视频1是要一比一复刻的参考片段，时长约 " + f"{max(1, int(round(duration)))} 秒。"]
    if products == 1:
        bits.append("图1是我们的产品，必须原样出现在视频里。")
    elif products > 1:
        bits.append(f"图1到图{products}是我们的产品多角度实拍，必须按这些图还原产品。")
    if characters == 1:
        bits.append(f"图{products + 1}是新人物参考。")
    elif characters > 1:
        bits.append(f"图{products + 1}到图{products + characters}是新人物参考。")
    return " ".join(bits)


def assemble_prompt(
    user_text: str,
    *,
    product_count: int,
    character_count: int,
    duration: float,
    extra: str = "",
) -> str:
    user = str(user_text or "").strip() or DEFAULT_USER_PROMPT
    extra_text = str(extra or "").strip()
    parts = [
        locked_rules(product_count=product_count, character_count=character_count),
        cite_media(product_count=product_count, character_count=character_count, duration=duration),
        "用户要求：",
        user,
    ]
    if extra_text:
        parts.extend(["本段补充：", extra_text])
    return "\n".join(parts).strip()


def public_prompt_help(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    _ = settings
    return {
        "default_user_prompt": DEFAULT_USER_PROMPT,
        "locked_preview": locked_rules(product_count=1, character_count=0),
        "hint": "上面灰色文字会自动带上，不用抄。你只要写想要的效果；产品外观不会按你的提示词去改。",
    }
