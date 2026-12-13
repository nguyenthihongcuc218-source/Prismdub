"""Offline browser regressions for extraction selection and tool layout."""
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_regressions import server, tearDownModule
from playwright.sync_api import sync_playwright

def main():
    with patch.object(server, '_warmup_canvas'):
        client = server.create_app().test_client()
    items = [dict(id=f'video-{i}', title=f'视频 {i}：测试长标题与批量选择 #视频素材', status='done', path=f'/mock/{i}.mp4', size=2300000) for i in range(27)]
    items.append(dict(id='failed', title='失败素材', status='error', path='/mock/failed.mp4', error='测试失败'))
    def serve(route):
        url = urlsplit(route.request.url)
        if url.path == '/api/extract/items':
            route.fulfill(json={'items': items})
            return
        if url.path.startswith('/api/') and url.path != '/api/bootstrap':
            route.fulfill(json={})
            return
        response = client.get(url.path)
        route.fulfill(status=response.status_code, body=response.data, content_type=response.content_type)
        response.close()
    out = Path('output/ui-fixes')
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width':1304,'height':850})
        page.route('**/*', serve)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto('http://127.0.0.1/')
        page.locator('#desk-apps [data-view="dub-auto"]').click()
        for view in ('dub-auto', 'dub-edit'):
            page.locator(f'.tool-navigation [data-view="{view}"]').click()
            page.wait_for_timeout(350)
            buttons = page.locator(f'#page-{view} .empty-actions .btn')
            boxes = [buttons.nth(i).bounding_box() for i in range(2)]
            assert abs(boxes[0]['y']-boxes[1]['y']) < 1, boxes
            assert abs(boxes[0]['height']-boxes[1]['height']) < 1, boxes
        page.locator('.tool-navigation [data-view="extract"]').click()
        page.wait_for_function('document.querySelectorAll("#extract-list input:not(:disabled)").length === 27')
        checkbox = page.locator('#extract-ck-video-0')
        checkbox.uncheck()
        for _ in range(3):
            page.evaluate('refreshExtractItems()')
            assert not checkbox.is_checked()
        page.locator('#extract-select-none').click()
        page.evaluate('refreshExtractItems()')
        assert page.locator('#extract-list input:checked').count() == 0
        assert page.locator('#extract-import-selected').is_disabled()
        page.locator('.tool-navigation [data-view="dub-auto"]').click()
        page.locator('.tool-navigation [data-view="extract"]').click()
        page.evaluate('refreshExtractItems()')
        assert page.locator('#extract-list input:checked').count() == 0
        page.locator('#extract-select-all').click()
        page.evaluate('refreshExtractItems()')
        assert page.locator('#extract-list input:checked').count() == 27
        assert page.locator('#extract-ck-failed').is_disabled()
        assert page.locator('#extract-count').inner_text() == '27'
        page.evaluate('renderExtractList([])')
        page.evaluate('refreshExtractItems()')
        assert page.locator('#extract-list input:checked').count() == 27
        for width, height in ((1304,850),(1024,640),(390,780)):
            page.set_viewport_size({'width':width,'height':height})
            page.locator('main').evaluate('e => e.scrollTop = 0')
            cards = page.locator('.extract-layout > .card')
            top, bottom = cards.nth(0).bounding_box(), cards.nth(1).bounding_box()
            assert bottom['y'] >= top['y'] + top['height'], (top,bottom)
            assert page.locator('main').evaluate('e => e.scrollWidth <= e.clientWidth + 1')
            page.screenshot(path=str(out / f'extract-{width}.png'))
            page.locator('#extract-ck-failed').scroll_into_view_if_needed()
            assert page.locator('#extract-ck-failed').is_visible()
        assert not errors, errors
        browser.close()
        print('PASS: selection persists across refresh/navigation, all/none, disabled errors, empty restore, aligned buttons, stacked responsive layout and scrolling')
if __name__ == '__main__':
    try:
        main()
    finally:
        tearDownModule()

