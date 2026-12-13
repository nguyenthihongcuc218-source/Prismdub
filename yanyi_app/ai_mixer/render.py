"""按原声句子裁切后再拼接，保留原音轨。不混新配音。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, Callable

from ..audio_helpers import NO_WINDOW
from ..errors import SDKError
from ..local_dub.audio import ensure_ffmpeg
from ..mixer import engine as mixer_engine

CancelCb = Callable[[], None]


def _raise_if(cancel: CancelCb | None) -> None:
    if cancel:
        cancel()


def _kill_proc_tree(proc: "subprocess.Popen[str] | None") -> None:
    """B02: Windows 上 terminate() 对 ffmpeg 无效，必须 taskkill /F /T（见 canvas_host._kill）。"""
    if not proc or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **NO_WINDOW,
            )
        else:
            proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _run_ffmpeg(cmd: list[str], cancel: CancelCb | None = None, timeout: int = 600) -> bool:
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **NO_WINDOW,
    )
    try:
        assert proc.stdout
        pending = None
        for _line in proc.stdout:
            if cancel:
                try:
                    cancel()
                except Exception as exc:
                    pending = exc
                    proc.terminate()
                    break
        # B02: 取消后真正杀进程树；超时亦然。
        if proc.poll() is None:
            _kill_proc_tree(proc)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_proc_tree(proc)
            return False
        if pending:
            raise pending
        return proc.returncode == 0
    except subprocess.TimeoutExpired:
        _kill_proc_tree(proc)
        return False
    except Exception:
        _kill_proc_tree(proc)
        return False


def cut_segment(
    src: Path,
    start_ms: int,
    end_ms: int,
    dest: Path,
    cancel: CancelCb | None = None,
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    start = max(0, int(start_ms)) / 1000.0
    dur = max(0, int(end_ms) - int(start_ms)) / 1000.0
    if dur < 0.08:
        raise SDKError("原声句子过短，无法剪辑")
    info = mixer_engine._probe(src)
    if not info.get("audio"):
        raise SDKError(f"{src.name} 没有原声，无法进行文案剪辑")
    _raise_if(cancel)
    ffmpeg = ensure_ffmpeg()
    ok = _run_ffmpeg([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-ss", f"{start:.3f}",
        "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k",
        "-avoid_negative_ts", "make_zero",
        "-movflags", "+faststart",
        str(dest),
    ], cancel=cancel)
    if not ok or not dest.is_file():
        raise SDKError(f"切开原声句子失败：{src.name}")


def _concat_copy(paths: list[Path], out_path: Path, cancel: CancelCb | None = None) -> bool:
    list_file = out_path.with_suffix(".concat.txt")
    try:
        with list_file.open("w", encoding="utf-8") as handle:
            for path in paths:
                safe = str(path).replace("'", "'\\''")
                handle.write(f"file '{safe}'\n")
        ffmpeg = ensure_ffmpeg()
        return _run_ffmpeg([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c", "copy", str(out_path),
        ], cancel=cancel)
    finally:
        list_file.unlink(missing_ok=True)


def _concat_reencode(paths: list[Path], out_path: Path, cancel: CancelCb | None = None) -> bool:
    info = mixer_engine._probe(paths[0])
    width, height, fps = 1920, 1080, 30
    if info.get("video"):
        _, width, height, rate, _ = info["video"]
        width, height = int(width), int(height)
        try:
            num, den = str(rate).split("/")
            value = float(num) / float(den) if float(den) else 30
            fps = int(round(value)) if value > 0 else 30
        except Exception:
            pass
    ffmpeg = ensure_ffmpeg()
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for path in paths:
        cmd += ["-i", str(path)]
    parts = []
    for index in range(len(paths)):
        parts.append(
            f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}[v{index}];"
            f"[{index}:a]aresample=44100,aformat=channel_layouts=stereo[a{index}]"
        )
    filt = ";".join(parts) + ";" + "".join(f"[v{i}][a{i}]" for i in range(len(paths)))
    filt += f"concat=n={len(paths)}:v=1:a=1[v][a]"
    cmd += [
        "-filter_complex", filt, "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out_path),
    ]
    return _run_ffmpeg(cmd, cancel=cancel)


def concat_clips(paths: list[Path], dest: Path, cancel: CancelCb | None = None) -> None:
    if len(paths) < 2:
        raise SDKError("至少要两句完整原声才能拼接")
    dest.parent.mkdir(parents=True, exist_ok=True)
    infos = [mixer_engine._probe(path) for path in paths]
    ok = _concat_copy(paths, dest, cancel) if mixer_engine._compatible(infos) else False
    if not ok:
        dest.unlink(missing_ok=True)
        ok = _concat_reencode(paths, dest, cancel)
    if not ok or not dest.is_file():
        raise SDKError("拼接原声片段失败")


def export_combo(
    combo: list[dict[str, Any]],
    dest: Path,
    work: Path,
    cancel: CancelCb | None = None,
) -> Path:
    cuts = work / "cuts"
    cuts.mkdir(parents=True, exist_ok=True)
    pieces: list[Path] = []
    try:
        for i, item in enumerate(combo):
            _raise_if(cancel)
            src = Path(str(item.get("path") or ""))
            piece = cuts / f"{dest.stem}_{i:02d}.mp4"
            cut_segment(src, int(item.get("src_start_ms") or 0), int(item.get("src_end_ms") or 0), piece, cancel)
            pieces.append(piece)
        _raise_if(cancel)
        concat_clips(pieces, dest, cancel)
        return dest
    finally:
        for piece in pieces:
            piece.unlink(missing_ok=True)
