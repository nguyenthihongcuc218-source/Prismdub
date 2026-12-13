"""画布上游 youkou.cc：只读当前密钥可见的目录与账号最终价，禁止猜模型。"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from ..errors import SDKError
from ..http_util import stream_download, trust_env_modes

MAX_PROMPT_CHARS = 5_000_000
DEFAULT_BASE_URL = "https://youkou.cc/v1"
PLATFORM = "https://youkou.cc"
UNSYNC = "未同步"
SECRET_KEYS = {
    "api_key",
    "apikey",
    "api-key",
    "authorization",
    "channel_key",
    "channelid",
    "channel_id",
    "group",
    "group_ratio",
    "groupratio",
    "multiplier",
    "channel_ratio",
    "channelratio",
}
MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
}


class YoukouError(SDKError):
    def __init__(
        self,
        message: str,
        code: str = "YOUKOU_ERROR",
        *,
        retryable: bool = False,
        request_id: str = "",
        task_id: str = "",
        status: int = 0,
        payload: Any = None,
    ):
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.request_id = request_id
        self.task_id = task_id
        self.status = status
        self.payload = payload


def normalize_base_url(value: str = "") -> str:
    text = str(value or "").strip().rstrip("/")
    if not text:
        return DEFAULT_BASE_URL
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise YoukouError("接口地址格式不对", "INVALID_BASE_URL")
    if parsed.path in {"", "/"}:
        return f"{parsed.scheme}://{parsed.netloc}/v1"
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")


def credentials(settings: dict[str, Any] | None = None) -> dict[str, str]:
    row = dict(settings or {})
    key = str(row.get("api_key") or "").strip() or str(os.environ.get("NEW_API_KEY") or "").strip()
    if not key:
        raise YoukouError("请先在画布设置里填密钥，或在本机注入 NEW_API_KEY", "API_KEY_MISSING")
    return {
        "api_key": key,
        "base_url": normalize_base_url(str(row.get("base_url") or DEFAULT_BASE_URL)),
    }


def assert_prompt(prompt: str) -> str:
    text = str(prompt or "")
    if len(text) > MAX_PROMPT_CHARS:
        raise YoukouError(f"提示词超过 {MAX_PROMPT_CHARS} 个字符，已拦截", "PROMPT_TOO_LONG")
    return text


def _strip_secrets(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            token = str(key).strip().lower().replace("-", "_")
            if token in SECRET_KEYS or "倍率" in str(key):
                continue
            out[key] = _strip_secrets(item)
        return out
    if isinstance(value, list):
        return [_strip_secrets(item) for item in value]
    return value


def _as_list(value: Any) -> list[Any]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        rows: list[Any] = []
        for item in value:
            rows.extend(_as_list(item) if isinstance(item, list) else [item])
        return rows
    if isinstance(value, dict):
        for key in ("enum", "values", "options", "allowed", "items", "choices", "list"):
            if key in value:
                return _as_list(value.get(key))
        if "min" in value and "max" in value:
            return [value]
    return [value]


def _stringify(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value).strip()


def _display_list(values: list[Any]) -> str:
    parts = [_stringify(item) for item in values]
    parts = [item for item in parts if item]
    return " / ".join(parts) if parts else UNSYNC


def _lookup(row: dict[str, Any], *names: str) -> Any:
    lower = {str(key).strip().lower().replace("-", "_"): value for key, value in row.items()}
    for name in names:
        token = name.lower().replace("-", "_")
        if token in lower:
            return lower[token]
    return None


def _walk_param(parameters: Any, *names: str) -> Any:
    if not isinstance(parameters, dict):
        return None
    found = _lookup(parameters, *names)
    if found is not None:
        return found
    nested = parameters.get("fields") or parameters.get("properties") or parameters.get("params")
    if isinstance(nested, dict):
        found = _lookup(nested, *names)
        if found is not None:
            return found
    return None


def _model_id(row: Any) -> str:
    if isinstance(row, str):
        return row.strip()
    if not isinstance(row, dict):
        return ""
    return str(_lookup(row, "id", "model", "model_id", "modelId") or "").strip()


def _extract_rows(payload: Any, *keys: str) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in keys:
        value = payload.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            nested = value.get("data") or value.get("items") or value.get("models")
            if isinstance(nested, list):
                return nested
            if all(isinstance(item, dict) for item in value.values()):
                rows = []
                for model_id, item in value.items():
                    row = dict(item)
                    row.setdefault("id", model_id)
                    rows.append(row)
                return rows
    if _model_id(payload):
        return [payload]
    return []


def _extract_model_ids(payload: Any) -> list[str]:
    rows = _extract_rows(payload, "data", "models", "items")
    ids = [_model_id(row) for row in rows]
    return [item for item in ids if item]


def _extract_version(payload: Any, *names: str) -> str:
    if not isinstance(payload, dict):
        return ""
    found = _lookup(payload, *names)
    if found not in (None, ""):
        return str(found).strip()
    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    found = _lookup(meta, *names) if meta else None
    return str(found or "").strip()


def _endpoints(row: dict[str, Any]) -> list[str]:
    raw = _lookup(row, "endpoints", "endpoint", "paths", "supported_endpoints")
    items = [_stringify(item) for item in _as_list(raw)]
    return [item for item in items if item]


def _task_path(row: dict[str, Any]) -> str:
    value = _lookup(row, "task_path", "taskPath", "poll_path", "pollPath")
    text = _stringify(value)
    return text


def _capabilities(row: dict[str, Any]) -> Any:
    return _lookup(row, "capabilities", "capability")


def _parameters(row: dict[str, Any]) -> dict[str, Any]:
    value = _lookup(row, "parameters", "params", "parameter")
    return value if isinstance(value, dict) else {}


def _kind_from_endpoints(endpoints: list[str]) -> str:
    blob = " ".join(endpoints).lower()
    if "/images/edits" in blob or "images/edits" in blob:
        kind = "image_edit"
    elif "/images/generations" in blob or "images/generations" in blob or "/images" in blob:
        kind = "image"
    elif "/videos" in blob or "video/generations" in blob:
        kind = "video"
    elif "chat/completions" in blob or "/responses" in blob:
        kind = "text"
    else:
        kind = ""
    if kind == "image_edit":
        return "image"
    return kind


def _kinds(endpoints: list[str]) -> list[str]:
    blob = " ".join(endpoints).lower()
    kinds: list[str] = []
    if "images/edits" in blob or "images/generations" in blob or "/images" in blob:
        kinds.append("image")
    if "/videos" in blob or "video/generations" in blob:
        kinds.append("video")
    if "chat/completions" in blob or "/responses" in blob:
        kinds.append("text")
    return kinds


def _param_values(parameters: dict[str, Any], *names: str) -> list[str]:
    raw = _walk_param(parameters, *names)
    values = []
    for item in _as_list(raw):
        if isinstance(item, dict):
            label = _lookup(item, "value", "id", "name", "label")
            text = _stringify(label if label not in (None, "") else item)
        else:
            text = _stringify(item)
        if text:
            values.append(text)
    return values


def _limit(parameters: dict[str, Any], capabilities: Any, *names: str) -> str:
    raw = _walk_param(parameters, *names)
    if raw is None and isinstance(capabilities, dict):
        raw = _lookup(capabilities, *names)
    if raw is None:
        return UNSYNC
    if isinstance(raw, dict):
        for key in ("max", "maximum", "limit", "count"):
            if raw.get(key) not in (None, ""):
                return _stringify(raw.get(key))
    return _stringify(raw) or UNSYNC


def _price_text(value: Any) -> str:
    value = _strip_secrets(value)
    if value in (None, "", [], {}):
        return ""
    if isinstance(value, (int, float, str)):
        return _stringify(value)
    if isinstance(value, list):
        parts = [_price_text(item) for item in value]
        parts = [item for item in parts if item]
        return "；".join(parts)
    if isinstance(value, dict):
        amount = _lookup(value, "price", "amount", "final_price", "finalPrice", "unit_price", "unitPrice")
        unit = _lookup(value, "unit", "billing_unit", "billingUnit", "currency")
        if amount not in (None, "") and unit not in (None, ""):
            return f"{_stringify(amount)} {_stringify(unit)}".strip()
        if amount not in (None, ""):
            return _stringify(amount)
        parts = []
        for key, item in value.items():
            text = _price_text(item)
            if text:
                parts.append(f"{key}: {text}")
        return "；".join(parts)
    return _stringify(value)


def _pricing_map(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict) and not isinstance(payload, list):
        return {}
    rows = _extract_rows(payload, "data", "pricing", "models", "items", "prices")
    mapping: dict[str, Any] = {}
    if rows:
        for row in rows:
            if not isinstance(row, dict):
                continue
            model_id = _model_id(row)
            if model_id:
                mapping[model_id] = row.get("pricing") if row.get("pricing") not in (None, "") else row
        if mapping:
            return mapping
    if isinstance(payload, dict):
        nested = payload.get("pricing") or payload.get("models") or payload.get("data")
        if isinstance(nested, dict):
            for key, item in nested.items():
                if str(key).strip():
                    mapping[str(key).strip()] = item
    return mapping


def _price_missing(value: Any) -> bool:
    cleaned = _strip_secrets(value)
    return cleaned in (None, "", [], {})


def _price_comparable(value: Any) -> str:
    return json.dumps(_strip_secrets(value), ensure_ascii=False, sort_keys=True, default=str)


def _enabled(row: dict[str, Any]) -> bool:
    status = str(_lookup(row, "status", "state") or "").strip().lower()
    if status in {"disabled", "inactive", "offline", "unavailable", "down"}:
        return False
    enabled = _lookup(row, "enabled", "active", "available")
    if isinstance(enabled, bool):
        return enabled
    if isinstance(enabled, str) and enabled.strip().lower() in {"false", "0", "no", "off"}:
        return False
    return True


def build_catalog_table(models_payload: Any, catalog_payload: Any, pricing_payload: Any) -> dict[str, Any]:
    model_ids = _extract_model_ids(models_payload)
    visible = set(model_ids)
    catalog_rows = _extract_rows(catalog_payload, "data", "models", "items", "catalog")
    catalog_by_id: dict[str, dict[str, Any]] = {}
    for row in catalog_rows:
        if not isinstance(row, dict):
            continue
        model_id = _model_id(row)
        if model_id:
            catalog_by_id[model_id] = row
    account_pricing = _pricing_map(pricing_payload)
    catalog_version = _extract_version(catalog_payload, "catalog_version", "version")
    pricing_version = _extract_version(pricing_payload, "pricing_version", "version")
    ordered = list(model_ids)
    for model_id in catalog_by_id:
        if model_id not in visible:
            ordered.append(model_id)
    table: list[dict[str, Any]] = []
    for model_id in ordered:
        item = catalog_by_id.get(model_id) or {}
        endpoints = _endpoints(item) if item else []
        parameters = _parameters(item) if item else {}
        capabilities = _capabilities(item) if item else None
        catalog_pricing = _strip_secrets(_lookup(item, "pricing", "price") if item else None)
        final_pricing = account_pricing.get(model_id)
        if final_pricing is None:
            final_pricing = catalog_pricing
        reasons: list[str] = []
        if model_id not in visible:
            reasons.append("当前密钥的 /v1/models 未包含该模型")
        if not item:
            reasons.append("目录未同步该模型")
        elif not _enabled(item):
            reasons.append("模型已停用")
        if item and capabilities in (None, "", [], {}):
            reasons.append("能力字段缺失")
        if not endpoints:
            reasons.append("未声明 endpoint")
        if _price_missing(final_pricing):
            reasons.append("价格缺失")
        if (
            not _price_missing(catalog_pricing)
            and not _price_missing(account_pricing.get(model_id))
            and _price_text(catalog_pricing) != _price_text(account_pricing.get(model_id))
            and _price_comparable(catalog_pricing) != _price_comparable(account_pricing.get(model_id))
        ):
            reasons.append("目录价格与账号最终价格不一致")
        ratios = _param_values(parameters, "ratio", "aspect_ratio", "aspectRatio")
        resolutions = _param_values(parameters, "resolution", "resolutions", "vquality")
        sizes = _param_values(parameters, "size", "sizes", "dimensions")
        durations = _param_values(parameters, "duration", "durations", "seconds", "video_seconds")
        combinations = _walk_param(parameters, "combinations", "legal_combinations", "allowed_combinations", "valid_combinations")
        n_values = _param_values(parameters, "n", "count", "max_n", "output_count")
        row = {
            "id": model_id,
            "display_name": str(_lookup(item, "display_name", "displayName", "name", "title") or UNSYNC) if item else UNSYNC,
            "vendor_name": str(_lookup(item, "vendor_name", "vendorName", "vendor", "provider") or UNSYNC) if item else UNSYNC,
            "endpoints": endpoints or [UNSYNC],
            "kind": _kind_from_endpoints(endpoints),
            "kinds": _kinds(endpoints),
            "ratio": _display_list(ratios),
            "resolution": _display_list(resolutions),
            "size": _display_list(sizes),
            "combinations": _display_list(_as_list(combinations)),
            "duration": _display_list(durations),
            "max_images": _limit(parameters, capabilities, "max_images", "images", "image_limit", "reference_images"),
            "max_videos": _limit(parameters, capabilities, "max_videos", "videos", "video_limit", "reference_videos"),
            "max_audios": _limit(parameters, capabilities, "max_audios", "audios", "audio_limit", "reference_audios"),
            "output_n": _display_list(n_values),
            "price": _price_text(final_pricing) or UNSYNC,
            "billing_unit": str(_lookup(final_pricing if isinstance(final_pricing, dict) else {}, "unit", "billing_unit", "billingUnit") or UNSYNC),
            "task_path": _task_path(item) or UNSYNC,
            "catalog_version": catalog_version or UNSYNC,
            "pricing_version": pricing_version or UNSYNC,
            "parameters": _strip_secrets(parameters),
            "capabilities": _strip_secrets(capabilities),
            "pricing": _strip_secrets(final_pricing),
            "available": not reasons,
            "unavailable_reason": "；".join(reasons),
            "ratio_values": ratios,
            "resolution_values": resolutions,
            "size_values": sizes,
            "duration_values": durations,
            "n_values": n_values,
        }
        if row["display_name"] in {"", "None"}:
            row["display_name"] = UNSYNC
        if row["vendor_name"] in {"", "None"}:
            row["vendor_name"] = UNSYNC
        table.append(row)
    return {
        "catalog_version": catalog_version or UNSYNC,
        "pricing_version": pricing_version or UNSYNC,
        "models": table,
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _read_error(payload: Any, fallback: str) -> str:
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            message = err.get("message") or err.get("msg")
            if message:
                return str(message)
        for key in ("message", "msg", "error"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        if payload.get("code") not in (None, "", 0, "0"):
            return f"{payload.get('code')}: {payload.get('message') or fallback}"
    return fallback


def _request_id(payload: Any, response: httpx.Response | None = None) -> str:
    if isinstance(payload, dict):
        for key in ("request_id", "requestId", "id"):
            value = str(payload.get(key) or "").strip()
            if value and key != "id":
                return value
        err = payload.get("error")
        if isinstance(err, dict):
            value = str(err.get("request_id") or "").strip()
            if value:
                return value
    if response is not None:
        return str(response.headers.get("x-request-id") or response.headers.get("request-id") or "")
    return ""


def _join_url(base_url: str, path: str) -> str:
    text = str(path or "").strip()
    if text.startswith("http://") or text.startswith("https://"):
        return text
    if not text.startswith("/"):
        text = "/" + text
    if text.startswith("/v1/") and str(base_url).rstrip("/").endswith("/v1"):
        text = text[3:]
    return f"{str(base_url).rstrip('/')}{text}"


def request(
    method: str,
    path: str,
    *,
    json_body: Any = None,
    files: Any = None,
    timeout: float = 60.0,
    creds: dict[str, str] | None = None,
    idempotency_key: str = "",
    extra_headers: dict[str, str] | None = None,
) -> Any:
    creds = creds or credentials()
    url = _join_url(creds["base_url"], path)
    headers = {"Authorization": f"Bearer {creds['api_key']}"}
    if extra_headers:
        headers.update({key: value for key, value in extra_headers.items() if key.lower() != "authorization"})
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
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
            payload: Any = None
            if text:
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError:
                    payload = {"message": text[:500]}
            request_id = _request_id(payload, response)
            if response.status_code == 501:
                raise YoukouError(
                    _read_error(payload, "该 OpenAI 资源未实现（501）"),
                    str((payload or {}).get("code") or "NOT_IMPLEMENTED") if isinstance(payload, dict) else "NOT_IMPLEMENTED",
                    request_id=request_id,
                    status=501,
                    payload=_strip_secrets(payload),
                )
            if response.status_code in {401, 403}:
                raise YoukouError(
                    _read_error(payload, f"鉴权失败（{response.status_code}）"),
                    "AUTH_ERROR",
                    request_id=request_id,
                    status=response.status_code,
                    payload=_strip_secrets(payload),
                )
            failed = response.status_code >= 400
            wrapped = None
            if isinstance(payload, dict) and payload.get("code") not in (None, "", 0, "0"):
                try:
                    wrapped = int(payload.get("code"))
                except (TypeError, ValueError):
                    wrapped = None
                if wrapped is not None and wrapped >= 400:
                    failed = True
            if failed:
                retryable = False
                if isinstance(payload, dict):
                    err = payload.get("error") if isinstance(payload.get("error"), dict) else {}
                    retryable = bool(err.get("retryable")) if err else response.status_code == 429 or response.status_code >= 500
                raise YoukouError(
                    _read_error(payload, f"上游请求失败（{response.status_code}）"),
                    "UPSTREAM_ERROR",
                    retryable=retryable,
                    request_id=request_id,
                    status=response.status_code,
                    payload=_strip_secrets(payload),
                )
            return payload if payload is not None else {}
        except YoukouError:
            raise
        except httpx.TimeoutException as exc:
            last = YoukouError("上游请求超时", "UPSTREAM_TIMEOUT", retryable=True)
            last.__cause__ = exc
            break
        except httpx.HTTPError as exc:
            last = YoukouError("无法连接到上游", "NETWORK_ERROR", retryable=True)
            last.__cause__ = exc
            if method.upper() not in {"GET", "HEAD"}:
                break
            continue
    if last:
        raise last
    raise YoukouError("无法连接到上游", "NETWORK_ERROR", retryable=True)


def fetch_directory(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    creds = credentials(settings)
    models = request("GET", "/models", creds=creds, timeout=45.0)
    catalog = request("GET", "/catalog", creds=creds, timeout=45.0)
    pricing = request("GET", "/pricing", creds=creds, timeout=45.0)
    table = build_catalog_table(models, catalog, pricing)
    return table


def model_row(table: dict[str, Any], model_id: str) -> dict[str, Any]:
    token = str(model_id or "").strip()
    if not token:
        raise YoukouError("还没有确认要对接的模型", "MODEL_NOT_SELECTED")
    for row in table.get("models") or []:
        if str(row.get("id") or "").strip() == token:
            if not row.get("available"):
                raise YoukouError(row.get("unavailable_reason") or "该模型不可用", "MODEL_UNAVAILABLE")
            return row
    raise YoukouError("当前目录没有这个模型", "MODEL_NOT_FOUND")


def require_endpoint(row: dict[str, Any], *needles: str) -> str:
    endpoints = [str(item) for item in (row.get("endpoints") or [])]
    blob = " ".join(endpoints).lower()
    for needle in needles:
        if needle.lower() in blob:
            for item in endpoints:
                if needle.lower() in item.lower():
                    return item if item.startswith("/") else f"/{item.lstrip('/')}"
            return needles[0] if needles[0].startswith("/") else f"/{needles[0]}"
    raise YoukouError("该模型目录未声明此 endpoint，已拦截", "ENDPOINT_UNSUPPORTED")


def _coerce_allowed(value: Any, allowed: list[str], label: str) -> Any:
    if not allowed:
        raise YoukouError(f"{label}未同步，已停止提交", "PARAM_UNSYNCED")
    text = _stringify(value)
    if text and text in allowed:
        return value if not isinstance(value, str) else text
    if len(allowed) == 1 and not text:
        return allowed[0]
    if text:
        raise YoukouError(f"{label}不在目录允许范围：{text}。允许：{' / '.join(allowed)}", "PARAM_NOT_ALLOWED")
    raise YoukouError(f"请选择目录中的{label}。允许：{' / '.join(allowed)}", "PARAM_REQUIRED")


def _int_limit(value: Any) -> int | None:
    text = _stringify(value)
    if not text or text == UNSYNC:
        return None
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def validate_media_counts(row: dict[str, Any], images: list[str], videos: list[str], audios: list[str]) -> None:
    checks = (
        ("参考图", images, row.get("max_images")),
        ("参考视频", videos, row.get("max_videos")),
        ("参考音频", audios, row.get("max_audios")),
    )
    for label, items, raw in checks:
        limit = _int_limit(raw)
        if limit is None:
            if items:
                raise YoukouError(f"{label}上限未同步，已停止提交", "PARAM_UNSYNCED")
            continue
        if len(items) > limit:
            raise YoukouError(f"{label}数量超过目录上限 {limit}", "REF_LIMIT")


def new_idempotency_key() -> str:
    return str(uuid.uuid4())


def upload_file(path: Path, creds: dict[str, str] | None = None) -> str:
    if not path.is_file():
        raise YoukouError("要上传的文件不存在", "FILE_NOT_FOUND")
    mime = MIME.get(path.suffix.lower())
    if not mime:
        raise YoukouError("不支持的参考文件格式", "UNSUPPORTED_FILE")
    with path.open("rb") as handle:
        payload = request(
            "POST",
            "/media/uploads",
            files={"file": (path.name, handle, mime)},
            timeout=120.0,
            creds=creds,
        )
    url = ""
    if isinstance(payload, dict):
        url = str(payload.get("url") or "")
        data = payload.get("data")
        if not url and isinstance(data, dict):
            url = str(data.get("url") or "")
    if not url:
        raise YoukouError("上传未返回 url", "INVALID_RESPONSE")
    return url


def resolve_media(items: list[str], creds: dict[str, str] | None = None) -> list[str]:
    urls: list[str] = []
    for raw in items:
        token = str(raw or "").strip()
        if not token:
            continue
        if token.startswith("http://") or token.startswith("https://"):
            urls.append(token)
            continue
        path = Path(token)
        if path.is_file():
            urls.append(upload_file(path, creds=creds))
            continue
        raise YoukouError("参考素材既不是公网 URL 也不是本地文件", "INVALID_MEDIA")
    return urls


def _task_id(payload: Any) -> str:
    if isinstance(payload, dict):
        for key in ("task_id", "id"):
            value = str(payload.get(key) or "").strip()
            if value:
                return value
        data = payload.get("data")
        if isinstance(data, dict):
            for key in ("task_id", "id"):
                value = str(data.get(key) or "").strip()
                if value:
                    return value
        if isinstance(data, list) and data and isinstance(data[0], dict):
            for key in ("task_id", "id"):
                value = str(data[0].get(key) or "").strip()
                if value:
                    return value
    return ""


def _result_urls(payload: Any) -> list[str]:
    urls: list[str] = []

    def walk(value: Any, depth: int = 0) -> None:
        if depth > 8 or value is None:
            return
        if isinstance(value, str) and value.startswith("http"):
            urls.append(value)
            return
        if isinstance(value, list):
            for item in value:
                walk(item, depth + 1)
            return
        if isinstance(value, dict):
            for key in ("result_url", "url", "image_url", "video_url"):
                item = value.get(key)
                if isinstance(item, str) and item.startswith("http"):
                    urls.append(item)
            for key in ("data", "result", "results", "output", "images", "videos"):
                if key in value:
                    walk(value.get(key), depth + 1)

    walk(payload)
    seen = set()
    unique = []
    for url in urls:
        if url not in seen:
            seen.add(url)
            unique.append(url)
    return unique


def poll_task(row: dict[str, Any], task_id: str, creds: dict[str, str] | None = None, timeout: float = 900.0) -> dict[str, Any]:
    token = str(task_id or "").strip()
    if not token:
        raise YoukouError("没有 task_id", "INVALID_TASK_ID")
    template = str(row.get("task_path") or "")
    if not template or template == UNSYNC:
        kinds = row.get("kinds") or []
        if "video" in kinds:
            template = "/videos/{task_id}"
        elif "image" in kinds:
            template = "/images/{task_id}"
        else:
            raise YoukouError("目录未提供可轮询的 task_path", "TASK_PATH_MISSING")
    path = template.replace("{task_id}", token).replace("{id}", token)
    if not path.startswith("/"):
        path = "/" + path
    deadline = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < deadline:
        payload = request("GET", path, creds=creds, timeout=30.0)
        last = payload if isinstance(payload, dict) else {"data": payload}
        status = str(_lookup(last, "status", "state") or "").strip().lower()
        if status in {"completed", "success", "succeeded"}:
            return last
        if status in {"failed", "cancelled", "canceled", "error"}:
            err = last.get("error") if isinstance(last.get("error"), dict) else {}
            message = err.get("message") if err else _read_error(last, "任务失败")
            raise YoukouError(
                str(message or "任务失败"),
                str(err.get("code") or "TASK_FAILED"),
                retryable=bool(err.get("retryable")) if err else False,
                request_id=_request_id(last),
                task_id=token,
                payload=_strip_secrets(last),
            )
        wait = last.get("next_poll_after_seconds")
        try:
            delay = float(wait) if wait not in (None, "") else 5.0
        except (TypeError, ValueError):
            delay = 5.0
        time.sleep(max(1.0, min(delay, 15.0)))
    raise YoukouError("任务轮询超时", "TASK_TIMEOUT", task_id=token, request_id=_request_id(last))


def create_image(
    row: dict[str, Any],
    prompt: str,
    *,
    images: list[str] | None = None,
    size: str = "",
    n: int = 1,
    extra: dict[str, Any] | None = None,
    creds: dict[str, str] | None = None,
    idempotency_key: str = "",
    edit: bool = False,
) -> dict[str, Any]:
    text = assert_prompt(prompt)
    if not text.strip():
        raise YoukouError("先写提示词", "PROMPT_REQUIRED")
    path = require_endpoint(row, "/images/edits" if edit else "/images/generations", "images/edits" if edit else "images/generations")
    refs = resolve_media(images or [], creds=creds)
    validate_media_counts(row, refs, [], [])
    if edit and not refs:
        raise YoukouError("图片编辑需要参考图", "REF_REQUIRED")
    body: dict[str, Any] = {"model": row["id"], "prompt": text, "images": refs}
    sizes = list(row.get("size_values") or [])
    if sizes:
        body["size"] = _coerce_allowed(size, sizes, "尺寸")
    elif size:
        raise YoukouError("尺寸未同步，已停止提交", "PARAM_UNSYNCED")
    n_values = list(row.get("n_values") or [])
    if n_values:
        body["n"] = int(_coerce_allowed(str(n), n_values, "输出数量"))
    else:
        body["n"] = max(1, int(n or 1))
    if extra:
        for key, value in extra.items():
            if key in {"model", "prompt", "images", "videos", "audios"}:
                continue
            body[key] = value
    payload = request(
        "POST",
        path,
        json_body=body,
        timeout=120.0,
        creds=creds,
        idempotency_key=idempotency_key or new_idempotency_key(),
    )
    urls = _result_urls(payload)
    if urls:
        return {"payload": payload, "urls": urls, "task_id": _task_id(payload), "request_id": _request_id(payload)}
    task_id = _task_id(payload)
    if not task_id:
        raise YoukouError("图片接口没有返回结果或 task_id", "INVALID_RESPONSE", request_id=_request_id(payload), payload=_strip_secrets(payload))
    polled = poll_task(row, task_id, creds=creds, timeout=480.0)
    urls = _result_urls(polled)
    if not urls:
        raise YoukouError("图片任务完成但没有 result_url", "NO_RESULT", task_id=task_id, request_id=_request_id(polled))
    return {"payload": polled, "urls": urls, "task_id": task_id, "request_id": _request_id(polled)}


def create_video(
    row: dict[str, Any],
    prompt: str,
    *,
    images: list[str] | None = None,
    videos: list[str] | None = None,
    audios: list[str] | None = None,
    duration: Any = "",
    ratio: str = "",
    extra: dict[str, Any] | None = None,
    creds: dict[str, str] | None = None,
    idempotency_key: str = "",
) -> dict[str, Any]:
    text = assert_prompt(prompt)
    if not text.strip():
        raise YoukouError("先写提示词", "PROMPT_REQUIRED")
    path = require_endpoint(row, "/videos", "videos")
    creds = creds or credentials()
    image_urls = resolve_media(images or [], creds=creds)
    video_urls = resolve_media(videos or [], creds=creds)
    audio_urls = resolve_media(audios or [], creds=creds)
    validate_media_counts(row, image_urls, video_urls, audio_urls)
    body: dict[str, Any] = {
        "model": row["id"],
        "prompt": text,
        "images": image_urls,
        "videos": video_urls,
        "audios": audio_urls,
    }
    durations = list(row.get("duration_values") or [])
    ratios = list(row.get("ratio_values") or [])
    if durations:
        body["duration"] = _coerce_allowed(duration, durations, "时长")
    elif duration not in (None, ""):
        raise YoukouError("时长未同步，已停止提交", "PARAM_UNSYNCED")
    if ratios:
        body["ratio"] = _coerce_allowed(ratio, ratios, "宽高比")
    elif ratio:
        raise YoukouError("宽高比未同步，已停止提交", "PARAM_UNSYNCED")
    if extra:
        for key, value in extra.items():
            if key in {"model", "prompt", "images", "videos", "audios"}:
                continue
            body[key] = value
    key = idempotency_key or new_idempotency_key()
    payload = request("POST", path, json_body=body, timeout=120.0, creds=creds, idempotency_key=key)
    task_id = _task_id(payload)
    if not task_id:
        raise YoukouError("视频接口没有返回 task_id", "INVALID_RESPONSE", request_id=_request_id(payload), payload=_strip_secrets(payload))
    polled = poll_task(row, task_id, creds=creds, timeout=900.0)
    urls = _result_urls(polled)
    return {
        "payload": polled,
        "urls": urls,
        "task_id": task_id,
        "request_id": _request_id(polled) or _request_id(payload),
        "idempotency_key": key,
    }


def download_result(url: str, dest: Path, creds: dict[str, str] | None = None, task_id: str = "") -> Path:
    token = str(url or "").strip()
    headers = None
    if creds:
        headers = {"Authorization": f"Bearer {creds['api_key']}"}
    if not token and task_id and creds:
        content = f"{creds['base_url']}/videos/{task_id}/content"
        stream_download(content, dest, timeout=180.0, headers=headers)
        return dest
    if not token:
        raise YoukouError("没有可下载的 result_url", "NO_RESULT")
    try:
        stream_download(token, dest, timeout=180.0, headers=headers)
        return dest
    except Exception:
        if task_id and creds:
            content = f"{creds['base_url']}/videos/{task_id}/content"
            stream_download(content, dest, timeout=180.0, headers=headers)
            return dest
        raise
