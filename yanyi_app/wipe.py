"""统一擦除入口：Goodline / 腾讯云 MPS 通道。"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from .errors import SDKError

from .goodline_wipe import wipe_video as goodline_wipe
from .wipe_env import is_goodline_configured, is_tencent_configured


ProgressCallback = Callable[[str, int], None]
CloudTaskCallback = Callable[[str, str], None]
PROVIDER_ORDER = ("goodline", "tencent")
PROVIDER_LABEL = {"goodline": "Goodline", "tencent": "腾讯云"}


def wipe_ready() -> bool:
    return bool(_configured_providers())


def _configured_providers() -> list[str]:
    rows: list[str] = []
    if is_goodline_configured():
        rows.append("goodline")
    if is_tencent_configured():
        rows.append("tencent")
    return rows


def _normalize_choice(preferred: str | None) -> str:
    choice = (preferred or "").strip().lower()
    aliases = {
        "wuhen": "auto",
        "wuhenai": "auto",
        "suyoo": "auto",
        "clipflow": "auto",
        "golden": "goodline",
        "simplemokey": "goodline",
        "monkey": "goodline",
        "tencent": "tencent",
        "tencent_mps": "tencent",
        "mps": "tencent",
        "aliyun": "auto",
        "alibaba": "auto",
        "extract_wipe": "auto",
        "": "auto",
    }
    return aliases.get(choice, choice)


def provider_chain(preferred: str | None = None) -> list[str]:
    """返回去字幕通道尝试顺序。"""
    configured = _configured_providers()
    configured_set = set(configured)
    choice = _normalize_choice(preferred)
    if choice in {"goodline", "tencent"}:
        return [choice] if choice in configured_set else []
    return [name for name in PROVIDER_ORDER if name in configured_set]


def _should_fallback(exc: BaseException) -> bool:
    # 已扣费或源文件不在时不要换通道重跑
    text = str(exc)
    if "待处理文件不存在" in text or "没有可处理的视频文件" in text:
        return False
    if "费用已产生" in text:
        return False
    return True


def _run_provider(
    name: str,
    source: Path,
    *,
    dest_dir: Path | None,
    kind: str,
    method: str | None,
    region: dict[str, float] | None,
    progress_callback: ProgressCallback | None,
    resume_task_id: str | None = None,
    resume_result_url: str | None = None,
    on_cloud_task: CloudTaskCallback | None = None,
) -> Path:
    if name == "goodline":
        wipe_method = (method or "").strip() or ("all_area" if kind == "watermark" else "sel_area")
        return goodline_wipe(
            source,
            dest_dir=dest_dir,
            kind=kind,
            method=wipe_method,
            region=region,
            progress_callback=progress_callback,
            resume_task_id=resume_task_id,
            resume_result_url=resume_result_url,
            on_cloud_task=on_cloud_task,
        )
    if name == "tencent":
        from .eraser.tencent_mps import remove as tencent_remove

        dest = dest_dir or source.parent
        wipe_method = (method or "").strip()
        return tencent_remove(
            source,
            dest,
            mode="subtitle" if kind == "subtitle" else "watermark",
            region=region,
            progress=progress_callback,
            apply_region=wipe_method == "sel_area",
        )
    raise SDKError(f"未知去字幕通道：{name}")


def wipe_video(
    source: Path,
    *,
    dest_dir: Path | None = None,
    kind: str = "subtitle",
    method: str | None = None,
    region: dict[str, float] | None = None,
    progress_callback: ProgressCallback | None = None,
    provider: str | None = None,
    resume_task_id: str | None = None,
    resume_result_url: str | None = None,
    on_cloud_task: CloudTaskCallback | None = None,
) -> Path:
    chain = provider_chain(provider)
    if not chain:
        raise SDKError("去水印/去字幕未就绪：请填写腾讯云 COS，或 Goodline 密钥")
    errors: list[str] = []
    for index, name in enumerate(chain):
        label = PROVIDER_LABEL.get(name, name)
        try:
            if progress_callback and errors:
                progress_callback("uploading", 6)
            return _run_provider(
                name,
                source,
                dest_dir=dest_dir,
                kind=kind,
                method=method,
                region=region,
                progress_callback=progress_callback,
                resume_task_id=resume_task_id,
                resume_result_url=resume_result_url,
                on_cloud_task=on_cloud_task,
            )
        except SDKError as exc:
            errors.append(f"{label}：{exc}")
            if not _should_fallback(exc) or index >= len(chain) - 1:
                if len(errors) == 1:
                    raise
                raise SDKError("去字幕通道均失败。" + " → ".join(errors)) from exc
    raise SDKError("去字幕通道均失败。" + " → ".join(errors))
