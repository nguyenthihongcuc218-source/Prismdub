"""Pack source + local secrets for continuing development on another PC."""

from __future__ import annotations

import json
import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIR_NAMES = {
    ".venv",
    "venv",
    "node_modules",
    ".next",
    "dist",
    "build",
    "__pycache__",
    ".commandcode",
    ".tmp-infinite-canvas",
    ".workbuddy",
    ".tmp-dev-pack",
    "downloads",
    ".git",
}
SKIP_FILE_SUFFIXES = {".pyc", ".pyo", ".mp4", ".mov", ".mkv", ".webm", ".wav", ".mp3"}
SKIP_RELATIVE_DIRS = {
    Path("data") / "uploads",
    Path("data") / "logs",
    Path("data") / "local_dub",
    Path("data") / "infinite-canvas" / "logs",
    Path("data") / "doctor" / "jobs",
    Path("data") / "clone" / "jobs",
    Path("data") / "ai_mixer" / "jobs",
}
SKIP_RELATIVE_FILES = {
    Path("data") / "infinite-canvas" / "host-ports.json",
}


def _skip_dir(rel: Path) -> bool:
    if rel.name in SKIP_DIR_NAMES:
        return True
    return any(rel == item or item in rel.parents for item in SKIP_RELATIVE_DIRS)


def _skip_file(rel: Path) -> bool:
    if rel in SKIP_RELATIVE_FILES:
        return True
    if rel.suffix.lower() in SKIP_FILE_SUFFIXES:
        return True
    return False


def _collect() -> list[Path]:
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        current = Path(dirpath)
        rel_dir = current.relative_to(ROOT)
        dirnames[:] = [name for name in dirnames if not _skip_dir((rel_dir / name) if rel_dir != Path(".") else Path(name))]
        for name in filenames:
            rel = (rel_dir / name) if rel_dir != Path(".") else Path(name)
            if _skip_file(rel):
                continue
            files.append(rel)
    return files


def _rewrite_config(stage: Path) -> None:
    path = stage / "data" / "config.json"
    if not path.is_file():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    data["download_dir"] = "downloads"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_guide(stage: Path) -> None:
    text = """砚译 · 开发迁移包

这份压缩包是给「换电脑继续开发」用的，里面有源码和本机已经填好的密钥/设置。
不要发到网盘公开链接，也不要提交到公开 Git。

已带上
- 全部源码（含 vendor/infinite-canvas）
- data/config.json（去水印、DeepSeek、百炼、Azure、COS、运营密码哈希、积分）
- data/maker/settings.json（AI短片 / Apimart 密钥和模型）
- data/clone/settings.json
- data/mixer/prefs.json（随机混剪偏好）
- data/canvas/（画布设置、提示词）
- data/infinite-canvas/（画布项目、jwt、数据库、桥接配置）
- install_deps.bat、start.bat

没带上（太大，而且换电脑也用不上）
- .venv / node_modules / .next
- downloads 成品视频
- data/uploads、配音中间文件、克隆任务切片、日志
- vendor/infinite-canvas/bin/infinite-canvas.exe（本机没有预编译文件时会缺；新电脑用 bun 编前端即可）

新电脑怎么开
1. 安装 Python 3.10+（勾选 Add to PATH）
2. 安装 Node.js 或 bun（画布前端需要）
3. 安装 ffmpeg，并保证命令行能跑 ffmpeg
4. 安装 Microsoft Edge WebView2
5. 解压到例如 D:\\翻译对嘴型
6. 双击「install_deps.bat」
7. 若画布打不开：在 vendor\\infinite-canvas\\web 里执行 bun install 然后 bun run build
8. 双击「start.bat」

说明
- 成品目录已改回项目内的 downloads，避免还指向旧电脑桌面路径
- 运营密码哈希已带上，原密码在新电脑仍可用
- 若画布空白，先看 data\\infinite-canvas\\canvas-projects.json 还在不在
- 这份压缩包含真实密钥，只放本机、U 盘或加密网盘，不要公开分享
"""
    (stage / "解压后先看.txt").write_text(text.replace("\n", "\r\n"), encoding="utf-8")


def main() -> int:
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    desktop = Path.home() / "Desktop"
    if not desktop.is_dir():
        desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
    out_zip = desktop / f"砚译-开发迁移-{stamp}.zip"
    stage_root = ROOT / ".tmp-dev-pack"
    stage = stage_root / "翻译对嘴型"
    if stage_root.exists():
        shutil.rmtree(stage_root, ignore_errors=True)
    stage.mkdir(parents=True)

    files = _collect()
    for rel in files:
        src = ROOT / rel
        dest = stage / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)

    _rewrite_config(stage)
    _write_guide(stage)
    (stage / "downloads").mkdir(exist_ok=True)

    if out_zip.exists():
        out_zip.unlink()
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in stage.rglob("*"):
            if path.is_file():
                zf.write(path, path.relative_to(stage_root).as_posix())

    size_mb = out_zip.stat().st_size / (1024 * 1024)
    required = [
        "data/config.json",
        "install_deps.bat",
        "start.bat",
        "解压后先看.txt",
    ]
    optional = [
        "data/maker/settings.json",
        "data/clone/settings.json",
        "data/mixer/prefs.json",
        "data/infinite-canvas/yanyi-bridge.json",
        "data/infinite-canvas/jwt.secret",
        "data/infinite-canvas/canvas-projects.json",
        "vendor/infinite-canvas/bin/infinite-canvas.exe",
    ]
    missing = [item for item in required if not (stage / item).is_file()]
    skipped = [item for item in optional if not (stage / item).is_file()]
    shutil.rmtree(stage_root, ignore_errors=True)
    print(f"ZIP={out_zip}")
    print(f"SIZE_MB={size_mb:.1f}")
    print(f"FILES={len(files)}")
    if skipped:
        print("OPTIONAL_MISSING=" + ",".join(skipped))
    if missing:
        print("MISSING=" + ",".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
