# -*- coding: utf-8 -*-
"""
ikuuu 自动登录（GeeTest 点选验证码 + LeapYa/geetest-captcha-solver 求解）

流程：填账号密码 -> 点"点我开始验证" -> 等验证码弹出 ->
      下载主图/题面图 -> geetest_solver 求解点击坐标 -> 按顺序点击 -> 提交 ->
      成功则点登录 -> 跳转 /user 后导出 Cookie
word/icon/phrase 三种题型都交给求解库（auto 判型），失败自动刷新换题重试。
"""
import io
import json
import os
import random
import sys

import geetest_solver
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
solver = geetest_solver.GeetestSolver()


def log(m):
    print(m, flush=True)


def fetch(url):
    r = sess.get(url, timeout=20)
    r.raise_for_status()
    return r.content


def refresh_challenge(page, round_no):
    log(f'round {round_no}: 刷新换题')
    page.locator('.geetest_refresh').click()
    page.wait_for_timeout(2500)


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

    main_bytes = fetch(main_url)
    open(f'{OUT}/main_r{round_no}.png', 'wb').write(main_bytes)

    # 题面小图（word/icon 有，phrase 没有）
    q_loc = page.locator('.geetest_ques_tips img')
    ques = []
    for i in range(q_loc.count()):
        src = q_loc.nth(i).get_attribute('src')
        if src:
            ques.append(fetch(src))

    # 求解点击坐标
    try:
        if ques:
            result = solver.classification(main_bytes, ques, captcha_type='auto')
        else:
            result = solver.classification(main_bytes)
    except Exception as e:
        log(f'round {round_no}: 求解异常 {type(e).__name__}: {e}')
        refresh_challenge(page, round_no)
        return False

    points = result.get('points') or []
    log(f'round {round_no}: type={result.get("type")} word={result.get("word")} '
        f'points={[(int(p[0]), int(p[1])) for p in points]}')

    if not points:
        refresh_challenge(page, round_no)
        return False

    # 图像坐标 -> 页面坐标（背景图可能被缩放）
    img = Image.open(io.BytesIO(main_bytes))
    rect = bg.bounding_box()
    sx = rect['width'] / img.width
    sy = rect['height'] / img.height
    for px, py in points:
        cx = rect['x'] + px * sx + random.uniform(-3, 3)
        cy = rect['y'] + py * sy + random.uniform(-3, 3)
        page.mouse.click(cx, cy)
        page.wait_for_timeout(random.randint(350, 650))
    log(f'round {round_no}: 已按顺序点击 {len(points)} 个目标')

    page.wait_for_timeout(800)
    try:
        page.locator('.geetest_submit').click(timeout=3000)
        log(f'round {round_no}: 已点确定')
    except Exception as e:
        log(f'round {round_no}: 点确定失败 {e}')
        return False

    # 提交后抓取极验提示文字（判错/判风险/成功）
    page.wait_for_timeout(2500)
    try:
        tip = page.evaluate('''() => {
            const sels = ['.geetest_tip', '.geetest_result_content',
                           '.geetest_err_tips', '.geetest_text_tips',
                           '.geetest_tip_content'];
            for (const s of sels) {
                const e = document.querySelector(s);
                if (e && e.textContent.trim()) return s + ': ' + e.textContent.trim();
            }
            const c = document.querySelector('.geetest_captcha');
            return '容器类: ' + (c ? c.className : '(none)');
        }''')
        log(f'round {round_no}: 提交后状态 -> {str(tip)[:200]}')
    except Exception as e:
        log(f'round {round_no}: 状态抓取失败 {e}')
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
                if r > 1:
                    # 每轮重来：刷新页面重新填表单，避免面板关闭后卡死
                    try:
                        page.goto('https://ikuuu.top/auth/login',
                                  wait_until='domcontentloaded', timeout=60000)
                        page.wait_for_timeout(2000)
                        page.fill('#email', EMAIL)
                        page.fill('#password', PWD)
                    except Exception as e:
                        log(f'r{r} 重载页面失败: {e}')
                        continue
                try:
                    page.click('.geetest_btn_click', timeout=6000)
                except Exception:
                    log(f'r{r}: 验证按钮没找到')

                shown = False
                try:
                    page.locator('.geetest_bg').first.wait_for(
                        state='visible', timeout=10000)
                    shown = True
                except Exception:
                    cls = page.evaluate(
                        "() => { const e = document.querySelector('.geetest_captcha');"
                        " return e ? e.className : '(none)'; }")
                    log(f'r{r}: 面板未出现，容器类: {cls}')
                    try:
                        page.screenshot(
                            path=f'{OUT}/no_panel_a{attempt_no}_r{r}.png')
                    except Exception:
                        pass
                if not shown:
                    continue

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
                    log(f'a{attempt_no} r{r}: 登录未跳转，验证可能被拒，下一轮重载重来')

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
    sys.exit(0 if any(r['success'] for r in results) else 1)