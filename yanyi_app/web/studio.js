/* 棱声 Studio: navigation, command search and a read-only view of real jobs.
   This classic script runs after app.js and never starts processing tasks. */
(() => {
  "use strict";
  if (window.StudioUI) return;

  const $s = (id) => document.getElementById(id);
  const safe = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
  const icons = {
    search: '<circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 4.5 4.5"/>',
    tasks: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2h6v2M9 9h6M9 13h6M9 17h3"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.4 9a2.7 2.7 0 0 1 5.2.8c0 1.8-2.6 2-2.6 3.7M12 17h.01"/>',
    close: '<path d="m6 6 12 12M6 18 18 6"/>',
    arrow: '<path d="M5 12h14m-5-5 5 5-5 5"/>',
    language: '<path d="M3 5h11M8 3v2M5 5c0 5 4 8 8 10M12 5c0 5-4 8-8 10M14 21l4-10 4 10M16 17h4"/>',
  };
  const icon = (name) => `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name] || icons.arrow}</svg>`;
  const aliases = {
    desk: "工作区 首页 工作台 home dashboard",
    extract: "下载 抖音 链接 导入 提取 视频 import download",
    wipe: "画面清理 去字 擦除 字幕 水印 clean remove",
    "dub-auto": "翻译 多语言 配音 自动 译制 voice translate dub",
    "dub-edit": "手动 编辑 字幕 台词 核对 对嘴 srt edit",
    pipeline: "流水线 批量 配方 多语 复核 质检 batch pipeline recipe",
    tasks: "任务 成品 成片 下载 素材库 导出 library export",
    settings: "翻译 设置 余额 本机 运营 密钥 settings",
  };
  const creations = [
    { view: "dub-auto", name: "译制", icon: "language", desc: "识别、翻译与配音", steps: "导入视频 · 选择语言 · 配音成片" },
  ];
  const RECENT_KEY = "yingwu.studio.recent.v1";
  let activePanel = "";
  let previousFocus = null;
  let previousInert = false;
  let searchResults = [];
  let selectedCommand = 0;
  let taskFilter = "all";
  let taskQuery = "";
  let taskLimit = 60;
  let refreshBusy = false;
  let refreshError = "";
  let lastDataAt = null;
  let taskRows = [];
  let taskSignature = "";
  let recent = [];
  try {
    const stored = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    if (Array.isArray(stored)) recent = stored.filter((item) => item && typeof item.view === "string" && TITLES[item.view] && viewEnabled(item.view) && item.view !== "desk").slice(0, 8);
  } catch (_) { /* Private browsing or an older invalid value must not block UI. */ }

  function routeTitle(view) {
    const title = TITLES[view]?.[0] || view;
    const module = SHELL_META[shellName(view)]?.name || "工作区";
    return /设置$/.test(view) || view.endsWith("-settings") ? `${module}设置` : title;
  }

  function remember(view) {
    if (!TITLES[view] || !viewEnabled(view) || view === "desk" || view === "dub") return;
    recent = [{ view, visitedAt: Date.now() }, ...recent.filter((item) => item.view !== view)].slice(0, 8);
    try { localStorage.setItem(RECENT_KEY, JSON.stringify(recent)); } catch (_) {}
  }

  function nativeModalOpen() {
    return ["confirm-modal", "editor-modal", "video-modal", "canvas-picker"].some((id) => {
      const element = $s(id);
      return element && !element.classList.contains("hidden") && !element.hidden;
    });
  }

  function close({ restoreFocus = true } = {}) {
    if (!activePanel) return;
    $s("studio-overlay").classList.add("hidden");
    $s("studio-overlay").classList.remove("is-drawer");
    $s("shell").inert = previousInert;
    document.body.classList.remove("studio-modal-open");
    activePanel = "";
    document.querySelectorAll("[data-studio-open]").forEach((button) => button.setAttribute("aria-expanded", "false"));
    if (restoreFocus && previousFocus?.isConnected && !previousFocus.closest(".hidden")) previousFocus.focus({ preventScroll: true });
    previousFocus = null;
  }

  function open(panel, options = {}) {
    if (nativeModalOpen()) return;
    if (panel === "tasks" && options.filter) {
      taskFilter = ["all", "active", "attention", "complete"].includes(options.filter) ? options.filter : "all";
      taskQuery = "";
      taskLimit = 60;
    }
    if (activePanel === panel) {
      if (options.filter) renderTaskShell();
      else close();
      return;
    }
    if (!activePanel) {
      previousFocus = document.activeElement;
      previousInert = $s("shell").inert;
    }
    activePanel = panel;
    $s("shell").inert = true;
    document.body.classList.add("studio-modal-open");
    const overlay = $s("studio-overlay");
    overlay.classList.remove("hidden");
    overlay.classList.toggle("is-drawer", panel === "tasks");
    $s("studio-dialog").className = `studio-dialog studio-${panel === "tasks" ? "task-panel" : panel === "help" ? "shortcuts" : panel}`;
    const titles = { command: ["搜索", "查找制作工具与设置"], tasks: ["任务", "处理进度与待处理事项"], help: ["快捷键", "常用操作"] };
    $s("studio-dialog-title").textContent = titles[panel][0];
    $s("studio-dialog-description").textContent = titles[panel][1];
    document.querySelectorAll("[data-studio-open]").forEach((button) => button.setAttribute("aria-expanded", String(button.dataset.studioOpen === panel)));
    if (panel === "command") renderCommand();
    if (panel === "tasks") renderTaskShell();
    if (panel === "help") renderHelp();
    requestAnimationFrame(() => {
      if (activePanel !== panel) return;
      ($s("studio-command-input") || $s("studio-dialog-body").querySelector("button") || $s("studio-close")).focus({ preventScroll: true });
    });
  }

  function renderCommand() {
    $s("studio-dialog-body").innerHTML = `<div class="studio-command-field">${icon("search")}<input class="studio-command-input" id="studio-command-input" type="search" placeholder="搜索译制、任务、设置…" autocomplete="off" role="combobox" aria-label="搜索功能" aria-autocomplete="list" aria-expanded="true" aria-controls="studio-command-results"></div><p class="studio-command-caption" id="studio-command-caption"></p><div class="studio-command-results" id="studio-command-results" role="listbox" aria-label="功能搜索结果"></div><div class="studio-command-footer"><span><kbd>↑</kbd> <kbd>↓</kbd> 选择</span><span><kbd>Enter</kbd> 打开</span><span><kbd>Esc</kbd> 关闭</span></div>`;
    $s("studio-command-input").addEventListener("input", updateSearch);
    updateSearch();
  }

  function updateSearch() {
    const query = ($s("studio-command-input")?.value || "").trim().toLocaleLowerCase();
    const terms = query.split(/\s+/).filter(Boolean);
    const routes = Object.keys(TITLES).filter((view) => view !== "dub" && viewEnabled(view));
    searchResults = routes.map((view) => ({ view, title: routeTitle(view), description: TITLES[view][1], module: SHELL_META[shellName(view)]?.name || "工作区" }))
      .filter((item) => terms.every((term) => `${item.title} ${item.description} ${item.module} ${aliases[item.view] || ""}`.toLocaleLowerCase().includes(term)))
      .sort((a, b) => {
        if (query) return Number(b.title.includes(query)) - Number(a.title.includes(query));
        const ai = recent.findIndex((item) => item.view === a.view);
        const bi = recent.findIndex((item) => item.view === b.view);
        return (ai < 0 ? 99 : ai) - (bi < 0 ? 99 : bi);
      });
    selectedCommand = 0;
    $s("studio-command-caption").textContent = query ? `${searchResults.length} 项结果` : (recent.length ? "最近使用与全部工具" : "全部工具");
    $s("studio-command-results").innerHTML = searchResults.length ? searchResults.map((item, index) => `<button type="button" class="studio-command-item${index === 0 ? " is-selected" : ""}" id="studio-command-${index}" data-studio-command="${index}" role="option" aria-selected="${index === 0}" tabindex="-1"><span class="studio-command-icon">${icon(creations.find((entry) => shellName(entry.view) === shellName(item.view))?.icon || "arrow")}</span><span class="studio-command-copy"><strong>${safe(item.title)}</strong><small>${safe(item.module)} · ${safe(item.description)}</small></span>${!query && recent.some((entry) => entry.view === item.view) ? "<span class=\"studio-command-recent\">最近</span>" : ""}${icon("arrow")}</button>`).join("") : '<div class="studio-task-empty"><strong>未找到工具</strong><p>可搜索「译制」「任务」或「设置」。</p></div>';
    syncCommandSelection();
  }

  function syncCommandSelection() {
    const input = $s("studio-command-input");
    if (!input) return;
    if (!searchResults.length) { input.removeAttribute("aria-activedescendant"); return; }
    input.setAttribute("aria-activedescendant", `studio-command-${selectedCommand}`);
    document.querySelectorAll("[data-studio-command]").forEach((button, index) => {
      button.classList.toggle("is-selected", selectedCommand === index);
      button.setAttribute("aria-selected", String(selectedCommand === index));
    });
    $s(`studio-command-${selectedCommand}`)?.scrollIntoView({ block: "nearest" });
  }

  function navigate(view, options = {}) {
    if (!TITLES[view]) return;
    if (!viewEnabled(view)) view = "desk";
    close({ restoreFocus: false });
    setView(view, options);
    requestAnimationFrame(() => {
      const heading = view === "desk" ? document.querySelector("#page-desk h1") : $s("page-title");
      if (heading && heading.getClientRects().length) { heading.setAttribute("tabindex", "-1"); heading.focus({ preventScroll: true }); }
      else document.querySelector(`.nav-item[data-view="${view}"]`)?.focus({ preventScroll: true });
    });
  }

  function classify(job, phase) {
    if (phase === "failed" || job.error || job.missing) return "attention";
    if (["paused", "awaiting_edit", "review", "ready"].includes(phase)) return "attention";
    if (job.running || job.busy || ["queued", "pending", "running", "preparing", "extracting", "wiping", "transcribing", "translating", "dubbing", "rendering", "downloading", "planning", "generating"].includes(phase)) return "active";
    if (["succeed", "done", "completed", "success"].includes(phase)) return "complete";
    return "idle";
  }

  function collectTasks() {
    const rows = [];
    const seen = new Set();
    const phaseText = { ...PHASE_TEXT, done: "已完成", completed: "已完成", success: "已完成", review: "待审核", ready: "待补充素材", pending: "等待处理", running: "处理中", planning: "规划中", draft: "草稿", cancelled: "已取消" };
    function add(job, module, view, fallback, source = "") {
      if (!job || typeof job !== "object" || (!job.id && !job.task_id && !job.running && !job.busy)) return;
      const id = String(job.id || job.task_id || "current");
      const key = `${module}:${id}`;
      if (seen.has(key)) return;
      seen.add(key);
      const phase = String(job.phase || job.status || (job.busy || job.running ? "running" : "draft"));
      const kind = classify(job, phase);
      const percent = Number.isFinite(Number(job.percent)) && job.percent != null ? Math.max(0, Math.min(100, Number(job.percent))) : null;
      rows.push({ key, id, module, view, source, phase, kind, assetId: String(job.ready_asset_id || job.task_id || id), name: String(job.task_name || job.label || job.title || job.name || job.product_name || job.prompt || fallback).slice(0, 120), status: job.missing ? "文件缺失" : phaseText[phase] || (kind === "active" ? "处理中" : "待继续"), detail: String(job.error || job.message || ""), percent, time: job.updated_at || job.created_at || "" });
    }
    const queue = state.data?.queue?.jobs || [];
    const videoView = (job) => {
      const phase = job.phase || job.status;
      const complete = ["succeed", "done", "completed", "success"].includes(phase);
      if (job.mode === "wipe" && !complete) return "wipe";
      if (job.mode !== "wipe" && complete) return "tasks";
      return phase === "awaiting_edit" || assetLane(job) === "edit" ? "dub-edit" : "dub-auto";
    };
    queue.forEach((job) => add(job, "译制", videoView(job), "视频处理任务", "queue"));
    const queuedAssets = new Set(queue.flatMap((job) => [job.id, job.task_id, job.ready_asset_id].filter(Boolean).map(String)));
    (state.data?.tasks || []).filter((job) => !queuedAssets.has(String(job.id || job.task_id || ""))).forEach((job) => add({ ...job, status: job.status || "succeed" }, "译制", "tasks", "已完成的视频", "library"));
    (state.data?.ready_assets || []).filter((job) => ![job.id, job.job_id, job.dub_job_id].some((id) => id && queuedAssets.has(String(id))) && (job.missing || ["failed", "paused", "awaiting_edit"].includes(job.status))).forEach((job) => add(job, "译制", videoView(job), "待处理素材", "ready"));
    const priorities = { attention: 0, active: 1, idle: 2, complete: 3 };
    return rows.sort((a, b) => priorities[a.kind] - priorities[b.kind] || (Date.parse(b.time) || 0) - (Date.parse(a.time) || 0));
  }

  function renderTaskShell() {
    taskSignature = "";
    $s("studio-dialog-body").innerHTML = `<div class="studio-task-toolbar"><p id="studio-task-sync" role="status"></p><button type="button" class="btn outline sm" id="studio-task-refresh" data-studio-refresh>刷新</button></div><div class="studio-task-search"><label for="studio-task-search" class="sr-only">搜索任务名称、工具或状态</label><input type="search" class="input" id="studio-task-search" placeholder="搜索任务、工具或状态…" value="${safe(taskQuery)}" autocomplete="off"><button type="button" class="text-btn" id="studio-task-clear" data-studio-clear-task-search>清除</button></div><div class="studio-task-tabs" role="group" aria-label="按状态筛选任务"><button type="button" data-task-filter="all">全部</button><button type="button" data-task-filter="active">进行中</button><button type="button" data-task-filter="attention">需处理</button><button type="button" data-task-filter="complete">已完成</button></div><p id="studio-task-summary" class="studio-task-summary" role="status"></p><div class="studio-task-list" id="studio-task-list"></div><button type="button" class="btn outline sm studio-task-more" id="studio-task-more" data-studio-more-tasks hidden>加载更多</button><p class="studio-task-footnote">本机任务。选择一项可查看详情或继续处理。</p>`;
    $s("studio-task-search").addEventListener("input", (event) => { taskQuery = event.target.value; taskLimit = 60; renderTasks({ resetScroll: true }); });
    renderTasks();
  }

  function renderTasks({ resetScroll = false } = {}) {
    if (activePanel !== "tasks") return;
    const all = collectTasks();
    taskRows = all;
    const terms = taskQuery.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
    const filtered = all.filter((row) => (taskFilter === "all" || row.kind === taskFilter) && terms.every((term) => `${row.name} ${row.module} ${row.status} ${row.detail}`.toLocaleLowerCase().includes(term)));
    const labels = { all: "全部", active: "进行中", attention: "需处理", complete: "已完成" };
    document.querySelectorAll("[data-task-filter]").forEach((button) => {
      const value = button.dataset.taskFilter;
      const count = value === "all" ? all.length : all.filter((row) => row.kind === value).length;
      button.textContent = `${labels[value]} ${count}`;
      button.classList.toggle("is-active", value === taskFilter);
      button.setAttribute("aria-pressed", String(value === taskFilter));
    });
    const offline = typeof backendOffline !== "undefined" && backendOffline;
    $s("studio-task-sync").textContent = refreshBusy ? "正在刷新任务…" : refreshError || (offline ? "本机服务暂未连接，以下为上次状态" : state.data ? (lastDataAt ? `更新于 ${lastDataAt.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}` : "已读取本机任务") : "暂无任务状态，请刷新或检查本机服务");
    $s("studio-task-sync").classList.toggle("is-error", Boolean(refreshError || offline));
    $s("studio-task-refresh").disabled = refreshBusy;
    $s("studio-task-refresh").textContent = refreshBusy ? "刷新中…" : "刷新";
    $s("studio-task-clear").hidden = !taskQuery;
    $s("studio-task-summary").textContent = `显示 ${Math.min(taskLimit, filtered.length)} / ${filtered.length} 条${terms.length ? "匹配任务" : "任务"}`;
    const more = $s("studio-task-more");
    more.hidden = filtered.length <= taskLimit;
    more.textContent = `加载更多（剩余 ${Math.max(0, filtered.length - taskLimit)} 条）`;
    const signature = JSON.stringify([taskFilter, taskQuery, taskLimit, filtered, Boolean(state.data)]);
    if (signature === taskSignature) return;
    taskSignature = signature;
    const list = $s("studio-task-list");
    const focusedKey = document.activeElement?.dataset.studioTask;
    const scroller = $s("studio-dialog-body");
    const scrollTop = scroller.scrollTop;
    const isFiltered = Boolean(terms.length || taskFilter !== "all");
    list.innerHTML = filtered.length ? filtered.slice(0, taskLimit).map((row) => `<button type="button" class="studio-task-row" data-studio-task="${safe(row.key)}" data-status="${row.kind}"><span class="studio-task-row-head"><strong>${safe(row.name)}</strong><span class="studio-task-status">${safe(row.status)}</span></span><span class="studio-task-meta">${safe(row.module)}${row.time ? ` · ${safe(formatStamp(row.time))}` : ""}</span>${row.kind === "active" && row.percent != null ? `<span class="studio-task-progress" role="progressbar" aria-label="任务进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${row.percent}"><span style="width:${row.percent}%"></span></span>` : ""}${row.detail ? `<small class="studio-task-detail">${safe(row.detail)}</small>` : ""}<span class="studio-task-link">${row.phase === "awaiting_edit" && row.source === "queue" ? "校对字幕" : row.view === "tasks" ? "查看成片" : `打开${safe(row.module)}`}${icon("arrow")}</span></button>`).join("") : `<div class="studio-task-empty">${icon("tasks")}<strong>${state.data ? (isFiltered ? "没有匹配的任务" : "暂无任务") : "任务状态尚未加载"}</strong><p>${state.data ? (isFiltered ? "更换搜索条件，或清除筛选。" : "提交任务后将显示处理进度。") : "刷新以重新读取本机任务。"}</p>${isFiltered ? '<button type="button" class="btn outline sm" data-studio-reset-tasks>清除筛选</button>' : state.data ? '<button type="button" class="btn outline sm" data-studio-route="desk">返回工作区</button>' : ""}</div>`;
    scroller.scrollTop = resetScroll ? 0 : scrollTop;
    if (focusedKey) {
      const next = [...list.querySelectorAll("[data-studio-task]")].find((button) => button.dataset.studioTask === focusedKey);
      (next || $s("studio-task-search")).focus({ preventScroll: true });
    }
  }

  async function refreshTasks() {
    if (refreshBusy) return;
    refreshBusy = true;
    refreshError = "";
    renderTasks();
    try {
      const boot = await api("/api/bootstrap");
      applyBootstrap(boot, false);
      setBackendOffline(false);
      lastDataAt = new Date();
      renderDesk();
    } catch (error) {
      refreshError = `刷新失败：${error?.message || "无法连接本机服务"}`;
    } finally {
      refreshBusy = false;
      render();
    }
  }

  async function openTask(key) {
    const row = taskRows.find((item) => item.key === key);
    if (!row) return;
    if (row.view === "tasks") {
      $s("studio-library-search").value = "";
      $s("studio-library-language").value = "";
    }
    navigate(row.view, { taskId: ["doctor", "clone"].includes(row.source) ? row.id : "" });
    try {
      if (row.source === "queue" && row.phase === "awaiting_edit") {
        await openEditor(row.id);
      } else if (!["doctor", "clone"].includes(row.source)) {
        requestAnimationFrame(() => {
          let card = row.view === "tasks"
            ? [...document.querySelectorAll("#task-list .library-card")].find((card) => [row.assetId, row.id].includes(card.dataset.id))
            : [...document.querySelectorAll(`#page-${row.view} .ready-card`)].find((card) => [row.assetId, row.id].includes(card.dataset.id));
          if (!card && row.source === "queue") {
            card = [...document.querySelectorAll("#dock [data-retry-job], #dock [data-resume], #dock [data-edit], #dock [data-cancel]")].find((button) => [button.dataset.retryJob, button.dataset.resume, button.dataset.edit, button.dataset.cancel].includes(row.id))?.closest(".queue-row");
          }
          if (card && card.getClientRects().length) {
            card.scrollIntoView({ block: "center" });
            card.classList.add("is-located");
            setTimeout(() => card.classList.remove("is-located"), 1800);
            const action = card.querySelector("button:not([disabled])");
            if (action) action.focus({ preventScroll: true });
            else { card.setAttribute("tabindex", "-1"); card.focus({ preventScroll: true }); }
          }
        });
      }
    } catch (error) {
      toast(error?.message || "任务暂时无法打开，请刷新后重试", "err");
    }
  }

  function renderHelp() {
    const keys = [["Ctrl / ⌘ + K", "搜索并打开工具"], ["↑ / ↓，Enter", "选择并打开搜索结果"], ["Esc", "关闭弹窗，或返回工作区"], ["Tab / Shift + Tab", "向前或向后选择操作"], ["?", "打开快捷键说明（输入时除外）"]];
    $s("studio-dialog-body").innerHTML = `<div class="studio-key-list">${keys.map(([key, description]) => `<div class="studio-key-row"><span>${description}</span><kbd>${key}</kbd></div>`).join("")}</div><p class="studio-create-note">在文本框里输入时，快捷键不会触发。</p>`;
  }

  function render(data) {
    if (data) lastDataAt = new Date();
    const rows = collectTasks();
    const count = rows.filter((row) => row.kind === "active" || row.kind === "attention").length;
    const attention = rows.filter((row) => row.kind === "attention").length;
    ["studio-task-count", "studio-rail-count"].forEach((id) => {
      const badge = $s(id);
      if (badge) { badge.textContent = String(count); badge.hidden = !count; badge.classList.toggle("has-attention", attention > 0); }
    });
    document.querySelectorAll('[data-studio-open="tasks"]').forEach((button) => {
      if (button.dataset.studioTaskFilter) return;
      button.setAttribute("aria-label", count ? `任务，${count - attention} 条进行中，${attention} 条需处理` : "任务");
    });
    renderTasks();
  }

  function install() {
    const appbar = $s("appbar");
    if (!appbar || !$s("shell")) return;
    const toolbar = document.createElement("div");
    toolbar.className = "studio-toolbar";
    toolbar.innerHTML = `<button type="button" class="studio-search-trigger" data-studio-open="command" aria-haspopup="dialog" aria-expanded="false">${icon("search")}<span>搜索工具与任务…</span><kbd>Ctrl K</kbd></button><div class="studio-toolbar-actions"><button type="button" class="btn outline sm studio-task-trigger" id="studio-task-trigger" data-studio-open="tasks" aria-haspopup="dialog" aria-expanded="false">${icon("tasks")}<span>任务</span><span class="studio-count" id="studio-task-count" hidden>0</span></button><button type="button" class="btn ink sm studio-create-trigger" data-view="wipe">${icon("plus")}<span>导入视频</span></button><button type="button" class="icon-btn studio-help-trigger" data-studio-open="help" aria-label="快捷键说明" title="快捷键说明（?）" aria-haspopup="dialog" aria-expanded="false">${icon("help")}</button></div>`;
    appbar.insertBefore(toolbar, appbar.querySelector(".appbar-actions"));
    const overlay = document.createElement("div");
    overlay.id = "studio-overlay";
    overlay.className = "studio-overlay hidden";
    overlay.innerHTML = `<div class="studio-backdrop" data-studio-close></div><section class="studio-dialog" id="studio-dialog" role="dialog" aria-modal="true" aria-labelledby="studio-dialog-title" aria-describedby="studio-dialog-description" tabindex="-1"><header class="studio-dialog-head"><div><h2 id="studio-dialog-title"></h2><p id="studio-dialog-description"></p></div><button type="button" class="icon-btn" id="studio-close" data-studio-close aria-label="关闭弹窗">${icon("close")}</button></header><div class="studio-dialog-body" id="studio-dialog-body"></div></section>`;
    document.body.appendChild(overlay);
    document.addEventListener("click", (event) => {
      const trigger = event.target.closest("[data-studio-open]");
      if (trigger) { event.preventDefault(); open(trigger.dataset.studioOpen, { filter: trigger.dataset.studioTaskFilter }); return; }
      if (event.target.closest("[data-studio-close]")) { close(); return; }
      const route = event.target.closest("[data-studio-route]");
      if (route) { navigate(route.dataset.studioRoute); return; }
      const command = event.target.closest("[data-studio-command]");
      if (command) { const item = searchResults[Number(command.dataset.studioCommand)]; if (item) navigate(item.view); return; }
      const filter = event.target.closest("[data-task-filter]");
      if (filter) { taskFilter = filter.dataset.taskFilter; taskLimit = 60; renderTasks({ resetScroll: true }); return; }
      if (event.target.closest("[data-studio-clear-task-search], [data-studio-reset-tasks]")) {
        if (event.target.closest("[data-studio-reset-tasks]")) taskFilter = "all";
        taskQuery = "";
        taskLimit = 60;
        $s("studio-task-search").value = "";
        $s("studio-task-search").focus();
        renderTasks({ resetScroll: true });
        return;
      }
      if (event.target.closest("[data-studio-more-tasks]")) {
        const next = taskLimit;
        taskLimit += 60;
        renderTasks();
        $s("studio-task-list").querySelectorAll("[data-studio-task]")[next]?.focus();
        return;
      }
      if (event.target.closest("[data-studio-refresh]")) { refreshTasks(); return; }
      const task = event.target.closest("[data-studio-task]");
      if (task) openTask(task.dataset.studioTask);
    });
    // Capture before app.js's global Escape / number handlers, only for our dialogs.
    window.addEventListener("keydown", (event) => {
      if (event.isComposing) return;
      const commandKey = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k" && !event.altKey;
      if (commandKey && !nativeModalOpen()) { event.preventDefault(); event.stopImmediatePropagation(); open("command"); return; }
      if (!activePanel) {
        if (event.key === "?" && !typingTarget(event.target) && !nativeModalOpen()) { event.preventDefault(); event.stopImmediatePropagation(); open("help"); }
        return;
      }
      if (event.key === "Escape") { event.preventDefault(); event.stopImmediatePropagation(); close(); return; }
      if (event.key === "Tab") {
        const focusables = [...$s("studio-dialog").querySelectorAll('button:not([disabled]):not([tabindex="-1"]), input:not([disabled]), [tabindex="0"]')].filter((element) => element.getClientRects().length);
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (!first) { event.preventDefault(); $s("studio-dialog").focus(); }
        else if (event.shiftKey && (document.activeElement === first || !$s("studio-dialog").contains(document.activeElement))) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && (document.activeElement === last || !$s("studio-dialog").contains(document.activeElement))) { event.preventDefault(); first.focus(); }
        event.stopImmediatePropagation();
        return;
      }
      if (activePanel === "command" && event.target === $s("studio-command-input")) {
        if (["ArrowDown", "ArrowUp"].includes(event.key)) {
          event.preventDefault();
          if (searchResults.length) selectedCommand = (selectedCommand + (event.key === "ArrowDown" ? 1 : -1) + searchResults.length) % searchResults.length;
          syncCommandSelection();
        } else if (event.key === "Enter" && searchResults[selectedCommand]) { event.preventDefault(); navigate(searchResults[selectedCommand].view); }
      }
      event.stopImmediatePropagation();
    }, true);
    window.addEventListener("studio:viewchange", (event) => { remember(event.detail?.view); render(); });
    window.addEventListener("studio:datachange", () => render(state.data));
    window.addEventListener("studio:connection", () => renderTasks());
    render(state.data);
  }

  window.StudioUI = Object.freeze({ render, collectTasks, recentViews: () => recent.map((item) => ({ ...item, title: routeTitle(item.view) })), openCommand: () => open("command"), openTasks: (options) => open("tasks", options), openHelp: () => open("help"), close });
  install();
})();
