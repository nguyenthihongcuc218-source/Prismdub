"""对接 apimart 兼容网关：对话、上传、出图、出视频、查任务。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx

from ..errors import SDKError
from ..http_util import stream_download, trust_env_modes
from .store import load_settings

MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


class GatewayError(SDKError):
    def __init__(self, message: str, code: str = "GATEWAY_ERROR", retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def credentials() -> dict[str, str]:
    settings = load_settings()
    key = str(settings.get("api_key") or "").strip()
    if not key:
        raise GatewayError("请在画布或产品短片设置中配置 Apimart API Key", "API_KEY_MISSING")
    return {
        "api_key": key,
        "base_url": str(settings.get("base_url") or "https://api.apimart.ai").rstrip("/"),
        "models": settings.get("models") or {},
    }


def unwrap(payload: Any) -> Any:
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


def extract_message(payload: Any, fallback: str) -> str:
    if isinstance(payload, dict):
        for key in ("message", "error", "msg"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, dict):
                nested = value.get("message") or value.get("msg")
                if isinstance(nested, str) and nested.strip():
                    return nested.strip()
    return fallback


def extract_task_id(payload: Any) -> str | None:
    data = unwrap(payload)
    first = data[0] if isinstance(data, list) and data else data
    if isinstance(first, dict):
        for key in ("task_id", "taskId", "id"):
            value = str(first.get(key) or "").strip()
            if value:
                return value
    if isinstance(payload, dict):
        for key in ("task_id", "id"):
            value = str(payload.get(key) or "").strip()
            if value:
                return value
    return None


def chat_text(payload: Any) -> str:
    data = unwrap(payload)
    choice = None
    if isinstance(data, dict):
        choices = data.get("choices") or []
        if choices:
            choice = choices[0]
    if not choice and isinstance(payload, dict):
        choices = payload.get("choices") or []
        if choices:
            choice = choices[0]
    if not isinstance(choice, dict):
        raise GatewayError("文本模型未返回有效内容", "INVALID_RESPONSE")
    finish = str(choice.get("finish_reason") or choice.get("finishReason") or "").lower()
    if finish in {"length", "max_tokens"}:
        raise GatewayError("文案生成不完整，请重试", "OUTPUT_TRUNCATED", retryable=True)
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    content = message.get("content")
    text = ""
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") not in {"thinking", "reasoning", "redacted_thinking"}:
                if isinstance(block.get("text"), str):
                    parts.append(block["text"])
        text = "\n".join(parts)
    text = text.strip()
    if not text:
        raise GatewayError(extract_message(payload, "文本模型未返回有效内容"), "INVALID_RESPONSE")
    return text


def _request(method: str, path: str, *, json_body: Any = None, files: Any = None, timeout: float = 60.0, creds: dict[str, str] | None = None) -> Any:
    creds = creds or credentials()
    url = f"{creds['base_url']}{path}"
    headers = {"Authorization": f"Bearer {creds['api_key']}"}
    last: BaseException | None = None
    for trust_env in trust_env_modes():
        try:
            with httpx.Client(follow_redirects=True, trust_env=trust_env, timeout=timeout) as client:
                kwargs: dict[str, Any] = {"headers": headers}
                if files is not None:
                    kwargs["files"] = files
                elif json_body is not None:
                    kwargs["json"] = json_body
                response = client.request(method, url, **kwargs)
            text = response.text
            payload = None
            if text:
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError:
                    payload = {"message": text[:500]}
            wrapped = None
            if isinstance(payload, dict) and payload.get("code") is not None:
                try:
                    wrapped = int(payload.get("code"))
                except (TypeError, ValueError):
                    wrapped = None
            failed = response.status_code >= 400 or (wrapped is not None and wrapped >= 400)
            if failed:
                status = wrapped if response.status_code < 400 and wrapped else response.status_code
                raise GatewayError(extract_message(payload, f"网关请求失败（{status}）"), "UPSTREAM_ERROR", retryable=status == 429 or status >= 500)
            return payload if payload is not None else {}
        except GatewayError:
            raise
        except httpx.TimeoutException as exc:
            last = GatewayError("网关请求超时，请稍后重试", "UPSTREAM_TIMEOUT", retryable=True)
            last.__cause__ = exc
            break
        except httpx.HTTPError as exc:
            last = GatewayError("无法连接到网关，请检查网络", "NETWORK_ERROR", retryable=True)
            last.__cause__ = exc
            if method.upper() not in {"GET", "HEAD"}:
                break
            continue
    if last:
        raise last
    raise GatewayError("无法连接到网关", "NETWORK_ERROR", retryable=True)


def _temperature_rejected(exc: Exception) -> bool:
    text = str(exc)
    return "temperature" in text.lower() and any(token in text.lower() for token in ("deprecat", "not support", "unsupport", "not allowed", "不支持", "已废弃"))


def chat(model: str, messages: list[dict[str, Any]], *, temperature: float = 0.6, max_tokens: int = 2500, timeout: float = 240.0, creds: dict[str, str] | None = None) -> str:
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "stream": False,
        "temperature": temperature,
    }
    try:
        payload = _request("POST", "/v1/chat/completions", json_body=body, timeout=timeout, creds=creds)
    except GatewayError as exc:
        if _temperature_rejected(exc):
            body.pop("temperature", None)
            payload = _request("POST", "/v1/chat/completions", json_body=body, timeout=timeout, creds=creds)
        else:
            raise
    return chat_text(payload)


def upload_image(path: Path) -> str:
    if not path.is_file():
        raise GatewayError("要上传的图片不存在", "FILE_NOT_FOUND")
    if path.stat().st_size > 20 * 1024 * 1024:
        raise GatewayError("图片不能超过 20MB", "FILE_TOO_LARGE")
    mime = MIME.get(path.suffix.lower())
    if not mime:
        raise GatewayError("仅支持 JPG、PNG、WebP 图片", "UNSUPPORTED_FILE")
    with path.open("rb") as handle:
        payload = _request(
            "POST",
            "/v1/uploads/images",
            files={"file": (f"upload{path.suffix.lower()}", handle, mime)},
            timeout=60.0,
        )
    data = unwrap(payload)
    url = ""
    if isinstance(data, dict):
        url = str(data.get("url") or "")
    if not url and isinstance(payload, dict):
        url = str(payload.get("url") or "")
    if not url:
        raise GatewayError("上传接口未返回图片地址", "INVALID_RESPONSE")
    return url


def create_image(params: dict[str, Any]) -> str:
    payload = _request("POST", "/v1/images/generations", json_body=params, timeout=60.0)
    task_id = extract_task_id(payload)
    if not task_id:
        raise GatewayError("图片生成接口未返回任务号", "INVALID_RESPONSE")
    return task_id


def create_video(params: dict[str, Any]) -> str:
    payload = _request("POST", "/v1/videos/generations", json_body=params, timeout=60.0)
    task_id = extract_task_id(payload)
    if not task_id:
        raise GatewayError("视频生成接口未返回任务号", "INVALID_RESPONSE")
    return task_id


def get_task(task_id: str) -> Any:
    if not re.match(r"^[A-Za-z0-9_.:-]{3,200}$", str(task_id or "")):
        raise GatewayError("任务号无效", "INVALID_TASK_ID")
    return unwrap(_request("GET", f"/v1/tasks/{task_id}?language=zh", timeout=30.0))


def first_defined(obj: Any, *keys: str) -> Any:
    if not isinstance(obj, dict):
        return None
    for key in keys:
        if obj.get(key) not in (None, ""):
            return obj.get(key)
    return None


def normalize_status(payload: Any) -> str:
    status = str(
        first_defined(payload, "status", "state")
        or first_defined(payload.get("result") if isinstance(payload, dict) else None, "status", "state")
        or ""
    ).lower()
    aliases = {
        "queued": "pending",
        "submitted": "pending",
        "in_progress": "processing",
        "running": "processing",
        "success": "completed",
        "succeeded": "completed",
        "done": "completed",
        "error": "failed",
    }
    return aliases.get(status, status)


def extract_result_urls(payload: Any, kind: str) -> list[str]:
    result = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(result, dict):
        result = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(result, dict):
        result = payload if isinstance(payload, dict) else {}
    preferred = result.get("videos") if kind == "video" else result.get("images")
    fallback = result.get("images") if kind == "video" else result.get("videos")
    candidates = preferred if isinstance(preferred, list) else fallback if isinstance(fallback, list) else result.get("output")
    if not isinstance(candidates, list):
        candidates = []
    urls: list[str] = []

    def collect(value: Any) -> None:
        if isinstance(value, str) and value.strip():
            urls.append(value.strip())
        elif isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, dict):
            collect(value.get("url") or value.get("urls") or value.get("download_url") or value.get("downloadUrl"))

    for item in candidates:
        collect(item)
    if not urls:
        collect(result.get("url") or result.get("download_url") or result.get("downloadUrl"))
    seen = set()
    unique = []
    for url in urls:
        if url not in seen:
            seen.add(url)
            unique.append(url)
    return unique


def download_result(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    stream_download(url, dest, timeout=120.0)
    return dest
