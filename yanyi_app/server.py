from __future__ import annotations

import json
import os
import contextlib
import io
import socket
import subprocess
import sys
import tempfile
import threading
import uuid
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from flask import Flask, jsonify, request, send_file, send_from_directory

from .errors import SDKError

from .config import DOWNLOAD_DIR, load_config, resolve_download_dir, save_config
from .douyin import is_douyin_url, normalize_share_line
from .jobs import ACTIVE_PHASES, manager
from .product import DEFAULT_PORT, PRODUCT_NAME, PRODUCT_NAME_EN, PRODUCT_TAGLINE, VERSION
from .service import human_error, VIDEO_SUFFIXES
from .ready_assets import archive_ready_pool, get_ready_asset, import_videos, list_pending_ready_assets, list_ready_assets, mark_ready_asset, pick_videos, pool_epoch, purge_expired_library_assets, reclaim_stale_submitted, remove_ready_asset
from .extract_pool import EXTRACT_DIR, export_extracted, get_extract_batch, get_extracted, list_extracted, start_extract_batch
from .wipe import wipe_ready
from .wipe_env import apply_wipe_env, active_wipe_provider, set_goodline_api_key, wipe_provider_options
from .goodline_wipe import status_summary as goodline_status, quota_status as goodline_quota


from .paths import app_dir, web_dir

WEB_DIR = web_dir()
UPLOAD_DIR = app_dir() / "data" / "uploads"

PHASE_LABELS = {
    "queued": "排队中",
    "paused": "已暂停",
    "preparing": "准备中",
    "extracting": "提取中",
    "wiping": "画面清理中",
    "transcribing": "识别中",
    "translating": "翻译中",
    "dubbing": "配音中",
    "rendering": "合成中",
    "awaiting_edit": "待编辑字幕",
    "succeed": "已完成",
    "failed": "失败",
    "cancelled": "已取消",
}


def _progress_from_job(job: dict | None) -> dict | None:
    if not job:
        return None
    phase = str(job.get("phase") or "")
    percent = int(job.get("percent") or 0)
    return {
        "job_id": job.get("id"),
        "phase": phase,
        "phase_text": PHASE_LABELS.get(phase, phase or "处理中"),
        "percent": max(0, min(100, percent)),
        "message": job.get("message") or "",
        "task_id": job.get("task_id"),
        "running": phase in ACTIVE_PHASES or phase == "queued",
        "paused": phase == "paused",
        "awaiting_edit": phase == "awaiting_edit",
        "failed": phase == "failed",
        "succeed": phase == "succeed",
        "dub_mode": str(job.get("dub_mode") or "").strip().lower(),
        "cancelled": phase == "cancelled",
    }


def _enrich_ready_assets(items: list[dict] | None = None) -> list[dict]:
    """Merge queue progress into ready pool + in-flight wipe jobs not yet in pool."""
    rows = [dict(item) for item in (items if items is not None else list_ready_assets(include_submitted=True))]
    jobs = manager.list_jobs()

    by_id = {str(job.get("id")): job for job in jobs}
    by_asset: dict[str, dict] = {}
    for job in jobs:
        asset_id = str(job.get("ready_asset_id") or "").strip()
        if asset_id:
            by_asset[asset_id] = job

    enriched: list[dict] = []

    epoch = pool_epoch()

    # In-flight (and recent failed) wipe jobs appear first so the dub page shows live progress.
    for job in jobs:
        mode = str(job.get("mode") or "").strip().lower()
        phase = str(job.get("phase") or "")
        if mode != "wipe":
            continue
        if phase in {"succeed", "cancelled"}:
            continue
        created = str(job.get("created_at") or "")
        if epoch and created and created < epoch:
            continue
        if phase == "failed":
            created = str(job.get("created_at") or "")
            try:
                age = datetime.now() - datetime.fromisoformat(created)
                if age.total_seconds() > 40 * 60:
                    continue
            except ValueError:
                continue
        progress = _progress_from_job(job) or {}
        enriched.append(
            {
                "id": f"job-{job.get('id')}",
                "name": job.get("task_name") or job.get("label") or "画面清理任务",
                "status": "failed" if phase == "failed" else "wiping",
                "virtual": True,
                "job_id": job.get("id"),
                "created_at": job.get("created_at") or "",
                "progress": progress,
                "percent": progress.get("percent", 0),
                "phase": phase,
                "phase_text": progress.get("phase_text"),
                "message": progress.get("message") or job.get("error") or "",
                "dub_mode": str(job.get("dub_mode") or "").strip().lower(),
            }
        )

    for item in rows:
        row = dict(item)
        status = str(row.get("status") or "ready")
        job = by_id.get(str(row.get("dub_job_id") or "")) or by_asset.get(str(row.get("id") or ""))
        progress = _progress_from_job(job)
        if progress:
            row["progress"] = progress
            row["percent"] = progress.get("percent", 0)
            row["phase"] = progress.get("phase")
            row["phase_text"] = progress.get("phase_text")
            row["message"] = progress.get("message") or ""
            if progress.get("running") and status in {"ready", "submitted"}:
                row["status"] = "dubbing" if str(job.get("mode") or "") != "wipe" else "wiping"
            elif progress.get("paused") and status in {"ready", "submitted"}:
                row["status"] = "paused"
                row["phase_text"] = "已暂停"
            elif progress.get("awaiting_edit"):
                row["status"] = "awaiting_edit"
                row["phase_text"] = "待编辑字幕"
            elif progress.get("succeed") and status == "submitted":
                row["status"] = "dubbed"
            elif progress.get("failed") and status in {"submitted", "dubbing"}:
                row["status"] = "failed"
            elif progress.get("cancelled") and status in {"submitted", "dubbing"}:
                row["status"] = "ready"
                row["phase_text"] = "已取消"
        elif status == "submitted":
            row["phase_text"] = "已提交"
            row["percent"] = row.get("percent") or 0
        elif status == "dubbed":
            row["phase_text"] = "配音完成"
            row["percent"] = 100
        elif status == "failed":
            row["phase_text"] = "失败"
        row["has_srt"] = bool(_local_srt_path(row.get("files") or []))
        if job:
            job_mode = str(job.get("dub_mode") or "").strip().lower()
            if job_mode in {"auto", "manual"}:
                row["dub_mode"] = job_mode
        enriched.append(row)

    return enriched


def _reclaim_ready_pool() -> None:
    jobs = manager.list_jobs()
    reclaim_stale_submitted(jobs, set())


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def _safe_import_path(raw: str) -> Path:
    path = Path(str(raw or "")).expanduser().resolve()
    roots = [EXTRACT_DIR, UPLOAD_DIR, DOWNLOAD_DIR]
    if not path.is_file():
        raise SDKError("视频文件不存在")
    if path.suffix.lower() not in VIDEO_SUFFIXES:
        raise SDKError(f"不支持的文件类型：{path.name}")
    if not any(_is_under(path, root) for root in roots):
        raise SDKError("只能导入本程序提取或上传目录中的视频")
    return path


def _local_video_path(paths: list) -> Path | None:
    for raw in paths or []:
        path = Path(str(raw))
        if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES:
            return path
    return None


def _local_srt_path(paths: list) -> Path | None:
    video: Path | None = None
    for raw in paths or []:
        path = Path(str(raw))
        if path.is_file() and path.suffix.lower() == ".srt":
            return path
        if video is None and path.suffix.lower() in VIDEO_SUFFIXES:
            video = path
    if video is None:
        return None
    stem = video.stem
    candidates = [video.with_suffix(".srt"), video.parent / "srt" / f"{stem}.srt"]
    srt_dir = video.parent / "srt"
    if srt_dir.is_dir():
        candidates.extend(sorted(srt_dir.glob(f"{stem}*.srt")))
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _ready_asset_video(asset: dict) -> Path | None:
    """配音完成后优先返回成片（asset.files），其次才是去字幕原片（asset.path）。"""
    local = _local_video_path(asset.get("files") or [])
    if local:
        return local
    path = Path(str(asset.get("path") or ""))
    if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES:
        return path
    return None


def _mask_key(key: str) -> str:
    key = (key or "").strip()
    if len(key) < 8:
        return ""
    return f"{key[:3]}········{key[-4:]}"


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _local_dub_status(config: dict) -> dict:
    """配音线路自检；依赖未安装等异常时降级为不可用状态而非 500。"""
    try:
        from .local_dub import local_dub_status

        return local_dub_status(config)
    except Exception as exc:
        return {
            "ready": False,
            "missing": [],
            "ffmpeg": False,
            "has_deepseek_key": bool(str(config.get("deepseek_api_key") or "").strip()),
            "has_dashscope_key": bool(str(config.get("dashscope_api_key") or "").strip()),
            "has_azure_key": bool(
                str(config.get("azure_speech_key") or "").strip()
                and str(config.get("azure_speech_region") or "").strip()
            ),
            "has_cos": bool(
                str(config.get("cos_secret_id") or "").strip()
                and str(config.get("cos_secret_key") or "").strip()
                and str(config.get("cos_bucket") or "").strip()
            ),
            "target_langs": [],
            "error": str(exc),
        }


def _guess_target_lang(item: dict) -> str:
    target = str(item.get("target_lang") or "").strip().lower()
    if target:
        return target
    for raw in item.get("files") or []:
        parts = Path(str(raw)).name.lower().split(".")
        if len(parts) < 2:
            continue
        code = parts[-2].split("_", 1)[0]
        if len(code) == 2 and code.isalpha():
            return code
    return ""


def _dubbed_view(item: dict) -> dict:
    """配音完成的素材 → 任务中心展示用的成片卡片。"""
    from .local_dub.languages import get as _get_lang

    files = item.get("files") or []
    target = _guess_target_lang(item)
    try:
        lang_text = _get_lang(target).get("display") if target else ""
    except Exception:
        lang_text = ""
    asset_id = str(item.get("id") or "")
    video = _ready_asset_video(item)
    size = 0
    try:
        if video:
            size = int(video.stat().st_size)
    except OSError:
        size = 0
    return {
        "id": asset_id,
        "task_id": asset_id,
        "name": item.get("name") or "未命名成片",
        "status": "succeed",
        "status_text": "已完成",
        "source_lang": item.get("source_lang") or "",
        "target_lang": target,
        "source_lang_text": "中文",
        "target_lang_text": lang_text or target or "-",
        "preview": f"/api/ready-assets/{asset_id}/media" if asset_id else "",
        "files": files,
        "size": size,
        "running": False,
        "created_at": item.get("dubbed_at") or item.get("created_at") or "",
        "cost": item.get("cost") or {},
        "cost_text": ((item.get("cost") or {}).get("total_text") or ""),
        "has_srt": bool(_local_srt_path(files)),
    }


def _stats(tasks: list[dict]) -> dict[str, int]:
    total = len(tasks)
    succeed = sum(1 for item in tasks if (item.get("status") or "succeed") == "succeed")
    failed = sum(1 for item in tasks if item.get("status") == "failed")
    return {"total": total, "running": 0, "succeed": succeed, "failed": failed}


def _reveal_paths(paths: list[Path]) -> None:
    files = [Path(path) for path in paths if path]
    if not files:
        return
    first = files[0]
    folder = first.parent if first.is_file() else first
    try:
        if sys.platform.startswith("win"):
            if len(files) == 1 and first.is_file():
                subprocess.Popen(["explorer", "/select,", str(first)])
            else:
                os.startfile(folder)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            if len(files) == 1 and first.is_file():
                subprocess.Popen(["open", "-R", str(first)])
            else:
                subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except OSError:
        pass


def create_app() -> Flask:
    canvas_enabled = os.environ.get("YANYI_ENABLE_CANVAS", "1").strip().lower() not in {"0", "false", "no", "off"}
    apply_wipe_env()
    startup = load_config()
    # 旧配置若还选着无痕，启动时改回自动
    if str(startup.get("wipe_provider") or "").strip().lower() in {"wuhen", "wuhenai", "suyoo", "clipflow"}:
        startup["wipe_provider"] = "auto"
        save_config(startup)
    if str(startup.get("wipe_provider") or "").strip():
        os.environ.setdefault("WIPE_PROVIDER", str(startup["wipe_provider"]))
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024 * 1024

    @app.errorhandler(413)
    def _too_large(_exc):
        return jsonify({"error": "文件过大：单个视频上限 2GB，请压缩或截短后再试。"}), 413

    # 本机接口访问保护：仅允许本机回环地址的 Host / Origin，阻断 DNS 重绑定与跨站请求
    _LOCAL_HOSTS = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}

    def _host_ok(host: str) -> bool:
        host = (host or "").strip().lower()
        if not host:
            return False
        if host.startswith("["):  # IPv6 形如 [::1]:5000
            host = host[1:].split("]", 1)[0]
        else:
            host = host.split(":", 1)[0]
        if host in _LOCAL_HOSTS:
            return True
        try:
            import ipaddress

            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    @app.before_request
    def _local_only():
        if not _host_ok(request.host or ""):
            return jsonify({"error": "仅允许本机访问"}), 403
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = (request.headers.get("Origin") or "").strip()
            if origin:
                try:
                    origin_host = urlparse(origin).netloc or ""
                except ValueError:
                    origin_host = ""
                if not _host_ok(origin_host):
                    return jsonify({"error": "跨站请求被拒绝"}), 403
        return None

    @app.get("/")
    def index():
        markup = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        markup = markup.replace("<body ", f'<body data-canvas-enabled="{int(canvas_enabled)}" ', 1)
        return app.response_class(markup, mimetype="text/html")

    @app.get("/assets/<path:filename>")
    def assets(filename: str):
        return send_from_directory(WEB_DIR, filename)

    @app.after_request
    def _no_store(resp):
        path = request.path or ""
        if path == "/" or path.startswith("/assets/"):
            resp.headers["Cache-Control"] = "no-store, max-age=0"
            resp.headers["Pragma"] = "no-cache"
        return resp

    @app.get("/api/bootstrap")
    def bootstrap():
        config = load_config()
        _reclaim_ready_pool()
        from .billing import rates_from_config
        from .operator import public_status

        op = public_status(config)
        keys_open = bool(op.get("unlocked"))
        # 成片库要看全部已配音结果。archived 只是把旧批从「当前配音素材池」藏起来，
        # 不能把已经做完的成片从成品库抹掉（恢复旧任务跑完后会整批消失）。
        purge_expired_library_assets()
        dubbed = [
            _dubbed_view(item)
            for item in list_ready_assets(include_submitted=True, include_archived=True)
            if str(item.get("status") or "") == "dubbed" and _local_video_path(item.get("files") or [])
        ]
        dubbed.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
        payload = {
                "features": {"canvas": canvas_enabled},
                "product": {
                    "name": PRODUCT_NAME,
                    "name_en": PRODUCT_NAME_EN,
                    "tagline": PRODUCT_TAGLINE,
                    "version": VERSION,
                },
                "download_dir": str(resolve_download_dir(config.get("download_dir"))),
                "defaults": {
                    "erase_original_subtitle": bool(config.get("erase_original_subtitle", True)),
                    "subtitle_pos_y": float(config.get("subtitle_pos_y") or 0.2),
                    "douyin_wipe": bool(config.get("douyin_wipe", True)),
                    "wipe_provider": str(config.get("wipe_provider") or "auto"),
                    "wipe_watermark": False,
                    "wipe_mode": str(config.get("wipe_mode") or "sel_area"),
                    "wipe_region": config.get("wipe_region") or None,
                    "dub_source_lang": config.get("dub_source_lang") or config.get("source_lang") or "zh",
                    "dub_target_lang": config.get("dub_target_lang") or config.get("target_lang") or "vi",
                    "dub_add_subtitle": bool(config.get("dub_add_subtitle", True)),
                    "dub_auto_download": bool(config.get("dub_auto_download", True)),
                    "local_dub_voice_gender": str(config.get("local_dub_voice_gender") or "auto"),
                    "azure_voice_pack": str(config.get("azure_voice") or config.get("azure_voice_pack") or "auto"),
                    "azure_voice": str(config.get("azure_voice") or config.get("azure_voice_pack") or "auto"),
                    "dub_mode": str(config.get("dub_mode") or "auto"),
                },
                "operator": op,
                "billing_rates": rates_from_config(config),
                "local_dub": _local_dub_status(config),
                "goodline_wipe": goodline_status(),
                "goodline": goodline_quota(),
                "wipe_ready": wipe_ready(),
                "wipe_provider": active_wipe_provider(),
                "wipe_provider_choice": str(config.get("wipe_provider") or "auto"),
                "wipe_provider_options": wipe_provider_options(),
                "tasks": dubbed,
                "stats": _stats(dubbed),
                "queue": manager.snapshot(),
                "ready_assets": _enrich_ready_assets(),
                "max_concurrent": 4,
                "upstream_concurrent_note": "本机同时最多 4 路并发",
            }
        if keys_open:
            payload.update(
                {
                    "deepseek_key_masked": _mask_key(str(config.get("deepseek_api_key") or "")),
                    "dashscope_key_masked": _mask_key(str(config.get("dashscope_api_key") or "")),
                    "azure_key_masked": _mask_key(str(config.get("azure_speech_key") or "")),
                    "azure_speech_region": str(config.get("azure_speech_region") or ""),
                    "cos_configured": bool(config.get("cos_secret_id") and config.get("cos_secret_key") and config.get("cos_bucket")),
                    "cos_bucket": str(config.get("cos_bucket") or ""),
                    "cos_region": str(config.get("cos_region") or ""),
                }
            )
        else:
            payload.update(
                {
                    "deepseek_key_masked": "",
                    "dashscope_key_masked": "",
                    "azure_key_masked": "",
                    "azure_speech_region": "",
                    "cos_configured": bool(
                        str(config.get("cos_secret_id") or "").strip()
                        and str(config.get("cos_secret_key") or "").strip()
                        and str(config.get("cos_bucket") or "").strip()
                    ),
                    "cos_bucket": "",
                    "cos_region": "",
                    "keys_locked": True,
                }
            )
        return jsonify(payload)

    @app.post("/api/settings")
    def save_settings():
        data = request.get_json(force=True, silent=True) or {}
        config = load_config()
        from .operator import assert_can_edit_keys, public_status

        secret_fields = (
            "goodline_api_key",
            "deepseek_api_key",
            "dashscope_api_key",
            "azure_speech_key",
            "azure_speech_region",
            "cos_secret_id",
            "cos_secret_key",
            "cos_bucket",
            "cos_region",
            "billing_rates",
        )
        if any(field in data for field in secret_fields):
            try:
                assert_can_edit_keys(config)
            except SDKError as exc:
                return jsonify({"error": str(exc)}), 400
        persist_fields: set[str] = set()
        goodline_key = str(data.get("goodline_api_key") or "").strip()
        if goodline_key and "·" not in goodline_key and "•" not in goodline_key:
            if not goodline_key.upper().startswith("GOLDEN_"):
                # 允许用户只贴后缀；统一补上文档里的前缀风格
                if goodline_key.upper().startswith("GOLDEN"):
                    # 兼容漏掉下划线的 GOLDENxxx，避免出现 GOLDEN_GOLDENxxx
                    goodline_key = "GOLDEN_" + goodline_key[6:].lstrip("_")
                else:
                    goodline_key = f"GOLDEN_{goodline_key.lstrip('_')}"
            if goodline_key != "GOLDEN_":  # 只有前缀没有后缀视为无效输入，不保存
                config["goodline_api_key"] = goodline_key
                persist_fields.add("goodline_api_key")
        elif "goodline_api_key" in data and not goodline_key:
            # 显式传空串表示清除已保存的密钥
            config["goodline_api_key"] = ""
            persist_fields.add("goodline_api_key")
        provider = str(data.get("wipe_provider") or "").strip().lower()
        if provider in {"wuhen", "wuhenai", "suyoo", "clipflow"}:
            provider = "auto"
        if provider in {"auto", "goodline", "tencent"}:
            config["wipe_provider"] = provider
            os.environ["WIPE_PROVIDER"] = provider
        deepseek_key = str(data.get("deepseek_api_key") or "").strip()
        if deepseek_key and "·" not in deepseek_key and "•" not in deepseek_key:
            config["deepseek_api_key"] = deepseek_key
            persist_fields.add("deepseek_api_key")
        elif "deepseek_api_key" in data and not deepseek_key:
            # 显式传空串表示清除已保存的密钥
            config["deepseek_api_key"] = ""
            persist_fields.add("deepseek_api_key")
        for secret_field in ("dashscope_api_key", "azure_speech_key"):
            secret_val = str(data.get(secret_field) or "").strip()
            if secret_val and "·" not in secret_val and "•" not in secret_val:
                config[secret_field] = secret_val
                persist_fields.add(secret_field)
            elif secret_field in data and not secret_val:
                config[secret_field] = ""
                persist_fields.add(secret_field)
        if "azure_speech_region" in data:
            config["azure_speech_region"] = str(data.get("azure_speech_region") or "").strip()
            persist_fields.add("azure_speech_region")
        if str(data.get("local_dub_voice_gender") or "").strip().lower() in {"auto", "female", "male"}:
            config["local_dub_voice_gender"] = str(data.get("local_dub_voice_gender") or "").strip().lower()
        if str(data.get("azure_voice_pack") or "").strip().lower() in {"multilingual", "native"}:
            config["azure_voice_pack"] = str(data.get("azure_voice_pack") or "").strip().lower()
        if "azure_voice" in data:
            config["azure_voice"] = str(data.get("azure_voice") or "auto").strip() or "auto"
        if data.get("download_dir"):
            config["download_dir"] = str(data["download_dir"]).strip()
        for field in ("erase_original_subtitle", "douyin_wipe", "dub_add_subtitle", "dub_auto_download"):
            if field in data:
                config[field] = bool(data[field])
        for field in ("dub_source_lang", "dub_target_lang"):
            if data.get(field):
                config[field] = str(data[field]).strip()
        if str(data.get("dub_mode") or "").strip().lower() in {"auto", "manual"}:
            config["dub_mode"] = str(data.get("dub_mode") or "").strip().lower()
        if data.get("wipe_mode") in {"sel_area", "all_area"}:
            config["wipe_mode"] = data["wipe_mode"]
        region = data.get("wipe_region")
        if isinstance(region, dict):
            try:
                config["wipe_region"] = {
                    key: max(0.0, min(1.0, float(region.get(key, 0))))
                    for key in ("x", "y", "w", "h")
                }
            except (TypeError, ValueError):
                pass
        if "subtitle_pos_y" in data:
            try:
                config["subtitle_pos_y"] = max(0.0, min(1.0, float(data["subtitle_pos_y"])))
            except (TypeError, ValueError):
                pass
        for cos_field in ("cos_secret_id", "cos_secret_key", "cos_bucket", "cos_region"):
            if cos_field in data:
                val = str(data[cos_field] or "").strip()
                if val and "·" not in val and "•" not in val:
                    config[cos_field] = val
                elif not val:
                    config[cos_field] = ""
        # 兼容旧前端残留字段：engine/dub_engine 统一视为本地，云端字段直接忽略
        save_config(config, persist_fields=persist_fields)
        # 必须先落盘再写进程环境：否则 save_config 会把刚写入 env 的新密钥误判为环境注入并还原旧值
        if "goodline_api_key" in persist_fields:
            set_goodline_api_key(str(config.get("goodline_api_key") or ""))
        op = public_status(config)
        return jsonify(
            {
                "ok": True,
                "operator": op,
                "deepseek_key_masked": _mask_key(str(config.get("deepseek_api_key") or "")) if op.get("unlocked") else "",
                "dashscope_key_masked": _mask_key(str(config.get("dashscope_api_key") or "")) if op.get("unlocked") else "",
                "azure_key_masked": _mask_key(str(config.get("azure_speech_key") or "")) if op.get("unlocked") else "",
                "azure_speech_region": str(config.get("azure_speech_region") or "") if op.get("unlocked") else "",
                "local_dub": _local_dub_status(config),
                "goodline_wipe": goodline_status(),
                "wipe_provider": active_wipe_provider(),
                "wipe_provider_choice": str(config.get("wipe_provider") or "auto"),
                "wipe_ready": wipe_ready(),
            }
        )

    def _bool(name: str, default: bool = False) -> bool:
        raw = request.form.get(name)
        if raw is None:
            return default
        return str(raw).lower() in {"1", "true", "on", "yes"}

    def _float(name: str, default: float) -> float:
        raw = request.form.get(name)
        if raw is None or str(raw).strip() == "":
            return default
        try:
            return max(0.0, min(1.0, float(raw)))
        except ValueError:
            return default

    def _wipe_region() -> dict[str, float]:
        default = {"x": 0.0, "y": 0.78, "w": 1.0, "h": 0.18}
        raw = (request.form.get("wipe_region") or "").strip()
        if not raw:
            return default
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return default
        if not isinstance(data, dict):
            return default
        try:
            x = max(0.0, min(1.0, float(data.get("x", 0))))
            y = max(0.0, min(1.0, float(data.get("y", 0.78))))
            w = max(0.02, min(1.0, float(data.get("w", 1))))
            h = max(0.02, min(1.0, float(data.get("h", 0.18))))
        except (TypeError, ValueError):
            return default
        if x + w > 1.0:
            w = max(0.05, 1.0 - x)
        if y + h > 1.0:
            y = max(0.0, 1.0 - h)
        return {"x": x, "y": y, "w": w, "h": h}

    def _task_name(prefix: str | None, source: str) -> str:
        if source.startswith("http://") or source.startswith("https://"):
            stem = Path(urlparse(source).path).stem or "链接视频"
        else:
            stem = Path(source).stem or "视频"
        prefix = (prefix or "").strip()
        return f"{prefix} · {stem}" if prefix else stem

    @app.post("/api/translate")
    @app.post("/api/batch")
    def translate():
        config = load_config()
        mode = (request.form.get("mode") or "wipe").strip() or "wipe"
        if mode in {"extract_wipe", "wipe"}:
            mode = "wipe"
        elif mode != "wipe":
            # 云端 translate 已下线：旧前端/脚本误发 translate 时自动按 wipe 处理
            mode = "wipe"
        douyin_wipe = _bool("douyin_wipe", bool(config.get("douyin_wipe", True)))
        prefix = (request.form.get("task_name") or "").strip() or None
        wipe_mode = (request.form.get("wipe_mode") or "sel_area").strip().lower()
        if wipe_mode not in {"sel_area", "all_area"}:
            wipe_mode = "sel_area"
        wipe_dub_mode = str(request.form.get("dub_mode") or "").strip().lower()
        if wipe_dub_mode not in {"auto", "manual"}:
            wipe_dub_mode = ""
        payload = {
            "add_subtitle": _bool("add_subtitle", True),
            "erase_original_subtitle": _bool("erase_original_subtitle", True),
            "subtitle_pos_y": _float("subtitle_pos_y", 0.2),
            "douyin_wipe": douyin_wipe,
            "mode": mode,
            "wipe_mode": wipe_mode,
            "wipe_region": _wipe_region(),
            "wipe_provider": (request.form.get("wipe_provider") or config.get("wipe_provider") or "auto").strip().lower(),
            "auto_dub": _bool("auto_dub", False),
            "dub_mode": wipe_dub_mode,
        }
        items: list[tuple[dict, Path | None]] = []
        enqueue_ok = False
        temp_uploads: list[Path] = []
        try:
            uploads = list(request.files.getlist("files"))
            single = request.files.get("file")
            if single and single.filename:
                # 去重：前端可能同时填 file 与 files[0]（同一文件），避免重复入队
                seen_names = {(s.filename, s.content_length) for s in uploads if s and s.filename}
                if (single.filename, single.content_length) not in seen_names:
                    uploads.append(single)
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            for storage in uploads:
                if not storage or not storage.filename:
                    continue
                suffix = Path(storage.filename).suffix.lower()
                if suffix and suffix not in VIDEO_SUFFIXES:
                    raise SDKError(f"不支持的文件类型：{storage.filename}（仅支持 {sorted(VIDEO_SUFFIXES)}）")
                upload_path = UPLOAD_DIR / f"{uuid.uuid4().hex[:8]}_{Path(storage.filename).name}"
                storage.save(upload_path)
                temp_uploads.append(upload_path)
                item = dict(payload)
                item["file_path"] = str(upload_path)
                item["task_name"] = _task_name(prefix, storage.filename)
                items.append((item, upload_path))

            for raw in request.form.getlist("local_path"):
                path = _safe_import_path(raw)
                item = dict(payload)
                item["file_path"] = str(path)
                item["task_name"] = _task_name(prefix, path.name)
                # 已有本地文件不是本次上传的临时文件，失败时不得删除
                items.append((item, None))

            url_text = (request.form.get("urls") or request.form.get("url") or "").strip()
            for raw in url_text.splitlines():
                url = normalize_share_line(raw)
                if not url:
                    continue
                item = dict(payload)
                item["url"] = url
                item["task_name"] = _task_name(prefix, url)
                items.append((item, None))

            if not items:
                raise SDKError("请选择要译制的视频，或粘贴一条及以上链接。")

            if mode == "wipe":
                prefer = str(payload.get("wipe_provider") or config.get("wipe_provider") or "auto").strip().lower()
                if prefer in {"wuhen", "wuhenai", "suyoo", "clipflow"}:
                    prefer = "auto"
                if prefer in {"auto", "goodline", "tencent"}:
                    # 本批任务按选择走；同时写入配置方便下次默认
                    if prefer != str(config.get("wipe_provider") or "auto"):
                        config["wipe_provider"] = prefer
                        os.environ["WIPE_PROVIDER"] = prefer
                        save_config(config)
                if not active_wipe_provider(None if prefer == "auto" else prefer):
                    raise SDKError(
                        "画面清理服务未就绪：请填写腾讯云 COS，或 Goodline 密钥。"
                    )
                for item, _ in items:
                    item["mode"] = "wipe"
                    item["wipe_provider"] = prefer
                    item["wipe_watermark"] = False
                    item["douyin_wipe"] = False
                    item["auto_dub"] = _bool("auto_dub", False)
                    dub_mode = str(request.form.get("dub_mode") or payload.get("dub_mode") or "").strip().lower()
                    if dub_mode not in {"auto", "manual"}:
                        dub_mode = ""
                    item["dub_mode"] = dub_mode
                    item["erase_original_subtitle"] = _bool("erase_original_subtitle", True)
                want_archive = _bool("archive_pool")
            elif douyin_wipe and any(is_douyin_url(str(item.get("url") or "")) for item, _ in items):
                if not wipe_ready():
                    raise SDKError("画面清理需要腾讯云 COS 或 Goodline 密钥，请在设置中配置。")
                want_archive = False
            else:
                want_archive = False

            queue = manager.enqueue_translate(items)
            enqueue_ok = True
            # 入队成功后再归档：失败也归档会让素材在列表隐藏、用户以为丢了
            if mode == "wipe" and want_archive and queue.get("enqueued", 0) > 0:
                with contextlib.suppress(Exception):
                    archive_ready_pool()
            return jsonify(
                {
                    "ok": True,
                    "queue": queue,
                    "enqueued": queue.get("enqueued", len(items)),
                    "skipped": queue.get("skipped", 0),
                }
            )
        except Exception as exc:
            # 校验失败时只清理本次请求刚写入的临时上传，绝不删用户原视频。
            if not enqueue_ok:
                try:
                    registered = manager.claimed_uploads()
                except Exception:
                    registered = set()
                for upload_path in temp_uploads:
                    if str(upload_path) not in registered:
                        with contextlib.suppress(OSError):
                            Path(upload_path).unlink(missing_ok=True)
            return jsonify({"error": human_error(exc)}), 400

    @app.get("/api/job")
    def job():
        return jsonify({"queue": manager.snapshot(), "goodline": goodline_quota()})

    @app.post("/api/tasks/<task_id>/refresh")
    def refresh_task(task_id: str):
        return jsonify({"error": "云端任务已下线，请到「本地配音」用本地配音。"}), 410

    @app.post("/api/tasks/<task_id>/wait")
    def wait_task(task_id: str):
        return jsonify({"error": "云端任务已下线。"}), 410

    @app.post("/api/tasks/<task_id>/download")
    def download_task(task_id: str):
        return jsonify({"error": "云端任务已下线。"}), 410

    @app.delete("/api/tasks/<task_id>")
    def delete_task(task_id: str):
        return jsonify({"error": "云端任务已下线。", "tasks": [], "stats": _stats([])}), 410

    @app.post("/api/tasks/clear")
    def clear_task_history():
        return jsonify({"ok": True, "removed": 0, "tasks": [], "stats": _stats([])})

    @app.post("/api/open-downloads")
    def open_downloads():
        try:
            config = load_config()
            path = resolve_download_dir(config.get("download_dir"))
            path.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            return jsonify({"error": f"下载目录不可用：{exc}"}), 500
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except Exception:
            webbrowser.open(path.as_uri())
        return jsonify({"ok": True, "path": str(path)})

    @app.post("/api/extract/start")
    def extract_start():
        data = request.get_json(silent=True) or {}
        text = str(data.get("text") or data.get("urls") or "")
        try:
            return jsonify(start_extract_batch(text))
        except SDKError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get("/api/extract/status/<batch_id>")
    def extract_status(batch_id: str):
        batch = get_extract_batch(batch_id)
        if not batch:
            return jsonify({"error": "提取任务不存在"}), 404
        return jsonify(batch)

    @app.get("/api/extract/items")
    def extract_items():
        return jsonify({"items": list_extracted()})

    @app.get("/api/extract/media/<item_id>")
    def extract_media(item_id: str):
        item = get_extracted(item_id)
        if not item:
            return jsonify({"error": "提取记录不存在"}), 404
        path = Path(str(item.get("path") or ""))
        if not path.is_file():
            return jsonify({"error": "视频文件丢失"}), 404
        as_attachment = str(request.args.get("download") or "0") in {"1", "true", "yes"}
        return send_file(
            path,
            mimetype="video/mp4",
            as_attachment=as_attachment,
            download_name=path.name if as_attachment else None,
            conditional=True,
            max_age=0,
        )

    @app.post("/api/extract/export")
    def extract_export():
        data = request.get_json(silent=True) or {}
        ids = data.get("ids") or data.get("id") or []
        if isinstance(ids, str):
            ids = [ids]
        if not isinstance(ids, list):
            return jsonify({"error": "先勾选要下载的视频"}), 400
        reveal = str(data.get("reveal") if data.get("reveal") is not None else "1").lower() not in {"0", "false", "no"}
        try:
            config = load_config()
            dest = resolve_download_dir(config.get("download_dir"))
            result = export_extracted(ids, dest)
        except SDKError as exc:
            return jsonify({"error": str(exc)}), 400
        except OSError as exc:
            return jsonify({"error": f"保存失败：{exc}"}), 500
        if reveal:
            _reveal_paths([Path(str(row.get("path") or "")) for row in result.get("saved") or []])
        return jsonify(result)

    def _ready_dub_mode(raw: Any) -> str:
        mode = str(raw or "").strip().lower()
        return mode if mode in {"auto", "manual"} else ""

    @app.get("/api/ready-assets")
    def ready_assets():
        _reclaim_ready_pool()
        return jsonify({"items": _enrich_ready_assets(), "goodline": goodline_quota()})

    @app.post("/api/ready-assets/pick")
    def pick_ready_assets():
        data = request.get_json(silent=True) or {}
        dub_mode = _ready_dub_mode(data.get("dub_mode") or data.get("mode"))
        try:
            paths = pick_videos()
            if not paths:
                return jsonify(
                    {
                        "ok": True,
                        "cancelled": True,
                        "added": 0,
                        "items": _enrich_ready_assets(),
                    }
                )
            added = import_videos(paths, dub_mode=dub_mode, source="upload")
            return jsonify(
                {
                    "ok": True,
                    "cancelled": False,
                    "added": len(added),
                    "items": _enrich_ready_assets(),
                }
            )
        except SDKError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    @app.post("/api/ready-assets/import")
    def import_ready_assets():
        dub_mode = _ready_dub_mode(request.form.get("dub_mode") or request.form.get("mode"))
        source = str(request.form.get("source") or "").strip()
        if request.is_json:
            body = request.get_json(silent=True) or {}
            if not dub_mode:
                dub_mode = _ready_dub_mode(body.get("dub_mode") or body.get("mode"))
            if not source:
                source = str(body.get("source") or "").strip()
        source = source or "upload"
        temp_uploads: list[Path] = []
        try:
            paths: list[Path] = []
            uploads = list(request.files.getlist("files"))
            single = request.files.get("file")
            if single and single.filename:
                seen_names = {(s.filename, s.content_length) for s in uploads if s and s.filename}
                if (single.filename, single.content_length) not in seen_names:
                    uploads.append(single)
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            for storage in uploads:
                if not storage or not storage.filename:
                    continue
                suffix = Path(storage.filename).suffix.lower()
                if suffix and suffix not in VIDEO_SUFFIXES:
                    raise SDKError(f"不支持的文件类型：{storage.filename}（仅支持 {sorted(VIDEO_SUFFIXES)}）")
                upload_path = UPLOAD_DIR / f"{uuid.uuid4().hex[:8]}_{Path(storage.filename).name}"
                storage.save(upload_path)
                temp_uploads.append(upload_path)
                paths.append(upload_path)
            for raw in request.form.getlist("local_path"):
                paths.append(_safe_import_path(raw))
            added = import_videos(paths, dub_mode=dub_mode, source=source)
            return jsonify(
                {
                    "ok": True,
                    "added": len(added),
                    "items": _enrich_ready_assets(),
                }
            )
        except SDKError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400
        finally:
            for upload_path in temp_uploads:
                with contextlib.suppress(OSError):
                    Path(upload_path).unlink(missing_ok=True)

    @app.delete("/api/ready-assets/<asset_id>")
    def delete_ready_asset(asset_id: str):
        delete_file = str(request.args.get("delete_file") or "0") in {"1", "true", "yes"}
        asset = get_ready_asset(asset_id)
        job_id = str((asset or {}).get("dub_job_id") or request.args.get("job_id") or "").strip()
        if job_id:
            try:
                manager.discard_job(job_id)
            except SDKError as exc:
                return jsonify({"error": str(exc)}), 400
        ok = remove_ready_asset(asset_id, delete_file=delete_file)
        if not ok and not job_id:
            return jsonify({"error": "素材不存在或已删除"}), 404
        return jsonify({"ok": True, "items": _enrich_ready_assets(), "queue": manager.snapshot()})

    @app.get("/api/ready-assets/<asset_id>/media")
    def ready_asset_media(asset_id: str):
        asset = get_ready_asset(asset_id)
        if not asset:
            return jsonify({"error": "素材不存在"}), 404
        path = _ready_asset_video(asset)
        if not path:
            return jsonify({"error": "素材文件丢失"}), 404
        as_attachment = str(request.args.get("download") or "0") in {"1", "true", "yes"}
        suffix = path.suffix.lower()
        mime = "video/mp4" if suffix in {".mp4", ".m4v", ".mov"} else None
        return send_file(
            path,
            mimetype=mime,
            as_attachment=as_attachment,
            download_name=path.name if as_attachment else None,
            conditional=True,
            max_age=0,
        )

    @app.get("/api/ready-assets/<asset_id>/srt")
    def ready_asset_srt(asset_id: str):
        asset = get_ready_asset(asset_id)
        if not asset:
            return jsonify({"error": "素材不存在"}), 404
        path = _local_srt_path(asset.get("files") or [])
        if not path:
            return jsonify({"error": "这条还没有外挂字幕。成片所在目录的 srt 文件夹里也可能有。"}), 404
        as_attachment = str(request.args.get("download") or "1") in {"1", "true", "yes"}
        return send_file(
            path,
            mimetype="application/x-subrip",
            as_attachment=as_attachment,
            download_name=path.name,
            conditional=True,
            max_age=0,
        )

    @app.post("/api/ready-assets/<asset_id>/open")
    def open_ready_asset(asset_id: str):
        asset = get_ready_asset(asset_id)
        if not asset:
            return jsonify({"error": "素材不存在"}), 404
        path = _ready_asset_video(asset)
        if not path:
            return jsonify({"error": "素材文件丢失"}), 404
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            return jsonify({"error": f"打开播放器失败：{exc}"}), 500
        return jsonify({"ok": True, "path": str(path)})

    @app.post("/api/ready-assets/<asset_id>/reveal")
    def reveal_ready_asset(asset_id: str):
        asset = get_ready_asset(asset_id)
        if not asset:
            return jsonify({"error": "素材不存在"}), 404
        path = _ready_asset_video(asset)
        if not path:
            return jsonify({"error": "素材文件丢失"}), 404
        try:
            if sys.platform.startswith("win"):
                subprocess.Popen(["explorer", "/select,", str(path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path.parent)])
        except OSError as exc:
            return jsonify({"error": f"打开文件夹失败：{exc}"}), 500
        return jsonify({"ok": True, "path": str(path)})

    @app.get("/api/tasks/<task_id>/media")
    def task_media(task_id: str):
        return jsonify({"error": "云端任务已下线。"}), 410

    @app.post("/api/jobs/<job_id>/retry")
    def retry_failed_job(job_id: str):
        try:
            queue = manager.retry_job(job_id)
            return jsonify(
                {
                    "ok": True,
                    "queue": queue,
                    "items": _enrich_ready_assets(),
                }
            )
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    @app.post("/api/jobs/<job_id>/resume")
    def resume_paused_job(job_id: str):
        try:
            queue = manager.resume_job(job_id)
            return jsonify(
                {
                    "ok": True,
                    "queue": queue,
                    "items": _enrich_ready_assets(),
                }
            )
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    @app.post("/api/jobs/<job_id>/cancel")
    def cancel_running_job(job_id: str):
        try:
            queue = manager.cancel_job(job_id)
            return jsonify(
                {
                    "ok": True,
                    "queue": queue,
                    "items": _enrich_ready_assets(),
                }
            )
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    @app.post("/api/dub/preview-voice")
    def preview_dub_voice():
        config = load_config()
        data = request.get_json(silent=True) or {}
        azure_key = str(config.get("azure_speech_key") or "").strip() or os.environ.get("AZURE_SPEECH_KEY", "").strip()
        azure_region = str(config.get("azure_speech_region") or "").strip() or os.environ.get("AZURE_SPEECH_REGION", "").strip()
        if not azure_key or not azure_region:
            from .operator import client_mode

            msg = "配音线路未就绪，请联系服务商。" if client_mode(config) else "试听需要 Azure Speech Key 与 Region，请到「设置 · 配音线路」里填写。"
            return jsonify({"error": msg}), 400
        lang = str(data.get("lang") or data.get("target_lang") or config.get("dub_target_lang") or "vi").strip().lower()
        gender = str(data.get("gender") or data.get("voice_gender") or config.get("local_dub_voice_gender") or "auto").strip().lower()
        choice = str(data.get("voice") or data.get("azure_voice") or config.get("azure_voice") or "auto").strip() or "auto"
        dest = None
        try:
            from .local_dub.languages import VOICE_PREVIEW_TEXT, pick_azure_voice, speak_locale
            from .local_dub.tts_azure import synth

            voice_id = pick_azure_voice(lang, gender, choice=choice, seed="preview")
            text = VOICE_PREVIEW_TEXT.get(lang) or VOICE_PREVIEW_TEXT.get("vi") or "Xin chào"
            tmp = tempfile.NamedTemporaryFile(prefix="yanyi-voice-", suffix=".mp3", delete=False)
            tmp.close()
            dest = Path(tmp.name)
            synth(text, dest, voice=voice_id, key=azure_key, region=azure_region, speak_lang=speak_locale(lang), timeout=40)
            # Windows：send_file 打开磁盘文件后 after_this_request 再删会 WinError 32，整段变成 HTML 500。
            payload = dest.read_bytes()
            dest.unlink(missing_ok=True)
            dest = None
            response = send_file(
                io.BytesIO(payload),
                mimetype="audio/mpeg",
                as_attachment=False,
                download_name="preview.mp3",
                max_age=0,
            )
            response.headers["X-Yanyi-Voice"] = voice_id
            return response
        except Exception as exc:
            if dest is not None:
                dest.unlink(missing_ok=True)
            return jsonify({"error": human_error(exc)}), 400

    @app.post("/api/ready-assets/<asset_id>/dub")
    def dub_ready_asset(asset_id: str):
        marked = False
        try:
            config = load_config()
            data = request.get_json(silent=True) or {}
            from .operator import client_mode, require_credits

            try:
                require_credits(config)
            except SDKError as exc:
                return jsonify({"error": str(exc)}), 400
            if not str(config.get("deepseek_api_key") or "").strip() and not os.environ.get("DEEPSEEK_API_KEY", "").strip():
                msg = "配音线路未就绪，请联系服务商。" if client_mode(config) else "本地配音需要 DeepSeek API Key（翻译用），请到「设置 · 配音线路」里填写。"
                return jsonify({"error": msg}), 400
            asset = get_ready_asset(asset_id)
            if not asset:
                return jsonify({"error": "素材不存在"}), 404
            path = Path(str(asset.get("path") or ""))
            if not path.is_file():
                return jsonify({"error": "素材文件丢失，记录仍保留在素材池"}), 404
            status = str(asset.get("status") or "ready")
            if manager.has_active_asset_job(asset_id):
                return jsonify({"error": "该素材当前正在配音中，请稍候"}), 400
            payload = _dub_payload(config, data, asset, path)
            payload["ready_asset_id"] = str(asset.get("id") or asset_id)
            # 先标记再入队：入队后工作线程可能抢先写终态，晚标记会把它覆盖掉
            mark_ready_asset(
                asset_id,
                status="submitted",
                submitted_at=datetime.now().isoformat(timespec="seconds"),
                dub_mode=str(payload.get("dub_mode") or ""),
            )
            marked = True
            queue = manager.enqueue_translate([(payload, None)])
            job_ids = queue.get("job_ids") or []
            if not job_ids:
                mark_ready_asset(asset_id, status="ready", error="", dub_job_id=None)
                return jsonify(
                    {
                        "error": "该素材已在队列中，已跳过重复提交",
                        "queue": queue,
                        "skipped": queue.get("skipped", 1),
                        "items": _enrich_ready_assets(),
                    }
                ), 400
            mark_ready_asset(asset_id, dub_job_id=job_ids[0])
            return jsonify(
                {
                    "ok": True,
                    "queue": queue,
                    "enqueued": queue.get("enqueued", 1),
                    "items": _enrich_ready_assets(),
                }
            )
        except Exception as exc:
            # 入队异常必须回滚 submitted，否则素材卡死、待配音列表永不出现
            if marked:
                with contextlib.suppress(Exception):
                    mark_ready_asset(asset_id, status="ready", dub_job_id="")
            return jsonify({"error": human_error(exc)}), 400

    @app.post("/api/ready-assets/dub-batch")
    def dub_ready_assets_batch():
        candidates: list[str] = []
        try:
            config = load_config()
            data = request.get_json(silent=True) or {}
            from .operator import client_mode, require_credits

            try:
                require_credits(config)
            except SDKError as exc:
                return jsonify({"error": str(exc)}), 400
            if not str(config.get("deepseek_api_key") or "").strip() and not os.environ.get("DEEPSEEK_API_KEY", "").strip():
                msg = "配音线路未就绪，请联系服务商。" if client_mode(config) else "本地配音需要 DeepSeek API Key（翻译用），请到「设置 · 配音线路」里填写。"
                return jsonify({"error": msg}), 400
            ids = data.get("ids")
            include_all = bool(data.get("include_all", False))
            if isinstance(ids, list) and ids:
                wanted = {str(item).strip() for item in ids if str(item).strip()}
                assets = [item for item in list_ready_assets(include_submitted=True, include_archived=False) if item.get("id") in wanted]
            elif include_all:
                # 全部重新配音：包含已配音成功的素材（排除丢失和归档的）
                assets = [item for item in list_ready_assets(include_submitted=True, include_archived=False) if not item.get("missing") and not item.get("archived")]
            else:
                assets = list_pending_ready_assets()
            want_mode = str(data.get("dub_mode") or "").strip().lower()
            if want_mode in {"auto", "manual"}:
                assets = [
                    item
                    for item in assets
                    if str(item.get("dub_mode") or "").strip().lower() in {"", want_mode}
                ]
            assets = [
                item
                for item in assets
                if not manager.has_active_asset_job(str(item.get("id") or ""))
            ]
            if not assets:
                return jsonify({"error": "没有可提交的素材（正在排队中的不会重复提交）"}), 400
            items: list[tuple[dict, Path | None]] = []
            candidates = []
            now = datetime.now().isoformat(timespec="seconds")
            force_all = bool(data.get("include_all", False))
            for asset in assets:
                path = Path(str(asset.get("path") or ""))
                if not path.is_file():
                    continue
                payload = _dub_payload(config, data, asset, path)
                asset_id = str(asset.get("id") or "")
                payload["ready_asset_id"] = asset_id
                # 全部重新配音 = 强制重跑：清 work_dir 缓存，旧识别/旧配音全部作废
                payload["force_redub"] = force_all
                items.append((payload, None))
                candidates.append(asset_id)
            if not items:
                return jsonify({"error": "待配音素材文件均不可用"}), 400
            # 先标记再入队：入队后工作线程可能抢先写终态，晚标记会把它覆盖掉
            for asset_id in candidates:
                mark_ready_asset(
                    asset_id,
                    status="submitted",
                    submitted_at=now,
                    dub_mode=str(data.get("dub_mode") or ""),
                )
            queue = manager.enqueue_translate(items)
            if queue.get("enqueued", 0) == 0:
                # 全部被去重跳过：回滚 submitted，否则素材卡在“配音中”不动
                for asset_id in candidates:
                    mark_ready_asset(asset_id, status="ready", dub_job_id="")
                return jsonify(
                    {
                        "error": "全部素材已在队列中，未重复提交（请到任务中心查看进度）",
                        "queue": queue,
                        "skipped": queue.get("skipped", len(items)),
                        "items": _enrich_ready_assets(),
                    }
                ), 400
            for job_id in queue.get("job_ids") or []:
                job = manager.get(job_id) or {}
                asset_id = str(job.get("ready_asset_id") or "").strip()
                if asset_id:
                    mark_ready_asset(asset_id, dub_job_id=job_id)
            # 被去重跳过的素材没有对应 job：重置回待提交，避免滞留 submitted 状态
            linked = {
                str(job.get("ready_asset_id") or "").strip()
                for job_id in (queue.get("job_ids") or [])
                if (job := manager.get(job_id))
            }
            for asset_id in candidates:
                if asset_id and asset_id not in linked:
                    mark_ready_asset(asset_id, status="ready", dub_job_id="")
            return jsonify(
                {
                    "ok": True,
                    "queue": queue,
                    "enqueued": queue.get("enqueued", len(items)),
                    "skipped": queue.get("skipped", 0),
                    "items": _enrich_ready_assets(),
                }
            )
        except Exception as exc:
            # 批量入队异常：把已标 submitted 的候选全部回滚，避免卡死
            for asset_id in candidates:
                with contextlib.suppress(Exception):
                    mark_ready_asset(asset_id, status="ready", dub_job_id="")
            return jsonify({"error": human_error(exc)}), 400

    def _dub_payload(config: dict, data: dict, asset: dict, path: Path) -> dict:
        # 云端引擎已下线：统一走本地配音，忽略旧前端传来的 engine/cloud 字段
        dub_mode = str(data.get("dub_mode") or asset.get("dub_mode") or "auto").strip().lower()
        if dub_mode not in {"auto", "manual"}:
            dub_mode = "auto"
        payload = {
            "target_lang": str(
                data.get("target_lang") or config.get("dub_target_lang") or config.get("target_lang") or "vi"
            ).strip(),
            "source_lang": str(
                data.get("source_lang") or config.get("dub_source_lang") or config.get("source_lang") or "zh"
            ).strip(),
            "add_subtitle": bool(
                data.get("add_subtitle", config.get("dub_add_subtitle", config.get("add_subtitle", True)))
            ),
            "subtitle_pos_y": _safe_float(
                data.get("subtitle_pos_y", config.get("subtitle_pos_y", 0.2)),
                0.2,
            ),
            "erase_original_subtitle": False,
            "douyin_wipe": False,
            "mode": "local_dub",
            "engine": "local",
            "voice_gender": str(data.get("voice_gender") or config.get("local_dub_voice_gender") or "auto").strip().lower(),
            "azure_voice_pack": str(
                data.get("azure_voice")
                or data.get("azure_voice_pack")
                or config.get("azure_voice")
                or config.get("azure_voice_pack")
                or "auto"
            ).strip(),
            "azure_voice": str(
                data.get("azure_voice")
                or data.get("azure_voice_pack")
                or config.get("azure_voice")
                or config.get("azure_voice_pack")
                or "auto"
            ).strip(),
            "dub_mode": dub_mode,
            "file_path": str(path),
            "task_name": str(data.get("task_name") or asset.get("name") or path.stem),
        }
        if dub_mode == "manual" and not data.get("continue_dub"):
            halt = str(data.get("stop_after") or "").strip().lower()
            if halt not in {"asr", "translate"}:
                payload["stop_after"] = "asr"
                payload["continue_dub"] = False
        return payload

    @app.get("/api/jobs/<job_id>/editor")
    def get_job_editor(job_id: str):
        try:
            payload = manager.get_editor(job_id)
            # 1.4.0：流水线任务附带质检结果，字幕校对里高亮问题句
            try:
                from .batch_pipeline import get_pipeline as _gp

                info = _gp().qc_for_job_id(job_id)
                if info:
                    payload["pipeline"] = info
            except Exception:
                pass
            return jsonify(payload)
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    @app.get("/api/jobs/<job_id>/source-media")
    def job_source_media(job_id: str):
        """1.4.0：字幕校对左侧预览用。只回放该任务自己的输入视频（本机文件）。"""
        job = manager.get(job_id)
        if not job or str(job.get("mode") or "") != "local_dub":
            return jsonify({"error": "任务不存在"}), 404
        raw = str((job.get("_payload") or {}).get("file_path") or "").strip()
        path = Path(raw) if raw else None
        if path is None or not path.is_file() or path.suffix.lower() not in VIDEO_SUFFIXES:
            return jsonify({"error": "视频文件不存在"}), 404
        return send_file(path, conditional=True)

    @app.post("/api/jobs/<job_id>/editor")
    def save_job_editor(job_id: str):
        try:
            data = request.get_json(silent=True) or {}
            rows = data.get("rows")
            if not isinstance(rows, list):
                return jsonify({"error": "请提交字幕列表"}), 400
            which = str(data.get("which") or "both")
            return jsonify(manager.save_editor(job_id, rows, which=which))
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    @app.post("/api/jobs/<job_id>/translate")
    def translate_job_editor(job_id: str):
        try:
            data = request.get_json(silent=True) or {}
            rows = data.get("rows")
            if isinstance(rows, list):
                manager.save_editor(job_id, rows, which="zh")
            queue = manager.continue_editor(job_id, "translate")
            return jsonify({"ok": True, "queue": queue, "items": _enrich_ready_assets()})
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    @app.post("/api/jobs/<job_id>/dub")
    def dub_job_editor(job_id: str):
        try:
            data = request.get_json(silent=True) or {}
            rows = data.get("rows")
            if isinstance(rows, list):
                manager.save_editor(job_id, rows, which="both")
            queue = manager.continue_editor(job_id, "dub")
            return jsonify({"ok": True, "queue": queue, "items": _enrich_ready_assets()})
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    # ============ 1.4.0 自动化批量译制流水线（PRD 13） ============
    from . import batch_pipeline as bp

    pipeline = bp.get_pipeline()

    def _pipe_error(exc: Exception):
        return jsonify({"error": str(exc) if isinstance(exc, SDKError) else human_error(exc)}), 400

    def _pipe_recipe(data: dict) -> dict:
        if isinstance(data.get("recipe"), dict) and not data.get("recipe_id"):
            return bp.normalize_recipe(data["recipe"])
        recipe = bp.get_recipe(str(data.get("recipe_id") or ""))
        if not recipe:
            raise SDKError("请先选择配方")
        return recipe

    def _pipe_sources(data: dict) -> list[dict]:
        out: list[dict] = []
        for row in data.get("sources") or []:
            if not isinstance(row, dict):
                continue
            raw = str(row.get("path") or "").strip()
            if not raw:
                continue
            path = Path(raw)
            if not path.is_absolute():
                raise SDKError("视频路径无效")
            out.append(
                {
                    "path": str(path),
                    "product": str(row.get("product") or "").strip(),
                    "decision": str(row.get("decision") or "").strip().lower(),
                    "origin": str(row.get("origin") or "file"),
                }
            )
        return out

    @app.get("/api/pipeline/boot")
    def pipeline_boot():
        try:
            config = load_config()
            from .operator import public_status

            return jsonify(
                {
                    "recipes": bp.list_recipes(),
                    "batches": pipeline.list_public(),
                    "review": pipeline.review_queue(),
                    "languages": [{"code": c, "name": bp.LANG_NAMES[c], "site": bp.DEFAULT_SITES[c]} for c in bp.SUPPORTED_LANGS],
                    "naming_default": bp.DEFAULT_NAMING,
                    "naming_fields": list(bp.NAMING_FIELDS),
                    "qc_thresholds": bp.QC_THRESHOLDS,
                    "max_links": bp.MAX_LINKS,
                    "max_wipe_seconds": bp.MAX_WIPE_SECONDS,
                    "voices_by_lang": _local_dub_status(config).get("voices_by_lang") or {},
                    "operator": public_status(config),
                    "columns": [{"key": k, "label": v} for k, v in bp.BOARD_COLUMNS],
                }
            )
        except Exception as exc:
            return _pipe_error(exc)

    @app.get("/api/pipeline/recipes")
    def pipeline_recipes():
        return jsonify({"recipes": bp.list_recipes()})

    @app.post("/api/pipeline/recipes")
    def pipeline_recipe_create():
        try:
            return jsonify({"ok": True, "recipe": bp.save_recipe(request.get_json(silent=True) or {}), "recipes": bp.list_recipes()})
        except Exception as exc:
            return _pipe_error(exc)

    @app.put("/api/pipeline/recipes/<recipe_id>")
    def pipeline_recipe_update(recipe_id: str):
        try:
            return jsonify({"ok": True, "recipe": bp.save_recipe(request.get_json(silent=True) or {}, recipe_id), "recipes": bp.list_recipes()})
        except Exception as exc:
            return _pipe_error(exc)

    @app.delete("/api/pipeline/recipes/<recipe_id>")
    def pipeline_recipe_delete(recipe_id: str):
        if not bp.delete_recipe(recipe_id):
            return jsonify({"error": "配方不存在"}), 404
        return jsonify({"ok": True, "recipes": bp.list_recipes()})

    @app.post("/api/pipeline/upload")
    def pipeline_upload():
        try:
            dest = bp.PIPELINE_DIR / "inputs"
            dest.mkdir(parents=True, exist_ok=True)
            saved: list[dict] = []
            for storage in request.files.getlist("files"):
                if not storage or not storage.filename:
                    continue
                suffix = Path(storage.filename).suffix.lower()
                if suffix not in VIDEO_SUFFIXES:
                    raise SDKError(f"不支持的文件类型：{storage.filename}")
                target = dest / f"{uuid.uuid4().hex[:8]}_{bp.sanitize_filename(Path(storage.filename).name)}"
                storage.save(target)
                saved.append({"path": str(target), "name": storage.filename, "product": Path(storage.filename).stem, "origin": "file"})
            if not saved:
                raise SDKError("请选择视频文件")
            return jsonify({"ok": True, "files": saved})
        except Exception as exc:
            return _pipe_error(exc)

    @app.post("/api/pipeline/pick")
    def pipeline_pick():
        try:
            from .ready_assets import pick_videos as _pick

            paths = _pick()
            return jsonify({"ok": True, "files": [{"path": p, "name": Path(p).name, "product": Path(p).stem, "origin": "file"} for p in paths]})
        except Exception as exc:
            return _pipe_error(exc)

    @app.post("/api/pipeline/precheck")
    def pipeline_precheck():
        try:
            data = request.get_json(silent=True) or {}
            return jsonify(bp.precheck(_pipe_sources(data), _pipe_recipe(data)))
        except Exception as exc:
            return _pipe_error(exc)

    @app.get("/api/pipeline/batches")
    def pipeline_batches():
        return jsonify({"batches": pipeline.list_public(), "review": pipeline.review_queue()})

    @app.post("/api/pipeline/batches")
    def pipeline_batch_create():
        try:
            data = request.get_json(silent=True) or {}
            batch = pipeline.create_batch(_pipe_recipe(data), _pipe_sources(data), name=str(data.get("name") or ""))
            return jsonify({"ok": True, "batch": batch, "batches": pipeline.list_public()})
        except Exception as exc:
            return _pipe_error(exc)

    @app.get("/api/pipeline/batches/<batch_id>")
    def pipeline_batch_get(batch_id: str):
        batch = pipeline.get(batch_id)
        if not batch:
            return jsonify({"error": "批次不存在"}), 404
        return jsonify({"batch": pipeline.public(batch)})

    @app.post("/api/pipeline/batches/<batch_id>/<action>")
    def pipeline_batch_action(batch_id: str, action: str):
        try:
            data = request.get_json(silent=True) or {}
            if action == "pause":
                batch = pipeline.pause(batch_id)
            elif action == "resume":
                budget = data.get("budget_rmb")
                batch = pipeline.resume(batch_id, budget_rmb=float(budget) if budget not in (None, "") else None)
            elif action == "cancel":
                batch = pipeline.cancel(batch_id)
            elif action == "open":
                target = Path(str((pipeline.get(batch_id) or {}).get("export_dir") or ""))
                if not target.is_dir():
                    raise SDKError("导出文件夹还没有生成（还没有合格的成片）")
                _reveal_paths([target])
                return jsonify({"ok": True, "path": str(target)})
            else:
                return jsonify({"error": "未知操作"}), 404
            return jsonify({"ok": True, "batch": batch, "batches": pipeline.list_public(), "review": pipeline.review_queue()})
        except Exception as exc:
            return _pipe_error(exc)

    @app.delete("/api/pipeline/batches/<batch_id>")
    def pipeline_batch_delete(batch_id: str):
        try:
            if not pipeline.delete(batch_id):
                return jsonify({"error": "批次不存在"}), 404
            return jsonify({"ok": True, "batches": pipeline.list_public()})
        except Exception as exc:
            return _pipe_error(exc)

    @app.post("/api/pipeline/batches/<batch_id>/items/<item_id>/<lang>/<action>")
    def pipeline_variant_action(batch_id: str, item_id: str, lang: str, action: str):
        try:
            if action == "approve":
                batch = pipeline.approve(batch_id, item_id, lang)
            elif action == "retry":
                batch = pipeline.retry_variant(batch_id, item_id, lang)
            else:
                return jsonify({"error": "未知操作"}), 404
            return jsonify({"ok": True, "batch": batch, "review": pipeline.review_queue()})
        except Exception as exc:
            return _pipe_error(exc)

    @app.get("/api/pipeline/review")
    def pipeline_review():
        return jsonify({"review": pipeline.review_queue()})

    @app.post("/api/pipeline/notifications/ack")
    def pipeline_ack():
        data = request.get_json(silent=True) or {}
        ids = [str(x) for x in (data.get("ids") or []) if str(x).strip()]
        return jsonify({"ok": True, "acked": pipeline.ack_notifications(ids)})

    @app.post("/api/operator/unlock")
    def operator_unlock():
        from .operator import public_status, unlock

        data = request.get_json(silent=True) or {}
        try:
            unlock(str(data.get("pin") or ""))
            return jsonify({"ok": True, "operator": public_status()})
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    @app.post("/api/operator/lock")
    def operator_lock():
        from .operator import lock, public_status

        lock()
        return jsonify({"ok": True, "operator": public_status()})

    @app.post("/api/operator/set-pin")
    def operator_set_pin():
        from .operator import public_status, set_pin

        data = request.get_json(silent=True) or {}
        try:
            set_pin(str(data.get("pin") or ""), str(data.get("old_pin") or ""))
            return jsonify({"ok": True, "operator": public_status()})
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    @app.post("/api/operator/credits")
    def operator_credits():
        from .operator import add_credits, public_status

        data = request.get_json(silent=True) or {}
        try:
            try:
                amount = float(data.get("amount") or 0)
            except (TypeError, ValueError):
                raise SDKError("单次充值金额不对，请输入数字") from None
            left = add_credits(amount)
            return jsonify({"ok": True, "credits_rmb": left, "operator": public_status()})
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    @app.post("/api/operator/client-mode")
    def operator_client_mode():
        from .operator import public_status, set_client_mode

        data = request.get_json(silent=True) or {}
        try:
            set_client_mode(bool(data.get("enabled")))
            return jsonify({"ok": True, "operator": public_status()})
        except Exception as exc:
            return jsonify({"error": human_error(exc)}), 400

    from .clone import register_routes as register_clone_routes
    from .doctor import register_routes as register_doctor_routes
    from .maker import register_routes as register_maker_routes
    from .mixer import register_routes as register_mixer_routes
    from .ai_mixer import register_routes as register_ai_mixer_routes

    register_maker_routes(app)
    register_mixer_routes(app)
    register_ai_mixer_routes(app)
    register_doctor_routes(app)
    register_clone_routes(app)
    if canvas_enabled:
        from .canvas import register_routes as register_canvas_routes

        register_canvas_routes(app)
        threading.Thread(target=_warmup_canvas, name="canvas-warmup", daemon=True).start()
    return app


def _warmup_canvas() -> None:
    import time

    time.sleep(0.4)
    try:
        from . import canvas_host
        canvas_host.ensure_started()
    except Exception:
        pass


def _find_port(preferred: int) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("找不到可用端口。")


def _wait_ready(url: str, timeout: float = 8.0) -> None:
    import time
    import urllib.request

    # 空代理 handler：探活本机端口必须绕过系统代理，否则活代理环境下永远失败
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with opener.open(url, timeout=0.4):
                return
        except Exception:
            time.sleep(0.15)
    raise RuntimeError(f"工作区启动超时：{url}")


def _alert(message: str) -> None:
    print(message)
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, message, PRODUCT_NAME, 0x10)
        except Exception:
            pass


def _bring_existing_to_front() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        title = f"{PRODUCT_NAME} · {PRODUCT_NAME_EN}"
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return False
        user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _acquire_single_instance() -> bool:
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW(None, False, "Global\\YanyiStudio.Workbench")
        if kernel32.GetLastError() == 183:
            _bring_existing_to_front()
            return False
    except Exception:
        return True
    return True


def run_app() -> None:
    if not _acquire_single_instance():
        return

    from .paths import app_dir, is_frozen

    if is_frozen():
        try:
            os.chdir(app_dir())
        except OSError:
            pass

    port = _find_port(DEFAULT_PORT)
    url = f"http://127.0.0.1:{port}"
    app = create_app()

    def serve() -> None:
        app.run(host="127.0.0.1", port=port, threaded=True, use_reloader=False)

    print()
    print(f"  {PRODUCT_NAME}  {PRODUCT_NAME_EN}")
    print(f"  {PRODUCT_TAGLINE}")
    print(f"  工作区：{url}")
    print("  关闭窗口或按 Ctrl+C 退出")
    print()

    threading.Thread(target=serve, daemon=True).start()
    try:
        _wait_ready(url)
    except Exception as exc:
        _alert(f"工作区启动失败：{exc}")
        sys.exit(1)

    try:
        import webview
    except Exception as exc:
        _alert(f"未安装桌面窗口组件：{exc}\n请确认已正确安装本程序。")
        sys.exit(1)

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
    except Exception:
        pass

    class DeskApi:
        def pick_folder(self, title: str = "选择文件夹", initial: str = "") -> str:
            if not webview.windows:
                return ""
            dialog = getattr(webview, "FileDialog", None)
            dialog_type = getattr(dialog, "FOLDER", None) if dialog is not None else None
            if dialog_type is None:
                dialog_type = getattr(webview, "FOLDER_DIALOG", 20)
            chosen = webview.windows[0].create_file_dialog(
                dialog_type,
                directory=str(initial or ""),
            )
            if not chosen:
                return ""
            if isinstance(chosen, (list, tuple)):
                return str(chosen[0] or "")
            return str(chosen)

    try:
        webview.create_window(
            f"{PRODUCT_NAME} · {PRODUCT_NAME_EN}",
            url,
            width=1320,
            height=860,
            min_size=(1120, 740),
            background_color="#F5F6F2",
            js_api=DeskApi(),
        )
        # N-4: 显式指定后端。本项目用了 EdgeChromium 专属能力
        # （private_mode / create_file_dialog / js_api），不应依赖默认值。
        # 若本机没有 WebView2 运行时，回退到默认后端以免直接起不来。
        try:
            webview.start(private_mode=True, gui="edgechromium")
        except Exception:
            webview.start(private_mode=True)
    except Exception as exc:
        _alert(f"桌面窗口启动失败：{exc}\n请安装 Microsoft Edge WebView2 运行时后重试。")
        sys.exit(1)
