"""Real Chromium wheel regression, using isolated offline application data."""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_regressions import server, tearDownModule
from playwright.sync_api import sync_playwright


def main():
    with patch.object(server, "_warmup_canvas"):
        client = server.create_app().test_client()

    def serve(route):
        from urllib.parse import urlsplit
        url = urlsplit(route.request.url)
        # All browser requests stay offline, including auxiliary bootstraps.
        if url.path.startswith("/api/") and url.path != "/api/bootstrap":
            route.fulfill(json={})
            return
        response = client.get(url.path)
        route.fulfill(status=response.status_code, body=response.data,
                      content_type=response.content_type)
        response.close()

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        page.route("**/*", serve)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        for width, height in ((1300, 820), (1366, 768), (1024, 640), (900, 600)):
            page.set_viewport_size({"width": width, "height": height})
            page.goto("http://127.0.0.1/")
            page.wait_for_function("document.body.dataset.view === 'desk'")
            page.wait_for_timeout(300)  # Finish the view transition before wheel input.
            if width == 1300:
                out = Path(__file__).resolve().parents[1] / 'output' / 'ui-minimal'
                out.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(out / 'home.png'), full_page=True)
            before = page.locator("main").evaluate("e => ({top: e.scrollTop, height: e.clientHeight, content: e.scrollHeight, overflow: getComputedStyle(e).overflowY})")
            page.mouse.move(width // 2, height // 2)
            page.mouse.wheel(0, 6000)
            page.wait_for_timeout(400)
            after = page.locator("main").evaluate("e => ({top: e.scrollTop, height: e.clientHeight, content: e.scrollHeight})")
            footer = page.locator(".recent-panel").bounding_box()
            print(f"{width}x{height}: before={before}, after={after}, footer={footer}", flush=True)
            assert after["top"] > 0 or before["content"] <= before["height"], "Mouse wheel did not move the homepage"
            assert abs(after["top"] + after["height"] - after["content"]) <= 2, "Cannot reach the bottom"
            assert footer and footer["y"] >= 0 and footer["y"] + footer["height"] <= height, "Footer is clipped"
            page.mouse.wheel(0, -6000)
            page.wait_for_timeout(300)
            assert page.locator("main").evaluate("e => e.scrollTop") == 0
            # Returning from an editor must not reapply the homepage scroll lock.
            page.evaluate("setView('dub-auto'); setView('desk')")
            assert page.locator("main").evaluate("e => getComputedStyle(e).overflowY") == "auto"
        assert not errors, errors
        print("PASS: wheel down/up, footer reachability and returning home at four window sizes")
        browser.close()


if __name__ == "__main__":
    try:
        main()
    finally:
        tearDownModule()
