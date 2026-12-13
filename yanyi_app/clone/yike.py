"""万镜一刻视频生成：open.yikeai.com 开放平台 API Key 方式。"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from ..errors import SDKError
from ..http_util import stream_download, trust_env_modes
from . import store

API_VERSION = "2026-07-07"
DEFAULT_ENDPOINT = "https://yike.cn-shanghai.aliyuncs.com"
SUBMIT_ACTION = "SubmitVideoGenerationJob"
GET_ACTION = "GetVideoGenerationJob"
POLL_INTERVAL = 6.0

MODELS = {
    "wan3.0-video": {
        "label": "万相 3.0",
        "max_images": 10,
        "max_videos": 5,
        "min_duration": 4,
        "max_duration": 30,
        "allow_adaptive": True,
        "allow_480p": True,
        "allow_audio_ref": True,
    },
    "wan3.0-video-prime": {
        "label": "万相 3.0 高速",
        "max_images": 10,
        "max_videos": 5,
        "min_duration": 4,
        "max_duration": 30,
        "allow_adaptive": True,
        "allow_480p": True,
        "allow_audio_ref": True,
    },
    "happyhorse-1.1": {
        "label": "HappyHorse 1.1",
        "max_images": 8,
        "max_videos": 1,
        "min_duration": 4,
        "max_duration": 15,
        "allow_adaptive": False,
        "allow_480p": False,
        "allow_audio_ref": False,
    },
}
MODEL_ALIASES = {
    "wan": "wan3.0-video",
    "h3": "happyhorse-1.1",
    "aliyun:wan-3.0": "wan3.0-video",
    "aliyun:wan3.0": "wan3.0-video",
    "wan-3.0": "wan3.0-video",
    "wan3.0": "wan3.0-video",
    "happyhorse": "happyhorse-1.1",
    "happyhorse-1.0": "happyhorse-1.1",
}
ENDPOINTS = {
    "cn-shanghai": "https://yike.cn-shanghai.aliyuncs.com",
    "ap-southeast-1": "https://yike.ap-southeast-1.aliyuncs.com",
}

# 万镜一刻积分按刊例人民币折算：基础套餐约 1 积分 = 0.1 元。
# 万相 3.0 参考生视频：输入片 + 成片都按秒；HappyHorse 1.1：按成片秒数。
YUAN_PER_CREDIT = 0.1
RMB_PER_SEC = {
    "wan3.0-video": {"480P": 0.3, "720P": 0.6, "1080P": 1.2, "bill_input": True},
    "wan3.0-video-prime": {"480P": 0.45, "720P": 0.9, "1080P": 1.8, "bill_input": True},
    "happyhorse-1.1": {"720P": 1.08, "1080P": 1.44, "bill_input": False},
}


class YikeError(SDKError):
    def __init__(self, message: str, code: str = "YIKE_ERROR", *, retryable: bool = False, payload: Any = None):
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.payload = payload


def normalize_endpoint(value: str = "") -> str:
    text = str(value or "").strip()
    if not text:
        return DEFAULT_ENDPOINT
    lowered = text.lower()
    if lowered in ENDPOINTS:
        return ENDPOINTS[lowered]
    if lowered in {"shanghai", "cn-shanghai", "华东2", "上海"}:
        return ENDPOINTS["cn-shanghai"]
    if lowered in {"singapore", "ap-southeast-1", "新加坡"}:
        return ENDPOINTS["ap-southeast-1"]
    if "://" not in text:
        text = "https://" + text
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise YikeError("万镜一刻接口地址格式不对", "INVALID_ENDPOINT")
    return f"{parsed.scheme}://{parsed.netloc}"


def normalize_model(value: str = "") -> str:
    token = str(value or "").strip()
    key = token.lower()
    if key in MODEL_ALIASES:
        return MODEL_ALIASES[key]
    if token in MODELS:
        return token
    if key in {item.lower() for item in MODELS}:
        return next(name for name in MODELS if name.lower() == key)
    return "wan3.0-video"


def model_spec(model: str) -> dict[str, Any]:
    return dict(MODELS.get(normalize_model(model)) or MODELS["wan3.0-video"])


def utc_date() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def api_headers(api_key: str, action: str, *, date: str = "") -> dict[str, str]:
    key = str(api_key or "").strip()
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    return {
        "Authorization": key,
        "x-acs-action": str(action or "").strip(),
        "x-acs-version": API_VERSION,
        "x-acs-date": date or utc_date(),
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }


def clamp_duration(seconds: float, model: str = "wan3.0-video") -> int:
    spec = model_spec(model)
    value = int(round(float(seconds or spec["min_duration"])))
    return max(int(spec["min_duration"]), min(int(spec["max_duration"]), value))


def duration_choices(model: str = "wan3.0-video") -> list[str]:
    spec = model_spec(model)
    hi = int(spec["max_duration"])
    choices = ["auto", "5", "10", "15"]
    if hi >= 30:
        choices.append("30")
    return choices


def resolution_choices(model: str = "wan3.0-video") -> list[str]:
    choices = ["720P", "1080P"]
    if model_spec(model).get("allow_480p"):
        choices.append("480P")
    return choices


def normalize_output_seconds(value: Any, model: str = "wan3.0-video") -> str:
    token = str(value or "auto").strip().lower()
    if token in {"", "auto", "segment", "follow", "0"}:
        return "auto"
    try:
        number = float(token)
    except (TypeError, ValueError):
        return "auto"
    return str(clamp_duration(number, model))


def resolve_output_seconds(value: Any, segment_seconds: float, model: str = "wan3.0-video") -> int:
    token = normalize_output_seconds(value, model)
    if token == "auto":
        return clamp_duration(segment_seconds, model)
    return clamp_duration(float(token), model)


def credits_per_sec(model: str = "wan3.0-video", resolution: str = "1080P") -> float:
    name = normalize_model(model)
    res = normalize_resolution(resolution, name)
    row = RMB_PER_SEC.get(name) or RMB_PER_SEC["wan3.0-video"]
    yuan = float(row.get(res) or row.get("720P") or 0.6)
    return round(yuan / YUAN_PER_CREDIT, 2)


def bills_input_video(model: str = "wan3.0-video") -> bool:
    row = RMB_PER_SEC.get(normalize_model(model)) or RMB_PER_SEC["wan3.0-video"]
    return bool(row.get("bill_input", True))


def format_credits(value: float) -> str:
    number = round(max(0.0, float(value or 0)), 1)
    if abs(number - round(number)) < 0.05:
        return str(int(round(number)))
    return f"{number:.1f}"


def public_credit_rates() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in MODELS:
        out[name] = {
            "bill_input": bills_input_video(name),
            "per_sec": {res: credits_per_sec(name, res) for res in resolution_choices(name)},
        }
    return out


def estimate_credits(
    *,
    model: str = "wan3.0-video",
    resolution: str = "1080P",
    output_seconds: Any = "auto",
    segments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    name = normalize_model(model)
    res = normalize_resolution(resolution, name)
    rate = credits_per_sec(name, res)
    take_input = bills_input_video(name)
    rows = [item for item in (segments or []) if isinstance(item, dict)]
    total = 0.0
    billed = 0.0
    for item in rows:
        inn = max(0.0, float(item.get("duration") or 0))
        out = float(resolve_output_seconds(output_seconds, inn or 5, name))
        span = (inn + out) if take_input else out
        billed += span
        total += span * rate
    return {
        "model": name,
        "resolution": res,
        "rate": rate,
        "bill_input": take_input,
        "segments": len(rows),
        "billed_seconds": round(billed, 2),
        "credits": round(total, 1),
        "text": f"预计约 {format_credits(total)} 积分" if rows else f"{format_credits(rate)} 积分/秒",
    }


def normalize_resolution(value: str, model: str = "wan3.0-video") -> str:
    token = str(value or "720P").strip().upper().replace(" ", "")
    if token in {"480", "480P"}:
        token = "480P"
    elif token in {"720", "720P", "768P", "768"}:
        token = "720P"
    elif token in {"1080", "1080P", "2K", "4K"}:
        token = "1080P"
    else:
        token = "720P"
    if token == "480P" and not model_spec(model).get("allow_480p"):
        return "720P"
    return token


def aspect_from_size(width: int, height: int) -> str:
    w = max(0, int(width or 0))
    h = max(0, int(height or 0))
    if w <= 0 or h <= 0:
        return "16:9"
    ratio = w / h
    choices = (
        (16 / 9, "16:9"),
        (9 / 16, "9:16"),
        (1.0, "1:1"),
        (4 / 3, "4:3"),
        (3 / 4, "3:4"),
        (21 / 9, "21:9"),
    )
    return min(choices, key=lambda item: abs(item[0] - ratio))[1]


def normalize_aspect(ratio: str, model: str = "wan3.0-video", *, width: int = 0, height: int = 0) -> str:
    token = str(ratio or "").strip() or "16:9"
    allowed = {"16:9", "9:16", "4:3", "3:4", "1:1", "21:9"}
    spec = model_spec(model)
    if spec.get("allow_adaptive"):
        allowed.add("adaptive")
    if token in allowed:
        return token
    if token in {"auto", "adaptive"}:
        if spec.get("allow_adaptive"):
            return "adaptive"
        return aspect_from_size(width, height)
    return aspect_from_size(width, height)


def build_medias(image_urls: list[str], video_urls: list[str], model: str = "wan3.0-video") -> list[dict[str, str]]:
    spec = model_spec(model)
    images = [str(item).strip() for item in image_urls if str(item).strip()][: int(spec["max_images"])]
    videos = [str(item).strip() for item in video_urls if str(item).strip()][: int(spec["max_videos"])]
    medias: list[dict[str, str]] = [{"Type": "image", "Url": url} for url in images]
    medias.extend({"Type": "video", "Url": url} for url in videos)
    return medias


def build_submit_params(
    prompt: str,
    *,
    image_urls: list[str],
    video_urls: list[str],
    duration: float,
    resolution: str = "720P",
    ratio: str = "16:9",
    model: str = "wan3.0-video",
    width: int = 0,
    height: int = 0,
    enable_audio: bool = True,
) -> dict[str, str]:
    text = str(prompt or "").strip()
    if not text:
        raise YikeError("先写提示词", "PROMPT_REQUIRED")
    name = normalize_model(model)
    medias = build_medias(image_urls, video_urls, name)
    if not medias:
        raise YikeError("视频生成需要产品图或参考视频", "REF_REQUIRED")
    if not any(item["Type"] == "image" for item in medias):
        raise YikeError("请先上传至少一张产品图", "REF_REQUIRED")
    if not any(item["Type"] == "video" for item in medias):
        raise YikeError("缺少要复刻的参考视频", "REF_REQUIRED")
    payload = {
        "Prompt": text,
        "Medias": medias,
    }
    params = {
        "ClientToken": uuid.uuid4().hex,
        "JobType": "reference_to_video",
        "Model": name,
        "Scene": "general",
        "Input": json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        "JobParameters": json.dumps(
            {"EnableAudio": bool(enable_audio), "Watermark": False, "PromptExtend": False},
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        "Resolution": normalize_resolution(resolution, name),
        "AspectRatio": normalize_aspect(ratio, name, width=width, height=height),
        "Duration": str(clamp_duration(duration, name)),
        "N": "1",
    }
    return params


def _read_error(payload: Any, fallback: str) -> str:
    if isinstance(payload, dict):
        for key in ("Message", "message", "ErrorMessage", "errorMessage", "error_message", "msg"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        err = payload.get("error") or payload.get("Error")
        if isinstance(err, dict):
            text = str(err.get("message") or err.get("Message") or "").strip()
            if text:
                return text
        if isinstance(err, str) and err.strip():
            return err.strip()
        code = str(payload.get("Code") or payload.get("code") or "").strip()
        if code and code.lower() not in {"success", "ok", "0"}:
            return code
    return fallback


def _is_rpc_error(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    code = str(payload.get("Code") or payload.get("code") or "").strip()
    if not code:
        return False
    return code.lower() not in {"success", "ok", "0", "200"}


def _job_id(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    for key in ("JobId", "jobId", "job_id"):
        value = str(payload.get(key) or "").strip()
        if value:
            return value
    job = payload.get("VideoGenerationJob")
    if isinstance(job, dict):
        return str(job.get("JobId") or job.get("jobId") or "").strip()
    return ""


def _parse_jsonish(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    text = str(value or "").strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {}


def _job_body(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    job = payload.get("VideoGenerationJob")
    return job if isinstance(job, dict) else payload


def _status_of(payload: Any) -> str:
    job = _job_body(payload)
    return str(job.get("Status") or job.get("status") or job.get("state") or "").strip()


def _video_url(payload: Any) -> str:
    job = _job_body(payload)
    output = _parse_jsonish(job.get("Output") or job.get("output"))
    medias = output.get("Medias") if isinstance(output, dict) else None
    if isinstance(medias, list):
        for item in medias:
            if not isinstance(item, dict):
                continue
            url = str(item.get("OutputUrl") or item.get("outputUrl") or item.get("Url") or item.get("url") or "").strip()
            if url.startswith("http"):
                return url
    for key in ("OutputUrl", "outputUrl", "video_url", "url"):
        url = str(job.get(key) or "").strip()
        if url.startswith("http"):
            return url
    return ""


def request(action: str, params: dict[str, Any] | None = None, *, timeout: float = 60.0, creds: dict[str, str] | None = None) -> Any:
    creds = creds or store.yike_creds()
    url = normalize_endpoint(creds.get("endpoint") or creds.get("base_url") or "")
    headers = api_headers(creds["api_key"], action)
    body = {key: "" if value is None else str(value) for key, value in (params or {}).items()}
    body.setdefault("Format", "JSON")
    last: BaseException | None = None
    for trust_env in trust_env_modes():
        try:
            with httpx.Client(follow_redirects=True, trust_env=trust_env, timeout=timeout) as client:
                response = client.post(url + "/", headers=headers, data=body)
            text = response.text
            payload: Any = None
            if text:
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError:
                    payload = {"message": text[:500]}
            if response.status_code >= 400:
                raise YikeError(
                    _read_error(payload, f"万镜一刻请求失败（{response.status_code}）"),
                    "UPSTREAM_ERROR",
                    retryable=response.status_code == 429 or response.status_code >= 500,
                    payload=payload,
                )
            if _is_rpc_error(payload):
                raise YikeError(_read_error(payload, "万镜一刻返回错误"), "UPSTREAM_ERROR", payload=payload)
            return payload if payload is not None else {}
        except YikeError:
            raise
        except httpx.TimeoutException as exc:
            last = YikeError("万镜一刻请求超时", "UPSTREAM_TIMEOUT", retryable=True)
            last.__cause__ = exc
            break
        except httpx.HTTPError as exc:
            last = YikeError("无法连接到万镜一刻", "NETWORK_ERROR", retryable=True)
            last.__cause__ = exc
            break
    if last:
        raise last
    raise YikeError("无法连接到万镜一刻", "NETWORK_ERROR", retryable=True)


def create_reference_video(
    prompt: str,
    *,
    image_urls: list[str],
    video_urls: list[str],
    duration: float,
    resolution: str = "720P",
    ratio: str = "16:9",
    model: str = "wan3.0-video",
    width: int = 0,
    height: int = 0,
    creds: dict[str, str] | None = None,
) -> dict[str, Any]:
    params = build_submit_params(
        prompt,
        image_urls=image_urls,
        video_urls=video_urls,
        duration=duration,
        resolution=resolution,
        ratio=ratio,
        model=model,
        width=width,
        height=height,
    )
    payload = request(SUBMIT_ACTION, params, timeout=120.0, creds=creds)
    token = _job_id(payload)
    if not token:
        raise YikeError("万镜一刻没有返回 JobId", "INVALID_RESPONSE", payload=payload)
    return {
        "task_id": token,
        "payload": payload,
        "duration": int(params["Duration"]),
        "resolution": params["Resolution"],
        "model": params["Model"],
        "aspect_ratio": params["AspectRatio"],
    }


def poll(task_id: str, *, creds: dict[str, str] | None = None, timeout: float = 900.0) -> dict[str, Any]:
    token = str(task_id or "").strip()
    if not token:
        raise YikeError("没有 JobId", "INVALID_TASK_ID")
    deadline = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < deadline:
        payload = request(GET_ACTION, {"JobId": token}, timeout=30.0, creds=creds)
        last = payload if isinstance(payload, dict) else {"data": payload}
        status = _status_of(last)
        lowered = status.lower()
        if lowered in {"finished", "succeeded", "success", "completed", "done"}:
            url = _video_url(last)
            if not url:
                raise YikeError("任务完成但没有视频地址", "NO_RESULT", payload=last)
            return {"payload": last, "url": url, "task_id": token, "status": status}
        if lowered in {"failed", "fail", "error", "cancelled", "canceled"}:
            raise YikeError(_read_error(_job_body(last) or last, "万镜一刻生成失败"), "TASK_FAILED", payload=last)
        time.sleep(POLL_INTERVAL)
    raise YikeError("万镜一刻轮询超时", "TASK_TIMEOUT", payload=last)


def download(url: str, dest: Path) -> Path:
    stream_download(str(url), dest, timeout=180.0)
    return dest


def publish_file(path: Path) -> str:
    if not path.is_file():
        raise SDKError("要上传的文件不存在")
    try:
        from ..cos_upload import upload_to_cos

        url, _key = upload_to_cos(path, purpose="clone_ref")
        return url
    except Exception:
        pass
    leftover = store.optional_youkou_creds()
    if leftover:
        try:
            from ..canvas import youkou

            return youkou.upload_file(path, creds=leftover)
        except Exception:
            pass
    raise SDKError("参考文件需要公网地址。请到系统设置填写腾讯云 COS")
