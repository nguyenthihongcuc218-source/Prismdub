"""SRT 字幕读写工具。

SRT 标准时间格式：HH:MM:SS,mmm
一段示例：
    1
    00:02:55,883 --> 00:02:58,050
    首先是咱们的配件展示。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List

# B04：健壮时间轴解析。支持
#   00:02:55,883 / 00:02:55.883 / 02:55,883 / 55,883 / 00:02:55（缺毫秒）
#   以及多余分隔符。按"从右往左"解释各段：末段=秒，倒数第二=分，倒数第三=时。


@dataclass
class Cue:
    index: int
    start: float  # seconds
    end: float  # seconds
    text: str

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def _fmt_ts(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    ms_total = int(round(seconds * 1000))
    h, ms_total = divmod(ms_total, 3600_000)
    m, ms_total = divmod(ms_total, 60_000)
    s, ms = divmod(ms_total, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _parse_ts(ts: str) -> float:
    """解析 SRT 时间戳为秒。

    支持缺毫秒、缺小时位、单段（纯秒）、多余分隔符（如 `00:00:01:,500`），
    以及 `,`/`.`/`:` 多种毫秒分隔符。无法解析时抛 ValueError，调用方
    （load_srt）会显式告警，不再静默丢弃整条字幕。

    策略：先按 `:` 分段（末段可能含毫秒），再对末段按 `,`/`.` 拆出毫秒，
    各段按"从右往左 = 秒|分|时"解释。
    """
    raw = (ts or "").strip()
    if not raw:
        raise ValueError("空时间戳")
    if not any(ch.isdigit() for ch in raw):
        raise ValueError(f"无法解析时间戳：{raw!r}")

    # 1) 毫秒分隔符（, 或 .）只可能在末尾，先从最右侧切出 ms
    body = raw
    ms = 0
    for sep in (",", "."):
        idx = body.rfind(sep)
        if idx != -1 and idx < len(body) - 1:
            tail = body[idx + 1:].strip()
            if tail.isdigit() and len(tail) <= 3:
                ms = int(tail.ljust(3, "0"))
                body = body[:idx]
                break
            if tail == "":
                # 形如 '00:00:01:,500' 的"多余分隔符"：丢掉空段继续
                body = body[:idx]
                break

    # 2) 剩余部分按 ':' 分段，忽略空段
    parts = [p.strip() for p in body.split(":") if p.strip() != ""]
    if not parts or len(parts) > 3:
        raise ValueError(f"无法解析时间戳：{raw!r}")
    if not all(p.isdigit() for p in parts):
        raise ValueError(f"无法解析时间戳：{raw!r}")

    # 3) 从右往左：秒、分、时
    values = [int(p) for p in parts][::-1]
    seconds = values[0]
    minutes = values[1] if len(values) > 1 else 0
    hours = values[2] if len(values) > 2 else 0
    return hours * 3600 + minutes * 60 + seconds + ms / 1000.0


def format_ts(seconds: float) -> str:
    return _fmt_ts(seconds)


def parse_ts(ts: str) -> float:
    return _parse_ts(ts)


def dump_srt(cues: Iterable[Cue]) -> str:
    blocks: List[str] = []
    for i, c in enumerate(cues, start=1):
        blocks.append(
            f"{i}\n{_fmt_ts(c.start)} --> {_fmt_ts(c.end)}\n{c.text.strip()}\n"
        )
    return "\n".join(blocks).strip() + "\n"


def load_srt(text: str) -> List[Cue]:
    cues: List[Cue] = []
    # 标准化换行
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return cues
    skipped = 0
    for block in [b for b in text.split("\n\n") if b.strip()]:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        if len(lines) < 2:
            skipped += 1
            continue
        # 第 1 行可能是序号，也可能直接是时间轴
        ts_line_idx = 0
        if "-->" not in lines[0]:
            ts_line_idx = 1
        if ts_line_idx >= len(lines) or "-->" not in lines[ts_line_idx]:
            skipped += 1
            continue
        start_str, end_str = [p.strip() for p in lines[ts_line_idx].split("-->")]
        body = "\n".join(lines[ts_line_idx + 1 :]).strip()
        try:
            cues.append(
                Cue(
                    index=len(cues) + 1,
                    start=_parse_ts(start_str),
                    end=_parse_ts(end_str),
                    text=body,
                )
            )
        except Exception as exc:
            # B04: 不再静默丢字幕 —— 明确告警，便于用户/运维定位"译文少几句"。
            skipped += 1
            snippet = lines[ts_line_idx][:80]
            print(f"[SRT][警告] 跳过 1 条无法解析的字幕（{exc}）：{snippet}")
            continue
    if skipped:
        print(f"[SRT][警告] 共跳过 {skipped} 条字幕块（时间轴格式异常），有效字幕 {len(cues)} 条")
    # 重排序号
    for i, c in enumerate(cues, start=1):
        c.index = i
    return cues


def save_srt(path: str | Path, cues: Iterable[Cue]) -> Path:
    import time

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    content = dump_srt(cues)

    # Windows: 文件可能被杀毒软件/索引器短暂锁住, 重试几次
    for attempt in range(5):
        try:
            p.write_text(content, encoding="utf-8")
            return p
        except PermissionError:
            if attempt < 4:
                time.sleep(0.5)
            else:
                # 最后一次尝试: 写到旁边再原子替换（B03: 用 mkstemp 替代已废弃的 mktemp）
                import os
                import tempfile

                fd, tmp_name = tempfile.mkstemp(suffix=".srt", dir=str(p.parent))
                os.close(fd)
                tmp = Path(tmp_name)
                try:
                    tmp.write_text(content, encoding="utf-8")
                    # os.replace 在 Windows 上也可原子覆盖已存在文件
                    os.replace(tmp, p)
                except OSError:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    return p
                return p
    return p


def read_srt(path: str | Path) -> List[Cue]:
    return load_srt(Path(path).read_text(encoding="utf-8"))
