"""把选定文案拆成出图出视频用的分镜。"""

from __future__ import annotations

import json
import math
import re
import threading
from typing import Any

from ..errors import SDKError
from . import gateway, prompts, store


def video_duration_spec(model: str) -> dict[str, Any]:
    lower = str(model or "").lower()
    if lower.startswith("grok-imagine"):
        return {"kind": "range", "min": 6, "max": 15}
    if lower.startswith("kling"):
        return {"kind": "range", "min": 3, "max": 15}
    if "hailuo" in lower:
        return {"kind": "discrete", "values": [5, 10]}
    return {"kind": "discrete", "values": [4, 8, 12, 16, 20]}


def nearest_duration(value: float, spec: dict[str, Any]) -> int:
    number = float(value)
    if spec.get("kind") == "range":
        low = int(spec.get("min") or 6)
        high = int(spec.get("max") or 15)
        if not math.isfinite(number):
            return low
        return max(low, min(high, int(round(number))))
    values = [int(item) for item in (spec.get("values") or [8])]
    if not math.isfinite(number):
        return values[0]
    return min(values, key=lambda item: abs(item - number))


def estimate_speech_seconds(lines: str, language: str) -> float:
    text = str(lines or "").strip()
    if not text:
        return 0
    if re.search(r"越南|viet", language or "", re.I):
        return len([part for part in text.split() if part]) / 4
    return len(re.sub(r"\s+", "", text)) / 4.5


def parse_json_array(text: str) -> list:
    source = str(text or "").strip()
    source = re.sub(r"^```(?:json)?\s*", "", source, flags=re.I)
    source = re.sub(r"\s*```$", "", source)
    candidates = [source]
    start, end = source.find("["), source.rfind("]")
    if start >= 0 and end > start:
        candidates.append(source[start:end + 1])
    obj_s, obj_e = source.find("{"), source.rfind("}")
    if obj_s >= 0 and obj_e > obj_s:
        candidates.append(source[obj_s:obj_e + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict):
            for key in ("rows", "storyboard", "shots"):
                if isinstance(parsed.get(key), list):
                    return parsed[key]
            if parsed.get("image_prompt") or parsed.get("img"):
                return [parsed]
    raise SDKError("分镜数据无效，请重新生成")


def selected_script(film: dict[str, Any]) -> str:
    for draft in film.get("drafts") or []:
        if draft.get("selected"):
            return str(draft.get("script") or "").strip()
    drafts = film.get("drafts") or []
    if len(drafts) == 1:
        return str(drafts[0].get("script") or "").strip()
    return ""


def _run_analyze(film_id: str) -> None:
    try:
        film = store.get_film(film_id)
        script = selected_script(film)
        product = store.get_product(str(film.get("product_id") or ""))
        settings = store.load_settings()
        models = settings.get("models") or {}
        model = str(models.get("script") or models.get("copy") or "gemini-3.7-flash")
        spec = video_duration_spec(str(models.get("video") or ""))
        language = str(film.get("language") or "中文")
        style = str(film.get("visual_style") or "真人实拍")
        photos = product.get("photos") or []
        system = prompts.build_storyboard_system(
            language=language,
            style_name=style,
            product_image_count=len(photos),
            duration_spec=spec,
        )
        user = "\n".join(filter(None, [
            f"目标语言：{language}",
            f"画面风格：{style}",
            f"商品名称：{product.get('name') or ''}",
            f"商品说明：\n{(product.get('notes') or '')[:6000]}",
            f"口播台词：\n{script[:12000]}",
            "请输出分镜 JSON 数组。",
        ]))
        raw = gateway.chat(
            model,
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=0.35,
            max_tokens=7000,
            timeout=300.0,
        )
        rows = parse_json_array(raw)
        shots = _normalize(rows, spec, language)
        store.patch_film(film_id, shots=shots, busy="", status="board", message="分镜已完成，可生成视频")
    except Exception as exc:
        store.patch_film(film_id, busy="", status="error", message=str(exc)[:200] or "分镜生成失败")


def start_analyze(film_id: str) -> dict[str, Any]:
    film = store.get_film(film_id)
    if film.get("busy"):
        raise SDKError("正在生成中，请稍候")
    if not selected_script(film):
        raise SDKError("先选出一篇文案")
    store.patch_film(film_id, busy="storyboard", status="storyboard", message="正在拆分镜")
    threading.Thread(target=_run_analyze, args=(film_id,), daemon=True).start()
    return store.public_film(store.get_film(film_id))


def _normalize(rows: list, spec: dict[str, Any], language: str) -> list[dict[str, Any]]:
    if not rows:
        raise SDKError("分镜是空的，请再拆一次")
    shots = []
    for index, row in enumerate(rows[:12]):
        if not isinstance(row, dict):
            continue
        image = str(row.get("image_prompt") or row.get("imagePrompt") or row.get("img") or "").strip()
        video = str(row.get("video_prompt") or row.get("videoPrompt") or row.get("vid") or "").strip()
        if not image or not video:
            continue
        lines = str(row.get("lines") or row.get("dialogue") or "").strip()
        speech = estimate_speech_seconds(lines, language)
        dur = nearest_duration(math.ceil(speech) + 1 if speech > 0 else spec.get("min") or 8, spec)
        use_raw = row.get("use_product", row.get("useProduct", True))
        use_product = not (use_raw in (False, 0, "false", "False"))
        shot_raw = str(row.get("shot") or "A-ROLL").upper()
        shots.append({
            "id": store.new_id("s"),
            "idx": index + 1,
            "shot": "A-ROLL" if "A" in shot_raw else "B-ROLL",
            "dur": dur,
            "lines": lines,
            "overlay": str(row.get("overlay") or "")[:200],
            "img": image[:4000],
            "vid": video[:4000],
            "note": str(row.get("note") or ""),
            "use_product": use_product,
            "image_status": "",
            "video_status": "",
            "image_error": "",
            "video_error": "",
            "image_asset_id": "",
            "video_asset_id": "",
        })
    if len(shots) < 4:
        raise SDKError("分镜太少，请再拆一次")
    for index, shot in enumerate(shots, start=1):
        shot["idx"] = index
    return shots
