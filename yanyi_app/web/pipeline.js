/* 棱声 1.4.0 · 流水线页面（PRD 13 MVP）
   依赖 app.js 的全局函数：$, esc, api, toast, formatMoney, askConfirm, setView, openEditor, state。
   只读写 /api/pipeline/*；视频处理全部由后端队列完成。 */
(() => {
  "use strict";
  if (window.PipelineUI) return;

  const P = {
    boot: null,
    batches: [],
    review: [],
    recipes: [],
    selected: "",
    column: "",
    sources: [],
    precheck: null,
    editingRecipe: null,
    pollTimer: 0,
    polling: false,
    notified: new Set(),
    precheckSeq: 0,
  };

  const STATUS = {
    running: ["处理中", "info"],
    paused: ["已暂停", "warn"],
    review: ["待复核", "warn"],
    done: ["已完成", "ok"],
    failed: ["失败", "err"],
  };
  const VARIANT = {
    pending: ["待开始", ""],
    processing: ["处理中", "info"],
    paused: ["已暂停", "warn"],
    review: ["待复核", "warn"],
    passed: ["已完成", "ok"],
    failed: ["失败", "err"],
  };
  const ITEM_STAGE = { pending: "等待开始", splitting: "切片中", wiping: "画面清理中", wiped: "清理完成", asr: "识别中", dubbing: "翻译配音", done: "已结束", failed: "失败" };
  const LANG_NAME = { id: "印尼语", ms: "马来语", th: "泰语", vi: "越南语" };

  const chip = (label, tone) => `<span class="st-chip ${tone ? `st-${tone}` : ""}">${esc(label)}</span>`;
  const money = (v) => formatMoney(Number(v) || 0);
  const fmtDur = (sec) => {
    const n = Math.max(0, Math.round(Number(sec) || 0));
    return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}`;
  };
  const visible = () => state.view === "pipeline";
  const post = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });

  /* ---------------- 数据 ---------------- */
  async function loadBoot() {
    const data = await api("/api/pipeline/boot");
    P.boot = data;
    P.recipes = data.recipes || [];
    applyBatches(data.batches || [], data.review || []);
    return data;
  }

  function applyBatches(batches, review) {
    P.batches = batches || [];
    if (review) P.review = review;
    if (P.selected && !P.batches.some((b) => b.id === P.selected)) P.selected = "";
    if (!P.selected && P.batches[0]) P.selected = P.batches[0].id;
    handleNotifications();
    const pending = P.review.length;
    const railCount = $("pipeline-rail-count");
    if (railCount) {
      railCount.hidden = !pending;
      railCount.textContent = pending ? String(pending) : "";
      railCount.title = pending ? `${pending} 条待复核` : "";
    }
    if (visible()) render();
  }

  async function poll() {
    if (P.polling) return;
    P.polling = true;
    try {
      const data = await api("/api/pipeline/batches");
      applyBatches(data.batches || [], data.review || []);
    } catch (_) {
      /* 后台断开时由 app.js 的离线提示负责，这里静默 */
    } finally {
      P.polling = false;
      clearTimeout(P.pollTimer);
      const active = P.batches.some((b) => b.status === "running");
      P.pollTimer = setTimeout(poll, visible() ? (active ? 2500 : 6000) : (active ? 8000 : 20000));
    }
  }

  /* ---------------- 完成通知：应用内提示 + 系统通知（若 WebView 允许） ---------------- */
  function handleNotifications() {
    const due = P.batches.filter((b) => b.notify_pending && !P.notified.has(b.id));
    if (!due.length) return;
    due.forEach((b) => {
      P.notified.add(b.id);
      const s = b.summary || {};
      const text = `批次「${b.name}」已完成：合格 ${s.passed || 0} · 待复核 ${s.review || 0} · 失败 ${s.failed || 0} · 共花费 ${money(s.spent_rmb)}`;
      toast(text, s.failed ? "err" : "");
      try {
        if ("Notification" in window) {
          const show = () => new Notification("棱声 · 流水线", { body: text });
          if (Notification.permission === "granted") show();
          else if (Notification.permission !== "denied") Notification.requestPermission().then((p) => { if (p === "granted") show(); }).catch(() => {});
        }
      } catch (_) { /* 系统通知不可用时只保留应用内提示 */ }
    });
    post("/api/pipeline/notifications/ack", { ids: due.map((b) => b.id) }).catch(() => {});
  }

  /* ---------------- 渲染 ---------------- */
  function render() {
    renderBatchList();
    renderRecipeList();
    const batch = P.batches.find((b) => b.id === P.selected);
    $("pl-empty")?.classList.toggle("hidden", Boolean(batch));
    $("pl-detail")?.classList.toggle("hidden", !batch);
    if (batch) renderDetail(batch);
  }

  function progressBar(pct, tone = "") {
    return `<div class="pl-progress ${tone}" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><i style="width:${Math.max(0, Math.min(100, pct))}%"></i></div>`;
  }

  function spendLine(s) {
    const budget = Number(s.budget_rmb) || 0;
    const spent = Number(s.spent_rmb) || 0;
    const pct = budget ? Math.round((spent / budget) * 100) : 0;
    return `<span class="pl-spend ${pct >= 90 ? "is-high" : ""}">已花 <b>${money(spent)}</b> / 预算 ${money(budget)}</span>`;
  }

  function renderBatchList() {
    const list = $("pl-batch-list");
    if ($("pl-batch-count")) $("pl-batch-count").textContent = String(P.batches.length);
    if (!list) return;
    if (!P.batches.length) {
      list.innerHTML = `<p class="studio-empty">还没有批次</p>`;
      return;
    }
    list.innerHTML = P.batches.map((b) => {
      const s = b.summary || {};
      const [label, tone] = STATUS[b.status] || [b.status, ""];
      return `<button type="button" class="pl-batch ${b.id === P.selected ? "active" : ""}" data-pl-batch="${esc(b.id)}" aria-pressed="${b.id === P.selected}">
        <span class="pl-batch-top"><strong>${esc(b.name)}</strong>${chip(label, tone)}</span>
        ${progressBar(s.progress || 0, tone)}
        <span class="pl-batch-meta"><span>${s.done || 0}/${s.total || 0} 条</span>${s.review ? `<span class="warn-text">待复核 ${s.review}</span>` : ""}${s.failed ? `<span class="err-text">失败 ${s.failed}</span>` : ""}</span>
        <span class="pl-batch-meta">${spendLine(s)}</span>
      </button>`;
    }).join("");
  }

  function renderRecipeList() {
    const list = $("pl-recipe-list");
    if ($("pl-recipe-count")) $("pl-recipe-count").textContent = String(P.recipes.length);
    if (!list) return;
    if (!P.recipes.length) {
      list.innerHTML = `<p class="studio-empty">还没有配方</p>`;
      return;
    }
    list.innerHTML = P.recipes.map((r) => `<button type="button" class="pl-recipe" data-pl-recipe="${esc(r.id)}">
      <strong>${esc(r.name)}</strong>
      <span>${(r.languages || []).map((l) => esc(LANG_NAME[l.code] || l.code)).join(" · ")} · 预算 ${money(r.budget_rmb)}${(r.glossary || []).length ? ` · 术语 ${r.glossary.length}` : ""}</span>
    </button>`).join("");
  }

  function renderDetail(batch) {
    const s = batch.summary || {};
    const [label, tone] = STATUS[batch.status] || [batch.status, ""];
    const head = $("pl-batch-head");
    const actions = [];
    if (batch.status === "running") actions.push(`<button type="button" class="btn outline sm" data-pl-act="pause">暂停</button>`);
    if (batch.status === "paused") actions.push(`<button type="button" class="btn ink sm" data-pl-act="resume">继续</button>`);
    if (["running", "paused"].includes(batch.status)) actions.push(`<button type="button" class="btn quiet sm" data-pl-act="cancel">取消批次</button>`);
    if (s.passed) actions.push(`<button type="button" class="btn outline sm" data-pl-act="open">打开导出文件夹</button>`);
    if (!["running"].includes(batch.status)) actions.push(`<button type="button" class="btn quiet sm" data-pl-act="delete">删除记录</button>`);
    const recipe = batch.recipe || {};
    head.innerHTML = `<div class="pl-head-main">
        <div class="pl-head-title"><h3>${esc(batch.name)}</h3>${chip(label, tone)}</div>
        <p class="hint tight">配方「${esc(recipe.name || "")}」· ${(recipe.languages || []).map((l) => `${esc(LANG_NAME[l.code] || l.code)}→${esc(l.site)}`).join("，")} · 命名 <code>${esc(recipe.naming || "")}</code></p>
        ${batch.status === "paused" && batch.pause_reason ? `<p class="pl-alert" role="alert">${esc(batch.pause_reason)}</p>` : ""}
      </div>
      <div class="pl-head-stats">
        <div><span>进度</span><strong>${s.progress || 0}%</strong>${progressBar(s.progress || 0, tone)}</div>
        <div><span>花费 / 预算</span><strong>${money(s.spent_rmb)}</strong><small>预算 ${money(s.budget_rmb)} · 预估 ${money(batch.est_total_rmb)}</small></div>
      </div>
      <div class="pl-head-actions">${actions.join("")}</div>`;
    const cols = (P.boot?.columns || [
      { key: "pending", label: "待开始" }, { key: "processing", label: "处理中" }, { key: "review", label: "待复核" }, { key: "passed", label: "已完成" }, { key: "failed", label: "失败" },
    ]);
    $("pl-columns").innerHTML = `<button type="button" class="pl-col ${!P.column ? "active" : ""}" data-pl-col=""><span>全部</span><strong>${s.total || 0}</strong></button>` +
      cols.map((c) => `<button type="button" class="pl-col pl-col-${esc(c.key)} ${P.column === c.key ? "active" : ""}" data-pl-col="${esc(c.key)}"><span>${esc(c.label)}</span><strong>${s[c.key] || 0}</strong></button>`).join("");
    const rows = [];
    (batch.items || []).forEach((item) => {
      (item.variants || []).forEach((v) => {
        if (P.column && v.column !== P.column) return;
        rows.push(rowHtml(batch, item, v));
      });
    });
    $("pl-rows").innerHTML = rows.join("");
    $("pl-rows-empty")?.classList.toggle("hidden", rows.length > 0);
  }

  function qcCell(v) {
    const flags = v.qc?.flags || [];
    if (v.status === "passed" && v.qc?.approved_at) return chip("人工通过", "ok");
    if (!v.qc?.checked_at) return `<span class="pl-muted">—</span>`;
    if (!flags.length) return chip("通过", "ok");
    const counts = {};
    flags.forEach((f) => { counts[f.label] = (counts[f.label] || 0) + 1; });
    return `<div class="qc-chips">${Object.entries(counts).map(([k, n]) => `<span class="qc-chip">${esc(k)}${n > 1 ? ` ×${n}` : ""}</span>`).join("")}</div>`;
  }

  function rowHtml(batch, item, v) {
    const [label, tone] = VARIANT[v.status] || [v.status, ""];
    let stage = "";
    if (v.status === "pending" && ["wiping", "asr", "splitting"].includes(item.status)) {
      stage = `${ITEM_STAGE[item.status]}${item.percent ? ` ${item.percent}%` : ""}`;
    } else if (v.status === "processing") {
      stage = v.message || "处理中";
    } else if (v.status === "failed") {
      stage = v.error || item.error || "";
    } else if (v.status === "passed") {
      stage = (v.outputs || []).length ? `已导出 ${v.outputs.length} 个文件` : "";
    } else if (v.status === "review") {
      stage = `第 ${(v.qc?.flagged_sentences || []).slice(0, 4).join("、") || "—"} 句`;
    }
    const pct = v.status === "processing" ? Number(v.percent || 0) : (["wiping", "asr"].includes(item.status) && v.status === "pending" ? Number(item.percent || 0) : 0);
    const key = `data-item="${esc(item.id)}" data-lang="${esc(v.lang)}"`;
    const acts = [];
    if (v.status === "review" && v.job_id) {
      acts.push(`<button type="button" class="btn ink sm" data-pl-review="${esc(v.job_id)}" data-first="${esc(v.qc?.first_index || 0)}">复核</button>`);
      acts.push(`<button type="button" class="btn quiet sm" data-pl-approve ${key}>确认通过</button>`);
    }
    if (v.status === "failed") acts.push(`<button type="button" class="btn outline sm" data-pl-retry ${key}>重试</button>`);
    return `<tr class="pl-row is-${esc(v.status)}">
      <td><strong class="pl-product" title="${esc(item.name || "")}">${esc(item.product)}</strong><small class="pl-muted">${fmtDur(item.duration)}${item.wipe ? "" : " · 跳过清理"}${item.split_of ? " · 切片" : ""}</small></td>
      <td><span class="lang-tag">${esc(v.lang)}</span> ${esc(LANG_NAME[v.lang] || v.lang)}<small class="pl-muted">${esc(v.site || "")}</small></td>
      <td>${chip(label, tone)}<small class="pl-stage" title="${esc(stage)}">${esc(stage)}</small>${pct ? progressBar(pct, "info") : ""}</td>
      <td>${qcCell(v)}</td>
      <td class="num">${v.cost_rmb ? money(v.cost_rmb) : `<span class="pl-muted">—</span>`}</td>
      <td class="act">${acts.join("")}</td>
    </tr>`;
  }

  /* ---------------- 批次操作 ---------------- */
  async function batchAction(act) {
    const batch = P.batches.find((b) => b.id === P.selected);
    if (!batch) return;
    if (act === "cancel") {
      const ok = await askConfirm({ title: "取消这个批次？", message: "正在处理的步骤结束后停止，未开始的条目不再处理。已完成的成片保留。", confirmText: "取消批次", danger: true });
      if (!ok) return;
    }
    if (act === "delete") {
      const ok = await askConfirm({ title: "删除批次记录？", message: "只删除流水线里的记录，已导出的成片文件不会删除。", confirmText: "删除", danger: true });
      if (!ok) return;
      const data = await api(`/api/pipeline/batches/${batch.id}`, { method: "DELETE" });
      P.selected = "";
      applyBatches(data.batches || [], null);
      return;
    }
    let body = {};
    if (act === "resume" && /预算/.test(batch.pause_reason || "")) {
      const raw = window.prompt("预算已用到上限。输入新的单批预算（元）后继续：", String(Math.ceil((batch.summary?.budget_rmb || 0) * 1.5)));
      if (raw === null) return;
      body = { budget_rmb: Number(raw) };
    }
    const data = await post(`/api/pipeline/batches/${batch.id}/${act}`, body);
    if (act === "open") { toast(`已打开：${data.path}`); return; }
    applyBatches(data.batches || P.batches, data.review);
    toast({ pause: "批次已暂停", resume: "批次已继续", cancel: "批次已取消" }[act] || "已完成");
  }

  async function variantAction(kind, itemId, lang) {
    const data = await post(`/api/pipeline/batches/${P.selected}/items/${itemId}/${lang}/${kind}`);
    if (data.batch) {
      P.batches = P.batches.map((b) => (b.id === data.batch.id ? data.batch : b));
    }
    applyBatches(P.batches, data.review);
    toast(kind === "approve" ? "已确认通过并导出" : "已重新排队");
  }

  /* ---------------- 配方 ---------------- */
  function openModal(id) {
    $(id)?.classList.remove("hidden");
    document.body.classList.add("modal-open");
    focusModalInside(id === "pl-recipe-modal" ? "pl-r-name" : "pl-batch-recipe");
  }

  function closeModal(id) {
    $(id)?.classList.add("hidden");
    if (!document.querySelector(".video-modal:not(.hidden)")) document.body.classList.remove("modal-open");
    returnModalFocus();
  }

  function voiceOptions(code, current) {
    const voices = (P.boot?.voices_by_lang || {})[code] || [];
    const opts = [`<option value="auto">自动匹配（按原声男女）</option>`].concat(
      voices.filter((v) => v.id && v.id !== "auto").map((v) => `<option value="${esc(v.id)}">${esc(v.name || v.id)}</option>`),
    );
    return opts.join("").replace(`value="${esc(current)}"`, `value="${esc(current)}" selected`);
  }

  function glossRow(row = {}) {
    return `<tr><td><input class="input" data-g="zh" value="${esc(row.zh || "")}" placeholder="中文" /></td>${["id", "ms", "th", "vi"].map((c) => `<td><input class="input" data-g="${c}" value="${esc(row[c] || "")}" placeholder="${LANG_NAME[c]}" /></td>`).join("")}<td class="act"><button type="button" class="icon-btn danger" data-g-del title="删除">×</button></td></tr>`;
  }

  function openRecipe(recipe) {
    P.editingRecipe = recipe || null;
    const r = recipe || { name: "", budget_rmb: 50, languages: [{ code: "id" }, { code: "ms" }, { code: "th" }, { code: "vi" }], glossary: [], naming: P.boot?.naming_default || "{商品}_{站点}_{语言}", wipe: { enabled: true }, add_subtitle: true };
    $("pl-recipe-modal-title").textContent = recipe ? `编辑配方 · ${recipe.name}` : "新建配方";
    $("pl-r-name").value = r.name || "";
    $("pl-r-budget").value = r.budget_rmb || "";
    $("pl-r-naming").value = r.naming || "";
    $("pl-r-wipe").checked = r.wipe?.enabled !== false;
    $("pl-r-subtitle").checked = r.add_subtitle !== false;
    $("pl-r-delete").classList.toggle("hidden", !recipe);
    const chosen = Object.fromEntries((r.languages || []).map((l) => [l.code, l]));
    $("pl-r-langs").innerHTML = (P.boot?.languages || []).map((lang) => {
      const cur = chosen[lang.code];
      return `<div class="pl-lang ${cur ? "on" : ""}" data-lang-row="${esc(lang.code)}">
        <label class="pl-lang-check"><input type="checkbox" data-l="on" ${cur ? "checked" : ""} /><span class="lang-tag">${esc(lang.code)}</span><strong>${esc(lang.name)}</strong></label>
        <label class="field tight"><span>站点（导出文件夹）</span><input class="input" data-l="site" value="${esc(cur?.site || lang.site)}" /></label>
        <label class="field tight"><span>音色</span><select class="input" data-l="voice">${voiceOptions(lang.code, cur?.voice || "auto")}</select></label>
      </div>`;
    }).join("");
    $("pl-r-gloss").innerHTML = (r.glossary || []).map(glossRow).join("") || glossRow();
    updateNamingPreview();
    $("pl-r-foot").textContent = "";
    openModal("pl-recipe-modal");
  }

  function collectRecipe() {
    const languages = [...document.querySelectorAll("#pl-r-langs [data-lang-row]")].filter((row) => row.querySelector('[data-l="on"]').checked).map((row) => ({
      code: row.dataset.langRow,
      site: row.querySelector('[data-l="site"]').value.trim(),
      voice: row.querySelector('[data-l="voice"]').value,
    }));
    const glossary = [...document.querySelectorAll("#pl-r-gloss tr")].map((tr) => {
      const out = {};
      tr.querySelectorAll("[data-g]").forEach((input) => { if (input.value.trim()) out[input.dataset.g] = input.value.trim(); });
      return out;
    }).filter((row) => row.zh);
    return {
      name: $("pl-r-name").value.trim(),
      budget_rmb: Number($("pl-r-budget").value),
      languages,
      glossary,
      naming: $("pl-r-naming").value.trim(),
      bgm: $("pl-r-bgm").value,
      wipe: { enabled: $("pl-r-wipe").checked, mode: P.editingRecipe?.wipe?.mode || "sel_area", region: P.editingRecipe?.wipe?.region || null },
      add_subtitle: $("pl-r-subtitle").checked,
    };
  }

  function updateNamingPreview() {
    const rule = $("pl-r-naming")?.value.trim() || P.boot?.naming_default || "";
    const sample = { 商品: "保温杯", 站点: "印尼站", 语言: "id", 语言名: "印尼语", 序号: "01", 日期: "20261213", 批次: "大促" };
    const out = rule.replace(/\{([^{}]*)\}/g, (_, k) => (k in sample ? sample[k] : `{${k}}`));
    const el = $("pl-r-naming-preview");
    if (el) el.textContent = `示例：${out}.mp4 · 可用 ${(P.boot?.naming_fields || []).map((f) => `{${f}}`).join(" ")}`;
  }

  async function saveRecipe() {
    const body = collectRecipe();
    const editing = P.editingRecipe;
    const data = editing
      ? await api(`/api/pipeline/recipes/${editing.id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      : await post("/api/pipeline/recipes", body);
    P.recipes = data.recipes || [];
    closeModal("pl-recipe-modal");
    toast(`配方「${data.recipe.name}」已保存`);
    render();
  }

  /* ---------------- 新建批次 ---------------- */
  function openBatch() {
    if (!P.recipes.length) {
      toast("请先新建一个配方", "err");
      openRecipe(null);
      return;
    }
    P.sources = [];
    P.precheck = null;
    $("pl-batch-recipe").innerHTML = P.recipes.map((r) => `<option value="${esc(r.id)}">${esc(r.name)}</option>`).join("");
    $("pl-batch-name").value = "";
    $("pl-links").value = "";
    $("pl-links-status").textContent = "";
    renderRecipeSummary();
    renderPrecheck();
    openModal("pl-batch-modal");
  }

  function currentRecipe() {
    return P.recipes.find((r) => r.id === $("pl-batch-recipe")?.value);
  }

  function renderRecipeSummary() {
    const r = currentRecipe();
    const el = $("pl-batch-recipe-summary");
    if (!el || !r) return;
    el.textContent = `${(r.languages || []).map((l) => `${LANG_NAME[l.code]}→${l.site}`).join("，")} · 预算 ${money(r.budget_rmb)} · ${r.wipe?.enabled === false ? "不做画面清理" : "先画面清理"} · 术语 ${(r.glossary || []).length} 条`;
  }

  function addSources(files) {
    const known = new Set(P.sources.map((s) => s.path));
    files.forEach((f) => {
      if (!f.path || known.has(f.path)) return;
      known.add(f.path);
      P.sources.push({ path: f.path, name: f.name || f.path.split(/[\\/]/).pop(), product: f.product || "", origin: f.origin || "file", decision: "" });
    });
    runPrecheck();
  }

  async function uploadFiles(fileList) {
    const files = [...(fileList || [])];
    if (!files.length) return;
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    $("pl-precheck-total").textContent = `正在导入 ${files.length} 个文件…`;
    const data = await api("/api/pipeline/upload", { method: "POST", body: form });
    addSources(data.files || []);
  }

  async function fetchLinks() {
    const text = $("pl-links").value.trim();
    if (!text) throw new Error("请先粘贴抖音分享口令或链接");
    const status = $("pl-links-status");
    const start = await post("/api/extract/start", { text });
    status.textContent = `正在下载 ${start.count} 条…`;
    for (let i = 0; i < 900; i += 1) {
      await new Promise((r) => setTimeout(r, 1200));
      const info = await api(`/api/extract/status/${start.batch_id}`);
      const items = info.items || [];
      const done = items.filter((x) => x.status === "done").length;
      const bad = items.filter((x) => x.status === "error").length;
      status.textContent = `已下载 ${done}/${items.length}${bad ? `，失败 ${bad}` : ""}`;
      if (info.done) {
        addSources(items.filter((x) => x.status === "done" && x.path).map((x) => ({ path: x.path, name: x.name, product: x.title, origin: "link" })));
        if (bad) toast(`${bad} 条链接下载失败，已跳过`, "err");
        return;
      }
    }
  }

  async function runPrecheck() {
    const r = currentRecipe();
    const seq = ++P.precheckSeq;
    if (!r || !P.sources.length) {
      P.precheck = null;
      renderPrecheck();
      return;
    }
    $("pl-precheck-total").textContent = "正在预检…";
    try {
      const data = await post("/api/pipeline/precheck", { recipe_id: r.id, sources: P.sources });
      if (seq !== P.precheckSeq) return;
      P.precheck = data;
    } catch (err) {
      P.precheck = { ok: false, items: [], batch_blocks: [err.message] };
    }
    renderPrecheck();
  }

  function renderPrecheck() {
    const body = $("pl-precheck-rows");
    const pc = P.precheck;
    const startBtn = $("pl-start-batch");
    const steps = document.querySelectorAll("#pl-steps li");
    steps.forEach((li, i) => li.classList.toggle("on", i === 0 || (i === 1 && P.sources.length) || (i === 2 && pc?.ok)));
    if (!P.sources.length) {
      body.innerHTML = `<tr><td colspan="7" class="pl-muted">还没有视频</td></tr>`;
      $("pl-precheck-total").textContent = "添加视频后自动预检";
      $("pl-precheck-blocks").classList.add("hidden");
      startBtn.disabled = true;
      return;
    }
    const rows = (pc?.items || P.sources.map((s, i) => ({ index: i, name: s.name, product: s.product })));
    body.innerHTML = rows.map((row) => {
      const src = P.sources[row.index] || {};
      let result = "";
      if (row.removed) result = chip("已移除", "");
      else if (row.blocked) result = `${chip("拦截", "err")}<small class="pl-stage">${esc(row.blocked)}</small>`;
      else if (pc) result = `${chip("可处理", "ok")}${(row.warnings || []).map((w) => `<small class="pl-stage">${esc(w)}</small>`).join("")}`;
      const opts = (row.options || []).length
        ? `<select class="input sm" data-pl-decision="${row.index}"><option value="">选择处理方式…</option>${row.options.map((o) => `<option value="${o}" ${src.decision === o ? "selected" : ""}>${{ split: "切片（每段 ≤590 秒）", skip_wipe: "跳过画面清理", remove: "移出本批" }[o]}</option>`).join("")}</select>`
        : (src.decision && src.decision !== "remove" ? `<button type="button" class="text-btn" data-pl-undo="${row.index}">撤销「${{ split: "切片", skip_wipe: "跳过清理" }[src.decision]}」</button>` : (row.removed ? `<button type="button" class="text-btn" data-pl-undo="${row.index}">恢复</button>` : `<button type="button" class="text-btn" data-pl-remove="${row.index}">移除</button>`));
      return `<tr class="${row.blocked && !row.removed ? "is-blocked" : ""}">
        <td><span class="pl-product" title="${esc(row.name || "")}">${esc(row.name || "")}</span></td>
        <td><input class="input sm" data-pl-product="${row.index}" value="${esc(src.product || row.product || "")}" placeholder="商品名" /></td>
        <td class="num">${row.duration ? fmtDur(row.duration) : "—"}</td>
        <td><small class="pl-muted">${esc(row.format || "")}</small></td>
        <td class="num">${row.est && !row.removed && !row.blocked ? money(row.est.total_rmb) : "—"}</td>
        <td>${result}</td>
        <td class="act">${opts}</td>
      </tr>`;
    }).join("");
    const blocks = $("pl-precheck-blocks");
    const msgs = [...(pc?.batch_blocks || [])];
    if (pc?.unresolved) msgs.push(`${pc.unresolved} 条视频被拦截，请选择处理方式或移出本批`);
    blocks.classList.toggle("hidden", !msgs.length);
    blocks.innerHTML = msgs.map((m) => `<p>${esc(m)}</p>`).join("");
    if (pc) {
      const n = (pc.items || []).filter((x) => !x.removed).length;
      const langs = (pc.languages || []).length;
      $("pl-precheck-total").innerHTML = `${n} 条 × ${langs} 种语言 = ${n * langs} 条成片 · 预估 <b>${money(pc.total_rmb)}</b> / 预算 ${money(pc.budget_rmb)}${pc.client_mode ? ` · 余额 ${money(pc.balance_rmb)}` : ""}`;
    }
    startBtn.disabled = !pc?.ok;
  }

  async function startBatch() {
    const r = currentRecipe();
    if (!r || !P.precheck?.ok) return;
    const btn = $("pl-start-batch");
    btn.disabled = true;
    btn.textContent = "正在创建…";
    try {
      const data = await post("/api/pipeline/batches", { recipe_id: r.id, sources: P.sources, name: $("pl-batch-name").value.trim() });
      P.selected = data.batch.id;
      P.column = "";
      closeModal("pl-batch-modal");
      applyBatches(data.batches || [], null);
      toast(`批次「${data.batch.name}」已开始，共 ${data.batch.summary?.total || 0} 条成片`);
      poll();
    } finally {
      btn.textContent = "开始批次";
      btn.disabled = !P.precheck?.ok;
    }
  }

  /* ---------------- 事件 ---------------- */
  function guard(fn) {
    return (...args) => Promise.resolve().then(() => fn(...args)).catch((err) => toast(err.message || String(err), "err"));
  }

  function bind() {
    document.addEventListener("click", guard(async (e) => {
      const t = e.target;
      if (t.closest("[data-pl-close]")) {
        closeModal(t.closest(".pl-modal").id);
        return;
      }
      const batchBtn = t.closest("[data-pl-batch]");
      if (batchBtn) { P.selected = batchBtn.dataset.plBatch; P.column = ""; render(); return; }
      const col = t.closest("[data-pl-col]");
      if (col) { P.column = col.dataset.plCol; render(); return; }
      const act = t.closest("[data-pl-act]");
      if (act) { await batchAction(act.dataset.plAct); return; }
      const action = t.closest("[data-pl-action]");
      if (action) { action.dataset.plAction === "new-recipe" ? openRecipe(null) : openBatch(); return; }
      const review = t.closest("[data-pl-review]");
      if (review) { await openEditor(review.dataset.plReview, { focusIndex: Number(review.dataset.first) || 0 }); return; }
      const approve = t.closest("[data-pl-approve]");
      if (approve) { await variantAction("approve", approve.dataset.item, approve.dataset.lang); return; }
      const retry = t.closest("[data-pl-retry]");
      if (retry) { await variantAction("retry", retry.dataset.item, retry.dataset.lang); return; }
      const recipeBtn = t.closest("[data-pl-recipe]");
      if (recipeBtn) { openRecipe(P.recipes.find((r) => r.id === recipeBtn.dataset.plRecipe)); return; }
      const del = t.closest("[data-g-del]");
      if (del) { del.closest("tr")?.remove(); return; }
      const remove = t.closest("[data-pl-remove]");
      if (remove) { P.sources[Number(remove.dataset.plRemove)].decision = "remove"; runPrecheck(); return; }
      const undo = t.closest("[data-pl-undo]");
      if (undo) { P.sources[Number(undo.dataset.plUndo)].decision = ""; runPrecheck(); }
    }));
    $("pl-new-batch")?.addEventListener("click", guard(openBatch));
    $("pl-new-recipe")?.addEventListener("click", guard(() => openRecipe(null)));
    $("pl-r-save")?.addEventListener("click", guard(saveRecipe));
    $("pl-r-add-term")?.addEventListener("click", () => $("pl-r-gloss").insertAdjacentHTML("beforeend", glossRow()));
    $("pl-r-naming")?.addEventListener("input", updateNamingPreview);
    $("pl-r-delete")?.addEventListener("click", guard(async () => {
      const r = P.editingRecipe;
      if (!r) return;
      const ok = await askConfirm({ title: `删除配方「${r.name}」？`, message: "已开始的批次不受影响（批次里保存了配方快照）。", confirmText: "删除", danger: true });
      if (!ok) return;
      const data = await api(`/api/pipeline/recipes/${r.id}`, { method: "DELETE" });
      P.recipes = data.recipes || [];
      closeModal("pl-recipe-modal");
      render();
    }));
    $("pl-r-langs")?.addEventListener("change", (e) => {
      const row = e.target.closest("[data-lang-row]");
      if (row && e.target.dataset.l === "on") row.classList.toggle("on", e.target.checked);
    });
    $("pl-batch-recipe")?.addEventListener("change", () => { renderRecipeSummary(); runPrecheck(); });
    $("pl-add-files")?.addEventListener("click", () => $("pl-file-input")?.click());
    $("pl-file-input")?.addEventListener("change", guard(async (e) => { await uploadFiles(e.target.files); e.target.value = ""; }));
    $("pl-pick-files")?.addEventListener("click", guard(async () => { const data = await post("/api/pipeline/pick"); addSources(data.files || []); }));
    $("pl-fetch-links")?.addEventListener("click", guard(fetchLinks));
    $("pl-start-batch")?.addEventListener("click", guard(startBatch));
    $("pl-precheck-rows")?.addEventListener("change", (e) => {
      const sel = e.target.closest("[data-pl-decision]");
      if (sel) { P.sources[Number(sel.dataset.plDecision)].decision = sel.value; runPrecheck(); }
    });
    $("pl-precheck-rows")?.addEventListener("input", (e) => {
      const input = e.target.closest("[data-pl-product]");
      if (input) P.sources[Number(input.dataset.plProduct)].product = input.value;
    });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      const open = document.querySelector(".pl-modal:not(.hidden)");
      if (open && document.querySelector("#confirm-modal.hidden")) { e.preventDefault(); closeModal(open.id); }
    });
    /* 复核里点了「开始配音」后尽快刷新看板 */
    $("editor-dub")?.addEventListener("click", () => setTimeout(poll, 800));
  }

  window.renderPipelinePage = () => {
    (P.boot ? Promise.resolve() : loadBoot()).then(() => { render(); poll(); }).catch((err) => toast(err.message, "err"));
  };
  window.PipelineUI = { state: P, refresh: poll, render, renderPrecheck };

  bind();
  loadBoot().then(() => poll()).catch(() => setTimeout(poll, 4000));
})();
