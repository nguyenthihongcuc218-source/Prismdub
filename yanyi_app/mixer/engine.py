"""扫描素材夹并随机拼接。段落可增删，默认六段带货结构。"""

from __future__ import annotations

import itertools
import json
import os
import random
import re
import subprocess
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from ..audio_helpers import NO_WINDOW
from ..errors import SDKError
from ..local_dub.audio import ensure_ffmpeg, ensure_ffprobe
from ..paths import app_dir

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".flv", ".ts", ".webm"}
DEFAULT_MODULES = [
    {"id": "hook", "name": "钩子"},
    {"id": "pain", "name": "痛点"},
    {"id": "solve", "name": "方案"},
    {"id": "proof", "name": "实证"},
    {"id": "benefit", "name": "利益"},
    {"id": "cta", "name": "行动"},
]
MAX_MODULES = 12

_LOCK = threading.RLock()
_JOB: dict[str, Any] = {
    "running": False,
    "cancel": False,
    "current": 0,
    "total": 0,
    "message": "",
    "done": 0,
    "failed": 0,
    "items": [],
    "output_dir": "",
}
_PROC: subprocess.Popen | None = None


def mixer_dir() -> Path:
    path = app_dir() / "data" / "mixer"
    path.mkdir(parents=True, exist_ok=True)
    return path


def normalize_modules(raw: Any) -> list[dict[str, str]]:
    rows = raw if isinstance(raw, list) else []
    out: list[dict[str, str]] = []
    used: set[str] = set()
    for index, item in enumerate(rows[:MAX_MODULES]):
        if not isinstance(item, dict):
            continue
        name = re.sub(r"\s+", "", str(item.get("name") or "")).strip()[:12]
        if not name:
            continue
        mid = re.sub(r"[^a-zA-Z0-9_\-]", "", str(item.get("id") or ""))[:24]
        if not mid or mid in used:
            mid = f"seg{uuid.uuid4().hex[:6]}"
            while mid in used:
                mid = f"seg{uuid.uuid4().hex[:6]}"
        used.add(mid)
        out.append({"id": mid, "name": name})
    return out or json.loads(json.dumps(DEFAULT_MODULES))


def load_prefs() -> dict[str, Any]:
    raw: dict[str, Any] = {}
    path = mixer_dir() / "prefs.json"
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = {}
    count = 5
    try:
        count = max(1, min(99, int(raw.get("count") or 5)))
    except (TypeError, ValueError):
        count = 5
    return {
        "material_dir": str(raw.get("material_dir") or ""),
        "output_dir": str(raw.get("output_dir") or ""),
        "count": count,
        "modules": normalize_modules(raw.get("modules")),
    }


def save_prefs(data: dict[str, Any]) -> dict[str, Any]:
    prefs = load_prefs()
    for key in ("material_dir", "output_dir"):
        if key in data:
            prefs[key] = str(data.get(key) or "").strip()
    if "count" in data:
        try:
            prefs["count"] = max(1, min(99, int(data.get("count") or 5)))
        except (TypeError, ValueError):
            prefs["count"] = 5
    if "modules" in data:
        prefs["modules"] = normalize_modules(data.get("modules"))
    (mixer_dir() / "prefs.json").write_text(json.dumps(prefs, ensure_ascii=False, indent=2), encoding="utf-8")
    return prefs


def ffmpeg_ready() -> bool:
    try:
        ensure_ffmpeg()
        ensure_ffprobe()
        return True
    except Exception:
        return False


def classify(path: Path, modules: list[dict[str, str]]) -> str | None:
    name = path.stem.casefold()
    keys: list[tuple[str, str]] = []
    for row in modules:
        mid = row["id"]
        keys.append((row["name"], mid))
        keys.append((mid, mid))
    keys.sort(key=lambda item: len(item[0]), reverse=True)
    for keyword, mid in keys:
        token = str(keyword or "").strip().casefold()
        if token and token in name:
            return mid
    return None


def extract_index(path: Path) -> str:
    match = re.search(r"(\d+)\s*$", path.stem)
    return match.group(1) if match else path.stem


def public_clip(group: str, group_label: str, path: Path) -> dict[str, Any]:
    return {
        "id": str(path),
        "group": group,
        "group_label": group_label,
        "index": extract_index(path),
        "name": path.name,
        "checked": True,
    }


def empty_groups(modules: list[dict[str, str]] | None = None) -> dict[str, list]:
    return {row["id"]: [] for row in normalize_modules(modules)}


def scan(material_dir: str, modules: list[dict[str, str]] | None = None) -> dict[str, Any]:
    folder = Path(str(material_dir or "").strip())
    if not folder.is_dir():
        raise SDKError("素材文件夹无效")
    mods = normalize_modules(modules if modules is not None else load_prefs().get("modules"))
    labels = {row["id"]: row["name"] for row in mods}
    groups = empty_groups(mods)
    skipped = 0
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.suffix.lower() not in VIDEO_EXTS:
            continue
        group = classify(path, mods)
        if not group or group not in groups:
            skipped += 1
            continue
        groups[group].append(public_clip(group, labels[group], path))
    save_prefs({"material_dir": str(folder), "modules": mods})
    return {
        "material_dir": str(folder),
        "modules": mods,
        "groups": groups,
        "skipped": skipped,
        "ffmpeg": ffmpeg_ready(),
    }


def pick_directory(title: str = "选择文件夹", initial: str = "") -> str:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.wm_attributes("-topmost", 1)
    except Exception:
        pass
    try:
        chosen = filedialog.askdirectory(title=title, initialdir=initial or None)
        return str(chosen or "")
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def job_status() -> dict[str, Any]:
    with _LOCK:
        return json.loads(json.dumps(_JOB))


def _kill_proc_tree(proc: "subprocess.Popen[str] | None") -> None:
    """B02: Windows 上 proc.terminate() 对 ffmpeg 无效（不发信号），必须 taskkill /F /T。

    正确范例见 canvas_host._kill()。这里保持同一策略，并兜底 terminate/kill。
    """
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


def cancel_job() -> None:
    global _PROC
    with _LOCK:
        _JOB["cancel"] = True
        _JOB["message"] = "正在取消"
        proc = _PROC
    _kill_proc_tree(proc)


def clear_results() -> dict[str, Any]:
    with _LOCK:
        if _JOB.get("running"):
            raise SDKError("拼接处理中，完成后可返回")
        _JOB["items"] = []
        _JOB["done"] = 0
        _JOB["failed"] = 0
        _JOB["current"] = 0
        _JOB["total"] = 0
        _JOB["message"] = ""
        return json.loads(json.dumps(_JOB))


def _probe(path: Path) -> dict[str, Any]:
    ffprobe = ensure_ffprobe()
    cmd = [
        ffprobe, "-v", "error",
        "-show_entries", "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels,pix_fmt",
        "-of", "json", str(path),
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30, **NO_WINDOW)
        data = json.loads(out.stdout or "{}")
    except Exception:
        return {}
    info: dict[str, Any] = {"video": None, "audio": None}
    for stream in data.get("streams") or []:
        if stream.get("codec_type") == "video" and not info["video"]:
            info["video"] = (
                stream.get("codec_name"),
                stream.get("width"),
                stream.get("height"),
                stream.get("r_frame_rate"),
                stream.get("pix_fmt"),
            )
        elif stream.get("codec_type") == "audio" and not info["audio"]:
            info["audio"] = (
                stream.get("codec_name"),
                stream.get("sample_rate"),
                stream.get("channels"),
            )
    return info


def _compatible(infos: list[dict[str, Any]]) -> bool:
    if not infos or not infos[0].get("video"):
        return False
    base = infos[0]
    return all(item.get("video") == base.get("video") and item.get("audio") == base.get("audio") for item in infos[1:])


def _same_index(row: list[dict[str, Any]]) -> bool:
    idxs = [str(item.get("index") or "") for item in row]
    return len(idxs) > 1 and len(set(idxs)) == 1


def _build_combos(n: int, slots: list[list[dict[str, Any]]]) -> list[list[dict[str, Any]]]:
    slots = [list(items) for items in slots if items]
    if len(slots) < 2:
        return []
    want = max(1, min(99, int(n or 5)))
    unique: list[list[dict[str, Any]]] = []
    seen: set[tuple] = set()

    def take(row: list[dict[str, Any]]) -> bool:
        if _same_index(row):
            return False
        key = tuple(item["id"] for item in row)
        if key in seen:
            return False
        seen.add(key)
        unique.append(row)
        return len(unique) >= want

    size = 1
    overflow = False
    for items in slots:
        size *= max(1, len(items))
        if size > 8000:
            overflow = True
            break
    if not overflow:
        combos = list(itertools.product(*slots))
        random.shuffle(combos)
        for row in combos:
            if take(list(row)):
                break
        return unique
    for _ in range(want * 50):
        row = [random.choice(items) for items in slots]
        if take(row):
            break
    return unique


def _run_ffmpeg(cmd: list[str]) -> bool:
    global _PROC
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **NO_WINDOW,
    )
    _PROC = proc
    assert proc.stdout
    for _line in proc.stdout:
        if _JOB.get("cancel"):
            break
    if _JOB.get("cancel"):
        # B02: 取消时必须真正杀掉 ffmpeg（含子进程树），否则 proc.wait() 会挂住。
        _kill_proc_tree(proc)
    else:
        proc.wait()
    _PROC = None
    return proc.returncode == 0 and not _JOB.get("cancel")


def _concat_copy(paths: list[Path], out_path: Path) -> bool:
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
        ])
    finally:
        list_file.unlink(missing_ok=True)


def _concat_reencode(paths: list[Path], out_path: Path) -> bool:
    info = _probe(paths[0])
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
    return _run_ffmpeg(cmd)


def _safe_name(text: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "", text)
    return cleaned[:80] or "混剪"


def _worker(combos: list[list[dict[str, Any]]], out_dir: Path, reencode: bool) -> None:
    try:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        done = failed = 0
        items = []
        for index, combo in enumerate(combos, start=1):
            if _JOB.get("cancel"):
                with _LOCK:
                    _JOB["message"] = "已取消"
                break
            label = "+".join(f"{item['group_label']}{item['index']}" for item in combo)
            name = _safe_name(f"{stamp}_第{index:02d}条_{label}") + ".mp4"
            paths = [Path(item["id"]) for item in combo]
            dest = out_dir / name
            with _LOCK:
                _JOB["current"] = index
                _JOB["message"] = f"正在拼接 {index}/{len(combos)}"
            ok = _concat_reencode(paths, dest) if reencode else _concat_copy(paths, dest)
            if ok:
                done += 1
            else:
                failed += 1
            items.append({"name": name, "ok": ok, "path": str(dest) if ok else ""})
            with _LOCK:
                _JOB["done"] = done
                _JOB["failed"] = failed
                _JOB["items"] = items
        with _LOCK:
            if not _JOB.get("cancel"):
                _JOB["message"] = f"完成 {done} 条" + (f"，失败 {failed} 条" if failed else "")
    except Exception as exc:
        with _LOCK:
            _JOB["message"] = str(exc)[:200]
            _JOB["failed"] = max(int(_JOB.get("failed") or 0), 1)
    finally:
        with _LOCK:
            _JOB["running"] = False
            _JOB["cancel"] = False


def start_mix(
    material_dir: str,
    output_dir: str,
    count: int,
    selected_ids: list[str],
    modules: list | None = None,
) -> dict[str, Any]:
    with _LOCK:
        if _JOB.get("running"):
            raise SDKError("拼接处理中，请稍候")
    mods = normalize_modules(modules if modules is not None else load_prefs().get("modules"))
    save_prefs({"modules": mods})
    scanned = scan(material_dir, mods)
    if not scanned.get("ffmpeg"):
        raise SDKError("本机没有 ffmpeg，无法拼接视频")
    wanted = set(str(item) for item in selected_ids)
    groups = scanned.get("groups") or {}
    slots = []
    for row in mods:
        clips = [item for item in groups.get(row["id"]) or [] if item["id"] in wanted]
        if clips:
            slots.append(clips)
    if len(slots) < 2:
        raise SDKError("至少两个段落需要选中素材，空段落将跳过")
    out = Path(str(output_dir or "").strip())
    if not out:
        raise SDKError("请先选择输出文件夹")
    out.mkdir(parents=True, exist_ok=True)
    combos = _build_combos(max(1, min(99, int(count or 5))), slots)
    if not combos:
        raise SDKError("可用素材无法生成组合，请选择不同序号的片段")
    files = {Path(item["id"]) for row in combos for item in row}
    infos = [_probe(path) for path in files]
    reencode = not _compatible(infos)
    save_prefs({"material_dir": material_dir, "output_dir": str(out), "count": count, "modules": mods})
    with _LOCK:
        _JOB.update({
            "running": True,
            "cancel": False,
            "current": 0,
            "total": len(combos),
            "message": "开始拼接",
            "done": 0,
            "failed": 0,
            "items": [],
            "output_dir": str(out),
        })
    threading.Thread(target=_worker, args=(combos, out, reencode), daemon=True).start()
    return job_status()
