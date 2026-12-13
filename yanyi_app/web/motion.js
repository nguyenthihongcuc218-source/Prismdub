/* ==========================================================================
   棱声 · 动效层（motion.js）
   1 · 卡片 3D 倾斜跟随：写入 --tilt-x / --tilt-y，抬升由 CSS 的 .is-tilting 负责
   2 · 概览计数滚动：数值变化时逐帧逼近，不出现跳变
   3 · 入场揭示：滚动进入视口时逐项浮起
   全部动效在 prefers-reduced-motion 下自动关闭；揭示带兜底计时器，
   任何情况下都不会把内容留在不可见状态。
   ========================================================================== */
(function () {
  "use strict";

  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  var main = document.getElementById("main");

  /* ======================================================================
     1 · 3D 倾斜跟随
     ====================================================================== */
  var TILT_MAX = 5.5; // 纵向俯仰（度）
  var TILT_SHIFT = 8; // 横向偏转（度）

  function bindTilt(el) {
    if (el.dataset.tiltBound === "1") return;
    el.dataset.tiltBound = "1";

    var px = 0.5;
    var py = 0.5;
    var raf = 0;

    function paint() {
      raf = 0;
      var rx = (0.5 - py) * 2 * TILT_MAX;
      var ry = (px - 0.5) * 2 * TILT_SHIFT;
      el.style.setProperty("--tilt-x", rx.toFixed(2) + "deg");
      el.style.setProperty("--tilt-y", ry.toFixed(2) + "deg");
    }

    function schedule() {
      if (!raf && !reduce.matches) raf = requestAnimationFrame(paint);
    }

    function active(event) {
      return event.pointerType === "mouse" && !reduce.matches;
    }

    el.addEventListener("pointerenter", function (event) {
      if (!active(event)) return;
      el.classList.add("is-tilting");
    });

    el.addEventListener("pointermove", function (event) {
      if (!active(event)) return;
      var rect = el.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      px = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
      py = Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height));
      schedule();
    });

    function rest() {
      el.classList.remove("is-tilting");
      px = 0.5;
      py = 0.5;
      schedule();
    }

    el.addEventListener("pointerleave", rest);
    el.addEventListener("pointercancel", rest);
    el.addEventListener("blur", rest, true);
  }

  /* ======================================================================
     2 · 概览计数滚动
     ====================================================================== */
  var counters = new WeakMap();
  var rolling = new WeakSet();

  function readNumber(text) {
    var value = Number(String(text == null ? "" : text).replace(/[^\d.-]/g, ""));
    return Number.isFinite(value) ? value : null;
  }

  function tweenNumber(el, to) {
    var from = counters.get(el);
    if (from == null) from = 0;
    counters.set(el, to);
    if (reduce.matches || from === to) {
      el.textContent = String(to);
      return;
    }
    rolling.add(el);
    var start = performance.now();
    var duration = 560;

    function step(now) {
      var t = Math.min(1, (now - start) / duration);
      var eased = 1 - Math.pow(1 - t, 3);
      el.textContent = String(Math.round(from + (to - from) * eased));
      if (t < 1) {
        requestAnimationFrame(step);
      } else {
        el.textContent = String(to);
        rolling.delete(el);
      }
    }

    requestAnimationFrame(step);
  }

  function bindCounter(el) {
    if (el.dataset.counterBound === "1") return;
    el.dataset.counterBound = "1";

    var initial = readNumber(el.textContent);
    counters.set(el, initial == null ? 0 : initial);

    new MutationObserver(function () {
      if (rolling.has(el)) return; // 自己写的中间帧
      var value = readNumber(el.textContent);
      if (value == null) return;
      if (value === counters.get(el)) return; // 自己写的终值
      tweenNumber(el, value);
    }).observe(el, { childList: true, characterData: true, subtree: true });
  }

  /* ======================================================================
     3 · 入场揭示
     ====================================================================== */
  var REVEAL_SELECTOR = ".recent-row, .library-card, .ready-card, .workbench-overview > button, .desk-flow-section";
  var revealObserver = null;

  function reveal(el) {
    el.classList.add("is-revealed");
    el.addEventListener(
      "transitionend",
      function () {
        el.style.transitionDelay = "";
      },
      { once: true }
    );
  }

  function bindReveal(el, index) {
    if (el.dataset.revealBound === "1") return;
    el.dataset.revealBound = "1";

    if (reduce.matches || !revealObserver) {
      el.classList.add("is-revealed");
      return;
    }

    var rect = el.getBoundingClientRect();
    var inView = rect.top < window.innerHeight - 40 && rect.bottom > 0;
    if (inView) {
      // 首屏内容不隐藏，避免闪烁
      el.classList.add("is-revealed");
      return;
    }

    el.style.transitionDelay = (index % 6) * 45 + "ms";
    el.classList.add("motion-reveal");
    revealObserver.observe(el);
    // 兜底：观察器万一没回调，1.4s 后强制显示
    window.setTimeout(function () {
      if (!el.classList.contains("is-revealed")) reveal(el);
    }, 1400);
  }

  function initRevealObserver() {
    if (!("IntersectionObserver" in window)) return null;
    return new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          reveal(entry.target);
          revealObserver.unobserve(entry.target);
        });
      },
      { root: null, rootMargin: "0px 0px -8% 0px", threshold: 0.08 }
    );
  }

  /* ======================================================================
     4 · 扫描与生命周期
     ====================================================================== */
  function scan() {
    document.querySelectorAll("[data-tilt]").forEach(bindTilt);

    ["studio-active", "studio-attention", "studio-completed"].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) bindCounter(el);
    });

    var seen = {};
    document.querySelectorAll(REVEAL_SELECTOR).forEach(function (el) {
      var key = el.parentElement;
      seen[key] = (seen[key] || 0) + 1;
      bindReveal(el, seen[key] - 1);
    });
  }

  var scanTimer = 0;
  function scheduleScan() {
    window.clearTimeout(scanTimer);
    scanTimer = window.setTimeout(scan, 120);
  }

  function start() {
    revealObserver = initRevealObserver();
    scan();

    // 视图切换 / 列表重绘后重新绑定
    window.addEventListener("studio:viewchange", scheduleScan);
    if (main && "MutationObserver" in window) {
      new MutationObserver(scheduleScan).observe(main, { childList: true, subtree: true });
    }

    reduce.addEventListener?.("change", function () {
      document.querySelectorAll(".motion-reveal").forEach(reveal);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
