# 棱声 Prismdub 1.4.0 更新说明

## 更名
- 产品名由「帧序 Frameflow」改为「棱声 Prismdub」：像棱镜把一束光分成多色，一条中文视频分出多国语言版本。
- 为保留老用户数据，内部标识 PRODUCT_SLUG（Yingwu）、数据目录和安装包 AppId 不变。

基于 1.3.0 源码。本版实现了 PRD 第 13 节「自动化批量译制流水线」的 MVP，并重新设计了界面。
不包含任何真实密钥；`.env.example` 只有占位符。密钥、余额（`credits_rmb`）、运营密码的存储方式和扣费方式都**没有改**（「A 先不改」）。

---

## 一、新增：流水线（PRD 13 MVP）

### 1. 配方（`yanyi_app/batch_pipeline.py`，存在 `data/pipeline_recipes.json`）
- 目标语言可多选（印尼语 id / 马来语 ms / 泰语 th / 越南语 vi），每种语言单独选音色（自动或指定 Azure 音色），并填站点名（就是导出文件夹的名字，默认 印尼站 / 马来站 / 泰国站 / 越南站）。
- 术语表：一行一个中文词条，分别填各语言的译法。翻译时会注入 DeepSeek 提示词（`local_dub/translate.py` 新增 `glossary_prompt`，只列出本批原文里出现的词条），质检时检查译文有没有用上。术语表改了，旧译文自动作废、重新翻译（`runner.py` 里按语言记录 `.glossary_<lang>` 标记）。
- 背景音乐：只有「不保留」可选。「保留原背景音乐」显示为不可选，标【待补】。原因是现在的合成（`render.mux`）只输出新配音轨，没有做人声和背景音分离。
- 导出命名规则：默认 `{商品}_{站点}_{语言}`，另外可以用 `{语言名}` `{序号}` `{日期}` `{批次}`。写了不认识的字段会被拒绝；规则里至少要有 `{商品}` 或 `{序号}`，否则文件会重名。非法文件名字符会替换成 `_`。
- 单批预算上限（元）；画面清理开关；画面字幕开关。
- 存储方式和 config / ready_assets 一样：JSON 原子写入（先写 .tmp 再替换），文件损坏时先备份成 `.corrupt.<时间>.bak` 再按空处理。

### 2. 投入
- 本地文件：页面上传（存到 `data/pipeline/inputs/`），或者用系统文件框选择（不复制文件）。
- 抖音链接：用现有的 `/api/extract/start`（`extract_pool`），单次最多 20 条，下载完把本机路径交给预检。

### 3. 预检（`precheck()`，接口 `/api/pipeline/precheck`）
- 每条视频用 ffprobe 读时长、封装格式和音视频编码。下面几种情况会被拦下：文件不存在、格式不支持、没有画面轨或音轨、读不到时长。
- 费用预估：只读调用 `billing.estimate_dub_cost` 和单价表（`billing_rates` 覆盖值同样生效）。因为还没有转写稿，只能按时长推算，算法见 `estimate_language_usage`，按上限估。
- 要做画面清理、但时长超过 600 秒的视频会被拦下，可以选三种处理：「切片」（ffmpeg `-c copy` 按 590 秒分段，不重新编码，没有上游费用）、「跳过画面清理」、「移出本批」。
- 整批拦截：预估总价超过单批预算，或者在客户模式下超过当前余额，整批不能开始。

### 4. 扇出（复用 `jobs.JobManager`）
- 每条源视频：画面清理 1 次（mode=wipe，成片放进批次目录，不进配音素材池）→ 识别 1 次（首个语言的任务带 `stop_after=asr`）→ 识别完成后，首语言任务改成全自动继续，其余语言各开一条 `local_dub` 任务。所有语言共用同一个工作目录里的中文识别结果（`zh.srt`）和清理好的视频。
- 队列持久化、自动重试、恢复、取消都用原来 jobs.py 的机制。为流水线新增了几个小钩子：`add_listener` / `hold_queued` / `release_held` / `requeue_pipeline_job` / `mark_for_review` / `close_review`。另外两处调整：流水线任务的去重指纹带上语言，避免同一源视频的不同语言被去重吞掉；流水线任务由流水线统一清理工作目录，不在单条完成时清理，避免删掉其他语言还要用的音频。

### 5. 自动质检（`run_qc()`；阈值只在 `QC_THRESHOLDS` 一处配置）
逐句检查，命中下面任一条就标「需复核」：
- 配音加速超过 1.3 倍。实际倍率按「TTS 语速 × 对齐整体 atempo × 合成兜底 atempo」计算。
- 画面拉长超过 20%（合成的 `video_setpts - 1`）。
- 译文里残留中文字符。
- 术语表里的词没有用上。
- 识别置信度低于 0.6（只有上游返回句级置信度时才检查）。
- 中文或译文是空句。

为了拿到这些数据，原有流程里加了几个只记录、不改行为的小文件（`*.qc.json`）：`step_tts` 记每句语速，`build_dub_track` 记整体 atempo，`asr_dashscope` 在有置信度时记置信度。`cleanup` 清理时会保留它们和 `render_meta.json`。

### 6. 分流
- 合格：按命名规则导出到 `<成片目录>/流水线/<批次名>/<站点>/`，成片和 SRT 都在里面。
- 需复核：任务转成「待编辑字幕（译文阶段）」，进入复核队列。点「复核」会打开原来的字幕校对编辑器，并直接跳到第一句问题句。改完点「开始配音」会重新配这一条语言，完成后自动重新质检。也可以「确认通过」，不改字幕直接导出，不再计费。
- 单句重配：现有的编辑器和 runner 不支持只重配一句（`invalidate_tts` 会删掉全部分句配音，`step_tts` 也会整目录重做），所以现在是**整条重配**，编辑器里写了这句提示。

### 7. 通知
批次处理完后，在应用内弹出提示：合格 / 待复核 / 失败各多少条，加上共花费。同时尝试用网页 Notification API 发系统通知（WebView2 允许时才会显示）。pywebview 没有原生通知接口，系统通知不可用时只显示应用内提示。

### 8. 异常处理
- 单条失败不影响整批。流水线任务不再触发原来「一条配音失败就暂停其他排队配音」的保护；普通任务仍按原规则处理。
- 超时、网络这类可重试的错误，自动重试 2 次（`RETRYABLE_PATTERNS`）。
- 预算 / 余额：放下一步之前先检查「已花 + 进行中的预估 + 下一步预估」是否超过预算，以及客户模式下的余额；超过就整批暂停，并挂起排队中的任务。任务报「余额不足」也会暂停整批，不算失败。继续时可以调高预算。
- 重启：批次存在 `data/pipeline_batches.json`。重启后被暂停的配音任务会自动恢复；被重启打断的**付费画面清理不会自动重跑**（沿用 1.3.0 的防重复扣费规则），整批暂停，等用户点「继续」后再重试（会复用已有的 Goodline 任务号和结果）。

### 9. 「流水线」页面
- 左栏：批次列表（状态、进度、已花 / 预算），下面是配方列表。
- 右栏：批次头部（进度、花费 / 预算 / 预估、暂停 / 继续 / 取消 / 打开导出文件夹），五栏看板计数（待开始 / 处理中 / 待复核 / 已完成 / 失败，点哪栏就筛哪栏），下面是条目明细表格。
- 新建批次：选配方 → 投入视频 → 自动预检（被拦下的条目在行内选择处理方式）→ 开始。

### 10. 接口（`server.py`，沿用原来的 JSON / 错误返回格式）
`GET /api/pipeline/boot`、`GET|POST /api/pipeline/recipes`、`PUT|DELETE /api/pipeline/recipes/<id>`、`POST /api/pipeline/upload`、`POST /api/pipeline/pick`、`POST /api/pipeline/precheck`、`GET|POST /api/pipeline/batches`、`GET|DELETE /api/pipeline/batches/<id>`、`POST /api/pipeline/batches/<id>/{pause|resume|cancel|open}`、`POST /api/pipeline/batches/<id>/items/<item>/<lang>/{approve|retry}`、`GET /api/pipeline/review`、`POST /api/pipeline/notifications/ack`，以及给字幕校对预览用的 `GET /api/jobs/<id>/source-media`。另外，`GET /api/jobs/<id>/editor` 对流水线任务会附带 `pipeline.qc`。

## 二、界面改版
- 新增 `web/workbench.css`（最后加载），改成浅色工作台主题：只用一种强调色，主次按钮层级清楚，状态胶囊统一，任务抽屉改成紧凑行，素材列表不再被拉伸成高块。详见 `DESIGN-BRIEF-1.4.0.md`。
- 字幕校对弹窗：左边视频预览 + 质检摘要，右边句子表格。问题句高亮，点句子画面会跳到对应时间。
- 侧栏新增「流水线」入口（带待复核角标），工作区首页新增「批量流水线」入口，Ctrl+K 搜索也能搜到。
- 原来的 id / class / data-* 都保留；app.js 只改了新页面要用的部分：路由表、页面切换、编辑器的质检高亮和视频预览。
- 修正提示文字：「单条最长 45 分钟」改为「画面清理单条最长 10 分钟」，和 Goodline 实际 600 秒的上限一致。

## 三、其他
- `VERSION` 改为 1.4.0（`product.py`、`packaging/setup.iss`，`packaging/version_guard.py` 校验通过）。前端资源版本号统一改为 `?v=14000`。
- 根目录 3 个文件名乱码的 `.bat`（PRD 12 P2）按内容改成 ASCII 文件名：`install_deps.bat`（原「安装依赖」）、`start.bat`（原「启动」）、`build_installer.bat`（打包安装包）。`pack_dev_transfer.py` 和 `requirements-local-dub.txt` 里对它们的引用也同步改了。

## 四、测试
- 新增 `tests/test_pipeline.py`（43 个用例），覆盖：配方增删改查和校验、命名规则、预检（时长 / 格式 / 600 秒拦截与切片 / 跳过清理 / 预算 / 余额）、全部质检规则、术语表注入 DeepSeek 提示词（翻译客户端是模拟的）、扇出状态机（擦除 1 次、识别 1 次、按语言扇出、合格导出、复核、确认通过、复核后重配、自动重试 2 次、单条失败不影响整批、预算暂停与继续、余额暂停、重启恢复、重启后清理不自动重跑、切片、取消）、JobManager 新钩子，以及一个「真实队列 + 假上游」的端到端冒烟测试。所有上游都是模拟的，不联网。
- 结果：`python -m pytest tests/test_regressions.py tests/test_tts_validator.py tests/test_pipeline.py` 共 71 个用例全部通过（另有 49 个子测试）；`node --test tests/polling.test.cjs` 4 个全部通过。
- 截图：`tests/pipeline_shots.py` 用离线假数据启动 Flask，用 Playwright（Chromium）在 1440×900 下截图。
- 另外在本机用 ffmpeg 实测过 `split_video`：25 秒视频切成 10.02 / 10.0 / 5.0 秒三段；`probe_media` 也实测可用。

## 五、没有测过的（本环境无法运行）
- 真实上游的完整流程：Goodline / 腾讯云 MPS 擦除、阿里百炼识别、DeepSeek 翻译（术语表真实效果）、Azure 配音、真实视频合成。质检阈值也**没有用真实视频标定过**（PRD 13.11）。
- Windows、pywebview、WebView2 下的表现，包括系统通知能不能弹、系统文件框（tkinter）。
- 原有的 `tests/*_browser.py`（需要 Microsoft Edge channel）没有运行；`design_browser.py` 等的页面清单里没有「流水线」。
- 打包（PyInstaller / Inno Setup）没有运行。

## 六、【待补】和已知偏差
1. **识别费用按语言重复计**：识别只跑一次，但沿用 1.3.0 的扣费规则（每条语言任务成功后，都按本条的 asr 时长 + token + 配音字符扣费），所以 4 种语言会扣 4 次识别费。预检预估也按这个口径算，和实际扣费一致。要不要改成每个源视频只扣一次识别费，需要运营决定，本版不改（A 先不改）。
2. **单句重配**：不支持，复核后整条语言重配，而且按现有规则再扣一次费。
3. **保留背景音乐**：不可用（没有人声分离）。
4. **识别置信度**：现在的 DashScope 结果解析会读取 `confidence` / `sentence_confidence` / `score` 字段，但没有核实真实返回里有没有这些字段。没有时这一项质检会跳过，并在结果里注明。
5. **画面拉长**：合成时整条视频是统一变速，所以这一项按整条视频标记，不按句标记。
6. **加速倍率**：用的是发给 Azure 的语速参数和 atempo 参数，不是实测的音频时长。
7. **擦除区域**：配方里没有框选擦除区域的界面，用的是全局设置里的 `wipe_region`；没设时按整屏自动检测。
8. **多语言共用工作目录**：`.tts_engine` 标记是一个视频一份，不是一个语言一份。重启后恢复时，某个语言可能会重做 TTS：上游会多花钱，但本机不会多扣余额。为了不改变原来的复用行为，本版没有改。
9. 流水线上传的原始视频（`data/pipeline/inputs/`）和切片（`data/pipeline/<批次>/split/`）不会自动清理。
10. 链接下载复用 `extract_pool`，下载批次只存在内存里。下载过程中重启，需要重新粘贴链接（和 1.3.0 一样）。
11. 预算判断用的是 `billing.py` 的估算价和任务记录的估算花费，不是上游实际账单。
12. 字幕校对还没有波形和时间轴。
