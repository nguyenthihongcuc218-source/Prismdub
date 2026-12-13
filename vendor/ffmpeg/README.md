# vendor/ffmpeg · 随包 ffmpeg 二进制

本目录存放随安装包分发的 ffmpeg / ffprobe 二进制，用于让**打包不依赖打包机的环境**（可复现）。

## 内容

| 文件 | 版本 | 大小 | 来源 |
|---|---|---|---|
| `bin/ffmpeg.exe` | 8.1.2 essentials build | 约 97.2 MB | https://www.gyan.dev/ffmpeg/builds/ |
| `bin/ffprobe.exe` | 8.1.2 essentials build | 约 97.0 MB | 同上 |

> 未包含 `ffplay.exe`（约 98.6 MB），本项目不需要。

## 为什么要放进仓库

`packaging/lipsync.spec` 的 `_find_ffmpeg_dir()` 按以下顺序查找 ffmpeg：

1. 环境变量 `YANYI_FFMPEG_DIR`
2. **`vendor/ffmpeg/bin`（即本目录）** ← 通常命中
3. 打包机 PATH

若本目录为空且打包机未装 ffmpeg，第 3 条会落空，spec 只会打印一条警告，
**静默产出不带 ffmpeg 的安装包** —— 客户机运行时会报"未找到 ffmpeg"。把二进制纳入
仓库即可消除这种"环境依赖型"打包失败。

## 升级方式

1. 从 https://www.gyan.dev/ffmpeg/builds/ 下载新版 essentials build；
2. 用新版 `bin/ffmpeg.exe` 与 `bin/ffprobe.exe` 覆盖本目录同名文件；
3. 更新上表版本号与大小；
4. 重新打包（`packaging/lipsync.spec` 会自动把本目录打进 `_internal/bin/`）。

## 体积注意

两个文件合计约 **194 MB**。若代码仓库（Git）有单文件/仓库体积限制：

- 方案 A：用 **Git LFS** 跟踪 `vendor/ffmpeg/bin/*.exe`；
- 方案 B：不纳入仓库，改为在打包机上设置环境变量 `YANYI_FFMPEG_DIR` 指向 ffmpeg 目录
  （此时本目录可留空，`_find_ffmpeg_dir()` 会走第 1 条命中）。

## 授权

ffmpeg 为 LGPL/GPL 授权（gyan.dev 的 essentials build 含 GPL 组件），随包分发时
请遵循其许可条款。
