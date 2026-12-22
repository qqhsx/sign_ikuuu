# -*- coding: utf-8 -*-
"""探针：在 Actions 无头浏览器打开 ikuuu 登录页，抓取验证码 DOM/截图/图片资源"""
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright

OUT = sys.argv[1] if len(sys.argv) > 1 else 'probe_out'
os.makedirs(OUT, exist_ok=True)

EMAIL = os.environ.get('IKUUU_EMAIL', '')
PWD = os.environ.get('IKUUU_PASSWORD', '')
UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/120.0.0.0 Safari/537.36'
)


def log(m):
    print(m, flush=True)


def dump_page(page, tag):
    try:
        page.screenshot(path=f'{OUT}/{tag}_full.png', full_page=False)
    except Exception as e:
        log(f'screenshot fail: {e}')
    try:
        html = page.content()
        open(f'{OUT}/{tag}_page.html', 'w', encoding='utf-8').write(html)
    except Exception as e:
        log(f'html dump fail: {e}')

    # geetest 相关元素
    info = []
    for sel in ('[class*="geetest"]', '[id*="geetest"]', '[class*="captcha"]', '[class*="gt_"]'):
        try:
            els = page.query_selector_all(sel)
            for i, el in enumerate(els[:40]):
                try:
                    outer = el.evaluate('e => e.outerHTML.substring(0, 600)')
                    rect = el.bounding_box()
                    info.append({'sel': sel, 'i': i,
                                 'tag': el.evaluate('e => e.tagName'),
                                 'class': el.get_attribute('class'),
                                 'rect': rect, 'html': outer})
                except Exception:
                    pass
        except Exception:
            pass
    json.dump(info, open(f'{OUT}/{tag}_geetest.json', 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)

    # 图片/画布资源
    try:
        imgs = page.evaluate('''() => {
            const out = [];
            document.querySelectorAll('img, canvas').forEach(e => {
                const r = e.getBoundingClientRect();
                out.push({tag: e.tagName, cls: String(e.className).substring(0,80),
                          src: (e.src || '(canvas)').substring(0,200),
                          x: r.x, y: r.y, w: r.width, h: r.height,
                          visible: r.width > 0 && r.height > 0});
            });
            return out;
        }''')
        json.dump(imgs, open(f'{OUT}/{tag}_imgs.json', 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=1)
    except Exception as e:
        log(f'imgs dump fail: {e}')

    # frames
    try:
        frames = [{'url': f.url, 'name': f.name} for f in page.frames]
        json.dump(frames, open(f'{OUT}/{tag}_frames.json', 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=1)
    except Exception as e:
        log(f'frames dump fail: {e}')


with sync_playwright() as p:
    browser = p.chromium.launch(
        headless=True,
        args=['--disable-blink-features=AutomationControlled'])
    ctx = browser.new_context(
        user_agent=UA, viewport={'width': 1280, 'height': 800}, locale='zh-CN')
    ctx.add_init_script(
        "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
    page = ctx.new_page()

    log('打开登录页...')
    page.goto('https://ikuuu.top/auth/login', wait_until='domcontentloaded', timeout=60000)
    page.wait_for_timeout(3000)

    log('填账号密码...')
    page.fill('#email', EMAIL)
    page.fill('#password', PWD)
    dump_page(page, 'filled')

    log('点击验证按钮...')
    clicked = None
    for sel in ('.geetest_btn_click', 'text=点我开始验证'):
        try:
            page.click(sel, timeout=4000)
            clicked = sel
            log(f'clicked: {sel}')
            break
        except Exception:
            log(f'sel fail: {sel}')
    if not clicked:
        log('没有找到验证按钮（可能验证码未启用或结构变化）')

    page.wait_for_timeout(4000)
    dump_page(page, 'after_click')
    page.wait_for_timeout(3000)
    dump_page(page, 'challenge')

    ctx.close()
    browser.close()

log('PROBE DONE')