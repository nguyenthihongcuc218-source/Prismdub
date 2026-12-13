/* ==========================================================================
   棱声 — 前端交互层
   章节：C1 常量 ｜ C2 状态/工具 ｜ C3 去水印舞台 ｜ C4 配音/成片 ｜ C5 设置/轮询
   ========================================================================== */

/* ---------- C1 · 页面标题 ---------- */
const TITLES = {
  desk: ["工作区", "素材、任务与译制流程"],
  extract: ["链接导入", "通过分享链接导入视频"],
  wipe: ["画面清理", "去除视频中的字幕与水印"],
  dub: ["自动配音", "识别、翻译与配音"],
  "dub-auto": ["自动配音", "识别、翻译与配音"],
  "dub-edit": ["字幕校对", "核对字幕后翻译与配音"],
  pipeline: ["流水线", "按配方批量出多语成片，只复核有问题的条目"],
  tasks: ["成片", "已完成的视频与字幕"],
  settings: ["译制设置", "路径、字幕样式与计费"],
};

const SHELL_META = {
  desk: { name: "工作区", home: "desk" },
  yanyi: { name: "译制", home: "dub-auto" },
};

const WORKBENCH_APPS = [
  {
    id: "yanyi",
    name: "译制",
    desc: "识别、翻译与配音",
    enter: "dub-auto",
    ready: true,
    routes: [
      { view: "extract", label: "链接导入" },
      { view: "wipe", label: "画面清理" },
      { view: "dub-auto", label: "自动配音" },
      { view: "dub-edit", label: "字幕校对" },
      { view: "pipeline", label: "流水线" },
      { view: "settings", label: "设置" },
    ],
  },
];

function isDeskView(view = state.view) {
  return view === "desk";
}

function isMakerView(view = state.view) {
  return String(view || "").startsWith("maker-");
}

function isMixerView(view = state.view) {
  return view === "mixer" || view === "mixer-ai";
}

function isDoctorView(view = state.view) {
  return String(view || "").startsWith("doctor");
}

function isCloneView(view = state.view) {
  return String(view || "").startsWith("clone");
}

function isCanvasView(view = state.view) {
  return String(view || "").startsWith("canvas");
}

function canvasEnabled() {
  return document.body.dataset.canvasEnabled !== "0" && state.data?.features?.canvas !== false;
}

function viewEnabled(view) {
  return canvasEnabled() || !isCanvasView(view);
}

function visibleWorkbenchApps() {
  return WORKBENCH_APPS.filter((app) => viewEnabled(app.enter) && (app.id !== "canvas" || canvasEnabled()));
}

function isCanvasHostView(view = state.view) {
  return view === "canvas" || view === "canvas-edit" || view === "canvas-image" || view === "canvas-video";
}

function shellName(view = state.view) {
  if (isDeskView(view)) return "desk";
  if (isMakerView(view)) return "maker";
  if (isMixerView(view)) return "mixer";
  if (isDoctorView(view)) return "doctor";
  if (isCloneView(view)) return "clone";
  if (isCanvasView(view)) return "canvas";
  return "yanyi";
}

function isYanyiView(view = state.view) {
  return shellName(view) === "yanyi";
}

function isDubView(view = state.view) {
  return view === "dub-auto" || view === "dub-edit" || view === "dub";
}

function dubPage() {
  return state.view === "dub-edit" ? $("page-dub-edit") : $("page-dub-auto");
}

function dubField(name) {
  return dubPage()?.querySelector(`[data-dub-field="${name}"]`) || document.querySelector(`[data-dub-field="${name}"]`);
}

function allDubFields(name) {
  return [...document.querySelectorAll(`[data-dub-field="${name}"]`)];
}

const PHASE_TEXT = {
  queued: "排队中",
  paused: "已暂停",
  preparing: "准备中",
  extracting: "提取中",
  wiping: "去水印",
  uploading: "上传中",
  creating: "创建中",
  polling: "处理中",
  downloading: "下载中",
  transcribing: "识别中",
  translating: "翻译中",
  dubbing: "配音中",
  rendering: "合成中",
  awaiting_edit: "待编辑字幕",
  succeed: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

const DEFAULT_REGION = { x: 0.12, y: 0.72, w: 0.76, h: 0.16 };

/* ---------- C2 · 全局状态 / DOM 工具 / 通知 ---------- */
const state = {
  view: "desk",
  data: null,
  filter: "all",
  files: [],
  clips: new Map(),
  activeIndex: 0,
  sourceTab: "file",
  subtitleY: 0.2,
  defaultMode: "sel_area",
  defaultRegion: { ...DEFAULT_REGION },
  previewUrl: null,
  previewKey: "",
  goodlineNoticeId: "",
  dubMode: "auto",
  editorJobId: "",
  readyItems: [],
  maker: { products: [], film: null, settings: {}, productId: "", stats: {} },
  makerFiles: [],
  makerPreviewUrls: [],
  mixer: {
    modules: [
      { id: "hook", name: "钩子" },
      { id: "pain", name: "痛点" },
      { id: "solve", name: "方案" },
      { id: "proof", name: "实证" },
      { id: "benefit", name: "利益" },
      { id: "cta", name: "行动" },
    ],
    groups: {},
    skipped: 0,
    ffmpeg: true,
    prefs: { material_dir: "", output_dir: "", count: 5 },
    job: {},
    selected: new Set(),
  },
  aiMixer: {
    modules: [],
    groups: {},
    skipped: 0,
    ffmpeg: true,
    dashscope: false,
    prefs: { material_dir: "", output_dir: "", count: 5, asr_model: "qwen-audio-3.0-asr-flash-filetrans", plan_model: "qwen-plus" },
    job: {},
    jobs: [],
    selected: new Set(),
  },
  doctor: {
    has_key: false,
    has_tikhub: false,
    ffmpeg: true,
    jobs: [],
    job: {},
    localPath: "",
    localName: "",
    settings: {},
    forceIntake: false,
  },
  clone: {
    ffmpeg: true,
    jobs: [],
    job: {},
    settings: {},
    prompt: {},
    localPath: "",
    localName: "",
    localFile: null,
    forceIntake: false,
    productFiles: [],
    characterFiles: [],
    extracted: [],
    extractedId: "",
  },
  canvas: {
    boards: [],
    board: null,
    boardId: "",
    images: [],
    videos: [],
    settings: {},
    stats: {},
    selectedId: "",
    imageSize: "1:1",
    imageQuality: "auto",
    imageApi: "images",
    imageCount: 1,
    videoDuration: 10,
    videoSize: "16:9",
    videoCount: 1,
    resultMode: "all",
    layout: "side",
    imageRefs: [],
    videoRefs: [],
    videoClips: [],
    selectedJobs: [],
    prompts: [],
    assets: [],
    categories: [],
  },
};

function activeClip() {
  const file = state.files[state.activeIndex];
  if (!file) return null;
  const key = fileKey(file);
  let cfg = state.clips.get(key);
  if (!cfg) {
    cfg = { mode: state.defaultMode, region: { ...state.defaultRegion }, hasBox: Boolean(state.hasDefaultRegion) };
    state.clips.set(key, cfg);
  }
  return cfg;
}

function clipConfig(file) {
  return state.clips.get(fileKey(file)) || null;
}

const $ = (id) => document.getElementById(id);
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/* 统一格式化：金额千分位、字节、时长。运营余额单位是人民币元。 */
function formatMoney(value) {
  const n = Number(value);
  const safe = Number.isFinite(n) && n > 0 ? n : 0;
  return `¥${safe.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function formatSize(bytes) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n <= 0) return "";
  const mb = n / 1024 / 1024;
  return mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${mb.toFixed(1)} MB`;
}

function formatDuration(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function formatStamp(value) {
  return String(value || "").replace("T", " ").slice(0, 16);
}

/* 秒数短格式：12.5s / 8s。原来 doctorTime 与 cloneTime 是两份同体实现。 */
function formatSec(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value || "");
  return `${n.toFixed(1).replace(/\.0$/, "")}s`;
}

const FOCUS_HOOKS = ["data-cancel", "data-resume", "data-resume-all", "data-edit", "data-dub", "data-preview", "data-download", "data-srt", "data-reveal", "data-studio-reset-library", "data-open", "data-retry", "data-hotkey"];

function focusPath(node) {
  const hook = node?.closest?.(`[${FOCUS_HOOKS.join("],[")}]`);
  if (!hook) return "";
  for (const name of FOCUS_HOOKS) {
    const value = hook.getAttribute(name);
    if (value != null) return `${hook.tagName.toLowerCase()}[${name}="${window.CSS?.escape ? CSS.escape(value) : value}"]`;
  }
  return "";
}

/* 列表整块重绘会丢滚动位置和焦点。签名相同就不碰 DOM，必须重写时把两样还回去。
   签名放 WeakMap，不写进 data-* —— 长列表的 HTML 串挂成属性等于给 DOM 翻倍。 */
const listSignatures = new WeakMap();

function paintList(el, html) {
  if (!el) return false;
  if (listSignatures.get(el) === html) return false;
  const active = document.activeElement;
  const path = el.contains(active) ? focusPath(active) : "";
  const focusCardId = path ? active.closest(".library-card")?.dataset.id : "";
  const returnPath = el.contains(modalReturnFocus) ? focusPath(modalReturnFocus) : "";
  const returnCardId = returnPath ? modalReturnFocus.closest(".library-card")?.dataset.id : "";
  const scrollPositions = [];
  for (let node = el; node; node = node.parentElement) {
    scrollPositions.push([node, node.scrollTop, node.scrollLeft]);
  }
  listSignatures.set(el, html);
  el.innerHTML = html;
  for (const [node, top, left] of scrollPositions) {
    node.scrollTop = top;
    node.scrollLeft = left;
  }
  const restoredTarget = (selector, cardId) => {
    const target = el.querySelector(selector);
    if (target && !target.disabled) return target;
    const card = target?.closest(".library-card") || [...el.querySelectorAll(".library-card")].find((item) => item.dataset.id === cardId);
    return card?.querySelector("button:not(:disabled)");
  };
  if (path) restoredTarget(path, focusCardId)?.focus({ preventScroll: true });
  if (returnPath) modalReturnFocus = restoredTarget(returnPath, returnCardId) || null;
  return true;
}

function visibleControl(node) {
  return Boolean(node?.isConnected && !node.closest(".hidden, [hidden], [inert]") && node.getClientRects().length);
}

function focusPageTitle() {
  const title = $("page-desk")?.querySelector("h1") && isDeskView()
    ? $("page-desk").querySelector("h1") : $("page-title");
  if (!visibleControl(title)) return;
  title.setAttribute("tabindex", "-1");
  title.focus({ preventScroll: true });
}

/* Toast：右上角滑入 + 底部倒计时条，点一下立刻收起（长任务时用户会想手动清屏）。 */
function toast(message, type = "") {
  const box = $("toasts");
  if (!box) return;
  while (box.children.length >= 4) box.firstChild?.remove();
  const el = document.createElement("div");
  el.className = `toast ${type}`.trim();
  el.setAttribute("role", type === "err" ? "alert" : "status");
  el.title = "点击关闭";
  el.textContent = hideUpstream(message);
  const dismiss = () => {
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 220);
  };
  el.addEventListener("click", dismiss);
  box.appendChild(el);
  setTimeout(dismiss, 3600);
}

function reloadUi() {
  const url = new URL(window.location.href);
  url.searchParams.set("_", String(Date.now()));
  window.location.replace(url.pathname + url.search);
}

let confirmWaiter = null;

function finishConfirm(ok) {
  const modal = $("confirm-modal");
  const waiter = confirmWaiter;
  confirmWaiter = null;
  modal?.classList.add("hidden");
  const editorOpen = $("editor-modal") && !$("editor-modal").classList.contains("hidden");
  const videoOpen = $("video-modal") && !$("video-modal").classList.contains("hidden");
  if (!editorOpen && !videoOpen) document.body.classList.remove("modal-open");
  if (waiter) waiter(Boolean(ok));
}

function askConfirm({
  title = "请确认",
  message = "",
  confirmText = "确定",
  cancelText = "取消",
  danger = false,
} = {}) {
  const modal = $("confirm-modal");
  const titleEl = $("confirm-modal-title");
  const bodyEl = $("confirm-modal-body");
  const okBtn = $("confirm-modal-ok");
  const cancelBtn = $("confirm-modal-cancel");
  if (!modal || !okBtn || !cancelBtn) return Promise.resolve(window.confirm(message || title));
  if (confirmWaiter) finishConfirm(false);
  return new Promise((resolve) => {
    confirmWaiter = resolve;
    if (titleEl) titleEl.textContent = title;
    if (bodyEl) {
      bodyEl.textContent = message;
      bodyEl.classList.toggle("hidden", !String(message || "").trim());
    }
    okBtn.textContent = confirmText;
    cancelBtn.textContent = cancelText;
    okBtn.classList.toggle("is-danger", Boolean(danger));
    modal.classList.remove("hidden");
    document.body.classList.add("modal-open");
    (danger ? cancelBtn : okBtn).focus();
  });
}

function hideUpstream(text) {
  return String(text ?? "")
    .replace(/Goodline\s*去字幕/gi, "去水印")
    .replace(/Goodline/gi, "去水印")
    .replace(/上游\s*/g, "");
}

let modalReturnFocus = null;

/* 弹窗打开后焦点要进去、关闭后要回来，否则键盘用户会掉回页面顶部。 */
function focusModalInside(buttonId) {
  modalReturnFocus = document.activeElement;
  setTimeout(() => $(buttonId)?.focus({ preventScroll: true }), 0);
}

function returnModalFocus() {
  const back = modalReturnFocus;
  modalReturnFocus = null;
  if (back && back.isConnected && back.offsetParent) back.focus({ preventScroll: true });
}

function closeVideoModal() {
  const modal = $("video-modal");
  const player = $("video-modal-player");
  if (player) {
    try {
      player.pause();
      player.removeAttribute("src");
      player.load();
    } catch (_) {}
  }
  modal?.classList.add("hidden");
  document.body.classList.remove("modal-open");
  returnModalFocus();
}

function openVideoModal(title, src, assetId) {
  const modal = $("video-modal");
  const player = $("video-modal-player");
  const label = $("video-modal-title");
  if (!modal || !player) return;
  $("preview-player")?.pause();
  if (label) label.textContent = title || "预览";
  player.onerror = null;
  try {
    player.pause();
    player.removeAttribute("src");
    player.load();
  } catch (_) {}
  player.dataset.assetId = assetId || "";
  player.onerror = () => {
    const id = player.dataset.assetId;
    closeVideoModal();
    if (!id) {
      toast("无法预览该视频，请先下载成片后再试", "err");
      return;
    }
    api(`/api/ready-assets/${id}/open`, { method: "POST" })
      .then(() => toast("当前窗口无法播放，已用系统播放器打开"))
      .catch(() => toast("无法预览该视频，请先下载成片后再试", "err"));
  };
  player.src = src;
  modal.classList.remove("hidden");
  document.body.classList.add("modal-open");
  player.play().catch(() => {});
  focusModalInside("video-modal-close");
}

function previewAsset(id) {
  id = String(id || "").trim();
  if (!id) return;
  const task = [...(state.data?.tasks || []), ...(state.readyItems || [])].find((item) => String(item.id || item.task_id) === id);
  if (task?.missing) {
    toast("视频文件缺失，请打开文件夹检查原文件", "err");
    return;
  }
  openVideoModal(task?.name || "预览", task?.preview || `/api/ready-assets/${id}/media`, id);
}

function bindLibraryThumbs(root) {
  if (!root) return;
  if (root._thumbIo) {
    try { root._thumbIo.disconnect(); } catch (_) {}
    root._thumbIo = null;
  }
  const thumbs = [...root.querySelectorAll(".library-thumb[data-preview]:not([data-disabled])")];
  if (!thumbs.length || !window.IntersectionObserver) return;
  let inflight = 0;
  const waiting = [];
  const next = () => {
    inflight = Math.max(0, inflight - 1);
    if (waiting.length) loadOne(waiting.shift());
  };
  const loadOne = (btn) => {
    if (!btn || btn.querySelector("video")) return;
    const id = btn.dataset.preview;
    if (!id) return;
    inflight += 1;
    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.preload = "metadata";
    video.src = `/api/ready-assets/${id}/media`;
    video.addEventListener("loadeddata", () => {
      try { if (video.currentTime < 0.05) video.currentTime = 0.25; } catch (_) {}
      next();
    }, { once: true });
    video.addEventListener("error", () => {
      video.remove();
      next();
    }, { once: true });
    btn.insertBefore(video, btn.firstChild);
  };
  const io = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      io.unobserve(entry.target);
      if (inflight >= 3) waiting.push(entry.target);
      else loadOne(entry.target);
    });
  }, { root: root.closest(".library-scroll") || null, rootMargin: "160px", threshold: 0.01 });
  root._thumbIo = io;
  thumbs.forEach((el) => io.observe(el));
}

async function api(url, options) {
  // Bound read requests so a hung status endpoint cannot stop polling forever.
  // Uploads and native file dialogs retain their existing long-running behavior.
  const isRead = !options?.method || options.method.toUpperCase() === "GET";
  const controller = isRead && !options?.signal ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), 20000) : null;
  try {
    const res = await fetch(url, controller ? { ...options, signal: controller.signal } : options);
    const data = await res.json();
    if (!res.ok) {
      const fallback = res.status === 404
        ? "后台还是旧进程，请退出并重新打开软件。"
        : "请求失败";
      throw new Error(data.error || fallback);
    }
    return data;
  } catch (err) {
    if (controller?.signal.aborted) throw new Error("读取状态超时，请稍后重试");
    if (err instanceof SyntaxError) throw new Error("后台返回的数据格式异常，请稍后重试");
    throw err;
  } finally {
    if (timer !== null) clearTimeout(timer);
  }
}

function fillSelect(id, items, current) {
  const el = $(id);
  el.innerHTML = items.map((item) => `<option value="${esc(item.code)}">${esc(item.name)}</option>`).join("");
  el.value = current;
}

function optionValues() {
  return {
    add_subtitle: true,
    erase_original_subtitle: $("opt-erase-subtitle")?.checked ?? true,
    subtitle_pos_y: state.subtitleY,
    wipe_watermark: false,
  };
}

function toggleWipePanel() {
  const on = Boolean($("opt-erase-subtitle")?.checked);
  $("wipe-mode-panel")?.classList.toggle("hidden", !on);
  $("wipe-follow-panel")?.classList.toggle("hidden", !on);
  updateWipeOverlay();
  updatePipeline();
  requestAnimationFrame(layoutDockScroll);
}

function currentMode() {
  return activeClip()?.mode || state.defaultMode;
}

function setWipeMode(mode) {
  const value = mode === "all_area" ? "all_area" : "sel_area";
  const clip = activeClip();
  if (!clip) state.defaultMode = value;
  if (clip) clip.mode = value;
  document.querySelectorAll("#wipe-mode-tabs button").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.wipe === value);
  });
  $("wipe-region-tools")?.classList.toggle("hidden", value !== "sel_area");
  updateWipeOverlay();
  renderFileList();
  requestAnimationFrame(layoutDockScroll);
}

function syncWipeControls() {
  const cfg = activeClip();
  const mode = cfg?.mode || state.defaultMode;
  document.querySelectorAll("#wipe-mode-tabs button").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.wipe === mode);
  });
  $("wipe-region-tools")?.classList.toggle("hidden", mode !== "sel_area");
  const h = Math.round((cfg?.region?.h ?? state.defaultRegion.h) * 100);
  const slider = $("wipe-h");
  if (slider) slider.value = String(h);
  if ($("wipe-h-label")) $("wipe-h-label").textContent = `${h}%`;
  document.querySelectorAll("#wipe-presets button").forEach((btn) => btn.classList.remove("on"));
  updateWipeOverlay();
}

function clampWipeRegion(region) {
  let x = Number(region?.x);
  let y = Number(region?.y);
  let w = Number(region?.w);
  let h = Number(region?.h);
  if (!Number.isFinite(x)) x = 0.08;
  if (!Number.isFinite(y)) y = 0.78;
  if (!Number.isFinite(w)) w = 0.84;
  if (!Number.isFinite(h)) h = 0.16;
  w = Math.max(0.02, Math.min(1, w));
  h = Math.max(0.02, Math.min(1, h));
  x = Math.max(0, Math.min(1 - w, x));
  y = Math.max(0, Math.min(1 - h, y));
  return { x, y, w, h };
}

let wipeLimitTimer = 0;

/* 用户拖出画面外时被静默纠正，会以为框没跟上鼠标；纠正就要说出来。 */
function flashWipeLimit() {
  const limit = $("wipe-limit");
  if (!limit) return;
  limit.textContent = "框选区域已调整至画面边界";
  limit.classList.remove("hidden");
  clearTimeout(wipeLimitTimer);
  wipeLimitTimer = setTimeout(() => limit.classList.add("hidden"), 2400);
}

function setWipeRegion(region, { markBox = true } = {}) {
  const raw = region || {};
  const value = clampWipeRegion(raw);
  const clamped = ["x", "y", "w", "h"].some(
    (key) => Number.isFinite(Number(raw[key])) && Math.abs(Number(raw[key]) - value[key]) > 0.002,
  );
  if (clamped) flashWipeLimit();
  const clip = activeClip();
  if (clip) {
    clip.region = { ...value };
    if (markBox) clip.hasBox = true;
  } else {
    state.defaultRegion = { ...value };
  }
  return value;
}

function setWipeBand(band) {
  const clip = activeClip();
  const base = clip?.region || state.defaultRegion;
  const h = Math.max(0.08, Math.min(0.45, base.h || 0.16));
  let y = 1 - h;
  if (band === "top") y = 0;
  else if (band === "lower") y = Math.max(0, 0.55);
  else y = Math.max(0, 1 - h);
  setWipeRegion({ x: 0.06, y, w: 0.88, h });
  document.querySelectorAll("#wipe-presets button").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.band === band);
  });
  const slider = $("wipe-h");
  if (slider) slider.value = String(Math.round(h * 100));
  if ($("wipe-h-label")) $("wipe-h-label").textContent = `${Math.round(h * 100)}%`;
  updateWipeOverlay();
  renderFileList();
}

function setWipeHeight(percent) {
  const h = Math.max(0.08, Math.min(0.45, Number(percent) / 100));
  const cur = clampWipeRegion(activeClip()?.region || state.defaultRegion);
  let y = cur.y;
  if (y + h > 1) y = Math.max(0, 1 - h);
  setWipeRegion({ x: cur.x, y, w: cur.w, h });
  if ($("wipe-h-label")) $("wipe-h-label").textContent = `${Math.round(h * 100)}%`;
  updateWipeOverlay();
}

function updateWipeOverlay() {
  const overlay = $("wipe-overlay");
  const band = $("wipe-band");
  if (!overlay || !band) return;
  const clip = activeClip();
  const mode = clip?.mode || state.defaultMode;
  const hasBox = Boolean(clip?.hasBox);
  const show = Boolean($("opt-erase-subtitle")?.checked) && mode === "sel_area" && Boolean(clip);
  overlay.classList.toggle("hidden", !show);
  overlay.classList.toggle("has-box", show && hasBox);
  band.classList.toggle("hidden", !hasBox);
  if (!show || !hasBox) return;
  const region = clampWipeRegion(clip.region);
  band.style.left = `${region.x * 100}%`;
  band.style.width = `${region.w * 100}%`;
  band.style.top = `${region.y * 100}%`;
  band.style.height = `${region.h * 100}%`;
  clip.region = region;
}

function setSourceTab() {
  state.sourceTab = "file";
  $("file-stage")?.classList.remove("hidden");
  if (state.files.length) {
    $("preview-player")?.play().catch(() => {});
  }
  updatePipeline();
}

function readyBuckets(items = state.readyItems) {
  const rows = items || [];
  const wiping = rows.filter((item) => {
    const status = String(item.status || "ready");
    return (item.virtual || status === "wiping") && status !== "failed";
  });
  const failed = rows.filter((item) => String(item.status || "") === "failed");
  const paused = rows.filter((item) => {
    const status = String(item.status || "ready");
    return status === "paused" || Boolean(item.progress?.paused);
  });
  const editing = rows.filter((item) => {
    const status = String(item.status || "ready");
    return status === "awaiting_edit" || Boolean(item.progress?.awaiting_edit);
  });
  const pending = rows.filter((item) => {
    const status = String(item.status || "ready");
    return status === "ready" && !item.missing && !item.virtual && !item.progress?.awaiting_edit;
  });
  const history = rows.filter((item) => {
    const status = String(item.status || "ready");
    return !item.virtual && status !== "ready" && status !== "wiping" && status !== "failed" && status !== "paused" && status !== "awaiting_edit" && !item.progress?.paused && !item.progress?.awaiting_edit;
  });
  return { wiping, failed, paused, editing, pending, history, rows };
}

function assetLane(item) {
  const raw = String(item?.dub_mode || item?.progress?.dub_mode || "").trim().toLowerCase();
  if (raw === "manual") return "edit";
  if (raw === "auto") return "auto";
  return "any";
}

function rowsForDubView(items, view) {
  const rows = items || [];
  if (view === "dub-edit") return rows.filter((item) => assetLane(item) !== "auto");
  if (view === "dub-auto") return rows.filter((item) => assetLane(item) !== "edit");
  return rows;
}

function dubHintText(view, buckets) {
  const { wiping, failed, paused, editing, pending, history } = buckets;
  if (wiping.length) return `${wiping.length} 条视频正在清理画面`;
  if (editing.length) return view === "dub-edit"
    ? `${editing.length} 条字幕待校对`
    : `${editing.length} 条字幕待校对`;
  if (paused.length) return `${paused.length} 条任务已暂停，可恢复处理`;
  if (failed.length && !pending.length) return `${failed.length} 条任务失败，可重新处理`;
  if (pending.length) {
    return view === "dub-edit"
      ? `将识别 ${pending.length} 条视频，完成后可校对字幕`
      : `将为 ${pending.length} 条视频配音`;
  }
  if (history.length) return `本批已处理 ${history.length} 条`;
  return view === "dub-edit" ? "识别完成后可校对字幕" : "提交所选素材进行配音";
}

function clipReadyForWipe(file) {
  const cfg = state.clips.get(fileKey(file));
  if (!cfg) return false;
  return cfg.mode === "all_area" || Boolean(cfg.hasBox);
}

function setButtonBusy(el, on, busyText = "提交中…") {
  if (!el) return;
  if (on) {
    if (!el.dataset.label) el.dataset.label = el.textContent;
    el.dataset.busy = "1";
    el.disabled = true;
    el.textContent = busyText;
  } else {
    delete el.dataset.busy;
    const label = el.dataset.label;
    delete el.dataset.label;
    el.disabled = false;
    if (label) el.textContent = label;
  }
}

function renderJobChip(queue = state.data?.queue) {
  const chip = $("job-chip");
  if (!chip) return;
  const jobs = queue?.jobs || [];
  const busy = (queue?.active || 0) + (queue?.queued || 0);
  const paused = jobs.filter((item) => item.phase === "paused").length;
  const editing = jobs.filter((item) => item.phase === "awaiting_edit").length;
  const failedJobs = Math.max(Number(queue?.failed) || 0, jobs.filter((item) => item.phase === "failed").length);
  const failedAssets = (state.data?.ready_assets || []).filter((item) => String(item.status || "") === "failed");
  const failed = Math.max(failedJobs, failedAssets.length);
  if (!busy && !paused && !editing && !failed) {
    chip.classList.add("hidden");
    return;
  }
  chip.classList.remove("hidden");
  if (editing && !busy) {
    chip.dataset.view = "dub-edit";
    chip.textContent = `${editing} 条待核对字幕`;
  } else if (paused && !busy) {
    chip.dataset.view = "dub-auto";
    chip.textContent = `${paused} 条已暂停`;
  } else if (failed && !busy) {
    chip.dataset.view = failedJobs ? "tasks" : (failedAssets.some((item) => assetLane(item) !== "edit") ? "dub-auto" : "dub-edit");
    chip.textContent = `${failed} 条需处理`;
  } else {
    chip.dataset.view = "tasks";
    chip.textContent = `${busy || jobs.length} 条处理中${failed ? ` · ${failed} 条失败` : ""}`;
  }
}

function renderHomeFlow() {
  const dubbed = (state.data?.tasks || []).length;
  const { pending, wiping, editing, history } = readyBuckets();
  const hasPool = pending.length + wiping.length + editing.length + history.length > 0;
  const extracted = Number($("extract-count")?.textContent || 0) > 0;
  document.querySelectorAll("[data-flow]").forEach((el) => {
    const key = el.dataset.flow;
    const done = key === "extract" ? extracted || hasPool || dubbed
      : key === "wipe" ? hasPool || dubbed
      : Boolean(dubbed);
    el.classList.toggle("is-done", done);
    el.classList.remove("is-now");
  });
}

function wipeFollowMode() {
  if ($("opt-edit-after-wipe")?.checked) return "edit";
  if ($("opt-auto-dub-after-wipe")?.checked) return "auto";
  return "none";
}

function onWipeFollowChange(which) {
  const autoEl = $("opt-auto-dub-after-wipe");
  const editEl = $("opt-edit-after-wipe");
  const mode = ["none", "auto", "edit"].includes(which) ? which : "auto";
  if (autoEl) autoEl.checked = mode === "auto";
  if (editEl) editEl.checked = mode === "edit";
  document.querySelectorAll("#wipe-follow-tabs [data-follow]").forEach((button) => {
    const on = button.dataset.follow === mode;
    button.classList.toggle("on", on);
    button.setAttribute("aria-pressed", String(on));
  });
  const hint = $("wipe-follow-hint");
  if (hint) hint.textContent = mode === "edit"
    ? "完成后进入字幕编辑，核对后再配音。"
    : mode === "auto"
      ? "完成后自动进入配音，按实际处理扣费。"
      : "仅完成去水印；稍后可在配音页继续。";
  syncPrimaryActions();
}

function syncPrimaryActions() {
  const n = state.files.length;
  const eraseOn = Boolean($("opt-erase-subtitle")?.checked);
  const follow = wipeFollowMode();
  const boxed = n > 0 && state.files.every(clipReadyForWipe);
  const wipe = $("wipe-btn");
  if (wipe && !wipe.dataset.busy) {
    if (!n) {
      wipe.disabled = true;
      wipe.textContent = "清理画面";
      wipe.title = "导入视频后可清理画面";
    } else if (!eraseOn) {
      wipe.disabled = false;
      wipe.textContent = n === 1 ? "直接配音" : `直接配音 · ${n} 条`;
      wipe.title = "保留原始画面，并添加为配音素材";
    } else {
      wipe.disabled = false;
      wipe.textContent = "清理画面";
      if (follow === "edit") {
        wipe.title = "画面清理完成后，校对字幕并配音";
      } else if (follow === "auto") {
        wipe.title = "画面清理完成后自动配音，按实际处理计费";
      } else {
        wipe.title = "仅清理画面，完成后可配音或校对字幕";
      }
    }
  }
  const hint = $("submit-hint");
  if (hint) {
    if (!n) hint.textContent = "成片保存至本机";
    else if (!eraseOn) hint.textContent = "保留原始画面，直接进入配音";
    else if (!boxed && currentMode() === "sel_area") hint.textContent = "未框选的视频将按全画面清理";
    else if (follow === "edit") hint.textContent = "完成后进入字幕校对";
    else if (follow === "auto") hint.textContent = "完成后自动配音";
    else hint.textContent = "成片保存至本机";
  }
  const next = $("next-clip-btn");
  if (next) next.disabled = n < 2 || state.activeIndex >= n - 1;

  const autoBuckets = readyBuckets(rowsForDubView(state.readyItems, "dub-auto"));
  const editBuckets = readyBuckets(rowsForDubView(state.readyItems, "dub-edit"));
  const autoBtn = $("dub-all-btn");
  if (autoBtn && !autoBtn.dataset.busy) {
    autoBtn.disabled = autoBuckets.pending.length === 0;
    autoBtn.textContent = "开始配音";
    autoBtn.title = autoBuckets.pending.length
      ? "仅处理尚未配音的素材"
      : "没有待配音素材";
  }
  const editBtn = $("dub-edit-all-btn");
  if (editBtn && !editBtn.dataset.busy) {
    editBtn.disabled = editBuckets.pending.length === 0;
    editBtn.textContent = "开始识别";
    editBtn.title = editBuckets.pending.length
      ? "仅识别尚未处理的素材，完成后可校对字幕"
      : "没有待识别素材";
  }
  const reall = $("dub-reall-btn");
  if (reall && !reall.dataset.busy) {
    reall.classList.toggle("hidden", autoBuckets.history.length === 0);
    reall.disabled = autoBuckets.history.length === 0;
  }

  const top = $("top-create");
  if (top) {
    const hide = isDeskView() || isMakerView() || isMixerView() || isDoctorView() || isCanvasView() || state.view === "settings";
    top.classList.toggle("hidden", hide);
    if (!hide) {
      if (state.view === "tasks") {
        top.dataset.act = "folder";
        top.className = "btn ink";
        top.textContent = "打开成片文件夹";
        top.title = "用系统文件管理器打开成品目录";
      } else if (isDubView(state.view)) {
        top.dataset.act = "dub";
        top.className = "btn outline";
        top.textContent = "导入视频";
        top.title = "上传本地视频，跳过去水印直接配音";
      } else if (state.view === "wipe") {
        top.dataset.act = "wipe-add";
        top.className = "btn outline";
        top.textContent = "导入视频";
        top.title = "导入本地视频，开始去水印";
      } else if (state.view === "extract") {
        top.dataset.act = "wipe-add";
        top.className = "btn outline";
        top.textContent = "导入视频";
        top.title = "导入本机视频并清理画面";
      } else if (state.view === "home") {
        top.dataset.act = "wipe";
        top.className = "btn ink";
        top.textContent = "新建译制任务";
        top.title = "导入本地视频，开始去水印";
      } else {
        top.dataset.act = "wipe";
        top.className = "btn ink";
        top.textContent = "导入视频";
        top.title = "导入本地视频，开始去水印";
      }
    }
  }
  renderHomeFlow();
}

function updatePipeline() {
  const hasSource = state.files.length > 0;
  const boxed = hasSource && state.files.every(clipReadyForWipe);
  document.querySelectorAll("#pipeline .pipe").forEach((pipe) => {
    const step = Number(pipe.dataset.step);
    pipe.classList.toggle("done", (step === 1 && hasSource) || (step === 2 && boxed));
    pipe.classList.toggle("on",
      (step === 1 && !hasSource) ||
      (step === 2 && hasSource && !boxed) ||
      (step === 3 && hasSource && boxed));
  });
  const count = $("file-count");
  if (count) {
    count.textContent = hasSource
      ? `${state.files.length} 条 · 当前第 ${state.activeIndex + 1} 条`
      : "尚未添加视频";
  }
  $("next-clip-btn")?.closest(".next-row")?.classList.toggle("hidden", state.files.length < 2);
  $("apply-all-btn")?.classList.toggle("hidden", state.files.length < 2);
  $("clear-files-btn")?.classList.toggle("hidden", !state.files.length);
  syncPrimaryActions();
}

function layoutPreviewFrame() {
  const stage = $("dropzone");
  const frame = $("preview-frame");
  if (!stage || !frame || state.view !== "wipe") return;
  const pad = 16;
  const sw = Math.max(80, stage.clientWidth - pad);
  const sh = Math.max(80, stage.clientHeight - pad);
  const player = $("preview-player");
  let vw = Number(player?.videoWidth) || 0;
  let vh = Number(player?.videoHeight) || 0;
  if (vw < 2 || vh < 2) {
    const landscape = frame.classList.contains("landscape");
    vw = landscape ? 16 : 9;
    vh = landscape ? 9 : 16;
  }
  const scale = Math.min(sw / vw, sh / vh);
  frame.style.width = `${Math.max(1, Math.floor(vw * scale))}px`;
  frame.style.height = `${Math.max(1, Math.floor(vh * scale))}px`;
  frame.style.maxWidth = "none";
  frame.style.maxHeight = "none";
  frame.style.aspectRatio = "auto";
}

function applyPreviewRatio(width, height) {
  const frame = $("preview-frame");
  if (!frame) return;
  const w = width || 9;
  const h = height || 16;
  const landscape = w > h;
  frame.classList.toggle("landscape", landscape);
  $("dropzone")?.classList.toggle("landscape", landscape);
  layoutPreviewFrame();
}

function revokePreview() {
  if (state.previewUrl) {
    URL.revokeObjectURL(state.previewUrl);
    state.previewUrl = null;
  }
}

function updatePreview() {
  const player = $("preview-player");
  const empty = $("preview-empty");
  const stage = $("dropzone");
  if (!player || !empty || !stage) return;
  if (state.activeIndex >= state.files.length) state.activeIndex = Math.max(0, state.files.length - 1);
  const file = state.files[state.activeIndex];
  const key = file ? fileKey(file) : "";
  $("player-bar")?.classList.toggle("hidden", !file);
  empty.classList.toggle("hidden", !!file);
  player.classList.toggle("hidden", !file);
  stage.classList.toggle("has-video", !!file);
  if (state.previewKey === key) {
    layoutPreviewFrame();
    updateWipeOverlay();
    return;
  }
  state.previewKey = key;
  revokePreview();
  if (!file) {
    player.removeAttribute("src");
    player.load();
    applyPreviewRatio(9, 16);
    updateWipeOverlay();
    return;
  }
  if (file.localPath) {
    player.src = file.previewUrl || `/api/extract/media/${file.extractId}`;
    player.onloadedmetadata = () => {
      applyPreviewRatio(player.videoWidth || 9, player.videoHeight || 16);
      updateWipeOverlay();
    };
    player.onloadeddata = () => {
      player.play().catch(() => {});
      updateWipeOverlay();
    };
    player.play().catch(() => {});
    updateWipeOverlay();
    return;
  }
  state.previewUrl = URL.createObjectURL(file);
  player.src = state.previewUrl;
  player.onloadedmetadata = () => {
    applyPreviewRatio(player.videoWidth || 9, player.videoHeight || 16);
    updateWipeOverlay();
  };
  player.onloadeddata = () => {
    player.play().catch(() => {});
    updateWipeOverlay();
  };
  player.play().catch(() => {});
  updateWipeOverlay();
}

function setSubtitleY(y) {
  const value = Math.max(0, Math.min(0.9, Number(y) || 0));
  state.subtitleY = value;
  const pct = Math.round(value * 100);
  // 配音页显示
  allDubFields("subtitle-y-label").forEach((el) => { el.textContent = `${pct}%`; });
  // 设置页显示与小屏实时移动
  if ($("settings-subtitle-y-label")) $("settings-subtitle-y-label").textContent = `${pct}%`;
  if ($("settings-subtitle-bar")) $("settings-subtitle-bar").style.bottom = `${value * 100}%`;
}

function applySettings(defaults) {
  $("opt-erase-subtitle") && ($("opt-erase-subtitle").checked = defaults.erase_original_subtitle ?? true);
  setSubtitleY(defaults.subtitle_pos_y ?? 0.2);
  if (defaults.wipe_mode === "sel_area" || defaults.wipe_mode === "all_area") {
    state.defaultMode = defaults.wipe_mode;
  }
  if (defaults.wipe_region && typeof defaults.wipe_region === "object") {
    state.defaultRegion = clampWipeRegion(defaults.wipe_region);
    state.hasDefaultRegion = true;
  }
  setWipeMode(state.defaultMode);
  toggleWipePanel();
  applyDubSettings(defaults);
}

function applyDubSettings(defaults) {
  const lang = defaults.dub_target_lang || "vi";
  const gender = defaults.local_dub_voice_gender || "auto";
  const voice = defaults.azure_voice || defaults.azure_voice_pack || "auto";
  const addSub = defaults.dub_add_subtitle ?? true;
  allDubFields("target-lang").forEach((el) => { if (lang) el.value = lang; });
  allDubFields("voice-gender").forEach((el) => { el.value = gender; });
  allDubFields("azure-voice").forEach((el) => { el.value = voice; });
  allDubFields("add-subtitle").forEach((el) => { el.checked = addSub; });
  state.dubMode = state.view === "dub-edit" ? "manual" : "auto";
}

function fillAzureVoices(voices, selected) {
  const list = voices && voices.length ? voices : [{ id: "auto", name: "自动选择（每条视频不同）" }];
  allDubFields("azure-voice").forEach((el) => {
    const cur = selected || el.value || "auto";
    el.innerHTML = list.map((v) => `<option value="${esc(v.id)}">${esc(v.name)}</option>`).join("");
    if ([...el.options].some((o) => o.value === cur)) el.value = cur;
    else el.value = "auto";
  });
}

function dubOptionValues() {
  return {
    source_lang: "zh",
    target_lang: dubField("target-lang")?.value || "vi",
    voice_gender: dubField("voice-gender")?.value || "auto",
    azure_voice: dubField("azure-voice")?.value || "auto",
    add_subtitle: dubField("add-subtitle")?.checked ?? true,
    subtitle_pos_y: state.subtitleY ?? 0.2,
    dub_mode: state.view === "dub-edit" ? "manual" : "auto",
  };
}

async function saveDubSettings(opts = {}) {
  const values = dubOptionValues();
  await api("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      dub_source_lang: values.source_lang,
      dub_target_lang: values.target_lang,
      local_dub_voice_gender: values.voice_gender,
      azure_voice: values.azure_voice,
      dub_add_subtitle: values.add_subtitle,
      subtitle_pos_y: values.subtitle_pos_y,
      dub_mode: values.dub_mode,
    }),
  });
  if (!opts.silent) toast("配音参数已保存");
}

let dubSaveTimer = 0;
function scheduleSaveDub() {
  clearTimeout(dubSaveTimer);
  dubSaveTimer = setTimeout(() => {
    saveDubSettings({ silent: true }).catch(() => {});
  }, 600);
}

function fillWipeProviderSelects(options, choice) {
  const opts = options || [
    { id: "auto", label: "自动" },
    { id: "tencent", label: "腾讯云 201/303" },
    { id: "goodline", label: "去水印" },
  ];
  const selected = choice === "wuhen" || choice === "aliyun" ? "auto" : (choice || "auto");
  ["wipe-provider-select", "settings-wipe-provider"].forEach((id) => {
    const el = $(id);
    if (!el) return;
    el.innerHTML = opts.map((item) => `<option value="${esc(item.id)}">${esc(item.label)}</option>`).join("");
    el.value = selected;
  });
}

function setStatusNodes(kind, text, ok) {
  document.querySelectorAll(`[data-status="${kind}"]`).forEach((chip) => {
    chip.textContent = text;
    chip.classList.toggle("on", Boolean(ok));
    chip.classList.toggle("off", !ok);
  });
}

function setNoteNodes(kind, text) {
  document.querySelectorAll(`[data-note="${kind}"]`).forEach((node) => {
    node.textContent = text || "";
    node.classList.toggle("hidden", !text);
  });
}

/* bootstrap 拉取失败时状态芯片不能停在「检测中」，否则用户以为还在跑。 */
function markStatusCheckFailed() {
  window.dispatchEvent(new CustomEvent("studio:connection", { detail: { online: false } }));
  setStatusNodes("wipe", "去水印状态读取失败", false);
  setStatusNodes("dub", "配音状态读取失败", false);
  document.querySelectorAll("[data-ready-loading]").forEach((el) => el.classList.add("hidden"));
  $("task-loading")?.classList.add("hidden");
}

/* 轮询连续失败要在界面上说清楚，不能让进度条静默冻结在最后一个值。 */
let backendOffline = false;

function setBackendOffline(offline) {
  const show = Boolean(offline) && loopFailures >= 1;
  const changed = show !== backendOffline;
  backendOffline = show;
  window.dispatchEvent(new CustomEvent("studio:connection", { detail: { online: !offline } }));
  if (!changed) return;
  const el = $("backend-offline");
  if (el) {
    el.classList.toggle("hidden", !show);
    if (show) el.textContent = "与本机后台断开，正在重试…";
  }
  document.querySelectorAll(".desk-ready").forEach((node) => {
    node.classList.toggle("is-off", show);
    node.textContent = show ? "本机后台未连接" : "本机服务已连接";
  });
}

function renderGoodlineStatus(info) {
  const ok = Boolean(info?.ok || info?.configured);
  setStatusNodes("wipe", ok ? "去水印可用" : "去水印暂不可用", ok);
  const chip = $("goodline-chip");
  if (chip) {
    chip.textContent = ok ? "去水印可用" : "去水印暂不可用";
    chip.classList.toggle("on", ok);
    chip.classList.toggle("off", !ok);
  }
  const unlocked = Boolean(state.data?.operator?.unlocked);
  let note = unlocked
    ? (ok ? `已保存密钥 ${info?.masked || ""}` : hideUpstream(info?.message || "请粘贴去水印授权密钥"))
    : (ok ? "去水印可用" : "去水印暂不可用，请联系服务商");
  if (ok && info?.left_seconds != null && Number.isFinite(Number(info.left_seconds))) {
    note += ` · 去水印剩余额度 ${formatQuotaSeconds(info.left_seconds)}`;
  }
  setNoteNodes("wipe", note);
  const input = $("settings-goodline-key");
  if (input && info?.masked) input.placeholder = info.masked;
}

function renderLocalDubChip(info) {
  const chip = $("local-dub-chip");
  if (!chip) return;
  const ok = Boolean(info?.ready);
  chip.textContent = ok ? "配音可用" : "配音暂不可用";
  chip.classList.toggle("on", ok);
  chip.classList.toggle("off", !ok);
}

function dubMaskedKeys(data) {
  return {
    deepseek: data?.deepseek_key_masked || "",
    dashscope: data?.dashscope_key_masked || "",
    azure: data?.azure_key_masked || "",
    azure_region: data?.azure_speech_region || "",
  };
}

function renderLocalDubStatus(info, masked) {
  const ok = Boolean(info?.ready);
  setStatusNodes("dub", ok ? "配音可用" : "配音暂不可用", ok);
  const keys = typeof masked === "string" ? { deepseek: masked } : (masked || {});
  const unlocked = Boolean(state.data?.operator?.unlocked);
  let note = "";
  if (info) {
    const problems = [];
    if (info.missing?.length) problems.push(`缺少依赖：${info.missing.join("、")}（运行「安装依赖.bat」）`);
    if (!info.ffmpeg) problems.push("未找到 ffmpeg");
    if (!info.has_dashscope_key) problems.push("未填写 DashScope API Key（阿里 ASR）");
    if (!info.has_deepseek_key) problems.push("未填写 DeepSeek API Key（翻译）");
    if (!info.has_azure_key) problems.push("未填写 Azure Speech Key / Region（配音）");
    if (info.has_cos === false) problems.push("未配置腾讯云 COS（阿里 ASR 需要公网音频地址）");
    note = unlocked
      ? (problems.length ? problems.join("；") : "译制服务已就绪")
      : (ok ? "配音可用" : "配音暂不可用，请联系服务商");
  }
  setNoteNodes("dub", note);
  if ($("account-hint") && info) {
    $("account-hint").textContent = ok
      ? "画面清理与配音服务已就绪。"
      : "配音暂不可用，请联系服务商。";
  }
  if ($("settings-deepseek-key") && keys.deepseek) $("settings-deepseek-key").placeholder = keys.deepseek;
  if ($("settings-dashscope-key") && keys.dashscope) $("settings-dashscope-key").placeholder = keys.dashscope;
  if ($("settings-azure-key") && keys.azure) $("settings-azure-key").placeholder = keys.azure;
  if ($("settings-azure-region") && keys.azure_region && !$("settings-azure-region").value) {
    $("settings-azure-region").value = keys.azure_region;
  }
}

async function saveLocalDubSettings() {
  const body = {};
  const dashscope = $("settings-dashscope-key")?.value.trim() || "";
  const deepseek = $("settings-deepseek-key")?.value.trim() || "";
  const azureKey = $("settings-azure-key")?.value.trim() || "";
  const azureRegion = $("settings-azure-region")?.value.trim() || "";
  if (dashscope) body.dashscope_api_key = dashscope;
  if (deepseek) body.deepseek_api_key = deepseek;
  if (azureKey) body.azure_speech_key = azureKey;
  if (azureRegion) body.azure_speech_region = azureRegion;
  if (!Object.keys(body).length) {
    toast("请填写要保存的密钥或 Region", "err");
    return;
  }
  const data = await api("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if ($("settings-dashscope-key")) $("settings-dashscope-key").value = "";
  if ($("settings-deepseek-key")) $("settings-deepseek-key").value = "";
  if ($("settings-azure-key")) $("settings-azure-key").value = "";
  renderLocalDubStatus(data.local_dub, dubMaskedKeys(data));
  toast("配音线路已保存");
  await refresh();
}

function renderCosStatus(data) {
  const ok = Boolean(data?.cos_configured);
  setStatusNodes("cos", ok ? "腾讯云 COS 专线已就绪" : "未配置（将使用备用公开图床）", ok);
  setNoteNodes("cos", ok
    ? `存储桶: ${data.cos_bucket || ""} · 地域: ${data.cos_region || "ap-nanjing"}`
    : "腾讯云擦除和阿里 ASR 都需要 COS，请填写存储桶信息。");
  if ($("settings-cos-bucket") && data?.cos_bucket && !$("settings-cos-bucket").value) {
    $("settings-cos-bucket").value = data.cos_bucket;
  }
  if ($("settings-cos-region") && data?.cos_region && !$("settings-cos-region").value) {
    $("settings-cos-region").value = data.cos_region;
  }
}

async function saveCosSettings() {
  const body = {};
  const id = $("settings-cos-id")?.value.trim() || "";
  const key = $("settings-cos-key")?.value.trim() || "";
  const bucket = $("settings-cos-bucket")?.value.trim() || "";
  const region = $("settings-cos-region")?.value.trim() || "";
  /* 空输入视为「本次不改」：留一个空框就覆盖掉已保存的配置，是原来最容易踩的坑。 */
  if (id) body.cos_secret_id = id;
  if (key) body.cos_secret_key = key;
  if (bucket) {
    if (!/^[a-z0-9-]+-\d{6,12}$/.test(bucket)) throw new Error("存储桶要形如 videowipe-1250000000（带appid数字后缀）");
    body.cos_bucket = bucket;
  }
  if (region) {
    if (!/^[a-z]+(-[a-z0-9]+)+$/.test(region)) throw new Error("地域要形如 ap-nanjing / ap-guangzhou");
    body.cos_region = region;
  }
  if (!Object.keys(body).length) {
    toast("没有要保存的内容，请先填写要改的字段", "err");
    return;
  }
  await api("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if ($("settings-cos-id")) $("settings-cos-id").value = "";
  if ($("settings-cos-key")) $("settings-cos-key").value = "";
  toast("腾讯云 COS 设置已保存");
  await refresh();
}

function formatQuotaSeconds(sec) {
  const n = Math.max(0, Math.round(Number(sec) || 0));
  const h = Math.floor(n / 3600);
  const m = Math.floor((n % 3600) / 60);
  if (h) return `${n} 秒（约 ${h} 小时 ${m} 分）`;
  if (m) return `${n} 秒（约 ${m} 分）`;
  return `${n} 秒`;
}

function renderGoodlineQuota(info) {
  const sec = info?.left_seconds;
  const has = sec != null && sec !== "" && Number.isFinite(Number(sec));
  const text = has ? formatQuotaSeconds(sec) : "";
  ["goodline-quota-line", "goodline-quota-wipe"].forEach((id) => {
    const el = $(id);
    if (!el) return;
    if (!text) {
      el.classList.add("hidden");
      el.textContent = "";
      return;
    }
    el.classList.remove("hidden");
    el.textContent = `去水印剩余额度 ${text}`;
  });
  const noticeId = String(info?.notice_id || "");
  if (info?.batch_notice && text && noticeId && state.goodlineNoticeId !== noticeId) {
    state.goodlineNoticeId = noticeId;
    toast(`本批去水印已结束 · 去水印剩余额度 ${text}`);
  }
}

function updateWipeProviderLine(goodline, provider, ready, choice) {
  const el = $("wipe-provider-line");
  if (!el) return;
  const active = provider || "";
  const prefer = choice === "wuhen" || choice === "aliyun" ? "auto" : (choice || "auto");
  if (!ready) {
    el.innerHTML = "当前擦除通道：<strong>未就绪</strong>（请填写腾讯云 COS 或去水印密钥）";
    return;
  }
  const name = {
    goodline: "去水印",
    tencent: "腾讯云 201/303",
  }[active] || active || "已就绪";
  const mode = prefer === "auto" ? "自动" : "手动指定";
  const preferName = { auto: "自动", goodline: "去水印", tencent: "腾讯云 201/303" }[prefer] || prefer;
  el.innerHTML = `当前擦除通道：<strong>${esc(name)}</strong>（${esc(mode)} · ${esc(preferName)}）`;
}

/* ---------- C3 · 视图切换 / 自适应 dock ---------- */
function currentDubView() {
  return state.view === "dub-edit" ? "dub-edit" : "dub-auto";
}

function renderCompactNav(view, shell) {
  const nav = $("compact-nav");
  if (!nav) return;
  const app = visibleWorkbenchApps().find((item) => item.id === shell);
  const options = shell === "desk"
    ? visibleWorkbenchApps().filter((item) => item.ready).map((item) =>
      `<option value="${esc(item.enter)}">${esc(item.name)}</option>`).join("")
    : (app?.routes || []).filter((item) => viewEnabled(item.view)).map((item) =>
      `<option value="${esc(item.view)}">${esc(app.name)} · ${esc(item.label)}</option>`).join("");
  const editOption = view === "canvas-edit"
    ? `<option value="canvas-edit">画布 · 编辑画布</option>` : "";
  nav.innerHTML = `<option value="desk">${shell === "desk" ? "工作区" : "返回工作区"}</option>${options}${editOption}`;
  nav.value = view;
}

function setView(view, { taskId = "" } = {}) {
  if (view === "dub") view = "dub-auto";
  if (!viewEnabled(view)) view = "desk";
  if (!TITLES[view]) view = "desk";
  const prevView = state.view;
  const previousFocus = document.activeElement;
  if (isDubView(view)) refreshReadyAssets().catch((err) => toast(err.message, "err"));
  state.view = view;
  state.dubMode = view === "dub-edit" ? "manual" : "auto";
  const shell = shellName(view);
  const prevShell = shellName(prevView);
  document.body.dataset.shell = shell;
  document.body.dataset.view = view;
  renderCompactNav(view, shell);
  document.body.dataset.motion = prevView === view
    ? "tab"
    : shell === "desk" && prevShell !== "desk"
      ? "leave"
      : prevShell === "desk" && shell !== "desk"
        ? "enter"
        : "tab";
  if (shell === "canvas") document.body.dataset.canvas = view === "canvas-settings" ? "settings" : "host";
  else document.body.removeAttribute("data-canvas");
  document.title = {
    desk: "棱声",
    maker: "产品短片",
    mixer: "剪辑",
    doctor: "视频分析",
    clone: "视频复刻",
    canvas: "画布",
    yanyi: "译制 · 棱声",
  }[shell];
  if ($("sidebar-version")) {
    const ver = state.data?.product?.version;
    $("sidebar-version").textContent = ver
      ? `${state.data.product?.name || "棱声"} v${ver}`
      : (SHELL_META[shell]?.name || "棱声");
  }
  renderJobChip();
  document.querySelectorAll(".nav-item").forEach((item) => {
    let on = item.dataset.view === view;
    if (view === "canvas-edit" && item.dataset.view === "canvas") on = true;
    item.classList.toggle("active", on);
    if (on) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });
  ["desk", "home", "extract", "wipe", "dub-auto", "dub-edit", "pipeline", "tasks", "settings", "maker-products", "maker-studio", "maker-settings", "mixer", "mixer-ai", "doctor", "doctor-settings", "clone", "clone-settings", "canvas", "canvas-settings"].forEach((name) => {
    const page = $(`page-${name}`);
    if (!page) return;
    const shown = name === "canvas" ? isCanvasHostView(view) : name === view;
    page.classList.toggle("hidden", !shown);
  });
  const [title, sub] = TITLES[view];
  if ($("page-title")) $("page-title").textContent = title;
  if ($("page-sub")) $("page-sub").textContent = sub;
  const meta = SHELL_META[shell] || SHELL_META.yanyi;
  const crumbMod = $("crumb-module");
  if (crumbMod) {
    crumbMod.textContent = meta.name;
    crumbMod.dataset.view = meta.home;
  }
  if ($("crumb-current")) {
    const same = title === meta.name;
    $("crumb-current").textContent = title;
    $("crumb-current").hidden = same;
    const sep = $("crumb-current").previousElementSibling;
    if (sep) sep.hidden = same;
  }
  const brandNote = document.querySelector(".appbar-brand span");
  if (brandNote) brandNote.textContent = shell === "desk" ? "视频制作" : meta.name;
  if (prevView !== view) {
    const main = document.querySelector("main");
    if (main) main.scrollTop = 0;
  }
  if (view === "desk") renderDesk();
  if (view === "pipeline" && typeof window.renderPipelinePage === "function") window.renderPipelinePage();
  if (isMakerView(view)) renderMaker(view);
  if (view === "mixer") renderMixer();
  if (view === "mixer-ai") renderAiMixer();
  if (isDoctorView(view)) {
    if (view === "doctor-settings") {
      loadDoctorBoot().then(() => fillDoctorSettings()).catch((err) => toast(err.message, "err"));
    } else {
      renderDoctor(taskId);
    }
  }
  if (isCloneView(view)) {
    if (view === "clone-settings") {
      loadCloneBoot().then(() => fillCloneSettings()).catch((err) => toast(err.message, "err"));
    } else {
      renderClone(taskId);
    }
  }
  if (isCanvasHostView(view)) renderCanvas();
  else if (view === "canvas-settings") loadCanvasSettings().catch((err) => toast(err.message, "err"));
  else stopCanvasHostPoll();
  if (view === "tasks") {
    renderTasks();
    api("/api/bootstrap").then((boot) => applyBootstrap(boot, false)).catch(() => {});
  }
  syncPrimaryActions();
  const player = $("preview-player");
  if (player) {
    try {
      if (view === "wipe" && state.files.length) player.play().catch(() => {});
      else player.pause();
    } catch (_) {}
  }
  if (view === "extract") refreshExtractItems().catch((err) => toast(err.message, "err"));
  // The dashboard grows with its tool cards; main owns its vertical scrolling.
  // Only workspaces with their own bounded scrolling panes lock main.
  document.querySelector("main")?.classList.toggle("no-scroll", view === "wipe" || isDubView(view) || view === "maker-studio" || view === "mixer" || view === "mixer-ai" || view === "doctor" || view === "clone" || isCanvasHostView(view));
  if (view !== "tasks" && !isDubView(view)) closeVideoModal();
  if (view === "wipe") {
    updatePipeline();
    updatePreview();
    layoutPreviewFrame();
    updateWipeOverlay();
  }
  requestAnimationFrame(layoutDockScroll);
  window.dispatchEvent(new CustomEvent("studio:viewchange", { detail: { view } }));
  if (prevView !== view && previousFocus && previousFocus !== document.body) {
    requestAnimationFrame(() => {
      if (state.view !== view || visibleControl(previousFocus)) return;
      if (document.activeElement === document.body || !visibleControl(document.activeElement)) focusPageTitle();
    });
  }
}

function layoutDockScroll() {
  const narrow = window.matchMedia("(max-width: 1100px)").matches;
  ["page-wipe", "page-dub-auto", "page-dub-edit", "page-maker-studio", "page-mixer", "page-mixer-ai", "page-clone"].forEach((id) => {
    const page = $(id);
    if (!page || page.classList.contains("hidden")) return;
    page.querySelectorAll(".dock-card").forEach((card) => {
      const scroll = card.querySelector(".dock-scroll");
      const submit = card.querySelector(".dock-submit");
      if (!scroll) return;
      if (narrow) {
        ["height", "max-height"].forEach((prop) => card.style.removeProperty(prop));
        ["height", "max-height", "min-height", "overflow-y"].forEach((prop) => scroll.style.removeProperty(prop));
        return;
      }
      const top = Math.round(card.getBoundingClientRect().top);
      const available = Math.max(240, window.innerHeight - top - 12);
      card.style.setProperty("height", `${available}px`, "important");
      card.style.setProperty("max-height", `${available}px`, "important");
      const submitH = submit ? submit.offsetHeight : 0;
      const scrollH = Math.max(96, available - submitH);
      scroll.style.setProperty("height", `${scrollH}px`, "important");
      scroll.style.setProperty("max-height", `${scrollH}px`, "important");
      scroll.style.setProperty("min-height", "0", "important");
      scroll.style.setProperty("overflow-y", "auto", "important");
    });
  });
}

/* ---------- C4 · 工作台 / 成片 / 队列 ---------- */
function libraryMeta(task) {
  const when = formatStamp(task.created_at);
  const sizeMb = formatSize(task.size);
  return [task.source_lang_text || "中文", "→", task.target_lang_text || task.target_lang || "", task.cost_text, when, sizeMb]
    .filter(Boolean)
    .join(" · ")
    .replace("· → ·", "→");
}

function taskCard(task, compact = false) {
  const id = task.id || task.task_id || "";
  const src = task.preview || (id ? `/api/ready-assets/${id}/media` : "");
  const missing = Boolean(task.missing);
  const available = Boolean(id && src && !missing);
  const unavailable = missing ? "视频文件缺失，请打开文件夹检查" : "没有可用的视频文件";
  const actions = `<div class="library-actions">
        <button type="button" class="btn ink sm" data-preview="${esc(id)}" ${available ? "" : "disabled"} title="${available ? "预览成片" : unavailable}">预览</button>
        <button type="button" class="btn outline sm" data-download="${esc(id)}" ${available ? "" : "disabled"} title="${available ? "下载成片到电脑" : unavailable}">下载</button>
        ${task.has_srt && id ? `<button type="button" class="btn outline sm" data-srt="${esc(id)}" title="下载外挂字幕">字幕</button>` : ""}
        ${!compact || missing ? `<button type="button" class="text-btn" data-reveal="${esc(id)}" ${id ? "" : "disabled"} title="在文件管理器中定位">文件夹</button>` : ""}
      </div>`;
  return `<article class="library-card ${compact ? "is-compact" : ""}" data-id="${esc(id)}" ${available ? `data-preview="${esc(id)}"` : ""}>
    <div class="library-thumb" data-preview="${esc(id)}" ${available ? "" : "data-disabled=\"1\""} aria-hidden="true">
      <span class="library-poster"></span>
      <span class="library-play">${available ? "预览" : missing ? "文件缺失" : "暂无视频"}</span>
    </div>
    <div class="library-body">
      <h4 title="${esc(task.name || "未命名成片")}">${esc(task.name || "未命名成片")}</h4>
      <p>${esc(libraryMeta(task))}</p>
      ${missing ? '<p class="hint">视频文件缺失，打开文件夹检查原文件</p>' : ""}
      ${actions}
    </div>
  </article>`;
}

function emptyState(text, action = "", cta = "添加产品视频", view = "wipe", attrs = "") {
  const icon = `<div class="empty-ico" aria-hidden="true"><svg viewBox="0 0 24 24"><rect x="2.5" y="5" width="19" height="14" rx="2"/><path d="M8 5v14M16 5v14M2.5 9.5h19M2.5 14.5h19"/></svg></div>`;
  const button = cta
    ? `<button type="button" class="btn ink sm empty-cta" ${view ? `data-view="${esc(view)}" ` : ""}${attrs}>${esc(cta)}</button>`
    : "";
  return `<div class="empty">${icon}<h3>${esc(text)}</h3><p>${esc(action)}</p>${button}</div>`;
}

const DESK_ICONS = {
  yanyi: `<svg viewBox="0 0 32 32" aria-hidden="true"><rect x="3" y="4" width="26" height="19" rx="3"/><path d="m13 8 6 4-6 4Z" fill="currentColor" stroke="none"/><path d="M8 19h7m3 0h6M10 28h12"/></svg>`,
  clone: `<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M21 7V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h2"/><rect x="10" y="10" width="19" height="19" rx="3"/><path d="m17 15 7 4.5-7 4.5Z" fill="currentColor" stroke="none"/></svg>`,
  maker: `<svg viewBox="0 0 32 32" aria-hidden="true"><rect x="3" y="4" width="26" height="24" rx="3"/><path d="M3 11h26M11 4v7M21 4v7m-7 5 7 4-7 4Z"/><path d="M4 5h6v5H4zM12 5h8v5h-8z" fill="currentColor" fill-opacity=".12" stroke="none"/></svg>`,
  mixer: `<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M3 7h26M3 25h26M17 3v26"/><rect x="4" y="11" width="10" height="5" rx="1.5"/><rect x="20" y="11" width="8" height="5" rx="1.5"/><rect x="8" y="19" width="17" height="4" rx="1.5" fill="currentColor" fill-opacity=".12"/></svg>`,
  doctor: `<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M4 4v23h24M9 19l6-7 5 3 7-9"/><path d="M22 6h5v5M10 26v-3m7 3v-5m7 5v-9"/></svg>`,
  canvas: `<svg viewBox="0 0 32 32" aria-hidden="true"><rect x="3" y="4" width="9" height="8" rx="2"/><rect x="20" y="20" width="9" height="8" rx="2"/><path d="M12 8h8a4 4 0 0 1 4 4v8M7 12v8a4 4 0 0 0 4 4h9"/><circle cx="24" cy="8" r="2" fill="currentColor" stroke="none"/></svg>`,
};

function yanyiDeskStatus() {
  const queue = state.data?.queue || {};
  const busy = (queue.active || 0) + (queue.queued || 0);
  const films = Number(state.data?.stats?.succeed || 0);
  if (busy) return ["busy", `${busy} 条正在处理`];
  if (films) return ["live", `${films} 条成片可下载`];
  return ["", ""];
}

function makerDeskStatus() {
  const stats = state.maker?.stats || {};
  if (stats.done) return ["live", `${stats.done} 条成片`];
  if (stats.products) return ["live", `${stats.products} 个产品`];
  return ["", ""];
}

function mixerDeskStatus() {
  const job = state.mixer?.job;
  if (job?.running) return ["busy", job.message || "正在拼接"];
  const n = mixerAllClips().length;
  const segs = (state.mixer?.modules || []).length;
  if (n) return ["live", `${segs} 段 · ${n} 个片段`];
  if (segs) return ["", `${segs} 段，可增减`];
  return ["", ""];
}

function doctorDeskStatus() {
  const job = state.doctor?.job;
  if (job?.running) return ["busy", job.message || "正在分析"];
  const n = (state.doctor?.jobs || []).length;
  if (n) return ["live", `已分析 ${n} 条`];
  return ["", ""];
}

function canvasDeskStatus() {
  return ["", ""];
}

function deskStatusOf(app) {
  if (app.id === "yanyi") return yanyiDeskStatus();
  if (app.id === "maker") return makerDeskStatus();
  if (app.id === "mixer") return mixerDeskStatus();
  if (app.id === "doctor") return doctorDeskStatus();
  if (app.id === "clone") return cloneDeskStatus();
  if (app.id === "canvas") return canvasDeskStatus();
  return ["", "未开放"];
}

function cloneDeskStatus() {
  const job = state.clone?.job;
  if (job?.running) return ["busy", job.message || "正在复刻"];
  if (job?.status === "review") return ["live", "待审核分段"];
  if (job?.status === "ready") return ["live", "待上传产品图"];
  if (job?.status === "done") return ["live", "有成片可预览"];
  const n = (state.clone?.jobs || []).length;
  if (n) return ["live", `${n} 条任务`];
  return ["", ""];
}

function renderDesk() {
  const box = $("desk-apps");
  if (box) {
    paintList(box, visibleWorkbenchApps().map((app, index) => {
      const ready = Boolean(app.ready);
      const [kind, status] = deskStatusOf(app);
      const attrs = ready ? `data-view="${esc(app.enter || "home")}"` : `data-soon="1"`;
      const classes = [
        "desk-app",
        ready ? "is-ready" : "is-soon",
        kind === "busy" ? "is-busy" : "",
        kind === "live" ? "is-live" : "",
      ].filter(Boolean).join(" ");
      const label = status ? `${app.name}，${status}` : app.name;
      const cta = ready ? "打开" : "未开放";
      const metaKind = kind === "busy" ? "busy" : kind === "live" ? "live" : "idle";
      const metaText = status || (app.id === "mixer" ? "本地剪辑" : app.id === "yanyi" ? "多语言" : "视频制作");
      const hotkey = String(index + 1);
      return `<article class="${classes}" data-app="${esc(app.id)}">
        <button type="button" class="desk-app-open" data-hotkey="${hotkey}" ${attrs} aria-keyshortcuts="${hotkey}" aria-label="${esc(label)}，快捷键 ${hotkey}">
          <span class="desk-app-top">
            <span class="desk-app-ico" aria-hidden="true">${DESK_ICONS[app.id] || ""}</span>
            <span class="desk-app-meta is-${metaKind}"><i class="dot" aria-hidden="true"></i>${esc(metaText)}</span>
          </span>
          <strong>${esc(app.name)}</strong>
          <p>${esc(app.desc || "")}</p>
          <span class="desk-app-cta"><span>${esc(cta)}</span><kbd>${hotkey}</kbd><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h13m0 0-5-5m5 5-5 5"/></svg></span>
        </button>
      </article>`;
    }).join(""));
  }
  window.dispatchEvent(new CustomEvent("studio:datachange", { detail: { data: state.data } }));
}

function typingTarget(el) {
  if (!el || el === document.body) return false;
  const tag = el.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  return Boolean(el.isContentEditable);
}

function returnToDesk() {
  const shell = document.body.dataset.shell || "desk";
  const app = shell === "desk" ? "" : shell;
  setView("desk");
  requestAnimationFrame(() => {
    const card = app ? document.querySelector(`#desk-apps .desk-app[data-app="${app}"] .desk-app-open`) : null;
    const target = visibleControl(card) ? card : [...document.querySelectorAll("#desk-apps .desk-app-open")].find(visibleControl);
    if (target) target.focus({ preventScroll: true });
    else focusPageTitle();
  });
}

function renderHome() {
  if (!$("page-desk")) return;
  renderHomeFlow();
  refreshExtractItems().then(() => renderHomeFlow()).catch(() => {});
}

function renderTasks() {
  const source = state.data?.tasks || [];
  const query = String($("studio-library-search")?.value || "").trim().toLocaleLowerCase();
  const language = $("studio-library-language")?.value || "";
  const sort = $("studio-library-sort")?.value || "newest";
  const all = source.filter((task) => (!query || [task.name, task.target_lang, task.target_lang_text, task.source_lang, task.source_lang_text].join(" ").toLocaleLowerCase().includes(query)) && (!language || (task.target_lang || task.target_lang_text || "") === language));
  const stamp = (value) => { const n = Number(value); return Number.isFinite(n) && n > 0 ? n * (n < 1e12 ? 1000 : 1) : Date.parse(value) || 0; };
  all.sort((a, b) => sort === "name" ? String(a.name || "").localeCompare(String(b.name || ""), "zh-CN") : sort === "oldest" ? stamp(a.created_at) - stamp(b.created_at) : stamp(b.created_at) - stamp(a.created_at));
  if (state.view === "tasks" && $("page-sub")) {
    $("page-sub").textContent = all.length
      ? `${all.length} 条成片${query || language ? `（共 ${source.length} 条）` : ""}，可预览下载或交给剪辑软件`
      : source.length ? `没有匹配的成片，共 ${source.length} 条` : "暂无成片";
  }
  $("studio-library-clear")?.classList.toggle("hidden", !query && !language);
  if ($("library-count")) {
    $("library-count").textContent = query || language ? `${all.length} / ${source.length}` : String(all.length);
    $("library-count").classList.toggle("hidden", !source.length);
  }
  const list = $("task-list");
  if (!list) return;
  $("task-loading")?.classList.toggle("hidden", Boolean(state.data));
  const scroller = list.closest(".library-scroll");
  const fp = JSON.stringify([query, language, sort, source.length, all.map((task) => [
    task.id, task.task_id, task.name, task.created_at, task.size, task.source_lang, task.source_lang_text,
    task.target_lang, task.target_lang_text, task.cost_text, task.preview, task.missing, task.has_srt,
    task.path, task.video, task.video_path, task.files,
  ])]);
  list.classList.toggle("is-empty", !all.length);
  if (scroller) scroller.classList.toggle("is-empty", !all.length);
  if (fp === list.dataset.fp && list.childElementCount) return;
  list.dataset.fp = fp;
  listSignatures.delete(list);
  paintList(list, all.length
    ? all.map((task) => taskCard(task)).join("")
    : source.length ? `<div class="empty"><div class="empty-ico" aria-hidden="true"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20.5 20.5-4.2-4.2"/></svg></div><h3>没有找到匹配的成片</h3><p>更换文件名或语言筛选</p><button type="button" class="btn outline empty-cta" data-studio-reset-library>清除筛选</button></div>` : emptyState("暂无成片", "上传视频并完成配音后，成片将显示在此处", "自动配音", "dub-auto"));
  if (all.length) bindLibraryThumbs(list);
}

function renderQueue(queue) {
  const dock = $("dock");
  if (!dock) {
    renderJobChip(queue);
    return;
  }
  if (!queue || !queue.total) {
    dock.classList.add("hidden");
    paintList(dock, "");
    renderJobChip(queue);
    syncPrimaryActions();
    return;
  }
  const pausedJobs = (queue.jobs || []).filter((item) => item.phase === "paused");
  const editJobs = (queue.jobs || []).filter((item) => item.phase === "awaiting_edit");
  const failedJobs = (queue.jobs || []).filter((item) => item.phase === "failed");
  dock.classList.toggle("has-error", failedJobs.length > 0 || (queue.failed || 0) > 0);
  const busy = (queue.active || 0) + (queue.queued || 0);
  if (!busy && !pausedJobs.length && !editJobs.length && !failedJobs.length && !(queue.failed || 0)) {
    dock.classList.add("hidden");
    paintList(dock, "");
    renderJobChip(queue);
    syncPrimaryActions();
    return;
  }
  dock.classList.remove("hidden");
  const jobs = queue.jobs || [];
  const done = (queue.succeed || 0) + (queue.failed || 0);
  const percent = queue.total ? Math.round((done / queue.total) * 100) : 0;
  const priority = { failed: 0, awaiting_edit: 1, paused: 2, succeed: 4, cancelled: 4 };
  const rows = [...jobs].sort((a, b) => (priority[a.phase] ?? 3) - (priority[b.phase] ?? 3)).slice(0, 6).map((item) => {
    const name = item.task_name || item.label || item.task_id || "任务";
    const failed = item.phase === "failed";
    const paused = item.phase === "paused";
    const editing = item.phase === "awaiting_edit";
    const status = failed
      ? "失败"
      : paused
        ? `已暂停 · ${item.percent || 0}%`
        : editing
          ? "待编辑字幕"
          : `${PHASE_TEXT[item.phase] || item.phase} · ${item.percent || 0}%`;
    const err = failed ? (item.error || item.message || "") : (paused || editing) ? (item.message || "") : "";
    const canCancel = ["queued", "paused", "awaiting_edit", "preparing", "extracting", "wiping", "transcribing", "translating", "dubbing", "rendering", "downloading"].includes(item.phase);
    const resumeBtn = paused
      ? ` <button type="button" class="text-btn" data-resume="${esc(item.id)}">恢复</button>`
      : editing
        ? ` <button type="button" class="text-btn" data-edit="${esc(item.id)}">编辑字幕</button>`
        : "";
    const retryBtn = failed ? ` <button type="button" class="text-btn" data-retry-job="${esc(item.id)}">重试</button>` : "";
    const cancelBtn = canCancel ? ` <button type="button" class="text-btn" data-cancel="${esc(item.id)}">取消</button>` : "";
    const rowBar = failed || paused || editing
      ? ""
      : `<i class="queue-row-bar" aria-hidden="true"><span style="width:${Math.max(2, Number(item.percent) || 0)}%"></span></i>`;
    return `<div class="queue-row"><div class="queue-row-main"><b>${esc(name)}</b>${err ? `<p class="queue-err">${esc(err)}</p>` : ""}${rowBar}</div><span class="${failed ? "err" : ""}">${esc(status)}${resumeBtn}${retryBtn}${cancelBtn}</span></div>`;
  }).join("");
  const hasAsset = jobs.some((item) => item.ready_asset_id);
  const pausedCount = queue.paused || pausedJobs.length;
  paintList(dock, `<div class="dock-top">
      <strong>处理队列</strong>
      <span class="dock-meta">进行中 ${queue.active}/${queue.max_concurrent} · 排队 ${queue.queued}${pausedCount ? ` · 已暂停 ${pausedCount}` : ""}${editJobs.length ? ` · 待编辑 ${editJobs.length}` : ""}${queue.failed ? ` · 失败 ${queue.failed}` : ""} · 完成 ${queue.succeed}/${queue.total}${hasAsset ? ` · <button type="button" class="text-btn" data-view="tasks">查看成片</button>` : ""}${pausedCount ? ` · <button type="button" class="text-btn" data-resume-all="1">全部恢复</button>` : ""}</span>
    </div>
    <div class="bar"><span style="width:${percent}%"></span></div>
    <div class="queue-list">${rows}</div>`);
  renderJobChip(queue);
  syncPrimaryActions();
}

/* ---------- C5 · 启动数据 / 设置回填（字段名冻结） ---------- */
function applyBootstrap(data, hydrateSettings = true) {
  state.data = data;
  document.querySelectorAll('[data-view^="canvas"], [data-app="canvas"], [data-studio-route^="canvas"]').forEach((element) => {
    element.hidden = !canvasEnabled();
  });
  if (!viewEnabled(state.view)) setView("desk");
  renderLocalDubChip(data.local_dub);
  if (hydrateSettings) {
    const langs = data.local_dub?.target_langs || [];
    const lang = data.defaults?.dub_target_lang || "vi";
    allDubFields("target-lang").forEach((el) => {
      if (langs.length) {
        el.innerHTML = langs.map((item) => `<option value="${esc(item.code)}">${esc(item.name)}</option>`).join("");
      }
      el.value = lang;
    });
    fillAzureVoices(
      (data.local_dub?.voices_by_lang || {})[lang] || data.local_dub?.voices,
      data.defaults?.azure_voice || data.defaults?.azure_voice_pack,
    );
    applySettings(data.defaults);
    fillWipeProviderSelects(data.wipe_provider_options, data.wipe_provider_choice || data.defaults?.wipe_provider || "auto");
  }
  if (hydrateSettings && $("download-dir")) $("download-dir").value = data.download_dir || "";
  renderGoodlineStatus(data.goodline_wipe);
  updateWipeProviderLine(
    data.goodline_wipe,
    data.wipe_provider,
    data.wipe_ready,
    data.wipe_provider_choice || data.defaults?.wipe_provider,
  );
  renderGoodlineQuota(data.goodline || data.goodline_wipe);
  renderLocalDubStatus(data.local_dub, dubMaskedKeys(data));
  renderCosStatus(data);
  if ($("sidebar-version") && data.product?.version && isYanyiView()) {
    $("sidebar-version").textContent = `${data.product.name || "棱声"} v${data.product.version}`;
  }
  renderOperator(data);
  renderReadyAssets(data.ready_assets || []);
  renderHome();
  renderDesk();
  renderTasks();
  renderQueue(data.queue);
}

async function refresh() {
  applyBootstrap(await api("/api/bootstrap"));
}

function fileKey(file) {
  if (file?.localPath) return `local:${file.localPath}`;
  return `${file.name}:${file.size}:${file.lastModified}`;
}

function renderFileList() {
  const box = $("file-list");
  if (!state.files.length) {
    box.innerHTML = "";
    updatePreview();
    updatePipeline();
    return;
  }
  box.innerHTML = state.files.map((file, index) => {
    const cfg = clipConfig(file);
    const mode = cfg?.mode || state.defaultMode;
    const tag = mode === "all_area"
      ? '<span class="clip-tag all">整屏</span>'
      : cfg?.hasBox
        ? '<span class="clip-tag sel">已框选</span>'
        : '<span class="clip-tag">待框选</span>';
    const active = index === state.activeIndex;
    return `
    <div class="clip-chip ${active ? "active" : ""}" data-pick="${index}" title="${esc(file.name)}">
      <div>
        <span>${esc(file.name)}</span>
        <small>${formatSize(file.size)}${active ? " · 编辑中" : ""}</small>
      </div>
      ${tag}
      <button type="button" data-remove="${index}" aria-label="移除">×</button>
    </div>`;
  }).join("");
  updatePreview();
  updatePipeline();
}

function addFiles(list) {
  const incoming = [...list].filter((file) => file && (file.localPath || (file.type || "").startsWith("video") || /\.(mp4|mov|mkv|avi|webm|m4v)$/i.test(file.name)));
  const rejected = [...list].length - incoming.length;
  const map = new Map(state.files.map((file) => [fileKey(file), file]));
  const before = map.size;
  incoming.forEach((file) => map.set(fileKey(file), file));
  state.files = [...map.values()];
  if (incoming.length) setSourceTab("file");
  renderFileList();
  if (rejected > 0) toast(`${rejected} 个不是视频文件，已跳过`, "err");
  if (incoming.length && map.size === before) toast("这些视频已经在队列里了");
}

function commonForm(mode = "wipe") {
  const opts = optionValues();
  const form = new FormData();
  form.append("mode", mode);
  form.append("task_name", $("task-name")?.value.trim() || "");
  form.append("erase_original_subtitle", opts.erase_original_subtitle ? "true" : "false");
  form.append("douyin_wipe", "false");
  const follow = wipeFollowMode();
  form.append("auto_dub", follow !== "none" ? "true" : "false");
  form.append("dub_mode", follow === "edit" ? "manual" : follow === "auto" ? "auto" : "");
  form.append("subtitle_pos_y", String(opts.subtitle_pos_y ?? 0.2));
  form.append("wipe_watermark", "false");
  const provider = $("wipe-provider-select")?.value || $("settings-wipe-provider")?.value || "auto";
  form.append("wipe_provider", provider);
  return form;
}

async function startBatch(mode = "translate") {
  if ($("wipe-btn")?.dataset.busy) return;
  const files = [...state.files];
  if (!files.length) {
    toast("请先添加本地视频", "err");
    return;
  }
  if (mode === "wipe" && !$("opt-erase-subtitle")?.checked) {
    setButtonBusy($("wipe-btn"), true, "导入中…");
    try {
      const follow = wipeFollowMode();
      const dubMode = follow === "edit" ? "manual" : follow === "auto" ? "auto" : "";
      const data = await importFilesToDub(files, dubMode);
      showImportedReady(data, files.length);
      setView(follow === "edit" ? "dub-edit" : "dub-auto");
    } catch (err) {
      toast(err.message, "err");
    } finally {
      setButtonBusy($("wipe-btn"), false);
      updatePipeline();
    }
    return;
  }
  if (mode === "wipe") {
    const pending = files.filter((file) => {
      const cfg = state.clips.get(fileKey(file));
      return (!cfg || (cfg.mode === "sel_area" && !cfg.hasBox));
    });
    if (pending.length) {
      const ok = await askConfirm({
        title: `${pending.length} 条视频未设置区域`,
        message: "将按「全画面清理」处理。确定继续提交？",
        confirmText: "继续提交",
      });
      if (!ok) return;
    }
  }
  document.querySelectorAll("#pipeline .pipe").forEach((pipe) => {
    pipe.classList.toggle("on", pipe.dataset.step === "3");
    pipe.classList.toggle("done", Number(pipe.dataset.step) < 3);
  });
  setButtonBusy($("wipe-btn"), true, "提交中…");
  try {
    let last = null;
    let enqueued = 0;
    let skipped = 0;
    const failedNames = [];
    let maxConcurrent = 0;
    for (let index = 0; index < files.length; index += 1) {
      const form = commonForm(mode);
      const cfg = state.clips.get(fileKey(files[index])) || {
        mode: state.defaultMode,
        region: state.defaultRegion,
        hasBox: Boolean(state.hasDefaultRegion),
      };
      const clipMode = cfg.hasBox ? cfg.mode : "all_area";
      form.append("wipe_mode", clipMode);
      form.append("wipe_region", JSON.stringify(clampWipeRegion(cfg.region)));
      if (files[index].localPath) form.append("local_path", files[index].localPath);
      else form.append("files", files[index]);
      if (mode === "wipe" && index === 0) form.append("archive_pool", "true");
      /* 单条失败不能带走整批：否则第 3 条报错，第 4 条以后静默不提交。 */
      try {
        last = await api("/api/batch", { method: "POST", body: form });
        enqueued += Number(last.enqueued || last.queue?.enqueued || 0);
        skipped += Number(last.skipped || last.queue?.skipped || 0);
        maxConcurrent = Number(last.queue?.max_concurrent) || maxConcurrent;
        renderQueue(last.queue);
        if (mode === "wipe" && index === 0) await refreshReadyAssets().catch(() => {});
      } catch (err) {
        failedNames.push(files[index].name);
        toast(`「${files[index].name}」提交失败：${err.message}`, "err");
      }
    }
    const limit = maxConcurrent ? `（并发上限 ${maxConcurrent}）` : "";
    const bits = [`已提交 ${enqueued} 条去水印任务${limit}`];
    if (skipped) bits.push(`跳过 ${skipped} 条重复排队`);
    if (failedNames.length) bits.push(`${failedNames.length} 条失败`);
    const follow = mode === "wipe" ? wipeFollowMode() : "none";
    if (follow === "edit") bits.push("完成后进入字幕校对");
    else if (follow === "auto") bits.push("完成后自动配音");
    toast(mode === "wipe" ? bits.join(" · ") : `已提交 ${enqueued} 条配音任务${limit}${failedNames.length ? ` · ${failedNames.length} 条失败` : ""}`, failedNames.length ? "err" : "");
    if (mode === "wipe") {
      await refreshReadyAssets({ force: true }).catch(() => {});
      setView(follow === "edit" ? "dub-edit" : "dub-auto");
    } else {
      setView("home");
    }
  } catch (err) {
    toast(err.message, "err");
  } finally {
    setButtonBusy($("wipe-btn"), false);
    updatePipeline();
  }
}

async function saveGoodlineSettings() {
  const key = $("settings-goodline-key")?.value.trim() || "";
  const provider = $("settings-wipe-provider")?.value || $("wipe-provider-select")?.value || "auto";
  const body = { wipe_provider: provider };
  if (key) body.goodline_api_key = key;
  await api("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if ($("settings-goodline-key")) $("settings-goodline-key").value = "";
  toast(key ? "去水印密钥与通道已保存" : "擦除通道已保存");
  await refresh();
}

async function saveWipeProvider(provider) {
  const value = provider || "auto";
  await api("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ wipe_provider: value }),
  });
  if ($("wipe-provider-select")) $("wipe-provider-select").value = value;
  if ($("settings-wipe-provider")) $("settings-wipe-provider").value = value;
  await refresh();
  toast(`已切换擦除通道：${value}`);
}

let extractPollTimer = 0;
let extractPollFails = 0;
let extractExportBusy = false;
// Keep explicit choices across polling, bootstrap refreshes and page changes.
const extractSelection = new Map();

function syncExtractSelection() {
  const inputs = [...document.querySelectorAll('#extract-list input[type=checkbox]:not(:disabled)')];
  const count = inputs.filter(input => input.checked).length;
  const label = $('extract-selection-count');
  if (label) label.textContent = `已选 ${count} / ${inputs.length}`;
  ['extract-download-selected', 'extract-import-selected', 'extract-import-dub'].forEach(id => {
    const button = $(id);
    if (button) button.disabled = count === 0;
  });
}

function extractCheckedIds() {
  return [...document.querySelectorAll("#extract-list input[type=checkbox]:checked")].map((el) => el.value).filter(Boolean);
}

function extractPathKey(path) {
  return String(path || "").replace(/\\/g, "/").trim().toLowerCase();
}

function downloadExtractFile(id) {
  return exportExtracted([id]);
}

async function exportExtracted(ids) {
  const tokens = [...new Set((ids || []).map((id) => String(id || "").trim()).filter(Boolean))];
  if (!tokens.length) throw new Error("请选择要下载的视频");
  if (extractExportBusy) return;
  extractExportBusy = true;
  try {
    const data = await api("/api/extract/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: tokens, reveal: true }),
    });
    const saved = data.saved || [];
    const errors = data.errors || [];
    if (!saved.length) throw new Error(errors[0]?.error || "保存失败");
    toast(saved.length === 1 ? "已保存到下载目录" : `已保存 ${saved.length} 个到下载目录`);
    if (errors.length) toast(`${errors.length} 个保存失败`, "err");
    return data;
  } finally {
    extractExportBusy = false;
  }
}

function downloadExtractSelection() {
  return exportExtracted(extractCheckedIds());
}

function extractImportedSet() {
  const ids = new Set();
  const paths = new Set();
  for (const file of state.files || []) {
    if (file.extractId) ids.add(String(file.extractId));
    if (file.localPath) paths.add(extractPathKey(file.localPath));
  }
  return { ids, paths };
}

function extractAlreadyInWipe(item, imported = extractImportedSet()) {
  if (!item) return false;
  if (item.id && imported.ids.has(String(item.id))) return true;
  const path = extractPathKey(item.path);
  return Boolean(path && imported.paths.has(path));
}

/* 空状态 CTA：滚动到目标输入框并聚焦，引导下一步操作。 */
function focusExtractInput(id) {
  const input = $(id);
  if (!input) return;
  input.scrollIntoView({ block: "center", behavior: "smooth" });
  input.focus({ preventScroll: true });
}

function renderExtractList(items, live = []) {
  document.querySelectorAll('#extract-list input[type=checkbox]:not(:disabled)').forEach(input => {
    extractSelection.set(input.value, input.checked);
  });
  const byId = new Map((items || []).map((item) => [item.id, item]));
  (live || []).forEach((item) => {
    if (item?.id) byId.set(item.id, { ...(byId.get(item.id) || {}), ...item });
  });
  const rows = [...byId.values()];
  const box = $("extract-list");
  const count = $("extract-count");
  const doneCount = rows.filter((item) => (item.status === "done" || item.path) && !["error", "queued", "downloading"].includes(item.status)).length;
  if (count) {
    count.textContent = String(doneCount);
    count.classList.toggle("hidden", !doneCount);
  }
  if (!box) return;
  if (!rows.length) {
    delete box.dataset.markup;
    box.innerHTML = `<div class="empty"><div class="empty-ico" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M10 13.5a4.5 4.5 0 0 0 6.4 0l2.6-2.6a4.5 4.5 0 0 0-6.4-6.4l-1.5 1.5"/><path d="M14 10.5a4.5 4.5 0 0 0-6.4 0l-2.6 2.6a4.5 4.5 0 0 0 6.4 6.4l1.5-1.5"/></svg></div><h3>暂无导入记录</h3><p>粘贴分享链接或口令，即可批量导入视频。</p><button type="button" class="btn ink sm empty-cta" data-extract-focus>去粘贴链接</button></div>`;
    syncExtractSelection();
    return;
  }
  const imported = extractImportedSet();
  const markup = rows.map((item) => {
    const done = (item.status === "done" || Boolean(item.path)) && !["error", "queued", "downloading"].includes(item.status);
    const err = item.status === "error";
    const busy = item.status === "queued" || item.status === "downloading";
    const inWipe = done && extractAlreadyInWipe(item, imported);
    const id = String(item.id || '');
    if (done && !extractSelection.has(id)) extractSelection.set(id, !inWipe);
    const checked = done && extractSelection.get(id);
    const title = item.title || item.name || item.url || "未命名";
    const meta = err
      ? (item.error || "提取失败")
      : busy
        ? `提取中 ${item.percent || 0}%`
        : inWipe
          ? `${formatSize(item.size)} · 已在去水印`
          : `${formatSize(item.size)}`;
    return `<div class="extract-row ${err ? "is-error" : ""} ${busy ? "is-busy" : ""} ${inWipe ? "is-imported" : ""}">
      <input id="extract-ck-${esc(item.id || "")}" type="checkbox" value="${esc(item.id || "")}" ${done ? "" : "disabled"} ${checked ? "checked" : ""} ${inWipe ? "data-imported=\"1\"" : ""} />
      <label for="extract-ck-${esc(item.id || "")}"><b>${esc(title)}</b><span>${esc(meta)}</span></label>
      <div class="extract-row-actions">
      ${done && !err && !inWipe ? `<button type="button" class="btn outline sm" data-extract-wipe="${esc(item.id || "")}">送去水印</button>` : ""}
      ${done && !err ? `<button type="button" class="text-btn" data-extract-download="${esc(item.id || "")}">下载</button>` : ""}
      ${err && item.url ? `<button type="button" class="text-btn" data-extract-retry="${esc(item.url)}">重试</button>` : ""}
      </div>
    </div>`;
  }).join("");
  if (box.dataset.markup !== markup) {
    const focusedId = box.contains(document.activeElement) ? document.activeElement.id : '';
    box.innerHTML = markup;
    box.dataset.markup = markup;
    if (focusedId) document.getElementById(focusedId)?.focus({ preventScroll: true });
  }
  syncExtractSelection();
}

async function refreshExtractItems(live) {
  const data = await api("/api/extract/items");
  renderExtractList(data.items || [], live);
}

async function startExtract() {
  const text = $("extract-urls")?.value || "";
  const btn = $("extract-start-btn");
  setButtonBusy(btn, true, "提取中…");
  if ($("extract-status")) $("extract-status").textContent = "正在识别链接…";
  try {
    const data = await api("/api/extract/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if ($("extract-status")) $("extract-status").textContent = `已开始提取 ${data.count} 条`;
    pollExtract(data.batch_id);
  } catch (err) {
    if ($("extract-status")) $("extract-status").textContent = err.message;
    toast(err.message, "err");
  } finally {
    setButtonBusy(btn, false);
    if (btn) btn.textContent = "开始提取";
  }
}

async function pollExtract(batchId) {
  clearTimeout(extractPollTimer);
  try {
    const batch = await api(`/api/extract/status/${batchId}`);
    await refreshExtractItems(batch.items || []);
    const running = (batch.items || []).filter((item) => item.status === "queued" || item.status === "downloading").length;
    const ok = (batch.items || []).filter((item) => item.status === "done").length;
    if ($("extract-status")) {
      $("extract-status").textContent = batch.done ? `提取完成 · 成功 ${ok} 条` : `正在提取，剩余 ${running} 条`;
    }
    if (!batch.done) extractPollTimer = setTimeout(() => pollExtract(batchId), 1000);
    extractPollFails = 0;
  } catch (err) {
    /* 一次读失败就断链，用户会以为提取卡死；重试几次后再报错误。 */
    extractPollFails += 1;
    if ($("extract-status")) {
      $("extract-status").textContent = extractPollFails < 5
        ? `读取进度失败，正在重试（第 ${extractPollFails} 次）`
        : `读取进度失败：${err.message}`;
    }
    if (extractPollFails < 5) extractPollTimer = setTimeout(() => pollExtract(batchId), 2000);
    else toast(`提取进度读取失败：${err.message}`, "err");
  }
}

function extractedToFiles(items) {
  return (items || [])
    .filter((item) => item.path)
    .map((item) => ({
      name: item.name || `${item.title || "douyin"}.mp4`,
      size: item.size || 0,
      type: "video/mp4",
      lastModified: Date.now(),
      localPath: item.path,
      extractId: item.id,
      previewUrl: `/api/extract/media/${item.id}`,
    }));
}

async function importExtractedOne(id) {
  const data = await api("/api/extract/items");
  const item = (data.items || []).find((row) => String(row.id) === String(id));
  if (!item?.path) throw new Error("视频尚未下载完成");
  addFiles(extractedToFiles([item]));
  toast("已导入 1 条到去水印");
  setView("wipe");
}

async function importExtracted(all) {
  const data = await api("/api/extract/items");
  const items = data.items || [];
  const imported = extractImportedSet();
  const ids = new Set(all ? items.map((item) => item.id) : extractCheckedIds());
  const picked = items.filter((item) => {
    if (!ids.has(item.id) || !item.path) return false;
    if (all && extractAlreadyInWipe(item, imported)) return false;
    return true;
  });
  if (!picked.length) {
    toast(all && items.some((item) => item.path)
      ? "这些视频已经在去水印里了"
      : "请先勾选要导入的视频", "err");
    return;
  }
  addFiles(extractedToFiles(picked));
  toast(`已导入 ${picked.length} 条到去水印`);
  setView("wipe");
}

function dubModeFromLane(lane) {
  const raw = String(lane || state.view || "").trim().toLowerCase();
  if (raw === "edit" || raw === "manual" || raw === "dub-edit") return "manual";
  return "auto";
}

let pendingDubImportMode = "";

async function importFilesToDub(files, dubMode, source = "upload") {
  const incoming = [...(files || [])].filter(Boolean);
  if (!incoming.length) throw new Error("请选择要配音的视频");
  const form = new FormData();
  if (dubMode) form.append("dub_mode", dubMode);
  if (source) form.append("source", source);
  incoming.forEach((file) => {
    if (file.localPath) form.append("local_path", file.localPath);
    else form.append("files", file);
  });
  return api("/api/ready-assets/import", { method: "POST", body: form });
}

function showImportedReady(data, fallbackCount) {
  lastReadySig = "";
  if (data?.items) renderReadyAssets(data.items, true);
  else refreshReadyAssets({ force: true }).catch(() => {});
  const n = Number(data?.added || fallbackCount || 0);
  toast(n ? `已添加 ${n} 条配音素材，保留原始画面` : "已添加配音素材");
}

async function addVideosForDub(lane) {
  const dubMode = dubModeFromLane(lane);
  const buttons = [...document.querySelectorAll("[data-dub-add]")];
  const top = $("top-create");
  if (top?.dataset.act === "dub") buttons.push(top);
  buttons.forEach((btn) => setButtonBusy(btn, true, "选择中…"));
  try {
    let data;
    try {
      data = await api("/api/ready-assets/pick", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dub_mode: dubMode }),
      });
    } catch (err) {
      const msg = String(err?.message || "");
      if (/无法打开文件选择框|请改用页面上传|后台还是旧进程/.test(msg)) {
        pendingDubImportMode = dubMode;
        $("dub-file-input")?.click();
        return;
      }
      throw err;
    }
    if (data.cancelled) return;
    showImportedReady(data);
  } finally {
    buttons.forEach((btn) => setButtonBusy(btn, false));
    syncPrimaryActions();
  }
}

async function importExtractedToDub() {
  const data = await api("/api/extract/items");
  const items = data.items || [];
  const ids = new Set(extractCheckedIds());
  const picked = items.filter((item) => ids.has(item.id) && item.path);
  if (!picked.length) {
    toast("请先勾选要导入的视频", "err");
    return;
  }
  const form = new FormData();
  form.append("source", "extract");
  picked.forEach((item) => form.append("local_path", item.path));
  const btn = $("extract-import-dub");
  setButtonBusy(btn, true, "导入中…");
  try {
    const result = await api("/api/ready-assets/import", { method: "POST", body: form });
    showImportedReady(result, picked.length);
    setView("dub-auto");
  } finally {
    setButtonBusy(btn, false);
  }
}

/* ---------- C3 · 全局事件绑定（仅监听已有节点，不改行为） ---------- */
/* ---------- C6 · 素材成片 ---------- */
function makerProductId() {
  return state.maker.productId || sessionStorage.getItem("makerProductId") || "";
}

function setMakerProductId(id) {
  state.maker.productId = id || "";
  if (id) sessionStorage.setItem("makerProductId", id);
  else sessionStorage.removeItem("makerProductId");
}

function currentMakerProduct() {
  const id = makerProductId();
  return (state.maker.products || []).find((row) => row.id === id) || null;
}

function makerStep() {
  const product = currentMakerProduct();
  const film = state.maker.film;
  if (!product) return 1;
  if (!film?.drafts?.length) return 2;
  if (!film.drafts.some((row) => row.selected) && film.drafts.length) return 2;
  if (!film?.shots?.length) return 3;
  return 4;
}

async function loadMakerBoot() {
  const data = await api("/api/maker/bootstrap");
  state.maker.products = data.products || [];
  state.maker.settings = data.settings || {};
  state.maker.stats = data.stats || {};
  if (isDeskView()) renderDesk();
  return data;
}

async function refreshMakerFilm() {
  const film = state.maker.film;
  if (!film?.id) return;
  state.maker.film = await api(`/api/maker/films/${film.id}`);
  if (isMakerView()) paintMaker();
}

async function ensureMakerFilm() {
  const product = currentMakerProduct();
  if (!product) {
    state.maker.film = null;
    return null;
  }
  const language = $("maker-language")?.value || state.maker.settings?.language || "中文";
  const visual_style = makerStyleValue();
  const film = await api("/api/maker/films", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ product_id: product.id, language, visual_style }),
  });
  state.maker.film = film;
  return film;
}

function makerStyleValue() {
  return document.querySelector("#maker-style [data-maker-style].on")?.dataset.makerStyle
    || state.maker.film?.visual_style
    || state.maker.settings?.visual_style
    || "真人实拍";
}

function setMakerStyle(style) {
  document.querySelectorAll("#maker-style [data-maker-style]").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.makerStyle === style);
  });
}

async function renderMaker(view = state.view) {
  try {
    await loadMakerBoot();
    if (view === "maker-studio") await ensureMakerFilm();
    paintMaker();
  } catch (err) {
    toast(err.message, "err");
  }
}

function paintMaker() {
  fillMakerSettingsForm();
  renderMakerProducts();
  renderMakerStudio();
  requestAnimationFrame(layoutDockScroll);
}

function fillMakerSettingsForm() {
  const settings = state.maker.settings || {};
  const key = $("maker-api-key");
  if (key && key !== document.activeElement) {
    key.placeholder = settings.has_key ? `已保存 ${settings.api_key_mask || ""}`.trim() : "sk-…";
    if (!key.value) key.value = "";
  }
  const base = $("maker-base-url");
  if (base && base !== document.activeElement) base.value = settings.base_url || "https://api.apimart.ai";
  const models = settings.models || {};
  const copy = $("maker-model-copy");
  if (copy && copy !== document.activeElement) copy.value = models.copy || models.script || "";
  const image = $("maker-model-image");
  if (image && image !== document.activeElement) image.value = models.image || "";
  const video = $("maker-model-video");
  if (video && video !== document.activeElement) video.value = models.video || "";
  const lang = $("maker-default-language");
  if (lang) lang.value = settings.language || "中文";
  const style = $("maker-default-style");
  if (style) style.value = settings.visual_style || "真人实拍";
  const hint = $("maker-key-hint");
  if (hint) hint.textContent = settings.has_key ? "密钥已保存在本机。留空可保留原密钥。" : "生成文案前，请在设置中配置服务密钥。";
  const status = $("maker-gateway-status");
  if (status) {
    status.className = `status-chip ${settings.has_key ? "on" : "off"}`;
    status.textContent = settings.has_key ? "密钥已就绪" : "密钥未填写";
  }
}

function renderMakerProducts() {
  const list = $("maker-product-list");
  if (!list) return;
  const rows = state.maker.products || [];
  if ($("maker-product-count")) $("maker-product-count").textContent = String(rows.length);
  const current = makerProductId();
  list.innerHTML = rows.length
    ? rows.map((item) => {
      const cover = item.photos?.[0]?.url || "";
      const n = (item.photos || []).length;
      return `<article class="maker-product ${item.id === current ? "is-on" : ""}" data-maker-pick="${esc(item.id)}">
        ${cover ? `<img src="${esc(cover)}" alt="">` : `<div class="maker-product-ph">无图</div>`}
        <div>
          <strong>${esc(item.name)}</strong>
          <span>${n} 张图${item.notes ? " · 有说明" : ""}</span>
          <div class="row">
            <button type="button" class="btn ink sm" data-maker-pick="${esc(item.id)}">制作短片</button>
            <button type="button" class="text-btn" data-maker-delete="${esc(item.id)}">删除</button>
          </div>
        </div>
      </article>`;
    }).join("")
    : emptyState("暂无产品", "填写产品名称，并上传实拍图。", "去添加产品", "", 'data-maker-focus-add="1"');
}

function renderMakerStudio() {
  const stage = $("maker-stage");
  if (!stage) return;
  const product = currentMakerProduct();
  const film = state.maker.film;
  const step = makerStep();
  const busy = Boolean(film?.busy);
  document.querySelectorAll("#maker-pipeline .pipe").forEach((pipe) => {
    const n = Number(pipe.dataset.makerStep);
    pipe.classList.toggle("on", n <= step);
  });
  if ($("maker-language") && film?.language) $("maker-language").value = film.language;
  else if ($("maker-language") && state.maker.settings?.language) $("maker-language").value = state.maker.settings.language;
  if ($("maker-language")) $("maker-language").disabled = busy;
  setMakerStyle(film?.visual_style || state.maker.settings?.visual_style || "真人实拍");
  const title = $("maker-stage-title");
  const desc = $("maker-stage-desc");
  const actions = $("maker-stage-actions");
  if (actions) {
    const bits = [];
    if (!busy && step >= 2) bits.push(`<button type="button" class="btn outline sm" data-maker-nav="product">更换产品</button>`);
    if (!busy && step >= 3) bits.push(`<button type="button" class="btn outline sm" data-maker-nav="drafts">返回文案</button>`);
    if (!busy && step >= 4) bits.push(`<button type="button" class="btn outline sm" data-maker-nav="board">返回分镜</button>`);
    actions.innerHTML = bits.join("");
  }
  if (step === 1) {
    if (title) title.textContent = "选择产品";
    if (desc) desc.textContent = "选择产品素材，或添加新的产品。";
    const rows = state.maker.products || [];
    stage.innerHTML = rows.length
      ? `<div class="maker-product-grid">${rows.map((item) => {
        const cover = item.photos?.[0]?.url || "";
        return `<button type="button" class="maker-product" data-maker-pick="${esc(item.id)}">
          ${cover ? `<img src="${esc(cover)}" alt="">` : `<div class="maker-product-ph">无图</div>`}
          <div><strong>${esc(item.name)}</strong><span>${(item.photos || []).length} 张图</span></div>
        </button>`;
      }).join("")}</div>`
      : emptyState("暂无产品", "添加产品并上传实拍图。", "添加产品", "maker-products");
  } else if (step === 2 || (step === 3 && !(film?.shots || []).length)) {
    if (title) title.textContent = product.name;
    if (desc) desc.textContent = busy
      ? (film.message || "正在处理")
      : film?.drafts?.some((row) => row.selected)
        ? "文案已选定，可继续制作分镜"
        : "生成 3 份文案，选择一份制作分镜。";
    const drafts = film?.drafts || [];
    stage.innerHTML = drafts.length
      ? `<div class="maker-drafts">${drafts.map((draft, index) => `<button type="button" class="maker-draft ${draft.selected ? "is-on" : ""}" data-maker-draft="${esc(draft.id)}">
          <b>第 ${index + 1} 篇</b>
          <strong>${esc(draft.title || "文案")}</strong>
          <p>${esc(draft.script || "")}</p>
        </button>`).join("")}</div>`
      : `<div class="empty maker-empty"><div class="empty-ico" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg></div><h3>${busy ? "正在生成文案" : "暂无文案"}</h3><p>${esc(film?.message || "生成文案后，可选择方案并制作分镜。")}</p></div>`;
  } else {
    if (title) title.textContent = step === 3 ? "分镜" : "短片生成";
    if (desc) desc.textContent = film?.message || (step === 3 ? "确认分镜后生成画面与视频。" : "按分镜生成图像与视频。");
    const shots = film?.shots || [];
    stage.innerHTML = shots.length
      ? `<div class="maker-shots">${shots.map((shot) => {
        const media = shot.video_url
          ? `<video src="${esc(shot.video_url)}" muted playsinline preload="metadata"></video>`
          : shot.image_url
            ? `<img src="${esc(shot.image_url)}" alt="">`
            : `<span>${esc(shot.image_status === "running" ? "图像生成中" : shot.video_status === "running" ? "视频生成中" : shot.note || "待生成")}</span>`;
        const err = shot.image_error || shot.video_error;
        const preview = shot.video_url ? `data-maker-video="${esc(shot.video_url)}"` : "";
        return `<article class="maker-shot" ${preview}>
          <div class="maker-thumb">${media}</div>
          <div>
            <b>第 ${shot.idx} 镜 · ${esc(shot.note || shot.shot || "")}</b>
            <p>${esc(shot.lines || "无口播")}${err ? ` · ${err}` : ""}</p>
          </div>
        </article>`;
      }).join("")}</div>`
      : `<div class="empty maker-empty"><div class="empty-ico" aria-hidden="true"><svg viewBox="0 0 24 24"><rect x="2.5" y="5" width="19" height="14" rx="2"/><path d="M8 5v14M16 5v14M2.5 9.5h19M2.5 14.5h19"/></svg></div><h3>${busy ? "正在制作分镜" : "暂无分镜"}</h3><p>${esc(film?.message || "选择文案后制作分镜。")}</p></div>`;
  }
  syncMakerPrimary();
}

function makerBackTarget() {
  const step = makerStep();
  const film = state.maker.film;
  if (film?.busy) return null;
  if (step === 4) return { to: "board", label: "返回分镜" };
  if (step === 3) return { to: "drafts", label: "返回文案" };
  if (step === 2) return { to: "product", label: "更换产品" };
  return null;
}

function syncMakerPrimary() {
  const btn = $("maker-primary");
  const hint = $("maker-submit-hint");
  const dock = $("maker-dock-hint");
  if (!btn) return;
  const step = makerStep();
  const film = state.maker.film;
  const busy = Boolean(film?.busy);
  const failed = (film?.shots || []).some((shot) => shot.image_status === "failed" || shot.video_status === "failed");
  const done = (film?.shots || []).filter((shot) => shot.video_url).length;
  const shots = (film?.shots || []).length;
  btn.disabled = busy || (step === 1 && !(state.maker.products || []).length);
  let act = "wait";
  if (busy) {
    btn.textContent = film.message || "进行中…";
    act = "wait";
  } else if (step === 1) {
    btn.textContent = "添加产品";
    act = "products";
  } else if (step === 2 && !(film?.drafts || []).length) {
    btn.textContent = "生成文案";
    act = "drafts";
  } else if (step === 2) {
    btn.textContent = "重新生成文案";
    act = "drafts";
  } else if (step === 3) {
    btn.textContent = "制作分镜";
    act = "board";
  } else if (failed) {
    btn.textContent = "重试失败镜头";
    act = "retry";
  } else if (done && done >= shots) {
    btn.textContent = "打开成片文件夹";
    act = "folder";
  } else {
    btn.textContent = "生成短片";
    act = "generate";
  }
  btn.dataset.makerAct = act;
  const backTo = makerBackTarget();
  const back = $("maker-back");
  if (back) {
    back.classList.toggle("hidden", !backTo);
    if (backTo) {
      back.dataset.makerNav = backTo.to;
      back.textContent = backTo.to === "product" ? "更换产品" : "上一步";
    }
  }
  $("maker-again")?.classList.toggle("hidden", busy || step < 4 || !done);
  if (hint) {
    hint.textContent = busy
      ? (film.message || "请稍候")
      : step === 1
        ? "添加产品素材后可制作短片"
        : step === 2
          ? "生成 3 份文案，选择一份继续。"
          : step === 3
            ? "为选定文案制作分镜。"
            : failed
              ? "仅重新生成失败的镜头。"
              : done
                ? `已生成 ${done} 个镜头。可修改分镜或新建短片。`
                : "按分镜生成图像，再生成视频";
  }
  if (dock) dock.textContent = currentMakerProduct() ? `当前产品：${currentMakerProduct().name}` : "未选择产品";
}

async function pickMakerProduct(id) {
  setMakerProductId(id);
  setView("maker-studio");
}

async function deleteMakerProduct(id) {
  const ok = await askConfirm({ title: "删除这个产品？", message: "删除产品记录。已生成的成片文件将保留。", confirmText: "删除", danger: true });
  if (!ok) return;
  await api(`/api/maker/products/${id}/delete`, { method: "POST" });
  if (makerProductId() === id) {
    setMakerProductId("");
    state.maker.film = null;
  }
  await loadMakerBoot();
  paintMaker();
  toast("已删除");
}

async function saveMakerProduct() {
  const name = $("maker-product-name")?.value.trim();
  const files = state.makerFiles || [];
  if (!name) throw new Error("请填写产品名称");
  if (!files.length) throw new Error("至少上传一张产品图");
  const body = new FormData();
  body.append("name", name);
  body.append("notes", $("maker-product-notes")?.value.trim() || "");
  files.forEach((file) => body.append("photos", file));
  const product = await api("/api/maker/products", { method: "POST", body });
  $("maker-product-name").value = "";
  $("maker-product-notes").value = "";
  clearMakerFiles();
  setMakerProductId(product.id);
  await loadMakerBoot();
  paintMaker();
  toast("已加入产品库");
}

async function writeMakerProductNotes() {
  const name = $("maker-product-name")?.value.trim();
  const files = state.makerFiles || [];
  if (!name) throw new Error("请填写产品名称");
  if (!files.length) throw new Error("上传产品图后可生成产品说明");
  if (!state.maker.settings?.has_key) throw new Error("请在产品短片设置中配置服务密钥");
  const body = new FormData();
  body.append("name", name);
  body.append("notes", $("maker-product-notes")?.value.trim() || "");
  files.forEach((file) => body.append("photos", file));
  const data = await api("/api/maker/notes", { method: "POST", body });
  if ($("maker-product-notes")) $("maker-product-notes").value = data.notes || "";
  toast("产品说明已生成，可继续编辑");
}

async function pickMakerDraft(id) {
  const film = state.maker.film;
  if (!film?.id) return;
  state.maker.film = await api(`/api/maker/films/${film.id}/pick`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ draft_id: id }),
  });
  paintMaker();
}

async function rewindMaker(to) {
  if (to === "product") {
    setMakerProductId("");
    state.maker.film = null;
    paintMaker();
    return;
  }
  const film = state.maker.film;
  if (!film?.id) return;
  state.maker.film = await api(`/api/maker/films/${film.id}/rewind`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ to }),
  });
  paintMaker();
}

async function runMakerPrimary() {
  const btn = $("maker-primary");
  const act = btn?.dataset.makerAct || "";
  if (act === "wait") return;
  if (act === "products") {
    setView("maker-products");
    return;
  }
  if (act === "folder") {
    const film = state.maker.film;
    if (film?.id) await api(`/api/maker/films/${film.id}/open`, { method: "POST" });
    return;
  }
  await ensureMakerFilm();
  const film = state.maker.film;
  if (!film?.id) throw new Error("请选择产品");
  const language = $("maker-language")?.value || "中文";
  const visual_style = makerStyleValue();
  if (!film.drafts?.length) {
    state.maker.film = await api("/api/maker/films", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ product_id: film.product_id, language, visual_style }),
    });
  }
  const id = state.maker.film.id;
  if (act === "drafts") {
    state.maker.film = await api(`/api/maker/films/${id}/drafts`, { method: "POST" });
  } else if (act === "board") {
    state.maker.film = await api(`/api/maker/films/${id}/storyboard`, { method: "POST" });
  } else if (act === "retry" || act === "generate") {
    state.maker.film = await api(`/api/maker/films/${id}/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ retry_failed: act === "retry" }),
    });
  }
  paintMaker();
}

async function saveMakerGateway() {
  const payload = {
    base_url: $("maker-base-url")?.value.trim() || "",
  };
  const key = $("maker-api-key")?.value.trim();
  if (key) payload.api_key = key;
  state.maker.settings = await api("/api/maker/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if ($("maker-api-key")) $("maker-api-key").value = "";
  fillMakerSettingsForm();
  toast("已保存");
}

async function saveMakerModels() {
  state.maker.settings = await api("/api/maker/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      models: {
        copy: $("maker-model-copy")?.value.trim() || "",
        script: $("maker-model-copy")?.value.trim() || "",
        image: $("maker-model-image")?.value.trim() || "",
        video: $("maker-model-video")?.value.trim() || "",
      },
      language: $("maker-default-language")?.value || "中文",
      visual_style: $("maker-default-style")?.value || "真人实拍",
    }),
  });
  fillMakerSettingsForm();
  toast("已保存");
}

function revokeMakerPreviews() {
  (state.makerPreviewUrls || []).forEach((url) => URL.revokeObjectURL(url));
  state.makerPreviewUrls = [];
}

function renderMakerPhotoPreview() {
  const drop = $("maker-drop");
  const box = $("maker-photo-preview");
  if (!drop || !box) return;
  revokeMakerPreviews();
  const files = state.makerFiles || [];
  drop.classList.toggle("has-files", files.length > 0);
  box.classList.toggle("hidden", !files.length);
  const thumbs = files.map((file, index) => {
    const url = URL.createObjectURL(file);
    state.makerPreviewUrls.push(url);
    return `<figure><img src="${esc(url)}" alt=""><button type="button" data-maker-remove="${index}" aria-label="移除">×</button></figure>`;
  }).join("");
  box.innerHTML = thumbs + (files.length ? `<p class="maker-thumb-count">已选 ${files.length} 张</p>` : "");
}

function addMakerFiles(fileList) {
  const incoming = [...(fileList || [])].filter((file) => (
    /^image\/(jpeg|png|webp)$/i.test(file.type) || /\.(jpe?g|png|webp)$/i.test(file.name || "")
  ));
  if (!incoming.length) {
    toast("请选择 JPG / PNG / WebP 图片", "err");
    return;
  }
  state.makerFiles = [...(state.makerFiles || []), ...incoming];
  renderMakerPhotoPreview();
}

function removeMakerFile(index) {
  state.makerFiles.splice(index, 1);
  renderMakerPhotoPreview();
}

function clearMakerFiles() {
  state.makerFiles = [];
  if ($("maker-product-files")) $("maker-product-files").value = "";
  renderMakerPhotoPreview();
}

function bindMakerDrop() {
  const drop = $("maker-drop");
  const input = $("maker-product-files");
  if (!drop || !input || drop.dataset.bound === "1") return;
  drop.dataset.bound = "1";
  const openPicker = () => input.click();
  drop.addEventListener("click", (e) => {
    if (e.target.closest("[data-maker-remove]")) return;
    openPicker();
  });
  drop.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      openPicker();
    }
  });
  input.addEventListener("change", () => {
    if (input.files?.length) addMakerFiles(input.files);
    input.value = "";
  });
  ["dragenter", "dragover"].forEach((name) => {
    drop.addEventListener(name, (e) => {
      e.preventDefault();
      drop.classList.add("is-drag");
    });
  });
  ["dragleave", "drop"].forEach((name) => {
    drop.addEventListener(name, (e) => {
      e.preventDefault();
      drop.classList.remove("is-drag");
    });
  });
  drop.addEventListener("drop", (e) => {
    const files = e.dataTransfer?.files;
    if (files?.length) addMakerFiles(files);
  });
}

function bindMaker() {
  bindMakerDrop();
  $("maker-write-notes")?.addEventListener("click", () => {
    const btn = $("maker-write-notes");
    setButtonBusy(btn, true, "正在写…");
    writeMakerProductNotes()
      .catch((err) => toast(err.message, "err"))
      .finally(() => setButtonBusy(btn, false));
  });
  $("maker-product-save")?.addEventListener("click", () => {
    const btn = $("maker-product-save");
    setButtonBusy(btn, true, "保存中…");
    saveMakerProduct()
      .catch((err) => toast(err.message, "err"))
      .finally(() => setButtonBusy(btn, false));
  });
  $("maker-primary")?.addEventListener("click", () => {
    const btn = $("maker-primary");
    if (btn.dataset.makerAct === "wait" || btn.dataset.makerAct === "products" || btn.dataset.makerAct === "folder") {
      runMakerPrimary().catch((err) => toast(err.message, "err"));
      return;
    }
    setButtonBusy(btn, true, "提交中…");
    runMakerPrimary()
      .catch((err) => toast(err.message, "err"))
      .finally(() => {
        setButtonBusy(btn, false);
        syncMakerPrimary();
      });
  });
  $("maker-style")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-maker-style]");
    if (btn?.dataset.makerStyle) setMakerStyle(btn.dataset.makerStyle);
  });
  $("maker-save-settings")?.addEventListener("click", () => {
    saveMakerGateway().catch((err) => toast(err.message, "err"));
  });
  $("maker-save-models")?.addEventListener("click", () => {
    saveMakerModels().catch((err) => toast(err.message, "err"));
  });
  $("maker-back")?.addEventListener("click", () => {
    const to = $("maker-back")?.dataset.makerNav || "";
    if (!to) return;
    rewindMaker(to).catch((err) => toast(err.message, "err"));
  });
  $("maker-again")?.addEventListener("click", () => {
    rewindMaker("drafts").catch((err) => toast(err.message, "err"));
  });
  $("page-maker-studio")?.addEventListener("click", (e) => {
    const nav = e.target.closest("[data-maker-nav]");
    if (!nav?.dataset.makerNav || nav.id === "maker-back" || nav.id === "maker-again") return;
    rewindMaker(nav.dataset.makerNav).catch((err) => toast(err.message, "err"));
  });
}

function mixerModules() {
  return Array.isArray(state.mixer.modules) && state.mixer.modules.length
    ? state.mixer.modules
    : [
      { id: "hook", name: "钩子" },
      { id: "pain", name: "痛点" },
      { id: "solve", name: "方案" },
      { id: "proof", name: "实证" },
      { id: "benefit", name: "利益" },
      { id: "cta", name: "行动" },
    ];
}

function mixerAllClips() {
  const groups = state.mixer.groups || {};
  return mixerModules().flatMap((row) => groups[row.id] || []);
}

function mixerFilledSlots() {
  const groups = state.mixer.groups || {};
  return mixerModules().filter((row) => (groups[row.id] || []).some((clip) => state.mixer.selected.has(clip.id)));
}

function applyMixerScan(data, resetSelection = false) {
  if (Array.isArray(data.modules) && data.modules.length) state.mixer.modules = data.modules;
  else if (Array.isArray(data.prefs?.modules) && data.prefs.modules.length) state.mixer.modules = data.prefs.modules;
  state.mixer.groups = data.groups && typeof data.groups === "object" ? data.groups : {};
  state.mixer.skipped = Number(data.skipped || 0);
  if (data.ffmpeg != null) state.mixer.ffmpeg = Boolean(data.ffmpeg);
  if (data.material_dir) state.mixer.prefs.material_dir = data.material_dir;
  const ids = mixerAllClips().map((row) => row.id);
  if (resetSelection || !state.mixer.selected.size) {
    state.mixer.selected = new Set(ids);
  } else {
    const live = new Set(ids);
    state.mixer.selected = new Set([...state.mixer.selected].filter((id) => live.has(id)));
    if (!state.mixer.selected.size) state.mixer.selected = new Set(ids);
  }
}

async function loadMixerBoot() {
  const data = await api("/api/mixer/bootstrap");
  state.mixer.prefs = { ...state.mixer.prefs, ...(data.prefs || {}) };
  state.mixer.job = data.job || {};
  applyMixerScan(data, !state.mixer.selected.size);
  const count = $("mixer-count");
  if (count && document.activeElement !== count && data.prefs?.count) count.value = data.prefs.count;
  if (isDeskView()) renderDesk();
  return data;
}

async function renderMixer() {
  try {
    await loadMixerBoot();
    paintMixer();
  } catch (err) {
    toast(err.message, "err");
  }
}

function mixerStep() {
  const job = state.mixer.job || {};
  const hasClips = mixerAllClips().length > 0;
  if (job.running || (job.items || []).length) return 3;
  if (hasClips) return 2;
  return 1;
}

function mixerPathText(value) {
  const text = String(value || "").trim();
  return text || "未选择";
}

function mixerCol(mod) {
  const items = (state.mixer.groups || {})[mod.id] || [];
  const selected = items.filter((row) => state.mixer.selected.has(row.id)).length;
  const list = items.length
    ? items.map((clip) => `<label class="mixer-clip">
        <input type="checkbox" data-mixer-clip="${esc(clip.id)}" ${state.mixer.selected.has(clip.id) ? "checked" : ""}>
        <span><b>${esc(clip.name)}</b><em>序号 ${esc(clip.index)}</em></span>
      </label>`).join("")
    : `<p class="hint">没有素材，拼接时跳过</p>`;
  const acts = items.length
    ? `<div class="mixer-col-acts">
        <button type="button" class="text-btn" data-mixer-col="${esc(mod.id)}" data-mixer-col-act="all">全选</button>
        <button type="button" class="text-btn" data-mixer-col="${esc(mod.id)}" data-mixer-col-act="none">全不选</button>
      </div>`
    : "";
  return `<section class="mixer-col">
    <header><strong>${esc(mod.name)}</strong><span>${selected}/${items.length}</span></header>
    ${acts}
    <div class="mixer-list">${list}</div>
  </section>`;
}

function mixerResultsHtml(job) {
  const items = job?.items || [];
  if (!items.length) return "";
  return `<div class="mixer-results">${items.map((row) => `<div class="mixer-result ${row.ok ? "" : "is-bad"}"><b>${esc(row.name)}</b><span>${row.ok ? "完成" : "失败"}</span></div>`).join("")}</div>`;
}

function mixerHasResults(job = state.mixer.job || {}) {
  return !job.running && (job.items || []).length > 0;
}

function paintMixerModules() {
  const box = $("mixer-modules");
  if (!box) return;
  if (box.contains(document.activeElement) && document.activeElement.matches("[data-mixer-mod-name]")) return;
  const rows = mixerModules();
  box.innerHTML = rows.map((row, index) => `<div class="mixer-mod" data-mixer-mod="${esc(row.id)}">
    <b>${String(index + 1).padStart(2, "0")}</b>
    <input class="input" data-mixer-mod-name="${esc(row.id)}" value="${esc(row.name)}" maxlength="12" ${state.mixer.job?.running ? "disabled" : ""} />
    <button type="button" class="text-btn" data-mixer-mod-del="${esc(row.id)}" ${rows.length <= 1 || state.mixer.job?.running ? "disabled" : ""}>删除</button>
  </div>`).join("");
}

function paintMixer() {
  const prefs = state.mixer.prefs || {};
  const job = state.mixer.job || {};
  const material = $("mixer-material-path");
  const output = $("mixer-output-path");
  if (material) {
    material.textContent = mixerPathText(prefs.material_dir);
    material.title = prefs.material_dir || "";
  }
  if (output) {
    output.textContent = mixerPathText(prefs.output_dir);
    output.title = prefs.output_dir || "";
  }
  const names = mixerModules().map((row) => row.name).join(" / ");
  const skipped = state.mixer.skipped || 0;
  const scanHint = $("mixer-scan-hint");
  if (scanHint) {
    scanHint.textContent = skipped
      ? `已忽略 ${skipped} 个对不上的视频。文件名带 ${names} 才会进列。`
      : `按文件名中的段落名称归类：${names}`;
  }
  paintMixerModules();
  const step = mixerStep();
  document.querySelectorAll("#mixer-pipeline .pipe").forEach((pipe) => {
    pipe.classList.toggle("on", Number(pipe.dataset.mixerStep) <= step);
  });
  const running = Boolean(job.running);
  $("mixer-pick-material") && ($("mixer-pick-material").disabled = running);
  $("mixer-pick-output") && ($("mixer-pick-output").disabled = running);
  $("mixer-count") && ($("mixer-count").disabled = running);
  $("mixer-add-module") && ($("mixer-add-module").disabled = running || mixerModules().length >= 12);
  const stage = $("mixer-stage");
  const title = $("mixer-stage-title");
  const desc = $("mixer-stage-desc");
  const clips = mixerAllClips();
  if (stage) {
    if (running) {
      if (title) title.textContent = "正在拼接";
      if (desc) desc.textContent = job.message || "按段落顺序随机组合";
      stage.innerHTML = `${emptyState(job.message || "正在拼接", `${job.current || 0} / ${job.total || 0}`, "")}${mixerResultsHtml(job)}`;
    } else if (!prefs.material_dir) {
      if (title) title.textContent = "素材";
      if (desc) desc.textContent = "按文件名中的段落名称归类，合成时跳过空段落。";
      stage.innerHTML = emptyState("未选择素材文件夹", "选择素材文件夹。文件名可包含段落名称，便于分组。", "选择素材文件夹", "", 'data-mixer-pick-material="1"');
    } else if (!clips.length) {
      if (title) title.textContent = "素材";
      if (desc) desc.textContent = skipped ? `文件夹内有 ${skipped} 个视频，未匹配当前段落名称。` : "所选文件夹内暂无可用视频。";
      stage.innerHTML = emptyState("没有可用片段", `文件名应包含「${names}」等段落名称，合成时跳过空段落。`, "重新选择素材文件夹", "", 'data-mixer-pick-material="1"');
    } else {
      if (title) title.textContent = "确认片段";
      if (desc) desc.textContent = "选择参与合成的素材，合成时跳过空段落。";
      stage.innerHTML = `<div class="mixer-groups">${mixerModules().map(mixerCol).join("")}</div>${mixerResultsHtml(job)}`;
    }
  }
  syncMixerPrimary();
  requestAnimationFrame(layoutDockScroll);
}

function syncMixerPrimary() {
  const btn = $("mixer-primary");
  const hint = $("mixer-submit-hint");
  if (!btn) return;
  const prefs = state.mixer.prefs || {};
  const job = state.mixer.job || {};
  const filled = mixerFilledSlots().length;
  const done = mixerHasResults(job);
  const openBtn = $("mixer-open");
  if (openBtn) openBtn.classList.toggle("hidden", !prefs.output_dir);
  $("mixer-again")?.classList.toggle("hidden", !done);
  $("mixer-back")?.classList.toggle("hidden", !done);
  let act = "start";
  btn.disabled = false;
  if (job.running) {
    btn.textContent = "取消";
    act = "cancel";
  } else if (!prefs.material_dir) {
    btn.textContent = "选择素材夹";
    act = "pick";
  } else if (!state.mixer.ffmpeg) {
    btn.textContent = "本机没有 ffmpeg";
    act = "wait";
    btn.disabled = true;
  } else if (filled < 2) {
    btn.textContent = "至少两段要有素材";
    act = "wait";
    btn.disabled = true;
  } else if (!prefs.output_dir) {
    btn.textContent = "选择输出位置";
    act = "output";
  } else {
    btn.textContent = done ? "再次合成" : "开始拼接";
    act = "start";
  }
  btn.dataset.mixerAct = act;
  if (hint) {
    hint.textContent = job.running
      ? (job.message || "正在拼接")
      : done
        ? (job.message || "合成完成。可调整素材后再次合成。")
        : `按 ${mixerModules().map((row) => row.name).join(" → ")} 随机拼，空段跳过`;
  }
}

async function saveMixerModules(next, resetSelection = false) {
  const data = await api("/api/mixer/modules", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ modules: next }),
  });
  applyMixerScan(data, resetSelection);
  paintMixer();
}

async function addMixerModule() {
  const rows = mixerModules();
  if (rows.length >= 12) throw new Error("最多 12 段");
  await saveMixerModules([...rows, { id: "", name: `段落${rows.length + 1}` }], false);
}

async function deleteMixerModule(id) {
  const rows = mixerModules().filter((row) => row.id !== id);
  if (!rows.length) throw new Error("至少留一段");
  await saveMixerModules(rows, true);
}

async function renameMixerModule(id, name) {
  const text = String(name || "").trim();
  if (!text) {
    paintMixerModules();
    return;
  }
  const rows = mixerModules().map((row) => (row.id === id ? { ...row, name: text.slice(0, 12) } : row));
  await saveMixerModules(rows, false);
}

async function pickMixerFolder(which) {
  const title = which === "output" ? "选择输出文件夹" : "选择素材文件夹";
  const initial = which === "output" ? (state.mixer.prefs.output_dir || "") : (state.mixer.prefs.material_dir || "");
  const payload = { which, modules: mixerModules() };
  try {
    if (typeof window.pywebview?.api?.pick_folder === "function") {
      const path = String(await window.pywebview.api.pick_folder(title, initial) || "");
      if (!path) return;
      payload.path = path;
    }
  } catch (_) {}
  const data = await api("/api/mixer/pick-folder", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (data.cancelled) return;
  if (which === "output") {
    state.mixer.prefs.output_dir = data.path || payload.path || "";
  } else {
    applyMixerScan(data, true);
    state.mixer.prefs.material_dir = data.path || data.material_dir || payload.path || "";
  }
  paintMixer();
}

async function startMixer() {
  const count = Math.max(1, Math.min(99, Number($("mixer-count")?.value || state.mixer.prefs.count || 5)));
  if ($("mixer-count")) $("mixer-count").value = count;
  state.mixer.prefs.count = count;
  state.mixer.job = await api("/api/mixer/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      material_dir: state.mixer.prefs.material_dir,
      output_dir: state.mixer.prefs.output_dir,
      count,
      selected: [...state.mixer.selected],
      modules: mixerModules(),
    }),
  });
  paintMixer();
}

async function runMixerPrimary() {
  const act = $("mixer-primary")?.dataset.mixerAct || "";
  if (act === "wait") return;
  if (act === "pick") return pickMixerFolder("material");
  if (act === "output") return pickMixerFolder("output");
  if (act === "cancel") {
    state.mixer.job = await api("/api/mixer/cancel", { method: "POST" });
    paintMixer();
    return;
  }
  await startMixer();
}

async function openMixerOutput() {
  await api("/api/mixer/open", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dir: state.mixer.job?.output_dir || state.mixer.prefs.output_dir || "" }),
  });
}

function bindMixer() {
  $("mixer-pick-material")?.addEventListener("click", () => {
    pickMixerFolder("material").catch((err) => toast(err.message, "err"));
  });
  $("mixer-pick-output")?.addEventListener("click", () => {
    pickMixerFolder("output").catch((err) => toast(err.message, "err"));
  });
  $("mixer-count")?.addEventListener("change", () => {
    const n = Math.max(1, Math.min(99, Number($("mixer-count").value || 5)));
    $("mixer-count").value = n;
    state.mixer.prefs.count = n;
  });
  $("mixer-add-module")?.addEventListener("click", () => {
    addMixerModule().catch((err) => toast(err.message, "err"));
  });
  $("mixer-open")?.addEventListener("click", () => {
    openMixerOutput().catch((err) => toast(err.message, "err"));
  });
  $("mixer-primary")?.addEventListener("click", () => {
    const btn = $("mixer-primary");
    const act = btn?.dataset.mixerAct || "";
    if (act === "wait") return;
    if (act === "start") {
      setButtonBusy(btn, true, "开始中…");
      runMixerPrimary()
        .catch((err) => toast(err.message, "err"))
        .finally(() => {
          setButtonBusy(btn, false);
          syncMixerPrimary();
        });
      return;
    }
    runMixerPrimary().catch((err) => toast(err.message, "err"));
  });
  $("page-mixer")?.addEventListener("change", (e) => {
    const box = e.target.closest("[data-mixer-clip]");
    if (box) {
      const id = box.dataset.mixerClip;
      if (box.checked) state.mixer.selected.add(id);
      else state.mixer.selected.delete(id);
      paintMixer();
      return;
    }
    const name = e.target.closest("[data-mixer-mod-name]");
    if (name?.dataset.mixerModName) {
      renameMixerModule(name.dataset.mixerModName, name.value).catch((err) => toast(err.message, "err"));
    }
  });
  $("page-mixer")?.addEventListener("click", (e) => {
    const col = e.target.closest("[data-mixer-col-act]");
    if (col?.dataset.mixerCol) {
      const id = col.dataset.mixerCol;
      const items = (state.mixer.groups || {})[id] || [];
      if (col.dataset.mixerColAct === "all") items.forEach((clip) => state.mixer.selected.add(clip.id));
      else items.forEach((clip) => state.mixer.selected.delete(clip.id));
      paintMixer();
      return;
    }
    const del = e.target.closest("[data-mixer-mod-del]");
    if (!del?.dataset.mixerModDel) return;
    deleteMixerModule(del.dataset.mixerModDel).catch((err) => toast(err.message, "err"));
  });
  $("mixer-again")?.addEventListener("click", () => {
    const btn = $("mixer-again");
    setButtonBusy(btn, true, "开始中…");
    startMixer()
      .catch((err) => toast(err.message, "err"))
      .finally(() => {
        setButtonBusy(btn, false);
        syncMixerPrimary();
      });
  });
  $("mixer-back")?.addEventListener("click", () => {
    api("/api/mixer/reset", { method: "POST" })
      .then((job) => {
        state.mixer.job = job;
        paintMixer();
      })
      .catch((err) => toast(err.message, "err"));
  });
}

function applyAiMixerScan(data, resetSelection = false) {
  if (!data) return;
  if (Array.isArray(data.modules) && data.modules.length) state.aiMixer.modules = data.modules;
  if (data.groups && typeof data.groups === "object") state.aiMixer.groups = data.groups;
  if (data.skipped != null) state.aiMixer.skipped = Number(data.skipped || 0);
  if (data.ffmpeg != null) state.aiMixer.ffmpeg = Boolean(data.ffmpeg);
  if (data.dashscope != null) state.aiMixer.dashscope = Boolean(data.dashscope);
  if (data.ready) {
    state.aiMixer.ready = data.ready;
    if (data.ready.ffmpeg != null) state.aiMixer.ffmpeg = Boolean(data.ready.ffmpeg);
    if (data.ready.dashscope != null) state.aiMixer.dashscope = Boolean(data.ready.dashscope);
  }
  if (data.material_dir) state.aiMixer.prefs.material_dir = data.material_dir;
  if (data.prefs) state.aiMixer.prefs = { ...state.aiMixer.prefs, ...data.prefs };
  const ids = aiMixerAllClips().map((row) => row.id);
  if (resetSelection || !state.aiMixer.selected.size) {
    state.aiMixer.selected = new Set(ids);
  } else {
    const live = new Set(ids);
    state.aiMixer.selected = new Set([...state.aiMixer.selected].filter((id) => live.has(id)));
    if (!state.aiMixer.selected.size) state.aiMixer.selected = new Set(ids);
  }
}

function applyAiMixerBoot(data) {
  if (!data) return;
  state.aiMixer.prefs = { ...state.aiMixer.prefs, ...(data.prefs || {}) };
  state.aiMixer.ready = data.ready || state.aiMixer.ready || {};
  if (data.job) state.aiMixer.job = data.job;
  if (Array.isArray(data.jobs)) state.aiMixer.jobs = data.jobs;
  applyAiMixerScan(data, !state.aiMixer.selected.size);
}

async function loadAiMixerBoot() {
  const data = await api("/api/ai-mixer/bootstrap");
  applyAiMixerBoot(data);
  const count = $("ai-mixer-count");
  if (count && document.activeElement !== count && data.prefs?.count) count.value = data.prefs.count;
  if (isDeskView()) renderDesk();
  return data;
}

async function renderAiMixer() {
  try {
    await loadAiMixerBoot();
    paintAiMixer();
  } catch (err) {
    toast(err.message, "err");
  }
}

function aiMixerPathText(value) {
  const text = String(value || "").trim();
  return text || "未选择";
}

function aiMixerModules() {
  const groups = state.aiMixer.groups || {};
  const mods = (Array.isArray(state.aiMixer.modules) ? state.aiMixer.modules : []).filter((row) => (groups[row.id] || []).length);
  if ((groups.clip || []).length) mods.push({ id: "clip", name: "成片" });
  if (mods.length) return mods;
  return Object.keys(groups).filter((id) => (groups[id] || []).length).map((id) => ({
    id,
    name: (groups[id][0] && groups[id][0].group_label) || id,
  }));
}

function aiMixerAllClips() {
  const groups = state.aiMixer.groups || {};
  const seen = new Set();
  const rows = [];
  Object.keys(groups).forEach((id) => {
    (groups[id] || []).forEach((clip) => {
      if (!clip?.id || seen.has(clip.id)) return;
      seen.add(clip.id);
      rows.push(clip);
    });
  });
  return rows;
}

function aiMixerStep() {
  const job = state.aiMixer.job || {};
  const hasClips = aiMixerAllClips().length > 0;
  if (job.running || (job.items || []).length) return 3;
  if (hasClips) return 2;
  return 1;
}

function aiMixerHasResults(job = state.aiMixer.job || {}) {
  return !job.running && (job.items || []).length > 0;
}

function aiMixerResultsHtml(job) {
  const items = job?.items || [];
  if (!items.length) return "";
  return `<div class="mixer-results">${items.map((row) => `<div class="mixer-result ${row.ok ? "" : "is-bad"}"><b>${esc(row.name)}</b><span>${row.ok ? "完成" : "失败"}</span></div>`).join("")}</div>`;
}

function aiMixerCol(mod) {
  const items = (state.aiMixer.groups || {})[mod.id] || [];
  const selected = items.filter((row) => state.aiMixer.selected.has(row.id)).length;
  const list = items.length
    ? items.map((clip) => `<label class="mixer-clip">
        <input type="checkbox" data-ai-mixer-clip="${esc(clip.id)}" ${state.aiMixer.selected.has(clip.id) ? "checked" : ""}>
        <span><b>${esc(clip.name)}</b><em>成片</em></span>
      </label>`).join("")
    : `<p class="hint">没有成片</p>`;
  const acts = items.length
    ? `<div class="mixer-col-acts">
        <button type="button" class="text-btn" data-ai-mixer-col="${esc(mod.id)}" data-ai-mixer-col-act="all">全选</button>
        <button type="button" class="text-btn" data-ai-mixer-col="${esc(mod.id)}" data-ai-mixer-col-act="none">全不选</button>
      </div>`
    : "";
  return `<section class="mixer-col">
    <header><strong>${esc(mod.name)}</strong><span>${selected}/${items.length}</span></header>
    ${acts}
    <div class="mixer-list">${list}</div>
  </section>`;
}

function paintAiMixerModels() {
  const prefs = state.aiMixer.prefs || {};
  const ready = state.aiMixer.ready || {};
  const asrBox = $("ai-mixer-asr-model");
  const planBox = $("ai-mixer-plan-model");
  const asrList = ready.asr_models || [
    { id: "qwen-audio-3.0-asr-flash-filetrans", name: "通义听悟旗舰" },
    { id: "fun-asr", name: "Fun-ASR" },
    { id: "paraformer-v2", name: "Paraformer" },
  ];
  const planList = ready.plan_models || [{ id: "qwen-plus", name: "通义千问 Plus" }];
  const asrPick = prefs.asr_model || asrList[0]?.id || "";
  if (asrBox) {
    asrBox.innerHTML = asrList.map((row) => `<button type="button" class="${row.id === asrPick ? "on" : ""}" data-ai-mixer-asr="${esc(row.id)}">${esc(row.name)}</button>`).join("");
  }
  if (planBox) {
    planBox.innerHTML = planList.map((row) => `<button type="button" class="on" data-ai-mixer-plan="${esc(row.id)}">${esc(row.name)}</button>`).join("");
  }
  const hint = $("ai-mixer-plan-hint");
  if (hint) hint.textContent = "按原声文案归类段落，并按完整句子合成。";
}

function aiMixerSentenceHtml(job) {
  const segs = job?.segments || [];
  if (!segs.length) return "";
  const by = {};
  segs.forEach((row) => {
    const id = row.group || "clip";
    if (!by[id]) by[id] = { name: row.group_label || id, items: [] };
    by[id].items.push(row);
  });
  return `<div class="mixer-groups">${Object.keys(by).map((id) => {
    const col = by[id];
    return `<section class="mixer-col">
      <header><strong>${esc(col.name)}</strong><span>${col.items.length} 句</span></header>
      <div class="mixer-list">${col.items.map((row) => `<div class="mixer-clip"><span><b>${esc(row.text || "")}</b><em>${esc(row.plan_reason || row.name || "")}</em></span></div>`).join("")}</div>
    </section>`;
  }).join("")}</div>`;
}

function paintAiMixer() {
  const prefs = state.aiMixer.prefs || {};
  const job = state.aiMixer.job || {};
  const ready = state.aiMixer.ready || {};
  const material = $("ai-mixer-material-path");
  const output = $("ai-mixer-output-path");
  if (material) {
    material.textContent = aiMixerPathText(prefs.material_dir);
    material.title = prefs.material_dir || "";
  }
  if (output) {
    output.textContent = aiMixerPathText(prefs.output_dir);
    output.title = prefs.output_dir || "";
  }
  const count = $("ai-mixer-count");
  if (count && document.activeElement !== count && prefs.count) count.value = prefs.count;
  const names = (state.aiMixer.modules || []).map((row) => row.name).filter(Boolean).join(" / ");
  const scanHint = $("ai-mixer-scan-hint");
  if (scanHint) {
    scanHint.textContent = names
      ? `按原声文案归入 ${names}。文件名中的段落名称仅作参考。`
      : "识别原声文案后，按完整句子编排片段，保留原声。";
  }
  paintAiMixerModels();
  const bits = [];
  if (ready.enabled === false) bits.push("文案剪辑已关闭");
  if (!state.aiMixer.ffmpeg) bits.push("缺少 ffmpeg");
  if (!state.aiMixer.dashscope) bits.push("未配置语音识别与文案分析服务");
  if ($("ai-mixer-ready-hint")) {
    $("ai-mixer-ready-hint").textContent = bits.length
      ? bits.join(" · ")
      : "语音识别与文案分析服务已就绪。";
  }
  const step = aiMixerStep();
  document.querySelectorAll("#ai-mixer-pipeline .pipe").forEach((pipe) => {
    pipe.classList.toggle("on", Number(pipe.dataset.aiMixerStep) <= step);
  });
  const running = Boolean(job.running);
  $("ai-mixer-pick-material") && ($("ai-mixer-pick-material").disabled = running);
  $("ai-mixer-pick-output") && ($("ai-mixer-pick-output").disabled = running);
  $("ai-mixer-count") && ($("ai-mixer-count").disabled = running);
  document.querySelectorAll("#ai-mixer-asr-model button, #ai-mixer-plan-model button").forEach((btn) => {
    btn.disabled = running;
  });
  const stage = $("ai-mixer-stage");
  const title = $("ai-mixer-stage-title");
  const desc = $("ai-mixer-stage-desc");
  const clips = aiMixerAllClips();
  if (stage) {
    if (running) {
      if (title) title.textContent = job.phase === "transcribing" ? "正在识别原声" : (job.phase === "planning" ? "正在编排文案" : "正在拼接");
      if (desc) desc.textContent = job.message || "按完整句子编排片段，保留原声";
      stage.innerHTML = `${emptyState(job.message || "正在处理", `${job.current || 0} / ${job.total || 0}`, "")}${aiMixerSentenceHtml(job)}${aiMixerResultsHtml(job)}`;
    } else if (!prefs.material_dir) {
      if (title) title.textContent = "成片";
      if (desc) desc.textContent = "识别原声文案，提取完整句子并合成视频。";
      stage.innerHTML = emptyState("未选择素材文件夹", "选择含原声视频的素材文件夹。", "选择素材文件夹", "", 'data-ai-mixer-pick-material="1"');
    } else if (!clips.length) {
      if (title) title.textContent = "成片";
      if (desc) desc.textContent = "所选文件夹内暂无可用视频。";
      stage.innerHTML = emptyState("没有可用成片", "请放入 mp4 等视频文件。", "重新选择素材文件夹", "", 'data-ai-mixer-pick-material="1"');
    } else if (aiMixerHasResults(job)) {
      if (title) title.textContent = "成片";
      if (desc) desc.textContent = job.message || "已按原声文案完成合成。";
      stage.innerHTML = `${aiMixerSentenceHtml(job)}${aiMixerResultsHtml(job)}`;
    } else {
      if (title) title.textContent = "确认成片";
      if (desc) desc.textContent = "选择参与合成的素材，按原声文案编排片段。";
      stage.innerHTML = `<div class="mixer-groups">${aiMixerModules().map(aiMixerCol).join("")}</div>`;
    }
  }
  syncAiMixerPrimary();
  requestAnimationFrame(layoutDockScroll);
}

function syncAiMixerPrimary() {
  const btn = $("ai-mixer-primary");
  const hint = $("ai-mixer-submit-hint");
  if (!btn) return;
  const prefs = state.aiMixer.prefs || {};
  const job = state.aiMixer.job || {};
  const clips = aiMixerAllClips().filter((row) => state.aiMixer.selected.has(row.id));
  const done = aiMixerHasResults(job);
  const openBtn = $("ai-mixer-open");
  if (openBtn) openBtn.classList.toggle("hidden", !prefs.output_dir);
  $("ai-mixer-again")?.classList.toggle("hidden", !done);
  $("ai-mixer-back")?.classList.toggle("hidden", !done);
  let act = "start";
  btn.disabled = false;
  if (job.running) {
    btn.textContent = "取消";
    act = "cancel";
  } else if (!prefs.material_dir) {
    btn.textContent = "选择素材文件夹";
    act = "pick";
  } else if (!state.aiMixer.ffmpeg) {
    btn.textContent = "本机没有 ffmpeg";
    act = "wait";
    btn.disabled = true;
  } else if (!state.aiMixer.dashscope) {
    btn.textContent = "配置分析服务";
    act = "wait";
    btn.disabled = true;
  } else if (!clips.length) {
    btn.textContent = "请勾选成片";
    act = "wait";
    btn.disabled = true;
  } else if (!prefs.output_dir) {
    btn.textContent = "选择输出位置";
    act = "output";
  } else {
    btn.textContent = done ? "再次合成" : "开始文案剪辑";
    act = "start";
  }
  btn.dataset.aiMixerAct = act;
  if (hint) {
    hint.textContent = job.running
      ? (job.message || "正在处理")
      : job.error
        ? job.error
        : done
          ? (job.message || "合成完成。可调整素材后再次合成。")
          : "按原声文案编排片段，保留原声";
  }
}

async function pickAiMixerFolder(which) {
  const title = which === "output" ? "选择输出文件夹" : "选择成片文件夹";
  const initial = which === "output" ? (state.aiMixer.prefs.output_dir || "") : (state.aiMixer.prefs.material_dir || "");
  const payload = { which };
  try {
    if (typeof window.pywebview?.api?.pick_folder === "function") {
      const path = String(await window.pywebview.api.pick_folder(title, initial) || "");
      if (!path) return;
      payload.path = path;
    }
  } catch (_) {}
  const data = await api("/api/ai-mixer/pick-folder", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (data.cancelled) return;
  if (which === "output") {
    state.aiMixer.prefs.output_dir = data.path || payload.path || "";
    if (data.prefs) state.aiMixer.prefs = { ...state.aiMixer.prefs, ...data.prefs };
  } else {
    applyAiMixerScan(data, true);
    state.aiMixer.prefs.material_dir = data.path || data.material_dir || payload.path || "";
  }
  paintAiMixer();
}

async function startAiMixer() {
  const count = Math.max(1, Math.min(99, Number($("ai-mixer-count")?.value || state.aiMixer.prefs.count || 5)));
  if ($("ai-mixer-count")) $("ai-mixer-count").value = count;
  state.aiMixer.prefs.count = count;
  state.aiMixer.job = await api("/api/ai-mixer/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      material_dir: state.aiMixer.prefs.material_dir,
      output_dir: state.aiMixer.prefs.output_dir,
      count,
      selected: [...state.aiMixer.selected],
      asr_model: state.aiMixer.prefs.asr_model || "qwen-audio-3.0-asr-flash-filetrans",
      plan_model: "qwen-plus",
    }),
  });
  paintAiMixer();
}

async function runAiMixerPrimary() {
  const act = $("ai-mixer-primary")?.dataset.aiMixerAct || "";
  if (act === "wait") return;
  if (act === "pick") return pickAiMixerFolder("material");
  if (act === "output") return pickAiMixerFolder("output");
  if (act === "cancel") {
    state.aiMixer.job = await api("/api/ai-mixer/cancel", { method: "POST" });
    paintAiMixer();
    return;
  }
  await startAiMixer();
}

async function openAiMixerOutput() {
  await api("/api/ai-mixer/open", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dir: state.aiMixer.job?.output_dir || state.aiMixer.prefs.output_dir || "" }),
  });
}

function bindAiMixer() {
  $("ai-mixer-pick-material")?.addEventListener("click", () => {
    pickAiMixerFolder("material").catch((err) => toast(err.message, "err"));
  });
  $("ai-mixer-pick-output")?.addEventListener("click", () => {
    pickAiMixerFolder("output").catch((err) => toast(err.message, "err"));
  });
  $("ai-mixer-count")?.addEventListener("change", () => {
    const n = Math.max(1, Math.min(99, Number($("ai-mixer-count").value || 5)));
    $("ai-mixer-count").value = n;
    state.aiMixer.prefs.count = n;
  });
  $("ai-mixer-open")?.addEventListener("click", () => {
    openAiMixerOutput().catch((err) => toast(err.message, "err"));
  });
  $("ai-mixer-primary")?.addEventListener("click", () => {
    const btn = $("ai-mixer-primary");
    const act = btn?.dataset.aiMixerAct || "";
    if (act === "wait") return;
    if (act === "start") {
      setButtonBusy(btn, true, "开始中…");
      runAiMixerPrimary()
        .catch((err) => toast(err.message, "err"))
        .finally(() => {
          setButtonBusy(btn, false);
          syncAiMixerPrimary();
        });
      return;
    }
    runAiMixerPrimary().catch((err) => toast(err.message, "err"));
  });
  $("page-mixer-ai")?.addEventListener("change", (e) => {
    const box = e.target.closest("[data-ai-mixer-clip]");
    if (!box) return;
    const id = box.dataset.aiMixerClip;
    if (box.checked) state.aiMixer.selected.add(id);
    else state.aiMixer.selected.delete(id);
    paintAiMixer();
  });
  $("page-mixer-ai")?.addEventListener("click", (e) => {
    const asr = e.target.closest("[data-ai-mixer-asr]");
    if (asr?.dataset.aiMixerAsr && !state.aiMixer.job?.running) {
      state.aiMixer.prefs.asr_model = asr.dataset.aiMixerAsr;
      api("/api/ai-mixer/prefs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ asr_model: asr.dataset.aiMixerAsr, plan_model: "qwen-plus" }),
      }).then((data) => {
        if (data.prefs) state.aiMixer.prefs = { ...state.aiMixer.prefs, ...data.prefs };
        paintAiMixer();
      }).catch((err) => toast(err.message, "err"));
      return;
    }
    const col = e.target.closest("[data-ai-mixer-col-act]");
    if (col?.dataset.aiMixerCol) {
      const id = col.dataset.aiMixerCol;
      const items = (state.aiMixer.groups || {})[id] || [];
      if (col.dataset.aiMixerColAct === "all") items.forEach((clip) => state.aiMixer.selected.add(clip.id));
      else items.forEach((clip) => state.aiMixer.selected.delete(clip.id));
      paintAiMixer();
      return;
    }
    if (e.target.closest("[data-ai-mixer-preview-out]") && state.aiMixer.job?.id) {
      openVideoModal("文案剪辑成片", `/api/ai-mixer/jobs/${state.aiMixer.job.id}/media`);
    }
  });
  $("ai-mixer-again")?.addEventListener("click", () => {
    const btn = $("ai-mixer-again");
    setButtonBusy(btn, true, "开始中…");
    startAiMixer()
      .catch((err) => toast(err.message, "err"))
      .finally(() => {
        setButtonBusy(btn, false);
        syncAiMixerPrimary();
      });
  });
  $("ai-mixer-back")?.addEventListener("click", () => {
    api("/api/ai-mixer/reset", { method: "POST" })
      .then((job) => {
        state.aiMixer.job = job;
        paintAiMixer();
      })
      .catch((err) => toast(err.message, "err"));
  });
}

let doctorRenderSequence = 0;

function applyDoctorBoot(data, { preserveJob = false } = {}) {
  if (!data) return;
  if (data.settings) state.doctor.settings = data.settings;
  state.doctor.has_key = Boolean(data.has_key ?? state.doctor.settings?.has_key);
  state.doctor.has_tikhub = Boolean(data.has_tikhub ?? state.doctor.settings?.has_tikhub);
  if (data.ffmpeg != null) state.doctor.ffmpeg = Boolean(data.ffmpeg);
  if (Array.isArray(data.jobs)) state.doctor.jobs = data.jobs;
  if (data.job && !preserveJob) state.doctor.job = data.job;
}

async function loadDoctorBoot() {
  const jobAtRequest = state.doctor.job;
  const sequenceAtRequest = doctorRenderSequence;
  const data = await api("/api/doctor/bootstrap");
  applyDoctorBoot(data, { preserveJob: state.doctor.job !== jobAtRequest || sequenceAtRequest !== doctorRenderSequence });
  if (isDeskView()) renderDesk();
  return data;
}

async function renderDoctor(taskId = "") {
  const sequence = ++doctorRenderSequence;
  try {
    const data = await api("/api/doctor/bootstrap");
    if (sequence !== doctorRenderSequence) return;
    applyDoctorBoot(data);
    if (taskId) {
      const job = await api(`/api/doctor/jobs/${encodeURIComponent(taskId)}`);
      if (sequence !== doctorRenderSequence) return;
      state.doctor.forceIntake = false;
      state.doctor.job = job;
    }
    paintDoctor();
  } catch (err) {
    if (sequence === doctorRenderSequence) toast(err.message, "err");
  }
}

function doctorHasInput() {
  if (state.doctor.localPath) return true;
  return Boolean($("doctor-source")?.value.trim());
}

function doctorHasReport(job = state.doctor.job) {
  return job?.status === "done" && Boolean(job.report?.one_liner || (job.report?.beats || []).length);
}

function doctorShowingReport() {
  const job = state.doctor.job || {};
  if (state.doctor.forceIntake) return false;
  if (job.running || job.status === "queued" || job.status === "running") return false;
  return doctorHasReport(job);
}

function doctorShowingProgress() {
  const job = state.doctor.job || {};
  return Boolean(job.running || job.status === "queued" || job.status === "running");
}

function doctorStep() {
  if (doctorShowingReport()) return 3;
  if (doctorShowingProgress()) return 2;
  return 1;
}

function doctorList(items) {
  const rows = (items || []).map((item) => String(item || "").trim()).filter(Boolean);
  if (!rows.length) return "<p>暂无</p>";
  return `<ul>${rows.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`;
}

function doctorNeedsTikhub() {
  return !state.doctor.localPath && Boolean($("doctor-source")?.value.trim());
}

function doctorFmtCount(n) {
  const num = Number(n) || 0;
  if (num >= 10000) return `${(num / 10000).toFixed(1).replace(/\.0$/, "")}万`;
  return String(num);
}

function doctorReportHtml(job) {
  const report = job.report || {};
  const hook = report.hook || {};
  const stats = job.stats || {};
  const frames = (job.frames || []).map((frame) => `<figure>
      <img src="${esc(frame.url)}" alt="">
      <figcaption>${esc(formatSec(frame.t))}</figcaption>
    </figure>`).join("");
  const beats = (report.beats || []).map((beat) => `<li>
      <span>${esc(beat.t || "")}</span>
      <b>${esc(beat.name || "")}</b>
      <span>${esc(beat.note || "")}</span>
    </li>`).join("");
  const sell = report.sell;
  const sellHtml = sell
    ? `<div class="doctor-panel"><h4>带货结构</h4>
        <p><b>痛点</b>　${esc(sell.pain || "—")}</p>
        <p><b>方案</b>　${esc(sell.offer || "—")}</p>
        <p><b>实证</b>　${esc(sell.proof || "—")}</p>
        <p><b>利益</b>　${esc(sell.benefit || "—")}</p>
        <p><b>行动</b>　${esc(sell.cta || "—")}</p>
      </div>`
    : "";
  const meta = [job.author, job.title, job.duration ? formatSec(job.duration) : ""].filter(Boolean).join(" · ");
  const statBits = [
    Number(stats.play) ? `播放 ${doctorFmtCount(stats.play)}` : "",
    Number(stats.like) ? `赞 ${doctorFmtCount(stats.like)}` : "",
    Number(stats.comment) ? `评 ${doctorFmtCount(stats.comment)}` : "",
    Number(stats.share) ? `转发 ${doctorFmtCount(stats.share)}` : "",
  ].filter(Boolean);
  const statsHtml = statBits.length ? `<div class="doctor-stats">${statBits.map((item) => `<span>${esc(item)}</span>`).join("")}</div>` : "";
  const comments = (job.comments || []).filter((row) => String(row?.text || "").trim());
  const commentsHtml = comments.length
    ? `<div class="doctor-panel"><h4>热评</h4><ul class="doctor-comments">${comments.slice(0, 10).map((row) => `<li><b>${esc(row.user || "观众")}</b>　${esc(row.text)}</li>`).join("")}</ul></div>`
    : "";
  const audienceHtml = report.audience
    ? `<div class="doctor-panel"><h4>观众在意</h4><p>${esc(report.audience)}</p></div>`
    : "";
  return `<div class="doctor-report">
    <div class="doctor-hero">
      <p class="doctor-kicker">${esc([report.kind, hook.score ? `钩子 ${hook.score}/5` : ""].filter(Boolean).join(" · ") || "分析报告")}</p>
      <h4>${esc(report.one_liner || job.title || "分析完成")}</h4>
      ${meta ? `<p>${esc(meta)}</p>` : ""}
      ${statsHtml}
    </div>
    ${frames ? `<div class="doctor-frames">${frames}</div>` : ""}
    <div class="doctor-hook">
      <div class="doctor-panel"><h4>画面钩子</h4><p>${esc(hook.visual || "—")}</p></div>
      <div class="doctor-panel"><h4>花字 / 字幕</h4><p>${esc(hook.text || "—")}</p></div>
      <div class="doctor-panel"><h4>开口（推断）</h4><p>${esc(hook.voice || "—")}</p></div>
      <div class="doctor-panel"><h4>为什么继续看</h4><p>${esc(hook.story || "—")}</p></div>
    </div>
    <div class="doctor-panel">
      <h4>结构节拍</h4>
      ${beats ? `<ol class="doctor-beats">${beats}</ol>` : "<p>暂无</p>"}
    </div>
    ${sellHtml}
    ${audienceHtml}
    ${commentsHtml}
    <div class="doctor-triple">
      <div class="doctor-panel"><h4>可学</h4>${doctorList(report.learn)}</div>
      <div class="doctor-panel"><h4>不要照抄</h4>${doctorList(report.skip)}</div>
      <div class="doctor-panel"><h4>下一条怎么改</h4>${doctorList(report.next)}</div>
    </div>
  </div>`;
}

function doctorStageHtml() {
  const job = state.doctor.job || {};
  if (doctorShowingProgress()) {
    const pct = Math.max(4, Math.min(100, Number(job.percent || 4)));
    return `<div class="doctor-progress">
      <h3>${esc(job.message || "正在分析")}</h3>
      <p class="hint">${esc(job.title || "导入视频并提取关键帧")}</p>
      <div class="bar"><span style="width:${pct}%"></span></div>
    </div>`;
  }
  if (doctorShowingReport()) return doctorReportHtml(job);
  return "";
}

function applyDoctorSettings(settings) {
  state.doctor.settings = settings || {};
  state.doctor.has_key = Boolean(settings?.has_key);
  state.doctor.has_tikhub = Boolean(settings?.has_tikhub);
}

function fillDoctorSettings() {
  const settings = state.doctor.settings || {};
  const tikhub = $("doctor-tikhub-key");
  if (tikhub && tikhub !== document.activeElement) {
    tikhub.placeholder = settings.has_tikhub ? `已保存 ${settings.tikhub_key_mask || ""}`.trim() : "tk_…";
    if (!tikhub.value) tikhub.value = "";
  }
  const tikhubHint = $("doctor-tikhub-hint");
  if (tikhubHint) {
    tikhubHint.textContent = settings.has_tikhub
      ? "密钥已保存在本机，用于获取链接视频的数据。留空可保留原密钥。"
      : "用于获取链接视频的详情、评论与下载地址。可在 tikhub.io 创建密钥。";
  }
  const tikhubStatus = $("doctor-tikhub-status");
  if (tikhubStatus) {
    tikhubStatus.className = `status-chip ${settings.has_tikhub ? "on" : "off"}`;
    tikhubStatus.textContent = settings.has_tikhub ? "TikHub 已就绪" : "TikHub 未填写";
  }
  const key = $("doctor-api-key");
  if (key && key !== document.activeElement) {
    key.placeholder = settings.has_key ? `已保存 ${settings.api_key_mask || ""}`.trim() : "sk-…";
    if (!key.value) key.value = "";
  }
  const base = $("doctor-base-url");
  if (base && base !== document.activeElement) base.value = settings.base_url || "https://api.apimart.ai";
  const model = $("doctor-model");
  if (model && model !== document.activeElement) model.value = settings.model || "gemini-3.7-flash";
  const hint = $("doctor-key-hint");
  if (hint) {
    hint.textContent = settings.has_key
      ? "密钥已保存在本机，用于画面与结构分析。留空可保留原密钥。"
      : "用于画面与结构分析，请填写 Apimart 密钥。";
  }
  const status = $("doctor-gateway-status");
  if (status) {
    status.className = `status-chip ${settings.has_key ? "on" : "off"}`;
    status.textContent = settings.has_key ? "Apimart 已就绪" : "Apimart 未填写";
  }
}

async function saveDoctorTikhub() {
  const payload = {};
  const key = $("doctor-tikhub-key")?.value.trim();
  if (key) payload.tikhub_key = key;
  if (!payload.tikhub_key) {
    toast("请先填写 TikHub 密钥", "err");
    return;
  }
  applyDoctorSettings(await api("/api/doctor/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }));
  if ($("doctor-tikhub-key")) $("doctor-tikhub-key").value = "";
  fillDoctorSettings();
  toast("TikHub 密钥已保存");
}

async function saveDoctorGateway() {
  const payload = {
    base_url: $("doctor-base-url")?.value.trim() || "",
  };
  const key = $("doctor-api-key")?.value.trim();
  if (key) payload.api_key = key;
  applyDoctorSettings(await api("/api/doctor/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }));
  if ($("doctor-api-key")) $("doctor-api-key").value = "";
  fillDoctorSettings();
  toast("Apimart 密钥已保存");
}

async function saveDoctorModel() {
  applyDoctorSettings(await api("/api/doctor/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ model: $("doctor-model")?.value.trim() || "" }),
  }));
  fillDoctorSettings();
  toast("已保存");
}

function paintDoctor() {
  const job = state.doctor.job || {};
  const step = doctorStep();
  const showProgress = doctorShowingProgress();
  const showReport = doctorShowingReport();
  const showIntake = !showProgress && !showReport;
  const page = $("page-doctor");
  if (page) {
    page.classList.toggle("is-report", showReport);
    page.classList.toggle("is-progress", showProgress);
  }
  document.querySelectorAll("[data-doctor-step]").forEach((el) => {
    el.classList.toggle("on", Number(el.dataset.doctorStep) <= step);
  });
  if ($("doctor-stage-title")) {
    $("doctor-stage-title").textContent = showReport ? (job.report?.kind || "分析报告") : showProgress ? "分析中" : "导入视频";
  }
  if ($("doctor-stage-desc")) {
    $("doctor-stage-desc").textContent = showProgress
      ? (job.message || "正在导入并分析视频")
      : showReport
        ? (job.title || "视频结构分析")
        : "导入链接或本机视频，逐条分析内容与结构。";
  }
  const actions = $("doctor-stage-actions");
  if (actions) {
    const bits = [];
    if (showReport) bits.push(`<button type="button" class="btn outline sm" data-doctor-nav="intake">更换视频</button>`);
    if (showIntake && state.doctor.forceIntake && doctorHasReport(job)) {
      bits.push(`<button type="button" class="btn outline sm" data-doctor-nav="resume">查看报告</button>`);
    }
    actions.innerHTML = bits.join("");
  }
  $("doctor-intake")?.classList.toggle("hidden", !showIntake);
  const stage = $("doctor-stage");
  if (stage) {
    stage.classList.toggle("hidden", showIntake);
    stage.innerHTML = showIntake ? "" : doctorStageHtml();
  }
  const err = $("doctor-error");
  if (err) {
    const failed = showIntake && job.status === "failed" && job.error;
    err.classList.toggle("hidden", !failed);
    err.textContent = failed ? job.error : "";
  }
  const hasFile = Boolean(state.doctor.localPath);
  $("doctor-drop")?.classList.toggle("has-file", hasFile);
  $("doctor-drop-file")?.classList.toggle("hidden", !hasFile);
  if ($("doctor-local-name")) $("doctor-local-name").textContent = state.doctor.localName || state.doctor.localPath || "已选视频";
  const tikhubChip = $("doctor-tikhub-chip");
  if (tikhubChip) {
    tikhubChip.className = `status-chip ${state.doctor.has_tikhub ? "on" : "off"}`;
    tikhubChip.textContent = state.doctor.has_tikhub ? "链接服务已连接" : "链接服务未配置";
  }
  const apimartChip = $("doctor-apimart-chip");
  if (apimartChip) {
    apimartChip.className = `status-chip ${state.doctor.has_key ? "on" : "off"}`;
    apimartChip.textContent = state.doctor.has_key ? "分析服务已连接" : "分析服务未配置";
  }
  const readyHint = $("doctor-ready-hint");
  if (readyHint) {
    const model = state.doctor.settings?.model || "";
    if (!state.doctor.has_tikhub && !state.doctor.has_key) {
      readyHint.textContent = "请在设置中配置数据获取与画面分析服务。";
    } else if (!state.doctor.has_tikhub) {
      readyHint.textContent = "链接分析服务未配置。本机视频可直接分析。";
    } else if (!state.doctor.has_key) {
      readyHint.textContent = "画面分析服务未配置，请在设置中填写密钥。";
    } else {
      readyHint.textContent = model ? `分析模型 ${model}` : "分析服务已就绪。";
    }
  }
  const recent = $("doctor-recent");
  if (recent) {
    const rows = state.doctor.jobs || [];
    recent.innerHTML = rows.length
      ? rows.map((row) => `<button type="button" data-doctor-job="${esc(row.id)}" class="${row.id === job.id && !state.doctor.forceIntake ? "is-on" : ""}">
          <b>${esc(row.title || row.report?.one_liner || "未命名")}</b>
          <span>${esc(row.status === "done" ? (row.kind || "已完成") : row.status === "failed" ? "失败" : (row.message || "进行中"))}</span>
        </button>`).join("")
      : `<p class="hint">暂无分析记录</p>`;
  }
  syncDoctorPrimary();
  requestAnimationFrame(layoutDockScroll);
}

function doctorResetIntake() {
  state.doctor.forceIntake = true;
  state.doctor.localPath = "";
  state.doctor.localName = "";
  if ($("doctor-source")) $("doctor-source").value = "";
  paintDoctor();
  $("doctor-source")?.focus();
}

function syncDoctorPrimary() {
  const btn = $("doctor-primary");
  const hint = $("doctor-submit-hint");
  const keyBtn = $("doctor-goto-key");
  const back = $("doctor-back");
  keyBtn?.classList.toggle("hidden", Boolean(state.doctor.has_key && state.doctor.has_tikhub));
  if (!btn) return;
  const job = state.doctor.job || {};
  const showReport = doctorShowingReport();
  const canResume = Boolean(state.doctor.forceIntake && doctorHasReport(job));
  if (back) {
    if (showReport) {
      back.classList.remove("hidden");
      back.dataset.doctorNav = "intake";
      back.textContent = "更换视频";
    } else if (canResume) {
      back.classList.remove("hidden");
      back.dataset.doctorNav = "resume";
      back.textContent = "查看报告";
    } else {
      back.classList.add("hidden");
    }
  }
  if (doctorShowingProgress()) {
    btn.disabled = true;
    btn.dataset.doctorAct = "wait";
    btn.textContent = "分析中…";
    if (hint) hint.textContent = state.doctor.job?.message || "正在导入并分析视频";
    return;
  }
  if (showReport) {
    btn.disabled = false;
    btn.dataset.doctorAct = "next";
    btn.textContent = "分析下一条";
    if (hint) hint.textContent = "报告已保存，可在历史记录中查看。";
    return;
  }
  if (!state.doctor.has_key) {
    btn.disabled = true;
    btn.dataset.doctorAct = "key";
    btn.textContent = "配置分析服务";
    if (hint) hint.textContent = "请在视频分析设置中配置画面分析服务。";
    return;
  }
  if (!state.doctor.ffmpeg) {
    btn.disabled = true;
    btn.dataset.doctorAct = "ffmpeg";
    btn.textContent = "未找到 ffmpeg";
    if (hint) hint.textContent = "抽关键帧需要本机已安装 ffmpeg";
    return;
  }
  if (!doctorHasInput()) {
    btn.disabled = true;
    btn.dataset.doctorAct = "need";
    btn.textContent = "开始分析";
    if (hint) {
      hint.textContent = state.doctor.has_tikhub
        ? "粘贴分享链接，或选择本机视频"
        : "粘贴分享链接或选择本机视频。链接分析需配置数据服务。";
    }
    return;
  }
  if (doctorNeedsTikhub() && !state.doctor.has_tikhub) {
    btn.disabled = true;
    btn.dataset.doctorAct = "key";
    btn.textContent = "配置链接服务";
    if (hint) hint.textContent = "请在设置中配置链接数据服务。";
    return;
  }
  btn.disabled = false;
  btn.dataset.doctorAct = "start";
  btn.textContent = "开始分析";
  if (hint) {
    hint.textContent = state.doctor.localPath ? "分析所选本机视频" : "获取视频详情与评论后，分析画面与内容。";
  }
}

async function startDoctor() {
  if (state.doctor.job?.running) return;
  state.doctor.forceIntake = false;
  const job = await api("/api/doctor/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      text: $("doctor-source")?.value.trim() || "",
      path: state.doctor.localPath || "",
    }),
  });
  state.doctor.job = job;
  if (job?.id) {
    const jobs = (state.doctor.jobs || []).filter((row) => row.id !== job.id);
    jobs.unshift(job);
    state.doctor.jobs = jobs;
  }
  paintDoctor();
}

async function pickDoctorVideo() {
  const data = await api("/api/doctor/pick-video", { method: "POST" });
  if (data.cancelled) return;
  state.doctor.localPath = data.path || "";
  state.doctor.localName = data.name || data.path || "";
  paintDoctor();
}

async function openDoctorJob(jobId) {
  const sequence = ++doctorRenderSequence;
  const job = await api(`/api/doctor/jobs/${encodeURIComponent(jobId)}`);
  if (sequence !== doctorRenderSequence) return;
  state.doctor.forceIntake = false;
  state.doctor.job = job;
  paintDoctor();
}

let canvasPointer = null;
let canvasSaveTimer = 0;
let canvasBootSeq = 0;
let canvasHistory = [];
let canvasFuture = [];
let canvasPickerMode = "";

function canvasCatalogModels(kind) {
  const rows = canvasCatalogRows(state.canvas.settings);
  return rows.filter((row) => row.available && (row.kinds || []).includes(kind)).map((row) => row.id);
}

function fillCanvasModels() {
  const imageSel = $("canvas-image-model");
  const videoSel = $("canvas-video-model");
  const settings = state.canvas.settings || {};
  const models = settings.models || {};
  if (imageSel) {
    const current = state.canvas.imageModel || models.image || "";
    const list = canvasCatalogModels("image");
    imageSel.innerHTML = `<option value="">选择图像模型</option>` + list.map((name) => `<option value="${esc(name)}">${esc(name)}</option>`).join("");
    if (current && !list.includes(current)) {
      const opt = document.createElement("option");
      opt.value = current;
      opt.textContent = `${current}（当前不可用）`;
      imageSel.appendChild(opt);
    }
    imageSel.value = current;
  }
  if (videoSel) {
    const current = state.canvas.videoModel || models.video || "";
    const list = canvasCatalogModels("video");
    videoSel.innerHTML = `<option value="">选择视频模型</option>` + list.map((name) => `<option value="${esc(name)}">${esc(name)}</option>`).join("");
    if (current && !list.includes(current)) {
      const opt = document.createElement("option");
      opt.value = current;
      opt.textContent = `${current}（当前不可用）`;
      videoSel.appendChild(opt);
    }
    videoSel.value = current;
  }
}

const CANVAS_NODE_LABEL = {
  text: "文本生成",
  image: "图片生成",
  video: "视频生成",
  audio: "音频参考",
  panorama: "全景图",
  director: "3D 导演台",
  config: "配置节点",
};
const CANVAS_NODE_SIZE = {
  text: { w: 280, h: 120 },
  image: { w: 280, h: 240 },
  video: { w: 320, h: 200 },
  audio: { w: 280, h: 96 },
  panorama: { w: 420, h: 180 },
  director: { w: 300, h: 220 },
  config: { w: 280, h: 180 },
};
const CANVAS_STYLES = ["水墨纸本，留白，墨色线条", "真人实拍，自然光", "干净电商静物，浅色背景"];

function canvasState() {
  if (!state.canvas.imageRefs) state.canvas.imageRefs = [];
  if (!state.canvas.videoRefs) state.canvas.videoRefs = [];
  if (!state.canvas.videoClips) state.canvas.videoClips = [];
  if (!state.canvas.selectedJobs) state.canvas.selectedJobs = [];
  if (!state.canvas.prompts) state.canvas.prompts = [];
  if (!state.canvas.assets) state.canvas.assets = [];
  if (!state.canvas.categories) state.canvas.categories = [];
  if (!state.canvas.imageQuality) state.canvas.imageQuality = "auto";
  if (!state.canvas.imageApi) state.canvas.imageApi = "images";
  if (!state.canvas.imageCount) state.canvas.imageCount = 1;
  if (!state.canvas.videoCount) state.canvas.videoCount = 1;
  if (!state.canvas.videoSize) state.canvas.videoSize = "16:9";
  if (!state.canvas.resultMode) state.canvas.resultMode = "all";
  if (!state.canvas.layout) state.canvas.layout = "side";
  return state.canvas;
}

function applyCanvasBoot(data, { layout = true } = {}) {
  if (!data) return;
  const box = canvasState();
  box.settings = data.settings || box.settings;
  box.stats = data.stats || box.stats || {};
  box.boards = data.boards || [];
  box.images = data.images || [];
  box.videos = data.videos || [];
  if (data.prompts) box.prompts = data.prompts;
  if (data.assets) box.assets = data.assets;
  if (data.categories) box.categories = data.categories;
  if (!data.board) return;
  if (layout) {
    if (canvasPointer && data.board.id === box.board?.id) {
      mergeCanvasBoard(data.board);
      return;
    }
    box.board = data.board;
    box.boardId = data.board.id || "";
    return;
  }
  if (box.board?.id === data.board.id) mergeCanvasBoard(data.board);
}

function mergeCanvasBoard(next) {
  const live = state.canvas.board;
  if (!live) {
    state.canvas.board = next;
    state.canvas.boardId = next.id || "";
    return;
  }
  const incoming = Object.fromEntries((next.nodes || []).map((node) => [node.id, node]));
  (live.nodes || []).forEach((node) => {
    const fresh = incoming[node.id];
    if (!fresh) return;
    node.asset_id = fresh.asset_id;
    node.url = fresh.url;
  });
  live.edges = next.edges || live.edges;
}

const CANVAS_APP_ROUTES = {
  canvas: "/canvas",
  "canvas-edit": "/canvas",
  "canvas-image": "/image",
  "canvas-video": "/video",
};
const CANVAS_EMBED_REV = "737";

let canvasHostTimer = 0;
let canvasHostUrl = "";
let canvasHostTick = 0;
let canvasFrameBound = false;
let canvasBootPromise = null;

function canvasFrameSrc(path = canvasAppPath()) {
  const base = `${canvasHostUrl}${path || "/canvas"}`;
  return `${base}${base.includes("?") ? "&" : "?"}embed=1&v=${CANVAS_EMBED_REV}`;
}

function canvasAppPath(view = state.view) {
  return CANVAS_APP_ROUTES[view] || "/canvas";
}

function stopCanvasHostPoll() {
  canvasHostTick += 1;
  if (canvasHostTimer) {
    clearTimeout(canvasHostTimer);
    canvasHostTimer = 0;
  }
}

function bindCanvasFrame() {
  const frame = $("canvas-frame");
  if (!frame || canvasFrameBound) return frame;
  canvasFrameBound = true;
  frame.addEventListener("load", () => {
    if (!frame.getAttribute("src")) return;
    frame.dataset.ready = "1";
    frame.classList.remove("hidden");
    if (isCanvasHostView()) $("canvas-host-status")?.classList.add("hidden");
  });
  return frame;
}

function showCanvasFrame(path = canvasAppPath()) {
  const frame = bindCanvasFrame();
  const statusEl = $("canvas-host-status");
  if (!frame || !canvasHostUrl) return false;
  const next = canvasFrameSrc(path);
  if (frame.getAttribute("src") !== next) {
    frame.src = next;
    frame.dataset.ready = "0";
  }
  frame.dataset.path = path;
  frame.dataset.rev = CANVAS_EMBED_REV;
  frame.classList.remove("hidden");
  if (frame.dataset.ready === "1") statusEl?.classList.add("hidden");
  return frame.dataset.ready === "1";
}

function renderCanvas() {
  if (!canvasEnabled()) return;
  const statusEl = $("canvas-host-status");
  const frame = bindCanvasFrame();
  if (!statusEl || !frame) return;
  const path = canvasAppPath();
  if (showCanvasFrame(path)) return;
  statusEl.classList.remove("hidden");
  if (!statusEl.textContent) statusEl.textContent = "正在打开画布…";
  if (canvasHostTimer) return;
  const tickId = ++canvasHostTick;
  let started = false;
  const tick = async () => {
    if (tickId !== canvasHostTick) return;
    try {
      const data = await api(started ? "/api/canvas/host" : "/api/canvas/host?start=1");
      started = true;
      if (tickId !== canvasHostTick) return;
      if (data.error) {
        statusEl.textContent = data.error;
        statusEl.classList.add("is-error");
        canvasHostTimer = setTimeout(tick, 1600);
        return;
      }
      statusEl.classList.remove("is-error");
      if (data.url) canvasHostUrl = String(data.url).replace(/\/$/, "");
      const message = data.ready
        ? (data.message || "画布已就绪")
        : (data.message && data.message !== "无限画布已就绪" ? data.message : "正在打开画布…");
      statusEl.textContent = message;
      if (canvasHostUrl && showCanvasFrame(path) && data.ready) {
        canvasHostTimer = 0;
        return;
      }
    } catch (err) {
      if (tickId !== canvasHostTick) return;
      statusEl.textContent = err.message || "启动失败";
    }
    canvasHostTimer = setTimeout(tick, 400);
  };
  tick();
}

function loadCanvasBoot() {
  if (!canvasEnabled()) return Promise.resolve({ ready: false, enabled: false });
  bindCanvasFrame();
  if (canvasBootPromise) return canvasBootPromise;
  canvasBootPromise = api("/api/canvas/host?start=1")
    .then((data) => {
      if (data?.url) {
        canvasHostUrl = String(data.url).replace(/\/$/, "");
        showCanvasFrame(canvasAppPath(state.view));
      }
      return data;
    })
    .catch((err) => {
      canvasBootPromise = null;
      throw err;
    });
  return canvasBootPromise;
}

function canvasBusy() {
  const rows = [...(state.canvas.images || []), ...(state.canvas.videos || [])];
  return rows.some((row) => row.status === "pending" || row.status === "running");
}

function canvasJobSize(job) {
  if (job?.kind === "video") return { w: 320, h: 180 };
  if (job?.size === "16:9" || job?.size === "21:9") return { w: 320, h: 180 };
  if (job?.size === "9:16" || job?.size === "3:4") return { w: 180, h: 320 };
  return { w: 280, h: 280 };
}

function canvasLayoutPayload() {
  const board = state.canvas.board || {};
  return {
    pan_x: board.pan_x || 0,
    pan_y: board.pan_y || 0,
    zoom: board.zoom || 1,
    nodes: (board.nodes || []).map((node) => ({
      id: node.id,
      kind: node.kind,
      title: node.title || "",
      x: node.x,
      y: node.y,
      w: node.w,
      h: node.h,
      text: node.text || "",
      asset_id: node.asset_id || "",
      meta: node.meta || {},
    })),
    edges: (board.edges || []).map((edge) => ({
      id: edge.id,
      from: edge.from,
      to: edge.to,
    })),
  };
}

function canvasSnapshotText() {
  return JSON.stringify(canvasLayoutPayload());
}

function pushCanvasHistory() {
  const snap = canvasSnapshotText();
  if (canvasHistory[canvasHistory.length - 1] === snap) return;
  canvasHistory.push(snap);
  if (canvasHistory.length > 50) canvasHistory.shift();
  canvasFuture = [];
}

function applyCanvasSnapshot(snap) {
  if (!state.canvas.board || !snap) return;
  const data = JSON.parse(snap);
  state.canvas.board.pan_x = data.pan_x;
  state.canvas.board.pan_y = data.pan_y;
  state.canvas.board.zoom = data.zoom;
  state.canvas.board.nodes = data.nodes || [];
  state.canvas.board.edges = data.edges || [];
  paintCanvasWorld();
  paintCanvasElements();
  scheduleCanvasSave();
}

function undoCanvas() {
  if (canvasHistory.length < 2) {
    toast("没有可撤销的步骤");
    return;
  }
  const current = canvasHistory.pop();
  canvasFuture.push(current);
  applyCanvasSnapshot(canvasHistory[canvasHistory.length - 1]);
}

function redoCanvas() {
  const snap = canvasFuture.pop();
  if (!snap) {
    toast("没有可重做的步骤");
    return;
  }
  canvasHistory.push(snap);
  applyCanvasSnapshot(snap);
}

function scheduleCanvasSave() {
  clearTimeout(canvasSaveTimer);
  canvasSaveTimer = setTimeout(() => {
    saveCanvasLayout().catch(() => {});
  }, 400);
}

async function saveCanvasLayout() {
  const board = state.canvas.board;
  if (!board?.id || canvasPointer) return;
  const data = await api(`/api/canvas/boards/${encodeURIComponent(board.id)}/save`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(canvasLayoutPayload()),
  });
  applyCanvasBoot(data, { layout: false });
}

function canvasTransform() {
  const board = state.canvas.board || {};
  const world = $("canvas-world");
  if (world) world.style.transform = `translate(${Number(board.pan_x) || 0}px, ${Number(board.pan_y) || 0}px) scale(${Number(board.zoom) || 1})`;
  const label = $("canvas-zoom-label");
  const range = $("canvas-zoom-range");
  const pct = Math.round((Number(board.zoom) || 1) * 100);
  if (label) label.textContent = `${pct}%`;
  if (range && document.activeElement !== range) range.value = String(pct);
}

function canvasEditingWorld() {
  const el = document.activeElement;
  if (!el) return false;
  return Boolean(el.closest?.("#canvas-world") && (el.matches("textarea, input, select, [contenteditable='true']") || el.classList.contains("canvas-node-text")));
}

function canvasNodePorts() {
  return `<span class="canvas-port in" data-port="in"></span><span class="canvas-port out" data-port="out"></span>`;
}

function canvasNodeMarkup(node, selected) {
  const on = node.id === selected ? " is-on" : "";
  const kind = node.kind || "image";
  const style = `left:${Number(node.x) || 0}px;top:${Number(node.y) || 0}px;width:${Number(node.w) || 240}px;height:${Number(node.h) || 80}px`;
  const label = CANVAS_NODE_LABEL[kind] || "节点";
  const bar = `<header class="canvas-node-bar"><span>${esc(label)}</span></header>`;
  const ports = canvasNodePorts();
  const meta = node.meta || {};
  if (kind === "text") {
    return `<article class="canvas-node is-text${on}" data-node="${esc(node.id)}" style="${style}">${ports}${bar}<div class="canvas-node-text">${esc(node.text || "双击改字")}</div></article>`;
  }
  if (kind === "audio") {
    const media = node.url ? `<audio src="${esc(node.url)}" controls></audio>` : `<p class="hint tight">暂无音频</p>`;
    return `<article class="canvas-node is-audio${on}" data-node="${esc(node.id)}" style="${style}">${ports}${bar}<div class="canvas-node-body">${media}</div></article>`;
  }
  if (kind === "config") {
    return `<article class="canvas-node is-config${on}" data-node="${esc(node.id)}" style="${style}">${ports}${bar}
      <div class="canvas-node-body">
        <label>模型<input class="input" data-node-field="model" value="${esc(meta.model || "")}" placeholder="从目录确认的 model ID"></label>
        <label>比例<input class="input" data-node-field="size" value="${esc(meta.size || "")}" placeholder="以目录为准"></label>
        <label>质量<input class="input" data-node-field="quality" value="${esc(meta.quality || "")}" placeholder="以目录为准"></label>
      </div></article>`;
  }
  if (kind === "director") {
    return `<article class="canvas-node is-director${on}" data-node="${esc(node.id)}" style="${style}">${ports}${bar}
      <div class="canvas-node-body">
        <input class="input" data-node-field="camera" value="${esc(meta.camera || "")}" placeholder="机位，例如侧面平视">
        <input class="input" data-node-field="lens" value="${esc(meta.lens || "")}" placeholder="镜头 / 焦距">
        <textarea class="input" data-node-prompt rows="2" placeholder="场面和动作">${esc(node.text || "")}</textarea>
        <button type="button" class="btn ink sm" data-node-run="image">生成图像</button>
      </div></article>`;
  }
  const media = node.url
    ? (kind === "video" ? `<video src="${esc(node.url)}" muted loop playsinline></video>` : `<img src="${esc(node.url)}" alt="" draggable="false">`)
    : `<div class="canvas-node-empty">暂无结果</div>`;
  const runKind = kind === "video" ? "video" : "image";
  return `<article class="canvas-node is-${esc(kind)}${on}" data-node="${esc(node.id)}" style="${style}">${ports}${bar}
    <div class="canvas-node-body">
      <textarea class="input" data-node-prompt rows="2" placeholder="提示词">${esc(node.text || "")}</textarea>
      <button type="button" class="btn ink sm" data-node-run="${runKind}">生成</button>
      <div class="canvas-node-media">${media}</div>
    </div></article>`;
}

function paintCanvasWorld() {
  const world = $("canvas-world");
  if (!world) return;
  if (canvasPointer) return;
  if (canvasEditingWorld()) return;
  const board = state.canvas.board || { nodes: [], edges: [] };
  const selected = state.canvas.selectedId;
  const nodes = board.nodes || [];
  const byId = Object.fromEntries(nodes.map((node) => [node.id, node]));
  const wires = (board.edges || []).map((edge) => {
    const a = byId[edge.from];
    const b = byId[edge.to];
    if (!a || !b) return "";
    const x1 = Number(a.x) + Number(a.w || 240);
    const y1 = Number(a.y) + Number(a.h || 80) / 2;
    const x2 = Number(b.x);
    const y2 = Number(b.y) + Number(b.h || 80) / 2;
    const c = Math.max(48, Math.abs(x2 - x1) * 0.45);
    return `<path d="M ${x1} ${y1} C ${x1 + c} ${y1}, ${x2 - c} ${y2}, ${x2} ${y2}" data-edge="${esc(edge.id)}"></path>`;
  }).join("");
  world.innerHTML = `<svg class="canvas-wires" aria-hidden="true">${wires}</svg>${nodes.map((node) => canvasNodeMarkup(node, selected)).join("")}`;
  canvasTransform();
}

function paintCanvasElements() {
  const box = $("canvas-el-list");
  const board = state.canvas.board || { nodes: [] };
  const nodes = board.nodes || [];
  if ($("canvas-el-count")) $("canvas-el-count").textContent = String(nodes.length);
  if ($("canvas-edit-title")) $("canvas-edit-title").textContent = board.name || "画布";
  if (!box) return;
  const q = ($("canvas-el-search")?.value || "").trim().toLowerCase();
  const filter = $("canvas-el-filter")?.value || "";
  const rows = nodes.filter((node) => {
    if (filter && node.kind !== filter) return false;
    if (!q) return true;
    const hay = `${CANVAS_NODE_LABEL[node.kind] || ""} ${node.text || ""} ${node.title || ""}`.toLowerCase();
    return hay.includes(q);
  });
  box.innerHTML = rows.length
    ? rows.map((node) => `<button type="button" class="canvas-el-item ${node.id === state.canvas.selectedId ? "is-on" : ""}" data-canvas-el="${esc(node.id)}"><b>${esc(CANVAS_NODE_LABEL[node.kind] || node.kind)}</b><span>${esc((node.text || "未写内容").slice(0, 24))}</span></button>`).join("")
    : `<p class="hint tight">暂无节点。可添加素材与生成节点。</p>`;
}

function selectCanvasNode(id) {
  state.canvas.selectedId = id || "";
  document.querySelectorAll("#canvas-world .canvas-node").forEach((el) => {
    el.classList.toggle("is-on", el.dataset.node === id);
  });
  document.querySelectorAll("#canvas-el-list .canvas-el-item").forEach((el) => {
    el.classList.toggle("is-on", el.dataset.canvasEl === id);
  });
}

function canvasNodeOnPaper(node, paper, board) {
  const zoom = Number(board.zoom) || 1;
  const left = (Number(board.pan_x) || 0) + (Number(node.x) || 0) * zoom;
  const top = (Number(board.pan_y) || 0) + (Number(node.y) || 0) * zoom;
  const right = left + (Number(node.w) || 240) * zoom;
  const bottom = top + (Number(node.h) || 80) * zoom;
  return right > 16 && bottom > 16 && left < paper.clientWidth - 16 && top < paper.clientHeight - 16;
}

function ensureCanvasInView() {
  const paper = $("canvas-paper");
  const board = state.canvas.board;
  if (!paper || paper.clientWidth < 40 || !board || !(board.nodes || []).length) return;
  if (!(board.nodes || []).some((node) => canvasNodeOnPaper(node, paper, board))) fitCanvasView();
}

function zoomCanvas(factor) {
  const paper = $("canvas-paper");
  const board = state.canvas.board;
  if (!paper || !board) return;
  const zoom = Number(board.zoom) || 1;
  const next = Math.max(0.2, Math.min(2.5, zoom * factor));
  const cx = paper.clientWidth / 2;
  const cy = paper.clientHeight / 2;
  const wx = (cx - (Number(board.pan_x) || 0)) / zoom;
  const wy = (cy - (Number(board.pan_y) || 0)) / zoom;
  board.zoom = next;
  board.pan_x = cx - wx * next;
  board.pan_y = cy - wy * next;
  canvasTransform();
  scheduleCanvasSave();
}

function setCanvasZoomPct(pct) {
  const board = state.canvas.board;
  const paper = $("canvas-paper");
  if (!board || !paper) return;
  const zoom = Number(board.zoom) || 1;
  const next = Math.max(0.2, Math.min(2.5, Number(pct) / 100));
  const cx = paper.clientWidth / 2;
  const cy = paper.clientHeight / 2;
  const wx = (cx - (Number(board.pan_x) || 0)) / zoom;
  const wy = (cy - (Number(board.pan_y) || 0)) / zoom;
  board.zoom = next;
  board.pan_x = cx - wx * next;
  board.pan_y = cy - wy * next;
  canvasTransform();
  scheduleCanvasSave();
}

function paintCanvasKey(id, kind) {
  const box = $(id);
  if (!box) return;
  if (box.contains(document.activeElement) && document.activeElement.matches("input")) return;
  const settings = state.canvas.settings || {};
  const models = settings.models || {};
  const model = kind === "video" ? (models.video || "") : (models.image || "");
  if (settings.has_key && settings.confirmed && model) {
    box.innerHTML = `<div class="status-chip on">youkou 已确认</div><p class="hint tight">当前模型 ${esc(model)}</p>`;
    return;
  }
  if (settings.has_key) {
    box.innerHTML = `<div class="status-chip off">密钥已保存，待选择模型</div><p class="hint tight">在画布设置中同步目录并选择模型。</p>`;
    return;
  }
  box.innerHTML = `<p class="hint tight">请在画布设置中配置服务密钥。</p>
    <input class="input" data-canvas-key="${kind}" type="password" autocomplete="off" placeholder="sk-…" />
    <div class="row"><button type="button" class="btn ink sm" data-canvas-save-key="${kind}">保存密钥</button></div>`;
}

function canvasStamp(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  const h = String(d.getHours()).padStart(2, "0");
  const min = String(d.getMinutes()).padStart(2, "0");
  return `更新于 ${m}/${day} ${h}:${min}`;
}

function canvasJobCard(job) {
  const busy = job.status === "pending" || job.status === "running";
  const fail = job.status === "failed";
  const extra = job.kind === "video" ? " is-video" : "";
  const stateCls = busy ? " is-busy" : fail ? " is-fail" : "";
  const on = (state.canvas.selectedJobs || []).includes(job.id) ? " is-picked" : "";
  let media = esc(busy ? (job.message || "生成中") : (fail ? (job.message || "失败") : "没有文件"));
  if (job.url && job.kind === "video") media = `<video src="${esc(job.url)}" muted></video>`;
  else if (job.url) media = `<img src="${esc(job.url)}" alt="">`;
  const place = job.url ? `<button type="button" class="btn ink sm" data-canvas-place="${esc(job.id)}">放到画布</button>` : "";
  const preview = job.url && job.kind === "video" ? `<button type="button" class="btn outline sm" data-canvas-preview="${esc(job.url)}">预览</button>` : "";
  return `<article class="canvas-card${extra}${stateCls}${on}">
    <label class="canvas-check"><input type="checkbox" data-canvas-job-pick="${esc(job.id)}" ${on ? "checked" : ""}></label>
    <div class="canvas-thumb">${media}</div>
    <div>
      <p>${esc(job.prompt || "")}</p>
      <div class="canvas-tools">${place}${preview}<button type="button" class="btn danger-text sm" data-canvas-job-del="${esc(job.id)}">删除</button></div>
    </div>
  </article>`;
}

function paintCanvasRefs(kind) {
  const refs = kind === "video" ? (state.canvas.videoRefs || []) : (state.canvas.imageRefs || []);
  const box = $(kind === "video" ? "canvas-video-refs" : "canvas-image-refs");
  const count = $(kind === "video" ? "canvas-video-ref-count" : "canvas-image-ref-count");
  if (count) count.textContent = String(refs.length);
  if (!box) return;
  if (!refs.length) {
    box.textContent = kind === "video" ? "暂无参考图，最多 9 张" : "暂无参考图";
    return;
  }
  box.innerHTML = `<div class="canvas-ref-row">${refs.map((item, index) => `<span class="canvas-ref-chip"><img src="${esc(item.preview || item.url || "")}" alt=""><button type="button" class="btn outline sm" data-canvas-ref-del="${kind}:${index}">去掉</button></span>`).join("")}</div>`;
}

function paintCanvasClips() {
  const clips = state.canvas.videoClips || [];
  if ($("canvas-video-clip-count")) $("canvas-video-clip-count").textContent = String(clips.length);
  const box = $("canvas-video-clips");
  if (!box) return;
  if (!clips.length) {
    box.textContent = "暂无参考视频，最多 3 条";
    return;
  }
  box.innerHTML = `<div class="canvas-ref-row">${clips.map((item, index) => `<span class="canvas-ref-chip is-video">${esc(item.name || "视频")}<button type="button" class="btn outline sm" data-canvas-clip-del="${index}">去掉</button></span>`).join("")}</div>`;
}

function paintCanvasLibrary() {
  const boards = state.canvas.boards || [];
  if ($("canvas-board-count")) $("canvas-board-count").textContent = String(boards.length);
  const grid = $("canvas-lib-grid");
  if (!grid) return;
  if (!boards.length) {
    grid.innerHTML = `<div class="canvas-empty"><p>暂无画布，可新建画布。</p></div>`;
    return;
  }
  grid.innerHTML = boards.map((item) => `<article class="canvas-lib-card">
    <button type="button" class="canvas-lib-open" data-canvas-open="${esc(item.id)}">
      <b>${esc(item.name || "画布")}</b>
      <span>${item.nodes || 0} 个节点 · ${item.edges || 0} 条连线</span>
      <em>${esc(canvasStamp(item.updated_at))}</em>
    </button>
    <div class="canvas-tools">
      <button type="button" class="btn outline sm" data-canvas-export="${esc(item.id)}">导出</button>
      <button type="button" class="btn ink sm" data-canvas-open="${esc(item.id)}">打开</button>
      <button type="button" class="btn danger-text sm" data-canvas-board-del="${esc(item.id)}">删除</button>
    </div>
  </article>`).join("");
}

function paintCanvasPrompts() {
  const rows = state.canvas.prompts || [];
  if ($("canvas-prompt-count")) $("canvas-prompt-count").textContent = String(rows.length);
  const box = $("canvas-prompt-list");
  if (!box) return;
  box.innerHTML = rows.length
    ? rows.map((row) => `<article class="canvas-prompt-card"><b>${esc(row.title || "未命名")}</b><p>${esc(row.body || "")}</p><div class="row"><button type="button" class="btn ink sm" data-canvas-use-prompt="${esc(row.id)}">使用</button><button type="button" class="text-btn" data-canvas-del-prompt="${esc(row.id)}">删除</button></div></article>`).join("")
    : `<p class="hint">暂无提示词，可添加常用提示词。</p>`;
}

function paintCanvasAssets() {
  const rows = state.canvas.assets || [];
  if ($("canvas-asset-count")) $("canvas-asset-count").textContent = String(rows.length);
  const box = $("canvas-asset-grid");
  if (!box) return;
  box.innerHTML = rows.length
    ? rows.map((item) => `<article class="canvas-card ${item.kind === "video" ? "is-video" : ""}">
        <div class="canvas-thumb">${item.kind === "video" ? `<video src="${esc(item.url)}" muted></video>` : item.kind === "audio" ? "音频" : `<img src="${esc(item.url)}" alt="">`}</div>
        <div><p>${esc(item.prompt || item.kind)}</p><div class="row"><button type="button" class="btn ink sm" data-canvas-asset-place="${esc(item.id)}" data-kind="${esc(item.kind)}">放到画布</button></div></div>
      </article>`).join("")
    : `<p class="hint">暂无素材。上传素材或完成生成后将显示在此处。</p>`;
}

function groupedCanvasJobs(jobs) {
  if (state.canvas.resultMode !== "category") return { "": jobs };
  const groups = {};
  const cats = state.canvas.categories || [];
  const names = Object.fromEntries(cats.map((row) => [row.id, row.name]));
  jobs.forEach((job) => {
    const key = job.category && names[job.category] ? job.category : "";
    const label = key ? names[key] : "未分类";
    if (!groups[label]) groups[label] = [];
    groups[label].push(job);
  });
  return groups;
}

function paintCanvasHistory() {
  canvasState();
  paintCanvasKey("canvas-image-key", "image");
  paintCanvasKey("canvas-video-key", "video");
  fillCanvasModels();
  document.querySelectorAll("#canvas-image-size [data-canvas-size]").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.canvasSize === (state.canvas.imageSize || "1:1"));
  });
  document.querySelectorAll("#canvas-image-quality [data-canvas-quality]").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.canvasQuality === (state.canvas.imageQuality || "auto"));
  });
  document.querySelectorAll("#canvas-image-api [data-canvas-api]").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.canvasApi === (state.canvas.imageApi || "images"));
  });
  document.querySelectorAll("#canvas-image-count-btns [data-canvas-count]").forEach((btn) => {
    btn.classList.toggle("on", Number(btn.dataset.canvasCount) === Number(state.canvas.imageCount || 1));
  });
  document.querySelectorAll("#canvas-video-duration [data-canvas-duration]").forEach((btn) => {
    btn.classList.toggle("on", Number(btn.dataset.canvasDuration) === Number(state.canvas.videoDuration || 10));
  });
  document.querySelectorAll("#canvas-video-size [data-canvas-vsize]").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.canvasVsize === (state.canvas.videoSize || "16:9"));
  });
  document.querySelectorAll("#canvas-video-count-btns [data-canvas-vcount]").forEach((btn) => {
    btn.classList.toggle("on", Number(btn.dataset.canvasVcount) === Number(state.canvas.videoCount || 1));
  });
  document.querySelectorAll("[data-canvas-layout]").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.canvasLayout === (state.canvas.layout || "side"));
  });
  document.querySelectorAll("[data-canvas-result-mode]").forEach((btn) => {
    btn.classList.toggle("is-on", btn.dataset.canvasResultMode === (state.canvas.resultMode || "all"));
  });
  $("canvas-image-work")?.classList.toggle("is-bottom", state.canvas.layout === "bottom");
  $("canvas-video-work")?.classList.toggle("is-bottom", state.canvas.layout === "bottom");
  paintCanvasRefs("image");
  paintCanvasRefs("video");
  paintCanvasClips();
  const images = state.canvas.images || [];
  const videos = state.canvas.videos || [];
  if ($("canvas-image-count")) $("canvas-image-count").textContent = String(images.length);
  if ($("canvas-video-count")) $("canvas-video-count").textContent = String(videos.length);
  if ($("canvas-image-list")) {
    if (!images.length) {
      $("canvas-image-list").innerHTML = `<div class="canvas-empty"><p>暂无图像</p></div>`;
    } else {
      const groups = groupedCanvasJobs(images);
      $("canvas-image-list").innerHTML = Object.entries(groups).map(([label, rows]) => {
        const head = state.canvas.resultMode === "category" ? `<h4 class="canvas-cat">${esc(label)}</h4>` : "";
        return `${head}<div class="canvas-grid">${rows.map(canvasJobCard).join("")}</div>`;
      }).join("");
    }
  }
  if ($("canvas-video-list")) {
    $("canvas-video-list").innerHTML = videos.length
      ? videos.map(canvasJobCard).join("")
      : `<div class="canvas-empty"><p>暂无视频</p></div>`;
  }
  const settings = state.canvas.settings || {};
  if ($("canvas-image-hint")) $("canvas-image-hint").textContent = settings.has_key ? "生成结果可添加至画布。" : "配置服务密钥后可生成。";
  if ($("canvas-video-hint")) $("canvas-video-hint").textContent = settings.has_key ? "生成结果可添加至画布。" : "配置服务密钥后可生成。";
}

function paintCanvas() {
  paintCanvasLibrary();
  paintCanvasWorld();
  paintCanvasElements();
  paintCanvasHistory();
  if (state.view === "canvas-edit" && state.canvas.board && canvasHistory.length === 0) {
    canvasHistory = [canvasSnapshotText()];
  }
}

function canvasWorldPoint(event) {
  const paper = $("canvas-paper");
  const board = state.canvas.board || { pan_x: 0, pan_y: 0, zoom: 1 };
  const rect = paper.getBoundingClientRect();
  const zoom = Number(board.zoom) || 1;
  return {
    x: (event.clientX - rect.left - (Number(board.pan_x) || 0)) / zoom,
    y: (event.clientY - rect.top - (Number(board.pan_y) || 0)) / zoom,
  };
}

function canvasViewportCenter(width, height) {
  const paper = $("canvas-paper");
  const board = state.canvas.board || { pan_x: 48, pan_y: 48, zoom: 1 };
  const zoom = Number(board.zoom) || 1;
  const pw = paper?.clientWidth || 0;
  const ph = paper?.clientHeight || 0;
  if (pw < 40 || ph < 40) return { x: 80, y: 80 };
  return {
    x: (pw / 2 - (Number(board.pan_x) || 0)) / zoom - width / 2,
    y: (ph / 2 - (Number(board.pan_y) || 0)) / zoom - height / 2,
  };
}

async function ensureCanvasBoard() {
  if (state.canvas.board?.id) return state.canvas.board.id;
  applyCanvasBoot(await api("/api/canvas/boards", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  }));
  return state.canvas.boardId;
}

async function placeOnCanvas({ kind, assetId, text, w, h, title, meta }) {
  const id = await ensureCanvasBoard();
  const spec = CANVAS_NODE_SIZE[kind] || { w: 280, h: 160 };
  const width = w || spec.w;
  const height = h || spec.h;
  const pos = canvasViewportCenter(width, height);
  pushCanvasHistory();
  applyCanvasBoot(await api(`/api/canvas/boards/${encodeURIComponent(id)}/nodes`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      kind,
      asset_id: assetId || "",
      text: text || "",
      title: title || "",
      meta: meta || {},
      x: pos.x,
      y: pos.y,
      w: width,
      h: height,
    }),
  }));
  pushCanvasHistory();
  if (state.view !== "canvas-edit") setView("canvas-edit");
  else paintCanvas();
  requestAnimationFrame(() => fitCanvasView());
}

async function addCanvasKind(kind) {
  if (kind === "upload") {
    await addCanvasLocalMedia("any");
    return;
  }
  if (kind === "library") {
    openCanvasPicker("assets:edit");
    return;
  }
  const defaults = {
    text: { text: "脚本、广告语或品牌文案" },
    image: { text: "" },
    video: { text: "" },
    audio: { text: "音频参考" },
    panorama: { text: "全景场景", meta: { size: "21:9" } },
    director: { text: "角色站位和镜头运动", meta: { camera: "平视", lens: "35mm" } },
    config: { text: "", meta: { model: state.canvas.settings?.models?.image || "", size: "", quality: "" } },
  };
  const extra = defaults[kind] || {};
  await placeOnCanvas({ kind, ...extra });
  hideCanvasAddMenu();
}

async function addCanvasLocalMedia(kind) {
  const saved = await api("/api/canvas/pick", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind: kind || "any", multiple: false }),
  });
  if (saved.cancelled || !saved.id) return;
  await placeOnCanvas({ kind: saved.kind || "image", assetId: saved.id });
}

async function openCanvasBoard(id) {
  if (!id) return;
  const seq = ++canvasBootSeq;
  await saveCanvasLayout();
  state.canvas.selectedId = "";
  const data = await api(`/api/canvas/bootstrap?board=${encodeURIComponent(id)}`);
  if (seq !== canvasBootSeq) return;
  applyCanvasBoot(data);
  canvasHistory = [canvasSnapshotText()];
  canvasFuture = [];
  setView("canvas-edit");
}

async function createCanvasBoard() {
  const seq = ++canvasBootSeq;
  await saveCanvasLayout();
  const data = await api("/api/canvas/boards", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  if (seq !== canvasBootSeq) return;
  applyCanvasBoot(data);
  state.canvas.selectedId = "";
  canvasHistory = [canvasSnapshotText()];
  canvasFuture = [];
  setView("canvas-edit");
}

async function deleteCanvasBoard(id) {
  const ok = await askConfirm({
    title: "删除这块画布？",
    message: "删除画布节点与连线，保留图像和视频生成记录。",
    confirmText: "删除",
    danger: true,
  });
  if (!ok) return;
  const seq = ++canvasBootSeq;
  const data = await api(`/api/canvas/boards/${encodeURIComponent(id)}/delete`, { method: "POST" });
  if (seq !== canvasBootSeq) return;
  applyCanvasBoot(data);
  state.canvas.selectedId = "";
  paintCanvas();
}

async function deleteAllCanvasBoards() {
  const ok = await askConfirm({
    title: "删除全部画布？",
    message: "删除全部画布，并创建一个空白画布。",
    confirmText: "全部删除",
    danger: true,
  });
  if (!ok) return;
  applyCanvasBoot(await api("/api/canvas/boards/delete-all", { method: "POST" }));
  paintCanvas();
}

async function exportCanvasBoard(id) {
  const data = await api(`/api/canvas/boards/${encodeURIComponent(id)}/export`);
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${data.name || "画布"}.json`;
  a.click();
  URL.revokeObjectURL(url);
}

async function importCanvasBoardFile(file) {
  if (!file) return;
  const text = await file.text();
  let payload;
  try {
    payload = JSON.parse(text);
  } catch (_) {
    throw new Error("这个文件不是有效的画布 JSON");
  }
  applyCanvasBoot(await api("/api/canvas/boards/import", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }));
  setView("canvas-edit");
}

async function renameCanvasBoard() {
  const board = state.canvas.board;
  if (!board?.id) return;
  const name = window.prompt("画布名称", board.name || "");
  if (name == null) return;
  applyCanvasBoot(await api(`/api/canvas/boards/${encodeURIComponent(board.id)}/rename`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  }));
  paintCanvas();
}

function deleteSelectedCanvasNode() {
  const board = state.canvas.board;
  const id = state.canvas.selectedId;
  if (!board || !id) {
    toast("请选择一项素材");
    return;
  }
  pushCanvasHistory();
  board.nodes = (board.nodes || []).filter((node) => node.id !== id);
  board.edges = (board.edges || []).filter((edge) => edge.from !== id && edge.to !== id);
  state.canvas.selectedId = "";
  paintCanvasWorld();
  paintCanvasElements();
  scheduleCanvasSave();
}

function connectCanvasNodes(fromId, toId) {
  const board = state.canvas.board;
  if (!board || !fromId || !toId || fromId === toId) return;
  board.edges = board.edges || [];
  if (board.edges.some((edge) => edge.from === fromId && edge.to === toId)) return;
  pushCanvasHistory();
  board.edges.push({ id: `e${Date.now().toString(36)}`, from: fromId, to: toId });
  paintCanvasWorld();
  scheduleCanvasSave();
}

function fitCanvasView() {
  const board = state.canvas.board;
  const paper = $("canvas-paper");
  if (!board || !paper) return;
  const nodes = board.nodes || [];
  if (!nodes.length) {
    board.pan_x = 48;
    board.pan_y = 48;
    board.zoom = 1;
    canvasTransform();
    scheduleCanvasSave();
    return;
  }
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  nodes.forEach((node) => {
    minX = Math.min(minX, Number(node.x) || 0);
    minY = Math.min(minY, Number(node.y) || 0);
    maxX = Math.max(maxX, (Number(node.x) || 0) + (Number(node.w) || 240));
    maxY = Math.max(maxY, (Number(node.y) || 0) + (Number(node.h) || 80));
  });
  const pad = 56;
  const bw = Math.max(1, paper.clientWidth - pad * 2);
  const bh = Math.max(1, paper.clientHeight - pad * 2);
  const zoom = Math.max(0.2, Math.min(1.4, bw / Math.max(1, maxX - minX), bh / Math.max(1, maxY - minY)));
  board.zoom = zoom;
  board.pan_x = pad + (bw - (minX + maxX) * zoom) / 2;
  board.pan_y = pad + (bh - (minY + maxY) * zoom) / 2;
  canvasTransform();
  scheduleCanvasSave();
}

function hideCanvasAddMenu() {
  $("canvas-add-menu")?.classList.add("hidden");
}

function toggleCanvasAddMenu() {
  $("canvas-add-menu")?.classList.toggle("hidden");
}

function addCanvasRef(kind, item) {
  const key = kind === "video" ? "videoRefs" : "imageRefs";
  const max = 9;
  const list = state.canvas[key] || [];
  if (list.length >= max) {
    toast(`最多 ${max} 张参考图`);
    return;
  }
  list.push(item);
  state.canvas[key] = list;
  paintCanvasRefs(kind);
}

function addCanvasClip(item) {
  const list = state.canvas.videoClips || [];
  if (list.length >= 3) {
    toast("最多 3 条参考视频");
    return;
  }
  list.push(item);
  state.canvas.videoClips = list;
  paintCanvasClips();
}

async function readClipboardText(kind) {
  const text = await navigator.clipboard.readText();
  const el = $(kind === "video" ? "canvas-video-prompt" : "canvas-image-prompt");
  if (el) el.value = text.trim();
  if (!text.trim()) toast("剪贴板里没有文字");
}

async function readClipboardImage(kind) {
  const items = await navigator.clipboard.read();
  let found = false;
  for (const item of items) {
    const type = item.types.find((name) => name.startsWith("image/"));
    if (!type) continue;
    const blob = await item.getType(type);
    const file = new File([blob], "clipboard.png", { type: blob.type || "image/png" });
    addCanvasRef(kind, { file, preview: URL.createObjectURL(file) });
    found = true;
  }
  if (!found) toast("剪贴板里没有图片");
}

function openCanvasPicker(mode) {
  canvasPickerMode = mode;
  const box = $("canvas-picker");
  const title = $("canvas-picker-title");
  const body = $("canvas-picker-body");
  if (!box || !body) return;
  const [type] = String(mode || "").split(":");
  if (title) title.textContent = String(mode || "").includes("clip") ? "选用已有视频" : "选用已有图片";
  if (type === "prompts") {
    const rows = state.canvas.prompts || [];
    body.innerHTML = rows.length
      ? rows.map((row) => `<button type="button" class="canvas-picker-item" data-pick-prompt="${esc(row.id)}"><b>${esc(row.title)}</b><span>${esc(row.body)}</span></button>`).join("")
      : `<p class="hint">暂无已保存的提示词。</p>`;
  } else {
    const rows = (state.canvas.assets || []).filter((item) => {
      if (String(mode).includes("clip")) return item.kind === "video";
      if (String(mode).includes("ref")) return item.kind === "image";
      return true;
    });
    body.innerHTML = rows.length
      ? rows.map((item) => `<button type="button" class="canvas-picker-item" data-pick-asset="${esc(item.id)}" data-kind="${esc(item.kind)}" data-url="${esc(item.url)}">${item.kind === "video" ? `<video src="${esc(item.url)}" muted></video>` : item.kind === "audio" ? "音频" : `<img src="${esc(item.url)}" alt="">`}<span>${esc(item.kind)}</span></button>`).join("")
      : `<p class="hint">暂无素材。</p>`;
  }
  box.classList.remove("hidden");
}

function closeCanvasPicker() {
  $("canvas-picker")?.classList.add("hidden");
  canvasPickerMode = "";
}

function usePickedPrompt(id) {
  const row = (state.canvas.prompts || []).find((item) => item.id === id);
  if (!row) return;
  const target = canvasPickerMode.endsWith("video") || state.view === "canvas-video" ? "canvas-video-prompt" : "canvas-image-prompt";
  if (state.view === "canvas-edit") {
    if (state.view !== "canvas-image" && state.view !== "canvas-video") setView("canvas-image");
  }
  const el = $(target);
  if (el) el.value = row.body || "";
  closeCanvasPicker();
}

function usePickedAsset(id, kind, url) {
  const mode = canvasPickerMode;
  closeCanvasPicker();
  if (mode === "assets:edit" || mode === "assets:image" && state.view === "canvas-edit") {
    placeOnCanvas({ kind: kind || "image", assetId: id }).catch((err) => toast(err.message, "err"));
    return;
  }
  if (String(mode).includes("clip")) {
    addCanvasClip({ id, url, name: "素材视频", kind: "video" });
    return;
  }
  if (String(mode).includes("ref") || String(mode).startsWith("assets:")) {
    const target = mode.includes("video") || state.view === "canvas-video" ? "video" : "image";
    addCanvasRef(target, { id, url, preview: url, kind: kind || "image" });
  }
}

async function runCanvasGenerate(kind) {
  const hasKey = Boolean(state.canvas.settings?.has_key);
  if (!hasKey) throw new Error("请配置服务密钥");
  const prompt = $(kind === "video" ? "canvas-video-prompt" : "canvas-image-prompt")?.value.trim() || "";
  if (!prompt) throw new Error("请填写提示词");
  const body = new FormData();
  body.append("prompt", prompt);
  if (kind === "video") {
    body.append("duration", String(state.canvas.videoDuration || 10));
    body.append("size", state.canvas.videoSize || "16:9");
    body.append("model", $("canvas-video-model")?.value || "");
    body.append("count", String(state.canvas.videoCount || 1));
    const ids = [];
    (state.canvas.videoRefs || []).forEach((item) => {
      if (item.file) body.append("files", item.file);
      else if (item.id) ids.push(item.id);
    });
    if (ids.length) body.append("asset_ids", ids.join(","));
    (state.canvas.videoClips || []).forEach((item) => {
      if (item.file) body.append("videos", item.file);
    });
  } else {
    body.append("size", state.canvas.imageSize || "1:1");
    body.append("quality", state.canvas.imageQuality || "auto");
    body.append("api_mode", state.canvas.imageApi || "images");
    body.append("model", $("canvas-image-model")?.value || "");
    body.append("count", String(state.canvas.imageCount || 1));
    const ids = [];
    (state.canvas.imageRefs || []).forEach((item) => {
      if (item.file) body.append("files", item.file);
      else if (item.id) ids.push(item.id);
    });
    if (ids.length) body.append("asset_ids", ids.join(","));
  }
  applyCanvasBoot(await api(kind === "video" ? "/api/canvas/videos" : "/api/canvas/images", { method: "POST", body }), { layout: false });
  paintCanvasHistory();
  toast(kind === "video" ? "视频生成已提交" : "图像生成已提交");
}

async function runCanvasNodeGenerate(nodeId, kind) {
  const node = (state.canvas.board?.nodes || []).find((item) => item.id === nodeId);
  if (!node) throw new Error("没有这个节点");
  const meta = node.meta || {};
  let prompt = (node.text || "").trim();
  if (node.kind === "director") {
    prompt = [meta.camera && `机位：${meta.camera}`, meta.lens && `镜头：${meta.lens}`, prompt].filter(Boolean).join("，");
  }
  if (!prompt) throw new Error("请填写节点提示词");
  const config = (state.canvas.board.nodes || []).find((item) => item.kind === "config");
  const cfg = config?.meta || {};
  const body = new FormData();
  body.append("prompt", prompt);
  body.append("board_id", state.canvas.board.id || "");
  body.append("node_id", nodeId);
  if (kind === "video") {
    body.append("duration", String(state.canvas.videoDuration || 10));
    body.append("size", cfg.size || state.canvas.videoSize || "16:9");
    body.append("model", cfg.model || $("canvas-video-model")?.value || "");
    applyCanvasBoot(await api("/api/canvas/videos", { method: "POST", body }), { layout: false });
  } else {
    body.append("size", meta.size || cfg.size || (node.kind === "panorama" ? "21:9" : state.canvas.imageSize || "1:1"));
    body.append("quality", meta.quality || cfg.quality || state.canvas.imageQuality || "auto");
    body.append("model", meta.model || cfg.model || $("canvas-image-model")?.value || "");
    applyCanvasBoot(await api("/api/canvas/images", { method: "POST", body }), { layout: false });
  }
  toast("已开始生成");
}

async function saveCanvasKey(kind) {
  const input = document.querySelector(`[data-canvas-key="${kind}"]`);
  const key = input?.value.trim() || "";
  applyCanvasBoot(await api("/api/canvas/key", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ api_key: key }),
  }));
  paintCanvas();
  fillCanvasSettingsForm();
  reloadCanvasBridge();
  toast("密钥已保存");
}

function fillCanvasSettingsForm() {
  const settings = state.canvas.settings || {};
  const key = $("canvas-api-key");
  if (key && key !== document.activeElement) {
    key.placeholder = settings.has_key ? `已保存 ${settings.api_key_mask || ""}`.trim() : "sk-…";
    if (!key.value) key.value = "";
  }
  const base = $("canvas-base-url");
  if (base && base !== document.activeElement) base.value = settings.base_url || "https://youkou.cc/v1";
  const hint = $("canvas-key-hint");
  if (hint) {
    hint.textContent = settings.has_key
      ? "密钥已保存在本机画布设置，留空再保存则不改。不会写入日志。"
      : "保存密钥后，将同步当前账户的模型目录与价格。";
  }
  const status = $("canvas-gateway-status");
  if (status) {
    status.className = `status-chip ${settings.has_key ? "on" : "off"}`;
    status.textContent = settings.has_key ? "密钥已就绪" : "密钥未填写";
  }
  renderCanvasCatalog(settings);
}

function canvasCatalogRows(settings) {
  const catalog = settings?.catalog || {};
  return Array.isArray(catalog.models) ? catalog.models : [];
}

function renderCanvasCatalog(settings) {
  const rows = canvasCatalogRows(settings);
  const meta = $("canvas-catalog-meta");
  const catalog = settings?.catalog || {};
  if (meta) {
    if (!rows.length) {
      meta.textContent = settings?.has_key ? "尚未同步模型目录" : "尚未同步";
    } else {
      const confirmed = settings?.confirmed ? "已确认对接" : "未确认对接";
      meta.textContent = `${rows.length} 个模型 · ${confirmed}${catalog.fetched_at ? ` · ${catalog.fetched_at}` : ""}`;
    }
  }
  const hint = $("canvas-catalog-hint");
  if (hint) {
    hint.textContent = rows.length
      ? "当前账户可用的模型与价格。"
      : "同步模型目录并选择模型后，可提交生成任务。";
  }
  const body = $("canvas-catalog-body");
  if (body) {
    body.innerHTML = rows.length
      ? rows.map((row) => renderCanvasCatalogCard(row)).join("")
      : `<div class="catalog-empty">保存密钥后可同步模型目录。</div>`;
  }
  fillCanvasModelSelects(settings, rows);
}

function renderCanvasCatalogCard(row) {
  const available = Boolean(row.available);
  const name = catalogValue(row.display_name) || row.id || "未命名";
  const vendor = catalogValue(row.vendor_name);
  const kinds = (row.kinds || []).map((kind) => CATALOG_KIND_LABEL[kind] || kind);
  const specs = [
    ["尺寸", catalogChipList(row.ratio || row.size)],
    ["清晰度", catalogChipList(row.resolution)],
    ["时长", catalogChipList(row.duration)],
  ].filter((item) => item[1]);
  const refs = catalogRefText(row);
  const price = catalogValue(row.price);
  const unit = catalogValue(row.billing_unit);
  return `<article class="catalog-item${available ? "" : " is-off"}">
    <div class="catalog-item-top">
      <div class="catalog-item-name">
        <strong>${esc(name)}</strong>
        <code>${esc(row.id || "")}</code>
      </div>
      <div class="catalog-item-side">
        ${price ? `<span class="catalog-price">${esc(price)}${unit ? `<small>/${esc(unit)}</small>` : ""}</span>` : ""}
        <span class="catalog-status ${available ? "ok" : "off"}">${available ? "可用" : esc(row.unavailable_reason || "不可用")}</span>
      </div>
    </div>
    <div class="catalog-item-meta">
      ${kinds.map((kind) => `<span class="catalog-chip">${esc(kind)}</span>`).join("")}
      ${vendor ? `<span class="catalog-quiet">${esc(vendor)}</span>` : ""}
      ${refs ? `<span class="catalog-quiet">${esc(refs)}</span>` : ""}
    </div>
    ${specs.length ? `<div class="catalog-specs">${specs.map(([label, html]) => `<div class="catalog-spec"><span>${esc(label)}</span><div>${html}</div></div>`).join("")}</div>` : ""}
  </article>`;
}

const CATALOG_KIND_LABEL = { image: "图像", video: "视频", text: "文本" };
const CATALOG_RATIO_LABEL = {
  横屏: "16:9",
  竖屏: "9:16",
  方形: "1:1",
  标准横屏: "4:3",
  标准竖屏: "3:4",
  宽银幕: "21:9",
  宽屏: "16:9",
  长图: "9:16",
  自适应: "auto",
};

function catalogValue(text) {
  const value = String(text || "").trim();
  return !value || value === "未同步" ? "" : value;
}

function catalogChipList(text) {
  const value = catalogValue(text);
  if (!value) return "";
  return value.split(" / ").map((item) => {
    const label = formatCatalogRatio(item.trim());
    return label ? `<span class="catalog-chip">${esc(label)}</span>` : "";
  }).join("");
}

function formatCatalogRatio(value) {
  return CATALOG_RATIO_LABEL[value] || value;
}

function catalogRefText(row) {
  const parts = [
    catalogValue(row.max_images) ? `图 ${row.max_images}` : "",
    catalogValue(row.max_videos) ? `视频 ${row.max_videos}` : "",
    catalogValue(row.max_audios) ? `音频 ${row.max_audios}` : "",
  ].filter(Boolean);
  return parts.length ? `参考 ${parts.join(" / ")}` : "";
}

function fillCanvasModelSelects(settings, rows) {
  const models = settings?.models || {};
  const groups = {
    image: $("canvas-model-image"),
    video: $("canvas-model-video"),
    text: $("canvas-model-text"),
  };
  Object.entries(groups).forEach(([kind, select]) => {
    if (!select || select === document.activeElement) return;
    const current = models[kind] || "";
    const options = (rows || []).filter((row) => row.available && (row.kinds || []).includes(kind));
    select.innerHTML = `<option value="">请选择</option>` + options.map((row) => {
      const label = `${row.display_name && row.display_name !== "未同步" ? row.display_name : row.id} / ${row.id}`;
      return `<option value="${esc(row.id)}"${row.id === current ? " selected" : ""}>${esc(label)}</option>`;
    }).join("");
    if (current && !options.some((row) => row.id === current)) {
      const opt = document.createElement("option");
      opt.value = current;
      opt.textContent = `${current}（当前不可用）`;
      opt.selected = true;
      select.appendChild(opt);
    }
  });
}

async function loadCanvasSettings() {
  applyCanvasBoot(await api("/api/canvas/status"), { layout: false });
  fillCanvasSettingsForm();
}

async function saveCanvasGateway() {
  const payload = {
    base_url: $("canvas-base-url")?.value.trim() || "",
  };
  const key = $("canvas-api-key")?.value.trim();
  if (key) payload.api_key = key;
  const data = await api("/api/canvas/key", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  applyCanvasBoot(data, { layout: false });
  if ($("canvas-api-key")) $("canvas-api-key").value = "";
  fillCanvasSettingsForm();
  reloadCanvasBridge();
  if (data.catalog_error) toast(data.catalog_error, "err");
  else toast(canvasCatalogRows(data.settings).length ? "密钥已保存，目录已更新。请选择模型。" : "密钥已保存");
}

async function refreshCanvasCatalog() {
  const data = await api("/api/canvas/catalog", { method: "POST" });
  applyCanvasBoot(data, { layout: false });
  fillCanvasSettingsForm();
  toast("目录已更新，请选择模型");
}

async function saveCanvasModels() {
  const payload = {
    models: {
      image: $("canvas-model-image")?.value.trim() || "",
      video: $("canvas-model-video")?.value.trim() || "",
      text: $("canvas-model-text")?.value.trim() || "",
    },
  };
  const data = await api("/api/canvas/models", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  applyCanvasBoot(data, { layout: false });
  fillCanvasSettingsForm();
  reloadCanvasBridge();
  toast("模型已保存");
}

function reloadCanvasBridge() {
  const frame = $("canvas-frame");
  if (frame?.dataset.ready === "1" && canvasHostUrl) {
    const path = frame.dataset.path || "/canvas";
    frame.src = canvasFrameSrc(path);
    frame.dataset.rev = CANVAS_EMBED_REV;
  }
}

async function placeCanvasJob(jobId) {
  const job = [...(state.canvas.images || []), ...(state.canvas.videos || [])].find((row) => row.id === jobId);
  if (!job?.asset_id) throw new Error("结果文件尚未生成");
  const size = canvasJobSize(job);
  await placeOnCanvas({
    kind: job.kind === "video" ? "video" : "image",
    assetId: job.asset_id,
    w: size.w,
    h: size.h,
  });
}

async function deleteCanvasJob(jobId) {
  const ok = await askConfirm({
    title: "删除这条记录？",
    message: "画布上用到的同一张也会拿掉。",
    confirmText: "删除",
    danger: true,
  });
  if (!ok) return;
  applyCanvasBoot(await api(`/api/canvas/jobs/${encodeURIComponent(jobId)}/delete`, { method: "POST" }), { layout: false });
  paintCanvas();
}

async function deleteCanvasJobs(ids) {
  if (!ids.length) {
    toast("请选择要删除的结果");
    return;
  }
  const ok = await askConfirm({
    title: `删除 ${ids.length} 条结果？`,
    message: "画布上用到的同一张也会拿掉。",
    confirmText: "删除",
    danger: true,
  });
  if (!ok) return;
  applyCanvasBoot(await api("/api/canvas/jobs/delete", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids }),
  }), { layout: false });
  state.canvas.selectedJobs = [];
  paintCanvas();
}

function toggleCanvasJobPick(id, on) {
  const set = new Set(state.canvas.selectedJobs || []);
  if (on) set.add(id);
  else set.delete(id);
  state.canvas.selectedJobs = [...set];
}

function selectAllCanvasJobs(kind) {
  const rows = kind === "video" ? state.canvas.videos : state.canvas.images;
  state.canvas.selectedJobs = (rows || []).map((row) => row.id);
  paintCanvasHistory();
}

function clearCanvasPrompt(kind) {
  const el = $(kind === "video" ? "canvas-video-prompt" : "canvas-image-prompt");
  if (el) el.value = "";
  if (kind === "video") {
    (state.canvas.videoRefs || []).forEach((item) => item.preview && URL.revokeObjectURL(item.preview));
    state.canvas.videoRefs = [];
    state.canvas.videoClips = [];
  } else {
    (state.canvas.imageRefs || []).forEach((item) => item.preview && URL.revokeObjectURL(item.preview));
    state.canvas.imageRefs = [];
  }
  paintCanvasHistory();
}

async function addCanvasPrompt() {
  const title = $("canvas-prompt-title")?.value.trim() || "";
  const body = $("canvas-prompt-body")?.value.trim() || "";
  applyCanvasBoot(await api("/api/canvas/prompts", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title, body }),
  }));
  if ($("canvas-prompt-title")) $("canvas-prompt-title").value = "";
  if ($("canvas-prompt-body")) $("canvas-prompt-body").value = "";
  paintCanvasPrompts();
  toast("已加入词库");
}

function bindCanvasWorkbenchClicks(root) {
  root?.addEventListener("click", (e) => {
    const save = e.target.closest("[data-canvas-save-key]");
    if (save) {
      saveCanvasKey(save.dataset.canvasSaveKey).catch((err) => toast(err.message, "err"));
      return;
    }
    const preview = e.target.closest("[data-canvas-preview]");
    if (preview) {
      openVideoModal("预览", preview.dataset.canvasPreview);
      return;
    }
    const place = e.target.closest("[data-canvas-place]");
    if (place) {
      placeCanvasJob(place.dataset.canvasPlace).catch((err) => toast(err.message, "err"));
      return;
    }
    const del = e.target.closest("[data-canvas-job-del]");
    if (del) deleteCanvasJob(del.dataset.canvasJobDel).catch((err) => toast(err.message, "err"));
  });
  root?.addEventListener("change", (e) => {
    const pick = e.target.closest("[data-canvas-job-pick]");
    if (pick) toggleCanvasJobPick(pick.dataset.canvasJobPick, pick.checked);
  });
}

function bindCanvas() {
  $("canvas-save-settings")?.addEventListener("click", () => {
    saveCanvasGateway().catch((err) => toast(err.message, "err"));
  });
  $("canvas-refresh-catalog")?.addEventListener("click", () => {
    refreshCanvasCatalog().catch((err) => toast(err.message, "err"));
  });
  $("canvas-save-models")?.addEventListener("click", () => {
    saveCanvasModels().catch((err) => toast(err.message, "err"));
  });
  $("canvas-board-add")?.addEventListener("click", () => {
    createCanvasBoard().catch((err) => toast(err.message, "err"));
  });
  $("canvas-board-clear")?.addEventListener("click", () => {
    deleteAllCanvasBoards().catch((err) => toast(err.message, "err"));
  });
  $("canvas-board-import")?.addEventListener("click", () => $("canvas-import-file")?.click());
  $("canvas-import-file")?.addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    importCanvasBoardFile(file).catch((err) => toast(err.message, "err"));
  });
  $("canvas-lib-grid")?.addEventListener("click", (e) => {
    const del = e.target.closest("[data-canvas-board-del]");
    if (del) {
      deleteCanvasBoard(del.dataset.canvasBoardDel).catch((err) => toast(err.message, "err"));
      return;
    }
    const exp = e.target.closest("[data-canvas-export]");
    if (exp) {
      exportCanvasBoard(exp.dataset.canvasExport).catch((err) => toast(err.message, "err"));
      return;
    }
    const open = e.target.closest("[data-canvas-open]");
    if (open) openCanvasBoard(open.dataset.canvasOpen).catch((err) => toast(err.message, "err"));
  });
  $("canvas-edit-back")?.addEventListener("click", () => setView("canvas"));
  $("canvas-edit-rename")?.addEventListener("click", () => {
    renameCanvasBoard().catch((err) => toast(err.message, "err"));
  });
  $("canvas-el-list")?.addEventListener("click", (e) => {
    const item = e.target.closest("[data-canvas-el]");
    if (!item) return;
    selectCanvasNode(item.dataset.canvasEl);
    const node = (state.canvas.board?.nodes || []).find((row) => row.id === item.dataset.canvasEl);
    if (node) {
      const paper = $("canvas-paper");
      const board = state.canvas.board;
      if (paper && board && !canvasNodeOnPaper(node, paper, board)) fitCanvasView();
    }
  });
  $("canvas-el-search")?.addEventListener("input", () => paintCanvasElements());
  $("canvas-el-filter")?.addEventListener("change", () => paintCanvasElements());
  $("canvas-add-toggle")?.addEventListener("click", () => toggleCanvasAddMenu());
  document.querySelectorAll("[data-canvas-add]").forEach((btn) => {
    btn.addEventListener("click", () => {
      addCanvasKind(btn.dataset.canvasAdd).catch((err) => toast(err.message, "err"));
    });
  });
  $("canvas-undo")?.addEventListener("click", () => undoCanvas());
  $("canvas-redo")?.addEventListener("click", () => redoCanvas());
  $("canvas-fit")?.addEventListener("click", () => fitCanvasView());
  $("canvas-delete-node")?.addEventListener("click", () => deleteSelectedCanvasNode());
  $("canvas-zoom-range")?.addEventListener("input", (e) => setCanvasZoomPct(e.target.value));
  $("canvas-style")?.addEventListener("click", () => {
    const style = CANVAS_STYLES[Math.floor(Math.random() * CANVAS_STYLES.length)];
    const el = $("canvas-image-prompt") || document.querySelector("[data-node-prompt]");
    const node = (state.canvas.board?.nodes || []).find((item) => item.id === state.canvas.selectedId);
    if (node) {
      node.text = `${node.text || ""} ${style}`.trim();
      paintCanvasWorld();
      scheduleCanvasSave();
      toast(`已应用风格：${style}`);
      return;
    }
    if (state.view === "canvas-video" && $("canvas-video-prompt")) {
      $("canvas-video-prompt").value = `${$("canvas-video-prompt").value} ${style}`.trim();
    } else if ($("canvas-image-prompt")) {
      $("canvas-image-prompt").value = `${$("canvas-image-prompt").value} ${style}`.trim();
    }
    toast(`已应用风格：${style}`);
  });
  $("canvas-image-size")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-canvas-size]");
    if (!btn) return;
    state.canvas.imageSize = btn.dataset.canvasSize;
    paintCanvasHistory();
  });
  $("canvas-image-quality")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-canvas-quality]");
    if (!btn) return;
    state.canvas.imageQuality = btn.dataset.canvasQuality;
    paintCanvasHistory();
  });
  $("canvas-image-api")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-canvas-api]");
    if (!btn) return;
    state.canvas.imageApi = btn.dataset.canvasApi;
    paintCanvasHistory();
  });
  $("canvas-image-count-btns")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-canvas-count]");
    if (!btn) return;
    state.canvas.imageCount = Number(btn.dataset.canvasCount) || 1;
    paintCanvasHistory();
  });
  $("canvas-video-duration")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-canvas-duration]");
    if (!btn) return;
    state.canvas.videoDuration = Number(btn.dataset.canvasDuration) || 10;
    paintCanvasHistory();
  });
  $("canvas-video-size")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-canvas-vsize]");
    if (!btn) return;
    state.canvas.videoSize = btn.dataset.canvasVsize;
    paintCanvasHistory();
  });
  $("canvas-video-count-btns")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-canvas-vcount]");
    if (!btn) return;
    state.canvas.videoCount = Number(btn.dataset.canvasVcount) || 1;
    paintCanvasHistory();
  });
  document.querySelectorAll("[data-canvas-layout]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.canvas.layout = btn.dataset.canvasLayout;
      paintCanvasHistory();
    });
  });
  document.querySelectorAll("[data-canvas-result-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.canvas.resultMode = btn.dataset.canvasResultMode;
      paintCanvasHistory();
    });
  });
  document.querySelectorAll("[data-canvas-clip]").forEach((btn) => {
    btn.addEventListener("click", () => {
      readClipboardText(btn.dataset.canvasClip).catch(() => toast("读不到剪贴板", "err"));
    });
  });
  document.querySelectorAll("[data-canvas-clip-img]").forEach((btn) => {
    btn.addEventListener("click", () => {
      readClipboardImage(btn.dataset.canvasClipImg).catch(() => toast("读不到剪贴板图片", "err"));
    });
  });
  document.querySelectorAll("[data-canvas-open-picker]").forEach((btn) => {
    btn.addEventListener("click", () => openCanvasPicker(btn.dataset.canvasOpenPicker));
  });
  $("canvas-image-clear-prompt")?.addEventListener("click", () => clearCanvasPrompt("image"));
  $("canvas-video-clear-prompt")?.addEventListener("click", () => clearCanvasPrompt("video"));
  $("canvas-image-file")?.addEventListener("change", (e) => {
    [...(e.target.files || [])].forEach((file) => addCanvasRef("image", { file, preview: URL.createObjectURL(file) }));
    e.target.value = "";
  });
  $("canvas-video-file")?.addEventListener("change", (e) => {
    [...(e.target.files || [])].forEach((file) => addCanvasRef("video", { file, preview: URL.createObjectURL(file) }));
    e.target.value = "";
  });
  $("canvas-video-clip-file")?.addEventListener("change", (e) => {
    [...(e.target.files || [])].forEach((file) => addCanvasClip({ file, name: file.name }));
    e.target.value = "";
  });
  document.querySelectorAll("[data-canvas-upload-ref]").forEach((btn) => {
    btn.addEventListener("click", () => $(btn.dataset.canvasUploadRef === "video" ? "canvas-video-file" : "canvas-image-file")?.click());
  });
  document.querySelectorAll("[data-canvas-upload-clip]").forEach((btn) => {
    btn.addEventListener("click", () => $("canvas-video-clip-file")?.click());
  });
  $("page-canvas-image")?.addEventListener("click", (e) => {
    const chip = e.target.closest("[data-canvas-ref-del]");
    if (!chip) return;
    const [, index] = chip.dataset.canvasRefDel.split(":");
    const list = state.canvas.imageRefs || [];
    const item = list.splice(Number(index), 1)[0];
    if (item?.preview) URL.revokeObjectURL(item.preview);
    paintCanvasRefs("image");
  });
  $("page-canvas-video")?.addEventListener("click", (e) => {
    const img = e.target.closest("[data-canvas-ref-del]");
    if (img) {
      const [, index] = img.dataset.canvasRefDel.split(":");
      const list = state.canvas.videoRefs || [];
      const item = list.splice(Number(index), 1)[0];
      if (item?.preview) URL.revokeObjectURL(item.preview);
      paintCanvasRefs("video");
      return;
    }
    const clip = e.target.closest("[data-canvas-clip-del]");
    if (clip) {
      (state.canvas.videoClips || []).splice(Number(clip.dataset.canvasClipDel), 1);
      paintCanvasClips();
    }
  });
  $("canvas-image-run")?.addEventListener("click", () => {
    const btn = $("canvas-image-run");
    setButtonBusy(btn, true, "正在提交…");
    runCanvasGenerate("image").catch((err) => toast(err.message, "err")).finally(() => setButtonBusy(btn, false));
  });
  $("canvas-video-run")?.addEventListener("click", () => {
    const btn = $("canvas-video-run");
    setButtonBusy(btn, true, "正在提交…");
    runCanvasGenerate("video").catch((err) => toast(err.message, "err")).finally(() => setButtonBusy(btn, false));
  });
  $("canvas-image-new")?.addEventListener("click", () => clearCanvasPrompt("image"));
  $("canvas-video-new")?.addEventListener("click", () => clearCanvasPrompt("video"));
  $("canvas-image-select-all")?.addEventListener("click", () => selectAllCanvasJobs("image"));
  $("canvas-video-select-all")?.addEventListener("click", () => selectAllCanvasJobs("video"));
  $("canvas-image-delete")?.addEventListener("click", () => {
    deleteCanvasJobs(state.canvas.selectedJobs || []).catch((err) => toast(err.message, "err"));
  });
  $("canvas-video-delete")?.addEventListener("click", () => {
    deleteCanvasJobs(state.canvas.selectedJobs || []).catch((err) => toast(err.message, "err"));
  });
  $("canvas-prompt-add")?.addEventListener("click", () => {
    addCanvasPrompt().catch((err) => toast(err.message, "err"));
  });
  $("canvas-prompt-list")?.addEventListener("click", (e) => {
    const use = e.target.closest("[data-canvas-use-prompt]");
    if (use) {
      canvasPickerMode = "prompts:image";
      usePickedPrompt(use.dataset.canvasUsePrompt);
      return;
    }
    const del = e.target.closest("[data-canvas-del-prompt]");
    if (del) {
      api(`/api/canvas/prompts/${encodeURIComponent(del.dataset.canvasDelPrompt)}/delete`, { method: "POST" })
        .then((data) => {
          applyCanvasBoot(data);
          paintCanvasPrompts();
        })
        .catch((err) => toast(err.message, "err"));
    }
  });
  $("canvas-asset-upload")?.addEventListener("click", () => {
    addCanvasLocalMedia("any").catch((err) => toast(err.message, "err"));
  });
  $("canvas-asset-grid")?.addEventListener("click", (e) => {
    const place = e.target.closest("[data-canvas-asset-place]");
    if (place) placeOnCanvas({ kind: place.dataset.kind || "image", assetId: place.dataset.canvasAssetPlace }).catch((err) => toast(err.message, "err"));
  });
  $("canvas-picker")?.addEventListener("click", (e) => {
    if (e.target.closest("[data-canvas-picker-close]")) {
      closeCanvasPicker();
      return;
    }
    const prompt = e.target.closest("[data-pick-prompt]");
    if (prompt) {
      usePickedPrompt(prompt.dataset.pickPrompt);
      return;
    }
    const asset = e.target.closest("[data-pick-asset]");
    if (asset) usePickedAsset(asset.dataset.pickAsset, asset.dataset.kind, asset.dataset.url);
  });
  bindCanvasWorkbenchClicks($("page-canvas-image"));
  bindCanvasWorkbenchClicks($("page-canvas-video"));
  const paper = $("canvas-paper");
  const moveCanvasPointer = (e) => {
    if (!canvasPointer || !state.canvas.board) return;
    const zoom = Number(state.canvas.board.zoom) || 1;
    const dx = e.clientX - canvasPointer.startX;
    const dy = e.clientY - canvasPointer.startY;
    if (canvasPointer.mode === "pan") {
      state.canvas.board.pan_x = canvasPointer.origX + dx;
      state.canvas.board.pan_y = canvasPointer.origY + dy;
      canvasTransform();
      return;
    }
    const node = (state.canvas.board.nodes || []).find((item) => item.id === canvasPointer.id);
    if (!node) return;
    node.x = canvasPointer.origX + dx / zoom;
    node.y = canvasPointer.origY + dy / zoom;
    const el = paper.querySelector(`[data-node="${canvasPointer.id}"]`);
    if (el) {
      el.style.left = `${node.x}px`;
      el.style.top = `${node.y}px`;
    }
  };
  const endCanvasPointer = () => {
    if (!canvasPointer) return;
    canvasPointer = null;
    window.removeEventListener("pointermove", moveCanvasPointer);
    window.removeEventListener("pointerup", endCanvasPointer);
    window.removeEventListener("pointercancel", endCanvasPointer);
    scheduleCanvasSave();
  };
  paper?.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    if (e.target.closest("#canvas-add-menu")) return;
    const field = e.target.closest("textarea, input, select, button, audio, .canvas-node-text");
    if (field?.isContentEditable || field?.matches?.("textarea, input, select, button, audio")) return;
    const board = state.canvas.board;
    if (!board) return;
    const port = e.target.closest("[data-port]");
    if (port) {
      e.preventDefault();
      const nodeId = port.closest("[data-node]")?.dataset.node;
      if (port.dataset.port === "out") {
        state.canvas.linkFrom = nodeId;
        toast("选择目标节点左侧连接点以完成连线");
        return;
      }
      if (port.dataset.port === "in" && state.canvas.linkFrom) {
        connectCanvasNodes(state.canvas.linkFrom, nodeId);
        state.canvas.linkFrom = "";
      }
      return;
    }
    e.preventDefault();
    paper.focus();
    const nodeEl = e.target.closest("[data-node]");
    if (nodeEl) {
      const id = nodeEl.dataset.node;
      const node = (board.nodes || []).find((item) => item.id === id);
      if (!node) return;
      selectCanvasNode(id);
      canvasPointer = {
        mode: "node",
        id,
        startX: e.clientX,
        startY: e.clientY,
        origX: Number(node.x) || 0,
        origY: Number(node.y) || 0,
      };
    } else {
      selectCanvasNode("");
      hideCanvasAddMenu();
      canvasPointer = {
        mode: "pan",
        startX: e.clientX,
        startY: e.clientY,
        origX: Number(board.pan_x) || 0,
        origY: Number(board.pan_y) || 0,
      };
    }
    window.addEventListener("pointermove", moveCanvasPointer);
    window.addEventListener("pointerup", endCanvasPointer);
    window.addEventListener("pointercancel", endCanvasPointer);
    try {
      paper.setPointerCapture(e.pointerId);
    } catch (_) {}
  });
  paper?.addEventListener("wheel", (e) => {
    if (!state.canvas.board) return;
    e.preventDefault();
    const board = state.canvas.board;
    if (e.ctrlKey) {
      const rect = paper.getBoundingClientRect();
      const cx = e.clientX - rect.left;
      const cy = e.clientY - rect.top;
      const zoom = Number(board.zoom) || 1;
      const wx = (cx - (Number(board.pan_x) || 0)) / zoom;
      const wy = (cy - (Number(board.pan_y) || 0)) / zoom;
      const next = Math.max(0.2, Math.min(2.5, zoom * (e.deltaY > 0 ? 0.92 : 1.08)));
      board.zoom = next;
      board.pan_x = cx - wx * next;
      board.pan_y = cy - wy * next;
    } else {
      board.pan_x = (Number(board.pan_x) || 0) - e.deltaX;
      board.pan_y = (Number(board.pan_y) || 0) - e.deltaY;
    }
    canvasTransform();
    scheduleCanvasSave();
  }, { passive: false });
  paper?.addEventListener("dblclick", (e) => {
    const text = e.target.closest(".canvas-node-text");
    if (!text) return;
    text.contentEditable = "true";
    text.focus();
    const range = document.createRange();
    range.selectNodeContents(text);
    const sel = window.getSelection();
    sel?.removeAllRanges();
    sel?.addRange(range);
  });
  paper?.addEventListener("input", (e) => {
    const nodeEl = e.target.closest("[data-node]");
    const node = (state.canvas.board?.nodes || []).find((item) => item.id === nodeEl?.dataset.node);
    if (!node) return;
    if (e.target.dataset.nodePrompt != null) node.text = e.target.value;
    if (e.target.dataset.nodeField) {
      node.meta = node.meta || {};
      node.meta[e.target.dataset.nodeField] = e.target.value;
    }
    scheduleCanvasSave();
  });
  paper?.addEventListener("click", (e) => {
    const run = e.target.closest("[data-node-run]");
    if (!run) return;
    const id = run.closest("[data-node]")?.dataset.node;
    runCanvasNodeGenerate(id, run.dataset.nodeRun).catch((err) => toast(err.message, "err"));
  });
  paper?.addEventListener("focusout", (e) => {
    const text = e.target.closest?.(".canvas-node-text");
    if (!text) return;
    text.contentEditable = "false";
    const id = text.closest("[data-node]")?.dataset.node;
    const node = (state.canvas.board?.nodes || []).find((item) => item.id === id);
    if (node) {
      node.text = text.textContent.trim() || "双击改字";
      scheduleCanvasSave();
    }
  });
  paper?.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      if (e.shiftKey) redoCanvas();
      else undoCanvas();
      return;
    }
    if (e.key !== "Delete" && e.key !== "Backspace") return;
    if (document.activeElement?.closest("textarea, input, [contenteditable='true']")) return;
    e.preventDefault();
    deleteSelectedCanvasNode();
  });
}

function bindDoctor() {
  const drop = $("doctor-drop");
  drop?.addEventListener("click", (e) => {
    if (e.target.closest("#doctor-clear-local")) return;
    pickDoctorVideo().catch((err) => toast(err.message, "err"));
  });
  drop?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      pickDoctorVideo().catch((err) => toast(err.message, "err"));
    }
  });
  $("doctor-clear-local")?.addEventListener("click", (e) => {
    e.preventDefault();
    e.stopPropagation();
    state.doctor.localPath = "";
    state.doctor.localName = "";
    paintDoctor();
  });
  $("doctor-source")?.addEventListener("input", () => syncDoctorPrimary());
  $("doctor-primary")?.addEventListener("click", () => {
    const act = $("doctor-primary")?.dataset.doctorAct || "";
    if (act === "wait" || act === "need" || act === "ffmpeg") return;
    if (act === "key") {
      setView("doctor-settings");
      return;
    }
    if (act === "next") {
      doctorResetIntake();
      return;
    }
    const btn = $("doctor-primary");
    setButtonBusy(btn, true, "开始中…");
    startDoctor()
      .catch((err) => toast(err.message, "err"))
      .finally(() => {
        setButtonBusy(btn, false);
        syncDoctorPrimary();
      });
  });
  $("doctor-goto-key")?.addEventListener("click", () => setView("doctor-settings"));
  $("doctor-save-tikhub")?.addEventListener("click", () => {
    saveDoctorTikhub().catch((err) => toast(err.message, "err"));
  });
  $("doctor-save-gateway")?.addEventListener("click", () => {
    saveDoctorGateway().catch((err) => toast(err.message, "err"));
  });
  $("doctor-save-model")?.addEventListener("click", () => {
    saveDoctorModel().catch((err) => toast(err.message, "err"));
  });
  $("page-doctor")?.addEventListener("click", (e) => {
    const nav = e.target.closest("[data-doctor-nav]");
    if (nav?.dataset.doctorNav && nav.id !== "doctor-back") {
      if (nav.dataset.doctorNav === "intake") {
        doctorResetIntake();
        return;
      }
      if (nav.dataset.doctorNav === "resume") {
        state.doctor.forceIntake = false;
        paintDoctor();
        return;
      }
    }
    const row = e.target.closest("[data-doctor-job]");
    if (!row?.dataset.doctorJob) return;
    openDoctorJob(row.dataset.doctorJob).catch((err) => toast(err.message, "err"));
  });
  $("doctor-back")?.addEventListener("click", () => {
    const to = $("doctor-back")?.dataset.doctorNav || "intake";
    if (to === "resume") {
      state.doctor.forceIntake = false;
      paintDoctor();
      return;
    }
    doctorResetIntake();
  });
}

let cloneRenderSequence = 0;

async function loadCloneBoot() {
  const jobAtRequest = state.clone.job;
  const sequenceAtRequest = cloneRenderSequence;
  const data = await api("/api/clone/bootstrap");
  applyCloneBoot(data, { preserveJob: state.clone.job !== jobAtRequest || sequenceAtRequest !== cloneRenderSequence });
  return data;
}

function applyCloneBoot(data, { preserveJob = false } = {}) {
  if (!data) return;
  state.clone.ffmpeg = data.ffmpeg !== false;
  state.clone.settings = data.settings || {};
  state.clone.prompt = data.prompt || {};
  if (data.job && !preserveJob) state.clone.job = data.job;
  if (Array.isArray(data.jobs)) state.clone.jobs = data.jobs;
  if (Array.isArray(data.extracted)) state.clone.extracted = data.extracted;
}

async function renderClone(taskId = "") {
  const sequence = ++cloneRenderSequence;
  try {
    const data = await api("/api/clone/bootstrap");
    if (sequence !== cloneRenderSequence) return;
    applyCloneBoot(data);
    if (taskId) {
      const job = await api(`/api/clone/jobs/${encodeURIComponent(taskId)}`);
      if (sequence !== cloneRenderSequence) return;
      state.clone.forceIntake = false;
      state.clone.job = job;
    }
    paintClone();
  } catch (err) {
    if (sequence === cloneRenderSequence) toast(err.message, "err");
  }
}

function cloneJob(job = state.clone.job) {
  return job || {};
}

function cloneStep(job = cloneJob()) {
  const status = String(job.status || "");
  if (state.clone.forceIntake) return 1;
  if (status === "done" || status === "failed" || status === "generating" || status === "submitting") return 4;
  if (status === "ready") return 3;
  if (status === "review") return 2;
  if (status === "queued" || status === "downloading" || status === "probing" || status === "splitting") return 1;
  return 1;
}

function cloneHasInput() {
  if (state.clone.localFile || state.clone.localPath || state.clone.extractedId) return true;
  return Boolean($("clone-source")?.value.trim());
}

function paintClonePipeline() {
  const step = cloneStep();
  document.querySelectorAll("#clone-pipeline [data-clone-step]").forEach((el) => {
    const n = Number(el.dataset.cloneStep);
    el.classList.toggle("on", n === step);
    el.classList.toggle("done", n < step);
  });
}

function cloneModelId(job = cloneJob(), settings = state.clone.settings || {}) {
  const raw = job.model || settings.default_model || settings.yike_model || "wan3.0-video";
  if (raw === "wan" || raw === "aliyun:wan-3.0") return "wan3.0-video";
  if (raw === "h3") return "happyhorse-1.1";
  return raw;
}

function cloneIsHorse(model = cloneModelId()) {
  return model === "happyhorse-1.1";
}

function cloneSecondsValue(job = cloneJob(), settings = state.clone.settings || {}) {
  const raw = String(job.output_seconds || settings.yike_duration || "auto").trim() || "auto";
  if (raw === "30" && cloneIsHorse()) return "15";
  return raw;
}

function cloneResValue(job = cloneJob(), settings = state.clone.settings || {}) {
  const raw = String(job.resolution || settings.yike_resolution || "1080P").trim() || "1080P";
  if (raw === "480P" && cloneIsHorse()) return "720P";
  return raw;
}

function cloneDockPayload() {
  const modelBtn = document.querySelector("#clone-model [data-clone-model].on");
  const secBtn = document.querySelector("#clone-seconds [data-clone-seconds].on");
  const resBtn = document.querySelector("#clone-resolution [data-clone-res].on");
  return {
    model: modelBtn?.dataset.cloneModel || cloneModelId(),
    output_seconds: secBtn?.dataset.cloneSeconds || cloneSecondsValue(),
    resolution: resBtn?.dataset.cloneRes || cloneResValue(),
  };
}

function persistCloneDock(extra = {}) {
  const job = cloneJob();
  const payload = { ...cloneDockPayload(), ...extra };
  if (!job.id) {
    state.clone.job = { ...job, ...payload };
    paintCloneKeys();
    return Promise.resolve();
  }
  return api(`/api/clone/jobs/${encodeURIComponent(job.id)}/prompt`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }).then((row) => {
    state.clone.job = row;
    paintCloneKeys();
    syncClonePrimary();
  }).catch((err) => toast(err.message, "err"));
}

function paintCloneKeys() {
  const settings = state.clone.settings || {};
  const chip = $("clone-yike-chip");
  if (chip) {
    chip.className = `status-chip ${settings.has_yike ? "on" : "off"}`;
    chip.textContent = settings.has_yike
      ? `万镜一刻已就绪${settings.yike_key_mask ? ` · ${settings.yike_key_mask}` : ""}`
      : "万镜一刻未填写";
  }
  const hint = $("clone-ready-hint");
  if (hint) {
    hint.textContent = settings.has_yike
      ? "密钥已保存在本机。保存模型、时长与分辨率后，后续任务将沿用这些参数。"
      : "到本模块设置填写万镜一刻 API Key，保存一次即可。";
  }
  const model = cloneModelId();
  const horse = cloneIsHorse(model);
  const modelHint = $("clone-model-hint");
  if (modelHint) {
    modelHint.textContent = horse
      ? "HappyHorse 1.1：最多 8 张产品图，时长 4～15 秒。"
      : "万相 3.0：参考视频加产品图，时长最长 30 秒。";
  }
  document.querySelectorAll("#clone-model [data-clone-model]").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.cloneModel === model);
  });
  const seconds = cloneSecondsValue();
  document.querySelectorAll("#clone-seconds [data-clone-seconds]").forEach((btn) => {
    const val = btn.dataset.cloneSeconds;
    btn.hidden = val === "30" && horse;
    btn.classList.toggle("on", seconds === val);
  });
  const secHint = $("clone-seconds-hint");
  if (secHint) {
    secHint.textContent = horse
      ? "HappyHorse 最长 15 秒。「跟随片段」按各分段时长生成。"
      : "万相最长 30 秒。「跟随片段」按各分段时长生成。";
  }
  const res = cloneResValue();
  document.querySelectorAll("#clone-resolution [data-clone-res]").forEach((btn) => {
    const val = btn.dataset.cloneRes;
    btn.hidden = val === "480P" && horse;
    btn.classList.toggle("on", res === val);
  });
  const resHint = $("clone-res-hint");
  if (resHint) {
    resHint.textContent = horse ? "HappyHorse 支持 720P 和 1080P。" : "万相支持 480P、720P 和 1080P。";
  }
  paintCloneCost();
}

function cloneCreditSpec(model = cloneModelId(), res = cloneResValue()) {
  const rates = state.clone.settings?.credit_rates || {};
  const row = rates[model] || {};
  const perSec = Number(row.per_sec?.[res] || 0);
  if (!perSec) return null;
  return { rate: perSec, billInput: row.bill_input !== false };
}

function cloneClampSeconds(value, model = cloneModelId()) {
  const min = 4;
  const max = cloneIsHorse(model) ? 15 : 30;
  const n = Math.round(Number(value) || min);
  return Math.max(min, Math.min(max, n));
}

function cloneEstimateSegments() {
  const job = cloneJob();
  const segs = job.segments || [];
  const failed = segs.filter((seg) => seg.status === "failed");
  const status = String(job.status || "");
  if ((status === "failed" || status === "done") && failed.length) return failed;
  return segs;
}

function cloneEstimate() {
  const spec = cloneCreditSpec();
  if (!spec) return null;
  const segs = cloneEstimateSegments();
  const raw = cloneSecondsValue();
  const model = cloneModelId();
  if (!segs.length) {
    return {
      credits: 0,
      rate: spec.rate,
      billInput: spec.billInput,
      segments: 0,
      text: `${spec.rate} 万镜积分/秒`,
      detail: spec.billInput ? "参考视频与成片均按秒计费，分段费用合计" : "按成片时长计费，分段费用合计",
    };
  }
  let billed = 0;
  segs.forEach((seg) => {
    const inn = Number(seg.duration || 0);
    const out = cloneClampSeconds(raw === "auto" ? inn : raw, model);
    billed += spec.billInput ? inn + out : out;
  });
  const credits = Math.round(billed * spec.rate * 10) / 10;
  const shown = Number.isInteger(credits) ? String(credits) : credits.toFixed(1);
  const n = segs.length;
  return {
    credits,
    rate: spec.rate,
    billInput: spec.billInput,
    segments: n,
    text: `预计约 ${shown} 万镜积分`,
    detail: `${n} 段 · ${spec.rate} 万镜积分/秒${spec.billInput ? " · 参考片+成片" : " · 按成片秒数"}`,
  };
}

function paintCloneCost() {
  const box = $("clone-cost");
  if (!box) return;
  const est = cloneEstimate();
  if (!est) {
    box.textContent = "预计万镜积分会按模型和秒数显示";
    return;
  }
  box.textContent = est.segments ? `${est.text}（${est.detail}）` : `预计 ${est.text}（${est.detail}）`;
}

function paintCloneRecent() {
  const box = $("clone-recent");
  if (!box) return;
  const rows = state.clone.jobs || [];
  if (!rows.length) {
    box.innerHTML = `<p class="hint tight">还没有任务</p>`;
    return;
  }
  box.innerHTML = rows.slice(0, 8).map((job) => `<button type="button" data-clone-job="${esc(job.id)}"><b>${esc(job.title || "复刻任务")}</b><span>${esc(job.message || job.status || "")}</span></button>`).join("");
}

function paintCloneExtracted() {
  const wrap = $("clone-extracted-wrap");
  const box = $("clone-extracted");
  const rows = state.clone.extracted || [];
  if (wrap) wrap.classList.toggle("hidden", !rows.length);
  if (!box) return;
  if (!rows.length) {
    box.innerHTML = "";
    return;
  }
  box.innerHTML = rows.slice(0, 10).map((item) => {
    const on = item.id === state.clone.extractedId ? " is-on" : "";
    const meta = [item.duration ? formatSec(item.duration) : "", formatSize(item.size)].filter(Boolean).join(" · ");
    return `<button type="button" class="${on}" data-clone-extracted="${esc(item.id)}"><b>${esc(item.title || item.name || "抖音视频")}</b><span>${esc(meta || "已提取")}</span></button>`;
  }).join("");
}

function cloneSegClass(job) {
  const w = Number(job.width || 0);
  const h = Number(job.height || 0);
  return h && w && w > h ? "is-wide" : "";
}

function cloneIntakeVisible(job = cloneJob()) {
  if (state.clone.forceIntake) return true;
  const status = String(job.status || "");
  return !status || status === "failed" && !job.segments?.length;
}

function cloneStageHtml() {
  const job = cloneJob();
  const status = String(job.status || "");
  if (status === "queued" || status === "downloading" || status === "probing" || status === "splitting" || status === "submitting" || status === "generating") {
    const pct = Math.max(4, Math.min(100, Number(job.percent || 4)));
    const segs = (job.segments || []).map((seg) => `<li>${esc(`第 ${Number(seg.index) + 1} 段 · ${formatSec(seg.duration)} · ${seg.message || seg.status || ""}`)}</li>`).join("");
    return `<div class="clone-progress">
      <h3>${esc(job.message || "处理中")}</h3>
      <p class="hint">${esc(job.title || "")} ${job.duration ? `· ${formatSec(job.duration)}` : ""}</p>
      <div class="bar"><span style="width:${pct}%"></span></div>
      ${segs ? `<ul class="hint">${segs}</ul>` : ""}
    </div>`;
  }
  if (status === "review") {
    const cards = (job.segments || []).map((seg) => `<figure class="clone-seg ${cloneSegClass(job)}">
      <video src="${esc(seg.url)}" controls playsinline preload="metadata" poster="${esc(seg.thumb || "")}"></video>
      <figcaption>
        <b>第 ${Number(seg.index) + 1} 段 · ${esc(formatSec(seg.duration))}</b>
        <span>${esc(formatSec(seg.start))} → ${esc(formatSec(seg.end))}</span>
        <em>${esc(seg.reason_text || "已分段")}</em>
      </figcaption>
    </figure>`).join("");
    return `<div>
      <p class="hint">${job.split_needed ? `原片 ${esc(formatSec(job.duration))}，已分为 ${job.segments.length} 段，每段短于 14 秒。确认分段后继续。` : `原片 ${esc(formatSec(job.duration))}，保留完整视频。`}</p>
      <div class="clone-seg-grid">${cards}</div>
    </div>`;
  }
  if (status === "ready") {
    const products = (job.products || []).map((item) => `<figure><img src="${esc(item.url)}" alt=""><button type="button" data-clone-rm="product:${esc(item.id)}">×</button></figure>`).join("");
    const characters = (job.characters || []).map((item) => `<figure><img src="${esc(item.url)}" alt=""><button type="button" data-clone-rm="character:${esc(item.id)}">×</button></figure>`).join("");
    const extras = (job.segments || []).map((seg) => `<figure class="clone-seg ${cloneSegClass(job)}">
      <video src="${esc(seg.url)}" controls playsinline preload="metadata" poster="${esc(seg.thumb || "")}"></video>
      <figcaption>
        <b>第 ${Number(seg.index) + 1} 段 · ${esc(formatSec(seg.duration))}</b>
        <em>${esc(seg.reason_text || "")}</em>
        <textarea class="input" rows="3" data-clone-extra="${esc(seg.id)}" placeholder="本段补充（选填）">${esc(seg.extra_prompt || "")}</textarea>
      </figcaption>
    </figure>`).join("");
    return `<div>
      <pre class="clone-locked">${esc(job.locked_preview || "")}</pre>
      <p class="hint">${esc(state.clone.prompt?.hint || "默认要求将随任务提交，产品外观以参考图为准。")}</p>
      <div class="clone-assets">
        <div class="field">
          <span>产品图（必填，最多 6 张）</span>
          <div class="file-drop" data-clone-drop="product" role="button" tabindex="0">
            <div class="file-drop-empty"><strong>上传产品实拍图</strong><p>以参考图中的外形与颜色为准</p></div>
          </div>
          <div class="clone-thumbs" id="clone-product-thumbs">${products}</div>
        </div>
        <div class="field">
          <span>人物图（选填，最多 3 张）</span>
          <div class="file-drop" data-clone-drop="character" role="button" tabindex="0">
            <div class="file-drop-empty"><strong>可选人物参考</strong><p>可上传人物参考图。人物与服装将重新生成。</p></div>
          </div>
          <div class="clone-thumbs" id="clone-character-thumbs">${characters}</div>
        </div>
      </div>
      <label class="field">
        <span>补充提示词</span>
        <textarea id="clone-user-prompt" class="input" rows="5">${esc(job.user_prompt || state.clone.prompt?.default_user_prompt || "")}</textarea>
      </label>
      <div class="clone-seg-grid">${extras}</div>
    </div>`;
  }
  if (status === "done" || (status === "failed" && (job.segments || []).some((seg) => seg.result_url))) {
    const cards = (job.segments || []).map((seg) => `<figure class="clone-result">
      ${seg.result_url ? `<video src="${esc(seg.result_url)}" controls playsinline preload="metadata"></video>` : `<p class="hint">${esc(seg.message || "未完成")}</p>`}
      <figcaption>
        <b>第 ${Number(seg.index) + 1} 段 · ${esc(formatSec(seg.duration))}</b>
        <span>${esc(seg.message || "")}</span>
        <div class="row">
          ${seg.result_url ? `<button type="button" class="btn ink sm" data-clone-preview="${esc(seg.result_url)}">预览</button>` : ""}
          ${seg.status === "failed" || !seg.result_url ? `<button type="button" class="btn outline sm" data-clone-retry-seg="${esc(seg.id)}">重试本段</button>` : ""}
        </div>
      </figcaption>
    </figure>`).join("");
    return `<div>
      <p class="hint">${esc(job.message || "已完成")}</p>
      ${job.error ? `<p class="doctor-error">${esc(job.error)}</p>` : ""}
      <div class="row" style="margin-bottom:12px"><button type="button" class="btn outline sm" data-clone-open="1">打开成片文件夹</button></div>
      <div class="clone-result-grid">${cards}</div>
    </div>`;
  }
  if (status === "failed") {
    return `<div class="clone-progress"><h3>失败</h3><p class="doctor-error">${esc(job.error || job.message || "处理失败")}</p></div>`;
  }
  return "";
}

function paintClone() {
  paintClonePipeline();
  paintCloneKeys();
  paintCloneRecent();
  paintCloneExtracted();
  const job = cloneJob();
  const status = String(job.status || "");
  const intake = cloneIntakeVisible(job);
  $("clone-intake")?.classList.toggle("hidden", !intake);
  $("clone-stage")?.classList.toggle("hidden", intake);
  const dropFile = $("clone-drop-file");
  const dropEmpty = $("clone-drop-empty");
  if (state.clone.localName) {
    dropFile?.classList.remove("hidden");
    dropEmpty?.classList.add("hidden");
    if ($("clone-local-name")) $("clone-local-name").textContent = state.clone.localName;
  } else {
    dropFile?.classList.add("hidden");
    dropEmpty?.classList.remove("hidden");
  }
  const titles = {
    1: ["导入参考视频", "导入链接或本机视频。14 秒及以上的视频将按语音停顿分段。"],
    2: ["审核分段", "核对分段位置，确保语句完整。"],
    3: ["替换素材", "产品外观以参考图为准，人物与服装将重新生成。"],
    4: ["视频生成", "按分段生成视频，完成后可预览与下载。"],
  };
  const step = cloneStep(job);
  const [title, desc] = titles[step] || titles[1];
  if ($("clone-stage-title")) $("clone-stage-title").textContent = title;
  if ($("clone-stage-desc")) $("clone-stage-desc").textContent = desc;
  const actions = $("clone-stage-actions");
  if (actions) {
    const bits = [];
    const hasSegs = (job.segments || []).length > 0;
    const idle = !["queued", "downloading", "probing", "splitting", "submitting", "generating"].includes(status);
    if (intake && hasSegs && idle) {
      bits.push(`<button type="button" class="btn outline sm" data-clone-nav="resume">继续当前任务</button>`);
    }
    if (!intake && idle && (status === "review" || status === "ready" || status === "done" || status === "failed")) {
      bits.push(`<button type="button" class="btn outline sm" data-clone-nav="intake">更换视频</button>`);
    }
    if (!intake && idle && (status === "ready" || status === "done" || (status === "failed" && hasSegs))) {
      bits.push(`<button type="button" class="btn outline sm" data-clone-nav="review">返回审核分段</button>`);
    }
    if (!intake && idle && (status === "done" || (status === "failed" && (job.segments || []).some((seg) => seg.result_url)))) {
      bits.push(`<button type="button" class="btn outline sm" data-clone-nav="ready">返回改提示词</button>`);
    }
    actions.innerHTML = bits.join("");
  }
  const stage = $("clone-stage");
  if (stage && !intake) stage.innerHTML = cloneStageHtml();
  const err = $("clone-error");
  if (err) {
    const text = intake && job.status === "failed" ? (job.error || "") : "";
    err.textContent = text;
    err.classList.toggle("hidden", !text);
  }
  syncClonePrimary();
  requestAnimationFrame(layoutDockScroll);
}

function cloneNeedKey() {
  return !state.clone.settings?.has_yike;
}

function cloneFailedCount(job = cloneJob()) {
  return (job.segments || []).filter((seg) => seg.status === "failed").length;
}

function cloneBackTarget(job = cloneJob()) {
  const status = String(job.status || "");
  const hasSegs = (job.segments || []).length > 0;
  const busy = ["queued", "downloading", "probing", "splitting", "submitting", "generating"].includes(status);
  if (state.clone.forceIntake && hasSegs && !busy) {
    return { to: "resume", label: "继续当前任务" };
  }
  if (cloneIntakeVisible(job) || busy) return null;
  if (status === "ready") return { to: "review", label: "返回审核分段" };
  if (status === "done") return { to: "ready", label: "返回改提示词" };
  if (status === "failed" && hasSegs) return { to: "review", label: "返回审核分段" };
  if (status === "review" || status === "failed" || status === "done") return { to: "intake", label: "更换视频" };
  return null;
}

function syncClonePrimary() {
  const btn = $("clone-primary");
  const hint = $("clone-submit-hint");
  const gotoKey = $("clone-goto-key");
  const back = $("clone-back");
  const retry = $("clone-retry");
  if (!btn) return;
  const job = cloneJob();
  const status = String(job.status || "");
  const intake = cloneIntakeVisible(job);
  const backTo = cloneBackTarget(job);
  if (back) {
    back.classList.toggle("hidden", !backTo);
    if (backTo) {
      back.dataset.cloneNav = backTo.to;
      back.textContent = backTo.to === "intake" || backTo.to === "resume" ? backTo.label : "上一步";
    }
  }
  const failed = cloneFailedCount(job);
  const doneCount = (job.segments || []).filter((seg) => seg.status === "done" && seg.result_url).length;
  const canRetryAll = !intake && (status === "done" || status === "ready") && doneCount > 0;
  const showRetry = (!intake && failed && status !== "generating" && status !== "submitting") || canRetryAll;
  retry?.classList.toggle("hidden", !showRetry);
  if (retry) {
    retry.dataset.cloneAll = canRetryAll && !failed ? "1" : "";
    retry.textContent = failed ? (failed === 1 ? "重试失败段" : `重试失败段 · ${failed}`) : "全部重新生成";
  }
  gotoKey?.classList.toggle("hidden", !cloneNeedKey());
  if (!state.clone.ffmpeg) {
    btn.dataset.cloneAct = "ffmpeg";
    btn.textContent = "本机没有 ffmpeg";
    btn.disabled = true;
    if (hint) hint.textContent = "视频分段需要 ffmpeg";
    return;
  }
  btn.disabled = false;
  if (status === "queued" || status === "downloading" || status === "probing" || status === "splitting" || status === "submitting" || status === "generating") {
    btn.dataset.cloneAct = "wait";
    btn.textContent = job.message || "处理中…";
    btn.disabled = true;
    if (hint) hint.textContent = status === "downloading" ? "正在从抖音提取视频" : "正在处理";
    return;
  }
  if (intake) {
    btn.dataset.cloneAct = "start";
    const douyin = Boolean($("clone-source")?.value.trim());
    const hasNew = cloneHasInput() || douyin;
    btn.disabled = !hasNew;
    if (douyin && !state.clone.localFile && !state.clone.localPath && !state.clone.extractedId) {
      btn.textContent = "导入并分段";
      if (hint) hint.textContent = job.id
        ? "创建新任务。可通过「继续当前任务」返回原任务。"
        : "下载视频后，按时长与语音停顿分段。";
    } else if (cloneHasInput()) {
      btn.textContent = "创建复刻任务";
      if (hint) hint.textContent = job.id
        ? "将创建新任务，保留当前分段记录。"
        : "读取视频时长，按语音停顿分段。";
    } else {
      btn.textContent = "导入参考视频";
      if (hint) hint.textContent = job.id
        ? "导入视频后创建新任务。可继续处理原任务。"
        : "粘贴分享链接，或选择本机视频";
    }
    return;
  }
  if (status === "review") {
    btn.dataset.cloneAct = "confirm";
    btn.textContent = "确认分段";
    if (hint) hint.textContent = "确认分段后，上传产品参考图。";
    return;
  }
  if (status === "ready") {
    if (cloneNeedKey()) {
      btn.dataset.cloneAct = "key";
      btn.textContent = "配置生成服务";
      if (hint) hint.textContent = "提交前需要万镜一刻 API Key";
      return;
    }
    btn.dataset.cloneAct = "submit";
    btn.textContent = "生成视频";
    const est = cloneEstimate();
    if (hint) {
      const base = (job.products || []).length ? "产品外观以参考图为准，人物与服装将重新生成" : "至少上传一张产品图";
      hint.textContent = est?.segments ? `${base} · ${est.text}` : base;
    }
    return;
  }
  if (status === "done") {
    btn.dataset.cloneAct = "next";
    btn.textContent = "新建任务";
    const est = failed ? cloneEstimate() : null;
    if (hint) hint.textContent = failed ? `部分完成，${failed} 个分段生成失败${est?.segments ? ` · 重试 ${est.text}` : ""}` : "成片已保存在本机";
    return;
  }
  if (status === "failed") {
    btn.dataset.cloneAct = failed ? "retry" : "next";
    btn.textContent = failed ? "重试失败段" : "更换视频";
    const est = failed ? cloneEstimate() : null;
    if (hint) hint.textContent = `${job.error || "处理失败"}${est?.segments ? ` · 重试 ${est.text}` : ""}`;
    return;
  }
  btn.dataset.cloneAct = "start";
  const douyin = Boolean($("clone-source")?.value.trim());
  if (douyin && !state.clone.localFile && !state.clone.localPath && !state.clone.extractedId) {
    btn.textContent = "导入并分段";
    if (hint) hint.textContent = "下载视频后，按时长与语音停顿分段。";
  } else {
    btn.textContent = cloneHasInput() ? "分析并分段" : "导入参考视频";
    if (hint) hint.textContent = "粘贴分享链接，或选择本机视频";
  }
}

function fillCloneSettings() {
  const settings = state.clone.settings || {};
  const keyInput = $("clone-yike-key");
  if (keyInput && keyInput !== document.activeElement) {
    keyInput.placeholder = settings.has_yike
      ? `已保存 ${settings.yike_key_mask || ""}，留空则不改`
      : "万镜一刻 API Key";
    keyInput.value = "";
  }
  const saved = $("clone-yike-saved");
  if (saved) {
    saved.textContent = settings.has_yike
      ? `已保存密钥 ${settings.yike_key_mask || ""}`
      : "还没有保存密钥";
  }
  const endpoint = $("clone-yike-endpoint");
  if (endpoint) {
    const value = settings.yike_endpoint || "https://yike.cn-shanghai.aliyuncs.com";
    if (![...endpoint.options].some((item) => item.value === value)) {
      const extra = document.createElement("option");
      extra.value = value;
      extra.textContent = value;
      endpoint.appendChild(extra);
    }
    endpoint.value = value;
  }
  const status = $("clone-yike-status");
  if (status) {
    status.className = `status-chip ${settings.has_yike ? "on" : "off"}`;
    status.textContent = settings.has_yike ? "密钥已保存" : "密钥未填写";
  }
  const hint = $("clone-yike-hint");
  if (hint) {
    hint.textContent = settings.has_yike
      ? "密钥已保存在本机。留空可保留原密钥。"
      : "在万镜一刻开放平台创建 API Key，并保存至本机。";
  }
}

async function saveCloneSettings(payload, message = "已保存") {
  applyCloneBoot({ settings: await api("/api/clone/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }), ffmpeg: state.clone.ffmpeg, job: state.clone.job, jobs: state.clone.jobs, prompt: state.clone.prompt });
  fillCloneSettings();
  paintCloneKeys();
  toast(message);
}

async function saveCloneParams() {
  const payload = cloneDockPayload();
  await saveCloneSettings({
    yike_model: payload.model,
    default_model: payload.model,
    yike_duration: payload.output_seconds,
    yike_resolution: payload.resolution,
  }, "已保存为默认参数");
  await persistCloneDock(payload);
}

function collectClonePrompt() {
  const extras = {};
  document.querySelectorAll("[data-clone-extra]").forEach((el) => {
    extras[el.dataset.cloneExtra] = el.value.trim();
  });
  return {
    user_prompt: $("clone-user-prompt")?.value.trim() || "",
    ...cloneDockPayload(),
    segment_prompts: extras,
  };
}

function goCloneIntake() {
  state.clone.forceIntake = true;
  state.clone.localFile = null;
  state.clone.localPath = "";
  state.clone.localName = "";
  state.clone.extractedId = "";
  if ($("clone-source")) $("clone-source").value = "";
  paintClone();
}

async function rewindClone(to) {
  if (to === "intake") {
    goCloneIntake();
    return;
  }
  if (to === "resume") {
    state.clone.forceIntake = false;
    paintClone();
    return;
  }
  const id = cloneJob().id;
  if (!id) return;
  state.clone.forceIntake = false;
  state.clone.job = await api(`/api/clone/jobs/${encodeURIComponent(id)}/rewind`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ to }),
  });
  paintClone();
}

async function retryClone({ all = false, segmentId = "" } = {}) {
  const id = cloneJob().id;
  if (!id) return;
  state.clone.forceIntake = false;
  state.clone.job = await api(`/api/clone/jobs/${encodeURIComponent(id)}/retry`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ all, segment_id: segmentId }),
  });
  paintClone();
}

async function startClone() {
  const payload = {};
  if (state.clone.localFile) {
    const body = new FormData();
    body.append("video", state.clone.localFile);
    const data = await api("/api/clone/start", { method: "POST", body });
    state.clone.forceIntake = false;
    state.clone.job = data;
    await persistCloneDock();
    paintClone();
    return;
  }
  if (state.clone.localPath) payload.path = state.clone.localPath;
  else if (state.clone.extractedId) payload.extracted_id = state.clone.extractedId;
  else payload.text = $("clone-source")?.value.trim() || "";
  const data = await api("/api/clone/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  state.clone.forceIntake = false;
  state.clone.job = data;
  await persistCloneDock();
  paintClone();
}

async function confirmClone() {
  const id = cloneJob().id;
  if (!id) return;
  state.clone.job = await api(`/api/clone/jobs/${encodeURIComponent(id)}/confirm`, { method: "POST" });
  paintClone();
}

async function submitClone() {
  const id = cloneJob().id;
  if (!id) return;
  if (!(cloneJob().products || []).length) {
    toast("请先上传至少一张产品图", "err");
    return;
  }
  const payload = collectClonePrompt();
  await api(`/api/clone/jobs/${encodeURIComponent(id)}/prompt`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  state.clone.job = await api(`/api/clone/jobs/${encodeURIComponent(id)}/submit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  paintClone();
}

async function uploadCloneImages(kind, files) {
  const id = cloneJob().id;
  if (!id) {
    toast("完成视频分段后可上传图片", "err");
    return;
  }
  const list = [...(files || [])].filter((file) => file && file.size);
  if (!list.length) return;
  const body = new FormData();
  body.append("kind", kind);
  list.forEach((file) => body.append("files", file));
  state.clone.job = await api(`/api/clone/jobs/${encodeURIComponent(id)}/images`, { method: "POST", body });
  paintClone();
}

function bindCloneDrop(root, onFiles) {
  if (!root) return;
  const pick = () => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = "image/jpeg,image/png,image/webp";
    input.multiple = true;
    input.addEventListener("change", () => onFiles(input.files));
    input.click();
  };
  root.addEventListener("click", pick);
  root.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      pick();
    }
  });
  root.addEventListener("dragover", (e) => {
    e.preventDefault();
    root.classList.add("is-over");
  });
  root.addEventListener("dragleave", () => root.classList.remove("is-over"));
  root.addEventListener("drop", (e) => {
    e.preventDefault();
    root.classList.remove("is-over");
    onFiles(e.dataTransfer?.files);
  });
}

function bindClone() {
  bindCloneDrop($("clone-drop"), (files) => {
    const file = files?.[0];
    if (!file) return;
    state.clone.localFile = file;
    state.clone.localName = file.name;
    state.clone.localPath = "";
    state.clone.extractedId = "";
    state.clone.forceIntake = true;
    paintClone();
  });
  $("clone-file")?.addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    state.clone.localFile = file;
    state.clone.localName = file.name;
    state.clone.localPath = "";
    state.clone.extractedId = "";
    state.clone.forceIntake = true;
    paintClone();
  });
  $("clone-clear-local")?.addEventListener("click", (e) => {
    e.preventDefault();
    e.stopPropagation();
    state.clone.localFile = null;
    state.clone.localPath = "";
    state.clone.localName = "";
    state.clone.extractedId = "";
    paintClone();
  });
  $("clone-source")?.addEventListener("input", () => {
    if ($("clone-source")?.value.trim()) {
      state.clone.extractedId = "";
    }
    syncClonePrimary();
  });
  $("clone-pick")?.addEventListener("click", async () => {
    try {
      const data = await api("/api/clone/pick-video", { method: "POST" });
      if (data.cancelled) return;
      state.clone.localPath = data.path;
      state.clone.localName = data.name;
      state.clone.localFile = null;
      state.clone.extractedId = "";
      state.clone.forceIntake = true;
      paintClone();
    } catch (err) {
      toast(err.message, "err");
    }
  });
  $("clone-model")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-clone-model]");
    if (!btn) return;
    document.querySelectorAll("#clone-model [data-clone-model]").forEach((item) => {
      item.classList.toggle("on", item === btn);
    });
    persistCloneDock({ model: btn.dataset.cloneModel });
    syncClonePrimary();
  });
  $("clone-seconds")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-clone-seconds]");
    if (!btn || btn.hidden) return;
    document.querySelectorAll("#clone-seconds [data-clone-seconds]").forEach((item) => {
      item.classList.toggle("on", item === btn);
    });
    persistCloneDock({ output_seconds: btn.dataset.cloneSeconds });
  });
  $("clone-resolution")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-clone-res]");
    if (!btn || btn.hidden) return;
    document.querySelectorAll("#clone-resolution [data-clone-res]").forEach((item) => {
      item.classList.toggle("on", item === btn);
    });
    persistCloneDock({ resolution: btn.dataset.cloneRes });
  });
  $("clone-primary")?.addEventListener("click", () => {
    const act = $("clone-primary")?.dataset.cloneAct || "";
    if (act === "wait" || act === "ffmpeg") return;
    if (act === "key") {
      setView("clone-settings");
      return;
    }
    if (act === "next") {
      state.clone.job = {};
      goCloneIntake();
      return;
    }
    const btn = $("clone-primary");
    if (act === "retry") {
      setButtonBusy(btn, true, "重试中…");
      retryClone().catch((err) => toast(err.message, "err")).finally(() => {
        setButtonBusy(btn, false);
        syncClonePrimary();
      });
      return;
    }
    if (act === "confirm") {
      setButtonBusy(btn, true, "确认中…");
      confirmClone().catch((err) => toast(err.message, "err")).finally(() => {
        setButtonBusy(btn, false);
        syncClonePrimary();
      });
      return;
    }
    if (act === "submit") {
      setButtonBusy(btn, true, "提交中…");
      submitClone().catch((err) => toast(err.message, "err")).finally(() => {
        setButtonBusy(btn, false);
        syncClonePrimary();
      });
      return;
    }
    if (!cloneHasInput()) {
      toast("请先选择视频", "err");
      return;
    }
    setButtonBusy(btn, true, "开始中…");
    startClone().catch((err) => toast(err.message, "err")).finally(() => {
      setButtonBusy(btn, false);
      syncClonePrimary();
    });
  });
  $("clone-goto-key")?.addEventListener("click", () => setView("clone-settings"));
  $("clone-back")?.addEventListener("click", () => {
    const to = $("clone-back")?.dataset.cloneNav || "intake";
    rewindClone(to).catch((err) => toast(err.message, "err"));
  });
  $("clone-retry")?.addEventListener("click", () => {
    const btn = $("clone-retry");
    const all = btn?.dataset.cloneAll === "1";
    setButtonBusy(btn, true, "重试中…");
    retryClone({ all }).catch((err) => toast(err.message, "err")).finally(() => {
      setButtonBusy(btn, false);
      syncClonePrimary();
    });
  });
  $("clone-save-yike")?.addEventListener("click", () => {
    const payload = {
      yike_endpoint: $("clone-yike-endpoint")?.value.trim() || "",
    };
    const key = $("clone-yike-key")?.value.trim();
    if (key) payload.yike_key = key;
    if (!payload.yike_key && !state.clone.settings?.has_yike) {
      toast("请先填写万镜一刻 API Key", "err");
      return;
    }
    saveCloneSettings(payload, payload.yike_key ? "密钥已保存" : "已保存").catch((err) => toast(err.message, "err"));
  });
  $("clone-save-params")?.addEventListener("click", () => {
    const btn = $("clone-save-params");
    setButtonBusy(btn, true, "保存中…");
    saveCloneParams().catch((err) => toast(err.message, "err")).finally(() => setButtonBusy(btn, false));
  });
  $("page-clone")?.addEventListener("click", (e) => {
    const extracted = e.target.closest("[data-clone-extracted]");
    if (extracted?.dataset.cloneExtracted) {
      const row = (state.clone.extracted || []).find((item) => item.id === extracted.dataset.cloneExtracted);
      state.clone.extractedId = extracted.dataset.cloneExtracted;
      state.clone.localFile = null;
      state.clone.localPath = "";
      state.clone.localName = row?.title || row?.name || "已提取视频";
      if ($("clone-source")) $("clone-source").value = "";
      state.clone.forceIntake = true;
      paintClone();
      return;
    }
    const nav = e.target.closest("[data-clone-nav]");
    if (nav?.dataset.cloneNav && nav.id !== "clone-back") {
      rewindClone(nav.dataset.cloneNav).catch((err) => toast(err.message, "err"));
      return;
    }
    const retrySeg = e.target.closest("[data-clone-retry-seg]");
    if (retrySeg?.dataset.cloneRetrySeg) {
      retryClone({ segmentId: retrySeg.dataset.cloneRetrySeg }).catch((err) => toast(err.message, "err"));
      return;
    }
    const jobBtn = e.target.closest("[data-clone-job]");
    if (jobBtn?.dataset.cloneJob) {
      renderClone(jobBtn.dataset.cloneJob);
      return;
    }
    const rm = e.target.closest("[data-clone-rm]");
    if (rm?.dataset.cloneRm) {
      const [kind, id] = String(rm.dataset.cloneRm).split(":");
      const jobId = cloneJob().id;
      if (!jobId) return;
      api(`/api/clone/jobs/${encodeURIComponent(jobId)}/images/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/delete`, { method: "POST" })
        .then((job) => {
          state.clone.job = job;
          paintClone();
        })
        .catch((err) => toast(err.message, "err"));
      return;
    }
    const preview = e.target.closest("[data-clone-preview]");
    if (preview?.dataset.clonePreview) {
      openVideoModal("复刻成片", preview.dataset.clonePreview);
      return;
    }
    if (e.target.closest("[data-clone-open]")) {
      const jobId = cloneJob().id;
      if (!jobId) return;
      api(`/api/clone/jobs/${encodeURIComponent(jobId)}/open`, { method: "POST" }).catch((err) => toast(err.message, "err"));
    }
  });
  $("page-clone")?.addEventListener("click", (e) => {
    const drop = e.target.closest("[data-clone-drop]");
    if (!drop) return;
  });
  document.addEventListener("dragover", (e) => {
    if (!e.target.closest("[data-clone-drop]")) return;
    e.preventDefault();
  });
  $("page-clone")?.addEventListener("drop", (e) => {
    const drop = e.target.closest("[data-clone-drop]");
    if (!drop) return;
    e.preventDefault();
    uploadCloneImages(drop.dataset.cloneDrop, e.dataTransfer?.files).catch((err) => toast(err.message, "err"));
  });
  $("page-clone")?.addEventListener("click", (e) => {
    const drop = e.target.closest("[data-clone-drop]");
    if (!drop) return;
    e.preventDefault();
    const input = document.createElement("input");
    input.type = "file";
    input.accept = "image/jpeg,image/png,image/webp";
    input.multiple = true;
    input.addEventListener("change", () => {
      uploadCloneImages(drop.dataset.cloneDrop, input.files).catch((err) => toast(err.message, "err"));
    });
    input.click();
  });
}

function bind() {
  bindMaker();
  bindMixer();
  bindAiMixer();
  bindDoctor();
  bindClone();
  bindCanvas();
  $("video-modal-close")?.addEventListener("click", closeVideoModal);
  $("video-modal")?.addEventListener("click", (e) => {
    if (e.target?.dataset?.closeModal) closeVideoModal();
  });
  $("confirm-modal-cancel")?.addEventListener("click", () => finishConfirm(false));
  $("confirm-modal-ok")?.addEventListener("click", () => finishConfirm(true));
  $("confirm-modal")?.addEventListener("click", (e) => {
    if (e.target?.dataset?.closeConfirm) finishConfirm(false);
  });
  window.addEventListener("keydown", (e) => {
    if (e.defaultPrevented || document.body.classList.contains("studio-modal-open")) return;
    if (e.key === "Escape") {
      if ($("confirm-modal") && !$("confirm-modal").classList.contains("hidden")) {
        finishConfirm(false);
        return;
      }
      if ($("editor-modal") && !$("editor-modal").classList.contains("hidden")) {
        closeEditor();
        return;
      }
      if ($("video-modal") && !$("video-modal").classList.contains("hidden")) {
        closeVideoModal();
        return;
      }
      if ($("canvas-picker") && !$("canvas-picker").classList.contains("hidden")) {
        closeCanvasPicker();
        return;
      }
      if (typingTarget(e.target)) {
        e.target.blur();
        return;
      }
      if (isDeskView()) return;
      e.preventDefault();
      returnToDesk();
      return;
    }
    if (typingTarget(e.target)) return;
    if (["confirm-modal", "editor-modal", "video-modal", "canvas-picker"].some((id) => {
      const el = $(id);
      return el && !el.classList.contains("hidden");
    })) return;
    if (isDeskView() && /^[1-6]$/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
      const card = document.querySelector(`#desk-apps .desk-app-open[data-hotkey="${e.key}"]`);
      if (card?.dataset.view && visibleControl(card) && !card.disabled && !card.hasAttribute("data-soon")) {
        e.preventDefault();
        setView(card.dataset.view);
        requestAnimationFrame(focusPageTitle);
      }
      return;
    }
    const navItem = e.target?.closest?.(".nav-item, .rail-link, .tool-navigation [data-view]");
    const navRoot = navItem?.closest(".sidebar, .desk-rail, .tool-navigation");
    const navKeys = navRoot?.classList.contains("tool-navigation") ? ["ArrowLeft", "ArrowRight"] : ["ArrowUp", "ArrowDown"];
    if (navRoot && navKeys.includes(e.key)) {
      const items = [...navRoot.querySelectorAll(".nav-item, .rail-link, [data-view]")].filter((el) => visibleControl(el) && !el.disabled);
      const index = items.indexOf(navItem);
      if (index >= 0 && items.length) {
        e.preventDefault();
        const step = e.key === navKeys[1] ? 1 : -1;
        items[(index + step + items.length) % items.length].focus();
      }
      return;
    }
    /* 首页六张卡支持方向键漫游，焦点在卡片里即可，不必先 Tab 完整个页面 */
    if (!isDeskView() || !["ArrowRight", "ArrowLeft", "ArrowUp", "ArrowDown"].includes(e.key)) return;
    const opens = [...document.querySelectorAll("#desk-apps .desk-app-open")].filter((card) => visibleControl(card) && !card.disabled);
    const current = e.target?.closest?.(".desk-app")?.querySelector(".desk-app-open");
    if (!current || !opens.includes(current)) return;
    e.preventDefault();
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1;
    const next = (opens.indexOf(current) + step + opens.length) % opens.length;
    opens[next].focus();
  });
  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-soon]")) {
      toast("该功能暂未开放。");
      return;
    }
    const makerRm = e.target.closest("[data-maker-remove]");
    if (makerRm) {
      e.preventDefault();
      e.stopPropagation();
      removeMakerFile(Number(makerRm.dataset.makerRemove));
      return;
    }
    const makerDel = e.target.closest("[data-maker-delete]");
    if (makerDel?.dataset.makerDelete) {
      e.preventDefault();
      e.stopPropagation();
      deleteMakerProduct(makerDel.dataset.makerDelete).catch((err) => toast(err.message, "err"));
      return;
    }
    const makerPick = e.target.closest("[data-maker-pick]");
    if (makerPick?.dataset.makerPick) {
      pickMakerProduct(makerPick.dataset.makerPick).catch((err) => toast(err.message, "err"));
      return;
    }
    const makerFocusAdd = e.target.closest("[data-maker-focus-add]");
    if (makerFocusAdd) {
      e.preventDefault();
      focusExtractInput("maker-product-name");
      return;
    }
    const extractFocus = e.target.closest("[data-extract-focus]");
    if (extractFocus) {
      e.preventDefault();
      focusExtractInput("extract-urls");
      return;
    }
    const mixerPick = e.target.closest("[data-mixer-pick-material]");
    if (mixerPick) {
      e.preventDefault();
      pickMixerFolder("material").catch((err) => toast(err.message, "err"));
      return;
    }
    const aiMixerPick = e.target.closest("[data-ai-mixer-pick-material]");
    if (aiMixerPick) {
      e.preventDefault();
      pickAiMixerFolder("material").catch((err) => toast(err.message, "err"));
      return;
    }
    const makerDraft = e.target.closest("[data-maker-draft]");
    if (makerDraft?.dataset.makerDraft) {
      pickMakerDraft(makerDraft.dataset.makerDraft).catch((err) => toast(err.message, "err"));
      return;
    }
    const makerVid = e.target.closest("[data-maker-video]");
    if (makerVid?.dataset.makerVideo) {
      openVideoModal("分镜预览", makerVid.dataset.makerVideo);
      return;
    }
    const dubAdd = e.target.closest("[data-dub-add]");
    if (dubAdd) {
      e.preventDefault();
      addVideosForDub(dubAdd.dataset.dubAdd).catch((err) => toast(err.message, "err"));
      return;
    }
    const viewBtn = e.target.closest("button[data-view], a[data-view]");
    if (viewBtn?.dataset.view && !viewBtn.disabled) {
      e.preventDefault();
      setView(viewBtn.dataset.view);
    }
    const voicePreview = e.target.closest("[data-voice-preview]");
    if (voicePreview) {
      e.preventDefault();
      previewAzureVoice(voicePreview).catch((err) => toast(err.message, "err"));
    }
  });
  $("dock")?.addEventListener("click", (e) => {
    const retry = e.target.closest("[data-retry-job]");
    if (retry?.dataset.retryJob) {
      retryWipeJob(retry.dataset.retryJob, true).catch((err) => toast(err.message, "err"));
      return;
    }
    const resumeAll = e.target.closest("[data-resume-all]");
    if (resumeAll) {
      resumeAllPaused().catch((err) => toast(err.message, "err"));
      return;
    }
    const resume = e.target.closest("[data-resume]");
    if (resume?.dataset.resume) {
      resumeJob(resume.dataset.resume).catch((err) => toast(err.message, "err"));
      return;
    }
    const cancel = e.target.closest("[data-cancel]");
    if (cancel?.dataset.cancel) {
      cancelJob(cancel.dataset.cancel).catch((err) => toast(err.message, "err"));
      return;
    }
    const edit = e.target.closest("[data-edit]");
    if (edit?.dataset.edit) {
      openEditor(edit.dataset.edit).catch((err) => toast(err.message, "err"));
      return;
    }
  });
  $("preview-player")?.addEventListener("loadedmetadata", () => {
    const player = $("preview-player");
    if (player) applyPreviewRatio(player.videoWidth, player.videoHeight);
  });
  $("opt-erase-subtitle")?.addEventListener("change", () => {
    toggleWipePanel();
    syncPrimaryActions();
  });
  $("wipe-follow-tabs")?.addEventListener("click", (e) => {
    const button = e.target.closest("[data-follow]");
    if (button) onWipeFollowChange(button.dataset.follow);
  });
  $("wipe-mode-tabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-wipe]");
    if (btn) setWipeMode(btn.dataset.wipe);
  });
  $("wipe-presets")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-band]");
    if (btn) setWipeBand(btn.dataset.band);
  });
  $("wipe-redraw")?.addEventListener("click", (e) => {
    e.preventDefault();
    e.stopPropagation();
    const cfg = activeClip();
    if (cfg) cfg.hasBox = false;
    document.querySelectorAll("#wipe-presets [data-band]").forEach((btn) => btn.classList.remove("on"));
    updateWipeOverlay();
    renderFileList();
  });
  $("wipe-h")?.addEventListener("input", (e) => setWipeHeight(Number(e.target.value)));
  (function bindPlayerBar() {
    const player = $("preview-player");
    const seek = $("seek-bar");
    const label = $("time-label");
    const toggle = $("play-toggle");
    if (!player || !seek) return;
    let scrubbing = false;
    const fmt = (sec) => {
      if (!Number.isFinite(sec)) return "0:00";
      const m = Math.floor(sec / 60);
      const s = Math.floor(sec % 60);
      return `${m}:${String(s).padStart(2, "0")}`;
    };
    const paint = () => {
      const dur = player.duration || 0;
      if (!scrubbing && dur) seek.value = String(Math.round((player.currentTime / dur) * 1000));
      if (label) label.textContent = `${fmt(player.currentTime)} / ${fmt(dur)}`;
    };
    const setIcon = () => {
      if (!toggle) return;
      toggle.innerHTML = player.paused
        ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>'
        : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h4v14H7zM13 5h4v14h-4z"/></svg>';
    };
    player.addEventListener("timeupdate", paint);
    player.addEventListener("loadedmetadata", paint);
    player.addEventListener("play", setIcon);
    player.addEventListener("pause", setIcon);
    seek.addEventListener("pointerdown", () => { scrubbing = true; });
    const commit = () => {
      const dur = player.duration || 0;
      if (dur) player.currentTime = (Number(seek.value) / 1000) * dur;
      paint();
    };
    seek.addEventListener("input", () => { scrubbing = true; commit(); });
    seek.addEventListener("change", () => { commit(); scrubbing = false; });
    window.addEventListener("pointerup", () => { scrubbing = false; });
    toggle?.addEventListener("click", (e) => {
      e.stopPropagation();
      if (player.paused) player.play().catch(() => {});
      else player.pause();
    });
    setIcon();
  })();
  (function bindWipeBox() {
    const overlay = $("wipe-overlay");
    const box = $("wipe-band");
    if (!overlay || !box) return;
    let mode = "";
    let handle = "";
    let start = null;
    const pos = (e) => {
      const rect = overlay.getBoundingClientRect();
      const w = Math.max(1, rect.width);
      const h = Math.max(1, rect.height);
      return {
        x: Math.max(0, Math.min(1, (e.clientX - rect.left) / w)),
        y: Math.max(0, Math.min(1, (e.clientY - rect.top) / h)),
      };
    };
    const onMove = (e) => {
      if (!mode || !start) return;
      const p = pos(e);
      if (mode === "draw") {
        const x1 = Math.min(start.px, p.x);
        const y1 = Math.min(start.py, p.y);
        const x2 = Math.max(start.px, p.x);
        const y2 = Math.max(start.py, p.y);
        setWipeRegion({ x: x1, y: y1, w: Math.max(0.02, x2 - x1), h: Math.max(0.02, y2 - y1) });
      } else if (mode === "move") {
        setWipeRegion({
          x: start.x + (p.x - start.px),
          y: start.y + (p.y - start.py),
          w: start.w,
          h: start.h,
        });
      } else if (mode === "resize") {
        let { x, y, w, h } = start;
        const right = x + w;
        const bottom = y + h;
        if (handle.includes("w")) x = Math.min(p.x, right - 0.02);
        if (handle.includes("e")) w = Math.max(0.02, p.x - x);
        if (handle.includes("n")) y = Math.min(p.y, bottom - 0.02);
        if (handle.includes("s")) h = Math.max(0.02, p.y - y);
        if (handle.includes("w")) w = right - x;
        if (handle.includes("n")) h = bottom - y;
        setWipeRegion({ x, y, w, h });
      }
      updateWipeOverlay();
    };
    const onUp = () => {
      if (mode) {
        box.classList.remove("dragging");
        renderFileList();
      }
      mode = "";
      handle = "";
      start = null;
    };
    overlay.addEventListener("pointerdown", (e) => {
      if (overlay.classList.contains("hidden")) return;
      e.preventDefault();
      e.stopPropagation();
      const p = pos(e);
      const cfg = activeClip();
      if (!cfg) return;
      const hit = e.target.closest("[data-handle]");
      const mover = e.target.closest("[data-move]");
      box.classList.add("dragging");
      if (hit) {
        mode = "resize";
        handle = hit.dataset.handle || "";
        start = { ...clampWipeRegion(cfg.region), px: p.x, py: p.y };
      } else if (mover && cfg.hasBox) {
        mode = "move";
        start = { ...clampWipeRegion(cfg.region), px: p.x, py: p.y };
      } else {
        mode = "draw";
        start = { px: p.x, py: p.y };
        cfg.hasBox = true;
        setWipeRegion({ x: p.x, y: p.y, w: 0.02, h: 0.02 });
        document.querySelectorAll("#wipe-presets [data-band]").forEach((btn) => btn.classList.remove("on"));
        updateWipeOverlay();
      }
      try { overlay.setPointerCapture(e.pointerId); } catch (_) {}
    });
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    overlay.addEventListener("click", (e) => e.stopPropagation());
  })();
  const stage = $("dropzone");
  if (stage && window.ResizeObserver) {
    new ResizeObserver(() => layoutPreviewFrame()).observe(stage);
  }
  window.addEventListener("resize", () => {
    layoutPreviewFrame();
    layoutDockScroll();
  });
  const openPicker = () => {
    setSourceTab("file");
    $("file-input")?.click();
  };
  $("add-more-btn")?.addEventListener("click", (e) => {
    e.stopPropagation();
    openPicker();
  });
  $("dropzone")?.addEventListener("click", (e) => {
    if (e.target.closest("#subtitle-bar") || e.target.closest("#wipe-overlay") || e.target.closest("#wipe-band") || e.target.closest("#file-input")) return;
    if (state.sourceTab === "url") return;
    if (!state.files.length) {
      openPicker();
      return;
    }
    const player = $("preview-player");
    if (!player) return;
    try {
      if (player.paused) player.play().catch(() => {});
      else player.pause();
    } catch (_) {}
  });
  $("file-input")?.addEventListener("change", (e) => {
    addFiles(e.target.files);
    e.target.value = "";
  });
  $("file-list")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-remove]");
    if (btn) {
      const index = Number(btn.dataset.remove);
      const gone = state.files.splice(index, 1)[0];
      if (gone) state.clips.delete(fileKey(gone));
      if (state.activeIndex >= index && state.activeIndex > 0) state.activeIndex -= 1;
      renderFileList();
      syncWipeControls();
      return;
    }
    const pick = e.target.closest("[data-pick]");
    if (!pick) return;
    state.activeIndex = Number(pick.dataset.pick);
    renderFileList();
    syncWipeControls();
  });
  $("apply-all-btn")?.addEventListener("click", async () => {
    const cfg = activeClip();
    if (!cfg) return toast("先添加视频", "err");
    const boxed = state.files.filter((file) => clipConfig(file)?.hasBox).length;
    if (boxed > 1) {
      const ok = await askConfirm({
        title: "套用到全部视频",
        message: `有 ${boxed} 条已经单独框选过，会被当前这条的擦除范围覆盖。`,
        confirmText: "覆盖并套用",
        danger: true,
      });
      if (!ok) return;
    }
    state.files.forEach((file) => {
      state.clips.set(fileKey(file), { mode: cfg.mode, region: { ...cfg.region }, hasBox: cfg.hasBox });
    });
    renderFileList();
    toast(cfg.mode === "all_area" ? "已把「全画面清理」套用到全部视频" : "已把当前框选套用到全部视频");
  });
  $("clear-files-btn")?.addEventListener("click", async () => {
    if (!state.files.length) return;
    const ok = await askConfirm({
      title: "清空已添加的视频？",
      message: "不会删除电脑上的原文件。",
      confirmText: "清空",
      danger: true,
    });
    if (!ok) return;
    state.files = [];
    state.clips.clear();
    state.activeIndex = 0;
    renderFileList();
    syncWipeControls();
    toast("已清空全部视频");
  });
  ["dragenter", "dragover"].forEach((name) => {
    $("dropzone")?.addEventListener(name, (e) => {
      e.preventDefault();
      $("dropzone")?.classList.add("drag");
    });
  });
  ["dragleave", "drop"].forEach((name) => {
    $("dropzone")?.addEventListener(name, (e) => {
      e.preventDefault();
      $("dropzone")?.classList.remove("drag");
    });
  });
  $("dropzone")?.addEventListener("drop", (e) => {
    setSourceTab("file");
    addFiles(e.dataTransfer?.files || []);
  });
  $("wipe-btn")?.addEventListener("click", () => startBatch("wipe"));
  $("top-create")?.addEventListener("click", () => {
    const act = $("top-create")?.dataset.act || "wipe";
    if (act === "folder") {
      api("/api/open-downloads", { method: "POST" }).catch((err) => toast(err.message, "err"));
      return;
    }
    if (act === "dub") {
      addVideosForDub(state.view).catch((err) => toast(err.message, "err"));
      return;
    }
    if (act === "wipe-add") {
      if (state.view !== "wipe") setView("wipe");
      $("add-more-btn")?.click();
      return;
    }
    setView("wipe");
  });
  $("dub-file-input")?.addEventListener("change", (e) => {
    const files = [...(e.target.files || [])];
    e.target.value = "";
    if (!files.length) return;
    const mode = pendingDubImportMode || (state.view === "dub-edit" ? "manual" : "auto");
    pendingDubImportMode = "";
    importFilesToDub(files, mode)
      .then((data) => showImportedReady(data, files.length))
      .catch((err) => toast(err.message, "err"));
  });
  document.querySelectorAll("#page-dub-auto .stage-card, #page-dub-edit .stage-card").forEach((card) => {
    card.addEventListener("dragover", (e) => {
      e.preventDefault();
      card.classList.add("drag");
    });
    ["dragleave", "drop"].forEach((name) => {
      card.addEventListener(name, () => card.classList.remove("drag"));
    });
    card.addEventListener("drop", (e) => {
      e.preventDefault();
      const page = card.closest(".page");
      const mode = page?.id === "page-dub-edit" ? "manual" : "auto";
      const files = [...(e.dataTransfer?.files || [])];
      if (!files.length) return;
      importFilesToDub(files, mode)
        .then((data) => showImportedReady(data, files.length))
        .catch((err) => toast(err.message, "err"));
    });
  });
  $("dev-reload")?.addEventListener("click", reloadUi);
  $("reload-window")?.addEventListener("click", reloadUi);
  document.querySelectorAll("[data-refresh-ready]").forEach((btn) => {
    btn.addEventListener("click", () => {
      refreshReadyAssets({ force: true, toastResult: true }).catch((err) => toast(err.message, "err"));
    });
  });
  document.querySelectorAll("[data-save-dub]").forEach((btn) => {
    btn.addEventListener("click", () => {
      saveDubSettings().catch((err) => toast(err.message, "err"));
    });
  });
  document.querySelectorAll("[data-dub-field]").forEach((el) => {
    if (!/^(SELECT|INPUT)$/.test(el.tagName)) return;
    el.addEventListener("change", () => scheduleSaveDub());
  });
  allDubFields("target-lang").forEach((el) => {
    el.addEventListener("change", () => {
      const lang = el.value || "vi";
      fillAzureVoices(
        (state.data?.local_dub?.voices_by_lang || {})[lang] || state.data?.local_dub?.voices,
        dubField("azure-voice")?.value,
      );
    });
  });
  $("dub-all-btn")?.addEventListener("click", () => {
    dubAllAssets(false).catch((err) => toast(err.message, "err"));
  });
  $("dub-reall-btn")?.addEventListener("click", async () => {
    const ok = await askConfirm({
      title: "全部重新配音？",
      message: "将重新处理已配音素材，并按实际处理再次计费。",
      confirmText: "重新配音",
      danger: true,
    });
    if (!ok) return;
    dubAllAssets(true).catch((err) => toast(err.message, "err"));
  });
  $("dub-edit-all-btn")?.addEventListener("click", () => {
    dubAllAssets(false).catch((err) => toast(err.message, "err"));
  });
  $("library-open-folder")?.addEventListener("click", () => {
    api("/api/open-downloads", { method: "POST" }).catch((err) => toast(err.message, "err"));
  });
  $("extract-start-btn")?.addEventListener("click", () => {
    startExtract().catch((err) => toast(err.message, "err"));
  });
  $("extract-select-all")?.addEventListener("click", () => {
    document.querySelectorAll("#extract-list input[type=checkbox]:not(:disabled)").forEach((el) => { el.checked = true; extractSelection.set(el.value, true); });
    syncExtractSelection();
  });
  $("extract-select-none")?.addEventListener("click", () => {
    document.querySelectorAll("#extract-list input[type=checkbox]:not(:disabled)").forEach((el) => { el.checked = false; extractSelection.set(el.value, false); });
    syncExtractSelection();
  });
  $("extract-list")?.addEventListener("change", (event) => {
    const input = event.target.closest('input[type=checkbox]');
    if (!input) return;
    extractSelection.set(input.value, input.checked);
    syncExtractSelection();
  });
  $("extract-download-selected")?.addEventListener("click", () => {
    downloadExtractSelection().catch((err) => toast(err.message, "err"));
  });
  $("extract-list")?.addEventListener("click", (e) => {
    const retry = e.target.closest("[data-extract-retry]");
    if (retry?.dataset.extractRetry) {
      e.preventDefault();
      e.stopPropagation();
      api("/api/extract/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: retry.dataset.extractRetry }),
      }).then((data) => {
        if ($("extract-status")) $("extract-status").textContent = "正在重试…";
        pollExtract(data.batch_id);
      }).catch((err) => toast(err.message, "err"));
      return;
    }
    const wipeOne = e.target.closest("[data-extract-wipe]");
    if (wipeOne?.dataset.extractWipe) {
      e.preventDefault();
      e.stopPropagation();
      importExtractedOne(wipeOne.dataset.extractWipe).catch((err) => toast(err.message, "err"));
      return;
    }
    const btn = e.target.closest("[data-extract-download]");
    if (!btn) return;
    e.preventDefault();
    e.stopPropagation();
    downloadExtractFile(btn.dataset.extractDownload).catch((err) => toast(err.message, "err"));
  });
  $("extract-import-selected")?.addEventListener("click", () => {
    importExtracted(false).catch((err) => toast(err.message, "err"));
  });
  $("extract-import-all")?.addEventListener("click", () => {
    importExtracted(true).catch((err) => toast(err.message, "err"));
  });
  $("extract-import-dub")?.addEventListener("click", () => {
    importExtractedToDub().catch((err) => toast(err.message, "err"));
  });
  $("home-tasks")?.addEventListener("click", async (e) => {
    if (e.target.closest("button:disabled, [data-disabled]")) return;
    const preview = e.target.closest("[data-preview]");
    const download = e.target.closest("[data-download]");
    const reveal = e.target.closest("[data-reveal]");
    try {
      if (download?.dataset.download) {
        window.location.href = `/api/ready-assets/${download.dataset.download}/media?download=1`;
        return;
      }
      const srt = e.target.closest("[data-srt]");
      if (srt?.dataset.srt) {
        window.location.href = `/api/ready-assets/${srt.dataset.srt}/srt?download=1`;
        return;
      }
      if (reveal?.dataset.reveal) {
        await api(`/api/ready-assets/${reveal.dataset.reveal}/reveal`, { method: "POST" });
        toast("已在文件管理器中定位成片");
        return;
      }
      if (preview?.dataset.preview) {
        previewAsset(preview.dataset.preview);
      }
    } catch (err) {
      toast(err.message, "err");
    }
  });
  $("task-list")?.addEventListener("click", async (e) => {
    if (e.target.closest("button:disabled, [data-disabled]")) return;
    const preview = e.target.closest("[data-preview]");
    const download = e.target.closest("[data-download]");
    const reveal = e.target.closest("[data-reveal]");
    try {
      if (download?.dataset.download) {
        window.location.href = `/api/ready-assets/${download.dataset.download}/media?download=1`;
        return;
      }
      const srt = e.target.closest("[data-srt]");
      if (srt?.dataset.srt) {
        window.location.href = `/api/ready-assets/${srt.dataset.srt}/srt?download=1`;
        return;
      }
      if (reveal?.dataset.reveal) {
        await api(`/api/ready-assets/${reveal.dataset.reveal}/reveal`, { method: "POST" });
        toast("已在文件管理器中定位成片");
        return;
      }
      if (preview?.dataset.preview) {
        previewAsset(preview.dataset.preview);
      }
    } catch (err) {
      toast(err.message, "err");
    }
  });
  $("operator-client-mode")?.addEventListener("change", async (e) => {
    const enabled = Boolean(e.target.checked);
    if (enabled) {
      const ok = await askConfirm({
        title: "打开客户模式",
        message: "打开后密钥和运营入口会收起，客户只看到余额。请确认密钥都已填好、余额已充过。",
        confirmText: "打开",
      });
      if (!ok) {
        e.target.checked = false;
        return;
      }
    }
    api("/api/operator/client-mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    }).then(() => {
      toast(enabled ? "已打开客户模式，客户按余额扣费" : "已关闭客户模式");
      return refresh();
    }).catch((err) => {
      e.target.checked = !enabled;
      toast(err.message, "err");
    });
  });
  document.querySelectorAll("[data-ready-list]").forEach((list) => {
    list.addEventListener("click", async (e) => {
    const resume = e.target.closest("[data-resume]");
    const dub = e.target.closest("[data-dub]");
    const remove = e.target.closest("[data-remove]");
    const preview = e.target.closest("[data-preview]");
    const download = e.target.closest("[data-download]");
    const reveal = e.target.closest("[data-reveal]");
    const retryWipe = e.target.closest("[data-retry-wipe]");
    const cancel = e.target.closest("[data-cancel]");
    const srt = e.target.closest("[data-srt]");
    try {
      if (resume?.dataset.resume) {
        await resumeJob(resume.dataset.resume);
        return;
      }
      if (cancel?.dataset.cancel) {
        await cancelJob(cancel.dataset.cancel);
        return;
      }
      const editBtn = e.target.closest("[data-edit]");
      if (editBtn?.dataset.edit) {
        await openEditor(editBtn.dataset.edit);
        return;
      }
      if (download) {
        window.location.href = `/api/ready-assets/${download.dataset.download}/media?download=1`;
        return;
      }
      if (srt?.dataset.srt) {
        window.location.href = `/api/ready-assets/${srt.dataset.srt}/srt?download=1`;
        return;
      }
      if (reveal) {
        await api(`/api/ready-assets/${reveal.dataset.reveal}/reveal`, { method: "POST" });
        toast("已在文件管理器中定位成片");
        return;
      }
      if (retryWipe) {
        await retryWipeJob(retryWipe.dataset.retryWipe);
        return;
      }
      if (dub) {
        if (dub.dataset.redo) {
          const ok = await askConfirm({
            title: "重新配音？",
            message: "重新处理将再次计费。",
            confirmText: "重新配音",
            danger: true,
          });
          if (!ok) return;
        }
        await dubAsset(dub.dataset.dub);
        return;
      }
      if (remove) {
        const jobId = remove.dataset.removeJob || "";
        const ok = await askConfirm({
          title: "删除这条任务？",
          message: "不会删除电脑上的视频文件。",
          confirmText: "删除",
          danger: true,
        });
        if (!ok) return;
        const qs = new URLSearchParams({ delete_file: "0" });
        if (jobId) qs.set("job_id", jobId);
        const data = await api(`/api/ready-assets/${remove.dataset.remove}?${qs}`, { method: "DELETE" });
        toast("已删除任务");
        if (data.queue) renderQueue(data.queue);
        if (data.items) renderReadyAssets(data.items, true);
        else await refreshReadyAssets({ force: true });
        await refresh();
        return;
      }
      if (preview) {
        openVideoModal(preview.closest(".ready-card")?.querySelector("strong")?.textContent || "预览", `/api/ready-assets/${preview.dataset.preview}/media`, preview.dataset.preview);
        return;
      }
    } catch (err) {
      toast(err.message, "err");
    }
    });
  });
  $("next-clip-btn")?.addEventListener("click", () => {
    const tip = $("save-wipe-tip");
    if (!state.files.length) return toast("先添加视频", "err");
    if (state.activeIndex >= state.files.length - 1) {
      if (tip) {
        tip.textContent = "已经是最后一条了";
        setTimeout(() => { tip.textContent = ""; }, 2500);
      }
      return;
    }
    state.activeIndex += 1;
    renderFileList();
    syncWipeControls();
    const file = state.files[state.activeIndex];
    if (tip) {
      tip.textContent = `第 ${state.activeIndex + 1}/${state.files.length} 条：${file?.name || ""}`;
      setTimeout(() => { tip.textContent = ""; }, 3000);
    }
    document.querySelector(".clip-chip.active")?.scrollIntoView({ block: "nearest" });
  });
  $("save-goodline-key")?.addEventListener("click", () => {
    saveGoodlineSettings().catch((err) => toast(err.message, "err"));
  });
  $("operator-unlock-btn")?.addEventListener("click", () => {
    operatorUnlock().catch((err) => toast(err.message, "err"));
  });
  $("operator-set-pin-btn")?.addEventListener("click", () => {
    operatorSetPin().catch((err) => toast(err.message, "err"));
  });
  $("operator-change-pin-btn")?.addEventListener("click", () => {
    operatorChangePin().catch((err) => toast(err.message, "err"));
  });
  $("operator-lock-btn")?.addEventListener("click", () => {
    operatorLock().catch((err) => toast(err.message, "err"));
  });
  $("operator-add-credits-btn")?.addEventListener("click", () => {
    operatorAddCredits().catch((err) => toast(err.message, "err"));
  });
  $("editor-modal-close")?.addEventListener("click", closeEditor);
  $("editor-modal")?.addEventListener("click", (e) => {
    if (e.target?.dataset?.closeEditor) closeEditor();
  });
  $("editor-add-row")?.addEventListener("click", () => addEditorRow());
  $("editor-save")?.addEventListener("click", () => {
    saveEditor("both").catch((err) => toast(err.message, "err"));
  });
  $("editor-translate")?.addEventListener("click", () => {
    submitEditor("translate").catch((err) => toast(err.message, "err"));
  });
  $("editor-dub")?.addEventListener("click", () => {
    submitEditor("dub").catch((err) => toast(err.message, "err"));
  });
  $("editor-body")?.addEventListener("click", (e) => {
    const del = e.target.closest("[data-del-row]");
    if (!del) return;
    del.closest("tr")?.remove();
    reindexEditor();
    syncEditorActions();
  });
  $("editor-body")?.addEventListener("input", () => syncEditorActions());
  /* 1.4.0：点句子序号跳到画面对应位置；质检摘要里的「第 N 句」直达问题句 */
  $("editor-body")?.addEventListener("focusin", (e) => {
    const tr = e.target.closest("tr");
    if (!tr) return;
    const index = [...$("editor-body").children].indexOf(tr) + 1;
    if (index > 0 && !tr.classList.contains("is-current")) focusEditorRow(index);
  });
  $("editor-qc")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-qc-jump]");
    if (btn) focusEditorRow(btn.dataset.qcJump);
  });
  $("save-deepseek-key")?.addEventListener("click", () => {
    saveLocalDubSettings().catch((err) => toast(err.message, "err"));
  });
  $("save-cos-settings")?.addEventListener("click", () => {
    saveCosSettings().catch((err) => toast(err.message, "err"));
  });

  (function bindSettingsSubtitleDrag() {
    const bar = $("settings-subtitle-bar");
    const screen = $("settings-subtitle-screen");
    if (!bar || !screen) return;
    let dragging = false;
    const apply = (e) => {
      const rect = screen.getBoundingClientRect();
      const y = 1 - (e.clientY - rect.top) / rect.height;
      setSubtitleY(y);
    };
    screen.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      dragging = true;
      bar.classList.add("is-dragging");
      screen.classList.add("is-dragging");
      try { screen.setPointerCapture(e.pointerId); } catch (_) {}
      apply(e);
    });
    screen.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      apply(e);
    });
    const endDrag = () => {
      if (!dragging) return;
      dragging = false;
      bar.classList.remove("is-dragging");
      screen.classList.remove("is-dragging");
      saveSubtitleY().catch((err) => toast(err.message, "err"));
    };
    screen.addEventListener("pointerup", endDrag);
    screen.addEventListener("pointercancel", () => {
      dragging = false;
      bar.classList.remove("is-dragging");
      screen.classList.remove("is-dragging");
    });
  })();

  async function saveSubtitleY() {
    await api("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ subtitle_pos_y: state.subtitleY ?? 0.2 }),
    });
    const tip = $("subtitle-save-tip");
    if (tip) {
      tip.textContent = "已保存";
      setTimeout(() => { if (tip) tip.textContent = "松手即保存"; }, 1600);
    }
  }
  $("wipe-provider-select")?.addEventListener("change", (e) => {
    saveWipeProvider(e.target.value).catch((err) => toast(err.message, "err"));
  });
  $("settings-wipe-provider")?.addEventListener("change", (e) => {
    if ($("wipe-provider-select")) $("wipe-provider-select").value = e.target.value;
  });
  $("save-dir")?.addEventListener("click", async () => {
    try {
      await api("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ download_dir: $("download-dir")?.value.trim() || "" }),
      });
      toast("下载目录已保存");
    } catch (err) {
      toast(err.message, "err");
    }
  });
  $("open-folder")?.addEventListener("click", () => {
    api("/api/open-downloads", { method: "POST" }).catch((err) => toast(err.message, "err"));
  });
  $("desk-open-folder")?.addEventListener("click", () => {
    api("/api/open-downloads", { method: "POST" }).catch((err) => toast(err.message, "err"));
  });
  $("appbar-open-folder")?.addEventListener("click", () => {
    api("/api/open-downloads", { method: "POST" }).catch((err) => toast(err.message, "err"));
  });
  $("compact-nav")?.addEventListener("change", (event) => setView(event.target.value));
  $("extract-paste")?.addEventListener("click", async () => {
    try {
      const text = await navigator.clipboard.readText();
      const box = $("extract-urls");
      if (!box) return;
      box.value = [box.value.trim(), String(text || "").trim()].filter(Boolean).join("\n");
    } catch (err) {
      toast(err.message || "无法读取剪贴板", "err");
    }
  });
  $("extract-clear")?.addEventListener("click", () => {
    if ($("extract-urls")) $("extract-urls").value = "";
  });
  requestAnimationFrame(layoutDockScroll);
}

let wasBusy = false;
let lastSucceed = -1;
let lastBootstrapAt = 0;
let lastQueuePhaseSig = "";

/* ---------- C5 · 队列轮询：只读 /api/job + /api/bootstrap，不改后端 ---------- */
async function loop() {
  try {
    const pending = [];
    const data = await api("/api/job");
    if (data.queue) {
      state.data = state.data || {};
      state.data.queue = data.queue;
      renderQueue(data.queue);
      if (isDeskView()) renderDesk();
    }
    if (isMakerView() && state.maker?.film?.busy) pending.push(refreshMakerFilm());
    if (state.mixer?.job?.running) {
      pending.push(api("/api/mixer/status").then((job) => {
        state.mixer.job = job;
        if (state.view === "mixer") paintMixer();
        if (isDeskView()) renderDesk();
      }));
    }
    if (state.aiMixer?.job?.running) {
      pending.push(api("/api/ai-mixer/status").then((job) => {
        state.aiMixer.job = job;
        if (state.view === "mixer-ai") paintAiMixer();
        if (isDeskView()) renderDesk();
      }));
    }
    if (state.doctor?.job?.running) {
      const jobAtRequest = state.doctor.job;
      const sequenceAtRequest = doctorRenderSequence;
      pending.push(api("/api/doctor/status").then((job) => {
        if (state.doctor.job === jobAtRequest && sequenceAtRequest === doctorRenderSequence) state.doctor.job = job;
        if (job?.id) {
          const jobs = state.doctor.jobs || [];
          const idx = jobs.findIndex((row) => row.id === job.id);
          if (idx >= 0) jobs[idx] = job;
          else jobs.unshift(job);
          state.doctor.jobs = jobs;
        }
        if (isDoctorView()) paintDoctor();
        if (isDeskView()) renderDesk();
      }));
    }
    if (state.clone?.job?.running) {
      const jobAtRequest = state.clone.job;
      const sequenceAtRequest = cloneRenderSequence;
      pending.push(api("/api/clone/status").then((job) => {
        if (state.clone.job === jobAtRequest && sequenceAtRequest === cloneRenderSequence) state.clone.job = job;
        if (job?.id) {
          const jobs = state.clone.jobs || [];
          const idx = jobs.findIndex((row) => row.id === job.id);
          if (idx >= 0) jobs[idx] = job;
          else jobs.unshift(job);
          state.clone.jobs = jobs;
        }
        if (isCloneView()) paintClone();
        if (isDeskView()) renderDesk();
      }));
    }
    if (canvasBusy()) {
      const id = state.canvas.boardId || "";
      const query = id ? `?board=${encodeURIComponent(id)}` : "";
      pending.push(api(`/api/canvas/status${query}`).then((data) => {
        applyCanvasBoot(data, { layout: false });
        if (state.view === "canvas-image" || state.view === "canvas-video" || state.view === "canvas-edit") {
          if (state.view === "canvas-edit") paintCanvasWorld();
          paintCanvasHistory();
        }
        if (isDeskView()) renderDesk();
      }));
    }
    if (data.goodline) renderGoodlineQuota(data.goodline);
    const busy = (data.queue?.active || 0) + (data.queue?.queued || 0);
    const succeed = data.queue?.succeed || 0;
    const phaseSig = JSON.stringify((data.queue?.jobs || []).map((job) => [job.id, job.phase]));
    const needsBootstrap = !state.data?.product || phaseSig !== lastQueuePhaseSig
      || succeed !== lastSucceed || (wasBusy && !busy) || Date.now() - lastBootstrapAt >= 15000;
    // Finish auxiliary requests before the next polling cycle; no overlaps on slow endpoints.
    if (!needsBootstrap && isDubView()) pending.push(refreshReadyAssets());
    await Promise.allSettled(pending);
    if (needsBootstrap) {
      const boot = await api("/api/bootstrap");
      applyBootstrap(boot, false);
      lastBootstrapAt = Date.now();
    }
    lastQueuePhaseSig = phaseSig;
    window.dispatchEvent(new CustomEvent("studio:datachange"));
    wasBusy = busy > 0;
    lastSucceed = succeed;
    setBackendOffline(false);
  } catch (err) {
    /* 必须往外抛：scheduleLoop 靠异常计数做指数退避，吞掉就等于没有退避。 */
    setBackendOffline(true);
    throw err;
  }
}

window.addEventListener("beforeunload", revokePreview);
bind();
setSourceTab("file");
onWipeFollowChange(wipeFollowMode());
function bootView() {
  // 支持通过 ?view=xxx 直接打开指定页面（深链接 / 调试截图）。
  const wanted = new URLSearchParams(location.search).get("view");
  return wanted && TITLES[wanted] && viewEnabled(wanted) ? wanted : "desk";
}
refresh()
  .then(() => setView(bootView()))
  .catch((err) => {
    markStatusCheckFailed();
    toast(err?.message || "工作区加载失败，请刷新界面或重新打开软件。", "err");
  });

/* ---------- B01 · 轮询：递归 setTimeout + 失败退避 + 页面隐藏时暂停 ----------
   原来用 setInterval(loop, 1500)：永不终止、失败不降频、切到后台仍在跑。
   改为递归 setTimeout，并按连续失败次数指数退避（1.5s→3s→6s…上限 30s）；
   页面隐藏（document.hidden）时跳过本轮，避免后台空转。 */
const LOOP_BASE_MS = 1500;
const LOOP_MAX_MS = 30000;
let loopFailures = 0;
let loopTimer = null;
let loopRunning = false;

function loopDelayMs() {
  const backoff = LOOP_BASE_MS * Math.pow(2, Math.min(loopFailures, 5));
  return Math.min(backoff, LOOP_MAX_MS);
}

function scheduleLoop() {
  if (loopRunning) return;
  if (loopTimer !== null) clearTimeout(loopTimer);
  loopTimer = setTimeout(async () => {
    loopTimer = null;
    if (document.hidden) {
      // 页面不可见：不轮询，等重新可见时立即恢复
      loopTimer = null;
      return;
    }
    loopRunning = true;
    try {
      await loop();
      loopFailures = 0;
    } catch (_) {
      loopFailures += 1;
    } finally {
      loopRunning = false;
      scheduleLoop();
    }
  }, loopDelayMs());
}

// 页面从后台回到前台时立即补一次，并重置退避
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    loopFailures = 0;
    scheduleLoop();
  }
});

scheduleLoop();


/* ---------- C4 · 素材卡：data-* 动作钩子冻结，仅做空值加固 ---------- */
function readyAssetCard(item) {
  const sizeMb = formatSize(item.size);
  const when = formatStamp(item.created_at);
  const status = String(item.status || "ready");
  const progress = item.progress || null;
  const percent = Number(progress?.percent ?? item.percent ?? 0);
  const phaseText = item.phase_text || progress?.phase_text || "";
  const message = item.message || progress?.message || "";
  const failed = status === "failed" || Boolean(progress?.failed);
  const running = Boolean(progress?.running) && !failed;
  let statusText = "待配音";
  if (item.missing) statusText = "文件缺失";
  else if (failed) statusText = "失败";
  else if (status === "paused" || progress?.paused) statusText = "已暂停";
  else if (status === "awaiting_edit" || progress?.awaiting_edit) statusText = "待编辑字幕";
  else if (status === "wiping" || (item.virtual && !failed)) statusText = phaseText || "去水印中";
  else if (status === "dubbing" || status === "submitted") statusText = phaseText || "配音中";
  else if (status === "dubbed") statusText = "配音完成";
  else if (status === "ready") statusText = "待配音";
  const metaBits = [when, sizeMb];
  if (!running) metaBits.push(statusText);
  const meta = metaBits.filter(Boolean).join(" · ");
  const canDub = (!item.missing && !item.virtual) && !running;
  const canRetryWipe = Boolean(item.virtual && failed && item.job_id);
  const showBar = running || (failed && percent > 0);
  const bar = showBar
    ? `<div class="ready-progress">
        <div class="ready-progress-track"><span style="width:${Math.max(4, Math.min(100, percent))}%"></span></div>
        <div class="ready-progress-meta"><b>${Math.round(percent)}%</b><span>${esc(message || statusText)}</span></div>
      </div>`
    : "";
  let actions = "";
  if (canRetryWipe) {
    actions = `<button type="button" class="btn ink sm" data-retry-wipe="${esc(item.job_id)}">重试</button><span class="pill err">失败</span>`;
  } else if (item.virtual) {
    const cancelId = (running || status === "wiping") ? (item.job_id || "") : "";
    actions = `${cancelId ? `<button type="button" class="btn outline sm" data-cancel="${esc(cancelId)}">取消</button>` : ""}<span class="pill">${esc(statusText)}</span>`;
  } else if (status === "awaiting_edit" || progress?.awaiting_edit) {
    const editId = progress?.job_id || item.dub_job_id || "";
    actions = `${editId
      ? `<button type="button" class="btn ink sm" data-edit="${esc(editId)}" title="核对中文后再翻译配音">编辑字幕</button>`
      : `<span class="pill">${esc(statusText)}</span>`}
      ${editId ? `<button type="button" class="btn outline sm" data-cancel="${esc(editId)}">取消</button>` : ""}
      <button type="button" class="btn outline sm" data-preview="${esc(item.id)}" ${item.missing ? "disabled" : ""}>预览</button>
      <button type="button" class="icon-btn danger" data-remove="${esc(item.id)}" data-remove-job="${esc(editId)}" title="删除这条任务，不删电脑上的视频文件">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>
      </button>`;
  } else if (status === "paused" || progress?.paused) {
    const resumeId = progress?.job_id || item.dub_job_id || "";
    actions = `${resumeId
      ? `<button type="button" class="btn ink sm" data-resume="${esc(resumeId)}" title="从暂停处继续，不会重复扣已完成步骤的余额">恢复</button>`
      : `<span class="pill">${esc(statusText)}</span>`}
      ${resumeId ? `<button type="button" class="btn outline sm" data-cancel="${esc(resumeId)}">取消</button>` : ""}
      <button type="button" class="btn outline sm" data-preview="${esc(item.id)}" ${item.missing ? "disabled" : ""}>预览</button>
      <button type="button" class="icon-btn danger" data-remove="${esc(item.id)}" title="仅从列表移除，不删文件">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>
      </button>`;
  } else {
    const dubbed = status === "dubbed";
    const dubBtnText = dubbed
      ? "重新配音"
      : failed
        ? "重试"
        : (state.view === "dub-edit" ? "开始识别" : "自动配音");
    const workBtn = canDub
      ? `<button type="button" class="btn ${dubbed ? "ghost" : "ink"} sm" data-dub="${esc(item.id)}" ${dubbed ? 'data-redo="1"' : ""} title="${dubbed ? "重新处理将再次计费" : (state.view === "dub-edit" ? "识别中文与时间轴" : "识别、翻译与配音")}">${dubBtnText}</button>`
      : `<span class="pill ${failed ? "err" : dubbed ? "ok" : ""}">${esc(statusText)}</span>`;
    const downloadBtn = dubbed
      ? `<button type="button" class="btn ink sm" data-download="${esc(item.id)}" ${item.missing ? 'disabled title="本地成片文件缺失"' : 'title="下载成片"'}>下载</button>`
      : "";
    const srtBtn = dubbed && item.has_srt
      ? `<button type="button" class="btn outline sm" data-srt="${esc(item.id)}" ${item.missing ? 'disabled title="本地成片文件缺失"' : 'title="下载外挂字幕"'}>字幕</button>`
      : "";
    const cancelId = (!canDub && (running || status === "dubbing" || status === "submitted" || status === "wiping"))
      ? (progress?.job_id || item.dub_job_id || item.job_id || "")
      : "";
    const cancelBtn = cancelId
      ? `<button type="button" class="btn outline sm" data-cancel="${esc(cancelId)}">取消</button>`
      : "";
    actions = `${downloadBtn}${srtBtn}${workBtn}${cancelBtn}
      <button type="button" class="btn outline sm" data-preview="${esc(item.id)}" ${item.missing ? "disabled" : ""}>预览</button>
      <button type="button" class="icon-btn danger" data-remove="${esc(item.id)}" title="仅从列表移除，不删文件">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>
      </button>`;
  }
  return `<article class="ready-card ${status !== "ready" ? "is-submitted" : ""} ${item.missing ? "is-missing" : ""} ${running ? "is-running" : ""} ${failed ? "is-failed" : ""}" data-id="${esc(item.id)}">
    <span class="ready-thumb" aria-hidden="true">
      <svg viewBox="0 0 24 24"><path d="M4 6h11a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2z"/><path d="m17 10 5-3v10l-5-3"/></svg>
    </span>
    <div class="ready-main">
      <strong title="${esc(item.name || "未命名")}">${esc(item.name || "未命名")}</strong>
      <span class="meta">${esc(meta)}</span>
      ${bar}
    </div>
    <div class="ready-actions">${actions}</div>
  </article>`;
}

let lastReadySig = "";

function renderReadyAssets(items, force = false) {
  const lists = [...document.querySelectorAll("[data-ready-list]")];
  if (!lists.length) return;
  const rows = items || [];
  state.readyItems = rows;
  if (state.data) state.data.ready_assets = rows;
  const sig = JSON.stringify(rows) + "|" + state.view;
  if (!force && sig === lastReadySig) return;
  lastReadySig = sig;

  lists.forEach((list) => {
    const page = list.closest(".page");
    const view = page?.id === "page-dub-edit" ? "dub-edit" : "dub-auto";
    const filtered = rowsForDubView(rows, view);
    page?.classList.toggle("has-ready-items", filtered.length > 0);
    const buckets = readyBuckets(filtered);
    const { wiping, failed, paused, editing, pending, history } = buckets;
    const parts = [];
    if (wiping.length) {
      parts.push(`<div class="ready-section-title">去水印进行中 · ${wiping.length}</div>`);
      parts.push(...wiping.map(readyAssetCard));
    }
    if (editing.length) {
      parts.push(`<div class="ready-section-title">待编辑字幕 · ${editing.length}</div>`);
      parts.push(...editing.map(readyAssetCard));
    }
    if (paused.length) {
      parts.push(`<div class="ready-section-title">已暂停 · ${paused.length}</div>`);
      parts.push(...paused.map(readyAssetCard));
    }
    if (failed.length) {
      parts.push(`<div class="ready-section-title">失败 · ${failed.length}</div>`);
      parts.push(...failed.map(readyAssetCard));
    }
    if (pending.length) {
      parts.push(`<div class="ready-section-title">${view === "dub-edit" ? "待识别" : "待配音"} · ${pending.length}</div>`);
      parts.push(...pending.map(readyAssetCard));
    }
    if (history.length) {
      parts.push(`<div class="ready-section-title">本批已处理 · ${history.length}</div>`);
      parts.push(...history.map(readyAssetCard));
    }
    paintList(list, filtered.length ? parts.join("") : "");
    page?.querySelector("[data-ready-loading]")?.classList.add("hidden");
    const empty = page?.querySelector("[data-ready-empty]");
    if (empty) empty.classList.toggle("hidden", filtered.length > 0);
    const count = page?.querySelector("[data-ready-count]");
    if (count) {
      const n = view === "dub-edit" ? pending.length + editing.length : pending.length;
      count.textContent = String(n);
      count.classList.toggle("hidden", !n);
    }
    const hint = page?.querySelector("[data-dub-hint]");
    if (hint) hint.textContent = dubHintText(view, buckets);
  });
  syncPrimaryActions();
  renderJobChip();
}

async function refreshReadyAssets(opts = {}) {
  const force = Boolean(opts.force);
  const toastResult = Boolean(opts.toastResult);
  const buttons = [...document.querySelectorAll("[data-refresh-ready]")];
  if (toastResult) buttons.forEach((btn) => btn.classList.add("is-busy"));
  try {
    const data = await api("/api/ready-assets");
    renderReadyAssets(data.items || [], force);
    if (data.goodline) renderGoodlineQuota(data.goodline);
    if (toastResult) {
      const items = data.items || [];
      const failed = items.filter((item) => String(item.status) === "failed").length;
      const pausedCount = items.filter((item) => String(item.status) === "paused" || item.progress?.paused).length;
      const wiping = items.filter((item) => item.virtual && String(item.status) !== "failed").length;
      const pending = items.filter((item) => String(item.status || "ready") === "ready" && !item.virtual).length;
      const bits = [`已刷新 ${items.length} 条`];
      if (wiping) bits.push(`${wiping} 条处理中`);
      if (pausedCount) bits.push(`${pausedCount} 条已暂停`);
      if (pending) bits.push(`${pending} 条待配音`);
      if (failed) bits.push(`${failed} 条失败可重试`);
      toast(bits.join(" · "));
    }
    return data.items || [];
  } finally {
    buttons.forEach((btn) => btn.classList.remove("is-busy"));
  }
}

async function retryWipeJob(jobId, keepView = false) {
  const data = await api(`/api/jobs/${jobId}/retry`, { method: "POST" });
  toast("已重新排队处理");
  renderQueue(data.queue);
  lastReadySig = "";
  if (data.items) renderReadyAssets(data.items, true);
  else await refreshReadyAssets({ force: true });
  if (!keepView) setView("dub");
}

async function resumeJob(jobId, silent = false) {
  const data = await api(`/api/jobs/${jobId}/resume`, { method: "POST" });
  if (!silent) toast("任务已恢复，等待调度");
  renderQueue(data.queue);
  if (state.data) state.data.queue = data.queue;
  lastReadySig = "";
  if (data.items) renderReadyAssets(data.items, true);
  else await refreshReadyAssets({ force: true });
  await refresh();
}

async function cancelJob(jobId) {
  const ok = await askConfirm({
    title: "取消这个任务？",
    message: "排队任务立即取消；进行中的任务将在当前步骤结束后停止。已完成的画面清理费用不退回，未完成的配音不计费。",
    confirmText: "取消任务",
    danger: true,
  });
  if (!ok) return;
  const data = await api(`/api/jobs/${jobId}/cancel`, { method: "POST" });
  toast("已取消");
  renderQueue(data.queue);
  if (state.data) state.data.queue = data.queue;
  lastReadySig = "";
  if (data.items) renderReadyAssets(data.items, true);
  else await refreshReadyAssets({ force: true });
  await refresh();
}

let voicePreviewAudio = null;

async function previewAzureVoice(btn) {
  const opts = dubOptionValues();
  const label = btn?.textContent || "试听";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "试听中…";
  }
  try {
    if (voicePreviewAudio) {
      voicePreviewAudio.pause();
      if (voicePreviewAudio.src) URL.revokeObjectURL(voicePreviewAudio.src);
      voicePreviewAudio = null;
    }
    const res = await fetch("/api/dub/preview-voice", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        voice: opts.azure_voice,
        lang: opts.target_lang,
        gender: opts.voice_gender,
      }),
    });
    if (!res.ok) {
      const text = await res.text();
      let msg = "";
      try { msg = JSON.parse(text).error || ""; } catch {}
      throw new Error(msg || `试听失败（${res.status}）`);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const voice = res.headers.get("X-Yanyi-Voice") || "";
    try {
      voicePreviewAudio = new Audio(url);
      voicePreviewAudio.onended = () => {
        URL.revokeObjectURL(url);
        voicePreviewAudio = null;
      };
      await voicePreviewAudio.play();
    } catch (err) {
      URL.revokeObjectURL(url);
      voicePreviewAudio = null;
      throw err;
    }
    toast(voice ? `正在试听：${voice}` : "正在试听");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = label;
    }
  }
}

async function resumeAllPaused() {
  const jobs = state.data?.queue?.jobs || [];
  const paused = jobs.filter((item) => item.phase === "paused" && item.mode === "local_dub");
  if (!paused.length) {
    toast("没有已暂停的配音任务");
    return;
  }
  let ok = 0;
  for (const item of paused) {
    try {
      await resumeJob(item.id, true);
      ok += 1;
    } catch (err) {
      toast(`${item.task_name || "任务"}恢复失败：${err.message}`, "err");
      break;
    }
  }
  if (ok) toast(`已恢复 ${ok} 条配音任务`);
  await refresh();
}

async function dubAsset(assetId) {
  const opts = dubOptionValues();
  const data = await api(`/api/ready-assets/${assetId}/dub`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(opts),
  });
  const stay = currentDubView();
  toast(stay === "dub-edit" ? "已开始识别，完成后请编辑字幕" : "已提交自动配音");
  renderQueue(data.queue);
  if (data.items) renderReadyAssets(data.items);
  else await refreshReadyAssets();
  setView(stay);
}

async function dubAllAssets(includeAll = false) {
  const buttons = [$("dub-reall-btn"), $("dub-all-btn"), $("dub-edit-all-btn")];
  if (buttons.some((btn) => btn?.dataset.busy)) return;
  const stay = currentDubView();
  const buckets = readyBuckets(rowsForDubView(state.readyItems, stay));
  const ids = includeAll
    ? [...buckets.history, ...buckets.pending, ...buckets.failed].map((item) => item.id).filter(Boolean)
    : buckets.pending.map((item) => item.id).filter(Boolean);
  if (!ids.length) {
    toast(stay === "dub-edit" ? "没有可识别的素材" : "没有可配音的素材", "err");
    return;
  }
  buttons.forEach((btn) => setButtonBusy(btn, true, includeAll ? "重新提交中…" : "提交中…"));
  try {
    const opts = dubOptionValues();
    opts.include_all = Boolean(includeAll);
    opts.ids = ids;
    opts.dub_mode = stay === "dub-edit" ? "manual" : "auto";
    let data;
    try {
      data = await api("/api/ready-assets/dub-batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(opts),
      });
    } catch (err) {
      toast(err.message, "err");
      await refreshReadyAssets({ force: true });
      return;
    }
    const prefix = includeAll ? "全部重新" : "";
    const kind = stay === "dub-edit" ? "识别（字幕校对）" : "自动配音";
    toast(`已提交 ${data.enqueued || 0} 条${prefix}${kind}${data.queue?.skipped ? ` · 跳过 ${data.queue.skipped} 条正在排队的素材` : ""}`);
    renderQueue(data.queue);
    if (data.items) renderReadyAssets(data.items);
    else await refreshReadyAssets();
    setView(stay);
  } finally {
    buttons.forEach((btn) => setButtonBusy(btn, false));
    syncPrimaryActions();
  }
}

function renderOperator(data) {
  const op = data?.operator || {};
  const unlocked = Boolean(op.unlocked);
  const hasPin = Boolean(op.has_pin);
  const showKeys = unlocked && hasPin;
  const chip = $("credits-chip");
  if (chip) {
    chip.classList.remove("hidden");
    const balance = formatMoney(op.credits_rmb);
    chip.textContent = `余额 ${balance}`;
    chip.title = `当前余额 ${balance} 人民币`;
  }
  const modeText = op.unlocked && !op.client_mode ? "运营模式" : "客户模式";
  const modeEls = [$("mode-pill"), $("mode-pill-side")];
  modeEls.forEach((el) => {
    if (!el) return;
    el.textContent = modeText;
  });
  document.querySelectorAll("[data-keys='1']").forEach((el) => el.classList.toggle("hidden", !showKeys));
  document.querySelectorAll(".operator-module-settings").forEach((el) => el.classList.toggle("hidden", !showKeys));
  document.querySelectorAll(".operator-module-gate").forEach((el) => el.classList.toggle("hidden", showKeys));
  $("operator-locked-box")?.classList.toggle("hidden", showKeys || !hasPin);
  $("operator-first-box")?.classList.toggle("hidden", hasPin);
  $("operator-open-box")?.classList.toggle("hidden", !showKeys);
  if ($("operator-credits")) $("operator-credits").textContent = `当前余额：${formatMoney(op.credits_rmb)}`;
  if ($("operator-client-mode")) $("operator-client-mode").checked = Boolean(op.client_mode);
  if ($("operator-hint")) {
    $("operator-hint").textContent = unlocked
      ? "已进入运营。改完线路后打开「客户模式」，发给客户按余额扣费。"
      : "运营账户与计费管理。";
  }
  const rates = data?.billing_rates || {};
  if ($("billing-rate-hint") && unlocked && rates.asr_rmb_per_minute) {
    $("billing-rate-hint").textContent =
      `参考牌价：识别 ¥${Number(rates.asr_rmb_per_minute).toFixed(3)}/分钟 · 翻译按 token · 配音 ¥${Number(rates.azure_rmb_per_kchar).toFixed(3)}/千字。`;
  }
}

async function operatorUnlock() {
  const pin = $("operator-unlock-pin")?.value.trim() || "";
  if (!pin) throw new Error("请输入运营密码");
  const data = await api("/api/operator/unlock", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pin }),
  });
  if ($("operator-unlock-pin")) $("operator-unlock-pin").value = "";
  toast("已解锁运营设置");
  await refresh();
  if (data.operator) renderOperator({ ...state.data, operator: data.operator });
}

async function operatorLock() {
  await api("/api/operator/lock", { method: "POST" });
  toast("已重新锁定");
  await refresh();
}

async function operatorSetPin() {
  const pin = $("operator-new-pin")?.value.trim() || "";
  if (pin.length < 4) throw new Error("运营密码至少 4 位");
  await api("/api/operator/set-pin", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pin, old_pin: "" }),
  });
  if ($("operator-new-pin")) $("operator-new-pin").value = "";
  toast("运营密码已设置");
  await refresh();
}

async function operatorChangePin() {
  const oldPin = $("operator-change-old")?.value.trim() || "";
  const pin = $("operator-change-new")?.value.trim() || "";
  const again = $("operator-change-again")?.value.trim() || "";
  if (!oldPin) throw new Error("请输入原密码");
  if (pin.length < 4) throw new Error("新密码至少 4 位");
  if (pin !== again) throw new Error("两次新密码不一致");
  if (pin === oldPin) throw new Error("新密码不能和原密码相同");
  await api("/api/operator/set-pin", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pin, old_pin: oldPin }),
  });
  ["operator-change-old", "operator-change-new", "operator-change-again"].forEach((id) => {
    if ($(id)) $(id).value = "";
  });
  toast("运营密码已修改");
  await refresh();
}

async function operatorAddCredits() {
  const raw = $("operator-credit-amount")?.value || "";
  const amount = Number(raw);
  if (!Number.isFinite(amount) || amount <= 0) throw new Error("请输入要充的金额（元）");
  if (amount > 100000) throw new Error("单次最多充 100000 元，请分次充值");
  const data = await api("/api/operator/credits", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ amount }),
  });
  if ($("operator-credit-amount")) $("operator-credit-amount").value = "";
  toast(`已充值 ${formatMoney(amount)}，当前余额 ${formatMoney(data.operator?.credits_rmb)}`);
  await refresh();
}

function closeEditor() {
  const modal = $("editor-modal");
  modal?.classList.add("hidden");
  const video = $("editor-video");
  if (video) {
    try { video.pause(); } catch (_) {}
    video.removeAttribute("src");
  }
  document.body.classList.remove("modal-open");
  state.editorJobId = "";
  returnModalFocus();
}

function syncEditorActions() {
  const hasZh = collectEditorRows().some((row) => String(row.zh || "").trim());
  const hasVi = collectEditorRows().some((row) => String(row.vi || "").trim());
  const translateBtn = $("editor-translate");
  const dubBtn = $("editor-dub");
  const rule = $("editor-rule");
  if (translateBtn) {
    translateBtn.disabled = !hasZh;
    translateBtn.classList.toggle("ink", !hasVi);
    translateBtn.classList.toggle("outline", hasVi);
    translateBtn.textContent = hasVi ? "重新翻译" : "确认中文，开始翻译";
    translateBtn.title = hasVi ? "按当前中文重新翻译，并覆盖现有译文" : "锁定当前中文并开始翻译";
  }
  if (dubBtn) {
    dubBtn.disabled = !hasVi;
    dubBtn.classList.toggle("ink", hasVi);
    dubBtn.classList.toggle("outline", !hasVi);
    dubBtn.title = hasVi ? "按当前译文配音，并按实际处理计费" : "完成翻译后可配音";
  }
  if (rule) {
    rule.textContent = hasVi
      ? "已有译文：改完可直接配音。点「重新翻译」会覆盖当前译文。"
      : "核对中文后翻译，确认译文后配音。";
  }
}

function collectEditorRows() {
  return [...($("editor-body")?.querySelectorAll("tr") || [])].map((tr, i) => ({
    index: i + 1,
    start_text: tr.querySelector(".ed-start")?.value.trim() || "",
    end_text: tr.querySelector(".ed-end")?.value.trim() || "",
    zh: tr.querySelector(".ed-zh")?.value || "",
    vi: tr.querySelector(".ed-vi")?.value || "",
  }));
}

function editorRowHtml(row, index) {
  const flags = (state.editorQcFlags || {})[index + 1] || [];
  const flagHtml = flags.length
    ? `<div class="ed-flags">${flags.map((f) => `<span class="qc-chip" title="${esc(f.detail || "")}">${esc(f.label || "")}</span>`).join("")}</div>`
    : "";
  return `<tr class="${flags.length ? "qc-flagged" : ""}" data-start="${esc(String(row.start ?? ""))}">
    <td class="ed-idx">${index + 1}</td>
    <td><input class="input ed-start" value="${esc(row.start_text || "")}" /></td>
    <td><input class="input ed-end" value="${esc(row.end_text || "")}" /></td>
    <td><textarea class="input ed-zh" rows="2">${esc(row.zh || "")}</textarea></td>
    <td><textarea class="input ed-vi" rows="2">${esc(row.vi || "")}</textarea>${flagHtml}</td>
    <td><button type="button" class="icon-btn danger" data-del-row="1" title="删除这句">×</button></td>
  </tr>`;
}

function renderEditorRows(rows) {
  const body = $("editor-body");
  if (!body) return;
  body.innerHTML = (rows || []).map((row, i) => editorRowHtml(row, i)).join("");
}

function reindexEditor() {
  $("editor-body")?.querySelectorAll(".ed-idx").forEach((el, i) => {
    el.textContent = String(i + 1);
  });
}

function addEditorRow() {
  const body = $("editor-body");
  if (!body) return;
  const last = body.querySelector("tr:last-child .ed-end")?.value || "00:00:00,000";
  body.insertAdjacentHTML("beforeend", editorRowHtml({ start_text: last, end_text: last, zh: "", vi: "" }, body.children.length));
  syncEditorActions();
}

function renderEditorQc(info) {
  /* 1.4.0：流水线任务附带自动质检结果，问题句高亮并跳到第一处 */
  const box = $("editor-qc");
  const flags = info?.qc?.flags || [];
  const byIndex = {};
  flags.forEach((flag) => {
    if (flag.index) (byIndex[flag.index] = byIndex[flag.index] || []).push(flag);
  });
  state.editorQcFlags = byIndex;
  if (!box) return;
  if (!flags.length) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  const whole = flags.filter((flag) => !flag.index);
  const sentences = Object.keys(byIndex).map(Number).sort((a, b) => a - b);
  box.classList.remove("hidden");
  box.innerHTML = `<strong>自动质检：${flags.length} 处需复核</strong>
    ${whole.map((flag) => `<p class="qc-whole"><span class="qc-chip">${esc(flag.label)}</span>${esc(flag.detail || "")}</p>`).join("")}
    ${sentences.length ? `<div class="qc-jump">${sentences.map((n) => `<button type="button" class="qc-jump-btn" data-qc-jump="${n}">第 ${n} 句</button>`).join("")}</div>` : ""}
    <p class="hint tight">改完点「开始配音」会重新生成这一条（当前版本不支持只重配单句）。</p>`;
}

function focusEditorRow(index) {
  const row = $("editor-body")?.querySelectorAll("tr")[Number(index) - 1];
  if (!row) return;
  $("editor-body").querySelectorAll("tr.is-current").forEach((tr) => tr.classList.remove("is-current"));
  row.classList.add("is-current");
  row.scrollIntoView({ block: "center" });
  const video = $("editor-video");
  const start = Number(row.dataset.start);
  if (video && Number.isFinite(start) && video.readyState > 0) {
    try { video.currentTime = start; } catch (_) {}
  }
}

async function openEditor(jobId, { focusIndex = 0 } = {}) {
  const data = await api(`/api/jobs/${jobId}/editor`);
  state.editorJobId = jobId;
  renderEditorQc(data.pipeline || null);
  const video = $("editor-video");
  if (video) {
    video.src = `/api/jobs/${encodeURIComponent(jobId)}/source-media`;
    video.load();
  }
  if ($("editor-modal-title")) $("editor-modal-title").textContent = `编辑字幕 · ${data.task_name || ""}`;
  if ($("editor-cost")) {
    const cost = data.cost || {};
    $("editor-cost").textContent = cost.total_text
      ? `目前已产生约 ${cost.total_text}（识别 ¥${Number(cost.asr_rmb || 0).toFixed(3)} · 翻译 ¥${Number(cost.translate_rmb || 0).toFixed(3)} · 配音 ¥${Number(cost.tts_rmb || 0).toFixed(3)}）`
      : "核对中文与时间轴后翻译，译文可继续编辑。";
  }
  renderEditorRows(data.rows || []);
  syncEditorActions();
  $("editor-modal")?.classList.remove("hidden");
  document.body.classList.add("modal-open");
  focusModalInside("editor-modal-close");
  const jump = focusIndex || data.pipeline?.qc?.first_index || 0;
  if (jump) requestAnimationFrame(() => focusEditorRow(jump));
}

async function saveEditor(which = "both") {
  if (!state.editorJobId) throw new Error("没有打开的字幕任务");
  const rows = collectEditorRows();
  await api(`/api/jobs/${state.editorJobId}/editor`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rows, which }),
  });
  toast("字幕已保存");
}

async function submitEditor(action) {
  if (!state.editorJobId) throw new Error("没有打开的字幕任务");
  const rows = collectEditorRows();
  const path = action === "translate" ? "translate" : "dub";
  const data = await api(`/api/jobs/${state.editorJobId}/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rows }),
  });
  closeEditor();
  toast(action === "translate" ? "中文已确认，正在翻译" : "正在配音");
  renderQueue(data.queue);
  if (data.items) renderReadyAssets(data.items, true);
  else await refreshReadyAssets({ force: true });
}


