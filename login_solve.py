# -*- coding: utf-8 -*-
"""
ikuuu 自动登录（GeeTest 点选验证码 + ddddocr 识别）

流程：填账号密码 -> 点"点我开始验证" -> 等验证码弹出 ->
      下载主图和目标字图 -> ddddocr 识别 -> 按顺序点击 -> 提交 ->
      成功则点登录 -> 跳转 /user 后导出 Cookie
非文字点选题（图标题等）自动点刷新换题，最多重试 N 轮。
"""
import io
import json
import os
import random
import sys
import time

import ddddocr
import requests
from PIL import Image
from playwright.sync_api import sync_playwright

OUT = 'solve_out'
os.makedirs(OUT, exist_ok=True)

EMAIL = os.environ.get('IKUUU_EMAIL', '')
PWD = os.environ.get('IKUUU_PASSWORD', '')
UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/120.0.0.0 Safari/537.36'
)

MAX_ROUNDS = int(os.environ.get('SOLVE_ROUNDS', '6'))

sess = requests.Session()
ocr = ddddocr.DdddOcr(show_ad=False)
det = ddddocr.DdddOcr(det=True, show_ad=False)


def log(m):
    print(m, flush=True)


def fetch(url):
    r = sess.get(url, timeout=20)
    r.raise_for_status()
    return r.content


def solve_challenge(page, round_no):
    """处理一轮验证码，返回 True 表示已提交（等登录结果），False 表示换题重试"""
    # 等主图出现
    bg = page.locator('.geetest_bg').first
    bg.wait_for(state='visible', timeout=10000)
    style = bg.get_attribute('style') or ''
    if 'url(' not in style:
        log('主图 style 里没有 url，异常')
        return False
    main_url = style.split('url("')[1].split('")')[0] if 'url("' in style else \
               style.split('url(')[1].rstrip(')').strip('"')
    log(f'round {round_no}: 主图 {main_url[-50:]}')

    if '/word/' not in main_url:
        log(f'round {round_no}: 非文字点选题（{main_url.split("/")[-2]}），点刷新换题')
        page.locator('.geetest_refresh').click()
        page.wait_for_timeout(2500)
        return False

    # 目标字
    target_imgs = page.locator('.geetest_ques_tips img')
    n = target_imgs.count()
    if n < 2:
        log(f'round {round_no}: 目标字数量异常 ({n})')
        page.locator('.geetest_refresh').click()
        page.wait_for_timeout(2500)
        return False

    def ocr_char(raw):
        """识别单个目标字图片，透明底先用 png_fix，不行则白底合成+放大再试"""
        ch = ocr.classification(raw, png_fix=True)
        if ch:
            return ch
        try:
            im = Image.open(io.BytesIO(raw))
            if im.mode in ('RGBA', 'LA', 'P'):
                im = im.convert('RGBA')
                bg = Image.new('RGB', im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[-1])
                im = bg
            im = im.resize((im.width * 3, im.height * 3), Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format='PNG')
            ch = ocr.classification(buf.getvalue())
        except Exception:
            pass
        return ch

    targets = []
    for i in range(n):
        src = target_imgs.nth(i).get_attribute('src')
        targets.append(ocr_char(fetch(src)))
    log(f'round {round_no}: 目标字 = {targets}')
    if any(not t for t in targets):
        log(f'round {round_no}: 有目标字识别为空，刷新换题')
        page.locator('.geetest_refresh').click()
        page.wait_for_timeout(2500)
        return False

    # 主图识别
    main_bytes = fetch(main_url)
    open(f'{OUT}/main_r{round_no}.png', 'wb').write(main_bytes)
    img = Image.open(io.BytesIO(main_bytes))
    boxes = det.detection(main_bytes)
    log(f'round {round_no}: 检出 {len(boxes)} 个候选块')
    if not boxes:
        page.locator('.geetest_refresh').click()
        page.wait_for_timeout(2500)
        return False

    # 每个块识别字符（加白边提高小图识别率）
    found = []
    for b in boxes:
        x1, y1, x2, y2 = [int(v) for v in b]
        crop = img.crop((x1, y1, x2, y2)).convert('RGB')
        pad = 6
        canvas = Image.new('RGB', (crop.width + 2 * pad, crop.height + 2 * pad), (255, 255, 255))
        canvas.paste(crop, (pad, pad))
        buf = io.BytesIO()
        canvas.save(buf, format='PNG')
        ch = ocr.classification(buf.getvalue())
        found.append((ch, (x1, y1, x2, y2)))
    log(f'round {round_no}: 块字符 = {[c for c, _ in found]}')

    # 按目标顺序找坐标
    used = set()
    clicks = []
    for t in targets:
        hit = None
        for idx, (ch, box) in enumerate(found):
            if idx not in used and ch == t:
                hit = idx
                break
        if hit is None:
            log(f'round {round_no}: 目标「{t}」未在主图中匹配到')
            break
        used.add(hit)
        clicks.append(found[hit][1])
    if len(clicks) != len(targets):
        page.locator('.geetest_refresh').click()
        page.wait_for_timeout(2500)
        return False

    # 图像坐标 -> 页面坐标
    rect = bg.bounding_box()
    sx = rect['width'] / img.width
    sy = rect['height'] / img.height
    for i, (x1, y1, x2, y2) in enumerate(clicks):
        cx = rect['x'] + (x1 + x2) / 2 * sx + random.uniform(-3, 3)
        cy = rect['y'] + (y1 + y2) / 2 * sy + random.uniform(-3, 3)
        page.mouse.click(cx, cy)
        page.wait_for_timeout(random.randint(350, 650))
    log(f'round {round_no}: 已按顺序点击 {len(clicks)} 个目标')

    page.wait_for_timeout(800)
    try:
        page.locator('.geetest_submit').click(timeout=3000)
        log(f'round {round_no}: 已点确定')
    except Exception as e:
        log(f'round {round_no}: 点确定失败 {e}')
        return False
    return True


def run_attempt(attempt_no):
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=['--disable-blink-features=AutomationControlled'])
        ctx = browser.new_context(
            user_agent=UA, viewport={'width': 1280, 'height': 900}, locale='zh-CN')
        ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
        page = ctx.new_page()

        try:
            page.goto('https://ikuuu.top/auth/login',
                      wait_until='domcontentloaded', timeout=60000)
            page.wait_for_timeout(2500)
            page.fill('#email', EMAIL)
            page.fill('#password', PWD)

            try:
                page.click('.geetest_btn_click', timeout=5000)
            except Exception:
                log('验证按钮没找到，可能未启用验证码')

            ok = False
            for r in range(1, MAX_ROUNDS + 1):
                # 等挑战面板出现（分段等待，中途补点按钮）
                shown = False
                for probe_i in range(3):
                    try:
                        page.locator('.geetest_bg').first.wait_for(
                            state='visible', timeout=8000)
                        shown = True
                        break
                    except Exception:
                        cls = page.evaluate(
                            "() => { const e = document.querySelector('.geetest_captcha');"
                            " return e ? e.className : '(none)'; }")
                        log(f'r{r} probe{probe_i}: 面板未出现，容器类: {cls}')
                        try:
                            page.screenshot(
                                path=f'{OUT}/no_panel_a{attempt_no}_r{r}_{probe_i}.png')
                        except Exception:
                            pass
                        try:
                            page.click('.geetest_btn_click', timeout=3000)
                        except Exception:
                            pass
                if not shown:
                    log(f'a{attempt_no}: r{r} 面板始终未出现，结束本轮会话')
                    break

                try:
                    submitted = solve_challenge(page, r)
                except Exception as e:
                    log(f'round {r} 异常: {type(e).__name__}: {e}')
                    try:
                        page.screenshot(path=f'{OUT}/err_a{attempt_no}_r{r}.png')
                    except Exception:
                        pass
                    submitted = False
                if not submitted:
                    continue
                # 提交后等 3 秒看验证是否通过（通过则浮层收起/出现成功态）
                page.wait_for_timeout(3000)
                try:
                    page.screenshot(path=f'{OUT}/after_submit_a{attempt_no}.png')
                except Exception:
                    pass
                # 点登录
                try:
                    page.click('button[type="submit"]', timeout=4000)
                except Exception:
                    log('没有找到登录按钮')
                    continue
                try:
                    page.wait_for_url('**/user**', timeout=15000)
                    ok = True
                    break
                except Exception:
                    log(f'a{attempt_no} r{r}: 登录未跳转，验证可能被拒，重试')
                    # 失败后极验一般自动出新题或需要重新点按钮
                    try:
                        page.click('.geetest_btn_click', timeout=3000)
                    except Exception:
                        pass

            if ok:
                cookies = ctx.cookies()
                cookie_str = '; '.join(f"{c['name']}={c['value']}" for c in cookies)
                open(f'{OUT}/cookies_a{attempt_no}.json', 'w').write(
                    json.dumps(cookies, ensure_ascii=False, indent=1))
                log(f'ATTEMPT {attempt_no}: 登录成功，获得 {len(cookies)} 个 cookie')
                for c in cookies:
                    if c['name'] == 'expire_in':
                        log(f"ATTEMPT {attempt_no}: expire_in = {c['value']}")
                return cookie_str
            log(f'ATTEMPT {attempt_no}: {MAX_ROUNDS} 轮未通过')
            return None
        finally:
            ctx.close()
            browser.close()


if __name__ == '__main__':
    n_attempts = int(os.environ.get('ATTEMPTS', '1'))
    results = []
    for i in range(1, n_attempts + 1):
        log(f'===== ATTEMPT {i} =====')
        try:
            cs = run_attempt(i)
        except Exception as e:
            log(f'ATTEMPT {i} 会话异常: {type(e).__name__}: {e}')
            cs = None
        results.append({'attempt': i, 'success': bool(cs)})
        if cs:
            open(f'{OUT}/success_cookie.txt', 'a').write(cs + '\n')
            break
    log(f'SUMMARY: {json.dumps(results, ensure_ascii=False)}')