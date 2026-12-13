"""Frozen-aware paths: resources from the bundle, writable data in a safe location."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _default_writable_root() -> Path:
    """%LOCALAPPDATA%/Yanyi；若存在旧版 LipSyncStudio 目录则迁过去。"""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
    new = Path(base) / "Yanyi"
    old = Path(base) / "LipSyncStudio"
    if old.exists() and not new.exists():
        try:
            old.rename(new)
        except OSError:
            return old
    return new


def app_dir() -> Path:
    """Writable application root.

    打包后优先用 exe 旁目录（默认安装在 %localappdata% 下可写，保持老用户数据原位）；
    若 exe 所在目录不可写（如绿色版拷到 Program Files），回退到
    %LOCALAPPDATA%/Yanyi，避免 PermissionError 导致任务全失败。
    """
    if is_frozen():
        exe_dir = Path(sys.executable).resolve().parent
        try:
            if os.access(exe_dir, os.W_OK | os.X_OK):
                probe = exe_dir / ".write_test"
                try:
                    probe.touch(exist_ok=True)
                    probe.unlink(missing_ok=True)
                    return exe_dir
                except OSError:
                    pass
        except Exception:
            pass
        fallback = _default_writable_root()
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback
    return Path(__file__).resolve().parent.parent


def resource_dir() -> Path:
    """Read-only bundled files (PyInstaller _MEIPASS or project root)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def web_dir() -> Path:
    candidates = (
        Path(__file__).resolve().parent / "web",
        app_dir() / "web",
    )
    for path in candidates:
        if (path / "index.html").is_file():
            return path
    return Path(__file__).resolve().parent / "web"
