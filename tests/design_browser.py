"""Offline, multi-module layout review in Edge; no processing task is submitted.

Run from the project root: python tests/design_browser.py
Screenshots and the measured layout report are written to output/design-refinement/.
"""

import argparse
import copy
import json
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_regressions import server, tearDownModule
from playwright.sync_api import expect, sync_playwright


VIEWS = ("desk", "dub-auto", "dub-edit", "wipe", "extract", "maker-products",
         "maker-studio", "mixer", "mixer-ai", "doctor", "clone", "tasks", "settings")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--views", nargs="+", choices=VIEWS, default=VIEWS)
    parser.add_argument("--themes", nargs="+", choices=("dark", "light"), default=("dark", "light"))
    parser.add_argument("--widths", nargs="+", type=int, choices=(1440, 1024, 390), default=(1440, 390))
    args = parser.parse_args()
    with patch.object(server, "_warmup_canvas"):
        client = server.create_app().test_client()
    response = client.get("/api/bootstrap")
    bootstrap = response.get_json()
    response.close()
    bootstrap = copy.deepcopy(bootstrap)
    bootstrap["tasks"] = [
        {"id": "review-output", "name": "产品介绍 · 越南语", "target_lang": "vi",
         "target_lang_text": "越南语", "source_lang_text": "中文",
         "created_at": "2026-10-04T08:00:00", "size": 2457600, "has_srt": True,
         "missing": False},
    ]
    modules = [{"id": "intro", "name": "开场"}, {"id": "detail", "name": "细节"},
               {"id": "outro", "name": "结束"}]
    groups = {row["id"]: [
        {"id": f"{row['id']}-{index}", "name": f"{row['name']} · 片段 {index:02}",
         "index": index, "path": f"/mock/{row['id']}-{index}.mp4"}
        for index in range(1, 4)] for row in modules}
    products = [{"id": "review-product", "name": "便携水杯", "notes": "外观与使用细节",
                 "photos": []},
                {"id": "review-product-2", "name": "桌面照明", "notes": "光线与材质",
                 "photos": []}]
    clip_boot = {"modules": modules, "groups": groups, "ffmpeg": True, "job": {},
                 "prefs": {"material_dir": "D:\\素材\\产品片段", "output_dir": "D:\\成片",
                           "count": 5}}
    api_data = {
        "/api/bootstrap": bootstrap,
        "/api/job": {"queue": bootstrap.get("queue", {})},
        "/api/ready-assets": {"items": []},
        "/api/maker/bootstrap": {"products": products, "settings": {},
                                  "stats": {"products": 2}},
        "/api/mixer/bootstrap": clip_boot,
        "/api/ai-mixer/bootstrap": {**clip_boot, "dashscope": True,
                                    "ready": {"ffmpeg": True, "dashscope": True}},
        "/api/doctor/bootstrap": {"job": {}, "jobs": [], "settings": {}, "ffmpeg": True},
        "/api/clone/bootstrap": {"job": {}, "jobs": [], "settings": {}, "ffmpeg": True},
    }
    writes, errors, report = [], [], []
    output = Path(__file__).resolve().parents[1] / "output" / "design-refinement"
    output.mkdir(parents=True, exist_ok=True)

    def serve(route):
        url = urlsplit(route.request.url)
        if url.path.startswith("/api/"):
            if route.request.method not in ("GET", "HEAD"):
                writes.append(f"{route.request.method} {url.path}")
            route.fulfill(json=copy.deepcopy(api_data.get(url.path, {})))
        elif url.hostname == "127.0.0.1":
            response = client.get(url.path)
            route.fulfill(status=response.status_code, body=response.data,
                          content_type=response.content_type)
            response.close()
        else:
            # Fonts, thumbnails or integrations cannot escape this offline review.
            route.fulfill(status=204)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.route("**/*", serve)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1/")
        page.wait_for_function("state.data?.product && state.view === 'desk'")
        page.wait_for_load_state("networkidle")
        page.evaluate("clearTimeout(loopTimer); loopTimer = null")

        def settled():
            page.wait_for_function("""() => document.getAnimations().every(animation => {
                const effect = animation.effect;
                if (!effect?.target?.getClientRects().length) return true;
                if (!Number.isFinite(effect.getComputedTiming().iterations)) return true;
                return ['finished', 'idle'].includes(animation.playState);
            })""")
            # Two frames include layoutDockScroll's scheduled measurement and repaint.
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")

        def inspect(view, theme, width):
            result = page.evaluate("""({view}) => {
                const page = document.getElementById(`page-${view}`);
                const horizontal = [document.body, document.querySelector('main'), page]
                    .filter(el => el && el.getClientRects().length)
                    .filter(el => el.scrollWidth > el.clientWidth + 2)
                    .map(el => ({element: el.id || el.tagName,
                        client: el.clientWidth, content: el.scrollWidth}));
                const clippedText = [...page.querySelectorAll('h2,h3,h4,p,.btn,.pipe > span,.card-head strong')]
                    .filter(el => el.getClientRects().length && el.clientWidth > 0)
                    .filter(el => !el.closest('.hidden') && !el.querySelector('input,select,textarea'))
                    .filter(el => el.scrollWidth > el.clientWidth + 2
                        && getComputedStyle(el).textOverflow !== 'ellipsis')
                    .map(el => ({element: el.id || el.className || el.tagName,
                        text: el.textContent.trim().slice(0,100),
                        client: el.clientWidth, content: el.scrollWidth}));
                const pageRect = page.getBoundingClientRect();
                const outOfBounds = [...page.querySelectorAll('*')]
                    .filter(el => el.getClientRects().length && !el.closest('.hidden'))
                    .filter(el => {const r=el.getBoundingClientRect(); return r.width > 0
                        && (r.right > pageRect.right + 2 || r.left < pageRect.left - 2);})
                    .map(el => {
                        const style = getComputedStyle(el);
                        const parent = el.parentElement;
                        const rect = parent.getBoundingClientRect();
                        return {element: el.id || el.className || el.tagName,
                            left: Math.round(el.getBoundingClientRect().left-pageRect.left),
                            right: Math.round(el.getBoundingClientRect().right-pageRect.right),
                            style: Object.fromEntries(['marginLeft','marginRight','paddingLeft',
                                'paddingRight','minWidth','flexShrink','width'].map(key=>[key,style[key]])),
                            parent: {element:parent.id || parent.className || parent.tagName,
                                x:rect.x,y:rect.y,width:rect.width,height:rect.height}};
                    });
                const overlap = [];
                for (const studio of page.querySelectorAll('.studio')) {
                    const children = [...studio.children].filter(el => el.getClientRects().length);
                    for (let i = 0; i < children.length; i++) {
                        for (let j = i + 1; j < children.length; j++) {
                            const a = children[i].getBoundingClientRect();
                            const b = children[j].getBoundingClientRect();
                            if (Math.min(a.right,b.right)-Math.max(a.left,b.left)>2
                                && Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>2)
                                overlap.push([children[i].className,children[j].className]);
                        }
                    }
                }
                return {horizontal, clippedText, outOfBounds, overlap};
            }""", {"view": view})
            report.append({"view": view, "theme": theme, "width": width, **result})
            assert not result["horizontal"], f"{view} {theme} {width}: horizontal overflow {result['horizontal']}"
            assert not result["overlap"], f"{view} {theme} {width}: workspace panels overlap {result['overlap']}"
            title = page.locator("#page-desk h1" if view == "desk" else "#page-title")
            expect(title).to_be_visible()
            assert title.evaluate("el => el.scrollWidth <= el.clientWidth + 2"), f"Clipped page title: {view}"
            controls = page.locator("#theme-toggle, .appbar .studio-search-trigger")
            boxes = [controls.nth(index).bounding_box() for index in range(controls.count())]
            for box in boxes:
                assert box and box["x"] >= -1 and box["x"] + box["width"] <= width + 1
            if len(boxes) == 2:
                a, b = boxes
                assert (a["x"] + a["width"] <= b["x"] + 1
                        or b["x"] + b["width"] <= a["x"] + 1), "Toolbar controls overlap"
            if view == "maker-studio":
                # A populated editing area must expose enough space to read a draft.
                stage = page.locator("#maker-stage")
                assert stage.evaluate("el => el.clientHeight >= 160"), "Draft editing area collapsed"

        try:
            for width in args.widths:
                height = {1440: 900, 1024: 768, 390: 844}[width]
                page.set_viewport_size({"width": width, "height": height})
                for theme in args.themes:
                    if page.locator("html").get_attribute("data-theme") != theme:
                        page.locator("#theme-toggle").click()
                    for view in args.views:
                        # Navigation stays read-only: avoid the selected-product draft POST.
                        page.evaluate("""view => {
                            if (view === 'maker-studio') setMakerProductId('');
                            setView(view);
                        }""", view)
                        page.wait_for_function("view => state.view === view", arg=view)
                        page.wait_for_load_state("networkidle")
                        if view == "maker-studio":
                            # A representative populated editing stage, using only browser state.
                            page.evaluate("""() => {
                                setMakerProductId('review-product');
                                state.maker.film = {id:'review-film', product_id:'review-product',
                                    language:'中文', visual_style:'真人实拍', busy:false,
                                    drafts:[{id:'draft-a',title:'日常使用',script:'从外观细节开始，展示打开、使用与收纳。'},
                                        {id:'draft-b',title:'随身携带',script:'在桌面、出行和日常场景中展示产品。'},
                                        {id:'draft-c',title:'产品细节',script:'近景呈现材质、尺寸与使用动作。'}], shots:[]};
                                paintMaker();
                            }""")
                        page.locator("main").evaluate("el => el.scrollTop = 0")
                        settled()
                        page.screenshot(path=str(output / f"{view}-{theme}-{width}.png"))
                        inspect(view, theme, width)
                        print(f"PASS layout: {view} {theme} {width}", flush=True)
            assert not writes, f"Unexpected API writes: {writes}"
            assert not errors, errors
        finally:
            (output / "layout-report.json").write_text(
                json.dumps({"pages": report, "errors": errors, "writes": writes},
                           ensure_ascii=False, indent=2), encoding="utf-8")
            browser.close()
    print(f"PASS: {len(report)} module/theme/viewport layouts; screenshots in {output}")


if __name__ == "__main__":
    try:
        main()
    finally:
        tearDownModule()
