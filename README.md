# 棱声 Prismdub

**一条中文短视频，批量译制成多国语言成片。**

棱声是一个运行在 Windows 本机上的视频译制工作台：导入中文短视频，先清理画面上的原字幕和水印，再识别、翻译、配音，最后合成带新字幕的外语成片。1.4.0 新增**自动化批量流水线**：按「配方」一次性产出印尼语、马来语、泰语、越南语等多语言版本，自动质检，人只需要复核有问题的那几条。

就像棱镜把一束光分成多种颜色，棱声把一条源视频分成多种语言版本。

🔗 **展示页**：https://nguyenthihongcuc218-source.github.io/Prismdub/

> English: Prismdub is a local Windows workstation that turns one Chinese short video into dubbed, subtitled versions in Indonesian, Malay, Thai and Vietnamese. It runs in batches, applies a recipe, checks quality automatically, and sends only the flagged items to a human reviewer.

![流水线看板](docs/screenshots/pipeline-board.png)

---

## 解决什么问题

面向需要把同一批商品视频发到多个东南亚站点的内容团队（目标用户为推断，有待用户访谈验证）。原来一条视频要做四种语言，就要在擦除、识别、翻译、配音、导出之间手动切换 4 遍，还要逐条检查、逐条改名。

| 以前（1.3.0） | 现在（1.4.0 流水线） |
|---|---|
| 一条视频、一种语言，一个一个提交 | 一个批次最多 60 条视频，按配方一次扇出多种语言 |
| 每条都要人看一遍 | 逐句自动质检，只有不合格的条目进复核队列 |
| 擦除、识别每种语言都重做 | 每条源视频只擦除、识别一次，再按语言分别翻译配音 |
| 跑完才知道花了多少 | 提交前预检：时长、格式、预估费用、预算和余额；超预算自动暂停 |
| 手动改文件名、分文件夹 | 按 `{商品}_{站点}_{语言}` 命名，导出到对应站点文件夹 |

## 功能

- **流水线**：配方（目标语言、每种语言的音色和站点、术语表、命名规则、单批预算）→ 投入本地视频或抖音链接 → 预检 → 处理 → 自动质检 → 导出或复核 → 整批完成后通知。看板分五栏：待开始、处理中、待复核、已完成、失败。
- **自动质检**：配音加速过快（> 1.3×）、画面拉伸过多（> 20%）、识别置信度过低（< 0.6）、译文残留中文、术语未使用等规则逐句检查。
- **字幕校对**：左边视频预览，右边逐句编辑中文和译文，点句子跳到对应画面，质检问题句高亮。
- **画面清理**：擦除原字幕或水印，可框选区域；支持 Goodline 和腾讯云 MPS 两条通道，自动切换。
- **自动配音**：选目标语言、男女声和音色（可试听），一键完成识别、翻译、配音、合成。
- **链接导入**、**成片库**、**任务面板**、**设置**（运营 / 客户两种角色，按余额计费）。

| 新建批次与预检 | 复核编辑器 |
|---|---|
| ![预检](docs/screenshots/preflight.png) | ![复核](docs/screenshots/review-editor.png) |

## 处理流程

```
本地视频 / 抖音链接
  ↓ 预检（时长、格式、预估费用、预算、余额）
  ↓ 画面清理（每条源视频一次）
  ↓ 语音识别 ASR（每条源视频一次）
  ├─ 印尼语：DeepSeek 翻译（注入术语表）→ Azure TTS 配音 → 合成 → 质检
  ├─ 马来语：……
  ├─ 泰语：……
  └─ 越南语：……
        ↓
  合格 → 导出到 <成片目录>/流水线/<批次>/<站点>/{商品}_{站点}_{语言}.mp4 + .srt
  不合格 → 待复核 → 人工修改 → 重新配音或确认通过
```

## 技术栈

Python 3.10+ · Flask（本地服务，仅监听 127.0.0.1）· pywebview（Edge WebView2 桌面窗口）· 原生 HTML / CSS / JS 前端 · ffmpeg · 阿里百炼 DashScope（ASR）· DeepSeek（翻译）· Azure Neural TTS（配音）· 腾讯云 COS / MPS · Goodline · PyInstaller + Inno Setup 打包。

## 快速开始（源码运行，Windows）

1. 安装 Python 3.10 或更高版本，以及 Microsoft Edge WebView2 运行时。
2. 确认 ffmpeg 和 ffprobe 在 PATH 里，或设置环境变量 `YANYI_FFMPEG_DIR` 指向它们所在目录（仓库不附带 ffmpeg）。
3. 双击 `install_deps.bat`：创建 `.venv` 并安装依赖。
4. 把 `.env.example` 复制为 `.env` 并填入你自己的密钥（也可以启动后在「设置」里填写）。
5. 双击 `start.bat`：在 `127.0.0.1:8765` 启动本地服务并打开桌面窗口。

打包安装包：安装 Inno Setup 后运行 `build_installer.bat`。

## 目录结构

```
app.py                     入口
yanyi_app/
  server.py                本地服务与接口（含 /api/pipeline/*）
  batch_pipeline.py        1.4.0 流水线：配方、预检、扇出、质检、导出
  local_dub/               识别、翻译、配音、合成
  wipe.py goodline_wipe.py eraser/   画面清理
  jobs.py                  任务队列（最多 4 个并发）
  billing.py operator.py   计费与运营 / 客户角色
  web/                     前端页面（pipeline.js、workbench.css 等）
packaging/                 PyInstaller / Inno Setup 打包脚本
tests/                     单元测试与界面截图脚本
docs/                      PRD、设计简报、截图
vendor/infinite-canvas/    第三方无限画布（扩展模块，打包版不含）
```

> 代码里很多模块名还叫「砚译 / Yanyi」，这是早期名字的遗留，指的是同一个产品。

## 运行测试

```powershell
python -m pytest -q tests/test_regressions.py tests/test_tts_validator.py tests/test_pipeline.py
node --test tests/polling.test.cjs
```

当前 71 个 Python 测试和 4 个 Node 测试全部通过。**这些测试都使用模拟的上游服务**，还没有用真实视频跑过端到端验收，也没有在真实的 Windows + WebView2 环境里验证打包版。

## 当前状态与已知限制

- 配音语言：中文 → 印尼语、马来语、泰语、越南语。
- 画面清理单条最长 10 分钟（Goodline 的上限），超长视频在预检阶段会被拦截。
- 复核后重新配音按整条进行，暂不支持只重配单句。
- 保留背景音乐（BGM）功能暂未实现。
- 计费：识别（ASR）在流水线里只调用一次，但每种语言的扣费仍各含一次识别费用（沿用 1.3.0 规则，待决定）。
- 完整的偏差清单见 `docs/PRD.md` 第 13.12 节。

## 安全说明

- **仓库不包含任何真实密钥**，`.env.example` 只有空值；`.env`、`data/` 已在 `.gitignore` 中排除。
- 当前版本的上游密钥和余额以明文保存在运行机器的 `data/config.json` 中，只应安装在可信的机器上。计划改为服务端网关托管密钥与计费。
- 去水印和抖音链接下载只能用于你有权使用的内容。

## 文档

- [产品与代码说明](产品与代码说明.md)：功能、角色、流程、限制、数据位置、计费、安全等完整说明
- [PRD](docs/PRD.md)：产品需求文档（第 13 节为自动化流水线）
- [1.4.0 更新说明](CHANGELOG-1.4.0.md)
- [界面设计简报](docs/DESIGN-BRIEF-1.4.0.md)

## 版本

1.4.0（2026-12）
