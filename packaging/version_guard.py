# -*- coding: utf-8 -*-
"""版本号守卫：前端资源版本号 + 应用版本号的一致性校验与统一。

背景
----
1. 前端靠 URL 上的 ``?v=N`` 破缓存。历史上这个 N 是手改的，改漏就会出现
   「同一页里 logo 的还是 v=759、css 已经是 v=760」这种漂移，
   旧缓存资源可能继续被使用，且出问题时无从判断是哪一版。
2. 应用版本号同时存在于 ``yanyi_app/product.py``（界面/接口展示）和
   ``packaging/setup.iss``（安装包版本），两处手改容易不同步。

用法（在项目根目录）
--------------------
    python packaging/version_guard.py            # 等同 check
    python packaging/version_guard.py check      # 校验，任一不一致 exit 1
    python packaging/version_guard.py sync       # 修复漂移：所有 ?v= 对齐到当前最大值
    python packaging/version_guard.py bump       # 发布用：所有 ?v= 统一 +1
    python packaging/version_guard.py bump --to 800   # 指定目标值

改写时只动 ``?v=`` 后面的数字，同一 URL 上的其它 query 参数原样保留，
文件其余字节不变；写盘用临时文件 + ``os.replace`` 原子替换。
``check`` 为只读，不改任何文件；应用版本号与产物名只校验、不代改。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "yanyi_app" / "web"
INDEX_HTML = WEB_DIR / "index.html"
PRODUCT_PY = ROOT / "yanyi_app" / "product.py"
SETUP_ISS = ROOT / "packaging" / "setup.iss"
SPEC = ROOT / "packaging" / "lipsync.spec"

ASSET_REF_RE = re.compile(r'(?:href|src)\s*=\s*"([^"]*?/assets/[^"]*?)"', re.IGNORECASE)
# 整段属性值（含引号），用于安全地重写 v 参数——只替换值，不碰引号与其它属性
ATTR_RE = re.compile(r'((?:href|src)\s*=\s*")([^"]*?/assets/[^"]*?)(")', re.IGNORECASE)
VERSION_QUERY_RE = re.compile(r"[?&]v=(\d+)")
V_PARAM_ONLY_RE = re.compile(r"v=\d+")
PRODUCT_VERSION_RE = re.compile(r"""^VERSION\s*=\s*["']([^"']+)["']""", re.MULTILINE)
ISS_VERSION_RE = re.compile(r"^#define\s+MyAppVersion\s+\"([^\"]+)\"", re.MULTILINE)
ISS_EXE_RE = re.compile(r"^#define\s+MyAppExeName\s+\"([^\"]+)\"", re.MULTILINE)
SPEC_NAME_RE = re.compile(r"^\s*name\s*=\s*\"([^\"]+)\"", re.MULTILINE)

OK = "  [OK]  "
BAD = "  [!!]  "


def _read(path: Path) -> str:
    # newline="" 关闭换行符翻译，保证读写前后除目标数字外字节完全一致（CRLF 文件不被转成 LF）
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return fh.read()


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="")
    os.replace(tmp, path)


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def scan_assets() -> tuple[list[dict], list[str]]:
    """返回 index.html 里的 /assets/ 引用清单与行号映射。"""
    text = _read(INDEX_HTML)
    refs: list[dict] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for m in ASSET_REF_RE.finditer(line):
            raw = m.group(1)
            vm = VERSION_QUERY_RE.search(raw)
            refs.append(
                {
                    "line": lineno,
                    "raw": raw,
                    "path": raw.split("?", 1)[0],
                    "version": int(vm.group(1)) if vm else None,
                }
            )
    return refs, text.splitlines()


def check() -> int:
    problems: list[str] = []

    print("== 1. 前端资源引用（yanyi_app/web/index.html）==")
    refs, _ = scan_assets()
    if not refs:
        print(BAD + "没找到任何 /assets/ 引用，index.html 可能被改坏了")
        return 1

    by_path: dict[str, list[dict]] = {}
    for r in refs:
        by_path.setdefault(r["path"], []).append(r)

    for path, items in sorted(by_path.items()):
        versions = sorted({i["version"] for i in items})
        lines = ", ".join(str(i["line"]) for i in items)
        if None in versions:
            problems.append(f"{path} 有 {sum(1 for i in items if i['version'] is None)} 处缺 ?v=（行 {lines}）")
            print(BAD + f"{path}  缺 ?v=  行 {lines}")
            continue
        if len(versions) > 1:
            problems.append(f"{path} 版本号不一致：{versions}")
            print(BAD + f"{path}  版本号不一致 {versions}  行 {lines}")
        else:
            print(OK + f"{path}  v={versions[0]}  （{len(items)} 处）")

    print("== 2. 资源文件是否真的存在 ==")
    for path in sorted(by_path):
        if path.startswith("/assets/"):
            disk = WEB_DIR / path[len("/assets/"):]
        else:
            disk = ROOT / path.lstrip("/")
        if disk.is_file():
            print(OK + f"{_rel(disk)}  {disk.stat().st_size} B")
        else:
            problems.append(f"{path} 指向的文件不存在：{disk}")
            print(BAD + f"{path}  ->  文件不存在：{disk}")

    print("== 3. 应用版本号（product.py vs setup.iss）==")
    product_text = _read(PRODUCT_PY)
    iss_text = _read(SETUP_ISS)
    pver = (PRODUCT_VERSION_RE.search(product_text) or [None, ""])[1]
    iver = (ISS_VERSION_RE.search(iss_text) or [None, ""])[1]
    if pver and iver and pver == iver:
        print(OK + f"product.py VERSION = setup.iss MyAppVersion = {pver}")
    else:
        problems.append(f"应用版本号不一致：product.py={pver!r} setup.iss={iver!r}")
        print(BAD + f"product.py VERSION={pver!r}  !=  setup.iss MyAppVersion={iver!r}")

    print("== 4. 打包产物名一致性（spec vs setup.iss）==")
    spec_text = _read(SPEC)
    names = sorted(set(SPEC_NAME_RE.findall(spec_text)))
    iexe = (ISS_EXE_RE.search(iss_text) or [None, ""])[1]
    exe_stem = iexe[:-4] if iexe.lower().endswith(".exe") else iexe
    if names and exe_stem and len(set(names) | {exe_stem}) == 1:
        print(OK + f"spec name = setup.iss MyAppExeName = {exe_stem}（{names[0]}）")
    else:
        problems.append(f"打包产物名不一致：spec={names} setup.iss={iexe!r}")
        print(BAD + f"spec name={names}  !=  setup.iss MyAppExeName={iexe!r}")

    print()
    if problems:
        print(f"结果：不通过，共 {len(problems)} 项问题")
        for p in problems:
            print("  - " + p)
        print("\n修复建议：python packaging/version_guard.py sync   （对齐漂移）")
        return 1
    print("结果：通过（前端资源版本号一致、资源存在、应用版本号一致、产物名一致）")
    return 0


def _with_version(raw: str, target: int) -> str:
    """把属性值里的 v 参数统一改成 v=<target>，其余 query 参数原样保留。"""
    path, sep, query = raw.partition("?")
    keep = [p for p in query.split("&") if p and not V_PARAM_ONLY_RE.fullmatch(p)]
    keep.append(f"v={target}")
    return path + "?" + "&".join(keep)


def _rewrite_asset_versions(target: int, dry_run: bool = False) -> list[tuple[str, str]]:
    text = _read(INDEX_HTML)
    changes: list[tuple[str, str]] = []

    def _sub(m: re.Match) -> str:
        old = m.group(2)
        new = _with_version(old, target)
        if new != old:
            changes.append((old, new))
        return m.group(1) + new + m.group(3)

    new_text = ATTR_RE.sub(_sub, text)
    if changes and not dry_run:
        _atomic_write(INDEX_HTML, new_text)
    return changes


def cmd_sync() -> int:
    refs, _ = scan_assets()
    known = [r["version"] for r in refs if r["version"] is not None]
    if not known:
        print(BAD + "没有任何 ?v= 版本号，无法 sync")
        return 1
    top = max(known)
    current = sorted(set(known))
    print(f"当前版本号：{current} -> 统一为最大值 {top}")
    changes = _rewrite_asset_versions(top)
    print(f"已改写 {len(changes)} 处（{_rel(INDEX_HTML)}）")
    for old, new in changes:
        print(f"    {old}  ->  {new}")
    return check()


def cmd_bump(target: int | None) -> int:
    refs, _ = scan_assets()
    known = [r["version"] for r in refs if r["version"] is not None]
    if not known and target is None:
        print(BAD + "没有任何 ?v= 版本号，请用 bump --to N 指定起始值")
        return 1
    top = target if target is not None else max(known) + 1
    if known and top <= max(known):
        print(BAD + f"目标值 {top} 不大于当前最大值 {max(known)}，请换一个更大的值")
        return 1
    current = sorted(set(known))
    print(f"当前版本号：{current} -> 统一提升为 {top}")
    changes = _rewrite_asset_versions(top)
    print(f"已改写 {len(changes)} 处（{_rel(INDEX_HTML)}）")
    for old, new in changes:
        print(f"    {old}  ->  {new}")
    return check()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="前端资源版本号与应用版本号一致性守卫")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("check", help="校验一致性（只读，不一致 exit 1）")
    sub.add_parser("sync", help="把漂移的 ?v= 对齐到当前最大值")
    p_bump = sub.add_parser("bump", help="发布前统一提升 ?v=")
    p_bump.add_argument("--to", type=int, default=None, help="指定目标版本号")
    args = parser.parse_args(argv)

    for path in (INDEX_HTML, PRODUCT_PY, SETUP_ISS, SPEC):
        if not path.is_file():
            print(BAD + f"缺少文件：{path}")
            return 2

    cmd = args.cmd or "check"
    if cmd == "check":
        return check()
    if cmd == "sync":
        return cmd_sync()
    if cmd == "bump":
        return cmd_bump(args.to)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
