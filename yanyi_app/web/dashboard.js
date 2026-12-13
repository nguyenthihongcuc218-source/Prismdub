/* Dashboard presents the existing application state; no separate task store or poller. */
(() => {
  "use strict";
  const byId = (id) => document.getElementById(id);
  const text = (id, value) => { const node = byId(id); if (node) node.textContent = String(value); };
  const safe = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const time = (value) => { const n = Number(value); return Number.isFinite(n) && n > 0 ? n * (n < 1e12 ? 1000 : 1) : Date.parse(value) || 0; };
  let filter = "all";
  let online = null;
  let recentFingerprint = "";
  const recentRoutes = () => window.StudioUI?.recentViews?.() || [];

  function applyFilter() {
    const recent = recentRoutes().map((item) => typeof item === "string" ? item : item.view);
    let shown = 0;
    document.querySelectorAll("#desk-apps .desk-app").forEach((card) => {
      const app = WORKBENCH_APPS.find((item) => item.id === card.dataset.app);
      const visible = filter === "all" || app?.routes.some((route) => recent.includes(route.view));
      card.classList.toggle("hidden", !visible);
      if (visible) shown++;
    });
    byId("studio-tools-empty")?.classList.toggle("hidden", shown > 0);
    document.querySelectorAll("[data-studio-filter]").forEach((button) => {
      const active = button.dataset.studioFilter === filter;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });
  }

  function renderConnection() {
    const loaded = Boolean(state.data?.product);
    const disconnected = online === false;
    const node = byId("studio-connection");
    if (node) {
      node.textContent = disconnected ? "连接中断，重试中" : loaded ? "本地工作区" : "连接中";
      node.classList.toggle("is-off", disconnected);
    }
    text("studio-overview-note", disconnected ? "当前显示上次读取的数据" : loaded ? "任务已同步" : "等待连接");
  }

  function renderDashboard() {
    const data = state.data;
    const loaded = Boolean(data?.product);
    const rows = window.StudioUI?.collectTasks?.() || [];
    const items = data?.ready_assets || [];
    text("studio-completed", loaded ? (data.tasks || []).length : "—");
    text("studio-active", loaded ? rows.filter((row) => row.kind === "active").length : "—");
    text("studio-materials", loaded ? items.filter((item) => !item.missing && ["ready", "cleaned"].includes(item.status || "ready")).length : "—");
    text("studio-attention", loaded ? rows.filter((row) => row.kind === "attention").length : "—");
    byId("studio-attention")?.closest("button")?.classList.toggle("has-attention", rows.some((row) => row.kind === "attention"));
    renderConnection();
    applyFilter();
    const tasks = [...(data?.tasks || [])].sort((a, b) => time(b.created_at) - time(a.created_at)).slice(0, 3);
    const fingerprint = JSON.stringify([loaded, tasks.map((task) => [task.id || task.task_id, task.name, task.created_at, task.target_lang_text, task.target_lang, task.missing])]);
    const recent = byId("studio-recent");
    if (recent && fingerprint !== recentFingerprint) {
      recentFingerprint = fingerprint;
      const focusedId = document.activeElement?.dataset.studioPreview;
      recent.innerHTML = tasks.length ? tasks.map((task) => `<button type="button" class="recent-row${task.missing ? " is-missing" : ""}" data-studio-preview="${safe(task.id || task.task_id)}" ${task.missing ? 'disabled title="文件缺失，请在成片页定位文件"' : `aria-label="预览 ${safe(task.name || "未命名成片")}"`}>
        <span class="recent-visual" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="m10 8 6 4-6 4z"/></svg></span>
        <span class="recent-info"><strong>${safe(task.name || "未命名成片")}</strong><span>${safe([task.target_lang_text || task.target_lang, formatStamp(task.created_at)].filter(Boolean).join(" · "))}</span>${task.missing ? '<small class="recent-missing">文件缺失 · 在成片页定位</small>' : ""}</span><span class="recent-state">${task.missing ? "" : "预览"}</span></button>`).join("") : `<div class="dashboard-empty"><span class="empty-film" aria-hidden="true">▷</span><div><strong>${loaded ? "暂无成片" : "等待连接"}</strong><p>${loaded ? "完成的视频会保存在这里。" : "连接恢复后自动更新。"}</p>${loaded ? '<button type="button" class="btn outline sm" data-view="dub-auto">导入视频</button>' : ""}</div></div>`;
      if (focusedId) {
        const replacement = [...recent.querySelectorAll("[data-studio-preview]")].find((button) => button.dataset.studioPreview === focusedId && !button.disabled);
        (replacement || recent.closest(".recent-panel")?.querySelector("[data-view]"))?.focus({ preventScroll: true });
      }
    }
    const select = byId("studio-library-language");
    if (select) {
      const current = select.value;
      const languages = new Map((data?.tasks || []).map((task) => [task.target_lang || task.target_lang_text || "", task.target_lang_text || task.target_lang || ""]));
      languages.delete("");
      const signature = JSON.stringify([...languages]);
      if (signature !== select.dataset.languages) {
        select.innerHTML = `<option value="">全部语言</option>` + [...languages].map(([code, label]) => `<option value="${safe(code)}">${safe(label)}</option>`).join("");
        select.value = languages.has(current) ? current : "";
        select.dataset.languages = signature;
        if (current !== select.value) renderTasks();
      }
    }
  }

  window.addEventListener("studio:datachange", renderDashboard);
  window.addEventListener("studio:viewchange", () => requestAnimationFrame(applyFilter));
  window.addEventListener("studio:connection", (event) => { online = event.detail.online; renderConnection(); });
  document.addEventListener("click", (event) => {
    const filterButton = event.target.closest("[data-studio-filter]");
    if (filterButton) { filter = filterButton.dataset.studioFilter; applyFilter(); }
    const preview = event.target.closest("[data-studio-preview]");
    if (preview && !preview.disabled) previewAsset(preview.dataset.studioPreview);
    if (event.target.closest("[data-studio-reset-library]")) {
      byId("studio-library-search").value = "";
      byId("studio-library-language").value = "";
      renderTasks();
      byId("studio-library-search").focus();
    }
  });
  byId("studio-library-search")?.addEventListener("input", renderTasks);
  byId("studio-library-language")?.addEventListener("change", renderTasks);
  byId("studio-library-sort")?.addEventListener("change", renderTasks);
  text("studio-date", new Date().toLocaleDateString("zh-CN", { month: "long", day: "numeric", weekday: "long" }));
  renderDesk();
  renderDashboard();
})();
/* Consistent workspace navigation across all tools. */
(() => {
  const rail = document.querySelector('.desk-rail');
  const toggle = document.getElementById('rail-toggle');
  if (!rail || !toggle) return;
  rail.id = 'workspace-navigation';
  toggle.setAttribute('aria-controls', rail.id);
  const backdrop = document.createElement('button');
  backdrop.id = 'rail-backdrop';
  backdrop.className = 'rail-backdrop';
  backdrop.type = 'button';
  backdrop.hidden = true;
  backdrop.tabIndex = -1;
  backdrop.setAttribute('aria-label', '收起侧栏');
  document.body.appendChild(backdrop);
  let mobileOpen = false;
  let inertBeforeOpen = [];
  const icons = {
    desk: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    extract: '<path d="M12 3v10m0 0-3.5-3.5M12 13l3.5-3.5"/><path d="M4 16.5V18a3 3 0 0 0 3 3h10a3 3 0 0 0 3-3v-1.5"/>',
    wipe: '<path d="M15.5 4.5 21 10 12 19H7l-3.5-3.5a2 2 0 0 1 0-2.8L14.7 4.5a1.4 1.4 0 0 1 1.8 0z"/><path d="M9 9.5 15.5 16M6 21h14"/>',
    'dub-auto': '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8.5 21h7"/>',
    'dub-edit': '<path d="M4 20h4L19 9a2.1 2.1 0 0 0-3-3L5 17v3z"/><path d="m13.5 6.5 3 3"/>',
    pipeline: '<rect x="3" y="4" width="5" height="16" rx="1.5"/><rect x="10" y="4" width="5" height="11" rx="1.5"/><rect x="17" y="4" width="4" height="7" rx="1.5"/>',
    tasks: '<path d="M6 3h12M4 6h16"/><rect x="3" y="9" width="18" height="12" rx="2"/><path d="m10 12 5 3-5 3Z"/>',
    activity: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="m7 12 3 3 7-7M7 18h10"/>',
    settings: '<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="3"/><circle cx="15" cy="17" r="3"/>'
  };
  rail.querySelectorAll('.rail-link').forEach(button => {
    button.title = button.querySelector('b')?.textContent || button.textContent.trim();
    button.setAttribute('aria-label', button.title);
    const key = button.dataset.view || (button.dataset.studioOpen === 'tasks' ? 'activity' : '');
    const mark = button.querySelector('span');
    if (mark && icons[key]) mark.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${icons[key]}</svg>`;
  });
  try { document.body.classList.toggle('rail-collapsed', localStorage.getItem('yingwu.sidebar.collapsed') === '1'); } catch (_) {}
  const contextNav = document.createElement('nav');
  contextNav.className = 'tool-navigation';
  contextNav.setAttribute('aria-label', '当前工具操作');
  document.querySelector('.topbar-title').appendChild(contextNav);
  function sync() {
    const expandedMobile = window.innerWidth <= 900 && document.body.classList.contains('rail-expanded');
    if (expandedMobile !== mobileOpen) {
      if (expandedMobile) {
        inertBeforeOpen = [document.getElementById('main'), document.getElementById('appbar')].filter(Boolean).map(node => [node, node.inert]);
        inertBeforeOpen.forEach(([node]) => { node.inert = true; });
      } else {
        inertBeforeOpen.forEach(([node, inert]) => { node.inert = inert; });
        inertBeforeOpen = [];
      }
      mobileOpen = expandedMobile;
    }
    backdrop.hidden = !mobileOpen;
    const module = WORKBENCH_APPS.find(app => app.routes.some(route => route.view === state.view));
    const routes = state.view === 'desk' || state.view === 'tasks' ? []
      : state.view === 'settings' ? [{view:'settings',label:'翻译设置'}, ...WORKBENCH_APPS.flatMap(app => app.routes.filter(route => route.view.endsWith('-settings')).map(route => ({view:route.view,label:app.name + '设置'})))]
      : (module?.routes || []).filter(route => !['home','tasks'].includes(route.view));
    const markup = routes.map(route => `<button type="button" data-view="${esc(route.view)}" class="${state.view === route.view ? 'active' : ''}" ${state.view === route.view ? 'aria-current="page"' : ''}>${esc(route.label)}</button>`).join('');
    if (contextNav.innerHTML !== markup) contextNav.innerHTML = markup;
    contextNav.hidden = !routes.length;
    rail.querySelectorAll('[data-view]').forEach(button => {
      const active = button.dataset.studioModule
        ? !['desk', 'tasks', 'settings'].includes(state.view) && button.dataset.studioModule === shellName(state.view)
        : button.dataset.view === state.view;
      button.classList.toggle('active', active);
      if (active) button.setAttribute('aria-current', 'page');
      else button.removeAttribute('aria-current');
    });
    const expanded = window.innerWidth <= 900 ? document.body.classList.contains('rail-expanded') : !document.body.classList.contains('rail-collapsed');
    toggle.setAttribute('aria-label', expanded ? '收起侧栏' : '展开侧栏');
    toggle.title = toggle.getAttribute('aria-label');
    toggle.setAttribute('aria-expanded', String(expanded));
  }
  toggle.addEventListener('click', () => {
    if (window.innerWidth <= 900) document.body.classList.toggle('rail-expanded');
    else {
      document.body.classList.toggle('rail-collapsed');
      try { localStorage.setItem('yingwu.sidebar.collapsed', document.body.classList.contains('rail-collapsed') ? '1' : '0'); } catch (_) {}
    }
    sync();
    requestAnimationFrame(layoutDockScroll);
  });
  function closeMobile(restoreFocus = true) {
    if (!document.body.classList.contains('rail-expanded')) return;
    document.body.classList.remove('rail-expanded');
    sync();
    if (restoreFocus) toggle.focus({ preventScroll: true });
  }
  backdrop.addEventListener('click', () => closeMobile());
  document.addEventListener('click', event => {
    if (event.target.closest('[data-studio-open], .rail-link[data-view], .workspace-brand-home')) closeMobile(false);
  });
  window.addEventListener('keydown', event => {
    if (!mobileOpen || document.body.classList.contains('studio-modal-open')) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopImmediatePropagation();
      closeMobile();
    } else if (event.key === 'Tab') {
      const controls = [...rail.querySelectorAll('button:not([disabled])')].filter(node => node.getClientRects().length);
      const first = controls[0];
      const last = controls[controls.length - 1];
      if (event.shiftKey && (document.activeElement === first || !rail.contains(document.activeElement))) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && (document.activeElement === last || !rail.contains(document.activeElement))) { event.preventDefault(); first?.focus(); }
    }
  }, true);
  window.addEventListener('studio:viewchange', () => { closeMobile(false); sync(); });
  window.addEventListener('resize', () => { if (window.innerWidth > 900) closeMobile(false); sync(); });
  sync();
})();
