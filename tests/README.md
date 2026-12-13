# 离线回归检查

在项目根目录运行：

```powershell
python -m unittest discover -s tests -v
node --test tests/polling.test.cjs
```

Python 测试将应用可写目录隔离到临时目录，不使用现有任务、素材和配置；
云端任务不实际提交，画布预热关闭。Node 测试直接提取页面中的请求与轮询函数，
模拟超时、阶段切换和前后台切换，不需要启动浏览器或连接外部接口。

覆盖：队列进度写入节流、关键状态立即保存、恢复与重试、异常释放席位、
下载阶段计数、旧任务兼容、字幕编辑素材保护、核心只读接口、请求超时、
无效响应、重复全量刷新和轮询重叠。

这些检查不代表真实视频的识别、翻译、配音和合成已做端到端验收。

1.4.0 流水线：`tests/test_pipeline.py` 覆盖配方增删改查、预检、质检规则、命名规则、扇出状态机、预算和余额暂停、重启恢复、术语表注入 DeepSeek 提示词，以及真实队列加假上游的冒烟测试（不联网）。
`python tests/pipeline_shots.py <输出目录>` 用离线假数据和 Playwright Chromium 截取 1440×900 的主要页面。

工作台交互回归（需要 Python Playwright 和 Microsoft Edge）：

```powershell
python tests/workbench_browser.py
python tests/ui_browser.py
python tests/theme_browser.py
python tests/design_browser.py
```

工作台检查使用隔离数据并拦截全部 API 请求，验证概览数量、任务搜索和筛选、
超过 60 条任务的加载、任务跳转、成片元数据更新和焦点保留，以及小窗口侧栏关闭。
不会提交视频处理任务。截图保存在 `output/workbench-interactions/`。

设计检查覆盖工作区、译制、画面清理、字幕校对、链接导入、产品库、产品短片、
两种剪辑、视频分析、视频复刻、成片和设置的暗色、亮色及窄屏布局。
检查横向溢出、操作区重叠、页面标题裁切和顶部按钮位置，并记录正文的溢出候选。
素材和文案均使用离线测试数据，不创建短片草稿或提交处理任务。
截图和测量报告保存在 `output/design-refinement/`。
修复单页布局时可用 `--views desk maker-studio --widths 390 --themes light` 定向复验；
不传参数时覆盖全部 52 种页面、主题与窗口组合。

字体调整可运行 `python tests/copy_browser.py --phase before` 和 `--phase after`。
前者使用 `output/typography-refinement/baseline/` 保存的旧样式，后者使用当前样式，
保持相同文字、空数据及窗口尺寸；CDP 报告记录实际绘制的字体与字形数量。
暗色桌面、窄屏截图和报告保存在 `output/typography-refinement/`。

首页滚动需要实际浏览器验收。安装有 Python Playwright 和 Microsoft Edge 时运行：

```powershell
python tests/scroll_browser.py
```

此检查使用临时应用数据和本地拦截响应，在四种窗口尺寸下实际发送鼠标滚轮，
确认首页可以滚到底部、返回顶部，以及从配音页返回后仍可滚动。
