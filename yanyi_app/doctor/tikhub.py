"""TikHub：拉抖音作品详情、评论、播放地址。密钥只存在账号医生设置里。"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

import httpx

from ..errors import SDKError
from ..http_util import trust_env_modes

BASE = "https://api.tikhub.io"
TIMEOUT = httpx.Timeout(connect=12.0, read=45.0, write=20.0, pool=10.0)


def tikhub_key() -> str:
    from .store import load_settings

    return str(load_settings().get("tikhub_key") or "").strip()


def has_tikhub() -> bool:
    return bool(tikhub_key())


def _get(path: str, params: dict[str, Any]) -> Any:
    key = tikhub_key()
    if not key:
        raise SDKError("请在视频分析设置中配置 TikHub 密钥")
    query = "&".join(f"{name}={quote(str(value), safe='')}" for name, value in params.items() if value is not None and str(value) != "")
    url = f"{BASE}{path}"
    if query:
        url = f"{url}?{query}"
    headers = {"Authorization": f"Bearer {key}"}
    last: BaseException | None = None
    for trust_env in trust_env_modes():
        try:
            with httpx.Client(follow_redirects=True, trust_env=trust_env, timeout=TIMEOUT) as client:
                response = client.get(url, headers=headers)
            try:
                payload = response.json() if response.content else {}
            except json.JSONDecodeError:
                payload = {}
            if response.status_code == 401 or (isinstance(payload, dict) and int(payload.get("code") or 0) in {401, 403}):
                raise SDKError("TikHub 密钥无效或已过期")
            if response.status_code == 429 or (isinstance(payload, dict) and int(payload.get("code") or 0) == 429):
                raise SDKError("TikHub 请求太频繁，请稍后再试")
            if response.status_code >= 400:
                msg = ""
                if isinstance(payload, dict):
                    msg = str(payload.get("message_zh") or payload.get("message") or payload.get("detail") or "")
                raise SDKError(msg or f"TikHub 请求失败（{response.status_code}）")
            if isinstance(payload, dict) and payload.get("code") not in (None, 200, "200"):
                msg = str(payload.get("message_zh") or payload.get("message") or "TikHub 没有返回数据")
                raise SDKError(msg)
            return payload
        except SDKError:
            raise
        except httpx.TimeoutException as exc:
            last = SDKError("TikHub 请求超时，请稍后重试")
            last.__cause__ = exc
            break
        except httpx.HTTPError as exc:
            last = SDKError("无法连接到 TikHub，请检查网络")
            last.__cause__ = exc
            continue
    raise last or SDKError("无法连接到 TikHub")


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _aweme(payload: Any) -> dict[str, Any]:
    root = _as_dict(payload)
    data = root.get("data")
    if isinstance(data, dict):
        detail = data.get("aweme_detail")
        if isinstance(detail, dict) and (detail.get("aweme_id") or detail.get("desc") is not None):
            return detail
        items = data.get("aweme_list") or data.get("aweme_details")
        if isinstance(items, list) and items and isinstance(items[0], dict):
            return items[0]
        if data.get("aweme_id") or isinstance(data.get("video"), dict):
            return data
        nested = data.get("data")
        if isinstance(nested, dict):
            return _aweme({"data": nested})
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return data[0]
    if root.get("aweme_id"):
        return root
    return {}


def _urls_from_addr(block: Any) -> list[str]:
    item = _as_dict(block)
    out: list[str] = []
    for raw in item.get("url_list") or []:
        url = str(raw or "").replace("/playwm/", "/play/").replace("playwm", "play").strip()
        if url and url not in out:
            out.append(url)
    return out


def _play_urls(aweme: dict[str, Any]) -> list[str]:
    video = _as_dict(aweme.get("video"))
    out: list[str] = []
    for key in ("play_addr", "download_addr", "play_addr_265", "play_addr_h264"):
        for url in _urls_from_addr(video.get(key)):
            if url not in out:
                out.append(url)
    for rate in video.get("bit_rate") or []:
        if not isinstance(rate, dict):
            continue
        for url in _urls_from_addr(rate.get("play_addr")):
            if url not in out:
                out.append(url)
    return out


def _int(value: Any) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def summarize(aweme: dict[str, Any]) -> dict[str, Any]:
    stats = _as_dict(aweme.get("statistics"))
    author = _as_dict(aweme.get("author"))
    video = _as_dict(aweme.get("video"))
    duration = _int(video.get("duration"))
    if duration > 1000:
        duration = duration / 1000.0
    play = _int(stats.get("play_count") or stats.get("aweme_play_count") or stats.get("live_watch_count"))
    return {
        "aweme_id": str(aweme.get("aweme_id") or aweme.get("awemeId") or "").strip(),
        "title": str(aweme.get("desc") or "").strip(),
        "author": str(author.get("nickname") or "").strip(),
        "uid": str(author.get("unique_id") or author.get("short_id") or "").strip(),
        "duration": duration,
        "play": play,
        "like": _int(stats.get("digg_count")),
        "comment": _int(stats.get("comment_count")),
        "share": _int(stats.get("share_count")),
        "collect": _int(stats.get("collect_count")),
        "play_urls": _play_urls(aweme),
    }


def fetch_video(share_url: str) -> dict[str, Any]:
    share_url = str(share_url or "").strip()
    if not share_url:
        raise SDKError("没有可用的抖音链接")
    last = SDKError("TikHub 没有返回这条视频")
    for path, params in (
        ("/api/v1/douyin/app/v3/fetch_one_video_by_share_url", {"share_url": share_url}),
        ("/api/v1/douyin/web/fetch_one_video_by_share_url", {"share_url": share_url}),
        ("/api/v1/hybrid/video_data", {"url": share_url}),
    ):
        try:
            payload = _get(path, params)
        except SDKError as exc:
            last = exc
            continue
        aweme = _aweme(payload)
        if aweme:
            info = summarize(aweme)
            if info.get("aweme_id") or info.get("play_urls") or info.get("title"):
                return info
    raise last


def fetch_comments(aweme_id: str, *, count: int = 20) -> list[dict[str, str]]:
    aweme_id = str(aweme_id or "").strip()
    if not aweme_id:
        return []
    try:
        payload = _get(
            "/api/v1/douyin/app/v3/fetch_video_comments",
            {"aweme_id": aweme_id, "cursor": 0, "count": max(5, min(30, count))},
        )
    except SDKError:
        return []
    data = _as_dict(_as_dict(payload).get("data"))
    rows = data.get("comments") or data.get("comment_list") or data.get("comments_list") or []
    if not isinstance(rows, list):
        return []
    out: list[dict[str, str]] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or item.get("content") or "").strip()
        if not text:
            continue
        user = _as_dict(item.get("user") or item.get("author"))
        out.append({
            "text": text[:120],
            "user": str(user.get("nickname") or "").strip()[:20],
            "like": str(_int(item.get("digg_count") or item.get("like_count"))),
        })
        if len(out) >= 15:
            break
    return out


def fetch_play_url(aweme_id: str) -> str:
    aweme_id = str(aweme_id or "").strip()
    if not aweme_id:
        return ""
    try:
        payload = _get(
            "/api/v1/douyin/web/fetch_video_high_quality_play_url",
            {"aweme_id": aweme_id, "region": "CN"},
        )
    except SDKError:
        return ""
    data = _as_dict(_as_dict(payload).get("data"))
    return str(data.get("original_video_url") or data.get("play_url") or data.get("url") or "").strip()
