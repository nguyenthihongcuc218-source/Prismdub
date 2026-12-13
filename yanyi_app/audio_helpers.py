"""平台辅助常量: 跨模块共享,避免循环依赖。

- NO_WINDOW: Windows 下 subprocess 不弹控制台黑框的参数
  (由 audio.py 迁移出来,避免 goodline_wipe 反向依赖 local_dub.audio)
"""
from __future__ import annotations

import subprocess
import sys

# Windows 下让 ffmpeg/ffprobe 等子进程不弹出控制台黑框 (其它平台为空, 无影响)。
# 用法: subprocess.run(..., **NO_WINDOW)
NO_WINDOW: dict = (
    {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
)
