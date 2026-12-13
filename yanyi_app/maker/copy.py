"""出商品说明，并一次给出 3 篇口播供挑选。"""

from __future__ import annotations

import random
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from ..errors import SDKError
from . import gateway, prompts, store

RECENT_HOOKS: list[int] = []
RECENT_SCENES: list[int] = []


def _pick(pool: list, recent: list[int], used: list | None = None):
    blocked = used or []
    indices = [i for i, item in enumerate(pool) if item not in blocked]
    if not indices:
        indices = list(range(len(pool)))
    fresh = [i for i in indices if i not in recent]
    chosen = random.choice(fresh or indices)
    recent.append(chosen)
    if len(recent) > max(4, len(pool) - 1):
        recent.pop(0)
    return pool[chosen]


def _image_parts(product: dict[str, Any], limit: int = 3) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    import base64

    mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
    for photo in (product.get("photos") or [])[:limit]:
        path = Path(str(photo.get("path") or ""))
        if not path.is_file() or path.stat().st_size > 1_800_000:
            continue
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        kind = mime.get(path.suffix.lower(), "image/jpeg")
        parts.append({"type": "image_url", "image_url": {"url": f"data:{kind};base64,{data}"}})
    return parts


def _user_content(text: str, images: list[dict[str, Any]]) -> Any:
    if not images:
        return text
    return [{"type": "text", "text": text}, *images]


def compose_notes(product: dict[str, Any]) -> str:
    settings = store.load_settings()
    model = str((settings.get("models") or {}).get("copy") or "gemini-3.7-flash")
    images = _image_parts(product)
    user = "\n".join(filter(None, [
        f"商品名称：{product.get('name') or ''}",
        f"已有说明：{(product.get('notes') or '')[:2000]}" if product.get("notes") else "",
        "请根据名称和产品图写商品说明与卖点清单。",
    ]))
    text = gateway.chat(
        model,
        [
            {"role": "system", "content": prompts.PRODUCT_NOTES_SYSTEM},
            {"role": "user", "content": _user_content(user, images)},
        ],
        temperature=0.4,
        max_tokens=1800,
    ).strip()
    if not text:
        raise SDKError("产品说明生成失败，请重试")
    return text


def write_notes(product_id: str) -> dict[str, Any]:
    product = store.get_product(product_id)
    product["notes"] = compose_notes(product)
    product["updated_at"] = store.now_iso()
    store.upsert_product(product)
    return store.public_product(product)


def write_notes_from_uploads(*, name: str, notes: str, uploads) -> dict[str, str]:
    name = str(name or "").strip()
    if not name:
        raise SDKError("请填写产品名称")
    files = [item for item in (uploads or []) if getattr(item, "filename", "")]
    if not files:
        raise SDKError("请上传产品图后生成说明")
    with TemporaryDirectory() as tmp:
        dest = Path(tmp)
        photos = []
        for index, upload in enumerate(files):
            filename = str(upload.filename or "image.jpg")
            ext = Path(filename).suffix.lower() or ".jpg"
            if ext == ".jpeg":
                ext = ".jpg"
            if ext not in store.IMAGE_EXTS:
                continue
            path = dest / f"{index}{ext}"
            upload.save(path)
            if path.stat().st_size > 20 * 1024 * 1024:
                path.unlink(missing_ok=True)
                raise SDKError("单张图片不能超过 20MB")
            photos.append({"path": str(path), "name": Path(filename).name})
        if not photos:
            raise SDKError("请上传产品图后生成说明")
        text = compose_notes({
            "name": name[:80],
            "notes": str(notes or "").strip()[:8000],
            "photos": photos,
        })
    return {"notes": text}


def _compose_one(product: dict[str, Any], language: str, model: str, images: list[dict[str, Any]], combo: dict[str, Any]) -> dict[str, str]:
    hook = combo["hook"]
    scene = combo["scene"]
    pain = combo["pain"]
    structure = combo["structure"]
    concept = combo["concept"]
    tone = combo.get("tone") or random.choice(prompts.EMOTIONAL_TONES)
    perspective = random.choice(prompts.NARRATIVE_PERSPECTIVES)
    rhythm = random.choice(prompts.NARRATIVE_RHYTHMS)
    system = prompts.build_dialogue_draft_system(
        hook=hook, concept=concept, pain=pain, scene=scene,
        structure=structure, tone=tone, perspective=perspective, rhythm=rhythm,
    )
    user = "\n".join(filter(None, [
        f"目标语言：{language}",
        f"商品名称：{product.get('name') or ''}",
        f"商品说明与卖点：\n{(product.get('notes') or '')[:8000]}",
        "请写一篇可直接配音的八卦偷听体台词。",
    ]))
    draft = gateway.chat(
        model,
        [{"role": "system", "content": system}, {"role": "user", "content": _user_content(user, images)}],
        temperature=0.8,
        max_tokens=2200,
    )
    edited = gateway.chat(
        model,
        [
            {"role": "system", "content": prompts.DIALOGUE_EDIT_SYSTEM},
            {"role": "user", "content": f"目标语言：{language}\n商品说明：\n{(product.get('notes') or '')[:4000]}\n\n初稿：\n{draft}"},
        ],
        temperature=0.3,
        max_tokens=1800,
    ).strip()
    script = edited or draft.strip()
    title = _title_from(script)
    return {"id": store.new_id("d"), "title": title, "script": script, "selected": False}


def _title_from(script: str) -> str:
    for line in str(script or "").splitlines():
        text = re.sub(r"^[AB][:：]\s*", "", line).strip()
        if text:
            return text[:22] + ("…" if len(text) > 22 else "")
    return "文案"


def _run_drafts(film_id: str) -> None:
    try:
        film = store.get_film(film_id)
        product = store.get_product(str(film.get("product_id") or ""))
        if not str(product.get("notes") or "").strip():
            store.patch_film(film_id, message="正在根据产品图生成说明")
            write_notes(str(product.get("id")))
            product = store.get_product(str(product.get("id")))
        settings = store.load_settings()
        model = str((settings.get("models") or {}).get("copy") or "gemini-3.7-flash")
        language = str(film.get("language") or settings.get("language") or "中文")
        images = _image_parts(product, 2)
        used: dict[str, list] = {"hooks": [], "scenes": [], "pains": [], "structures": [], "concepts": []}
        combos = []
        for _ in range(3):
            combo = {
                "hook": _pick(prompts.DIALOGUE_HOOKS, RECENT_HOOKS, used["hooks"]),
                "scene": _pick(prompts.SCENE_BEATS, RECENT_SCENES, used["scenes"]),
                "pain": _pick(prompts.CORE_PAIN_DIRECTIONS, [], used["pains"]),
                "structure": _pick(prompts.STORY_STRUCTURES, [], used["structures"]),
                "concept": _pick(prompts.CONCEPT_ANCHORS, [], used["concepts"]),
                "tone": random.choice(prompts.EMOTIONAL_TONES),
            }
            used["hooks"].append(combo["hook"])
            used["scenes"].append(combo["scene"])
            used["pains"].append(combo["pain"])
            used["structures"].append(combo["structure"])
            used["concepts"].append(combo["concept"])
            combos.append(combo)
        drafts: list[dict[str, Any]] = []
        errors: list[str] = []
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(_compose_one, product, language, model, images, combo) for combo in combos]
            for future in as_completed(futures):
                try:
                    drafts.append(future.result())
                except Exception as exc:
                    errors.append(str(exc))
        if not drafts:
            raise SDKError(errors[0] if errors else "文案生成失败，请检查 API Key 后重试")
        drafts.sort(key=lambda row: row.get("id") or "")
        store.patch_film(film_id, drafts=drafts, busy="", status="drafts", message="文案已生成，请选择一版")
    except Exception as exc:
        store.patch_film(film_id, busy="", status="error", message=str(exc)[:200] or "文案生成失败")


def start_drafts(film_id: str) -> dict[str, Any]:
    film = store.get_film(film_id)
    if film.get("busy"):
        raise SDKError("正在生成中，请稍候")
    store.patch_film(film_id, busy="drafts", status="writing", message="正在生成三版口播文案")
    threading.Thread(target=_run_drafts, args=(film_id,), daemon=True).start()
    return store.public_film(store.get_film(film_id))


def rewind_film(film_id: str, to: str) -> dict[str, Any]:
    film = store.get_film(film_id)
    if film.get("busy"):
        raise SDKError("正在处理，请稍后再返回")
    target = str(to or "").strip()
    if target == "board":
        return store.patch_film(film_id, shots=[], status="drafts", message="可重新编排分镜")
    if target == "drafts":
        drafts = []
        for draft in film.get("drafts") or []:
            row = dict(draft)
            row["selected"] = False
            drafts.append(row)
        return store.patch_film(film_id, drafts=drafts, shots=[], status="idle", message="请选择文案")
    if target == "idle":
        return store.patch_film(film_id, drafts=[], shots=[], status="idle", message="请重新生成文案")
    raise SDKError("不能返回到这一步")


def pick_draft(film_id: str, draft_id: str) -> dict[str, Any]:
    film = store.get_film(film_id)
    found = False
    drafts = []
    for draft in film.get("drafts") or []:
        selected = str(draft.get("id")) == str(draft_id)
        draft["selected"] = selected
        drafts.append(draft)
        if selected:
            found = True
    if not found:
        raise SDKError("没有这篇文案")
    return store.patch_film(film_id, drafts=drafts, status="drafts", message="文案已确认，可编排分镜")
