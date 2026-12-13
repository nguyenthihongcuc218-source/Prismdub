"""Build Prismdub Windows icons from the canonical SVG.

Requires Pillow and Playwright with Microsoft Edge installed.
"""
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright


def main():
    root = Path(__file__).resolve().parents[1]
    svg = (root / 'yanyi_app/web/studio-logo.svg').read_text(encoding='utf-8')
    png = root / 'packaging/brand-icon.png'
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width':512,'height':512}, device_scale_factor=2)
        page.set_content('<style>html,body{margin:0;background:transparent}svg{display:block;width:512px;height:512px}</style>' + svg)
        page.screenshot(path=str(png), omit_background=True)
        browser.close()
    with Image.open(png) as source:
        source.save(root / 'packaging/app.ico', format='ICO', sizes=[(s,s) for s in (16,24,32,48,64,128,256)])
    print('Generated brand-icon.png and app.ico from studio-logo.svg')


if __name__ == '__main__':
    main()
