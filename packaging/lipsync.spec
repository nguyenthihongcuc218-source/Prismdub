# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.building.build_main import COLLECT, EXE, PYZ, Analysis
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
ICON = Path(SPECPATH) / "app.ico"

import sys

sys.path.insert(0, str(ROOT))


def _find_ffmpeg_dir() -> Path | None:
    """定位随包 ffmpeg 二进制目录（打包期使用，勿写入运行期代码）。

    优先级：
      1. 环境变量 YANYI_FFMPEG_DIR（显式指定）
      2. 仓库内 vendor/ffmpeg/bin（推荐把二进制放这里，随仓库分发）
      3. 本机 PATH 上的 ffmpeg（开发机常见，例如 D:\\ffmpeg\\...\\bin）
    """
    import os
    import shutil

    candidates = []
    env_dir = os.environ.get("YANYI_FFMPEG_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(ROOT / "vendor" / "ffmpeg" / "bin")
    for exe_name in ("ffmpeg", "ffmpeg.exe"):
        found = shutil.which(exe_name)
        if found:
            candidates.append(Path(found).resolve().parent)
            break
    for cand in candidates:
        try:
            if (cand / "ffmpeg.exe").is_file() or (cand / "ffmpeg").is_file():
                return cand
        except OSError:
            continue
    return None


datas = []
binaries = []

# --- ffmpeg / ffprobe 随包分发（P0-2）---
# 打进 _internal/bin/，运行期由 local_dub.audio.ensure_ffmpeg 优先查该目录。
_ffmpeg_dir = _find_ffmpeg_dir()
if _ffmpeg_dir is not None:
    for _name in ("ffmpeg.exe", "ffprobe.exe", "ffmpeg", "ffprobe"):
        _src = _ffmpeg_dir / _name
        try:
            if _src.is_file():
                binaries.append((str(_src), "bin"))
        except OSError:
            continue
else:
    print("[lipsync.spec][警告] 未找到 ffmpeg/ffprobe，打包后客户机需自行安装 ffmpeg 并加入 PATH")
hiddenimports = collect_submodules(
    "yanyi_app", filter=lambda name: not (name == "yanyi_app.canvas_host" or name.startswith("yanyi_app.canvas"))
) + [
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
]

for pkg in (
    "webview",
    "flask",
    "jinja2",
    "yt_dlp",
    "certifi",
    "dashscope",
    "openai",
    "qcloud_cos",
    "azure.cognitiveservices.speech",
    "numpy",
    "soundfile",
    "httpx",
):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

# Include the complete frontend, including the Studio interaction and theme files.
for _asset in sorted((ROOT / "yanyi_app" / "web").iterdir()):
    if _asset.is_file() and _asset.suffix in {".html", ".js", ".css", ".svg"}:
        datas.append((str(_asset), "yanyi_app/web"))
    elif _asset.is_dir() and _asset.name == "fonts":
        datas.append((str(_asset), "yanyi_app/web/fonts"))

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(Path(SPECPATH) / "runtime_hook.py")],
    excludes=[
        "yanyi_app.canvas",
        "yanyi_app.canvas_host",
        # 注意：不要排除 tkinter！6 个业务模块共 13 处依赖 tkinter.filedialog
        # （ready_assets / clone / doctor / canvas / mixer 的本机文件选择框）。
        # 一旦排除，打包后所有"选择视频/选择文件夹"按钮全部失效（ImportError）。
        "matplotlib",
        "numpy.tests",
        "pytest",
        "torch",
        "torchvision",
        "torchaudio",
        "tensorflow",
        "pandas",
        "scipy",
        "cv2",
        "PyQt5",
        "onnxruntime",
        "pyarrow",
        "numba",
        "IPython",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="YanyiStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ICON) if ICON.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="YanyiStudio",
)
