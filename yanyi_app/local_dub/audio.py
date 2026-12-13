"""分离视频原音频 / ffmpeg 辅助。"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from ..audio_helpers import NO_WINDOW


def _bundled_dirs() -> list[Path]:
    """随包 ffmpeg 可能所在目录（打包后优先查这里，回退 PATH）。

    注意：这里只做"相对可执行文件"的推导，不硬编码开发机路径。
    """
    dirs: list[Path] = []
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
        dirs.extend([base / "_internal" / "bin", base / "bin"])
    else:
        # 源码运行：允许通过环境变量指定（打包脚本会读出但运行期不依赖硬编码）
        env_dir = os.environ.get("YANYI_FFMPEG_DIR", "").strip()
        if env_dir:
            dirs.append(Path(env_dir))
    return dirs


def _which_exe(name: str) -> str:
    """优先在随包目录里找 ffmpeg/ffprobe，找不到再回退 PATH。"""
    exe_name = f"{name}.exe" if os.name == "nt" else name
    for folder in _bundled_dirs():
        candidate = folder / exe_name
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return shutil.which(name) or ""


def ensure_ffmpeg() -> str:
    exe = _which_exe("ffmpeg")
    if not exe:
        raise RuntimeError(
            "未找到 ffmpeg。请先安装并把它加入 PATH：https://www.gyan.dev/ffmpeg/builds/"
        )
    return exe


def ensure_ffprobe() -> str:
    exe = _which_exe("ffprobe")
    if not exe:
        raise RuntimeError("未找到 ffprobe（通常随 ffmpeg 一起安装）。")
    return exe


def run(cmd: list[str], timeout: int = 600) -> None:
    """执行 ffmpeg 命令。失败时抛出带 stderr 的异常。"""
    try:
        proc = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            timeout=timeout, **NO_WINDOW
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"命令超时 (>{timeout}s), 已终止:\n"
            f"  {' '.join(cmd[:8])}..."
        )
    if proc.returncode != 0:
        raise RuntimeError(
            f"命令失败: {' '.join(cmd)}\nSTDERR:\n{proc.stderr[-2000:]}"
        )


def probe_duration(path: str | Path) -> float:
    ffprobe = ensure_ffprobe()
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **NO_WINDOW,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffprobe 无法读取时长: {path}\n"
            f"  returncode={proc.returncode}\n"
            f"  stderr={proc.stderr or '(空)'}\n"
            f"  stdout={proc.stdout or '(空)'}"
        )
    return float(proc.stdout.strip() or 0.0)


def extract_audio(video: str | Path, out_wav: str | Path) -> Path:
    """分离音频为 16kHz 单声道 wav，供阿里 ASR 转写。"""
    ffmpeg = ensure_ffmpeg()
    out = Path(out_wav)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        if out.exists() and out.stat().st_size > 0:
            src_mtime = Path(video).stat().st_mtime if Path(video).exists() else 0
            if out.stat().st_mtime >= src_mtime:
                return out
    except OSError:
        pass
    run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(video),
            "-vn",
            "-acodec",
            "pcm_s16le",
            "-ar",
            "16000",
            "-ac",
            "1",
            str(out),
        ]
    )
    return out
