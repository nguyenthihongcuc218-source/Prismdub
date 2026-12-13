"""Visual and interaction checks for the graphite UI (offline data)."""
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_regressions import server, tearDownModule
from playwright.sync_api import sync_playwright


def main():
    with patch.object(server, "_warmup_canvas"):
        client = server.create_app().test_client()
    out = Path(__file__).resolve().parents[1] / "output" / "ui-minimal"
    out.mkdir(parents=True, exist_ok=True)

    def serve(route):
        url = urlsplit(route.request.url)
        if url.path.startswith("/api/") and url.path != "/api/bootstrap":
            route.fulfill(json={})
            return
        response = client.get(url.path)
        route.fulfill(status=response.status_code, body=response.data, content_type=response.content_type)
        response.close()

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", serve)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1/")
        page.wait_for_function("document.body.dataset.view === 'desk'")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "home-wide.png"))
        page.locator("#desk-apps [data-view=\"dub-auto\"]").click()
        page.wait_for_function("document.body.dataset.view === 'dub-auto'")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "dubbing.png"))
        page.locator(".workspace-brand-home").click()
        page.locator(".desk-rail [data-view=settings]").click()
        page.wait_for_function("document.body.dataset.view === 'settings'")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "settings.png"))
        page.keyboard.press("Control+k")
        page.locator("#studio-command-input").fill("画面清理")
        assert page.locator(".studio-command-item").count() > 0
        page.screenshot(path=str(out / "search.png"))
        page.keyboard.press("Enter")
        page.wait_for_function("document.body.dataset.view === 'wipe'")
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "wipe.png"))
        page.locator(".workspace-brand-home").click()
        page.locator(".desk-rail [data-studio-open=tasks]").click()
        assert page.locator("#studio-dialog").is_visible()
        page.locator('[data-task-filter="active"]').click()
        page.locator('[data-task-filter="all"]').click()
        page.screenshot(path=str(out / "tasks.png"))
        page.keyboard.press("Escape")
        assert not page.locator("#studio-overlay").is_visible()
        page.locator('#rail-toggle').click()
        assert page.locator('body').evaluate("e => e.classList.contains('rail-collapsed')")
        page.locator('#rail-toggle').click()
        assert page.locator('.desk-rail .rail-link').count() == 10
        assert page.locator('.rail-production .rail-link').count() == 6
        assert page.locator('.creation-launch, .workspace-shortcuts').count() == 0
        assert page.locator('#desk-apps .desk-app').count() == 6
        assert page.locator('#desk-apps .desk-app strong').all_text_contents() == [
            "译制", "视频复刻", "产品短片", "剪辑", "视频分析", "画布"]
        page.locator('#desk-apps [data-view="dub-auto"]').click()
        page.locator('.tool-navigation [data-view="dub-edit"]').click()
        page.wait_for_function("document.body.dataset.view === 'dub-edit'")
        page.locator('.tool-navigation [data-view="extract"]').click()
        page.wait_for_function("document.body.dataset.view === 'extract'")
        page.locator('.workspace-brand-home').click()
        for width, height in ((1024, 640), (390, 780)):
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(300)
            assert page.locator("main").evaluate("e => e.scrollWidth <= e.clientWidth + 1"), "Horizontal overflow"
            page.screenshot(path=str(out / f"home-{width}.png"))
        assert not errors, errors
        browser.close()
        print("PASS: quick start, navigation, keyboard search, task drawer, responsive layout")


if __name__ == "__main__":
    try:
        main()
    finally:
        tearDownModule()
