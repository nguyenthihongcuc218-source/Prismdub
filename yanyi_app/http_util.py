"""HTTP helpers that survive a dead local proxy (e.g. Clash 127.0.0.1:7890)."""

from __future__ import annotations

import os
import socket
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlparse

import httpx

BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
PROXY_ENV_NAMES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy")


def _proxy_looks_local(value: str) -> bool:
    low = (value or "").strip().lower()
    return "127.0.0.1" in low or "localhost" in low or "::1" in low


def _proxy_target(value: str) -> tuple[str, int] | None:
    raw = (value or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urlparse(raw)
    host = (parsed.hostname or "").strip()
    if not host:
        return None
    port = parsed.port or (443 if (parsed.scheme or "").lower() == "https" else 80)
    return host, int(port)


def proxy_env_enabled() -> bool:
    return any(str(os.environ.get(name) or "").strip() for name in PROXY_ENV_NAMES)


def local_proxy_configured() -> bool:
    return any(_proxy_looks_local(os.environ.get(name) or "") for name in PROXY_ENV_NAMES)


def proxy_reachable(timeout: float = 0.35) -> bool:
    seen: set[tuple[str, int]] = set()
    for name in PROXY_ENV_NAMES:
        target = _proxy_target(os.environ.get(name) or "")
        if not target or target in seen:
            continue
        seen.add(target)
        host, port = target
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def disable_dead_proxy_env() -> bool:
    """兼容旧调用：仅检测死代理，不再全局 pop 环境变量。

    原因：os.environ.pop 是进程级且不可恢复，多线程竞态，后启动的代理永不生效。
    新逻辑靠每个 httpx.Client 传 trust_env=False/True 实现直连优先，无需改全局。
    返回 True 表示检测到死代理（调用方无需处理，仅提示）。
    """
    if not proxy_env_enabled():
        return False
    return not proxy_reachable()


def trust_env_modes() -> Iterator[bool]:
    """Direct first. Only use env proxy when that port is actually listening."""
    yield False
    if proxy_env_enabled() and proxy_reachable():
        yield True


def http_client(**kwargs: Any) -> httpx.Client:
    """Always default to direct; env proxy often points at a closed Clash port."""
    options = {"follow_redirects": True, "trust_env": False, **kwargs}
    return httpx.Client(**options)


IDEMPOTENT_METHODS = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}


def request_resilient(method: str, url: str, *, timeout: Any = 60.0, headers: dict[str, str] | None = None, **kwargs: Any) -> httpx.Response:
    """Try direct connection, then a living system proxy.

    非幂等方法（POST/PATCH 等）只尝试一次：直连失败后不再通过代理重发。
    """
    merged = {"User-Agent": BROWSER_UA, **(headers or {})}
    safe_to_retry = method.upper() in IDEMPOTENT_METHODS
    last: BaseException | None = None
    for trust_env in trust_env_modes():
        try:
            with httpx.Client(follow_redirects=True, trust_env=trust_env, timeout=timeout) as client:
                return client.request(method, url, headers=merged, **kwargs)
        except httpx.HTTPError as exc:
            last = exc
            if not safe_to_retry:
                break
            continue
    assert last is not None
    raise last


def stream_download(url: str, dest: Any, *, on_progress: Any = None, timeout: Any = None, headers: dict[str, str] | None = None) -> int:
    """Download a URL to dest, trying direct then a living proxy. Returns bytes written."""
    from pathlib import Path

    path = Path(dest)
    path.parent.mkdir(parents=True, exist_ok=True)
    merged = {"User-Agent": BROWSER_UA, **(headers or {})}
    last: BaseException | None = None
    for trust_env in trust_env_modes():
        try:
            written = 0
            with httpx.Client(follow_redirects=True, trust_env=trust_env, timeout=timeout) as client:
                with client.stream("GET", url, headers=merged) as response:
                    if response.status_code >= 400:
                        last = RuntimeError(f"HTTP {response.status_code}")
                        continue
                    total = int(response.headers.get("content-length") or 0)
                    with path.open("wb") as handle:
                        for chunk in response.iter_bytes(1024 * 256):
                            handle.write(chunk)
                            written += len(chunk)
                            if on_progress and total:
                                on_progress(max(1, min(99, int(written * 100 / total))))
            return written
        except (httpx.HTTPError, OSError) as exc:
            last = exc
            continue
    # 两种模式都失败：清掉半截文件，避免残留打不开的损坏文件
    if path.is_file():
        try:
            path.unlink()
        except OSError:
            pass
    assert last is not None
    raise last


def friendly_connect_error(exc: BaseException) -> str:
    text = str(exc)
    refused = "10061" in text or "积极拒绝" in text or "connection refused" in text.lower()
    if refused:
        return "本机代理未开启，已改为直连。请再点一次重试；需要翻墙时再打开代理。"
    return text
