from __future__ import annotations

import contextlib
import json
import re
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlparse

import httpx

from .errors import SDKError
from .http_util import proxy_env_enabled, proxy_reachable, stream_download, trust_env_modes


URL_RE = re.compile(r"https?://[^\s<>\"'`]+", re.I)
VIDEO_ID_RE = re.compile(
    r"(?:(?:share/)?(?:video|note|jingxuan/video)/|modal_id=)(\d{15,21})"
)
YTDLP_ID_RE = re.compile(r"\[Douyin(?:IE)?\]\s+(\d{15,21})", re.I)
DOUYIN_HOST_MARKERS = (
    "douyin.com",
    "iesdouyin.com",
    "douyinpic.com",
)
PC_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 "
    "Mobile/15E148 Safari/604.1 Aweme 26.2.0"
)
_SHARE_TIMEOUT = httpx.Timeout(connect=12.0, read=25.0, write=25.0, pool=10.0)
_DOWNLOAD_TIMEOUT = httpx.Timeout(connect=15.0, read=180.0, write=60.0, pool=20.0)


def extract_urls(text: str) -> list[str]:
    found: list[str] = []
    for match in URL_RE.finditer(text or ""):
        url = match.group(0).rstrip(").,，。;；]!？?")
        if url and url not in found:
            found.append(url)
    return found


def normalize_share_line(line: str) -> str:
    text = (line or "").strip()
    if not text:
        return ""
    urls = extract_urls(text)
    if not urls:
        return text
    for url in urls:
        if is_douyin_url(url):
            return url
    return urls[0]


def is_douyin_url(url: str) -> bool:
    try:
        host = (urlparse(url).netloc or "").lower().split(":", 1)[0]
    except ValueError:
        return False
    # 仅匹配 douyin.com / iesdouyin.com / douyinpic.com 及其子域名；
    # 避免把 notdouyin.com、douyin.com.evil.example 误判为抖音
    for marker in DOUYIN_HOST_MARKERS:
        if host == marker or host.endswith("." + marker):
            return True
    return False


def _assert_download_url_allowed(url: str) -> None:
    """Q-1 (SSRF) 白名单校验：仅允许 http(s) + 抖音域名。

    与 collect_douyin_urls 的 is_douyin_url 策略保持一致；任意其它域名
    （localhost、内网 IP、云元数据地址等）一律拒绝，防止服务端被当作跳板。
    """
    text = (url or "").strip()
    if not text:
        raise SDKError("链接为空，无法下载。")
    try:
        parsed = urlparse(text)
    except ValueError as exc:
        raise SDKError(f"链接格式不正确：{text[:80]}") from exc
    if parsed.scheme.lower() not in ("http", "https"):
        raise SDKError(f"仅支持 http/https 链接（收到：{parsed.scheme or '空'}）")
    if not is_douyin_url(text):
        host = (parsed.netloc or "").lower().split(":", 1)[0]
        raise SDKError(
            f"仅支持抖音链接（douyin.com / iesdouyin.com / douyinpic.com），已拒绝：{host or text[:60]}"
        )


def _cleanup_partial(dest_dir: Path, token: str) -> None:
    """删除 yt-dlp 中断留下的 .part / .ytdl 半截文件（本次 token 前缀）。"""
    try:
        for leftover in dest_dir.glob(f"douyin_{token}.*"):
            if leftover.suffix in {".part", ".ytdl", ".tmp"} or ".part" in leftover.name:
                with contextlib.suppress(OSError):
                    leftover.unlink(missing_ok=True)
    except OSError:
        pass


def collect_douyin_urls(text: str) -> list[str]:
    """Pull unique Douyin URLs from share text or a multiline paste."""
    found: list[str] = []
    blob = text or ""
    for line in blob.splitlines() or [blob]:
        url = normalize_share_line(line)
        if url and is_douyin_url(url) and url not in found:
            found.append(url)
    for url in extract_urls(blob):
        if is_douyin_url(url) and url not in found:
            found.append(url)
    return found


def _video_id_from_text(text: str) -> str:
    match = VIDEO_ID_RE.search(text or "")
    return match.group(1) if match else ""


def _looks_like_mp4(path: Path) -> bool:
    try:
        head = path.read_bytes()[:12]
    except OSError:
        return False
    return len(head) >= 8 and (head[4:8] == b"ftyp" or head.startswith(b"\x00\x00\x00"))


def _apply_ttwid(client: httpx.Client) -> None:
    """Fetch a guest ttwid so iesdouyin share pages return video JSON."""
    try:
        if client.cookies.get("ttwid", domain="www.iesdouyin.com"):
            return
    except Exception:
        pass
    resp = client.post(
        "https://ttwid.bytedance.com/ttwid/union/register/",
        headers={"Content-Type": "application/json", "User-Agent": PC_UA},
        json={
            "aid": 1768,
            "needFid": False,
            "region": "cn",
            "service": "www.douyin.com",
            "union": True,
        },
    )
    ttwid = resp.cookies.get("ttwid")
    if ttwid:
        client.cookies.set("ttwid", ttwid, domain="www.iesdouyin.com", path="/")


def _resolve_video_id(url: str) -> str:
    found = _video_id_from_text(url)
    if found:
        return found
    headers = {"User-Agent": MOBILE_UA}
    for trust_env in trust_env_modes():
        try:
            with httpx.Client(
                follow_redirects=False,
                trust_env=trust_env,
                timeout=_SHARE_TIMEOUT,
                headers=headers,
            ) as client:
                _apply_ttwid(client)
                current = url
                for _ in range(8):
                    resp = client.get(current)
                    loc = resp.headers.get("location") or ""
                    blob = " ".join(
                        [
                            str(resp.url),
                            loc,
                            resp.text[:16000] if resp.status_code == 200 else "",
                        ]
                    )
                    found = _video_id_from_text(blob)
                    if found:
                        return found
                    if loc and resp.status_code in {301, 302, 303, 307, 308}:
                        current = urljoin(str(resp.url), loc)
                        continue
                    break
        except httpx.HTTPError:
            continue
    return ""


def _parse_share_item(html: str) -> dict[str, Any]:
    marker = "window._ROUTER_DATA"
    idx = html.find(marker)
    if idx < 0:
        raise SDKError("抖音分享页没有视频数据")
    start = html.find("{", idx)
    end = html.find("</script>", start)
    if start < 0 or end < 0:
        raise SDKError("抖音分享页数据格式异常")
    data = json.loads(html[start:end].strip().rstrip(";"))
    loader = data.get("loaderData") or {}
    page = None
    for value in loader.values():
        if isinstance(value, dict) and isinstance(value.get("videoInfoRes"), dict):
            page = value
            break
    items = ((page or {}).get("videoInfoRes") or {}).get("item_list") or []
    if not items or not isinstance(items[0], dict):
        raise SDKError("该抖音链接没有可提取的视频")
    return items[0]


def _item_play_urls(item: dict[str, Any]) -> list[str]:
    video = item.get("video") if isinstance(item.get("video"), dict) else {}
    out: list[str] = []
    seen: set[str] = set()
    for key in ("play_addr", "download_addr"):
        block = video.get(key) if isinstance(video.get(key), dict) else {}
        for raw in block.get("url_list") or []:
            url = str(raw or "").replace("/playwm/", "/play/").replace("playwm", "play")
            if url and url not in seen:
                seen.add(url)
                out.append(url)
    return out


def _fill_meta(meta: dict[str, Any] | None, item: dict[str, Any]) -> None:
    if meta is None:
        return
    meta["title"] = str(item.get("desc") or "").strip()
    video = item.get("video") if isinstance(item.get("video"), dict) else {}
    cover = video.get("cover") if isinstance(video.get("cover"), dict) else {}
    urls = cover.get("url_list") or []
    meta["thumbnail"] = str(urls[0] if urls else "")
    try:
        duration = float(video.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    meta["duration"] = duration / 1000.0 if duration > 1000 else duration


def _fetch_share_item(video_id: str) -> dict[str, Any]:
    last: BaseException | None = None
    for trust_env in trust_env_modes():
        try:
            with httpx.Client(
                follow_redirects=True,
                trust_env=trust_env,
                timeout=_SHARE_TIMEOUT,
                headers={"User-Agent": MOBILE_UA, "Referer": "https://www.iesdouyin.com/"},
            ) as client:
                _apply_ttwid(client)
                for path in (f"/share/video/{video_id}/", f"/share/note/{video_id}/"):
                    resp = client.get(f"https://www.iesdouyin.com{path}")
                    if resp.status_code >= 400 or "window._ROUTER_DATA" not in resp.text:
                        continue
                    return _parse_share_item(resp.text)
                last = SDKError("抖音分享页未返回视频信息")
        except (httpx.HTTPError, SDKError, json.JSONDecodeError, ValueError) as exc:
            last = exc
            continue
    raise SDKError("无法打开抖音分享页") from last


def _download_share_video(
    video_id: str,
    dest_dir: Path,
    token: str,
    progress_callback: Callable[[int], None] | None,
    meta: dict[str, Any] | None,
) -> Path:
    item = _fetch_share_item(video_id)
    play_urls = _item_play_urls(item)
    if not play_urls:
        raise SDKError("该抖音内容没有可下载的视频（可能是图文）")
    dest = dest_dir / f"douyin_{token}.mp4"
    last: BaseException | None = None
    for play_url in play_urls:
        try:
            written = stream_download(
                play_url,
                dest,
                on_progress=progress_callback,
                timeout=_DOWNLOAD_TIMEOUT,
                headers={"User-Agent": MOBILE_UA, "Referer": "https://www.iesdouyin.com/"},
            )
            if written >= 40_000 and _looks_like_mp4(dest):
                _fill_meta(meta, item)
                return dest
            last = SDKError("下载到的文件不是视频")
        except Exception as exc:
            last = exc
            continue
    raise SDKError(str(last) if last else "抖音视频下载失败") from last


def _friendly_ytdlp_error(message: str) -> str:
    text = (message or "").strip()
    if "Fresh cookies" in text:
        return "抖音当前接口需要登录态。已改走分享页提取，请重新点「开始提取」。"
    if "Unsupported URL" in text:
        return "无法识别该抖音链接。请粘贴 v.douyin.com 分享口令或完整视频链接。"
    line = text.splitlines()[-1] if text else "下载失败"
    return line


def _ytdlp_opts(outtmpl: str, hook: Callable[[dict], None]) -> dict[str, Any]:
    # Flags aligned with ReClip: no-playlist, best merge to mp4, no extra site headers.
    opts: dict[str, Any] = {
        "outtmpl": outtmpl,
        "format": "bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 30,
        "progress_hooks": [hook],
    }
    if proxy_env_enabled() and not proxy_reachable():
        opts["proxy"] = ""
    return opts


def _download_ytdlp(
    url: str,
    dest_dir: Path,
    token: str,
    progress_callback: Callable[[int], None] | None,
    meta: dict[str, Any] | None,
) -> Path:
    """ReClip-style yt-dlp download: CLI-equivalent Python API, merge to mp4."""
    try:
        import yt_dlp
    except ImportError as exc:
        raise SDKError("缺少 yt-dlp，请先运行：pip install yt-dlp") from exc

    outtmpl = str(dest_dir / f"douyin_{token}.%(ext)s")

    def hook(status: dict) -> None:
        if not progress_callback or status.get("status") != "downloading":
            return
        total = status.get("total_bytes") or status.get("total_bytes_estimate") or 0
        downloaded = status.get("downloaded_bytes") or 0
        if total:
            progress_callback(max(1, min(99, int(downloaded * 100 / total))))

    opts = _ytdlp_opts(outtmpl, hook)
    try:
        ydl = yt_dlp.YoutubeDL({**opts, "impersonate": "chrome"})
    except Exception:
        ydl = yt_dlp.YoutubeDL(opts)

    try:
        with ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                raise SDKError("未能解析该抖音链接")
            if meta is not None:
                meta["title"] = str(info.get("title") or "").strip()
                meta["thumbnail"] = str(info.get("thumbnail") or "").strip()
                try:
                    meta["duration"] = float(info.get("duration") or 0)
                except (TypeError, ValueError):
                    meta["duration"] = 0.0
            filepath = Path(ydl.prepare_filename(info))
            if info.get("ext") and filepath.suffix != f".{info['ext']}":
                merged = filepath.with_suffix(".mp4")
                if merged.exists():
                    filepath = merged
            if not filepath.exists():
                candidates = sorted(
                    dest_dir.glob(f"douyin_{token}.*"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if not candidates:
                    raise SDKError("抖音视频下载失败：未找到输出文件")
                filepath = candidates[0]
    except SDKError:
        raise
    except Exception as exc:
        message = str(exc).strip() or exc.__class__.__name__
        raise SDKError(f"抖音视频提取失败：{_friendly_ytdlp_error(message)}") from exc

    if progress_callback:
        progress_callback(100)
    return filepath


def download_video(
    url: str,
    dest_dir: Path,
    *,
    progress_callback: Callable[[int], None] | None = None,
    meta: dict[str, Any] | None = None,
) -> Path:
    """Download a Douyin/share video.

    Prefer the iesdouyin share page (no login cookies). If that cannot
    resolve the ID, fall back to ReClip-style yt-dlp; if yt-dlp only gets
    as far as a video ID then dies on cookies, retry the share page.
    """
    # Q-1 (SSRF): 本函数是服务端主动外发的唯一出口，必须做协议 + 域名白名单，
    # 否则 normalize_share_line 透传的任意 URL 会被 yt-dlp 代为抓取（本机/内网探测）。
    _assert_download_url_allowed(url)
    dest_dir.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:10]
    last_err: BaseException | None = None
    video_id = _resolve_video_id(url)

    if video_id:
        try:
            path = _download_share_video(video_id, dest_dir, token, progress_callback, meta)
            if progress_callback:
                progress_callback(100)
            return path
        except Exception as exc:
            last_err = exc

    try:
        return _download_ytdlp(url, dest_dir, token, progress_callback, meta)
    except Exception as exc:
        match = YTDLP_ID_RE.search(str(exc) or "")
        retry_id = match.group(1) if match else ""
        if retry_id and retry_id != video_id:
            try:
                path = _download_share_video(
                    retry_id, dest_dir, token, progress_callback, meta
                )
                if progress_callback:
                    progress_callback(100)
                return path
            except Exception as share_exc:
                last_err = share_exc
        _cleanup_partial(dest_dir, token)
        if isinstance(last_err, SDKError):
            raise last_err from exc
        if isinstance(exc, SDKError):
            raise
        message = str(exc).strip() or exc.__class__.__name__
        raise SDKError(f"抖音视频提取失败：{_friendly_ytdlp_error(message)}") from exc
