"""Review homepage typography, with fixed copy, isolated data and offline requests."""
import argparse
import json
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_regressions import server, tearDownModule
from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("before", "after"), default="after")
    parser.add_argument("--expect-font", default="Noto Sans SC")
    args = parser.parse_args()
    with patch.object(server, "_warmup_canvas"):
        client = server.create_app().test_client()
    response = client.get("/api/bootstrap")
    bootstrap = response.get_json()
    response.close()
    bootstrap["tasks"] = []
    bootstrap["ready_assets"] = []
    bootstrap["queue"] = {"jobs": [], "active": 0, "queued": 0, "total": 0,
                          "succeed": 0, "failed": 0, "max_concurrent": 2}
    output = Path(__file__).resolve().parents[1] / "output" / "typography-refinement"
    output.mkdir(parents=True, exist_ok=True)
    errors, writes = [], []
    typography = []

    def serve(route):
        url = urlsplit(route.request.url)
        if url.path.startswith("/api/"):
            if route.request.method not in ("GET", "HEAD"):
                writes.append(f"{route.request.method} {url.path}")
            if url.path == "/api/bootstrap":
                payload = bootstrap
            elif url.path == "/api/job":
                payload = {"queue": bootstrap["queue"]}
            elif url.path == "/api/ready-assets":
                payload = {"items": []}
            else:
                payload = {}
            route.fulfill(json=payload)
            return
        if url.hostname != "127.0.0.1":
            route.fulfill(status=204)
            return
        if args.phase == "before" and url.path in ("/assets/styles.css", "/assets/studio.css", "/assets/theme.css"):
            baseline = output / "baseline" / Path(url.path).name
            route.fulfill(body=baseline.read_bytes(), content_type="text/css")
            return
        response = client.get(url.path)
        route.fulfill(status=response.status_code, body=response.data,
                      content_type=response.content_type)
        response.close()

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", serve)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1/")
        page.wait_for_function("state.data?.product && state.view === 'desk'")
        page.wait_for_load_state("networkidle")
        page.evaluate("() => document.fonts.ready")
        page.evaluate("clearTimeout(loopTimer); loopTimer = null")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        expect(page.locator("#page-desk h1")).to_have_text("工作区")
        expect(page.locator("#production-section-title")).to_have_text("制作")
        expect(page.locator("#studio-connection")).to_be_visible()
        expect(page.locator("#desk-apps .desk-app")).to_have_count(6)
        expect(page.locator("#studio-completed")).to_have_text("0")
        expect(page.locator("#studio-recent .recent-row")).to_have_count(0)
        expect(page.locator("#studio-recent .dashboard-empty")).to_be_visible()
        expect(page.locator("#recent-section-title")).to_have_text("最近成片")
        expect(page.locator(".recent-panel .panel-head .text-btn")).to_have_text("全部成片")
        expect(page.locator("#studio-recent .dashboard-empty strong")).to_have_text("暂无成片")
        expect(page.locator("#studio-recent .dashboard-empty p")).to_have_text("完成的视频会保存在这里。")
        expect(page.locator("#studio-recent .dashboard-empty button")).to_have_text("导入视频")
        cards = page.locator("#desk-apps .desk-app strong").all_text_contents()
        assert cards == ["译制", "视频复刻", "产品短片", "剪辑", "视频分析", "画布"]
        assert page.locator("#desk-apps .desk-app p").all_text_contents() == [
            "识别、翻译与配音", "沿用参考分镜，替换画面素材", "产品素材与分镜制作",
            "片段编排与批量合成", "镜头、文案与节奏拆解", "图像与视频的自由编排"]
        assert page.locator(".workbench-overview button > span").all_text_contents() == [
            "进行中", "需处理", "成片"]
        assert page.locator(".rail-production .rail-link b").all_text_contents() == cards
        cdp = page.context.new_cdp_session(page)
        cdp.send("DOM.enable")
        cdp.send("CSS.enable")
        root_id = cdp.send("DOM.getDocument")["root"]["nodeId"]
        targets = {"title":"#page-desk h1", "module-title":"#desk-apps .desk-app strong",
                   "module-description":"#desk-apps .desk-app p",
                   "sidebar-label":".rail-production .rail-link b"}
        for width, height in ((1440, 900), (390, 860)):
            page.set_viewport_size({"width": width, "height": height})
            page.locator("main").evaluate("el => el.scrollTop = 0")
            page.wait_for_function("""() => document.getAnimations().every(animation => {
                const effect = animation.effect;
                if (!effect?.target?.getClientRects().length) return true;
                if (!Number.isFinite(effect.getComputedTiming().iterations)) return true;
                return ['finished', 'idle'].includes(animation.playState);
            })""")
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            expect(page.locator("#page-desk h1")).to_be_visible()
            for selector in ("body", "main", "#page-desk"):
                assert page.locator(selector).evaluate("el => el.scrollWidth <= el.clientWidth + 2"), selector
            page.screenshot(path=str(output / f"home-{args.phase}-dark-{width}.png"))
            for role, selector in targets.items():
                node_id = cdp.send("DOM.querySelector", {"nodeId":root_id,"selector":selector})["nodeId"]
                fonts = cdp.send("CSS.getPlatformFontsForNode", {"nodeId":node_id})["fonts"]
                visible = page.locator(selector).first.is_visible()
                computed = page.locator(selector).first.evaluate("""el => {
                    const css=getComputedStyle(el); const rect=el.getBoundingClientRect();
                    return {text:el.textContent.trim(),family:css.fontFamily,size:css.fontSize,
                        weight:css.fontWeight,lineHeight:css.lineHeight,letterSpacing:css.letterSpacing,
                        width:rect.width,height:rect.height};
                }""")
                typography.append({"width":width,"role":role,"visible":visible,
                                   "computed":computed,"renderedFonts":fonts})
                if args.phase == "after" and visible:
                    normalized = lambda value: str(value).lower().replace(" ", "").replace("-", "")
                    expected = normalized(args.expect_font)
                    assert any(font.get("isCustomFont") and font.get("glyphCount",0)>0
                               and expected in normalized(font.get("familyName", "")+font.get("postScriptName", ""))
                               for font in fonts), f"{role}: expected custom {args.expect_font}, got {fonts}"
        copy = page.evaluate("""() => ({
            title: document.querySelector('#page-desk h1').textContent.trim(),
            group: document.querySelector('#production-section-title').textContent.trim(),
            tools: [...document.querySelectorAll('#desk-apps .desk-app')].map(card => ({
                name:card.querySelector('strong').textContent.trim(),
                description:card.querySelector('p').textContent.trim()})),
            empty:document.querySelector('#studio-recent .dashboard-empty').innerText,
            page:document.querySelector('#page-desk').innerText
        })""")
        copy["normalizedPageText"] = " ".join(page.locator("#page-desk").text_content().split())
        report = {"phase":args.phase,"copy":copy,"typography":typography,"errors":errors,"writes":writes}
        (output / f"typography-{args.phase}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        assert not errors, errors
        assert not writes, writes
        browser.close()
    print(f"PASS: {args.phase} homepage typography, fixed copy, desktop/mobile layout, actual rendered fonts; no API writes")


if __name__ == "__main__":
    try:
        main()
    finally:
        tearDownModule()
