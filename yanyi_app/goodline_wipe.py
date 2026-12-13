"""Goodline / simplemokey 去字幕 API。

文档：POST https://goodline.simplemokey.com/api/openAi
- Header: authorization: GOLDEN_xxx
- 提交 biz=aiRemoveSubtitleSubmitTask（需公网可访问的视频 URL）
- 查询 biz=aiRemoveSubtitleProgress
- videoName 为擦除区域像素坐标 x1_y1_x2_y2
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import httpx

from .errors import SDKError

from .audio_helpers import NO_WINDOW  # 平台辅助常量(已从 local_dub.audio 迁移)
from .config import DATA_DIR, ensure_dirs
from .cos_upload import cos_configured, delete_from_cos, upload_to_cos  # COS 上传(已从 goodline_wipe 迁移)
from .http_util import BROWSER_UA, friendly_connect_error, request_resilient, stream_download, trust_env_modes
from .wipe_env import goodline_api_base, goodline_api_key

# 公共图床上传超时：连接 15 秒，读写各 5 分钟，避免对端挂起导致任务线程永久阻塞
_UPLOAD_TIMEOUT = httpx.Timeout(connect=15.0, read=300.0, write=300.0, pool=30.0)

# 图床拉取失败熔断保护与图床健康度管理（持久化到磁盘，重启不失忆）
_CIRCUIT_LOCK = threading.Lock()
_CIRCUIT_PATH = DATA_DIR / "goodline_circuit.json"
_RECENT_FETCH_FAILS = 0
_LAST_FETCH_FAIL_TIME = 0.0


def _load_circuit() -> None:
    global _RECENT_FETCH_FAILS, _LAST_FETCH_FAIL_TIME
    try:
        if not _CIRCUIT_PATH.exists():
            return
        data = json.loads(_CIRCUIT_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            _RECENT_FETCH_FAILS = int(data.get("fails") or 0)
            _LAST_FETCH_FAIL_TIME = float(data.get("at") or 0)
    except (OSError, ValueError, json.JSONDecodeError):
        pass


def _save_circuit() -> None:
    try:
        ensure_dirs()
        _CIRCUIT_PATH.write_text(
            json.dumps({"fails": _RECENT_FETCH_FAILS, "at": _LAST_FETCH_FAIL_TIME}, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass


_load_circuit()
# 某个图床一旦在远端拉取失败，对其惩罚降级（记录失败时间，短时间内不再优先使用）
_HOST_FAIL_COOLDOWN: dict[str, float] = {}
# 轮换游标：避免所有并发任务扎堆同一个图床
_HOST_ROUND_ROBIN = 0


def record_remote_fetch_failure(host_name: str) -> None:
    """当 Goodline 服务端提示拉取文件失败时触发，熔断防空扣费并封禁该图床。"""
    global _RECENT_FETCH_FAILS, _LAST_FETCH_FAIL_TIME
    with _CIRCUIT_LOCK:
        _RECENT_FETCH_FAILS += 1
        _LAST_FETCH_FAIL_TIME = time.time()
        if host_name:
            # 惩罚该图床 30 分钟
            _HOST_FAIL_COOLDOWN[host_name] = time.time() + 1800.0
    _save_circuit()


def record_remote_fetch_success(host_name: str) -> None:
    """成功处理完成时重置熔断计数器。"""
    global _RECENT_FETCH_FAILS
    with _CIRCUIT_LOCK:
        _RECENT_FETCH_FAILS = 0
        if host_name in _HOST_FAIL_COOLDOWN:
            _HOST_FAIL_COOLDOWN.pop(host_name, None)
    _save_circuit()


def check_fetch_circuit_breaker() -> None:
    """检查是否处于熔断状态。若最近连续发生远端拉取失败，暂停后续提交以防连环扣费。"""
    with _CIRCUIT_LOCK:
        # 如果最近 10 分钟内发生过远端拉取失败，且连续失败次数 >= 2
        if _RECENT_FETCH_FAILS >= 2 and (time.time() - _LAST_FETCH_FAIL_TIME) < 600.0:
            remaining = int(600.0 - (time.time() - _LAST_FETCH_FAIL_TIME))
            raise SDKError(
                f"【防扣费熔断拦截】上游 Goodline 服务器拉取图床出现连续异常。为防止继续扣费，"
                f"已自动暂停新任务提交（剩余冷却时间约 {remaining} 秒）。"
                f"请稍候再试，或联系客服退回之前失败任务的额度。"
            )


ProgressCallback = Callable[[str, int], None]
CloudTaskCallback = Callable[[str, str], None]
DONE = {"success", "succeed", "succeeded", "done", "finished", "ok"}
FAIL = {"failed", "fail", "error", "cancelled", "canceled"}
WAIT = {"waiting", "wait", "queued", "queue", "pending"}
DOING = {"doing", "processing", "running", "progress"}

_quota_lock = threading.Lock()
_quota: dict[str, Any] = {
    "left_seconds": None,
    "updated_at": "",
    "batch_notice": False,
    "notice_id": "",
}
QUOTA_PATH = DATA_DIR / "goodline_quota.json"


def _load_quota() -> None:
    ensure_dirs()
    if not QUOTA_PATH.exists():
        return
    try:
        data = json.loads(QUOTA_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(data, dict):
        return
    seconds = _as_seconds(data.get("left_seconds"))
    if seconds is None:
        return
    with _quota_lock:
        _quota["left_seconds"] = seconds
        _quota["updated_at"] = str(data.get("updated_at") or "").strip()


def _save_quota() -> None:
    try:
        ensure_dirs()
        with _quota_lock:
            payload = {
                "left_seconds": _quota.get("left_seconds"),
                "updated_at": _quota.get("updated_at") or "",
            }
        QUOTA_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _as_seconds(value: Any) -> float | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if seconds < 0:
        return 0.0
    return seconds


def record_left_seconds(value: Any) -> None:
    """文档：提交任务成功时 data.leftSeconds 为账户剩余可处理秒数。"""
    seconds = _as_seconds(value)
    if seconds is None:
        return
    with _quota_lock:
        _quota["left_seconds"] = seconds
        _quota["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _save_quota()


def mark_wipe_batch_idle() -> None:
    """本批去水印全部结束后，让前端弹出一次剩余额度。"""
    with _quota_lock:
        if _quota.get("left_seconds") is None:
            return
        _quota["batch_notice"] = True
        _quota["notice_id"] = uuid.uuid4().hex[:8]


def quota_status() -> dict[str, Any]:
    with _quota_lock:
        return {
            "left_seconds": _quota.get("left_seconds"),
            "updated_at": _quota.get("updated_at") or "",
            "batch_notice": bool(_quota.get("batch_notice")),
            "notice_id": _quota.get("notice_id") or "",
        }


_load_quota()


def _mask(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if len(value) < 8:
        return "已填写"
    return f"{value[:6]}········{value[-4:]}"


def _request(biz: str, payload: dict[str, Any], *, timeout: float = 60.0) -> Any:
    key = goodline_api_key()
    if not key:
        raise SDKError("未配置 Goodline 去字幕密钥（authorization / GOLDEN_…）")
    body = {"biz": biz, **payload}
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "authorization": key,
    }
    url = goodline_api_base()
    try:
        response = request_resilient("POST", url, timeout=timeout, json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise SDKError(f"连接 Goodline 失败：{friendly_connect_error(exc)}") from exc
    try:
        data = response.json()
    except Exception as exc:
        raise SDKError(f"Goodline 返回非 JSON（HTTP {response.status_code}）") from exc
    if not isinstance(data, dict):
        raise SDKError("Goodline 返回格式异常")
    code = data.get("code")
    try:
        code_num = int(code)
    except (TypeError, ValueError):
        code_num = -1
    msg = str(data.get("msg") or data.get("message") or "").strip()
    if response.status_code >= 400 or code_num != 0:
        if code_num == -25 or "欠费" in msg:
            raise SDKError(msg or "Goodline 额度不足（欠费）")
        if "授权" in msg or "鉴权" in msg or code_num in {-1, 401, 403}:
            raise SDKError(msg or "Goodline 授权失败，请检查 GOLDEN_ 密钥")
        raise SDKError(msg or f"Goodline 业务失败（code {code_num}）")
    inner = data.get("data")
    if isinstance(inner, dict):
        record_left_seconds(inner.get("leftSeconds") if inner.get("leftSeconds") is not None else inner.get("left_seconds"))
    return inner


def probe_video(path: Path) -> dict[str, Any]:
    """Return width/height/duration_seconds/file_size_mb."""
    path = Path(path)
    size_mb = round(path.stat().st_size / (1024 * 1024), 2)
    width = height = 0
    duration = 0.0
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        try:
            from .local_dub.audio import _which_exe

            ffprobe = _which_exe("ffprobe") or ""
        except Exception:
            ffprobe = ""
    if ffprobe:
        try:
            proc = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=width,height:format=duration",
                    "-of",
                    "json",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                **NO_WINDOW,
            )
            payload = json.loads(proc.stdout or "{}")
            streams = payload.get("streams") or []
            if streams:
                width = int(streams[0].get("width") or 0)
                height = int(streams[0].get("height") or 0)
            fmt = payload.get("format") or {}
            try:
                duration = float(fmt.get("duration") or 0)
            except (TypeError, ValueError):
                duration = 0.0
        except Exception:
            pass
    if width <= 0 or height <= 0 or duration <= 0:
        try:
            import cv2

            capture = cv2.VideoCapture(str(path))
            try:
                if width <= 0:
                    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                if height <= 0:
                    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                if duration <= 0:
                    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
                    frames = float(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                    if fps > 0 and frames > 0:
                        duration = frames / fps
            finally:
                capture.release()
        except Exception:
            pass
    if width <= 0 or height <= 0:
        raise SDKError("无法读取视频分辨率，Goodline 去字幕需要宽高信息")
    if duration <= 0:
        duration = 1.0
    if duration > 600:
        raise SDKError(f"视频时长 {int(duration)} 秒超过 Goodline 上限 600 秒")
    return {
        "width": width,
        "height": height,
        "duration": max(1, int(round(duration))),
        "file_size_mb": max(0.01, size_mb),
        "resolution": f"{width}x{height}",
    }


def _pixel_box(
    width: int,
    height: int,
    *,
    method: str,
    region: dict[str, float] | None,
) -> tuple[int, int, int, int]:
    if method in {"all_area", "full", "fullscreen"} or not region:
        return 0, 0, width, height
    x = min(0.98, max(0.0, float(region.get("x", 0))))
    y = min(0.98, max(0.0, float(region.get("y", 0))))
    w = min(1.0 - x, max(0.02, float(region.get("w", 1))))
    h = min(1.0 - y, max(0.02, float(region.get("h", 0.18))))
    x1 = max(0, min(width - 1, int(round(x * width))))
    y1 = max(0, min(height - 1, int(round(y * height))))
    x2 = max(x1 + 1, min(width, int(round((x + w) * width))))
    y2 = max(y1 + 1, min(height, int(round((y + h) * height))))
    return x1, y1, x2, y2


# 公网链接预检超时：连接 10 秒、读 20 秒，取头部 64KB 验证可下载且速度正常
_VERIFY_TIMEOUT = httpx.Timeout(connect=10.0, read=20.0, write=20.0, pool=10.0)


def _verify_public_url(url: str, expected_size: int = 0) -> tuple[bool, str]:
    """提交任务前预检：确认公网链接能正常下载（Range 验证头部数据，并验证 Content-Length / 状态码）。

    背景：Goodline 后端拉不到链接会把任务标记失败并返回
    "dwf:获取文件大小失败/Connection aborted" 之类的 emsg，但费用已扣。
    提交前先自检能挡掉死链/上传不完整/图床返回异常页的情况。
    """

    last = ""
    for trust_env in trust_env_modes():
        try:
            with httpx.Client(follow_redirects=True, trust_env=trust_env, timeout=_VERIFY_TIMEOUT) as client:
                # stream 只读前 64KB 就关连接：图床忽略 Range 返回 200 大文件时不进内存
                with client.stream("GET", url, headers={"User-Agent": BROWSER_UA, "Range": "bytes=0-65535"}) as resp:
                    if resp.status_code not in (200, 206):
                        last = f"HTTP {resp.status_code}"
                        continue
                    head = b""
                    try:
                        for chunk in resp.iter_bytes(8192):
                            head += chunk
                            if len(head) >= 65536:
                                break
                    except Exception:
                        pass
                    cr = resp.headers.get("content-range") or ""
                    status = resp.status_code
                # stream 已关闭，下面只用内存中的 head/cr/status 做判断
            if status in (200, 206):
                # 校验是否有数据
                if len(head) == 0:
                    last = "返回内容为空"
                    continue
                # 如果返回了 content-range，校验总大小
                if "/" in cr and expected_size > 0:
                    try:
                        total_bytes = int(cr.split("/")[-1])
                        if total_bytes < expected_size * 0.9:
                            last = f"文件大小异常 ({total_bytes} < {expected_size})"
                            continue
                    except (ValueError, TypeError):
                        pass
                return True, ""
            last = f"HTTP {status}"
        except Exception as exc:  # noqa: BLE001 - 任何网络异常都视为不可下载
            last = friendly_connect_error(exc)
            continue
    return False, last or "无法连接"


def _upload_tencent_cos(path: Path) -> tuple[str, str]:
    """上传本地视频到腾讯云 COS（已迁移到 cos_upload.py，保留此桩兼容旧调用）。"""
    return upload_to_cos(path, purpose="wipe_temp")


def _delete_tencent_cos(file_key: str) -> None:
    """清理 COS 临时文件（已迁移到 cos_upload.py，保留此桩兼容旧调用）。"""
    delete_from_cos(file_key)


def _upload_public(path: Path, progress_callback: ProgressCallback | None = None) -> tuple[str, str, str]:
    """Host local file on a temporary public URL (Goodline requires reachable http(s)).
    返回 (url, host_name, cleanup_handle)
    """
    global _HOST_ROUND_ROBIN
    last_error = ""

    # 第一优先级：若配置了腾讯云 COS，优先走国内官方高速专线
    if cos_configured():
        if progress_callback:
            progress_callback("uploading", 8)
        try:
            url, cos_key = _upload_tencent_cos(path)
            if url and str(url).startswith("http"):
                ok, why = _verify_public_url(url, expected_size=path.stat().st_size)
                if ok:
                    print(f"[goodline] 腾讯云 COS 高速直传成功: {url[:80]}...")
                    return url, "tencent_cos", cos_key
                print(f"[goodline] 腾讯云 COS 预检异常 ({why})，将尝试备用图床")
        except Exception as exc:
            print(f"[goodline] 腾讯云 COS 上传失败 ({friendly_connect_error(exc)})，将尝试备用图床")

    base_attempts: list[tuple[str, Any]] = [
        ("tmpfiles", _upload_tmpfiles),
        ("catbox", _upload_catbox),
        ("litterbox", _upload_litterbox),
        ("transfer.sh", _upload_transfer),
        ("0x0.st", _upload_0x0),
    ]

    now = time.time()
    with _CIRCUIT_LOCK:
        # 过滤处于冷却降级状态的图床
        active_attempts = [
            (name, sender) for name, sender in base_attempts
            if _HOST_FAIL_COOLDOWN.get(name, 0.0) <= now
        ]
        if not active_attempts:
            # 如果全都在冷却中，则放行所有
            active_attempts = list(base_attempts)

        # 轮换机制：按 _HOST_ROUND_ROBIN 循环起始位置，避免多个并发任务全选第一个图床
        n = len(active_attempts)
        start_idx = _HOST_ROUND_ROBIN % n
        _HOST_ROUND_ROBIN = (_HOST_ROUND_ROBIN + 1) % n
        attempts = active_attempts[start_idx:] + active_attempts[:start_idx]

    expected_size = path.stat().st_size
    total = len(attempts)
    for index, (name, sender) in enumerate(attempts):
        if progress_callback:
            progress_callback("uploading", 6 + int(index * 10 / max(1, total)))
        try:
            url = sender(path)
            if url and str(url).startswith("http"):
                url = str(url).split()[0]
                ok, why = _verify_public_url(url, expected_size=expected_size)
                if ok:
                    print(f"[goodline] 公网地址预检通过（{name}）：{url}")
                    return url, name, ""
                last_error = f"{name}: 链接预检不可下载（{why}），换下一家"
                print(f"[goodline] {last_error}")
                continue
            last_error = f"{name}: 未返回下载地址"
        except Exception as exc:
            last_error = f"{name}: {friendly_connect_error(exc)}"
    raise SDKError(
        "无法把本地视频传到公网地址供 Goodline 拉取。"
        f"将自动改走其它已配置通道。详情：{last_error}"
    )


def _post_file(url: str, path: Path, *, data: dict[str, str] | None = None, file_field: str = "fileToUpload") -> httpx.Response:
    last: BaseException | None = None
    for trust_env in trust_env_modes():
        try:
            with path.open("rb") as handle:
                files = {file_field: (path.name, handle, "video/mp4")}
                with httpx.Client(follow_redirects=True, trust_env=trust_env, timeout=_UPLOAD_TIMEOUT) as client:
                    return client.post(url, data=data or {}, files=files, headers={"User-Agent": BROWSER_UA})
        except httpx.HTTPError as exc:
            last = exc
            continue
    assert last is not None
    raise last


def _upload_litterbox(path: Path) -> str:
    response = _post_file(
        "https://litterbox.catbox.moe/resources/internals/api.php",
        path,
        data={"reqtype": "fileupload", "time": "72h"},
    )
    text = (response.text or "").strip()
    if response.status_code < 300 and text.startswith("http"):
        return text.split()[0]
    raise RuntimeError(f"HTTP {response.status_code} {text[:120]}")


def _upload_catbox(path: Path) -> str:
    response = _post_file("https://catbox.moe/user/api.php", path, data={"reqtype": "fileupload"})
    text = (response.text or "").strip()
    if response.status_code < 300 and text.startswith("http"):
        return text.split()[0]
    raise RuntimeError(f"HTTP {response.status_code} {text[:120]}")


def _upload_tmpfiles(path: Path) -> str:
    response = _post_file("https://tmpfiles.org/api/v1/upload", path, file_field="file")
    try:
        payload = response.json()
    except Exception:
        payload = {}
    url = ""
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict):
            url = str(data.get("url") or "").strip()
    if url.startswith("http") and "/dl/" not in url:
        url = url.replace("tmpfiles.org/", "tmpfiles.org/dl/", 1)
    if response.status_code < 300 and url.startswith("http"):
        return url
    raise RuntimeError(f"HTTP {response.status_code} {(response.text or '')[:120]}")


def _upload_transfer(path: Path) -> str:
    last: BaseException | None = None
    target = f"https://transfer.sh/{path.name}"
    for trust_env in trust_env_modes():
        try:
            with path.open("rb") as handle:
                with httpx.Client(follow_redirects=True, trust_env=trust_env, timeout=_UPLOAD_TIMEOUT) as client:
                    response = client.put(target, content=handle, headers={"User-Agent": BROWSER_UA, "Max-Days": "1"})
            text = (response.text or "").strip()
            if response.status_code < 300 and text.startswith("http"):
                return text.split()[0]
            last = RuntimeError(f"HTTP {response.status_code} {text[:120]}")
        except httpx.HTTPError as exc:
            last = exc
            continue
    assert last is not None
    raise last


def _upload_0x0(path: Path) -> str:
    response = _post_file("https://0x0.st", path, file_field="file")
    text = (response.text or "").strip()
    if response.status_code < 300 and text.startswith("http"):
        return text.split()[0]
    raise RuntimeError(f"HTTP {response.status_code} {text[:120]}")


def submit_task(
    *,
    video_url: str,
    file_size_mb: float,
    duration: int,
    resolution: str,
    video_name: str,
    cover_url: str = "",
) -> dict[str, Any]:
    data = _request(
        "aiRemoveSubtitleSubmitTask",
        {
            "fileSize": float(file_size_mb),
            "duration": int(duration),
            "resolution": resolution,
            "videoName": video_name,
            "coverUrl": cover_url or "",
            "url": video_url,
        },
        timeout=90.0,
    )
    if not isinstance(data, dict):
        raise SDKError("Goodline 提交成功但未返回 taskId")
    task_id = str(data.get("taskId") or data.get("task_id") or "").strip()
    if not task_id:
        raise SDKError("Goodline 提交成功但未返回 taskId")
    left = data.get("leftSeconds")
    record_left_seconds(left)
    return {
        "task_id": task_id,
        "left_seconds": left,
    }


def query_progress(task_ids: str | list[str]) -> list[dict[str, Any]]:
    if isinstance(task_ids, list):
        joined = ",".join(str(item).strip() for item in task_ids if str(item).strip())
    else:
        joined = str(task_ids or "").strip()
    if not joined:
        raise SDKError("缺少 Goodline taskId")
    data = _request("aiRemoveSubtitleProgress", {"taskId": joined}, timeout=60.0)
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        return [data]
    return []


def left_seconds() -> float | None:
    """文档没有独立余额接口，只在提交成功时返回 leftSeconds。"""
    return quota_status().get("left_seconds")


def status_summary() -> dict[str, object]:
    key = goodline_api_key()
    quota = quota_status()
    return {
        "configured": bool(key),
        "ok": bool(key),
        "masked": _mask(key),
        "base": goodline_api_base(),
        "message": "" if key else "未填写 Goodline GOLDEN_ 密钥",
        "left_seconds": quota.get("left_seconds"),
        "updated_at": quota.get("updated_at") or "",
        "batch_notice": quota.get("batch_notice"),
        "notice_id": quota.get("notice_id") or "",
    }


def _download(url: str, dest: Path, progress_callback: ProgressCallback | None = None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        def on_progress(percent: int) -> None:
            if progress_callback:
                progress_callback("downloading", percent)

        # 连接 15 秒、读停滞 5 分钟：避免对端挂起导致任务线程永久阻塞
        written = stream_download(url, dest, on_progress=on_progress, timeout=httpx.Timeout(connect=15.0, read=300.0, write=60.0, pool=30.0))
    except Exception as exc:
        raise SDKError(f"下载 Goodline 成片失败：{friendly_connect_error(exc)}") from exc
    if written <= 0:
        raise SDKError("Goodline 成片文件为空")
    if progress_callback:
        progress_callback("downloading", 100)
    return dest


# Goodline 服务端拉取公网链接失败的 emsg 特征词
# （如 "dwf:获取文件大小失败，错误:('Connection aborted.', …)"，费用已扣但任务失败）
_FETCH_FAIL_PATTERNS = ("获取文件大小", "connection aborted", "下载失败", "拉取", "无法访问", "timeout")


def _is_remote_fetch_fail(emsg: str) -> bool:
    low = (emsg or "").lower()
    return any(p in low for p in _FETCH_FAIL_PATTERNS)


def wipe_video(
    source: Path,
    *,
    dest_dir: Path | None = None,
    kind: str = "subtitle",
    method: str | None = None,
    region: dict[str, float] | None = None,
    poll_interval: float = 3.0,
    timeout: float = 1800.0,
    progress_callback: ProgressCallback | None = None,
    resume_task_id: str | None = None,
    resume_result_url: str | None = None,
    on_cloud_task: CloudTaskCallback | None = None,
) -> Path:
    del kind  # Goodline 文档仅覆盖去字幕；整屏擦字同样走同一接口
    path = Path(source)
    if not path.is_file():
        raise SDKError(f"待处理文件不存在：{path}")
    if not goodline_api_key():
        raise SDKError("请先在设置中填写 Goodline 去字幕密钥（GOLDEN_…）")

    task_id = str(resume_task_id or "").strip()
    result_url = str(resume_result_url or "").strip()
    host_name = ""
    cleanup_handle = ""

    if not task_id:
        # 提交前检查熔断器，若上游已连环拉取失败则暂停提交防继续扣费
        check_fetch_circuit_breaker()

        meta = probe_video(path)
        mode = (method or "").strip().lower() or "sel_area"
        if mode not in {"sel_area", "all_area"}:
            mode = "sel_area"
        if mode == "sel_area" and region is None:
            region = {"x": 0.0, "y": 0.78, "w": 1.0, "h": 0.18}
        x1, y1, x2, y2 = _pixel_box(meta["width"], meta["height"], method=mode, region=region)
        video_name = f"{x1}_{y1}_{x2}_{y2}"

        if progress_callback:
            progress_callback("uploading", 5)
        public_url, host_name, cleanup_handle = _upload_public(path, progress_callback)
        if progress_callback:
            progress_callback("creating", 30)
        created = submit_task(
            video_url=public_url,
            file_size_mb=float(meta["file_size_mb"]),
            duration=int(meta["duration"]),
            resolution=str(meta["resolution"]),
            video_name=video_name,
        )
        task_id = created["task_id"]
        if on_cloud_task:
            on_cloud_task(task_id, "")
        if progress_callback:
            progress_callback("queued", 35)
    elif on_cloud_task:
        on_cloud_task(task_id, result_url)

    # 提交已成功（费用已产生）：此后任何失败都不应触发通道回退，否则会双通道双扣费
    def _post_submit_error(message: str) -> SDKError:
        return SDKError(f"Goodline 任务已提交（#{task_id}，费用已产生），{message}")

    if not result_url:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                rows = query_progress(task_id)
            except Exception as exc:
                raise _post_submit_error(f"查询进度失败：{friendly_connect_error(exc)}") from exc
            row = next((item for item in rows if str(item.get("taskId") or "") == task_id), rows[0] if rows else {})
            status = str(row.get("status") or "").strip().lower()
            emsg = str(row.get("emsg") or row.get("msg") or "").strip()
            if status in DONE:
                result_url = str(row.get("resultUrl") or row.get("result_url") or "").strip()
                if not result_url:
                    raise _post_submit_error("标记成功但没有返回 resultUrl")
                if on_cloud_task:
                    on_cloud_task(task_id, result_url)
                if host_name:
                    record_remote_fetch_success(host_name)
                break
            if status in FAIL:
                detail = emsg or "Goodline 去字幕失败"
                if _is_remote_fetch_fail(detail):
                    if host_name:
                        record_remote_fetch_failure(host_name)
                    detail += (
                        f"。这是 Goodline 服务器拉取临时网盘链接失败（图床: {host_name or '未知'}，网络中断），"
                        "本条费用已被扣除，可凭任务号联系 Goodline 客服申请退回；"
                        "系统已将该图床临时降级并激活防扣费熔断保护。"
                    )
                raise _post_submit_error(detail)
            if progress_callback:
                if status in WAIT:
                    progress_callback("queued", 42)
                else:
                    progress_callback("processing", 55)
            time.sleep(poll_interval)
        else:
            raise _post_submit_error("去字幕超时，请稍后用同一密钥查询任务进度")

    out_dir = Path(dest_dir or path.parent)
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / f"{path.stem}_goodline_{uuid.uuid4().hex[:6]}.mp4"
    if progress_callback:
        progress_callback("downloading", 80)

    def on_dl(stage: str, percent: int) -> None:
        if progress_callback:
            progress_callback(stage, 80 + int(percent * 0.19))

    try:
        _download(result_url, dest, on_dl)
    finally:
        # 去水印下载成功或终止后，自动清理腾讯云 COS 上的临时视频，防止存储桶持续产生存储费用
        if cleanup_handle and host_name == "tencent_cos":
            threading.Thread(target=_delete_tencent_cos, args=(cleanup_handle,), daemon=True).start()

    if progress_callback:
        progress_callback("done", 100)
    return dest
