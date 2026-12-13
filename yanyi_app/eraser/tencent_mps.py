"""腾讯云 MPS 智能擦除：去水印高级版 201、去字幕至尊版 303。"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from ..cos_upload import cos_configured, delete_from_cos, download_from_cos, upload_to_cos
from ..errors import SDKError
from ..http_util import trust_env_modes

ProgressCallback = Callable[[str, int], None]

HOST = "mps.tencentcloudapi.com"
SERVICE = "mps"
VERSION = "2019-06-12"
WATERMARK_ADVANCED = 201
SUBTITLE_ULTIMATE = 303
POLL_SECONDS = 5.0
POLL_TIMEOUT = 45 * 60


def template_for_mode(mode: str) -> int:
    if str(mode or "").strip().lower() in {"subtitle", "region"}:
        return SUBTITLE_ULTIMATE
    return WATERMARK_ADVANCED


def template_label(definition: int) -> str:
    if int(definition) == SUBTITLE_ULTIMATE:
        return "去字幕-至尊版 303"
    return "去水印-高级版 201"


def _safe_stem(name: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name or "")).strip("._")
    return (text[:48] or "video")


def _is_video_key(value: str) -> bool:
    raw = str(value or "").strip()
    if not raw:
        return False
    low = raw.lower()
    if any(ext in low for ext in (".vtt", ".srt", ".json", ".ass")):
        return False
    suffix = Path(raw).suffix.lower()
    if suffix in {".mp4", ".mov", ".mkv", ".m4v", ".avi"}:
        return True
    return raw.startswith("/") and "." in Path(raw).name


def erase_area(region: dict[str, float] | None) -> dict[str, float] | None:
    if not isinstance(region, dict):
        return None
    try:
        left = max(0.0, min(1.0, float(region.get("x") or 0)))
        top = max(0.0, min(1.0, float(region.get("y") or 0)))
        width = max(0.0, min(1.0, float(region.get("w") or 0)))
        height = max(0.0, min(1.0, float(region.get("h") or 0)))
    except (TypeError, ValueError):
        return None
    if width <= 0.01 or height <= 0.01:
        return None
    return {
        "LeftTopX": left,
        "LeftTopY": top,
        "RightBottomX": min(1.0, left + width),
        "RightBottomY": min(1.0, top + height),
        "Unit": 1,
    }


def definition_for(mode: str, settings: dict[str, Any] | None = None) -> int:
    settings = settings or {}
    if str(mode or "").strip().lower() in {"subtitle", "region"}:
        try:
            return int(settings.get("tencent_subtitle_id") or SUBTITLE_ULTIMATE)
        except (TypeError, ValueError):
            return SUBTITLE_ULTIMATE
    try:
        return int(settings.get("tencent_watermark_id") or WATERMARK_ADVANCED)
    except (TypeError, ValueError):
        return WATERMARK_ADVANCED


def build_process_payload(
    *,
    bucket: str,
    region: str,
    object_key: str,
    output_dir: str,
    output_object: str,
    definition: int,
    mode: str,
    area: dict[str, float] | None = None,
) -> dict[str, Any]:
    payload = {
        "InputInfo": {
            "Type": "COS",
            "CosInputInfo": {
                "Bucket": bucket,
                "Region": region,
                "Object": object_key if str(object_key).startswith("/") else f"/{object_key}",
            },
        },
        "OutputStorage": {
            "Type": "COS",
            "CosOutputStorage": {
                "Bucket": bucket,
                "Region": region,
            },
        },
        "OutputDir": output_dir if str(output_dir).endswith("/") else f"{output_dir}/",
        "SmartEraseTask": {
            "Definition": int(definition),
            "OutputObjectPath": output_object,
        },
    }
    if area:
        if int(definition) == SUBTITLE_ULTIMATE or str(mode or "").strip().lower() in {"subtitle", "region"}:
            payload["SmartEraseTask"]["OverrideParameter"] = {
                "EraseType": "subtitle",
                "EraseSubtitleConfig": {
                    "SubtitleEraseMethod": "auto",
                    "AutoAreas": [area],
                },
            }
        else:
            payload["SmartEraseTask"]["OverrideParameter"] = {
                "EraseType": "watermark",
                "EraseWatermarkConfig": {
                    "WatermarkEraseMethod": "auto",
                    "WatermarkModel": "advanced",
                    "AutoAreas": [area],
                },
            }
    return payload


def task_outcome(detail: dict[str, Any]) -> str:
    """ok / fail / pending"""
    status = str(detail.get("Status") or "").upper()
    erase = detail.get("SmartEraseTask") if isinstance(detail.get("SmartEraseTask"), dict) else {}
    workflow = detail.get("WorkflowTask") if isinstance(detail.get("WorkflowTask"), dict) else {}
    sub = str(erase.get("Status") or workflow.get("Status") or "").upper()
    if status in {"FAIL", "FAILED", "ERROR"} or sub in {"FAIL", "FAILED", "ERROR"}:
        return "fail"
    err = detail.get("ErrCode")
    if err not in (None, 0, "0", "0.0", "") and status in {"FINISH", "SUCCESS"}:
        return "fail"
    if status in {"FINISH", "SUCCESS"}:
        if sub in {"PROCESSING", "WAITING"}:
            return "pending"
        return "ok"
    return "pending"


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def tc3_headers(secret_id: str, secret_key: str, action: str, payload: dict[str, Any], region: str) -> tuple[dict[str, str], str]:
    timestamp = int(time.time())
    date = datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%d")
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    content_type = "application/json; charset=utf-8"
    canonical_headers = f"content-type:{content_type}\nhost:{HOST}\nx-tc-action:{action.lower()}\n"
    signed_headers = "content-type;host;x-tc-action"
    hashed_payload = hashlib.sha256(body.encode("utf-8")).hexdigest()
    canonical_request = "\n".join([
        "POST",
        "/",
        "",
        canonical_headers,
        signed_headers,
        hashed_payload,
    ])
    credential_scope = f"{date}/{SERVICE}/tc3_request"
    string_to_sign = "\n".join([
        "TC3-HMAC-SHA256",
        str(timestamp),
        credential_scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ])
    secret_date = _hmac(("TC3" + secret_key).encode("utf-8"), date)
    secret_service = hmac.new(secret_date, SERVICE.encode("utf-8"), hashlib.sha256).digest()
    secret_signing = hmac.new(secret_service, b"tc3_request", hashlib.sha256).digest()
    signature = hmac.new(secret_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    authorization = (
        f"TC3-HMAC-SHA256 Credential={secret_id}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    headers = {
        "Authorization": authorization,
        "Content-Type": content_type,
        "Host": HOST,
        "X-TC-Action": action,
        "X-TC-Timestamp": str(timestamp),
        "X-TC-Version": VERSION,
        "X-TC-Region": region,
    }
    return headers, body


def _call(secret_id: str, secret_key: str, action: str, payload: dict[str, Any], region: str) -> dict[str, Any]:
    headers, body = tc3_headers(secret_id, secret_key, action, payload, region)
    last: Exception | None = None
    for trust_env in trust_env_modes():
        try:
            with httpx.Client(timeout=httpx.Timeout(connect=20.0, read=60.0, write=60.0, pool=20.0), trust_env=trust_env) as client:
                res = client.post(f"https://{HOST}/", headers=headers, content=body.encode("utf-8"))
            data = res.json()
            break
        except Exception as exc:
            last = exc
            data = None
    else:
        raise SDKError(f"腾讯云 MPS 连不上：{last}")
    if not isinstance(data, dict):
        raise SDKError("腾讯云 MPS 返回无法解析")
    response = data.get("Response") if isinstance(data.get("Response"), dict) else data
    error = response.get("Error") if isinstance(response, dict) else None
    if isinstance(error, dict):
        message = str(error.get("Message") or error.get("Code") or "MPS 调用失败")
        raise SDKError(f"腾讯云 MPS：{message}")
    if res.status_code >= 400:
        raise SDKError(f"腾讯云 MPS HTTP {res.status_code}")
    return response if isinstance(response, dict) else {}


def _walk(node: Any) -> Any:
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)


def extract_output_path(detail: dict[str, Any]) -> str:
    erase = detail.get("SmartEraseTask") if isinstance(detail.get("SmartEraseTask"), dict) else {}
    output = erase.get("Output") if isinstance(erase.get("Output"), dict) else {}
    for key in ("ErasedVideoPath", "Path"):
        value = str(output.get(key) or "").strip()
        if _is_video_key(value):
            return value
    for node in _walk(detail):
        if not isinstance(node, dict):
            continue
        for key in ("ErasedVideoPath", "Path"):
            value = str(node.get(key) or "").strip()
            if _is_video_key(value):
                return value
    return ""


def extract_progress(detail: dict[str, Any]) -> int:
    best = 0
    for node in _walk(detail):
        if not isinstance(node, dict):
            continue
        try:
            best = max(best, int(node.get("Progress") or 0))
        except (TypeError, ValueError):
            pass
    return max(0, min(100, best))


def extract_error(detail: dict[str, Any]) -> str:
    for node in _walk(detail):
        if not isinstance(node, dict):
            continue
        status = str(node.get("Status") or "").upper()
        if status in {"FAIL", "FAILED", "ERROR"}:
            return str(node.get("Message") or node.get("ErrCodeExt") or "擦除失败")
    return str(detail.get("Message") or "")


def _creds(settings: dict[str, Any]) -> dict[str, str]:
    from ..config import load_config

    cfg = load_config()
    secret_id = str(settings.get("tencent_secret_id") or cfg.get("cos_secret_id") or "").strip()
    secret_key = str(settings.get("tencent_secret_key") or cfg.get("cos_secret_key") or "").strip()
    bucket = str(cfg.get("cos_bucket") or "").strip()
    region = str(cfg.get("cos_region") or settings.get("tencent_region") or "ap-nanjing").strip() or "ap-nanjing"
    if not secret_id or not secret_key:
        raise SDKError("请先填写腾讯云 SecretId / SecretKey（可与 COS 共用）")
    if not bucket:
        raise SDKError("请先到去水印设置填写 COS 存储桶，腾讯云擦除要把视频传到 COS")
    if not cos_configured():
        raise SDKError("COS 未配齐：SecretId、SecretKey、存储桶都要有")
    return {
        "secret_id": secret_id,
        "secret_key": secret_key,
        "bucket": bucket,
        "region": region,
        "api_region": region,
    }


def is_ready(settings: dict[str, Any]) -> bool:
    try:
        _creds(settings)
        return True
    except Exception:
        return False


def remove(
    source: Path,
    dest_dir: Path,
    *,
    mode: str,
    region: dict[str, float] | None = None,
    progress: ProgressCallback | None = None,
    settings: dict[str, Any] | None = None,
    apply_region: bool | None = None,
) -> Path:
    settings = settings or {}
    creds = _creds(settings)
    definition = definition_for(mode, settings)
    mode_key = str(mode or "").strip().lower()
    use_area = apply_region if apply_region is not None else mode_key in {"subtitle", "region"}
    area = erase_area(region) if use_area else None
    if progress:
        progress("uploading", 8)
    try:
        _url, file_key = upload_to_cos(source, purpose="eraser_in")
    except Exception as exc:
        raise SDKError(str(exc) or "上传 COS 失败") from exc
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    token = uuid.uuid4().hex[:6]
    object_name = f"{_safe_stem(source.stem)}_mps{definition}_{stamp}_{token}.mp4"
    local_stem = re.sub(r'[<>:"/\\|?*]', "_", source.stem).strip(" .") or "video"
    local_name = f"{local_stem}_mps{definition}_{stamp}.mp4"
    output_dir = f"/eraser_out/{stamp}/"
    payload = build_process_payload(
        bucket=creds["bucket"],
        region=creds["region"],
        object_key="/" + str(file_key).lstrip("/"),
        output_dir=output_dir,
        output_object=object_name.replace(".mp4", ".{format}"),
        definition=definition,
        mode=mode_key,
        area=area,
    )
    if progress:
        progress("creating", 18)
    deadline = time.time() + POLL_TIMEOUT
    detail: dict[str, Any] = {}
    try:
        created = _call(creds["secret_id"], creds["secret_key"], "ProcessMedia", payload, creds["api_region"])
        task_id = str(created.get("TaskId") or "").strip()
        if not task_id:
            raise SDKError("腾讯云 MPS 没有返回任务 ID，请确认已开通媒体处理并完成角色授权")
        if progress:
            progress("queued", 28)
        while time.time() < deadline:
            detail = _call(
                creds["secret_id"],
                creds["secret_key"],
                "DescribeTaskDetail",
                {"TaskId": task_id},
                creds["api_region"],
            )
            pct = extract_progress(detail)
            if progress:
                progress("processing", 30 + int(pct * 0.6))
            outcome = task_outcome(detail)
            if outcome == "fail":
                raise SDKError(extract_error(detail) or "腾讯云擦除失败")
            if outcome == "ok":
                path = extract_output_path(detail) or (output_dir + object_name)
                dest = Path(dest_dir) / local_name
                dest.parent.mkdir(parents=True, exist_ok=True)
                if progress:
                    progress("downloading", 92)
                try:
                    download_from_cos(path, dest)
                except Exception as exc:
                    raise SDKError(str(exc) or "下载腾讯云成片失败") from exc
                if progress:
                    progress("done", 100)
                return dest
            time.sleep(POLL_SECONDS)
        raise SDKError("腾讯云擦除超时，请到 MPS 控制台看任务状态")
    finally:
        delete_from_cos(file_key)
        out_path = extract_output_path(detail)
        if out_path:
            delete_from_cos(out_path)
        else:
            delete_from_cos((output_dir + object_name).lstrip("/"))
