"""Deterministic, offline browser checks for workbench navigation and task handling.

Run from the project root: python tests/workbench_browser.py
All application data lives in test_regressions' temporary directory. Every API
request is intercepted; these checks never submit processing or open local files.
"""

import copy
import re
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_regressions import server, tearDownModule
from playwright.sync_api import expect, sync_playwright


def finished(task_id, name, language="vi", created="2026-10-04T08:00:00"):
    return {
        "id": task_id,
        "name": name,
        "target_lang": language,
        "target_lang_text": {"vi": "越南语", "en": "英语"}[language],
        "source_lang_text": "中文",
        "created_at": created,
        "size": 1024,
        "has_srt": True,
        "missing": False,
    }


def main():
    with patch.object(server, "_warmup_canvas"):
        client = server.create_app().test_client()
    response = client.get("/api/bootstrap")
    bootstrap = response.get_json()
    response.close()
    fixture = {"bootstrap": bootstrap, "api": {}}
    writes = []
    errors = []
    output = Path(__file__).resolve().parents[1] / "output" / "workbench-interactions"
    output.mkdir(parents=True, exist_ok=True)

    def serve(route):
        path = urlsplit(route.request.url).path
        if path.startswith("/api/"):
            if route.request.method not in ("GET", "HEAD"):
                writes.append(f"{route.request.method} {path}")
            if path == "/api/bootstrap":
                payload = fixture["bootstrap"]
            elif path == "/api/job":
                payload = {"queue": fixture["bootstrap"].get("queue", {})}
            elif path == "/api/ready-assets":
                payload = {"items": fixture["bootstrap"].get("ready_assets", [])}
            elif path in fixture["api"]:
                payload = fixture["api"][path]
            else:
                payload = {}
            # No API request reaches the Flask app or an external service.
            route.fulfill(json=payload)
            return
        response = client.get(path)
        route.fulfill(status=response.status_code, body=response.data,
                      content_type=response.content_type)
        response.close()

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", serve)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1/")
        page.wait_for_function("state.data?.product && document.body.dataset.view === 'desk'")
        page.wait_for_load_state("networkidle")
        # Polling is covered by polling.test.cjs; keep this interaction fixture stable.
        page.evaluate("clearTimeout(loopTimer); loopTimer = null")

        def screenshot(filename):
            # Capture the settled interface; staggered tool-card animations can last 520 ms.
            page.wait_for_function("""() => document.getAnimations().every(animation => {
                const effect = animation.effect;
                if (!effect?.target?.getClientRects().length) return true;
                if (!Number.isFinite(effect.getComputedTiming().iterations)) return true;
                return ['finished', 'idle'].includes(animation.playState);
            })""")
            page.screenshot(path=str(output / filename))

        tasks = [
            finished("finished-a", "品牌-越南语成片", created="2026-10-04T09:00:00"),
            finished("finished-b", "品牌-英语成片", "en", "2026-10-04T08:00:00"),
            finished("finished-c", "文件状态示例", created="2026-10-04T10:00:00"),
        ]
        queue = [
            {"id": "wipe-active", "mode": "wipe", "phase": "wiping", "percent": 42,
             "task_name": "去水印主任务", "created_at": "2026-10-04T09:40:00"},
            {"id": "dub-active", "mode": "local_dub", "phase": "dubbing", "percent": 60,
             "task_name": "自动配音主任务", "created_at": "2026-10-04T09:30:00"},
            {"id": "manual-paused", "mode": "local_dub", "dub_mode": "manual",
             "phase": "paused", "task_name": "手动配音待处理"},
            {"id": "wipe-failed", "mode": "wipe", "phase": "failed",
             "task_name": "去水印失败任务", "error": "离线示例错误"},
        ]
        modules = {
            "maker": {"film": {"id": "maker-active", "status": "generating",
                                 "busy": True, "name": "短片生成示例"}},
            "mixer": {"job": {"id": "mixer-active", "status": "running",
                               "running": True, "name": "本地混剪示例"}},
            "aiMixer": {"job": {"id": "ai-complete", "status": "done", "name": "智能混剪示例"}},
            "doctor": {"job": {"id": "doctor-failed", "status": "failed",
                                "name": "分析失败示例", "error": "离线分析错误"}, "jobs": []},
            "clone": {"job": {"id": "clone-review", "status": "review", "name": "复刻审核示例"},
                      "jobs": []},
            "canvas": {"images": [{"id": "image-active", "status": "generating", "name": "画布生图示例"}],
                       "videos": [{"id": "video-complete", "status": "done", "name": "画布视频示例"}]},
        }

        def install_data(rows, jobs):
            fixture["bootstrap"] = {
                **copy.deepcopy(bootstrap), "tasks": copy.deepcopy(rows), "ready_assets": [],
                "queue": {"jobs": copy.deepcopy(jobs), "active": 2 if jobs else 0,
                          "queued": 0, "total": len(jobs), "succeed": 0, "failed": 1 if jobs else 0,
                          "max_concurrent": 2},
            }
            page.evaluate("""({boot, modules}) => {
                state.data = boot;
                for (const [name, data] of Object.entries(modules)) Object.assign(state[name], data);
                renderDesk();
                renderTasks();
                window.dispatchEvent(new CustomEvent('studio:datachange', {detail: {data: state.data}}));
            }""", {"boot": fixture["bootstrap"], "modules": modules})

        install_data(tasks, queue)
        rail_tasks = page.locator('.desk-rail [data-studio-open="tasks"]')
        drawer_rows = page.locator("#studio-task-list [data-studio-task]")

        # Counts must include loaded work from every module, not only the video queue.
        expect(page.locator("#studio-active")).to_have_text("5")
        expect(page.locator("#studio-attention")).to_have_text("4")
        expect(rail_tasks.locator(".studio-count")).to_have_text("9")
        expect(rail_tasks).to_have_attribute("aria-label", re.compile(r"5.*4"))
        page.locator('[data-studio-task-filter="active"]').click()
        expect(drawer_rows).to_have_count(5)
        assert drawer_rows.evaluate_all("rows => rows.every(row => row.dataset.status === 'active')")
        page.locator("#studio-task-search").fill("译制")
        expect(drawer_rows).to_have_count(2)
        page.locator("#studio-task-clear").click()
        expect(drawer_rows).to_have_count(5)
        page.locator('[data-task-filter="attention"]').click()
        expect(drawer_rows).to_have_count(4)
        screenshot("task-center-dark.png")
        page.locator("#studio-task-search").fill("失败")
        expect(drawer_rows).to_have_count(2)
        page.locator("#studio-task-search").fill("审核")
        expect(drawer_rows).to_have_count(1)
        page.locator("#studio-task-search").fill("没有这样的任务")
        expect(drawer_rows).to_have_count(0)
        page.locator("[data-studio-reset-tasks]").click()
        expect(page.locator("#studio-task-search")).to_have_value("")
        expect(page.locator('[data-task-filter="all"]')).to_have_attribute("aria-pressed", "true")
        expect(drawer_rows).to_have_count(14)
        summary = page.locator("#studio-task-summary")
        expect(summary).to_contain_text("14")
        assert summary.get_attribute("aria-live") == "polite" or summary.get_attribute("role") == "status"
        page.keyboard.press("Escape")

        # First-use empty state and recently used tools remain reversible.
        page.locator('[data-studio-filter="recent"]').click()
        expect(page.locator("#desk-apps .desk-app:visible")).to_have_count(0)
        expect(page.locator("#studio-tools-empty")).to_be_visible()
        page.locator('#studio-tools-empty [data-studio-filter="all"]').click()
        expect(page.locator("#desk-apps .desk-app:visible")).to_have_count(6)
        page.locator('#desk-apps [data-view="dub-auto"]').focus()
        page.keyboard.press("1")
        page.wait_for_function("state.view === 'dub-auto'")
        expect(page.locator("#page-title")).to_be_focused()
        page.locator('.desk-rail .rail-link[data-view="desk"]').click()
        page.locator('[data-studio-filter="recent"]').click()
        expect(page.locator("#desk-apps .desk-app:visible")).to_have_count(1)
        expect(page.locator('#desk-apps .desk-app[data-app="yanyi"]')).to_be_visible()
        page.locator('.tool-filter [data-studio-filter="all"]').click()

        # Task navigation must return unfinished queue work to its actual workspace.
        for task_id, view in (("wipe-active", "wipe"), ("manual-paused", "dub-edit"),
                              ("dub-active", "dub-auto")):
            rail_tasks.click()
            page.locator("#studio-task-search").fill("")
            page.locator('[data-task-filter="all"]').click()
            page.locator(f'[data-studio-task="译制:{task_id}"]').click()
            page.wait_for_function("view => state.view === view", arg=view)
            expect(page.locator("#studio-overlay")).to_be_hidden()
        page.locator('.desk-rail .rail-link[data-view="desk"]').click()

        completed_wipes = [
            {"id": "wipe-complete-auto", "mode": "wipe", "phase": "succeed", "task_name": "去水印完成自动配音"},
            {"id": "wipe-complete-manual", "mode": "wipe", "phase": "succeed", "dub_mode": "manual",
             "task_name": "去水印完成手动配音"},
        ]
        install_data(tasks, queue + completed_wipes)
        for task_id, view in (("wipe-complete-auto", "dub-auto"), ("wipe-complete-manual", "dub-edit")):
            rail_tasks.click()
            page.locator('[data-task-filter="complete"]').click()
            page.locator(f'[data-studio-task="译制:{task_id}"]').click()
            page.wait_for_function("view => state.view === view", arg=view)
        page.locator('.desk-rail .rail-link[data-view="desk"]').click()

        # A long task list exposes the remaining matches and resets its page size.
        many = [finished(f"bulk-{index:02}", f"批量成片 {index:02}") for index in range(65)]
        install_data(tasks + many, queue)
        rail_tasks.click()
        page.locator('[data-task-filter="complete"]').click()
        expect(drawer_rows).to_have_count(60)
        expect(page.locator("#studio-task-more")).to_be_visible()
        expect(summary).to_contain_text("70")
        page.locator("#studio-task-more").click()
        expect(drawer_rows).to_have_count(70)
        expect(page.locator("#studio-task-more")).to_be_hidden()
        preserved_row = page.locator('[data-studio-task="译制:bulk-50"]')
        preserved_row.focus()
        scroller = page.locator("#studio-dialog-body")
        scroll_before = scroller.evaluate("el => el.scrollTop")
        assert scroll_before > 0
        many[50]["name"] = "批量成片 50 已更新"
        install_data(tasks + many, queue)
        expect(preserved_row).to_be_focused()
        expect(preserved_row).to_contain_text("已更新")
        assert abs(scroller.evaluate("el => el.scrollTop") - scroll_before) <= 2
        page.locator('[data-task-filter="active"]').click()
        disappearing_row = page.locator('[data-studio-task="译制:wipe-active"]')
        disappearing_row.focus()
        changed_queue = copy.deepcopy(queue)
        changed_queue[0]["phase"] = "succeed"
        install_data(tasks + many, changed_queue)
        expect(page.locator("#studio-task-search")).to_be_focused()
        install_data(tasks + many, queue)
        page.locator('[data-task-filter="active"]').click()
        page.locator('[data-task-filter="complete"]').click()
        expect(drawer_rows).to_have_count(60)
        page.locator("#studio-task-search").fill("批量成片 64")
        expect(drawer_rows).to_have_count(1)
        expect(page.locator("#studio-task-more")).to_be_hidden()
        page.keyboard.press("Escape")
        install_data(tasks, queue)

        # Finished task navigation clears stale filters and identifies the selected output.
        page.locator('.desk-rail [data-view="tasks"]').click()
        page.locator("#studio-library-search").fill("不会匹配")
        page.locator("#studio-library-language").select_option("vi")
        rail_tasks.click()
        page.locator('[data-task-filter="complete"]').click()
        page.locator("#studio-task-search").fill("品牌-英语成片")
        page.locator('[data-studio-task="译制:finished-b"]').click()
        page.wait_for_function("state.view === 'tasks'")
        expect(page.locator("#studio-library-search")).to_have_value("")
        expect(page.locator("#studio-library-language")).to_have_value("")
        target = page.locator('#task-list article[data-id="finished-b"]')
        assert target.evaluate("el => el === document.activeElement || el.contains(document.activeElement)")

        # Same-ID metadata changes must render, and preserve useful keyboard focus.
        target.locator("button[data-preview]").focus()
        tasks[1]["name"] = "改名后的英语成片"
        tasks[1]["has_srt"] = False
        install_data(tasks, queue)
        expect(target.locator("h4")).to_have_text("改名后的英语成片")
        expect(target.locator("button[data-srt]")).to_have_count(0)
        expect(target.locator("button[data-preview]")).to_be_focused()
        tasks[1]["missing"] = True
        tasks[2]["missing"] = True
        install_data(tasks, queue)
        expect(target.locator("button[data-preview]")).to_be_disabled()
        expect(target.locator("button[data-download]")).to_be_disabled()
        assert "文件缺失" in target.inner_text()
        assert target.evaluate("el => el === document.activeElement || el.contains(document.activeElement)")
        assert page.evaluate("document.activeElement.getClientRects().length > 0")
        page.locator('.desk-rail .rail-link[data-view="desk"]').click()
        missing_recent = page.locator('[data-studio-preview="finished-c"]')
        expect(missing_recent).to_be_disabled()
        assert "文件缺失" in missing_recent.inner_text(), "Missing reason must be visible"

        # Picking a historical analysis/clone must survive a bootstrap returning the newest job.
        for module, label in (("doctor", "视频分析"), ("clone", "视频复刻")):
            selected = {"id": f"{module}-historical", "status": "failed", "name": f"历史 {label}任务",
                        "error": "历史任务错误", "segments": []}
            newest = {"id": f"{module}-latest", "status": "draft", "name": f"最新 {label}任务"}
            fixture["api"][f"/api/{module}/bootstrap"] = {"job": newest, "jobs": [newest, selected],
                                                          "settings": {}, "ffmpeg": True}
            fixture["api"][f"/api/{module}/jobs/{selected['id']}"] = selected
            modules[module]["job"] = newest
            modules[module]["jobs"] = [selected]
            install_data(tasks, queue)
            rail_tasks.click()
            page.locator('[data-task-filter="all"]').click()
            page.locator("#studio-task-search").fill("历史")
            page.locator(f'[data-studio-task="{label}:{selected["id"]}"]').click()
            page.wait_for_function("({module, id}) => state[module].job.id === id",
                                   arg={"module": module, "id": selected["id"]})
            page.wait_for_function("module => state.view === module", arg=module)
            page.locator('.desk-rail .rail-link[data-view="desk"]').click()

        # Search and the visible rail expose keyboard navigation in both appearances.
        page.keyboard.press("Control+k")
        page.locator("#studio-command-input").fill("画面清理")
        expect(page.locator(".studio-command-item")).to_have_count(1)
        page.keyboard.press("Enter")
        page.wait_for_function("state.view === 'wipe'")
        expect(page.locator("#page-title")).to_be_focused()
        page.keyboard.press("Escape")
        page.wait_for_function("state.view === 'desk'")
        expect(page.locator('#desk-apps .desk-app[data-app="yanyi"] .desk-app-open')).to_be_focused()
        page.locator('.desk-rail .rail-link[data-view="desk"]').focus()
        page.keyboard.press("ArrowDown")
        expect(page.locator('.desk-rail [data-view="tasks"]')).to_be_focused()
        for theme in ("dark", "light"):
            if page.locator("html").get_attribute("data-theme") != theme:
                page.locator("#theme-toggle").click()
            expect(page.locator("html")).to_have_attribute("data-theme", theme)
            screenshot(f"workbench-{theme}.png")
            rail_tasks.click()
            expect(page.locator("#studio-dialog")).to_be_visible()
            page.keyboard.press("Escape")

        # Mobile navigation dismisses by Escape/backdrop and returns the toggle focus.
        page.set_viewport_size({"width": 390, "height": 780})
        toggle = page.locator("#rail-toggle")
        backdrop = page.locator("#rail-backdrop")
        for dismissal in ("escape", "backdrop"):
            toggle.click()
            expect(toggle).to_have_attribute("aria-expanded", "true")
            expect(backdrop).to_be_visible()
            assert page.locator("#main").evaluate("el => el.inert")
            assert page.locator("#appbar").evaluate("el => el.inert")
            page.locator('.desk-rail .rail-link[data-view="settings"]').focus()
            page.keyboard.press("Tab")
            expect(page.locator(".workspace-brand-home")).to_be_focused()
            if dismissal == "escape":
                page.keyboard.press("Escape")
            else:
                bounds = backdrop.bounding_box()
                backdrop.click(position={"x": bounds["width"] - 20, "y": 200})
            expect(toggle).to_have_attribute("aria-expanded", "false")
            expect(backdrop).to_be_hidden()
            expect(toggle).to_be_focused()
            assert not page.locator("#main").evaluate("el => el.inert")
        for view in ("desk", "tasks"):
            page.locator(f'.desk-rail .rail-link[data-view="{view}"]').click()
            page.wait_for_function("view => state.view === view", arg=view)
            assert page.locator("main").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
            assert page.locator("body").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
            search = page.locator(".appbar .studio-search-trigger")
            theme = page.locator("#theme-toggle")
            expect(search).to_be_visible()
            expect(theme).to_be_visible()
            search_bounds, theme_bounds = search.bounding_box(), theme.bounding_box()
            appbar_bounds = page.locator("#appbar").bounding_box()
            for bounds in (search_bounds, theme_bounds):
                assert bounds["x"] >= appbar_bounds["x"] - 1
                assert bounds["x"] + bounds["width"] <= min(390, appbar_bounds["x"] + appbar_bounds["width"]) + 1
                assert bounds["y"] >= appbar_bounds["y"] - 1
                assert bounds["y"] + bounds["height"] <= appbar_bounds["y"] + appbar_bounds["height"] + 1
            assert (search_bounds["x"] + search_bounds["width"] <= theme_bounds["x"]
                    or theme_bounds["x"] + theme_bounds["width"] <= search_bounds["x"]), "Mobile toolbar controls overlap"
        screenshot("library-mobile-light.png")
        assert not writes, f"Unexpected API writes: {writes}"
        assert not errors, errors
        browser.close()
    print("PASS: task overview, search/filter/pagination, task navigation, metadata/focus, themes and mobile rail")


if __name__ == "__main__":
    try:
        main()
    finally:
        tearDownModule()
