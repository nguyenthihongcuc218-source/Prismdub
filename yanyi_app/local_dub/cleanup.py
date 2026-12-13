"""配音中间文件清理：成片拷走后删 wav/mp3/临时目录，减轻磁盘。"""
from __future__ import annotations

import time
from pathlib import Path


_KEEP_SUFFIX = {".srt"}
# 1.4.0：流水线质检用的小 JSON（每句语速、对齐/合成变速、识别置信度）随字幕一起保留
_KEEP_TAILS = (".qc.json", ".render_meta.json")
_KEEP_NAMES = {".asr_model", ".tts_engine", ".sub_layout"}


def cleanup_work_dir(work_dir: str | Path, *, keep_srt: bool = True) -> int:
    """删除 work_dir 里的音视频中间件，保留字幕和引擎标记。返回删除文件数。"""
    root = Path(work_dir)
    if not root.is_dir():
        return 0
    removed = 0
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.name in _KEEP_NAMES:
            continue
        if keep_srt and path.suffix.lower() in _KEEP_SUFFIX:
            continue
        if keep_srt and path.name.lower().endswith(_KEEP_TAILS):
            continue
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    for path in sorted((p for p in root.rglob("*") if p.is_dir()), reverse=True):
        try:
            next(path.iterdir())
        except StopIteration:
            try:
                path.rmdir()
            except OSError:
                pass
        except OSError:
            pass
    return removed


def cleanup_stale_local_dub(root: str | Path, *, keep_days: int = 7) -> int:
    """删掉超过 keep_days 且没有成片占用的配音工作目录里的大文件。"""
    base = Path(root)
    if not base.is_dir():
        return 0
    cutoff = time.time() - max(1, int(keep_days)) * 86400
    removed = 0
    for child in base.iterdir():
        if not child.is_dir():
            continue
        try:
            mtime = child.stat().st_mtime
        except OSError:
            continue
        if mtime > cutoff:
            continue
        removed += cleanup_work_dir(child, keep_srt=True)
    return removed


def cleanup_finished_local_dub(root: str | Path, *, keep_days: int = 7) -> int:
    """成片已生成的工作目录立刻清中间件；太久没动过的也清。"""
    base = Path(root)
    if not base.is_dir():
        return 0
    cutoff = time.time() - max(1, int(keep_days)) * 86400
    removed = 0
    for child in base.iterdir():
        if not child.is_dir():
            continue
        has_final = any(child.glob("*.final.mp4"))
        try:
            mtime = child.stat().st_mtime
        except OSError:
            mtime = 0
        if has_final or (mtime and mtime < cutoff):
            removed += cleanup_work_dir(child, keep_srt=True)
    return removed
