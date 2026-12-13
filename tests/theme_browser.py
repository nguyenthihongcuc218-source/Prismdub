"""Theme persistence, navigation and responsive browser regression."""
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
    def serve(route):
        path = urlsplit(route.request.url).path
        if path.startswith('/api/') and path != '/api/bootstrap':
            route.fulfill(json={})
            return
        response = client.get(path)
        route.fulfill(status=response.status_code, body=response.data, content_type=response.content_type)
        response.close()
    out = Path('output/themes')
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width':1304,'height':850})
        page.route('**/*', serve)
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto('http://127.0.0.1/')
        button = page.locator('#theme-toggle')
        assert page.locator('html').get_attribute('data-theme') == 'dark'
        button.click()
        assert page.locator('html').get_attribute('data-theme') == 'light'
        assert page.evaluate("localStorage.getItem('frameflow.theme')") == 'light'
        page.wait_for_timeout(300)
        page.screenshot(path=str(out/'home-light.png'))
        page.reload()
        assert page.locator('html').get_attribute('data-theme') == 'light'
        page.locator('#desk-apps [data-view="dub-auto"]').click()
        for view in ('dub-auto','extract','settings'):
            page.locator(f'.tool-navigation [data-view="{view}"]').click()
            assert page.locator('html').get_attribute('data-theme') == 'light'
            page.wait_for_timeout(300)
            page.screenshot(path=str(out/f'{view}-light.png'))
        page.locator('.workspace-brand-home').click()
        page.keyboard.press('Control+k')
        assert page.locator('#studio-dialog').is_visible()
        page.keyboard.press('Escape')
        page.set_viewport_size({'width':390,'height':780})
        assert button.is_visible()
        assert button.bounding_box()['x'] >= 0
        assert page.locator('body').evaluate('e=>e.scrollWidth<=e.clientWidth+1')
        button.click()
        page.reload()
        assert page.locator('html').get_attribute('data-theme') == 'dark'
        assert not errors, errors
        browser.close()
        print('PASS: light/dark toggle, reload persistence, tool navigation, search dialog, narrow window')
if __name__ == '__main__':
    try:
        main()
    finally:
        tearDownModule()
