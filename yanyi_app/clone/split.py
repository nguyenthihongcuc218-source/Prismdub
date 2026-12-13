"""切开参考视频：大于等于 14 秒就拆，每段必须短于 14 秒，优先等话说完。"""

from __future__ import annotations

import math
import re
import struct
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

from ..audio_helpers import NO_WINDOW
from ..errors import SDKError
from ..local_dub.audio import ensure_ffmpeg, ensure_ffprobe, probe_duration, run

MAX_SECONDS = 14.0
MIN_SECONDS = 2.0
SCENE_THRESHOLD = 0.22
PAUSE_SECONDS = 0.36
BREATH_SECONDS = 0.20
CUT_IN_PAUSE = 0.06
RMS_DROP_DB = 8.0
RMS_ABS_DB = -24.0
RMS_DEEP_DB = -32.0


def too_long(duration: float) -> bool:
    return float(duration or 0) >= MAX_SECONDS - 1e-9


def count_parts(duration: float) -> int:
    length = max(0.0, float(duration or 0))
    if not too_long(length):
        return 1
    n = max(2, int(math.ceil(length / MAX_SECONDS)))
    while n < 80 and length / n >= MAX_SECONDS - 1e-9:
        n += 1
    return n


def fmt_seconds(value: float) -> str:
    n = max(0.0, float(value or 0))
    if n >= 60:
        m = int(n // 60)
        s = n - m * 60
        return f"{m}:{s:04.1f}" if abs(s - round(s)) > 0.05 else f"{m}:{int(round(s)):02d}"
    text = f"{n:.1f}".rstrip("0").rstrip(".")
    return f"{text}s"


def _in_window(times: list[float], lo: float, hi: float) -> list[float]:
    return [float(t) for t in times if lo - 1e-6 <= float(t) <= hi + 1e-6]


def _first_ge(times: list[float], at: float) -> float | None:
    after = [t for t in times if t + 1e-6 >= at]
    return min(after) if after else None


def _last_lt(times: list[float], at: float) -> float | None:
    before = [t for t in times if t + 1e-6 < at]
    return max(before) if before else None


def _speech_ok(
    t: float,
    silences: list[float],
    breaths: list[float],
    quiet: list[tuple[float, float]],
) -> bool:
    """画面切点只有落在说话停顿里才用，避免从一句话中间切开。"""
    t = float(t)
    if quiet:
        return any(float(a) - 0.08 <= t <= float(b) + 0.08 for a, b in quiet)
    pauses = [float(x) for x in (silences or []) + (breaths or [])]
    if not pauses:
        return True
    return any(p - 0.02 <= t <= p + 0.45 for p in pauses)


def pick_cut(
    start: float,
    target: float,
    lo: float,
    hi: float,
    scenes: list[float],
    completes: list[float],
    silences: list[float] | None = None,
    quiet: list[tuple[float, float]] | None = None,
    breaths: list[float] | None = None,
) -> tuple[float, str]:
    """在 [lo, hi] 里选切开点。先等话说完，再等动作结束。"""
    start = float(start)
    target = min(hi, max(lo, float(target)))
    lo = float(lo)
    hi = float(hi)
    scenes = _in_window(scenes, lo, hi)
    completes = _in_window(completes, lo, hi)
    silences = _in_window(silences or [], lo, hi)
    breaths = _in_window(breaths or [], lo, hi)
    quiet = [
        (float(a), float(b))
        for a, b in (quiet or [])
        if float(b) > lo - 1e-6 and float(a) <= hi + 1e-6
    ]

    chosen = _first_ge(silences, target)
    if chosen is not None:
        return chosen, "speech_pause"
    chosen = _last_lt(silences, target)
    if chosen is not None:
        return chosen, "speech_pause"
    chosen = _first_ge(breaths, target)
    if chosen is not None:
        return chosen, "speech_breath"
    chosen = _last_lt(breaths, target)
    if chosen is not None:
        return chosen, "speech_breath"

    after_complete = [t for t in completes if t + 1e-6 >= target and _speech_ok(t, silences, breaths, quiet)]
    if after_complete:
        return min(after_complete), "action_complete"

    after_scene = [t for t in scenes if t + 1e-6 >= target and _speech_ok(t, silences, breaths, quiet)]
    if after_scene:
        return min(after_scene), "scene"

    shot_starts = [t for t in scenes if t + 1e-6 < target and _speech_ok(t, silences, breaths, quiet)]
    if shot_starts:
        shot_start = max(shot_starts)
        if shot_start - start >= MIN_SECONDS - 1e-6:
            return shot_start, "hold_action"

    window = [t for t in sorted(set(scenes + completes)) if _speech_ok(t, silences, breaths, quiet)]
    if window:
        chosen = min(window, key=lambda t: (abs(t - target), t))
        return chosen, "nearest"

    pauses = silences + breaths
    if pauses:
        chosen = min(pauses, key=lambda t: (abs(t - target), t))
        return chosen, "speech_pause" if chosen in silences else "speech_breath"

    if quiet:
        if _speech_ok(target, silences, breaths, quiet):
            return target, "even"
        starts = [float(a) for a, b in quiet if lo - 1e-6 <= float(a) <= hi + 1e-6]
        if starts:
            chosen = min(starts, key=lambda t: (abs(t - target), t))
            return chosen, "speech_breath"

    return target, "even"


def plan_segments(
    duration: float,
    scenes: list[float] | None = None,
    completes: list[float] | None = None,
    silences: list[float] | None = None,
    quiet: list[tuple[float, float]] | None = None,
    breaths: list[float] | None = None,
) -> list[dict[str, Any]]:
    length = max(0.0, float(duration or 0))
    if length <= 0:
        raise SDKError("读不出视频时长")
    scenes = [float(t) for t in (scenes or []) if 0.12 < float(t) < length - 0.12]
    completes = [float(t) for t in (completes or []) if 0.12 < float(t) < length - 0.12]
    silences = [float(t) for t in (silences or []) if 0.12 < float(t) < length - 0.12]
    breaths = [float(t) for t in (breaths or []) if 0.12 < float(t) < length - 0.12]
    quiet = [(float(a), float(b)) for a, b in (quiet or []) if float(b) > float(a)]
    if not too_long(length):
        return [_segment_row(0, 0.0, length, "single")]

    rows: list[dict[str, Any]] = []
    start = 0.0
    index = 0
    safety = 0
    while too_long(length - start):
        safety += 1
        if safety > 40:
            raise SDKError("分段规划失败，请换一条视频")
        remaining = length - start
        parts = count_parts(remaining)
        target = start + remaining / parts
        lo = start + MIN_SECONDS
        hi = min(length, start + MAX_SECONDS)
        if hi - start >= MAX_SECONDS - 1e-9:
            hi = start + MAX_SECONDS - 0.05
        if lo > hi:
            cut = min(length, start + remaining / max(2, parts))
            reason = "even"
        else:
            cut, reason = pick_cut(
                start, target, lo, hi, scenes, completes,
                silences=silences, quiet=quiet, breaths=breaths,
            )
        cut = min(length, max(lo if lo <= hi else start + 0.4, cut))
        if cut - start < MIN_SECONDS:
            cut = min(length, start + max(MIN_SECONDS, remaining / parts))
        if too_long(cut - start):
            cut = min(hi, start + remaining / parts)
            reason = "even"
        if too_long(length - cut) and too_long(cut - start):
            cut = min(hi, start + remaining / max(2, parts))
            reason = "even"
        if cut <= start + 0.05:
            cut = min(hi, start + remaining / max(2, parts))
            reason = "even"
        index += 1
        rows.append(_segment_row(index - 1, start, cut, reason))
        start = cut
    index += 1
    rows.append(_segment_row(index - 1, start, length, "tail"))
    return rows


def _segment_row(index: int, start: float, end: float, reason: str) -> dict[str, Any]:
    start = round(max(0.0, float(start)), 3)
    end = round(max(start, float(end)), 3)
    return {
        "index": int(index),
        "start": start,
        "end": end,
        "duration": round(end - start, 3),
        "reason": reason,
    }


def probe_video(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SDKError("视频文件不存在")
    ffprobe = ensure_ffprobe()
    duration = probe_duration(path)
    cmd = [
        ffprobe, "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,avg_frame_rate,codec_name,r_frame_rate",
        "-of", "json",
        str(path),
    ]
    width = height = 0
    fps = 0.0
    codec = ""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=40, **NO_WINDOW)
        payload = proc.stdout or "{}"
        import json

        data = json.loads(payload)
        streams = data.get("streams") or []
        if streams:
            row = streams[0]
            width = int(row.get("width") or 0)
            height = int(row.get("height") or 0)
            codec = str(row.get("codec_name") or "")
            rate = str(row.get("avg_frame_rate") or row.get("r_frame_rate") or "0/1")
            if "/" in rate:
                num, den = rate.split("/", 1)
                fps = float(num) / float(den) if float(den) else 0.0
            else:
                fps = float(rate or 0)
    except Exception:
        pass
    ratio = "9:16" if height > width else ("1:1" if height and width == height else "16:9")
    return {
        "duration": round(float(duration or 0), 3),
        "width": width,
        "height": height,
        "fps": round(fps, 3) if fps else 0,
        "codec": codec,
        "ratio": ratio,
        "size": path.stat().st_size,
    }


def _parse_times(text: str, *patterns: str) -> list[float]:
    found: list[float] = []
    blob = text or ""
    for pattern in patterns:
        for match in re.finditer(pattern, blob, re.I):
            try:
                found.append(float(match.group(1)))
            except (TypeError, ValueError):
                continue
    return found


def parse_silence_spans(text: str, duration: float = 0.0) -> list[tuple[float, float, float]]:
    """从 ffmpeg silencedetect 日志里取出 (start, end, duration)。"""
    rows: list[tuple[float, float, float]] = []
    pending: float | None = None
    length = max(0.0, float(duration or 0))
    for line in str(text or "").splitlines():
        start_match = re.search(r"silence_start:\s*(\d+(?:\.\d+)?)", line, re.I)
        if start_match:
            pending = float(start_match.group(1))
            continue
        end_match = re.search(r"silence_end:\s*(\d+(?:\.\d+)?)", line, re.I)
        if end_match and pending is not None:
            end = float(end_match.group(1))
            dur_match = re.search(r"silence_duration:\s*(\d+(?:\.\d+)?)", line, re.I)
            dur = float(dur_match.group(1)) if dur_match else max(0.0, end - pending)
            rows.append((pending, end, dur))
            pending = None
    if pending is not None:
        end = length if length > pending else pending
        rows.append((pending, end, max(0.0, end - pending)))
    return rows


def pauses_from_rms(rms: list[tuple[float, float]]) -> tuple[list[float], list[float], list[tuple[float, float]]]:
    """从人声频段相对能量里取说话停顿。有背景音乐时也能用。"""
    if not rms:
        return [], [], []
    vals = [db for _, db in rms]
    silences: list[float] = []
    breaths: list[float] = []
    quiet: list[tuple[float, float]] = []
    i = 0
    n = len(rms)
    radius = 30
    while i < n:
        t, db = rms[i]
        lo = max(0, i - radius)
        hi = min(n, i + radius)
        window = vals[lo:hi]
        med = sorted(window)[len(window) // 2]
        if db < med - RMS_DROP_DB and db < RMS_ABS_DB:
            j = i
            min_t, min_db = t, db
            while j < n and rms[j][1] < med - (RMS_DROP_DB - 2):
                if rms[j][1] < min_db:
                    min_t, min_db = rms[j][0], rms[j][1]
                j += 1
            end_t = rms[j][0] if j < n else rms[-1][0]
            dur = max(0.0, end_t - t)
            deep = min_db <= RMS_DEEP_DB
            if dur + 1e-9 >= 0.16 or (deep and dur + 1e-9 >= 0.12):
                cut = min(end_t - 0.02, max(t, min_t))
                quiet.append((round(t, 3), round(end_t, 3)))
                if deep or dur + 1e-9 >= 0.22:
                    silences.append(round(cut, 3))
                else:
                    breaths.append(round(cut, 3))
            i = max(j, i + 1)
        else:
            i += 1
    return silences, breaths, quiet


def _rms_series(wav_path: Path) -> list[tuple[float, float]]:
    with wave.open(str(wav_path), "rb") as handle:
        sr = handle.getframerate()
        nchan = handle.getnchannels()
        width = handle.getsampwidth()
        raw = handle.readframes(handle.getnframes())
    if width != 2 or not raw:
        return []
    samples = struct.unpack("<" + "h" * (len(raw) // 2), raw)
    if nchan > 1:
        samples = samples[::nchan]
    win = max(1, int(sr * 0.08))
    hop = max(1, int(sr * 0.04))
    out: list[tuple[float, float]] = []
    for i in range(0, len(samples) - win, hop):
        chunk = samples[i:i + win]
        energy = math.sqrt(sum(x * x for x in chunk) / len(chunk)) / 32768.0
        out.append((i / sr, 20 * math.log10(energy + 1e-9)))
    return out


def _speech_pauses_from_video(path: Path) -> tuple[list[float], list[float], list[tuple[float, float]]]:
    ffmpeg = ensure_ffmpeg()
    tmp = tempfile.NamedTemporaryFile(prefix="clone-speech-", suffix=".wav", delete=False)
    tmp.close()
    dest = Path(tmp.name)
    try:
        proc = subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(path),
                "-vn", "-ac", "1", "-ar", "8000",
                "-af", "highpass=f=300,lowpass=f=3400",
                str(dest),
            ],
            capture_output=True, timeout=180, **NO_WINDOW,
        )
        if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size < 800:
            return [], [], []
        return pauses_from_rms(_rms_series(dest))
    except Exception:
        return [], [], []
    finally:
        dest.unlink(missing_ok=True)


def detect_cut_candidates(path: Path, duration: float) -> dict[str, Any]:
    ffmpeg = ensure_ffmpeg()
    scenes: list[float] = []
    completes: list[float] = []
    silences: list[float] = []
    breaths: list[float] = []
    quiet: list[tuple[float, float]] = []
    length = float(duration or 0)

    def _video(vf: str, timeout: int = 180) -> str:
        proc = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-nostats",
                "-i", str(path),
                "-an", "-vf", vf,
                "-f", "null", "-",
            ],
            capture_output=True, text=True, timeout=timeout, **NO_WINDOW,
        )
        return (proc.stderr or "") + "\n" + (proc.stdout or "")

    def _audio(af: str, timeout: int = 180) -> str:
        proc = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-nostats",
                "-i", str(path),
                "-vn", "-af", af,
                "-f", "null", "-",
            ],
            capture_output=True, text=True, timeout=timeout, **NO_WINDOW,
        )
        return (proc.stderr or "") + "\n" + (proc.stdout or "")

    try:
        scene_log = _video(f"select='gt(scene,{SCENE_THRESHOLD})',showinfo")
        scenes = _parse_times(scene_log, r"pts_time:\s*(\d+(?:\.\d+)?)")
    except Exception:
        scenes = []
    try:
        rms_silences, rms_breaths, rms_quiet = _speech_pauses_from_video(path)
        silences.extend(rms_silences)
        breaths.extend(rms_breaths)
        quiet.extend(rms_quiet)
    except Exception:
        pass
    try:
        silence_log = _audio(f"highpass=f=180,silencedetect=n=-32dB:d={BREATH_SECONDS}")
        for start, end, dur in parse_silence_spans(silence_log, length):
            if start <= 0.12 or start >= length - 0.12 or end <= start:
                continue
            cut = min(end - 0.02, start + CUT_IN_PAUSE)
            cut = max(start, cut)
            quiet.append((round(start, 3), round(end, 3)))
            if dur + 1e-9 >= PAUSE_SECONDS:
                silences.append(round(cut, 3))
            elif dur + 1e-9 >= BREATH_SECONDS:
                breaths.append(round(cut, 3))
    except Exception:
        pass
    if not silences and not breaths:
        try:
            freeze_log = _video("freezedetect=n=0.004:d=0.32")
            completes.extend(_parse_times(freeze_log, r"freeze_start:\s*(\d+(?:\.\d+)?)"))
        except Exception:
            pass

    def _clean(values: list[float]) -> list[float]:
        out: list[float] = []
        for t in sorted(values):
            if t <= 0.12 or t >= length - 0.12:
                continue
            if out and abs(t - out[-1]) < 0.18:
                continue
            out.append(round(t, 3))
        return out

    return {
        "scenes": _clean(scenes),
        "completes": _clean(completes),
        "silences": _clean(silences),
        "breaths": _clean(breaths),
        "quiet": quiet,
    }


def cut_segment(src: Path, dest: Path, start: float, duration: float) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = ensure_ffmpeg()
    start = max(0.0, float(start))
    duration = max(0.2, float(duration))
    run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src),
            "-ss", f"{start:.3f}",
            "-t", f"{duration:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-c:a", "aac", "-b:a", "160k",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(dest),
        ],
        timeout=180,
    )
    if not dest.is_file() or dest.stat().st_size < 1200:
        raise SDKError("切开视频失败")
    max_bytes = 48 * 1024 * 1024
    if dest.stat().st_size > max_bytes:
        compact = dest.with_name(dest.stem + "-s.mp4")
        run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(dest),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                "-c:a", "aac", "-b:a", "96k",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                str(compact),
            ],
            timeout=180,
        )
        if compact.is_file() and compact.stat().st_size < dest.stat().st_size:
            dest.unlink(missing_ok=True)
            compact.replace(dest)
        else:
            compact.unlink(missing_ok=True)
    return dest


def grab_thumb(src: Path, dest: Path, at: float) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = ensure_ffmpeg()
    run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{max(0.0, float(at)):.3f}",
            "-i", str(src),
            "-frames:v", "1",
            "-vf", "scale=480:-2",
            "-q:v", "4",
            str(dest),
        ],
        timeout=40,
    )
    if not dest.is_file():
        raise SDKError("抽不出预览图")
    return dest


REASON_TEXT = {
    "single": "不到 14 秒，整条保留",
    "speech_pause": "等到这句话说完再切开",
    "speech_breath": "在说话停顿处切开",
    "action_complete": "等到当前动作结束再切开",
    "scene": "在镜头切换处切开",
    "hold_action": "当前动作还没结束，整段放到下一段",
    "nearest": "靠近动作边界切开",
    "even": "按时长均分",
    "tail": "剩余段落",
}
